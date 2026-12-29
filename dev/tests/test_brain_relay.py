"""Checks for addons/minecraft/brain_relay.py, the bot's key-holding AI relay, against a fake OpenRouter: no paid
calls, no real key read, scratch ledger and log. Run: python3 -I -W ignore dev/tests/test_brain_relay.py SCRATCH_DIR"""
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("brain_relay", ROOT / "addons" / "minecraft" / "brain_relay.py")
br = importlib.util.module_from_spec(spec)
spec.loader.exec_module(br)

scratch = Path(sys.argv[1]).resolve()
scratch.mkdir(parents=True, exist_ok=True)
for name in ("ledger.jsonl", "ledger.jsonl.lock", "bot_brain.jsonl"):
    (scratch / name).unlink(missing_ok=True)

FAKE_KEY = "fake-key-for-tests-0000"
sent: list[dict] = []
upstream = {"status": 200, "cost": 0.0003}


def fake_post(url, headers, body, timeout):
    sent.append({"url": url, "headers": headers, "body": json.loads(body)})
    if upstream["status"] != 200:
        return upstream["status"], {}, b'{"error": {"message": "upstream broke"}}'
    return 200, {}, json.dumps({"choices": [{"message": {"content": "!collectBlocks(\"oak_log\", 5)"}}],
                                "usage": {"prompt_tokens": 4000, "completion_tokens": 30,
                                          "cost": upstream["cost"]}}).encode()


br.C._post = fake_post
br.C.read_key = lambda path: FAKE_KEY
br.LOG = scratch / "bot_brain.jsonl"
relay = br.Relay()
relay.budget = br.BotBudget(5.0, 1.0)
relay.budget.ledger = scratch / "ledger.jsonl"
relay.budget.lock_path = scratch / "ledger.jsonl.lock"
br.RELAY = relay
srv = ThreadingHTTPServer(("127.0.0.1", 0), br.Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

fails = 0


def check(name, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + name)
    fails += 0 if ok else 1


def call(body, path="/api/v1/chat/completions", raw=None):
    data = raw if raw is not None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


MODEL = "deepseek/deepseek-v4.1-flash-1017"
ok_body = {"model": MODEL, "messages": [{"role": "user", "content": "what next?"}], "max_tokens": 100000}

with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10) as r:
    h = json.loads(r.read())
check("health answers with both caps", h.get("ok") and h.get("bot_cap") == 1.0 and h.get("cap") == 5.0)

n0 = len(sent)
check("a model not on the list is refused", call({**ok_body, "model": "openai/gpt-6-pro"})[0] == 400)
check("streaming is refused", call({**ok_body, "stream": True})[0] == 400)
check("pictures are refused", call({**ok_body, "messages": [{"role": "user", "content": [
    {"type": "image_url", "image_url": {"url": "data:,"}}]}]})[0] == 400)
check("no messages is refused", call({**ok_body, "messages": []})[0] == 400)
check("a wrong path is refused", call(ok_body, path="/api/v1/embeddings")[0] == 404)
check("too big a request is refused",
      call(None, raw=b'{"x": "' + b"a" * (int(relay.cfg["max_request_bytes"]) + 10) + b'"}')[0] == 413)
check("refused calls never reach OpenRouter", len(sent) == n0)

status, j = call(ok_body)
check("an allowed call goes through", status == 200 and j["choices"][0]["message"]["content"].startswith("!collect"))
fw = sent[-1]
check("the relay adds the key", fw["headers"].get("Authorization") == "Bearer " + FAKE_KEY)
check("the answer length is capped", fw["body"]["max_tokens"] == int(relay.cfg["max_tokens"]))
check("data collection is denied", fw["body"].get("provider", {}).get("data_collection") == "deny")
check("it goes to OpenRouter's URL", fw["url"] == br.C.OPENROUTER_URL)
rows = [json.loads(x) for x in (scratch / "ledger.jsonl").read_text().splitlines()]
check("the ledger has a reservation and its close, as 'bot'",
      len(rows) == 2 and all(r.get("purpose") == "bot" for r in rows) and rows[1].get("usd") == 0.0003)
log = (scratch / "bot_brain.jsonl").read_text()
check("the call log has the answer", "collectBlocks" in log)
check("no log or ledger holds the key", FAKE_KEY not in log and FAKE_KEY not in (scratch / "ledger.jsonl").read_text())

upstream["status"] = 500
status, j = call(ok_body)
rows = [json.loads(x) for x in (scratch / "ledger.jsonl").read_text().splitlines()]
check("an upstream error passes through and costs 0", status == 500 and rows[-1].get("usd") == 0.0)
upstream["status"] = 200

relay.budget.bot_cap = 0.0004
status, j = call(ok_body)
check("the bot's own cap stops calls (402)", status == 402 and "bot's budget" in j["error"]["message"])
relay.budget.bot_cap = 1.0

relay.cfg["max_calls_per_minute"] = len(relay.calls) + 1
s1, _ = call(ok_body)
s2, j2 = call(ok_body)
check("the per-minute limit stops a runaway bot", s1 == 200 and s2 == 400 and "a minute" in j2["error"]["message"])

srv.shutdown()
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
