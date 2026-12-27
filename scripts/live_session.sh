#!/usr/bin/env bash
# Live test bench, GPU session helper (2026-12-25). Runs on the OptiPlex. The pod must already be running.
#   bash scripts/live_session.sh refresh IP PORT   copy the bench's files to the pod and re-apply the code patches
#   bash scripts/live_session.sh start   IP PORT   start the bench on the pod and the relay here (tmux session "live")
#   bash scripts/live_session.sh logs    IP PORT   copy the pod's bench logs to runs/live_logs/ here
# The bench stops the pod by itself after 5 minutes with no prompt, 2 minutes without the OptiPlex, or on the page's
# Stop button; the pod's server-side stopAt is the last backstop.
set -euo pipefail
cd "$(dirname "$0")/.."
CMD=${1:?refresh, start or logs}; IP=${2:?pod IP}; PORT=${3:?pod SSH port}
KEY=~/.ssh/runpod_ed25519
SSHO=(-i "$KEY" -p "$PORT" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 -o ServerAliveInterval=30
      -o ServerAliveCountMax=6)
ssh_pod() { ssh "${SSHO[@]}" "root@$IP" "$@"; }

case $CMD in
refresh)
  scp -q -i "$KEY" -P "$PORT" -o StrictHostKeyChecking=accept-new \
    scripts/live_af.py scripts/live_director.py scripts/live_proto.py scripts/live_run.sh "root@$IP:/workspace/scripts/"
  scp -q -i "$KEY" -P "$PORT" scripts/af_patches/*.patch "root@$IP:/workspace/scripts/af_patches/"
  scp -q -i "$KEY" -P "$PORT" inputs/s8_prompts.json inputs/mobile_low2_448x832.png "root@$IP:/workspace/inputs/"
  ssh_pod 'bash /workspace/scripts/setup_af.sh 2>&1 | grep -E "applied|AF SETUP|inference.py imports|torch "'
  # the stop command the bench will use, and whether it can see the pod's id and key (the key is never printed)
  ssh_pod 'runpodctl version 2>&1 | head -1; runpodctl stop pod --help >/dev/null 2>&1 && echo "has: runpodctl stop pod";
           runpodctl pod stop --help >/dev/null 2>&1 && echo "has: runpodctl pod stop";
           for v in RUNPOD_POD_ID RUNPOD_API_KEY; do
             if [ -n "${!v:-}" ]; then echo "$v: in the SSH environment";
             elif tr "\0" "\n" < /proc/1/environ | grep -q "^$v="; then echo "$v: only in /proc/1/environ";
             else echo "$v: MISSING"; fi; done;
           nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader'
  ;;
start)
  # live_run.sh switches the pod off whenever the bench exits, unless it was stopped with "keep the pod on".
  # Refuses if a bench is already running; waits for the bench's "bench ready" line, and fails loudly without it.
  ssh_pod 'L=/workspace/runs/live_logs; mkdir -p $L
           if pgrep -f "[l]ive_af.py" >/dev/null; then echo "A BENCH IS ALREADY RUNNING: not starting another"; exit 3; fi
           nohup setsid bash /workspace/scripts/live_run.sh > $L/bench.out 2>&1 < /dev/null &
           for i in $(seq 60); do
             sleep 1
             grep -q "bench ready" $L/bench.out 2>/dev/null && { echo "bench started; loading the model (log: $L/bench.out)"; exit 0; }
             grep -q "exited with code\|already running" $L/bench.out 2>/dev/null && break
           done
           echo "THE BENCH DID NOT START:"; tail -15 $L/bench.out; exit 4'
  tmux new-session -d -s live -c "$PWD" \
    "python3 -I scripts/live_relay.py --pod root@$IP --ssh-port $PORT; echo; echo 'The relay stopped. Press Enter.'; read"
  echo "relay started in tmux session 'live'; the page is http://10.0.0.181:8000/live/"
  ;;
logs)
  mkdir -p runs/live_logs
  scp -q -r -i "$KEY" -P "$PORT" "root@$IP:/workspace/runs/live_logs/." runs/live_logs/
  ls -la runs/live_logs | tail -5
  ;;
*) echo "unknown command $CMD" >&2; exit 2 ;;
esac
