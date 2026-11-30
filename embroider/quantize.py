"""Reduce the image to a handful of thread colours and find the background."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from sklearn.cluster import KMeans

from .config import Config
from .preprocess import Prepared
from .threads import delta_e, hex_to_rgb, nearest_index, to_lab

BG = -1


@dataclass
class Quantized:
    labels: np.ndarray          # HxW int, BG (-1) for background
    colors: list[tuple]         # rgb per label index
    background_rgb: tuple | None
    notes: list[str]


def _kmeans(lab_pixels: np.ndarray, k: int, seed: int = 0) -> np.ndarray:
    n = len(lab_pixels)
    rng = np.random.default_rng(seed)
    sample = lab_pixels[rng.choice(n, size=min(n, 60000), replace=False)]
    k = max(1, min(k, len(np.unique(sample.round(0), axis=0))))
    km = KMeans(n_clusters=k, n_init=4, random_state=seed).fit(sample)
    return km.cluster_centers_


def _assign(lab_img: np.ndarray, centers_lab: np.ndarray) -> np.ndarray:
    flat = lab_img.reshape(-1, 3)
    best = np.full(len(flat), np.inf)
    idx = np.zeros(len(flat), np.int32)
    for i, c in enumerate(centers_lab):
        d = ((flat - c) ** 2).sum(1)
        upd = d < best
        best[upd] = d[upd]
        idx[upd] = i
    return idx.reshape(lab_img.shape[:2])


def _lab_to_rgb(lab_centers: np.ndarray) -> list[tuple]:
    from skimage.color import lab2rgb
    rgb = lab2rgb(lab_centers.reshape(-1, 1, 3)).reshape(-1, 3)
    return [tuple(int(round(c * 255)) for c in row) for row in np.clip(rgb, 0, 1)]


def majority_filter(labels: np.ndarray, radius: int) -> np.ndarray:
    """Categorical smoothing: each pixel takes the most common label around it."""
    if radius <= 0:
        return labels
    vals = np.unique(labels)
    k = 2 * radius + 1
    best = np.full(labels.shape, -1e9, np.float32)
    out = labels.copy()
    for v in vals:
        score = cv2.blur((labels == v).astype(np.float32), (k, k))
        score += (labels == v) * 1e-3  # ties keep the current label
        upd = score > best
        out[upd] = v
        best[upd] = score[upd]
    return out


def quantize(prep: Prepared, cfg: Config) -> Quantized:
    notes: list[str] = []
    lab = to_lab(prep.rgb)
    valid = ~prep.alpha_mask

    if cfg.palette:
        colors = [hex_to_rgb(h) for h in cfg.palette]
        centers = to_lab(np.array(colors))
        # include a background candidate so it isn't forced into a thread colour
        extra_bg = None
        if cfg.background not in ("keep",):
            border = np.concatenate([prep.rgb[0], prep.rgb[-1], prep.rgb[:, 0], prep.rgb[:, -1]])
            bg_rgb = tuple(int(c) for c in np.median(border, axis=0))
            if min(delta_e(bg_rgb, c) for c in colors) > 8:
                extra_bg = bg_rgb
                colors.append(bg_rgb)
                centers = to_lab(np.array(colors))
        labels = _assign(lab, centers)
    else:
        k = cfg.max_colors + (0 if cfg.background == "keep" else 1)
        centers = _kmeans(lab[valid], k)
        # merge near-duplicate clusters
        merged = True
        while merged and len(centers) > 1:
            merged = False
            d = np.linalg.norm(centers[:, None] - centers[None], axis=-1)
            np.fill_diagonal(d, 1e9)
            i, j = np.unravel_index(d.argmin(), d.shape)
            if d[i, j] < cfg.merge_delta_e:
                centers = np.delete(centers, j, axis=0)
                merged = True
        labels = _assign(lab, centers)
        # recompute centres as true means so colours aren't muddy
        centers = np.array([lab[labels == i].mean(0) if (labels == i).any() else centers[i]
                            for i in range(len(centers))])
        colors = _lab_to_rgb(centers)
        extra_bg = None

    labels = labels.astype(np.int32)
    labels[prep.alpha_mask] = BG

    # ---- background --------------------------------------------------------
    bg_rgb = None
    bg_label = None
    if cfg.background == "keep":
        pass
    elif cfg.background == "grabcut":
        bg_mask = _grabcut(prep.rgb)
        labels[bg_mask] = BG
        notes.append("background removed with GrabCut (subject assumed centred)")
    elif cfg.background == "auto":
        if extra_bg is not None:
            bg_label = len(colors) - 1
        else:
            border = np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])
            border = border[border != BG]
            if len(border):
                vals, counts = np.unique(border, return_counts=True)
                if counts.max() / len(border) > 0.5:
                    bg_label = int(vals[counts.argmax()])
    else:
        bg_label, d = nearest_index(hex_to_rgb(cfg.background), colors)
        if d > 25:
            notes.append(f"background {cfg.background} not found in image (closest dE {d:.0f})")
            bg_label = None

    if bg_label is not None:
        bg_rgb = colors[bg_label]
        labels[labels == bg_label] = BG

    # ---- user merges / drops ---------------------------------------------
    for pair in cfg.merge:
        a, _ = nearest_index(hex_to_rgb(pair[0]), colors)
        for h in pair[1:]:
            b, _ = nearest_index(hex_to_rgb(h), colors)
            if a != b:
                labels[labels == b] = a
    for h in cfg.drop:
        i, d = nearest_index(hex_to_rgb(h), colors)
        if d < 25:
            labels[labels == i] = BG

    # compact label ids, dropping unused colours
    used = [i for i in range(len(colors)) if (labels == i).any()]
    remap = {old: new for new, old in enumerate(used)}
    out = np.full_like(labels, BG)
    for old, new in remap.items():
        out[labels == old] = new
    colors = [colors[i] for i in used]

    # if k-means produced more stitch colours than allowed, fold the smallest into neighbours
    while len(colors) > cfg.max_colors and not cfg.palette:
        areas = [(out == i).sum() for i in range(len(colors))]
        s = int(np.argmin(areas))
        others = [c for i, c in enumerate(colors) if i != s]
        t, _ = nearest_index(colors[s], others)
        t = t if t < s else t + 1
        out[out == s] = t
        out[out > s] -= 1
        colors.pop(s)
    return Quantized(out, colors, bg_rgb, notes)


def _grabcut(rgb: np.ndarray) -> np.ndarray:
    h, w = rgb.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    rect = (int(w * 0.04), int(h * 0.04), int(w * 0.92), int(h * 0.92))
    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), mask, rect, bgd, fgd, 5, cv2.GC_INIT_WITH_RECT)
    return (mask == cv2.GC_BGD) | (mask == cv2.GC_PR_BGD)
