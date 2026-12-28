#!/usr/bin/env python3
"""Live test bench: the director picks the prompt for every 1.28 s chunk of a live AvatarForever session.

When David isn't prompting, she rotates through the idle mannerisms he kept (inputs/s8_prompts.json, idle_sets.LOOP),
in shuffled order, each for 2-3 chunks, with 3-5 calm chunks between them (the same rules as scripts/director.py,
which made s9_idle_loop). A prompt he sends waits its turn: it never starts while a mannerism is still running, only
in a calm stretch, and only after at least one calm chunk following a mannerism (two after one of his own prompts), so
the model is never switched mid-motion. It then runs for the chunks his chosen duration needs, and the rotation goes on.

The director is only asked for chunk k when the generator reaches chunk k, and its answer for a chunk never changes
(a redo or a back-up asks again for a chunk it has already planned). Standard library only.
"""
from __future__ import annotations

import collections
import itertools
import json
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

MAX_QUEUE = 10        # prompts waiting at once
LIB_PATH = Path(__file__).resolve().parent.parent / "inputs" / "s8_prompts.json"
FIRST_CHUNK_S = 1.0   # chunk 0: 25 frames
CHUNK_S = 1.28        # every later chunk: 32 frames at 25 fps
# Seconds David can choose -> chunks (rounded up to whole chunks: 1.28, 3.84, 5.12, 10.24, 15.36, 20.48 s).
# 15 and 20 s added 2026-12-28 (David).
DURATION_CHUNKS = {1: 1, 3: 3, 5: 4, 10: 8, 15: 12, 20: 16}
MAX_TEXT = 600


def chunk_start_s(k: int) -> float:
    return 0.0 if k == 0 else FIRST_CHUNK_S + (k - 1) * CHUNK_S


def clean_text(text: str) -> str:
    """One line, no control characters, at most MAX_TEXT characters, ending in a full stop."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text))
    text = re.sub(r"\s+", " ", text).strip()[:MAX_TEXT].strip()
    if text and text[-1] not in ".!?":
        text += "."
    return text


@dataclass
class Entry:
    """What one chunk was asked to do."""
    chunk: int
    kind: str            # "calm", "mannerism" or "user"
    key: str             # mannerism key, "calm", or "user-<id>"
    label: str           # short caption
    action: str          # the sentence put into the scene (for a full prompt: the whole text)
    prompt: str          # the whole prompt given to the model
    user_id: int | None = None
    part: tuple[int, int] = (1, 1)   # (chunk n of m) within its block
    seconds: int | None = None       # a typed prompt: the duration David chose
    full: bool = False               # a typed prompt used as the whole prompt

    def as_dict(self) -> dict:
        return {"chunk": self.chunk, "kind": self.kind, "key": self.key, "label": self.label, "action": self.action,
                "user_id": self.user_id, "part": list(self.part), "start_s": round(chunk_start_s(self.chunk), 2),
                "seconds": self.seconds, "full": self.full}


@dataclass
class UserPrompt:
    id: int
    text: str
    seconds: int
    chunks: int
    full: bool
    t_sent: float = field(default_factory=time.time)

    def as_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "seconds": self.seconds, "chunks": self.chunks, "full": self.full}


@dataclass
class Block:
    kind: str
    planned: int          # chunks this block runs (a calm block may be cut short by a waiting prompt)
    min_calm: int = 0     # calm blocks: chunks of calm before a waiting prompt may start
    key: str = "calm"
    user: UserPrompt | None = None
    done: int = 0


class Director:
    def __init__(self, lib: dict | None = None, keys: list[str] | None = None, seed: int = 0, lead: int = 2,
                 lengths=(2, 3), gaps=(3, 4, 5), calm_after_mannerism: int = 1, calm_after_user: int = 2):
        self.lib = lib if lib is not None else json.loads(LIB_PATH.read_text())
        self.keys = list(keys if keys is not None else self.lib["idle_sets"]["LOOP"])
        for k in ["calm", *self.keys]:
            if k not in self.lib["actions"]:
                raise KeyError(f"no action {k!r} in the prompt library")
        self.rng = random.Random(seed)
        self.lead, self.lengths, self.gaps = lead, tuple(lengths), tuple(gaps)
        self.calm_after_mannerism, self.calm_after_user = calm_after_mannerism, calm_after_user
        self.plan: list[Entry] = []
        self.queue: collections.deque[UserPrompt] = collections.deque()
        self.cur: Block | None = None
        self._cycle: list[str] = []
        self._last_key: str | None = None
        self._ids = itertools.count(1)
        self.done_user: list[dict] = []   # prompts that have started: {"id", "chunk"}

    # ---- prompts -------------------------------------------------------------------------------------------------
    def prompt_for_action(self, action: str) -> str:
        return "\n\n".join([self.lib["scene"].replace("{ACTION}", action), self.lib["silent"], self.lib["steady"]])

    def idle_prompts(self) -> list[str]:
        """Every prompt the idle rotation can use (to encode them up front)."""
        return [self.prompt_for_action(self.lib["actions"][k]["text"]) for k in ["calm", *self.keys]]

    def add_user(self, text: str, seconds: int, full: bool = False) -> UserPrompt:
        text = clean_text(text)
        if not text:
            raise ValueError("empty prompt")
        if seconds not in DURATION_CHUNKS:
            raise ValueError(f"duration must be one of {sorted(DURATION_CHUNKS)} s")
        if len(self.queue) >= MAX_QUEUE:
            raise ValueError(f"{MAX_QUEUE} prompts are already waiting; send more once some have started")
        item = UserPrompt(next(self._ids), text, seconds, DURATION_CHUNKS[seconds], bool(full))
        self.queue.append(item)
        return item

    # ---- planning ------------------------------------------------------------------------------------------------
    def _next_mannerism(self) -> str:
        if not self._cycle:
            self._cycle = list(self.keys)
            self.rng.shuffle(self._cycle)
            if len(self._cycle) > 1 and self._cycle[0] == self._last_key:
                self._cycle.append(self._cycle.pop(0))
        key = self._cycle.pop(0)
        self._last_key = key
        return key

    def _after(self, prev: Block | None) -> Block:
        if prev is None:
            return Block("calm", planned=max(self.lead, self.rng.choice(self.gaps)), min_calm=self.lead)
        if prev.kind == "calm":
            key = self._next_mannerism()
            return Block("mannerism", planned=self.rng.choice(self.lengths), key=key)
        min_calm = self.calm_after_user if prev.kind == "user" else self.calm_after_mannerism
        return Block("calm", planned=max(min_calm, self.rng.choice(self.gaps)), min_calm=min_calm)

    def _user_block(self) -> Block:
        item = self.queue.popleft()
        return Block("user", planned=item.chunks, key=f"user-{item.id}", user=item)

    def assign(self, k: int) -> Entry:
        """The plan for chunk k. Chunks are planned in order; asking again for a planned chunk gives the same answer."""
        if k < len(self.plan):
            return self.plan[k]
        if k != len(self.plan):
            raise ValueError(f"chunk {k} asked for before chunk {len(self.plan)}")
        cur = self.cur
        if cur is not None and cur.kind == "calm" and self.queue and cur.done >= cur.min_calm:
            cur = self._user_block()
        elif cur is None or cur.done >= cur.planned:
            cur = self._after(cur)
            if cur.kind == "calm" and self.queue and cur.min_calm == 0:
                cur = self._user_block()
        self.cur = cur
        cur.done += 1
        if cur.kind == "user":
            u = cur.user
            action = u.text
            prompt = u.text if u.full else self.prompt_for_action(u.text)
            label = f'YOUR PROMPT #{u.id} ({u.seconds} s): "{u.text}"'
            if cur.done == 1:
                self.done_user.append({"id": u.id, "chunk": k})
            entry = Entry(k, "user", cur.key, label, action, prompt, u.id, (cur.done, cur.planned), u.seconds, u.full)
        else:
            key = cur.key if cur.kind == "mannerism" else "calm"
            a = self.lib["actions"][key]
            label = ("idle: " if cur.kind == "mannerism" else "") + a["label"].removeprefix("v2: ")
            entry = Entry(k, cur.kind, key, label, a["text"], self.prompt_for_action(a["text"]), None,
                          (cur.done, cur.planned))
        self.plan.append(entry)
        return entry

    # ---- status --------------------------------------------------------------------------------------------------
    def waits(self) -> list[dict]:
        """For each waiting prompt: about how many chunks (counted from the next chunk to plan) until it starts, and
        what it waits for."""
        out = []
        cur = self.cur
        if cur is None:
            ahead, why = self.lead, "the start (calm)"
        elif cur.kind == "mannerism":
            ahead = (cur.planned - cur.done) + self.calm_after_mannerism
            why = f"{self.lib['actions'][cur.key]['label'].removeprefix('v2: ')} to finish, then calm"
        elif cur.kind == "user":
            ahead = (cur.planned - cur.done) + self.calm_after_user
            why = f"your prompt #{cur.user.id} to finish, then calm"
        else:
            ahead = max(0, cur.min_calm - cur.done)
            why = "a calm moment" if ahead else "the next chunk"
        for item in self.queue:
            out.append({**item.as_dict(), "starts_in_chunks": ahead, "waits_for": why,
                        "start_s": round(chunk_start_s(len(self.plan) + ahead), 2)})
            ahead += item.chunks + self.calm_after_user
            why = f"your prompt #{item.id} to finish, then calm"
        return out


def _demo() -> None:
    d = Director(seed=1)
    for k in range(40):
        if k == 5:
            d.add_user("She waves at the camera", 3)
        if k == 6:
            d.add_user("She stretches her arms above her head", 5)
        e = d.assign(k)
        print(f"{k:3d} {chunk_start_s(k):6.2f} s  {e.kind:9s} {e.part}  {e.label}")


if __name__ == "__main__":
    _demo()
