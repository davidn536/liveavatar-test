# Persona reference image: prompt and checklist

The test persona is invented, clearly adult and non-explicit. The look is a cozy gamer streamer, wide framing. The style reference was a TikTok gamer-streamer thumbnail that David picked on 2026-12-16. It shows a real creator, so it's for style and setting only; her face must not resemble that creator.

Make the image with any hyper-realistic generator, not FLUX. Current front-runners for photoreal portraits are GPT Image (in ChatGPT), Nano Banana Pro or Imagen 4 (in Gemini), and Midjourney. Try the same prompt on two of them and keep the most real-looking result.

## Prompt (copy everything between the lines)

---
Ultra-realistic photograph, 16:9 widescreen, framed like a livestream webcam shot at eye level. A fictional woman, clearly an adult of about 30, sits at a gaming desk facing the camera. The frame runs from just above the top of her head down to her mid-torso, with the edge of the desk and a glowing RGB mechanical keyboard along the bottom. Both hands rest relaxed on the desk beside the keyboard, fully visible, away from her face. She wears pastel-pink over-ear headphones with small cat ears. Her long pastel-pink hair falls behind her shoulders, off her face. She wears a plain, oversized white hoodie. She looks straight into the lens with a soft, relaxed, closed-mouth smile. A microphone on a boom arm sits off to one side of the frame, well away from her mouth. Behind her is a cozy gaming room, softly out of focus, glowing with purple and pink LED light. Her face is lit by a soft, even, white front light, so her skin tones look natural while the room glows pink and purple. Natural skin texture with visible pores, realistic individual hair strands, sharp focus on the eyes. Shot on a full-frame camera, 35 mm lens, f/2.8. No text, no captions, no logos, no watermark, and nothing in front of her face or mouth.
---

Tool notes:

- **Midjourney:** add `--ar 16:9 --style raw --no text, caption, logo, watermark, hand on face` at the end.
- **ChatGPT (GPT Image):** ask for a landscape 16:9 image. If it comes out too polished or "airbrushed", reply: "Make it look like an unretouched photo: natural skin texture, slight imperfections, no beauty filter."
- **Gemini:** start with "16:9 aspect ratio". Google adds an invisible SynthID watermark, which suits our AI-labeling rule.

## Checklist (I check these before we rent the GPU)

- [ ] 16:9 landscape, at least 1280x720 (bigger is fine)
- [ ] Head to mid-torso; top of head (and headphone ears) not cut off; desk and keyboard along the bottom
- [ ] Both hands visible and resting, not on the chin or face, with five normal-looking fingers each
- [ ] Soft closed-mouth smile, eyes to the lens
- [ ] Clearly an adult of about 30. She doesn't look like any famous or real person you know of, including the creator in the style reference
- [ ] Face evenly lit with natural skin tones; the colored light stays in the room
- [ ] Microphone off to the side; nothing in front of the mouth; no glasses
- [ ] No text, captions, logos or watermark anywhere, monitors and keyboard included

## Save it like this

- Files: `inputs/persona3.png` (front-facing, 1456x816, used first) and `inputs/persona4.png` (three-quarter angle, later camera-angle test). The originals `persona.png` and `persona2.png` (square) are superseded.
- Provenance: tool used: Midjourney · date: 2026-12-16 · prompt changes: David adjusted the prompt in Midjourney (persona3 front-facing, persona4 three-quarter angle)

Provenance matters if this face (or one like it) ever becomes the real product persona, because the rights to it come from the tool's terms.

## Version 2 request (after the first Live Avatar test, 2026-12-17)

Only if you have time; tonight's tests also work with crops of persona3.

Why: in p10 the model invented her hands (they're barely visible in persona3), and her face drifted towards a "generic" front-on version within 1.5 s. Persona3's head tilt may be part of the reason.

Same woman, room and outfit as persona3, with these changes:

- Head straight and level (no tilt), facing the camera squarely, eyes to the lens.
- Neutral, relaxed face with the mouth closed, or a very slight closed smile.
- Both forearms and hands resting on the desk in front of the keyboard, clearly visible, fingers relaxed and normal.
- Camera a little closer than persona3: top of head to just below the hands. She fills more of the frame.
- Everything else from the checklist above still applies (16:9, even light on the face, mic to the side, no text).

Midjourney: reuse your persona3 prompt with these lines added, `--ar 16:9 --style raw`, plus the persona3 image as a character reference (omni-reference `--oref` in V7, or `--cref` in older versions) so it stays the same face. Save it as `inputs/persona5.png`.

## Version 3: more avatars (2026-12-18)

David asked for different avatars to test alongside persona51 ("Maybe an asian girl, etc."). Five invented looks (A East Asian, B Black, C Latina, D South Asian, E red-haired), each with a FRONT and a SIDE (three-quarter, about 25 degrees) prompt: `inputs/avatar_prompts.txt` (copy on the video page at /previews/avatar_prompts.txt).
They keep what worked in persona51: head level, forearms on the desk with hands visible, mic off to the side, even white light on the face. They add no glasses and no dangling earrings (flicker), and a different room and outfit each, to test how well the model generalizes. The same checklist applies. Files: `inputs/avatarA_front.png`, `inputs/avatarA_side.png`, and so on.

## Version 4: mobile low-light format (2026-12-20)

Vertical 9:16, phone propped low and tilted up, dim colored room light, phone-camera grain. Two levels: super low (magenta LED strip only) and medium low (dim ceiling light plus a blue-violet LED strip). Prompts for persona51, Avatar A and Avatar B: `inputs/avatar_prompts_mobile.txt`. Style only, from two screenshots of real streamers in `inputs/uploads/`; never use those as a Midjourney reference.
