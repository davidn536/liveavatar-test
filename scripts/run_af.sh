#!/usr/bin/env bash
# One AvatarForever render (LTX-2.3 22B, audio-driven, streaming), with timing, a VRAM log and a settings record.
#   bash /workspace/scripts/run_af.sh <run_name> <image> <audio> <prompt_file> [extra inference.py args]
# Env knobs [defaults]: SEED [420]  HEIGHT [512]  WIDTH [768]  FPS [25]  NUM_FRAMES [smallest 8n+1 covering the audio]
# The frame count covers the whole audio, so no sound is cut (8.93 s at 25 fps gives 225 frames = 9.0 s).
# Everything else is the model's default: 4 sigmas, chunks of 4 with 1 history chunk, CRF 12.
# The picture is the first-frame condition. Pre-crop it to WIDTH:HEIGHT (3:2): the code resizes, then centre-crops.
# The saved video carries the source audio unchanged (the code converts it to stereo).
# Output: /workspace/runs/<run_name>/ with video.mp4, run.log, vram.csv, settings.json and summary.json.
# The last console line starts with "==== ".
set -uo pipefail

W=${WORKSPACE:-/workspace}   # override only for local rehearsals
AF=$W/avatarforever
CKPT=$AF/checkpoints/avatarforever-ltx-2.3-22b.safetensors
GEMMA=$AF/checkpoints/gemma-3-12b-it-qat-q4_0-unquantized
PY=$AF/.venv/bin/python
if [[ $# -lt 4 ]]; then sed -n '2,10p' "$0"; exit 2; fi
NAME=$1; IMG=$(realpath "$2"); AUD=$(realpath "$3"); PROMPT_FILE=$(realpath "$4"); shift 4
OUT=$W/runs/$NAME
if [[ -e $OUT ]]; then echo "$OUT already exists; choose a new run name" >&2; exit 1; fi
for f in "$IMG" "$AUD" "$PROMPT_FILE" "$CKPT" "$GEMMA/config.json" "$AF/inference.py"; do
  [[ -s $f ]] || { echo "missing: $f" >&2; exit 1; }
done
[[ -x $PY ]] || { echo "AvatarForever venv missing at $PY: run setup_af.sh" >&2; exit 1; }
command -v ffprobe >/dev/null || { echo "ffprobe is missing (pod restarted?): re-run setup_gpu.sh first" >&2; exit 1; }

SEED=${SEED:-420}; HEIGHT=${HEIGHT:-512}; WIDTH=${WIDTH:-768}; FPS=${FPS:-25}
AUD_S=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$AUD")
[[ $AUD_S =~ ^[0-9.]+$ ]] || { echo "could not read the audio length of $AUD" >&2; exit 1; }
NUM_FRAMES=${NUM_FRAMES:-$(awk -v d="$AUD_S" -v f="$FPS" \
  'BEGIN { n = d * f; c = int(n); if (c < n) c++; print 8 * int((c - 1 + 7) / 8) + 1 }')}
mkdir -p "$OUT"

export HF_HOME="$W/.cache/huggingface" HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_OFFLINE=1
export PYTHONUNBUFFERED=1 CUDA_VISIBLE_DEVICES=0
args=(
  --distilled-checkpoint-path "$CKPT" --gemma-root "$GEMMA"
  --audio-path "$AUD" --prompt "$(cat "$PROMPT_FILE")" --seed "$SEED"
  --height "$HEIGHT" --width "$WIDTH" --num-frames "$NUM_FRAMES" --frame-rate "$FPS"
  --first-frame-condition-image-path "$IMG" --output-path "$OUT/video.mp4"
)
args+=("$@")
# A --seed among the extra args wins (argparse keeps the last one), so record that one.
for ((i = 1; i < $#; i++)); do [[ ${!i} == --seed ]] && { j=$((i + 1)); SEED=${!j}; }; done

nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu --format=csv,noheader,nounits \
  -lms 1000 > "$OUT/vram.csv" &
VRAM_PID=$!
trap 'kill "$VRAM_PID" 2>/dev/null' EXIT

echo "run $NAME: AvatarForever ${WIDTH}x${HEIGHT} ${FPS} fps, $NUM_FRAMES frames for ${AUD_S}s of audio, seed=$SEED, extra: $*"
T0=$(date +%s)
cd "$AF" || exit 1
"$PY" inference.py "${args[@]}" 2>&1 |
  while IFS= read -r line; do printf '[%(%s)T] %s\n' -1 "$line"; done | tee "$OUT/run.log"
RC=${PIPESTATUS[0]}
T1=$(date +%s)
kill "$VRAM_PID" 2>/dev/null; wait "$VRAM_PID" 2>/dev/null
[[ $RC == 0 && ! -s $OUT/video.mp4 ]] && RC=3   # exited cleanly but wrote no video

"$PY" -I - "$OUT" "$NAME" "$T0" "$T1" "$RC" "$SEED" "$IMG" "$AUD" "$PROMPT_FILE" \
  "$(git -C "$AF" rev-parse HEAD 2>/dev/null)" "${args[@]}" <<'EOF'
import json, os, re, subprocess, sys
(out, name, t0, t1, rc, seed, img, aud, prompt_file, commit), argv = sys.argv[1:11], sys.argv[11:]
t0, t1, rc = int(t0), int(t1), int(rc)
gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
                     capture_output=True, text=True).stdout.strip()
json.dump({"run": name, "model": "AvatarForever (LTX-2.3 22B distilled, autoregressive A2V)", "code_commit": commit,
           "t_start": t0, "t_end": t1, "rc": rc, "seed": int(seed), "image": img, "audio": aud,
           "prompt": open(prompt_file).read().strip(), "gpu": gpu, "argv": argv},
          open(os.path.join(out, "settings.json"), "w"), indent=2)
log = open(os.path.join(out, "run.log"), errors="replace").read()
# call_s: inference.py's own timer around the pipeline call. The models load lazily inside that call,
# so it includes loading them. denoise_s: the "Generating" progress bar alone (no loading, no VAE decode).
m = re.search(r"Generation finished in ([\d.]+)s", log)
call_s = float(m.group(1)) if m else None
denoise_s = None
for m in re.finditer(r"Generating: 100%[^\r\n]*?\[(?:(\d+):)?(\d+):(\d+)<", log):
    h, mi, s = m.groups()
    denoise_s = int(h or 0) * 3600 + int(mi) * 60 + int(s)
video = os.path.join(out, "video.mp4")
vid_s = frames = None; wh = ""; has_audio = False
if os.path.isfile(video):
    p = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_entries",
                        "stream=codec_type,width,height,nb_read_packets:format=duration", "-of", "json", video],
                       capture_output=True, text=True)
    try:
        j = json.loads(p.stdout)
        st = next(s for s in j["streams"] if s["codec_type"] == "video")
        has_audio = any(s["codec_type"] == "audio" for s in j["streams"])
        vid_s = float(j["format"]["duration"]); frames = int(st["nb_read_packets"]); wh = f"{st['width']}x{st['height']}"
    except (ValueError, KeyError, StopIteration):
        pass
peak = 0
for line in open(os.path.join(out, "vram.csv"), errors="replace"):
    parts = [x.strip() for x in line.split(",")]
    if len(parts) >= 2 and parts[1].isdigit():
        peak = max(peak, int(parts[1]))
summary = {"run": name, "status": "OK" if rc == 0 else "PROBLEM", "rc": rc, "output_size": wh, "video_s": vid_s,
           "frames": frames, "has_audio": has_audio, "total_s": t1 - t0, "call_s": call_s, "denoise_s": denoise_s,
           "fps_denoise": round(frames / denoise_s, 1) if frames and denoise_s else None,
           "rtf_call": round(call_s / vid_s, 2) if call_s and vid_s else None,
           "rtf_total": round((t1 - t0) / vid_s, 2) if vid_s else None, "peak_vram_gib": round(peak / 1024, 1)}
json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=2)
print(json.dumps(summary))
EOF
echo "==== $NAME: $([[ $RC == 0 ]] && echo OK || echo PROBLEM) (exit code $RC)"
exit "$RC"
