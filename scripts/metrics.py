#!/usr/bin/env python3
"""Objective checks for one talking-avatar video. They back up the 1-5 scores; they don't replace them.

usage: python -I metrics.py <video.mp4> <reference_image> <out_dir> [--audio clip.wav] [--every 0.5]

Writes to out_dir:
  contact.jpg     12 frames spread over the whole video, with timestamps
  first_last.jpg  reference image | first frame | last frame
  faces.jpg       reference face, then her face at 8 moments (eyes, teeth, identity)
  hands.jpg       lower part of the frame at 8 moments (hands, keyboard)
  identity.png    face similarity to the reference over time (drift curve)
  background.png  background color shift and flicker over time
  mouth.png       mouth opening against the audio loudness
  per_frame.csv, metrics.json

Methods:
  identity   ArcFace (insightface buffalo_l) cosine similarity to the reference face, every --every s.
  background CIE76 delta-E of the mean Lab color of the two top corner regions against the first
             5 frames; flicker = mean absolute frame-to-frame change of lightness there.
  mouth      inner-lip gap / face height from 68 landmarks, every frame. Correlated with the
             audio loudness at lags of -10..+10 frames: lag > 0 means the mouth moves after the sound.
"""
import argparse
import csv
import json
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np

INSIGHTFACE_ROOT = os.environ.get("INSIGHTFACE_ROOT", "/workspace/.cache/insightface")


def load_face_models():
    from insightface.app import FaceAnalysis
    from insightface.app.common import Face
    app = FaceAnalysis(name="buffalo_l", root=INSIGHTFACE_ROOT,
                       allowed_modules=["detection", "recognition", "landmark_3d_68"],
                       providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    det, rec, lmk = app.det_model, app.models["recognition"], app.models["landmark_3d_68"]

    def analyze(img, want_embedding):
        bboxes, kpss = det.detect(img, max_num=1, metric="default")
        if bboxes is None or len(bboxes) == 0:
            return None
        face = Face(bbox=bboxes[0, :4], kps=None if kpss is None else kpss[0], det_score=float(bboxes[0, 4]))
        lmk.get(img, face)
        if want_embedding:
            rec.get(img, face)
        return face
    return analyze


def mouth_open(face):
    p = face.landmark_3d_68[:, :2]
    face_h = np.linalg.norm(p[8] - p[27])           # chin to top of nose
    return float(np.linalg.norm(p[66] - p[62]) / face_h) if face_h > 0 else np.nan


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


def corner_regions(frame):
    h, w = frame.shape[:2]
    rh, rw = int(0.30 * h), int(0.12 * w)
    return [frame[:rh, :rw], frame[:rh, w - rw:]]


def lab_mean(region):
    lab = cv2.cvtColor(region.astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)
    return lab.reshape(-1, 3).mean(axis=0)


def audio_envelope(path, fps, n_frames):
    """Loudness (dB) of the audio during each video frame, from any file ffmpeg can read."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size == 0:
        return None
    hop = 16000 / fps
    env = np.full(n_frames, -80.0, dtype=np.float32)
    for i in range(n_frames):
        seg = x[int(i * hop): int((i + 1) * hop)]
        if seg.size:
            env[i] = 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-4)
    return env


def lagged_corr(mouth, env, max_lag=10):
    out = {}
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            m, a = mouth[lag:], env[: len(env) - lag]
        else:
            m, a = mouth[:lag], env[-lag:]
        ok = ~np.isnan(m) & ~np.isnan(a)
        if ok.sum() > 50 and np.std(m[ok]) > 0 and np.std(a[ok]) > 0:
            out[lag] = float(np.corrcoef(m[ok], a[ok])[0, 1])
    return out


def label(img, text):
    img = img.copy()
    cv2.putText(img, text, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(img, text, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
    return img


def grid(images, cols):
    h, w = images[0].shape[:2]
    rows = [images[i:i + cols] for i in range(0, len(images), cols)]
    rows[-1] = rows[-1] + [np.zeros_like(images[0])] * (cols - len(rows[-1]))
    return np.vstack([np.hstack(r) for r in rows])


def fit_width(img, width):
    return cv2.resize(img, (width, int(img.shape[0] * width / img.shape[1])), interpolation=cv2.INTER_AREA)


def face_crop(img, bbox, size=192):
    x0, y0, x1, y1 = bbox
    cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, 0.7 * max(x1 - x0, y1 - y0)
    h, w = img.shape[:2]
    a, b = int(max(0, cx - half)), int(max(0, cy - half))
    c, d = int(min(w, cx + half)), int(min(h, cy + half))
    return cv2.resize(img[b:d, a:c], (size, size), interpolation=cv2.INTER_AREA)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("reference")
    ap.add_argument("out_dir")
    ap.add_argument("--audio", help="audio file for the loudness curve (default: the video's own track)")
    ap.add_argument("--every", type=float, default=0.5, help="seconds between identity samples")
    args = ap.parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    analyze = load_face_models()
    ref = cv2.imread(args.reference)
    ref_face = analyze(ref, want_embedding=True)
    if ref_face is None:
        raise SystemExit("no face found in the reference image")
    ref_emb = unit(ref_face.embedding)
    ref_open = mouth_open(ref_face)

    cap = cv2.VideoCapture(args.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    n_est = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    id_step = max(1, int(round(args.every * fps)))
    sheet_idx = set(np.linspace(0, max(0, n_est - 1), 12).astype(int).tolist())
    strip_idx = set(np.linspace(0, max(0, n_est - 1), 8).astype(int).tolist())

    rows, sheet, faces, hands = [], [], [], []
    base_lab, prev_L, first, last = None, None, None, None
    first_labs = []
    i = -1
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        i += 1
        t = i / fps
        if first is None:
            first = frame.copy()
        last = frame
        face = analyze(frame, want_embedding=(i % id_step == 0))
        sim = float(unit(face.embedding) @ ref_emb) if face is not None and "embedding" in face else np.nan
        regions = corner_regions(frame)
        lab = np.mean([lab_mean(r) for r in regions], axis=0)
        if len(first_labs) < 5:
            first_labs.append(lab)
            base_lab = np.mean(first_labs, axis=0)
        L = np.concatenate([cv2.cvtColor(r.astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)[..., 0].ravel()
                            for r in regions])
        flicker = float(np.mean(np.abs(L - prev_L))) if prev_L is not None else np.nan
        prev_L = L
        rows.append({"frame": i, "t": round(t, 3), "face": face is not None,
                     "mouth_open": mouth_open(face) if face is not None else np.nan,
                     "id_sim": sim, "bg_dE": float(np.linalg.norm(lab - base_lab)), "bg_flicker": flicker})
        if i in sheet_idx:
            sheet.append(label(fit_width(frame, 352), f"t={t:.1f}s"))
        if i in strip_idx:
            if face is not None:
                faces.append(label(face_crop(frame, face.bbox), f"{t:.1f}s"))
            h = frame.shape[0]
            hands.append(label(fit_width(frame[int(0.6 * h):], 352), f"t={t:.1f}s"))
    cap.release()
    n = len(rows)
    if n == 0:
        raise SystemExit("could not read any frames")

    t_arr = np.array([r["t"] for r in rows])
    sim = np.array([r["id_sim"] for r in rows], dtype=float)
    mouth = np.array([r["mouth_open"] for r in rows], dtype=float)
    dE = np.array([r["bg_dE"] for r in rows], dtype=float)
    flick = np.array([r["bg_flicker"] for r in rows], dtype=float)

    env = audio_envelope(args.audio or args.video, fps, n)
    if env is None and not args.audio:
        print("video has no audio track; pass --audio to get the mouth-audio check")
    audio_present = env is not None and float(np.nanmax(env)) > -50.0
    corr = lagged_corr(mouth, env) if audio_present else {}
    best_lag = max(corr, key=corr.get) if corr else None

    head = t_arr <= 5.0
    tail = t_arr >= t_arr[-1] - 5.0
    tail1 = t_arr >= t_arr[-1] - 1.0
    metrics = {
        "video": {"path": args.video, "frames": n, "fps": round(fps, 3), "duration_s": round(n / fps, 2),
                  "width": int(first.shape[1]), "height": int(first.shape[0])},
        "identity": {
            "samples": int(np.sum(~np.isnan(sim))),
            "first_5s_mean": round(float(np.nanmean(sim[head])), 3) if np.any(~np.isnan(sim[head])) else None,
            "last_5s_mean": round(float(np.nanmean(sim[tail])), 3) if np.any(~np.isnan(sim[tail])) else None,
            "min": round(float(np.nanmin(sim)), 3) if np.any(~np.isnan(sim)) else None,
            "mean": round(float(np.nanmean(sim)), 3) if np.any(~np.isnan(sim)) else None,
            "frames_without_face": int(sum(not r["face"] for r in rows)),
        },
        "background": {
            "dE_last_1s": round(float(np.mean(dE[tail1])), 2),
            "dE_max": round(float(np.max(dE)), 2),
            "flicker_mean": round(float(np.nanmean(flick)), 3) if n > 1 else None,
            "flicker_p95": round(float(np.nanpercentile(flick[1:], 95)), 3) if n > 2 else None,
        },
        "mouth": {
            "reference_open": round(ref_open, 4),
            "mean_open": round(float(np.nanmean(mouth)), 4),
            "p95_open": round(float(np.nanpercentile(mouth, 95)), 4),
            "audio_present": audio_present,
            "corr_at_lag0": round(corr.get(0), 3) if 0 in corr else None,
            "best_lag_frames": best_lag,
            "best_lag_ms": round(1000 * best_lag / fps) if best_lag is not None else None,
            "best_corr": round(corr[best_lag], 3) if best_lag is not None else None,
        },
    }
    m = metrics["identity"]
    if m["first_5s_mean"] is not None and m["last_5s_mean"] is not None:
        m["drift_first_minus_last"] = round(m["first_5s_mean"] - m["last_5s_mean"], 3)
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    with open(out / "per_frame.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) + ["audio_db"])
        w.writeheader()
        for r, a in zip(rows, env if env is not None else [None] * n):
            w.writerow({**r, "audio_db": None if a is None else round(float(a), 2)})

    # Pictures to look at
    cv2.imwrite(str(out / "contact.jpg"), grid(sheet, 4), [cv2.IMWRITE_JPEG_QUALITY, 90])
    fh = first.shape[0]
    ref_small = cv2.resize(ref, (int(ref.shape[1] * fh / ref.shape[0]), fh), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out / "first_last.jpg"), np.hstack([label(ref_small, "reference"), label(first, "first frame"),
                                                        label(last, f"last frame ({n / fps:.1f}s)")]),
                [cv2.IMWRITE_JPEG_QUALITY, 92])
    faces = [label(face_crop(ref, ref_face.bbox), "reference")] + faces
    cv2.imwrite(str(out / "faces.jpg"), grid(faces, 9), [cv2.IMWRITE_JPEG_QUALITY, 92])
    if hands:
        cv2.imwrite(str(out / "hands.jpg"), grid(hands, 4), [cv2.IMWRITE_JPEG_QUALITY, 90])

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ok = ~np.isnan(sim)
    plt.figure(figsize=(9, 3))
    plt.plot(t_arr[ok], sim[ok], ".-", lw=1)
    plt.ylim(0, 1)
    plt.xlabel("seconds")
    plt.ylabel("similarity to reference")
    plt.title("Identity (ArcFace cosine)")
    plt.grid(alpha=.3)
    plt.tight_layout()
    plt.savefig(out / "identity.png", dpi=110)
    plt.close()
    fig, ax = plt.subplots(2, 1, figsize=(9, 4.5), sharex=True)
    ax[0].plot(t_arr, dE, lw=1)
    ax[0].axhline(3, ls="--", c="gray", lw=.8)
    ax[0].set_ylabel("color shift (ΔE)")
    ax[1].plot(t_arr, flick, lw=.8)
    ax[1].set_ylabel("flicker")
    ax[1].set_xlabel("seconds")
    ax[0].set_title("Background (top corners)")
    for a in ax:
        a.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(out / "background.png", dpi=110)
    plt.close(fig)
    fig, ax1 = plt.subplots(figsize=(9, 3))
    ax1.plot(t_arr, mouth, lw=.8, label="mouth opening")
    ax1.axhline(ref_open, ls="--", c="gray", lw=.8)
    ax1.set_ylabel("mouth opening")
    ax1.set_xlabel("seconds")
    if env is not None:
        ax2 = ax1.twinx()
        ax2.plot(t_arr, env, lw=.6, c="tab:orange", alpha=.7)
        ax2.set_ylabel("audio dB", color="tab:orange")
    ax1.set_title(f"Mouth vs audio  (best lag {metrics['mouth']['best_lag_ms']} ms, "
                  f"r={metrics['mouth']['best_corr']})")
    fig.tight_layout()
    fig.savefig(out / "mouth.png", dpi=110)
    plt.close(fig)

    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
