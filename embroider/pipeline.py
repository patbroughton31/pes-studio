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
from .strays import find_strays, mark_strays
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

    tw = cfg.thread_width_mm
    prev_img = render.render(sewn, fabric=cfg.fabric_color, thread_mm=tw)
    prev_path = out / "preview.png"
    prev_img.save(prev_path)
    original = _flatten(image, cfg.fabric_color)
    sbs = render.side_by_side(original, prev_img, title=f"stitch preview  ({Path(pes).name})")
    sbs_path = out / "preview_side_by_side.png"
    sbs.save(sbs_path)
    render.render(sewn, fabric="#ffffff", show_jumps=True, thread_mm=tw).save(out / "preview_jumps.png")
    # close-ups: every corner and border must be checked. 3x3 tiles at 18 px/mm cover the
    # whole design; strays.png circles any stitch the stray detector finds
    for old in out.glob("zoom_*.png"):
        old.unlink()
    tiles = out / "tiles"
    tiles.mkdir(exist_ok=True)
    hi = render.render(sewn, px_per_mm=18, fabric=cfg.fabric_color, thread_mm=tw)
    W, H = hi.size
    n, ov = 3, 40
    names = [["top_left", "top", "top_right"], ["left", "centre", "right"],
             ["bottom_left", "bottom", "bottom_right"]]
    for r_ in range(n):
        for c_ in range(n):
            hi.crop((max(0, c_ * W // n - ov), max(0, r_ * H // n - ov),
                     min(W, (c_ + 1) * W // n + ov), min(H, (r_ + 1) * H // n + ov))
                    ).save(tiles / f"{r_}{c_}_{names[r_][c_]}.png")
    strays = find_strays(sewn, thread_mm=tw)
    mark_strays(sewn, strays, out / "strays.png", thread_mm=tw)
    scale = max(1, int(round(900 / max(labels.shape))))
    rmap = render.regions_map(labels, q.colors, regions, cfg.px_per_mm, scale)
    rpath = out / "regions.png"
    rmap.save(rpath)

    from shapely.ops import unary_union
    stitched = unary_union([r.poly for r in regions if r.kind != "skip"])
    stats = analyse(sewn, cfg.hoop_mm, stitched, (prep.width_mm / 2, prep.height_mm / 2), tw)
    stats["stray_stitches"] = len(strays)
    stats["strays"] = [{k: v for k, v in st.items() if k != "seg"} for st in strays]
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
