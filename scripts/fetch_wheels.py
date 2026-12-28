#!/usr/bin/env python3
"""Fetch the pinned packages of a hash-pinned requirements file into a folder, skipping slow download routes.

Why (2026-12-28, pod yfwl4xlmdj7wty in EUR-IS-5): about one connection in three from that pod to PyPI's file server
(Fastly) ran at about 0.1 MB/s, the rest at 40-50 MB/s, so uv's install crawled. This fetches each file with curl,
drops any connection slower than MIN_RATE for SPEED_TIME seconds and tries again on a new one, and keeps a file only
if its sha256 is one of the requirement's pinned hashes. Then install from the folder (no index, hashes still checked):

    uv pip install --python PY --require-hashes --no-index --find-links DIR -r REQ

Usage: python3 -I fetch_wheels.py REQUIREMENTS DIR [--python-tag cp311]
Only wheels for Linux x86_64 that Python 3.11 can use are fetched (an sdist only when no such wheel exists).
Standard library plus curl. Test only.
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

MIN_RATE = 2_000_000   # bytes/s
SPEED_TIME = 4         # seconds below MIN_RATE before a connection is dropped
TRIES = 40


def parse(path):
    """name, version and pinned sha256 hashes of every requirement."""
    reqs, cur = [], None
    for line in open(path, encoding="utf-8"):
        s = line.strip()
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s\\;]+)", s)
        if m:
            cur = {"name": m.group(1), "version": m.group(2), "hashes": set()}
            reqs.append(cur)
        for h in re.findall(r"--hash=sha256:([0-9a-f]{64})", s):
            cur["hashes"].add(h)
    return reqs


def usable(filename, pytag):
    """A wheel Python 3.11 on Linux x86_64 can use."""
    if not filename.endswith(".whl"):
        return False
    parts = filename[:-4].split("-")
    py, abi, plat = parts[-3], parts[-2], parts[-1]
    if not any(p == "any" or ("linux" in p and "musl" not in p and "x86_64" in p) for p in plat.split(".")):
        return False
    want = int(pytag[2:])
    for t in py.split("."):
        if t in ("py3", "py2.py3") or t == pytag:
            return True
        if abi == "abi3" and t.startswith("cp3") and t[2:].isdigit() and int(t[2:]) <= want:
            return True
    return False


def files_for(req, pytag):
    url = f"https://pypi.org/pypi/{req['name']}/{req['version']}/json"
    with urllib.request.urlopen(url, timeout=30) as r:
        info = json.load(r)
    pinned = [f for f in info["urls"] if f["digests"]["sha256"] in req["hashes"]]
    wheels = [f for f in pinned if usable(f["filename"], pytag)]
    if wheels:
        return wheels
    sdists = [f for f in pinned if f["packagetype"] == "sdist"]
    if not sdists:
        raise SystemExit(f"no usable file for {req['name']}=={req['version']}")
    return sdists[:1]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(f, out):
    dest = os.path.join(out, f["filename"])
    want = f["digests"]["sha256"]
    if os.path.exists(dest) and sha256(dest) == want:
        return f["filename"], 0, 0.0
    tmp = dest + ".part"
    t0 = time.time()
    for n in range(1, TRIES + 1):
        rc = subprocess.run(["curl", "-sfL", "--speed-limit", str(MIN_RATE), "--speed-time", str(SPEED_TIME),
                             "--connect-timeout", "10", "-o", tmp, f["url"]]).returncode
        # a small file can finish before curl measures its speed; a big one dropped for being slow returns 28
        if rc == 0 and sha256(tmp) == want:
            os.replace(tmp, dest)
            return f["filename"], n, time.time() - t0
    raise SystemExit(f"{f['filename']}: no good copy after {TRIES} tries")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("requirements")
    ap.add_argument("out")
    ap.add_argument("--python-tag", default="cp311")
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    reqs = parse(a.requirements)
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        lists = list(ex.map(lambda r: files_for(r, a.python_tag), reqs))
    files = [f for fs in lists for f in fs]
    total = sum(f["size"] for f in files)
    print(f"{len(reqs)} requirements, {len(files)} files, {total / 1e9:.2f} GB", flush=True)
    t0 = time.time()
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for name, tries, secs in ex.map(lambda f: fetch(f, a.out), sorted(files, key=lambda f: -f["size"])):
            if tries > 1 or secs > 20:
                print(f"  {name}: {tries} tries, {secs:.0f} s", flush=True)
    print(f"FETCH DONE {total / 1e9:.2f} GB in {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    sys.exit(main())
