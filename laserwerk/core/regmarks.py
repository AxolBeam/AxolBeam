"""Registration marks for continuing a job on a workpiece that was moved or put back.

For a new job the operator chooses and confirms three places. Their nominal positions go into
the checkpoint. Older jobs may have two to six marks. The planning helpers are not used to
choose places in the user interface.

What a number of marks can do (judge()):
  0, 1   nothing: with one mark the turn of the workpiece stays unknown
  2      shift and turn, but swapped marks and a workpiece turned over cannot be seen: the user confirms it
  3+     shift, turn, swap and turning over are checked; from 4 on exactly one that cannot be read may be left out (may_miss),
         then the user confirms the position: the rest can look like another part of the layout, turned
A symmetrical layout (set by hand) counts like two marks, whatever its number. To continue, the crosses are found again
(overview camera, or by hand: head on the cross / click in the camera picture); the rigid
movement (shift and turn, no scaling) from nominal to found is fitted and the rest of the job is
moved with it.

All coordinates are machine coordinates (those of the G-code) unless a name says otherwise.
"""
from __future__ import annotations

import math
import re
from itertools import permutations

import numpy as np

DIST = 6.0            # mm between the parts' box and the marks
SIZE = 4.0            # arm length of a cross in mm
MIN_SIDE_DIFF = 5.0   # the triangle's sides differ at least this much (matching without doubt)
MAX_RESIDUAL = 0.3    # mm: a fit worse than this is not used
MIN_MARKS = 2         # fewer: the turn of the workpiece is unknown
MAX_MARKS = 6
MIN_GAP = 10.0        # mm between two marks
SAME = 1.5            # mm: a layout that comes this close to itself when swapped or mirrored cannot tell them apart
AIM = 0.2             # mm: how well one mark is aimed at, for the estimate of the error at the far end of the job
CHECK_OFF = 2.0       # mm: right after burning nothing has moved, a camera that sees a mark farther away is wrong
MAX_ERROR = 1.0       # mm: an estimated error above this: the marks lie too close together for this job
WARN_ERROR = 0.45


def _plan_three(bounds, work_w: float, work_h: float, dist: float = DIST) -> tuple[list[tuple[float, float]] | None, list[str]]:
    """Three cross positions around the burn box bounds=(x0, y0, x1, y1), inside the work area:
    two corners of one side of the box grown by dist, the third on a side next to them.
    (None, [why]) when no layout fits."""
    x0, y0, x1, y1 = bounds
    ax, ay, bx, cy = x0 - dist, y0 - dist, x1 + dist, y1 + dist
    corners = [(ax, ay), (bx, ay), (bx, cy), (ax, cy)]          # front left, front right, back right, back left
    m = SIZE / 2 + 0.5
    for i in range(4):                                            # front side first, then right, back, left
        p, q = corners[i], corners[(i + 1) % 4]
        for anchor, other, adj in ((p, q, corners[(i - 1) % 4]), (q, p, corners[(i + 2) % 4])):
            length = math.dist(anchor, adj)
            ux, uy = (adj[0] - anchor[0]) / length, (adj[1] - anchor[1]) / length
            for f in (1.0, 0.8, 0.62, 0.45, 0.3):
                c_len = min(length, max(15.0, f * length))
                pts = [anchor, other, (anchor[0] + ux * c_len, anchor[1] + uy * c_len)]
                sides = _sides(pts)
                if min(abs(sides[0] - sides[1]), abs(sides[1] - sides[2]), abs(sides[0] - sides[2])) < MIN_SIDE_DIFF:
                    continue
                if min(sides) < 12.0:
                    continue
                if all(m <= x <= work_w - m and m <= y <= work_h - m for x, y in pts):
                    return [(round(x, 3), round(y, 3)) for x, y in pts], []
    return None, [f"Die Passmarken ({dist:g} mm neben den Teilen) passen nicht in den Arbeitsbereich "
                  f"{work_w:g} x {work_h:g} mm. Teile etwas weiter nach innen schieben."]


def plan_marks(bounds, work_w: float, work_h: float, dist: float = DIST,
               count: int = 3) -> tuple[list[tuple[float, float]] | None, list[str]]:
    """count cross positions at the outer corners around the burn box bounds=(x0, y0, x1, y1), inside the work
    area, as far apart as the bed allows. From three marks on the layout has no twin (turned or mirrored).
    (None, [why]) when no layout fits: the number never changes silently."""
    count = max(MIN_MARKS, min(MAX_MARKS, int(count)))
    if count == 3:
        return _plan_three(bounds, work_w, work_h, dist)
    x0, y0, x1, y1 = bounds
    ax, ay, bx, cy = x0 - dist, y0 - dist, x1 + dist, y1 + dist
    m = SIZE / 2 + 0.5
    corners = [(ax, ay), (bx, ay), (bx, cy), (ax, cy)]
    free = [p for p in corners if m <= p[0] <= work_w - m and m <= p[1] <= work_h - m]
    why = [f"{count} Passmarken ({dist:g} mm neben den Teilen) passen nicht in den Arbeitsbereich "
           f"{work_w:g} x {work_h:g} mm. Teile etwas weiter nach innen schieben oder weniger Passmarken nehmen."]
    if count == 2:
        pairs = [(math.dist(p, q), i, j) for i, p in enumerate(free) for j, q in enumerate(free) if i < j]
        if not pairs or max(pairs)[0] < MIN_GAP:
            return None, why
        _d, i, j = max(pairs, key=lambda t: (t[0], -t[1]))
        return [tuple(round(v, 3) for v in free[k]) for k in (i, j)], []
    pts, w3 = _plan_three(bounds, work_w, work_h, dist)
    if pts is None:
        return None, w3
    pool = list(free)
    for (px, py), (qx, qy) in zip(corners, corners[1:] + corners[:1]):
        for f in (0.2, 0.35, 0.5, 0.65, 0.8):
            c = (px + f * (qx - px), py + f * (qy - py))
            if m <= c[0] <= work_w - m and m <= c[1] <= work_h - m:
                pool.append(c)
    while len(pts) < count:
        best = None
        for c in pool:
            gap = min(math.dist(c, p) for p in pts)
            if gap < MIN_GAP or (best is not None and gap <= best[0]):
                continue
            new = pts + [(round(c[0], 3), round(c[1], 3))]
            if not twins(new):
                best = (gap, new)
        if best is None:
            return None, why
        pts = best[1]
    return pts, []


def twins(pts, tol: float = SAME) -> str:
    """What this layout cannot tell apart: "turn" (it looks the same with marks swapped), "mirror" (the same when
    the workpiece is turned over), "both" or "" (every place is unique)."""
    p = np.asarray(pts, float)
    n = len(p)
    if n < 2:
        return "both"
    d = np.linalg.norm(p[:, None] - p[None], axis=2)
    flipped = p * (-1.0, 1.0)
    out = set()
    for order in permutations(range(n)):
        o = list(order)
        if np.abs(d[np.ix_(o, o)] - d).max() > 2 * tol:         # (never drops a fit within tol: triangle inequality)
            continue
        if "turn" not in out and o != sorted(o) and fit_rigid(p, p[o])["residual"] < tol:
            out.add("turn")
        if "mirror" not in out and fit_rigid(p, flipped[o])["residual"] < tol:
            out.add("mirror")
        if len(out) == 2:
            return "both"
    return next(iter(out), "")


def error_at(used, points, aim: float = AIM) -> float:
    """Expected error (mm) at the farthest of points when every used mark is met within aim: marks close together
    make a small error of the turn grow over a large job."""
    u = np.asarray(used, float)
    q = np.asarray(points, float)
    if not len(q):
        return 0.0
    c = u.mean(axis=0)
    spread = float(((u - c) ** 2).sum())
    if len(u) < 2 or spread < 1e-9:
        return math.inf
    far = float(((q - c) ** 2).sum(axis=1).max())
    return aim * math.sqrt(1.0 / len(u) + far / spread)


def burn_points(lines) -> list[tuple[float, float]]:
    """The corners of what the job burns (machine coordinates), [] when it burns nothing."""
    from .estimate import parse_moves
    mv = [m for m in parse_moves(lines) if m.burning]
    if not mv:
        return []
    xs = [v for m in mv for v in (m.x0, m.x1)]
    ys = [v for m in mv for v in (m.y0, m.y1)]
    return [(x, y) for x in (min(xs), max(xs)) for y in (min(ys), max(ys))]


def judge(fit: dict, points=()) -> dict:
    """Completes a fit with what decides whether it may be used: "twins" (what the used marks cannot tell apart, the
    user has to confirm it: "confirmed") and "error" (mm, expected at the farthest of points)."""
    fit["twins"] = twins(fit["src"])
    fit["error"] = error_at(fit["src"], points, max(AIM, float(fit["residual"])))
    fit.setdefault("confirmed", False)
    return fit


def may_miss(count: int, left: int) -> bool:
    """May a job with count marks be placed with only left of them? One may be missing, and three have to remain."""
    return left == count or (left == count - 1 and left >= 3)


def check_burnt(fit: dict | None, count: int) -> tuple[bool, float]:
    """The check right after burning, before the job: (fine, how far off the camera sees the marks, mm). The workpiece
    has not moved, so every one of the count marks must be seen where it was burnt. A fit with "twins" also
    needs the user: with two marks swapped or an even layout turned, every mark is seen in its place all the same. A fit alone is not enough: it exists as well for marks that were mixed up or read too far off."""
    src, found = (fit or {}).get("src") or [], (fit or {}).get("found") or []
    if len(src) != len(found) or len(src) < MIN_MARKS:
        return False, math.inf
    off = max(math.dist(a, b) for a, b in zip(src, found))
    return len(src) == int(count) and off <= CHECK_OFF, off


def locate(nominal, found, points=(), count: int | None = None) -> tuple[dict | None, str, dict | None]:
    """THE calculation from measured marks to the position of the workpiece, for the check at the start of a job and
    for continuing one. Without any window: nominal and found are places in machine coordinates (same order, 2 to
    MAX_MARKS), points the corners of what is burnt (burn_points), count how many marks the job has (when one was left out:
    then "twins" is never empty, at least "part"). Where the head stands plays no part.

    (fit, "", fit) when it may be used, else (None, reason, the fit as far as it was made). Reasons: "few" (the
    turn is unknown), "mirrored", "residual" (the marks do not fit together), "close" (too close together for this
    job), "missing" (more marks left out than may_miss allows). A fit with "twins" is usable only after the user has confirmed it (fit["confirmed"])."""
    nominal, found = list(nominal), list(found)
    if len(nominal) < MIN_MARKS or len(nominal) != len(found):
        return None, "few", None
    if count is not None and not may_miss(int(count), len(nominal)):
        return None, "missing", None
    f = fit_rigid(nominal, found)
    if f["mirrored"]:
        return None, "mirrored", f
    if not f["residual"] <= MAX_RESIDUAL:
        return None, "residual", f
    judge(f, points)
    if not f["error"] <= MAX_ERROR:
        return None, "close", f
    if count is not None and len(nominal) < int(count) and not f["twins"]:
        f["twins"] = "part"         # three of four can lie exactly like three others, half a turn round
    f["found"] = [(float(x), float(y)) for x, y in found]
    return f, "", f


def _sides(pts) -> list[float]:
    a, b, c = pts
    return [math.dist(a, b), math.dist(b, c), math.dist(a, c)]


def marks_gcode(pts, s_value: float, feed: float = 600.0, size: float = SIZE, mode: str = "M4") -> list[str]:
    """The crosses as the job's first step: low power, beam only while moving."""
    from .gcode import _fmt
    h = size / 2
    out = ["; Passmarken", "G90 G21", "M5 S0", f"{mode} S0"]
    for x, y in pts:
        out += [f"G0 X{_fmt(x - h)} Y{_fmt(y)}", f"G1 X{_fmt(x + h)} Y{_fmt(y)} S{_fmt(s_value)} F{_fmt(feed)}",
                f"G0 X{_fmt(x)} Y{_fmt(y - h)}", f"G1 X{_fmt(x)} Y{_fmt(y + h)} S{_fmt(s_value)} F{_fmt(feed)}"]
    out.append("M5 S0")
    return out


# ------------------------------------------------------------------ fit
def fit_rigid(src, dst) -> dict:
    """Rigid movement (turn + shift, no scaling) that maps src onto dst (lists of (x, y), same
    order). Returns angle (degrees), t, residual (largest distance after the fit, mm), mirrored."""
    a = np.asarray(src, float)
    b = np.asarray(dst, float)
    ca, cb = a.mean(axis=0), b.mean(axis=0)
    h = (a - ca).T @ (b - cb)
    u, _s, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    r = vt.T @ np.diag([1.0, d]) @ u.T     # always a proper turn; the residual shows a mismatch
    t = cb - r @ ca
    res = np.linalg.norm((a @ r.T + t) - b, axis=1)
    ang = math.degrees(math.atan2(r[1, 0], r[0, 0]))
    # the best fit would need a mirror image: material turned over. With marks (nearly) on one line the sign says
    # nothing; then the turn fits as well and twins() asks the user instead
    mirrored = d < 0 and float(res.max()) > MAX_RESIDUAL
    return {"angle": ang, "t": (float(t[0]), float(t[1])), "residual": float(res.max()),
            "mirrored": bool(mirrored), "center": (float(ca[0]), float(ca[1])),
            "src": [(float(x), float(y)) for x, y in a]}


def apply(fit: dict, x: float, y: float) -> tuple[float, float]:
    a = math.radians(fit["angle"])
    c, s = math.cos(a), math.sin(a)
    return c * x - s * y + fit["t"][0], s * x + c * y + fit["t"][1]


def describe(fit: dict, mirrored_axes: bool = False) -> str:
    """'Werkstück 2,4 mm verschoben, 0,8° gedreht' (the shift of the marks' centre). mirrored_axes: the machine counts from
    a corner (or with swapped axes) where a turn in its numbers looks the other way round on the bed."""
    turn = -fit["angle"] if mirrored_axes else fit["angle"]
    cx, cy = fit.get("center", (0.0, 0.0))
    nx, ny = apply(fit, cx, cy)
    shift = math.hypot(nx - cx, ny - cy)
    return (f"Werkstück {shift:.1f} mm verschoben, {abs(fit['angle']):.1f}° gedreht".replace(".", ",")
            + ("" if abs(turn) < 0.05 else (" (gegen den Uhrzeigersinn)" if turn > 0
                                                      else " (im Uhrzeigersinn)")))


def match_marks(nominal, found, tol: float = 1.0) -> tuple[list | None, str]:
    """Pick the found points (any order, more candidates allowed) that form the nominal layout. (points in nominal
    order, '') or (None, why). Another group of points that fits as well, or only a mirrored one: None (not clear).
    When the same points fit in more than one order (two marks, symmetrical layout) the one with the smallest turn is
    taken; judge() marks such a fit so that the user has to confirm it."""
    nom = [tuple(p) for p in nominal]
    n = len(nom)
    if n < MIN_MARKS:
        return None, "Zu wenige Passmarken: mit nur einer ist die Drehung des Werkstücks unbekannt."
    cands = [tuple(p[:2]) for p in found][:15]
    hits: dict[frozenset, tuple] = {}

    def grow(pick):
        k = len(pick)
        if k == n:
            pts = [cands[i] for i in pick]
            f = fit_rigid(nom, pts)
            if not f["mirrored"] and f["residual"] <= tol:
                key = frozenset(pick)
                if key not in hits or abs(f["angle"]) < abs(hits[key][1]["angle"]):
                    hits[key] = (pts, f)
            return
        for i, c in enumerate(cands):
            if i not in pick and all(abs(math.dist(c, cands[j]) - math.dist(nom[k], nom[m])) <= tol
                                     for m, j in enumerate(pick)):
                grow(pick + [i])
    grow([])
    if not hits:
        return None, f"Nicht alle {n} Passmarken eindeutig gefunden."
    if len(hits) > 1:
        return None, SEVERAL
    return next(iter(hits.values()))[0], ""


SEVERAL = "Mehrere Passmarken-Gruppen passen: nicht eindeutig."


def find_marks(img, px_per_mm: float, bed_h: float, nominal_ws, shift=(0.0, 0.0), size: float = SIZE) -> dict:
    """Crosses in the rectified bed picture (row 0 = back, px_per_mm, work area coordinates).
    nominal_ws: nominal mark places in work area coordinates. Returns {"ok", "points" (work
    area, nominal order), "fit", "why"}, and "several": True when more than one group of crosses could be the marks."""
    from ..camera.detect import cross_candidates, image_to_bed
    lo = max(6, int(size * px_per_mm * 0.5))
    hi = max(lo + 4, int(size * px_per_mm * 2.0))
    cands = cross_candidates(img, min_px=lo, max_px=hi)
    if not cands:
        return {"ok": False, "why": "Keine Passmarken im Kamerabild gefunden.", "points": None, "fit": None}
    mm = image_to_bed(np.array([[c[0], c[1]] for c in cands]), px_per_mm, bed_h, shift)
    pts, why = match_marks(nominal_ws, [tuple(p) for p in mm])
    if pts is None:
        return {"ok": False, "why": why, "points": None, "fit": None, "several": why == SEVERAL}
    f = fit_rigid(nominal_ws, pts)
    if f["residual"] > MAX_RESIDUAL:
        return {"ok": False, "why": f"Passmarken passen nicht genau zusammen (Restfehler {f['residual']:.2f} mm "
                f"> {MAX_RESIDUAL:g} mm).", "points": pts, "fit": f}
    return {"ok": True, "why": "", "points": pts, "fit": f}


# ------------------------------------------------------------------ G-code
_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")


def transform_gcode(lines: list[str], fit: dict) -> list[str]:
    """Move and turn the X/Y of every motion line with the fit. Every moved line gets both X
    and Y (a turn mixes them); relative moves (G91) and arc centres (I, J) turn as vectors.
    Travel (G0) after the last burning move (back to the origin, finish position) belongs to the
    machine, not to the workpiece: it stays."""
    from .estimate import parse_moves
    from .gcode import _fmt
    burning = [m.line for m in parse_moves(lines) if m.burning]
    tail = (max(burning) + 1) if burning else len(lines)
    motion = 0
    a = math.radians(fit["angle"])
    c, s = math.cos(a), math.sin(a)
    tx, ty = fit["t"]
    absolute = True
    arc_rel = True
    x = y = 0.0
    out = []
    for raw in lines:
        code, sep, comment = raw.partition(";")
        parens = re.findall(r"\([^)]*\)", code)          # (comments) stay as they are, at the end
        code = re.sub(r"\([^)]*\)", " ", code)
        u = code.upper()
        if not u.strip() or u.strip().startswith("$"):
            out.append(raw)
            continue
        words = _WORD.findall(u)
        gs = [float(v) for k, v in words if k == "G"]
        if 90 in gs:
            absolute = True
        if 91 in gs:
            absolute = False
        if 91.1 in gs:
            arc_rel = True
        if 90.1 in gs:
            arc_rel = False
        if 53 in gs or 28 in gs or 30 in gs or 92 in gs or 10 in gs:
            out.append(raw)              # machine / setting coordinates: not moved
            continue
        for g in gs:
            if g in (0, 1, 2, 3):
                motion = int(g)
        w = {k: float(v) for k, v in words if k in "XYIJ"}
        if "X" not in w and "Y" not in w:
            out.append(raw)
            continue
        if len(out) >= tail and motion == 0 and absolute:
            x, y = w.get("X", x), w.get("Y", y)
            out.append(raw)
            continue
        if absolute:
            nx, ny = w.get("X", x), w.get("Y", y)
            x, y = nx, ny
            px, py = c * nx - s * ny + tx, s * nx + c * ny + ty
        else:
            dx, dy = w.get("X", 0.0), w.get("Y", 0.0)
            x, y = x + dx, y + dy
            px, py = c * dx - s * dy, s * dx + c * dy
        rest = _WORD.sub(lambda m: "" if m.group(1) in "XYIJ" else m.group(0), u).split()
        new = " ".join(rest)
        new += f" X{_fmt(px)} Y{_fmt(py)}"
        if "I" in w or "J" in w:
            i, j = w.get("I", 0.0), w.get("J", 0.0)
            if arc_rel:
                ni, nj = c * i - s * j, s * i + c * j
            else:
                ni, nj = c * i - s * j + tx, s * i + c * j + ty
            new += f" I{_fmt(ni)} J{_fmt(nj)}"
        out.append(new.strip() + "".join(" " + p for p in parens) + (sep + comment if sep else ""))
    return out


def find_cross_in_head_image(img, mm_per_px: float, size: float = SIZE, max_off_mm: float = 8.0):
    """One burnt cross in a head-camera picture (RGB or gray, any size) by template matching.
    Returns (px_x, px_y, score) of the cross centre nearest to the image centre, or None.
    The picture's lines of a cross are about size mm long and a fraction of a mm wide."""
    import cv2
    g = img if getattr(img, "ndim", 3) == 2 else cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    g = g.astype(np.float32)
    dark = cv2.GaussianBlur(g, (0, 0), 20) - cv2.GaussianBlur(g, (0, 0), 1.5)     # >0: darker than around
    dark = np.clip(dark, 0, None)
    n = max(21, int(round(size / mm_per_px)) | 1)
    t = np.zeros((n, n), np.float32)
    w = max(3, int(round(0.45 / mm_per_px)))
    c = n // 2
    if n > min(g.shape):
        return None
    t[c - w // 2:c + w // 2 + 1, 2:n - 2] = 1.0
    t[2:n - 2, c - w // 2:c + w // 2 + 1] = 1.0
    t -= t.mean()
    res = cv2.matchTemplate(dark, t, cv2.TM_CCORR_NORMED)
    h, wd = g.shape
    ys, xs = np.mgrid[0:res.shape[0], 0:res.shape[1]]
    cx, cy = xs + n / 2.0, ys + n / 2.0
    near = (np.hypot(cx - wd / 2.0, cy - h / 2.0) * mm_per_px) <= max_off_mm
    if not near.any():
        return None
    r = np.where(near, res, -1.0)
    iy, ix = np.unravel_index(int(np.argmax(r)), r.shape)
    score = float(r[iy, ix])
    if score < 0.25:
        return None
    # Normalized correlation also picks up faint wood grain and single edges.
    # Require each arm to be darker than the material on BOTH sides. Exclude
    # the centre (a T also has one) and the tips, which are often frayed.
    patch = g[iy:iy + n, ix:ix + n]
    half = max(1, w // 2)
    flank = min(c - half, 2 * w)
    inner, outer = max(half + 1, round(.28 * c)), round(.78 * c)
    if inner >= outer or flank <= half:
        return None
    for direction in (patch, patch[::-1], patch.T, patch.T[::-1]):
        arm = direction[c + inner:c + outer + 1]

        def strip(x):
            return arm[:, x - half:x + half + 1].mean(axis=1)

        contrast = np.minimum(strip(c - flank), strip(c + flank)) - strip(c)
        if np.median(contrast) < 4.0:
            return None

    # refine to sub-pixel with a parabola on the 3x3 neighbourhood
    def sub(a, b, c_):
        d = a - 2 * b + c_
        # At the search boundary the best admissible pixel need not be a
        # local maximum. Never extrapolate the parabola outside this pixel.
        return 0.0 if d >= -1e-9 or b < max(a, c_) else 0.5 * (a - c_) / d
    dx = dy = 0.0
    if 0 < ix < res.shape[1] - 1 and 0 < iy < res.shape[0] - 1:
        dx = sub(res[iy, ix - 1], res[iy, ix], res[iy, ix + 1])
        dy = sub(res[iy - 1, ix], res[iy, ix], res[iy + 1, ix])
    return float(ix + dx + n / 2.0), float(iy + dy + n / 2.0), score
