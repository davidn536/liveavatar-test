"""Live test bench: the message format between the pod (scripts/live_af.py) and the OptiPlex (scripts/live_relay.py),
over one TCP connection carried by an SSH tunnel. Standard library only.

A message is a 4-byte big-endian header length, a JSON header (its "bin" field is the payload's length), then the
payload. Pod -> OptiPlex: {"t": "chunk"} with the chunk's JPEG frames concatenated (header "sizes" lists them),
{"t": "status"}, {"t": "ack"}, {"t": "log"}, {"t": "bye"}. OptiPlex -> pod: {"t": "prompt"}, {"t": "alive"},
{"t": "stop"}, {"t": "buf"} (seconds of video the OptiPlex holds), {"t": "ping"}.
"""
from __future__ import annotations

import json
import struct

MAX_HEADER = 1 << 20
MAX_PAYLOAD = 64 << 20


def pack(header: dict, payload: bytes = b"") -> bytes:
    h = json.dumps({**header, "bin": len(payload)}, separators=(",", ":")).encode()
    if len(h) > MAX_HEADER or len(payload) > MAX_PAYLOAD:
        raise ValueError("message too big")
    return struct.pack(">I", len(h)) + h + payload


def send(sock, header: dict, payload: bytes = b"") -> None:
    sock.sendall(pack(header, payload))


def _exact(f, n: int) -> bytes:
    data = f.read(n)
    if data is None or len(data) != n:
        raise EOFError("connection closed")
    return data


def recv(f) -> tuple[dict, bytes]:
    """Read one message from a binary file object (sock.makefile("rb")). Raises EOFError at the end."""
    (n,) = struct.unpack(">I", _exact(f, 4))
    if n > MAX_HEADER:
        raise ValueError("header too big")
    header = json.loads(_exact(f, n))
    if not isinstance(header, dict):
        raise ValueError("header is not an object")
    size = header.get("bin", 0)
    if not isinstance(size, int) or not 0 <= size <= MAX_PAYLOAD:
        raise ValueError("bad payload size")
    return header, (_exact(f, size) if size else b"")


def split_jpegs(header: dict, payload: bytes) -> list[bytes]:
    sizes = header.get("sizes", [])
    if sum(sizes) != len(payload):
        raise ValueError("frame sizes do not add up")
    out, at = [], 0
    for s in sizes:
        out.append(payload[at:at + s])
        at += s
    return out
