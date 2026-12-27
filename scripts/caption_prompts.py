#!/usr/bin/env python3
"""Make a copy of a run's video with a caption panel beside it, so you can follow along.

The panel shows a clock, which prompt the model was using at each moment (read from the
run's own log, so it shows when the switch really happened, at a chunk boundary), what the
pose guide asks for, and whether the pose add-on was loaded. The video itself is not
covered: the panel sits to the right of it.

Usage:
  python3 -I scripts/caption_prompts.py runs/s7d_schedule [--labels "calm|laugh|calm"]

Writes runs/<run>/video_captioned.mp4. Needs ffmpeg and ffprobe built with libass
(set FFMPEG to the ffmpeg binary; ffprobe is looked for next to it).

Labels: a schedule entry may carry a "label" field (our prompt-schedule patch ignores it);
otherwise --labels gives one per schedule entry, separated by "|"; otherwise the panel
shows the sentences that differ from the first prompt.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
CHUNK_RE = re.compile(r"prompt schedule: chunk (\d+) \(latent frames \d+-\d+, from ([\d.]+) s\) uses prompt (\d+)")

# What each pose_guide.py motion asks for, in seconds (see pose_guide.py: k = ease(3,4) - ease(6,7)).
GUIDE_CUES = {
    "hold": [(0.0, "hold still: hand at collarbone, head steady")],
    "move": [
        (0.0, "hold still"),
        (3.0, "hand going DOWN, head tilts"),
        (4.0, "hand resting low"),
        (6.0, "hand coming BACK UP"),
        (7.0, "hold still"),
    ],
}


def ass_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def ts(seconds: float) -> str:
    cs = max(0, round(seconds * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.replace("\n", " ")) if s.strip()]


def probe_duration(ffprobe: str, video: Path) -> float:
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    return float(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--labels", help='one label per schedule entry, separated by "|"')
    args = ap.parse_args()

    run = args.run_dir.resolve()
    settings = json.loads((run / "settings.json").read_text())
    argv = settings["argv"]
    video = run / "video.mp4"
    ffmpeg = os.environ.get("FFMPEG", "ffmpeg")
    ffprobe = str(Path(ffmpeg).with_name("ffprobe")) if os.sep in ffmpeg else "ffprobe"
    duration = probe_duration(ffprobe, video)

    def arg(name):
        return argv[argv.index(name) + 1] if name in argv else None

    # Prompt segments: from the schedule and the log, or one prompt for the whole clip.
    sched_path = arg("--prompt-schedule")
    segments = []  # (start, end, index, total, scheduled_t, label)
    if sched_path:
        sched_file = ROOT / "inputs" / Path(sched_path).name
        entries = json.loads(sched_file.read_text())
        texts = [e["prompt"] if "prompt" in e else (sched_file.parent / e["prompt_file"]).read_text() for e in entries]
        given = args.labels.split("|") if args.labels else None
        if given and len(given) != len(entries):
            sys.exit(f"--labels has {len(given)} labels for {len(entries)} schedule entries")
        base = set(sentences(texts[0]))
        labels = []
        for i, (e, t) in enumerate(zip(entries, texts)):
            if given:
                labels.append(given[i].strip())
            elif e.get("label"):
                labels.append(e["label"])
            elif i == 0 or t.strip() == texts[0].strip():
                labels.append("base prompt" + (f" ({e['prompt_file']})" if "prompt_file" in e else ""))
            else:
                new = [s for s in sentences(t) if s not in base]
                labels.append(" ".join(new[:3]) or f"prompt {i}")
        # A chunk that was made again (--redo-skips, patch 03) logs its prompt again; the last line per chunk is the
        # try that was kept, and a back-up can log an earlier chunk after a later one, so order by chunk number.
        last = {int(m.group(1)): (float(m.group(2)), int(m.group(3))) for m in CHUNK_RE.finditer((run / "run.log").read_text())}
        chunks = [last[k] for k in sorted(last)]
        if not chunks:
            sys.exit("no 'prompt schedule: chunk' lines in run.log")
        for start, idx in chunks:
            if segments and segments[-1][2] == idx:
                continue
            if segments:
                segments[-1] = (segments[-1][0], start) + segments[-1][2:]
            segments.append((start, duration, idx, len(entries), float(entries[idx]["t"]), labels[idx]))
    else:
        prompt = arg("--prompt") or ""
        first = " ".join(sentences(prompt)[:4])
        segments.append((0.0, duration, 0, 1, 0.0, args.labels or first))

    guide = arg("--reference-video")
    lora = arg("--lora")
    motion = None
    if guide:
        for name in GUIDE_CUES:
            if f"_{name}_" in Path(guide).name:
                motion = name
    addon = "ON" if lora else "off"
    guide_line = f"Pose guide: {Path(guide).name}" if guide else "Pose guide: none"
    strength = arg("--reference-attention-strength")
    if strength:
        guide_line += f" at strength {strength}"

    W, H = 896, 832
    L = 468  # panel left edge (video is 448 wide)
    ass = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Small,DejaVu Sans,15,&H00B0B0B0,&H00B0B0B0,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,{L},20,20,1",
        f"Style: Clock,DejaVu Sans,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,{L},20,60,1",
        f"Style: Head,DejaVu Sans,16,&H0080D0FF,&H0080D0FF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,{L},20,150,1",
        f"Style: Prompt,DejaVu Sans,22,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,{L},20,180,1",
        f"Style: Next,DejaVu Sans,15,&H00B0B0B0,&H00B0B0B0,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,{L},20,470,1",
        f"Style: GHead,DejaVu Sans,16,&H0080FF80,&H0080FF80,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,{L},20,560,1",
        f"Style: Guide,DejaVu Sans,22,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,{L},20,590,1",
        f"Style: Foot,DejaVu Sans,14,&H00909090,&H00909090,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,1,{L},20,20,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    def ev(start, end, style, text):
        ass.append(f"Dialogue: 0,{ts(start)},{ts(end)},{style},,0,0,0,,{ass_escape(text)}")

    ev(0, duration, "Small", f"AI-GENERATED TEST CLIP · {run.name}")
    ev(0, duration, "Foot", f"Pose add-on: {addon}\n{guide_line}\nPrompt switches land on chunk starts (0, 1.00, 2.28, 3.56 s, then every 1.28 s).")
    steps = int(duration * 10) + 1
    for i in range(steps):
        t0, t1 = i / 10, min((i + 1) / 10, duration)
        if t0 < duration:
            ev(t0, t1, "Clock", f"{t0:.1f} s")
    for n, (start, end, idx, total, sched_t, label) in enumerate(segments):
        if total > 1:
            head = f"PROMPT {idx + 1} of {total}: from {start:.2f} s (asked for {sched_t:g} s)"
        else:
            head = "PROMPT (whole clip)"
        ev(start, end, "Head", head)
        ev(start, end, "Prompt", label)
        if n + 1 < len(segments):
            nxt = segments[n + 1]
            ev(start, end, "Next", f"Next switch at {nxt[0]:.2f} s: prompt {nxt[2] + 1}")
    if motion:
        cues = GUIDE_CUES[motion]
        for i, (t0, text) in enumerate(cues):
            t1 = cues[i + 1][0] if i + 1 < len(cues) else duration
            ev(t0, t1, "GHead", "POSE GUIDE ASKS FOR")
            ev(t0, t1, "Guide", text)

    out = run / "video_captioned.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        sub = Path(tmp) / "captions.ass"
        sub.write_text("\n".join(ass) + "\n")
        vf = f"pad={W}:{H}:0:0:color=0x141414,subtitles=filename={sub}:fontsdir={FONT_DIR}"
        subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vf", vf,
             "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)],
            check=True,
        )
    print(f"wrote {out} ({len(segments)} prompt segment(s), guide: {motion or 'none'}, add-on {addon})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
