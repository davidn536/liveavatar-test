"""CPU tests for scripts/mouth_check.py's rule and its helper protocol (2026-12-23).
Run from the project folder: localcheck/venv/bin/python -I dev/tests/test_mouth_check.py"""
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("INSIGHTFACE_ROOT", str(ROOT / "localcheck/.insightface"))  # the helper inherits it
sys.path.insert(0, str(ROOT / "scripts"))
import mouth_check as mc  # noqa: E402

fails = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{info}]"))
    if not ok:
        fails.append(name)


R = dict(loud_db=-30.0, shut=0.035, lag=2, min_frames=8, max_gap=2)
N = 64
quiet, loud = np.full(N, -70.0), np.full(N, -20.0)
shut, open_ = np.full(N, 0.02), np.full(N, 0.10)

check("1 talking with her mouth moving: nothing", mc.missed_runs(loud, open_, 0, N, **R) == [])
check("1 silence with her mouth shut: nothing", mc.missed_runs(quiet, shut, 0, N, **R) == [])
db = quiet.copy(); db[10:20] = -20
check("1 10 loud frames, mouth shut: one run 10-19", mc.missed_runs(db, shut, 0, N, **R) == [(10, 19, 10)],
      mc.missed_runs(db, shut, 0, N, **R))
db = quiet.copy(); db[10:17] = -20
check("1 7 loud frames (0.28 s): too short", mc.missed_runs(db, shut, 0, N, **R) == [])
db = quiet.copy(); db[10:14] = -20; db[16:20] = -20
check("1 two quiet frames inside: one run", mc.missed_runs(db, shut, 0, N, **R) == [(10, 19, 8)],
      mc.missed_runs(db, shut, 0, N, **R))
db = quiet.copy(); db[10:14] = -20; db[17:21] = -20
check("1 three quiet frames inside: split, both too short", mc.missed_runs(db, shut, 0, N, **R) == [])
db = quiet.copy(); db[10:30] = -20; m = shut.copy(); m[20] = 0.10
r = mc.missed_runs(db, m, 0, N, **R)
check("1 mouth opens once in the middle: it splits the run (8 + 9 frames, both count)",
      r == [(10, 17, 8), (21, 29, 9)], r)
m = shut.copy(); m[10:16] = np.nan; db = quiet.copy(); db[10:20] = -20
check("1 no face found: those frames never count", mc.missed_runs(db, m, 0, N, **R) == [])
db = quiet.copy(); db[10:20] = -20; m = shut.copy(); m[12:22] = 0.10
check("1 mouth opens 2 frames after the sound: fine (lag)", mc.missed_runs(db, m, 0, N, **R) == [])
db = quiet.copy(); db[10:30] = -20
check("1 only frames inside [lo, hi) are judged", mc.missed_runs(db, shut, 25, N, **R) == [],
      mc.missed_runs(db, shut, 25, N, **R))
m = np.full(N, np.nan); m[::2] = 0.02; db = quiet.copy(); db[10:20] = -20
check("1 every second frame measured: still found", mc.missed_runs(db, m, 0, N, **R) == [(10, 19, 10)],
      mc.missed_runs(db, m, 0, N, **R))
check("1 chunk layout: 25 frames, then 32", mc.chunk_bounds(100) == [(0, 25), (25, 57), (57, 89), (89, 100)])

# 2: the helper's own loudness measure (WAV read directly) against metrics.py's (ffmpeg, 16 kHz) on the stream
csv_rows = (ROOT / "runs/s9_stream10/metrics/per_frame.csv").read_text().splitlines()[1:]
ref = np.array([float(r.split(",")[7]) for r in csv_rows])
mine = mc.audio_db(ROOT / "inputs/s9_stream10.wav", 25.0)
n = min(len(ref), len(mine))
ref, mine = ref[:n], mine[:n]
agree = np.mean((ref > -30) == (mine > -30))
med = np.median(np.abs(mine - ref)[(ref > -40) | (mine > -40)])
check("2 loudness agrees with metrics.py: same speech frames at -30 dB on 99%, median gap < 0.1 dB",
      agree > 0.99 and med < 0.1, f"agree {agree:.4f}, median {med:.3f} dB")
mouth_csv = np.array([float(r.split(",")[3]) if r.split(",")[3] not in ("", "nan") else np.nan for r in csv_rows])[:n]
rule = dict(loud_db=-30.0, shut=0.035, lag=2, min_frames=8, max_gap=2)
with_ref = [x for lo, hi in mc.chunk_bounds(n)[1:] for x in mc.missed_runs(ref, mouth_csv, lo, hi, **rule)]
with_mine = [x for lo, hi in mc.chunk_bounds(n)[1:] for x in mc.missed_runs(mine, mouth_csv, lo, hi, **rule)]
check("2 s9_stream10: the same missed words with either loudness (6, incl. 'honestly' at 321.04 s)",
      [r[:2] for r in with_ref] == [r[:2] for r in with_mine] and len(with_ref) == 6
      and any(s_ == round(321.04 * 25) for s_, _, _ in with_ref), f"{with_ref} vs {with_mine}")

# 3: the helper's protocol, with a WAV that is loud from 0.4 s to 0.9 s and frames that are blank (no face)
tmp = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp")
tmp.mkdir(parents=True, exist_ok=True)
wav = tmp / "mouth_test.wav"
sr = 16000
x = np.zeros(sr * 2, np.float32); x[int(0.4 * sr):int(0.9 * sr)] = 0.3 * np.sin(np.arange(int(0.5 * sr)) * 0.2)
with wave.open(str(wav), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((x * 32767).astype("<i2").tobytes())
p = subprocess.Popen([sys.executable, "-I", str(ROOT / "scripts/mouth_check.py"), "serve", "--audio", str(wav),
                      "--fps", "25"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
ready = json.loads(p.stdout.readline())
check("3 helper says ready, 50 frames of audio", ready.get("ready") is True and ready["frames"] == 50, ready)
H, W = 64, 48
p.stdin.write((json.dumps({"first": 0, "lo": 0, "hi": 9, "n": 9, "h": H, "w": W}) + "\n").encode()); p.stdin.flush()
ans = json.loads(p.stdout.readline())
check("3 a quiet stretch needs no frames, and the answer comes in that one line",
      ans["need"] == [] and ans["missed"] == [] and ans["measured"] == 0, ans)
p.stdin.write((json.dumps({"first": 5, "lo": 9, "hi": 25, "n": 20, "h": H, "w": W}) + "\n").encode()); p.stdin.flush()
need = json.loads(p.stdout.readline())["need"]
check("3 a loud stretch asks for every 2nd frame near the loud ones", need and all(9 <= i < 25 for i in need)
      and need[0] in (10, 11) and len(need) <= 9, need)
p.stdin.write(np.zeros((len(need), H, W, 3), np.uint8).tobytes()); p.stdin.flush()
ans = json.loads(p.stdout.readline())
check("3 blank frames (no face): no missed word", ans["missed"] == [] and ans["measured"] == len(need), ans)
p.stdin.close()
check("3 helper exits when its input closes", p.wait(timeout=30) == 0)

print("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
