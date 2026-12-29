"""Checks for addons/minecraft/commentator.py's director: which game events she reacts to and which moment she
picks. No paid calls, no SSH. Run: python3 -I -W ignore dev/tests/test_commentator.py"""
import importlib.util
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("commentator", ROOT / "addons" / "minecraft" / "commentator.py")
cm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cm)

fails = 0


def check(name, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + name)
    fails += 0 if ok else 1


def kind(e):
    d = cm.classify(e)
    return d and d["kind"]


# classify
check("a failed action is bot_fail", kind({"kind": "bot_result", "text": "Could not find any oak_log in 64 blocks"}) == "bot_fail")
check("a finished action is bot_done", kind({"kind": "bot_result", "text": "Collected 5 oak_log."}) == "bot_done")
check("an empty action result is dropped", cm.classify({"kind": "bot_result", "text": "Action output:"}) is None)
check("a small hit is ignored", cm.classify({"kind": "hurt", "text": "health 20 -> 18 of 20"}) is None)
check("a big hit is kept", kind({"kind": "hurt", "text": "health 20 -> 12 of 20"}) == "hurt")
check("the bot's own server chat is ignored", cm.classify({"kind": "ingame_chat", "who": "Nova", "text": "hi"}) is None)
check("command code alone is dropped", cm.classify({"kind": "bot_says", "text": "```command"}) is None)
check("a JSON command alone is dropped", cm.classify({"kind": "bot_says", "text": '{"name": "stay", "params": {}}'}) is None)
d = cm.classify({"kind": "bot_says", "text": 'Let me find trees. *describeBlocks type="oak_log" num=5*'})
check("command args are cut from the bot's chat", d and d["text"] == "Let me find trees.")
d = cm.classify({"kind": "bot_says", "text": 'Heading out! !goTo("1, 2, 3", 1)'})
check("!commands are cut from the bot's chat", d and d["text"] == "Heading out!")
check("unknown kinds are dropped", cm.classify({"kind": "weather", "text": "rain"}) is None)
check("every priority kind has a moment text",
      all(cm.moment_text({"kind": k, "text": "x"}) for k in cm.PRIORITY))


# pick
def show(now, pending, last_line_ago=0.0, status=None, last_action=""):
    s = object.__new__(cm.Show)
    s.lock = threading.Lock()
    s.pending = [{**e, "got": now - e.pop("ago", 0)} for e in pending]
    s.last_line_t = now - last_line_ago
    s.status = status or {}
    s.last_action = last_action
    return s


now = 1000.0
s = show(now, [{"kind": "bot_says", "text": "hello there"}, {"kind": "death", "text": "Nova fell"}])
got = s.pick(now)
check("a death beats chatter", got and got[1][0]["kind"] == "death" and "died" in got[0])
check("chatter rides along as 'also'", got and "Also just now" in got[0] and len(got[1]) == 2)
check("pending is cleared after a pick", s.pending == [])

s = show(now, [{"kind": "death", "text": "old", "ago": 30}])
check("events older than 25 s are dropped", s.pick(now) is None and s.pending == [])

s = show(now, [{"kind": "bot_action", "text": "collecting"}], last_line_ago=5)
check("small events wait while she spoke recently", s.pick(now) is None and len(s.pending) == 1)
s = show(now, [{"kind": "bot_action", "text": "collecting"}], last_line_ago=20)
check("small events are used after 18 s of quiet", (s.pick(now) or ("", []))[1][0]["kind"] == "bot_action")

s = show(now, [{"kind": "night", "text": ""}, {"kind": "bot_action", "text": "a"}, {"kind": "bot_action", "text": "b"}])
got = s.pick(now)
check("low-priority extras don't ride along", got and len(got[1]) == 1)

s = show(now, [], last_line_ago=50, status={"health": 7.0, "food": 15}, last_action="mining stone")
got = s.pick(now)
check("45 s of quiet makes a filler moment", got and got[1] == [] and "health 7 of 20" in got[0] and "mining" in got[0])
s = show(now, [], last_line_ago=30)
check("no filler before 45 s", s.pick(now) is None)

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
