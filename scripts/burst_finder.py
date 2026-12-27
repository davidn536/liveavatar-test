"""Burst finder: list the moments in a generated video that probably look broken, so a person only has to check
those (with video_captioned.mp4).

A "burst" is a short, sudden break, not slow fading (David, 2026-12-21: a hand drifting down or a gradual lean is
fine). Signals, every --every s:
  face_lost   the face detector loses her face for at least 3 frames in a row (metrics.py's per_frame.csv)
  head_jump   her nose moves more than --head-jump (fraction of frame height) since the last sample
  hand_up     a hand rises fast (more than --hand-rise of frame height) to above her shoulders, or comes up
              into view there. Checked by eye on af18/s7a: mostly real blurry swipes and waves; one false alarm
              (a natural chin touch, af18 21 s).
  face_off    the face match to her picture drops below --face-min (ArcFace samples in per_frame.csv)
  sudden      the whole picture changes more than --motion between two frames (mean grey-level change at 112x208):
              catches lurches, blurry hand flicks, arm sweeps and jump cuts. Tuned 2026-12-21 on low-light phone
              clips: calm 0.3-0.8, natural moves up to 7 (s7a's hand drop 6.7), breaks 8-25 (af14 lurch 9.9 and
              arm sweep 24.8; af18 hand flicks 10.1/10.9 and wave 12.0; af19 jump cut 17.2).
Flags closer than 0.6 s are merged into one event. When the run has a prompt schedule, each event is tagged with
the prompt in force at that moment, and hand_up during a hand mannerism (hair, chin, necklace) counts as asked for.

Usage (needs metrics.py run first, for metrics/per_frame.csv):
  localcheck/venv/bin/python -I scripts/burst_finder.py runs/RUN [--every 0.2] [--dump]
Writes runs/RUN/bursts.json and runs/RUN/bursts.jpg (frames at each event).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pose_guide as pg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HAND_MANNERISMS = {"hair_tuck", "hair_twirl", "hair_twirl_v2", "hair_touch", "chin_on_hand", "chin_on_hand_v2",
                   "necklace"}  # a raised hand while one of these is asked for is not a burst
CHUNK_RE = re.compile(r"prompt schedule: chunk (\d+) \(latent frames \d+-\d+, from ([\d.]+) s\) uses prompt (\d+)")


def hand_center(hand, vis):
    return hand[vis].mean(0) if vis.sum() >= 5 else None


def schedule_of(run: Path):
    """[(start_s, key, label)] from the run's schedule file and its log, or [] without a schedule."""
    s = json.loads((run / "settings.json").read_text())
    argv = s.get("argv", [])
    if "--prompt-schedule" not in argv:
        return []
    entries = json.loads((ROOT / "inputs" / Path(argv[argv.index("--prompt-schedule") + 1]).name).read_text())
    out = []
    # A remade chunk (--redo-skips) logs its prompt again: keep the last line per chunk, in chunk order.
    last = {int(m.group(1)): (float(m.group(2)), int(m.group(3)))
            for m in CHUNK_RE.finditer((run / "run.log").read_text(errors="replace"))}
    for k in sorted(last):
        t, idx = last[k]
        if not out or out[-1][1] != entries[idx].get("key", str(idx)):
            out.append((t, entries[idx].get("key", str(idx)), entries[idx].get("label", f"prompt {idx + 1}")))
    return out


def active(schedule, t):
    cur = None
    for start, key, label in schedule:
        if start <= t + 1e-6:
            cur = (key, label)
    return cur


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", type=Path)
    ap.add_argument("--every", type=float, default=0.2)
    ap.add_argument("--head-jump", type=float, default=0.06)
    ap.add_argument("--hand-rise", type=float, default=0.08)
    ap.add_argument("--face-min", type=float, default=0.40)
    ap.add_argument("--motion", type=float, default=8.0)
    ap.add_argument("--dump", action="store_true", help="print every sample's signals (for tuning)")
    ap.add_argument("--model", type=Path, default=ROOT / "localcheck/models/dw-ll_ucoco_384.onnx")
    a = ap.parse_args()
    run = a.run.resolve()
    per_frame = run / "metrics" / "per_frame.csv"
    if not per_frame.is_file():
        sys.exit(f"{per_frame} is missing: run metrics.py on this run first")
    rows = list(csv.DictReader(per_frame.open()))
    face_ok = [r["face"] == "True" for r in rows]
    id_samples = [(float(r["t"]), float(r["id_sim"])) for r in rows if r["id_sim"] not in ("", "nan")]

    import onnxruntime as ort

    session = ort.InferenceSession(str(a.model), providers=["CPUExecutionProvider"])
    video = run / "video.mp4"
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, round(a.every * fps))
    samples, f, change, prev_g = [], 0, [], None
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        g = cv2.resize(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), (112, 208), interpolation=cv2.INTER_AREA).astype(np.float32)
        change.append(0.0 if prev_g is None else float(np.abs(g - prev_g).mean()))
        prev_g = g
        if f % step == 0:
            pts, sc = pg._run_pose(session, cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), "rgb")
            body, vis, hands, hvis = pg.to_openpose(pts / [W, H], sc)
            hcs = [c for c in (hand_center(hands[i], hvis[i]) for i in (0, 1)) if c is not None]
            samples.append({"f": f, "t": f / fps, "nose": body[0] if vis[0] else None,
                            "neck": body[1] if vis[1] else None, "hands": hcs})
        f += 1
    cap.release()
    n_frames = f

    flags = []  # (t, reason, detail)
    # face lost: runs of >= 3 frames without a face
    i = 0
    while i < len(face_ok):
        if not face_ok[i]:
            j = i
            while j < len(face_ok) and not face_ok[j]:
                j += 1
            if j - i >= 3:
                flags.append((i / fps, "face_lost", f"{(j - i) / fps:.2f} s without a face"))
                flags.append(((j - 1) / fps, "face_lost", ""))
            i = j
        else:
            i += 1
    prev = None
    for s in samples:
        t = s["t"]
        if prev is not None:
            if s["nose"] is not None and prev["nose"] is not None:
                d = float(np.linalg.norm((s["nose"] - prev["nose"]) * [W / H, 1.0]))
                s["head_d"] = d
                if d > a.head_jump:
                    flags.append((t, "head_jump", f"head moved {d * H:.0f} px in {a.every:g} s"))
            # hand rising fast to above the shoulders
            if s["hands"] and s["neck"] is not None:
                top = min(h[1] for h in s["hands"])
                was = min((h[1] for h in prev["hands"]), default=1.2)  # not seen before: treat as below the frame
                rise = was - top
                s["hand_rise"] = rise
                if top < s["neck"][1] and rise > a.hand_rise:
                    what = (f"hand rose {rise * H:.0f} px" if prev["hands"] else "hand came up into view")
                    flags.append((t, "hand_up", f"{what} to above her shoulders"))
        prev = s
    for i, d in enumerate(change):
        if d > a.motion:
            flags.append((i / fps, "sudden", f"picture change {max(change[max(0, i - 3):i + 4]):.1f}"))
    for t, sim in id_samples:
        if sim < a.face_min:
            flags.append((t, "face_off", f"face match {sim:.2f}"))
    if a.dump:
        for s in samples:
            ch = max(change[s['f']:s['f'] + step], default=0.0)
            print(f"{s['t']:6.2f}  change {ch:5.1f}  head_d {s.get('head_d', 0) * H:5.1f}px  hand_rise {s.get('hand_rise', 0) * H:6.1f}px"
                  f"  hands {len(s['hands'])}  face {'Y' if face_ok[min(s['f'], len(face_ok) - 1)] else '-'}")

    flags.sort()
    events = []
    for t, reason, detail in flags:
        if events and t - events[-1]["end"] <= 0.6:
            ev = events[-1]
            ev["end"] = max(ev["end"], t)
        else:
            ev = {"start": t, "end": t, "reasons": {}}
            events.append(ev)
        if detail:
            ev["reasons"].setdefault(reason, detail)
        else:
            ev["reasons"].setdefault(reason, "")
    schedule = schedule_of(run)
    duration = n_frames / fps
    for ev in events:
        cur = active(schedule, (ev["start"] + ev["end"]) / 2) if schedule else None
        ev["prompt"] = cur[1] if cur else None
        only_hands = set(ev["reasons"]) <= {"hand_up"}
        ev["asked_for"] = bool(cur and cur[0] in HAND_MANNERISMS and only_hands)
        ev["start"], ev["end"] = round(ev["start"], 2), round(ev["end"], 2)
    bursts = [e for e in events if not e["asked_for"]]
    result = {"run": run.name, "duration_s": round(duration, 2), "every_s": a.every,
              "thresholds": {"head_jump_px": round(a.head_jump * H), "hand_rise_px": round(a.hand_rise * H),
                             "face_min": a.face_min, "motion": a.motion},
              "bursts": len(bursts), "bursts_per_minute": round(len(bursts) / duration * 60, 2) if duration else None,
              "events": events}
    (run / "bursts.json").write_text(json.dumps(result, indent=1) + "\n")
    print(f"{run.name}: {len(bursts)} burst(s) in {duration:.1f} s"
          + (f" ({result['bursts_per_minute']}/min)" if duration else "")
          + f"; {len(events) - len(bursts)} asked-for hand move(s)")
    for ev in events:
        tag = "asked for" if ev["asked_for"] else "BURST"
        why = "; ".join(f"{k}: {v}" if v else k for k, v in ev["reasons"].items())
        print(f"  {tag:9s} {ev['start']:6.2f}-{ev['end']:6.2f} s  {why}" + (f"  [prompt: {ev['prompt']}]" if ev["prompt"] else ""))

    # contact sheet: start / middle / end frame of each event
    if events:
        cap = cv2.VideoCapture(str(video))
        tiles = []
        for ev in events[:24]:
            row = []
            for t in (ev["start"], (ev["start"] + ev["end"]) / 2, ev["end"]):
                cap.set(cv2.CAP_PROP_POS_FRAMES, min(n_frames - 1, int(round(t * fps))))
                ok, img = cap.read()
                img = cv2.resize(img if ok else np.zeros((H, W, 3), np.uint8), (W // 3, H // 3))
                cv2.putText(img, f"{t:.1f}s {'ASKED' if ev['asked_for'] else 'BURST'}", (5, 18),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
                row.append(img)
            tiles.append(np.hstack(row))
        cap.release()
        cols = 2
        while len(tiles) % cols:
            tiles.append(np.zeros_like(tiles[0]))
        sheet = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
        cv2.imwrite(str(run / "bursts.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 85])


if __name__ == "__main__":
    main()
