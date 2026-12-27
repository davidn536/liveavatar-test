#!/usr/bin/env bash
# Session 6 launch: copy inputs and scripts to the pod, check sha256s, run setup_gpu.sh then setup_af.sh,
# move the old batch log aside, then start the 12-run portrait batch detached.  Usage: s6_launch.sh HOST PORT
set -euo pipefail
H=$1; P=$2; L=/home/davidn333/liveavatar-test; S=/tmp/claude-1000/s/530540725728/scratchpad
O=(-i "$HOME/.ssh/runpod_ed25519" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20)
ssh_() { ssh "${O[@]}" -p "$P" "root@$H" "$@"; }
scripts=("$L"/scripts/{run_af.sh,run_af_batch.sh,setup_af.sh,setup_gpu.sh})
inputs=("$L"/batches/session6.txt "$L"/inputs/mobile_{low,med}{1,2,3}_9x16.png "$L"/inputs/af_prompt_mobile_{low,med}{1,2,3}.txt
        "$L"/inputs/fish_script10.mp3 "$L"/inputs/avatars/fish_script30.mp3)
scp -q "${O[@]}" -P "$P" "${scripts[@]}" "root@$H:/workspace/scripts/"
scp -q "${O[@]}" -P "$P" "${inputs[@]}" "root@$H:/workspace/inputs/"
want=$( { for f in "${scripts[@]}"; do echo "$(sha256sum < "$f" | cut -d' ' -f1) scripts/$(basename "$f")"; done
          for f in "${inputs[@]}"; do echo "$(sha256sum < "$f" | cut -d' ' -f1) inputs/$(basename "$f")"; done; } | sort)
names=$(echo "$want" | awk '{print $2}' | tr '\n' ' ')
got=$(ssh_ "cd /workspace && for f in $names; do echo \"\$(sha256sum < \$f | cut -d' ' -f1) \$f\"; done" | sort)
if [[ $want != "$got" ]]; then echo "SHA MISMATCH"; diff <(echo "$want") <(echo "$got") || true; exit 1; fi
echo "copied and verified $(echo "$want" | wc -l) files"
echo "[$(date -u +%T)] setup_gpu.sh ..."; ssh_ 'bash /workspace/scripts/setup_gpu.sh' > "$S/s6_setup_gpu.log" 2>&1 || true
tail -2 "$S/s6_setup_gpu.log"; grep -q 'SETUP DONE' "$S/s6_setup_gpu.log" || { echo "setup_gpu.sh did not finish"; exit 1; }
echo "[$(date -u +%T)] setup_af.sh ..."; ssh_ 'bash /workspace/scripts/setup_af.sh' > "$S/s6_setup_af.log" 2>&1 || true
tail -2 "$S/s6_setup_af.log"; grep -q 'AF SETUP DONE' "$S/s6_setup_af.log" || { echo "setup_af.sh did not finish"; exit 1; }
ssh_ 'cd /workspace/runs && { [ ! -e af_batch.log ] || mv af_batch.log af_batch_before_s6.log; } &&
      (HEIGHT=800 WIDTH=448 nohup bash /workspace/scripts/run_af_batch.sh /workspace/inputs/session6.txt \
        > /workspace/runs/af_batch6.console 2>&1 < /dev/null &)'
sleep 8; ssh_ 'cat /workspace/runs/af_batch.log'
echo "[$(date -u +%T)] LAUNCHED"
