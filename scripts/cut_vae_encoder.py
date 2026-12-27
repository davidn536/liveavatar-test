#!/usr/bin/env python3
"""Cut AvatarForever's video VAE encoder out of its 46 GB checkpoint, for the CPU tests (2026-12-27; the original
cut, localcheck/vae_enc/af_vae_encoder_only.safetensors, 638 MB, was made on 2026-12-21 the same way).
dev/tests/test_lora_match.py and test_guide_encode.py load it with ltx_pipelines' ModelLedger(checkpoint_path=...),
which reads the "config" metadata, so both metadata entries are copied too.

  localcheck/afcpu/bin/python -I scripts/cut_vae_encoder.py CHECKPOINT OUT
  CHECKPOINT: avatarforever-ltx-2.3-22b.safetensors (LetsThink/AvatarForever on Hugging Face, the revision in
              scripts/setup_af.sh). Cut it on the pod, where the checkpoint already is, then scp the result back.
  OUT:        localcheck/vae_enc/af_vae_encoder_only.safetensors
Tensors are read one at a time (safe_open), so memory stays near the output's size.
"""
import sys

from safetensors import safe_open
from safetensors.torch import save_file

KEEP = ("vae.encoder.", "vae.per_channel_statistics.")


def main(src: str, out: str) -> int:
    with safe_open(src, framework="pt") as f:
        meta = f.metadata() or {}
        keys = [k for k in f.keys() if k.startswith(KEEP)]
        if not keys:
            print(f"no tensors starting with {KEEP} in {src}")
            return 1
        tensors = {k: f.get_tensor(k) for k in keys}
    keep_meta = {k: meta[k] for k in ("config", "model_version") if k in meta}
    save_file(tensors, out, metadata=keep_meta)
    print(f"{len(tensors)} tensors, metadata {sorted(keep_meta)} -> {out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
