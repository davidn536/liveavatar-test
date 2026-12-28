"""Live voice: does encoding only a stretch of the session's audio give the same audio tokens as encoding all of it?

The live bench swaps speech into the coming pieces of a running session. AvatarForever encodes the session's audio
once, up front (a2vid_distilled.py: encode_audio over the whole file); the bench can't do that, so it re-encodes a
window around the new speech and splices those tokens in. This checks, with the real audio encoder's architecture
(config from the AvatarForever checkpoint's metadata, kept in localcheck/vae_enc) but random weights, that a window
with enough context on each side reproduces the whole-file tokens, and how much context is enough. Causality and
alignment are properties of the network's shape, not its weights, so random weights are a fair test.

Run from the project folder (CPU, about a minute):
  localcheck/afcpu/bin/python -I -W ignore dev/tests/test_voice_window.py
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import live_voice as V  # noqa: E402

from ltx_core.model.audio_vae.model_configurator import AudioEncoderConfigurator  # noqa: E402

FAILS = []


def check(name: str, ok: bool, info: str = "") -> None:
    print(f"{name}: {'PASS' if ok else 'FAIL'} {info}")
    if not ok:
        FAILS.append(name)


def checkpoint_config() -> dict:
    with open(ROOT / "localcheck/vae_enc/af_vae_encoder_only.safetensors", "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return json.loads(json.loads(f.read(n))["__metadata__"]["config"])


def main() -> None:
    torch.manual_seed(0)
    enc = AudioEncoderConfigurator.from_config(checkpoint_config()).eval()
    stats = enc.per_channel_statistics
    stats.get_buffer("std-of-means").fill_(1.0)
    stats.get_buffer("mean-of-means").fill_(0.0)

    sr, total_s = V.SAMPLE_RATE, 30.0
    timeline = torch.zeros(int(total_s * sr))
    g = torch.Generator().manual_seed(1)
    t0, dur = 12.04, 6.3                                   # speech: a chirp plus noise, like a voice's energy
    n = int(dur * sr)
    tt = torch.arange(n) / sr
    speech = 0.3 * torch.sin(2 * torch.pi * (180 + 60 * tt) * tt) + 0.05 * torch.randn(n, generator=g)
    s0 = int(t0 * sr)
    timeline[s0:s0 + n] = speech

    with torch.inference_mode():
        whole = V.encode_tokens(enc, timeline)               # [F, D] tokens for the whole session
        silent = V.encode_tokens(enc, torch.zeros_like(timeline))
    frames = int(round(total_s * V.TOKENS_PER_S))
    check("1 whole session: 25 tokens a second", whole.shape[0] == frames, str(tuple(whole.shape)))
    reach = int((silent - silent[100:101]).abs().amax(dim=1).gt(1e-5).nonzero().max()) + 1
    check("1b silence encodes to one repeated token once past the encoder's reach back from the start",
          reach < V.CONTEXT_S * V.TOKENS_PER_S, f"reach {reach} tokens ({reach / V.TOKENS_PER_S:.2f} s)")

    first_changed = int((whole - silent).abs().amax(dim=1).gt(1e-4).nonzero()[0])
    last_changed = int((whole - silent).abs().amax(dim=1).gt(1e-4).nonzero()[-1])
    print(f"   speech {t0:.2f}-{t0 + dur:.2f} s = tokens {t0 * 25:.1f}-{(t0 + dur) * 25:.1f}; "
          f"tokens that change: {first_changed}-{last_changed}")
    check("2 no token before the speech's start changes (beyond one token of look-ahead)",
          first_changed >= int(t0 * V.TOKENS_PER_S) - 1, f"first changed token {first_changed}")
    tail = last_changed - int((t0 + dur) * V.TOKENS_PER_S)
    check("2b tokens settle back to silence within 2 s after the speech", tail <= 2 * V.TOKENS_PER_S,
          f"{tail} tokens ({tail / V.TOKENS_PER_S:.2f} s)")

    # windows: [a, b) in tokens, encoded from the timeline with context before and after
    a, b = int(t0 * V.TOKENS_PER_S), last_changed + 1
    for ctx_s, ahead_s in [(0.0, 0.0), (0.5, 0.2), (1.0, 0.2), (2.0, 0.2), (2.0, 0.5)]:
        with torch.inference_mode():
            win = V.encode_window(enc, timeline, a, b, context_s=ctx_s, ahead_s=ahead_s)
        err = float((win - whole[a:b]).abs().max())
        rel = err / float(whole[a:b].abs().max())
        print(f"   window tokens {a}-{b}, context {ctx_s} s before, {ahead_s} s after: max diff {err:.2e} ({rel:.1e} of max)")
        if (ctx_s, ahead_s) == (V.CONTEXT_S, V.AHEAD_S):
            check("3 the bench's window (context before and after) matches the whole-file tokens", rel < 1e-4,
                  f"{rel:.1e}")
    with torch.inference_mode():
        bare = V.encode_window(enc, timeline, a, b, context_s=0.0, ahead_s=0.0)
    check("3b without context the edges differ (so the context matters)",
          float((bare - whole[a:b]).abs().max()) > 1e-3)

    # the splice the bench does: chunk ranges, then the tokens for one chunk at a time
    ranges = V.chunk_audio_ranges(num_frames=750, chunk_latent_frames=4)
    check("4 chunk audio ranges cover the session without gaps",
          ranges[0][0] == 0 and all(r[1] == s[0] for r, s in zip(ranges, ranges[1:])) and ranges[-1][1] == frames,
          f"{len(ranges)} chunks, first {ranges[:3]}")
    tl = V.Timeline(total_s, sr)
    k0 = next(k for k, (s, e) in enumerate(ranges) if s >= a)
    start_tok = tl.place(speech_samples=speech, start_token=ranges[k0][0] + 1)
    touched = tl.dirty_chunks(ranges)
    with torch.inference_mode():
        got = {k: tl.tokens_for_chunk(enc, k, ranges) for k in touched}
        ref = V.encode_tokens(enc, tl.wave)
    errs = [float((got[k] - ref[ranges[k][0]:ranges[k][1]]).abs().max()) for k in touched]
    check("5 placed speech: each touched chunk's tokens match encoding the whole timeline",
          max(errs) / float(ref.abs().max()) < 1e-4, f"chunks {touched[0]}-{touched[-1]}, max diff {max(errs):.1e}")
    check("5b speech starts one token into its first chunk", start_tok == ranges[k0][0] + 1)
    with torch.inference_mode():
        again = [tl.tokens_for_chunk(enc, k, ranges) for k in touched]
    check("5c a chunk is handed its tokens only once (later passes keep what is in place)",
          all(x is None for x in again))
    check("5d chunks before the speech are untouched", min(touched) == k0, f"first touched {min(touched)}, k0 {k0}")

    print("ALL PASS" if not FAILS else f"FAILED: {FAILS}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
