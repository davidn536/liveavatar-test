#!/usr/bin/env python3
"""Tests for the "Add a rule" box and trial ratings (scripts/serve_site.py /rules/add and /ratings/put) and for the
chat code following rule edits (live_chat.Chat.refresh). No paid calls; nothing outside SCRATCH_DIR is written.

  python3 -I -W ignore dev/tests/test_rules_box.py SCRATCH_DIR
"""
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402

FAILS = []


def check(name, ok, info=""):
    print(f"{name}: {'PASS' if ok else 'FAIL'} {info}", flush=True)
    if not ok:
        FAILS.append(name)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def post(port, path, body, header):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST",
                                 headers={"Content-Type": "application/json", **header})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main():
    S = Path(sys.argv[1]).resolve()
    if S.exists():
        shutil.rmtree(S / "t_rules", ignore_errors=True)
    T = S / "t_rules"
    (T / "runs" / "funny_trial_x").mkdir(parents=True)
    (T / "runs" / "funny_trial_x" / "blind.json").write_text("{}")
    (T / "up").mkdir()
    rules = T / "rules.json"
    shutil.copy(ROOT / "inputs" / "safety_rules.json", rules)
    port = free_port()
    srv = subprocess.Popen([sys.executable, "-I", str(ROOT / "scripts" / "serve_site.py"), "--host", "127.0.0.1",
                            "--port", str(port), "--runs", str(T / "runs"), "--dest", f"t={T / 'up'}",
                            "--rules-file", str(rules), "--ratings-dir", str(T / "ratings")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        H = {"Host": f"127.0.0.1:{port}", "X-Rules-Page": "1"}
        n0 = len(json.loads(rules.read_text())["instructions"])
        st, j = post(port, "/rules/add", {"rule": "Never talk about other streamers by name."}, H)
        d = json.loads(rules.read_text())
        check("1a a rule is added", st == 200 and len(d["instructions"]) == n0 + 1
              and d["instructions"][-1] == "Never talk about other streamers by name.", j)
        check("1b it is logged with a time", d["instructions_added"][-1]["rule"] == d["instructions"][-1])
        check("1c the old file is kept", len(list((T / "runs" / "live_logs" / "safety_rules_history").iterdir())) == 1)
        page = (T / "runs" / "safety_rules.html").read_text()
        check("1d the page is rebuilt and marks it", "added on this page" in page and "Add a rule" in page)
        check("1e the file still loads", C.load_config(C.CONFIG, rules)["rules"][-1] == d["instructions"][-1])
        check("2a a repeat is refused", post(port, "/rules/add", {"rule": d["instructions"][-1]}, H)[0] == 409)
        check("2b too short is refused", post(port, "/rules/add", {"rule": "no"}, H)[0] == 400)
        check("2c control characters are refused", post(port, "/rules/add", {"rule": "a bell \u0007 in here ok"}, H)[0] == 400)
        check("2d no page header: 403", post(port, "/rules/add", {"rule": "Long enough rule text."},
                                             {"Host": H["Host"]})[0] == 403)
        check("2e another host: 403", post(port, "/rules/add", {"rule": "Long enough rule text."},
                                           {"Host": "evil.example", "X-Rules-Page": "1"})[0] == 403)
        check("2f too big: 413", post(port, "/rules/add", b"{" + b" " * 5000 + b"}", H)[0] == 413)
        check("2g not JSON: 400", post(port, "/rules/add", b"rule=hello", H)[0] == 400)
        bad = json.loads(rules.read_text())
        bad["reply_checks"]["human_claim_patterns"].append("(unclosed")
        rules.write_text(json.dumps(bad, indent=2))
        before = rules.read_bytes()
        st, _ = post(port, "/rules/add", {"rule": "A rule that would be fine on its own."}, H)
        check("3a a file that won't load: nothing changes", st == 500 and rules.read_bytes() == before)
        check("3b no temp files left", not list(T.glob(".*.new")) and not list((T / "runs").glob(".*.new")))
        R = {"Host": H["Host"], "X-Ratings-Page": "1"}
        st, _ = post(port, "/ratings/put?trial=funny_trial_x", {"lines": {"A:1": "funny"}}, R)
        saved = json.loads((T / "ratings" / "funny_trial_x.json").read_text())
        check("4a ratings are saved", st == 200 and saved["lines"] == {"A:1": "funny"} and "saved" in saved)
        check("4b an unknown trial: 404", post(port, "/ratings/put?trial=funny_trial_nope", {}, R)[0] == 404)
        check("4c a path in the name: 404", post(port, "/ratings/put?trial=../x", {}, R)[0] == 404)
        check("4d no header: 403", post(port, "/ratings/put?trial=funny_trial_x", {}, {"Host": H["Host"]})[0] == 403)
    finally:
        srv.terminate()
        srv.wait(10)

    rules2 = T / "rules2.json"
    shutil.copy(ROOT / "inputs" / "safety_rules.json", rules2)
    lc = json.loads((ROOT / "inputs" / "live_chat.json").read_text())
    lc["safety_file"] = str(rules2)
    (T / "live_chat.json").write_text(json.dumps(lc))
    cfg = C.load_config(T / "live_chat.json")
    ch = C.Chat(cfg, C.Budget(T / "ledger.jsonl", 0.01), config_path=T / "live_chat.json")
    check("5a nothing changed: no reload", ch.refresh() is None)
    d = json.loads(rules2.read_text())
    d["instructions"].append("Test rule: always mention tea.")
    rules2.write_text(json.dumps(d, indent=2))
    note = ch.refresh()
    check("5b an added rule is in her next prompt", "always mention tea" in ch.brain.system_prompt(), note)
    d["money"] = "broken"
    rules2.write_text(json.dumps(d, indent=2))
    note = ch.refresh()
    check("5c a broken file keeps the rules in use", note and note.startswith("kept")
          and "always mention tea" in ch.brain.system_prompt(), note)
    check("5d it doesn't retry until the next edit", ch.refresh() is None)
    print("ALL PASS" if not FAILS else f"FAILED: {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
