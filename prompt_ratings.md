# Prompt ratings

AI-generated test video (invented persona); prompts are non-explicit. Written by `scripts/prompt_ratings.py` from `prompt_ratings.json`; don't edit this copy, it is rewritten after every rating. In the browser: http://10.0.0.181:8000/prompt_ratings.html

- **Good**: the prompt works on the model
- **Acceptable**: it doesn't always work, or doesn't quite do what it should, but still looks natural
- **Bad**: it doesn't work at all
- **Overall** is a prompt's most common rating; a tie goes to the latest. Ratings from the stand-in model are left out.

## Good (3)

| Prompt | Kind | Ratings | Last rated | Words given to the model |
|---|---|---|---|---|
| calm: relaxed, watching her screen (Session 8, i1 (calm only): "quite natural") | calm (her resting prompt) | 1 good | 2026-12-23 | She sits relaxed, looking at the camera and now and then at her screen just below it, with a soft, content expression. |
| eyes down to read chat, then back up (eyes down to chat: "responds well" (s9_idle_loop), the clearest one) | idle mannerism | 1 good | 2026-12-23 | She lowers her eyes and looks down at her screen below the camera, clearly reading, then lifts her eyes back to the camera. |
| touches her hair ("works great" (s9_idle_loop)) | idle mannerism | 1 good | 2026-12-23 | She lifts one hand and lightly runs her fingers through her hair, then lowers her hand. |

## Acceptable (3)

| Prompt | Kind | Ratings | Last rated | Words given to the model |
|---|---|---|---|---|
| tilts her head and smiles (works only some of the time, but looks good when it does (s9_idle_loop); the smile responds well) | idle mannerism | 1 acceptable | 2026-12-23 | She tilts her head slightly to one side and smiles softly at something on her screen. |
| tucks her hair behind her ear ("OK, keep" (s9_idle_loop); Claude read "OK" as acceptable) | idle mannerism | 1 acceptable | 2026-12-23 | She tucks a strand of hair behind her ear with one hand, then lowers her hand. |
| turns her head away, thinking (works only some of the time, but looks good when it does (s9_idle_loop)) | idle mannerism | 1 acceptable | 2026-12-23 | She turns her head to one side and looks away from the camera at something in the room, thinking, then turns back. |

## Bad (2)

| Prompt | Kind | Ratings | Last rated | Words given to the model |
|---|---|---|---|---|
| rests her chin on her hand (didn't work in i3 (Session 8); off limits anyway: no face touching) | idle mannerism | 1 bad | 2026-12-23 | She rests her chin on one hand, looking at her screen. |
| touches her necklace (failed in the 5-minute idle (Session 8)) | idle mannerism | 1 bad | 2026-12-23 | She touches her necklace lightly with her fingertips, then lowers her hand. |

## Dropped earlier, without a rating

- Lip bite, slow nod, twisting a strand of hair: dropped by David after Session 8 (2026-12-23). The lip bite and the small laugh never showed: her mouth follows the audio, so they need a sound in the track.
- Hair twirl: came out as a hair brush (kept after Session 8), then taken out of the loop after s9_idle_loop (2026-12-23; its start was too quick, a fast hand move); hair touch replaced it.
- Sigh, touching her body: doubtful (David, Session 8).
- Chin on hand and any other face touching: off limits for now (David, 2026-12-23).

## Every rating, newest first

| Rated (UTC) | Rating | Prompt | Where |
|---|---|---|---|
| 2026-12-23 00:00:00 | good | calm: relaxed, watching her screen | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | good | eyes down to read chat, then back up | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | good | touches her hair | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | acceptable | tucks her hair behind her ear | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | acceptable | tilts her head and smiles | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | acceptable | turns her head away, thinking | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | bad | rests her chin on her hand | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | bad | touches her necklace | earlier verdict (David's words, Claude's reading) |
