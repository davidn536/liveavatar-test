#!/usr/bin/env python3
"""Compare a --redo-skips rerun with the run it repeats (same inputs and seed).

Until the first chunk the redo changed, the two videos should be the same picture (only mp4 encoding noise), so
the first frame where they part shows whether the rerun is a true repeat. Prints that time, the redone chunks
from the rerun's redo_skips.json, and the mean picture difference per stretch.

  localcheck/venv/bin/python -I scripts/compare_redo.py runs/OLD runs/NEW [--tol 2.0]
"""
import argparse, json, sys
from pathlib import Path
import cv2
import numpy as np


def small_gray(path: Path):
    cap = cv2.VideoCapture(str(path))
    out = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        out.append(cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (112, 208), interpolation=cv2.INTER_AREA).astype(np.float32))
    return np.stack(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("old"); ap.add_argument("new")
    ap.add_argument("--tol", type=float, default=2.0, help="mean grey difference that counts as different")
    a = ap.parse_args()
    old, new = Path(a.old), Path(a.new)
    A, B = small_gray(old / "video.mp4"), small_gray(new / "video.mp4")
    n = min(len(A), len(B))
    d = np.abs(A[:n] - B[:n]).mean(axis=(1, 2))
    fps = 25.0
    diff = np.nonzero(d > a.tol)[0]
    rep = json.loads((new / "redo_skips.json").read_text()) if (new / "redo_skips.json").exists() else None
    redone = [c for c in (rep or {}).get("chunks", []) if len(c["tries"]) > 1 or c["kept_try"] != 0]
    first_redo = min((c["from_s"] for c in redone), default=None)
    print(f"frames: old {len(A)}, new {len(B)}")
    print(f"first frame that differs (> {a.tol}): " + (f"{diff[0] / fps:.2f} s (frame {diff[0]})" if diff.size else "none"))
    print(f"first redone chunk starts: " + (f"{first_redo:.2f} s" if first_redo is not None else "no redo"))
    print(f"mean diff before {diff[0] / fps if diff.size else n / fps:.2f} s: {d[:diff[0] if diff.size else n].mean():.3f}")
    if rep:
        print(f"redo report: {rep['chunks_checked']} chunks checked, {rep['chunks_with_a_skip_on_first_try']} flagged, "
              f"{rep['redo_tries']} redo tries, {rep['chunks_still_with_a_skip']} still with a skip, check time {rep['check_seconds']} s")
        for c in rep["chunks"]:
            print(f"  chunk {c['chunk']:4d} {c['from_s']:7.2f}-{c['to_s']:7.2f} s  scores " +
                  " / ".join(f"{t['score']:.1f}" for t in c["tries"]) + f"  kept try {c['kept_try']}")
    for s in range(0, n, 250):
        print(f"  {s / fps:6.1f}-{min(n, s + 250) / fps:6.1f} s: mean diff {d[s:s + 250].mean():6.2f}")


if __name__ == "__main__":
    main()
