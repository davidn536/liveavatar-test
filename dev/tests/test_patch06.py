"""CPU test of patch 06_live_voice: AvatarForever's real chunk loop, on a tiny 64x64 latent with a fake denoiser.

  1. audio_ranges is called once, with the ranges scripts/live_voice.py computes for the same length.
  2. Tokens handed to a chunk as it starts are what the model sees for that chunk (its own slice), and what later
     chunks see in their history; chunks before it never see them.
  3. They survive a redo (same chunk again) and a back-up (the chunk before, then this one again), and a chunk
     remade by a back-up never gets them by mistake.
  4. Unused (no audio hooks, or hooks that return None), the loop's output is unchanged.
Run: localcheck/afcpu/bin/python -I -W ignore dev/tests/test_patch06.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dev/tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import torch  # noqa: E402
import ltx_pipelines.a2vid_distilled as A  # noqa: E402
import test_redo_skips as T  # noqa: E402
import live_voice as LV  # noqa: E402

failures = 0
N = 225          # 8 chunks
WIDTH = 128      # audio tokens: 8 channels x 16 mel bins


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += not ok


def run(pipe, live, builder_for_chunk, redo=None, seed=0):
    from ltx_core.components.diffusion_steps import EulerDiffusionStep
    from ltx_core.components.noisers import GaussianNoiser
    from ltx_core.types import AudioLatentShape, VideoPixelShape
    shape = VideoPixelShape(batch=1, frames=N, height=64, width=64, fps=T.FPS)
    audio_shape = AudioLatentShape.from_duration(batch=1, duration=N / T.FPS, channels=8, mel_bins=16)
    total = pipe._total_video_latent_frames(shape)
    out = pipe._denoise_video_only_ar(
        output_shape=shape, conditionings=[], noiser=GaussianNoiser(generator=torch.Generator().manual_seed(seed)),
        sigmas=T.SIGMAS, stepper=EulerDiffusionStep(), denoise_fn_builder=None,
        denoise_fn_builder_for_chunk=builder_for_chunk, total_video_latent_frames=total,
        ar_video_chunk_size=4, ar_history_chunk_count=1, ar_sink_first_chunk=True, ar_relative_positions=True,
        ar_history_feature_cache=False, ar_first_frame_prefix_condition=False,
        ar_first_frame_condition_position="prepend", ar_rope_max_temporal_index=None, dtype=torch.float32,
        initial_audio_latent=torch.zeros(1, 8, audio_shape.frames, 16), noise_scale=float(T.SIGMAS[0]),
        redo_skips=redo, live=live)
    return T.tokens(out.latent)


class Recorder:
    """A fake denoiser that notes, for every call, which chunk pass it belongs to and the audio tokens it was given."""

    def __init__(self):
        self.cur, self.passes, self.calls = None, [], []

    def builder_for_chunk(self, k, fs, fe):
        self.passes.append(k)
        self.cur = (k, len(self.passes) - 1)

        def fn(video_state, audio_state, sigmas, step_idx, **_):
            self.calls.append((self.cur, step_idx, audio_state.latent.clone()))
            lat = video_state.latent
            return lat * 0.5 + 0.2 * lat.mean(dim=1, keepdim=True), torch.zeros_like(audio_state.latent)
        return fn


def make_live(audio_ranges=None, audio_for_chunk=None):
    live = A.LiveHooks(context_for_chunk=lambda k: (None, None), chunk_done=lambda *a: None,
                       audio_ranges=audio_ranges, audio_for_chunk=audio_for_chunk)
    live.decoder_factory, live.tiling_config, live.seed = T.FakeDecoder, None, 0
    return live


def main():
    pipe = T.make_pipeline()
    ranges_got = []
    handed = {}          # chunk -> how many times audio_for_chunk was asked for it
    VOICED = {3: 4.0, 5: 6.0}

    def audio_for_chunk(k, a, b):
        handed[k] = handed.get(k, 0) + 1
        if k in VOICED and handed[k] == 1:          # like live_voice.Timeline: hand each chunk its tokens once
            return torch.full((b - a, WIDTH), VOICED[k])
        return None

    # scripted skip check: chunk 3 fails once then is clean; chunk 5 fails all 3 tries -> back-up (4, then 5 again)
    scores = {3: [7.0, 0.0], 5: [9.0, 8.0, 7.5, 0.0]}
    redo = T.redo_cfg(tries=3)
    redo.backup = True

    def make(cfg, video_tools, prefix):
        def chk(video_state, k, fs, fe, attempt):
            s = scores.get(k, [0.0])
            return s[min(attempt, len(s) - 1)]
        return chk

    rec = Recorder()
    real = A.make_skip_check
    A.make_skip_check = make
    try:
        run(pipe, make_live(ranges_got.append, audio_for_chunk), rec.builder_for_chunk, redo=redo)
    finally:
        A.make_skip_check = real

    ours = LV.chunk_audio_ranges(N)
    check("1 audio_ranges called once, matching live_voice", len(ranges_got) == 1 and ranges_got[0] == ours,
          f"{ranges_got[0] if ranges_got else None} vs {ours}")
    ranges = ours
    check("1b passes: 3 redone, back-up 4 then 5 again", rec.passes == [0, 1, 2, 3, 4, 5, 4, 5, 6, 7],
          str(rec.passes))

    def seen(k, which_pass=None):
        """The audio tokens each call of chunk k's passes saw, split as (sink chunk 0, history k-1, own k)."""
        out = []
        for (kk, p), step, lat in rec.calls:
            if kk != k or (which_pass is not None and p != which_pass):
                continue
            a0, a1 = ranges[0]
            parts = {0: lat[0, : a1 - a0]}
            off = a1 - a0
            if k - 1 > 0:
                h = ranges[k - 1][1] - ranges[k - 1][0]
                parts[k - 1] = lat[0, off: off + h]
                off += h
            parts[k] = lat[0, off:]
            out.append(parts)
        return out

    def all_eq(parts_list, key, value):
        return bool(parts_list) and all(torch.all(p[key] == value).item() for p in parts_list)

    # chunk 3: its own tokens are the voice on every call of every try (first try + redo)
    s3 = seen(3)
    check("2a chunk 3 sees its voice on every step of both tries", len(s3) == 8 and all_eq(s3, 3, 4.0), f"{len(s3)} calls")
    check("2b chunk 3's history (chunk 2) is silent", all_eq(s3, 2, 0.0))
    s2 = seen(2)
    check("2c chunk 2 (made before) never sees it", all(torch.all(p[2] == 0).item() for p in s2))
    # chunk 4, first pass and back-up pass: own silent, history (chunk 3) voiced
    p4 = [p for (k, p) in [c[0] for c in rec.calls] if k == 4]
    first4, back4 = min(p4), max(p4)
    check("2d chunk 4 sees chunk 3's voice in its history", all_eq(seen(4, first4), 3, 4.0))
    check("2e chunk 4's own tokens stay silent", all_eq(seen(4, first4), 4, 0.0))
    check("3a back-up pass of chunk 4: history still voiced, own still silent",
          back4 != first4 and all_eq(seen(4, back4), 3, 4.0) and all_eq(seen(4, back4), 4, 0.0))
    p5 = sorted({p for (k, p) in [c[0] for c in rec.calls] if k == 5})
    check("3b chunk 5 sees its voice on all tries, before and after the back-up (asked twice, handed once)",
          len(p5) == 2 and all(all_eq(seen(5, p), 5, 6.0) for p in p5) and handed[5] == 2, f"passes {p5}, asked {handed[5]}")
    check("3c chunk 6's history (chunk 5) is voiced", all_eq(seen(6), 5, 6.0))
    check("3d the sink (chunk 0) stays silent throughout", all(all_eq(seen(k), 0, 0.0) for k in range(1, 8)))

    # 4. unused: same output with no audio hooks, with hooks that hand nothing, and with no live hooks' audio at all
    def plain_builder():
        r = Recorder()
        return r.builder_for_chunk
    out_none = run(pipe, make_live(), plain_builder(), seed=1)
    out_null = run(pipe, make_live(lambda r: None, lambda k, a, b: None), plain_builder(), seed=1)
    check("4a hooks that hand nothing: output identical", torch.equal(out_none, out_null))
    try:
        run(pipe, make_live(None, lambda k, a, b: torch.zeros(3, WIDTH)), plain_builder(), seed=1)
        check("4b wrong-size tokens refused", False)
    except ValueError as exc:
        check("4b wrong-size tokens refused", "audio tokens" in str(exc), str(exc)[:100])

    print("ALL PASS" if failures == 0 else f"{failures} FAILED", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
