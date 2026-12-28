#!/usr/bin/env python3
"""Live test bench probe (2026-12-27): drive the bench from the OptiPlex's terminal and measure it, for the GPU test.
Standard library only. It talks to the live page's own web API (the gallery's /live/, or the relay directly).

  python3 -I scripts/live_probe.py prompt "she waves at the camera" [--seconds 3]
      Types a prompt, as the page's Send button does, then times it: from Send until her first frame for it is on
      screen ("delay"), and how long it stays on screen. One CSV row per prompt in runs/live_logs/probe_prompts.csv.
  python3 -I scripts/live_probe.py watch [--minutes 5] [--every 2]
      Prints and logs the bench's numbers: frames made per second on the GPU (gen), frames shown per second (play),
      video in hand, stalls, chunks made, redo tries, back-ups, chunks left with a skip, GPU memory now and at peak.
      CSV: runs/live_logs/probe_watch.csv.
  python3 -I scripts/live_probe.py alive      tells the bench someone is here (it switches the pod off after 5 min
                                              with no prompt; any prompt or Record also counts)

--base defaults to http://10.0.0.181:8000 (the gallery, which forwards /live/ to the relay on 127.0.0.1:8001).
"""
import argparse
import csv
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "runs/live_logs"


def call(base, path, body=None, timeout=10.0):
    req = urllib.request.Request(base.rstrip("/") + "/live/" + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Live-Page": "1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {"error": e.reason}
    except (urllib.error.URLError, OSError) as e:
        raise SystemExit(f"can't reach {base}/live/ ({getattr(e, 'reason', e)}): is the gallery or relay running?")


def status(base):
    code, st = call(base, "status")
    if code != 200:
        raise SystemExit(f"the bench isn't answering ({code}: {st.get('error', st)}): is the relay running?")
    return st


def log_row(name, row):
    LOGS.mkdir(parents=True, exist_ok=True)
    f = LOGS / name  # (--log-dir changes LOGS)
    if f.exists():  # columns changed since that file was started: start a new file rather than misalign rows
        with f.open() as fh:
            if fh.readline().strip() != ",".join(row):
                f = f.with_name(f"{f.stem}_{time.strftime('%Y%m%d_%H%M%S')}{f.suffix}")
    new = not f.exists()
    with f.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


def numbers(st):
    pod = st.get("pod") or {}
    vram = pod.get("vram") or {}
    totals = pod.get("totals") or {}
    r1 = lambda v: round(v, 1) if isinstance(v, (int, float)) else v  # noqa: E731
    return {"gen_fps": r1(st.get("gen_fps")), "play_fps": r1(st.get("play_fps")), "in_hand_s": r1(st.get("buffer_s")),
            "stalls": st.get("stalls"), "chunks": totals.get("chunks"), "redo_tries": totals.get("redo_tries"),
            "backups": totals.get("backups"), "left_with_skip": totals.get("left_with_skip"),
            "vram_now_gib": vram.get("now_gib"), "vram_peak_gib": vram.get("peak_gib"),
            "on_screen": ((st.get("now") or {}).get("label") or (st.get("now") or {}).get("kind"))}


def cmd_prompt(a):
    status(a.base)
    t0 = time.time()
    code, ack = call(a.base, "prompt", {"text": a.text, "seconds": a.seconds})
    if code != 200:
        raise SystemExit(f"not sent ({code}): {ack.get('error', ack)}")
    pid = ack.get("id")
    etas = status(a.base).get("etas") or []
    eta = etas[-1] if etas else None   # the page's estimate for the newest waiting prompt, just after Send
    est = f"; the page estimates {eta:.0f} s" if eta is not None else "; no estimate shown"
    print(f"sent at {time.strftime('%H:%M:%S')} as prompt #{pid}: {a.text!r} ({a.seconds} s){est}", flush=True)
    shown = left = None
    while time.time() - t0 < a.timeout:
        st = status(a.base)
        now = st.get("now") or {}
        mine = pid is not None and now.get("user_id") == pid
        if mine and shown is None:
            shown = time.time()
            print(f"on screen after {shown - t0:.1f} s", flush=True)
        if shown is not None and not mine:
            left = time.time()
            print(f"showed for {left - shown:.1f} s", flush=True)
            break
        time.sleep(0.2)
    else:
        print(f"gave up after {a.timeout:.0f} s: " + ("still on screen" if shown else "never reached the screen"))
    row = {"sent_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "id": pid, "seconds": a.seconds,
           "text": a.text, "estimate_s": round(eta, 1) if eta is not None else "", "delay_s": round(shown - t0, 2) if shown else "",
           "shown_s": round(left - shown, 2) if shown and left else ""}
    row.update({k: v for k, v in numbers(status(a.base)).items() if k != "on_screen"})
    log_row("probe_prompts.csv", row)
    return 0 if shown else 1


def cmd_watch(a):
    end = time.time() + a.minutes * 60
    while time.time() < end:
        n = numbers(status(a.base))
        print("  ".join(f"{k} {v}" for k, v in n.items()), flush=True)
        log_row("probe_watch.csv", {"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **n})
        time.sleep(a.every)
    return 0


def cmd_alive(a):
    code, r = call(a.base, "alive", {})
    print("ok" if code == 200 else f"failed ({code}): {r.get('error', r)}")
    return 0 if code == 200 else 1


def main():
    global LOGS
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", default="http://10.0.0.181:8000")
    p.add_argument("--log-dir", type=Path, default=None, help="default: runs/live_logs")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prompt")
    s.add_argument("text")
    s.add_argument("--seconds", type=int, default=3, choices=(1, 3, 5, 10, 15, 20))
    s.add_argument("--timeout", type=float, default=120.0)
    w = sub.add_parser("watch")
    w.add_argument("--minutes", type=float, default=5.0)
    w.add_argument("--every", type=float, default=2.0)
    sub.add_parser("alive")
    a = p.parse_args()
    if a.log_dir:
        LOGS = a.log_dir
    return {"prompt": cmd_prompt, "watch": cmd_watch, "alive": cmd_alive}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
