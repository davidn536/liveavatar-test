#!/usr/bin/env python3
"""Game events for the Nova gaming add-on, as JSON lines on stdout (run as root in claudebox; the OptiPlex reads
them over SSH): python3 -I /srv/show/events.py [--player Nova] [--mindcraft-log /srv/mindcraft/run1.log]

Sources: the server log (chat, deaths, advancements), Mindcraft's log (what the bot decided and what its actions
did), and the server console every 5 s (health, food, time of day, hostile mobs near the player).
Each line: {"t": unix time, "kind": ..., "text": ..., plus details}."""
import argparse, json, os, re, sys, threading, time
sys.path.insert(0, "/srv/show")
import rcon

OUT_LOCK = threading.Lock()

def emit(kind, text, **kw):
    with OUT_LOCK:
        sys.stdout.write(json.dumps({"t": round(time.time(), 2), "kind": kind, "text": text, **kw}) + "\n")
        sys.stdout.flush()

def follow(path):
    """Yield new lines of a file, following it across rotation (like tail -F), from its end."""
    f, ino = None, None
    while True:
        try:
            st = os.stat(path)
            if f is None or st.st_ino != ino or st.st_size < f.tell():
                if f:
                    f.close()
                f, ino = open(path, errors="replace"), st.st_ino
                if not getattr(follow, "started_" + path, False):
                    f.seek(0, 2)
                    setattr(follow, "started_" + path, True)
            line = f.readline()
            if line:
                yield line.rstrip("\n")
                continue
        except FileNotFoundError:
            pass
        time.sleep(0.3)

def server_log(path, player):
    chat = re.compile(r"\]: (?:\[Not Secure\] )?<([^>]+)> (.*)$")
    adv = re.compile(r"\]: (\S+) has (?:made the advancement|completed the challenge|reached the goal) \[(.+)\]")
    for line in follow(path):
        m = chat.search(line)
        if m:
            emit("ingame_chat", m.group(2), who=m.group(1))
            continue
        m = adv.search(line)
        if m:
            emit("advancement", m.group(2), who=m.group(1))
            continue
        if re.search(rf"\]: {re.escape(player)} (was|died|drowned|fell|blew|burned|went|walked|hit|froze|starved|suffocated|tried|experienced|withered)", line):
            emit("death", line.split("]: ", 1)[1], who=player)
        elif f"]: {player} joined the game" in line or f"]: {player} left the game" in line:
            emit("presence", line.split("]: ", 1)[1], who=player)

def mindcraft_log(path):
    did = re.compile(r"Agent executed: !(\w+) and got: (.*)$")
    for line in follow(path):
        if line.startswith("executing command: !"):
            emit("bot_action", line[len("executing command: "):].strip())
        elif line.startswith("Generated response: "):
            emit("bot_says", line[len("Generated response: "):].strip())
        elif line.startswith("Agent executed:"):
            m = did.search(line)
            if m:
                emit("bot_result_start", m.group(2).strip(), command=m.group(1))
        elif line.startswith("Action output:") or re.match(r"^(Collected|Failed|Could not|Moved|Crafted|Successfully|You do not|Placed|Smelted|Don't have|No )", line):
            emit("bot_result", line.strip())

def poll(player):
    last = {}
    hostiles = ["zombie", "skeleton", "spider", "creeper", "enderman", "witch", "drowned", "husk"]
    while True:
        try:
            # each answer must name what was asked: the server shares one RCON answer buffer between connections, so
            # an answer can come back mixed with the game camera's (camera_follow.py reads 40 times a second since
            # 2027-01-01)
            ent = re.escape(player) + r" has the following entity data: "

            def num(cmd, pattern):
                m = re.search(pattern, rcon.command(cmd))
                return float(m.group(1)) if m else None
            st = {"health": num(f"data get entity {player} Health", ent + r"(-?\d+(?:\.\d+)?)[fFdD]?(?![\d.])"),
                  "food": num(f"data get entity {player} foodLevel", ent + r"(-?\d+)(?![\d.])"),
                  "daytime": num("time query daytime", r"The time is (\d+)")}
            near = {}
            for h in hostiles:
                r = rcon.command(f"execute at {player} if entity @e[type=minecraft:{h},distance=..12]")
                m = re.search(r"count: (\d+)", r)
                if m:
                    near[h] = int(m.group(1))
            st["near"] = near
            pos = re.search(ent + r"\[(-?[\d.]+(?:E-?\d+)?)d, (-?[\d.]+(?:E-?\d+)?)d, (-?[\d.]+(?:E-?\d+)?)d\]",
                            rcon.command(f"data get entity {player} Pos"))
            if pos:
                st["pos"] = [round(float(x), 1) for x in pos.groups()]
            emit("status", "", **st)
            if last:
                if st["health"] is not None and last.get("health") is not None and st["health"] < last["health"] - 0.5:
                    emit("hurt", f"health {last['health']:.0f} -> {st['health']:.0f} of 20", health=st["health"])
                d0, d1 = last.get("daytime") or 0, st["daytime"] or 0
                if d0 % 24000 < 12500 <= d1 % 24000:
                    emit("dusk", "the sun is setting")
                if d0 % 24000 < 13000 <= d1 % 24000:
                    emit("night", "night falls")
                if d0 % 24000 > 22000 and d1 % 24000 < 2000:
                    emit("morning", "morning comes")
                if near.get("creeper") and not (last.get("near") or {}).get("creeper"):
                    emit("creeper_near", "a creeper is within 12 blocks")
                new = [h for h in near if h != "creeper" and not (last.get("near") or {}).get(h)]
                if new:
                    emit("hostiles_near", ", ".join(new) + " within 12 blocks", mobs=new)
            last = st
        except Exception as exc:
            emit("poll_error", f"{type(exc).__name__}: {exc}"[:200])
        time.sleep(5)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--player", default="Nova")
    ap.add_argument("--server-log", default="/srv/minecraft/logs/latest.log")
    ap.add_argument("--mindcraft-log", default="/srv/mindcraft/run1.log")
    a = ap.parse_args()
    emit("start", "event tap started", player=a.player)
    threading.Thread(target=server_log, args=(a.server_log, a.player), daemon=True).start()
    threading.Thread(target=mindcraft_log, args=(a.mindcraft_log,), daemon=True).start()
    poll(a.player)
