"""Tatami (scan-line) fill with underlay."""
from __future__ import annotations

import math

from shapely import affinity
from shapely.geometry import LineString

from .geom import (Pt, Traveler, boundary_path, dist, polyline_length, resample,
                   resample_polyline_keep_corners, rings, rotate_pts, travel, visible_length)

MAX_VISIBLE_TRAVEL_MM = 1.5   # travel showing on finished stitching beyond this -> trim


def _covered(parts):
    import shapely
    from shapely.ops import unary_union
    if not parts:
        from shapely.geometry import Polygon
        return Polygon()
    g = unary_union(parts)
    shapely.prepare(g)
    return g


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
        # each section can be sewn 4 ways: from its first or last row, starting at either end
        def make(sec, rev_order, flip):
            rows_ = sec[::-1] if rev_order else sec
            pts = []
            for n, (r, k) in enumerate(rows_):
                y, segs = rows[r]
                x0, x1 = segs[k]
                row = _row_points(y, x0, x1, r, stitch_len, min_stitch, reverse=((n % 2 == 1) != flip))
                if pts and dist(pts[-1], row[0]) > max(1.6 * spacing, 0.8):
                    # row-to-row link: follow the outline, never cut across a concave edge
                    link = boundary_path(rot, pts[-1], row[0])
                    if link is not None and len(link) > 2:
                        pts.extend(resample_polyline_keep_corners(link, min(stitch_len, 2.0))[1:-1])
                pts.extend(row)
            return rotate_pts(pts, angle)

        runs = [[make(sec, ro, fl) for ro in (False, True) for fl in (False, True)] for sec in secs]
        # order runs greedily, allowing reversal
        path: list[Pt] = []
        trav = Traveler(part) if len(runs) > 1 else None
        sewn_parts: list = []        # finished top stitching (travel must not show on it)
        while runs:
            ref = path[-1] if path else cur
            cands = sorted(((dist(ref, v[0]) if ref is not None else 0.0, i2, vi)
                            for i2, variants in enumerate(runs) for vi, v in enumerate(variants)),
                           key=lambda c: c[0])
            choice, route = None, None
            if path:
                covered = _covered(sewn_parts) if hidden_travel_only else None
                best = None
                for d0, i2, vi in cands[:12]:
                    target = runs[i2][vi][0]
                    rt = travel(part, path[-1], target, traveler=trav, covered=covered,
                                max_visible=MAX_VISIBLE_TRAVEL_MM if hidden_travel_only else None)
                    if rt is None:
                        continue
                    L = polyline_length([path[-1]] + rt)
                    vis = visible_length([path[-1]] + rt, covered) if covered is not None else 0.0
                    score = L + 20 * vis
                    if best is None or score < best[0]:
                        best = (score, i2, vi, rt)
                if best is not None:
                    _, i2, vi, route = best
                    choice = (i2, vi)
            if choice is None:
                _, i2, vi = cands[0]
                choice = (i2, vi)
            i, vi = choice
            run = runs.pop(i)[vi]
            if path:
                if route is None:
                    paths.append(path)       # nothing hidden reaches it: trim
                    path = []
                else:
                    path.extend(route[:-1])
            path.extend(run)
            if hidden_travel_only and len(run) > 1:
                sewn_parts.append(LineString(run).buffer(spacing * 0.75))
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
