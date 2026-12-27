#!/usr/bin/env python3
"""Session 10b exploration builder: turn inputs/s10x_spec.json into AvatarForever inputs and one batch file.

For every video (a few clip templates joined end to end, "videos" in the spec) it writes, flat in inputs/ (the launcher copies inputs/NAME to /workspace/inputs/NAME):
  s10x_NAME.wav    the audio: silence with David's Fish clips placed unchanged (decoded to 44.1 kHz mono, never cut
                   or stretched), or a synthetic crunch
  s10x_NAME.json   the --prompt-schedule (every entry has a short label for the captions)
  s10x_NAME.txt    the first prompt (the batch line needs a base prompt file; the schedule replaces it)
and batches/session10b.txt with one line per clip and seed.

The game clip is planned from the game itself (scripts/game_mockup.py, same seed, same frame loop as the
composite): its catches, hits and near misses become reactions ("Yes!!", "NOOO", "phew"), placed 0.3 s after the
moment, the body prompt switching at the first chunk start after it.

  localcheck/venv/bin/python -I scripts/explore.py build [--fish inputs/s10x_fish.json] [--only NAME,...]
  localcheck/venv/bin/python -I scripts/explore.py game-search [--seeds 1-400]     (no Fish clips needed)

Fish clips: inputs/s10x_fish.json maps a short name (count, ohno, hi, brb, back, mmm, yes1..3, no1..3, phew) to
a file. Set FFMPEG to an ffmpeg binary (ffprobe next to it).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "inputs" / "s10x_spec.json"
LIB = ROOT / "inputs" / "s8_prompts.json"
FPS = 25
SR = 44100
POD = "/workspace/inputs"


def ff() -> tuple[str, str]:
    f = os.environ.get("FFMPEG", "ffmpeg")
    return f, (str(Path(f).with_name("ffprobe")) if os.sep in f else "ffprobe")


def seconds_of(path: Path) -> float:
    out = subprocess.run([ff()[1], "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         check=True, capture_output=True, text=True).stdout.strip()
    return float(out)


def speech_segments(path: Path, noise: str = "-35dB", min_s: float = 0.25) -> list[tuple[float, float]]:
    """Stretches of sound between silences of at least min_s (ffmpeg silencedetect)."""
    r = subprocess.run([ff()[0], "-hide_banner", "-nostats", "-i", str(path), "-af",
                        f"silencedetect=noise={noise}:d={min_s}", "-f", "null", "-"], capture_output=True, text=True)
    sil, start = [], None
    for line in r.stderr.splitlines():
        if "silence_start:" in line:
            start = float(line.split("silence_start:")[1].split()[0])
        elif "silence_end:" in line and start is not None:
            sil.append((max(0.0, start), float(line.split("silence_end:")[1].split()[0])))
            start = None
    d = seconds_of(path)
    if start is not None:
        sil.append((start, d))
    segs, t = [], 0.0
    for a, b in sil:
        if a - t > 0.05:
            segs.append((round(t, 3), round(a, 3)))
        t = b
    if d - t > 0.05:
        segs.append((round(t, 3), round(d, 3)))
    return segs


def chunk_starts(duration: float) -> list[float]:
    starts, f = [0.0], 25
    while f / FPS < duration - 1e-6:
        starts.append(round(f / FPS, 2))
        f += 32
    return starts


def k_down(starts, t):  # last chunk starting at or before t + 0.2: the speaking prompt is in place as she starts
    return max(i for i, s in enumerate(starts) if s <= t + 0.2)


def k_after(starts, t):  # first chunk starting at or after t
    return next((i for i, s in enumerate(starts) if s >= t - 1e-6), len(starts) - 1)


def crunch(seconds: float, seed: int = 3) -> np.ndarray:
    """Synthetic chip crunch: a loud first bite, then softer chews about every 0.45 s. Band-limited noise with
    crackle, fast decay. Made here from noise: no recording of anyone."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * SR), np.float32)
    t, amp = 0.0, 0.45
    while t < seconds - 0.2:
        n = int(rng.uniform(0.12, 0.2) * SR)
        x = rng.standard_normal(n) * (rng.random(n) < 0.35)          # crackle: sparse impulses
        spec = np.fft.rfft(x)
        f = np.fft.rfftfreq(n, 1 / SR)
        spec *= ((f > 1200) & (f < 7000))
        x = np.fft.irfft(spec, n)
        x *= np.exp(-np.arange(n) / SR * rng.uniform(18, 30))
        x = x / (np.abs(x).max() + 1e-9) * amp
        i0 = int(t * SR)
        seg = out[i0:i0 + n]
        seg += x[: len(seg)].astype(np.float32)
        t += rng.uniform(0.38, 0.52)
        amp = max(0.12, amp * 0.72)
    return out


def write_wav(path: Path, x: np.ndarray) -> None:
    pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())


class Builder:
    def __init__(self, fish: dict[str, str]):
        self.spec = json.loads(SPEC.read_text())
        self.lib = json.loads(LIB.read_text())
        self.fish = fish

    def prompt(self, picture: str, key: str, speaking: bool) -> str:
        a = self.spec["actions"][key]
        scene = self.spec["pictures"][picture]["scene"].replace("{ACTION}", a["text"])
        calm = a["style"] == "calm"
        mid = self.lib["speaking"] if speaking else (self.lib["silent"] if calm else self.spec["active_silent"])
        return "\n\n".join([scene, mid, self.lib["steady"] if calm else self.spec["active_steady"]])

    def fish_path(self, name: str) -> Path:
        if name not in self.fish:
            sys.exit(f"no Fish clip named {name!r} in the --fish map")
        p = Path(self.fish[name])
        return p if p.is_absolute() else ROOT / p

    def place_audio(self, clip: dict, tmp: Path) -> list[dict]:
        placed = []
        for i, item in enumerate(clip["audio"]):
            if "synth" in item:
                path = tmp / f"{clip['name']}_{item['synth']}{i}.wav"
                write_wav(path, crunch(item["seconds"]))
                d = item["seconds"]
            else:
                path = self.fish_path(item["fish"])
                d = seconds_of(path)
            start = item["at"] if "at" in item else placed[item["after"]]["end"] + item["gap"]
            placed.append({"path": path, "start": round(start, 3), "end": round(start + d, 3), "name": item.get("fish", item.get("synth"))})
        for a, b in zip(placed, placed[1:]):
            if b["start"] < a["end"]:
                sys.exit(f"{clip['name']}: audio {b['name']} starts at {b['start']} before {a['name']} ends at {a['end']}")
        return placed

    def schedule(self, clip: dict, placed: list[dict], total: float) -> list[dict]:
        starts = chunk_starts(total)
        items: list[tuple[float, str, bool]] = []
        prev_k = -1
        for st in clip["steps"]:
            if "k" in st:
                k = st["k"]
            elif "audio" in st:
                a = placed[st["audio"]]
                t = a["start"]
                if "seg" in st:
                    segs = speech_segments(a["path"])
                    if st["seg"] >= len(segs):
                        sys.exit(f"{clip['name']}: {a['name']} has {len(segs)} speech segments {segs}, step wants #{st['seg']}")
                    t = a["start"] + segs[st["seg"]][0]
                k = k_down(starts, t)
                if "seg" in st and k <= prev_k:   # words closer than a chunk: each still gets its own chunk, late
                    print(f"  note: {clip['name']}: {st['do']} pushed to the next chunk ({starts[k]} -> {starts[prev_k + 1]} s;"
                          f" the word starts at {t:.2f} s)")
                    k = prev_k + 1
            else:
                k = k_after(starts, placed[st["after_audio"]]["end"] + 0.3) + st.get("plus", 0)
            if k >= len(starts):
                sys.exit(f"{clip['name']}: step {st} falls after the end ({total:.2f} s)")
            prev_k = k
            t = starts[k]
            speaking = bool(st.get("speaking", False))
            if items and t < items[-1][0] - 1e-6:
                sys.exit(f"{clip['name']}: schedule goes backwards at {st} ({t} after {items[-1][0]})")
            if items and abs(items[-1][0] - t) < 1e-6:
                print(f"  note: {clip['name']}: {items[-1][1]} and {st['do']} land on the same chunk ({t} s); {st['do']} wins")
                items[-1] = (t, st["do"], speaking)
            else:
                items.append((t, st["do"], speaking))
        if items[0][0] != 0.0:
            sys.exit(f"{clip['name']}: the schedule must start at 0")
        return [{"t": t, "label": self.spec["actions"][k]["label"] + ("" if s else " (silent)"), "key": k, "speaking": s,
                 "prompt": self.prompt(clip["picture"], k, s)} for t, k, s in items]

    def write(self, clip: dict, placed: list[dict], entries: list[dict], total: float) -> None:
        name = clip["name"]
        out = ROOT / "inputs" / f"{name}.wav"
        if placed:
            args, filt = [], []
            for i, a in enumerate(placed):
                args += ["-i", str(a["path"])]
                ms = int(round(a["start"] * 1000))
                filt.append(f"[{i}:a]aresample={SR},aformat=sample_fmts=fltp:channel_layouts=mono,adelay={ms}:all=1[a{i}]")
            filt.append("".join(f"[a{i}]" for i in range(len(placed))) +
                        f"amix=inputs={len(placed)}:duration=longest:normalize=0,apad=whole_dur={total:.3f},atrim=0:{total:.3f}[out]")
            subprocess.run([ff()[0], "-hide_banner", "-loglevel", "error", "-y", *args, "-filter_complex", ";".join(filt),
                            "-map", "[out]", "-c:a", "pcm_s16le", "-ar", str(SR), "-ac", "1", str(out)], check=True)
        else:
            write_wav(out, np.zeros(int(round(total * SR)), np.float32))
        (ROOT / "inputs" / f"{name}.json").write_text(json.dumps(entries, indent=1) + "\n")
        (ROOT / "inputs" / f"{name}.txt").write_text(entries[0]["prompt"] + "\n")
        got = seconds_of(out)
        print(f"{name}: {got:.2f} s audio (planned {total:.2f}), {len(entries)} prompts")
        for a in placed:
            print(f"    audio {a['start']:6.2f}-{a['end']:6.2f}  {a['name']}  ({Path(a['path']).name})")
        for e in entries:
            print(f"    {e['t']:6.2f} s  {e['label']}")
        if abs(got - total) > 0.05:
            sys.exit(f"{name}: audio is {got:.3f} s, planned {total:.3f} s")

    def build_clip(self, clip: dict, tmp: Path) -> dict:
        placed = self.place_audio(clip, tmp)
        total = clip.get("length") or (placed[-1]["end"] + clip.get("tail", 3.0))
        total = round(total, 2)
        entries = self.schedule(clip, placed, total)
        self.write(clip, placed, entries, total)
        return clip

    def build_video(self, video: dict, tmp: Path) -> dict:
        """Join segments (clip templates) into one video. Each segment starts on a chunk edge: its local chunk k is
        the video's chunk K0 + k, its audio times are shifted by the segment's start, and it ends at the first chunk
        edge after its own length."""
        tpl = {c["name"]: c for c in self.spec["clips"]}
        grid = chunk_starts(3600)
        k0, t0, placed, steps, parts = 0, 0.0, [], [], []
        for seg_name in video["segments"]:
            seg = tpl[seg_name]
            if seg["picture"] != video["picture"]:
                sys.exit(f"{video['name']}: segment {seg_name} is for the {seg['picture']} picture")
            local = self.place_audio(seg, tmp)
            length = seg.get("length") or (local[-1]["end"] + seg.get("tail", 3.0))
            off = len(placed)
            for a in local:
                placed.append(dict(a, start=round(a["start"] + t0, 3), end=round(a["end"] + t0, 3)))
            for st in seg["steps"]:
                st = dict(st)
                if "k" in st:
                    st["k"] += k0
                for key in ("audio", "after_audio"):
                    if key in st:
                        st[key] += off
                steps.append(st)
            k_end = next(k for k in range(k0 + 1, len(grid)) if grid[k] >= t0 + length - 1e-6)
            parts.append({"segment": seg_name, "start": t0, "end": grid[k_end]})
            k0, t0 = k_end, grid[k_end]
        total = round(t0, 2)
        merged = {"name": video["name"], "picture": video["picture"], "steps": steps}
        entries = self.schedule(merged, placed, total)
        self.write(merged, placed, entries, total)
        for pt in parts:
            print(f"    segment {pt['start']:6.2f}-{pt['end']:6.2f}  {pt['segment']}")
        (ROOT / "inputs" / f"{video['name']}_segments.json").write_text(json.dumps(parts, indent=1) + "\n")
        return video

    # ---- the game clip ----
    def game_clip(self, game_seed: int) -> dict:
        g = self.spec["game"]
        moments = game_moments(game_seed, g["seconds"])
        durs = {n: seconds_of(self.fish_path(n)) for n in g["yes"] + g["no"] + g["phew"]}
        picks = pick_reactions(moments, g, durs)
        clip = {"name": g["name"], "picture": g["picture"], "seeds": g["seeds"], "mouth": g["mouth"],
                "length": g["seconds"], "audio": [], "steps": [{"k": 0, "do": g["focus"]}], "game_seed": game_seed}
        rot = {"yes": 0, "no": 0, "phew": 0}
        for t, kind in picks:
            names = g[kind]
            fish = names[rot[kind] % len(names)]; rot[kind] += 1
            clip["audio"].append({"fish": fish, "at": round(t + g["react_delay"], 2)})
            i = len(clip["audio"]) - 1
            clip["steps"].append({"t_after": t, "do": f"game_{kind}", "speaking": True, "_audio": i})
            clip["steps"].append({"after_audio": i, "do": g["focus"]})
        return clip


def game_moments(seed: int, seconds: float) -> list[tuple[float, str, int]]:
    """(time, kind, combo) of every catch, hit and near miss, from the same frame loop as the composite."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import game_mockup as gm  # noqa: E402
    game = gm.new_game(seed)
    for _ in range(int(seconds * FPS)):
        game.step()   # draw() doesn't change the game (its shake has its own random numbers)
    out, combo = [], 0
    for f, kind in game.events:
        if kind == "catch":
            combo += 1
        elif kind == "hit":
            combo = 0
        out.append((f / FPS, kind, combo))
    return out


def pick_reactions(moments, g, durs) -> list[tuple[float, str]]:
    """Hits first ('no'), then catches that make a streak of 4, 8, 12... ('yes'), then near misses ('phew');
    each kept only if its clip fits with min_gap of quiet either side of every other reaction."""
    longest = {k: max(durs[n] for n in g[k]) for k in ("yes", "no", "phew")}
    cands = [(t, "no", 3) for t, k, _ in moments if k == "hit"]
    cands += [(t, "yes", 2) for t, k, c in moments if k == "catch" and c >= 4 and c % 4 == 0]
    cands += [(t, "phew", 1) for t, k, _ in moments if k == "close"]
    cands.sort(key=lambda c: (-c[2], c[0]))
    picked: list[tuple[float, float, str]] = []
    for t, kind, _ in cands:
        s, e = t, t + g["react_delay"] + longest[kind] + 1.3   # +1.3: the body prompt may switch up to a chunk late
        if s < g["first"] or e > g["seconds"] - 1.0:
            continue
        if all(e + g["min_gap"] <= ps or s >= pe + g["min_gap"] for ps, pe, _ in picked):
            picked.append((s, e, kind))
    return sorted((s, k) for s, _, k in picked)


def self_focus(b: "Builder") -> str:
    return b.spec["game"]["focus"]


def parse_seeds(text: str) -> list[int]:
    a, _, b = text.partition("-")
    return list(range(int(a), int(b or a) + 1))


def cmd_game_search(a) -> None:
    spec = json.loads(SPEC.read_text())
    g = spec["game"]
    durs = {n: a.guess for n in g["yes"] + g["no"] + g["phew"]}
    if a.fish:
        b = Builder(json.loads(Path(a.fish).read_text()))
        durs = {n: seconds_of(b.fish_path(n)) for n in durs}
    for seed in parse_seeds(a.seeds):
        m = game_moments(seed, g["seconds"])
        p = pick_reactions(m, g, durs)
        kinds = [k for _, k in p]
        n = {k: kinds.count(k) for k in ("yes", "no", "phew")}
        ok = n["yes"] >= 2 and n["no"] >= 2 and n["phew"] >= 1
        if ok or a.verbose:
            print(f"game seed {seed}: {len(p)} reactions {n}  " + " ".join(f"{t:.1f}{k[0]}" for t, k in p)
                  + f"   ({sum(1 for _, k, _ in m if k == 'catch')} catches, {sum(1 for _, k, _ in m if k == 'hit')} hits,"
                  f" {sum(1 for _, k, _ in m if k == 'close')} near misses)")


def cmd_build(a) -> None:
    fish = json.loads(Path(a.fish).read_text()) if a.fish else {}
    b = Builder(fish)
    only = set(a.only.split(",")) if a.only else None
    tmp = ROOT / "inputs"
    built = []
    for v in b.spec["videos"]:
        if not only or v["name"] in only:
            built.append(b.build_video(v, tmp))
    if a.game_seed is not None and (not only or b.spec["game"]["name"] in only):
        gc = b.game_clip(a.game_seed)
        placed = b.place_audio(gc, tmp)
        total = gc["length"]
        starts = chunk_starts(total)
        steps = [gc["steps"][0]]
        for st in gc["steps"][1:]:
            if "t_after" not in st:
                continue
            ev, au = st["t_after"], placed[st["_audio"]]
            k = k_down(starts, au["start"])
            if starts[k] < ev - 0.3:
                k = k_after(starts, ev - 0.3)
            k_back = max(k + 2, k_after(starts, au["end"] + 0.3))
            steps.append({"k": k, "do": st["do"], "speaking": True})
            steps.append({"k": k_back, "do": self_focus(b)})
        gc["steps"] = steps
        entries = b.schedule(gc, placed, total)
        b.write(gc, placed, entries, total)
        (ROOT / "inputs" / f"{gc['name']}_game.json").write_text(json.dumps(
            {"game_seed": a.game_seed, "reactions": [{"t": p["start"] - b.spec["game"]["react_delay"], "clip": p["name"]} for p in placed]}, indent=1) + "\n")
        built.append(gc)
    lines = ["# Session 10b (2026-12-24): exploration, built by scripts/explore.py from inputs/s10x_spec.json.",
             "# Skip fix on (3 tries, back-up); the mouth check on the clips with a voice (not the crunch clip).",
             "# Test only. The phone picture is one of David's six (test only); the desk picture is persona51."]
    for c in built:
        pic = b.spec["pictures"][c["picture"]]
        for s in c["seeds"]:
            run = c["name"] if s == c["seeds"][0] else f"{c['name']}_s{s}"
            extra = f"--prompt-schedule {POD}/{c['name']}.json --seed {s} --redo-skips 3 --redo-skips-backup"
            if c.get("mouth"):
                extra += " --redo-mouth-cmd /workspace/scripts/mouth_helper.sh"
            if pic["extra"]:
                extra += " " + pic["extra"]
            lines.append(f"{run} | {pic['path']} | {POD}/{c['name']}.wav | {POD}/{c['name']}.txt | {extra}")
    if not only:
        (ROOT / "batches" / "session10b.txt").write_text("\n".join(lines) + "\n")
        print(f"wrote batches/session10b.txt: {len(lines) - 3} runs")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build"); p.add_argument("--fish"); p.add_argument("--only"); p.add_argument("--game-seed", type=int)
    p = sub.add_parser("game-search"); p.add_argument("--seeds", default="1-300"); p.add_argument("--guess", type=float, default=1.3); p.add_argument("--fish")
    p.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    {"build": cmd_build, "game-search": cmd_game_search}[a.cmd](a)


if __name__ == "__main__":
    main()
