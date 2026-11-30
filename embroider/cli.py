"""Command line: embroider convert | text | inspect | init."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .config import PRESET_DIR, Config, dump_yaml, load_yaml


def _summary(res) -> None:
    s = res.stats
    print(f"PES:      {res.pes}")
    print(f"preview:  {res.side_by_side}")
    print(f"regions:  {res.regions_png}")
    print(f"report:   {res.report_md}")
    print(f"tiles:    {Path(res.report_md).parent / 'tiles'}  (check every one)")
    print(f"strays:   {Path(res.report_md).parent / 'strays.png'}  ({res.stats.get('stray_stitches', 0)} found)")
    print(f"size {s['size_mm'][0]}x{s['size_mm'][1]}mm | {s['stitches']:,} stitches | "
          f"{s['colors']} colours | {s['trims']} trims | ~{s['est_minutes']} min")
    for w in res.warnings:
        print(f"  ! {w}")


def cmd_convert(a) -> int:
    from .pipeline import convert
    data = load_yaml(a.config) if a.config else {}
    if a.preset:
        data["preset"] = a.preset
    if a.width_mm:
        data["width_mm"] = a.width_mm
    cfg = Config.from_dict(data)
    res = convert(a.image, cfg, a.out, a.name)
    if a.config and Path(a.config).resolve() != (Path(a.out) / "config.yaml").resolve():
        shutil.copy(a.config, Path(a.out) / "config.yaml")
    _summary(res)
    return 0


def cmd_text(a) -> int:
    from .pipeline import convert
    from .stitches.text import render_text
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    img = render_text(a.text, str(out / "text_source.png"), a.font, a.color)
    data = load_yaml(a.config) if a.config else {"preset": "text"}
    cfg = Config.from_dict(data)
    if not cfg.palette:
        cfg.palette = [a.color]  # one thread; anti-aliased edges snap to it or to background
    if a.height_mm:
        cfg.height_mm = a.height_mm
        cfg.width_mm = 10_000
    res = convert(img, cfg, str(out), a.name or "text")
    _summary(res)
    return 0


def cmd_inspect(a) -> int:
    import pyembroidery
    from . import render
    from .report import analyse
    pat = pyembroidery.read(a.file)
    if pat is None:
        print("could not read file", file=sys.stderr)
        return 1
    out = Path(a.out or Path(a.file).with_suffix(""))
    out.mkdir(parents=True, exist_ok=True)
    render.render(pat).save(out / "preview.png")
    render.render(pat, fabric="#ffffff", show_jumps=True).save(out / "preview_jumps.png")
    stats = analyse(pat)
    (out / "inspect.json").write_text(json.dumps(stats, indent=2))
    print(json.dumps({k: v for k, v in stats.items() if k != "threads"}, indent=2))
    print(f"preview: {out / 'preview.png'}")
    return 0


def cmd_init(a) -> int:
    data = {"preset": a.preset}
    data.update({"width_mm": a.width_mm} if a.width_mm else {})
    dump_yaml(data, a.out)
    print(f"wrote {a.out}  (presets: {', '.join(p.stem for p in PRESET_DIR.glob('*.yaml'))})")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="embroider", description="Image -> PES embroidery")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("convert", help="convert an image to PES")
    c.add_argument("image")
    c.add_argument("-c", "--config")
    c.add_argument("-p", "--preset", help="logo | cartoon | text | photo")
    c.add_argument("-w", "--width-mm", type=float)
    c.add_argument("-o", "--out", required=True)
    c.add_argument("-n", "--name")
    c.set_defaults(fn=cmd_convert)

    t = sub.add_parser("text", help="digitise text / monogram")
    t.add_argument("text")
    t.add_argument("-o", "--out", required=True)
    t.add_argument("--font")
    t.add_argument("--color", default="#1d2a6b")
    t.add_argument("--height-mm", type=float, default=20)
    t.add_argument("-c", "--config")
    t.add_argument("-n", "--name")
    t.set_defaults(fn=cmd_text)

    i = sub.add_parser("inspect", help="preview + stats for any embroidery file")
    i.add_argument("file")
    i.add_argument("-o", "--out")
    i.set_defaults(fn=cmd_inspect)

    n = sub.add_parser("init", help="write a starter config")
    n.add_argument("out")
    n.add_argument("-p", "--preset", default="logo")
    n.add_argument("-w", "--width-mm", type=float)
    n.set_defaults(fn=cmd_init)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
