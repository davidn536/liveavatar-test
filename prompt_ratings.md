# Prompt ratings

AI-generated test video (invented persona); prompts are non-explicit. Written by `scripts/prompt_ratings.py` from `prompt_ratings.json`; don't edit this copy, it is rewritten after every rating. In the browser: http://10.0.0.181:8000/prompt_ratings.html

- **Good**: the prompt works on the model
- **Acceptable**: it doesn't always work, or doesn't quite do what it should, but still looks natural
- **Bad**: it doesn't work at all
- **Overall** is a prompt's most common rating; a tie goes to the latest. Ratings from the stand-in model are left out.

## Good (10)

| Prompt | Kind | Ratings | Last rated | Words given to the model |
|---|---|---|---|---|
| turns her head away, thinking (works only some of the time, but looks good when it does (s9_idle_loop)) | idle mannerism | 2 good, 1 acceptable | 2027-01-01 | She turns her head to one side and looks away from the camera at something in the room, thinking, then turns back. |
| take a sip of water from your water bottle. | typed prompt | 1 good, 1 bad | 2026-12-28 | take a sip of water from your water bottle. |
| touches her hair ("works great" (s9_idle_loop)) | idle mannerism | 2 good | 2026-12-28 | She lifts one hand and lightly runs her fingers through her hair, then lowers her hand. |
| calm: relaxed, watching her screen (Session 8, i1 (calm only): "quite natural") | calm (her resting prompt) | 1 good | 2026-12-23 | She sits relaxed, looking at the camera and now and then at her screen just below it, with a soft, content expression. |
| eyes down to read chat, then back up (eyes down to chat: "responds well" (s9_idle_loop), the clearest one) | idle mannerism | 1 good | 2026-12-23 | She lowers her eyes and looks down at her screen below the camera, clearly reading, then lifts her eyes back to the camera. |
| lift both hands above your head. | typed prompt | 1 good | 2026-12-28 | lift both hands above your head. |
| look up toward the ceiling. | typed prompt | 1 good | 2026-12-28 | look up toward the ceiling. |
| make a shocked face. | typed prompt, whole prompt | 1 good | 2027-01-01 | make a shocked face. |
| raise up your right hand. | typed prompt | 1 good | 2026-12-28 | raise up your right hand. |
| She brings a black smartphone up from below the desk and holds it in both hands in front of her chest. | typed prompt | 1 good | 2026-12-28 | She brings a black smartphone up from below the desk and holds it in both hands in front of her chest. |

## Acceptable (4)

| Prompt | Kind | Ratings | Last rated | Words given to the model |
|---|---|---|---|---|
| tucks her hair behind her ear ("OK, keep" (s9_idle_loop); Claude read "OK" as acceptable) | idle mannerism | 1 good, 2 acceptable | 2026-12-28 | She tucks a strand of hair behind her ear with one hand, then lowers her hand. |
| make a sad face. | typed prompt, whole prompt | 1 acceptable | 2027-01-01 | make a sad face. |
| place hands above head. | typed prompt | 1 acceptable | 2027-01-01 | place hands above head. |
| tilts her head and smiles (works only some of the time, but looks good when it does (s9_idle_loop); the smile responds well) | idle mannerism | 1 acceptable | 2026-12-23 | She tilts her head slightly to one side and smiles softly at something on her screen. |

## Bad (11)

| Prompt | Kind | Ratings | Last rated | Words given to the model |
|---|---|---|---|---|
| place your finger on your lip. | typed prompt | 1 good, 1 bad | 2026-12-28 | place your finger on your lip. |
| do a fake cry. | typed prompt, whole prompt | 1 bad | 2027-01-01 | do a fake cry. |
| flex your bicep. | typed prompt | 1 bad | 2026-12-28 | flex your bicep. |
| lifts her arm up and sniffs her armpit. | typed prompt | 1 bad | 2026-12-28 | lifts her arm up and sniffs her armpit. |
| put your hair up in a bun. | typed prompt | 1 bad | 2026-12-28 | put your hair up in a bun. |
| rests her chin on her hand (didn't work in i3 (Session 8); off limits anyway: no face touching) | idle mannerism | 1 bad | 2026-12-23 | She rests her chin on one hand, looking at her screen. |
| she plays with her necklace. | typed prompt | 1 bad | 2026-12-28 | she plays with her necklace. |
| she rolls up her sleeve. | typed prompt | 1 bad | 2026-12-28 | she rolls up her sleeve. |
| she stands up from her chair. | typed prompt | 1 bad | 2026-12-28 | she stands up from her chair. |
| she stick her tongue out in a playful manner. | typed prompt | 1 bad | 2026-12-28 | she stick her tongue out in a playful manner. |
| touches her necklace (failed in the 5-minute idle (Session 8)) | idle mannerism | 1 bad | 2026-12-23 | She touches her necklace lightly with her fingertips, then lowers her hand. |

## Dropped earlier, without a rating

- Lip bite, slow nod, twisting a strand of hair: dropped by David after Session 8 (2026-12-23). The lip bite and the small laugh never showed: her mouth follows the audio, so they need a sound in the track.
- Hair twirl: came out as a hair brush (kept after Session 8), then taken out of the loop after s9_idle_loop (2026-12-23; its start was too quick, a fast hand move); hair touch replaced it.
- Sigh, touching her body: doubtful (David, Session 8).
- Chin on hand and any other face touching: off limits for now (David, 2026-12-23).

## Every rating, newest first

| Rated (UTC) | Rating | Prompt | Where |
|---|---|---|---|
| 2027-01-01 09:44:17 | bad | do a fake cry. | live, session 1 at 6:17.3, seed 420, 5 s, in recording live_2027-01-01_093644 at 5:56.9 |
| 2027-01-01 09:43:42 | good | make a shocked face. | live, session 1 at 5:54.3, seed 420, 5 s, in recording live_2027-01-01_093644 at 5:33.9 |
| 2027-01-01 09:43:03 | acceptable | make a sad face. | live, session 1 at 5:17.2, seed 420, 5 s, in recording live_2027-01-01_093644 at 4:56.8 |
| 2027-01-01 09:41:39 | good | turns her head away, thinking | live, session 1 at 4:17.0, seed 420, in recording live_2027-01-01_093644 at 3:56.6 |
| 2027-01-01 09:39:26 | acceptable | place hands above head. | live, session 1 at 2:18.0, seed 420, 5 s, in recording live_2027-01-01_093644 at 1:57.6 |
| 2026-12-28 04:59:33 | good | turns her head away, thinking | live, session 1 at 11:28.4, seed 420 |
| 2026-12-28 04:58:43 | bad | lifts her arm up and sniffs her armpit. | live, session 1 at 10:52.5, seed 420, 10 s |
| 2026-12-28 04:57:47 | good | touches her hair | live, session 1 at 10:19.2, seed 420 |
| 2026-12-28 04:56:43 | bad | she stands up from her chair. | live, session 1 at 9:22.9, seed 420, 10 s |
| 2026-12-28 04:55:57 | bad | she plays with her necklace. | live, session 1 at 8:44.5, seed 420, 10 s |
| 2026-12-28 04:54:19 | bad | she stick her tongue out in a playful manner. | live, session 1 at 7:32.8, seed 420, 10 s |
| 2026-12-28 04:53:26 | bad | she rolls up her sleeve. | live, session 1 at 6:53.2, seed 420, 10 s |
| 2026-12-28 04:52:33 | good | She brings a black smartphone up from below the desk and holds it in both hands in front of her chest. | live, session 1 at 6:23.7, seed 420, 10 s |
| 2026-12-28 04:50:13 | good | take a sip of water from your water bottle. | live, session 1 at 4:43.9, seed 420, 10 s |
| 2026-12-28 04:50:09 | good | tucks her hair behind her ear | live, session 1 at 4:40.0, seed 420 |
| 2026-12-28 04:49:43 | bad | take a sip of water from your water bottle. | live, session 1 at 4:19.6, seed 420, 5 s |
| 2026-12-28 04:48:59 | bad | flex your bicep. | live, session 1 at 3:48.8, seed 420, 5 s |
| 2026-12-28 04:48:20 | good | lift both hands above your head. | live, session 1 at 3:25.8, seed 420, 3 s |
| 2026-12-28 04:47:45 | bad | place your finger on your lip. | live, session 1 at 2:53.8, seed 420, 3 s |
| 2026-12-28 04:46:54 | good | place your finger on your lip. | live, session 1 at 2:16.7, seed 420, 10 s |
| 2026-12-28 04:46:09 | bad | put your hair up in a bun. | live, session 1 at 1:44.7, seed 420, 5 s |
| 2026-12-28 04:45:17 | good | look up toward the ceiling. | live, session 1 at 1:15.2, seed 420, 5 s |
| 2026-12-28 04:45:10 | acceptable | tucks her hair behind her ear | live, session 1 at 1:11.4, seed 420 |
| 2026-12-28 04:44:49 | good | raise up your right hand. | live, session 1 at 0:53.5, seed 420, 5 s |
| 2026-12-23 00:00:00 | good | calm: relaxed, watching her screen | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | good | eyes down to read chat, then back up | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | good | touches her hair | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | acceptable | tucks her hair behind her ear | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | acceptable | tilts her head and smiles | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | acceptable | turns her head away, thinking | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | bad | rests her chin on her hand | earlier verdict (David's words, Claude's reading) |
| 2026-12-23 00:00:00 | bad | touches her necklace | earlier verdict (David's words, Claude's reading) |
