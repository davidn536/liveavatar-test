# Scoring rubric (shared by every model we test)

Score each clip 1-5 on every dimension. Whole numbers only, with a short note for anything below 4. Score **independently**: David watches the clips, and Claude works from frames and metrics without seeing David's scores. An optional third reviewer (a video-capable AI such as Gemini) gets this file and the clip. Compare scores afterwards and discuss any gap of 2 or more.

## How to watch

- Watch each clip twice: once at its native size, once full screen. Live viewers will see her full screen.
- Watch with sound. For lip sync, the transcript is in `inputs/voice_manifest.json`. Watch the words with p, b and m sounds, where both lips must close (e.g. "pancakes", "maple", "bacon", "probably", "promise").
- For consistency, put the first and last seconds side by side. Claude's `first_last.jpg` does this for each run.

## Dimensions and anchors

| Score | Likeness (vs the reference image) | Lip sync | Body motion |
|---|---|---|---|
| 5 | Indistinguishable from the reference all the way through | Every syllable matches; p/b/m lips close; no lag | Natural shoulders, torso and hands; varied and eased, like a real streamer |
| 4 | Clearly the same person; tiny shifts only on close inspection | Matches well; a few soft or late mouth shapes | Natural body movement with a few stiff or repeated moments |
| 3 | Recognizably her, but features shift (eyes, nose, jaw, hairline) | Generally in time but mushy; some p/b/m closures missing | Some body movement, but stiff, repetitive, too big or jittery |
| 2 | Looks like a sister or lookalike, not the same person | Often out of sync or under-articulated | Barely moves below the neck, or moves in a distracting way |
| 1 | A different person | Mouth unrelated to the audio | Head only or frozen, or chaotic |

| Score | Artifacts (warping, hands, flicker, teeth) | Stability (background, light, color) | Consistency (end vs start) |
|---|---|---|---|
| 5 | None seen, even on close inspection | Background, light and color fixed | Last frame matches first frame |
| 4 | Rare and minor, noticed only when looking for them | Tiny shifts that only show side by side | Minor change that only shows side by side |
| 3 | Noticeable now and then (finger count, teeth smear, edge shimmer) | Noticeable shift or breathing in color or light | Clearly changed (color, sharpness, face) but still her |
| 2 | Frequent and distracting | Background morphs or color drifts clearly | Looks noticeably different by the end |
| 1 | Constant or severe | Unstable throughout | Drifted to a different look or person |

**Idle (silence clip only).**

- Mouth stays closed: yes / no.
- She still looks alive (blinks, breathing, small movements): score 1-5.
- Any false talking or chewing: note it.

## Objective metrics (Claude computes these on the GPU box; supporting evidence, not the score)

- **Identity similarity:** ArcFace cosine similarity of her face to the reference image, sampled every 0.5 s. Drift is the mean of the first 5 s minus the mean of the last 5 s.
- **Background color shift:** ΔE (CIE76, Lab) of the top corner regions against the first frame. Flicker is the mean frame-to-frame change in those regions.
- **Mouth-audio match:** correlation of mouth opening (face landmarks) with the loudness of the audio, and the lag of the best match. A big lag means the audio and video are out of step.
- **Silence mouth activity:** how much the mouth opens during the silence clip. It should be near zero.

## Pass bar for a model's quality stage

- Likeness ≥ 4 and lip sync ≥ 4, by the mean of the independent scores.
- Body motion ≥ 3.
- No visible drift across 60 s:
  - Consistency ≥ 4.
  - Identity drift ≤ 0.05.
  - End-of-clip background ΔE ≤ 3.

  These two thresholds are provisional; adjust them once we've seen real numbers.
- Idle: the mouth stays closed in the silence clip.
