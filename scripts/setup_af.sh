#!/usr/bin/env bash
# Session 4: install AvatarForever (LTX-2.3 22B, audio-driven streaming avatar) on the pod.
# Run AFTER setup_base.sh, which puts uv, ffmpeg and git on the pod; run it again after every pod start, because a
# stop wipes everything outside /workspace (scripts/live_session.sh setup|refresh does both). setup_gpu.sh, which also
# provides them, is the Live Avatar setup and downloads 50 GB of Wan weights: not needed for AvatarForever.
#   bash /workspace/scripts/setup_af.sh
# Steps: clone the code at a fixed commit; install its dependencies from scripts/avatarforever_requirements.txt
# (pinned with checksums on the OptiPlex, to versions available on the code's date, 2026-10-08; copy it here first),
# then its own two packages from the clone; download the public AvatarForever checkpoint (46.2 GB).
# The gated Gemma text encoder (24.4 GB) needs David's token and comes separately, through get_gemma.sh.
# Re-running is safe: finished steps are skipped or quick. Ends with "AF SETUP DONE" or "AF SETUP FAILED at: <step>".
set -euo pipefail

W=${WORKSPACE:-/workspace}
AF=$W/avatarforever
COMMIT=de4deb6a55c9567a17dad58d67390fe089993630        # read on the OptiPlex 2026-12-18
CKPT_REV=622ea82482c09e7fb2d8e29cb7ff1d009c820f05      # LetsThink/AvatarForever on HF
CKPT_FILE=avatarforever-ltx-2.3-22b.safetensors
CKPT_BYTES=46183958894
REQ=$W/scripts/avatarforever_requirements.txt
REQ_SHA=ac908b220d2f70158ff152f9224a1ece0bde2ec5e527754573608b9fa2ccd0ce

export PATH="$W/bin:$PATH"
export UV_CACHE_DIR="$W/.cache/uv" UV_PYTHON_INSTALL_DIR="$W/.uv-python" UV_LINK_MODE=copy
export UV_PYTHON_PREFERENCE=only-managed HF_HOME="$W/.cache/huggingface" HF_HUB_DISABLE_TELEMETRY=1
# A network volume writes small files slowly (2026-12-28: EUR-IS-5's /workspace is MooseFS over FUSE; a small file took
# about 11 ms there against 0.04 ms on the container disk, and the package install crawled, 2 GB in 25 minutes). On
# such a volume the venv, uv's cache and uv's Python go on the container disk, and $AF/.venv is a link to the venv.
# A stop wipes the container disk, so refresh reinstalls them after every start. Big files (the checkpoint, Gemma)
# stay on the volume: they write at about 1 GB/s there.
LOCAL=/root/af-local
NETVOL=0
if [[ $(stat -f -c %T "$W") == fuse* ]]; then
  NETVOL=1
  export UV_CACHE_DIR=$LOCAL/uv-cache UV_PYTHON_INSTALL_DIR=$LOCAL/uv-python
  echo "network volume ($(stat -f -c %T "$W")): the venv and uv's files go on the container disk, $LOCAL"
fi

STEP=start
trap 'echo "AF SETUP FAILED at: $STEP"' ERR
step() { STEP=$1; echo "== $(date -u +%T) $1"; }

step "tools from setup_base.sh (uv, git, ffprobe; run setup_base.sh first after every pod start)"
command -v uv >/dev/null && command -v git >/dev/null && command -v ffprobe >/dev/null

step "AvatarForever code at $COMMIT, plus our local fix and patches"
[[ -d $AF/.git ]] || git clone -q https://github.com/leeruibin/avatarforever.git "$AF"
git -C "$AF" checkout -q "$COMMIT"
# Start every setup from the clean commit (tracked files only: the venv and checkpoints are untracked and stay),
# so the fix and the patches below are applied exactly once however often this runs.
git -C "$AF" reset -q --hard "$COMMIT"
[[ $(git -C "$AF" rev-parse HEAD) == "$COMMIT" ]]
# Local fix (2026-12-19): inference.py omits the pipeline's required `loras` argument. The checkpoint's adapters are
# already merged, so pass none.
sed -i 's/^        gemma_root=str(args.gemma_root),$/        gemma_root=str(args.gemma_root),\n        loras=[],  # local fix: the pipeline requires it; the released checkpoint has its adapters merged already/' \
  "$AF/inference.py"
grep -q "^        loras=\[\]," "$AF/inference.py"
# Session 7 patches (2026-12-21, tested on the OptiPlex CPU with dev/tests/): 01 adds --prompt-schedule (a prompt per
# chunk); 02 adds --lora and --reference-video (an IC-LoRA guide video, e.g. pose, fed to every chunk). Without the
# new options, runs behave as before. Applied in name order; any that fails to apply stops the setup.
for p in "$W"/scripts/af_patches/*.patch; do
  [[ -e $p ]] || continue
  git -C "$AF" apply "$p"
  echo "applied $(basename "$p") sha256 $(sha256sum "$p" | cut -c1-16)"
done

step "packages: pinned dependencies with checksums, then AvatarForever's own two packages"
echo "$REQ_SHA  $REQ" | sha256sum -c --quiet
PY=$AF/.venv/bin/python
if (( NETVOL )); then
  [[ -L $AF/.venv ]] || rm -rf -- "${AF:?}/.venv"
  [[ -x $LOCAL/venv/bin/python ]] || uv venv -q --python 3.11 "$LOCAL/venv"
  ln -sfn "$LOCAL/venv" "$AF/.venv"
  # The same pod reached PyPI's file server over a slow route about one connection in three (0.1 MB/s against
  # 40-50 MB/s), so fetch_wheels.py fetches the pinned files itself, dropping slow connections, and checks each
  # file's sha256. The files stay on the volume (a few big files are fine there), so after a restart only the
  # 18-second install from them runs again.
  python3 -I "$W/scripts/fetch_wheels.py" "$REQ" "$W/wheels"
  uv pip install -q --python "$PY" --require-hashes --no-index --find-links "$W/wheels" -r "$REQ"
fi
[[ -x $PY ]] || uv venv -q --python 3.11 "$AF/.venv"
uv pip install -q --python "$PY" --require-hashes -r "$REQ"
uv pip install -q --python "$PY" --no-deps -e "$AF/packages/ltx-core" -e "$AF/packages/ltx-pipelines"
"$PY" -c "import torch, torchaudio, ltx_pipelines; assert torch.cuda.is_available(); \
torchaudio.transforms.MelSpectrogram()(torch.randn(1, 16000, device='cuda').cpu()); \
print('torch', torch.__version__, '| torchaudio', torchaudio.__version__, '| CUDA', torch.version.cuda, '|', torch.cuda.get_device_name(0))"
(cd "$AF" && "$PY" inference.py --help >/dev/null) && echo "inference.py imports OK"

step "AvatarForever checkpoint (46.2 GB, public)"
mkdir -p "$AF/checkpoints"
if [[ $(stat -c %s "$AF/checkpoints/$CKPT_FILE" 2>/dev/null) != "$CKPT_BYTES" ]]; then
  uvx --from huggingface_hub hf download LetsThink/AvatarForever "$CKPT_FILE" --revision "$CKPT_REV" \
    --local-dir "$AF/checkpoints"
fi
[[ $(stat -c %s "$AF/checkpoints/$CKPT_FILE") == "$CKPT_BYTES" ]]

step "Union Control IC-LoRA for LTX-2.3 (0.65 GB, public; pose, depth and edge guides)"
UC_REV=20a580c8606c06a0988d40375a61309e0fe5893d   # Lightricks/LTX-2.3-22b-IC-LoRA-Union-Control, read 2026-12-21
UC_FILE=ltx-2.3-22b-ic-lora-union-control-ref0.5.safetensors
UC_SHA=a1b888a87f661d27f08b394ae559e8e1050be33900bcc36a5cdf659e48f88d18
mkdir -p "$W/loras"
if ! echo "$UC_SHA  $W/loras/$UC_FILE" | sha256sum -c --quiet 2>/dev/null; then
  uvx --from huggingface_hub hf download Lightricks/LTX-2.3-22b-IC-LoRA-Union-Control "$UC_FILE" --revision "$UC_REV" \
    --local-dir "$W/loras"
  echo "$UC_SHA  $W/loras/$UC_FILE" | sha256sum -c --quiet
fi

step "disk"
df -h "$W" | tail -1
echo "AF SETUP DONE $(date -u +%FT%TZ)"
