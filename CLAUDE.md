# Live Avatar test: project brief

Handoff from a planning chat in the Claude app. Read this whole file before doing anything.

> **Current state and next step (2026-12-27): `README.md`**, sections 2 ("Where we are now"), 7 ("Next steps") and 8
> ("Running a GPU session": restarting or creating a pod, the live bench test, money runway, end-of-sitting duties).
> This file grew session by session: lower sections such as "Session 1's goal" and "Later stages" are history.

## The project

David is exploring an ethical live-streaming venture: an AI-generated persona that streams live on fan platforms (Fanvue is the likely home). The big technical problem is long-form AI video: flicker, identity drift, jitter and quality collapse over hours of streaming.

Ground rules he has agreed to:

- The persona is invented and clearly adult. No real person's face or voice, unless a performer has signed a paid release.
- All AI content is labeled as AI, including in chat.
- **Every test in this project is non-explicit.** Use a fictional test face and a stock text-to-speech voice.

Decisions so far:

- Strictly live. No library of pre-made video clips.
- About 7 seconds of response delay is acceptable (streamers pause before answering chat).
- The persona must move her body, not just her head.
- Live Avatar is the first model to test.
- **This first phase is for testing (David, 2026-12-17).** We can use licensed models to see what's possible: hosted services and restrictive licenses are OK while we test.
  - For market, we'll train a LoRA on, or adapt, a model whose license allows commercial use and changes.
  - The ground rules above still apply during testing, and so does each service's terms of use.
  - For every model tested, log its license and its path to market in `results.md`.
  - Focus for now (David, 2026-12-17): video quality first. Perfect lip sync can wait.
- **Motion control (David, 2026-12-21):** preventing and smoothing bad moves (calm pictures, face-tracking crops) won't be reliable. We need to choreograph her mid-stream or add a motion add-on. This is a research project for now, not going live. He'd like the work to be useful to the video-model community.
- **Ultimate goal (David, 2026-12-21):** a live avatar that's easy to control: ask her to dance, answer a chat question, or pick something up off the floor, with no drift in her image. Her audio and prompts are made on the fly.
  - Same day: she'll be a slow, relaxed streamer, with no crazy moves or wild action. Delay isn't a problem (streamers take a while to get to comments). Frame rate isn't a big deal: a low-light phone look at about 20 fps looks raw and good enough. The GPU still has to make frames at least as fast as the stream plays them.
  - Idle (David, 2026-12-21): when she isn't talking she must act natural (playing with her hair, biting her lip, tilting her head), and not the same way every time. Claude's proposal: one calm base prompt plus a menu of about 12 small mannerisms, switched in at random times through `--prompt-schedule`, with quiet stretches between them. (How she looks on silence: tested in Session 8, it works.)
  - **Direction (David, 2026-12-21): focus on prompts and voice; the pose guide is a backup.** Her not following prompts 100% looks more human, not robotic. What matters is how often short bursts happen (af14's lurch, af18/af19's wave at about 30 s, s7d's head-throw); slow fading (her hand drifting down, a gradual lean) is fine. Next test: no add-on, minutes of talking and idling, counting the bursts.
  - Session 8 prep (2026-12-21, on the OptiPlex): `scripts/director.py` builds prompt schedules (idle mannerisms, read-then-answer replies, a stream rehearsal with idle gaps) from `inputs/s8_prompts.json`; `scripts/burst_finder.py` lists moments that probably look broken (face lost, head jump, hand flung up, sudden whole-picture change; tuned on af14/af18/af19/s7, and it also found a jump cut in af19 at 17.8 s). Batch `batches/session8.txt`: idle runs i1-i5 ready; replies r1-r3 and the rehearsal r4 wait for David's three Fish clips (funny, serious, weird).
  - Fish Audio tags (docs read 2026-12-21): S2 and S3 Pro use square brackets, e.g. `[laughing]`, `[chuckling]`, `[sighing]`, `[soft tone]`, `[break]`, `[long-break]`; emotion cues go at the start of a sentence. The parenthesis style is S1's (S1 retires 2026-12-31). There is no breathing or humming tag.
  - **Session 8 (2026-12-22, $4.31 with the overnight follow-up 8b; 12 runs, no add-on): idle on silence works.** Details in `results.md` ("Session 8").
    - On silence her mouth stays shut, and she blinks, looks around and smiles. Five minutes of idle and a 5-minute rehearsal showed no drift in colour or light; the idle ended at face match 0.78 against 0.84 at the start.
    - Mannerisms that show: tuck, necklace, neck stretch (big), tilt, nod, and (in v2 wording, `inputs/s8_prompts.json`) chin on hand, looking aside, glancing down. The twirl only partly shows. The lip bite and the small laugh never show: her mouth follows the audio, so they need a sound in the track. Name a visible body action, not a state. Between replies in a rehearsal mannerisms show less than in pure idle.
    - Burst rate (Claude, from stills; David hasn't watched yet): idle about 0.8 a minute, talking about 1.7-1.9 a minute, most while laughing.
    - New kinds of break: a red phone appeared from "reading a chat message" and later vanished; one exposure jump (r2); and one-frame jump cuts, like an edited video (8 in all 12 clips, 4 in the 5-minute rehearsal).
    - Tools: `scripts/mannerism_sheet.py` (stills before, during and after each prompt) and `director.py --lengths`. A different seed with the same schedule gives different-looking mannerisms.
    - Peak VRAM grows with the number of prompts in a schedule (48.5 GiB with 71 prompts), because they are all encoded up front.
    - **David's verdict (2026-12-23):**
      - The replies are "very very good", with great emotion, and calm idle is natural.
      - **Skips are the main problem** ("fix it or mask it; ruins immersion"). His idea: freeze the picture or shake the camera when one happens, like a spotty connection.
      - Mannerisms: keep looking down at chat, the hair tuck, and the hair "brush" (asked as a twirl). Drop the lip bite, nod and twisting a strand.
      - **No face touching for now**; touching her body and the sigh are doubtful.
      - The list of mannerisms she responds to is in `results.md` ("David's verdict on Session 8").
    - The skips are not at the seams of the model's 1.28 s pieces: the model draws cuts inside a piece. Our scene line already has the README's "single continuous shot, no cuts" wording, so prompts alone won't stop them.
      - A one-frame change check (`scripts/seam_check.py`; run from the project folder with `localcheck/venv/bin/python -I scripts/seam_check.py RUN...`) finds the skips David saw.
      - The first second of every clip is anchored to the picture with her mouth shut, so start test audio after a second of silence.
    - **Direction (David, 2026-12-23): fix skips by redoing the piece, with a freeze as the backup.** Since delay is fine, each 1.28 s piece is checked before it airs; if it has a skip, the model makes it again with fresh noise.
      - Code read on the OptiPlex: the chunk loop in `packages/ltx-pipelines/src/ltx_pipelines/utils/autoregressive.py` keeps no cache between pieces, and each piece depends only on the pieces before it, its own starting noise, the prompt and the audio. A redo can therefore swap in new noise for that piece alone.
      - Freeze demo: `scripts/mask_skips.py runs/RUN` writes `video_masked.mp4` and `video_masked_captioned.mp4`. It holds the last good frame for 0.48 s over each skip while the voice keeps playing. The page links both copies.
    - **Session 9 (2026-12-23 overnight, $7.11, 7 runs): the redo works.** Details in `results.md` ("Session 9"). David hasn't watched yet.
      - Patch 03 (`scripts/af_patches/03_redo_skips.patch`) adds three options. Tests are in `dev/tests/test_redo_skips.py`.
        - `--redo-skips 3` checks each chunk with `mask_skips.py`'s rule and remakes it from fresh noise, up to 3 tries.
        - `--redo-skips-backup`: when all 3 tries fail, it remakes the chunk before too.
        - `--redo-skips-budget` caps the redo tries in a run (default 80).
      - With the back-up on, the 5-minute rehearsal went from 10 skips to 0. Reruns of r4 and the 5-minute idle went from 5 and 6 skips to 0. The 5-minute idle loop with only the kept mannerisms (`idle_sets.LOOP` in `inputs/s8_prompts.json`, which adds `hair_touch`) had 0.
      - The 10-minute stream (`inputs/s9_stream10*`, without the back-up) had 1 left, at the funny reply's start.
      - About 8 in 10 skips go on the first redo. Ones tied to the audio (the funny reply's first words) need the back-up.
      - Costs: denoising drops from 23.5 to about 20 fps, VRAM is unchanged, quality is not hurt.
      - Same seed means same video up to the first redo (`scripts/compare_redo.py OLD NEW`).
      - Moving the reading prompt earlier (`scripts/shift_reads.py`) didn't help.
      - The skip check doesn't catch fast gestures: at the funny reply's start she still flicks a hand toward the camera.
      - **David on s9_idle_loop (2026-12-23):** "Your skip fix works great!" Hair touch works great; eyes down and the smile work; hair tuck is OK. Head turn and tilt show only some of the time, but look good when they do and aren't important, so keep them. Twirling is out: the idle loop is now eyes down, hair tuck, hair touch, head turn and head tilt + smile. He hasn't watched the other Session 9 clips yet.
      - Drift: the 10-minute stream holds face match at 0.53-0.66 per minute with no downward trend (0.82 at the start, 0.73 at the end); the idle loop holds 0.68-0.80 throughout.
      - **David on s9_stream10 (2026-12-23):**
        - 192-194 s: "she reacts to the prompt too quick". Confirmed: fast hand moves at the twirl's start and at the switch back to calm.
        - 290.6 s: a small skip below the add-on's threshold. A stricter rule (change >= 3 and > 5x) flags 9 spots in the 10 minutes; David is judging their timestamps before it's built.
        - The 7.8 s freeze isn't noticeable; leave it.
        - **Missed words:** after a pause she sometimes keeps her mouth shut through the next word ("honestly" at 321 s; 6 in the 10 minutes). "It does ruin the immersion": fix it.
    - **Session 10 prep (2026-12-24, OptiPlex only): the missed-word check.** Details in `results.md` ("Session 10 prep").
      - `scripts/mouth_check.py` holds the rule: voice above -30 dB with the mouth below 0.035 for 0.3 s or more. `scan RUN` lists the missed words in a finished run.
      - Patch 04 (`--redo-mouth-cmd /workspace/scripts/mouth_helper.sh`) redoes those chunks like skips. The check runs as a helper in its own venv, because insightface needs numpy 1.x. On the pod that venv is `/workspace/mouthvenv`, made by `scripts/setup_mouth.sh` from `scripts/mouth_requirements.txt`. The two face models are copied from `localcheck/.insightface` and sha-checked; the helper never downloads.
      - Tests: `dev/tests/test_mouth_check.py` and section 8 of `test_redo_skips.py`. Run the mouth test with `localcheck/venv/bin/python -I -W ignore dev/tests/test_mouth_check.py SCRATCH_DIR`.
      - insightface's models are non-commercial: fine for tests, swap for market.
    - **Session 10 (2026-12-24, $6.75, new Secure H100 SXM pod `cgg3uzdxkyrqsn` in US-NE-1; the old pod's host was full for 12 h): exploration plus the missed-word test.** Details in `results.md` ("Session 10"). David hasn't watched yet.
      - AvatarForever needs a CUDA 13 host (`minCudaVersion 13.0`): a Community H100 NVL on driver 570 had to be deleted unused.
      - She can: pick up her phone and type, eat chips, sip from a mug, wave, face in hands, cover the lens and pull away, react to a game, and stand up, leave, come back and sit (face held). Partly: pointing (up yes, left/right unreliable, down weak), jumping jacks, a standing dance, the water bottle. She can't count on her fingers (an open hand whatever the number). When she stands, the model invents clothes it can't see.
      - **The missed-word redo doesn't work:** all 4 flagged words stayed missed through 6 tries each; 4 left against s9's 6, the difference being luck. They fall on particular words in David's clips. Ideas not tried: feed the model a louder or earlier copy of that word while the original airs (ask David), a talking prompt for the redo, or check whether the sound is a hum. The check also flags "mmm" (closed lips) as a miss.
      - Tools: `scripts/explore.py` builds the videos and plans game reactions from `inputs/s10x_spec.json`; `scripts/explore_post.py` makes `cards` (placeholder screenshots where she points) and `camstart` (the video from the last frame her hand covers the lens). The old Japan pod `ypj0juaqn3yowj` was deleted on David's go (2026-12-25 08:06 UTC); only `cgg3uzdxkyrqsn` remains, stopped, about $1/day of storage.
      - **The OptiPlex ran out of memory** from `mouth_check.py scan --measure` (it held a 10-minute video's frames at once; fixed to stream them, about 0.95 GB now). Run heavy local checks under `systemd-run --user --scope -q -p MemoryMax=2500M -p MemorySwapMax=0 ...`.
    - **Live test bench (David asked 2026-12-24, plan `live_bench_plan.md` approved; built and tested on the OptiPlex 2026-12-25; first GPU run 2026-12-28 works, `results.md` "Live bench on the GPU").** David watches her live at http://10.0.0.181:8000/live/ and types prompts (1/3/5/10/15/20 s; 15 and 20 added 2026-12-28; his prompts show in bold red); between his prompts she rotates the idle loop's mannerisms; his prompt waits for the mannerism to end plus a calm chunk. Record button (a gallery run with the panel beside the video), live prompt and frame-rate display. Details in `results.md` ("Live test bench").
      - Pieces: `scripts/live_af.py` (pod; patch `05_live.patch` adds the per-chunk hook), `live_director.py`, `live_proto.py`, `live_relay.py` (OptiPlex, port 8001, records), `serve_site.py` forwards /live/ (changed 2026-12-25, backup `serve_site.py.bak-2026-12-25`; the running gallery was restarted with it on David's go, 2026-12-27). `scripts/live_session.sh setup|refresh|start|logs IP PORT` runs a GPU session (`setup` for a new pod; `refresh` after every restart puts the tools back, since a stop wipes everything outside `/workspace`; `start IP PORT --gemma-offload` passes options to the bench); `scripts/live_probe.py` types prompts and measures delay, speed and VRAM from the terminal; `scripts/launch_batch.sh` starts offline batches; on the pod `scripts/live_run.sh` launches the bench.
      - Money safety (two independent reviews): the pod switches itself off after 5 min with no prompt, 2 min of silence from the OptiPlex, the Stop button, a crash, a model load over 15 min, or a frozen bench (launcher heartbeat check); exit code 10 (Stop with "keep the pod on") is the only way it stays on. stopAt stays the last backstop.
      - Tests: `localcheck/afcpu/bin/python -I -W ignore dev/tests/test_live.py` (ALL PASS); stand-in model: `live_af.py --fake`.
      - If the GPU runs out of memory (text encoder kept loaded, estimate about 66-71 of 80 GiB), rerun with `--gemma-offload`.
      - Video kept in hand: 5 s by default, set live with the page's slider (2-15 s). David (2026-12-25): raise it if playback pauses; he isn't worried about fast responses.
      - **Prompt ratings (David asked 2026-12-26; built 2026-12-27):** the live page lists the last 8 prompts she showed, each with Good (works) / Acceptable (doesn't always work or quite do what it should, but looks natural) / Bad (doesn't work at all). Clicks are saved at once to `prompt_ratings.json` by `scripts/prompt_ratings.py`, which also writes `prompt_ratings.md` and http://10.0.0.181:8000/prompt_ratings.html. **Check this file before choosing prompts.** It is seeded with David's earlier mannerism verdicts (Claude's reading; hair tuck's "OK" was read as acceptable). Tests: `python3 -I -W ignore dev/tests/test_ratings.py SCRATCH_DIR` (ALL PASS).
      - **GPU run (2026-12-28, about $2.35): it works.** Refresh 4.5 min, model load about 6 min, 18.5 fps made and played, 69.2 GiB peak with Gemma loaded, Send to screen median 11.9 s (10-18), 2 stalls at the end, 1 chunk left with a skip, Stop switched the pod off by itself. David typed 21 prompts and rated them (`prompt_ratings.md`). Next: more prompt tests with the new 15/20 s lengths; live voice (Fish Audio for testing). Check in first: price, stock, is he at his computer. The pod's host is often full: on 2026-12-28 it started on the 6th try, about 12 min.
      - **Live voice (built 2026-12-28 on the OptiPlex; first GPU test that night works, with rough edges; `results.md` "Live voice"):** David picks one of his Fish clips on the live page (Say it; Sound on to hear it). It queues like a prompt, and the bench writes it into the session's audio and re-encodes it (`scripts/live_voice.py`, patch `06_live_voice.patch`). The relay plays each frame's 40 ms of voice with the frame, at 25 fps while she talks, after building a lead (slower idle, then a short hold). The skip check stays on for every chunk (David: "its important"). Tests: `dev/tests/test_live_voice.py [--long]`, `test_patch06.py`, `test_voice_window.py` (afcpu env, ALL PASS). GPU test (2026-12-28, about $1.60): David said lines #9-#11; his verdict: "it was ok. there were a couple of skips and some slow downs. her mouth didn't sync right a couple of times. but let's continue we can iron these out I'm sure."
      - **Chat replies (built 2026-12-28 on the OptiPlex; stand-in model only; `results.md` "Chat replies"):** David types a chat message as a viewer on the live page; `scripts/live_chat.py` has a cheap model on **OpenRouter** (David's choice over a direct Anthropic key; **default Mistral 5 Nano with the "own words, varied actions" rules, David's picks from round 2, 2026-12-28**; round 1's pick was Mistral Small 2603); **since 2027-01-01 her live brain, for chat and the Minecraft show, is Mistral Nemo 12B with the natural persona and 8 example lines, David's pick after funny trial round 3** write her reply and pick an action, and Fish Audio voices it (free model `s2.1-pro-free`: Fish's paid models need API credit, separate from his subscription; **Lionlisa stays the voice for all testing**, David 2026-12-28). It then goes out like a clip. Persona, actions, models and voice are in `inputs/live_chat.json`; **her name ("Nova") and facts are placeholders David will edit**. **Every rule and limit is in one file, `inputs/safety_rules.json`** (David asked for one place to review and add rules, 2026-12-28; review page http://10.0.0.181:8000/safety_rules.html, rebuilt by `scripts/safety_page.py`; its `not_covered_yet` lists the gaps before going live). David likes side-by-side trial pages ("do more testing like that"): `scripts/chat_trial.py --plan inputs/chat_trials/*.json`; round 2 (`results.md` "Chat trials, round 2") compared Mistral models, settings, voice settings and 31 attempts to break her rules. Keys: `~/.openrouter_api_key` (key limit $10) and `~/.fish_api_key`, chmod 600; never read or print them. Every paid call is logged in `runs/live_logs/api_spend.jsonl`. **First GPU test with chat (2026-12-28 evening, new Secure H200 pod `yfwl4xlmdj7wty` in EUR-IS-5, $6.02): it works** (21 fps, 0 stalls, 0 skips left, 0 missed words, 15-20 s from Enter to her voice; `results.md` "Chat on the GPU"). EUR-IS-5's `/workspace` is network storage: `setup_af.sh` keeps the venv on the container disk and fetches packages with `scripts/fetch_wheels.py`. `scripts/chat_trial.py` compared six models on 16 test chats ($0.10; page http://10.0.0.181:8000/chat_trial_2026-12-28_0141/). Tests: `dev/tests/test_live_chat.py` (fake servers, no paid calls; ALL PASS). Next: a GPU test with chat, recorded.
      - **Lag fix and four others (2027-01-01, rehearsed without a GPU; `results.md` "Lag fix, laugh limit, warm-up line, heat pauser, smooth camera"):** lines start during a mannerism and don't wait for the face's delay or the pod's answer; 8 s of video in hand, a line starts only once all of it is in hand (`live_relay.py --line-lead whole`); the laugh at most once every 3 min (`min_gap_s`); a warm-up greeting before recording; `cool_run.py` pauses the phone-video build at 80 C (the Beelink climbs past 80 C within a second even at 7-9% CPU); `camera_follow.py --mode follow` (smooth third person, eyes fallback). Tools: `addons/minecraft/lag_report.py`, `scripts/redo_report.py`. The Minecraft server shares one RCON answer buffer between connections: parse answers strictly.
      - **Second round (2027-01-01, two GPU streams; `results.md` "Two GPU streams with the fixes..."):** idle variety (`idle_sets.CALM`, five calm looks; a calm line keeps the current look; David: "We should not have her constantly smiling"); `live_af.py --redo-min-change 3.5` (was 6: small jumps as her voice starts got through; 10 -> 4 per 8 min); the live page's side view shows the game 20 s behind (`live_relay.py --side-view`); camera night vision (`sudo show camera night natural|vision`; keep the day-night cycle, David: "I need to see what night looks like") and side/overhead places; the bot always gets a goal and `bot_watch.py` repeats it after 75 s still. The relay's POST endpoints need the header `X-Live-Page: 1`.
      - **She is the player (2027-01-02, David: "She IS the bot"):** game moments are in the first person with her goal and the bot's latest decision (`commentator.py`: `plain_action`, `Show.doing`); persona and game rule say she plays; `safety_rules.json` `reply_checks.game_line_checks` rewrites once, then skips, a game line that mentions a bot. Never frame the bot as someone else in her prompts.
      - **Personality rounds 4b and 5 (David's Gemini agent, merged 2027-01-02; `personality.md` top):** winner Nemo 12B + DPO LoRA v2 (`runs/persona_lora/nova_v2_dpo/`, sha-checked) with the lean snarky prompt, 1.62; no-GPU lean Nemo setups 1.50. `live_chat.Brain(lean=True)` is merged but not live; lean's safety lines are `safety_rules.json` `lean_instructions`. Lean is for game lines only until a separate check on viewers' messages exists. Open: may she swear (David rated swearing lines funny; her rules say no)?
      - **Step 1 live (2027-01-02):** game lines in lean mode (`live_chat.json` `brain.game_lines`; `commentator.py --full-prompt` to go back); face action from the line (`live_chat.words_action`), the voice's laugh tag rationed with the face laugh; game results as plain sentences (`commentator.plain_result`); the bot's decisions are background only, never moments (she parroted them). Chat keeps the full instructions.
      - **Step 2 built (2027-01-02, not yet on a GPU):** round 5's winner H (Nemo Instruct 2407 + DPO LoRA v2, merged at load, no peft) served on the pod by `scripts/nova_brain_serve.py` (127.0.0.1:8095, per-session token; the OpenRouter key never goes there). Pod files: `scripts/get_nemo.sh` (24.5 GB, pinned revision, every file hash-checked; once, on `/workspace/models`). Box: `sudo show face brain IP PORT [get|serve]` (get can run during refresh), then `sudo show start MIN --face --record --pod-brain`: both brains answer each game moment from the same aired history; H airs if it answers within 8 s, else OpenRouter; both kept in lines.jsonl (`source`, `alt`) for a blind round 6. H's persona: `live_chat.json` `brain.game_lines.pod`. Rehearsed in the box with a stand-in pod server (fallback works). **First GPU test (2027-01-02, about $1.80, recorded `live_2027-01-02_090057`): it works.** All 28 lines aired from the pod (brain median 1.0 s), her face at 20.7 fps with 0 stalls and 1 skip left, 98 GB of the H200's 141 GB. Nemo now stays on the volume (`/workspace/models`). H's lines are short (4.2 words) and repeat; blind round 6 on those moments: http://10.0.0.181:8000/funny_trial_round6/ (`scripts/round6_from_show.py`). Order for a session from the box: `face refresh` and `face brain IP PORT get` together, then `face brain IP PORT serve`, `face start`, `show start MIN --face --record --pod-brain`.

## Backups and handoff (since 2026-12-27)

- The project folder is a git repo (branch `main`), pushed to David's **private** GitHub repository https://github.com/davidn536/liveavatar-test (set up 2026-12-27 on his go). It is pushed with a deploy key that works for that repository only: `~/.ssh/github_liveavatar_ed25519`, SSH alias `github-liveavatar` in `~/.ssh/config`, remote `origin`. GitHub's host keys were checked against its published fingerprints. Before pushing, confirm the repository is still private (its public page returns 404). **`README.md` is the start-here handoff** for a new agent or model with no memory of this work (David asked, 2026-12-27, after the OptiPlex crash). Keep its "Where we are now", "Open questions" and "Next steps" current. At the end of each sitting, commit and push (docs, scripts, the new runs' settings, logs and stills).
- `.gitignore` keeps out the run videos, `localcheck/`, `dev/avatarforever/`, the uploaded originals (the real streamer screenshots must never leave the OptiPlex; David's Fish mp3s are kept) and secrets. Before every commit, scan what is staged for tokens.
- A second copy outside the project: `~/backups/liveavatar-test/*.bundle` (`git bundle create ... --all`; restore with `git clone FILE`). David can download it at http://10.0.0.181:8000/backup/ (the link `runs/backup`).
- The videos are only on the OptiPlex. Its disk had 12 GB free on 2026-12-27.

## How David likes to work

- **Hand-holding for terminal work he does himself** (SSH keys, anything on a website, commands on his machine): numbered steps from a fresh terminal tab, one command per step (type, press Enter), and what the screen should show after each.
- **Double-checking:** he wants important results looked over by an independent second reviewer, another AI included.
- If a document or datasheet is hard to get, ask him for it instead of burning effort.
- **Watching videos (2026-12-18):** David watches in his browser at http://10.0.0.181:8000, not with scp. That's a page on the home network, served from the OptiPlex.
  - After copying runs back, rebuild the page with `python3 -I scripts/make_gallery.py`.
  - Captioned copies (asked for by David, 2026-12-21): `FFMPEG=<ffmpeg with libass> python3 -I scripts/caption_prompts.py runs/<run> [--labels "a|b|c"]` writes `video_captioned.mp4`: the video with a panel beside it showing a clock, the prompt in use (switch times read from the run's log), what the pose guide asks for, and whether the pose add-on is on. The page links it on each clip. Give every prompt-schedule entry a short `"label"` so the captions read well.
  - Serve it with `python3 -I scripts/serve_site.py` (since 2026-12-20; it replaced plain `http.server`). LAN only, on port 8000, the one port the OptiPlex firewall opens to 10.0.0.0/24.
  - **Since 2026-12-21 it runs in its own tmux session, `gallery`, not as a Claude background task.** `tmux attach -t gallery` shows its log. If it stops, start it again with `tmux new-session -d -s gallery -c ~/liveavatar-test 'python3 -I scripts/serve_site.py'`.
  - The same server has a drag-and-drop upload page at http://10.0.0.181:8000/upload/. It is how David sends files now, instead of scp.
    - **Since 2026-12-21 David picks a project on the page first** (asked for by David). Live Avatar files land in `inputs/uploads/`; KashKick files land in `~/kashkick/assets/incoming/`.
    - It accepts png/jpg/webp and mp3/wav/m4a/flac/ogg up to 50 MB each, and mp4/m4v/mov/webm video up to 4 GB each, checked by their first bytes. Each project's folder can hold up to 16 GB, and uploads stop while less than 5 GB of disk would be left.
    - Uploads are written to disk as they arrive, under a hidden `.NAME.partN` name, so big videos never sit in memory; the file gets its real name only when complete. An upload that breaks off is removed.
    - It never overwrites (a -1, -2 is added) and never deletes a finished upload. `runs/` stays read-only.
    - The version before video support is `scripts/serve_site.py.bak-2026-12-21`.
  - **Since 2026-12-23 it answers byte-range requests (HTTP 206)**, so the video slider can jump to any time; before that, seeking never worked (David asked for the fix). It covers `runs/` and the upload page's previews. The version before is `scripts/serve_site.py.bak-2026-12-23`.
    - To restart it, wait until the old process has let go of port 8000 (`ss -ltn | grep ':8000 '` shows nothing) before starting the new one, or the new one exits with "Address already in use". `tmux respawn-pane -k` doesn't wait, which caused about 20 s of downtime on 2026-12-23.
  - **Shared with the KashKick project (David, 2026-12-21).** `runs/kashkick` is a link to `~/kashkick/exports`, so David can watch KashKick videos at http://10.0.0.181:8000/kashkick/. Don't delete or move that link. `make_gallery.py` ignores it, because it has no `settings.json`. Because the server is shared, ask David before stopping it, even when Live Avatar doesn't need it, and before changing `serve_site.py`.

## Machines and guardrails

- **This machine (the OptiPlex)** is a headless Ubuntu 26.04 box with no NVIDIA GPU. It is the driver, and it may install packages for checks that don't need a GPU (David, 2026-12-17: "This is what it's for"), such as a dry-run install of Live Avatar's dependencies or testing our scripts on CPU. Only from trusted sources: PyPI and the PyTorch index through uv (which verifies their hashes), official GitHub repos and releases with checksums checked; read third-party wheels' Python code before importing it. GPU work still runs on the pod. System Python is 3.14 with no pip, venv or ffmpeg, so tools run in `uv` venvs.
- **GPU work happens on a rented RunPod pod, reached over SSH** (decided 2026-12-16). Treat that machine as disposable; it doubles as the sandbox for third-party research code.
  - Rent an H100 80 GB SXM, falling back to H100 PCIe and then H200. Never an A100: FP8 doesn't work there.
  - Use at least 200 GB on the `/workspace` volume for Live Avatar; AvatarForever's pod uses 150 GB. Keep everything there so that stopping the pod keeps the setup.
  - Claude controls pods through Runpod's official Claude Code plugin (`runpod@runpod`, installed 2026-12-17).
    - It connects to Runpod's hosted MCP server with an OAuth sign-in, so there's no API key on disk.
    - Its `exec-pod` tool runs commands in a pod. Files move over SSH (scp) with the key `~/.ssh/runpod_ed25519`.
    - Billable creates need David's explicit go, with the hourly price shown first.
  - Spending cap: $80, all the prepaid credit loaded so far ($25 on 2026-12-17, about $15 on 2026-12-18, $20 on 2026-12-22, $20 on 2026-12-28). David raised it from $25 to $40 on 2026-12-21 ("raise the cap") and to $60 on 2026-12-22 ("raise the cap to $60"). It rises again only when he says so.
    - At a $0 balance Runpod stops every pod, and a pod with only a volume disk (no network volume) is terminated, so `/workspace` is lost.
    - Stop work with at least $3 left, and copy results to the OptiPlex after each run.
  - Prices read 2026-12-17 (Secure Cloud, per GPU-hour): H100 SXM $4.39, H100 PCIe $2.89 (out of stock), H200 $5.29.
    Volume disk: $0.10/GB/month while running, $0.20/GB/month while stopped.
  - The backstop is server-side: every pod is created with `stopAt`, an automatic stop time about 3-4 h out (3 h for live bench tests) that Claude extends if needed.
    It works even if Claude's session dies.
- **Money:** the GPU bills by the hour. Stop or delete it whenever it is idle, say so when you do, and keep a running tally of hours used. Stop the pod between sittings, and terminate it when a model's stage is done; a stopped volume still bills for storage.
- **Secrets:** API keys live in environment variables or in chmod-600 files that David fills in with an editor. Never print them or ask David to paste them into chat. The Live Avatar weights are public, so no Hugging Face token is needed on the pod.
  - For gated weights (Gemma for AvatarForever, LTX), David's Hugging Face read token is in `~/.hf_token` on the OptiPlex (chmod 600).
    - It reaches the pod only over SSH stdin (`scripts/get_gemma.sh`), so it's never stored there.
    - `scripts/check_hf_token.py` checks it without printing it.
- **Approvals:** ask before running commands. During GPU sessions, approve per phase: Claude shows the phase's script once, David approves it, and Claude runs it all.
- **Voice:** for testing, Fish Audio (David, 2026-12-27): every clip since Session 2 uses his Fish mp3s. "Lionlisa" (https://fish.audio/m/e1e8b542ce25430083c99b331abdcde3) is not a Fish Official voice: another user uploaded it, and the API says `licensed: false` (checked 2026-12-28). Fine for tests; the product needs a "Safe to use", Fish Official or designed voice. History: Qwen3-TTS (Apache 2.0), chosen 2026-12-16 after Kokoro sounded too synthetic (Kokoro ranks about 1060 Elo on the Artificial Analysis speech arena, against about 1350 for the leaders). The voice is invented with Voice Design from a written description, then Voice Clone of that invented voice keeps every clip consistent. Scripts and description: `inputs/voice_scripts.md`. The clone runs fine on the OptiPlex CPU in float32 (about 8 s of compute per second of audio, 10 GB RAM; bf16 is far slower there), so voice clips are made locally, not on paid GPU time. David's verdict on the clips (2026-12-17): fine for testing Live Avatar, but not realistic enough for the product, so finding a more realistic voice is a later task. Candidate found 2026-12-17: Ming-3.0-tts-0.5B (Ant Group, MIT, open-weights Elo 1175). It clones the invented voice and runs on the OptiPlex CPU at about 5x real time in float32, but it speaks fast; samples are in `inputs/voice_options/`. Qwen3-TTS can be self-hosted later for live use. Many hosted TTS services ban sexually explicit use, so check terms before building the product on one.
- **Persona image:** David makes it himself and wants hyper-realism, not FLUX. The prompt is in `inputs/persona_prompt.md`. If one is ever generated on our own GPU, use Z-Image-Turbo (Apache 2.0).
  - The look is a cozy gamer streamer: pastel-pink hair, pink cat-ear headphones, an RGB desk and a purple-pink room. It's framed wide (16:9), not vertical.
  - The style came from a real creator's TikTok thumbnail, so it's style only; her face is invented.
  - Keep her clearly adult (about 30), with her hands away from her face and the mic off to the side.
  - Current image (David's pick, 2026-12-17): `inputs/persona51.png`. She wears a beige tank top, not the hoodie, with her forearms on the desk and one hand visible.
    Its Live Avatar prompt is `inputs/la_prompt_calm_p51.txt`. Session 2's batch (`batches/session2.txt`) is built around it.
  - Since Session 6 the tests use David's phone-framing pictures (e.g. `inputs/mobile_low2_448x832.png`). They copy real
    streamers' rooms and read early-20s, so they are for tests only; the product needs its own picture.
  - `inputs/uploads/IMG_1803.png` and `IMG_1806.png` are a real streamer's screenshots: never use them as Midjourney
    `--sref`/`--oref` or any image reference, and never send them off the OptiPlex (git ignores them;
    `scripts/launch_batch.sh` refuses a batch that names them).

## Live Avatar facts (checked 2026-12-16 against the README, the shipped scripts, the code, the issues and the arXiv abstract; re-check the README for changes)

- Repo: https://github.com/Alibaba-Quark/LiveAvatar
- Weights: https://huggingface.co/Quark-Vision/Live-Avatar (a LoRA, 1.4 GB) on top of https://huggingface.co/Wan-AI/Wan2.2-S2V-14B (49 GB). Both repos are public.
- Paper: https://arxiv.org/abs/2512.04677 · Project page: https://liveavatar.github.io/
- License: Apache 2.0 for most of the project, and the Wan base too. The project calls itself a research preview.
- Inputs: one reference image, speech audio, and an optional text prompt.
  - The prompt is encoded once per run and reused for every clip, so changing it mid-stream needs a code change.
  - `--pose_video`, a DW-pose sequence inherited from Wan2.2-S2V, is still in the code path, but no script passes it.
  - Audio is read with `librosa.load(sr=16000)`, so any WAV works.
- Setup per the README: Python 3.10; torch 2.8.0 and torchvision 0.23.0 from the cu128 index; FlashAttention 3 on Hopper (wheels from windreamer.github.io) or FlashAttention 2.8.3; `pip install -r requirements.txt`; ffmpeg.
  - `requirements.txt` leaves torch and torchaudio unpinned, which can upgrade torch and break FA3. Pin torch, torchvision and torchaudio 2.8.0 with a constraints file.
- Weight paths: the base model goes in `./ckpt/Wan2.2-S2V-14B/`. The scripts fetch the LoRA from the HF Hub at run time (`--lora_path_dmd Quark-Vision/Live-Avatar`, cached under `ckpt/LiveAvatar`).
  - If the LoRA doesn't load, the video distorts (#25). Check the log for `LoRA merged successfully`.
- Single GPU (offline, not live): `bash infinite_inference_single_gpu.sh` runs `torchrun` on `minimal_inference/s2v_streaming_interact.py --single_gpu`.
  - Defaults: `--size 704*384`, `--fp8` already on, `--offload_model True`, 4 steps, seed 420.
  - Output: 48-frame clips at 25 fps (1.92 s each). The clip count is `int(audio_s * 30 / 57.6) + 1`, so a 10 s clip generates 11.52 s; ffmpeg `-shortest` then trims the saved mp4 to the audio length.
  - `--save_dir` is joined to the filename with no slash, so give it a trailing `/`, or use `--save_file path.mp4`. Don't put a `+` in the audio path: that triggers the multi-speaker path.
  - VRAM: the README says at least 80 GB; the v1.1 news says FP8 makes 48 GB possible.
  - It still starts NCCL on one GPU (#17).
  - Gradio version: `bash gradio_single_gpu.sh`.
- Multi-GPU live mode (TPP): `bash infinite_inference_multi_gpu.sh` or `bash gradio_multi_gpu.sh`. Needs 5 GPUs with 80 GB each. It uses `--size 720*400`, `--num_gpus_dit 4`, `--enable_vae_parallel` and `--fp8`.
- Switches:
  - `ENABLE_COMPILE` is read by the code and defaults to `true`. The shipped scripts also hard-code `true`, so to turn compile off, run your own copy of the command.
    Even then, with `--fp8` the FP8 quantize kernel is always `torch.compile`d (`liveavatar/utils/fp8_linear.py`), which needs gcc and pays autotune time on the first run.
  - **There is no `ENABLE_FP8` variable in the code** (a maintainer says so in #34). FP8 is the `--fp8` flag, and it needs Hopper or Ada. Users see noise output on A100 (#38).
  - `--num_clip` is capped by the audio length.
  - `--enable_online_decode` only decodes the first clip early; the rest still decode at the end.
  - `--size` sets a maximum area. The output size follows the image's shape, rounded to multiples of 64; the image is scaled to the output height and centre-cropped, or padded with black bars if it is narrower.
    A 16:9 image gives 704x384 with 9-10 px black bars each side, so pre-crop it to 11:6. Both `704*384` and `720*400` then give 704x384. Non-default sizes can crash (#14).
- Motion: #40 and #49 report gestures that are too large or fast and a jittery head. The maintainer suggests `sample_fps = 16` in `liveavatar/models/wan/wan_2_2/configs/shared_config.py`, at some cost to lip sync.
- Audio sync: Live Avatar drops the first 3 frames of clip 0 (`causal_s2v_pipeline.py:1169`, unless `--enable_online_decode`), but muxes the audio from 0 s.
  So in its mp4 the mouth leads the sound by 3 frames (120 ms at 25 fps). Our `run_clip.sh` also writes `video_synced.mp4` with the audio shifted to match. Judge lip sync on that one.
- Guidance: the shipped scripts pass `--sample_guide_scale 0`, so there's no classifier-free guidance, and Wan's negative prompt (which lists bad hands and fused fingers) is never used. The positive prompt is the only text control, so don't invite gestures in it.
- First result (2026-12-17, H100, FP8, 704x384, persona3 crop, Qwen voice at about 195 words a minute): David rated p10 "pretty bad".
  - He saw horrible hands, speech that was too fast and poor quality.
  - Measured: the face match fell from 0.71 to about 0.35 within 1.5 s, while a shrunken copy of the reference itself scores 0.98.
  - Details and next steps are in `results.md` ("Session 1 findings") and `runbook.md` ("Session 2").
- Paper (abstract): 45 fps with 1.21 s to first frame on **5 H800s**, and stable generation past 10,000 s. Not re-checked, from the planning notes: about 3 s end-to-end delay, trained at 720x400, and about 4-5 fps on one GPU.
- Reported by users on 5 H100s: about 6-8 fps (#35), 8.7 fps (#22) and about 20 fps (#36, #38). Also a roughly 4 s first-frame delay every time TTS audio is sent (#36). Gradio can error after repeated runs.
- The README TODO list shows "TTS integration" and a "streaming interaction UI" as not done. The live audio-in, video-out plumbing has to be built separately.
- Cheaper community port: audio.cpp (https://huggingface.co/audio-cpp/LiveAvatar-GGUF, 18 GB) runs an NVFP4 build. Issue #59 claims about 5 s of 240p video in under 30 s on an RTX 5090, and 720p in a 16 GB low-VRAM mode at about 9 min for 11 s. Use it later; the official version comes first because compression may change quality.

## Session 1's goal (done 2026-12-17; history): Live Avatar quality check

1. **Stage 0, inputs (on the OptiPlex, no GPU):**
   - One persona image: an invented, clearly adult face at a desk, framed head to mid-torso like a webcam stream, neutral expression.
   - Voice clips from a stock TTS voice: 10, 30 and 60 seconds of stream-style talk, plus 30 seconds of silence for idle.
2. **Rent one 80 GB GPU** (an H100 80 GB is ideal for FlashAttention 3). Walk David through anything he has to do on the provider's website, using the hand-held format above.
3. **Install Live Avatar** on the rented GPU and run the single-GPU script on each clip, with compile off for the first runs.
4. **Score every clip** 1-5 on: likeness, lip sync, body motion, artifacts (warping, hands, flicker, teeth), stability (background, light, color) and consistency (does the 60 s clip end looking like it started).
5. **Record per run:** render time divided by video length (the real-time factor), peak VRAM, the settings used, and any errors with their fixes.
6. **Stop the GPU** as soon as the runs are done.

Pass for this stage: likeness and lip sync 4 or higher, body motion 3 or higher, no visible drift across 60 seconds.

Optional, if time allows:

- Does changing the text prompt between blocks change her behavior (for example, "laughs and leans back")?
- Does the base Wan2.2-S2V pose-plus-audio mode still work with the Live Avatar LoRA loaded?

## Where results go

Log everything in `results.md` in this folder: date, GPU, settings, scores, real-time factor, cost, notes. David copies the scores into his model-tracking sheet in the Claude app. That sheet and the test-plan doc are claude.ai artifacts, which this session probably can't open.

## Later stages (written 2026-12-16; history: AvatarForever, below, became the model in use)

- **Other body-motion models,** same inputs: SoulX-FlashTalk (Apache 2.0, 8 GPUs for live), and LTX-2.5.
  - David shared a tutorial (2026-12-18): FutuTek's "LTX 2.5 All-In-One" ComfyUI workflow, https://youtu.be/v1zOJa95Bo4.
    - Its modes include image + audio lip sync, first/last-frame (and first/middle/last) lip sync for chaining clips, and motion transfer from a video.
    - It shows up to 1920x1088 at 24 fps, and claims 8 GB VRAM with a distilled GGUF.
    - These are the creator's claims; not verified. LTX's Acceptable Use Policy bans sexually explicit content, and per the research below this binds self-hosted use too. Keep LTX tests non-explicit and don't build an explicit product on it.
  - LTX-2.5 facts, read 2026-12-18 from the HF model card, the LTX-2 GitHub README, the license, and the AUP PDF dated 2026-11-03:
    - 22B parameters. The weights are gated on HF, so a Read token is needed (unlike Live Avatar). The distilled pack is about 66 GiB.
    - Python 3.12+, CUDA 12.7+, torch ~2.7. FA3 on Hopper. Officially needs 32 GB+ VRAM.
    - The official code has `A2VidPipelineTwoStage` (audio-to-video conditioned on an input audio file). The official ComfyUI templates have no audio-driven one.
      Community reports (HF discussion #44) say custom-audio lip sync on 2.5 is finicky. LTX said in August its dubbing pipeline was still tuned for 2.3.
    - Speed: the vendor claims a 10 s clip in 6.8 s on 2x GB200 at 720p. No H100 figure is published.
    - License: LTX-2.x Community License. Free commercial use under $10M annual revenue, with affiliates counted together.
      The license's use restrictions (Attachment A) incorporate the AUP, and the GitHub README says the restrictions apply whenever the models are used, so self-hosting doesn't escape them.
      The AUP bans sexually explicit content (sex acts, fetishes or fantasies, erotic chats) and presenting output as human-made. It also bans using outputs to train any AI model.
- **Fast avatar models found 2026-12-18** (from READMEs; speed figures are the authors'; AvatarForever was then tested in Sessions 4-10, the others not):
  - **AvatarForever** (github.com/leeruibin/avatarforever): built on LTX-2.3 22B.
    - **Tested 2026-12-19 (Session 4):** 20.5 fps of denoising (32 fps with ForeverCache) on one H100 at 768x512. Steadiest background and best lip sync so far; likeness drifts (0.58 to 0.46). Results and fixes are in `results.md`.
    - David (2026-12-18): "much, much better", the right direction. Keep ForeverCache off: it makes the mouth and motion too smooth, an AI tell.
    - Session 5 (2026-12-19): 22.8 fps on 40 s clips, VRAM flat at 42.4 GiB, no growing drift over 40 s, works off-angle and on new faces. The hand lift comes from the default prompt's "Expressions and gestures" line: replace it with "Her facial expressions" (`inputs/af_prompt_p41_nogesture.txt`). `--first-frame-prefix-condition` is a no-op with the default first-chunk sink.
    - Session 6 (2026-12-21): mobile 9:16 at 448x800 (`HEIGHT=800 WIDTH=448`; sizes must be multiples of 32) runs at 24.4-25 fps, about real time. Low light caused no flicker. In phone framing she leans toward the camera like a selfie video. David's six pictures copy real streamers' rooms and read early-20s, so they are for tests only. The stopped pod's host was full for 2 hours (12 refused starts); a network volume in a better-stocked data center is the fix David deferred.
    - Motion-control research (2026-12-21, read from code and model cards, nothing tested):
      - Official LTX-2.3 controls: `Lightricks/LTX-2.3-22b-IC-LoRA-Union-Control` (pose, depth and edges in one 0.7 GB IC-LoRA, reference at 0.5x) and `...-Motion-Track-Control` (spline paths). Both are ungated, under the LTX-2 Community License, from the AVControl paper (arXiv 2603.24793).
      - LTX-2's official `ICLoraPipeline` (`packages/ltx-pipelines/src/ltx_pipelines/ic_lora.py`, commit c3a7efb) takes a control video, images, our own audio (`audio=`, frozen target), a strength and a spatial attention mask. It's two-stage, sizes are multiples of 64, and it needs the plain LTX-2.3 distilled weights (fp8 29.5 GB) plus the x2 upscaler.
      - AvatarForever's chunk loop (`utils/autoregressive.py`) has an unused per-chunk hook, `denoise_fn_builder_for_chunk(chunk_idx, frame_start, frame_end)`, which can switch prompts mid-video. Its `dynamic_prefix_latent` slot (used for the first-frame anchor) could carry per-chunk pose tokens. Plain appended IC-LoRA tokens break its token-count check.
      - AvatarForever's checkpoint is LTX-2.3 plus a full-parameter DMD update plus the RRT LoRA, all merged (issue #6), so base-trained IC-LoRAs may transfer only partly. Its training code isn't released (#6, #7).
      - The LTX AUP bans training on LTX outputs, so a motion add-on must be trained on real footage from performers with signed releases.
    - **Session 7 (2026-12-22, $1.78): both controls work.** Our patches `scripts/af_patches/01_prompt_schedule.patch` (`--prompt-schedule`) and `02_reference_guide.patch` (`--lora`, `--reference-video`, `--reference-attention-strength`) are applied by `setup_af.sh`; pose guides come from `scripts/pose_guide.py`, and `scripts/pose_follow.py` measures whether she followed one. Details in `results.md` ("Session 7").
      - David's verdict (2026-12-21): hold, move and half-strength move all work. The laugh is "50% of the way there": the gesture without a laugh, because her mouth follows the audio, which has no laugh. The 40 s guided clip is "really bad": it slowly darkens and she becomes almost unrecognizable ("losing the character"). Fix that drift before any long guided run.
      - The Union Control pose LoRA (480/480 layers matched) steers AvatarForever: hand held within about 3 px for 10 s (5.5 px over 40 s); a scripted hand drop followed on cue (158 of 170 px). About 19 fps with a guide at 448x832.
      - The prompt switch lands on chunk boundaries (1.28 s chunks), but "bursts out laughing" was overdone: head thrown back, face hidden about 1.5 s.
      - Costs: the LoRA shifts colours, and over 40 s with a guide the wall goes blotchy and her skin redder (background dE 8.7 against 1.2 unguided). The 40 s guide also took VRAM to 77.5 GB (one-pass guide encode), so longer guides need encoding in pieces first.
    - Claims 27.2 fps at 768x512, 25 fps, on one H100, upper body, streaming.
    - Code is under the LTX-2 Community License, so LTX's AUP applies.
    - Needs gated Gemma 3 12B (HF token).
    - Confirmed in `inference.py` (commit de4deb6, cloned read-only to `localcheck/avatarforever`): `--first-frame-condition-image-path` takes the reference picture, and `--audio-path` takes our voice. Defaults: 768x512, 25 fps, 2001 frames (8n+1), 4 sampling sigmas. Its README said torch ~2.7 (cu129 index); the pod runs torch 2.11.0 with CUDA 13 libraries, pinned with hashes in `scripts/avatarforever_requirements.txt`.
  - **AvatarForcing** (github.com/KlingAIResearch/AvatarForcing): Wan2.1-T2V-1.3B with an Apache-2.0 code license.
    - Takes a reference image, audio and an optional prompt. 832x480 at 25 fps, 34 ms/frame (GPU unstated).
    - Body coverage unstated, and the weights' license is unstated.
  - **SoulX-FlashTalk-14B:** Apache-2.0, built on InfiniteTalk/Wan2.1. Real time needs 8xH800; one GPU needs >64 GB (40 GB with `--cpu_offload`).
  - **Not suitable:**
    - SoulX-FlashHead: head only.
    - Hallo-Live: text-driven; it makes its own audio.
    - Omni-LiveAvatar: not released.
    - AptAvatar: no weights yet.
  - No 4-step distilled LoRA for Wan2.2-S2V was found; lightx2v's are for I2V and T2V.
- **Live Avatar steps are fixed at 4:** the pipeline allocates exactly 4 per-step KV caches (`range(4)` in `causal_s2v_pipeline.py`), so `--sample_steps 8` would fail.
- **Blender-guided models:** a grey 3D figure sets the motion, rendered as depth, pose and plain grey videos. Candidates: LTX pose/depth IC-LoRAs, fal's 3DREAL (LTX 2.3), and Wan-Animate-2.
- **Head-only baseline:** IMTalker + MuseTalk on one RTX 4090.
- **Rolling live test:** the winner only, on multi-GPU hardware, for an hour or more. Re-anchor to the reference image, composite her onto a fixed background, color-match chunks, blend chunk seams, and run a face check before each chunk airs.

## Rough budget (estimates)

- Quality checks on one 80 GB GPU: a few dollars an hour, 10-30 hours across all the models.
- Live test with 5 GPUs: very roughly $10-15 an hour.
