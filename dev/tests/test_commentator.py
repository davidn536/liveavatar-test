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
    s.last_plan = ""
    return s


import json  # noqa: E402
import re  # noqa: E402
import tempfile  # noqa: E402
TMP = Path(tempfile.mkdtemp(prefix="test_commentator_"))
cm.GOAL_FILE = TMP / "no-goal"      # no goal file unless a check writes one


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

# she IS the player (David, 2027-01-02: "She IS the bot")
BOTWORD = re.compile(r"\\bbots?\\b|\\byour hands\\b", re.I)
check("bot moments reach her in the first person, with no 'bot'",
      all(cm.moment_text({"kind": k, "text": "Collected 5 oak_log."}).startswith(("You", "This just"))
          and not BOTWORD.search(cm.moment_text({"kind": k, "text": "Collected 5 oak_log."}))
          for k in ("bot_done", "bot_fail", "bot_says", "bot_action")))
check("a command becomes words", cm.plain_action("!collectBlocks { type: 'birch_log', num: 10 }")
      == "collect blocks: birch log, 10" and cm.plain_action('!goTo("1, 2, 3", 1)') == "go to: 1, 2, 3"
      and cm.plain_action("!stay") == "stay" and cm.plain_action("mining stone") == "mining stone")

cm.GOAL_FILE = TMP / "goal"
cm.GOAL_FILE.write_text("Build a small wooden house near here\n")
s = show(now, [{"kind": "night", "text": ""}])
s.last_plan = "I only have 4 planks left, I need more wood."
got = s.pick(now)
check("every moment carries her goal and her latest decision",
      got and "your goal is to build a small wooden house near here" in got[0] and "4 planks left" in got[0])
s = show(now, [{"kind": "bot_says", "text": "Let me get wood."}], last_line_ago=20)
s.last_plan = "Let me get wood."
got = s.pick(now)
check("a decision moment doesn't repeat the decision", got and got[0].count("Let me get wood.") == 1
      and "your goal is" in got[0])
s = show(now, [], last_line_ago=50, last_action="!collectBlocks { type: 'oak_log', num: 3 }")
got = s.pick(now)
check("the quiet filler says what she's doing, in words", got and "collect blocks: oak log, 3" in got[0]
      and "your bot" not in got[0] and "your goal is" in got[0])
cm.GOAL_FILE = TMP / "no-goal"
s = show(now, [{"kind": "night", "text": ""}])
check("no goal and no decision: nothing added", (s.pick(now) or ("",))[0].endswith("monsters will come out."))

cfg = cm.C.load_config()
pats = cfg["safety"]["reply_checks"]["game_line_checks"]["not_the_player_patterns"]
bad = ["The bot's hitting the same tree again.", "Come on, bot, use your legs!", "My bot has no idea where it is.",
       "Bots gonna bot.", "The AI just walked into lava."]
good = ["I'm hitting the same tree again.", "Both of my doors are upside down.", "That robot mob is scary.",
        "I'm an AI and even I can't explain that.", "Okay, I need more wood."]
check("the rules file's check catches talk of a bot", all(cm.not_the_player(b, pats) for b in bad))
check("...and lets first-person lines through", not any(cm.not_the_player(g, pats) for g in good))
per = json.loads((ROOT / "inputs" / "live_chat.json").read_text())["persona"]
words = per["facts"] + [e[k] for e in per["examples"] for k in ("text", "say")]
check("her persona's facts and examples never mention a bot", not any(re.search(r"\\bbots?\\b", w, re.I) for w in words))
rule = [r for r in cfg["rules"] if r.startswith("Some messages are moments from your Minecraft game")]
check("the game rule says she is the player", len(rule) == 1 and "You are the one playing" in rule[0])


class FakeBrain:
    def __init__(self, says):
        self.says, self.asked = list(says), []

    def reply(self, name, text, history):
        self.asked.append(text)
        return {"say": self.says.pop(0), "action": "calm", "text": text, "usd": 0.001, "seconds": 0.1, "flags": []}


class A:
    no_frames, face, gap = True, False, 8.0


def speaker(says):
    s = object.__new__(cm.Show)
    s.a, s.brain, s.voice = A(), FakeBrain(says), None
    s.lines, s.history, s.t0, s.usd = [], [], time.time(), 0.0
    s.out = TMP / f"run{len(says)}{time.time_ns()}"
    s.out.mkdir()
    s.not_me, s.not_me_reminder = pats, "Say it again as yourself."
    return s


import time  # noqa: E402
sp = speaker(["The bot is lost again.", "I'm lost again."])
sp.speak("Night falls.", [])
check("a line about 'the bot' is written again once, as the player",
      len(sp.brain.asked) == 2 and sp.brain.asked[1].endswith("Say it again as yourself.")
      and sp.history[-1]["say"] == "I'm lost again." and any("rewritten" in f for f in sp.lines[-1]["flags"]))
sp = speaker(["The bot is lost again.", "My bot is still lost."])
sp.speak("Night falls.", [])
check("twice about a bot: she skips the moment", sp.history == [] and sp.lines[-1].get("skipped")
      and "say" not in sp.lines[-1] and abs(sp.usd - 0.002) < 1e-9)
sp = speaker(["I'm lost again."])
sp.speak("Night falls.", [])
check("a first-person line goes straight through", len(sp.brain.asked) == 1 and sp.history[-1]["say"] == "I'm lost again.")

# game results as plain sentences; lean mode for game lines (step 1, 2027-01-02)
cases = {"Placed oak_planks at (-154, 96, -228).": "You placed oak planks.",
         "Don't have any oak_planks to place.": "You ran out of oak planks to place.",
         "Successfully crafted oak_planks, you now have 12 oak_planks.": "You crafted oak planks (you have 12 now).",
         "Collected 3 oak_log. Gained 3 oak_log, 1 oak_sapling.": "You collected 3 oak logs.",
         "Could not get 24 away from the zombie in 15 seconds.": "You couldn't get away from the zombie.",
         "Successfully killed salmon.": "You killed a salmon."}
check("common results become plain sentences", all(cm.plain_result(k) == v for k, v in cases.items()))
check("a known result is her moment as it is", cm.moment_text({"kind": "bot_done", "text": "Placed oak_door at (1, 2, 3)."})
      == "You placed oak door.")
odd = cm.moment_text({"kind": "bot_done", "text": "Action output: Something odd at (1, -2, 3.5) with iron_ore"})
check("an unknown result loses its log prefix, coordinates and underscores",
      odd == "You just did this: Something odd with iron ore" or print("   got:", odd))
gcfg = cm.C.load_config()
bud = cm.C.Budget(cap_usd=5.0)
mode, gb = cm.game_brain(gcfg, bud, None)
check("her game lines use lean mode with the trial's temperature (live_chat.json brain.game_lines)",
      mode == "lean" and gb.lean and gb.params.get("temperature") == 0.85)
mode, gb = cm.game_brain(gcfg, bud, None, full_prompt=True)
check("--full-prompt goes back to the 21 instructions and JSON", mode == "full" and not gb.lean and not gb.plain)
lean_sys = cm.game_brain(gcfg, bud, None)[1].system_prompt()
check("the lean prompt is the persona plus the rules file's lean instructions, with the player line",
      all(ln in lean_sys for ln in gcfg["safety"]["lean_instructions"]) and "never as a bot" in lean_sys
      and "medical, legal or money advice" not in lean_sys)

s = show(now, [{"kind": "night", "text": ""}, {"kind": "bot_done", "text": "Placed oak_planks at (1, 2, 3)."},
               {"kind": "bot_done", "text": "Placed oak_planks at (1, 2, 4)."},
               {"kind": "bot_done", "text": "Collected 2 oak_log."}])
got = s.pick(now)
check("the extras each say something new", got and got[0].count("You placed oak planks.") == 1
      and "You collected 2 oak logs." in got[0] and len(got[1]) == 3)

class Proc:
    def __init__(self, lines):
        self.stdout = iter(json.dumps(x) + "\n" for x in lines)


s = show(now, [])
s.out = TMP / f"events{time.time_ns()}"
s.out.mkdir()
s.events = []
s.read_events(Proc([{"kind": "bot_says", "text": "Floor's down. Now the walls."},
                    {"kind": "bot_result", "text": "Placed oak_planks at (1, 2, 3)."}]))
check("her decisions are background only: kept as her latest plan, never a moment of their own",
      s.last_plan == "Floor's down. Now the walls." and [e["kind"] for e in s.pending] == ["bot_done"]
      and [e["kind"] for e in s.events] == ["bot_says", "bot_done"])

check("collected nothing is a failure, said plainly",
      kind({"kind": "bot_result", "text": "Collected 0 oak_log."}) == "bot_fail"
      and cm.moment_text({"kind": "bot_fail", "text": "Collected 0 oak_log."}) == "You couldn't find any oak logs.")
check("the bot's tool notes are not moments",
      cm.classify({"kind": "bot_result", "text": "No map, the region is too large. Scan a smaller box for one."}) is None)
check("'moved without me telling it to' is caught as not the player",
      cm.not_the_player("Oh, that was weird. Moved without me telling it to.", cm.C.load_config()["safety"]
                        ["reply_checks"]["game_line_checks"]["not_the_player_patterns"]))

# step 2 (2027-01-02): two brains, the pod's line airs, the OpenRouter line is kept; the pod gets only its token
class ClockBrain:
    def __init__(self, model, out):
        self.model, self.out, self.last_used, self.seen_clock = model, list(out), {}, []

    def reply(self, name, text, history):
        self.seen_clock.append(dict(self.last_used))
        o = self.out.pop(0)
        if isinstance(o, Exception):
            raise o
        if o == "laugh":
            self.last_used["laugh"] = 100.0
        return {"say": f"{self.model} says {o}", "action": o, "text": text, "usd": 0.001, "seconds": 0.2,
                "flags": [], "model": self.model}


pb, ob = ClockBrain("pod", ["laugh", cm.C.ChatError("timed out"), "calm"]), ClockBrain("or", ["calm", "smile", "calm"])
d = cm.DualBrain(pb, ob)
r1 = d.reply(cm.F.GAME, "You fall in a hole.", [])
check("both answer: the pod's line airs, the OpenRouter line is kept, both costs counted",
      r1["source"] == "pod" and r1["say"] == "pod says laugh" and r1["alt"]["say"] == "or says calm"
      and r1["alt"]["source"] == "openrouter" and abs(r1["usd"] - 0.002) < 1e-9)
r2 = d.reply(cm.F.GAME, "You die.", [])
check("the pod fails: the OpenRouter line airs, flagged, with the pod's error kept",
      r2["source"] == "openrouter" and r2["say"] == "or says smile" and "error" in r2["alt"]
      and any("pod brain failed" in f for f in r2["flags"]))
check("the laugh clock follows what aired: both brains start from the pod's laugh",
      pb.seen_clock[1] == {"laugh": 100.0} and ob.seen_clock[1] == {"laugh": 100.0})
d2 = cm.DualBrain(ClockBrain("pod", [cm.C.ChatError("x")]), ClockBrain("or", [cm.C.ChatError("y")]))
try:
    d2.reply(cm.F.GAME, "x", [])
    check("both fail: an error, like one brain failing", False)
except cm.C.ChatError:
    check("both fail: an error, like one brain failing", True)

import http.server  # noqa: E402
import json as _json  # noqa: E402
got = {}


class PodH(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        got["auth"] = self.headers.get("Authorization")
        got["body"] = _json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        data = _json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": "[laughing] Dirt again?"}}],
                            "usage": {"cost": 0.0, "prompt_tokens": 10, "completion_tokens": 4}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        ok = self.headers.get("Authorization") == "Bearer " + "t" * 40
        data = _json.dumps({"status": "ok"} if ok else {"error": "unauthorized"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), PodH)
threading.Thread(target=srv.serve_forever, daemon=True).start()
tokf = TMP / f"tok{time.time_ns()}"
tokf.write_text("t" * 40 + "\n")
pcfg = cm.C.load_config()
pod = pcfg["brain"]["game_lines"]["pod"]
pod.update(url=f"http://127.0.0.1:{srv.server_address[1]}/v1/chat/completions", token_file=str(tokf),
           health_url=f"http://127.0.0.1:{srv.server_address[1]}/health")
bud = cm.C.Budget(ledger=TMP / f"ledger{time.time_ns()}.jsonl", cap_usd=5.0)
pbrain = cm.pod_brain(pcfg, bud)
rp = pbrain.reply(cm.C.GAME, "You place dirt.", [])
sysmsg = got["body"]["messages"][0]["content"]
check("the pod brain sends only the session token, as round 5's H (its persona, lean, its sampling)",
      got["auth"] == "Bearer " + "t" * 40 and got["body"]["model"] == "pod/nemo-dpo-v2"
      and got["body"]["temperature"] == 0.85 and got["body"]["top_p"] == 0.95 and got["body"]["min_p"] == 0.05
      and got["body"]["max_tokens"] == 120 and "response_format" not in got["body"]
      and pod["facts"][0] in sysmsg and all(x in sysmsg for x in pcfg["safety"]["lean_instructions"])
      and got["body"]["messages"][-1]["content"].startswith("[GAME]") and rp["action"] == "laugh")
check("the pod's health check uses the token", cm.pod_health(pcfg))
for bad_tok, bad_url, why in ((str(cm.C.OPENROUTER_KEY), pod["url"], "the OpenRouter key"),
                              (str(tokf), "http://10.0.0.9:8095/v1/chat/completions", "a URL off this machine")):
    c2 = cm.C.load_config()
    c2["brain"]["game_lines"]["pod"].update(token_file=bad_tok, url=bad_url)
    try:
        cm.pod_brain(c2, bud)
        check(f"the pod brain refuses {why}", False)
    except cm.C.ChatError:
        check(f"the pod brain refuses {why}", True)
srv.shutdown()
tokf.unlink()
pcfg["brain"]["game_lines"]["pod"]["token_file"] = str(TMP / "missing_token")
check("no token file: the health check says no, without an error", not cm.pod_health(pcfg))

sp = speaker(["x"])
sp.brain = cm.DualBrain(ClockBrain("pod", ["calm"]), ClockBrain("or", ["calm"]))
sp.brain.fallback.reply = lambda name, text, history: {"say": "The bot did it, not me.", "action": "calm", "text": text,
                                                      "usd": 0.001, "seconds": 0.3, "flags": [], "model": "or"}
sp.speak("You place a door.", [])
rec = _json.loads((sp.out / "lines.jsonl").read_text().splitlines()[-1])
check("a show line records which brain aired and the other's line, marked if it isn't as the player",
      rec["say"] == "pod says calm" and rec["source"] == "pod" and rec["alt"]["say"] == "The bot did it, not me."
      and rec["alt"].get("not_the_player") is True)

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
