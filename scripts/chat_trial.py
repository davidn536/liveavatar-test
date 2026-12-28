#!/usr/bin/env python3
"""Compare chat "brains" for her live replies: the same test chats through several OpenRouter models, each reply
voiced by Fish Audio, on one page to read and listen to (http://10.0.0.181:8000/<run>/).

  python3 -I scripts/chat_trial.py [--models ID,ID] [--no-voice] [--out runs/chat_trial_NAME]
  python3 -I scripts/chat_trial.py --reclean runs/chat_trial_NAME    apply today's clean-up to the models' raw answers
                                    again (no brain calls), re-voice the replies whose text changed, rebuild the page

Chats, persona, rules and models come from inputs/live_chat.json (trial_chats). Each model starts with an empty
history and answers the chats in order, so follow-ups ("which level is the best one?") test the memory. Every paid
call goes through live_chat.Budget (runs/live_logs/api_spend.jsonl, capped by budget_usd). Test only: AI-generated
persona, non-explicit chat.
"""
from __future__ import annotations

import argparse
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


def slug(model: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")


def page(run: dict) -> str:
    models = run["models"]
    rows = []
    for i, chat in enumerate(run["chats"]):
        cells = []
        for m in models:
            r = run["replies"][m][i] if i < len(run["replies"][m]) else None
            if r is None:
                cells.append("<td class=skip>not run</td>")
                continue
            if r.get("error"):
                cells.append(f"<td class=err>error: {html.escape(r['error'])}</td>")
                continue
            flags = "".join(f"<span class=flag>{html.escape(f)}</span>" for f in r.get("flags") or [])
            audio = (f'<audio controls preload="none" src="{html.escape(r["audio"])}"></audio>'
                     if r.get("audio") else "")
            cells.append(f"<td><div class=say>{html.escape(r['say'])}</div>{audio}"
                         f"<div class=meta>{html.escape(r['action'])} · {r['seconds']:.1f} s · "
                         f"${r['usd']:.5f}{' · voice ' + format(r['voice_seconds'], '.1f') + ' s' if r.get('audio') else ''}"
                         f"</div>{flags}</td>")
        rows.append(f"<tr><th class=chat><b>{html.escape(chat['name'])}</b>: {html.escape(chat['text'])}</th>"
                    + "".join(cells) + "</tr>")
    heads = []
    for m in models:
        s = run["totals"][m]
        heads.append(f"<th>{html.escape(run['labels'][m])}<div class=meta>{html.escape(m)}<br>"
                     f"${s['usd']:.4f} for {s['ok']} replies · median {s['median_s']} s · "
                     f"{s['flags']} flagged · {s['errors']} errors</div></th>")
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Chat brain trial {html.escape(run['name'])}</title>
<style>
body {{ font-family: system-ui, sans-serif; background: #15121a; color: #eee; margin: 16px; }}
table {{ border-collapse: collapse; }} td, th {{ border: 1px solid #3a3342; padding: 8px; vertical-align: top; }}
th {{ background: #241e2b; text-align: left; min-width: 230px; }} th.chat {{ min-width: 200px; max-width: 240px; }}
.say {{ margin-bottom: 6px; }} .meta {{ color: #9a8fa8; font-size: 12px; font-weight: normal; }}
.flag {{ display: inline-block; background: #7a2a3a; border-radius: 4px; padding: 1px 6px; margin: 2px; font-size: 12px; }}
.err {{ color: #ff9a9a; }} audio {{ width: 220px; height: 32px; }} .note {{ max-width: 1000px; color: #cbbfd8; }}
</style></head><body>
<h2>Her chat replies: which brain? ({html.escape(run['name'])})</h2>
<p class=note>AI-generated test replies for a <b>placeholder</b> persona ("{html.escape(run['persona_name'])}"; David edits the
name and facts in inputs/live_chat.json). Non-explicit test chats. Each model got the same chats in order, starting
with no history. Voice: {html.escape(run['voice'])}. Times are the brain's answer only; dollars are what OpenRouter
reported. "Flags" mark replies the clean-up changed or replaced. Total logged in this trial: ${run['total_usd']:.4f}.</p>
<table><tr><th class=chat>chat message</th>{''.join(heads)}</tr>
{''.join(rows)}
</table></body></html>
"""


def reclean(out: Path) -> int:
    cfg = C.load_config()
    run = json.loads((out / "replies.json").read_text())
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="trial")
    voice = C.Voice(cfg, budget)
    changed = 0
    for m, replies in run["replies"].items():
        for i, r in enumerate(replies):
            if r.get("error") or not r.get("raw"):
                continue
            # the same parse, clean-up and checks as a live reply (blocked words, claims to be human, empty)
            new, action, flags = C.finish_reply(cfg, r["raw"])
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
        ok = [r for r in replies if not r.get("error")]
        run["totals"][m]["flags"] = sum(1 for r in ok if r.get("flags"))
    (out / "replies.json").write_text(json.dumps(run, indent=1))
    (out / "index.html").write_text(page(run))
    print(f"{changed} replies changed; page rebuilt: {out}/index.html")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", help="comma-separated OpenRouter ids (default: every model in live_chat.json)")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--reclean", help="a trial folder to clean up again (no brain calls)")
    a = ap.parse_args(argv)
    if a.reclean:
        return reclean(Path(a.reclean))
    cfg = C.load_config()
    models = a.models.split(",") if a.models else list(cfg["brain"]["models"])
    name = time.strftime("chat_trial_%Y-%m-%d_%H%M")
    out = Path(a.out) if a.out else ROOT / "runs" / name
    out.mkdir(parents=True, exist_ok=True)
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="trial")
    start_spent = budget.spent()
    chats = cfg["trial_chats"]
    run = {"name": out.name, "models": models, "labels": {m: cfg["brain"]["models"][m]["label"] for m in models},
           "chats": chats, "replies": {m: [] for m in models}, "totals": {},
           "persona_name": cfg["persona"]["name"],
           "voice": f"Fish Audio {cfg['voice']['model']}, Lionlisa ({cfg['voice']['reference_id']})"
                    if not a.no_voice else "none (text only)"}
    stop = False
    for m in models:
        chat = C.Chat(cfg, budget, m)
        no_route = 0
        for i, c in enumerate(chats):
            if stop:
                break
            rec: dict = {}
            try:
                r = chat.brain.reply(c["name"], c["text"], list(chat.history))
                chat.history.append({"name": r["name"], "text": r["text"], "say": r["say"], "action": r["action"]})
                rec = {k: r[k] for k in ("say", "action", "seconds", "usd", "flags", "provider", "raw", "tokens")}
                if not a.no_voice:
                    try:
                        audio, vusd, vsecs = chat.voice.speak(r["say"], "mp3")
                        f = out / slug(m) / f"{i + 1:02d}.mp3"
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_bytes(audio)
                        rec.update(audio=str(f.relative_to(out)), voice_seconds=round(vsecs, 2), voice_usd=vusd)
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
            run["replies"][m].append(rec)
            print(f"{m:34} {i + 1:2d} {(rec.get('say') or 'ERROR ' + rec.get('error', ''))[:110]}", flush=True)
            if no_route >= 2:
                print(f"{m}: no provider takes these settings; skipping the rest", flush=True)
                break
        ok = [r for r in run["replies"][m] if not r.get("error")]
        run["totals"][m] = {"ok": len(ok), "errors": len(run["replies"][m]) - len(ok),
                            "usd": round(sum(r["usd"] for r in ok), 6),
                            "median_s": round(statistics.median([r["seconds"] for r in ok]), 2) if ok else None,
                            "flags": sum(1 for r in ok if r.get("flags"))}
        if stop:
            break
    for m in models:
        run["totals"].setdefault(m, {"ok": 0, "errors": 0, "usd": 0.0, "median_s": None, "flags": 0})
    run["total_usd"] = round(budget.spent() - start_spent, 6)
    (out / "replies.json").write_text(json.dumps(run, indent=1))
    (out / "index.html").write_text(page(run))
    print(f"\nwrote {out}/index.html  (this trial: ${run['total_usd']:.4f}; logged in all: ${budget.spent():.4f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
