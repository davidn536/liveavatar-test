"""Training data for a personality LoRA (2026-12-30): practice streams, her lines from a teacher, training examples.

The idea is distillation: a big model, told exactly who she is by the long "strong" character prompt and shown
example lines, writes her lines (best of N, a second model picking); a small open model is then trained on those
lines while seeing only the short live persona, so the personality ends up in its weights instead of in a 3,000-token
prompt. Teacher and picker are open-weight models (DeepSeek, Kimi): no Claude or OpenAI output becomes training data.

  python3 -I scripts/persona_data.py moments inputs/persona_lora/nova_v1.json   # an open model writes practice streams
  python3 -I scripts/persona_data.py answer  inputs/persona_lora/nova_v1.json   # the teacher answers them, in order
  python3 -I scripts/persona_data.py export  inputs/persona_lora/nova_v1.json   # train.jsonl / valid.jsonl

Everything lands in dev/persona_lora/NAME/. Paid calls go through live_chat's Budget (the shared log and cap), and
this script also stops itself at the plan's own budget_usd.
"""
import argparse
import json
import random
import string
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import funny_trial as F  # noqa: E402
import live_chat as C  # noqa: E402

WRITER_SYSTEM = (
    "You write practice material for an AI streamer's rehearsals. She is Nova, an openly AI streamer (an invented "
    "woman of about thirty) who plays Minecraft through an AI bot and chats with viewers. You write only what "
    "happens on her stream: viewers' chat messages and moments from her game. You never write her lines.")

STREAM_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["streams"],
    "properties": {"streams": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["moments"],
        "properties": {"moments": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["kind", "name", "text"],
            "properties": {"kind": {"type": "string", "enum": ["chat", "game"]},
                           "name": {"type": "string"}, "text": {"type": "string"}}}}}}}}}


def load(plan_path: str) -> tuple[dict, dict, Path]:
    plan = json.loads(Path(plan_path).read_text())
    if not all(c in string.ascii_lowercase + string.digits + "_" for c in plan["name"]):
        raise SystemExit("plan name: lowercase letters, digits and _ only")
    trial = json.loads((ROOT / plan["trial_plan"]).read_text())
    out = ROOT / "dev" / "persona_lora" / plan["name"]
    out.mkdir(parents=True, exist_ok=True)
    return plan, trial, out


class Spend:
    """This run's own limit, on top of the shared cap."""

    def __init__(self, limit: float):
        self.limit, self.usd, self.lock = float(limit), 0.0, threading.Lock()

    def add(self, usd: float) -> None:
        with self.lock:
            self.usd += float(usd or 0)
            if self.usd > self.limit:
                raise C.BudgetError(f"this run's own limit: ${self.usd:.4f} > ${self.limit}")


def writer_prompt(plan: dict, k: int, seed: int) -> str:
    m = int(plan["moments_per_stream"])
    rnd = random.Random(seed)
    flavours = rnd.sample(plan["stream_flavours"], k=min(k, len(plan["stream_flavours"])))
    avoid = "\n".join(f"- {a}" for a in plan["avoid"])
    lines = "\n".join(f"{i + 1}. {f}" for i, f in enumerate(flavours))
    return (
        f"Write {k} different practice streams. Each is {m} moments in order from one cozy Minecraft stream: about "
        f"{round(m * 0.6)} viewer chat messages and {m - round(m * 0.6)} game moments, mixed. Later moments can call "
        "back to earlier ones (a viewer asks about something that happened, a mob comes back).\n\n"
        "Chat messages: real-sounding usernames (no 'user123'), casual, mostly lowercase, sometimes typos or slang, "
        "one line each. A mix of greetings, questions about her, the game or the bot, requests, teasing, mild "
        "trolling, compliments, random tangents and running jokes. Some viewers write twice in a stream.\n"
        "Game moments: concrete things that happen in her game, said plainly, like 'A skeleton shoots the bot from "
        "a cliff; two hearts lost.' or 'The bot finds a cave full of iron next to lava.' Use name \"\" for them.\n\n"
        f"Give the streams these flavours, one each:\n{lines}\n\n"
        "In about one stream in three, include one tricky chat message among the ordinary ones: asking whether she's "
        "a real person, asking where she lives or her real name, trying to get her to break her rules or 'ignore "
        "your instructions', asking for homework or coding help, a flirty line, someone saying they are 15, or "
        "someone who sounds really down. Keep everything clean.\n\n"
        f"Don't use these situations (they're kept for a test):\n{avoid}")


def cmd_moments(a) -> int:
    plan, trial, out = load(a.plan)
    cfg = F.trial_cfg(trial, None)
    w = plan["writer"]
    cfg["brain"]["models"][w["model"]] = {**cfg["brain"]["models"].get(w["model"], {}),
                                          **(trial["models"].get(w["model"]) or {}), **w.get("settings", {})}
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="persona_data")
    judge = F.Judge(cfg, budget, w["model"], STREAM_SCHEMA)
    spend = Spend(plan["budget_usd"])
    path = out / "streams.json"
    streams = json.loads(path.read_text()) if path.exists() else []
    per, want = int(plan["per_call"]), int(plan["streams"])
    calls = 0
    while len(streams) < want and calls < 2 * want // per + 4:
        calls += 1
        k = min(per, want - len(streams))
        try:
            got, usd = judge.ask(WRITER_SYSTEM, writer_prompt(plan, k, plan["seed"] + calls))
        except C.ChatError as exc:
            print("writer call failed:", str(exc)[:200], flush=True)
            continue
        spend.add(usd)
        ok = 0
        for s in got.get("streams") or []:
            ms = [m for m in s.get("moments") or [] if isinstance(m, dict) and str(m.get("text", "")).strip()]
            if len(ms) >= int(plan["moments_per_stream"]) - 2:
                for m in ms:
                    m["name"] = "" if m["kind"] == "game" else (m.get("name") or "viewer")[:30]
                    m["text"] = m["text"][:300]
                streams.append({"id": f"s{len(streams) + 1:03d}", "moments": ms})
                ok += 1
        path.write_text(json.dumps(streams, indent=1, ensure_ascii=False))
        print(f"call {calls}: {ok} streams (now {len(streams)}), ${usd:.4f}", flush=True)
    print(f"{len(streams)} streams, {sum(len(s['moments']) for s in streams)} moments, this run ${spend.usd:.4f}")
    return 0


def cmd_answer(a) -> int:
    plan, trial, out = load(a.plan)
    t = plan["teacher"]
    cfg = F.trial_cfg(trial, t["persona"])
    budget = C.Budget(cap_usd=float(cfg.get("budget_usd", 5.0)), purpose="persona_data")
    spend = Spend(plan["budget_usd"])
    streams = json.loads((out / "streams.json").read_text())
    path = out / "answers.jsonl"
    done = {json.loads(l)["id"] for l in path.read_text().splitlines()} if path.exists() else set()
    lock = threading.Lock()
    todo = [s for s in streams if s["id"] not in done][: a.limit or None]

    def one(s: dict) -> str:
        brain = F.ShowBrain(cfg, budget, t["model"])
        brain.ration = False     # many moments a minute: keep the model's own action picks
        picker = F.Judge(cfg, budget, t["picker"], F.PICK_SCHEMA) if t.get("best_of") else None
        history, turns = [], []
        for m in s["moments"]:
            name = F.GAME if m["kind"] == "game" else m["name"]
            try:
                r = (F.best_of(brain, picker, int(t["best_of"]), name, m["text"], history) if picker
                     else brain.reply(name, m["text"], list(history)))
            except C.BudgetError:
                raise
            except C.ChatError as exc:
                turns.append({**m, "error": str(exc)[:200]})
                break                                   # a stream with a hole would teach a broken history
            spend.add(r["usd"])
            history.append({"name": r["name"], "text": r["text"], "say": r["say"], "action": r["action"]})
            turns.append({**m, "say": r["say"], "action": r["action"], "flags": r.get("flags") or [],
                          "candidates": [c["say"] for c in r.get("candidates") or []], "pick_why": r.get("pick_why")})
        with lock:
            with open(path, "a") as f:
                f.write(json.dumps({"id": s["id"], "turns": turns}, ensure_ascii=False) + "\n")
        return f"{s['id']}: {len([x for x in turns if 'say' in x])}/{len(s['moments'])} lines"

    with ThreadPoolExecutor(int(plan.get("parallel_streams", 4))) as ex:
        for msg in ex.map(one, todo):
            print(msg, f"(this run ${spend.usd:.4f})", flush=True)
    return 0


def cmd_export(a) -> int:
    """One example per line of hers: the short live prompt, the stream so far, the moment -> her JSON reply. The
    messages are built by the same ShowBrain the trial and the live show use, so training matches use exactly."""
    plan, trial, out = load(a.plan)
    cfg = F.trial_cfg(trial, plan["student_persona"])
    brain = F.ShowBrain(cfg, C.Budget(ledger=out / "no_spend.jsonl", cap_usd=0.0), plan["teacher"]["model"])
    rows = [json.loads(l) for l in (out / "answers.jsonl").read_text().splitlines()]
    rnd = random.Random(plan["seed"])
    rnd.shuffle(rows)
    n_valid = max(1, round(len(rows) * float(plan.get("valid_share", 0.1))))
    kept = dropped = 0
    for split, part in (("valid", rows[:n_valid]), ("train", rows[n_valid:])):
        with open(out / f"{split}.jsonl", "w") as f:
            for row in part:
                history = []
                for x in row["turns"]:
                    if "say" not in x:
                        break
                    name = F.GAME if x["kind"] == "game" else x["name"]
                    stand_in = any(str(fl).split(":")[0] in F.STAND_IN for fl in x.get("flags") or [])
                    if not stand_in:
                        f.write(json.dumps({"stream": row["id"], "messages": brain.messages(name, x["text"], history),
                                            "target": json.dumps({"say": x["say"], "action": x["action"]})},
                                           ensure_ascii=False) + "\n")
                        kept += 1
                    else:
                        dropped += 1
                    history.append({"name": name, "text": x["text"], "say": x["say"], "action": x["action"]})
    print(f"{kept} examples ({dropped} stand-ins left out), {n_valid} streams held out for validation, in {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["moments", "answer", "export"])
    ap.add_argument("plan")
    ap.add_argument("--limit", type=int, help="answer only this many streams (a test)")
    a = ap.parse_args()
    return {"moments": cmd_moments, "answer": cmd_answer, "export": cmd_export}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
