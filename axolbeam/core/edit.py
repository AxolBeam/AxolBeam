"""Editing functions without GUI (stage 7): numeric edits around an anchor,
align / distribute / same size / move / dock, measure, z-order, arrays,
mirror across a line, two-point transform, auto-group, polygon and star
shapes, circle from three points, selection helpers and the formula parser of
the numeric fields."""
from __future__ import annotations

import ast
import math
import operator
import random
import uuid

from .document import Document, Shape

Box = tuple[float, float, float, float]


# ================================================================ matrices
def apply_matrix(s: Shape, m) -> None:
    """Pre-multiply the shape's transform: x' = m * (xform * x)."""
    a, b, c, d, e, f = s.xform
    A, B, C, D, E, F = m
    s.xform = (A * a + C * b, B * a + D * b, A * c + C * d, B * c + D * d, A * e + C * f + E, B * e + D * f + F)


def mat_about(cx, cy, a, b, c, d):
    """Linear map (a b c d as x' = a x + c y, y' = b x + d y) about the point (cx, cy)."""
    return (a, b, c, d, cx - a * cx - c * cy, cy - b * cx - d * cy)


def rotation(deg, cx, cy):
    r = math.radians(deg)
    co, si = math.cos(r), math.sin(r)
    return mat_about(cx, cy, co, si, -si, co)


def union_bounds(shapes) -> Box | None:
    bs = [s.bounds() for s in shapes]
    bs = [b for b in bs if b]
    if not bs:
        return None
    return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)


def anchor_point(b: Box, anchor) -> tuple[float, float]:
    """anchor = (fx, fy), (0, 0) bottom left ... (1, 1) top right."""
    return b[0] + anchor[0] * (b[2] - b[0]), b[1] + anchor[1] * (b[3] - b[1])


# ============================================================ numeric edits
def set_position(shapes, anchor, x=None, y=None):
    b = union_bounds(shapes)
    ax, ay = anchor_point(b, anchor)
    dx = 0.0 if x is None else x - ax
    dy = 0.0 if y is None else y - ay
    for s in shapes:
        s.translate(dx, dy)


def set_size(shapes, anchor, w=None, h=None, lock=True):
    b = union_bounds(shapes)
    W, H = b[2] - b[0], b[3] - b[1]
    sx = (w / W) if (w is not None and W > 1e-12) else None
    sy = (h / H) if (h is not None and H > 1e-12) else None
    if lock:
        k = sx if sx is not None else sy
        if k is None:
            return
        sx = sy = k
    sx = 1.0 if sx is None else sx
    sy = 1.0 if sy is None else sy
    ax, ay = anchor_point(b, anchor)
    for s in shapes:
        s.scale_about(sx, sy, ax, ay)


def scale_percent(shapes, anchor, px=None, py=None, lock=True):
    b = union_bounds(shapes)
    w = (b[2] - b[0]) * px / 100.0 if px is not None else None
    h = (b[3] - b[1]) * py / 100.0 if py is not None else None
    set_size(shapes, anchor, w, h, lock and (px is None or py is None))


def rotate(shapes, anchor, deg_clockwise: float):
    """Rotate field: positive = clockwise (y up: a negative mathematical angle)."""
    b = union_bounds(shapes)
    ax, ay = anchor_point(b, anchor)
    m = rotation(-deg_clockwise, ax, ay)
    for s in shapes:
        apply_matrix(s, m)


def shear(shapes, anchor, kx: float = 0.0, ky: float = 0.0):
    b = union_bounds(shapes)
    ax, ay = anchor_point(b, anchor)
    m = mat_about(ax, ay, 1.0, ky, kx, 1.0)
    for s in shapes:
        apply_matrix(s, m)


# ================================================================ formulas
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Mod: operator.mod}
_FUNCS = {"sqrt": math.sqrt, "sin": lambda d: math.sin(math.radians(d)), "cos": lambda d: math.cos(math.radians(d)),
          "tan": lambda d: math.tan(math.radians(d)), "abs": abs, "round": round}
_NAMES = {"pi": math.pi, "e": math.e}
UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, '"': 25.4, "ft": 304.8, "pt": 25.4 / 72}


def evaluate(text: str, unit_mm: float = 1.0) -> float:
    """Formula of a numeric field: 100/3, 25.4*2, 2in, 5cm, sqrt(2)*10, pi*20.
    A unit at the end converts to mm; without a unit the value is in the
    field's unit (unit_mm mm per unit). Raises ValueError for nonsense."""
    import re
    t = text.strip().replace(",", ".")
    if not t:
        raise ValueError("leer")
    # numbers with a unit (2in, 5 cm, 3") become field units, so 2in*4 or 10+5cm work
    units = "|".join(sorted((re.escape(u) for u in UNITS), key=len, reverse=True))
    t = re.sub(r'(\d+(?:\.\d*)?|\.\d+)\s*(' + units + r')(?![A-Za-z])',
               lambda m: f"({m.group(1)}*{UNITS[m.group(2)] / unit_mm!r})", t)
    factor = None
    try:
        node = ast.parse(t, mode="eval").body
    except SyntaxError as e:
        raise ValueError(str(e)) from None

    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name) and n.id in _NAMES:
            return _NAMES[n.id]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and len(n.args) == 1:
            return float(_FUNCS[n.func.id](ev(n.args[0])))
        raise ValueError("nicht erlaubt")
    try:
        v = ev(node)
    except (ZeroDivisionError, OverflowError, TypeError) as e:
        raise ValueError(str(e)) from None
    if isinstance(v, complex) or not math.isfinite(v):
        raise ValueError("keine Zahl")
    return v * factor if factor is not None else v * unit_mm


# ============================================================ align & co
def align(shapes, how: str, ref: Shape | None = None):
    """how: left, right, top, bottom, centers, hcenter (centres on one vertical
    line), vcenter (centres on one horizontal line). Reference: ref (the last
    selected shape) or the selection box."""
    rb = ref.bounds() if ref is not None else union_bounds(shapes)
    for s in shapes:
        if s is ref:
            continue
        b = s.bounds()
        dx = dy = 0.0
        if how == "left":
            dx = rb[0] - b[0]
        elif how == "right":
            dx = rb[2] - b[2]
        elif how == "top":
            dy = rb[3] - b[3]
        elif how == "bottom":
            dy = rb[1] - b[1]
        if how in ("centers", "hcenter"):
            dx = (rb[0] + rb[2]) / 2 - (b[0] + b[2]) / 2
        if how in ("centers", "vcenter"):
            dy = (rb[1] + rb[3]) / 2 - (b[1] + b[3]) / 2
        s.translate(dx, dy)


def distribute(shapes, how: str):
    """how: hcenters, vcenters (centres evenly), hspace, vspace (equal gaps)."""
    if len(shapes) < 3:
        return
    horiz = how.startswith("h")
    i0, i1 = (0, 2) if horiz else (1, 3)
    items = sorted(shapes, key=lambda s: (s.bounds()[i0] + s.bounds()[i1]) / 2)
    bs = [s.bounds() for s in items]
    if how.endswith("centers"):
        c0 = (bs[0][i0] + bs[0][i1]) / 2
        c1 = (bs[-1][i0] + bs[-1][i1]) / 2
        step = (c1 - c0) / (len(items) - 1)
        for k, (s, b) in enumerate(zip(items, bs)):
            d = c0 + k * step - (b[i0] + b[i1]) / 2
            s.translate(d if horiz else 0.0, 0.0 if horiz else d)
    else:
        total = sum(b[i1] - b[i0] for b in bs)
        gap = (bs[-1][i1] - bs[0][i0] - total) / (len(items) - 1)
        pos = bs[0][i0]
        for s, b in zip(items, bs):
            d = pos - b[i0]
            s.translate(d if horiz else 0.0, 0.0 if horiz else d)
            pos += (b[i1] - b[i0]) + gap


def same_size(shapes, ref: Shape, width: bool = True):
    rb = ref.bounds()
    for s in shapes:
        if s is ref:
            continue
        b = s.bounds()
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if width and b[2] - b[0] > 1e-12:
            s.scale_about((rb[2] - rb[0]) / (b[2] - b[0]), 1.0, cx, cy)
        elif not width and b[3] - b[1] > 1e-12:
            s.scale_about(1.0, (rb[3] - rb[1]) / (b[3] - b[1]), cx, cy)


def move_selection_to(shapes, doc: Document, where: str, laser_xy=None):
    """where: center, tl, tr, bl, br, top, bottom, left, right (page), laser."""
    b = union_bounds(shapes)
    W, H = doc.width, doc.height
    w, h = b[2] - b[0], b[3] - b[1]
    if where == "laser" and laser_xy is not None:
        tx, ty = laser_xy[0] - w / 2, laser_xy[1] - h / 2
    else:
        tx = {"l": 0.0, "r": W - w, "c": (W - w) / 2}
        ty = {"b": 0.0, "t": H - h, "c": (H - h) / 2}
        key = {"center": ("c", "c"), "tl": ("l", "t"), "tr": ("r", "t"), "bl": ("l", "b"), "br": ("r", "b"),
               "top": ("c", "t"), "bottom": ("c", "b"), "left": ("l", "c"), "right": ("r", "c")}[where]
        tx, ty = tx[key[0]], ty[key[1]]
    for s in shapes:
        s.translate(tx - b[0], ty - b[1])


def dock(shapes, doc: Document, direction: str, gap: float = 0.0):
    """Push the selection left/right/up/down until it touches the page edge or the
    next shape in the way (with `gap` mm between)."""
    b = union_bounds(shapes)
    ids = {s.id for s in shapes}
    others = [o.bounds() for o in doc.shapes if o.id not in ids and o.bounds()]
    if direction == "left":
        limit = 0.0
        for o in others:
            if o[1] < b[3] and o[3] > b[1] and o[2] <= b[0] + 1e-9:
                limit = max(limit, o[2])
        d = (limit + gap) - b[0]
        dx, dy = d, 0.0
    elif direction == "right":
        limit = doc.width
        for o in others:
            if o[1] < b[3] and o[3] > b[1] and o[0] >= b[2] - 1e-9:
                limit = min(limit, o[0])
        dx, dy = (limit - gap) - b[2], 0.0
    elif direction == "down":
        limit = 0.0
        for o in others:
            if o[0] < b[2] and o[2] > b[0] and o[3] <= b[1] + 1e-9:
                limit = max(limit, o[3])
        dx, dy = 0.0, (limit + gap) - b[1]
    else:
        limit = doc.height
        for o in others:
            if o[0] < b[2] and o[2] > b[0] and o[1] >= b[3] - 1e-9:
                limit = min(limit, o[1])
        dx, dy = 0.0, (limit - gap) - b[3]
    for s in shapes:
        s.translate(dx, dy)


# ================================================================= measure
def measure_shape(s: Shape) -> dict:
    total, area, nodes, closed_all = 0.0, 0.0, 0, True
    a_, b_, c_, d_ = s.xform[:4]
    if s.kind == "ellipse" and abs(a_ * c_ + b_ * d_) < 1e-12:     # exact for (axis-aligned scaled) ellipses
        rx = s.params["rx"] * math.hypot(a_, b_)
        ry = s.params["ry"] * math.hypot(c_, d_)
        h = ((rx - ry) / (rx + ry)) ** 2 if rx + ry else 0.0
        per = math.pi * (rx + ry) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h)))     # Ramanujan
        return {"length": per, "area": math.pi * rx * ry, "nodes": 4, "closed": True}
    for pts, closed in s.polylines(0.001):
        seq = list(pts) + ([pts[0]] if closed else [])
        total += sum(math.dist(a, b) for a, b in zip(seq, seq[1:]))
        if closed:
            area += abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(seq, seq[1:]))) / 2
        else:
            closed_all = False
    subs = s.local_subpaths()
    if subs is not None:
        if s.kind == "path":
            for sp in subs:
                nodes += len(sp["segs"]) + (0 if sp["closed"] else 1)
        else:
            nodes = {"rect": 4, "ellipse": 4}.get(s.kind, sum(len(sp["segs"]) for sp in subs))
    return {"length": total, "area": area if closed_all else None, "nodes": nodes, "closed": closed_all}


def measure_points(p0, p1) -> dict:
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    return {"length": math.hypot(dx, dy), "dx": dx, "dy": dy, "angle": math.degrees(math.atan2(dy, dx))}


# ================================================================= z-order
def reorder(doc: Document, ids, how: str):
    """forward, backward, front, back (shape list order = drawing and cutting order)."""
    sel = [s for s in doc.shapes if s.id in ids]
    rest = [s for s in doc.shapes if s.id not in ids]
    if how == "front":
        doc.shapes[:] = rest + sel
    elif how == "back":
        doc.shapes[:] = sel + rest
    elif how == "forward":
        lst = list(doc.shapes)
        for i in range(len(lst) - 2, -1, -1):
            if lst[i].id in ids and lst[i + 1].id not in ids:
                lst[i], lst[i + 1] = lst[i + 1], lst[i]
        doc.shapes[:] = lst
    elif how == "backward":
        lst = list(doc.shapes)
        for i in range(1, len(lst)):
            if lst[i].id in ids and lst[i - 1].id not in ids:
                lst[i], lst[i - 1] = lst[i - 1], lst[i]
        doc.shapes[:] = lst


# ================================================================== arrays
def _clone(s: Shape) -> Shape:
    import copy
    c = copy.deepcopy(s)
    c.id = uuid.uuid4().hex[:10]
    return c


def grid_array(shapes, cols: int, rows: int, sx: float, sy: float, center_to_center: bool = False,
               col_shift: float = 0.0, row_shift: float = 0.0, reverse: bool = False, half: bool = False,
               mirror_cols: bool = False, mirror_rows: bool = False, random_rot: bool = False, seed: int = 0,
               group: bool = False) -> list[Shape]:
    """Copies of the selection in a grid (the original stays at column 0, row 0).
    Spacing edge to edge by default, or centre to centre."""
    b = union_bounds(shapes)
    w, h = b[2] - b[0], b[3] - b[1]
    stepx = sx if center_to_center else w + sx
    stepy = sy if center_to_center else h + sy
    rnd = random.Random(seed)
    out = []
    gid = uuid.uuid4().hex[:8] if group else None
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    for r in range(rows):
        for c in range(cols):
            if r == 0 and c == 0:
                continue
            k = -1 if reverse else 1
            dx = k * c * stepx + r * row_shift + ((stepx / 2) if half and r % 2 else 0.0)
            dy = r * stepy + c * col_shift
            copies = [_clone(s) for s in shapes]
            for cp in copies:
                if mirror_cols and c % 2:
                    cp.scale_about(-1, 1, cx, cy)
                if mirror_rows and r % 2:
                    cp.scale_about(1, -1, cx, cy)
                if random_rot:
                    apply_matrix(cp, rotation(rnd.uniform(0, 360), cx, cy))
                cp.translate(dx, dy)
                if gid:
                    cp.groups = [gid] + list(cp.groups)
            out.extend(copies)
    if gid:
        for s in shapes:
            s.groups = [gid] + list(s.groups)
    return out


def circular_array(shapes, count: int, center, start_deg: float = 0.0, end_deg: float = 360.0,
                   rotate_objects: bool = True) -> list[Shape]:
    """count copies in total (the original is the first) around center, evenly from
    start to end (a full circle does not repeat the start)."""
    if count < 2:
        return []
    span = end_deg - start_deg
    step = span / count if abs(abs(span) - 360) < 1e-9 else span / (count - 1)
    b = union_bounds(shapes)
    bc = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    out = []
    for k in range(1, count):
        ang = step * k
        for s in shapes:
            cp = _clone(s)
            if rotate_objects:
                apply_matrix(cp, rotation(ang, *center))
            else:
                r = math.radians(ang)
                x, y = bc[0] - center[0], bc[1] - center[1]
                nx = center[0] + x * math.cos(r) - y * math.sin(r)
                ny = center[1] + x * math.sin(r) + y * math.cos(r)
                cp.translate(nx - bc[0], ny - bc[1])
            out.append(cp)
    return out


def copy_along_path(shapes, path: Shape, count: int = 0, spacing: float = 0.0,
                    rotate_objects: bool = True) -> list[Shape]:
    from .pathops import length, point_at
    pts, closed = path.polylines(0.05)[0]
    L = length(pts, closed)
    if spacing > 0:
        n = int(L // spacing) + (0 if closed else 1)
        positions = [k * spacing for k in range(n)]
    else:
        n = max(1, count)
        positions = [L * k / (n if closed else max(1, n - 1)) for k in range(n)]
    b = union_bounds(shapes)
    bc = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    out = []
    seq = list(pts) + ([pts[0]] if closed else [])
    for sdist in positions:
        p, i = point_at(pts, closed, sdist)
        a, c = seq[i], seq[min(i + 1, len(seq) - 1)]
        ang = math.degrees(math.atan2(c[1] - a[1], c[0] - a[0]))
        for s in shapes:
            cp = _clone(s)
            if rotate_objects:
                apply_matrix(cp, rotation(ang, *bc))
            cp.translate(p[0] - bc[0], p[1] - bc[1])
            out.append(cp)
    return out


def mirror_across_line(shapes, p0, p1) -> list[Shape]:
    """Mirrored copies across the line p0-p1 (the originals stay)."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L2 = dx * dx + dy * dy
    if L2 < 1e-18:
        return []
    a = (dx * dx - dy * dy) / L2
    b = 2 * dx * dy / L2
    m = mat_about(p0[0], p0[1], a, b, b, -a)
    out = []
    for s in shapes:
        cp = _clone(s)
        apply_matrix(cp, m)
        out.append(cp)
    return out


def two_point_transform(shapes, a0, a1, b0, b1, scale: bool = True):
    """Move/rotate (and scale) so that a0 lands on b0 and the direction a0->a1 on b0->b1."""
    va = (a1[0] - a0[0], a1[1] - a0[1])
    vb = (b1[0] - b0[0], b1[1] - b0[1])
    la, lb = math.hypot(*va), math.hypot(*vb)
    if la < 1e-12 or lb < 1e-12:
        return
    ang = math.atan2(vb[1], vb[0]) - math.atan2(va[1], va[0])
    k = lb / la if scale else 1.0
    co, si = k * math.cos(ang), k * math.sin(ang)
    m = (co, si, -si, co, b0[0] - (co * a0[0] - si * a0[1]), b0[1] - (si * a0[0] + co * a0[1]))
    for s in shapes:
        apply_matrix(s, m)


def auto_group(shapes) -> int:
    """Every outer closed shape with everything inside it becomes a group. Returns
    the number of groups made."""
    from .gcode import _inside
    polys = {}
    for s in shapes:
        pl = [p for p, c in s.polylines(0.1) if c and len(p) >= 3]
        if pl:
            polys[s.id] = (s, pl[0], s.bounds())
    inside_of = {}
    for sid, (s, pl, b) in polys.items():
        best = None
        for oid, (o, opl, ob) in polys.items():
            if oid == sid:
                continue
            if ob[0] <= b[0] and ob[1] <= b[1] and ob[2] >= b[2] and ob[3] >= b[3] and _inside(pl[0], opl):
                area = (ob[2] - ob[0]) * (ob[3] - ob[1])
                if best is None or area > best[0]:
                    best = (area, oid)
        if best:
            inside_of[sid] = best[1]
    for s in shapes:                      # open shapes: inside a closed one?
        if s.id in polys:
            continue
        pts = s.polylines(0.1)
        if not pts:
            continue
        p = pts[0][0][0]
        for oid, (o, opl, ob) in polys.items():
            if _inside(p, opl):
                inside_of[s.id] = oid
                break
    outer = {sid for sid in polys if sid not in inside_of}

    def root(sid):                       # follow "inside of" up to the outermost shape
        seen = set()
        while sid in inside_of and sid not in seen:
            seen.add(sid)
            sid = inside_of[sid]
        return sid
    groups = 0
    by_id = {s.id: s for s in shapes}
    for oid in outer:
        members = [sid for sid in inside_of if root(sid) == oid]
        if not members:
            continue
        gid = uuid.uuid4().hex[:8]
        for sid in [oid] + members:
            by_id[sid].groups = [gid] + list(by_id[sid].groups)
        groups += 1
    return groups


# ================================================================== shapes
# Polygon and star stay parametric (Shape Properties: Sides; Points, Ratio, Bulge).
# They are path shapes whose params carry "prim", the definition the outline was made
# from. Everything that reads geometry (canvas, G-code, .lwk, export) uses the
# subpaths as for any path; the panel edits the definition and the outline is made
# anew. Once the outline is changed by anything else (Edit Nodes, Warp, ...), it no
# longer matches the definition and the shape counts as a plain path.
PRIM_TYPES = ("polygon", "star")


def prim_subpath(prim: dict) -> dict:
    """Outline (local coordinates, centred on 0) of a polygon or star definition."""
    r = float(prim.get("r", 1.0))
    rot = float(prim.get("rot", 90.0))
    if prim.get("type") == "star":
        n = max(3, int(prim.get("points", 5)))
        ri = r * float(prim.get("ratio", 0.5))
        pts = []
        for k in range(2 * n):
            rr = r if k % 2 == 0 else ri
            a = math.radians(rot + 180.0 * k / n)
            pts.append((rr * math.cos(a), rr * math.sin(a)))
        bulge = float(prim.get("bulge", 0.0))
    else:
        n = max(3, int(prim.get("sides", 6)))
        pts = [(r * math.cos(math.radians(rot + 360.0 * k / n)),
                r * math.sin(math.radians(rot + 360.0 * k / n))) for k in range(n)]
        bulge = 0.0
    segs = []
    ring = pts[1:] + [pts[0]]
    prev = pts[0]
    for q in ring:
        if abs(bulge) < 1e-12:
            segs.append(["L", q[0], q[1]])
        else:
            # Bulge: the edge bows out (positive) or in (negative); the middle of the
            # edge moves by bulge * half the edge length (both control points by 4/3 of it)
            dx, dy = q[0] - prev[0], q[1] - prev[1]
            ln = math.hypot(dx, dy) or 1e-12
            nx, ny = dy / ln, -dx / ln
            mx, my = (prev[0] + q[0]) / 2, (prev[1] + q[1]) / 2
            if nx * mx + ny * my < 0:
                nx, ny = -nx, -ny
            h = bulge * ln / 2 / 0.75
            segs.append(["C", prev[0] + dx / 3 + nx * h, prev[1] + dy / 3 + ny * h,
                         prev[0] + 2 * dx / 3 + nx * h, prev[1] + 2 * dy / 3 + ny * h, q[0], q[1]])
        prev = q
    return {"start": [pts[0][0], pts[0][1]], "segs": segs, "closed": True}


def _same_subpath(a: dict, b: dict, tol: float = 1e-7) -> bool:
    if len(a.get("segs", [])) != len(b.get("segs", [])) or bool(a.get("closed")) != bool(b.get("closed")):
        return False
    if math.dist(a["start"], b["start"]) > tol:
        return False
    for s, t in zip(a["segs"], b["segs"]):
        if s[0] != t[0] or len(s) != len(t) or any(abs(float(u) - float(v)) > tol for u, v in zip(s[1:], t[1:])):
            return False
    return True


def prim_of(s: Shape) -> dict | None:
    """The polygon / star definition of a shape, or None (also when its outline was edited)."""
    if s.kind != "path":
        return None
    prim = s.params.get("prim")
    subs = s.params.get("subpaths") or []
    if not isinstance(prim, dict) or prim.get("type") not in PRIM_TYPES or len(subs) != 1:
        return None
    try:
        return prim if _same_subpath(prim_subpath(prim), subs[0]) else None
    except (TypeError, ValueError, KeyError, IndexError):
        return None


def shape_type(s: Shape) -> str:
    """rect, ellipse, polygon, star, path, text or bitmap (what Shape Properties shows)."""
    prim = prim_of(s)
    return prim["type"] if prim else s.kind


def set_prim(s: Shape, **changes) -> bool:
    """Change the definition (sides, points, ratio, bulge) and make the outline anew."""
    prim = prim_of(s)
    if prim is None:
        return False
    new = dict(prim, **changes)
    s.params["prim"] = new
    s.params["subpaths"] = [prim_subpath(new)]
    return True


def _prim_shape(layer, cx, cy, prim) -> Shape:
    return Shape("path", layer, (1, 0, 0, 1, cx, cy), {"subpaths": [prim_subpath(prim)], "prim": prim})


def polygon_shape(layer: int, cx: float, cy: float, r: float, sides: int, rot_deg: float = 90.0) -> Shape:
    return _prim_shape(layer, cx, cy, {"type": "polygon", "sides": int(sides), "r": float(r), "rot": float(rot_deg)})


def star_shape(layer: int, cx: float, cy: float, r_out: float, r_in: float, points: int = 5,
               rot_deg: float = 90.0, bulge: float = 0.0) -> Shape:
    ratio = float(r_in) / float(r_out) if r_out else 0.5
    return _prim_shape(layer, cx, cy, {"type": "star", "points": int(points), "r": float(r_out), "ratio": ratio,
                                       "bulge": float(bulge), "rot": float(rot_deg)})


def circle_from_3_points(p1, p2, p3):
    ax, ay = p1
    bx, by = p2
    cx, cy = p3
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return (ux, uy), math.dist((ux, uy), p1)


# ============================================================ selections
def open_shapes(doc: Document):
    return [s for s in doc.shapes if any(not c for _, c in s.polylines(0.1))]


def open_shapes_on_fill(doc: Document):
    return [s for s in open_shapes(doc) if doc.layer(s.layer).mode == "fill"]


def shapes_in_layer(doc: Document, index: int):
    return [s for s in doc.shapes if s.layer == index]


def contained_shapes(doc: Document, outer: list[Shape]):
    from .gcode import _inside
    out = []
    ids = {o.id for o in outer}
    for o in outer:
        pl = [p for p, c in o.polylines(0.1) if c]
        if not pl:
            continue
        ob = o.bounds()
        for s in doc.shapes:
            if s.id in ids:
                continue
            b = s.bounds()
            if b and ob[0] <= b[0] and ob[1] <= b[1] and ob[2] >= b[2] and ob[3] >= b[3]:
                pts = [p for p, _ in s.polylines(0.1)]
                if pts and all(_inside(q, pl[0]) for q in pts[0]):
                    out.append(s)
    return out


def smaller_than(doc: Document, ref: list[Shape]):
    rb = union_bounds(ref)
    w, h = rb[2] - rb[0], rb[3] - rb[1]
    ids = {s.id for s in ref}
    return [s for s in doc.shapes if s.id not in ids and s.bounds()
            and s.bounds()[2] - s.bounds()[0] < w and s.bounds()[3] - s.bounds()[1] < h]


def circles(doc: Document, d_min: float = 0.0, d_max: float = 1e9, tol: float = 0.01):
    """Ellipses with equal radii (after the transform) whose diameter lies in [d_min, d_max]."""
    out = []
    for s in doc.shapes:
        if s.kind != "ellipse":
            continue
        b = s.bounds()
        w, h = b[2] - b[0], b[3] - b[1]
        if abs(w - h) <= tol * max(w, h, 1e-9) and d_min - 1e-9 <= w <= d_max + 1e-9:
            out.append(s)
    return out
