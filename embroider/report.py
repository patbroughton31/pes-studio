"""Quality report computed from the written PES file (plus pipeline notes)."""
from __future__ import annotations

import math

import cv2
import numpy as np
import pyembroidery

from .render import stitch_segments
from .threads import brother_thread, rgb_to_hex


def analyse(pattern: pyembroidery.EmbPattern, hoop_mm=(130, 180), sewn=None, center=None,
            thread_mm: float = 0.30) -> dict:
    minx, miny, maxx, maxy = pattern.bounds()
    w_mm, h_mm = (maxx - minx) / 10, (maxy - miny) / 10
    counts = {"stitch": 0, "jump": 0, "trim": 0, "color_change": 0}
    short, long_ = 0, 0
    prev = None
    last_kind = None
    for x, y, cmd in pattern.stitches:
        c = cmd & pyembroidery.COMMAND_MASK
        if c in (pyembroidery.STITCH, pyembroidery.TRIM, pyembroidery.COLOR_CHANGE):
            prev_kind, last_kind = last_kind, c
        else:
            prev_kind = last_kind
        if c == pyembroidery.TRIM:
            last_kind = prev_kind  # evaluate against the kind before this command
        if c == pyembroidery.STITCH:
            counts["stitch"] += 1
            if prev is not None:
                d = math.hypot(x - prev[0], y - prev[1]) / 10
                if 0 < d < 0.25:  # (0.1mm rounding in the file format)
                    short += 1
                if d > 7.5:
                    long_ += 1
            prev = (x, y)
        elif c == pyembroidery.JUMP:
            counts["jump"] += 1
            prev = (x, y)
        elif c == pyembroidery.TRIM:
            # the PES encoding flags every jump segment with a trim; count actual cuts
            # (one per gap between stitching), not every flag
            if last_kind != pyembroidery.TRIM:
                counts["trim"] += 1
            last_kind = pyembroidery.TRIM
        elif c == pyembroidery.COLOR_CHANGE:
            counts["color_change"] += 1

    # density: needle penetrations per mm^2 and thread layers
    res = 4  # px per mm
    W, H = int(w_mm * res) + 3, int(h_mm * res) + 3
    pen = np.zeros((H, W), np.float32)
    layers = np.zeros((H, W), np.uint8)
    colors = []
    for rgb, segs, _ in stitch_segments(pattern):
        m = np.zeros((H, W), np.uint8)
        n = 0
        for x0, y0, x1, y1 in segs:
            a = (int((x0 - minx) / 10 * res) + 1, int((y0 - miny) / 10 * res) + 1)
            b = (int((x1 - minx) / 10 * res) + 1, int((y1 - miny) / 10 * res) + 1)
            cv2.line(m, a, b, 1, thickness=2)
            pen[min(H - 1, b[1]), min(W - 1, b[0])] += 1
            n += 1
        layers += m
        t = brother_thread(rgb)
        colors.append({"hex": rgb_to_hex(rgb), "stitches": n, "brother": t["name"],
                       "brother_hex": t["hex"], "brother_delta_e": t["delta_e"]})
    pen_mm = cv2.blur(pen, (res, res)) * res * res  # per mm^2, smoothed over 1mm
    show_through = fabric_show_through(pattern, sewn, center, thread_mm)
    covered = layers > 0
    cover_mm2 = covered.sum() / res ** 2
    stitches = counts["stitch"]
    hw, hh = hoop_mm
    fits = (w_mm <= hw and h_mm <= hh) or (w_mm <= hh and h_mm <= hw)
    return {
        "size_mm": [round(w_mm, 1), round(h_mm, 1)],
        "size_in": [round(w_mm / 25.4, 2), round(h_mm / 25.4, 2)],
        "fits_hoop": bool(fits),
        "stitches": stitches,
        "jumps": counts["jump"],
        "trims": counts["trim"],
        "colors": len(colors),
        "color_changes": counts["color_change"],
        "est_minutes": round(stitches / 650 + counts["color_change"] * 0.5 + counts["trim"] * 0.05, 1),
        "stitched_area_mm2": round(float(cover_mm2), 1),
        "stitches_per_cm2": round(stitches / max(cover_mm2 / 100, 1e-9), 1),
        "max_penetrations_per_mm2": round(float(pen_mm.max()), 1),
        "dense_area_mm2": round(float((pen_mm > 14).sum()) / res ** 2, 1),
        "stacked_area_mm2": round(float((layers >= 3).sum()) / res ** 2, 1),
        "fabric_show_through_pct": show_through,
        "short_stitches": short,
        "long_stitches": long_,
        "threads": colors,
    }


def fabric_show_through(pattern, sewn=None, center=None, thread_mm: float = 0.30) -> float:
    """% of fabric visible inside the areas meant to be stitched (0 = completely full).

    With `sewn` (union of stitched region polygons, mm) and `center` (design centre, mm),
    intentional knockouts and background are excluded exactly. Without them (inspecting an
    arbitrary file) the stitched outline is estimated, which also counts knockouts."""
    from .render import render
    s, pad = 12, 4.0
    im = np.array(render(pattern, px_per_mm=s, fabric="#ff00ff", thread_mm=thread_mm, pad_mm=pad))
    fab = (im[..., 0] > 240) & (im[..., 1] < 20) & (im[..., 2] > 240)
    if sewn is None or center is None:
        area = cv2.morphologyEx((~fab).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((13, 13), np.uint8))
        inner = cv2.erode(area, np.ones((7, 7), np.uint8)).astype(bool)
    else:
        minx, miny, _, _ = pattern.bounds()
        cx, cy = center

        def P(x, y):
            return [int(((x - cx) * 10 - minx + pad * 10) * s / 10), int(((y - cy) * 10 - miny + pad * 10) * s / 10)]
        mask = np.zeros(fab.shape, np.uint8)
        for g in getattr(sewn, "geoms", [sewn]):
            if g.geom_type != "Polygon":
                continue
            cv2.fillPoly(mask, [np.array([P(*c) for c in g.exterior.coords], np.int32)], 1)
            for h in g.interiors:
                cv2.fillPoly(mask, [np.array([P(*c) for c in h.coords], np.int32)], 0)
        inner = cv2.erode(mask, np.ones((3, 3), np.uint8)).astype(bool)
    return round(100 * float((fab & inner).sum()) / max(1, int(inner.sum())), 1)


def warnings(stats: dict, regions, notes) -> list[str]:
    w = list(notes)
    if not stats["fits_hoop"]:
        w.append("Design does NOT fit the configured hoop.")
    if stats["dense_area_mm2"] > 3:
        w.append(f"{stats['dense_area_mm2']}mm² has >14 needle hits/mm² - risk of holes/needle breaks; "
                 "consider larger density_mm or fewer overlapping objects.")
    if stats["stacked_area_mm2"] > 20:
        w.append(f"{stats['stacked_area_mm2']}mm² is covered by 3+ colour layers - stiff/bulletproof patches.")
    if stats.get("stray_stitches", 0) > 0:
        w.append(f"{stats['stray_stitches']} stray stitch(es) - open strays.png and the tiles; "
                 "fix or explain each one before delivering.")
    if stats.get("fabric_show_through_pct", 0) > 2:
        w.append(f"{stats['fabric_show_through_pct']}% fabric shows through inside the design - looks thin; "
                 "lower density_mm (e.g. 0.36).")
    if stats["stitches_per_cm2"] > 400:   # ~2,600 per sq in
        w.append("Overall stitch density is high for the stitched area.")
    if stats["trims"] > 8 * max(1, stats["colors"]):
        w.append(f"{stats['trims']} trims - many small separated pieces; consider min_region_mm2 up or merging colours.")
    if stats["short_stitches"] > 50:
        w.append(f"{stats['short_stitches']} stitches shorter than 0.3mm (thread breaks/nests).")
    tiny = [r for r in regions if r.area_mm2 < 3 and r.kind == "fill"]
    if len(tiny) > 5:
        w.append(f"{len(tiny)} tiny fill regions (<3mm²) - they will look like dots/knots.")
    narrow_satin = [r for r in regions if r.kind == "satin" and r.width_mm < 1.0]
    if narrow_satin:
        w.append(f"{len(narrow_satin)} satin regions narrower than 1mm (r{', r'.join(str(r.id) for r in narrow_satin[:8])}) "
                 "- may disappear; widen the source line or use type: run.")
    for b in stats["threads"]:
        if b["stitches"] < 30:
            w.append(f"Colour {b['hex']} has only {b['stitches']} stitches - a whole thread change for very little; consider merging it.")
    return w


def markdown(stats: dict, regions, warns: list[str], cfg_path: str | None = None) -> str:
    L = ["# Embroidery report", ""]
    L.append(f"- **Size:** {stats['size_mm'][0]} x {stats['size_mm'][1]} mm "
             f"({stats['size_in'][0]} x {stats['size_in'][1]} in) - fits hoop: {'yes' if stats['fits_hoop'] else 'NO'}")
    L.append(f"- **Stitches:** {stats['stitches']:,}  |  colours: {stats['colors']}  |  trims: {stats['trims']}  |  jumps: {stats['jumps']}")
    L.append(f"- **Est. sew time:** ~{stats['est_minutes']} min")
    L.append(f"- **Density:** {stats['stitches_per_cm2']} stitches/cm² of stitched area; "
             f"max {stats['max_penetrations_per_mm2']} hits/mm²; dense area {stats['dense_area_mm2']} mm²; "
             f"3+ layers {stats['stacked_area_mm2']} mm²")
    if "stray_stitches" in stats:
        where = ", ".join(f"({st['x_mm']}, {st['y_mm']}) mm" for st in stats["strays"][:10])
        L.append(f"- **Stray stitches:** {stats['stray_stitches']} (visible stitches running against their "
                 f"neighbours - see strays.png){': ' + where if where else ''}")
    L.append(f"- **Fullness:** {stats.get('fabric_show_through_pct', '?')}% fabric shows through inside the design "
             "meant to be stitched (0-2% = full; knockouts/background not counted)")
    L += ["", "## Threads (sewing order)", "", "| # | colour | stitches | nearest Brother thread |", "|---|---|---|---|"]
    for i, t in enumerate(stats["threads"], 1):
        L.append(f"| {i} | `{t['hex']}` | {t['stitches']:,} | {t['brother']} (`{t['brother_hex']}`, dE {t['brother_delta_e']}) |")
    L += ["", "## Regions", "", "| id | colour | type | angle | area mm² | width mm | notes |", "|---|---|---|---|---|---|---|"]
    for r in regions:
        ang = "" if r.kind in ("satin", "run") or r.angle is None else f"{r.angle:.0f}"
        L.append(f"| r{r.id} | `{rgb_to_hex(r.color)}` | {r.kind} | {ang} | {r.area_mm2:.1f} | {r.width_mm:.1f} | {'; '.join(r.notes)} |")
    L += ["", "## Warnings", ""]
    L += [f"- {w}" for w in warns] or ["- none"]
    L.append("")
    return "\n".join(L)
