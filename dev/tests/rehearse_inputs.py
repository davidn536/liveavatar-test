"""Load the real Session 7 inputs through the patched code on the CPU (no weights): guide videos at half size,
the prompt schedule file, and the frame counts run_af.sh will ask for."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "avatarforever"))
import torch
from inference import load_prompt_schedule
from ltx_pipelines.a2vid_distilled import _validate_prompt_schedule
from ltx_pipelines.utils.media_io import load_video_conditioning

L = Path(__file__).resolve().parents[2] / "inputs"
sched = _validate_prompt_schedule(load_prompt_schedule(L / "sched_low2_laugh.json"))
print("schedule:", [(t, text[:60] + "...") for t, text in sched])
for name, frames in [("low2_hold_10s.mp4", 225), ("low2_move_10s.mp4", 225), ("low2_hold_40s.mp4", 1001)]:
    x = load_video_conditioning(str(L / "guides" / name), height=832 // 2, width=448 // 2, frame_cap=frames,
                                dtype=torch.float32, device=torch.device("cpu"))
    ok = tuple(x.shape) == (1, 3, frames, 416, 224) and (frames - 1) % 8 == 0
    print(f"{name}: {tuple(x.shape)}, range {x.min().item():.2f}..{x.max().item():.2f}, {'OK' if ok else 'BAD'}")
