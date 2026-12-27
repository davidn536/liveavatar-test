# Live Avatar test: start here

A handoff for a new agent or model picking up this project with no memory of it. Written 2026-12-27 by Claude
(Claude Code on David's OptiPlex) after 10 GPU sessions and a week of work. Read this file first, then
`CLAUDE.md`, then the sections of `results.md` you need.

This repo lives on the OptiPlex at `~/liveavatar-test` and in David's private GitHub repository https://github.com/davidn536/liveavatar-test.

All video in this project is AI-generated: an invented, clearly adult persona with a synthetic voice. Every test is
non-explicit.

## 1. What we're trying to do

David is exploring an ethical AI live-streaming persona, probably on Fanvue. The persona is invented, clearly adult
(about 30), and labelled as AI everywhere. The hard technical problem is long-form, live AI video: no flicker, no
identity drift, no jitter, no quality collapse over hours.

The ultimate goal is a live avatar that is easy to control. He wants to ask her to dance, answer a chat question
or pick something up, with no drift in her image, and with her audio and prompts made on the fly. She is a slow,
relaxed streamer. A delay of 5-10 s is fine, about 20 fps is fine, and a low-light phone look is fine. When she
isn't talking she must look natural, and different each time. This phase is research and testing, not going live.

## 2. Where we are now (2026-12-27)

- **The model is AvatarForever** (LTX-2.3 22B, audio-driven, streaming; github.com/leeruibin/avatarforever, commit
  de4deb6). David: "much, much better" than everything else tried. It runs at about 20-25 fps of denoising on one
  H100 at 448x832 (phone portrait), about real time.
- **Our patches** (`scripts/af_patches/01-05`, applied by `scripts/setup_af.sh` to a clean clone):
  - 01 changes prompts mid-video.
  - 02 adds a pose guide (backup only).
  - 03 redoes pieces with a skip; this works.
  - 04 redoes missed words; this does not work.
  - 05 is the live hook.
- **Current work: the live test bench**, built and tested on the OptiPlex 2026-12-25, **not yet run on the GPU**.
  - David watches her live at http://10.0.0.181:8000/live/ and types prompts.
  - Between his prompts she rotates through idle mannerisms.
  - It has a Record button, frame-rate and prompt displays, and rating buttons (Good / Acceptable / Bad per
    prompt, saved to `prompt_ratings.json`).
  - It has many money-safety auto-stops.
  - Design: `live_bench_plan.md`; details: `results.md`, "Live test bench".
- **The GPU test was attempted 2026-12-27.** The stopped pod's host was full, and David chose to wait. The plan for
  it is the "Next" bullet of the live bench part of `CLAUDE.md`.
- **Money:** $60 cap (all prepaid credit). About $51.17 spent, balance $8.83 on 2026-12-27, 8.97 GPU hours in all.
  The stopped pod's 150 GB volume costs $1.00 a day. Keep at least $3; at $0 Runpod deletes the pod and its disk.
  The full tally is in `results.md`, "GPU time and cost tally".

## 3. Models tried, and what happened

| Sessions | Model | Verdict |
|---|---|---|
| 1-2 (2026-12-17/18) | Live Avatar (Alibaba-Quark; Wan2.2-S2V-14B + LoRA, Apache 2.0), 704x384 | "Pretty bad": horrible hands, poor quality; face match fell 0.71 to 0.35 in 1.5 s. Session 2: "headed somewhere usable, but choppy and unnatural" |
| 3 (2026-12-18) | Plain Wan2.2-S2V-14B | "Super jittery"; very slow (RTF 83 with 40 steps) |
| 4-10 (2026-12-19 to 24) | **AvatarForever** (LTX-2.3 22B) | "Much, much better": steadiest background, best lip sync. Keep ForeverCache off (too smooth, an AI tell) |

Not tested (from READMEs, 2026-12-18): AvatarForcing, SoulX-FlashTalk-14B, LTX-2.5, audio.cpp's GGUF port of
Live Avatar. Ruled out: SoulX-FlashHead (head only), Hallo-Live (makes its own audio), Omni-LiveAvatar and AptAvatar
(no weights).

## 4. What works (AvatarForever)

- **Idle on silence:** her mouth stays shut, and she blinks, looks around and smiles. In 5-minute idles there's no
  colour or light drift.
- **Mannerisms by prompt:** the ratings are in `prompt_ratings.md`.
  - Good: calm, eyes down to chat, hair touch.
  - Acceptable: head tilt + smile, head turn, hair tuck.
  - Name a visible body action, not a state.
  - No face touching (David's rule).
- **Replies with David's Fish Audio clips:** "very very good", with great emotion. Don't change the length of his
  audio or edit it.
- **Prompt switching mid-video** (patch 01, `--prompt-schedule`) lands on the model's 1.28 s piece boundaries.
- **Skip fix** (patch 03, `--redo-skips 3` with back-up): each 1.28 s piece is checked for one-frame jump cuts
  before it airs and remade from fresh noise if needed.
  - 10 skips went to 0 in a 5-minute rehearsal; David: "Your skip fix works great!"
  - It costs about 3 fps (23.5 to about 20).
- **Drift:** a 10-minute stream holds a steady face match (0.53-0.66 a minute, no downward trend).
- **Exploration (Session 10):**
  - She can: pick up her phone and type, eat chips, sip a mug, wave, put her face in her hands, cover the lens,
    react to a game, and stand up, leave, come back and sit.
  - Partly: pointing, jumping jacks, a dance.
  - Not: counting on her fingers.
- **Pose guide** (patch 02, Union Control IC-LoRA): holds or moves her hand on cue over 10 s. It is a backup only.

## 5. What doesn't work (yet)

- **Missed words:** after a pause she sometimes keeps her mouth shut through the next word (about 6 in 10 minutes;
  David: "it does ruin the immersion"). The redo (patch 04) failed: the same words stayed missed through 6 tries.
  Ideas not yet tried are in `results.md`, "Session 10".
- **Fast gestures** (a hand flicked at the camera) are not caught by the skip check. A stricter skip rule flags
  9 spots in s9_stream10; David hasn't judged them yet.
- **Long pose-guided clips drift:** over 40 s the picture darkens and she becomes "almost unrecognizable".
- The lip bite and small laugh never show: her mouth follows the audio, so they need a sound in the track.
- Objects can appear and vanish (a red phone from a "reading chat" prompt). One-frame jump cuts appear inside
  pieces; the skip fix handles those.
- When she stands, the model invents clothes it can't see.

## 6. Open questions waiting on David

- The 9 stricter-skip timestamps in s9_stream10: real skips or not?
- Which missed-word idea to try next.
- Watching the other Session 9 and Session 10 clips (he has seen s9_idle_loop and s9_stream10).
- Whether to put a network volume in a better-stocked data centre. The pod's own host is often full; starts have
  been refused for up to 11 h.
- Possible (asked, not worked on): giving her a specific phone or branded items.
- Before publishing any patch: add LTX license change notices to patches 01 and 02 (03-05 have them).

## 7. Next steps (as planned)

1. **GPU test of the live bench**, about 35 min, about $2.60. Check in with David first: show the price and stock,
   and wait until he says he's at his computer and ready.
   - Start pod `cgg3uzdxkyrqsn` with stopAt about now + 3 h.
   - Run `bash scripts/live_session.sh refresh IP PORT`, then `start IP PORT`.
   - Type test prompts, record, and measure fps, VRAM (estimate 66-71 of 80 GiB with Gemma kept loaded; fallback
     `--gemma-offload`), the delay from Send to her reacting, and skips.
   - Run `logs IP PORT`, then press Stop and check the pod switches itself off.
2. Live voice: stream TTS audio in instead of silence. This is the next big step after the bench works.
3. Longer term (from `CLAUDE.md`): a motion add-on trained on real footage from performers with signed releases,
   and a model whose license allows commercial use (the LTX AUP bans explicit content and training on outputs).

## 8. Rules a new agent must follow

The full set is in `CLAUDE.md`, "Machines and guardrails" and "How David likes to work". The ones that matter most:

- **Ethics:** an invented, clearly adult persona; no real person's face or voice without a signed paid release; all
  AI content labelled as AI; every test non-explicit.
  - `inputs/uploads/IMG_1803.png` and `IMG_1806.png` are a real streamer's screenshots. Never use them as Midjourney
    `--sref`/`--oref`, and they are not in this repo.
  - David's mobile pictures copy real rooms and are for tests only.
- **Money:**
  - Billable creates need David's explicit go, with the hourly price shown first.
  - **Before renting or starting a pod, confirm David is at his computer and ready**, re-read price and stock, and
    ask. A go on the price alone isn't enough.
  - Every start uses stopAt.
  - Stop the pod whenever it is idle, and keep the tally in `results.md`.
- **AvatarForever needs a CUDA 13 host:** create pods with `minCudaVersion` 13.0. Probe stock on CUDA 13.2 (what its
  hosts report); a CUDA 12.8 host fails.
- **Secrets:**
  - David's Hugging Face token is in `~/.hf_token` on the OptiPlex (chmod 600). It reaches the pod only over SSH stdin
    (`scripts/get_gemma.sh`). Never print it or ask for it in chat.
  - The Runpod plugin signs in with OAuth; there's no key on disk.
  - The SSH key to the pod is `~/.ssh/runpod_ed25519`.
- **Approvals:** ask before running commands. In GPU sessions, approve per phase.
- **Shared server:** the gallery server (`scripts/serve_site.py`, tmux session `gallery`, port 8000) is shared with
  David's KashKick project. Ask before stopping, restarting or changing it, and never delete the `runs/kashkick`
  link.
- **Local checks:** run heavy ones under a memory cap (`systemd-run --user --scope -q -p MemoryMax=2500M
  -p MemorySwapMax=0 ...`); the OptiPlex has crashed from running out of memory once.
- **Licenses:**
  - LTX-2 Community License and AUP: non-explicit, label output as machine-generated, no training on outputs.
  - insightface's buffalo_l models (the mouth check) are non-commercial.

## 9. How David works

- He watches videos in his browser at http://10.0.0.181:8000 (the gallery), not by copying files. After copying
  runs back, rebuild it with `python3 -I scripts/make_gallery.py`.
- He sends files with the upload page at http://10.0.0.181:8000/upload/.
- For anything he types himself, give numbered steps from a fresh terminal tab, one command per step, saying what
  the screen should show after each.
- He wants important results checked by an independent second reviewer (another AI is fine).
- He likes captioned copies of videos, with a panel showing the prompt in use: `scripts/caption_prompts.py`.

## 10. Map of this repo

| Path | What it is |
|---|---|
| `README.md` | This handoff |
| `CLAUDE.md` | The project brief and rules, kept current every session (Claude Code loads it automatically) |
| `results.md` | The full log: every session's runs, metrics, David's verdicts, costs, errors and fixes, licenses |
| `runbook.md` | GPU session steps for Sessions 1-5 (later sessions are in `results.md` and the scripts) |
| `live_bench_plan.md` | The approved plan for the live bench |
| `prompt_ratings.json` / `.md` | David's prompt ratings (the .json is the data; the .md is rewritten from it) |
| `rubric.md` | The 1-5 scoring rubric from Session 1 |
| `scripts/` | Everything we wrote. Each file's first lines say what it is |
| `scripts/af_patches/` | Our AvatarForever patches 01-05 (apply in order to de4deb6, after `setup_af.sh`'s `loras=[]` fix) |
| `dev/tests/` | CPU tests (see below) |
| `batches/` | The batch files each GPU session ran |
| `inputs/` | Persona pictures, prompts (`s8_prompts.json` is the prompt library), voice clips, schedules |
| `runs/<run>/` | One folder per GPU run: settings, logs, metrics and stills. **The videos are not in git** (see below) |
| `docs/local_envs/` | Package lists of the OptiPlex's local test environments, to rebuild them |

Key scripts:
- **Pod setup:** `setup_base.sh`, `setup_af.sh` (packages plus the 46 GB checkpoint), `get_gemma.sh` (24.4 GB text
  encoder, gated; the token goes over SSH stdin), `setup_mouth.sh`. A fresh pod took 18 minutes.
- **Rendering:** `run_af.sh`, `run_af_batch.sh`, `director.py` (prompt schedules), `explore.py`.
- **Checking:** `seam_check.py` (skips), `mouth_check.py` (missed words), `burst_finder.py`, `metrics.py`,
  `mannerism_sheet.py`, `caption_prompts.py`, `mask_skips.py`.
- **Live bench:** `live_af.py` and `live_run.sh` (pod), `live_relay.py` (OptiPlex), `live_director.py`,
  `live_proto.py`, `live_session.sh` (runs a session), `prompt_ratings.py`.
- **Gallery:** `serve_site.py`, `make_gallery.py`.

Tests, from the project folder:
- `localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live.py`. This needs the `afcpu` environment and
  `dev/avatarforever` (see below). The same goes for `test_redo_skips.py` and `test_prompt_schedule.py`.
- `python3 -I -W ignore dev/tests/test_ratings.py SCRATCH_DIR` (standard library only).
- `localcheck/venv/bin/python -I -W ignore dev/tests/test_mouth_check.py SCRATCH_DIR`.
- Stand-in model for rehearsing the live bench without a GPU: `live_af.py --fake` (see `results.md`).

## 11. Not in this repo, and how to get it back

| What | Where | To rebuild |
|---|---|---|
| Run videos (about 2.6 GB of mp4) | `runs/` on the OptiPlex only | Can't be rebuilt exactly; back them up separately. Every run's settings, logs, metrics and stills are in the repo |
| `localcheck/` (31 GB) | OptiPlex | Local environments (rebuild with uv from `docs/local_envs/`), read-only clones (LiveAvatar c3c47d0, Wan2.2 1ea34ff, AvatarForever de4deb6), model caches (Whisper small.en, insightface buffalo_l, DWPose onnx, HF cache, GFPGAN/Real-ESRGAN weights, Ming TTS). Sources and checksums are in `results.md`, "Pre-flight checks" |
| `dev/avatarforever/` | OptiPlex | A clone of AvatarForever at de4deb6, with `setup_af.sh`'s `loras=[]` fix and patches 01-05 applied. The `afcpu` environment installs its two packages editable |
| ffmpeg with libass | `~/.local/bin/ffmpeg` | FFmpeg n8.1 static build from its official GitHub releases (checksum checked) |
| The pod's `/workspace` (150 GB) | Runpod pod `cgg3uzdxkyrqsn` (Secure H100 SXM, US-NE-1) | The pod setup scripts above |
| Uploaded originals | `inputs/uploads/` | The real streamer screenshots stay out on purpose. Copies of what was used are elsewhere in `inputs/`; David's Fish mp3s are included |
| Secrets | `~/.hf_token`, `~/.ssh/`, Claude Code's Runpod sign-in | David's to re-create; never in git |
| Claude's own notes | `~/.claude/projects/-home-davidn333-liveavatar-test/` | Its two memory notes are in section 8 above. The full chat transcripts stay on the OptiPlex |
