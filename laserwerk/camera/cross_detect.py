"""Find burned crosses in a photo (pure functions, no hardware).

detect_cross(): one cross near an expected pixel position -> its centre in pixels.
find_two_crosses(): crosses A (left) and B (right) of one head camera photo.
OpenCV is used for the labelling when it is installed, else plain numpy.
"""
from __future__ import annotations

import numpy as np


def _gray(img: np.ndarray) -> np.ndarray:
    a = np.asarray(img)
    if a.ndim == 3:
        a = a[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    return a.astype(np.float32)


def _label(mask: np.ndarray) -> tuple[np.ndarray, int]:
    try:
        import cv2
        n, lab = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
        return lab, int(n) - 1
    except Exception:  # noqa: BLE001  numpy fallback (flood fill)
        lab = np.zeros(mask.shape, np.int32)
        n = 0
        h, w = mask.shape
        for y0, x0 in zip(*np.nonzero(mask)):
            if lab[y0, x0]:
                continue
            n += 1
            lab[y0, x0] = n
            stack = [(y0, x0)]
            while stack:
                y, x = stack.pop()
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not lab[yy, xx]:
                            lab[yy, xx] = n
                            stack.append((yy, xx))
        return lab, n


def _blobs(img: np.ndarray, box: tuple[int, int, int, int] | None = None, min_area: int = 6):
    """(cx, cy, area, extent) of dark (or bright) marks inside box = (x0, y0, x1, y1)."""
    g = _gray(img)
    x0, y0, x1, y1 = box if box is not None else (0, 0, g.shape[1], g.shape[0])
    sub = g[y0:y1, x0:x1]
    if sub.size == 0:
        return []
    try:
        import cv2
        sub = cv2.GaussianBlur(sub, (3, 3), 0)
    except Exception:  # noqa: BLE001
        pass
    med = float(np.median(sub))
    dev = sub - med
    mad = max(1.0, float(np.median(np.abs(dev))) * 1.4826)
    # burn marks are normally darker than the material; if the bright side is clearly stronger, use it
    dark, bright = float(-dev.min()), float(dev.max())
    d = -dev if dark >= bright * 0.8 else dev
    peak = float(d.max())
    if peak < max(12.0, 8 * mad):
        return []
    mask = d > max(6 * mad, 0.35 * peak)
    lab, n = _label(mask)
    out = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(lab == i)
        if len(xs) < min_area:
            continue
        w8 = np.clip(d[ys, xs], 1e-6, None)
        cx = float((xs * w8).sum() / w8.sum()) + x0
        cy = float((ys * w8).sum() / w8.sum()) + y0
        ext = float(max(xs.max() - xs.min(), ys.max() - ys.min()) + 1)
        out.append((cx, cy, int(len(xs)), ext))
    return out


def detect_cross(img: np.ndarray, expected_px, radius_px: float | None = None):
    """Centre (x, y) in pixels of the cross nearest to expected_px, or None. A mark counts
    as a cross when it fills only a small part of its box (thin arms, not a filled spot)."""
    g = np.asarray(img)
    h, w = g.shape[:2]
    ex, ey = float(expected_px[0]), float(expected_px[1])
    r = float(radius_px) if radius_px else 0.25 * min(w, h)
    box = (max(0, int(ex - r)), max(0, int(ey - r)), min(w, int(ex + r) + 1), min(h, int(ey + r) + 1))
    best, best_d = None, 1e18
    for cx, cy, area, ext in _blobs(g, box):
        if ext < 5 or area / (ext * ext) > 0.6:
            continue
        d = (cx - ex) ** 2 + (cy - ey) ** 2
        if d < best_d:
            best, best_d = (cx, cy), d
    return best


def find_two_crosses(img: np.ndarray, expected_a=None, expected_b=None, radius_px: float | None = None):
    """((xa, ya), (xb, yb)) with A the left cross, or None. Without expected positions the two
    best crosses of the whole photo are taken (largest, similar size, A left of B)."""
    g = np.asarray(img)
    if expected_a is not None and expected_b is not None:
        a = detect_cross(g, expected_a, radius_px)
        b = detect_cross(g, expected_b, radius_px)
        if a is None or b is None or np.hypot(a[0] - b[0], a[1] - b[1]) < 4:
            return None
        return (a, b) if a[0] <= b[0] else (b, a)
    cands = [c for c in _blobs(g) if c[3] >= 5 and c[2] / (c[3] * c[3]) <= 0.6]
    cands.sort(key=lambda c: -c[2])
    cands = cands[:6]
    best, score = None, 0.0
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            s = min(cands[i][2], cands[j][2]) / max(cands[i][2], cands[j][2])
            if s > score and s > 0.4:
                best, score = (cands[i], cands[j]), s
    if best is None:
        return None
    a, b = sorted(best, key=lambda c: c[0])
    return (a[0], a[1]), (b[0], b[1])


def measure_head_offset(img: np.ndarray, head_xy, world_a, world_b, expected_a=None, expected_b=None):
    """Head camera alignment from one photo of two burned crosses at known bed positions
    (A left, B right). Returns (HeadCalibration, (px_a, px_b)) or None when the crosses are not found."""
    from .calib import HeadCalibration
    found = find_two_crosses(img, expected_a, expected_b)
    if found is None:
        return None
    h, w = np.asarray(img).shape[:2]
    cal = HeadCalibration.fit_two_points(head_xy, found[0], found[1], world_a, world_b, (w, h))
    return cal, found
