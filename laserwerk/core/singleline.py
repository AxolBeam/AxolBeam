""
from __future__ import annotations

import math
import os
import shutil
import struct
from dataclasses import dataclass, field

SUFFIX = " (Einlinie)"
BUILTIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")


def user_dir() -> str:
    from .devices import config_dir
    return os.path.join(config_dir(), "fonts")


# ------------------------------------------------------------------ Grundtypen
@dataclass
class Glyph:
    strokes: list = field(default_factory=list)     # Unterpfade im Kurvenformat (offen), Schrifteinheiten, y nach oben
    advance: float = 0.0


class SLFont:
    """Eine geladene Einlinienschrift. cap: Hoehe der Grossbuchstaben in Schrifteinheiten."""

    def __init__(self, name: str, cap: float, below: float, glyphs: dict, source: str = ""):
        self.name, self.cap, self.below, self.glyphs, self.source = name, cap or 1.0, below, glyphs, source

    @property
    def display(self) -> str:
        return self.name + SUFFIX

    def has(self, ch: str) -> bool:
        return ch in self.glyphs

    def glyph(self, ch: str) -> Glyph | None:
        g = self.glyphs.get(ch)
        if g is None and ch.islower():
            g = self.glyphs.get(ch.upper())            # viele SHX-Schriften haben nur Grossbuchstaben
        return g


def _line(pts) -> dict:
    return {"start": [pts[0][0], pts[0][1]], "segs": [["L", x, y] for x, y in pts[1:]], "closed": False}


# ------------------------------------------------------------------ Hershey .jhf
def parse_jhf(text: str, name: str = "Hershey") -> SLFont:
    """Hershey-Datei. Der i-te Eintrag ist das Zeichen mit Code 32 + i (die ersten 95 = ASCII).
    Zeilen sind bei 72 Zeichen umbrochen: gelesen wird nach der Punktzahl, nicht nach Zeilen."""
    lines = [ln.rstrip("\r\n") for ln in text.split("\n")]
    out: dict[str, Glyph] = {}
    i, idx = 0, 0
    while i < len(lines):
        ln = lines[i]
        i += 1
        if len(ln.rstrip()) < 8:
            continue
        try:
            n = int(ln[5:8])
        except ValueError:
            continue
        body = ln[8:]
        need = 2 * n
        while len(body) < need and i < len(lines):
            body += lines[i].rstrip("\r\n")
            i += 1
        body = body[:need]
        left, right = ord(body[0]) - 82, ord(body[1]) - 82
        strokes, cur = [], []
        for k in range(2, len(body) - 1, 2):
            a, b = body[k], body[k + 1]
            if a == " " and b == "R":
                if len(cur) > 1:
                    strokes.append(_line(cur))
                elif len(cur) == 1:
                    strokes.append(_line([cur[0], (cur[0][0] + 0.3, cur[0][1])]))   # Punkt: winziger Strich
                cur = []
                continue
            cur.append((ord(a) - 82 - left, 9 - (ord(b) - 82)))     # y nach oben, Grundlinie bei 0, Versalhoehe 21
        if len(cur) > 1:
            strokes.append(_line(cur))
        elif len(cur) == 1:
            strokes.append(_line([cur[0], (cur[0][0] + 0.3, cur[0][1])]))
        if idx < 95:
            out[chr(32 + idx)] = Glyph(strokes, float(right - left))
        idx += 1
    return SLFont(name, 21.0, 7.0, out)


# ------------------------------------------------------------------ AutoCAD SHX
_DIRS = [(1, 0), (1, .5), (1, 1), (.5, 1), (0, 1), (-.5, 1), (-1, 1), (-1, .5),
         (-1, 0), (-1, -.5), (-1, -1), (-.5, -1), (0, -1), (.5, -1), (1, -1), (1, -.5)]


def _arc_segs(cx, cy, r, a0, sweep):
    """Kreisbogen (Bogenmass) als kubische Bezier-Segmente (hoechstens 45 Grad je Stueck)."""
    n = max(1, int(math.ceil(abs(sweep) / (math.pi / 4) - 1e-9)))
    da = sweep / n
    k = 4.0 / 3.0 * math.tan(da / 4)
    segs = []
    for i in range(n):
        t0, t1 = a0 + da * i, a0 + da * (i + 1)
        c0, s0, c1, s1 = math.cos(t0), math.sin(t0), math.cos(t1), math.sin(t1)
        segs.append(["C", cx + r * (c0 - k * s0), cy + r * (s0 + k * c0),
                     cx + r * (c1 + k * s1), cy + r * (s1 - k * c1), cx + r * c1, cy + r * s1])
    return segs


def _signed(b: int) -> int:
    return b - 256 if b > 127 else b


class _Interp:
    def __init__(self, shapes: dict, wide: bool, unit: float, big: bool = False):
        self.shapes, self.wide, self.unit = shapes, wide, unit      # code -> bytes
        self.big = big                  # bigfont: sub-shape numbers have two bytes (high byte first)
        self.x = self.y = 0.0
        self.down = True
        self.scale = 1.0
        self.stack: list = []
        self.strokes: list = []
        self.cur: dict | None = None
        self.depth = 0

    # ---- Stift
    def _begin(self):
        if self.cur is None:
            self.cur = {"start": [self.x, self.y], "segs": [], "closed": False}

    def _end(self):
        if self.cur is not None and self.cur["segs"]:
            self.strokes.append(self.cur)
        self.cur = None

    def _line_to(self, nx, ny):
        if self.down:
            self._begin()
            self.cur["segs"].append(["L", nx, ny])
        else:
            self._end()
        self.x, self.y = nx, ny

    def _arc(self, cx, cy, r, a0, sweep):
        segs = _arc_segs(cx, cy, r, a0, sweep)
        ex, ey = cx + r * math.cos(a0 + sweep), cy + r * math.sin(a0 + sweep)
        if self.down:
            self._begin()
            self.cur["segs"].extend(segs)
        else:
            self._end()
        self.x, self.y = ex, ey

    # ---- Befehle
    def run(self, data: bytes):
        i, n = 0, len(data)
        skip = False

        def rd():
            nonlocal i
            v = data[i] if i < n else 0
            i += 1
            return v
        while i < n:
            c = rd()
            if c == 0:
                break
            live = not skip
            skip = False
            sc = self.scale * self.unit
            if c >= 16 or c == 15:
                if c == 15 or not live:
                    continue
                dx, dy = _DIRS[c & 15]
                ln = (c >> 4) * sc
                self._line_to(self.x + dx * ln, self.y + dy * ln)
            elif c == 1:
                if live:
                    self.down = True
            elif c == 2:
                if live:
                    self.down = False
                    self._end()
            elif c == 3:
                v = rd()
                if live and v:
                    self.scale /= v
            elif c == 4:
                v = rd()
                if live:
                    self.scale *= v
            elif c == 5:
                if live:
                    self.stack.append((self.x, self.y))
            elif c == 6:
                if live and self.stack:
                    px, py = self.stack.pop()
                    self._end()
                    self.x, self.y = px, py
            elif c == 7:
                if self.big:
                    hi, lo = rd(), rd()
                    code = (hi << 8) | lo
                    if code == 0:
                        for _ in range(4):          # sub-shape 0: origin x/y, width, height (ignored)
                            rd()
                    elif code not in self.shapes and ((lo << 8) | hi) in self.shapes:
                        code = (lo << 8) | hi       # byte order of the file the other way round
                elif self.wide:
                    code = rd() | (rd() << 8)
                else:
                    code = rd()
                if live and self.depth < 8 and code in self.shapes:
                    saved = self.scale
                    self.depth += 1
                    self.run(self.shapes[code])
                    self.depth -= 1
                    self.scale = saved
            elif c == 8:
                dx, dy = _signed(rd()), _signed(rd())
                if live:
                    self._line_to(self.x + dx * sc, self.y + dy * sc)
            elif c == 9:
                while i < n:
                    dx, dy = _signed(rd()), _signed(rd())
                    if dx == 0 and dy == 0:
                        break
                    if live:
                        self._line_to(self.x + dx * sc, self.y + dy * sc)
            elif c == 10:
                r, b = rd() * sc, rd()
                if live:
                    cw = b > 127
                    s, cnt = (b >> 4) & 7, (b & 15) or 8
                    a0 = s * math.pi / 4
                    sweep = (-1 if cw else 1) * cnt * math.pi / 4
                    self._arc(self.x - r * math.cos(a0), self.y - r * math.sin(a0), r, a0, sweep)
            elif c == 11:
                so, eo, hi, lo, b = rd(), rd(), rd(), rd(), rd()
                if live:
                    r = (hi * 256 + lo) * sc
                    cw = b > 127
                    s, cnt = (b >> 4) & 7, b & 7
                    a0 = (s * 45 + so * 45 / 256) * math.pi / 180
                    if cw:
                        a1 = ((s - cnt) * 45 + eo * 45 / 256) * math.pi / 180
                        sweep = a1 - a0
                        while sweep >= 0:
                            sweep -= 2 * math.pi
                    else:
                        a1 = ((s + cnt) * 45 + eo * 45 / 256) * math.pi / 180
                        sweep = a1 - a0
                        while sweep <= 0:
                            sweep += 2 * math.pi
                    self._arc(self.x - r * math.cos(a0), self.y - r * math.sin(a0), r, a0, sweep)
            elif c == 12:
                dx, dy, bu = _signed(rd()), _signed(rd()), _signed(rd())
                if live:
                    self._bulge(dx * sc, dy * sc, bu / 127.0)
            elif c == 13:
                while i < n:
                    dx, dy = _signed(rd()), _signed(rd())
                    if dx == 0 and dy == 0:
                        break
                    bu = _signed(rd())
                    if live:
                        self._bulge(dx * sc, dy * sc, bu / 127.0)
            elif c == 14:
                skip = True                    # naechster Befehl nur fuer senkrechten Text

    def _bulge(self, dx, dy, bulge):
        d = math.hypot(dx, dy)
        if d < 1e-12:
            return
        if abs(bulge) < 1e-9:
            self._line_to(self.x + dx, self.y + dy)
            return
        h = d / 2
        sag = abs(bulge) * h
        r = (h * h + sag * sag) / (2 * sag)
        mx, my = self.x + dx / 2, self.y + dy / 2
        nx, ny = -dy / d, dx / d                        # linke Normale der Sehne
        off = (h * h - sag * sag) / (2 * sag)
        sgn = 1.0 if bulge > 0 else -1.0
        cx, cy = mx + nx * off * sgn, my + ny * off * sgn
        sx, sy = self.x, self.y
        a0 = math.atan2(sy - cy, sx - cx)
        self._arc(cx, cy, r, a0, 4 * math.atan(bulge))
        self.x, self.y = sx + dx, sy + dy              # Endpunkt exakt


def _read_shx_tables(data: bytes):
    """-> (kind, above, below, {code: bytes}) oder ValueError."""
    nl = data.find(b"\x1a")
    head = data[:nl].decode("latin-1").strip().lower() if nl > 0 else ""
    if not head.startswith("autocad-86") or nl < 0:
        raise ValueError("Keine SHX-Datei (Kopfzeile fehlt)")
    body = data[nl + 1:]
    shapes: dict[int, bytes] = {}
    if "unifont" in head:
        count, deflen = struct.unpack_from("<IH", body, 0)
        p = 6
        fdef = body[p:p + deflen]
        z = fdef.find(b"\0")
        above = fdef[z + 1] if z >= 0 and z + 2 < len(fdef) else 21
        below = fdef[z + 2] if z >= 0 and z + 3 < len(fdef) else 7
        p += deflen
        for _ in range(count):
            if p + 4 > len(body):
                break
            code, ln = struct.unpack_from("<HH", body, p)
            p += 4
            chunk = body[p:p + ln]
            p += ln
            z = chunk.find(b"\0")
            shapes[code] = chunk[z + 1:] if z >= 0 else chunk
        return "unifont", above or 21, below, shapes
    if "shapes" not in head:
        raise ValueError("Unbekannte SHX-Art: " + head)
    # Schluessel: drei Zahlen (erste, letzte, Anzahl) und danach Index (Nummer, Laenge) je Form.
    # Zur Sicherheit auch die Kurzform mit nur der Anzahl pruefen; es gilt die, bei der der Index aufgeht.
    for hdr in (6, 2):
        try:
            count = struct.unpack_from("<H", body, 4 if hdr == 6 else 0)[0]
            idx = [struct.unpack_from("<HH", body, hdr + 4 * k) for k in range(count)]
        except struct.error:
            continue
        start = hdr + 4 * count
        if start + sum(ln for _, ln in idx) > len(body) + 0 or count == 0:
            continue
        p = start
        for code, ln in idx:
            chunk = body[p:p + ln]
            p += ln
            z = chunk.find(b"\0")
            shapes[code] = chunk[z + 1:] if z >= 0 else chunk
        above, below = 21, 7
        if 0 in shapes and len(shapes[0]) >= 2:
            above, below = shapes[0][0], shapes[0][1]
        return "shapes", above or 21, below, shapes
    raise ValueError("SHX-Index nicht lesbar")


def _bigfont_def(chunk: bytes) -> bytes:
    """Command bytes of a bigfont character. The definition may begin with a null-terminated name (as in the other
    SHX kinds) or directly with the commands; a name is recognised by printable text up to the first 0 byte with
    commands behind it."""
    z = chunk.find(b"\0")
    if 1 <= z < len(chunk) - 1 and all(0x20 <= b < 0x7f for b in chunk[:z]):
        return chunk[z + 1:]
    return chunk


def _read_bigfont(data: bytes, nl: int):
    """SHX 'bigfont 1.0' (multi-byte character codes, e.g. gbcbig.shx), after the public file description:
    header line + 0x1A, WORD number of characters, WORD number of lead-byte ranges, that many pairs of bytes
    (first, last lead byte), then per character WORD code, WORD length, DWORD offset (from the start of the file)
    and behind the index the definitions. Character 0 holds the font description (above, below ...).
    -> (above, below, {code: bytes}, [(lo, hi) lead ranges]) or ValueError."""
    body = data[nl + 1:]
    if len(body) < 4:
        raise ValueError("Bigfont zu kurz")
    count, nranges = struct.unpack_from("<HH", body, 0)
    p = 4
    ranges = []
    for _ in range(nranges):
        if p + 2 > len(body):
            raise ValueError("Bigfont-Bereiche nicht lesbar")
        ranges.append((body[p], body[p + 1]))
        p += 2
    if p + 8 * count > len(body):
        raise ValueError("Bigfont-Index nicht lesbar")
    index = [struct.unpack_from("<HHI", body, p + 8 * k) for k in range(count)]
    base_abs = 0                      # offset counted from the start of the file; else from the end of the header
    if any(off + ln > len(data) for _, ln, off in index):
        base_abs = None
    shapes: dict[int, bytes] = {}
    for code, ln, off in index:
        for origin in ((0, nl + 1) if base_abs == 0 else (nl + 1,)):
            chunk = data[origin + off:origin + off + ln]
            if len(chunk) == ln and ln > 0 and chunk[-1] == 0:      # a definition ends with a 0 byte
                break
        else:
            continue
        # the code word: lead byte in a declared range -> (lead, trail); otherwise as it stands
        lead_hi, lead_lo = code >> 8, code & 255
        def is_lead(b):
            return any(a <= b <= c for a, c in ranges)
        if code > 255 and not is_lead(lead_hi) and is_lead(lead_lo):
            code = (lead_lo << 8) | lead_hi
        shapes[code] = _bigfont_def(chunk)
    if not shapes:
        raise ValueError("Bigfont ohne Zeichen")
    above, below = 21, 7
    if 0 in shapes and len(shapes[0]) >= 2:
        above, below = shapes[0][0], shapes[0][1]
    return above or 21, below, shapes, ranges


_BIG_CODECS = {"gb": ("gbk", "big5", "shift_jis", "cp949"), "big5": ("big5", "gbk", "shift_jis", "cp949"),
               "bg": ("big5", "gbk", "shift_jis", "cp949"), "jp": ("shift_jis", "gbk", "big5", "cp949"),
               "sj": ("shift_jis", "gbk", "big5", "cp949"), "kor": ("cp949", "gbk", "big5", "shift_jis"),
               "han": ("cp949", "gbk", "big5", "shift_jis")}


def _bigfont_char(code: int, name: str) -> str | None:
    """The Unicode character of a bigfont code: one byte as in Latin-1, two bytes through the code page the font
    name hints at (gb: GBK, big5, jp / sj: Shift-JIS, kor: Korean), otherwise the first that decodes."""
    if code < 256:
        return chr(code)
    order = ("gbk", "big5", "shift_jis", "cp949")
    low = name.lower()
    for key, codecs in _BIG_CODECS.items():
        if key in low:
            order = codecs
            break
    raw = bytes([code >> 8, code & 255])
    for codec in order:
        try:
            ch = raw.decode(codec)
        except UnicodeDecodeError:
            continue
        if len(ch) == 1:
            return ch
    return None


def parse_shx(data: bytes, name: str = "SHX") -> SLFont:
    nl = data.find(b"\x1a")
    head = data[:nl].decode("latin-1").strip().lower() if nl > 0 else ""
    if head.startswith("autocad-86") and "bigfont" in head:
        above, below, shapes, _ranges = _read_bigfont(data, nl)
        glyphs: dict[str, Glyph] = {}
        for code, raw in shapes.items():
            if code == 0:
                continue
            ch = _bigfont_char(code, name)
            if ch is None:
                continue
            it = _Interp(shapes, False, 1.0, big=True)
            it.run(raw)
            it._end()
            glyphs[ch] = Glyph(it.strokes, it.x)
        return SLFont(name, float(above), float(below), glyphs)
    kind, above, below, shapes = _read_shx_tables(data)
    wide = kind == "unifont"
    unit = 1.0
    glyphs: dict[str, Glyph] = {}
    for code, raw in shapes.items():
        if code == 0:
            continue
        if not wide and not (0 < code < 256):
            continue
        it = _Interp(shapes, wide, unit)
        it.run(raw)
        it._end()
        try:
            ch = chr(code)
        except ValueError:
            continue
        glyphs[ch] = Glyph(it.strokes, it.x)
    return SLFont(name, float(above), float(below), glyphs)


# ------------------------------------------------------------------ Verzeichnis der Schriften
_HERSHEY_NAMES = {
    "futural": "Hershey Futura", "futuram": "Hershey Futura Fett", "rowmans": "Hershey Roman einfach",
    "rowmand": "Hershey Roman doppelt", "rowmant": "Hershey Roman dreifach", "scripts": "Hershey Schreibschrift",
    "scriptc": "Hershey Schreibschrift komplex", "cursive": "Hershey Kursiv", "timesr": "Hershey Times",
    "timesrb": "Hershey Times Fett", "timesi": "Hershey Times Kursiv", "gothiceng": "Hershey Gotisch",
}
_cache: dict[str, SLFont] = {}
_files: dict[str, str] | None = None        # Anzeigename (klein) -> Dateipfad


def _scan(refresh: bool = False) -> dict[str, str]:
    global _files
    if _files is not None and not refresh:
        return _files
    found: dict[str, str] = {}
    for d in (BUILTIN_DIR, user_dir()):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in names:
            stem, ext = os.path.splitext(fn)
            ext = ext.lower()
            if ext not in (".jhf", ".shx"):
                continue
            nm = _HERSHEY_NAMES.get(stem.lower(), stem) if ext == ".jhf" else stem
            found[(nm + SUFFIX).lower()] = os.path.join(d, fn)
    _files = found
    _cache.clear()
    return found


def refresh() -> None:
    _scan(True)


def list_fonts() -> list[str]:
    """Anzeigenamen aller Einlinienschriften ("<Name> (Einlinie)"), sortiert."""
    return sorted((os.path.splitext(os.path.basename(p))[0] if p.lower().endswith(".shx")
                   else _HERSHEY_NAMES.get(os.path.splitext(os.path.basename(p))[0].lower(),
                                           os.path.splitext(os.path.basename(p))[0])) + SUFFIX
                  for p in _scan().values())


def is_single_line(name: str | None) -> bool:
    return bool(name) and str(name).lower() in _scan()


def load_font(name: str) -> SLFont | None:
    key = str(name or "").lower()
    path = _scan().get(key)
    if path is None:
        return None
    if key in _cache:
        return _cache[key]
    try:
        disp = name[:-len(SUFFIX)] if name.lower().endswith(SUFFIX.lower()) else name
        if path.lower().endswith(".shx"):
            with open(path, "rb") as f:
                font = parse_shx(f.read(), disp)
        else:
            with open(path, "r", encoding="latin-1") as f:
                font = parse_jhf(f.read(), disp)
    except (OSError, ValueError, struct.error):
        return None
    _cache[key] = font
    return font


def install_shx(path: str) -> str:
    """SHX-Datei pruefen und in den Benutzerordner kopieren. Gibt den Anzeigenamen zurueck."""
    with open(path, "rb") as f:
        data = f.read()
    parse_shx(data)                                   # wirft ValueError, wenn nicht lesbar
    d = user_dir()
    os.makedirs(d, exist_ok=True)
    dest = os.path.join(d, os.path.basename(path))
    if os.path.abspath(dest) != os.path.abspath(path):
        shutil.copyfile(path, dest)
    refresh()
    return os.path.splitext(os.path.basename(path))[0] + SUFFIX


# ------------------------------------------------------------------ Satz
_ACCENT = {"ä": "a", "ö": "o", "ü": "u", "Ä": "A", "Ö": "O", "Ü": "U"}


def _bbox_top(g: Glyph) -> float:
    ys = [sp["start"][1] for sp in g.strokes] + [s[-1] for sp in g.strokes for s in sp["segs"]]
    return max(ys) if ys else 0.0


def _translate(sp: dict, dx: float, dy: float, k: float, shear: float) -> dict:
    def T(x, y):
        return [(x + shear * y) * k + dx, y * k + dy]
    segs = []
    for s in sp["segs"]:
        if s[0] == "L":
            segs.append(["L", *T(s[1], s[2])])
        else:
            segs.append(["C", *T(s[1], s[2]), *T(s[3], s[4]), *T(s[5], s[6])])
    return {"start": T(*sp["start"]), "segs": segs, "closed": False}


def _char_strokes(font: SLFont, ch: str):
    """(Striche in Schrifteinheiten, Vorschub) eines Zeichens; Umlaute werden zusammengesetzt."""
    g = font.glyph(ch)
    if g is not None:
        return g.strokes, g.advance
    if ch in _ACCENT:
        base = font.glyph(_ACCENT[ch])
        if base is not None:
            top = _bbox_top(base) + font.cap * 0.14
            dot = font.cap * 0.05
            cx = base.advance / 2
            gap = base.advance * 0.2
            extra = [_line([(cx + s * gap - dot, top), (cx + s * gap + dot, top)]) for s in (-1, 1)]
            return list(base.strokes) + extra, base.advance
    if ch == "ß":
        s = font.glyph("s")
        if s is not None:
            sh = [_translate(sp, s.advance, 0, 1.0, 0.0) for sp in s.strokes]
            return list(s.strokes) + sh, s.advance * 2
    if ch == " " or ch == "\t":
        return [], font.cap * 0.6
    return [], font.cap * 0.6


def layout(text: str, p: dict):
    """Gleiche Rueckgabe wie textpath.glyphs(): (Glyphen, Zeilen, Massstab, None).
    Glyph = (Zeichen, Unterpfade in mm, (x, Grundlinie, Vorschub)); Zeile = (von, bis, Breite, Grundlinie)."""
    font = load_font(p["font"])
    size = float(p["height"])
    k = size / font.cap
    shear = 0.2 if p.get("italic") else 0.0
    if p.get("upper"):
        text = text.upper()
    line_h = font.cap * 1.6 * k + size * float(p["vspace"]) / 100.0
    out, lines = [], []
    gap = size * float(p["hspace"]) / 100.0
    for li, line in enumerate(text.split("\n")):
        x = 0.0
        base = -li * line_h
        start = len(out)
        for ch in line:
            strokes, adv = _char_strokes(font, ch)
            subs = [_translate(sp, x, base, k, shear) for sp in strokes]
            out.append((ch, subs, (x, base, adv * k)))
            x += adv * k + gap
        width = x - (gap if line else 0.0)
        lines.append((start, len(out), width, base))
    return out, lines, k, None
