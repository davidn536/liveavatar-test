#!/usr/bin/env python3
"""Her game-line brain on the GPU pod, beside her face (2027-01-02, step 2 of the personality plan): Mistral Nemo
Instruct 2407 with DPO LoRA v2 (trained by David's Gemini agent on David's 869 rating pairs; round 5's winner "H").

Runs on the pod in AvatarForever's venv (transformers 4.57.6, torch, safetensors; no peft): the LoRA is merged into
the bf16 weights once at load (W += alpha/r * B @ A), so a reply costs what plain Nemo costs.
Serves an OpenAI-style POST /v1/chat/completions and GET /health on 127.0.0.1 only: the Beelink box reaches it through
an SSH tunnel (`sudo show face brain IP PORT`). Every request needs the per-session token (Authorization: Bearer ...)
read from --token-file at start; the OpenRouter key never comes here.
Stops by itself after --max-minutes, or when --stop-file appears; the pod's own stop ends it too.

  python nova_brain_serve.py --base /workspace/models/nemo-instruct-2407 --adapter /workspace/models/nova_v2_dpo \
      --token-file /dev/shm/nova_brain_token [--port 8095] [--max-minutes 240]
  python nova_brain_serve.py --selftest   (CPU, a tiny random model: the merge and the server, for the OptiPlex)
"""
from __future__ import annotations

import argparse
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import torch
from safetensors.torch import load_file
from transformers import AutoModelForCausalLM, AutoTokenizer

LOCK = threading.Lock()
PREFIX = "base_model.model."
MAX_NEW = 200          # a game line is a sentence or two; round 5 used 120


def check_adapter_config(cfg: dict) -> tuple[float, list[str]]:
    """Only plain LoRA can be merged this simply: refuse anything else rather than merge it wrong."""
    bad = {k: cfg.get(k) for k in ("use_dora", "use_rslora", "fan_in_fan_out", "lora_bias", "use_qalora")
           if cfg.get(k)}
    for k in ("rank_pattern", "alpha_pattern"):
        if cfg.get(k):
            bad[k] = cfg[k]
    for k in ("modules_to_save", "layers_to_transform", "trainable_token_indices", "layer_replication"):
        if cfg.get(k) not in (None, [], {}):
            bad[k] = cfg[k]
    if cfg.get("peft_type") != "LORA" or bad:
        raise SystemExit(f"adapter isn't plain LoRA, refusing to merge it: {cfg.get('peft_type')} {bad}")
    return float(cfg["lora_alpha"]) / float(cfg["r"]), list(cfg["target_modules"])


def merge_lora(model, adapter_dir: Path, device: str) -> int:
    cfg = json.loads((adapter_dir / "adapter_config.json").read_text())
    scale, targets = check_adapter_config(cfg)
    sd = load_file(str(adapter_dir / "adapter_model.safetensors"), device=device)
    mods = dict(model.named_modules())
    pairs = 0
    for k in sorted(sd):
        if k.endswith(".lora_B.weight"):
            continue
        if not k.endswith(".lora_A.weight") or not k.startswith(PREFIX):
            raise SystemExit(f"unexpected tensor in the adapter: {k}")
        name = k[len(PREFIX):-len(".lora_A.weight")]
        if name.rsplit(".", 1)[-1] not in targets or name not in mods:
            raise SystemExit(f"adapter tensor {k} has no matching layer in the model")
        lin = mods[name]
        a, b = sd[k].float(), sd[PREFIX + name + ".lora_B.weight"].float()
        if tuple(lin.weight.shape) != (b.shape[0], a.shape[1]):
            raise SystemExit(f"shape mismatch at {name}: {tuple(lin.weight.shape)} vs {b.shape[0]}x{a.shape[1]}")
        with torch.no_grad():
            lin.weight += (scale * (b @ a)).to(lin.weight.dtype)
        pairs += 1
    if pairs * 2 != len(sd):
        raise SystemExit(f"{len(sd)} tensors but {pairs} A/B pairs")
    return pairs


def load(base: str, adapter: str | None, device: str):
    try:
        tok = AutoTokenizer.from_pretrained(base, fix_mistral_regex=True)
    except TypeError:
        tok = AutoTokenizer.from_pretrained(base)
    dt = torch.bfloat16 if device == "cuda" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(base, dtype=dt, device_map=device)
    pairs = merge_lora(model, Path(adapter), device) if adapter else 0
    model.eval()
    return tok, model, pairs


def generate(tok, model, device: str, body: dict) -> dict:
    msgs = body.get("messages")
    if not isinstance(msgs, list) or not msgs or not all(isinstance(m, dict) for m in msgs):
        raise ValueError("no messages")
    text = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    ids = tok(text, return_tensors="pt", add_special_tokens=False).to(device)
    n_in = int(ids["input_ids"].shape[1])
    if n_in > 12000:
        raise ValueError(f"prompt too long ({n_in} tokens)")
    temp = float(body["temperature"]) if body.get("temperature") is not None else 0.85
    # the same sampling as round 5's pod server (top_p, min_p; transformers' own top_k default stays)
    kw = dict(max_new_tokens=max(1, min(int(body.get("max_tokens") or 120), MAX_NEW)),
              do_sample=temp > 0, temperature=max(temp, 1e-4), top_p=float(body.get("top_p", 0.95)),
              pad_token_id=tok.eos_token_id)
    if body.get("min_p"):
        kw["min_p"] = float(body["min_p"])
    with LOCK, torch.inference_mode():
        t0 = time.time()
        out = model.generate(**ids, **kw)
        secs = time.time() - t0
    new = out[0, n_in:]
    done = bool(len(new)) and int(new[-1]) == tok.eos_token_id
    content = tok.decode(new, skip_special_tokens=True).strip()
    stops = body.get("stop") or []
    for s in (stops if isinstance(stops, list) else [stops]):
        if isinstance(s, str) and s and s in content:
            content, done = content.split(s, 1)[0].rstrip(), True
    print(f"{time.strftime('%H:%M:%S')} in {n_in} out {len(new)} {secs:.2f}s", flush=True)
    return {"id": f"pod-{int(t0 * 1000)}", "object": "chat.completion", "model": body.get("model"),
            "provider": "pod",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                         "finish_reason": "stop" if done else "length"}],
            "usage": {"prompt_tokens": n_in, "completion_tokens": int(len(new)), "cost": 0.0}}


def serve(tok, model, device: str, token: str, port: int, stop_file: Path, max_minutes: float,
          ready: threading.Event | None = None) -> None:
    class H(BaseHTTPRequestHandler):
        def _send(self, code: int, obj: dict) -> None:
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authed(self) -> bool:
            got = self.headers.get("Authorization") or ""
            if hmac.compare_digest(got.encode(), ("Bearer " + token).encode()):
                return True
            self._send(401, {"error": "unauthorized"})
            return False

        def do_GET(self):
            if self.path != "/health":
                return self._send(404, {"error": "not found"})
            if self._authed():
                self._send(200, {"status": "ok"})

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                return self._send(404, {"error": "not found"})
            if not self._authed():
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > 2_000_000:
                    raise ValueError("bad length")
                self._send(200, generate(tok, model, device, json.loads(self.rfile.read(n))))
            except Exception as e:  # noqa: BLE001 - the caller logs it and airs its fallback
                self._send(400, {"error": {"code": 400, "message": f"{type(e).__name__}: {e}"[:300]}})

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    end = time.time() + max_minutes * 60

    def watch():
        while not stop_file.exists() and time.time() < end:
            time.sleep(2)
        print("stopping:", "stop file" if stop_file.exists() else "time limit", flush=True)
        srv.shutdown()

    threading.Thread(target=watch, daemon=True).start()
    print(f"serving on 127.0.0.1:{srv.server_address[1]} for at most {max_minutes:g} min", flush=True)
    if ready:
        ready.port = srv.server_address[1]
        ready.set()
    srv.serve_forever()


def selftest() -> None:
    """A tiny random Mistral and a fake adapter: the merge adds exactly alpha/r * B@A to every target, a wrong
    adapter is refused, and the server answers only with the token."""
    import tempfile
    import urllib.request
    from safetensors.torch import save_file
    from transformers import MistralConfig, MistralForCausalLM
    torch.manual_seed(0)
    tmp = Path(tempfile.mkdtemp())
    cfg = MistralConfig(vocab_size=64, hidden_size=32, intermediate_size=48, num_hidden_layers=2,
                        num_attention_heads=4, num_key_value_heads=2, head_dim=8, max_position_embeddings=64)
    m = MistralForCausalLM(cfg).eval()
    before = {n: p.detach().clone() for n, p in m.named_parameters()}
    targets = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
    sd = {}
    for n, mod in m.named_modules():
        if n.rsplit(".", 1)[-1] in targets:
            o, i = mod.weight.shape
            sd[f"{PREFIX}{n}.lora_A.weight"] = torch.randn(4, i)
            sd[f"{PREFIX}{n}.lora_B.weight"] = torch.randn(o, 4)
    ad = tmp / "ad"
    ad.mkdir()
    save_file(sd, str(ad / "adapter_model.safetensors"))
    acfg = {"peft_type": "LORA", "r": 4, "lora_alpha": 8, "target_modules": targets, "use_dora": False,
            "use_rslora": False, "fan_in_fan_out": False, "lora_bias": False, "modules_to_save": None,
            "rank_pattern": {}, "alpha_pattern": {}}
    (ad / "adapter_config.json").write_text(json.dumps(acfg))
    pairs = merge_lora(m, ad, "cpu")
    ok = pairs == 14
    for n, p in m.named_parameters():
        key = n[:-len(".weight")]
        if f"{PREFIX}{key}.lora_A.weight" in sd:
            want = before[n] + 2.0 * (sd[f"{PREFIX}{key}.lora_B.weight"] @ sd[f"{PREFIX}{key}.lora_A.weight"])
            ok &= torch.allclose(p, want, atol=1e-5)
        else:
            ok &= torch.equal(p, before[n])
    print("merge adds alpha/r * B@A to the 14 targets and nothing else:", "PASS" if ok else "FAIL")
    fails = 0 if ok else 1
    for bad in ({"use_dora": True}, {"use_rslora": True}, {"modules_to_save": ["lm_head"]}, {"peft_type": "IA3"}):
        (ad / "adapter_config.json").write_text(json.dumps({**acfg, **bad}))
        try:
            merge_lora(m, ad, "cpu")
            print("refuses", bad, "FAIL")
            fails += 1
        except SystemExit:
            print("refuses", bad, "PASS")

    class Tok:     # a stand-in tokenizer: the server's plumbing, not Nemo's template
        eos_token_id = 1

        def apply_chat_template(self, msgs, **kw):
            return " ".join(x["content"] for x in msgs)

        def __call__(self, text, **kw):
            return {"input_ids": torch.tensor([[2 + (ord(c) % 60) for c in text[:20]]])}

        def decode(self, ids, **kw):
            return "hi there"

    class Ids(dict):
        def to(self, d):
            return self

    tok = Tok()
    orig = tok.__call__
    Tok.__call__ = lambda self, text, **kw: Ids(orig(text, **kw))
    ready = threading.Event()
    threading.Thread(target=serve, args=(tok, m, "cpu", "tok123", 0, tmp / "stop", 1.0, ready), daemon=True).start()
    ready.wait(10)
    url = f"http://127.0.0.1:{ready.port}"

    def post(token):
        req = urllib.request.Request(url + "/v1/chat/completions", method="POST",
                                     data=json.dumps({"messages": [{"role": "user", "content": "[GAME] hi"}],
                                                      "max_tokens": 5, "temperature": 0.85, "top_p": 0.95,
                                                      "min_p": 0.05}).encode(),
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    code, j = post("tok123")
    good = code == 200 and j["choices"][0]["message"]["content"] == "hi there" and j["usage"]["cost"] == 0.0
    print("answers with the token:", "PASS" if good else f"FAIL {code} {j}")
    fails += not good
    code, _ = post("wrong")
    print("refuses a wrong token:", "PASS" if code == 401 else f"FAIL {code}")
    fails += code != 401
    (tmp / "stop").write_text("")
    print("ALL PASS" if not fails else f"{fails} FAILED")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base")
    ap.add_argument("--adapter", help="the LoRA folder (adapter_config.json, adapter_model.safetensors)")
    ap.add_argument("--token-file", help="the per-session token (read once at start)")
    ap.add_argument("--port", type=int, default=8095)
    ap.add_argument("--stop-file", default="/workspace/runs/live_logs/stop_brain")
    ap.add_argument("--max-minutes", type=float, default=240)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.base and a.adapter and a.token_file):
        ap.error("--base, --adapter and --token-file are needed")
    token = Path(a.token_file).read_text().strip()
    if len(token) < 24 or not token.isascii() or any(c.isspace() for c in token):
        raise SystemExit("the token file is empty or malformed")
    t0 = time.time()
    tok, model, pairs = load(a.base, a.adapter, a.device)
    gib = torch.cuda.memory_allocated() / 2**30 if a.device == "cuda" else 0.0
    print(f"model loaded in {time.time() - t0:.0f}s; LoRA pairs merged: {pairs}; {gib:.1f} GiB on the GPU", flush=True)
    stop = Path(a.stop_file)
    stop.unlink(missing_ok=True)
    serve(tok, model, a.device, token, a.port, stop, a.max_minutes)


if __name__ == "__main__":
    main()
