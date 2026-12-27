"""Device Units / Control Units (Device Settings > Dimensions / Units).

Handbook: "Device Units" = does the machine expect metric or imperial numbers (G21 / G20); "Control Units" = the
units for speed and distance when controlling the device (mm/s, mm/min, inch/s, inch/min); "Link Control and
Design Units" = switching the length unit of one switches the other.
Internally every speed stays mm/min (Layer.speed, the material library, the .lbrn2 writer ...): only the display
of a speed field and the numbers of the G-code change.
"""
from __future__ import annotations

import re

MM_PER_INCH = 25.4

# unit -> mm/min per display unit
SPEED_UNITS: dict[str, float] = {"mm/min": 1.0, "mm/s": 60.0, "inch/min": MM_PER_INCH, "inch/s": MM_PER_INCH * 60.0}
_ALIAS = {"in/min": "inch/min", "in/s": "inch/s", "inches/min": "inch/min", "inches/s": "inch/s",
          "mm/sec": "mm/s", "in/sec": "inch/s", "inch/sec": "inch/s"}
# decimals that suit each unit in an entry field
_DECIMALS = {"mm/min": 0, "mm/s": 1, "inch/min": 1, "inch/s": 2}


def norm_unit(unit: str | None) -> str:
    u = (unit or "mm/min").strip().lower()
    u = _ALIAS.get(u, u)
    return u if u in SPEED_UNITS else "mm/min"


def speed_factor(unit: str) -> float:
    """mm/min that one display unit stands for."""
    return SPEED_UNITS[norm_unit(unit)]


def speed_to_display(v_mm_min: float, unit: str) -> float:
    return v_mm_min / speed_factor(unit)


def speed_from_display(v: float, unit: str) -> float:
    return v * speed_factor(unit)


def speed_decimals(unit: str) -> int:
    return _DECIMALS[norm_unit(unit)]


def is_inch(unit: str | None) -> bool:
    return norm_unit(unit).startswith("inch")


def with_length_unit(unit: str | None, inch: bool) -> str:
    """The control unit with the same time base (s or min) but the other length unit (Link Control and Design
    Units)."""
    base = norm_unit(unit).split("/")[1]
    return ("inch/" if inch else "mm/") + base


def device_inch(dev) -> bool:
    """Device Units = Imperial: the G-code goes out in inches (G20)."""
    return dev is not None and not bool(getattr(dev, "metric", True))


# ------------------------------------------------------------------ G-code in inches
_COMMENT = re.compile(r"\(.*?\)")
_WORD = re.compile(r"(?<![A-Za-z])([XYZIJKRF])([-+]?\d*\.?\d+)", re.I)
_G21 = re.compile(r"\bG0*21(?![\d.])", re.I)
_G20 = re.compile(r"\bG0*20(?![\d.])", re.I)


def _in(v: float) -> str:
    s = f"{v / MM_PER_INCH:.5f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def to_inch_lines(lines: list[str]) -> list[str]:
    """Job lines made in mm -> the same job for a device that expects inches: G21 becomes G20 (one G20 is put
    after the start code when none is there), the distance words X Y Z I J K R and the feed F are divided by 25.4;
    comments, $ lines and the words S, P, M, G stay. A closing G21 puts GRBL back to millimetres so that jogging
    and frames (which say G21 themselves) are not surprised."""
    out: list[str] = []
    has20 = False
    for raw in lines:
        code, sep, comment = raw.partition(";")
        stripped = code.strip()
        if not stripped or stripped.startswith("$"):
            out.append(raw)
            continue
        if _G21.search(code):
            code = _G21.sub("G20", code)
        if _G20.search(code):
            has20 = True
        keep = _COMMENT.findall(code)
        body = _COMMENT.sub("\x00", code)
        body = _WORD.sub(lambda m: m.group(1) + _in(float(m.group(2))), body)
        for k in keep:
            body = body.replace("\x00", k, 1)
        out.append(body + sep + comment)
    if not has20:
        at = 0
        for i, raw in enumerate(out):
            t = raw.split(";")[0].strip().upper()
            if t and not t.startswith("$") and re.match(r"G0*9[01](?![\d.])", t):
                at = i + 1
            if re.search(r"[XYZ]-?\d", t):
                break
        out.insert(at, "G20")
    out.append("G21")
    return out
