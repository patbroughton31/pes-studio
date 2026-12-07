"""Re-set text with a real font instead of tracing it from the image.

Traced lettering is unreadable at small sizes (antialiased edges, uneven strokes, knockout
letters that fill in). Commercial software uses keyboard fonts digitised as satin; this does
the same: the original letters inside a container shape (e.g. a banner) are absorbed into it,
and the text is rendered with a font, centred in the container, and sewn as satin on top in
its own thread colour.

Small-lettering rules (Melco / Impressions guidance):
- satin, not fill; centre-walk underlay only
- pull compensation ~15% of the stroke width
- don't over-densify tiny text (satin spacing ~0.36 mm)
- cap height >= 5 mm and strokes >= 0.75 mm, or it won't read
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import LineString, Point, Polygon

from .config import Config
from .regions import Region, mask_to_polygon, stroke_width
from .threads import delta_e, hex_to_rgb

FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"
DEFAULT_FONT = FONT_DIR / "DejaVuSans-Bold.ttf"
MIN_CAP_MM = 5.0
MIN_STROKE_MM = 0.75


def _font(path: str | None, size_px: int):
    for p in ([path] if path else []) + [str(DEFAULT_FONT), "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
        try:
            return ImageFont.truetype(p, size_px)
        except (OSError, TypeError):
            continue
    raise FileNotFoundError("no usable font for lettering")


def _container(regions: list[Region], hexcol: str) -> Region | None:
    rgb = hex_to_rgb(hexcol)
    cands = [r for r in regions if r.kind != "skip" and delta_e(r.color, rgb) < 20]
    return max(cands, key=lambda r: r.poly.area, default=None)


def _text_mask(text: str, cap_px: float, font_path: str | None, max_w_px: float):
    """Binary mask of the text with the requested cap height; condensed if too wide."""
    size = max(8, int(cap_px * 1.4))
    f = _font(font_path, size)
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    # scale the font so capital 'H' has the requested height
    for _ in range(4):
        b = probe.textbbox((0, 0), "H", font=f)
        h = b[3] - b[1]
        if h <= 0:
            break
        size = max(8, int(round(size * cap_px / h)))
        f = _font(font_path, size)
    b = probe.textbbox((0, 0), text, font=f)
    w, h = b[2] - b[0], b[3] - b[1]
    img = Image.new("L", (w + 8, h + 8), 0)
    ImageDraw.Draw(img).text((4 - b[0], 4 - b[1]), text, font=f, fill=255)
    squeeze = 1.0
    if img.width > max_w_px:
        squeeze = max_w_px / img.width
        img = img.resize((max(1, int(img.width * squeeze)), img.height), Image.LANCZOS)
    return np.array(img) > 127, squeeze


def stroke_text(text: str, cap_mm: float, font: str = "futural"):
    """Single-stroke (centre-line) glyphs from the Hershey fonts, in mm, y down.
    Returns [(glyph_strokes, advance)], cap height scaled to cap_mm, and total width."""
    from HersheyFonts import HersheyFonts
    hf = HersheyFonts()
    hf.load_default_font(font)
    hf.normalize_rendering(100)
    hpts = [p for s in hf.strokes_for_text("H") for p in s]
    hy = [p[1] for p in hpts]
    k = cap_mm / (max(hy) - min(hy))
    top = max(hy)
    glyphs, x = [], 0.0
    for ch in text:
        strokes = [[((px) * k, (top - py) * k) for px, py in s] for s in hf.strokes_for_text(ch)]
        xs = [p[0] for s in strokes for p in s]
        if strokes:
            x0, x1 = min(xs), max(xs)
            glyphs.append(([[(px - x0, py) for px, py in s] for s in strokes], x1 - x0))
        else:
            glyphs.append(([], cap_mm * 0.5))   # space
    return glyphs


def stroke_lettering_regions(spec, cap_mm, centre, max_w, cfg, notes, next_id):
    """Satin columns laid along each stroke of a single-line font (how commercial machine
    fonts are built): clean straight columns, square corners, no fanning."""
    from shapely import affinity
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    from .stitches.satin import satin_columns, split_at_corners
    from .stitches.geom import dist, polyline_length
    w = float(spec.get("stroke_mm", max(0.9, round(0.2 * cap_mm, 2))))
    gap = float(spec.get("letter_gap_mm", w * 0.6))
    glyphs = stroke_text(spec["text"], cap_mm - w, spec.get("stroke_font", "futural"))
    # lay out with letter spacing; strokes are centre lines so add half a stroke round them
    placed, x = [], 0.0
    for strokes, adv in glyphs:
        placed.append([[(px + x, py) for px, py in s] for s in strokes])
        x += adv + gap + w
    total_w = x - gap
    squeeze = min(1.0, max_w / total_w) if total_w > 0 else 1.0
    if squeeze < 0.7:
        notes.append(f"lettering: text condensed to {squeeze:.0%} width to fit")
    ox = centre[0] - total_w * squeeze / 2 + w / 2
    oy = centre[1] - (cap_mm - w) / 2
    density = float(spec.get("density_mm", 0.40))
    pull = round(0.15 * w, 2)
    out = []
    color = hex_to_rgb(spec.get("color", "#ffffff"))
    for strokes in placed:
        pieces = []
        for s in strokes:
            pts = [(ox + px * squeeze, oy + py) for px, py in s]
            if polyline_length(pts) < 0.05:
                continue
            closed = dist(pts[0], pts[-1]) < 0.05
            pieces += [p for p in split_at_corners(pts, max_turn=50.0, span=max(0.4, w * 0.6))
                       if polyline_length(p) > 0.05] if not closed else [pts]
        if not pieces:
            continue
        paths, polys = [], []
        lines = [LineString(pc) for pc in pieces]
        for k, pc in enumerate(pieces):
            line = lines[k]
            closed = dist(pc[0], pc[-1]) < 0.05
            if closed:
                col = line.buffer(w / 2, cap_style="flat", join_style="mitre")
                centre_line = pc
            else:
                # Each end: free or a CORNER (meets another stroke's end) -> extend half a
                # stroke so the corner is square. T-JUNCTION (ends on the middle of another
                # stroke: A crossbar, K arms) -> stop at the centre line; extending pokes out
                # past the other stroke ("wings" on the A).
                ext = []
                for ei, end in enumerate((Point(pc[0]), Point(pc[-1]))):
                    tee = acute = False
                    mine = _dir(pc, ei == 0)
                    for j, other in enumerate(lines):
                        if j == k or other.distance(end) > w * 0.3:
                            continue
                        ends_j = (Point(pieces[j][0]), Point(pieces[j][-1]))
                        dj = [e.distance(end) for e in ends_j]
                        if min(dj) > w * 0.6:
                            tee = True
                        else:
                            # corner: at a sharp apex (A, V, W) extending both legs makes a spike
                            theirs = _dir(pieces[j], dj[0] <= dj[1])
                            cosang = float(np.dot(mine, theirs))
                            if cosang > 0.35:          # legs leave the corner < ~70 deg apart
                                acute = True
                    ext.append(0.0 if tee else (w * 0.15 if acute else w / 2))
                centre_line = _extend_ends(pc, ext[0], ext[1])
                col = LineString(centre_line).buffer(w / 2, cap_style="flat", join_style="mitre")
            polys.append(col)
            pp, cover, _ = satin_columns(col, [centre_line], density, w + 1.0, pull, "light")
            paths += pp
        poly = unary_union(polys).buffer(0)
        r = Region(id=next_id, label=-2, color=color, poly=poly, mask=np.ones((1, 1), bool),
                   offset=(0, 0), area_mm2=poly.area, width_mm=w, max_width_mm=w, width_cv=0.0,
                   kind="satin", angle=0.0)
        r.params["paths"] = paths
        r.notes.append(f"lettering '{spec['text']}' (single-stroke satin, {w:.2f}mm)")
        out.append(r)
        next_id += 1
    return out, w


def _dir(pts, from_start: bool):
    """Unit direction pointing INTO the stroke from the given end."""
    import numpy as np
    a = np.array(pts[0] if from_start else pts[-1])
    b = np.array(pts[min(3, len(pts) - 1)] if from_start else pts[max(-4, -len(pts))])
    v = b - a
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else np.array([0.0, 0.0])


def _extend_ends(pts, d0, d1):
    import numpy as np
    a, b = np.array(pts[0]), np.array(pts[1])
    c, e = np.array(pts[-1]), np.array(pts[-2])
    v1 = (a - b) / (np.linalg.norm(a - b) or 1)
    v2 = (c - e) / (np.linalg.norm(c - e) or 1)
    return [tuple(a + v1 * d0)] + list(pts[1:-1]) + [tuple(c + v2 * d1)]


def _extend(pts, d):
    import numpy as np
    a, b = np.array(pts[0]), np.array(pts[1])
    c, e = np.array(pts[-1]), np.array(pts[-2])
    v1 = (a - b) / (np.linalg.norm(a - b) or 1)
    v2 = (c - e) / (np.linalg.norm(c - e) or 1)
    return [tuple(a + v1 * d)] + list(pts[1:-1]) + [tuple(c + v2 * d)]


def apply_lettering(regions: list[Region], cfg: Config, notes: list[str]) -> None:
    if not cfg.lettering:
        return
    pxmm = cfg.px_per_mm
    next_id = max((r.id for r in regions), default=0) + 1
    for spec in cfg.lettering:
        box = _container(regions, spec["replace_inside"])
        if box is None:
            notes.append(f"lettering: no region with colour {spec['replace_inside']}")
            continue
        outline = Polygon(box.poly.exterior) if box.poly.geom_type == "Polygon" else \
            Polygon(max(box.poly.geoms, key=lambda g: g.area).exterior)
        # 1. absorb whatever was drawn inside the container (old letters, frame gaps)
        for r in regions:
            if r is box:
                continue
            # includes knockouts (skipped background-colour letters): they become banner
            if outline.buffer(0.2).contains(r.poly):
                r.kind = "absorb"
                r.notes.append(f"replaced by lettering '{spec['text']}'")
        # 2. text box: the container's height/width through its centre
        c = box.poly.centroid
        minx, miny, maxx, maxy = outline.bounds
        vline = LineString([(c.x, miny - 1), (c.x, maxy + 1)]).intersection(outline)
        hline = LineString([(minx - 1, c.y), (maxx + 1, c.y)]).intersection(outline)
        inner_h = vline.length if not vline.is_empty else (maxy - miny)
        inner_w = hline.length if not hline.is_empty else (maxx - minx)
        cap_mm = float(spec.get("height_mm", min(inner_h * 0.62, 12)))
        if cap_mm > inner_h * 0.75:
            notes.append(f"lettering: {cap_mm}mm text reduced to fit the {inner_h:.1f}mm-tall shape")
            cap_mm = inner_h * 0.75
        max_w = inner_w * float(spec.get("fill_width", 0.78))
        style = spec.get("style", "stroke" if cap_mm < 10 else "outline")
        if style == "stroke":
            new, w = stroke_lettering_regions(spec, cap_mm, (c.x, c.y + float(spec.get("offset_y_mm", 0))),
                                              max_w, cfg, notes, next_id)
            regions.extend(new)
            next_id += len(new)
            notes.append(f"lettering '{spec['text']}': cap height {cap_mm:.1f}mm, single-stroke satin "
                         f"{w:.2f}mm wide, {spec.get('color', '#ffffff')}")
            if cap_mm < MIN_CAP_MM:
                notes.append(f"lettering '{spec['text']}' is {cap_mm:.1f}mm tall - under the {MIN_CAP_MM}mm minimum")
            continue
        mask, squeeze = _text_mask(spec["text"], cap_mm * pxmm, spec.get("font"), max_w * pxmm)
        if squeeze < 0.7:
            notes.append(f"lettering: text condensed to {squeeze:.0%} width to fit - consider a shorter "
                         "word or a wider shape")
        H, W = mask.shape
        x0 = int(round(c.x * pxmm - W / 2))
        y0 = int(round(c.y * pxmm - H / 2 + float(spec.get("offset_y_mm", 0)) * pxmm))
        color = hex_to_rgb(spec.get("color", "#ffffff"))
        # 3. one satin region per glyph
        import cv2
        n, comp, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        widths = []
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            gm = comp[y:y + h, x:x + w] == i
            poly = mask_to_polygon(gm, pxmm, (x0 + x, y0 + y), cfg.simplify_mm)
            if poly is None:
                continue
            typ, mx, cv = stroke_width(gm, pxmm)
            widths.append(typ)
            r = Region(id=next_id, label=-2, color=color, poly=poly, mask=gm, offset=(x0 + x, y0 + y),
                       area_mm2=float(area) / pxmm ** 2, width_mm=typ, max_width_mm=mx, width_cv=cv,
                       kind="satin", angle=0.0)
            r.params.update({
                "underlay": spec.get("underlay", "light"),          # centre walk
                "pull_comp_mm": round(0.15 * typ, 2),               # ~15% of stroke width
                "satin_density_mm": float(spec.get("density_mm", 0.40)),
            })
            r.notes.append(f"lettering '{spec['text']}'")
            regions.append(r)
            next_id += 1
        stroke = float(np.median(widths)) if widths else 0.0
        notes.append(f"lettering '{spec['text']}': cap height {cap_mm:.1f}mm, stroke {stroke:.2f}mm, "
                     f"{spec.get('color', '#ffffff')} satin")
        if cap_mm < MIN_CAP_MM:
            notes.append(f"lettering '{spec['text']}' is {cap_mm:.1f}mm tall - under the {MIN_CAP_MM}mm "
                         "minimum for readable embroidery")
        if stroke and stroke < MIN_STROKE_MM:
            notes.append(f"lettering '{spec['text']}' strokes are {stroke:.2f}mm - under {MIN_STROKE_MM}mm, "
                         "may not sew cleanly; use a bolder font or larger text")
