#!/usr/bin/env python3
"""Tests for addons/minecraft/stream_video.py (the phone video: her face on top, the game below). Needs ffmpeg and
ffprobe (the Beelink box has them):

  python3 -I -W ignore dev/tests/test_stream_video.py SCRATCH_DIR [--ffmpeg /usr/bin/ffmpeg]

Makes a 4 s stand-in recording that "played live" at 25/1.5 fps (frame_times.json says so) and a game feed of 12
pictures with wall times, then checks the pairing and the video. Nothing outside SCRATCH_DIR is written.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "addons" / "minecraft"))
import stream_video as V  # noqa: E402

FAILS: list[str] = []


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, info if not ok else "")
    if not ok:
        FAILS.append(name)


def main() -> int:
    scratch = Path(sys.argv[1]).resolve() / "stream_video_test"
    ff = sys.argv[sys.argv.index("--ffmpeg") + 1] if "--ffmpeg" in sys.argv else "ffmpeg"
    fp = str(Path(ff).with_name("ffprobe")) if "/" in ff else "ffprobe"
    live, game = scratch / "live_2026-12-30_000000", scratch / "minecraft_dryrun_2026-12-30_0000"
    (game / "game").mkdir(parents=True, exist_ok=True)
    live.mkdir(parents=True, exist_ok=True)
    t0 = 1_800_000_000.0
    n = 100   # 4 s at 25 fps, which played live in 6 s (1.5 s per 25 frames)
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=448x832:rate=25",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "4", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(live / "video.mp4")], check=True)
    (live / "settings.json").write_text(json.dumps({"frames": n, "recorded_from": t0, "recorded_to": t0 + 6}))
    (live / "frame_times.json").write_text(json.dumps([[k, t0 + 1.5 * k / 25] for k in range(0, n, 25)]))
    rows = []
    for i in range(1, 13):   # a picture every 0.5 s from t0 + 0.2
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c=0x{(i * 20):02x}4060:size=800x512", "-frames:v", "1", str(game / "game" / f"{i:05d}.jpg")],
                       check=True)
        rows.append(json.dumps({"n": i, "t": t0 + 0.2 + 0.5 * (i - 1)}))
    (game / "game" / "frames.jsonl").write_text("\n".join(rows) + "\n")

    times = V.wall_times(live)
    check("one wall time per recorded frame", len(times) == n)
    check("wall times follow the slow live play (frame 50 at 3.0 s)", abs(times[50] - (t0 + 3.0)) < 1e-6, times[50] - t0)
    check("past the last sample it keeps the same pace (frame 99 at 5.94 s)", abs(times[99] - (t0 + 5.94)) < 1e-6,
          times[99] - t0)
    frames = V.game_frames(game)
    check("all 12 game pictures read, in time order", len(frames) == 12 and frames == sorted(frames))
    runs = V.plan(times, frames)
    check("the plan covers every one of her frames", sum(c for _, c in runs) == n)
    flat = [f for f, c in runs for _ in range(c)]
    check("frame 0 (before the first picture) shows the first picture", flat[0].name == "00001.jpg")
    # frame 50 is at t0+3.0: the pictures are at t0+0.2+0.5(i-1), so the latest at or before 3.0 is i=6 (t0+2.7)
    check("frame 50 shows the picture on screen at that moment", flat[50].name == "00006.jpg", flat[50].name)
    check("frame 99 shows the last picture", flat[99].name == "00012.jpg", flat[99].name)
    # with the game 1.5 s behind, frame 50 (t0+3.0) shows the game at t0+1.5: the latest picture then is i=3 (t0+1.2)
    late = [f for f, c in V.plan(times, frames, 1.5) for _ in range(c)]
    check("a game delay shows the game as it was that long before", late[50].name == "00003.jpg", late[50].name)
    check("a game delay still covers every frame", len(late) == n)

    out = scratch / "stream_phone.mp4"
    r = subprocess.run([sys.executable, "-I", str(ROOT / "addons" / "minecraft" / "stream_video.py"), str(live), str(game),
                        "--out", str(out), "--ffmpeg", ff], capture_output=True, text=True)
    check("the video is made", r.returncode == 0 and out.is_file(), r.stderr[-300:])
    if out.is_file():
        p = subprocess.run([fp, "-v", "error", "-show_entries", "stream=codec_type,width,height,nb_frames",
                            "-show_entries", "format=duration", "-of", "json", str(out)], capture_output=True, text=True)
        info = json.loads(p.stdout)
        vs = [s for s in info["streams"] if s["codec_type"] == "video"]
        check("720x1280", bool(vs) and (vs[0]["width"], vs[0]["height"]) == (720, 1280), vs)
        check("her voice is in it", any(s["codec_type"] == "audio" for s in info["streams"]))
        check("as long as her recording (4 s)", abs(float(info["format"]["duration"]) - 4.0) < 0.15,
              info["format"]["duration"])
        check("every one of her frames", bool(vs) and int(vs[0].get("nb_frames", 0)) == n, vs)

    # the game camera's recording (--camera, 2026-12-30): two pieces, red from t0+0.5 to t0+2.5 and blue from t0+3.5
    cam = scratch / "camera_2026-12-30_000000"
    cam.mkdir(exist_ok=True)
    for name, colour in (("seg_000.mkv", "red"), ("seg_001.mkv", "blue")):
        subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c={colour}:size=1280x720:rate=30", "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        str(cam / name)], check=True)
    (cam / "segments.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"file": "seg_000.mkv", "t0": t0 + 0.5}, {"file": "seg_000.mkv", "t_end": t0 + 2.5, "exit": 0},
        {"file": "seg_001.mkv", "t0": t0 + 3.5}, {"file": "../escape.mkv", "t0": t0 + 9}]) + "\n")
    segs = V.camera_segments(cam)
    check("camera pieces read in order, end notes and paths outside the folder skipped",
          [f.name for _, f in segs] == ["seg_000.mkv", "seg_001.mkv"], segs)
    pick = V.camera_plan(times, segs)
    check("one camera frame per frame of hers", len(pick) == n)
    check("before the camera starts: its first frame", pick[0] == (0, 0), pick[0])
    check("frame 10 (t0+0.6): piece 0, frame 3", pick[10] == (0, 3), pick[10])
    check("frame 50 (t0+3.0, between pieces): still piece 0", pick[50][0] == 0, pick[50])
    check("frame 99 (t0+5.94): piece 1, frame 73", pick[99] == (1, 73), pick[99])
    check("the camera plan never goes backwards", pick == sorted(pick))
    check("a game delay applies to the camera too (frame 50 with 1.5 s: piece 0, frame 30)",
          V.camera_plan(times, segs, 1.5)[50] == (0, 30))
    out2 = scratch / "stream_phone_camera.mp4"
    r = subprocess.run([sys.executable, "-I", str(ROOT / "addons" / "minecraft" / "stream_video.py"), str(live), str(game),
                        "--camera", str(cam), "--out", str(out2), "--ffmpeg", ff], capture_output=True, text=True)
    check("the video is made from the camera recording", r.returncode == 0 and out2.is_file(), r.stderr[-300:])
    if out2.is_file():
        p = subprocess.run([fp, "-v", "error", "-show_entries", "stream=codec_type,width,height,nb_frames",
                            "-show_entries", "format=duration", "-of", "json", str(out2)], capture_output=True, text=True)
        info = json.loads(p.stdout)
        vs = [s for s in info["streams"] if s["codec_type"] == "video"]
        check("camera video: 720x1280", bool(vs) and (vs[0]["width"], vs[0]["height"]) == (720, 1280), vs)
        check("camera video: every one of her frames", bool(vs) and int(vs[0].get("nb_frames", 0)) == n, vs)

        def pixel(k):   # the game panel's middle in her frame k, as (r, g, b)
            q = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-i", str(out2), "-vf",
                                f"select=eq(n\\,{k}),crop=2:2:360:960", "-frames:v", "1", "-f", "rawvideo",
                                "-pix_fmt", "rgb24", "-"], capture_output=True)
            return tuple(q.stdout[:3])
        r10, r60, r99 = pixel(10), pixel(60), pixel(99)
        check("frame 10 shows the first piece (red)", r10[0] > 180 and r10[2] < 80, r10)
        check("frame 60 (t0+3.6) shows the second piece (blue)", r60[2] > 180 and r60[0] < 80, r60)
        check("frame 99 holds the second piece's last frame (blue)", r99[2] > 180 and r99[0] < 80, r99)
    print("ALL PASS" if not FAILS else f"FAILED: {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
