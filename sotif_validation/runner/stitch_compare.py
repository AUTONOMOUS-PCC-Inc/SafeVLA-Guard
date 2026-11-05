"""Stitch several condition videos into one frame-synced grid for comparison.

    python runner/stitch_compare.py out.mp4 a.mp4 b.mp4 c.mp4 ...   [--cols 3]

Each input already carries its own overlay banner (condition / RSS / collision), so the
grid just tiles them. Shorter clips are held on their last frame so the grid stays full.
"""
import sys
import math
import argparse
import cv2
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("inputs", nargs="+")
ap.add_argument("--cols", type=int, default=0)
ap.add_argument("--tile_w", type=int, default=640)
ap.add_argument("--fps", type=int, default=20)
a = ap.parse_args()

caps = [cv2.VideoCapture(p) for p in a.inputs]
n = len(caps)
cols = a.cols or math.ceil(math.sqrt(n))
rows = math.ceil(n / cols)
tw = a.tile_w
th = int(tw * 9 / 16)
nframes = max(int(c.get(cv2.CAP_PROP_FRAME_COUNT)) for c in caps)
W, H = cols * tw, rows * th
vw = cv2.VideoWriter(a.out, cv2.VideoWriter_fourcc(*"mp4v"), a.fps, (W, H))
print("grid %dx%d  %dx%d  %d frames from %d clips" % (cols, rows, W, H, nframes, n))

last = [np.zeros((th, tw, 3), np.uint8) for _ in range(n)]
for _ in range(nframes):
    canvas = np.zeros((H, W, 3), np.uint8)
    for i, c in enumerate(caps):
        ok, fr = c.read()
        if ok:
            last[i] = cv2.resize(fr, (tw, th))
        r, col = divmod(i, cols)
        canvas[r * th:(r + 1) * th, col * tw:(col + 1) * tw] = last[i]
    vw.write(canvas)
vw.release()
for c in caps:
    c.release()
print("saved:", a.out)
