#!/usr/bin/env python3
"""Live test bench: the director picks the prompt for every 1.28 s chunk of a live AvatarForever session.

When David isn't prompting, she rotates through the idle mannerisms he kept (inputs/s8_prompts.json, idle_sets.LOOP),
in shuffled order, each for 2-3 chunks, with 3-5 calm chunks between them (the same rules as scripts/director.py,
which made s9_idle_loop). A prompt he sends waits its turn: it never starts while a mannerism is still running, only
in a calm stretch, and only after at least one calm chunk following a mannerism (two after one of his own prompts), so
the model is never switched mid-motion. It then runs for the chunks his chosen duration needs, and the rotation goes on.

The director is only asked for chunk k when the generator reaches chunk k, and its answer for a chunk never changes
(a redo or a back-up asks again for a chunk it has already planned). Standard library only.

Live voice (2026-12-28): a line she speaks (a voice clip, add_speech) waits its turn. Its block starts one audio token
into its first chunk (so no audio of a chunk already made changes) and runs until the chunk whose audio reaches the
line's end plus SAY_TAIL_S; those chunks use the "speaking" line instead of "silent". The bench writes the voice into
the session's audio when the block starts (scripts/live_voice.py).

Since 2027-01-01 (to cut her lag) a line doesn't wait for a mannerism: one sent during a mannerism starts at the next
chunk and she keeps doing the mannerism, now talking, for the chunks it had left, then takes the line's own action
(the same kind of switch as a mannerism's end into calm, so never mid-motion). A line sent after a mannerism starts
with no calm chunk first, and one after another line after calm_after_say calm chunks (1). Typed prompts keep the old
rule (they wait for a mannerism to end, then calm_after_mannerism or calm_after_user calm chunks).
"""
from __future__ import annotations

import collections
import itertools
import json
import math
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
MAX_SAY_S = 60.0      # longest line she speaks at once
SAY_TAIL_S = 0.5      # her speaking prompt runs this long past the last word
AUDIO_TOKENS_PER_S = 25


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
    kind: str            # "calm", "mannerism", "user" (a typed prompt) or "say" (a line she speaks)
    key: str             # mannerism key, "calm", or "user-<id>"
    label: str           # short caption
    action: str          # the sentence put into the scene (for a full prompt: the whole text)
    prompt: str          # the whole prompt given to the model
    user_id: int | None = None
    part: tuple[int, int] = (1, 1)   # (chunk n of m) within its block
    seconds: int | None = None       # a typed prompt: the duration David chose
    full: bool = False               # a typed prompt used as the whole prompt
    speech: dict | None = None       # a line she speaks: {"id", "start_token", "tokens", "seconds"}

    def as_dict(self) -> dict:
        d = {"chunk": self.chunk, "kind": self.kind, "key": self.key, "label": self.label, "action": self.action,
             "user_id": self.user_id, "part": list(self.part), "start_s": round(chunk_start_s(self.chunk), 2),
             "seconds": self.seconds, "full": self.full}
        if self.speech is not None:
            d["speech"] = dict(self.speech)
        return d


@dataclass
class UserPrompt:
    id: int
    text: str
    seconds: int
    chunks: int
    full: bool
    t_sent: float = field(default_factory=time.time)
    say_s: float | None = None    # a line she speaks: its length (text is then its caption)
    action: str = ""              # a line she speaks: what she does meanwhile ("" = calm)
    start_token: int | None = None
    client_id: str | None = None  # a line she speaks: the OptiPlex's id for it (its audio is keyed by it there)

    @property
    def kind(self) -> str:
        return "user" if self.say_s is None else "say"

    def as_dict(self) -> dict:
        d = {"id": self.id, "text": self.text, "seconds": self.seconds, "chunks": self.chunks, "full": self.full,
             "kind": self.kind}
        if self.say_s is not None:
            d.update(say_s=round(self.say_s, 2), action=self.action, client_id=self.client_id)
        return d


@dataclass
class Block:
    kind: str
    planned: int          # chunks this block runs (a calm block may be cut short by a waiting prompt)
    min_calm: int = 0     # calm blocks: chunks of calm before a waiting prompt may start
    key: str = "calm"
    user: UserPrompt | None = None
    done: int = 0
    after: str | None = None   # the kind of block before this one
    carry_key: str | None = None   # a line started during a mannerism: that mannerism, for its first carry chunks
    carry: int = 0


class Director:
    def __init__(self, lib: dict | None = None, keys: list[str] | None = None, seed: int = 0, lead: int = 2,
                 lengths=(2, 3), gaps=(3, 4, 5), calm_after_mannerism: int = 1, calm_after_user: int = 2,
                 calm_after_say: int = 1, say_in_mannerism: bool = True, calm_keys: list[str] | None = None):
        self.lib = lib if lib is not None else json.loads(LIB_PATH.read_text())
        self.keys = list(keys if keys is not None else self.lib["idle_sets"]["LOOP"])
        # her calm looks (since 2027-01-01, David: "We should not have her constantly smiling"): each calm stretch
        # takes the next one, and a line whose action is calm keeps the look she is in
        self.calm_keys = list(calm_keys if calm_keys is not None else self.lib["idle_sets"].get("CALM", ["calm"]))
        for k in ["calm", *self.calm_keys, *self.keys]:
            if k not in self.lib["actions"]:
                raise KeyError(f"no action {k!r} in the prompt library")
        self.rng = random.Random(seed)
        self.lead, self.lengths, self.gaps = lead, tuple(lengths), tuple(gaps)
        self.calm_after_mannerism, self.calm_after_user = calm_after_mannerism, calm_after_user
        self.calm_after_say, self.say_in_mannerism = calm_after_say, bool(say_in_mannerism)
        self.plan: list[Entry] = []
        self.queue: collections.deque[UserPrompt] = collections.deque()
        self.cur: Block | None = None
        self._cycle: list[str] = []
        self._last_key: str | None = None
        self._calm_cycle: list[str] = []
        self.calm_key = self.calm_keys[0]      # the calm look she is in now
        self._ids = itertools.count(1)
        self.audio_ranges: list[tuple[int, int]] | None = None   # each chunk's audio tokens; the bench sets it
        self.done_user: list[dict] = []   # prompts that have started: {"id", "chunk"}

    # ---- prompts -------------------------------------------------------------------------------------------------
    def prompt_for_action(self, action: str, speaking: bool = False) -> str:
        return "\n\n".join([self.lib["scene"].replace("{ACTION}", action),
                              self.lib["speaking" if speaking else "silent"], self.lib["steady"]])

    def idle_prompts(self) -> list[str]:
        """Every prompt the idle rotation can use (to encode them up front; the first calm look first), each
        mannerism while talking (a line can start during one) and each calm look while talking (a line whose action
        is calm keeps the look she is in)."""
        calm = list(dict.fromkeys(self.calm_keys))
        text = lambda k: self.lib["actions"][k]["text"]
        return ([self.prompt_for_action(text(k)) for k in [*calm, *self.keys]]
                + [self.prompt_for_action(text(k), speaking=True) for k in self.keys]
                + [self.prompt_for_action(text(k), speaking=True) for k in calm])

    def _next_calm(self) -> str:
        if len(self.calm_keys) == 1:
            return self.calm_keys[0]
        if not self._calm_cycle:
            self._calm_cycle = list(self.calm_keys)
            self.rng.shuffle(self._calm_cycle)
            if self._calm_cycle[0] == self.calm_key:
                self._calm_cycle.append(self._calm_cycle.pop(0))
        return self._calm_cycle.pop(0)

    def line_action(self, action: str) -> str:
        """A line's action text as the model gets it: calm (or none) becomes the calm look she is in."""
        calm = self.lib["actions"]["calm"]["text"]
        return self.lib["actions"][self.calm_key]["text"] if action in ("", calm) else action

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

    def add_speech(self, caption: str, seconds: float, action: str = "", client_id: str | None = None) -> UserPrompt:
        """A line she speaks: a voice clip seconds long (the bench holds its audio), shown as caption."""
        caption = clean_text(caption) or "(voice clip)."
        seconds = float(seconds)
        if not 0.2 <= seconds <= MAX_SAY_S:
            raise ValueError(f"a line must be 0.2 to {MAX_SAY_S:g} s long")
        if len(self.queue) >= MAX_QUEUE:
            raise ValueError(f"{MAX_QUEUE} prompts are already waiting; send more once some have started")
        tokens = 1 + math.ceil(seconds * AUDIO_TOKENS_PER_S) + round(SAY_TAIL_S * AUDIO_TOKENS_PER_S)
        item = UserPrompt(next(self._ids), caption, max(1, round(seconds)), math.ceil(tokens / 32) + 1, False,
                          say_s=seconds, action=clean_text(action) if action else "", client_id=client_id)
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
            return Block("mannerism", planned=self.rng.choice(self.lengths), key=key, after="calm")
        min_calm = {"user": self.calm_after_user, "say": self.calm_after_say}.get(prev.kind, self.calm_after_mannerism)
        if prev.kind == "mannerism":      # a new calm stretch after a mannerism: the next calm look
            self.calm_key = self._next_calm()
        return Block("calm", planned=max(min_calm, self.rng.choice(self.gaps)), min_calm=min_calm, after=prev.kind)

    def _head_is_say(self) -> bool:
        return bool(self.queue) and self.queue[0].say_s is not None

    def _min_calm(self, cur: Block) -> int:
        """Calm chunks this calm block needs before the waiting item may start: a line right after a mannerism
        needs none (see the module's note)."""
        if self._head_is_say() and self.say_in_mannerism and cur.after == "mannerism":
            return 0
        if cur.after == "say" and self.queue and not self._head_is_say():
            return max(cur.min_calm, self.calm_after_user)      # a typed prompt after a line: as before
        return cur.min_calm

    def _say_span(self, item: UserPrompt, k: int) -> tuple[int, int]:
        """A line started at chunk k: (its start token, its last chunk)."""
        ranges = self.audio_ranges
        if ranges is None:
            raise RuntimeError("the bench must set audio_ranges before a line can be spoken")
        start = ranges[k][0] + 1
        end = start + math.ceil(item.say_s * AUDIO_TOKENS_PER_S) + round(SAY_TAIL_S * AUDIO_TOKENS_PER_S)
        j = k
        while j < len(ranges) - 1 and ranges[j][1] < end:
            j += 1
        if ranges[j][1] < end:
            j = len(ranges)          # it runs past the session's end
        return start, j

    def _can_start(self, k: int) -> bool:
        """Can the first waiting item start at chunk k? A line must end by the session's last chunk but one (the
        bench never airs the last chunk), or it would be cut off: it waits for the next session instead."""
        if not self.queue or self.queue[0].say_s is None:
            return bool(self.queue)
        _, j = self._say_span(self.queue[0], k)
        return j <= len(self.audio_ranges) - 2

    def _user_block(self, k: int) -> Block:
        item = self.queue.popleft()
        if item.say_s is None:
            return Block("user", planned=item.chunks, key=f"user-{item.id}", user=item)
        start, j = self._say_span(item, k)
        item.chunks, item.start_token = j - k + 1, start
        return Block("say", planned=item.chunks, key=f"say-{item.id}", user=item)

    def assign(self, k: int) -> Entry:
        """The plan for chunk k. Chunks are planned in order; asking again for a planned chunk gives the same answer."""
        if k < len(self.plan):
            return self.plan[k]
        if k != len(self.plan):
            raise ValueError(f"chunk {k} asked for before chunk {len(self.plan)}")
        cur = self.cur
        if cur is not None and cur.kind == "calm" and self._can_start(k) and cur.done >= self._min_calm(cur):
            cur = self._user_block(k)
        elif (cur is not None and cur.kind == "mannerism" and cur.done < cur.planned and self.say_in_mannerism
              and self._head_is_say() and self._can_start(k)):
            key, left = cur.key, cur.planned - cur.done
            cur = self._user_block(k)
            cur.carry_key, cur.carry = key, min(left, cur.planned)
        elif cur is None or cur.done >= cur.planned:
            cur = self._after(cur)
            if cur.kind == "calm" and self._min_calm(cur) == 0 and self._can_start(k):
                cur = self._user_block(k)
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
        elif cur.kind == "say":
            u = cur.user
            action = self.line_action(u.action)
            if cur.carry_key is not None and cur.done <= cur.carry:   # still finishing the mannerism, now talking
                action = self.lib["actions"][cur.carry_key]["text"]
            label = f'YOUR LINE #{u.id} ({u.say_s:.1f} s): "{u.text}"'
            if cur.done == 1:
                self.done_user.append({"id": u.id, "chunk": k})
            speech = {"id": u.id, "client_id": u.client_id, "start_token": u.start_token,
                      "tokens": math.ceil(u.say_s * AUDIO_TOKENS_PER_S), "seconds": round(u.say_s, 3)}
            entry = Entry(k, "say", cur.key, label, action, self.prompt_for_action(action, speaking=True), u.id,
                          (cur.done, cur.planned), u.seconds, False, speech)
        else:
            key = cur.key if cur.kind == "mannerism" else "calm"
            a = self.lib["actions"][key if cur.kind == "mannerism" else self.calm_key]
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
        elif cur.kind == "mannerism" and self.say_in_mannerism and self._head_is_say():
            ahead, why = 0, "the next chunk (during the mannerism)"
        elif cur.kind == "mannerism":
            ahead = (cur.planned - cur.done) + self.calm_after_mannerism
            why = f"{self.lib['actions'][cur.key]['label'].removeprefix('v2: ')} to finish, then calm"
        elif cur.kind in ("user", "say"):
            gap = self.calm_after_say if cur.kind == "say" and self._head_is_say() else self.calm_after_user
            ahead = (cur.planned - cur.done) + gap
            why = f"your {'line' if cur.kind == 'say' else 'prompt'} #{cur.user.id} to finish, then calm"
        else:
            ahead = max(0, self._min_calm(cur) - cur.done)
            why = "a calm moment" if ahead else "the next chunk"
        for n, item in enumerate(self.queue):
            out.append({**item.as_dict(), "starts_in_chunks": ahead, "waits_for": why,
                        "start_s": round(chunk_start_s(len(self.plan) + ahead), 2)})
            nxt = self.queue[n + 1] if n + 1 < len(self.queue) else None
            both_say = item.say_s is not None and nxt is not None and nxt.say_s is not None
            ahead += item.chunks + (self.calm_after_say if both_say else self.calm_after_user)
            why = f"your {'line' if item.say_s is not None else 'prompt'} #{item.id} to finish, then calm"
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
