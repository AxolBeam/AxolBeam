"""G-code generation for GRBL laser mode ($32=1).

What the output contains, in this order:
  comment header, Start G-code, the layers, M5/M9, the move to the finish
  position, End G-code.

Line layers cut along the outlines, fill layers scan horizontal lines inside
closed shapes (even-odd rule). The order of shapes and paths follows the
Optimization Settings; where the job sits follows Start From and
Job Origin (9.2); every layer setting of the Cut Settings Editor (passes, Z
offset and step, kerf, perforation, tabs, pauses, overcut, lead-in/out, air,
constant power, sub-layers) has its effect here (9.15 - 9.21).

Safety checks: every coordinate must lie inside the work area (or the shape is
left out when "ignore out of bounds" is chosen); power is capped at
`max_power_cap` percent.
"""
from __future__ import annotations

import datetime as _dt
import math
import re
from dataclasses import dataclass, field, replace
from typing import NamedTuple

from .document import Document, Layer, Polyline
from .estimate import Kinematics, parse_moves, plan_times
from .material import FocusSettings, Rules, pass_depths, resolve
from .pathops import arc_position as _arc_near
from .pathops import (apply_kerf, split_tabs_at, length, nesting_depth, remove_overlaps, signed_area, split_tabs, sub_path,
                      with_overcut)


class OutOfBounds(Exception):
    pass


@dataclass
class GcodeOptions:
    s_max: float = 1000.0             # $30 (the device profile wins when given)
    max_power_cap: float = 100.0      # % safety cap for every layer
    dynamic_power: bool = True        # M4 (GRBL laser mode) instead of M3
    line_constant_power: bool = False # line layers (cut/score) with M3: M4 slows after sharp corners and strokes stay unburnt
    return_to_origin: bool = True
    rapid_feed: float | None = None   # None: G0
    start: list[str] = field(default_factory=lambda: ["G90", "G21"])
    end: list[str] = field(default_factory=lambda: ["M5 S0"])
    tol: float = 0.05
    selection_only: set[str] | None = None   # shape ids (Cut Selected Graphics)
    remove_overlaps: bool = False     # skip lines that were already cut (shared edges)
    kinematics: Kinematics = field(default_factory=Kinematics)
    rules: Rules | None = None        # plate thickness decides the values of auto cut layers
    focus: FocusSettings | None = None  # Z control with the probe: head starts at surface focus
    # ---- device, optimisation, job placement
    device: object | None = None      # DeviceProfile: start/end code, S max, air, Z, origin ...
    optimize: object | None = None    # OptimizeSettings; None = the device's, or the classic order
    start_from: str = "absolute"      # absolute / user / current
    job_origin: tuple = (0.0, 0.0)    # anchor in the job box: (0, 0) bottom left ... (1, 1) top right
    user_origin: tuple | None = None  # set with Set Origin (machine coordinates)
    current_pos: tuple | None = None  # head position when the job starts
    selection_origin: bool = False    # Use Selection Origin: anchor the selection box, not the job box
    ignore_out_of_bounds: bool = False
    # rotary on its own A axis: the machine Y words go out as A (a turn, no bed limit), so
    # machine Y is not checked against the bed height
    free_machine_y: bool = False
    header: bool = True               # comment header (program, date, device, bounds, start from)
    registered_offset: tuple[float, float] | None = None  # fixed, even if a new selection changes the bounds
    check_bounds: bool = True         # False: no OutOfBounds, only to measure how far a job overhangs


class Pass(NamedTuple):
    """One pass of one layer or sub-layer in the finished job; its values are read from the lines (burnt_values)."""
    name: str
    part: tuple                       # (layer, number of the sub-layer): two of the same name stay two
    run: int                          # a layer may come in several runs (other shapes), each with all its passes
    first: int                        # its moves, as parse_moves() counts them: first <= move < end
    end: int
    pauses: tuple                     # (moves before it, S) of the pauses with the laser on


@dataclass
class GcodeResult:
    lines: list[str]
    cut_length: float = 0.0
    travel_length: float = 0.0
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    bounds: tuple[float, float, float, float] | None = None
    removed_overlap: float = 0.0      # mm of doubled lines left out
    offset: tuple[float, float] = (0.0, 0.0)   # job shift from Start From / Job Origin
    skipped: list[str] = field(default_factory=list)   # shape ids left out (out of bounds)
    passes: list[Pass] = field(default_factory=list)   # which moves belong to which layer, sub-layer and pass
    own_codes: bool = False           # own commands of the device that are not surely harmless (see burnt_values)
    s_top: float = 1000.0             # S of 100 %


def _fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _inside(pt, poly) -> bool:
    x, y = pt
    c = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                c = not c
    return c


def _bbox(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


# ====================================================================== order
def _corner_indices(p: Polyline, min_turn: float = 30.0) -> list[int]:
    out = []
    n = len(p)
    if n < 3:
        return out
    for i in range(n):
        a, b, c = p[i - 1], p[i], p[(i + 1) % n]
        u = (b[0] - a[0], b[1] - a[1])
        v = (c[0] - b[0], c[1] - b[1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        if lu < 1e-9 or lv < 1e-9:
            continue
        cosang = max(-1.0, min(1.0, (u[0] * v[0] + u[1] * v[1]) / (lu * lv)))
        if math.degrees(math.acos(cosang)) >= min_turn:
            out.append(i)
    return out


def _start_vertex(p: Polyline, pos, corners: bool) -> int:
    cand = _corner_indices(p) if corners else []
    if not cand:
        cand = range(len(p))
    return min(cand, key=lambda n: math.dist(pos, p[n]))


@dataclass
class _Path:
    pts: Polyline
    closed: bool
    shape: object = None
    depth: int = 0


def _direction_key(p: _Path, direction: str):
    x0, y0, x1, y1 = _bbox(p.pts)
    return {"bottom": y0, "top": -y1, "left": x0, "right": -x1}.get(direction, y0)


def order_items(paths: list[_Path], start, opt) -> list[_Path]:
    """Order paths and choose start points following the Optimization Settings."""
    if opt is None or not opt.enabled:
        out = []
        for p in paths:
            out.append(_apply_shape_start(p))
        return out
    if opt.inner_first:
        levels = sorted({p.depth for p in paths}, reverse=True)
        groups = [[p for p in paths if p.depth == d] for d in levels]
    else:
        groups = [list(paths)]
    out: list[_Path] = []
    pos = start
    last_dir = None
    for group in groups:
        if opt.by_direction:
            group = sorted(group, key=lambda p: _direction_key(p, opt.direction))
            seq = group
            for p in seq:
                p = _choose_start(p, pos, opt)
                out.append(p)
                pos = p.pts[0] if p.closed else p.pts[-1]
            continue
        if not opt.reduce_travel:
            for p in group:
                p = _choose_start(p, pos, opt)
                out.append(p)
                pos = p.pts[0] if p.closed else p.pts[-1]
            continue
        rest = list(group)
        while rest:
            best, bi = 1e18, 0
            for i, p in enumerate(rest):
                ends = [p.pts[0]] if (p.closed and not opt.best_start) else (
                    p.pts if p.closed else [p.pts[0], p.pts[-1]])
                d = min(math.dist(pos, e) for e in ends) if len(ends) < 64 else min(
                    math.dist(pos, e) for e in ends[:: max(1, len(ends) // 64)] + [ends[0]])
                if opt.reduce_direction_changes and last_dir is not None:
                    e = min(ends, key=lambda q: math.dist(pos, q))
                    v = (e[0] - pos[0], e[1] - pos[1])
                    if v[0] * last_dir[0] + v[1] * last_dir[1] < 0:
                        d *= 1.5
                if d < best:
                    best, bi = d, i
            p = _choose_start(rest.pop(bi), pos, opt)
            q = p.pts[0]
            if math.dist(pos, q) > 1e-9:
                last_dir = (q[0] - pos[0], q[1] - pos[1])
            out.append(p)
            pos = p.pts[0] if p.closed else p.pts[-1]
    return out


def _apply_shape_start(p: _Path) -> _Path:
    """Start point and direction set by hand (Set Start Point)."""
    sp = p.shape.params if p.shape is not None else {}
    pts = p.pts
    if p.closed and sp.get("start_point") is not None:
        sx, sy = sp["start_point"]
        k = min(range(len(pts)), key=lambda n: math.dist((sx, sy), pts[n]))
        pts = pts[k:] + pts[:k]
    if sp.get("reverse"):
        pts = [pts[0]] + pts[1:][::-1] if p.closed else pts[::-1]
    return replace(p, pts=pts)


def _choose_start(p: _Path, pos, opt) -> _Path:
    if not opt.best_start:
        return _apply_shape_start(p)
    pts = p.pts
    if p.closed:
        k = _start_vertex(pts, pos, opt.corners)
        pts = pts[k:] + pts[:k]
        if opt.best_direction and len(pts) > 2:
            # go first towards the nearer neighbour (shorter first leg = less overshoot)
            if math.dist(pts[0], pts[-1]) < math.dist(pts[0], pts[1]):
                pts = [pts[0]] + pts[1:][::-1]
    elif math.dist(pos, pts[-1]) < math.dist(pos, pts[0]):
        pts = pts[::-1]
    return replace(p, pts=pts)


def order_paths(paths: list[tuple[Polyline, bool]], start=(0.0, 0.0)) -> list[tuple[Polyline, bool]]:
    """Classic order: inner shapes first, then nearest neighbour (kept for callers and tests)."""
    from .device import OptimizeSettings
    items = [_Path(p, c) for p, c in paths]
    for it, d in zip(items, nesting_depth(paths)):
        it.depth = d
    opt = OptimizeSettings(corners=False)
    return [(p.pts, p.closed) for p in order_items(items, start, opt)]


def scanlines(polys: list[Polyline], interval: float) -> list[tuple[float, list[tuple[float, float]]]]:
    """Even-odd horizontal fill. Returns [(y, [(x0, x1), ...]), ...] bottom to top."""
    if not polys or interval <= 0:
        return []
    ys = [p[1] for poly in polys for p in poly]
    y0, y1 = min(ys), max(ys)
    out = []
    n = int(math.floor((y1 - y0) / interval))
    for k in range(n + 1):
        y = y0 + interval * (k + 0.5)
        if y > y1:
            break
        xs = []
        for poly in polys:
            m = len(poly)
            for i in range(m):
                xa, ya = poly[i]
                xb, yb = poly[(i + 1) % m]
                if (ya > y) != (yb > y):
                    xs.append(xa + (y - ya) * (xb - xa) / (yb - ya))
        xs.sort()
        segs = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2) if xs[i + 1] - xs[i] > 1e-6]
        if segs:
            out.append((y, segs))
    return out


# ==================================================================== emitter
class _Emitter:
    def __init__(self, opts: GcodeOptions, doc: Document, dev, offset, width, height):
        self.o, self.doc, self.dev = opts, doc, dev
        self.dx, self.dy = offset
        self.W, self.H = width, height
        self.lines: list[str] = []
        self.tab_lost = 0     # tabs set by hand that no longer lie on their outline
        self.pos = (0.0, 0.0)
        self.known = False    # no G0 sent yet: the controller position may differ from pos
        self.cut = 0.0
        self.travel = 0.0
        self.feed = None
        self.s = None
        self.xs: list[float] = []
        self.ys: list[float] = []
        self.z = 0.0          # depth below surface focus (mm)
        self.air = False
        self.mode = None      # "M3" / "M4"
        self.emit_s = bool(dev and dev.emit_s_every_g1)
        self.g0_overscan = bool(dev and dev.g0_overscan)

    # ---- coordinates
    def machine(self, x, y):
        x, y = x + self.dx, y + self.dy
        dev = self.dev
        if dev is not None:
            if dev.origin in ("br", "tr"):
                x = self.W - x
            if dev.origin in ("tl", "tr"):
                y = self.H - y
            if dev.swap_xy:
                x, y = y, x
        return x, y

    def _check(self, x, y):
        mx, my = self.machine(x, y)
        lim_w, lim_h = (self.H, self.W) if (self.dev is not None and self.dev.swap_xy) else (self.W, self.H)
        y_bad = (my < -1e-6 or my > lim_h + 1e-6) and not self.o.free_machine_y
        if (mx < -1e-6 or mx > lim_w + 1e-6 or y_bad) and self.o.check_bounds:
            raise OutOfBounds(f"Punkt X{mx:.2f} Y{my:.2f} liegt außerhalb des Arbeitsbereichs "
                              f"{self.W:g} x {self.H:g} mm")
        self.xs.append(mx)
        self.ys.append(my)
        return mx, my

    # ---- state
    def set_mode(self, constant: bool):
        m = "M3" if constant else "M4"
        if m != self.mode:
            self.lines.append(f"{m} S0")
            self.mode, self.s = m, 0

    def beam_off(self):
        ""
        d = self.dev
        m3 = self.mode == "M3" or (d is not None and ((d.firmware or "grbl") in ("grbl_m3", "marlin", "smoothie")
                                                      or (d.cmd_laser_on or "").strip()))       # see dialect.adapt
        if m3 and self.s:
            self.lines.append("G1 S0")
            self.s = 0

    def set_air(self, on: bool):
        if self.dev is None or (self.dev.air_command or "").strip().lower() == "none":
            return
        if on != self.air:
            self.beam_off()
        if on and not self.air:
            self.lines.append(self.dev.air_command or "M7")
        elif not on and self.air:
            if self.s:                         # dynamic power: explicitly clear the modal value, too
                self.lines.append("S0")
                self.s = 0
            self.lines.append("M9")
        self.air = on

    def set_z(self, depth: float, force: bool = False):
        """Move to `depth` below surface focus, laser off. Relative moves unless the
        device allows absolute Z."""
        sign = -1.0 if (self.dev is not None and self.dev.reverse_z) else 1.0
        relative = self.o.focus is not None or self.dev is None or self.dev.relative_z_only
        if abs(depth - self.z) < 1e-6 and not (force and not relative):
            return
        if relative:
            self.lines.append(f"G91 G0 Z{_fmt(sign * (self.z - depth))}")
            self.lines.append("G90")
        else:
            self.lines.append(f"G0 Z{_fmt(-sign * depth)}")
        self.z = depth

    def dwell(self, ms: float, s_on: float | None = None):
        if ms <= 0:
            return
        if s_on is not None and s_on > 0:      # Cut Through: laser stays on (M4 is off while standing)
            back = self.mode
            self.lines.append(f"M3 S{_fmt(s_on)}")
            self.lines.append(f"G4 P{_fmt(ms / 1000.0)}")
            self.lines.append(f"{back or 'M4'} S0")
            self.s = 0
        else:
            self.beam_off()                    # a pause without "Cut Through" is dark, with M3 as well
            self.lines.append(f"G4 P{_fmt(ms / 1000.0)}")

    # ---- moves
    def rapid(self, x, y, g0: bool = True, feed: float | None = None):
        mx, my = self._check(x, y)
        if self.known and math.dist(self.pos, (x, y)) < 1e-9:
            return
        self.travel += math.dist(self.pos, (x, y))
        self.lines.append(f"G0 X{_fmt(mx)} Y{_fmt(my)}")
        self.pos = (x, y)
        self.known = True

    def cut_to(self, x, y, feed, s):
        mx, my = self._check(x, y)
        start = self.pos or (x, y)
        d = math.dist(start, (x, y))
        if d < 1e-6:
            return
        if s <= 0 and self.g0_overscan:
            self.travel += d
            self.lines.append(f"G0 X{_fmt(mx)} Y{_fmt(my)}")
            self.pos = (x, y)
            return
        parts = ["G1", f"X{_fmt(mx)}", f"Y{_fmt(my)}"]
        if s != self.s or self.emit_s:
            parts.append(f"S{_fmt(s)}")
            self.s = s
        if feed != self.feed:
            parts.append(f"F{_fmt(feed)}")
            self.feed = feed
        self.lines.append(" ".join(parts))
        if s > 0:
            self.cut += d
        else:
            self.travel += d
        self.pos = (x, y)


def layer_power(layer: Layer, opts: GcodeOptions, s_max: float | None = None) -> float:
    pct = min(layer.max_power, opts.max_power_cap)
    return float(round(max(0.0, pct) * (s_max if s_max is not None else opts.s_max) / 100.0))


# ============================================================== path helpers
def _unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    return (dx / L, dy / L) if L > 1e-12 else (1.0, 0.0)


def _outward(u, ccw: bool):
    """Normal pointing out of a closed path travelled in direction u."""
    return (u[1], -u[0]) if ccw else (-u[1], u[0])


def lead_points(pts: Polyline, closed: bool, layer: Layer, ending: bool) -> Polyline:
    """Lead-in (before pts[0]) or lead-out (after the last point) as a polyline."""
    L = layer.lead_length
    if L <= 0 or len(pts) < 2:
        return []
    ccw = signed_area(pts) > 0 if closed else True
    if not ending:
        p, u = pts[0], _unit(pts[0], pts[1])
    else:
        p, u = pts[-1], _unit(pts[-2], pts[-1])
    n = _outward(u, ccw)
    a = math.radians(layer.lead_angle)
    if layer.lead_style == "arc":
        if a < 0:
            n = (-n[0], -n[1])
        c = (p[0] + L * n[0], p[1] + L * n[1])
        k = 8
        out = []
        for i in range(k + 1):
            t = math.radians(90.0 * i / k)
            if not ending:     # from the far end of the arc towards p
                t = math.radians(90.0) - t
                d = (-n[0] * math.cos(t) - u[0] * math.sin(t), -n[1] * math.cos(t) - u[1] * math.sin(t))
            else:
                d = (-n[0] * math.cos(t) + u[0] * math.sin(t), -n[1] * math.cos(t) + u[1] * math.sin(t))
            out.append((c[0] + L * d[0], c[1] + L * d[1]))
        return out
    if not ending:
        d = (-u[0] * math.cos(a) + n[0] * math.sin(a), -u[1] * math.cos(a) + n[1] * math.sin(a))
        return [(p[0] + L * d[0], p[1] + L * d[1]), p]
    d = (u[0] * math.cos(a) + n[0] * math.sin(a), u[1] * math.cos(a) + n[1] * math.sin(a))
    return [p, (p[0] + L * d[0], p[1] + L * d[1])]


def arc_position(pts: Polyline, closed: bool, q) -> float:
    """Arc length of the point of the path nearest to q."""
    seq = list(pts) + ([pts[0]] if closed else [])
    best, at, acc = 1e18, 0.0, 0.0
    for a, b in zip(seq, seq[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2))
        d = math.dist(q, (a[0] + t * dx, a[1] + t * dy))
        if d < best:
            best, at = d, acc + t * math.sqrt(L2)
        acc += math.sqrt(L2)
    return at


def perforate(piece: Polyline, cut: float, skip: float) -> list[tuple[Polyline, bool]]:
    """Split a piece into alternating (burnt, True) and (skipped, False) pieces."""
    L = length(piece)
    if cut <= 0 or skip <= 0 or L <= 0:
        return [(piece, True)]
    out = []
    s, on = 0.0, True
    while s < L - 1e-9:
        e = min(L, s + (cut if on else skip))
        out.append((sub_path(piece, False, s, e), on))
        s, on = e, not on
    return out


def _scan_shift(dev, speed: float) -> float:
    if dev is None or not dev.scan_offset_enabled or not dev.scan_offsets:
        return 0.0
    rows = sorted((float(r[0]), float(r[1])) for r in dev.scan_offsets)
    if speed <= rows[0][0]:
        return rows[0][1]
    for (s0, v0), (s1, v1) in zip(rows, rows[1:]):
        if s0 <= speed <= s1:
            return v0 + (v1 - v0) * (speed - s0) / (s1 - s0)
    return rows[-1][1]


# ================================================================= generate
def job_shapes(doc: Document, opts: GcodeOptions) -> list:
    out = []
    for s in doc.shapes:
        lay = doc.layers.get(s.layer)
        if lay is None or not lay.output or getattr(lay, "is_tool", False):
            continue
        if opts.selection_only is not None and s.id not in opts.selection_only:
            continue
        out.append(s)
    return out


def job_offset(doc: Document, opts: GcodeOptions, shapes=None) -> tuple[float, float]:
    """Shift of the whole job for Start From = User Origin / Current Position."""
    if opts.registered_offset is not None:
        return opts.registered_offset
    if opts.start_from not in ("user", "current"):
        return (0.0, 0.0)
    target = opts.user_origin if opts.start_from == "user" else opts.current_pos
    if target is None:
        return (0.0, 0.0)
    dev = opts.device
    if dev is not None and getattr(dev, "pointer_offset", False):
        # red-dot pointer (Laser Offset): the job starts where the LASER must be so that it lands
        # where the dot is (offset = laser position - dot position, as measured in the setup)
        target = (target[0] + float(dev.pointer_x), target[1] + float(dev.pointer_y))
    shapes = job_shapes(doc, opts) if shapes is None else shapes
    if opts.selection_origin and opts.selection_only:
        shapes = [s for s in shapes if s.id in opts.selection_only]
    if not shapes:
        return (0.0, 0.0)
    bs = [s.bounds() for s in shapes]
    x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
    x1, y1 = max(b[2] for b in bs), max(b[3] for b in bs)
    fx, fy = opts.job_origin
    ax, ay = x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)
    return (target[0] - ax, target[1] - ay)


def _optimize_of(opts: GcodeOptions):
    if opts.optimize is not None:
        return opts.optimize
    if opts.device is not None:
        return opts.device.optimize
    from .device import OptimizeSettings
    return OptimizeSettings(corners=False)


def generate(doc: Document, opts: GcodeOptions | None = None) -> GcodeResult:
    opts = opts or GcodeOptions()
    dev = opts.device
    from .dialect import s_max_for
    s_max = s_max_for(dev) if dev is not None else opts.s_max
    W = dev.width if dev is not None else doc.width
    H = dev.height if dev is not None else doc.height
    opt = _optimize_of(opts)
    warnings: list[str] = []
    removed = 0.0
    skipped: list[str] = []

    shapes_all = job_shapes(doc, opts)
    offset = job_offset(doc, opts, shapes_all)

    # ---- out of bounds: leave shapes out or stop
    if opts.ignore_out_of_bounds:
        keep = []
        for s in shapes_all:
            b = s.bounds()
            x_bad = b[0] + offset[0] < -1e-6 or b[2] + offset[0] > W + 1e-6
            y_bad = b[1] + offset[1] < -1e-6 or b[3] + offset[1] > H + 1e-6
            if opts.free_machine_y:              # rotary on A: the axis that becomes A has no bed limit
                if dev is not None and dev.swap_xy:
                    x_bad = False
                else:
                    y_bad = False
            if x_bad or y_bad:
                skipped.append(s.id)
            else:
                keep.append(s)
        if skipped:
            warnings.append(f"{len(skipped)} Form(en) außerhalb des Arbeitsbereichs ausgelassen")
        shapes_all = keep
    shape_ids = {s.id for s in shapes_all}

    em = _Emitter(opts, doc, dev, offset, W, H)
    if dev is not None:
        start_code = [l for l in dev.start_gcode.splitlines() if l.strip()]
    else:
        start_code = list(opts.start)
    header_at = len(em.lines)
    em.lines.extend(start_code)
    em.set_mode(not opts.dynamic_power)

    # ---- layers (resolved) and their settings blocks
    layers = []
    for layer in doc.used_layers():
        if opts.rules is not None:
            layer, notes = resolve(layer, doc.thickness, opts.rules)
            warnings.extend(notes)
        layers.append(layer)
    layer_pos = {l.index: i for i, l in enumerate(layers)}
    by_index = {l.index: l for l in layers}

    group_rank: dict = {}
    for s in doc.shapes:
        if s.groups and s.groups[0] not in group_rank:
            group_rank[s.groups[0]] = len(group_rank)

    units = []     # (sort key, settings, sub index, shape)
    draw_pos = {s.id: i for i, s in enumerate(doc.shapes)}
    fill_bucket: dict = {}
    for s in doc.shapes:
        if s.id not in shape_ids or s.layer not in by_index:
            continue
        layer = by_index[s.layer]
        if not layer.output or getattr(layer, "is_tool", False):
            continue
        for k, st in enumerate(layer.settings_list()):
            if k > 0 and not st.sub_output:
                continue
            if opts.rules is not None and k > 0:
                st, _ = resolve(st, doc.thickness, opts.rules)
            key = []
            if opts.focus is not None:
                key.append(layer.action == "cut")       # engrave at surface focus first, then go deeper
            if opt.enabled:
                for o in opt.orders:
                    if o == "layer":
                        key += [layer_pos[layer.index], k]
                    elif o == "priority":
                        pr = s.params.get("priority", layer.priority)
                        key.append(pr if pr is not None else 0)
                    elif o == "group":
                        key.append(group_rank.get(s.groups[0], len(group_rank) + draw_pos[s.id])
                                   if s.groups else len(group_rank) + draw_pos[s.id])
                if "layer" not in opt.orders:
                    key += [layer_pos[layer.index], k]   # never mix two settings in one run
                key.append(0)
            elif st.mode == "fill" and st.fill_group in ("all", "groups"):
                # fill grouping holds without optimization too: the shapes of one layer
                # (or one group) burn together, where the first of them is in the drawing
                g = s.groups[0] if (st.fill_group == "groups" and s.groups) else (
                    None if st.fill_group == "all" else ("shape", s.id))
                key += [fill_bucket.setdefault((layer.index, k, g), draw_pos[s.id]), k]
            else:
                key += [draw_pos[s.id], k]
            units.append((tuple(key), st, k, s))
    units.sort(key=lambda u: u[0])

    # consecutive units with the same key form one run
    runs: list[tuple[Layer, list]] = []
    parts: list[tuple] = []        # per run: which layer and sub-layer
    last = None
    for key, st, k, s in units:
        if key != last:
            runs.append((st, []))
            parts.append((s.layer, k))
            last = key
        runs[-1][1].append(s)

    pos0 = (0.0, 0.0)
    if opts.start_from == "current" and opts.current_pos is not None:
        pos0 = (opts.current_pos[0] - offset[0], opts.current_pos[1] - offset[1])
    em.pos = pos0
    em_pos = pos0
    current_label = None
    air_used = False
    noted: list[tuple] = []        # (name, part, run, first line, line behind) of every pass
    for run, (st, shapes) in enumerate(runs):
        if st.max_power > opts.max_power_cap:
            warnings.append(f"{st.label}: Leistung auf {opts.max_power_cap:g} % begrenzt")
        if st.speed <= 0:
            warnings.append(f"{st.label}: Tempo 0, Ebene übersprungen")
            continue
        power = layer_power(st, opts, s_max)
        if st.pause_power > opts.max_power_cap:         # the pause that burns through obeys the same cap
            st = replace(st, pause_power=opts.max_power_cap)
        smin = float(round(min(st.min_power, st.max_power, opts.max_power_cap)
                           * (s_max if s_max is not None else opts.s_max) / 100.0))
        paths: list[_Path] = []
        bitmaps = [s for s in shapes if s.kind == "bitmap"] if st.mode == "image" else []
        if st.mode != "image" and any(s.kind == "bitmap" for s in shapes):
            warnings.append(f"{st.label}: Bilder auf einer Ebene im Modus {st.mode} werden nicht ausgegeben "
                            f"(Modus Image wählen)")
        for s in shapes:
            if s.kind == "bitmap":
                continue
            for p, c in s.polylines(opts.tol):
                if len(p) >= 2:
                    paths.append(_Path(list(p), c, s))
        if st.mode == "image":


            if any(not p.closed for p in paths):
                warnings.append(f"{st.label}: offene Linien auf einer Bild-Ebene werden nicht ausgegeben")
            paths = [p for p in paths if p.closed]
            if paths:
                warnings.append(f"{st.label}: Formen auf einer Bild-Ebene werden wie „Fläche füllen“ gelasert")
            if not bitmaps and not paths:
                continue
        elif not paths:
            continue
        label = f"; {st.label} {st.name}".rstrip() + (f" / {st.sub_name}" if st.sub_name else "")
        if not st.air:
            em.set_air(False)                       # M9 before a layer without air
        if label != current_label:
            em.lines.append(label)
            current_label = label
        em.set_air(bool(st.air))
        air_used = air_used or bool(st.air and dev is not None)
        em.set_mode(st.constant_power or not opts.dynamic_power or (opts.line_constant_power and st.mode == "line"))
        if st.mode == "line":
            raw = [(p.pts, p.closed) for p in paths]
            depth = nesting_depth(raw)
            kerfed = apply_kerf(raw, st.kerf, depth)
            for p, (pts, c), d in zip(paths, kerfed, depth):
                p.pts, p.closed, p.depth = list(pts), c, d
            if opts.remove_overlaps or (opt.enabled and opt.remove_overlaps):
                grid = max(0.005, opt.overlap_distance) if opt.enabled else 0.02
                kept, gone = remove_overlaps([(p.pts, p.closed) for p in paths], grid)
                removed += gone
                if gone > 1e-9:
                    owner = {(round(q.pts[0][0], 6), round(q.pts[0][1], 6), len(q.pts)): q.shape for q in paths}
                    paths = [_Path(list(pts), c, owner.get((round(pts[0][0], 6), round(pts[0][1], 6), len(pts))), 0)
                             for pts, c in kept]
                for p, d in zip(paths, nesting_depth([(p.pts, p.closed) for p in paths])):
                    p.depth = d
        elif st.mode == "fill":
            if any(not p.closed for p in paths):
                warnings.append(f"{st.label}: offene Formen werden bei Fill nicht gefüllt")
        elif st.mode == "offset":
            paths = offset_fill_paths(paths, st.interval)
            if not paths:
                continue
        # ---- passes and Z
        n = max(1, st.passes)
        depths: list[float | None] = [None] * n
        if opts.focus is not None:
            base, notes = pass_depths(st, doc.thickness, opts.focus)
            warnings.extend(notes)
            depths = [b + st.z_offset + k * st.z_step for k, b in enumerate(base)]
            lim = opts.focus.max_depth
            if max(depths) > lim + 1e-9:
                warnings.append(f"{st.label}: Z-Versatz würde den Taststift aufsetzen lassen, auf "
                                f"{lim:.2f} mm begrenzt")
            depths = [round(min(d, lim), 3) for d in depths]
        elif dev is not None and dev.enable_z:
            depths = [st.z_offset + k * st.z_step for k in range(n)]
        elif abs(st.z_offset) > 1e-9 or abs(st.z_step) > 1e-9:
            warnings.append(f"{st.label}: Z Offset/Z step ohne Wirkung, weil die Z-Achse im Gerät aus ist")
        for k, dz in enumerate(depths):
            if noted and noted[-1][4] is None:
                noted[-1][4] = len(em.lines)
            noted.append([label[2:], parts[run], run, len(em.lines), None])
            if dz is not None:
                em.set_z(dz, force=(k == 0 and dev is not None and not dev.optimize_z))
            last_pass = k == n - 1
            ang = st.angle + k * st.angle_increment
            if st.mode == "image":
                if bitmaps:
                    _emit_image(em, st, bitmaps, power, smin, ang, warnings)
                if paths:
                    _emit_fill(em, st, paths, power, doc, offset, W, ang, opt, smin)
                continue
            if st.mode in ("line", "offset"):
                ordered = order_items(paths, em.pos or em_pos, opt)
                for p in ordered:
                    ps = float(p.shape.params.get("power_scale", 100.0)) if p.shape is not None else 100.0
                    if ps != 100.0:      # Power Scale: between Min and Max Power of the layer
                        smin = min(st.min_power, st.max_power, opts.max_power_cap) * (s_max if s_max is not None else opts.s_max) / 100.0
                        pw = float(round(smin + (power - smin) * max(0.0, min(ps, 100.0)) / 100.0))
                    else:
                        pw = power
                    _emit_line_path(em, st, p, pw, last_pass, opt)
            else:
                _emit_fill(em, st, paths, power, doc, offset, W, ang, opt, smin)
                if st.crosshatch:
                    _emit_fill(em, st, paths, power, doc, offset, W, ang + 90.0, opt, smin)
        noted[-1][4] = len(em.lines)
    if opts.focus is not None:
        em.set_z(0.0)   # back to surface focus
    elif dev is not None and dev.enable_z and abs(em.z) > 1e-9:
        em.set_z(0.0)
    # ---- end
    if dev is not None:
        shut_air = (em.air or air_used) and (dev.air_command or "").strip().lower() != "none"
        if shut_air:
            em.beam_off()
        em.lines.append("M5 S0")
        if shut_air:
            em.lines.append("M9")
            em.air = False
        finish = (dev.finish_x, dev.finish_y) if dev.return_to_finish else (
            (0.0, 0.0) if opts.return_to_origin else None)
        if finish is not None:
            _rapid_machine(em, *finish)
        em.lines.extend(l for l in dev.end_gcode.splitlines() if l.strip())
    else:
        em.lines.extend(opts.end)
        if not any(l.replace(" ", "").startswith("M5") for l in opts.end):
            em.lines.append("M5 S0")
        if opts.return_to_origin:
            _rapid_machine(em, 0.0, 0.0)
    b = (min(em.xs), min(em.ys), max(em.xs), max(em.ys)) if em.xs else None
    hdr = []
    if opts.header:
        hdr = ["; AxolBeam", f"; {_dt.datetime.now():%Y-%m-%d %H:%M}"]
        if dev is not None:
            hdr.append(f"; Device: {dev.name}")
        if b is not None:
            hdr.append(f"; Bounds: X{_fmt(b[0])} Y{_fmt(b[1])} to X{_fmt(b[2])} Y{_fmt(b[3])}")
        hdr.append(f"; Start From: {opts.start_from}")
        em.lines[header_at:header_at] = hdr
    kin = dev.kinematics() if dev is not None else opts.kinematics
    moves = parse_moves(em.lines, kin)
    seconds = sum(plan_times(moves, kin))
    passes = _passes(em.lines, moves, noted, len(hdr))
    s_top = 1.0 if getattr(dev, "firmware", "") == "smoothie" else (s_max if s_max is not None else opts.s_max)
    if dev is not None:
        from .dialect import adapt
        em.lines = adapt(em.lines, dev)
        from .units import device_inch, to_inch_lines
        if device_inch(dev):            # Device Units = Imperial: the device expects G20 and inches
            em.lines = to_inch_lines(em.lines)
    if em.tab_lost:
        warnings.append("Brücken von Hand, die nicht mehr auf ihrer Kontur liegen (Form geändert), "
                        "wurden weggelassen: mit Add Tabs neu setzen")
    res = GcodeResult(em.lines, em.cut, em.travel, seconds, warnings, b, removed, offset, skipped, passes, _own_codes(dev), s_top)
    return res


# own commands that neither move the head nor set a power: air, a wait, and the modes every job starts with
_HARMLESS = re.compile(r"(?:M0*[789]|G4P[\d.]+|G0*17|G21|G54|G90|G94|M0*5|S0+)+")


def absolute_z(lines) -> bool:
    """Does this job drive Z to a height of its own instead of by an amount? Read in the finished lines, so that the
    own start and end commands of the device count as well."""
    absolute = True                                 # unknown before the first G90/G91: the careful answer
    for line in lines:
        s = re.sub(r"\(.*?\)|;.*", "", str(line)).upper().replace(" ", "")
        g = {float(v) for v in re.findall(r"G(\d+(?:\.\d+)?)", s)}
        here = 91.0 not in g and (absolute or 90.0 in g)
        if not s.startswith("$"):                   # a jog keeps its mode to itself
            absolute = here
        if g & {28.0, 30.0} or "Z" in s and (here or 53.0 in g) and not s.startswith("$H") and not g & {10.0, 92.0}:
            return True
    return False


_OWN = ("cmd_laser_on", "cmd_laser_off", "cmd_air_on", "cmd_air_off", "start_gcode", "end_gcode")


def own_z(dev) -> bool:
    ""
    for line in "\n".join(str(getattr(dev, k, "") or "") for k in _OWN).splitlines():
        s = "".join(re.sub(r"\(.*?\)|;.*", "", line).upper().split())      # tabs, too: the driver takes them out
        if "Z" in s or s.startswith("$H") or {float(v) for v in re.findall(r"G(\d+(?:\.\d+)?)", s)} & {28.0, 30.0}:
            return True
    return False


def _own_codes(dev) -> bool:
    """Do the own commands of the device hold anything but the few harmless ones? Then the finished lines do not tell
    any more what belongs to which layer, and nothing is guessed."""
    codes = "\n".join(str(getattr(dev, k, "") or "") for k in _OWN)
    lines = (re.sub(r"\s+", "", x.split(";")[0]).upper() for x in codes.splitlines())
    return any(x and not _HARMLESS.fullmatch(x) for x in lines)


def _passes(lines, moves, noted, shift: int) -> list[Pass]:
    """The noted line ranges as move numbers: those stay the same when the lines are put into another dialect."""
    from bisect import bisect_left
    at = [m.line for m in moves]
    out = []
    for name, part, run, a, b in noted:
        a, b = a + shift, b + shift
        pauses = tuple((bisect_left(at, i), float(lines[i][4:])) for i in range(a, b)
                       if lines[i].startswith("M3 S") and float(lines[i][4:]) > 0)
        out.append(Pass(name, part, run, bisect_left(at, a), bisect_left(at, b), pauses))
    return out


def burnt_values(r: GcodeResult, from_move: int | None = None) -> list[tuple[str, float, float, float, float, int]]:
    """What the finished lines burn, per layer and sub-layer in their order: (name, lowest power %, highest power %,
    lowest mm/min, highest mm/min, passes). from_move: only what start_here() leaves of the job. Not for a job with
    r.own_codes: empty."""
    if r.own_codes:
        return []
    moves = parse_moves(r.lines, Kinematics(max_rate=math.inf))         # the speed as it is written
    start = from_move or 0
    found: dict[tuple, dict] = {}
    for p in r.passes:
        burn = [m for m in moves[max(p.first, start):p.end] if m.burning]
        s = [m.power for m in burn] + [v for i, v in p.pauses if i > start or not start]
        if not s:
            continue
        f = found.setdefault(p.part, {"name": p.name, "s": [], "f": [], "runs": {}})
        f["s"] += [min(s), max(s)]
        if burn:
            f["f"] += [min(m.feed for m in burn), max(m.feed for m in burn)]
        f["runs"][p.run] = f["runs"].get(p.run, 0) + 1
    top = r.s_top / 100.0
    return [(f["name"], min(f["s"]) / top, max(f["s"]) / top, min(f["f"] or [0.0]), max(f["f"] or [0.0]),
             max(f["runs"].values())) for f in found.values()]


def job_overhang(doc: Document, opts: GcodeOptions) -> dict[str, float]:
    """How far the whole job (with lead-ins, kerf, overscan) leaves the work area, in mm
    per side of the machine: {"X-": .., "X+": .., "Y-": .., "Y+": ..}, only sides
    that overhang. Empty when the job fits."""
    o = replace(opts, check_bounds=False, ignore_out_of_bounds=False, header=False)
    r = generate(doc, o)
    out: dict[str, float] = {}
    if r.bounds is None:
        return out
    dev = opts.device
    W = dev.width if dev is not None else doc.width
    H = dev.height if dev is not None else doc.height
    lim_w, lim_h = (H, W) if (dev is not None and dev.swap_xy) else (W, H)
    x0, y0, x1, y1 = r.bounds
    sides = {"X-": -x0, "X+": x1 - lim_w}
    if not opts.free_machine_y:
        sides.update({"Y-": -y0, "Y+": y1 - lim_h})
    for k, v in sides.items():
        if v > 1e-3:
            out[k] = v
    return out


def overhang_text(over: dict[str, float]) -> str:
    """German message for job_overhang(): "Auftrag passt nicht ins Bett: 93,8 mm über den Rand (X+ 93,8 mm)"."""
    if not over:
        return ""
    worst = max(over.values())
    parts = ", ".join(f"{k} {v:.1f} mm".replace(".", ",") for k, v in over.items())
    return f"Auftrag passt nicht ins Bett: {worst:.1f}".replace(".", ",") + f" mm über den Rand ({parts})"


def _rapid_machine(em: _Emitter, mx: float, my: float):
    """Rapid to a point given in machine coordinates (finish position)."""
    lim_w, lim_h = em.W, em.H
    y_ok = em.o.free_machine_y or -1e-6 <= my <= lim_h + 1e-6
    if not (-1e-6 <= mx <= lim_w + 1e-6 and y_ok) and em.o.check_bounds:
        raise OutOfBounds(f"Endposition X{mx:.2f} Y{my:.2f} liegt außerhalb des Arbeitsbereichs")
    em.lines.append(f"G0 X{_fmt(mx)} Y{_fmt(my)}")
    em.xs.append(mx)
    em.ys.append(my)


def _emit_line_path(em: _Emitter, st: Layer, p: _Path, power: float, last_pass: bool, opt):
    pts, closed = p.pts, p.closed
    manual = (p.shape.params.get("tabs") if p.shape is not None else None) or []
    if not st.tabs:       # the layer switch rules: Tabs off = no gaps at all, also none set by hand
        manual = []
    if manual:            # Add Tabs (by hand): gaps where the user put them, near this outline
        cs = []
        a_, b_, c_, d_, e_, f_ = p.shape.xform          # tabs are stored in the shape's own coordinates
        for q in manual:
            pos, d = _arc_near(pts, closed, (a_ * q[0] + c_ * q[1] + e_, b_ * q[0] + d_ * q[1] + f_))
            if d <= max(2.0, st.kerf * 2):
                cs.append(pos)
        lost = len(manual) - len(cs)
        if lost > 0 and hasattr(em, "tab_lost"):
            em.tab_lost += lost
        manual = cs
    tab_on = st.tabs and not st.tab_manual and closed and (p.depth == 0 or not st.tab_skip_inner)
    if manual:
        pieces = split_tabs_at(pts, closed, st.tab_size if st.tab_size > 0 else 0.5, manual)
    elif tab_on:
        count = st.tab_count
        if st.tab_max > 0:
            count = min(count, st.tab_max) if st.tab_spacing <= 0 else count
        pieces = split_tabs(pts, True, st.tab_size, count, st.tab_spacing)
        if st.tab_max > 0 and len(pieces) > st.tab_max + 1:
            pieces = split_tabs(pts, True, st.tab_size, st.tab_max, 0.0)
    elif closed:
        pieces = [with_overcut(pts, st.overcut if last_pass else 0.0)]
    else:
        pieces = [list(pts)]
    lead_in = lead_points(pieces[0], closed, st, False) if st.lead_in else []
    lead_out = lead_points(pieces[-1], closed, st, True) if st.lead_out else []
    first = lead_in[0] if lead_in else pieces[0][0]
    if opt is not None and opt.enabled and opt.hide_backlash:
        bx, by = first[0] - 0.5, first[1] - 0.5
        try:
            em._check(bx, by)
            em.xs.pop(), em.ys.pop()
            em.rapid(bx, by)
        except OutOfBounds:
            pass
    em.rapid(*first)
    for q in lead_in[1:]:
        em.cut_to(*q, st.speed, power)
    pause_s = st.pause_power * (power / max(st.max_power, 1e-9)) if st.pause_power > 0 else power
    if st.start_pause > 0:
        em.dwell(st.start_pause, pause_s if st.start_through else None)
    tab_s = float(round(power * st.tab_power / 100.0))
    for i, piece in enumerate(pieces):
        if i > 0:
            if tab_s > 0:                              # burn the tab weaker, along the outline
                s0, s1 = arc_position(pts, closed, pieces[i - 1][-1]), arc_position(pts, closed, piece[0])
                if s1 < s0:
                    s1 += length(pts, closed)
                gap = sub_path(pts + pts if closed else pts, False, s0, s1) if closed else sub_path(pts, False, s0, s1)
                for q in gap[1:]:
                    em.cut_to(*q, st.speed, tab_s)
            em.cut_to(*piece[0], st.speed, tab_s)      # across a tab
        else:
            em.cut_to(*piece[0], st.speed, 0)
        segs = perforate(piece, st.perf_cut, st.perf_skip) if st.perforation else [(piece, True)]
        for seg, on in segs:
            for q in seg[1:]:
                em.cut_to(*q, st.speed, power if on else 0)
    if tab_s > 0 and closed and (manual or tab_on) and \
            math.dist(pieces[-1][-1], pieces[0][0]) > 1e-6:
        # the tab that closes the outline (between the last piece and the start) burns weaker too
        s0, s1 = arc_position(pts, closed, pieces[-1][-1]), arc_position(pts, closed, pieces[0][0])
        if s1 < s0:
            s1 += length(pts, closed)
        for q in sub_path(pts + pts, False, s0, s1)[1:]:
            em.cut_to(*q, st.speed, tab_s)
    for q in lead_out[1:]:
        em.cut_to(*q, st.speed, power)
    if st.end_pause > 0:
        em.dwell(st.end_pause, pause_s if st.end_through else None)


def _frame(angle):
    c, s_ = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    to = (lambda x, y: (x * c + y * s_, -x * s_ + y * c))         # world -> scan frame
    back = (lambda u, v: (u * c - v * s_, u * s_ + v * c))        # scan frame -> world
    return to, back


def _fill_groups(st, paths):
    closed = [p for p in paths if p.closed and len(p.pts) >= 3]
    if st.fill_group == "individual":
        out, seen = [], {}
        for p in closed:
            key = id(p.shape)
            if key not in seen:
                seen[key] = len(out)
                out.append([])
            out[seen[key]].append(p.pts)
        return out
    if st.fill_group == "groups":
        out, seen = [], {}
        for p in closed:
            sh = p.shape
            key = sh.groups[0] if sh is not None and sh.groups else id(sh)
            if key not in seen:
                seen[key] = len(out)
                out.append([])
            out[seen[key]].append(p.pts)
        return out
    return [[p.pts for p in closed]] if closed else []


def _rows_backwards(angle: float) -> bool:
    """Steep scan angles (about 90°/270°): the rows must still go from left to right,
    as in the reference program; the scan frame would step them from right to left."""
    a = math.radians(angle)
    return abs(math.cos(a)) < 0.5 and math.sin(a) > 0


# Joint fill rows reach across an empty stretch only up to this much beyond the
# two overscans; farther apart, the pieces become their own row blocks.
FILL_LINK_MM = 1.0


def _band_extent(poly: Polyline, y0: float, y1: float):
    """Smallest and largest x of a closed outline between y0 and y1."""
    lo, hi = math.inf, -math.inf
    m = len(poly)
    for k in range(m):
        xa, ya = poly[k]
        xb, yb = poly[(k + 1) % m]
        if max(ya, yb) < y0 or min(ya, yb) > y1:
            continue
        if abs(yb - ya) < 1e-12:
            xs = (xa, xb)
        else:
            ta = min(max((y0 - ya) / (yb - ya), 0.0), 1.0)
            tb = min(max((y1 - ya) / (yb - ya), 0.0), 1.0)
            xs = (xa + ta * (xb - xa), xa + tb * (xb - xa))
        lo, hi = min(lo, *xs), max(hi, *xs)
    return None if lo > hi else (lo, hi)


def _fill_clusters(polys: list[Polyline], link: float) -> list[list[Polyline]]:
    """Split the outlines of one fill group into blocks that are worth scanning
    row by row together: outlines whose boxes overlap, or that share rows and sit
    at most `link` apart along the row. A hole or an outline inside another always
    has its box inside the other's box, so the even-odd fill of every block stays
    the same as for the whole group."""
    n = len(polys)
    if n <= 1:
        return [polys] if polys else []
    boxes = [_bbox(p) for p in polys]
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    active: list[int] = []
    for i in sorted(range(n), key=lambda k: boxes[k][0]):
        x0, y0, x1, y1 = boxes[i]
        active = [j for j in active if boxes[j][2] + link >= x0]
        for j in active:
            bj = boxes[j]
            if not (bj[1] <= y1 and y0 <= bj[3]):
                continue
            ri, rj = find(i), find(j)
            if ri == rj:
                continue
            inside = (bj[0] <= x0 and x1 <= bj[2] and bj[1] <= y0 and y1 <= bj[3]) or (
                x0 <= bj[0] and bj[2] <= x1 and y0 <= bj[1] and bj[3] <= y1)
            if not inside and (bj[2] >= x0 - link):
                # boxes only overlap partly: look at the two outlines in the shared rows
                lo_y, hi_y = max(y0, bj[1]), min(y1, bj[3])
                ei, ej = _band_extent(polys[i], lo_y, hi_y), _band_extent(polys[j], lo_y, hi_y)
                if ei is None or ej is None or ei[0] > ej[1] + link or ej[0] > ei[1] + link:
                    continue
            parent[ri] = rj
        active.append(i)
    out: dict[int, list[Polyline]] = {}
    for i in range(n):
        out.setdefault(find(i), []).append(polys[i])
    return list(out.values())


def _ramp_edges(polys: list[Polyline], outer: bool) -> list[tuple[float, float, float, float]]:
    """Edges that slope for Ramp Length: the outlines of holes (odd nesting depth);
    with Ramp Outer Edge also the outer outlines."""
    depth = nesting_depth([(p, True) for p in polys])
    out = []
    for poly, d in zip(polys, depth):
        if d % 2 == 0 and not outer:
            continue
        m = len(poly)
        for i in range(m):
            (xa, ya), (xb, yb) = poly[i], poly[(i + 1) % m]
            out.append((xa, ya, xb, yb))
    return out


def _edge_dist(x: float, y: float, edges) -> float:
    best = math.inf
    for xa, ya, xb, yb in edges:
        dx, dy = xb - xa, yb - ya
        L = dx * dx + dy * dy
        t = 0.0 if L <= 1e-18 else max(0.0, min(1.0, ((x - xa) * dx + (y - ya) * dy) / L))
        d = math.hypot(x - (xa + t * dx), y - (ya + t * dy))
        if d < best:
            best = d
    return best


def ramp_pieces(a: float, b: float, v: float, edges, ramp: float, power: float, smin: float) -> list[tuple[float, float]]:
    """Ramp Length: the laser power of one row stretch a..b (scan frame, a < b) slopes from Min
    Power at an edge to full power `ramp` mm away from it. Returns [(end_u, S), ...] ascending."""
    near = [e for e in edges if min(e[1], e[3]) - ramp <= v <= max(e[1], e[3]) + ramp] if edges else []
    if ramp <= 1e-9 or not near or power <= smin:
        return [(b, power)]
    step = max(ramp / 6.0, 0.02)
    n = max(1, int(math.ceil((b - a) / step)))
    out: list[tuple[float, float]] = []
    for k in range(n):
        u0, u1 = a + (b - a) * k / n, a + (b - a) * (k + 1) / n
        d = _edge_dist((u0 + u1) / 2.0, v, near)
        sv = float(round(smin + (power - smin) * min(1.0, d / ramp)))
        if out and out[-1][1] == sv:
            out[-1] = (u1, sv)
        else:
            out.append((u1, sv))
    return out


def _flood_order(lines, ends_of):
    """Flood Fill: rows are not run one after the other across the whole job; each stretch
    is followed by an overlapping stretch of the next (or previous) row, so the head
    reverses at the end of a stretch instead of crossing blank space. When no neighbour is left,
    the nearest unvisited stretch comes next. Returns [(v, a, b, forward), ...]."""
    segs = [(ri, v, a, b) for ri, (v, ss) in enumerate(lines) for a, b in ss]
    if not segs:
        return []
    rows: dict[int, list[int]] = {}
    for i, (ri, _, _, _) in enumerate(segs):
        rows.setdefault(ri, []).append(i)
    done = [False] * len(segs)
    cur = 0
    fwd = True
    out = []
    left = len(segs)
    pos = None
    while True:
        ri, v, a, b = segs[cur]
        done[cur] = True
        left -= 1
        out.append((v, a, b, fwd))
        pos = (b if fwd else a, v)
        if left == 0:
            break
        best = None
        for rj in (ri + 1, ri - 1):
            for j in rows.get(rj, ()):
                if done[j]:
                    continue
                _, v2, a2, b2 = segs[j]
                if a2 > b + 1e-9 or b2 < a - 1e-9:
                    continue
                for f2, e in ((True, a2), (False, b2)):
                    d = abs(e - pos[0]) + abs(v2 - pos[1])
                    if best is None or d < best[0]:
                        best = (d, j, f2)
            if best is not None:
                break
        if best is None:
            for j in range(len(segs)):
                if done[j]:
                    continue
                _, v2, a2, b2 = segs[j]
                for f2, e in ((True, a2), (False, b2)):
                    d = math.hypot(e - pos[0], v2 - pos[1])
                    if best is None or d < best[0]:
                        best = (d, j, f2)
        _, cur, fwd = best
    return out


def _emit_fill(em: _Emitter, st: Layer, paths: list[_Path], power: float, doc, offset, W, angle: float = 0.0,
               opt=None, smin: float = 0.0):
    """Fill: scan lines at Line Interval along the scan angle, overscan in mm from
    the percentage, every reverse line moved by the scanning offset.

    "Fill All Shapes at Once" / "Fill Groups Together" scan the shapes of a group
    in shared rows; outlines far apart along the row become separate row blocks,
    and inside a block an empty stretch longer than both overscans is skipped at
    rapid speed. Blocks follow each other nearest first (with optimization on,
    each block also starts at its nearest corner)."""
    from .document import overscan_mm
    over = overscan_mm(st)
    lo, hi = -offset[0], W - offset[0]
    dev = em.dev
    shift = _scan_shift(dev, st.speed)
    fast = dev is not None and dev.fast_whitespace
    to, back = _frame(angle)
    straight = abs(angle % 360.0) < 1e-9
    link = 2.0 * over + FILL_LINK_MM
    corners = bool(opt is not None and opt.enabled and opt.reduce_travel)

    def ends(segs, fwd):
        sh = 0.0 if fwd else shift
        umin, umax = segs[0][0] + sh - over, segs[-1][1] + sh + over
        if straight:
            umin, umax = max(lo, umin), min(hi, umax)
        return umin, umax

    def variants(lines):
        """(rows reversed, first row forward, start point, end point)"""
        out = []
        for rev in ((False, True) if corners else (False,)):
            rows = lines[::-1] if rev else lines
            for f0 in ((True, False) if (corners and st.bidirectional) else (True,)):
                v0, s0 = rows[0]
                a, b = ends(s0, f0)
                start = back(a if f0 else b, v0)
                f1 = f0 if (not st.bidirectional or len(rows) % 2 == 1) else not f0
                v1, s1 = rows[-1]
                a, b = ends(s1, f1)
                end = back(b if f1 else a, v1)
                out.append((rev, f0, start, end))
        return out

    ramp = max(0.0, st.ramp_length)
    smin = min(smin, power)

    def burn(a0, b0, v, fwd, sh, edges):
        """Engrave the stretch a0..b0 (before the scanning offset); with a ramp, in steps of power."""
        if ramp <= 1e-9 or not edges:
            em.cut_to(*back((b0 if fwd else a0) + sh, v), st.speed, power)
            return
        pcs = ramp_pieces(a0, b0, v, edges, ramp, power, smin)
        starts = [a0] + [e for e, _ in pcs[:-1]]
        if fwd:
            for e, sv in pcs:
                em.cut_to(*back(e + sh, v), st.speed, sv)
        else:
            for (e, sv), st0 in reversed(list(zip(pcs, starts))):
                em.cut_to(*back(st0 + sh, v), st.speed, sv)

    def flood(lines, edges):
        for v, a0, b0, fwd in _flood_order(lines, None):
            sh = 0.0 if fwd else shift
            u_in = (a0 + sh - over) if fwd else (b0 + sh + over)
            u_out = (b0 + sh + over) if fwd else (a0 + sh - over)
            if straight:
                u_in, u_out = max(lo, min(hi, u_in)), max(lo, min(hi, u_out))
            start = back(u_in, v)
            if em.known and math.dist(em.pos, start) <= 2.0 * over + 2.0 * st.interval + 1e-6:
                em.cut_to(*start, st.speed, 0)
            else:
                em.rapid(*start)
            em.cut_to(*back((a0 if fwd else b0) + sh, v), st.speed, 0)
            burn(a0, b0, v, fwd, sh, edges)
            em.cut_to(*back(u_out, v), st.speed, 0)

    groups = []
    for polys in _fill_groups(st, paths):
        rpolys = [[to(x, y) for x, y in poly] for poly in polys]
        blocks = []
        for cl in _fill_clusters(rpolys, link):
            lines = list(scanlines(cl, st.interval))
            if not lines:
                continue
            if _rows_backwards(angle):
                lines.reverse()
            edges = _ramp_edges(cl, st.ramp_outer) if st.ramp_length > 1e-9 else None
            blocks.append((lines, variants(lines), edges))
        if blocks:
            groups.append(blocks)
    if corners:                                   # optimization: blocks of all groups, nearest first
        groups = [[b for g in groups for b in g]]

    for blocks in groups:
        rest = list(range(len(blocks)))
        while rest:
            pos = em.pos
            best = None
            for bi in rest:
                for var in blocks[bi][1]:
                    d = (var[2][0] - pos[0]) ** 2 + (var[2][1] - pos[1]) ** 2
                    if best is None or d < best[0]:
                        best = (d, bi, var)
            _, bi, (rev, fwd, _, _) = best
            rest.remove(bi)
            lines = blocks[bi][0]
            edges = blocks[bi][2]
            if st.flood_fill:
                flood(lines, edges)
                continue
            rows = lines[::-1] if rev else lines
            for v, segs in rows:
                sh = 0.0 if fwd else shift
                umin, umax = ends(segs, fwd)
                segs = [(a + sh, b + sh) for a, b in segs]
                order = segs if fwd else [(b, a) for a, b in reversed(segs)]
                d = 1.0 if fwd else -1.0
                em.rapid(*back(umin if fwd else umax, v))
                prev_end = None
                for a, b in order:
                    if prev_end is not None and abs(a - prev_end) > 2 * over + 1e-6:
                        if fast:
                            em.cut_to(*back(a, v), dev.fast_whitespace_speed, 0)
                        else:                    # leave with overscan, skip the gap at rapid, come back in
                            em.cut_to(*back(prev_end + d * over, v), st.speed, 0)
                            em.rapid(*back(a - d * over, v))
                            em.cut_to(*back(a, v), st.speed, 0)
                    else:
                        em.cut_to(*back(a, v), st.speed, 0)
                    burn(min(a, b) - sh, max(a, b) - sh, v, fwd, sh, edges)
                    prev_end = b
                em.cut_to(*back(umax if fwd else umin, v), st.speed, 0)
                if st.bidirectional:
                    fwd = not fwd


def offset_fill_paths(paths: list[_Path], interval: float) -> list[_Path]:
    """Offset Fill: rings parallel to the outline, inward every Line Interval
    (the first half an interval inside)."""
    from . import geom
    closed = [p for p in paths if p.closed and len(p.pts) >= 3]
    if not closed or interval <= 0:
        return []
    subs = [geom.polyline_to_subpath(p.pts, True) for p in closed]
    owner = closed[0].shape
    out, d = [], interval / 2.0
    for _ in range(100000):
        rings = geom.offset(subs, d, "inward", "round", tol=min(0.01, interval / 10))
        if not rings:
            break
        for r in rings:
            from .curves import flatten
            pts, c = flatten(r, min(0.02, interval / 5))
            if len(pts) >= 3:
                out.append(_Path(list(pts), True, owner))
        d += interval
    return out


def _emit_image(em: _Emitter, st: Layer, bitmaps, power: float, smin: float, angle: float, warnings):
    """Raster rows of the images: one run forward or back per row with burnt dots;
    gaps inside a row at S0, overscan at S0 (G0 when the device says so);
    grayscale scales S between Min and Max Power per dot."""
    from . import raster
    from .document import overscan_mm
    over = overscan_mm(st)
    shift = _scan_shift(em.dev, st.speed)
    mode = "threshold" if st.pass_through else st.image_mode
    gray = mode == "grayscale"
    for bm in bitmaps:
        step = st.interval
        if st.pass_through:            # the pixels go out as they are: one row per pixel row
            g0 = raster.decode(bm.params)
            if g0 is not None and g0.shape[0] > 0:
                step = float(bm.params["h"]) / g0.shape[0]
        dw = min(max(st.dot_width, 0.0), step * 0.9)
        grid = raster.burn_grid(bm, step, mode, angle, st.negative, st.cells_per_inch, st.halftone_angle)
        if grid is None:
            warnings.append(f"{st.label}: Bild nicht lesbar, übersprungen")
            continue
        fwd = True
        rows = range(grid.burn.shape[0])
        for r in (reversed(rows) if _rows_backwards(angle) else rows):
            runs = raster.row_runs(grid.burn[r], gray)
            if not runs:
                continue
            v = grid.y0 + (r + 0.5) * grid.step
            segs = []
            for k0, k1, amt in runs:
                ua, ub = grid.x0 + k0 * grid.step + dw / 2, grid.x0 + k1 * grid.step - dw / 2
                if ub - ua > 1e-6:
                    segs.append((ua, ub, smin + (power - smin) * amt if gray else power))
            if not segs:
                continue
            sh = 0.0 if fwd else shift
            segs = [(a + sh, b + sh, p) for a, b, p in segs]
            umin, umax = segs[0][0] - over, segs[-1][1] + over
            to_w = grid.to_world
            if fwd:
                em.rapid(*to_w(umin, v))
                for a, b, p in segs:
                    em.cut_to(*to_w(a, v), st.speed, 0)
                    em.cut_to(*to_w(b, v), st.speed, float(round(p)))
                em.cut_to(*to_w(umax, v), st.speed, 0)
            else:
                em.rapid(*to_w(umax, v))
                for a, b, p in reversed(segs):
                    em.cut_to(*to_w(b, v), st.speed, 0)
                    em.cut_to(*to_w(a, v), st.speed, float(round(p)))
                em.cut_to(*to_w(umin, v), st.speed, 0)
            if st.bidirectional:
                fwd = not fwd


# =========================================================== frame and more
def frame_lines(bounds, feed: float = 3000.0, laser_power_s: float = 0.0) -> list[str]:
    """Trace the bounding box. Laser off by default (S0)."""
    x0, y0, x1, y1 = bounds
    s = _fmt(laser_power_s)
    return ["G90 G21", "M4 S0", f"G0 X{_fmt(x0)} Y{_fmt(y0)}",
            f"G1 X{_fmt(x1)} Y{_fmt(y0)} S{s} F{_fmt(feed)}", f"G1 X{_fmt(x1)} Y{_fmt(y1)}",
            f"G1 X{_fmt(x0)} Y{_fmt(y1)}", f"G1 X{_fmt(x0)} Y{_fmt(y0)}", "M5 S0"]


def convex_hull(points):
    pts = sorted(set((round(x, 6), round(y, 6)) for x, y in points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def hull_frame_lines(result: GcodeResult, feed: float = 3000.0, laser_power_s: float = 0.0) -> list[str]:
    """Rubber band frame: the convex hull of everything the job burns (round frame button)."""
    moves = parse_moves(result.lines)
    pts = [(m.x0, m.y0) for m in moves if m.burning] + [(m.x1, m.y1) for m in moves if m.burning]
    hull = convex_hull(pts)
    if not hull:
        return []
    s = _fmt(laser_power_s)
    out = ["G90 G21", "M4 S0", f"G0 X{_fmt(hull[0][0])} Y{_fmt(hull[0][1])}"]
    for i, (x, y) in enumerate(hull[1:] + [hull[0]]):
        out.append(f"G1 X{_fmt(x)} Y{_fmt(y)}" + (f" S{s} F{_fmt(feed)}" if i == 0 else ""))
    out.append("M5 S0")
    return out


def start_here(lines: list[str], move_index: int) -> list[str]:
    """Preview 'Start here': the job from a given move on (index into parse_moves).
    Keeps the start of the file up to the first move, then only the state the
    skipped part leaves behind (air, laser mode with S0, net Z), never a laser-on
    line or pause of the skipped part, travels to the point and goes on."""
    import re
    moves = parse_moves(lines)
    if not moves or move_index <= 0:
        return list(lines)
    move_index = min(move_index, len(moves) - 1)
    m = moves[move_index]
    cut_line = m.line
    word = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")
    first_xy = next((k for k, raw in enumerate(lines)
                     if re.search(r"[XY][-+]?[\d.]", raw.split(";")[0].upper()) and not raw.strip().startswith("$")),
                    cut_line)
    g90 = re.compile(r"G90(?![.\d])")
    g91 = re.compile(r"G91(?![.\d])")

    def distance_mode(t: str, rel: bool, arc_abs: bool) -> tuple[bool, bool]:
        # modal groups act before the motion of the same block, whatever the word order
        if g91.search(t):
            rel = True
        elif g90.search(t):
            rel = False
        if "G90.1" in t:
            arc_abs = True
        elif "G91.1" in t:
            arc_abs = False
        return rel, arc_abs

    motion_re = re.compile(r"G0*([0-3])(?![.\d])")

    def motion_of(t: str, cur: str | None) -> str | None:
        found = motion_re.findall(t)
        return f"G{found[-1]}" if found else cur

    head = []
    rel = arc_abs = False
    motion = None
    head_mode = None
    for raw in lines[:min(first_xy, cut_line)]:
        t = raw.split(";")[0].strip().upper().replace(" ", "")
        w = dict(word.findall(t))
        if t and not t.startswith("$"):
            rel, arc_abs = distance_mode(t, rel, arc_abs)
            motion = motion_of(t, motion)
            for code in ("M3", "M4", "M5"):
                if re.search(code + r"(?!\d)", t):
                    head_mode = code
        if t.startswith(("M3", "M4")) and float(w.get("S", 0) or 0) > 0:
            head.append(f"{t[:2]} S0")     # keep the laser mode, never switch the beam on standing still
            continue
        if t.startswith("G4"):
            continue
        head.append(raw)
    head_rel = rel
    s_val = f_val = None
    mode, air = head_mode, None
    z_rel = 0.0           # net relative Z while the absolute Z is not known
    z_abs = None          # absolute Z once a G90 block set it (relative moves after it add up)
    for raw in lines[first_xy:cut_line]:
        t = raw.split(";")[0].strip().upper().replace(" ", "")
        if not t or t.startswith("$"):
            continue
        w = dict(word.findall(t))
        rel, arc_abs = distance_mode(t, rel, arc_abs)
        motion = motion_of(t, motion)
        if "S" in w:
            s_val = w["S"]
        if "F" in w:
            f_val = w["F"]
        for code in ("M3", "M4", "M5"):
            if re.search(code + r"(?!\d)", t):
                mode = code
        for code in ("M7", "M8", "M9"):
            if re.search(code + r"(?!\d)", t):
                air = code
        if "Z" in w and not re.search(r"G(53|28|30|92|10)(?![.\d])", t):   # also Z in an X/Y block
            if rel:
                if z_abs is not None:
                    z_abs += float(w["Z"])
                else:
                    z_rel += float(w["Z"])
            else:
                z_abs, z_rel = float(w["Z"]), 0.0
    out = list(head)
    if head_rel:
        out.append("G90")                  # the moves below are absolute
    if air:
        out.append(air)
    if z_abs is not None:
        out.append(f"G0 Z{_fmt(z_abs)}")
    if abs(z_rel) > 1e-9:
        out += [f"G91 G0 Z{_fmt(z_rel)}", "G90"]
    if mode in ("M3", "M4"):
        out.append(f"{mode} S0")
    elif mode == "M5":
        out.append("M5")                   # the skipped part switched the beam off: keep it off
    inch = False                           # the file says G20: the travel must be in inches too
    for raw in lines[:cut_line]:
        t = raw.split(";")[0].upper().replace(" ", "")
        if re.search(r"G0*20(?![\d.])", t):
            inch = True
        elif re.search(r"G0*21(?![\d.])", t):
            inch = False
    if inch:
        out.append(f"G0 X{m.x0 / 25.4:.5f} Y{m.y0 / 25.4:.5f}")
    else:
        out.append(f"G0 X{_fmt(m.x0)} Y{_fmt(m.y0)}")
    if arc_abs:
        out.append("G90.1")
    if rel:
        out.append("G91")                  # the cut point lies in a relative (G91) block
    first = lines[cut_line]
    t = first.split(";")[0].strip()
    if not motion_re.search(t.upper().replace(" ", "")) and motion and motion != "G0":
        t = f"{motion} {t}"                # the travel above set G0: restore the modal motion
    if "S" not in t.upper() and s_val is not None:
        t += f" S{s_val}"
    if "F" not in t.upper() and f_val is not None:
        t += f" F{f_val}"
    out.append(t)
    out.extend(lines[cut_line + 1:])
    return out


def paths_from_cut(result: GcodeResult) -> list[Polyline]:
    """Generate Path from Cut: what the laser really burns, as open polylines
    (in machine coordinates, with kerf, tabs, overcut and fill lines)."""
    out: list[Polyline] = []
    cur: Polyline = []
    for m in parse_moves(result.lines):
        if m.burning:
            if cur and math.dist(cur[-1], (m.x0, m.y0)) < 1e-6:
                cur.append((m.x1, m.y1))
            else:
                if len(cur) >= 2:
                    out.append(cur)
                cur = [(m.x0, m.y0), (m.x1, m.y1)]
        elif cur:
            if len(cur) >= 2:
                out.append(cur)
            cur = []
    if len(cur) >= 2:
        out.append(cur)
    return out
