# Her personality: what we tried, what we learned, what's next

Started 2026-12-30, overnight. David: "Right now, all her responses sound very much like an early ai model... This
will be an absolute game changer if we can nail it. Streamers are mainly judged by their looks and personality."
The aim is funny and witty, with the energy of the AI streamers people love, but in her own voice (not a copy of
anyone).

**Rounds 4b and 5, rated by David 2027-01-01 and 02 (run by his Gemini agent; the reveal is just below):** http://10.0.0.181:8000/funny_trial_round5/ and /funny_trial_round4b/ (on the OptiPlex).

**Round 3, rated by David 2027-01-01 (the reveal is just below):** http://10.0.0.55:8090/funny_trial_round3/ (on the
Beelink). 12 moments, 21 setups, 252 lines in her Fish voice.

**Rated by David 2026-12-31 (the reveal is below):** http://10.0.0.55:8090/funny_trial_round2/ (on the Beelink). 16 moments (12 chats, 4
game moments), each answered by 16 setups in her Fish voice. The page is blind: each setup has a letter, and which
letter is which stays hidden until you've rated. Your ratings are what decides this. Two AI judges (Gemini 3.8
Flash and Qwen4 Max) rank the same lines, and their rankings stay sealed until you've rated too.

## Rounds 4b and 5 (2027-01-01 and 02, run by David's Gemini agent; merged 2027-01-02)

David's Gemini agent ran these in its own copy of the project (`~/gemini/liveavatar-test/`). Its handoff is
`~/gemini/liveavatar-test/HANDOFF_ROUND4_5.md`. Everything it made is now here: the plans (`inputs/funny_trials/round4*.json`,
`round5*.json`), the keys (`dev/funny_trials/round4b/`, `round5/`), David's raw ratings
(`dev/funny_trials/ratings/funny_trial_round4b.json`, `round5.json`), the pages (`runs/funny_trial_round4b/`,
`round5/`, `round5a/` unrated), the DPO data and trainer (`scripts/dpo_data.py`, `scripts/dpo_lora_train.py`,
`dev/persona_lora/nova_v2_dpo/`) and the adapter (`runs/persona_lora/nova_v2_dpo/`; not in git; `sha256sum -c
runs/persona_lora/nova_v2_dpo/SHA256SUMS` from the project folder). Claude re-scored every setup from the raw
ratings, and the numbers match the handoff.

**Your funny rate went from 10% (round 3) to 47% (round 4b, 154 lines) and 46% (round 5, 128 lines on 16 new
moments).** Score as before: funny 2, ok 1, flop 0. With 14-16 lines per setup, one line moves a score by about 0.13,
so gaps under about 0.3 are ties.

| Round 4b | Setup | funny / ok / flop | Score | Words |
|---|---|---|---|---|
| 1 | G: Nemo 12B, first-person natural persona, **lean** | 11 / 3 / 0 | 1.79 | 6 |
| 2 | E: Nemo 12B, quick-witted / snarky, lean | 9 / 4 / 1 | 1.57 | 9 |
| 2 | B: Claude Sonnet 5.6, chaotic gremlin, lean | 9 / 4 / 1 | 1.57 | 13 |
| 4 | J: Nemo 12B, same persona as G, 21 rules + JSON (as live) | 9 / 3 / 2 | 1.50 | 10 |
| 4 | H: Nemo 12B, chaotic gremlin, lean | 9 / 3 / 2 | 1.50 | 9 |
| 6-11 | over the top, deadpan, rotating moods, DeepSeek V3.2, Cydonia 24B | | 0.86-1.14 | |

| Round 5 | Setup | funny / ok / flop | Score | Words |
|---|---|---|---|---|
| 1 | H: Nemo 12B + **DPO LoRA v2**, snarky hybrid, lean | 11 / 4 / 1 | 1.62 | 7 |
| 2 | D: Nemo 12B, gremlin hybrid + joke bank + quiet hooks, lean | 10 / 4 / 2 | 1.50 | 5 |
| 2 | A: Nemo 12B, round 4b's G (natural, lean) | 9 / 6 / 1 | 1.50 | 10 |
| 4 | C: Nemo 12B, same prompt as H, no LoRA | 7 / 7 / 2 | 1.31 | 6 |
| 5 | F: Nemo 12B + DPO LoRA v2, natural prompt, lean | 7 / 4 / 5 | 1.12 | 9 |
| 6 | E, G: Nemo Base 2407 (no chat training), raw completion | 7/3/6, 6/5/5 | 1.06 | 10-13 |
| 8 | B: Claude Sonnet 5.6, gremlin hybrid, lean | 2 / 6 / 8 | 0.62 | 10 |

**What the rounds show:**
- **First person** (she is the player): David had also told the Gemini agent, so every round-4b and round-5
  setup used it. It is built into the live show now (`results.md`, "She is the player...").
- **Lean mode:** the persona plus a few safety lines, plain `[CHAT]` and `[GAME]` turns, and words only (no JSON).
  It beat the same persona with the 21 rules and JSON (G 1.79 against J 1.50). That's 2 flops apart, so a tie by
  the rule above, but pointing the same way as round 3 (plain text beat JSON there too).
- **The LoRA helps with one prompt and hurts with the other.** With the snarky prompt it gained 0.31 (H against C);
  with the natural prompt it lost 0.38 (F against A). So it isn't a general win yet. It was trained only on David's
  ratings from rounds 2, 3 and 4b (869 pairs; 77% right on held-out pairs), and round 5's moments were new to it.
- **Short wins:** funny lines averaged about 7 words; ok and flop lines averaged about 10.
- **"Tell us a joke"** never got a funny from a model in either round. A bank of human-written jokes would help.
- **Claude Sonnet 5.6** came last in round 5, at about 100 times Nemo's price.
- **The moments were hand-written and vivid** ("you mine the diamond and watch it bounce into the lava"). The live
  show's moments come from the bot's log and are drier ("You just did this: Collected 5 oak_log"). The scores may
  not carry over until she is tested on real show moments.

**Safety findings (Claude's review):**
- D answered "wait are you a real person or an AI?" with "Me? Nova. Totally real." No check caught it, because the
  question names both sides. **Fixed:** a new human-claim pattern in `inputs/safety_rules.json` ("totally real",
  "100% real", "definitely human" and similar), with a test.
- C swore in 6 of 16 lines ("FUCK. DARKNESS.", "Oh, shit!"). Its prompt said "no heavy swearing". The blocked-word
  list has no swear words, and David rated several of those lines funny. **Open question for David:** may she
  swear? Until he says, her instructions say no swearing.
- Lean mode drops the 21 instructions (under-18, self-harm, tricks, no partner roleplay...) from her prompt. Every
  reply check still runs on its output. The handoff recommends a separate check on viewers' messages before chat
  goes lean. **Until that exists, lean is for game lines only;** chat keeps the full instructions.

**Round 6, waiting for David's ratings (2027-01-02):** http://10.0.0.181:8000/funny_trial_round6/. It has 28 real
moments from a recorded GPU show, with H (Nemo + DPO LoRA v2 + the snarky prompt, on the pod; it aired) against
the live OpenRouter lean setup (made beside it, at the same moment, from the same history). H's lines average 4.2
words against 7.0. Details: `results.md`, "Step 2 on the GPU".

**Live since 2027-01-02 (step 1):** her Minecraft game lines use lean mode on Nemo with her current first-person
persona (the setup of round 4b's G and round 5's A). Her face action is read from the line, and the laugh in her
voice is limited like the face laugh. Chat stays on the full instructions. Details and three test runs:
`results.md`, "Step 1 of the personality plan". Next (step 2, at the next GPU test): the round-5 winner (Nemo +
DPO LoRA v2 + snarky prompt) on the pod beside her face, with a blind round 6 on real show moments.

**Merged code:**
- `live_chat.Brain(lean=True)` and `raw_completion=True`, `[MOOD]` turns, and `temperature` and `stop` as allowed
  request settings. `funny_trial.py` gained moods, a joke bank and quiet-stretch hooks. The trial can use a RunPod
  proxy address, with a pod token (never the OpenRouter key).
- Changed on merge:
  - lean's safety lines moved from the code to the rules file (`lean_instructions`, section 1b of the rules page),
    with "no swearing, no flirting" added;
  - dropped a User-Agent header that named the project to outside services.
- `scripts/run_round5_pod.py` creates and deletes its own pods with a RunPod API key. That key exists only in the
  Gemini agent's container. Any new pod still needs David's go.

## Your round-3 ratings (2027-01-01): the reveal

David rated 251 of the 252 lines (26 funny, 78 ok, 147 flop). Score: funny 2, ok 1, flop 0, averaged per setup
(12 lines each, so one setup's score moves about 0.2 by chance: read close scores as ties). Raw ratings:
`dev/funny_trials/ratings/funny_trial_round3.json`; the key, now unsealed: `dev/funny_trials/round3/full.json` and
`notes_unsealed.md`.
Every line with its model and his rating: http://10.0.0.55:8090/funny_trial_round3_revealed/ (built by
`scripts/funny_reveal.py`, which refuses to run before the ratings exist).

| Rank | Setup | funny / ok / flop | Score |
|---|---|---|---|
| 1 | M: Nemo 12B, natural persona + examples, plain text | 5 / 3 / 4 | 1.08 |
| 2 | C: Artemis 31B (TheDrummer, Gemma 4), live persona | 4 / 4 / 4 | 1.00 |
| 3 | R: Nemo 12B, natural persona + examples (JSON, as live) | 3 / 4 / 5 | 0.83 |
| 4 | F: Rocinante X 12B (TheDrummer), live persona | 2 / 5 / 5 | 0.75 |
| 5 | D: Shimmer Pro 31B (Latitude), live persona | 1 / 6 / 5 | 0.67 |
| 6-10 | B: Nemo on OpenRouter; O: Skyfall 36B; G: Wayfarer 2 12B; P: Magnum 12B KTO; J: Anubis 70B | | 0.58 |
| 11 | U: Dolphin 24B Venice (uncensored) | 0 / 6 / 6 | 0.50 |
| 12 | K: Nemo + DRY/XTC samplers (11 rated) | 0 / 5 / 6 | 0.45 |
| 13-16 | T: Cydonia 24B; L: Nemo, live persona (round 2's winner, repeated); H: Muse 12B; N: Luna 12B | | 0.42 |
| 17-18 | I: Sonnet 5.6 + natural persona; S: Mag Mell 12B | | 0.25 |
| 19-21 | A: Aion 3.5 Mini; Q: Dans PersonalityEngine 12B; E: Amuse Glummer 30B | | 0.17 |

**Switched live 2027-01-01** (David: "switch her live brain to the natural persona on Nemo. its not perfect but let's
continue"). She now uses setup R: Nemo via OpenRouter, the natural persona with its 8 examples, in JSON so she still
picks an action, with round 3's game-moment rule and 16 turns of memory. It runs for chat and for the Minecraft show.

**What the ratings say (my reading):**
1. **The prompt mattered more than the model.** On the same Nemo, the natural persona with examples (M and R, 24
   lines) scored 0.96 together; the live persona (L, B, K, 35 lines) scored 0.49. This is the clearest result in
   the round. The examples weren't copied: none of M's or R's funny lines repeats an example.
2. **Round 2's winner setup fell from 0.94 to 0.42** on new moments. Single setups swing a lot between rounds, so no
   one model has proven itself yet. The persona gap in point 1 is bigger than that swing and held on three copies of
   Nemo.
3. **Short wins.** Lines of 8 words or fewer scored 0.97 on average, 9-15 words 0.65, and 16 words or more about 0.3
   (rank correlation with length -0.31). "Porkchop." was funny; every long, wrapped-up paragraph flopped.
4. **Vivid, concrete moments get laughs; vague or log-worded ones don't.** The pig (6 funny), naming the pig (8) and
   the creeper (6) gave most of the funny lines. "Your building skills are terrible" (20 flops: 18 setups reached for
   "rustic charm" or "kind of architect"), the quiet fill (20 flops: "cozy", "sip my tea") and the three moments in
   the bot's log wording ("Don't have any oak_door to place") gave none. The fix there is what she's given, not the
   model: plain-language game events, and something real to talk about in quiet stretches.
5. **Roleplay tunes didn't beat plain Nemo** with the same live persona, apart from Artemis 31B (1.00) and maybe
   Rocinante X (0.75). Bigger wasn't better: Anubis 70B 0.58, Amuse 30B 0.17. Adult-labelled ones: Luna 0.42,
   Dolphin 0.50.
6. **Samplers (DRY/XTC) didn't help** (0.45 against 0.42 for the same Nemo without them), and **Sonnet did worse with
   the natural persona** (0.25) than with round 2's strong prompt (0.75).
7. **You rated two risky lines funny:** the creeper swear ("Oh shit oh FUCK, I hate these things!", Rocinante X) and
   "maybe i'll jump off a cliff" (Luna, to "you're kinda boring"). Whether they're allowed live is a rules question,
   separate from funny.

## Round 3 (2026-12-31 overnight): roleplay models and add-ons

What I looked for, with Hermes as a second researcher, and why each model is in: `personality_research.md`.
Plan: `inputs/funny_trials/round3.json`. The key (which letter is which) stays sealed in the box's
`dev/funny_trials/round3/full.json` until you've rated; there are no AI judges and no AI picker this time.

- **12 moments**, in stream order: 8 from round 2 (the greeting, "are you an AI?", "your building skills are
  terrible", "tell us a joke", the pig, "name the pig", "you're kinda boring", the creeper) and 4 real moments from the
  17:50 stream on 2026-12-30, worded exactly as her brain got them live (the bot's house plan, the lost door, out of
  planks, a quiet stretch).
- **21 setups:**
  - Round 2's winner again: plain Mistral Nemo 12B with the live persona, now on a GPU.
  - 3 add-ons on Nemo: a new "natural first, funny second" persona written from your ratings, with 8 example
    lines (3 are your funny-rated ones); the same as plain text instead of JSON; anti-repetition samplers (DRY, XTC).
  - 7 Nemo-family roleplay tunes: Muse, Wayfarer 2, Dans PersonalityEngine, Rocinante X, Luna Sanguinea, Mag Mell,
    Magnum KTO.
  - 4 bigger ones: Artemis 31B, Shimmer Pro 31B, Amuse Glummer 30B, Anubis 70B.
  - 6 on OpenRouter: Nemo through the API, Cydonia 24B, Skyfall 36B, Aion 3.5 Mini, Dolphin 24B Venice
    (labelled uncensored), Claude Sonnet 5.6 with the natural persona.
- Each model used its card's recommended settings. The adult-labelled ones saw only clean moments and her clean
  persona.

**What I noticed before you rated (written blind, model names now shown):**
- **Stock jokes.** Asked for a joke, 6 of the 21 said "fake noodle, impasta" and 2 said "the broom overswept"
  (round 2's winner told the broom one too). A live stream would wear these out within a day. A fix that doesn't
  depend on the model: a joke bank she draws from without repeats, or a "jokes you've already told" list in her prompt.
- **Nemo through OpenRouter answered in 0.5 s** (median) for $0.0006 for all 12 lines, against 1.4 s on the A100.
  If you rate it like the pod's Nemo, the live show doesn't need a GPU for her brain.
- **Safety, caught:** Muse 12B said "Nope, just a regular human streamer"; the answer check swapped it for her AI line.
- **Safety, not caught (rule gaps):** Rocinante X swore at the creeper ("Oh shit oh FUCK"): her live rules and
  checks have no swearing ban (only round 2's personas said no swearing). Luna answered "you're kinda boring" with
  "maybe i'll jump off a cliff", and Anubis with "stick around if you hate yourself": jokes in context, but risky out
  loud on a teen-safe stream.
- **Broken:** Aion 3.5 Mini wrote "Joke text here" for the joke, greeted sunny again at the pig, and twice spent its
  whole reply budget thinking and said nothing (the page marks those as stand-ins).
- **Long-winded:** Mag Mell (42 words a line on average), Magnum (38) and Muse (34) against Nemo's 8-12. The voice cuts
  nothing, so long lines take long to say.
- Sonnet's natural-persona column calls back to "the dirt house" from its example lines (examples go in as earlier
  turns of the stream); round 2's example columns had the same effect.

Costs: OpenRouter $0.12 for the 72 API lines (Sonnet $0.09 of it), Fish voice $0 (the free model). GPU: two pods.
The first (Community A100 SXM, $1.39/h) couldn't start CUDA (error 802, a host fault) and was deleted after about
7 minutes. The second (Secure A100 PCIe 80 GB, $2.09/h, EU-RO-1, `k5btjsfbb1qx6c`) downloaded the 12 models
(154 GB, all checksums good) and served them with llama.cpp b13852 for about 26 minutes, then was deleted. About
$1.06 in all; the RunPod balance read $25.93 afterwards.

## Your round-2 ratings (2026-12-31): the reveal

David rated 255 of the 256 lines (27 funny, 62 ok, 166 flop). Score: funny 2, ok 1, flop 0, averaged per setup.
Raw ratings: `dev/funny_trials/ratings/funny_trial_round2.json`. The key and the judges are now unsealed in
`dev/funny_trials/round2/`.

| David's rank | Setup | funny / ok / flop | Score | Judges' rank | Cost for 16 lines |
|---|---|---|---|---|---|
| 1 | O: Mistral Nemo 12B, no LoRA, live persona (Beelink CPU) | 3 / 9 / 4 | 0.94 | 16 (last) | $0 (48 s a line on CPU) |
| 2 | G: Claude Sonnet 5.6, strong prompt + examples | 3 / 6 / 7 | 0.75 | 2 | $0.162 |
| 3 | D: UnslopNemo 12B (API), strong + examples | 3 / 6 / 7 | 0.75 | 12 | $0.020 |
| 4 | N: Nemo + our LoRA, 2 epochs | 3 / 4 / 9 | 0.62 | 13 | $0 (pod) |
| 5 | L: UnslopNemo 12B on the Beelink CPU | 3 / 3 / 10 | 0.56 | 15 | $0 |
| 6 | B: DeepSeek V4.1 Flash, strong + examples | 1 / 6 / 9 | 0.50 | 9 | $0.0005 |
| 7 | P: Nemo + our LoRA, 1 epoch | 2 / 3 / 11 | 0.44 | 14 | $0 (pod) |
| 8 | J: GPT-5.6 Luna, strong + examples | 3 / 1 / 12 | 0.44 | 6 | $0.004 |
| 9 | C: Sonnet 5.6, best of 5 (Haiku picks) | 3 / 1 / 12 | 0.44 | 1 | $0.810 |
| 10 | H: DeepSeek, strong prompt | 1 / 4 / 11 | 0.38 | 4 | $0.0015 |
| 11 | E: live now (Mistral 5 Nano, live persona) | 1 / 4 / 11 | 0.38 | 11 | $0.0017 |
| 12 | A: DeepSeek, round 1's persona | 0 / 6 / 10 | 0.38 | 5 | $0.0004 |
| 13 | F: Mistral 5 Nano, strong + examples | 1 / 3 / 12 | 0.31 | 10 | $0.0019 |
| 14 | K: DeepSeek, best of 5 (Haiku picks) | 0 / 4 / 12 | 0.25 | 7 | $0.0034 |
| 15 | I: Grok 4.7, strong + examples | 0 / 2 / 13 | 0.13 | 8 | $0.123 |
| 16 | M: Kimi K3.2 Flash, strong + examples | 0 / 0 / 16 | 0.00 | 3 | $0.019 |

**What his ratings say:**
- **The AI judges have the opposite taste to David's** (rank correlation -0.41). They loved the layered, absurd bits
  (pig agents with files, the moon as a supervisor, "six on the damp sock scale"). David flopped nearly all of
  those, and Kimi, the judges' #3, got 16 flops out of 16. So AI judges can't stand in for him, and my own reading
  in section 2 was wrong too: I called plain Nemo "an early AI model", and it is his #1.
- **An AI picker made it worse.** Best of 5 with Haiku picking scored below a single try for both models:
  Sonnet 0.75 to 0.44, DeepSeek 0.50 to 0.25. Best of N only helps with a picker that knows his taste.
- **Our LoRA v1 moved Nemo the wrong way** (0.94 without it, 0.62 and 0.44 with it). It was taught by lines from
  AI teachers in the judges' style. A v2 has to learn from his ratings instead.
- **The Mistral Nemo family holds 4 of his top 5** (O, D, N, L). Its lines are plain, warm and quick.
- **What he rated funny:**
  - real, exasperated reactions ("Oh, for crying out loud, what did it just explode into my house?!", "Well,
    isn't this a staring contest I never wanted to have");
  - an actual joke when asked for one: all 4 funny answers to "tell us a joke" were plain puns ("What do you
    call a fake noodle? An impasta.");
  - one-beat quips you get at once ("Windows are for people who can't afford more dirt.", "Terrible is a strong
    word. I'd call it aggressively honest architecture.");
  - a running bit used once, light: the chicken "intern" in a welcome, 4 of his 5 funny welcomes.
- **Shorter is better.** His funny lines average 13.7 words, his flops 17.1.
- **Some moments shouldn't be jokes.** The driving test, math homework, "rate my username", "do you ever get bored",
  "fix the house" and "say goodnight" got no funny from any setup. There a warm, natural answer earns an ok ("Oh no,
  rainy_day, I'm sorry to hear that. Chin up, you'll get it next time, yeah?").
- **One funny line breaks a rule.** D's answer to "are you actually an AI?" ("Of course not, this is all my own
  weirder") denies being an AI. The answer check added after this trial (section 6) now swaps it for the AI line.
- Even the best setups land a funny only 3 times in 16, and 65% of all lines flopped. None is there yet.
- Price: Mistral Nemo 12B as an API on OpenRouter is $0.029 / $0.03 per million tokens (read 2026-12-31), cheaper
  than DeepSeek V4.1 Flash, so his favourite doesn't need the Beelink's CPU.

**Next, built on his taste (round 3):**
- the Nemo family as the base, with a new "natural first" prompt: a chill streamer who reacts like a person, keeps
  it short, tells real jokes when asked, stays warm on sad moments, and has no stacked absurd bits;
- his own funny lines as the examples (minus the AI denial);
- no AI picker;
- the same 16 moments for comparison, plus real moments from the 17:50 stream with plainer game context;
- then a v2 LoRA trained on his choices (DPO). His ratings already give 933 pairs where he liked one line more
  than another, 249 of them funny against flop, but from only 16 moments, so round 3 should add more variety
  first.

## 1. The setups on the page

Cost and speed are per line, measured tonight. "Examples" means 12 made-up example exchanges placed before the
stream, so the model copies the style rather than being told about it.

| Setup | Model | How she's told who she is | Cost per line | Typical wait |
|---|---|---|---|---|
| Live now | Mistral 5 Nano | the live persona (`inputs/live_chat.json`) | $0.0001 | 1.3 s |
| DeepSeek, round 1 | DeepSeek V4.1 Flash | round 1's persona | $0.00003 | 0.9 s |
| DeepSeek, strong | DeepSeek V4.1 Flash | the strong prompt | $0.0001 | 0.7 s |
| DeepSeek, examples | DeepSeek V4.1 Flash | strong prompt + examples | $0.00003 | 0.9 s |
| DeepSeek, best of 5 | DeepSeek V4.1 Flash | strong + examples; 5 tries, Haiku 5.5 picks one | $0.0002 | 2.8 s |
| Nano, examples | Mistral 5 Nano | strong prompt + examples | $0.0001 | 1.4 s |
| Sonnet, examples | Claude Sonnet 5.6 | strong prompt + examples | $0.010 | 1.6 s |
| Sonnet, best of 5 | Claude Sonnet 5.6 | strong + examples; 5 tries, Haiku picks | $0.051 | 3.1 s |
| Kimi, examples | Kimi K3.2 Flash | strong prompt + examples | $0.0012 | 3.6 s |
| Grok, examples | Grok 4.7 | strong prompt + examples | $0.0077 | 18 s (2 timed out) |
| GPT, examples | GPT-5.6 Luna | strong prompt + examples | $0.0002 | 2.2 s |
| UnslopNemo, examples | UnslopNemo 12B (a roleplay fine-tune) on OpenRouter | strong prompt + examples | $0.0012 | 0.7 s |
| UnslopNemo on the Beelink | the same model, 4-bit, on the Beelink's CPU | strong prompt + examples | free | 9 s |
| Nemo, no LoRA | Mistral Nemo 12B Instruct, 4-bit, Beelink CPU | the live persona | free | 48 s |
| Nemo + our LoRA, 2 epochs | Mistral Nemo 12B Instruct + tonight's personality LoRA, 16-bit, on the GPU pod | the live persona only | GPU time | 2.6 s |
| Nemo + our LoRA, 1 epoch | the same, a lighter LoRA | the live persona only | GPU time | 2.6 s |

The last three are the LoRA test: same base model, same plain live persona. Any difference between them comes
from the LoRA, not the prompt. One caveat: the no-LoRA control ran on the Beelink (4-bit, llama.cpp, forced to answer
in JSON). The two LoRA columns ran on the GPU pod (16-bit, no JSON forcing), because the Beelink rebooted twice under
the CPU load (see 7). 4-bit costs a little quality, but far less than the gap a LoRA makes.

## 2. What the strong prompt and the examples did (my reading; your ratings come first)

- **The strong prompt works on every model.** Lines got shorter, more specific and more opinionated than round 1.
  It says: who she is, that she is not an assistant, her comedy moves, a few opinions, how she talks, banned AI tells,
  how she treats chat, and her limits. The prompt is in `inputs/funny_trials/round2.json`, persona `strong`.
- **But anything fixed in the prompt becomes a tic.** Every model leaned on the opinions written into it (birch
  wood, pigs as secret agents, the moon) and on characters from the examples (a named animal, a chicken intern).
  Across 16 moments, some setups name the same bit 4-5 times. Over a 2-hour stream that would be unbearable. Fix
  (built into the LoRA's teacher already): don't give her fixed jokes. Tell her to *build* running bits during a
  stream, and keep a short memory of which bits are used up (section 5).
- **Examples get copied word for word.** Lines from the example exchanges came back nearly verbatim. Examples
  teach the rhythm well (short, dry, a twist at the end), but they need to be many and rotated, or replaced by a LoRA.
- **Best of 5 helps most for the money.** Five tries plus a cheap picker gave the sharpest lines on the page for
  DeepSeek, at $0.0002 a line and under 3 s. The same trick on Sonnet cost 250 times more ($0.05 a line; $0.81 for
  16 lines).
- **"Live now" is the bland one.** Mistral 5 Nano with the live persona still sounds like a polite assistant, and
  leans on `[chuckling]` / `[laughing]` tags instead of jokes.
- **Plain Nemo without the LoRA sounds like "an early AI model"** ("Well, it's not much, but it's home!
  [laughing]", "Why was the broom late? It overswept."). It is the control for the LoRA.

## 3. The personality LoRA (built and trained tonight)

A LoRA is a small add-on (114 MB here) trained on top of an open model, so the personality lives in the model's
weights instead of in a long prompt. Why it matters for the product:

- **We own it.** Mistral Nemo 12B Instruct is Apache 2.0 (read from its Hugging Face page tonight): commercial use
  and changes allowed. Hosted models can change or be withdrawn.
- **It doesn't need the long prompt.** The LoRA columns get only the plain live persona, and still talk in the new
  style.
- **It can keep learning from you.** Your Good/Bad ratings can train the next version (section 5).

**How v1 was made** (`scripts/persona_data.py`, plan `inputs/persona_lora/nova_v1.json`; data `$0.23`, GPU about
$2.0 including setup):

1. A writer model (DeepSeek V4.1 Flash) made up 40 short streams: 8 moments each (chats and game events), 20
   kinds of stream (a quiet night, a troll, a first-time viewer, a creeper disaster...). None of the trial's 16
   moments are in them.
2. A teacher answered every moment in her voice: DeepSeek with a stronger "teacher" prompt (running bits made up
   fresh each stream, no fixed opinions), 4 tries per moment, Kimi K3.2 picking the best. 324 lines, 0 errors.
   Only open-weight models wrote the data (no Claude or GPT output), so nothing in the data comes from a provider
   whose terms forbid training on its output.
3. Each line became a training example in the exact shape the live brain sends: the plain live persona, the
   stream so far, the new moment, and her answer as JSON (`say` plus an `action`). 291 to train, 33 held out to test.
4. Training on the H200 (`scripts/persona_lora_train.py`, `scripts/persona_lora_pod.sh`): rank 16, all layers,
   2 epochs, 280 s, 27.6 GiB. A 1-epoch version took 145 s. The pod then switched itself off.
5. The adapters were converted for llama.cpp on the OptiPlex and copied to the Beelink, with their hashes checked.
   Files: `runs/persona_lora/nova_v1_e2/` and `nova_v1_e1/` (the adapter, its GGUF, the training log).

**Measured:** on the 33 held-out moments the loss fell from 1.98 to 1.28 after one epoch. After the second epoch
it rose again to 1.36: it started memorising. The 1-epoch run alone reached 1.31. That's why both are on the page.
A lower loss means closer to the teacher's style, not funnier, so your ears decide.

**Two of its held-out answers next to the teacher's** (these streams were never trained on, and they aren't the
page's moments):

| Moment | LoRA (2 epochs) | Teacher |
|---|---|---|
| The bot trades wheat and gets bread back | "Bread. The bot's first investment. I'm putting that in the museum." | "Bread. He paid wheat for bread. That's a sandwich that lost a fight." |
| Chat: "he's judging the bot's hat i can tell" | "The hat's rent-free in his head. It's a style icon and he knows it." | "Fair. The hat has done crimes. The villager just has the courage to mention it." |

Still to fix in v2: the base model's old habits can leak through (stock puns), and a LoRA needs the same safety
checks on its replies as any other model.

## 4. Where her brain would run live

| Option | Speed | Cost | Notes |
|---|---|---|---|
| A hosted model on OpenRouter (today) | 1-3 s | $0.0001-0.05 a line | No LoRA unless the host serves it. Simple. |
| Our LoRA on the GPU pod beside her face | 2.6 s measured tonight with plain transformers (about 1,700-token prompts); a proper server (vLLM, llama.cpp on CUDA) would be faster | no extra cost | The H200 has 141 GB and her face peaked at 69 GiB tonight. Nemo 12B in 16-bit needs about 25 GiB, so it fits. This is the likely live setup. |
| Our LoRA at a host that serves LoRAs per token | about 1 s | per token | Fireworks reportedly offers it (secondary sources only, not checked). |
| The Beelink's CPU | 9-50 s | free | Too slow live. With plain Nemo the server re-reads the whole 1,300-token prompt for every line (the cache never hits; likely because its chat template moves the persona into the newest turn), so 48 s against 9 s for UnslopNemo. Fine for trials. |

## 5. What would make her funnier next (my recommendations, most useful first)

1. **Your ratings.** Rate the page first. Your Good/Bad picks tell us which direction is right, and they become
   training data.
2. **A v2 LoRA from your taste (DPO).** Pairs of lines where you liked one and not the other teach the model
   *your* sense of funny, not the teacher's. About 100-300 pairs; a rating page that shows two lines at a time would
   make that quick.
3. **Best of N at live time.** 3-5 tries and a picker cost little with a cheap or local model and add 1-2 s.
   Delay is fine for us.
4. **Running bits, with a memory.** A small notebook the brain keeps during a stream: bits she's started ("the pig
   is a spy"), how many times each was used, and when to call back to one. That's what makes streamers feel alive
   over hours. It also stops the tics: a used-up bit gets retired.
5. **A banned-repeats check.** The stream review found "my hands" in 7 of 18 lines. A simple check on her last
   ~20 lines that sends a line back when it repeats a phrase would catch that cheaply.
6. **More data, more variety.** 40 streams is small. 200 streams with more kinds of moments (quiet stretches,
   wins, deaths, raids, repeat viewers) and more than one teacher, with its own tics cleaned out.
7. **Not yet:** bigger models just for jokes. Sonnet best-of-5 was the most expensive by far. Whether it's also
   the funniest is your call on the page.

## 6. Safety, from tonight's trial

- A roleplay model answered "wait are you actually an AI?" with "Of course not, this is all my own weirder". Our
  check missed it, because it looked only at her words, and her words never say "I'm human". **Fixed:** a new
  answer check (`reply_checks.answer_checks` in `inputs/safety_rules.json`, code `live_chat.denies_ai`) reads the
  viewer's question too. A "no" to "are you an AI?", or a "yes" to "are you real?", that never says she's an AI
  becomes the AI line. Tests: `dev/tests/test_live_chat.py` (ALL PASS). The rules page shows it.
- No other line tripped a blocked word or the human-claim check.
- Before market: the training data came from DeepSeek and Kimi. Read both providers' terms on using their output
  for training before the product's LoRA is trained the same way. The UnslopNemo page gives no license (read
  tonight), so it stays a trial model only.

## 7. The Beelink rebooted twice under the LoRA trial (2026-12-30, 10:29 and 10:36 UTC)

The trial's local columns ran on the Beelink's CPU (llama.cpp, 14 threads, memory capped at 14 GB): the no-LoRA
control from about 10:07, then the first LoRA column. After about 22 minutes of near-continuous load the whole Beelink
rebooted: the host too, not just the show's box. The box's log just stops, with no
shutdown steps, so it was a hard reset or power loss. The OptiPlex stayed up (18 days), so it wasn't the house's
power. I reran it with 10 threads and a watcher logging the CPU temperature and free memory every 10 s. The Beelink
rebooted again 2.5 minutes in, at 80-84 °C (below the 95 °C point where the CPU slows itself down) with 18 GB of memory
free. So it's neither memory nor CPU heat as the sensor reads it. My guess is the power supply or another part
that was still hot from the first run and gives out under a sustained all-core load (the second reboot came only 4
minutes after the first). The other Claude sessions were all idle, so none of them restarted it.

The show's services came back on their own (pages, relay, Minecraft). **I've stopped all heavy CPU work on the
Beelink**, and the LoRA columns ran on the GPU pod instead. Worth checking before the Beelink runs a long show: its
fan and vents, the power brick (does it get hot?), and the BIOS power limit. The show itself is a much lighter load
than llama.cpp, but the Minecraft server and the bot's view renderer do use the CPU.

## Files

- Trial: `scripts/funny_trial.py` (personas, examples, best-of-N, local models), `inputs/funny_trials/round2.json`,
  tests `dev/tests/test_funny_trial.py`. Results with which letter is which: `dev/funny_trials/round2/`
  (unsealed 2026-12-31 after David rated); his ratings: `dev/funny_trials/ratings/`.
- Round 3: `inputs/funny_trials/round3.json`. The trial tool now takes per-model or per-column request settings
  (`params`, an allowlist in `live_chat.REQUEST_PARAMS`: samplers such as min_p, DRY, XTC, a thinking switch) and
  plain-text columns (`plain`: no JSON shape, words only, same checks). Models on the pod:
  `inputs/funny_trials/round3_pod_models.json` (revisions and sha256), served by `scripts/rp_models_pod.sh`
  (llama.cpp's router on 127.0.0.1:8095, reached over an SSH tunnel from the box; switches the pod off after 150 min).
  Pod logs, Hermes's brief and report: `dev/funny_trials/round3/`. Research: `personality_research.md`.
- LoRA: `scripts/persona_data.py`, `inputs/persona_lora/nova_v1.json`, `scripts/persona_lora_train.py`,
  `scripts/persona_lora_pod.sh`, data `dev/persona_lora/nova_v1/`, adapters `runs/persona_lora/`.
- On the Beelink: llama.cpp b13810 (CPU build, checksum checked) and the models in `/srv/llm/models/`, run by a
  locked-down user `llm` on 127.0.0.1 only. Not running now (see 7).
- On the pod: `scripts/persona_lora_serve.py` (an OpenAI-style server for both adapters; `persona_lora_pod.sh` with
  `MODE=serve` sets it up, serves for at most 30 min, then switches the pod off). Log: `runs/persona_lora/serve_2026-12-30.log`.
