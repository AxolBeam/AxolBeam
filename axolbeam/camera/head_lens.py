""
from __future__ import annotations

import math

import numpy as np

from . import lens as L

HEAD_PATTERN = (7, 6)        # inner corners: 8 x 7 squares (odd x even: the board has only one way round)
HEAD_SQUARE_MM = 1.5         # as printed at 100 %; only for the print, the fit finds the real size
CARDS = (("A", 1.0), ("B", 1.5), ("C", 2.5), ("D", 5.0))   # print sheet: one card for every kind of head camera
FIT_MAX = 0.7                # the whole card fills at most this share of the picture: the rest is room to move it
CARD_STEP = 2.0              # largest step between two neighbouring CARDS (2.5 -> 5 mm)
REGIONS = [(fx, fy) for fy in (0.27, 0.5, 0.73) for fx in (0.27, 0.5, 0.73)]   # board centre, share of the picture
ORDER_COS = 0.9            # the board of every picture lies within ~25 degrees of the first one
PROBE_MM = 2.0               # small known moves to learn how the picture follows the head
MAX_TRAVEL_MM = 40.0         # both the distance from the start and each leg, including the last probe -> first target
MIN_VIEWS = 5                # fewer pictures give no lens
MIN_REGION = 0.5             # the board must have been seen over at least this share of the picture, each way
PX_PER_MM = (2.0, 400.0)     # what a head camera can see per mm


def board_image(dpi: int = 600) -> np.ndarray:
    """Printable small board (grey uint8), the same drawing as the overview board, only small."""
    return L.chessboard_image(HEAD_PATTERN, HEAD_SQUARE_MM, dpi)


def card_image(square_mm: float, dpi: int = 600) -> np.ndarray:
    """One card of the print sheet: the small board with squares of square_mm."""
    return L.chessboard_image(HEAD_PATTERN, square_mm, dpi)


class HeadLensError(ValueError):
    """The measurement cannot be used. args[0] is a catalogue key with the sentence for the user."""


def card_outline(corners) -> np.ndarray:
    """The four corners of the whole card (board and its white margin, as printed) in the picture: the inner
    corners carry the drawing, the card reaches two squares further on every side."""
    import cv2
    nx, ny = HEAD_PATTERN
    c = np.asarray(corners, float).reshape(-1, 2)
    g = L.board_points(HEAD_PATTERN, 1.0)[:, :2]
    Hm, _ = cv2.findHomography(g, c, 0)
    out = np.array([[-2, -2], [nx + 1, -2], [nx + 1, ny + 1], [-2, ny + 1]], float)
    return cv2.perspectiveTransform(out.reshape(-1, 1, 2), Hm).reshape(-1, 2)


def card_fit(corners, image_size) -> str:
    ""
    o = card_outline(corners)
    w, h = float(image_size[0]), float(image_size[1])
    lies = max(np.ptp(o[:, 0]) / w, np.ptp(o[:, 1]) / h)
    a = (np.linalg.norm(o[1] - o[0]) + np.linalg.norm(o[2] - o[3])) / 2      # sides of the card, however it is turned
    b = (np.linalg.norm(o[3] - o[0]) + np.linalg.norm(o[2] - o[1])) / 2
    straight = min(max(a / w, b / h), max(b / w, a / h))
    if straight > FIT_MAX:
        return "smaller"
    if straight * CARD_STEP <= FIT_MAX:
        return "bigger"
    return "ok" if lies <= FIT_MAX else "turn"


def find_corners(img: np.ndarray, fast: bool = False):
    return L.find_corners(img, HEAD_PATTERN, fast=fast)


# ------------------------------------------------------------------ planning the moves
def same_order(corner_sets) -> list[np.ndarray]:
    ""
    nx, ny = HEAD_PATTERN
    out = []
    ref = None
    for c in corner_sets:
        c = np.asarray(c, float).reshape(-1, 2)
        g = c.reshape(ny, nx, 2)
        rows, cols = (g[:, -1] - g[:, 0]).mean(0), (g[-1] - g[0]).mean(0)
        if ref is None:
            ref = rows, cols
        else:



            cr = float(rows @ ref[0]) / (np.linalg.norm(rows) * np.linalg.norm(ref[0]) + 1e-12)
            cc = float(cols @ ref[1]) / (np.linalg.norm(cols) * np.linalg.norm(ref[1]) + 1e-12)
            if min(abs(cr), abs(cc)) < ORDER_COS or (cr > 0) != (cc > 0):
                raise HeadLensError("camera.headlens.invalid")
            if cr < 0:
                c = c[::-1].copy()
        out.append(c)
    return out


def follow_matrix(base_px, shifted_px, moves_mm) -> np.ndarray:
    """2 x 2 matrix A with  board centre shift (px) = A @ head move (mm), from the probe pictures.
    base_px: centre of the board at the start; shifted_px / moves_mm: centre and move of each probe."""
    d = np.asarray(shifted_px, float).reshape(-1, 2) - np.asarray(base_px, float).reshape(1, 2)
    m = np.asarray(moves_mm, float).reshape(-1, 2)
    if len(m) < 2 or abs(np.linalg.det(m.T @ m)) < 1e-9:
        raise ValueError("Zu wenige Probefahrten")
    X, *_ = np.linalg.lstsq(m, d, rcond=None)      # d = m @ X  ->  A = X.T
    A = X.T
    if abs(np.linalg.det(A)) < 1e-6:
        raise ValueError("Das Bild folgt dem Kopf nicht: Karte erkannt? Kamera fest am Kopf?")
    s = np.linalg.svd(A, compute_uv=False)
    if not (PX_PER_MM[0] <= s[1] and s[0] <= PX_PER_MM[1]) or s[0] > 1.5 * s[1]:
        # a head camera sees a few centimetres: some to some hundred pixels per mm, the same along both axes
        raise ValueError("Das Bild folgt dem Kopf nicht gleichmäßig")
    return A


def head_moves(centre_px, A, image_size, board_px=None, margin: float = 0.01) -> list[tuple[float, float]]:
    """Head offsets (mm, from where the board centre is at centre_px) that put the card into every part of the
    picture: a grid of places, the outer ones as far out as the whole card still fits (the lens bends most at
    the edge, and what is not seen there is not known), so close together that the measured corners of
    neighbouring places overlap (no gap that is only guessed). Without board_px: nine fixed places."""
    w, h = float(image_size[0]), float(image_size[1])
    c = np.asarray(centre_px, float)
    if board_px is not None:
        b = np.asarray(board_px, float).reshape(-1, 2)
        o = card_outline(b)
        axes = []
        for k, size in ((0, w), (1, h)):
            lo = c[k] - o[:, k].min() + margin * size            # card from its centre to its edges
            hi = o[:, k].max() - c[k] + margin * size
            first, last = min(size / 2, lo), max(size / 2, size - hi)
            span = 0.9 * np.ptp(b[:, k])                          # measured corners must overlap
            n = max(3, int(math.ceil((last - first) / max(span, 1e-6))) + 1)
            axes.append(np.linspace(first, last, n))
        # there and back row by row: short ways, so that a camera that sees much can be measured as well
        targets = [(x, y) for j, y in enumerate(axes[1]) for x in (axes[0] if j % 2 == 0 else axes[0][::-1])]
    else:
        targets = [(fx * w, fy * h) for fx, fy in REGIONS]
    Ai = np.linalg.inv(np.asarray(A, float))

    def plan(start):
        """The moves from a card at start (px), and whether they keep the limits."""
        moves = [tuple(map(float, Ai @ (np.array(t) - start))) for t in targets]
        ways = zip([(0.0, PROBE_MM)] + moves, moves)
        return moves, all(math.hypot(*b) <= MAX_TRAVEL_MM and math.dist(a, b) <= MAX_TRAVEL_MM for a, b in ways)
    out, near = plan(c)
    if not near:
        if board_px is None:
            raise HeadLensError("camera.headlens.nofollow")
        # with the card in the middle of the picture the ways are shorter; if that is not enough, only a larger card
        # helps, it needs less room (a camera that sees very much at once)
        raise HeadLensError("camera.headlens.centre" if plan(np.array([w / 2, h / 2]))[1]
                            else "camera.headlens.fit.bigger")
    return out


def measured_region(corner_sets, image_size, lens: dict | None = None) -> tuple:
    ""
    w, h = float(image_size[0]), float(image_size[1])
    a = np.vstack([np.asarray(c, float).reshape(-1, 2) for c in corner_sets])
    if lens is not None:
        a = np.asarray(L.undistort_points(lens, a), float).reshape(-1, 2)
    return (max(0.0, a[:, 0].min() / w), max(0.0, a[:, 1].min() / h),
            min(1.0, a[:, 0].max() / w), min(1.0, a[:, 1].max() / h))


def holes(corner_sets, region, image_size, lens: dict | None = None, cells: int = 5) -> int:
    """How many parts of a cells x cells grid over region have no measured corner (0 = measured everywhere)."""
    w, h = float(image_size[0]), float(image_size[1])
    a = np.vstack([np.asarray(c, float).reshape(-1, 2) for c in corner_sets])
    if lens is not None:
        a = np.asarray(L.undistort_points(lens, a), float).reshape(-1, 2)
    x0, y0, x1, y1 = region
    u = (a[:, 0] / w - x0) / max(1e-9, x1 - x0)
    v = (a[:, 1] / h - y0) / max(1e-9, y1 - y0)
    inside = (u >= -1e-6) & (u <= 1 + 1e-6) & (v >= -1e-6) & (v <= 1 + 1e-6)
    u, v = u[inside], v[inside]
    hit = np.zeros((cells, cells), bool)
    hit[np.clip((v * cells).astype(int), 0, cells - 1), np.clip((u * cells).astype(int), 0, cells - 1)] = True
    return int((~hit).sum())


def square_px(corners) -> float:
    """Mean side of one square of the board in the picture (pixels)."""
    nx, ny = HEAD_PATTERN
    g = np.asarray(corners, float).reshape(ny, nx, 2)
    return float((np.linalg.norm(np.diff(g, axis=1), axis=2).mean()
                  + np.linalg.norm(np.diff(g, axis=0), axis=2).mean()) / 2)


def unseen_places(corner_sets, missed, lens: dict | None = None) -> tuple[np.ndarray, bool]:
    ""
    import cv2

    def flat(c):
        c = np.asarray(c, float).reshape(-1, 2)
        return c if lens is None else np.asarray(L.undistort_points(lens, c), float).reshape(-1, 2)
    seen, lost = [flat(c) for c in corner_sets], [flat(c) for c in missed]
    mid = np.array([c.mean(0) for c in seen + lost])
    lo, hi = mid.min(0), mid.max(0)
    known = np.vstack(seen)
    rects, gap = [], False
    for c in lost:
        a, b = c.min(0), c.max(0)
        near = 0.1 * (b - a)
        if np.any(c.mean(0) < lo + near) or np.any(c.mean(0) > hi - near):
            rects.append((*a, *b))
            continue
        side = square_px(c)
        hull = cv2.convexHull(c.astype(np.float32))
        for x in np.arange(a[0], b[0], side / 2):
            for y in np.arange(a[1], b[1], side / 2):
                if cv2.pointPolygonTest(hull, (float(x), float(y)), False) >= 0 \
                        and np.hypot(*(known - (x, y)).T).min() > 1.5 * side:
                    gap = True
    return np.array(rects, float).reshape(-1, 4), gap


def covered_region(corner_sets, image_size, lens: dict | None = None, unseen=None):
    """The part of the picture in which the board was seen without a hole: the whole measured region, or, when the
    card was not found at a place at the edge, the largest part of it that does not touch this place at all
    (unseen: rectangles, see unseen_places). None: less than half of the picture along one side remains. Only this part is used by the scan."""
    size = np.tile(np.asarray(image_size, float), 2)
    bare = np.empty((0, 4)) if unseen is None else np.asarray(unseen, float).reshape(-1, 4) / size

    def clear(r):
        return not np.any((bare[:, 2] > r[0]) & (bare[:, 0] < r[2]) & (bare[:, 3] > r[1]) & (bare[:, 1] < r[3]))
    full = measured_region(corner_sets, image_size, lens)
    if min(full[2] - full[0], full[3] - full[1]) < MIN_REGION:
        return None
    if clear(full) and not holes(corner_sets, full, image_size, lens):
        return full
    w, h = full[2] - full[0], full[3] - full[1]
    cuts = [i * 0.05 for i in range(11)]
    tries = sorted(((1 - a - c) * (1 - b - d), a, b, c, d) for a in cuts for b in cuts for c in cuts for d in cuts
                   if (1 - a - c) * w >= MIN_REGION and (1 - b - d) * h >= MIN_REGION)
    for _, a, b, c, d in reversed(tries):
        r = (full[0] + a * w, full[1] + b * h, full[2] - c * w, full[3] - d * h)
        if clear(r) and not holes(corner_sets, r, image_size, lens):
            return r
    return None


def may_miss(places: int) -> int:
    """How many places of the plan may stay without a picture (the card not found there, twice)."""
    return max(0, min(places // 4, places - MIN_VIEWS))


def mm_per_px(A) -> float:
    """Picture scale from the follow matrix (mean of both axes)."""
    s = np.linalg.svd(np.asarray(A, float), compute_uv=False)
    return float(2.0 / (s[0] + s[1]))


def coverage(corner_sets, image_size, cells: int = 4) -> float:
    """Share of a cells x cells grid over the picture that has board corners in it (1.0 = everywhere)."""
    w, h = float(image_size[0]), float(image_size[1])
    hit = np.zeros((cells, cells), bool)
    for c in corner_sets:
        c = np.asarray(c, float).reshape(-1, 2)
        i = np.clip((c[:, 0] / w * cells).astype(int), 0, cells - 1)
        j = np.clip((c[:, 1] / h * cells).astype(int), 0, cells - 1)
        hit[j, i] = True
    return float(hit.mean())


# ------------------------------------------------------------------ the fit
def _rot(rv) -> np.ndarray:
    import cv2
    R, _ = cv2.Rodrigues(np.asarray(rv, float).reshape(3, 1))
    return R


def _project(p, grid, moves, flip, f, cx, cy, nk):
    """Pixels of every corner of every picture for parameters p (see _pack)."""
    rv, th, s, t0, k = p[0:3], p[3], p[4], p[5:8], p[8:8 + nk]
    R = _rot(rv)
    c, sn = math.cos(th), math.sin(th)
    g = np.c_[c * grid[:, 0] - sn * grid[:, 1], sn * grid[:, 0] + c * grid[:, 1], np.zeros(len(grid))] * s
    out = []
    for mx, my in moves:
        X = t0 + (g - np.array([mx, flip * my, 0.0])) @ R.T
        x, y = X[:, 0] / X[:, 2], X[:, 1] / X[:, 2]
        r2 = x * x + y * y
        rad = 1.0 + sum(k[i] * r2 ** (i + 1) for i in range(nk))
        out.append(np.c_[f * x * rad + cx, f * y * rad + cy])
    return np.vstack(out)


def _lm(fun, p0, iters: int = 200):
    """Small Levenberg-Marquardt with a numerical Jacobian (no SciPy in Laserwerk)."""
    p = np.asarray(p0, float).copy()
    r = fun(p)
    cost = float(r @ r)
    lam = 1e-3
    for _ in range(iters):
        J = np.empty((r.size, p.size))
        for i in range(p.size):
            dp = 1e-6 * max(1.0, abs(p[i]))
            q = p.copy()
            q[i] += dp
            J[:, i] = (fun(q) - r) / dp
        H, g = J.T @ J, J.T @ r
        while True:
            step = np.linalg.solve(H + lam * np.diag(np.diag(H) + 1e-12), -g)
            q = p + step
            rq = fun(q)
            cq = float(rq @ rq)
            if np.isfinite(cq) and cq < cost:
                p, r, lam = q, rq, max(lam / 3, 1e-9)
                done = cost - cq < 1e-12 * max(1.0, cost)
                cost = cq
                break
            lam *= 4
            if lam > 1e9:
                return p, r
        if done or np.abs(step).max() < 1e-12:
            break
    return p, r


def calibrate(corner_sets, moves_mm, image_size, z_mm: float | None = None, missed_mm=()) -> dict:
    """Lens of the head camera from pictures of one board that lies still while the head moved by moves_mm
    (machine mm, the first picture usually (0, 0)). missed_mm: places of the plan where the card was not found.
    Returns a lens dict for lens.undistort_image()."""
    import cv2
    n_pts = HEAD_PATTERN[0] * HEAD_PATTERN[1]
    try:
        sets = [np.asarray(c, float).reshape(-1, 2) for c in corner_sets]
        moves = [tuple(map(float, m)) for m in moves_mm]
        w, h = int(image_size[0]), int(image_size[1])
        z = None if z_mm is None else float(z_mm)
    except (TypeError, ValueError, IndexError) as e:
        raise HeadLensError("camera.headlens.invalid") from e
    if len(sets) >= 1 and all(len(c) == n_pts for c in sets):
        sets = same_order(sets)
    if (len(sets) < MIN_VIEWS or len(sets) != len(moves) or w < 16 or h < 16
            or any(len(c) != n_pts or not np.all(np.isfinite(c)) for c in sets)
            or any(len(m) != 2 for m in moves) or not np.all(np.isfinite(np.array(moves)))
            or (z is not None and not math.isfinite(z))):
        raise HeadLensError("camera.headlens.invalid")
    f, cx, cy = float(w), w / 2.0, h / 2.0
    K = np.array([[f, 0, cx], [0, f, cy], [0, 0, 1]])
    grid = L.board_points(HEAD_PATTERN, 1.0)[:, :2]
    obj = L.board_points(HEAD_PATTERN, 1.0).astype(np.float32)
    # start values: the board pose in every picture (squares as unit), then the moves give scale and turn
    poses = []
    for c in sets:
        ok, rv, tv = cv2.solvePnP(obj, c.astype(np.float32), K, None)
        if not ok:
            raise HeadLensError("camera.headlens.invalid")
        poses.append((_rot(rv), tv.ravel()))
    i0 = int(np.argmin([np.hypot(*(c.mean(0) - (cx, cy))) for c in sets]))
    Rp, tp = poses[i0]
    m0 = np.asarray(moves[i0])
    B = np.array([(Rp.T @ (t - tp))[:2] for _, t in poses])
    M = np.array(moves) - m0
    Lm, *_ = np.linalg.lstsq(M, B, rcond=None)      # B = M @ Lm  ->  b = Lm.T m
    Lm = Lm.T
    if not np.all(np.isfinite(Lm)) or abs(np.linalg.det(Lm)) < 1e-9:
        raise HeadLensError("camera.headlens.nofollow")
    flip = 1.0 if np.linalg.det(Lm) > 0 else -1.0
    s = 1.0 / math.sqrt(abs(np.linalg.det(Lm)))      # mm per square
    Rm = -s * Lm @ np.diag([1.0, flip])               # = Rot(-theta)
    th = math.atan2(-Rm[1, 0], Rm[0, 0])
    Rz = np.array([[math.cos(th), -math.sin(th), 0], [math.sin(th), math.cos(th), 0], [0, 0, 1]])
    R0 = Rp @ Rz.T
    rv0, _ = cv2.Rodrigues(R0)
    t00 = tp * s + R0 @ np.array([m0[0], flip * m0[1], 0.0])
    obs = np.vstack(sets)
    best = None
    for nk in (2, 3):
        p0 = np.r_[rv0.ravel(), th, s, t00, np.zeros(nk)]
        p, r = _lm(lambda q: (_project(q, grid, moves, flip, f, cx, cy, nk) - obs).ravel(), p0)
        rms = float(np.sqrt((r.reshape(-1, 2) ** 2).sum(1).mean()))
        if best is None or rms < 0.97 * best[2]:      # k3 only when it really helps
            best = (p, nk, rms)
    p, nk, rms = best
    # A tilted camera shows its focal length in the perspective of the card (Zhang: one tilted view gives two
    # conditions). With the focal length held at the picture width, a tilt of a few degrees is bent into the
    # lens and the correction is pixels off. So the focal length is fitted as well, held gently near the
    # picture width where nothing shows it (the card nearly square on: a weak pull, below a tenth of a pixel).
    n = obs.size

    def with_f(q):
        fq = f * math.exp(q[-1])
        res = (_project(q[:-1], grid, moves, flip, fq, cx, cy, nk) - obs).ravel()
        return np.r_[res, FOCAL_PULL * q[-1]]
    q, r = _lm(with_f, np.r_[p, 0.0])
    rq = float(np.sqrt((r[:n].reshape(-1, 2) ** 2).sum(1).mean()))
    if np.all(np.isfinite(q)) and abs(q[-1]) < 1.0 and rq <= rms:
        f = f * math.exp(q[-1])
        p, rms = q[:-1], rq
        K = np.array([[f, 0, cx], [0, f, cy], [0, 0, 1]])




    nv = len(moves)

    def with_slip(q):
        e = q[8 + nk:].reshape(nv, 2)
        mv = [(m[0] + e[i, 0], m[1] + e[i, 1]) for i, m in enumerate(moves)]
        res = (_project(q[:8 + nk], grid, mv, flip, f, cx, cy, nk) - obs).ravel()
        return np.r_[res, e.ravel() / SLIP_MM]
    q, r = _lm(with_slip, np.r_[p, np.zeros(2 * nv)])
    rs = float(np.sqrt((r[:n].reshape(-1, 2) ** 2).sum(1).mean()))
    slip = q[8 + nk:].reshape(nv, 2)
    if np.all(np.isfinite(q)) and rs <= rms:
        p, rms = q[:8 + nk], rs
    else:
        slip = np.zeros((nv, 2))
    k = list(p[8:8 + nk]) + [0.0] * (3 - nk)
    R = _rot(p[0:3])
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, abs(R[2, 2])))))
    Z = float(p[7])
    out = {"model": "standard", "size": [w, h], "K": K.tolist(), "D": [k[0], k[1], 0.0, 0.0, k[2]],
           "rms_px": rms, "fit": "Kopf von oben", "views": len(sets),
           "distinct": L.distinct_views(sets, w), "head": True,
           "mm_per_px": abs(Z) / f, "square_mm": float(abs(p[4])), "tilt_deg": tilt, "flip_y": flip < 0,
           "moves_mm": [list(m) for m in moves], "slip_mm": float(np.hypot(*slip.T).max()) if nv else 0.0, "corners": [np.round(c, 2).tolist() for c in sets]}
    out["rms_mm"] = rms * out["mm_per_px"]
    if z is not None:
        out["z_mm"] = z
    out["sane"] = False
    lost = [_project(p, grid, [m], flip, f, cx, cy, nk) for m in missed_mm]
    unseen, gap = unseen_places(sets, lost, out) if lost else (None, False)
    _check(out, p, sets, (w, h), unseen)          # raises HeadLensError with the sentence for the user
    if gap:                                       # a hole in the middle: better measured again
        raise HeadLensError("camera.headlens.uneven")
    out["measured"] = list(covered_region(sets, (w, h), out, unseen))
    out["coverage"] = coverage([L.undistort_points(out, c) for c in sets], (w, h))
    out["sane"] = True
    return out


def look_calibration(lens: dict | None):
    """Scale and turn of the straightened picture against the axes, from the card seen on known moves, as a
    HeadCalibration with offset 0 - only for looking: where the camera sits beside the laser is not in it, so it must
    never be stored as the measuring-in of the head. None: this lens was not made over the moving head, or the
    picture does not follow the moves as a camera from above does (mirrored)."""
    from .calib import HeadCalibration
    try:
        sets, moves = lens["corners"], np.asarray(lens["moves_mm"], float)
        size = (int(lens["size"][0]), int(lens["size"][1]))
        px = np.array([L.undistort_points(lens, c).mean(0) for c in sets])
    except (TypeError, KeyError, ValueError, IndexError):
        return None
    if len(px) != len(moves) or len(px) < 3 or not (np.isfinite(px).all() and np.isfinite(moves).all()):
        return None
    # a thing that lies still: the head moves by m, its picture by -m (picture y runs down)
    m = (moves - moves.mean(0)) @ np.array([1.0, 1j])
    q = (px - px.mean(0)) @ np.array([1.0, -1j])
    power = float((abs(q) ** 2).sum())
    if power <= 0 or not abs(m).any():
        return None
    k = -np.vdot(q, m) / power
    if np.linalg.norm(m + k * q) > 0.05 * np.linalg.norm(m):
        return None
    return HeadCalibration(float(abs(k)), math.degrees(math.atan2(k.imag, k.real)), (0.0, 0.0), size)


MAX_RMS_PX = 1.0
MAX_SLIP_MM = 0.3       # a picture farther beside its move: the card slid
SLIP_MM = 0.1           # how far a picture may sit beside its move (machine, mm) before it costs a pixel
FOCAL_PULL = 2.0        # residual (px) for a focal length e times off the picture width
MAX_TILT_DEG = 15.0


def _check(out: dict, p, sets, size, unseen=None) -> None:
    ""
    vals = [out["rms_px"], out["mm_per_px"], out["tilt_deg"]] + list(out["D"]) + list(p)
    if not all(math.isfinite(float(v)) for v in vals) or p[7] <= 0 or out["mm_per_px"] <= 0:
        raise HeadLensError("camera.headlens.invalid")      # no depth, board behind the camera, nothing finite
    if out.get("slip_mm", 0.0) > MAX_SLIP_MM:
        raise HeadLensError("camera.headlens.slid")         # more than the machine stands beside its moves
    if out["rms_px"] > MAX_RMS_PX:
        raise HeadLensError("camera.headlens.bad")
    if out["tilt_deg"] > MAX_TILT_DEG:
        raise HeadLensError("camera.headlens.tilted")
    # the correction must not fold over inside the picture: the radius has to grow outwards everywhere
    w, h = size
    k1, k2, k3 = out["D"][0], out["D"][1], out["D"][4]
    rmax = math.hypot(w / 2, h / 2) / float(out["K"][0][0])
    r = np.linspace(0, rmax, 200)
    if np.any(np.diff(r * (1 + k1 * r ** 2 + k2 * r ** 4 + k3 * r ** 6)) <= 0):
        raise HeadLensError("camera.headlens.bad")
    if covered_region(sets, size, out, unseen) is None:
        raise HeadLensError("camera.headlens.uneven")


def grade(lens: dict) -> str:
    ""
    if look_calibration(lens) is not None:
        return "camera.headlens.scan"
    return "camera.headlens.good" if float(lens.get("rms_px", 99)) <= 0.5 else "camera.headlens.ok"
