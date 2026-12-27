# Checks David's Hugging Face token file without ever printing the token: the file's permissions, the account
# it belongs to, and whether it can read the gated Gemma repo that AvatarForever needs.
#   localcheck/venv/bin/python -I scripts/check_hf_token.py [~/.hf_token]
import stat
import sys
import tempfile
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download

REPO = "google/gemma-3-12b-it-qat-q4_0-unquantized"
path = Path(sys.argv[1] if len(sys.argv) > 1 else "~/.hf_token").expanduser()
if not path.is_file():
    sys.exit(f"no file at {path}")
mode = stat.S_IMODE(path.stat().st_mode)
print(f"file: {path}  permissions: {oct(mode)}", "(private, OK)" if mode & 0o077 == 0 else "(TOO OPEN: run chmod 600)")
token = "".join(path.read_text().split())
if not token.startswith("hf_"):
    sys.exit("the file doesn't look like a Hugging Face token (those start with hf_)")
try:
    who = HfApi(token=token).whoami()
except Exception as e:  # the message names the URL and status, never the token
    sys.exit(f"Hugging Face rejected the token ({type(e).__name__})")
role = ((who.get("auth") or {}).get("accessToken") or {}).get("role")
print(f"account: {who.get('name')}  token type: {role}")
try:
    with tempfile.TemporaryDirectory() as tmp:
        hf_hub_download(REPO, "config.json", token=token, local_dir=tmp)
    print("Gemma access: GRANTED")
except Exception as e:
    print(f"Gemma access: NOT YET ({type(e).__name__}): accept the license on its page, or wait for approval")
