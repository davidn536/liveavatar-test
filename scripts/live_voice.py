"""Live voice for the live test bench: put speech into a running AvatarForever session.

AvatarForever turns a session's whole audio track into audio tokens once, before the first chunk (25 tokens a
second, 1 per video frame), and each chunk reads its own tokens plus those of the chunks it looks back at. Its audio
encoder only looks backward in time (causal convolutions, no attention; the mel step looks 12 ms ahead), so the
bench can write new speech into the session's waveform for chunks that haven't started, re-encode just that stretch
with some context on each side, and hand each chunk its new tokens as it starts. The result matches what encoding
the whole track up front would have given (dev/tests/test_voice_window.py checks this with the encoder's real
architecture).

Used on the pod by live_af.py (torch, imported only when needed: chunk_audio_ranges works without it; the
AvatarForever packages come from the bench's environment).
"""
from __future__ import annotations

import math

SAMPLE_RATE = 16000          # the audio encoder's rate
TOKENS_PER_S = 25            # audio tokens a second (16000 / 160 hop / 4), one per video frame at 25 fps
SAMPLES_PER_TOKEN = SAMPLE_RATE // TOKENS_PER_S    # 640
TOKEN_WIDTH = 128       # one audio token: 8 channels x 16 mel bins
CONTEXT_S = 2.0              # audio re-encoded before a changed stretch (the encoder's reach back is about 1 s)
AHEAD_S = 0.2                # and after it (the mel step pads the window's end)
SETTLE_S = 2.0               # tokens after speech ends still differ from silence for up to this long


def chunk_audio_ranges(num_frames: int, chunk_latent_frames: int = 4) -> list[tuple[int, int]]:
    """Each chunk's audio token range [start, end), as AvatarForever's chunk loop computes it
    (autoregressive.py: build_progressive_chunk_ranges and build_aligned_audio_chunk_ranges). The bench uses the
    loop's own list when it gets one; this is for the stand-in model and the tests."""
    latent_frames = (num_frames - 1) // 8 + 1
    audio_steps = int(round(num_frames / 25.0 * TOKENS_PER_S))
    video = [(s, min(s + chunk_latent_frames, latent_frames)) for s in range(0, latent_frames, chunk_latent_frames)]
    out, start = [], 0
    for i, (_s, e) in enumerate(video):
        end = audio_steps if i == len(video) - 1 else math.ceil(e * audio_steps / latent_frames)
        if end <= start:
            end = min(audio_steps, start + 1)
        out.append((start, min(audio_steps, end)))
        start = min(audio_steps, end)
    return out


def encode_tokens(encoder, wave: torch.Tensor) -> torch.Tensor:
    """Mono waveform at 16 kHz -> audio tokens [frames, 128], as the pipeline makes them (stereo, encode_audio,
    patchified, cut to 25 a second)."""
    import torch
    from ltx_core.components.patchifiers import AudioPatchifier
    from ltx_core.model.audio_vae import encode_audio
    from ltx_core.types import Audio

    p = next(encoder.parameters())
    w = wave.to(device=p.device, dtype=torch.float32).reshape(1, 1, -1).expand(1, 2, -1).contiguous()
    latent = encode_audio(Audio(waveform=w, sampling_rate=SAMPLE_RATE), encoder)
    frames = int(round(wave.numel() / SAMPLES_PER_TOKEN))
    latent = latent[:, :, :frames]
    return AudioPatchifier(patch_size=1).patchify(latent)[0]


def encode_window(encoder, wave: torch.Tensor, a: int, b: int, context_s: float = CONTEXT_S,
                  ahead_s: float = AHEAD_S) -> torch.Tensor:
    """Tokens [a, b) of the whole waveform's encoding, computed from a window around them."""
    total = int(round(wave.numel() / SAMPLES_PER_TOKEN))
    s = max(0, a - int(round(context_s * TOKENS_PER_S)))
    e = min(total, b + int(round(ahead_s * TOKENS_PER_S)))
    tokens = encode_tokens(encoder, wave[s * SAMPLES_PER_TOKEN:e * SAMPLES_PER_TOKEN])
    return tokens[a - s:b - s]


class Timeline:
    """The session's audio (silence plus placed speech) and the chunks whose tokens must be swapped in.

    place() writes speech into chunks that haven't started; tokens_for_chunk(k) is asked as each chunk starts and
    returns its new tokens once (None when there is nothing new). Not thread-safe: call both from the generation
    thread (the bench places speech when it assigns a chunk, then asks for that chunk's tokens)."""

    def __init__(self, seconds: float, sample_rate: int = SAMPLE_RATE):
        import torch
        if sample_rate != SAMPLE_RATE:
            raise ValueError(f"the timeline runs at {SAMPLE_RATE} Hz")
        self.wave = torch.zeros(int(round(seconds * TOKENS_PER_S)) * SAMPLES_PER_TOKEN)
        self.total_tokens = self.wave.numel() // SAMPLES_PER_TOKEN
        self.spans: list[list[int]] = []      # [first token, end token) still to hand out
        self.cache: dict[int, torch.Tensor] = {}
        self.handed: set[int] = set()
        self.started_before = 0               # tokens below this belong to chunks that have started

    def place(self, speech_samples: torch.Tensor, start_token: int) -> int:
        """Write speech (mono, 16 kHz) starting at start_token; returns start_token. The speech is cut at the
        session's end. Tokens before started_before can't change."""
        if start_token < self.started_before:
            raise ValueError(f"token {start_token} is in a chunk that has already started")
        s = start_token * SAMPLES_PER_TOKEN
        n = min(int(speech_samples.numel()), self.wave.numel() - s)
        if n <= 0:
            raise ValueError("the speech starts after the session's end")
        self.wave[s:s + n] = speech_samples[:n].to(self.wave.dtype)
        end = min(self.total_tokens, math.ceil((s + n) / SAMPLES_PER_TOKEN) + int(round(SETTLE_S * TOKENS_PER_S)))
        first = max(self.started_before, start_token - 1)    # the mel step looks one token's edge ahead
        self.spans.append([first, end])
        self.cache.clear()                    # chunks not yet handed are worked out again with the new speech
        return start_token

    def dirty_chunks(self, ranges: list[tuple[int, int]]) -> list[int]:
        return [k for k, (a, b) in enumerate(ranges) if k not in self.handed
                and any(a < e and s < b for s, e in self.spans)]

    def tokens_for_chunk(self, encoder, k: int, ranges: list[tuple[int, int]]) -> torch.Tensor | None:
        a, b = ranges[k]
        self.started_before = max(self.started_before, b)
        if k in self.handed or not any(a < e and s < b for s, e in self.spans):
            return None
        if k not in self.cache:
            todo = [j for j in self.dirty_chunks(ranges) if j >= k]
            lo, hi = ranges[todo[0]][0], ranges[todo[-1]][1]
            tokens = encode_window(encoder, self.wave, lo, hi)
            for j in todo:
                self.cache[j] = tokens[ranges[j][0] - lo:ranges[j][1] - lo]
        self.handed.add(k)
        self.spans = [s for s in self.spans if s[1] > b]   # spans wholly handed out are done
        return self.cache.pop(k)
