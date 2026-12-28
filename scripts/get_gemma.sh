#!/usr/bin/env bash
# Download the gated Gemma 3 12B text encoder that AvatarForever needs (24.4 GB).
# David's Hugging Face read token arrives on stdin, from his chmod-600 file on the OptiPlex:
#   ssh ... root@POD 'bash /workspace/scripts/get_gemma.sh' < ~/.hf_token
# The token lives only in this process's environment. It is never written to the pod's disk, never put on a
# command line and never printed. Ends with "GEMMA DONE" or "GEMMA FAILED: <reason>".
set -euo pipefail

W=${WORKSPACE:-/workspace}
DEST=$W/avatarforever/checkpoints/gemma-3-12b-it-qat-q4_0-unquantized
REPO=google/gemma-3-12b-it-qat-q4_0-unquantized
REV=68f7ee4fbd59087436ada77ed2d62f373fdd4482     # read on the OptiPlex 2026-12-18
BYTES=24414161761                                # all 18 files

export PATH="$W/bin:$PATH" UV_CACHE_DIR="$W/.cache/uv" UV_PYTHON_INSTALL_DIR="$W/.uv-python"
# on a network volume uv's files go on the container disk, as in setup_af.sh (small files are slow there)
if [[ $(stat -f -c %T "$W") == fuse* ]]; then
  export UV_CACHE_DIR=/root/af-local/uv-cache UV_PYTHON_INSTALL_DIR=/root/af-local/uv-python
fi
export UV_PYTHON_PREFERENCE=only-managed HF_HOME="$W/.cache/huggingface" HF_HUB_DISABLE_TELEMETRY=1
trap 'echo "GEMMA FAILED: see the lines above"' ERR

IFS= read -r HF_TOKEN || true
HF_TOKEN=${HF_TOKEN//[[:space:]]/}
[[ $HF_TOKEN == hf_* ]] || { echo "GEMMA FAILED: no Hugging Face token on stdin"; exit 1; }
export HF_TOKEN

uvx --from huggingface_hub hf download "$REPO" --revision "$REV" --local-dir "$DEST" --quiet >/dev/null
unset HF_TOKEN

got=$(find "$DEST" -path "$DEST/.cache" -prune -o -type f -printf '%s\n' | awk '{s+=$1} END {print s+0}')
[[ $got == "$BYTES" ]] || { echo "GEMMA FAILED: $got bytes on disk, expected $BYTES"; exit 1; }
echo "GEMMA DONE $(date -u +%FT%TZ): $got bytes in $DEST"
