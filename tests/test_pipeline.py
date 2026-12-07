import math

import pyembroidery
import pytest
from shapely.geometry import Polygon, box

from embroider.config import Config
from embroider.pipeline import convert
from embroider.stitches.fill import fill_paths
from embroider.stitches.satin import satin_columns


def _stitch_lengths(pat):
    prev, out = None, []
    for x, y, cmd in pat.stitches:
        c = cmd & pyembroidery.COMMAND_MASK
        if c == pyembroidery.STITCH:
            if prev is not None:
                out.append(math.hypot(x - prev[0], y - prev[1]) / 10)
            prev = (x, y)
        elif c == pyembroidery.JUMP:
            prev = (x, y)
    return out


@pytest.mark.parametrize("name,preset,width", [("logo", "logo", 90), ("cartoon", "cartoon", 80),
                                               ("photo_like", "photo", 70)])
def test_convert_roundtrip(samples, tmp_path, name, preset, width):
    cfg = Config.from_dict({"preset": preset, "width_mm": width})
    res = convert(str(samples / f"{name}.png"), cfg, str(tmp_path))
    pat = pyembroidery.read(str(res.pes))
    assert pat is not None and len(pat.stitches) > 500
    # size: requested width (+-6%), inside the hoop
    w, h = res.stats["size_mm"]
    assert abs(w - width) / width < 0.06
    assert res.stats["fits_hoop"]
    # no stitch longer than the configured max (after file rounding)
    assert max(_stitch_lengths(pat)) <= cfg.max_stitch_mm + 0.2
    # colour count respected
    assert res.stats["colors"] <= cfg.max_colors
    # outputs exist
    for p in (res.preview, res.side_by_side, res.regions_png, res.report_md):
        assert p.exists()


def test_hoop_shrink(samples, tmp_path):
    cfg = Config.from_dict({"preset": "logo", "width_mm": 200, "hoop_mm": [100, 100]})
    res = convert(str(samples / "logo.png"), cfg, str(tmp_path))
    assert res.stats["fits_hoop"]
    assert any("shrunk" in w for w in res.warnings)


def test_fill_density_and_coverage():
    sq = box(0, 0, 20, 20)
    paths = fill_paths(sq, 0, 0.4, 3.5)
    pts = [p for path in paths for p in path]
    ys = sorted({round(p[1], 2) for p in pts})
    gaps = [b - a for a, b in zip(ys, ys[1:])]
    assert abs(sorted(gaps)[len(gaps) // 2] - 0.4) < 0.02
    assert len(paths) == 1                      # a square needs no trims
    xs = [p[0] for p in pts]
    assert min(xs) < 0.05 and max(xs) > 19.95  # rows reach both edges


def test_fill_with_hole_travel_rules():
    ring = Polygon(box(0, 0, 30, 30).exterior.coords, [box(10, 10, 20, 20).exterior.coords])
    paths = fill_paths(ring, 45, 0.4, 3.5)
    # travel may follow edges but never cut across finished fill: at most one trim here
    assert len(paths) <= 2
    # underlay-style travel (gets covered later) may cross the interior: no trims
    assert len(fill_paths(ring, 45, 0.4, 3.5, hidden_travel_only=False)) == 1


def test_satin_covers_bar():
    bar = box(0, 0, 30, 4)
    paths, cover, gaps = satin_columns(bar, [[(0.5, 2), (29.5, 2)]], 0.4, 6.5, 0.2, "auto")
    assert cover > 0.9
    assert sum(len(p) for p in paths) > 100


def test_config_rejects_unknown_key():
    with pytest.raises(ValueError):
        Config.from_dict({"colours": 3})


def test_fabric_adjusts_defaults():
    assert Config.from_dict({"fabric": "knit"}).pull_comp_mm > Config().pull_comp_mm
    assert Config.from_dict({"fabric": "knit", "pull_comp_mm": 0.1}).pull_comp_mm == 0.1


def test_absorb_and_enclosed_background(tmp_path):
    """White text on a dark banner: stitched white when asked; absorbed into the banner otherwise."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (600, 300), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([40, 60, 560, 240], fill="#545454")
    d.rectangle([150, 110, 450, 190], fill="white")         # 'text' block inside the banner
    src = tmp_path / "banner.png"
    im.save(src)

    cfg = Config.from_dict({"preset": "logo", "width_mm": 80, "palette": ["#545454"],
                            "stitch_background_inside": ["#545454"]})
    res = convert(str(src), cfg, str(tmp_path / "a"))
    assert res.stats["colors"] == 2                          # charcoal + white

    from embroider.preprocess import prepare
    from embroider.quantize import quantize
    from embroider.regions import extract_regions
    regs, _, _ = extract_regions(quantize(prepare(str(src), cfg), cfg), cfg)
    white = [r for r in regs if r.color[0] > 200]
    assert len(white) == 1
    cfg2 = Config.from_dict({**cfg.to_dict(), "overrides": {f"r{white[0].id}": {"type": "absorb"}}})
    res2 = convert(str(src), cfg2, str(tmp_path / "b"))
    assert res2.stats["colors"] == 1


def test_row_links_stay_inside_concave_shape():
    """Row-to-row links must follow the outline, never cut across a concave notch."""
    from shapely.geometry import LineString
    # a 'C' shape: rows at 90deg would link across the opening if done naively
    c = Polygon([(0, 0), (20, 0), (20, 4), (4, 4), (4, 16), (20, 16), (20, 20), (0, 20)])
    for spacing in (0.4, 2.2):
        for path in fill_paths(c, 90, spacing, 3.0, hidden_travel_only=False):
            for a, b in zip(path, path[1:]):
                assert c.buffer(0.3).contains(LineString([a, b])), (a, b)


def test_satin_underlay_never_on_top(samples, tmp_path):
    """Underlay must be sewn before the satin it supports (regression: reversed sequences)."""
    from embroider.strays import find_strays
    cfg = Config.from_dict({"preset": "cartoon", "width_mm": 80})
    res = convert(str(samples / "cartoon.png"), cfg, str(tmp_path))
    pat = pyembroidery.read(str(res.pes))
    assert len(find_strays(pat)) <= 10   # remaining: satin fans at tight U-turns (known limitation)


def test_skip_heals_neighbour_edge():
    """Removing a detail drawn over a shape must not leave a bite in that shape."""
    from embroider.config import Config
    from embroider.planner import heal_after_skip
    from embroider.regions import Region
    import numpy as np
    bar = Polygon([(0, 0), (4, 0), (4, 4), (3.6, 4.3), (3.6, 5.7), (4, 6), (4, 12), (0, 12)])  # dented edge
    hook = Polygon([(3.6, 4.2), (20, 4.2), (20, 5.8), (3.6, 5.8)])   # long thin detail drawn over it
    mk = lambda i, poly, kind: Region(i, 0, (0, 0, 0), poly, np.ones((2, 2), bool), (0, 0),
                                      poly.area, 2.0, 2.0, kind=kind)
    regs = [mk(1, bar, "fill"), mk(2, hook, "skip")]
    cfg = Config.from_dict({"overrides": {"r2": {"type": "skip"}}})
    heal_after_skip(regs, cfg)
    assert regs[0].poly.contains(Polygon([(3.7, 4.4), (3.9, 4.4), (3.9, 5.6), (3.7, 5.6)]))
    assert regs[0].poly.area < bar.area + 2.0     # only the dent, not the hook


def test_fullness_depends_on_thread_width(samples, tmp_path):
    """The coverage check must use the calibrated thread width (sew-out 1: 0.38 mm rows
    looked full at a 0.42 mm render width but showed fabric in reality)."""
    from embroider.report import fabric_show_through
    cfg = Config.from_dict({"preset": "logo", "width_mm": 60, "density_mm": 0.42, "overlap_mm": 0})
    res = convert(str(samples / "logo.png"), cfg, str(tmp_path))
    pat = pyembroidery.read(str(res.pes))
    assert fabric_show_through(pat, thread_mm=0.30) > fabric_show_through(pat, thread_mm=0.45)


def test_overlap_tucks_earlier_colour_under_later():
    import numpy as np
    from embroider.planner import apply_overlap
    from embroider.regions import Region
    mk = lambda i, poly: Region(i, 0, (0, 0, 0), poly, np.ones((2, 2), bool), (0, 0), poly.area, 2, 2)
    a, b = mk(1, box(0, 0, 10, 10)), mk(2, box(10, 0, 20, 10))   # abutting, a sewn first
    apply_overlap([a, b], lambda r: r.id, 0.4)
    assert a.poly.bounds[2] >= 10.39            # a now reaches 0.4 mm under b
    assert a.poly.bounds[0] == 0 and a.poly.bounds[1] == 0   # never grows into background
    assert b.poly.equals(box(10, 0, 20, 10))     # the later colour is untouched


def test_stroke_lettering_replaces_traced_text(tmp_path):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (800, 300), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([40, 60, 760, 240], fill="#545454")
    d.text((300, 120), "OLD", fill="white")
    src = tmp_path / "banner.png"
    im.save(src)
    cfg = Config.from_dict({"preset": "logo", "width_mm": 60, "palette": ["#545454"],
                            "stitch_background_inside": ["#545454"],
                            "overrides": {"#ffffff": {"type": "skip"}},
                            "lettering": [{"replace_inside": "#545454", "text": "NEW",
                                           "height_mm": 6, "color": "#ffffff"}]})
    res = convert(str(src), cfg, str(tmp_path / "o"))
    assert res.stats["colors"] == 2               # banner + white lettering
    md = res.report_md.read_text()
    assert "single-stroke satin" in md and "cap height 6.0mm" in md


def test_scale_override_never_covers_neighbours():
    import numpy as np
    from embroider.planner import shape_overrides
    from embroider.regions import Region
    mk = lambda i, poly, c: Region(i, 0, c, poly, np.ones((2, 2), bool), (0, 0), poly.area, 2, 2)
    bird = mk(1, box(0, 0, 4, 4), (84, 84, 84))
    other = mk(2, box(4.5, 0, 9, 4), (166, 30, 30))
    cfg = Config.from_dict({"overrides": {"r1": {"scale": 1.5}}})
    shape_overrides([bird, other], cfg)
    assert bird.poly.area > 16                    # it grew
    assert bird.poly.intersection(other.poly).area == 0


def test_replace_with_silhouette_and_selective_thicken():
    import numpy as np
    from embroider.planner import shape_overrides
    from embroider.regions import Region
    mk = lambda i, poly: Region(i, 0, (84, 84, 84), poly, np.ones((2, 2), bool), (0, 0), poly.area, 2, 2)
    blob = mk(1, box(10, 10, 18, 15))
    cfg = Config.from_dict({"overrides": {"r1": {"replace_with": "assets/goose_flying.png", "width_mm": 10}}})
    shape_overrides([blob], cfg)
    minx, miny, maxx, maxy = blob.poly.bounds
    assert abs((maxx - minx) - 10) < 0.6                     # sized as asked
    c = blob.poly.centroid
    assert abs(c.x - 14) < 0.2 and abs(c.y - 12.5) < 0.2     # centred where the old shape was
    # thicken only grows thin parts: a 6x6 square with a 0.4 mm-wide neck
    sq = Polygon([(0, 0), (6, 0), (6, 2.8), (10, 2.8), (10, 3.2), (6, 3.2), (6, 6), (0, 6)])
    r = mk(2, sq)
    shape_overrides([r], Config.from_dict({"overrides": {"r2": {"thicken_mm": 0.2}}}))
    assert r.poly.bounds[0] == 0 and r.poly.bounds[1] == 0   # the square's outside didn't grow
    neck = r.poly.intersection(box(8, 0, 9, 6))
    assert neck.bounds[3] - neck.bounds[1] > 0.7              # neck went 0.4 -> ~0.8 mm


def test_thread_override_recolours_without_changing_shapes(samples, tmp_path):
    """Recolour by keeping the source palette and overriding the thread (red -> black)."""
    base = {"preset": "logo", "width_mm": 60, "palette": ["#c8102e", "#1f4e9c", "#f2c230"]}
    a = convert(str(samples / "logo.png"), Config.from_dict(base), str(tmp_path / "a"))
    b = convert(str(samples / "logo.png"), Config.from_dict(
        {**base, "overrides": {"#c8102e": {"thread": "#000000"}}}), str(tmp_path / "b"))
    ha = {t["hex"] for t in a.stats["threads"]}
    hb = {t["hex"] for t in b.stats["threads"]}
    assert "#000000" in hb and "#000000" not in ha
    assert abs(a.stats["stitches"] - b.stats["stitches"]) < 0.02 * a.stats["stitches"]


def test_lettering_sewn_last_even_when_sharing_a_thread(tmp_path):
    """Black letters on a light banner next to black artwork: letters must be the final block."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (800, 400), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, 780, 60], fill="#111111")            # black artwork
    d.rectangle([40, 120, 760, 320], fill="#545454")          # banner
    src = tmp_path / "b.png"
    im.save(src)
    cfg = Config.from_dict({"preset": "logo", "width_mm": 60, "palette": ["#111111", "#545454"],
                            "overrides": {"#545454": {"thread": "#eee4cc"}},
                            "lettering": [{"replace_inside": "#545454", "text": "AB",
                                           "height_mm": 6, "color": "#000000"}]})
    res = convert(str(src), cfg, str(tmp_path / "o"))
    order = [t["hex"] for t in res.stats["threads"]]
    assert order[-1] == "#000000" and order.index("#eee4cc") < len(order) - 1


def test_clean_shapes_fills_pinholes_and_small_spurs_only():
    import numpy as np
    from embroider.planner import clean_shapes
    from embroider.regions import Region
    shape = Polygon(box(0, 0, 20, 10).exterior.coords, [box(5, 4, 6, 5).exterior.coords,      # 1 mm² pinhole
                                                         box(12, 2, 17, 8).exterior.coords])   # 30 mm² real hole
    shape = shape.union(box(3, 10, 3.4, 10.6))           # tiny 0.4 x 0.6 burr
    shape = shape.union(box(15, 10, 15.4, 16))           # long thin tine (keep)
    r = Region(1, 0, (0, 0, 0), shape, np.ones((2, 2), bool), (0, 0), shape.area, 2, 2)
    clean_shapes([r], Config.from_dict({"fill_holes_mm2": 4, "min_feature_mm": 0.6}))
    assert r.poly.contains(box(5.2, 4.2, 5.8, 4.8))      # pinhole filled
    assert not r.poly.contains(box(13, 3, 16, 7))        # big hole kept
    assert not r.poly.intersects(box(3.05, 10.2, 3.35, 10.55))   # burr removed
    assert r.poly.intersects(box(15.05, 14, 15.35, 15.5))        # tine kept


def test_export_keeps_short_turning_stitches():
    """Short stitches at fill row turnarounds must survive export (dropping them cut the
    corner and left a wedge of bare fabric at every outline corner)."""
    from embroider.export import to_pattern
    from embroider.planner import Block, Plan
    pts = [(0, 0), (5, 0), (5, 0.25), (0, 0.25), (0, 0.5), (5, 0.5)]   # 0.25 mm row steps
    plan = Plan([Block(color=(0, 0, 0), ops=[("stitch", p) for p in pts])], 10, 10, [])
    pat = to_pattern(plan, Config.from_dict({}))
    n = sum(1 for x, y, c in pat.stitches if (c & pyembroidery.COMMAND_MASK) == pyembroidery.STITCH)
    assert n >= len(pts)


def test_fill_rows_on_machine_grid_leave_no_streaks():
    """45/135 deg rows snapped to the 0.1 mm lattice: every row sits on a grid diagonal, so
    export rounding moves all rows the same way (no hairline gaps between rows)."""
    import math
    from embroider.stitches import fill as F
    F.LATTICE_ORIGIN = (0.0, 0.0)
    try:
        paths = F.fill_paths(box(0, 0, 20, 8), 135, 0.27, 3.0)
    finally:
        F.LATTICE_ORIGIN = None
    unit = 0.1 / math.sqrt(2)
    n = (math.sin(math.radians(135)), -math.cos(math.radians(135)))   # row normal
    offs = {round(x * n[0] + y * n[1], 6) for p in paths for x, y in p}
    on_grid = [o for o in offs if abs(o / unit - round(o / unit)) < 1e-3]
    assert len(on_grid) >= 0.6 * len(offs)          # row points (not edge links) on the lattice
    rows = sorted({round(o / unit) for o in on_grid})
    gaps = {b - a for a, b in zip(rows, rows[1:])}
    assert gaps <= {4}                               # 0.27 -> 4 lattice steps (0.283 mm)
