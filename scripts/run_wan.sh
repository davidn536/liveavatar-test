#!/usr/bin/env bash
# One render with the base Wan2.2-S2V-14B model alone (no Live Avatar LoRA), using Wan's official generate.py,
# with timing, a VRAM log and a settings record. These are the same weights Live Avatar sits on.
#   bash /workspace/scripts/run_wan.sh <run_name> <image> <audio> <prompt_file> [extra generate.py args]
# Env knobs [defaults]: SIZE [832*480] (a maximum area; the shape follows the image)  SEED [420]
#   STEPS [40]  GUIDE [4.5]  WAN_CKPT [/workspace/LiveAvatar/ckpt/Wan2.2-S2V-14B]
# The defaults are Wan's own: 40 steps, guidance 4.5 (so Wan's negative prompt, which lists bad hands, is used),
# and 80-frame clips at 16 fps.
# Output: /workspace/runs/<run_name>/ with video.mp4 (generate.py adds the audio), run.log, vram.csv,
# settings.json and summary.json. The last console line starts with "==== " (run_batch.sh's convention).
set -uo pipefail

W=${WORKSPACE:-/workspace}   # override only for local rehearsals
WAN=$W/Wan2.2
CKPT=${WAN_CKPT:-$W/LiveAvatar/ckpt/Wan2.2-S2V-14B}
if [[ $# -lt 4 ]]; then sed -n '2,11p' "$0"; exit 2; fi
NAME=$1; IMG=$(realpath "$2"); AUD=$(realpath "$3"); PROMPT_FILE=$(realpath "$4"); shift 4
OUT=$W/runs/$NAME
if [[ -e $OUT ]]; then echo "$OUT already exists; choose a new run name" >&2; exit 1; fi
for f in "$IMG" "$AUD" "$PROMPT_FILE"; do [[ -s $f ]] || { echo "missing input: $f" >&2; exit 1; }; done
[[ -f $WAN/generate.py ]] || { echo "Wan2.2 code missing at $WAN" >&2; exit 1; }
[[ -d $CKPT ]] || { echo "Wan2.2-S2V weights missing at $CKPT" >&2; exit 1; }
command -v ffprobe >/dev/null || { echo "ffprobe is missing (pod restarted?): re-run setup_gpu.sh first" >&2; exit 1; }
mkdir -p "$OUT"

export HF_HOME="$W/.cache/huggingface" HF_HUB_DISABLE_TELEMETRY=1 PYTHONUNBUFFERED=1 CUDA_VISIBLE_DEVICES=0
SIZE=${SIZE:-832*480}; SEED=${SEED:-420}; STEPS=${STEPS:-40}; GUIDE=${GUIDE:-4.5}
args=(
  --task s2v-14B --size "$SIZE" --ckpt_dir "$CKPT" --offload_model True --convert_model_dtype
  --prompt "$(cat "$PROMPT_FILE")" --image "$IMG" --audio "$AUD" --base_seed "$SEED"
  --sample_steps "$STEPS" --sample_guide_scale "$GUIDE" --save_file "$OUT/video.mp4"
)
args+=("$@")

nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu --format=csv,noheader,nounits \
  -lms 1000 > "$OUT/vram.csv" &
VRAM_PID=$!
trap 'kill "$VRAM_PID" 2>/dev/null' EXIT

echo "run $NAME: base Wan2.2-S2V (no Live Avatar), size=$SIZE steps=$STEPS guide=$GUIDE seed=$SEED"
T0=$(date +%s)
cd "$WAN" || exit 1
"$W/venv/bin/python" generate.py "${args[@]}" 2>&1 |
  while IFS= read -r line; do printf '[%(%s)T] %s\n' -1 "$line"; done | tee "$OUT/run.log"
RC=${PIPESTATUS[0]}
T1=$(date +%s)
kill "$VRAM_PID" 2>/dev/null; wait "$VRAM_PID" 2>/dev/null
[[ $RC == 0 && ! -s $OUT/video.mp4 ]] && RC=3   # exited cleanly but wrote no video

"$W/venv/bin/python" -I - "$OUT" "$NAME" "$T0" "$T1" "$RC" "$SIZE" "$SEED" "$STEPS" "$GUIDE" "$IMG" "$AUD" "$PROMPT_FILE" \
  "$(git -C "$WAN" rev-parse HEAD 2>/dev/null)" "${args[@]}" <<'EOF'
import json, os, re, subprocess, sys
(out, name, t0, t1, rc, size, seed, steps, guide, img, aud, prompt_file, wan_commit), argv = sys.argv[1:14], sys.argv[14:]
t0, t1, rc = int(t0), int(t1), int(rc)
gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
                     capture_output=True, text=True).stdout.strip()
json.dump({"run": name, "model": "Wan2.2-S2V-14B base (no Live Avatar LoRA)", "wan2.2_commit": wan_commit,
           "t_start": t0, "t_end": t1, "rc": rc, "size": size, "seed": int(seed), "sample_steps": int(steps),
           "guide_scale": float(guide), "sample_fps": 16, "image": img, "audio": aud,
           "prompt": open(prompt_file).read().strip(), "gpu": gpu, "argv": argv},
          open(os.path.join(out, "settings.json"), "w"), indent=2)
# load = start until generate.py logs "Generating video"; gen = the rest (sampling, decode, saving, adding audio)
gen_start = None
for line in open(os.path.join(out, "run.log"), errors="replace"):
    m = re.match(r"\[(\d+)\] .*Generating video", line)
    if m:
        gen_start = int(m.group(1)); break
video = os.path.join(out, "video.mp4")
vid_s = frames = None; wh = ""
if os.path.isfile(video):
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                        "stream=width,height,nb_read_packets:format=duration", "-of", "json", video],
                       capture_output=True, text=True)
    try:
        j = json.loads(p.stdout); st = j["streams"][0]
        vid_s = float(j["format"]["duration"]); frames = int(st["nb_read_packets"]); wh = f"{st['width']}x{st['height']}"
    except (ValueError, KeyError, IndexError):
        pass
peak = 0
for line in open(os.path.join(out, "vram.csv"), errors="replace"):
    parts = [x.strip() for x in line.split(",")]
    if len(parts) >= 2 and parts[1].isdigit():
        peak = max(peak, int(parts[1]))
load_s = gen_start - t0 if gen_start else None
gen_s = t1 - gen_start if gen_start else None
summary = {"run": name, "status": "OK" if rc == 0 else "PROBLEM", "rc": rc, "output_size": wh, "video_s": vid_s,
           "frames": frames, "load_s": load_s, "gen_s": gen_s, "total_s": t1 - t0,
           "rtf_gen": round(gen_s / vid_s, 2) if gen_s and vid_s else None,
           "rtf_total": round((t1 - t0) / vid_s, 2) if vid_s else None, "peak_vram_gib": round(peak / 1024, 1)}
json.dump(summary, open(os.path.join(out, "summary.json"), "w"), indent=2)
print(json.dumps(summary))
EOF
echo "==== $NAME: $([[ $RC == 0 ]] && echo OK || echo PROBLEM) (exit code $RC)"
exit "$RC"
