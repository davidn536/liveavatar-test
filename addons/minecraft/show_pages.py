#!/usr/bin/env python3
"""The gaming show's pages, served from the Beelink box: http://10.0.0.55:8090/ on the home network.

  python3 -I addons/minecraft/show_pages.py [--listen 127.0.0.1] [--port 8090] [--public 10.0.0.55:8090]

Runs as show-pages.service (user show, /srv/show/app). It is the gallery server (scripts/serve_site.py) with the
uploads switched off, so this box serves what the show needs with nothing from the OptiPlex:
  /                   what is running, the API spend, the bot's view (live while it plays), every run's page
  /frame.jpg          the bot's latest view (/srv/show/frames/latest.jpg), if under 15 s old
  /minecraft_dryrun_DATE/   a run's timeline (her lines, voice, what the bot saw)
  /safety_rules.html  the rules, with the "Add a rule" box: since 2026-12-29 the main copy of
                      inputs/safety_rules.json is this box's (addons/minecraft/show_box.py pull brings it back)
  /funny_trial_round1/      the funny trial, whose ratings save here (dev/funny_trials/ratings/)
  /live/              her face bench's live page, forwarded to scripts/live_relay.py on 127.0.0.1:8001 while it runs
                      (sudo show face ...), as the gallery does; recordings land in runs/live_DATE_TIME/
Posts need the exact host:port (--public) and their page's header, as in serve_site.py.
"""
from __future__ import annotations

import argparse
import functools
import html
import json
import subprocess
import sys
import time
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402
import serve_site as S  # noqa: E402

FRAME = Path("/srv/show/frames/latest.jpg")
UNITS = ["minecraft", "show-relay", "mindcraft-bot", "frame-grabber", "show-run", "xvfb-bot", "face-relay", "face-model"]
PLAIN = {"minecraft": "Minecraft server", "show-relay": "the bot's AI relay", "mindcraft-bot": "the bot",
         "frame-grabber": "the bot's view", "show-run": "her commentary", "xvfb-bot": "virtual display",
         "face-relay": "her face bench (live page)", "face-model": "the stand-in face model (rehearsals)"}


def unit_states() -> dict[str, str]:
    try:
        r = subprocess.run(["systemctl", "is-active", *[u + ".service" for u in UNITS]], capture_output=True,
                           text=True, timeout=5)
        states = r.stdout.split()
    except (OSError, subprocess.SubprocessError):
        states = []
    return {u: (states[i] if i < len(states) else "unknown") for i, u in enumerate(UNITS)}


def runs(root: Path) -> list[dict]:
    out = []
    for d in sorted(root.glob("minecraft_dryrun_*"), reverse=True):
        lines = d / "lines.jsonl"
        n, usd = 0, 0.0
        if lines.exists():
            for raw in lines.read_text().splitlines():
                try:
                    e = json.loads(raw)
                except ValueError:
                    continue
                if e.get("say"):
                    n += 1
                    usd += float(e.get("usd") or 0)
        out.append({"name": d.name, "lines": n, "usd": usd, "page": (d / "index.html").exists()})
    return out


def home_page(root: Path) -> str:
    st = unit_states()
    playing = st.get("mindcraft-bot") == "active"
    try:
        b = C.Budget()
        rows = b.entries()
        spent = f"${b.spent():.4f} spent of the project's API cap; the bot ${C.Budget._total([e for e in rows if e.get('purpose') == 'bot']):.4f} of its own $1"
    except (C.BudgetError, OSError, ValueError) as exc:
        spent = f"the ledger can't be read: {exc}"
    rows_html = "".join(
        f"<tr><td><a href='/{html.escape(r['name'])}/'>{html.escape(r['name'].replace('minecraft_dryrun_', ''))}</a></td>"
        f"<td>{r['lines']}</td><td>${r['usd']:.4f}</td></tr>" if r["page"] else
        f"<tr><td>{html.escape(r['name'].replace('minecraft_dryrun_', ''))} (still running)</td><td>{r['lines']}</td>"
        f"<td>${r['usd']:.4f}</td></tr>" for r in runs(root))
    states = "".join(f"<li class={'on' if s == 'active' else 'off'}><b>{html.escape(PLAIN[u])}</b> "
                     f"<code>{html.escape(u)}</code>: {html.escape(s)}</li>" for u, s in st.items())
    recs = "".join(f"<li><a href='/{html.escape(d.name)}/'>{html.escape(d.name)}</a></li>"
                   for d in sorted(root.glob("live_2*"), reverse=True) if d.is_dir())
    trials = "".join(f"<li><a href='/{html.escape(d.name)}/'>{html.escape(d.name)}</a></li>"
                     for d in sorted(root.glob("funny_trial_*")) if (d / "index.html").exists())
    view = ("<p><img id=view src='/frame.jpg' width=640 height=410 alt=\"the bot's view\"></p>"
            "<script>setInterval(()=>{document.getElementById('view').src='/frame.jpg?'+Date.now()},1000)</script>"
            if playing else "<p class=note>The bot isn't playing, so there's no live view.</p>")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Gaming show (Beelink)</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:900px;margin:2em auto;padding:0 1em;color:#222}}
h1{{font-size:1.5em}} li.on b{{color:#1a7f37}} li.off{{color:#777}} table{{border-collapse:collapse}}
td,th{{padding:.2em .8em;border-bottom:1px solid #ddd;text-align:left}} .note{{color:#666}} code{{font-size:.85em}}
img{{max-width:100%;height:auto;border:1px solid #ccc}}</style></head><body>
<h1>The gaming show, on the Beelink</h1>
<p class=note>An AI streamer test: the bot plays Minecraft in a private world and she commentates. Nothing is
streamed. Everything here runs in the Beelink box. Updated {time.strftime('%H:%M:%S')} (refresh to update).</p>
<h2>Running now</h2><ul>{states}</ul>
<p>{html.escape(spent)}</p>
<h2>What the bot sees</h2>{view}
<h2>Runs</h2><table><tr><th>run</th><th>her lines</th><th>her brain</th></tr>{rows_html or '<tr><td>none yet</td></tr>'}</table>
<h2>Her face</h2><p><a href="/live/">The live page</a> (while the face bench runs: <code>sudo show face pod
root@IP PORT</code> for a GPU session, or <code>sudo show face fake</code> to rehearse without one).</p>
<ul>{recs or '<li>no recordings here yet</li>'}</ul>
<h2>Also here</h2><ul><li><a href="/safety_rules.html">The rules</a> (with the Add a rule box)</li>
<li><a href="/prompt_ratings.html">Prompt ratings</a></li>{trials}
<li><a href="/temps/">CPU temperatures</a> (the Beelink's log, every 10 s)</li>
<li><a href="http://10.0.0.55:8081/">MindServer</a> (the bot's own page)</li></ul>
<p class=note>Start or stop a run in the box: <code>sudo show start 20 --goal "build a small house"</code>,
<code>sudo show stop</code>, <code>sudo show status</code>.</p>
</body></html>"""


class ShowHandler(S.Handler):
    dests = {}  # no uploads here
    frame = FRAME

    def do_GET(self):
        self.ranges_ok = False
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/upload"):
            return self.send_error(404)
        if path in ("/", "/index.html"):
            data = home_page(Path(self.directory)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(data)
        if path == "/frame.jpg":
            try:
                fresh = time.time() - self.frame.stat().st_mtime < 15
                data = self.frame.read_bytes() if fresh else b""
            except OSError:
                data = b""
            if not data.startswith(b"\xff\xd8\xff"):
                return self.send_error(404, "no fresh view")
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(data)
        return super().do_GET()

    def do_HEAD(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/upload"):
            return self.send_error(404)
        return super().do_HEAD()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path not in ("/rules/add", "/ratings/put") and not path.startswith("/live/"):
            return self.send_json(404, {"error": "not found"}, close=True)
        return super().do_POST()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--listen", default="127.0.0.1", help="the Beelink's proxy reaches the box on 127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--public", default="10.0.0.55:8090", help="the host:port the browser uses (posts must match)")
    ap.add_argument("--runs", default=str(ROOT / "runs"))
    ap.add_argument("--rules-file", default=str(S.RULES_FILE))
    ap.add_argument("--ratings-dir", default=str(S.RATINGS_DIR))
    ap.add_argument("--frame", default=str(FRAME), help="the bot's latest view (a test copy: another file)")
    a = ap.parse_args()
    ShowHandler.frame = Path(a.frame)
    ShowHandler.allowed_host = a.public
    ShowHandler.rules_file = Path(a.rules_file).resolve()
    ShowHandler.ratings_dir = Path(a.ratings_dir).resolve()
    Path(a.runs).mkdir(parents=True, exist_ok=True)
    handler = functools.partial(ShowHandler, directory=str(Path(a.runs).resolve()))
    with ThreadingHTTPServer((a.listen, a.port), handler) as server:
        print(f"show pages on {a.listen}:{a.port}, for http://{a.public}/", flush=True)
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
