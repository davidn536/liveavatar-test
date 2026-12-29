# Minecraft add-on (the gaming show)

A bot plays Minecraft and she commentates. This folder is the add-on: the core (her face, voice, brain, rules,
relay) lives in `scripts/` and works with or without it. Started 2026-12-29. Design and build order:
`dev/pages/architecture/index.html`.

## Where things run

- **claudebox**, an unprivileged LXD container on the Beelink (`ssh beelink-box`; built by David's other Claude
  session, "Projects on the Optiplex").
  - It reaches the internet only, never the home network, so the OptiPlex starts every connection.
  - Never change the Beelink host, the `claudebox_lock` nft table or the LXD config. Ask that session for new ports,
    devices or nesting.
  - `/srv/minecraft`: the Minecraft 1.21.6 server, user `mc`, service `minecraft.service`. It listens on
    127.0.0.1:25565 and offline mode, which is fine because nothing outside the box can reach it. RCON is on
    127.0.0.1:25575, and its password is in `server.properties`, readable by `mc` only. David accepts Mojang's
    EULA (2026-12-29).
  - `/srv/mindcraft/mindcraft`: Mindcraft v0.2.0 (MIT, commit a678dd2a), user `mindcraft`.
    - The bot is named Nova, with profile `profiles/nova_bot.json`. Its model is DeepSeek V4.1 Flash through the
      relay.
    - Local changes are in `box/mindcraft_local_changes.diff`:
      - `mineflayer` is pinned to 4.39.0 so Mindcraft's patch applies;
      - `settings.js` is set for this server, the survival profile, a first task in `init_message`, and vision off.
    - `keys.json` holds no key.
    - MindServer, the bot's web page, is on box port 8080, which is http://10.0.0.55:8081 from the home network.
  - `/srv/show`: `events.py`, the event tap (JSON lines on stdout), and `rcon.py`, which sends one console command.
    `frames/latest.jpg` holds the bot's latest view, written by `frame_grabber.mjs`.
  - `xvfb-bot.service`: display :99, so Mindcraft's view renderer has a GL context. It renders in software, which
    is enough at about 2 frames a second. Headless sway with Xwayland renders on the Radeon 680M (glxgears about
    60 fps, 2026-12-29); use it for the real camera.
- **OptiPlex**:
  - `brain_relay.py` (settings in `bot_brain.json`) is the bot's AI service. An SSH reverse tunnel carries the bot's
    calls to 127.0.0.1:8765 here. The relay adds the OpenRouter key, allows 4 models, caps each answer, and stops
    at $1 of bot spending or the project's cap. It logs every call to `runs/live_logs/api_spend.jsonl`
    (purpose "bot") and `runs/live_logs/bot_brain.jsonl`.
  - `commentator.py` is the dry run. It reads the event tap over SSH, a small director picks moments, and her brain
    (the funny trial's persona plus the live rules and checks) writes a line, which Fish voices. It writes
    `runs/minecraft_dryrun_DATE/`, and the page is http://10.0.0.181:8000/minecraft_dryrun_DATE/.

## Running a dry run

1. On the OptiPlex, start the relay and the tunnel:
   ```
   python3 -I addons/minecraft/brain_relay.py
   ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -R 127.0.0.1:8765:127.0.0.1:8765 beelink-box
   ```
2. In the box, start the bot (as `mindcraft`, in tmux), with DISPLAY=:99 for its view:
   ```
   ssh beelink-box
   sudo -u mindcraft bash -c 'cd /srv/mindcraft/mindcraft && tmux new-session -d -s mindcraft "DISPLAY=:99 node main.js 2>&1 | tee -a /srv/mindcraft/run.log"'
   ```
3. Give it a goal through Mindcraft:
   ```
   sudo -u mindcraft bash -c 'cd /srv/mindcraft/mindcraft && node tests/talk.js Nova "!goal(\"build a small house\")"'
   ```
   Move it or set the time: `sudo -u mc python3 -I /srv/show/rcon.py "time set 1000"`.
4. On the OptiPlex: `python3 -I addons/minecraft/commentator.py --minutes 20`.

To stop: Ctrl-C the commentator; in the box, `sudo -u mindcraft tmux kill-session -t mindcraft`; then stop the
relay and the tunnel. The server can keep running (`pause-when-empty-seconds` idles it).

## Setting up a new box

`bash addons/minecraft/setup_box.sh` repeats the steps from 2026-12-29: packages, the server (Mojang's jar, sha1
checked), Mindcraft (tag and commit checked, then npm install), the show's tools and the display service. Each
step is skipped if already done. The script as a whole hasn't been run on a fresh box yet.

## Known issues (2026-12-29)

- The bot's in-game chat narrates everything. On stream it should be off, so every word is hers.
- With no goal, the bot waits out the night in a hole. The director should give it goals (planned).
- Mindcraft has no lockfile upstream. npm wrote one here, but the bot runs third-party npm code; it's sandboxed
  as its own user in the box, with no key.
- The camera: the real Minecraft client needs a Microsoft account that owns the game (David hasn't said yet). The
  fallback is Mindcraft's view renderer, which is plainer and slower.
