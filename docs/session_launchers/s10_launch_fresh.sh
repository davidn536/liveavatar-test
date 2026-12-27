#!/usr/bin/env bash
# Session 10 launch, FRESH pod (new Community Cloud H100, 2026-12-24): copy scripts, patches 01-04, the mouth-check helper and its two face models and every input the batch names to the pod, check sha256s,
# optionally run setup (SETUP=1: setup_gpu.sh then setup_af.sh), check --redo-skips, start the batch detached.
# Usage: [SETUP=1] [RUN_TIMEOUT=60m] s10_launch.sh HOST PORT BATCHNAME   (batches/BATCHNAME.txt)
set -euo pipefail
H=$1; P=$2; B=$3; L=/home/davidn333/liveavatar-test; S=/tmp/claude-1000/s/530540725728/scratchpad
O=(-i "$HOME/.ssh/runpod_ed25519" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
ssh_() { ssh "${O[@]}" -p "$P" "root@$H" "$@"; }
BATCH=$L/batches/$B.txt
scripts=("$L"/scripts/{run_af.sh,run_af_batch.sh,setup_af.sh,setup_base.sh,get_gemma.sh,avatarforever_requirements.txt,setup_mouth.sh,mouth_check.py,mouth_helper.sh,mouth_requirements.txt})
patches=("$L"/scripts/af_patches/{01_prompt_schedule,02_reference_guide,03_redo_skips,04_missed_words}.patch)
# every /workspace/inputs/NAME on a non-comment line of the batch, found locally in inputs/ or inputs/uploads/
inputs=("$BATCH")
for n in $(grep -v '^\s*#' "$BATCH" | grep -o '/workspace/inputs/[^ |]*' | sed 's#/workspace/inputs/##' | sort -u); do
  f=""; for d in "$L/inputs" "$L/inputs/uploads"; do [[ -s $d/$n ]] && { f=$d/$n; break; }; done
  [[ -n $f ]] || { echo "input not found locally: $n"; exit 1; }
  inputs+=("$f")
done
echo "inputs: ${#inputs[@]} files"
ssh_ '[ ! -e /workspace/runs/af_batch.log ] || grep -q "BATCH DONE" /workspace/runs/af_batch.log' || { echo "the last batch did not finish: not starting $B"; exit 1; }
ssh_ 'pgrep -f "[r]un_af_batch.sh" >/dev/null' && { echo "a batch process is still running: not starting $B"; exit 1; }
ssh_ 'mkdir -p /workspace/scripts/af_patches /workspace/inputs /workspace/runs'
scp -q "${O[@]}" -P "$P" "${scripts[@]}" "root@$H:/workspace/scripts/"
scp -q "${O[@]}" -P "$P" "${patches[@]}" "root@$H:/workspace/scripts/af_patches/"
scp -q "${O[@]}" -P "$P" "${inputs[@]}" "root@$H:/workspace/inputs/"
want=$( { for f in "${scripts[@]}"; do echo "$(sha256sum < "$f" | cut -d' ' -f1) scripts/$(basename "$f")"; done
          for f in "${patches[@]}"; do echo "$(sha256sum < "$f" | cut -d' ' -f1) scripts/af_patches/$(basename "$f")"; done
          for f in "${inputs[@]}"; do echo "$(sha256sum < "$f" | cut -d' ' -f1) inputs/$(basename "$f")"; done; } | sort)
names=$(echo "$want" | awk '{print $2}' | tr '\n' ' ')
got=$(ssh_ "cd /workspace && for f in $names; do echo \"\$(sha256sum < \$f | cut -d' ' -f1) \$f\"; done" | sort)
if [[ $want != "$got" ]]; then echo "SHA MISMATCH"; diff <(echo "$want") <(echo "$got") || true; exit 1; fi
echo "copied and verified $(echo "$want" | wc -l) files"
MD=/workspace/.cache/insightface/models/buffalo_l; LM=$L/localcheck/.insightface/models/buffalo_l
for m in det_10g.onnx 1k3d68.onnx; do
  w=$(sha256sum < "$LM/$m" | cut -d' ' -f1)
  g=$(ssh_ "sha256sum < $MD/$m 2>/dev/null | cut -d' ' -f1" || true)
  if [[ $w != "$g" ]]; then ssh_ "mkdir -p $MD"; scp -q "${O[@]}" -P "$P" "$LM/$m" "root@$H:$MD/"; g=$(ssh_ "sha256sum < $MD/$m | cut -d' ' -f1"); fi
  [[ $w == "$g" ]] || { echo "face model $m: SHA MISMATCH on the pod"; exit 1; }
done
echo "face models on the pod verified"
ssh_ 'ls /workspace/scripts/af_patches/'   # only our four patches may be there: setup applies every *.patch
if [[ ${SETUP:-0} == 1 ]]; then
  echo "[$(date -u +%T)] setup_base.sh ..."; ssh_ 'bash /workspace/scripts/setup_base.sh' > "$S/s10f_setup_base.log" 2>&1 || true
  tail -2 "$S/s10f_setup_base.log"; grep -q 'BASE SETUP DONE' "$S/s10f_setup_base.log" || { echo "setup_base.sh did not finish"; exit 1; }
  echo "[$(date -u +%T)] setup_af.sh ..."; ssh_ 'bash /workspace/scripts/setup_af.sh' > "$S/s10f_setup_af.log" 2>&1 || true
  grep -E '^applied|imports OK' "$S/s10f_setup_af.log" || true
  tail -2 "$S/s10f_setup_af.log"; grep -q 'AF SETUP DONE' "$S/s10f_setup_af.log" || { echo "setup_af.sh did not finish"; exit 1; }
  echo "[$(date -u +%T)] get_gemma.sh (David's token over SSH stdin, never on the pod's disk) ..."
  ssh_ 'bash /workspace/scripts/get_gemma.sh' < "$HOME/.hf_token" > "$S/s10f_gemma.log" 2>&1 || true
  tail -2 "$S/s10f_gemma.log"; grep -q 'GEMMA DONE' "$S/s10f_gemma.log" || { echo "get_gemma.sh did not finish"; exit 1; }
fi
if true; then  # every launch: quick, and its smoke test runs the mouth_check.py just copied
  echo "[$(date -u +%T)] setup_mouth.sh ..."; ssh_ 'bash /workspace/scripts/setup_mouth.sh' > "$S/s10f_setup_mouth.log" 2>&1 || true
  tail -3 "$S/s10f_setup_mouth.log"; grep -q 'MOUTH SETUP DONE' "$S/s10f_setup_mouth.log" || { echo "setup_mouth.sh did not finish"; exit 1; }
fi
ssh_ 'cd /workspace/avatarforever && .venv/bin/python inference.py --help | grep -q -- "When every try of a chunk has a skip"' || { echo "--redo-skips missing on the pod"; exit 1; }
echo "patched code on the pod has --redo-skips"
ssh_ 'cd /workspace/avatarforever && .venv/bin/python inference.py --help | grep -q -- "--redo-mouth-cmd"' || { echo "--redo-mouth-cmd missing on the pod"; exit 1; }
echo "patched code on the pod has --redo-mouth-cmd"
if [[ ${NOLAUNCH:-0} == 1 ]]; then echo "[$(date -u +%T)] set up, not launched (NOLAUNCH=1)"; exit 0; fi
ssh_ "cd /workspace/runs && { [ ! -e af_batch.log ] || mv af_batch.log af_batch_before_$B.log; } &&
      (HEIGHT=832 WIDTH=448 RUN_TIMEOUT=${RUN_TIMEOUT:-60m} nohup bash /workspace/scripts/run_af_batch.sh /workspace/inputs/$B.txt \
        > /workspace/runs/af_batch_$B.console 2>&1 < /dev/null &)"
sleep 8; ssh_ 'cat /workspace/runs/af_batch.log'
echo "[$(date -u +%T)] LAUNCHED"
ssh_ 'du -sh /workspace 2>/dev/null | tail -1' || true
