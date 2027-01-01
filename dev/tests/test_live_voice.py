#!/usr/bin/env python3
"""Tests for live voice on the bench (2026-12-28): the director's spoken lines, the bench's checks, and an end-to-end
run of the stand-in model (live_af.py --fake) with the real relay (live_relay.py), measuring what David would hear.

  localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live_voice.py [--long]

The end-to-end part plays one of David's Fish clips through the relay and checks:
  * the voice reaches the page whole and unedited (the clip's 48 kHz samples appear in the page's audio stream as one
    unbroken run), at real speed (25 fps while she talks), with no gap mid-line;
  * lip sync by construction: the stand-in draws a bar as tall as the voice (from the 16 kHz copy the pod got) and the
    recording's bar must line up with the recording's sound (lag 0);
  * the recording has the sound muxed in, and the captioned copy keeps it.
--long also plays a 32 s clip, which needs a lead the 5 s buffer doesn't give (the relay slows the idle or holds).
No GPU, no network beyond 127.0.0.1.
"""
from __future__ import annotations

import json
import math
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import live_director as D  # noqa: E402
import live_voice as LV  # noqa: E402

FFMPEG = str(Path.home() / ".local/bin/ffmpeg")
SHORT_CLIP = "inputs/fish_script10.mp3"       # 8.9 s
LONG_CLIP = "inputs/s8_fish_funny.mp3"        # 31.8 s
failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += not ok


# ---- 1. the director ---------------------------------------------------------------------------------------------
def frames_for(chunks: int) -> int:
    return 25 + 32 * (chunks - 1)


def test_director():
    d = D.Director(seed=3)
    ranges = LV.chunk_audio_ranges(frames_for(400))
    d.audio_ranges = ranges
    for k in range(6):
        d.assign(k)
    item = d.add_speech("Hi chat, welcome in", 3.79)
    check("1a line queued", item.kind == "say" and item.say_s == 3.79 and d.queue[-1] is item)
    entries, k = [], 6
    while k < 80:
        e = d.assign(k)
        if e.kind == "say":
            entries.append(e)
        elif entries:
            break
        k += 1
    check("1b line got a block", len(entries) > 0, f"{len(entries)} chunks")
    if not entries:
        return
    first, last = entries[0], entries[-1]
    sp = first.speech
    ks = [e.chunk for e in entries]
    check("1c chunks in a row", ks == list(range(ks[0], ks[0] + len(ks))), str(ks))
    check("1d starts one token into its first chunk", sp["start_token"] == ranges[first.chunk][0] + 1,
          f"{sp['start_token']} vs range {ranges[first.chunk]}")
    end = sp["start_token"] + math.ceil(3.79 * 25) + round(D.SAY_TAIL_S * 25)
    check("1e covers the line plus its tail, and no more", ranges[last.chunk][1] >= end > ranges[last.chunk - 1][1],
          f"end token {end}, last chunk {last.chunk} {ranges[last.chunk]}")
    check("1f planned = used", first.part == (1, len(entries)) and last.part == (len(entries), len(entries)))
    lib = d.lib
    check("1g speaking prompt", all(lib["speaking"] in e.prompt and lib["silent"] not in e.prompt for e in entries))
    check("1h label", first.label.startswith("YOUR LINE #") and "Hi chat" in first.label, first.label)
    check("1i every chunk carries the speech", all(e.speech == sp for e in entries))
    after = [d.assign(k + i) for i in range(d.calm_after_user)]
    check("1j calm after a line", all(e.kind == "calm" for e in after), str([e.kind for e in after]))
    again = d.assign(first.chunk)
    check("1k a redo asks again: same answer", again is first or again.as_dict() == first.as_dict())
    check("1l as_dict has speech", first.as_dict().get("speech", {}).get("start_token") == sp["start_token"])

    # since 2027-01-01 a line doesn't wait for a mannerism: it starts at the next chunk, finishing the mannerism while
    # talking for the chunks it had left, then takes its own action
    d2 = D.Director(seed=5)
    d2.audio_ranges = ranges
    k = 0
    while d2.assign(k).kind != "mannerism":
        k += 1
    m = d2.plan[k]
    left = d2.cur.planned - d2.cur.done
    it2 = d2.add_speech("later", 4.0, action="She smiles warmly at the camera.")
    w = d2.waits()
    check("1m waits() lists the line, starting at the next chunk", len(w) == 1 and w[0]["kind"] == "say"
          and w[0]["id"] == it2.id and w[0]["starts_in_chunks"] == 0, str(w)[:200])
    line = []
    while True:
        k += 1
        e = d2.assign(k)
        if e.kind != "say":
            break
        line.append(e)
    mtext = d2.lib["actions"][m.key]["text"]
    check("1n a line sent during a mannerism starts at once, finishing the mannerism while talking",
          len(line) > left and line[0].chunk == m.chunk + 1
          and all(e.action == mtext for e in line[:left]) and all(e.action != mtext for e in line[left:])
          and all(d2.lib["speaking"] in e.prompt for e in line),
          f"{left} left; " + str([(e.chunk, e.action[:20]) for e in line]))
    prompts = d2.idle_prompts()
    calm_keys = d2.calm_keys
    check("1n2 each mannerism's and calm look's talking prompt is encoded up front (the first calm look first)",
          prompts[0] == d2.prompt_for_action(d2.lib["actions"][calm_keys[0]]["text"])
          and d2.prompt_for_action(mtext, speaking=True) in prompts
          and all(d2.prompt_for_action(d2.lib["actions"][c]["text"], speaking=sp) in prompts
                  for c in calm_keys for sp in (False, True))
          and len(prompts) == len(set(prompts)))
    # her calm looks (2027-01-01, David: "We should not have her constantly smiling"): each calm stretch after a
    # mannerism takes the next look, never the same twice running, and only one of them is the smile
    d6 = D.Director(seed=11)
    d6.audio_ranges = ranges
    looks, prev_kind = [], None
    for k in range(400):
        e = d6.assign(k)
        if e.kind == "calm" and prev_kind != "calm":
            looks.append(e.action)
        prev_kind = e.kind
    texts = {d6.lib["actions"][c]["text"] for c in d6.calm_keys}
    smile = d6.lib["actions"]["calm"]["text"]
    check("1n6 calm stretches rotate through all her calm looks, never the same twice running",
          set(looks) == texts and all(a != b for a, b in zip(looks, looks[1:])) and len(texts) >= 4,
          f"{len(set(looks))} looks in {len(looks)} stretches")
    check("1n7 only one calm look smiles, and the smile is at most a third of the calm stretches",
          smile in texts and not any("smil" in t or "content" in t for t in texts - {smile})
          and looks.count(smile) <= len(looks) / 3,
          f"{looks.count(smile)} of {len(looks)}")
    d7 = D.Director(seed=11)
    d7.audio_ranges = ranges
    k = 0
    while True:                                   # into a calm stretch whose look isn't the smile
        e = d7.assign(k)
        k += 1
        if e.kind == "calm" and e.action != smile and e.part[0] >= 2:
            break
    look = e.action
    d7.add_speech("a calm line", 3.0, smile)      # the brain's calm action (live_chat.json's calm text)
    e2 = d7.assign(k)
    d8 = D.Director(seed=11)
    check("1n8 a line whose action is calm keeps the calm look she is in; another action is kept as sent",
          e2.kind == "say" and e2.action == look and d8.line_action("She waves.") == "She waves."
          and d8.line_action("") == d8.lib["actions"][d8.calm_key]["text"], f"{e2.kind} {e2.action[:40]}")
    # a line sent right after a mannerism ends starts with no calm chunk first
    d4 = D.Director(seed=5)
    d4.audio_ranges = ranges
    k = 0
    while d4.assign(k).kind != "mannerism":
        k += 1
    while d4.cur.done < d4.cur.planned:
        k += 1
        d4.assign(k)
    d4.add_speech("right after", 2.0)
    e = d4.assign(k + 1)
    check("1n3 a line right after a mannerism needs no calm chunk", e.kind == "say", e.kind)
    # two lines in a row: one calm chunk between them (calm_after_say)
    d5 = D.Director(seed=5)
    d5.audio_ranges = ranges
    for j in range(3):
        d5.assign(j)
    d5.add_speech("one", 2.0)
    d5.add_speech("two", 2.0)
    kinds = [d5.assign(j).kind for j in range(3, 30)]
    first_end = kinds.index("say") + kinds[kinds.index("say"):].index("calm")
    gap = kinds[first_end:].index("say")
    check("1n4 one calm chunk between two lines", gap == d5.calm_after_say == 1, str(kinds))
    # a typed prompt still waits for the mannerism to end plus calm (test_live.py 3a checks the count)
    d6 = D.Director(seed=5)
    k = 0
    while d6.assign(k).kind != "mannerism":
        k += 1
    d6.add_user("She waves at the camera", 3)
    check("1n5 a typed prompt still waits for a mannerism", d6.assign(k + 1).kind == "mannerism"
          or d6.plan[k + 1].kind == "calm")

    for bad in (0.1, 61.0):
        try:
            d2.add_speech("x", bad)
            check(f"1o refuses {bad} s", False)
        except ValueError:
            check(f"1o refuses {bad} s", True)
    d3 = D.Director(seed=1)
    d3.add_speech("no ranges", 2.0)
    try:
        for k in range(30):
            d3.assign(k)
        check("1p no audio ranges: refused", False)
    except RuntimeError:
        check("1p no audio ranges: refused", True)


# ---- 2. the bench's check of a line --------------------------------------------------------------------------------
def test_bench_checks():
    import live_af as L
    cap, secs, act = L.speech_from({"rate": 16000, "format": "s16le", "text": "hi", "action": "a"}, bytes(32000))
    check("2a 1 s line", (cap, round(secs, 3), act) == ("hi", 1.0, "a"))
    for h, pay, why in (({"rate": 48000, "format": "s16le"}, bytes(10), "wrong rate"),
                        ({"rate": 16000, "format": "f32le"}, bytes(10), "wrong format"),
                        ({"rate": 16000, "format": "s16le"}, bytes(11), "odd bytes")):
        try:
            L.speech_from(h, pay)
            check(f"2b refuses {why}", False)
        except ValueError:
            check(f"2b refuses {why}", True)
    check("2c session_frames", L.session_frames(10) == frames_for(10))


# ---- 4. the real generator's voice code (RealGen), with a CPU audio encoder (checkpoint config, random weights) ----
def test_realgen_voice():
    import torch
    from types import SimpleNamespace
    import live_af as L
    sys.path.insert(0, str(ROOT / "dev/tests"))
    import test_voice_window as TV
    from ltx_core.model.audio_vae.model_configurator import AudioEncoderConfigurator
    torch.manual_seed(0)
    enc = AudioEncoderConfigurator.from_config(TV.checkpoint_config()).eval()
    enc.per_channel_statistics.get_buffer("std-of-means").fill_(1.0)     # (as test_voice_window: no real weights)
    enc.per_channel_statistics.get_buffer("mean-of-means").fill_(0.0)
    a = L.build_parser().parse_args(["--fake", "--port", "0", "--log-dir", tempfile.mkdtemp(prefix="livevoice_rg_"),
                                     "--image", str(ROOT / "inputs/mobile_low2_448x832.png")])
    a.chunks = 24
    bench = L.Bench(a)
    bench.new_session(1, 420)
    gen = L.RealGen(a, bench)
    gen.torch, gen.num_frames = torch, L.session_frames(a.chunks)      # (load() sets these on the pod)
    gen.pipe = SimpleNamespace(model_ledger=SimpleNamespace(audio_encoder=lambda: enc))
    # what run_session sets up before the loop starts
    bench.set_session_audio(gen.num_frames)
    gen.voice, gen.ranges, gen.placed = LV.Timeline(gen.num_frames / 25), None, set()
    ranges = LV.chunk_audio_ranges(gen.num_frames)
    gen.audio_ranges(ranges)
    check("4a the director got the loop's ranges", bench.director.audio_ranges == ranges)
    pcm = decode(ROOT / "inputs/uploads/Lionlisa-2026-12-24-00-42-_excited_-Hiii_-Welcome-in_-I_m-so-happy-you_re.mp3",
                 16000)
    for k in range(3):
        bench.assign(k)
    bench.on_message({"t": "speech", "rate": 16000, "format": "s16le", "text": "hiii", "client_id": "c1"}, pcm)
    check("4b line queued with its audio", len(bench.director.queue) == 1 and len(bench.speech) == 1)
    got, first_say = {}, None
    with torch.no_grad():
        for k in range(3, a.chunks):
            e = bench.assign(k)                    # what context(k) does first
            if e.kind == "say" and first_say is None:
                first_say = k
            t = gen.audio_for_chunk(k, *ranges[k])
            again = gen.audio_for_chunk(k, *ranges[k])        # a redo of the same chunk
            if t is not None:
                got[k] = t
            if again is not None:
                check(f"4 chunk {k}: a redo is handed nothing", False)
        whole = LV.encode_tokens(enc, gen.voice.wave)
    check("4c the line was placed and its audio taken", 1 in gen.placed and not bench.speech)
    check("4d tokens start at the line's first chunk", first_say is not None and min(got) == first_say,
          f"first say chunk {first_say}, tokens for {sorted(got)}")
    st = bench.director.plan[first_say].speech["start_token"]
    w = gen.voice.wave
    n = len(pcm) // 2
    want = torch.frombuffer(bytearray(pcm), dtype=torch.int16).float() / 32768.0
    check("4e her voice sits in the timeline at the line's start token, whole",
          torch.equal(w[st * 640: st * 640 + n], want) and float(w[:st * 640].abs().max()) == 0.0)
    worst = max(float((got[k] - whole[ranges[k][0]:ranges[k][1]]).abs().max() /
                      (whole[ranges[k][0]:ranges[k][1]].abs().max() + 1e-9)) for k in got)
    check("4f each chunk's tokens match encoding the whole timeline", worst < 1e-4, f"worst relative diff {worst:.1e}")
    check("4g shapes", all(t.shape == (ranges[k][1] - ranges[k][0], 128) for k, t in got.items()))
    # a broken encoder: logged, the chunk keeps its audio, the session goes on
    gen2 = L.RealGen(a, bench)
    gen2.torch, gen2.num_frames = torch, gen.num_frames

    def boom():
        raise RuntimeError("encoder broke (test)")
    gen2.pipe = SimpleNamespace(model_ledger=SimpleNamespace(audio_encoder=boom))
    gen2.voice, gen2.ranges, gen2.placed = LV.Timeline(gen2.num_frames / 25), ranges, {1}
    gen2.voice.place(want, ranges[5][0] + 1)
    try:
        r = gen2.audio_for_chunk(5, *ranges[5])
        check("4h a failing encode returns nothing and doesn't raise", r is None)
    except Exception as exc:  # noqa: BLE001
        check("4h a failing encode returns nothing and doesn't raise", False, repr(exc))
    bench.link.close() if hasattr(bench.link, "close") else None


# ---- 5. the review's findings (2026-12-28): each scenario it described, checked -----------------------------------
def test_review_fixes():
    from types import SimpleNamespace
    import live_af as L
    import live_relay as RL
    # (1) a line that can't finish before the session's last aired chunk waits for the next session
    d = D.Director(seed=3)
    d.audio_ranges = LV.chunk_audio_ranges(frames_for(12))
    for k in range(8):
        d.assign(k)
    d.add_speech("too late", 3.8)                 # needs 4-5 chunks; only chunks 8-10 can still air
    kinds = [d.assign(k).kind for k in range(8, 12)]
    check("5a a line that would be cut off at the session's end doesn't start", "say" not in kinds and len(d.queue) == 1,
          str(kinds))
    d2 = D.Director(seed=3)
    d2.audio_ranges = LV.chunk_audio_ranges(frames_for(30))
    d2.add_speech("fits", 3.8)
    kinds2 = [d2.assign(k).kind for k in range(0, 20)]
    check("5b the same line starts when it fits", "say" in kinds2, str(kinds2))
    # (2) a queued line is pre-encoded with its real speaking prompt
    a = L.build_parser().parse_args(["--fake", "--port", "0", "--log-dir", tempfile.mkdtemp(prefix="livevoice_q_"),
                                     "--image", str(ROOT / "inputs/mobile_low2_448x832.png")])
    a.chunks = 24
    bench = L.Bench(a)
    bench.new_session(1, 420)
    bench.set_session_audio(L.session_frames(a.chunks))
    bench.on_message({"t": "speech", "rate": 16000, "format": "s16le", "text": "hi", "client_id": "q1",
                      "action": "She waves at the camera."}, bytes(32000))
    q = bench.queued_prompts()
    lib = bench.director.lib
    check("5c a queued line's pre-encoded prompt is its speaking prompt",
          len(q) == 1 and lib["speaking"] in q[0] and "She waves at the camera." in q[0] and lib["silent"] not in q[0])
    check("5d the pod's queue lists the line's client id", bench.director.waits()[0].get("client_id") == "q1")
    # (relay) a State without a network
    ra = SimpleNamespace(max_fps=25.0, target_buffer=5.0, ffmpeg=FFMPEG, runs=tempfile.mkdtemp(prefix="livevoice_r_"),
                         ratings=str(Path(tempfile.mkdtemp(prefix="livevoice_rt_")) / "r.json"), max_lead_s=18.0,
                         pod=None, connect="127.0.0.1:1", listen_port=0)
    st = RL.State(ra)

    def frames(key, part_total, n, session=1, kind="say", chunk=5):
        e = {"kind": kind, "key": key, "part": [1, part_total], "user_id": 1,
             "speech": {"id": 1, "client_id": "c1", "start_token": 0, "tokens": 10, "seconds": 1.0}}
        h = {"t": "chunk", "session": session, "chunk": chunk, "frame0": 0, "entry": e}
        return [(b"jpeg", h, i) for i in range(n)]
    # (1) the line's run is followed by other frames: no more of it is coming, so it starts
    st.buffer.extend(frames("say-1", 5, 64))
    with st.cv:
        short_alone = st._lead_ok(0)
    st.buffer.extend(frames("calm-9", 2, 10, session=2, kind="calm"))
    with st.cv:
        ok_followed = st._lead_ok(0)
    check("5e a cut-short line (other frames after it) starts instead of freezing", not short_alone and ok_followed)
    st.buffer.clear()
    st.buffer.extend(frames("say-1", 5, 64))
    st.hold_since = time.time() - (RL.MAX_HOLD_S + 1)
    with st.cv:
        ok_capped = st._lead_ok(0)
    st.hold_since = None
    check("5f a hold never lasts past MAX_HOLD_S", ok_capped)
    st.last_gen = 18.5
    check("5g the last measured GPU rate is used while the pod pauses", st.gen_rate() == 18.5)
    st.line_lead = "rate"
    by_rate = st.lead_needed(160, 20.0)
    st.line_lead = "whole"
    check("5g2 a line starts only once all of it is in hand (whole, the default), capped at max_lead_s",
          st.lead_needed(160, 20.0) == 160 and by_rate < 160 and st.lead_needed(10_000, 20.0) == 18.0 * 25
          and RL.build_parser().parse_args([]).line_lead == "whole", f"rate rule {by_rate:.0f}")
    st.arrivals.clear()
    st.last_gen = 12.0
    check("5g3 while the GPU pauses, idle plays at most its last rate, not full speed", st.rate() <= 12.0 * 1.15,
          f"{st.rate():.1f} fps")
    # (3) a line no longer coming stops slowing the idle
    st.buffer.clear()
    st.lines["c1"] = {"pcm": b"", "frames_est": 300, "t": time.time(), "seen": time.time(), "started": False}
    with st.cv:
        pend = st._pending_short(18.5)
    st.lines["c1"]["seen"] = time.time() - RL.LINE_GRACE_S - 1
    with st.cv:
        stale = st._pending_short(18.5)
    check("5h a waiting line builds a lead; one the pod no longer lists stops doing so", pend and not stale)
    st.on_pod({"t": "status", "queue": [{"client_id": "c1"}]}, b"")
    check("5i the pod's status keeps a waiting line current", time.time() - st.lines["c1"]["seen"] < 2)
    st.on_pod({"t": "ack", "client_id": "c1", "error": "refused (test)"}, b"")
    check("5j a late refusal drops the line", "c1" not in st.lines)
    # (7) the lines kept: at most MAX_LINES, never dropping one still on its way
    with st.cv:
        for i in range(RL.MAX_LINES + 5):
            st.lines[f"x{i}"] = {"pcm": b"", "frames_est": 10, "t": 0, "seen": time.time(),
                                 "started": i < 10}
        st.trim_lines()
    left = set(st.lines)
    check("5k trimming drops played lines first and keeps the ones on their way",
          len(left) <= RL.MAX_LINES and all(f"x{i}" in left for i in range(10, RL.MAX_LINES + 5)), f"{len(left)} kept")
    # (lag fix, 2027-01-01) a game line doesn't wait for the pod's answer; the recording keeps each line's timings
    st.link = SimpleNamespace(send=lambda h, p=b"": True, connected=True)      # a pod that never answers
    rec = st.recorder
    rec.on, rec.n, rec.lines, rec.sent = True, 0, [], []
    t0 = time.time()
    code, res = st.send_line(b"\0\0" * 16000, b"\0\0" * 48000, "game: test", "calm", {"game": {"say": "hi"}},
                             ack_wait=0.3)
    quick = time.time() - t0
    cid = res.get("client_id")
    check("5k2 a game line returns without waiting for the pod's answer", code == 200 and quick < 1.0, f"{quick:.2f} s")
    st.on_pod({"t": "ack", "client_id": cid, "id": 7, "kind": "say"}, b"")
    with st.cv:
        st.frame_audio({"frame0": 0, "entry": {"speech": {"client_id": cid, "start_token": 0}}}, 0)
    ln = rec.lines[-1]
    check("5k3 the recording keeps when the line was sent, answered and first heard",
          ln.get("client_id") == cid and ln.get("sent_wall") and ln.get("ack_after_s") is not None
          and ln.get("aired_wall") and ln.get("aired_s") == 0.0, str(ln)[:200])
    rec.on = False
    st.link = None
    # the side view (2027-01-01: the gaming show's game beside her on the live page)
    sa = RL.build_parser().parse_args(["--side-view", "/frame.jpg", "--side-label", "the game", "--side-delay-s", "20"])
    ra2 = SimpleNamespace(**{**vars(ra), "side_view": sa.side_view, "side_label": sa.side_label,
                             "side_delay_s": sa.side_delay_s})
    st2 = RL.State(ra2)
    check("5k4 a side view is in the status for the page (and absent without one); the page can show it",
          st2.status()["side"] == {"url": "/frame.jpg", "label": "the game", "delay_s": 20.0}
          and st.side is None and RL.build_parser().parse_args([]).side_view is None
          and 'id="sidebox"' in RL.PAGE and "sideSetup(st.side)" in RL.PAGE, str(st2.status()["side"]))
    # (7) clip lengths come from ffprobe; the list only offers clips of 60 s or less
    v = RL.Voices(FFMPEG)
    cat = {c["id"]: c for c in v.catalog()}
    check("5l clip list from ffprobe, without decoding", SHORT_CLIP in cat and not v.cache and
          abs(cat[SHORT_CLIP]["seconds"] - 8.9) < 0.1, f"{len(cat)} clips, cache {len(v.cache)}")


# ---- 3. end to end: the stand-in model and the relay ---------------------------------------------------------------
def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def get_json(port, path, timeout=5):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
        return json.loads(r.read())


def post_json(port, path, body, timeout=10):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Live-Page": "1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class Listener(threading.Thread):
    """The page's audio: GET /live/audio.pcm, keeping every read with its arrival time."""

    def __init__(self, port):
        super().__init__(daemon=True)
        self.port, self.reads, self.stop = port, [], False

    def run(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/live/audio.pcm", timeout=30) as r:
            while not self.stop:
                b = r.read1(65536)
                if not b:
                    break
                self.reads.append((time.monotonic(), b))


def decode(path, rate):
    r = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le",
                        "-"], capture_output=True, check=True)
    return r.stdout


def play_line(relay_port, listener, clip, timeout):
    """Say the clip; wait until it has played; return (bytes start, bytes end) of the clip in the listener's stream
    and the arrival times of each of its 40 ms pieces."""
    import numpy as np
    pcm48 = decode(ROOT / clip, 48000)
    code, j = post_json(relay_port, "/live/say", {"clip": clip, "action": ""})
    check(f"3 say {Path(clip).name}", code == 200 and j.get("ok"), str(j))
    t_end = time.time() + timeout
    seen_say = False
    t_sent, t_start, held, plays, bufs = time.time(), None, 0.0, [], []
    while time.time() < t_end:
        st = get_json(relay_port, "/live/status")
        kind = (st.get("now") or {}).get("kind")
        if kind == "say" and not seen_say:
            t_start = time.time()
        seen_say = seen_say or kind == "say"
        if seen_say and kind != "say":
            break
        if st.get("holding"):
            held += 0.25
        if not seen_say:
            plays.append(st.get("play_fps") or 0)
            bufs.append(st.get("buffer_s") or 0)
        time.sleep(0.25)
    check(f"3 {Path(clip).name} played", seen_say)
    print(f"   info: on screen {t_start - t_sent if t_start else -1:.1f} s after Say it; held about {held:.1f} s; "
          f"before it: buffer up to {max(bufs or [0]):.1f} s, play fps down to {min(plays or [0]):.1f}", flush=True)
    time.sleep(1.0)
    # where is the clip in the stream?
    stream = b"".join(b for _, b in listener.reads)
    times = []
    for t, b in listener.reads:
        times.extend([t] * len(b))
    # find the first non-silent sample of the clip in the stream, then compare the whole clip
    clip_a = np.frombuffer(pcm48, dtype=np.int16)
    first_nz = int(np.flatnonzero(clip_a)[0])
    s = np.frombuffer(stream[:len(stream) // 2 * 2], dtype=np.int16)
    head = clip_a[first_nz:first_nz + 4800]
    cand = np.flatnonzero(s == head[0])
    at = None
    for c in cand:
        if np.array_equal(s[c:c + head.size], head):
            at = int(c) - first_nz
            break
    ok = at is not None and at >= 0 and np.array_equal(s[at:at + clip_a.size], clip_a)
    check(f"3 {Path(clip).name}: whole clip in the page's audio, unbroken and unedited", ok,
          f"at sample {at}, {clip_a.size / 48000:.2f} s")
    if not ok:
        return
    piece = 1920
    starts = range(at, at + clip_a.size, piece)
    arr = [times[2 * i] for i in starts if 2 * i < len(times)]
    gaps = np.diff(arr)
    span = arr[-1] - arr[0]
    want = (len(arr) - 1) / 25.0
    check(f"3 {Path(clip).name}: real speed", abs(span - want) < 0.03 * want + 0.15,
          f"played in {span:.2f} s, the line is {want:.2f} s")
    check(f"3 {Path(clip).name}: no gap mid-line", gaps.max() < 0.15,
          f"largest gap {gaps.max() * 1000:.0f} ms (pieces 40 ms)")


def bar_heights(video, w_px, h_px):
    import numpy as np
    r = subprocess.run([FFMPEG, "-v", "error", "-i", str(video), "-map", "0:v", "-f", "rawvideo", "-pix_fmt", "gray",
                        "-"], capture_output=True, check=True)
    f = np.frombuffer(r.stdout, dtype=np.uint8).reshape(-1, h_px, w_px)
    col = f[:, h_px - 280:h_px - 80, w_px - 50:w_px - 30].mean(axis=2)      # the bar's column
    return (col > 200).sum(axis=1).astype(float)


def test_end_to_end(long: bool):
    import numpy as np
    scratch = Path(tempfile.mkdtemp(prefix="livevoice_"))
    runs = scratch / "runs"
    runs.mkdir()
    ratings = scratch / "ratings.json"
    shutil.copy(ROOT / "prompt_ratings.json", ratings)
    bench_port, relay_port = free_port(), free_port()
    py = sys.executable
    bench = subprocess.Popen([py, "-I", str(ROOT / "scripts/live_af.py"), "--fake", "--port", str(bench_port),
                              "--log-dir", str(scratch / "logs"), "--image", str(ROOT / "inputs/mobile_low2_448x832.png"),
                              "--fake-fps", "20", "--no-stop-pod", "--idle-stop-s", "600"],
                             stdout=open(scratch / "bench.out", "w"), stderr=subprocess.STDOUT)
    time.sleep(1.5)
    relay = subprocess.Popen([py, "-I", str(ROOT / "scripts/live_relay.py"), "--connect", f"127.0.0.1:{bench_port}",
                              "--listen-port", str(relay_port), "--runs", str(runs), "--ratings", str(ratings)],
                             stdout=open(scratch / "relay.out", "w"), stderr=subprocess.STDOUT)
    print("scratch:", scratch, "bench pid", bench.pid, "relay pid", relay.pid, flush=True)
    try:
        t0 = time.time()
        while time.time() - t0 < 60:
            try:
                st = get_json(relay_port, "/live/status")
                if st.get("now"):
                    break
            except OSError:
                pass
            time.sleep(0.5)
        check("3 playing", bool(st.get("now")), f"after {time.time() - t0:.1f} s")
        clips = get_json(relay_port, "/live/clips", timeout=60)["clips"]
        ids = {c["id"]: c for c in clips}
        check("3 clip list", SHORT_CLIP in ids and LONG_CLIP in ids and all(c["seconds"] <= 60 for c in clips),
              f"{len(clips)} clips, e.g. {clips[0]['label']!r}")
        code, j = post_json(relay_port, "/live/say", {"clip": "../secrets.txt"})
        check("3 refuses a file not in the list", code == 400, str(j))
        code, j = post_json(relay_port, "/live/record", {"on": True})
        silent_name = j.get("name")
        time.sleep(3)
        post_json(relay_port, "/live/record", {"on": False})
        t1 = time.time()
        while time.time() - t1 < 120:
            if silent_name in ((get_json(relay_port, "/live/status").get("recording") or {}).get("saved") or []):
                break
            time.sleep(1)
        pr = subprocess.run([FFMPEG.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "stream=codec_type",
                             "-of", "csv=p=0", str(runs / silent_name / "video.mp4")], capture_output=True, text=True)
        ss = json.loads((runs / silent_name / "settings.json").read_text())
        check("3 a recording with no line stays silent", pr.stdout.split() == ["video"] and ss.get("audio") == "none"
              and not (runs / silent_name / "audio.wav").exists(), f"{pr.stdout.split()} {ss.get('audio')}")
        listener = Listener(relay_port)
        listener.start()
        code, j = post_json(relay_port, "/live/record", {"on": True})
        check("3 record", code == 200, str(j))
        name = j.get("name")
        play_line(relay_port, listener, SHORT_CLIP, 120)
        if long:
            play_line(relay_port, listener, LONG_CLIP, 240)
        time.sleep(2)
        post_json(relay_port, "/live/record", {"on": False})
        t1 = time.time()
        while time.time() - t1 < 300:
            st = get_json(relay_port, "/live/status")
            if name in ((st.get("recording") or {}).get("saved") or []):
                break
            time.sleep(1)
        listener.stop = True
        d = runs / name
        vid = d / "video.mp4"
        probe = subprocess.run([FFMPEG.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries",
                                "stream=codec_type,width,height,duration", "-of", "json", str(vid)],
                               capture_output=True, text=True)
        streams = json.loads(probe.stdout or "{}").get("streams", [])
        kinds = [s["codec_type"] for s in streams]
        check("3 recording has video and her voice", kinds.count("video") == 1 and kinds.count("audio") == 1, str(kinds))
        cap = d / "video_captioned.mp4"
        pc = subprocess.run([FFMPEG.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "stream=codec_type",
                             "-of", "csv=p=0", str(cap)], capture_output=True, text=True)
        check("3 captioned copy keeps the voice", "audio" in pc.stdout.split(), pc.stdout.replace("\n", " "))
        s = json.loads((d / "settings.json").read_text())
        check("3 settings list the line(s)", len(s.get("lines_spoken", [])) == (2 if long else 1)
              and s.get("audio", "").startswith("her voice"), str(s.get("lines_spoken"))[:200])
        if "audio" not in kinds:
            return
        v = next(x for x in streams if x["codec_type"] == "video")
        a_dur = float(next(x for x in streams if x["codec_type"] == "audio").get("duration", 0))
        v_dur = float(v.get("duration", 0))
        check("3 sound as long as the video", abs(a_dur - v_dur) < 0.1, f"audio {a_dur:.2f} s, video {v_dur:.2f} s")
        # lip sync: the bar (drawn on the GPU side from its 16 kHz copy) against the recording's sound
        bars = bar_heights(vid, int(v["width"]), int(v["height"]))
        pcm = np.frombuffer(decode(vid, 48000), dtype=np.int16).astype(float) / 32768
        n = min(bars.size, pcm.size // 1920)
        rms = np.sqrt((pcm[:n * 1920].reshape(n, 1920) ** 2).mean(axis=1))
        b, r = bars[:n] - bars[:n].mean(), rms - rms.mean()
        lags = range(-12, 13)
        cc = [float(np.dot(b[max(0, l):n + min(0, l)], r[max(0, -l):n - max(0, l)])) for l in lags]
        best = list(lags)[int(np.argmax(cc))]
        corr = float(np.corrcoef(b, r)[0, 1])
        check("3 lip sync (bar vs sound): lag 0 frames", best == 0, f"best lag {best} frames, correlation {corr:.2f}")
        check("3 bar follows the voice", corr > 0.8, f"{corr:.2f}")
        talk = (bars > 0).sum()
        check("3 the bar moved only while she talked", talk > 0 and talk <= (8.94 + (31.82 if long else 0)) * 25 + 5,
              f"{talk} frames with the bar")
    finally:
        for p in (relay, bench):
            p.terminate()
        for p in (relay, bench):
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()
        print("relay log tail:", (scratch / "relay.out").read_text()[-600:].replace("\n", " | "), flush=True)


def main():
    long = "--long" in sys.argv
    test_director()
    test_bench_checks()
    test_realgen_voice()
    test_review_fixes()
    if "--no-e2e" not in sys.argv:
        test_end_to_end(long)
    print("ALL PASS" if failures == 0 else f"{failures} FAILED", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
