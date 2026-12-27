#!/usr/bin/env bash
# One Live Avatar render on the pod, with timing, a VRAM log and a settings record.
# Uses our own copy of the shipped single-GPU command (the shipped script hard-codes
# ENABLE_COMPILE=true), so every setting is explicit and recorded.
#
#   bash /workspace/scripts/run_clip.sh <run_name> <image> <audio> <prompt_file> [extra args...]
#
# Environment knobs (defaults in brackets):
#   FP8=1|0 [1]   COMPILE=false|true [false]   SIZE [704*384]   SEED [420]
#   NUM_CLIP [10000 = the whole audio]
# COMPILE only covers the model; with FP8 on, the FP8 quantize kernel is always torch.compiled
# (liveavatar/utils/fp8_linear.py). Its Inductor/Triton caches live on /workspace, so only the
# first FP8 run after setup pays the autotune time; treat that run (the smoke test) as warm-up.
# SIZE is a maximum area: a 16:9 or 11:6 image gives 704x384 with either 704*384 or 720*400.
# Output: /workspace/runs/<run_name>/ with video.mp4, run.log, vram.csv, settings.json, summary.json
set -uo pipefail

W=${WORKSPACE:-/workspace}   # override only for local rehearsals
R=$W/LiveAvatar
if [[ $# -lt 4 ]]; then
  sed -n '2,15p' "$0"; exit 2
fi
NAME=$1; IMG=$(realpath "$2"); AUD=$(realpath "$3"); PROMPT_FILE=$(realpath "$4"); shift 4
OUT=$W/runs/$NAME
if [[ -e $OUT ]]; then echo "$OUT already exists; choose a new run name" >&2; exit 1; fi
for f in "$IMG" "$AUD" "$PROMPT_FILE"; do [[ -s $f ]] || { echo "missing input: $f" >&2; exit 1; }; done
[[ $AUD == *+* ]] && { echo "audio path must not contain '+' (Live Avatar treats that as multi-speaker)" >&2; exit 1; }
for c in ffmpeg ffprobe gcc; do
  command -v "$c" >/dev/null || { echo "$c is missing (pod restarted?): re-run setup_gpu.sh first" >&2; exit 1; }
done
mkdir -p "$OUT"

export PATH="$W/bin:$PATH" HF_HOME="$W/.cache/huggingface" HF_HUB_DISABLE_TELEMETRY=1 PYTHONUNBUFFERED=1
export ENABLE_COMPILE=${COMPILE:-false}
export CUDA_VISIBLE_DEVICES=0 NCCL_DEBUG=WARN NCCL_DEBUG_SUBSYS=OFF
export TORCHINDUCTOR_CACHE_DIR=$W/.cache/torchinductor TRITON_CACHE_DIR=$W/.cache/triton
FP8=${FP8:-1}; SIZE=${SIZE:-704*384}; SEED=${SEED:-420}; NUM_CLIP=${NUM_CLIP:-10000}

args=(
  --ulysses_size 1 --task s2v-14B --size "$SIZE" --base_seed "$SEED"
  --training_config liveavatar/configs/s2v_causal_sft.yaml
  --offload_model True --convert_model_dtype
  --prompt "$(cat "$PROMPT_FILE")" --image "$IMG" --audio "$AUD"
  --infer_frames 48 --load_lora --lora_path_dmd Quark-Vision/Live-Avatar
  --sample_steps 4 --sample_guide_scale 0 --num_clip "$NUM_CLIP"
  --num_gpus_dit 1 --sample_solver euler --single_gpu
  --ckpt_dir ckpt/Wan2.2-S2V-14B/ --save_file "$OUT/video.mp4"
)
[[ $FP8 == 1 ]] && args+=(--fp8)
args+=("$@")

nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu --format=csv,noheader,nounits \
  -lms 1000 > "$OUT/vram.csv" &
VRAM_PID=$!
trap 'kill "$VRAM_PID" 2>/dev/null' EXIT

echo "run $NAME: fp8=$FP8 compile=$ENABLE_COMPILE size=$SIZE seed=$SEED num_clip=$NUM_CLIP"
DIRTY=$(git -C "$R" status --porcelain 2>/dev/null)
SFPS=$(sed -n 's/^wan_shared_cfg\.sample_fps *= *\([0-9][0-9]*\).*/\1/p' "$R/liveavatar/models/wan/wan_2_2/configs/shared_config.py" 2>/dev/null)
[[ -n $DIRTY ]] && printf 'NOTE: Live Avatar code has local changes (recorded in settings.json):\n%s\n' "$DIRTY"
T0=$(date +%s)
cd "$R" || { echo "cannot cd to $R (setup not run?)" >&2; exit 1; }
"$W/venv/bin/torchrun" --nproc_per_node=1 --master_port=29101 \
  minimal_inference/s2v_streaming_interact.py "${args[@]}" 2>&1 |
  while IFS= read -r line; do printf '[%(%s)T] %s\n' -1 "$line"; done | tee "$OUT/run.log"
RC=${PIPESTATUS[0]}
T1=$(date +%s)
kill "$VRAM_PID" 2>/dev/null; wait "$VRAM_PID" 2>/dev/null

# Live Avatar drops the first 3 frames of clip 0 (causal_s2v_pipeline.py:1169, unless --enable_online_decode)
# but muxes the audio from 0 s, so the picture runs 3 frames ahead of the sound (p10: mouth led by 160 ms).
# video_synced.mp4 holds the first frame for 3 extra frames, so the picture starts 3 frames later and lines up.
# The audio is never cut or shifted (David, 2026-12-17: the voice file is used as is), and video.mp4 stays exactly
# as Live Avatar wrote it. The picture is re-encoded at CRF 12, close to lossless.
AOFF=""
if [[ $RC == 0 && -s $OUT/video.mp4 && -n $SFPS && " ${args[*]} " != *" --enable_online_decode "* ]]; then
  AOFF=$(awk -v f="$SFPS" 'BEGIN { printf "%.4f", 3 / f }')
  ffmpeg -v error -y -i "$OUT/video.mp4" -i "$AUD" -filter_complex "[0:v]tpad=start=3:start_mode=clone[v]" \
    -map "[v]" -map 1:a -c:v libx264 -crf 12 -preset medium -pix_fmt yuv420p -c:a aac -b:a 192k -shortest \
    "$OUT/video_synced.mp4" && echo "synced copy: video_synced.mp4 (picture delayed ${AOFF} s to undo the 3 dropped frames; audio untouched)"
fi

LA_W="$W" LA_SFPS="$SFPS" LA_DIRTY="$DIRTY" LA_AOFF="$AOFF" "$W/venv/bin/python" -I - "$OUT/settings.json" "$NAME" "$T0" "$T1" "$RC" "$FP8" "$ENABLE_COMPILE" \
  "$SIZE" "$SEED" "$NUM_CLIP" "$IMG" "$AUD" "$PROMPT_FILE" "${args[@]}" <<'EOF'
import json, subprocess, sys
(out, name, t0, t1, rc, fp8, compile_, size, seed, num_clip, img, aud, prompt_file), argv = sys.argv[1:14], sys.argv[14:]
gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
                     capture_output=True, text=True).stdout.strip()
import os, re
W = os.environ.get("LA_W", "/workspace")
cf = os.path.join(W, "logs", "liveavatar_commit.txt")
commit = open(cf).read().strip() if os.path.exists(cf) else ""
repo = os.path.join(W, "LiveAvatar")
# the LoRA is re-resolved from the Hub on every run, so read the revision this run used, falling back to setup's record
lf = [os.path.join(repo, "ckpt/LiveAvatar/models--Quark-Vision--Live-Avatar/refs/main"), os.path.join(W, "logs", "lora_revision.txt")]
lora_rev = next((open(f).read().strip() for f in lf if os.path.exists(f)), "")
changes = os.environ.get("LA_DIRTY", "").split("\n")   # captured when the run started
sfps = os.environ.get("LA_SFPS", "")
aoff = os.environ.get("LA_AOFF", "")
json.dump({"run": name, "t_start": int(t0), "t_end": int(t1), "rc": int(rc), "fp8": fp8 == "1",
           "compile": compile_, "fp8_kernel_compiled_anyway": fp8 == "1", "size": size, "seed": int(seed), "num_clip": int(num_clip),
           "image": img, "audio": aud, "prompt": open(prompt_file).read().strip(),
           "gpu": gpu, "liveavatar": commit, "lora_revision": lora_rev,
           "repo_local_changes": [c for c in changes if c.strip()], "sample_fps": int(sfps) if sfps.isdigit() else None,
           "synced_video_delay_s": float(aoff) if aoff else None,
           "argv": argv}, open(out, "w"), indent=2)
EOF

"$W/venv/bin/python" -I "$W/scripts/summarize_run.py" "$OUT"
exit "$RC"
