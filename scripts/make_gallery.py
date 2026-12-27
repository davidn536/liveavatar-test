#!/usr/bin/env python3
"""Write runs/index.html: one page showing every rendered video, newest session first, with a few numbers.

usage: python3 -I scripts/make_gallery.py      (re-run after copying new runs back)
Serve it on the home network with:  python3 -m http.server 8000 --bind 10.0.0.181 --directory runs
then open http://10.0.0.181:8000 in a browser. Videos play in the page; right-click one to save it.
"""
import html
import json
from pathlib import Path

RUNS = Path(__file__).resolve().parent.parent / "runs"

# Order and one-line description of each run. Runs not listed here are added at the end.
RUN_NOTES = [
    ('s10x_hands_objects', "SESSION 10 (2026-12-24), WHAT CAN SHE DO? Hands and objects, 89 s, phone picture, your Fish clips. Counting: 1.0 s 'Okay chat, let's count', a prompt per finger at 4.8, 6.1, 8.7, 10.0 and 12.5 s, hand down at 13.8 s. Phone: 21.5 s reaches down out of view, 24.0 brings it up, 25.3 types with her thumbs, 30.4 puts it back. Chips: 40.7 s brings up the bag, 43.2 takes one and eats it, 45.6-48.5 a crunch sound, 48.4 'mmm, so good', 56.0 puts the bag down. Mug: 61.2 s picks it up, 63.7 sips, 66.3 sets it down. Water bottle: 76.5 s picks it up, 79.1 drinks, 81.6 sets it down. Skip fix and missed-word fix on. Watch 'with prompt captions'."),
    ('s10x_hands_objects_s421', 'SESSION 10 (2026-12-24), WHAT CAN SHE DO? The same hands-and-objects video with another random seed (421), to see how much is luck. Same times as s10x_hands_objects.'),
    ('s10x_reactions_pointing', "SESSION 10 (2026-12-24), WHAT CAN SHE DO? Reactions and pointing, 68 s. Wave: 1.0 s greets a new viewer ('hi'). Counting with one prompt for all five numbers: 11.2 s gets ready, 13.8-24.0 s counts one to five, 24.0 s hand down. Face: 31.7 s shock at her screen, 33.0 s face in her hands (disappointed), 36.8 s lowers her hands, 38.1 s 'oh no... I can't believe I did that'. Pointing (silent): 50.9 s top right, 56.0 s top left, 61.2 s down. ALSO 'pointing with placeholder cards': a card sits where she should point, standing in for a screenshot edited in later."),
    ('s10x_reactions_pointing_s421', 'SESSION 10 (2026-12-24), WHAT CAN SHE DO? The same reactions-and-pointing video with another random seed (421). Same times as s10x_reactions_pointing, and it has the placeholder-card copy too.'),
    ('s10x_get_up', "SESSION 10 (2026-12-24), WHAT CAN SHE DO? Out of the chair, 85 s. Camera start: 1.0 s reaches to the phone, 3.6 s pulls her hand away (ALSO 'camera-start cut': the video from the moment her hand covers the lens, like turning a phone camera on). Be right back: 11.2 s 'hold on, chat, I'll be right back', 15.1 s stands up and leaves, 17.6 s empty chair, 21.5 s comes back and sits, 24.0 s 'okay, I'm back!'. Jumping jacks: 34.3 s stands up, 36.8 s jumping jacks, 43.2 s sits back down. TikTok-style dance: 52.2 s stands up, 54.8 s dances, 62.4 s sits back down. Chair dance: 71.4-81.6 s. All silent except the two lines. Expect trouble here: whole-body moves are the hardest thing for this model."),
    ('s10x_get_up_s421', 'SESSION 10 (2026-12-24), WHAT CAN SHE DO? The same out-of-the-chair video with another random seed (421). Same times as s10x_get_up, with its own camera-start cut.'),
    ('s10x_count_desk', "SESSION 10 (2026-12-24), WHAT CAN SHE DO? Counting on her fingers, 19 s, on the DESK picture (persona51, 768x512) where her hands are bigger in the frame. 1.0 s 'Okay chat, let's count', a prompt per finger at 4.8, 6.1, 8.7, 10.0 and 12.5 s, hand down at 13.8 s. Compare with the counting at the start of s10x_hands_objects (phone picture)."),
    ('s10x_game', "SESSION 10 (2026-12-24), WHAT CAN SHE DO? Game reactions, 60 s: she plays and reacts to an original test game (drawn by Claude, played by a bot, game seed 172) with your Fish clips: 3.6 s 'phew' (a near miss), 11.2 s 'NOOO' (hits a spike), 20.2 s 'Yes!' (catches a star), 27.9 s 'Let's gooo', 34.3 s 'Yesss' with a laugh, 45.8 s 'no no no' (hits a spike). Eyes on her screen in between. Watch 'GAME REACTIONS': her on top, the game below, so you can see whether she reacts on cue."),
    ('s10x_game_s421', "SESSION 10 (2026-12-24), WHAT CAN SHE DO? The same game-reaction video with another random seed (421) for her; the game is the same (seed 172). Watch 'GAME REACTIONS'."),
    ('s10_stream10_mouth', "SESSION 10, THE MISSED-WORD FIX: s9_stream10 again (same 10-minute stream, same seed), with the skip fix (now with the back-up) and the new missed-word check. RESULT: the fix doesn't work. 4 words are still missed (63.1, 126.4, 174.3 and 571.3 s); s9_stream10 had 6. Each was remade 6 times and her mouth stayed shut on the same word every time. The two that went away ('honestly' at 321 s among them) went by luck, because the video took a different path. The misses sit on particular words in your clips: the serious reply's first word after the pause, and a word about 17.5 s into the weird reply. See 'close-ups of the missed words'. Skips: 1 small one left, at 260.3 s."),
    ("s9_r5_backup", "SESSION 9 (overnight 2026-12-23), THE BEST ONE: the 5-minute rehearsal again with the skip fix fully on (redo a piece up to 3 times, and if all 3 fail, redo the piece before it too). 0 skips left (last night's version had 10). 12 pieces were caught and remade; 2 needed the back-up. Still there at 8 s: a quick hand flick toward the camera as the funny reply starts (a fast gesture, not a cut). Compare with s8b_rehearsal5 at 77 s and 263-269 s. ALSO: the game-stream mock-up link below (the first minute of this clip as a phone stream with a game under her)."),
    ("s9_stream10", "SESSION 9: a 10-minute stream, your three replies four times each with 15-22 s of idle between them, idle using only the mannerisms you kept (eyes down to chat, hair tuck, hair touch, hair brush/twirl, head turn, head tilt). Skip fix on (without the back-up, which came later). 21 skips caught and remade, 1 left, at 8 s (the funny reply's start; the back-up fixes that one in s9_r5_backup). Watch 'with prompt captions'."),
    ("s9_idle_loop", "SESSION 9: 5 minutes of idle with only the mannerisms you kept, about 30 of them with calm stretches between. Skip fix on: 2 caught and remade, 0 left. Does it look natural, and which mannerisms show?"),
    ("s9_long_idle_redo", "SESSION 9: s8b_long_idle (your #10) again, same everything plus the skip fix. Last night's had 6 skips (one at 68 s that you saw); this one has 0 (7 caught and remade). Identical to last night's up to 13.8 s, where the first remade piece starts."),
    ("s9_r4_redo", "SESSION 9: s8_r4_rehearsal (your #9) again, same everything plus the skip fix. Last night's had 5 skips; this one has 0 (1 caught at 27.1 s, remade twice). Identical to last night's up to 26.6 s; after that the video takes a different path."),
    ("s9_r5_redo", "SESSION 9: s8b_rehearsal5 (your #12) again with the skip fix (no back-up yet). 10 skips last night, 2 left here (8 s and 269 s, both where the funny reply starts). Superseded by s9_r5_backup, which fixes those two."),
    ("s9_r5_readlead", "SESSION 9 test: like s9_r5_redo, but each 'reading' prompt starts 1.28 s before her voice. It made no difference to the two stubborn skips, so the cause is the funny clip's start, not the prompt switch. Not worth watching."),
    ("s8b_rehearsal5", "FOLLOW-UP (overnight): 5-minute stream rehearsal, your three replies twice (second round in a different order), 15-22 s of idle between them. About 10 broken-looking moments (1.9 a minute), most while she laughs in the funny answers. New: jump cuts, where the picture changes in one frame like an edited video (77.2 s, to a close-up; three at 263-269 s). Her colours hold to the end. Watch 'with prompt captions'. NEW (2026-12-23): \"skips frozen\" copies: 10 half-second freezes cover the skips (4.8 s in all)."),
    ("s8b_long_idle", "FOLLOW-UP (overnight): 5 minutes of silence, 35 mannerisms from both sets with calm stretches between. No drift: she ends looking as she started. 4 broken-looking moments: blurry hand sweeps at 131.6, 225.7 and 276.3 s, and a small jump cut at 67.8 s. The sighs stay gentle. NEW (2026-12-23): \"skips frozen\" copies: the skip detector finds 6 (3.5 s frozen). See s9_long_idle_redo for the fixed version."),
    ("s8b_idle_v2", "FOLLOW-UP (overnight): the five mannerisms that didn't show in i2/i3, reworded more plainly and held twice as long (3.8 s). Chin on hand, head turn and eyes down now show; the lip bite still doesn't. Nothing looked broken."),
    ("s8_r4_rehearsal", "STREAM REHEARSAL: the three chat replies with idle stretches between them. How many bursts (lurches, blurry hand flicks, jumps)? Watch 'with prompt captions'. NEW (2026-12-23): \"skips frozen\" copies: 5 half-second freezes cover the skips, at 27.0, 52.8, 123.7, 137.4 and 141.1 s."),
    ("s8_r1_funny", "CHAT REPLY, funny: she reads the message (looking down), then answers amused. Does her face match the mood?"),
    ("s8_r2_serious", "CHAT REPLY, serious: she reads the message, then answers calm and sincere. Does her face match the mood?"),
    ("s8_r3_weird", "CHAT REPLY, weird: she reads the message, then answers puzzled, then amused. Does her face match the mood?"),
    ("s8_i1_calm", "IDLE, 60 s of silence, calm prompt only. Does she look alive (blinking, breathing), mouth closed?"),
    ("s8_i2_idleA", "IDLE mannerisms A: hair tuck, hair twirl, head tilt + smile, lip bite, glance at chat, slow nod. Did she do each one, did it look natural, did her hands hold up? Watch 'with prompt captions'."),
    ("s8_i3_idleB", "IDLE mannerisms B: shoulder roll, chin on hand, sigh, look aside, necklace, small laugh. Did she do each one, did it look natural, did her hands hold up? Watch 'with prompt captions'."),
    ("s8_i4_idleA_seed421", "IDLE mannerisms A again, another random seed: does each mannerism look different from i2?"),
    ("s8_i5_moods", "IDLE moods, 20 s each: reading chat, dreamy, playful. Which idle mood looks most like a real streamer?"),
    ("s7a_base", "MOTION CONTROL test, baseline: dark hair with bangs, mobile 448x832, 10 s Fish clip, no control (compare the others with this)"),
    ("s7b_hold", "MOTION CONTROL: pose guide 'hold still' (Union Control IC-LoRA). Does she stay put, hand at the collarbone? Guide beside her: 'all files', then side_by_side.mp4."),
    ("s7c_move", "MOTION CONTROL: pose guide 'move': hand drops to the desk at 3-4 s, head tilts, back at 6-7 s. Does she follow? Guide beside her: 'all files', then side_by_side.mp4."),
    ("s7d_schedule", "PROMPT SWITCH mid-clip: normal, then 'bursts out laughing' from 3.5 s, back to normal from 6.5 s. Does she laugh on cue?"),
    ("s7e_move_half", "MOTION CONTROL: as s7c but the guide at half strength. Softer, or ignored? Guide beside her: 'all files', then side_by_side.mp4."),
    ("s7f_lora_only", "CONTROL CHECK: the pose LoRA loaded but no guide video. Does the LoRA alone change her? (should look like s7a) Next to s7a: 'all files', then vs_s7a_side_by_side.mp4 (s7a left, s7f right)."),
    ("s7g_hold_40s", "MOTION CONTROL: 'hold still' guide over a 40 s Fish clip. Does it stop the af18-style wave?"),
    ("af11_mob_low1_10s", "MOBILE 9:16 (448x800), blonde, super-low light (magenta LED), 10 s Fish clip"),
    ("af12_mob_low2_10s", "MOBILE 9:16 (448x800), dark hair with bangs, super-low light (magenta LED), 10 s Fish clip"),
    ("af13_mob_low3_10s", "MOBILE 9:16 (448x800), red hair, super-low light (magenta LED), 10 s Fish clip"),
    ("af14_mob_med1_10s", "MOBILE 9:16 (448x800), pale pink-blonde, medium-low light, 10 s Fish clip"),
    ("af15_mob_med2_10s", "MOBILE 9:16 (448x800), dark hair with bangs, medium-low light, 10 s Fish clip"),
    ("af16_mob_med3_10s", "MOBILE 9:16 (448x800), red hair, medium-low light, 10 s Fish clip"),
    ("af17_mob_low1_40s", "MOBILE 9:16 (448x800), blonde, super-low light (magenta LED), 40 s Fish clip"),
    ("af18_mob_low2_40s", "MOBILE 9:16 (448x800), dark hair with bangs, super-low light (magenta LED), 40 s Fish clip"),
    ("af19_mob_low3_40s", "MOBILE 9:16 (448x800), red hair, super-low light (magenta LED), 40 s Fish clip"),
    ("af20_mob_med1_40s", "MOBILE 9:16 (448x800), pale pink-blonde, medium-low light, 40 s Fish clip"),
    ("af21_mob_med2_40s", "MOBILE 9:16 (448x800), dark hair with bangs, medium-low light, 40 s Fish clip"),
    ("af22_mob_med3_40s", "MOBILE 9:16 (448x800), red hair, medium-low light, 40 s Fish clip"),
    ("af3_p41", "AvatarForever, OFF-ANGLE persona41 (3:2 crop), 10 s Fish clip, defaults, no cache. Compare with af1c (front view)"),
    ("af4_p41_nogesture", "AvatarForever, as af3 but without 'gestures' in the prompt: does the hand lift at ~2 s go away?"),
    ("af5_p41_40s", "AvatarForever, off-angle persona41, 40 s Fish clip: does the face drift keep growing?"),
    ("af6_avA_front_40s", "AvatarForever, Avatar A front, 40 s Fish clip"),
    ("af7_avA_side_40s", "AvatarForever, Avatar A side (almost profile, ~52 degrees), 40 s Fish clip"),
    ("af8_avB_front_40s", "AvatarForever, Avatar B front, 40 s Fish clip"),
    ("af9_avB_side_40s", "AvatarForever, Avatar B side (~32 degrees), 40 s Fish clip"),
    ("af10_avC_side_40s", "AvatarForever, Avatar C close-up selfie pose, 40 s Fish clip"),
    ("af1c_p51", "AvatarForever (LTX-2.3 22B, streaming), persona51 3:2 crop, 768x512, 25 fps, defaults. Rendered at ~20 fps (near live)"),
    ("af2c_p51_cache", "AvatarForever, same as af1c plus ForeverCache (the authors' speed-up)"),
    ("t8_p51_tight_slow", "Live Avatar, same as t3 but with a 'slow and smooth' prompt: does it calm the jitter?"),
    ("af1_p51", "AvatarForever, first try: failed (bug in the released code, fixed for af1c)"),
    ("af2_p51_cache", "AvatarForever, first try: failed (same bug)"),
    ("af1b_p51", "AvatarForever, second try: failed (needed an older transformers library, fixed for af1c)"),
    ("af2b_p51_cache", "AvatarForever, second try: failed (same)"),
    ("w1b_wan_832x448", "PLAIN Wan2.2-S2V (no Live Avatar), persona51 tight crop, 832x448, 40 steps, 16 fps"),
    ("w2b_wan_1088x640", "PLAIN Wan2.2-S2V (no Live Avatar), persona51 tight crop, 1088x640, 40 steps, 16 fps"),
    ("w1_wan_832x448", "Plain Wan, first try: failed (FlashAttention version mismatch, fixed for w1b)"),
    ("w2_wan_1088x640", "Plain Wan, first try: stopped early (same problem)"),
    ("t1_p3_calm", "Old image (persona3), new calm prompt, Fish voice (script 10)"),
    ("t2_p51", "New image persona51: the main baseline"),
    ("t3_p51_tight", "persona51, tighter crop: face about 20% bigger"),
    ("t4_p51_832x448", "persona51 at 832x448: crashed (Live Avatar only supports 704x384)"),
    ("t5_p51_1280x704", "persona51 at 1280x704: crashed (same reason)"),
    ("t6_p51_fps16", "persona51, calmer motion (16 fps)"),
    ("t7_p51_bf16", "persona51, full precision (no FP8)"),
    ("t7b_p51_bf16", "persona51, full precision with the memory-saving setting"),
    ("p10", "Session 1: the first 10 s clip (old prompt, old fast voice)"),
    ("smoke", "Session 1: smoke test with the repo's example image"),
]


def load(path):
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def card(name, note):
    d = RUNS / name
    video = next((v for v in ("video_synced.mp4", "video.mp4") if (d / v).is_file()), None)
    summ = load(d / "summary.json")
    met = load(d / "metrics" / "metrics.json")
    facts = []
    ident = met.get("identity", {})
    if ident:
        facts.append(f"face match {ident.get('first_5s_mean', '?')} → {ident.get('last_5s_mean', '?')} (higher is better; 1.0 = identical)")
    if summ.get("gen_s"):
        facts.append(f"render {summ['gen_s'] / 60:.1f} min")
    body = (f'<video controls preload="metadata" src="{html.escape(name)}/{video}"></video>'
            if video else '<div class="none">no video (the run failed)</div>')
    extra = ""
    views = [(f, label) for f, label in (
        ("video_captioned.mp4", "with prompt captions (what she's told, moment by moment)"),
        ("video_masked.mp4", "SKIPS FROZEN: each skip covered by a half-second freeze, as a viewer would see it"),
        ("video_masked_captioned.mp4", "skips frozen, with captions (the panel says when a freeze is on)"),
        ("game_react.mp4", "GAME REACTIONS: her on top, the game she is reacting to below (in sync)"),
        ("video_point_cards.mp4", "pointing with placeholder cards (where a screenshot would go)"),
        ("video_camstart.mp4", "camera-start cut (starts as her hand leaves the lens)"),
        ("game_mockup.mp4", "GAME-STREAM MOCK-UP: the first minute as a phone stream, her on top and an original test game (drawn by Claude, played by a bot) below, where she looks when she glances down"),
        ("side_by_side.mp4", "pose guide beside her"),
        ("vs_s7a_side_by_side.mp4", "next to s7a (s7a left)"),
        ("mannerisms.jpg", "mannerism sheet (stills before, during and after each prompt)"),
        ("missed_words.jpg", "close-ups of the missed words (her face from 0.3 s before to 0.6 s into each)"),
        ("bursts.jpg", "burst finder (the moments flagged as probably broken)"),
    ) if (d / f).is_file()]
    if views:
        extra += "<p>" + " · ".join(f'<a href="{html.escape(name)}/{f}">{html.escape(label)}</a>' for f, label in views) + "</p>"
    if (d / "restored" / "p10_compare_left_original_right_restored.mp4").is_file():
        extra += (f'<p><a href="{html.escape(name)}/restored/p10_compare_left_original_right_restored.mp4">'
                 "face-restore comparison (left original, right restored)</a></p>")
    return (f'<div class="card"><h2>{html.escape(name)}</h2><p>{html.escape(note)}</p>{body}'
            f'<p class="facts">{html.escape(" · ".join(facts))}</p>{extra}'
            f'<p class="files"><a href="{html.escape(name)}/">all files</a></p></div>')


def main():
    listed = [n for n, _ in RUN_NOTES]
    notes = dict(RUN_NOTES)
    names = [n for n in listed if (RUNS / n).is_dir()]
    names += sorted(p.name for p in RUNS.iterdir()
                    if p.is_dir() and p.name not in listed and (p / "settings.json").is_file())
    cards = "\n".join(card(n, notes.get(n) or load(RUNS / n / "settings.json").get("note", "")) for n in names)
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Live Avatar test videos (AI-generated)</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body {{ font-family: system-ui, sans-serif; margin: 1.5rem; background: #15131a; color: #eee; }}
h1 {{ font-size: 1.3rem; }} .label {{ color: #f9a; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(460px, 1fr)); gap: 1.2rem; }}
.card {{ background: #221f2a; border-radius: 10px; padding: 0.8rem 1rem; }}
.card h2 {{ font-size: 1rem; margin: 0 0 0.3rem; }} .card p {{ margin: 0.3rem 0; font-size: 0.9rem; }}
video {{ width: 100%; max-height: 78vh; border-radius: 6px; background: #000; }}
.facts {{ color: #bbb; }} .files a, a {{ color: #9cf; }} .none {{ padding: 2rem; text-align: center; color: #f88; }}
</style></head><body>
<h1>Live Avatar test videos <span class="label">(all AI-generated: invented persona, synthetic voice)</span></h1>
<p>Each video plays here. Right-click a video and choose "Save video as" to keep a copy. Refresh the page to see new runs.</p>
<p><a href="/upload/">Send Claude pictures or audio (drag and drop)</a></p>
<p><a href="/live/">Live test bench</a> (watch her live and prompt her; works while the GPU is on)
 · <a href="/prompt_ratings.html">Prompt ratings</a> (good / acceptable / bad, from the live bench)</p>
<div class="grid">
{cards}
</div></body></html>
"""
    (RUNS / "index.html").write_text(page)
    print(f"wrote {RUNS / 'index.html'} with {len(names)} runs")


if __name__ == "__main__":
    main()
