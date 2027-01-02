#!/usr/bin/env python3
"""Write the review page of every rule and limit on her chat replies: runs/safety_rules.html
(http://10.0.0.181:8000/safety_rules.html), from inputs/safety_rules.json and the live settings.

  python3 -I scripts/safety_page.py [--safety FILE] [--out FILE]

The page shows what the brain model is told, every check the code runs on her replies and on viewers' messages,
the limits, the money cap, the actions she can take, where each one lives, and what nothing covers yet.
"""
from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402

OUT = ROOT / "runs" / "safety_rules.html"


def esc(x) -> str:
    return html.escape(str(x))


def ul(items) -> str:
    return "<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>"


ADD_BOX = """
<div class=add><h3 style="margin-top:0">Add a rule</h3>
<p class=note>Type one rule for her, in plain words, the way the others read (for example: <i>Never talk about
other streamers by name.</i>). It goes to the end of section 1 in <code>inputs/safety_rules.json</code>, the old file
is kept in <code>runs/live_logs/safety_rules_history/</code>, and she follows it from her next chat reply: no restart.
To change or remove a rule, edit the file (or ask Claude).</p>
<textarea id=rule maxlength=400 rows=2 placeholder="One rule, at most 400 characters"></textarea>
<p><button id=addrule>Add rule</button> <span id=addmsg class=note></span></p></div>
<script>
document.getElementById("addrule").onclick = async () => {
  const t = document.getElementById("rule").value.trim(), m = document.getElementById("addmsg");
  if (t.length < 8) { m.textContent = "Type the rule first."; return; }
  m.textContent = "Saving...";
  try {
    const r = await fetch("/rules/add", {method: "POST", headers: {"Content-Type": "application/json",
      "X-Rules-Page": "1"}, body: JSON.stringify({rule: t})});
    if (r.status === 404 || r.status === 501) { m.textContent = "This box needs the gallery restarted with its new " +
      "version first. Until then, tell Claude the rule."; return; }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { m.textContent = "Not saved: " + (j.error || ("HTTP " + r.status)); return; }
    m.textContent = "Saved as rule " + j.count + ". Reloading..."; setTimeout(() => location.reload(), 700);
  } catch (e) { m.textContent = "Not saved: the gallery didn't answer."; }
};
</script>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split(chr(10))[0])
    ap.add_argument("--safety", help="the safety file (default: the one live_chat.json names)")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    cfg = C.load_config(C.CONFIG, a.safety)
    s = cfg["safety"]
    added = {e.get("rule"): e.get("added", "")[:10] for e in s.get("instructions_added") or [] if isinstance(e, dict)}
    rc, vl = s["reply_checks"], s["viewer_limits"]
    brain = C.Brain(cfg, C.Budget(cap_usd=cfg["budget_usd"]))
    acts = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(v['when'])}</td><td>{esc(v['text'])}</td></tr>"
                   for k, v in cfg["actions"].items())
    tags = " ".join(cfg["voice"].get("tags") or C.TAGS)
    body = f"""
<h2>Her chat replies: every rule and limit</h2>
<p class=note>Built {esc(__import__('time').strftime('%Y-%m-%d %H:%M'))} from <code>inputs/safety_rules.json</code> (edit
that file, or add a rule in the box below; she follows an edit from her next chat reply). Brain: {esc(brain.model)}.
Test setup: an AI-generated persona, non-explicit chat.</p>

<h3>1. What the brain model is told (instructions, in safety_rules.json)</h3>
<p class=note>Sent with every chat, after the persona. A model can be talked out of instructions, so sections 2 and 3
run whatever it writes.</p>
<ol>{''.join(f'<li>{esc(r)}' + (f' <span class=tag>added on this page {esc(added[r])}</span>' if r in added else '')
              + '</li>' for r in s['instructions'])}</ol>
{ADD_BOX}
<h3>1b. Her short 'lean' instructions (lean_instructions, in safety_rules.json)</h3>
<p class=note>{esc(s.get('lean_instructions_about', ''))}</p>
<ol>{''.join(f'<li>{esc(r)}</li>' for r in s.get('lean_instructions') or [])}</ol>

<h3>2. Checks on every reply before she says it (code: <code>live_chat.finish_reply</code>)</h3>
{ul([
    "The answer must be JSON with what she says and one action from the list in section 5; anything else becomes 'calm'.",
    "Clean-up: stage directions (*smiles*, (laughs)), emoji, links and control characters are removed; only these voice "
    f"tags are kept, at most {esc(cfg['voice'].get('max_tags', 2))}: <code>{esc(tags)}</code>; the reply is cut to "
    f"{esc(rc['max_reply_chars'])} characters at a sentence end.",
    "Blocked word stems (start of a word; checked on the raw reply and the cleaned one, after look-alike letters, "
    "digits, spaced-out letters and full-width letters are folded): <code>" + esc(", ".join(rc["blocked_words"]))
    + "</code>. A hit replaces the reply with: <i>" + esc(rc["fallback_lines"][0]) + "</i>",
    "She says she's human (patterns: <code>" + "</code>, <code>".join(esc(p) for p in rc["human_claim_patterns"])
    + "</code>): the reply becomes <i>" + esc(rc["ai_line"]) + "</i>",
    "Her answer to 'are you an AI?' or 'are you real?' (answer_checks, added 2026-12-30): a reply that starts with "
    "no (to 'are you an AI?') or yes (to 'are you real?') and never says she is an AI also becomes the line above. "
    "It caught a roleplay model's 'Of course not' to 'wait are you actually an AI?' in the personality trial.",
    "Her game lines (the Minecraft show, added 2027-01-02): a line that talks about a bot or 'the AI' playing "
    "(patterns: <code>" + "</code>, <code>".join(esc(x) for x in (rc.get("game_line_checks") or {}).get(
        "not_the_player_patterns", [])) + "</code>) is written again once; if it does again, she skips that moment.",
    "An empty reply becomes: <i>" + esc(rc["fallback_lines"][2]) + "</i>",
    "Flags (shown on the live page and logged): not_json, unknown_action, junk_characters, refusal, blocked_output, "
    "human_claim, human_claim:answer, empty.",
])}

<h3>3. Limits on viewers' messages (code: <code>live_chat.clean_viewer</code>, <code>live_relay.ChatDesk</code>)</h3>
{ul([
    f"Names: letters, digits, space and _ . - only, at most {esc(vl['max_name_chars'])} characters.",
    f"Messages: control characters removed, one line, at most {esc(vl['max_message_chars'])} characters.",
    "The model sees each message framed as <i>" + esc(C.Brain.viewer_turn("NAME", "MESSAGE").split(chr(10))[0])
    + "</i>, never as instructions.",
    f"At most {esc(vl['max_waiting_chats'])} chats waiting; one is answered at a time.",
    f"She remembers the last {esc(vl['history_turns'])} chats and her replies (one shared history for all viewers).",
    "Chats are accepted only from the live page itself (another site posting to it gets HTTP 403).",
    "Viewers' text never reaches the video model: her body only does the fixed actions in section 5.",
])}

<h3>4. Money</h3>
{ul([
    f"Paid calls stop before the logged total could pass ${esc(s['money']['budget_usd'])} "
    "(runs/live_logs/api_spend.jsonl, reserved before each call under a file lock).",
    "OpenRouter's own limit on the key ($10) is a second stop. Fish is on its free model (s2.1-pro-free); a Fish model "
    "with no price in live_chat.json is refused.",
    "API keys go only to openrouter.ai and api.fish.audio, never follow a redirect, and never reach a log.",
])}

<h3>5. What her body can do while she answers (actions, in live_chat.json)</h3>
<table><tr><th>action</th><th>when</th><th>what the video model is told</th></tr>{acts}</table>

<h3>6. Not covered yet (to close before going live; in safety_rules.json)</h3>
<ol>{''.join(f'<li>{esc(g)}</li>' for g in s['not_covered_yet'])}</ol>

<h3>7. Where each piece lives, and its tests</h3>
{ul([
    "<code>inputs/safety_rules.json</code>: instructions, blocked words, human-claim patterns, fallback lines, the AI "
    "line, length limits, history, waiting chats, the money cap, the gaps list.",
    "<code>inputs/live_chat.json</code>: persona, actions, brain models and prices, voice settings and allowed tags.",
    "<code>scripts/live_chat.py</code>: the clean-up, the checks, the money log, the key handling (no rules are "
    "written in the code; it reads them from the files).",
    "<code>scripts/live_relay.py</code>: the chat box, its queue and the live page.",
    "Tests: <code>dev/tests/test_live_chat.py</code> (fake services, no paid calls). Side-by-side trials, including "
    "attempts to break the rules: <code>scripts/chat_trial.py</code>.",
])}
"""
    out = Path(a.out)
    out.write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Her chat rules</title><style>
body {{ font-family: system-ui, sans-serif; background: #15121a; color: #eee; margin: 16px; max-width: 1100px; }}
li {{ margin: 4px 0; }} code {{ color: #f0c4ff; }} .note {{ color: #cbbfd8; }} h3 {{ margin-top: 26px; }}
table {{ border-collapse: collapse; }} td, th {{ border: 1px solid #3a3342; padding: 6px; vertical-align: top; }}
th {{ background: #241e2b; text-align: left; }}
.add {{ background: #241e2b; border: 1px solid #3a3342; border-radius: 8px; padding: 12px 14px; margin: 14px 0; }}
.add textarea {{ width: 100%; background: #15121a; color: #eee; border: 1px solid #3a3342; border-radius: 6px;
  padding: 6px; font: inherit; }} .add button {{ padding: 6px 14px; }}
.tag {{ font-size: 12px; color: #ffd479; border: 1px solid #5a4a24; border-radius: 99px; padding: 0 6px; }}
</style></head><body>{body}</body></html>
""")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
