#!/usr/bin/env bash
# Session 8b launch (pod already set up by s8_launch.sh, so no setup): copy scripts, patches and every input the batch
# names to the pod, check sha256s, keep Session 8's batch log as af_batch_s8.log, start the 8b batch detached.
# Usage: s8b_launch.sh HOST PORT
set -euo pipefail
H=$1; P=$2; L=/home/davidn333/liveavatar-test; S=/tmp/claude-1000/s/530540725728/scratchpad
O=(-i "$HOME/.ssh/runpod_ed25519" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20)
ssh_() { ssh "${O[@]}" -p "$P" "root@$H" "$@"; }
BATCH=$L/batches/session8b.txt
scripts=("$L"/scripts/{run_af.sh,run_af_batch.sh,setup_af.sh,setup_gpu.sh})
patches=("$L"/scripts/af_patches/{01_prompt_schedule,02_reference_guide}.patch)
# every /workspace/inputs/NAME on a non-comment line of the batch, found locally in inputs/ or inputs/uploads/
inputs=("$BATCH")
for n in $(grep -v '^\s*#' "$BATCH" | grep -o '/workspace/inputs/[^ |]*' | sed 's#/workspace/inputs/##' | sort -u); do
  f=""; for d in "$L/inputs" "$L/inputs/uploads"; do [[ -s $d/$n ]] && { f=$d/$n; break; }; done
  [[ -n $f ]] || { echo "input not found locally: $n"; exit 1; }
  inputs+=("$f")
done
echo "inputs: ${#inputs[@]} files"
ssh_ 'grep -q "BATCH DONE" /workspace/runs/af_batch.log' || { echo "Session 8 batch still running: not starting 8b"; exit 1; }
ssh_ 'pgrep -f "[r]un_af_batch.sh" >/dev/null' && { echo "a batch process is still running: not starting 8b"; exit 1; }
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
ssh_ 'ls /workspace/scripts/af_patches/'   # only our two patches may be there: setup applies every *.patch
ssh_ 'cd /workspace/avatarforever && .venv/bin/python inference.py --help | grep -c -- "--prompt-schedule"'
ssh_ 'cd /workspace/runs && { [ ! -e af_batch.log ] || mv af_batch.log af_batch_s8.log; } &&
      (HEIGHT=832 WIDTH=448 nohup bash /workspace/scripts/run_af_batch.sh /workspace/inputs/session8b.txt \
        > /workspace/runs/af_batch8b.console 2>&1 < /dev/null &)'
sleep 8; ssh_ 'cat /workspace/runs/af_batch.log'
echo "[$(date -u +%T)] LAUNCHED"
ssh_ 'du -sh /workspace 2>/dev/null | tail -1' || true
