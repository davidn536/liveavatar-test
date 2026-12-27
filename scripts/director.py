#!/usr/bin/env python3
"""Session 8 director: turn a plan (idle mannerisms, read-then-answer replies, a stream rehearsal) into
AvatarForever inputs: a --prompt-schedule JSON (every entry carries a short "label" for the captions) and,
for the rehearsal, one audio track.

Prompts come from inputs/s8_prompts.json: scene (with the action filled in) + speaking or silent paragraph +
steady paragraph. Switch times are snapped to AvatarForever's chunk starts (25 fps: 0, 1.00, then every 1.28 s),
because a new prompt only takes effect at the start of a chunk.

  python3 -I scripts/director.py prompt calm --silent OUT.txt          one full prompt, as a file
  python3 -I scripts/director.py idle --set A --duration 60 --seed 1 --out inputs/s8_idle_A.json
  python3 -I scripts/director.py moods --keys mood_reading,mood_dreamy,mood_playful --duration 60 --out F.json
  python3 -I scripts/director.py pauses AUDIO                         list the silent gaps (to find where reading ends)
  python3 -I scripts/director.py reply --audio A.mp3 --read-end 3.2 --answer answer_funny --out F.json
  python3 -I scripts/director.py rehearsal --spec SPEC.json --out-audio inputs/s8_rehearsal.wav --out F.json

ffmpeg/ffprobe: set FFMPEG to the ffmpeg binary (ffprobe is looked for next to it).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB_PATH = ROOT / "inputs" / "s8_prompts.json"
FPS = 25


def ffmpeg_bin() -> tuple[str, str]:
    ff = os.environ.get("FFMPEG", "ffmpeg")
    probe = str(Path(ff).with_name("ffprobe")) if os.sep in ff else "ffprobe"
    return ff, probe


def load_lib() -> dict:
    return json.loads(LIB_PATH.read_text())


def build_prompt(lib: dict, key: str, speaking: bool) -> str:
    action = lib["actions"][key]["text"]
    return "\n\n".join([lib["scene"].replace("{ACTION}", action), lib["speaking" if speaking else "silent"], lib["steady"]])


def chunk_starts(duration: float, fps: int = FPS) -> list[float]:
    """Start time of every AvatarForever chunk: chunk 0 is 1 + 3*8 frames, later chunks 4*8 frames."""
    starts, f = [0.0], 25
    while f / fps < duration - 1e-6:
        starts.append(round(f / fps, 2))
        f += 32
    return starts


def snap(t: float, starts: list[float]) -> float:
    return min(starts, key=lambda s: abs(s - t))


def audio_seconds(path: Path) -> float:
    _, probe = ffmpeg_bin()
    out = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         check=True, capture_output=True, text=True).stdout.strip()
    return float(out)


class Schedule:
    """Ordered (time, key, speaking) entries; repeats of the same prompt are merged."""

    def __init__(self, lib: dict):
        self.lib, self.items = lib, []

    def add(self, t: float, key: str, speaking: bool) -> None:
        if key not in self.lib["actions"]:
            sys.exit(f"unknown action {key!r} (see {LIB_PATH.name})")
        if self.items and t < self.items[-1][0] - 1e-6:
            sys.exit(f"schedule went backwards: {key} at {t} after {self.items[-1]}")
        if self.items and abs(self.items[-1][0] - t) < 1e-6:
            self.items[-1] = (t, key, speaking)  # same chunk: the later instruction wins
        elif not self.items or self.items[-1][1:] != (key, speaking):
            self.items.append((t, key, speaking))

    def write(self, out: Path) -> None:
        if not self.items or self.items[0][0] != 0.0:
            sys.exit("schedule must start at t=0")
        entries = [{"t": t, "label": self.lib["actions"][k]["label"] + ("" if s else " (silent)"),
                    "key": k, "speaking": s, "prompt": build_prompt(self.lib, k, s)} for t, k, s in self.items]
        out.write_text(json.dumps(entries, indent=1) + "\n")
        print(f"wrote {out}: {len(entries)} prompts")
        for e in entries:
            print(f"  {e['t']:6.2f} s  {e['label']}")


def plan_idle(sched: Schedule, rng: random.Random, keys: list[str], starts: list[float], k0: int, k_end: int,
              lead: int = 2, lengths=(2, 3), gaps=(3, 4, 5)) -> int:
    """Calm, then each mannerism in `keys` for 2-3 chunks with 3-5 calm chunks between, inside chunks [k0, k_end).
    Returns how many mannerisms fitted."""
    sched.add(starts[k0], "calm", False)
    k, placed = k0 + lead, 0
    for key in keys:
        n = rng.choice(lengths)
        if k + n >= k_end:  # always end calm, at least one chunk before the window closes
            break
        sched.add(starts[k], key, False)
        k += n
        sched.add(starts[k], "calm", False)
        k += rng.choice(gaps)
        placed += 1
    return placed


def cmd_prompt(a) -> None:
    lib = load_lib()
    Path(a.out).write_text(build_prompt(lib, a.key, speaking=not a.silent) + "\n")
    print(f"wrote {a.out}")


def cmd_idle(a) -> None:
    lib = load_lib()
    keys = list(lib["idle_sets"][a.set]) if a.set else a.keys.split(",")
    rng = random.Random(a.seed)
    if not a.keep_order:
        rng.shuffle(keys)
    starts = chunk_starts(a.duration)
    sched = Schedule(lib)
    lengths = tuple(int(x) for x in a.lengths.split(","))
    placed = plan_idle(sched, rng, keys, starts, 0, len(starts), lengths=lengths)
    if placed < len(keys):
        sys.exit(f"only {placed} of {len(keys)} mannerisms fit in {a.duration} s: make it longer")
    sched.write(Path(a.out))


def cmd_moods(a) -> None:
    lib = load_lib()
    keys = a.keys.split(",")
    starts = chunk_starts(a.duration)
    sched = Schedule(lib)
    for i, key in enumerate(keys):
        sched.add(snap(i * a.duration / len(keys), starts), key, False)
    sched.write(Path(a.out))


def silences(path: Path, noise: str = "-35dB", min_s: float = 0.25) -> list[tuple[float, float]]:
    ff, _ = ffmpeg_bin()
    err = subprocess.run([ff, "-hide_banner", "-nostats", "-i", str(path), "-af",
                          f"silencedetect=noise={noise}:d={min_s}", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(starts, ends + [audio_seconds(path)] * (len(starts) - len(ends))))


def cmd_pauses(a) -> None:
    total = audio_seconds(Path(a.audio))
    print(f"{a.audio}: {total:.2f} s; silent gaps (start-end, length):")
    for s, e in silences(Path(a.audio), a.noise, a.min):
        print(f"  {s:6.2f}-{e:6.2f}  {e - s:4.2f} s")


def cmd_reply(a) -> None:
    lib = load_lib()
    starts = chunk_starts(audio_seconds(Path(a.audio)))
    sched = Schedule(lib)
    sched.add(0.0, "reading", True)
    sched.add(snap(a.read_end, starts), a.answer, True)
    sched.write(Path(a.out))


def cmd_rehearsal(a) -> None:
    """spec: {"lead_s": 6, "seed": 3, "idle_keys": [...], "items": [{"audio": PATH, "read_end": s,
    "answer": KEY, "gap_after": s}, ...]}. The clips are placed unchanged, with silence before, between and after."""
    lib = load_lib()
    spec = json.loads(Path(a.spec).read_text())
    rng = random.Random(spec.get("seed", 0))
    idle_all = list(spec.get("idle_keys") or lib["idle_sets"]["A"] + lib["idle_sets"]["B"])
    pool: list[str] = []

    def take(n: int) -> list[str]:
        """The next n mannerisms from a shuffled deck, reshuffled when it runs out."""
        nonlocal pool
        out = []
        while len(out) < n:
            if not pool:
                pool = idle_all[:]
                rng.shuffle(pool)
            out.append(pool.pop(0))
        return out

    # timeline of (start, end, kind, item)
    t, parts = 0.0, []
    if spec.get("lead_s", 0) > 0:
        parts.append((0.0, spec["lead_s"], "idle", None))
        t = spec["lead_s"]
    for item in spec["items"]:
        clip = (ROOT / item["audio"]) if not Path(item["audio"]).is_absolute() else Path(item["audio"])
        d = audio_seconds(clip)
        parts.append((t, t + d, "clip", dict(item, path=clip)))
        t += d
        if item.get("gap_after", 0) > 0:
            parts.append((t, t + item["gap_after"], "idle", None))
            t += item["gap_after"]
    total = t
    starts = chunk_starts(total)
    sched = Schedule(lib)
    def k_down(t):  # last chunk starting at or before t (+0.2 s): the speaking prompt is in place as she starts
        return max(i for i, s in enumerate(starts) if s <= t + 0.2)

    def k_up(t):  # first chunk starting at or after t (-0.2 s): she isn't told to go quiet mid-word
        return next((i for i, s in enumerate(starts) if s >= t - 0.2), len(starts))

    bounds = [(k_up(s) if kind == "idle" and s > 0 else k_down(s)) for s, _, kind, _ in parts]
    bounds.append(len(starts))
    for i, (start, end, kind, item) in enumerate(parts):
        k0, k_end = bounds[i], bounds[i + 1]
        if kind == "idle":
            keys = take(4)
            fitted = plan_idle(sched, rng, keys, starts, k0, k_end, lead=1)
            pool = keys[fitted:] + pool
        else:
            sched.add(starts[k0], "reading", True)
            sched.add(snap(start + item["read_end"], starts), item["answer"], True)
    sched.write(Path(a.out))

    # audio: silence + clips, all decoded to 24 kHz mono WAV (the clips themselves are not changed)
    ff, _ = ffmpeg_bin()
    inputs, labels = [], []
    filt = []
    for i, (start, end, kind, item) in enumerate(parts):
        if kind == "idle":
            filt.append(f"aevalsrc=0:d={end - start:.3f}:s=24000:c=mono[p{i}]")
        else:
            inputs += ["-i", str(item["path"])]
            filt.append(f"[{len(inputs) // 2 - 1}:a]aresample=24000,aformat=sample_fmts=s16:channel_layouts=mono[p{i}]")
        labels.append(f"[p{i}]")
    filt.append("".join(labels) + f"concat=n={len(parts)}:v=0:a=1[out]")
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", *inputs, "-filter_complex", ";".join(filt),
                    "-map", "[out]", "-c:a", "pcm_s16le", a.out_audio], check=True)
    print(f"wrote {a.out_audio}: {audio_seconds(Path(a.out_audio)):.2f} s (planned {total:.2f} s)")
    for start, end, kind, item in parts:
        print(f"  {start:6.2f}-{end:6.2f}  {kind}" + (f"  {Path(item['audio']).name}" if item else ""))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prompt"); p.add_argument("key"); p.add_argument("out"); p.add_argument("--silent", action="store_true")
    p = sub.add_parser("idle"); g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--set"); g.add_argument("--keys")
    p.add_argument("--duration", type=float, required=True); p.add_argument("--seed", type=int, default=0)
    p.add_argument("--keep-order", action="store_true", help="use --keys in the order given (no shuffle)")
    p.add_argument("--lengths", default="2,3", help="chunks each mannerism may last, e.g. 3 or 2,3")
    p.add_argument("--out", required=True)
    p = sub.add_parser("moods"); p.add_argument("--keys", required=True)
    p.add_argument("--duration", type=float, required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("pauses"); p.add_argument("audio"); p.add_argument("--noise", default="-35dB")
    p.add_argument("--min", type=float, default=0.25)
    p = sub.add_parser("reply"); p.add_argument("--audio", required=True); p.add_argument("--read-end", type=float, required=True)
    p.add_argument("--answer", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("rehearsal"); p.add_argument("--spec", required=True)
    p.add_argument("--out-audio", required=True); p.add_argument("--out", required=True)
    a = ap.parse_args()
    {"prompt": cmd_prompt, "idle": cmd_idle, "moods": cmd_moods, "pauses": cmd_pauses,
     "reply": cmd_reply, "rehearsal": cmd_rehearsal}[a.cmd](a)


if __name__ == "__main__":
    main()
