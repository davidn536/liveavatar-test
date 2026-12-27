#!/usr/bin/env python3
"""Prompt ratings: David's verdict on each prompt she is given (David asked for these on 2026-12-26).

  good        the prompt works on the model
  acceptable  it doesn't always work, or doesn't quite do what it should, but still looks natural
  bad         it doesn't work at all

The live bench page (live_relay.py) has the three buttons beside each prompt she has just shown, and saves every
click at once. prompt_ratings.json (in the project folder) holds the ratings, one entry per rating, and is the only
copy that counts. After every change this also writes two copies to read:
  prompt_ratings.md            in the project folder
  runs/prompt_ratings.html     in the gallery, http://10.0.0.181:8000/prompt_ratings.html

  python3 -I scripts/prompt_ratings.py            rewrite the .md and .html from the .json
  python3 -I scripts/prompt_ratings.py --seed     add David's earlier verdicts (Sessions 8 and 9); safe to repeat

Ratings of the same prompt are grouped: the same words, ignoring case, spacing and a final full stop, and whether
they were the whole prompt or went into her usual scene. A prompt's overall rating is its most common one; a tie goes
to the latest. Ratings made with the stand-in model (live_af.py --fake) are saved but left out of the summary.
Standard library only.
"""
from __future__ import annotations

import argparse
import collections
import html
import json
import os
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JSON_PATH = ROOT / "prompt_ratings.json"
MD_PATH = ROOT / "prompt_ratings.md"
HTML_PATH = ROOT / "runs" / "prompt_ratings.html"
LIB_PATH = ROOT / "inputs" / "s8_prompts.json"
LEVELS = ("good", "acceptable", "bad")
MEANING = {
    "good": "the prompt works on the model",
    "acceptable": "it doesn't always work, or doesn't quite do what it should, but still looks natural",
    "bad": "it doesn't work at all",
}
KIND_NAMES = {"calm": "calm (her resting prompt)", "mannerism": "idle mannerism", "user": "typed prompt"}
ABOUT = ("David's ratings of prompts, one entry per rating (newest last). Written by scripts/prompt_ratings.py; "
         "read prompt_ratings.md or http://10.0.0.181:8000/prompt_ratings.html. AI-generated test video, "
         "non-explicit prompts only.")


def now_utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def prompt_key(text: str, full: bool = False) -> str:
    """Which ratings count as the same prompt."""
    words = " ".join(str(text).lower().split()).rstrip(".!? ")
    return ("whole prompt: " if full else "") + words


def counts_of(recs: list[dict]) -> dict:
    c = collections.Counter(r["rating"] for r in recs)
    return {lv: c.get(lv, 0) for lv in LEVELS}


def overall(recs: list[dict]) -> str:
    """The most common rating; a tie goes to the latest of the tied ones."""
    c = counts_of(recs)
    top = max(c.values())
    tied = {lv for lv, n in c.items() if n == top}
    for r in sorted(recs, key=lambda r: r.get("rated_at", ""), reverse=True):
        if r["rating"] in tied:
            return r["rating"]
    return "bad"


def groups(data: dict, include_fake: bool = False) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for r in data.get("ratings", []):
        if r.get("mode") == "fake" and not include_fake:
            continue
        out[prompt_key(r.get("text", ""), bool(r.get("full")))].append(r)
    return out


def counts_by_prompt(data: dict) -> dict[str, dict]:
    return {k: counts_of(v) for k, v in groups(data).items()}


def default_paths(path: Path) -> tuple[Path, Path | None]:
    """The .md and .html written beside a ratings file: the usual places for the real one, else next to it."""
    path = Path(path)
    if path.resolve() == JSON_PATH.resolve():
        return MD_PATH, HTML_PATH
    return path.with_suffix(".md"), path.with_suffix(".html")


class Store:
    """The ratings file. Every change rewrites it whole (written to a temporary file, then renamed over it, so a
    crash never leaves half a file), then rewrites the .md and .html."""

    def __init__(self, path: Path | str = JSON_PATH, md: Path | None = None, html_path: Path | None = None):
        self.path = Path(path)
        dmd, dhtml = default_paths(self.path)
        self.md = Path(md) if md else dmd
        self.html = Path(html_path) if html_path else dhtml
        self.lock = threading.Lock()
        self.render_error: str | None = None

    def load(self) -> dict:
        if not self.path.exists():
            return {"about": ABOUT, "ratings": [], "earlier_notes": []}
        try:
            data = json.loads(self.path.read_text())
        except json.JSONDecodeError as exc:
            raise ValueError(f"{self.path} is damaged ({exc}); it was left as it is") from None
        if not isinstance(data, dict) or not isinstance(data.get("ratings"), list):
            raise ValueError(f"{self.path} is not a prompt ratings file")
        return data

    def _save(self, data: dict) -> None:
        tmp = self.path.with_name("." + self.path.name + ".tmp")
        with open(tmp, "w") as f:
            f.write(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        self.render(data)

    def rate(self, rec: dict) -> dict:
        """Save one rating (rating "none" clears it). A rating with the same aired_id as an earlier one replaces it
        (a second click on the same showing changes the verdict instead of counting twice). Returns that prompt's
        counts afterwards."""
        if rec.get("rating") not in (*LEVELS, "none"):
            raise ValueError(f"rating must be one of {', '.join(LEVELS)}")
        if not str(rec.get("text", "")).strip():
            raise ValueError("this prompt has no text to rate")
        with self.lock:
            data = self.load()
            aid = rec.get("aired_id")
            if aid:
                data["ratings"] = [r for r in data["ratings"] if r.get("aired_id") != aid]
            if rec["rating"] != "none":
                data["ratings"].append(rec)
            self._save(data)
            key = prompt_key(rec.get("text", ""), bool(rec.get("full")))
            return counts_of(groups(data).get(key, []))

    def counts(self) -> dict[str, dict]:
        with self.lock:
            return counts_by_prompt(self.load())

    def render(self, data: dict | None = None) -> None:
        data = self.load() if data is None else data
        self.render_error = None
        try:
            self.md.write_text(render_md(data))
            if self.html and self.html.parent.is_dir():
                self.html.write_text(render_html(data))
        except OSError as exc:      # the .json is already saved; the copies to read can be rebuilt later
            self.render_error = f"could not write the readable copies: {exc}"


# ---- the readable copies --------------------------------------------------------------------------------------------
def _rows(data: dict) -> list[dict]:
    rows = []
    for key, recs in groups(data).items():
        recs = sorted(recs, key=lambda r: r.get("rated_at", ""))
        last = recs[-1]
        rows.append({"key": key, "name": last.get("name") or last.get("text", ""), "kind": last.get("kind"),
                     "text": last.get("text", ""), "full": bool(last.get("full")), "overall": overall(recs),
                     "counts": counts_of(recs), "n": len(recs), "last": last.get("rated_at", ""),
                     "notes": [r["note"] for r in recs if r.get("note")]})
    order = {lv: i for i, lv in enumerate(LEVELS)}
    return sorted(rows, key=lambda r: (order[r["overall"]], -r["n"], r["name"].lower()))


def _count_text(c: dict) -> str:
    return ", ".join(f"{n} {lv}" for lv, n in c.items() if n) or "-"


def _where(r: dict) -> str:
    if r.get("source") != "live bench":
        return r.get("source") or ""
    bits = [f"live, session {r.get('session')} at {_clock(r.get('at_s'))}"]
    if r.get("seed") is not None:
        bits.append(f"seed {r['seed']}")
    if r.get("seconds"):
        bits.append(f"{r['seconds']} s")
    rec = r.get("recording")
    if rec:
        bits.append(f"in recording {rec['name']} at {_clock(rec.get('at_s'))}")
    return ", ".join(bits)


def _clock(s) -> str:
    if s is None:
        return "?"
    m, sec = divmod(float(s), 60)
    return f"{int(m)}:{sec:04.1f}"


def _md_cell(text: str) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def render_md(data: dict) -> str:
    rows = _rows(data)
    fake = sum(1 for r in data.get("ratings", []) if r.get("mode") == "fake")
    out = ["# Prompt ratings", "",
           "AI-generated test video (invented persona); prompts are non-explicit. Written by "
           "`scripts/prompt_ratings.py` from `prompt_ratings.json`; don't edit this copy, it is rewritten after every "
           "rating. In the browser: http://10.0.0.181:8000/prompt_ratings.html", "",
           *[f"- **{lv.capitalize()}**: {MEANING[lv]}" for lv in LEVELS],
           "- **Overall** is a prompt's most common rating; a tie goes to the latest. Ratings from the stand-in model "
           "are left out" + (f" ({fake} of them)" if fake else "") + ".", ""]
    for lv in LEVELS:
        sel = [r for r in rows if r["overall"] == lv]
        out += [f"## {lv.capitalize()} ({len(sel)})", ""]
        if not sel:
            out += ["None yet.", ""]
            continue
        out += ["| Prompt | Kind | Ratings | Last rated | Words given to the model |", "|---|---|---|---|---|"]
        for r in sel:
            kind = KIND_NAMES.get(r["kind"], r["kind"] or "") + (", whole prompt" if r["full"] else "")
            name = r["name"] + "".join(f" ({n})" for n in r["notes"][-1:])
            out.append(f"| {_md_cell(name)} | {kind} | {_count_text(r['counts'])} | {r['last'][:10]} | "
                       f"{_md_cell(r['text'])} |")
        out.append("")
    notes = data.get("earlier_notes") or []
    if notes:
        out += ["## Dropped earlier, without a rating", ""] + [f"- {_md_cell(n)}" for n in notes] + [""]
    recs = [r for r in data.get("ratings", []) if r.get("mode") != "fake"]
    out += ["## Every rating, newest first", ""]
    if recs:
        out += ["| Rated (UTC) | Rating | Prompt | Where |", "|---|---|---|---|"]
        for r in sorted(recs, key=lambda r: r.get("rated_at", ""), reverse=True):
            out.append(f"| {r.get('rated_at', '').replace('T', ' ').rstrip('Z')} | {r['rating']} | "
                       f"{_md_cell(r.get('name') or r.get('text', ''))} | {_md_cell(_where(r))} |")
    else:
        out.append("None yet.")
    return "\n".join(out) + "\n"


def render_html(data: dict) -> str:
    e = html.escape
    rows = _rows(data)
    fake = sum(1 for r in data.get("ratings", []) if r.get("mode") == "fake")
    colour = {"good": "#2a7a4a", "acceptable": "#a07a20", "bad": "#a03030"}
    parts = []
    for lv in LEVELS:
        sel = [r for r in rows if r["overall"] == lv]
        parts.append(f'<h2><span class="tag" style="background:{colour[lv]}">{lv.capitalize()}</span> '
                     f'{len(sel)} prompt{"s" if len(sel) != 1 else ""} <span class="small">: {e(MEANING[lv])}</span></h2>')
        if not sel:
            parts.append('<p class="small">None yet.</p>')
            continue
        parts.append('<table><tr><th>Prompt</th><th>Kind</th><th>Ratings</th><th>Last rated</th>'
                     '<th>Words given to the model</th></tr>')
        for r in sel:
            kind = KIND_NAMES.get(r["kind"], r["kind"] or "") + (", whole prompt" if r["full"] else "")
            note = f'<div class="small">{e(r["notes"][-1])}</div>' if r["notes"] else ""
            parts.append(f'<tr><td>{e(r["name"])}{note}</td><td>{e(kind)}</td><td>{e(_count_text(r["counts"]))}</td>'
                         f'<td>{e(r["last"][:10])}</td><td class="small">{e(r["text"])}</td></tr>')
        parts.append("</table>")
    notes = data.get("earlier_notes") or []
    if notes:
        parts.append("<h2>Dropped earlier, without a rating</h2><ul>"
                     + "".join(f"<li>{e(n)}</li>" for n in notes) + "</ul>")
    recs = sorted((r for r in data.get("ratings", []) if r.get("mode") != "fake"),
                  key=lambda r: r.get("rated_at", ""), reverse=True)
    parts.append("<h2>Every rating, newest first</h2>")
    if recs:
        parts.append("<table><tr><th>Rated (UTC)</th><th>Rating</th><th>Prompt</th><th>Where</th></tr>")
        for r in recs:
            parts.append(f'<tr><td>{e(r.get("rated_at", "").replace("T", " ").rstrip("Z"))}</td>'
                         f'<td><span class="tag" style="background:{colour[r["rating"]]}">{e(r["rating"])}</span></td>'
                         f'<td>{e(r.get("name") or r.get("text", ""))}</td><td class="small">{e(_where(r))}</td></tr>')
        parts.append("</table>")
    else:
        parts.append('<p class="small">None yet.</p>')
    fake_note = f" Ratings from the stand-in model are left out ({fake} of them)." if fake else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Prompt ratings (AI-generated test video)</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body {{ font-family: system-ui, sans-serif; margin: 1.5rem; background: #15131a; color: #eee; }}
h1 {{ font-size: 1.4rem; }} h2 {{ font-size: 1.1rem; margin-top: 1.6rem; }} a {{ color: #9cf; }}
.label {{ color: #f9a; font-size: .9rem; }} .small {{ color: #aaa; font-size: .85rem; font-weight: normal; }}
table {{ border-collapse: collapse; width: 100%; max-width: 1400px; }}
th, td {{ text-align: left; vertical-align: top; padding: .35rem .6rem; border-bottom: 1px solid #333; }}
th {{ color: #8cf; font-size: .85rem; }}
.tag {{ display: inline-block; padding: .05rem .5rem; border-radius: 4px; color: #fff; font-size: .85rem; }}
</style></head><body>
<h1>Prompt ratings <span class="label">(AI-generated test video: invented persona; prompts are non-explicit)</span></h1>
<p><a href="/">gallery</a> · <a href="/live/">live test bench</a> (rate her prompts there, while the GPU is on)</p>
<p class="small">Each prompt's overall rating is its most common one; a tie goes to the latest. The same words count as
the same prompt, whatever the case, spacing or final full stop.{fake_note} Written by scripts/prompt_ratings.py after
every rating; the ratings themselves are in prompt_ratings.json in the project folder. Refresh to see new ones.</p>
{"".join(parts)}
</body></html>
"""


# ---- David's earlier verdicts (before the buttons) ------------------------------------------------------------------
# Claude's reading of David's words in results.md ("David's verdict on Session 8", "David's verdict on s9_idle_loop").
SEEDS = [
    ("calm", "good", "2026-12-23", 'Session 8, i1 (calm only): "quite natural"'),
    ("glance_chat_v2", "good", "2026-12-23", 'eyes down to chat: "responds well" (s9_idle_loop), the clearest one'),
    ("hair_touch", "good", "2026-12-23", '"works great" (s9_idle_loop)'),
    ("hair_tuck", "acceptable", "2026-12-23", '"OK, keep" (s9_idle_loop); Claude read "OK" as acceptable'),
    ("head_tilt", "acceptable", "2026-12-23", "works only some of the time, but looks good when it does "
                                              "(s9_idle_loop); the smile responds well"),
    ("look_aside_v2", "acceptable", "2026-12-23", "works only some of the time, but looks good when it does "
                                                  "(s9_idle_loop)"),
    ("chin_on_hand", "bad", "2026-12-23", 'didn\'t work in i3 (Session 8); off limits anyway: no face touching'),
    ("necklace", "bad", "2026-12-23", "failed in the 5-minute idle (Session 8)"),
]
EARLIER_NOTES = [
    "Lip bite, slow nod, twisting a strand of hair: dropped by David after Session 8 (2026-12-23). The lip bite "
    "and the small laugh never showed: her mouth follows the audio, so they need a sound in the track.",
    "Hair twirl: came out as a hair brush (kept after Session 8), then taken out of the loop after s9_idle_loop "
    "(2026-12-23; its start was too quick, a fast hand move); hair touch replaced it.",
    "Sigh, touching her body: doubtful (David, Session 8).",
    "Chin on hand and any other face touching: off limits for now (David, 2026-12-23).",
]


def seed(store: Store) -> int:
    lib = json.loads(LIB_PATH.read_text())
    n = 0
    for key, rating, day, note in SEEDS:
        a = lib["actions"][key]
        rec = {"aired_id": f"earlier-{key}", "rating": rating, "rated_at": f"{day}T00:00:00Z",
               "source": "earlier verdict (David's words, Claude's reading)", "kind": "calm" if key == "calm"
               else "mannerism", "key": key, "name": a["label"].removeprefix("v2: "), "text": a["text"],
               "full": False, "seconds": None, "mode": "real", "note": note}
        store.rate(rec)
        n += 1
    with store.lock:
        data = store.load()
        data["earlier_notes"] = list(EARLIER_NOTES)
        store._save(data)
    return n


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seed", action="store_true", help="add David's earlier verdicts (replaces them if already there)")
    p.add_argument("--file", default=str(JSON_PATH), help="the ratings file (default: prompt_ratings.json)")
    a = p.parse_args()
    store = Store(a.file)
    if a.seed:
        print(f"added {seed(store)} earlier verdicts")
    else:
        store.render()
    if store.render_error:
        print(store.render_error)
        return 1
    print(f"wrote {store.md}" + (f" and {store.html}" if store.html and store.html.parent.is_dir() else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
