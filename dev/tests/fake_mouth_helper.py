"""A stand-in for scripts/mouth_check.py serve in dev/tests/test_redo_skips.py: same protocol, scripted answers.
usage: fake_mouth_helper.py MODE [--audio A --fps F --audio-start S (ignored)]
  miss2once    chunk 2 (output frames 57-88) has a missed word (frames 60-69) on its first check only
  miss2always  chunk 2 has it on every check
  quiet        needs no frames for any chunk (one-line answers)
  crash        says ready, then exits on the first request
  noready      exits at once"""
import json
import sys

mode = sys.argv[1]
if mode == "noready":
    sys.exit(2)
out, inp = sys.stdout, sys.stdin.buffer
out.write(json.dumps({"ready": True, "frames": 225, "fps": 25.0, "rule": {"fake": mode}}) + "\n")
out.flush()
seen = {}
while True:
    line = inp.readline()
    if not line:
        sys.exit(0)
    if mode == "crash":
        sys.exit(1)
    req = json.loads(line)
    lo, hi = req["lo"], req["hi"]
    if mode == "quiet":
        out.write(json.dumps({"need": [], "missed": [], "measured": 0, "seconds": 0.0}) + "\n")
        out.flush()
        continue
    need = [lo, lo + 1]                         # ask for two frames, to exercise the frame path
    out.write(json.dumps({"need": need}) + "\n")
    out.flush()
    size = req["h"] * req["w"] * 3
    for _ in need:
        if len(inp.read(size)) != size:
            sys.exit(3)
    seen[lo] = seen.get(lo, 0) + 1
    missed = [[60, 69, 10]] if lo == 57 and (mode == "miss2always" or seen[lo] == 1) else []
    out.write(json.dumps({"missed": missed, "measured": len(need), "seconds": 0.0}) + "\n")
    out.flush()
