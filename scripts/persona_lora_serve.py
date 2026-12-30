#!/usr/bin/env python3
"""A tiny OpenAI-style chat server for the personality LoRA, on the GPU pod (2026-12-30).

Why: the Beelink rebooted twice under llama.cpp's all-core load that night, so the trial's LoRA columns were finished
on the pod instead. The box reaches this server through an SSH tunnel on 127.0.0.1:8095, the same address its own
llama-server used, so scripts/funny_trial.py needs no change.

The base model runs in bf16 with both adapters loaded; the request's "model" picks one:
  ...-e1         -> the 1-epoch adapter
  ...lora...     -> the 2-epoch adapter
  anything else  -> the base model with the adapter switched off
The prompt is built with the tokenizer's own chat template, as in training (persona_lora_train.py). There is no
grammar: the LoRA was trained to answer in JSON, and live_chat.finish_reply flags any reply that isn't.

It binds 127.0.0.1 only, serves one request at a time, and exits when STOP_FILE appears or after --max-minutes.
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

LOCK = threading.Lock()
DEV = "cuda"


def load(base: str, e2: str, e1: str):
    try:
        tok = AutoTokenizer.from_pretrained(base, fix_mistral_regex=True)
    except TypeError:
        tok = AutoTokenizer.from_pretrained(base)
    dt = torch.bfloat16 if DEV == "cuda" else torch.float32
    try:
        model = AutoModelForCausalLM.from_pretrained(base, dtype=dt, device_map=DEV)
    except TypeError:
        model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=dt, device_map=DEV)
    model = PeftModel.from_pretrained(model, e2, adapter_name="e2")
    model.load_adapter(e1, adapter_name="e1")
    model.eval()
    return tok, model


def pick(name: str) -> str | None:
    n = (name or "").lower()
    if n.endswith("-e1"):
        return "e1"
    if "lora" in n:
        return "e2"
    return None


def generate(tok, model, body: dict) -> dict:
    msgs = body.get("messages") or []
    if not isinstance(msgs, list) or not msgs:
        raise ValueError("no messages")
    text = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    ids = tok(text, return_tensors="pt", add_special_tokens=False).input_ids.to(DEV)
    max_new = max(1, min(int(body.get("max_tokens") or 300), 1000))
    temp = float(body.get("temperature") if body.get("temperature") is not None else 0.8)
    kw = dict(max_new_tokens=max_new, pad_token_id=tok.eos_token_id, eos_token_id=tok.eos_token_id)
    if temp > 0:   # llama.cpp's default sampler, so the CPU and GPU runs sample alike
        kw.update(do_sample=True, temperature=temp, top_k=40, top_p=0.95, min_p=0.05)
    else:
        kw.update(do_sample=False)
    adapter = pick(body.get("model", ""))
    with LOCK, torch.inference_mode():
        t0 = time.time()
        if adapter:
            model.set_adapter(adapter)
            out = model.generate(input_ids=ids, **kw)
        else:
            with model.disable_adapter():
                out = model.generate(input_ids=ids, **kw)
        secs = time.time() - t0
    new = out[0, ids.shape[1]:]
    done = bool(len(new)) and int(new[-1]) == tok.eos_token_id
    content = tok.decode(new, skip_special_tokens=True).strip()
    print(f"{time.strftime('%H:%M:%S')} {adapter or 'base'} in {ids.shape[1]} out {len(new)} {secs:.1f}s", flush=True)
    return {"id": f"local-{int(t0 * 1000)}", "object": "chat.completion", "model": body.get("model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                         "finish_reason": "stop" if done else "length"}],
            "usage": {"prompt_tokens": int(ids.shape[1]), "completion_tokens": int(len(new)), "cost": 0.0}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--e2", required=True, help="the 2-epoch adapter folder")
    ap.add_argument("--e1", required=True, help="the 1-epoch adapter folder")
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--stop-file", default="/workspace/lora/stop_serve")
    ap.add_argument("--max-minutes", type=float, default=30)
    ap.add_argument("--device", default="cuda", help="cpu for a test with a tiny model")
    a = ap.parse_args()
    global DEV
    DEV = a.device
    tok, model = load(a.base, a.e2, a.e1)
    print("model loaded; adapters:", list(model.peft_config), flush=True)

    class H(BaseHTTPRequestHandler):
        def _send(self, code: int, obj: dict) -> None:
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._send(200, {"status": "ok"} if self.path == "/health" else {"error": "not found"})

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                return self._send(404, {"error": "not found"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 2_000_000:
                    raise ValueError("bad length")
                self._send(200, generate(tok, model, json.loads(self.rfile.read(n))))
            except Exception as e:  # noqa: BLE001 - the caller logs it as an error
                self._send(400, {"error": f"{type(e).__name__}: {e}"[:300]})

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    stop, end = Path(a.stop_file), time.time() + a.max_minutes * 60
    stop.unlink(missing_ok=True)

    def watch():
        while not stop.exists() and time.time() < end:
            time.sleep(2)
        print("stopping:", "stop file" if stop.exists() else "time limit", flush=True)
        srv.shutdown()

    threading.Thread(target=watch, daemon=True).start()
    print(f"serving on 127.0.0.1:{a.port} for at most {a.max_minutes:g} min", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
