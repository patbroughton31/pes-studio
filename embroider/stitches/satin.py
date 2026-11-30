"""Satin columns and running/bean stitch, both driven by the shape's medial axis."""
from __future__ import annotations

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from skimage.morphology import skeletonize

from .geom import Pt, dist, polyline_length, resample, unit_normal

_NB = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def skeleton_branches(mask: np.ndarray, px_per_mm: float, offset=(0, 0), poly=None) -> list[list[Pt]]:
    """Medial-axis branches of a mask as polylines in mm, pruned and extended to the tips."""
    m = np.pad(mask.astype(bool), 2)
    dist_t = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, 5)
    skel = skeletonize(m)
    k = np.ones((3, 3), np.uint8)
    k[1, 1] = 0
    nb = cv2.filter2D(skel.astype(np.uint8), -1, k, borderType=cv2.BORDER_CONSTANT)
    nb[~skel] = 0
    junction = skel & (nb >= 3)
    jn, jlab = cv2.connectedComponents(junction.astype(np.uint8), connectivity=8)
    jcent = {}
    for j in range(1, jn):
        ys, xs = np.nonzero(jlab == j)
        jcent[j] = (float(xs.mean()), float(ys.mean()))
    body = skel & ~junction
    n, comp = cv2.connectedComponents(body.astype(np.uint8), connectivity=8)
    H, W = m.shape

    branches = []  # (pts_px, free_start, free_end)
    for c in range(1, n):
        ys, xs = np.nonzero(comp == c)
        pix = set(zip(ys.tolist(), xs.tolist()))
        if not pix:
            continue

        def nbrs(p):
            return [(p[0] + dy, p[1] + dx) for dy, dx in _NB if (p[0] + dy, p[1] + dx) in pix]

        ends = [p for p in pix if len(nbrs(p)) <= 1]
        startp = ends[0] if ends else next(iter(pix))
        order = [startp]
        seen = {startp}
        cur = startp
        while True:
            cand = [q for q in nbrs(cur) if q not in seen]
            if not cand:
                break
            # prefer 4-connected steps to avoid zig-zag shortcuts
            cand.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))
            cur = cand[0]
            seen.add(cur)
            order.append(cur)
        pts = [(float(x), float(y)) for y, x in order]

        def junction_near(p):
            y, x = int(p[1]), int(p[0])
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < H and 0 <= xx < W and jlab[yy, xx]:
                        return jcent[jlab[yy, xx]]
            return None

        js, je = junction_near(pts[0]), junction_near(pts[-1])
        if not ends and js is None and je is None:
            # closed loop (e.g. a frame or ring): no free ends - close it
            pts.append(pts[0])
            branches.append((pts, False, False))
            continue
        if js:
            pts.insert(0, js)
        if je:
            pts.append(je)
        branches.append((pts, js is None, je is None))

    # prune short spurs (a free end hanging off a junction, shorter than the local width)
    kept = []
    for pts, fs, fe in branches:
        L = polyline_length(pts)
        if len(branches) > 1 and (fs != fe):
            jp = pts[-1] if fs else pts[0]
            w = dist_t[min(H - 1, int(jp[1])), min(W - 1, int(jp[0]))]
            if L < 1.3 * w + 2:
                continue
        kept.append((pts, fs, fe))
    if not kept and branches:
        kept = [max(branches, key=lambda b: polyline_length(b[0]))]

    ox, oy = offset
    out = []
    for pts, fs, fe in kept:
        mm = [((x - 2 + ox + 0.5) / px_per_mm, (y - 2 + oy + 0.5) / px_per_mm) for x, y in pts]
        mm = _smooth(mm, 4)
        if poly is not None and len(mm) >= 2:
            # free ends of a centre line hook toward the corners of a squared-off stroke end;
            # cut the hook (about half the stroke width) and extend straight to the edge
            if fs:
                mm = _extend_tip(_cut_hook(mm[::-1], poly), poly)[::-1]
            if fe:
                mm = _extend_tip(_cut_hook(mm, poly), poly)
        if polyline_length(mm) >= 0.4:
            out.append(mm)
    return merge_collinear(out)


def _end_dir(br, at_start: bool, span: float = 2.0):
    """Unit vector pointing away from the junction along the branch."""
    pts = br if at_start else br[::-1]
    p0 = np.array(pts[0])
    acc = 0.0
    q = p0
    for p in pts[1:]:
        acc += dist(tuple(q), p)
        q = np.array(p)
        if acc >= span:
            break
    v = q - p0
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else None


def merge_collinear(branches: list[list[Pt]], tol: float = 1.0, min_cos: float = 0.8) -> list[list[Pt]]:
    """Join branches that continue straight through a junction (letter stems, crossbars)
    so they become one continuous satin column."""
    brs = [list(b) for b in branches]
    changed = True
    while changed and len(brs) > 1:
        changed = False
        best = None
        for i in range(len(brs)):
            for j in range(i + 1, len(brs)):
                for ei in (True, False):
                    for ej in (True, False):
                        pi = brs[i][0] if ei else brs[i][-1]
                        pj = brs[j][0] if ej else brs[j][-1]
                        if dist(pi, pj) > tol:
                            continue
                        di, dj = _end_dir(brs[i], ei), _end_dir(brs[j], ej)
                        if di is None or dj is None:
                            continue
                        c = -float(np.dot(di, dj))   # 1 = perfectly straight through
                        if c >= min_cos and (best is None or c > best[0]):
                            best = (c, i, j, ei, ej)
        if best:
            _, i, j, ei, ej = best
            a = brs[i][::-1] if ei else brs[i]          # a ends at the junction
            b = brs[j] if ej else brs[j][::-1]          # b starts at the junction
            merged = a + b[1:]
            brs = [x for k, x in enumerate(brs) if k not in (i, j)] + [merged]
            changed = True
    return brs


def _smooth(pts: list[Pt], win: int) -> list[Pt]:
    if len(pts) < 2 * win + 1:
        return pts
    a = np.array(pts)
    out = a.copy()
    for i in range(1, len(a) - 1):
        lo, hi = max(0, i - win), min(len(a), i + win + 1)
        out[i] = a[lo:hi].mean(0)
    return [tuple(p) for p in out]


def _cut_hook(pts: list[Pt], poly) -> list[Pt]:
    """Remove the last ~half stroke width of a free end (where the medial axis bends)."""
    from shapely.geometry import Point
    if len(pts) < 4:
        return pts
    probe = pts[max(0, len(pts) - 1 - 8)]
    half = poly.boundary.distance(Point(probe))
    keep_len = polyline_length(pts) - half
    if keep_len <= max(0.6, half):
        return pts
    out, acc = [pts[0]], 0.0
    for a, b in zip(pts, pts[1:]):
        d = dist(a, b)
        if acc + d >= keep_len:
            t = (keep_len - acc) / d if d > 1e-9 else 0
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            break
        out.append(b)
        acc += d
    return out


def _extend_tip(pts: list[Pt], poly) -> list[Pt]:
    """Push the last point of a free end out to just inside the shape boundary."""
    end = np.array(pts[-1])
    back = np.array(pts[max(0, len(pts) - 6)])
    v = end - back
    if np.linalg.norm(v) < 1e-6:
        return pts
    v /= np.linalg.norm(v)
    ray = LineString([tuple(end), tuple(end + v * 8)])
    hit = ray.intersection(poly.boundary)
    if hit.is_empty:
        return pts
    cands = [g for g in getattr(hit, "geoms", [hit]) if g.geom_type == "Point"]
    if not cands:
        return pts
    p = min(cands, key=lambda g: g.distance(Point(end)))
    tip = np.array(p.coords[0]) - v * 0.25
    if np.dot(tip - end, v) > 0.1:
        return pts + [tuple(tip)]
    return pts


def _rung(poly, p: np.ndarray, n: np.ndarray, reach: float):
    line = LineString([tuple(p - n * reach), tuple(p + n * reach)])
    inter = line.intersection(poly)
    if inter.is_empty:
        return None
    pieces = [g for g in getattr(inter, "geoms", [inter]) if g.geom_type == "LineString"]
    if not pieces:
        return None
    P = Point(tuple(p))
    piece = min(pieces, key=lambda g: g.distance(P))
    a, b = np.array(piece.coords[0]), np.array(piece.coords[-1])
    if np.dot(a - p, n) < np.dot(b - p, n):
        a, b = b, a
    return a, b  # a on +n side


def satin_columns(poly, branches: list[list[Pt]], density: float, max_width: float,
                  pull_comp: float, underlay: str):
    """Return (paths, coverage, uncovered polygons) for a satin region."""
    parts: list[tuple[list[Pt], list[Pt]]] = []
    quads = []
    split = []
    for br in branches:
        w = _probe_width(poly, resample(br, 0.5)) if len(br) > 1 else 1.0
        split.extend(split_at_corners(br, span=max(1.0, 0.6 * w)))
    trimmed = trim_junction_ends(split, poly)
    # stubs shorter than ~1.5x their width can only fan; the fill patch under the satin covers them
    keep = [b for b in trimmed if polyline_length(b) >= 1.5 * _probe_width(poly, resample(b, 0.5))]
    branches = _order_branches(keep or trimmed)
    for br in branches:
        center = resample(br, density)
        if len(center) < 2:
            continue
        reach = max_width * 0.9 + 1
        # tangent from a window ~ the stroke width: short windows make rungs wobble
        local_w = _probe_width(poly, center)
        win = max(2, int(round(max(1.2, 0.6 * local_w) / density)))
        rungs = []
        for i, p in enumerate(center):
            p0 = center[max(0, i - win)]
            p1 = center[min(len(center) - 1, i + win)]
            n = unit_normal(p0, p1)
            r = _rung(poly, np.array(p), n, reach)
            if r is not None:
                rungs.append((np.array(p), n, r[0], r[1]))
        if len(rungs) < 2:
            continue
        # clamp outliers (rungs that shoot down a neighbouring branch at junctions)
        ha = np.array([np.linalg.norm(a - p) for p, _, a, _ in rungs])
        hb = np.array([np.linalg.norm(b - p) for p, _, _, b in rungs])
        ma, mb = _running_median(ha, 9), _running_median(hb, 9)
        cols = []
        for (p, n, a, b), da, db, mda, mdb in zip(rungs, ha, hb, ma, mb):
            da = min(da, 1.4 * mda + 0.2)
            db = min(db, 1.4 * mdb + 0.2)
            da += pull_comp / 2
            db += pull_comp / 2
            cols.append((tuple(p + n * da), tuple(p - n * db)))
        for i in range(len(cols) - 1):
            q = Polygon([cols[i][0], cols[i][1], cols[i + 1][1], cols[i + 1][0]])
            if q.is_valid and q.area > 0:
                quads.append(q.buffer(0.05))

        # stitches: underlay forward, top satin back over it
        centre_walk = resample([tuple(r[0]) for r in rungs], 1.8)
        satin = []
        # real satin: a0 b0 a1 b1 ... every stitch crosses the column; a_i->b_i goes straight
        # across, b_i->a_(i+1) steps forward. `density` = spacing of needle points on one side
        # (the usual "satin spacing"); threads lie density/2 apart -> smooth parallel look.
        for a, b in cols:
            satin.extend([a, b])
        widths = np.array([dist(a, b) for a, b in cols])
        if underlay == "none":
            parts.append(([], satin))
        elif underlay in ("full",) or (underlay == "auto" and np.median(widths) > 3.0):
            zig = []
            inset = 0.45
            for i in range(0, len(rungs), max(1, int(round(1.8 / density)))):
                p, n, _, _ = rungs[i]
                da = max(0.0, ha[i] - inset)
                db = max(0.0, hb[i] - inset)
                zig.extend([tuple(p + n * da), tuple(p - n * db)])
            # centre walk forward, zigzag back, satin forward
            parts.append((centre_walk + zig[::-1], satin))
        else:
            parts.append((centre_walk, satin[::-1]))
    if len(parts) == 1:
        passes_all = [parts[0][0] + parts[0][1]]
    else:
        # all underlay first, then every satin column, so travel between columns
        # runs over underlay (hidden) instead of over finished satin
        passes_all = [u for u, _ in parts if u]
        tops = [t for _, t in parts if t]
        pos = passes_all[-1][-1] if passes_all else None
        while tops:
            if pos is None:
                t = tops.pop(0)
            else:
                i, rev = min(((i, r) for i in range(len(tops)) for r in (False, True)),
                             key=lambda ir: dist(pos, tops[ir[0]][-1] if ir[1] else tops[ir[0]][0]))
                t = tops.pop(i)
                t = t[::-1] if rev else t
            passes_all.append(t)
            pos = t[-1]
    cover = 0.0
    gaps = poly
    if quads:
        covered = unary_union(quads)
        cover = covered.intersection(poly).area / max(poly.area, 1e-9)
        gaps = poly.difference(covered.buffer(0.1))
    gap_parts = [g for g in getattr(gaps, "geoms", [gaps])
                 if g.geom_type == "Polygon" and g.area >= 0.25 and g.buffer(-0.15).area > 0]
    return _join(passes_all), cover, gap_parts


def run_paths(branches: list[list[Pt]], run_len: float, bean: bool = True) -> list[list[Pt]]:
    out = []
    for br in _order_branches(branches):
        pts = resample(br, run_len)
        if bean and len(pts) > 1:
            b = [pts[0]]
            for i in range(1, len(pts)):
                b.extend([pts[i], pts[i - 1], pts[i]])
            pts = b
        out.append(pts)
    return _join(out)


def trim_junction_ends(branches: list[list[Pt]], poly, touch: float = 0.8) -> list[list[Pt]]:
    """Stop a column that ends ON another column at that column's edge.

    Otherwise its last satin stitches lie across the other column and show as crossed
    threads at every T-junction (and at split corners). The small square left at a corner
    is covered by the fill patch laid under the satin."""
    from shapely.geometry import LineString, Point
    from shapely.ops import substring
    lines = [LineString(b) if len(b) > 1 else None for b in branches]
    out = []
    for i, b in enumerate(branches):
        if lines[i] is None:
            continue
        L = lines[i].length
        s0, s1 = 0.0, L
        for at_start in (True, False):
            end = Point(b[0] if at_start else b[-1])
            hit = False
            for j in range(len(branches)):
                if j == i or lines[j] is None or lines[j].distance(end) > touch:
                    continue
                ends_j = (Point(branches[j][0]), Point(branches[j][-1]))
                if min(e.distance(end) for e in ends_j) <= touch:
                    # end meets end (a corner): trim only one of the pair, the other
                    # runs through and covers the corner
                    if i > j:
                        hit = True
                else:
                    hit = True     # T-junction: this column stops at the other's edge
            if not hit:
                continue
            cut = max(0.0, poly.boundary.distance(end) - 0.15)
            if at_start:
                s0 = min(cut, L)
            else:
                s1 = max(L - cut, 0.0)
        if s1 - s0 < 0.6:
            continue   # nothing left of this stub: the other column covers it
        out.append(list(substring(lines[i], s0, s1).coords))
    return out or branches


def split_at_corners(br: list[Pt], max_turn: float = 50.0, span: float = 1.0) -> list[list[Pt]]:
    """Split a centre line where it turns sharply. A satin column bent round a sharp corner
    fans and crosses itself; two straight columns meeting at the corner sew cleanly
    (the corner square is covered by the gap patch under the satin)."""
    pts = resample(br, 0.25)
    if len(pts) < 9:
        return [br]
    a = np.array(pts)
    k = max(2, int(span / 0.25))
    turn = np.zeros(len(a))
    for i in range(k, len(a) - k):
        v1, v2 = a[i] - a[i - k], a[i + k] - a[i]
        n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2)
        if n1 > 1e-9 and n2 > 1e-9:
            c = np.clip(np.dot(v1, v2) / (n1 * n2), -1, 1)
            turn[i] = np.degrees(np.arccos(c))
    cuts = []
    i = 0
    while i < len(a):
        if turn[i] > max_turn:
            j = i
            while j + 1 < len(a) and turn[j + 1] > max_turn:
                j += 1
            cuts.append(int(np.argmax(turn[i:j + 1])) + i)
            i = j + 1
        else:
            i += 1
    if not cuts:
        return [br]
    out, start = [], 0
    for c in cuts:
        if c - start >= 3:
            out.append(pts[start:c + 1])
        start = c
    if len(pts) - start >= 3:
        out.append(pts[start:])
    return out or [br]


def _order_branches(branches):
    rest = [list(b) for b in branches if len(b) >= 2]
    if not rest:
        return []
    rest.sort(key=lambda b: -polyline_length(b))
    out = [rest.pop(0)]
    while rest:
        end = out[-1][-1]
        best = min(((dist(end, b[0]), i, False) for i, b in enumerate(rest)),
                   default=None)
        best_r = min(((dist(end, b[-1]), i, True) for i, b in enumerate(rest)), default=None)
        d, i, rev = min(best, best_r)
        b = rest.pop(i)
        out.append(b[::-1] if rev else b)
    return out


def _join(passes, gap: float = 1.0):
    """Concatenate passes whose ends touch; otherwise keep them as separate paths."""
    out = []
    for p in passes:
        if not p:
            continue
        if out and dist(out[-1][-1], p[0]) <= gap:
            out[-1].extend(p)
        else:
            out.append(list(p))
    return out


def _probe_width(poly, center) -> float:
    from shapely.geometry import Point
    samples = center[:: max(1, len(center) // 15)]
    d = [poly.boundary.distance(Point(p)) for p in samples]
    return 2 * float(np.median(d)) if d else 2.0


def _running_median(v: np.ndarray, win: int) -> np.ndarray:
    h = win // 2
    return np.array([np.median(v[max(0, i - h):i + h + 1]) for i in range(len(v))])
