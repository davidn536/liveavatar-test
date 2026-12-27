"""CPU test of the redo-skips change (patch 03) in dev/avatarforever. No model weights: AvatarForever's real chunk
loop runs on a tiny 64x64 latent with a fake denoiser and, where a picture is needed, a fake decoder.

  1. With the redo on but every check clean, the output is identical to the redo off, and chunk 0 is never checked.
  2. Scripted check scores: a chunk that fails twice and then passes is redone twice and keeps its clean try; a
     chunk that fails three times keeps its best try; the chunks before a redo are untouched; each try starts from
     different noise; two identical runs give identical output; with 1 try nothing is redone.
  3. The real skip check (make_skip_check) on a fake decoder: a jump inside a chunk, at its first frame, and in the
     context before it are timed right, and only the chunk's own frames count.
  4. End to end through _denoise_video_only_ar: a fake denoiser draws a jump into chunk 2 on its first try only; the
     redo replaces it, the decoder is built once, and the report says so.
  5. The skip rule on real frames matches scripts/mask_skips.py (cv2) on s8_r4_rehearsal.
  6. inference.py parses --redo-skips.
  7. Back-up (--redo-skips-backup).
  8. Missed words (patch 04, --redo-mouth-cmd): the mouth check through a fake helper process; a helper that
     crashes or never starts turns the mouth check off and the skip check goes on.
Run: localcheck/afcpu/bin/python -I dev/tests/test_redo_skips.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dev/avatarforever"))  # for inference.py

import torch
import ltx_pipelines.a2vid_distilled as A
from ltx_core.components.diffusion_steps import EulerDiffusionStep
from ltx_core.components.noisers import GaussianNoiser
from ltx_core.types import AudioLatentShape, VideoPixelShape
from ltx_pipelines.utils.helpers import noise_video_state
from ltx_pipelines.utils.types import PipelineComponents

FPS = 25.0
SIGMAS = torch.tensor([1.0, 0.98125, 0.909375, 0.421875, 0.0])
TPF = 4  # tokens per latent frame at 64x64 (2x2)
failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += not ok


def make_pipeline():
    pipe = object.__new__(A.A2VidDistilledPipeline)
    pipe.device = torch.device("cpu")
    pipe.dtype = torch.float32
    pipe.pipeline_components = PipelineComponents(dtype=torch.float32, device=pipe.device)
    return pipe


def tokens(latent):
    b, c, f, h, w = latent.shape
    return latent.permute(0, 2, 3, 4, 1).reshape(b, f * h * w, c)  # the patchifier's (f h w) order, patch size 1


def run_loop(pipe, num_frames, builder, redo=None, seed=0):
    shape = VideoPixelShape(batch=1, frames=num_frames, height=64, width=64, fps=FPS)
    audio_shape = AudioLatentShape.from_duration(batch=1, duration=num_frames / FPS, channels=8, mel_bins=16)
    total = pipe._total_video_latent_frames(shape)
    out = pipe._denoise_video_only_ar(
        output_shape=shape, conditionings=[], noiser=GaussianNoiser(generator=torch.Generator().manual_seed(seed)),
        sigmas=SIGMAS, stepper=EulerDiffusionStep(), denoise_fn_builder=builder, total_video_latent_frames=total,
        ar_video_chunk_size=4, ar_history_chunk_count=1, ar_sink_first_chunk=True, ar_relative_positions=True,
        ar_history_feature_cache=False, ar_first_frame_prefix_condition=False,
        ar_first_frame_condition_position="prepend", ar_rope_max_temporal_index=None, dtype=torch.float32,
        initial_audio_latent=torch.zeros(1, 8, audio_shape.frames, 16), noise_scale=float(SIGMAS[0]),
        redo_skips=redo,
    )
    return total, tokens(out.latent)


def half_denoiser():
    """x0 = half the current latent, so the result depends on the starting noise."""
    def fn(video_state, audio_state, sigmas, step_idx, **_):
        return video_state.latent * 0.5, torch.zeros_like(audio_state.latent)
    return fn


def history_denoiser():
    """x0 = half the latent plus a little of the mean over every token in view (history included), so a chunk's
    result also depends on the chunks before it."""
    def fn(video_state, audio_state, sigmas, step_idx, **_):
        lat = video_state.latent
        return lat * 0.5 + 0.2 * lat.mean(dim=1, keepdim=True), torch.zeros_like(audio_state.latent)
    return fn


class FakeDecoder(torch.nn.Module):
    """Latent [B, C, n, h, w] -> frames [B, 3, 1 + 8(n-1), 32h, 32w]: each latent frame becomes one flat grey level
    (tanh of its channel-0 mean), 1 frame for the first latent frame and 8 for each after it."""
    def forward(self, latent, timestep=None, generator=None):
        v = torch.tanh(latent[:, 0].mean(dim=(2, 3)))  # [B, n]
        reps = torch.tensor([1] + [8] * (v.shape[1] - 1))
        v = torch.repeat_interleave(v, reps, dim=1)  # [B, F]
        h, w = latent.shape[3] * 32, latent.shape[4] * 32
        return v[:, None, :, None, None].expand(-1, 3, -1, h, w).contiguous()


def redo_cfg(tries=3, factory=None):
    return A.RedoSkips(decoder_factory=factory or FakeDecoder, tiling_config=None, fps=FPS, seed=420, max_tries=tries)


def scripted(scores, calls, snaps):
    def make(cfg, video_tools, prefix):
        def chk(video_state, chunk_idx, fs, fe, attempt):
            calls.append((chunk_idx, attempt))
            snaps[(chunk_idx, attempt)] = video_state.latent[:, prefix + fs * TPF: prefix + fe * TPF].clone()
            s = scores.get(chunk_idx, [0.0])
            score = s[min(attempt, len(s) - 1)]
            # record like the real check, so cfg.report() works
            cfg.chunks.setdefault(chunk_idx, {"from_s": 0.0, "to_s": 0.0, "tries": []})["tries"].append(
                {"score": score, "jumps": []})
            cfg.checked += 1
            return score
        return chk
    return make


def main():
    pipe = make_pipeline()
    real_make = A.make_skip_check
    N = 225  # 9 s: 29 latent frames, 8 chunks

    # 1. clean checks change nothing
    total, off = run_loop(pipe, N, half_denoiser)
    calls, snaps = [], {}
    A.make_skip_check = scripted({}, calls, snaps)
    _, on_clean = run_loop(pipe, N, half_denoiser, redo=redo_cfg())
    chunks = -(-total // 4)
    check("1 clean checks: output identical to redo off", torch.equal(off, on_clean))
    check("1 chunk 0 never checked, every other chunk once", [c for c, _ in calls] == list(range(1, chunks)), str(calls))

    # 2. scripted failures
    scores = {2: [9.0, 7.0, 0.0], 3: [8.0, 12.0, 9.0]}
    calls, snaps = [], {}
    A.make_skip_check = scripted(scores, calls, snaps)
    _, on = run_loop(pipe, N, half_denoiser, redo=redo_cfg())
    expect = [(1, 0), (2, 0), (2, 1), (2, 2), (3, 0), (3, 1), (3, 2)] + [(c, 0) for c in range(4, chunks)]
    check("2 tries: chunk 2 three (clean on the third), chunk 3 three, the rest one", calls == expect, str(calls))
    # latent is [B, tokens, C]; latent frames 0-7 are chunks 0-1
    check("2 chunks before the first redo untouched", torch.equal(on[:, : 8 * TPF], off[:, : 8 * TPF]))
    check("2 each redo starts from different noise", not torch.equal(snaps[(2, 0)], snaps[(2, 1)])
          and not torch.equal(snaps[(2, 1)], snaps[(2, 2)]))
    check("2 chunk 2 keeps its clean try", torch.equal(on[:, 8 * TPF: 12 * TPF], snaps[(2, 2)]))
    check("2 chunk 3 keeps its best try (try 1 of 3, score 8)", torch.equal(on[:, 12 * TPF: 16 * TPF], snaps[(3, 0)]))
    calls2, snaps2 = [], {}
    A.make_skip_check = scripted(scores, calls2, snaps2)
    _, on_again = run_loop(pipe, N, half_denoiser, redo=redo_cfg())
    check("2 same run twice, same output", torch.equal(on, on_again))
    calls3, snaps3 = [], {}
    A.make_skip_check = scripted(scores, calls3, snaps3)
    _, one_try = run_loop(pipe, N, half_denoiser, redo=redo_cfg(tries=1))
    check("2 with 1 try: checked once each, nothing redone, output as redo off",
          [a for _, a in calls3] == [0] * (chunks - 1) and torch.equal(one_try, off))
    # 2b. a run-wide budget of 1 redo: chunk 2 gets one redo, chunk 3 none
    calls4, snaps4 = [], {}
    A.make_skip_check = scripted(scores, calls4, snaps4)
    cfg_b = redo_cfg()
    cfg_b.budget = 1
    run_loop(pipe, N, half_denoiser, redo=cfg_b)
    check("2b budget 1: one redo in the whole run", calls4 == [(1, 0), (2, 0), (2, 1), (3, 0)] + [(c, 0) for c in range(4, chunks)],
          str(calls4))

    # 2c. a check that raises: the run finishes, checks stop after the failure
    calls5 = []

    def raising(cfg, video_tools, prefix):
        def chk(video_state, chunk_idx, fs, fe, attempt):
            calls5.append(chunk_idx)
            if chunk_idx == 3:
                raise RuntimeError("simulated out of memory in the check")
            return 0.0
        return chk

    A.make_skip_check = raising
    try:
        _, out_raise = run_loop(pipe, N, half_denoiser, redo=redo_cfg())
        ok = calls5 == [1, 2, 3] and torch.equal(out_raise, off)
    except Exception as e:  # noqa: BLE001
        ok = False
        calls5.append(repr(e))
    check("2c failing check: run finishes, checks off afterwards, output as redo off", ok, str(calls5))
    A.make_skip_check = real_make

    # 3. the real check on a fake decoder: latent values per latent frame, jumps where they change
    shape = VideoPixelShape(batch=1, frames=N, height=64, width=64, fps=FPS)
    state, tools = noise_video_state(output_shape=shape, noiser=GaussianNoiser(generator=torch.Generator().manual_seed(0)),
                                     conditionings=[], components=pipe.pipeline_components, dtype=torch.float32,
                                     device=pipe.device)

    def state_with(levels):
        lat = torch.zeros_like(state.latent)
        for frame, value in levels.items():
            lat[:, frame * TPF:(frame + 1) * TPF] = value
        return A.replace(state, latent=lat)

    cfg = redo_cfg()
    chk = A.make_skip_check(cfg, tools, state.conditioning_prefix_token_count)
    # chunk 2 = latent frames 8-11 = output frames 57-88 (2.28-3.52 s); latent frame 10 starts at frame 73 (2.92 s)
    s1 = chk(state_with({10: 3.0}), 2, 8, 12, 0)
    j1 = [j["at_s"] for j in cfg.chunks[2]["tries"][0]["jumps"]]
    check("3 jump inside the chunk: found at 2.92 s (in) and 3.24 s (out)", s1 > 0 and j1 == [2.92, 3.24], str(j1))
    s2 = chk(state_with({8: 3.0}), 2, 8, 12, 1)
    j2 = [j["at_s"] for j in cfg.chunks[2]["tries"][1]["jumps"]]
    check("3 jump at the chunk's first frame: found at 2.28 s", s2 > 0 and j2 == [2.28, 2.6], str(j2))
    s3 = chk(state_with({6: 3.0}), 2, 8, 12, 2)
    check("3 jump in the context before the chunk only: not counted", s3 == 0, str(cfg.chunks[2]["tries"][2]))
    s4 = chk(state_with({}), 1, 4, 8, 0)
    check("3 flat chunk: clean", s4 == 0)
    check("3 chunk times", cfg.chunks[2]["from_s"] == 2.28 and cfg.chunks[2]["to_s"] == 3.56, str(cfg.chunks[2]))

    # 4. end to end: a jump drawn into chunk 2 on its first try only
    count = {"calls": 0, "builds": 0}

    def jump_once_builder():
        state_ = {"n": 0}

        def fn(video_state, audio_state, sigmas, step_idx, **_):
            x0 = torch.zeros_like(video_state.latent)
            state_["n"] += 1
            if fn.chunk == 2 and state_["n"] <= 4:  # the 4 steps of the first try
                x0[:, -8:-4] = 3.0  # latent frame 10 = third of the chunk's four (the chunk's tokens come last)
            return x0, torch.zeros_like(audio_state.latent)
        return fn

    chunk_counter = {"i": -1}

    def builder():
        chunk_counter["i"] += 1
        fn = jump_once_builder()
        fn.chunk = chunk_counter["i"]
        return fn

    def factory():
        count["builds"] += 1
        return FakeDecoder()

    cfg = redo_cfg(factory=factory)
    _, out = run_loop(pipe, N, builder, redo=cfg)
    rep = cfg.report()
    check("4 decoder built once", count["builds"] == 1, str(count))
    check("4 report: chunk 2 had a skip, redone once, none left",
          rep["chunks_with_a_skip_on_first_try"] == 1 and rep["redo_tries"] == 1 and rep["chunks_still_with_a_skip"] == 0
          and rep["chunks"][0]["chunk"] == 2 and rep["chunks"][0]["kept_try"] == 1
          and [j["at_s"] for j in rep["chunks"][0]["tries"][0]["jumps"]] == [2.92, 3.24], str(rep))
    per_frame = out.reshape(1, -1, TPF, out.shape[-1]).abs().amax(dim=(0, 2, 3))
    check("4 final video has no jump left (every latent frame 0, to rounding)", float(per_frame.max()) < 1e-5,
          f"largest {float(per_frame.max()):.1e}")
    check("4 chunks checked", rep["chunks_checked"] == chunks - 1 and rep["checks"] == chunks, str(rep["checks"]))

    # 5. the rule on real frames vs mask_skips.py (cv2) on s8_r4_rehearsal
    r4 = ROOT / "runs/s8_r4_rehearsal/video.mp4"
    if not r4.exists():  # run videos stay on the OptiPlex (not in git): skip, don't fail, on a fresh clone
        print("5 SKIPPED: needs runs/s8_r4_rehearsal/video.mp4, which is kept only on the OptiPlex", flush=True)
    else:
        import av  # (this venv has no cv2; both decode the same H.264 stream)
        grays = []
        with av.open(str(r4)) as container:
            for frame in container.decode(video=0):
                grays.append(A.frames_to_small_gray(torch.from_numpy(frame.to_ndarray(format="rgb24")[None])))
        gray = torch.cat(grays)
        found = [round(i / FPS, 2) for i, _, _ in A.skip_jumps(gray, 2, 6.0, 3.0)]
        import json
        masked = json.loads((ROOT / "runs/s8_r4_rehearsal/masked_skips.json").read_text())
        want = [t for fz in masked["freezes"] for t in fz["skips_at_s"]]
        check("5 same skips as mask_skips.py on r4", found == want, f"torch {found} / cv2 {want}")

    # 6. command line
    from inference import build_arg_parser
    a = build_arg_parser().parse_args(["--audio-path", "x.wav", "--distilled-checkpoint-path", "c", "--gemma-root", "g", "--redo-skips", "3"])
    b = build_arg_parser().parse_args(["--audio-path", "x.wav", "--distilled-checkpoint-path", "c", "--gemma-root", "g"])
    check("6 --redo-skips parses (3; default 1 = off)", a.redo_skips == 3 and b.redo_skips == 1
          and a.redo_skips_min_change == 6.0 and a.redo_skips_budget == 80)
    c = build_arg_parser().parse_args(["--audio-path", "x.wav", "--distilled-checkpoint-path", "c", "--gemma-root", "g",
                                       "--redo-skips", "3", "--redo-skips-backup"])
    check("6 --redo-skips-backup parses (off by default)", c.redo_skips_backup and not a.redo_skips_backup)

    # 7. back-up: when every try of chunk k fails, chunk k-1 is redone from fresh noise, then chunk k
    def backup_cfg(budget=None):
        cfg = redo_cfg()
        cfg.backup = True
        cfg.budget = budget
        return cfg

    _, off_h = run_loop(pipe, N, history_denoiser)

    def scripted_cfg_run(scores, cfg):
        calls7, snaps7 = [], {}
        A.make_skip_check = scripted(scores, calls7, snaps7)
        _, out7 = run_loop(pipe, N, history_denoiser, redo=cfg)
        A.make_skip_check = real_make
        return calls7, snaps7, out7

    cfg7 = backup_cfg()
    calls7, snaps7, out7 = scripted_cfg_run({3: [8.0, 9.0, 7.0, 0.0]}, cfg7)
    want7 = [(1, 0), (2, 0), (3, 0), (3, 1), (3, 2), (2, 1), (3, 3)] + [(c, 0) for c in range(4, chunks)]
    check("7 chunk 3 fails 3 tries: back up, chunk 2 again, chunk 3 again (clean)", calls7 == want7, str(calls7))
    check("7 chunks 0-1 untouched", torch.equal(out7[:, : 8 * TPF], off_h[:, : 8 * TPF]))
    check("7 chunk 3's first pass is what redo-off makes (same history, same noise)",
          torch.equal(snaps7[(3, 0)], off_h[:, 12 * TPF: 16 * TPF]))
    check("7 chunk 2 redone from different noise", not torch.equal(snaps7[(2, 0)], snaps7[(2, 1)]))
    check("7 chunk 3 after the back-up differs from its first pass (new history, its own starting noise)",
          not torch.equal(snaps7[(3, 0)], snaps7[(3, 3)]))
    check("7 output keeps the second pass of chunks 2 and 3",
          torch.equal(out7[:, 8 * TPF: 12 * TPF], snaps7[(2, 1)]) and torch.equal(out7[:, 12 * TPF: 16 * TPF], snaps7[(3, 3)]))
    # chunk 3's second pass starts from its own original starting noise: same as redo off with chunk 2's new history?
    # (not checked: the history differs). Its starting noise is restored, so a run with chunk 3 clean in pass 1 and
    # this run agree on chunk 3's start; covered by determinism below.
    rep7 = cfg7.report()
    row3 = next(r for r in rep7["chunks"] if r["chunk"] == 3)
    check("7 report: 1 back-up, kept try 3 for chunk 3, none left",
          rep7["backups"] == [{"chunk": 3, "backup_to": 2}] and row3["kept_try"] == 3
          and rep7["chunks_still_with_a_skip"] == 0 and rep7["redo_tries"] == 4, str({k: rep7[k] for k in ("backups", "redo_tries", "chunks_still_with_a_skip")}))
    _, _, out7b = scripted_cfg_run({3: [8.0, 9.0, 7.0, 0.0]}, backup_cfg())
    check("7 same run twice, same output", torch.equal(out7, out7b))

    calls8, _, out8 = scripted_cfg_run({1: [5.0, 5.0, 5.0]}, backup_cfg())
    check("7 chunk 1 never backs up into chunk 0", calls8 == [(1, 0), (1, 1), (1, 2)] + [(c, 0) for c in range(2, chunks)], str(calls8))

    cfg9 = backup_cfg()
    calls9, snaps9, out9 = scripted_cfg_run({3: [8.0, 9.0, 7.0, 6.0, 4.0, 5.0]}, cfg9)
    want9 = [(1, 0), (2, 0), (3, 0), (3, 1), (3, 2), (2, 1), (3, 3), (3, 4), (3, 5)] + [(c, 0) for c in range(4, chunks)]
    check("7 fails again after the back-up: no second back-up, best of the last pass kept", calls9 == want9, str(calls9))
    rep9 = cfg9.report()
    row9 = next(r for r in rep9["chunks"] if r["chunk"] == 3)
    check("7 report: kept try 4 (score 4), still 1", row9["kept_try"] == 4 and rep9["chunks_still_with_a_skip"] == 1
          and torch.equal(out9[:, 12 * TPF: 16 * TPF], snaps9[(3, 4)]), str(row9["kept_try"]))

    calls10, _, _ = scripted_cfg_run({3: [8.0, 9.0, 7.0, 0.0]}, backup_cfg(budget=2))
    check("7 budget 2 used by the redos: no back-up", calls10 == [(1, 0), (2, 0), (3, 0), (3, 1), (3, 2)] + [(c, 0) for c in range(4, chunks)], str(calls10))
    cfg10b = backup_cfg(budget=5)  # 2 redos leave 3 < max_tries + 1 = 4: no back-up
    calls10b, _, _ = scripted_cfg_run({3: [8.0, 9.0, 7.0, 0.0]}, cfg10b)
    check("7 budget 5: 3 left after the redos is too little for a back-up", calls10b == calls10, str(calls10b))
    cfg10c = backup_cfg(budget=6)  # 2 redos leave 4: back-up (costs 2)
    calls10c, _, _ = scripted_cfg_run({3: [8.0, 9.0, 7.0, 0.0]}, cfg10c)
    check("7 budget 6: back-up", calls10c == want7, str(calls10c))

    # 7b. a check that raises on a redo try (after a failed try): the report must not crash
    def raising_on_redo(cfg, video_tools, prefix):
        def chk(video_state, chunk_idx, fs, fe, attempt):
            if chunk_idx == 2 and attempt == 1:
                raise RuntimeError("simulated out of memory in the check")
            score = 9.0 if (chunk_idx == 2 and attempt == 0) else 0.0
            cfg.chunks.setdefault(chunk_idx, {"from_s": 0.0, "to_s": 0.0, "tries": []})["tries"].append(
                {"score": score, "jumps": []})
            cfg.checked += 1
            return score
        return chk

    A.make_skip_check = raising_on_redo
    cfg13 = backup_cfg()
    try:
        run_loop(pipe, N, history_denoiser, redo=cfg13)
        rep13 = cfg13.report()
        ok13 = rep13["chunks"][0]["chunk"] == 2 and rep13["chunks"][0]["kept_try"] == 0
    except Exception as e:  # noqa: BLE001
        ok13, rep13 = False, repr(e)
    A.make_skip_check = real_make
    check("7b check raises on a redo try: run and report finish", ok13, str(rep13)[:200])

    calls11, _, out11 = scripted_cfg_run({2: [9.0, 7.0, 0.0], 3: [8.0, 12.0, 9.0]}, redo_cfg())
    cfg12 = backup_cfg()
    _, _, out12 = scripted_cfg_run({}, cfg12)
    check("7 back-up on, all clean: output identical to redo off", torch.equal(out12, off_h) and cfg12.report()["backups"] == [])
    check("7 back-up off: as before (no back-up)", calls11 == expect, str(calls11))

    # 8. missed words (patch 04): the mouth check through a fake helper process (same protocol as mouth_check.py)
    fake = str(ROOT / "dev/tests/fake_mouth_helper.py")

    def zero_denoiser():
        def fn(video_state, audio_state, sigmas, step_idx, **_):
            return torch.zeros_like(video_state.latent), torch.zeros_like(audio_state.latent)
        return fn

    def mouth_cfg(mode, backup=False):
        cfg = redo_cfg()
        cfg.mouth_cmd = [sys.executable, "-I", fake, mode]
        cfg.backup = backup
        return cfg

    cfg8 = mouth_cfg("miss2once")
    chk8 = A.make_skip_check(cfg8, tools, state.conditioning_prefix_token_count)
    s8a = chk8(state_with({}), 2, 8, 12, 0)
    s8b = chk8(state_with({}), 2, 8, 12, 1)
    t8 = cfg8.chunks[2]["tries"]
    check("8 missed word on the first check: score 10 x 0.4 s, timed 2.40-2.80 s; clean on the redo",
          s8a == 4.0 and t8[0]["missed"] == [{"from_s": 2.4, "to_s": 2.8, "s": 0.4}] and s8b == 0.0
          and t8[1]["missed"] == [] and t8[0]["jumps"] == [], str(t8))
    cfg8.mouth.close()
    check("8 helper exits cleanly when closed", cfg8.mouth.proc.returncode == 0, str(cfg8.mouth.proc.returncode))

    _, zero_off = run_loop(pipe, N, zero_denoiser)
    calls8 = []
    cfg8 = mouth_cfg("miss2once")
    orig_make = A.make_skip_check

    def counting(cfg, video_tools, prefix):
        inner = orig_make(cfg, video_tools, prefix)

        def chk(video_state, chunk_idx, fs, fe, attempt):
            calls8.append((chunk_idx, attempt))
            return inner(video_state, chunk_idx, fs, fe, attempt)
        return chk

    A.make_skip_check = counting
    _, out8 = run_loop(pipe, N, zero_denoiser, redo=cfg8)
    rep8 = cfg8.report()
    cfg8.mouth.close()
    want8 = [(1, 0), (2, 0), (2, 1)] + [(c, 0) for c in range(3, chunks)]
    check("8 end to end: chunk 2 redone once for its missed word, nothing else", calls8 == want8, str(calls8))
    check("8 report: 1 missed word on the first try, none left, no skips; helper info kept",
          rep8["mouth"]["chunks_with_a_missed_word_on_first_try"] == 1
          and rep8["mouth"]["chunks_still_with_a_missed_word"] == 0
          and rep8["chunks_with_a_skip_on_first_try"] == 0 and rep8["chunks_still_with_a_skip"] == 0
          and rep8["mouth"]["helper"]["rule"] == {"fake": "miss2once"} and rep8["mouth"]["failed"] is None,
          str(rep8.get("mouth")))
    check("8 output matches the run without checks, to rounding (zero denoiser: every try ends at 0)",
          float((out8 - zero_off).abs().max()) < 1e-6, f"largest {float((out8 - zero_off).abs().max()):.1e}")

    calls8.clear()
    cfg8 = mouth_cfg("miss2always", backup=True)
    run_loop(pipe, N, zero_denoiser, redo=cfg8)
    rep8 = cfg8.report()
    cfg8.mouth.close()
    check("8 a missed word on every try: 3 tries, back-up to chunk 1, then chunk 2 again; still 1 left",
          calls8[:7] == [(1, 0), (2, 0), (2, 1), (2, 2), (1, 1), (2, 3), (2, 4)]
          and rep8["mouth"]["chunks_still_with_a_missed_word"] == 1 and len(rep8["backups"]) == 1,
          f"{calls8[:9]} {rep8.get('mouth')}")

    calls8.clear()
    cfg8 = mouth_cfg("quiet")
    _, out8 = run_loop(pipe, N, zero_denoiser, redo=cfg8)
    rep8 = cfg8.report()
    alive = cfg8.mouth is not None and cfg8.mouth.proc.poll() is None
    cfg8.mouth.close()
    check("8 helper needing no frames (one-line answers): every chunk checked once, mouth check still on",
          calls8 == [(c, 0) for c in range(1, chunks)] and alive and rep8["mouth"]["failed"] is None
          and rep8["mouth"]["chunks_with_a_missed_word_on_first_try"] == 0, str(rep8.get("mouth")))

    # the reviewer's race: two answer lines arriving in one write must both be read, without waiting for more
    import os as os_
    r_fd, w_fd = os_.pipe()
    h8 = object.__new__(A.MouthHelper)
    h8._fd, h8._buf, h8.timeout = r_fd, b"", 2.0
    h8.proc = type("P", (), {"poll": staticmethod(lambda: None)})()  # only asked for its exit code
    os_.write(w_fd, b'{"need": []}\n{"missed": [], "measured": 0}\n')
    import time as time_
    t8 = time_.monotonic()
    first8, second8 = h8._read(), h8._read()
    waited = time_.monotonic() - t8
    os_.close(w_fd)
    try:
        h8._read()
        eof_ok = False
    except RuntimeError:
        eof_ok = True
    except Exception:  # noqa: BLE001
        eof_ok = False
    os_.close(r_fd)
    check("8 two answer lines in one write: both read at once, then end of pipe is reported",
          first8 == {"need": []} and second8 == {"missed": [], "measured": 0} and waited < 0.5 and eof_ok,
          f"{first8} {second8} waited {waited:.2f} s")

    for mode in ("crash", "noready"):
        calls8.clear()
        cfg8 = mouth_cfg(mode)
        try:
            _, out8 = run_loop(pipe, N, zero_denoiser, redo=cfg8)
            rep8 = cfg8.report()
            ok8 = (rep8["mouth"]["failed"] is not None and cfg8.mouth is None and cfg8.mouth_cmd is None
                   and calls8 == [(c, 0) for c in range(1, chunks)] and torch.equal(out8, zero_off))
            info8 = str(rep8["mouth"])
        except Exception as e:  # noqa: BLE001
            ok8, info8 = False, repr(e)
        check(f"8 helper {mode}: mouth check off, skip check goes on for every chunk, run finishes", ok8, info8)
    A.make_skip_check = real_make

    import inference
    d = build_arg_parser().parse_args(["--audio-path", "x.wav", "--distilled-checkpoint-path", "c", "--gemma-root", "g",
                                       "--redo-skips", "3", "--redo-mouth-cmd", "py -I m.py serve"])
    check("8 --redo-mouth-cmd parses (off by default)", d.redo_mouth_cmd == "py -I m.py serve" and a.redo_mouth_cmd is None)
    for extra in (["--redo-mouth-cmd", "x"], ["--redo-skips-backup"]):
        old_argv = sys.argv
        sys.argv = ["inference.py", "--audio-path", "x.wav", "--distilled-checkpoint-path", "c", "--gemma-root", "g", *extra]
        try:
            inference.main()
            msg = "no error"
        except SystemExit as e:
            msg = str(e)
        finally:
            sys.argv = old_argv
        check(f"8 {extra[0]} without --redo-skips 2+: stops with a message", "need --redo-skips 2 or more" in msg, msg)

    print("ALL PASS" if failures == 0 else f"{failures} FAILED")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
