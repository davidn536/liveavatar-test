#!/usr/bin/env python3
"""The gaming stream as one phone video (2026-12-30): her face bench's recording on top, the bot's view of the game
below, her voice, and an "AI-generated" label on every frame. A 720x1280 layout, like scripts/game_mockup.py's.

  python3 -I addons/minecraft/stream_video.py runs/live_DATE_TIME runs/minecraft_dryrun_DATE [--out FILE]

Her recording (scripts/live_relay.py) is saved at 25 fps, but it played live slower than that, so its
frame_times.json (frame number and wall time, every 25 frames) says when each frame was on screen. The gaming
show's commentator (--face) kept the bot's view in game/ with wall times (game/frames.jsonl). Each of her frames is
paired with the game picture that was showing at that moment; nothing is re-timed or trimmed. The output follows her
recording: its length, its frames and its audio. Runs in the Beelink box (ffmpeg there); writes stream_phone.mp4 in
her recording's folder unless --out says otherwise.
"""
from __future__ import annotations

import argparse
import bisect
import json
import subprocess
import sys
import tempfile
from pathlib import Path

FPS = 25
W, H, CAM_H, GAP = 720, 1280, 620, 4
CROP_Y = 250          # where the facecam crop starts in her 448x832 picture scaled to 720 wide (as game_mockup.py)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
LABEL = "AI-GENERATED  |  test stream: a bot plays, she commentates"


def wall_times(live: Path) -> list[float]:
    """Wall time of each of her recorded frames, from the samples in frame_times.json (straight lines between them)."""
    st = json.loads((live / "settings.json").read_text())
    n = int(st["frames"])
    pts = [(int(a), float(b)) for a, b in json.loads((live / "frame_times.json").read_text())]
    if len(pts) < 2:   # no samples: spread the frames evenly over the recording's wall time
        t0, t1 = float(st["recorded_from"]), float(st["recorded_to"])
        return [t0 + (t1 - t0) * k / max(1, n) for k in range(n)]
    out, j = [], 0
    for k in range(n):
        while j + 2 < len(pts) and pts[j + 1][0] <= k:
            j += 1
        (k0, t0), (k1, t1) = pts[j], pts[j + 1]
        out.append(t0 + (t1 - t0) * (k - k0) / (k1 - k0))
    return out


def game_frames(game: Path) -> list[tuple[float, Path]]:
    rows = []
    for ln in (game / "game" / "frames.jsonl").read_text().splitlines():
        if ln.strip():
            r = json.loads(ln)
            f = game / "game" / f"{int(r['n']):05d}.jpg"
            if f.is_file():
                rows.append((float(r["t"]), f))
    return sorted(rows)


def plan(times: list[float], frames: list[tuple[float, Path]], delay: float = 0.0) -> list[tuple[Path, int]]:
    """(game picture, how many of her frames it stays for), in order; before the first picture, the first one.
    With a delay, each of her frames shows the game as it was that many seconds earlier, like a streamer's delayed
    game feed: her lines air about 20 s after the moment they're about (2026-12-30), so an undelayed game panel runs
    ahead of what she's saying."""
    ts = [t for t, _ in frames]
    runs: list[tuple[Path, int]] = []
    for t in times:
        f = frames[max(0, bisect.bisect_right(ts, t - delay) - 1)][1]
        if runs and runs[-1][0] == f:
            runs[-1] = (f, runs[-1][1] + 1)
        else:
            runs.append((f, 1))
    return runs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("live", type=Path, help="her face bench's recording (runs/live_DATE_TIME)")
    ap.add_argument("game", type=Path, help="the gaming show's run (runs/minecraft_dryrun_DATE), made with --face")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--game-delay", type=float, default=0.0, metavar="S",
                    help="show the game S seconds behind her, so it matches what she's reacting to (default 0)")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    a = ap.parse_args()
    out = a.out or a.live / "stream_phone.mp4"
    times = wall_times(a.live)
    frames = game_frames(a.game)
    if not times or not frames:
        print("nothing to put together: no recorded frames or no game pictures", file=sys.stderr)
        return 1
    runs = plan(times, frames, a.game_delay)
    overlap = sum(1 for t in times if t - a.game_delay >= frames[0][0])
    with tempfile.TemporaryDirectory() as tmp:
        lst = Path(tmp) / "game.ffconcat"
        body = ["ffconcat version 1.0"]
        for f, c in runs:
            body += [f"file '{f.resolve()}'", f"duration {c / FPS:.4f}"]
        body.append(f"file '{runs[-1][0].resolve()}'")   # the concat demuxer needs the last file once more
        lst.write_text("\n".join(body) + "\n")
        label = Path(tmp) / "label.txt"
        label.write_text(LABEL)
        graph = (f"[0:v]scale={W}:-2,crop={W}:{CAM_H}:0:{CROP_Y},pad={W}:{CAM_H + GAP}:0:0:color=0xff5fa2[cam];"
                 f"[1:v]fps={FPS},scale={W}:-2,setsar=1,pad={W}:{H - CAM_H - GAP}:0:(oh-ih)/2:color=0x1a1024[game];"
                 f"[cam][game]vstack=inputs=2,drawtext=fontfile={FONT}:textfile={label}:x=14:y=14:fontsize=20:"
                 "fontcolor=white:box=1:boxcolor=black@0.5:boxborderw=6[v]")
        cmd = [a.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(a.live / "video.mp4"),
               "-f", "concat", "-safe", "0", "-i", str(lst), "-filter_complex", graph, "-map", "[v]", "-map", "0:a?",
               "-r", str(FPS), "-frames:v", str(len(times)), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)]
        r = subprocess.run(cmd, check=False)
    if r.returncode != 0:
        return r.returncode
    span = times[-1] - times[0]
    print(f"{out}: {len(times) / FPS:.0f} s of her recording ({span:.0f} s live), {len(frames)} game pictures, "
          f"{overlap} of her frames had the game beside them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
