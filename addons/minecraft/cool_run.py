#!/usr/bin/env python3
"""Run a command, pausing it while the Beelink's CPU runs hot.

  python3 -I addons/minecraft/cool_run.py [--pause-at 80] [--resume-at 70] [--every 0.25] -- COMMAND...

The Beelink rebooted under all-core load (2026-12-30), and building the phone video on 2 of its 16 threads still took
the CPU to 82-86 C (its thermal paste may be dry; David will look at it). Every --every s this reads the CPU sensor
(k10temp Tctl, the one temp_log.py logs); at --pause-at or above it stops the command's whole process group
(SIGSTOP), and at --resume-at or below it lets it go on (SIGCONT). It prints each pause, and at the end how long the
command ran and how long it was held. The exit code is the command's. If the sensor can't be read it just runs the
command. Standard library only.

First test (2027-01-01, the 17:50 phone video, 1 s checks): done in 130 s with 49 s of pauses, but the CPU still
peaked at 84 C: at 7-9% busy it climbs from 64 to over 80 C within a second of going on (and cools as fast), a
sign of poor contact with the cooler. Hence checks 4 times a second.
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def sensor() -> Path | None:
    for h in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            if (h / "name").read_text().strip() == "k10temp":
                return h / "temp1_input"
        except OSError:
            pass
    return None


def read_c(p: Path | None) -> float | None:
    try:
        return int(p.read_text()) / 1000.0 if p is not None else None
    except (OSError, ValueError):
        return None


def run(cmd: list[str], pause_at: float, resume_at: float, every: float = 0.25, temp=None) -> int:
    """temp: a callable giving the CPU temperature (tests pass one); default the k10temp sensor."""
    if temp is None:
        p = sensor()
        temp = lambda: read_c(p)  # noqa: E731
    if temp() is None:
        print("cool_run: no CPU sensor, running without pauses", file=sys.stderr, flush=True)
    child = subprocess.Popen(cmd, start_new_session=True)
    paused_at, held, peak, t0 = None, 0.0, 0.0, time.time()
    try:
        while child.poll() is None:
            c = temp()
            if c is not None:
                peak = max(peak, c)
                if paused_at is None and c >= pause_at:
                    os.killpg(child.pid, signal.SIGSTOP)
                    paused_at = time.time()
                    print(f"cool_run: CPU at {c:.0f} C: paused", file=sys.stderr, flush=True)
                elif paused_at is not None and c <= resume_at:
                    os.killpg(child.pid, signal.SIGCONT)
                    held += time.time() - paused_at
                    print(f"cool_run: CPU at {c:.0f} C: going on after {time.time() - paused_at:.0f} s",
                          file=sys.stderr, flush=True)
                    paused_at = None
            time.sleep(every)
    finally:
        if child.poll() is None:        # we were stopped ourselves: don't leave it frozen
            try:
                os.killpg(child.pid, signal.SIGCONT)
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            child.wait()
    if paused_at is not None:
        held += time.time() - paused_at
    print(f"cool_run: done in {time.time() - t0:.0f} s, held {held:.0f} s for heat, CPU peak {peak:.0f} C",
          file=sys.stderr, flush=True)
    return child.returncode


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pause-at", type=float, default=80.0)
    p.add_argument("--resume-at", type=float, default=70.0)
    p.add_argument("--every", type=float, default=0.25, help="seconds between sensor reads")
    p.add_argument("cmd", nargs=argparse.REMAINDER)
    a = p.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd or a.resume_at >= a.pause_at:
        p.error("give a command after --, and --resume-at below --pause-at")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    return run(cmd, a.pause_at, a.resume_at, max(0.05, a.every))


if __name__ == "__main__":
    sys.exit(main())
