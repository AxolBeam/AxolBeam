""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field

from ..grbl.protocol import JOB_PREFIX, RX_BUFFER_SIZE, clean_gcode_line, unsafe_char  # noqa: F401  (JOB_PREFIX: see above)

TOL = 0.01            # mm, as the plan: 443 + 0.01 is still inside
MAX_LINE_BYTES = RX_BUFFER_SIZE - 1   # GRBL serial buffer: a line with its newline must fit
MAX_LISTED = 100      # problems kept in a result (the count goes on)

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)"
_WORD = re.compile(r"([A-Z])(" + _NUM + ")")
_PRINTABLE_DE = str.maketrans("", "", "äöüÄÖÜß°µ×–„“")    # ordinary text in a comment
_LINE = re.compile(r"(?:[A-Z]" + _NUM + ")*")
_PAREN = re.compile(r"\([^)]*\)")


@dataclass
class CheckLimits:
    travel: tuple[float, float] = (443.0, 397.0)   # machine X max, Y max in mm
    s_max: float = 1000.0                          # $30
    s_limit: float | None = None                   # power limit of the job (S value), None = s_max
    allow_m3: bool = False                         # "M3 im Netzbetrieb erlauben"
    rotary: bool = False                           # rotary: machine Y is not limited
    z_min: float | None = None                     # lowest machine Z (probe needle), None = free
    z_max: float | None = None                     # highest machine Z, None = free
    tol: float = TOL
    zones: list = field(default_factory=list)      # no-go zones in machine mm: [name, x0, y0, x1, y1, may pass]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["travel"] = list(self.travel)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "CheckLimits":
        known = {k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__}
        if "travel" in known:
            known["travel"] = (float(known["travel"][0]), float(known["travel"][1]))
        return cls(**known)


@dataclass
class Problem:
    line: int          # 1-based line number in the job
    text: str          # the line as it stands (shortened)
    reason: str
    kind: str = ""     # what it is about (KINDS), to show many lines as one point; not sent to or from the Pi

    @property
    def message(self) -> str:
        return f"Zeile {self.line}: „{self.text}“ – {self.reason}"


@dataclass
class CheckResult:
    ok: bool = True
    problems: list[Problem] = field(default_factory=list)
    total_problems: int = 0
    lines: int = 0                       # lines with content
    bounds: tuple[float, float, float, float] | None = None   # machine x0, y0, x1, y1 of all moves
    max_s: float = 0.0
    burns_m3: bool = False               # M3 with S > 0 somewhere

    def messages(self) -> list[str]:
        """Text lines for the user, in the form of the PC's own start problems."""
        out = [p.message for p in self.problems]
        rest = self.total_problems - len(self.problems)
        if rest > 0:
            out.append(f"… und {rest} weitere Probleme")
        return out

    def to_dict(self) -> dict:
        return {"ok": self.ok, "problems": [{"line": p.line, "text": p.text, "reason": p.reason}
                                             for p in self.problems],
                "total_problems": self.total_problems, "lines": self.lines,
                "bounds": list(self.bounds) if self.bounds else None,
                "max_s": self.max_s, "burns_m3": self.burns_m3}

    @classmethod
    def from_dict(cls, d: dict) -> "CheckResult":
        return cls(ok=bool(d["ok"]), problems=[Problem(**p) for p in d.get("problems", [])],
                   total_problems=int(d.get("total_problems", 0)), lines=int(d.get("lines", 0)),
                   bounds=tuple(d["bounds"]) if d.get("bounds") else None,
                   max_s=float(d.get("max_s", 0.0)), burns_m3=bool(d.get("burns_m3", False)))


KINDS = ("zone", "area", "power", "z", "m3", "command", "format")


def groups(problems) -> list[tuple[str, list[Problem]]]:
    """The problems by kind, in the order of KINDS: 80 lines outside the bed are one thing to put right."""
    by: dict[str, list[Problem]] = {}
    for p in problems:
        by.setdefault(p.kind if p.kind in KINDS else "command", []).append(p)
    return [(k, by[k]) for k in KINDS if k in by]


# ------------------------------------------------------------- no-go zones
def _inside(z, x: float, y: float, eps: float = 0.01) -> bool:
    return z[1] + eps < x < z[3] - eps and z[2] + eps < y < z[4] - eps


def _crosses(z, ax, ay, bx, by, eps: float = 0.01) -> bool:
    """Whether the way from a to b touches the inside of the zone (its edge is allowed)."""
    lo_x, lo_y, hi_x, hi_y = z[1] + eps, z[2] + eps, z[3] - eps, z[4] - eps
    if max(ax, bx) <= lo_x or min(ax, bx) >= hi_x or max(ay, by) <= lo_y or min(ay, by) >= hi_y:
        return False
    t0, t1 = 0.0, 1.0
    for a, d, lo, hi in ((ax, bx - ax, lo_x, hi_x), (ay, by - ay, lo_y, hi_y)):
        if abs(d) < 1e-12:
            if not lo < a < hi:
                return False
            continue
        u, v = (lo - a) / d, (hi - a) / d
        t0, t1 = max(t0, min(u, v)), min(t1, max(u, v))
    return t0 < t1 or (t0 == t1 == 0.0 and _inside(z, ax, ay, eps))


def zone_ahead(zones, ax, ay, bx, by) -> tuple[float, str]:
    """How much of the straight way from a to b the head may drive without the beam (0 ... 1), and the name of the
    zone it ends at. A head that already stands in a zone may only drive towards its nearest edge or out of it."""
    part, name = 1.0, ""
    for z in zones:
        if z[5] or not _crosses(z, ax, ay, bx, by):
            continue
        if _inside(z, ax, ay):
            def depth(x, y):
                return min(x - z[1], z[3] - x, y - z[2], z[4] - y)
            ok = 1.0 if depth(bx, by) < depth(ax, ay) - 1e-6 else 0.0
        else:
            ok = 0.0
            for a, d, lo, hi in ((ax, bx - ax, z[1], z[3]), (ay, by - ay, z[2], z[4])):
                if abs(d) > 1e-12:
                    ok = max(ok, min((lo - a) / d, (hi - a) / d))        # the last of the two edges it passes
        if ok < part:
            part, name = max(0.0, ok), str(z[0])
    return part, name


def _arc_points(sx, sy, ex, ey, cx, cy, cw: bool) -> list[tuple[float, float]]:
    """The arc as short straight pieces (at most 0.02 mm beside it)."""
    r = math.hypot(sx - cx, sy - cy)
    a0, a1 = math.atan2(sy - cy, sx - cx), math.atan2(ey - cy, ex - cx)
    sweep = ((a0 - a1) if cw else (a1 - a0)) % (2 * math.pi)
    if sweep < 1e-9 and math.hypot(ex - sx, ey - sy) < 1e-9:
        sweep = 2 * math.pi
    step = 2 * math.acos(max(0.0, 1 - 0.02 / r)) if r > 0.02 else math.pi / 2
    n = min(5000, max(1, math.ceil(sweep / step)))
    out = [(cx + r * math.cos(a0 + (-1 if cw else 1) * sweep * k / n),
            cy + r * math.sin(a0 + (-1 if cw else 1) * sweep * k / n)) for k in range(n)]
    return out + [(ex, ey)]


def _clean(raw: str) -> str:
    """Exactly the text the driver sends for this line."""
    return clean_gcode_line(raw)


def _arc_box(sx, sy, ex, ey, cx, cy, cw: bool):
    """Bounding box of an arc from s to e around c (clockwise for G2)."""
    r = math.hypot(sx - cx, sy - cy)
    a0 = math.atan2(sy - cy, sx - cx)
    a1 = math.atan2(ey - cy, ex - cx)
    if cw:
        sweep = (a0 - a1) % (2 * math.pi)
    else:
        sweep = (a1 - a0) % (2 * math.pi)
    if sweep < 1e-9 and math.hypot(ex - sx, ey - sy) < 1e-9:
        sweep = 2 * math.pi           # start == end: full circle
    xs, ys = [sx, ex], [sy, ey]
    for k in range(4):                # the axis points the arc passes
        ang = k * math.pi / 2
        d = ((a0 - ang) if cw else (ang - a0)) % (2 * math.pi)
        if d <= sweep + 1e-12:
            xs.append(cx + r * math.cos(ang))
            ys.append(cy + r * math.sin(ang))
    return min(xs), min(ys), max(xs), max(ys)


def _r_center(sx, sy, ex, ey, r, cw: bool):
    """Center of an R-format arc (GRBL: negative R = the long way round)."""
    dx, dy = ex - sx, ey - sy
    d = math.hypot(dx, dy)
    if d < 1e-12 or abs(r) * 2 < d - 1e-6:
        return None
    h = math.sqrt(max(0.0, r * r - d * d / 4.0))
    if cw ^ (r < 0):
        h = -h
    mx, my = sx + dx / 2, sy + dy / 2
    # same as GRBL (h_x2_div_d = -sqrt(4r^2 - d^2)/d, flipped for CCW and for negative R)
    return mx - h * dy / d, my + h * dx / d


def in_one_go(steps):
    """Runs a check that can pause (below) to its end and returns its result."""
    while True:
        try:
            next(steps)
        except StopIteration as e:
            return e.value


def check_job(lines, limits: CheckLimits | None = None,
              start: tuple[float, ...] | None = None,
              wco: tuple[float, ...] | None = None) -> CheckResult:
    """Check job lines. start = machine position of the head when the job begins (from the
    status at job_commit), wco = work coordinate offset (G-code coordinates + wco = machine)."""
    return in_one_go(job_steps(lines, limits, start, wco))


def job_steps(lines, limits: CheckLimits | None = None, start: tuple[float, ...] | None = None,
              wco: tuple[float, ...] | None = None):
    """check_job as a generator: it pauses before every line and goes on there with all it knows (G90/G91, units,
    position, beam), so a window can look after its buttons in between. The result is its return value."""
    lim = limits or CheckLimits()
    res = CheckResult()
    s_cap = lim.s_max if lim.s_limit is None else min(lim.s_max, lim.s_limit)
    off = [float(v) for v in (wco or (0.0, 0.0, 0.0))[:3]] + [0.0] * (3 - len((wco or ())[:3]))
    mpos = [float(v) for v in (start or (0.0, 0.0, 0.0))[:3]] + [0.0] * (3 - len((start or ())[:3]))
    pos = [mpos[i] - off[i] for i in range(3)]          # work coordinates
    absolute = True
    inches = False
    motion = 0
    plane = 17
    mode = 5                  # M5
    s_val = 0.0
    box = [math.inf, math.inf, -math.inf, -math.inf]
    W, H = lim.travel

    def add(n: int, raw: str, reason: str, kind: str = "command"):
        res.total_problems += 1
        if len(res.problems) < MAX_LISTED:
            t = raw.strip()
            if unsafe_char(t.translate(_PRINTABLE_DE)) is not None:
                t = t.encode("ascii", "backslashreplace").decode("ascii")   # show control bytes as \x01
            res.problems.append(Problem(n, t if len(t) <= 60 else t[:57] + "...", reason, kind))

    def leaves(z, pts) -> bool:
        """The way starts inside the zone and goes straight out of it, once, without coming back."""
        if not _inside(z, *pts[0]):
            return False
        out = False
        for a, b in zip(pts, pts[1:]):
            if out and _crosses(z, *a, *b):
                return False
            out = out or not _inside(z, *b)
        return out

    def check_zones(n, raw, pts, burning):
        still = all(math.hypot(p[0] - pts[0][0], p[1] - pts[0][1]) < 1e-6 for p in pts)
        for z in lim.zones:
            if not any(_crosses(z, *a, *b) for a, b in zip(pts, pts[1:])):
                continue
            # without the beam: a zone that may be passed, a head that stands (only Z), and the way out of a zone
            # the head stands in at the start; any other way inside would push against the clamp
            if burning or not (z[5] or still or leaves(z, pts)):
                add(n, raw, f"{'brennt' if burning else 'fährt'} in der Sperrzone „{z[0]}“", "zone")

    def check_point(n, raw, mx, my, mz, what="Punkt"):
        box[0], box[1] = min(box[0], mx), min(box[1], my)
        box[2], box[3] = max(box[2], mx), max(box[3], my)
        bad = []
        if mx < -lim.tol or mx > W + lim.tol:
            bad.append(f"X {mx:.2f}")
        if not lim.rotary and (my < -lim.tol or my > H + lim.tol):
            bad.append(f"Y {my:.2f}")
        if bad:
            add(n, raw, f"{what} {' '.join(bad)} liegt außerhalb des Arbeitsbereichs "
                        f"(0 bis {W:g} × 0 bis {H:g} mm)", "area")
        if lim.z_min is not None and mz < lim.z_min - lim.tol:
            add(n, raw, f"Z {mz:.2f} liegt unter der Grenze {lim.z_min:g} mm", "z")
        if lim.z_max is not None and mz > lim.z_max + lim.tol:
            add(n, raw, f"Z {mz:.2f} liegt über der Grenze {lim.z_max:g} mm", "z")

    if lim.zones and start is None:
        # taken as (0, 0) the first way would be checked from a place the head is not at
        add(1, "", "Die Kopfposition ist unbekannt, die Sperrzonen sind so nicht prüfbar. Bitte eine Homefahrt machen", "zone")

    for idx, raw in enumerate(lines):
        yield
        n = idx + 1
        t = _clean(raw)
        if not t or t == "%":
            continue
        res.lines += 1
        bad = unsafe_char(t)
        if bad is not None:
            add(n, raw, f"Zeichen {bad!r} im Auftrag nicht erlaubt (Echtzeit- oder Steuerzeichen für die Steuerung)", "format")
            continue
        if len(t.encode("utf-8")) + 1 > MAX_LINE_BYTES:      # the driver refuses it mid-job otherwise
            add(n, raw, f"Zeile zu lang für GRBL ({len(t.encode('utf-8')) + 1} Bytes, höchstens {MAX_LINE_BYTES})", "format")
            continue
        if t.startswith("$"):
            add(n, raw, "Systembefehl ($) im Auftrag nicht erlaubt")
            continue
        if not _LINE.fullmatch(t):
            add(n, raw, f"Zeile „{t[:40]}“ ist kein einfacher G-Code (nur Buchstabe + Zahl erlaubt)", "format")
            continue
        words = _WORD.findall(t)
        gs: list[float] = []
        ms: list[float] = []
        val: dict[str, float] = {}
        for w, v in words:
            f = float(v)
            if w == "G":
                gs.append(f)
            elif w == "M":
                ms.append(f)
            else:
                val[w] = f
        machine = False
        non_modal_move = False
        refused = False
        for g in gs:
            gi = round(g, 1)
            if gi in (0, 1, 2, 3, 38.2, 38.3, 38.4, 38.5):
                motion = gi
            elif gi == 90:
                absolute = True
            elif gi == 91:
                absolute = False
            elif gi == 20:
                inches = True
            elif gi == 21:
                inches = False
            elif gi == 53:
                machine = True
            elif gi in (17, 18, 19):
                plane = int(gi)
            elif gi in (92, 92.1, 92.2, 92.3):
                add(n, raw, "G92 (Nullpunkt verschieben) im Auftrag nicht erlaubt")
                refused = True
            elif gi == 10:
                add(n, raw, "G10 (Koordinatensystem ändern) im Auftrag nicht erlaubt")
                refused = True
            elif gi in (28, 28.1, 30, 30.1):
                add(n, raw, f"G{gi:g} (gespeicherte Position) im Auftrag nicht erlaubt, Bereich nicht prüfbar")
                refused = True
                non_modal_move = True
            elif gi in (55, 56, 57, 58, 59, 59.1, 59.2, 59.3):
                add(n, raw, f"G{gi:g} (anderes Koordinatensystem) im Auftrag nicht erlaubt, Bereich nicht prüfbar")
                refused = True
            elif gi == 4:
                non_modal_move = True        # dwell: P is time, no position
            elif gi in (43.1, 49):
                add(n, raw, f"G{gi:g} (Werkzeuglängenversatz) im Auftrag nicht erlaubt, Z-Prüfung stimmt sonst nicht")
                refused = True
        if refused:
            continue
        for m in ms:
            if m in (3, 4, 5):
                mode = int(m)
        if "S" in val:
            s_val = val["S"]
            res.max_s = max(res.max_s, s_val)
            if s_val > lim.s_max + 1e-9:
                add(n, raw, f"S {s_val:g} liegt über S max {lim.s_max:g}", "power")
            elif s_val > s_cap + 1e-9:
                add(n, raw, f"S {s_val:g} liegt über der Leistungsgrenze S {s_cap:g}", "power")
        if mode == 3 and s_val > 0 and (3 in ms or "S" in val):
            res.burns_m3 = True
            if not lim.allow_m3:
                add(n, raw, "Dauerleistung M3 mit S > 0 ist im Netzbetrieb gesperrt "
                            "(Einstellung „M3 im Netzbetrieb erlauben“)", "m3")
        if lim.zones and mode == 3 and s_val > 0 and (non_modal_move or not any(a in val for a in "XYZ")):
            # M3 burns standing still as well, also in a line with a dwell (M3 S500 G4 P1)
            here = (pos[0] + off[0], pos[1] + off[1])
            check_zones(n, raw, [here, here], True)
        if non_modal_move:
            continue
        k = 25.4 if inches else 1.0
        axes = {a: val[a] * k for a in "XYZ" if a in val}
        if not axes:
            continue
        old = list(pos)
        new = list(pos)
        for i, a in enumerate("XYZ"):
            if a not in axes:
                continue
            if machine:
                new[i] = axes[a] - off[i]
            elif absolute:
                new[i] = axes[a]
            else:
                new[i] = pos[i] + axes[a]
        way = [(old[0] + off[0], old[1] + off[1]), (new[0] + off[0], new[1] + off[1])]
        if motion in (2, 3) and not machine:
            cw = motion == 2
            if plane != 17:
                add(n, raw, f"Bogen in der Ebene G{plane} nicht prüfbar (nur G17)")
            else:
                sx, sy, ex, ey = old[0], old[1], new[0], new[1]
                if "R" in val:
                    c = _r_center(sx, sy, ex, ey, val["R"] * k, cw)
                else:
                    c = (sx + val.get("I", 0.0) * k, sy + val.get("J", 0.0) * k)
                if c is None:
                    add(n, raw, "Bogen mit ungültigem Radius", "format")
                else:
                    if lim.zones:
                        way = [(px + off[0], py + off[1]) for px, py in _arc_points(sx, sy, ex, ey, c[0], c[1], cw)]
                    x0, y0, x1, y1 = _arc_box(sx, sy, ex, ey, c[0], c[1], cw)
                    x0, x1, y0, y1 = x0 + off[0], x1 + off[0], y0 + off[1], y1 + off[1]
                    box[0], box[1] = min(box[0], x0), min(box[1], y0)
                    box[2], box[3] = max(box[2], x1), max(box[3], y1)
                    bad = []
                    if x0 < -lim.tol or x1 > W + lim.tol:
                        bad.append(f"X {x0:.2f} bis {x1:.2f}")
                    if not lim.rotary and (y0 < -lim.tol or y1 > H + lim.tol):
                        bad.append(f"Y {y0:.2f} bis {y1:.2f}")
                    if bad:
                        add(n, raw, f"Bogen reicht über den Arbeitsbereich hinaus ({', '.join(bad)}; "
                                    f"Bereich 0 bis {W:g} × 0 bis {H:g} mm)", "area")
        if lim.zones:
            check_zones(n, raw, way, mode in (3, 4) and s_val > 0 and motion != 0)
        check_point(n, raw, new[0] + off[0], new[1] + off[1], new[2] + off[2])
        pos = new
    res.ok = res.total_problems == 0
    if box[0] <= box[2]:
        res.bounds = (round(box[0], 4), round(box[1], 4), round(box[2], 4), round(box[3], 4))
    return res


def limits_from_device(device, cap_percent: float = 100.0, rotary: bool = False,
                       allow_m3: bool = False, z_min: float | None = None) -> CheckLimits:
    """Limits for a job of this Laserwerk device profile (PC side)."""
    w = float(getattr(device, "width", 443.0))
    h = float(getattr(device, "height", 397.0))
    if getattr(device, "swap_xy", False):
        w, h = h, w
    try:
        from .dialect import s_max_for
        s_max = float(s_max_for(device))
    except Exception:  # noqa: BLE001
        s_max = float(getattr(device, "s_max", 1000.0) or 1000.0)
    return CheckLimits(travel=(w, h), s_max=s_max, s_limit=s_max * max(0.0, min(100.0, cap_percent)) / 100.0,
                       allow_m3=allow_m3, rotary=rotary, z_min=z_min)


def zone_problems(lines, zones, start, offset=(0.0, 0.0)) -> CheckResult:
    """Only the no-go zones, for a direct connection: the generator has checked the bed already. Commands after
    which the position cannot be followed any more (G92, G10, G28, $H ...) are refused too, else a zone would only
    seem to be kept. zones, start: in the coordinates of the job; offset = machine minus job (G54, for G53).
    start None: the head position is not known, then the job is refused."""
    return in_one_go(zone_steps(lines, zones, start, offset))


def zone_steps(lines, zones, start, offset=(0.0, 0.0)):
    """zone_problems as a generator, see job_steps."""
    ox, oy = float(offset[0]), float(offset[1])
    zs = [[z[0], z[1] + ox, z[2] + oy, z[3] + ox, z[4] + oy, bool(z[5])] for z in zones]
    if not zs:
        return CheckResult()
    s = None
    if start is not None:
        s = [float(v) for v in start]
        s[0], s[1] = s[0] + ox, s[1] + oy
    return (yield from job_steps(lines, CheckLimits(travel=(math.inf, math.inf), s_max=math.inf, allow_m3=True, rotary=True,
                                                    tol=math.inf, zones=zs), start=s, wco=(ox, oy, 0.0)))
