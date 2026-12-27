"""CPU test of patch 02 (IC-LoRA guide video in AvatarForever's AR loop). No model weights needed.

Runs the real A2VidDistilledPipeline._denoise_video_only_ar on a tiny latent with a fake denoiser that
inspects every chunk state the loop builds:
  A. each step sees the chunk tokens plus the guide tokens of exactly the attended chunks (sink, history,
     current), in order, with the guide's content from those chunks' real frames;
  B. the guide tokens are clean (denoise mask 0) and sit in the same temporal slots as the chunk tokens they
     belong to, with spatial positions covering the same area as the target grid (factor 2);
  C. the output is written back with the same shape, and differs from a run without a guide only because
     the fake denoiser was told about the guide (so the guide reaches the model);
  D. attention strength < 1 builds the LTX cross-mask (chunk<->guide weight = strength, guide<->guide = 1);
  E. a guide with the wrong length is refused;
  F. inference.py helpers: --lora parsing and the downscale factor from metadata or the file name.
Run: localcheck/afcpu/bin/python -I dev/tests/test_reference_guide.py
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "avatarforever"))

import torch
from ltx_core.components.diffusion_steps import EulerDiffusionStep
from ltx_core.components.noisers import GaussianNoiser
from ltx_core.types import AudioLatentShape, VideoPixelShape
from ltx_pipelines.a2vid_distilled import A2VidDistilledPipeline
from ltx_pipelines.utils.types import PipelineComponents

FPS = 25.0
SIGMAS = torch.tensor([1.0, 0.98125, 0.909375, 0.421875, 0.0])
H = W = 128  # target latent 4x4 = 16 tokens per frame; guide at 1/2 -> 2x2 = 4 tokens per frame
NUM_FRAMES = 113  # 15 latent frames -> chunks 0-3, 4-7, 8-11, 12-14
failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}")
    failures += not ok


def make_pipeline():
    pipe = object.__new__(A2VidDistilledPipeline)
    pipe.device = torch.device("cpu")
    pipe.dtype = torch.float32
    pipe.pipeline_components = PipelineComponents(dtype=torch.float32, device=pipe.device)
    return pipe


def run(pipe, denoiser_builder, reference_latent=None, strength=1.0):
    shape = VideoPixelShape(batch=1, frames=NUM_FRAMES, height=H, width=W, fps=FPS)
    a = AudioLatentShape.from_duration(batch=1, duration=NUM_FRAMES / FPS, channels=8, mel_bins=16)
    return pipe._denoise_video_only_ar(
        output_shape=shape,
        conditionings=[],
        noiser=GaussianNoiser(generator=torch.Generator().manual_seed(0)),
        sigmas=SIGMAS,
        stepper=EulerDiffusionStep(),
        denoise_fn_builder=denoiser_builder,
        total_video_latent_frames=pipe._total_video_latent_frames(shape),
        ar_video_chunk_size=4,
        ar_history_chunk_count=1,
        ar_sink_first_chunk=True,
        ar_relative_positions=True,
        ar_history_feature_cache=False,
        ar_first_frame_prefix_condition=False,
        ar_first_frame_condition_position="prepend",
        ar_rope_max_temporal_index=None,
        dtype=torch.float32,
        initial_audio_latent=torch.zeros(1, 8, a.frames, 16),
        noise_scale=1.0,
        reference_latent=reference_latent,
        reference_downscale_factor=2,
        reference_attention_strength=strength,
    )


def main():
    pipe = make_pipeline()
    F = pipe._total_video_latent_frames(VideoPixelShape(1, NUM_FRAMES, H, W, FPS))
    tpf, rpf = (H // 32) * (W // 32), (H // 64) * (W // 64)
    chunks = [(s, min(s + 4, F)) for s in range(0, F, 4)]
    # guide latent: every value in latent frame f equals 1000 + f, so a token tells which frame it came from
    ref = torch.zeros(1, 128, F, H // 64, W // 64)
    for f in range(F):
        ref[:, :, f] = 1000 + f

    seen = []

    def builder_with_guide():
        def fn(video_state, audio_state, sigmas, step_idx, **_):
            seen.append(video_state)
            out = torch.zeros_like(video_state.latent)
            # let the guide reach the output: add the mean guide value to the current chunk's prediction
            n_ref = video_state.latent.shape[1] - (video_state.latent.shape[1] // (tpf + rpf)) * tpf
            out += video_state.latent[:, -n_ref:].mean() * 1e-3 if n_ref else 0
            return out, torch.zeros_like(audio_state.latent)

        return fn

    out_guided = run(pipe, builder_with_guide, reference_latent=ref)

    # A + B: inspect the first step of every chunk
    steps_per_chunk = len(SIGMAS) - 1
    ok_a = ok_b = True
    details = []
    for c, (fs, fe) in enumerate(chunks):
        st = seen[c * steps_per_chunk]
        attended = sorted({0, max(c - 1, 0), c})  # sink 0, one history chunk, current
        n_chunk = sum(chunks[i][1] - chunks[i][0] for i in attended) * tpf
        n_ref = sum(chunks[i][1] - chunks[i][0] for i in attended) * rpf
        ok_a &= st.latent.shape[1] == n_chunk + n_ref
        guide = st.latent[0, n_chunk:, 0]
        frames_seen = []
        for i in attended:
            for f in range(*chunks[i]):
                frames_seen += [1000 + f] * rpf
        ok_a &= torch.equal(guide, torch.tensor(frames_seen, dtype=guide.dtype))
        ok_b &= bool((st.denoise_mask[0, n_chunk:] == 0).all())
        # temporal slots: guide token k of slot frame j must have the same time bounds as chunk tokens of frame j
        t_chunk = st.positions[0, 0, :n_chunk].reshape(-1, tpf, 2)[:, 0]  # [frames, 2]
        t_ref = st.positions[0, 0, n_chunk:].reshape(-1, rpf, 2)
        ok_b &= bool(torch.allclose(t_ref, t_chunk[:, None, :].expand_as(t_ref)))
        # spatial: guide bounds cover the same area as the target grid
        for axis in (1, 2):
            tc, tr = st.positions[0, axis, :n_chunk], st.positions[0, axis, n_chunk:]
            ok_b &= bool(tc.min() == tr.min() and tc.max() == tr.max())
        details.append(f"chunk {c}: attends {attended}, {n_chunk}+{n_ref} tokens")
    check("A guide tokens per chunk", ok_a, "; ".join(details))
    check("B clean guide, matching time slots and area", ok_b)

    # C: output shape unchanged; guide reached the model
    seen.clear()

    def builder_plain():
        def fn(video_state, audio_state, sigmas, step_idx, **_):
            return torch.zeros_like(video_state.latent), torch.zeros_like(audio_state.latent)

        return fn

    out_plain = run(pipe, builder_plain, reference_latent=None)
    check(
        "C output written back",
        out_guided.latent.shape == out_plain.latent.shape and not torch.equal(out_guided.latent, out_plain.latent),
        f"{tuple(out_guided.latent.shape)}",
    )

    # D: attention strength
    seen.clear()
    run(pipe, builder_with_guide, reference_latent=ref, strength=0.5)
    st = seen[2 * steps_per_chunk]  # chunk 2: attends 0, 1, 2
    n = st.latent.shape[1]
    n_chunk = 12 * tpf
    m = st.attention_mask
    ok = m is not None and m.shape == (1, n, n)
    if ok:
        ok &= bool((m[0, :n_chunk, :n_chunk] == 1).all() and (m[0, n_chunk:, n_chunk:] == 1).all())
        ok &= bool((m[0, :n_chunk, n_chunk:] == 0.5).all() and (m[0, n_chunk:, :n_chunk] == 0.5).all())
    check("D attention strength 0.5 mask", ok)

    # E: wrong guide length is refused
    try:
        run(pipe, builder_plain, reference_latent=ref[:, :, :-1])
        check("E short guide refused", False)
    except ValueError as e:
        check("E short guide refused", True, f"({e})")

    # F: inference.py helpers
    from inference import build_arg_parser, build_loras, lora_reference_scale_factors, video_frame_rate
    from safetensors.torch import save_file

    with tempfile.TemporaryDirectory() as d:
        a = Path(d) / "x-ic-lora-ref0.5.safetensors"
        b = Path(d) / "meta.safetensors"
        save_file({"w": torch.zeros(1)}, str(a))
        save_file({"w": torch.zeros(1)}, str(b), metadata={"reference_downscale_factor": "2"})
        args = build_arg_parser().parse_args(
            ["--distilled-checkpoint-path", "c", "--gemma-root", "g", "--audio-path", "a", "--lora", str(a), "0.8", "--lora", str(b)]
        )
        loras = build_loras(args.lora)
        ok = [(Path(l.path).name, l.strength) for l in loras] == [(a.name, 0.8), (b.name, 1.0)]
        ok &= lora_reference_scale_factors([str(a), str(b)]) == (2, 1)  # name and metadata agree
        c = Path(d) / "plain.safetensors"
        save_file({"w": torch.zeros(1)}, str(c))
        ok &= lora_reference_scale_factors([str(c)]) == (None, 1)
        ok &= lora_reference_scale_factors([str(c), str(b)]) == (2, 1)  # found on any LoRA, not only the first
        e = Path(d) / "half-ref0.25.safetensors"
        save_file({"w": torch.zeros(1)}, str(e))
        try:
            lora_reference_scale_factors([str(b), str(e)])
            ok = False
        except SystemExit as err:
            ok &= "disagree" in str(err)
        f = Path(d) / "temporal.safetensors"
        save_file({"w": torch.zeros(1)}, str(f), metadata={"reference_temporal_scale_factor": "2"})
        try:
            lora_reference_scale_factors([str(f)])
            ok = False
        except SystemExit as err:
            ok &= "temporal" in str(err)
        root = Path(__file__).resolve().parents[2]
        ok &= abs(video_frame_rate(root / "inputs/guides/low2_move_10s.mp4") - 25.0) < 1e-6
    check("F --lora parsing, scale factors from every LoRA, temporal refused, guide fps", ok)

    print("ALL PASS" if not failures else f"{failures} FAILED")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
