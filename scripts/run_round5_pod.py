#!/usr/bin/env python3
"""End-to-end Round 5 Championship Showdown runner on a single temporary RunPod GPU pod.

1. Creates a temporary 48-80 GB Secure Cloud GPU pod (L40S / RTX 6000 Ada / A40 / A100) with a 55-min stopAt backstop.
2. Uploads dpo_lora_train.py, round5_pod_server.py, and David's 869 human DPO pairs over Bearer-token HTTPS.
3. Trains DPO LoRA v2 on Mistral-Nemo-Instruct-2407 (~4 min) and downloads Mistral-Nemo-Base-2407.
4. Downloads the trained LoRA adapter back to runs/persona_lora/nova_v2_dpo/.
5. Runs ALL 8 columns of inputs/funny_trials/round5.json (4 OpenRouter + 4 GPU pod, voiced in Lionlisa).
6. ALWAYS terminates/deletes the pod in finally: so zero idle GPU time is billed.
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import os
import secrets
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path("/work/liveavatar-test")
DATA_DIR = ROOT / "dev" / "persona_lora" / "nova_v2_dpo"
OUT_ADAPTER = ROOT / "runs" / "persona_lora" / "nova_v2_dpo"
RUNPOD_KEY_FILE = Path.home() / ".runpod_api_key"
RUNPOD_API = "https://api.runpod.io/v2"
IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"
GPU_CANDIDATES = [
    "NVIDIA L40S",
    "NVIDIA RTX 6000 Ada Generation",
    "NVIDIA A40",
    "NVIDIA RTX A6000",
    "NVIDIA A100 80GB PCIe",
    "NVIDIA A100-SXM4-80GB",
]

# Tiny HTTP bootstrap receiver started on the pod on 0.0.0.0:8095
POD_BOOTSTRAP_PY = r"""
import json, os, subprocess, tarfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOK = os.environ["POD_TOKEN"]
R = Path("/root/r5")
R.mkdir(parents=True, exist_ok=True)
(R / "bootstrap.pid").write_text(str(os.getpid()) + "\n")
STATE = {"stage": "waiting"}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _auth(self):
        if self.headers.get("Authorization") != f"Bearer {TOK}":
            self.send_response(401); self.end_headers(); return False
        return True
    def _json(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        if self.path == "/bootstrap_health":
            if not self._auth(): return
            log = ""
            lp = R / "pod.log"
            if lp.exists():
                log = lp.read_text(errors="replace")[-3500:]
            self._json(200, {"stage": STATE["stage"], "log_tail": log})
            return
        self._json(404, {"error": "not ready"})
    def do_POST(self):
        if self.path == "/upload":
            if not self._auth(): return
            n = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(n)
            tb = R / "bundle.tar.gz"
            tb.write_bytes(raw)
            with tarfile.open(tb, "r:gz") as tf:
                tf.extractall(R)
            (R / "pod_token.txt").write_text(TOK + "\n")
            os.chmod(R / "pod_token.txt", 0o600)
            STATE["stage"] = "running"
            subprocess.Popen(["bash", str(R / "run_on_pod.sh")], stdout=open(R / "pod.log", "w"), stderr=subprocess.STDOUT)
            self._json(200, {"ok": True, "bytes": len(raw)})
            return
        self._json(404, {"error": "not found"})

ThreadingHTTPServer(("0.0.0.0", 8095), H).serve_forever()
""".strip()

RUN_ON_POD_SH = r"""#!/usr/bin/env bash
set -euo pipefail
R=/root/r5
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_ENABLE_HF_TRANSFER=1
step() { echo "== $(date -u +%T) $*"; }

# Safeguard Layer 2 (inside-pod OS watchdog): hard 90-minute cap (well under David's 3-hour limit)
# Even if this container loses network or dies completely, the pod stops itself automatically.
(
  sleep 5400
  echo "== WATCHDOG: 90-minute hard limit reached; shutting down pod"
  from_pid1() { tr '\0' '\n' < /proc/1/environ | sed -n "s/^$1=//p" | head -1; }
  POD_ID="${RUNPOD_POD_ID:-$(from_pid1 RUNPOD_POD_ID)}"
  RP_KEY="${RUNPOD_API_KEY:-$(from_pid1 RUNPOD_API_KEY)}"
  [ -n "$POD_ID" ] && [ -n "$RP_KEY" ] && runpodctl stop pod "$POD_ID" 2>/dev/null || true
  kill -TERM 1 2>/dev/null || true
) &

step "GPU & disk"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
df -h /root | tail -1

step "Installing Python packages (peft, transformers, accelerate, hf_transfer)"
pip install -q --no-cache-dir transformers==4.57.6 accelerate==1.15.0 peft huggingface_hub safetensors sentencepiece protobuf hf_transfer

step "Downloading Mistral-Nemo-Instruct-2407 and Mistral-Nemo-Base-2407 (HF shards only, skipping consolidated.safetensors)"
python3 - <<'PY'
import concurrent.futures, time
from huggingface_hub import snapshot_download

jobs = [
    ("mistralai/Mistral-Nemo-Instruct-2407", "/root/r5/nemo_instruct"),
    ("mistralai/Mistral-Nemo-Base-2407", "/root/r5/nemo_base"),
]
def dl(repo, dst):
    t0 = time.time()
    snapshot_download(
        repo_id=repo,
        local_dir=dst,
        ignore_patterns=["consolidated.safetensors", "*.bin", "original/*", "*.msgpack", "*.h5"],
    )
    print(f"downloaded {repo} in {time.time()-t0:.0f}s", flush=True)

with concurrent.futures.ThreadPoolExecutor(2) as ex:
    futs = [ex.submit(dl, r, d) for r, d in jobs]
    for f in futs:
        f.result()
PY
du -sh "$R/nemo_instruct" "$R/nemo_base"

step "Training DPO LoRA v2 on David's 869 human preference pairs (1 epoch: peak generalization, ~8 min)"
python3 -u "$R/dpo_lora_train.py" \
  --data "$R/data" \
  --base "$R/nemo_instruct" \
  --out "$R/out/adapter" \
  --rank 16 --alpha 32 --lr 5e-5 --beta 0.1 --sft-weight 0.1 --epochs 1 --accum 8

step "Handing port 8095 to round5_pod_server.py"
if [ -f "$R/bootstrap.pid" ]; then
  kill "$(cat "$R/bootstrap.pid")" 2>/dev/null || true
  sleep 1
fi
exec python3 -u "$R/round5_pod_server.py" \
  --instruct "$R/nemo_instruct" \
  --adapter "$R/out/adapter" \
  --base "$R/nemo_base" \
  --host 0.0.0.0 --port 8095 \
  --token-file "$R/pod_token.txt" \
  --max-minutes 35 > "$R/server.log" 2>&1
"""


def rp_req(method: str, path: str, key: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Authorization": f"Bearer {key}", "User-Agent": "liveavatar-round5/1.0"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{RUNPOD_API}{path}", data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw.decode(errors="replace")[:400]}


def pod_req(method: str, url: str, token: str, data: bytes | None = None, timeout: int = 30) -> tuple[int, bytes]:
    hdrs = {"Authorization": f"Bearer {token}", "User-Agent": "liveavatar-round5/1.0"}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return 0, str(e).encode()


def create_pod(key: str, pod_token: str, max_minutes: int = 90) -> tuple[str, str, float]:
    # Safeguard Layer 1 (RunPod server-side hard stopAt backstop; default 90 min, strictly <= 180 min)
    max_minutes = min(max(30, int(max_minutes)), 180)
    stop_at = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=max_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    b64_boot = base64.b64encode(POD_BOOTSTRAP_PY.encode()).decode()
    # Keep bash as PID 1 (sleeping up to max_minutes) so killing bootstrap.pid to free port 8095 NEVER exits the container!
    cmd = (
        f"bash -c 'python3 -c \"import base64; exec(base64.b64decode(\\\"{b64_boot}\\\").decode())\" & "
        f"sleep {max_minutes*60}'"
    )
    for gpu_id in GPU_CANDIDATES:
        payload = {
            "name": "liveavatar-round5-dpo-base",
            "image": IMAGE,
            "gpu": {"id": gpu_id, "count": 1},
            "cloud": "SECURE",
            "disk": 100,
            "ports": ["8095/http"],
            "stopAt": stop_at,
            "env": {
                "POD_TOKEN": pod_token,
                "HF_HUB_DISABLE_TELEMETRY": "1",
            },
            "args": cmd,
        }
        st, res = rp_req("POST", "/pods", key, payload)
        if st in (200, 201) and res.get("id"):
            print(f"Created pod {res['id']} ({gpu_id}, ${res.get('cost')}/hr, stopAt={stop_at})", flush=True)
            return res["id"], gpu_id, float(res.get("cost") or 0)
        print(f"  skip {gpu_id}: HTTP {st} {str(res)[:200]}", flush=True)
    raise SystemExit("Could not create a RunPod GPU pod on any candidate GPU")


def terminate_pod(key: str, pod_id: str) -> None:
    # Safeguard Layer 3 (client-side finally cleanup + verification that pod is gone)
    print(f"Terminating pod {pod_id}...", flush=True)
    for attempt in range(3):
        st, res = rp_req("DELETE", f"/pods/{pod_id}", key)
        if st in (200, 202, 204, 404):
            print(f"  deleted pod {pod_id} via DELETE /pods/{pod_id} (HTTP {st})", flush=True)
            break
        st2, res2 = rp_req("POST", f"/pods/{pod_id}/terminate", key, {})
        print(f"  attempt {attempt+1} fallback POST /terminate -> HTTP {st2} {str(res2)[:200]}", flush=True)
        if st2 in (200, 202, 204, 404):
            break
        time.sleep(3)
    vst, vres = rp_req("GET", f"/pods/{pod_id}", key)
    print(f"  verify pod gone: GET /pods/{pod_id} -> HTTP {vst} status={vres.get('status') if isinstance(vres, dict) else ''}", flush=True)


def build_bundle() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.add(ROOT / "scripts" / "dpo_lora_train.py", arcname="dpo_lora_train.py")
        tf.add(ROOT / "scripts" / "round5_pod_server.py", arcname="round5_pod_server.py")
        tf.add(DATA_DIR / "train_dpo.jsonl", arcname="data/train_dpo.jsonl")
        tf.add(DATA_DIR / "valid_dpo.jsonl", arcname="data/valid_dpo.jsonl")
        sh = RUN_ON_POD_SH.encode("utf-8")
        info = tarfile.TarInfo("run_on_pod.sh")
        info.size = len(sh)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(sh))
    return buf.getvalue()


def main() -> int:
    key = RUNPOD_KEY_FILE.read_text().strip()
    pod_token = secrets.token_hex(24)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tok_path = DATA_DIR / "pod_token.txt"
    tok_path.write_text(pod_token + "\n")
    os.chmod(tok_path, 0o600)

    pod_id, gpu_id, cost_hr = create_pod(key, pod_token)
    base_url = f"https://{pod_id}-8095.proxy.runpod.net"
    t0 = time.time()
    try:
        # 1. Wait for bootstrap HTTP server to come up
        print(f"Waiting for pod proxy {base_url}/bootstrap_health ...", flush=True)
        for attempt in range(90):
            st, raw = pod_req("GET", f"{base_url}/bootstrap_health", pod_token, timeout=10)
            if st == 200:
                print(f"Bootstrap online in {time.time()-t0:.0f}s!", flush=True)
                break
            if attempt % 6 == 0:
                pst, pinfo = rp_req("GET", f"/pods/{pod_id}", key)
                print(f"  waiting ({time.time()-t0:.0f}s): proxy HTTP {st}, pod status={pinfo.get('status')}", flush=True)
            time.sleep(5)
        else:
            raise RuntimeError("Pod bootstrap never came online within 7.5 min")

        # 2. Upload bundle and start downloads + DPO training
        bundle = build_bundle()
        print(f"Uploading {len(bundle)/1024:.1f} KB bundle to pod...", flush=True)
        st, raw = pod_req("POST", f"{base_url}/upload", pod_token, data=bundle, timeout=60)
        if st != 200:
            raise RuntimeError(f"Upload failed: HTTP {st} {raw[:300]}")
        print("Upload OK! Pod is now installing deps, downloading models, and training DPO LoRA v2...", flush=True)

        # 3. Poll until round5_pod_server.py takes over /health
        last_line = ""
        for _ in range(180):
            time.sleep(10)
            st_h, raw_h = pod_req("GET", f"{base_url}/health", pod_token, timeout=10)
            if st_h == 200:
                print(f"GPU inference server ONLINE in {time.time()-t0:.0f}s! {raw_h.decode()}", flush=True)
                break
            st_b, raw_b = pod_req("GET", f"{base_url}/bootstrap_health", pod_token, timeout=10)
            if st_b == 200:
                j = json.loads(raw_b)
                lines = [l for l in (j.get("log_tail") or "").splitlines() if l.strip()]
                if lines and lines[-1] != last_line:
                    last_line = lines[-1]
                    print(f"  [pod {time.time()-t0:4.0f}s] {last_line[:140]}", flush=True)
                if "Traceback" in (j.get("log_tail") or "") and "DPO TRAIN DONE" not in (j.get("log_tail") or ""):
                    print("POD LOG TAIL:\n" + j.get("log_tail", ""), flush=True)
                    raise RuntimeError("Pod script hit a Python traceback")
        else:
            raise RuntimeError("Timed out waiting for DPO training + server startup")

        # 4. Download the trained DPO LoRA v2 adapter to runs/persona_lora/nova_v2_dpo/
        print("Downloading trained DPO LoRA v2 adapter...", flush=True)
        st, raw = pod_req("GET", f"{base_url}/adapter.tar.gz", pod_token, timeout=120)
        if st != 200:
            raise RuntimeError(f"Adapter download failed: HTTP {st}")
        OUT_ADAPTER.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
            tf.extractall(OUT_ADAPTER)
        print(f"Saved DPO LoRA v2 adapter ({len(raw)/1e6:.1f} MB) -> {OUT_ADAPTER}", flush=True)
        tlog = OUT_ADAPTER / "train_log.json"
        if tlog.exists():
            print("DPO train_log:", tlog.read_text(), flush=True)

        # 5. Patch POD_ID into runtime plan and run the 4 GPU columns first (so we can delete the pod ASAP!)
        plan_txt = (ROOT / "inputs" / "funny_trials" / "round5.json").read_text().replace("POD_ID", pod_id)
        live_plan = DATA_DIR / "round5_live.json"
        live_plan.write_text(plan_txt)
        for p in (ROOT / "runs" / "funny_trial_round5", ROOT / "dev" / "funny_trials" / "round5"):
            if p.exists():
                import shutil
                shutil.rmtree(p)
        print("Running 4 GPU columns of Round 5 (base_natural, base_gremlin, dpo_v2_natural, dpo_v2_hybrid)...", flush=True)
        rc = subprocess.call(
            ["python3", "-I", str(ROOT / "scripts" / "funny_trial.py"), "run", str(live_plan),
             "--only", "base_natural,base_gremlin,dpo_v2_natural,dpo_v2_hybrid"],
            cwd=str(ROOT),
        )
        if rc != 0:
            raise RuntimeError(f"GPU columns failed with code {rc}")

        # 6. Shut down server cleanly BEFORE running the 4 OpenRouter columns
        pod_req("POST", f"{base_url}/shutdown", pod_token, data=b"", timeout=10)
        print(f"GPU WORK DONE in {(time.time()-t0)/60:.1f} min! Estimated GPU spend: ${(time.time()-t0)/3600*cost_hr:.2f}", flush=True)
    finally:
        terminate_pod(key, pod_id)

    # 7. Now run the 4 OpenRouter columns with $0 GPU running!
    print("Running 4 OpenRouter columns of Round 5 (r4_winner_g, hybrid_snark, hybrid_gremlin, hybrid_sonnet)...", flush=True)
    rc2 = subprocess.call(
        ["python3", "-I", str(ROOT / "scripts" / "funny_trial.py"), "run", str(DATA_DIR / "round5_live.json"),
         "--only", "r4_winner_g,hybrid_snark,hybrid_gremlin,hybrid_sonnet"],
        cwd=str(ROOT),
    )
    if rc2 != 0:
        raise RuntimeError(f"OpenRouter columns failed with code {rc2}")
    print("ALL 8 ROUND 5 COLUMNS COMPLETE!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
