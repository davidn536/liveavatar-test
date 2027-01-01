#!/usr/bin/env python3
"""Tests for the game camera's smooth follow (addons/minecraft/box/camera/camera_follow.py --mode follow, 2027-01-01):
its place behind the bot, easing after head snaps, the walking direction, the wall check, and the loop's commands
against a stand-in server (no Minecraft, no RCON).

  python3 -I -W ignore dev/tests/test_camera_follow.py
"""
from __future__ import annotations

import importlib.util
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("camera_follow", ROOT / "addons/minecraft/box/camera/camera_follow.py")
CF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CF)

FAILED = []


def check(name, ok, info=""):
    print(f"{name}: {'PASS' if ok else 'FAIL'} {info}")
    if not ok:
        FAILED.append(name)


def test_geometry():
    f = CF.Follow()
    cam, yaw, pitch = f.step((0.0, 64.0, 0.0), 0.0, 0.05)      # the bot faces south (+z)
    check("1a the camera starts behind the bot (north of it when it faces south), above its eyes",
          abs(cam[0]) < 1e-6 and abs(cam[2] + CF.DISTANCES[0]) < 1e-6 and cam[1] > 64 + CF.EYE, str(cam))
    check("1b it looks south, a little down, over the bot's head", abs(yaw) < 1e-6 and 0 < pitch < 30, f"{yaw} {pitch}")
    # the aim passes over the bot's hitbox (1.8 high): the crosshair stays off it
    aim_y = 64 + CF.EYE + CF.AIM_UP
    check("1c the aim passes above the bot's head", aim_y > 64 + 1.8)
    y, _ = CF.facing((0, 0, 0), (-1, 0, 0))
    check("1d Minecraft yaw: looking west (-x) is 90", abs(y - 90) < 1e-6, str(y))


def test_easing():
    f = CF.Follow()
    f.step((0.0, 64.0, 0.0), 0.0, 0.05)
    side0 = f.side
    for _ in range(40):                       # 2 s of a 30-degree head turn while standing
        f.step((0.0, 64.0, 0.0), 30.0, 0.05)
    check("2a a head turn under 40 degrees doesn't swing the camera", abs(f.side - side0) < 1e-9, str(f.side))
    f.step((0.0, 64.0, 0.0), 120.0, 0.05)
    one = f.side
    for _ in range(80):                       # 4 s of a 120-degree turn
        f.step((0.0, 64.0, 0.0), 120.0, 0.05)
    check("2b a big turn swings it gradually, not at once", 0 < one < 10 and 60 < f.side < 80.01, f"{one:.1f} then {f.side:.1f}")
    cam0 = f.cam
    f.step((1.0, 64.0, 0.0), 120.0, 0.05)    # the bot moves 1 block
    moved = math.dist(cam0, f.cam)
    check("2c the camera eases after a small move (no jump)", 0 < moved < 0.2, f"{moved:.3f}")
    f.step((100.0, 64.0, 0.0), 120.0, 0.05)  # a respawn far away
    check("2d a jump of more than SNAP blocks snaps the camera", math.dist(f.cam, CF.behind(
        (100.0, 64.0 + CF.EYE, 0.0), f.side, f.dist)) < 1e-6)
    g = CF.Follow()
    g.step((0.0, 64.0, 0.0), 0.0, 0.05)
    for i in range(1, 60):                    # walking west at 4 blocks a second, head looking south
        g.step((-0.2 * i, 64.0, 0.0), 0.0, 0.05)
    check("2e while walking, the camera goes behind the walking direction", abs(CF.wrap(g.side - 90)) < 15, f"{g.side:.1f}")


class FakeServer:
    """Answers the few RCON commands the camera sends; a wall 2 blocks behind the bot (z <= -3) blocks the view."""

    def __init__(self, ticks: int):
        self.ticks, self.cmds = ticks, []

    def __call__(self, cmd: str) -> str:
        self.cmds.append(cmd)
        if cmd.startswith("tp ") or cmd.startswith("execute in"):
            if sum(c.startswith(("tp ", "execute in")) for c in self.cmds) >= self.ticks:
                raise StopIteration
            return ""
        if cmd == "gamerule locatorBar false":
            return "Gamerule locatorBar is now set to: false"
        if cmd.startswith(f"effect give {CF.CAMERA} minecraft:night_vision"):
            return f"Applied effect Night Vision to {CF.CAMERA}"
        if cmd.startswith("execute if block"):
            zs = [int(z) for z in re.findall(r"if block -?\d+ -?\d+ (-?\d+)", cmd)]
            return "Test failed" if min(zs) <= -3 else "Test passed"
        if cmd == f"data get entity {CF.CAMERA} Pos":
            return f"{CF.CAMERA} has the following entity data: [0.0d, 70.0d, -4.0d]"
        if cmd == f"data get entity {CF.CAMERA} playerGameType":
            return f"{CF.CAMERA} has the following entity data: 3"
        if cmd == f"data get entity {CF.BOT} Dimension":
            return f'{CF.BOT} has the following entity data: "minecraft:overworld"'
        if cmd == f"data get entity {CF.BOT} Health":
            return f"{CF.BOT} has the following entity data: 20.0f"
        if cmd == f"data get entity {CF.BOT} Pos":
            return f"{CF.BOT} has the following entity data: [0.5d, 64.0d, 0.5d]"
        if cmd == f"data get entity {CF.BOT} Rotation":
            return f"{CF.BOT} has the following entity data: [0.0f, 10.0f]"
        return ""

    def close(self):
        pass


def test_loop():
    srv = FakeServer(ticks=12)
    CF.TICK = 0.0
    try:
        CF.run_follow(srv)
    except StopIteration:
        pass
    tps = [c for c in srv.cmds if "tp " in c]
    check("3a the loop moves the camera with tp, in the bot's world", len(tps) == 12
          and all(c.startswith(f"execute in minecraft:overworld run tp {CF.CAMERA} ") for c in tps), tps[0] if tps else "")
    last = [float(v) for v in tps[-1].split(f"tp {CF.CAMERA} ", 1)[1].split()]
    check("3b a wall behind the bot pulls the camera in (it stays in front of the wall)", last[2] > -3.0 + 0.5 - 1e-6
          and any("execute if block" in c for c in srv.cmds), str(last))
    check("3c it never changes the blocks, mobs or the bot: only reads, the camera's game mode and tp, the locator bar",
          all(c.startswith(("data get entity", "execute if block", "execute in minecraft:overworld run tp novalevels",
                            "gamemode spectator novalevels", "gamerule locatorBar false",
                            "effect give novalevels minecraft:night_vision infinite 0 true")) for c in srv.cmds)
          and sum(c == "gamerule locatorBar false" for c in srv.cmds) == 1)
    check("3e the camera's own player gets night vision (hidden particles and icon), not the bot or the world",
          sum(c.startswith("effect give") for c in srv.cmds) == 1
          and not any("time set" in c or "doDaylightCycle" in c or "effect give Nova" in c for c in srv.cmds))
    cmd = CF.clear_cmd((0, 65.6, 0), (0, 67, -4.5))
    check("3d the wall check is one command with a test per half block", cmd.startswith("execute if block")
          and cmd.count("if block") == 9 and "#minecraft:replaceable" in cmd, cmd[:80])


def test_fallback():
    f = CF.Follow()
    f.step((0.0, 64.0, 0.0), 0.0, 0.05)
    f.update_rank(CF.EYES, 100.0)             # nothing round the bot is clear (inside a tree)
    for _ in range(60):                       # 3 s
        cam, yaw, pitch = f.step((0.0, 64.0, 0.0), 0.0, 0.05, 30.0)
    check("4a nothing clear anywhere: the camera goes to the bot's eyes and looks where it looks",
          math.dist(cam, (0.0, 64.0 + CF.EYE, 0.0)) < 0.05 and abs(yaw) < 1 and abs(pitch - 30) < 1, f"{cam} {yaw:.1f} {pitch:.1f}")
    _, y1, _ = f.step((0.0, 64.0, 0.0), 90.0, 0.05, 30.0)     # the bot's head snaps 90 degrees
    check("4b at its eyes a head snap is eased, not copied", 0 < y1 < 15, f"{y1:.1f}")
    f.update_rank(0, 200.0)
    still_in = f.dist == 0.0
    f.update_rank(0, 200.0 + CF.OUT_AFTER + 0.1)
    check("4c back out only after the farther place stays clear OUT_AFTER s", still_in and f.dist == 4.5, str(f.dist))
    f.update_rank(3, 300.0)
    check("4d in at once", f.dist == 1.6)
    # blocked behind (a tree trunk or leaves there): the side, in front or above before the eyes
    blocked_behind = lambda cmd: ("Test failed" if _behind_line(cmd) else "Test passed")   # noqa: E731
    g = CF.Follow()
    g.step((0.0, 64.0, 0.0), 0.0, 0.05)
    r = g.clear_rank(blocked_behind, (0.0, 64.0, 0.0))
    check("4e nothing clear behind the bot: a side view, not the eyes", len(CF.DISTANCES) <= r < CF.EYES
          and CF.VIEWS[r][1] != 0, str(CF.VIEWS[r] if r < CF.EYES else "eyes"))
    g.update_rank(r, 400.0)
    for _ in range(60):
        cam, yaw, pitch = g.step((0.0, 64.0, 0.0), 0.0, 0.05)
    to_bot = CF.facing(cam, (0.0, 64.0 + CF.EYE + CF.AIM_UP, 0.0))
    check("4f from the side it still looks at the bot", abs(CF.wrap(yaw - to_bot[0])) < 2 and abs(pitch - to_bot[1]) < 2
          and math.dist(cam, (0.0, 64.0 + CF.EYE, 0.0)) > 2.5, f"{cam} {yaw:.1f}")
    only_up = lambda cmd: "Test passed" if _only_above(cmd) else "Test failed"   # noqa: E731
    r2 = g.clear_rank(only_up, (0.0, 64.0, 0.0))
    check("4g only the place above is clear: it goes above (looking down at the bot)",
          r2 == CF.EYES - 1 and CF.VIEWS[r2][2] > 0, str(r2))
    check("4h its state says where it is", "from the side" in CF.Follow.state(type("F", (), {"rank": r})())
          and "at its eyes" in CF.Follow.state(type("F", (), {"rank": CF.EYES})()))


def _blocks(cmd: str):
    return [(int(x), int(y), int(z)) for x, y, z in re.findall(r"if block (-?\d+) (-?\d+) (-?\d+)", cmd)]


def _behind_line(cmd: str) -> bool:
    """A test line that runs behind the bot (the camera faces south, +z: behind is -z) close to straight back."""
    b = _blocks(cmd)
    x, y, z = b[-1]
    return z < -1 and abs(x) <= 1


def _only_above(cmd: str) -> bool:
    """Only a line that ends 3+ blocks above the bot's eyes passes (leaves all round it, open sky above)."""
    return _blocks(cmd)[-1][1] >= math.floor(64 + 1.62 + 3)


def test_strict():
    mixed = {"data get entity Nova Pos": "Teleported novalevels to 1.0, 2.0, 3.0",
             "data get entity Nova Rotation": "Nova has the following entity data: [12.5f, -3.0f]",
             "data get entity Nova Dimension": 'Test passed, count: 1Nova has the following entity data: "minecraft:the_nether"',
             "data get entity Nova Health": "Nova has the following entity data: [111.6d, 71.0d, -345.8d]"}
    rc = lambda cmd: mixed.get(cmd, "")      # noqa: E731
    check("5a an answer that doesn't name what was asked is skipped", CF.pos(rc, "Nova") is None)
    check("5b a good answer still reads", CF.vec(rc, "Nova", "Rotation") == (12.5, -3.0))
    check("5c a quoted field reads even after another connection's answer",
          CF.field(rc, "Nova", "Dimension") == '"minecraft:the_nether"')
    check("5d a position is not taken for the health", CF.field(rc, "Nova", "Health") is None)
    f = CF.Follow()
    stolen = lambda cmd: "Test passed, count: 2"   # noqa: E731  (events.py's mob check answer, mixed in)
    check("5e another connection's 'Test passed, count' doesn't count as a clear view",
          f.clear_rank(stolen, (0.0, 64.0, 0.0)) == CF.EYES)


def main() -> int:
    test_geometry()
    test_easing()
    test_loop()
    test_fallback()
    test_strict()
    print("ALL PASS" if not FAILED else f"{len(FAILED)} FAILED: {FAILED}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
