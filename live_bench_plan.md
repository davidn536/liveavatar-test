# Live test bench: plan for David's approval (2026-12-25)

> **History.** This is the plan as approved on 2026-12-25, before the bench was built. What was built differs in
> places (for example the session cap and the cost estimate): the built bench is described in `results.md`, "Live test
> bench", and how to run it in `README.md`, section 8.

Goal: watch her live in the browser and prompt her by hand. This speeds up testing mannerisms and checks whether the skip fix holds on a live model. Nothing here is built yet.

## What David gets

A new page, http://10.0.0.181:8000/live/, on the existing gallery server. The gallery, `/kashkick/` and `/upload/` stay exactly as they are.

- **The video:** her video, live, at the phone picture's size (448x832), labelled AI-generated.
- **The caption panel** beside it, like the captioned copies: a clock, what she's doing now (an idle mannerism or your prompt), and your queued prompt with what it's waiting for ("waits for: hair tuck").
- **Prompt controls:** a message box and Send, and a duration choice of 1, 3, 5 or 10 s. Durations round to the model's 1.28 s pieces: 1.3, 3.8, 5.1 and 10.2 s.
- **A Record button,** with a red dot and the elapsed time. A recording becomes a normal gallery run with a captioned copy.
- **An auto-stop countdown** ("auto-stop in 4:12"), reset by every prompt, and a Stop button.

## How she behaves

- **When you're not prompting:**
  - She rotates through the idle mannerisms you kept: eyes down to chat, hair tuck, hair touch, head turn, and head tilt + smile.
  - They come in random order, in the wordings that showed in Session 8 and 9, with calm stretches of random length between them.
  - The captions show these too.
- **When you send a prompt:**
  - It waits until her current mannerism finishes. If she's in a calm stretch, it starts at the next piece.
  - It runs for the duration you chose, then she has at least 2.6 s of calm, then the rotation resumes.
  - Several prompts queue in order.
- **Your text goes into the same scene description we always use,** in place of the mannerism sentence, so the room, the light and her look stay put.
- **No voice in this version.** Her mouth follows the audio, so "laugh" or "say hi" won't move her lips. Mannerisms and body moves will.
- **The skip fix runs on every piece before you see it,** with the back-up. The back-up remakes the piece before as well, so the bench always holds one finished piece back. This adds 1.28 s of delay and means you never see a piece that gets remade.

## Parts

### On the pod (new script `live_af.py`, plus a small patch 05 to AvatarForever)

- **The model:** loads once (about 3 min), then makes the video piece by piece, without end, on a silent soundtrack.
- **Your prompts:** the 24 GB text encoder stays loaded on the GPU, so a typed prompt is ready in about a second. Today each batch loads it from disk and frees it, which would take 10-30 s per prompt.
- **The director:** picks each piece's prompt (idle rotation, your queue, calm gaps) and logs it.
- **Delivery:** each kept piece goes out as JPEG frames over the existing SSH connection, tagged with its prompt and label. Your prompts, Record and Stop come back the same way. No pod port is opened to the internet.
- **Auto-stop:** with no prompt for 5 minutes, it stops making video and stops the pod with `runpodctl stop pod $RUNPOD_POD_ID`, the pod's own stop command. It does the same if the link to the OptiPlex drops for 2 minutes. The 3-hour auto-stop stays as the backstop.

### On the OptiPlex

- **`scripts/live_relay.py`:**
  - Holds the SSH connection and keeps a few seconds of video in hand.
  - Plays it to the page at a steady rate.
  - Listens only on 127.0.0.1:8001, so nothing new is opened on the network.
  - When Record is on, it saves what it plays to `runs/live_<date>_<time>/`. On stop, that becomes `video.mp4`, a captioned copy and a gallery entry.
- **`scripts/serve_site.py`:** one new page and one forwarding rule, `/live/...` to 127.0.0.1:8001.
  - I back it up first, then test the new version on a spare local port, checking that the gallery, KashKick, uploads and video seeking behave exactly as before.
  - The swap means a few seconds of downtime, at a time you OK.
  - It's shared with KashKick, hence asking.

## Testing before any GPU time

- **A stand-in model** (`live_af.py --fake`). It draws her picture with the piece number and the prompt on it, at about 20 frames a second, and fakes a skip now and then. The director, queue, skip hold-back, relay, page, recording and auto-stop all run end to end on the OptiPlex.
- **You can try the page for free** with the stand-in, before we rent anything.
- **Tests:** the director (waiting for a mannerism to end, the durations, calm gaps, a queue of several prompts), the link format, and the auto-stop.
- **An independent reviewer** checks the whole thing before the first GPU session.
- Heavy local checks run under a memory cap (lesson of 2026-12-24).

## First GPU session (needs your go)

- **Startup:** start the US pod `cgg3uzdxkyrqsn` with the 3-hour auto-stop, refresh setup (about 2 min) and load the model (about 3 min). That's roughly $0.40.
- **What I measure:** frames made per second, how long from Send until she reacts, GPU memory with the text encoder kept loaded, and skips caught.
- **You drive** for 20-40 minutes.
- **At the end,** let the 5-minute idle stop fire, and confirm from Runpod that the pod stopped.
- **Cost:** $4.39 an hour plus startup. Your $10.60 balance, keeping $3 in reserve, covers about 1.5 hours.

## Risks and open questions

1. **Speed.** At this size the GPU made 23-25 frames a second plain and about 20 with the skip fix. The video plays at 25. If it can't keep up, choose between:
   - playing slightly slower (about 22 fps, a little slow-motion; my pick);
   - short pauses while it catches up;
   - a slightly smaller picture.
2. **GPU memory:** keeping the text encoder loaded should come to about 66 of 80 GB, an estimate. If it doesn't fit, each prompt would take 10-30 s to prepare.
3. **Fast moves at a prompt switch** (s9_stream10 at 192 s). Waiting for the mannerism to end should help, but may not cure it.
4. **The pod's stop command** is an older version; I'll test it with a short timer first.
5. **Long sessions:** the 10-minute stream showed no drift. Live sessions would be capped at 30 minutes per run, restartable.
6. **Rules:** typed prompts must stay non-explicit (LTX's rules and ours); the page shows a reminder.

## Later (not in this version)

- A "play a Fish clip" button, so she can talk.
- A choice of picture (desk or phone).
- The pose guide as an option.
