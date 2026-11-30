"""Turn the colour label map into clean, stitchable regions (shapely polygons in mm)."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy import ndimage
from shapely.geometry import MultiPolygon, Polygon
from shapely.validation import make_valid

from .config import Config
from .quantize import BG, Quantized, majority_filter
from .threads import hex_to_rgb, nearest_index


@dataclass
class Region:
    id: int
    label: int
    color: tuple
    poly: Polygon | MultiPolygon        # mm coordinates, y down
    mask: np.ndarray                    # bool, cropped to bbox
    offset: tuple[int, int]             # (x0, y0) of mask in px
    area_mm2: float
    width_mm: float                     # typical stroke width (2x median medial distance)
    max_width_mm: float
    width_cv: float = 0.0              # width variation along the stroke
    kind: str = "fill"                  # fill | satin | run | skip
    angle: float | None = None
    notes: list[str] = field(default_factory=list)
    params: dict = field(default_factory=dict)  # per-region stitch settings (overrides, rules)


def clean_labels(labels: np.ndarray, cfg: Config) -> tuple[np.ndarray, int]:
    """Smooth jaggies and absorb islands smaller than min_region_mm2 into their neighbours."""
    labels = majority_filter(labels, cfg.smooth_px)
    min_px = cfg.min_region_mm2 * cfg.px_per_mm ** 2
    small = np.zeros(labels.shape, bool)
    removed = 0
    for v in np.unique(labels):
        n, comp, stats, _ = cv2.connectedComponentsWithStats((labels == v).astype(np.uint8), connectivity=8)
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] < min_px:
                small |= comp == i
                removed += 1
    if small.any() and not small.all():
        # every removed pixel takes the label of the nearest surviving pixel
        _, (iy, ix) = ndimage.distance_transform_edt(small, return_indices=True)
        labels = labels[iy, ix]
    return labels, removed


def mask_to_polygon(mask: np.ndarray, px_per_mm: float, offset=(0, 0), simplify_mm=0.08):
    m = mask.astype(np.uint8)
    contours, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        return None
    hier = hier[0]
    ox, oy = offset
    polys = []

    def conv(c):
        pts = c.reshape(-1, 2).astype(np.float64)
        return [((x + ox + 0.5) / px_per_mm, (y + oy + 0.5) / px_per_mm) for x, y in pts]

    for i, c in enumerate(contours):
        if hier[i][3] != -1 or len(c) < 3:
            continue
        holes = []
        j = hier[i][2]
        while j != -1:
            if len(contours[j]) >= 3:
                holes.append(conv(contours[j]))
            j = hier[j][0]
        p = Polygon(conv(c), holes)
        polys.append(p)
    if not polys:
        return None
    geom = make_valid(MultiPolygon(polys) if len(polys) > 1 else polys[0])
    # light smoothing: round off pixel stair-steps
    r = 0.6 / px_per_mm
    geom = geom.buffer(r, join_style="round").buffer(-r, join_style="round")
    geom = geom.simplify(simplify_mm, preserve_topology=True)
    geom = _only_polygons(geom)
    return geom if geom is not None and not geom.is_empty else None


def _only_polygons(geom):
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = [g for g in getattr(geom, "geoms", []) if g.geom_type in ("Polygon", "MultiPolygon")]
    flat = []
    for p in parts:
        flat.extend(p.geoms if p.geom_type == "MultiPolygon" else [p])
    return MultiPolygon(flat) if flat else None


def stroke_width(mask: np.ndarray, px_per_mm: float) -> tuple[float, float, float]:
    """(typical, max) width in mm from the distance transform along the medial axis,
    plus the width variation (std/mean) - low for real strokes, high for blobs."""
    from skimage.morphology import skeletonize
    padded = np.pad(mask, 2)
    dist = cv2.distanceTransform(padded.astype(np.uint8), cv2.DIST_L2, 5)
    skel = skeletonize(padded)
    vals = dist[skel]
    if len(vals) == 0:
        return 0.0, 0.0, 0.0
    typical = 2 * float(np.percentile(vals, 70)) / px_per_mm
    mx = 2 * float(np.percentile(vals, 95)) / px_per_mm   # ignore junction blobs
    core = vals[vals > np.percentile(vals, 15)]            # tapering ends don't count
    cv = float(core.std() / core.mean()) if len(core) > 3 and core.mean() > 0 else 0.0
    return typical, mx, cv


def principal_angle(mask: np.ndarray) -> tuple[float, float]:
    """(angle in degrees of the long axis, elongation ratio)."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 5:
        return 0.0, 1.0
    cov = np.cov(np.vstack([xs, ys]).astype(np.float64))
    evals, evecs = np.linalg.eigh(cov)
    v = evecs[:, 1]
    ang = float(np.degrees(np.arctan2(v[1], v[0]))) % 180
    elong = float(np.sqrt(max(evals[1], 1e-9) / max(evals[0], 1e-9)))
    return ang, elong


def enclosed_background(labels: np.ndarray, q: Quantized, cfg: Config):
    """Turn background islands surrounded by the given colours into a stitched thread."""
    targets = set()
    for h in cfg.stitch_background_inside:
        i, d = nearest_index(hex_to_rgb(h), q.colors)
        if d < 25:
            targets.add(i)
    if not targets:
        return labels, 0
    new = len(q.colors)
    n, comp = cv2.connectedComponents((labels == BG).astype(np.uint8), connectivity=4)
    H, W = labels.shape
    count = 0
    kernel = np.ones((5, 5), np.uint8)
    for c in range(1, n):
        m = comp == c
        ys, xs = np.nonzero(m)
        if ys.min() == 0 or xs.min() == 0 or ys.max() == H - 1 or xs.max() == W - 1:
            continue  # touches the image edge -> real background
        ring = cv2.dilate(m.astype(np.uint8), kernel).astype(bool) & ~m
        around = labels[ring]
        if np.isin(around, list(targets)).mean() >= 0.9:
            labels[m] = new
            count += 1
    if count:
        q.colors.append(q.background_rgb)
    return labels, count


def extract_regions(q: Quantized, cfg: Config) -> tuple[list[Region], np.ndarray, list[str]]:
    labels, removed = clean_labels(q.labels, cfg)
    notes = []
    if removed:
        notes.append(f"{removed} specks smaller than {cfg.min_region_mm2}mm² merged into neighbours")
    if cfg.stitch_background_inside and q.background_rgb is not None:
        labels, n = enclosed_background(labels, q, cfg)
        if n:
            notes.append(f"{n} background-coloured area(s) inside {cfg.stitch_background_inside} became regions (stitched unless skipped)")
    regions: list[Region] = []
    pxmm = cfg.px_per_mm
    for lab in range(len(q.colors)):
        n, comp, stats, _ = cv2.connectedComponentsWithStats((labels == lab).astype(np.uint8), connectivity=8)
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            mask = comp[y:y + h, x:x + w] == i
            poly = mask_to_polygon(mask, pxmm, (x, y), cfg.simplify_mm)
            if poly is None or poly.area < 0.2:
                continue
            typ, mx, cv = stroke_width(mask, pxmm)
            regions.append(Region(
                id=len(regions) + 1, label=lab, color=q.colors[lab], poly=poly,
                mask=mask, offset=(int(x), int(y)), area_mm2=float(area) / pxmm ** 2,
                width_mm=typ, max_width_mm=mx, width_cv=cv,
            ))
    return regions, labels, notes
