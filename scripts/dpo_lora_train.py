#!/usr/bin/env python3
"""Train a DPO personality LoRA on Mistral-Nemo-Instruct-2407 from David's own blind ratings.

Pure PyTorch + PEFT (no fragile trl version dependency): uses model.disable_adapter() to compute
reference log-probs on the exact same single model in VRAM (~28 GiB peak in bf16 on 1 GPU).
Includes a small NLL anchor on the chosen response (RPO/CPO-style) so short spoken phrasing stays sharp.

Usage:
  python dpo_lora_train.py --data DIR --base MODEL_DIR --out ADAPTER_DIR
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

import torch
import torch.nn.functional as F
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def encode_pair(tok, row: dict, max_len: int) -> dict | None:
    text = tok.apply_chat_template(row["messages"], add_generation_prompt=True, tokenize=False)
    prompt = tok(text, add_special_tokens=False)["input_ids"]
    chosen = tok(row["chosen"], add_special_tokens=False)["input_ids"] + [tok.eos_token_id]
    rejected = tok(row["rejected"], add_special_tokens=False)["input_ids"] + [tok.eos_token_id]
    if len(prompt) + max(len(chosen), len(rejected)) > max_len:
        return None
    return {
        "prompt_len": len(prompt),
        "chosen_ids": prompt + chosen,
        "rejected_ids": prompt + rejected,
        "weight": float(row.get("weight", 1.0)),
    }


def load_pairs(path: Path, tok, max_len: int) -> list[dict]:
    out, skipped = [], 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        p = encode_pair(tok, json.loads(line), max_len)
        if p is None:
            skipped += 1
        else:
            out.append(p)
    print(f"{path.name}: {len(out)} pairs ({skipped} skipped)", flush=True)
    return out


def seq_logp(model, ids: list[int], prompt_len: int, dev: str) -> tuple[torch.Tensor, torch.Tensor]:
    """Return (sum_logp, mean_logp) over completion tokens only."""
    t = torch.tensor([ids], dtype=torch.long, device=dev)
    logits = model(input_ids=t).logits[:, :-1, :]
    targets = t[:, 1:]
    logps = F.log_softmax(logits.float(), dim=-1).gather(-1, targets.unsqueeze(-1)).squeeze(-1)
    comp = logps[:, prompt_len - 1 :]
    return comp.sum(), comp.mean()


def precompute_ref(model, rows: list[dict], dev: str) -> None:
    model.eval()
    with model.disable_adapter(), torch.no_grad():
        for r in rows:
            rc, _ = seq_logp(model, r["chosen_ids"], r["prompt_len"], dev)
            rr, _ = seq_logp(model, r["rejected_ids"], r["prompt_len"], dev)
            r["ref_chosen"] = rc.item()
            r["ref_rejected"] = rr.item()


def eval_dpo(model, rows: list[dict], beta: float, dev: str) -> tuple[float, float]:
    model.eval()
    tot_loss, wins = 0.0, 0
    with torch.no_grad():
        for r in rows:
            pc, _ = seq_logp(model, r["chosen_ids"], r["prompt_len"], dev)
            pr, _ = seq_logp(model, r["rejected_ids"], r["prompt_len"], dev)
            margin = beta * ((pc - r["ref_chosen"]) - (pr - r["ref_rejected"]))
            tot_loss += (-F.logsigmoid(margin)).item()
            if margin.item() > 0:
                wins += 1
    model.train()
    n = max(1, len(rows))
    return tot_loss / n, wins / n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--dropout", type=float, default=0.05)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--beta", type=float, default=0.1)
    ap.add_argument("--sft-weight", type=float, default=0.1, help="Small NLL anchor on chosen to prevent drift")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--max-len", type=int, default=2048)
    ap.add_argument("--seed", type=int, default=20270101)
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args()

    random.seed(a.seed)
    torch.manual_seed(a.seed)

    try:
        tok = AutoTokenizer.from_pretrained(a.base, fix_mistral_regex=True)
    except TypeError:
        tok = AutoTokenizer.from_pretrained(a.base)

    train = load_pairs(a.data / "train_dpo.jsonl", tok, a.max_len)
    valid = load_pairs(a.data / "valid_dpo.jsonl", tok, a.max_len)

    t0 = time.time()
    dtype = torch.bfloat16 if a.device == "cuda" else torch.float32
    try:
        model = AutoModelForCausalLM.from_pretrained(a.base, dtype=dtype, device_map=a.device)
    except TypeError:
        model = AutoModelForCausalLM.from_pretrained(a.base, torch_dtype=dtype, device_map=a.device)
    model.config.use_cache = False
    if a.device == "cuda":
        model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(
        model,
        LoraConfig(r=a.rank, lora_alpha=a.alpha, lora_dropout=a.dropout, target_modules=TARGETS, task_type="CAUSAL_LM"),
    )
    model.print_trainable_parameters()
    print(f"model loaded in {time.time() - t0:.0f}s; precomputing reference logps...", flush=True)

    t_ref = time.time()
    precompute_ref(model, train, a.device)
    precompute_ref(model, valid, a.device)
    print(f"ref logps done in {time.time() - t_ref:.0f}s", flush=True)

    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.01)
    steps = math.ceil(len(train) / a.accum) * a.epochs
    warm = max(1, steps // 10)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / warm) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / max(1, steps))))
    )

    vloss, vacc = eval_dpo(model, valid, a.beta, a.device)
    log = {"args": {k: str(v) for k, v in vars(a).items()}, "valid": [{"epoch": 0, "loss": vloss, "acc": vacc}]}
    print(f"before training: valid dpo_loss={vloss:.4f} pair_acc={vacc:.3f}", flush=True)

    best_loss = vloss
    a.out.mkdir(parents=True, exist_ok=True)
    model.train()
    step, t1 = 0, time.time()

    for ep in range(1, a.epochs + 1):
        order = list(range(len(train)))
        random.shuffle(order)
        run_loss, run_win, k = 0.0, 0, 0
        for j, idx in enumerate(order):
            r = train[idx]
            pc, mean_pc = seq_logp(model, r["chosen_ids"], r["prompt_len"], a.device)
            pr, _ = seq_logp(model, r["rejected_ids"], r["prompt_len"], a.device)
            margin = a.beta * ((pc - r["ref_chosen"]) - (pr - r["ref_rejected"]))
            dpo_loss = -F.logsigmoid(margin) * r["weight"]
            sft_loss = -mean_pc
            loss = (dpo_loss + a.sft_weight * sft_loss) / a.accum
            loss.backward()
            run_loss += dpo_loss.item()
            run_win += 1 if margin.item() > 0 else 0
            k += 1
            if (j + 1) % a.accum == 0 or j == len(order) - 1:
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step()
                sched.step()
                opt.zero_grad(set_to_none=True)
                step += 1
                if step % 10 == 0 or step == steps:
                    print(
                        f"ep {ep} step {step}/{steps} loss={run_loss/k:.4f} win={run_win/k:.2f} "
                        f"lr={sched.get_last_lr()[0]:.2e} ({time.time()-t1:.0f}s)",
                        flush=True,
                    )
                    run_loss, run_win, k = 0.0, 0, 0

        vloss, vacc = eval_dpo(model, valid, a.beta, a.device)
        log["valid"].append({"epoch": ep, "loss": round(vloss, 4), "acc": round(vacc, 4)})
        print(f"epoch {ep} done: valid dpo_loss={vloss:.4f} pair_acc={vacc:.3f}", flush=True)
        # Always save epoch 1 snapshot and keep best checkpoint at a.out
        ep_dir = a.out.parent / f"{a.out.name}_e{ep}"
        ep_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(ep_dir)
        if vloss <= best_loss or ep == 1:
            best_loss = vloss
            model.save_pretrained(a.out)

    log["train_seconds"] = round(time.time() - t1, 1)
    log["peak_vram_gib"] = round(torch.cuda.max_memory_allocated() / 2**30, 1) if a.device == "cuda" else None
    (a.out / "train_log.json").write_text(json.dumps(log, indent=2) + "\n")
    print(f"DPO TRAIN DONE in {log['train_seconds']}s, peak {log['peak_vram_gib']} GiB -> {a.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
