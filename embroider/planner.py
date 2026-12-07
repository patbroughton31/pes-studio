"""Decide stitch types, generate stitches per region, order colours and connect everything."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from .config import Config
from .regions import Region, principal_angle
from .stitches.fill import fill_paths, underlay_paths
from .stitches.geom import Pt, Traveler, dist, resample, resample_polyline_keep_corners, rings
from .stitches.satin import run_paths, satin_columns, skeleton_branches
from .threads import delta_e, hex_to_rgb, to_lab

AUTO_ANGLES = (45.0, 135.0, 15.0, 105.0, 75.0, 165.0)


@dataclass
class Block:
    color: tuple                     # thread rgb
    ops: list = field(default_factory=list)    # ("stitch"|"jump"|"trim", (x, y))
    region_ids: list[int] = field(default_factory=list)


@dataclass
class Plan:
    blocks: list[Block]
    width_mm: float
    height_mm: float
    notes: list[str]


def _override_for(region: Region, cfg: Config) -> dict:
    o = {}
    for key, val in cfg.overrides.items():
        if key.startswith("#"):
            if delta_e(hex_to_rgb(key), region.color) < 20:
                o.update(val)
    o.update(cfg.overrides.get(f"r{region.id}", {}))
    return o


def best_fill_angle(poly, prefer: float = 45.0, grid: bool = False) -> float:
    """Pick a row angle that meets the outline as steeply as possible.

    Rows running nearly parallel to a long edge end in long stair-steps and loose
    stitches along that edge, which is what makes fills look ragged."""
    segs = []
    for ring in rings(poly):
        c = np.asarray(ring.coords)
        d = np.diff(c, axis=0)
        segs.append(d)
    if not segs:
        return prefer
    d = np.concatenate(segs)
    lens = np.hypot(d[:, 0], d[:, 1])
    phis = np.arctan2(d[:, 1], d[:, 0])
    scores = {}
    for a in ((0, 45, 90, 135) if grid else range(0, 180, 5)):
        t = np.radians(a)
        par = np.abs(np.cos(phis - t)) ** 6          # ~1 only when nearly parallel
        score = float((lens * par).sum()) / max(lens.sum(), 1e-9)
        diff = min(abs(a - prefer) % 180, 180 - abs(a - prefer) % 180)
        scores[a] = score + 0.002 * diff / 90       # tie-break toward the preferred angle
    best_edge = min(scores.values())
    ok = [a for a, sc in scores.items() if sc <= best_edge + 0.04]
    if len(ok) == 1:
        return float(ok[0])
    # among angles that keep edges clean, prefer the fewest fill sections:
    # every extra section is a hidden travel or a trim
    from .stitches.fill import _row_segments, _sections
    from shapely import affinity
    best, best_key = None, None
    for a in sorted(ok, key=lambda a: scores[a])[:8]:
        rot = affinity.rotate(poly, -a, origin=(0, 0))
        n_sec = len(_sections(_row_segments(rot, 0.8, 0.3)))
        key = (n_sec, scores[a])
        if best_key is None or key < best_key:
            best, best_key = float(a), key
    return best


def classify(regions: list[Region], cfg: Config) -> None:
    color_idx = {}
    for r in regions:
        o = _override_for(r, cfg)
        if "type" in o:
            r.kind = o["type"]
            r.notes.append("type from override")
        elif r.width_mm <= cfg.run_max_width_mm:
            r.kind = "run"
        elif (r.max_width_mm <= cfg.satin_max_width_mm and r.width_mm <= cfg.satin_max_width_mm * 0.85
              and r.width_cv <= 0.22):
            r.kind = "satin"   # even-width strokes only; blobs (birds, counters) look better filled
        else:
            r.kind = "fill"
        for k in ("stitch_len_mm", "underlay", "edge_run", "density_mm", "satin_density_mm", "pull_comp_mm"):
            if k in o:
                r.params[k] = o[k]
        # small irregular silhouettes (birds, animals, leaves): tatami blurs them into blobs.
        # Short stitches along the long axis, no underlay, and a running outline keep the shape
        if (r.kind == "fill" and 8 < r.area_mm2 < 60 and r.width_cv > 0.22 and "type" not in o
                and not r.params.get("no_silhouette_rule")):
            r.params.setdefault("stitch_len_mm", 2.0)
            r.params.setdefault("underlay", "none")
            r.params.setdefault("edge_run", True)
            if "angle" not in o:
                ang, _ = principal_angle(r.mask)
                r.angle = round(ang / 5) * 5
                r.notes.append("small silhouette: short stitches, outline")
                continue
        if "angle" in o:
            r.angle = float(o["angle"])
        elif cfg.fill_angle is not None:
            r.angle = float(cfg.fill_angle)
        else:
            ci = color_idx.setdefault(r.label, len(color_idx))
            r.angle = best_fill_angle(r.poly, prefer=AUTO_ANGLES[ci % len(AUTO_ANGLES)],
                                      grid=cfg.grid_angles)


def _thread_color(region: Region, cfg: Config) -> tuple:
    o = _override_for(region, cfg)
    return hex_to_rgb(o["thread"]) if "thread" in o else region.color


def region_paths(r: Region, cfg: Config, start: Pt | None) -> list[list[Pt]]:
    """All stitch paths for one region, joined by hidden travel runs where possible."""
    raw, first_top = _region_paths(r, cfg, start)
    paths = [p for p in raw if p]
    first_top = min(first_top, len(paths))
    if len(paths) < 2:
        return paths
    shape = r.poly.buffer(cfg.pull_comp_mm / 2)
    trav = Traveler(shape)
    top_sewn: list = []          # buffers of top stitching already placed
    out = [list(paths[0])]
    if first_top == 0:
        top_sewn.append(_sewn_area(paths[0]))
    for i, p in enumerate(paths[1:], start=1):
        a, b = out[-1][-1], p[0]
        if dist(a, b) <= 1.2:
            route = [a, b]
        elif i > first_top:   # top stitching already sewn: travel must stay hidden
            from .stitches.fill import MAX_VISIBLE_TRAVEL_MM, _covered
            route = trav.route(a, b, covered=_covered(top_sewn), max_visible=MAX_VISIBLE_TRAVEL_MM)
        else:
            route = trav.route(a, b)
        if route is None:
            out.append(list(p))
        else:
            if len(route) > 2:
                out[-1].extend(resample_polyline_keep_corners(route, 2.5)[1:-1])
            out[-1].extend(p)
        if i >= first_top:
            top_sewn.append(_sewn_area(p))
    return out


def _sewn_area(path):
    from shapely.geometry import LineString, Point
    return LineString(path).buffer(0.3) if len(path) > 1 else Point(path[0]).buffer(0.3)


def _region_paths(r: Region, cfg: Config, start: Pt | None) -> tuple[list[list[Pt]], int]:
    """(paths, index of the first top-stitching path; earlier ones get covered)."""
    poly = r.poly
    if r.kind == "skip":
        return [], 0
    if "paths" in r.params:          # pre-built stitching (e.g. single-stroke lettering)
        return [list(p) for p in r.params["paths"]], 0
    if r.kind in ("satin", "run"):
        branches = skeleton_branches(r.mask, cfg.px_per_mm, r.offset, poly)
        if r.kind == "run":
            if branches:
                return run_paths(branches, cfg.run_len_mm, bean=True), 0
            r.kind = "fill"
        else:
            paths, cover, gaps = satin_columns(
                poly, branches, r.params.get("satin_density_mm", cfg.satin_density_mm),
                cfg.satin_max_width_mm, r.params.get("pull_comp_mm", cfg.pull_comp_mm),
                r.params.get("underlay", cfg.underlay))
            if paths and cover >= 0.82:
                paths = _start_near(paths, start)
                # small fill patches under the satin where the columns leave holes (junctions, corners)
                patches = []
                pos = start
                for g in gaps:
                    pp = fill_paths(g.buffer(0.2), (r.angle or 45.0), cfg.density_mm, 2.0,
                                    start=pos, min_stitch=cfg.min_stitch_mm)
                    patches += pp
                    if pp:
                        pos = pp[-1][-1]
                if gaps:
                    r.notes.append(f"{len(gaps)} satin gap patch(es)")
                return patches + paths, len(patches)
            r.notes.append(f"satin coverage {cover:.0%} too low -> fill")
            r.kind = "fill"
    # fill
    pc = r.params.get("pull_comp_mm", cfg.pull_comp_mm)
    grown = poly.buffer(pc / 2, join_style="mitre")
    out = []
    level = cfg.underlay
    if cfg.underlay in ("auto", "full"):
        if r.width_mm < 3.0 or r.area_mm2 < 15:
            level = "none"       # narrow shapes: underlay pokes out at the tips
        elif r.area_mm2 < 40 and cfg.underlay == "auto":
            level = "light"
    level = r.params.get("underlay", level)
    out += underlay_paths(poly, r.angle or 45.0, level, start)
    first_top = len(out)
    out += fill_paths(grown, r.angle or 45.0, r.params.get("density_mm", cfg.density_mm),
                      r.params.get("stitch_len_mm", cfg.stitch_len_mm),
                      start=out[-1][-1] if out else start, min_stitch=cfg.min_stitch_mm)
    if r.params.get("edge_run", cfg.edge_run):
        # on the finished edge (the pull-compensated outline), not inside it: an outline
        # sitting inside the fill shows as a second line
        for ring in rings(poly.buffer(max(0.0, pc / 2 - 0.1), join_style="round")):
            out.append(resample(list(ring.coords), 2.0))
    return out, first_top


def _start_near(paths, start):
    """Satin paths are layered (underlay first, top satin after). Reversing the sequence to
    start nearer the needle would sew the underlay ON TOP of the satin, so never reverse."""
    return paths


def color_order(groups: dict, regions_by_label: dict, cfg: Config) -> list:
    keys = list(groups)

    def score(k):
        regs = regions_by_label[k]
        area = sum(r.area_mm2 for r in regs)
        thin = sum(r.area_mm2 for r in regs if r.kind in ("satin", "run")) / max(area, 1e-9)
        L = to_lab(np.array([k]))[0][0]
        outline_like = thin > 0.6 and L < 40
        return (outline_like, -area)

    keys.sort(key=score)
    if cfg.color_order:
        wanted = [hex_to_rgb(h) for h in cfg.color_order]
        first = []
        for w in wanted:
            best = min(keys, key=lambda k: delta_e(k, w), default=None)
            if best is not None and best not in first and delta_e(best, w) < 25:
                first.append(best)
        keys = first + [k for k in keys if k not in first]
    return keys


def _tie(path: list[Pt], at_end: bool) -> list[Pt]:
    if len(path) < 2:
        return []
    if at_end:
        p, q = path[-1], path[-2]
    else:
        p, q = path[0], path[1]
    d = dist(p, q)
    if d < 1e-6:
        return []
    v = ((q[0] - p[0]) / d, (q[1] - p[1]) / d)
    t = (p[0] + v[0] * 0.5, p[1] + v[1] * 0.5)
    return [t, p, t, p] if at_end else [p, t, p, t, p]


def absorb_regions(regions: list[Region]) -> None:
    """type: absorb -> the region disappears into the neighbour it shares most edge with
    (e.g. text too small to sew becomes part of the banner behind it)."""
    for r in regions:
        if r.kind != "absorb":
            continue
        grown = r.poly.buffer(0.4)
        best, best_a = None, 0.0
        for o in regions:
            if o is r or o.kind in ("absorb", "skip") or o.label == -2:   # never into new lettering
                continue
            a = grown.intersection(o.poly).area
            if a > best_a:
                best, best_a = o, a
        r.kind = "skip"
        if best is None:
            r.notes.append("absorb: no neighbour found, skipped")
            continue
        best.poly = unary_union([best.poly, r.poly.buffer(0.15)]).buffer(0)
        if best.kind != "fill":
            best.notes.append(f"absorbed r{r.id} (forced to fill)")
            best.kind = "fill"
        else:
            best.notes.append(f"absorbed r{r.id}")
        r.notes.append(f"absorbed into r{best.id}")


def heal_after_skip(regions: list[Region], cfg: Config, band: float = 0.8) -> None:
    """A removed detail that was drawn over another shape (a fish hook overlapping an
    outline) leaves a dent in that shape's edge. Straighten the edge back: locally take the
    convex hull of the neighbour near the detail, and fill only inside the detail's
    footprint (+ its anti-aliased halo), within `band` mm of the neighbour's edge, and
    never over another region."""
    skipped = [r for r in regions if r.kind == "skip"
               and cfg.overrides.get(f"r{r.id}", {}).get("type") == "skip"]
    for sk in skipped:
        foot = sk.poly.buffer(0.8)   # include the detail's anti-aliased halo
        for o in regions:
            if o.kind == "skip" or o.poly.distance(sk.poly) > 0.3:
                continue
            # only heal shapes the detail was drawn ON TOP of (short contact, like a hook
            # crossing an outline). A sliver lying in a gap touches its neighbour along most
            # of its outline; there the gap is meant to stay open.
            contact = o.poly.boundary.intersection(sk.poly.buffer(0.3)).length
            if contact > 0.35 * sk.poly.length / 2:
                continue
            # clip tightly: a wider clip pulls in nearby corners/junctions and the hull then
            # bulges past the straight edge (Oakdale 2": two bumps where a hook was removed)
            local = o.poly.intersection(foot.buffer(0.3))
            parts = getattr(local, "geoms", [local])
            hull = unary_union([g.convex_hull for g in parts if g.area > 0])
            others = unary_union([x.poly for x in regions if x is not o and x.kind != "skip"])
            patch = (hull.intersection(foot).intersection(o.poly.buffer(band))
                     .difference(o.poly).difference(others))
            # keep only solid pieces that sit along the shape's edge; slivers connected by a
            # hair otherwise sew as a loose dot next to the shape
            edge = o.poly.boundary.buffer(0.1)
            keep = [g for g in getattr(patch, "geoms", [patch])
                    if g.geom_type == "Polygon" and g.area > 0.05
                    and not g.buffer(-0.15).is_empty
                    and g.boundary.intersection(edge).length >= 0.5]
            patch = unary_union(keep) if keep else Polygon()
            if patch.area > 0.05:
                o.poly = unary_union([o.poly, patch.buffer(0.05)]).buffer(0)
                o.notes.append(f"edge healed ({patch.area:.1f}mm²) where r{sk.id} was removed")


def _is_slit(p, max_mean_width: float = 0.9) -> bool:
    """Long, thin gap (e.g. between an ear and an antler): a design feature, not a pinhole.
    Wedge-shaped slits (tapering to a point) count too: their MEAN width is small."""
    mrr = p.minimum_rotated_rectangle.exterior.coords
    sides = sorted(Point(mrr[i]).distance(Point(mrr[i + 1])) for i in range(2))
    if sides[1] < 2.0:
        return False
    return sides[1] >= 4 * max(sides[0], 1e-6) or p.area / sides[1] <= max_mean_width


def clean_shapes(regions: list[Region], cfg: Config) -> None:
    """Size-dependent cleanup: fill pinholes and drop hair-thin spurs that can't be sewn."""
    from shapely.geometry import Polygon as _P, MultiPolygon as _MP
    for r in regions:
        if r.kind == "skip" or r.label == -2:
            continue
        g = r.poly
        changed = []
        if cfg.fill_holes_mm2 > 0:
            parts = []
            n = 0
            for p in getattr(g, "geoms", [g]):
                keep = [h for h in p.interiors
                        if _P(h).area >= cfg.fill_holes_mm2 or _is_slit(_P(h))]
                n += len(p.interiors) - len(keep)
                parts.append(_P(p.exterior, keep))
            if n:
                g = _MP(parts) if len(parts) > 1 else parts[0]
                changed.append(f"{n} pinhole(s) filled")
        if cfg.close_gaps_mm > 0:
            rad = cfg.close_gaps_mm / 2
            closed = g.buffer(rad, join_style="round").buffer(-rad, join_style="round")
            added = closed.difference(g)
            # only narrow slivers (slits between antler and ear etc.), not rounded corners
            slivers = [p for p in getattr(added, "geoms", [added])
                       if p.area > 0.05 and p.buffer(-rad * 0.9).is_empty]
            if slivers:
                g = unary_union([g] + [s.buffer(0.02) for s in slivers]).buffer(0)
                changed.append(f"{len(slivers)} narrow gap(s) closed")
        if cfg.widen_slits_mm > 0:
            T = cfg.widen_slits_mm
            rad = T * 0.75
            closed = g.buffer(rad, join_style="round").buffer(-rad, join_style="round")
            slits = [p for p in getattr(closed.difference(g), "geoms", [closed.difference(g)])
                     if p.geom_type == "Polygon" and p.area >= 0.15 and _is_slit(p, 0.7 * T)]
            # enclosed slits (holes) too - but only thin ones; wide holes are fine as they are
            for poly_ in getattr(g, "geoms", [g]):
                for h in poly_.interiors:
                    hp = _P(h)
                    if _is_slit(hp) and hp.buffer(-T / 2).is_empty:
                        slits.append(hp)
            if slits:
                cut = unary_union([s.buffer(T / 2, join_style="round") for s in slits])
                g2 = g.difference(cut).buffer(0)
                if not g2.is_empty:
                    g = g2
                    changed.append(f"{len(slits)} thin slit(s) opened to {T}mm")
        if cfg.min_feature_mm > 0:
            rad = cfg.min_feature_mm / 2
            opened = g.buffer(-rad, join_style="round").buffer(rad, join_style="round")
            # only remove thin parts sticking OUT; keep the shape's own outline otherwise
            lost = g.difference(opened)
            # only small ticks/burrs: long thin parts (antler tines, tails) are real artwork
            spurs = [p for p in getattr(lost, "geoms", [lost]) if 0.03 < p.area <= cfg.max_spur_mm2
                     and p.buffer(-rad * 0.9).is_empty]
            if spurs:
                g = g.difference(unary_union(spurs).buffer(0.02)).buffer(0)
                changed.append(f"{len(spurs)} thin spur(s) removed")
        if changed and not g.is_empty:
            r.poly = g
            r.notes.append("; ".join(changed))


def shape_overrides(regions: list[Region], cfg: Config) -> None:
    """Artwork edits for details that don't sew well as drawn (per-region overrides):
    replace_with (clean silhouette PNG, see _silhouette), scale (about the centroid), smooth_mm (round off lumps), thicken_mm (no part thinner
    than ~2x this). thicken_mm grows only parts under ~1 mm wide. Never grows over another
    stitched region."""
    from shapely import affinity
    for r in regions:
        if r.kind == "skip":
            continue
        o = _override_for(r, cfg)
        keys = ("replace_with", "scale", "move_mm", "smooth_mm", "thicken_mm")
        if not any(k in o for k in keys):
            continue
        g = r.poly
        if "replace_with" in o:
            g = _silhouette(o, g)
            if "angle" not in o:
                # stitch along the new shape's length (thin necks sew as clean lengthwise rows)
                g_angle = _long_axis_deg(g)
                r.angle = g_angle
        if "scale" in o:
            c = g.centroid
            g = affinity.scale(g, o["scale"], o["scale"], origin=c)
        if "move_mm" in o:
            dx, dy = o["move_mm"]
            g = affinity.translate(g, dx, dy)
        if "thicken_mm" in o:
            # thicken only the THIN parts (necks, heads, wingtips): growing the whole shape
            # closes the gaps between wings and body and turns a bird into a blob
            t = float(o["thicken_mm"])
            core = g.buffer(-0.5, join_style="round").buffer(0.5, join_style="round")
            thin = g.difference(core)
            # ignore corner slivers (opening rounds every corner); keep real thin parts
            thin = unary_union([p for p in getattr(thin, "geoms", [thin]) if p.area >= 0.15])
            if not thin.is_empty:
                g = unary_union([g, thin.buffer(t, join_style="round").intersection(g.buffer(t))]).buffer(0)
        if "smooth_mm" in o:
            s = float(o["smooth_mm"])
            g = g.buffer(s, join_style="round").buffer(-2 * s, join_style="round").buffer(s, join_style="round")
        # never cover another shape; keep a visible gap to same-colour neighbours so
        # separate details (e.g. birds in a flock) don't merge into one blob
        same = unary_union([x.poly for x in regions if x is not r and x.kind != "skip"
                            and _thread_color(x, cfg) == _thread_color(r, cfg)])
        diff = unary_union([x.poly for x in regions if x is not r and x.kind != "skip"
                            and _thread_color(x, cfg) != _thread_color(r, cfg)])
        g = g.difference(same.buffer(0.8)).difference(diff.buffer(0.2)).buffer(0)
        if not g.is_empty:
            r.poly = g
            if r.kind == "satin":
                r.kind = "fill"   # satin follows the original mask; edited shapes are filled
            r.notes.append("shape edited (" + ", ".join(k for k in keys if k in o) + ")")


def _long_axis_deg(g) -> float:
    rect = list(g.minimum_rotated_rectangle.exterior.coords)
    e = max(((rect[i], rect[i + 1]) for i in range(4)),
            key=lambda ab: (ab[1][0] - ab[0][0]) ** 2 + (ab[1][1] - ab[0][1]) ** 2)
    return round(np.degrees(np.arctan2(e[1][1] - e[0][1], e[1][0] - e[0][0])) % 180 / 5) * 5


def _silhouette(o: dict, old):
    """Clean replacement art for a detail too low-res to keep its structure: a white-on-black
    PNG mask, sized to `width_mm` (default: the old shape's width), centred where the old shape
    was, optionally `flip: true` (mirror) and `rotate` (degrees)."""
    from pathlib import Path
    from shapely import affinity
    from PIL import Image
    from .regions import mask_to_polygon
    path = Path(o["replace_with"])
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent / path
    m = np.array(Image.open(path).convert("L")) > 127
    ys, xs = np.nonzero(m)
    m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    if o.get("flip"):
        m = m[:, ::-1]
    minx, miny, maxx, maxy = old.bounds
    w_mm = float(o.get("width_mm", maxx - minx))
    pxmm = m.shape[1] / w_mm
    g = mask_to_polygon(m, pxmm, (0, 0), simplify_mm=0.04)
    if o.get("rotate"):
        g = affinity.rotate(g, float(o["rotate"]), origin="centroid")
    c_old, c_new = old.centroid, g.centroid
    return affinity.translate(g, c_old.x - c_new.x, c_old.y - c_new.y)


def apply_overlap(regions: list[Region], order_of, overlap: float) -> None:
    """Pro-software 'overlap': where two colours meet, the one sewn first extends a little
    UNDER the one sewn later, so fabric pull can't open a gap between them."""
    if overlap <= 0:
        return
    live = [r for r in regions if r.kind != "skip"]
    originals = {id(r): r.poly for r in live}
    for r in live:
        later = [originals[id(x)] for x in live if order_of(x) > order_of(r)]
        if not later:
            continue
        under = r.poly.buffer(overlap, join_style="mitre").intersection(unary_union(later))
        if under.area > 0.01:
            r.poly = unary_union([r.poly, under]).buffer(0)


def build_plan(regions: list[Region], cfg: Config, width_mm: float, height_mm: float,
               notes: list[str]) -> Plan:
    from .stitches import fill as _fill
    _fill.LATTICE_ORIGIN = (width_mm / 2, height_mm / 2)   # export centres the design here
    classify(regions, cfg)
    from .lettering import apply_lettering
    apply_lettering(regions, cfg, notes)
    absorb_regions(regions)
    heal_after_skip(regions, cfg)
    clean_shapes(regions, cfg)
    shape_overrides(regions, cfg)
    groups: dict[tuple, list[Region]] = {}
    lettering: dict[tuple, list[Region]] = {}
    for r in regions:
        if r.kind == "skip":
            continue
        # re-set lettering is always sewn LAST, on top - even when it shares a thread with
        # artwork sewn earlier (black letters + black outline would otherwise be sewn in one
        # pass, before the banner, and get buried under it)
        (lettering if r.label == -2 else groups).setdefault(_thread_color(r, cfg), []).append(r)

    order = color_order(groups, groups, cfg)
    passes = [(c, groups[c]) for c in order] + [(c, regs_) for c, regs_ in lettering.items()]
    rank = {id(r): i for i, (_, regs_) in enumerate(passes) for r in regs_}
    apply_overlap(regions, lambda r: rank.get(id(r), -1), cfg.overlap_mm)
    blocks: list[Block] = []
    pos: Pt | None = None
    for color, group in passes:
        regs = list(group)
        block = Block(color=color)
        while regs:
            if pos is not None:
                regs.sort(key=lambda r: r.poly.distance(_pt(pos)))
            r = regs.pop(0)
            for path in region_paths(r, cfg, pos):
                if not path:
                    continue
                _append_path(block, path, cfg)
                pos = path[-1]
            block.region_ids.append(r.id)
        if block.ops:
            blocks.append(block)

    if cfg.border:
        b = _border_block(regions, cfg)
        if b:
            blocks.append(b)
    return Plan(blocks, width_mm, height_mm, notes)


def _append_path(block: Block, path: list[Pt], cfg: Config) -> None:
    if block.ops:
        last = block.ops[-1][1]
        gap = dist(last, path[0])
        if gap <= 0.6:
            pass   # adjacent: a tiny connecting stitch is hidden by the shapes it joins
        elif gap <= cfg.trim_mm:
            block.ops.append(("jump", path[0]))
        else:
            if cfg.tie_stitches:
                prev = [o[1] for o in block.ops[-3:] if o[0] == "stitch"]
                for t in _tie(prev, at_end=True):
                    block.ops.append(("stitch", t))
            block.ops.append(("trim", last))
            block.ops.append(("jump", path[0]))
            if cfg.tie_stitches:
                for t in _tie(path, at_end=False):
                    block.ops.append(("stitch", t))
    elif cfg.tie_stitches:
        block.ops.append(("jump", path[0]))
        for t in _tie(path, at_end=False):
            block.ops.append(("stitch", t))
    for p in path:
        block.ops.append(("stitch", p))


def _border_block(regions, cfg: Config):
    spec = cfg.border
    shape = unary_union([r.poly for r in regions if r.kind != "skip"]).buffer(0.3).buffer(-0.3)
    if shape.is_empty:
        return None
    color = hex_to_rgb(spec.get("color", "#000000"))
    width = float(spec.get("width_mm", 1.2))
    kind = spec.get("type", "satin")
    block = Block(color=color)
    for ring in rings(shape):
        if ring.length < 3:
            continue
        line = list(ring.coords)
        if kind == "run":
            paths = run_paths([line], cfg.run_len_mm, bean=True)
        else:
            band = ring.buffer(width / 2)
            paths, _, _ = satin_columns(band, [line], cfg.satin_density_mm, width + 1, cfg.pull_comp_mm, "light")
        for p in paths:
            _append_path(block, p, cfg)
    return block if block.ops else None


def _pt(p):
    from shapely.geometry import Point
    return Point(p)
