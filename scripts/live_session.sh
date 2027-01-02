#!/usr/bin/env bash
# Live test bench, GPU session helper (2026-12-25; setup and safer refresh 2026-12-27). Runs on the OptiPlex, or in the
# Beelink box as user show (since 2026-12-30: `sudo show face refresh|start|logs IP PORT`, which sets LIVE_RELAY=none
# and starts the relay as a unit; setup stays on the OptiPlex, the one place with David's Hugging Face token).
# The pod must already be running: IP and PORT are its "SSH over exposed TCP" address (get-pod: ssh.direct).
#   bash scripts/live_session.sh setup   IP PORT   a NEW pod: tools, AvatarForever with its 46 GB checkpoint, and the
#                                                 gated Gemma text encoder (24.4 GB; David's token goes over SSH stdin,
#                                                 never onto the pod's disk). About 18 minutes. Then use start.
#   bash scripts/live_session.sh refresh IP PORT   EVERY restart of a pod set up before: a stop wipes everything outside
#                                                 /workspace (ffmpeg, gcc), so the tools go back on first, then the
#                                                 bench's files and the code patches. A few minutes.
#   bash scripts/live_session.sh start   IP PORT [live_af.py options]   start the bench on the pod (e.g. --gemma-offload
#                                                 if the GPU ran out of memory) and the relay here (tmux session "live")
#   bash scripts/live_session.sh logs    IP PORT   copy the pod's bench logs to runs/live_logs/ here
#   bash scripts/live_session.sh brain   IP PORT [get|serve]   her game-line brain beside her face (2027-01-02):
#                                                 get copies the server and DPO LoRA v2 and downloads Nemo once (24.5 GB,
#                                                 checked; can run while refresh runs); serve (after refresh) starts it
#                                                 with a new per-session token. No option: both. The box's
#                                                 `show face brain` then opens the SSH tunnel to it.
# setup and refresh stop with "STOPPED: ..." at the first step that fails; each setup script's log stays on the pod in
# /workspace/logs/. The bench stops the pod by itself after 5 minutes with no prompt, 2 minutes without the OptiPlex,
# or on the page's Stop button; the pod's server-side stopAt is the last backstop.
set -euo pipefail
cd "$(dirname "$0")/.."
CMD=${1:?setup, refresh, start, brain or logs}; IP=${2:?pod IP}; PORT=${3:?pod SSH port}
shift 3
KEY=~/.ssh/runpod_ed25519
SSHO=(-i "$KEY" -p "$PORT" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 -o ServerAliveInterval=30
      -o ServerAliveCountMax=6)
SCPO=(-i "$KEY" -P "$PORT" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20)
ssh_pod() { ssh "${SSHO[@]}" "root@$IP" "$@"; }

# What the bench and the setup scripts need on the pod (the setup scripts read these from /workspace/scripts).
SCRIPTS=(scripts/live_af.py scripts/live_director.py scripts/live_proto.py scripts/live_voice.py scripts/live_run.sh scripts/setup_base.sh
         scripts/setup_af.sh scripts/get_gemma.sh scripts/avatarforever_requirements.txt scripts/fetch_wheels.py)
PATCHES=(scripts/af_patches/*.patch)
INPUTS=(inputs/s8_prompts.json inputs/mobile_low2_448x832.png)

copy_files() {
  # a restarted pod can come back with new host keys on the same address: forget the old one for this address only
  ssh-keygen -R "[$IP]:$PORT" >/dev/null 2>&1 || true
  ssh_pod 'mkdir -p /workspace/scripts/af_patches /workspace/inputs /workspace/runs/live_logs /workspace/logs'
  scp -q "${SCPO[@]}" "${SCRIPTS[@]}" "root@$IP:/workspace/scripts/"
  scp -q "${SCPO[@]}" "${PATCHES[@]}" "root@$IP:/workspace/scripts/af_patches/"
  scp -q "${SCPO[@]}" "${INPUTS[@]}" "root@$IP:/workspace/inputs/"
  local want got names
  want=$(for f in "${SCRIPTS[@]}" "${PATCHES[@]}" "${INPUTS[@]}"; do
           echo "$(sha256sum < "$f" | cut -d' ' -f1) $f"; done | sort)
  names=$(echo "$want" | awk '{print $2}' | tr '\n' ' ')
  got=$(ssh_pod "cd /workspace && for f in $names; do echo \"\$(sha256sum < \$f | cut -d' ' -f1) \$f\"; done" | sort)
  if [[ $want != "$got" ]]; then
    echo "STOPPED: the files on the pod don't match the OptiPlex's copies:"; diff <(echo "$want") <(echo "$got") || true
    exit 1
  fi
  # setup_af.sh applies every *.patch in that folder, so it must hold exactly ours
  local here there
  here=$(cd scripts/af_patches && ls -- *.patch | sort | tr '\n' ' ')
  there=$(ssh_pod 'cd /workspace/scripts/af_patches && ls -- *.patch | sort | tr "\n" " "')
  if [[ $here != "$there" ]]; then
    echo "STOPPED: the pod's af_patches folder holds other patches: [$there] (expected [$here])"; exit 1
  fi
  echo "copied and checked $(echo "$want" | wc -l) files"
}

run_step() {   # run_step SCRIPT "DONE LINE" [file for its stdin]
  local s=$1 done=$2 in=${3:-/dev/null} log=/workspace/logs/${1%.sh}.out
  echo "[$(date -u +%T)] $s (its log on the pod: $log) ..."
  if ssh_pod "bash /workspace/scripts/$s > $log 2>&1; rc=\$?
              grep -E '^applied|imports OK|^ffmpeg version|^uv |^torch |^== ' $log | tail -14; tail -1 $log
              [ \$rc -eq 0 ] && grep -q '$done' $log" < "$in"; then
    return 0
  fi
  echo "STOPPED: $s did not finish. The end of its log:"; ssh_pod "tail -15 $log" || true
  exit 1
}

checks() {
  ssh_pod 'grep -q chunk_done_fn /workspace/avatarforever/packages/ltx-pipelines/src/ltx_pipelines/utils/autoregressive.py' \
    || { echo "STOPPED: the live patch (05) is not in the pod's AvatarForever code"; exit 1; }
  ssh_pod 'grep -q audio_chunk_fn /workspace/avatarforever/packages/ltx-pipelines/src/ltx_pipelines/utils/autoregressive.py' \
    || { echo "STOPPED: the live voice patch (06) is not in the pod's AvatarForever code"; exit 1; }
  echo "the pod's AvatarForever code has the live patch and the live voice patch"
  # the stop command the bench will use, and whether it can see the pod's id and key (the key is never printed).
  # The bench refuses to start if any of the three is missing (see README.md, "If the pod can't switch itself off").
  ssh_pod 'runpodctl version 2>&1 | head -1; runpodctl stop pod --help >/dev/null 2>&1 && echo "has: runpodctl stop pod";
           runpodctl pod stop --help >/dev/null 2>&1 && echo "has: runpodctl pod stop";
           for v in RUNPOD_POD_ID RUNPOD_API_KEY; do
             if [ -n "${!v:-}" ]; then echo "$v: in the SSH environment";
             elif tr "\0" "\n" < /proc/1/environ | grep -q "^$v="; then echo "$v: only in /proc/1/environ";
             else echo "$v: MISSING"; fi; done;
           nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader'
}

case $CMD in
setup)
  [[ -s ~/.hf_token ]] || { echo "STOPPED: no Hugging Face token in ~/.hf_token (David fills it in with an editor)"; exit 1; }
  copy_files
  run_step setup_base.sh "BASE SETUP DONE"
  run_step setup_af.sh "AF SETUP DONE"
  run_step get_gemma.sh "GEMMA DONE" ~/.hf_token
  checks
  ;;
refresh)
  copy_files
  run_step setup_base.sh "BASE SETUP DONE"
  run_step setup_af.sh "AF SETUP DONE"
  checks
  ;;
start)
  # live_run.sh switches the pod off whenever the bench exits, unless it was stopped with "keep the pod on".
  # Refuses if a bench is already running; waits for the bench's "bench ready" line, and fails loudly without it.
  # An old relay left in tmux session "live" would make the relay step fail after the bench started (tmux refuses
  # a second session of that name), so check that first.
  # "=live" matches the name exactly: a bare "live" also matches any session whose name starts with it (2026-12-28:
  # "liveavatar", the session Claude runs in, made start refuse).
  RELAY=${LIVE_RELAY:-tmux}   # none: the caller starts the relay (the box's `show face start` does)
  if [[ $RELAY == tmux ]] && tmux has-session -t "=live" 2>/dev/null; then
    echo "A RELAY IS STILL IN TMUX SESSION 'live' (from an earlier sitting): end it first (tmux attach -t live,"
    echo "Ctrl-C, then Enter), then run start again. Nothing was started."
    exit 5
  fi
  EXTRA=""
  [[ $# -gt 0 ]] && EXTRA=$(printf ' %q' "$@")
  ssh_pod 'L=/workspace/runs/live_logs; mkdir -p $L
           if pgrep -f "[l]ive_af.py" >/dev/null; then echo "A BENCH IS ALREADY RUNNING: not starting another"; exit 3; fi
           nohup setsid bash /workspace/scripts/live_run.sh'"$EXTRA"' > $L/bench.out 2>&1 < /dev/null &
           for i in $(seq 60); do
             sleep 1
             grep -q "bench ready" $L/bench.out 2>/dev/null && { echo "bench started; loading the model (log: $L/bench.out)"; exit 0; }
             grep -q "exited with code\|already running" $L/bench.out 2>/dev/null && break
           done
           echo "THE BENCH DID NOT START:"; tail -15 $L/bench.out; exit 4'
  if [[ $RELAY == none ]]; then
    echo "the bench is starting on the pod; start the relay now (the box's show face start does)"
    exit 0
  fi
  tmux new-session -d -s live -c "$PWD" \
    "python3 -I scripts/live_relay.py --pod root@$IP --ssh-port $PORT; echo; echo 'The relay stopped. Press Enter.'; read"
  echo "relay started in tmux session 'live'; the page is http://10.0.0.181:8000/live/"
  ;;
brain)
  WHAT=${1:-both}
  [[ $WHAT == get || $WHAT == serve || $WHAT == both ]] || { echo "brain IP PORT [get|serve]"; exit 2; }
  AD=runs/persona_lora/nova_v2_dpo
  PAD=/workspace/models/nova_v2_dpo
  if [[ $WHAT != serve ]]; then
    [[ -s $AD/adapter_model.safetensors ]] || { echo "STOPPED: no LoRA in $AD"; exit 1; }
    sha256sum --quiet -c "$AD/SHA256SUMS" || { echo "STOPPED: the LoRA here doesn't match its sums"; exit 1; }
    ssh_pod "mkdir -p /workspace/scripts /workspace/logs /workspace/runs/live_logs $PAD"
    scp -q "${SCPO[@]}" scripts/nova_brain_serve.py scripts/get_nemo.sh "root@$IP:/workspace/scripts/"
    want=$(sha256sum < scripts/nova_brain_serve.py | cut -d' ' -f1)$(sha256sum < scripts/get_nemo.sh | cut -d' ' -f1)
    got=$(ssh_pod 'cd /workspace/scripts && echo "$(sha256sum < nova_brain_serve.py | cut -d" " -f1)$(sha256sum < get_nemo.sh | cut -d" " -f1)"')
    [[ $want == "$got" ]] || { echo "STOPPED: the brain's scripts on the pod don't match"; exit 1; }
    sed "s#  $AD/#  #" "$AD/SHA256SUMS" | ssh_pod "cat > $PAD/SHA256SUMS.pod"
    if ! ssh_pod "cd $PAD && sha256sum --quiet -c SHA256SUMS.pod" 2>/dev/null; then
      echo "[$(date -u +%T)] copying DPO LoRA v2 to the pod (218 MB)"
      scp -q "${SCPO[@]}" "$AD/adapter_model.safetensors" "$AD/adapter_config.json" "root@$IP:$PAD/"
    fi
    ssh_pod "cd $PAD && sha256sum --quiet -c SHA256SUMS.pod" || { echo "STOPPED: the LoRA on the pod doesn't match"; exit 1; }
    echo "DPO LoRA v2 is on the pod and checked"
    run_step get_nemo.sh "NEMO DONE"
  fi
  if [[ $WHAT != get ]]; then
    ssh_pod '[ -x /workspace/avatarforever/.venv/bin/python ]' \
      || { echo "STOPPED: no AvatarForever venv on the pod yet (run refresh first)"; exit 1; }
    ( umask 077; python3 -I -c 'import secrets; print(secrets.token_urlsafe(32))' > ~/.nova_brain_token )
    ssh_pod 'umask 077; cat > /dev/shm/nova_brain_token' < ~/.nova_brain_token
    # by its process id: a pkill -f by name would also match this very shell, whose script names the server
    # (2027-01-02: it killed its own SSH session, exit 255)
    ssh_pod 'L=/workspace/logs/nova_brain.log P=/workspace/runs/live_logs/nova_brain.pid
             if [ -s $P ] && kill -0 "$(cat $P)" 2>/dev/null; then kill "$(cat $P)"; echo "stopped the old brain server"; sleep 4; fi
             HF_HUB_OFFLINE=1 nohup setsid /workspace/avatarforever/.venv/bin/python -u /workspace/scripts/nova_brain_serve.py \
               --base /workspace/models/nemo-instruct-2407 --adapter /workspace/models/nova_v2_dpo \
               --token-file /dev/shm/nova_brain_token > $L 2>&1 < /dev/null &
             echo $! > $P
             for i in $(seq 300); do
               sleep 2
               grep -q "^serving on" $L && { grep "model loaded" $L; echo "the brain is up on the pod (log: $L)"; exit 0; }
               kill -0 "$(cat $P)" 2>/dev/null || break
             done
             echo "THE BRAIN DID NOT START:"; tail -15 $L; exit 4'
  fi
  ;;
logs)
  mkdir -p runs/live_logs
  scp -q -r "${SCPO[@]}" "root@$IP:/workspace/runs/live_logs/." runs/live_logs/
  ls -la runs/live_logs | tail -5
  ;;
*) echo "unknown command $CMD" >&2; exit 2 ;;
esac
