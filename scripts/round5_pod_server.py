#!/usr/bin/env python3
"""GPU pod server for Round 5: serves BOTH DPO LoRA v2 (Mistral-Nemo-Instruct) and Base Model (Mistral-Nemo-Base).

Loads one model at a time on GPU (so it fits comfortably on 48 GB or 80 GB GPUs, or both at once if >=80 GB),
exposes OpenAI-compatible /v1/chat/completions (for DPO LoRA) and /v1/completions (for Base Model),
plus GET /adapter.tar.gz to download the trained LoRA adapter, and POST /shutdown to exit cleanly.
Every request requires Authorization: Bearer <POD_TOKEN>.
"""
from __future__ import annotations

import argparse
import gc
import io
import json
import os
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer


class ModelPool:
    def __init__(self, instruct_dir: Path, adapter_dir: Path, base_dir: Path):
        self.instruct_dir = instruct_dir
        self.adapter_dir = adapter_dir
        self.base_dir = base_dir
        self.lock = threading.Lock()
        self.loaded_name: str | None = None
        self.model = None
        self.tok = None

    def _unload(self):
        if self.model is not None:
            del self.model
            self.model = None
            self.tok = None
            self.loaded_name = None
            gc.collect()
            torch.cuda.empty_cache()

    def ensure(self, kind: str):
        if self.loaded_name == kind:
            return
        self._unload()
        t0 = time.time()
        if kind == "dpo":
            try:
                self.tok = AutoTokenizer.from_pretrained(self.instruct_dir, fix_mistral_regex=True)
            except TypeError:
                self.tok = AutoTokenizer.from_pretrained(self.instruct_dir)
            base = AutoModelForCausalLM.from_pretrained(
                self.instruct_dir, torch_dtype=torch.bfloat16, device_map="cuda"
            )
            self.model = PeftModel.from_pretrained(base, self.adapter_dir)
            self.model.eval()
        elif kind == "base":
            try:
                self.tok = AutoTokenizer.from_pretrained(self.base_dir, fix_mistral_regex=True)
            except TypeError:
                self.tok = AutoTokenizer.from_pretrained(self.base_dir)
            self.model = AutoModelForCausalLM.from_pretrained(
                self.base_dir, torch_dtype=torch.bfloat16, device_map="cuda"
            )
            self.model.eval()
        else:
            raise ValueError(f"unknown model kind {kind!r}")
        self.loaded_name = kind
        print(f"loaded {kind} in {time.time() - t0:.1f}s", flush=True)

    def chat(self, messages: list[dict], max_tokens: int, temperature: float, top_p: float, min_p: float | None) -> tuple[str, int, int]:
        with self.lock:
            self.ensure("dpo")
            text = self.tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
            ids = self.tok(text, add_special_tokens=False, return_tensors="pt").to("cuda")
            in_n = ids["input_ids"].shape[1]
            kwargs = dict(
                max_new_tokens=max_tokens,
                do_sample=temperature > 0,
                temperature=max(temperature, 1e-4),
                top_p=top_p,
                pad_token_id=self.tok.eos_token_id,
            )
            if min_p is not None and min_p > 0:
                kwargs["min_p"] = min_p
            with torch.no_grad():
                out = self.model.generate(**ids, **kwargs)
            gen = out[0][in_n:]
            reply = self.tok.decode(gen, skip_special_tokens=True)
            return reply, in_n, len(gen)

    def complete(self, prompt: str, max_tokens: int, temperature: float, top_p: float,
                 repetition_penalty: float, stop: list[str]) -> tuple[str, int, int]:
        with self.lock:
            self.ensure("base")
            ids = self.tok(prompt, return_tensors="pt")
            input_ids = ids["input_ids"].to("cuda")
            attn = ids.get("attention_mask")
            if attn is not None:
                attn = attn.to("cuda")
            in_n = input_ids.shape[1]
            eos = self.tok.eos_token_id if self.tok.eos_token_id is not None else 2
            kwargs = dict(
                input_ids=input_ids,
                max_new_tokens=max_tokens,
                do_sample=temperature > 0,
                temperature=max(temperature, 1e-4),
                top_p=top_p,
                repetition_penalty=repetition_penalty,
                pad_token_id=eos,
                eos_token_id=eos,
            )
            if attn is not None:
                kwargs["attention_mask"] = attn
            with torch.no_grad():
                out = self.model.generate(**kwargs)
            gen = out[0][in_n:]
            text = self.tok.decode(gen, skip_special_tokens=True)
            for s in stop:
                if s and s in text:
                    text = text.split(s, 1)[0]
            return text, in_n, len(gen)


def make_adapter_tar(adapter_dir: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for p in sorted(adapter_dir.rglob("*")):
            if p.is_file():
                tf.add(p, arcname=str(p.relative_to(adapter_dir)))
    return buf.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--instruct", type=Path, default=None)
    ap.add_argument("--adapter", type=Path, default=None)
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--preload", choices=["none", "base", "dpo"], default="none")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--token-file", type=Path, required=True)
    ap.add_argument("--max-minutes", type=int, default=35)
    a = ap.parse_args()

    token = a.token_file.read_text().strip()
    pool = ModelPool(a.instruct, a.adapter, a.base)
    if a.preload != "none":
        pool.ensure(a.preload)
    deadline = time.time() + a.max_minutes * 60
    stop_evt = threading.Event()

    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            print(f"[srv] {fmt % args}", flush=True)

        def _auth(self) -> bool:
            if self.headers.get("Authorization") != f"Bearer {token}":
                self.send_response(401)
                self.end_headers()
                return False
            return True

        def _json(self, code: int, obj: dict):
            raw = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/health":
                self._json(200, {"ok": True, "loaded": pool.loaded_name})
                return
            if not self._auth():
                return
            if self.path == "/adapter.tar.gz":
                raw = make_adapter_tar(a.adapter)
                self.send_response(200)
                self.send_header("Content-Type", "application/gzip")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._auth():
                return
            if self.path == "/shutdown":
                self._json(200, {"ok": True})
                stop_evt.set()
                return
            try:
                n = int(self.headers.get("Content-Length") or "0")
                body = json.loads(self.rfile.read(n))
                max_tok = min(int(body.get("max_tokens") or 120), 300)
                temp = float(body.get("temperature", 0.8))
                top_p = float(body.get("top_p", 0.95))
                if self.path == "/v1/chat/completions":
                    min_p = body.get("min_p")
                    reply, pin, pout = pool.chat(body["messages"], max_tok, temp, top_p, float(min_p) if min_p else None)
                    self._json(200, {
                        "choices": [{"message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": pin, "completion_tokens": pout, "cost": 0.0},
                        "provider": "runpod_dpo",
                    })
                    return
                if self.path == "/v1/completions":
                    rep = float(body.get("repetition_penalty", 1.1))
                    stop = body.get("stop") or ["\n", "[CHAT]", "[GAME]"]
                    text, pin, pout = pool.complete(body["prompt"], max_tok, temp, top_p, rep, stop)
                    self._json(200, {
                        "choices": [{"text": text, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": pin, "completion_tokens": pout, "cost": 0.0},
                        "provider": "runpod_base",
                    })
                    return
                self._json(404, {"error": "not found"})
            except Exception as exc:
                import traceback
                tb = traceback.format_exc()
                print(f"[srv ERROR] {tb}", flush=True)
                self._json(500, {"error": {"message": f"{type(exc).__name__}: {exc}"}})

    srv = ThreadingHTTPServer((a.host, a.port), H)
    srv.timeout = 2.0
    print(f"Round 5 GPU server listening on {a.host}:{a.port}", flush=True)
    while not stop_evt.is_set() and time.time() < deadline:
        srv.handle_request()
    srv.server_close()
    print("Round 5 GPU server exiting.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
