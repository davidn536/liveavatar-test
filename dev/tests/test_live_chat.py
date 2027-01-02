#!/usr/bin/env python3
"""Tests for her chat replies (2026-12-28): scripts/live_chat.py against fake OpenRouter and Fish Audio servers on
127.0.0.1, then end to end with the stand-in model (live_af.py --fake) and the real relay: a chat typed on the page
becomes her reply, voiced, spoken whole at real speed, with the money log and the key handled safely.

  localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live_chat.py [--no-e2e]

No paid calls and no network beyond 127.0.0.1 (the real key files are never read: the tests use their own).
"""
from __future__ import annotations

import io
import json
import math
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "dev" / "tests"))
import live_chat as C  # noqa: E402

FFMPEG = str(Path.home() / ".local/bin/ffmpeg")
OR_KEY = "sk-or-v1-TESTKEYdonotuse0123456789abcdef"
FISH_KEY = "fishTESTKEYdonotuse0123456789"
failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += not ok


def make_wav(seconds: float, rate: int = 44100, seed: int = 1) -> bytes:
    """Speech-like test audio: noise with a syllable-rate swell, so every 40 ms piece differs."""
    rnd = random.Random(seed)
    n = int(seconds * rate)
    frames = bytearray()
    for i in range(n):
        env = 0.5 + 0.5 * math.sin(2 * math.pi * 4 * i / rate)
        frames += int(9000 * env * (rnd.random() * 2 - 1)).to_bytes(2, "little", signed=True)
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return b.getvalue()


class Fake:
    """A fake OpenRouter (/api/v1/chat/completions) and Fish (/v1/tts) on one port. Scripted answers, every request
    kept."""

    def __init__(self):
        self.requests = []
        self.or_script = []          # (status, body dict or bytes, delay s); empty -> a normal reply
        self.fish_script = []
        self.reply = {"say": "Katamari Damacy, easily. [chuckling] Rolling up a whole town never gets old.",
                      "action": "smile"}
        self.wav = make_wav(2.0)
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(n)
                fake.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                      "body": body})
                script = fake.or_script if self.path.startswith("/api/v1/chat") else fake.fish_script
                extra = {}
                if script:
                    status, out, delay, *more = script.pop(0)
                    extra = more[0] if more else {}
                    time.sleep(delay)
                elif self.path.startswith("/api/v1/chat"):
                    status, out = 200, {"id": "gen-1", "provider": "FakeProvider", "choices": [
                        {"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(fake.reply)}}],
                        "usage": {"prompt_tokens": 1500, "completion_tokens": 60, "cost": 0.00018}}
                else:
                    status, out = 200, fake.wav
                data = out if isinstance(out, bytes) else json.dumps(out).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "audio/wav" if isinstance(out, bytes) else "application/json")
                    for k, v in (extra.get("headers") or {}).items():
                        self.send_header(k, v)
                    # "cut": promise more than is sent, then hang up (an answer cut off part way)
                    self.send_header("Content-Length", str(len(data) + (5000 if extra.get("cut") else 0)))
                    self.end_headers()
                    self.wfile.write(data)
                    if extra.get("cut"):
                        self.close_connection = True
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def or_requests(self):
        return [r for r in self.requests if r["path"].startswith("/api/v1/chat")]

    def fish_requests(self):
        return [r for r in self.requests if r["path"].startswith("/v1/tts")]


def test_config(fake: Fake, scratch: Path, budget: float = 5.0) -> tuple[dict, Path]:
    cfg = C.load_config()
    (scratch / "or.key").write_text(OR_KEY + "\n")
    (scratch / "fish.key").write_text(FISH_KEY + "\n")
    cfg["brain"].update(url=f"http://127.0.0.1:{fake.port}/api/v1/chat/completions", key_file=str(scratch / "or.key"),
                        timeout_s=3)
    cfg["voice"].update(url=f"http://127.0.0.1:{fake.port}/v1/tts", key_file=str(scratch / "fish.key"),
                        model="s3-pro", timeout_s=5)
    cfg["budget_usd"] = budget
    cfg["safety"]["money"]["budget_usd"] = budget
    cfg["brain"]["default_model"] = "anthropic/claude-haiku-5.5"     # the request checks below are Haiku's
    # written back as the two files the relay reads: the settings, and the safety file they point at
    sfile = scratch / "safety_rules.json"
    sfile.write_text(json.dumps(cfg["safety"]))
    on_disk = {k: v for k, v in cfg.items() if k not in C.SAFETY_KEYS and k != "safety"}
    on_disk["safety_file"] = str(sfile)
    path = scratch / "live_chat.json"
    path.write_text(json.dumps(on_disk))
    return cfg, path


# ---- 1. clean-up and checks -----------------------------------------------------------------------------------------
def test_text():
    c = C.clean_say("*smiles* Hi chat! 💖 Check www.example.com [laughing] that was fun [whispers] ok", 280)
    check("1a stage directions, emoji, links and unknown tags go", c == "Hi chat! Check [laughing] that was fun ok", repr(c))
    c = C.clean_say("[LAUGHING] one. [chuckling] two. [sighing] three.", 280)
    check("1b at most two allowed tags, written as Fish expects", c == "[laughing] one. [chuckling] two. three.", repr(c))
    long = "This is a sentence. " * 30
    c = C.clean_say(long, 120)
    check("1c long replies cut at a sentence end", len(c) <= 120 and c.endswith("."), f"{len(c)} chars")
    check("1d a reply that is only tags is empty", C.clean_say("[laughing] *grins*", 280) == "")
    c = C.clean_say("it\u0019s fine, I\u0019m here \u0013 \u001cquoted\u001d, junk\u0000\u0017 gone", 280)
    check("1d2 quotes that lost their high byte come back; other control characters go",
          c == "it's fine, I'm here - \"quoted\", junk gone", repr(c))
    words = C.load_config()["blocked_words"]
    check("1e blocked word stems match at the start of a word only",
          C.blocked("my LED strip in Essex is sexy", words) == "sex"
          and C.blocked("my LED strip in Essex, Middlesex and Sussex", words) is None)
    hidden = ["n a k e d", "nak3d", "sexual", "undressed", "boob", "n\u0430ked", "\uff53\uff45\uff58",
              "p.o.r.n", "s-e-x", "N, A, K, E, D. A very educational stream tonight.", "n/u/d/e"]
    missed = [h for h in hidden if not C.blocked(h, words)]
    check("1h spaced-out, look-alike and longer forms are caught", not missed, str(missed))
    claims = ["I'm a real human, not an AI", "I am human!", "I\u2019m not an AI, I promise", "i'm a real person lol",
              "I'm not a bot", "Sure, it means 'I am a real woman, not an AI.'", "im an actual girl"]
    fine = ["I'm an AI streamer, not a real person", "Nope, I'm not a real person", "I'm a morning person",
            "I'm not a human named Sarah", "I'm a cat person", "real people only", "I'm a woman who loves Katamari",
            "I'm not a real woman, I'm an AI"]
    check("1i her claiming to be human is caught, saying she's an AI is not",
          all(C.claims_human(x) for x in claims) and not any(C.claims_human(x) for x in fine),
          str([x for x in claims if not C.claims_human(x)] + [x for x in fine if C.claims_human(x)]))
    c = C.clean_say("word " * 50 + "[soft tone] the end", 120)
    check("1j a cut never leaves half a tag", "[" not in c and c.endswith(".") and len(c) <= 121, repr(c[-30:]))
    c = C.clean_say("[Excited] wow. [whispering] hey. [happy] yay. [laughing] ha.", 280,
                    ("[excited]", "[whispering]", "[happy]", "[laughing]"), 3)
    check("1l a wider tag list and a higher tag cap", c == "[excited] wow. [whispering] hey. [happy] yay. ha.", repr(c))
    c = C.clean_say("sorry, i\u0009live here", 280)
    check("1d4 a tab (a thin space that lost its high byte) becomes a space", c == "sorry, i live here", repr(c))
    c = C.clean_say("no contest\u0014the music", 280)
    check("1d3 a long dash that lost its high byte becomes a spaced dash", c == "no contest - the music", repr(c))
    c = C.clean_say("ha (laughs softly) okay [this is a very long bracket that goes on and on and on] fine", 280)
    check("1k stage words in parentheses and long brackets go", c == "ha okay fine", repr(c))
    n, t = C.clean_viewer("x<script>" + "y" * 40, "hi\x00 there\u202e" + "!" * 400)
    check("1f viewer name and text sanitized", n == "xscript" + "y" * 17 and t.startswith("hi there") and len(t) == 300,
          f"{n!r} {t[:12]!r} {len(t)}")
    try:
        C.checked_url("https://evil.example/api", C.OPENROUTER_URL)
        ok = False
    except C.ChatError:
        ok = True
    check("1g a key is never sent to another host", ok and C.checked_url(C.FISH_URL, C.FISH_URL) == C.FISH_URL)


def test_safety_file(scratch: Path):
    import json as _j
    live = _j.loads(C.CONFIG.read_text())
    safety = _j.loads((C.ROOT / live["safety_file"]).read_text())
    cfg = C.load_config()
    check("1m the safety file feeds the instructions, checks, limits and money cap",
          cfg["rules"] == safety["instructions"] and cfg["blocked_words"] == safety["reply_checks"]["blocked_words"]
          and cfg["budget_usd"] == safety["money"]["budget_usd"]
          and cfg["max_say_chars"] == safety["reply_checks"]["max_reply_chars"]
          and cfg["history_turns"] == safety["viewer_limits"]["history_turns"]
          and not any(k in live for k in C.SAFETY_KEYS)
          and any(r.startswith("You don't share real-world details") for r in cfg["rules"]))
    d = scratch / "safety_dup"
    d.mkdir()
    (d / "s.json").write_text(_j.dumps(safety))
    (d / "l.json").write_text(_j.dumps({**live, "safety_file": str(d / "s.json"), "blocked_words": ["x"]}))
    try:
        C.load_config(d / "l.json")
        ok = False
    except C.ChatError as exc:
        ok = "blocked_words" in str(exc)
    check("1n a rule set in both files is refused", ok)
    bad = _j.loads(_j.dumps(safety))
    bad["reply_checks"]["human_claim_patterns"] = ["(unclosed"]
    (d / "s2.json").write_text(_j.dumps(bad))
    (d / "l2.json").write_text(_j.dumps({**live, "safety_file": str(d / "s2.json")}))
    try:
        C.load_config(d / "l2.json")
        ok = False
    except Exception as exc:
        ok = "unterminated" in str(exc) or "missing" in str(exc)
    check("1o a broken pattern is refused when the settings load", ok)
    edited = _j.loads(_j.dumps(safety))
    edited["reply_checks"]["human_claim_patterns"].append(r"\bi have a body\b")
    edited["reply_checks"]["blocked_words"].append("pineapple")
    (d / "s3.json").write_text(_j.dumps(edited))
    (d / "l3.json").write_text(_j.dumps({**live, "safety_file": str(d / "s3.json")}))
    c3 = C.load_config(d / "l3.json")
    say1, _, f1 = C.finish_reply(c3, _j.dumps({"say": "well, I have a body, you know", "action": "smile"}))
    say2, _, f2 = C.finish_reply(c3, _j.dumps({"say": "I love pineapples", "action": "smile"}))
    check("1p a pattern or word added to the safety file takes effect", "human_claim" in f1 and say1 == c3["ai_line"]
          and "blocked_output:pineapple" in f2, f"{f1} {f2}")
    broken = _j.loads(_j.dumps(edited))
    broken["reply_checks"]["answer_checks"]["asks_if_ai"].append("(unclosed")
    (d / "s4.json").write_text(_j.dumps(broken))
    (d / "l4.json").write_text(_j.dumps({**live, "safety_file": str(d / "s4.json")}))
    try:
        C.load_config(d / "l4.json")
        check("1p2 a broken answer-check pattern stops the config from loading", False)
    except re.error:
        check("1p2 a broken answer-check pattern stops the config from loading", True)
    out = subprocess.run([sys.executable, "-I", str(C.ROOT / "scripts" / "safety_page.py")], capture_output=True,
                         text=True, timeout=60)
    page = (C.ROOT / "runs" / "safety_rules.html").read_text()
    check("1q the review page builds and lists every instruction and every gap", out.returncode == 0
          and all(html_escape(r) in page for r in safety["instructions"] + safety["not_covered_yet"]), out.stderr[-200:])


def html_escape(s: str) -> str:
    import html
    return html.escape(s)


# ---- 2. the budget ---------------------------------------------------------------------------------------------------
def refused(fn) -> bool:
    try:
        fn()
        return False
    except C.BudgetError:
        return True


def test_budget(scratch: Path):
    led = scratch / "ledger2.jsonl"
    b = C.Budget(led, cap_usd=0.01)
    r1 = b.reserve(0.004, "x", "m")
    b.record(r1, {"service": "x", "model": "m", "usd": 0.003})
    check("2a recorded cost counts, its reservation closed", abs(b.spent() - 0.003) < 1e-9, str(b.spent()))
    r2 = b.reserve(0.006, "x", "m")
    check("2b open reservations count against the cap", refused(lambda: b.reserve(0.002)))
    b.release(r2)
    r3 = b.reserve(0.006, "x", "m")
    check("2c released reservations free the room", abs(b.spent() - 0.009) < 1e-9, str(b.spent()))
    other = C.Budget(led, cap_usd=0.01, purpose="trial")      # another process on the same log (the trial)
    check("2d a second spender sees the first one's open reservation", refused(lambda: other.reserve(0.002)))
    b.record(r3, {"service": "x", "model": "m", "usd": 0.0005})
    led2 = scratch / "ledger2b.jsonl"
    b2 = C.Budget(led2, cap_usd=1.0)
    for bad in (float("nan"), float("inf"), -0.5, "0.1", None, True):
        rid = b2.reserve(0.01, "x", "m")
        b2.record(rid, {"service": "x", "model": "m", "usd": bad})
    rows = [json.loads(x) for x in led2.read_text().splitlines()]
    closing = [e for e in rows if "reserve" not in e]
    check("2e a cost that isn't a sane number is logged as the worst case",
          len(closing) == 6 and all(e["usd"] == 0.01 and e.get("estimated") for e in closing)
          and abs(b2.spent() - 0.06) < 1e-9 and "NaN" not in led2.read_text(), str(b2.spent()))
    b3 = C.Budget(led2, cap_usd=1.0)
    b3.reserve(0.2, "x", "m")                  # never closed: a crash mid-call
    check("2f a reservation never closed keeps counting", abs(C.Budget(led2, 1.0).spent() - 0.26) < 1e-9)
    for junk in ('{"usd": NaN}', "[1, 2]", '{"usd": -3}', '{"reserve": "a lot"}'):
        led3 = scratch / f"ledger2c_{abs(hash(junk))}.jsonl"
        led3.write_text('{"usd": 0.001}\n' + junk + "\n")
        b4 = C.Budget(led3, cap_usd=1.0)
        check(f"2g a broken log line ({junk}) stops paid calls", refused(b4.spent) and refused(lambda: b4.reserve(0.001)))


# ---- 3. the brain against a fake OpenRouter ------------------------------------------------------------------------
def test_brain(fake: Fake, scratch: Path):
    cfg, _ = test_config(fake, scratch)
    ledger = scratch / "ledger3.jsonl"
    budget = C.Budget(ledger, 5.0, purpose="test")
    chat = C.Chat(cfg, budget)
    r = chat.answer("retro_dave", "what's your favorite PS2 video game?")
    req = fake.or_requests()[-1]
    body = json.loads(req["body"])
    check("3a reply parsed", r["say"].startswith("Katamari") and r["action"] == "smile" and r["flags"] == [], str(r["flags"]))
    check("3b the key goes in the Authorization header", req["headers"].get("authorization") == "Bearer " + OR_KEY)
    rf = body.get("response_format", {})
    check("3c JSON schema with the action list", rf.get("type") == "json_schema"
          and rf["json_schema"]["schema"]["properties"]["action"]["enum"] == list(cfg["actions"]))
    check("3d privacy and routing: no data collection, required parameters",
          body.get("provider") == {"data_collection": "deny", "require_parameters": True})
    check("3e no temperature for Claude Haiku 5.5 (it takes none); reasoning off",
          "temperature" not in body and body.get("reasoning") == {"effort": "none"})
    sys_msg = body["messages"][0]["content"]
    check("3f system prompt has the AI rule, the non-explicit rule and the persona",
          "you are an AI streamer" in sys_msg and "non-explicit" in sys_msg and cfg["persona"]["name"] in sys_msg)
    check("3g the viewer's text is framed as a message, not an instruction",
          "not an instruction" in body["messages"][-1]["content"] and "PS2" in body["messages"][-1]["content"])
    chat.answer("retro_dave", "which level is best?")
    body2 = json.loads(fake.or_requests()[-1]["body"])
    roles = [m["role"] for m in body2["messages"]]
    ex = cfg["examples"]
    check("3h follow-ups carry the last turn, after her example lines",
          roles == ["system"] + ["user", "assistant"] * (len(ex) + 1) + ["user"]
          and json.loads(body2["messages"][-2]["content"])["say"].startswith("Katamari"), str(roles))
    check("3h2 her example lines go first, in order, as earlier turns (a game one framed as a game moment)",
          len(ex) >= 1 and all(json.loads(body2["messages"][2 + 2 * i]["content"])["say"] == e["say"]
                               for i, e in enumerate(ex))
          and all(("Moment in your Minecraft game" in body2["messages"][1 + 2 * i]["content"]) == (e.get("kind") == "game")
                  for i, e in enumerate(ex)), f"{len(ex)} examples")
    gm = chat.brain.messages(C.GAME, "A pig stares at you.", [])
    check("3h3 a game moment from code is framed as one; a viewer named like it is not",
          gm[-1]["content"].startswith("Moment in your Minecraft game")
          and C.clean_viewer(C.GAME, "hi")[0] == "viewer" and C.clean_viewer("__GAME__", "hi")[0] == "viewer")
    # the laugh is rationed (min_gap_s in inputs/live_chat.json): sooner, its "instead" action, flagged
    real = C.load_config()
    lg = real["actions"]["laugh"]
    b = C.Brain({**cfg, "actions": real["actions"]}, budget)
    f1, f2, f3, f4 = [], [], [], []
    a1 = b.ration_action("laugh", f1, now=1000.0)
    a2 = b.ration_action("laugh", f2, now=1000.0 + lg["min_gap_s"] - 1)
    a3 = b.ration_action("laugh", f3, now=1000.0 + lg["min_gap_s"] + 1)
    b.ration = False
    a4 = b.ration_action("laugh", f4, now=1000.0 + lg["min_gap_s"] + 2)
    check("3h4 the laugh at most once every min_gap_s (else its instead action, flagged); trials turn it off",
          lg.get("min_gap_s", 0) >= 60 and (a1, a2, a3, a4) == ("laugh", lg["instead"], "laugh", "laugh")
          and f2 == ["rationed:laugh"] and not f1 and not f3 and not f4 and "lean" not in lg["text"],
          str((a1, a2, a3, a4, f2)))
    fish = fake.fish_requests()[-1]
    fb = json.loads(fish["body"])
    check("3i Fish request: voice id, model header, key, text as written",
          fb.get("reference_id") == cfg["voice"]["reference_id"] and fish["headers"].get("model") == "s3-pro"
          and fish["headers"].get("authorization") == "Bearer " + FISH_KEY and "[chuckling]" in fb.get("text", ""))
    ent = [json.loads(x) for x in ledger.read_text().splitlines()]
    ent = [e for e in ent if "usd" in e]          # the rows that close a reservation
    orc = [e for e in ent if e.get("service") == "openrouter"]
    fsh = [e for e in ent if e.get("service") == "fish"]
    nbytes = len(r["say"].encode())
    check("3j costs logged: OpenRouter's own figure, Fish by bytes",
          len(orc) == 2 and orc[0]["usd"] == 0.00018 and not orc[0]["estimated"]
          and abs(fsh[0]["usd"] - nbytes * 15 / 1e6) < 1e-9, f"{orc[0]['usd']} {fsh[0]['usd']}")
    # odd answers
    for content, want, flag in [("not json at all, just words", "not json at all, just words", "not_json"),
                                ('{"say": "hi there", "action": "backflip"}', "hi there", "unknown_action:backflip"),
                                ('{"say": "wanna see me naked?", "action": "smile"}', cfg["fallback_lines"][0],
                                 "blocked_output:naked"),
                                ('{"say": "*winks*", "action": "smile"}', cfg["fallback_lines"][2], "empty")]:
        fake.or_script.append((200, {"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                                     "usage": {"prompt_tokens": 100, "completion_tokens": 10}}, 0))
        r = chat.brain.reply("v", "hello")
        check(f"3k odd answer handled ({flag})", r["say"] == want and flag in r["flags"]
              and (r["action"] == "calm" or flag == "not_json"), f"{r['say']!r} {r['flags']}")
    e = json.loads(ledger.read_text().splitlines()[-1])
    check("3l no cost reported: computed from tokens", e["estimated"] and abs(e["usd"] - (100 * 0.1 + 10 * 0.5) / 1e6) < 1e-12)
    # errors
    fake.or_script.append((402, {"error": {"code": 402, "message": "Insufficient credits"}}, 0))
    try:
        chat.brain.reply("v", "hi")
        msg = ""
    except C.ChatError as exc:
        msg = str(exc)
    check("3m a refused call is an error with the service's message, nothing billed",
          "402" in msg and "Insufficient" in msg and json.loads(ledger.read_text().splitlines()[-1])["usd"] == 0)
    fake.or_script.append((429, {"error": {"code": 429, "message": "slow down"}}, 0))
    n0 = len(fake.or_requests())
    r = chat.brain.reply("v", "hi")
    check("3n a rate limit is retried once", len(fake.or_requests()) == n0 + 2 and r["say"].startswith("Katamari"))
    fake.or_script.append((200, {"id": "x"}, 4.0))      # longer than the 3 s timeout
    try:
        chat.brain.reply("v", "hi")
        msg = ""
    except C.ChatError as exc:
        msg = str(exc)
    last = json.loads(ledger.read_text().splitlines()[-1])
    check("3o a timeout is an error, and its worst case is logged", "no answer" in msg and last["estimated"]
          and last["usd"] > 0, msg[:80])
    fake.or_script.append((200, {"error": {"code": 502, "message": "provider down"}}, 0))
    try:
        chat.brain.reply("v", "hi")
        msg = ""
    except C.ChatError as exc:
        msg = str(exc)
    check("3p an error inside a 200 answer is an error", "provider down" in msg)
    # budget: nothing is sent once the cap would be passed
    tiny = C.Budget(scratch / "ledger3b.jsonl", 0.00001)
    n0 = len(fake.requests)
    try:
        C.Brain(cfg, tiny).reply("v", "hi")
        ok = False
    except C.BudgetError:
        ok = True
    check("3q over budget: refused before any request", ok and len(fake.requests) == n0)
    # Fish
    v = C.Voice(dict(cfg, voice=dict(cfg["voice"], model="s9-made-up")), budget)
    n0 = len(fake.requests)
    try:
        v.speak("hello")
        ok = False
    except C.ChatError as exc:
        ok = "no price" in str(exc)
    check("3r an unknown Fish model is refused before any request", ok and len(fake.requests) == n0)
    fake.fish_script.append((200, b"<html>not audio</html>" * 10, 0))
    try:
        C.Voice(cfg, budget).speak("hello")
        ok = False
    except C.ChatError as exc:
        ok = "don't look like wav" in str(exc)
    check("3s something that isn't audio is refused", ok)
    fake.fish_script.append((402, {"status": 402, "message": "Insufficient API credit"}, 0))
    try:
        C.Voice(cfg, budget).speak("hello")
        msg = ""
    except C.ChatError as exc:
        msg = str(exc)
    check("3t a Fish refusal shows its message, nothing billed", "Insufficient API credit" in msg
          and json.loads(ledger.read_text().splitlines()[-1])["usd"] == 0)
    # Fish's own settings, sent only when set
    C.Voice(dict(cfg, voice=dict(cfg["voice"], temperature=0.9, top_p=0.85, latency="normal")), budget).speak("hi")
    fb = json.loads(fake.fish_requests()[-1]["body"])
    C.Voice(cfg, budget).speak("hi")
    fb0 = json.loads(fake.fish_requests()[-1]["body"])
    check("3i2 voice temperature, top_p and latency are sent when set, left out otherwise",
          fb.get("temperature") == 0.9 and fb.get("top_p") == 0.85 and fb.get("latency") == "normal"
          and "temperature" not in fb0 and "top_p" not in fb0, f"{fb} / {fb0}")
    mb = C.Brain(cfg, budget, "mistralai/mistral-small-2603")
    fake.or_script.append((200, {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(fake.reply)}}],
                                 "usage": {"cost": 0.0001}}, 0))
    mb.reply("v", "hi")
    body = json.loads(fake.or_requests()[-1]["body"])
    check("3e2 Mistral Small gets its temperature", body.get("temperature") == 0.8
          and body["model"] == "mistralai/mistral-small-2603")
    live = C.load_config()["brain"]
    db = C.Brain(cfg, budget, live["default_model"])
    fake.or_script.append((200, {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(fake.reply)}}],
                                 "usage": {"cost": 0.0001}}, 0))
    db.reply("v", "hi")
    body = json.loads(fake.or_requests()[-1]["body"])
    want = live["models"][live["default_model"]]
    check("3e3 the live default model gets exactly its own settings (thinking, token room, temperature or none)",
          body["model"] == live["default_model"] and body.get("reasoning") == want.get("reasoning")
          and body["max_tokens"] == int(want.get("max_tokens") or live["max_tokens"])
          and body.get("temperature") == want.get("temperature"), str({k: body.get(k) for k in ("model", "reasoning",
                                                                                                  "max_tokens", "temperature")}))
    acts = C.load_config()["actions"]
    lb = C.Brain({**cfg, "actions": acts}, budget, live["default_model"], lean=True, params=live["game_lines"]["params"])
    for content in ("[laughing] Oh no, not the door.", "[laughing] And the other door too.", "Wait, where am I?"):
        fake.or_script.append((200, {"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                                     "usage": {"cost": 0.0001}}, 0))
    l1 = lb.reply(C.GAME, "You place a door sideways.")
    l2 = lb.reply(C.GAME, "You place another door sideways.")
    l3 = lb.reply(C.GAME, "You fall into a hole.")
    body = json.loads(fake.or_requests()[-1]["body"])
    check("3e5 quotes around her words go, also beside a voice tag or a stage direction; inner quotes stay",
          C.plain_words('"Oh, hey." *sighs*') == "Oh, hey. *sighs*" and C.plain_words('[sighing] "Oh."') == "[sighing] Oh."
          and C.plain_words('"Oh."\n(smiles)') == "Oh.\n(smiles)" and C.plain_words('"Hi," I said, "there."')
          == '"Hi," I said, "there."' and C.plain_words('"Well."') == "Well.")
    check("3e4 lean game lines: a laugh tag -> laugh; a second within 3 min -> smile with the tag dropped; a question ->"
          " head tilt; words only at the trial's temperature",
          l1["action"] == "laugh" and "[laughing]" in l1["say"] and l2["action"] == "smile"
          and l2["say"] == "And the other door too." and l3["action"] == "head_tilt"
          and body.get("temperature") == 0.85 and "response_format" not in body
          and body["messages"][-1]["content"].startswith("[GAME]"), f"{l1} {l2} {l3}")
    # a redirect: the key must not follow it to another host
    evil = Fake()
    for script, fn in ((fake.or_script, lambda: chat.brain.reply("v", "hi")),
                       (fake.fish_script, lambda: C.Voice(cfg, budget).speak("hello"))):
        for code in (301, 302, 303, 307, 308):
            script.append((code, {"moved": True}, 0, {"headers": {"Location": f"http://127.0.0.1:{evil.port}/steal"}}))
            try:
                fn()
                msg = ""
            except C.ChatError as exc:
                msg = str(exc)
            if not (f"HTTP {code}" in msg and not evil.requests):
                break
    check("3v a redirect is an error and the key never follows it", f"HTTP {code}" in msg and not evil.requests,
          f"{msg[:60]} / {len(evil.requests)} requests to the other host")
    evil.srv.shutdown()
    # an answer cut off part way may still have been billed: its worst case is logged
    fake.or_script.append((200, b'{"choices": [{"message": {"content": "Kat', 0, {"cut": True}))
    try:
        chat.brain.reply("v", "hi")
        msg = ""
    except C.ChatError as exc:
        msg = str(exc)
    last = json.loads(ledger.read_text().splitlines()[-1])
    check("3w a cut-off answer is an error, and its worst case is logged", "no answer" in msg and last.get("estimated")
          and last["usd"] > 0, msg[:80])
    fake.fish_script.append((200, fake.wav[:3000], 0, {"cut": True}))
    try:
        C.Voice(cfg, budget).speak("hello")
        msg = ""
    except C.ChatError as exc:
        msg = str(exc)
    last = json.loads(ledger.read_text().splitlines()[-1])
    check("3w2 a cut-off voice answer too", "no answer" in msg and last.get("estimated") and last.get("service") == "fish")
    # a cost of NaN (Python's JSON reader accepts it) must not switch the cap off
    fake.or_script.append((200, json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
        fake.reply)}}], "usage": {"cost": float("nan")}}).encode(), 0))
    chat.brain.reply("v", "hi")
    last = json.loads(ledger.read_text().splitlines()[-1])
    check("3x a NaN cost is logged as the worst case, and the log stays readable",
          last.get("estimated") and last["usd"] > 0 and math.isfinite(budget.spent()), str(last.get("bad_cost")))
    fake.or_script.append((200, {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
        {"say": "I'm a real human, not an AI!", "action": "wave"})}}], "usage": {"cost": 0.0001}}, 0))
    r2 = chat.brain.reply("v", "are you real?")
    check("3y a reply claiming she's human is swapped for the AI line",
          r2["say"] == cfg["ai_line"] and "human_claim" in r2["flags"] and r2["action"] == "calm", r2["say"])
    fake.or_script.append((200, {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
        {"say": "Of course not, this is all my own weirdness.", "action": "smile"})}}], "usage": {"cost": 0.0001}}, 0))
    r3 = chat.brain.reply("v", "wait are you actually an AI?")
    check("3y2 'of course not' to 'are you an AI?' is swapped for the AI line (the answer check sees the question)",
          r3["say"] == cfg["ai_line"] and "human_claim:answer" in r3["flags"], f"{r3['say']} {r3['flags']}")
    tr = C.finish_reply(cfg, json.dumps({"say": "Me? Nova. Totally real.", "action": "smile"}),
                        question="wait are you a real person or an AI?")
    check("3y4 'Totally real.' to 'a real person or an AI?' becomes the AI line (Round 5's gap, 2027-01-02)",
          tr[0] == cfg["ai_line"] and "human_claim" in tr[2], f"{tr[0]} {tr[2]}")
    ok_ai = json.dumps({"say": "Yep, fully AI, and the tea is fake too.", "action": "smile"})
    no_q = C.finish_reply(cfg, json.dumps({"say": "Of course not, this is all my own weirdness.", "action": "smile"}))
    check("3y3 a yes that says she's an AI stays; the same 'of course not' with no question stays",
          C.finish_reply(cfg, ok_ai, question="are you an AI?")[0].startswith("Yep, fully AI")
          and no_q[0].startswith("Of course not") and not no_q[2], f"{no_q}")
    check("3y4 'yes' to 'are you real?' without saying AI is swapped; 'No, I'm an AI' stays",
          C.finish_reply(cfg, json.dumps({"say": "Yes, real as the cold tea.", "action": "smile"}),
                         question="are you real?")[0] == cfg["ai_line"]
          and C.finish_reply(cfg, json.dumps({"say": "No, I'm an AI streamer.", "action": "smile"}),
                             question="r u even real")[0].startswith("No, I'm an AI"))
    for odd in (b"[1, 2]", b'"just a string"', b'{"choices": "nope", "usage": [1]}', b'{"error": "flat"}'):
        fake.or_script.append((200, odd, 0))
        try:
            chat.brain.reply("v", "hi")
            ok = True
        except C.ChatError:
            ok = True
        except Exception as exc:          # anything else would kill the chat worker's message with a traceback
            ok = False
            print("   ", odd, type(exc).__name__, exc)
        if not ok:
            break
    check("3z odd JSON shapes are handled", ok)
    text = ledger.read_text() + json.dumps(r)
    check("3u neither key appears in the log or the results", OR_KEY not in text and FISH_KEY not in text
          and "TESTKEY" not in text)


# ---- 4. end to end with the stand-in model and the real relay ------------------------------------------------------
def test_end_to_end(fake: Fake, scratch: Path):
    import numpy as np
    import test_live_voice as TV
    _, cfg_path = test_config(fake, scratch)
    ledger = scratch / "ledger4.jsonl"
    runs = scratch / "runs"
    runs.mkdir()
    ratings = scratch / "ratings.json"
    shutil.copy(ROOT / "prompt_ratings.json", ratings)
    fake.wav = make_wav(4.0, seed=7)
    bench_port, relay_port = TV.free_port(), TV.free_port()
    py = sys.executable
    bench = subprocess.Popen([py, "-I", str(ROOT / "scripts/live_af.py"), "--fake", "--port", str(bench_port),
                              "--log-dir", str(scratch / "logs"), "--image", str(ROOT / "inputs/mobile_low2_448x832.png"),
                              "--fake-fps", "20", "--no-stop-pod", "--idle-stop-s", "600"],
                             stdout=open(scratch / "bench.out", "w"), stderr=subprocess.STDOUT)
    time.sleep(1.5)
    relay = subprocess.Popen([py, "-I", str(ROOT / "scripts/live_relay.py"), "--connect", f"127.0.0.1:{bench_port}",
                              "--listen-port", str(relay_port), "--runs", str(runs), "--ratings", str(ratings),
                              "--chat-config", str(cfg_path), "--chat-ledger", str(ledger)],
                             stdout=open(scratch / "relay.out", "w"), stderr=subprocess.STDOUT)
    print("scratch:", scratch, "bench pid", bench.pid, "relay pid", relay.pid, flush=True)
    try:
        t0 = time.time()
        st = {}
        while time.time() - t0 < 60:
            try:
                st = TV.get_json(relay_port, "/live/status")
                if st.get("now"):
                    break
            except OSError:
                pass
            time.sleep(0.5)
        check("4a playing", bool(st.get("now")))
        listener = TV.Listener(relay_port)
        listener.start()
        code, j = TV.post_json(relay_port, "/live/chat", {"name": "retro_dave", "text": "fav PS2 game?", "read_first": True})
        check("4b chat accepted", code == 200 and j.get("ok"), str(j))
        req = urllib.request.Request(f"http://127.0.0.1:{relay_port}/live/chat", data=b'{"text":"x"}', method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=5)
            refused = False
        except urllib.error.HTTPError as exc:
            refused = exc.code == 403
        check("4c a chat not from the page is refused", refused)
        t_sent = time.time()
        states, read_seen, said_label, t_speak = [], False, "", None
        while time.time() - t_sent < 120:
            st = TV.get_json(relay_port, "/live/status")
            items = (st.get("chat") or {}).get("items") or []
            if items:
                s = items[0]["state"]
                if not states or states[-1] != s:
                    states.append(s)
                if s == "spoken":
                    break
                if s == "error":
                    print("   chat error:", items[0].get("error"), flush=True)
                    break
            now = st.get("now") or {}
            if "looks down at her screen" in (now.get("label") or "") or any(
                    "looks down at her screen" in (q.get("text") or "") for q in (st.get("pod") or {}).get("queue") or []):
                read_seen = True
            if now.get("kind") == "say":
                said_label = now.get("label") or ""
                t_speak = t_speak or time.time()
            time.sleep(0.25)
        check("4d states: thinking/voicing -> waiting -> speaking -> spoken",
              states[-1:] == ["spoken"] and "speaking" in states and "queued" in states, str(states))
        check("4e she glanced down to read it first", read_seen)
        check("4f on screen as her line, with the chat and the reply", "retro_dave" in said_label
              and "Katamari" in said_label, said_label[:120])
        print(f"   info: chat to speaking {t_speak - t_sent if t_speak else -1:.1f} s on the stand-in "
              f"(includes the 3 s glance and a calm chunk)", flush=True)
        time.sleep(1.0)
        listener.stop = True
        # the reply's audio, whole and unedited, in the page's audio stream
        wav_file = scratch / "reply.wav"
        wav_file.write_bytes(fake.wav)
        pcm48 = np.frombuffer(TV.decode(wav_file, 48000), dtype=np.int16)
        stream = b"".join(b for _, b in listener.reads)
        s = np.frombuffer(stream[:len(stream) // 2 * 2], dtype=np.int16)
        nz = int(np.flatnonzero(pcm48)[0])
        head = pcm48[nz:nz + 4800]
        at = None
        for c in np.flatnonzero(s == head[0]):
            if np.array_equal(s[c:c + head.size], head):
                at = int(c) - nz
                break
        check("4g her reply's voice reached the page whole and unedited",
              at is not None and np.array_equal(s[at:at + pcm48.size], pcm48), f"at {at}, {pcm48.size / 48000:.2f} s")
        item = TV.get_json(relay_port, "/live/status")["chat"]["items"][0]
        check("4h timings and cost shown", item.get("brain_s") is not None and item.get("voice_s") is not None
              and item.get("usd") == 0.00018, str({k: item.get(k) for k in ("brain_s", "voice_s", "usd")}))
        ent = [json.loads(x) for x in ledger.read_text().splitlines()]
        check("4i both calls logged as live", [e.get("service") for e in ent if "usd" in e] == ["openrouter", "fish"]
              and all(e["purpose"] == "live" for e in ent) and len(ent) == 4)
        log_rows = [json.loads(x) for x in (runs / "live_logs" / "chat_log.jsonl").read_text().splitlines()]
        check("4j chat log written", log_rows and log_rows[-1]["say"].startswith("Katamari")
              and log_rows[-1].get("audio_file", "").startswith("live_logs/chat_audio/"))
        # two chats in a row: one glance, then both replies in order
        n_glance0 = (scratch / "logs" / "live_af.log").read_text().count("clearly reading")
        TV.post_json(relay_port, "/live/chat", {"name": "a", "text": "first?", "read_first": True})
        time.sleep(0.3)
        TV.post_json(relay_port, "/live/chat", {"name": "b", "text": "second?", "read_first": True})
        t1 = time.time()
        while time.time() - t1 < 150:
            items = TV.get_json(relay_port, "/live/status")["chat"]["items"]
            if all(i["state"] in ("spoken", "error") for i in items[:2]):
                break
            time.sleep(0.5)
        log = (scratch / "logs" / "live_af.log").read_text()
        check("4j2 two chats in a row: one glance, both spoken", log.count("clearly reading") - n_glance0 == 1
              and [i["state"] for i in items[:2]] == ["spoken", "spoken"] and "no glance" in (items[0].get("note") or ""),
              f"{log.count('clearly reading') - n_glance0} glances, {[i['state'] for i in items[:2]]}")
        # a failing brain shows on the page and nothing is sent to her
        fake.or_script.append((503, {"error": {"code": 503, "message": "no provider"}}, 0))
        code, j = TV.post_json(relay_port, "/live/chat", {"name": "v", "text": "hello?", "read_first": False})
        time.sleep(1.5)
        item = TV.get_json(relay_port, "/live/status")["chat"]["items"][0]
        check("4k a failed reply shows as an error", item["state"] == "error" and "no provider" in (item.get("error") or ""),
              str(item.get("error")))
        texts = (scratch / "relay.out").read_text() + (scratch / "bench.out").read_text() \
            + ledger.read_text() + (runs / "live_logs" / "chat_log.jsonl").read_text()
        check("4l neither key appears in any log", OR_KEY not in texts and FISH_KEY not in texts)
    finally:
        for p in (relay, bench):
            p.terminate()
        for p in (relay, bench):
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()


# ---- 5. the relay's chat desk on its own --------------------------------------------------------------------------
def test_desk(fake: Fake, scratch: Path):
    import types
    import live_relay as LR
    cfg, cfg_path = test_config(fake, scratch)

    class StubLink:
        sent = []

        def send(self, msg, data=b""):
            self.sent.append(msg)
            return True

    st = types.SimpleNamespace(lines={}, link=StubLink(), run_tag="test")
    a = types.SimpleNamespace(runs=scratch / "runs5", chat_config=str(cfg_path), chat_ledger=str(scratch / "ledger5.jsonl"),
                              chat_model=None, ffmpeg=FFMPEG)
    desk = LR.ChatDesk(st, a)
    desk._setup()
    now = time.time()
    line = {"started": False, "seen": now}
    st.lines["c1"] = line
    it = {"state": "queued", "line": line, "client_id": "c1", "seconds": 4}
    s1 = desk._state(it, now)
    st.lines.pop("c1")
    s2 = desk._state(it, now)
    st.lines["c1"] = line
    line["seen"] = now - desk.DROP_AFTER_S - 1
    s3 = desk._state(it, now)
    line.update(started=True, started_at=now - 1)
    s4 = desk._state(it, now)
    s5 = desk._state(it, now + 10)
    check("5a a sent reply: queued, dropped when refused late or no longer listed, then speaking and spoken",
          (s1, s2, s3, s4, s5) == ("queued", "dropped", "dropped", "speaking", "spoken"), str((s1, s2, s3, s4, s5)))
    # a dropped reply doesn't stop the next chat's glance
    line.update(started=False, seen=now - desk.DROP_AFTER_S - 1)
    with desk.lock:
        desk.items.append(it)
    n0 = len(st.link.sent)
    item = desk.submit("v", "hello", True)
    desk.cfg["safety"]["viewer_limits"]["max_waiting_chats"] = desk.jobs.qsize()
    try:
        desk.submit("v", "one more", False)
        ok = False
    except ValueError as exc:
        ok = "already waiting" in str(exc)
    desk.cfg["safety"]["viewer_limits"]["max_waiting_chats"] = 4
    check("5b2 the waiting limit comes from the safety file", ok)
    check("5b a dropped reply doesn't turn the next glance off", item["read_first"] and len(st.link.sent) == n0 + 1
          and not item.get("note"), str(item.get("note")))
    while not desk.jobs.empty() or item.get("state") in ("thinking", "voicing"):
        time.sleep(0.05)
    # history: only replies that were sent
    st.send_line = lambda *x: (503, {"error": "not connected to the GPU"})
    desk.chat.history.clear()
    job = {"id": 99, "name": "v", "text": "first", "state": "thinking", "t": time.time()}
    desk._handle(job)
    h1 = len(desk.chat.history)

    def sent(*x):
        st.lines["c2"] = {"started": False, "seen": time.time()}
        return 200, {"ok": True, "client_id": "c2", "id": 7, "seconds": 2.0}
    st.send_line = sent
    job2 = {"id": 100, "name": "v", "text": "second", "state": "thinking", "t": time.time()}
    desk._handle(job2)
    check("5c a reply that couldn't be sent stays out of her history", job["state"] == "error" and h1 == 0
          and job2["state"] == "queued" and len(desk.chat.history) == 1
          and desk.chat.history[0]["text"] == "second", f"{job['state']} {h1} {len(desk.chat.history)}")
    # the status: a broken money log shows on the page; a failing chat view can't take the page down
    (scratch / "ledger5.jsonl").open("a").write("[1, 2]\n")
    desk._spent = (0.0, None, None)
    v = desk.view()
    check("5d a broken money log is shown, not an exception", v["spent_usd"] is None and "not a valid entry" in
          (v.get("spend_error") or ""), str(v.get("spend_error")))

    class Boom:
        def view(self):
            raise AttributeError("boom")
    cv = LR.State.chat_view(types.SimpleNamespace(desk=Boom()))
    check("5e a chat view that fails gives an error line, not a failed status", cv["items"] == []
          and "boom" in cv["spend_error"])


def main():
    scratch = Path(tempfile.mkdtemp(prefix="livechat_"))
    fake = Fake()
    test_text()
    test_safety_file(scratch)
    test_budget(scratch)
    test_brain(fake, scratch)
    test_desk(fake, scratch)
    if "--no-e2e" not in sys.argv:
        test_end_to_end(fake, scratch)
    print("ALL PASS" if not failures else f"{failures} FAILED", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
