#!/usr/bin/env python3
"""Keeps the game camera on the bot (2026-12-30). The real Minecraft client (player novalevels, game-camera.service) is
an invisible spectator looking through the bot Nova's eyes (/spectate). It loses the bot when the bot dies, respawns
or rejoins, and when the camera itself rejoins. Every 3 s this checks, over one RCON connection, that the camera is a
spectator and sits where the bot is, and spectates the bot again if not. It only reads positions and sets the
camera's own game mode and view: it never changes the world or the bot.

Runs as user mc (the RCON password is in /srv/minecraft/server.properties, readable by mc only), as
camera-follow.service, which starts and stops with game-camera.service. Its log is the unit's journal:
  journalctl -u camera-follow
"""
from __future__ import annotations

import math
import re
import socket
import struct
import sys
import time

sys.path.insert(0, "/srv/show")
import rcon as R  # noqa: E402  (the box's /srv/show/rcon.py: props, packet, read)

CAMERA, BOT = "novalevels", "Nova"
EVERY = 3.0           # seconds between checks
FAR = 2.0             # blocks: further than this from the bot means the camera isn't following it
RETRY = 5.0           # seconds between two /spectate tries
NUM = r"(-?[0-9.]+(?:E-?[0-9]+)?)d"
POS = re.compile(r"\[" + NUM + r", " + NUM + r", " + NUM + r"\]")


class Rcon:
    """One RCON connection, opened when needed and opened again after an error."""

    def __init__(self):
        self.s: socket.socket | None = None

    def __call__(self, cmd: str) -> str:
        if self.s is None:
            p = R.props()
            s = socket.create_connection(("127.0.0.1", int(p.get("rcon.port", 25575))), timeout=10)
            s.sendall(R.packet(1, 3, p["rcon.password"]))
            if R.read(s)[0] == -1:
                s.close()
                raise SystemExit("rcon: wrong password")
            self.s = s
        try:
            self.s.sendall(R.packet(2, 2, cmd))
            return R.read(self.s)[1]
        except (OSError, struct.error):
            self.close()
            raise OSError("rcon connection lost")

    def close(self):
        if self.s is not None:
            try:
                self.s.close()
            except OSError:
                pass
        self.s = None


def pos(rc: Rcon, name: str):
    m = POS.search(rc(f"data get entity {name} Pos"))
    return tuple(float(v) for v in m.groups()) if m else None


def field(rc: Rcon, name: str, key: str) -> str | None:
    out = rc(f"data get entity {name} {key}")
    return out.split("entity data: ", 1)[1].strip() if "entity data: " in out else None


def check(rc: Rcon, st: dict) -> str:
    """One look: what the camera is doing now (a short state name), spectating the bot again if needed."""
    cam = pos(rc, CAMERA)
    if cam is None:
        return "camera not in the game"
    if field(rc, CAMERA, "playerGameType") != "3":
        rc(f"gamemode spectator {CAMERA}")
        print(f"{CAMERA} set to spectator", flush=True)
    bot = pos(rc, BOT)
    if bot is None:
        return "bot not in the game"
    health = field(rc, BOT, "Health")
    try:
        if health is not None and float(health.rstrip("fF")) <= 0:
            return "bot is dead (waiting for it to respawn)"
    except ValueError:
        pass
    same_world = field(rc, CAMERA, "Dimension") == field(rc, BOT, "Dimension")
    if same_world and math.dist(cam, bot) <= FAR:
        return "following the bot"
    now = time.monotonic()
    if now - st.get("tried", 0) >= RETRY:
        st["tried"] = now
        out = rc(f"spectate {BOT} {CAMERA}").strip()
        print(f"spectate again ({'other dimension' if not same_world else f'{math.dist(cam, bot):.0f} blocks away'}): "
              f"{out}", flush=True)
    return "catching up with the bot"


def main() -> int:
    rc, st, last = Rcon(), {}, None
    while True:
        try:
            state = check(rc, st)
        except OSError as e:
            state = f"no RCON ({e})"
            rc.close()
        if state != last:
            print(state, flush=True)
            last = state
        time.sleep(EVERY)


if __name__ == "__main__":
    sys.exit(main())
