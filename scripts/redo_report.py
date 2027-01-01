#!/usr/bin/env python3
"""Where her skip redos happen: rates by what she was doing, and the bursts, from the bench's session logs.

  python3 -I scripts/redo_report.py runs/box/live_logs/session_*.jsonl [--min-tries 3]

Each chunk line in a session log (scripts/live_af.py) has the director's entry (calm, a mannerism, a typed prompt or
a spoken line with its action text) and the redo record (tries, back-up, the skip score it was kept with). The report:

  1. per session: chunks, how many needed a redo, the extra tries, back-ups, chunks left with a skip;
  2. by what she was doing (her action while talking is named from inputs/live_chat.json, older wordings included):
     the same counts, so an action that sets off redos (the laugh, 2026-12-30) stands out;
  3. the bursts: chunks in a row that needed a redo, with the time, tries and what she was doing; a burst at the
     same chunk number in another session is marked, since a session with the same seed makes the same noise up to
     its first redo (so some bursts come from the seed, not the prompt).

Standard library only; reads the logs, writes nothing. David asked (2027-01-01) to keep an eye on when the redos
happen, to diagnose them.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def action_names() -> dict[str, str]:
    """Action text -> a short name: her chat/show actions (inputs/live_chat.json, older wordings included), then the
    idle mannerisms (inputs/s8_prompts.json; since 2027-01-01 a line can start during one and finish it talking)."""
    names = {}
    for rel, prefix in (("inputs/s8_prompts.json", "mannerism:"), ("inputs/live_chat.json", "")):
        try:
            acts = json.loads((ROOT / rel).read_text())["actions"]
        except (OSError, ValueError, KeyError):
            continue
        for k, v in acts.items():
            for field, val in (v.items() if isinstance(v, dict) else []):
                if field.startswith("text") and isinstance(val, str):
                    # her calm looks (since 2027-01-01) are not mannerisms
                    names[val] = ("calm look:" if prefix and k.startswith("calm") else prefix) + k
    return names


def doing(entry: dict, names: dict[str, str]) -> str:
    kind = entry.get("kind") or "?"
    if kind == "say":
        act = entry.get("action") or ""
        name = names.get(act)
        if name is None:     # talking through the end of a mannerism (since 2027-01-01), or an unknown wording
            name = "other:" + act[:24]
        return f"line/{name}"
    if kind == "mannerism":
        return f"idle/{entry.get('key')}"
    if kind == "user":
        return "prompt"
    return kind


def load(path: Path) -> list[dict]:
    rows = []
    for raw in path.read_text().splitlines():
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        if r.get("t") == "chunk":
            rows.append(r)
    return rows


def tries(r: dict) -> int:
    return int((r.get("redo") or {}).get("tries") or 1)


def needed(r: dict) -> bool:
    return tries(r) > 1 or bool((r.get("redo") or {}).get("backed_up"))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("logs", nargs="+", type=Path)
    p.add_argument("--min-tries", type=int, default=3, help="a single chunk with this many tries counts as a burst too")
    a = p.parse_args()
    names = action_names()
    sessions = {f.name.removeprefix("session_").removesuffix(".jsonl"): load(f) for f in a.logs}
    sessions = {k: v for k, v in sessions.items() if v}
    if not sessions:
        print("no chunk lines in those logs", file=sys.stderr)
        return 1

    print("1. sessions")
    print(f"  {'session':<20} {'chunks':>6} {'redone':>7} {'extra':>6} {'backups':>7} {'left':>5}")
    for name, rows in sessions.items():
        red = sum(needed(r) for r in rows)
        extra = sum(tries(r) - 1 for r in rows)
        backs = sum(bool((r.get("redo") or {}).get("backed_up")) for r in rows)
        left = sum(((r.get("redo") or {}).get("kept_score") or 0) > 0 for r in rows)
        print(f"  {name:<20} {len(rows):>6} {red / len(rows):>6.1%} {extra:>6} {backs:>7} {left:>5}")

    print("\n2. by what she was doing (all sessions)")
    by = collections.defaultdict(lambda: [0, 0, 0])
    for rows in sessions.values():
        for r in rows:
            d = doing(r.get("entry") or {}, names)
            by[d][0] += 1
            by[d][1] += needed(r)
            by[d][2] += tries(r) - 1
    print(f"  {'doing':<28} {'chunks':>6} {'redone':>7} {'extra tries':>11}")
    for d, (n, red, extra) in sorted(by.items(), key=lambda kv: -kv[1][1] / max(1, kv[1][0])):
        print(f"  {d:<28} {n:>6} {red / n:>6.1%} {extra:>11}")

    print("\n3. bursts (chunks in a row that needed a redo, or one with --min-tries or more)")
    bursts = {}
    for name, rows in sessions.items():
        out, cur = [], []
        for r in rows + [None]:
            if r is not None and needed(r):
                cur.append(r)
                continue
            if len(cur) >= 2 or (cur and tries(cur[0]) >= a.min_tries):
                out.append(cur)
            cur = []
        bursts[name] = out
    starts = collections.Counter(b[0]["chunk"] for out in bursts.values() for b in out)
    for name, out in bursts.items():
        if not out:
            continue
        print(f"  {name}")
        for b in out:
            t = (b[0].get("entry") or {}).get("start_s")
            what = sorted({doing(r.get("entry") or {}, names) for r in b})
            total = sum(tries(r) - 1 for r in b)
            backed = any((r.get("redo") or {}).get("backed_up") for r in b)
            again = " (same chunk in another session: the seed?)" if starts[b[0]["chunk"]] > 1 else ""
            print(f"    chunks {b[0]['chunk']}-{b[-1]['chunk']} at {t} s: {total} extra tries"
                  f"{', a back-up' if backed else ''}; {', '.join(what)}{again}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
