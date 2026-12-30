#!/usr/bin/env python3
"""Records the game camera's screen during a show run (2026-12-30), as user camera (show.sh starts it as the unit
camera-record). It waits until the game has joined the server (up to 3 minutes; then it records anyway), then records
the virtual screen with the Radeon's hardware encoder: wf-recorder, H.264 by VAAPI, a constant 30 fps, into
DIR/seg_000.mkv. Each piece's start (wall time) goes into DIR/segments.jsonl, which
addons/minecraft/stream_video.py --camera DIR reads to line the game up with her face. If the recorder stops by itself
(the screen restarted), a new piece starts. SIGINT or SIGTERM ends the recording cleanly (Matroska, so even a piece
cut short stays readable).

  python3 -I /srv/show/camera_record.py DIR
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

LOG = Path("/srv/camera/.local/share/PrismLauncher/instances/camera/minecraft/logs/latest.log")
RUN = Path("/run/camera-sway")
ENV = dict(os.environ, XDG_RUNTIME_DIR=str(RUN), WAYLAND_DISPLAY="wayland-1", HOME="/srv/camera")
JOIN_WAIT = 180
PIECES = 50

stop = False
child: subprocess.Popen | None = None


def on_signal(sig, frame):
    global stop
    stop = True
    if child is not None and child.poll() is None:
        child.send_signal(signal.SIGINT)   # wf-recorder closes the file properly on SIGINT


def in_world() -> bool:
    """The game's log shows it joined our server and hasn't left since (it loads its advancements on joining)."""
    try:
        text = LOG.read_text(errors="replace")
    except OSError:
        return False
    i = text.rfind("Connecting to 127.0.0.1")
    if i < 0:
        return False
    after = text[i:]
    return "Loaded " in after and "Stopping!" not in after and "isconnected" not in after


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    t = time.time()
    while not stop and time.time() - t < JOIN_WAIT and not (in_world() and (RUN / "wayland-1").exists()):
        time.sleep(1)
    if stop:
        return 0
    print("the game is in the world" if in_world() else f"the game didn't join in {JOIN_WAIT} s: recording anyway",
          flush=True)
    time.sleep(3)   # the follow loop (camera-follow) spectates the bot within about 3 s
    global child
    for n in range(PIECES):
        if stop:
            break
        f = out / f"seg_{n:03d}.mkv"
        with (out / "recorder.log").open("a") as log:
            t0 = time.time()
            child = subprocess.Popen(["wf-recorder", "-o", "HEADLESS-1", "-c", "h264_vaapi", "-d", "/dev/dri/renderD128",
                                      "-r", "30", "-m", "matroska", "-y", "-f", str(f)],
                                     env=ENV, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            with (out / "segments.jsonl").open("a") as segs:
                segs.write(json.dumps({"file": f.name, "t0": round(t0, 3)}) + "\n")
            print(f"recording {f}", flush=True)
            code = child.wait()
            with (out / "segments.jsonl").open("a") as segs:
                segs.write(json.dumps({"file": f.name, "t_end": round(time.time(), 3), "exit": code}) + "\n")
        if not stop:
            print(f"the recorder stopped by itself (exit {code}): a new piece in 5 s", flush=True)
            time.sleep(5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
