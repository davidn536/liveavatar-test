# GPU session runbook: Live Avatar quality check

Claude follows this during the GPU session. Before each phase it shows that phase, and runs it once David approves.
Before Phase 1 it re-reads the price and stock, checks that David is at his computer, and waits for his go.
Running cost is about $4.42/h: the H100 SXM at $4.39/h plus about $0.03/h for disk.
Keep at least $3 of balance: at $0, Runpod deletes the pod and its disk.

`HOST`, `PORT` = the pod's direct SSH address, from `get-pod` (`ssh.direct`).
`SSH = ssh -i ~/.ssh/runpod_ed25519 -p PORT root@HOST`, and `SCP = scp -i ~/.ssh/runpod_ed25519 -P PORT`.

## Phase 1: rent and set up (about 40 min, about $3)

1. Reads: `get-gpu-type` for the price and stock, `get-balance`, and `list-pods`, which should be empty.
2. `create-pod`:

   ```json
   {"name": "liveavatar-test", "image": "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404",
    "cloud": "SECURE", "gpu": {"id": "NVIDIA H100 80GB HBM3", "count": 1, "minCudaVersion": "12.8"},
    "disk": 50, "mounts": {"persistent": {"size": 200, "path": "/workspace"}},
    "ports": ["22/tcp"], "startSsh": true, "stopAt": "<now + 4 h, UTC>",
    "env": {"HF_HUB_DISABLE_TELEMETRY": "1"}}
   ```

   If the H100 SXM has no capacity, try H100 PCIe ($2.89/h), then H200 ($5.29/h). Quote the new price first.
3. `get-pod` read-back: confirm the GPU, the disk, the `stopAt` time and the SSH address. Log the rent time in `results.md`.
4. Test SSH: `SSH 'nvidia-smi; df -h /workspace; free -g'`.
5. Copy files:
   `SSH 'mkdir -p /workspace/scripts /workspace/inputs /workspace/logs'`, then
   `SCP scripts/*.sh scripts/*.py root@HOST:/workspace/scripts/`, then
   `SCP inputs/persona3_11x6.png inputs/la_prompt_*.txt inputs/smoke_prompt_dwarf.txt inputs/voice_ref.wav inputs/voice_ref.txt inputs/voice_pieces.json root@HOST:/workspace/inputs/`.
   Also copy the finished voice clips (`inputs/voice_*.wav`, `inputs/silence_30s.wav`, `inputs/voice_manifest.json`) if they were made on the OptiPlex.
6. Start the setup: `SSH 'mkdir -p /workspace/logs && (nohup bash /workspace/scripts/setup_gpu.sh > /workspace/logs/setup.log 2>&1 < /dev/null &)'`.
7. Watch `/workspace/logs/setup.log` until it shows `SETUP DONE` or `SETUP FAILED at: <step>`, and send David short updates.
   Check the torch version and FA3 in the sanity-check output.

## Phase 2: smoke test and 10 s gate (about 15 min)

The voice clips were made on the OptiPlex on 2026-12-17, so the voice step below is skipped unless they need re-making.

**Every render runs detached on the pod**, so a dropped SSH connection or a closed session can't kill a paid run.
Then Claude polls `run.log` and `summary.json`:

```
SSH 'mkdir -p /workspace/runs && cd /workspace && (nohup bash scripts/run_clip.sh NAME IMAGE AUDIO PROMPT > runs/NAME.console 2>&1 < /dev/null &)'
```

`IMAGE`, `AUDIO` and `PROMPT` are absolute `/workspace/...` paths. Keep the parentheses: without them `a && b &` puts the
whole chain in the background, and that wrapper holds the SSH session open until the render ends (seen 2026-12-17 with setup). The run is finished when `/workspace/runs/NAME/summary.json` exists.
Its console output, including the summary, is in `/workspace/runs/NAME.console`.

1. Voice, only if re-making (run setup with `SETUP_TTS=1` first; `/workspace/venv-tts/bin/python -I /workspace/scripts/tts_qwen.py`):
   - Run `check-ref`, then `make`, then `fit`, then copy the pieces and clips back so David can listen.
   - Re-make a bad piece with a **new** `--seed`; the same seed gives the same take.
2. Smoke test, which also warms the FP8 compile cache:
   - NAME `smoke`, with `NUM_CLIP=2` before `bash`.
   - IMAGE `/workspace/LiveAvatar/examples/dwarven_blacksmith.jpg`, AUDIO `/workspace/LiveAvatar/examples/dwarven_blacksmith.wav`, PROMPT `/workspace/inputs/smoke_prompt_dwarf.txt`.
   - Pass if: the summary says OK with "N params loaded" where N > 0; the video is 704x384 with audio.
     2 clips generate 3.72 s; the saved file can be that long or shorter. No problem lines, and the frames look sane.
3. Gate on the 10 s clip:
   - NAME `p10`, IMAGE `/workspace/inputs/persona3_11x6.png`, AUDIO `/workspace/inputs/voice_10s.wav`, PROMPT `/workspace/inputs/la_prompt_neutral.txt`.
   - Copy it back and run `metrics.py` on the OptiPlex. Look at the frames.
   - Continue only if she looks like herself and her lips move with the words.

## Phase 3: core runs (about 1-1.5 h)

Same detached command as above. Image `/workspace/inputs/persona3_11x6.png`, prompt `/workspace/inputs/la_prompt_neutral.txt`.
Copy each run back as soon as it finishes: `SCP -r root@HOST:/workspace/runs/NAME runs/`.

| NAME | AUDIO (`/workspace/inputs/…`) | Extra |
|---|---|---|
| p30 | voice_30s.wav | |
| p60 | voice_60s.wav | |
| idle | silence_30s.wav | |
| p10-bf16 | voice_10s.wav | `FP8=0` before `bash`. VRAM is tight in bf16 (about 75 of 80 GB estimated); if it runs out of memory, re-run as `p10-bf16b` with `--offload_kv_cache` added at the end |

On the OptiPlex, while the next run renders:

```
INSIGHTFACE_ROOT=localcheck/.insightface localcheck/venv/bin/python -I scripts/metrics.py runs/NAME/video.mp4 inputs/persona3_11x6.png runs/NAME/metrics --audio inputs/AUDIO
```

## Phase 4: optional, only while balance allows (check `get-balance` first)

In order:
1. 5-minute drift run.
2. Prompt test A: the laugh and wave prompts, with the same audio and seed.
3. `sample_fps=16`, if motion scored badly.
   - Edit `liveavatar/models/wan/wan_2_2/configs/shared_config.py`.
   - `settings.json` records the change, and the summary reads the fps from the video.
   - **Revert it right after**, with `git -C /workspace/LiveAvatar checkout -- liveavatar/models/wan/wan_2_2/configs/shared_config.py`, and confirm `git status` is clean.
4. Compile-on speed run.
5. persona4 camera-angle test. It needs its own 11:6 crop.
6. `--pose_video`.

## Session 2: restart and 10 s A/B batch (planned 2026-12-18)

Why: p10 looked bad to David: horrible hands, too-fast speech, poor quality. The likely causes and the plan are in `results.md` under "Session 1 findings".

1. Reads: `get-balance`, `get-pod ypj0juaqn3yowj` (should be EXITED), and `get-gpu-type` for the price. Check David is at his computer, then get his go.
2. `pod-action start` with `stopAt` = now + 3 h. Read back: RUNNING, GPU count 1, new `ssh.direct` HOST and PORT.
   - If ssh says "REMOTE HOST IDENTIFICATION HAS CHANGED" (the restarted container gets new host keys), run `ssh-keygen -R '[HOST]:PORT'` and connect again with `-o StrictHostKeyChecking=accept-new`.
   - If it won't start, or comes up with no GPU (the host's GPUs are taken): don't terminate it yet. That would lose the 50 GB of weights and the environments, about 40 min and $3 to rebuild.
     Wait 10-15 min and retry the start. Or read H100 stock, get a new price go, create the new pod **first**, and terminate the old one only once the new one works.
3. Copy the new files, with explicit destinations, then check that the sha256s match:
   `SCP scripts/run_clip.sh scripts/run_batch.sh root@HOST:/workspace/scripts/` (run_clip.sh changed: synced copy, settings recorded at the start)
   `SCP inputs/la_prompt_calm.txt inputs/la_prompt_calm_p51.txt inputs/persona51_11x6.png inputs/persona51_tight.png inputs/fish_script10.mp3 batches/session2.txt root@HOST:/workspace/inputs/`
   (`persona3_11x6.png` is already on the pod from session 1; check its sha256 too.)
4. Re-run setup (the container disk was wiped): `SSH 'mkdir -p /workspace/logs && (nohup bash /workspace/scripts/setup_gpu.sh > /workspace/logs/setup2.log 2>&1 < /dev/null &)'`.
   Wait for SETUP DONE, about 5 min.
5. Start the batch: `SSH 'mkdir -p /workspace/runs && (nohup bash /workspace/scripts/run_batch.sh /workspace/inputs/session2.txt > /workspace/runs/batch.console 2>&1 < /dev/null &)'`.
   - **Within about 10 s, check that `/workspace/runs/batch.log` says `BATCH START`.** If it says `BATCH REFUSED`, or nothing, read `batch.console` and fix it; the GPU is idling.
   - Follow `batch.log`. Copy each run back as it finishes, make its contact sheet, and tell David it's ready.
   - **David watches `video_synced.mp4`**, not `video.mp4`. Live Avatar drops the first 3 frames but adds the audio from 0 s, so in `video.mp4` the mouth leads the sound by about 120 ms (p10 measured 160 ms).
     `video_synced.mp4` holds the first frame 3 frames longer; the audio is never cut or shifted.
   - To stop after the current run: `SSH 'touch /workspace/runs/STOP'`. That and a pod stop are the only supported ways to end a batch: killing `run_batch.sh` leaves the render running.
   - If t7_p51_bf16 runs out of memory (about 74 of 80 GB is expected), run it again as `t7b_p51_bf16` with `--offload_kv_cache` in the EXTRA field.
   - Reading t6_p51_fps16:
     - Its video is 16 fps, so it plays choppier.
     - Its 4 clips against 6 make its RTF look about 1.5x better. That isn't comparable.
     - In metrics, compare its `best_lag_ms` with t2_p51's. Both carry the dropped-frame offset: 120 ms at 25 fps, 188 ms at 16 fps.
6. When the batch ends, or David has seen enough: stop the pod, read it back, and log the time and balance.

## Session 3: base Wan2.2-S2V-14B without Live Avatar (planned 2026-12-18)

Why: David wants to see the model Live Avatar sits on, by itself.
- It's offline only: 40 steps with guidance 4.5, so Wan's negative prompt is used, and 16 fps output.
- It allows higher resolution than Live Avatar.
- It uses the same weights already on the pod, at `/workspace/LiveAvatar/ckpt/Wan2.2-S2V-14B`.
- The official code is Wan-Video/Wan2.2 at commit 1ea34ff. It imports fine in the Live Avatar venv (checked on the OptiPlex: transformers 4.51.3, FA3 supported).

1. Reads, then David's go, as in Session 2 steps 1-2. If the host's GPU is taken, retry; don't terminate.
2. Run setup again to `setup3.log` (about 2 min). Then:
   `SSH 'cd /workspace && git clone -q https://github.com/Wan-Video/Wan2.2.git && git -C Wan2.2 checkout -q 1ea34ff && git -C Wan2.2 log -1 --format=%H'`.
3. `SCP scripts/run_wan.sh root@HOST:/workspace/scripts/`, then check its sha256.
4. Start both runs, 480p first so David sees one sooner, each with a 75 min limit:
   `SSH '(nohup bash -c "cd /workspace && timeout -k 2m 75m bash scripts/run_wan.sh w1_wan_832x448 inputs/persona51_tight.png inputs/fish_script10.mp3 inputs/la_prompt_calm_p51.txt; [[ -e runs/STOP ]] || SIZE=1024*704 timeout -k 2m 75m bash scripts/run_wan.sh w2_wan_1088x640 inputs/persona51_tight.png inputs/fish_script10.mp3 inputs/la_prompt_calm_p51.txt" > /workspace/runs/wan.console 2>&1 < /dev/null &)'`
   Within a minute, check that `runs/w1_wan_832x448/run.log` is growing.
5. Copy each run back, run metrics, rebuild the gallery, and tell David.
6. Stop the pod, read it back, and log the time and balance.

Estimate, unmeasured: a reported MI300X run took 36 min for an 8 s clip at 704x1024. So expect about 10-15 min for w1 and 30-40 min for w2, plus about 5 min of setup: around 55 min and $4.

## Session 4: AvatarForever, and a calmer prompt for Live Avatar (prepared 2026-12-18)

Why:
- **AvatarForever:**
  - It claims live speed (27 fps at 768x512 on one H100), upper-body motion and no drift.
  - It takes her picture (`--first-frame-condition-image-path`) and our voice, and keeps the voice unchanged in the output.
  - Its code is read and scanned: no network calls, no shell commands, weights loaded through safetensors only.
- **t8:** tests whether a "slow and smooth" prompt calms Live Avatar's jitter. Its 4 steps are fixed in the code, so that's the only knob left.

Before the session (OptiPlex, no GPU):
- David saves a Hugging Face read token in `~/.hf_token` (chmod 600) and accepts the Gemma license.
- `localcheck/venv/bin/python -I scripts/check_hf_token.py` must print `Gemma access: GRANTED`. It never prints the token.

1. Reads, then David's go, as in Session 2 steps 1-2. Retry if the host's GPU is taken; don't terminate.
2. Copy files, then check their sha256s:
   - `SCP scripts/setup_af.sh scripts/get_gemma.sh scripts/run_af.sh scripts/avatarforever_requirements.txt root@HOST:/workspace/scripts/`
   - `SCP inputs/persona51_3x2.png inputs/af_prompt_p51.txt inputs/la_prompt_slow_p51.txt batches/session4.txt root@HOST:/workspace/inputs/`
3. Setup (container disk wiped): `SSH 'mkdir -p /workspace/logs && (nohup bash /workspace/scripts/setup_gpu.sh > /workspace/logs/setup4.log 2>&1 < /dev/null &)'`.
   Wait for SETUP DONE, about 2 min.
4. Run three things at once, so the GPU renders while the downloads run:
   - a. Live Avatar t8 on the GPU:
     `SSH '(nohup bash /workspace/scripts/run_batch.sh /workspace/inputs/session4.txt > /workspace/runs/batch4.console 2>&1 < /dev/null &)'`.
     Check `batch.log` says BATCH START.
   - b. AvatarForever packages and checkpoint (46.2 GB):
     `SSH '(nohup bash /workspace/scripts/setup_af.sh > /workspace/logs/setup_af.log 2>&1 < /dev/null &)'`.
   - c. Gemma (24.4 GB). The token goes over SSH stdin and is never stored on the pod:
     `SSH 'bash /workspace/scripts/get_gemma.sh' < ~/.hf_token`. It runs in the foreground and ends with GEMMA DONE.
5. When `setup_af.log` says AF SETUP DONE, and t8 has finished (`==== t8` in `batch.log`), render AvatarForever twice, with the same seed:
   - af1 uses the model's defaults.
   - af2 adds ForeverCache (the authors' 23% speed-up).

   `SSH '(nohup bash -c "cd /workspace && timeout -k 2m 30m bash scripts/run_af.sh af1_p51 inputs/persona51_3x2.png inputs/fish_script10.mp3 inputs/af_prompt_p51.txt; [[ -e runs/STOP ]] || timeout -k 2m 30m bash scripts/run_af.sh af2_p51_cache inputs/persona51_3x2.png inputs/fish_script10.mp3 inputs/af_prompt_p51.txt --ar-history-feature-cache" > /workspace/runs/af.console 2>&1 < /dev/null &)'`

   Check `runs/af1_p51/run.log` is growing within a minute.
   - If it runs out of GPU memory: no offload option is documented. Read the error before trying anything else.
6. Copy the runs back and verify their sha256s. Run metrics with reference `inputs/persona51_3x2.png` for af and `inputs/persona51_tight.png` for t8. Add the runs to RUN_NOTES in make_gallery.py, rebuild the page, and tell David.
7. Stop the pod, read it back, and log the time and balance.

Speed fields in `summary.json`:
- `denoise_s`: the "Generating" progress bar only. Compare it with the 27 fps claim; that claim includes VAE decoding.
- `call_s`: the whole call, including loading 70 GB of models.

Estimate (unmeasured):
- Setup: about 15 min, overlapping t8 (about 9 min).
- Each AvatarForever run: about 3-5 min, mostly model loading.
- Total: about 35-45 min and $3-3.50, plus slack for one fix: budget 1 h, about $4.50.

Disk: about 80 GB is used now. This session adds about 46 + 24.4 GB of weights and about 10 GB of packages and cache, for about 160 of 200 GB.

## Session 5: AvatarForever, off-angle view and new avatars (prepared 2026-12-18)

Why: David liked AvatarForever af1c ("much, much better") and prefers it without ForeverCache (too smooth, an AI tell). He asked for the same 10 s test from an off-angle view, a 30 s clip, and his new avatars (the 60 s clip was dropped).
Inputs (all on the OptiPlex):
- Pictures, 3:2 crops: `inputs/persona41_3x2.png` (1020x680 at (195,70) of `inputs/new_images/persona41.png`, head turned about 24 degrees); `inputs/avatarA_front_3x2.png`, `avatarA_side_3x2.png`, `avatarB_front_3x2.png`, `avatarB_side_3x2.png`, `avatarC_side_3x2.png` (full-height 1224x816 crops of `inputs/avatars/*.png`, centred on the face).
- Audio: `inputs/fish_script10.mp3` (8.93 s) and David's `inputs/avatars/fish_script30.mp3` (39.9 s, unedited; natural pauses up to 1.6 s).
- Prompts: `inputs/af_prompt_p41.txt`, `af_prompt_p41_nogesture.txt` (no "gestures" in the default paragraph, against the hand lift) and `af_prompt_avatar*.txt`: each describes its picture, then af1c's two default paragraphs.
- Batch: `batches/session5.txt` (8 runs), run by `scripts/run_af_batch.sh` (rehearsed on the fake workspace: 225 and 1001 frames with sound, name reuse refused, STOP honoured).

1. Reads, David's go, `pod-action start` with `stopAt` = now + 3 h, read back (Session 2 steps 1-2).
2. Copy, then check the sha256s:
   - `SCP scripts/run_af_batch.sh root@HOST:/workspace/scripts/`
   - `SCP batches/session5.txt inputs/persona41_3x2.png inputs/avatar?_*_3x2.png inputs/af_prompt_p41*.txt inputs/af_prompt_avatar*.txt inputs/avatars/fish_script30.mp3 root@HOST:/workspace/inputs/`
3. `setup_gpu.sh` (container disk wiped), then `setup_af.sh` (everything is on the volume; it re-checks and skips). Wait for SETUP DONE, then AF SETUP DONE.
4. `SSH '(nohup bash /workspace/scripts/run_af_batch.sh /workspace/inputs/session5.txt > /workspace/runs/af_batch5.console 2>&1 < /dev/null &)'`. Check `af_batch.log` says BATCH START and `runs/af3_p41/run.log` grows.
   - Copy each finished run back while the next renders.
   - If a 40 s run runs out of memory: let the batch go on, and report it; don't retry blind.
5. Copy back, check sha256s, run metrics with each run's own picture as the reference, add RUN_NOTES, rebuild the page, tell David.
6. Stop the pod, read it back, log the time and balance.

Estimate (scaled from af1c, unmeasured for 40 s): rendering about 2.2 min per 10 s run and 3.1 min per 40 s run, about 23 min; with setup and copying about 30-35 min, $2.20-2.60.

## End

- `pod-action stop`, then `get-pod` to confirm it is EXITED. Log the stop time, hours and cost in `results.md`.
- Terminate it (`delete-pod`) only when David says the Live Avatar stage is done; until then a stopped pod still bills about $1.30/day for disk.
- After a stop and restart, re-run `setup_gpu.sh` first: the container disk (ffmpeg, gcc) is wiped, and the rest is skipped.
  (That was Live Avatar's setup, Sessions 1-5. For AvatarForever pods, use `scripts/live_session.sh refresh` or
  `SETUP=1 scripts/launch_batch.sh`, which run `setup_base.sh` then `setup_af.sh`: README.md, section 8.)
