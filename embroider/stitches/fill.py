"""Tatami (scan-line) fill with underlay."""
from __future__ import annotations

import math

from shapely import affinity
from shapely.geometry import LineString

from .geom import Pt, Traveler, dist, rotate_pts, travel, resample, rings

# stagger pattern of needle points between rows (fraction of stitch length) - brick pattern
STAGGER = (0.0, 0.5, 0.25, 0.75)


def _row_segments(rot, spacing: float, min_len: float):
    minx, miny, maxx, maxy = rot.bounds
    rows = []
    y = miny + spacing / 2
    while y < maxy:
        inter = rot.intersection(LineString([(minx - 1, y), (maxx + 1, y)]))
        segs = []
        for g in getattr(inter, "geoms", [inter]):
            if g.geom_type == "LineString" and g.length >= min_len:
                xs = [c[0] for c in g.coords]
                segs.append((min(xs), max(xs)))
        rows.append((y, sorted(segs)))
        y += spacing
    return rows


def _sections(rows):
    """Greedy split of row segments into boustrophedon runs that never cross a gap."""
    used = [[False] * len(s) for _, s in rows]
    sections = []
    while True:
        start = None
        for r, (_, segs) in enumerate(rows):
            for k in range(len(segs)):
                if not used[r][k]:
                    start = (r, k)
                    break
            if start:
                break
        if start is None:
            return sections
        r, k = start
        sec = []
        while True:
            used[r][k] = True
            sec.append((r, k))
            if r + 1 >= len(rows):
                break
            a0, a1 = rows[r][1][k]
            best, best_ov = None, 0.0
            for k2, (b0, b1) in enumerate(rows[r + 1][1]):
                if used[r + 1][k2]:
                    continue
                ov = min(a1, b1) - max(a0, b0)
                if ov > best_ov:
                    best, best_ov = k2, ov
            if best is None:
                break
            r, k = r + 1, best
        sections.append(sec)


def _row_points(y, x0, x1, row_idx, stitch_len, min_stitch, reverse):
    off = STAGGER[row_idx % len(STAGGER)] * stitch_len
    pts = [x0]
    k = math.ceil((x0 - off) / stitch_len)
    x = k * stitch_len + off
    while x < x1:
        if x - pts[-1] >= min_stitch and x1 - x >= min_stitch:
            pts.append(x)
        x += stitch_len
    pts.append(x1)
    out = [(px, y) for px in pts]
    return out[::-1] if reverse else out


def fill_paths(poly, angle: float, spacing: float, stitch_len: float,
               start: Pt | None = None, min_stitch: float = 0.3,
               hidden_travel_only: bool = True) -> list[list[Pt]]:
    """Return continuous stitch paths (mm) covering `poly` with rows at `angle` degrees."""
    paths: list[list[Pt]] = []
    parts = list(poly.geoms) if poly.geom_type == "MultiPolygon" else [poly]
    cur = start
    # sew parts nearest-first
    while parts:
        if cur is not None:
            parts.sort(key=lambda p: p.exterior.distance(_P(cur)))
        part = parts.pop(0)
        rot = affinity.rotate(part, -angle, origin=(0, 0))
        rows = _row_segments(rot, spacing, min_stitch)
        secs = _sections(rows)
        if not secs:
            continue
        # convert sections to point lists in rotated space
        runs = []
        for sec in secs:
            pts = []
            for n, (r, k) in enumerate(sec):
                y, segs = rows[r]
                x0, x1 = segs[k]
                pts.extend(_row_points(y, x0, x1, r, stitch_len, min_stitch, reverse=(n % 2 == 1)))
            runs.append(pts)
        # rotate back
        runs = [rotate_pts(r, angle) for r in runs]
        # order runs greedily, allowing reversal
        path: list[Pt] = []
        trav = None
        if len(runs) > 1:
            trav = (Traveler(part, allow_long=False, max_shortcut=1.0) if hidden_travel_only
                    else Traveler(part))
        max_travel = 40.0 if hidden_travel_only else None   # longer -> trim (invisible)
        while runs:
            ref = path[-1] if path else cur
            if ref is None:
                i, rev = 0, False
            else:
                best = None
                for i2, r in enumerate(runs):
                    for rev2 in (False, True):
                        d = dist(ref, r[-1] if rev2 else r[0])
                        if best is None or d < best[0]:
                            best = (d, i2, rev2)
                _, i, rev = best
            run = runs.pop(i)
            if rev:
                run = run[::-1]
            if path:
                route = travel(part, path[-1], run[0], traveler=trav, max_len=max_travel)
                if route is None:
                    paths.append(path)
                    path = []
                else:
                    path.extend(route[:-1])
            path.extend(run)
        if path:
            paths.append(path)
            cur = path[-1]
    return paths


def underlay_paths(poly, angle: float, level: str, start: Pt | None = None) -> list[list[Pt]]:
    """Edge-walk + sparse cross fill that stabilises the fabric before the top fill."""
    if level == "none":
        return []
    inset = poly.buffer(-0.5)
    if inset.is_empty or inset.area < 1.0:
        return []
    out: list[list[Pt]] = []
    # edge walk around the outside (skipped for 'light')
    if level in ("auto", "full"):
        for ring in rings(inset):
            if ring.length < 3:
                continue
            pts = resample(list(ring.coords), 2.5)
            if start is not None:
                # rotate ring so it starts nearest the entry point
                i = min(range(len(pts)), key=lambda j: dist(pts[j], start))
                pts = pts[i:] + pts[1:i + 1]
            out.append(pts)
    spacing = {"light": 3.0, "auto": 2.2, "full": 1.6}[level]
    out += fill_paths(inset, angle + 90, spacing, 3.0, start=out[-1][-1] if out else start,
                      hidden_travel_only=False)
    if level == "full":
        out += fill_paths(inset, angle, 2.5, 3.0, start=out[-1][-1], hidden_travel_only=False)
    return out


def _P(p):
    from shapely.geometry import Point
    return Point(p)
