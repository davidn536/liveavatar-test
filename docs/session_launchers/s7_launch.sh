#!/usr/bin/env bash
# Session 7 launch: copy scripts, patches and inputs to the pod, check sha256s, run setup_gpu.sh then setup_af.sh
# (which applies patches 01/02 on a clean checkout and downloads the Union Control IC-LoRA), move the old batch log
# aside, then start the 7-run motion-control batch detached at 448x832.  Usage: s7_launch.sh HOST PORT
set -euo pipefail
H=$1; P=$2; L=/home/davidn333/liveavatar-test; S=/tmp/claude-1000/s/530540725728/scratchpad
O=(-i "$HOME/.ssh/runpod_ed25519" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20)
ssh_() { ssh "${O[@]}" -p "$P" "root@$H" "$@"; }
scripts=("$L"/scripts/{run_af.sh,run_af_batch.sh,setup_af.sh,setup_gpu.sh})
patches=("$L"/scripts/af_patches/{01_prompt_schedule,02_reference_guide}.patch)
inputs=("$L"/batches/session7.txt "$L"/inputs/mobile_low2_448x832.png "$L"/inputs/af_prompt_mobile_low2{,_nohand,_laugh}.txt
        "$L"/inputs/sched_low2_laugh.json "$L"/inputs/guides/low2_{hold_10s,move_10s,hold_40s}.mp4
        "$L"/inputs/fish_script10.mp3 "$L"/inputs/avatars/fish_script30.mp3)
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
echo "[$(date -u +%T)] setup_gpu.sh ..."; ssh_ 'bash /workspace/scripts/setup_gpu.sh' > "$S/s7_setup_gpu.log" 2>&1 || true
tail -2 "$S/s7_setup_gpu.log"; grep -q 'SETUP DONE' "$S/s7_setup_gpu.log" || { echo "setup_gpu.sh did not finish"; exit 1; }
echo "[$(date -u +%T)] setup_af.sh ..."; ssh_ 'bash /workspace/scripts/setup_af.sh' > "$S/s7_setup_af.log" 2>&1 || true
grep -E '^applied|imports OK|Union Control' "$S/s7_setup_af.log" || true
tail -2 "$S/s7_setup_af.log"; grep -q 'AF SETUP DONE' "$S/s7_setup_af.log" || { echo "setup_af.sh did not finish"; exit 1; }
ssh_ 'cd /workspace/avatarforever && .venv/bin/python inference.py --help | grep -c -- "--reference-video\|--prompt-schedule\|--lora"'
ssh_ 'cd /workspace/runs && { [ ! -e af_batch.log ] || mv af_batch.log af_batch_before_s7.log; } &&
      (HEIGHT=832 WIDTH=448 nohup bash /workspace/scripts/run_af_batch.sh /workspace/inputs/session7.txt \
        > /workspace/runs/af_batch7.console 2>&1 < /dev/null &)'
sleep 8; ssh_ 'cat /workspace/runs/af_batch.log'
echo "[$(date -u +%T)] LAUNCHED"
ssh_ 'du -sh /workspace 2>/dev/null | tail -1' || true   # disk use, after the launch so the GPU does not wait
