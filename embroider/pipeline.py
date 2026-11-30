"""End-to-end conversion: image + config -> PES + previews + report."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyembroidery
from PIL import Image

from . import export, render
from .config import Config, dump_yaml
from .planner import build_plan
from .preprocess import prepare
from .quantize import quantize
from .regions import extract_regions
from .report import analyse, markdown, warnings
from .threads import hex_to_rgb


@dataclass
class Result:
    pes: Path
    preview: Path
    side_by_side: Path
    regions_png: Path
    report_md: Path
    stats: dict
    warnings: list[str]


def convert(image: str, cfg: Config, out_dir: str, name: str | None = None) -> Result:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    name = name or Path(image).stem

    prep = prepare(image, cfg)
    q = quantize(prep, cfg)
    regions, labels, rnotes = extract_regions(q, cfg)
    notes = ([prep.scale_note] if prep.scale_note else []) + q.notes + rnotes
    plan = build_plan(regions, cfg, prep.width_mm, prep.height_mm, notes)
    pattern = export.to_pattern(plan, cfg)

    pes = out / f"{name}.pes"
    export.write(pattern, str(pes))
    # everything below is computed from the file as the machine will read it
    sewn = pyembroidery.read(str(pes))
    if sewn is None:
        raise RuntimeError("PES file could not be read back")

    prev_img = render.render(sewn, fabric=cfg.fabric_color)
    prev_path = out / "preview.png"
    prev_img.save(prev_path)
    original = _flatten(image, cfg.fabric_color)
    sbs = render.side_by_side(original, prev_img, title=f"stitch preview  ({Path(pes).name})")
    sbs_path = out / "preview_side_by_side.png"
    sbs.save(sbs_path)
    render.render(sewn, fabric="#ffffff", show_jumps=True).save(out / "preview_jumps.png")
    # close-ups: edge raggedness, stray travel lines and satin tangles only show when zoomed
    hi = render.render(sewn, px_per_mm=16, fabric=cfg.fabric_color)
    W, H = hi.size
    for name, box in {"zoom_top_left": (0, 0, W // 2 + 40, H // 2 + 40),
                      "zoom_top_right": (W // 2 - 40, 0, W, H // 2 + 40),
                      "zoom_bottom_left": (0, H // 2 - 40, W // 2 + 40, H),
                      "zoom_bottom_right": (W // 2 - 40, H // 2 - 40, W, H)}.items():
        hi.crop(box).save(out / f"{name}.png")
    scale = max(1, int(round(900 / max(labels.shape))))
    rmap = render.regions_map(labels, q.colors, regions, cfg.px_per_mm, scale)
    rpath = out / "regions.png"
    rmap.save(rpath)

    from shapely.ops import unary_union
    stitched = unary_union([r.poly for r in regions if r.kind != "skip"])
    stats = analyse(sewn, cfg.hoop_mm, stitched, (prep.width_mm / 2, prep.height_mm / 2))
    warns = warnings(stats, regions, notes)
    md = markdown(stats, regions, warns)
    (out / "report.md").write_text(md)
    (out / "report.json").write_text(json.dumps({"stats": stats, "warnings": warns}, indent=2))
    dump_yaml(cfg.to_dict(), out / "config.used.yaml")
    return Result(pes, prev_path, sbs_path, rpath, out / "report.md", stats, warns)


def _flatten(path: str, fabric: str) -> np.ndarray:
    img = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", img.size, hex_to_rgb(fabric) + (255,))
    return np.array(Image.alpha_composite(bg, img).convert("RGB"))
