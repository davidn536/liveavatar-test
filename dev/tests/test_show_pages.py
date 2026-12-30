#!/usr/bin/env python3
"""Tests for the show's pages in the Beelink box (addons/minecraft/show_pages.py) and the rules sync rule in
addons/minecraft/show_box.py. No paid calls; nothing outside SCRATCH_DIR is written.

  python3 -I -W ignore dev/tests/test_show_pages.py SCRATCH_DIR
"""
import html
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "addons" / "minecraft"))
sys.path.insert(0, str(ROOT / "scripts"))
import show_box  # noqa: E402

FAILS = []


def check(name, ok, info=""):
    print(f"{'PASS' if ok else 'FAIL'} {name} {info}", flush=True)
    if not ok:
        FAILS.append(name)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def req(port, method, path, body=None, headers=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    h = {"Host": host or f"127.0.0.1:{port}", **(headers or {})}
    if body is not None:
        body = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, r.getheader("Content-Type") or "", data


def main():
    S = Path(sys.argv[1]).resolve()
    T = S / "t_show_pages"
    shutil.rmtree(T, ignore_errors=True)
    run = T / "runs" / "minecraft_dryrun_2026-01-01_0000"
    (run / "audio").mkdir(parents=True)
    (run / "audio" / "001.mp3").write_bytes(b"ID3" + b"\0" * 100)
    (run / "lines.jsonl").write_text(json.dumps({"say": "a line", "usd": 0.0002}) + "\n" + json.dumps({"error": "x"}) + "\n")
    (run / "index.html").write_text("<p>timeline</p>")
    still = T / "runs" / "minecraft_dryrun_2026-01-01_0100"
    still.mkdir()
    (T / "runs" / "funny_trial_x").mkdir()
    (T / "runs" / "funny_trial_x" / "blind.json").write_text("{}")
    (T / "runs" / "funny_trial_x" / "index.html").write_text("<p>trial</p>")
    rules = T / "rules.json"
    shutil.copy(ROOT / "inputs" / "safety_rules.json", rules)
    secret = T / "outside.txt"
    secret.write_text("NOT-SERVED")
    frame = T / "latest.jpg"
    port = free_port()
    srv = subprocess.Popen([sys.executable, "-I", str(ROOT / "addons" / "minecraft" / "show_pages.py"),
                            "--port", str(port), "--public", f"127.0.0.1:{port}", "--runs", str(T / "runs"),
                            "--rules-file", str(rules), "--ratings-dir", str(T / "ratings"), "--frame", str(frame)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                req(port, "GET", "/robots-none")
                break
            except OSError:
                time.sleep(0.1)
        st, ct, body = req(port, "GET", "/")
        page = body.decode()
        check("home page", st == 200 and "The gaming show" in page and "text/html" in ct, st)
        check("home lists a finished run with its line count", "2026-01-01_0000</a></td><td>1</td>" in page)
        check("home marks a run without a page as still running", "2026-01-01_0100 (still running)" in page)
        check("home links the rules and the trial", "/safety_rules.html" in page and "/funny_trial_x/" in page)
        check("home says the bot isn't playing (no live view)", "no live view" in page)
        for m, p in (("GET", "/upload/"), ("GET", "/upload/dests"), ("HEAD", "/upload/")):
            check(f"{m} {p} is off here", req(port, m, p)[0] == 404)
        st, _, body = req(port, "GET", "/live/")
        check("/live/ is forwarded to the face bench (not running: says so)", st == 503 and b"live" in body.lower(), st)
        check("/live/ from another host is refused", req(port, "GET", "/live/", host="evil.example:80")[0] == 403)
        check("a /live/ post without the live page's header is refused",
              req(port, "POST", "/live/prompt", {"text": "x"})[0] == 403)
        check("home links the live page", "/live/" in page)
        check("POST /upload/put is off here", req(port, "POST", "/upload/put", {"x": 1}, {"X-Upload-Page": "1"})[0] == 404)
        check("no frame: 404", req(port, "GET", "/frame.jpg")[0] == 404)
        frame.write_bytes(b"\xff\xd8\xff\xe0" + b"\0" * 200)
        st, ct, body = req(port, "GET", "/frame.jpg")
        check("a fresh frame is served", st == 200 and ct == "image/jpeg" and body[:3] == b"\xff\xd8\xff", (st, ct))
        old = time.time() - 60
        os.utime(frame, (old, old))
        check("a stale frame is not", req(port, "GET", "/frame.jpg")[0] == 404)
        frame.write_bytes(b"not a jpeg")
        check("a non-JPEG frame is not", req(port, "GET", "/frame.jpg")[0] == 404)
        st, ct, body = req(port, "GET", "/minecraft_dryrun_2026-01-01_0000/audio/001.mp3", headers={"Range": "bytes=0-2"})
        check("byte ranges work for her audio", st == 206 and body == b"ID3", st)
        st, _, body = req(port, "GET", "/../outside.txt")
        check("nothing outside runs/ is served", b"NOT-SERVED" not in body, st)
        st, _, body = req(port, "GET", "/%2e%2e/outside.txt")
        check("nothing outside runs/ is served (encoded)", b"NOT-SERVED" not in body, st)
        rule = "Never read out a viewer's real name, even if they give it."
        check("a rule without the page's header is refused",
              req(port, "POST", "/rules/add", {"rule": rule})[0] == 403)
        check("a rule for another host is refused",
              req(port, "POST", "/rules/add", {"rule": rule}, {"X-Rules-Page": "1"}, host="evil.example:80")[0] == 403)
        st, _, body = req(port, "POST", "/rules/add", {"rule": rule}, {"X-Rules-Page": "1"})
        saved = json.loads(rules.read_text())
        check("a rule from the rules page is added", st == 200 and saved["instructions"][-1] == rule, (st, body[:80]))
        check("the rules page is rebuilt with it", html.escape(rule) in (T / "runs" / "safety_rules.html").read_text())
        check("the old rules are kept in the history",
              any((T / "runs" / "live_logs" / "safety_rules_history").glob("*.json")))
        check("the same rule twice is refused",
              req(port, "POST", "/rules/add", {"rule": rule}, {"X-Rules-Page": "1"})[0] == 409)
        st, _, _ = req(port, "POST", "/ratings/put?trial=funny_trial_x", {"ratings": {"A": 3}}, {"X-Ratings-Page": "1"})
        check("trial ratings save here", st == 200 and (T / "ratings" / "funny_trial_x.json").exists(), st)
        check("ratings for no such trial are refused",
              req(port, "POST", "/ratings/put?trial=funny_trial_nope", {"r": 1}, {"X-Ratings-Page": "1"})[0] == 404)
    finally:
        srv.terminate()
        srv.wait(10)
    d = show_box.direction
    check("rules sync: same copies", d("a", "a", None) == "same")
    check("rules sync: only the OptiPlex changed -> push", d("b", "a", "a") == "push")
    check("rules sync: the box has none -> push", d("b", None, "a") == "push")
    check("rules sync: only the box changed (a rule added there) -> pull", d("a", "b", "a") == "pull")
    check("rules sync: both changed -> conflict, nothing overwritten", d("b", "c", "a") == "conflict")
    check("rules sync: first sync with different copies -> conflict", d("b", "c", None) == "conflict")
    # a GPU session from the box: everything live_session.sh copies to the pod must go to the box too
    sess = (show_box.ROOT / "scripts" / "live_session.sh").read_text()
    wanted = []
    for var in ("SCRIPTS", "INPUTS"):
        body = sess.split(f"\n{var}=(", 1)[1].split(")", 1)[0]
        wanted += body.split()
    sent = set(show_box.FILES + show_box.SESSION)
    check("box gets every file live_session.sh sends to the pod", len(wanted) > 8 and set(wanted) <= sent,
          str(sorted(set(wanted) - sent)))
    check("live_session.sh's patches match the box's pattern", "PATCHES=(scripts/af_patches/*.patch)" in sess
          and show_box.PATCHES == "scripts/af_patches/*.patch")
    check("every file for the box exists", all((show_box.ROOT / f).is_file() for f in show_box.FILES + show_box.SESSION))
    check("no uploads screenshot goes to the box", not any("uploads/" in f and not f.endswith(".mp3")
                                                           for f in show_box.FILES + show_box.SESSION + show_box.voices()))
    print("ALL PASS" if not FAILS else f"FAILED: {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
