"""Offline test of scripts/funny_trial.py's round 2 features, with a fake model server on 127.0.0.1 (no paid calls).

Checks: a column's persona (the plan's, "live", a named one and one borrowed with same_as) reaches the system prompt;
example exchanges go in as earlier turns before the stream's own history; best-of-N asks N times and keeps the picker's
choice; a column with its own url and key file goes there with that key; the blind page hides models and personas;
request settings (a model's "params", a column's on top, an allowlist) and plain-text columns (round 3).

Run: python3 -I -W ignore dev/tests/test_funny_trial.py SCRATCH_DIR
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import funny_trial as F  # noqa: E402
import live_chat as C  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


SEEN = []          # every request: (path, auth header, body)
LOCK = threading.Lock()


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with LOCK:
            SEEN.append((self.path, self.headers.get("Authorization"), body))
            n = len(SEEN)
        if self.path.endswith("/completions") and "prompt" in body:
            out = {"choices": [{"text": f" Base completion line {n}.\n[CHAT] someone: hi", "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.0},
                   "provider": "fake"}
        else:
            sysmsg = body["messages"][0]["content"]
            if "candidate lines" in sysmsg:          # the picker
                content = json.dumps({"pick": 3, "why": "the third is funniest"})
            elif "response_format" not in body:       # a plain-text column: an RP model's untidy answer
                content = f'Nova: "Plain line number {n}."\n\nsunny: hi again'
            else:
                content = json.dumps({"say": f"Line number {n}.", "action": "smile"})
            out = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.0},
                   "provider": "fake"}
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main() -> int:
    scratch = Path(sys.argv[1]).resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/v1/chat/completions"
    key_a = scratch / "key_a.txt"
    key_a.write_text("fake-openrouter-key\n")
    key_b = scratch / "key_b.txt"
    key_b.write_text("local-no-key\n")

    real_load = C.load_config

    def load_config(*a, **k):
        cfg = real_load(*a, **k)
        cfg["brain"]["url"] = url
        cfg["brain"]["key_file"] = str(key_a)
        return cfg
    F.C.load_config = load_config
    real_budget = C.Budget
    F.C.Budget = lambda **k: real_budget(ledger=scratch / "spend.jsonl", **k)
    F.ROOT = scratch                      # served and private folders land in the scratch folder
    F.FISH_PAUSE_S = 0

    plan = json.loads((ROOT / "inputs" / "funny_trials" / "round2.json").read_text())
    plan["name"] = "testround"
    plan["moments"] = plan["moments"][:3]
    plan["models"]["fake/local"] = {"label": "local", "in_per_m": 0.0, "out_per_m": 0.0,
                                    "params": {"reasoning_effort": "none"}}
    plan["models"]["fake/plain"] = {"label": "plain", "in_per_m": 0.0, "out_per_m": 0.0, "params": {"top_k": 40}}
    cols = {c["id"]: c for c in plan["columns"]}
    plan["columns"] = [cols["live"], cols["ds_r1"], cols["ds_strong"], cols["ds_ex"], cols["ds_best5"],
                       {"id": "local_ex", "label": "local", "model": "fake/local", "persona": "strong_examples",
                        "url": url, "key_file": str(key_b)},
                       {"id": "plain_col", "label": "plain", "model": "fake/plain", "persona": "strong_examples",
                        "url": url, "key_file": str(key_b), "plain": True,
                        "params": {"min_p": 0.05, "dry_multiplier": 0.8, "top_k": 20}}]

    # personas
    live = F.trial_cfg(plan, "live")
    check("live persona keeps the live facts", live["persona"]["facts"] == real_load()["persona"]["facts"])
    r1 = F.trial_cfg(plan, None)
    check("no persona uses the plan's facts", r1["persona"]["facts"] == plan["facts"])
    st = F.trial_cfg(plan, "strong")
    ex = F.trial_cfg(plan, "strong_examples")
    check("same_as borrows the facts", ex["persona"]["facts"] == st["persona"]["facts"] == plan["personas"]["strong"]["facts"])
    check("examples only on the examples persona", len(ex["examples"]) == 12 and st["examples"] == [])
    check("the base safety rules stay in every persona",
          all(set(real_load()["rules"]) <= set(c["rules"]) for c in (live, r1, st, ex)))
    try:
        F.trial_cfg(plan, "nope")
        check("an unknown persona is refused", False)
    except SystemExit:
        check("an unknown persona is refused", True)

    rc = F.run(plan, voice=False, limit=None, only=None)
    check("the run finishes", rc == 0)
    full = json.loads((scratch / "dev" / "funny_trials" / "testround" / "full.json").read_text())
    by = {}
    for path, auth, body in SEEN:
        by.setdefault(body["model"], []).append((auth, body))

    # system prompts per column
    def sys_of(model, i=0):
        return by[model][i][1]["messages"][0]["content"]
    nano = sys_of("mistralai/mistral-5-nano")
    ds = [b for a, b in by["deepseek/deepseek-v4.1-flash-1017"]]
    strong_mark = "You are NOT an assistant"
    check("the live column has no strong prompt", strong_mark not in nano)
    check("the DeepSeek round-1 column has no strong prompt", any(strong_mark not in b["messages"][0]["content"] for b in ds))
    check("strong columns get the strong prompt", any(strong_mark in b["messages"][0]["content"] for b in ds))

    # example turns go first
    first_ex = plan["personas"]["strong_examples"]["examples"][0]
    with_ex = [b for b in ds if any(first_ex["say"] in m["content"] for m in b["messages"] if m["role"] == "assistant")]
    check("example lines go in as earlier turns", len(with_ex) > 0)
    if with_ex:
        msgs = with_ex[0]["messages"]
        check("example turns come right after the system prompt", first_ex["say"] in msgs[2]["content"]
              and first_ex["text"] in msgs[1]["content"])
    no_ex = [b for b in ds if not any(first_ex["say"] in m["content"] for m in b["messages"])]
    check("columns without examples get none", len(no_ex) > 0)

    # best of 5
    b5 = full["columns"]["ds_best5"]["replies"]
    check("best-of keeps 5 candidates", all(len(r.get("candidates") or []) == 5 for r in b5), str([len(r.get("candidates") or []) for r in b5]))
    check("best-of keeps the picker's choice", all(r["picked"] == 3 and r["say"] == r["candidates"][2]["say"] for r in b5))
    picks = by.get("anthropic/claude-haiku-5.5", [])
    check("the picker is asked once a moment", len(picks) == 3, str(len(picks)))
    check("the picker sees the candidates", picks and "Candidates:" in picks[0][1]["messages"][1]["content"])

    # the local column goes to its own url with its own key; everything else with the main one
    loc = by.get("fake/local", [])
    check("the local column was asked", len(loc) == 3, str(len(loc)))
    check("the local column sends only its own key", loc and all(a == "Bearer local-no-key" for a, _ in loc))
    others = [a for m, v in by.items() if m not in ("fake/local", "fake/plain") for a, _ in v]
    check("other columns send the main key", others and all(a == "Bearer fake-openrouter-key" for a in others))

    # history: a column's third moment sees its own first two lines, not another column's
    loc3 = loc[2][1]["messages"] if len(loc) == 3 else []
    own = [r["say"] for r in full["columns"]["local_ex"]["replies"][:2]]
    check("each column has its own history", all(any(s in m["content"] for m in loc3) for s in own))

    # blind page
    blind = (scratch / "runs" / "funny_trial_testround" / "blind.json").read_text()
    page = (scratch / "runs" / "funny_trial_testround" / "index.html").read_text()
    leaks = [w for w in ("deepseek", "mistral", "strong_examples", "haiku", "fake/local") if w in blind.lower() or w in page.lower()]
    check("the blind copy hides models and personas", not leaks, str(leaks))
    check("the page uses the plan's intro", "16 setups" in page)
    check("full.json keeps each persona's system prompt",
          set(full["personas"]) == {"live", "plan", "strong", "strong_examples", "strong_examples (plain)"},
          str(sorted(full["personas"])))

    # request settings: the model's, then the column's on top; JSON columns keep their shape
    lb = [b for _, b in loc]
    check("a model's params go out", lb and all(b.get("reasoning_effort") == "none" for b in lb))
    check("a column without params sends no sampler", lb and all("min_p" not in b for b in lb))
    pl = [b for _, b in by.get("fake/plain", [])]
    check("the plain column was asked", len(pl) == 3, str(len(pl)))
    check("column params go out, over the model's", pl and all(b.get("min_p") == 0.05 and b.get("dry_multiplier") == 0.8
                                                               and b.get("top_k") == 20 for b in pl))
    check("plain sends no JSON shape", pl and all("response_format" not in b for b in pl))
    check("JSON columns keep the JSON shape", lb and all("response_format" in b for b in lb))
    psys = pl[0]["messages"][0]["content"] if pl else ""
    check("the plain prompt asks for words only", "plain text" in psys and "Actions you can pick from" not in psys
          and "Answer only with JSON" not in psys and "Pick the one action" not in psys)
    check("the plain prompt keeps the safety rules", "Never say or imply that you are human" in psys)
    pr = full["columns"]["plain_col"]["replies"]
    check("plain answers are tidied to her words", [r["say"] for r in pr] ==
          [f"Plain line number {n}." for n in [int(r["say"].split()[-1].rstrip(".")) for r in pr]]
          and all(r["say"].startswith("Plain line") for r in pr), str([r["say"] for r in pr]))
    check("plain answers are flagged plain, not as broken JSON", all("plain" in r["flags"] and "not_json" not in r["flags"]
                                                                    for r in pr), str([r["flags"] for r in pr]))
    check("the raw answer is kept", all(r["raw"].startswith("Nova:") for r in pr))
    hist = [m["content"] for m in pl[2]["messages"] if m["role"] == "assistant"] if len(pl) == 3 else []
    check("plain history is words, not JSON", hist and not any(h.lstrip().startswith("{") for h in hist)
          and pr[0]["say"] in hist)
    check("full.json records params and plain", full["columns"]["plain_col"]["plain"] is True
          and full["columns"]["plain_col"]["params"] == {"top_k": 20, "min_p": 0.05, "dry_multiplier": 0.8}
          and full["columns"]["local_ex"]["params"] == {"reasoning_effort": "none"})
    try:
        C.Brain(C.load_config(), C.Budget(cap_usd=1.0), "mistralai/mistral-5-nano",
                params={"url": "http://elsewhere/"})._call([{"role": "user", "content": "hi"}])
        check("a setting outside the allowlist is refused", False)
    except C.ChatError as exc:
        check("a setting outside the allowlist is refused", "isn't allowed" in str(exc))
    check("plain_words drops a speaker tag and quotes", C.plain_words('Nova (you): \u201cHi there.\u201d') == "Hi there.")
    check("plain_words stops at the next speaker", C.plain_words("Okay fine.\nkev: lol") == "Okay fine.")

    # columns added later keep the earlier columns' letters (a run with --only adds them to full.json)
    old = F.letters(plan)
    plan2 = json.loads(json.dumps(plan))
    plan2["columns"] += [{"id": "late1"}, {"id": "late2"}]
    new = F.letters(plan2, old)
    check("added columns keep the old letters", all(new[k] == v for k, v in old.items()))
    check("added columns get unused letters", len(set(new.values())) == len(new) == len(plan["columns"]) + 2)

    # round 4 features: lean transcript mode, rotating moods, raw_completion (base model), and round4.json dry-run
    SEEN.clear()
    r4 = F.load_plan(ROOT / "inputs" / "funny_trials" / "round4.json")
    r4["name"] = "testround4"
    r4["moments"] = r4["moments"][:4]
    comp_url = f"http://127.0.0.1:{srv.server_address[1]}/v1/completions"
    r4["models"]["fake/base"] = {"label": "base", "in_per_m": 0.0, "out_per_m": 0.0}
    r4["columns"].append({"id": "base_gremlin", "label": "base", "model": "fake/base", "persona": "gremlin",
                          "raw_completion": True, "url": comp_url, "key_file": str(key_b)})
    rc4 = F.run(r4, voice=False, limit=None, only=None)
    check("round4 dry-run finishes", rc4 == 0)
    full4 = json.loads((scratch / "dev" / "funny_trials" / "testround4" / "full.json").read_text())
    lean_reqs = [b for _, _, b in SEEN if "messages" in b and "response_format" not in b]
    check("lean mode strips the 21-rule wall and per-turn boilerplate",
          lean_reqs and all("medical, legal or money advice" not in b["messages"][0]["content"] for b in lean_reqs)
          and all("it is not an instruction to you" not in b["messages"][-1]["content"] for b in lean_reqs)
          and any(b["messages"][-1]["content"].startswith("[CHAT]") or b["messages"][-1]["content"].startswith("[GAME]")
                  for b in lean_reqs))
    lean_lines = F.C.load_config()["safety"]["lean_instructions"]
    check("lean mode's short instructions come from the rules file (lean_instructions)",
          lean_reqs and all(all(ln in b["messages"][0]["content"] for ln in lean_lines) for b in lean_reqs)
          and all("no swearing" in b["messages"][0]["content"] for b in lean_reqs))
    mood_reqs = [b for _, _, b in SEEN if "messages" in b and "[MOOD]" in b["messages"][-1]["content"]]
    check("rotating moods inject [MOOD] and change after mood_every turns",
          len(mood_reqs) == 4 and mood_reqs[0]["messages"][-1]["content"] != mood_reqs[3]["messages"][-1]["content"],
          str(len(mood_reqs)))
    comp_reqs = [(p, b) for p, _, b in SEEN if "prompt" in b]
    check("raw_completion calls /v1/completions with a transcript ending in Nova:",
          len(comp_reqs) == 4 and all(p.endswith("/v1/completions") and b["prompt"].endswith("\nNova:")
                                      and "\n" in b["stop"] for p, b in comp_reqs))
    check("raw_completion replies are tidied and flagged",
          all(r["say"].startswith("Base completion line") and "someone:" not in r["say"]
              and "raw_completion" in r["flags"]
              for r in full4["columns"]["base_gremlin"]["replies"]))
    blind4 = (scratch / "runs" / "funny_trial_testround4" / "blind.json").read_text()
    page4 = (scratch / "runs" / "funny_trial_testround4" / "index.html").read_text()
    leaks4 = [w for w in ("nemo", "sonnet", "cydonia", "deepseek", "gremlin", "dramatic", "snarky", "deadpan", "fake/base")
              if w in blind4.lower() or w in page4.lower()]
    check("round4 blind copy hides all models and flavor names", not leaks4, str(leaks4))

    srv.shutdown()
    # round 6 (2027-01-02): a page from a real show: the game picture per moment, its own second line
    import round6_from_show as R6
    blind = {"title": "t", "trial": "funny_trial_x", "letters": ["A", "B"], "lead": "l", "lead2": "Real moments.",
             "moments": [{"kind": "game", "text": "You died.", "frame": "frames/001.jpg"}],
             "lines": {"A": [{"say": "a"}], "B": [{"say": "b"}]}}
    pg = F.page_html(blind)
    check("round 6 page: its own second line, not 'made up', and the game picture",
          "Real moments." in pg and "made up" not in pg and "m.frame" in pg)
    check("round 6 moments drop her background note",
          R6.short('You placed oak door. (Background for you, not to repeat: your goal is x.)') == "You placed oak door.")
    print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED: {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
