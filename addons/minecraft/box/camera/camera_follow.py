#!/usr/bin/env python3
"""Keeps the game camera on the bot. The real Minecraft client (player novalevels, game-camera.service) is an invisible
spectator. It only reads positions and moves the camera's own player (its game mode, place and view), gives that
player night vision, and turns off the locator bar (the display-only game rule locatorBar, new in Minecraft 1.21.6: a
spectator not looking through another player's eyes sees a bar of names and dots at the bottom of the screen; pressing
F1 only toggles the whole display, so it is unreliable). It never changes the blocks, the mobs, the time or the bot.

Night vision (since 2027-01-01): on the 2027-01-01 stream the game panel was black at night and dark inside the bot's
house. The camera's own player gets night vision (hidden particles and icon), renewed every 30 s, so the ground and
rooms stay visible while the sky still shows night (dark, moon and stars); the world's day and night are untouched
(David: "don't do permanent daytime for now, I need to see what night looks like"). For natural night:
`sudo show camera night natural` (the file /run/camera-natural-night); `sudo show camera night vision` undoes it.

Two ways to follow (--mode):

  follow (the default since 2027-01-01): a smooth third-person camera behind and above the bot, looking just over its
    head, so viewers see the bot and what's in front of it. The bot's head snaps from block to block as it works,
    which made the old view jump (David, 2026-12-30: "the bot's view is very bad"); here the camera eases after it
    (its place over about half a second, its side of the bot over about a second and a half, ignoring head turns
    under 40 degrees, and the bot's walking direction when it walks). Twenty times a second it reads the bot's place
    and view and moves the camera there with /tp. Four times a second it checks over one RCON command per distance
    that the line from the bot's head to the camera is clear (air, water, grass and the like: #minecraft:replaceable)
    and pulls the camera in when a wall or a tree is in the way; when nothing behind the bot is clear it tries the
    bot's sides, a place in front of it and one above it (since 2027-01-01: in trees the eyes view was a wall of
    leaves), and only when none of those is clear (inside a tree, a tunnel, a small house) it goes to the bot's eyes
    and looks where the bot looks, eased (no head snaps). It goes back to a better place only after that place has
    been clear for 1.5 s, so it doesn't pump in and out. Moving a player
    20 times a second looks like 20 fps motion, which the stream is anyway (the recording is 30 fps, her video
    20-25). First try (2027-01-01 rehearsal): in a tree the pulled-in view was a wall of leaves, hence the eyes.
  eyes (the first version, 2026-12-30): through the bot's eyes with /spectate, checked every 3 s.

The server shares one RCON answer buffer between connections, so an answer can come back mixed with another
connection's (events.py's status reads): every answer is checked to name what was asked, and an odd one is skipped.

Runs as user mc (the RCON password is in /srv/minecraft/server.properties, readable by mc only), as
camera-follow.service, which starts and stops with game-camera.service. Its log is the unit's journal:
  journalctl -u camera-follow
"""
from __future__ import annotations

import argparse
import math
import os
import re
import socket
import struct
import sys
import time

sys.path.insert(0, "/srv/show")

CAMERA, BOT = "novalevels", "Nova"
EVERY = 3.0           # eyes: seconds between checks
FAR = 2.0             # eyes: blocks; further than this from the bot means the camera isn't following it
RETRY = 5.0           # eyes: seconds between two /spectate tries
NUM = r"(-?[0-9.]+(?:E-?[0-9]+)?)[dfDF]?"
VEC = re.compile(r"\[" + NUM + r", " + NUM + r"(?:, " + NUM + r")?\]")

# follow mode
TICK = 0.05           # seconds between camera moves (20 a second)
CLEAR_EVERY = 0.25    # seconds between line-of-sight checks
SLOW_EVERY = 1.0      # seconds between game-mode, world and health checks
EYE = 1.62            # the bot's eye height (blocks above its feet)
DISTANCES = (4.5, 3.5, 2.5, 1.6)   # behind the bot, tried farthest first; none clear: the bot's eyes (0)
RISE = 1.4            # the camera sits this much above the bot's eyes at the full distance (less when pulled in)
AIM_UP = 0.6          # it looks this far above the bot's eyes: the bot sits low in the picture and the crosshair
                      # (shown to a spectator only when it looks at an entity) stays off the bot
TAU_POS = 0.5         # seconds: how fast the camera's place eases to where it should be
TAU_YAW = 1.5         # seconds: how fast it swings round to the bot's other side
DEAD_YAW = 40.0       # degrees: head turns smaller than this don't swing the camera
WALK = 1.0            # blocks a second: faster than this, the camera goes behind the walking direction
SNAP = 16.0           # blocks: further than this (a respawn, a teleport), the camera jumps instead of easing
TAU_VIEW = 0.35       # seconds: at the bot's eyes, how fast the camera's view eases to where the bot looks
OUT_AFTER = 1.5       # seconds a better place must stay clear before the camera moves back to it
NIGHT_EVERY = 30.0    # seconds between night vision renewals
NATURAL_NIGHT = "/run/camera-natural-night"   # exists: no night vision (sudo show camera night natural)

# the places the camera may take, best first: (blocks back, degrees round from behind the bot, extra blocks up);
# after the last one, the bot's eyes
VIEWS = [(d, 0.0, 0.0) for d in DISTANCES] + [
    (3.5, 70.0, 0.0), (3.5, -70.0, 0.0), (3.5, 130.0, 0.0), (3.5, -130.0, 0.0), (2.5, 180.0, 0.0), (1.2, 0.0, 3.0)]
EYES = len(VIEWS)


class Rcon:
    """One RCON connection, opened when needed and opened again after an error."""

    def __init__(self):
        self.s: socket.socket | None = None

    def __call__(self, cmd: str) -> str:
        import rcon as R  # noqa: E402  (the box's /srv/show/rcon.py: props, packet, read)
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


def vec(rc, name: str, key: str):
    out = rc(f"data get entity {name} {key}")
    m = re.search(re.escape(name) + r" has the following entity data: " + VEC.pattern, out)
    return tuple(float(v) for v in m.groups() if v is not None) if m else None


def pos(rc, name: str):
    return vec(rc, name, "Pos")


def field(rc, name: str, key: str) -> str | None:
    out = rc(f"data get entity {name} {key}")
    m = re.search(re.escape(name) + r' has the following entity data: ("[^"]*"|-?[0-9.]+[a-zA-Z]?)', out)
    return m.group(1) if m else None


def bot_alive(rc) -> bool:
    health = field(rc, BOT, "Health")
    try:
        return health is None or float(health.rstrip("fF")) > 0
    except ValueError:
        return True


# ---- eyes: through the bot's eyes ----------------------------------------------------------------------------------
def check(rc, st: dict) -> str:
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
    if not bot_alive(rc):
        return "bot is dead (waiting for it to respawn)"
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


def run_eyes(rc) -> int:
    st, last = {}, None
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


# ---- follow: a smooth camera behind the bot ------------------------------------------------------------------------
def wrap(deg: float) -> float:
    """An angle difference in (-180, 180]."""
    return (deg + 180.0) % 360.0 - 180.0


def ease(dt: float, tau: float) -> float:
    return 1.0 - math.exp(-dt / tau)


def behind(look: tuple, yaw: float, dist: float) -> tuple:
    """The point dist blocks behind look for a camera facing yaw (Minecraft: yaw 0 faces +z, 90 faces -x), raised in
    step with the distance."""
    r = math.radians(yaw)
    return (look[0] + math.sin(r) * dist, look[1] + RISE * dist / DISTANCES[0], look[2] - math.cos(r) * dist)


def facing(cam: tuple, target: tuple) -> tuple[float, float]:
    """(yaw, pitch) for a camera at cam looking at target (pitch positive looks down)."""
    dx, dy, dz = target[0] - cam[0], target[1] - cam[1], target[2] - cam[2]
    yaw = math.degrees(math.atan2(-dx, dz))
    pitch = -math.degrees(math.atan2(dy, math.hypot(dx, dz)))
    return yaw, max(-89.0, min(89.0, pitch))


def clear_cmd(a: tuple, b: tuple, step: float = 0.5) -> str:
    """One command that passes only if every block on the line from a to b (from half a block out) lets the view
    through."""
    n = max(1, int(math.dist(a, b) / step))
    parts = []
    for i in range(1, n + 1):
        t = i / n
        x, y, z = (a[j] + (b[j] - a[j]) * t for j in range(3))
        parts.append(f"if block {math.floor(x)} {math.floor(y)} {math.floor(z)} #minecraft:replaceable")
    return "execute " + " ".join(parts)


def place(look: tuple, side: float, view: tuple) -> tuple:
    """Where the camera sits for one of VIEWS."""
    dist, off, up = view
    x, y, z = behind(look, side + off, dist)
    return (x, y + up, z)


class Follow:
    """The camera's state between ticks: where it is, which side of the bot, which of VIEWS (EYES: at its eyes)."""

    def __init__(self):
        self.cam: tuple | None = None
        self.side: float | None = None       # the yaw the camera looks along (it sits behind the bot on this line)
        self.rank = 0                        # which of VIEWS it is in
        self.prev_bot: tuple | None = None
        self.walk_yaw: float | None = None
        self.view: tuple[float, float] | None = None    # the camera's last (yaw, pitch)
        self.out_to: int | None = None                  # a better view seen clear, and since when
        self.out_since = 0.0

    @property
    def dist(self) -> float:
        return VIEWS[self.rank][0] if self.rank < EYES else 0.0

    def step(self, bot: tuple, bot_yaw: float, dt: float, bot_pitch: float = 0.0) -> tuple[tuple, float, float]:
        """One tick: the camera's new place and view, from the bot's feet and head yaw and pitch."""
        look = (bot[0], bot[1] + EYE, bot[2])
        speed = math.dist(bot[::2], self.prev_bot[::2]) / dt if self.prev_bot is not None and dt > 0 else 0.0
        if self.prev_bot is not None and speed > WALK:
            self.walk_yaw = math.degrees(math.atan2(-(bot[0] - self.prev_bot[0]), bot[2] - self.prev_bot[2]))
        self.prev_bot = bot
        want = self.walk_yaw if speed > WALK and self.walk_yaw is not None else bot_yaw
        if self.side is None:
            self.side = want
        d = wrap(want - self.side)
        if speed <= WALK:     # standing and working: ignore small head turns
            d = math.copysign(max(0.0, abs(d) - DEAD_YAW), d)
        self.side = wrap(self.side + d * ease(dt, TAU_YAW))
        target = place(look, self.side, VIEWS[self.rank]) if self.rank < EYES else look
        if self.cam is None or math.dist(self.cam, target) > SNAP:
            self.cam = target
        else:
            k = ease(dt, TAU_POS)
            self.cam = tuple(c + (t - c) * k for c, t in zip(self.cam, target))
        if self.rank < EYES and math.dist(self.cam, look) > 0.8:
            aim = (look[0], look[1] + AIM_UP, look[2])
            yaw, pitch = facing(self.cam, aim)
        else:                 # at (or nearly at) the bot's eyes: look where it looks, eased
            yaw, pitch = bot_yaw, bot_pitch
            if self.view is not None:
                k = ease(dt, TAU_VIEW)
                yaw = wrap(self.view[0] + wrap(bot_yaw - self.view[0]) * k)
                pitch = self.view[1] + (bot_pitch - self.view[1]) * k
        self.view = (yaw, max(-89.0, min(89.0, pitch)))
        return self.cam, self.view[0], self.view[1]

    def clear_rank(self, rc, bot: tuple) -> int:
        """The best of VIEWS with a clear line to the bot's head, or EYES when none is."""
        look = (bot[0], bot[1] + EYE, bot[2])
        side = self.side if self.side is not None else 0.0
        for i, v in enumerate(VIEWS):
            if rc(clear_cmd(look, place(look, side, v))).strip() == "Test passed":
                return i
        return EYES

    def update_rank(self, found: int, now: float) -> None:
        """To a worse view at once (the current one is blocked); to a better one only after it has stayed clear for
        OUT_AFTER s."""
        if found >= self.rank:
            self.rank, self.out_to = found, None
        elif self.out_to is None or found > self.out_to:
            self.out_to, self.out_since = found, now
        elif now - self.out_since >= OUT_AFTER:
            self.rank, self.out_to = self.out_to, None

    def pick_view(self, rc, bot: tuple) -> int:
        self.update_rank(self.clear_rank(rc, bot), time.monotonic())
        return self.rank

    def state(self) -> str:
        if self.rank == 0:
            return "following the bot"
        if self.rank < len(DISTANCES):
            return "following the bot (pulled in: something in the way)"
        if self.rank < EYES:
            dist, off, up = VIEWS[self.rank]
            where = "from above" if up else "from in front" if abs(off) == 180 else "from the side"
            return f"following the bot ({where}: nothing behind it is clear)"
        return "following the bot (at its eyes: nothing round it is clear)"


def night_vision(rc, natural: bool) -> str:
    """Night vision for the camera's own player (hidden particles and icon), or none for natural night."""
    if natural:
        return rc(f"effect clear {CAMERA} minecraft:night_vision")
    return rc(f"effect give {CAMERA} minecraft:night_vision infinite 0 true")


def run_follow(rc) -> int:
    f, last, t_prev = Follow(), None, time.monotonic()
    t_clear = t_slow = t_night = 0.0
    dim = alive = None
    bar_off = False
    night_mode = None
    while True:
        t0 = time.monotonic()
        try:
            if t0 - t_slow >= SLOW_EVERY:
                t_slow = t0
                if not bar_off and "locatorBar" in rc("gamerule locatorBar false"):
                    bar_off = True
                    print("locator bar off", flush=True)
                if pos(rc, CAMERA) is None:
                    state = "camera not in the game"
                    raise LookupError
                if field(rc, CAMERA, "playerGameType") != "3":
                    rc(f"gamemode spectator {CAMERA}")
                    print(f"{CAMERA} set to spectator", flush=True)
                natural = os.path.exists(NATURAL_NIGHT)
                if natural != night_mode or t0 - t_night >= NIGHT_EVERY:
                    t_night = t0
                    out = night_vision(rc, natural).strip()
                    if natural != night_mode:
                        print(f"{'natural night' if natural else 'night vision on'} ({out[:60]})", flush=True)
                        night_mode = natural
                dim = field(rc, BOT, "Dimension")
                alive = bot_alive(rc)
            bot = pos(rc, BOT)
            rot = vec(rc, BOT, "Rotation")
            if bot is None or rot is None:
                state = "bot not in the game"
                raise LookupError
            if alive is False:
                state = "bot is dead (waiting for it to respawn)"
                f.cam = None          # it comes back somewhere else: jump there
                raise LookupError
            if t0 - t_clear >= CLEAR_EVERY:
                t_clear = t0
                f.pick_view(rc, bot)
            cam, yaw, pitch = f.step(bot, rot[0], max(1e-3, t0 - t_prev), rot[1] if len(rot) > 1 else 0.0)
            where = f"execute in {dim.strip(chr(34))} run " if dim and dim.strip('"').startswith("minecraft:") else ""
            rc(f"{where}tp {CAMERA} {cam[0]:.3f} {cam[1]:.3f} {cam[2]:.3f} {yaw:.1f} {pitch:.1f}")
            state = f.state()
        except LookupError:
            pass
        except OSError as e:
            state = f"no RCON ({e})"
            rc.close()
            time.sleep(1.0)
        if state != last:
            print(state, flush=True)
            last = state
        t_prev = t0
        time.sleep(max(0.0, TICK - (time.monotonic() - t0)))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=["follow", "eyes"], default="follow")
    a = p.parse_args()
    rc = Rcon()
    return run_follow(rc) if a.mode == "follow" else run_eyes(rc)


if __name__ == "__main__":
    sys.exit(main())
