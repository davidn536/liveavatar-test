"""CPU test of the builder's LoRA match count (patch 02), with AvatarForever's real video-encoder weights.
A LoRA whose layer exists in the model logs "1 of 1"; one whose layer does not exist is refused before fusing.
Run: localcheck/afcpu/bin/python -I dev/tests/test_lora_match.py
"""
import logging
import shutil
import tempfile
import sys
from pathlib import Path

import torch
from safetensors.torch import save_file
from ltx_core.loader import LoraPathStrengthAndSDOps
from ltx_pipelines.utils import ModelLedger

ROOT = Path(__file__).resolve().parents[2]
CKPT = ROOT / "localcheck/vae_enc/af_vae_encoder_only.safetensors"
TMP = Path(tempfile.mkdtemp(prefix="lora_match_"))  # two tiny LoRA files; removed at the end
records = []
logging.basicConfig(level=logging.INFO)
logging.getLogger().addHandler(type("H", (logging.Handler,), {"emit": lambda self, r: records.append(r.getMessage())})())
failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += not ok


ledger = ModelLedger(dtype=torch.bfloat16, device=torch.device("cpu"), checkpoint_path=str(CKPT))
real_key = next(k for k in ledger.video_encoder().state_dict() if k.endswith(".weight"))
prefix = real_key[: -len(".weight")]
for name, pfx in (("real", prefix), ("fake", "transformer_blocks.0.attn1.no_such_layer")):
    save_file({f"{pfx}.lora_A.weight": torch.zeros(4, 8), f"{pfx}.lora_B.weight": torch.zeros(8, 4)}, str(TMP / f"{name}.safetensors"))


def build_with(lora_file):
    b = ledger.vae_encoder_builder
    b = type(b)(**{**b.__dict__, "loras": (LoraPathStrengthAndSDOps(str(lora_file), 1.0, None),)})
    records.clear()
    try:
        b.build(device=torch.device("cpu"), dtype=torch.bfloat16)
        return None
    except Exception as e:  # noqa: BLE001
        return e


err = build_with(TMP / "real.safetensors")
log = [m for m in records if "LoRA layers match" in m]
check("real layer counted", bool(log) and "1 of 1" in log[0], f"log={log} (then fuse: {type(err).__name__ if err else 'ok'})")
err = build_with(TMP / "fake.safetensors")
check("missing layer refused", isinstance(err, ValueError) and "only 0 of 1" in str(err), f"{type(err).__name__}: {err}")
shutil.rmtree(TMP, ignore_errors=True)
print("ALL PASS" if not failures else f"{failures} FAILED")
sys.exit(1 if failures else 0)
