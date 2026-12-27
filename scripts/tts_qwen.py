#!/usr/bin/env python3
"""Voice clips for the avatar tests, made with Qwen3-TTS (Apache 2.0) on the GPU pod.

Runs in /workspace/venv-tts. Three steps:

  python -I /workspace/scripts/tts_qwen.py check-ref
      Transcribe voice_ref.wav with Whisper, to confirm voice_ref.txt has the exact words.
  python -I /workspace/scripts/tts_qwen.py make [--only clip10,clip30_b] [--seed 7]
      Clone the voice in voice_ref.wav and speak each piece in voice_pieces.json.
      Writes inputs/voice/<piece>.wav, then transcribes each one to catch skipped
      or garbled words.
  python -I /workspace/scripts/tts_qwen.py fit
      Join the pieces into voice_10s / voice_30s / voice_60s, cutting only in a
      pause, pad each to the exact length, and write silence_30s.wav and
      voice_manifest.json.

Inputs, in /workspace/inputs: voice_ref.wav, voice_ref.txt, voice_pieces.json.
"""
import argparse
import difflib
import json
import os
import re
from pathlib import Path

os.environ.setdefault("HF_HOME", "/workspace/.cache/huggingface")   # keep downloads on the volume

import numpy as np
import soundfile as sf

IN = Path(os.environ.get("INPUTS_DIR", "/workspace/inputs"))   # override only for local tests
PIECES_DIR = IN / "voice"
MODEL_ID = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
WHISPER_MODEL = "small.en"
WHISPER_DIR = os.environ.get("WHISPER_DIR", "/workspace/.cache/whisper")
# Each clip's pieces hold a little more speech than its length; `fit` cuts in the last pause
# that fits, so the clip is talking almost to the end instead of trailing off into silence.
CLIPS = {
    "voice_10s": (10.0, ["clip10"]),
    "voice_30s": (30.0, ["clip30_a", "clip30_b", "clip30_c"]),
    "voice_60s": (60.0, ["clip60_a", "clip60_b", "clip60_c", "clip60_d"]),
}
LEAD_S = 0.10        # silence before the first word
PIECE_GAP_S = 0.60   # pause between pieces of one clip
EDGE_KEEP_S = 0.05   # silence kept at each end of a trimmed piece
PEAK = 0.89          # about -1 dBFS


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def similarity(a, b):
    return difflib.SequenceMatcher(None, words(a), words(b)).ratio()


_whisper = None


def whisper_model():
    global _whisper
    if _whisper is None:
        import torch
        import whisper
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        _whisper = (whisper.load_model(WHISPER_MODEL, device=dev, download_root=WHISPER_DIR), dev == "cuda")
    return _whisper


def transcribe(paths):
    model, fp16 = whisper_model()
    return {p: model.transcribe(str(p), language="en", fp16=fp16)["text"].strip() for p in paths}


def sentence_cuts(path, x, sr):
    """Sample index of a cut point after every sentence end (word ending in . ! ?), from Whisper
    word timings, placed in the quietest 20 ms between that word and the next one."""
    model, fp16 = whisper_model()
    result = model.transcribe(str(path), language="en", fp16=fp16, word_timestamps=True)
    ws = [w for seg in result["segments"] for w in seg.get("words", [])]
    rms, n = frame_rms(x, sr)
    cuts = []
    for w, nxt in zip(ws, ws[1:] + [None]):
        if not w["word"].strip().endswith((".", "!", "?")):
            continue
        lo = max(0.0, w["end"] - 0.15)          # Whisper's word end can be a little late or early
        hi = nxt["start"] if nxt and nxt["start"] - w["end"] >= 0.06 else w["end"] + 0.25
        a, b = int(lo * sr / n), max(int(lo * sr / n) + 1, int(hi * sr / n))
        if a >= rms.size:
            continue
        k = a + int(np.argmin(rms[a:min(b, rms.size)]))
        if rms[k] <= 2 * quiet_threshold(rms):    # about 24 dB below speech: a real pause, not a consonant
            cuts.append(k * n + n // 2)
    return cuts


def frame_rms(x, sr, win_s=0.02):
    n = max(1, int(win_s * sr))
    frames = x[: len(x) // n * n].reshape(-1, n)
    return np.sqrt((frames ** 2).mean(axis=1)), n


def quiet_threshold(rms):
    loud = np.percentile(rms, 95) if rms.size else 0.0
    return max(loud * 0.03, 1e-4)   # about 30 dB below the loud parts


def trim_edges(x, sr):
    rms, n = frame_rms(x, sr)
    idx = np.nonzero(rms > quiet_threshold(rms))[0]
    if idx.size == 0:
        return x
    keep = int(EDGE_KEEP_S * sr)
    return x[max(0, idx[0] * n - keep): min(len(x), (idx[-1] + 1) * n + keep)]


def pauses(x, sr, min_s=0.2):
    """Sample index at the middle of every quiet stretch of at least min_s."""
    rms, n = frame_rms(x, sr)
    quiet = rms <= quiet_threshold(rms)
    mids, start = [], None
    for i, q in enumerate(np.append(quiet, False)):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if (i - start) * n >= min_s * sr:
                mids.append((start + i) // 2 * n)
            start = None
    return mids


def cmd_check_ref(_args):
    ref_txt = IN / "voice_ref.txt"
    heard = transcribe([IN / "voice_ref.wav"])[IN / "voice_ref.wav"]
    print(f"Whisper hears: {heard}")
    if ref_txt.exists() and ref_txt.read_text().strip():
        given = ref_txt.read_text().strip()
        print(f"voice_ref.txt: {given}")
        print(f"word match: {similarity(heard, given):.0%}")
    else:
        print("voice_ref.txt is missing or empty")


def cmd_make(args):
    import torch
    from huggingface_hub import snapshot_download
    from qwen_tts import Qwen3TTSModel

    pieces = json.loads((IN / "voice_pieces.json").read_text())
    only = set(args.only.split(",")) if args.only else None
    ref_text = (IN / "voice_ref.txt").read_text().strip()
    if not ref_text:
        raise SystemExit("voice_ref.txt is empty: it must hold the exact words of voice_ref.wav")
    ref_wav, ref_sr = sf.read(IN / "voice_ref.wav", dtype="float32")
    if ref_wav.ndim > 1:
        ref_wav = ref_wav.mean(axis=1)

    model = Qwen3TTSModel.from_pretrained(
        snapshot_download(MODEL_ID), device_map=args.device, dtype=getattr(torch, args.dtype),
        attn_implementation="sdpa")
    PIECES_DIR.mkdir(exist_ok=True)
    made = []
    for name, text in pieces.items():
        if only and name not in only:
            continue
        torch.manual_seed(args.seed)
        wavs, sr = model.generate_voice_clone(
            text=text, language="English", ref_audio=(ref_wav, ref_sr), ref_text=ref_text,
            x_vector_only_mode=False, max_new_tokens=2048)
        path = PIECES_DIR / f"{name}.wav"
        sf.write(path, np.asarray(wavs[0], dtype=np.float32), sr, subtype="PCM_16")
        made.append((name, path, text))
        print(f"{name}: {len(wavs[0]) / sr:.2f} s (seed {args.seed})")

    del model
    torch.cuda.empty_cache()
    heard = transcribe([p for _, p, _ in made])
    print("\nWord check (Whisper vs script). Under about 90%: re-make that piece with a NEW --seed,")
    print("since the same seed gives the same take, e.g.  make --only clip30_b --seed 8")
    for name, path, text in made:
        print(f"  {name:9s} {similarity(heard[path], text):4.0%}  heard: {heard[path]}")


def cmd_fit(_args):
    manifest = {"model": MODEL_ID, "reference": "voice_ref.wav", "clips": {}}
    pieces = json.loads((IN / "voice_pieces.json").read_text())
    sr = None
    for clip, (target, names) in CLIPS.items():
        parts = []
        for n in names:
            x, s = sf.read(PIECES_DIR / f"{n}.wav", dtype="float32")
            if x.ndim > 1:
                x = x.mean(axis=1)
            if sr is None:
                sr = s
            if s != sr:
                raise SystemExit(f"{n}.wav is {s} Hz, expected {sr} Hz")
            parts.append(trim_edges(x, sr))
        gap = np.zeros(int(PIECE_GAP_S * sr), np.float32)
        seq = [np.zeros(int(LEAD_S * sr), np.float32)]
        for i, p in enumerate(parts):
            if i:
                seq.append(gap)
            seq.append(p)
        audio = np.concatenate(seq)
        n_target = int(round(target * sr))
        note = "fits without cutting"
        if audio.size > n_target:
            limit = n_target - int(0.15 * sr)
            tmp = IN / f".{clip}_uncut.wav"
            sf.write(tmp, audio, sr, subtype="PCM_16")
            ok = [m for m in sentence_cuts(tmp, audio, sr) if m <= limit]
            tmp.unlink()
            how = "after a sentence (Whisper word timings)"
            if not ok:
                ok = [m for m in pauses(audio, sr, min_s=0.12) if m <= limit]
                how = "in a pause (no sentence end found)"
            if ok:
                audio = audio[: ok[-1]].copy()
                fade = int(0.03 * sr)
                audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
                note = f"cut {how} at {ok[-1] / sr:.2f} s"
            else:
                audio = audio[:n_target].copy()
                fade = int(0.05 * sr)
                audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
                note = "no pause before the target: hard cut with a 50 ms fade"
        speech_end = audio.size / sr
        audio = np.pad(audio, (0, n_target - audio.size))
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = (audio * (PEAK / peak)).astype(np.float32)
        sf.write(IN / f"{clip}.wav", audio, sr, subtype="PCM_16")
        tail = target - speech_end
        manifest["clips"][clip] = {
            "target_s": target, "speech_ends_s": round(speech_end, 2), "tail_silence_s": round(tail, 2),
            "note": note, "pieces": names, "script_text_before_cut": " ".join(pieces[n] for n in names)}
        warn = "  <- long silent tail: the script is short for this length" if tail > 3 else ""
        print(f"{clip}: speech ends at {speech_end:.2f} s, {note}, silent tail {tail:.2f} s{warn}")

    sf.write(IN / "silence_30s.wav", np.zeros(int(30 * sr), np.float32), sr, subtype="PCM_16")
    manifest["clips"]["silence_30s"] = {"target_s": 30.0, "text": ""}
    manifest["sample_rate"] = sr
    (IN / "voice_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("silence_30s: 30.00 s of digital silence")
    print(f"wrote {IN / 'voice_manifest.json'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-ref")
    mk = sub.add_parser("make")
    mk.add_argument("--only", help="comma-separated piece names to (re)make")
    mk.add_argument("--seed", type=int, default=7)
    mk.add_argument("--device", default="cuda", help="cuda on the pod; cpu for a slow local run")
    mk.add_argument("--dtype", default="bfloat16", help="bfloat16 or float32")
    sub.add_parser("fit")
    args = ap.parse_args()
    {"check-ref": cmd_check_ref, "make": cmd_make, "fit": cmd_fit}[args.cmd](args)


if __name__ == "__main__":
    main()
