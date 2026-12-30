"""Train the personality LoRA (runs on the GPU pod, in its own venv; see scripts/persona_lora_pod.sh).

Reads train.jsonl / valid.jsonl from scripts/persona_data.py export: each line is the messages the live brain would
send (the short live persona, the stream so far, the moment) and her reply as JSON. The prompt is rendered with the
base model's own chat template, the same one llama.cpp uses from the GGUF on the Beelink, and only her reply's tokens
(plus the end-of-turn token) are trained. A plain PyTorch loop with PEFT, so it doesn't depend on a trainer's API.

  python persona_lora_train.py --data DIR --base MODEL_DIR --out ADAPTER_DIR [--rank 16 --epochs 2 --lr 1e-4]
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

DEV = "cuda"
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def encode(tok, row: dict, max_len: int) -> tuple[list[int], list[int]] | None:
    text = tok.apply_chat_template(row["messages"], add_generation_prompt=True, tokenize=False)
    prompt = tok(text, add_special_tokens=False)["input_ids"]
    target = tok(row["target"], add_special_tokens=False)["input_ids"] + [tok.eos_token_id]
    if len(prompt) + len(target) > max_len:
        return None
    return prompt + target, [-100] * len(prompt) + target


def load_rows(path: Path, tok, max_len: int) -> list[tuple[list[int], list[int]]]:
    rows, skipped = [], 0
    for line in path.read_text().splitlines():
        e = encode(tok, json.loads(line), max_len)
        if e is None:
            skipped += 1
        else:
            rows.append(e)
    print(f"{path.name}: {len(rows)} examples ({skipped} too long), "
          f"{sum(len(i) for i, _ in rows)} tokens, {sum(sum(1 for x in l if x != -100) for _, l in rows)} trained",
          flush=True)
    return rows


def mean_loss(model, rows) -> float:
    model.eval()
    tot, n = 0.0, 0
    with torch.no_grad():
        for ids, labels in rows:
            out = model(input_ids=torch.tensor([ids], device=DEV), labels=torch.tensor([labels], device=DEV))
            k = sum(1 for x in labels if x != -100)
            tot += out.loss.item() * k
            n += k
    model.train()
    return tot / max(n, 1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--dropout", type=float, default=0.05)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--max-len", type=int, default=4096)
    ap.add_argument("--seed", type=int, default=20261230)
    ap.add_argument("--device", default="cuda", help="cpu for a smoke test with a tiny model")
    ap.add_argument("--limit", type=int, help="use only this many training examples (a smoke test)")
    a = ap.parse_args()
    global DEV
    DEV = a.device
    random.seed(a.seed)
    torch.manual_seed(a.seed)

    # fix_mistral_regex: Nemo's tokenizer.json has a known wrong pre-tokenizer pattern (transformers warns); llama.cpp
    # tokenizes with the right one, so training must too or the two would split some words differently
    try:
        tok = AutoTokenizer.from_pretrained(a.base, fix_mistral_regex=True)
    except TypeError:
        tok = AutoTokenizer.from_pretrained(a.base)
    train = load_rows(a.data / "train.jsonl", tok, a.max_len)
    valid = load_rows(a.data / "valid.jsonl", tok, a.max_len)
    if a.limit:
        train, valid = train[:a.limit], valid[:max(1, a.limit // 4)]
    first = train[0][0]
    print("first example starts:", repr(tok.decode(first[:40])), "| bos ok:", first[0] == tok.bos_token_id, flush=True)

    t0 = time.time()
    DTYPE = torch.bfloat16 if DEV == "cuda" else torch.float32     # bf16 maths is very slow on a CPU
    try:
        model = AutoModelForCausalLM.from_pretrained(a.base, dtype=DTYPE, device_map=DEV)
    except TypeError:
        model = AutoModelForCausalLM.from_pretrained(a.base, torch_dtype=DTYPE, device_map=DEV)
    model.config.use_cache = False
    if DEV == "cuda":
        model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=a.alpha, lora_dropout=a.dropout,
                                             target_modules=TARGETS, task_type="CAUSAL_LM"))
    model.print_trainable_parameters()
    print(f"model loaded in {time.time() - t0:.0f} s", flush=True)

    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.0)
    steps = math.ceil(len(train) / a.accum) * a.epochs
    warm = max(1, steps // 10)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / warm) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / steps))))
    log = {"args": {k: str(v) for k, v in vars(a).items()}, "valid_loss": [], "train_loss": []}
    v0 = mean_loss(model, valid)
    log["valid_loss"].append(v0)
    print(f"valid loss before training: {v0:.4f}", flush=True)
    model.train()
    step, t1 = 0, time.time()
    for ep in range(a.epochs):
        order = list(range(len(train)))
        random.shuffle(order)
        run, k = 0.0, 0
        for j, idx in enumerate(order):
            ids, labels = train[idx]
            out = model(input_ids=torch.tensor([ids], device=DEV), labels=torch.tensor([labels], device=DEV))
            (out.loss / a.accum).backward()
            run += out.loss.item()
            k += 1
            if (j + 1) % a.accum == 0 or j == len(order) - 1:
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step()
                sched.step()
                opt.zero_grad(set_to_none=True)
                step += 1
                if step % 5 == 0:
                    log["train_loss"].append([step, run / k])
                    print(f"epoch {ep + 1} step {step}/{steps} loss {run / k:.4f} lr {sched.get_last_lr()[0]:.2e} "
                          f"({time.time() - t1:.0f} s)", flush=True)
                    run, k = 0.0, 0
        v = mean_loss(model, valid)
        log["valid_loss"].append(v)
        print(f"epoch {ep + 1} done: valid loss {v:.4f}", flush=True)

    a.out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(a.out)
    log["train_seconds"] = round(time.time() - t1, 1)
    log["peak_vram_gib"] = round(torch.cuda.max_memory_allocated() / 2**30, 1) if DEV == "cuda" else None

    # a few held-out moments, sampled, to see it speak before converting
    model.eval()
    model.config.use_cache = True
    samples = []
    for line in (a.data / "valid.jsonl").read_text().splitlines()[:6 if DEV == "cuda" else 1]:
        row = json.loads(line)
        text = tok.apply_chat_template(row["messages"], add_generation_prompt=True, tokenize=False)
        ids = tok(text, add_special_tokens=False, return_tensors="pt").to(DEV)
        with torch.no_grad():
            g = model.generate(**ids, max_new_tokens=100, do_sample=True, temperature=0.8, top_p=0.95,
                               pad_token_id=tok.eos_token_id)
        said = tok.decode(g[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)
        samples.append({"moment": row["messages"][-1]["content"][-200:], "student": said, "teacher": row["target"]})
        print("MOMENT:", row["messages"][-1]["content"][-120:].replace("\n", " "), "\n  LoRA:", said,
              "\n  teacher:", row["target"], flush=True)
    log["samples"] = samples
    (a.out / "train_log.json").write_text(json.dumps(log, indent=1, ensure_ascii=False))
    print(f"TRAIN DONE in {log['train_seconds']} s, peak {log['peak_vram_gib']} GiB, adapter in {a.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
