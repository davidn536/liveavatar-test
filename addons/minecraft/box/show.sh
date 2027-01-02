#!/bin/bash
# The gaming show's one command, inside the Beelink box (installed as /usr/local/bin/show; run it with sudo).
#
#   sudo show start [MINUTES] [--gap SECONDS] [--goal "build a small house"] [--no-voice] [--face [--record]]
#                       start the bot and her commentary for MINUTES (default 20); the bot stops when she does.
#                       The bot always gets a goal (default: a small wooden house), and bot-watch gives it again
#                       when the bot stands still and silent for 75 s (it froze for 4 minutes on 2027-01-01).
#                       --face: her face bench (sudo show face start|fake first) says each line; --record also
#                       records her face and, when the run ends, makes the phone video (her on top, the game below)
#   sudo show stop      stop her and the bot now (the run's page is still written)
#   sudo show status    what is running, her last lines, the API spend
#   sudo show goal "collect wood"     give the bot a new goal
#   sudo show cmd "time set 1000"     a Minecraft console command (RCON)
#   sudo show logs      follow her lines as they come
#   sudo show temps     the CPU temperature log's summary (page: http://10.0.0.55:8090/temps/)
#   sudo show camera on|off|shot    the game camera without a run (on: the game joins and follows the bot; shot: a
#                       screenshot to the status page's runs/camera_shot.png); a run starts and stops it by itself
#   sudo show camera night natural|vision   the camera's view at night: natural (dark) or night vision (the default
#                       since 2027-01-01: the ground and rooms stay lit; only the camera's own player, not the world)
#   sudo show face fake                 her face bench with the stand-in model (no GPU): rehearse the live page
#   sudo show face refresh IP PORT      a GPU session from the box (the pod running; IP and PORT from its "SSH over
#   sudo show face start IP PORT        exposed TCP" address): refresh after every pod restart, then start (the bench
#                                       on the pod and the relay here; extra options go to live_af.py, e.g.
#                                       --gemma-offload). Uses the RunPod SSH key in /home/show/.ssh. A new pod's setup
#                                       runs on the OptiPlex (David's Hugging Face token stays there).
#   sudo show face pod IP PORT          the relay only, for a bench already running;  face logs IP PORT: its logs
#   sudo show face brain IP PORT [get|serve]   her game-line brain on the pod (Nemo + DPO LoRA v2, 2027-01-02) and
#                       the SSH tunnel to it (127.0.0.1:8095 here); get (the files, once) can run during refresh, serve
#                       after it. Then: sudo show start MIN --face --record --pod-brain
#   sudo show face stop
#
# Pages: http://10.0.0.55:8090/ (status, the game camera's view, every run's page, the rules). Everything runs in
# this box: minecraft.service, show-relay.service (the bot's AI, with the key), mindcraft-bot.service (while a run is
# on), the game camera (game-camera.service with camera-follow.service, and camera-record while a run is on: the real
# Minecraft client on the Radeon, recorded into runs/camera_DATE/), show-run (her commentary, one run at a time) and
# show-pages.service. Paid calls are capped by the relay (the bot's $1) and the project's money.budget_usd in
# inputs/safety_rules.json.
set -euo pipefail
APP=/srv/show/app
MC=/srv/mindcraft/mindcraft
DEFAULT_GOAL="build a small wooden house near here, then keep improving it"
# her live page shows the game beside her (since 2027-01-01), 20 s behind to match her lag (a median 20.5 s on
# 2027-01-01; the page's slider changes it)
SIDE=(--side-view /frame.jpg --side-label "the game" --side-delay-s 20)

[ "$(id -u)" = 0 ] || { echo "run it with sudo: sudo show $*" >&2; exit 1; }

say_goal() {  # deliver a goal to the bot (waits up to 60 s for it to be in the game)
  local goal
  goal=$(printf '%s' "$1" | tr -d '"$`\\')  # it goes inside !goal("...") in a shell command: no quotes or $
  for _ in $(seq 1 12); do
    if runuser -u mindcraft -- bash -c "cd $MC && timeout 20 node tests/talk.js --timeout 3 --quiet 2 Nova \"!goal(\\\"$goal\\\")\"" >/dev/null 2>&1; then
      printf '%s\n' "$goal" > /run/show-goal   # bot-watch gives it again if the bot stands still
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

camera_off() {  # the recording closes cleanly (SIGINT), then the game and its screen stop
  systemctl stop camera-record.service 2>/dev/null || true
  systemctl stop game-camera.service 2>/dev/null || true
  systemctl reset-failed camera-record.service 2>/dev/null || true
}

face_post() {  # face_post PATH JSON: a call to her face bench's relay, as its own page makes it
  curl -s -m 15 -X POST -H "Content-Type: application/json" -H "X-Live-Page: 1" -d "$2" "http://127.0.0.1:8001$1"
}
face_status() {  # face_status KEY: one field of the face bench's status (recording.on, recording.saving, link)
  curl -s -m 10 http://127.0.0.1:8001/live/status | python3 -I -c "
import json, sys
d = json.load(sys.stdin)
for k in sys.argv[1].split('.'):
    d = d.get(k) if isinstance(d, dict) else None
print(d)" "$1"
}

warm_up() {  # one short line through her face before the show (and its recording) starts: on 2026-12-30 her mouth
  # stayed shut through her first line, the first after a long silence. Her greeting clip (David's Fish mp3), then
  # wait until it has played (at most 2 min)
  local clip="inputs/uploads/Lionlisa-2026-12-24-00-42-_excited_-Hiii_-Welcome-in_-I_m-so-happy-you_re.mp3" cid ago
  cid=$(face_post /live/say "{\"clip\": \"$clip\", \"action\": \"\"}" |
        python3 -I -c "import json,sys; print(json.load(sys.stdin).get('client_id',''))" 2>/dev/null) || cid=""
  [[ "$cid" =~ ^[0-9a-f]{6,40}$ ]] || { echo "note: her warm-up line didn't go out; starting anyway" >&2; return 0; }
  echo "her warm-up line is on its way (her greeting, about 4 s; it airs in 20-40 s)"
  for _ in $(seq 1 60); do
    ago=$(face_status "lines.$cid")
    if [[ "$ago" =~ ^[0-9.]+$ ]] && python3 -I -c "import sys; sys.exit(0 if float(sys.argv[1]) > 5 else 1)" "$ago"; then
      echo "warm-up line said"; return 0
    fi
    sleep 2
  done
  echo "note: her warm-up line hasn't played after 2 min; starting anyway" >&2
}

case "${1:-status}" in
  start)
    shift
    minutes=20 gap=8 goal="" extra=() face=0 record=0
    while [ $# -gt 0 ]; do
      case "$1" in
        --gap) gap=$2; shift 2 ;;
        --goal) goal=$2; shift 2 ;;
        --no-voice) extra+=(--no-voice); shift ;;
        --face) face=1; shift ;;
        --record) record=1; shift ;;
        --pod-brain) extra+=(--pod-brain); shift ;;   # her game lines from Nemo + DPO LoRA v2 on the pod (face brain)
        [0-9]*) minutes=$1; shift ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
      esac
    done
    [[ "$minutes" =~ ^[0-9]+([.][0-9]+)?$ && "$gap" =~ ^[0-9]+([.][0-9]+)?$ ]] || { echo "minutes and gap are numbers" >&2; exit 2; }
    if systemctl is-active -q show-run; then echo "a run is already on: sudo show stop first" >&2; exit 1; fi
    post=()
    if [ "$face" = 1 ]; then   # her face says each line: the face bench must be on (sudo show face start|fake)
      [ "$(face_status link)" = True ] || { echo "her face bench isn't connected: sudo show face start IP PORT first" >&2; exit 1; }
      extra+=(--face http://127.0.0.1:8001)
      # 8 s of her video in hand (the page's slider, 2-15 s; 5 s by default). On 2026-12-30 it was 12 s, after two
      # bursts of skip redos (6 and 10 tries, 9 and 15 s of GPU work) emptied a 5 s lead and froze her twice; but
      # her lines then aired 36 s after the moment. Since 2027-01-01 a line starts only once all of it is in hand
      # (the relay's --line-lead whole), so a burst can't freeze her mid-sentence, and 8 s cuts the lag (David:
      # raise it if playback pauses).
      face_post /live/buffer '{"seconds": 8}' >/dev/null || echo "note: couldn't set her video in hand to 8 s" >&2
      warm_up
    fi
    if [ "$record" = 1 ]; then
      [ "$face" = 1 ] || { echo "--record goes with --face" >&2; exit 2; }
      name=$(face_post /live/record '{"on": true}' | python3 -I -c "import json,sys; print(json.load(sys.stdin).get('name',''))")
      [[ "$name" =~ ^live_[0-9_-]+$ ]] || { echo "her face bench didn't start recording" >&2; exit 1; }
      echo "$name" > /run/show-recording
      echo "recording her face: $name"
      post=(-p "ExecStopPost=+/usr/bin/systemd-run --quiet --no-block --unit show-finish /usr/local/bin/show finish")
    fi
    systemctl reset-failed show-run show-finish 2>/dev/null || true
    systemctl start minecraft.service show-relay.service xvfb-bot.service
    systemctl start mindcraft-bot.service
    echo "bot starting (about 20 s)"
    # the game camera: the real client joins as a spectator and follows the bot (camera-follow); its screen is recorded
    # into runs/camera_DATE/ (camera_record.py waits until the game is in the world)
    limit=$(python3 -c "print(int(float('$minutes') * 60 + 180))")
    camdir=$APP/runs/camera_$(date +%Y-%m-%d_%H%M%S)
    install -d -o camera -g camera -m 755 "$camdir"
    echo "$camdir" > /run/show-camera
    systemctl stop camera-record.service 2>/dev/null || true
    systemctl reset-failed camera-record.service 2>/dev/null || true
    systemctl start game-camera.service
    systemd-run --quiet --unit camera-record --uid camera --gid camera -p KillMode=mixed -p KillSignal=SIGINT \
      -p TimeoutStopSec=30 -p RuntimeMaxSec=$((limit + 900)) -p BindsTo=game-camera.service -p After=game-camera.service \
      /usr/bin/python3 -I /srv/show/camera_record.py "$camdir"
    echo "game camera starting (about 30 s), recording into $camdir"
    say_goal "${goal:-$DEFAULT_GOAL}" || true
    systemctl stop bot-watch.service 2>/dev/null || true
    systemctl reset-failed bot-watch.service 2>/dev/null || true
    systemd-run --quiet --unit bot-watch --uid mindcraft --gid mindcraft -p RuntimeMaxSec="$limit" \
      -p BindsTo=mindcraft-bot.service -p After=mindcraft-bot.service /usr/bin/python3 -I /srv/show/bot_watch.py
    stoppost="ExecStopPost=+/usr/bin/systemctl --no-block stop mindcraft-bot.service camera-record.service game-camera.service"
    # a recorded run keeps the camera on until her recording has stopped (show finish stops it)
    [ "$record" = 1 ] && stoppost="ExecStopPost=+/usr/bin/systemctl --no-block stop mindcraft-bot.service"
    systemd-run --quiet --unit show-run --uid show --gid show -p WorkingDirectory=$APP \
      -p RuntimeMaxSec="$limit" -p "$stoppost" "${post[@]}" \
      /usr/bin/python3 -I $APP/addons/minecraft/commentator.py --minutes "$minutes" --gap "$gap" "${extra[@]}"
    echo "she's on for $minutes minutes (gap $gap s); follow: sudo show logs; page: http://10.0.0.55:8090/"
    ;;
  finish)
    # after a --face --record run (show-run starts this as unit show-finish): her last line airs (45 s covers her lag,
    # a median 36 s on 2026-12-30 before the lag fix), the recording stops and saves, then the phone
    # video (stream_video.py: her face on top, the bot's view below) goes into the recording's folder.
    trap camera_off EXIT
    name=$(cat /run/show-recording 2>/dev/null || true)
    [[ "$name" =~ ^live_[0-9_-]+$ ]] || { echo "no recording to finish" >&2; exit 1; }
    sleep 45
    face_post /live/record '{"on": false}' >/dev/null
    for _ in $(seq 1 150); do
      [ "$(face_status recording.on)" = False ] && [ -z "$(face_status recording.saving)" ] && break
      sleep 2
    done
    rm -f /run/show-recording
    camera_off
    game=$(ls -td $APP/runs/minecraft_dryrun_* 2>/dev/null | head -1)
    cam=$(cat /run/show-camera 2>/dev/null || true)
    camopt=()
    if [[ "$cam" == $APP/runs/camera_* ]] && grep -q '"t0"' "$cam/segments.jsonl" 2>/dev/null; then
      camopt=(--camera "$cam" --vaapi /dev/dri/renderD128)   # the game camera's recording, encoded on the Radeon
    elif [ ! -s "$game/game/frames.jsonl" ]; then
      echo "the run kept no game pictures and no camera recording: $game" >&2; exit 1
    fi
    # the game panel behind her by her measured lag (the median from game moment to her first word,
    # addons/minecraft/lag_report.py), so she talks about what's on screen; 30 s when the recording can't tell
    # (with 12 s of video in hand her lines aired a median 33 s after the moment on 2026-12-30 17:50)
    delay=$(runuser -u show -- python3 -I $APP/addons/minecraft/lag_report.py "$APP/runs/$name" "$game" --median-total \
      2>/dev/null) || delay=30
    echo "the game panel runs ${delay} s behind her (her median lag)"
    # on 2 of the 16 CPU threads: the Beelink rebooted under all-core load (2026-12-30), and the build reached 82-86 C.
    # Since 2027-01-01 cool_run.py also pauses it while the CPU is at 80 C or more, until it is back to 70 C
    taskset -c 0-1 runuser -u show -- python3 -I $APP/addons/minecraft/cool_run.py --pause-at 80 --resume-at 70 -- \
      python3 -I $APP/addons/minecraft/stream_video.py "$APP/runs/$name" "$game" --game-delay "$delay" \
      "${camopt[@]}" --ffmpeg /usr/bin/ffmpeg
    echo "the stream: http://10.0.0.55:8090/$name/stream_phone.mp4"
    ;;
  stop)
    if systemctl is-active -q show-run; then systemctl stop show-run; echo "stopped her (the page is written)"; fi
    systemctl stop mindcraft-bot.service frame-grabber.service bot-watch.service 2>/dev/null || true
    echo "bot stopped"
    if [ -f /run/show-recording ]; then
      echo "the game camera stops when her recording is saved (show finish)"
    else
      camera_off; echo "game camera stopped"
    fi
    ;;
  status)
    for u in minecraft show-relay show-pages xvfb-bot mindcraft-bot game-camera camera-follow camera-record show-run face-relay face-model face-brain-tunnel; do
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
          /usr/bin/python3 -I $APP/scripts/live_relay.py --connect 127.0.0.1:9000 --ffmpeg /usr/bin/ffmpeg "${SIDE[@]}"
        echo "rehearsal on (stand-in model): http://10.0.0.55:8090/live/   stop: sudo show face stop"
        ;;
      pod|refresh|start|logs|brain)
        # a GPU session from the box (the pod must be running: its IP and SSH port from get-pod's ssh.direct).
        #   refresh IP PORT: after every pod restart, puts the tools, the bench's files and the patches back (minutes)
        #   start IP PORT [live_af.py options]: starts the bench on the pod, then the relay here
        #   pod IP PORT: the relay only (the bench is already running);  logs IP PORT: the pod's bench logs to the box
        # A new pod's setup needs David's Hugging Face token, which stays on the OptiPlex: run setup there.
        what=$1; ip=${2:?say the pod IP}; port=${3:?say the SSH port}; ip=${ip#root@}; shift 3
        [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ && "$port" =~ ^[0-9]{1,5}$ ]] || { echo "say the pod's IP and SSH port" >&2; exit 2; }
        [[ $what == start || $what == brain || $# -eq 0 ]] || { echo "only start takes options (for live_af.py)" >&2; exit 2; }
        [[ $what != brain || $# -eq 0 || "$*" == get || "$*" == serve ]] || { echo "face brain IP PORT [get|serve]" >&2; exit 2; }
        for o in "$@"; do [[ "$o" =~ ^[A-Za-z0-9._=-]+$ ]] || { echo "odd option: $o" >&2; exit 2; }; done
        key=/home/show/.ssh/runpod_ed25519
        [ -f "$key" ] || { echo "no RunPod SSH key in the box ($key)" >&2; exit 1; }
        session() { runuser -u show -- env HOME=/home/show LIVE_RELAY=none bash $APP/scripts/live_session.sh "$@"; }
        case $what in
          refresh) session refresh "$ip" "$port"; exit ;;
          logs) session logs "$ip" "$port"; exit ;;
          brain)
            session brain "$ip" "$port" "$@"
            [[ "${1:-}" == get ]] && exit 0
            # the tunnel: 127.0.0.1:8095 here -> 127.0.0.1:8095 on the pod (the server listens there only). No restart
            # on failure: if it drops, her game lines fall back to OpenRouter by themselves
            systemctl stop face-brain-tunnel 2>/dev/null || true; systemctl reset-failed face-brain-tunnel 2>/dev/null || true
            systemd-run --quiet --unit face-brain-tunnel --uid show --gid show -p RuntimeMaxSec=4h \
              /usr/bin/ssh -N -i "$key" -p "$port" -o BatchMode=yes -o StrictHostKeyChecking=accept-new \
              -o UserKnownHostsFile=/home/show/.ssh/known_hosts -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 \
              -o ServerAliveCountMax=3 -L 127.0.0.1:8095:127.0.0.1:8095 "root@$ip"
            for i in $(seq 20); do
              sleep 1
              if runuser -u show -- env HOME=/home/show python3 -I $APP/addons/minecraft/commentator.py --pod-brain-check; then
                echo "her pod brain answers through the tunnel; start the show with --pod-brain"; exit 0
              fi
            done
            echo "her pod brain doesn't answer through the tunnel (sudo systemctl status face-brain-tunnel)" >&2; exit 1 ;;
          start) stop_face; session start "$ip" "$port" "$@" ;;
          pod) stop_face ;;
        esac
        systemd-run --quiet --unit face-relay --uid show --gid show -p WorkingDirectory=$APP -p RuntimeMaxSec=4h \
          /usr/bin/python3 -I $APP/scripts/live_relay.py --pod "root@$ip" --ssh-port "$port" --key "$key" --ffmpeg /usr/bin/ffmpeg "${SIDE[@]}"
        echo "face bench relay on for root@$ip:$port: http://10.0.0.55:8090/live/   stop: sudo show face stop"
        ;;
      stop) stop_face; systemctl stop face-brain-tunnel 2>/dev/null || true; echo "face bench stopped" ;;
      *) echo "sudo show face fake | refresh IP PORT | brain IP PORT [get|serve] | start IP PORT [options] | pod IP PORT | logs IP PORT | stop" >&2; exit 2 ;;
    esac
    ;;
  camera)
    case "${2:-}" in
      night)
        case "${3:-}" in
          natural) touch /run/camera-natural-night; echo "natural night for the camera (it follows within a second)" ;;
          vision) rm -f /run/camera-natural-night; echo "night vision for the camera (it follows within a second)" ;;
          *) echo "sudo show camera night natural|vision" >&2; exit 2 ;;
        esac ;;
      on) systemctl start minecraft.service game-camera.service; echo "game camera on (it joins in about 30 s and follows the bot when the bot is in the game)" ;;
      off)
        if systemctl is-active -q show-run || [ -f /run/show-recording ]; then echo "a run is on: it stops the camera itself" >&2; exit 1; fi
        camera_off; echo "game camera off" ;;
      shot)
        systemctl is-active -q game-camera.service || { echo "the game camera is off: sudo show camera on" >&2; exit 1; }
        runuser -u camera -- /usr/local/bin/camctl grim /srv/show/frames/camera_shot.png
        install -o show -g show -m 644 /srv/show/frames/camera_shot.png $APP/runs/camera_shot.png
        echo "http://10.0.0.55:8090/camera_shot.png" ;;
      *) echo "sudo show camera on | off | shot | night natural|vision" >&2; exit 2 ;;
    esac
    ;;
  goal) shift; say_goal "${1:?say the goal}" ;;
  cmd) shift; runuser -u mc -- python3 -I /srv/show/rcon.py "${1:?say the command}" ;;
  logs) journalctl -u show-run -f -o cat ;;
  temps) runuser -u show -- python3 -I /srv/show/temp_log.py --summary --dir "$APP/runs/temps" ;;
  *) sed -n '2,23p' "$0"; exit 2 ;;
esac
