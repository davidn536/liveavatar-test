#!/usr/bin/env python3
"""The bot's watchdog during a show (in the Beelink box, as user mindcraft; show start runs it as unit bot-watch).

On 2027-01-01 the bot stopped thinking 40 s after it joined (its log ended after one crafting step) and stood still
for 4 minutes, so she had nothing new to react to and said the same line four times. A goal got it going again. This
reads the show's game events (the commentator's runs/minecraft_dryrun_*/events.jsonl) and, when the bot has neither
moved more than MOVE blocks nor said or done anything for --still-s seconds, gives it its goal again (the one in
/run/show-goal, which show start and show goal write), at most once every --cooldown-s seconds.

It only reads the events and talks to the bot the way `sudo show goal` does (tests/talk.js through MindServer); it
never changes the world.
"""
import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

RUNS = Path("/srv/show/app/runs")
GOAL_FILE = Path("/run/show-goal")
MC = Path("/srv/mindcraft/mindcraft")
DEFAULT_GOAL = "build a small wooden house near here, then keep improving it"
ACTIVE = {"bot_says", "bot_action", "bot_result", "bot_result_start"}
MOVE = 1.5


def newest_events(runs: Path) -> Path | None:
    files = sorted(runs.glob("minecraft_dryrun_*/events.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def clean_goal(text: str) -> str:
    # it goes inside !goal("...") for the bot: no quotes, backslashes or newlines
    return " ".join(text.replace('"', "").replace("\\", "").replace("`", "").replace("$", "").split())[:200]


def current_goal(goal_file: Path = GOAL_FILE) -> str:
    try:
        g = clean_goal(goal_file.read_text())
    except OSError:
        g = ""
    return g or DEFAULT_GOAL


def give_goal(goal: str, mc: Path = MC) -> bool:
    cmd = ["timeout", "20", "node", "tests/talk.js", "--timeout", "3", "--quiet", "2", "Nova", f'!goal("{goal}")']
    try:
        return subprocess.run(cmd, cwd=mc, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


class Watch:
    """Keeps track of when the bot last moved or acted, from the event rows in order."""

    def __init__(self, still_s: float, cooldown_s: float, now: float):
        self.still_s, self.cooldown_s = still_s, cooldown_s
        self.last_active = now       # the bot joins and gets its goal at the start: give it time
        self.last_goal = float("-inf")   # show start gave the goal; the still time alone decides the first one
        self.anchor = None           # where it was when it last moved

    def row(self, d: dict) -> None:
        t = float(d.get("got") or d.get("t") or 0)
        kind = d.get("kind")
        if kind in ACTIVE or kind == "presence":
            self.last_active = max(self.last_active, t)
        pos = d.get("pos")
        if kind == "status" and isinstance(pos, list) and len(pos) == 3:
            if self.anchor is None or math.dist(pos, self.anchor) > MOVE:
                if self.anchor is not None:
                    self.last_active = max(self.last_active, t)
                self.anchor = pos

    def due(self, now: float) -> bool:
        return now - self.last_active >= self.still_s and now - self.last_goal >= self.cooldown_s

    def gave(self, now: float) -> None:
        self.last_goal = now


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--still-s", type=float, default=75.0)
    ap.add_argument("--cooldown-s", type=float, default=120.0)
    ap.add_argument("--every", type=float, default=5.0)
    ap.add_argument("--runs", type=Path, default=RUNS)
    ap.add_argument("--goal-file", type=Path, default=GOAL_FILE)
    ap.add_argument("--mc", type=Path, default=MC)
    ap.add_argument("--once", action="store_true", help="test only: read what is there, act once, exit")
    a = ap.parse_args(argv)
    watch = Watch(a.still_s, a.cooldown_s, time.time())
    path, pos = None, 0
    while True:
        p = newest_events(a.runs)
        if p is not None and p != path:
            path, pos = p, 0
            print(f"watching {p}", flush=True)
        if path is not None:
            try:
                with path.open() as f:
                    f.seek(pos)
                    for line in f:
                        if not line.endswith("\n"):
                            break
                        pos += len(line.encode())
                        try:
                            watch.row(json.loads(line))
                        except (ValueError, TypeError):
                            pass
            except OSError:
                pass
        now = time.time()
        if watch.due(now):
            goal = current_goal(a.goal_file)
            ok = give_goal(goal, a.mc)
            watch.gave(now)
            print(f"the bot was still for {now - watch.last_active:.0f} s: "
                  f"{'gave it its goal again' if ok else 'could not reach it'} ({goal})", flush=True)
        if a.once:
            return 0
        time.sleep(a.every)


if __name__ == "__main__":
    sys.exit(main())
