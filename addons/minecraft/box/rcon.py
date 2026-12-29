#!/usr/bin/env python3
"""Send one command to the private Minecraft server's console (RCON on 127.0.0.1:25575) and print the answer.
  sudo -u mc python3 -I /srv/show/rcon.py "time query daytime"
The password is read from /srv/minecraft/server.properties (readable by the mc user only)."""
import socket, struct, sys

def props():
    out = {}
    for line in open("/srv/minecraft/server.properties"):
        if "=" in line and not line.startswith("#"):
            k, v = line.rstrip("\n").split("=", 1)
            out[k] = v
    return out

def packet(rid, kind, body):
    data = struct.pack("<ii", rid, kind) + body.encode() + b"\x00\x00"
    return struct.pack("<i", len(data)) + data

def read(s):
    n = struct.unpack("<i", s.recv(4))[0]
    data = b""
    while len(data) < n:
        data += s.recv(n - len(data))
    rid, kind = struct.unpack("<ii", data[:8])
    return rid, data[8:-2].decode(errors="replace")

def command(cmd):
    p = props()
    with socket.create_connection(("127.0.0.1", int(p.get("rcon.port", 25575))), timeout=10) as s:
        s.sendall(packet(1, 3, p["rcon.password"]))
        rid, _ = read(s)
        if rid == -1:
            raise SystemExit("rcon: wrong password")
        s.sendall(packet(2, 2, cmd))
        return read(s)[1]

if __name__ == "__main__":
    print(command(" ".join(sys.argv[1:])))
