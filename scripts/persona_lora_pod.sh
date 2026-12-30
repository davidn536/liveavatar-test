#!/usr/bin/env bash
# Train the personality LoRA on the GPU pod (2026-12-30), then turn the adapter into a GGUF for llama.cpp.
# The box copies scripts/persona_lora_train.py and the data (train.jsonl, valid.jsonl) to /workspace/lora/ and runs
#   nohup bash /workspace/lora/persona_lora_pod.sh > /workspace/lora/pod.log 2>&1 &
# Results: /workspace/lora/out/adapter/ (PEFT) and /workspace/lora/out/nova_v1-lora-f16.gguf, plus train_log.json.
# Money: training is capped at 40 min, and when the job ends (done or failed) the pod waits up to 20 min for the box
# to fetch the results (it touches /workspace/lora/fetched), then switches itself off. stopAt stays the backstop.
# MODE=serve (added after the Beelink rebooted twice under llama.cpp's CPU load): set up the same venv and base model,
# then serve both adapters with persona_lora_serve.py on 127.0.0.1:8095 for at most SERVE_MIN minutes (default 30),
# or until /workspace/lora/stop_serve appears; then the pod switches itself off at once.
set -uo pipefail
W=/workspace/lora
R=/root/lora                       # container disk: fast, wiped on a stop (the venv, the base model, llama.cpp)
BASE_REPO=mistralai/Mistral-Nemo-Instruct-2407
BASE_REV=04d8a90549d23fc6bd7f642064003592df51e9b3   # read from the Hub's API on 2026-12-30
LLAMA_TAG=b13810                   # the same llama.cpp release as the Beelink's llama-server
export PATH=/workspace/bin:$PATH UV_PYTHON_INSTALL_DIR=/workspace/.uv-python UV_PYTHON_PREFERENCE=only-managed
export UV_CACHE_DIR=$R/.cache/uv HF_HOME=$R/.cache/huggingface HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_ENABLE_HF_TRANSFER=0
mkdir -p "$R" "$W/out"
rm -f "$W/fetched" "$W/DONE" "$W/FAILED"
step() { echo "== $(date -u +%T) $*"; }

stop_pod() {
  from_pid1() { tr '\0' '\n' < /proc/1/environ | sed -n "s/^$1=//p" | head -1; }
  [ -n "${RUNPOD_POD_ID:-}" ] || RUNPOD_POD_ID=$(from_pid1 RUNPOD_POD_ID)
  [ -n "${RUNPOD_API_KEY:-}" ] || RUNPOD_API_KEY=$(from_pid1 RUNPOD_API_KEY)
  export RUNPOD_POD_ID RUNPOD_API_KEY
  step "switching the pod off"
  timeout 120 runpodctl stop pod "$RUNPOD_POD_ID" || timeout 120 runpodctl pod stop "$RUNPOD_POD_ID"
}

finish() {   # wait for the box to take the results, then switch the pod off
  [ "${MODE:-}" = serve ] || for _ in $(seq 1 120); do [ -e "$W/fetched" ] && break; sleep 10; done
  stop_pod
}
trap finish EXIT

run() {
  step "GPU"; nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader
  step "venv (Python 3.11) with torch, transformers, peft"
  # torch, transformers and the CUDA libraries come from the AvatarForever wheels already on the volume
  # (/workspace/wheels, pinned with hashes by setup_af.sh): PyPI runs at ~2.5 MB/s from this data centre (2026-12-30)
  [ -x "$R/venv/bin/python" ] || uv venv --quiet --python 3.11 "$R/venv" || return 1
  uv pip install --quiet --python "$R/venv/bin/python" --find-links /workspace/wheels torch==2.11.0 \
    transformers==4.57.6 accelerate==1.15.0 huggingface_hub==0.36.2 safetensors tokenizers peft sentencepiece \
    protobuf numpy || return 1
  "$R/venv/bin/python" -c "import torch, transformers, peft; print('torch', torch.__version__, '| transformers', transformers.__version__, '| peft', peft.__version__, '| cuda', torch.cuda.is_available())"
  step "base model $BASE_REPO at $BASE_REV (HF-format shards only, not consolidated.safetensors)"
  # file names, not --include: this hf takes one pattern after --include and treats the rest as names, then ignores
  # the pattern (a CPU test on 2026-12-30 lost config.json that way)
  "$R/venv/bin/hf" download "$BASE_REPO" model-0000{1,2,3,4,5}-of-00005.safetensors model.safetensors.index.json \
    config.json generation_config.json tokenizer.json tokenizer_config.json special_tokens_map.json \
    --revision "$BASE_REV" --local-dir "$R/nemo" --quiet >/dev/null || return 1
  for f in config.json tokenizer.json model-00005-of-00005.safetensors; do [ -s "$R/nemo/$f" ] || { echo "missing $f"; return 1; }; done
  du -sh "$R/nemo"
  if [ "${MODE:-}" = serve ]; then
    step "serving the adapters on 127.0.0.1:8095"
    timeout $(( ${SERVE_MIN:-30} + 5 ))m "$R/venv/bin/python" -u "$W/persona_lora_serve.py" --base "$R/nemo" \
      --e2 "$W/out/adapter" --e1 "$W/out/adapter_e1" --max-minutes "${SERVE_MIN:-30}"
    return $?
  fi
  if [ -n "${SKIP_GGUF:-}" ]; then step "training (the adapter goes to GGUF off the pod: GitHub ran at ~120 kB/s here)"; else
  step "llama.cpp $LLAMA_TAG (only its convert_lora_to_gguf.py and gguf-py)"
  [ -d "$R/llama.cpp" ] || git clone --quiet --depth 1 --branch "$LLAMA_TAG" https://github.com/ggml-org/llama.cpp "$R/llama.cpp" || return 1
  git -C "$R/llama.cpp" log -1 --format='%H %cd'
  step "training"; fi
  timeout 40m "$R/venv/bin/python" -u "$W/persona_lora_train.py" --data "$W/data" --base "$R/nemo" \
    --out "$W/out/adapter" ${LORA_ARGS:-} || return 1
  cp "$W/out/adapter/train_log.json" "$W/out/train_log.json"
  (cd "$W/out/adapter" && sha256sum adapter_model.safetensors adapter_config.json > SHA256SUMS)
  [ -n "${SKIP_GGUF:-}" ] && return 0
  step "adapter to GGUF"
  PYTHONPATH="$R/llama.cpp/gguf-py" "$R/venv/bin/python" "$R/llama.cpp/convert_lora_to_gguf.py" --base "$R/nemo" \
    --outtype f16 --outfile "$W/out/nova_v1-lora-f16.gguf" "$W/out/adapter" || return 1
  ls -la "$W/out"
  (cd "$W/out" && sha256sum nova_v1-lora-f16.gguf > nova_v1-lora-f16.gguf.sha256)
}

if run; then touch "$W/DONE"; step "ALL DONE"; else touch "$W/FAILED"; step "FAILED"; fi
