# Personality research (2026-12-31, overnight): models and add-ons that might make her funnier

David asked (2026-12-31, before bed): find more models and add-ons to test before round 3, including roleplay models
and ones labelled adult ("We wont use it unless we are also on an adult platform"), use Hermes as a helper alongside my
own browsing, and test as much as possible overnight. Round 3 (`inputs/funny_trials/round3.json`, results in
`personality.md`) tests what's below. Facts marked *unverified* come from one secondary source only.

Round 2's lesson shaped the choices: his favourite was plain Mistral Nemo 12B with the live persona. He liked natural
reactions, plain jokes and short quips; stacked clever bits, fake lore and fake numbers flopped. The AI judges'
taste ran against his (Spearman -0.41), so nothing here is ranked by an AI.

## 1. Tested in round 3

All of them got the same 12 clean stream moments and her clean, teen-safe persona. The adult-labelled ones never saw
anything explicit. "Card settings" means the sampler values the model's own card recommends.

| Setup | What it is | Where it ran | License, path to market | Why it's in |
|---|---|---|---|---|
| Mistral Nemo 12B Instruct 2407 | Mistral's 2024 open 12B (the round-2 winner) | pod (llama.cpp) and OpenRouter | Apache 2.0: commercial use OK | the control: does it win again? Does the $0.03/M API match it? |
| Nemo + natural persona + examples | a new prompt written from his ratings ("natural first, funny second") with 8 example lines (3 of his funny ones) | pod | prompt is ours | does a prompt built from his taste help? |
| the same, plain text | no JSON: she just answers in words | pod | ours | JSON constraints can stiffen RP models' writing |
| Nemo + DRY + XTC | anti-repetition (DRY) and anti-cliché (XTC) samplers, by p-e-w, 2024 | pod | llama.cpp (MIT) | the samplers roleplay users swear by |
| Muse 12B (Latitude Games) | Nemo base, SFT then DPO on human preference data, training text "rewritten to be free of common AI cliches" | pod | Apache 2.0 | Hermes's #1 pick: the same family as the winner, trained against slop |
| Wayfarer 2 12B (Latitude) | Nemo base, adventure tune with less positivity ("failure is frequent") | pod | Apache 2.0 | could give her some bite |
| Dans PersonalityEngine 1.3.0 12B (PocketDoc) | Nemo base, multi-genre roleplay and chat tune | pod | Apache 2.0 | a well-liked "personality" tune |
| Rocinante X 12B v1b (TheDrummer, 2026-01) | Nemo Instruct base, "fun dialogue" roleplay tune; its card mentions smooth SFW/NSFW transitions | pod | no license on the card; ask the author before commercial use | TheDrummer's newest 12B |
| Luna Sanguinea 12B (SicariusSicariiStuff, 2026-12) | Nemo Instruct base; tags "shitposting", "uncensored"; card: negativity bias, no system prompt needed | pod | Apache 2.0 | adult-labelled; edgy humour |
| MN 12B Mag Mell R1 (inflatebot) | a merge of 6 Nemo roleplay and writing tunes | pod | no license field (a merge of differently licensed parts) | a community favourite 12B |
| Magnum v2.5 12B KTO (Anthracite) | Nemo, tuned to write like Claude 3 Sonnet/Opus, then KTO preference-tuned | pod | Apache 2.0 | Claude placed 2nd in round 2 |
| Artemis 31B v1.2 (TheDrummer, 2026-09) | Gemma 4 31B base, thinking switched off | pod | no license on the card; Gemma 4's terms apply (check) | 6.4 million downloads of its GGUF |
| Shimmer Pro 31B (Latitude, 2026-12) | Gryphe's Gemma 4 31B StyleTune (only the output layer is trained, cutting clichés) | pod | Apache 2.0 (plus Gemma 4's terms) | the clearest "anti-slop by training" model found |
| Amuse Glummer 30B (TheDrummer, 2026-12-20) | Meta Muse Glimmer 1.5 30B base, thinking off | pod | "Contact me for commercial use"; Meta's base terms | TheDrummer's newest; 299 likes in 11 days |
| Anubis 70B v1.1 (TheDrummer) | Llama 3.3 70B base; card quote: "most natural sounding dialogue" | pod (IQ4_XS) | no license on the card; Llama 3.3 Community License applies | the big one, for comparison |
| Cydonia 24B v4.1 (TheDrummer) | Mistral Small base | OpenRouter | ask the author (TheDrummer); base Apache 2.0 | the most-liked small roleplay tune on OpenRouter |
| Skyfall 36B v2 (TheDrummer) | an upscaled Mistral Small 2501 | OpenRouter | as above | |
| Aion 3.5 Mini (AionLabs) | a "multi-model roleplay and storytelling system" on GLM | OpenRouter, plain text | proprietary API | high on EQ-Bench's creative writing list (*unverified*) |
| Dolphin Mistral 24B Venice Edition | "uncensored" Mistral Small 24B (dphn.ai with Venice.ai) | OpenRouter, plain text | *unverified* (Apache 2.0 base) | adult-labelled |
| Claude Sonnet 5.6 + natural persona | round 2's 2nd place, with the new prompt | OpenRouter | API terms | the premium reference |

Two OpenRouter models (Aion 3.5 Mini, Dolphin Venice) refused the JSON shape under our "no data collection" provider rule,
so they ran in plain-text mode.

## 2. Found but not tested tonight

| Name | Why not |
|---|---|
| Inflection Pi (Pi 3.x) | Developer API at developers.inflection.ai needs its own account; not on OpenRouter |
| MiniMax M2-her | MiniMax's character-chat model (it powers Talkie), with first-class roles for character, user persona, scene and example dialogue; #1 on MiniMax's own Role-Play Bench. API only, needs a MiniMax account; one site says it was retired for M3.1 Flash (*unverified*) |
| Character.AI, Nomi, Kindroid, Chai, Janitor AI | consumer apps with no public API (Nomi and Kindroid: sources disagree) |
| Inworld | a real character API, but for game NPCs; needs an account |
| Nous Hermes 4 (70B, 405B), Hermes 4.3 36B | general models, "neutral alignment"; not on OpenRouter; Llama 3 license. Could go on the pod next time |
| Sao10K Euryale v2.2, Hanami x1 (70B) | gone from OpenRouter; Hanami is non-commercial (CC BY-NC 4.0) |
| Anthracite Magnum v4 72B/123B | not on OpenRouter; Mistral Research License (non-commercial) |
| Latitude Harbinger 24B, Wisp 35B-A3B, Equinox 31B, Hearthfire 24B | the slot went to Muse, Wayfarer and Shimmer; Wisp's base had poor roleplay formatting (one user report) |
| TheDrummer Orion 26B-A4B, Spectre 37B, Behemoth 128B v3, Cydonia 24B v4.3 | time, and Artemis and Amuse cover TheDrummer's 2026 line |
| Gryphe Gemma 4 12B StyleTune | its 31B sibling (Shimmer Pro) is in |
| Pygmalion 3 12B | older (2024-10); Nemo base, Apache 2.0, adult-tolerant: a candidate for round 4 |
| ReadyArt, DavidAU "WORDSTORM" merges | explicit-focused; little to learn on clean moments |
| Mistral Small Creative | Mistral's only official creative model; deprecated, no longer served |

## 3. Neuro-sama: what's known about why she's funny

There are no official technical docs. Hermes's sources (I couldn't open them: PCMag refuses automated reads) report
Vedal saying her LLM has been "updated a number of times" and that he thinks of her "kind of like a fictional
character" (PCMag interview, *unverified*). Coverage of a 2026-04-27 dev stream reports a classifier that scores chat
messages by importance (deciding what she reacts to) and a "blog feed" of made-up life topics she can talk about
(*unverified*). Fan analysis credits her timing, a relevance filter, a running fake biography, foils (Vedal, Evil
Neuro), and confident wrongness ("funny when wrong"), more than model size.

What we can borrow without copying her:
- **A relevance filter for chat.** Our director already picks game moments by priority; chat could get the same
  (skip the boring messages, answer the ones with a hook).
- **A life feed.** A small rotating list of things "she did this week" gives her something to say in quiet stretches,
  where round 3's quiet-fill moment tests her now.
- **A foil.** The bot is already one (her hands that don't listen). Giving the bot a voice of its own in chat is cheap.

## 4. Open-source AI VTuber projects

| Project | What it has for personality | Games |
|---|---|---|
| AIRI (moeru-ai, MIT, about 52k stars) | "soul container" character, real-time voice, Discord and Telegram, memory experiments; any OpenAI-style model | Minecraft (Mineflayer, like our Mindcraft bot), Factorio, Kerbal |
| Open-LLM-VTuber (MIT, about 15k stars) | voice interruption, proactive speaking, an "inner thoughts" channel shown but not spoken, Letta long-term memory, MCP tools | none built in (screen vision) |
| kimjammer/Neuro, z-waif, amica | smaller Neuro-style recreations; z-waif is noted for gaming agents | some |

None of them has a personality engine: personality is the prompt, example lines, memory and the model, which is what
these trials test. Their ideas worth taking: an inner-thoughts channel (she plans the joke privately, then says one
line) and proactive speaking with interruption.

## 5. Add-ons

- **Samplers** (all in llama.cpp; only some reach OpenRouter): min-p (Nguyen et al., arXiv 2407.01082), DRY
  (repeated phrases), XTC (drops the most likely tokens now and then, so fewer clichés). Round 3 tests DRY + XTC on
  Nemo, and each model's card settings.
- **Banned phrases with backtracking** (KoboldCpp's anti-slop sampler, after Sam Paech's antislop work, arXiv
  2510.15061 *unverified*): bans whole phrases and rewinds when one starts. Community ban list: Sukino's
  "Banned Tokens" (Hugging Face, Sukino/SillyTavern-Settings-and-Presets). llama.cpp has no phrase ban with
  backtracking, so this would need KoboldCpp or our own retry. Hermes cites a study (arXiv 2611.01284, *unverified*)
  finding that anti-slop prompting alone doesn't work, which matches round 2 (the long ban list in the strong prompt
  didn't win).
- **Preference tuning on his ratings.** He has rated 255 lines (933 preference pairs, 249 of them funny versus flop).
  A DPO or KTO LoRA on Nemo trained on those pairs is the most direct "learn his taste" step; magnum-12b-kto shows KTO
  works on roleplay. LoRA v1 (plain fine-tuning on example lines) made Nemo worse, so the next one should learn from
  his choices, not from written examples.
- **Humour data** (all exist on Hugging Face; licenses not checked): fchaubard/funny_bench (stand-up transcripts with
  preference pairs, per Hermes), 2stacks/comedy-style-instruct, briancconnelly/humor-sharegpt-5k. Our rule stands:
  training data only from open-weight models or human sources we can use.
- **Benchmarks.** EQ-Bench Creative Writing rewards long literary prose and is judged by an LLM (Nemo scores low there
  while it won his blind test), so it doesn't predict his taste. MiniMax's Role-Play Bench and the UGI leaderboard are
  the others people cite.

## 6. Hermes versus my own browsing

I gave Hermes (David's Nous Research Hermes Agent, model qwen/qwen4-35b-a3b on his own provider, so its spend isn't in
our ledger) the five-part brief in `dev/funny_trials/round3/hermes_brief.md`, told it not to message anyone or
sign up, and ran it alongside my own search. Its report: `dev/funny_trials/round3/hermes_report.md`.

| | Hermes | Me (web search, Hugging Face's and OpenRouter's APIs) |
|---|---|---|
| Time | about 3 minutes (09:46-09:49 UTC) | about 40 minutes |
| Breadth | wider: companion apps, Neuro-sama coverage, humour datasets, ban lists, VTuber projects, benchmarks | narrower: models I could run tonight |
| Freshness | mostly 2024-2025 models; missed Latitude's December 2026 Gemma 4 models, TheDrummer's Amuse Glummer and Rocinante X; Luna only in passing | listed each author's models newest first, so I found the 2026 releases |
| Accuracy (my spot checks) | right: the OpenRouter ids it said were live, Cydonia v4.3's date (2025-12-17; I wrongly thought it stale), the datasets and MiniMax's bench exist. Wrong or doubtful: Hermes 4's license (said Apache 2.0, flagged unverified; it's Llama 3), Artemis's license (said Apache 2.0; the card has none), a Character.AI sale story I couldn't confirm | |
| Usefulness | found Muse 12B, its #1 pick, which I had missed and which is in round 3; also Anubis 70B, Magnum KTO, MiniMax M2-her, the ban lists | found what's runnable: GGUF files and checksums, which OpenRouter models refuse JSON, llama.cpp's router mode |

Verdict: Hermes is a fast, wide scout and marks its own unverified claims, which mostly held up. It is weaker on
"what's newest" and on licenses. The best use is what happened tonight: Hermes first for breadth, then checking
on primary sources (Hugging Face and OpenRouter APIs) before spending GPU time.

## Sources

- Model cards (read 2026-12-31): huggingface.co/LatitudeGames/Muse-12B, /LatitudeGames/Wayfarer-2-12B,
  /LatitudeGames/Shimmer-Pro-31B, /PocketDoc/Dans-PersonalityEngine-V1.3.0-12b, /TheDrummer/Rocinante-X-12B-v1,
  /TheDrummer/Artemis-31B-v1.2, /TheDrummer/Amuse-Glummer-30B-v1, /TheDrummer/Anubis-70B-v1.1,
  /SicariusSicariiStuff/Luna_Sanguinea_12B, /inflatebot/MN-12B-Mag-Mell-R1, /anthracite-org/magnum-v2.5-12b-kto.
  Files, revisions and checksums: `inputs/funny_trials/round3_pod_models.json`.
- OpenRouter's model list (GET /api/v1/models, 2026-12-31): prices, supported parameters.
- llama.cpp b13852 release (github.com/ggml-org/llama.cpp/releases/tag/b13852) and its server README (router mode,
  samplers).
- github.com/moeru-ai/airi, github.com/Open-LLM-VTuber/Open-LLM-VTuber.
- Hermes's report and its URLs (Neuro-sama coverage, companion apps, datasets).
