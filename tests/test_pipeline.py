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
