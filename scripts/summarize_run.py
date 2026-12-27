#!/usr/bin/env python3
"""Summarize one run folder: timings, real-time factor, peak VRAM, the output video, log checks.

usage: python -I summarize_run.py <run_dir>   (reads run.log, vram.csv, settings.json)
writes <run_dir>/summary.json and prints a one-screen summary.

"Load" is the time from start until the log says the LoRA is merged (model load).
"Gen" is the rest: prompt and audio encoding, generation and decoding.
RTF = seconds of work per second of video (1.0 = as fast as real time). This is the
single-GPU offline figure; it does not predict live multi-GPU speed.
RTF divides by the length Live Avatar actually generated: int(audio_s * fps / 48) + 1 clips of
48 frames (audio_encoder.get_audio_embed_bucket_fps; at 25 fps that is audio_s * 30 / 57.6),
capped by --num_clip, minus 3 frames dropped from the first clip unless --enable_online_decode
(causal_s2v_pipeline.py:1169). fps is the video's own frame rate (sample_fps, normally 25).
The saved mp4 is trimmed to the audio length by ffmpeg -shortest, so it can be shorter still.
LoRA check: "LoRA merged successfully." prints even if nothing loaded, so the real check is the
"N parameters are loaded ... M parameters are unexpected." line: N must be > 0.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

d = Path(sys.argv[1])
s = json.loads((d / "settings.json").read_text())
log = (d / "run.log").read_text(errors="replace").splitlines()


def stamp(line):
    m = re.match(r"\[(\d+)\] ", line)
    return int(m.group(1)) if m else None


lora_t = next((stamp(l) for l in log if "LoRA merged successfully" in l), None)
lora_counts = next(((int(m.group(1)), int(m.group(2))) for l in log for m in
                    [re.search(r"(\d+) parameters are loaded from .*?(\d+) parameters are unexpected", l)] if m),
                   None)
lora_loaded = bool(lora_counts and lora_counts[0] > 0)
compile_line = next((l.split("] ", 1)[-1] for l in log if "COMPILE:" in l), None)
problems = [l.split("] ", 1)[-1][:300] for l in log
            if re.search(r"traceback|error|failed|out of memory|nccl warn|killed", l, re.I)][:15]

vram_mib = []
for row in (d / "vram.csv").read_text().splitlines():
    parts = [p.strip() for p in row.split(",")]
    if len(parts) >= 2:
        try:
            vram_mib.append(float(parts[1]))
        except ValueError:
            pass

def probe(path):
    return json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True).stdout or "{}")


audio_s = float(probe(s["audio"]).get("format", {}).get("duration") or 0)

videos = sorted(d.glob("*.mp4"), key=lambda p: p.stat().st_mtime)
if (d / "video.mp4").exists():
    videos = [p for p in videos if p.name != "video.mp4"] + [d / "video.mp4"]
video = None
if videos:
    v = videos[-1]
    probe_v = probe(v)
    streams = probe_v.get("streams", [])
    vs = next((x for x in streams if x.get("codec_type") == "video"), {})
    video = {
        "file": v.name,
        "duration_s": round(float(probe_v.get("format", {}).get("duration") or 0), 2),
        "width": vs.get("width"), "height": vs.get("height"),
        "fps": vs.get("r_frame_rate"), "frames": vs.get("nb_frames"),
        "has_audio": any(x.get("codec_type") == "audio" for x in streams),
        "all_mp4s": [p.name for p in videos],
    }

fps = 25.0
if video and video["fps"] and "/" in video["fps"]:
    num, den = video["fps"].split("/")
    fps = float(num) / float(den) if float(den) else fps
clips = min(s["num_clip"], int(audio_s * fps / 48) + 1) if audio_s else None
dropped = 0 if "--enable_online_decode" in s.get("argv", []) else 3
generated_s = round((clips * 48 - dropped) / fps, 2) if clips else None

total = s["t_end"] - s["t_start"]
load = (lora_t - s["t_start"]) if lora_t else None
gen = (s["t_end"] - lora_t) if lora_t else None
vlen = generated_s if video else None
summary = {
    "run": s["run"], "rc": s["rc"], "lora_merged_line": lora_t is not None,
    "lora_params_loaded": lora_counts[0] if lora_counts else None,
    "lora_params_unexpected": lora_counts[1] if lora_counts else None,
    "lora_loaded": lora_loaded, "compile_line": compile_line,
    "audio_s": round(audio_s, 2), "fps": fps, "clips": clips, "generated_s": generated_s,
    "total_s": total, "load_s": load, "gen_s": gen,
    "rtf_gen": round(gen / vlen, 2) if gen and vlen else None,
    "rtf_total": round(total / vlen, 2) if vlen else None,
    "peak_vram_gib": round(max(vram_mib) / 1024, 1) if vram_mib else None,
    "video": video, "problem_lines": problems,
}
(d / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

ok = s["rc"] == 0 and video is not None and lora_loaded
warn = problems or (lora_counts and lora_counts[1] > 0)
status = ("OK" if not warn else "OK BUT CHECK THE LINES BELOW") if ok else "PROBLEM"
print(f"\n==== {s['run']}: {status} (exit code {s['rc']})")
lora_txt = (f"{lora_counts[0]} params loaded, {lora_counts[1]} unexpected" if lora_counts
            else "load line NOT FOUND (LoRA may not have loaded: expect distorted video)")
print(f"LoRA: {lora_txt}   {compile_line or 'COMPILE line not found'}")
if video:
    print(f"video: {video['file']}  {video['duration_s']} s  {video['width']}x{video['height']}  "
          f"fps {video['fps']}  audio {'yes' if video['has_audio'] else 'NO'}")
else:
    print("video: none found")
print(f"generated: {clips} clips = {generated_s} s of video at {fps:g} fps for {audio_s:.2f} s of audio")
print(f"time: total {total} s, load {load} s, gen {gen} s   "
      f"RTF gen {summary['rtf_gen']}, total {summary['rtf_total']}   peak VRAM {summary['peak_vram_gib']} GiB")
for p in problems:
    print(f"  log: {p}")
