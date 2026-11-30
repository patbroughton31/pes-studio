"""Realistic stitch previews, rendered from the PES file itself (what the machine will sew)."""
from __future__ import annotations

import colorsys

import numpy as np
import pyembroidery
from PIL import Image, ImageDraw, ImageFont

from .threads import hex_to_rgb


def stitch_segments(pattern: pyembroidery.EmbPattern):
    """Yield (rgb, [(x0,y0,x1,y1), ...], jumps) per colour block, in 0.1mm units."""
    for stitches, thread in pattern.get_as_colorblocks():
        rgb = hex_to_rgb(thread.hex_color()) if thread is not None else (0, 0, 0)
        segs, jumps = [], []
        prev = None
        for x, y, cmd in stitches:
            c = cmd & pyembroidery.COMMAND_MASK
            if c == pyembroidery.STITCH:
                if prev is not None:
                    segs.append((prev[0], prev[1], x, y))
                prev = (x, y)
            elif c == pyembroidery.JUMP:
                if prev is not None:
                    jumps.append((prev[0], prev[1], x, y))
                prev = (x, y)
        yield rgb, segs, jumps


def _shade(rgb, f):
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    l = max(0.0, min(1.0, l * f if f < 1 else l + (1 - l) * (f - 1)))
    return tuple(int(c * 255) for c in colorsys.hls_to_rgb(h, l, s))


def render(pattern: pyembroidery.EmbPattern, px_per_mm: float = 8.0, fabric="#f4f1ea",
           thread_mm: float = 0.42, show_jumps: bool = False, pad_mm: float = 4.0) -> Image.Image:
    ss = 2  # supersample
    s = px_per_mm * ss / 10.0  # px per 0.1mm
    minx, miny, maxx, maxy = pattern.bounds()
    pad = pad_mm * 10
    W = int((maxx - minx + 2 * pad) * s) + 1
    H = int((maxy - miny + 2 * pad) * s) + 1
    img = Image.new("RGB", (W, H), hex_to_rgb(fabric) if isinstance(fabric, str) else fabric)
    d = ImageDraw.Draw(img)
    w = max(1, int(round(thread_mm * px_per_mm * ss)))

    def P(x, y):
        return ((x - minx + pad) * s, (y - miny + pad) * s)

    all_jumps = []
    for rgb, segs, jumps in stitch_segments(pattern):
        dark, light = _shade(rgb, 0.62), _shade(rgb, 1.35)
        for x0, y0, x1, y1 in segs:
            a, b = P(x0, y0), P(x1, y1)
            d.line([a, b], fill=dark, width=w)
            d.line([a, b], fill=rgb, width=max(1, int(w * 0.62)))
            # highlight slightly offset toward the top-left light source
            d.line([(a[0] - w * 0.12, a[1] - w * 0.12), (b[0] - w * 0.12, b[1] - w * 0.12)],
                   fill=light, width=max(1, int(w * 0.22)))
        all_jumps += jumps
    if show_jumps:
        for x0, y0, x1, y1 in all_jumps:
            d.line([P(x0, y0), P(x1, y1)], fill=(230, 30, 30), width=max(1, ss))
    return img.resize((W // ss, H // ss), Image.LANCZOS)


def side_by_side(original: np.ndarray, preview: Image.Image, fabric="#f4f1ea", title=None) -> Image.Image:
    H = preview.height
    o = Image.fromarray(original)
    o = o.resize((max(1, int(o.width * H / o.height)), H), Image.LANCZOS)
    gap = 24
    head = 40
    out = Image.new("RGB", (o.width + preview.width + 3 * gap, H + head + gap), (255, 255, 255))
    out.paste(o, (gap, head))
    out.paste(preview, (o.width + 2 * gap, head))
    d = ImageDraw.Draw(out)
    f = _font(20)
    d.text((gap, 8), "original", fill=(60, 60, 60), font=f)
    d.text((o.width + 2 * gap, 8), title or "stitch preview", fill=(60, 60, 60), font=f)
    return out


def regions_map(labels: np.ndarray, colors, regions, px_per_mm: float, scale: int = 1) -> Image.Image:
    """Colour-coded region map with ids and stitch type letters (F/S/R/-) for overrides."""
    H, W = labels.shape
    img = np.full((H, W, 3), 255, np.uint8)
    for i, c in enumerate(colors):
        lite = np.array(c) * 0.55 + 255 * 0.45
        img[labels == i] = lite.astype(np.uint8)
    # boundaries
    edge = np.zeros((H, W), bool)
    edge[:, 1:] |= labels[:, 1:] != labels[:, :-1]
    edge[1:, :] |= labels[1:, :] != labels[:-1, :]
    img[edge] = (90, 90, 90)
    im = Image.fromarray(img)
    if scale != 1:
        im = im.resize((W * scale, H * scale), Image.NEAREST)
    d = ImageDraw.Draw(im)
    f = _font(max(12, int(min(W, H) * scale / 45)))
    letter = {"fill": "F", "satin": "S", "run": "R", "skip": "-"}
    for r in regions:
        px = r.poly.representative_point()
        cx, cy = px.x * px_per_mm * scale, px.y * px_per_mm * scale
        txt = f"r{r.id}{letter.get(r.kind, '?')}"
        d.text((cx, cy), txt, fill=(0, 0, 0), font=f, anchor="mm", stroke_width=2, stroke_fill=(255, 255, 255))
    return im


def _font(size: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/Library/Fonts/Arial.ttf", "C:/Windows/Fonts/arial.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)
