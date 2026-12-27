"""Do sudden picture changes land on AvatarForever's chunk seams? Chunk 0 is frames 0-24, then 32 frames each,
so a new chunk starts at frame 25 + 32k. For each sudden change (frame-to-frame change > 6 and > 3x the median of
the 10 frames around it), print its time and its position inside its chunk (0 = first frame of a new chunk)."""
import sys, cv2, numpy as np
allph = []
for run in sys.argv[1:]:
    cap = cv2.VideoCapture(f"runs/{run}/video.mp4"); fps = cap.get(cv2.CAP_PROP_FPS)
    d, prev = [], None
    while True:
        ok, f = cap.read()
        if not ok: break
        g = cv2.cvtColor(cv2.resize(f, (112, 208)), cv2.COLOR_BGR2GRAY).astype(float)
        d.append(np.abs(g - prev).mean() if prev is not None else 0.0); prev = g
    d = np.array(d); hits = []
    for i in range(26, len(d)):
        ctx = np.concatenate([d[max(1, i - 5):i], d[i + 1:i + 6]])
        if d[i] > 6 and d[i] > 3 * np.median(ctx):
            if hits and i - hits[-1][0] <= 2: continue
            ph = (i - 25) % 32; hits.append((i, ph)); allph.append(ph)
    print(f"{run}: " + ", ".join(f"{i / fps:.2f}s[{ph}]({d[i]:.0f})" for i, ph in hits))
allph = np.array(allph)
print(f"\n{len(allph)} sudden changes; at a seam (position 0 or 1): {np.sum(allph <= 1)}; chance would be about {len(allph) * 2 / 32:.1f}")
print("positions:", sorted(allph.tolist()))
