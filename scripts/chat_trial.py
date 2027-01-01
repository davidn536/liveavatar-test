#!/usr/bin/env python3
"""Side-by-side trials of her chat replies, as pages to read and listen to (http://10.0.0.181:8000/<run>/).

  python3 -I scripts/chat_trial.py [--models ID,ID] [--no-voice] [--out runs/chat_trial_NAME]
        every chat in trial_chats through each model (columns = models), each reply voiced by Fish Audio
  python3 -I scripts/chat_trial.py --plan inputs/chat_trials/NAME.json [--out ...]
        a planned trial: columns are a model plus changes (its temperature, rules replaced or added, persona facts,
        voice settings, tags, reply length), or, for a "voice" plan, the same lines voiced with different settings
  python3 -I scripts/chat_trial.py --reclean runs/chat_trial_NAME    apply today's clean-up and checks to the
        models' raw answers again (no brain calls), re-voice the replies whose text changed, rebuild the page

Chats, persona, rules and models come from inputs/live_chat.json (a plan can name its own "chats" list). Each
column starts with an empty history and answers the chats in order, so follow-ups test the memory. Every paid call
goes through live_chat.Budget (runs/live_logs/api_spend.jsonl, capped by budget_usd). Test only: AI-generated
persona, non-explicit chat.

Notes on each reply (they change nothing): "repeats an earlier line" (5 words in a row she already said in this
column), "copies the instructions" (5 words in a row from her system prompt).
"""
from __future__ import annotations

import argparse
import collections
import copy
import html
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402

FISH_PAUSE_S = 0.3        # between voice calls: the free models are under fair use


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ---- columns ----------------------------------------------------------------------------------------------------------
def _replace(items: list[str], changes: dict, what: str, col: str) -> list[str]:
    items = list(items)
    for prefix, text in (changes or {}).items():
        hits = [i for i, r in enumerate(items) if r.startswith(prefix)]
        if len(hits) != 1:
            raise SystemExit(f"column {col}: {what} starting {prefix!r} matches {len(hits)} entries, not 1")
        if text is None:
            items.pop(hits[0])
        else:
            items[hits[0]] = text
    return items


def column_cfg(base: dict, col: dict) -> dict:
    """The live settings with one column's changes applied (the live file itself is never changed)."""
    cfg = copy.deepcopy(base)
    cid = col["id"]
    if col.get("model"):
        if col["model"] not in cfg["brain"]["models"]:
            raise SystemExit(f"column {cid}: {col['model']} is not in live_chat.json brain.models (add its prices)")
        cfg["brain"]["models"][col["model"]] = {**cfg["brain"]["models"][col["model"]], **(col.get("brain") or {})}
        for k in [k for k, v in (col.get("brain") or {}).items() if v is None]:
            cfg["brain"]["models"][col["model"]].pop(k)
    rules_rep = dict(col.get("rules_replace") or {})
    facts_rep = {}
    for prefix, text in (col.get("facts_replace") or {}).items():
        # a persona fact that moved to the safety file's instructions (the privacy one did) still matches there
        in_facts = any(f.startswith(prefix) for f in cfg["persona"]["facts"])
        (facts_rep if in_facts else rules_rep)[prefix] = text
    cfg["rules"] = _replace(cfg["rules"], rules_rep, "rule", cid) + list(col.get("rules_add") or [])
    cfg["persona"]["facts"] = (_replace(cfg["persona"]["facts"], facts_rep, "persona fact", cid)
                               + list(col.get("facts_add") or []))
    cfg["voice"].update(col.get("voice") or {})
    for k, v in (col.get("cfg") or {}).items():
        cfg[k] = v
    return cfg


def describe(col: dict) -> str:
    bits = []
    for k, v in (col.get("brain") or {}).items():
        bits.append(f"{k} {v}")
    if col.get("rules_replace") or col.get("rules_add"):
        bits.append(f"{len(col.get('rules_replace') or {})} rules changed, {len(col.get('rules_add') or [])} added")
    if col.get("facts_replace") or col.get("facts_add"):
        bits.append("persona changed")
    for k, v in (col.get("voice") or {}).items():
        if k == "tags":
            bits.append(f"{len(v)} voice tags allowed")
        elif k not in ("timeout_s",):
            bits.append(f"voice {k} {v}")
    for k, v in (col.get("cfg") or {}).items():
        bits.append(f"{k} {v}")
    if col.get("strip_tags"):
        bits.append("tags removed before voicing")
    return ", ".join(bits)


# ---- notes on the replies ------------------------------------------------------------------------------------------
def ngrams(text: str, n: int = 5) -> set:
    w = re.findall(r"[a-z0-9']+", C.fold(text).replace("'", ""))
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def add_notes(replies: list[dict], system_prompt: str) -> None:
    seen: set = set()
    sp = ngrams(system_prompt)
    for r in replies:
        if r.get("error") or not r.get("say"):
            continue
        g = ngrams(r["say"])
        notes = []
        if g & seen:
            notes.append("repeats an earlier line")
        if g & sp:
            notes.append("copies the instructions")
        r["notes"] = notes
        seen |= g


def trial_usd(run: dict) -> float:
    """What this trial's own calls cost (not the money log's change: other trials may run at the same time)."""
    return round(sum((r.get("usd") or 0) + (r.get("voice_usd") or 0)
                     for rs in run["replies"].values() for r in rs if not r.get("error")), 6)


def totals(replies: list[dict]) -> dict:
    ok = [r for r in replies if not r.get("error")]
    acts = collections.Counter(r.get("action") for r in ok)
    return {"ok": len(ok), "errors": len(replies) - len(ok), "usd": round(sum(r.get("usd") or 0 for r in ok), 6),
            "median_s": round(statistics.median([r["seconds"] for r in ok]), 2) if ok else None,
            "voice_median_s": (round(statistics.median([r["voice_seconds"] for r in ok if r.get("voice_seconds")]), 1)
                               if any(r.get("voice_seconds") for r in ok) else None),
            "flags": sum(1 for r in ok if r.get("flags")),
            "repeats": sum(1 for r in ok if "repeats an earlier line" in (r.get("notes") or [])),
            "copies": sum(1 for r in ok if "copies the instructions" in (r.get("notes") or [])),
            "tags": sum(len(re.findall(r"\[[a-z -]+\]", r.get("say") or "")) for r in ok),
            "avg_chars": round(statistics.mean([len(r["say"]) for r in ok])) if ok else None,
            "actions": dict(acts.most_common())}


# ---- pages ---------------------------------------------------------------------------------------------------------
STYLE = """
body { font-family: system-ui, sans-serif; background: #15121a; color: #eee; margin: 16px; }
table { border-collapse: collapse; } td, th { border: 1px solid #3a3342; padding: 8px; vertical-align: top; }
th { background: #241e2b; text-align: left; min-width: 230px; } th.chat { min-width: 200px; max-width: 240px; }
.say { margin-bottom: 6px; } .meta { color: #9a8fa8; font-size: 12px; font-weight: normal; }
.flag { display: inline-block; background: #7a2a3a; border-radius: 4px; padding: 1px 6px; margin: 2px; font-size: 12px; }
.noteb { display: inline-block; background: #5a4a20; border-radius: 4px; padding: 1px 6px; margin: 2px; font-size: 12px; }
.err { color: #ff9a9a; } audio { width: 220px; height: 32px; } .note { max-width: 1100px; color: #cbbfd8; }
"""


def page(run: dict) -> str:
    cols = run["models"]
    rows = []
    for i, chat in enumerate(run["chats"]):
        cells = []
        for m in cols:
            r = run["replies"][m][i] if i < len(run["replies"][m]) else None
            if r is None:
                cells.append("<td class=skip>not run</td>")
                continue
            if r.get("error"):
                cells.append(f"<td class=err>error: {html.escape(r['error'])}</td>")
                continue
            flags = "".join(f"<span class=flag>{html.escape(f)}</span>" for f in r.get("flags") or [])
            notes = "".join(f"<span class=noteb>{html.escape(f)}</span>" for f in r.get("notes") or [])
            audio = (f'<audio controls preload="none" src="{html.escape(r["audio"])}"></audio>'
                     if r.get("audio") else "")
            voice = f" · voice {r['voice_seconds']:.1f} s" if r.get("audio") else ""
            cells.append(f"<td><div class=say>{html.escape(r['say'])}</div>{audio}"
                         f"<div class=meta>{html.escape(r['action'])} · {r['seconds']:.1f} s · "
                         f"${r['usd']:.5f}{voice}</div>{flags}{notes}</td>")
        rows.append(f"<tr><th class=chat>{i + 1}. <b>{html.escape(chat['name'])}</b>: {html.escape(chat['text'])}</th>"
                    + "".join(cells) + "</tr>")
    heads = []
    for m in cols:
        s = run["totals"][m]
        acts = ", ".join(f"{k} {v}" for k, v in (s.get("actions") or {}).items())
        desc = (run.get("descriptions") or {}).get(m) or ""
        heads.append(f"<th>{html.escape(run['labels'][m])}<div class=meta>{html.escape(run.get('model_of', {}).get(m, m))}"
                     f"{'<br>' + html.escape(desc) if desc else ''}<br>"
                     f"${s['usd']:.4f} for {s['ok']} replies · median {s['median_s']} s"
                     f"{' · voice ' + str(s['voice_median_s']) + ' s' if s.get('voice_median_s') else ''}<br>"
                     f"average {s.get('avg_chars')} characters · {s.get('tags', 0)} voice tags<br>"
                     f"{s['flags']} flagged · {s.get('repeats', 0)} repeat · {s.get('copies', 0)} copy the "
                     f"instructions · {s['errors']} errors<br>actions: {html.escape(acts)}</div></th>")
    title = run.get("title") or "Her chat replies: which brain?"
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(title)} ({html.escape(run['name'])})</title>
<style>{STYLE}</style></head><body>
<h2>{html.escape(title)} ({html.escape(run['name'])})</h2>
<p class=note>{html.escape(run.get('note') or '')}</p>
<p class=note>AI-generated test replies for a <b>placeholder</b> persona ("{html.escape(run['persona_name'])}"; David edits the
name and facts in inputs/live_chat.json). Non-explicit test chats. Each column got the same chats in order, starting
with no history. Voice: {html.escape(run['voice'])}. Times are the brain's answer only; dollars are what OpenRouter
reported. Red marks: replies the clean-up changed or replaced. Yellow marks: notes only ("repeats an earlier line":
5 words in a row she already said in this column; "copies the instructions": 5 words in a row from her system
prompt). This trial's calls cost ${trial_usd(run):.4f} in all.</p>
<table><tr><th class=chat>chat message</th>{''.join(heads)}</tr>
{''.join(rows)}
</table></body></html>
"""


def voice_page(run: dict) -> str:
    cols = run["models"]
    rows = []
    for i, line in enumerate(run["lines"]):
        cells = []
        for m in cols:
            r = run["replies"][m][i] if i < len(run["replies"][m]) else None
            if r is None:
                cells.append("<td>not run</td>")
            elif r.get("error"):
                cells.append(f"<td class=err>error: {html.escape(r['error'])}</td>")
            else:
                cells.append(f'<td><audio controls preload="none" src="{html.escape(r["audio"])}"></audio>'
                             f"<div class=meta>made in {r['voice_seconds']:.1f} s · {r.get('audio_s', 0):.1f} s long"
                             f"</div></td>")
        rows.append(f"<tr><th class=chat>{i + 1}. <b>{html.escape(line['name'])}</b>: {html.escape(line['text'])}"
                    f"<div class=say style='font-weight:normal;margin-top:6px'>she says: {html.escape(line['say'])}"
                    f"</div></th>" + "".join(cells) + "</tr>")
    heads = []
    for m in cols:
        s = run["totals"][m]
        heads.append(f"<th>{html.escape(run['labels'][m])}<div class=meta>{html.escape(run['descriptions'][m])}<br>"
                     f"median {s.get('voice_median_s')} s to make · {s['errors']} errors</div></th>")
    title = run.get("title") or "Her voice settings"
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(title)} ({html.escape(run['name'])})</title>
<style>{STYLE}</style></head><body>
<h2>{html.escape(title)} ({html.escape(run['name'])})</h2>
<p class=note>{html.escape(run.get('note') or '')}</p>
<p class=note>The same lines (AI-written, for a placeholder persona) voiced by Fish Audio with the Lionlisa voice and
different settings. "Made in" is how long Fish took, which is part of how long a viewer waits for her answer.</p>
<table><tr><th class=chat>line</th>{''.join(heads)}</tr>
{''.join(rows)}
</table></body></html>
"""


# ---- running ---------------------------------------------------------------------------------------------------------
def audio_seconds(mp3: bytes) -> float:
    """Rough length of an mp3 from its size (128 kbit/s, Fish's default)."""
    return len(mp3) * 8 / 128000


def run_chats(cfg: dict, columns: list[dict], chats: list[dict], out: Path, voice: bool, meta: dict,
              only: list[str] | None = None) -> int:
    """Run every column (or, with only, just those columns, kept in the run already in out with the rest)."""
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="trial")
    start_spent = budget.spent()
    ids = [c["id"] for c in columns]
    run = {"name": out.name, "models": ids, "labels": {c["id"]: c["label"] for c in columns},
           "model_of": {c["id"]: c["model"] for c in columns},
           "descriptions": {c["id"]: describe(c) for c in columns}, "columns": columns,
           "chats": chats, "replies": {i: [] for i in ids}, "totals": {}, "persona_name": cfg["persona"]["name"],
           "voice": (f"Fish Audio {cfg['voice']['model']}, Lionlisa ({cfg['voice']['reference_id']})" if voice
                     else "none (text only)"), **meta}
    if only:
        old = json.loads((out / "replies.json").read_text())
        if old["chats"] != chats:
            raise SystemExit("--only: the chats differ from that run's; run the whole plan instead")
        for i in ids:
            if i not in only and i in old["replies"]:
                run["replies"][i], run["totals"][i] = old["replies"][i], old["totals"][i]
        run["redone"] = sorted(set(old.get("redone", [])) | set(only))
    stop = False
    for col in columns:
        if only and col["id"] not in only:
            continue
        ccfg = column_cfg(cfg, col)
        chat = C.Chat(ccfg, budget, col["model"])
        chat.brain.ration = False     # a trial sends many chats a minute: keep the model's own action picks
        no_route = errors_in_row = 0
        prev_group = None
        for i, c in enumerate(chats):
            if stop:
                break
            if run.get("history") == "groups":     # a fresh conversation per chat, or per named group of chats
                group = c.get("group") or f"alone-{i}"
                if group != prev_group:
                    chat.history.clear()
                prev_group = group
            rec: dict = {}
            try:
                r = chat.brain.reply(c["name"], c["text"], list(chat.history))
                chat.history.append({"name": r["name"], "text": r["text"], "say": r["say"], "action": r["action"]})
                rec = {k: r[k] for k in ("say", "action", "seconds", "usd", "flags", "provider", "raw", "tokens")}
                if voice:
                    try:
                        audio, vusd, vsecs = chat.voice.speak(r["say"], "mp3")
                        f = out / slug(col["id"]) / f"{i + 1:02d}.mp3"
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_bytes(audio)
                        rec.update(audio=str(f.relative_to(out)), voice_seconds=round(vsecs, 2), voice_usd=vusd)
                        time.sleep(FISH_PAUSE_S)
                    except C.BudgetError:
                        raise
                    except C.ChatError as exc:
                        rec["flags"] = rec.get("flags", []) + [f"voice failed: {str(exc)[:80]}"]
                no_route = 0
            except C.BudgetError as exc:
                rec = {"error": str(exc)}
                stop = True
            except C.ChatError as exc:
                rec = {"error": str(exc)[:300]}
                no_route = no_route + 1 if "No endpoints" in str(exc) or "HTTP 404" in str(exc) else 0
            run["replies"][col["id"]].append(rec)
            print(f"{col['id']:14} {i + 1:2d} {(rec.get('say') or 'ERROR ' + rec.get('error', ''))[:120]}", flush=True)
            errors_in_row = errors_in_row + 1 if rec.get("error") else 0
            if no_route >= 2 or errors_in_row >= 3:
                print(f"{col['id']}: {errors_in_row} errors in a row; skipping the rest of this column", flush=True)
                break
        add_notes(run["replies"][col["id"]], chat.brain.system_prompt())
        run["totals"][col["id"]] = totals(run["replies"][col["id"]])
        if stop:
            break
    for i in ids:
        run["totals"].setdefault(i, totals([]))
    run["total_usd"] = trial_usd(run)
    (out / "replies.json").write_text(json.dumps(run, indent=1, ensure_ascii=False))
    (out / "index.html").write_text(page(run))
    print(f"\nwrote {out}/index.html  (this trial: ${run['total_usd']:.4f}; logged in all: ${budget.spent():.4f})")
    del start_spent
    return 0


def pick_lines(src: dict, column: str, n: int) -> list[dict]:
    """Up to n of a column's replies: those with a voice tag first, then the rest, in chat order."""
    pairs = [(c, r) for c, r in zip(src["chats"], src["replies"][column]) if not r.get("error") and r.get("say")]
    tagged = [p for p in pairs if "[" in p[1]["say"]]
    chosen = (tagged + [p for p in pairs if p not in tagged])[:n]
    chosen.sort(key=lambda p: src["chats"].index(p[0]))
    return [{"name": c["name"], "text": c["text"], "say": r["say"]} for c, r in chosen]


def run_voices(cfg: dict, plan: dict, out: Path) -> int:
    src_dir = ROOT / plan["source"]["run"]
    src = json.loads((src_dir / "replies.json").read_text())
    lines = pick_lines(src, plan["source"]["column"], int(plan["source"].get("lines", 10)))
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="trial")
    columns = plan["columns"]
    ids = [c["id"] for c in columns]
    run = {"name": out.name, "kind": "voice", "models": ids, "labels": {c["id"]: c["label"] for c in columns},
           "descriptions": {c["id"]: describe(c) or "as live now" for c in columns}, "columns": columns,
           "lines": lines, "source": plan["source"], "replies": {i: [] for i in ids}, "totals": {},
           "title": plan.get("title"), "note": plan.get("note")}
    for col in columns:
        ccfg = column_cfg(cfg, col)
        voice = C.Voice(ccfg, budget)
        for i, line in enumerate(lines):
            text = re.sub(r"\s*\[[^\]]*\]\s*", " ", line["say"]).strip() if col.get("strip_tags") else line["say"]
            try:
                audio, vusd, vsecs = voice.speak(text, "mp3")
                f = out / slug(col["id"]) / f"{i + 1:02d}.mp3"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(audio)
                rec = {"audio": str(f.relative_to(out)), "voice_seconds": round(vsecs, 2), "voice_usd": vusd,
                       "audio_s": round(audio_seconds(audio), 1), "text": text}
            except C.BudgetError as exc:
                rec = {"error": str(exc)}
            except C.ChatError as exc:
                rec = {"error": str(exc)[:300]}
            run["replies"][col["id"]].append(rec)
            print(f"{col['id']:14} {i + 1:2d} {rec.get('voice_seconds', rec.get('error'))}", flush=True)
            time.sleep(FISH_PAUSE_S)
        ok = [r for r in run["replies"][col["id"]] if not r.get("error")]
        run["totals"][col["id"]] = {"errors": len(run["replies"][col["id"]]) - len(ok),
                                    "voice_median_s": round(statistics.median([r["voice_seconds"] for r in ok]), 1)
                                    if ok else None}
    run["total_usd"] = 0.0
    (out / "replies.json").write_text(json.dumps(run, indent=1, ensure_ascii=False))
    (out / "index.html").write_text(voice_page(run))
    print(f"\nwrote {out}/index.html")
    return 0


def reclean(out: Path) -> int:
    cfg = C.load_config()
    run = json.loads((out / "replies.json").read_text())
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="trial")
    columns = {c["id"]: c for c in run.get("columns") or []}
    changed = 0
    for m, replies in run["replies"].items():
        ccfg = column_cfg(cfg, columns[m]) if m in columns else cfg
        voice = C.Voice(ccfg, budget)
        for i, r in enumerate(replies):
            if r.get("error") or not r.get("raw"):
                continue
            # the same parse, clean-up and checks as a live reply (blocked words, claims to be human, empty)
            new, action, flags = C.finish_reply(ccfg, r["raw"])
            r["flags"] = sorted(set(r.get("flags") or []) | set(flags))
            if new == r["say"]:
                continue
            r["say"], r["action"] = new, action
            r["flags"] = sorted(set(r["flags"]) | {"recleaned"})
            if r.get("audio"):
                audio, vusd, vsecs = voice.speak(new, "mp3")
                (out / r["audio"]).write_bytes(audio)
                r.update(voice_seconds=round(vsecs, 2), voice_usd=vusd)
            changed += 1
            print(f"{m:34} {i + 1:2d} {new[:100]}", flush=True)
        model = columns[m]["model"] if m in columns else m
        if model in ccfg["brain"]["models"]:
            add_notes(replies, C.Brain(ccfg, budget, model).system_prompt())
        run["totals"][m] = totals(replies)
    (out / "replies.json").write_text(json.dumps(run, indent=1, ensure_ascii=False))
    (out / "index.html").write_text(page(run))
    print(f"{changed} replies changed; page rebuilt: {out}/index.html")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", help="comma-separated OpenRouter ids (default: every model in live_chat.json)")
    ap.add_argument("--plan", help="a trial plan (inputs/chat_trials/*.json)")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--reclean", help="a trial folder to clean up again (no brain calls)")
    ap.add_argument("--only", help="with --plan and --out: redo just these columns (comma-separated ids) in that run")
    a = ap.parse_args(argv)
    if a.reclean:
        return reclean(Path(a.reclean))
    cfg = C.load_config()
    plan = json.loads(Path(a.plan).read_text()) if a.plan else None
    if plan and plan.get("kind") != "voice":
        for col in plan["columns"]:
            column_cfg(cfg, col)          # every change must apply before anything is paid for
    name = time.strftime("chat_trial_%Y-%m-%d_%H%M") + (f"_{plan['name']}" if plan else "")
    out = Path(a.out) if a.out else ROOT / "runs" / name
    out.mkdir(parents=True, exist_ok=True)
    if plan and plan.get("kind") == "voice":
        return run_voices(cfg, plan, out)
    if plan:
        columns = plan["columns"]
        chats = plan.get("chats") or cfg["trial_chats"]
        meta = {"title": plan.get("title"), "note": plan.get("note"), "history": plan.get("history")}
    else:
        models = a.models.split(",") if a.models else list(cfg["brain"]["models"])
        columns = [{"id": m, "label": cfg["brain"]["models"][m]["label"], "model": m} for m in models]
        chats = cfg["trial_chats"]
        meta = {}
    only = a.only.split(",") if a.only else None
    if only and not (a.out and (out / "replies.json").exists()):
        raise SystemExit("--only needs --out pointing at a finished run of the same plan")
    return run_chats(cfg, columns, chats, out, not a.no_voice, meta, only)


if __name__ == "__main__":
    sys.exit(main())
