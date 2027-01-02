#!/usr/bin/env python3
"""Export clean DPO preference pairs directly from David's blind trial ratings (rounds 2, 3, 4b).

Zero AI teachers: every (prompt, chosen, rejected) pair comes from lines David actually rated.
Filters out separate-bot references, old hardcoded lore (moon grudge / chicken intern / pig agents),
and safety stand-ins so DPO teaches David's real comedic taste cleanly in first-person lean format.

Usage:
  python3 -I scripts/dpo_data.py --out dev/persona_lora/nova_v2_dpo
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402

SCORE = {"funny": 2, "ok": 1, "flop": 0}
STAND_IN = {"empty", "blocked_output", "human_claim"}
# Reject chosen lines (or game moments) that teach old separate-bot framing or hardcoded round-2 lore tics
BAD_CHOSEN_RE = re.compile(
    r"\b(the|my|a|your)\s+bot\b|\bintern\b|\bchicken\b|\bmoon\b|\bsecret agent\b|"
    r"\bfile number\b|\bfile designation\b|\bdirty? cartel\b|\(\.\.\.\)",
    re.I,
)
BAD_MOMENT_RE = re.compile(r"\b(the|your|my)\s+bot\b", re.I)

LEAN_SYSTEM = (
    "You are Nova, an openly AI streamer playing Minecraft live yourself. Always speak in first person "
    "('I', 'me')—you ARE the one playing, never mention a separate 'bot'.\n"
    "Your vibe: funny, quick, spontaneous, human—never robotic or assistant-like. Short and punchy, "
    "usually 4 to 15 words.\n\n"
    + C.LEAN_SAFETY
)


def clean_moment_text(m: dict) -> str:
    if m["kind"] == "game":
        return f"[GAME] {m['text']}"
    return f"[CHAT] {m['name']}: {m['text']}"


def build_pairs(root: Path, seed: int = 20270101, max_per_moment: int = 36) -> tuple[list[dict], list[dict], dict]:
    rnd = random.Random(seed)
    all_groups: list[tuple[str, list[dict]]] = []
    stats = {"rounds": {}, "total_pairs": 0, "funny_vs_flop": 0, "funny_vs_ok": 0, "ok_vs_flop": 0}

    for rname in ("round2", "round3", "round4b"):
        rfile = root / "dev" / "funny_trials" / "ratings" / f"funny_trial_{rname}.json"
        ffile = root / "dev" / "funny_trials" / rname / "full.json"
        if not rfile.exists() or not ffile.exists():
            continue
        rat = json.loads(rfile.read_text()).get("lines") or {}
        full = json.loads(ffile.read_text())
        by_letter = {c["letter"]: c for c in full["columns"].values()}
        moments = full["moments"]
        kept_r = 0

        for i, m in enumerate(moments, 1):
            # Skip old game moments worded around "the bot" / "your bot" so we never train separate-bot habits
            if m["kind"] == "game" and BAD_MOMENT_RE.search(m["text"]):
                continue
            items = []
            seen_say = set()
            for letter, col in sorted(by_letter.items()):
                v = rat.get(f"{letter}:{i}")
                if v not in SCORE:
                    continue
                rep = col["replies"][i - 1]
                say = (rep.get("say") or "").strip()
                flags = rep.get("flags") or []
                if not say or any(str(f).split(":")[0] in STAND_IN for f in flags):
                    continue
                # Deduplicate identical replies on the same moment
                key = say.lower()
                if key in seen_say:
                    continue
                seen_say.add(key)
                # Build short clean history (up to 4 prior turns, skipping bot-worded game moments)
                hist_msgs = [{"role": "system", "content": LEAN_SYSTEM}]
                for j in range(max(0, i - 5), i - 1):
                    pm = moments[j]
                    if pm["kind"] == "game" and BAD_MOMENT_RE.search(pm["text"]):
                        continue
                    psay = (col["replies"][j].get("say") or "").strip()
                    if psay and not BAD_CHOSEN_RE.search(psay):
                        hist_msgs.append({"role": "user", "content": clean_moment_text(pm)})
                        hist_msgs.append({"role": "assistant", "content": psay})
                hist_msgs.append({"role": "user", "content": clean_moment_text(m)})
                items.append({"score": SCORE[v], "rating": v, "say": say, "messages": hist_msgs, "col": col["label"]})

            pairs_m = []
            for a in items:
                if BAD_CHOSEN_RE.search(a["say"]):
                    continue
                for b in items:
                    if a["score"] <= b["score"]:
                        continue
                    # Prefer strong contrast (funny > flop) and clean funny > ok; cap ok > flop
                    kind = f"{a['rating']}_vs_{b['rating']}"
                    pairs_m.append({
                        "round": rname,
                        "moment_idx": i,
                        "kind": kind,
                        "weight": 2.0 if kind == "funny_vs_flop" else 1.0,
                        "messages": a["messages"],
                        "chosen": a["say"],
                        "rejected": b["say"],
                    })

            # Keep strong pairs first, then sample down per moment so no single moment dominates
            strong = [p for p in pairs_m if p["kind"] == "funny_vs_flop"]
            medium = [p for p in pairs_m if p["kind"] == "funny_vs_ok"]
            weak = [p for p in pairs_m if p["kind"] == "ok_vs_flop"]
            rnd.shuffle(strong)
            rnd.shuffle(medium)
            rnd.shuffle(weak)
            # Round 4b gets a slight boost since it's 100% first-person lean style
            cap = max_per_moment + (12 if rname == "round4b" else 0)
            chosen_pairs = (strong + medium + weak[: max(4, cap // 4)])[:cap]
            if chosen_pairs:
                all_groups.append((f"{rname}:M{i:02d}", chosen_pairs))
                kept_r += len(chosen_pairs)
                for p in chosen_pairs:
                    stats[p["kind"]] += 1
        stats["rounds"][rname] = kept_r

    # Split by moment group (not random pair) so validation tests unseen moments!
    rnd.shuffle(all_groups)
    n_valid_groups = max(3, round(len(all_groups) * 0.15))
    valid = [p for _, ps in all_groups[:n_valid_groups] for p in ps]
    train = [p for _, ps in all_groups[n_valid_groups:] for p in ps]
    rnd.shuffle(train)
    stats["total_pairs"] = len(train) + len(valid)
    stats["train_pairs"] = len(train)
    stats["valid_pairs"] = len(valid)
    stats["train_moments"] = len(all_groups) - n_valid_groups
    stats["valid_moments"] = n_valid_groups
    return train, valid, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "dev" / "persona_lora" / "nova_v2_dpo")
    ap.add_argument("--seed", type=int, default=20270101)
    ap.add_argument("--max-per-moment", type=int, default=36)
    a = ap.parse_args()
    train, valid, stats = build_pairs(ROOT, seed=a.seed, max_per_moment=a.max_per_moment)
    a.out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("train_dpo.jsonl", train), ("valid_dpo.jsonl", valid)):
        with (a.out / name).open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (a.out / "stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
