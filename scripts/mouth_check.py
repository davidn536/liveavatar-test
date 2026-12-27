#!/usr/bin/env python3
"""Missed words: stretches where her voice is loud but her mouth stays shut.

Found 2026-12-23 in s9_stream10 (David: at 320-322 s "she doesn't say the word honestly"): 7 times in 10 minutes, always
the first word after a pause. The AvatarForever redo loop (patch 04, --redo-mouth-cmd) runs this as a helper and remakes
a chunk with a missed word, like a chunk with a skip.

usage (run from the project folder, in an environment with insightface, onnxruntime, opencv and numpy 1.x, e.g.
localcheck/venv on the OptiPlex or /workspace/mouthvenv on the pod):
  mouth_check.py scan RUN [--measure]   list the missed words in a finished run, chunk by chunk, as the in-loop check
                                        would; reads RUN/metrics/per_frame.csv (from metrics.py) unless --measure,
                                        which measures the frames itself (slow on the OptiPlex). Writes
                                        RUN/missed_words.json.
  mouth_check.py serve --audio WAV --fps 25 [--audio-start S]
                                        the helper for the redo loop: requests on stdin, one JSON line per answer on
                                        stdout (protocol in serve() below). Everything else it prints goes to stderr.

The rule, per output frame i of the chunk being checked:
  - loud: the voice during frame i is louder than --loud-db (RMS in dB, as metrics.py measures it);
  - shut: her mouth opening (inner-lip gap / face height, insightface's 68 landmarks: metrics.py's measure) is below
    --shut in every measured frame from i to i + --lag (the mouth may open a frame or two after the sound);
  - a missed word is a run of at least --min-s of loud-and-shut frames. Up to --max-gap frames that are quiet or have
    no measurement may sit inside a run; a frame with her mouth open ends it. Frames where no face is found never count.
Defaults (-30 dB, 0.035, lag 2, 0.3 s, gap 2) come from s9_stream10: her shut mouth measures 0.014-0.027 there, and
the talking frames of all three replies are mostly above 0.035. Only frames inside the chunk are judged.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
FIRST_CHUNK, CHUNK = 25, 32   # AvatarForever at 25 fps: chunk 0 is 25 frames, then 32 frames (1.28 s) each


def chunk_bounds(n_frames: int, first: int = FIRST_CHUNK, size: int = CHUNK) -> list[tuple[int, int]]:
    out, lo = [(0, min(first, n_frames))], first
    while lo < n_frames:
        out.append((lo, min(lo + size, n_frames)))
        lo += size
    return out


def missed_runs(db, mouth, lo: int, hi: int, loud_db: float = -30.0, shut: float = 0.035, lag: int = 2,
                min_frames: int = 8, max_gap: int = 2) -> list[tuple[int, int, int]]:
    """Missed words inside frames [lo, hi): [(first frame, last frame, loud-and-shut frames)]. db and mouth are per
    output frame (mouth NaN where not measured or no face). Frames at or past len(mouth) count as not measured."""
    db = np.asarray(db, dtype=float)
    mouth = np.asarray(mouth, dtype=float)
    runs, start, last, count, gap = [], None, None, 0, 0
    for i in range(lo, hi):
        w = mouth[i:min(len(mouth), i + lag + 1)]
        w = w[~np.isnan(w)]
        loud = i < len(db) and db[i] > loud_db
        if loud and w.size and w.max() < shut:
            if start is None:
                start, count = i, 0
            last, count, gap = i, count + 1, 0
        elif start is not None and not (w.size and w.max() >= shut) and gap < max_gap:
            gap += 1          # quiet, or not measured: allowed inside a run for a moment
        else:
            if start is not None and count >= min_frames:
                runs.append((start, last, count))
            start, gap = None, 0
    if start is not None and count >= min_frames:
        runs.append((start, last, count))
    return runs


def read_audio(path: Path) -> tuple[np.ndarray, int]:
    """Mono float samples in [-1, 1] and the sample rate. PCM WAV is read directly; anything else through ffmpeg."""
    try:
        with wave.open(str(path), "rb") as w:
            sr, ch, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
            raw = w.readframes(n)
        if width == 2:
            x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
        elif width == 4:
            x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
        elif width == 3:
            b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
            x = ((b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)) << 8 >> 8).astype(np.float32) / 8388608.0
        else:
            raise wave.Error(f"{width * 8}-bit WAV")
        return x.reshape(-1, ch).mean(axis=1), sr
    except wave.Error:
        ff = os.environ.get("FFMPEG", "ffmpeg")
        raw = subprocess.run([ff, "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0, 16000


def lowpass_8k(x: np.ndarray, sr: int, block: int = 1 << 18, pad: int = 1 << 15) -> np.ndarray:
    """Everything above 8 kHz removed (an FFT brick wall). A signal up to block + 2 * pad samples is filtered in one
    FFT, as before. A longer one goes in blocks with pad samples of overlap on each side: one FFT over 10 minutes at
    44.1 kHz needed more than 2.4 GB (it stopped the s10_stream10_mouth scan, 2026-12-24); blocks need a few MB."""
    def one(seg):
        spec = np.fft.rfft(seg.astype(np.float64))
        spec[np.fft.rfftfreq(len(seg), 1.0 / sr) > 8000.0] = 0
        return np.fft.irfft(spec, n=len(seg))
    if len(x) <= block + 2 * pad:
        return one(x)
    out = np.empty(len(x), np.float64)
    for start in range(0, len(x), block):
        lo, hi = max(0, start - pad), min(len(x), start + block + pad)
        end = min(len(x), start + block)
        out[start:end] = one(x[lo:hi])[start - lo:end - lo]
    return out


def audio_db(path: Path, fps: float, start_s: float = 0.0) -> np.ndarray:
    """Loudness (dB) of the audio during each video frame, frame 0 starting at start_s (metrics.py's formula)."""
    x, sr = read_audio(path)
    x = x[int(round(start_s * sr)):]
    if sr > 16000:
        # metrics.py measures after ffmpeg resamples to 16 kHz, which drops everything above 8 kHz. Do the same, so
        # the thresholds tuned on its numbers hold, and hiss ("s", "sh": lips almost closed) doesn't count as voice.
        x = lowpass_8k(x, sr)
    n = int(math.ceil(len(x) / sr * fps))
    hop = sr / fps
    out = np.full(n, -80.0, dtype=np.float32)
    for i in range(n):
        seg = x[int(i * hop):int((i + 1) * hop)]
        if seg.size:
            out[i] = 20 * np.log10(np.sqrt(np.mean(seg.astype(np.float64) ** 2)) + 1e-4)
    return out


def face_models(det_size: int):
    """A function BGR uint8 frame -> mouth opening (NaN if no face): insightface buffalo_l detection + 68 landmarks,
    on the CPU (INSIGHTFACE_ROOT holds models/buffalo_l/det_10g.onnx and 1k3d68.onnx)."""
    from insightface.app import FaceAnalysis
    from insightface.app.common import Face
    root = os.environ.get("INSIGHTFACE_ROOT", "/workspace/.cache/insightface")
    for f in ("det_10g.onnx", "1k3d68.onnx"):  # never let insightface download models: they are copied and checked
        if not os.path.isfile(os.path.join(root, "models", "buffalo_l", f)):
            raise SystemExit(f"mouth_check: {f} not found in {root}/models/buffalo_l (set INSIGHTFACE_ROOT)")
    app = FaceAnalysis(name="buffalo_l", root=root, allowed_modules=["detection", "landmark_3d_68"],
                       providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(det_size, det_size))
    det, lmk = app.det_model, app.models["landmark_3d_68"]
    # The two models take turns; by default each keeps its idle threads spinning, which starves the other (129 ms a
    # frame against 40 ms without spinning on the OptiPlex, same landmarks). Reopen both without spinning.
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    # In a container the default thread count can follow the host's cores, not ours: use at most 8 of ours.
    opts.intra_op_num_threads = max(1, min(8, len(os.sched_getaffinity(0))))
    for m in (det, lmk):
        m.session = ort.InferenceSession(m.model_file, sess_options=opts, providers=["CPUExecutionProvider"])

    def mouth_open(img) -> float:
        boxes, kps = det.detect(img, max_num=1, metric="default")
        if boxes is None or len(boxes) == 0:
            return float("nan")
        face = Face(bbox=boxes[0, :4], kps=None if kps is None else kps[0], det_score=float(boxes[0, 4]))
        lmk.get(img, face)
        p = face.landmark_3d_68[:, :2]
        face_h = np.linalg.norm(p[8] - p[27])           # chin to top of nose
        return float(np.linalg.norm(p[66] - p[62]) / face_h) if face_h > 0 else float("nan")
    return mouth_open


def frames_to_measure(db, lo: int, hi: int, loud_db: float, lag: int, every: int) -> list[int]:
    """Frames of [lo, hi) worth measuring: every `every`-th frame near a loud one (a run needs loud frames)."""
    loud = [i for i in range(lo, hi) if i < len(db) and db[i] > loud_db]
    if not loud:
        return []
    near = set()
    for i in loud:
        near.update(range(i, min(hi, i + lag + 1)))
    return [i for i in sorted(near) if (i - lo) % every == 0 or i == hi - 1]


def add_rule_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--loud-db", type=float, default=-30.0, help="voice louder than this is speech (default -30)")
    ap.add_argument("--shut", type=float, default=0.035, help="mouth opening below this is shut (default 0.035)")
    ap.add_argument("--lag", type=int, default=2, help="frames the mouth may lag the sound (default 2)")
    ap.add_argument("--min-s", type=float, default=0.3, help="shortest missed word, seconds (default 0.3)")
    ap.add_argument("--max-gap", type=int, default=2, help="quiet or unmeasured frames allowed inside a run (default 2)")
    ap.add_argument("--every", type=int, default=2, help="measure every Nth frame (default 2)")
    ap.add_argument("--det-size", type=int, default=320, help="face detector input size (default 320)")


def rule(a, fps: float) -> dict:
    return {"loud_db": a.loud_db, "shut": a.shut, "lag": a.lag, "max_gap": a.max_gap,
            "min_frames": max(1, int(math.ceil(a.min_s * fps - 1e-9)))}


def cmd_scan(a) -> None:
    run = Path(a.run)
    settings = json.loads((run / "settings.json").read_text()) if (run / "settings.json").exists() else {}
    fps = a.fps
    csv_path = run / "metrics" / "per_frame.csv"
    if not a.measure and csv_path.exists():
        rows = list(csv.DictReader(open(csv_path)))
        db = np.array([float(r["audio_db"]) for r in rows])
        mouth = np.array([float(r["mouth_open"]) if r["mouth_open"] not in ("", "nan") else np.nan for r in rows])
        source = "metrics/per_frame.csv (every frame)"
    else:
        audio = Path(a.audio) if a.audio else ROOT / "inputs" / Path(settings["audio"]).name
        ff = os.environ.get("FFMPEG", "ffmpeg")
        video = run / "video.mp4"
        h, w = a.size
        # Frames are streamed from ffmpeg one at a time and only the wanted ones are measured: decoding the whole
        # video into memory first took 17 GB for the 10-minute stream (s10_stream10_mouth) and ran the OptiPlex out of
        # memory on 2026-12-24. The frame count comes from the mp4 header, as before it came from the decoded length.
        fp = str(Path(ff).with_name("ffprobe")) if os.sep in ff else "ffprobe"
        nb = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames", "-of",
                             "default=nw=1:nk=1", str(video)], capture_output=True, text=True).stdout.strip()
        db_all = audio_db(audio, fps)
        n = int(nb) if nb.isdigit() else len(db_all)
        db = db_all[:n]
        if len(db) < n:
            db = np.concatenate([db, np.full(n - len(db), -80.0, np.float32)])
        want = sorted({i for lo, hi in chunk_bounds(n)[1:] for i in frames_to_measure(db, lo, hi, a.loud_db, a.lag, a.every)})
        measure = face_models(a.det_size)
        mouth = np.full(n, np.nan)
        t0 = time.perf_counter()
        n_meas, size = 0, h * w * 3
        proc = subprocess.Popen([ff, "-v", "error", "-i", str(video), "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt",
                                 "bgr24", "-"], stdout=subprocess.PIPE, bufsize=size)
        try:
            wanted, i = set(want), 0
            while i < n:
                buf = proc.stdout.read(size)
                if len(buf) < size:
                    break                 # the video ended early: later frames stay unmeasured
                if i in wanted:
                    mouth[i] = measure(np.frombuffer(buf, np.uint8).reshape(h, w, 3))
                    n_meas += 1
                i += 1
        finally:
            proc.stdout.close()
            proc.kill() if proc.poll() is None else None
            proc.wait()
        if i < n:
            print(f"note: the video has {i} frames, its header says {n}")
        source = f"measured here ({n_meas} frames in {time.perf_counter() - t0:.0f} s, every {a.every}, det {a.det_size})"
    r = rule(a, fps)
    found = []
    for k, (lo, hi) in enumerate(chunk_bounds(len(mouth))):
        if k == 0:
            continue          # chunk 0 is never redone
        for s, e, n in missed_runs(db, mouth, lo, hi, **r):
            found.append({"chunk": k, "from_s": round(s / fps, 2), "to_s": round((e + 1) / fps, 2),
                          "seconds": round(n / fps, 2)})
    out = {"run": run.name, "source": source, "rule": r, "missed_words": found}
    (run / "missed_words.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"{run.name}: {len(found)} missed word(s) ({source})")
    for f in found:
        print(f"  chunk {f['chunk']:4d}: {f['from_s']:7.2f}-{f['to_s']:7.2f} s ({f['seconds']:.2f} s loud with her mouth shut)")


def serve(a) -> None:
    """Protocol (all JSON lines are UTF-8, one object per line):
      helper -> {"ready": true, "frames": N, "fps": F, "rule": {...}}           once, after loading
      client -> {"first": F0, "lo": LO, "hi": HI, "n": N, "h": H, "w": W}      frames F0..F0+N-1 of the output video,
                                                                                RGB uint8; judge frames [LO, HI)
      helper -> {"need": [i, ...]}   the output frames it wants
      client -> the wanted frames' bytes, in that order (H*W*3 each)
      helper -> {"missed": [[first, last, count], ...], "measured": M, "seconds": T}
    If it needs no frames (no loud frame in the chunk), its one answer is {"need": [], "missed": [], "measured": 0,
    "seconds": T}: exactly one line per client message, so the client never has two answers waiting.
    The client closes stdin to stop the helper."""
    proto = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)          # insightface prints while loading: keep it off the protocol channel
    sys.stdout = sys.stderr
    db = audio_db(Path(a.audio), a.fps, a.audio_start)
    measure = face_models(a.det_size)
    r = rule(a, a.fps)
    proto.write(json.dumps({"ready": True, "frames": int(len(db)), "fps": a.fps, "rule": r}) + "\n")
    inp = sys.stdin.buffer
    while True:
        line = inp.readline()
        if not line:
            return
        req = json.loads(line)
        t0 = time.perf_counter()
        lo, hi, first, h, w = req["lo"], req["hi"], req["first"], req["h"], req["w"]
        need = [i for i in frames_to_measure(db, lo, hi, a.loud_db, a.lag, a.every) if first <= i < first + req["n"]]
        if not need:
            proto.write(json.dumps({"need": [], "missed": [], "measured": 0,
                                    "seconds": round(time.perf_counter() - t0, 3)}) + "\n")
            continue
        proto.write(json.dumps({"need": need}) + "\n")
        mouth = np.full(hi, np.nan)
        for i in need:
            buf = inp.read(h * w * 3)
            if len(buf) != h * w * 3:
                return
            rgb = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            mouth[i] = measure(np.ascontiguousarray(rgb[..., ::-1]))
        runs = missed_runs(db, mouth, lo, hi, **r)
        proto.write(json.dumps({"missed": [[int(s), int(e), int(n)] for s, e, n in runs], "measured": len(need),
                                "seconds": round(time.perf_counter() - t0, 3)}) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="list missed words in a finished run")
    sc.add_argument("run")
    sc.add_argument("--measure", action="store_true", help="measure the frames instead of reading per_frame.csv")
    sc.add_argument("--audio", help="the run's audio (default: inputs/<name in settings.json>)")
    sc.add_argument("--size", type=int, nargs=2, default=(832, 448), metavar=("H", "W"))
    sc.add_argument("--fps", type=float, default=25.0)
    add_rule_args(sc)
    sv = sub.add_parser("serve", help="the helper for the redo loop (see serve())")
    sv.add_argument("--audio", required=True)
    sv.add_argument("--fps", type=float, required=True)
    sv.add_argument("--audio-start", type=float, default=0.0)
    add_rule_args(sv)
    a = ap.parse_args()
    cmd_scan(a) if a.cmd == "scan" else serve(a)


if __name__ == "__main__":
    main()
