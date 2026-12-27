""
from __future__ import annotations

from dataclasses import dataclass, field

UM = 1000.0                      # mm -> micrometre (the unit of absolute and relative coordinates)
DEFAULT_KEY = 0x88               # RDC6442 / RDC6445 and most others; 0x11 for 634XG, 0x38 for RDL9635
KNOWN_KEYS = {"RDC6442/6445 u. a. (0x88)": 0x88, "634XG (0x11)": 0x11, "RDL9635 (0x38)": 0x38}
MAX_REL = 8191                   # largest relative step (signed 14 bit)
WARNING_DE = ("Ungetestet, ohne Gerät. Erst mit einem Probestück und niedriger Leistung ausprobieren, "
              "Laser beaufsichtigen.")


class RuidaError(ValueError):
    pass


# ------------------------------------------------------------------ scrambling
def _swap_ends(b: int) -> int:
    """Exchange bit 0 and bit 7."""
    lo, hi = b & 1, (b >> 7) & 1
    return (b & 0x7E) | (lo << 7) | hi


def swizzle_byte(b: int, key: int = DEFAULT_KEY) -> int:
    return ((_swap_ends(b & 0xFF) ^ key) + 1) & 0xFF


def unswizzle_byte(b: int, key: int = DEFAULT_KEY) -> int:
    return _swap_ends(((b - 1) & 0xFF) ^ key)


def swizzle(data: bytes, key: int = DEFAULT_KEY) -> bytes:
    return bytes(swizzle_byte(b, key) for b in data)


def unswizzle(data: bytes, key: int = DEFAULT_KEY) -> bytes:
    return bytes(unswizzle_byte(b, key) for b in data)


def guess_key(data: bytes) -> int:
    """The most frequent byte of a file is the scrambled 0x00 = key + 1 (the format has many zero bytes)."""
    if not data:
        return DEFAULT_KEY
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    top = max(range(256), key=lambda i: counts[i])
    return (top - 1) & 0xFF


# ------------------------------------------------------------------ argument encodings
def enc35(v: int) -> bytes:
    v &= (1 << 35) - 1                       # negative: two's complement in 35 bit
    return bytes((v >> s) & 0x7F for s in (28, 21, 14, 7, 0))


def dec35(b: bytes) -> int:
    v = 0
    for x in b[:5]:
        v = (v << 7) | (x & 0x7F)
    return v - (1 << 35) if v & (1 << 34) else v


def enc14(v: int) -> bytes:
    v &= (1 << 14) - 1
    return bytes(((v >> 7) & 0x7F, v & 0x7F))


def dec14(b: bytes) -> int:
    v = ((b[0] & 0x7F) << 7) | (b[1] & 0x7F)
    return v - (1 << 14) if v & (1 << 13) else v


def enc_power(pct: float) -> bytes:
    return enc14(round(max(0.0, min(100.0, pct)) * 16383 / 100))


def dec_power(b: bytes) -> float:
    return ((((b[0] & 0x7F) << 7) | (b[1] & 0x7F)) * 100.0) / 16383


def enc_speed(mm_s: float) -> bytes:
    return enc35(round(mm_s * UM))          # um/s


def enc_color(rgb: tuple[int, int, int]) -> bytes:
    r, g, b = rgb
    return enc35(r | (g << 8) | (b << 16))


def dec_color(b: bytes) -> tuple[int, int, int]:
    v = dec35(b)
    return (v & 255, (v >> 8) & 255, (v >> 16) & 255)


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


# ------------------------------------------------------------------ job description
@dataclass
class RuidaLayer:
    index: int
    speed: float = 100.0                 # mm/s
    min_power: float = 0.0               # %
    max_power: float = 20.0              # %
    passes: int = 1                      # the paths are written this many times
    color: tuple = (0, 0, 0)
    air: bool = False
    paths: list = field(default_factory=list)   # [[(x_mm, y_mm), ...], ...] in machine mm, Y downwards


@dataclass
class RuidaJob:
    layers: list = field(default_factory=list)
    key: int = DEFAULT_KEY
    warnings: list = field(default_factory=list)

    def points(self):
        for l in self.layers:
            for p in l.paths:
                yield from p

    def bounds_mm(self):
        pts = list(self.points())
        if not pts:
            return (0.0, 0.0, 0.0, 0.0)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))


def _um(v: float) -> int:
    return int(round(v * UM))


# ------------------------------------------------------------------ encoder
def encode_plain(job: RuidaJob) -> bytes:
    """The command stream before scrambling."""
    out = bytearray()

    def cmd(*parts):
        for p in parts:
            out.extend(bytes((p,)) if isinstance(p, int) else p)

    x0, y0, x1, y1 = (_um(v) for v in job.bounds_mm())
    # --- header (order after the public description; ASSUMED to be accepted as is)
    cmd(0xE6, 0x01)                                   # set absolute
    cmd(0xF1, 0x02, 0x01)                             # enable block cutting
    cmd(0xD8, 0x00)                                   # start process
    cmd(0xE7, 0x50, enc35(x0), enc35(y0))             # document min
    cmd(0xE7, 0x51, enc35(x1), enc35(y1))             # document max
    cmd(0xE7, 0x03, enc35(x0), enc35(y0))             # process top left
    cmd(0xE7, 0x07, enc35(x1), enc35(y1))             # process bottom right
    for part, lay in enumerate(job.layers):
        pts = [p for path in lay.paths for p in path]
        if pts:
            lx0, ly0 = _um(min(p[0] for p in pts)), _um(min(p[1] for p in pts))
            lx1, ly1 = _um(max(p[0] for p in pts)), _um(max(p[1] for p in pts))
        else:
            lx0 = ly0 = lx1 = ly1 = 0
        sp = enc_speed(lay.speed)
        cmd(0xCA, 0x02, part)                         # layer number
        cmd(0xCA, 0x01, 0x11)                         # laser 1
        cmd(0xCA, 0x01, 0x13 if lay.air else 0x12)    # air assist on / off
        cmd(0xC9, 0x02, sp)                           # speed
        cmd(0xC6, 0x01, enc_power(lay.min_power))     # min power laser 1
        cmd(0xC6, 0x02, enc_power(lay.max_power))     # max power laser 1
        cmd(0xCA, 0x03, 0x01)                         # laser tube start
        cmd(0xC9, 0x04, part, sp)                     # part speed
        cmd(0xC6, 0x31, part, enc_power(lay.min_power))
        cmd(0xC6, 0x32, part, enc_power(lay.max_power))
        cmd(0xCA, 0x06, part, enc_color(lay.color))   # layer colour
        cmd(0xE7, 0x52, part, enc35(lx0), enc35(ly0))  # part min   (argument shape ASSUMED)
        cmd(0xE7, 0x53, part, enc35(lx1), enc35(ly1))  # part max   (ASSUMED)
        cmd(0xCA, 0x02, part)                         # select layer for the paths that follow
        cur = None
        for _ in range(max(1, int(lay.passes))):
            for path in lay.paths:
                if len(path) < 2:
                    continue
                u = [(_um(x), _um(y)) for x, y in path]
                cur = _move(out, cur, u[0])
                for q in u[1:]:
                    cur = _cut(out, cur, q)
    # --- footer
    cmd(0xE7, 0x00)                                   # block end
    cmd(0xCA, 0x01, 0x00)                             # layer end
    total = (sum(out) + 0xD7) & ((1 << 35) - 1)       # file checksum rule ASSUMED
    cmd(0xE5, 0x05, enc35(total))
    cmd(0xD7)                                         # end of file
    return bytes(out)


def _move(out: bytearray, cur, q):
    if cur is not None and abs(q[0] - cur[0]) <= MAX_REL and abs(q[1] - cur[1]) <= MAX_REL:
        out.extend(bytes((0x89,)) + enc14(q[0] - cur[0]) + enc14(q[1] - cur[1]))
    else:
        out.extend(bytes((0x88,)) + enc35(q[0]) + enc35(q[1]))
    return q


def _cut(out: bytearray, cur, q):
    if cur is not None and abs(q[0] - cur[0]) <= MAX_REL and abs(q[1] - cur[1]) <= MAX_REL:
        out.extend(bytes((0xA9,)) + enc14(q[0] - cur[0]) + enc14(q[1] - cur[1]))
    else:
        out.extend(bytes((0xA8,)) + enc35(q[0]) + enc35(q[1]))
    return q


def encode_rd(job: RuidaJob, key: int | None = None) -> bytes:
    return swizzle(encode_plain(job), job.key if key is None else key)


def write_rd(path: str, job: RuidaJob, key: int | None = None) -> None:
    from .fileio import atomic_path
    data = encode_rd(job, key)
    with atomic_path(path) as tmp:
        with open(tmp, "wb") as f:
            f.write(data)


# ------------------------------------------------------------------ decoder (for the round trip test)
def split_commands(plain: bytes) -> list[bytes]:
    cmds, cur = [], bytearray()
    for b in plain:
        if b >= 0x80:
            if cur:
                cmds.append(bytes(cur))
            cur = bytearray((b,))
        elif cur:
            cur.append(b)
    if cur:
        cmds.append(bytes(cur))
    return cmds


def decode_rd(data: bytes, key: int | None = None) -> RuidaJob:
    """Read a (scrambled) file back into layers and paths. key None: guessed. Passes come back as repeated
    paths (the file has no pass count)."""
    if key is None:
        key = guess_key(data)
    plain = unswizzle(data, key)
    job = RuidaJob(key=key)
    cur = None                               # current point, um
    layers: dict[int, RuidaLayer] = {}
    sel = None
    path: list | None = None
    seen_end = False
    sum_ok = None
    run = 0

    def flush():
        nonlocal path
        if path is not None and len(path) >= 2 and sel is not None:
            sel.paths.append([(x / UM, y / UM) for x, y in path])
        path = None

    for c in split_commands(plain):
        op = c[0]
        a = c[1:]
        if op == 0xD7:
            seen_end = True
        elif op == 0xE5 and a[:1] == b"\x05":
            sum_ok = (dec35(a[1:6]) == (run + 0xD7) & ((1 << 35) - 1))
        elif op == 0xCA and a[:1] == b"\x02":
            flush()
            part = a[1]
            sel = layers.setdefault(part, RuidaLayer(part))
        elif op == 0xC9 and a[:1] == b"\x02" and sel is not None:
            sel.speed = dec35(a[1:6]) / UM
        elif op == 0xC6 and a[:1] == b"\x01" and sel is not None:
            sel.min_power = dec_power(a[1:3])
        elif op == 0xC6 and a[:1] == b"\x02" and sel is not None:
            sel.max_power = dec_power(a[1:3])
        elif op == 0xCA and a[:2] == b"\x01\x13" and sel is not None:
            sel.air = True
        elif op == 0xCA and a[:1] == b"\x06" and sel is not None:
            sel.color = dec_color(a[2:7])
        elif op == 0x88 or op == 0x89:
            flush()
            cur = ((dec35(a[0:5]), dec35(a[5:10])) if op == 0x88
                   else (cur[0] + dec14(a[0:2]), cur[1] + dec14(a[2:4])))
            path = [cur]
        elif op in (0xA8, 0xA9):
            cur = ((dec35(a[0:5]), dec35(a[5:10])) if op == 0xA8
                   else (cur[0] + dec14(a[0:2]), cur[1] + dec14(a[2:4])))
            if path is None:
                path = [cur]
            else:
                path.append(cur)
        if not (op == 0xE5 and a[:1] == b"\x05"):
            run += sum(c) if op != 0xD7 else 0
    flush()
    if not seen_end:
        job.warnings.append("Dateiende (D7) fehlt")
    if sum_ok is False:
        job.warnings.append("Prüfsumme stimmt nicht")
    job.layers = [layers[k] for k in sorted(layers)]
    return job


# ------------------------------------------------------------------ Laserwerk document -> job
def job_from_document(doc, device=None, key: int = DEFAULT_KEY, flip_y: bool = True, tol: float = 0.05,
                      selection_only=None) -> RuidaJob:
    """Paths of the output layers. Line layers become their outlines, fill layers scan lines (serpentine),
    images are left out (warning). Y is mirrored (document: up, Ruida: down from the top edge) when flip_y."""
    from .document import Document  # noqa: F401  (typing only)
    from .gcode import scanlines
    H = float(getattr(device, "height", None) or getattr(doc, "height", 0.0))
    job = RuidaJob(key=key)

    def mp(pts):
        return [(x, (H - y) if flip_y else y) for x, y in pts]

    for lay in doc.used_layers():
        if not lay.output or getattr(lay, "is_tool", False):
            continue
        rl = RuidaLayer(lay.index, speed=lay.speed / 60.0, min_power=lay.min_power, max_power=lay.max_power,
                        passes=max(1, int(lay.passes)), color=hex_rgb(lay.color), air=bool(getattr(lay, "air", False)))
        polys = []
        for s in doc.shapes:
            if s.layer != lay.index:
                continue
            if selection_only is not None and s.id not in selection_only:
                continue
            if s.kind == "bitmap":
                job.warnings.append(f"Bild auf Ebene {lay.label} ausgelassen (Ruida-Ausgabe kennt hier nur Vektoren)")
                continue
            for pts, closed in s.polylines(tol):
                polys.append((list(pts) + ([pts[0]] if closed and pts else []), closed))
        if lay.mode == "fill":
            flip = False
            for y, segs in scanlines([p for p, _ in polys], lay.interval):
                for x0, x1 in (segs if not flip else [(b, a) for a, b in reversed(segs)]):
                    rl.paths.append(mp([(x0, y), (x1, y)]))
                flip = not flip
        else:
            for pts, _ in polys:
                if len(pts) > 1:
                    rl.paths.append(mp(pts))
        if rl.paths:
            job.layers.append(rl)
    if not job.layers:
        job.warnings.append("Keine Wege zum Ausgeben")
    return job
