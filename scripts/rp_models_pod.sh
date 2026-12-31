#!/usr/bin/env bash
# Funny trial round 3 (2026-12-31): serve open roleplay models from Hugging Face on a GPU pod with llama.cpp's server
# in router mode, on 127.0.0.1:8095 only (the box reaches it over an SSH tunnel; nothing is exposed).
# Copy this script and inputs/funny_trials/round3_pod_models.json to /root/rp/ on the pod, then
#   nohup bash /root/rp/rp_models_pod.sh > /root/rp/pod.log 2>&1 &
# - llama.cpp: the official release build (Ubuntu, CUDA 12.8) and its CUDA runtime, checked against the sha256 in
#   the manifest (from GitHub's release API).
# - Models: each GGUF at the pinned revision, 3 downloads at a time in manifest order, checked against the sha256 from
#   Hugging Face's API. A file that fails the check is deleted and never served. /root/rp/ready lists the ready ids.
# - The router starts once the first model is ready. It doesn't re-read presets.ini (b13852), so to serve the models
#   that arrived since, touch /root/rp/restart_router between trial columns (the loop restarts it within 10 s).
# Money: the pod switches itself off SERVE_MIN minutes after this script starts (default 150), or when
# /root/rp/stop_serve appears. The pod's stopAt stays the backstop, and the box deletes the pod when the trial is done.
set -uo pipefail
R=/root/rp
M=$R/models
MAN=$R/round3_pod_models.json
PORT=8095
mkdir -p "$M"
rm -f "$R/stop_serve" "$R/ready" "$R/failed"
touch "$R/ready" "$R/failed"
step() { echo "== $(date -u +%T) $*"; }
START=$(date +%s)

stop_pod() {
  from_pid1() { tr '\0' '\n' < /proc/1/environ | sed -n "s/^$1=//p" | head -1; }
  [ -n "${RUNPOD_POD_ID:-}" ] || RUNPOD_POD_ID=$(from_pid1 RUNPOD_POD_ID)
  [ -n "${RUNPOD_API_KEY:-}" ] || RUNPOD_API_KEY=$(from_pid1 RUNPOD_API_KEY)
  export RUNPOD_POD_ID RUNPOD_API_KEY
  step "switching the pod off"
  timeout 120 runpodctl stop pod "$RUNPOD_POD_ID" || timeout 120 runpodctl pod stop "$RUNPOD_POD_ID"
}

field() { python3 -I -c "import json,sys; m=json.load(open('$MAN')); print(eval(sys.argv[1]))" "$1"; }

step "GPU"; nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
df -h /root | tail -1

step "llama.cpp $(field 'm["llama_cpp"]["tag"]')"
TAG=$(field 'm["llama_cpp"]["tag"]')
n=$(field 'len(m["llama_cpp"]["files"])')
for i in $(seq 0 $((n - 1))); do
  name=$(field "m['llama_cpp']['files'][$i]['name']"); sha=$(field "m['llama_cpp']['files'][$i]['sha256']")
  curl -L --fail --retry 5 -sS -o "$R/$name" "https://github.com/ggml-org/llama.cpp/releases/download/$TAG/$name" || exit 1
  echo "$sha  $R/$name" | sha256sum -c --quiet || { echo "CHECKSUM FAILED: $name"; rm -f "$R/$name"; exit 1; }
  mkdir -p "$R/llama" && tar -xzf "$R/$name" -C "$R/llama"
done
BIN=$(dirname "$(find "$R/llama" -name llama-server -type f | head -1)")
[ -x "$BIN/llama-server" ] || { echo "no llama-server in the release"; exit 1; }
export LD_LIBRARY_PATH="$BIN:$(find "$R/llama" -name 'libcudart.so*' -printf '%h\n' | sort -u | tr '\n' ':')${LD_LIBRARY_PATH:-}"
"$BIN/llama-server" --version 2>&1 | tail -2
# a host whose GPU can't start CUDA (error 802 on 2026-12-31's first pod) would serve from the CPU, 100x slower
"$BIN/llama-server" --list-devices 2>&1 | tee "$R/devices.txt" | tail -3
grep -q "CUDA0" "$R/devices.txt" || { echo "NO CUDA DEVICE: this pod's GPU doesn't work; delete it"; exit 1; }

download() {   # id repo revision file sha256
  local id=$1 repo=$2 rev=$3 file=$4 sha=$5 t0
  t0=$(date +%s)
  if curl -L --fail --retry 5 --retry-delay 5 -sS -o "$M/$file.part" "https://huggingface.co/$repo/resolve/$rev/$file" \
     && echo "$sha  $M/$file.part" | sha256sum -c --quiet; then
    mv "$M/$file.part" "$M/$file"
    echo "$id" >> "$R/ready"
    step "ready $id ($(( $(date +%s) - t0 )) s, $(du -h "$M/$file" | cut -f1))"
  else
    rm -f "$M/$file.part"
    echo "$id" >> "$R/failed"
    step "FAILED $id"
  fi
}

write_presets() {   # every ready model, in manifest order
  python3 -I - "$MAN" "$R/ready" "$M" > "$R/presets.ini.new" <<'PY'
import json, sys
man = json.load(open(sys.argv[1])); ready = set(open(sys.argv[2]).read().split())
print("version = 1\n\n[*]")
print(f"c = {man['server']['ctx']}\nngl = 999\n")
for m in man["models"]:
    if m["id"] in ready:
        print(f"[{m['id']}]\nmodel = {sys.argv[3]}/{m['file']}")
        for k, v in m["preset"].items():
            print(f"{k} = {v}")
        print()
PY
  mv "$R/presets.ini.new" "$R/presets.ini"
}

step "downloads (3 at a time)"
python3 -I -c "
import json
for m in json.load(open('$MAN'))['models']:
    print(m['id'], m['repo'], m['revision'], m['file'], m['sha256'])" > "$R/queue"
( while read -r id repo rev file sha; do
    while [ "$(jobs -rp | wc -l)" -ge 3 ]; do sleep 2; done
    download "$id" "$repo" "$rev" "$file" "$sha" &
  done < "$R/queue"; wait; step "downloads finished: $(wc -l < "$R/ready") ready, $(wc -l < "$R/failed") failed" ) &
DL=$!

SERVER=""
LAST=-1
MAX_S=$(( ${SERVE_MIN:-150} * 60 ))
while :; do
  [ -e "$R/stop_serve" ] && { step "stop_serve found"; break; }
  [ $(( $(date +%s) - START )) -ge $MAX_S ] && { step "time is up (${SERVE_MIN:-150} min)"; break; }
  now=$(wc -l < "$R/ready")
  if [ "$now" -gt 0 ] && [ "$now" -ne "$LAST" ]; then
    write_presets; LAST=$now
    if [ -z "$SERVER" ]; then
      step "starting the router on 127.0.0.1:$PORT"
      "$BIN/llama-server" --host 127.0.0.1 --port $PORT --models-preset "$R/presets.ini" \
        --models-max "$(field 'm["server"]["models_max"]')" -np 1 --no-webui > "$R/server.log" 2>&1 &
      SERVER=$!
    fi
  fi
  if [ -e "$R/restart_router" ] && [ -n "$SERVER" ]; then
    rm -f "$R/restart_router"; write_presets; step "restarting the router ($(wc -l < "$R/ready") models)"
    kill "$SERVER"; wait "$SERVER" 2>/dev/null; SERVER=""; LAST=-1; continue
  fi
  if [ -n "$SERVER" ] && ! kill -0 "$SERVER" 2>/dev/null; then step "the router exited"; tail -20 "$R/server.log"; SERVER=""; LAST=-1; fi
  sleep 10
done
kill "$DL" 2>/dev/null
[ -n "$SERVER" ] && kill "$SERVER" 2>/dev/null
stop_pod
