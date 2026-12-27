#!/usr/bin/env bash
# Start an AvatarForever BATCH (a list of offline runs, batches/NAME.txt) on a running pod. Runs on the OptiPlex.
# Made 2026-12-27 from the Session 10 launcher that set up a brand-new pod and ran batches/session10.txt (2026-12-24);
# the per-session originals are kept, for the record, in docs/session_launchers/. For the LIVE bench use
# scripts/live_session.sh instead.
# Usage:  [SETUP=1] [NOLAUNCH=1] [RUN_TIMEOUT=60m] [HEIGHT=832 WIDTH=448] bash scripts/launch_batch.sh IP PORT NAME
#   1. copies the batch scripts, every patch in scripts/af_patches/, the mouth-check helper with its two face models,
#      and every /workspace/inputs/FILE the batch names (found in inputs/ or inputs/uploads/), and checks their sha256s;
#   2. SETUP=1 (a NEW pod, about 18 min): setup_base.sh, setup_af.sh, then get_gemma.sh with David's Hugging Face token
#      over SSH stdin (never stored on the pod). A pod that was only stopped needs setup_base.sh + setup_af.sh again,
#      because a stop wipes everything outside /workspace: use SETUP=1 then too (the downloads are skipped when present);
#   3. setup_mouth.sh (quick; needed only for --redo-mouth-cmd, but its smoke test checks the copied mouth_check.py);
#   4. checks the patched inference.py has --redo-skips and --redo-mouth-cmd;
#   5. unless NOLAUNCH=1, starts run_af_batch.sh detached; its log is /workspace/runs/af_batch.log on the pod.
# Logs of each setup step: runs/launch_logs/NAME_*.log here. Copy the runs back afterwards with scp (see README.md).
set -euo pipefail
H=${1:?pod IP}; P=${2:?pod SSH port}; B=${3:?batch name, as in batches/NAME.txt}
L=$(cd "$(dirname "$0")/.." && pwd); LOGS=${LOGS:-$L/runs/launch_logs}; mkdir -p "$LOGS"
O=(-i "$HOME/.ssh/runpod_ed25519" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
ssh_() { ssh "${O[@]}" -p "$P" "root@$H" "$@"; }
BATCH=$L/batches/$B.txt
[[ -s $BATCH ]] || { echo "no batch file $BATCH"; exit 1; }
scripts=("$L"/scripts/{run_af.sh,run_af_batch.sh,setup_af.sh,setup_base.sh,get_gemma.sh,avatarforever_requirements.txt,setup_mouth.sh,mouth_check.py,mouth_helper.sh,mouth_requirements.txt})
patches=("$L"/scripts/af_patches/*.patch)
# every /workspace/inputs/NAME on a non-comment line of the batch, found locally in inputs/ or inputs/uploads/
inputs=("$BATCH")
for n in $(grep -v '^\s*#' "$BATCH" | grep -o '/workspace/inputs/[^ |]*' | sed 's#/workspace/inputs/##' | sort -u); do
  case $n in IMG_1803.png|IMG_1806.png)   # the real streamers' screenshots never leave the OptiPlex
    echo "REFUSED: the batch names $n, a real streamer's screenshot that must stay on the OptiPlex"; exit 1;; esac
  f=""; for d in "$L/inputs" "$L/inputs/uploads"; do [[ -s $d/$n ]] && { f=$d/$n; break; }; done
  [[ -n $f ]] || { echo "input not found locally: $n"; exit 1; }
  inputs+=("$f")
done
echo "inputs: ${#inputs[@]} files"
ssh-keygen -R "[$H]:$P" >/dev/null 2>&1 || true   # a restarted pod can come back with new host keys on the same address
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
# setup_af.sh applies every *.patch in the pod's folder, so it must hold exactly ours
here=$(cd "$L/scripts/af_patches" && ls -- *.patch | sort | tr '\n' ' ')
there=$(ssh_ 'cd /workspace/scripts/af_patches && ls -- *.patch | sort | tr "\n" " "')
[[ $here == "$there" ]] || { echo "the pod's af_patches folder holds other patches: [$there] (expected [$here])"; exit 1; }
MD=/workspace/.cache/insightface/models/buffalo_l; LM=$L/localcheck/.insightface/models/buffalo_l
for m in det_10g.onnx 1k3d68.onnx; do
  [[ -s $LM/$m ]] || { echo "face model $m is not on the OptiPlex ($LM): see docs/local_envs/README.md"; exit 1; }
  w=$(sha256sum < "$LM/$m" | cut -d' ' -f1)
  g=$(ssh_ "sha256sum < $MD/$m 2>/dev/null | cut -d' ' -f1" || true)
  if [[ $w != "$g" ]]; then ssh_ "mkdir -p $MD"; scp -q "${O[@]}" -P "$P" "$LM/$m" "root@$H:$MD/"; g=$(ssh_ "sha256sum < $MD/$m | cut -d' ' -f1"); fi
  [[ $w == "$g" ]] || { echo "face model $m: SHA MISMATCH on the pod"; exit 1; }
done
echo "face models on the pod verified"
step() {   # step SCRIPT "DONE LINE" [stdin file]
  local log=$LOGS/${B}_${1%.sh}.log
  echo "[$(date -u +%T)] $1 (log: $log) ..."
  ssh_ "bash /workspace/scripts/$1" < "${3:-/dev/null}" > "$log" 2>&1 || true
  grep -E '^applied|imports OK' "$log" || true
  tail -2 "$log"; grep -q "$2" "$log" || { echo "STOPPED: $1 did not finish"; exit 1; }
}
if [[ ${SETUP:-0} == 1 ]]; then
  step setup_base.sh 'BASE SETUP DONE'
  step setup_af.sh 'AF SETUP DONE'
  [[ -s $HOME/.hf_token ]] || { echo "STOPPED: no Hugging Face token in ~/.hf_token (David fills it in with an editor)"; exit 1; }
  step get_gemma.sh 'GEMMA DONE' "$HOME/.hf_token"   # the token goes over SSH stdin and is never printed
fi
step setup_mouth.sh 'MOUTH SETUP DONE'
ssh_ 'cd /workspace/avatarforever && .venv/bin/python inference.py --help | grep -q -- "When every try of a chunk has a skip"' || { echo "--redo-skips missing on the pod (run with SETUP=1)"; exit 1; }
echo "patched code on the pod has --redo-skips"
ssh_ 'cd /workspace/avatarforever && .venv/bin/python inference.py --help | grep -q -- "--redo-mouth-cmd"' || { echo "--redo-mouth-cmd missing on the pod (run with SETUP=1)"; exit 1; }
echo "patched code on the pod has --redo-mouth-cmd"
if [[ ${NOLAUNCH:-0} == 1 ]]; then echo "[$(date -u +%T)] set up, not launched (NOLAUNCH=1)"; exit 0; fi
ssh_ "cd /workspace/runs && { [ ! -e af_batch.log ] || mv af_batch.log af_batch_before_$B.log; } &&
      (HEIGHT=${HEIGHT:-832} WIDTH=${WIDTH:-448} RUN_TIMEOUT=${RUN_TIMEOUT:-60m} nohup bash /workspace/scripts/run_af_batch.sh /workspace/inputs/$B.txt \
        > /workspace/runs/af_batch_$B.console 2>&1 < /dev/null &)"
sleep 8; ssh_ 'cat /workspace/runs/af_batch.log'
echo "[$(date -u +%T)] LAUNCHED"
ssh_ 'du -sh /workspace 2>/dev/null | tail -1' || true
