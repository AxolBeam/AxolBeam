"""Geometry tools of Etappe 8 (Bearbeiten II), all on world-coordinate
subpaths in curve form ({"start", "segs": [["L", x, y] | ["C", ...]], "closed"}).

* boolean(): union / subtract / intersect / xor / weld through Clipper2 (pyclipr).
  Every flattened point carries its source (segment and curve parameter) in Z,
  so the result gets its curves back: untouched Bézier stretches stay Béziers,
  cut ones become the exact sub-curve.
* offset(): Offset Shapes (outward / inward / both, round / bevel / corner).
* path tools: break apart, auto-join, close, close with tolerance, reverse,
  optimize (lines and curves fitted), trim, cut shapes, fillet / unfillet,
  rubber band outline, tangent circles, resize slots, warp, deform.
"""
from __future__ import annotations

import math

import numpy as np

from .curves import flatten, nodes, reverse, to_curves, transform

SCALE = 1e4             # Clipper integer grid: 0.1 µm
TOL = 0.02              # flattening tolerance for the booleans (mm)


# ================================================================ Bézier basics
def _p(seg, p0, t):
    """Point on a segment (from p0) at parameter t."""
    if seg[0] == "L":
        return (p0[0] + (seg[1] - p0[0]) * t, p0[1] + (seg[2] - p0[1]) * t)
    x0, y0 = p0
    x1, y1, x2, y2, x3, y3 = seg[1:]
    u = 1 - t
    a, b, c, d = u ** 3, 3 * u * u * t, 3 * u * t * t, t ** 3
    return (a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3)


def split_cubic(p0, seg, t0, t1):
    """Control points (q0, q1, q2, q3) of the part t0..t1 of a cubic (t0 < t1)."""
    P = [np.array(p0, float), np.array(seg[1:3], float), np.array(seg[3:5], float), np.array(seg[5:7], float)]

    def cut(P, t):        # de Casteljau: (left, right)
        a = [P[i] + (P[i + 1] - P[i]) * t for i in range(3)]
        b = [a[i] + (a[i + 1] - a[i]) * t for i in range(2)]
        c = b[0] + (b[1] - b[0]) * t
        return [P[0], a[0], b[0], c], [c, b[1], a[2], P[3]]

    if t1 < 1 - 1e-12:
        P, _ = cut(P, t1)
        t0 = t0 / t1 if t1 > 1e-12 else 0.0
    if t0 > 1e-12:
        _, P = cut(P, t0)
    return [tuple(map(float, q)) for q in P]


def _seg_samples(p0, seg, tol):
    """(points, params) along one segment, start included, end excluded."""
    if seg[0] == "L":
        return [tuple(p0)], [0.0]
    x0, y0 = p0
    x1, y1, x2, y2, x3, y3 = seg[1:]
    est = math.dist((x0, y0), (x1, y1)) + math.dist((x1, y1), (x2, y2)) + math.dist((x2, y2), (x3, y3))
    n = max(4, min(400, int(math.ceil(math.sqrt(max(est, 1e-9) / (8 * tol)) * 3))))
    ts = [i / n for i in range(n)]
    return [_p(seg, p0, t) for t in ts], ts


def _flat_tagged(subs, base_id, table, tol):
    """Flatten subpaths; each point gets Z = id into table (subpath, segment, t)."""
    out = []
    for si, sp in enumerate(subs):
        sp = to_curves(sp)
        pts, cur = [], tuple(sp["start"])
        for k, seg in enumerate(sp["segs"]):
            ps, ts = _seg_samples(cur, seg, tol)
            for p, t in zip(ps, ts):
                table.append((base_id + si, k, t))
                pts.append((p[0], p[1], float(len(table))))
            cur = (seg[-2], seg[-1])
        if not sp.get("closed"):
            table.append((base_id + si, len(sp["segs"]) - 1, 1.0))
            pts.append((cur[0], cur[1], float(len(table))))
        elif pts and math.dist(pts[-1][:2], pts[0][:2]) < 1e-9:
            pts.pop()
        if len(pts) >= 2:
            out.append(np.array(pts, float))
    return out


class _Source:
    """All input segments, to look up where a result point came from."""

    def __init__(self, all_subs):
        self.subs = [to_curves(s) for s in all_subs]
        self.starts = []
        self.samples = {}
        for sp in self.subs:
            st, cur = [], tuple(sp["start"])
            for seg in sp["segs"]:
                st.append(cur)
                cur = (seg[-2], seg[-1])
            self.starts.append(st)

    def seg(self, si, k):
        return self.starts[si][k], self.subs[si]["segs"][k]

    def poly(self, si, k):
        key = (si, k)
        if key not in self.samples:
            p0, seg = self.seg(si, k)
            if seg[0] == "L":
                pts, ts = [p0, (seg[1], seg[2])], [0.0, 1.0]
            else:
                ts = [i / 64 for i in range(65)]
                pts = [_p(seg, p0, t) for t in ts]
            self.samples[key] = (np.array(pts, float), np.array(ts, float))
        return self.samples[key]

    def project(self, si, k, q):
        """(distance, t) of point q to segment k of subpath si."""
        pts, ts = self.poly(si, k)
        a, b = pts[:-1], pts[1:]
        ab = b - a
        L2 = (ab ** 2).sum(1)
        u = np.clip(((q - a) * ab).sum(1) / np.where(L2 > 0, L2, 1), 0, 1)
        proj = a + ab * u[:, None]
        d = np.sqrt(((proj - q) ** 2).sum(1))
        i = int(np.argmin(d))
        t = ts[i] + (ts[i + 1] - ts[i]) * u[i]
        p0, seg = self.seg(si, k)
        if seg[0] == "C":           # refine t on the true curve
            for _ in range(3):
                best = None
                for dt in (-0.004, -0.001, 0.0, 0.001, 0.004):
                    tt = min(1.0, max(0.0, t + dt))
                    dd = math.dist(_p(seg, p0, tt), q)
                    if best is None or dd < best[0]:
                        best = (dd, tt)
                t = best[1]
        return float(d[i]), float(t)

    def n_segs(self, si):
        return len(self.subs[si]["segs"])


def _rebuild(path, zs, src: _Source, table, closed: bool, tol: float):
    """Result polyline with Z tags -> subpath in curve form."""
    P = np.asarray(path, float)
    n = len(P)
    if n < 2:
        return None
    m = n if closed else n - 1
    # edge i: P[i] -> P[i+1]; find its source segment
    edges = []
    for i in range(m):
        a, b = P[i], P[(i + 1) % n]
        mid = (a + b) / 2
        cands = []
        for z in (zs[i], zs[(i + 1) % n]):
            zi = int(round(z)) - 1
            if 0 <= zi < len(table):
                si, k, _ = table[zi]
                ns = src.n_segs(si)
                for kk in (k, k - 1, k + 1):
                    if src.subs[si].get("closed"):
                        kk %= ns
                    if 0 <= kk < ns and (si, kk) not in cands:
                        cands.append((si, kk))
        found = None
        for si, k in cands:
            da, ta = src.project(si, k, a)
            db, tb = src.project(si, k, b)
            dm, _ = src.project(si, k, mid)
            if max(da, db, dm) <= tol * 1.5:
                found = (si, k, ta, tb)
                break
        edges.append((a, b, found))
    # merge runs on the same source segment
    pieces = []
    for a, b, f in edges:
        if pieces and f is not None and pieces[-1][2] is not None:
            pa, pb, pf = pieces[-1]
            if pf[0] == f[0] and pf[1] == f[1] and abs(pf[3] - f[2]) < 1e-3 and \
                    (pf[3] - pf[2]) * (f[3] - f[2]) >= 0:
                pieces[-1] = (pa, b, (pf[0], pf[1], pf[2], f[3]))
                continue
        pieces.append((a, b, f))
    if closed and len(pieces) > 1:          # the first and last piece may be one stretch
        a0, b0, f0 = pieces[0]
        al, bl, fl = pieces[-1]
        if f0 is not None and fl is not None and f0[0] == fl[0] and f0[1] == fl[1] and \
                abs(fl[3] - f0[2]) < 1e-3 and (fl[3] - fl[2]) * (f0[3] - f0[2]) >= 0:
            pieces[0] = (al, b0, (f0[0], f0[1], fl[2], f0[3]))
            pieces.pop()
    segs = []
    for a, b, f in pieces:
        if f is None:
            segs.append(["L", float(b[0]), float(b[1])])
            continue
        si, k, ta, tb = f
        p0, seg = src.seg(si, k)
        if seg[0] == "L" or abs(tb - ta) < 1e-6:
            segs.append(["L", float(b[0]), float(b[1])])
            continue
        lo, hi = min(ta, tb), max(ta, tb)
        q = split_cubic(p0, seg, lo, hi)
        if ta > tb:
            q = q[::-1]
        segs.append(["C", q[1][0], q[1][1], q[2][0], q[2][1], float(b[0]), float(b[1])])
    start = pieces[0][0]
    # snap the end points of whole segments to the exact source nodes
    sp = {"start": [float(start[0]), float(start[1])], "segs": segs, "closed": closed}
    if closed and segs:
        sp["segs"][-1][-2], sp["segs"][-1][-1] = sp["start"][0], sp["start"][1]
    return sp


# ================================================================ booleans
OPS = {"union": "Union", "subtract": "Difference", "intersect": "Intersection", "xor": "Xor"}


def boolean(op: str, a_subs: list[dict], b_subs: list[dict], tol: float = TOL) -> list[dict]:
    """Closed shapes A op B (even-odd inside each). Weld = union of everything in A."""
    import pyclipr
    table: list = []
    A = _flat_tagged(a_subs, 0, table, tol)
    B = _flat_tagged(b_subs, len(a_subs), table, tol)
    src = _Source(list(a_subs) + list(b_subs))
    c = pyclipr.Clipper()
    c.scaleFactor = SCALE
    if A:
        c.addPaths(A, pyclipr.Subject, False)
    if B:
        c.addPaths(B, pyclipr.Clip, False)
    paths, zs = c.execute(getattr(pyclipr, OPS[op]), pyclipr.FillRule.EvenOdd, returnZ=True)
    out = []
    for p, z in zip(paths, zs):
        sp = _rebuild(p, z, src, table, True, tol)
        if sp is not None and abs(area(sp)) > 1e-6:
            out.append(sp)
    return out


def weld(groups: list[list[dict]], tol: float = TOL) -> list[dict]:
    """Weld: union of any number of shapes (each shape even-odd on its own)."""
    if not groups:
        return []
    acc = groups[0]
    for g in groups[1:]:
        acc = boolean("union", acc, g, tol)
    if len(groups) == 1:
        acc = boolean("union", acc, [], tol)
    return acc


SAME = 0.01                 # mm: closer than this everywhere is the same line


def _length(sp: dict) -> float:
    pts, _ = flatten(sp, 0.005)
    return sum(math.dist(p, q) for p, q in zip(pts, pts[1:] + pts[:1]))


def _congruent(a: list[dict], b: list[dict]) -> bool:
    """The same outlines: no point of the one is SAME or more away from the lines of the other."""
    la, lb = ([np.asarray(flatten(sp, 0.002)[0], float) for sp in x] for x in (a, b))
    if len(la) != len(lb) or not la:
        return False
    pa, pb = np.vstack(la), np.vstack(lb)
    if max(abs(pa.min(0) - pb.min(0)).max(), abs(pa.max(0) - pb.max(0)).max()) >= SAME:
        return False

    def near(pts, loops):
        p0 = np.vstack(loops)
        d = np.vstack([np.roll(q, -1, 0) for q in loops]) - p0
        dd = np.maximum((d * d).sum(1), 1e-18)
        for some in np.array_split(pts, len(pts) // 1000 + 1):
            v = some[:, None] - p0[None]
            k = np.clip((v * d).sum(2) / dd, 0, 1)
            if (np.hypot(*np.moveaxis(v - k[..., None] * d, 2, 0)).min(1) >= SAME).any():
                return False
        return True
    return near(pa, lb) and near(pb, la)


def group_region(members: list[list[dict]], tol: float = TOL) -> list[dict]:
    """A group as one shape: members that overlap are joined, one that lies wholly in the area of the others is a hole
    (a ring drawn as two circles). A member that is there twice counts once."""
    if len(members) == 1:
        return members[0]

    def size(subs):
        return abs(sum(area(sp) for sp in subs))
    clean = sorted((boolean("union", m, [], tol) for m in members), key=size, reverse=True)
    acc: list[dict] = []
    done: list[list[dict]] = []
    for g in clean:
        if any(_congruent(d, g) for d in done):
            continue
        done.append(g)
        # wholly inside: what sticks out is nowhere wider than SAME / 2 (a strip is as wide as 2 * area / length)
        inside = bool(acc) and all(abs(area(sp)) <= SAME / 4 * _length(sp) for sp in boolean("subtract", g, acc, tol))
        acc = boolean("subtract" if inside else "union", acc, g, tol) if acc else g
    return acc


def clip_open(open_subs: list[dict], cutter: list[dict], inside: bool, tol: float = TOL) -> list[dict]:
    """Parts of open paths inside (or outside) a closed cutter, curves kept."""
    import pyclipr
    table: list = []
    O = _flat_tagged(open_subs, 0, table, tol)
    C = _flat_tagged(cutter, len(open_subs), table, tol)
    src = _Source(list(open_subs) + list(cutter))
    c = pyclipr.Clipper()
    c.scaleFactor = SCALE
    c.addPaths(O, pyclipr.Subject, True)
    c.addPaths(C, pyclipr.Clip, False)
    res = c.execute(pyclipr.Intersection if inside else pyclipr.Difference, pyclipr.FillRule.EvenOdd,
                    returnOpenPaths=True, returnZ=True)
    # (closed, open, closedZ, openZ) in pyclipr's tuple order
    open_paths, open_z = res[1], res[3]
    out = []
    for p, z in zip(open_paths, open_z):
        sp = _rebuild(p, z, src, table, False, tol)
        if sp is not None and length(sp) > 1e-4:
            out.append(sp)
    return out


# ================================================================ measures
def area(sp: dict) -> float:
    pts, _ = flatten(sp, 0.005)
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return s / 2


def length(sp: dict) -> float:
    pts, closed = flatten(sp, 0.005)
    s = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    if closed and len(pts) > 1:
        s += math.dist(pts[-1], pts[0])
    return s


def nesting_depths(subs: list[dict]) -> list[int]:
    polys = [flatten(s, 0.05)[0] for s in subs]

    def inside(p, poly):
        x, y = p
        c = False
        for i in range(len(poly)):
            x1, y1 = poly[i]
            x2, y2 = poly[i - 1]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                c = not c
        return c

    return [sum(1 for j, q in enumerate(polys) if j != i and subs[j].get("closed") and inside(polys[i][0], q))
            for i in range(len(polys))]


# ================================================================ offset
JOINS = {"round": "Round", "bevel": "Square", "corner": "Miter"}


def offset(subs: list[dict], distance: float, direction: str = "outward", corner: str = "round",
           outer_only: bool = False, tol: float = 0.01) -> list[dict]:
    """Offset Shapes. direction outward / inward / both; inward needs closed shapes.
    Returns [] when nothing is left (inward too far)."""
    import pyclipr
    work = list(subs)
    if outer_only:
        d = nesting_depths(work)
        work = [s for s, k in zip(work, d) if k == 0]
    # one shape, even-odd: outlines counter-clockwise, holes clockwise (Clipper needs that)
    depth = nesting_depths(work)
    closed = []
    for s_, k in zip(work, depth):
        if not s_.get("closed"):
            continue
        P = np.array(flatten(s_, tol / 2)[0], float)
        a = 0.5 * float(np.sum(P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1]))
        if (a > 0) != (k % 2 == 0):
            P = P[::-1]
        closed.append(P)
    opened = [np.array(flatten(s, tol / 2)[0], float) for s in work if not s.get("closed")]
    jt = getattr(pyclipr.JoinType, JOINS[corner])
    dirs = {"outward": [1], "inward": [-1], "both": [1, -1]}[direction]
    out = []
    for sign in dirs:
        o = pyclipr.ClipperOffset()
        o.scaleFactor = SCALE
        o.arcTolerance = tol * 0.25 * SCALE       # in Clipper's integer units
        o.miterLimit = 1000.0
        if closed:
            o.addPaths(closed, jt, pyclipr.EndType.Polygon)
        if opened and sign > 0:
            et = pyclipr.EndType.Round if corner == "round" else pyclipr.EndType.Butt
            o.addPaths(opened, jt, et)
        if not closed and not (opened and sign > 0):
            continue
        res = o.execute(float(distance) * sign) if distance else o.execute(0.0)
        for p in res:
            if len(p) >= 3:
                poly = polyline_to_subpath([tuple(map(float, q[:2])) for q in p], True)
                out.append(_safe_simplify(poly, max(tol, 0.01)))   # arcs back to Bézier curves, few nodes
    return out


def polyline_to_subpath(pts, closed: bool) -> dict:
    from .curves import from_points
    return from_points(pts, closed)


# ================================================================ path tools
def break_apart(sp: dict) -> list[dict]:
    """Every line and curve on its own (a rectangle becomes four lines)."""
    sp = to_curves(sp)
    out, cur = [], tuple(sp["start"])
    for seg in sp["segs"]:
        out.append({"start": list(cur), "segs": [list(seg)], "closed": False})
        cur = (seg[-2], seg[-1])
    return out


def _ends(sp):
    ns = nodes(sp)
    return ns[0], ns[-1]


def auto_join(subs: list[dict], tol: float = 0.05) -> list[dict]:
    """Join open paths whose end points lie within tol; closes paths that meet themselves."""
    pool = [to_curves(s) for s in subs]
    closed = [s for s in pool if s.get("closed")]
    opn = [dict(s, segs=[list(x) for x in s["segs"]]) for s in pool if not s.get("closed")]
    changed = True
    while changed:
        changed = False
        for i in range(len(opn)):
            a = opn[i]
            a0, a1 = _ends(a)
            for j in range(len(opn)):
                if i == j:
                    continue
                b = opn[j]
                b0, b1 = _ends(b)
                if math.dist(a1, b0) <= tol:
                    nb = b
                elif math.dist(a1, b1) <= tol:
                    nb = reverse(b)
                elif math.dist(a0, b1) <= tol:
                    a, nb = b, a
                elif math.dist(a0, b0) <= tol:
                    a, nb = reverse(a), b
                else:
                    continue
                segs = [list(x) for x in a["segs"]] + [list(x) for x in nb["segs"]]
                opn[i] = {"start": list(a["start"]), "segs": segs, "closed": False}
                opn.pop(j)
                changed = True
                break
            if changed:
                break
    out = list(closed)
    for s in opn:
        s0, s1 = _ends(s)
        if len(s["segs"]) > 1 and math.dist(s0, s1) <= tol:
            s = dict(s, closed=True)
            s["segs"][-1][-2], s["segs"][-1][-1] = s["start"][0], s["start"][1]
        out.append(s)
    return out


def close_path(sp: dict, tol: float = 0.5, move_ends: bool = False) -> dict | None:
    """Close an open path whose ends are within tol: by a new line, or by moving the
    end onto the start. None when the gap is larger."""
    sp = to_curves(sp)
    if sp.get("closed"):
        return sp
    s0, s1 = _ends(sp)
    if math.dist(s0, s1) > tol:
        return None
    segs = [list(x) for x in sp["segs"]]
    if move_ends or math.dist(s0, s1) < 1e-9:
        segs[-1][-2], segs[-1][-1] = s0[0], s0[1]
    else:
        segs.append(["L", s0[0], s0[1]])
    return {"start": list(s0), "segs": segs, "closed": True}


def simplify(sp: dict, tol: float = 0.05, fit_curves: bool = True, smooth: float = 0.0) -> dict:
    """Optimize Selected Shapes: fewer nodes. Near-straight stretches become lines,
    bent stretches become fitted cubic Béziers (error at most tol)."""
    pts, closed = flatten(sp, min(tol / 4, 0.01))
    if smooth > 0 and len(pts) > 4:
        pts = _smooth(pts, closed, smooth)
    if closed:
        pts = pts + [pts[0]]
    keep = _dp(pts, tol)
    # corners: sharp turns (> 35°) split the fitting runs
    corners = {0, len(pts) - 1}
    for i in range(1, len(pts) - 1):
        a, b, c = np.array(pts[i - 1]), np.array(pts[i]), np.array(pts[i + 1])
        u, v = b - a, c - b
        nu, nv = np.linalg.norm(u), np.linalg.norm(v)
        if nu > 1e-9 and nv > 1e-9 and np.dot(u, v) / (nu * nv) < math.cos(math.radians(35)):
            corners.add(i)
    segs = []
    if not fit_curves:
        for i in keep[1:]:
            segs.append(["L", float(pts[i][0]), float(pts[i][1])])
    else:
        breaks = sorted(set(keep) & corners | {0, len(pts) - 1})
        for s, e in zip(breaks, breaks[1:]):
            run = pts[s:e + 1]
            inner = [k for k in keep if s < k < e]
            if not inner:                                   # straight between the corners
                segs.append(["L", float(run[-1][0]), float(run[-1][1])])
                continue
            fitted = _fit(_densify(np.array(run, float), max(tol * 20, 0.25)), tol)
            # a fitted curve must stay near its run (long straights with a small bend can make
            # the fit swing far out): otherwise the run keeps its lines
            if _run_dev(run[0], fitted, np.array(run, float)) > max(2 * tol, 0.02):
                for k in inner + [e]:
                    segs.append(["L", float(pts[k][0]), float(pts[k][1])])
            else:
                segs.extend(fitted)
    start = pts[0]
    out = {"start": [float(start[0]), float(start[1])], "segs": segs, "closed": closed}
    if closed and segs:
        segs[-1][-2], segs[-1][-1] = out["start"]
    return out


def _run_dev(p0, segs, run: np.ndarray) -> float:
    """Largest distance of the fitted segments (sampled) from the run polyline."""
    pts, cur = [], np.array(p0, float)
    for sg in segs:
        if sg[0] == "C":
            c1, c2, e = np.array(sg[1:3], float), np.array(sg[3:5], float), np.array(sg[5:7], float)
            for t in np.linspace(0.0, 1.0, 17)[1:]:
                pts.append((1 - t) ** 3 * cur + 3 * t * (1 - t) ** 2 * c1 + 3 * t * t * (1 - t) * c2 + t ** 3 * e)
            cur = e
        else:
            cur = np.array(sg[-2:], float)
            pts.append(cur)
    return _max_dev(np.array(pts), run, False) if pts else 0.0


def _max_dev(A: np.ndarray, P: np.ndarray, closed: bool) -> float:
    """Largest distance from the points A to the polyline P."""
    if len(P) < 2 or not len(A):
        return 0.0
    Q = np.vstack([P, P[:1]]) if closed else P
    a, b = Q[:-1], Q[1:]
    ab = b - a
    L2 = np.maximum((ab ** 2).sum(1), 1e-18)
    worst = 0.0
    for i in range(0, len(A), 256):              # chunks keep the memory small
        X = A[i:i + 256][:, None, :]
        t = np.clip(((X - a) * ab).sum(2) / L2, 0.0, 1.0)
        d = np.sqrt((((a + t[..., None] * ab) - X) ** 2).sum(2)).min(1)
        worst = max(worst, float(d.max()))
    return worst


def _safe_simplify(poly: dict, tol: float) -> dict:
    """simplify(), but keep the polyline if the fit strays from it anywhere: the fitted
    curve must stay within a small band around the polyline both ways (no spikes at
    sharp notches, nothing cut off)."""
    from .curves import flatten
    try:
        sp = simplify(poly, tol)
        P = np.array(poly["pts"] if "pts" in poly else flatten(poly, tol / 4)[0], float)
        F = np.array(flatten(sp, tol / 4)[0], float)
        closed = bool(poly.get("closed"))
        band = max(3 * tol, 0.03)
        if _max_dev(F, P, closed) <= band and _max_dev(P, F, closed) <= band:
            return sp
    except Exception:
        pass
    return poly


def _densify(P: np.ndarray, step: float) -> np.ndarray:
    """Extra points on long straight pieces, so a fitted curve cannot swing out
    between two far-apart samples."""
    out = [P[0]]
    for a, b in zip(P[:-1], P[1:]):
        L = float(np.linalg.norm(b - a))
        k = int(L // step)
        for i in range(1, k + 1):
            out.append(a + (b - a) * (i / (k + 1)))
        out.append(b)
    return np.array(out)


def _smooth(pts, closed, amount):
    P = np.array(pts, float)
    k = max(1, int(amount))
    for _ in range(k):
        if closed:
            P = (np.roll(P, 1, 0) + 2 * P + np.roll(P, -1, 0)) / 4
        else:
            Q = P.copy()
            Q[1:-1] = (P[:-2] + 2 * P[1:-1] + P[2:]) / 4
            P = Q
    return [tuple(p) for p in P]


def _dp(pts, tol):
    """Douglas-Peucker: indices of the points kept."""
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    P = np.array(pts, float)
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        seg = P[b] - P[a]
        L = np.linalg.norm(seg)
        rel = P[a + 1:b] - P[a]
        d = np.abs(rel[:, 0] * seg[1] - rel[:, 1] * seg[0]) / L if L > 1e-12 else np.linalg.norm(rel, axis=1)
        i = int(np.argmax(d))
        if d[i] > tol:
            m = a + 1 + i
            keep.add(m)
            stack += [(a, m), (m, b)]
    return sorted(keep)


def _tangent(P, at_start: bool):
    """Unit tangent at an end of a run, from the points within a short distance."""
    Q = P if at_start else P[::-1]
    L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
    k = max(1, int(np.searchsorted(L, min(L[-1] * 0.08, L[-1]))))
    t = Q[min(k, len(Q) - 1)] - Q[0]
    return t / max(np.linalg.norm(t), 1e-12)


def _fit(P: np.ndarray, tol: float, depth: int = 0, t0=None, t1=None) -> list:
    """Cubic Bézier through a run of points (Schneider: least squares with end
    tangents, Newton reparameterisation); split at the worst point while the error
    is too big. Shared tangents at the splits keep the joins smooth."""
    n = len(P)
    if n < 3:
        return [["L", float(P[-1][0]), float(P[-1][1])]]
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    if d[-1] < 1e-9:
        return []
    u = d / d[-1]
    t0 = _tangent(P, True) if t0 is None else t0
    t1 = _tangent(P, False) if t1 is None else t1

    def solve(u):
        B0, B1, B2, B3 = (1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u ** 2 * (1 - u), u ** 3
        A1, A2 = np.outer(B1, t0), np.outer(B2, t1)
        M = np.array([[np.sum(A1 * A1), np.sum(A1 * A2)], [np.sum(A1 * A2), np.sum(A2 * A2)]])
        r = P - np.outer(B0 + B1, P[0]) - np.outer(B2 + B3, P[-1])
        try:
            a1, a2 = np.linalg.solve(M, np.array([np.sum(A1 * r), np.sum(A2 * r)]))
        except np.linalg.LinAlgError:
            a1 = a2 = d[-1] / 3
        if a1 <= d[-1] * 1e-3 or a2 <= d[-1] * 1e-3:
            a1 = a2 = d[-1] / 3
        return np.array([P[0], P[0] + a1 * t0, P[-1] + a2 * t1, P[-1]])

    def at(C, u):
        B = np.stack([(1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u ** 2 * (1 - u), u ** 3], 1)
        return B @ C

    C = solve(u)
    for _ in range(6):                       # Newton: move each u to the nearest curve point
        Q = at(C, u)
        D1 = 3 * np.stack([(1 - u) ** 2, 2 * u * (1 - u), u ** 2], 1) @ np.diff(C, axis=0)
        D2 = 6 * np.stack([1 - u, u], 1) @ np.diff(C, 2, axis=0)
        diff = Q - P
        num = np.sum(diff * D1, 1)
        den = np.sum(D1 * D1, 1) + np.sum(diff * D2, 1)
        u = np.clip(u - np.where(np.abs(den) > 1e-12, num / np.where(np.abs(den) > 1e-12, den, 1), 0), 0, 1)
        u[0], u[-1] = 0.0, 1.0
        C = solve(u)
    errs = np.linalg.norm(at(C, u) - P, axis=1)
    if errs.max() > tol and (n < 5 or depth > 14):
        # too few points to split further: straight pieces are exact, a bad curve is not
        return [["L", float(q[0]), float(q[1])] for q in P[1:]]
    if errs.max() <= tol:
        return [["C", float(C[1][0]), float(C[1][1]), float(C[2][0]), float(C[2][1]), float(P[-1][0]), float(P[-1][1])]]
    m = int(np.clip(np.argmax(errs), 2, n - 3))
    tm = P[m + 1] - P[m - 1]
    tm = tm / max(np.linalg.norm(tm), 1e-12)
    return _fit(P[:m + 1], tol, depth + 1, t0, -tm) + _fit(P[m:], tol, depth + 1, tm, t1)


def counts(subs: list[dict]) -> dict:
    """Points / Lines / Curves (footer of Optimize Shapes)."""
    p = l_ = c = 0
    for sp in subs:
        sp = to_curves(sp)
        p += len(sp["segs"]) + (0 if sp.get("closed") else 1)
        for s in sp["segs"]:
            if s[0] == "L":
                l_ += 1
            else:
                c += 1
    return {"points": p, "lines": l_, "curves": c}


# ---------------------------------------------------------------- trim
def _intersections_on(sp: dict, others: list[dict], tol: float = 0.01):
    """Parameters (as arc length along sp) where sp meets other paths or itself."""
    pts, closed = flatten(sp, tol)
    if closed:
        pts = pts + [pts[0]]
    P = np.array(pts, float)
    cum = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    hits = []
    segs_o = []
    for o in others:
        q, qc = flatten(o, tol)
        if qc:
            q = q + [q[0]]
        Q = np.array(q, float)
        segs_o.append(Q)
    for i in range(len(P) - 1):
        a, b = P[i], P[i + 1]
        r = b - a
        for Q in segs_o + [P]:
            c, dd = Q[:-1], Q[1:]
            s = dd - c
            den = r[0] * s[:, 1] - r[1] * s[:, 0]
            ok = np.abs(den) > 1e-12
            ac = c - a
            t = np.where(ok, (ac[:, 0] * s[:, 1] - ac[:, 1] * s[:, 0]) / np.where(ok, den, 1), -1)
            u = np.where(ok, (ac[:, 0] * r[1] - ac[:, 1] * r[0]) / np.where(ok, den, 1), -1)
            m = ok & (t >= -1e-9) & (t <= 1 + 1e-9) & (u >= -1e-9) & (u <= 1 + 1e-9)
            if Q is P:                       # self: skip the neighbouring pieces
                idx = np.arange(len(c))
                m &= np.abs(idx - i) > 1
                if closed:
                    m &= ~((i == 0) & (idx == len(c) - 1)) & ~((i == len(c) - 1) & (idx == 0))
            for tt in t[m]:
                hits.append(cum[i] + tt * np.linalg.norm(r))
    return sorted(set(round(h, 6) for h in hits)), P, cum


def _trim_plan(sp: dict, others: list[dict], click, tol: float = 0.01):
    """Arc-length ranges of a trim: (kept ranges, removed range), or None for no
    intersection at all (the whole shape goes). Closed paths may give ranges that
    wrap around the start (sub_by_length handles that)."""
    hits, P, cum = _intersections_on(sp, others, tol)
    total = cum[-1]
    # arc position of the click
    q = np.array(click, float)
    best = None
    for i in range(len(P) - 1):
        a, b = P[i], P[i + 1]
        ab = b - a
        L2 = float(ab @ ab)
        u = 0.0 if L2 == 0 else min(1.0, max(0.0, float((q - a) @ ab) / L2))
        d = np.linalg.norm(a + ab * u - q)
        if best is None or d < best[0]:
            best = (d, cum[i] + u * math.sqrt(L2))
    s = best[1]
    if not hits:
        return None
    closed = bool(sp.get("closed"))
    lo = max([h for h in hits if h < s], default=None)
    hi = min([h for h in hits if h > s], default=None)
    if closed:
        if lo is None:
            lo = hits[-1] - total
        if hi is None:
            hi = hits[0] + total
        keep = [(hi, lo + total)]
    else:
        lo = 0.0 if lo is None else lo
        hi = total if hi is None else hi
        keep = [(0.0, lo), (hi, total)]
    return keep, (lo, hi)


def trim(sp: dict, others: list[dict], click, tol: float = 0.01) -> list[dict] | None:
    """Trim Shapes: remove the stretch of sp between the two intersections around
    the point nearest to click. Returns the remaining pieces ([] if sp has no
    intersection: the whole shape goes). Curves outside the removed stretch stay."""
    plan = _trim_plan(sp, others, click, tol)
    if plan is None:
        return []
    return [sub_by_length(sp, a, b) for a, b in plan[0] if b - a > 1e-6]


def trim_removed(sp: dict, others: list[dict], click, tol: float = 0.01) -> dict | None:
    """The stretch trim() takes away (the whole path when nothing crosses it)."""
    plan = _trim_plan(sp, others, click, tol)
    if plan is None:
        return to_curves(sp)
    lo, hi = plan[1]
    if hi - lo <= 1e-6:
        return None
    return sub_by_length(sp, lo, hi)


def sub_by_length(sp: dict, s0: float, s1: float) -> dict:
    """Part of a path between two arc lengths (wraps on closed paths), curves kept."""
    sp = to_curves(sp)
    segs, starts, lens = [], [], []
    cur = tuple(sp["start"])
    for seg in sp["segs"]:
        starts.append(cur)
        lens.append(length({"start": list(cur), "segs": [seg], "closed": False}))
        cur = (seg[-2], seg[-1])
    total = sum(lens)
    closed = bool(sp.get("closed"))
    out_segs = []
    start_pt = None
    pos = s0
    remaining = s1 - s0
    k_cum = np.r_[0, np.cumsum(lens)]
    guard = 0
    while remaining > 1e-9 and guard < 4 * len(lens) + 4:
        guard += 1
        p = pos % total if closed else min(pos, total)
        k = int(np.searchsorted(k_cum, p, side="right") - 1)
        k = min(max(k, 0), len(lens) - 1)
        seg_s = p - k_cum[k]
        take = min(lens[k] - seg_s, remaining)
        if take <= 1e-12 and lens[k] > 0:
            pos += 1e-9
            continue
        p0, seg = starts[k], sp["segs"][k]
        ta = _t_at_len(p0, seg, seg_s, lens[k])
        tb = _t_at_len(p0, seg, seg_s + take, lens[k])
        a = _p(seg, p0, ta)
        b = _p(seg, p0, tb)
        if start_pt is None:
            start_pt = a
        if seg[0] == "L":
            out_segs.append(["L", b[0], b[1]])
        else:
            q = split_cubic(p0, seg, ta, tb)
            out_segs.append(["C", q[1][0], q[1][1], q[2][0], q[2][1], b[0], b[1]])
        pos += take
        remaining -= take
        if not closed and pos >= total - 1e-12:
            break
    return {"start": list(start_pt), "segs": out_segs, "closed": False}


def _t_at_len(p0, seg, s, L):
    if L <= 0:
        return 0.0
    if seg[0] == "L":
        return min(1.0, max(0.0, s / L))
    n = 64
    prev, acc = p0, 0.0
    for i in range(1, n + 1):
        t = i / n
        q = _p(seg, p0, t)
        d = math.dist(prev, q)
        if acc + d >= s:
            return (i - 1) / n + (s - acc) / d / n if d > 0 else t
        acc += d
        prev = q
    return 1.0


def extend_to(sp: dict, at_end: bool, others: list[dict], max_len: float = 10000.0) -> dict | None:
    """Edit Nodes E: lengthen the open end straight on until it meets another path."""
    sp = to_curves(sp)
    ns = nodes(sp)
    if at_end:
        p, q = np.array(ns[-1], float), np.array(ns[-2], float)
        seg = sp["segs"][-1]
        if seg[0] == "C":
            q = np.array(seg[3:5], float)
    else:
        p, q = np.array(ns[0], float), np.array(ns[1], float)
        seg = sp["segs"][0]
        if seg[0] == "C":
            q = np.array(seg[1:3], float)
    d = p - q
    if np.linalg.norm(d) < 1e-12:
        return None
    d /= np.linalg.norm(d)
    far = p + d * max_len
    best = None
    for o in others:
        pts, closed = flatten(o, 0.01)
        if closed:
            pts = pts + [pts[0]]
        for a, b in zip(pts, pts[1:]):
            a, b = np.array(a), np.array(b)
            r, s = far - p, b - a
            den = r[0] * s[1] - r[1] * s[0]
            if abs(den) < 1e-12:
                continue
            t = ((a - p)[0] * s[1] - (a - p)[1] * s[0]) / den
            u = ((a - p)[0] * r[1] - (a - p)[1] * r[0]) / den
            if 1e-9 < t <= 1 and -1e-9 <= u <= 1 + 1e-9 and (best is None or t < best):
                best = t
    if best is None:
        return None
    hit = p + (far - p) * best
    segs = [list(x) for x in sp["segs"]]
    if at_end:
        segs.append(["L", float(hit[0]), float(hit[1])])
        return {"start": list(sp["start"]), "segs": segs, "closed": False}
    return {"start": [float(hit[0]), float(hit[1])], "segs": [["L", *map(float, ns[0])]] + segs, "closed": False}


# ---------------------------------------------------------------- fillet
def fillet(sp: dict, node: int, r: float) -> dict | None:
    """Round the corner at node (between two lines) with radius r; negative r bites
    a concave quarter out of it. None when the lines are too short."""
    sp = to_curves(sp)
    ns = nodes(sp)
    closed = bool(sp.get("closed"))
    segs = [list(s) for s in sp["segs"]]
    n = len(segs)
    if closed:
        node %= n
    if not closed and (node <= 0 or node >= n):
        return None
    k_in = (node - 1) % n           # segment ending at node
    k_out = node % n                # segment starting at node
    if segs[k_in][0] != "L" or segs[k_out][0] != "L":
        return None
    P = np.array(ns[node], float)
    A = np.array(ns[node - 1] if node > 0 else ns[n - 1], float)
    B = np.array(ns[(node + 1)] if node + 1 < len(ns) else ns[1], float)
    u, v = A - P, B - P
    lu, lv = np.linalg.norm(u), np.linalg.norm(v)
    if lu < 1e-9 or lv < 1e-9:
        return None
    u, v = u / lu, v / lv
    ang = math.acos(max(-1.0, min(1.0, float(u @ v))))
    if ang < 1e-3 or abs(ang - math.pi) < 1e-3:
        return None
    rr = abs(r)
    dist = rr / math.tan(ang / 2)
    if dist > lu + 1e-9 or dist > lv + 1e-9:
        return None
    T1, T2 = P + u * dist, P + v * dist
    if r > 0:     # tangent arc, centre on the bisector inside the corner
        bis = (u + v) / np.linalg.norm(u + v)
        C = P + bis * (rr / math.sin(ang / 2))
    else:         # bite: arc around the corner point itself, radius = dist
        C = P
        rr = dist
    arc = _arc_cubic(C, T1, T2, rr, concave=r < 0)
    # rebuild
    new = []
    for k, s in enumerate(segs):
        if k == k_in:
            new.append(["L", float(T1[0]), float(T1[1])])
            new.extend(arc)
        else:
            new.append(s)
    start = list(sp["start"])
    if closed and node == 0:
        start = [float(T2[0]), float(T2[1])]
        # the arc must end the path: move it from after k_in (= last) is fine; first seg starts at T2
        new[-1 - len(arc) + len(arc)] = new[-1]
    return {"start": start, "segs": new, "closed": closed}


def _arc_cubic(C, A, B, r, concave=False):
    """Cubic(s) for the short arc A -> B around C."""
    a0 = math.atan2(A[1] - C[1], A[0] - C[0])
    a1 = math.atan2(B[1] - C[1], B[0] - C[0])
    d = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
    out = []
    steps = max(1, int(math.ceil(abs(d) / (math.pi / 2) - 1e-9)))
    for i in range(steps):
        t0 = a0 + d * i / steps
        t1 = a0 + d * (i + 1) / steps
        k = 4 / 3 * math.tan((t1 - t0) / 4) * r
        p0 = C + r * np.array([math.cos(t0), math.sin(t0)])
        p1 = C + r * np.array([math.cos(t1), math.sin(t1)])
        c0 = p0 + k * np.array([-math.sin(t0), math.cos(t0)])
        c1 = p1 - k * np.array([-math.sin(t1), math.cos(t1)])
        out.append(["C", float(c0[0]), float(c0[1]), float(c1[0]), float(c1[1]), float(p1[0]), float(p1[1])])
    return out


def unfillet(sp: dict, seg_index: int) -> dict | None:
    """Remove a radius: the curve run around seg_index between two lines becomes the
    corner where the two lines meet."""
    sp = to_curves(sp)
    segs = [list(s) for s in sp["segs"]]
    n = len(segs)
    closed = bool(sp.get("closed"))
    if segs[seg_index][0] != "C":
        return None
    i0 = seg_index
    while segs[(i0 - 1) % n][0] == "C" and (closed or i0 > 0) and (i0 - 1) % n != seg_index:
        i0 = (i0 - 1) % n if closed else i0 - 1
    i1 = seg_index
    while segs[(i1 + 1) % n][0] == "C" and (closed or i1 < n - 1) and (i1 + 1) % n != seg_index:
        i1 = (i1 + 1) % n if closed else i1 + 1
    kin, kout = (i0 - 1) % n, (i1 + 1) % n
    if segs[kin][0] != "L" or segs[kout][0] != "L":
        return None
    ns = nodes(sp)
    A0, A1 = np.array(ns[kin]), np.array(ns[kin + 1])
    B0, B1 = np.array(ns[kout]), np.array(ns[kout + 1] if kout + 1 < len(ns) else ns[1])
    r, s = A1 - A0, B1 - B0
    den = r[0] * s[1] - r[1] * s[0]
    if abs(den) < 1e-12:
        return None
    t = ((B0 - A0)[0] * s[1] - (B0 - A0)[1] * s[0]) / den
    X = A0 + r * t
    run = [(i0 + j) % n for j in range(((i1 - i0) % n) + 1)]
    new, start = [], list(sp["start"])
    for k, sg in enumerate(segs):
        if k in run:
            continue
        if k == kin:
            new.append(["L", float(X[0]), float(X[1])])
        else:
            new.append(sg)
    if closed and 0 in run:
        start = [float(X[0]), float(X[1])]
        new[-1][-2], new[-1][-1] = start
    return {"start": start, "segs": new, "closed": closed}


# ---------------------------------------------------------------- outline, circles
def rubber_band(points) -> dict:
    """Convex hull (rubber band) around points, as a closed path."""
    P = sorted(set((round(float(x), 9), round(float(y), 9)) for x, y in points))
    if len(P) < 3:
        return polyline_to_subpath(P, True)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in P:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(P):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return polyline_to_subpath(lower[:-1] + upper[:-1], True)


def tangent_circles(c1, c2, c3) -> list[tuple[float, float, float]]:
    """Apollonius: all circles tangent to three circles (x, y, r). Up to eight."""
    out = []
    (x1, y1, r1), (x2, y2, r2), (x3, y3, r3) = c1, c2, c3
    for s1 in (1, -1):
        for s2 in (1, -1):
            for s3 in (1, -1):
                # (x - xi)^2 + (y - yi)^2 = (r + si ri)^2
                a2, b2, c2_, d2 = 2 * (x1 - x2), 2 * (y1 - y2), -2 * (s1 * r1 - s2 * r2), \
                    (x1 ** 2 - x2 ** 2 + y1 ** 2 - y2 ** 2 - r1 ** 2 + r2 ** 2)
                a3, b3, c3_, d3 = 2 * (x1 - x3), 2 * (y1 - y3), -2 * (s1 * r1 - s3 * r3), \
                    (x1 ** 2 - x3 ** 2 + y1 ** 2 - y3 ** 2 - r1 ** 2 + r3 ** 2)
                # a x + b y = d + c r  ->  x = p0 + p1 r, y = q0 + q1 r
                det = a2 * b3 - a3 * b2
                if abs(det) < 1e-12:
                    continue
                p0 = (d2 * b3 - d3 * b2) / det
                p1 = (c2_ * b3 - c3_ * b2) / det
                q0 = (a2 * d3 - a3 * d2) / det
                q1 = (a2 * c3_ - a3 * c2_) / det
                # (p0 + p1 r - x1)^2 + (q0 + q1 r - y1)^2 = (r + s1 r1)^2
                A = p1 ** 2 + q1 ** 2 - 1
                B = 2 * (p1 * (p0 - x1) + q1 * (q0 - y1) - s1 * r1)
                C = (p0 - x1) ** 2 + (q0 - y1) ** 2 - r1 ** 2
                roots = []
                if abs(A) < 1e-12:
                    if abs(B) > 1e-12:
                        roots = [-C / B]
                else:
                    disc = B * B - 4 * A * C
                    if disc >= 0:
                        sq = math.sqrt(disc)
                        roots = [(-B + sq) / (2 * A), (-B - sq) / (2 * A)]
                for r in roots:
                    if r > 1e-9:
                        cand = (p0 + p1 * r, q0 + q1 * r, r)
                        if not any(math.dist(cand[:2], o[:2]) < 1e-6 and abs(cand[2] - o[2]) < 1e-6 for o in out):
                            out.append(cand)
    return out


# ---------------------------------------------------------------- resize slots
def _drop_spikes(P: list, segs: list, spike: float) -> tuple[list, list]:
    """Remove zero-area back-and-forth stubs from a closed outline given as nodes P (node k
    starts segment k) and segments (segment k ends at node k+1). A stub is a node where the
    straight edge in and the straight edge out lie on one line, point opposite ways and one
    of them is at most `spike` long - e.g. slot walls drawn 0.025 mm past the slot bottom and
    back. Zero-length edges go too. The outline itself (its area) does not change."""
    P, segs = list(P), [list(s) for s in segs]
    while len(P) > 3:
        n = len(P)
        A = np.array(P, float)
        E = np.roll(A, -1, axis=0) - A                     # edge k: node k -> node k+1
        L = np.hypot(E[:, 0], E[:, 1])
        Ein, Lin = np.roll(E, 1, axis=0), np.roll(L, 1)    # edge ending at node k
        line = np.array([sg[0] == "L" for sg in segs])
        cr = Ein[:, 0] * E[:, 1] - Ein[:, 1] * E[:, 0]
        dot = (Ein * E).sum(axis=1)
        short = np.minimum(L, Lin)
        drop = line & np.roll(line, 1) & ((short <= 1e-9) | (
            (short <= spike) & (dot < 0) & (np.abs(cr) <= np.maximum(1e-3 * L * Lin, 0.005 * np.maximum(L, Lin)))))
        ks = [int(k) for k in np.nonzero(drop)[0]]
        if not ks:
            break
        rm, last = set(), None
        for k in ks:                                       # neighbours wait for the next pass
            if last is not None and k == last + 1:
                continue
            if k == n - 1 and 0 in rm:
                continue
            rm.add(k)
            last = k
        if len(P) - len(rm) < 3:
            break
        if 0 in rm:                                        # keep node 0 = start of segment 0
            P, segs = P[1:] + P[:1], segs[1:] + segs[:1]
            rm = {(k - 1) % n for k in rm}
        # node k goes with the segment ending at it; segment k then runs from node k-1
        P = [p for k, p in enumerate(P) if k not in rm]
        segs = [sg for k, sg in enumerate(segs) if (k + 1) % n not in rm]
    return _drop_microchamfers(P, segs)


def _drop_microchamfers(P: list, segs: list, limit: float = 0.012) -> tuple[list, list]:
    """Replace tiny straight edges (<= limit, e.g. 0.006 mm chamfers left by an SVG export at
    slot bottoms) between two longer straight edges by the sharp corner where those edges
    meet. Moves the outline by at most about `limit`; makes such slots recognisable."""
    P, segs = list(P), [list(sg) for sg in segs]
    k = 0
    while len(P) > 3 and k < len(P):
        n = len(P)
        if not (segs[k][0] == "L" and segs[k - 1][0] == "L" and segs[(k + 1) % n][0] == "L"):
            k += 1
            continue
        a0, a1 = np.array(P[k - 1], float), np.array(P[k], float)          # edge before
        b0, b1 = np.array(P[k], float), np.array(P[(k + 1) % n], float)    # this edge
        c0, c1 = np.array(P[(k + 1) % n], float), np.array(P[(k + 2) % n], float)  # edge after
        lb = float(np.hypot(*(b1 - b0)))
        la, lc = float(np.hypot(*(a1 - a0))), float(np.hypot(*(c1 - c0)))
        if not (1e-9 < lb <= limit and la > 4 * limit and lc > 4 * limit):
            k += 1
            continue
        da, dc = (a1 - a0) / la, (c1 - c0) / lc
        den = da[0] * dc[1] - da[1] * dc[0]
        if abs(den) < 0.2:                       # nearly parallel: not a corner
            k += 1
            continue
        t = ((c0 - a0)[0] * dc[1] - (c0 - a0)[1] * dc[0]) / den
        q = a0 + t * da
        if np.hypot(*(q - b0)) > 2 * limit:
            k += 1
            continue
        # node k becomes the corner, node k+1 (end of the tiny edge) goes with segment k
        P[k] = np.array([float(q[0]), float(q[1])])
        segs[k - 1] = ["L", float(q[0]), float(q[1])]
        j = (k + 1) % n
        del P[j]
        del segs[k]
        if j == 0:                               # keep node 0 = start of segment 0
            P = P[-1:] + P[:-1]
        k = 0
    return P, segs


def resize_slots(sp: dict, old: float, new: float, tol: float = 0.1, depth: bool = True, width: bool = True,
                 tab_height: bool = True) -> tuple[dict, int]:
    """Resize Slots & Tabs on a closed outline of straight lines with sharp corners.
    A slot is a notch: three edges in-out-back where the middle edge has length old
    (± tol); a tab is the same sticking out. Width: the middle edge becomes new long
    (both sides move apart symmetrically, also where the slot continues past a pocket,
    e.g. a T-nut). Depth / tab height: the side edges of length old become new long.
    Zero-area stubs at a slot bottom (walls drawn a little past it) are removed first.
    Returns (new subpath, number of slots/tabs changed)."""
    sp = to_curves(sp)
    if not sp.get("closed"):
        return sp, 0
    segs = [list(sg) for sg in sp["segs"]]
    start = tuple(sp["start"])
    added_close = bool(segs) and math.dist(tuple(segs[-1][-2:]), start) > 1e-9
    if added_close:
        segs.append(["L", start[0], start[1]])


    P = [np.array(start, float)] + [np.array(sg[-2:], float) for sg in segs[:-1]]
    if len(P) < 4 or len(segs) != len(P):
        return sp, 0


    P, segs = _drop_spikes(P, segs, max(tol, 0.05))
    straight = [sg[0] == "L" for sg in segs]
    n = len(P)
    if n < 4:
        return sp, 0
    ccw = area(sp) > 0
    E = [P[(k + 1) % n] - P[k] for k in range(n)]              # edge k: P[k] -> P[k+1]
    Ln = [float(np.linalg.norm(e)) for e in E]
    if min(Ln) < 1e-9:
        return sp, 0

    def perp(a, b):
        a, b = a % n, b % n
        if not (straight[a] and straight[b]):
            return False
        return abs(float(np.dot(E[a], E[b])) / (Ln[a] * Ln[b])) < 1e-3

    def para(a, b):
        a, b = a % n, b % n
        if not (straight[a] and straight[b]):
            return 0.0
        return float(np.dot(E[a], E[b])) / (Ln[a] * Ln[b])

    def convex(k):          # corner at node k: turning towards the inside
        a, b = E[k - 1], E[k]
        cr = a[0] * b[1] - a[1] * b[0]
        return (cr > 0) == ccw

    def is_u(k):
        return perp(k - 1, k) and perp(k, (k + 1) % n) and para(k - 1, (k + 1) % n) < -0.999

    def oldlen(k):
        return abs(Ln[k % n] - old) <= tol

    # width edges: both neighbours at right angles and pointing opposite ways (a "U")
    raw_w = [k for k in range(n) if oldlen(k) and is_u(k)]
    raw_set = set(raw_w)

    def comb(k):
        # finger joints exactly as wide as deep (3 x 3): the flank (old long) leads on to the
        # next such edge in the same direction -> fingers, only their height changes
        for fl, nx in ((k + 1, k + 2), (k - 1, k - 2)):
            if oldlen(fl) and para(k, nx) > 0.999 and nx % n in raw_set:
                return True
        return False

    width_e = [k for k in raw_w if not comb(k)]
    width_nodes = {k for k in width_e} | {(k + 1) % n for k in width_e}
    moved = [np.zeros(2) for _ in range(n)]
    features = set()
    if width:
        flanks = {(k - 1) % n for k in width_e} | {(k + 1) % n for k in width_e}
        cont = {}                                    # node -> shift of a continued slot wall
        for k in width_e:
            u = E[k] / Ln[k]
            dshift = (new - Ln[k]) / 2 * u
            b, c = k, (k + 1) % n
            moved[b] -= dshift
            moved[c] += dshift
            # the far ends of the two sides follow, unless they belong to another width edge
            a, d = (k - 1) % n, (k + 2) % n
            if a not in width_nodes:
                moved[a] -= dshift
            if d not in width_nodes:
                moved[d] += dshift
            features.add(k)
            # the slot goes on past a pocket (T-nut): wall pieces on the same two lines
            for j, sh in _slot_continuation(P, E, Ln, straight, k, flanks | set(width_e), old):
                for node in (j, (j + 1) % n):
                    if node not in width_nodes and node not in (a, d):
                        cont[node] = sh * dshift
        for node, dv in cont.items():
            moved[node] = moved[node] + dv

    # depth / tab height: a side edge of length old between two parallel edges. Its feature
    # is the shorter of the two edges it joins (tie: the tab, i.e. the convex end); that
    # whole feature edge moves, so a tab grows outward and a notch goes deeper.
    def eff_len(f, k):
        # corner finger of a box side: the tab tip runs on round the corner of the part into
        # the corner finger of the next edge, so it is longer by the thickness (13 instead of
        # 10); compare it without that corner square
        g = (f + 1) % n if (f - 1) % n == k else (f - 1) % n
        if not perp(f, g):
            return Ln[f]
        if g == (f + 1) % n:
            n_fg, h, n_gh = (f + 1) % n, (g + 1) % n, (g + 1) % n
        else:
            n_fg, h, n_gh = f, (g - 1) % n, g
        if convex(n_fg) and convex(n_gh) and perp(g, h) and oldlen(h) and Ln[f] - Ln[h] > tol:
            return Ln[f] - Ln[h]
        return Ln[f]

    feat_disp = {}
    if depth or tab_height:
        for k in range(n):
            if not oldlen(k) or not (perp(k - 1, k) and perp(k, (k + 1) % n)):
                continue
            if para(k - 1, (k + 1) % n) < 0.999:            # a "U" is a width edge, not a side
                continue
            a, b = k, (k + 1) % n
            fa, fb = (k - 1) % n, (k + 1) % n                 # edge before a, edge after b
            cands = []
            for end, f in ((a, fa), (b, fb)):
                if is_u(f):
                    cands.append((eff_len(f, k), 0 if convex(end) else 1, end, f))
            if not cands:
                continue
            if len(cands) == 1:
                # only one end looks like a slot or tab: take it only when it is a real one
                # (its other flank also as long as the old thickness), and never a gap next to
                # an outer corner of the part (corner finger of a box side)
                _, _, end, f = cands[0]
                other = b if end == a else a
                g = (f + 1) % n if (f - 1) % n == k else (f - 1) % n
                if not oldlen(g) or (not convex(end) and convex(other)):
                    continue
            if len(cands) == 2 and abs(cands[0][0] - cands[1][0]) <= tol:
                # finger joints: tabs and gaps equally wide -> the tab grows, the gap stays
                # (decided by the shape, never by a rounding error of the position)
                cands.sort(key=lambda c: c[1])
            else:
                cands.sort()
            _, _, end, f = cands[0]
            if convex(end) and not tab_height:
                continue
            if not convex(end) and not depth:
                continue
            u = E[k] / Ln[k]
            feat_disp[f] = (new - Ln[k]) * (u if end == b else -u)
            features.add(f)
    for f, dv in feat_disp.items():                   # a corner node may get two moves
        for node in (f, (f + 1) % n):
            moved[node] = moved[node] + dv
    if not features:
        return sp, 0
    Q = [P[k] + moved[k] for k in range(n)]
    out = []
    for k, sg in enumerate(segs):
        e = Q[(k + 1) % n]
        if sg[0] == "L":
            out.append(["L", float(e[0]), float(e[1])])
        else:
            m0, m1 = moved[k], moved[(k + 1) % n]
            out.append(["C", float(sg[1] + m0[0]), float(sg[2] + m0[1]), float(sg[3] + m1[0]),
                        float(sg[4] + m1[1]), float(e[0]), float(e[1])])
    if added_close and out[-1][0] == "L":
        out.pop()                                        # closed again by the flag, as before
    return ({"start": (float(Q[0][0]), float(Q[0][1])), "segs": out, "closed": True},
            _count_slots(features, n, set(width_e)))


def _slot_continuation(P, E, Ln, straight, k, taken, old):
    """Wall pieces of the slot with width edge k beyond its two flanks: straight edges on
    the same two wall lines, running the same way as the flank on their line and facing an
    edge on the other line (a slot interrupted by a nut pocket). Yields (edge, -1 | +1):
    -1 for the line of the flank before k, +1 for the flank after k."""
    n = len(P)
    fa, fd = (k - 1) % n, (k + 1) % n
    u = E[fa] / Ln[fa]
    reach = 10 * max(old, 1.0)
    A0 = np.asarray(P, float)
    EE = np.asarray(E, float)
    L = np.asarray(Ln, float)
    t0 = (A0 - A0[fa]) @ u                              # positions along the wall direction
    t1 = (np.roll(A0, -1, axis=0) - A0[fa]) @ u
    lo, hi = np.minimum(t0, t1), np.maximum(t0, t1)
    ok = np.asarray(straight, bool) & (L > 1e-9)
    if taken:
        ok[list(taken)] = False

    def on_line(f):
        cos = (EE @ E[f]) / (np.maximum(L, 1e-12) * Ln[f])
        d = A0 - A0[f]
        dist = np.abs(u[0] * d[:, 1] - u[1] * d[:, 0])
        gap = np.maximum(lo - hi[f], lo[f] - hi)
        return [int(j) for j in np.nonzero(ok & (cos > 0.999) & (dist <= 1e-4) & (gap <= reach))[0]]

    A, D = on_line(fa), on_line(fd)
    if not A or not D:
        return
    sa, sd = [(lo[j], hi[j]) for j in A + [fa]], [(lo[j], hi[j]) for j in D + [fd]]

    def overlaps(j, others):
        return any(min(hi[j], o[1]) - max(lo[j], o[0]) > 1e-6 for o in others)

    for j in A:
        if overlaps(j, sd):
            yield j, -1
    for j in D:
        if overlaps(j, sa):
            yield j, 1


def _count_slots(features: set, n: int, wide: frozenset | set = frozenset()) -> int:
    """Features (edge indices) that belong to one slot or tab count once: the edges of a
    3 x 3 hole, both ends of a slot hole, a corner finger with its two tips, a T-nut.
    Neighbours merge when at most 2 edges apart; the width edges of one T-nut (`wide`) are
    3 apart. Tabs of a box side that merely lie close to each other (a corner tab next to
    the first tab of the next edge) are 3 apart as well and stay separate."""
    fs = sorted(features)
    if not fs:
        return 0

    def near(a: int, b: int) -> bool:        # b after a (b - a >= 1, wrapped)
        d = b - a
        return d <= 2 or (d == 3 and a in wide and b % n in wide)

    groups = 1
    for i in range(1, len(fs)):
        if not near(fs[i - 1], fs[i]):
            groups += 1
    if len(fs) > 1 and near(fs[-1], fs[0] + n):
        groups -= 1                                  # wraps round the start of the outline
    return max(groups, 1)


def _segments(subs: list[dict]):
    """Flattened segments of all subpaths: start, end, subpath, index, count, keys."""
    A, B, sid, idx, cnt = [], [], [], [], []
    for s, sp in enumerate(subs):
        pts, closed = flatten(sp, 0.05)
        m = len(pts) if closed else len(pts) - 1
        if m <= 0:
            continue
        P = np.asarray(pts, float)
        A.append(P[:m])
        B.append(np.roll(P, -1, axis=0)[:m] if closed else P[1:])
        sid.append(np.full(m, s))
        idx.append(np.arange(m))
        cnt.append(np.full(m, m))
    if not A:
        z = np.zeros((0, 2))
        return z, z, np.zeros(0, int), np.zeros(0, int), np.zeros(0, int), []
    A, B = np.concatenate(A), np.concatenate(B)
    key = np.round(np.hstack([A, B]), 6).tolist()
    return A, B, np.concatenate(sid), np.concatenate(idx), np.concatenate(cnt), [tuple(k) for k in key]


def _contacts(seg, only: set) -> int:
    """Places where the segments with keys in `only` cross or touch another segment that is
    not their neighbour (seg from _segments)."""
    A, B, sid, idx, cnt, key = seg
    mine = [i for i, kk in enumerate(key) if kk in only]
    if not mine:
        return 0
    is_mine = np.zeros(len(A), bool)
    is_mine[mine] = True
    lo, hi = np.minimum(A, B) - 1e-6, np.maximum(A, B) + 1e-6
    S = B - A
    pairs = []                                      # (own segment, other segment) of every contact
    for i in mine:
        m = (lo[:, 0] <= hi[i, 0]) & (hi[:, 0] >= lo[i, 0]) & (lo[:, 1] <= hi[i, 1]) & (hi[:, 1] >= lo[i, 1])
        m[: i + 1] &= ~is_mine[: i + 1]            # pairs of two own segments once
        c = cnt[i]
        m &= ~((sid == sid[i]) & ((idx == (idx[i] + 1) % c) | (idx == (idx[i] - 1) % c)))
        js = np.nonzero(m)[0]
        if not len(js):
            continue
        r, q, s = S[i], A[js], S[js]
        den = r[0] * s[:, 1] - r[1] * s[:, 0]
        d = q - A[i]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (d[:, 0] * s[:, 1] - d[:, 1] * s[:, 0]) / den
            w = (d[:, 0] * r[1] - d[:, 1] * r[0]) / den
        e = 1e-9
        cross = (np.abs(den) > 1e-12) & (t >= -e) & (t <= 1 + e) & (w >= -e) & (w <= 1 + e)
        # collinear and overlapping (a web shrunk to nothing)
        lr = float(np.hypot(*r)) or 1.0
        col = (np.abs(den) <= 1e-12) & (np.abs(d[:, 0] * r[1] - d[:, 1] * r[0]) / lr < 1e-6)
        if col.any():
            u = r / lr
            t0 = (q - A[i]) @ u
            t1 = (q + s - A[i]) @ u
            col &= (np.maximum(t0, t1) > 1e-6) & (np.minimum(t0, t1) < lr - 1e-6)
        pairs.extend((int(i), int(j)) for j in js[cross | col])
    return _count_places(pairs, sid, idx, cnt)


def _count_places(pairs: list, sid, idx, cnt) -> int:
    """N-07: contacts that belong to one place count once. A web that shrinks to nothing touches
    in several segment pairs (the walls, the slot ends); these are neighbours on both sides.
    Two contacts are one place when their own segments and their other segments are the same
    or neighbours in their outlines."""
    if not pairs:
        return 0

    def near(a: int, b: int) -> bool:
        if a == b:
            return True
        if sid[a] != sid[b]:
            return False
        d = abs(int(idx[a]) - int(idx[b]))
        return d <= 1 or d == int(cnt[a]) - 1

    parent = list(range(len(pairs)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a in range(len(pairs)):
        for b in range(a + 1, len(pairs)):
            (i1, j1), (i2, j2) = pairs[a], pairs[b]
            if (near(i1, i2) and near(j1, j2)) or (near(i1, j2) and near(j1, i2)):
                parent[find(a)] = find(b)
    return len({find(x) for x in range(len(pairs))})


def resize_overlaps(before: list[dict], after: list[dict]) -> int:
    """N-07: number of new places where resized slots run into each other or into the
    outline (crossing or touching), compared with the outlines before."""
    sb, sa = _segments(before), _segments(after)
    kb, ka = set(sb[5]), set(sa[5])
    new_a, gone_b = ka - kb, kb - ka
    if not new_a:
        return 0
    return max(0, _contacts(sa, new_a) - _contacts(sb, gone_b))


# ---------------------------------------------------------------- warp / deform
def warp_point(p, box, quad):
    """Bilinear warp: box (x0, y0, x1, y1) corners -> quad [bl, br, tr, tl]."""
    x0, y0, x1, y1 = box
    u = (p[0] - x0) / (x1 - x0) if x1 > x0 else 0.0
    v = (p[1] - y0) / (y1 - y0) if y1 > y0 else 0.0
    bl, br, tr, tl = (np.array(q, float) for q in quad)
    return tuple((1 - u) * (1 - v) * bl + u * (1 - v) * br + u * v * tr + (1 - u) * v * tl)


def deform_point(p, box, grid):
    """Deform with a 4 x 4 control grid (row 0 = bottom, column 0 = left): bicubic
    Bézier surface; the untouched grid is the identity."""
    x0, y0, x1, y1 = box
    u = (p[0] - x0) / (x1 - x0) if x1 > x0 else 0.0
    v = (p[1] - y0) / (y1 - y0) if y1 > y0 else 0.0
    G = np.array(grid, float).reshape(4, 4, 2)
    bu = np.array([(1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u ** 2 * (1 - u), u ** 3])
    bv = np.array([(1 - v) ** 3, 3 * v * (1 - v) ** 2, 3 * v ** 2 * (1 - v), v ** 3])
    return tuple(np.einsum("i,j,ijk->k", bv, bu, G))


def deform_identity(box):
    x0, y0, x1, y1 = box
    return [[(x0 + (x1 - x0) * i / 3, y0 + (y1 - y0) * j / 3) for i in range(4)] for j in range(4)]


def map_subpath(sp: dict, fn, tol: float = 0.05) -> dict:
    """Apply a non-linear point map: flattened then refitted (lines stay lines when short)."""
    pts, closed = flatten(sp, tol / 2)
    # densify straight lines so the bend shows
    dense = []
    loop = pts + ([pts[0]] if closed else [])
    for a, b in zip(loop, loop[1:]):
        n = max(1, int(math.dist(a, b) / 2.0))
        for i in range(n):
            dense.append((a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n))
    if not closed:
        dense.append(loop[-1])
    mapped = [fn(p) for p in dense]
    return simplify(polyline_to_subpath(mapped, closed), tol)


def world_subpaths(shape) -> list[dict]:
    """Curve form of a shape in world coordinates (text through its outlines)."""
    subs = shape.local_subpaths()
    if subs is None:
        if shape.kind == "text":
            from .textpath import shape_params, text_subpaths
            subs = text_subpaths(shape.params.get("text", ""), shape.params.get("font", "Arial"),
                                 shape.params.get("height", 5.0), shape_params(shape.params))
        else:
            return []
    return [transform(to_curves(s), shape.xform) for s in subs]
