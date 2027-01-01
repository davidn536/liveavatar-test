#!/usr/bin/env python3
"""Live test bench, pod side: AvatarForever making video without end, prompted live from David's browser.

  python -I scripts/live_af.py                 on the pod, in AvatarForever's venv (needs patch 05_live)
  python -I scripts/live_af.py --fake          anywhere: a stand-in that draws placeholder frames (numpy + Pillow)

It listens on 127.0.0.1:9000 only; the OptiPlex reaches it through an SSH tunnel (scripts/live_relay.py). Each
session is one AvatarForever run long enough for --session-minutes, on silent audio, at 448x832 from the phone
picture. scripts/live_director.py picks every chunk's prompt (idle mannerisms; David's prompts wait for a calm
moment). Every chunk is checked for skips and redone like --redo-skips 3 --redo-skips-backup, and a chunk is sent
only once the chunk after it is done, so a back-up can never change a chunk already shown. The frames sent are the
ones the skip check decoded (the seam test of 2026-12-25 found joins between them change a frame by at most 0.37
grey levels, against 4.1 for an ordinary frame and 6 for a skip); --decode-back 4 --decode-ahead 2 decodes each chunk
again with more context instead, slower but exact.

Auto-stop: with no prompt (or "I'm still here") for --idle-stop-s, or no link to the OptiPlex for --link-stop-s, or
the Stop button, the session ends and the pod stops itself (runpodctl). If the GPU side hangs after a stop, a
watchdog stops the pod anyway. The pod's server-side stopAt stays as the last backstop.
Live voice (2026-12-28, needs patch 06_live_voice): the OptiPlex can send a line for her to speak (16 kHz mono PCM);
it waits its turn like a typed prompt, and when its first chunk comes up the bench writes it into the session's audio
and re-encodes that stretch (scripts/live_voice.py), so the coming chunks are made with her voice. The stand-in
draws a bar that follows the voice's loudness, so the OptiPlex side's sync can be checked without a GPU.
Local change for the Live Avatar test project (2026-12-25). Test only: non-explicit prompts, AI-generated output.
"""
from __future__ import annotations

import argparse
import collections
import gc
import io
import json
import logging
import os
import queue
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import live_director as D  # noqa: E402
import live_proto as P  # noqa: E402
import live_voice as LV  # noqa: E402

log = logging.getLogger("live")
FPS = 25


def chunk_range(k: int) -> tuple[int, int]:
    return (0, 4) if k == 0 else (4 * k, 4 * k + 4)


def chunk_frames(k: int) -> int:
    return 25 if k == 0 else 32


def frame0(k: int) -> int:
    return 0 if k == 0 else 25 + 32 * (k - 1)


def session_chunks(minutes: float) -> int:
    return 1 + max(1, int(round((minutes * 60 * FPS - 25) / 32)))


def session_frames(chunks: int) -> int:
    return frame0(chunks - 1) + 32


def speech_from(h: dict, payload: bytes) -> tuple[str, float, str]:
    """Check a line sent by the OptiPlex (16 kHz mono signed 16-bit PCM). Returns (caption, seconds, action)."""
    if h.get("rate") != LV.SAMPLE_RATE or h.get("format") != "s16le":
        raise ValueError(f"a line must be {LV.SAMPLE_RATE} Hz mono s16le")
    if len(payload) % 2:
        raise ValueError("odd number of bytes")
    seconds = len(payload) / 2 / LV.SAMPLE_RATE
    return str(h.get("text", ""))[:200], seconds, str(h.get("action", ""))[:600]


class FakeStop(Exception):
    pass


# ---- the link to the OptiPlex ---------------------------------------------------------------------------------------
class Link:
    """One relay connection at a time; a newer one replaces the old. Sends from one thread, in order."""

    def __init__(self, host: str, port: int, on_message):
        self.server = socket.create_server((host, port), reuse_port=False)
        self.on_message = on_message
        self.conn: socket.socket | None = None
        self.lock = threading.Lock()
        self.outq: queue.Queue = queue.Queue(maxsize=200)
        self.last_seen = time.time()
        self.ever = False
        self.buffer_s, self.buffer_at = 0.0, 0.0
        threading.Thread(target=self._accept, daemon=True, name="accept").start()
        threading.Thread(target=self._sender, daemon=True, name="sender").start()

    @property
    def connected(self) -> bool:
        return self.conn is not None

    def relay_buffer(self) -> float | None:
        return self.buffer_s if time.time() - self.buffer_at < 3.0 else None

    def _accept(self):
        while True:
            c, addr = self.server.accept()
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            # the relay sends something every 0.5 s: a read or a send stuck for 15 s means it is frozen or gone
            c.settimeout(15.0)
            with self.lock:
                old, self.conn = self.conn, c
                self.ever = True
            if old is not None:
                self._close(old)
            log.info("relay connected from %s", addr)
            threading.Thread(target=self._reader, args=(c,), daemon=True, name="reader").start()
            self.on_message({"t": "_connected"})

    @staticmethod
    def _close(c):
        # shutdown first: it wakes a recv or sendall blocked on this socket in another thread (close alone does not,
        # while the reader's file object holds the descriptor)
        for f in (lambda: c.shutdown(socket.SHUT_RDWR), c.close):
            try:
                f()
            except OSError:
                pass

    def _drop(self, c):
        with self.lock:
            if self.conn is c:
                self.conn = None
                log.warning("relay link lost")
        self._close(c)

    def _reader(self, c):
        f = c.makefile("rb")
        try:
            while True:
                h, payload = P.recv(f)
                self.last_seen = time.time()
                if h.get("t") == "buf":
                    self.buffer_s, self.buffer_at = float(h.get("seconds", 0.0)), time.time()
                else:
                    self.on_message(h, payload)
        except Exception as exc:  # noqa: BLE001 - EOF, timeout, a bad message: drop this connection either way
            log.info("relay reader ended: %r", exc)
        finally:
            self._drop(c)

    def send(self, header: dict, payload: bytes = b"", droppable: bool = False) -> bool:
        """Queue a message. Never blocks for long: a droppable one is dropped at once when the queue is full, any
        other waits at most 5 s (the sender's socket times out in 15 s, so a full queue drains or the link drops)."""
        try:
            self.outq.put((header, payload), timeout=0.001 if droppable else 5.0)
            return True
        except queue.Full:
            return False

    def _sender(self):
        while True:
            h, p = self.outq.get()
            c = self.conn
            if c is None:
                continue
            try:
                P.send(c, h, p)
            except Exception as exc:  # noqa: BLE001 - timeout, reset, anything: drop the link, keep this thread
                log.info("send failed: %r", exc)
                self._drop(c)


# ---- what David sees: which chunks go out, and when -----------------------------------------------------------------
class Emitter:
    """Sends chunk j once chunk j + lag is done (lag 1: a back-up from chunk j + 1 can only redo chunk j + 1 - 1 = j
    while j + 1 is not done, so chunk j is final when j + 1 is). By default the frames are the kept try's frames from
    the skip check; chunk 0 (never checked) and --decode-back runs decode the chunk itself."""

    def __init__(self, bench, lag: int = 1, back: int | None = None, ahead: int = 0):
        self.bench, self.lag, self.back, self.ahead = bench, lag, back, ahead
        self.reset()

    def reset(self):
        self.frames: dict[tuple[int, int], object] = {}
        self.ranges: dict[int, tuple[int, int]] = {}
        self.next = 0
        self.max_done = -1

    def frames_fn(self, k: int, attempt: int, frames) -> None:
        if self.back is None:
            self.frames[(k, attempt)] = frames

    def done(self, k: int, fs: int, fe: int, decode) -> None:
        self.ranges[k] = (fs, fe)
        self.max_done = max(self.max_done, k)
        while self.next <= k - self.lag:
            j = self.next
            self.bench.emit(j, self._frames_for(j, decode))
            for key in [key for key in self.frames if key[0] <= j]:
                del self.frames[key]
            self.next += 1

    def _frames_for(self, j: int, decode):
        if self.back is None and j > 0:
            kept = self.bench.kept_try(j)
            if kept is not None and (j, kept) in self.frames:
                return self.frames[(j, kept)]
        fs, fe = self.ranges[j]
        back = 2 if self.back is None else self.back
        lo = max(0, fs - back)
        hi = min(fe + self.ahead, self.ranges[self.max_done][1])
        out = decode(lo, hi)
        first = 0 if fs == 0 else 1 + 8 * (fs - lo - 1)
        return out[first:first + chunk_frames(j)]


# ---- the bench: director, link, pacing, auto-stop -------------------------------------------------------------------
class Bench:
    def __init__(self, a):
        self.a = a
        self.lock = threading.RLock()
        self.mode = "fake" if a.fake else "real"
        self.phase = "loading"
        self.session = 0
        self.seed: int | None = None
        self.director = D.Director(seed=a.seed)
        self.stop_reason: str | None = None
        self.stop_pod_wanted = False
        self.restart = False
        self.stop_at: float | None = None
        self.last_prompt = time.time()
        self.started = time.time()
        self.live_since: float | None = None
        self.pod_stop_lock = threading.Lock()
        self.pod_stop_result: bool | None = None   # None: not tried yet
        self.stop_exc = FakeStop
        self.redo = None            # the session's RedoSkips stand-in (fake mode)
        self.redo_source = None     # real mode: the LiveHooks, whose .redo the pipeline fills in
        self.preencode = None       # callable(list of prompts), set by the generator
        self.vram = None            # callable() -> dict, set by the generator; called only on the GPU thread
        self.vram_cache = None      # what status() shows (the watchdog must never call into CUDA: a GPU hang
                                    # holding the allocator's lock would freeze it)
        self.emitter = Emitter(self, lag=1, back=a.decode_back, ahead=a.decode_ahead)
        self.encq: queue.Queue = queue.Queue(maxsize=8)
        self.timing = collections.deque(maxlen=8)    # (net frames, seconds) per newly finished chunk
        self.t_prev = None
        self.waited = 0.0
        self.sent_chunks = 0
        self.totals = {"chunks": 0, "redo_tries": 0, "backups": 0, "left_with_skip": 0}
        self.timeline = None
        self.speech: dict[int, bytes] = {}     # lines waiting to be placed: id -> 16 kHz mono s16le
        self.link = Link(a.host, a.port, self.on_message)
        threading.Thread(target=self._encoder, daemon=True, name="jpeg").start()
        threading.Thread(target=self._watchdog, daemon=True, name="watchdog").start()

    # messages from the OptiPlex
    def on_message(self, h: dict, payload: bytes = b"") -> None:
        t = h.get("t")
        if t == "_connected":
            self.send_status()
        elif t == "speech":
            try:
                caption, seconds, action = speech_from(h, payload)
                with self.lock:
                    item = self.director.add_speech(caption, seconds, action, str(h.get("client_id") or "")[:40])
                    self.speech[item.id] = payload
                    self.last_prompt = time.time()
                self.link.send({"t": "ack", "client_id": h.get("client_id"), "id": item.id, "kind": "say",
                                "text": item.text, "seconds": round(seconds, 3), "chunks": item.chunks},
                               droppable=True)
                log.info("line #%d (%.1f s): %s", item.id, seconds, item.text)
            except (ValueError, TypeError) as exc:
                self.link.send({"t": "ack", "client_id": h.get("client_id"), "error": str(exc)}, droppable=True)
            self.send_status()
        elif t == "prompt":
            try:
                with self.lock:
                    item = self.director.add_user(h.get("text", ""), int(h.get("seconds", 3)), bool(h.get("full")))
                    self.last_prompt = time.time()
                self.link.send({"t": "ack", "client_id": h.get("client_id"), "id": item.id, "text": item.text,
                                "seconds": item.seconds, "chunks": item.chunks}, droppable=True)
                log.info("prompt #%d (%d s%s): %s", item.id, item.seconds, ", full" if item.full else "", item.text)
            except (ValueError, TypeError) as exc:
                self.link.send({"t": "ack", "client_id": h.get("client_id"), "error": str(exc)}, droppable=True)
            self.send_status()
        elif t == "alive":
            self.last_prompt = time.time()
            self.send_status()
        elif t == "stop":
            if h.get("restart"):
                if self.live_since is None:     # nothing to restart yet (and a stop pending through the load
                    self.link.send({"t": "log", "level": "info", "text": "still loading: nothing to restart yet"},
                                   droppable=True)   # would trip the 120 s deadline)
                    return
                self.last_prompt = time.time()
                self.request_stop("restart button", pod=False, restart=True)
            else:
                self.request_stop(str(h.get("reason", "stop button"))[:100], pod=bool(h.get("pod", True)))

    def request_stop(self, reason: str, pod: bool, restart: bool = False) -> None:
        """Ask the generator to end the session. A request that stops the pod overrides a pending restart or a plain
        stop; anything else waits behind the first request. Never blocks (the watchdog calls it)."""
        pod = pod and not restart
        with self.lock:
            if self.stop_reason is not None and (self.stop_pod_wanted or not pod):
                return
            upgrade = self.stop_reason is not None
            self.stop_reason, self.stop_pod_wanted, self.restart = reason, pod, restart
            if self.stop_at is None:
                self.stop_at = time.time()
        log.warning("stop requested: %s (stop the pod: %s, restart: %s%s)", reason, pod, restart,
                    ", overrides the earlier request" if upgrade else "")
        self.link.send({"t": "log", "level": "warn",
                        "text": f"stopping: {reason}" + (" - the pod will switch off" if pod else "")}, droppable=True)
        self.send_status()

    def stop_pod_once(self, why: str) -> bool:
        """Switch the pod off (once, whoever asks first: main or the watchdog). Tries 3 times."""
        with self.pod_stop_lock:
            if self.pod_stop_result is not None:
                return self.pod_stop_result
            log.warning("switching the pod off: %s", why)
            ok = False
            for attempt in range(3):
                ok = stop_pod(self.a)
                if ok or self.a.fake or not self.a.stop_pod:
                    break
                time.sleep(10)
            self.pod_stop_result = ok
            self.link.send({"t": "log", "level": "info" if ok else "error",
                            "text": "the pod's stop command succeeded" if ok else
                            ("the pod's stop command FAILED: switch it off in the Runpod console"
                             if not self.a.fake and self.a.stop_pod else "pod stop skipped (fake or --no-stop-pod)")},
                           droppable=True)
            return ok

    # the generator's side
    def new_session(self, n: int, seed: int) -> None:
        with self.lock:
            waiting = list(self.director.queue) if self.director else []
            self.session = n
            self.seed = seed
            old_ids = self.director._ids if self.director else None
            self.director = D.Director(seed=seed)
            if old_ids is not None:
                self.director._ids = old_ids      # prompt numbers keep counting across sessions
            for item in waiting:
                self.director.queue.append(item)
            keep = {item.id for item in waiting if item.say_s is not None}
            self.speech = {i: pcm for i, pcm in self.speech.items() if i in keep}   # lines still to come only
            self.emitter.reset()
            self.t_prev, self.waited = None, 0.0
            if not self.stop_pod_wanted:      # a pending pod stop survives (main checks it before every session)
                self.stop_reason, self.restart, self.stop_at = None, False, None
        log_dir = Path(self.a.log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        if self.timeline:
            self.timeline.close()
        self.timeline = open(log_dir / f"session_{time.strftime('%Y%m%d_%H%M%S')}_{n}.jsonl", "a")
        self.link.send({"t": "session", "session": n, "seed": seed, "mode": self.mode}, droppable=True)

    def assign(self, k: int) -> D.Entry:
        with self.lock:
            new = k >= len(self.director.plan)
            e = self.director.assign(k)
        if new and e.kind in ("user", "say") and e.part[0] == 1:      # sent outside the lock
            what = "line" if e.kind == "say" else "prompt"
            self.link.send({"t": "log", "level": "info", "text": f"{what} #{e.user_id} starts at chunk {k}"},
                           droppable=True)
        return e

    def take_speech(self, line_id: int) -> bytes | None:
        with self.lock:
            return self.speech.pop(line_id, None)

    def set_session_audio(self, num_frames: int) -> None:
        with self.lock:
            self.director.audio_ranges = LV.chunk_audio_ranges(num_frames)

    def queued_prompts(self) -> list[str]:
        with self.lock:
            d = self.director
            return [d.prompt_for_action(d.line_action(it.action), speaking=True) if it.say_s is not None
                    else it.text if it.full else d.prompt_for_action(it.text) for it in d.queue]

    def _redo(self):
        return self.redo if self.redo is not None else getattr(self.redo_source, "redo", None)

    def kept_try(self, j: int) -> int | None:
        redo = self._redo()
        if redo is None:
            return None
        for e in reversed(redo.log):
            if e.get("chunk") == j and "kept_try" in e:
                return e["kept_try"]
        return None

    def redo_info(self, j: int) -> dict:
        redo = self._redo()
        if redo is None or j == 0:
            return {"tries": 1}
        tries = redo.chunks.get(j, {}).get("tries", [])
        kept = self.kept_try(j)
        score = tries[kept]["score"] if kept is not None and kept < len(tries) else 0.0
        backup = any(e.get("chunk") == j + 1 and e.get("backup_to") == j for e in redo.log)
        return {"tries": max(1, len(tries)), "kept_score": score, "backed_up": backup}

    def chunk_done(self, k: int, fs: int, fe: int, decode) -> None:
        now = time.time()
        if self.live_since is None:
            self.live_since = now
            self.last_prompt = now
            self.link.last_seen = max(self.link.last_seen, now)  # the link timeout counts from the first video
            self.phase = "live"
        if self.t_prev is not None:
            spent = max(1e-6, now - self.t_prev - self.waited)  # from the last call to this one, minus its wait
            new = k > self.emitter.max_done
            self.timing.append((chunk_frames(k) if new else 0, spent))
        self.emitter.done(k, fs, fe, decode)
        if self.vram is not None:
            self.vram_cache = self.vram()
        if self.preencode is not None:
            self.preencode(self.queued_prompts())
        # pacing: wait while the OptiPlex holds plenty, or while it is not connected (the watchdog times that out)
        t0 = time.time()
        while self.stop_reason is None:
            buf = self.link.relay_buffer()
            backlog = self.link.outq.qsize() > 3 or self.encq.qsize() > 2   # the network is the bottleneck
            if not self.link.connected or backlog or (buf is not None and buf > self.a.max_buffer_s):
                time.sleep(0.05)
                continue
            break
        self.waited = time.time() - t0
        self.t_prev = now
        if self.stop_reason is not None:
            raise self.stop_exc(self.stop_reason)
        if k >= self.a.chunks - 1:
            raise self.stop_exc("session cap")

    def gen_fps(self) -> float | None:
        if not self.timing:
            return None
        frames = sum(f for f, _ in self.timing)
        secs = sum(s for _, s in self.timing)
        return frames / secs if secs > 0 else None

    def emit(self, j: int, frames) -> None:
        if hasattr(frames, "detach"):
            frames = frames.detach().to("cpu").numpy()
        with self.lock:
            entry = self.director.plan[j]
        info = self.redo_info(j)
        self.totals["chunks"] += 1
        self.totals["redo_tries"] += info["tries"] - 1
        self.totals["backups"] += int(info.get("backed_up", False))
        self.totals["left_with_skip"] += int(info.get("kept_score", 0) > 0)
        header = {"t": "chunk", "session": self.session, "chunk": j, "frame0": frame0(j), "fps": FPS,
                  "entry": entry.as_dict(), "redo": info, "gen_fps": self.gen_fps()}
        if self.timeline:
            self.timeline.write(json.dumps({**header, "t_wall": time.time()}) + "\n")
            self.timeline.flush()
        self.encq.put((header, frames))

    def _encoder(self):
        from PIL import Image
        while True:
            header, frames = self.encq.get()
            try:
                parts = []
                for fr in frames:
                    buf = io.BytesIO()
                    Image.fromarray(fr).save(buf, "JPEG", quality=self.a.jpeg_quality)
                    parts.append(buf.getvalue())
                header["sizes"] = [len(p) for p in parts]
                if self.link.connected and self.link.send(header, b"".join(parts)):
                    self.sent_chunks += 1
            except Exception:  # noqa: BLE001 - lose this chunk, keep the thread (a dead encoder would stall the GPU)
                log.exception("could not encode or send chunk %s", header.get("chunk"))

    # status and auto-stop
    def status(self) -> dict:
        with self.lock:
            waits = self.director.waits()
            gen = self.director.plan[-1].as_dict() if self.director.plan else None
        idle_left = None
        if self.live_since is not None:
            idle_left = max(0.0, self.a.idle_stop_s - (time.time() - self.last_prompt))
        return {"t": "status", "mode": self.mode, "phase": self.phase, "session": self.session, "seed": self.seed,
                "generating": gen, "queue": waits, "idle_left_s": idle_left, "idle_stop_s": self.a.idle_stop_s,
                "gen_fps": self.gen_fps(), "totals": self.totals, "stop": self.stop_reason,
                "stop_pod": self.stop_pod_wanted, "vram": self.vram_cache,
                "session_chunks": self.a.chunks}

    def send_status(self) -> None:
        self.link.send(self.status(), droppable=True)

    def _watchdog(self):
        """Once a second: the auto-stops, and the deadlines that switch the pod off even if the generator hangs.
        It never blocks on the network, and an error in one pass doesn't end it."""
        beat = Path(self.a.log_dir) / "heartbeat"
        while True:
            time.sleep(1.0)
            try:
                beat.touch()      # live_run.sh kills the bench if this goes stale (a hang that froze this thread)
            except OSError:
                pass
            try:
                self._watch_once(time.time())
            except Exception:  # noqa: BLE001
                log.exception("watchdog pass failed (it keeps running)")

    def _watch_once(self, now: float) -> None:
        if not self.stop_pod_wanted:
            if self.live_since is not None:
                if now - self.last_prompt > self.a.idle_stop_s:
                    self.request_stop(f"no prompt for {self.a.idle_stop_s / 60:g} min", pod=True)
                elif now - self.link.last_seen > self.a.link_stop_s:
                    # silence, not the socket: a frozen relay can keep its connection open
                    self.request_stop(f"nothing from the OptiPlex for {self.a.link_stop_s:g} s", pod=True)
            elif now - self.started > self.a.load_deadline_s:
                self.request_stop(f"not live {self.a.load_deadline_s / 60:g} min after starting", pod=True)
        # any stop the generator hasn't acted on in time: switch off from here (120 s; 300 s for a restart, which
        # may land while a new session is being set up)
        limit = 300 if self.restart else 120
        if self.stop_at is not None and now - self.stop_at > limit and self.phase != "stopped":
            log.error("the generator did not end within %d s of '%s': switching the pod off from the watchdog",
                      limit, self.stop_reason)
            self.stop_pod_once("watchdog deadline")
            os._exit(3)
        self.send_status()

    def finish(self) -> None:
        self.phase = "stopped"
        self.link.send({"t": "bye", "reason": self.stop_reason, "stop_pod": self.stop_pod_wanted}, droppable=True)
        time.sleep(1.5)  # let the last messages out


def pod_env() -> dict:
    """RUNPOD_POD_ID and RUNPOD_API_KEY from our environment, else from the container's (an SSH session may not
    carry them). Never logged."""
    env = dict(os.environ)
    if not env.get("RUNPOD_POD_ID") or not env.get("RUNPOD_API_KEY"):
        try:
            for kv in Path("/proc/1/environ").read_bytes().split(b"\0"):
                k, _, v = kv.decode(errors="replace").partition("=")
                if k in ("RUNPOD_POD_ID", "RUNPOD_API_KEY") and not env.get(k):
                    env[k] = v
        except OSError:
            pass
    return env


def stop_pod(a) -> bool:
    if a.fake or not a.stop_pod:
        log.warning("would stop the pod now (%s)", "fake mode" if a.fake else "--no-stop-pod")
        return False
    env = pod_env()
    pid = env.get("RUNPOD_POD_ID")
    if not pid:
        log.error("no RUNPOD_POD_ID: cannot stop the pod")
        return False
    for cmd in (["runpodctl", "stop", "pod", pid], ["runpodctl", "pod", "stop", pid]):
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.error("%s failed: %s", " ".join(cmd[:3]), exc)
            continue
        log.warning("%s -> exit %d: %s", " ".join(cmd[:3]), r.returncode, (r.stdout + r.stderr).strip()[:300])
        if r.returncode == 0:
            return True
    return False


# ---- generators -----------------------------------------------------------------------------------------------------
class FakeRedo:
    def __init__(self):
        self.log, self.chunks = [], {}


class FakeGen:
    """Placeholder frames at --fake-fps, with made-up skips (a redo costs another chunk's time) and back-ups."""

    def __init__(self, a, bench):
        self.a, self.bench = a, bench

    def load(self):
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        self.np, self.Image, self.ImageDraw = np, Image, ImageDraw
        img = Image.open(self.a.image).convert("RGB").resize((self.a.width, self.a.height))
        self.base = (np.asarray(img).astype(np.float32) * 0.55).astype(np.uint8)
        fontdir = "/usr/share/fonts/truetype/dejavu/"
        try:
            self.font = ImageFont.truetype(fontdir + "DejaVuSans-Bold.ttf", 22)
            self.small = ImageFont.truetype(fontdir + "DejaVuSans.ttf", 16)
        except OSError:
            self.font = self.small = ImageFont.load_default()
        self.bench.vram = lambda: None

    def voice_level(self, n: int) -> float:
        """Loudness (RMS, 0-1) of the session's audio during frame n (the audio placed so far)."""
        w = getattr(self, "wave", None)
        if w is None:
            return 0.0
        seg = w[n * LV.SAMPLES_PER_TOKEN:(n + 1) * LV.SAMPLES_PER_TOKEN]
        return float(self.np.sqrt((seg * seg).mean())) if seg.size else 0.0

    def draw(self, n: int, k: int, attempt: int):
        im = self.Image.fromarray(self.base.copy())
        d = self.ImageDraw.Draw(im)
        w, h = im.size
        x = int((n % 50) / 50 * (w - 40))
        d.rectangle([x, h - 60, x + 40, h - 40], fill=(255, 200, 0))   # moves every frame: shows smooth play
        # the "mouth": a white bar as tall as the voice is loud in this frame (lets a test check sync without a GPU)
        bar = int(min(1.0, self.voice_level(n) * 4.0) * 200)
        if bar:
            d.rectangle([w - 60, h - 80 - bar, w - 20, h - 80], fill=(255, 255, 255))
        e = self.bench.director.plan[k] if k < len(self.bench.director.plan) else None
        d.text((16, 16), "FAKE MODEL (no GPU)", font=self.font, fill=(255, 255, 255))
        d.text((16, 48), f"session {self.bench.session}  chunk {k}  frame {n}", font=self.small, fill=(255, 255, 255))
        if attempt:
            d.text((16, 72), f"redo: try {attempt + 1}", font=self.small, fill=(255, 120, 120))
        if e is not None:
            words, line, y = e.label.split(), "", 110
            for word in words:
                if len(line) + len(word) > 34:
                    d.text((16, y), line, font=self.small, fill=(200, 230, 255))
                    line, y = "", y + 22
                line = (line + " " + word).strip()
            d.text((16, y), line, font=self.small, fill=(200, 230, 255))
        return self.np.asarray(im)

    def decode(self, k_of_frame):
        def fn(lo: int, hi: int):
            n0 = 8 * lo
            count = 1 + 8 * (hi - lo - 1)
            return self.np.stack([self.draw(n0 + i, k_of_frame(n0 + i), 0) for i in range(count)])
        return fn

    def run_session(self, session: int, seed: int) -> str:
        b = self.bench
        b.stop_exc = FakeStop
        b.redo = FakeRedo()
        rng = random.Random(seed)
        tries: dict[int, int] = collections.Counter()
        backed: set[int] = set()

        def k_of_frame(n):
            return 0 if n < 25 else 1 + (n - 25) // 32

        num_frames = session_frames(self.a.chunks)
        b.set_session_audio(num_frames)
        self.wave = self.np.zeros(num_frames * LV.SAMPLES_PER_TOKEN, dtype=self.np.float32)
        placed: set[int] = set()
        k = 0
        try:
            while True:
                fs, fe = chunk_range(k)
                e = b.assign(k)
                if e.speech is not None and e.speech["id"] not in placed:
                    placed.add(e.speech["id"])
                    pcm = b.take_speech(e.speech["id"])
                    if pcm:
                        v = self.np.frombuffer(pcm, dtype=self.np.int16).astype(self.np.float32) / 32768.0
                        at = e.speech["start_token"] * LV.SAMPLES_PER_TOKEN
                        v = v[:max(0, self.wave.size - at)]
                        self.wave[at:at + v.size] = v
                        log.info("fake: line #%d placed at token %d (%.1f s)", e.speech["id"],
                                 e.speech["start_token"], v.size / LV.SAMPLE_RATE)
                n_try = 1
                if k > 0 and rng.random() < self.a.fake_skip_rate:
                    n_try = 2 if rng.random() < 0.7 else 3
                for i in range(n_try):
                    time.sleep(chunk_frames(k) / self.a.fake_fps)
                    if k > 0:
                        att = tries[k] + i
                        frames = self.np.stack([self.draw(frame0(k) + n, k, att) for n in range(chunk_frames(k))])
                        b.emitter.frames_fn(k, att, frames)
                        b.redo.chunks.setdefault(k, {"tries": []})["tries"].append(
                            {"score": 7.0 if i < n_try - 1 else 0.0})
                if k > 0:
                    tries[k] += n_try
                    b.redo.log.append({"chunk": k, "kept_try": tries[k] - 1, "score": 0.0})
                if k >= 2 and k not in backed and k - 1 not in backed and rng.random() < self.a.fake_backup_rate:
                    backed.update({k, k - 1})
                    b.redo.log.append({"chunk": k, "backup_to": k - 1})
                    log.info("fake back-up: chunk %d -> %d", k, k - 1)
                    k -= 1
                    continue
                b.chunk_done(k, fs, fe, self.decode(k_of_frame))
                k += 1
        except FakeStop as exc:
            return str(exc)


class RealGen:
    """AvatarForever with patch 05: one pipeline, its models built once and kept (the text encoder too, so a new
    prompt is ready in about a second), one pipeline call per session."""

    def __init__(self, a, bench):
        self.a, self.bench = a, bench
        self.cache: collections.OrderedDict = collections.OrderedDict()
        self.pinned: set[str] = set()
        self.gpu = "cuda"     # where the text encoder works (a test sets "meta")

    def load(self):
        import torch
        sys.path.insert(0, str(self.a.af))
        import inference as I  # noqa: N812
        from ltx_pipelines import ARA2VidDistilledPipeline
        from ltx_pipelines.a2vid_distilled import LiveHooks, LiveStop
        from ltx_pipelines.utils.helpers import encode_prompts
        from util import build_first_frame_images, build_tiling_config, encode_first_frame_channel_condition

        self.torch, self.LiveHooks, self.LiveStop, self.encode_prompts = torch, LiveHooks, LiveStop, encode_prompts
        self.num_frames = frame0(self.a.chunks - 1) + 32
        silence = Path(self.a.silence)
        need = self.num_frames / FPS + 2.0
        if not silence.exists() or wav_seconds(silence) < need:
            write_silence(silence, need)
        argv = ["--distilled-checkpoint-path", str(self.a.ckpt), "--gemma-root", str(self.a.gemma_root),
                "--audio-path", str(silence), "--prompt", "x", "--seed", str(self.a.seed),
                "--height", str(self.a.height), "--width", str(self.a.width), "--num-frames", str(self.num_frames),
                "--frame-rate", str(FPS), "--first-frame-condition-image-path", str(self.a.image)]
        self.args = I.build_arg_parser().parse_args(argv)
        args = self.args
        self.pipe = ARA2VidDistilledPipeline(distilled_checkpoint_path=str(args.distilled_checkpoint_path),
                                             spatial_upsampler_path=None, gemma_root=str(args.gemma_root), loras=[])
        memoize_ledger(self.pipe.model_ledger)
        self.images = build_first_frame_images(args.first_frame_condition_image_path,
                                               strength=args.first_frame_image_strength, crf=args.first_frame_image_crf)
        self.ffcc = encode_first_frame_channel_condition(
            self.pipe, image_path=args.first_frame_condition_image_path, enabled=args.first_frame_channel_condition,
            height=args.height, width=args.width, crf=args.first_frame_image_crf)
        self.tiling = build_tiling_config(args)
        t0 = time.time()
        with torch.inference_mode():
            for p in self.bench.director.idle_prompts():
                self.encode(p, pin=True)
        log.info("text encoder ready, %d idle prompts encoded in %.1f s", len(self.pinned), time.time() - t0)
        self.bench.preencode = lambda prompts: [self.encode(p) for p in prompts]
        self.bench.vram = self.vram

    def vram(self) -> dict:
        t = self.torch.cuda
        return {"now_gib": round(t.memory_allocated() / 2**30, 1), "peak_gib": round(t.max_memory_allocated() / 2**30, 1)}

    def encode(self, text: str, pin: bool = False):
        if text in self.cache:
            self.cache.move_to_end(text)
        else:
            t0 = time.time()
            te = None
            if self.a.gemma_offload:
                # the text encoder lives in CPU memory and comes to the GPU only for this (about 22 GiB less GPU
                # memory, a few seconds more per new prompt)
                te = self.pipe.model_ledger.text_encoder()    # memoized: the same model every time
                te.to(self.gpu)
            try:
                out = self.encode_prompts([text], self.pipe.model_ledger)[0]
            finally:
                if te is not None:
                    te.to("cpu")
                    if self.gpu == "cuda":
                        self.torch.cuda.empty_cache()
            self.cache[text] = (out.video_encoding, out.audio_encoding)
            log.info("encoded a prompt in %.2f s%s", time.time() - t0, " (text encoder brought from CPU memory)"
                     if te is not None else "")
            while len(self.cache) > 48:
                old = next((k for k in self.cache if k not in self.pinned), None)
                if old is None:
                    break
                del self.cache[old]
        if pin:
            self.pinned.add(text)
        return self.cache[text]

    def context(self, k: int):
        return self.encode(self.bench.assign(k).prompt)

    # live voice (patch 06): the loop's audio ranges once, then each chunk's new audio tokens as it starts
    def audio_ranges(self, ranges: list[tuple[int, int]]) -> None:
        ours = LV.chunk_audio_ranges(self.num_frames)
        if [tuple(r) for r in ranges] != ours:
            log.warning("the loop's audio ranges differ from live_voice's: using the loop's")
        self.ranges = [tuple(r) for r in ranges]
        with self.bench.lock:
            self.bench.director.audio_ranges = self.ranges

    def audio_for_chunk(self, k: int, start: int, end: int):
        if self.ranges is None or tuple(self.ranges[k]) != (start, end):
            log.error("chunk %d: audio range %s doesn't match the loop's list; no voice for it", k, (start, end))
            return None
        e = self.bench.assign(k)                      # already planned by context(k)
        if e.speech is not None and e.speech["id"] not in self.placed:
            self.placed.add(e.speech["id"])
            pcm = self.bench.take_speech(e.speech["id"])
            try:
                if not pcm:
                    raise ValueError("its audio is missing")
                samples = self.torch.frombuffer(bytearray(pcm), dtype=self.torch.int16).float() / 32768.0
                self.voice.place(samples, e.speech["start_token"])
                log.info("line #%d placed at token %d (chunk %d)", e.speech["id"], e.speech["start_token"], k)
            except ValueError as exc:
                log.error("line #%d not placed: %s", e.speech["id"], exc)
                self.bench.link.send({"t": "log", "level": "error",
                                      "text": f"line #{e.speech['id']} has no voice: {exc}"}, droppable=True)
        t0 = time.time()
        try:
            tokens = self.voice.tokens_for_chunk(self.pipe.model_ledger.audio_encoder(), k, self.ranges)
            if tokens is not None and tuple(tokens.shape[-2:]) != (end - start, LV.TOKEN_WIDTH):
                raise ValueError(f"tokens {tuple(tokens.shape)} don't fit chunk {k}'s range [{start}, {end})")
        except Exception as exc:  # noqa: BLE001 - a voice that fails must not end a paid session: she stays quiet
            log.exception("chunk %d: encoding her voice failed; this chunk keeps its audio", k)
            self.bench.link.send({"t": "log", "level": "error", "text": f"her voice failed at chunk {k}: {exc}"},
                                 droppable=True)
            return None
        if tokens is not None:
            log.info("chunk %d: new audio tokens (%.0f ms)", k, (time.time() - t0) * 1000)
        return tokens

    def run_session(self, session: int, seed: int) -> str:
        torch, args, b = self.torch, self.args, self.bench
        b.stop_exc = self.LiveStop
        with torch.inference_mode():
            for p in b.director.idle_prompts():
                self.encode(p, pin=True)
        b.set_session_audio(self.num_frames)
        self.voice = LV.Timeline(self.num_frames / FPS)
        self.ranges = None
        self.placed: set[int] = set()
        hooks = self.LiveHooks(context_for_chunk=self.context, chunk_done=b.chunk_done, frames_fn=b.emitter.frames_fn,
                               audio_ranges=self.audio_ranges, audio_for_chunk=self.audio_for_chunk)
        b.redo, b.redo_source = None, hooks
        reason = "ended"
        try:
            with torch.inference_mode():
                self.pipe(
                    prompt=b.director.idle_prompts()[0], seed=seed, height=args.height, width=args.width,
                    num_frames=self.num_frames, frame_rate=float(FPS), images=self.images,
                    audio_path=str(args.audio_path), audio_start_time=0.0,
                    audio_max_duration=self.num_frames / FPS, tiling_config=self.tiling, enhance_prompt=False,
                    stage_mode="one-stage", stage1_sigmas=args.stage1_sigmas,
                    ar_video_chunk_size=args.ar_video_chunk_size, ar_history_chunk_count=args.ar_history_chunk_count,
                    ar_sink_first_chunk=args.ar_sink_first_chunk, ar_relative_positions=args.ar_relative_positions,
                    ar_history_feature_cache=args.ar_history_feature_cache,
                    ar_first_frame_prefix_condition=args.first_frame_prefix_condition,
                    ar_first_frame_condition_position=args.first_frame_condition_position,
                    first_frame_channel_condition_latent=self.ffcc,
                    first_frame_channel_condition_init=args.first_frame_channel_condition_init,
                    first_frame_channel_condition_mode=args.first_frame_channel_condition_mode,
                    ar_first_frame_channel_condition_from_first_chunk=(
                        args.first_frame_channel_condition and self.ffcc is None),
                    ar_channel_condition_current_chunk_only=args.first_frame_channel_condition,
                    fast_infer=False, prompt_schedule=None, reference_video_path=None,
                    reference_downscale_factor=1, reference_attention_strength=1.0,
                    redo_skips_tries=self.a.redo_skips, redo_skips_min_change=self.a.redo_min_change,
                    redo_skips_budget=self.a.redo_budget, redo_skips_backup=self.a.redo_skips > 1,
                    redo_mouth_cmd=None, live=hooks,
                )
        except self.LiveStop as exc:
            reason = str(exc)
        finally:
            b.redo_source = None
            del hooks
            gc.collect()
            torch.cuda.empty_cache()
        return reason


def memoize_ledger(ledger) -> None:
    """Build each model once and hand the same one out after (the pipeline would build them again every call, and
    encode_prompts frees the text encoder after every prompt)."""
    for name in ("transformer", "text_encoder", "gemma_embeddings_processor", "video_decoder", "video_encoder",
                 "audio_encoder"):
        orig = getattr(ledger, name, None)
        if orig is None:
            continue
        box: dict = {}

        def make(orig=orig, box=box, name=name):
            def built(*args, **kwargs):
                if "m" not in box:
                    t0 = time.time()
                    box["m"] = orig(*args, **kwargs)
                    log.info("built %s in %.1f s (kept for the whole bench)", name, time.time() - t0)
                return box["m"]
            return built

        setattr(ledger, name, make())


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def write_silence(path: Path, seconds: float, rate: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part.wav")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        block = b"\0\0" * rate
        for _ in range(int(seconds) + 1):
            w.writeframes(block)
    tmp.replace(path)
    log.info("wrote %s (%.0f s of silence)", path, seconds)


# ---- main -----------------------------------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fake", action="store_true", help="no model: placeholder frames (for tests)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9000)
    p.add_argument("--af", type=Path, default=Path("/workspace/avatarforever"))
    p.add_argument("--ckpt", type=Path,
                   default=Path("/workspace/avatarforever/checkpoints/avatarforever-ltx-2.3-22b.safetensors"))
    p.add_argument("--gemma-root", type=Path,
                   default=Path("/workspace/avatarforever/checkpoints/gemma-3-12b-it-qat-q4_0-unquantized"))
    p.add_argument("--image", type=Path, default=Path("/workspace/inputs/mobile_low2_448x832.png"))
    p.add_argument("--silence", type=Path, default=Path("/workspace/inputs/silence_live.wav"))
    p.add_argument("--height", type=int, default=832)
    p.add_argument("--width", type=int, default=448)
    p.add_argument("--seed", type=int, default=420)
    p.add_argument("--session-minutes", type=float, default=20.0)
    p.add_argument("--idle-stop-s", type=float, default=300.0)
    p.add_argument("--link-stop-s", type=float, default=120.0)
    p.add_argument("--load-deadline-s", type=float, default=900.0, help="switch off if not live this long after start")
    p.add_argument("--max-buffer-s", type=float, default=20.0,
                   help="pause while the OptiPlex holds more than this (above the page's 15 s 'video in hand' maximum)")
    p.add_argument("--gemma-offload", action="store_true",
                   help="keep the text encoder in CPU memory between prompts (if the GPU runs out of memory)")
    p.add_argument("--redo-skips", type=int, default=3)
    p.add_argument("--redo-budget", type=int, default=100000)
    p.add_argument("--redo-min-change", type=float, default=3.5,
                   help="the skip check's smallest jump (mean grey change at a quarter size). 6 until 2027-01-01, "
                        "which let through about 1 small jump a minute, most as her voice starts (David saw them); "
                        "3.5 flags those (10 in the 2027-01-01 recording, 8 in 2026-12-30's)")
    p.add_argument("--decode-back", type=int, default=None, help="decode each chunk again with this much context")
    p.add_argument("--decode-ahead", type=int, default=0)
    p.add_argument("--jpeg-quality", type=int, default=85)
    p.add_argument("--stop-pod", action=argparse.BooleanOptionalAction, default=True,
                   help="stop the pod when the bench stops for idleness, a lost link or the Stop button")
    p.add_argument("--log-dir", type=Path, default=Path("/workspace/runs/live_logs"))
    p.add_argument("--fake-fps", type=float, default=20.0)
    p.add_argument("--fake-skip-rate", type=float, default=0.08)
    p.add_argument("--fake-backup-rate", type=float, default=0.02)
    return p


def main() -> int:
    a = build_parser().parse_args()
    a.chunks = session_chunks(a.session_minutes)
    a.log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout),
                                  logging.FileHandler(a.log_dir / "live_af.log")])
    log.info("live bench (%s): %d chunks a session (%.1f min), port %s:%d",
             "fake" if a.fake else "AvatarForever", a.chunks, a.session_minutes, a.host, a.port)
    if not a.fake and a.stop_pod:
        missing = preflight_stop()
        if missing:
            log.error("cannot switch the pod off by itself (%s): not starting. Fix that, or pass --no-stop-pod.",
                      missing)
            return 2
    try:
        bench = Bench(a)
    except OSError as exc:
        log.error("cannot listen on %s:%d (%s): is a bench already running? Not starting.", a.host, a.port, exc)
        return 11
    log.info("bench ready: listening, loading the model")
    keep_pod = False
    try:
        gen = FakeGen(a, bench) if a.fake else RealGen(a, bench)
        gen.load()
        n = 0
        while not bench.stop_pod_wanted:          # a Stop pressed during the load or between sessions holds
            n += 1
            bench.new_session(n, a.seed + n - 1)
            log.info("session %d starts (seed %d)", n, a.seed + n - 1)
            reason = gen.run_session(n, a.seed + n - 1)
            log.info("session %d ended: %s", n, reason)
            if bench.stop_pod_wanted or not (reason == "session cap" or bench.restart):
                break
        keep_pod = bench.stop_reason is not None and not bench.stop_pod_wanted   # Stop with "keep the pod on"
    except BaseException:
        log.exception("the bench failed")
        raise
    finally:
        try:
            bench.finish()
        finally:
            if not keep_pod:
                bench.stop_pod_once(bench.stop_reason or "the bench ended unexpectedly")
    return 10 if keep_pod else 0


def preflight_stop() -> str:
    """What stop_pod needs: runpodctl, the pod's id and an API key. Returns what is missing ('' if nothing)."""
    env = pod_env()
    missing = [k for k in ("RUNPOD_POD_ID", "RUNPOD_API_KEY") if not env.get(k)]
    if not shutil.which("runpodctl"):
        missing.append("runpodctl")
    return ", ".join(missing)


if __name__ == "__main__":
    sys.exit(main())
