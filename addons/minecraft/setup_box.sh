#!/usr/bin/env bash
# Set up the Minecraft side of the Nova gaming add-on inside claudebox (the LXD container on the Beelink), from the
# OptiPlex: bash addons/minecraft/setup_box.sh
# These are the steps done by hand on 2026-12-29, in order. Each one is skipped if already done; the whole script has
# not yet been run on a fresh box. Nothing here touches the Beelink host: everything happens over `ssh beelink-box`.
# Since 2026-12-29 the show runs in the box (David: "just transfer the keys over to the beelink"): step 5 copies the
# OpenRouter and Fish key files into /home/show (chmod 600, never printed), and since 2026-12-30 the RunPod SSH key;
# the bot itself still holds no key and reaches its AI through the relay (show-relay.service), which only user show
# runs.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BOX="ssh -o BatchMode=yes beelink-box"
MC_VERSION=1.21.6
MINDCRAFT_TAG=v0.2.0
MINDCRAFT_COMMIT=a678dd2a9a63a701b5b6de41af6f2fc021310947

echo "1. packages (Ubuntu's signed archive)"
$BOX 'sudo DEBIAN_FRONTEND=noninteractive apt-get update -q >/dev/null && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends openjdk-21-jre-headless nodejs npm git build-essential python3 pkg-config libcairo2-dev libpango1.0-dev libjpeg-dev libgif-dev librsvg2-dev libxi-dev libglu1-mesa-dev libglew-dev libxext-dev tmux jq unzip ca-certificates xvfb xauth sway xwayland mesa-utils libgl1-mesa-dri >/dev/null && echo "   ok: java $(java -version 2>&1 | head -1 | cut -d\" -f2), node $(node --version)"'

echo "2. Minecraft server $MC_VERSION (Mojang's jar, sha1 checked), user mc, listening inside the box only"
$BOX "bash -s" <<EOF
set -euo pipefail
id mc >/dev/null 2>&1 || sudo useradd --system --create-home --home-dir /srv/minecraft --shell /usr/sbin/nologin mc
if [ ! -f /srv/minecraft/server-$MC_VERSION.jar ]; then
  W=\$(mktemp -d); cd "\$W"
  curl -fsS https://piston-meta.mojang.com/mc/game/version_manifest_v2.json -o m.json
  url=\$(jq -r '.versions[] | select(.id=="$MC_VERSION") | .url' m.json); vsha=\$(jq -r '.versions[] | select(.id=="$MC_VERSION") | .sha1' m.json)
  curl -fsS "\$url" -o v.json; echo "\$vsha  v.json" | sha1sum -c --quiet
  curl -fsS "\$(jq -r .downloads.server.url v.json)" -o server.jar
  echo "\$(jq -r .downloads.server.sha1 v.json)  server.jar" | sha1sum -c --quiet
  sudo install -o mc -g mc -m 644 server.jar /srv/minecraft/server-$MC_VERSION.jar; rm -rf "\$W"
fi
if [ ! -f /srv/minecraft/eula.txt ]; then
  printf '# Mojang EULA (https://aka.ms/MinecraftEULA) accepted by the owner, David, on 2026-12-29, for this private test server.\neula=true\n' | sudo -u mc tee /srv/minecraft/eula.txt >/dev/null
fi
EOF
if ! $BOX 'sudo test -f /srv/minecraft/server.properties'; then
  PW=$(head -c 24 /dev/urandom | base64 | tr -d '/+=' | cut -c1-24)
  sed "s|^rcon.password=.*|rcon.password=$PW|" "$HERE/box/server.properties.template" | \
    $BOX 'sudo -u mc tee /srv/minecraft/server.properties >/dev/null && sudo chmod 600 /srv/minecraft/server.properties'
fi
$BOX 'sudo tee /etc/systemd/system/minecraft.service >/dev/null' < "$HERE/box/minecraft.service"
$BOX 'sudo systemctl daemon-reload && sudo systemctl enable --now minecraft.service >/dev/null 2>&1; systemctl is-active minecraft.service'

echo "3. Mindcraft $MINDCRAFT_TAG (commit checked), user mindcraft, no key"
$BOX "bash -s" <<EOF
set -euo pipefail
id mindcraft >/dev/null 2>&1 || sudo useradd --system --create-home --home-dir /srv/mindcraft --shell /bin/bash mindcraft
sudo -u mindcraft bash -c 'cd /srv/mindcraft && [ -d mindcraft ] || git clone -q --branch $MINDCRAFT_TAG --depth 1 https://github.com/mindcraft-bots/mindcraft.git mindcraft'
test "\$(sudo -u mindcraft git -C /srv/mindcraft/mindcraft rev-parse HEAD)" = "$MINDCRAFT_COMMIT" || { echo "Mindcraft commit differs"; exit 1; }
EOF
if [ -z "$($BOX 'sudo -u mindcraft git -C /srv/mindcraft/mindcraft status --short settings.js')" ]; then
  $BOX 'sudo -u mindcraft git -C /srv/mindcraft/mindcraft apply' < "$HERE/box/mindcraft_local_changes.diff"
fi
$BOX 'sudo -u mindcraft tee /srv/mindcraft/mindcraft/profiles/nova_bot.json >/dev/null' < "$HERE/box/nova_bot.json"
$BOX "sudo -u mindcraft bash -c 'cd /srv/mindcraft/mindcraft && printf \"{\\n  \\\"OPENROUTER_API_KEY\\\": \\\"not-a-key: calls go to the relay, which adds the real one\\\"\\n}\\n\" > keys.json && chmod 600 keys.json && [ -d node_modules ] || npm install --no-audit --no-fund >/srv/mindcraft/npm_install.log 2>&1'"
$BOX 'sudo -u mindcraft tee /srv/mindcraft/mindcraft/smoke_test.cjs >/dev/null' < "$HERE/box/smoke_test.cjs"
$BOX 'sudo -u mindcraft tee /srv/mindcraft/mindcraft/frame_grabber.mjs >/dev/null' < "$HERE/box/frame_grabber.mjs"

echo "4. the show's tools in /srv/show, and the virtual display for the bot's view"
$BOX 'sudo mkdir -p /srv/show/frames && sudo chown mindcraft:mindcraft /srv/show/frames'   # step 6 gives it to the game camera
$BOX 'sudo tee /srv/show/events.py >/dev/null && sudo chmod 755 /srv/show/events.py' < "$HERE/box/events.py"
$BOX 'sudo tee /srv/show/rcon.py >/dev/null && sudo chmod 755 /srv/show/rcon.py' < "$HERE/box/rcon.py"
$BOX 'sudo tee /etc/systemd/system/xvfb-bot.service >/dev/null' < "$HERE/box/xvfb-bot.service"
$BOX 'sudo systemctl daemon-reload && sudo systemctl enable --now xvfb-bot.service >/dev/null 2>&1; systemctl is-active xvfb-bot.service'
echo "5. the game camera (2026-12-30): the real Minecraft client (Prism Launcher), user camera, on the Radeon"
# Hardware: the Beelink's Radeon 680M is already in the box (/dev/dri/renderD128); headless sway draws the screen and
# wf-recorder records it with the GPU's H.264 encoder. The sign-in can't be scripted: once, by hand, start the screen
# (sudo show camera on fails without an account, so run sway as in game-camera.service and prismlauncher without -l in
# it, typing with `sudo -u camera camctl wtype -s 800 ...`, screenshots with grim), go through Prism's first-run
# wizard, Add Microsoft account, and David enters the code it shows at microsoft.com/link with his Game Pass account.
# His sign-in then lives in /srv/camera/.local/share/PrismLauncher/accounts.json (camera's home, chmod 700): never
# print or copy it. Java profile: novalevels.
$BOX 'sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends prismlauncher wf-recorder grim wtype >/dev/null && echo "   ok: prismlauncher $(dpkg-query -W -f "\${Version}" prismlauncher), wf-recorder, grim, wtype"'
$BOX 'id camera >/dev/null 2>&1 || sudo useradd --system --create-home --home-dir /srv/camera --shell /usr/sbin/nologin camera; sudo chmod 700 /srv/camera; sudo chown camera:camera /srv/show/frames'
CI=/srv/camera/.local/share/PrismLauncher/instances/camera
$BOX "sudo -u camera mkdir -p $CI/minecraft /srv/camera/.config/sway"
for f in instance.cfg mmc-pack.json minecraft/options.txt; do  # only if missing: the game rewrites them
  $BOX "sudo -u camera sh -c '[ -f $CI/$f ] || cat > $CI/$f'" < "$HERE/box/camera/${f#minecraft/}"
done
echo "6. the show: user show, its keys, its code (show_box.py push), its services and pages"
$BOX 'id show >/dev/null 2>&1 || sudo useradd --system --create-home --home-dir /home/show --shell /usr/sbin/nologin show; sudo chmod 700 /home/show'
$BOX 'echo "show ALL=(root) NOPASSWD: /usr/bin/python3 -I /srv/show/events.py --player Nova" | sudo tee /etc/sudoers.d/show-events >/dev/null && sudo chmod 440 /etc/sudoers.d/show-events && sudo visudo -cf /etc/sudoers.d/show-events'
$BOX 'sudo install -d -o show -g show -m 755 /srv/show/app'
for k in .openrouter_api_key .fish_api_key; do  # through ssh's stdin: the key is never printed or put in a command line
  $BOX "sudo -u show sh -c 'umask 077; cat > /home/show/$k'" < "$HOME/$k"
  [ "$(sha256sum < "$HOME/$k" | cut -c1-64)" = "$($BOX "sudo sha256sum /home/show/$k" | cut -c1-64)" ] && echo "   $k copied" || echo "   $k: COPY FAILED"
done
# the RunPod SSH key, for GPU sessions from the box (David, 2026-12-30: "copy our existing key"); the GitHub key stays
$BOX 'sudo install -d -m 700 -o show -g show /home/show/.ssh'
for k in .ssh/runpod_ed25519 .ssh/runpod_ed25519.pub; do
  m=077; [[ $k == *.pub ]] && m=022
  $BOX "sudo -u show sh -c 'umask $m; cat > /home/show/$k'" < "$HOME/$k"
  [ "$(sha256sum < "$HOME/$k" | cut -c1-64)" = "$($BOX "sudo sha256sum /home/show/$k" | cut -c1-64)" ] && echo "   $k copied" || echo "   $k: COPY FAILED"
done
python3 -I "$HERE/show_box.py" push
python3 -I "$HERE/show_box.py" install   # show-relay, show-pages, the bot's and the camera's units, /usr/local/bin/show
$BOX "cd /srv/show/app && sudo -u show python3 -I scripts/safety_page.py >/dev/null"
echo "done. In the box: sudo show start 20; pages at http://10.0.0.55:8090/ (addons/minecraft/README.md)."
