"""Load, resize and clean the source image."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .config import Config


@dataclass
class Prepared:
    rgb: np.ndarray            # HxWx3 uint8, working resolution
    alpha_mask: np.ndarray     # HxW bool, True where the source was transparent
    original: np.ndarray       # source RGB (for side-by-side previews)
    width_mm: float
    height_mm: float
    scale_note: str | None     # set if the design was shrunk to fit the hoop


def target_size_mm(cfg: Config, w_px: int, h_px: int) -> tuple[float, float, str | None]:
    aspect = h_px / w_px
    w = cfg.width_mm
    h = w * aspect
    if cfg.height_mm and h > cfg.height_mm:
        h = cfg.height_mm
        w = h / aspect
    note = None
    hw, hh = (s - 2 * cfg.hoop_margin_mm for s in cfg.hoop_mm)
    # allow rotating the design 90 degrees in the hoop - the machine can do that
    fits = (w <= hw and h <= hh) or (w <= hh and h <= hw)
    if not fits:
        f = min(max(hw, hh) / max(w, h), min(hw, hh) / min(w, h))
        note = f"Design {w:.0f}x{h:.0f}mm shrunk by {f:.2f} to fit hoop {cfg.hoop_mm[0]:.0f}x{cfg.hoop_mm[1]:.0f}mm"
        w, h = w * f, h * f
    return w, h, note


def load_image(path: str) -> tuple[np.ndarray, np.ndarray]:
    img = Image.open(path)
    img = img.convert("RGBA")
    arr = np.array(img)
    rgb = arr[..., :3].copy()
    alpha = arr[..., 3]
    transparent = alpha < 128
    # composite semi-transparent pixels over white so antialiased edges look sane
    a = (alpha.astype(np.float32) / 255.0)[..., None]
    rgb = (rgb.astype(np.float32) * a + 255.0 * (1 - a)).astype(np.uint8)
    return rgb, transparent


def strip_edge_lines(rgb: np.ndarray, tol: int = 40, max_depth: int = 3) -> np.ndarray:
    """Paint over 1-3px frame lines on the image edge (screenshot/export artifacts)."""
    rgb = rgb.copy()
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]).astype(int)
    bg = np.median(border, axis=0)
    diff = np.abs(rgb.astype(int) - bg).sum(-1) > tol
    views = [(lambda k: (k, slice(None))), (lambda k: (-1 - k, slice(None))),
             (lambda k: (slice(None), k)), (lambda k: (slice(None), -1 - k))]
    for v in views:
        depth = 0
        while depth < max_depth and diff[v(depth)].mean() > 0.6:
            depth += 1
        if 0 < depth < max_depth and diff[v(depth)].mean() < 0.3:
            for k in range(depth):
                rgb[v(k)] = bg.astype(np.uint8)
    return rgb


def autocrop(rgb: np.ndarray, transparent: np.ndarray, tol: int = 40):
    """Trim uniform background margins so width_mm means the stitched width."""
    smooth = cv2.medianBlur(rgb, 5)
    border = np.concatenate([smooth[0], smooth[-1], smooth[:, 0], smooth[:, -1]]).astype(int)
    bg = np.median(border, axis=0)
    fg = (np.abs(smooth.astype(int) - bg).sum(-1) > tol) & ~transparent
    fg = cv2.morphologyEx(fg.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)).astype(bool)
    if fg.sum() < 50:
        return rgb, transparent
    ys, xs = np.nonzero(fg)
    pad = 2
    y0, y1 = max(0, ys.min() - pad), min(rgb.shape[0], ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(rgb.shape[1], xs.max() + pad + 1)
    return rgb[y0:y1, x0:x1], transparent[y0:y1, x0:x1]


def prepare(path: str, cfg: Config) -> Prepared:
    rgb, transparent = load_image(path)
    if cfg.background != "keep":
        rgb = strip_edge_lines(rgb)
        rgb, transparent = autocrop(rgb, transparent)
    h_px, w_px = rgb.shape[:2]
    w_mm, h_mm, note = target_size_mm(cfg, w_px, h_px)
    W = max(8, int(round(w_mm * cfg.px_per_mm)))
    H = max(8, int(round(h_mm * cfg.px_per_mm)))
    interp = cv2.INTER_AREA if W < w_px else cv2.INTER_CUBIC
    work = cv2.resize(rgb, (W, H), interpolation=interp)
    tmask = cv2.resize(transparent.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST).astype(bool)

    if cfg.denoise > 0:
        if cfg.mode == "photo":
            # flatten textures (fur, skin) into paintable regions
            sp = 6 + 3 * cfg.denoise
            sr = 14 + 6 * cfg.denoise
            work = cv2.pyrMeanShiftFiltering(work, sp, sr)
        else:
            d = 3 + 2 * cfg.denoise
            work = cv2.bilateralFilter(work, d, 20 + 10 * cfg.denoise, d)
    return Prepared(work, tmask, rgb, w_mm, h_mm, note)
