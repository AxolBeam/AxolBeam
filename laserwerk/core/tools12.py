"""Stage 12 tools without a window: material test, focus / interval / kerf test,
variable text, bar codes, print & cut alignment, centre finder.

Test patterns are built as a separate Document: every field gets its own layer
(index 100 and up, never shown in the layer list), so the normal G-code path with
all its checks (work area, power cap) does the output."""
from __future__ import annotations

import datetime as _dt
import math
import os
import re
from dataclasses import dataclass, field

from .document import Document, Layer, Shape

TEST_LAYER0 = 100
PARAMS = ("power", "speed", "interval", "passes")
PARAM_LABEL = {"power": "Power", "speed": "Speed", "interval": "Interval", "passes": "Passes"}


def _rect(cx, cy, w, h, layer):
    return Shape("rect", layer, (1, 0, 0, 1, cx, cy), {"w": w, "h": h, "cr": 0})


def _text(s, x, y, height, layer, align_x="middle", angle=0.0):
    c, sn = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return Shape("text", layer, (c, sn, -sn, c, x, y), {"text": s, "font": "Arial", "height": height,
                                                        "align_x": align_x, "align_y": "middle"})


def _fmt_val(param, v):
    if param == "interval":
        return f"{v:.3f}".rstrip("0").rstrip(".")
    if param == "passes":
        return str(int(round(v)))
    return f"{v:g}" if abs(v - round(v)) > 1e-9 else str(int(round(v)))


def _steps(lo, hi, n):
    if n <= 1:
        return [float(lo)]
    return [lo + (hi - lo) * k / (n - 1) for k in range(n)]


@dataclass
class MaterialTest:
    ""
    mode: str = "fill"                   # line / fill (Material Setting: mode of every field)
    x_param: str = "power"
    x_count: int = 10
    x_min: float = 10.0
    x_max: float = 100.0
    y_param: str = "speed"
    y_count: int = 10
    y_min: float = 1000.0
    y_max: float = 6000.0
    width: float = 5.0                   # field size
    height: float = 5.0
    gap: float = 2.0
    x_center: float = 100.0
    y_center: float = 100.0
    # Material Setting: values that are not on an axis
    power: float = 30.0
    speed: float = 3000.0
    interval: float = 0.1
    passes: int = 1
    # Text Setting
    text: bool = True
    text_power: float = 15.0
    text_speed: float = 3000.0
    text_height: float = 2.5
    # Border Setting
    border: bool = True
    border_power: float = 20.0
    border_speed: float = 3000.0

    def values(self):
        """Steps rounded to what a person reads and types (speed whole mm/min, power 0.1 %),
        so the label and the burnt value are the same number."""
        def nice(param, vals):
            if param == "speed":
                return [float(round(v)) for v in vals]
            if param == "power":
                return [round(v, 1) for v in vals]
            if param == "interval":
                return [round(v, 3) for v in vals]
            return vals
        return (nice(self.x_param, _steps(self.x_min, self.x_max, self.x_count)),
                nice(self.y_param, _steps(self.y_min, self.y_max, self.y_count)))

    def build(self, width: float = 400.0, height: float = 400.0, labels: dict | None = None) -> Document:
        """The test as a document of its own; field (i, j) lies on layer 100 + j * x_count + i.
        `labels` names the parameters in the burnt text and the layer names (the window passes them in the
        chosen language, the core has no texts); missing ones fall back to PARAM_LABEL."""
        name = {**PARAM_LABEL, **(labels or {})}
        if self.x_param == self.y_param and self.x_count > 1 and self.y_count > 1:
            raise ValueError(f"{name[self.x_param]} steht auf beiden Achsen. Für eine Achse einen anderen "
                             "Wert wählen (oder Count 1).")
        doc = Document(width, height)
        xs, ys = self.values()
        fields = []
        nx, ny = len(xs), len(ys)
        pitch_x, pitch_y = self.width + self.gap, self.height + self.gap
        lab = self.text_height * 2.2 if self.text else 0.0
        # room for the row labels: as wide as the longest value (Arial ~0.6 x height per digit)
        row_w = (max(len(_fmt_val(self.y_param, v)) for v in ys) * 0.62 * self.text_height + 1.0) if self.text else 0.0
        total_w = nx * pitch_x - self.gap
        total_h = ny * pitch_y - self.gap
        x0 = self.x_center - total_w / 2
        y0 = self.y_center - total_h / 2
        k = TEST_LAYER0
        for j, yv in enumerate(ys):
            for i, xv in enumerate(xs):
                l = Layer(k, mode="fill" if self.mode == "fill" else "line",
                          action="engrave" if self.mode == "fill" else "score", auto_values=False)
                vals = {"power": self.power, "speed": self.speed, "interval": self.interval, "passes": self.passes}
                vals[self.x_param] = xv
                vals[self.y_param] = yv
                l.max_power, l.min_power = float(vals["power"]), 0.0
                l.speed, l.interval = float(vals["speed"]), max(0.01, float(vals["interval"]))
                l.passes = max(1, int(round(vals["passes"])))
                l.name = f"{name[self.x_param]} {_fmt_val(self.x_param, xv)} / " \
                         f"{name[self.y_param]} {_fmt_val(self.y_param, yv)}"
                doc.layers[k] = l
                fields.append(l)
                cx = x0 + i * pitch_x + self.width / 2
                cy = y0 + j * pitch_y + self.height / 2
                doc.add(_rect(cx, cy, self.width, self.height, k))
                k += 1
        # burn order by risk: the field with the least energy first (power x passes / speed,
        # for Fill also / interval), so a field that starts to flame comes last
        def energy(l):
            e = l.max_power * l.passes / max(1e-9, l.speed)
            return e / max(1e-9, l.interval) if self.mode == "fill" else e
        for rank, l in enumerate(sorted(fields, key=lambda l: (energy(l), l.index))):
            l.priority = rank
        nxt = len(fields)
        if self.text:
            t = Layer(k, mode="line", action="score", auto_values=False, max_power=self.text_power,
                      speed=self.text_speed, name="Text")
            t.priority = nxt
            nxt += 1
            doc.layers[k] = t
            for i, xv in enumerate(xs):
                doc.add(_text(_fmt_val(self.x_param, xv), x0 + i * pitch_x + self.width / 2,
                              y0 + total_h + lab / 2 + 0.5, self.text_height, k))
            for j, yv in enumerate(ys):           # right-aligned, ending just before the first column
                doc.add(_text(_fmt_val(self.y_param, yv), x0 - 1.0, y0 + j * pitch_y + self.height / 2,
                              self.text_height, k, "right"))
            doc.add(_text(name[self.x_param], self.x_center, y0 + total_h + lab * 1.5 + 1.0,
                          self.text_height, k))
            doc.add(_text(name[self.y_param], x0 - 1.0 - row_w - lab / 2, y0 + total_h / 2,
                          self.text_height, k, "middle", 90.0))
            k += 1
        if self.border:
            b = Layer(k, mode="line", action="score", auto_values=False, max_power=self.border_power,
                      speed=self.border_speed, name="Border")
            b.priority = nxt
            doc.layers[k] = b
            m = 1.0
            bx0 = x0 - (row_w + lab + 2.0 if self.text else 0.0) - m
            by0 = y0 - m
            bx1 = x0 + total_w + m
            by1 = y0 + total_h + (lab * 2 + 2.0 if self.text else 0.0) + m
            doc.add(_rect((bx0 + bx1) / 2, (by0 + by1) / 2, bx1 - bx0, by1 - by0, k))
        return doc


def focus_test(z_from: float, z_to: float, count: int, x: float, y: float, length: float = 20.0,
               spacing: float = 3.0, speed: float = 3000.0, power: float = 20.0) -> Document:
    """Lines side by side, each on its own layer with a Z offset (the thinnest line is the focus).
    Needs a Z axis and a valid reference; the caller checks that."""
    doc = Document()
    for k, z in enumerate(_steps(z_from, z_to, count)):
        idx = TEST_LAYER0 + k
        doc.layers[idx] = Layer(idx, mode="line", action="score", auto_values=False, speed=speed, max_power=power,
                                z_offset=float(z), name=f"Z {z:+.2f}")
        xx = x + k * spacing
        doc.add(Shape("path", idx, (1, 0, 0, 1, 0, 0), {"subpaths": [{"start": [xx, y], "segs": [["L", xx, y + length]],
                                                                       "closed": False}]}))
        doc.add(_text(f"{z:+.1f}", xx, y - 2.5, 1.8, TEST_LAYER0 + count, "middle", 90.0))
    doc.layers[TEST_LAYER0 + count] = Layer(TEST_LAYER0 + count, mode="line", action="score", auto_values=False,
                                            speed=speed, max_power=power * 0.7, name="Text")
    return doc


def interval_test(intervals, x: float, y: float, size: float = 8.0, gap: float = 3.0, speed: float = 3000.0,
                  power: float = 30.0) -> Document:
    doc = Document()
    for k, iv in enumerate(intervals):
        idx = TEST_LAYER0 + k
        doc.layers[idx] = Layer(idx, mode="fill", action="engrave", auto_values=False, speed=speed, max_power=power,
                                interval=float(iv), name=f"Interval {iv:g}")
        cx = x + k * (size + gap) + size / 2
        doc.add(_rect(cx, y + size / 2, size, size, idx))
        doc.add(_text(f"{iv:g}", cx, y - 2.0, 1.8, TEST_LAYER0 + len(intervals)))
    doc.layers[TEST_LAYER0 + len(intervals)] = Layer(TEST_LAYER0 + len(intervals), mode="line", action="score",
                                                     auto_values=False, speed=speed, max_power=power * 0.6,
                                                     name="Text")
    return doc


def kerf_test(nominal: float = 3.0, step: float = 0.05, count: int = 9, x: float = 20.0, y: float = 20.0,
              depth: float = 10.0, cut_speed: float = 600.0, cut_power: float = 100.0, passes: int = 1) -> Document:
    """Laserwerk addition: a comb with slots around the nominal thickness (e.g. 2.80 … 3.20 mm),
    each labelled, to find the press fit for the plate."""
    doc = Document()
    widths = [nominal + step * (k - (count - 1) / 2) for k in range(count)]
    pitch = max(widths) + 5.0
    W = count * pitch + 5.0
    H = depth + 12.0
    pts = [(x, y), (x + W, y), (x + W, y + H)]
    cx = x + W
    for k in reversed(range(count)):
        mid = x + 5.0 + k * pitch + pitch / 2 - 2.5
        a, b = mid + widths[k] / 2, mid - widths[k] / 2
        pts += [(a, y + H), (a, y + H - depth), (b, y + H - depth), (b, y + H)]
    pts += [(x, y + H)]
    doc.layers[TEST_LAYER0] = Layer(TEST_LAYER0, mode="line", action="cut", auto_values=False, speed=cut_speed,
                                    max_power=cut_power, passes=passes, name="Kamm")
    doc.add(Shape("path", TEST_LAYER0, (1, 0, 0, 1, 0, 0), {"subpaths": [{"pts": pts, "closed": True}]}))
    doc.layers[TEST_LAYER0 + 1] = Layer(TEST_LAYER0 + 1, mode="line", action="score", auto_values=False,
                                        speed=3000.0, max_power=15.0, name="Text")
    for k in range(count):
        mid = x + 5.0 + k * pitch + pitch / 2 - 2.5
        doc.add(_text(f"{widths[k]:.2f}", mid, y + (H - depth) / 2, 1.6, TEST_LAYER0 + 1, "middle", 90.0))
    doc.kerf_widths = widths
    return doc






VAR_MODES = ("normal", "serial", "datetime", "merge", "cutsetting", "laserwerk")
VAR_MODE_LABEL = {"normal": "Normal", "serial": "Serial Number", "datetime": "Date/Time", "merge": "Merge/CSV",
                  "cutsetting": "Cut Setting", "laserwerk": "AxolBeam-Codes (alt)"}
CSV_ENCODINGS = ("auto", "utf-8", "ansi", "utf-16")
CSV_DELIMS = ("auto", ",", ";", "\t", "|")


@dataclass
class VarText:
    """The Variable Text window: Start, End, Current, Advance By, Auto-Advance, CSV file.
    Current runs between Start and End and wraps at both ends (above End back to Start,
    below Start to End)."""
    start: int = 0
    end: int = 999
    current: int = 0
    step: int = 1
    auto_advance: bool = False
    csv_path: str = ""
    csv_header: bool = False
    csv_delimiter: str = "auto"
    csv_encoding: str = "auto"
    _rows: list = field(default_factory=list, repr=False)
    csv_info: str = field(default="", repr=False)

    def load_csv(self, path: str, encoding: str | None = None, delimiter: str | None = None,
                 header: bool | None = None) -> str:
        """Read the file (UTF-8 with or without BOM, UTF-16, ANSI = cp1252), find the delimiter
        (comma, semicolon as the German Excel writes it, tab), drop the header line if asked.
        End becomes the last row. Raises ValueError with a readable message."""
        import csv
        if encoding is not None:
            self.csv_encoding = encoding
        if delimiter is not None:
            self.csv_delimiter = delimiter
        if header is not None:
            self.csv_header = bool(header)
        try:
            with open(path, "rb") as f:
                raw = f.read()
        except OSError as e:
            raise ValueError(f"CSV-Datei nicht lesbar: {e}") from e
        text, used = _decode_csv(raw, self.csv_encoding)
        delim = self.csv_delimiter
        # Excel writes 'sep=;' as the first line: it names the delimiter and is no data row
        m = re.match(r"\s*sep=(.)\s*(?:\r\n|\n|\r|$)", text)
        if m:
            text = text[m.end():]
            if delim in ("auto", "", None):
                delim = m.group(1)
        if delim in ("auto", "", None):
            delim = _sniff_delim(text)
        elif delim in ("tab", "\\t"):
            delim = "\t"
        import io
        # one stream, not splitlines(): a quoted field may hold a line break
        rows = [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delim)]
        while rows and not any(c.strip() for c in rows[-1]):
            rows.pop()
        self.header_row = rows[0] if (self.csv_header and rows) else []
        if self.csv_header and rows:
            rows = rows[1:]
        self._rows = rows
        self.csv_path = path
        if rows:
            self.start = 0 if self.start < 0 or self.start >= len(rows) else self.start
            self.end = len(rows) - 1
            if not (self.start <= self.current <= self.end):
                self.current = self.start
        shown = {"\t": "Tab"}.get(delim, delim)
        self.csv_info = f"{len(rows)} Zeilen, Trenner {shown}, {used}" + (", mit Kopfzeile" if self.csv_header else "")
        return self.csv_info

    def clear_csv(self):
        self._rows, self.csv_path, self.csv_info = [], "", ""

    def row(self, k: int) -> list:
        return self._rows[k] if 0 <= k < len(self._rows) else []

    def wrap(self, v: int) -> int:
        lo, hi = min(self.start, self.end), max(self.start, self.end)
        if v > hi:
            return lo
        if v < lo:
            return hi
        return v

    def advance(self, direction: int = 1):
        """Next (direction 1) or Previous (-1) by Advance By, wrapping at both ends."""
        step = self.step if self.step else 1
        lo, hi = min(self.start, self.end), max(self.start, self.end)
        v = self.current + step * (1 if direction >= 0 else -1)
        if v > hi or v < lo:
            # wrap around the range (Advance By larger than the range keeps counting, not back to Start)
            v = lo + (v - lo) % (hi - lo + 1)
        self.current = v

    def reset(self):
        self.current = self.start

    def state(self) -> dict:
        return {"start": self.start, "end": self.end, "current": self.current, "step": self.step,
                "auto_advance": self.auto_advance, "csv_path": self.csv_path, "csv_header": self.csv_header,
                "csv_delimiter": self.csv_delimiter, "csv_encoding": self.csv_encoding}

    def load_state(self, d: dict):
        for k in ("start", "end", "current", "step"):
            if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool):
                setattr(self, k, int(d[k]))
        self.auto_advance = bool(d.get("auto_advance", self.auto_advance))
        for k, ok in (("csv_delimiter", CSV_DELIMS), ("csv_encoding", CSV_ENCODINGS)):
            if d.get(k) in ok:
                setattr(self, k, d[k])
        self.csv_header = bool(d.get("csv_header", self.csv_header))
        p = d.get("csv_path") or ""
        if isinstance(p, str) and p and os.path.isfile(p):
            cur = self.current
            try:
                self.load_csv(p)
                self.current = self.wrap(cur)
            except ValueError:
                self.clear_csv()


def _decode_csv(raw: bytes, enc: str) -> tuple[str, str]:
    if enc == "auto" and raw[:2] not in (b"\xff\xfe", b"\xfe\xff") and len(raw) >= 4 and len(raw) % 2 == 0:
        # UTF-16 without BOM: almost every second byte is 0 for Latin text
        half = len(raw) // 2
        odd, even = raw[1::2].count(0), raw[0::2].count(0)
        for zeros, codec in ((odd, "utf-16-le"), (even, "utf-16-be")):
            if zeros >= 0.4 * half and raw.count(0) < 0.75 * len(raw):
                try:
                    return raw.decode(codec), "UTF-16"
                except UnicodeDecodeError:
                    break
    if enc == "utf-16" or (enc == "auto" and raw[:2] in (b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16"), "UTF-16"
        except UnicodeDecodeError as e:
            raise ValueError(f"Datei ist kein UTF-16: {e}") from e
    if enc == "ansi":
        return raw.decode("cp1252", errors="replace"), "ANSI"
    try:
        return raw.decode("utf-8-sig"), "UTF-8"
    except UnicodeDecodeError:
        if enc == "utf-8":
            raise ValueError("Datei ist kein UTF-8 (Kodierung ANSI wählen)")
        return raw.decode("cp1252", errors="replace"), "ANSI"


def _sniff_delim(text: str) -> str:
    """The delimiter that splits the first lines into the same number of columns most often."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    best, score = ",", -1
    for d in (";", ",", "\t", "|"):
        counts = [ln.count(d) for ln in lines]
        if not counts or max(counts) == 0:
            continue
        same = sum(1 for c in counts if c == counts[0] and c > 0)
        sc = same * 100 + counts[0]
        if sc > score:
            best, score = d, sc
    return best


def _quoted(fmt: str, i: int):
    """At a single quote: ('literal', next index). Two quotes give one quote."""
    if fmt.startswith("''", i):
        return "'", i + 2
    j = fmt.find("'", i + 1)
    if j < 0:
        return fmt[i + 1:], len(fmt)
    return fmt[i + 1:j], j + 1


BAD_SERIAL = "bad serial format"


def format_serial(fmt: str, value: int) -> str:
    """Serial Number codes: d decimal, h / H hexadecimal lower / upper case, a leading 0 pads with
    zeros; the number of letters is the width (a longer number keeps its rightmost digits).
    One code block per text, no mixing of decimal and hex; text in single quotes is literal."""
    out, runs, i, n = [], [], 0, len(fmt)
    while i < n:
        ch = fmt[i]
        if ch == "'":
            lit, i = _quoted(fmt, i)
            out.append(lit)
            continue
        pad = ch == "0" and i + 1 < n and fmt[i + 1] in "dhH"
        j = i + 1 if pad else i
        if j < n and fmt[j] in "dhH":
            k = j
            while k < n and fmt[k] == fmt[j]:
                k += 1
            runs.append((fmt[j], k - j, pad))
            out.append(None)
            i = k
            continue
        out.append(ch)
        i += 1
    if not runs:
        return "".join(out)
    if len(runs) > 1:
        return BAD_SERIAL
    letter, width, pad = runs[0]
    neg = value < 0
    v = abs(int(value))
    s = str(v) if letter == "d" else (f"{v:x}" if letter == "h" else f"{v:X}")
    if len(s) > width:
        s = s[-width:]
    elif pad:
        s = s.zfill(width)
    s = ("-" + s) if neg else s
    return "".join(s if p is None else p for p in out)


_DAYS = {"de": ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
         "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")}
_MONTHS = {"de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
                  "November", "Dezember"),
           "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                  "November", "December")}


_WIN_TZ = {"W. Europe Standard Time": "CET", "W. Europe Daylight Time": "CEST",
           "Mitteleuropäische Zeit": "CET", "Mitteleuropäische Sommerzeit": "CEST",
           "GMT Standard Time": "GMT", "GMT Daylight Time": "BST", "UTC": "UTC",
           "Coordinated Universal Time": "UTC"}


def _tz_short(now: _dt.datetime) -> str:
    """Time zone abbreviation (CET/CEST). Windows names the zone in words
    ("W. Europe Standard Time"): known names are shortened, others become UTC+hh:mm."""
    loc = now.astimezone() if now.tzinfo is None else now
    name = loc.tzname() or ""
    if name and " " not in name:
        return name
    if name in _WIN_TZ:
        return _WIN_TZ[name]
    off = loc.utcoffset() or _dt.timedelta(0)
    mins = int(off.total_seconds() // 60)
    sign = "+" if mins >= 0 else "-"
    return f"UTC{sign}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}"


def format_datetime(fmt: str, now: _dt.datetime | None = None, lang: str = "de") -> str:
    """Date/Time codes: d dd ddd dddd, M MM MMM MMMM, yy yyyy, h hh (12 h with AP), H HH, m mm,
    s ss, z zzz, AP/A/ap/a, t, w (ISO week), W (ISO year and week); 'text' literal, '' a quote."""
    now = now or _dt.datetime.now()
    lang = lang if lang in _DAYS else "de"
    ampm = bool(re.search(r"(?<!')[Aa][Pp]?", re.sub(r"'[^']*'", "", fmt)))
    out, i, n = [], 0, len(fmt)
    while i < n:
        ch = fmt[i]
        if ch == "'":
            lit, i = _quoted(fmt, i)
            out.append(lit)
            continue
        run = 1
        while i + run < n and fmt[i + run] == ch:
            run += 1
        if ch in "dM":
            k = min(run, 4)
            if ch == "d":
                wd = now.weekday()
                out.append([str(now.day), f"{now.day:02d}", _DAYS[lang][wd][:3], _DAYS[lang][wd]][k - 1])
            else:
                mo = now.month - 1
                out.append([str(now.month), f"{now.month:02d}", _MONTHS[lang][mo][:3], _MONTHS[lang][mo]][k - 1])
            i += k
        elif ch == "y":
            if run >= 4:
                out.append(f"{now.year:04d}")
                i += 4
            elif run >= 2:
                out.append(f"{now.year % 100:02d}")
                i += 2
            else:
                out.append("y")
                i += 1
        elif ch in "hHmsz":
            k = min(run, 3 if ch == "z" else 2)
            if ch == "z" and k == 2:
                k = 1
            if ch == "h":
                hv = (now.hour % 12 or 12) if ampm else now.hour
                out.append(f"{hv:02d}" if k == 2 else str(hv))
            elif ch == "H":
                out.append(f"{now.hour:02d}" if k == 2 else str(now.hour))
            elif ch == "m":
                out.append(f"{now.minute:02d}" if k == 2 else str(now.minute))
            elif ch == "s":
                out.append(f"{now.second:02d}" if k == 2 else str(now.second))
            else:
                ms = now.microsecond // 1000
                out.append(f"{ms:03d}" if k == 3 else (f"{ms:03d}".rstrip("0") or "0"))
            i += k
        elif ch in "Aa":
            pm = now.hour >= 12
            s = "PM" if pm else "AM"
            out.append(s if ch == "A" else s.lower())
            i += 2 if i + 1 < n and fmt[i + 1] in "Pp" else 1
        elif ch == "t":
            out.append(_tz_short(now))
            i += 1
        elif ch == "w":
            out.append(str(now.isocalendar()[1]))
            i += 1
        elif ch == "W":
            y, w, _ = now.isocalendar()
            out.append(f"{y}/{w:02d}")          # like the reference docs: 2025/51
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def format_merge(fmt: str, row: list) -> str:
    """Merge/CSV: %0 is the first column of the row, %1 the second ... (a missing column is empty)."""
    return re.sub(r"%(\d+)", lambda m: row[int(m.group(1))] if int(m.group(1)) < len(row) else "", fmt)


def _num(v) -> str:
    v = float(v)
    return str(int(round(v))) if abs(v - round(v)) < 1e-9 else f"{v:.3f}".rstrip("0").rstrip(".")


def format_cutsetting(fmt: str, layer_of, layer: int, laser_name: str = "") -> str:
    """Cut Setting codes: C<n> takes the values of layer n for the rest; s/S speed (S with mm/min),
    p/P max power (P with %), m/M min power, n passes, d/D DPI, i/I interval (I with mm),
    L laser name (L<start>,<count> a part), z/Z Z offset, q/Q Q-pulse (ns), k/K frequency (kHz).
    'text' is literal, other characters pass through."""
    owner_layers = getattr(getattr(layer_of, "__self__", None), "layers", None)
    if isinstance(owner_layers, dict):
        # Document.layer() creates a missing layer: C99 must not add layer 99 to the document
        from .document import Layer as _Layer
        _get = layer_of

        def layer_of(k, _get=_get):
            return _get(k) if k in owner_layers else _Layer(k)
    out, i, n = [], 0, len(fmt)
    cur = layer
    while i < n:
        ch = fmt[i]
        if ch == "'":
            lit, i = _quoted(fmt, i)
            out.append(lit)
            continue
        if ch == "C" and i + 1 < n and fmt[i + 1].isdigit():
            j = i + 1
            while j < n and fmt[j].isdigit():
                j += 1
            cur = int(fmt[i + 1:j])
            i = j
            continue
        l = layer_of(cur)
        if ch == "L":
            j = i + 1
            m = re.match(r"(\d+)(?:,(\d+))?", fmt[j:])
            name = laser_name or ""
            if m:
                a = int(m.group(1))
                name = name[a:a + int(m.group(2))] if m.group(2) else name[a:]
                j += m.end()
            out.append(name)
            i = j
            continue
        iv = max(1e-9, float(getattr(l, "interval", 0.1) or 0.1))
        val = {"s": lambda: _num(l.speed), "S": lambda: _num(l.speed) + " mm/min",
               "p": lambda: _num(l.max_power), "P": lambda: _num(l.max_power) + "%",
               "m": lambda: _num(l.min_power), "M": lambda: _num(l.min_power) + "%",
               "n": lambda: str(int(l.passes)), "d": lambda: _num(round(25.4 / iv)),
               "D": lambda: _num(round(25.4 / iv)), "i": lambda: _num(iv), "I": lambda: _num(iv) + " mm",
               "z": lambda: _num(l.z_offset), "Z": lambda: _num(l.z_offset) + " mm",
               "q": lambda: _num(getattr(l, "q_pulse", 0.0)), "Q": lambda: _num(getattr(l, "q_pulse", 0.0)) + " ns",
               "k": lambda: _num(getattr(l, "frequency", 0.0)),
               "K": lambda: _num(getattr(l, "frequency", 0.0)) + " kHz"}.get(ch)
        out.append(val() if val else ch)
        i += 1
    return "".join(out)


def var_mode_of(p: dict) -> str:
    """Mode of a text shape: 'normal' unless it is variable; old variable texts without a mode
    keep the Laserwerk codes."""
    if not p.get("variable"):
        return "normal"
    m = p.get("var_mode")
    return m if m in VAR_MODES else "laserwerk"


def render_variable(p: dict, vt: VarText, doc: Document | None = None, layer: int = 0,
                    now: _dt.datetime | None = None, laser_name: str = "", lang: str = "de") -> str:
    """Output text of one text shape (params p) for the current state of the window."""
    mode = var_mode_of(p)
    fmt = p.get("format", p.get("text", ""))
    if mode == "normal":
        return p.get("text", "")
    try:
        off = int(p.get("var_offset", 0) or 0)
    except (TypeError, ValueError):
        off = 0
    value = vt.current + off
    if mode == "serial":
        return format_serial(fmt, value)
    if mode == "datetime":
        return format_datetime(fmt, now, lang)
    if mode == "merge":
        return format_merge(fmt, vt.row(value))
    if mode == "cutsetting":
        lay = (lambda k: doc.layer(k)) if doc is not None else (lambda k: Layer(k))
        return format_cutsetting(fmt, lay, layer, laser_name)
    l = doc.layer(layer) if doc is not None else Layer(layer)
    vt2 = vt if not off else _shifted(vt, off)
    return format_vartext(fmt, vt2, now, layer_values={"power": l.max_power, "speed": l.speed,
                                                       "interval": l.interval, "passes": l.passes})


def _shifted(vt: VarText, off: int) -> VarText:
    import copy as _copy
    v = _copy.copy(vt)
    v.current = vt.current + off
    return v


_TOKEN = re.compile(r"%(\d*)(mo|n|d|h|m|s|y|D|M|Y|H|S)|\{(\d+)\}|\[([^\]]+)\]")


def format_vartext(fmt: str, vt: VarText, now: _dt.datetime | None = None, layer_values: dict | None = None) -> str:
    """Laserwerk codes of the first version (mode 'laserwerk', kept for older files):
    %n serial number, %3n zero-padded to 3 digits; {0}, {1} CSV column of the current row;
    [name] cut setting value of the layer (power, speed, interval, passes);
    date/time: %y year, %mo month, %d day, %h hour, %m minute, %s second (all zero-padded);
    %D weekday, %M month name, %Y two-digit year."""
    now = now or _dt.datetime.now()

    def sub(m):
        width, code, col, setting = m.group(1), m.group(2), m.group(3), m.group(4)
        if col is not None:
            r = vt.row(vt.current)
            return r[int(col)] if int(col) < len(r) else ""
        if setting is not None:
            v = (layer_values or {}).get(setting.strip().lower())
            return "" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))
        if code == "n":
            return str(vt.current).zfill(int(width)) if width else str(vt.current)
        return {"y": f"{now.year:04d}", "mo": f"{now.month:02d}", "d": f"{now.day:02d}", "h": f"{now.hour:02d}",
                "m": f"{now.minute:02d}", "s": f"{now.second:02d}", "D": now.strftime("%A"),
                "M": now.strftime("%B"), "Y": f"{now.year % 100:02d}", "H": f"{now.hour:02d}",
                "S": f"{now.second:02d}"}[code]
    return _TOKEN.sub(sub, fmt)


def resolve_vartext(doc: Document, vt: VarText, now: _dt.datetime | None = None, laser_name: str = "",
                    lang: str = "de") -> Document:
    """A copy of the document with every variable text filled in (for output)."""
    import copy
    d2 = copy.deepcopy(doc)
    for s in d2.shapes:
        if s.kind == "text" and s.params.get("variable"):
            s.params["text"] = render_variable(s.params, vt, d2, s.layer, now, laser_name, lang)
    return d2


# ======================================================================== bar codes
BARCODES = ("qr", "datamatrix", "code128", "code39", "ean13")
BARCODE_LABEL = {"qr": "QR Code", "datamatrix": "Data Matrix", "code128": "Code 128", "code39": "Code 39",
                 "ean13": "EAN-13"}


def check_barcode_data(kind: str, data: str) -> list[str]:
    """Raises ValueError for content the code cannot carry; returns notes on what was adapted."""
    notes = []
    if not data:
        raise ValueError("Der Inhalt ist leer")
    if kind == "ean13":
        if not data.isdigit() or len(data) not in (12, 13):
            raise ValueError("EAN-13 braucht 12 Ziffern (oder 13 mit Prüfziffer)")
        digits = [int(c) for c in data[:12]]
        check = (10 - sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits)) % 10) % 10
        if len(data) == 13 and int(data[12]) != check:
            raise ValueError(f"Prüfziffer falsch: {data[12]} angegeben, richtig ist {check} "
                             f"({data[:12]}{check})")
        if len(data) == 12:
            notes.append(f"EAN-13: Prüfziffer {check} ergänzt")
    if kind == "code39":
        if data != data.upper():
            raise ValueError("Code 39 kennt nur Großbuchstaben (A-Z, 0-9, - . $ / + % Leerzeichen)")
        bad = sorted({c for c in data if c not in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%"})
        if bad:
            raise ValueError("Code 39 kann diese Zeichen nicht: " + " ".join(bad))
    if kind in ("code128", "datamatrix"):
        # the libraries used take plain ASCII only (Umlauts, ß, € ... fail deep inside)
        bad = sorted({c for c in data if ord(c) > 127})
        if bad:
            name = BARCODE_LABEL[kind]
            raise ValueError(f"{name} kann hier nur ASCII-Zeichen, nicht: " + " ".join(bad) +
                             " (Umlaute umschreiben, z. B. ä → ae, oder QR Code nehmen)")
    return notes


def barcode_matrix(kind: str, data: str):
    """Modules as rows of 0/1 (1 = dark). 1-D codes give one row."""
    check_barcode_data(kind, data)
    if kind == "qr":
        import segno
        q = segno.make_qr(data, error="m")
        return [list(map(int, row)) for row in q.matrix]
    if kind == "datamatrix":
        from ppf.datamatrix import DataMatrix
        return [list(map(int, row)) for row in DataMatrix(data).matrix]
    import barcode
    name = {"code128": "code128", "code39": "code39", "ean13": "ean13"}[kind]
    opts = {"add_checksum": False} if kind == "code39" else {}
    try:
        code = barcode.get_barcode_class(name)(data, **opts)
        bits = code.build()[0]
    except Exception as e:      # noqa: BLE001 - library errors are English and technical
        raise ValueError(f"{BARCODE_LABEL[kind]} lässt sich aus diesem Inhalt nicht bilden ({e})") from e
    return [[int(c) for c in bits]]


def barcode_shape(kind: str, data: str, size: float, x: float, y: float, layer: int, quiet: int = 2,
                  bar_height: float | None = None) -> Shape:
    """Dark modules as closed rectangles merged per row run (one path shape, fill layer).
    size is the width of the code itself; `quiet` (modules of free margin to keep around it) is
    only stored, the burnt shape has no margin (kept for older calls)."""
    notes = check_barcode_data(kind, data)
    m = barcode_matrix(kind, data)
    q = max(0, int(quiet))
    rows, cols = len(m), max(len(r) for r in m)
    if rows == 1:
        mod = size / cols
        inner = mod * cols
        h = bar_height or size * 0.4
        runs = []
        r = m[0]
        c = 0
        while c < cols:
            if r[c]:
                c0 = c
                while c < cols and r[c]:
                    c += 1
                runs.append((c0, c))
            else:
                c += 1
        subs = []
        for c0, c1 in runs:
            x0, x1 = c0 * mod - inner / 2, c1 * mod - inner / 2
            subs.append({"pts": [(x0, -h / 2), (x1, -h / 2), (x1, h / 2), (x0, h / 2)], "closed": True})
    else:
        mod = size / max(rows, cols)
        inner = mod * max(rows, cols)
        subs = []
        for ri, r in enumerate(m):
            c = 0
            while c < len(r):
                if r[c]:
                    c0 = c
                    while c < len(r) and r[c]:
                        c += 1
                    xa, xb = c0 * mod - inner / 2, c * mod - inner / 2
                    yt = inner / 2 - ri * mod
                    subs.append({"pts": [(xa, yt - mod), (xb, yt - mod), (xb, yt), (xa, yt)], "closed": True})
                else:
                    c += 1
    s = Shape("path", layer, (1, 0, 0, 1, x, y), {"subpaths": subs})
    s.params["barcode"] = {"kind": kind, "data": data, "size": size, "quiet": q, "notes": notes}
    # the overlapping row runs are one area: weld them so Fill and the outline are clean
    from .curves import to_curves
    if rows > 1 and subs:
        s.params["subpaths"] = [to_curves(sp) for sp in _union_rects(subs)]
    return s


def _union_rects(subs: list[dict]) -> list[dict]:
    """Union of axis-parallel rectangles: one Clipper call on straight lines
    (milliseconds even for a QR with 57 modules, outlines exact to the module)."""
    import pyclipr
    c = pyclipr.Clipper()
    c.scaleFactor = 10000
    c.addPaths([[tuple(p) for p in sp["pts"]] for sp in subs], pyclipr.Subject)
    paths = c.execute(pyclipr.Union, pyclipr.FillRule.NonZero)
    out = []
    for p in paths:
        pts = [(round(float(x), 6), round(float(y), 6)) for x, y in p]
        # drop points in the middle of a straight run
        keep = []
        n = len(pts)
        for i in range(n):
            (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[(i + 1) % n]
            if abs((x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)) > 1e-9:
                keep.append((x1, y1))
        if len(keep) >= 3:
            out.append({"pts": keep, "closed": True})
    return out


# ======================================================================== print & cut, centre finder
def align_two_points(doc_a, doc_b, real_a, real_b, scale: bool = False):
    """Affine (a b c d e f) that moves the document marks A, B onto the real ones:
    rotation + translation, with uniform scale if asked."""
    ax, ay = doc_a
    bx, by = doc_b
    rax, ray = real_a
    rbx, rby = real_b
    v1 = (bx - ax, by - ay)
    v2 = (rbx - rax, rby - ray)
    l1, l2 = math.hypot(*v1), math.hypot(*v2)
    if l1 < 1e-9 or l2 < 1e-9:
        raise ValueError("Die zwei Marken liegen aufeinander")
    ang = math.atan2(v2[1], v2[0]) - math.atan2(v1[1], v1[0])
    k = l2 / l1 if scale else 1.0
    c, s = math.cos(ang) * k, math.sin(ang) * k
    e = rax - (c * ax - s * ay)
    f = ray - (s * ax + c * ay)
    return (c, s, -s, c, e, f)


def alignment_report(doc_a, doc_b, real_a, real_b) -> dict:
    """What the alignment does, in numbers a person can check: angle (degrees, -180..180, counter-clockwise),
    shift of the middle between the marks, and the distance of the marks in the drawing and on the workpiece."""
    v1 = (doc_b[0] - doc_a[0], doc_b[1] - doc_a[1])
    v2 = (real_b[0] - real_a[0], real_b[1] - real_a[1])
    ang = math.degrees(math.atan2(v2[1], v2[0]) - math.atan2(v1[1], v1[0]))
    ang = (ang + 180.0) % 360.0 - 180.0
    return {"angle": ang + 0.0, "doc_length": math.hypot(*v1), "real_length": math.hypot(*v2),
            "dx": (real_a[0] + real_b[0] - doc_a[0] - doc_b[0]) / 2,
            "dy": (real_a[1] + real_b[1] - doc_a[1] - doc_b[1]) / 2}


def circle_from_3(p1, p2, p3):
    """Centre and radius through three points on the edge of a circle."""
    (x1, y1), (x2, y2), (x3, y3) = p1, p2, p3
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9:
        raise ValueError("Die drei Punkte liegen auf einer Linie")
    s1, s2, s3 = x1 * x1 + y1 * y1, x2 * x2 + y2 * y2, x3 * x3 + y3 * y3
    ux = (s1 * (y2 - y3) + s2 * (y3 - y1) + s3 * (y1 - y2)) / d
    uy = (s1 * (x3 - x2) + s2 * (x1 - x3) + s3 * (x2 - x1)) / d
    return (ux, uy), math.hypot(x1 - ux, y1 - uy)


# ======================================================================== rotary, taper warp
def rotary_factor(r: dict) -> float:
    ""
    if not r.get("enabled"):
        return 1.0
    d = r.get("roller_diameter", 20.0) if r.get("kind", "roller") == "roller" else r.get("object_diameter", 70.0)
    per_turn = 360.0 if (r.get("axis") == "A" and r.get("a_units", "mm") == "deg") \
        else float(r.get("mm_per_rotation", 100.0))
    return per_turn / (math.pi * max(1e-6, float(d)))


_Y_WORD = re.compile(r"(?<![A-Za-z$])Y(?=[-+.\d])")


def rotary_a_lines(lines: list[str]) -> list[str]:
    """Rotary on the A axis: every Y word of a motion line becomes A (the head stays on its Y,
    the object turns). Comments, $-commands and other lines stay as they are."""
    out = []
    for ln in lines:
        s = ln.lstrip()
        if not s or s[0] in "$;(%" or s.startswith(("M", "G4 ", "G4P", "G28", "G30", "G92")):
            out.append(ln)
            continue
        code, sep, comment = ln.partition(";")
        parts = re.split(r"(\([^)]*\))", code)             # never inside ( comments )
        parts = [p if k % 2 else _Y_WORD.sub("A", p) for k, p in enumerate(parts)]
        out.append("".join(parts) + sep + comment)
    return out


TAPER_SIDES = ("left", "right", "top")


def taper_warp_shapes(shapes, top_d: float, bottom_d: float, length: float, top_side: str = "left",
                      step: float = 0.5) -> tuple[list, list[str]]:
    """Taper Warp: artwork for a tapered object (cup, tumbler) on the rotary.
    The object's length runs along X (top end left or right) or along Y (top end up = 'top').
    At a place with diameter D the other direction is stretched by D_max / D about the centre of
    the artwork, so the turn (which is set up for the largest diameter) puts the same surface
    length there. The diameter changes linearly from the top end over `length`; the top end
    sits at the edge of the artwork on that side. Returns pairs (old shape, new path shape)
    and notes."""
    if top_d <= 0 or bottom_d <= 0 or length <= 0:
        raise ValueError("Durchmesser und Länge müssen größer als 0 sein")
    if top_side not in TAPER_SIDES:
        raise ValueError(f"Lage der Oberseite: {top_side}")
    notes = []
    todo = [s for s in shapes if s.kind != "bitmap" and not s.params.get("locked")]
    if len(todo) < len(shapes):
        notes.append("Bilder und gesperrte Formen bleiben unverändert")
    bbs = [s.bounds() for s in todo if s.bounds()]
    if not bbs:
        return [], notes
    x0, y0 = min(b[0] for b in bbs), min(b[1] for b in bbs)
    x1, y1 = max(b[2] for b in bbs), max(b[3] for b in bbs)
    dmax = max(top_d, bottom_d)
    along_x = top_side in ("left", "right")
    if top_side == "left":
        t_of = lambda x, y: x - x0                       # noqa: E731
    elif top_side == "right":
        t_of = lambda x, y: x1 - x                       # noqa: E731
    else:                                                 # top end up: the drawing counts Y upwards, up is y1
        t_of = lambda x, y: y1 - y                       # noqa: E731
    span = (x1 - x0) if along_x else (y1 - y0)
    if span > length + 1e-6:
        notes.append(f"Die Grafik ist {span:.1f} mm lang, das Objekt nur {length:.1f} mm: "
                     "außerhalb gilt der Durchmesser am Ende")
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2

    def warp(x, y):
        t = min(max(t_of(x, y), 0.0), length)
        d = top_d + (bottom_d - top_d) * t / length
        k = dmax / d
        return (x, cy + (y - cy) * k) if along_x else (cx + (x - cx) * k, y)

    out = []
    for s in todo:
        subs = []
        for pts, closed in s.polylines(0.05):
            if len(pts) < 2:
                continue
            seq = list(pts) + ([pts[0]] if closed and pts[0] != pts[-1] else [])
            dense = [seq[0]]
            for (ax, ay), (bx, by) in zip(seq, seq[1:]):
                n = max(1, int(math.ceil(math.hypot(bx - ax, by - ay) / step)))
                dense += [(ax + (bx - ax) * k / n, ay + (by - ay) * k / n) for k in range(1, n + 1)]
            if closed:
                dense = dense[:-1]
            subs.append({"pts": [warp(x, y) for x, y in dense], "closed": closed})
        if not subs:
            continue
        keep = {k: v for k, v in s.params.items() if k in ("priority", "power_scale")}
        ns = Shape("path", s.layer, (1, 0, 0, 1, 0, 0), dict(keep, subpaths=subs))
        ns.groups = list(s.groups)
        out.append((s, ns))
    return out, notes
