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
      relay. It runs as `mindcraft-bot.service` and its view grabber as `frame-grabber.service`, only during a run
      (the bot stops when her commentary does; at most 4 hours in one go). Its log is `/srv/mindcraft/run1.log`.
    - Local changes are in `box/mindcraft_local_changes.diff`:
      - `mineflayer` is pinned to 4.39.0 so Mindcraft's patch applies;
      - `settings.js` is set for this server, the survival profile, a first task in `init_message`, and vision off.
    - `keys.json` holds no key, and user `mindcraft` can't read the show's keys.
    - `show-guard.service` loads the box's own nft table `inet show_guard` (`box/show-guard.nft`): user
      `mindcraft` (third-party npm code) can't reach the show's pages (Add a rule, ratings, the live page), the
      face bench, its stand-in or RCON on this box; it still reaches the game, its MindServer and the relay.
    - MindServer, the bot's web page, is on box port 8080, which is http://10.0.0.55:8081 from the home network.
  - `/srv/show`: `events.py`, the event tap (JSON lines on stdout), and `rcon.py`, which sends one console command.
    `frames/latest.jpg` holds the bot's latest view.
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
      spend, the bot's view live while it plays, every run's page, the rules page with its Add a rule box, and the
      funny trial (whose ratings save here). It is the gallery's server (`scripts/serve_site.py`) with uploads off.
    - **The rules' main copy is the box's** `inputs/safety_rules.json`: the show reads it, and the Add a rule box
      changes it. `show_box.py pull` brings it back to the OptiPlex for git; `push` sends the OptiPlex's copy only if
      the box's hasn't changed since the last sync (both changed: it refuses, merge by hand).
    - The box keeps its own API ledger; `push` carries the OptiPlex's spending into it and `pull` brings the box's
      back, so both machines count the same $5 cap (David's `money.budget_usd`).
  - `xvfb-bot.service`: display :99, so Mindcraft's view renderer has a GL context. It renders in software, which
    is enough at about 2 frames a second. Headless sway with Xwayland renders on the Radeon 680M (glxgears about
    60 fps, 2026-12-29); use it for the real camera.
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
sudo show stop                                     # stop her and the bot (the page is still written)
sudo show face fake                                # her face bench with the stand-in model, at http://10.0.0.55:8090/live/
sudo show face stop
sudo show start 10 --face --record                 # with her face (the bench running): each line goes to her face,
                                                   # the bot's view and her video are recorded; at the end
                                                   # stream_phone.mp4 (phone layout, the game 20 s late) is built
```

With `--face`, each line goes to the relay's `/live/line` (only the show's own line mp3s are accepted), the show
waits for it to air, and 12 s of her video are kept in hand (5 s froze her twice on 2026-12-30). `show finish` builds
the phone video with `addons/minecraft/stream_video.py --game-delay 20`: her lines aired a median 23 s after the
game moment they were about, so the game panel is shown 20 s late, like a streamer's delayed game feed.

Watch at http://10.0.0.55:8090/. After a change on the OptiPlex: `python3 -I addons/minecraft/show_box.py push`
(and `install` if a service or `box/show.sh` changed); after runs, `pull` before committing.

## Setting up a new box

`bash addons/minecraft/setup_box.sh` repeats the steps from 2026-12-29: packages, the server (Mojang's jar, sha1
checked), Mindcraft (tag and commit checked, then npm install), the show's tools and the display service, then the
show user, its keys, its code and services. Each step is skipped if already done. The script as a whole hasn't
been run on a fresh box yet.

## Known issues (2026-12-29; updated 2026-12-30)

- **The Beelink rebooted twice on 2026-12-30 under a sustained all-core load** (llama.cpp running a 12B model on
  14 and then 10 threads; memory and CPU temperature were fine). Until its cooling or power is checked, don't run
  CPU language models in the box. The show itself is a lighter load.
- On 2026-12-30 her first line with her face played with her mouth shut (the first speech after 25 s of silence);
  every later line was fine. To try: a short hello while the model warms up, before the recording starts.
- She reacts slowly (a median 23 s from a game moment to her voice). The recording hides it with the 20 s game
  delay; the lag itself still needs shortening (don't wait for a mannerism to end before a game line).
- The bot's in-game chat narrates everything. On stream it should be off, so every word is hers.
- With no goal, the bot waits out the night in a hole. The director should give it goals (planned).
- Mindcraft has no lockfile upstream. npm wrote one here, but the bot runs third-party npm code; it's sandboxed
  as its own user in the box, which can't read the show's keys.
- The bot asks the relay for "embeddings" (about 100 refused calls at each start); the relay allows only chat, so
  Mindcraft falls back to word overlap for its examples. Harmless; turn it off in the profile if the noise matters.
- In the bot's view some blocks show as grey "?" squares: the viewer draws Minecraft 1.21.4 textures for a 1.21.6
  world, so newer blocks have no picture. Fine for tests; the real camera won't have it.
- The camera: the real Minecraft client needs a Microsoft account that owns the game (David hasn't said yet). The
  fallback is Mindcraft's view renderer, which is plainer and slower.
