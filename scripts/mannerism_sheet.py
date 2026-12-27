"""One labelled row of stills per scheduled prompt, to check by eye whether she did what each prompt asked.

For every schedule entry that isn't the calm base prompt: a still just before it (0.3 s before its switch),
three during it (25/50/90% of its window) and one 1.5 s after it ends. Times come from the run's own log
(the real switch times), labels from the schedule file.

Usage: localcheck/venv/bin/python -I scripts/mannerism_sheet.py runs/RUN [--all]   (--all: include calm entries)
Writes runs/RUN/mannerisms.jpg.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from burst_finder import schedule_of  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--scale", type=float, default=0.3)
    a = ap.parse_args()
    run = a.run.resolve()
    sched = schedule_of(run)
    if not sched:
        sys.exit("no prompt schedule in this run")
    cap = cv2.VideoCapture(str(run / "video.mp4"))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    w, h = int(W * a.scale), int(H * a.scale)
    duration = n / fps

    def frame_at(t):
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(n - 1, int(round(t * fps)))))
        ok, img = cap.read()
        return cv2.resize(img, (w, h)) if ok else np.zeros((h, w, 3), np.uint8)

    rows = []
    for i, (start, key, label) in enumerate(sched):
        if key == "calm" and not a.all:
            continue
        end = sched[i + 1][0] if i + 1 < len(sched) else duration
        times = [("before", start - 0.3), ("25%", start + 0.25 * (end - start)), ("50%", start + 0.5 * (end - start)),
                 ("90%", start + 0.9 * (end - start)), ("after", min(duration - 0.05, end + 1.5))]
        tiles = []
        for tag, t in times:
            img = frame_at(max(0.0, t))
            cv2.putText(img, f"{tag} {t:.1f}s", (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
            tiles.append(img)
        strip = np.hstack(tiles)
        bar = np.full((22, strip.shape[1], 3), 30, np.uint8)
        cv2.putText(bar, f"{start:.2f}-{end:.2f} s  {label}", (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (120, 220, 255), 1,
                    cv2.LINE_AA)
        rows.append(np.vstack([bar, strip]))
    cap.release()
    out = run / "mannerisms.jpg"
    cv2.imwrite(str(out), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"wrote {out} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
