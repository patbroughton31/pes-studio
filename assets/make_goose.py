"""Draw a clean flying-goose silhouette (Canada goose, wings raised, flying right).
Used via `overrides: {rNN: {replace_with: assets/goose_flying.png}}` to replace geese that are
too low-resolution in a source image to keep their neck/head/wing structure."""
import math
from pathlib import Path
from PIL import Image, ImageDraw

S = 12  # px per unit; drawing space is 100 x 60 units


def P(pts):
    return [(x * S, y * S) for x, y in pts]


def ellipse(cx, cy, rx, ry, rot_deg, n=48):
    t = math.radians(rot_deg)
    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        out.append((cx + x * math.cos(t) - y * math.sin(t), cy + x * math.sin(t) + y * math.cos(t)))
    return out


def main(out=Path(__file__).with_name("goose_flying.png")):
    im = Image.new("L", (100 * S, 60 * S), 0)
    d = ImageDraw.Draw(im)
    d.polygon(P(ellipse(44, 41, 19, 7.5, -12)), fill=255)                     # body
    d.polygon(P([(26, 42), (13, 38), (15, 44), (13, 49), (28, 47)]), fill=255)  # tail
    d.line(P([(58, 37), (68, 33), (78, 30), (86, 29)]), fill=255, width=int(4.2 * S), joint="curve")  # neck
    d.polygon(P(ellipse(88, 28.5, 5.5, 3.6, -8)), fill=255)                   # head
    d.polygon(P([(91, 27), (99, 29.5), (91, 31)]), fill=255)                  # bill
    # near wing: raised, swept back, three feather tips
    # (broad tips, no small feather notches: they can't be sewn at ~10 mm)
    d.polygon(P([(36, 38), (52, 37), (47, 26), (40, 14), (33, 4), (27, 6), (25, 14), (30, 26)]), fill=255)
    # far wing: higher and narrower, behind the near wing
    d.polygon(P([(48, 36), (58, 36), (60, 24), (62, 10), (57, 10), (52, 23)]), fill=255)
    im.save(out)
    return out


if __name__ == "__main__":
    print(main())
