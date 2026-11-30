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
    """Stitchable routes inside a polygon, for hopping between stitch sections without trims.

    Graph = the shape's (slightly inset) outline plus short straight hops across the interior.
    When `covered` (area already sewn) is given, travel over it is heavily penalised: a
    travel run sewn on top of finished stitching shows as a stray line, while one through
    not-yet-sewn area is hidden by the stitching that follows. Routes that would still show
    more than `max_visible` mm are refused, so the caller trims instead.
    """

    COVERED_PENALTY = 25.0

    def __init__(self, poly, max_nodes: int = 700, max_shortcut: float = 3.0, allow_long: bool = True):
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
        self.E = np.zeros((0, 3))       # i, j, base cost
        self.D, self.pred = np.zeros((0, 0)), None
        if n == 0:
            return
        ii, jj = np.triu_indices(n, 1)
        segs = np.stack([self.nodes[ii], self.nodes[jj]], axis=1)
        lens = np.linalg.norm(segs[:, 0] - segs[:, 1], axis=1)
        cand = (lens <= max_shortcut) | allow_long
        ok = np.zeros(len(segs), bool)
        if cand.any():
            ok[cand] = shapely.contains(self.container, shapely.linestrings(segs[cand]))
        cost = np.where(lens <= max_shortcut, lens, lens * 3.0)
        edges = {(int(i), int(j)): float(c) for i, j, c in zip(ii[ok], jj[ok], cost[ok])}
        for a_, b_ in ring_edges:   # walking along the outline is always allowed
            key = (min(a_, b_), max(a_, b_))
            d_ = float(np.linalg.norm(self.nodes[a_] - self.nodes[b_]))
            edges[key] = min(edges.get(key, np.inf), d_)
        self.E = np.array([(i, j, c) for (i, j), c in edges.items()], float).reshape(-1, 3)
        W = np.zeros((n, n))
        W[self.E[:, 0].astype(int), self.E[:, 1].astype(int)] = self.E[:, 2]
        W[self.E[:, 1].astype(int), self.E[:, 0].astype(int)] = self.E[:, 2]
        self.D, self.pred = shortest_path(W, directed=False, return_predecessors=True)

    def _visible(self, p) -> np.ndarray:
        import shapely
        if len(self.nodes) == 0:
            return np.zeros(0, bool)
        segs = np.stack([np.repeat([p], len(self.nodes), 0), self.nodes], axis=1)
        return shapely.contains(self.container, shapely.linestrings(segs))

    def _attach_cost(self, p, vis):
        d = np.linalg.norm(self.nodes - np.array(p), axis=1)
        attach = max(self.max_shortcut, 3.0)
        far = 3.0 * d if self.allow_long else np.inf
        return np.where(vis, np.where(d <= attach, d, far), np.inf)

    def route(self, a: Pt, b: Pt, max_len: float | None = None, covered=None,
              max_visible: float | None = None) -> list[Pt] | None:
        path = self._route(a, b) if covered is None else self._route_covered(a, b, covered)
        if path is None:
            return None
        if max_len is not None and polyline_length(path) > max_len:
            return None
        if covered is not None and max_visible is not None and visible_length(path, covered) > max_visible:
            return None
        return path

    def _direct_ok(self, a, b) -> bool:
        import shapely
        return dist(a, b) <= self.max_shortcut and shapely.contains(self.container, LineString([a, b]))

    def _route(self, a: Pt, b: Pt) -> list[Pt] | None:
        if self._direct_ok(a, b):
            return [a, b]
        if len(self.nodes) == 0:
            return None
        va, vb = self._visible(a), self._visible(b)
        if not va.any() or not vb.any():
            return None
        da, db = self._attach_cost(a, va), self._attach_cost(b, vb)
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

    def _route_covered(self, a: Pt, b: Pt, covered) -> list[Pt] | None:
        import shapely
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        n = len(self.nodes)
        pts = np.vstack([self.nodes, [a], [b]]) if n else np.array([a, b], float)
        A, B = n, n + 1
        rows, cols, w = [], [], []

        def add(i, j, base):
            rows.append(i); cols.append(j); w.append(base)

        for i, j, c in self.E:
            add(int(i), int(j), c)
        if n:
            for src, p in ((A, a), (B, b)):
                ac = self._attach_cost(p, self._visible(p))
                for k in np.nonzero(np.isfinite(ac))[0]:
                    add(src, int(k), float(ac[k]))
        if self._direct_ok(a, b) or (self.allow_long and shapely.contains(self.container, LineString([a, b]))):
            d = dist(a, b)
            add(A, B, d if d <= self.max_shortcut else 3 * d)
        if not rows:
            return None
        rows, cols, w = np.array(rows), np.array(cols), np.array(w, float)
        # penalise the part of each edge lying on finished stitching (3 sample points)
        frac = np.zeros(len(rows))
        for t in (0.2, 0.5, 0.8):
            q = pts[rows] * (1 - t) + pts[cols] * t
            frac += shapely.contains_xy(covered, q[:, 0], q[:, 1])
        frac /= 3.0
        w = w * (1 + frac * self.COVERED_PENALTY) + 1e-9
        g = coo_matrix((np.r_[w, w], (np.r_[rows, cols], np.r_[cols, rows])), shape=(n + 2, n + 2)).tocsr()
        dmat, pred = dijkstra(g, directed=False, indices=A, return_predecessors=True)
        if not np.isfinite(dmat[B]):
            return None
        chain = [B]
        while chain[-1] != A:
            k = pred[chain[-1]]
            if k < 0:
                return None
            chain.append(int(k))
        chain.reverse()
        return [tuple(pts[k]) for k in chain]


def visible_length(path: list[Pt], covered, step: float = 0.25) -> float:
    """mm of a travel path that would lie on top of already-finished stitching."""
    import shapely
    if len(path) < 2:
        return 0.0
    dense = resample_polyline_keep_corners(path, step)
    a, b = np.array(dense[:-1]), np.array(dense[1:])
    mid = (a + b) / 2
    seg = np.linalg.norm(b - a, axis=1)
    return float(seg[shapely.contains_xy(covered, mid[:, 0], mid[:, 1])].sum())


def travel(poly, a: Pt, b: Pt, step: float = 2.5, traveler: "Traveler | None" = None,
           max_len: float | None = None, covered=None, max_visible: float | None = None) -> list[Pt] | None:
    """Stitchable route from a to b hidden inside the shape, or None to jump."""
    if dist(a, b) < 0.05:
        return [b]
    traveler = traveler or Traveler(poly)
    path = traveler.route(a, b, max_len=max_len, covered=covered, max_visible=max_visible)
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
