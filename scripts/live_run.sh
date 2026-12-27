#!/usr/bin/env bash
# Live test bench launcher, ON THE POD (2026-12-25). Runs scripts/live_af.py, then switches the pod off whatever
# way it ended (a crash, the kernel killing it for memory, a normal stop), except:
#   exit 10  stopped on purpose from the page with "keep the pod on"
#   exit 11  the port was busy (another bench running?): nothing started, nothing stopped
#   --fake or --no-stop-pod among the options (tests)
# It also kills the bench if its watchdog's heartbeat file goes stale for HANG_S seconds (a hang that froze the
# whole Python process), then switches off. Only one launcher runs at a time (a second one exits at once, so a
# repeated start can't stop a working bench). The bench also stops the pod itself; this is the backstop.
# The API key is read from the container's environment and never printed.
#   nohup setsid bash /workspace/scripts/live_run.sh [live_af.py options] > /workspace/runs/live_logs/bench.out 2>&1 &
set -u
LOGS=/workspace/runs/live_logs
HANG_S=${HANG_S:-240}
mkdir -p "$LOGS"
exec 9>"$LOGS/live_run.lock"
flock -n 9 || { echo "$(date -u +%FT%TZ) a bench is already running: not starting another"; exit 0; }
cd /workspace/avatarforever || exit 1
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 PYTHONUNBUFFERED=1 CUDA_VISIBLE_DEVICES=0
rm -f "$LOGS/heartbeat"
.venv/bin/python /workspace/scripts/live_af.py "$@" 9>&- &
PY=$!
T0=$(date +%s)
echo "$PY" > "$LOGS/live_af.pid"
while kill -0 "$PY" 2>/dev/null; do
  sleep 10
  if [ ! -e "$LOGS/heartbeat" ] && [ $(( $(date +%s) - T0 )) -gt 300 ]; then
    echo "$(date -u +%FT%TZ) no heartbeat 300 s after starting: killing the bench"
    kill -9 "$PY" 2>/dev/null
    break
  elif [ -e "$LOGS/heartbeat" ]; then
    age=$(( $(date +%s) - $(stat -c %Y "$LOGS/heartbeat") ))
    if [ "$age" -gt "$HANG_S" ]; then
      echo "$(date -u +%FT%TZ) the bench's heartbeat is ${age} s old: it is frozen, killing it"
      kill -9 "$PY" 2>/dev/null
      break
    fi
  fi
done
wait "$PY"
rc=$?
echo "$(date -u +%FT%TZ) live_af.py exited with code $rc"
case $rc in
  10) echo "stopped on purpose with the pod kept on"; exit 0 ;;
  11) echo "the port was busy: nothing was started, the pod is left as it was"; exit 0 ;;
esac
case " $* " in
  *" --fake "*|*" --no-stop-pod "*) echo "test run (--fake or --no-stop-pod): the pod is left on"; exit 0 ;;
esac
from_pid1() { tr '\0' '\n' < /proc/1/environ | sed -n "s/^$1=//p" | head -1; }
[ -n "${RUNPOD_POD_ID:-}" ] || RUNPOD_POD_ID=$(from_pid1 RUNPOD_POD_ID)
[ -n "${RUNPOD_API_KEY:-}" ] || RUNPOD_API_KEY=$(from_pid1 RUNPOD_API_KEY)
export RUNPOD_POD_ID RUNPOD_API_KEY
for attempt in 1 2 3; do
  echo "$(date -u +%FT%TZ) switching the pod off (backstop, try $attempt)"
  timeout 120 runpodctl stop pod "$RUNPOD_POD_ID" && exit 0
  timeout 120 runpodctl pod stop "$RUNPOD_POD_ID" && exit 0
  sleep 15
done
echo "$(date -u +%FT%TZ) COULD NOT SWITCH THE POD OFF: the server-side stopAt is the last backstop"
exit 1
