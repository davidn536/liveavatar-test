# Minecraft add-on (the gaming show)

A bot plays Minecraft and she commentates. This folder is the add-on: the core (her face, voice, brain, rules,
relay) lives in `scripts/` and works with or without it. Started 2026-12-29. Design and build order:
`dev/pages/architecture/index.html`.

## Where things run

**Everything the show needs runs on the Beelink** (since 2026-12-29; David: "let's move into the beelink so we are
only using one machine"). The OptiPlex is the workshop: the code is edited and kept in git there, and
`show_box.py` copies it in.

- **claudebox**, an unprivileged LXD container on the Beelink (`ssh beelink-box`; built by David's other Claude
  session, "Projects on the Optiplex").
  - It reaches the internet only, never the home network, so the OptiPlex starts every connection. From the home
    network, 10.0.0.55:8090 reaches the box's 8090 (the show's pages) and 10.0.0.55:8081 its 8080 (MindServer).
  - Never change the Beelink host, the `claudebox_lock` nft table or the LXD config. Ask that session for new ports,
    devices or nesting.
  - `/srv/minecraft`: the Minecraft 1.21.6 server, user `mc`, `minecraft.service` (on at boot; it idles when
    empty). It listens on 127.0.0.1:25565 in offline mode, which is fine because nothing outside the box can reach
    it. RCON is on 127.0.0.1:25575, and its password is in `server.properties`, readable by `mc` only. David accepts
    Mojang's EULA (2026-12-29).
  - `/srv/mindcraft/mindcraft`: Mindcraft v0.2.0 (MIT, commit a678dd2a), user `mindcraft`.
    - The bot is named Nova, with profile `profiles/nova_bot.json`. Its model is DeepSeek V4.1 Flash through the
      relay. It runs as `mindcraft-bot.service`, only during a run (the bot stops when her commentary does; at most
      4 hours in one go). Its log is `/srv/mindcraft/run1.log`. Its own software view (`render_bot_view`, with
      `frame-grabber.service`) is off since 2026-12-30: the game camera below gives the show its pictures.
    - Local changes are in `box/mindcraft_local_changes.diff`:
      - `mineflayer` is pinned to 4.39.0 so Mindcraft's patch applies;
      - `settings.js` is set for this server, the survival profile, a first task in `init_message`, vision off and
        (since 2026-12-30) `render_bot_view` off.
    - `keys.json` holds no key, and user `mindcraft` can't read the show's keys.
    - `show-guard.service` loads the box's own nft table `inet show_guard` (`box/show-guard.nft`): user
      `mindcraft` (third-party npm code) can't reach the show's pages (Add a rule, ratings, the live page), the
      face bench, its stand-in or RCON on this box; it still reaches the game, its MindServer and the relay.
    - MindServer, the bot's web page, is on box port 8080, which is http://10.0.0.55:8081 from the home network.
  - `/srv/show`: `events.py`, the event tap (JSON lines on stdout), and `rcon.py`, which sends one console command.
    `frames/latest.jpg` holds the game camera's latest view (800x450, twice a second).
  - **The game camera** (since 2026-12-30; David: "this is a much better way to do it"): the real Minecraft 1.21.6
    client, an invisible spectator that looks through the bot's eyes, so the stream shows the real game at 30 fps
    instead of the bot's 2-a-second software view. It runs as user `camera` (home `/srv/camera`, chmod 700), signed
    in with David's Game Pass account (Java profile `novalevels`); the sign-in is in Prism Launcher's
    `accounts.json` there: never print or copy it.
    - The Beelink's Radeon 680M is already in the box (`/dev/dri/renderD128`), so the game is drawn on the GPU:
      `game-camera.service` runs headless sway on it (1280x720, `box/camera/sway.config`), which starts the game
      (`camera-game`: Prism Launcher's instance `camera`, joining 127.0.0.1:25565, chat hidden, sound off, 30 fps,
      brightness Bright) and the snapshots (`camera-snaps`, `frames/latest.jpg`).
    - `camera-follow.service` (user `mc`, over one RCON connection) checks every 3 s that the camera is a spectator
      at the bot's position, and runs `/spectate Nova novalevels` again after the bot dies, respawns or rejoins.
    - During a run, `camera-record` (`camera_record.py`) records the screen with the GPU's H.264 encoder
      (wf-recorder, VAAPI, 30 fps) into `runs/camera_DATE/seg_NNN.mkv`, with each piece's start time in
      `segments.jsonl`; `stream_video.py --camera` builds the phone video's game panel from it.
    - `show start` starts the camera with the bot and `show stop` (or the run's end) stops it; a recorded run keeps
      it on until her recording is saved. `sudo show camera on|off|shot` runs it without a run.
    - Load measured on 2026-12-30: the game about 18-36% of one core, the recorder about 9%, under 65 °C while
      recording. `show-guard` keeps user `camera` off the show's pages, the face bench, RCON, MindServer and the
      relay.
  - **`/srv/show/app`, user `show`: the show itself**, a copy of the project's files it needs (`show_box.py` lists
    them; never `inputs/uploads`). The OpenRouter and Fish key files are in `/home/show` (chmod 600; David,
    2026-12-29: "I keep a low balance on these api keys... just transfer the keys over").
    - `show-relay.service` runs `brain_relay.py` (settings in `bot_brain.json`), the bot's AI service on
      127.0.0.1:8765. It adds the OpenRouter key, allows 4 models, caps each answer, and stops at $1 of bot spending
      or the project's cap. It logs every call to `runs/live_logs/api_spend.jsonl` (purpose "bot") and
      `runs/live_logs/bot_brain.jsonl`.
    - `show-run` (a one-off unit that `show start` makes) runs `commentator.py` (`/etc/sudoers.d/show-events` lets
      `show` run the event tap as root with exactly `--player Nova`, nothing else). It reads the event tap, a small
      director picks moments, and her brain (the funny trial's persona plus the live rules and checks) writes a line,
      which Fish voices. It writes `runs/minecraft_dryrun_DATE/`.
    - `show-pages.service` runs `show_pages.py` on 8090: **http://10.0.0.55:8090/** shows what's running, the API
      spend, the game camera's view live while it plays, every run's page, the rules page with its Add a rule box, and the
      funny trial (whose ratings save here). It is the gallery's server (`scripts/serve_site.py`) with uploads off.
    - **The rules' main copy is the box's** `inputs/safety_rules.json`: the show reads it, and the Add a rule box
      changes it. `show_box.py pull` brings it back to the OptiPlex for git; `push` sends the OptiPlex's copy only if
      the box's hasn't changed since the last sync (both changed: it refuses, merge by hand).
    - The box keeps its own API ledger; `push` carries the OptiPlex's spending into it and `pull` brings the box's
      back, so both machines count the same $5 cap (David's `money.budget_usd`).
  - `xvfb-bot.service`: display :99, so Mindcraft's view renderer has a GL context (unused while `render_bot_view`
    is off; kept so the old view can come back).
  - **Her face bench** (the core's live bench, `scripts/live_relay.py` and the rest) runs here too, as one-off units
    `face-relay` (and `face-model` for the stand-in): `sudo show face fake` rehearses without a GPU; for a GPU session
    `sudo show face refresh IP PORT` (after each pod restart) and `sudo show face start IP PORT` (the bench on the
    pod and the relay here), or `face pod IP PORT` for the relay alone; `sudo show face stop`. Its live page is
    **http://10.0.0.55:8090/live/** (prompts, Say it with David's Fish clips, chat replies, Record, ratings), and
    recordings land in the box's `runs/live_DATE_TIME/`, listed on the home page. The RunPod SSH key is in
    `/home/show/.ssh/runpod_ed25519` (since 2026-12-30, David: "copy our existing key"; mode 600, only `show` reads
    it). A new pod's setup stays on the OptiPlex (the Hugging Face token). The OptiPlex's relay and
    http://10.0.0.181:8000/live/ still work as before. Prompt ratings
    (`prompt_ratings.json`) sync both ways like the rules.
- **OptiPlex** (the workshop): `show_box.py push` (code and settings in), `pull` (pages, spending, rules and ratings
  back, for git), `install` (the box's services and the `show` command, from `box/`), `pages` (earlier pages in).
  The relay and commentator still run here too (over SSH and a tunnel, as on the first night), for tests only.

## Running the show

In the box (`ssh beelink-box`), one command does it:

```
sudo show start 20 --goal "build a small house"   # 20 minutes; --gap 8 (seconds of quiet after her lines) is the default
sudo show status                                   # what's running, her last lines, the spend
sudo show goal "collect wood"                      # a new goal for the bot
sudo show cmd "time set 1000"                      # a Minecraft console command
sudo show logs                                     # follow her lines
sudo show temps                                    # the CPU temperature log (page: http://10.0.0.55:8090/temps/)
sudo show stop                                     # stop her and the bot (the page is still written)
sudo show face fake                                # her face bench with the stand-in model, at http://10.0.0.55:8090/live/
sudo show face stop
sudo show start 10 --face --record                 # with her face (the bench running): each line goes to her face,
                                                   # the game camera and her video are recorded; at the end
                                                   # stream_phone.mp4 (phone layout, the game 30 s late) is built
sudo show camera on | off | shot                   # the game camera on its own (shot: http://10.0.0.55:8090/camera_shot.png)
```

With `--face`, each line goes to the relay's `/live/line` (only the show's own line mp3s are accepted), the show
waits for it to air, and 12 s of her video are kept in hand (5 s froze her twice on 2026-12-30). `show finish` builds
the phone video with `addons/minecraft/stream_video.py --game-delay 30 --camera runs/camera_DATE --vaapi ...` (the
game camera's recording, its 16:9 picture filled to the panel with the middle kept, encoded on the Radeon): with 12 s
in hand her lines aired a median 33 s after the game moment they were about, so the game panel is shown 30 s late,
like a streamer's delayed game feed.

Watch at http://10.0.0.55:8090/. After a change on the OptiPlex: `python3 -I addons/minecraft/show_box.py push`
(and `install` if a service or `box/show.sh` changed); after runs, `pull` before committing.

## Setting up a new box

`bash addons/minecraft/setup_box.sh` repeats the steps from 2026-12-29 and 2026-12-30: packages, the server (Mojang's
jar, sha1 checked), Mindcraft (tag and commit checked, then npm install), the show's tools and the display service,
the game camera (Prism Launcher, wf-recorder and grim from Ubuntu's archive, user `camera`, the instance's files;
David's Microsoft sign-in is done once by hand, see the script), then the show user, its keys, its code and services. Each step is skipped if already done. The script as a whole hasn't
been run on a fresh box yet.

## Known issues (2026-12-29; updated 2026-12-30)

- **The Beelink rebooted twice on 2026-12-30 under a sustained all-core load** (llama.cpp running a 12B model on
  14 and then 10 threads; memory and CPU temperature were fine). Until its cooling or power is checked, don't run
  CPU language models in the box. The show itself is a lighter load.
- On 2026-12-30 her first line with her face played with her mouth shut (the first speech after 25 s of silence);
  every later line was fine. To try: a short hello while the model warms up, before the recording starts.
- She reacts slowly: a median 19 s from a game moment to her voice with 5 s of video in hand, and 33 s with 12 s
  (2026-12-30; the 12 s stopped the freezes). The recording hides it with the game delay (`show finish`: 30 s); the
  lag itself still needs shortening (don't wait for a mannerism to end before a game line).
- The Beelink runs hot (David, 2026-12-31: probably dry thermal paste). `temp-log.service` logs the CPU and Radeon
  temperatures all the time, for a before and after.
- Building the phone video in the box trips the 85 °C watch: the CPU sensor jumps 40 to 83 °C in seconds under
  boost. `show finish` encodes on the Radeon (`--vaapi`) on 2 CPU threads; if that still trips it, build on the
  OptiPlex (`stream_video.py` runs there too, with `~/.local/bin/ffmpeg`).
- The bot's in-game chat narrates everything. On stream it should be off, so every word is hers.
- With no goal, the bot waits out the night in a hole. The director should give it goals (planned).
- Mindcraft has no lockfile upstream. npm wrote one here, but the bot runs third-party npm code; it's sandboxed
  as its own user in the box, which can't read the show's keys.
- The bot asks the relay for "embeddings" (about 100 refused calls at each start); the relay allows only chat, so
  Mindcraft falls back to word overlap for its examples. Harmless; turn it off in the profile if the noise matters.
- The bot's old software view (2 pictures a second, grey "?" squares for 1.21.6 blocks) is replaced by the game
  camera (2026-12-30). The camera's own XP bar can show while it spectates; the virtual screen has no mouse or
  keyboard, and a key sent with wtype once opened the game menu, so don't type into the running game.
- The game camera's sign-in (Prism Launcher, Microsoft) may need renewing now and then: if the game stops joining,
  the sign-in is the first thing to check (Prism's log, `/srv/camera/prism.log`).
