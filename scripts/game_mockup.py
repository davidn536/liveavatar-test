#!/usr/bin/env python3
"""Game-stream mock-up (Session 9 extra, 2026-12-23): her clip as the facecam on top, an original little arcade game
below it (drawn here, played by a bot), in a 720x1280 phone layout. She looks down at "her screen" in the clips, and
the game sits below the camera, so her glances land on it.

The game is original: a glowing orb at the bottom catches falling pink stars and dodges purple spikes. Nothing is
copied from an existing game. Every frame carries an "AI-generated" label.

  FFMPEG=... localcheck/venv/bin/python -I scripts/game_mockup.py runs/RUN OUT.mp4 [--start 0] [--seconds 60] [--game-seed 7]

Session 10b: new_game() is shared with scripts/explore.py, which plans her reactions from the same game; near misses
(a spike passing the orb by 34-70 px) are logged as "close" events, with no sound.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import subprocess
import tempfile
import wave
from pathlib import Path

import cv2
import numpy as np

W, H = 720, 1280
CAM_H = 620          # facecam height (top)
GAP = 4              # neon divider
GAME_H = H - CAM_H - GAP
FPS = 25
CROP_Y = 250         # where the facecam crop starts in her clip scaled to 720 wide
PINK = (200, 90, 255)     # BGR
PURPLE = (230, 60, 150)
CYAN = (255, 230, 120)
WHITE = (255, 255, 255)


class Game:
    """Orb at the bottom, stars (catch) and spikes (avoid) falling. The bot steers toward the best star and away
    from spikes, with a reaction delay and some misses, so the run has ups and downs."""

    def __init__(self, seed: int = 7):
        self.rng = random.Random(seed)
        self.fx = random.Random(seed + 100003)   # screen shake only, so drawing never changes the game itself
        self.x = W / 2
        self.vx = 0.0
        self.items: list[dict] = []   # {"x", "y", "vy", "kind": "star"|"spike", "rot"}
        self.parts: list[dict] = []   # particles
        self.score = 0
        self.combo = 0
        self.best_combo = 0
        self.shake = 0.0
        self.flash = 0.0
        self.t = 0
        self.target = W / 2
        self.events: list[tuple[int, str]] = []   # (frame, "catch"|"hit") for the sound
        self.t0 = 0                                # frame 0 of the clip (after the warm-up)
        self.stars_bg = [(self.rng.uniform(0, W), self.rng.uniform(0, GAME_H), self.rng.uniform(0.3, 1.0))
                         for _ in range(70)]

    def spawn(self):
        level = min(1.6, 1 + (self.t - self.t0) / (FPS * 60))
        if self.rng.random() < 0.055 * level:
            self.items.append({"x": self.rng.uniform(40, W - 40), "y": -20.0, "vy": self.rng.uniform(3.5, 6.0) * level,
                               "kind": "star", "rot": self.rng.uniform(0, 6.28)})
        if self.rng.random() < 0.022 * level:
            self.items.append({"x": self.rng.uniform(40, W - 40), "y": -20.0, "vy": self.rng.uniform(4.0, 7.0) * level,
                               "kind": "spike", "rot": self.rng.uniform(0, 6.28)})

    def bot(self):
        y_orb = GAME_H - 70
        if self.t % 4 == 0:   # it decides every 4 frames (a reaction delay)
            best, best_v = None, -1e9
            for it in self.items:
                if it["kind"] != "star" or it["y"] > y_orb:
                    continue
                frames = (y_orb - it["y"]) / it["vy"]
                v = -abs(it["x"] - self.x) / 9 + 40 - frames * 0.4
                if v > best_v:
                    best, best_v = it, v
            self.target = best["x"] if best else W / 2 + 120 * math.sin(self.t / 30)
            if self.rng.random() < 0.12:   # sometimes it misjudges
                self.target += self.rng.uniform(-160, 160)
        for it in self.items:   # dodge spikes about to land on it
            if it["kind"] == "spike" and y_orb - 160 < it["y"] < y_orb and abs(it["x"] - self.x) < 70 and self.rng.random() < 0.8:
                self.target = self.x + (90 if it["x"] < self.x else -90)
        self.vx += np.clip(self.target - self.x, -60, 60) * 0.05
        self.vx *= 0.78
        self.x = float(np.clip(self.x + self.vx, 30, W - 30))

    def step(self):
        self.t += 1
        self.spawn()
        self.bot()
        y_orb = GAME_H - 70
        keep = []
        for it in self.items:
            prev_y = it["y"]
            it["y"] += it["vy"]
            it["rot"] += 0.08
            if it["kind"] == "spike" and prev_y < y_orb + 26 <= it["y"] and 34 <= abs(it["x"] - self.x) < 70:
                self.events.append((self.t - self.t0, "close"))   # a near miss: it passed the orb, just
            if abs(it["y"] - y_orb) < 26 and abs(it["x"] - self.x) < 34:
                if it["kind"] == "star":
                    self.combo += 1
                    self.best_combo = max(self.best_combo, self.combo)
                    self.score += 10 * min(self.combo, 10)
                    self.events.append((self.t - self.t0, "catch"))
                    for _ in range(18):
                        a, sp = self.rng.uniform(0, 6.28), self.rng.uniform(2, 7)
                        self.parts.append({"x": it["x"], "y": it["y"], "vx": sp * math.cos(a), "vy": sp * math.sin(a),
                                           "life": 1.0, "c": PINK})
                else:
                    self.combo = 0
                    self.shake, self.flash = 10.0, 1.0
                    self.events.append((self.t - self.t0, "hit"))
                    for _ in range(26):
                        a, sp = self.rng.uniform(0, 6.28), self.rng.uniform(3, 9)
                        self.parts.append({"x": it["x"], "y": it["y"], "vx": sp * math.cos(a), "vy": sp * math.sin(a),
                                           "life": 1.0, "c": PURPLE})
                continue
            if it["y"] < GAME_H + 30:
                keep.append(it)
        self.items = keep
        for p in self.parts:
            p["x"] += p["vx"]; p["y"] += p["vy"]; p["vy"] += 0.25; p["life"] -= 0.04
        self.parts = [p for p in self.parts if p["life"] > 0]
        self.shake *= 0.82
        self.flash *= 0.85

    def draw(self) -> np.ndarray:
        img = np.zeros((GAME_H, W, 3), np.uint8)
        img[:] = (40, 10, 28)
        # receding floor grid, scrolling
        hor = int(GAME_H * 0.38)
        for i in range(-12, 13):
            cv2.line(img, (W // 2 + i * 20, hor), (W // 2 + i * 160, GAME_H), (90, 30, 70), 1, cv2.LINE_AA)
        off = (self.t * 3) % 40
        for k in range(14):
            yy = hor + int(((k * 40 + off) / 560) ** 1.8 * (GAME_H - hor))
            cv2.line(img, (0, yy), (W, yy), (90, 30, 70), 1, cv2.LINE_AA)
        for sx, sy, b in self.stars_bg:   # background specks
            y = int((sy + self.t * b * 0.6) % hor)
            cv2.circle(img, (int(sx), y), 1, tuple(int(c * b) for c in (230, 200, 255)), -1)
        glow = np.zeros_like(img)
        for it in self.items:
            cx, cy = int(it["x"]), int(it["y"])
            if it["kind"] == "star":
                pts = []
                for j in range(10):
                    r = 18 if j % 2 == 0 else 8
                    a = it["rot"] + j * math.pi / 5
                    pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
                cv2.fillPoly(glow, [np.int32(pts)], PINK, cv2.LINE_AA)
            else:
                pts = [(cx + 20 * math.cos(it["rot"] + j * math.pi / 2), cy + 20 * math.sin(it["rot"] + j * math.pi / 2))
                       for j in range(4)]
                cv2.polylines(glow, [np.int32(pts)], True, PURPLE, 4, cv2.LINE_AA)
                cv2.circle(glow, (cx, cy), 5, PURPLE, -1, cv2.LINE_AA)
        for p in self.parts:
            c = tuple(int(v * p["life"]) for v in p["c"])
            cv2.circle(glow, (int(p["x"]), int(p["y"])), 3, c, -1, cv2.LINE_AA)
        y_orb = GAME_H - 70
        cv2.circle(glow, (int(self.x), y_orb), 22, CYAN, -1, cv2.LINE_AA)
        cv2.circle(glow, (int(self.x), y_orb), 30, CYAN, 2, cv2.LINE_AA)
        blur = cv2.GaussianBlur(glow, (0, 0), 9)
        img = cv2.add(img, cv2.add(glow, cv2.addWeighted(blur, 1.6, blur, 0, 0)))
        if self.flash > 0.05:
            img = cv2.addWeighted(img, 1.0, np.full_like(img, (120, 40, 160)), self.flash * 0.35, 0)
        # HUD
        cv2.putText(img, f"SCORE {self.score:06d}", (24, 46), cv2.FONT_HERSHEY_DUPLEX, 1.0, WHITE, 2, cv2.LINE_AA)
        if self.combo >= 2:
            cv2.putText(img, f"x{min(self.combo, 10)} COMBO", (W - 230, 46), cv2.FONT_HERSHEY_DUPLEX, 0.9, PINK, 2, cv2.LINE_AA)
        if self.shake > 0.5:
            dx, dy = self.fx.uniform(-self.shake, self.shake), self.fx.uniform(-self.shake, self.shake)
            img = cv2.warpAffine(img, np.float32([[1, 0, dx], [0, 1, dy]]), (W, GAME_H), borderMode=cv2.BORDER_REPLICATE)
        return img


def blips(events: list[tuple[int, str]], seconds: float, sr: int = 24000) -> np.ndarray:
    out = np.zeros(int(seconds * sr), np.float32)
    for f, kind in events:
        i0 = int(f / FPS * sr)
        if kind == "catch":
            n = int(0.07 * sr); t = np.arange(n) / sr
            tone = np.sin(2 * np.pi * 1320 * t) * np.exp(-t * 45)
        elif kind != "hit":
            continue   # near misses make no sound
        else:
            n = int(0.22 * sr); t = np.arange(n) / sr
            tone = np.sin(2 * np.pi * (140 - 200 * t) * t) * np.exp(-t * 14)
        seg = out[i0:i0 + n]
        seg += tone[: len(seg)].astype(np.float32) * 0.5
    return out


def new_game(seed: int = 7) -> "Game":
    """A game warmed up so things are already falling at frame 0. The composite and scripts/explore.py (which plans
    her reactions) both start from this and then call step() and draw() once per frame, so the same seed gives the
    same game. Drawing uses its own random numbers (the shake), so a planner may skip draw()."""
    game = Game(seed)
    for _ in range(150):
        game.step()
    game.events, game.score, game.combo, game.best_combo, game.t0 = [], 0, 0, 0, game.t
    game.parts, game.shake, game.flash = [], 0.0, 0.0
    return game


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run"); ap.add_argument("out")
    ap.add_argument("--start", type=float, default=0.0); ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--game-seed", type=int, default=7, help="the game's seed (Session 10b: the one explore.py planned with)")
    a = ap.parse_args()
    ff = os.environ.get("FFMPEG", "ffmpeg")
    cap = cv2.VideoCapture(str(Path(a.run) / "video.mp4"))
    cap.set(cv2.CAP_PROP_POS_MSEC, a.start * 1000)
    n = int(a.seconds * FPS)
    game = new_game(a.game_seed)
    with tempfile.TemporaryDirectory() as td:
        silent = Path(td) / "v.mp4"
        enc = subprocess.Popen([ff, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                                "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                                str(silent)], stdin=subprocess.PIPE)
        for i in range(n):
            ok, fr = cap.read()
            if not ok:
                break
            canvas = np.zeros((H, W, 3), np.uint8)
            big = cv2.resize(fr, (W, int(fr.shape[0] * W / fr.shape[1])), interpolation=cv2.INTER_CUBIC)
            canvas[:CAM_H] = big[CROP_Y:CROP_Y + CAM_H]
            # divider: neon line
            canvas[CAM_H:CAM_H + GAP] = PINK
            game.step()
            canvas[CAM_H + GAP:] = game.draw()
            # labels
            cv2.rectangle(canvas, (14, 14), (330, 50), (30, 10, 30), -1)
            cv2.putText(canvas, "AI-GENERATED STREAMER", (24, 40), cv2.FONT_HERSHEY_DUPLEX, 0.7, WHITE, 1, cv2.LINE_AA)
            cv2.circle(canvas, (W - 70, 32), 7, (60, 60, 255), -1, cv2.LINE_AA)
            cv2.putText(canvas, "LIVE", (W - 56, 40), cv2.FONT_HERSHEY_DUPLEX, 0.7, WHITE, 1, cv2.LINE_AA)
            cv2.putText(canvas, "mock-up: original test game, AI-generated video", (18, H - 14),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 220), 1, cv2.LINE_AA)
            enc.stdin.write(canvas.tobytes())
        frames = i + 1
        enc.stdin.close(); enc.wait()
        secs = frames / FPS
        bl = Path(td) / "b.wav"
        pcm = (np.clip(blips(game.events, secs), -1, 1) * 32767).astype(np.int16)
        with wave.open(str(bl), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm.tobytes())
        subprocess.run([ff, "-v", "error", "-y", "-i", str(silent), "-ss", f"{a.start}", "-t", f"{secs}",
                        "-i", str(Path(a.run) / "video.mp4"), "-i", str(bl), "-filter_complex",
                        "[1:a]aresample=48000[v];[2:a]aresample=48000,volume=0.25[b];[v][b]amix=inputs=2:duration=first:normalize=0[a]",
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", a.out],
                       check=True)
    print(f"wrote {a.out}: {frames} frames ({secs:.1f} s), score {game.score}, best combo {game.best_combo}, "
          f"{sum(1 for _, k in game.events if k == 'catch')} catches, {sum(1 for _, k in game.events if k == 'hit')} hits")


if __name__ == "__main__":
    main()
