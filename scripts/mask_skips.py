"""Cover the skips in a generated clip with a short freeze, like a phone livestream hiccup.

David (2026-12-23): skips ruin immersion. Option 2 (redo the piece with another seed before it airs) is the real fix;
a freeze is the backup. This makes the freeze version of a finished clip so he can judge how it looks.

A skip is a one-frame picture change (mean grey difference at 112x208) of at least --min-change and more than 3x
the median of the 10 frames around it: the same rule as scripts/seam_check.py, which caught every skip David named
in Session 8. When the fast change runs on for a few frames (a lurch or a hand sweep), the freeze is stretched to
cover it.

The freeze holds the last good frame from --pre frames before the skip until --post frames after it (3 + 9 = 12
frames, 0.48 s, by default), then the clip carries on from where it is by then. The voice is untouched: it keeps
playing through the freeze, as on a real stream.

Writes, in the run folder:
  video_masked.mp4            the clip as a viewer would see it
  video_masked_captioned.mp4  if video_captioned.mp4 exists: only the video half freezes; the caption panel keeps
                              running and says when a freeze is on
  masked_skips.json           what was frozen and why

Usage: FFMPEG=/path/to/ffmpeg localcheck/venv/bin/python -I scripts/mask_skips.py runs/RUN [--min-change 6]
"""
import argparse
import json
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np


def changes(path: Path) -> np.ndarray:
    cap = cv2.VideoCapture(str(path))
    d, prev = [], None
    while True:
        ok, f = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(cv2.resize(f, (112, 208)), cv2.COLOR_BGR2GRAY).astype(float)
        d.append(np.abs(g - prev).mean() if prev is not None else 0.0)
        prev = g
    cap.release()
    return np.array(d)


def find_freezes(d: np.ndarray, min_change: float, pre: int, post: int):
    n, hits = len(d), []
    for i in range(2, n):
        ctx = np.concatenate([d[max(1, i - 5):i], d[i + 1:i + 6]])
        if d[i] >= min_change and d[i] > 3 * np.median(ctx):
            if hits and i - hits[-1] <= 2:
                continue
            hits.append(i)
    freezes = []
    for i in hits:
        base = np.median(d[max(1, i - 30):max(2, i - 5)])
        end = i
        while end + 1 < n and end - i < 25 and d[end + 1] > max(4.0, 2.5 * base):
            end += 1
        s, e = max(1, i - pre), min(n, max(i + post, end + 3))
        if freezes and s - freezes[-1]["end"] < 10:  # two skips close together: one longer freeze
            freezes[-1]["end"] = e
            freezes[-1]["skips"].append(i)
            freezes[-1]["change"] = max(freezes[-1]["change"], float(d[i]))
        else:
            freezes.append({"start": s, "end": e, "skips": [i], "change": float(d[i])})
    return freezes


def write(src: Path, out: Path, freezes, region_w, label, ffmpeg: str):
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS)
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps),
           "-i", "-", "-i", str(src), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-crf", "16",
           "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    k, held, i = 0, None, 0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        while k < len(freezes) and i >= freezes[k]["end"]:
            k += 1
        frozen = k < len(freezes) and freezes[k]["start"] <= i < freezes[k]["end"]
        if frozen:
            f[:, :region_w] = held[:, :region_w]
            if label:
                dur = (freezes[k]["end"] - freezes[k]["start"]) / fps
                cv2.putText(f, f"SKIP MASKED: picture frozen {dur:.2f} s", (region_w + 24, 600),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (60, 90, 255), 2, cv2.LINE_AA)
        else:
            held = f.copy()
        p.stdin.write(f.tobytes())
        i += 1
    cap.release()
    p.stdin.close()
    if p.wait() != 0:
        raise SystemExit(f"ffmpeg failed writing {out}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("--min-change", type=float, default=6.0)
    ap.add_argument("--pre", type=int, default=3)
    ap.add_argument("--post", type=int, default=9)
    a = ap.parse_args()
    ffmpeg = os.environ.get("FFMPEG", "ffmpeg")
    video = a.run / "video.mp4"
    fps = cv2.VideoCapture(str(video)).get(cv2.CAP_PROP_FPS)
    d = changes(video)
    freezes = find_freezes(d, a.min_change, a.pre, a.post)
    total = sum(f["end"] - f["start"] for f in freezes) / fps
    write(video, a.run / "video_masked.mp4", freezes, 10 ** 6, False, ffmpeg)
    cap_src = a.run / "video_captioned.mp4"
    if cap_src.is_file():
        write(cap_src, a.run / "video_masked_captioned.mp4", freezes, int(cv2.VideoCapture(str(video)).get(cv2.CAP_PROP_FRAME_WIDTH)), True, ffmpeg)
    report = {"run": a.run.name, "min_change": a.min_change, "pre_frames": a.pre, "post_frames": a.post,
              "freezes": [{"from_s": round(f["start"] / fps, 2), "to_s": round(f["end"] / fps, 2),
                           "skips_at_s": [round(i / fps, 2) for i in f["skips"]], "biggest_change": round(f["change"], 1)}
                          for f in freezes],
              "frozen_s": round(total, 2), "duration_s": round(len(d) / fps, 2)}
    (a.run / "masked_skips.json").write_text(json.dumps(report, indent=2))
    print(f"{a.run.name}: {len(freezes)} freeze(s), {total:.1f} s frozen in {len(d) / fps:.0f} s: "
          + ", ".join(f"{f['from_s']}-{f['to_s']}" for f in report["freezes"]))


if __name__ == "__main__":
    main()
