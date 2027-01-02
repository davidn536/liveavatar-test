#!/usr/bin/env python3
"""A blind funny-trial page from a real show run with two brains (`show start ... --pod-brain`, 2027-01-02): for each
game moment, the line that aired and the other brain's line, under random letters, with the game picture. The aired
line keeps the voice clip it aired with; the other is voiced now the same way (Fish, her live voice settings). David
rates them on the usual page (Funny / OK / Flop; saved by the gallery to dev/funny_trials/ratings/); which letter was
which brain is in dev/funny_trials/NAME/full.json (not served) and scripts/funny_reveal.py shows it after.

  python3 -I scripts/round6_from_show.py runs/minecraft_dryrun_DATE [--name round6] [--no-voice]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import funny_trial as F  # noqa: E402
import live_chat as C  # noqa: E402

LABELS = {"pod": "Round 5's winner H: Mistral Nemo 12B + DPO LoRA v2 (David's 869 rating pairs), the snarky prompt "
                 "(round 5's hybrid_snark), lean, on the GPU pod beside her face",
          "openrouter": "Live since 2027-01-02: Mistral Nemo 12B on OpenRouter, her first-person natural persona, lean"}


def short(moment: str) -> str:
    """The moment as she got it, without the background note on her goal and latest decision."""
    return moment.split(" (Background for you", 1)[0].split(" (What you're up to:", 1)[0].strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run", help="a show run folder with lines.jsonl (from show_box.py pull)")
    ap.add_argument("--name", default="round6")
    ap.add_argument("--no-voice", action="store_true", help="don't voice the other brain's lines (a layout check)")
    a = ap.parse_args()
    run = Path(a.run).resolve()
    recs = [json.loads(x) for x in (run / "lines.jsonl").read_text().splitlines() if x.strip()]
    pairs = [r for r in recs if r.get("say") and r.get("source") and (r.get("alt") or {}).get("say")]
    if not pairs:
        raise SystemExit(f"{run}: no moments with both brains' lines (was it run with --pod-brain?)")
    plan = {"name": a.name, "title": f"Funny trial, {a.name.replace('round', 'round ')}: real show moments",
            "seed": 6, "columns": [{"id": "pod"}, {"id": "openrouter"}]}
    served, private = F.dirs(plan)
    if (private / "full.json").exists():
        raise SystemExit(f"{private / 'full.json'} exists: a round's letters never change once made (pick a new --name)")
    (served / "audio").mkdir(parents=True, exist_ok=True)
    (served / "frames").mkdir(exist_ok=True)
    private.mkdir(parents=True, exist_ok=True)
    lt = F.letters(plan)
    cfg = C.load_config()
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="funny_trial")
    voice = None if a.no_voice else C.Voice(cfg, budget)
    moments, cols = [], {k: {"label": LABELS[k], "letter": lt[k], "replies": [], "model": ""} for k in LABELS}
    for i, r in enumerate(pairs, 1):
        m = {"kind": "game", "text": short(r["moment"]), "t": r["t"]}
        if r.get("frame") and (run / r["frame"]).is_file():
            shutil.copy2(run / r["frame"], served / "frames" / f"{i:03d}.jpg")
            m["frame"] = f"frames/{i:03d}.jpg"
        moments.append(m)
        for src, say, flags, model in ((r["source"], r["say"], r.get("flags") or [], None),
                                       (r["alt"]["source"], r["alt"]["say"], r["alt"].get("flags") or [],
                                        r["alt"].get("model"))):
            col = cols[src]
            rep = {"say": say, "flags": flags, "aired": src == r["source"]}
            dest = served / "audio" / f"{col['letter']}_{i:03d}.mp3"
            if src == r["source"] and r.get("audio") and (run / r["audio"]).is_file():
                shutil.copy2(run / r["audio"], dest)          # the clip that aired
                rep["audio"] = f"audio/{dest.name}"
            elif voice:
                audio, usd, _ = voice.speak(say, "mp3")
                dest.write_bytes(audio)
                rep.update(audio=f"audio/{dest.name}", voice_usd=usd)
            col["replies"].append(rep)
            if model:
                col["model"] = model
        print(f"{i:2d} {short(r['moment'])[:60]}")
    full = {"plan": a.name, "from_run": str(run.relative_to(ROOT)), "letters": lt, "moments": moments,
            "columns": cols}
    (private / "full.json").write_text(json.dumps(full, indent=1, ensure_ascii=False))
    (private / "plan.json").write_text(json.dumps(plan, indent=1))
    n = len(moments)
    plan["page_lead"] = (f"{n} real moments from a 10-minute show on {run.name[-15:-5]} (her face on the GPU, the bot "
                         "really playing). At each moment two brains wrote her line at the same time, from the same "
                         "history of what she had said: one aired, the other was kept. Letters are random; which is "
                         "which stays hidden until you've rated. Press ▶ to hear a line in her test voice (Lionlisa), "
                         "then mark it Funny, OK or Flop. Rating only the ones that stand out is fine.")
    F.write_blind(plan, full)
    blind = json.loads((served / "blind.json").read_text())
    blind["lead2"] = ("The picture is what the game camera saw at that moment. Both lines are exactly as they would "
                      "have aired: the same safety checks ran on both.")
    (served / "blind.json").write_text(json.dumps(blind, indent=1, ensure_ascii=False))
    (served / "index.html").write_text(F.page_html(blind))
    spent = sum(x.get("voice_usd") or 0 for c in cols.values() for x in c["replies"])
    print(f"{n} moments, letters {lt}; voicing ${spent:.4f}; page: {served.relative_to(ROOT)}/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
