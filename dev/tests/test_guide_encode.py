"""CPU test with AvatarForever's real video encoder weights (only the encoder, 638 MB, cut from the checkpoint):
  1. INFO only: the tiled encoder differs from the direct one near tile seams (measured 2026-12-21: 2-5% overall,
     up to 13% on a seam's latent frame). Patch 02 encodes the guide directly, in one pass, like LTX's official
     IC-LoRA pipeline does when no tiling config is given, so this does not affect our runs;
  2. a real pose guide at the guide size (224x416) encodes to the latent shape the AR loop expects;
  3. memory: measured separately in fresh processes (2026-12-21, float32 on CPU): 49 frames +0.33 GB,
     97 frames +1.22 GB peak, about 18 MB per frame, so the 1001-frame guide needs roughly 10-19 GB at its peak.
     The guide is encoded before the transformer is built, so this fits on an 80 GB GPU.
Run: localcheck/afcpu/bin/python -I dev/tests/test_guide_encode.py
"""

import sys
import time
from pathlib import Path

import torch
from ltx_core.model.video_vae import TilingConfig
from ltx_core.model.video_vae.tiling import SpatialTilingConfig, TemporalTilingConfig
from ltx_pipelines.utils import ModelLedger
from ltx_pipelines.utils.media_io import load_video_conditioning

ROOT = Path(__file__).resolve().parents[2]
CKPT = ROOT / "localcheck/vae_enc/af_vae_encoder_only.safetensors"
torch.set_num_threads(8)
failures = 0


def check(name, ok, detail=""):
    global failures
    print(f"{name}: {'PASS' if ok else 'FAIL'} {detail}", flush=True)
    failures += not ok


ledger = ModelLedger(dtype=torch.float32, device=torch.device("cpu"), checkpoint_path=str(CKPT))
enc = ledger.video_encoder()
print("encoder built:", sum(p.numel() for p in enc.parameters()) / 1e6, "M params", flush=True)

# 1. tiled vs direct on a real guide clip: 81 frames at 64x128 (small, so the CPU copes), tiles of 32 frames
x = load_video_conditioning(str(ROOT / "inputs/guides/low2_move_10s.mp4"), height=128, width=64, frame_cap=81,
                            dtype=torch.float32, device=torch.device("cpu"))
with torch.inference_mode():
    t0 = time.time()
    direct = enc(x)
    t_direct = time.time() - t0
    cfg = TilingConfig(spatial_config=SpatialTilingConfig(tile_size_in_pixels=512, tile_overlap_in_pixels=64),
                       temporal_config=TemporalTilingConfig(tile_size_in_frames=32, tile_overlap_in_frames=8))
    tiled = enc.tiled_encode(x, cfg)
rel = ((tiled - direct).norm() / direct.norm()).item()
per_frame = ((tiled - direct).flatten(3).norm(dim=-1).mean(1) / direct.flatten(3).norm(dim=-1).mean(1))[0]
print(f"1 INFO tiled vs direct (not used by patch 02): shape {tuple(direct.shape)}, relative difference {rel:.4f}, "
      f"worst latent frame {per_frame.max().item():.4f}")

# 2. real guide at the real guide size, a 17-frame slice (shape check)
y = load_video_conditioning(str(ROOT / "inputs/guides/low2_hold_10s.mp4"), height=416, width=224, frame_cap=17,
                            dtype=torch.float32, device=torch.device("cpu"))
with torch.inference_mode():
    t0 = time.time()
    z = enc(y)
    t_full = time.time() - t0
check("2 guide latent shape", tuple(z.shape) == (1, 128, 3, 13, 7), f"{tuple(z.shape)} in {t_full:.1f}s")
print(f"   latent mean {z.mean().item():+.3f} std {z.std().item():.3f} (normalized latents are roughly mean 0, std 1)")

print("ALL PASS" if not failures else f"{failures} FAILED")
sys.exit(1 if failures else 0)
