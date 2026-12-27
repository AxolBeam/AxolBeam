"""Path operations for cutting: kerf offset, tabs (bridges), overcut,
removal of overlapping (duplicate) lines and duplicate shapes."""
from __future__ import annotations

import math

from .document import Polyline


# ------------------------------------------------------------------ basics
def signed_area(pts: Polyline) -> float:
    a = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a / 2


def length(pts: Polyline, closed: bool = False) -> float:
    s = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    if closed and len(pts) > 1:
        s += math.dist(pts[-1], pts[0])
    return s


def _clean(pts: Polyline, closed: bool, eps: float = 1e-6) -> Polyline:
    out = []
    for p in pts:
        if not out or math.dist(out[-1], p) > eps:
            out.append(tuple(p))
    if closed and len(out) > 1 and math.dist(out[0], out[-1]) <= eps:
        out.pop()
    return out


# ------------------------------------------------------------- kerf offset
def offset_closed(pts: Polyline, d: float, miter_limit: float = 4.0) -> Polyline:
    """Move a closed outline outwards by d mm (inwards for d < 0), regardless
    of its winding. Mitred corners, clipped to miter_limit * |d|."""
    pts = _clean(pts, True)
    n = len(pts)
    if n < 3 or abs(d) < 1e-9:
        return pts
    # outward normal of an edge for counter-clockwise outlines is (dy, -dx)
    sgn = 1.0 if signed_area(pts) > 0 else -1.0
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        e1 = (p1[0] - p0[0], p1[1] - p0[1])
        e2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1, l2 = math.hypot(*e1) or 1e-12, math.hypot(*e2) or 1e-12
        n1 = (sgn * e1[1] / l1, -sgn * e1[0] / l1)
        n2 = (sgn * e2[1] / l2, -sgn * e2[0] / l2)
        bx, by = n1[0] + n2[0], n1[1] + n2[1]
        bl = math.hypot(bx, by)
        if bl < 1e-9:  # 180° turn
            out.append((p1[0] + n1[0] * d, p1[1] + n1[1] * d))
            continue
        bx, by = bx / bl, by / bl
        cos_half = bx * n1[0] + by * n1[1]
        k = d / max(cos_half, 1e-9)
        if abs(k) > miter_limit * abs(d):  # very sharp corner: bevel
            out.append((p1[0] + n1[0] * d, p1[1] + n1[1] * d))
            out.append((p1[0] + n2[0] * d, p1[1] + n2[1] * d))
        else:
            out.append((p1[0] + bx * k, p1[1] + by * k))
    return out


def apply_kerf(paths: list[tuple[Polyline, bool]], kerf: float, depth: list[int]) -> list[tuple[Polyline, bool]]:
    """Kerf offset as in the usual laser software: the beam path moves by half the
    kerf away from the part. Outer outlines (even depth) grow, holes shrink."""
    if abs(kerf) < 1e-9:
        return paths
    out = []
    for (pts, closed), dep in zip(paths, depth):
        if closed and len(pts) >= 3:
            d = kerf / 2 if dep % 2 == 0 else -kerf / 2
            out.append((offset_closed(pts, d), True))
        else:
            out.append((pts, closed))
    return out


def nesting_depth(paths: list[tuple[Polyline, bool]]) -> list[int]:
    from .gcode import _bbox, _inside
    boxes = [_bbox(p) for p, _ in paths]
    depth = [0] * len(paths)
    for i, (p, _) in enumerate(paths):
        for j, (q, closed) in enumerate(paths):
            if i == j or not closed:
                continue
            bi, bj = boxes[i], boxes[j]
            if bj[0] <= bi[0] and bj[1] <= bi[1] and bj[2] >= bi[2] and bj[3] >= bi[3] and _inside(p[0], q):
                depth[i] += 1
    return depth


# -------------------------------------------------------------------- tabs
def point_at(pts: Polyline, closed: bool, s: float):
    """Point and segment index at arc length s."""
    seq = list(pts) + ([pts[0]] if closed else [])
    for i in range(len(seq) - 1):
        L = math.dist(seq[i], seq[i + 1])
        if s <= L or i == len(seq) - 2:
            t = 0 if L == 0 else min(1.0, s / L)
            return (seq[i][0] + t * (seq[i + 1][0] - seq[i][0]), seq[i][1] + t * (seq[i + 1][1] - seq[i][1])), i
        s -= L
    return seq[-1], len(seq) - 2


def sub_path(pts: Polyline, closed: bool, s0: float, s1: float) -> Polyline:
    """Piece of the path between arc lengths s0 < s1."""
    seq = list(pts) + ([pts[0]] if closed else [])
    a, ia = point_at(pts, closed, s0)
    b, ib = point_at(pts, closed, s1)
    return [a] + [seq[k] for k in range(ia + 1, ib + 1)] + [b]


def split_tabs(pts: Polyline, closed: bool, tab: float, count: int = 0, spacing: float = 0.0) -> list[Polyline]:
    """Cut pieces of the path with `count` gaps (or one every `spacing` mm) of
    width `tab`. Returns the pieces in cutting order; the gaps stay uncut."""
    L = length(pts, closed)
    if tab <= 0 or L <= 0:
        return [list(pts) + ([pts[0]] if closed else [])]
    n = int(L // spacing) if spacing > 0 else count
    n = max(0, min(n, int(L // (tab * 3))))  # keep real cuts between the tabs
    if n == 0:
        return [list(pts) + ([pts[0]] if closed else [])]
    step = L / n
    # gaps centred at (k + 0.5) * step, so the start corner is never a tab
    pieces = []
    pos = 0.0
    for k in range(n):
        c = (k + 0.5) * step
        g0, g1 = c - tab / 2, c + tab / 2
        if g0 > pos:
            pieces.append(sub_path(pts, closed, pos, g0))
        pos = g1
    if pos < L:
        pieces.append(sub_path(pts, closed, pos, L))
    return [p for p in pieces if length(p) > 1e-6]


def with_overcut(pts: Polyline, overcut: float) -> Polyline:
    """Closed outline as an open path that runs `overcut` mm past its start."""
    seq = list(pts) + [pts[0]]
    if overcut <= 0:
        return seq
    extra = sub_path(pts, True, 0.0, min(overcut, length(pts, True)))
    return seq + extra[1:]


# ------------------------------------------------------ overlapping lines
def _key(p, q, grid):
    a = (round(p[0] / grid), round(p[1] / grid))
    b = (round(q[0] / grid), round(q[1] / grid))
    return (a, b) if a <= b else (b, a)


def remove_overlaps(paths: list[tuple[Polyline, bool]], grid: float = 0.02) -> tuple[list[tuple[Polyline, bool]], float]:
    """Drop segments that were already cut (same end points within `grid`, in
    either direction), e.g. shared edges of neighbouring parts. Paths with
    removed segments are split into open chains. Returns (paths, mm removed)."""
    seen: set = set()
    out = []
    removed = 0.0
    for pts, closed in paths:
        seq = list(pts) + ([pts[0]] if closed else [])
        chains, cur, dropped = [], [seq[0]], False
        for i in range(len(seq) - 1):
            k = _key(seq[i], seq[i + 1], grid)
            if k[0] == k[1]:
                continue
            if k in seen:
                removed += math.dist(seq[i], seq[i + 1])
                dropped = True
                if len(cur) > 1:
                    chains.append(cur)
                cur = [seq[i + 1]]
            else:
                seen.add(k)
                cur.append(seq[i + 1])
        if len(cur) > 1:
            chains.append(cur)
        if not dropped:
            out.append((pts, closed))
            continue
        # a closed outline whose cut-out piece was in the middle: join last chain to first
        if closed and len(chains) > 1 and chains[-1][-1] == chains[0][0]:
            chains[0] = chains[-1] + chains[0][1:]
            chains.pop()
        out.extend((c, False) for c in chains)
    return out, removed


# ----------------------------------------------------- duplicate shapes
def shape_signature(polys: list[tuple[Polyline, bool]], grid: float = 0.01):
    """Order- and start-independent fingerprint of the outlines of a shape."""
    keys = []
    for pts, closed in polys:
        seq = list(pts) + ([pts[0]] if closed else [])
        segs = sorted(_key(seq[i], seq[i + 1], grid) for i in range(len(seq) - 1))
        keys.append(tuple(segs))
    return tuple(sorted(keys))


def duplicate_ids(shapes) -> list[str]:
    """Ids of shapes that lie exactly on top of an earlier shape (any layer)."""
    seen = set()
    dup = []
    for s in shapes:
        if s.kind == "bitmap":
            continue
        sig = shape_signature(s.polylines(0.05))
        if sig in seen:
            dup.append(s.id)
        else:
            seen.add(sig)
    return dup


def arc_position(pts: Polyline, closed: bool, q) -> tuple[float, float]:
    """(arc length of the nearest point on the path, distance to it)."""
    seq = list(pts) + ([pts[0]] if closed else [])
    best, pos, acc = (1e18, 0.0), 0.0, 0.0
    for a, b in zip(seq, seq[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2))
        px, py = a[0] + dx * t, a[1] + dy * t
        d = math.hypot(q[0] - px, q[1] - py)
        if d < best[0]:
            best = (d, acc + math.sqrt(L2) * t)
        acc += math.sqrt(L2)
    return best[1], best[0]


def split_tabs_at(pts: Polyline, closed: bool, tab: float, centres: list[float]) -> list[Polyline]:
    """Like split_tabs, with the gaps at given arc lengths (manual tabs, Add Tabs tool).
    On a closed path the cut starts after the first gap, so no piece runs through a tab."""
    L = length(pts, closed)
    cs = sorted(c % L if closed else c for c in centres if L > 0)
    if tab <= 0 or not cs:
        return [list(pts) + ([pts[0]] if closed else [])]
    gaps = [(c - tab / 2, c + tab / 2) for c in cs]
    pieces = []
    if closed:
        for k, (g0, g1) in enumerate(gaps):
            n0, n1 = gaps[(k + 1) % len(gaps)]
            a, b = g1, n0 if k + 1 < len(gaps) else n0 + L
            if b - a <= 1e-6:
                continue
            if b <= L:
                pieces.append(sub_path(pts, True, max(a, 0.0), b))
            else:          # runs over the start point
                seg1 = sub_path(pts, True, a % L if a >= L else a, L) if a < L else []
                seg2 = sub_path(pts, True, 0.0, b - L)
                pieces.append(seg1 + seg2[1:] if seg1 else seg2)
    else:
        pos = 0.0
        for g0, g1 in gaps:
            if g0 > pos:
                pieces.append(sub_path(pts, False, pos, g0))
            pos = max(pos, g1)
        if pos < L:
            pieces.append(sub_path(pts, False, pos, L))
    return [p for p in pieces if length(p) > 1e-6]
