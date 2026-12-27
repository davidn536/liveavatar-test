#!/usr/bin/env bash
# Session 10 (2026-12-24): the tools part of setup_gpu.sh only (GPU check, ffmpeg, gcc, git, uv), for a fresh pod
# that runs AvatarForever: no Live Avatar code, environment or 50 GB of Wan weights. Then setup_af.sh, get_gemma.sh
# and setup_mouth.sh. Safe to re-run. Ends with "BASE SETUP DONE" or "SETUP FAILED at: <step>".
set -euo pipefail

W=/workspace
mkdir -p "$W/logs" "$W/bin" "$W/.cache"
export PATH="$W/bin:$PATH"
export UV_CACHE_DIR="$W/.cache/uv"            # caches on the volume, not the container disk
export UV_PYTHON_INSTALL_DIR="$W/.uv-python"  # so the venvs survive a pod stop
export UV_LINK_MODE=copy
export UV_PYTHON_PREFERENCE=only-managed     # uv's own Pythons (with headers, as in the dry run), not the image's
export HF_HOME="$W/.cache/huggingface"
export HF_HUB_DISABLE_TELEMETRY=1
CURRENT=start
trap 'echo; echo "SETUP FAILED at: $CURRENT"' ERR
step() { CURRENT="$*"; echo; echo "== $(date -u +%T) $*"; }

step "GPU, driver and disk"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
nvidia-smi | sed -n '3p'                     # shows the CUDA version the driver supports
df -h "$W" | tail -1

step "system packages (ffmpeg, compilers: the FP8 kernel is always torch.compiled, which needs gcc)"
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null || ! command -v gcc >/dev/null; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg build-essential git sox >/dev/null
fi
ffmpeg -version | head -1
gcc --version | head -1

step "uv (Python installer)"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$W/bin" UV_NO_MODIFY_PATH=1 sh
uv --version


echo; echo "BASE SETUP DONE"
