"""Tests for addons/minecraft/box/bot_watch.py (the bot's watchdog). No Minecraft, no bot: a fake talk.js records
what it was asked. Run: python3 -I -W ignore dev/tests/test_bot_watch.py SCRATCH_DIR"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "addons" / "minecraft" / "box"))
import bot_watch as W  # noqa: E402

fails = []


def check(name, ok):
    print(f"{name}: {'PASS' if ok else 'FAIL'}")
    if not ok:
        fails.append(name)


def status(t, pos):
    return {"t": t, "got": t, "kind": "status", "pos": pos}


def main():
    scratch = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/bot_watch_test")
    scratch.mkdir(parents=True, exist_ok=True)

    # 1. the still rule
    w = W.Watch(still_s=75, cooldown_s=120, now=1000)
    w.row(status(1000, [0, 64, 0]))
    check("1a not due right after the start", not w.due(1050))
    for t in range(1005, 1100, 5):
        w.row(status(t, [0.3, 64, 0.2]))          # standing (small jitter)
    check("1b due after 75 s with no move and no action", w.due(1080))
    w2 = W.Watch(75, 120, 1000)
    for t in range(1000, 1100, 5):
        w2.row(status(t, [t - 1000, 64, 0]))      # walking
    check("1c not due while it walks", not w2.due(1100))
    w3 = W.Watch(75, 120, 1000)
    for t in range(1000, 1100, 5):
        w3.row(status(t, [0, 64, 0]))
    w3.row({"t": 1060, "got": 1060, "kind": "bot_result", "text": "Successfully crafted oak_planks"})
    check("1d not due within 75 s of an action in place", not w3.due(1100))
    check("1e due 75 s after that action", w3.due(1136))
    w.gave(1080)
    check("1f not again within the cooldown", not w.due(1150))
    check("1g again after the cooldown if still standing", w.due(1201))
    w4 = W.Watch(75, 120, 1000)
    w4.row({"t": 1000, "got": 1000, "kind": "ingame_chat", "who": "novalevels", "text": "hi"})
    check("1h someone else's chat doesn't count as the bot acting", w4.due(1080))

    # 2. the goal text
    gf = scratch / "goal"
    gf.write_text('build a "tower"; $(rm -rf /) `x`\\\n')
    g = W.current_goal(gf)
    check("2a quotes, $, backticks and backslashes are removed", all(c not in g for c in '"$`\\\n'))
    check("2b missing goal file: the default goal", W.current_goal(scratch / "none") == W.DEFAULT_GOAL)
    gf.write_text("   \n")
    check("2c empty goal file: the default goal", W.current_goal(gf) == W.DEFAULT_GOAL)

    # 3. end to end with a fake talk.js: a still bot gets its goal once
    mc = scratch / "mc"
    (mc / "tests").mkdir(parents=True, exist_ok=True)
    log = scratch / "talk.log"
    if log.exists():
        log.unlink()
    (mc / "tests" / "talk.js").write_text(
        f"const fs = require('fs'); fs.appendFileSync({json.dumps(str(log))}, JSON.stringify(process.argv.slice(2)) + '\\n');\n")
    runs = scratch / "runs"
    run = runs / "minecraft_dryrun_2027-01-01_0000"
    run.mkdir(parents=True, exist_ok=True)
    now = time.time()
    rows = [status(now - 200 + i * 5, [5, 64, 5]) for i in range(40)]
    (run / "events.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    gf.write_text("collect wood\n")
    # the watch's start time counts as activity: make the still period short for this test
    rc = W.main(["--once", "--still-s", "0", "--cooldown-s", "0", "--runs", str(runs), "--goal-file", str(gf),
                 "--mc", str(mc)])
    have_node = any((Path(d) / "node").exists() for d in os.environ.get("PATH", "").split(":"))
    if have_node:
        sent = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
        check("3a it asked the bot once, with its goal", rc == 0 and len(sent) == 1 and sent[0][-1] == '!goal("collect wood")'
              and sent[0][:5] == ["--timeout", "3", "--quiet", "2", "Nova"])
    else:
        print("3a skipped: no node here (the box has it)")
    print("ALL PASS" if not fails else f"FAILED: {fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
