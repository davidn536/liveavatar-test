"""CPU test of the prompt-schedule change in dev/avatarforever (no model weights needed).

It runs AvatarForever's real chunk loop (A2VidDistilledPipeline._denoise_video_only_ar) on a tiny
64x64 latent with a fake denoiser, so it checks the plumbing, not the picture:
  1. with a schedule, every chunk asks for its own denoiser, in order, with its latent-frame range;
  2. each chunk gets the prompt that starts at or before it;
  3. without a schedule, the loop still uses the old single denoiser (behavior unchanged);
  4. the schedule file loader and validation.
Run: localcheck/afcpu/bin/python -I dev/tests/test_prompt_schedule.py
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "avatarforever"))  # for inference.py

import torch
from ltx_core.components.diffusion_steps import EulerDiffusionStep
from ltx_core.components.noisers import GaussianNoiser
from ltx_core.types import AudioLatentShape, VideoPixelShape
from ltx_pipelines.a2vid_distilled import (
    A2VidDistilledPipeline,
    _validate_prompt_schedule,
    prompt_index_for_latent_frame,
)
from ltx_pipelines.utils.types import PipelineComponents

FPS = 25.0
SIGMAS = torch.tensor([1.0, 0.98125, 0.909375, 0.421875, 0.0])  # AvatarForever's default 4 steps


def make_pipeline():
    pipe = object.__new__(A2VidDistilledPipeline)  # skip __init__: no weights are loaded
    pipe.device = torch.device("cpu")
    pipe.dtype = torch.float32
    pipe.pipeline_components = PipelineComponents(dtype=torch.float32, device=pipe.device)
    return pipe


def run_loop(pipe, num_frames, *, builder=None, for_chunk=None):
    shape = VideoPixelShape(batch=1, frames=num_frames, height=64, width=64, fps=FPS)
    audio_shape = AudioLatentShape.from_duration(batch=1, duration=num_frames / FPS, channels=8, mel_bins=16)
    audio = torch.zeros(1, 8, audio_shape.frames, 16)
    total = pipe._total_video_latent_frames(shape)
    out = pipe._denoise_video_only_ar(
        output_shape=shape,
        conditionings=[],
        noiser=GaussianNoiser(generator=torch.Generator().manual_seed(0)),
        sigmas=SIGMAS,
        stepper=EulerDiffusionStep(),
        denoise_fn_builder=builder or (lambda: (_ for _ in ()).throw(AssertionError("old builder used"))),
        total_video_latent_frames=total,
        ar_video_chunk_size=4,
        ar_history_chunk_count=1,
        ar_sink_first_chunk=True,
        ar_relative_positions=True,
        ar_history_feature_cache=False,
        ar_first_frame_prefix_condition=False,
        ar_first_frame_condition_position="prepend",
        ar_rope_max_temporal_index=None,
        dtype=torch.float32,
        initial_audio_latent=audio,
        noise_scale=float(SIGMAS[0]),
        denoise_fn_builder_for_chunk=for_chunk,
    )
    return total, out


def fake_denoiser(tag, calls):
    def fn(video_state, audio_state, sigmas, step_idx, **_):
        calls.append((tag, step_idx))
        return torch.zeros_like(video_state.latent), torch.zeros_like(audio_state.latent)

    return fn


def main():
    pipe = make_pipeline()
    failures = 0

    # 1 + 2: schedule path, 9 s of video (225 frames, like our 10 s Fish clip)
    schedule = _validate_prompt_schedule([(0, "calm"), (4, "laughs and leans back"), (6, "calm again")])
    times = [t for t, _ in schedule]
    chunk_calls, step_calls = [], []

    def for_chunk(chunk_idx, frame_start, frame_end):
        idx, start_s = prompt_index_for_latent_frame(frame_start, FPS, times)
        chunk_calls.append((chunk_idx, frame_start, frame_end, start_s, idx))
        return fake_denoiser(chunk_idx, step_calls)

    total, out = run_loop(pipe, 225, for_chunk=for_chunk)
    print(f"225 frames -> {total} latent frames, output latent {tuple(out.latent.shape)}")
    print("chunk  latent frames  starts at  prompt")
    for c, fs, fe, s, i in chunk_calls:
        print(f"{c:5d}  {fs:3d}-{fe - 1:<3d}       {s:6.2f} s   {i} ({schedule[i][1]})")

    expect_chunks = -(-total // 4)
    ok = [c for c, *_ in chunk_calls] == list(range(expect_chunks))
    ok &= chunk_calls[0][1] == 0 and chunk_calls[-1][2] == total
    ok &= all(a[2] == b[1] for a, b in zip(chunk_calls, chunk_calls[1:]))  # ranges tile the video
    ok &= len(step_calls) == expect_chunks * (len(SIGMAS) - 1)  # every step of every chunk used its own fn
    ok &= [t for t, _ in step_calls] == [c for c in range(expect_chunks) for _ in range(len(SIGMAS) - 1)]
    for c, fs, fe, s, i in chunk_calls:  # prompt i starts at or before the chunk, the next one after it
        ok &= times[i] <= s + 1e-6 and (i + 1 == len(times) or times[i + 1] > s)
    ok &= [i for *_, i in chunk_calls] == sorted(i for *_, i in chunk_calls)  # never goes back
    ok &= {i for *_, i in chunk_calls} == {0, 1, 2}
    print("1+2 schedule path:", "PASS" if ok else "FAIL")
    failures += not ok

    # 3: no schedule -> old single builder, called once per chunk as before
    builds, steps = [], []

    def old_builder():
        builds.append(1)
        return fake_denoiser("old", steps)

    run_loop(pipe, 225, builder=old_builder, for_chunk=None)
    ok = len(builds) == expect_chunks and len(steps) == expect_chunks * (len(SIGMAS) - 1)
    print("3 unchanged default path:", "PASS" if ok else "FAIL", f"({len(builds)} builds, {len(steps)} steps)")
    failures += not ok

    # 4: loader and validation
    from inference import load_prompt_schedule

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "laugh.txt").write_text("  She laughs and leans back.\n")
        sched = d / "s.json"
        sched.write_text(json.dumps([{"t": 0, "prompt": "calm"}, {"t": 4.5, "prompt_file": "laugh.txt"}]))
        loaded = load_prompt_schedule(sched)
        ok = loaded == [(0.0, "calm"), (4.5, "She laughs and leans back.")]
        bad = 0
        for entries in ([{"t": 1, "prompt": "x"}], [{"t": 0, "prompt": "a"}, {"t": 0, "prompt": "b"}], [{"t": 0, "prompt": " "}]):
            sched.write_text(json.dumps(entries))
            try:
                _validate_prompt_schedule(load_prompt_schedule(sched))
            except ValueError:
                bad += 1
        sched.write_text(json.dumps([{"t": 0, "prompt": "a", "prompt_file": "laugh.txt"}]))
        try:
            load_prompt_schedule(sched)
        except ValueError:
            bad += 1
        ok &= bad == 4
    print("4 loader and validation:", "PASS" if ok else "FAIL")
    failures += not ok

    print("ALL PASS" if not failures else f"{failures} FAILED")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
