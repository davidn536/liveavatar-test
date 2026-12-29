# Game ideas: a bot plays, she commentates (2026-12-28)

David's decision (2026-12-28): a SFW gaming AI streamer where **a bot plays the game and she commentates**.
This page collects research and ideas to go over together. Nothing here has been built or tested yet.
Facts come from the sources at the bottom, read 2026-12-28; policies change, so re-check before going live.

## The short version

- **Turn-based games fit best.** The game waits while she thinks out loud, and the bot makes the move as she says
  it. Her 15-20 s reaction time stops mattering. Real-time games need the game picture delayed to match her instead.
- **Top picks to test:**
  1. **Slay the Spire 2** (or the first game): turn-based cards, native Linux, the publisher encourages streams,
     community mods let a program play.
  2. **Chess on Lichess, viewers against her:** free, any machine, an official bot account may play people.
  3. **A story night we make ourselves:** chat votes on a choose-your-path story she narrates. The cheapest, it
     runs on the OptiPlex, and it is all ours.
  4. **Minecraft through Mindcraft:** the biggest draw for AI streamers, but real time and the most work.
- **The first test needs no GPU:** the bot plays, she writes and voices her lines, and David rates them on a
  side-by-side page like the chat trials.

## Formats: how she and the bot share the game

| Format | How it works | Good for | Watch for |
|---|---|---|---|
| **She plays** | A language model picks each move and she explains it, like "Claude Plays Pokémon" (an AI's reasoning beside the game) | Card and strategy games | Language models play badly; that can be the fun ("hilariously bad", already in her persona), but not illegal moves: give her the legal moves to pick from |
| **Chat decides** | Viewers vote; she reads the vote, reacts, and the bot carries it out | Any turn-based game | Needs a voting window and a fallback when nobody votes |
| **She plays viewers** | Viewers challenge her (chess on Lichess) | Chess, card games on our own server | Only on sites that allow bot accounts |
| **She narrates** | The game mostly plays itself (RimWorld colonists, OpenTTD's computer companies, a scripted bot), and she comments on the drama | Colony sims, AI vs AI | Fewest model calls; she isn't "playing", so say so |
| **Mixed** | A scripted bot does the fiddly parts; she makes the big calls (which card, which path) | Roguelikes, Minecraft | Two brains to keep in step |

Whatever the format, the stream says plainly that she is AI and that a bot plays.

## The shortlist

| Game | Pace | How a bot plays it | Publisher's stream rules | Runs on | Catches |
|---|---|---|---|---|---|
| **Slay the Spire 2** (early access since 2026-03-05) | Turn-based | Community mods with a local API: STS2-Agent, STS2MCP, STS2 CLI Mod | Mega Crit: "we encourage you to make content about our games"; monetized streams allowed; mods allowed but can't be sold | Native Linux (Godot); Beelink | Early access: updates can break the mods; mods unverified; about $20 (check the store) |
| **Slay the Spire** (first game) | Turn-based | CommunicationMod (MIT): the game state goes to our program as JSON, moves come back (`PLAY`, `END`, `CHOOSE`) | Same Mega Crit policy | Linux; Beelink | Older game; the mod is mature but quiet |
| **Balatro** | Turn-based | BalatroBot (MIT) mod and BalatroLLM, which already plays with a language model; Linux native or Proton | Playstack: streams with ads and partner programs; must add "your own creative input and commentary" | Beelink | Developer has spoken out against AI art; YouTube once age-restricted Balatro as gambling-like (teen audience) |
| **Chess on Lichess** | Turn-based | lichess-bot (AGPL) on an official bot account, which may play humans; engines allowed on bot accounts | Lichess is free and open | OptiPlex or anywhere | A full-strength engine is dull; a language model alone makes illegal moves (research: a legal-move list helps a lot) |
| **Minecraft** (Java) | Real time | Mindcraft (MIT): a language model drives a Mineflayer bot | Mojang allows monetized gameplay videos (from an excerpt; the full guidelines page didn't load) | Beelink | Showing what the bot sees needs a second game window following it; never on public servers (Mindcraft's warning); bot accounts on online servers need a Microsoft account |
| **RimWorld** | Pausable real time | Colonists act on their own; LLM mods exist (RimTalk and add-ons) but no ready external bot, so we'd write one | Ludeon FAQ: anyone may monetize RimWorld videos | Beelink | Can get grim (raids, dark events): gentle settings and a content filter for a teen audience |
| **Stardew Valley** | Real time | SMAPI mod framework; no ready bot found, so the biggest build | ConcernedApe: "feel free to play Stardew Valley on your streams... and also to monetize" | Beelink | The perfect cozy match for her persona, but walking around a farm is hard for a bot |
| **OpenTTD** (free, open source) | Real time, slow | Built-in AI framework: computer companies build railways on their own | Open source (GPL) | OptiPlex | Calm trains to narrate; a language model in charge would need a bridge script |
| **Freeciv** (free, open source) | Turn-based | CivRealm (ICLR 2024 research tool) has a language API; runs in Docker | Open source (GPL) | OptiPlex or Beelink | Models struggle in the full game; it has mini-games |
| **Dungeon Crawl Stone Soup** (free) | Turn-based | qw, a bot maintained by the game's team; has won games, "does not have a high winrate" | Open source | OptiPlex | Never on official servers; tiles look old-school |
| **Factorio** | Real time, slow | Factorio Learning Environment (NeurIPS 2025): a model writes code to play | Video policy reported to allow monetized videos (not confirmed from Wube) | Beelink | Models are still bad at it; heaviest setup |

**Skip:** Pokémon (emulator ROMs and Nintendo's rules), online multiplayer games (bots get banned), rhythm games
(real time, ranked bans).

## Our own original games

Fully ours: no publisher rules, no mods to break, they run on the OptiPlex, and they fit her pace. The catch is no
built-in audience. Original designs only, not copies of existing games.

- **Story night:** a choose-your-path story in a world we write (cozy mystery, space café). She narrates, chat
  votes, and the safety rules filter both the story and the votes. Pictures could be simple scene cards we draw.
- **Cozy puzzles:** tile-matching, a word puzzle, a jigsaw she solves with chat's hints.
- **The Session 9 arcade game:** the orb that catches stars and dodges spikes, already built
  (`scripts/game_mockup.py`).

## Where the games run

- **OptiPlex:** Intel i5-8500T (6 cores), 14 GB RAM (about 10 GB available), Intel UHD 630 graphics, **12 GB of disk
  free (88% full)**. No screen, so games need a virtual screen; Xvfb isn't installed, but Docker is and David's
  account can use it. Fine for chess, OpenTTD, Crawl, Freeciv and our own games. Disk is the tight part.
- **Beelink (32 GB RAM):** the better place for Steam games (Slay the Spire, Balatro, Minecraft, RimWorld, Stardew).
  To find out: the model (CPU and graphics), Windows or Linux, free disk, and whether it can stay on during streams.
- **The GPU pod** runs only her (AvatarForever).

## How the pieces fit

1. **The game machine** runs the game and the bot bridge. It sends the game state to the brain as data (cheaper and
   more reliable than screenshots for turn-based games), and sends its screen picture to the relay.
2. **The brain** picks the move (or reads chat's vote) and writes her line. Fish voices it, and the bench makes her
   video as now.
3. **Timing:** the bot holds the move until her voice reaches it ("...okay, Bash the big one"), so words and move land
   together. For real-time games the game picture is delayed by her reaction time instead.
4. **The stream picture:** the game, her facecam and an "AI streamer, bot plays" label, put together by OBS on the
   Beelink or ffmpeg on the OptiPlex, then sent to the platform.
5. **Chat** from the platform goes through `inputs/safety_rules.json` before the brain sees it.

## Platform rules (secondary sources mostly; re-check before going live)

- **Twitch:** no AI-disclosure rule found; its CEO reportedly said in September 2026 that none is needed yet. The
  streamer answers for everything on stream. Label her as AI anyway (our ground rule).
- **YouTube:** creators must disclose AI content that looks realistic, which she does. Monetization: "inauthentic
  content" can't earn, which per July 2026 reporting means generic or template-based videos, off-putting content, and
  AI personas (representations of real people) discussing sensitive topics like finance or health. Live gameplay
  commentary by an invented persona isn't named, but avoid repetitive, templated streams and advice on sensitive
  topics.
- **Kick** (guidelines updated 2026-03-19): AI is allowed if made with informed consent and disclosed where it mimics
  reality.
- **The games:** none of the policies read mention bots or AI streamers. Mega Crit and Balatro's developer dislike AI
  art (Mega Crit's rule covers its gallery and merch).
- **General audience:** gaming draws teens, so her persona and rules get reviewed for that (no flirting, no personal
  questions).

## Money (rough)

- GPU: $5.29/h for the H200 used today, about $16 for a 3-hour stream.
- Brain: a turn-based game needs a few model calls a minute; the first trial measures the real cost.
- Games: Slay the Spire 2 about $20; the open-source games are free.

## Proposed first tests

1. **OptiPlex, no GPU, a few cents of API:** a turn-based prototype, for example chess (python-chess plus a weak
   Stockfish, from PyPI and official releases) or story night. The bot plays 10-15 minutes; she writes and voices her
   lines; a side-by-side page compares 2-3 commentary styles or models; David rates them.
2. **Beelink:** Slay the Spire (1 or 2) with a bridge mod, after David installs the game, with hand-held steps.
3. **GPU:** one recorded test with the game and her facecam together.

## Questions for David

1. Which formats appeal: she plays, chat decides, she plays viewers, or she narrates?
2. Which games from the shortlist would you like to try first?
3. The Beelink: model, Windows or Linux, free disk; would it be set up for SSH from the OptiPlex, or would you run
   things on it yourself?
4. Do you own any of these on Steam?
5. Which platform first: Twitch, YouTube or Kick?

## Sources

- Mega Crit [FAQ](https://megacrit.com/faq/) and [Content Policy](https://megacrit.com/content-policy/);
  [Slay the Spire 2 on Linux (GamingOnLinux)](https://www.gamingonlinux.com/2026/03/slay-the-spire-2-is-out-now-in-early-access/);
  [CommunicationMod](https://github.com/ForgottenArbiter/CommunicationMod);
  STS2 mods: [STS2MCP](https://skillsllm.com/skill/sts2mcp), [STS2-Agent](https://www.sourcepulse.org/projects/30752070),
  [STS2 CLI Mod](https://gh.r-mj.com/longkerdandy/STS2-Cli-Mod)
- [Balatro video policy](https://www.playbalatro.com/video-policy); [BalatroBot](https://github.com/coder/balatrobot)
  and its [installation page](https://coder.github.io/balatrobot/installation); [BalatroLLM](https://coder.github.io/balatrollm);
  PC Gamer on [LocalThunk and AI art](https://pcgamer.com/software/ai/localthunk-forbids-ai-generated-art-on-the-balatro-subreddit-i-think-it-does-real-harm-to-artists-of-all-kinds)
  and [YouTube's Balatro age restriction](https://www.pcgamer.com/games/youtube-is-conducting-a-platform-wide-review-after-mistakenly-hitting-balatro-videos-with-an-age-restriction-for-gambling-content)
- [lichess-bot](https://github.com/lichess-bot-devs/lichess-bot); [Lichess on bot accounts](https://lichess.org/blog/WvDNticAAMu_mHKP/welcome-lichess-bots);
  [LLM chess failures (legal-move lists)](https://jso.eecs.yorku.ca/wp-content/uploads/2026/07/chessbench-llm-failures-1.pdf);
  [Chess.com on Carlsen vs ChatGPT](https://www.chess.com/article/view/magnus-carlsen-chess-vs-chatgpt)
- [Mindcraft](https://github.com/mindcraft-bots/mindcraft); Minecraft [guidelines update](https://www.minecraft.net/en-us/article/commercial-usage-guidelines-updated)
  and [video monetization excerpt](https://conductatlas.com/platform/minecraft/minecraft-usage-guidelines/video-content-monetization-carve-out/)
- [RimTalk](https://gh.r-mj.com/jlibrary/RimTalk); [Ludeon on monetized videos](https://ludeon.com/blog/?p=370)
- [Stardew Valley video policy](https://www.stardewvalley.net/?p=1868); [SMAPI](https://github.com/pathoschild/SMAPI)
- [OpenTTD AI scripting](https://wiki.openttd.org/en/Development/Script/); [CivRealm](https://github.com/bigai-ai/civrealm);
  [qw for Crawl](https://github.com/crawl/qw); [Factorio Learning Environment](https://arxiv.org/abs/2503.09617);
  [Factorio video policy (forum quote)](https://forums.factorio.com/viewtopic.php?p=455420)
- [Claude Plays Pokémon (TechCrunch)](https://techcrunch.com/2025/02/25/anthropics-claude-ai-is-playing-pokemon-on-twitch-slowly);
  [lmgame-Bench](https://arxiv.org/abs/2505.15146); [BALROG](https://arxiv.org/abs/2411.13543)
- Platforms: [YouTube AI disclosure](https://support.google.com/youtube/answer/14328491);
  [TechCrunch on YouTube's July 2026 clarification](https://techcrunch.com/2026/07/20/youtube-clarifies-policies-around-ai-slop-and-upsetting-videos/);
  [Kick guidelines filing (NY AG)](https://ag.ny.gov/sites/default/files/social-media-policy-report/2026-q1q2-kick-streaming-pty-ltd-policy-1.pdf);
  [AI disclosure by platform (Twitch CEO remark, secondary)](https://mintface.ai/blog/ai-influencer-disclosure-requirements-2026)
