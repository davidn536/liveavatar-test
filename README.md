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
relaxed streamer. Delay isn't a problem (about 7 s was the first target; streamers take a while to get to
comments), about 20 fps is fine, and a low-light phone look is fine. When she
isn't talking she must look natural, and different each time. This phase is research and testing, not going live.

## 2. Where we are now (2027-01-01)

- **2027-01-02: personality rounds 4b and 5 merged (`personality.md`, top).** David's Gemini agent ran them: his
  funny rate rose from 10% to 46-47%. The winner is Nemo 12B + DPO LoRA v2 (trained on his own ratings) with a
  snarky prompt in "lean" mode (1.62), with two no-GPU setups tied close behind (1.50). Lean mode is merged, not
  live; a "totally real" human-claim gap is closed. Step 1 is live: her game lines use lean mode (`results.md`, "Step 1..."). Step 2 (the LoRA on the
  pod beside her face) works on the GPU: a recorded 10-minute show, all 28 lines from the pod, her face unslowed
  (`results.md`, "Step 2 on the GPU"). Next: David rates blind round 6 (http://10.0.0.181:8000/funny_trial_round6/).
- **2027-01-02: she is the player (`results.md`, "She is the player...").** Game moments now reach her in the first
  person, each with the bot's goal and its latest decision, so she knows what she is doing and why. Her persona and
  the rules file say she is the one playing, and a check rewrites (or skips) any game line that calls it a bot.
  David: "She IS the bot."
- **2027-01-01, later: two GPU streams and a second round of fixes (`results.md`, "Two GPU streams with the
  fixes...").** The lag fix works on the GPU (a median 20-25 s from game moment to her voice; 36 s before).
  Fixes after David watched stream 1, all in stream 2 (`live_2027-01-01_103120`):
  - five calm looks instead of a constant smile, plus new idle expressions;
  - a stricter skip check: small jumps went from 10 to 4 in 8 minutes;
  - the game beside her on the live page (20 s behind);
  - night vision for the game camera (night stays night);
  - side and overhead camera places;
  - the bot always gets a goal, and a watchdog repeats it if the bot stands still.

  Next: David's verdict on stream 2 and ratings for the new idle looks. Voice-start jumps that redos can't fix
  remain (idea: fade in each clip's first 0.1-0.2 s).
- **2027-01-01: five fixes from the last GPU stream, built and rehearsed (stand-in face, no GPU; `results.md`, "Lag
  fix, laugh limit, warm-up line, heat pauser, smooth camera"):**
  - Lag: lines no longer wait for a mannerism, for the face's delay or for the pod's answer. There is 8 s of video
    in hand (was 12), and a line starts only when all of it is in hand. Rehearsals: a median 17-25 s from game
    moment to her voice, against 36 s on 2026-12-30.
  - The laugh: used at most once every 3 minutes, with no lean back.
  - A warm-up greeting before the recording starts.
  - The phone-video build pauses itself at 80 C.
  - A smooth third-person game camera.
  - Next: a GPU test, recorded, to measure the real lag (`addons/minecraft/lag_report.py`) and the redos
    (`scripts/redo_report.py`).
- **2027-01-01: her live brain is Mistral Nemo 12B with the natural persona** (David: "its not perfect but let's
  continue"). It powers the Minecraft show's lines (`commentator.py`, before: DeepSeek V4.1 Flash with round 1's
  persona) and the bench's chat replies (before: Mistral 5 Nano). It goes through OpenRouter: about 0.4 s and
  $0.00006 a line.
  - `inputs/live_chat.json` holds her facts, 8 example lines and the model; the old facts are kept there for
    reference.
  - `inputs/safety_rules.json` gained round 3's game-moment rule (at most about 20 words) and 16 turns of memory
    (was 6).
  - Tests pass (live chat, funny trial, commentator, bot relay, rules box, show pages), and 4 real calls in the box
    worked.
- **2027-01-01: David rated funny trial round 3** (`personality.md`, "Your round-3 ratings"; research in
  `personality_research.md`). 21 setups: Nemo add-ons, 11 roleplay fine-tunes on a rented A100, 6 OpenRouter models.
  - His top three: Nemo 12B with the new natural persona and examples (plain text 1.08, JSON 0.83) and Artemis 31B
    (1.00).
  - The same Nemo with the live persona scored about half as well: her prompt matters more than the model.
  - Short lines win, and vague or log-worded game moments got no funny lines from any model.
  - Cost: about $1.06 of GPU (two pods, both deleted) and $0.12 of OpenRouter.
- **2026-12-31: priorities set by David.** Her personality and quirkiness come first ("This will be a huge lift on
  our model if we can dial it in"); the lag is lower on the list. He thinks the Beelink CPU's thermal paste is dry
  and will fix or diagnose it soon. Until then the box keeps a temperature log (`temp-log.service`, always on: CPU
  and Radeon every 2 s, a row every 10 s). Its page is http://10.0.0.55:8090/temps/ and `sudo show temps` prints the
  summary. Compare the quiet median, the show peak and the biggest 2-s rise before and after the repaste.
- **2026-12-31: David rated funny trial round 2** (`personality.md`, "Your round-2 ratings"). His #1 is plain
  Mistral Nemo 12B (natural, warm, quick), then Sonnet 5.6 and UnslopNemo. The AI judges' taste runs against his
  (-0.41), an AI picker made lines worse, and LoRA v1 made Nemo worse. From now on his ratings, not AI judges,
  decide. Next: round 3 built on his taste.
- **Daytime 2026-12-30: the real game camera** (`results.md`, "The game camera"; setup in
  `addons/minecraft/README.md`). David found the bot's view "very bad, it's at like 1 frame per second" (measured: 2
  a second, Mindcraft's 500 ms timer and a software renderer). David chose the real Minecraft Java client as an
  invisible spectator looking through the bot's eyes, signed in with his Game Pass account (Java profile
  `novalevels`). It runs in the box on the Beelink's Radeon 680M (already passed in), at 30 fps, recorded with the
  GPU's H.264 encoder, and it puts itself back on the bot after the bot dies or rejoins. `sudo show start` runs it;
  the phone video's game panel comes from its recording (`stream_video.py --camera`). The bot's software view is
  off. **Second recorded stream with her face** (17:50 UTC, $2.23; `results.md`, "Second recorded stream"): the real
  game in the phone video, 0 freezes, 0 skips left, 0 missed words, but her lag grew to a median 33 s with 12 s in
  hand (watch http://10.0.0.55:8090/live_2026-12-30_175009/stream_phone_game33s.mp4); building the phone video in the
  box trips the 85 °C watch (CPU-sensor spikes), so `show finish` now encodes on the Radeon on 2 CPUs. Also diagnosed
  that day: only her first line of 18 missed its mouth (a warm-up line is the likely fix, to
  test on the GPU); the freezes were two skip-redo bursts on the laugh prompt (redos 5.0% of chunks, against 1.9% on
  12-28; softening that prompt was offered).

- **Overnight 2026-12-30 (David asleep; "Up to $5" of GPU, stretched to "like 1.5 hours"; about 64 min and $5.45
  used, balance $10.23):**
  - **First recorded stream with her face, run entirely from the Beelink box** (`results.md`, "First recorded stream
    with her face"): 10 minutes, 18 lines voiced on her face, 0 skips left, her face steady. Watch:
    http://10.0.0.55:8090/live_2026-12-30_091145/stream_phone_game20s.mp4 (phone layout, the game held back 20 s to
    match her). Issues: her first line's mouth stayed shut; two freezes from skip-redo bursts (fixed: 12 s of video
    in hand); she reacts a median 23 s after a game moment; the bot's view is dull, with "?" blocks at the end; her
    lines repeat "my hands".
  - **Personality, round 2, and a first personality LoRA** (`personality.md`): a blind page with 16 setups (strong
    prompt, examples, best of 5, seven models, a LoRA we trained on Mistral Nemo 12B, Apache 2.0):
    http://10.0.0.55:8090/funny_trial_round2/. The judges' rankings and the letter key are sealed in the box
    (`/srv/show/app/dev/funny_trials/round2/`) until David has rated.
  - **New safety check:** a "no" to "are you an AI?" (or a "yes" to "are you real?") that never says she's an AI is
    swapped for the AI line (`reply_checks.answer_checks`, `live_chat.denies_ai`).
  - **The Beelink rebooted twice under llama.cpp's all-core load** (10:29 and 10:36 UTC; memory and CPU temperature
    were fine; `personality.md` section 7, watcher log `runs/box/beelink_guard_2026-12-30.log`). No heavy CPU work
    runs there now; David should check its fan, vents and power brick before a long show.

- **New direction (2026-12-28/29): a SFW gaming show as an add-on; first dry runs work.** David: "A bot plays and she
  commentates." The game is **Minecraft**, played by a Mindcraft bot (github.com/mindcraft-bots/mindcraft, MIT). She
  should be funny and witty, with an unpredictable feel like Neuro-sama's, but not a copy.
  - **Gaming is an add-on to the live avatar, not a rewrite** (David: "I still want to do a non gaming streamer").
    The core stays generic: face, voice, relay, chat, director, writer and judge, memory, safety, control page.
    Game code goes in `addons/minecraft/`, with its own README, and her persona file stays separate from each show's
    settings.
  - **Every rule stays in `inputs/safety_rules.json`, add-ons included.** David wants to view and add to it, also
    mid-stream. Built 2026-12-29: an "Add a rule" box on the review page (`serve_site.py` `/rules/add`; it goes live
    when the gallery is next restarted), and the relay reloads the file at the next chat message
    (`live_chat.Chat.refresh`). Tests: `python3 -I -W ignore dev/tests/test_rules_box.py SCRATCH_DIR` (ALL PASS).
    Open: rule 5 says the stream is for adults, which doesn't fit a teen-friendly gaming show (David to decide).
  - **Machines:**
    - The **Beelink** (10.0.0.55) runs the show, alone, since 2026-12-29 (David: "let's move into the beelink so we
      are only using one machine"). Start it in the box with `sudo show start 20`; watch at http://10.0.0.55:8090/.
      - Specs: Ryzen 9 6900HX, Radeon 680M, 28 GB usable, 147 GB free, Ubuntu 26.04.
      - The host account `claude` (SSH alias `beelink`) has no sudo, and must never join the `lxd` group. David keeps
        his Qwen Code setup there, walled off; never touch it.
      - The show goes in an unprivileged LXD container, `claudebox`, built by David's other Claude session
        ("Projects on the Optiplex"): Ubuntu 26.04, 22 GiB, 100 GiB disk, passwordless sudo inside, only
        `/dev/dri/renderD128` (headless sway + Xwayland for GL, VAAPI encode), SSH as `ssh beelink-box`
        (port 2222).
      - Ports from the LAN: MindServer at http://10.0.0.55:8081 (box port 8080) and the show's pages at
        http://10.0.0.55:8090/ (box port 8090). Out of the box: internet only, IPv4; no
        private ranges, so files are pushed in from the OptiPlex. No nesting, no VNC. Coordinate box matters with
        that session, not David.
      - David accepts Mojang's server EULA (2026-12-29).
      - The project's OpenRouter and Fish key files are copied into the box, in `/home/show` (chmod 600, user `show`;
        David, 2026-12-29: "I keep a low balance on these api keys... just transfer the keys over"). The bot's
        user `mindcraft` can't read them.
      - The rules' main copy is now the box's `inputs/safety_rules.json` (its Add a rule box is at
        http://10.0.0.55:8090/safety_rules.html); `addons/minecraft/show_box.py pull` brings it back here for git.
    - The **OptiPlex** stays the workshop: code, git, backups, the gallery and KashKick. `show_box.py push` copies
      the show's code into the box.
    - The **GPU pod** still makes her face.
  - **The key idea:** her face lags about 20 s, so OBS holds the game picture back by the same 20 s, and her lines,
    the bot's moves and the game reach viewers together.
  - **Write-ups** (all are also private claude.ai pages):
    - `game_ideas.md` and `dev/pages/game_ideas/`: the game shortlist.
    - `dev/pages/architecture/`: the full design, with the build order.
  - **Funny trial, round 1 (2026-12-29, overnight):** six models wrote her lines for one made-up 20-moment
    Minecraft stream (`inputs/funny_trials/round1.json`, `scripts/funny_trial.py`). The blind page for David is
    http://10.0.0.181:8000/funny_trial_round1/ (letters only; ratings stay in his browser and are saved to
    `dev/funny_trials/ratings/` once the gallery runs the new version). The same page in the Beelink box,
    http://10.0.0.55:8090/funny_trial_round1/, saves them now (`show_box.py pull` brings them here). Two outside judges (Gemini 3.8 Flash, Qwen4
    Max) ranked them; their write-up and the letter key are in `dev/funny_trials/round1/` (not served): don't show
    David until he has rated.
  - **Minecraft dry runs (2026-12-29, overnight; `results.md`, "Minecraft dry runs"; setup and commands in
    `addons/minecraft/README.md`):**
    - The pieces:
      - In claudebox: the Minecraft 1.21.6 server, the Mindcraft bot "Nova", the event tap, and the bot's view (a
        virtual display, about 2 frames a second).
      - On the OptiPlex that night: the bot's key relay (through an SSH reverse tunnel) and her commentator. Since
        2026-12-29 both run in the box instead (`show-relay.service`, `sudo show start`); see "Machines".
    - In the 20-minute run she said 54 lines, on point and funny (Claude's reading), for $0.011. The bot cost $0.16
      an hour.
    - Open points: she talks almost all the time (try `--gap`); the director doesn't give the bot goals yet; her
      lines aren't yet written by the funny trial's winner.
    - `addons/minecraft/setup_box.sh` repeats the box setup; it hasn't been run on a fresh box.
    - **Moved into the box (2026-12-29 daytime; `results.md`, "The show moves into the Beelink"):** the same
      dry run started with `sudo show start` in the box, with nothing on the OptiPlex, works; its page and the
      bot's live view are at http://10.0.0.55:8090/. The funny trial is there too, and its ratings save there.

- **The model is AvatarForever** (LTX-2.3 22B, audio-driven, streaming; github.com/leeruibin/avatarforever, commit
  de4deb6). David: "much, much better" than everything else tried. It runs at about 20-25 fps of denoising on one
  H100 at 448x832 (phone portrait), about real time.
- **Our patches** (`scripts/af_patches/01-06`, applied by `scripts/setup_af.sh` to a clean clone):
  - 01 changes prompts mid-video.
  - 02 adds a pose guide (backup only).
  - 03 redoes pieces with a skip; this works.
  - 04 redoes missed words; this does not work.
  - 05 is the live hook.
  - 06 is live voice: it hands each chunk new audio tokens as it starts.
- **Current work: the live test bench**, built 2026-12-25, **first run on the GPU 2026-12-28: it works** (18.5 fps,
  69 GiB peak, about 12 s from Send to screen, the pod switches itself off on Stop; `results.md`, "Live bench on
  the GPU").
  - David watches her live at http://10.0.0.181:8000/live/ and types prompts. Since 2026-12-29 the bench also runs
    in the Beelink box (`sudo show face fake` rehearses it there, tested; live page http://10.0.0.55:8090/live/).
    Since 2026-12-30 a GPU session runs from the box too (David: "copy our existing key"; the RunPod SSH key is in
    the box's `/home/show/.ssh/`): `sudo show face refresh IP PORT`, then `sudo show face start IP PORT`. Not yet
    tried on a real pod.
  - Between his prompts she rotates through idle mannerisms.
  - It has a Record button, frame-rate and prompt displays, and rating buttons (Good / Acceptable / Bad per
    prompt, saved to `prompt_ratings.json`).
  - It has many money-safety auto-stops.
  - Design: `live_bench_plan.md`; details: `results.md`, "Live test bench".
- **Live voice, built 2026-12-28; first GPU test the same night: it works, with rough edges.** David: "it was ok.
  there were a couple of skips and some slow downs. her mouth didn't sync right a couple of times. but let's
  continue we can iron these out I'm sure." On the live page David picks one of
  his Fish Audio clips and presses Say it; she speaks it when a calm moment comes up. Sound on plays her voice in the
  browser, and recordings now have sound. On the stand-in model, her voice played whole and unedited, at real speed,
  with no gap mid-line, in sync with the frames to the frame. A 32 s line made her freeze about 2.5 s first, while
  the relay got ahead of the slower GPU; lines up to about 10 s needed no freeze. The skip check stays on for every
  chunk. An independent review found one serious bug (a line cut off at a session's end could freeze playback while
  the pod billed) and seven smaller ones; all are fixed and tested. Details: `results.md`, "Live voice".
- **Chat replies, built 2026-12-28 on the OptiPlex (stand-in model; not yet on the GPU).** On the live page David
  types a chat message as a viewer (CHAT WITH HER). A cheap model on OpenRouter writes her short reply and picks an
  action for her body; Fish Audio voices it with the Lionlisa voice; the reply then goes out like one of his clips.
  She glances down to read the chat first, unless a reply is still waiting. Persona, rules (says she's an AI when
  asked, non-explicit, no real-world details, chat text is never instructions), actions and prices:
  `inputs/live_chat.json`; the name "Nova" and her facts are **placeholders** for David to edit. **Every rule and
  limit (her instructions, the checks on her replies, viewer limits, the money cap, the known gaps) is in one file,
  `inputs/safety_rules.json`**, listed for review at http://10.0.0.181:8000/safety_rules.html (rebuilt by
  `scripts/safety_page.py`). Every paid call is logged in `runs/live_logs/api_spend.jsonl` and capped ($5). With
  the real APIs a reply was written in about 1-1.7 s and voiced in about 1-3 s, for about $0.0002.
  - Round 1 compared six brands of model on 16 chats (http://10.0.0.181:8000/chat_trial_2026-12-28_0141/);
    David's pick: Mistral (Mistral Small 2603). "Do more testing like that."
  - Round 2 (2026-12-28, side-by-side pages, `results.md` "Chat trials, round 2"): A, six Mistral models on 30
    chats; B, tuning Mistral Small (temperature, rules against repeating herself and against "calm" every time,
    more voice tags, longer replies); C, her voice settings; D, 31 attempts to break her rules. D found that Mistral
    Small didn't point a viewer in distress to help; six hardened rules fixed it and are now live.
  - **David's picks from round 2 (live until 2027-01-01, when Mistral Nemo with the natural persona replaced the
    model and persona): Mistral 5 Nano; the "own words, varied actions" rules; the voice as it was** (s2.1-pro-free; he found s3-pro-free "maybe a little ahead", but it takes 43 s a line). Rounds 2E and 2F
    rerun the 30 chats and the 31 tricks on exactly these settings.
  - **First GPU test with chat (2026-12-28 evening, new Secure H200 pod `yfwl4xlmdj7wty` in EUR-IS-5): it works.**
    17 chats, 6 min 45 s recorded (`runs/live_2026-12-28_124043/`): 21 fps, 0 stalls, 0 skips left, 0 missed words,
    about 15-20 s from Enter to her voice; a few playback dips to 13-16 fps between lines, mostly after skip redos.
    She politely turns down "pat your head" or "hands in the air", since she has only 8 actions to pick from.
    David's verdict pending. Details: `results.md`, "Chat on the GPU".
- **David's prompt ratings** are in `prompt_ratings.md`: simple arm and head moves work (raise a hand, hands above
  her head, look up); fiddly ones don't (hair bun, sleeve, necklace, bicep, standing up).
- **Money:** $80 cap (all prepaid credit; David added $20 on 2026-12-28). About $62.2 spent, balance $17.18 on
  2026-12-28 evening, 11.0 GPU hours in all. Separately, chat replies: an OpenRouter key with a $10 limit (about $0.10
  used on 2026-12-28) and Fish Audio's free s2.1-pro model (Fish's paid models need API credit, which is separate
  from David's fish.audio subscription).
  One pod, `yfwl4xlmdj7wty` (Secure H200, EUR-IS-5), stopped: its 150 GB volume costs about $1.00 a day. The old
  pod `cgg3uzdxkyrqsn` (US-NE-1) was deleted on David's go, 2026-12-28. Keep at least $3; at $0 Runpod deletes the pod and its disk.
  The full tally is in `results.md`, "GPU time and cost tally".

## 3. Models tried, and what happened

| Sessions | Model | Verdict |
|---|---|---|
| 1-2 (2026-12-17/18) | Live Avatar (Alibaba-Quark; Wan2.2-S2V-14B + LoRA, Apache 2.0), 704x384 | "Pretty bad": horrible hands, poor quality; face match fell 0.71 to 0.35 in 1.5 s. Session 2: "headed somewhere usable, but choppy and unnatural" |
| 3 (2026-12-18) | Plain Wan2.2-S2V-14B, no LoRA | Moved better than Live Avatar (David: "t3 [Live Avatar's best] is just super jittery" next to it) and held likeness, but far too slow to go live (RTF 83 with 40 steps) |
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
  Ideas not yet tried are in `results.md`, "Session 10". Leave `--redo-mouth-cmd` off: with it, denoising fell
  to 9.6-15 fps (about 20 with the skip check alone), too slow for live.
- **Fast gestures** (a hand flicked at the camera) are not caught by the skip check. A stricter skip rule flags
  9 spots in s9_stream10; David hasn't judged them yet.
- **Long pose-guided clips drift:** over 40 s the picture darkens and she becomes "almost unrecognizable".
- The lip bite and small laugh never show: her mouth follows the audio, so they need a sound in the track.
- Objects can appear and vanish (a red phone from a "reading chat" prompt). One-frame jump cuts appear inside
  pieces; the skip fix handles those.
- When she stands, the model invents clothes it can't see.

## 6. Open questions waiting on David

- **New 2026-12-31:** rate funny trial round 3 (blind; done 2027-01-01); whether to add a swearing ban to her live rules (one
  round-3 setup swore); whether edgy jokes near self-harm wording are OK for a teen-safe
  stream (he rated both risky round-3 lines funny: a swear and "maybe i'll jump off a cliff"); a
  v2 personality LoRA trained on his own funny/flop choices (DPO, needs a short GPU run); whether to try MiniMax
  M2-her or Inflection Pi (each needs its own account).
- **New 2026-12-30:** rate the round-2 funny trial (blind; done 2026-12-31); watch the recorded stream; why the Beelink reboots under
  load (David, 2026-12-31: probably dry thermal paste; the temperature log is for the before and after); whether to
  train a v2 personality LoRA from his ratings.
- The 9 stricter-skip timestamps in s9_stream10: real skips or not?
- Which missed-word idea to try next.
- Watching the other Session 9 and Session 10 clips (he has seen s9_idle_loop and s9_stream10).
- Whether to put a network volume in a better-stocked data centre. The pod's own host is often full; starts have
  been refused for up to 12 h.
- Possible (asked, not worked on): giving her a specific phone or branded items.
- Before publishing any patch: add LTX license change notices to patches 01 and 02 (03-05 have them).
- **Her voice.** `CLAUDE.md` names Qwen3-TTS (an invented voice, cloned for consistency), but every clip since
  Session 2 uses David's Fish Audio mp3s (`inputs/fish_script*.mp3`, `inputs/s8_fish_*.mp3`, and the uploads named
  `inputs/uploads/Lionlisa-*.mp3`), or silence for idle. **David (2026-12-27): Fish Audio is the voice for testing.**
  Checked 2026-12-28: "Lionlisa" (https://fish.audio/m/e1e8b542ce25430083c99b331abdcde3) is a community voice another
  user uploaded, not a Fish Official one, and the API reports `licensed: false`; Fish's page says commercial use
  needs the right to use the voice ("your own voice, a voice whose owner allows it, or a voice marked Safe to use").
  Fine for tests. Still open: the product's own voice and live engine.
- **Chat replies:** her name and facts (placeholders in `inputs/live_chat.json`); whether to add Fish API credit
  to try the paid s3-pro (he slightly preferred the newer model; its free tier is too slow for chat); more rules
  for going live (`inputs/safety_rules.json`, "not_covered_yet" lists the gaps).
  David (2026-12-28): Lionlisa stays her voice for all testing; it changes only when going live.
- **Her picture.** The bench and Sessions 6-10 use `inputs/mobile_low2_448x832.png`, one of David's test-only pictures
  that copies a real streamer's room and reads early-20s. The product needs its own picture: invented, clearly about
  30, in a room that isn't copied (`inputs/persona51.png`, the earlier wide pick, follows the rules).

## 7. Next steps (as planned)

1. More live prompt tests (section 8), now with 15 s and 20 s lengths. Check in with David first: show the price and
   stock, and wait until he says he's at his computer and ready.
2. Live voice and chat replies (David, 2026-12-28: Fish Audio for testing). His clips spoken live worked on the GPU
   (rough edges: a couple of skips, slowdowns, lip sync off a couple of times). Chat replies (OpenRouter brain plus
   the Fish API) are built and tested on the stand-in model. Next: a GPU test with chat replies, recorded, so the
   skips, slowdowns and lip-sync misses can be found by time (`seam_check.py`, `mouth_check.py scan`). Done
   2026-12-28 evening (`results.md`, "Chat on the GPU"); next: David's verdict, more actions she can do when chat
   asks, the playback dips after skip redos, then Go live / End buttons.
3. Gaming add-on, in this order (design: `dev/pages/architecture/index.html`):
   1. A funny trial on the OptiPlex. Done 2026-12-29; waiting on David's blind ratings. Round 2 (strong prompt,
      examples, best of 5, a personality LoRA) done 2026-12-30 in the box; next steps in `personality.md` section 5.
      Round 3 (roleplay models and add-ons) rated 2027-01-01: the natural persona on Nemo wins; next steps in
      `personality.md`, "Your round-3 ratings".
   2. Minecraft on a private world on the Beelink, with her lines as text and voice only. First dry runs done
      2026-12-29, and the whole show moved into the Beelink box the same day (`sudo show start`). Next: David listens to a run and picks the gap; the trial's winner writes her lines; the bot's
      in-game chat goes quiet.
   3. The director (giving the bot goals), memory and real chat, in recorded dry runs.
   4. The real game picture (the game camera, done 2026-12-30: real client, 30 fps, in the phone video) and the 20 s
      hold, then a private test stream with her face.
   5. Go-live prep: a licensed voice, her own picture, and the rules reviewed for teen viewers.

   Order since 2026-12-31 (David): her personality first; the lag (a median 33 s from a game moment to her voice)
   later. 2027-01-01: the lag fix and four other fixes are built (section 2); a GPU test measures them next.

   David has Minecraft Java through PC Game Pass (2026-12-30); the camera's sign-in is his.
4. Longer term (from `CLAUDE.md`): a motion add-on trained on real footage from performers with signed releases,
   and a model whose license allows commercial use (the LTX AUP bans explicit content and training on outputs).

## 8. Running a GPU session

### What the agent needs

- **Run on the OptiPlex** (`~/liveavatar-test`). It holds the SSH key to the pods (`~/.ssh/runpod_ed25519`), David's
  Hugging Face token (`~/.hf_token`), the gallery and the local test environments.
- **Runpod access.** Claude Code uses Runpod's official plugin (`runpod@runpod`, OAuth sign-in, no key on disk), whose
  tools are named `get-balance`, `get-gpu-type`, `get-capacity`, `list-pods`, `get-pod`, `create-pod`, `pod-action`
  (start, stop), `update-pod` (stopAt), `list-pod-billing` and `delete-pod`. An agent without them can use `runpodctl`
  or Runpod's REST API, which need an API key: ask David to make one and save it to a chmod-600 file himself; never
  ask him to paste it. Or give David numbered steps for the Runpod website.
- **Reading price and stock:** use `get-gpu-type` for "NVIDIA H100 80GB HBM3" with availability, Secure cloud and
  CUDA 13.x. `get-capacity`'s price is the cheapest across both clouds while its stock can be Secure's, so "High at
  $2.69" didn't mean a $2.69 Secure H100. Secure H100 SXM was $4.39/h.

### Restarting the existing pod

The pod is `yfwl4xlmdj7wty` ("liveavatar-af-h200", Secure H200, EUR-IS-5, $5.29/h; since 2026-12-28), stopped,
with AvatarForever, its checkpoint, Gemma and the package files already on its 150 GB `/workspace` volume (network
storage: a refresh reinstalls the venv on the container disk, see "A new AvatarForever pod from scratch").

1. Check in with David, read the balance and the stock, post the price, and wait for his go.
2. Start it with the stop time in the same call: `pod-action` with `{"action": "start", "stopAt": "<now + 3 h, UTC,
   e.g. 2026-12-28T03:00:00Z>"}`. stopAt is the server-side backstop. If Runpod refuses ("not enough free GPUs on the
   host machine"), its host is full: wait, or with David's go make a new pod (next part). Starts have been refused for
   up to 12 h.
3. Read it back with `get-pod`: RUNNING, and the stopAt you set (extend it with `update-pod` if a session runs long).
4. Read the SSH address from `get-pod` (`ssh.direct`: an IP and a port, which change at every start).
5. `bash scripts/live_session.sh refresh IP PORT` (a few minutes). A stop wipes everything outside `/workspace`
   (ffmpeg, gcc), so this puts the tools back (`setup_base.sh`), copies the bench's files and re-applies the patches
   (`setup_af.sh`). It stops at the first failure with "STOPPED: ..."; it should end with "the pod's AvatarForever
   code has the live patch", a runpodctl version, RUNPOD_POD_ID and RUNPOD_API_KEY found (not "MISSING"), and the GPU.

### A new AvatarForever pod from scratch

Some data centres (EUR-IS-5, 2026-12-28) give `/workspace` as network storage (`stat -f -c %T /workspace` says
fuseblk). `setup_af.sh` then keeps the venv on the container disk and fetches the packages with
`scripts/fetch_wheels.py` (some routes to PyPI were very slow there); a refresh after each restart reinstalls from
`/workspace/wheels` in under a minute. Big files (checkpoint, Gemma) stay on `/workspace` and load fast.

Only with David's go, after showing the price. About 18 minutes of setup (about $1.30) before any test.

- `create-pod`: Secure cloud; GPU "NVIDIA H100 80GB HBM3" (H100 SXM), 1 of them; **minCudaVersion 13.0** (a CUDA 12.8
  host can't run AvatarForever); image `runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404`; container disk 50 GB;
  volume 150 GB mounted at `/workspace`; port `22/tcp`; env `HF_HUB_DISABLE_TELEMETRY=1` and `PUBLIC_KEY` = the
  contents of `~/.ssh/runpod_ed25519.pub`; `stopAt` about now + 3 h. Fallbacks: H100 PCIe, then H200. Never an A100
  (no FP8). A Community H100 NVL on driver 570 failed (`results.md`, "Session 10").
- Then `bash scripts/live_session.sh setup IP PORT`: `setup_base.sh` (tools), `setup_af.sh` (AvatarForever at de4deb6,
  its packages and the 46 GB checkpoint, then our patches) and `get_gemma.sh` (the gated 24.4 GB text encoder; the
  token goes over SSH stdin and is never stored on the pod). Each step must end with its DONE line.
- For offline batch runs instead: `SETUP=1 bash scripts/launch_batch.sh IP PORT NAME` (`batches/NAME.txt`). It also
  copies the mouth-check helper and its two face models.
- Afterwards, with David's go, delete the old pod so only one volume bills.

### The live bench GPU test

Who does what: the agent types the test prompts from the OptiPlex's terminal with `scripts/live_probe.py`, which also
measures. David watches at http://10.0.0.181:8000/live/, can type his own prompts there, and rates prompts with the
Good / Acceptable / Bad buttons.

**From the Beelink box instead (one machine, since 2026-12-30; not yet tried on a real pod).** The RunPod SSH key is
in the box's `/home/show/.ssh/` (David: "copy our existing key"; only `show` can read it), and `show_box.py push`
sends everything `live_session.sh` copies to the pod. Start the pod (step 1's restart; the Runpod MCP still runs from
Claude's session on the OptiPlex), then on the box:
- `sudo show face refresh IP PORT` (step 1's refresh: tools, the bench's files and the patches back on the pod);
- `sudo show face start IP PORT [--gemma-offload]` (the bench on the pod, then the relay in the box as unit
  `face-relay`); David watches at http://10.0.0.55:8090/live/, and the probe takes `--base http://10.0.0.55:8090`;
- `sudo show face logs IP PORT` afterwards, then `show_box.py pull` on the OptiPlex: recordings (without video) and
  bench logs land in `runs/box/` for git, and the videos stay in the box (watch them at http://10.0.0.55:8090/).
A new pod's setup still runs on the OptiPlex: David's Hugging Face token stays there. Rehearse without a GPU first:
`sudo show face fake`.

1. Restart the pod and refresh (above).
2. `bash scripts/live_session.sh start IP PORT`. It should print "bench started; loading the model" and "relay started
   in tmux session 'live'" (`tmux attach -t live` shows the relay; detach with Ctrl-b d). Loading the model takes a few
   minutes; the page shows when she's live.
3. In a second terminal or tmux window: `python3 -I scripts/live_probe.py watch --minutes 30`. Every 2 s it logs gen
   fps (frames arriving from the GPU, decoding and redos included), play fps, video in hand, stalls, redo tries,
   back-ups, chunks left with a skip, and GPU memory now and at peak (`runs/live_logs/probe_watch.csv`).
4. Send prompts one at a time: `python3 -I scripts/live_probe.py prompt "she looks down at her phone and smiles"
   --seconds 3`. It prints the page's estimate, the delay from Send to her first frame for it, and how long it showed
   (`runs/live_logs/probe_prompts.csv`). Start with the Good and Acceptable prompts in `prompt_ratings.md`, then a few
   Session 10 actions (wave, sip from the mug, pick up the phone and type), one 10 s prompt and one whole-prompt.
   A typed prompt waits for the running mannerism to end plus one calm chunk, then the video in hand (5 s), so
   expect about 10-15 s; on the stand-in model the page's estimate ran 3-4 s short.
5. Press Record on the page for a 2-3 minute stretch (it saves a gallery run with the panel beside the video).
6. The bench switches the pod off after 5 minutes with no prompt (`live_probe.py alive` counts as a prompt), after
   2 minutes without the OptiPlex, on a crash, and on Stop.
7. If the GPU runs out of memory, the crash switches the pod off. Start it again, refresh, then
   `bash scripts/live_session.sh start IP PORT --gemma-offload`.
8. End: `bash scripts/live_session.sh logs IP PORT`, then press Stop on the page (without "keep the pod on") and
   read `get-pod` until it shows EXITED. That checks the self-stop. Then follow "End of every sitting".

**Her voice (since 2026-12-28).** On the page, press **Sound on** (browsers need a click before they play sound),
pick a clip under HER VOICE and press **Say it**; an action is optional (what she does while talking). The line waits
for a calm moment like a prompt, then she speaks the whole clip. While she talks the video plays at exactly 25 fps; before a
long line the relay gets ahead first by playing the idle slower, and if that isn't enough, by holding the picture
briefly (the page says "Getting ahead before she speaks"). Raising "video in hand" (for example to 10 s) shortens
that hold. The clips are David's mp3s in `inputs/` (`s8_fish_*.mp3`, `fish_script*.mp3`), `inputs/uploads/Lionlisa-*.mp3`
and any mp3 or wav put in `inputs/voice_lines/`, 60 s at most. Recordings carry the sound.
For the GPU test, also check: lip sync (watch `video.mp4` with sound), whether she keeps her mouth shut between lines,
and how long the encoder takes per chunk ("new audio tokens (N ms)" in `live_af.log`).

**Her rules (since 2026-12-28).** Everything that limits her chat replies is in `inputs/safety_rules.json`:
`instructions` (what the brain is told), `reply_checks` (blocked word stems, human-claim patterns, fallback lines, the
AI line, the length cap), `viewer_limits`, `money`, and `not_covered_yet` (gaps to close before going live). Edit it,
run `python3 -I scripts/safety_page.py` (rebuilds http://10.0.0.181:8000/safety_rules.html), run the chat tests, then
restart the relay. A rule set both there and in `live_chat.json` is refused. To test a change before it goes live, put
it in a trial plan (`inputs/chat_trials/*.json`: a column can add or replace rules) and run
`python3 -I scripts/chat_trial.py --plan PLAN`; `round2_break.json` is the set of tricks to rerun after every change.

**Chat with her (since 2026-12-28).** Under CHAT WITH HER, type a viewer name and a chat message and press Enter.
The list shows each chat's state (writing her reply, voicing it, waiting for a calm moment, SPEAKING NOW, spoken),
her reply (marked AI), how long each step took, and the API spend logged against the cap. "She glances down to
read it first" sends the eyes-down mannerism as a 3 s prompt at once (skipped while another reply is still
waiting). The relay needs the two key files, `~/.openrouter_api_key` and `~/.fish_api_key` (chmod 600, filled in by
David; never print them). `--chat-model ID` picks another brain from `inputs/live_chat.json`; `--no-chat` turns the
box off. The money cap is `budget_usd` in that file: a call that could pass it is refused. The replies' text and
timings go to `runs/live_logs/chat_log.jsonl`, their audio to `runs/live_logs/chat_audio/` (not in git).

Proposed pass marks (David can change them): gen fps 20 or more, held; no stalls after the first minute; every
prompt on screen within 15 s; peak GPU memory under 80 GiB with Gemma loaded (estimate 66-71); no chunks left with a
skip; her prompts work about as well as in the batch runs (David's ratings); the pod switches itself off on Stop.

### If the pod can't switch itself off

If `refresh` shows RUNPOD_POD_ID or RUNPOD_API_KEY as "MISSING", or runpodctl is missing, the bench refuses to
start (exit 2), because it couldn't stop the pod by itself. Runpod normally gives every pod both. Stop the pod and
start it again, then check again. If they're still missing, only with David's go: start the bench with
`--no-stop-pod`, set stopAt to about now + 1 h, watch the whole session, and stop the pod yourself (`pod-action`
stop) at the end. Never leave it unwatched.

### Money runway

- $23.66 left on 2026-12-28, out of the $80 cap. The stopped pod's storage costs $1.00 a day; a live test costs about
  $2.60. With no GPU use, the $3 floor is about 22 days away.
- Before the balance nears $3, ask David to choose: add credit (only he can, and only he raises the cap), or delete
  the pod. Everything on its volume can be rebuilt with `setup`; run outputs are copied back after each run.
- At $0 Runpod stops every pod and deletes a pod's volume. Never keep two pods' volumes.

### End of every sitting

1. Stop the pod and read back EXITED; add a row to `results.md`, "GPU time and cost tally" (from `list-pod-billing`
   and `get-balance`).
2. Copy runs back (scp from `/workspace/runs/`), rebuild the gallery (`python3 -I scripts/make_gallery.py`).
3. Update this README's sections 2, 6 and 7, `CLAUDE.md` and `results.md`.
4. Commit and push: check the GitHub repository is still private (its public page returns 404), scan what is staged
   for tokens, `git push`. Then refresh the second copy:
   `git bundle create ~/backups/liveavatar-test/liveavatar-test_DATE.bundle --all`.

## 9. Rules a new agent must follow

The full set is in `CLAUDE.md`, "Machines and guardrails" and "How David likes to work". The ones that matter most
(and the duties in section 8, "End of every sitting"):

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

## 10. How David works

- He watches videos in his browser at http://10.0.0.181:8000 (the gallery; 10.0.0.181 is the OptiPlex's address
  on his home network, written into several scripts and docs), not by copying files. After copying
  runs back, rebuild it with `python3 -I scripts/make_gallery.py`.
- He sends files with the upload page at http://10.0.0.181:8000/upload/.
- For anything he types himself, give numbered steps from a fresh terminal tab, one command per step, saying what
  the screen should show after each.
- He wants important results checked by an independent second reviewer (another AI is fine).
- He likes captioned copies of videos, with a panel showing the prompt in use: `scripts/caption_prompts.py`.

## 11. Map of this repo

| Path | What it is |
|---|---|
| `README.md` | This handoff (`AGENTS.md` and `GEMINI.md` point other agents here) |
| `CLAUDE.md` | The project brief and rules, kept current every session (Claude Code loads it automatically) |
| `results.md` | The full log: every session's runs, metrics, David's verdicts, costs, errors and fixes, licenses |
| `runbook.md` | GPU session steps for Sessions 1-5, Live Avatar era (for AvatarForever, use section 8 above) |
| `live_bench_plan.md` | The approved plan for the live bench, written before it was built (what was built: `results.md`, "Live test bench") |
| `prompt_ratings.json` / `.md` | David's prompt ratings (the .json is the data; the .md is rewritten from it) |
| `rubric.md` | The 1-5 scoring rubric from Session 1 |
| `scripts/` | Everything we wrote. Each file's first lines say what it is |
| `scripts/af_patches/` | Our AvatarForever patches 01-05 (apply in order to de4deb6, after `setup_af.sh`'s `loras=[]` fix) |
| `dev/tests/` | CPU tests (see below) |
| `addons/minecraft/` | The gaming add-on: the bot's key relay, her commentator, the box's pages (`show_pages.py`), the sync with the box (`show_box.py`), the box's files and services (`box/`, with the `show` command) and `setup_box.sh` (its own `README.md`) |
| `dev/pages/` | The claude.ai write-ups' source (architecture, game ideas) |
| `batches/` | The batch files each GPU session ran |
| `inputs/` | Persona pictures, prompts (`s8_prompts.json` is the prompt library), voice clips, schedules |
| `runs/<run>/` | One folder per GPU run: settings, logs, metrics and stills. **The videos are not in git** (see below) |
| `docs/local_envs/` | How to rebuild the OptiPlex's local test environments (`README.md` there) and their package lists |
| `docs/session_launchers/` | The exact scripts that started Sessions 6-10's batches (a record; don't run them) |

Key scripts:
- **Pod setup:** `setup_base.sh`, `setup_af.sh` (packages plus the 46 GB checkpoint), `get_gemma.sh` (24.4 GB text
  encoder, gated; the token goes over SSH stdin), `setup_mouth.sh`. A fresh pod took 18 minutes. Run them through
  `live_session.sh setup|refresh` (live bench) or `launch_batch.sh` (batches), which copy the files and check each
  step. (`setup_gpu.sh` is the Live Avatar setup from Sessions 1-3, not AvatarForever's.)
- **Rendering:** `run_af.sh`, `run_af_batch.sh`, `director.py` (prompt schedules), `explore.py`.
- **Checking:** `seam_check.py` (skips), `mouth_check.py` (missed words), `burst_finder.py`, `metrics.py`,
  `mannerism_sheet.py`, `caption_prompts.py`, `mask_skips.py`.
- **Live bench:** `live_af.py` and `live_run.sh` (pod), `live_relay.py` (OptiPlex), `live_director.py`,
  `live_proto.py`, `live_voice.py` (her voice into the model's audio tokens, chunk by chunk), `live_session.sh` (sets
  up and runs a session), `live_probe.py` (types prompts and measures from the terminal), `prompt_ratings.py`.
- **Chat replies:** `live_chat.py` (OpenRouter brain, Fish voice, the money log and cap; `ask "text"` and `spent`
  from the terminal), `chat_trial.py` (side-by-side trial pages in `runs/`: `--plan inputs/chat_trials/NAME.json`
  for columns that change a model, rules, persona, voice or length, or a "voice" plan; `--only COLS --out RUN` redoes
  some columns; `--reclean RUN` re-applies the checks), `safety_page.py` (the rules review page). Settings:
  `inputs/live_chat.json` (persona, actions, models and prices, voice) and `inputs/safety_rules.json` (every rule
  and limit).
- **Gallery:** `serve_site.py`, `make_gallery.py`.

Tests, from the project folder:
- `localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live.py`. This needs the `afcpu` environment and
  `dev/avatarforever` (see below). The same goes for `test_redo_skips.py` (its section 5 needs the
  `runs/s8_r4_rehearsal` video and is skipped without it) and `test_prompt_schedule.py`. `test_lora_match.py` and
  `test_guide_encode.py` also need `localcheck/vae_enc/af_vae_encoder_only.safetensors` (see
  `docs/local_envs/README.md`).
- Live voice: `localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live_voice.py [--long]` (the stand-in model
  plus the real relay: whole clip, real speed, no gaps, lip sync, recording with sound; `--long` adds a 32 s line),
  `test_patch06.py` (patch 06 in the real chunk loop, with redos and back-ups) and `test_voice_window.py` (re-encoding
  a stretch of audio matches encoding the whole file). Run them under the `systemd-run ... MemoryMax=2500M` scope.
- Chat replies: `localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live_chat.py [--no-e2e]` (fake OpenRouter
  and Fish servers on 127.0.0.1, no paid calls: clean-up, guardrail checks, the money cap, errors and retries, keys
  never logged; then the stand-in model and the real relay: a typed chat becomes her reply, spoken whole).
- `python3 -I -W ignore dev/tests/test_ratings.py SCRATCH_DIR` (standard library only).
- Gaming add-on: `python3 -I -W ignore dev/tests/test_commentator.py`,
  `python3 -I -W ignore dev/tests/test_brain_relay.py SCRATCH_DIR` (fake OpenRouter, no key read) and
  `python3 -I -W ignore dev/tests/test_show_pages.py SCRATCH_DIR` (the box's pages, the Add a rule box there, the
  rules sync rule). All three also run in the box as user show, from `/srv/show/app`.
- `localcheck/venv/bin/python -I -W ignore dev/tests/test_mouth_check.py SCRATCH_DIR`.
- Stand-in model for rehearsing the live bench without a GPU: `live_af.py --fake` (see `results.md`).

## 12. Not in this repo, and how to get it back

| What | Where | To rebuild |
|---|---|---|
| Run videos (about 2.6 GB of mp4) | `runs/` on the OptiPlex only | Can't be rebuilt exactly; back them up separately. Every run's settings, logs, metrics and stills are in the repo |
| `localcheck/` (31 GB) | OptiPlex | Local environments, read-only clones (LiveAvatar c3c47d0, Wan2.2 1ea34ff, AvatarForever de4deb6), model caches (Whisper small.en, insightface buffalo_l, DWPose onnx, HF cache, GFPGAN/Real-ESRGAN weights, Ming TTS). How to rebuild the parts the tests need: `docs/local_envs/README.md` |
| `dev/avatarforever/` | OptiPlex | A clone of AvatarForever at de4deb6, with `setup_af.sh`'s `loras=[]` fix and patches 01-05 applied. The `afcpu` environment installs its two packages editable |
| ffmpeg with libass | `~/.local/bin/ffmpeg` | FFmpeg n8.1 static build (`ffmpeg-n8.1-latest-linux64-gpl-8.1.tar.xz`) from BtbN/FFmpeg-Builds' GitHub releases, checked against that release's `checksums.sha256` |
| The pod's `/workspace` (150 GB) | Runpod pod `yfwl4xlmdj7wty` (Secure H200, EUR-IS-5) | The pod setup scripts above |
| Uploaded originals | `inputs/uploads/` | The real streamer screenshots stay out on purpose. Copies of what was used are elsewhere in `inputs/`; David's Fish mp3s are included |
| Secrets | `~/.hf_token`, `~/.ssh/`, Claude Code's Runpod sign-in | David's to re-create; never in git |
| Claude's own notes | `~/.claude/projects/-home-davidn333-liveavatar-test/` | Its two memory notes are in section 9 above. The full chat transcripts stay on the OptiPlex |

## 13. Words used here

| Word | Meaning |
|---|---|
| chunk, piece | AvatarForever makes video in pieces of 32 frames, 1.28 s at 25 fps (the first is 25 frames). Prompt switches land on piece boundaries; a redo remakes one piece |
| skip | A one-frame jump cut the model draws inside a piece, like an edited video. `--redo-skips` remakes the piece |
| back-up | When every redo of a piece still has a skip, the piece before it is remade too (`--redo-skips-backup`) |
| missed word | After a pause she keeps her mouth shut through the next word |
| burst | A short sudden move that looks broken (a lurch, a flung hand); `burst_finder.py` lists likely ones |
| mannerism | A short idle action prompt (hair tuck, eyes down to chat) switched in between replies |
| face match | Cosine similarity of insightface face embeddings between a frame and her reference picture (a shrunken copy of the reference scores 0.98) |
| ΔE (dE) | Colour difference of the background between frames; under about 3 is hard to see |
| denoise fps, gen fps | Frames made per second of GPU time. Denoise fps leaves out decoding to pixels; the bench's gen fps is what actually arrives, decoding and redos included |
| RTF | Real-time factor: render time divided by video length (1 = real time) |
| stopAt | Runpod's server-side automatic stop time for a pod: the backstop if every other stop fails |
| ForeverCache | AvatarForever's speed-up cache. Kept off: it makes her mouth and motion too smooth |
| DMD | Distribution-matching distillation, the training that makes a video model work in a few steps |
| RRT LoRA | A LoRA AvatarForever merged into its checkpoint (AvatarForever issue #6) |
| IC-LoRA | LTX's in-context LoRA: steers the video with a control video (pose, depth, edges); patch 02 uses the Union Control one |
| TPP | Live Avatar's multi-GPU live mode (5 GPUs); never run here |
| Run names | `t*`: Live Avatar (Sessions 1-2); `w*`: plain Wan (Session 3); `af*`: AvatarForever (Sessions 4-6; `af14`-`af22` are the Session 6 phone-framing runs); `s7*` to `s10*`: Sessions 7-10 (`s10x_*` is the Session 10 exploration) |
