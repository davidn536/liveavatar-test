#!/usr/bin/env bash
# Run several AvatarForever renders back to back on the pod, so the GPU never sits idle between runs.
#
#   bash /workspace/scripts/run_af_batch.sh <batch_file>
#
# Each line of the batch file that isn't blank or a # comment is one run, with fields split by |:
#   NAME | IMAGE | AUDIO | PROMPT | EXTRA ARGS (optional, passed to inference.py, split on spaces)
# IMAGE, AUDIO and PROMPT are absolute paths. Each run goes through run_af.sh.
# Progress goes to /workspace/runs/af_batch.log, one line per run. Each run is killed after RUN_TIMEOUT [30m].
# To end early: touch /workspace/runs/STOP (stops after the current run), or stop the pod.
set -uo pipefail

W=${WORKSPACE:-/workspace}   # override only for local rehearsals
RUN_TIMEOUT=${RUN_TIMEOUT:-30m}
mkdir -p "$W/runs"
LOG=$W/runs/af_batch.log
log() { echo "[$(date -u +%T)] $*" | tee -a "$LOG"; }
if [[ $# -ne 1 || ! -s $1 ]]; then
  log "BATCH REFUSED: batch file missing or empty: ${1:-none given}"; sed -n '2,10p' "$0"; exit 2
fi
BATCH=$(realpath "$1")
rm -f "$W/runs/STOP"

trim() { local s=$1; s=${s#"${s%%[![:space:]]*}"}; s=${s%"${s##*[![:space:]]}"}; printf '%s' "$s"; }

# Check every line before starting, so a typo can't stop the batch halfway through.
n=0; bad=0; seen=" "
while IFS='|' read -r name img aud prompt _ || [[ -n $name ]]; do
  name=$(trim "$name"); [[ -z $name || $name == \#* ]] && continue
  n=$((n + 1))
  [[ $name =~ ^[A-Za-z0-9_.-]+$ ]] || { log "bad run name: $name"; bad=1; }
  for f in "$(trim "$img")" "$(trim "$aud")" "$(trim "${prompt:-}")"; do
    [[ -n $f && -s $f ]] || { log "missing input in line for $name: ${f:-<empty>}"; bad=1; }
  done
  [[ -e $W/runs/$name ]] && { log "run name already used: $name"; bad=1; }
  [[ $seen == *" $name "* ]] && { log "run name appears twice in the batch: $name"; bad=1; }
  seen+="$name "
done < "$BATCH"
[[ $bad == 0 && $n -gt 0 ]] || { log "BATCH REFUSED: fix the batch file ($n runs found)"; exit 1; }
log "BATCH START: $n runs from $BATCH"

i=0
while IFS='|' read -r name img aud prompt extra || [[ -n $name ]]; do
  name=$(trim "$name"); [[ -z $name || $name == \#* ]] && continue
  i=$((i + 1))
  if [[ -e $W/runs/STOP ]]; then log "STOP file found: skipping $name and the rest"; break; fi
  read -ra xargs_ <<< "$(trim "${extra:-}")"
  log "run $i/$n: $name START"
  timeout -k 2m "$RUN_TIMEOUT" bash "$W/scripts/run_af.sh" "$name" "$(trim "$img")" "$(trim "$aud")" "$(trim "$prompt")" \
    "${xargs_[@]}" < /dev/null
  rc=$?
  status=$(grep -o '"status": "[A-Z]*"' "$W/runs/$name/summary.json" 2>/dev/null | cut -d'"' -f4)
  log "run $i/$n: $name END rc=$rc status=${status:-none}"
done < "$BATCH"
log "BATCH DONE"
