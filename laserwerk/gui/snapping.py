"""Snapping (stage 7.5): object snap to nodes, segment midpoints, centres,
intersections and lines, guide lines, alignment helper lines (Alt) and the grid.
Pure geometry, no Qt, so it can be tested on its own."""
from __future__ import annotations

import math

KIND_LABELS = {"node": "Knoten", "mid": "Mitte", "center": "Mittelpunkt", "cross": "Schnittpunkt",
               "line": "Linie", "guide": "Hilfslinie", "grid": "Gitter", "align": "Ausrichtung"}


class SnapIndex:
    """Snap targets of the shapes (and guides) that are not being moved."""

    def __init__(self, shapes, guides=(), tol: float = 0.05):
        self.points: list[tuple[float, float, str]] = []
        self.segments: list[tuple[tuple, tuple]] = []
        for s in shapes:
            b = s.bounds()
            if not b:
                continue
            self.points.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, "center"))
            for pts, closed in s.polylines(tol):
                seq = list(pts) + ([pts[0]] if closed and pts else [])
                corner_pts = _nodes(s, pts)
                for p in corner_pts:
                    self.points.append((p[0], p[1], "node"))
                for a, c in zip(seq, seq[1:]):
                    self.segments.append((a, c))
                if len(corner_pts) <= 64:            # midpoints of straight sides
                    for a, c in zip(seq, seq[1:]):
                        if math.dist(a, c) > 1.0:
                            self.points.append(((a[0] + c[0]) / 2, (a[1] + c[1]) / 2, "mid"))
        self.guides = list(guides)

    # ------------------------------------------------------------------
    def snap(self, p, radius: float, objects: bool = True, grid: float = 0.0, align: bool = False,
             exclude_points=()):
        """Best snap of p within radius (mm). Returns (point, kind, helper lines).
        Order: point targets (node, mid, centre, intersection) > lines and guides >
        alignment (Alt) > grid."""
        x, y = p
        helpers = []
        if objects:
            best = None
            for px, py, kind in self.points:
                d = math.hypot(px - x, py - y)
                if d <= radius and (best is None or d < best[0] - 1e-9 or
                                    (abs(d - best[0]) < 1e-9 and _rank(kind) < _rank(best[2]))):
                    best = (d, (px, py), kind)
            near = [sg for sg in self.segments if _seg_dist(p, *sg)[0] <= radius]
            if len(near) >= 2:
                for i in range(len(near)):
                    for j in range(i + 1, min(len(near), i + 40)):
                        q = _intersect(*near[i], *near[j])
                        if q is not None:
                            d = math.hypot(q[0] - x, q[1] - y)
                            if d <= radius and (best is None or d < best[0] - 1e-9):
                                best = (d, q, "cross")
            if best:
                return best[1], best[2], helpers
            line = None
            for sg in near:
                d, q = _seg_dist(p, *sg)
                if line is None or d < line[0]:
                    line = (d, q)
            gbest = None
            for kind, v in self.guides:
                d = abs((y if kind == "h" else x) - v)
                if d <= radius and (gbest is None or d < gbest[0]):
                    gbest = (d, (x, v) if kind == "h" else (v, y))
            if line and (not gbest or line[0] <= gbest[0]):
                return line[1], "line", helpers
            if gbest:
                return gbest[1], "guide", helpers
        if align:
            ax = ay = None
            for px, py, kind in self.points:
                if abs(px - x) <= radius and (ax is None or abs(px - x) < abs(ax[0] - x)):
                    ax = (px, py)
                if abs(py - y) <= radius and (ay is None or abs(py - y) < abs(ay[1] - y)):
                    ay = (px, py)
            if ax or ay:
                nx = ax[0] if ax else x
                ny = ay[1] if ay else y
                if ax:
                    helpers.append(((nx, ax[1]), (nx, ny)))
                if ay:
                    helpers.append(((ay[0], ny), (nx, ny)))
                return (nx, ny), "align", helpers
        if grid > 0:
            return (round(x / grid) * grid, round(y / grid) * grid), "grid", helpers
        return (x, y), None, helpers


def _rank(kind):
    return {"node": 0, "cross": 1, "mid": 2, "center": 3}.get(kind, 9)


def _nodes(shape, pts):
    """Corner points worth snapping to: the vertices of straight shapes, and for
    curves the subpath nodes (not every flattening point)."""
    subs = shape.local_subpaths()
    if subs and any(sg[0] == "C" for sp in subs if "segs" in sp for sg in sp["segs"]):
        out = []
        a, b, c, d, e, f = shape.xform
        for sp in subs:
            if "segs" not in sp:
                continue
            for q in [sp["start"]] + [sg[-2:] for sg in sp["segs"]]:
                out.append((a * q[0] + c * q[1] + e, b * q[0] + d * q[1] + f))
        return out
    return list(pts)


def _seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 < 1e-18 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    q = (ax + t * dx, ay + t * dy)
    return math.hypot(p[0] - q[0], p[1] - q[1]), q


def _intersect(a, b, c, d):
    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    den = r[0] * s[1] - r[1] * s[0]
    if abs(den) < 1e-12:
        return None
    t = ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / den
    u = ((c[0] - a[0]) * r[1] - (c[1] - a[1]) * r[0]) / den
    if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9 and 1e-6 < t < 1 - 1e-6:
        return a[0] + t * r[0], a[1] + t * r[1]
    if -1e-9 <= t <= 1 + 1e-9 and 1e-6 < u < 1 - 1e-6:
        return a[0] + t * r[0], a[1] + t * r[1]
    return None


def constrain_45(dx: float, dy: float):
    """Shift while moving: keep to 0, 45 or 90 degrees."""
    ang = math.atan2(dy, dx)
    step = math.pi / 4
    a = round(ang / step) * step
    L = math.hypot(dx, dy)
    proj = dx * math.cos(a) + dy * math.sin(a)
    return proj * math.cos(a) if L else 0.0, proj * math.sin(a) if L else 0.0
