"""Node operations on a subpath (Edit Nodes, stage 8).

Node k: k = 0 is the start, k >= 1 the end point of segs[k-1]. Segment j runs
from node j to node j+1. In a closed subpath the last segment ends on the start
(node n == node 0). A node listed in sp["sharp"] is a corner: its handles move
independently. Every other node whose two handles are in line is smooth.

All functions return new subpaths (lists when a path can fall apart) and leave
the input alone.
"""
from __future__ import annotations

import copy
import math

from .geom import split_cubic


def count(sp) -> int:
    """Number of distinct nodes."""
    n = len(sp["segs"]) + 1
    return n - 1 if sp.get("closed") else n


def node_pos(sp, k):
    if k == 0:
        return tuple(sp["start"])
    s = sp["segs"][k - 1]
    return (s[-2], s[-1])


def _set_node(sp, k, x, y):
    if k == 0:
        sp["start"] = [x, y]
        if sp.get("closed") and sp["segs"]:
            sp["segs"][-1][-2:] = [x, y]
    else:
        sp["segs"][k - 1][-2:] = [x, y]
        if sp.get("closed") and k == len(sp["segs"]):
            sp["start"] = [x, y]


def seg_start(sp, j):
    return node_pos(sp, j)


def _norm(sp):
    """Closed paths end exactly on their start."""
    if sp.get("closed") and sp["segs"]:
        sp["segs"][-1][-2:] = list(sp["start"])
    return sp


def _sharp(sp):
    return set(sp.get("sharp") or [])


def _with_sharp(sp, s):
    if s:
        sp["sharp"] = sorted(s)
    else:
        sp.pop("sharp", None)
    return sp


def handles(sp, k):
    """(incoming control point or None, outgoing control point or None) of node k."""
    segs, n = sp["segs"], len(sp["segs"])
    closed = sp.get("closed")
    j_in = k - 1 if k > 0 else (n - 1 if closed else None)
    j_out = k if k < n else (0 if closed else None)
    hin = segs[j_in][3:5] if j_in is not None and segs[j_in][0] == "C" else None
    hout = segs[j_out][1:3] if j_out is not None and j_out < n and segs[j_out][0] == "C" else None
    return (tuple(hin) if hin else None), (tuple(hout) if hout else None), j_in, j_out


def is_smooth(sp, k, tol_deg=2.0) -> bool:
    if k in _sharp(sp):
        return False
    hin, hout, *_ = handles(sp, k)
    if hin is None or hout is None:
        return False
    p = node_pos(sp, k)
    a = math.atan2(p[1] - hin[1], p[0] - hin[0])
    b = math.atan2(hout[1] - p[1], hout[0] - p[0])
    d = abs((a - b + math.pi) % (2 * math.pi) - math.pi)
    return math.degrees(d) < tol_deg and math.dist(p, hin) > 1e-9 and math.dist(p, hout) > 1e-9


# ------------------------------------------------------------------ moving
def move_node(sp, k, x, y):
    """Move a node; its handles go with it."""
    sp = copy.deepcopy(sp)
    px, py = node_pos(sp, k)
    dx, dy = x - px, y - py
    hin, hout, j_in, j_out = handles(sp, k)
    if hin is not None:
        sp["segs"][j_in][3] += dx
        sp["segs"][j_in][4] += dy
    if hout is not None:
        sp["segs"][j_out][1] += dx
        sp["segs"][j_out][2] += dy
    _set_node(sp, k, x, y)
    return _norm(sp)


def move_handle(sp, j, which, x, y):
    """Move control point `which` (1 = first, 2 = second) of segment j. At a smooth
    node the opposite handle keeps its length and turns along."""
    sp = copy.deepcopy(sp)
    seg = sp["segs"][j]
    if seg[0] != "C":
        return sp
    n = len(sp["segs"])
    if which == 1:
        k = j                       # node at the start of the segment
        was = is_smooth(sp, k)
        seg[1:3] = [x, y]
    else:
        k = (j + 1) % n if sp.get("closed") else j + 1
        was = is_smooth(sp, k)
        seg[3:5] = [x, y]
    if was:
        p = node_pos(sp, k)
        hin, hout, j_in, j_out = handles(sp, k)
        if which == 1 and hin is not None:
            L = math.dist(p, hin)
            d = math.dist(p, (x, y)) or 1.0
            sp["segs"][j_in][3:5] = [p[0] - (x - p[0]) / d * L, p[1] - (y - p[1]) / d * L]
        elif which == 2 and hout is not None:
            L = math.dist(p, hout)
            d = math.dist(p, (x, y)) or 1.0
            sp["segs"][j_out][1:3] = [p[0] - (x - p[0]) / d * L, p[1] - (y - p[1]) / d * L]
    return sp


def drag_segment(sp, j, t, dx, dy):
    """Drag a segment at parameter t by (dx, dy): a line becomes a curve, a curve
    bends so that its point at t moves by exactly (dx, dy)."""
    sp = copy.deepcopy(sp)
    seg = sp["segs"][j]
    p0 = seg_start(sp, j)
    if seg[0] == "L":
        p1 = (seg[1], seg[2])
        seg[:] = ["C", p0[0] + (p1[0] - p0[0]) / 3, p0[1] + (p1[1] - p0[1]) / 3,
                  p0[0] + 2 * (p1[0] - p0[0]) / 3, p0[1] + 2 * (p1[1] - p0[1]) / 3, p1[0], p1[1]]
    w1 = 3 * t * (1 - t) ** 2
    w2 = 3 * t * t * (1 - t)
    q = w1 * w1 + w2 * w2
    if q < 1e-12:
        return sp
    seg[1] += dx * w1 / q
    seg[2] += dy * w1 / q
    seg[3] += dx * w2 / q
    seg[4] += dy * w2 / q
    return sp


# ------------------------------------------------------------------ keys
def delete_node(sp, k):
    """D on a node: the neighbouring segments become one. None if too little is left."""
    sp = copy.deepcopy(sp)
    segs, n = sp["segs"], len(sp["segs"])
    closed = sp.get("closed")
    sharp = _sharp(sp)
    if closed:
        if n <= 2:
            return None
        if k == 0:                       # rotate so the node is inside (old node 0 -> n-1)
            return _shift_delete(rotate_start(sp, 1), n - 1)
        return _shift_delete(sp, k)
    if n <= 1:
        return None
    if k == 0:
        first = segs.pop(0)
        sp["start"] = [first[-2], first[-1]]
        sharp = {i - 1 for i in sharp if i > 0}
        return _with_sharp(sp, sharp)
    if k == n:
        segs.pop()
        return _with_sharp(sp, {i for i in sharp if i < n})
    return _shift_delete(sp, k)


def _shift_delete(sp, k):
    """Merge segments k-1 and k (k inside the path)."""
    segs = sp["segs"]
    a, b = segs[k - 1], segs[k]
    p0 = seg_start(sp, k - 1)
    p3 = (b[-2], b[-1])
    if a[0] == "L" and b[0] == "L":
        merged = ["L", p3[0], p3[1]]
    else:
        c1 = (a[1], a[2]) if a[0] == "C" else p0
        c2 = (b[3], b[4]) if b[0] == "C" else p3
        merged = ["C", c1[0], c1[1], c2[0], c2[1], p3[0], p3[1]]
    segs[k - 1:k + 1] = [merged]
    sharp = {i if i < k else i - 1 for i in _sharp(sp) if i != k}
    return _norm(_with_sharp(sp, sharp))


def rotate_start(sp, k):
    """Closed subpath starting at node k (same shape)."""
    sp = copy.deepcopy(sp)
    n = len(sp["segs"])
    if not sp.get("closed") or k % n == 0:
        return sp
    k %= n
    sp["start"] = list(node_pos(sp, k))
    sp["segs"] = sp["segs"][k:] + sp["segs"][:k]
    sharp = {(i - k) % n for i in _sharp(sp)}
    return _norm(_with_sharp(sp, sharp))


def insert_node(sp, j, t):
    """I / M on a segment: a new node at parameter t (0.5 = middle)."""
    sp = copy.deepcopy(sp)
    seg = sp["segs"][j]
    p0 = seg_start(sp, j)
    if seg[0] == "L":
        m = (p0[0] + (seg[1] - p0[0]) * t, p0[1] + (seg[2] - p0[1]) * t)
        new = [["L", m[0], m[1]], list(seg)]
    else:
        a = split_cubic(p0, seg, 0.0, t)
        b = split_cubic(p0, seg, t, 1.0)
        new = [["C", *a[1], *a[2], *a[3]], ["C", *b[1], *b[2], *b[3]]]
    sp["segs"][j:j + 1] = new
    sharp = {i if i <= j else i + 1 for i in _sharp(sp)}
    return _norm(_with_sharp(sp, sharp))


def make_corner(sp, k):
    """C on a node: its handles move independently from now on."""
    sp = copy.deepcopy(sp)
    return _with_sharp(sp, _sharp(sp) | {k})


def make_smooth(sp, k):
    """S on a node: both handles on one line through the node (lines next to it
    become curves)."""
    sp = copy.deepcopy(sp)
    n = len(sp["segs"])
    closed = sp.get("closed")
    p = node_pos(sp, k)
    j_in = k - 1 if k > 0 else (n - 1 if closed else None)
    j_out = k if k < n else (0 if closed else None)
    if j_in is None or j_out is None:
        return _with_sharp(sp, _sharp(sp) - {k})
    for j in (j_in, j_out):
        if sp["segs"][j][0] == "L":
            sp = line_to_curve(sp, j)
    hin, hout, _, _ = handles(sp, k)
    din = (p[0] - hin[0], p[1] - hin[1])
    dout = (hout[0] - p[0], hout[1] - p[1])
    lin, lout = math.hypot(*din), math.hypot(*dout)
    ux = (din[0] / (lin or 1) + dout[0] / (lout or 1))
    uy = (din[1] / (lin or 1) + dout[1] / (lout or 1))
    u = math.hypot(ux, uy)
    if u < 1e-9:                         # handles point at each other: turn by 90 degrees
        ux, uy = -dout[1], dout[0]
        u = math.hypot(ux, uy) or 1.0
    ux, uy = ux / u, uy / u
    sp["segs"][j_in][3:5] = [p[0] - ux * lin, p[1] - uy * lin]
    sp["segs"][j_out][1:3] = [p[0] + ux * lout, p[1] + uy * lout]
    return _with_sharp(sp, _sharp(sp) - {k})


def line_to_curve(sp, j):
    """S on a straight segment: a curve with handles at a third and two thirds."""
    sp = copy.deepcopy(sp)
    seg = sp["segs"][j]
    if seg[0] != "L":
        return sp
    p0 = seg_start(sp, j)
    p1 = (seg[1], seg[2])
    sp["segs"][j] = ["C", p0[0] + (p1[0] - p0[0]) / 3, p0[1] + (p1[1] - p0[1]) / 3,
                     p0[0] + 2 * (p1[0] - p0[0]) / 3, p0[1] + 2 * (p1[1] - p0[1]) / 3, p1[0], p1[1]]
    return sp


def curve_to_line(sp, j):
    """L on a curve: a straight line, handles gone."""
    sp = copy.deepcopy(sp)
    seg = sp["segs"][j]
    sp["segs"][j] = ["L", seg[-2], seg[-1]]
    return sp


def break_at_node(sp, k) -> list[dict]:
    """B on a node: a closed path opens there; an open path falls in two."""
    sp = copy.deepcopy(sp)
    n = len(sp["segs"])
    if sp.get("closed"):
        r = rotate_start(sp, k)
        r["closed"] = False
        r.pop("sharp", None)
        return [r]
    if k == 0 or k == n:
        return [sp]
    a = {"start": list(sp["start"]), "segs": sp["segs"][:k], "closed": False}
    b = {"start": list(node_pos(sp, k)), "segs": sp["segs"][k:], "closed": False}
    return [a, b]


def delete_segment(sp, j) -> list[dict]:
    """D on a segment: a closed path opens (the segment goes); an open path splits."""
    sp = copy.deepcopy(sp)
    n = len(sp["segs"])
    if sp.get("closed"):
        if n <= 1:
            return []
        r = rotate_start(sp, (j + 1) % n)
        r["segs"] = r["segs"][:-1]
        r["closed"] = False
        r.pop("sharp", None)
        return [r]
    out = []
    if j > 0:
        out.append({"start": list(sp["start"]), "segs": sp["segs"][:j], "closed": False})
    if j < n - 1:
        out.append({"start": list(node_pos(sp, j + 1)), "segs": sp["segs"][j + 1:], "closed": False})
    return out


def join_ends(a, a_end: bool, b, b_end: bool):
    """Drag an open end onto another open end: one path (or a closed one when both
    ends belong to the same path)."""
    from .curves import reverse
    if a is b:
        sp = copy.deepcopy(a)
        sp["closed"] = True
        _set_node(sp, len(sp["segs"]), *sp["start"])
        return _norm(sp)
    a = copy.deepcopy(a) if a_end else reverse(copy.deepcopy(a))
    b = copy.deepcopy(b) if not b_end else reverse(copy.deepcopy(b))
    end = node_pos(a, len(a["segs"]))
    dx, dy = end[0] - b["start"][0], end[1] - b["start"][1]
    if b["segs"] and b["segs"][0][0] == "C":
        b["segs"][0][1] += dx
        b["segs"][0][2] += dy
    return {"start": list(a["start"]), "segs": a["segs"] + b["segs"], "closed": False}


# ------------------------------------------------------------------ hit testing
def nearest_on_segment(sp, j, pt, steps=40):
    """(distance, t, point) of the point on segment j nearest to pt."""
    seg = sp["segs"][j]
    p0 = seg_start(sp, j)
    if seg[0] == "L":
        p1 = (seg[1], seg[2])
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 < 1e-18 else max(0.0, min(1.0, ((pt[0] - p0[0]) * dx + (pt[1] - p0[1]) * dy) / L2))
        q = (p0[0] + dx * t, p0[1] + dy * t)
        return math.dist(q, pt), t, q

    def at(t):
        u = 1 - t
        return (u ** 3 * p0[0] + 3 * u * u * t * seg[1] + 3 * u * t * t * seg[3] + t ** 3 * seg[5],
                u ** 3 * p0[1] + 3 * u * u * t * seg[2] + 3 * u * t * t * seg[4] + t ** 3 * seg[6])
    best = min(((math.dist(at(i / steps), pt), i / steps) for i in range(steps + 1)))
    lo, hi = max(0.0, best[1] - 1 / steps), min(1.0, best[1] + 1 / steps)
    for _ in range(30):                   # golden section refinement
        m1, m2 = lo + (hi - lo) * 0.382, lo + (hi - lo) * 0.618
        if math.dist(at(m1), pt) < math.dist(at(m2), pt):
            hi = m2
        else:
            lo = m1
    t = (lo + hi) / 2
    q = at(t)
    return math.dist(q, pt), t, q


def segment_angle(sp, j) -> float:
    """Direction of the chord of segment j, degrees."""
    a = seg_start(sp, j)
    s = sp["segs"][j]
    return math.degrees(math.atan2(s[-1] - a[1], s[-2] - a[0]))


def align_rotation(angle_deg: float) -> float:
    """A: the turn that brings a direction to the nearest multiple of 45 degrees."""
    target = round(angle_deg / 45.0) * 45.0
    return target - angle_deg
