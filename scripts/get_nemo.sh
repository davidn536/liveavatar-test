#!/usr/bin/env bash
# Put her game-line brain's files on the pod (2027-01-02, step 2): Mistral Nemo Instruct 2407 (Apache 2.0, ungated, so
# no token: read on the OptiPlex 2027-01-02, revision pinned below) and DPO LoRA v2 (copied here from the Beelink box
# by live_session.sh brain, before this runs). The Hugging Face shards only (24.5 GB; Mistral's own 24.5 GB
# consolidated.safetensors is skipped). Every file is checked: the big ones by their sha256, the small ones by their git
# blob id, all as Hugging Face listed them. Once checked, a marker skips the check on later runs (the files live on the
# /workspace volume, which a stop keeps). Ends with "NEMO DONE" or "NEMO FAILED: <reason>".
set -euo pipefail

W=${WORKSPACE:-/workspace}
DEST=$W/models/nemo-instruct-2407
AD=$W/models/nova_v2_dpo
REPO=mistralai/Mistral-Nemo-Instruct-2407
REV=04d8a90549d23fc6bd7f642064003592df51e9b3
export PATH="$W/bin:$PATH" UV_CACHE_DIR="$W/.cache/uv" UV_PYTHON_INSTALL_DIR="$W/.uv-python"
if [[ $(stat -f -c %T "$W") == fuse* ]]; then     # a network volume: uv's small files go on the container disk
  export UV_CACHE_DIR=/root/af-local/uv-cache UV_PYTHON_INSTALL_DIR=/root/af-local/uv-python
fi
export UV_PYTHON_PREFERENCE=only-managed HF_HOME="$W/.cache/huggingface" HF_HUB_DISABLE_TELEMETRY=1
trap 'echo "NEMO FAILED: see the lines above"' ERR

(cd "$AD" && sha256sum --quiet -c SHA256SUMS.pod) || { echo "NEMO FAILED: the LoRA files don't match their sums"; exit 1; }

if [[ -f $DEST/.checked-$REV ]]; then
  echo "NEMO DONE (already here and checked): $DEST"
  exit 0
fi
need=$((24525497357 / 1000000000 + 3))
free=$(df -B1G --output=avail "$W" | tail -1 | tr -d ' ')
have=$(du -s -B1G "$DEST" 2>/dev/null | cut -f1 || echo 0)
(( free + have >= need )) || { echo "NEMO FAILED: $free GB free on $W, need about $need GB"; exit 1; }

t0=$(date +%s)
mkdir -p "$DEST"
# one --exclude with every pattern: hf download keeps only the last --exclude when it is given twice
uvx --from huggingface_hub==0.36.2 hf download "$REPO" --revision "$REV" --local-dir "$DEST" --quiet \
  --exclude consolidated.safetensors 'original/*' README.md .gitattributes params.json >/dev/null
echo "downloaded in $(( $(date +%s) - t0 )) s; checking"

python3 - "$DEST" <<'PY'
import concurrent.futures, hashlib, sys
from pathlib import Path
d = Path(sys.argv[1])
lfs = {  # sha256, as Hugging Face lists them for revision 04d8a905
    "model-00001-of-00005.safetensors": "37597b50c825674e56ff1b058f0d148b57dcbc1c39727b641a87ffbf247886ec",
    "model-00002-of-00005.safetensors": "cec7e36f1451270477569401d5c06af9df8f12da341ff446322796979a30d88b",
    "model-00003-of-00005.safetensors": "fd68cdd7584ed9bdb5d891cd72fe05abbb50b6ad2860d147786d27a15f764aaa",
    "model-00004-of-00005.safetensors": "02a05716064ca298c767b7accf9aed9153f9e090eff4605b871de005ce7ce3a9",
    "model-00005-of-00005.safetensors": "f41f0dd6989345ad1f29d6ab341cbf965bec0954bd90884913ff4cb1b8cc8402",
    "tekken.json": "eccd1665d2e477697c33cb7f0daa6f6dfefc57a0a6bceb66d4be52952f827516",
}
blobs = {  # git blob ids
    "config.json": "b915fa628e2c2b50a7f208583ed9fccc8020a561",
    "generation_config.json": "1f25da7209c31534ef2e1c30e65d67b9e6fa2101",
    "merges.txt": "f619617c65cf57f7b8830a27be33985b9602d0c9",
    "model.safetensors.index.json": "79fe50f48e72f95e85b1059c699a10762feae6f9",
    "special_tokens_map.json": "451134b2ddc2e78555d1e857518c54b4bdc2e87d",
    "tokenizer.json": "ec5acd742ca3df11b3b7933152376b737565842d",
    "tokenizer_config.json": "15f29a02681ccd10caf0f033de0dd2cfc0ad2982",
    "vocab.json": "1a16106ee5912ae5a9685e15409b2461da2e270e",
}
def sha256(name):
    h = hashlib.sha256()
    with open(d / name, "rb") as f:
        while b := f.read(8 << 20):
            h.update(b)
    return name, h.hexdigest() == lfs[name]
def blob(name):
    data = (d / name).read_bytes()
    return name, hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == blobs[name]
with concurrent.futures.ThreadPoolExecutor(6) as ex:
    res = list(ex.map(sha256, lfs)) + [blob(n) for n in blobs]
bad = [n for n, ok in res if not ok]
if bad:
    sys.exit("NEMO FAILED: wrong contents: " + ", ".join(bad))
print(f"all {len(res)} files match")
PY
touch "$DEST/.checked-$REV"
echo "NEMO DONE $(date -u +%FT%TZ) in $(( $(date +%s) - t0 )) s: $(du -sh "$DEST" | cut -f1) in $DEST"
