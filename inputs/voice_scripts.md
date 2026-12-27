# Voice clips: Qwen3-TTS (Apache 2.0)

Demo: https://huggingface.co/spaces/Qwen/Qwen3-TTS

## The voice (Voice Design tab)

The voice is invented from this description, so it isn't a copy of anyone:

> A warm, friendly American woman around 30 with a medium-pitched voice. She speaks casually and naturally, like a relaxed livestreamer chatting with her viewers: upbeat but not over the top, with a smile in her voice, natural pauses and clear pronunciation.

David made `voice_ref.wav` in the demo's Voice Design tab on 2026-12-17: 7.3 s, 24 kHz mono, clean.

Exact words spoken in it (from David, 2026-12-17; also saved as `voice_ref.txt`, and checked with Whisper on the pod): "Hey, hey! Welcome back, everybody. Pull up a chair, grab a snack, and tell me in chat how your week has been."

The free demo's daily GPU quota ran out, so every piece below is made **on the rented GPU** with `Qwen/Qwen3-TTS-12Hz-1.7B-Base` (voice clone) from `voice_ref.wav`. This is the same model as the demo's Voice Clone tab, so the pieces all sound like the same woman. That's allowed: the voice is the model's own invention, not a real person's.

**Made 2026-12-17 on the OptiPlex CPU, not the rented GPU.**
- Settings: `scripts/tts_qwen.py make --device cpu --dtype float32 --seed 7`, then `fit`.
- Model: `Qwen/Qwen3-TTS-12Hz-1.7B-Base` at revision fd4b254 (sha256 checked against Hugging Face).
- Time: 13 min, 10.3 GB peak memory. bf16 is emulated on this CPU and far slower, so it was stopped after 26 min.
- Whisper word check: 94-100% for every piece; the misses are Whisper's spelling ("Chad"/"chat", "100%").
- Final clips: `voice_10s` talks until 7.7 s, `voice_30s` until 28.9 s, `voice_60s` until 58.7 s.
  Peaks are at -1 dBFS with no clipping, and `silence_30s` is digital silence.
- Cut: `voice_30s` was cut after "...make yourself comfortable.", so clip30_c's last sentence ("We're just getting started.") is not in the clip.
- Details are in `voice_manifest.json`, and the pieces are in `voice/`.

## Pieces

| File | Text |
|---|---|
| `clip10.wav` | Hey, hey! Welcome back, everybody. Pull up a chair, grab a snack, and tell me in chat how your week has been. Mine? Pretty busy. |
| `clip30_a.wav` | Okay, quick reminder before we start. I'm an AI streamer, so everything you see and hear from me is computer generated. Oh, Ben in chat wants to know my favorite breakfast. Honestly? Blueberry pancakes with maple syrup. Maybe some bacon on the side. |
| `clip30_b.wav` | Big plans for today: we're playing the puzzle game you all voted for. And I promise, probably, not to get stuck on level one again. Fingers crossed, people! |
| `clip30_c.wav` | Also, a big hello to everyone who just joined. Grab a seat, say hi in chat, and make yourself comfortable. We're just getting started. |
| `clip60_a.wav` | Alright, chat is moving fast tonight, and I love it! Let me catch up. Maple Bear says hi from Toronto. Hi, Maple Bear! Pablo wants to know if I ever get tired. Not really. I'm an AI, so my battery is basically always at one hundred percent. Lucky me, right? |
| `clip60_b.wav` | Somebody asked about my plans for the weekend. Big question. Probably a movie marathon, a big bowl of popcorn, and maybe a long walk, if the weather behaves. Oh, and before I forget: thank you, Bubbles, for the follow! That means a lot. Welcome to the family. |
| `clip60_c.wav` | Okay, so. The puzzle. Last time, I spent twenty minutes on one block puzzle, and the answer was just: move the blue piece. Embarrassing. Today, we beat it in five minutes. Bold prediction. Mark my words. Let's go! Seriously, let's go, before I lose my nerve. |
| `clip60_d.wav` | Oh, wait, one more thing. If I missed your message, I'm sorry, chat is moving really fast tonight. Pop it in again and I promise I'll get to it. Okay. Puzzle time. Deep breath. Here we go! |

Claude joins the pieces with short natural pauses and trims or pads each clip to exactly 10, 30 and 60 s, cutting only at a sentence boundary. Claude also makes `silence_30s.wav`. No real people are named. The many p, b and m sounds make lip sync easy to judge.

Added 2026-12-17 after the script review: `clip30_c` and `clip60_d`. At the reference pace (about 3 words a second) the 30 s and 60 s clips were short by about 6 s and 11 s, which would have left her silent at the end. The fit step now cuts in the last pause that fits.
