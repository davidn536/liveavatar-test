#!/usr/bin/env python3
"""Run the gaming show inside the Beelink box (claudebox), from the OptiPlex, the workshop (code, git, backups).

  python3 -I addons/minecraft/show_box.py push     copy the show's code and settings into the box (/srv/show/app),
                                                   the rules if only the OptiPlex's copy changed, and carry the
                                                   OptiPlex's API spend into the box's ledger
  python3 -I addons/minecraft/show_box.py pull     bring back the box's run pages (for the git record), its API
                                                   spend, the rules if only the box's copy changed, trial ratings
  python3 -I addons/minecraft/show_box.py install  install the box's services and the show command (box/*.service,
                                                   box/show.sh as /usr/local/bin/show)
  python3 -I addons/minecraft/show_box.py pages    copy the show's earlier pages (dry runs, the funny trial) in

Since 2026-12-29 (David: "just transfer the keys over to the beelink", then "let's move into the beelink so we are
only using one machine") the show runs in the box as user show, with the project's OpenRouter and Fish key files in
/home/show (chmod 600; the bot's user mindcraft can't read them). It starts with `sudo show start` there and its
pages are at http://10.0.0.55:8090/, served by the box.

The rules: the box's inputs/safety_rules.json is the one the show uses and the one the Add a rule box on
http://10.0.0.55:8090/safety_rules.html changes. push and pull copy it whichever way it changed since the last sync
(the state is in runs/live_logs/show_box_state.json), and refuse when both copies changed: then merge by hand.

One budget across two machines: each keeps its own ledger and checks the cap against it. push adds a "carried" row
per purpose to the box's ledger for what the OptiPlex spent since the last push, so the box's total (and the bot's
own cap) counts both; pull copies the box's own rows into the OptiPlex's ledger, marked "host": "box". Spending on
both machines at once can pass the cap by what the other spent since the last sync, so sync around runs.
"""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402

BOX = "beelink-box"
APP = "/srv/show/app"
HERE = Path(__file__).resolve().parent
RULES = "inputs/safety_rules.json"
STATE = ROOT / "runs" / "live_logs" / "show_box_state.json"
FILES = [  # only these go to the box: never inputs/uploads (real screenshots) or anything else
    "scripts/live_chat.py", "scripts/funny_trial.py", "scripts/chat_trial.py", "scripts/serve_site.py",
    "scripts/safety_page.py",
    "inputs/live_chat.json", "inputs/funny_trials/round1.json",
    "addons/minecraft/brain_relay.py", "addons/minecraft/bot_brain.json", "addons/minecraft/commentator.py",
    "addons/minecraft/show_pages.py", "addons/minecraft/show_box.py",
    "dev/tests/test_commentator.py", "dev/tests/test_brain_relay.py", "dev/tests/test_show_pages.py",
]
PAGES = ["runs/funny_trial_round1", "runs/minecraft_dryrun_2026-12-29_0223", "runs/minecraft_dryrun_2026-12-29_0226",
         "runs/minecraft_dryrun_2026-12-29_0250"]
UNITS = ["show-relay.service", "show-pages.service", "mindcraft-bot.service", "frame-grabber.service"]
ENABLED = ["show-relay.service", "show-pages.service"]  # the others start only with `show start`

# Runs in the box as user show: adds what the OptiPlex spent since the last push, per purpose, under the ledger lock.
CARRY = r"""
import collections, json, sys, uuid
sys.path.insert(0, "/srv/show/app/scripts")
import live_chat as C
want = json.loads(sys.argv[1])
b = C.Budget(purpose="carried")
with b._locked():
    have = collections.defaultdict(float)
    for e in b.entries():
        if e.get("carried"):
            have[e.get("purpose")] += float(e["usd"])
    added = {}
    for p, tot in sorted(want.items()):
        d = round(tot - have[p], 8)
        if d > 1e-8:
            b._append({"purpose": p, "rid": "carry-" + uuid.uuid4().hex[:8], "usd": d, "service": "carried",
                       "model": "", "carried": True, "note": "spent on the OptiPlex"})
            added[p] = d
print(json.dumps({"added": added, "box_total": b.spent()}))
"""


def ssh(cmd: str, data: bytes | None = None, check: bool = True) -> bytes:
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", BOX, cmd], input=data,
                       capture_output=True, timeout=600)
    if check and r.returncode != 0:
        raise SystemExit(f"box command failed ({r.returncode}): {cmd[:80]}\n{r.stderr.decode(errors='replace')[-400:]}")
    return r.stdout


def sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def sha(b: bytes | None) -> str | None:
    return hashlib.sha256(b).hexdigest() if b else None


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=1) + "\n")


def direction(local: str | None, box: str | None, last: str | None) -> str:
    """Which way the rules file should go, from the two copies' hashes and the hash at the last sync."""
    if local == box:
        return "same"
    if box is None or box == last:
        return "push"   # only the OptiPlex's copy changed (or the box has none)
    if local is None or local == last:
        return "pull"   # only the box's copy changed
    return "conflict"   # both changed since the last sync


def tar_of(paths: list[str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for f in paths:
            tar.add(str(ROOT / f), arcname=f, filter=lambda i: (setattr(i, "uid", 0), setattr(i, "gid", 0),
                                                                 setattr(i, "uname", ""), setattr(i, "gname", ""), i)[-1])
    return buf.getvalue()


def box_rules() -> bytes | None:
    return ssh(f"sudo cat {APP}/{RULES} 2>/dev/null", check=False) or None


def rebuild_rules_page() -> None:
    subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "safety_page.py")], check=True,
                   capture_output=True, timeout=60)


def optiplex_totals() -> dict[str, float]:
    rows = [e for e in C.Budget().entries() if e.get("host") != "box"]
    purposes = {e.get("purpose") for e in rows}
    return {p: C.Budget._total([e for e in rows if e.get("purpose") == p]) for p in purposes if p}


def push() -> int:
    st = load_state()
    local = (ROOT / RULES).read_bytes()
    way = direction(sha(local), sha(box_rules()), st.get("rules_sha"))
    files = FILES + ([RULES] if way == "push" else [])
    ssh(f"sudo -u show tar -x --no-same-owner -C {APP} -f -", tar_of(files))
    print(f"copied {len(files)} files to {BOX}:{APP}")
    if way in ("push", "same"):
        st["rules_sha"] = sha(local)
        if way == "push":
            ssh(f"cd {APP} && sudo -u show python3 -I scripts/safety_page.py >/dev/null")
            print("rules: the OptiPlex's copy went to the box (and its rules page was rebuilt)")
    elif way == "pull":
        print("rules: the box's copy is newer (added there): not overwritten; run pull to bring it here")
    else:
        print("rules: BOTH copies changed since the last sync: nothing overwritten; merge them by hand")
    save_state(st)
    out = json.loads(ssh("sudo -u show python3 -I -c " + sh_quote(CARRY) + " " + sh_quote(json.dumps(optiplex_totals()))))
    print(f"carried into the box's ledger: {out['added'] or 'nothing new'}; the box now counts ${out['box_total']:.4f}")
    return 0 if way != "conflict" else 1


def pull() -> int:
    raw = ssh(f"sudo cat {APP}/runs/live_logs/api_spend.jsonl", check=False).decode()
    box_rows = [json.loads(x) for x in raw.splitlines() if x.strip()]
    b = C.Budget()
    added = 0
    with b._locked():
        seen = {json.dumps({k: v for k, v in e.items() if k != "host"}, sort_keys=True)
                for e in b.entries() if e.get("host") == "box"}
        with b.ledger.open("a") as f:
            for e in box_rows:
                if e.get("carried") or json.dumps(e, sort_keys=True) in seen:
                    continue
                f.write(json.dumps({**e, "host": "box"}, allow_nan=False) + "\n")
                added += 1
    print(f"added {added} rows of the box's API spend to {b.ledger.relative_to(ROOT)}; total now ${b.spent():.4f}")
    names = ssh(f"cd {APP}/runs 2>/dev/null && ls -d minecraft_dryrun_* 2>/dev/null", check=False).decode().split()
    for n in names:
        if not n.replace("_", "").replace("-", "").isalnum():
            continue
        with tarfile.open(fileobj=io.BytesIO(ssh(f"sudo tar -C {APP}/runs -c {n}"))) as tar:
            tar.extractall(ROOT / "runs", filter="data")
    print(f"{len(names)} run pages in runs/ (the box serves them at http://10.0.0.55:8090/)")
    log = ssh(f"sudo cat {APP}/runs/live_logs/bot_brain.jsonl", check=False)
    if log:
        (ROOT / "runs" / "live_logs" / "bot_brain_box.jsonl").write_bytes(log)
    # trial ratings saved on the box's pages
    rt = ssh(f"cd {APP} && [ -d dev/funny_trials/ratings ] && sudo tar -c dev/funny_trials/ratings", check=False)
    if rt:
        with tarfile.open(fileobj=io.BytesIO(rt)) as tar:
            names = [m.name for m in tar.getmembers() if m.isfile()]
            tar.extractall(ROOT, filter="data")
        print(f"ratings: {', '.join(names)}")
    # the rules, whichever way they changed
    st = load_state()
    boxr = box_rules()
    local = (ROOT / RULES).read_bytes()
    way = direction(sha(local), sha(boxr), st.get("rules_sha"))
    if way == "pull" and boxr:
        json.loads(boxr)  # never write a broken file here
        (ROOT / RULES).write_bytes(boxr)
        rebuild_rules_page()
        hist = ssh(f"cd {APP}/runs/live_logs && [ -d safety_rules_history ] && sudo tar -c safety_rules_history", check=False)
        if hist:
            with tarfile.open(fileobj=io.BytesIO(hist)) as tar:
                tar.extractall(ROOT / "runs" / "live_logs", filter="data")
        st["rules_sha"] = sha(boxr)
        print("rules: the box's copy (with rules added there) came to the OptiPlex; its page was rebuilt")
    elif way == "same":
        st["rules_sha"] = sha(local)
    elif way == "push":
        print("rules: the OptiPlex's copy is newer: run push to send it")
    else:
        keep = ROOT / "runs" / "live_logs" / "safety_rules_box_conflict.json"
        keep.write_bytes(boxr or b"")
        print(f"rules: BOTH copies changed since the last sync; the box's is saved as {keep.relative_to(ROOT)}")
    save_state(st)
    return 0 if way != "conflict" else 1


def install() -> int:
    for u in UNITS:
        ssh(f"sudo tee /etc/systemd/system/{u} >/dev/null", (HERE / "box" / u).read_bytes())
    ssh("sudo tee /usr/local/bin/show >/dev/null && sudo chmod 755 /usr/local/bin/show", (HERE / "box" / "show.sh").read_bytes())
    ssh("sudo systemctl daemon-reload && sudo systemctl enable " + " ".join(ENABLED) + " >/dev/null 2>&1 && "
        "sudo systemctl restart " + " ".join(ENABLED))
    print(ssh("systemctl is-active " + " ".join(ENABLED) + " | paste -sd' '", check=False).decode().strip(),
          "(" + ", ".join(ENABLED) + ")")
    return 0


def pages() -> int:
    ssh(f"sudo -u show tar -x --no-same-owner -C {APP} -f -", tar_of(PAGES))
    print(f"copied {len(PAGES)} pages into the box: http://10.0.0.55:8090/")
    return 0


if __name__ == "__main__":
    cmds = {"push": push, "pull": pull, "install": install, "pages": pages}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        print(__doc__.split("\n\n")[0])
        sys.exit(2)
    sys.exit(cmds[sys.argv[1]]())
