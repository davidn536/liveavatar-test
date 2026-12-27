"""Make IC-LoRA pose guide videos (OpenPose/DWPose style) from one picture plus a written motion script.

1. extract: reads the picture's pose with DWPose's whole-body model (dw-ll_ucoco_384.onnx, Apache-2.0,
   yzd-v/DWPose on Hugging Face, sha256 checked on download) on the CPU. The person fills the frame, so the
   whole picture is the person box (no detector needed).
2. render: draws the pose the way DWPose / controlnet_aux draw it (ControlNet 1.1 colors: limbs at 0.6
   brightness with stick width 4, keypoints radius 4, hands as rainbow lines with blue dots), on black, and
   animates it with a named motion script. Face landmarks are left out on purpose: they would steer the
   mouth and fight the audio lip sync. The head is still placed by the nose, eyes and ears.
Outputs an H.264 mp4 at the output size and frame rate (the pipeline shrinks it to the guide size).

Usage:
  python -I pose_guide.py extract PICTURE OUT.json [--model dw-ll_ucoco_384.onnx]
  python -I pose_guide.py overlay PICTURE POSE.json OUT.jpg
  python -I pose_guide.py render POSE.json MOTION OUT.mp4 --width 448 --height 832 --frames 225 [--fps 25]
         [--ffmpeg PATH] [--sheet SHEET.jpg]
MOTION: still | hold | move  (see MOTIONS below)
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

THRESH = 0.3  # DWPose's visibility threshold
INPUT_W, INPUT_H = 288, 384
MEAN = np.array([123.675, 116.28, 103.53], dtype=np.float32)
STD = np.array([58.395, 57.12, 57.375], dtype=np.float32)

# OpenPose-18 index <- COCO-WholeBody index (neck = mean of the shoulders, index -1 here)
OP18_FROM_COCO = [0, -1, 6, 8, 10, 5, 7, 9, 12, 14, 16, 11, 13, 15, 2, 1, 4, 3]
LEFT_HAND = list(range(91, 112))
RIGHT_HAND = list(range(112, 133))

LIMB_SEQ = [[2, 3], [2, 6], [3, 4], [4, 5], [6, 7], [7, 8], [2, 9], [9, 10], [10, 11], [2, 12], [12, 13],
            [13, 14], [2, 1], [1, 15], [15, 17], [1, 16], [16, 18]]
COLORS = [[255, 0, 0], [255, 85, 0], [255, 170, 0], [255, 255, 0], [170, 255, 0], [85, 255, 0], [0, 255, 0],
          [0, 255, 85], [0, 255, 170], [0, 255, 255], [0, 170, 255], [0, 85, 255], [0, 0, 255], [85, 0, 255],
          [170, 0, 255], [255, 0, 255], [255, 0, 170], [255, 0, 85]]
HAND_EDGES = [[0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [0, 9], [9, 10], [10, 11],
              [11, 12], [0, 13], [13, 14], [14, 15], [15, 16], [0, 17], [17, 18], [18, 19], [19, 20]]


# ---------------------------------------------------------------- extraction
def _run_pose(session, rgb: np.ndarray, channel_order: str):
    h, w = rgb.shape[:2]
    cx, cy = w / 2, h / 2
    bw, bh = w * 1.25, h * 1.25  # DWPose pads the person box by 1.25
    aspect = INPUT_W / INPUT_H
    if bw > bh * aspect:
        bh = bw / aspect
    else:
        bw = bh * aspect
    s = INPUT_W / bw
    m = np.array([[s, 0, INPUT_W / 2 - s * cx], [0, s, INPUT_H / 2 - s * cy]], dtype=np.float32)
    img = rgb if channel_order == "rgb" else rgb[:, :, ::-1]
    crop = cv2.warpAffine(img, m, (INPUT_W, INPUT_H), flags=cv2.INTER_LINEAR).astype(np.float32)
    x = ((crop - MEAN) / STD).transpose(2, 0, 1)[None]
    simcc_x, simcc_y = session.run(None, {session.get_inputs()[0].name: x})
    sx = simcc_x.shape[-1] / INPUT_W  # simcc split ratio (2.0)
    xs = simcc_x[0].argmax(-1) / sx
    ys = simcc_y[0].argmax(-1) / sx
    scores = np.minimum(simcc_x[0].max(-1), simcc_y[0].max(-1))
    pts = np.stack([(xs - INPUT_W / 2) / s + cx, (ys - INPUT_H / 2) / s + cy], -1)  # back to picture pixels
    return pts, scores


def extract(picture: Path, out: Path, model: Path) -> None:
    import onnxruntime as ort

    bgr = cv2.imread(str(picture), cv2.IMREAD_COLOR)
    if bgr is None:
        sys.exit(f"cannot read {picture}")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    results = {order: _run_pose(session, rgb, order) for order in ("rgb", "bgr")}
    order = max(results, key=lambda o: float(np.mean(results[o][1][:23])))  # body+feet confidence
    pts, scores = results[order]
    h, w = rgb.shape[:2]
    data = {
        "picture": str(picture),
        "width": w,
        "height": h,
        "channel_order": order,
        "mean_body_score": {o: round(float(np.mean(r[1][:23])), 3) for o, r in results.items()},
        "keypoints": (pts / [w, h]).round(5).tolist(),  # normalized 0..1, COCO-WholeBody 133 points
        "scores": scores.round(4).tolist(),
    }
    out.write_text(json.dumps(data))
    vis = [i for i in range(17) if scores[i] > THRESH]
    print(f"{picture.name}: {order} input, body points visible: {vis}, "
          f"left hand {int((scores[91:112] > THRESH).sum())}/21, right hand {int((scores[112:133] > THRESH).sum())}/21")


# ---------------------------------------------------------------- pose model
def to_openpose(kps: np.ndarray, scores: np.ndarray):
    """-> body (18,2), body_vis (18,), hands [(21,2) x2], hands_vis [(21,) x2]; coordinates normalized."""
    body = np.zeros((18, 2))
    vis = np.zeros(18, bool)
    for i, c in enumerate(OP18_FROM_COCO):
        if c == -1:
            body[i] = (kps[5] + kps[6]) / 2
            vis[i] = scores[5] > THRESH and scores[6] > THRESH
        else:
            body[i] = kps[c]
            vis[i] = scores[c] > THRESH
    hands = [kps[LEFT_HAND].copy(), kps[RIGHT_HAND].copy()]
    # A hand is drawn only if its wrist is visible: with one hand out of frame, the model can place the
    # missing hand on top of the visible one, and the guide would then show two hands.
    hands_vis = [(scores[LEFT_HAND] > THRESH) & (scores[9] > THRESH), (scores[RIGHT_HAND] > THRESH) & (scores[10] > THRESH)]
    return body, vis, hands, hands_vis


def draw(width: int, height: int, body, vis, hands, hands_vis) -> np.ndarray:
    """RGB canvas, drawn like controlnet_aux's draw_bodypose / draw_handpose (ControlNet 1.1)."""
    canvas = np.zeros((height, width, 3), np.uint8)
    stick = 4
    for (a, b), color in zip(LIMB_SEQ, COLORS):
        a, b = a - 1, b - 1
        if not (vis[a] and vis[b]):
            continue
        y = np.array([body[a][0], body[b][0]]) * width
        x = np.array([body[a][1], body[b][1]]) * height
        length = math.hypot(x[0] - x[1], y[0] - y[1])
        angle = math.degrees(math.atan2(x[0] - x[1], y[0] - y[1]))
        poly = cv2.ellipse2Poly((int(np.mean(y)), int(np.mean(x))), (int(length / 2), stick), int(angle), 0, 360, 1)
        cv2.fillConvexPoly(canvas, poly, [int(c * 0.6) for c in color])
    for i, color in enumerate(COLORS):
        if vis[i]:
            cv2.circle(canvas, (int(body[i][0] * width), int(body[i][1] * height)), 4, color, thickness=-1)
    for hand, hv in zip(hands, hands_vis):
        for ie, (a, b) in enumerate(HAND_EDGES):
            if hv[a] and hv[b]:
                hsv = np.uint8([[[int(180 * ie / len(HAND_EDGES)), 255, 255]]])
                color = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)[0, 0].tolist()
                p1 = (int(hand[a][0] * width), int(hand[a][1] * height))
                p2 = (int(hand[b][0] * width), int(hand[b][1] * height))
                cv2.line(canvas, p1, p2, color, thickness=2)
        for i in range(21):
            if hv[i]:
                cv2.circle(canvas, (int(hand[i][0] * width), int(hand[i][1] * height)), 4, (0, 0, 255), thickness=-1)
    return canvas


def fit_to_frame(kps: np.ndarray, src_w: int, src_h: int, dst_w: int, dst_h: int) -> np.ndarray:
    """Normalized picture coordinates -> normalized coordinates after resize-and-center-crop to dst."""
    scale = max(dst_w / src_w, dst_h / src_h)
    nw, nh = src_w * scale, src_h * scale
    x = (kps[:, 0] * nw - (nw - dst_w) / 2) / dst_w
    y = (kps[:, 1] * nh - (nh - dst_h) / 2) / dst_h
    return np.stack([x, y], -1)


# ---------------------------------------------------------------- motion scripts
def ease(t: float, t0: float, t1: float) -> float:
    """0 before t0, 1 after t1, smooth in between."""
    if t <= t0:
        return 0.0
    if t >= t1:
        return 1.0
    u = (t - t0) / (t1 - t0)
    return u * u * (3 - 2 * u)


HEAD = [0, 14, 15, 16, 17]  # nose, eyes, ears
TORSO = [1, 2, 5]           # neck, shoulders
ARMS = [3, 4, 6, 7]


def _rotate(points: np.ndarray, center: np.ndarray, deg: float, aspect: float) -> np.ndarray:
    # rotate in pixel space (aspect = height / width of the normalized frame)
    p = (points - center) * [1, aspect]
    r = math.radians(deg)
    p = p @ np.array([[math.cos(r), math.sin(r)], [-math.sin(r), math.cos(r)]])
    return p / [1, aspect] + center


# (elbow, wrist, hand) per arm: OpenPose-18 body indices and the hands list index (0 = her left, 1 = her right)
FOREARMS = ((3, 4, 1), (6, 7, 0))
FOREARM_TURN_DEG = 27.0


def pose_at(t: float, motion: str, body, hands, aspect: float):
    """Pose at time t (s). Offsets are in normalized units (fraction of width / height)."""
    body = body.copy()
    hands = [h.copy() for h in hands]
    if motion == "still":
        return body, hands
    # hold: breathing (shoulders, arms and hands rise and fall 3 px at 448x832, 4 s period) and a slow
    # head sway (3 px, 6 s period). Small on purpose: alive, not still, and nothing new.
    breathe = 0.0035 * math.sin(2 * math.pi * t / 4.0)
    sway = 0.007 * math.sin(2 * math.pi * t / 6.0)
    body[TORSO + ARMS, 1] += breathe
    for h in hands:
        h[:, 1] += breathe
    body[HEAD, 0] += sway
    body[1, 0] += sway / 2
    if motion == "hold":
        return body, hands
    if motion == "move":
        # 3.0-4.0 s: the hand comes down from the collarbone toward the desk, the forearm and hand turning
        # FOREARM_TURN_DEG about the elbow as one rigid piece (no stretched forearm, no bent wrist), and the head
        # tilts 10 degrees toward her shoulder; held until 6.0 s; 6.0-7.0 s: both return.
        k = ease(t, 3.0, 4.0) - ease(t, 6.0, 7.0)
        for elbow, wrist, hand in FOREARMS:
            pts = np.vstack([body[[wrist]], hands[hand]])
            lower = _rotate(body[[wrist]], body[elbow], 1.0, aspect)[0, 1] > body[wrist, 1]
            pts = _rotate(pts, body[elbow], (1 if lower else -1) * FOREARM_TURN_DEG * k, aspect)
            body[wrist], hands[hand] = pts[0], pts[1:]
        body[HEAD] = _rotate(body[HEAD], body[1], 10 * k, aspect)
        return body, hands
    raise ValueError(f"unknown motion {motion!r}")


MOTIONS = ("still", "hold", "move")


def render(pose_json: Path, motion: str, out: Path, width: int, height: int, frames: int, fps: float,
           ffmpeg: str, sheet: Path | None) -> None:
    data = json.loads(pose_json.read_text())
    kps = fit_to_frame(np.array(data["keypoints"]), data["width"], data["height"], width, height)
    body, vis, hands, hands_vis = to_openpose(kps, np.array(data["scores"]))
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
           "-r", str(fps), "-i", "-", "-c:v", "libx264rgb", "-crf", "0", "-pix_fmt", "rgb24", str(out)]
    # Lossless RGB H.264: 4:2:0 would halve the colour resolution of the 2-px hand lines and the limb colour codes.
    # Browsers may not play it; it is for the model, which decodes it with PyAV (frame.to_rgb()).
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    picks = {}
    for f in range(frames):
        b, hs = pose_at(f / fps, motion, body, hands, height / width)
        img = draw(width, height, b, vis, hs, hands_vis)
        proc.stdin.write(img.tobytes())
        if f % max(1, frames // 8) == 0:
            picks[f] = img
    proc.stdin.close()
    if proc.wait() != 0:
        sys.exit("ffmpeg failed")
    if sheet is not None:
        tiles = []
        for f, img in picks.items():
            tile = cv2.resize(img, (width // 2, height // 2))
            cv2.putText(tile, f"{f / fps:.1f}s", (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
            tiles.append(tile)
        cv2.imwrite(str(sheet), cv2.cvtColor(np.hstack(tiles), cv2.COLOR_RGB2BGR))
    print(f"{out.name}: {motion}, {frames} frames at {fps:g} fps, {width}x{height}; "
          f"body points drawn: {int(vis.sum())}/18, hand points: {[int(v.sum()) for v in hands_vis]}")


def overlay(picture: Path, pose_json: Path, out: Path) -> None:
    data = json.loads(pose_json.read_text())
    bgr = cv2.imread(str(picture))
    h, w = bgr.shape[:2]
    body, vis, hands, hands_vis = to_openpose(np.array(data["keypoints"]), np.array(data["scores"]))
    skel = draw(w, h, body, vis, hands, hands_vis)
    mask = skel.sum(-1) > 0
    out_img = bgr.copy()
    out_img[mask] = cv2.cvtColor(skel, cv2.COLOR_RGB2BGR)[mask]
    cv2.imwrite(str(out), cv2.resize(out_img, (w * 600 // h, 600)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("picture", type=Path)
    e.add_argument("out", type=Path)
    e.add_argument("--model", type=Path, default=Path(__file__).resolve().parents[1] / "localcheck/models/dw-ll_ucoco_384.onnx")
    o = sub.add_parser("overlay")
    o.add_argument("picture", type=Path)
    o.add_argument("pose", type=Path)
    o.add_argument("out", type=Path)
    r = sub.add_parser("render")
    r.add_argument("pose", type=Path)
    r.add_argument("motion", choices=MOTIONS)
    r.add_argument("out", type=Path)
    r.add_argument("--width", type=int, required=True)
    r.add_argument("--height", type=int, required=True)
    r.add_argument("--frames", type=int, required=True)
    r.add_argument("--fps", type=float, default=25.0)
    r.add_argument("--ffmpeg", default="ffmpeg")
    r.add_argument("--sheet", type=Path, default=None)
    a = ap.parse_args()
    if a.cmd == "extract":
        extract(a.picture, a.out, a.model)
    elif a.cmd == "overlay":
        overlay(a.picture, a.pose, a.out)
    else:
        render(a.pose, a.motion, a.out, a.width, a.height, a.frames, a.fps, a.ffmpeg, a.sheet)


if __name__ == "__main__":
    main()
