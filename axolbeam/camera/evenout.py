""
from __future__ import annotations

import math

import numpy as np

SMALL = 48               # longer side (px) of the small copies that are measured on
_MIN_PICTURES = 4        # below that the motif cannot be told from the fall-off
_MAX_FALL = math.log(4.0)
_MAX_GAIN = math.log(1.6)


def small_copy(img: np.ndarray) -> np.ndarray:
    """The picture as it is measured on (8 bit, at most SMALL long)."""
    import cv2
    h, w = img.shape[:2]
    k = min(1.0, SMALL / max(w, h))
    size = (max(4, round(w * k)), max(4, round(h * k)))
    return cv2.resize(img[..., :3], size, interpolation=cv2.INTER_AREA)


def _terms(u, v) -> np.ndarray:
    """Smooth surface up to the 4th order, without the constant; u, v from -1 to 1 over the picture."""
    return np.stack([u ** a * v ** b for n in range(1, 5) for a in range(n, -1, -1) for b in (n - a,)], -1)


def _fit(a: np.ndarray, y: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Weighted least squares that lets single wrong rows (motif, text) count little."""
    c = np.zeros(a.shape[1])
    ridge = np.eye(a.shape[1]) * 1e-3 * max(1.0, float(w.sum()))
    r = w
    for _ in range(6):
        aw = a * r[:, None]
        c = np.linalg.solve(a.T @ aw + ridge * 1e-2, aw.T @ y)
        r = w / np.maximum(1.0, np.abs(y - a @ c) / 0.03)
    return c


def _pairs(ms, sizes, rng):
    """(i, j, u_i, v_i, u_j, v_j) per two overlapping pictures: shares 0..1 of the same bed spots in both."""
    m = np.asarray(ms, float)
    wh = np.array([(s[1], s[0]) for s in sizes], float)
    k = np.hypot(m[:, 0], m[:, 1])
    mid = np.stack([m[:, 0] * wh[:, 0] / 2 + m[:, 2] * wh[:, 1] / 2 + m[:, 4],
                    m[:, 1] * wh[:, 0] / 2 + m[:, 3] * wh[:, 1] / 2 + m[:, 5]], 1)
    rad = k * np.hypot(wh[:, 0], wh[:, 1]) / 2
    gu, gv = (g.ravel() for g in np.meshgrid((np.arange(24) + .5) / 24, (np.arange(18) + .5) / 18))
    for i in range(len(m)):
        x = m[i, 0] * gu * wh[i, 0] + m[i, 2] * gv * wh[i, 1] + m[i, 4]
        y = m[i, 1] * gu * wh[i, 0] + m[i, 3] * gv * wh[i, 1] + m[i, 5]
        far = np.hypot(*(mid[i + 1:] - mid[i]).T)
        for j in i + 1 + np.flatnonzero(far < rad[i] + rad[i + 1:]):
            dx, dy = x - m[j, 4], y - m[j, 5]
            u = (m[j, 0] * dx + m[j, 1] * dy) / k[j] ** 2 / wh[j, 0]
            v = (m[j, 2] * dx + m[j, 3] * dy) / k[j] ** 2 / wh[j, 1]
            on = np.flatnonzero((u > 0) & (u < 1) & (v > 0) & (v < 1))
            if len(on) >= 6:
                if len(on) > 60:
                    on = rng.choice(on, 60, replace=False)
                yield i, int(j), gu[on], gv[on], u[on], v[on]


def _at(img, u, v):
    h, w = img.shape[:2]
    return img[np.minimum((v * h).astype(int), h - 1), np.minimum((u * w).astype(int), w - 1)]


class Evening:
    """What to correct: the surface per colour (3 x 14), the brightness per picture and colour (n x 3) and, for a
    scan in black and white, the share of each colour in it."""

    def __init__(self, fall: np.ndarray, gains: np.ndarray, gray: tuple | None = None):
        self.fall, self.gains, self.gray = fall, gains, gray
        self._fields: dict = {}

    def factor(self, i: int, h: int, w: int) -> np.ndarray:
        """Factor for every pixel (float32, h x w x 3) of picture i. The brightest part of the picture keeps its
        brightness, the rest is lifted to it: what is white stays white."""
        f = self._fields.get((h, w))
        if f is None:
            u, v = np.meshgrid((np.arange(w) + .5) / w * 2 - 1, (np.arange(h) + .5) / h * 2 - 1)
            f = _terms(u, v) @ self.fall.T
            f = np.exp(np.clip(np.percentile(f, 95, (0, 1)) - f, -0.1, _MAX_FALL)).astype(np.float32)
            self._fields = {(h, w): f}                  # all pictures of a scan have one size
        return f * np.exp(-self.gains[i]).astype(np.float32)

    def apply(self, i: int, img: np.ndarray) -> np.ndarray:
        out = img[..., :3].astype(np.float32) * self.factor(i, *img.shape[:2])
        if self.gray:
            out = np.repeat((out @ np.array(self.gray, np.float32))[..., None], 3, 2)
        return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def black_and_white(small) -> tuple | None:
    """Share of each colour in a black and white picture, when a colour is burnt out over much of the scan and the
    colours are therefore wrong; None: the colours are fine, or nothing better can be made of them."""
    px = np.concatenate([s.reshape(-1, 3) for s in small])
    burnt = px >= 254                                   # really at the stop; 250 may be a strong colour, well exposed
    share = burnt.mean(0)
    bad = [c for c in range(3) if share[c] > 0.4]
    # good: hardly ever burnt out and with enough light to show something
    good = [c for c in range(3) if (px[:, c] >= 250).mean() < 0.05 and np.median(px[:, c]) >= 60]
    if not bad or not good:
        return None


    for c in good:
        light = px[:, c] >= 0.8 * np.percentile(px[:, c], 98)
        if burnt[light][:, bad].mean(0).min() < 2 / 3:
            return None
    there = px[burnt[:, bad].any(1)][:, good]
    if np.median(there, 0).max() > 204:                 # nearly white, the colours are almost right
        return None
    return _shares(px, good)


def _shares(px, good) -> tuple:
    """Black and white out of the good colours, brightened as far as its light places allow."""
    top = float(np.percentile(px[:, good].mean(1), 98))
    k = min(2.0, max(1.0, 235.0 / max(1.0, top))) / len(good)
    return tuple(k if c in good else 0.0 for c in range(3))


def asked_gray(small) -> tuple:
    """Black and white because the user wants it: out of the colours that are not burnt out, else of all."""
    same = black_and_white(small)                       # the photos suggest it too: then it looks the same
    if same:
        return same
    px = np.concatenate([s.reshape(-1, 3) for s in small])
    good = [c for c in range(3) if (px[:, c] >= 254).mean() < 0.25 and np.median(px[:, c]) > 12]
    return _shares(px, good) if 0 < len(good) < 3 else (1 / 3, 1 / 3, 1 / 3)


def coloured(small) -> bool:
    """Is there any colour in the photos? A black and white camera has none to choose."""
    return any((np.ptp(s.astype(int), 2) > 12).mean() > 0.01 for s in small)


def _step(logs, good, pairs, sizes, ev: Evening | None, use) -> float:
    """How far two pictures differ at the same spot of the bed, mean over the overlaps and colours."""
    out = []
    f = None
    if ev is not None:
        h, w = logs.shape[1:3]
        f = np.log(ev.factor(0, h, w)) + ev.gains[0]
    for i, j, ui, vi, uj, vj in pairs:
        ok = _at(good[i], ui, vi) & _at(good[j], uj, vj)
        d = _at(logs[i], ui, vi) - _at(logs[j], uj, vj)
        if ev is not None:
            d = d + _at(f, ui, vi) - _at(f, uj, vj) - ev.gains[i] + ev.gains[j]
        out += [abs(float(np.median(d[ok[:, c], c]))) + float(np.median(np.abs(d[ok[:, c], c]))) for c in use
                if ok[:, c].sum() >= 6]
    return float(np.mean(out)) if out else math.nan


def measure(small, ms, sizes, show: str | None = None) -> Evening | None:
    """Measure the pictures of one scan: small copies, how each lies on the bed (qt_transform_params) and its size
    (h, w). show: "color" or "gray" as the user chose, None = what the photos suggest. None: leave the pictures as
    they are."""
    n = len(small)
    if not n or len({s.shape for s in small}) != 1:
        return None
    gray = {"color": lambda _s: None, "gray": asked_gray}.get(show, black_and_white)(small)
    plain = Evening(np.zeros((3, 14)), np.zeros((n, 3)), gray)
    ev = _measure(small, ms, sizes, gray)
    return ev if ev is not None else (plain if gray else None)


def _measure(small, ms, sizes, gray) -> Evening | None:
    n = len(small)
    if n < _MIN_PICTURES:
        return None
    px = np.stack(small)
    good = (px > 8) & (px < 250)                        # burnt out or black says nothing about the light
    # colours without light have nothing to correct; one that is burnt out in large parts cannot be measured, and
    # corrected without it the others would change the colour towards the edge: then nothing is done
    lit = [c for c in range(3) if np.median(px[..., c]) > 12]
    use = [c for c in lit if gray[c]] if gray else lit
    if not use or any((px[..., c] >= 250).mean() > 0.25 for c in use):
        return None
    logs = np.log(np.maximum(px, 1).astype(np.float32))
    h, w = logs.shape[1:3]
    pairs = list(_pairs(ms, sizes, np.random.default_rng(1)))
    u, v = np.meshgrid((np.arange(w) + .5) / w * 2 - 1, (np.arange(h) + .5) / h * 2 - 1)
    common = _terms(u, v).reshape(h * w, -1)
    fall, gains = np.zeros((3, common.shape[1])), np.zeros((n, 3))
    for c in use:
        rows, vals, wts, over = [], [], [], []
        for i, j, ui, vi, uj, vj in pairs:
            ok = _at(good[i, ..., c], ui, vi) & _at(good[j, ..., c], uj, vj)
            if ok.sum() < 6:
                continue
            ui, vi, uj, vj = ui[ok], vi[ok], uj[ok], vj[ok]
            t = _terms(ui * 2 - 1, vi * 2 - 1) - _terms(uj * 2 - 1, vj * 2 - 1)
            diff = _at(logs[i, ..., c], ui, vi) - _at(logs[j, ..., c], uj, vj)
            over.append((i, j, t, diff))
            rows.append(t - t.mean(0)); vals.append(diff - np.median(diff)); wts.append(np.ones(len(diff)))
        if not over:
            return None                                 # nothing to check the result against
        total = sum(len(x) for x in wts)
        wts = [x / total for x in wts]
        d = np.where(good[..., c], logs[..., c], np.nan).reshape(n, -1)
        full = np.isfinite(d).sum(1) >= h * w / 4
        d = d[full]
        if len(d) >= _MIN_PICTURES:
            d = d - np.nanmedian(d, 1)[:, None]
            seen = np.isfinite(d).sum(0) >= max(3, len(d) // 3)
            if seen.sum() >= h * w * 0.7:
                y = np.nanmedian(d[:, seen], 0)
                a = common[seen]
                # the more pictures, the less of the motif is left in what they have in common
                rows.append(a - a.mean(0)); vals.append(y - np.median(y))
                wts.append(np.full(len(y), min(1.0, len(d) / 25) / len(y)))
        fall[c] = _fit(np.concatenate(rows), np.concatenate(vals), np.concatenate(wts) * 1000.0)
        # brightness per picture: neighbours agree in the overlap, all together stay where they are
        lhs, rhs = np.eye(n) * 0.02, np.zeros(n)
        for i, j, t, diff in over:
            e = float(np.median(diff - t @ fall[c]))
            lhs[i, i] += 1; lhs[j, j] += 1; lhs[i, j] -= 1; lhs[j, i] -= 1
            rhs[i] += e; rhs[j] -= e
        g = np.linalg.solve(lhs, rhs)
        gains[:, c] = np.clip(g - np.median(g), -_MAX_GAIN, _MAX_GAIN)
    ev = Evening(fall, gains, gray)
    before, after = _step(logs, good, pairs, sizes, None, use), _step(logs, good, pairs, sizes, ev, use)
    return ev if after < 0.8 * before else None
