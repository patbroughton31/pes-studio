"""Small geometry helpers shared by the stitch generators."""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import substring

Pt = tuple[float, float]


def dist(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def resample(points: list[Pt], step: float, keep_ends: bool = True) -> list[Pt]:
    """Place points every `step` mm along a polyline (always keeps first & last)."""
    if len(points) < 2:
        return list(points)
    line = LineString(points)
    L = line.length
    if L < 1e-6:
        return [points[0]]
    n = max(1, int(math.ceil(L / step)))
    out = [tuple(line.interpolate(L * i / n).coords[0]) for i in range(n + 1)]
    return out


def polyline_length(points: list[Pt]) -> float:
    return sum(dist(points[i], points[i + 1]) for i in range(len(points) - 1))


def rings(poly):
    geoms = poly.geoms if poly.geom_type == "MultiPolygon" else [poly]
    out = []
    for g in geoms:
        out.append(g.exterior)
        out.extend(g.interiors)
    return out


def boundary_path(poly, a: Pt, b: Pt, tol: float = 0.6) -> list[Pt] | None:
    """Shortest walk from a to b along a ring of poly, if both lie on the same ring."""
    pa, pb = Point(a), Point(b)
    for ring in rings(poly):
        if ring.distance(pa) > tol or ring.distance(pb) > tol:
            continue
        line = LineString(ring.coords)
        L = line.length
        da, db = line.project(pa), line.project(pb)
        fwd = (db - da) % L
        if fwd <= L / 2:
            seg = _wrap_substring(line, da, da + fwd)
        else:
            seg = _wrap_substring(line, db, db + (L - fwd))[::-1]
        return [a] + seg + [b]
    return None


def _wrap_substring(line: LineString, s: float, e: float) -> list[Pt]:
    L = line.length
    if e <= L:
        return list(substring(line, s, e).coords)
    return list(substring(line, s, L).coords) + list(substring(line, 0, e - L).coords)


class Traveler:
    """Shortest stitchable routes inside a polygon (visibility graph over its inset outline).

    Used to hop between fill sections without trimming. Built once per shape.
    """

    def __init__(self, poly, max_nodes: int = 700, max_shortcut: float = 3.0, allow_long: bool = True):
        """max_shortcut: straight hops across the interior longer than this are not allowed,
        so travel hugs the outline (where fill row-ends hide it) instead of cutting
        visible diagonals over finished stitching."""
        import shapely
        from scipy.sparse.csgraph import shortest_path

        self.container = poly.buffer(0.12)
        shapely.prepare(self.container)
        inset = poly.buffer(-0.3)
        if inset.is_empty:
            inset = poly
        tol = 0.15
        while True:
            nodes, ring_edges = [], []
            for ring in rings(inset.simplify(tol)):
                pts = list(ring.coords)[:-1]
                base = len(nodes)
                nodes.extend(pts)
                ring_edges += [(base + k, base + (k + 1) % len(pts)) for k in range(len(pts))]
            if len(nodes) <= max_nodes:
                break
            tol *= 1.6
        self.max_shortcut = max_shortcut
        self.allow_long = allow_long
        self.nodes = np.array(nodes, float).reshape(-1, 2)
        n = len(self.nodes)
        self.D = np.zeros((0, 0))
        self.pred = None
        if n == 0:
            return
        ii, jj = np.triu_indices(n, 1)
        segs = np.stack([self.nodes[ii], self.nodes[jj]], axis=1)
        ok = shapely.contains(self.container, shapely.linestrings(segs)) if len(segs) else np.array([], bool)
        W = np.full((n, n), np.inf)
        np.fill_diagonal(W, 0)
        lens = np.linalg.norm(segs[:, 0] - segs[:, 1], axis=1) if len(segs) else np.array([])
        # long interior hops: allowed at 3x cost (underlay, which gets covered), or
        # forbidden (top fill: a hop over finished stitching stays visible -> trim instead)
        cost = np.where(lens <= max_shortcut, lens, lens * 3.0 if allow_long else np.inf)
        ok &= np.isfinite(cost)
        W[ii[ok], jj[ok]] = cost[ok]
        W[jj[ok], ii[ok]] = cost[ok]
        for a_, b_ in ring_edges:   # walking along the outline is always allowed
            d_ = float(np.linalg.norm(self.nodes[a_] - self.nodes[b_]))
            W[a_, b_] = W[b_, a_] = min(W[a_, b_], d_)
        G = np.where(np.isinf(W), 0, W)
        self.D, self.pred = shortest_path(G, directed=False, return_predecessors=True)

    def _visible(self, p) -> np.ndarray:
        import shapely
        if len(self.nodes) == 0:
            return np.zeros(0, bool)
        segs = np.stack([np.repeat([p], len(self.nodes), 0), self.nodes], axis=1)
        return shapely.contains(self.container, shapely.linestrings(segs))

    def route(self, a: Pt, b: Pt, max_len: float | None = None) -> list[Pt] | None:
        path = self._route(a, b)
        if path is not None and max_len is not None and polyline_length(path) > max_len:
            return None
        return path

    def _route(self, a: Pt, b: Pt) -> list[Pt] | None:
        import shapely
        if dist(a, b) <= self.max_shortcut and shapely.contains(self.container, LineString([a, b])):
            return [a, b]
        if len(self.nodes) == 0:
            return None
        va, vb = self._visible(a), self._visible(b)
        if not va.any() or not vb.any():
            return None
        ms = self.max_shortcut

        long_cost = 3.0 if self.allow_long else np.inf
        attach = max(ms, 3.0)   # first/last hop onto the outline path runs along row ends

        def cost(p, vis):
            d = np.linalg.norm(self.nodes - np.array(p), axis=1)
            return np.where(vis, np.where(d <= attach, d, long_cost * d), np.inf)

        da, db = cost(a, va), cost(b, vb)
        tot = da[:, None] + self.D + db[None, :]
        i, j = np.unravel_index(np.argmin(tot), tot.shape)
        if not np.isfinite(tot[i, j]):
            return None
        chain = [j]
        while chain[-1] != i:
            k = self.pred[i, chain[-1]]
            if k < 0:
                return None
            chain.append(k)
        chain.reverse()
        return [a] + [tuple(self.nodes[k]) for k in chain] + [b]


def travel(poly, a: Pt, b: Pt, step: float = 2.5, traveler: "Traveler | None" = None,
           max_len: float | None = None) -> list[Pt] | None:
    """Stitchable route from a to b hidden inside the shape, or None to jump."""
    if dist(a, b) < 0.05:
        return [b]
    traveler = traveler or Traveler(poly)
    path = traveler.route(a, b, max_len=max_len)
    if path is None:
        return None
    return resample_polyline_keep_corners(path, step)[1:]


def resample_polyline_keep_corners(points: list[Pt], step: float) -> list[Pt]:
    out = [points[0]]
    for i in range(1, len(points)):
        seg = resample([points[i - 1], points[i]], step)
        out.extend(seg[1:])
    return dedupe(out, 0.2)


def dedupe(points: list[Pt], min_d: float) -> list[Pt]:
    if not points:
        return points
    out = [points[0]]
    for p in points[1:]:
        if dist(out[-1], p) >= min_d:
            out.append(p)
    if len(points) > 1 and out[-1] != points[-1] and dist(out[-1], points[-1]) > 1e-6:
        if len(out) > 1 and dist(out[-1], points[-1]) < min_d:
            out[-1] = points[-1]
        else:
            out.append(points[-1])
    return out


def rotate_pts(points, angle_deg: float):
    t = math.radians(angle_deg)
    c, s = math.cos(t), math.sin(t)
    return [(x * c - y * s, x * s + y * c) for x, y in points]


def unit_normal(p0: Pt, p1: Pt) -> np.ndarray:
    v = np.array([p1[0] - p0[0], p1[1] - p0[1]], float)
    n = np.linalg.norm(v)
    if n < 1e-9:
        return np.array([0.0, 1.0])
    v /= n
    return np.array([-v[1], v[0]])
