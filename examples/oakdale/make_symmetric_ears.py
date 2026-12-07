"""Artwork edit for the 2" Oakdale: make the deer's ears symmetric.

In the original art the left ear is larger and droops more than the right, and both are
separated from the antler beams by hairline slits that vanish at 2". This mirrors the RIGHT
ear (the one that fits next to the right antler) onto the left side, and cuts a clean gap above
each ear so they read as separate shapes when stitched.

    python examples/oakdale/make_symmetric_ears.py   ->  examples/oakdale/source_2in_ears.png
"""
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = Path(__file__).parent
AXIS = 281            # deer centre line (source px): middle of the neck and of the two inner tines
BOTTOM = 242          # band ends above the neck sides (below this the original neck is kept)
GAP_PX = 14            # gap kept above each ear (~1.2 mm in the art -> ~0.7 mm visible after pull comp)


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

    # 3. clean gap above each ear so it reads as its own shape (outside the neck only)
    red2 = is_red(img)
    for side, cols in (("R", (326, 402)), ("L", (2 * AXIS - 401, 2 * AXIS - 325))):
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

    Image.fromarray(img).save(out)
    return out


if __name__ == "__main__":
    print(main())
