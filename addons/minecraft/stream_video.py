#!/usr/bin/env python3
"""The gaming stream as one phone video (2026-12-30): her face bench's recording on top, the bot's view of the game
below, her voice, and an "AI-generated" label on every frame. A 720x1280 layout, like scripts/game_mockup.py's.

  python3 -I addons/minecraft/stream_video.py runs/live_DATE_TIME runs/minecraft_dryrun_DATE [--out FILE]
      [--game-delay S] [--camera runs/camera_DATE]

Her recording (scripts/live_relay.py) is saved at 25 fps, but it played live slower than that, so its
frame_times.json (frame number and wall time, every 25 frames) says when each frame was on screen. The gaming
show's commentator (--face) kept the bot's view in game/ with wall times (game/frames.jsonl). Each of her frames is
paired with the game picture that was showing at that moment; nothing is re-timed or trimmed. The output follows her
recording: its length, its frames and its audio. Runs in the Beelink box (ffmpeg there); writes stream_phone.mp4 in
her recording's folder unless --out says otherwise.

--camera (since 2026-12-30): the game panel comes from the game camera's recording instead (the real Minecraft client
spectating the bot, 30 fps, camera_record.py: seg_NNN.mkv pieces and their start times in segments.jsonl). The
16:9 picture is scaled to the panel's height and its middle kept, like a phone layout of a game stream.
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
CAM_FPS = 30          # the game camera's recording (wf-recorder -r 30, a constant rate)
W, H, CAM_H, GAP = 720, 1280, 620, 4
GAME_H = H - CAM_H - GAP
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


def camera_segments(d: Path) -> list[tuple[float, Path]]:
    """The game camera's recorded pieces with their start (wall time), in order (camera_record.py's segments.jsonl)."""
    rows = []
    for ln in (d / "segments.jsonl").read_text().splitlines():
        if ln.strip():
            r = json.loads(ln)
            f = d / str(r.get("file", ""))
            if "t0" in r and f.is_file() and f.stat().st_size > 0 and f.parent == d:
                rows.append((float(r["t0"]), f))
    return sorted(rows)


def camera_plan(times: list[float], segs: list[tuple[float, Path]], delay: float = 0.0) -> list[tuple[int, int]]:
    """(piece, frame) of the camera recording for each of her frames: the frame that was on the camera's screen
    `delay` seconds before hers. Before the first piece, its first frame; past a piece's end, the reader holds its last
    frame until the next piece starts. Never goes backwards, since her frames' times only go forwards."""
    t0s = [t for t, _ in segs]
    out = []
    for t in times:
        g = t - delay
        i = bisect.bisect_right(t0s, g) - 1
        # (the small allowance keeps float rounding, e.g. 0.1 s * 30 = 2.9999, from landing one frame early)
        out.append((0, 0) if i < 0 else (i, max(0, int((g - t0s[i]) * CAM_FPS + 1e-4))))
    return out


class CameraFrames:
    """The camera recording's frames in order, decoded by ffmpeg to the game panel's size (yuv420p, the middle kept)."""

    def __init__(self, segs: list[tuple[float, Path]], ffmpeg: str):
        self.segs, self.ff = segs, ffmpeg
        self.size = W * GAME_H * 3 // 2
        self.piece, self.k, self.proc, self.eof = -1, -1, None, False
        self.frame = bytes([16]) * (W * GAME_H) + bytes([128]) * (W * GAME_H // 2)   # black until the first frame

    def _open(self, i: int):
        self.close()
        self.proc = subprocess.Popen(
            [self.ff, "-hide_banner", "-loglevel", "error", "-threads", "1", "-i", str(self.segs[i][1]),
             "-vf", f"fps={CAM_FPS},scale=-2:{GAME_H},crop={W}:{GAME_H}", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.piece, self.k, self.eof = i, -1, False

    def get(self, i: int, k: int) -> bytes:
        if i != self.piece:
            self._open(i)
        while self.k < k and not self.eof:
            buf = self.proc.stdout.read(self.size)
            if len(buf) < self.size:
                self.eof = True
                break
            self.frame, self.k = buf, self.k + 1
        return self.frame

    def close(self):
        if self.proc is not None:
            self.proc.stdout.close()
            self.proc.kill()
            self.proc.wait()
            self.proc = None


def camera_video(a, times: list[float], out: Path) -> int:
    segs = camera_segments(a.camera)
    if not segs:
        print(f"no recorded pieces in {a.camera}", file=sys.stderr)
        return 1
    pick = camera_plan(times, segs, a.game_delay)
    with tempfile.TemporaryDirectory() as tmp:
        label = Path(tmp) / "label.txt"
        label.write_text(LABEL)
        # --vaapi: the GPU's H.264 encoder does the encoding (the CPU only decodes and stacks): on 2026-12-30 the
        # libx264 build took the Beelink to 82-86 C even on 4 threads
        up = ",format=nv12,hwupload" if a.vaapi else ""
        graph = (f"[0:v]scale={W}:-2,crop={W}:{CAM_H}:0:{CROP_Y},pad={W}:{CAM_H + GAP}:0:0:color=0xff5fa2[cam];"
                 f"[1:v]setsar=1[game];"
                 f"[cam][game]vstack=inputs=2,drawtext=fontfile={FONT}:textfile={label}:x=14:y=14:fontsize=20:"
                 f"fontcolor=white:box=1:boxcolor=black@0.5:boxborderw=6{up}[v]")
        enc_v = (["-c:v", "h264_vaapi", "-qp", "24"] if a.vaapi else
                 ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-threads", str(a.threads), "-pix_fmt", "yuv420p"])
        cmd = [a.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
        if a.vaapi:
            cmd += ["-vaapi_device", a.vaapi]
        cmd += ["-threads", "1", "-i", str(a.live / "video.mp4"),
                "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{W}x{GAME_H}", "-r", str(FPS), "-i", "-",
                "-filter_complex_threads", "1", "-filter_complex", graph, "-map", "[v]", "-map", "0:a?", "-r", str(FPS),
                "-frames:v", str(len(times)), *enc_v, "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)]
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        cams = CameraFrames(segs, a.ffmpeg)
        try:
            for i, k in pick:
                enc.stdin.write(cams.get(i, k))
            enc.stdin.close()
        except BrokenPipeError:
            pass
        finally:
            cams.close()
        code = enc.wait()
    if code != 0:
        return code
    inside = sum(1 for t in times if t - a.game_delay >= segs[0][0])
    print(f"{out}: {len(times) / FPS:.0f} s of her recording ({times[-1] - times[0]:.0f} s live), the game camera's "
          f"recording in {len(segs)} piece(s), {inside} of her frames had the game beside them")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("live", type=Path, help="her face bench's recording (runs/live_DATE_TIME)")
    ap.add_argument("game", type=Path, help="the gaming show's run (runs/minecraft_dryrun_DATE), made with --face")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--game-delay", type=float, default=0.0, metavar="S",
                    help="show the game S seconds behind her, so it matches what she's reacting to (default 0)")
    ap.add_argument("--camera", type=Path, metavar="DIR",
                    help="the game camera's recording (runs/camera_DATE) for the game panel, in place of the run's "
                         "pictures")
    ap.add_argument("--threads", type=int, default=2,
                    help="encoder threads (default 2: on 2026-12-30 four threads took the Beelink to 82 C)")
    ap.add_argument("--vaapi", metavar="DEVICE",
                    help="with --camera: encode on the GPU (e.g. /dev/dri/renderD128, the Beelink's Radeon)")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    a = ap.parse_args()
    out = a.out or a.live / "stream_phone.mp4"
    times = wall_times(a.live)
    if a.camera:
        return camera_video(a, times, out) if times else 1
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
               "-threads", str(a.threads), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
               str(out)]
        r = subprocess.run(cmd, check=False)
    if r.returncode != 0:
        return r.returncode
    span = times[-1] - times[0]
    print(f"{out}: {len(times) / FPS:.0f} s of her recording ({span:.0f} s live), {len(frames)} game pictures, "
          f"{overlap} of her frames had the game beside them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
