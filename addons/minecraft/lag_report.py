#!/usr/bin/env python3
"""Her lag, line by line: from the game moment to her first word on screen, split into its parts.

  python3 -I addons/minecraft/lag_report.py RECORDING GAME_RUN

RECORDING is her face's recording (runs/live_*/, its settings.json lists the lines she spoke); GAME_RUN is the
commentator's run folder (runs/minecraft_dryrun_*/, its lines.jsonl). For each line:

  event      how old the game moment was when the commentator picked it (it waits for her last line to end)
  brain      picked -> her line written and voiced (OpenRouter + Fish)
  hand       voiced -> handed to her face (the relay reads the mp3 and sends it to the pod)
  ack        handed -> the pod's answer reached the relay (for the record; game lines don't wait for it)
  to air     handed -> her first word on screen (the director's wait, the GPU making it, the video in hand)
  total      game moment -> her first word

Recordings made before 2027-01-01 have no "aired" time: the report says so and gives what it can. Standard library
only; reads the two folders, writes nothing.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path


def load(rec_dir: Path, game_dir: Path) -> list[dict]:
    settings = json.loads((rec_dir / "settings.json").read_text())
    spoken = [ln for ln in settings.get("lines_spoken", []) if ln.get("game")]
    by_say: dict[str, list[dict]] = {}
    for ln in spoken:
        by_say.setdefault(ln["game"].get("say", ""), []).append(ln)
    rows = []
    for raw in (game_dir / "lines.jsonl").read_text().splitlines():
        if not raw.strip():
            continue
        g = json.loads(raw)
        face = g.get("face") or {}
        if not face.get("ok"):
            continue
        r = {"t": g.get("t"), "say": g.get("say", ""), "action": g.get("action"), "event": g.get("event_age_s"),
             "brain": g.get("ready_after_s")}
        if face.get("sent_t") is not None and g.get("t") is not None and r["brain"] is not None:
            r["hand"] = round(face["sent_t"] - g["t"] - r["brain"], 1)
        match = by_say.get(r["say"]) or []
        m = match.pop(0) if match else None
        if m is not None:
            if m.get("ack_after_s") is not None:
                r["ack"] = m["ack_after_s"]
            if m.get("aired_wall") is not None and m.get("sent_wall") is not None:
                r["to_air"] = round(m["aired_wall"] - m["sent_wall"], 1)
                if g.get("wall") is not None:
                    moment = g["wall"] - (r["event"] or 0.0)
                    r["total"] = round(m["aired_wall"] - moment, 1)
        rows.append(r)
    return rows


COLS = ("event", "brain", "hand", "ack", "to_air", "total")


def report(rows: list[dict]) -> str:
    out = [f"{'t':>7} " + " ".join(f"{c:>7}" for c in COLS) + "  action   line"]
    for r in rows:
        cells = " ".join(f"{r[c]:>7}" if r.get(c) is not None else f"{'-':>7}" for c in COLS)
        out.append(f"{r['t']:>7} {cells}  {str(r.get('action') or '')[:8]:<8} {r['say'][:60]}")
    med = []
    for c in COLS:
        vals = [r[c] for r in rows if r.get(c) is not None]
        med.append(f"{statistics.median(vals):>7.1f}" if vals else f"{'-':>7}")
    out.append(f"{'median':>7} " + " ".join(med))
    if not any(r.get("to_air") is not None for r in rows):
        out.append("(this recording has no 'aired' times: made before 2027-01-01, so only the commentator's part)")
    return "\n".join(out)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("recording", type=Path)
    p.add_argument("game_run", type=Path)
    p.add_argument("--json", action="store_true", help="print the rows as JSON")
    p.add_argument("--median-total", action="store_true",
                   help="print only the median total in seconds (show finish sets the game panel's delay from it); "
                        "exit 1 when the recording has no aired times")
    a = p.parse_args()
    rows = load(a.recording, a.game_run)
    if not rows:
        print("no lines her face said in that game run", file=sys.stderr)
        return 1
    if a.median_total:
        vals = [r["total"] for r in rows if r.get("total") is not None]
        if not vals:
            return 1
        print(f"{statistics.median(vals):.1f}")
        return 0
    print(json.dumps(rows, indent=1) if a.json else report(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
