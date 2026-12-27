#!/usr/bin/env bash
# The mouth-check helper on the pod, as one path for --redo-mouth-cmd (batch lines split extra args on spaces).
# The pipeline adds --audio, --fps and --audio-start; see scripts/mouth_check.py serve.
W=${WORKSPACE:-/workspace}
exec "$W/mouthvenv/bin/python" -I -W ignore "$W/scripts/mouth_check.py" serve "$@"
