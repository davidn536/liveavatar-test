"""CPU test of the live test bench (patch 05_live, scripts/live_director.py, scripts/live_af.py, scripts/live_proto.py).
No model weights: AvatarForever's real chunk loop runs on a tiny 64x64 latent with a fake denoiser and decoder.

  1. The live hook in the real loop: chunk_done is called once per chunk, in order, with the chunk's latent range;
     its decode() gives the right frame count; the output is identical with and without the hook; LiveStop raised
     from it ends the loop at once and comes out of _denoise_video_only_ar.
  2. Live with redo skips and back-ups (scripted check scores): the Emitter sends every chunk exactly once, in order,
     each with its kept try's frames, and a chunk redone by a back-up is sent with its new frames, never the old.
  3. The director: a prompt waits for the mannerism to end plus one calm chunk (two after a prompt of David's);
     durations 1/3/5/10/15/20 s run 1/3/4/8/12/16 chunks; prompts keep their order; answers never change; the idle rotation
     uses only the kept mannerisms, never the same one twice in a row; the predicted start time is right.
  4. The message format: round trip, frame splitting, and refusing bad sizes.
Run: localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live.py
"""
import io
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dev/tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import torch  # noqa: E402
import ltx_pipelines.a2vid_distilled as A  # noqa: E402
import test_redo_skips as T  # noqa: E402  (its helpers: the fake pipeline, denoisers and decoder)
import live_af as L  # noqa: E402
import live_director as D  # noqa: E402
import live_proto as P  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += not ok


def run(pipe, n, builder, redo=None, live=None, seed=0):
    from ltx_core.components.diffusion_steps import EulerDiffusionStep
    from ltx_core.components.noisers import GaussianNoiser
    from ltx_core.types import AudioLatentShape, VideoPixelShape
    shape = VideoPixelShape(batch=1, frames=n, height=64, width=64, fps=T.FPS)
    audio_shape = AudioLatentShape.from_duration(batch=1, duration=n / T.FPS, channels=8, mel_bins=16)
    total = pipe._total_video_latent_frames(shape)
    out = pipe._denoise_video_only_ar(
        output_shape=shape, conditionings=[], noiser=GaussianNoiser(generator=torch.Generator().manual_seed(seed)),
        sigmas=T.SIGMAS, stepper=EulerDiffusionStep(), denoise_fn_builder=builder, total_video_latent_frames=total,
        ar_video_chunk_size=4, ar_history_chunk_count=1, ar_sink_first_chunk=True, ar_relative_positions=True,
        ar_history_feature_cache=False, ar_first_frame_prefix_condition=False,
        ar_first_frame_condition_position="prepend", ar_rope_max_temporal_index=None, dtype=torch.float32,
        initial_audio_latent=torch.zeros(1, 8, audio_shape.frames, 16), noise_scale=float(T.SIGMAS[0]),
        redo_skips=redo, live=live)
    return T.tokens(out.latent)


def make_live(chunk_done, frames_fn=None):
    live = A.LiveHooks(context_for_chunk=lambda k: (None, None), chunk_done=chunk_done, frames_fn=frames_fn)
    live.decoder_factory, live.tiling_config, live.seed = T.FakeDecoder, None, 0
    return live


def test_hook():
    pipe = T.make_pipeline()
    N = 225  # 8 chunks
    plain = run(pipe, N, T.history_denoiser)
    calls, counts = [], []

    def done(k, fs, fe, decode):
        calls.append((k, fs, fe))
        lo = max(0, fs - 2)
        counts.append((decode(lo, fe).shape[0], 1 + 8 * (fe - lo - 1)))

    hooked = run(pipe, N, T.history_denoiser, live=make_live(done))
    check("1a hook called once per chunk, in order, with its latent range",
          calls == [(k, *L.chunk_range(k)) for k in range(7)] + [(7, 28, 29)], str(calls))  # 225 frames: a 1-frame last chunk
    check("1b decode() gives 1 + 8 (frames - 1) frames", all(a == b for a, b in counts), str(counts[:3]))
    check("1c output identical with and without the hook", torch.equal(plain, hooked))
    seen = []

    def stop_at_3(k, fs, fe, decode):
        seen.append(k)
        if k == 3:
            raise A.LiveStop("test stop")

    try:
        run(pipe, N, T.history_denoiser, live=make_live(stop_at_3))
        stopped = False
    except A.LiveStop as exc:
        stopped = str(exc) == "test stop"
    check("1d LiveStop from the hook ends the loop at once and comes out", stopped and seen == [0, 1, 2, 3], str(seen))


class StubBench:
    """What the Emitter needs from the bench: emit() and kept_try() (from the redo log)."""

    def __init__(self, redo):
        self.redo, self.sent = redo, []

    def emit(self, j, frames):
        self.sent.append((j, frames))

    def kept_try(self, j):
        for e in reversed(self.redo.log):
            if e.get("chunk") == j and "kept_try" in e:
                return e["kept_try"]
        return None


def test_emitter_with_redo():
    pipe = T.make_pipeline()
    N = 225  # 8 chunks
    # chunk 2: fails, then clean (kept try 1). chunk 5: fails all 3 tries -> back-up redoes chunk 4, then chunk 5
    # (tries 3.. of chunk 5 are clean). chunk 4's first pass is clean (try 0), its back-up pass try 1.
    scores = {2: [7.0, 0.0], 5: [9.0, 8.0, 7.5, 0.0]}
    redo = T.redo_cfg(tries=3)
    redo.backup = True
    stub = StubBench(redo)
    em = L.Emitter(stub, lag=1)
    tagged = {}

    def make(cfg, video_tools, prefix):
        def chk(video_state, k, fs, fe, attempt):
            s = scores.get(k, [0.0])
            score = s[min(attempt, len(s) - 1)]
            frames = torch.full((32, 4, 4, 3), k * 10 + attempt, dtype=torch.uint8)   # tagged by (chunk, try)
            tagged[(k, attempt)] = frames
            cfg.frames_fn(k, attempt, frames)
            cfg.chunks.setdefault(k, {"from_s": 0.0, "to_s": 0.0, "tries": []})["tries"].append({"score": score})
            cfg.checked += 1
            return score
        return chk

    redo.frames_fn = em.frames_fn   # what the pipeline's __call__ does when live is given
    real = A.make_skip_check
    A.make_skip_check = make
    order = []

    def done(k, fs, fe, decode):
        order.append(k)
        em.done(k, fs, fe, decode)

    try:
        run(pipe, N, T.history_denoiser, redo=redo, live=make_live(done, em.frames_fn))
    finally:
        A.make_skip_check = real
    sent = [j for j, _ in stub.sent]
    check("2a every chunk sent once, in order (the last waits for a later one)", sent == list(range(7)), str(sent))
    check("2b chunk_done saw the back-up (chunk 4 twice)", order.count(4) == 2, str(order))
    tag = {j: int(fr.reshape(-1)[0]) for j, fr in stub.sent if j > 0}
    check("2c chunk 2 sent with its kept (clean) try 1", tag[2] == 21, str(tag))
    check("2d chunk 4 sent with its back-up pass (try 1), not its first", tag[4] == 41, str(tag))
    check("2e chunk 5 sent with its clean try after the back-up (try 3); the last chunk (7) is held back",
          tag[5] == 53 and 7 not in tag, str(sorted(tag)))
    check("2f chunk 0 decoded (25 frames, never checked)", stub.sent[0][1].shape[0] == 25, str(stub.sent[0][1].shape))
    check("2g other chunks: try 0", all(tag[j] == j * 10 for j in (1, 3, 6)), str(tag))


def test_director():
    lib = D.json.loads(D.LIB_PATH.read_text())
    d = D.Director(lib, seed=3)
    for k in range(3):
        d.assign(k)
    # run until a mannerism starts, then send a prompt in its first chunk
    k = 3
    while d.assign(k).kind != "mannerism":
        k += 1
    m_start, m_len = k, d.cur.planned
    item = d.add_user("She waves at the camera", 3)
    pred = d.waits()[0]["start_s"]
    k += 1
    while d.assign(k).kind != "user":
        k += 1
    check("3a a prompt waits for the mannerism to end plus one calm chunk",
          k == m_start + m_len + 1 and d.plan[k - 1].kind == "calm", f"mannerism {m_start}+{m_len}, prompt at {k}")
    check("3b its predicted start time was right", abs(D.chunk_start_s(k) - pred) < 1e-6, f"{pred} vs {D.chunk_start_s(k)}")
    run3 = [d.assign(j) for j in range(k, k + 3)]
    check("3c 3 s runs 3 chunks, labelled with the prompt", all(e.kind == "user" and e.user_id == item.id for e in run3)
          and d.assign(k + 3).kind == "calm")
    d.add_user("She stretches", 10)
    d.add_user("She waves again", 1, full=True)
    j = k + 4
    while d.assign(j).kind != "user":
        j += 1
    check("3d two calm chunks after his prompt before the next", j == k + 3 + 2, f"next prompt at {j}")
    n10 = sum(1 for e in (d.assign(x) for x in range(j, j + 8)) if e.kind == "user")
    check("3e 10 s runs 8 chunks", n10 == 8 and d.assign(j + 8).kind == "calm")
    x = j + 9
    while d.assign(x).kind != "user":
        x += 1
    e = d.assign(x)
    check("3f prompts keep their order; a full prompt is used as it is",
          e.action == "She waves again." and e.prompt == "She waves again." and d.assign(x + 1).kind == "calm")
    check("3g answers never change", d.assign(5) is d.plan[5])
    try:
        d.assign(len(d.plan) + 1)
        ok = False
    except ValueError:
        ok = True
    check("3h chunks must be asked for in order", ok)
    d2 = D.Director(lib, seed=11)
    keys = [d2.assign(i) for i in range(2000)]
    blocks = [e.key for i, e in enumerate(keys) if e.kind == "mannerism" and (i == 0 or keys[i - 1].key != e.key)]
    check("3i idle uses only the kept mannerisms (no twirl)", set(blocks) == set(lib["idle_sets"]["LOOP"]), str(set(blocks)))
    check("3j never the same mannerism twice in a row", all(a != b for a, b in zip(blocks, blocks[1:])))
    gaps, run_len = [], 0
    first_m = next(i for i, e in enumerate(keys) if e.kind == "mannerism")
    for e in keys[first_m:]:
        if e.kind == "calm":
            run_len += 1
        elif run_len:
            gaps.append(run_len)
            run_len = 0
    check("3k calm gaps of 3-5 chunks between mannerisms", set(gaps) <= {3, 4, 5}, str(sorted(set(gaps))))
    check("3l durations: 1/3/5/10/15/20 s -> 1/3/4/8/12/16 chunks",
          D.DURATION_CHUNKS == {1: 1, 3: 3, 5: 4, 10: 8, 15: 12, 20: 16})
    t = D.clean_text("  hi\x00 there\n\n" + "x" * 900)
    check("3m prompt text: one line, no control characters, capped, ends in a full stop",
          "\x00" not in t and "\n" not in t and len(t) <= 601 and t.endswith(".") and t.startswith("hi there"))
    for bad in [("", 3), ("ok", 4)]:
        try:
            D.Director(lib).add_user(*bad)
            ok = False
        except ValueError:
            ok = True
        check(f"3n refuses {bad!r}", ok)


def test_proto():
    payload = b"".join([b"\xff\xd8a", b"\xff\xd8bb"])
    buf = io.BytesIO(P.pack({"t": "chunk", "sizes": [3, 4]}, payload) + P.pack({"t": "ping"}))
    h, p = P.recv(buf)
    h2, p2 = P.recv(buf)
    check("4a round trip", h["t"] == "chunk" and p == payload and h2["t"] == "ping" and p2 == b"")
    check("4b frames split back", P.split_jpegs(h, p) == [b"\xff\xd8a", b"\xff\xd8bb"])
    bad = io.BytesIO(b"\x7f\xff\xff\xff")
    try:
        P.recv(bad)
        ok = False
    except ValueError:
        ok = True
    check("4c a huge header is refused", ok)
    try:
        P.recv(io.BytesIO(P.pack({"t": "x"}, b"abc")[:-1]))
        ok = False
    except EOFError:
        ok = True
    check("4d a cut message is an EOF", ok)


def fake_args(*extra):
    import tempfile
    d = tempfile.mkdtemp(prefix="livetest_")
    a = L.build_parser().parse_args(["--fake", "--port", "0", "--log-dir", d,
                                     "--image", str(ROOT / "inputs/mobile_low2_448x832.png"), *extra])
    a.chunks = L.session_chunks(a.session_minutes)
    return a


def test_stops():
    """5. The money-safety paths (review findings 1-5): every way out switches the pod off unless asked not to."""
    import time
    L.Bench._watchdog = lambda self: None          # drive the watchdog's passes by hand
    calls = []
    real_stop, real_exit = L.stop_pod, L.os._exit
    L.stop_pod = lambda a: calls.append("stop") or True
    exits = []
    L.os._exit = lambda code: exits.append(code)
    try:
        b = L.Bench(fake_args())
        b.request_stop("restart button", pod=False, restart=True)
        b.request_stop("Stop button", pod=True)
        check("5a a pod stop overrides a pending restart", b.stop_pod_wanted and not b.restart, b.stop_reason)
        b.request_stop("restart button", pod=False, restart=True)
        check("5b a restart does not undo a pending pod stop", b.stop_pod_wanted and not b.restart)
        b.new_session(2, 421)
        check("5c a pending pod stop survives a new session", b.stop_pod_wanted and b.stop_reason == "Stop button")

        b = L.Bench(fake_args("--link-stop-s", "10"))
        now = time.time()
        b.live_since, b.last_prompt, b.link.last_seen = now - 60, now - 5, now - 11
        b.link.conn = object()                     # "connected", but silent for 11 s (a frozen relay)
        b._watch_once(now)
        check("5d silence stops it even while the socket looks connected", b.stop_pod_wanted, b.stop_reason)
        b.link.conn = None

        b = L.Bench(fake_args("--idle-stop-s", "300"))
        b.live_since, b.last_prompt, b.link.last_seen = now - 400, now - 301, now
        b._watch_once(now)
        check("5e no prompt for 5 min stops it", b.stop_pod_wanted and "no prompt" in b.stop_reason)

        b = L.Bench(fake_args("--load-deadline-s", "900"))
        b.started = now - 901
        b._watch_once(now)
        check("5f not live 15 min after start stops it", b.stop_pod_wanted and "not live" in b.stop_reason)

        b = L.Bench(fake_args())
        b.live_since = now - 10
        b.on_message({"t": "stop", "restart": True})
        b.stop_at = now - 121
        calls.clear()
        b._watch_once(now)
        check("5g a restart gets 300 s (a new session may be setting up): nothing at 121 s", calls == [] and not exits)
        b.stop_at = now - 301                      # the generator never acted on the restart
        b._watch_once(now)
        check("5g2 ... and the watchdog switches off at 300 s", calls == ["stop"] and exits == [3], f"{calls} {exits}")
        b = L.Bench(fake_args())
        b.live_since = now - 10
        b.request_stop("Stop button", pod=True)
        b.stop_at = now - 121
        calls.clear()
        exits.clear()
        b._watch_once(now)
        check("5g3 a pod stop the generator never acts on: off at 120 s", calls == ["stop"] and exits == [3])

        b = L.Bench(fake_args())
        b.on_message({"t": "stop", "restart": True})
        check("5h Restart while still loading is ignored (it would trip the deadline)", b.stop_reason is None)

        b = L.Bench(fake_args())
        for _ in range(250):
            b.link.outq.put_nowait(({"t": "x"}, b"")) if not b.link.outq.full() else None
        t0 = time.time()
        b.request_stop("Stop button", pod=True)
        b.finish()
        check("5i stop path doesn't block on a full send queue", time.time() - t0 < 3, f"{time.time() - t0:.1f} s")

        # main(): a crash, a stop during the load, and "Stop, keep the pod on"
        def run_main(load=None, run=None):
            calls.clear()
            sys.argv = ["live_af.py", "--fake", "--port", "0", "--log-dir", str(fake_args().log_dir),
                        "--image", str(ROOT / "inputs/mobile_low2_448x832.png")]
            orig = (L.FakeGen.load, L.FakeGen.run_session)
            if load:
                L.FakeGen.load = load
            if run:
                L.FakeGen.run_session = run
            try:
                return L.main(), None
            except Exception as exc:  # noqa: BLE001
                return None, exc
            finally:
                L.FakeGen.load, L.FakeGen.run_session = orig

        def crash(self, n, seed):
            raise RuntimeError("CUDA out of memory (test)")
        rc, exc = run_main(run=crash)
        check("5j a crash switches the pod off (and still raises)", calls == ["stop"] and isinstance(exc, RuntimeError),
              f"{calls} {exc!r}")

        def stop_in_load(self):
            self.bench.request_stop("Stop button", pod=True)
        ran = []
        rc, exc = run_main(load=stop_in_load, run=lambda self, n, seed: ran.append(n) or "x")
        check("5k Stop during the load: no session runs, the pod is switched off", rc == 0 and not ran
              and calls == ["stop"], f"{rc} {ran} {calls}")

        def keep_on(self, n, seed):
            self.bench.request_stop("Stop button", pod=False)
            return "Stop button"
        rc, exc = run_main(run=keep_on)
        check("5l Stop with 'keep the pod on': exit 10 (live_run.sh leaves the pod on), no stop", rc == 10
              and calls == [], f"{rc} {calls} {exc!r}")
    finally:
        L.stop_pod, L.os._exit = real_stop, real_exit


def test_offload():
    """6. --gemma-offload: the text encoder is on the GPU only while it encodes, and back in CPU memory after
    (also when encoding fails)."""
    from types import SimpleNamespace
    class TE:      # stands in for the text encoder: only where it is matters
        where = "cpu"

        def to(self, device):
            self.where = device
            return self
    te = TE()
    seen = []

    def fake_encode(prompts, ledger):
        seen.append(te.where)
        if prompts[0] == "boom":
            raise RuntimeError("encode failed (test)")
        return [SimpleNamespace(video_encoding=1, audio_encoding=2)]

    gen = L.RealGen(fake_args("--gemma-offload"), None)
    gen.gpu, gen.torch, gen.encode_prompts = "meta", torch, fake_encode
    gen.pipe = SimpleNamespace(model_ledger=SimpleNamespace(text_encoder=lambda: te))
    gen.encode("hello")
    check("6a encodes on the GPU, then back to CPU memory", seen == ["meta"] and te.where == "cpu",
          f"{seen} {te.where}")
    gen.encode("hello")
    check("6b a cached prompt doesn't move it", seen == ["meta"])
    try:
        gen.encode("boom")
    except RuntimeError:
        pass
    check("6c back in CPU memory after a failed encode", te.where == "cpu")
    gen2 = L.RealGen(fake_args(), None)
    seen.clear()
    gen2.gpu, gen2.torch, gen2.encode_prompts = "meta", torch, fake_encode
    gen2.pipe = gen.pipe
    gen2.encode("x")
    check("6d without the option nothing moves", seen == ["cpu"] and te.where == "cpu")


def main():
    random.seed(0)
    test_hook()
    test_emitter_with_redo()
    test_director()
    test_proto()
    test_stops()
    test_offload()
    print("ALL PASS" if failures == 0 else f"{failures} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
