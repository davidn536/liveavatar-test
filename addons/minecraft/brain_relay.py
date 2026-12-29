#!/usr/bin/env python3
"""The Minecraft bot's AI service: an OpenAI-style /api/v1/chat/completions that forwards to OpenRouter. The bot
(Mindcraft) calls http://127.0.0.1:8765/api/v1 and never holds a key itself.

Since 2026-12-29 it runs in the Beelink box next to the bot, as show-relay.service (user show, /srv/show/app; the key
is in /home/show, which the bot's user mindcraft can't read). Before that it ran on the OptiPlex, reached through an
SSH reverse tunnel; that still works for tests:
  python3 -I addons/minecraft/brain_relay.py             (listens on 127.0.0.1:8765)
  ssh -N -o ExitOnForwardFailure=yes -R 127.0.0.1:8765:127.0.0.1:8765 beelink-box     (the tunnel, OptiPlex only)

What it allows (addons/minecraft/bot_brain.json): only the listed models; no streaming and no pictures; at most
max_tokens per answer (it forces that number); at most max_calls_per_minute. Every call is reserved at its worst case
and logged in runs/live_logs/api_spend.jsonl (purpose "bot"), and it stops before the bot's own budget
(bot_budget_usd) or the project's (money.budget_usd in inputs/safety_rules.json) would be passed. Each call's model,
tokens, cost, time and the first 300 characters of the answer go to runs/live_logs/bot_brain.jsonl.
The key is read from ~/.openrouter_api_key at each call and never logged or sent anywhere but openrouter.ai.
"""
from __future__ import annotations

import collections
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import live_chat as C  # noqa: E402

CONFIG = Path(__file__).resolve().parent / "bot_brain.json"
LOG = ROOT / "runs" / "live_logs" / "bot_brain.jsonl"
URL = C.OPENROUTER_URL


class BotBudget(C.Budget):
    """The project's ledger and cap, plus the bot's own cap on what purpose 'bot' has spent."""

    def __init__(self, cap_usd: float, bot_cap: float):
        super().__init__(cap_usd=cap_usd, purpose="bot")
        self.bot_cap = float(bot_cap)

    def bot_spent(self, rows=None) -> float:
        rows = self.entries() if rows is None else rows
        return round(self._total([e for e in rows if e.get("purpose") == "bot"]), 6)

    def reserve(self, usd: float, service: str = "", model: str = "") -> str:
        with self._locked():
            rows = self.entries()
            if self.bot_spent(rows) + usd > self.bot_cap:
                raise C.BudgetError(f"the bot's budget of ${self.bot_cap:.2f} would be passed "
                                    f"(bot spent ${self.bot_spent(rows):.4f}); raise bot_budget_usd to go on")
        return super().reserve(usd, service, model)


class Relay:
    def __init__(self):
        self.cfg = json.loads(CONFIG.read_text())
        safety = C.load_config()
        self.budget = BotBudget(float(safety.get("budget_usd", 5.0)), self.cfg["bot_budget_usd"])
        self.calls: collections.deque = collections.deque()
        self.lock = threading.Lock()

    def check(self, body: dict) -> str | None:
        m = self.cfg["models"]
        if body.get("model") not in m:
            return f"model {body.get('model')!r} is not allowed (bot_brain.json lists {', '.join(m)})"
        if body.get("stream"):
            return "streaming is not allowed"
        msgs = body.get("messages")
        if not isinstance(msgs, list) or not msgs:
            return "no messages"
        for x in msgs:
            if not isinstance(x, dict) or not isinstance(x.get("content"), str):
                return "only plain text messages are allowed (no pictures)"
        with self.lock:
            now = time.time()
            while self.calls and now - self.calls[0] > 60:
                self.calls.popleft()
            if len(self.calls) >= int(self.cfg["max_calls_per_minute"]):
                return f"more than {self.cfg['max_calls_per_minute']} calls a minute"
            self.calls.append(now)
        return None

    def forward(self, body: dict) -> tuple[int, bytes]:
        mid = body["model"]
        m = self.cfg["models"][mid]
        out = {"model": mid, "messages": body["messages"], "max_tokens": int(self.cfg["max_tokens"]),
               "provider": dict(self.cfg.get("provider") or {})}
        for k in ("stop", "temperature", "top_p"):
            if body.get(k) is not None:
                out[k] = body[k]
        if m.get("reasoning") is not None:
            out["reasoning"] = m["reasoning"]
        data = json.dumps(out).encode()
        est = (len(data) + 200) * m["in_per_m"] / 1e6 + out["max_tokens"] * m["out_per_m"] / 1e6
        rid = self.budget.reserve(est, "openrouter", mid)
        t0 = time.time()
        try:
            headers = {"Authorization": "Bearer " + C.read_key(C.OPENROUTER_KEY), "Content-Type": "application/json"}
            status, _, raw = C._post(URL, headers, data, float(self.cfg.get("timeout_s", 60)))
        except BaseException:
            self.budget.record(rid, {"service": "openrouter", "model": mid, "usd": round(est, 8), "estimated": True,
                                     "ok": False, "seconds": round(time.time() - t0, 2)})
            raise
        secs = round(time.time() - t0, 2)
        try:
            j = json.loads(raw)
        except ValueError:
            j = {}
        u = j.get("usage") if isinstance(j, dict) and isinstance(j.get("usage"), dict) else {}
        cost = u.get("cost")
        estimated = not C._money(cost)
        if estimated:
            ti, to = u.get("prompt_tokens"), u.get("completion_tokens")
            cost = ((ti * m["in_per_m"] + to * m["out_per_m"]) / 1e6 if isinstance(ti, int) and isinstance(to, int)
                    else (0.0 if status != 200 else est))
        self.budget.record(rid, {"service": "openrouter", "model": mid, "usd": round(float(cost), 8),
                                 "estimated": estimated, "ok": status == 200, "status": status,
                                 "tokens_in": u.get("prompt_tokens"), "tokens_out": u.get("completion_tokens"),
                                 "seconds": secs})
        try:
            text = j["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            text = ""
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": mid,
                                "status": status, "tokens_in": u.get("prompt_tokens"),
                                "tokens_out": u.get("completion_tokens"), "usd": round(float(cost), 8),
                                "seconds": secs, "answer": text[:300]}, ensure_ascii=False) + "\n")
        return status, raw


RELAY: Relay | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "bot-brain-relay"

    def log_message(self, fmt, *args):
        pass

    def reply(self, status: int, data: bytes):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def error(self, status: int, msg: str):
        print(f"refused ({status}): {msg}", flush=True)
        self.reply(status, json.dumps({"error": {"message": msg, "code": status}}).encode())

    def do_GET(self):
        if self.path.rstrip("/") == "/health":
            b = RELAY.budget
            return self.reply(200, json.dumps({"ok": True, "bot_spent": b.bot_spent(), "bot_cap": b.bot_cap,
                                               "all_spent": b.spent(), "cap": b.cap}).encode())
        self.error(404, "not found")

    def do_POST(self):
        if self.path.split("?")[0].rstrip("/") not in ("/api/v1/chat/completions", "/v1/chat/completions"):
            return self.error(404, "only /api/v1/chat/completions")
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.error(411, "no size sent")
        if not 0 < n <= int(RELAY.cfg["max_request_bytes"]):
            return self.error(413, f"requests are at most {RELAY.cfg['max_request_bytes']} bytes")
        try:
            body = json.loads(self.rfile.read(n))
        except ValueError:
            return self.error(400, "not JSON")
        if not isinstance(body, dict):
            return self.error(400, "send a JSON object")
        why = RELAY.check(body)
        if why:
            return self.error(400, why)
        try:
            status, raw = RELAY.forward(body)
        except C.BudgetError as exc:
            return self.error(402, str(exc))
        except C.ChatError as exc:
            return self.error(502, str(exc)[:300])
        self.reply(status, raw)


def main() -> int:
    global RELAY
    RELAY = Relay()
    port = int(RELAY.cfg["listen_port"])
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"bot brain relay on 127.0.0.1:{port}; bot spent ${RELAY.budget.bot_spent():.4f} of "
          f"${RELAY.budget.bot_cap:.2f}, project ${RELAY.budget.spent():.4f} of ${RELAY.budget.cap:.2f}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
