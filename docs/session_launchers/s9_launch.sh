#!/usr/bin/env bash
# Session 9 launch: copy scripts, patches 01-03 and every input the batch names to the pod, check sha256s,
# optionally run setup (SETUP=1: setup_gpu.sh then setup_af.sh), check --redo-skips, start the batch detached.
# Usage: [SETUP=1] [RUN_TIMEOUT=50m] s9_launch.sh HOST PORT BATCHNAME   (batches/BATCHNAME.txt)
set -euo pipefail
H=$1; P=$2; B=$3; L=/home/davidn333/liveavatar-test; S=/tmp/claude-1000/s/530540725728/scratchpad
O=(-i "$HOME/.ssh/runpod_ed25519" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20)
ssh_() { ssh "${O[@]}" -p "$P" "root@$H" "$@"; }
BATCH=$L/batches/$B.txt
scripts=("$L"/scripts/{run_af.sh,run_af_batch.sh,setup_af.sh,setup_gpu.sh})
patches=("$L"/scripts/af_patches/{01_prompt_schedule,02_reference_guide,03_redo_skips}.patch)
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
ssh_ 'ls /workspace/scripts/af_patches/'   # only our three patches may be there: setup applies every *.patch
if [[ ${SETUP:-0} == 1 ]]; then
  echo "[$(date -u +%T)] setup_gpu.sh ..."; ssh_ 'bash /workspace/scripts/setup_gpu.sh' > "$S/s9_setup_gpu.log" 2>&1 || true
  tail -2 "$S/s9_setup_gpu.log"; grep -q 'SETUP DONE' "$S/s9_setup_gpu.log" || { echo "setup_gpu.sh did not finish"; exit 1; }
  echo "[$(date -u +%T)] setup_af.sh ..."; ssh_ 'bash /workspace/scripts/setup_af.sh' > "$S/s9_setup_af.log" 2>&1 || true
  grep -E '^applied|imports OK' "$S/s9_setup_af.log" || true
  tail -2 "$S/s9_setup_af.log"; grep -q 'AF SETUP DONE' "$S/s9_setup_af.log" || { echo "setup_af.sh did not finish"; exit 1; }
fi
ssh_ 'cd /workspace/avatarforever && .venv/bin/python inference.py --help | grep -q -- "When every try of a chunk has a skip"' || { echo "--redo-skips missing on the pod"; exit 1; }
echo "patched code on the pod has --redo-skips"
if [[ ${NOLAUNCH:-0} == 1 ]]; then echo "[$(date -u +%T)] set up, not launched (NOLAUNCH=1)"; exit 0; fi
ssh_ "cd /workspace/runs && { [ ! -e af_batch.log ] || mv af_batch.log af_batch_before_$B.log; } &&
      (HEIGHT=832 WIDTH=448 RUN_TIMEOUT=${RUN_TIMEOUT:-30m} nohup bash /workspace/scripts/run_af_batch.sh /workspace/inputs/$B.txt \
        > /workspace/runs/af_batch_$B.console 2>&1 < /dev/null &)"
sleep 8; ssh_ 'cat /workspace/runs/af_batch.log'
echo "[$(date -u +%T)] LAUNCHED"
ssh_ 'du -sh /workspace 2>/dev/null | tail -1' || true
