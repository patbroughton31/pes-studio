"""Colour helpers and Brother/Baby Lock thread matching."""
from __future__ import annotations

import numpy as np
import pyembroidery
from skimage.color import rgb2lab


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = str(h).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_hex(rgb) -> str:
    r, g, b = (int(round(float(c))) for c in rgb[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def to_lab(rgb_array) -> np.ndarray:
    """rgb (..., 3) uint8/float 0-255 -> CIELAB (..., 3)."""
    arr = np.asarray(rgb_array, dtype=np.float64) / 255.0
    shape = arr.shape
    lab = rgb2lab(arr.reshape(-1, 1, 3)).reshape(shape)
    return lab


def delta_e(rgb_a, rgb_b) -> float:
    a, b = to_lab(np.array([rgb_a])), to_lab(np.array([rgb_b]))
    return float(np.linalg.norm(a - b))


def nearest_index(rgb, candidates) -> tuple[int, float]:
    """Index of the candidate colour closest to rgb, and its delta E."""
    lab = to_lab(np.array([rgb]))[0]
    labs = to_lab(np.array(candidates))
    d = np.linalg.norm(labs - lab, axis=1)
    i = int(np.argmin(d))
    return i, float(d[i])


_PEC = [t for t in pyembroidery.EmbThreadPec.get_thread_set()
        if t is not None and t.description not in ("Applique", "Unknown")]


def brother_thread(rgb) -> dict:
    """Closest colour in the 64-colour Brother PEC chart (what the machine screen shows)."""
    cands = [hex_to_rgb(t.hex_color()) for t in _PEC]
    i, d = nearest_index(rgb, cands)
    t = _PEC[i]
    return {"name": t.description, "hex": t.hex_color(), "delta_e": round(d, 1)}
