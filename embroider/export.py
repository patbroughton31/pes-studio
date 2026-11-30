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


def to_pattern(plan: Plan, cfg: Config) -> pyembroidery.EmbPattern:
    pat = pyembroidery.EmbPattern()
    cx, cy = plan.width_mm / 2, plan.height_mm / 2   # machines sew around the hoop centre

    def u(p):  # mm -> 0.1mm units, centred
        return (p[0] - cx) * 10.0, (p[1] - cy) * 10.0

    last = None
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
                last = p
                continue
            if last is not None:
                d = math.hypot(p[0] - last[0], p[1] - last[1])
                if d < cfg.min_stitch_mm:
                    continue  # drop near-duplicate penetrations (thread breaks / nests)
                if d > cfg.max_stitch_mm:
                    for q in _split(last, p, cfg.max_stitch_mm)[:-1]:
                        pat.add_stitch_absolute(pyembroidery.STITCH, *u(q))
            pat.add_stitch_absolute(pyembroidery.STITCH, *u(p))
            last = p
    pat.add_command(pyembroidery.TRIM)
    pat.add_command(pyembroidery.END)
    return pat


def write(pattern: pyembroidery.EmbPattern, path: str) -> None:
    if path.lower().endswith(".pes"):
        pyembroidery.write_pes(pattern, path, {"version": 6})
    else:
        pyembroidery.write(pattern, path)
