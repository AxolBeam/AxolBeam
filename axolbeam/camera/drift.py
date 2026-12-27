"""Fixed frame marks: notice and correct a camera that has slipped since the alignment.

Set up once: four high-contrast marks (round stickers) on the machine frame in the corners of
the picture, clicked in a photo taken while the alignment is still valid. Laserwerk keeps a small
picture of each mark and where it was.

On every overview photo the marks are searched again near their old place (template matching,
sub-pixel). If they moved, the movement of the camera is a homography G between the old and the
new ideal (distortion-free) pixels; for a camera that turned on its mount this is exact for all
depths, so G @ H corrects the alignment of the bed even though the marks sit on the frame.
A slip with translation is only approximately corrected; a big slip gives a warning.
"""
from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field

import numpy as np

HALF = 28            # template half size in pixels (4K picture)
SEARCH = 0.05        # search radius as part of the picture width
MIN_SCORE = 0.6      # normalised correlation below this: mark not found
FIT_TOL = 0.0015     # a mark further than this part of the picture width (at least 2.5 px) from the
                     # camera-movement model does not belong to the others: not used for the correction
SAME_PX = 0.8        # below this movement nothing is corrected
WARN_FRAC = 0.015    # movement above this part of the picture width: tell the user to realign
NAMES = ("vorne links", "vorne rechts", "hinten rechts", "hinten links")


def _gray(img: np.ndarray) -> np.ndarray:
    import cv2
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
    return np.ascontiguousarray(g)


def refine_point(img: np.ndarray, x: float, y: float, radius: int = 40) -> tuple[float, float]:
    """Centre of the blob (dark or bright sticker) nearest to a click; the click if none."""
    import cv2
    g = _gray(img)
    hgt, wid = g.shape
    x0, y0 = max(0, int(x) - radius), max(0, int(y) - radius)
    x1, y1 = min(wid, int(x) + radius + 1), min(hgt, int(y) + radius + 1)
    win = g[y0:y1, x0:x1]
    if win.size < 16 or win.std() < 8:
        return float(x), float(y)
    _, th = cv2.threshold(win, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    best = None
    for mask in (th, 255 - th):                         # bright sticker or dark sticker
        n, lab, stats, cent = cv2.connectedComponentsWithStats(mask)
        for i in range(1, n):
            area = stats[i, cv2.CC_STAT_AREA]
            bx, by, bw, bh = stats[i, :4]
            if area < 12 or bx == 0 or by == 0 or bx + bw >= win.shape[1] or by + bh >= win.shape[0]:
                continue                                 # too small or cut by the window: background
            fill = area / float(bw * bh)
            if fill < 0.5 or max(bw, bh) > 2.5 * min(bw, bh):
                continue                                 # not round
            d = np.hypot(cent[i][0] + x0 - x, cent[i][1] + y0 - y)
            if best is None or d < best[0]:
                best = (d, cent[i][0] + x0, cent[i][1] + y0)
    if best is None or best[0] > radius:
        return float(x), float(y)
    return float(best[1]), float(best[2])


def _patch(g: np.ndarray, x: float, y: float, half: int) -> np.ndarray | None:
    xi, yi = int(round(x)), int(round(y))
    if xi - half < 0 or yi - half < 0 or xi + half >= g.shape[1] or yi + half >= g.shape[0]:
        return None
    return g[yi - half:yi + half + 1, xi - half:xi + half + 1].copy()


def make_marks(img: np.ndarray, pts, orient: dict) -> dict:
    """Reference of the fixed marks from a photo (turned like the camera settings)."""
    g = _gray(img)
    half = max(12, int(round(HALF * g.shape[1] / 3840)))
    out = {"orient": dict(orient), "size": [int(g.shape[1]), int(g.shape[0])], "half": half,
           "pts": [], "patches": [], "date": time.strftime("%Y-%m-%d %H:%M")}
    for x, y in pts:
        p = _patch(g, x, y, half)
        if p is None:
            raise ValueError("Marke zu nah am Bildrand – etwas weiter ins Bild kleben")
        out["pts"].append([float(x), float(y)])
        out["patches"].append(base64.b64encode(p.tobytes()).decode("ascii"))
    return out


def _subpixel(res: np.ndarray, x: int, y: int) -> tuple[float, float]:
    def para(a, b, c):
        d = a - 2 * b + c
        return 0.0 if abs(d) < 1e-12 else 0.5 * (a - c) / d
    dx = para(res[y, x - 1], res[y, x], res[y, x + 1]) if 0 < x < res.shape[1] - 1 else 0.0
    dy = para(res[y - 1, x], res[y, x], res[y + 1, x]) if 0 < y < res.shape[0] - 1 else 0.0
    return x + dx, y + dy


def track(img: np.ndarray, marks: dict) -> tuple[np.ndarray, np.ndarray]:
    """Where the marks are now: (N, 2) pixels (NaN = not found) and their scores."""
    import cv2
    g = _gray(img)
    sx = g.shape[1] / marks["size"][0]
    if abs(sx - g.shape[0] / marks["size"][1]) > 0.01:
        raise ValueError("Bildformat passt nicht zu den eingemessenen Marken")
    if abs(sx - 1) > 1e-6:                               # other resolution: compare at the old one
        g = cv2.resize(g, (marks["size"][0], marks["size"][1]), interpolation=cv2.INTER_AREA)
    half = int(marks["half"])
    r = int(SEARCH * g.shape[1])
    pts, scores = [], []
    for (x, y), b64 in zip(marks["pts"], marks["patches"]):
        tpl = np.frombuffer(base64.b64decode(b64), np.uint8).reshape(2 * half + 1, 2 * half + 1)
        x0, y0 = max(0, int(x) - r - half), max(0, int(y) - r - half)
        x1, y1 = min(g.shape[1], int(x) + r + half + 1), min(g.shape[0], int(y) + r + half + 1)
        win = g[y0:y1, x0:x1]
        if win.shape[0] <= tpl.shape[0] or win.shape[1] <= tpl.shape[1]:
            pts.append([np.nan, np.nan]); scores.append(0.0)
            continue
        res = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
        _, best, _, (bx, by) = cv2.minMaxLoc(res)
        fx, fy = _subpixel(res, bx, by)
        if best < MIN_SCORE:
            pts.append([np.nan, np.nan])
        else:
            pts.append([(x0 + fx + half) * sx, (y0 + fy + half) * sx])
        scores.append(float(best))
    return np.array(pts, float), np.array(scores, float)


@dataclass
class DriftResult:
    level: str                    # "none" (no marks), "same", "corrected", "warn", "fail"
    text: str = ""
    G: np.ndarray | None = None   # ideal pixels of the reference -> ideal pixels now
    shift_px: float = 0.0
    found: int = 0
    pts: list = field(default_factory=list)


def _rot(v) -> np.ndarray:
    import cv2
    R, _ = cv2.Rodrigues(np.asarray(v, float).reshape(3, 1))
    return R


def _model_G(p, K, Ki) -> np.ndarray:
    """Movement of a camera that turned on its mount (3 angles) and came a little closer or went
    further away (zoom about the principal point): G = K diag(s, s, 1) R K^-1, 4 parameters."""
    s = float(np.exp(p[3]))
    return K @ np.diag([s, s, 1.0]) @ _rot(p[:3]) @ Ki


def fit_movement(a: np.ndarray, b: np.ndarray, K: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Least squares fit of the 4-parameter camera movement taking ideal pixels a to b (H4).
    Returns (G, distance of every point from the model in pixels). Unlike a homography (8 degrees
    of freedom, exact for any 4 points) it cannot follow a wrong mark, so the rest shows it."""
    from .calib import apply_h
    Ki = np.linalg.inv(K)
    p = np.zeros(4)

    def res(q):
        return (apply_h(_model_G(q, K, Ki), a) - b).ravel()

    for _ in range(20):
        r0 = res(p)
        J = np.empty((r0.size, 4))
        for k in range(4):
            dp = np.zeros(4)
            dp[k] = 1e-6
            J[:, k] = (res(p + dp) - r0) / 1e-6
        step, *_ = np.linalg.lstsq(J, -r0, rcond=None)
        p = p + step
        if np.abs(step).max() < 1e-10:
            break
    G = _model_G(p, K, Ki)
    d = np.hypot(*(apply_h(G, a) - b).T)
    return G / G[2, 2], d


def _camera_matrix(cal, w: int, h: int) -> np.ndarray:
    if cal is not None and getattr(cal, "lens", None):
        try:
            return np.array(cal._lens()["K"], float)
        except Exception:  # noqa: BLE001
            pass
    f = 0.8 * w                                        # rough: only the plausibility test uses it
    return np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], float)


def check(img: np.ndarray, marks: dict | None, cal=None) -> DriftResult:
    """Compare a photo with the reference marks. `cal` (OverviewCalibration for this picture size)
    supplies the lens; without it raw pixels are used.
    Plausibility (H4): the marks must have moved together like a camera that turned or shifted a
    little (fit_movement). A mark that does not fit (a similar spot found instead of a covered
    sticker, a sticker that came off) is left out and named; if the rest does not agree either,
    nothing is corrected and the user is warned."""
    from .calib import fit_homography
    if not marks or not marks.get("pts"):
        return DriftResult("none")
    try:
        now, scores = track(img, marks)
    except Exception as e:  # noqa: BLE001
        return DriftResult("fail", f"Feste Marken nicht prüfbar: {e}")
    hgt, wid = img.shape[:2]
    ref = np.array(marks["pts"], float) * (wid / marks["size"][0])
    ok = ~np.isnan(now[:, 0])
    n = int(ok.sum())
    name = (lambda i: NAMES[i] if i < len(NAMES) else str(i + 1))
    missing = [name(i) for i in np.where(~ok)[0]]
    if n < 3:
        return DriftResult("fail", f"Feste Marken nicht gefunden ({', '.join(missing)}) – verdeckt? "
                                   "Keine Lageprüfung.", found=n, pts=now.tolist())
    und = (lambda p: cal.undistort(p)) if cal is not None else (lambda p: p)
    a_all, b_all = np.full_like(ref, np.nan), np.full_like(ref, np.nan)
    a_all[ok], b_all[ok] = und(ref[ok]), und(now[ok])
    K = _camera_matrix(cal, wid, hgt)
    tol = max(2.5, FIT_TOL * wid)
    idx = list(np.where(ok)[0])
    _G, d = fit_movement(a_all[idx], b_all[idx], K)
    odd = []
    if d.max() > tol and len(idx) == 4:
        # leave out the worst mark; the other three must agree
        worst = idx[int(np.argmax(d))]
        rest = [i for i in idx if i != worst]
        _G3, d3 = fit_movement(a_all[rest], b_all[rest], K)
        if d3.max() <= tol:
            odd.append(worst)
            idx = rest
            d = d3
    if d.max() > tol:
        ok_idx = list(np.where(ok)[0])
        moves = np.hypot(*(now[ok_idx] - ref[ok_idx]).T)
        if moves.min() > 3 * tol:                      # every mark moved a lot: the camera itself
            return DriftResult("fail", f"Kamera verrutscht (Marken um bis zu {moves.max():.0f} Pixel verschoben) – "
                                       "zu weit zum Ausgleichen: bitte neu ausrichten.", found=n, pts=now.tolist())
        return DriftResult("fail", "Feste Marken widersprechen sich (passen nicht zu einer Kamerabewegung, "
                                   f"Abweichung {d.max():.0f} Pixel) – nicht ausgeglichen. Marken verdeckt oder "
                                   "abgelöst? Bitte prüfen, ggf. im Assistenten „Kamerahöhe & Lage“ neu einmessen.",
                           found=n, pts=now.tolist())
    used = np.zeros(len(ref), bool)
    used[idx] = True
    pts_out = now.copy()
    pts_out[~used] = np.nan
    parts = ([f"{', '.join(missing)} verdeckt"] if missing else []) + \
        [f"{name(i)} passt nicht zu den anderen – Fleck oder verschoben?" for i in odd]
    extra = f" ({'; '.join(parts)})" if parts else ""
    shift = float(np.hypot(*(now[used] - ref[used]).T).max())
    if shift < SAME_PX:
        return DriftResult("same", f"Kamera unverändert (feste Marken{'; ' + '; '.join(parts) if parts else ''}).",
                           None, shift, len(idx),
                           pts_out.tolist())
    a, b = a_all[used], b_all[used]
    if len(idx) >= 4:
        G = fit_homography(a, b)                            # four marks that agree: exact for a turn
    else:
        G, _d = fit_movement(a, b, K)                       # three: the 4-parameter movement
    rest = float(d.max())
    if shift > WARN_FRAC * wid:
        return DriftResult("warn", f"Kamera deutlich verrutscht ({shift:.0f} Pixel){extra}: ausgeglichen, "
                                   "aber bitte bald neu ausrichten.", G, shift, len(idx), pts_out.tolist())
    return DriftResult("corrected", f"Kamera um {shift:.1f} Pixel verrutscht{extra} – ausgeglichen "
                                    f"(Marken stimmen auf {rest:.1f} Pixel).",
                       G, shift, len(idx), pts_out.tolist())


def corrected(cal, res: DriftResult):
    """The calibration with the slip applied (bed -> ideal pixel now = G @ H)."""
    if res is None or res.G is None:
        return cal
    from copy import copy
    c = copy(cal)
    H = np.asarray(res.G) @ np.array(cal.H, float)
    c.H = (H / H[2, 2]).tolist()
    return c
