#!/usr/bin/env python3
"""The home-network page for this project: the video gallery plus a drag-and-drop upload page.

usage: python3 -I scripts/serve_site.py          (serves http://10.0.0.181:8000 on the home network only)
  /          the videos in runs/, read-only, as `python3 -m http.server --directory runs` did, plus byte
             ranges (HTTP 206), so a video's slider can jump to any time
             (runs/kashkick is a link to ~/kashkick/exports: the KashKick project's videos)
  /upload/   drop pictures, audio or video on the page, after choosing which project they are for:
             Live Avatar saves them in inputs/uploads/, KashKick in ~/kashkick/assets/incoming/
  /live/     the Live Avatar live test bench, forwarded to scripts/live_relay.py on 127.0.0.1:8001 while it runs
             (added 2026-12-25; the version before is serve_site.py.bak-2026-12-25). Its posts need the same
             exact host:port and a header only its page sends.
  /rules/add     (added 2026-12-29; the version before is serve_site.py.bak-2026-12-29) the "Add a rule" box on
             /safety_rules.html: one rule (8-400 characters) appended to her instructions in
             inputs/safety_rules.json, kept only if the file still loads (the page is rebuilt with it); the old file
             is copied to runs/live_logs/safety_rules_history/ first. The chat code picks it up at her next reply.
  /ratings/put   a funny-trial page's ratings (runs/funny_trial_NAME/), saved to dev/funny_trials/ratings/NAME.json
             Both need the exact host:port and a header only their page sends, like uploads.

Uploads: only .png .jpg .jpeg .webp pictures, .mp3 .wav .m4a .flac .ogg audio and .mp4 .m4v .mov .webm
video, checked by their first bytes. Pictures and audio up to 50 MB a file, video up to 4 GB a file,
16 GB in all in each project's folder, and only while 5 GB of disk stays free. A file is written to disk
as it arrives (a big video never sits in memory) under a hidden .part name, and gets its real name only
once it is complete; a broken-off upload leaves nothing behind. A file is never overwritten (a -1, -2 ...
is added to the name), nothing received is ever deleted, and nothing received is opened or run. Uploads
need a header that only the page sends and the exact host:port, so another website open in the browser
can't post files here.
"""
import argparse
import functools
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_FILE = 50 * 1024**2      # a picture or audio file
MAX_VIDEO = 4 * 1024**3      # a video file
MAX_TOTAL = 16 * 1024**3     # everything in one project's upload folder
MIN_FREE = 5 * 1024**3
TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
}
# (key, label on the page, folder). The KashKick entry is used only while ~/kashkick exists.
DEFAULT_DESTS = [
    ("liveavatar", "Live Avatar", ROOT / "inputs" / "uploads"),
    ("kashkick", "KashKick", Path.home() / "kashkick" / "assets" / "incoming"),
]
SAVE_LOCK = threading.Lock()
RULES_LOCK = threading.Lock()
RULES_FILE = ROOT / "inputs" / "safety_rules.json"
RATINGS_DIR = ROOT / "dev" / "funny_trials" / "ratings"
TRIAL_NAME = re.compile(r"funny_trial_[a-z0-9_]{1,40}")


def kind(ext):
    return TYPES[ext].split("/")[0]  # image, audio or video


def limit(ext):
    return MAX_VIDEO if kind(ext) == "video" else MAX_FILE


def looks_like(ext, head):
    """True if the file's first bytes match its extension."""
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == ".wav":
        return head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if ext == ".mp3":
        return head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0)
    if ext in (".m4a", ".mp4", ".m4v"):
        return head[4:8] == b"ftyp"
    if ext == ".mov":  # QuickTime files can also open with one of these older atoms
        return head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot")
    if ext == ".flac":
        return head.startswith(b"fLaC")
    if ext == ".ogg":
        return head.startswith(b"OggS")
    if ext == ".webm":
        return head.startswith(b"\x1a\x45\xdf\xa3")
    return False


def clean_name(raw):
    """A safe file name (letters, digits, _ and -, plus an allowed extension), or None."""
    base = raw.replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ext = base.rpartition(".")
    ext = "." + ext.lower()
    if not dot or ext not in TYPES:
        return None
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:80] or "upload"
    return stem + ext


def uploads(d):
    return [p for p in d.iterdir() if p.is_file() and p.suffix.lower() in TYPES]


def open_part(d, name):
    """Create a new hidden d/.name.partN for writing. Its suffix is not an allowed one, so it never
    shows in the list."""
    for n in range(1000):
        path = d / f".{name}.part{n}"
        try:
            return path, os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
    raise RuntimeError(f"too many unfinished uploads called {name}")


def name_new(d, name, part):
    """Give the finished part file the name d/name, or name-1, name-2 ... if taken. os.link fails if the
    name exists, so a file is never replaced."""
    stem, ext = os.path.splitext(name)
    for n in range(1000):
        path = d / (name if n == 0 else f"{stem}-{n}{ext}")
        try:
            os.link(part, path)
        except FileExistsError:
            continue
        part.unlink()
        return path
    raise RuntimeError(f"too many files called {name}")


RANGE = re.compile(r"bytes=(\d*)-(\d*)")


def byte_range(header, size):
    """The (first, last) byte that a one-range Range header asks for, "bad" if none of it is in the
    file, or None to send the whole file (no header, several ranges, or one we don't understand)."""
    m = RANGE.fullmatch((header or "").strip())
    if not m or not (m[1] or m[2]):
        return None
    if m[1]:                       # bytes=FIRST- or bytes=FIRST-LAST
        first = int(m[1])
        last = int(m[2]) if m[2] else size - 1
        if m[2] and last < first:
            return None
        if first >= size:
            return "bad"
        return first, min(last, size - 1)
    n = int(m[2])                  # bytes=-N: the last N bytes
    if n == 0 or size == 0:
        return "bad"
    return max(0, size - n), size - 1


class Part:
    """Reads at most `left` bytes of an open file, from where it stands."""

    def __init__(self, f, left):
        self.f, self.left = f, left

    def read(self, n=-1):
        if self.left <= 0:
            return b""
        data = self.f.read(self.left if n is None or n < 0 else min(n, self.left))
        self.left -= len(data)
        return data

    def close(self):
        self.f.close()


class Handler(SimpleHTTPRequestHandler):
    dests = {}             # key -> (label, folder); set in main()
    allowed_host = None    # "10.0.0.181:8000"
    rules_file = RULES_FILE
    ratings_dir = RATINGS_DIR
    min_free = MIN_FREE
    receiving = 0          # bytes promised by uploads still arriving, counted against the limits
    ranges_ok = False      # this response is a file: tell the browser it may ask for byte ranges
    live_port = 8001       # scripts/live_relay.py

    def log_request(self, code="-", size="-"):
        if self.path.startswith("/live/") and str(code).startswith("2"):
            return  # the live page polls several times a second; log only its errors
        super().log_request(code, size)

    def proxy_live(self, method):
        """Forward a /live request to the live relay on this machine, streaming its answer (the video is an
        endless multipart stream). If the relay isn't running, say so."""
        body = None
        if method == "POST":
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = -1
            if not 0 <= n <= 65536:
                return self.send_json(413, {"error": "too big"}, close=True)
            body = self.rfile.read(n)
        conn = http.client.HTTPConnection("127.0.0.1", self.live_port, timeout=30)
        try:
            headers = {"Content-Type": "application/json"} if method == "POST" else {}
            if method == "POST":
                headers["X-Live-Page"] = "1"
            conn.request(method, self.path, body=body, headers=headers)
            resp = conn.getresponse()
        except OSError:
            conn.close()
            if self.path.split("?")[0] in ("/live", "/live/"):
                data = LIVE_OFF.encode()
                self.send_response(503)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return None
            return self.send_json(503, {"error": "the live bench is not running"})
        try:
            self.send_response(resp.status)
            for k in ("Content-Type", "Content-Length", "Cache-Control"):
                v = resp.getheader(k)
                if v:
                    self.send_header(k, v)
            streaming = resp.getheader("Content-Length") is None
            if streaming:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
        finally:
            conn.close()
        return None

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.ranges_ok:
            self.send_header("Accept-Ranges", "bytes")
        super().end_headers()

    def copyfile(self, source, outputfile):
        try:
            super().copyfile(source, outputfile)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True   # the player stopped reading, e.g. it jumped to another time

    def send_range(self, f, ctype, extra=()):
        """For a Range request on the open file f: send 206 (or 416) and return what to copy (or None).
        Return False instead if the whole file should be sent. Video sliders need this to jump."""
        fs = os.fstat(f.fileno())
        modified = self.date_time_string(fs.st_mtime)
        r = byte_range(self.headers.get("Range"), fs.st_size)
        if_range = self.headers.get("If-Range")
        if r is None or (if_range is not None and if_range.strip() != modified):
            return False
        if r == "bad":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{fs.st_size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        first, last = r
        f.seek(first)
        self.send_response(206)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(last - first + 1))
        self.send_header("Content-Range", f"bytes {first}-{last}/{fs.st_size}")
        self.send_header("Last-Modified", modified)
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        return Part(f, last - first + 1)

    def send_head(self):
        """The files in runs/, as SimpleHTTPRequestHandler serves them, plus byte ranges."""
        path = self.translate_path(self.path)
        self.ranges_ok = os.path.isfile(path) and not path.endswith("/")
        if not self.ranges_ok or "Range" not in self.headers:
            return super().send_head()
        try:
            f = open(path, "rb")
        except OSError:
            return super().send_head()   # it sends the error page
        try:
            part = self.send_range(f, self.guess_type(path))
        except BaseException:
            f.close()
            raise
        if part is False:
            f.close()
            return super().send_head()
        if part is None:
            f.close()
        return part

    def send_json(self, status, obj, close=False):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if close:  # the request body was not read (or not all of it), so don't reuse the connection
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(data)

    def small_json(self, most):
        """The request's JSON object, at most `most` bytes; or None, with the error already sent."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.send_json(411, {"error": "no size sent"}, close=True)
            return None
        if not 0 < length <= most:
            self.send_json(413, {"error": f"at most {most} bytes"}, close=True)
            return None
        try:
            obj = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            obj = None
        if not isinstance(obj, dict):
            self.send_json(400, {"error": "send a JSON object"}, close=True)
            return None
        return obj

    def add_rule(self, body):
        rule = re.sub(r"\s+", " ", str(body.get("rule") or "")).strip()
        if any(unicodedata.category(c)[0] == "C" for c in rule):
            return self.send_json(400, {"error": "the rule has control characters"})
        if not 8 <= len(rule) <= 400:
            return self.send_json(400, {"error": "a rule is 8 to 400 characters"})
        page = Path(self.directory) / "safety_rules.html"
        with RULES_LOCK:
            try:
                data = json.loads(self.rules_file.read_text())
            except (OSError, ValueError) as exc:
                return self.send_json(500, {"error": f"can't read the rules file: {type(exc).__name__}"})
            rules = data.get("instructions")
            if not isinstance(rules, list):
                return self.send_json(500, {"error": "the rules file has no instructions list"})
            if rule in rules:
                return self.send_json(409, {"error": "that rule is already there"})
            now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            data["instructions"] = rules + [rule]
            data["instructions_added"] = list(data.get("instructions_added") or []) + [
                {"rule": rule, "added": now, "via": "the Add a rule box on the safety rules page"}]
            tmp = self.rules_file.with_name("." + self.rules_file.name + ".new")
            page_tmp = page.with_name("." + page.name + ".new")
            try:
                tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
                built = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "safety_page.py"),
                                        "--safety", str(tmp), "--out", str(page_tmp)],
                                       capture_output=True, text=True, timeout=60)
                if built.returncode != 0:
                    return self.send_json(500, {"error": "the rules wouldn't load with it, so nothing changed"})
                history = Path(self.directory) / "live_logs" / "safety_rules_history"
                history.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.rules_file, history / (now.replace(":", "") + ".json"))
                os.replace(tmp, self.rules_file)
                os.replace(page_tmp, page)
            except (OSError, subprocess.SubprocessError) as exc:
                return self.send_json(500, {"error": f"not saved: {type(exc).__name__}"})
            finally:
                for f in (tmp, page_tmp):
                    try:
                        f.unlink()
                    except FileNotFoundError:
                        pass
        print(f"rule added ({len(data['instructions'])} now): {rule[:80]}", flush=True)
        return self.send_json(200, {"ok": True, "count": len(data["instructions"])})

    def save_ratings(self, trial, body):
        try:
            self.ratings_dir.mkdir(parents=True, exist_ok=True)
            body["saved"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            tmp = self.ratings_dir / f".{trial}.json.new"
            tmp.write_text(json.dumps(body, indent=1, ensure_ascii=False))
            os.replace(tmp, self.ratings_dir / f"{trial}.json")
        except OSError as exc:
            return self.send_json(500, {"error": f"not saved: {type(exc).__name__}"})
        return self.send_json(200, {"ok": True})

    def folder(self, query):
        key = urllib.parse.parse_qs(query).get("to", ["liveavatar"])[0]
        return self.dests[key][1] if key in self.dests else None

    def do_GET(self):
        self.ranges_ok = False
        parts = urllib.parse.urlsplit(self.path)
        path = parts.path
        if path in ("/upload", "/upload/"):
            data = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        elif path == "/upload/dests":
            self.send_json(200, {"dests": [{"key": k, "label": v[0]} for k, v in self.dests.items()],
                                 "types": TYPES, "max_file": MAX_FILE, "max_video": MAX_VIDEO})
        elif path == "/upload/list":
            d = self.folder(parts.query)
            if d is None:
                return self.send_json(404, {"error": "no such project"})
            items = [{"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime,
                      "kind": kind(p.suffix.lower())} for p in uploads(d)]
            self.send_json(200, sorted(items, key=lambda i: -i["mtime"]))
        elif path.startswith("/upload/file/"):
            key, _, name = path[len("/upload/file/"):].partition("/")
            if key not in self.dests:
                return self.send_error(404)
            self.send_upload(self.dests[key][1], urllib.parse.unquote(name))
        elif path == "/live" or path.startswith("/live/"):
            if self.headers.get("Host") != self.allowed_host:   # a page on another site can't read it via rebinding
                return self.send_error(403)
            self.proxy_live("GET")
        else:
            super().do_GET()

    def send_upload(self, d, name):
        match = [p for p in uploads(d) if p.name == name]  # only names listed in the folder
        if not match:
            self.send_error(404)
            return
        path = match[0]
        ctype = TYPES[path.suffix.lower()]
        with open(path, "rb") as f:
            self.ranges_ok = True
            part = self.send_range(f, ctype, [("Cache-Control", "no-cache")]) if "Range" in self.headers else False
            if part is False:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                part = f
            if part is not None:
                self.copyfile(part, self.wfile)

    def do_POST(self):
        parts = urllib.parse.urlsplit(self.path)
        if parts.path.startswith("/live/"):
            if self.headers.get("Host") != self.allowed_host or self.headers.get("X-Live-Page") != "1":
                return self.send_json(403, {"error": "only from the live page"}, close=True)
            return self.proxy_live("POST")
        if parts.path == "/rules/add":
            if self.headers.get("Host") != self.allowed_host or self.headers.get("X-Rules-Page") != "1":
                return self.send_json(403, {"error": "only from the safety rules page"}, close=True)
            body = self.small_json(4096)
            return None if body is None else self.add_rule(body)
        if parts.path == "/ratings/put":
            if self.headers.get("Host") != self.allowed_host or self.headers.get("X-Ratings-Page") != "1":
                return self.send_json(403, {"error": "only from a trial page"}, close=True)
            trial = urllib.parse.parse_qs(parts.query).get("trial", [""])[0]
            if not TRIAL_NAME.fullmatch(trial) or not (Path(self.directory) / trial / "blind.json").is_file():
                return self.send_json(404, {"error": "no such trial"}, close=True)
            body = self.small_json(64 * 1024)
            return None if body is None else self.save_ratings(trial, body)
        if parts.path != "/upload/put":
            return self.send_json(404, {"error": "not found"}, close=True)
        if self.headers.get("Host") != self.allowed_host or self.headers.get("X-Upload-Page") != "1":
            return self.send_json(403, {"error": "uploads only from the upload page"}, close=True)
        d = self.folder(parts.query)
        if d is None:
            return self.send_json(404, {"error": "no such project"}, close=True)
        name = clean_name(urllib.parse.parse_qs(parts.query).get("name", [""])[0])
        if not name:
            return self.send_json(415, {"error": "only " + " ".join(TYPES) + " files"}, close=True)
        ext = os.path.splitext(name)[1]
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.send_json(411, {"error": "no file size sent"}, close=True)
        if length <= 0:
            return self.send_json(400, {"error": "the file is empty"}, close=True)
        if length > limit(ext):
            return self.send_json(413, {"error": f"over the {size_text(limit(ext))} limit for {kind(ext)}"},
                                  close=True)
        with SAVE_LOCK:
            if full := self.no_room(d, length):
                return self.send_json(507, {"error": full}, close=True)
            Handler.receiving += length
        try:
            return self.receive(d, name, ext, length)
        finally:
            with SAVE_LOCK:
                Handler.receiving -= length

    def receive(self, d, name, ext, length):
        self.connection.settimeout(60)
        part, fd = open_part(d, name)
        try:
            with os.fdopen(fd, "wb") as f:
                left, first = length, True
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        self.close_connection = True  # the browser gave up part-way
                        part.unlink(missing_ok=True)
                        return None
                    if first and not looks_like(ext, chunk[:16]):
                        part.unlink(missing_ok=True)
                        return self.send_json(415, {"error": f"this doesn't look like a real {ext} file"},
                                              close=True)
                    first = False
                    try:
                        f.write(chunk)
                    except OSError as err:  # e.g. the disk filled up while the file arrived
                        part.unlink(missing_ok=True)
                        return self.send_json(507, {"error": f"could not save it: {err.strerror}"},
                                              close=True)
                    left -= len(chunk)
            with SAVE_LOCK:
                saved = name_new(d, name, part)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        self.log_message("saved upload %s (%d bytes)", saved, length)
        return self.send_json(200, {"saved": saved.name, "size": length})

    def no_room(self, d, length):
        """Call with SAVE_LOCK held."""
        if sum(p.stat().st_size for p in uploads(d)) + Handler.receiving + length > MAX_TOTAL:
            return f"this project's upload folder would pass {size_text(MAX_TOTAL)}"
        if shutil.disk_usage(d).free - Handler.receiving - length < self.min_free:
            return "the OptiPlex disk is nearly full"
        return None


def size_text(n):
    return f"{n // 1024**3} GB" if n >= 1024**3 else f"{n // 1024**2} MB"


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Send files to the OptiPlex</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body { font-family: system-ui, sans-serif; margin: 1.5rem; background: #15131a; color: #eee; max-width: 1100px; }
h1 { font-size: 1.3rem; } h2 { font-size: 1.05rem; margin-top: 1.5rem; } a { color: #9cf; } code { color: #fc9; }
#dests { display: flex; gap: .5rem; flex-wrap: wrap; margin: 1rem 0; align-items: center; }
#dests label { background: #221f2a; border: 2px solid #443f50; border-radius: 10px; padding: .5rem .9rem; cursor: pointer; }
#dests input { margin-right: .4rem; } #dests label:has(input:checked) { border-color: #f9a; background: #2a2233; }
#drop { border: 3px dashed #776; border-radius: 14px; padding: 3rem 1rem; text-align: center;
        font-size: 1.25rem; cursor: pointer; background: #1d1a24; }
#drop.over { border-color: #f9a; background: #2a2233; }
#status div { margin: .25rem 0; } .ok { color: #8e8; } .err { color: #f88; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 1rem; }
.item { background: #221f2a; border-radius: 10px; padding: .6rem; font-size: .85rem; overflow-wrap: anywhere; }
.item img, .item video { width: 100%; border-radius: 6px; display: block; } .item audio { width: 100%; }
.meta { color: #bbb; margin-top: .3rem; }
</style></head><body>
<h1>Send pictures, audio or video to the OptiPlex</h1>
<p>First choose the project, then drag files from your computer onto the box, or click the box to choose them.
Pictures: PNG, JPG, WebP. Audio: MP3, WAV, M4A, FLAC, OGG (up to 50 MB each).
Video: MP4, MOV, M4V, WebM (up to 4 GB each).</p>
<div id="dests"><b>Project:</b></div>
<p>They are saved in the project's upload folder (<span id="where"></span>). A new file never replaces an
old one with the same name: it gets -1, -2 ... added instead. Big videos take a while: keep this page open
until the line says saved. When you're done, tell Claude in the chat which files you sent.</p>
<div id="drop" tabindex="0">Drop files here<br><small>or click to choose</small></div>
<input id="pick" type="file" multiple hidden
 accept=".png,.jpg,.jpeg,.webp,.mp3,.wav,.m4a,.flac,.ogg,.mp4,.m4v,.mov,.webm">
<div id="status"></div>
<h2>Already on the OptiPlex for <span id="which"></span> (newest first)</h2>
<div id="list" class="grid"></div>
<p><a href="/">Back to the videos</a></p>
<script>
const WHERE = {liveavatar: 'liveavatar-test/inputs/uploads/', kashkick: 'kashkick/assets/incoming/'};
const drop = document.getElementById('drop'), pick = document.getElementById('pick');
const statusBox = document.getElementById('status'), list = document.getElementById('list');
let info = null, busy = 0;
function line(text, cls) { const d = document.createElement('div'); d.textContent = text; d.className = cls || ''; statusBox.prepend(d); return d; }
function size(n) { return n >= 1073741824 ? (n / 1073741824).toFixed(2) + ' GB' : n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; }
function dest() { const c = document.querySelector('#dests input:checked'); return c ? c.value : 'liveavatar'; }
function label() { const c = document.querySelector('#dests input:checked'); return c ? c.dataset.label : ''; }
function ext(name) { const i = name.lastIndexOf('.'); return i < 0 ? '' : name.slice(i).toLowerCase(); }
function send(file) {
  return new Promise(resolve => {
    const to = dest(), lab = label(), e = ext(file.name), type = info.types[e];
    if (!type) { line('\\u2717 ' + file.name + ': this kind of file is not accepted', 'err'); return resolve(); }
    const max = type.startsWith('video/') ? info.max_video : info.max_file;
    if (file.size > max) { line('\\u2717 ' + file.name + ': ' + size(file.size) + ' is over the ' + size(max) + ' limit', 'err'); return resolve(); }
    const d = line('Sending ' + file.name + ' to ' + lab + ' (' + size(file.size) + ') ...');
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/upload/put?to=' + encodeURIComponent(to) + '&name=' + encodeURIComponent(file.name));
    xhr.setRequestHeader('X-Upload-Page', '1');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = ev => { if (ev.lengthComputable) d.textContent = 'Sending ' + file.name + ' to ' + lab + ': ' + Math.floor(100 * ev.loaded / ev.total) + '% of ' + size(ev.total); };
    xhr.onload = () => {
      let j; try { j = JSON.parse(xhr.responseText); } catch (err) { j = {error: 'HTTP ' + xhr.status}; }
      if (xhr.status === 200) { d.textContent = '\\u2713 ' + file.name + ' saved for ' + lab + ' as ' + j.saved; d.className = 'ok'; }
      else { d.textContent = '\\u2717 ' + file.name + ': ' + (j.error || 'HTTP ' + xhr.status); d.className = 'err'; }
      resolve();
    };
    xhr.onerror = () => { d.textContent = '\\u2717 ' + file.name + ': could not reach the OptiPlex, or it refused the file'; d.className = 'err'; resolve(); };
    busy++; xhr.onloadend = () => { busy--; };
    xhr.send(file);
  });
}
async function sendAll(files) { for (const f of files) await send(f); refresh(); }
window.addEventListener('beforeunload', e => { if (busy) { e.preventDefault(); e.returnValue = ''; } });
drop.addEventListener('click', () => pick.click());
drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick.click(); } });
pick.addEventListener('change', () => { sendAll([...pick.files]); pick.value = ''; });
['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => sendAll([...e.dataTransfer.files]));
// A file dropped beside the box would make the browser open it and leave this page.
window.addEventListener('dragover', e => e.preventDefault());
window.addEventListener('drop', e => e.preventDefault());
async function refresh() {
  const to = dest();
  document.getElementById('which').textContent = label();
  document.getElementById('where').textContent = WHERE[to] || to;
  const items = await (await fetch('/upload/list?to=' + encodeURIComponent(to), {cache: 'no-store'})).json();
  list.replaceChildren(...items.map(it => {
    const box = document.createElement('div'); box.className = 'item';
    const url = '/upload/file/' + encodeURIComponent(to) + '/' + encodeURIComponent(it.name);
    if (it.kind === 'image') {
      const a = document.createElement('a'); a.href = url; a.target = '_blank';
      const img = document.createElement('img'); img.src = url; img.loading = 'lazy'; img.alt = it.name;
      a.append(img); box.append(a);
    } else {
      const m = document.createElement(it.kind === 'video' ? 'video' : 'audio');
      m.controls = true; m.preload = 'none'; m.src = url; box.append(m);
    }
    const m = document.createElement('div'); m.className = 'meta';
    m.textContent = it.name + ' \\u00b7 ' + size(it.size) + ' \\u00b7 ' + new Date(it.mtime * 1000).toLocaleString();
    box.append(m); return box;
  }));
  if (!items.length) list.textContent = 'Nothing yet.';
}
async function start() {
  info = await (await fetch('/upload/dests', {cache: 'no-store'})).json();
  const saved = localStorage.getItem('uploadDest'), box = document.getElementById('dests');
  info.dests.forEach((t, i) => {
    const l = document.createElement('label'), r = document.createElement('input');
    r.type = 'radio'; r.name = 'dest'; r.value = t.key; r.dataset.label = t.label;
    r.checked = saved ? saved === t.key : i === 0;
    r.addEventListener('change', () => { localStorage.setItem('uploadDest', t.key); refresh(); });
    l.append(r, t.label); box.append(l);
  });
  if (!document.querySelector('#dests input:checked')) box.querySelector('input').checked = true;
  refresh();
}
start();
</script></body></html>
"""


LIVE_OFF = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Live test bench</title>
<meta http-equiv="refresh" content="10"></head>
<body style="font-family: system-ui, sans-serif; background: #15131a; color: #eee; margin: 2rem">
<h1 style="font-size: 1.3rem">The live test bench is off</h1>
<p>It runs only while Claude has the GPU on for a live session. This page checks again every 10 seconds.</p>
<p><a style="color: #9cf" href="/">Back to the videos</a></p></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="10.0.0.181")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--runs", default=str(ROOT / "runs"))
    ap.add_argument("--dest", action="append", metavar="KEY=FOLDER",
                    help="an upload folder; repeat for more (default: Live Avatar and, if ~/kashkick exists, KashKick)")
    ap.add_argument("--live-port", type=int, default=8001, help="where scripts/live_relay.py listens (127.0.0.1)")
    ap.add_argument("--rules-file", default=str(RULES_FILE), help="where the Add a rule box saves (a test copy: another file)")
    ap.add_argument("--ratings-dir", default=str(RATINGS_DIR), help="where trial pages' ratings are saved")
    ap.add_argument("--min-free-gb", type=float, default=MIN_FREE / 1024**3,
                    help="refuse uploads that would leave less disk free than this")
    args = ap.parse_args()
    if args.dest:
        dests = [(k, k, Path(f)) for k, _, f in (x.partition("=") for x in args.dest)]
    else:
        dests = [t for t in DEFAULT_DESTS if t[0] == "liveavatar" or t[2].parent.parent.is_dir()]
    for key, lab, folder in dests:
        folder = folder.resolve()
        folder.mkdir(parents=True, exist_ok=True)
        Handler.dests[key] = (lab, folder)
    Handler.allowed_host = f"{args.host}:{args.port}"
    Handler.live_port = args.live_port
    Handler.min_free = int(args.min_free_gb * 1024**3)
    Handler.rules_file = Path(args.rules_file).resolve()
    Handler.ratings_dir = Path(args.ratings_dir).resolve()
    handler = functools.partial(Handler, directory=str(Path(args.runs).resolve()))
    with ThreadingHTTPServer((args.host, args.port), handler) as server:
        where = ", ".join(f"{lab}: {folder}" for lab, folder in Handler.dests.values())
        print(f"videos: http://{args.host}:{args.port}/   upload page: http://{args.host}:{args.port}/upload/"
              f"   (saving into {where})", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
