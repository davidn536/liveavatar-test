#!/usr/bin/env python3
"""Move every "reading" prompt in a schedule N chunks earlier (default 1), so the prompt changes before her voice
starts instead of in the same chunk. An entry already at the new time (an idle "calm") is replaced; the rest of
the schedule is unchanged. Session 9 (2026-12-23) test: do skips at speech onset come from the prompt switch?

  python3 -I scripts/shift_reads.py IN.json OUT.json [--chunks 1]
"""
import argparse, json
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("inp"); ap.add_argument("out"); ap.add_argument("--chunks", type=int, default=1)
a = ap.parse_args()
s = json.loads(Path(a.inp).read_text())
fps = 25
starts = [0.0] + [round((25 + 32 * (k - 1)) / fps, 2) for k in range(1, 5000)]
out, moved = [], 0
for i, e in enumerate(s):
    if e["label"].startswith("READING"):
        k = starts.index(round(e["t"], 2))
        nt = starts[max(1, k - a.chunks)]
        assert not out or out[-1]["t"] < nt or not out[-1]["label"].startswith(("READING", "ANSWER")), (e, out[-1])
        while out and out[-1]["t"] >= nt:
            assert "(silent)" in out[-1]["label"] or out[-1]["label"].startswith("calm"), out[-1]
            out.pop()
        out.append(dict(e, t=nt))
        moved += 1
    else:
        out.append(e)
Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
print(f"moved {moved} reading prompts {a.chunks} chunk(s) earlier; {len(s)} -> {len(out)} entries")
