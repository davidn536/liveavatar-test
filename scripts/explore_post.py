#!/usr/bin/env python3
"""Session 10b viewing copies and descriptions for the exploration videos (2026-12-24).

  FFMPEG=... localcheck/venv/bin/python -I scripts/explore_post.py timeline inputs/s10x_get_up.json
      one line per prompt (calm stretches left out), for the gallery description
  FFMPEG=... localcheck/venv/bin/python -I scripts/explore_post.py cards runs/RUN [--schedule inputs/s10x_reactions_pointing.json]
      writes runs/RUN/video_point_cards.mp4: while she points (the point_* prompts), a placeholder card sits where she
      should be pointing (top right, top left, bottom), standing in for a screenshot edited in later
  FFMPEG=... localcheck/venv/bin/python -I scripts/explore_post.py camstart runs/RUN [--from 0.8 --to 5.0]
      writes runs/RUN/video_camstart.mp4: the video from the frame in that window most unlike a normal frame (her hand over the lens) on,
      so it opens the way a phone stream does when she turns the camera on

The cards and the cut use the run's own video.mp4 and keep its sound. Every copy keeps the "AI" labelling of the
gallery; the cards say "placeholder".
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
CARDS = {  # key -> (x, y, w, h) as expressions of the frame size W, H
    "point_ur": ("W-w-14", "14", 0.40, 0.15),
    "point_ul": ("14", "14", 0.40, 0.15),
    "point_down": ("(W-w)/2", "H-h-14", 0.48, 0.15),
}


def load_schedule(path):
    d = json.load(open(path))
    return d if isinstance(d, list) else d["schedule"]


def spans(schedule, keys):
    """(key, start, end) for each entry whose key is in keys; the end is the next entry's time."""
    out = []
    for i, e in enumerate(schedule):
        if e.get("key") in keys:
            end = schedule[i + 1]["t"] if i + 1 < len(schedule) else None
            out.append((e["key"], float(e["t"]), end))
    return out


def fmt_t(t):
    t = float(t)
    return f"{int(t // 60)}:{t % 60:04.1f}" if t >= 60 else f"{t:.1f} s"


def cmd_timeline(a):
    rows = [e for e in load_schedule(a.schedule) if not e.get("label", "").startswith("calm")]
    print("; ".join(f"{fmt_t(e['t'])} {e['label']}" for e in rows))


def probe_size(video):
    ffprobe = str(Path(FFMPEG).with_name("ffprobe")) if os.sep in FFMPEG else "ffprobe"
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                          "-of", "json", str(video)], capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    n, d = s["r_frame_rate"].split("/")
    return int(s["width"]), int(s["height"]), float(n) / float(d)


def cmd_cards(a):
    run = Path(a.run)
    video = run / "video.mp4"
    W, H, fps = probe_size(video)
    filters = []
    for key, t0, t1 in spans(load_schedule(a.schedule), CARDS):
        if t1 is None:
            continue
        xe, ye, fw, fh = CARDS[key]
        w, h = int(W * fw) // 2 * 2, int(H * fh) // 2 * 2
        x = xe.replace("W", str(W)).replace("w", str(w))
        y = ye.replace("H", str(H)).replace("h", str(h))
        x, y = int(eval(x, {})), int(eval(y, {}))  # simple arithmetic on our own constants
        on = f"enable='between(t,{t0:.2f},{t1:.2f})'"
        filters += [
            f"drawbox=x={x}:y={y}:w={w}:h={h}:color=white@0.85:t=fill:{on}",
            f"drawbox=x={x}:y={y}:w={w}:h={h}:color=0xff4fa3@1:t=4:{on}",
            f"drawtext=fontfile={FONT}:text='SCREENSHOT':fontsize={max(14, w // 9)}:fontcolor=0x333333:"
            f"x={x}+({w}-text_w)/2:y={y}+{h}/2-text_h:{on}",
            f"drawtext=fontfile={FONT}:text='(placeholder)':fontsize={max(11, w // 14)}:fontcolor=0x777777:"
            f"x={x}+({w}-text_w)/2:y={y}+{h}/2+6:{on}",
        ]
        print(f"card {key}: {t0:.2f}-{t1:.2f} s at x={x} y={y} {w}x{h}")
    if not filters:
        sys.exit("no point_* prompts in the schedule")
    out = run / "video_point_cards.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(video), "-vf", ",".join(filters), "-c:v", "libx264",
                    "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart",
                    str(out)], check=True)
    print(f"wrote {out}")


def cmd_camstart(a):
    """Her hand over the lens can be dark or brightly lit, so look for the frame that differs most from a normal frame
    taken after her hand has left (--ref, default 6.0 s), within the window --from..--to."""
    run = Path(a.run)
    video = run / "video.mp4"
    W, H, fps = probe_size(video)
    w, h = 56, int(56 * H / W) // 2 * 2
    raw = subprocess.run([FFMPEG, "-v", "error", "-t", str(max(a.to, a.ref) + 1), "-i", str(video), "-vf",
                          f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w).astype(np.float32)
    t = np.arange(len(frames)) / fps
    ref = frames[int(round(a.ref * fps))]
    diff = np.abs(frames - ref).mean(axis=(1, 2))
    win = (t >= a.frm) & (t <= a.to)
    # her hand can hover in front of the lens for a while: start at the last heavily covered frame before she pulls
    # it away (within 85% of the biggest difference), so the opening is covered, then reveals her
    idx = np.flatnonzero(win)
    i = int(idx[diff[idx] >= 0.85 * diff[idx].max()][-1])
    base = float(np.median(diff[: int(fps * 0.8)]))  # before she reaches: just her normal movement
    ratio = float(diff[i] / max(base, 1e-6))
    print(f"last heavily covered frame in {a.frm}-{a.to} s: {i} ({t[i]:.2f} s), difference from the {a.ref} s frame {diff[i]:.1f} "
          f"vs {base:.1f} in the first 0.8 s ({ratio:.1f}x)" + ("" if ratio >= 3 else "  NOTE: her hand may not cover the lens"))
    out = run / "video_camstart.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{t[i]:.3f}", "-i", str(video), "-c:v", "libx264", "-crf", "18",
                    "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                    str(out)], check=True)
    json.dump({"start_s": round(float(t[i]), 3), "frame": i, "difference_ratio": round(ratio, 2)},
              open(run / "camstart.json", "w"))
    print(f"wrote {out}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("timeline"); s.add_argument("schedule")
    s = sub.add_parser("cards"); s.add_argument("run"); s.add_argument("--schedule", default="inputs/s10x_reactions_pointing.json")
    s = sub.add_parser("camstart"); s.add_argument("run")
    s.add_argument("--from", dest="frm", type=float, default=0.8); s.add_argument("--to", type=float, default=5.0)
    s.add_argument("--ref", type=float, default=6.0)
    a = p.parse_args()
    {"timeline": cmd_timeline, "cards": cmd_cards, "camstart": cmd_camstart}[a.cmd](a)


if __name__ == "__main__":
    main()
