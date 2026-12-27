#!/usr/bin/env bash
# Run several Live Avatar renders back to back on the pod, so the GPU never sits idle between runs.
#
#   bash /workspace/scripts/run_batch.sh <batch_file>
#
# Each line of the batch file that isn't blank or a # comment is one run, with fields split by |:
#   NAME | IMAGE | AUDIO | PROMPT | ENV (optional) | EXTRA ARGS (optional)
# IMAGE, AUDIO and PROMPT are absolute paths. ENV is space-separated KEY=VALUE pairs for run_clip.sh,
# such as FP8=0, plus SAMPLE_FPS=N. EXTRA ARGS go to Live Avatar, e.g. --offload_kv_cache.
# SAMPLE_FPS=N edits Live Avatar's shared_config.py for that run only. The edit is reverted after
# that run, and on any exit.
# Progress goes to /workspace/runs/batch.log, one line per run. Each run is killed after RUN_TIMEOUT [40m].
# The only supported ways to end a batch early: touch /workspace/runs/STOP (stops after the current run),
# or stop the pod. Killing this script leaves the current render running.
set -uo pipefail

W=${WORKSPACE:-/workspace}   # override only for local rehearsals
R=$W/LiveAvatar
CFG=liveavatar/models/wan/wan_2_2/configs/shared_config.py
mkdir -p "$W/runs"
LOG=$W/runs/batch.log
log() { echo "[$(date -u +%T)] $*" | tee -a "$LOG"; }
if [[ $# -ne 1 || ! -s $1 ]]; then
  log "BATCH REFUSED: batch file missing or empty: ${1:-none given}"; sed -n '2,14p' "$0"; exit 2
fi
BATCH=$(realpath "$1")
rm -f "$W/runs/STOP"

if [[ -n $(git -C "$R" status --porcelain) ]]; then
  log "BATCH REFUSED: Live Avatar has local changes: $(git -C "$R" status --porcelain | tr '\n' ' ')"
  exit 1
fi
# Only now, so a refusal above never throws away someone's edit.
revert() { git -C "$R" checkout -q -- "$CFG" && git -C "$R" diff --quiet -- "$CFG"; }
trap revert EXIT

trim() { local s=$1; s=${s#"${s%%[![:space:]]*}"}; s=${s%"${s##*[![:space:]]}"}; printf '%s' "$s"; }

# Check every line before starting, so a typo can't stop the batch halfway through.
n=0; bad=0; seen=" "
while IFS='|' read -r name img aud prompt envs _ || [[ -n $name ]]; do
  name=$(trim "$name"); [[ -z $name || $name == \#* ]] && continue
  n=$((n + 1))
  for f in "$(trim "$img")" "$(trim "$aud")" "$(trim "$prompt")"; do
    [[ -s $f ]] || { log "missing input in line for $name: $f"; bad=1; }
  done
  [[ -e $W/runs/$name ]] && { log "run name already used: $name"; bad=1; }
  [[ $seen == *" $name "* ]] && { log "run name appears twice in the batch: $name"; bad=1; }
  seen+="$name "
  read -ra pairs <<< "$(trim "${envs:-}")"
  for kv in "${pairs[@]}"; do
    [[ $kv =~ ^[A-Z_][A-Z0-9_]*=[^[:space:]]+$ ]] || { log "bad ENV entry for $name: $kv (want KEY=VALUE)"; bad=1; }
  done
done < "$BATCH"
[[ $bad == 0 && $n -gt 0 ]] || { log "BATCH REFUSED: fix the batch file ($n runs found)"; exit 1; }
log "BATCH START: $n runs from $BATCH"

i=0
while IFS='|' read -r name img aud prompt envs extra || [[ -n $name ]]; do
  name=$(trim "$name"); [[ -z $name || $name == \#* ]] && continue
  i=$((i + 1))
  if [[ -e $W/runs/STOP ]]; then log "STOP file found: skipping $name and the rest"; break; fi
  read -ra env_pairs <<< "$(trim "${envs:-}")"
  read -ra extra_args <<< "$(trim "${extra:-}")"
  run_env=(); fps=""
  for kv in "${env_pairs[@]}"; do
    if [[ $kv == SAMPLE_FPS=* ]]; then fps=${kv#SAMPLE_FPS=}; else run_env+=("$kv"); fi
  done
  if [[ -n $fps ]]; then
    sed -i "s/^wan_shared_cfg.sample_fps = .*/wan_shared_cfg.sample_fps = $fps/" "$R/$CFG"
    grep -q "^wan_shared_cfg.sample_fps = $fps\$" "$R/$CFG" || { log "$name: could not set sample_fps=$fps; skipped"; revert; continue; }
  fi
  log "run $i/$n $name: ${run_env[*]:-defaults}${fps:+ SAMPLE_FPS=$fps} ${extra_args[*]:-}"
  timeout -k 2m "${RUN_TIMEOUT:-40m}" env "${run_env[@]}" bash "$W/scripts/run_clip.sh" "$name" "$(trim "$img")" "$(trim "$aud")" "$(trim "$prompt")" \
    "${extra_args[@]}" > "$W/runs/$name.console" 2>&1 < /dev/null
  rc=$?
  [[ $rc == 124 ]] && log "$name hit the ${RUN_TIMEOUT:-40m} time limit and was killed"
  revert || { log "could not revert $CFG after $name: stopping the batch"; break; }
  log "run $i/$n $name finished rc=$rc: $(grep -m1 '^==== ' "$W/runs/$name.console" | sed 's/^==== //')"
done < "$BATCH"
log "BATCH DONE"
