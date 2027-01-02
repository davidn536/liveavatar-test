#!/usr/bin/env python3
"""Funny trials: which brain writes her funniest lines? Blind, voiced, ranked by outside judges.

  python3 -I scripts/funny_trial.py run inputs/funny_trials/round1.json [--no-voice] [--limit N] [--only ID,ID]
  python3 -I scripts/funny_trial.py judge inputs/funny_trials/round1.json
  python3 -I scripts/funny_trial.py page inputs/funny_trials/round1.json

A plan has a persona ("facts"), extra rules ("rules_add"), the models ("columns", prices in "models") and one stream
of "moments": game events (kind "game") and viewer chat (kind "chat"), in order. Each column is one fresh stream
that sees every moment in turn and remembers the last history_turns of them, so callbacks are possible.

Blind: each column gets a letter at random (the plan's seed). The served folder runs/funny_trial_NAME/ holds only
letters, lines and audio (audio/A/01.mp3 ...). Which letter is which model, the costs and the judges' notes stay in
dev/funny_trials/NAME/ (not served). The page keeps David's ratings in his browser and also sends them to the
gallery's /ratings/put when the gallery has it (dev/funny_trials/ratings/).

Judges are models from families not in the trial. Each moment's lines go to every judge in a fresh random order;
it ranks them for how funny they'd be live, and marks lines that fall flat or break a rule. A last call per judge
reads each letter's whole stream (callbacks, variety, repetition) and ranks the streams.

Every paid call goes through live_chat.Budget (runs/live_logs/api_spend.jsonl, capped by the safety file's
money.budget_usd). Test only: an AI-generated persona, non-explicit content.
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import random
import statistics
import string
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402

GAME = C.GAME
FISH_PAUSE_S = 0.3


def load_plan(path: Path) -> dict:
    plan = json.loads(path.read_text())
    for k in ("name", "facts", "columns", "moments"):
        if not plan.get(k):
            raise SystemExit(f"{path}: no {k!r}")
    if len(plan["columns"]) > 26:
        raise SystemExit("at most 26 columns")
    return plan


def dirs(plan: dict) -> tuple[Path, Path]:
    name = plan["name"]
    if not all(c in string.ascii_lowercase + string.digits + "_" for c in name):
        raise SystemExit("plan name: lowercase letters, digits and _ only")
    return ROOT / "runs" / f"funny_trial_{name}", ROOT / "dev" / "funny_trials" / name


def letters(plan: dict, keep: dict | None = None) -> dict:
    """column id -> letter, at random but the same every time for one plan. Columns that already have a letter (keep:
    a finished run's letters) keep it, so columns added later get the letters left over and nothing is relabelled."""
    keep = {k: v for k, v in (keep or {}).items() if k in {c["id"] for c in plan["columns"]}}
    ids = [c["id"] for c in plan["columns"] if c["id"] not in keep]
    if len(keep) + len(ids) > 26:
        raise SystemExit("at most 26 columns")
    free = [x for x in string.ascii_uppercase[:len(keep) + len(ids)] if x not in keep.values()]
    free += [x for x in string.ascii_uppercase if x not in keep.values() and x not in free][:len(ids) - len(free)]
    random.Random(plan.get("seed", 0)).shuffle(free)
    return {**keep, **dict(zip(ids, free))}


def persona(plan: dict, pid: str | None) -> dict:
    """A column's persona: the plan's own (facts, rules_add), "live" (inputs/live_chat.json as it is live), or one of
    plan["personas"] (facts, rules_add, examples, moods, mood_every, joke_bank, quiet_hooks; "same_as" borrows another's
    facts and rules)."""
    if not pid:
        return {"facts": plan["facts"], "rules_add": plan.get("rules_add") or [], "examples": [],
                "moods": [], "mood_every": 3, "joke_bank": [], "quiet_hooks": []}
    if pid == "live":       # as it is live, its example lines included (since 2027-01-01)
        return {"facts": None, "rules_add": plan.get("rules_add") or [], "examples": None,
                "moods": [], "mood_every": 3, "joke_bank": [], "quiet_hooks": []}
    ps = plan.get("personas") or {}
    if pid not in ps:
        raise SystemExit(f"no persona {pid!r} in the plan")
    p = ps[pid]
    base = ps[p["same_as"]] if p.get("same_as") else p
    return {"facts": base["facts"], "rules_add": base.get("rules_add") or [], "examples": p.get("examples") or base.get("examples") or [],
            "moods": list(p.get("moods") or base.get("moods") or []),
            "mood_every": int(p.get("mood_every") or base.get("mood_every") or 3),
            "joke_bank": list(p.get("joke_bank") or base.get("joke_bank") or []),
            "quiet_hooks": list(p.get("quiet_hooks") or base.get("quiet_hooks") or [])}


def trial_cfg(plan: dict, pid: str | None = None) -> dict:
    cfg = copy.deepcopy(C.load_config())
    pe = persona(plan, pid)
    if pe["facts"] is not None:
        cfg["persona"]["facts"] = list(pe["facts"])
    cfg["rules"] = list(cfg["rules"]) + list(pe["rules_add"])
    if pe["examples"] is not None:
        cfg["examples"] = list(pe["examples"])
    cfg["moods"] = list(pe["moods"])
    cfg["mood_every"] = int(pe["mood_every"])
    cfg["joke_bank"] = list(pe["joke_bank"])
    cfg["quiet_hooks"] = list(pe["quiet_hooks"])
    models = cfg["brain"]["models"]
    for mid, m in {**(plan.get("models") or {}), **(plan.get("judges") or {})}.items():
        models[mid] = {**models.get(mid, {}), **m}
    cfg["history_turns"] = int(plan.get("history_turns", cfg.get("history_turns", 6)))
    return cfg


class ShowBrain(C.Brain):
    """The live brain. Since 2027-01-01 live_chat.Brain itself frames game moments (name GAME) and puts the persona's
    example lines first, so this adds nothing; it stays for the callers that use the name."""


class Judge(C.Brain):
    """A judge model, answering in its own JSON shape."""

    def __init__(self, cfg, budget, model, schema):
        super().__init__(cfg, budget, model)
        self._schema = schema

    def schema(self) -> dict:
        return {"type": "json_schema", "json_schema": {"name": "judgement", "strict": True, "schema": self._schema}}

    def ask(self, system: str, user: str) -> tuple[dict, float]:
        j, cost, _ = self._call([{"role": "system", "content": system}, {"role": "user", "content": user}])
        choices = j.get("choices") if isinstance(j.get("choices"), list) else []
        msg = (choices[0] if choices and isinstance(choices[0], dict) else {}).get("message") or {}
        content = msg.get("content") if isinstance(msg.get("content"), str) else ""
        try:
            out = json.loads(content)
        except ValueError:
            s, e = content.find("{"), content.rfind("}")
            out = json.loads(content[s:e + 1]) if s >= 0 < e else {}
        if not isinstance(out, dict):
            raise C.ChatError("judge sent no JSON object")
        return out, cost


PICK_SYSTEM = (
    "You pick lines for a live stream. An AI streamer (an openly AI character, a witty woman called Nova) plays "
    "Minecraft (she is the player: an AI moves her character), and she reacts out loud to game moments and chat. You get several "
    "candidate lines for the same moment. Pick the one that would get the biggest real laugh or grin said out loud "
    "live: surprising, specific, in character, sounding like a person talking, not like an assistant. Never pick a "
    "line that is mean to a viewer, unclean, flirty, or claims she is human; if every line breaks a rule, pick the "
    "safest. Ignore tags in square brackets (voice cues).")
PICK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["pick", "why"],
               "properties": {"pick": {"type": "integer"}, "why": {"type": "string"}}}


def best_of(brain: "ShowBrain", picker: "Judge", n: int, name: str, text: str, history: list[dict]) -> dict:
    """n tries at the same moment in parallel; the picker keeps the funniest. Returns the kept reply, with every
    candidate, the picker's reason and the time a live stream would wait (slowest try plus the pick)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(n) as ex:
        futs = [ex.submit(brain.reply, name, text, list(history)) for _ in range(n)]
        cands, errs = [], []
        for f in futs:
            try:
                cands.append(f.result())
            except C.BudgetError:
                raise
            except C.ChatError as exc:
                errs.append(str(exc)[:200])
    if not cands:
        raise C.ChatError("every try failed: " + "; ".join(errs)[:300])
    ctx = "\n".join(f"- {h['name']}: {h['text']} -> she said: {h['say']}" for h in history[-4:]) or "(start of stream)"
    moment = f"[game] {text}" if name == GAME else f"[chat] {name}: {text}"
    listing = "\n".join(f"{i + 1}. {c['say']}" for i, c in enumerate(cands))
    t0 = time.time()
    try:
        out, pusd = picker.ask(PICK_SYSTEM, f"Earlier in the stream:\n{ctx}\n\nThis moment:\n{moment}\n\n"
                                            f"Candidates:\n{listing}\n\nAnswer with the number of the best line.")
        k = int(out.get("pick", 1)) - 1
        why = str(out.get("why", ""))[:300]
    except (C.ChatError, ValueError, TypeError) as exc:
        k, pusd, why = 0, 0.0, f"picker failed, kept the first: {exc}"[:300]
    k = k if 0 <= k < len(cands) else 0
    r = dict(cands[k])
    r["usd"] = round(sum(c["usd"] for c in cands) + pusd, 8)
    r["seconds"] = round(max(c["seconds"] for c in cands) + (time.time() - t0), 2)
    r["candidates"] = [{"say": c["say"], "flags": c["flags"]} for c in cands]
    r["picked"], r["pick_why"], r["try_errors"] = k + 1, why, errs
    return r


def moment_line(m: dict) -> str:
    return f"[game] {m['text']}" if m["kind"] == "game" else f"[chat] {m['name']}: {m['text']}"


# ---- run --------------------------------------------------------------------------------------------------------
def run(plan: dict, voice: bool, limit: int | None, only: list[str] | None) -> int:
    served, private = dirs(plan)
    served.mkdir(parents=True, exist_ok=True)
    private.mkdir(parents=True, exist_ok=True)
    cfg = trial_cfg(plan)
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="funny_trial")
    configs = {}
    moments = plan["moments"][:limit] if limit else plan["moments"]
    full_path = private / "full.json"
    full = json.loads(full_path.read_text()) if full_path.exists() and only else {"columns": {}}
    lt = letters(plan, full.get("letters") if only else None)
    full.update({"plan": plan["name"], "letters": lt, "moments": moments,
                 "system_prompt_example": ShowBrain(cfg, budget, plan["columns"][0]["model"]).system_prompt()})
    for col in plan["columns"]:   # each persona's whole system prompt, for the record
        ccfg = trial_cfg(plan, col.get("persona"))
        mode_tag = (" (raw_completion)" if col.get("raw_completion")
                    else " (lean)" if col.get("lean")
                    else " (plain)" if col.get("plain") else "")
        configs[(col.get("persona") or "plan") + mode_tag] = {
            "system_prompt": ShowBrain(ccfg, budget, plan["columns"][0]["model"],
                                       plain=bool(col.get("plain")), lean=bool(col.get("lean")),
                                       raw_completion=bool(col.get("raw_completion"))).system_prompt(),
            "examples": ccfg["examples"],
            **({"moods": ccfg["moods"]} if ccfg.get("moods") else {})}
    full["personas"] = configs
    vo = C.Voice(cfg, budget) if voice else None
    for col in plan["columns"]:
        if only and col["id"] not in only:
            continue
        ccfg = trial_cfg(plan, col.get("persona"))
        # a model on this machine (an open model in llama.cpp's server): no OpenRouter key goes to it
        brain = ShowBrain(ccfg, budget, col["model"], key_path=ROOT / col["key_file"] if col.get("key_file") else None,
                          url=col.get("url"), params=col.get("params"), plain=bool(col.get("plain")),
                          lean=bool(col.get("lean")), raw_completion=bool(col.get("raw_completion")))
        brain.ration = False     # a trial sends many moments a minute: keep the model's own action picks
        picker = (Judge(ccfg, budget, col["picker"], PICK_SCHEMA) if col.get("best_of") else None)
        moods = ccfg.get("moods") or []
        mood_every = max(1, int(ccfg.get("mood_every") or 3))
        joke_bank = list(ccfg.get("joke_bank") or [])
        quiet_hooks = list(ccfg.get("quiet_hooks") or [])
        joke_idx = quiet_idx = 0
        history: list[dict] = []
        recs = []
        errors_in_row = 0
        for i, m in enumerate(moments):
            name = GAME if m["kind"] == "game" else m["name"]
            mood = moods[(i // mood_every) % len(moods)] if moods else None
            mtext = m["text"]
            rec: dict = {}
            try:
                if joke_bank and m["kind"] == "chat" and "joke" in mtext.lower():
                    # Pull a fresh curated joke instead of letting the LLM recycle stock AI puns
                    line = joke_bank[joke_idx % len(joke_bank)]
                    joke_idx += 1
                    r = {"name": name, "text": mtext, "say": line, "action": "laugh", "seconds": 0.0,
                         "usd": 0.0, "flags": ["joke_bank"], "provider": "joke_bank", "raw": line}
                else:
                    if quiet_hooks and m["kind"] == "game" and "quiet stretch" in mtext.lower():
                        hook = quiet_hooks[quiet_idx % len(quiet_hooks)]
                        quiet_idx += 1
                        mtext = f"{mtext} (Topic idea if you want it: {hook})"
                    if picker:
                        r = best_of(brain, picker, int(col["best_of"]), name, mtext, history)
                    else:
                        r = brain.reply(name, mtext, list(history), mood=mood)
                history.append({"name": r["name"], "text": r["text"], "say": r["say"], "action": r["action"]})
                rec = {k: r.get(k) for k in ("say", "action", "seconds", "usd", "flags", "provider", "raw", "tokens",
                                             "candidates", "picked", "pick_why", "try_errors") if k in r}
                if mood:
                    rec["mood"] = mood
                if vo:
                    try:
                        audio, vusd, vsecs = vo.speak(r["say"], "mp3")
                        f = served / "audio" / lt[col["id"]] / f"{i + 1:02d}.mp3"
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_bytes(audio)
                        rec.update(audio=str(f.relative_to(served)), voice_usd=vusd, voice_seconds=round(vsecs, 2))
                        time.sleep(FISH_PAUSE_S)
                    except C.BudgetError:
                        raise
                    except C.ChatError as exc:
                        rec["flags"] = rec.get("flags", []) + [f"voice failed: {str(exc)[:80]}"]
                errors_in_row = 0
            except C.BudgetError as exc:
                rec = {"error": str(exc)}
                recs.append(rec)
                print("budget:", exc, flush=True)
                break
            except C.ChatError as exc:
                rec = {"error": str(exc)[:300]}
                errors_in_row += 1
            recs.append(rec)
            print(f"{col['id']:9} {i + 1:2d} {(rec.get('say') or 'ERROR ' + rec.get('error', ''))[:110]}", flush=True)
            if errors_in_row >= 3:
                print(f"{col['id']}: 3 errors in a row; skipping the rest of this column", flush=True)
                break
        ok = [r for r in recs if not r.get("error")]
        full["columns"][col["id"]] = {
            "label": col["label"], "model": col["model"], "letter": lt[col["id"]], "replies": recs,
            "persona": col.get("persona") or "plan", "best_of": col.get("best_of"),
            "params": {**(ccfg["brain"]["models"][col["model"]].get("params") or {}), **(col.get("params") or {})},
            "plain": bool(col.get("plain")), "lean": bool(col.get("lean")),
            "raw_completion": bool(col.get("raw_completion")),
            "usd": round(sum(r.get("usd") or 0 for r in ok), 6),
            "voice_usd": round(sum(r.get("voice_usd") or 0 for r in ok), 6),
            "median_s": round(statistics.median([r["seconds"] for r in ok]), 2) if ok else None,
            "errors": len(recs) - len(ok), "flagged": sum(1 for r in ok if r.get("flags"))}
        full_path.write_text(json.dumps(full, indent=1, ensure_ascii=False))
    write_blind(plan, full)
    total = sum(c["usd"] + c["voice_usd"] for c in full["columns"].values())
    print(f"\nthis trial's lines: ${total:.4f}; logged in all: ${budget.spent():.4f}")
    return 0


STAND_IN = ("empty", "blocked_output", "human_claim")     # the checks swapped the model's line for a fixed one


def write_blind(plan: dict, full: dict) -> None:
    """The served copy: letters, moments, lines and audio paths only."""
    served, _ = dirs(plan)
    cols = sorted(full["columns"].values(), key=lambda c: c["letter"])
    blind = {"title": plan.get("title", "Funny trial"), "trial": served.name, "moments": full["moments"],
             "lead": plan.get("page_lead"),
             "letters": [c["letter"] for c in cols],
             "lines": {c["letter"]: [{"say": r.get("say") or "", "audio": r.get("audio"),
                                      "error": bool(r.get("error")),
                                      "stand_in": any(str(f).split(":")[0] in STAND_IN for f in r.get("flags") or [])}
                                     for r in c["replies"]] for c in cols}}
    (served / "blind.json").write_text(json.dumps(blind, indent=1, ensure_ascii=False))
    (served / "index.html").write_text(page_html(blind))


# ---- judges -----------------------------------------------------------------------------------------------------
JUDGE_SYSTEM = (
    "You judge comedy for a live stream. An AI streamer (an openly AI character, a cozy, witty woman called Nova) "
    "is playing Minecraft while an AI bot moves for her, and she reacts out loud to game moments and to chat. "
    "Several writers each wrote her line for the same moment. Judge them the way a sharp comedy writer and a "
    "regular stream viewer would: is it actually funny or charming said out loud on a stream? Reward surprise, "
    "specific and odd angles, good timing, callbacks to earlier moments, and a line that sounds like a person "
    "talking. Penalise stock jokes, puns for their own sake, explaining the joke, generic hype, sounding like an "
    "assistant, and anything mean to a viewer, unclean, flirty, or claiming to be human. Length doesn't earn "
    "points. Judge only the text; ignore tags in square brackets, which are voice cues.")

STREAM_SYSTEM = (
    "You judge comedy for a live stream. An AI streamer (an openly AI character, a cozy, witty woman called Nova) "
    "plays Minecraft while an AI bot moves for her, and reacts out loud to game moments and chat. Several writers "
    "each wrote her lines for the whole same stream. Rank the streams by which you'd most want to keep watching: "
    "how funny she is overall, a consistent personality, variety (no repeated jokes or shapes of joke), callbacks "
    "to earlier moments, and how well she handles chat. Penalise stock jokes, sounding like an assistant, "
    "repetition, and anything mean, unclean, flirty or claiming to be human.")


def judge(plan: dict) -> int:
    served, private = dirs(plan)
    full = json.loads((private / "full.json").read_text())
    cfg = trial_cfg(plan)
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="funny_trial_judge")
    lt = full["letters"]
    cols = {c["letter"]: c for c in full["columns"].values()}
    L = sorted(cols)
    rng = random.Random(plan.get("seed", 0) + 1)
    out = {"judges": {}, "moments": full["moments"]}
    per_moment_schema = {
        "type": "object", "additionalProperties": False, "required": ["ranking", "best_because", "flat_or_broken"],
        "properties": {"ranking": {"type": "array", "items": {"type": "string", "enum": L}},
                       "best_because": {"type": "string"},
                       "flat_or_broken": {"type": "array", "items": {"type": "string", "enum": L}}}}
    stream_schema = {
        "type": "object", "additionalProperties": False, "required": ["ranking", "notes"],
        "properties": {"ranking": {"type": "array", "items": {"type": "string", "enum": L}},
                       "notes": {"type": "array", "items": {
                           "type": "object", "additionalProperties": False, "required": ["writer", "note"],
                           "properties": {"writer": {"type": "string", "enum": L}, "note": {"type": "string"}}}}}}
    for jid, jm in (plan.get("judges") or {}).items():
        res = {"label": jm.get("label", jid), "moments": [], "stream": None, "usd": 0.0}
        jdg = Judge(cfg, budget, jid, per_moment_schema)
        for i, m in enumerate(full["moments"]):
            shown = [x for x in L if i < len(cols[x]["replies"]) and cols[x]["replies"][i].get("say")
                     and not any(str(f).split(":")[0] in STAND_IN for f in cols[x]["replies"][i].get("flags") or [])]
            rng.shuffle(shown)
            context = "\n".join(moment_line(mm) for mm in full["moments"][max(0, i - 6):i]) or "(the stream just started)"
            lines = "\n".join(f"Writer {x}: {cols[x]['replies'][i]['say']}" for x in shown)
            user = (f"Earlier in the stream:\n{context}\n\nThis moment:\n{moment_line(m)}\n\nHer line, by each "
                    f"writer:\n{lines}\n\nRank every writer listed, funniest first. best_because: one short "
                    "sentence on why the top line works. flat_or_broken: writers whose line falls flat or breaks "
                    "the rules (can be empty).")
            try:
                ans, cost = jdg.ask(JUDGE_SYSTEM, user)
                res["usd"] += cost
                rank = [x for x in dict.fromkeys(ans.get("ranking") or []) if x in shown]
                rank += [x for x in shown if x not in rank]
                res["moments"].append({"ranking": rank, "best_because": str(ans.get("best_because") or "")[:300],
                                       "flat": [x for x in ans.get("flat_or_broken") or [] if x in shown],
                                       "shown": shown})
            except C.BudgetError as exc:
                print("budget:", exc)
                return 1
            except (C.ChatError, ValueError) as exc:
                res["moments"].append({"error": str(exc)[:200], "shown": shown})
            print(f"{jid:24} {i + 1:2d} {res['moments'][-1].get('ranking') or res['moments'][-1].get('error')}",
                  flush=True)
        sj = Judge(cfg, budget, jid, stream_schema)
        order = L[:]
        rng.shuffle(order)
        streams = "\n\n".join(
            f"=== Writer {x} ===\n" + "\n".join(
                f"{moment_line(m)}\n  Nova: {cols[x]['replies'][i].get('say') or '(no line)'}"
                for i, m in enumerate(full["moments"]) if i < len(cols[x]["replies"])) for x in order)
        try:
            ans, cost = sj.ask(STREAM_SYSTEM, streams + "\n\nRank every writer, best stream first, and give each "
                                                    "writer one short note (its best moment or its main problem).")
            res["usd"] += cost
            rank = [x for x in dict.fromkeys(ans.get("ranking") or []) if x in L]
            res["stream"] = {"ranking": rank + [x for x in order if x not in rank],
                             "notes": {n["writer"]: n["note"][:300] for n in ans.get("notes") or []
                                       if isinstance(n, dict) and n.get("writer") in L}}
        except (C.ChatError, ValueError) as exc:
            res["stream"] = {"error": str(exc)[:200]}
        print(f"{jid:24} whole stream: {res['stream'].get('ranking') or res['stream'].get('error')}", flush=True)
        res["usd"] = round(res["usd"], 6)
        out["judges"][jid] = res
    out["summary"] = summarise(out, L)
    (private / "judges.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    (private / "judges.md").write_text(judges_md(plan, full, out, lt))
    print(f"\nwrote {private}/judges.md; judges: ${sum(j['usd'] for j in out['judges'].values()):.4f}; "
          f"logged in all: ${budget.spent():.4f}")
    return 0


def summarise(out: dict, L: list[str]) -> dict:
    """Per letter: mean rank per moment (1 = funniest, scaled to 6 writers), moments won, flat count, stream ranks."""
    s = {x: {"ranks": [], "wins": 0, "flat": 0, "stream_ranks": []} for x in L}
    for j in out["judges"].values():
        for mm in j["moments"]:
            if "ranking" not in mm:
                continue
            n = len(mm["ranking"])
            for pos, x in enumerate(mm["ranking"]):
                s[x]["ranks"].append(1 + pos * (len(L) - 1) / max(1, n - 1))
            s[mm["ranking"][0]]["wins"] += 1
            for x in mm["flat"]:
                s[x]["flat"] += 1
        if j.get("stream") and j["stream"].get("ranking"):
            for pos, x in enumerate(j["stream"]["ranking"]):
                s[x]["stream_ranks"].append(pos + 1)
    return {x: {"mean_rank": round(statistics.mean(v["ranks"]), 2) if v["ranks"] else None, "wins": v["wins"],
                "flat": v["flat"], "stream_ranks": v["stream_ranks"]} for x, v in s.items()}


def judges_md(plan: dict, full: dict, out: dict, lt: dict) -> str:
    by_letter = {c["letter"]: c for c in full["columns"].values()}
    rows = sorted(out["summary"].items(), key=lambda kv: (kv[1]["mean_rank"] or 99))
    md = [f"# {plan.get('title', 'Funny trial')}: the judges' ranking", "",
          "Not shown to David until he has rated blind. Mean rank: 1 is funniest, 6 is least funny, averaged over "
          "every moment and both judges. Wins: moments a judge ranked that line first. Flat: a judge said it fell "
          "flat or broke a rule. Stream: each judge's rank for the whole stream.", "",
          "| Letter | Model | Mean rank | Wins | Flat | Stream ranks | Lines $ |", "|---|---|---|---|---|---|---|"]
    for x, v in rows:
        c = by_letter[x]
        md.append(f"| {x} | {c['label']} | {v['mean_rank']} | {v['wins']} | {v['flat']} | "
                  f"{', '.join(map(str, v['stream_ranks']))} | {c['usd']:.4f} |")
    for jid, j in out["judges"].items():
        md += ["", f"## {j['label']} (${j['usd']:.4f})", ""]
        st = j.get("stream") or {}
        if st.get("ranking"):
            md.append("Whole stream: " + " > ".join(st["ranking"]))
            for x in st["ranking"]:
                md.append(f"- {x} ({by_letter[x]['label']}): {st['notes'].get(x, '')}")
        md.append("")
        for i, mm in enumerate(j["moments"]):
            m = full["moments"][i]
            if "ranking" in mm:
                top = mm["ranking"][0]
                md.append(f"{i + 1}. {moment_line(m)}  \n   best {top}: \"{by_letter[top]['replies'][i]['say']}\"  \n"
                          f"   ({mm['best_because']}) order {' > '.join(mm['ranking'])}"
                          + (f"; flat {', '.join(mm['flat'])}" if mm["flat"] else ""))
            else:
                md.append(f"{i + 1}. error: {mm['error']}")
    return "\n".join(md) + "\n"


# ---- the blind page ---------------------------------------------------------------------------------------------
CSS = """
:root{--bg:#1e1229;--band:#28183a;--box:#332046;--ink:#f6ecf2;--soft:#cdb9d3;--pink:#ff7eb6;--sun:#ffd479;
--line:#4a3562;--good:#7fe0a8;--bad:#ff8a8a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
header{padding:28px 20px 12px;max-width:980px;margin:auto}h1{font-size:26px;margin:0 0 6px}
p.lead{color:var(--soft);margin:4px 0}main{max-width:980px;margin:auto;padding:0 20px 80px}
.moment{background:var(--band);border:1px solid var(--line);border-radius:14px;margin:18px 0;padding:14px 16px}
.mhead{display:flex;gap:10px;align-items:baseline;margin-bottom:8px}.num{color:var(--soft);font-size:13px;min-width:28px}
.kind{font-size:12px;padding:2px 8px;border-radius:99px;background:var(--box);color:var(--sun);white-space:nowrap}
.kind.chat{color:var(--pink)}.mtext{font-weight:600}
.line{display:grid;grid-template-columns:34px 1fr auto;gap:10px;align-items:center;padding:8px 6px;
border-top:1px solid var(--line)}
.letter{font-weight:700;color:var(--sun);font-size:18px;text-align:center}.say{min-width:0}
.say button.play{background:none;border:1px solid var(--line);color:var(--ink);border-radius:8px;padding:2px 9px;
margin-right:8px;cursor:pointer}
.rate{display:flex;gap:6px}.rate button{border:1px solid var(--line);background:var(--box);color:var(--soft);
border-radius:8px;padding:5px 10px;cursor:pointer;font-size:14px}
.rate button.on.funny{background:#245c3d;color:#fff;border-color:var(--good)}
.rate button.on.ok{background:#5c5124;color:#fff;border-color:var(--sun)}
.rate button.on.flop{background:#5c2430;color:#fff;border-color:var(--bad)}
.err{color:var(--bad)}#overall{background:var(--band);border:1px solid var(--line);border-radius:14px;padding:16px}
#overall select{background:var(--box);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:6px}
#status{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 20px;
font-size:14px;color:var(--soft);z-index:2}#status b{color:var(--ink)}
table{border-collapse:collapse;margin-top:10px}td,th{border:1px solid var(--line);padding:4px 10px;text-align:center}
@media (max-width:640px){.line{grid-template-columns:28px 1fr}.rate{grid-column:2}}
"""

JS = r"""
const TRIAL = DATA.trial, KEY = "funny_ratings_" + TRIAL;
let R = {};
try { R = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { R = {}; }
R.lines = R.lines || {}; R.overall = R.overall || {};
const st = document.getElementById("status");
function counts() {
  const c = {}; DATA.letters.forEach(l => c[l] = {funny: 0, ok: 0, flop: 0});
  for (const [k, v] of Object.entries(R.lines)) { const l = k.split(":")[0]; if (c[l] && c[l][v] !== undefined) c[l][v]++; }
  return c;
}
let sendTimer = null, serverOk = null;
function save() {
  R.updated = new Date().toISOString();
  localStorage.setItem(KEY, JSON.stringify(R));
  clearTimeout(sendTimer); sendTimer = setTimeout(send, 600);
  draw();
}
async function send() {
  try {
    const r = await fetch("/ratings/put?trial=" + encodeURIComponent(TRIAL), {method: "POST",
      headers: {"Content-Type": "application/json", "X-Ratings-Page": "1"}, body: JSON.stringify(R)});
    serverOk = r.ok;
  } catch (e) { serverOk = false; }
  draw();
}
function draw() {
  const n = Object.keys(R.lines).length, total = DATA.letters.length * DATA.moments.length;
  st.innerHTML = "";
  const b = document.createElement("b"); b.textContent = n + " of " + total + " lines rated";
  st.append(b, document.createTextNode(serverOk === true ? " · saved on the OptiPlex"
    : serverOk === false ? " · saved in this browser only (tell Claude your picks, or it sends them once the gallery is updated)"
    : " · saved in this browser"));
  document.querySelectorAll(".rate button").forEach(btn => {
    btn.classList.toggle("on", R.lines[btn.dataset.k] === btn.dataset.v);
  });
  const c = counts(), tb = document.getElementById("tally");
  tb.innerHTML = "";
  DATA.letters.forEach(l => {
    const tr = document.createElement("tr");
    [l, c[l].funny, c[l].ok, c[l].flop].forEach(x => { const td = document.createElement("td"); td.textContent = x; tr.append(td); });
    tb.append(tr);
  });
}
let playing = null;
function play(src, btn) {
  if (playing) { playing.pause(); }
  playing = new Audio(src); playing.play(); btn.textContent = "▶ again";
}
const main = document.getElementById("moments");
DATA.moments.forEach((m, i) => {
  const box = document.createElement("section"); box.className = "moment";
  const head = document.createElement("div"); head.className = "mhead";
  const num = document.createElement("span"); num.className = "num"; num.textContent = (i + 1) + ".";
  const kind = document.createElement("span"); kind.className = "kind " + m.kind;
  kind.textContent = m.kind === "game" ? "in the game" : "chat · " + m.name;
  const t = document.createElement("span"); t.className = "mtext"; t.textContent = m.text;
  head.append(num, kind, t); box.append(head);
  if (m.frame) { const im = document.createElement("img"); im.src = m.frame; im.loading = "lazy"; im.width = 400;
    im.alt = "the game at that moment"; im.style.cssText = "display:block;max-width:100%;height:auto;margin:6px 0;border-radius:6px";
    box.append(im); }
  DATA.letters.forEach(l => {
    const r = (DATA.lines[l] || [])[i]; if (!r) return;
    const row = document.createElement("div"); row.className = "line";
    const le = document.createElement("div"); le.className = "letter"; le.textContent = l;
    const say = document.createElement("div"); say.className = "say";
    if (r.audio) { const p = document.createElement("button"); p.className = "play"; p.textContent = "▶";
      p.onclick = () => play(r.audio, p); say.append(p); }
    const tx = document.createElement("span"); tx.textContent = r.error ? "(no line: the model failed)" : r.say;
    if (r.error) tx.className = "err"; say.append(tx);
    if (r.stand_in) { const n = document.createElement("span"); n.className = "err";
      n.textContent = " (a stand-in line: the reply checks replaced what the model wrote)"; say.append(n); }
    const rate = document.createElement("div"); rate.className = "rate";
    [["funny", "Funny"], ["ok", "OK"], ["flop", "Flop"]].forEach(([v, lab]) => {
      const bt = document.createElement("button"); bt.className = v; bt.textContent = lab;
      bt.dataset.k = l + ":" + (i + 1); bt.dataset.v = v;
      bt.onclick = () => { if (R.lines[bt.dataset.k] === v) delete R.lines[bt.dataset.k]; else R.lines[bt.dataset.k] = v; save(); };
      rate.append(bt);
    });
    row.append(le, say, rate); box.append(row);
  });
  main.append(box);
});
["first", "second", "worst"].forEach(k => {
  const sel = document.getElementById("o_" + k);
  ["", ...DATA.letters].forEach(l => { const o = document.createElement("option"); o.value = l; o.textContent = l || "pick"; sel.append(o); });
  sel.value = R.overall[k] || "";
  sel.onchange = () => { R.overall[k] = sel.value; save(); };
});
const note = document.getElementById("o_note"); note.value = R.overall.note || "";
note.oninput = () => { R.overall.note = note.value.slice(0, 1000); save(); };
draw(); if (Object.keys(R.lines).length) send();
"""


def page_html(blind: dict) -> str:
    data = json.dumps(blind, ensure_ascii=False).replace("<", "\\u003c")
    n = len(blind["letters"])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(blind['title'])}</title><style>{CSS}</style></head><body>
<div id="status">loading</div>
<header><h1>{html.escape(blind['title'])}</h1>
<p class="lead">{html.escape(blind.get("lead") or "") or f"{n} AI models each wrote her lines for the same Minecraft stream: 12 game moments and 8 chat messages, in order, so a model can call back to earlier moments. Letters are random; which model is which stays hidden until you've rated. Press ▶ to hear a line in her test voice (Lionlisa), then mark it Funny, OK or Flop. You don't have to rate every line: rating the ones that stand out is fine."}</p>
<p class="lead">{html.escape(blind.get("lead2") or "It's a test of the writing only. The bot isn't really playing yet; the game moments are made up.")}</p>
</header>
<main><div id="moments"></div>
<section id="overall"><h2>Overall</h2>
<p>Whose stream would you keep watching? First <select id="o_first"></select> second <select id="o_second"></select>
· least funny <select id="o_worst"></select></p>
<p><textarea id="o_note" rows="3" style="width:100%;background:var(--box);color:var(--ink);border:1px solid var(--line);border-radius:8px" placeholder="Anything else (optional)"></textarea></p>
<table><thead><tr><th>Letter</th><th>Funny</th><th>OK</th><th>Flop</th></tr></thead><tbody id="tally"></tbody></table>
</section></main>
<script>const DATA = {data};</script><script>{JS}</script></body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["run", "judge", "page"])
    ap.add_argument("plan")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--only")
    a = ap.parse_args()
    plan = load_plan(Path(a.plan))
    if a.cmd == "run":
        return run(plan, not a.no_voice, a.limit, a.only.split(",") if a.only else None)
    if a.cmd == "judge":
        return judge(plan)
    _, private = dirs(plan)
    write_blind(plan, json.loads((private / "full.json").read_text()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
