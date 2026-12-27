#!/usr/bin/env bash
# One-time setup on the rented Runpod pod. Safe to re-run: finished steps are skipped.
# Everything lives on /workspace, so stopping the pod keeps it.
#
# Start it detached and watch the log:
#   mkdir -p /workspace/logs && nohup bash /workspace/scripts/setup_gpu.sh > /workspace/logs/setup.log 2>&1 &
#   tail -f /workspace/logs/setup.log
# It ends with a line "SETUP DONE" or "SETUP FAILED at: <step>".
# After a pod stop/start the container disk is wiped (ffmpeg, gcc): re-run this; the rest is skipped or quick.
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

step "LiveAvatar code"
cd "$W"
LA_COMMIT=c3c47d0   # the commit our scripts were reviewed against (2026-12-17)
[[ -d LiveAvatar/.git ]] || git clone https://github.com/Alibaba-Quark/LiveAvatar.git
cd LiveAvatar
git fetch -q origin || true
NEWEST=$(git rev-parse --short origin/HEAD 2>/dev/null || echo unknown)
[[ $NEWEST == "$LA_COMMIT"* ]] || echo "NOTE: newer upstream commit $NEWEST exists; staying on reviewed $LA_COMMIT"
git checkout -q "$LA_COMMIT"
git log -1 --format='commit %H  %cI  %s' | tee "$W/logs/liveavatar_commit.txt"
# Facts we rely on (checked 2026-12-16); print them so a changed README is obvious.
grep -c "ENABLE_FP8" README.md | sed 's/^/README mentions ENABLE_FP8 times: /' || true
grep -nE -- '--size|--fp8|ENABLE_COMPILE|--lora_path_dmd' infinite_inference_single_gpu.sh || true

step "model weights: start download in the background (about 50 GB)"
DL_PID=""
PIDF="$W/logs/download.pid"   # pid of the subshell that runs both downloads in turn
OLD=$(cat "$PIDF" 2>/dev/null || true)
if [[ -n $OLD && $OLD != "$$" ]] && grep -qs setup_gpu "/proc/$OLD/cmdline"; then
  echo "a download started by an earlier setup run is still going (pid $OLD); waiting for it, not starting another"
  DL_PID=$OLD
elif [[ ! -f "$W/logs/weights.done" ]]; then
  (
    uvx --from huggingface_hub hf download Wan-AI/Wan2.2-S2V-14B --local-dir ckpt/Wan2.2-S2V-14B &&
    uvx --from huggingface_hub hf download Quark-Vision/Live-Avatar liveavatar.safetensors --cache-dir ckpt/LiveAvatar &&
    touch "$W/logs/weights.done"
  ) > "$W/logs/download.log" 2>&1 &
  DL_PID=$!
  echo "$DL_PID" > "$PIDF"
  echo "download running as pid $DL_PID (log: $W/logs/download.log)"
else
  echo "weights already downloaded"
fi

step "Live Avatar Python 3.10 environment with torch pinned to 2.8.0"
[[ -x "$W/venv/bin/python" ]] || uv venv --python 3.10 "$W/venv"
PY="$W/venv/bin/python"
printf 'torch==2.8.0\ntorchvision==0.23.0\ntorchaudio==2.8.0\n' > "$W/constraints.txt"
uv pip install --python "$PY" torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 \
  --index-url https://download.pytorch.org/whl/cu128

step "FlashAttention 3 (Hopper wheel from the README's source)"
uv pip install --python "$PY" flash_attn_3 \
  --find-links https://windreamer.github.io/flash-attention3-wheels/cu128_torch280 \
  --extra-index-url https://download.pytorch.org/whl/cu128 -c "$W/constraints.txt"

step "Live Avatar requirements (torch stays pinned, also inside build environments)"
uv pip install --python "$PY" setuptools wheel cython "numpy<2" ninja packaging psutil -c "$W/constraints.txt"
SAM2_BUILD_CUDA=0 uv pip install --python "$PY" -r requirements.txt \
  -c "$W/constraints.txt" --build-constraints "$W/constraints.txt" \
  --no-build-isolation-package insightface --no-build-isolation-package sam2

step "sanity check of the Live Avatar environment (runs the GPU pieces the renders need; fails setup if broken)"
cd "$W/LiveAvatar"
export TORCHINDUCTOR_CACHE_DIR="$W/.cache/torchinductor" TRITON_CACHE_DIR="$W/.cache/triton"   # same as run_clip.sh
"$PY" - <<'EOF'
import importlib, sys, torch
print("torch", torch.__version__, "| cuda", torch.version.cuda, "|", torch.cuda.get_device_name(0))
for m in ("flash_attn_interface", "flash_attn", "insightface", "whisper", "librosa", "cv2", "decord"):
    try:
        importlib.import_module(m); print(f"  import {m}: ok")
    except Exception as e:
        print(f"  import {m}: NOT importable ({type(e).__name__}: {e})")
bad = 0
def check(name, fn):
    global bad
    try:
        print(f"  {name}: ok {fn()}")
    except Exception as e:
        bad += 1; print(f"  {name}: FAILED ({type(e).__name__}: {e})")
dev = "cuda"
check("torch.compile on GPU (Triton + gcc)", lambda: torch.compile(lambda x: (x * 2).sin())(torch.ones(8, device=dev)).sum().item())
def fa3():
    import flash_attn_interface as fa
    q = torch.randn(64, 8, 128, device=dev, dtype=torch.bfloat16)
    cu = torch.tensor([0, 32, 64], device=dev, dtype=torch.int32)
    out = fa.flash_attn_varlen_func(q=q, k=q, v=q, cu_seqlens_q=cu, cu_seqlens_k=cu, seqused_q=None, seqused_k=None,
                                    max_seqlen_q=32, max_seqlen_k=32, softmax_scale=None, causal=False, deterministic=False)
    assert torch.is_tensor(out), type(out)
    return tuple(out.unflatten(0, (2, 32)).shape)
check("FlashAttention 3 varlen call, as Live Avatar makes it", fa3)
def fp8_mm():
    a = torch.randn(32, 64, device=dev).to(torch.float8_e4m3fn)
    b = torch.randn(32, 64, device=dev).to(torch.float8_e4m3fn).t()
    one = torch.ones((), device=dev)
    return tuple(torch._scaled_mm(a, b, scale_a=one, scale_b=one, out_dtype=torch.bfloat16).shape)
check("FP8 matmul (torch._scaled_mm)", fp8_mm)
def la_quant():
    sys.path.insert(0, ".")
    from liveavatar.utils.fp8_linear import quant_fp8
    x, s = quant_fp8(torch.randn(16, 128, device=dev, dtype=torch.bfloat16))
    return (str(x.dtype), round(float(s), 6))
check("Live Avatar's compiled FP8 quantizer (also warms the compile cache)", la_quant)
sys.exit(1 if bad else 0)
EOF
uv pip freeze --python "$PY" > "$W/logs/pip_freeze.txt"
grep -iE '^(torch|torchvision|torchaudio|flash|transformers|diffusers|peft|numpy|insightface|onnxruntime)[=_ -]' \
  "$W/logs/pip_freeze.txt" || true

if [[ ${SETUP_TTS:-0} == 1 ]]; then   # only needed to (re)make voice clips on the pod; they were made on the OptiPlex
  step "Qwen3-TTS environment (separate: it needs a newer transformers than Live Avatar)"
  [[ -x "$W/venv-tts/bin/python" ]] || uv venv --python 3.12 "$W/venv-tts"
  TPY="$W/venv-tts/bin/python"
  uv pip install --python "$TPY" torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128
  uv pip install --python "$TPY" qwen-tts soundfile openai-whisper -c "$W/constraints.txt"
  "$TPY" -c "import qwen_tts, whisper, soundfile; print('qwen-tts environment: ok')"
fi

step "waiting for the weight download"
if [[ -n "$DL_PID" ]]; then
  wait "$DL_PID" 2>/dev/null || while kill -0 "$DL_PID" 2>/dev/null; do sleep 10; done
fi
tail -n 3 "$W/logs/download.log" || true
[[ -f "$W/logs/weights.done" ]]
du -sh ckpt/Wan2.2-S2V-14B ckpt/LiveAvatar
cat ckpt/LiveAvatar/models--Quark-Vision--Live-Avatar/refs/main > "$W/logs/lora_revision.txt"
echo "LoRA revision: $(cat "$W/logs/lora_revision.txt")"

echo
echo "SETUP DONE $(date -u +%FT%TZ)"
