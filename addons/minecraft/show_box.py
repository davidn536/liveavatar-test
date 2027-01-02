#!/usr/bin/env python3
"""Run the gaming show inside the Beelink box (claudebox), from the OptiPlex, the workshop (code, git, backups).

  python3 -I addons/minecraft/show_box.py push     copy the show's code and settings into the box (/srv/show/app),
                                                   the rules if only the OptiPlex's copy changed, and carry the
                                                   OptiPlex's API spend into the box's ledger
  python3 -I addons/minecraft/show_box.py pull     bring back the box's run pages (for the git record), its API
                                                   spend, the rules and prompt ratings if only the box's copies
                                                   changed, trial ratings
  python3 -I addons/minecraft/show_box.py install  install the box's services and the show command (box/*.service,
                                                   box/show.sh as /usr/local/bin/show) and the game camera's
                                                   scripts and screen config (box/camera/)
  python3 -I addons/minecraft/show_box.py pages    copy the show's earlier pages (dry runs, the funny trial) in

Since 2026-12-29 (David: "just transfer the keys over to the beelink", then "let's move into the beelink so we are
only using one machine") the show runs in the box as user show, with the project's OpenRouter and Fish key files in
/home/show (chmod 600; the bot's user mindcraft can't read them). It starts with `sudo show start` there and its
pages are at http://10.0.0.55:8090/, served by the box.

Her face bench (scripts/live_relay.py and the rest, `sudo show face ...`) runs in the box too, with its live page at
http://10.0.0.55:8090/live/, David's Fish clips (mp3 only) and recordings in the box's runs/live_DATE_TIME/. Since
2026-12-30 (David: "copy our existing key") a GPU session runs from the box as well: the RunPod SSH key is in
/home/show/.ssh, and push sends what scripts/live_session.sh copies to the pod (SESSION, the patches). pull brings
the box's recordings and bench logs back to runs/box/ (settings, captions and logs for git; the videos stay in the
box, watched at http://10.0.0.55:8090/).

Two files change on both machines (TWO_WAY): the rules (the box's is the one the show uses and the one the Add a
rule box on http://10.0.0.55:8090/safety_rules.html changes) and prompt_ratings.json (the live page's rating
buttons). push and pull copy each whichever way it changed since the last sync (the state is in
runs/live_logs/show_box_state.json), and refuse when both copies changed: then merge by hand.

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
# Files changed on both machines (the Add a rule box; the live page's prompt ratings): each goes whichever way it
# changed since the last sync, then its page is rebuilt with this command (run from the project folder).
TWO_WAY = {RULES: ["scripts/safety_page.py"], "prompt_ratings.json": ["scripts/prompt_ratings.py"]}
STATE = ROOT / "runs" / "live_logs" / "show_box_state.json"
FILES = [  # only these go to the box: never the screenshots in inputs/uploads (VOICES below takes only mp3 clips)
    "scripts/live_chat.py", "scripts/funny_trial.py", "scripts/persona_data.py", "scripts/persona_lora_train.py",
    "scripts/persona_lora_pod.sh", "scripts/persona_lora_serve.py", "scripts/chat_trial.py", "scripts/serve_site.py",
    "scripts/safety_page.py",
    "scripts/live_relay.py", "scripts/live_director.py", "scripts/live_proto.py", "scripts/prompt_ratings.py",
    "scripts/live_af.py", "scripts/live_voice.py", "scripts/live_probe.py", "scripts/make_gallery.py",
    "scripts/caption_prompts.py",
    "inputs/live_chat.json", "inputs/funny_trials/round1.json", "inputs/funny_trials/round2.json",
    "inputs/funny_trials/round3.json", "inputs/funny_trials/round3_pod_models.json", "scripts/rp_models_pod.sh", "scripts/funny_reveal.py",
    "inputs/funny_trials/local_no_key.txt", "inputs/s8_prompts.json", "inputs/persona_lora/nova_v1.json",
    "addons/minecraft/brain_relay.py", "addons/minecraft/bot_brain.json", "addons/minecraft/commentator.py",
    "addons/minecraft/show_pages.py", "addons/minecraft/show_box.py", "addons/minecraft/stream_video.py",
    "addons/minecraft/lag_report.py", "addons/minecraft/cool_run.py", "scripts/redo_report.py",
    "dev/tests/test_commentator.py", "dev/tests/test_brain_relay.py", "dev/tests/test_show_pages.py",
    "dev/tests/test_stream_video.py",
]
# What a GPU session from the box needs: scripts/live_session.sh and what it copies to the pod (its SCRIPTS and INPUTS;
# test_show_pages checks the two lists agree). The patches go by pattern, and push first clears the box's old ones,
# because live_session.sh refuses a patches folder that holds other patches.
SESSION = [
    "scripts/live_session.sh", "scripts/live_run.sh", "scripts/setup_base.sh", "scripts/setup_af.sh",
    "scripts/get_gemma.sh", "scripts/avatarforever_requirements.txt", "scripts/fetch_wheels.py",
    "inputs/mobile_low2_448x832.png",
    "scripts/nova_brain_serve.py", "scripts/get_nemo.sh",   # her game-line brain on the pod (live_session.sh brain)
]
# DPO LoRA v2 (218 MB, gitignored) for her pod brain: sent only when the box's copy doesn't match its sums
LORA = ["runs/persona_lora/nova_v2_dpo/adapter_model.safetensors", "runs/persona_lora/nova_v2_dpo/adapter_config.json",
        "runs/persona_lora/nova_v2_dpo/SHA256SUMS"]
PATCHES = "scripts/af_patches/*.patch"
# David's Fish clips for the live page's Say it list (live_relay.VOICE_GLOBS): mp3 only, by pattern
VOICES = ["inputs/s8_fish_*.mp3", "inputs/fish_script*.mp3", "inputs/uploads/Lionlisa-*.mp3", "inputs/voice_lines/*.mp3"]
PAGES = ["runs/funny_trial_round1", "runs/funny_trial_round3_revealed", "runs/minecraft_dryrun_2026-12-29_0223", "runs/minecraft_dryrun_2026-12-29_0226",
         "runs/minecraft_dryrun_2026-12-29_0250"]
UNITS = ["show-guard.service", "show-relay.service", "show-pages.service", "mindcraft-bot.service", "frame-grabber.service",
         "game-camera.service", "camera-follow.service", "temp-log.service"]
ENABLED = ["show-guard.service", "show-relay.service", "show-pages.service",
           "temp-log.service"]  # the others start only with `show start`
# Other scripts that run from outside the app folder: (file in box/, where it goes, owner, mode).
BOX_FILES = [("temp_log.py", "/srv/show/temp_log.py", "root", "755"),
             # the show's event tap and its RCON helper (first put there by setup_box.sh; kept current since 2027-01-01)
             ("events.py", "/srv/show/events.py", "root", "755"), ("rcon.py", "/srv/show/rcon.py", "root", "755"),
             # the bot's watchdog during a show (since 2027-01-01; runs as mindcraft)
             ("bot_watch.py", "/srv/show/bot_watch.py", "root", "755")]
# The game camera (2026-12-30): its scripts, where they go in the box, and their owner and mode. The instance's own
# files (camera/instance.cfg, mmc-pack.json, options.txt) are set up once by setup_box.sh: the game rewrites them.
CAMERA = [("camctl", "/usr/local/bin/camctl", "root", "755"), ("camera-game", "/usr/local/bin/camera-game", "root", "755"),
          ("camera-snaps", "/usr/local/bin/camera-snaps", "root", "755"),
          ("camera_record.py", "/srv/show/camera_record.py", "root", "755"),
          ("camera_follow.py", "/srv/show/camera_follow.py", "root", "755"),
          ("sway.config", "/srv/camera/.config/sway/config", "camera", "644")]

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


def optiplex_totals() -> dict[str, float]:
    rows = [e for e in C.Budget().entries() if e.get("host") != "box"]
    purposes = {e.get("purpose") for e in rows}
    return {p: C.Budget._total([e for e in rows if e.get("purpose") == p]) for p in purposes if p}


def voices() -> list[str]:
    out = []
    for g in VOICES:
        for f in sorted(ROOT.glob(g)):
            assert f.suffix == ".mp3" and f.is_file() and not f.is_symlink(), f
            out.append(str(f.relative_to(ROOT)))
    return out


def two_way(mode: str) -> tuple[list[str], bool]:
    """For push: the two-way files to send. For pull: bring back the ones only the box changed. Returns (files to
    send, whether any conflict was found); the state of each file is updated."""
    st = load_state()
    hashes = st.setdefault("two_way", {})
    if "rules_sha" in st:  # the first version kept only the rules' hash
        hashes.setdefault(RULES, st.pop("rules_sha"))
    send, conflict = [], False
    for rel, rebuild in TWO_WAY.items():
        here = ROOT / rel
        local = here.read_bytes() if here.exists() else None
        boxc = ssh(f"sudo cat {APP}/{rel} 2>/dev/null", check=False) or None
        way = direction(sha(local), sha(boxc), hashes.get(rel))
        if way == "same":
            hashes[rel] = sha(local)
        elif way == "push" and local is not None:
            if mode == "push":
                send.append(rel)
                hashes[rel] = sha(local)
            else:
                print(f"{rel}: the OptiPlex's copy is newer: run push to send it")
        elif way == "pull" and boxc:
            if mode == "pull":
                json.loads(boxc)  # never write a broken file here
                here.write_bytes(boxc)
                subprocess.run([sys.executable, "-I", *[str(ROOT / x) for x in rebuild]], check=True,
                               capture_output=True, timeout=60, cwd=ROOT)
                hashes[rel] = sha(boxc)
                print(f"{rel}: the box's copy (changed there) came to the OptiPlex; its page was rebuilt")
            else:
                print(f"{rel}: the box's copy is newer (changed there): not overwritten; run pull to bring it here")
        else:
            conflict = True
            keep = ROOT / "runs" / "live_logs" / ("box_conflict_" + Path(rel).name)
            keep.write_bytes(boxc or b"")
            print(f"{rel}: BOTH copies changed since the last sync: nothing overwritten; the box's is saved as "
                  f"{keep.relative_to(ROOT)}, merge by hand")
    save_state(st)
    return send, conflict


def push() -> int:
    send, conflict = two_way("push")
    patches = sorted(str(f.relative_to(ROOT)) for f in ROOT.glob(PATCHES))
    files = FILES + SESSION + patches + voices() + send
    ssh(f"sudo -u show find {APP}/scripts/af_patches -maxdepth 1 -type f -name '*.patch' -delete 2>/dev/null; true")
    ssh(f"sudo -u show tar -x --no-same-owner -C {APP} -f -", tar_of(files))
    print(f"copied {len(files)} files to {BOX}:{APP}")
    if all((ROOT / f).is_file() for f in LORA):
        check = f"cd {APP} && sudo -u show sha256sum --quiet -c {LORA[2]} >/dev/null 2>&1 && echo same"
        if ssh(check, check=False).strip() != b"same":
            ssh(f"sudo -u show tar -x --no-same-owner -C {APP} -f -", tar_of(LORA))
            ssh(f"sudo chmod 600 {APP}/{LORA[0]}")
            print("DPO LoRA v2 went to the box:", "checked" if ssh(check, check=False).strip() == b"same" else "MISMATCH")
    for rel in send:
        ssh(f"cd {APP} && sudo -u show python3 -I {' '.join(TWO_WAY[rel])} >/dev/null")
        print(f"{rel}: the OptiPlex's copy went to the box (and its page was rebuilt)")
    out = json.loads(ssh("sudo -u show python3 -I -c " + sh_quote(CARRY) + " " + sh_quote(json.dumps(optiplex_totals()))))
    print(f"carried into the box's ledger: {out['added'] or 'nothing new'}; the box now counts ${out['box_total']:.4f}")
    return 1 if conflict else 0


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
    # her face bench's recordings (no video or audio: those stay in the box) and logs, kept apart from the OptiPlex's
    names = [n for n in ssh(f"cd {APP}/runs 2>/dev/null && ls -d live_2* 2>/dev/null", check=False).decode().split()
             if n.replace("_", "").replace("-", "").isalnum()]
    box = ROOT / "runs" / "box"
    if names:
        cut = " ".join(f"--exclude='*.{x}'" for x in ("mp4", "mkv", "webm", "mp3", "wav"))
        with tarfile.open(fileobj=io.BytesIO(ssh(f"sudo tar -C {APP}/runs -c {cut} {' '.join(names)}"))) as tar:
            box.mkdir(parents=True, exist_ok=True)
            tar.extractall(box, filter="data")
    logs = ssh(f"cd {APP}/runs/live_logs && sudo find . -maxdepth 1 -type f \\( -name bench.out -o -name live_af.log "
               "-o -name 'session_*.jsonl' -o -name chat_log.jsonl -o -name 'probe_*.csv' \\) -print0 | "
               "sudo tar -c --null -T -", check=False)
    if logs:
        with tarfile.open(fileobj=io.BytesIO(logs)) as tar:
            (box / "live_logs").mkdir(parents=True, exist_ok=True)
            tar.extractall(box / "live_logs", filter="data")
    print(f"face bench: {len(names)} recordings and the bench logs in runs/box/ (videos stay in the box)")
    _, conflict = two_way("pull")
    return 1 if conflict else 0


def install() -> int:
    for u in UNITS:
        ssh(f"sudo tee /etc/systemd/system/{u} >/dev/null", (HERE / "box" / u).read_bytes())
    ssh("sudo tee /etc/show-guard.nft >/dev/null && sudo nft -c -f /etc/show-guard.nft", (HERE / "box" / "show-guard.nft").read_bytes())
    ssh("sudo tee /usr/local/bin/show >/dev/null && sudo chmod 755 /usr/local/bin/show", (HERE / "box" / "show.sh").read_bytes())
    for name, dest, owner, mode in CAMERA:
        ssh(f"sudo install -d -o {owner} -g {owner} {dest.rsplit('/', 1)[0]} && sudo tee {dest} >/dev/null && "
            f"sudo chown {owner}:{owner} {dest} && sudo chmod {mode} {dest}", (HERE / "box" / "camera" / name).read_bytes())
    for name, dest, owner, mode in BOX_FILES:
        ssh(f"sudo tee {dest} >/dev/null && sudo chown {owner}:{owner} {dest} && sudo chmod {mode} {dest}",
            (HERE / "box" / name).read_bytes())
    ssh(f"sudo install -d -o show -g show -m 755 {APP}/runs/temps")  # the temperature log's folder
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
