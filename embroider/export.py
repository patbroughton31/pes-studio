"""Write the plan to PES (and other formats) via pyembroidery."""
from __future__ import annotations

import math

import pyembroidery

from .config import Config
from .planner import Plan
from .threads import brother_thread, rgb_to_hex


def _split(a, b, max_len):
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    n = max(1, math.ceil(d / max_len))
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(1, n + 1)]


def _turns(a, b, c, min_deg: float = 45.0) -> bool:
    """True if the path a->b->c changes direction by more than min_deg at b."""
    if a is None:
        return True
    v1 = (b[0] - a[0], b[1] - a[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    n1, n2 = math.hypot(*v1), math.hypot(*v2)
    if n1 < 1e-9 or n2 < 1e-9:
        return True
    cos = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    return cos < math.cos(math.radians(min_deg))


def to_pattern(plan: Plan, cfg: Config) -> pyembroidery.EmbPattern:
    pat = pyembroidery.EmbPattern()
    cx, cy = plan.width_mm / 2, plan.height_mm / 2   # machines sew around the hoop centre

    def u(p):  # mm -> 0.1mm units, centred
        return (p[0] - cx) * 10.0, (p[1] - cy) * 10.0

    last = prev = None
    for bi, block in enumerate(plan.blocks):
        t = brother_thread(block.color)
        thread = pyembroidery.EmbThread()
        thread.set_hex_color(rgb_to_hex(block.color))
        thread.description = t["name"]
        thread.catalog_number = ""
        thread.brand = "Brother (nearest)"
        pat.add_thread(thread)
        if bi > 0:
            pat.add_command(pyembroidery.COLOR_CHANGE)
        for op, p in block.ops:
            if op == "trim":
                pat.add_command(pyembroidery.TRIM)
                continue
            if op == "jump":
                x, y = u(p)
                pat.add_stitch_absolute(pyembroidery.JUMP, x, y)
                prev, last = None, p
                continue
            if last is not None:
                d = math.hypot(p[0] - last[0], p[1] - last[1])
                if d < 0.15:
                    continue  # near-duplicate penetration (thread breaks / nests)
                if d < cfg.min_stitch_mm and not _turns(prev, last, p):
                    continue  # short stitch in a straight run: safe to merge
                # short stitches that TURN (fill row turnarounds, satin edges) are kept:
                # dropping them cuts the corner and leaves a wedge of bare fabric
                if d > cfg.max_stitch_mm:
                    for q in _split(last, p, cfg.max_stitch_mm)[:-1]:
                        pat.add_stitch_absolute(pyembroidery.STITCH, *u(q))
            pat.add_stitch_absolute(pyembroidery.STITCH, *u(p))
            prev, last = last, p
    pat.add_command(pyembroidery.TRIM)
    pat.add_command(pyembroidery.END)
    return pat


def write(pattern: pyembroidery.EmbPattern, path: str) -> None:
    if path.lower().endswith(".pes"):
        pyembroidery.write_pes(pattern, path, {"version": 6})
    else:
        pyembroidery.write(pattern, path)
