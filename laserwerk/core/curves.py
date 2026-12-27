"""Real curves in the document model.

A path shape holds subpaths. A subpath is either the old flattened form
``{"pts": [[x, y], ...], "closed": bool}`` or the curve form

    {"start": [x, y], "segs": [["L", x, y], ["C", c1x, c1y, c2x, c2y, x, y], ...], "closed": bool}

Line ("L") and cubic Bézier ("C") segments are enough for everything the
importers meet: quadratic curves and elliptical arcs are converted exactly
(quadratic) or to within 2.7e-4 of the radius (arcs, max 90° per cubic).
Flattening to polylines happens only where polylines are needed (G-code,
offsets, hit testing)."""
from __future__ import annotations

import math

Point = tuple[float, float]


# ------------------------------------------------------------------ flatten
def bezier_points(p0, c0, c1, p1, tol: float = 0.05) -> list[Point]:
    """Points along a cubic Bézier after p0 (p0 itself excluded)."""
    # Wang's formula: n segments keep the chord error below tol
    lx = max(abs(p0[0] - 2 * c0[0] + c1[0]), abs(c0[0] - 2 * c1[0] + p1[0]))
    ly = max(abs(p0[1] - 2 * c0[1] + c1[1]), abs(c0[1] - 2 * c1[1] + p1[1]))
    n = int(math.ceil(math.sqrt(0.75 * math.hypot(lx, ly) / max(tol, 1e-6))))
    n = max(2, min(400, n))
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * c0[0] + 3 * u * t * t * c1[0] + t ** 3 * p1[0],
                    u ** 3 * p0[1] + 3 * u * u * t * c0[1] + 3 * u * t * t * c1[1] + t ** 3 * p1[1]))
    return out


def has_curves(sp: dict) -> bool:
    return "segs" in sp


def flatten(sp: dict, tol: float = 0.05) -> tuple[list[Point], bool]:
    """Polyline of one subpath (either form)."""
    closed = bool(sp.get("closed"))
    if "segs" not in sp:
        return [tuple(p) for p in sp["pts"]], closed
    cur = tuple(sp["start"])
    pts = [cur]
    for s in sp["segs"]:
        if s[0] == "L":
            cur = (s[1], s[2])
            pts.append(cur)
        else:
            p1 = (s[5], s[6])
            pts.extend(bezier_points(cur, (s[1], s[2]), (s[3], s[4]), p1, tol))
            cur = p1
    if closed and len(pts) > 1 and math.dist(pts[0], pts[-1]) < 1e-9:
        pts.pop()
    return pts, closed


def from_points(pts, closed: bool) -> dict:
    """Curve form of a polyline (all line segments)."""
    pts = [tuple(map(float, p)) for p in pts]
    segs = [["L", x, y] for x, y in pts[1:]]
    if closed and len(pts) > 1:
        segs.append(["L", pts[0][0], pts[0][1]])
    return {"start": list(pts[0]), "segs": segs, "closed": closed}


def to_curves(sp: dict) -> dict:
    return sp if "segs" in sp else from_points(sp["pts"], bool(sp.get("closed")))


def nodes(sp: dict) -> list[Point]:
    """End points of all segments (the nodes a user would see)."""
    sp = to_curves(sp)
    return [tuple(sp["start"])] + [(s[-2], s[-1]) for s in sp["segs"]]


def transform(sp: dict, xf) -> dict:
    """Apply an affine (a b c d e f) to a subpath; exact for Béziers."""
    a, b, c, d, e, f = xf
    T = lambda x, y: [a * x + c * y + e, b * x + d * y + f]
    if "segs" not in sp:
        return {"pts": [T(*p) for p in sp["pts"]], "closed": sp.get("closed", False)}
    segs = []
    for s in sp["segs"]:
        if s[0] == "L":
            segs.append(["L", *T(s[1], s[2])])
        else:
            segs.append(["C", *T(s[1], s[2]), *T(s[3], s[4]), *T(s[5], s[6])])
    out = {"start": T(*sp["start"]), "segs": segs, "closed": sp.get("closed", False)}
    if sp.get("sharp"):
        out["sharp"] = list(sp["sharp"])       # corner nodes stay corners
    return out


def reverse(sp: dict) -> dict:
    sp = to_curves(sp)
    pts = nodes(sp)
    segs = []
    for i in range(len(sp["segs"]) - 1, -1, -1):
        s, p_from = sp["segs"][i], pts[i]
        if s[0] == "L":
            segs.append(["L", p_from[0], p_from[1]])
        else:
            segs.append(["C", s[3], s[4], s[1], s[2], p_from[0], p_from[1]])
    return {"start": list(pts[-1]), "segs": segs, "closed": sp.get("closed", False)}


# ------------------------------------------------------------- converters
def quad_to_cubic(p0, q, p1):
    return ("C", p0[0] + 2 / 3 * (q[0] - p0[0]), p0[1] + 2 / 3 * (q[1] - p0[1]),
            p1[0] + 2 / 3 * (q[0] - p1[0]), p1[1] + 2 / 3 * (q[1] - p1[1]), p1[0], p1[1])


def arc_cubics(cx, cy, rx, ry, phi, t1, dt, max_step=math.pi / 2) -> list[list]:
    ""
    n = max(1, int(math.ceil(abs(dt) / max_step - 1e-9)))
    step = dt / n
    k = 4 / 3 * math.tan(step / 4)
    cp, sp_ = math.cos(phi), math.sin(phi)

    def pt(t):
        x, y = rx * math.cos(t), ry * math.sin(t)
        return cx + cp * x - sp_ * y, cy + sp_ * x + cp * y

    def deriv(t):
        x, y = -rx * math.sin(t), ry * math.cos(t)
        return cp * x - sp_ * y, sp_ * x + cp * y

    out = []
    t = t1
    for _ in range(n):
        a, b = t, t + step
        pa, pb, da, db = pt(a), pt(b), deriv(a), deriv(b)
        out.append(["C", pa[0] + k * da[0], pa[1] + k * da[1], pb[0] - k * db[0], pb[1] - k * db[1], pb[0], pb[1]])
        t = b
    return out


def svg_arc_cubics(p0, rx, ry, phi_deg, large, sweep, p1) -> list[list]:
    """SVG endpoint arc → cubic segments (SVG 1.1 implementation notes F.6)."""
    if math.dist(p0, p1) < 1e-12:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-12 or ry < 1e-12:
        return [["L", p1[0], p1[1]]]
    phi = math.radians(phi_deg)
    cp, sp_ = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1, y1 = cp * dx + sp_ * dy, -sp_ * dx + cp * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cx1, cy1 = co * rx * y1 / ry, -co * ry * x1 / rx
    cx = cp * cx1 - sp_ * cy1 + (p0[0] + p1[0]) / 2
    cy = sp_ * cx1 + cp * cy1 + (p0[1] + p1[1]) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    segs = arc_cubics(cx, cy, rx, ry, phi, t1, dt)
    if segs:   # land exactly on the end point
        segs[-1][5], segs[-1][6] = p1[0], p1[1]
    return segs


def ellipse_subpath(rx: float, ry: float, cx: float = 0.0, cy: float = 0.0, max_step=math.pi / 2) -> dict:
    segs = arc_cubics(cx, cy, rx, ry, 0.0, 0.0, 2 * math.pi, max_step)
    segs[-1][5], segs[-1][6] = cx + rx, cy
    return {"start": [cx + rx, cy], "segs": segs, "closed": True}


def rect_subpath(w: float, h: float, cr: float = 0.0) -> dict:
    x0, y0, x1, y1 = -w / 2, -h / 2, w / 2, h / 2
    if cr < 0:                                   # negative radius: the corners are bitten out (concave)
        r = min(-cr, w / 2, h / 2)
        q = r * 4 / 3 * math.tan(math.pi / 8)
        segs = [["L", x1 - r, y0], ["C", x1 - r, y0 + q, x1 - q, y0 + r, x1, y0 + r],
                ["L", x1, y1 - r], ["C", x1 - q, y1 - r, x1 - r, y1 - q, x1 - r, y1],
                ["L", x0 + r, y1], ["C", x0 + r, y1 - q, x0 + q, y1 - r, x0, y1 - r],
                ["L", x0, y0 + r], ["C", x0 + q, y0 + r, x0 + r, y0 + q, x0 + r, y0]]
        return {"start": [x0 + r, y0], "segs": segs, "closed": True}
    r = max(0.0, min(cr, w / 2, h / 2))
    if r <= 0:
        return from_points([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], True)
    k = r * (1 - 4 / 3 * math.tan(math.pi / 8))   # distance of the control point from the corner
    segs = [["L", x1 - r, y0], ["C", x1 - k, y0, x1, y0 + k, x1, y0 + r],
            ["L", x1, y1 - r], ["C", x1, y1 - k, x1 - k, y1, x1 - r, y1],
            ["L", x0 + r, y1], ["C", x0 + k, y1, x0, y1 - k, x0, y1 - r],
            ["L", x0, y0 + r], ["C", x0, y0 + k, x0 + k, y0, x0 + r, y0]]
    return {"start": [x0 + r, y0], "segs": segs, "closed": True}


# ------------------------------------------------------------------ bounds
def _cubic_extrema(a, b, c, d) -> list[float]:
    """Parameters t in (0, 1) where one coordinate of a cubic Bézier has a
    turning point (derivative zero)."""
    A = -a + 3 * b - 3 * c + d
    B = 2 * (a - 2 * b + c)
    C = b - a
    ts = []
    if abs(A) < 1e-14:
        if abs(B) > 1e-14:
            ts.append(-C / B)
    else:
        disc = B * B - 4 * A * C
        if disc >= 0:
            r = math.sqrt(disc)
            ts += [(-B + r) / (2 * A), (-B - r) / (2 * A)]
    return [t for t in ts if 0 < t < 1]


def subpath_bounds(sp: dict, xf=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)):
    """Exact bounding box (min x, min y, max x, max y) of a subpath after the
    affine xf, from the curve extremes, not from a flattened polygon."""
    sp = transform(sp, xf)
    if "segs" not in sp:
        pts = sp["pts"]
        if not pts:
            return None
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)
    cur = tuple(sp["start"])
    xs, ys = [cur[0]], [cur[1]]
    for s in sp["segs"]:
        if s[0] == "L":
            cur = (s[1], s[2])
        else:
            c0, c1, p1 = (s[1], s[2]), (s[3], s[4]), (s[5], s[6])
            for i, coords in ((0, xs), (1, ys)):
                for t in _cubic_extrema(cur[i], c0[i], c1[i], p1[i]):
                    u = 1 - t
                    coords.append(u ** 3 * cur[i] + 3 * u * u * t * c0[i] + 3 * u * t * t * c1[i] + t ** 3 * p1[i])
            cur = p1
        xs.append(cur[0])
        ys.append(cur[1])
    return min(xs), min(ys), max(xs), max(ys)
