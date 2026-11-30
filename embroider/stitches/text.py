"""Render text / monograms to an image that the normal pipeline then digitises.

Letters come out as satin columns automatically when strokes are narrow enough
(the satin/fill decision in the planner), so bold sans fonts at >= 8mm cap height
give the cleanest results.
"""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

DEFAULT_FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]


def render_text(text: str, out_path: str, font: str | None = None, color: str = "#1d2a6b",
                px_height: int = 400, line_spacing: float = 1.15) -> str:
    paths = [font] if font else DEFAULT_FONTS
    f = None
    for p in paths:
        try:
            f = ImageFont.truetype(p, px_height)
            break
        except (OSError, TypeError):
            continue
    if f is None:
        raise FileNotFoundError("No usable font found; pass --font /path/to/font.ttf")
    lines = text.split("\\n") if "\\n" in text else text.splitlines() or [text]
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    boxes = [probe.textbbox((0, 0), ln, font=f) for ln in lines]
    w = max(b[2] - b[0] for b in boxes)
    lh = int(px_height * line_spacing)
    pad = px_height // 5
    img = Image.new("RGBA", (w + 2 * pad, lh * len(lines) + 2 * pad), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    for i, (ln, b) in enumerate(zip(lines, boxes)):
        x = pad + (w - (b[2] - b[0])) // 2 - b[0]
        d.text((x, pad + i * lh - b[1] // 2), ln, font=f, fill=color)
    img = img.crop(img.getbbox()) if img.getbbox() else img
    canvas = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (255, 255, 255, 0))
    canvas.paste(img, (pad, pad))
    canvas.save(out_path)
    return out_path
