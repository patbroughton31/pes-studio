"""Find stray stitches: visible in the finished sewing but running against their neighbours.

Fill rows and satin rungs agree in direction with the stitches around them. A travel run
sewn on top, an underlay line poking out, or a tie-off left exposed does not - those are
what make a design look dirty up close.
"""
from __future__ import annotations

import math

import cv2
import numpy as np
import pyembroidery
from PIL import Image, ImageDraw

from .render import render, stitch_segments


def find_strays(pattern: pyembroidery.EmbPattern, px_per_mm: float = 10.0, thread_mm: float = 0.30,
                min_visible_mm: float = 0.9, angle_tol: float = 28.0, radius_mm: float = 1.2):
    minx, miny, maxx, maxy = pattern.bounds()
    s = px_per_mm / 10.0
    pad = 4
    W = int((maxx - minx) * s) + 2 * pad + 1
    H = int((maxy - miny) * s) + 2 * pad + 1
    segs, color = [], []
    for ci, (rgb, ss, _) in enumerate(stitch_segments(pattern)):
        for x0, y0, x1, y1 in ss:
            L = math.hypot(x1 - x0, y1 - y0) / 10
            if L >= 0.25:
                segs.append((x0, y0, x1, y1, L))
                color.append(rgb)
    if not segs:
        return []
    owner = np.full((H, W), -1, np.int32)
    width = max(1, int(round(thread_mm * px_per_mm)))
    for i, (x0, y0, x1, y1, _) in enumerate(segs):   # later stitches overwrite earlier ones
        a = (int((x0 - minx) * s) + pad, int((y0 - miny) * s) + pad)
        b = (int((x1 - minx) * s) + pad, int((y1 - miny) * s) + pad)
        cv2.line(owner, a, b, i, thickness=width)
    # distance (px) from each pixel to the edge of its colour's stitched area:
    # stitches running along a border are edge runs (they crisp the edge), not strays
    edge_dist = {}
    for c in set(color):
        m = np.isin(owner, [i for i, cc in enumerate(color) if cc == c]).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        edge_dist[c] = cv2.distanceTransform(m, cv2.DIST_L2, 3)
    ids, counts = np.unique(owner[owner >= 0], return_counts=True)
    vis_px = dict(zip(ids.tolist(), counts.tolist()))
    arr = np.array([[ (x0 + x1) / 2, (y0 + y1) / 2,
                      math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180, L] for x0, y0, x1, y1, L in segs])
    # Satin is a zigzag: consecutive stitches lean +/- a few degrees. Compare the "folded"
    # direction (mean of a stitch and its zigzag partner) so narrow satin isn't flagged.
    folded = arr[:, 2].copy()
    for i in range(len(segs) - 1):
        a, b = segs[i], segs[i + 1]
        if (a[2], a[3]) == (b[0], b[1]) and abs(a[4] - b[4]) <= 0.3 * max(a[4], b[4]):
            t1, t2 = math.radians(2 * arr[i, 2]), math.radians(2 * arr[i + 1, 2])
            folded[i] = math.degrees(math.atan2(math.sin(t1) + math.sin(t2),
                                                math.cos(t1) + math.cos(t2))) / 2 % 180
    arr[:, 2] = folded
    cols = np.array([hash(c) for c in color])
    same = {}
    strays = []
    r = radius_mm * 10
    for i, (x0, y0, x1, y1, L) in enumerate(segs):
        same[i] = cols == cols[i]
        vis_mm = vis_px.get(i, 0) / (width * px_per_mm)
        if vis_mm < min_visible_mm:
            continue
        mx, my, ang = arr[i, 0], arr[i, 1], arr[i, 2]
        px_, py_ = int((mx - minx) * s) + pad, int((my - miny) * s) + pad
        if edge_dist[color[i]][min(H - 1, py_), min(W - 1, px_)] <= 0.6 * px_per_mm:
            continue   # along the border
        near = (np.abs(arr[:, 0] - mx) < r) & (np.abs(arr[:, 1] - my) < r) & same[i]
        near[i] = False
        visible_near = [j for j in np.nonzero(near)[0] if vis_px.get(int(j), 0) > 0]
        if len(visible_near) < 4:
            continue
        d = np.abs(arr[visible_near, 2] - ang) % 180
        d = np.minimum(d, 180 - d)
        w = arr[visible_near, 3]
        agree = (w * (d < angle_tol)).sum() / w.sum()
        if agree < 0.35:
            strays.append({"x_mm": round((mx - minx) / 10, 1), "y_mm": round((my - miny) / 10, 1),
                           "visible_mm": round(vis_mm, 1), "seg": (x0, y0, x1, y1)})
    return strays


def mark_strays(pattern, strays, path, px_per_mm: float = 10.0, thread_mm: float = 0.30):
    img = render(pattern, px_per_mm=px_per_mm, pad_mm=4.0, thread_mm=thread_mm)
    d = ImageDraw.Draw(img)
    minx, miny, _, _ = pattern.bounds()
    s = px_per_mm / 10
    for st in strays:
        x0, y0, x1, y1 = st["seg"]
        a = ((x0 - minx) * s + 40, (y0 - miny) * s + 40)
        b = ((x1 - minx) * s + 40, (y1 - miny) * s + 40)
        cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], outline=(0, 160, 255), width=3)
        d.line([a, b], fill=(0, 160, 255), width=2)
    img.save(path)
