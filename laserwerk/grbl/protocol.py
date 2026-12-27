""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import Enum

# Realtime commands (single bytes, never buffered, no line ending)
RT_STATUS = b"?"
RT_FEED_HOLD = b"!"
RT_CYCLE_START = b"~"
RT_SOFT_RESET = b"\x18"
RT_JOG_CANCEL = b"\x85"
RT_SAFETY_DOOR = b"\x84"

RX_BUFFER_SIZE = 128  # GRBL serial RX buffer; usable for streaming = size - 1


class Kind(Enum):
    OK = "ok"
    ERROR = "error"
    ALARM = "alarm"
    STATUS = "status"
    WELCOME = "welcome"
    MESSAGE = "message"   # [MSG:...]
    FEEDBACK = "feedback"  # [GC:...], [VER:...], [OPT:...], [PRB:...], other [..]
    SETTING = "setting"   # $100=...
    OTHER = "other"


@dataclass
class Status:
    state: str = "Unknown"          # Idle, Run, Hold, Jog, Alarm, Door, Check, Home, Sleep
    substate: int | None = None     # e.g. Hold:0
    mpos: tuple[float, ...] | None = None
    wpos: tuple[float, ...] | None = None
    wco: tuple[float, ...] | None = None
    feed: float | None = None
    spindle: float | None = None
    planner_free: int | None = None  # Bf: first value
    rx_free: int | None = None       # Bf: second value
    line: int | None = None
    pins: str = ""
    overrides: tuple[int, int, int] | None = None
    extra: dict[str, str] = field(default_factory=dict)
    broken: tuple[str, ...] = ()     # fields that could not be read (their values are None)
    stamp: tuple | None = None       # generation and number, see grbl/reports.py; None: nobody asked for it
    asked_at: float | None = None    # when that question went out


@dataclass
class Response:
    kind: Kind
    raw: str
    code: int | None = None
    status: Status | None = None
    text: str = ""


_WELCOME = re.compile(r"^Grbl(?:HAL)?\s+(\S+)", re.IGNORECASE)
_SETTING = re.compile(r"^\$(\d+)=(.*)$")


def _floats(s: str) -> tuple[float, ...]:
    out = tuple(float(v) for v in s.split(","))
    if not all(math.isfinite(v) for v in out):
        raise ValueError(s)
    return out


def _position(s: str) -> tuple[float, ...]:
    """X, Y and Z at least, as every GRBL reports it: a cut-off report is no position."""
    out = _floats(s)
    if len(out) < 3:
        raise ValueError(s)
    return out


def parse_status(body: str) -> Status:
    """Parse the inside of <...>. Older firmware separates with commas: <Idle,MPos:1.0,2.0,3.0,WPos:...>"""
    if "|" not in body and "," in body:
        body = re.sub(r",(?=[A-Za-z])", "|", body)
    parts = body.split("|")
    st = Status()
    state = parts[0]
    if not re.fullmatch(r"[A-Za-z]+(:\d+)?", state):       # noise on the line, not a report
        raise ValueError(state)
    if ":" in state:
        state, sub = state.split(":", 1)
        st.substate = int(sub) if sub.isdigit() else None
    st.state = state
    for p in parts[1:]:
        if ":" not in p:
            continue
        key, val = p.split(":", 1)
        try:
            _status_field(st, key, val)
        except (ValueError, IndexError):
            # one broken field: the state is still true (an alarm must not get lost with it), the field is unknown
            st.broken += (key,)
    if {"MPos", "WPos", "WCO"} & set(st.broken):
        st.mpos = st.wpos = None        # no position out of halves; a work offset that was read well stays: GRBL
                                        # reports it only now and then, and without it the next position is wrong
    return st


def _status_field(st: Status, key: str, val: str) -> None:
    if key == "MPos":
        st.mpos = _position(val)
    elif key == "WPos":
        st.wpos = _position(val)
    elif key == "WCO":
        st.wco = _position(val)
    elif key == "FS":
        f = _floats(val)
        st.feed, st.spindle = f[0], f[1] if len(f) > 1 else None
    elif key == "F":
        st.feed = float(val)
    elif key == "Bf":
        a, b = val.split(",")
        st.planner_free, st.rx_free = int(a), int(b)
    elif key == "Ln":
        st.line = int(val)
    elif key == "Pn":
        st.pins = val
    elif key == "Ov":
        o = [int(v) for v in val.split(",")]
        st.overrides = (o[0], o[1], o[2])
    else:
        st.extra[key] = val


def beam_on(st: Status | None, mode: str | None = None, last: float | None = None) -> bool:
    """Is the laser really shining according to this status report? GRBL reports in FS: the power that goes out now
    (0 in rapids and in G1 S0, scaled down with M4 while accelerating), not the S of the program.

    mode is the last accessory report ("A:" field: contains S = M3, C = M4), None = not known. With M4 the beam
    is off while the head stands still, but the last S stays in the report: only this case (Idle + M4) counts as
    off. Whenever it is not sure, the answer is "on": a wrong "off" would be the dangerous one. So a report without
    the power does not mean "off": then the last reported power counts (last), and without any (or after a 0) a running program."""
    if st is None:
        return False
    power = st.spindle if st.spindle is not None else (last or None)     # an old 0 says nothing about now
    if power is None:
        return st.state not in ("Idle", "Check", "Unknown", "Jog", "Home", "Alarm", "Sleep")
    if power <= 0:
        return False
    if st.state == "Check":                      # check mode: the controller only pretends
        return False
    acc = st.extra.get("A") or mode or ""
    return not (st.state == "Idle" and "C" in acc and "S" not in acc)


def parse_line(line: str) -> Response:
    s = line.strip()
    if s == "ok":
        return Response(Kind.OK, s)
    if s.startswith("error:"):
        v = s[6:]
        return Response(Kind.ERROR, s, code=int(v) if v.isdigit() else None, text=v)
    if s.startswith("ALARM:"):
        v = s[6:]
        return Response(Kind.ALARM, s, code=int(v) if v.isdigit() else None, text=v)
    if s.startswith("<") and s.endswith(">"):
        try:
            return Response(Kind.STATUS, s, status=parse_status(s[1:-1]))
        except (ValueError, IndexError):
            # Garbled report (noise on the line): ignore it instead of killing the reader.
            return Response(Kind.OTHER, s, text=s)
    if s.startswith("[MSG:") and s.endswith("]"):
        return Response(Kind.MESSAGE, s, text=s[5:-1])
    if s.startswith("[") and s.endswith("]"):
        return Response(Kind.FEEDBACK, s, text=s[1:-1])
    if _WELCOME.match(s):
        return Response(Kind.WELCOME, s, text=_WELCOME.match(s).group(1))
    m = _SETTING.match(s)
    if m:
        return Response(Kind.SETTING, s, code=int(m.group(1)), text=m.group(2))
    return Response(Kind.OTHER, s, text=s)


_STATES = {"Idle", "Run", "Hold", "Jog", "Alarm", "Door", "Check", "Home", "Sleep"}
_GLUED = re.compile(r"(\$\d+=[-+]?\d+(?:\.(\d*))?)(<[^<>]*>)")


def parse_lines(line: str) -> list[Response]:
    ""
    s = line.strip()
    m = _GLUED.fullmatch(s)
    if m is None:
        return [parse_line(s)]
    report = parse_line(m[3])
    st = report.status
    if st is None or st.state not in _STATES or st.broken or (st.mpos is None and st.wpos is None):
        return [parse_line(s)]
    whole = len(m[2] or "") == 3
    return [parse_line(m[1] if whole else s), report]


# Put in front of every job by the driver: the modal state at the start is known whatever the
# console or an earlier job left (relative, inch, another plane, the beam on).
JOB_PREFIX = "G90G21G17M5S0"

# GRBL takes ?, !, ~ and every byte from 0x80 on out of the stream at once (realtime commands:
# status, hold, resume, overrides, coolant, door ...) and drops control bytes. Such a character in
# a line would act on its own and change what the rest of the line means (G0 X4?60 runs to X460).
_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\U0010ffff?!~]")


def unsafe_char(text: str) -> str | None:
    """The first character of a line to send that the controller would not see as plain text."""
    m = _UNSAFE.search(text)
    return m.group(0) if m else None


def clean_gcode_line(line: str) -> str:
    """Strip comments and whitespace the way GRBL does, so the byte count
    used for character-counting matches what we actually send.
    Comments are removed here because some hosts hang on ';' lines."""
    out = []
    depth = 0
    if line.startswith("\ufeff"):      # byte order mark of a G-code file saved as "UTF-8 with BOM"
        line = line[1:]
    for ch in line:
        if ch == ";" and depth == 0:
            break
        if ch == "(":
            depth += 1
            continue
        if ch == ")" and depth:
            depth -= 1
            continue
        if depth == 0 and ch not in " \t\r\n":
            out.append(ch)
    return "".join(out).upper()
