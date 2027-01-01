#!/usr/bin/env python3
"""Live test bench, OptiPlex side: carries her video from the pod to David's browser, and his prompts back.

  python3 -I scripts/live_relay.py --pod root@HOST --ssh-port PORT     a pod: opens the SSH tunnel itself
  python3 -I scripts/live_relay.py --connect 127.0.0.1:9000            a local scripts/live_af.py --fake

It listens on 127.0.0.1:8001 only; the gallery server (serve_site.py) forwards http://10.0.0.181:8000/live/ to it.
It keeps a few seconds of video in hand and plays it at a steady rate: the rate the pod makes frames at (never above
the max frame rate set on the page), a little faster or slower to keep the buffer near its target, so a slow GPU
means slower, smooth playback instead of pauses. Record saves what plays to runs/live_<date>_<time>/: video.mp4 at
the model's own 25 fps, and video_captioned.mp4 with the page's caption panel beside it (clock, what she is doing,
waiting prompts, the text box as typed, prompts as sent, frame rates), then rebuilds the gallery.
Rating buttons (good / acceptable / bad) beside each prompt she has just shown save David's verdicts to
prompt_ratings.json through scripts/prompt_ratings.py, which also writes prompt_ratings.md and
runs/prompt_ratings.html (in the gallery).
Live voice (2026-12-28): David picks one of his Fish Audio clips (Say it) and she speaks it. The relay decodes the
clip (no trimming: 16 kHz mono for the model, 48 kHz mono for playback), sends it to the pod, and plays each frame's
40 ms of her voice in lockstep with the frame: to the page (GET /live/audio.pcm, raw 48 kHz s16le, which the page
plays after Sound on) and into recordings (muxed into video.mp4). While she talks, video plays at exactly 25 fps;
before a line starts, the relay builds a lead (slower idle, and if that isn't enough, a short hold), so the GPU's
slower rate doesn't make her pause mid-sentence.
Chat replies (2026-12-28): David types a chat message as a viewer; scripts/live_chat.py has a cheap OpenRouter model
write her short reply (persona and rules in inputs/live_chat.json; every paid call logged and capped) and Fish Audio
voice it; the reply then goes out exactly like one of his clips. Optionally she glances down to read it first.
Standard library only (plus ffmpeg for recordings and clips). Test only: AI-generated video, non-explicit prompts.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import queue
import re
import socket
import signal
import subprocess
import sys
import threading
import time
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as LC  # noqa: E402
import live_proto as P  # noqa: E402
import prompt_ratings as R  # noqa: E402
from live_director import DURATION_CHUNKS, chunk_start_s  # noqa: E402

FPS = 25
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
# her voice: the clips David can pick (his Fish Audio stock-voice mp3s), and how they play
VOICE_GLOBS = ("inputs/s8_fish_*.mp3", "inputs/fish_script*.mp3", "inputs/uploads/Lionlisa-*.mp3",
               "inputs/voice_lines/*.mp3", "inputs/voice_lines/*.wav")
MODEL_RATE = 16000                      # what the pod's audio encoder takes
PLAY_RATE = 48000                       # what the page and recordings play
PLAY_BYTES = PLAY_RATE // FPS * 2       # one frame's audio, mono s16le (40 ms)
SILENCE = bytes(PLAY_BYTES)
MAX_LINE_S = 60.0
MAX_HOLD_S = 20.0                       # never hold the picture longer than this before a line, whatever happens
LINE_GRACE_S = 30.0                     # a line the pod no longer lists counts as coming this long (its first chunk)
MAX_LINES = 20                          # lines whose playback audio the relay keeps


def log(*a):
    try:
        print(time.strftime("%H:%M:%S"), *a, flush=True)
    except (OSError, ValueError):
        pass   # the terminal is gone (tmux killed): keep going, so a recording still gets saved


def clock(seconds: float) -> str:
    m, s = divmod(max(0.0, seconds), 60)
    return f"{int(m)}:{s:04.1f}"


# ---- the SSH tunnel and the link to the pod -------------------------------------------------------------------------
class Tunnel(threading.Thread):
    def __init__(self, a):
        super().__init__(daemon=True, name="tunnel")
        self.a, self.proc = a, None

    def run(self):
        while True:
            cmd = ["ssh", "-N", "-L", f"127.0.0.1:{self.a.tunnel_port}:127.0.0.1:{self.a.pod_port}",
                   "-i", str(Path(self.a.key).expanduser()), "-p", str(self.a.ssh_port),
                   "-o", "StrictHostKeyChecking=accept-new", "-o", "ExitOnForwardFailure=yes",
                   "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3", "-o", "ConnectTimeout=15",
                   self.a.pod]
            log("tunnel: starting ssh to", self.a.pod, "port", self.a.ssh_port)
            self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
            self.proc.wait()
            log("tunnel: ssh exited with", self.proc.returncode, "- again in 3 s")
            time.sleep(3)


class PodLink(threading.Thread):
    def __init__(self, state, host: str, port: int):
        super().__init__(daemon=True, name="podlink")
        self.state, self.addr = state, (host, port)
        self.sock = None
        self.lock = threading.Lock()

    @property
    def connected(self) -> bool:
        return self.sock is not None

    def send(self, header: dict, payload: bytes = b"") -> bool:
        with self.lock:
            if self.sock is None:
                return False
            try:
                P.send(self.sock, header, payload)
                return True
            except OSError:
                return False

    def run(self):
        threading.Thread(target=self._ticker, daemon=True, name="ticker").start()
        while True:
            try:
                s = socket.create_connection(self.addr, timeout=5)
                s.settimeout(30)
                f = s.makefile("rb")
                h, payload = P.recv(f)       # the pod says hello with a status first; a dead tunnel fails here
            except (OSError, EOFError, ValueError):
                time.sleep(1.0)
                continue
            with self.lock:
                self.sock = s
            log("pod link: connected")
            self.state.pod_event("connected")
            try:
                while True:
                    self.state.on_pod(h, payload)
                    h, payload = P.recv(f)
            except (OSError, EOFError, ValueError) as exc:
                log("pod link: lost:", exc)
            with self.lock:
                self.sock = None
            try:
                s.close()
            except OSError:
                pass
            self.state.pod_event("lost")
            time.sleep(1.0)

    def _ticker(self):
        n = 0
        while True:
            time.sleep(0.5)
            n += 1
            self.send({"t": "buf", "seconds": self.state.buffer_seconds()})
            if n % 10 == 0:
                self.send({"t": "ping"})


# ---- her voice: the clips ------------------------------------------------------------------------------------------
def clip_label(path: Path) -> str:
    """A readable name from a clip's file name (Fish Audio names files with dashes for spaces)."""
    stem = path.stem
    m = re.match(r"Lionlisa-\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-(.*)", stem)
    if m:
        stem = m.group(1)
    text = re.sub(r"\s+", " ", stem.replace("-", " ").replace("_", " ")).strip()
    return text[:120] or path.name


class Voices:
    """The clips on the OptiPlex David can have her speak (60 s at most). Lengths come from ffprobe; a clip is decoded
    with ffmpeg (resampled to mono, never trimmed or otherwise edited) only when it is said, and the last few are kept."""

    KEEP = 12

    def __init__(self, ffmpeg: str):
        self.ffmpeg = ffmpeg
        self.ffprobe = str(Path(ffmpeg).with_name("ffprobe"))
        self.lock = threading.Lock()
        self.cache: collections.OrderedDict = collections.OrderedDict()   # (rel, rate) -> pcm
        self.lengths: dict[tuple, float | None] = {}                        # (rel, mtime, size) -> seconds

    def files(self) -> dict[str, Path]:
        out = {}
        for g in VOICE_GLOBS:
            for f in sorted(ROOT.glob(g)):
                if f.is_file():
                    out[str(f.relative_to(ROOT))] = f
        return out

    def seconds(self, rel: str, f: Path) -> float | None:
        st = f.stat()
        key = (rel, st.st_mtime_ns, st.st_size)
        if key not in self.lengths:
            r = subprocess.run([self.ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                str(f)], capture_output=True, text=True, timeout=30, check=False)
            try:
                self.lengths[key] = float(r.stdout.strip())
            except ValueError:
                self.lengths[key] = None
        return self.lengths[key]

    def pcm(self, rel: str, rate: int) -> bytes:
        f = self.files().get(rel)
        if f is None:
            raise KeyError(rel)
        secs = self.seconds(rel, f)
        if secs is None or secs > MAX_LINE_S + 0.5:
            raise ValueError(f"{f.name} is not a clip of {MAX_LINE_S:g} s or less")
        key = (rel, rate)
        with self.lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        r = subprocess.run([self.ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(f), "-vn", "-ac", "1",
                            "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, timeout=60, check=False)
        if r.returncode != 0 or not r.stdout:
            raise ValueError(f"ffmpeg could not read {f.name}: {r.stderr.decode(errors='replace')[-200:]}")
        data = r.stdout[:len(r.stdout) // 2 * 2]
        if len(data) / 2 / rate > MAX_LINE_S + 0.5:
            raise ValueError(f"{f.name} is longer than {MAX_LINE_S:g} s")
        with self.lock:
            self.cache[key] = data
            while len(self.cache) > self.KEEP:
                self.cache.popitem(last=False)
        return data

    def catalog(self) -> list[dict]:
        out = []
        for rel, f in self.files().items():
            try:
                secs = self.seconds(rel, f)
            except (OSError, subprocess.SubprocessError) as exc:
                log("voice clip skipped:", rel, exc)
                continue
            if secs is not None and secs <= MAX_LINE_S:
                out.append({"id": rel, "label": clip_label(f), "seconds": round(secs, 1)})
        return out


def decode_audio(ffmpeg: str, data: bytes, rate: int) -> bytes:
    """Audio file bytes -> mono s16le at rate (resampled only, never trimmed)."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-vn", "-ac", "1", "-ar",
                        str(rate), "-f", "s16le", "-"], input=data, capture_output=True, timeout=60, check=False)
    if r.returncode != 0 or not r.stdout:
        raise ValueError(f"ffmpeg could not read the reply audio: {r.stderr.decode(errors='replace')[-200:]}")
    return r.stdout[:len(r.stdout) // 2 * 2]


class ChatDesk:
    """Chat messages David types as a viewer: one at a time, the brain's reply, her voice, then out as a line."""

    MAX_WAITING = 4
    DROP_AFTER_S = 120.0     # a reply the pod stopped listing this long ago, and that never played, was dropped

    def __init__(self, state, a):
        self.st = state
        self.a = a
        self.lock = threading.Lock()
        self.setup_lock = threading.Lock()
        self.items: collections.deque = collections.deque(maxlen=10)
        self.jobs: queue.Queue = queue.Queue()      # how many may wait: viewer_limits.max_waiting_chats
        self.chat = None            # live_chat.Chat, made on the first message (a config error shows there)
        self.ids = iter(range(1, 1_000_000))
        self.cfg = None
        self.runs = Path(getattr(a, "runs", ROOT / "runs"))
        self.config_path = Path(getattr(a, "chat_config", None) or LC.CONFIG)
        self.ledger = Path(getattr(a, "chat_ledger", None) or LC.LEDGER)
        self.model = getattr(a, "chat_model", None) or None
        self.log_path = self.runs / "live_logs" / "chat_log.jsonl"
        self.audio_dir = self.runs / "live_logs" / "chat_audio"
        self._spent = (0.0, None, None)
        threading.Thread(target=self._worker, daemon=True, name="chat").start()

    def _setup(self):
        with self.setup_lock:
            if self.chat is None:
                cfg = LC.load_config(self.config_path)
                budget = LC.Budget(self.ledger, float(cfg.get("budget_usd", 5.0)), purpose="live")
                self.chat, self.cfg = LC.Chat(cfg, budget, self.model, config_path=self.config_path), cfg
            return self.chat

    def _state(self, it: dict, now: float) -> str:
        """An item's state as the page shows it: a sent reply becomes speaking, spoken or dropped."""
        s = it.get("state")
        if s != "queued":
            return s
        line = it.get("line")
        if line is not None and line.get("started"):
            return "spoken" if now - line.get("started_at", now) > (it.get("seconds") or 0) + 1 else "speaking"
        if (line is None or self.st.lines.get(it.get("client_id")) is not line
                or now - line.get("seen", now) > self.DROP_AFTER_S):
            return "dropped"     # refused late, cut by a restart or a lost link: it will never play
        return "queued"

    def submit(self, name: str, text: str, read_first: bool) -> dict:
        chat = self._setup()
        with self.setup_lock:       # a rule added on the review page holds from this message on
            note = chat.refresh()
            self.cfg = chat.cfg
        if note:
            print("chat:", note, flush=True)
        name, text = LC.clean_viewer(name, text, *LC.viewer_limits(self.cfg))
        if not text:
            raise ValueError("type a chat message")
        now = time.time()
        with self.lock:      # a reply still to come: no glance, or every glance would play before any reply
            waiting = any(self._state(it, now) in ("thinking", "voicing", "queued") for it in self.items)
        read_first = bool(read_first) and not waiting
        item = {"id": next(self.ids), "name": name, "text": text, "state": "thinking", "t": time.time(),
                "model": chat.brain.model, "read_first": read_first}
        if waiting:
            item["note"] = "no glance: she has a reply waiting"
        limit = int(((self.cfg.get("safety") or {}).get("viewer_limits") or {}).get("max_waiting_chats",
                                                                                  self.MAX_WAITING))
        with self.lock:
            if self.jobs.qsize() >= limit:
                raise ValueError(f"{limit} chat messages are already waiting for her")
            self.jobs.put_nowait(item)
        with self.lock:
            self.items.append(item)
        if read_first:       # she glances down to read it while the reply is written and voiced
            rf = self.cfg.get("read_first") or {}
            if rf.get("text") and not self.st.link.send({"t": "prompt", "text": rf["text"],
                                                         "seconds": int(rf.get("seconds", 3)), "full": False,
                                                         "client_id": "read-" + uuid.uuid4().hex[:8]}):
                item["note"] = "not connected to the GPU: no glance"
        return item

    def _worker(self):
        while True:
            item = self.jobs.get()
            try:
                self._handle(item)
            except Exception as exc:      # keep the desk alive whatever happens to one message
                item.update(state="error", error=f"{type(exc).__name__}: {exc}"[:300])
            self._log(item)

    def _handle(self, item: dict):
        chat = self.chat
        st = self.st
        t0 = time.time()
        try:
            r = chat.brain.reply(item["name"], item["text"], list(chat.history))
        except LC.ChatError as exc:
            item.update(state="error", error=str(exc)[:300])
            return
        item.update(say=r["say"], action=r["action"], brain_s=r["seconds"], usd=r["usd"], flags=r["flags"],
                    provider=r.get("provider"), state="voicing")
        try:
            audio, vusd, vsecs = chat.voice.speak(r["say"], "wav")
        except LC.ChatError as exc:
            item.update(state="error", error=str(exc)[:300])
            return
        item.update(voice_s=round(vsecs, 2), voice_usd=vusd)
        try:
            self.audio_dir.mkdir(parents=True, exist_ok=True)
            f = self.audio_dir / time.strftime(f"%Y-%m-%d_%H%M%S_{st.run_tag}_{item['id']}.wav")
            f.write_bytes(audio)
            item["audio_file"] = str(f.relative_to(self.runs))
        except OSError:
            pass
        pcm16, pcm48 = decode_audio(self.a.ffmpeg, audio, MODEL_RATE), decode_audio(self.a.ffmpeg, audio, PLAY_RATE)
        secs = len(pcm16) / 2 / MODEL_RATE
        if secs > MAX_LINE_S:
            item.update(state="error", error=f"her reply is {secs:.0f} s, longer than {MAX_LINE_S:g} s")
            return
        label = f'chat {item["name"]}: "{item["text"][:60]}" / she says: "{r["say"][:140]}"'
        code, res = st.send_line(pcm16, pcm48, label, r["action_text"],
                                 {"chat": {k: item.get(k) for k in ("id", "name", "text", "say", "action", "model")}})
        item["ready_s"] = round(time.time() - t0, 2)
        if code != 200:
            item.update(state="error", error=res.get("error", "not sent"))
            return
        item.update(state="queued", line_id=res.get("id"), seconds=res.get("seconds"), client_id=res["client_id"],
                    line=st.lines.get(res["client_id"]))
        # only a reply that was sent joins the history her next replies follow on from
        chat.history.append({"name": r["name"], "text": r["text"], "say": r["say"], "action": r["action"]})

    def _log(self, item: dict):
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            row = {k: v for k, v in item.items() if k != "line"}
            row["t"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(item["t"]))
            with self.log_path.open("a") as f:
                f.write(json.dumps(row) + "\n")
        except OSError:
            pass

    def view(self) -> dict:
        now = time.time()
        out = []
        with self.lock:
            items = list(self.items)
        for it in reversed(items):
            v = {k: it.get(k) for k in ("id", "name", "text", "state", "say", "action", "brain_s", "voice_s",
                                        "ready_s", "usd", "flags", "error", "line_id", "seconds", "model", "note")}
            v["state"] = self._state(it, now)
            out.append(v)
        spent = cap = spend_error = None
        if self.chat is not None:
            if now - self._spent[0] > 2.0:       # the page asks every 0.4 s; read the log at most every 2 s
                try:
                    self._spent = (now, self.chat.budget.spent(), None)
                except Exception as exc:         # a broken log line stops paid calls; say so on the page
                    self._spent = (now, None, str(exc)[:200])
            spent, spend_error, cap = self._spent[1], self._spent[2], self.chat.budget.cap
        return {"items": out, "spent_usd": spent, "cap_usd": cap, "spend_error": spend_error,
                "model": self.chat.brain.model if self.chat else self.model}


# ---- recording ------------------------------------------------------------------------------------------------------
class Recorder:
    def __init__(self, state, a):
        self.state, self.a = state, a
        self.on = False
        self.saving: list[str] = []          # recordings still being finished
        self.saved: list[str] = []
        self.finishers: list[threading.Thread] = []
        self.lock = threading.Lock()

    def start(self) -> str:
        with self.lock:
            if self.on:
                return self.name
            base = "live_" + time.strftime("%Y-%m-%d_%H%M%S")
            self.name, i = base, 1
            while (Path(self.a.runs) / self.name).exists():
                i += 1
                self.name = f"{base}-{i}"
            self.dir = Path(self.a.runs) / self.name
            self.dir.mkdir(parents=True)
            self.n = 0
            self.times: list[list] = []   # [frame number, wall time] every 25 frames: lines the video up with other
            self.stats = {"dropped": 0, "voiced": False}   # recordings (the gaming show's view), since it plays slower
            self.changes: list[tuple[int, tuple]] = []
            self.last_panel = None
            self.t0 = time.time()
            self.sent: list[dict] = []
            self.rated: list[dict] = []
            self.sessions: set = set()
            self.q: collections.deque = collections.deque()
            self.cv = threading.Condition()
            # a fragmented mp4: playable up to the last second written even if ffmpeg or the relay is killed
            self.proc = subprocess.Popen(
                [self.a.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate",
                 str(FPS), "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                 "-pix_fmt", "yuv420p", "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
                 str(self.dir / "video.mp4")],
                stdin=subprocess.PIPE)
            # her voice, one frame's 40 ms per frame, so it stays in step with the video whatever the live rate
            self.wav = wave.open(str(self.dir / "audio.wav"), "wb")
            self.wav.setnchannels(1)
            self.wav.setsampwidth(2)
            self.wav.setframerate(PLAY_RATE)
            self.lines: list[dict] = []
            # the writer gets this recording's own queue, lock, ffmpeg and counters (a new recording replaces
            # self.q etc. while this one may still be draining)
            self.writer = threading.Thread(target=self._write, args=(self.q, self.cv, self.proc, self.stats, self.wav),
                                           daemon=True, name="recwriter")
            self.writer.start()
            self.on = True
            log("recording to", self.dir)
            return self.name

    @staticmethod
    def _write(q, cv, proc, stats, wav):
        try:
            while True:
                with cv:
                    while not q:
                        cv.wait()
                    item = q.popleft()
                if item is None:
                    break
                jpeg, audio = item
                try:
                    proc.stdin.write(jpeg)
                except OSError:
                    stats["dropped"] += 1
                    continue
                wav.writeframes(audio)
                if audio is not SILENCE:
                    stats["voiced"] = True
        finally:
            wav.close()

    def frame(self, jpeg: bytes, panel: tuple, session, audio: bytes = SILENCE) -> None:
        if not self.on:
            return
        with self.cv:
            if len(self.q) > 750:          # 30 s behind: ffmpeg cannot keep up; drop rather than grow
                self.stats["dropped"] += 1
                return
            if panel != self.last_panel:
                self.changes.append((self.n, panel))
                self.last_panel = panel
            self.sessions.add(session)
            if self.n % FPS == 0:
                self.times.append([self.n, round(time.time(), 3)])
            self.n += 1
            self.q.append((jpeg, audio))
            self.cv.notify()

    def note_sent(self, item: dict) -> None:
        if self.on:
            self.sent.append({**item, "at_s": round(self.n / FPS, 2)})

    def note_line(self, item: dict) -> None:
        if self.on:
            self.lines.append({**item, "at_s": round(self.n / FPS, 2), "sent_wall": round(time.time(), 3)})

    def update_line(self, client_id: str | None, **fields) -> None:
        """Add timings to a line already noted (the pod's answer, her first word on screen), so the lag from a game
        moment to her voice can be measured from the recording alone (addons/minecraft/lag_report.py)."""
        if self.on and client_id:
            with self.lock:
                for ln in reversed(self.lines):
                    if ln.get("client_id") == client_id:
                        for k, v in fields.items():
                            ln.setdefault(k, v)
                        break

    def note_line_aired(self, client_id: str | None) -> None:
        """Her first word of a line plays now (wall time and the recording's time)."""
        self.update_line(client_id, aired_wall=round(time.time(), 3), aired_s=round(self.n / FPS, 2))

    def note_rated(self, item: dict) -> None:
        if self.on:
            self.rated.append({**item, "at_s": round(self.n / FPS, 2)})

    def stop(self) -> None:
        with self.lock:
            if not self.on:
                return
            self.on = False
            with self.cv:
                self.q.append(None)
                self.cv.notify()
            job = dict(name=self.name, dir=self.dir, n=self.n, changes=list(self.changes), t0=self.t0, t1=time.time(),
                       sent=list(self.sent), rated=list(self.rated), sessions=sorted(self.sessions), stats=self.stats,
                       lines=list(self.lines), times=list(self.times),
                       writer=self.writer, proc=self.proc)
            self.saving.append(self.name)
            t = threading.Thread(target=self._finish, args=(job,), daemon=True, name="recfinish")
            self.finishers.append(t)
        t.start()

    def wait_saved(self, timeout: float) -> None:
        """On exit: let recordings finish saving (main joins these; they are daemon threads)."""
        end = time.time() + timeout
        for t in list(self.finishers):
            t.join(max(0.0, end - time.time()))

    def _finish(self, job):
        try:
            job["writer"].join()
            job["proc"].stdin.close()
            job["proc"].wait()
            if job["n"] == 0:
                log("recording", job["name"], "has no frames: not added to the gallery")
                return
            # recorded as a fragmented mp4 (safe if killed); now rewrite it as a normal one (no re-encode), so every
            # player shows its length and seeks well. If that fails, the fragmented one stays.
            src, tmp = job["dir"] / "video.mp4", job["dir"] / "video_remux.mp4"
            r = subprocess.run([self.a.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-c", "copy",
                                "-movflags", "+faststart", str(tmp)], check=False)
            if r.returncode == 0 and tmp.stat().st_size > 0:
                tmp.replace(src)
            # her voice into the video (AAC); without it the video stays silent and audio.wav stays beside it
            wav, av = job["dir"] / "audio.wav", job["dir"] / "video_av.mp4"
            has_voice = False
            if wav.exists() and job["stats"].get("voiced"):
                r = subprocess.run([self.a.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-i",
                                    str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                                    "-movflags", "+faststart", str(av)], check=False)
                if r.returncode == 0 and av.stat().st_size > 0:
                    av.replace(src)
                    wav.unlink()
                    has_voice = True
            elif wav.exists():
                wav.unlink()               # she never spoke: the video stays silent, as before
            pods = self.state.pod_status or {}
            settings = {
                "run": job["name"], "model": "AvatarForever (LTX-2.3 22B distilled, autoregressive) - LIVE TEST BENCH",
                "kind": "live bench recording", "recorded_from": job["t0"], "recorded_to": job["t1"],
                "frames": job["n"], "fps": FPS, "dropped_frames": job["stats"]["dropped"],
                "sessions": job["sessions"], "mode": pods.get("mode"), "prompts_sent": job["sent"],
                "prompts_rated": job["rated"], "lines_spoken": job["lines"],
                "frame_times": "frame_times.json: [frame, wall time] every 25 frames (it played live slower than 25 fps)",
                "audio": ("her voice (David's Fish Audio clips), 48 kHz mono AAC, in step with the frames"
                          if has_voice else "none"),
                "note": (f"LIVE TEST BENCH recording, {job['n'] / FPS:.0f} s, {len(job['sent'])} prompt(s) typed live, "
                         f"{len(job['lines'])} line(s) spoken. "
                         "Saved at the model's own 25 fps (live it played at the rate shown in the panel). "
                         "The captioned copy shows the panel: what she was told, the text box, the frame rates."),
            }
            # settings first, so the plain video reaches the gallery even if the captioned copy fails
            (job["dir"] / "settings.json").write_text(json.dumps(settings, indent=2))
            (job["dir"] / "frame_times.json").write_text(json.dumps(job.get("times", [])))
            self._captions(job)
            if Path(self.a.runs).resolve() == (ROOT / "runs").resolve():
                subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "make_gallery.py")], check=False,
                               stdout=subprocess.DEVNULL)
            self.saved.append(job["name"])
            log("recording saved:", job["dir"])
        except Exception as exc:  # noqa: BLE001 - report it on the page
            log("recording failed:", exc)
            self.state.add_log("error", f"recording {job['name']} failed: {exc}")
        finally:
            with self.lock:
                if job["name"] in self.saving:
                    self.saving.remove(job["name"])

    def _captions(self, job):
        n, changes = job["n"], job["changes"]
        if n == 0:
            return
        duration = n / FPS
        W, H, L = 896, 832, 468
        styles = [
            ("Small", 15, "&H00B0B0B0", 0, 7, 20), ("Clock", 40, "&H00FFFFFF", 1, 7, 46),
            ("Head", 16, "&H0080D0FF", 1, 7, 110), ("Now", 21, "&H00FFFFFF", 0, 7, 134),
            ("NowUser", 21, "&H004D4DFF", 1, 7, 134), ("QueueUser", 16, "&H004D4DFF", 1, 7, 354),
            ("QHead", 16, "&H0080D0FF", 1, 7, 330), ("Queue", 16, "&H00D8D8D8", 0, 7, 354),
            ("THead", 16, "&H00A0FFA0", 1, 7, 480), ("Draft", 19, "&H00FFFFFF", 0, 7, 504),
            ("Sent", 18, "&H00FFC0FF", 1, 7, 630), ("Foot", 15, "&H00A0A0A0", 0, 1, 20),
        ]
        ass = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
               "[V4+ Styles]",
               "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
               "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
               "Alignment, MarginL, MarginR, MarginV, Encoding"]
        for name, size, colour, bold, align, mv in styles:
            ass.append(f"Style: {name},DejaVu Sans,{size},{colour},{colour},&H00000000,&H00000000,{bold},0,0,0,"
                       f"100,100,0,0,1,0,0,{align},{L},20,{mv},1")
        ass += ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

        def ts(t):
            h, rem = divmod(t, 3600)
            m, s = divmod(rem, 60)
            return f"{int(h)}:{int(m):02d}:{s:05.2f}"

        def esc(text):
            return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")

        def ev(t0, t1, style, text):
            if text and t1 > t0:
                ass.append(f"Dialogue: 0,{ts(t0)},{ts(t1)},{style},,0,0,0,,{esc(text)}")

        ev(0, duration, "Small", f"AI-GENERATED · LIVE TEST BENCH · {job['name']}")
        for i in range(int(duration * 10) + 1):
            t0, t1 = i / 10, min((i + 1) / 10, duration)
            ev(t0, t1, "Clock", clock(t0))
        fields = ["Head", "Now", "QHead", "Queue", "THead", "Draft", "Sent", "Foot"]
        for idx, (start, panel) in enumerate(changes):
            end = changes[idx + 1][0] if idx + 1 < len(changes) else n
            mine = str(panel[0]).startswith("NOW: YOUR")
            for style, text in zip(fields, panel):
                if style == "Now" and mine:
                    style = "NowUser"      # David's prompts: bold red
                elif style == "Queue":
                    style = "QueueUser"    # only his prompts wait
                ev(start / FPS, end / FPS, style, text)
        sub = job["dir"] / "captions.ass"
        sub.write_text("\n".join(ass) + "\n")
        vf = f"pad={W}:{H}:0:0:color=0x141414,subtitles=filename={sub}:fontsdir={FONT_DIR}"
        subprocess.run([self.a.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(job["dir"] / "video.mp4"),
                        "-vf", vf, "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
                        "-c:a", "copy", "-movflags", "+faststart", str(job["dir"] / "video_captioned.mp4")], check=True)


# ---- the state, and the player --------------------------------------------------------------------------------------
class State:
    def __init__(self, a):
        self.a = a
        self.lock = threading.Lock()
        self.cv = threading.Condition(self.lock)
        self.buffer: collections.deque = collections.deque()     # (jpeg, chunk header, index in chunk)
        self.current = None
        self.frame_id = 0
        self.pod_status: dict | None = None
        self.pod_mode = None
        self.logs: collections.deque = collections.deque(maxlen=12)
        self.acks: dict = {}
        self.started = time.time()       # the page reconnects its video when this changes (a relay restart)
        self.arrivals: collections.deque = collections.deque(maxlen=60)   # (time, frames)
        self.played: collections.deque = collections.deque(maxlen=200)
        self.max_fps = float(a.max_fps)
        self.target_buffer = float(a.target_buffer)    # seconds of video in hand; the page's slider sets it
        self.stalls = 0
        self.draft = ""
        self.last_sent: dict | None = None
        self.bye: dict | None = None
        self.stats_text = ""
        self.voices = Voices(a.ffmpeg)
        self.lines: dict[str, dict] = {}       # lines sent from here, by client_id: playback audio, label, length
        self.listeners: list[queue.Queue] = []  # pages playing her voice (GET /live/audio.pcm)
        self.holding: str | None = None        # a line waiting for its lead (shown on the page)
        self.hold_since: float | None = None
        self.max_lead_s = float(getattr(a, "max_lead_s", 18.0))
        # "whole" (since 2027-01-01): a line starts only once all of it is in hand (up to max_lead_s), so a redo
        # burst can't freeze her mid-sentence; the wait falls before she speaks, where it reads as a pause.
        # "rate": the older rule (enough that the GPU's recent rate covers the rest)
        self.line_lead = str(getattr(a, "line_lead", "whole"))
        # a second picture beside her on the page (since 2027-01-01: the gaming show's game, /frame.jpg on the Beelink's
        # pages), shown delay_s behind so what she says lines up with it; None: no side view
        sv = getattr(a, "side_view", None)
        self.side = ({"url": sv, "label": str(getattr(a, "side_label", "side view")),
                      "delay_s": float(getattr(a, "side_delay_s", 0.0))} if sv else None)
        self.recorder = Recorder(self, a)
        self.link: PodLink | None = None
        self.desk = ChatDesk(self, a) if not getattr(a, "no_chat", False) else None
        # the prompts she has just shown (newest last), for the rating buttons; aired_id = this relay run, session,
        # and the block's first chunk, so every showing is rated on its own
        self.aired: collections.deque = collections.deque(maxlen=16)
        self.run_tag = uuid.uuid4().hex[:6]
        self.seeds: dict = {}
        self.last_rated: dict | None = None
        self.ratings = R.Store(a.ratings)
        try:
            self.rating_counts = self.ratings.counts()
        except (OSError, ValueError) as exc:     # keep the video going; rating will show the error
            self.rating_counts = {}
            self.add_log("error", f"the prompt ratings file can't be read: {exc}")

    def add_log(self, level: str, text: str) -> None:
        self.logs.append({"time": time.strftime("%H:%M:%S"), "level": level, "text": text})

    def pod_event(self, what: str) -> None:
        self.add_log("info" if what == "connected" else "warn",
                     "connected to the GPU" if what == "connected" else "lost the link to the GPU")

    def on_pod(self, h: dict, payload: bytes) -> None:
        t = h.get("t")
        if t == "chunk":
            frames = P.split_jpegs(h, payload)
            with self.cv:
                for i, jpeg in enumerate(frames):
                    self.buffer.append((jpeg, h, i))
                self.arrivals.append((time.time(), len(frames)))
                self.cv.notify_all()
        elif t == "status":
            self.pod_status = h
            self.pod_mode = h.get("mode")
            with self.cv:
                for it in h.get("queue") or []:
                    line = self.lines.get(it.get("client_id"))
                    if line is not None:
                        line["seen"] = time.time()      # still waiting on the pod: still coming
            if h.get("seed") is not None:      # a relay that joins mid-session missed the session message
                self.seeds.setdefault(h.get("session"), h.get("seed"))
        elif t == "ack":
            ack_after = None
            with self.cv:
                self.acks[h.get("client_id")] = h
                line = self.lines.get(h.get("client_id"))
                if line is not None:
                    ack_after = line["ack_after_s"] = round(time.time() - line["t"], 2)
                while len(self.acks) > 200:          # keep it small
                    self.acks.pop(next(iter(self.acks)))
                if h.get("error"):
                    self.lines.pop(h.get("client_id"), None)    # a refused line (even if the answer came late)
                self.cv.notify_all()
            if ack_after is not None:     # outside the lock (the recorder has its own)
                self.recorder.update_line(h.get("client_id"), ack_after_s=ack_after)
            if h.get("error"):
                self.recorder.update_line(h.get("client_id"), refused=str(h["error"])[:200])
                self.add_log("error", f"prompt refused: {h['error']}")
        elif t == "log":
            self.add_log(h.get("level", "info"), h.get("text", ""))
        elif t == "session":
            self.bye = None
            self.seeds[h.get("session")] = h.get("seed")
            self.add_log("info", f"session {h.get('session')} started (seed {h.get('seed')}, {h.get('mode')})")
        elif t == "bye":
            self.bye = h
            self.add_log("warn", f"the GPU side stopped: {h.get('reason')}"
                         + (" - the pod is switching itself off" if h.get("stop_pod") else ""))

    def buffer_seconds(self) -> float:
        return len(self.buffer) / FPS

    def arrival_fps(self) -> float | None:
        now = time.time()
        recent = [(t, n) for t, n in self.arrivals if now - t < 20.0]
        if len(recent) < 3:
            return None
        span = recent[-1][0] - recent[0][0]
        return sum(n for _, n in recent[1:]) / span if span > 0 else None

    def play_fps(self) -> float | None:
        now = time.monotonic()
        recent = [t for t in self.played if now - t < 5.0]
        if len(recent) < 10:
            return None
        return (len(recent) - 1) / (recent[-1] - recent[0])

    def rate(self) -> float:
        cur = self.current
        if cur is not None and (cur[1].get("entry") or {}).get("kind") == "say":
            return float(FPS)          # she is talking: real speed, or her lips leave the voice behind
        arr = self.arrival_fps()
        if arr is None:                # the GPU has paused (a long redo burst): go by its last rate, not full speed
            arr = getattr(self, "last_gen", None)
        base = self.max_fps if arr is None else min(self.max_fps, arr)
        target = self.target_buffer
        adj = 1.0 + 0.3 * (self.buffer_seconds() - target) / target
        lo = 0.85
        with self.cv:
            at = self._next_line_start()
            g = self.gen_rate()
            if (at is not None and not self._lead_ok(at)) or (at is None and self._pending_short(g)):
                lo = adj = 0.65        # a line is coming and the lead is short: slow the idle down to build it
        return max(5.0, min(self.max_fps, base * max(lo, min(1.15, adj))))

    # ---- her voice: lockstep audio and the lead before a line ------------------------------------------------------
    def frame_audio(self, h: dict, i: int) -> bytes:
        """The 40 ms of her voice that go with frame i of this chunk (silence when she isn't speaking a line)."""
        sp = (h.get("entry") or {}).get("speech")
        line = self.lines.get(sp.get("client_id")) if sp else None
        if line is None:
            return SILENCE
        if not line.get("started"):
            line["started"] = True
            line["started_at"] = time.time()
            self.recorder.note_line_aired(sp.get("client_id"))
        off = (h.get("frame0", 0) + i - int(sp["start_token"])) * PLAY_BYTES
        pcm = line["pcm"]
        if off < 0 or off >= len(pcm):
            return SILENCE
        part = pcm[off:off + PLAY_BYTES]
        return part + SILENCE[len(part):]

    def lead_needed(self, frames: int, g: float | None) -> float:
        """Frames to hold before a line of this many frames starts (at most --max-lead-s): all of them (--line-lead
        whole), or enough that it plays through at 25 fps while the GPU makes the rest at 85% of its recent rate,
        with half a second to spare (--line-lead rate)."""
        need = frames * max(0.0, 1.0 - 0.85 * (g or 0.0) / FPS) + FPS / 2
        if self.line_lead == "whole":
            need = max(need, frames)
        return min(need, self.max_lead_s * FPS)

    def _pending_short(self, g: float | None) -> bool:
        """(Under the lock.) A line was sent and hasn't started, and the video in hand is short of its lead: start
        building it now, while the line waits its turn, rather than freezing her just before she speaks."""
        now = time.time()
        for line in list(self.lines.values()):
            if not line.get("started") and now - line.get("seen", 0) < LINE_GRACE_S:
                return len(self.buffer) < self.lead_needed(line["frames_est"], g)
        return False

    def gen_rate(self) -> float | None:
        """The GPU's recent rate, or the last one measured (it reads None while the pod pauses at its buffer cap)."""
        g = self.arrival_fps()
        if g is not None:
            self.last_gen = g
        return g if g is not None else getattr(self, "last_gen", None)

    def trim_lines(self) -> None:
        """(Under the lock.) Keep at most MAX_LINES lines' audio: drop those that have played or are no longer
        coming first, oldest first; never one still on its way."""
        now = time.time()
        for cid in list(self.lines):
            if len(self.lines) <= MAX_LINES:
                break
            line = self.lines[cid]
            if line.get("started") or now - line.get("seen", 0) > 600:
                self.lines.pop(cid)

    def _next_line_start(self) -> int | None:
        """(Under the lock.) Where in the buffer the next line's first frame is, if one is waiting there."""
        for n, (_, h, i) in enumerate(self.buffer):
            e = h.get("entry") or {}
            if e.get("kind") == "say":
                if (e.get("part") or [1])[0] == 1 and i == 0:
                    return n
                return None            # mid-line: it has already started
        return None

    def _lead_ok(self, at: int) -> bool:
        """(Under the lock.) Can the line whose first frame is buffer[at] play through at 25 fps without running out?
        It can if all its frames are here, or if those here plus those the GPU makes meanwhile (at 85% of its recent
        rate) cover it with half a second to spare."""
        if self.bye:
            return True
        if self.hold_since is not None and time.time() - self.hold_since > MAX_HOLD_S:
            return True                # never freeze her longer than this, whatever went wrong
        h0 = self.buffer[at][1]
        e0 = h0.get("entry") or {}
        total = 32 * int((e0.get("part") or [1, 1])[1])
        have, followed = 0, False
        for _, h, _i in list(self.buffer)[at:]:
            if (h.get("entry") or {}).get("key") != e0.get("key") or h.get("session") != h0.get("session"):
                followed = True        # something else comes after it: no more of this line is on its way
                break
            have += 1
        if have >= total or followed:
            return True
        return have >= self.lead_needed(total, self.gen_rate())   # (capped: the GPU side stops at its buffer cap)

    def player(self) -> None:
        while True:
            try:
                self._play()
            except Exception as exc:  # noqa: BLE001 - keep playing
                log("player error (restarting it):", repr(exc))
                time.sleep(0.5)

    def _play(self) -> None:
        playing = False
        next_t = time.monotonic()
        last_stats = 0.0
        while True:
            now = time.monotonic()
            if now - last_stats > 1.0:
                last_stats = now
                gen, play = self.arrival_fps(), self.play_fps()
                self.stats_text = (f"GPU making {gen:.1f} fps" if gen else "GPU making -") + " · " + \
                                  (f"playing {play:.1f} fps" if play else "playing -") + \
                                  f" · buffer {self.buffer_seconds():.1f} s · max {self.max_fps:g} fps"
            with self.cv:
                n = len(self.buffer)
                if not playing:
                    need = self.target_buffer if self.stalls == 0 else 1.3
                    if n and (n / FPS >= need or self.bye):
                        playing, next_t = True, now
                    else:
                        self.cv.wait(timeout=0.05)
                        continue
                if n == 0:
                    playing = False
                    if self.bye:
                        if self.recorder.on:
                            self.recorder.stop()
                    else:
                        self.stalls += 1
                    continue
                if now < next_t:
                    wait = next_t - now
                elif self._next_line_start() == 0 and not self._lead_ok(0):
                    # a line starts with the next frame and its lead is still short: hold this frame (she stays
                    # still for a moment) rather than run dry mid-sentence
                    e = self.buffer[0][1].get("entry") or {}
                    if self.holding != e.get("key"):
                        self.holding, self.hold_since = e.get("key"), time.time()
                        self.add_log("info", f"building a lead for line #{e.get('user_id')} before she speaks")
                    self.cv.wait(timeout=0.05)
                    continue
                else:
                    wait = 0.0
                    self.holding = self.hold_since = None
                    jpeg, h, i = self.buffer.popleft()
                    self.current = (jpeg, h, i)
                    self.frame_id += 1
                    if i == 0:
                        self._note_aired(h)
                    self.cv.notify_all()
            if wait:
                time.sleep(min(wait, 0.02))
                continue
            self.played.append(now)
            audio = self.frame_audio(h, i)
            for q in list(self.listeners):
                try:
                    q.put_nowait(audio)
                except queue.Full:      # a page that isn't reading: drop its oldest piece
                    try:
                        q.get_nowait()
                        q.put_nowait(audio)
                    except (queue.Empty, queue.Full):
                        pass
            self.recorder.frame(jpeg, self.panel_tuple(), h.get("session"), audio)
            step = 1.0 / self.rate()
            next_t += step
            if next_t < now - 0.2:
                next_t = now + step    # after a stall or a hold: carry on at the normal pace, no catch-up burst

    # what the caption panel shows (the page draws it from status(); recordings from panel_tuple())
    def now_playing(self) -> dict | None:
        cur = self.current
        if cur is None:
            return None
        _, h, i = cur
        e = h.get("entry", {})
        return {"session": h.get("session"), "chunk": h.get("chunk"), "t_s": (h.get("frame0", 0) + i) / FPS,
                "kind": e.get("kind"), "label": e.get("label"), "action": e.get("action"), "part": e.get("part"),
                "user_id": e.get("user_id"), "redo": h.get("redo")}

    # ---- rating her prompts -------------------------------------------------------------------------------------
    def _note_aired(self, h: dict) -> None:
        """Called (under the lock) at the first frame of each chunk that plays: a new block of chunks with its own
        prompt joins the list of recent prompts. Each chunk reaches the relay once, after any redo or back-up."""
        e = h.get("entry") or {}
        if e.get("kind") == "say":
            return                     # a spoken line: not in the rating list (ratings are about prompts)
        part = e.get("part") or [1, 1]
        first = int(h.get("chunk") or 0) - (int(part[0]) - 1)
        aired_id = f"{self.run_tag}-{h.get('session')}-{first}"
        if self.aired and self.aired[-1]["aired_id"] == aired_id:
            return
        kind = e.get("kind")
        label = e.get("label") or ""
        rec = self.recorder
        self.aired.append({
            "aired_id": aired_id, "kind": kind, "key": e.get("key"), "label": label,
            "name": (e.get("action") or "") if kind == "user" else label.removeprefix("idle: "),
            "text": e.get("action") or "", "full": bool(e.get("full")), "seconds": e.get("seconds"),
            "user_id": e.get("user_id"), "chunks": int(part[1]), "session": h.get("session"), "chunk": first,
            "at_s": round(chunk_start_s(first), 2), "aired_at": time.time(), "rating": None,
            "recording": {"name": rec.name, "at_s": round(rec.n / FPS, 1)} if rec.on else None,
        })

    def aired_view(self, n: int = 8) -> list[dict]:
        """The newest n, newest first, for the page: the first is the one on screen now."""
        with self.cv:
            items = [dict(a) for a in list(self.aired)[-n:]][::-1]
        for i, a in enumerate(items):
            a["on_screen"] = i == 0
            a["counts"] = self.rating_counts.get(R.prompt_key(a["text"], a["full"]))
        return items

    def rate_prompt(self, aired_id: str, rating: str) -> dict:
        """Save David's rating of one showing of a prompt ("none" clears it). Raises KeyError if it has scrolled
        out of the list, ValueError for a bad rating, OSError if the file can't be written."""
        if rating not in (*R.LEVELS, "none"):
            raise ValueError(f"rating must be one of {', '.join(R.LEVELS)}")
        with self.cv:
            a = next((x for x in self.aired if x["aired_id"] == aired_id), None)
            a = dict(a) if a else None
        if a is None:
            raise KeyError(aired_id)
        rec = {k: a[k] for k in ("aired_id", "kind", "key", "name", "text", "full", "seconds", "user_id", "chunks",
                                 "session", "chunk", "at_s", "recording")}
        rec.update(rating=rating, rated_at=R.now_utc(), source="live bench", mode=self.pod_mode,
                   seed=self.seeds.get(a["session"]))
        counts = self.ratings.rate(rec)
        with self.cv:
            for x in self.aired:
                if x["aired_id"] == aired_id:
                    x["rating"] = None if rating == "none" else rating
        self.rating_counts[R.prompt_key(a["text"], a["full"])] = counts
        self.last_rated = {"name": a["name"], "rating": rating, "t": time.time()}
        self.recorder.note_rated({"rating": rating, "name": a["name"], "aired_id": aired_id})
        self.add_log("info", ("cleared the rating of " if rating == "none" else f"rated {rating}: ") + a["name"][:80])
        return {"ok": True, "rating": rating, "counts": counts, "warning": self.ratings.render_error}

    def upcoming(self, limit: int = 5) -> list[dict]:
        """What she does next: the blocks in the video in hand after the one on screen (already made, so certain),
        then the one the GPU is making now. Seconds are wall-clock, at the rate she plays."""
        rate = max(5.0, self.play_fps() or self.rate())
        cur = self.current
        cur_id = (cur[1].get("session"), (cur[1].get("entry") or {}).get("key")) if cur else None
        out, seen = [], {cur_id}
        with self.cv:
            for n, (_, h, i) in enumerate(self.buffer):
                e = h.get("entry") or {}
                bid = (h.get("session"), e.get("key"))
                if bid in seen:
                    continue
                seen.add(bid)
                out.append({"kind": e.get("kind"), "label": e.get("label"), "in_s": round(n / rate, 1),
                            "made": True, "part": e.get("part")})
                if len(out) >= limit:
                    return out
            n_buf = len(self.buffer)
        ps = self.pod_status or {}
        g = ps.get("generating") or {}
        if g and (ps.get("session"), g.get("key")) not in seen:
            now = self.now_playing() or {}
            ahead = (g.get("start_s", 0) - now.get("t_s", 0)) * FPS if now.get("session") == ps.get("session") else n_buf
            out.append({"kind": g.get("kind"), "label": g.get("label"), "in_s": round(max(n_buf, ahead) / rate, 1),
                        "made": False, "part": g.get("part")})
        return out[:limit]

    def etas(self) -> list[float]:
        """Seconds until each waiting prompt shows on screen: its start in session time minus the frame on screen."""
        ps, now = self.pod_status or {}, self.now_playing()
        out = []
        for it in ps.get("queue") or []:
            if now and now.get("session") == ps.get("session") and "start_s" in it:
                out.append(max(0.0, it["start_s"] - now["t_s"]))
            else:
                out.append(it["starts_in_chunks"] * 1.28 + self.buffer_seconds())
        return out

    def panel_tuple(self) -> tuple:
        now = self.now_playing() or {}
        kind = now.get("kind")
        part = now.get("part") or [1, 1]
        head = {"user": "NOW: YOUR PROMPT", "say": "NOW: YOUR LINE (she is talking)", "mannerism": "NOW: IDLE MANNERISM",
                "calm": "NOW: CALM"}.get(kind, "NOW")
        head += f"  (piece {part[0]} of {part[1]})" if part[1] > 1 else ""
        text = now.get("label") or ""
        q = (self.pod_status or {}).get("queue") or []
        queue = "\n".join(f'#{it["id"]} ({it["seconds"]} s): "{it["text"][:70]}" - in ~{eta:.0f} s'
                          for it, eta in list(zip(q, self.etas()))[:3])
        sent = ""
        if self.last_sent and time.time() - self.last_sent["t"] < 5.0:
            ls = self.last_sent
            sent = f'SENT ({ls["seconds"]} s): "{ls["text"][:120]}"'
        lr = self.last_rated
        if lr and time.time() - lr["t"] < 5.0:
            line = ("RATING CLEARED: " if lr["rating"] == "none" else f'RATED {lr["rating"].upper()}: ') + lr["name"][:90]
            sent = f"{sent}\n{line}" if sent else line
        return (head, text[:220], "WAITING PROMPTS" if queue else "", queue, "TEXT BOX",
                (self.draft[:240] or "(empty)"), sent, self.stats_text)

    def send_line(self, pcm16: bytes, pcm48: bytes, label: str, action: str, note: dict,
                  ack_wait: float = 3.0) -> tuple[int, dict]:
        """Send a line for her to speak (a clip or a chat reply): its audio as it is, resampled only. ack_wait: how
        long to wait for the pod's answer (a refusal that comes later still drops the line; see on_pod)."""
        cid = uuid.uuid4().hex[:12]
        seconds = round(len(pcm16) / 2 / MODEL_RATE, 2)
        frames_est = int((seconds + 0.5) * FPS) + 32    # her speaking block, roughly (whole chunks)
        with self.cv:
            self.lines[cid] = {"pcm": pcm48, "label": label, "seconds": seconds, "clip": note.get("clip"),
                               "frames_est": frames_est, "t": time.time(), "seen": time.time(), "started": False}
            self.trim_lines()
        if not self.link.send({"t": "speech", "text": label, "action": action, "rate": MODEL_RATE,
                               "format": "s16le", "client_id": cid}, pcm16):
            with self.cv:
                self.lines.pop(cid, None)
            return 503, {"error": "not connected to the GPU"}
        self.recorder.note_line({"text": label, "seconds": seconds, "action": action, "line": True, "client_id": cid,
                                 **note})
        ack = self.wait_ack(cid, ack_wait)
        if ack and ack.get("error"):
            with self.cv:
                self.lines.pop(cid, None)
            return 400, {"error": ack["error"]}
        self.last_sent = {"text": "SAY: " + label, "seconds": round(seconds), "t": time.time()}
        return 200, {"ok": True, "client_id": cid, "id": ack.get("id") if ack else None, "seconds": seconds}

    def status(self) -> dict:
        ps = self.pod_status or {}
        rec = self.recorder
        return {
            "link": bool(self.link and self.link.connected), "pod": ps, "now": self.now_playing(), "etas": self.etas(),
            "upcoming": self.upcoming(),
            "buffer_s": round(self.buffer_seconds(), 2), "gen_fps": self.arrival_fps(), "play_fps": self.play_fps(),
            "max_fps": self.max_fps, "target_buffer": self.target_buffer, "stalls": self.stalls,
            "logs": list(self.logs),
            "recording": {"on": rec.on, "name": getattr(rec, "name", None) if rec.on else None,
                          "seconds": round(rec.n / FPS, 1) if rec.on else 0, "saving": ", ".join(rec.saving),
                          "saved": rec.saved[-5:]},
            "bye": self.bye, "relay_started": self.started, "aired": self.aired_view(),
            "holding": self.holding, "listeners": len(self.listeners),
            "chat": self.chat_view(),
            # each line still kept: seconds since her first word played, or None while it waits (show.sh's warm-up
            # line waits on this)
            "lines": {cid: (round(time.time() - ln["started_at"], 1) if ln.get("started_at") else None)
                      for cid, ln in list(self.lines.items())},
            "side": self.side,
        }

    def chat_view(self) -> dict | None:
        """The chat box's part of the status; whatever goes wrong there must not take down the rest of the page."""
        if not self.desk:
            return None
        try:
            return self.desk.view()
        except Exception as exc:
            return {"items": [], "spent_usd": None, "cap_usd": None, "model": None,
                    "spend_error": f"chat status failed: {type(exc).__name__}: {exc}"[:200]}

    def wait_ack(self, cid: str, timeout: float) -> dict | None:
        end = time.time() + timeout
        with self.cv:
            while cid not in self.acks and time.time() < end:
                self.cv.wait(timeout=max(0.01, end - time.time()))
            return self.acks.get(cid)


# ---- HTTP -----------------------------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    state: State = None

    def log_message(self, fmt, *args):
        pass

    def _json(self, code: int, obj) -> None:
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/live", "/live/"):
            data = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        elif path == "/live/status":
            self._json(200, self.state.status())
        elif path == "/live/stream.mjpg":
            self._stream()
        elif path == "/live/clips":
            self._json(200, {"clips": self.state.voices.catalog()})
        elif path == "/live/audio.pcm":
            self._audio()
        else:
            self._json(404, {"error": "not found"})

    def _audio(self):
        """Her voice as it plays: 48 kHz mono s16le, 40 ms per frame shown, sent the moment the frame is."""
        st = self.state
        q: queue.Queue = queue.Queue(maxsize=50)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        st.listeners.append(q)
        try:
            while True:
                try:
                    self.wfile.write(q.get(timeout=10.0))
                except queue.Empty:
                    self.wfile.write(SILENCE)      # keep the connection alive while nothing plays
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            if q in st.listeners:
                st.listeners.remove(q)

    def _say(self, body: dict):
        """Send one of David's clips for her to speak (whole, as it is; resampled only)."""
        st = self.state
        clip = str(body.get("clip", ""))
        action = str(body.get("action", "")).strip()[:600]
        try:
            cat = {c["id"]: c for c in st.voices.catalog()}
            if clip not in cat:
                return self._json(400, {"error": "pick one of the listed clips"})
            pcm16, pcm48 = st.voices.pcm(clip, MODEL_RATE), st.voices.pcm(clip, PLAY_RATE)
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
            return self._json(500, {"error": f"the clip can't be read: {exc}"})
        code, res = st.send_line(pcm16, pcm48, cat[clip]["label"], action, {"clip": clip})
        return self._json(code, res)

    GAME_LINE = re.compile(r"runs/minecraft_dryrun_[0-9_-]{6,40}/audio/[0-9]{3}\.mp3")

    def _game_line(self, body: dict):
        """One of her gaming-show lines (addons/minecraft/commentator.py --face): its Fish audio, already written by
        the commentator in its run folder, said with the action its brain picked. Only that folder's mp3s are read."""
        st = self.state
        rel = str(body.get("audio", ""))
        f = ROOT / rel
        try:
            ok = (self.GAME_LINE.fullmatch(rel) and f.is_file() and not f.is_symlink()
                  and f.resolve().is_relative_to((ROOT / "runs").resolve()) and f.stat().st_size < 5_000_000)
        except OSError:
            ok = False
        if not ok:
            return self._json(400, {"error": "not one of the gaming show's line files"})
        say = str(body.get("say", "")).strip()[:300]
        moment = str(body.get("moment", "")).strip()[:120]
        action = str(body.get("action", "")).strip()[:600]
        try:
            data = f.read_bytes()
            pcm16, pcm48 = decode_audio(st.voices.ffmpeg, data, MODEL_RATE), decode_audio(st.voices.ffmpeg, data, PLAY_RATE)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            return self._json(500, {"error": f"the line can't be read: {exc}"})
        if len(pcm16) / 2 / MODEL_RATE > MAX_LINE_S:
            return self._json(400, {"error": f"the line is longer than {MAX_LINE_S:g} s"})
        label = f'game: {moment[:60]} / she says: "{say[:140]}"'
        # the commentator doesn't need the pod's answer: on 2026-12-30 waiting for it took the full 3 s every line
        # (it never came sooner), and a refusal that comes later still drops the line
        code, res = st.send_line(pcm16, pcm48, label, action, {"game": {"audio": rel, "say": say, "moment": moment}},
                                 ack_wait=0.3)
        return self._json(code, res)

    def _chat(self, body: dict):
        """A chat message typed as a viewer: she answers it in her voice (the reply is written and voiced first)."""
        st = self.state
        if st.desk is None:
            return self._json(404, {"error": "chat replies are off (--no-chat)"})
        try:
            item = st.desk.submit(str(body.get("name", "")), str(body.get("text", "")), bool(body.get("read_first", True)))
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        except (LC.ChatError, OSError, KeyError) as exc:
            return self._json(500, {"error": f"chat replies can't start: {exc}"})
        return self._json(200, {"ok": True, "id": item["id"]})

    def _stream(self):
        st = self.state
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        last = -1
        try:
            while True:
                with st.cv:
                    st.cv.wait_for(lambda: st.frame_id != last and st.current is not None, timeout=5.0)
                    cur, fid = st.current, st.frame_id
                if cur is None:
                    continue
                jpeg = cur[0]
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                last = fid
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_POST(self):
        st = self.state
        if self.headers.get("X-Live-Page") != "1":
            return self._json(403, {"error": "only from the live page"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n) or b"{}") if 0 < n <= 65536 else {}
        except ValueError:
            return self._json(400, {"error": "bad request"})
        if not isinstance(body, dict):
            return self._json(400, {"error": "bad request"})
        path = self.path.split("?")[0]
        if path == "/live/prompt":
            text = str(body.get("text", "")).strip()[:600]
            try:
                seconds = int(body.get("seconds", 3))
            except (TypeError, ValueError):
                seconds = 0
            if not text or seconds not in DURATION_CHUNKS:
                d = sorted(DURATION_CHUNKS)
                return self._json(400, {"error": "type a prompt and pick " + ", ".join(map(str, d[:-1]))
                                        + f" or {d[-1]} s"})
            cid = uuid.uuid4().hex[:12]
            if not st.link.send({"t": "prompt", "text": text, "seconds": seconds, "full": bool(body.get("full")),
                                 "client_id": cid}):
                return self._json(503, {"error": "not connected to the GPU"})
            ack = st.wait_ack(cid, 2.0)       # the GPU side answers at once; it may refuse (too many waiting)
            if ack and ack.get("error"):
                return self._json(400, {"error": ack["error"]})
            st.last_sent = {"text": text, "seconds": seconds, "t": time.time()}
            st.recorder.note_sent({"text": text, "seconds": seconds, "full": bool(body.get("full"))})
            return self._json(200, {"ok": True, "client_id": cid, "id": ack.get("id") if ack else None})
        if path == "/live/say":
            return self._say(body)
        if path == "/live/chat":
            return self._chat(body)
        if path == "/live/line":
            return self._game_line(body)
        if path == "/live/rate":
            try:
                return self._json(200, st.rate_prompt(str(body.get("aired_id", ""))[:64], str(body.get("rating", ""))))
            except KeyError:
                return self._json(404, {"error": "that prompt is too far back to rate here"})
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            except OSError as exc:
                return self._json(500, {"error": f"the rating was not saved: {exc}"})
        if path == "/live/alive":
            return self._json(200 if st.link.send({"t": "alive"}) else 503, {"ok": True})
        if path == "/live/draft":
            st.draft = str(body.get("text", ""))[:600]
            return self._json(200, {"ok": True})
        if path == "/live/maxfps":
            try:
                st.max_fps = max(5.0, min(25.0, float(body.get("fps", 25))))
            except (TypeError, ValueError):
                return self._json(400, {"error": "bad fps"})
            return self._json(200, {"ok": True, "max_fps": st.max_fps})
        if path == "/live/buffer":
            try:
                st.target_buffer = max(2.0, min(15.0, float(body.get("seconds", 5))))
            except (TypeError, ValueError):
                return self._json(400, {"error": "bad seconds"})
            st.add_log("info", f"video in hand set to {st.target_buffer:g} s")
            return self._json(200, {"ok": True, "target_buffer": st.target_buffer})
        if path == "/live/record":
            if body.get("on"):
                st.link.send({"t": "alive"})          # pressing Record counts as being here
                return self._json(200, {"ok": True, "name": st.recorder.start()})
            st.recorder.stop()
            return self._json(200, {"ok": True})
        if path == "/live/stop":
            msg = {"t": "stop", "pod": bool(body.get("pod", True)), "restart": bool(body.get("restart")),
                   "reason": "restart button" if body.get("restart") else "Stop button on the page"}
            return self._json(200 if st.link.send(msg) else 503, {"ok": True})
        return self._json(404, {"error": "not found"})


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Live test bench (AI-generated)</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body { font-family: system-ui, sans-serif; margin: 0; background: #15131a; color: #eee; }
header { padding: .6rem 1rem; background: #221f2a; } header b { color: #f9a; }
header a { color: #9cf; margin-left: 1rem; }
main { display: flex; gap: 1rem; padding: 1rem; align-items: flex-start; flex-wrap: wrap; }
#vbox { position: relative; height: calc(100vh - 5rem); aspect-ratio: 448 / 832; background: #000; border-radius: 8px; }
#v { width: 100%; height: 100%; object-fit: contain; border-radius: 8px; }
#over { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; text-align: center;
        padding: 2rem; color: #ccc; font-size: 1.1rem; }
#panel { flex: 1; min-width: 340px; max-width: 560px; }
#side { flex: 1; min-width: 320px; max-width: 520px; }
#upnext { margin-top: .4rem; } #upnext li { list-style: none; margin-left: -1.1rem; }
.when { color: #8cf; font-variant-numeric: tabular-nums; display: inline-block; min-width: 3.2rem; }
.box { background: #221f2a; border-radius: 8px; padding: .7rem .9rem; margin-bottom: .8rem; }
.clock { font-size: 2rem; font-weight: bold; } .head { color: #8cf; font-weight: bold; font-size: .85rem; }
.now { font-size: 1.15rem; margin-top: .2rem; } .kind-user, .kind-say { color: #ff4d4d; font-weight: bold; } .kind-mannerism { color: #9df; }
select, input[type=text] { background: #110f15; color: #fff; border: 1px solid #444; border-radius: 6px; padding: .4rem;
         font-size: .95rem; max-width: 100%; } #sayaction { width: 100%; box-sizing: border-box; margin-top: .3rem; }
#sound.on { background: #2a7a4a; }
.kind-calm { color: #ccc; } .small { color: #aaa; font-size: .85rem; }
textarea { width: 100%; box-sizing: border-box; height: 4.5rem; background: #110f15; color: #fff; border: 1px solid #444;
           border-radius: 6px; padding: .5rem; font-size: 1rem; }
button { background: #3a3550; color: #fff; border: 0; border-radius: 6px; padding: .5rem .9rem; font-size: .95rem;
         cursor: pointer; margin: .2rem .2rem .2rem 0; } button:hover { background: #4a4468; }
button.on { background: #b02040; } button.sel { background: #6a5acd; } button.danger { background: #702020; }
#send { background: #2a7a4a; } #send:hover { background: #349a5c; }
.warn { color: #fc6; } .err { color: #f77; } .rec { color: #f55; font-weight: bold; }
ul { margin: .3rem 0 0 1.1rem; padding: 0; } li { margin: .15rem 0; }
#queue li { color: #ff4d4d; font-weight: bold; }
a { color: #9cf; }
.rate { display: flex; align-items: center; gap: .4rem; padding: .3rem 0; border-top: 1px solid #332f3d; }
.rate:first-child { border-top: 0; } .rname { flex: 1; font-size: .9rem; } .rmeta { color: #999; font-size: .78rem; }
.rate.onscreen .rname::before { content: "ON SCREEN  "; color: #f9a; font-size: .72rem; font-weight: bold; }
.rate.kind-user .rname { color: #ff4d4d; font-weight: bold; } .rate.kind-mannerism .rname { color: #9df; } .rate.kind-calm .rname { color: #ccc; }
.rb { padding: .3rem .55rem; font-size: .82rem; margin: 0; white-space: nowrap; }
.rb.picked[data-r="good"] { background: #2a7a4a; } .rb.picked[data-r="acceptable"] { background: #a07a20; }
.rb.picked[data-r="bad"] { background: #a03030; }
#chatname { width: 7rem; } #chattext { width: 100%; box-sizing: border-box; margin: .3rem 0; }
#chatsend { background: #2a7a4a; } #chatsend:hover { background: #349a5c; }
.chat { padding: .35rem 0; border-top: 1px solid #332f3d; font-size: .9rem; } .chat:first-child { border-top: 0; }
.chat .q b { color: #9df; } .chat .a { color: #ff4d4d; font-weight: bold; margin-top: .15rem; }
.chat .a::before { content: "AI: "; color: #f9a; font-size: .72rem; }
.chat .st { color: #999; font-size: .78rem; } .chat .st.speaking { color: #6f6; font-weight: bold; }
</style></head><body>
<header><b>Live test bench</b> · AI-generated test video · keep prompts non-explicit
<a href="/">gallery</a> <a href="/prompt_ratings.html" target="_blank">prompt ratings</a></header>
<main>
<div id="vbox"><img id="v" alt="her live video"><div id="over">Connecting...</div></div>
<div id="panel">
  <div class="box" id="sidebox" style="display:none"><div class="head" id="sidehead"></div>
    <img id="sideimg" alt="" style="width:100%;aspect-ratio:16/9;background:#000;border-radius:6px;object-fit:contain">
    <div class="small">shown <input type="range" id="sidedelay" min="0" max="40" step="1" style="width:9rem">
      <span id="sidedelayv"></span> s behind, to match her lag <span id="sidenote"></span></div></div>
  <div class="box"><div class="clock" id="clock">-</div>
    <div class="head" id="nowhead">NOW</div><div class="now" id="now">-</div>
    <div class="small" id="upnext"></div>
    <div class="small" id="queue"></div></div>
  <div class="box">
    <textarea id="text" maxlength="600" placeholder="Type a prompt, e.g. She stretches her arms above her head, then relaxes."></textarea>
    <div><span class="small">Duration:</span>
      <button class="dur" data-s="1">1 s</button><button class="dur sel" data-s="3">3 s</button>
      <button class="dur" data-s="5">5 s</button><button class="dur" data-s="10">10 s</button>
      <button class="dur" data-s="15">15 s</button><button class="dur" data-s="20">20 s</button>
      <button id="send">Send</button></div>
    <label class="small"><input type="checkbox" id="full"> use my text as the whole prompt (otherwise it goes into
      her usual scene description)</label>
    <div class="small" id="sendmsg">Enter sends, Shift+Enter is a new line. Your prompt waits for her current mannerism to finish.</div>
  </div>
  <div class="box"><div class="head">HER VOICE</div>
    <button id="sound">Sound off: click to hear her</button>
    <div><select id="clip"><option value="">loading your clips...</option></select> <button id="say">Say it</button></div>
    <input type="text" id="sayaction" maxlength="300"
      placeholder="(optional) what she does while talking, e.g. She smiles and leans toward the camera.">
    <div class="small" id="saymsg">Your Fish Audio clips, played whole. A line waits for a calm moment like a prompt.
      She plays at full speed while talking, so she may slow down or pause briefly first to get ahead.</div></div>
  <div class="box small"><div id="fps">-</div>
    Max frame rate: <input type="range" id="maxfps" min="10" max="25" step="1" value="25"> <span id="maxfpsv">25</span> fps<br>
    Video in hand: <input type="range" id="buffer" min="2" max="15" step="1" value="5"> <span id="bufferv">5</span> s
    (more: fewer pauses, slower reactions)
    <div id="skips"></div><div id="vram"></div></div>
  <div class="box small"><div class="head">GPU MESSAGES</div><div id="logs"></div></div>
</div>
<div id="side">
  <div class="box">
    <button id="rec">● Record</button> <span id="recmsg" class="small"></span><br>
    <button id="alive">I'm still here</button> <span id="idle" class="small"></span><br>
    <button id="restart">Restart her</button>
    <button id="stop" class="danger">Stop and switch off the GPU</button>
  </div>
  <div class="box"><div class="head">CHAT WITH HER (you type as a viewer; an AI writes her reply)</div>
    <div><input type="text" id="chatname" maxlength="24" value="viewer" title="the viewer name she sees">
      <label class="small"><input type="checkbox" id="chatread" checked> she glances down to read it first</label></div>
    <input type="text" id="chattext" maxlength="300" placeholder="e.g. what's your favorite PS2 video game?">
    <div><button id="chatsend">Send to her</button> <span class="small" id="chatmsg">Enter sends. Her reply is
      written, voiced, then spoken at the next calm moment.</span></div>
    <div class="small" id="chatspend"></div>
    <div class="small"><a href="/safety_rules.html" target="_blank" style="color:#d9a6ff">her rules and limits</a>
      (edit inputs/safety_rules.json)</div>
    <div id="chats"></div></div>
  <div class="box"><div class="head">RATE HER PROMPTS (newest first)</div>
    <div id="rates"></div><div class="small" id="noaired">Her prompts show here as she plays them.</div>
    <div class="small warn" id="ratepause" style="display:none">List paused while your mouse is over it.</div>
    <div class="small" style="margin-top:.4rem">Good: the prompt works · Acceptable: doesn't always work, or doesn't
      quite do what it should, but looks natural · Bad: doesn't work at all. Click again to clear.
      <a href="/prompt_ratings.html" target="_blank">All ratings</a> <span id="ratemsg"></span></div></div>
</div></main>
<script>
const $ = id => document.getElementById(id);
let dur = 3, draftTimer = null, haveFrame = false, down = false, relayStarted = null, hadNow = null;
function post(path, body) {
  return fetch('/live/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Live-Page': '1'},
                                  body: JSON.stringify(body || {})}).then(r => r.json().then(j => [r.ok, j]));
}
function startStream() { $('v').src = '/live/stream.mjpg?' + Date.now(); }
// the side view (the gaming show's game): fetched twice a second and shown sideDelay seconds late
let side = null, sideDelay = 0, sideFrames = [], sideTimer = null, sideFails = 0;
function sideSetup(sv) {
  if (!sv || side) return;
  side = sv; $('sidebox').style.display = ''; $('sidehead').textContent = String(sv.label || 'side view').toUpperCase();
  const saved = localStorage.getItem('sideDelay');
  sideDelay = saved !== null ? Number(saved) : Number(sv.delay_s || 0);
  $('sidedelay').value = sideDelay; $('sidedelayv').textContent = sideDelay;
  $('sidedelay').oninput = () => { sideDelay = Number($('sidedelay').value); $('sidedelayv').textContent = sideDelay;
                                   localStorage.setItem('sideDelay', sideDelay); };
  sideTimer = setInterval(sideTick, 500);
}
function sideTick() {
  const now = Date.now();
  fetch(side.url + (side.url.includes('?') ? '&' : '?') + now, {cache: 'no-store'}).then(r => {
    if (!r.ok) throw new Error(r.status); return r.blob();
  }).then(b => { sideFails = 0; sideFrames.push({t: now, url: URL.createObjectURL(b)}); })
    .catch(() => { sideFails++; });
  // show the newest picture at least sideDelay old; free the older ones
  let show = null;
  while (sideFrames.length && sideFrames[0].t <= now - sideDelay * 1000) {
    if (show) URL.revokeObjectURL(show.url);
    show = sideFrames.shift();
  }
  if (show) { if ($('sideimg').dataset.url) URL.revokeObjectURL($('sideimg').dataset.url);
              $('sideimg').src = show.url; $('sideimg').dataset.url = show.url; }
  $('sidenote').textContent = sideFails > 4 ? '(no picture: is it running?)' :
    (sideFrames.length && !$('sideimg').dataset.url ? '(filling the delay...)' : '');
  while (sideFrames.length > 120) URL.revokeObjectURL(sideFrames.shift().url);
}
$('v').onload = () => { haveFrame = true; };
$('v').onerror = () => { haveFrame = false; setTimeout(startStream, 3000); };
startStream();
document.querySelectorAll('.dur').forEach(b => b.onclick = () => {
  document.querySelectorAll('.dur').forEach(x => x.classList.remove('sel')); b.classList.add('sel'); dur = +b.dataset.s; });
function send() {
  const text = $('text').value.trim(); if (!text) return;
  post('prompt', {text, seconds: dur, full: $('full').checked}).then(([ok, j]) => {
    $('sendmsg').innerHTML = ok ? 'Sent' + (j.id ? ' as #' + j.id : '') + '. It starts when she finishes what she is doing.'
                                : '<span class="err">' + esc(j.error) + '</span>';
    if (ok) { $('text').value = ''; post('draft', {text: ''}); }
  }).catch(() => { $('sendmsg').innerHTML = '<span class="err">Not sent: the live bench is not answering.</span>'; });
}
$('send').onclick = send;
$('text').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
$('text').addEventListener('input', () => { clearTimeout(draftTimer);
  draftTimer = setTimeout(() => post('draft', {text: $('text').value}), 200); });
$('rec').onclick = () => post('record', {on: !$('rec').classList.contains('on')});
$('alive').onclick = () => post('alive');
$('restart').onclick = () => { if (confirm('Start her again from the first picture? (The GPU stays on.)')) post('stop', {restart: true}); };
$('stop').onclick = () => { if (confirm('Stop her and switch the GPU off?')) post('stop', {pod: true}); };
$('maxfps').oninput = () => { $('maxfpsv').textContent = $('maxfps').value; };
$('maxfps').onchange = () => post('maxfps', {fps: +$('maxfps').value});
$('buffer').oninput = () => { $('bufferv').textContent = $('buffer').value; };
$('buffer').onchange = () => post('buffer', {seconds: +$('buffer').value});
const LEVELS = [['good', 'Good'], ['acceptable', 'Acceptable'], ['bad', 'Bad']];
function countText(c) { return c ? LEVELS.filter(([l]) => c[l]).map(([l]) => c[l] + ' ' + l).join(', ') : ''; }
// rows are kept and updated in place (not rebuilt every poll), so a click never lands on a row being replaced; while
// the mouse is over the list, no row is added, removed or moved, so a new prompt can't push the row being clicked
let ratesHover = false;
function renderRates(list) {
  const box = $('rates'), want = new Set(list.map(a => a.aired_id));
  if (!ratesHover) [...box.children].forEach(row => { if (!want.has(row.dataset.id)) row.remove(); });
  $('ratepause').style.display = ratesHover ? 'inline' : 'none';
  list.forEach((a, i) => {
    let row = [...box.children].find(r => r.dataset.id === a.aired_id);
    if (!row && ratesHover) return;
    if (!row) {
      row = document.createElement('div'); row.className = 'rate kind-' + a.kind; row.dataset.id = a.aired_id;
      row.innerHTML = '<div class="rname"></div>' + LEVELS.map(([l, n]) => '<button class="rb" data-r="' + l + '">' + n + '</button>').join('');
      row.querySelector('.rname').textContent = a.label;
      row.querySelector('.rname').insertAdjacentHTML('beforeend', '<div class="rmeta"></div>');
      box.insertBefore(row, box.children[i] || null);
    } else if (!ratesHover && box.children[i] !== row) box.insertBefore(row, box.children[i] || null);
    row.classList.toggle('onscreen', !!a.on_screen);
    if (!row.dataset.pending && Date.now() > +(row.dataset.hold || 0)) row.querySelectorAll('.rb').forEach(b => b.classList.toggle('picked', b.dataset.r === a.rating));
    const ct = countText(a.counts);
    row.querySelector('.rmeta').textContent = 'at ' + Math.floor(a.at_s / 60) + ':' + (a.at_s % 60).toFixed(1).padStart(4, '0')
      + ' of session ' + a.session + (ct ? ' · all ratings of this prompt: ' + ct : '');
  });
  $('noaired').style.display = box.children.length ? 'none' : 'block';
}
$('rates').onmouseenter = () => { ratesHover = true; };
$('rates').onmouseleave = () => { ratesHover = false; };
$('rates').onclick = e => {
  const b = e.target.closest('.rb'); if (!b) return;
  const row = b.closest('.rate'), rating = b.classList.contains('picked') ? 'none' : b.dataset.r;
  row.querySelectorAll('.rb').forEach(x => x.classList.toggle('picked', x === b && rating !== 'none'));
  row.dataset.pending = '1';
  post('rate', {aired_id: row.dataset.id, rating}).then(([ok, j]) => {
    $('ratemsg').innerHTML = ok ? (j.warning ? '<span class="warn">Saved, but ' + esc(j.warning) + '</span>' : 'Saved.')
                                : '<span class="err">' + esc(j.error) + '</span>';
  }).catch(() => { $('ratemsg').innerHTML = '<span class="err">Not saved: the live bench is not answering.</span>'; })
    .finally(() => { delete row.dataset.pending; row.dataset.hold = Date.now() + 1000; });
};
function sendChat() {
  const text = $('chattext').value.trim(); if (!text) return;
  post('chat', {name: $('chatname').value.trim(), text, read_first: $('chatread').checked}).then(([ok, j]) => {
    $('chatmsg').innerHTML = ok ? 'Sent (chat #' + j.id + '). She is thinking...' : '<span class="err">' + esc(j.error) + '</span>';
    if (ok) $('chattext').value = '';
  }).catch(() => { $('chatmsg').innerHTML = '<span class="err">Not sent: the live bench is not answering.</span>'; });
}
$('chatsend').onclick = sendChat;
$('chattext').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); sendChat(); } });
const CHATSTATE = {dropped: 'dropped: it never played (refused, or the GPU restarted)',
  thinking: 'writing her reply...', voicing: 'voicing it...', queued: 'waiting for a calm moment',
                   speaking: 'SPEAKING NOW', spoken: 'spoken', error: 'not spoken'};
function renderChat(c) {
  if (!c) { $('chats').innerHTML = '<div class="small">Chat replies are off.</div>'; return; }
  $('chatspend').textContent = c.spend_error ? 'API SPEND LOG: ' + c.spend_error
    : c.spent_usd == null ? (c.model ? 'brain: ' + c.model : '')
    : 'brain: ' + c.model + ' · API spend logged $' + c.spent_usd.toFixed(4) + ' of $' + c.cap_usd.toFixed(2);
  $('chats').innerHTML = (c.items || []).map(it => {
    const t = [];
    if (it.brain_s != null) t.push('written in ' + it.brain_s.toFixed(1) + ' s');
    if (it.voice_s != null) t.push('voiced in ' + it.voice_s.toFixed(1) + ' s');
    if (it.seconds != null) t.push(it.seconds.toFixed(1) + ' s long');
    if (it.line_id != null) t.push('line #' + it.line_id);
    if (it.action) t.push(it.action);
    return '<div class="chat"><div class="q"><b>' + esc(it.name) + '</b>: ' + esc(it.text) + '</div>'
      + (it.say ? '<div class="a">' + esc(it.say) + '</div>' : '')
      + '<div class="st ' + esc(it.state) + '">' + esc(CHATSTATE[it.state] || it.state) + (t.length ? ' · ' + esc(t.join(' · ')) : '')
      + (it.flags && it.flags.length ? ' · <span class="warn">' + esc(it.flags.join(', ')) + '</span>' : '')
      + (it.error ? ' · <span class="err">' + esc(it.error) + '</span>' : '')
      + (it.note ? ' · <span class="warn">' + esc(it.note) + '</span>' : '') + '</div></div>';
  }).join('');
}
function esc(s) { return String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c])); }
function mmss(s) { s = Math.max(0, s); return Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0'); }
function tick() {
  fetch('/live/status', {cache: 'no-store'}).then(r => r.json()).then(st => {
    // a relay restart or an outage ends the video stream without telling the image: reconnect it
    if (down || (relayStarted !== null && st.relay_started !== relayStarted)) startStream();
    down = false; relayStarted = st.relay_started;
    sideSetup(st.side);
    const p = st.pod || {}, now = st.now;
    // a stream opened before she had any video (the model still loading) can time out and leave the picture
    // blank without an error: open it again when her first frames play
    if (now && hadNow === false) startStream();
    hadNow = !!now;
    let over = '';
    if (!st.link && !st.bye) over = 'Not connected to the GPU. It may still be starting, or it is switched off.';
    else if (p.phase === 'loading') over = 'The GPU is loading the model (about 3 minutes)...';
    else if (!now) over = 'Waiting for her first seconds of video...';
    if (st.bye) over = 'Stopped: ' + esc(st.bye.reason) + (st.bye.stop_pod ? '. The GPU is switching itself off.' : '.');
    $('over').textContent = over; $('over').style.display = over && (!haveFrame || st.bye || !st.link) ? 'flex' : 'none';
    if (now) {
      $('clock').textContent = Math.floor(now.t_s / 60) + ':' + (now.t_s % 60).toFixed(1).padStart(4, '0');
      const part = now.part || [1, 1];
      $('nowhead').textContent = ({user: 'NOW: YOUR PROMPT', say: 'NOW: YOUR LINE (she is talking)',
                                   mannerism: 'NOW: IDLE MANNERISM', calm: 'NOW: CALM'}[now.kind] || 'NOW')
        + (part[1] > 1 ? '  (piece ' + part[0] + ' of ' + part[1] + ')' : '');
      $('now').className = 'now kind-' + now.kind; $('now').textContent = now.label || '';
    }
    renderRates(st.aired || []);
    renderChat(st.chat);
    const up = st.upcoming || [];
    const kname = {user: 'your prompt', say: 'your line', mannerism: 'idle', calm: 'calm'};
    $('upnext').innerHTML = up.length ? '<span class="head">COMING UP</span><ul>' + up.map(u => '<li class="kind-' + esc(u.kind)
      + '"><span class="when">in ' + Math.round(u.in_s) + ' s</span> ' + esc(u.label || kname[u.kind] || '')
      + (u.made ? '' : ' <span class="small">(being made now)</span>') + '</li>').join('') + '</ul>' : '';
    const q = p.queue || [];
    $('queue').innerHTML = (st.holding ? '<div class="warn">Getting ahead before she speaks...</div>' : '') +
      (q.length ? 'Waiting:<ul>' + q.map((it, i) => '<li>' + (it.kind === 'say' ? 'line ' : '') + '#' + it.id + ' (' + it.seconds + ' s) "' + esc(it.text)
      + '" - on screen in about ' + Math.round((st.etas || [])[i] ?? it.starts_in_chunks * 1.28) + ' s (waits for ' + esc(it.waits_for) + ')</li>').join('') + '</ul>' : '');
    const r = st.recording;
    $('rec').classList.toggle('on', r.on); $('rec').textContent = r.on ? '■ Stop recording' : '● Record';
    $('recmsg').innerHTML = r.on ? '<span class="rec">REC ' + mmss(r.seconds) + '</span>' :
      (r.saving ? 'saving ' + esc(r.saving) + '...' : (r.saved.length ? 'saved: ' + r.saved.map(n => '<a href="/' + n + '/video_captioned.mp4">' + n + '</a>').join(', ') : ''));
    $('idle').innerHTML = p.idle_left_s == null ? '' : '<span class="' + (p.idle_left_s < 60 ? 'warn' : '') + '">auto-stop in ' + mmss(p.idle_left_s) + ' unless you prompt</span>';
    $('fps').textContent = 'GPU making ' + (st.gen_fps ? st.gen_fps.toFixed(1) : '-') + ' fps · playing ' +
      (st.play_fps ? st.play_fps.toFixed(1) : '-') + ' fps · ' + st.buffer_s.toFixed(1) + ' s in hand · pauses ' + st.stalls;
    if (document.activeElement !== $('maxfps')) { $('maxfps').value = st.max_fps; $('maxfpsv').textContent = st.max_fps; }
    if (document.activeElement !== $('buffer')) { $('buffer').value = st.target_buffer; $('bufferv').textContent = st.target_buffer; }
    const t = p.totals || {};
    $('skips').textContent = t.chunks ? 'Skip fix: ' + t.chunks + ' pieces shown, ' + t.redo_tries + ' redo tries, ' + t.backups +
      ' back-ups, ' + t.left_with_skip + ' still with a skip' : '';
    $('vram').textContent = p.vram ? 'GPU memory ' + p.vram.now_gib + ' GiB (peak ' + p.vram.peak_gib + ')' : (p.mode === 'fake' ? 'FAKE MODEL: placeholder frames, no GPU' : '');
    $('logs').innerHTML = (st.logs || []).slice(-6).reverse().map(l => '<div class="' + (l.level === 'error' ? 'err' : l.level === 'warn' ? 'warn' : '') + '">' + l.time + ' ' + esc(l.text) + '</div>').join('');
  }).catch(() => { down = true; $('over').style.display = 'flex'; $('over').textContent = 'The live bench is not running.'; })
    .finally(() => setTimeout(tick, 400));
}
tick();
// ---- her voice -------------------------------------------------------------------------------------------------
fetch('/live/clips').then(r => r.json()).then(j => {
  const c = j.clips || [];
  $('clip').innerHTML = c.length ? c.map(x => '<option value="' + esc(x.id) + '">' + esc(x.label) + ' (' + x.seconds
    + ' s)</option>').join('') : '<option value="">no clips found</option>';
}).catch(() => { $('clip').innerHTML = '<option value="">clips unavailable</option>'; });
$('say').onclick = () => {
  const clip = $('clip').value; if (!clip) return;
  post('say', {clip, action: $('sayaction').value.trim()}).then(([ok, j]) => {
    $('saymsg').innerHTML = ok ? 'Sent as line #' + j.id + ' (' + j.seconds + ' s). It starts at the next calm moment.'
                               : '<span class="err">' + esc(j.error) + '</span>';
    if (ok) $('sayaction').value = '';
  });
};
let actx = null, nextT = 0, soundOn = false, soundGen = 0;
async function soundLoop(my) {      // my = this loop's number: turning sound off and on again ends the old loop
  const live = () => soundOn && my === soundGen;
  while (live()) {
    try {
      const r = await fetch('/live/audio.pcm?' + Date.now(), {cache: 'no-store'});
      const rd = r.body.getReader();
      let carry = null;
      while (live()) {
        const {value, done} = await rd.read();
        if (done) break;
        let b = value;
        if (carry) { const m = new Uint8Array(carry.length + value.length); m.set(carry); m.set(value, carry.length); b = m; carry = null; }
        const even = b.length & ~1;
        if (even < b.length) carry = b.slice(even);
        const n = even >> 1;
        if (!n) continue;
        const dv = new DataView(b.buffer, b.byteOffset, even), f = new Float32Array(n);
        for (let k = 0; k < n; k++) f[k] = dv.getInt16(2 * k, true) / 32768;
        const buf = actx.createBuffer(1, n, 48000);
        buf.copyToChannel(f, 0);
        const src = actx.createBufferSource();
        src.buffer = buf; src.connect(actx.destination);
        const t = actx.currentTime;
        if (nextT > t + 0.4) continue;           // far ahead after a burst: drop this piece rather than overlap
        if (nextT < t + 0.03) nextT = t + 0.06;  // ran dry: start again with about 60 ms in hand
        src.start(nextT); nextT += n / 48000;
      }
      rd.cancel().catch(() => {});
    } catch (e) { /* the relay restarted or the link dropped: try again */ }
    if (live()) await new Promise(res => setTimeout(res, 2000));
  }
}
$('sound').onclick = async () => {
  if (!actx) actx = new AudioContext({sampleRate: 48000});
  soundOn = !soundOn;
  soundGen += 1;
  if (soundOn) { await actx.resume(); soundLoop(soundGen); }
  $('sound').textContent = soundOn ? 'Sound on' : 'Sound off: click to hear her';
  $('sound').classList.toggle('on', soundOn);
};
</script></body></html>
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pod", help="user@host of the pod (opens an SSH tunnel)")
    p.add_argument("--ssh-port", type=int, default=22)
    p.add_argument("--key", default="~/.ssh/runpod_ed25519")
    p.add_argument("--pod-port", type=int, default=9000)
    p.add_argument("--tunnel-port", type=int, default=8002)
    p.add_argument("--connect", help="host:port of live_af.py when there is no tunnel (a local fake)")
    p.add_argument("--listen-port", type=int, default=8001)
    p.add_argument("--target-buffer", type=float, default=5.0, help="seconds of video to keep in hand (covers a redo of 2-3 tries)")
    p.add_argument("--max-fps", type=float, default=25.0)
    p.add_argument("--line-lead", choices=["whole", "rate"], default="whole",
                   help="before a line: hold until all of it is in hand (whole, default) or enough for the GPU's rate")
    p.add_argument("--max-lead-s", type=float, default=18.0,
                   help="most video to hold back before a line (keep it below live_af.py's --max-buffer-s, 20)")
    p.add_argument("--ffmpeg", default=str(Path.home() / ".local/bin/ffmpeg"))
    p.add_argument("--runs", default=str(ROOT / "runs"), help="where recordings go (the gallery is rebuilt only for runs/)")
    p.add_argument("--ratings", default=str(R.JSON_PATH), help="the prompt ratings file (default: prompt_ratings.json)")
    p.add_argument("--chat-model", help="OpenRouter model for her chat replies (default: brain.default_model)")
    p.add_argument("--chat-config", default=str(LC.CONFIG), help="persona, rules and voice (inputs/live_chat.json)")
    p.add_argument("--chat-ledger", default=str(LC.LEDGER), help="the paid-call log the budget is counted from")
    p.add_argument("--no-chat", action="store_true", help="no chat box (no OpenRouter or Fish calls)")
    p.add_argument("--side-view", help="a picture to show beside her, as a path on the page's own site (the gaming "
                                       "show: /frame.jpg, the game camera twice a second); fetched twice a second")
    p.add_argument("--side-label", default="side view", help="its heading on the page")
    p.add_argument("--side-delay-s", type=float, default=0.0,
                   help="show it this far behind (her lag, so her words line up with it); the page's slider changes it")
    return p


def main() -> int:
    p = build_parser()
    a = p.parse_args()
    if bool(a.pod) == bool(a.connect):
        p.error("give --pod or --connect")
    state = State(a)
    if a.pod:
        Tunnel(a).start()
        host, port = "127.0.0.1", a.tunnel_port
    else:
        host, _, port = a.connect.rpartition(":")
        port = int(port)
    state.link = PodLink(state, host, port)
    state.link.start()
    threading.Thread(target=state.player, daemon=True, name="player").start()
    Handler.state = state
    srv = ThreadingHTTPServer(("127.0.0.1", a.listen_port), Handler)
    srv.daemon_threads = True
    log(f"live relay on http://127.0.0.1:{a.listen_port}/live/ (via the gallery: http://10.0.0.181:8000/live/)")
    def on_signal(signum, frame):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, on_signal)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    srv.server_close()     # free the port at once (a new relay can start while this one finishes saving)
    state.recorder.stop()
    if state.recorder.finishers:
        log("finishing the recording before exiting ...")
        state.recorder.wait_saved(600)
    return 0


if __name__ == "__main__":
    sys.exit(main())
