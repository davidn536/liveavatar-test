"""Does a generated video follow a pose guide? Reads her pose in sampled frames with DWPose (CPU) and compares
it to the guide's pose at the same moment (pose_guide.py's motion script, so no guide video needs decoding).

Tracked points (normalized 0..1 of width/height): the visible hand's centre (mean of its confident points), the
nose, and the neck (mean of the shoulders). Reports, per tracked point, the mean distance to the guide in
pixels, and for the hand its height over time next to the guide's, so a dropped/raised hand is plain to see.
Works for unguided runs too (then it shows how far a run strays from the guide's pose).

Usage: python -I pose_follow.py VIDEO POSE.json MOTION OUT.json [--every 0.2] [--model dw-ll_ucoco_384.onnx]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pose_guide as pg  # noqa: E402


def hand_center(hand: np.ndarray, vis: np.ndarray):
    return hand[vis].mean(0) if vis.sum() >= 5 else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("pose", type=Path)
    ap.add_argument("motion", choices=pg.MOTIONS)
    ap.add_argument("out", type=Path)
    ap.add_argument("--every", type=float, default=0.2)
    ap.add_argument("--model", type=Path,
                    default=Path(__file__).resolve().parents[1] / "localcheck/models/dw-ll_ucoco_384.onnx")
    a = ap.parse_args()
    import onnxruntime as ort

    session = ort.InferenceSession(str(a.model), providers=["CPUExecutionProvider"])
    cap = cv2.VideoCapture(str(a.video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    data = json.loads(a.pose.read_text())
    kps = pg.fit_to_frame(np.array(data["keypoints"]), data["width"], data["height"], W, H)
    g_body, g_vis, g_hands, g_hvis = pg.to_openpose(kps, np.array(data["scores"]))
    g_hand_idx = int(np.argmax([v.sum() for v in g_hvis]))  # the guide's visible hand
    step = max(1, round(a.every * fps))
    rows, f = [], 0
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        if f % step == 0:
            t = f / fps
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            pts, sc = pg._run_pose(session, rgb, data.get("channel_order", "rgb"))
            body, vis, hands, hvis = pg.to_openpose(pts / [W, H], sc)
            gb, gh = pg.pose_at(t, a.motion, g_body, g_hands, H / W)
            row = {"t": round(t, 2)}
            gh_c = hand_center(gh[g_hand_idx], g_hvis[g_hand_idx])
            # her hand: the detected hand nearest the guide's hand (either side), if confidently seen
            cands = [hand_center(hands[i], hvis[i]) for i in (0, 1)]
            cands = [c for c in cands if c is not None]
            if gh_c is not None:
                row["guide_hand"] = gh_c.round(4).tolist()
                if cands:
                    c = min(cands, key=lambda c: np.linalg.norm((c - gh_c) * [W, H]))
                    row["hand"] = c.round(4).tolist()
                    row["hand_err_px"] = round(float(np.linalg.norm((c - gh_c) * [W, H])), 1)
            for name, idx in (("nose", 0), ("neck", 1)):
                if vis[idx] and g_vis[idx]:
                    row[name + "_err_px"] = round(float(np.linalg.norm((body[idx] - gb[idx]) * [W, H])), 1)
            rows.append(row)
        f += 1
    cap.release()

    def mean_of(key, t0=0.0, t1=1e9):
        v = [r[key] for r in rows if key in r and t0 <= r["t"] < t1]
        return (round(float(np.mean(v)), 1), len(v)) if v else (None, 0)

    summary = {
        "video": str(a.video), "motion": a.motion, "size": f"{W}x{H}", "samples": len(rows),
        "hand_seen": sum("hand" in r for r in rows),
        "hand_err_px_mean": mean_of("hand_err_px")[0],
        "nose_err_px_mean": mean_of("nose_err_px")[0],
        "neck_err_px_mean": mean_of("neck_err_px")[0],
    }
    if a.motion == "move":  # the guide's hand is down 4.0-6.0 s and at the collarbone before 3 s and after 7 s
        summary["hand_err_px_before_3s"] = mean_of("hand_err_px", 0, 3)[0]
        summary["hand_err_px_down_4_6s"] = mean_of("hand_err_px", 4, 6)[0]
        summary["hand_err_px_after_7s"] = mean_of("hand_err_px", 7)[0]
        down = [r["hand"][1] for r in rows if "hand" in r and 4 <= r["t"] < 6]
        up = [r["hand"][1] for r in rows if "hand" in r and r["t"] < 3]
        summary["hand_drop_px"] = round((np.mean(down) - np.mean(up)) * H, 1) if down and up else None
        g_down = [r["guide_hand"][1] for r in rows if "guide_hand" in r and 4 <= r["t"] < 6]
        g_up = [r["guide_hand"][1] for r in rows if "guide_hand" in r and r["t"] < 3]
        summary["guide_hand_drop_px"] = round((np.mean(g_down) - np.mean(g_up)) * H, 1) if g_down and g_up else None
    a.out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    print(json.dumps(summary))
    print(" t(s)  hand y (her / guide)   hand err px  nose err px")
    for r in rows[:: max(1, len(rows) // 25)]:
        hy = f"{r['hand'][1]:.3f}" if "hand" in r else "  -  "
        gy = f"{r['guide_hand'][1]:.3f}" if "guide_hand" in r else "  -  "
        print(f"{r['t']:5.1f}  {hy} / {gy}        {r.get('hand_err_px', '-'):>6}      {r.get('nose_err_px', '-'):>6}")


if __name__ == "__main__":
    main()
