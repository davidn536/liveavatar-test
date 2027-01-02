#!/usr/bin/env python3
"""A dry run of the gaming show, with no face: the bot plays on the Beelink, and she commentates out loud.

  python3 -I addons/minecraft/commentator.py [--minutes 15] [--model ID] [--no-voice] [--no-frames] [--gap 3]

Since 2026-12-29 it runs in the Beelink box itself (as user show, from /srv/show/app; addons/minecraft/show_box.py
copies it there), where it runs /srv/show/events.py and reads the bot's picture directly. Run on the OptiPlex, it
reaches the same two over ssh beelink-box.

It reads game events from the box (sudo python3 -I /srv/show/events.py), picks what is worth a
line (a small director: deaths and damage first, then creepers, achievements, nightfall, the bot's successes and
failures, what the bot says; a quiet line when nothing happens), writes her line with her live brain (her persona and
model from inputs/live_chat.json, the rules from inputs/safety_rules.json, through live_chat's checks) and voices it (Fish, free model). Everything lands in
runs/minecraft_dryrun_DATE/: events.jsonl, lines.jsonl, audio/, frames/ and index.html, a timeline to read and
listen to. frames/ holds what the bot saw as she picked each moment (the box's /srv/show/frames/latest.jpg, written by
frame_grabber.mjs; skipped when that picture is more than 12 s old or the grabber isn't running).

Paid calls go through live_chat.Budget (runs/live_logs/api_spend.jsonl, purpose "commentary"). Test only: an
AI persona, a private world, nothing is streamed.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import funny_trial as F  # noqa: E402
import live_chat as C  # noqa: E402
from chat_trial import audio_seconds  # noqa: E402

EVENTS = "/srv/show/events.py"
FRAME = Path("/srv/show/frames/latest.jpg")
IN_BOX = Path(EVENTS).exists()  # running inside the Beelink box: no ssh needed
FACE_DELAY = 12.0  # seconds from a line sent to her face bench to its start on screen (GPU run 2026-12-28: 11.9 median)
PRIORITY = {"death": 100, "hurt": 80, "creeper_near": 75, "advancement": 70, "night": 60, "bot_fail": 55,
            "morning": 50, "hostiles_near": 50, "bot_done": 45, "dusk": 40, "bot_says": 30, "bot_action": 20}
# the bot's own tool notes, not game moments ("No map, the region is too large. Scan a smaller box for one.")
TOOL_NOTES = re.compile(r"^(?:Action output:\s*)?(?:No map\b|Vision is disabled|Scan(?:ned)? |Code output:\s*$)", re.I)
FAIL_WORDS = ("fail", "could not", "couldn't", "unable", "no path", "interrupted", "don't have", "not enough", "cannot")
GOAL_FILE = Path("/run/show-goal")   # the bot's goal, written by `show start` and `show goal`
# Since 2027-01-02 she IS the player (David: "She IS the bot"): game moments reach her in the first person, with her
# goal and her latest decision in the game (the bot's own reasoning), so she knows what she is doing and why.


def plain_action(t: str) -> str:
    """A Mindcraft command as words: !collectBlocks { type: 'birch_log', num: 10 } -> collect blocks: birch log, 10."""
    m = re.match(r"\s*!(\w+)\s*(.*)", t or "", flags=re.S)
    if not m:
        return (t or "").strip()[:120]
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m.group(1)).lower()
    args = m.group(2)
    # named values ({ type: 'birch_log', num: 10 }), else quoted ones (!goTo("1, 2, 3", 1))
    vals = re.findall(r""":\s*('[^']*'|"[^"]*"|[-\w.]+)""", args) or re.findall(r"""'[^']*'|"[^"]*\"""", args)
    vals = [v.strip("'\"").replace("_", " ") for v in vals if v.strip("'\"")]
    return (name + (": " + ", ".join(vals) if vals else ""))[:120]


def moment_text(e: dict) -> str | None:
    k, t = e["kind"], e.get("text", "")
    if k == "death":
        return f"You just died: {t}."
    if k == "hurt":
        return f"You just took damage ({t})."
    if k == "creeper_near":
        return "A creeper is close to you."
    if k == "advancement":
        return f"You just got the advancement [{t}]."
    if k in ("night", "dusk", "morning"):
        return {"night": "Night falls; monsters will come out.", "dusk": "The sun is setting.",
                "morning": "Morning comes; you made it through the night."}[k]
    if k == "hostiles_near":
        return f"Monsters nearby: {t}."
    if k in ("bot_done", "bot_fail"):
        plain = plain_result(t)
        if plain:
            return plain[:160]
        return (f"You just did this: {result_text(t)[:160]}" if k == "bot_done" else
                f"This just didn't work for you: {result_text(t)[:160]}")
    if k == "bot_says":
        return f"You just decided, in your head: \"{t[:160]}\""
    if k == "bot_action":
        return f"You're now doing this: {plain_action(t)}"
    return None


UNCOUNTED = ("salmon", "cod", "dirt", "cobblestone", "sand", "gravel", "glass", "wheat", "stone")
COORDS = re.compile(r"\s*(?:at|to|from)?\s*\(\s*-?\d+(?:\.\d+)?,\s*-?\d+(?:\.\d+)?,\s*-?\d+(?:\.\d+)?\s*\)")


def _item(name: str, n: int | None = None) -> str:
    name = name.replace("_", " ").strip()
    if n is not None and n != 1 and not name.endswith("s") and name not in UNCOUNTED:
        name += "s"
    return f"{n} {name}" if n is not None else name


def plain_result(t: str) -> str | None:
    """A Mindcraft action result as a plain first-person sentence, for the common ones (2027-01-02; the trial moments
    David rated were plain sentences like these, not log lines). None if it isn't one we know."""
    t = re.sub(r"^\s*(?:Action|Code) output:\s*", "", t or "").strip()
    rules = [
        (r"^Placed (\w+)", lambda m: f"You placed {_item(m[1])}."),
        (r"^Don't have any (\w+) to place", lambda m: f"You ran out of {_item(m[1])} to place."),
        (r"^Successfully crafted (\w+), you now have (\d+)", lambda m: f"You crafted {_item(m[1])} (you have {m[2]} now)."),
        (r"^Failed to place (\w+)", lambda m: f"You tried to place {_item(m[1])}, but it wouldn't go there."),
        (r"^Successfully killed (\w+)", lambda m: f"You killed a {_item(m[1])}."),
        (r"^Could not get \d+ away from the (\w+)", lambda m: f"You couldn't get away from the {_item(m[1])}."),
        (r"^Moved \d+ away from enemies", lambda m: "You got away from the monsters."),
        (r"^Moved away from", lambda m: "You moved away."),
        (r"^Failed to collect (\w+)", lambda m: f"You couldn't get to the {_item(m[1])}."),
        (r"^Collected 0 (\w+)", lambda m: f"You couldn't find any {_item(m[1], 2).split(' ', 1)[1]}."),
        (r"^Collected (\d+) (\w+)", lambda m: f"You collected {_item(m[2], int(m[1]))}."),
        (r"^Successfully defended self", lambda m: "You fought off the monster."),
        (r"^You do not have any (\w+) to eat", lambda m: f"You have no {_item(m[1])} to eat."),
        (r"^Could not place the crafting table to craft (\w+)", lambda m: f"You couldn't find room for a crafting table to make {_item(m[1])}."),
        (r"^You do not have the resources to craft an? (\w+)", lambda m: f"You don't have what you need to make {_item(m[1])}."),
    ]
    for pat, f in rules:
        m = re.match(pat, t)
        if m:
            return f(m)
    return None


def result_text(t: str) -> str:
    """Any action result, readable: the plain sentence if we know it, else the log text without coordinates."""
    return plain_result(t) or COORDS.sub("", re.sub(r"^\s*(?:Action|Code) output:\s*", "", t or "")).replace("_", " ").strip()


def not_the_player(say: str, patterns: list[str]) -> bool:
    """True if her line talks about the game as if someone else plays it (the rules file's game_line_checks)."""
    return any(re.search(p, say, flags=re.I) for p in patterns)


def classify(e: dict) -> dict | None:
    """Raw tap events -> director events (or None for ones she never reacts to)."""
    k = e.get("kind")
    if k == "bot_result":
        txt = e.get("text", "")
        if (txt.startswith("Action output:") and len(txt) < 16) or TOOL_NOTES.match(txt):
            return None
        k = "bot_fail" if any(w in txt.lower() for w in FAIL_WORDS) or re.match(r"Collected 0 ", txt) else "bot_done"
        return {**e, "kind": k}
    if k == "hurt":
        try:
            a, b = [float(x) for x in e["text"].split()[1:4:2]]
            if a - b < 3:
                return None
        except (ValueError, IndexError):
            pass
        return e
    if k == "ingame_chat" and e.get("who") == "Nova":
        return None      # the bot's own chat arrives as bot_says from Mindcraft's log
    if k == "bot_says":
        # what the bot said, without its command code (```command ...```, {"name": ...}, *command args*)
        txt = re.sub(r"```.*?(```|$)", " ", e.get("text", ""), flags=re.S)
        txt = re.sub(r"\*[a-zA-Z]+(\s[^*]*)?\*|\{.*?\}|!\w+\([^)]*\)", " ", txt)
        txt = re.sub(r"\s+", " ", txt).strip(" `")
        if len(txt) < 8 or txt.lower().startswith(("command", "```")):
            return None
        return {**e, "text": txt}
    return e if k in PRIORITY else None


def game_brain(cfg: dict, budget, model: str | None, full_prompt: bool = False):
    """Her brain for game lines: lean mode since 2027-01-02 (live_chat.json brain.game_lines; 'full' = the 21
    instructions and JSON, also with --full-prompt). Returns (mode, brain)."""
    gl = cfg["brain"].get("game_lines") or {}
    mode = "full" if full_prompt else (gl.get("mode") or "full")
    lean = mode == "lean"
    return mode, F.ShowBrain(cfg, budget, model, lean=lean, params=gl.get("params") if lean else None)


def pod_brain(cfg: dict, budget):
    """Her game-line brain on the GPU pod (Nemo + DPO LoRA v2, round 5's H; live_chat.json brain.game_lines.pod),
    reached through the box's tunnel on 127.0.0.1. It sends the per-session token, never the OpenRouter or Fish key."""
    import copy
    pc = cfg["brain"]["game_lines"]["pod"]
    key = Path(pc["token_file"]).expanduser()
    if key.resolve() in (C.OPENROUTER_KEY.resolve(), C.FISH_KEY.resolve()):
        raise C.ChatError("the pod brain's token_file is a paid service's key: refusing")
    if not re.match(r"^http://127\.0\.0\.1:\d+/", pc["url"]):
        raise C.ChatError("the pod brain is reached through the tunnel on 127.0.0.1 only")
    pcfg = copy.deepcopy(cfg)
    pcfg["persona"]["facts"] = list(pc["facts"])
    pcfg["examples"] = list(pc["examples"])
    return C.Brain(pcfg, budget, pc["model"], key_path=key, url=pc["url"], lean=True)


def pod_health(cfg: dict, timeout: float = 3.0) -> bool:
    pc = cfg["brain"]["game_lines"]["pod"]
    try:
        tok = C.read_key(Path(pc["token_file"]).expanduser())
        req = urllib.request.Request(pc["health_url"], headers={"Authorization": "Bearer " + tok})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200 and json.loads(r.read()).get("status") == "ok"
    except (OSError, ValueError, C.ChatError):
        return False


class DualBrain:
    """Round 6 capture (2027-01-02): both brains answer every game moment at once, from the same history (what
    aired). The first one's line airs if it answers (within its own timeout), else the second's; both are kept. The
    laugh limit follows what aired only: each brain starts from the aired clock, and the aired brain's clock is kept."""

    def __init__(self, air, fallback, air_name: str = "pod", fallback_name: str = "openrouter"):
        self.air, self.fallback = air, fallback
        self.names = {id(air): air_name, id(fallback): fallback_name}
        self.clock: dict[str, float] = {}
        self.model = f"{air.model} (falls back to {fallback.model})"

    def reply(self, name: str, text: str, history: list[dict] | None = None) -> dict:
        import concurrent.futures as cf
        for b in (self.air, self.fallback):
            b.last_used = dict(self.clock)
        with cf.ThreadPoolExecutor(2) as ex:
            fa = ex.submit(self.air.reply, name, text, history)
            fb = ex.submit(self.fallback.reply, name, text, history)
            res = {}
            for b, f in ((self.air, fa), (self.fallback, fb)):
                try:
                    res[id(b)] = f.result()
                except C.ChatError as exc:
                    res[id(b)] = exc
        a, b = res[id(self.air)], res[id(self.fallback)]
        if isinstance(a, dict):
            aired, used, other = a, self.air, b
        elif isinstance(b, dict):
            aired, used, other = b, self.fallback, a
            aired["flags"] = list(aired.get("flags") or []) + [f"pod brain failed, fallback aired: {str(a)[:80]}"]
        else:
            raise C.ChatError(f"both brains failed: pod: {a}; openrouter: {b}")
        self.clock = dict(used.last_used)
        aired = dict(aired)
        aired["source"] = self.names[id(used)]
        if isinstance(other, dict):
            aired["alt"] = {"source": self.names[id(self.fallback if used is self.air else self.air)],
                            "say": other["say"], "action": other["action"], "seconds": other["seconds"],
                            "flags": other["flags"], "model": other["model"]}
            aired["usd"] = round(aired["usd"] + other["usd"], 8)
        else:
            aired["alt"] = {"source": self.names[id(self.fallback if used is self.air else self.air)],
                            "error": str(other)[:200]}
        return aired


class Show:
    def __init__(self, a):
        self.a = a
        self.cfg = C.load_config()   # her live persona, examples, model and rules (since 2027-01-01; round 1's before)
        self.budget = C.Budget(cap_usd=float(self.cfg.get("budget_usd", 5.0)), purpose="commentary")
        self.game_mode, self.brain = game_brain(self.cfg, self.budget, a.model, a.full_prompt)
        if a.pod_brain:     # step 2 (2027-01-02): round 5's winner on the pod airs; the OpenRouter line is kept beside it
            if self.game_mode != "lean":
                raise SystemExit("--pod-brain goes with lean mode (not --full-prompt)")
            if not pod_health(self.cfg):
                print("note: her pod brain doesn't answer yet; her lines come from OpenRouter until it does", flush=True)
            self.brain = DualBrain(pod_brain(self.cfg, self.budget), self.brain)
        self.voice = None if a.no_voice else C.Voice(self.cfg, self.budget)
        stamp = time.strftime("%Y-%m-%d_%H%M")
        self.out = ROOT / "runs" / f"minecraft_dryrun_{stamp}"
        (self.out / "audio").mkdir(parents=True, exist_ok=True)
        (self.out / "frames").mkdir(exist_ok=True)
        self.events: list[dict] = []
        self.pending: list[dict] = []
        self.lines: list[dict] = []
        self.history: list[dict] = []
        self.lock = threading.Lock()
        self.t0 = time.time()
        self.next_free = self.t0 + 5
        self.last_line_t = self.t0
        self.last_action = ""
        self.last_plan = ""      # the bot's latest reasoning ("Floor is down; I need more wood"): her own decision
        gc = ((self.cfg.get("safety") or {}).get("reply_checks") or {}).get("game_line_checks") or {}
        self.not_me = [p for p in gc.get("not_the_player_patterns") or [] if re.compile(p)]
        self.not_me_reminder = gc.get("reminder") or "Say it again as yourself: you are the player."
        self.status: dict = {}
        self.usd = 0.0

    def read_events(self, proc):
        with (self.out / "events.jsonl").open("a") as log:
            for raw in proc.stdout:
                try:
                    e = json.loads(raw)
                except ValueError:
                    continue
                e["got"] = round(time.time(), 2)
                log.write(json.dumps(e) + "\n")
                log.flush()
                if e.get("kind") == "status":
                    self.status = e
                    continue
                if e.get("kind") == "bot_action":
                    self.last_action = e.get("text", "")
                d = classify(e)
                if d and d["kind"] == "bot_says":
                    # her own decision: background for every line, not a moment to react to (in the 2027-01-02
                    # lean tests she read the bot's plans back almost word for word); kept in the run's events
                    self.last_plan = d["text"]
                    with self.lock:
                        self.events.append(d)
                    continue
                if d:
                    with self.lock:
                        self.events.append(d)
                        self.pending.append(d)

    def pick(self, now: float) -> tuple[str, list[dict]] | None:
        with self.lock:
            self.pending = [e for e in self.pending if now - e["got"] <= 25]
            cands = sorted(self.pending, key=lambda e: (-PRIORITY[e["kind"]], -e["got"]))
            quiet = now - self.last_line_t
            if cands and (PRIORITY[cands[0]["kind"]] >= 40 or quiet >= 18):
                top = cands[0]
                text = moment_text(top)
                rest, seen = [], {text}
                for e in cands[1:]:          # up to 2 more, each saying something new (no "You placed oak planks" twice)
                    t = moment_text(e)
                    if len(rest) < 2 and PRIORITY[e["kind"]] >= 30 and t not in seen:
                        rest.append(e)
                        seen.add(t)
                self.pending = []
                if rest:
                    text += " Also just now: " + " ".join(moment_text(e) for e in rest)
                return text + self.doing(skip_plan=any(e["kind"] == "bot_says" for e in [top] + rest)), [top] + rest
            if quiet >= 45:
                st = self.status
                bits = [f"you're busy with this: {plain_action(self.last_action)}" if self.last_action else
                        "you're wandering around"]
                if st.get("health") is not None:
                    bits.append(f"health {st['health']:.0f} of 20, food {st.get('food') or 0:.0f} of 20")
                return "Nothing big is happening right now: " + "; ".join(bits) + ". Fill the quiet like a " \
                       "streamer would." + self.doing(), []
        return None

    def goal(self) -> str:
        try:
            return GOAL_FILE.read_text().strip()[:200]
        except OSError:
            return ""

    def doing(self, skip_plan: bool = False) -> str:
        """What she is up to in the game, added to every moment: her goal and her latest decision."""
        bits = []
        g = self.goal()
        if g:
            bits.append(f"your goal is to {g[0].lower() + g[1:]}")
        if self.last_plan and not skip_plan:
            bits.append(f"your latest decision was \"{self.last_plan[:160]}\"")
        # background, not a script: in the 2027-01-02 test she read the bot's plans back almost word for word
        return (" (Background for you, not to repeat: " + "; ".join(bits) + ".)") if bits else ""

    def grab_frame(self, n: int, into: dict):
        """What the bot sees now, if the box's picture is fresh (under 12 s old) and really a JPEG."""
        if IN_BOX:
            try:
                if time.time() - FRAME.stat().st_mtime > 12:
                    return
                img, ok = FRAME.read_bytes(), True
            except OSError:
                return
        else:
            try:
                r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "beelink-box",
                                    f"find {FRAME} -mmin -0.2 -exec cat {{}} +"], capture_output=True, timeout=8)
            except (subprocess.TimeoutExpired, OSError):
                return
            img, ok = r.stdout, r.returncode == 0
        if ok and img[:3] == b"\xff\xd8\xff" and len(img) < 2_000_000:
            (self.out / "frames" / f"{n:03d}.jpg").write_bytes(img)
            into["frame"] = f"frames/{n:03d}.jpg"

    def speak(self, text: str, used: list[dict]):
        t_start = time.time()
        rec = {"t": round(t_start - self.t0, 1), "wall": round(t_start, 3), "moment": text,
               "event_age_s": round(t_start - min(e["got"] for e in used), 1) if used else None,
               "events": [e["kind"] for e in used]}
        grab = None
        if not self.a.no_frames:
            grab = threading.Thread(target=self.grab_frame, args=(len(self.lines) + 1, rec), daemon=True)
            grab.start()
        try:
            r = self.brain.reply(F.GAME, text, list(self.history))
            if self.not_me and not_the_player(r["say"], self.not_me):
                # she talked about the game as if someone else plays it: once more with a reminder, else skip it
                first = r["say"]
                r2 = self.brain.reply(F.GAME, text + " " + self.not_me_reminder, list(self.history))
                r2["usd"] = round(r2["usd"] + r["usd"], 8)
                r2["flags"] = list(r2.get("flags") or []) + [f"rewritten, not as the player: {first[:80]}"]
                r = r2
                if not_the_player(r["say"], self.not_me):
                    self.usd += r["usd"]
                    rec.update(skipped=r["say"], flags=r["flags"] + ["skipped: not as the player twice"],
                               usd=r["usd"])
                    self.lines.append(rec)
                    print(f"{rec['t']:7.1f}s  skipped (not as the player twice): {r['say']}", flush=True)
                    self.next_free = time.time() + 3
                    return
        except C.ChatError as exc:
            rec["error"] = str(exc)[:200]
            self.lines.append(rec)
            print("brain error:", exc, flush=True)
            self.next_free = time.time() + 10
            return
        self.history.append({"name": F.GAME, "text": r["text"], "say": r["say"], "action": r["action"]})
        self.usd += r["usd"]
        rec.update(say=r["say"], action=r["action"], brain_s=r["seconds"], flags=r["flags"], usd=r["usd"])
        if r.get("source"):     # two brains (--pod-brain): which one aired, and the other's line for round 6
            rec.update(source=r["source"], alt=r.get("alt"))
            if self.not_me and rec["alt"].get("say") and not_the_player(rec["alt"]["say"], self.not_me):
                rec["alt"]["not_the_player"] = True
        dur = max(2.0, len(r["say"].split()) / 2.6)
        if self.voice:
            try:
                audio, vusd, vsecs = self.voice.speak(r["say"], "mp3")
                n = len(self.lines) + 1
                f = self.out / "audio" / f"{n:03d}.mp3"
                f.write_bytes(audio)
                rec.update(audio=f"audio/{n:03d}.mp3", voice_s=round(vsecs, 2))
                dur = max(dur, audio_seconds(audio) or dur)
            except C.ChatError as exc:
                rec["flags"] = rec.get("flags", []) + [f"voice failed: {str(exc)[:60]}"]
        rec["ready_after_s"] = round(time.time() - t_start, 1)
        if self.a.face and rec.get("audio"):
            rec["face"] = self.to_face(rec, r.get("action_text", ""))
        if grab:
            grab.join(timeout=8)
        self.lines.append(rec)
        with (self.out / "lines.jsonl").open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"{rec['t']:7.1f}s  [{', '.join(rec['events']) or 'quiet'}]  {r['say']}", flush=True)
        # With her face on, the line airs about FACE_DELAY s after it is sent, and every line about that much later,
        # so the gaps between her lines on screen are the gaps here: the timers count from the line's end as if it
        # aired now (since 2027-01-01; before, they also waited FACE_DELAY s, which made moments sit up to 23 s and
        # was the largest part of her lag on 2026-12-30). Her face bench plays lines in order, a calm chunk apart.
        self.last_line_t = time.time() + dur
        self.next_free = time.time() + dur + self.a.gap

    def record_game(self, stop: threading.Event):
        """Keep the bot's view (the frame grabber's latest.jpg, about 2 a second) with wall times, for the stream
        video (addons/minecraft/stream_video.py puts it under her face's recording)."""
        d = self.out / "game"
        d.mkdir(exist_ok=True)
        last, n = 0, 0
        with (d / "frames.jsonl").open("a") as log:
            while not stop.is_set() and n < 20000:
                try:
                    m = FRAME.stat().st_mtime_ns
                    if m != last:
                        img = FRAME.read_bytes()
                        if img[:3] == b"\xff\xd8\xff" and len(img) < 2_000_000:
                            n += 1
                            (d / f"{n:05d}.jpg").write_bytes(img)
                            log.write(json.dumps({"n": n, "t": round(time.time(), 3)}) + "\n")
                            log.flush()
                        last = m
                except OSError:
                    pass
                stop.wait(0.2)

    def to_face(self, rec: dict, action_text: str) -> dict:
        """Hand a line to her face bench (scripts/live_relay.py's /live/line): the relay reads the mp3 from this run's
        folder and queues it like a chat reply."""
        body = {"audio": str((self.out / rec["audio"]).relative_to(ROOT)), "say": rec.get("say", ""),
                "moment": rec.get("moment", ""), "action": action_text}
        req = urllib.request.Request(self.a.face.rstrip("/") + "/live/line", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Live-Page": "1"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                out = json.loads(resp.read() or b"{}")
            return {"ok": True, "id": out.get("id"), "seconds": out.get("seconds"),
                    "sent_t": round(time.time() - self.t0, 1)}
        except urllib.error.HTTPError as exc:
            try:
                err = json.loads(exc.read() or b"{}").get("error", str(exc))
            except ValueError:
                err = str(exc)
            return {"ok": False, "error": str(err)[:200]}
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}

    def run(self) -> int:
        if IN_BOX:  # /etc/sudoers.d/show-events lets user show run exactly this as root (with --player Nova)
            cmd = ["sudo", "-n", "/usr/bin/python3", "-I", EVENTS, "--player", self.a.player]
        else:
            cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", "beelink-box",
                   f"sudo python3 -I {EVENTS} --player " + self.a.player]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self.read_events, args=(proc,), daemon=True).start()
        game_stop = threading.Event()
        if self.a.face and IN_BOX:
            threading.Thread(target=self.record_game, args=(game_stop,), daemon=True).start()
        end = self.t0 + self.a.minutes * 60
        try:
            while time.time() < end and proc.poll() is None:
                now = time.time()
                if now >= self.next_free:
                    got = self.pick(now)
                    if got:
                        self.speak(*got)
                time.sleep(0.5)
        finally:
            game_stop.set()
            proc.terminate()
            self.write_page()
        print(f"\n{len(self.lines)} lines, ${self.usd:.4f} for her brain; page: {self.out}/index.html", flush=True)
        return 0

    def write_page(self):
        evs = []
        for e in self.events:
            evs.append({"t": round(e["got"] - self.t0, 1), "kind": e["kind"], "text": e.get("text", "")[:200]})
        rows, ei = [], 0
        for ln in self.lines:
            while ei < len(evs) and evs[ei]["t"] <= ln["t"]:
                e = evs[ei]
                rows.append(f"<div class=ev><span class=t>{e['t']:.0f}s</span> {html.escape(e['kind'])}: "
                            f"{html.escape(e['text'])}</div>")
                ei += 1
            audio = (f"<audio controls preload=none src=\"{html.escape(ln['audio'])}\"></audio>"
                     if ln.get("audio") else "")
            if ln.get("frame"):
                audio += (f"<div><img loading=lazy alt=\"what the bot saw\" src=\"{html.escape(ln['frame'])}\" "
                          f"width=400 height=256></div>")
            rows.append(f"<div class=line><span class=t>{ln['t']:.0f}s</span> <b>Nova:</b> "
                        f"{html.escape(ln.get('say') or ln.get('error', ''))} {audio}<div class=m>moment: "
                        f"{html.escape(ln['moment'])} · ready {ln.get('ready_after_s', '?')} s after the director "
                        f"picked it" + (f" · event was {ln['event_age_s']} s old" if ln.get("event_age_s") else "")
                        + (" · her face: " + ("said it" if ln["face"].get("ok") else
                                              "not sent: " + html.escape(str(ln["face"].get("error", ""))))
                           if ln.get("face") else "")
                        + (f" · aired from the {html.escape(ln['source'])} brain" if ln.get("source") else "")
                        + "</div>"
                        + ((f"<div class=m>the {html.escape(ln['alt']['source'])} brain's line: "
                            + html.escape(ln["alt"].get("say") or "failed: " + ln["alt"].get("error", "")) + "</div>")
                           if ln.get("alt") else "")
                        + "</div>")
        mins = (time.time() - self.t0) / 60
        face = ("Her face bench said each line (her recording and the phone video are linked from the show's home "
                "page)." if self.a.face else "No face and no game picture yet: this checks what she reacts to and how fast.")
        page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name=viewport content="width=device-width,initial-scale=1">
<title>Minecraft dry run</title><style>
body{{background:#1e1229;color:#f6ecf2;font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:auto;padding:16px}}
.ev{{color:#cdb9d3;font-size:13px;margin:2px 0 2px 18px}} .line{{background:#28183a;border:1px solid #4a3562;
border-radius:10px;padding:8px 12px;margin:8px 0}} .t{{color:#ffd479;display:inline-block;min-width:44px}}
.m{{color:#9d8aa6;font-size:12px}} audio{{height:28px;vertical-align:middle}}
img{{max-width:100%;height:auto;border-radius:6px;margin-top:6px}}</style></head><body>
<h1>Minecraft dry run: the bot plays, she commentates</h1>
<p>{mins:.0f} minutes on the private test world (Beelink box). The bot is Mindcraft
({html.escape(self.a.bot_model)}); her lines come from {html.escape(self.brain.model)} with her live persona and the
live safety rules ({"lean mode: the short instructions" if self.game_mode == "lean" else "all 21 instructions, JSON"}), voiced by Fish (Lionlisa, testing only). {face} Grey lines are game events; the boxes are what she said, with what the bot saw when
she picked the moment (its plain built-in view, not the real game picture).</p>
{''.join(rows)}
</body></html>"""
        (self.out / "index.html").write_text(page)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--minutes", type=float, default=15)
    ap.add_argument("--model", help="her brain model (default: brain.default_model in inputs/live_chat.json)")
    ap.add_argument("--bot-model", default="deepseek/deepseek-v4.1-flash-1017", help="for the page only")
    ap.add_argument("--player", default="Nova")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--no-frames", action="store_true", help="don't save what the bot saw with each line")
    ap.add_argument("--pod-brain", action="store_true",
                    help="her game lines from Nemo + DPO LoRA v2 on the pod (through the tunnel of `show face brain`); "
                         "the OpenRouter line is made too and kept beside it, and airs whenever the pod's doesn't come")
    ap.add_argument("--pod-brain-check", action="store_true", help="exit 0 if the pod brain answers, else 1")
    ap.add_argument("--full-prompt", action="store_true",
                    help="write her game lines with the 21 instructions and JSON, not live_chat.json's game_lines mode")
    ap.add_argument("--gap", type=float, default=3.0, help="seconds of quiet after each of her lines (default 3)")
    ap.add_argument("--face", metavar="URL", help="her face bench's relay (e.g. http://127.0.0.1:8001): each line is "
                    "sent there for her face to say (in the box it also keeps the bot's view, for the stream video)")
    # sudo show stop (systemd) ends a run with SIGTERM: exit normally, so the run's page is still written
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    a = ap.parse_args()
    if a.pod_brain_check:
        return 0 if pod_health(C.load_config()) else 1
    return Show(a).run()


if __name__ == "__main__":
    sys.exit(main())
