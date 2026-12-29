#!/bin/bash
# The gaming show's one command, inside the Beelink box (installed as /usr/local/bin/show; run it with sudo).
#
#   sudo show start [MINUTES] [--gap SECONDS] [--goal "build a small house"] [--no-voice]
#                       start the bot and her commentary for MINUTES (default 20); the bot stops when she does
#   sudo show stop      stop her and the bot now (the run's page is still written)
#   sudo show status    what is running, her last lines, the API spend
#   sudo show goal "collect wood"     give the bot a new goal
#   sudo show cmd "time set 1000"     a Minecraft console command (RCON)
#   sudo show logs      follow her lines as they come
#   sudo show face fake                 her face bench with the stand-in model (no GPU): rehearse the live page
#   sudo show face pod root@IP PORT     her face bench for a GPU session (the pod's bench started by
#                                       scripts/live_session.sh start); needs the RunPod SSH key in /home/show/.ssh
#   sudo show face stop
#
# Pages: http://10.0.0.55:8090/ (status, the bot's view, every run's page, the rules). Everything runs in this box:
# minecraft.service, show-relay.service (the bot's AI, with the key), mindcraft-bot.service + frame-grabber.service
# (while a run is on), show-run (her commentary, one run at a time) and show-pages.service. Paid calls are capped
# by the relay (the bot's $1) and the project's money.budget_usd in inputs/safety_rules.json.
set -euo pipefail
APP=/srv/show/app
MC=/srv/mindcraft/mindcraft

[ "$(id -u)" = 0 ] || { echo "run it with sudo: sudo show $*" >&2; exit 1; }

say_goal() {  # deliver a goal to the bot (waits up to 60 s for it to be in the game)
  local goal
  goal=$(printf '%s' "$1" | tr -d '"$`\\')  # it goes inside !goal("...") in a shell command: no quotes or $
  for _ in $(seq 1 12); do
    if runuser -u mindcraft -- bash -c "cd $MC && timeout 20 node tests/talk.js --timeout 3 --quiet 2 Nova \"!goal(\\\"$goal\\\")\"" >/dev/null 2>&1; then
      echo "goal given: $goal"; return 0
    fi
    sleep 5
  done
  echo "could not reach the bot to give it the goal" >&2; return 1
}

spend() {
  runuser -u show -- python3 -I -c '
import sys; sys.path.insert(0, "/srv/show/app/scripts"); import live_chat as C
b = C.Budget(); rows = b.entries()
bot = C.Budget._total([e for e in rows if e.get("purpose") == "bot"])
print(f"API spend: ${b.spent():.4f} of the project cap; the bot ${bot:.4f} of its own $1")'
}

case "${1:-status}" in
  start)
    shift
    minutes=20 gap=8 goal="" extra=()
    while [ $# -gt 0 ]; do
      case "$1" in
        --gap) gap=$2; shift 2 ;;
        --goal) goal=$2; shift 2 ;;
        --no-voice) extra+=(--no-voice); shift ;;
        [0-9]*) minutes=$1; shift ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
      esac
    done
    [[ "$minutes" =~ ^[0-9]+([.][0-9]+)?$ && "$gap" =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "minutes and gap are numbers" >&2; exit 2; }
    if systemctl is-active -q show-run; then echo "a run is already on: sudo show stop first" >&2; exit 1; fi
    systemctl reset-failed show-run 2>/dev/null || true
    systemctl start minecraft.service show-relay.service xvfb-bot.service
    systemctl start mindcraft-bot.service
    echo "bot starting (its view and the game take about 20 s)"
    if [ -n "$goal" ]; then say_goal "$goal" || true; fi
    limit=$(python3 -c "print(int(float('$minutes') * 60 + 180))")
    systemd-run --quiet --unit show-run --uid show --gid show -p WorkingDirectory=$APP \
      -p RuntimeMaxSec="$limit" -p "ExecStopPost=+/usr/bin/systemctl --no-block stop mindcraft-bot.service" \
      /usr/bin/python3 -I $APP/addons/minecraft/commentator.py --minutes "$minutes" --gap "$gap" "${extra[@]}"
    echo "she's on for $minutes minutes (gap $gap s); follow: sudo show logs; page: http://10.0.0.55:8090/"
    ;;
  stop)
    if systemctl is-active -q show-run; then systemctl stop show-run; echo "stopped her (the page is written)"; fi
    systemctl stop mindcraft-bot.service frame-grabber.service
    echo "bot stopped"
    ;;
  status)
    for u in minecraft show-relay show-pages xvfb-bot mindcraft-bot frame-grabber show-run face-relay face-model; do
      printf '%-15s %s\n' "$u" "$(systemctl is-active $u 2>/dev/null || true)"
    done
    echo; journalctl -u show-run --no-pager -o cat -n 200 2>/dev/null | grep -E '^ +[0-9.]+s ' | tail -n 5 || true
    echo; spend
    ;;
  face)
    shift
    stop_face() { systemctl stop face-relay face-model 2>/dev/null || true; systemctl reset-failed face-relay face-model 2>/dev/null || true; }
    case "${1:-}" in
      fake)
        stop_face
        img=$APP/runs/live_logs/fake_face.png   # a plain placeholder: the stand-in only draws on it
        [ -f "$img" ] || runuser -u show -- python3 -I -c "from PIL import Image; Image.new('RGB', (448, 832), (60, 40, 80)).save('$img')"
        systemd-run --quiet --unit face-model --uid show --gid show -p WorkingDirectory=$APP -p RuntimeMaxSec=3h \
          /usr/bin/python3 -I $APP/scripts/live_af.py --fake --image "$img" --log-dir $APP/runs/live_logs
        sleep 3
        systemd-run --quiet --unit face-relay --uid show --gid show -p WorkingDirectory=$APP -p RuntimeMaxSec=4h \
          -p "ExecStopPost=+/usr/bin/systemctl --no-block stop face-model.service" \
          /usr/bin/python3 -I $APP/scripts/live_relay.py --connect 127.0.0.1:9000 --ffmpeg /usr/bin/ffmpeg
        echo "rehearsal on (stand-in model): http://10.0.0.55:8090/live/   stop: sudo show face stop"
        ;;
      pod)
        pod=${2:?say root@IP}; port=${3:?say the SSH port}
        [[ "$pod" =~ ^root@[0-9.]+$ && "$port" =~ ^[0-9]+$ ]] || { echo "pod is root@IP and port a number" >&2; exit 2; }
        key=/home/show/.ssh/runpod_ed25519
        [ -f "$key" ] || { echo "no RunPod SSH key in the box yet ($key)" >&2; exit 1; }
        stop_face
        systemd-run --quiet --unit face-relay --uid show --gid show -p WorkingDirectory=$APP -p RuntimeMaxSec=4h \
          /usr/bin/python3 -I $APP/scripts/live_relay.py --pod "$pod" --ssh-port "$port" --key "$key" --ffmpeg /usr/bin/ffmpeg
        echo "face bench relay on for $pod:$port: http://10.0.0.55:8090/live/   stop: sudo show face stop"
        ;;
      stop) stop_face; echo "face bench stopped" ;;
      *) echo "sudo show face fake | pod root@IP PORT | stop" >&2; exit 2 ;;
    esac
    ;;
  goal) shift; say_goal "${1:?say the goal}" ;;
  cmd) shift; runuser -u mc -- python3 -I /srv/show/rcon.py "${1:?say the command}" ;;
  logs) journalctl -u show-run -f -o cat ;;
  *) sed -n '2,19p' "$0"; exit 2 ;;
esac
