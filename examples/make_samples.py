"""Generate the synthetic sample images used by tests and the README."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).parent
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def logo():
    S = 1000
    im = Image.new("RGB", (S, S), "white")
    d = ImageDraw.Draw(im)
    d.ellipse([60, 60, S - 60, S - 60], fill="#1f4e9c")
    d.ellipse([150, 150, S - 150, S - 150], fill="#f2c230")
    cx, cy, R, r = S / 2, S / 2 - 40, 260, 110
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rad = R if i % 2 == 0 else r
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    d.polygon(pts, fill="#c8102e")
    f = ImageFont.truetype(FONT, 120)
    d.text((S / 2, 760), "SEW", font=f, fill="#1f4e9c", anchor="mm")
    im = im.filter(ImageFilter.GaussianBlur(1.2))  # antialiasing like a real export
    im.save(HERE / "logo.png")


def cartoon():
    S = 1000
    im = Image.new("RGB", (S, S), "white")
    d = ImageDraw.Draw(im)
    K = "#151515"
    # flower petals
    for i in range(6):
        a = i * math.pi / 3
        x, y = 500 + 200 * math.cos(a), 420 + 200 * math.sin(a)
        d.ellipse([x - 130, y - 130, x + 130, y + 130], fill="#ee7fb0", outline=K, width=14)
    d.ellipse([360, 280, 640, 560], fill="#ffd23f", outline=K, width=14)
    # eyes + smile
    d.ellipse([430, 370, 470, 430], fill=K)
    d.ellipse([530, 370, 570, 430], fill=K)
    d.arc([440, 400, 560, 500], 20, 160, fill=K, width=10)
    # stem and leaf
    d.rectangle([488, 650, 512, 940], fill="#3f9b3a", outline=K, width=8)
    d.ellipse([520, 740, 700, 830], fill="#5cc24f", outline=K, width=10)
    im = im.filter(ImageFilter.GaussianBlur(1.0))
    im.save(HERE / "cartoon.png")


def photo_like():
    """A shaded 'apple' with noise - stands in for a photo in tests."""
    import numpy as np
    S = 800
    y, x = np.mgrid[0:S, 0:S]
    rng = np.random.default_rng(1)
    bg = np.stack([np.full((S, S), 205), np.full((S, S), 215), np.full((S, S), 225)], -1).astype(float)
    r = np.hypot(x - 400, y - 440)
    body = r < 280
    shade = np.clip(1.15 - np.hypot(x - 320, y - 360) / 420, 0.35, 1.2)
    apple = np.stack([200 * shade, 30 * shade, 35 * shade], -1)
    img = np.where(body[..., None], apple, bg)
    leaf = ((x - 470) ** 2 / 90 ** 2 + (y - 150) ** 2 / 40 ** 2) < 1
    img[leaf] = [60, 140, 50]
    stem = (abs(x - 405) < 10) & (y > 110) & (y < 200)
    img[stem] = [90, 60, 30]
    img += rng.normal(0, 9, img.shape)
    Image.fromarray(np.clip(img, 0, 255).astype("uint8")).save(HERE / "photo_like.png")


if __name__ == "__main__":
    logo(); cartoon(); photo_like()
    print("samples written to", HERE)
