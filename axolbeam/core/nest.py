"""Nesting (stage 12.1): parts packed onto one plate with the packing tool of the
project (packen_a3.py, Sparrow via spyrrow). A part is a group or a single shape;
shapes lying inside another part's outline travel with it ("Innenformen mitnehmen").
Parts that do not fit stay where they are and are reported."""
from __future__ import annotations

import math

import numpy as np

from . import packen_a3 as P


def _loops(shape, tol=0.1):
    out = []
    for pts, closed in shape.polylines(tol):
        if closed and len(pts) >= 3:
            out.append(np.asarray(pts, float))
    return out


def _hull(points: np.ndarray) -> np.ndarray:
    pts = sorted(map(tuple, np.round(points, 6)))
    if len(pts) < 3:
        return np.asarray(pts, float)

    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and ((h[-1][0] - h[-2][0]) * (p[1] - h[-2][1])
                                   - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0])) <= 0:
                h.pop()
            h.append(p)
        return h
    lo, up = half(pts), half(pts[::-1])
    return np.asarray(lo[:-1] + up[:-1], float)


def _shrunk(q: np.ndarray) -> np.ndarray:
    """The loop a hair smaller, so that its own points do not count as lying inside it."""
    m = (q.min(0) + q.max(0)) / 2
    return m + (q - m) * 0.999


def _off_line(pts: np.ndarray, loop: np.ndarray) -> np.ndarray:
    """How far each point is from the line of a closed loop (mm, exact)."""
    a, d = loop, np.roll(loop, -1, 0) - loop
    out = []
    for some in np.split(pts, range(2000, len(pts), 2000)):         # in portions: a long text has very many points
        v = some[:, None] - a[None]
        k = np.clip((v * d).sum(2) / np.maximum((d * d).sum(1), 1e-12), 0, 1)
        out.append(np.hypot(*np.moveaxis(v - k[..., None] * d, 2, 0)).min(1))
    return np.concatenate(out)


def _within(pts: np.ndarray, loop: np.ndarray) -> np.ndarray:
    """Which points lie inside the loop (as packen_a3._innen, for many at once)."""
    a, b = loop, np.roll(loop, -1, 0)
    a, b = a[a[:, 1] != b[:, 1]], b[a[:, 1] != b[:, 1]]
    out = []
    for some in np.split(pts, range(2000, len(pts), 2000)):
        x, y = some[:, :1], some[:, 1:]
        cross = (a[:, 1] > y) != (b[:, 1] > y)
        out.append((cross & (a[:, 0] + (y - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1]) > x)).sum(1) % 2 == 1)
    return np.concatenate(out)


def closed_shape(shape) -> bool:
    """Does the shape enclose an area? Only such a shape can be a plate: a line has a length, but no room on it."""
    return any(abs(P.flaeche(q)) > 1.0 for q in _loops(shape))


def part_outline(shapes, tol=0.1) -> dict | None:
    """Outer outline and holes of a part (world mm)."""
    loops = [l for s in shapes if s.kind != "bitmap" for l in _loops(s, tol)]
    pts = [p for s in shapes for pl, _ in s.polylines(0.2) for p in pl]
    if s_bitmaps := [s for s in shapes if s.kind == "bitmap"]:
        for b in s_bitmaps:
            x0, y0, x1, y1 = b.bounds()
            pts += [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if not pts:
        return None
    if loops:
        outer = max(loops, key=lambda q: abs(P.flaeche(q)))
        allp = np.asarray(pts, float)
        # an open line or another loop sticking out: use the hull instead
        some = allp[:: max(1, len(allp) // 400)]
        some = some[[not P._innen(q, outer) for q in some]]
        if len(some) and (_off_line(some, outer) > 0.05).any():
            outer = _hull(allp)
            holes = []
        else:
            holes = [l for l in loops if l is not outer and P._innen(l[0], outer)]
            # other parts may use a hole, but only an empty one: an engraving in it would lie under them
            strict = [_shrunk(h) for h in holes]
            holes = [h for h, g in zip(holes, strict) if not any(P._innen(q, g) for q in allp)]
    else:
        outer, holes = _hull(np.asarray(pts, float)), []
    if len(outer) < 3:                      # a straight line: a part of its own too, as a very thin strip
        q = np.asarray(pts, float)
        a = q[np.argmax(np.hypot(*(q - q[0]).T))]
        b = q[np.argmax(np.hypot(*(q - a).T))]
        d = b - a
        if np.hypot(*d) < 1e-6:
            return None
        n = np.array([-d[1], d[0]]) / np.hypot(*d) * 0.1        # 0.2 mm wide
        outer = np.array([a - n, b - n, b + n, a + n])
    lines = [(np.asarray(pl, float), closed) for x in shapes for pl, closed in x.polylines(tol) if len(pl) > 1]
    return {"poly": outer, "holes": holes, "lines": lines}


FINE = 0.002                # mm: how closely curves are followed where it is decided what lies on what
TOUCH = 0.005               # mm: this close to a line counts as touching it


def lies_inside(q: dict, p: dict) -> bool:
    """Part ``q`` lies wholly on the material of ``p`` (an engraving, a cut-out): it belongs to it and travels with it.
    A part that only sticks into the other one is a part of its own (B40), and so is one that lies in an opening of it,
    wholly or in part, however closely it fills it. A line on the material close around the opening belongs to it, and
    so does one that touches its edge. Both outlines as fine as FINE."""
    # all of its lines count, not only the outline: a ring may stand on the material with its outer line alone
    lines = [q["poly"]] + [pl if closed else np.vstack([pl, pl[::-1]]) for pl, closed in q.get("lines", ())]
    outer = np.asarray(p["poly"], float)
    low, high = np.min([x.min(0) for x in lines], 0), np.max([x.max(0) for x in lines], 0)
    if (low < outer.min(0) - 0.05).any() or (high > outer.max(0) + 0.05).any():
        return False
    pts = np.vstack([P._dicht(x, 0.2) for x in lines])
    out = pts[~_within(pts, outer)]
    if len(out) and (_off_line(out, outer) > 0.06).any():           # touching the outline still counts as inside
        return False
    for h in p["holes"]:
        h = np.asarray(h, float)
        near = pts[((pts > h.min(0)) & (pts < h.max(0))).all(1)]
        near = near[_within(near, h)] if len(near) else near
        if len(near) and (_off_line(near, h) > TOUCH).any():
            return False
    return True


def _clipper(first, second=()):
    import pyclipr
    c = pyclipr.Clipper()
    c.scaleFactor = 1000
    for q in first:
        c.addPath([tuple(map(float, p)) for p in q], pyclipr.Subject)
    for q in second:
        c.addPath([tuple(map(float, p)) for p in q], pyclipr.Clip)
    return c


def region(poly, holes=()) -> list:
    """The material of a part: its outline without the openings."""
    import pyclipr
    return _clipper([poly], holes).execute(pyclipr.Difference, pyclipr.FillRule.NonZero)


def common_area(a: list, b: list) -> float:
    """mm² two regions have in common, worked out exactly."""
    import pyclipr
    if not len(a) or not len(b):
        return 0.0
    pa, pb = np.vstack([np.asarray(q, float) for q in a]), np.vstack([np.asarray(q, float) for q in b])
    if (pa.min(0) >= pb.max(0)).any() or (pb.min(0) >= pa.max(0)).any():
        return 0.0
    both = _clipper(a, b).execute(pyclipr.Intersection, pyclipr.FillRule.EvenOdd)
    return abs(sum(P.flaeche(np.asarray(q, float)) for q in both))


def nest(parts: list[dict], plate: tuple[float, float, float, float], spacing: float = 2.0, margin: float = 0.0,
         rotations: int = 4, mirror: bool = False, seconds: int = 10, seed: int = 1,
         step=lambda key, seconds=0.0, **values: None):
    """parts: [{'poly': Nx2, 'holes': [...]}] in world mm. plate: (x0, y0, x1, y1).
    rotations: number of allowed turns (1 = none, 2 = 0/180, 4 = 90° steps, 0 = free).
    step(text key, seconds at most, values): told before every piece of work; an exception from it ends all.
    Returns (placed {index: affine (a, b, c, d, e, f)}, not_fitting [index])."""
    import spyrrow
    x0, y0, x1, y1 = plate
    B, H = (x1 - x0) - 2 * margin, (y1 - y0) - 2 * margin
    if B <= 0 or H <= 0 or not parts:
        return {}, list(range(len(parts)))
    orient = None if rotations == 0 else [360.0 * k / rotations for k in range(max(1, rotations))]
    form = [P._umriss(t, spacing + 0.4) for t in parts]
    items = [spyrrow.Item(str(i), [tuple(map(float, q)) for q in form[i]], demand=1, allowed_orientations=orient,
                          **({"reflection_axis": 0.0} if mirror else {})) for i in range(len(parts))]
    def solve(ids, secs, seed=seed):
        ids = list(ids)
        if not ids:
            return None
        c = spyrrow.StripPackingConfig(early_termination=True, min_items_separation=spacing,
                                       total_computation_time=max(1, int(secs)), seed=seed)
        try:
            return spyrrow.StripPackingInstance("nest", strip_height=H, items=[items[i] for i in ids]).solve(c)
        except BaseException as e:       # spyrrow raises a PanicException (BaseException) on a part that cannot fit
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            return None

    def clean(r) -> dict:
        """The parts of a result that lie on the plate and on no other part. The packing tool stops when its time is up,
        and then parts can still lie on one another (seen on a busy computer), so its result is always checked."""
        at, mat = {}, {}
        for p in (r.placed_items if r is not None else []):
            i, how = int(p.id), (bool(getattr(p, "reflected", False)), float(p.rotation), tuple(map(float, p.translation)))
            poly = P.lage(parts[i]["poly"], *how)
            if poly.min() >= -0.05 and poly[:, 0].max() <= B + 0.05 and poly[:, 1].max() <= H + 0.05:
                at[i], mat[i] = how, region(poly, [P.lage(h, *how) for h in parts[i]["holes"]])
        clash = {i: {j for j in at if j != i and common_area(mat[i], mat[j]) > 0.01} for i in at}
        while any(clash.values()):                              # take away the one that lies on most others
            i = max(clash, key=lambda k: (len(clash[k]), -abs(P.flaeche(parts[k]["poly"]))))
            del at[i], clash[i]
            for c in clash.values():
                c.discard(i)
        return at

    # a part that is too tall for the plate in every allowed turn (with its spacing) never goes in
    angles = orient if orient is not None else [float(k) for k in range(0, 180, 3)]
    def min_height(i):
        q = np.asarray(form[i], float)
        best = float("inf")
        for ang in angles:
            a = math.radians(ang)
            y = q[:, 0] * math.sin(a) + q[:, 1] * math.cos(a)
            best = min(best, float(y.max() - y.min()))
        return best
    too_big = [i for i in range(len(parts)) if min_height(i) > H - 1e-6]
    ok_ids = [i for i in range(len(parts)) if i not in too_big]

    step("nest.busy", max(1, int(seconds)) if ok_ids else 0)
    at = clean(solve(ok_ids, seconds))
    if len(at) < len(ok_ids):
        # not everything fits: keep the parts that do, then try the others one by one (largest first)
        if at:
            step("nest.busy.again", max(1, seconds // 3))
            again = clean(solve(at, max(1, seconds // 3)))
            at = again if len(again) == len(at) else at
        rest = sorted((i for i in ok_ids if i not in at), key=lambda i: -abs(P.flaeche(parts[i]["poly"])))
        for n, i in enumerate(rest, 1):
            step("nest.busy.rest", max(1, seconds // 3), n=n, all=len(rest))
            t = clean(solve([*at, i], max(1, seconds // 3)))
            if len(t) > len(at):
                at = t
    placed = {}
    for i, (refl, deg, (tx, ty)) in at.items():
        a = math.radians(deg)
        c, s = math.cos(a), math.sin(a)
        m = -1.0 if refl else 1.0
        # lage(): (x, m*y) @ [[c, s], [-s, c]] + t  ->  x' = c x - s m y,  y' = s x + c m y
        placed[i] = (c, s, -s * m, c * m, tx + x0 + margin, ty + y0 + margin)
    out = [i for i in range(len(parts)) if i not in placed]
    return placed, sorted(out)


def compose(m, xf):
    """m after xf (both a b c d e f)."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = xf
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)
