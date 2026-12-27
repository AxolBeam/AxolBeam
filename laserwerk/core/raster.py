"""Images (stage 11): decoding, adjustments, dithering, the burn grid of an
image shape, raster G-code rows and Trace Image.

Grey values are floats 0 (black) .. 1 (white). A burn grid is a 2-D array of
burn amounts 0 .. 1 (1 = full power), one row per scan line, one column per
Line Interval along the line; rows run along the scan angle.
"""
from __future__ import annotations

import base64
import math

import numpy as np

IMAGE_MODES = ("threshold", "ordered", "atkinson", "dither", "stucki", "jarvis", "newsprint", "halftone",
               "sketch", "grayscale")
MODE_LABELS = {"threshold": "Schwellwert", "ordered": "Geordnet", "atkinson": "Atkinson", "dither": "Dither",
               "stucki": "Stucki", "jarvis": "Jarvis", "newsprint": "Zeitungsraster", "halftone": "Halbton",
               "sketch": "Skizze", "grayscale": "Graustufen"}


# ================================================================= loading
def decode(params: dict) -> np.ndarray | None:
    """Grey image (H x W floats 0..1) of a bitmap shape; transparent = white."""
    import cv2
    raw = None
    if params.get("data"):
        raw = np.frombuffer(base64.b64decode(params["data"]), np.uint8)
    elif params.get("file"):
        try:
            raw = np.fromfile(params["file"], np.uint8)
        except OSError:
            return None
    if raw is None or raw.size == 0:
        return None
    img = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    # A dark 16-bit image may contain no sample above 255.
    scale = 257.0 if img.dtype == np.uint16 else 1.0
    img = img.astype(np.float32) / scale
    if img.ndim == 2:
        g = img / 255.0
    else:
        bgr = img[..., :3]
        g = (0.114 * bgr[..., 0] + 0.587 * bgr[..., 1] + 0.299 * bgr[..., 2]) / 255.0
        if img.shape[2] == 4:
            a = img[..., 3] / 255.0
            g = g * a + (1.0 - a)
    return np.clip(g, 0.0, 1.0)


def encode_png(gray01: np.ndarray) -> str:
    import cv2
    ok, buf = cv2.imencode(".png", np.clip(gray01 * 255.0 + 0.5, 0, 255).astype(np.uint8))
    return base64.b64encode(buf.tobytes()).decode("ascii")


# ================================================================= adjust
def adjust(g: np.ndarray, gamma=1.0, contrast=0.0, brightness=0.0, enh_radius=0.0, enh_amount=0.0,
           denoise=0.0) -> np.ndarray:
    """Image Settings: gamma (1 = none), contrast and brightness in -100..100 %,
    Enhance (unsharp mask: radius in pixels, amount %), denoise (pixels)."""
    out = g.astype(np.float32, copy=True)
    if denoise and denoise > 0:
        import cv2
        k = int(max(1, round(denoise))) * 2 + 1
        out = cv2.medianBlur((out * 255).astype(np.uint8), k).astype(np.float32) / 255.0
    if enh_radius > 0 and enh_amount:
        import cv2
        blur = cv2.GaussianBlur(out, (0, 0), float(enh_radius))
        out = out + (out - blur) * (enh_amount / 100.0)
    if brightness:
        out = out + brightness / 100.0
    if contrast:
        f = (100.0 + contrast) / 100.0 if contrast > -100 else 0.0
        out = (out - 0.5) * f + 0.5
    out = np.clip(out, 0.0, 1.0)
    if gamma and abs(gamma - 1.0) > 1e-9:
        out = out ** (1.0 / gamma)
    return np.clip(out, 0.0, 1.0)


# ================================================================= dithering
_BAYER8 = None


def _bayer8():
    global _BAYER8
    if _BAYER8 is None:
        m = np.array([[0, 2], [3, 1]])
        for _ in range(2):
            m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
        _BAYER8 = (m + 0.5) / 64.0
    return _BAYER8


_KERNELS = {
    "dither": ([(0, 1, 7)], [(1, -1, 3), (1, 0, 5), (1, 1, 1)], 16),                     # Floyd-Steinberg
    "atkinson": ([(0, 1, 1), (0, 2, 1)], [(1, -1, 1), (1, 0, 1), (1, 1, 1), (2, 0, 1)], 8),  # 6/8 spread
    "jarvis": ([(0, 1, 7), (0, 2, 5)], [(1, -2, 3), (1, -1, 5), (1, 0, 7), (1, 1, 5), (1, 2, 3),
                                        (2, -2, 1), (2, -1, 3), (2, 0, 5), (2, 1, 3), (2, 2, 1)], 48),
    "stucki": ([(0, 1, 8), (0, 2, 4)], [(1, -2, 2), (1, -1, 4), (1, 0, 8), (1, 1, 4), (1, 2, 2),
                                        (2, -2, 1), (2, -1, 2), (2, 0, 4), (2, 1, 2), (2, 2, 1)], 42),
}


def _diffuse_loop(a, out, valid, taps):
    H, W = a.shape
    for y in range(H):
        for x in range(W):
            if not valid[y, x]:
                continue
            old = a[y, x]
            new = 1.0 if old >= 0.5 else 0.0
            out[y, x] = 1.0 - new
            e = old - new
            if e != 0.0:
                for k in range(taps.shape[0]):
                    yy = y + int(taps[k, 0])
                    xx = x + int(taps[k, 1])
                    if 0 <= xx < W and yy < H:
                        a[yy, xx] += e * taps[k, 2]


try:                                   # compiled when numba is there: photos in a second, not minutes
    from numba import njit as _njit
    _diffuse_fast = _njit(cache=True, nogil=True)(_diffuse_loop)
except Exception:                      # pragma: no cover - plain Python fallback
    _diffuse_fast = _diffuse_loop


def _diffuse(g, kind, valid=None):
    a = g.astype(np.float64, copy=True)
    H, W = a.shape
    right, below, div = _KERNELS[kind]
    taps = np.array([(dy, dx, w / div) for dy, dx, w in right + below], np.float64)
    out = np.zeros((H, W), np.float32)
    v = np.ones((H, W), np.bool_) if valid is None else np.ascontiguousarray(valid, np.bool_)
    _diffuse_fast(a, out, v, taps)
    return out


def _clustered(g, cell_px, angle_deg, ys, xs):
    """Clustered dots on a rotated grid: dot area follows the darkness."""
    th = math.radians(angle_deg)
    c, s = math.cos(th), math.sin(th)
    u = (xs * c + ys * s) / cell_px
    v = (-xs * s + ys * c) / cell_px
    fu, fv = u - np.floor(u) - 0.5, v - np.floor(v) - 0.5
    # spot function (Euclidean dot); its value ranks pixels from the cell centre outwards
    spot = (np.cos(2 * math.pi * fu) + np.cos(2 * math.pi * fv)) / 4.0 + 0.5      # 1 at centre .. 0 at corner
    rank = 1.0 - spot
    dark = 1.0 - g
    return (rank < _rank_quantile(dark)).astype(np.float32)


def _rank_quantile(dark):
    """Spot-function rank below which a cell area fraction `dark` is covered."""
    # the distribution of the Euclidean spot function over a cell is symmetric around 0.5;
    # use its numerically computed CDF for an exact area match
    global _SPOT_CDF
    try:
        cdf_x, cdf_y = _SPOT_CDF
    except NameError:
        t = (np.arange(400) + 0.5) / 400 - 0.5
        U, V = np.meshgrid(t, t)
        r = np.sort((1.0 - ((np.cos(2 * math.pi * U) + np.cos(2 * math.pi * V)) / 4.0 + 0.5)).ravel())
        cdf_y = np.linspace(0, 1, r.size)
        cdf_x = r
        _SPOT_CDF = (cdf_x, cdf_y)
    return np.interp(np.clip(dark, 0, 1), cdf_y, cdf_x) + 1e-9


_TONE = {}


def _tone_fix(g, mode):
    """Pre-correct the grey values so that the share of burnt dots matches the
    darkness (measured once on flat patches, then inverted)."""
    if mode not in _TONE:
        vs = np.linspace(0, 1, 41)
        dark = []
        for v in vs:
            patch = _diffuse(np.full((48, 48), v, np.float32), mode)
            dark.append(float(patch[8:, 8:].mean()))
        # darkness falls with v; make it strictly monotone for the inversion
        d = np.minimum.accumulate(np.array(dark))
        _TONE[mode] = (vs, d)
    vs, d = _TONE[mode]
    want = 1.0 - g
    # find v with d(v) = want: d is decreasing in v
    return np.interp(want, d[::-1], vs[::-1]).astype(np.float32)


def dither(g: np.ndarray, mode: str, interval: float = 0.1, cells_per_inch: float = 20.0,
           halftone_angle: float = 45.0, valid=None, threshold: float = 0.5) -> np.ndarray:
    """Burn amounts (0/1, or 0..1 for grayscale) for a grey grid g sampled at
    `interval` mm in both directions."""
    g = np.clip(g, 0.0, 1.0)
    H, W = g.shape
    if mode == "grayscale":
        return (1.0 - g).astype(np.float32)
    if mode == "threshold":
        return (g < threshold).astype(np.float32)
    if mode == "ordered":
        b = _bayer8()
        t = np.tile(b, (H // 8 + 1, W // 8 + 1))[:H, :W]
        return (g < t).astype(np.float32)
    if mode in _KERNELS:
        if mode == "atkinson":       # Atkinson drops a quarter of the error: keep the tones right
            g = _tone_fix(g, mode)
        return _diffuse(g, mode, valid)
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    if mode in ("newsprint", "halftone"):
        if mode == "newsprint":
            out = _clustered(g, 6.0, 45.0, ys, xs)
        else:
            cell_mm = 25.4 / max(cells_per_inch, 0.1)
            out = _clustered(g, max(cell_mm / interval, 2.0), halftone_angle, ys, xs)
        out = np.where(g >= 1.0 - 1e-6, 0.0, out)       # pure white never burns,
        return np.where(g <= 1e-6, 1.0, out).astype(np.float32)   # pure black always does
    if mode == "sketch":
        import cv2
        u8 = (g * 255).astype(np.uint8)
        gx = cv2.Sobel(u8, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(u8, cv2.CV_32F, 0, 1, ksize=3)
        mag = np.hypot(gx, gy) / (4 * 255.0)
        return (mag > 0.25).astype(np.float32)
    raise ValueError(mode)


# ================================================================= burn grid
def mask_world(params: dict, xform) -> list[dict] | None:
    """The mask of an image in world coordinates. It is kept in the image's own
    coordinates (mm, centre 0/0), so it follows moving, turning, scaling and mirroring."""
    from .curves import transform
    if params.get("mask_local"):
        return [transform(sp, tuple(xform)) for sp in params["mask_local"]]
    return params.get("mask")          # older files: mask in world coordinates


def mask_to_local(world_subs, xform) -> list[dict]:
    from .curves import transform
    return [transform(sp, _inv(tuple(xform))) for sp in world_subs]


def _inv(xf):
    a, b, c, d, e, f = xf
    det = a * d - b * c or 1e-12
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f)


def crop_to(params: dict, xform, box_world) -> tuple[dict, tuple] | None:
    """Crop Image: the part of the picture inside a world rectangle (x0, y0, x1, y1).
    Returns new params and xform; the pixels outside are dropped."""
    import cv2
    raw = base64.b64decode(params["data"]) if params.get("data") else np.fromfile(params["file"], np.uint8).tobytes()
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    H, W = img.shape[:2]
    w, h = params["w"], params["h"]
    ia, ib, ic, id_, ie, if_ = _inv(xform)
    x0, y0, x1, y1 = box_world
    cols, rows = [], []
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        lx, ly = ia * x + ic * y + ie, ib * x + id_ * y + if_
        cols.append((lx + w / 2) / w * W)
        rows.append((h / 2 - ly) / h * H)
    c0, c1 = max(0, int(math.floor(min(cols)))), min(W, int(math.ceil(max(cols))))
    r0, r1 = max(0, int(math.floor(min(rows)))), min(H, int(math.ceil(max(rows))))
    if c1 - c0 < 1 or r1 - r0 < 1:
        return None
    part = img[r0:r1, c0:c1]
    ok, buf = cv2.imencode(".png", part)
    nw, nh = w * (c1 - c0) / W, h * (r1 - r0) / H
    # centre of the kept part in local mm, then into the world
    lcx = (c0 + c1) / 2 / W * w - w / 2
    lcy = h / 2 - (r0 + r1) / 2 / H * h
    a, b, c_, d, e, f = xform
    nx = (a, b, c_, d, a * lcx + c_ * lcy + e, b * lcx + d * lcy + f)
    q = dict(params, data=base64.b64encode(buf.tobytes()).decode("ascii"), w=nw, h=nh)
    old = mask_world(params, xform)
    q.pop("mask", None)
    q.pop("mask_local", None)
    if old:                       # the mask stays, now relative to the new picture centre
        q["mask_local"] = mask_to_local(old, nx)
    return q, nx


def image_corners(shape):
    w, h = shape.params["w"], shape.params["h"]
    a, b, c, d, e, f = shape.xform
    return [(a * x + c * y + e, b * x + d * y + f) for x, y in ((-w / 2, -h / 2), (w / 2, -h / 2),
                                                                 (w / 2, h / 2), (-w / 2, h / 2))]


class Grid:
    """Burn grid of one image: rows in a frame turned by `angle`; world point of
    row r, column k = R(angle) * (x0 + k*step, y0 + r*step)."""

    def __init__(self, burn, valid, x0, y0, step, angle):
        self.burn, self.valid, self.x0, self.y0, self.step, self.angle = burn, valid, x0, y0, step, angle

    def to_world(self, u, v):
        c, s = math.cos(math.radians(self.angle)), math.sin(math.radians(self.angle))
        return u * c - v * s, u * s + v * c


def burn_grid(shape, interval: float, mode: str, angle: float = 0.0, negative: bool = False,
              cells_per_inch: float = 20.0, halftone_angle: float = 45.0, gray=None) -> Grid | None:
    """Sample the (adjusted) image of a bitmap shape onto the scan grid and dither it."""
    g = gray if gray is not None else decode(shape.params)
    if g is None or interval <= 0:
        return None
    p = shape.params
    g = adjust(g, float(p.get("gamma", 1.0)), float(p.get("contrast", 0.0)), float(p.get("brightness", 0.0)),
               float(p.get("enh_radius", 0.0)), float(p.get("enh_amount", 0.0)), float(p.get("denoise", 0.0)))
    if negative:
        g = 1.0 - g
    H, W = g.shape
    w, h = p["w"], p["h"]
    th = math.radians(angle)
    c, s = math.cos(th), math.sin(th)
    corners = image_corners(shape)
    rot = [(x * c + y * s, -x * s + y * c) for x, y in corners]        # world -> scan frame
    u0, u1 = min(q[0] for q in rot), max(q[0] for q in rot)
    v0, v1 = min(q[1] for q in rot), max(q[1] for q in rot)
    nu = max(1, int(math.floor((u1 - u0) / interval + 1e-9)))
    nv = max(1, int(math.floor((v1 - v0) / interval + 1e-9)))
    us = u0 + (np.arange(nu) + 0.5) * interval
    vs = v0 + (np.arange(nv) + 0.5) * interval
    U, V = np.meshgrid(us, vs)
    X, Y = U * c - V * s, U * s + V * c                                 # scan frame -> world
    ia, ib, ic, id_, ie, if_ = _inv(shape.xform)
    lx, ly = ia * X + ic * Y + ie, ib * X + id_ * Y + if_              # world -> image local (mm)
    col = (lx + w / 2) / w * W
    row = (h / 2 - ly) / h * H
    valid = (col >= 0) & (col < W) & (row >= 0) & (row < H)
    ci = np.clip(col.astype(int), 0, W - 1)
    ri = np.clip(row.astype(int), 0, H - 1)
    # area average when the image is finer than the grid: box-filter first
    px_mm = min(w / W, h / H)
    if interval > 1.5 * px_mm:
        import cv2
        k = max(1, int(round(interval / px_mm)))
        g = cv2.blur(g, (k, k))
    mask = mask_world(p, shape.xform)
    if mask:                                  # Apply Mask to Image: only inside the closed shape (even-odd)
        from .curves import flatten
        # cell centres inside (even-odd), row by row: exact, no extra cell at the edge
        m = np.zeros((nv, nu), np.uint8)
        edges = []
        for sp in mask:
            pts, _ = flatten(sp, interval / 4)
            if len(pts) < 3:
                continue
            q = np.array([((x * c + y * s) - u0, (-x * s + y * c) - v0) for x, y in pts], np.float64) / interval
            edges.append(np.hstack([q, np.roll(q, -1, axis=0)]))
        if edges:
            E = np.vstack(edges)
            y0e, y1e = E[:, 1], E[:, 3]
            for r in range(nv):
                yc = r + 0.5
                hit = (y0e <= yc) != (y1e <= yc)
                if not hit.any():
                    continue
                e = E[hit]
                xs = np.sort(e[:, 0] + (yc - e[:, 1]) * (e[:, 2] - e[:, 0]) / (e[:, 3] - e[:, 1]))
                for xa, xb in zip(xs[0::2], xs[1::2]):
                    k0 = max(0, int(math.ceil(xa - 0.5)))
                    k1 = min(nu, int(math.floor(xb - 0.5)) + 1)
                    if k1 > k0:
                        m[r, k0:k1] ^= 1
        valid &= m.astype(bool)
    samp = np.where(valid, g[ri, ci], 1.0).astype(np.float32)
    burn = dither(samp, mode, interval, cells_per_inch, halftone_angle, valid)
    burn = np.where(valid, burn, 0.0).astype(np.float32)
    return Grid(burn, valid, u0, v0, interval, angle)


def row_runs(vals: np.ndarray, gray: bool, levels: int = 256):
    """Runs of equal burn along one row: [(k0, k1, amount)] with amount > 0, k1 exclusive."""
    if gray:
        q = np.round(vals * (levels - 1)) / (levels - 1)
    else:
        q = (vals >= 0.5).astype(np.float32)
    out = []
    n = len(q)
    k = 0
    while k < n:
        v = q[k]
        j = k + 1
        while j < n and q[j] == v:
            j += 1
        if v > 0:
            out.append((k, j, float(v)))
        k = j
    return out


# ================================================================= trace
def decode_alpha(params: dict) -> np.ndarray | None:
    """Opacity (H x W, 0..1) of a bitmap with an alpha channel, else None (Trace Transparency)."""
    import cv2
    raw = None
    if params.get("data"):
        raw = np.frombuffer(base64.b64decode(params["data"]), np.uint8)
    elif params.get("file"):
        try:
            raw = np.fromfile(params["file"], np.uint8)
        except OSError:
            return None
    if raw is None or raw.size == 0:
        return None
    img = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
    if img is None or img.ndim != 3 or img.shape[2] != 4:
        return None
    return img[..., 3].astype(np.float32) / (65535.0 if img.dtype == np.uint16 else 255.0)


def thin(mask: np.ndarray, max_iter: int = 400) -> np.ndarray:
    """Zhang-Suen thinning: a bool mask down to a one pixel wide centre line."""
    img = np.pad(mask.astype(np.uint8), 1)
    for _ in range(max_iter):
        changed = False
        for step in (0, 1):
            p = img
            P2, P3, P4, P5 = p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:], p[2:, 2:]
            P6, P7, P8, P9 = p[2:, 1:-1], p[2:, :-2], p[1:-1, :-2], p[:-2, :-2]
            c = p[1:-1, 1:-1]
            B = P2.astype(np.int16) + P3 + P4 + P5 + P6 + P7 + P8 + P9
            ring = (P2, P3, P4, P5, P6, P7, P8, P9, P2)
            A = sum(((ring[k] == 0) & (ring[k + 1] == 1)).astype(np.int16) for k in range(8))
            if step == 0:
                m3, m4 = (P2 * P4 * P6) == 0, (P4 * P6 * P8) == 0
            else:
                m3, m4 = (P2 * P4 * P8) == 0, (P2 * P6 * P8) == 0
            kill = (c == 1) & (B >= 2) & (B <= 6) & (A == 1) & m3 & m4
            if kill.any():
                img[1:-1, 1:-1][kill] = 0
                changed = True
        if not changed:
            break
    return img[1:-1, 1:-1].astype(bool)


def skeleton_chains(skel: np.ndarray) -> list[tuple[list[tuple[int, int]], bool]]:
    """Pixel chains (x, y) of a thinned image: from end point or junction to the next one;
    closed loops without a junction come back closed."""
    ys, xs = np.nonzero(skel)
    pix = set(zip(xs.tolist(), ys.tolist()))
    nb = {}
    for (x, y) in pix:
        nb[(x, y)] = [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                      if (dx or dy) and (x + dx, y + dy) in pix]
    # 8-connected staircase corners count twice: drop the diagonal when both orthogonal ones exist
    for q, lst in nb.items():
        x, y = q
        keep = []
        for (a, b) in lst:
            if a != x and b != y and ((a, y) in pix or (x, b) in pix):
                continue
            keep.append((a, b))
        nb[q] = keep
    nodes = {q for q, l in nb.items() if len(l) != 2}
    seen_edges = set()
    chains = []

    def walk(start, nxt):
        path = [start, nxt]
        seen_edges.add((start, nxt))
        seen_edges.add((nxt, start))
        prev, cur = start, nxt
        while cur not in nodes and cur != start:
            n = [q for q in nb[cur] if q != prev]
            if not n:
                break
            prev, cur = cur, n[0]
            if (prev, cur) in seen_edges:
                break
            seen_edges.add((prev, cur))
            seen_edges.add((cur, prev))
            path.append(cur)
        return path

    for q in sorted(nodes):
        for n in nb[q]:
            if (q, n) in seen_edges:
                continue
            chains.append((walk(q, n), False))
    for q in sorted(pix):
        if q in nodes:
            continue
        if any((q, n) in seen_edges for n in nb[q]):
            continue
        if not nb[q]:
            continue
        path = walk(q, nb[q][0])
        chains.append((path, path[-1] == path[0]))
    return chains


def trace(gray: np.ndarray, px_mm: float, threshold: float = 0.5, cutoff: float = 0.0, ignore_less: float = 0.0,
          smooth: float = 1.0, optimize: float = 0.2, origin=(0.0, 0.0), *, center_line: bool = False,
          sketch: bool = False, alpha: np.ndarray | None = None, transparency: bool = False,
          region: tuple | None = None) -> list[dict]:
    """Trace Image: outlines of the dark areas as curves (mm, y up, origin = bottom
    left of the image). threshold/cutoff are grey levels 0..1 (dark between cutoff
    and threshold is traced); ignore_less drops areas below that size in mm².

    center_line: lines along the centre of the dark strokes (thinned) instead of their outlines.
    sketch: Sketch Trace - edges from local contrast (adaptive threshold), for photographed pages
      with uneven light; `threshold` then sets how strong a local difference must be.
    transparency + alpha: Trace Transparency - the border between transparent and opaque,
      colours are ignored.
    region: (x0, y0, x1, y1) in pixels (top left origin) - only this part is traced (boundary)."""
    import cv2
    from .geom import polyline_to_subpath, simplify, _safe_simplify
    if transparency and alpha is not None:
        mask = (alpha >= 0.5).astype(np.uint8) * 255
    elif sketch:
        g8 = np.clip(gray * 255.0 + 0.5, 0, 255).astype(np.uint8)
        block = int(max(15, (min(g8.shape) // 12))) | 1
        c = 2.0 + 18.0 * (1.0 - float(threshold))
        local = cv2.adaptiveThreshold(g8, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, block, c)
        mask = np.where(gray >= cutoff, local, 0).astype(np.uint8)
    else:
        mask = ((gray < threshold) & (gray >= cutoff)).astype(np.uint8) * 255
    if region is not None:
        x0, y0, x1, y1 = (int(round(v)) for v in region)
        keep = np.zeros_like(mask)
        keep[max(0, min(y0, y1)):max(0, max(y0, y1)), max(0, min(x0, x1)):max(0, max(x0, x1))] = 255
        mask &= keep
    if smooth > 0 and not center_line:
        k = int(max(1, round(smooth))) * 2 + 1
        mask = cv2.GaussianBlur(mask, (k, k), 0)
        mask = (mask >= 128).astype(np.uint8) * 255
    H = gray.shape[0]
    if center_line:
        return _center_line(mask > 0, H, px_mm, ignore_less, optimize, origin)
    contours, _ = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    out = []
    for cnt in contours:
        if len(cnt) < 3:
            continue
        a = abs(cv2.contourArea(cnt)) * px_mm * px_mm
        if a < max(ignore_less, px_mm * px_mm * 2):
            continue
        # pixel boundary -> centre of the edge pixels: shift half a pixel outward is not needed for
        # the area; use the contour of the pixel centres and grow by half a pixel below
        pts = [(origin[0] + (p[0][0] + 0.5) * px_mm, origin[1] + (H - p[0][1] - 0.5) * px_mm) for p in cnt]
        sp = polyline_to_subpath(pts, True)
        sp = simplify(sp, max(optimize, px_mm * 0.5), fit_curves=True, smooth=0.3)
        out.append(sp)
    if out:
        from .geom import offset
        try:
            grown = offset(out, px_mm * 0.5, "outward", "round")
            if grown:
                out = [_safe_simplify(sp, max(optimize, px_mm * 0.5)) for sp in grown]
        except Exception:
            pass
    return out


def _center_line(mask: np.ndarray, H: int, px_mm: float, ignore_less: float, optimize: float, origin) -> list[dict]:
    """Center Line Trace: open (or closed) lines along the middle of the strokes."""
    from .geom import polyline_to_subpath, simplify
    skel = thin(mask)
    min_len = math.sqrt(max(0.0, ignore_less))
    out = []
    for pix, closed in skeleton_chains(skel):
        if len(pix) < 2:
            continue
        length = sum(math.dist(pix[i], pix[i + 1]) for i in range(len(pix) - 1)) * px_mm
        if length < max(min_len, px_mm * 2):
            continue
        pts = [(origin[0] + (x + 0.5) * px_mm, origin[1] + (H - y - 0.5) * px_mm) for x, y in pix]
        if closed and pts[0] == pts[-1]:
            pts = pts[:-1]
        if len(pts) < 2:
            continue
        sp = polyline_to_subpath(pts, bool(closed and len(pts) >= 3))
        out.append(simplify(sp, max(optimize, px_mm * 0.5), fit_curves=True, smooth=0.3))
    return out
