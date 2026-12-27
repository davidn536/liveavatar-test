#!/usr/bin/env bash
# Session 10 (2026-12-23): the mouth-check helper on the pod, for AvatarForever's --redo-mouth-cmd (patch 04).
# Run after setup_base.sh (which provides uv):   bash /workspace/scripts/setup_mouth.sh
# Only for batch runs with --redo-mouth-cmd; the live bench doesn't use it.
# - a Python 3.10 venv, /workspace/mouthvenv, from scripts/mouth_requirements.txt (pinned with checksums on the OptiPlex,
#   the versions its tests pass with; --no-deps, see the .in file);
# - insightface's buffalo_l face detector and 68-landmark model in /workspace/.cache/insightface/models/buffalo_l,
#   copied from the OptiPlex beforehand (no download here) and checked;
# - a smoke test: the helper starts, answers one request, and exits.
# Re-running is safe. Ends with "MOUTH SETUP DONE" or "MOUTH SETUP FAILED at: <step>".
set -euo pipefail
W=${WORKSPACE:-/workspace}
export PATH="$W/bin:$PATH" UV_CACHE_DIR="${UV_CACHE_DIR:-$W/.cache/uv}" UV_LINK_MODE=copy
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$W/.uv-python}" UV_PYTHON_PREFERENCE=only-managed
export INSIGHTFACE_ROOT="$W/.cache/insightface" WORKSPACE="$W"
REQ=$W/scripts/mouth_requirements.txt
M=$W/.cache/insightface/models/buffalo_l
PY=$W/mouthvenv/bin/python
STEP=start
trap 'echo "MOUTH SETUP FAILED at: $STEP"' ERR
step() { STEP=$1; echo "== $(date -u +%T) $1"; }

step "files"
sha256sum -c --quiet <<SUMS
d2df9b669de5bcf60ac012d0d4c72e1035f08f06e1abf490a6104cfe6d3b4607  $REQ
5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91  $M/det_10g.onnx
df5c06b8a0c12e422b2ed8947b8869faa4105387f199c477af038aa01f9a45cc  $M/1k3d68.onnx
SUMS
[[ -s $W/scripts/mouth_check.py && -s $W/scripts/mouth_helper.sh ]]
chmod +x "$W/scripts/mouth_helper.sh"

step "venv"
[[ -x $PY ]] || uv venv -q --python 3.10 "$W/mouthvenv"
uv pip install -q --python "$PY" --require-hashes --no-deps -r "$REQ"

step "smoke test"
"$PY" -I - "$W" <<'PYEOF'
import json, subprocess, sys, wave
w = sys.argv[1]
wav = "/tmp/mouth_smoke.wav"
with wave.open(wav, "wb") as f:
    f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes(b"\x40\x1f" * 16000)  # 1 s, loud
p = subprocess.Popen([w + "/scripts/mouth_helper.sh", "--audio", wav, "--fps", "25"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE)
ready = json.loads(p.stdout.readline())
assert ready.get("ready") and ready["frames"] == 25, ready
p.stdin.write((json.dumps({"first": 0, "lo": 0, "hi": 25, "n": 25, "h": 64, "w": 48}) + "\n").encode()); p.stdin.flush()
need = json.loads(p.stdout.readline())["need"]
p.stdin.write(bytes(64 * 48 * 3 * len(need))); p.stdin.flush()
ans = json.loads(p.stdout.readline())
assert ans["missed"] == [] and ans["measured"] == len(need) > 0, ans   # blank frames: no face, so nothing counts
p.stdin.close(); assert p.wait(timeout=30) == 0
print(f"helper OK: measured {ans['measured']} blank frames in {ans['seconds']} s")
PYEOF
echo "MOUTH SETUP DONE"
