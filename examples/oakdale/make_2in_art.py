"""Artwork edit for the 2" Oakdale: symmetric ears and clean, sewable antlers.

In the original art the left ear is larger and droops more than the right, and both are
separated from the antler beams by hairline slits that vanish at 2". This mirrors the RIGHT
ear (the one that fits next to the right antler) onto the left side. The antlers grow straight
out of the ears (user's choice - no slit). The original antler tines are ~0.5 mm wide with
~0.4 mm gaps at 2" (they sew as blobs), so the antlers are redrawn as tapered strokes along the
original paths: one beam + one long tine per side (the right antler is boxed in by the
state outline - there's no room for a third prong to stay separate when sewn), every stroke >= ~0.9 mm.

    python examples/oakdale/make_2in_art.py   ->  examples/oakdale/source_2in_ears.png
"""
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = Path(__file__).parent
AXIS = 281            # deer centre line (source px): middle of the neck and of the two inner tines
BOTTOM = 242          # band ends above the neck sides (below this the original neck is kept)
GAP_PX = 0             # gap kept above each ear (~1.2 mm in the art -> ~0.7 mm visible after pull comp)


def is_red(a):
    return (a[..., 0] > 120) & (a[..., 1] < 90) & (a[..., 2] < 90)


def slit_line(red, x_range, y_range):
    """For each column: y of the middle of the white slit between antler (above) and ear (below)."""
    ys = {}
    y0, y1 = y_range
    for x in range(*x_range):
        col = red[y0:y1, x]
        whites = np.nonzero(~col)[0]
        reds = np.nonzero(col)[0]
        if len(whites) and len(reds) and reds.min() < whites.min():   # red above, then white
            run = whites[whites < (reds[reds > whites.min()].min() if (reds > whites.min()).any() else y1)]
            if len(run):
                ys[x] = y0 + int(run.mean())
    return ys


def reddish(a):
    a = a.astype(int)
    return (a[..., 0] - a[..., 1] > 12)            # red incl. faint anti-aliased pink fringe


def main(src=HERE / "source.png", out=HERE / "source_2in_ears.png"):
    img = np.array(Image.open(src).convert("RGB"))
    red = is_red(img)
    H, W = red.shape
    bg = np.array([255, 255, 255], np.uint8)

    # band to mirror (right half -> left half): below the right antler slit over the ear,
    # below the head top between the tines
    rs = slit_line(red, (318, 400), (175, 210))
    def top(xr):
        if xr in rs:
            return rs[xr]
        if xr < 318:
            return 197                                 # head top between the tines
        return rs[max(rs)] if rs else 190
    ls = slit_line(red, (128, 240), (160, 205))
    def ltop(xl):
        return ls.get(xl, 172 if xl < min(ls or [999]) else 197)

    # 1. erase the old left ear: reddish pixels below the left slit, left of the axis band
    for xl in range(118, AXIS):
        y0 = ltop(xl) + 1
        col = img[y0:BOTTOM, xl]
        col[reddish(col)] = bg
    # 2. copy the mirrored right side into the left
    for xr in range(AXIS, 402):
        xl = 2 * AXIS - xr
        y0 = top(xr) + 1
        img[y0:BOTTOM, xl] = img[y0:BOTTOM, xr]

    # 3. (optional) clean gap above each ear - off: the antlers grow out of the ears
    red2 = is_red(img)
    for side, cols in ([] if GAP_PX <= 0 else (("R", (326, 402)), ("L", (2 * AXIS - 401, 2 * AXIS - 325)))):
        ear = np.zeros_like(red2)
        for x in range(*cols):
            xr = x if side == "R" else 2 * AXIS - x
            y0 = top(xr) + 1
            ear[y0:250, x] = red2[y0:250, x]
        lab, n = ndimage.label(ear)
        if n:
            sizes = ndimage.sum(ear, lab, range(1, n + 1))
            ear = lab == (1 + int(np.argmax(sizes)))
        band = ndimage.binary_dilation(ear, iterations=GAP_PX) & ~ear
        yy = np.nonzero(ear)[0]
        rows = np.arange(H)[:, None]
        colsx = np.arange(W)[None, :]
        keep_out = (colsx < 2 * AXIS - 326) if side == "L" else (colsx > 326)
        cut = band & (rows < yy.mean()) & keep_out
        img[cut & reddish(img)] = bg

    # 4. remove the geese (not sewn at this size) and redraw the antlers as clean tapered strokes
    gx0, gy0, gx1, gy1 = GEESE_BOX
    sub_ = img[gy0:gy1, gx0:gx1].astype(int)
    gray = (np.abs(sub_[..., 0] - sub_[..., 1]) < 25) & (np.abs(sub_[..., 1] - sub_[..., 2]) < 25) & (sub_[..., 0] < 200)
    img[gy0:gy1, gx0:gx1][gray] = bg
    redc = np.median(img[is_red(img)], axis=0).astype(np.uint8)
    for zone in ANTLER_ERASE:
        m = np.array(_poly_mask(zone, W, H))
        img[m & reddish(img)] = bg
    canvas = Image.fromarray(img)
    for pts, w0, w1 in ANTLER_STROKES:
        _taper(canvas, pts, w0, w1, tuple(int(c) for c in redc))
    canvas.save(out)
    return out


# source-pixel coordinates (11.3 px/mm at 2"). One antler designed on the right (following the
# original, incl. its crossing with the state outline), mirrored for the left; the left tips stop
# short of the outline's top edge (y >= 52) so they don't merge into it.
ANTLER_ERASE = [
    [(98, 42), (250, 42), (250, 118), (240, 138), (240, 181), (98, 181)],          # left antler
    [(382, 0), (476, 0), (476, 146), (440, 148), (405, 141), (382, 127)],          # right antler upper part
    [(318, 158), (368, 140), (372, 152), (366, 168), (340, 181), (318, 181)],      # right beam base (re-rooted in the ear)
]
RIGHT_ANTLER = [   # (centre line, start width px, end width px)
    # beam grows out of the top of the ear, sweeps out across the state outline, then up
    ([(336, 192), (358, 173), (384, 156), (405, 143), (421, 128), (431, 108), (434, 84), (430, 60), (422, 38), (417, 22)], 17, 9),
    ([(398, 146), (396, 112), (394, 78), (392, 46)], 13, 7),          # long tine, centred between the state outline and the beam
]


def _mirror(stroke, y_min=None):
    pts, w0, w1 = stroke
    out = [(2 * AXIS - x, y) for x, y in pts]
    if y_min is not None:
        kept = [p for p in out if p[1] >= y_min]
        if len(kept) < len(out):          # end exactly at y_min
            i = len(kept)
            a, b = out[i - 1], out[i]
            t = (a[1] - y_min) / max(a[1] - b[1], 1e-9)
            kept.append((a[0] + (b[0] - a[0]) * t, y_min))
        out = kept
    return out, w0, w1


ANTLER_STROKES = RIGHT_ANTLER + [_mirror(s_, y_min=54) for s_ in RIGHT_ANTLER]
GEESE_BOX = (150, 40, 345, 160)   # geese are not sewn at 2": clear them from the art


def _poly_mask(pts, W, H):
    from PIL import ImageDraw
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).polygon(pts, fill=1)
    return np.array(m).astype(bool)


def _taper(canvas, pts, w0, w1, color):
    """Stroke with width going linearly w0 -> w1 and round ends (drawn as overlapping discs)."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(canvas)
    seg = [np.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1)]
    total = sum(seg)
    acc = 0.0
    for i, L in enumerate(seg):
        n = max(1, int(L * 2))
        for k in range(n + 1):
            t = k / n
            x = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t
            y = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t
            r = (w0 + (w1 - w0) * ((acc + L * t) / total)) / 2
            d.ellipse([x - r, y - r, x + r, y + r], fill=color)
        acc += L


if __name__ == "__main__":
    print(main())
