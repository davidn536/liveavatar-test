#!/usr/bin/env python3
"""Quick (~4 min, ~$0.08) RunPod pod just to run the 2 Mistral-Nemo-Base-2407 ('Reddit bot') columns of Round 5.

Reuses the exact 3-layer RunPod auto-shutdown safeguards and merges cleanly into existing Round 5 full.json/blind.json
via funny_trial.py --only base_natural,base_gremlin (preserving all existing letters and other 6 columns).
"""
from __future__ import annotations

import io
import json
import os
import secrets
import subprocess
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, "/work/liveavatar-test/scripts")
import run_round5_pod as R  # noqa: E402

RUN_BASE_SH = r"""#!/usr/bin/env bash
set -euo pipefail
R=/root/r5
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_ENABLE_HF_TRANSFER=1
step() { echo "== $(date -u +%T) $*"; }

(
  sleep 2400
  echo "== WATCHDOG: 40-minute hard limit reached; shutting down pod"
  from_pid1() { tr '\0' '\n' < /proc/1/environ | sed -n "s/^$1=//p" | head -1; }
  POD_ID="${RUNPOD_POD_ID:-$(from_pid1 RUNPOD_POD_ID)}"
  RP_KEY="${RUNPOD_API_KEY:-$(from_pid1 RUNPOD_API_KEY)}"
  [ -n "$POD_ID" ] && [ -n "$RP_KEY" ] && runpodctl stop pod "$POD_ID" 2>/dev/null || true
  kill -TERM 1 2>/dev/null || true
) &

step "GPU & disk"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader

step "Installing deps"
pip install -q --no-cache-dir transformers==4.57.6 accelerate==1.15.0 peft huggingface_hub safetensors sentencepiece protobuf hf_transfer

step "Downloading Mistral-Nemo-Base-2407 (HF shards only)"
python3 - <<'PY'
import time
from huggingface_hub import snapshot_download
t0 = time.time()
snapshot_download(
    repo_id="mistralai/Mistral-Nemo-Base-2407",
    local_dir="/root/r5/nemo_base",
    ignore_patterns=["consolidated.safetensors", "*.bin", "original/*", "*.msgpack", "*.h5"],
)
print(f"downloaded base in {time.time()-t0:.0f}s", flush=True)
PY

step "Starting round5_pod_server.py (preloading base model)"
if [ -f "$R/bootstrap.pid" ]; then
  kill "$(cat "$R/bootstrap.pid")" 2>/dev/null || true
  sleep 1
fi
exec python3 -u "$R/round5_pod_server.py" \
  --base "$R/nemo_base" --preload base \
  --host 0.0.0.0 --port 8095 \
  --token-file "$R/pod_token.txt" \
  --max-minutes 25 > "$R/server.log" 2>&1
"""


def build_base_bundle() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.add(R.ROOT / "scripts" / "round5_pod_server.py", arcname="round5_pod_server.py")
        sh = RUN_BASE_SH.encode("utf-8")
        info = tarfile.TarInfo("run_on_pod.sh")
        info.size = len(sh)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(sh))
    return buf.getvalue()


def main() -> int:
    key = R.RUNPOD_KEY_FILE.read_text().strip()
    pod_token = secrets.token_hex(24)
    tok_path = R.DATA_DIR / "pod_token.txt"
    tok_path.write_text(pod_token + "\n")
    os.chmod(tok_path, 0o600)

    pod_id, gpu_id, cost_hr = R.create_pod(key, pod_token, max_minutes=45)
    base_url = f"https://{pod_id}-8095.proxy.runpod.net"
    t0 = time.time()
    try:
        for attempt in range(90):
            st, _ = R.pod_req("GET", f"{base_url}/bootstrap_health", pod_token, timeout=10)
            if st == 200:
                print(f"Bootstrap online in {time.time()-t0:.0f}s!", flush=True)
                break
            time.sleep(5)
        else:
            raise RuntimeError("Bootstrap never came online")

        bundle = build_base_bundle()
        st, raw = R.pod_req("POST", f"{base_url}/upload", pod_token, data=bundle, timeout=60)
        if st != 200:
            raise RuntimeError(f"Upload failed: HTTP {st} {raw[:300]}")
        print("Uploaded base-only bundle! Downloading & preloading Mistral-Nemo-Base-2407...", flush=True)

        last_line = ""
        for _ in range(90):
            time.sleep(8)
            st_h, raw_h = R.pod_req("GET", f"{base_url}/health", pod_token, timeout=10)
            if st_h == 200:
                print(f"Base server ONLINE & preloaded in {time.time()-t0:.0f}s! {raw_h.decode()}", flush=True)
                break
            st_b, raw_b = R.pod_req("GET", f"{base_url}/bootstrap_health", pod_token, timeout=10)
            if st_b == 200:
                j = json.loads(raw_b)
                lines = [l for l in (j.get("log_tail") or "").splitlines() if l.strip()]
                if lines and lines[-1] != last_line:
                    last_line = lines[-1]
                    print(f"  [pod {time.time()-t0:4.0f}s] {last_line[:140]}", flush=True)
        else:
            raise RuntimeError("Timed out waiting for base server")

        plan_txt = (R.ROOT / "inputs" / "funny_trials" / "round5.json").read_text().replace("POD_ID", pod_id)
        live_plan = R.DATA_DIR / "round5_live.json"
        live_plan.write_text(plan_txt)
        print("Running base_natural & base_gremlin (32 voiced lines)...", flush=True)
        rc = subprocess.call(
            ["python3", "-I", str(R.ROOT / "scripts" / "funny_trial.py"), "run", str(live_plan),
             "--only", "base_natural,base_gremlin"],
            cwd=str(R.ROOT),
        )
        if rc != 0:
            raise RuntimeError(f"base columns failed with code {rc}")
        R.pod_req("POST", f"{base_url}/shutdown", pod_token, data=b"", timeout=10)
        print(f"BASE MODEL COLUMNS COMPLETE in {(time.time()-t0)/60:.1f} min! Est GPU: ${(time.time()-t0)/3600*cost_hr:.2f}", flush=True)
        return 0
    finally:
        R.terminate_pod(key, pod_id)


if __name__ == "__main__":
    raise SystemExit(main())
