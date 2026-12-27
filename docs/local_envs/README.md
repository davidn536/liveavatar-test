# Rebuilding the OptiPlex's local test environments

The OptiPlex (Ubuntu 26.04, no NVIDIA GPU, system Python 3.14 with no pip or venv) runs every CPU test in `uv`
environments under `localcheck/`, which is not in git (31 GB). This page says how to rebuild what the tests need.
Install only from trusted sources: PyPI and the PyTorch index through uv (it checks their hashes), and official
GitHub repos and releases with their checksums checked.

The package lists here were taken with `uv pip freeze` on 2026-12-27.

| Environment | Python | Used by | List | torch from |
|---|---|---|---|---|
| `localcheck/venv` | 3.10.22 | the analysis scripts (`seam_check.py`, `mask_skips.py`, `burst_finder.py`, `mouth_check.py`) and `test_mouth_check.py` (insightface needs numpy 1.x) | `venv.txt`, with `venv_constraints.txt` | https://download.pytorch.org/whl/cu128 (torch 2.8.0+cu128; runs on CPU) |
| `localcheck/afcpu` | 3.11.18 | AvatarForever's code on CPU: `test_live.py`, `test_redo_skips.py`, `test_prompt_schedule.py`, `test_lora_match.py`, `test_guide_encode.py`, `live_af.py --fake` | `afcpu.txt` | https://download.pytorch.org/whl/cpu (torch 2.11.0+cpu) |
| `localcheck/venv-tts` | 3.12.16 | Qwen3-TTS voice clips (`tts_qwen.py`, Sessions 1-2) | `venv-tts.txt` | https://download.pytorch.org/whl/cu128 (torch 2.8.0+cu128) |

`test_ratings.py`, `prompt_ratings.py`, `live_relay.py`, `live_probe.py`, `serve_site.py` and `make_gallery.py` need
only the system Python (standard library).

## Steps

1. uv: from https://github.com/astral-sh/uv/releases (0.13.17 was used), checked against the release's sha256 file,
   into `~/.local/bin`.
2. AvatarForever's code, for `afcpu`, in `dev/avatarforever/` (also not in git):
   ```
   git clone https://github.com/leeruibin/avatarforever dev/avatarforever
   git -C dev/avatarforever checkout de4deb6
   ```
   then apply the same `loras=[]` fix and patches as the pod does: the `sed` line and the `git apply` loop in
   `scripts/setup_af.sh` (with `$AF` = `dev/avatarforever` and `$W` = this project folder). Patches 01-05 in order.
3. Each environment, for example `afcpu`:
   ```
   uv venv -p 3.11 localcheck/afcpu
   uv pip install -p localcheck/afcpu/bin/python -r docs/local_envs/afcpu.txt --extra-index-url https://download.pytorch.org/whl/cpu
   ```
   `afcpu.txt` installs `dev/avatarforever/packages/ltx-core` and `ltx-pipelines` as editable (`-e file:///...` lines
   with this machine's path; change it if the folder moved). For `venv` add `-c docs/local_envs/venv_constraints.txt`
   and the cu128 index.
4. insightface's `buffalo_l` face models, for the mouth check and face match, in `localcheck/.insightface/models/buffalo_l/`:
   insightface downloads `buffalo_l.zip` from its GitHub releases on first use. Only two files are used by the mouth
   check, and the pod gets copies of them from here; their sha256 (also checked by `scripts/setup_mouth.sh`):
   - `det_10g.onnx` 5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91
   - `1k3d68.onnx` df5c06b8a0c12e422b2ed8947b8869faa4105387f199c477af038aa01f9a45cc
   These models are non-commercial: fine for tests, to be swapped before any product.
5. The VAE-encoder file for `test_lora_match.py` and `test_guide_encode.py`,
   `localcheck/vae_enc/af_vae_encoder_only.safetensors` (638 MB): cut it from the AvatarForever checkpoint on the pod
   with `scripts/cut_vae_encoder.py` (it keeps the `vae.encoder.*` and `vae.per_channel_statistics.*` tensors and the
   metadata), then scp it back. Checked 2026-12-27: re-cutting the existing file reproduces it exactly; it hasn't been
   run on the full checkpoint since 2026-12-21.
6. ffmpeg with libass (for `caption_prompts.py` and the relay's recordings), `~/.local/bin/ffmpeg`: the static build
   `ffmpeg-n8.1-latest-linux64-gpl-8.1.tar.xz` from https://github.com/BtbN/FFmpeg-Builds/releases (tag `latest`),
   checked against that release's `checksums.sha256`.

Run heavy checks under a memory cap, as the OptiPlex once crashed from running out of memory:
`systemd-run --user --scope -q -p MemoryMax=2500M -p MemorySwapMax=0 ...`.
