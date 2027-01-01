#!/usr/bin/env python3
"""A funny trial after David has rated it: every line with its model and his rating.

  python3 -I scripts/funny_reveal.py inputs/funny_trials/round3.json

Reads the key (dev/funny_trials/NAME/full.json) and his ratings (dev/funny_trials/ratings/funny_trial_NAME.json) and
writes runs/funny_trial_NAME_revealed/index.html. Only run it once he has rated: it shows which letter is which. The
page plays the blind page's audio (../funny_trial_NAME/audio/...), so both pages must sit side by side in runs/.
It changes no ratings and makes no calls.
"""
from __future__ import annotations

import html
import json
import string
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POINTS = {"funny": 2, "ok": 1, "flop": 0}
STAND_IN = ("empty", "blocked_output", "human_claim")  # as in funny_trial.py: the checks swapped the line


def model_wrote(raw: str | None) -> str:
    """What the model itself wrote, for a line the checks replaced."""
    raw = (raw or "").strip()
    if not raw:
        return "(nothing)"
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict) and isinstance(obj.get("say"), str):
            return obj["say"].strip() or "(nothing)"
    except ValueError:
        pass
    return raw[:300]


def build(plan_path: Path) -> Path:
    plan = json.loads(plan_path.read_text())
    name = plan["name"]
    if not name or not all(c in string.ascii_lowercase + string.digits + "_" for c in name):
        raise SystemExit("plan name: lowercase letters, digits and _ only")
    full = json.loads((ROOT / "dev" / "funny_trials" / name / "full.json").read_text())
    rpath = ROOT / "dev" / "funny_trials" / "ratings" / f"funny_trial_{name}.json"
    if not rpath.exists():
        raise SystemExit(f"{rpath}: no ratings yet; the key stays sealed until David rates")
    rated = json.loads(rpath.read_text()).get("lines") or {}
    n_moments = len(full["moments"])

    setups = []
    for cid, c in full["columns"].items():
        L = c["letter"]
        cnt = Counter(rated.get(f"{L}:{i}") for i in range(1, n_moments + 1))
        scores = [POINTS[k] for k, n in cnt.items() if k in POINTS for _ in range(n)]
        lines = []
        for i, r in enumerate(c["replies"], 1):
            flags = [str(f).split(":")[0] for f in r.get("flags") or []]
            stand_in = any(f in STAND_IN for f in flags)
            lines.append({"say": r.get("say") or "", "audio": r.get("audio"), "rating": rated.get(f"{L}:{i}"),
                          "error": bool(r.get("error")), "stand_in": stand_in,
                          "wrote": model_wrote(r.get("raw")) if stand_in else None,
                          "words": len((r.get("say") or "").split())})
        setups.append({"id": cid, "letter": L, "label": c.get("label") or cid, "model": c.get("model") or "",
                       "funny": cnt["funny"], "ok": cnt["ok"], "flop": cnt["flop"],
                       "score": round(sum(scores) / len(scores), 2) if scores else None, "lines": lines})
    setups.sort(key=lambda s: (-(s["score"] if s["score"] is not None else -1), s["letter"]))
    for rank, s in enumerate(setups, 1):
        s["rank"] = rank

    data = {"title": f"{plan.get('title', 'Funny trial')}: your ratings, with the models", "trial": name,
            "audio_base": f"../funny_trial_{name}/", "moments": full["moments"], "setups": setups,
            "totals": dict(Counter(rated.values()))}
    out = ROOT / "runs" / f"funny_trial_{name}_revealed"
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(page(data))
    return out / "index.html"


CSS = """
:root{--bg:#1e1229;--band:#28183a;--box:#332046;--ink:#f6ecf2;--soft:#cdb9d3;--pink:#ff7eb6;--sun:#ffd479;
--line:#4a3562;--good:#7fe0a8;--bad:#ff8a8a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
header,main{max-width:1040px;margin:auto;padding:0 20px}header{padding-top:26px}h1{font-size:25px;margin:0 0 6px}
h2{font-size:19px;margin:26px 0 8px}p.lead{color:var(--soft);margin:4px 0}
#bar{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 20px;
display:flex;flex-wrap:wrap;gap:10px;align-items:center;font-size:14px;color:var(--soft)}
#bar select{background:var(--box);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:5px 8px;
max-width:100%}
table.sum{border-collapse:collapse;width:100%;font-size:14px}table.sum td,table.sum th{border-bottom:1px solid var(--line);
padding:5px 8px;text-align:left}table.sum th{color:var(--soft);font-weight:600}table.sum td.n{text-align:right;
font-variant-numeric:tabular-nums}table.sum tr{cursor:pointer}table.sum tr:hover td{background:var(--band)}
table.sum tr.pick td{background:var(--box)}
.moment{background:var(--band);border:1px solid var(--line);border-radius:14px;margin:16px 0;padding:12px 14px}
.mhead{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-bottom:6px}.num{color:var(--soft);font-size:13px}
.kind{font-size:12px;padding:2px 8px;border-radius:99px;background:var(--box);color:var(--sun);white-space:nowrap}
.kind.chat{color:var(--pink)}.mtext{font-weight:600;flex:1 1 300px}.mtally{font-size:13px;color:var(--soft);white-space:nowrap}
.line{display:grid;grid-template-columns:64px 30px 250px 1fr;gap:10px;align-items:start;padding:7px 4px;
border-top:1px solid var(--line)}
.badge{font-size:13px;font-weight:700;border-radius:8px;padding:2px 0;text-align:center;border:1px solid var(--line)}
.badge.funny{background:#245c3d;border-color:var(--good)}.badge.ok{background:#5c5124;border-color:var(--sun)}
.badge.flop{background:#5c2430;border-color:var(--bad)}.badge.none{color:var(--soft)}
.letter{font-weight:700;color:var(--sun);text-align:center}.model{font-size:13px;color:var(--soft)}
.model b{color:var(--ink);font-weight:600}.say button{background:none;border:1px solid var(--line);color:var(--ink);
border-radius:8px;padding:1px 8px;margin-right:8px;cursor:pointer}.note{color:var(--bad);font-size:13px;display:block}
.words{color:var(--soft);font-size:12px;margin-left:6px;white-space:nowrap}
@media (max-width:760px){.line{grid-template-columns:58px 24px 1fr}.say{grid-column:1/-1}}
"""

JS = r"""
const S = DATA.setups, byLetter = {}; S.forEach(s => byLetter[s.letter] = s);
const ORDER = {funny: 0, ok: 1, flop: 2};
const selSetup = document.getElementById("f_setup"), selRate = document.getElementById("f_rate"),
      selSort = document.getElementById("f_sort");
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text; return e; }
[["", "All 21 setups"], ...S.map(s => [s.letter, s.letter + ": " + s.label])].forEach(([v, t]) => {
  const o = el("option", "", t); o.value = v; selSetup.append(o); });
if (S.length !== 21) selSetup.options[0].textContent = "All " + S.length + " setups";
const sum = document.getElementById("sum");
S.forEach(s => {
  const tr = el("tr"); tr.dataset.l = s.letter;
  [[s.rank, "n"], [s.letter, ""], [s.label, ""], [s.model, ""], [s.funny, "n"], [s.ok, "n"], [s.flop, "n"],
   [s.score === null ? "-" : s.score.toFixed(2), "n"]].forEach(([x, c]) => tr.append(el("td", c, String(x))));
  tr.onclick = () => { selSetup.value = selSetup.value === s.letter ? "" : s.letter; draw(); };
  sum.append(tr);
});
let playing = null;
function play(src, btn) { if (playing) playing.pause(); playing = new Audio(src); playing.play(); btn.textContent = "▶ again"; }
const main = document.getElementById("moments");
function draw() {
  const fs = selSetup.value, fr = selRate.value, sort = selSort.value;
  document.querySelectorAll("#sum tr").forEach(tr => tr.classList.toggle("pick", tr.dataset.l === fs));
  main.innerHTML = "";
  let shown = 0;
  DATA.moments.forEach((m, i) => {
    let rows = S.map(s => ({s, r: s.lines[i]})).filter(x => x.r);
    const t = {funny: 0, ok: 0, flop: 0}; rows.forEach(x => { if (t[x.r.rating] !== undefined) t[x.r.rating]++; });
    if (fs) rows = rows.filter(x => x.s.letter === fs);
    if (fr) rows = rows.filter(x => (x.r.rating || "none") === fr);
    if (!rows.length) return;
    if (sort === "rating") rows.sort((a, b) => (ORDER[a.r.rating] ?? 3) - (ORDER[b.r.rating] ?? 3) || a.s.rank - b.s.rank);
    else if (sort === "rank") rows.sort((a, b) => a.s.rank - b.s.rank);
    else rows.sort((a, b) => a.s.letter.localeCompare(b.s.letter));
    const box = el("section", "moment"), head = el("div", "mhead");
    head.append(el("span", "num", (i + 1) + "."),
      el("span", "kind " + m.kind, m.kind === "game" ? "in the game" : "chat · " + m.name),
      el("span", "mtext", m.text),
      el("span", "mtally", t.funny + " funny · " + t.ok + " ok · " + t.flop + " flop"));
    box.append(head);
    rows.forEach(({s, r}) => {
      const row = el("div", "line");
      row.append(el("div", "badge " + (r.rating || "none"), r.rating ? r.rating : "not rated"));
      row.append(el("div", "letter", s.letter));
      const md = el("div", "model"); md.append(el("b", "", s.label)); row.append(md);
      const say = el("div", "say");
      if (r.audio) { const p = el("button", "", "▶"); p.onclick = () => play(DATA.audio_base + r.audio, p); say.append(p); }
      say.append(el("span", "", r.error ? "(no line: the model failed)" : r.say));
      say.append(el("span", "words", r.words + " words"));
      if (r.stand_in) say.append(el("span", "note", "A stand-in: the reply checks replaced what the model wrote, which was: " + r.wrote));
      row.append(say); box.append(row); shown++;
    });
    main.append(box);
  });
  document.getElementById("shown").textContent = shown + " lines shown";
}
[selSetup, selRate, selSort].forEach(s => s.onchange = draw);
draw();
"""


def page(data: dict) -> str:
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    t = data["totals"]
    rated = sum(t.values())
    total = len(data["setups"]) * len(data["moments"])
    title = html.escape(data["title"])
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{CSS}</style></head><body>
<div id="bar"><label>Setup <select id="f_setup"></select></label>
<label>Your rating <select id="f_rate"><option value="">All</option><option value="funny">Funny</option>
<option value="ok">OK</option><option value="flop">Flop</option><option value="none">Not rated</option></select></label>
<label>Order in each moment <select id="f_sort"><option value="rating">Funny first</option>
<option value="rank">By setup rank</option><option value="letter">By letter</option></select></label>
<span id="shown"></span></div>
<header><h1>{title}</h1>
<p class="lead">The same lines as the blind page, now with the setup that wrote each one and your rating. You rated
{rated} of {total} lines: {t.get('funny', 0)} funny, {t.get('ok', 0)} ok, {t.get('flop', 0)} flop. Score: funny 2,
ok 1, flop 0, averaged per setup; with 12 lines a setup, scores within about 0.2 of each other are a tie. Click a
setup in the table to see only its lines. Nothing here changes your ratings.</p>
<p class="lead">"Live persona" is the prompt her live brain uses today; "natural persona + examples" is the new one,
written from your round-2 ratings. Models marked "local" ran on a rented GPU; the rest ran on OpenRouter.</p>
<h2>The setups, by your score</h2>
<table class="sum"><thead><tr><th>#</th><th></th><th>Setup</th><th>Model</th><th>Funny</th><th>OK</th><th>Flop</th>
<th>Score</th></tr></thead><tbody id="sum"></tbody></table>
</header>
<main><h2>Every line</h2><div id="moments"></div></main>
<script>const DATA = {blob};</script><script>{JS}</script></body></html>
"""


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(build(Path(sys.argv[1])))
