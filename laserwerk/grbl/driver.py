"""GRBL 1.1 host driver.

Streaming uses the "character counting" method from the GRBL documentation:
the host keeps track of how many bytes are sitting unacknowledged in GRBL's
128-byte RX buffer and only sends the next line when it fits. Every "ok" or
"error" frees the bytes of the oldest line. This keeps the planner full
without ever overflowing the buffer.
"""
from __future__ import annotations

import math
import contextlib
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Iterable

from . import check, codes
from .firmware import FirmwareGate, GrblError, is_file_start, is_firmware_write, is_protected, outgoing, \
    refuse_firmware, refuse_outgoing
from .protocol import (RT_CYCLE_START, RT_FEED_HOLD, RT_JOG_CANCEL, RT_SAFETY_DOOR, RT_SOFT_RESET,
                       RT_STATUS, RX_BUFFER_SIZE, Kind, Response, Status,
                       JOB_PREFIX, clean_gcode_line, parse_line, parse_lines, unsafe_char)
from .off_watch import BEAM_DOUBT, NO_MACHINE_POS, OFF_WAIT, OffWatch, PauseCheck, RESET_OPEN, is_plain_off, may_burn
from .power_wait import POWER_BYTES, TICK, PowerWait
from .reports import After, Reports, halted, stands
from ..transport import Transport


@dataclass
class _Pending:
    text: str
    size: int
    done: threading.Event = field(default_factory=threading.Event)
    result: Response | None = None
    lines: list[Response] = field(default_factory=list)  # feedback before the ok
    counted: bool = True     # a job line (the G4P0 sync at the end is not)


@dataclass
class JobResult:
    lines_total: int = 0
    lines_sent: int = 0
    lines_acked: int = 0
    errors: list[tuple[int, str, int | None]] = field(default_factory=list)  # (line no, text, code)
    alarm: int | None = None
    aborted: bool = False
    seconds: float = 0.0
    finished: bool = False
    ends_off: bool = False    # its last word about the beam is an off, see ends_off()
    restarted: bool = False   # the controller restarted during the job (welcome line)
    lost: str = ""            # the link to the controller broke during the job (USB, network): why


_S_WORD = re.compile(r"S\+?([0-9]*\.?[0-9]+)")           # GRBL reads "S+500" as S500
_AXIS_WORD = re.compile(r"[XYZABC][+-]?[0-9.]")
_ARC_WORD = re.compile(r"[IJKR][+-]?[0-9.]")


_BEAM_WORD = re.compile(r"M\+?0*([345])(?![0-9])")      # GRBL reads "M+3" as M3


def ends_off(lines) -> bool:
    """Is the beam off for sure once all these (cleaned) lines are answered with ok? A job begins with an M5 of the
    driver, so without any M3/M4 yes; else the last of these words has to be an M5."""
    words = [w for t in lines for w in _BEAM_WORD.findall(t.upper().replace(" ", ""))]
    return not words or words[-1] == "5"


def is_motion_line(text: str) -> bool:
    ""
    u = re.sub(r"\(.*?\)", "", str(text).split(";")[0]).upper().replace(" ", "")
    if u.startswith("$"):
        return u.startswith(("$J", "$H"))
    g = re.findall(r"G\+?([0-9]+(?:\.[0-9]+)?)", u)
    nums = {float(x) for x in g}
    if nums & {28.0, 30.0} or any(38.0 <= n < 39.0 for n in nums):
        return True
    rest = re.sub(r"G\+?[0-9.]+", "", u)
    move_word = bool(nums & {0.0, 1.0, 2.0, 3.0})
    if _AXIS_WORD.search(rest):
        return move_word or not (nums & {4.0, 10.0, 92.0})     # a bare "X10" follows the modal G1
    return bool(nums & {2.0, 3.0}) and bool(_ARC_WORD.search(rest))


class NoAnswer(GrblError):
    """It went out and no answer came: whether it was carried out is unknown."""


class _WireBroken(NoAnswer):
    """Writing to the controller failed: the link counts as lost."""


_ONLY_OFF = re.compile(r"\s*((M0?[59]|S0+(\.0*)?)\s*)+", re.I)     # M5, M9, S0: beam and air off, nothing else
_ONLY_AIR = re.compile(r"\s*(M0?9\s*)+", re.I)        # says nothing about the beam
SILENT = 3.0            # seconds until a report that does not come is told
NO_REPORT = ("Die Steuerung hat auf die Statusabfrage nicht geantwortet. Position und Stillstand sind unbekannt. "
             "Bitte STOPP drücken und neu verbinden.")
REVOKED = "Widerrufen, nicht gesendet"


def laser_settings_problem(seen: dict | None, s_max: float | None = None, top_s: float | None = None) -> str | None:
    ""
    seen = seen or {}

    def num(k):
        try:
            v = float(str(seen[k]).strip())
        except (KeyError, TypeError, ValueError):
            return None
        return v if v == v and abs(v) != float("inf") else None
    s30, mode = num(30), num(32)
    if s_max is not None and (s30 is None or mode is None):
        return ("Die Einstellungen $30 (Leistungsskala) und $32 (Lasermodus) der Steuerung sind nicht lesbar. "
                "Ohne sie bleibt der Laser aus. Bitte neu verbinden.")
    if mode is not None and mode != 1.0 and (s_max is not None or mode == 0.0):
        return ("Lasermodus ist aus ($32=0): M4 brennt dann auch im Stillstand. "
                "Erst $32=1 setzen (Machine Settings).")
    if s_max is not None and abs(s30 - float(s_max)) > 1e-6:
        return (f"Die Steuerung rechnet die Leistung anders als das Geräteprofil ($30 = {s30:g}, Profil S max = "
                f"{float(s_max):g}). Die Prozentangaben würden nicht stimmen, deshalb bleibt der Laser aus. "
                "Geräteprofil (S max) und $30 angleichen.")
    if s30 is not None and top_s is not None and top_s > s30 + 1e-6:
        return (f"Auftrag nutzt S bis {top_s:g}, die Steuerung hat $30={s30:g} (volle Leistung "
                f"schon bei S{s30:g}). Geräteprofil (S max) und $30 angleichen.")
    return None
_HOMING = re.compile(r"^\$H[XYZABC]?$")
# GRBL answers no "?" while it homes (limits_go_home runs no realtime protocol): the link watch
# (here and the Pi's guard) waits this long from $H / $HX ... until its ok or alarm
HOMING_TIMEOUT = 120.0
HOMING_OPEN = "Die Homefahrt wurde nicht bestätigt. Bitte neu verbinden und eine Homefahrt machen."
LOST = "lost"               # the raw text of the answer that a broken link gives to every line
HOMING_MAX = 900.0          # the longest there is; also for a machine whose ways are not known yet


_DWELL = re.compile(r"G0?4P(\d*\.?\d+)", re.I)


def _quiet_seconds(text: str, homing: float) -> float:
    """How long GRBL may take for this line without reporting that it runs. homing: the time of a zero run."""
    m = _DWELL.search(text.upper().replace(" ", ""))
    return float(m.group(1)) if m else homing if is_homing(text) else 0.0


def is_homing(text: str) -> bool:
    return _HOMING.match(clean_gcode_line(text).upper().replace(" ", "")) is not None


def need_ok(line: str, r: Response) -> None:
    """Raises with the reason when the answer to a line is anything but ok."""
    if r.kind == Kind.ERROR:
        raise GrblError(f"{line}: error:{r.code} ({codes.describe_error(r.code)})")
    if r.kind == Kind.ALARM:
        raise GrblError(f"{line}: ALARM:{r.code} ({codes.describe_alarm(r.code)})")
    if r.kind == Kind.WELCOME:
        raise GrblError(f"{line}: Steuerung wurde zurückgesetzt")


class MoveRefused(GrblError):
    """Not driven, for a reason the user can put right: nothing of this move went out."""


# a slow run of one axis against its home switch (step loss without a camera): the only move that may leave the bed
SWITCH_MAX = 6.0           # mm beyond 0 at the most
SWITCH_START_MAX = 10.0    # it starts only from 0 ... this on its axis, so it never runs far
SWITCH_FEED_MAX = 100.0    # mm/min
SWITCH_OUTSIDE = 0.5       # mm: a head reported further outside than this has lost its position


RESET_UNCLEAR = ("Nicht sicher, ob der letzte STOPP angekommen ist. Es startet kein Auftrag. Bitte den Laser aus- und wieder "
                 "einschalten, neu verbinden und eine Homefahrt machen.")
PREPARE_WAIT = 5.0      # seconds a job waits for the ok of its opening line (G21 G90 ... M5)
STANDSTILL_WAIT = 10.0  # ... and, once the controller has said that all is driven, for a report that it stands
START_WAIT = 1.0        # seconds a start waits for a status report; the window stands still meanwhile
NO_ANSWER = ("Die Steuerung antwortet nicht. Es startet kein Auftrag. Prüfe Strom und Verbindung und starte dann noch "
             "einmal.")
ZONE_AHEAD = "Sperrzone „{name}“ liegt im Weg, nicht gefahren. Fahre mit den Pfeilen außen herum."


def standing_report(driver):
    """The newest status, when it allows a measuring run: standing still, X and Y both known and the work zero of the
    profile - all three from this ONE report, for both drivers. _require_bed_frame may ask again and the poll goes on
    meanwhile, so nothing seen before it counts. Raises MoveRefused."""
    driver.query_status()
    driver._require_bed_frame()              # after the fresh report: a zero moved meanwhile shows only there
    st = driver.status
    if st.state == "Alarm":
        raise MoveRefused("Steuerung ist im Alarm. Mache zuerst eine Homefahrt.")
    if st.state != "Idle":
        raise MoveRefused(f"Die Maschine ist nicht bereit (Zustand {st.state}). Bitte warten, bis sie steht.")

    def pair(v):
        v = tuple(v or ())[:2]
        return v if len(v) == 2 and all(p is not None and math.isfinite(float(p)) for p in v) else None
    if pair(st.mpos) is None:
        raise MoveRefused("Maschinenposition fehlt. Bitte Verbindung und Homefahrt prüfen.")
    # the zero of this report, or the last one seen when it brings none: known, finite and the one of the profile
    zero = pair(st.wco if st.wco is not None else driver.last_wco)
    own = pair(getattr(driver, "work_offset", None)) or (0.0, 0.0)
    if zero is None or any(abs(float(a) - float(b)) >= 0.0005 for a, b in zip(zero, own)):
        raise MoveRefused("In der Steuerung ist der Werkstück-Nullpunkt verschoben. So fährt AxolBeam nicht. "
                          "Abhilfe: Einrichtungsassistent, Seite Nullpunkt.")
    return st


def switch_run(driver, axis: str, to: float, feed: float) -> str:
    """The checks of jog_to_switch, for both drivers. Returns the jog line; raises MoveRefused."""
    ax = str(axis).upper()
    if ax not in ("X", "Y"):
        raise MoveRefused("Prüffahrt ohne Achse (x oder y)")
    if not (math.isfinite(to) and -SWITCH_MAX - 1e-6 <= to < 0):
        raise MoveRefused(f"Prüffahrt {ax}{to:g} außerhalb 0 … -{SWITCH_MAX:g} mm")
    if not (math.isfinite(feed) and 0 < feed <= SWITCH_FEED_MAX + 1e-9):
        raise MoveRefused(f"Prüffahrt mit F{feed:g} (höchstens {SWITCH_FEED_MAX:g} mm/min)")
    if not driver.homed:                     # a corner confirmed by hand is not enough: there is no switch then
        raise MoveRefused("Position nicht bestätigt. Bitte zuerst eine Homefahrt durchführen.")
    st = standing_report(driver)


    if ax in (getattr(st, "pins", "") or "").upper():
        raise MoveRefused(f"Der {ax}-Endschalter ist schon gedrückt, bevor die Messfahrt beginnt. "
                          "Bitte Homefahrt wiederholen; bleibt es so, den Schalter prüfen.")
    pos = float(st.mpos["XY".index(ax)])
    if not (-SWITCH_OUTSIDE <= pos <= SWITCH_START_MAX + 1e-6):
        raise MoveRefused(f"Prüffahrt nur vom Rand aus (0 … {SWITCH_START_MAX:g} mm), der Kopf steht bei {pos:.1f} mm")
    zones = driver.no_go() if driver.no_go is not None else None
    if zones:                                # like the arrows: no way into a no-go zone, reached or refused
        from ..core.jobcheck import zone_ahead
        x, y = float(st.mpos[0]), float(st.mpos[1])
        part, name = zone_ahead(zones, x, y, *((to, y) if ax == "X" else (x, to)))
        if part < 1.0:
            raise MoveRefused(ZONE_AHEAD.format(name=name))
    return f"$J=G90 G21 {ax}{to:.3f} F{feed:g}"


def homing_seconds(settings) -> float:
    """How long a zero run may take on this machine: the way of every axis at its homing seek rate ($25), there and
    (slowly, a short way) back, with room to spare. A big bed at a slow seek rate needs more than two minutes; a
    fixed limit ended its zero run half way. Unknown values: the old two minutes. Never above 15 minutes."""
    def num(code, default):
        try:
            v = float(settings[code])
            return v if v > 0 else default
        except (KeyError, TypeError, ValueError):
            return default
    try:
        seek = num(25, 0.0)
        if seek <= 0:
            return HOMING_TIMEOUT
        way = sum(num(c, 0.0) for c in (130, 131, 132))
        return float(max(HOMING_TIMEOUT, min(HOMING_MAX, 60.0 * way / seek * 1.5 + 60.0)))
    except Exception:  # noqa: BLE001
        return HOMING_TIMEOUT


# ? ! ~ reset, door, jog cancel, overrides (GRBL 1.1): the only bytes that may pass beside the lines
_RT_HALTS = frozenset({0x21, 0x18, 0x84, 0x85})
RT_KNOWN = frozenset({0x3F, 0x21, 0x7E, 0x18, 0x84, 0x85}) | frozenset(range(0x90, 0xA2))




_AGAIN = object()       # _put_line: an off that has to be queued once more


def is_answered_by_the_controller(line: str) -> bool:
    """False: realtime bytes from the console and lines with nothing left to send. Their ok is made here, by us."""
    return outgoing(line) not in ("", "?", "!", "~")


class DriveWatch:
    """For the STOP: is a line that drives, and is no jog, on its way or under way? A jog cancel does not end such a
    move, and the last "Idle" may be older than it. Noted before the line is written; it counts until the line is
    answered AND two reports made after that say that the head stands (grbl/reports.py)."""
    _drives: tuple = ()             # lines not answered yet
    _homings: tuple = ()            # the zero runs among them: their ok comes after the run, so it ends them at once
    _homing_since = 0.0             # when the last one was written
    _drive: After | None = None     # what is still to be proved
    _drive_lock = threading.Lock()  # for a few steps only; also around `status`, so that the STOP sees both as one

    def _drove(self, text: str, line) -> None:
        with self._drive_lock:
            if is_homing(text):
                self._homings, self._homing_since = (*self._homings, line), time.monotonic()
            elif is_motion_line(text) and not text.strip().upper().startswith("$J"):
                self._drives, self._drive = (*self._drives, line), After(stands, 2)

    @property
    def homing_active(self) -> bool:
        """From the write of a zero run on. Only what proves that it is over ends it: its answer, a restart of the
        controller, or on a later connection the ok of another zero run. No time, no failed write and no lost link."""
        return bool(self._homings)

    def _drive_answered(self, line, at, over: bool = True) -> None:
        """It is answered, or nobody will ever answer it, or it was not sent. at: the stamp of that moment
        (reports.now()); None (an old service on the Pi): nothing is ever proved. over=False: nobody knows whether it
        arrived. For a move two reports say the rest, a zero run gives none and stays."""
        with self._drive_lock:
            if over:
                self._homings = tuple(x for x in self._homings if x is not line)
            if any(x is line for x in self._drives):
                self._drives = tuple(x for x in self._drives if x is not line)
                self._drive.written(at)

    def _seen(self, st: Status) -> None:
        """A report came."""
        with self._drive_lock:
            self.status = st
            self._status_seq += 1
            if self._drive is not None and not self._drives and self._drive.seen(st):
                self._drive = None

    @property
    def drive_unseen(self) -> bool:
        return self._drive is not None

    def jog_cancel_is_enough(self) -> bool:
        """For the STOP, once it is counted (nothing new goes out any more): False when anything but a jog may run.
        Asked in one go: a line that has just been answered is not lost between two questions."""
        with self._drive_lock:
            return not (self.drive_unseen or self.homing_active or getattr(self, "probing", False) or self.busy
                        or self.status.state in ("Run", "Hold", "Home"))


class GrblDriver(DriveWatch, OffWatch, PowerWait, check.StartCheck, FirmwareGate):
    stop_count = 0

    hard_stops = 0
    drive_count = 0
    _tl = threading.local()
    start_guard = None
    on_job = None
    lines_guard = None
    no_go = None
    _jog_lost = False
    move_guard = None
    _own_welcomes: int | None = None
    _off_failed = False
    _job_starting = False

    def _move_allowed(self) -> None:
        ""
        g = self.move_guard
        if g is not None:
            g()

    def order(self, stops: int | None = None):
        ""
        drv = self

        class _Order:
            def __enter__(self_inner):
                self_inner.prev = getattr(drv._tl, "stops", None)
                drv._tl.stops = drv.stop_count if stops is None else stops
                return drv

            def __exit__(self_inner, *exc):
                drv._tl.stops = self_inner.prev
                return False
        return _Order()

    def past_stop(self):
        """For the laser-off and other lines that must go out exactly because a STOP came."""
        drv = self

        class _Free:
            def __enter__(self_inner):
                self_inner.prev = getattr(drv._tl, "stops", None)
                drv._tl.stops = None

            def __exit__(self_inner, *exc):
                drv._tl.stops = self_inner.prev
                return False
        return _Free()

    @contextlib.contextmanager
    def _stop_comes(self, kind: str, me=None):
        """Around every STOP, from before the wait for _stop_lock until it is written. It always ends, also when the
        STOP cannot be written: then the count (and for a reset the open reset, RESET_UNCLEAR) keeps things back, not
        this. `me`: a STOP announced before, by another thread (abort)."""
        me = me or object()
        before = getattr(self._tl, "coming", ())
        self._stops_coming[me] = kind
        self._tl.coming = (*before, me)
        try:
            yield
        finally:
            self._tl.coming = before
            self._stops_coming.pop(me, None)

    def _coming(self) -> list[str]:
        return list(self._stops_coming.values())

    def _no_go_on(self, go: bool) -> str:
        """Why no "go on" (~) and no control of feed and power may go out now, "" when it may."""
        if self.lost_reason or not self.connected:      # never into a line nobody hears the answer of
            return f"Verbindung verloren, nicht gesendet: {self.lost_reason or 'getrennt'}"
        # between the hold and the reset of a STOP a "go on" would let the buffer run again, with the beam
        if self._coming() or not self._reset_done.is_set() or self._order_stopped() \
                or (self.busy and self._job_stop.is_set()):
            return "Gestoppt. Der Auftrag läuft nicht wieder an."
        if self._off_open():
            return "Das Ausschalten des Lasers ist noch nicht bestätigt."
        if self._check_keeps():
            return check.OPEN + "."
        if go and self._halt is not None:
            return "Der Halt ist noch nicht bestätigt. Bitte gleich noch einmal auf Weiter drücken."
        return ""

    _moved_on = 0.0         # the last answer, or the last report of a head that drives or is held

    def _stuck(self, since: float) -> bool:
        """In a job: nothing has moved on for STANDSTILL_WAIT and the dwells before."""
        return time.monotonic() > max(since, self._moved_on) + STANDSTILL_WAIT \
            + sum(_quiet_seconds(p.text, self._homing_limit) for p in tuple(self._pending))

    def _off_open(self) -> bool:
        return any(not x.done.is_set() for x in self._offs)

    def _order_stopped(self) -> bool:
        since = getattr(self._tl, "stops", None)
        return since is not None and since != self.stop_count

    def __init__(self, transport: Transport, rx_size: int = RX_BUFFER_SIZE, poll_hz: float = 5.0):
        self.transport = transport
        self._tl = threading.local()            # per connection: an order never carries over to another driver
        self._stop_lock = threading.RLock()     # one order for "STOP counted" and "this line goes out"
        self.rx_limit = rx_size - 1
        # STOPs that were given but do not have that lock yet: it is not fair, the sender could take it again for its
        # next line. Added and taken out without any lock (one step in Python). "reset" ends the job too, "jog" does
        # not, "halt" keeps back only a "go on": it holds whatever else is in the buffer, nothing can overtake it
        self._stops_coming: dict[object, str] = {}
        self.reports = Reports()
        self._beam_lock = threading.Lock()      # innermost (grbl/off_watch.py)
        self._halt: After | None = None         # a halt that is not confirmed yet
        self._offs: list[_Pending] = []         # laser-offs that are not answered yet
        # start_job reads $30/$32 fresh ($$): the console or Machine Settings may have changed them.
        # $32=0 (M4 burns standing still) and S above $30 (full power already at $30) refuse the job.
        self.check_settings = True
        self.poll_interval = 1.0 / poll_hz if poll_hz > 0 else 0
        self.status = Status()
        self.version = ""
        self.alarm: int | None = None
        self.connected = False
        self._buf = bytearray()
        self._pending: deque[_Pending] = deque()
        self._cond = threading.Condition()
        self._write_lock = threading.Lock()
        self._welcome = threading.Event()
        self._poll_stop = threading.Event()
        self._job: JobResult | None = None
        self._job_thread: threading.Thread | None = None
        self._job_stop = threading.Event()
        self._reset_done = threading.Event()   # cleared while a reset we sent is not answered yet
        self._reset_done.set()
        # several STOPs can be on their way: each has a number, and every reset that is written notes the last one it
        # answers for. Each welcome line belongs to the OLDEST reset not answered yet: a late one confirms no newer
        # STOP. _reset_done comes only when no reset is unanswered or still to be written.
        self._reset_cond = threading.Condition()       # innermost lock: nothing else is taken inside
        self._stop_no = self._stops_answered = 0
        self._resets_due: set[int] = set()
        self._resets_sent: list[list] = []             # see _write_reset, oldest first
        self.listeners: list[Callable[[Response], None]] = []
        self.sent_log: list[str] = []
        self._jog_end: tuple[float, float] | None = None  # target of the last jog (machine X/Y)
        self._status_seq = 0      # number of status reports received
        self.reported = None      # (state, substate) of the last report itself; a line ALARM:n does not change it
        self.last_wco = None      # the last WCO really reported
        # G54 offset the device profile expects (controllers that count negative, setup wizard): then
        # status.mpos is the WORK position (what jobs and jogs use), status.machine the raw machine position
        self.work_offset = None
        self._way_sign: dict[int, bool] = {}    # axis -> its numbers are negative, as seen on this connection
        self._pos_after: int | None = None      # only a status report after this one tells the position (homing)
        self._jog_seq = -1        # _status_seq when the last jog was acknowledged
        self._jog_stops = -1      # stop_count at that moment: a stopped jog never reaches its target
        self._jog_lock = threading.RLock()      # one jog is reckoned and sent at a time
        # link watch (direct USB in the window; off on the Pi, which has its own guard): the link
        # counts as lost when the transport's reader ends or nothing comes back for this many
        # seconds although status is polled. 0 = off.
        self.link_watch = 0.0
        self.on_lost: list[Callable[[str], None]] = []
        self.lost_reason = ""
        self._last_rx = time.monotonic()
        # axes homed since the last connect, reset or alarm ($H, or $HX/$HY of the reference measurement)
        self.homed_axes: set[str] = set()
        self.probing = False                    # the focus sequence runs or broke off: every STOP is the hard one
        # machine without homing: the user confirmed that the head stood in the zero corner at
        # power-on (setup wizard); forgotten on the same events as homed_axes
        self.manual_zero = False

    # ------------------------------------------------------------- events
    def on(self, fn: Callable[[Response], None]) -> None:
        self.listeners.append(fn)

    def _emit(self, r: Response) -> None:
        for fn in list(self.listeners):
            try:
                fn(r)
            except Exception:
                pass

    @property
    def _homing_quiet(self) -> bool:
        """The controller may be silent: it homes, and the time of the run is not over."""
        with self._cond:
            waits = any(is_homing(p.text) for p in self._pending)       # not one of an earlier connection
        return waits and time.monotonic() - self._homing_since < self._homing_limit

    @property
    def homed(self) -> bool:
        return {"X", "Y"} <= self.homed_axes

    def _on_bytes(self, data: bytes) -> None:
        self._last_rx = time.monotonic()
        self._buf.extend(data)
        while True:
            nl = self._buf.find(b"\n")
            if nl < 0:
                return
            raw = bytes(self._buf[:nl]).decode(errors="replace").strip()
            del self._buf[:nl + 1]
            if raw:
                try:
                    for r in parse_lines(raw):
                        self._handle(r)
                except Exception:  # noqa: BLE001 - one bad line must never stop the reader
                    pass

    def _to_work(self, st) -> None:
        """Controllers with a G54 offset in the profile: Laserwerk works in work coordinates everywhere.
        $10=0 controllers report WPos only: that is the work position already."""
        st.machine = st.mpos
        if st.mpos is None and st.wpos is not None:
            st.mpos = tuple(st.wpos)
            off = self.last_wco
            if off is not None:
                st.machine = tuple(w + (off[i] if i < len(off) else 0.0) for i, w in enumerate(st.wpos))
            return
        if self.work_offset is None or st.mpos is None:
            return
        off = self.last_wco if self.last_wco is not None else self.work_offset
        st.mpos = tuple(m - (off[i] if i < len(off) else 0.0) for i, m in enumerate(st.mpos))

    def _handle(self, r: Response) -> None:
        with self._cond:
            if r.kind != Kind.STATUS and r.raw.startswith("<"):
                self.reports.came()             # garbled on the wire: an answer, but it proves nothing
                self._check_blind()
            if r.kind == Kind.STATUS:
                r.status.stamp = self.reports.came()
                r.status.asked_at = self.reports.answered
                self._seen(r.status)
                self._power_seen(r.status)
                self._beam_seen(r.status, r.status.mpos)     # before _to_work: the machine's own position
                halt = self._halt
                if halt is not None and halt.seen(r.status) and self._halt is halt:
                    self._halt = None
                self.reported = (r.status.state, r.status.substate)
                if r.status.wco is not None:
                    self.last_wco = tuple(r.status.wco)   # observed work offset (setup wizard frame check)
                elif "WCO" in r.status.broken:
                    self.last_wco = None                      # it may have changed: asked for again before a move
                if r.status.state in ("Run", "Jog", "Home", "Hold", "Door"):
                    self._moved_on = time.monotonic()
                self._to_work(r.status)
                self._check_seen(r.status)      # in the coordinates the lines were made in
                if r.status.mpos is None:
                    self._jog_end, self._jog_lost = None, True      # where the head is and will be is not known
                elif r.status.state in ("Idle", "Check"):       # only a standing head: a position on the way is none
                    self._jog_lost = False
                if r.status.state != "Alarm":
                    self.alarm = None
                else:
                    self.homed_axes.clear()
                    self.manual_zero = False
                self._cond.notify_all()
            elif r.kind in (Kind.OK, Kind.ERROR):
                if self._pending:
                    p = self._pending[0]
                    self._answer(p, r)
                    self._pending.popleft()         # last: who sees the queue empty finds the answer
                    if self._job and p.counted:
                        self._job.lines_acked += 1
                        if r.kind == Kind.ERROR:
                            self._off_failed |= _ONLY_OFF.fullmatch(p.text) is not None
                            self._job.errors.append((self._job.lines_acked, p.text, r.code))
                self._cond.notify_all()
            elif r.kind == Kind.ALARM:
                self.alarm = r.code
                self.homed_axes.clear()
                self.manual_zero = False
                self.status.state = "Alarm"
                if self._job:
                    self._job.alarm = r.code
                    self._job_stop.set()
                self._fail_pending(r)
            elif r.kind == Kind.WELCOME:
                self.version = r.text
                self.reports.restarted()
                self.stop_count += 1
                self.hard_stops += 1
                if self._own_welcomes is not None:
                    self._own_welcomes += 1
                self.last_wco = None
                self.homed_axes.clear()
                self.manual_zero = False
                with self._drive_lock:
                    self._homings = ()         # restarted: no zero run goes on, also none of an earlier connection
                self._welcome.set()
                self._reset_answered()
                job = self._job
                if job is not None and self.busy and not job.aborted and not job.finished:
                    # a restart in the middle of a job (power dip, USB, ESP32 crash, reset from
                    # outside) is an abort, never "finished"
                    job.aborted = True
                    job.restarted = True
                self._fail_pending(r)
                if job is not None:
                    self._job_stop.set()
            elif self._pending:
                self._pending[0].lines.append(r)
        self._emit(r)

    def _reset_answered(self) -> None:
        """A welcome line. It counts for the oldest reset, however long ago that was written: nothing in it says which
        one it answers. A reset that stays unanswered beside it (two can end in one restart, or an answer got lost)
        keeps the lock on, see _reset_missing."""
        with self._reset_cond:
            if self._resets_sent:
                self._resets_sent[0][2] = True
            elif not self._resets_due:
                self._stops_answered = self._stop_no     # restarted by itself (switched off and on): nothing is left
            self._resets_settle()

    def _resets_settle(self) -> None:
        """Under _reset_cond: takes out the answered resets. One still being written waits for the end of its write."""
        sent = self._resets_sent
        while sent and sent[0][1] and sent[0][2]:
            self._stops_answered = max(self._stops_answered, sent.pop(0)[0])
        if not sent and not self._resets_due and self._stops_answered >= self._stop_no:
            self._reset_told = False
            self.reported = None                 # before the event: a report from before the answer proves nothing
            for x in self._offs:
                x.done.set()                    # restarted: the beam is off, whatever became of the M5
            self._beam_is_off()
            self._reset_done.set()
        self._reset_cond.notify_all()

    _RESET_WARN = 3.0       # s after a reset was written before it is reported as unanswered
    _reset_told = False     # reported once, until everything is answered or connected again

    def _reset_missing(self, left: list) -> None:
        with self._reset_cond:
            if not self.connected or self._reset_told or not any(x is left for x in self._resets_sent):
                return
            self._reset_told = True
        self._emit(parse_line(f"[MSG:{RESET_UNCLEAR}]"))

    def _reset_serves(self, n: int, held: int) -> bool:
        """Whether a reset of the watch (off_watch.py) does for STOP number n as well: written after the "!" of that
        STOP (held: the resets so far, right after it), and nothing else went out since. One from before it does not,
        also when it is answered: GRBL holds a standing head too, and only a later reset takes that hold away."""
        with self._reset_cond:
            last = self._last_reset
            if last is None or not last[3] or not last[1] or self._sent_since or self._resets_made <= held:
                return False
            self._resets_due.discard(n)
            self._resets_settle()
            return True

    _last_reset: list | None = None
    _sent_since = False                          # anything that moves, burns or sets went out after it

    def _write_reset(self, cmd: bytes = RT_SOFT_RESET, due: int | None = None) -> None:
        """Under _stop_lock. Noted before it is written, because the answer can come from within the write; it counts
        only once the write went through. A write that failed may still have reached the controller: nobody can say
        which welcome line belongs to it, so it stays open and keeps the lock on until the next connection.
        due: the STOP this reset belongs to; from due to sent in one step, so no welcome line falls in between."""
        # [answers for STOPs up to, written, a welcome line came, given by the watch]
        mine = [0, False, False, due is not None and due == self._watch_no]
        with self._reset_cond:
            self._resets_due.discard(due)
            self._reset_done.clear()             # the welcome line answers it
            self.reported = None
            mine[0] = self._stop_no
            self._resets_sent.append(mine)
            self._resets_made += 1
            self._last_reset, self._sent_since = mine, False
        try:
            self._out(cmd)
        except BaseException:
            self._watch_reset(mine)
            raise
        for me in getattr(self._tl, "coming", ()):      # it is out: whoever waits for its answer may go on right then
            self._stops_coming.pop(me, None)
        with self._reset_cond:
            mine[1] = True
            self._resets_settle()
        self._watch_reset(mine)                 # last: written is written, whether it can be watched or not

    def _watch_reset(self, mine: list) -> None:
        t = threading.Timer(self._RESET_WARN, self._reset_missing, (mine,))
        t.daemon = True
        try:
            t.start()
        except RuntimeError:                    # no thread to be had: said now instead of in three seconds
            self._reset_missing(mine)

    def _answer(self, p: _Pending, r: Response | None) -> None:
        if r.kind == Kind.OK and self._resets_sent and is_homing(p.text):
            r = Response(Kind.ERROR, LOST, text="Reset")    # broken off by the reset: the head is not at zero
        p.result = r
        self._moved_on = time.monotonic()
        self._beam_answered(p, r.kind == Kind.OK)
        self._drive_answered(p, self.reports.now(), over=r.raw != LOST)
        if r.kind == Kind.OK and is_homing(p.text):     # one at a time: those that nobody waits for any more are over too
            with self._drive_lock:
                self._homings = tuple(x for x in self._homings if any(x is q for q in self._pending))
        p.done.set()

    def _fail_pending(self, r: Response) -> None:
        # GRBL drops its buffers on reset or alarm: nothing more will be acked.
        while self._pending:
            self._answer(self._pending[0], r)
            self._pending.popleft()
        self._cond.notify_all()

    # ---------------------------------------------------------- lifecycle
    _linking = False        # connect() is at work

    def connect(self, timeout: float = 5.0, reset_if_silent: bool = True) -> str:
        self._linking = True
        try:
            return self._connect(timeout, reset_if_silent)
        finally:
            self._linking = False

    def _connect(self, timeout: float, reset_if_silent: bool) -> str:
        self._welcome.clear()
        self.reported = None
        with self._reset_cond:
            self._offs = []
            self._resets_sent.clear()            # answers of an earlier connection do not come any more
            self._stops_answered = self._stop_no
            self._reset_told = False
        self.reports.new_link()
        with self._drive_lock:
            # nor the answers to its lines: two new reports have to show that the head stands
            self._drives = ()
            if self._drive is not None:
                self._drive.written(self.reports.now())
        if self._halt is not None:
            self._halt.written(self.reports.now())
        self.homed_axes.clear()
        self.manual_zero = False
        self.lost_reason = ""
        if self.link_watch > 0:
            self.transport.on_lost = self._link_lost
        self._last_rx = time.monotonic()
        self._way_sign.clear()
        end = time.monotonic() + min(2.0, timeout) + timeout      # greeting, reset and status share this time
        self.transport.open(self._on_bytes)
        self.connected = True
        if not self._welcome.wait(min(2.0, timeout)) and reset_if_silent:
            self._out(RT_SOFT_RESET)            # no link yet, so nothing to ask
            if not self._welcome.wait(timeout):
                self._give_up()
                raise GrblError("Keine Antwort von der Steuerung (kein GRBL-Begrüßungstext).")
        if reset_if_silent:                    # the Pi service may meet a running or homing machine: it asks itself
            self._confirm_status(max(1.5, min(timeout, end - time.monotonic())))
        if self.poll_interval:
            self._poll_stop.clear()
            threading.Thread(target=self._poll, daemon=True, name="grbl-poll").start()
        return self.version

    def _confirm_status(self, timeout: float) -> None:
        """A greeting alone is not a connection: only a status report with a state and a position is. The word for
        the state is not checked against a list: other firmware has more of them, and what Laserwerk does not know
        never counts as idle."""
        end = time.monotonic() + timeout
        seq = self._status_seq
        while time.monotonic() < end:
            try:
                st = self.query_status(0.4)
            except GrblError:
                continue
            except Exception as e:  # noqa: BLE001 - the port is gone again
                self._give_up()
                raise GrblError(f"Verbindung zur Steuerung fehlgeschlagen: {e}") from e
            if self._status_seq != seq and str(st.state).isalpha() and st.mpos is not None:
                return
            time.sleep(0.05)
        self._give_up()
        raise GrblError("Die Steuerung meldet sich, schickt aber keinen gültigen Status. Bitte Kabel und "
                        "Geschwindigkeit (Baud) prüfen und neu verbinden.")

    def _give_up(self) -> None:
        """A failed connect leaves nothing open: the port stays free for the next try."""
        self.connected = False
        try:
            self.transport.close()
        except Exception:  # noqa: BLE001
            pass

    def disconnect(self) -> None:
        self._settings_seen = None
        self.last_wco = None
        self._poll_stop.set()
        self.connected = False                  # first: whatever still waits to be written stays here, but a laser-off
        if self._job is not None and self.busy and not self._job.finished:
            self._job.aborted = True            # cut off is not finished
        self._job_stop.set()
        if self._job_thread:
            self._job_thread.join(timeout=2)
        self.transport.close()

    def _poll(self) -> None:
        told = False
        while not self._poll_stop.wait(min(self.poll_interval, *([check.POLL] if self._check is not None else []),
                                           *([TICK] if self._power_wish is not None else [self.poll_interval]))):
            self._check_asks()
            self._power_go()
            quiet = self._homing_quiet
            if self.link_watch > 0 and not quiet and time.monotonic() - self._last_rx > self.link_watch:
                self._link_lost(f"seit {self._homing_limit:g} s keine Antwort der Steuerung (Homing)" if self.homing_active
                                else f"seit {self.link_watch:g} s keine Antwort der Steuerung")
                return
            if self.link_watch > 0 and not quiet and self.reports.swallowed() > SILENT:
                self._link_lost("der Neustart hat die Statusabfrage verschluckt, bitte neu verbinden")
                return
            silent = self.reports.silent() > SILENT and not quiet
            if silent and not told:
                self._emit(parse_line(f"[MSG:{NO_REPORT}]"))
            told = silent
            try:
                with self._wire():
                    self._out(RT_STATUS)
            except Exception:  # noqa: BLE001
                return

    def _link_lost(self, why: str) -> None:
        """The link to the controller is gone (USB pulled, controller off): the job counts as
        broken off (lost), nothing waits for acks any more. The window offers to resume it."""
        with self._cond:
            if not self.connected or self.lost_reason:
                return
            self.lost_reason = why
            self.connected = False
            self.homed_axes.clear()
            self.manual_zero = False
            job = self._job
            if job is not None and not job.finished and self.busy:
                job.aborted = True
                job.lost = why
            self._poll_stop.set()
            self._job_stop.set()
            self._fail_pending(Response(Kind.ERROR, LOST, text=why))
        self._emit(parse_line(f"[MSG:Verbindung zur Steuerung verloren: {why}]"))
        for fn in list(self.on_lost):
            try:
                fn(why)
            except Exception:  # noqa: BLE001
                pass

    # -------------------------------------------------------------- sending
    def _out(self, data: bytes, still=None) -> bool:
        ""
        if RT_STATUS in data and not data.endswith(b"\n"):
            # one question at a time (grbl/reports.py); whatever else is in the packet goes out as always
            data = data.replace(RT_STATUS, b"") + (RT_STATUS if self.reports.ask() else b"")
            if not data:
                return True
        if data.strip(RT_STATUS + RT_FEED_HOLD + RT_SOFT_RESET):
            self._sent_since = True             # noted before it goes (_reset_serves)
        try:
            if still is None:
                self.transport.write(data)
                return True
            checked = getattr(self.transport, "write_checked", None)
            if checked is not None:
                return checked(data, still)
            if not still():
                return False
            self.transport.write(data)
            return True
        except Exception as e:
            self._tl.wire = e
            raise

    @contextlib.contextmanager
    def _wire(self):
        """Around every way to the gate, outside of all locks: a failed write is a lost link, whatever it was."""
        self._tl.wire = None
        try:
            yield
        except Exception:
            e, self._tl.wire = self._tl.wire, None
            if e is not None and self.link_watch > 0 and not self._linking:     # connect() reports its own failure
                self._link_lost(f"Schreiben zur Steuerung fehlgeschlagen ({e})")
            raise

    def realtime(self, cmd: bytes) -> None:
        with self._wire():
            self._realtime(cmd)

    def _realtime(self, cmd: bytes) -> None:
        if not cmd or any(b not in RT_KNOWN for b in cmd):      # this way passes no gate: only single known commands
            raise GrblError("Kein Echtzeitbefehl, nicht gesendet.")
        if any(b in _RT_HALTS for b in cmd):    # a stop and something else in one: the stop counts
            cmd = bytes(b for b in cmd if b in _RT_HALTS or b == RT_STATUS[0])
        elif cmd.strip(RT_STATUS):              # "go on" and the controls, which can raise the power
            go, power = RT_CYCLE_START in cmd, any(b in POWER_BYTES for b in cmd)

            def why():
                return self._no_go_on(go) or (self._no_power() if power else "")
            with self._stop_lock:
                no = why()
                if not no and not self._out(cmd, lambda: not why()):      # once more after the wait
                    no = why() or "Nicht gesendet."
            if no:
                raise GrblError(no)
            return
        else:
            if self.lost_reason:
                raise GrblError(f"Verbindung verloren: {self.lost_reason}")
            self._out(cmd)
            return



        with self._stop_comes("reset" if RT_SOFT_RESET in cmd else "jog" if RT_JOG_CANCEL in cmd else "halt"), \
                self._stop_lock:
            self.stop_count += 1
            self._run_at = 0.0                  # no control of the power before the next report "Run"
            if not getattr(self._tl, "release", False) or cmd != RT_JOG_CANCEL or self._job_starting:
                self.hard_stops += 1
            halt = None
            if RT_FEED_HOLD in cmd or RT_SAFETY_DOOR in cmd:
                halt = self._halt = After(halted, 2)    # no "go on" before the controller has said that it holds
            if self._job_starting and (RT_SOFT_RESET in cmd or RT_JOG_CANCEL in cmd):



                if self._job is not None:
                    self._job.aborted = True
                self._job_stop.set()
            if RT_SOFT_RESET in cmd:
                self.homed_axes.clear()
                self.manual_zero = False
                self._write_reset(cmd, getattr(self._tl, "reset_for", None))
            else:
                self._out(cmd)
            if halt is not None:
                halt.written(self.reports.now())

    def _in_buffer(self) -> int:
        return sum(p.size for p in self._pending)

    line_guard = None       # callable(text): raises when a line that is nobody's own must not go out now
    s_max_of = None         # callable -> S max of the device profile (GRBL devices), or None: see laser_settings_problem

    def _queue_line(self, text: str, stop: threading.Event | None = None, counted: bool = True,
                    guard=None) -> _Pending | None:
        with self._wire():
            while True:
                p = self._put_line(text, stop, counted, guard)
                if p is not _AGAIN:
                    return p

    def _put_line(self, text: str, stop: threading.Event | None, counted: bool, guard) -> _Pending | None:
        bad = unsafe_char(text)
        if bad is not None:          # would act as a realtime/control byte in the controller
            raise GrblError(f"Zeile enthält das Steuerzeichen {bad!r} und wird nicht gesendet: {text[:40]!r}")
        if is_firmware_write(text) and (getattr(self._tl, "firmware", None) != text or is_protected(text)):
            refuse_firmware(text)        # only the line of an approved plan passes (grbl/firmware.py)
        data = (text + "\n").encode()
        if len(data) > self.rx_limit:
            raise GrblError(f"Zeile zu lang für GRBL ({len(data)} Bytes): {text[:40]}")
        p = _Pending(text, len(data), counted=counted)
        only_off = _ONLY_OFF.fullmatch(text) is not None
        until = getattr(self._tl, "off_until", None) if only_off else None      # an off never waits for ever

        t0 = time.monotonic()

        def late() -> bool:                     # in a job the M5 has no time of its own: the watch ends it
            return until is not None and time.monotonic() > until() \
                or stop is not None and only_off and not is_plain_off(text) and self._stuck(t0)
        gone = lambda: bool(self.lost_reason) or not self.connected     # noqa: E731
        # the link broke or is being cut while this line waited: only the plain laser-off still goes out, whatever
        # else would keep it back (STOP, the end of its job, the failed queue). Nobody answers it any more
        last_off = lambda: only_off and gone()                          # noqa: E731
        came = self.stop_count
        acts = may_burn(text) or is_motion_line(text) or is_file_start(text)

        def stopped() -> bool:
            """The one question: does a STOP, the end of its job or the end of the link keep this line here?"""
            if only_off:
                return False                    # it only ever makes things safer, whoever sends it and whenever
            if gone() or self._order_stopped():
                return True
            if acts and not self._reset_done.is_set():
                return True                     # its late answer would count for this beam (off_watch.py), and nobody
                                                # knows what a controller does that did not say it began anew
            if self._off_open() or self._check_keeps():
                return True                     # nothing (no beam, no job) before the laser-off is answered, and
                                                # nothing but the check itself while a start is checked
            if stop is not None:                # a line of the job: only a reset ends that, no jog cancel
                if "reset" in self._coming():
                    stop.set()
                return stop.is_set()
            # nobody's order (console): what waited here while a STOP came is older than that STOP
            return any(k != "halt" for k in self._coming()) or self.stop_count != came
        # The write happens outside _cond: the device may answer from its own
        # thread while we write, and that answer needs _cond. _write_lock keeps
        # the order of bytes on the wire equal to the order in _pending.
        with self._turn(self._write_lock, late):

            if self._order_stopped() and not only_off:
                raise GrblError(f"Vorher gestoppt, nicht gesendet: {text[:40]}")
            with self._cond:
                while self._in_buffer() + p.size > self.rx_limit and not last_off():
                    if stop is not None and stop.is_set():
                        return None
                    if late():
                        raise GrblError(f"Kein Platz im Puffer der Steuerung, nicht gesendet: {text[:40]}")
                    if self._order_stopped() and not only_off:    # STOP came while the buffer was full
                        raise GrblError(f"Vorher gestoppt, nicht gesendet: {text[:40]}")
                    self._cond.wait(0.1)
            # from here to the write nothing can come between: a STOP either is counted before (and the line stays
            # here) or waits until this one line is on the wire
            with self._turn(self._stop_lock, late):
                if stopped():
                    if stop is not None and stop.is_set():
                        return None              # the job this line belongs to was stopped
                    if self._check_keeps() and not self._order_stopped():
                        raise GrblError(f"{check.OPEN}: {text[:40]}")
                    if self._off_open() and not self._order_stopped():
                        raise GrblError(f"Das Ausschalten des Lasers ist noch nicht bestätigt, nicht gesendet: {text[:40]}")
                    if acts and not self._reset_done.is_set() and not self._order_stopped():
                        raise GrblError(f"{BEAM_DOUBT if self._beam_doubt() else RESET_OPEN} Nicht gesendet: {text[:40]}")
                    raise GrblError(f"Vorher gestoppt, nicht gesendet: {text[:40]}")
                if only_off:
                    pass                         # no guard keeps an off back
                elif guard is not None:



                    if not guard():
                        raise GrblError(f"{REVOKED}: {text[:40]}")
                elif stop is None and self.line_guard is not None:
                    self.line_guard(text)       # nobody's own line while a beam is open: refused, whatever it is
                if stop is None and guard is None and self.move_guard is not None and is_motion_line(text):



                    self.move_guard()
                if is_homing(text):
                    self._homing_limit = self._homing_time()
                if is_motion_line(text):
                    self.drive_count += 1
                with self._cond:
                    self._pending.append(p)
                    self.sent_log.append(text)
                try:
                    self._beam_begins(p, own=guard is not None)
                except GrblError:
                    with self._cond:
                        self._pending.remove(p)
                        self.sent_log.pop()
                        self._cond.notify_all()
                    raise
                self._drove(text, p)        # among the waiting lines first: an answer or a restart now leaves its mark
                try:




                    still = lambda: last_off() or not (p.done.is_set() or stopped() or late())   # noqa: E731
                    went = self._out(data, still)
                except Exception as e:  # noqa: BLE001 - serial write timeout (USB stalled) or lost port
                    self._drive_answered(p, self.reports.now(), over=False)     # it may have arrived all the same
                    p.done.set()
                    with self._cond:
                        if p in self._pending:
                            self._pending.remove(p)      # it never reached the controller: do not count it
                        self._cond.notify_all()
                    raise _WireBroken(f"Die Steuerung nimmt nichts mehr an (USB hängt: {e}). Bitte Kabel prüfen und "
                                      "neu verbinden; die Position danach mit einer Homefahrt prüfen.") from e
                if not went:
                    if guard is None:
                        self._beam_unsent(p)
                    self._drive_answered(p, self.reports.now())
                    with self._cond:
                        if p in self._pending:
                            self._pending.remove(p)
                        if self.sent_log and self.sent_log[-1] == text:
                            self.sent_log.pop()             # it never went out
                        self._cond.notify_all()
                    if stop is not None and stop.is_set():
                        return None
                    if late() and not gone():
                        raise GrblError(f"Die Steuerung nimmt in der Frist nichts an, nicht gesendet: {text[:40]}")
                    if only_off and not gone():
                        return _AGAIN            # the controller started anew meanwhile: queued once more
                    raise GrblError(f"Die Steuerung hat sich neu gemeldet oder es wurde gestoppt, nicht gesendet: "
                                    f"{text[:40]}. Bitte zuerst die Homefahrt.")
                if gone():
                    with self._cond:                # on the wire of a lost link: no answer will ever come
                        if p in self._pending:
                            self._pending.remove(p)
                        if not p.done.is_set():
                            self._answer(p, Response(Kind.ERROR, LOST, text=self.lost_reason or "getrennt"))
        return p

    @contextlib.contextmanager
    def _turn(self, lock, late):
        while not lock.acquire(timeout=0.1):
            if late():
                raise GrblError("Die Leitung zur Steuerung ist belegt, nicht gesendet.")
        try:
            yield
        finally:
            lock.release()

    def refuse_lines(self, lines) -> None:
        """Raises when send() would refuse one of the lines at the firmware lock, and for no other reason."""
        refuse_outgoing(lines)

    def send(self, line: str, timeout: float = 10.0, guard=None) -> Response:
        """Send one line and wait for its ok/error. Feedback lines that GRBL
        sends before the ok (e.g. for $$ or $I) are in response.lines. `guard`: asked right before the write,
        under the stop lock; False keeps the line back (GrblError)."""
        text = outgoing(line)
        if not text:                         # this ok and that of "?" are no answers: is_answered_by_the_controller
            return Response(Kind.OK, "ok")
        if text.upper().startswith(("$J", "$H")):
            self._move_allowed()             # a jog or homing line typed or sent by a tool: the same word
        if text.upper().replace(" ", "") == "$HZ":



            self.homed_axes.clear()
        if text in ("?", "!", "~"):      # typed in the console: it is a realtime command, send it as one
            self.realtime(text.encode())
            return Response(Kind.OK, "ok")
        off = _ONLY_OFF.fullmatch(text) is not None
        if self.busy and not (off and guard is not None):       # the off of a dot or Fire (it brings its guard) passes
            raise GrblError("Ein Auftrag läuft gerade. Zum Abschalten STOPP drücken." if off else
                            "Ein Auftrag läuft gerade.")
        if off and not _ONLY_AIR.fullmatch(text):
            return self._send_off(text, timeout, guard)
        if re.match(r"^(G\+?2[01])?G\+?(10|92|5[4-9])", text.upper().replace(" ", "")) or text.upper().startswith("$RST"):
            self.last_wco = None                # the work zero may be another now: only a new report counts
        if re.match(r"^\$\d+\s*=", text) or text.upper().startswith("$RST"):
            self._settings_seen = None          # a setting was written: what was read before is old ($J= is a jog)
        # the guard only where there is one: whoever wraps _queue_line (the Pi service's tests) keeps working
        p = (self._queue_line(text, counted=False, guard=guard) if guard is not None
             else self._queue_line(text, counted=False))    # not a job line (e.g. an end rule)
        homing = is_homing(text)
        if homing:
            timeout = self._homing_time()
        if not p.done.wait(timeout) or homing and p.result.raw == LOST:
            raise NoAnswer(HOMING_OPEN if homing else f"Keine Antwort auf '{text}' nach {timeout:g} s.")
        r = p.result
        r.lines = p.lines  # type: ignore[attr-defined]
        if r.kind == Kind.OK:
            u = text.upper().replace(" ", "")
            if u == "$H":
                self._jog_end = None
                self._pos_after = self._status_seq      # homing moved the origin: older reports are worthless
                self.homed_axes |= {"X", "Y", "Z"}
            elif u in ("$HX", "$HY", "$HZ"):
                self._jog_end = None
                self._pos_after = self._status_seq
                self.homed_axes.add(u[2])
            if u == "$X" or u.startswith("$H"):
                self._status_after(u)                   # the lock is gone now, the last report still says Alarm
            if u == "$H":
                self.probing = False                    # only with a report after the full run
        return r

    def _send_off(self, text: str, timeout: float, guard) -> Response:
        """A laser-off counts only once it is answered with ok. One time for everything, the waits for the lock, the
        buffer and the end of a jog included: OFF_WAIT from the call on once a STOP has come; without one the time of
        the caller, and meanwhile the watch (off_watch.py) resets when the head stands for OFF_WAIT. During a jog GRBL refuses every line (error:9), so after its end the
        off goes out once more, once. No ok by then, or another error: reset, which takes the beam off for sure.
        Nothing else goes out from the call on until the ok or the answer to that reset. A dot and Fire (guard) have a
        time and a reset of their own (_laser_off_confirmed): two resets for one beam would leave one unanswered."""
        t0, stops = time.monotonic(), self.stop_count
        stopped = lambda: self.stop_count != stops or self._order_stopped()     # noqa: E731
        end = lambda: t0 + (min(timeout, OFF_WAIT) if stopped() else timeout)       # noqa: E731
        resets, watched = self._resets_so_far(), self._beam_resets
        if guard is None:
            self._beam_begins()
        why = ""
        waiting = _Pending(text, 0)             # from the call on, not only once it is in the buffer
        with self._reset_cond:                  # two at once: none may drop the other
            self._offs = [x for x in self._offs if not x.done.is_set()] + [waiting]
        self._tl.off_until = end
        try:
            for again in (False, True):
                p = self._queue_line(text, counted=False) if guard is None else \
                    self._queue_line(text, counted=False, guard=guard)
                while not p.done.wait(0.02):
                    if time.monotonic() > end():
                        break
                if not p.done.is_set():
                    why = f"Keine Antwort auf '{text}'"
                    break
                r = p.result
                r.lines = p.lines  # type: ignore[attr-defined]
                if r.kind == Kind.WELCOME and self._beam_resets != watched and guard is None:
                    why = f"Keine Antwort auf '{text}'"         # it was the reset of the watch that ended the wait
                    break
                if r.kind != Kind.ERROR:
                    waiting.done.set()          # ok; an alarm and a restart have the beam off as well
                    return r
                if r.code != 9 or again or guard is not None or not self._jog_over(end):
                    if guard is not None or self.lost_reason or self.status.state.startswith("Alarm"):
                        waiting.done.set()
                        self._beam_waits_over()
                        return r
                    why = f"{text}: error:{r.code}"
                    break
        except GrblError as e:
            if self.lost_reason or not self.connected or guard is not None:
                waiting.done.set()
                self._beam_waits_over()
                raise
            why = str(e)
        finally:
            self._tl.off_until = None
        if guard is not None:
            waiting.done.set()
            raise GrblError(f"{why} nach {timeout:g} s.")
        if self._beam_resets == watched:        # `waiting` stays open until the reset is answered (_resets_settle)
            self._reset_unless_under_way(resets)
        raise GrblError(f"Laser-Aus nicht bestätigt ({why}). Reset angefordert, noch nicht bestätigt. "
                        "Bitte nachsehen, ob der Strahl aus ist, und eine Homefahrt machen.")

    def _jog_over(self, end) -> bool:
        """After an error:9: waits for the end of the jog that was the reason. False: there was none, or no time."""
        jog = False
        while time.monotonic() < end():
            try:
                st = self.query_status(0.3)
            except GrblError:
                continue
            if not st.state.startswith("Jog"):
                return jog or st.state == "Idle"
            jog = True
            time.sleep(0.03)
        return False

    def _status_after(self, what: str) -> None:
        """A report from after $H / $X. Without one the position is not known, and that is said, not passed over."""
        for _try in range(4):
            try:
                if self.query_status(0.5).mpos is not None:
                    return
            except GrblError:
                continue
        self.homed_axes.clear()
        raise GrblError(f"Die Steuerung meldet nach {what} keinen Status mit Position. Die Kopfposition ist unbekannt. "
                        "Bitte neu verbinden und eine Homefahrt machen.")

    def command(self, line: str, timeout: float = 10.0, guard=None) -> list[Response]:
        """Like send() but raises on error/alarm and returns the feedback lines."""
        r = self.send(line, timeout) if guard is None else self.send(line, timeout, guard=guard)
        need_ok(line, r)
        return r.lines  # type: ignore[attr-defined]

    # ------------------------------------------------------- high level ops
    _settings_seen: dict | None = None        # the last $$ answer of this connection (for the zero run time)

    def settings(self) -> dict[int, str]:
        out = {r.code: r.text for r in self.command("$$") if r.kind == Kind.SETTING}
        if out:
            self._settings_seen = out
        return out

    def unlock(self) -> None:
        # right after a STOP its reset is still on the way (hold, 0.3 s, reset, greeting): an $X sent into that gap
        # was lost and the user read "Steuerung wurde zurückgesetzt". No answer to the reset: $X tells it itself.
        self._reset_done.wait(3.0)
        self.command("$X")

    _homing_limit: float = HOMING_TIMEOUT      # seconds the running zero run may take (_homing_time)

    def _homing_time(self) -> float:
        """One time for every way a zero run goes out (button, console, macro, job, Pi), for the wait and for the watch
        of the link: what the machine needs (its ways and its seek rate). Not read yet: the longest."""
        return homing_seconds(self._settings_seen) if self._settings_seen else HOMING_MAX

    def home(self) -> None:
        """Zero run."""
        self._move_allowed()
        stops = self.stop_count
        if not self._settings_seen:


            with contextlib.suppress(Exception):
                self.settings()
        if self.stop_count != stops:            # STOP came while the values were read: the run does not follow
            raise GrblError("Vorher gestoppt. Die Homefahrt wurde nicht gestartet.")
        self.command("$H")

    def _require_xy_reference(self, settings=None) -> None:
        if self.homed:
            return
        if settings is None:
            settings = self.settings()
        try:
            homing = float(settings[22])
        except (KeyError, TypeError, ValueError):
            homing = None
        if homing == 1:
            raise GrblError("Position nicht bestätigt. Bitte zuerst eine Homefahrt durchführen.")
        if homing != 0:
            raise GrblError("Homefahrt-Einstellung unbekannt. Bitte die Steuerung prüfen.")

    def jog(self, x: float = 0, y: float = 0, z: float = 0, feed: float = 3000) -> None:
        ""
        self._move_allowed()
        # Recheck at dispatch, including delayed jogs after loss of reference.
        if z and not (self.homed or getattr(self, "manual_zero", False)):
            up = -z if getattr(self, "z_reversed", False) else z
            if not up > 0:
                raise MoveRefused("Position nicht bestätigt. Bitte zuerst eine Homefahrt durchführen.")
        stops = self.stop_count
        with self._jog_lock:
            base = None
            if x or y:
                self._require_xy_reference()
                self._require_bed_frame()
                base = self._jog_base()
                if base is None:
                    raise GrblError("Kopfposition unbekannt, Jog nicht gefahren")
                if self.travel is not None:
                    x, y = self._clip_relative(x, y, base)
                x, y = self._before_zone(x, y, base)
            parts = [f"{a}{v:.3f}" for a, v in (("X", x), ("Y", y), ("Z", z)) if abs(v) >= 0.0005]
            if parts:
                if self.stop_count != stops:    # STOP came while the checks asked the controller
                    raise GrblError("Vorher gestoppt, nicht gefahren.")
                self._jog_line("$J=G91 G21 " + " ".join(parts) + f" F{feed:g}", stops, base if x or y else None)
                if x or y:
                    self._jog_runs((base[0] + x, base[1] + y), stops)

    def _jog_runs(self, end: tuple[float, float], stops: int) -> None:
        """The controller has taken an X/Y jog that ends there."""
        with self._cond:
            self._jog_seq, self._jog_stops = self._status_seq, stops
            self._jog_end = None if self._jog_lost else end

    def _before_zone(self, x: float, y: float, base: tuple[float, float],
                     whole: bool = False) -> tuple[float, float]:
        """The step, ended at the edge of a no-go zone. whole: a target is reached or refused, not shortened."""
        zones = self.no_go() if self.no_go is not None and (x or y) else None
        if not zones:
            return x, y
        from ..core.jobcheck import zone_ahead
        part, name = zone_ahead(zones, base[0], base[1], base[0] + x, base[1] + y)
        if part >= 1.0:
            return x, y
        if whole or math.hypot(x, y) * part < 0.05:
            raise GrblError(ZONE_AHEAD.format(name=name))
        return x * part, y * part

    def _jog_base(self) -> tuple[float, float] | None:
        """Where the next jog starts (_where_now). When that is not known, the controller is asked for a moment:
        after a report without a position, and while the head still drives, only its standstill tells."""
        if self._pos_after is not None:
            # the report from before the homing counts from another origin; a jog reckoned from it ends outside
            # the limits of the controller (error:15 right after homing on lasers of other makers)
            for _try in range(5):
                if self._status_seq > self._pos_after:
                    break
                try:
                    self.query_status(0.5)
                except GrblError:
                    pass
            if self._status_seq <= self._pos_after:
                return None
            self._pos_after = None
        end = time.monotonic() + 0.8
        while True:
            base = self._where_now()
            if base is not None or time.monotonic() > end:
                return base
            try:
                self.query_status(0.3)
            except GrblError:
                pass
            if self._where_now() is None:
                time.sleep(0.05)

    def _where_now(self) -> tuple[float, float] | None:
        """Where the head stands, or where the jog that runs will end. None = not known. Asks nothing."""
        with self._cond:
            st = self.status
            # no report since the last jog was acknowledged, or still jogging: the report would be stale, the jog
            # target is where the next one starts - unless that jog was stopped or is none of ours
            if st.state == "Jog" or self._status_seq == self._jog_seq:
                return self._jog_end if self._jog_stops == self.stop_count else None
            if self._jog_lost or st.mpos is None or st.state in ("Run", "Hold", "Home", "Homing"):
                return None
            self._jog_end = None                    # that jog is over
            return float(st.mpos[0]), float(st.mpos[1])

    def bed_shift(self) -> tuple[float, float]:
        """How far the work zero the controller reports (G54, WCO) lies from the one of the profile, in X and Y.
        The travel limits belong to the machine bed, not to the workpiece zero: with a shifted zero a target of
        430 mm on a 443 mm bed can lie at 450 mm of the bed. (0, 0) when nothing was reported or nothing shifted."""
        seen = self.last_wco
        if seen is None or len(seen) < 2:
            return 0.0, 0.0
        own = self.work_offset or (0.0, 0.0)
        out = []
        for i in (0, 1):
            v = float(seen[i]) - float(own[i] if i < len(own) else 0.0)
            out.append(v if math.isfinite(v) and abs(v) >= 0.0005 else 0.0)
        return out[0], out[1]

    def _frame_at_write(self, text: str, base: tuple[float, float]) -> bool:
        """The guard of an X/Y jog, asked right before its write: the questions to the controller between the checks
        and here can have brought another work zero, and then target, limits and zones were reckoned in the wrong
        frame. The same for the place the way was reckoned from (base): limits and zones hold only from exactly there.
        Asks the controller nothing itself. It stands in for the two guards of a line without its own."""
        if self.line_guard is not None:
            self.line_guard(text)
        if self.move_guard is not None:
            self.move_guard()
        self._require_bed_frame(ask=False)
        now = self._where_now()
        if self._jog_lost or self.status.mpos is None or now is None:
            raise MoveRefused("Kopfposition unbekannt, nicht gefahren")
        if any(abs(a - b) > 0.001 + 1e-6 for a, b in zip(now, base)):       # what the controller tells apart
            raise MoveRefused("Der Kopf steht nicht mehr dort, wo der Weg berechnet wurde. Nicht gefahren.")
        return True

    def _stand_still(self) -> tuple[float, float]:
        """One fresh report. Never wait out a move: the job was already calculated before it ended."""
        try:
            st = self.query_status(START_WAIT)
        except GrblError:
            raise GrblError(NO_ANSWER) from None
        if st.state not in ("Idle", "Check") or st.mpos is None:
            raise GrblError("Der Kopf fährt noch oder seine Position ist unbekannt. Starte den Auftrag, sobald "
                            "er steht.")
        return float(st.mpos[0]), float(st.mpos[1])

    def _still_there(self, at: tuple[float, float]) -> None:
        """The last look before a job takes over, without a question: work zero, standstill and position together."""
        self._require_bed_frame(ask=False)
        st = self.status
        if st.state not in ("Idle", "Check") or st.mpos is None or math.dist(at, st.mpos[:2]) > 0.02:
            raise GrblError("Der Kopf hat sich während der Prüfung bewegt. Starte den Auftrag noch einmal, sobald er "
                            "steht.")

    def _require_bed_frame(self, ask: bool = True, wait: float = math.inf) -> None:
        ""
        seen = self.last_wco
        end = time.monotonic() + wait
        for _try in range(12 if ask else 0):        # ask=False: only what is known, no question
            if seen is not None or time.monotonic() > end:
                break
            try:
                self.query_status(min(0.5, max(0.05, end - time.monotonic())))
            except GrblError:
                break
            seen = self.last_wco
            if seen is None:
                time.sleep(0.05)
        if seen is None or len(seen) < 2:
            raise MoveRefused("Die Steuerung hat ihren Werkstück-Nullpunkt (G54) noch nicht gemeldet. "
                              "Nicht gefahren. Bitte kurz warten oder neu verbinden.")
        sx, sy = self.bed_shift()
        if sx or sy or not all(math.isfinite(float(v)) for v in seen[:2]):
            raise MoveRefused(f"In der Steuerung ist der Werkstück-Nullpunkt verschoben (G54 um X {sx:g}, Y {sy:g} mm "
                              "gegenüber dem Geräteprofil). So fährt und brennt AxolBeam nicht, weil die Bettgrenzen "
                              "nicht mehr stimmen. Abhilfe: Einrichtungsassistent, Seite Nullpunkt.")

    def _clip_relative(self, x: float, y: float, base: tuple[float, float]) -> tuple[float, float]:
        out = []
        for i, (d, b) in enumerate(((x, base[0]), (y, base[1]))):
            if not d:
                out.append(0.0)
                continue
            # never further out than now, never the other way round
            lo, hi = self._axis_limits(i)
            lo, hi = min(lo, b), max(hi, b)
            out.append(max(lo, min(hi, b + d)) - b)
        if (x or y) and not any(abs(v) >= 0.0005 for v in out):
            raise GrblError("Kopf steht schon am Rand des Arbeitsbereichs, Jog nicht gefahren")
        return out[0], out[1]

    def _axis_limits(self, i: int) -> tuple[float, float]:
        """The way of X (0) or Y (1) in the coordinates of the jogs: the bed of the profile, made smaller where the
        controller itself allows less (soft limits $20 with $130/$131). It never gets larger than the profile."""
        lo, hi = 0.0, float(self.travel[i])
        seen = self._settings_seen or {}
        st = self.status
        try:
            way = float(seen[130 + i])
            soft = float(seen[20]) == 1 and way > 0
            raw, pos = float(st.machine[i]), float(st.mpos[i])
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            return lo, hi
        if not soft:
            return lo, hi
        shift = raw - pos                       # where the bed of the profile starts in the machine's own numbers
        a, b = ((-way, 0.0) if self._counts_negative(i, raw, shift, way) else (0.0, way))
        a, b = a - shift, b - shift
        new = max(lo, a), min(hi, b)
        return new if new[0] <= new[1] else (0.0, 0.0)

    def _counts_negative(self, i: int, raw: float, shift: float, way: float) -> bool:
        """Does this axis run from -way to 0 (GRBL as it comes) or from 0 to way? Far from zero the position tells,
        and it stays known for this connection. Near zero (just homed: 1 or 2 mm of pull-off, on either side) the
        bed of the profile tells: with its start near -way the numbers are negative."""
        near = min(10.0, way / 4)
        if abs(raw) > near:
            self._way_sign[i] = raw < 0
        return self._way_sign.get(i, shift < -way / 2)

    # machine travel (X max, Y max) in mm; set by the window. Absolute jogs outside are refused
    # here, in one place, for every caller (Center Finder, camera search, go to ...).
    travel: tuple[float, float] | None = None

    def jog_to(self, x: float | None = None, y: float | None = None, feed: float = 3000) -> None:
        self._move_allowed()
        stops = self.stop_count
        with self._jog_lock:
            self._jog_to(x, y, feed, stops)

    def _jog_to(self, x: float | None, y: float | None, feed: float, stops: int) -> None:
        if x is not None or y is not None:
            self._require_bed_frame()
            if self._jog_lost and self._jog_base() is None:
                raise GrblError("Kopfposition unbekannt, nicht gefahren")
        if self.travel is not None:
            for i, name, v in ((0, "X", x), (1, "Y", y)):
                lo, top = self._axis_limits(i)          # also what the controller itself allows ($130/$131)
                if v is not None and not (lo - 0.01 <= v <= top + 0.01):
                    raise GrblError(f"Ziel {name} {v:.2f} liegt außerhalb des Arbeitsbereichs ({lo:g} bis {top:g} mm), "
                                    "nicht gefahren")
        parts = [f"{a}{v:.3f}" for a, v in (("X", x), ("Y", y)) if v is not None]
        if parts:
            self._require_xy_reference()
            base = self._jog_base()
            if base is None:
                raise GrblError("Kopfposition unbekannt, nicht gefahren")
            self._before_zone(0.0 if x is None else x - base[0], 0.0 if y is None else y - base[1], base,
                              whole=True)
            if self.stop_count != stops:        # STOP came while the checks asked the controller
                raise GrblError("Vorher gestoppt, nicht gefahren.")
            self._jog_line("$J=G90 G21 " + " ".join(parts) + f" F{feed:g}", stops, base)
            self._jog_runs((base[0] if x is None else x, base[1] if y is None else y), stops)

    def _jog_line(self, line: str, stops: int | None = None,
                  base: tuple[float, float] | None = None) -> None:
        """Every jog goes out here. GRBL forgets a jog cancel that reaches it before it has read the jog line: a STOP
        in that moment had no effect and the head drove on. So once the line is acknowledged and a STOP came since,
        the cancel goes out again (without counting: it belongs to the STOP that was counted already). base: the
        place in the frame of the bed an X/Y way was reckoned from, see _frame_at_write."""
        stops = self.stop_count if stops is None else stops
        if base is not None:
            self.command(line, guard=lambda: self._frame_at_write(line, base))
        else:
            self.command(line)
        if self.stop_count != stops:
            with self._wire():
                self._out(RT_JOG_CANCEL)

    def jog_to_switch(self, axis: str, to: float, feed: float) -> None:
        """Drive one axis slowly against its home switch (to: mm, below 0). See switch_run for the limits."""
        self._move_allowed()
        stops = self.stop_count
        line = switch_run(self, axis, to, feed)
        if self.stop_count != stops:
            raise GrblError("Vorher gestoppt, nicht gefahren.")
        self._jog_end = None                 # where it ends is what the run is to find out
        self._jog_line(line, stops)

    def restart(self, settle: float = 1.5, timeout: float = 6.0) -> None:
        """Soft reset on purpose (after the alarm of a switch run GRBL wants one before $H) and wait until the
        controller is back; settle: s after its welcome line, Grbl_ESP32 prints more. Our own reset is no STOP for
        the order it belongs to; a STOP that comes meanwhile still is one."""
        if self.busy:
            raise GrblError("Ein Auftrag läuft gerade.")
        self._move_allowed()
        mine = getattr(self._tl, "stops", None)
        with self._wire(), self._stop_lock:
            if self._order_stopped():
                raise GrblError("Vorher gestoppt.")
            if self._check_keeps():
                raise GrblError(check.OPEN + ".")
            self._own_welcomes = 0
            self.stop_count += 1             # for everybody else it is one: their lines are gone
            self.homed_axes.clear()
            self.manual_zero = False
            self._write_reset()
        try:
            self._reset_done.wait(timeout)
            time.sleep(max(0.0, settle))
            try:
                self.query_status(2.0)
            except GrblError:                # $H follows anyway and reports its own error
                pass
        finally:
            own, self._own_welcomes = 1 + (self._own_welcomes or 0), None
            if mine is not None:
                self._tl.stops = mine + own

    def jog_cancel(self) -> None:
        self.realtime(RT_JOG_CANCEL)

    def jog_release(self) -> None:
        ""
        self._tl.release = True
        try:
            self.realtime(RT_JOG_CANCEL)
        except Exception:
            with self._stop_lock:
                self.hard_stops += 1
            raise
        finally:
            self._tl.release = False

    def wait_idle(self, timeout: float = 300.0) -> Status:
        ""
        end = time.monotonic() + timeout
        while True:
            st = self._fresh(0.5)
            if st is not None and st.state != "Jog":
                break
            if time.monotonic() > end:
                raise GrblError("Jog wird nicht fertig.")
            if st is not None:
                time.sleep(0.05)
        self.command("G4 P0", timeout=timeout)
        while time.monotonic() < end:
            st = self._fresh(0.5)
            if st is not None and st.state == "Idle":
                return st
        raise GrblError("Steuerung wird nicht Idle.")

    def _fresh(self, timeout: float) -> Status | None:
        """A report that was made after this call: one that is still under way is waited for and does not count."""
        note, end = After(lambda _st: 1, 1), time.monotonic() + timeout
        note.written(self.reports.now())
        while True:
            seq = self._status_seq
            self.realtime(RT_STATUS)            # stays here while another question is open
            with self._cond:
                self._cond.wait_for(lambda: self._status_seq != seq, max(0.0, min(0.1, end - time.monotonic())))
                if note.seen(self.status):
                    return self.status
            if time.monotonic() > end:
                return None

    def query_status(self, timeout: float = 1.0) -> Status:
        st = self._fresh(timeout)
        if st is None:
            raise GrblError("Kein Statusbericht.")
        return st

    # ----------------------------------------------------------------- jobs
    @property
    def busy(self) -> bool:
        return self._job_starting or (self._job_thread is not None and self._job_thread.is_alive())

    # ------------------------------------------------------------- overrides
    def set_override(self, kind: str, percent: int) -> None:
        """Adjust Speed / Adjust Power while a job runs (GRBL real-time overrides,
        10 ... 200 %). kind: "feed" or "power". The power goes out only while the job really runs; in a pause it waits
        and is sent once the job runs on (grbl/power_wait.py, power_waits)."""
        percent = max(10, min(200, int(round(percent))))
        if kind != "feed":
            no = self._no_go_on(False)
            if no:
                raise GrblError(no)
            self._wish_power(percent)           # the poll thread sends it
            if not self.poll_interval:
                self._fresh(0.5)
                self._power_go()
            return
        self._send_override(kind, percent)

    _power_error = GrblError

    def _power_go(self) -> None:
        w = self._wish_due()
        if w is None:
            return
        try:
            self._send_override("power", w[0])
        except GrblError:
            return                              # halted at this very moment: it waits on, or lapses with its job
        self._wish_done(w)

    def _send_override(self, kind: str, percent: int) -> None:
        reset, up10, down10, up1, down1 = ((0x90, 0x91, 0x92, 0x93, 0x94) if kind == "feed"
                                            else (0x99, 0x9A, 0x9B, 0x9C, 0x9D))
        seq = [reset]
        d = percent - 100
        step10, step1 = (up10, up1) if d > 0 else (down10, down1)
        seq += [step10] * (abs(d) // 10) + [step1] * (abs(d) % 10)
        self.realtime(bytes(seq))

    def fire(self, s_value: float, on: bool = True) -> None:
        """Fire button: laser on at low power while held (M3 = constant, also standing)."""
        if on:
            self.send(f"M3 S{int(round(s_value))}")
            self.send("G1 F1000")
        else:
            self.send("M5 S0")

    def _send_plan(self, plan) -> None:
        """The lines of an approved plan (write_firmware checked it), each answered with ok before the next."""
        for line in plan.lines:
            # exactly this line (as send() prepares it), from this thread
            self._tl.firmware = line if line.startswith("$") else clean_gcode_line(line)
            try:
                self.command(line)
            except GrblError as e:
                raise GrblError(f"Abgebrochen: {e}.") from None
            finally:
                self._tl.firmware = None

    def start_file(self, line: str) -> Response:
        """Start a file of the controller's SD card ($F=, $SD/Run=). Only for the window that asked first: any other
        such line is refused at the gate. The same words before a start as for a job."""
        if not is_file_start(line):
            raise GrblError(f"Kein Dateistart: {str(line)[:40]}")
        if self.busy:
            raise GrblError("Ein Auftrag läuft gerade.")
        if self.alarm is not None or self.status.state == "Alarm":
            raise GrblError("Steuerung ist im Alarm. Mache zuerst eine Homefahrt.")
        self._move_allowed()
        if self.start_guard is not None:
            self.start_guard()
        self._tl.firmware = line.strip()
        try:
            return self.send(line)
        finally:
            self._tl.firmware = None

    def start_job(self, lines: Iterable[str], on_progress: Callable[[JobResult], None] | None = None,
                  stop_on_error: bool = True, synchronous: bool = False, check: check.Check | None = None) -> JobResult:
        """check: a start from the window (grbl/check.py): its lines go out, all questions are answered already."""
        if check is not None:
            # the checked list itself, nothing to compare after the click; a copy only comes from who guards start_job
            if check.lines is None or lines is not check.lines and list(lines) != check.lines:
                raise GrblError("Diese Zeilen sind nicht geprüft.")
            return self._start_checked(check, on_progress, stop_on_error, synchronous)
        if self.busy:
            raise GrblError("Es läuft schon ein Auftrag.")
        if self._check_keeps():
            raise GrblError("Es wird schon ein Start geprüft.")
        stops = getattr(self._tl, "stops", None)
        stops = self.stop_count if stops is None else stops
        # a Stop shortly before: its reset (answered by the welcome line) must be through
        # first, else the late restart lands in the new job
        if not self._reset_done.wait(3.0):
            raise GrblError(RESET_UNCLEAR)
        if self.alarm is not None or self.status.state == "Alarm":
            raise GrblError("Steuerung ist im Alarm. Mache zuerst eine Homefahrt.")
        first = self._stand_still()             # before the longer settings query
        self._require_bed_frame(wait=START_WAIT)
        cleaned = [c for c in (clean_gcode_line(l) for l in lines) if c]
        for k, c in enumerate(cleaned):          # nothing of the job goes out when one line is unsafe
            bad = unsafe_char(c)
            if bad is not None:
                raise GrblError(f"Auftragszeile {k + 1} enthält das Steuerzeichen {bad!r} "
                                f"(Echtzeitbefehl für die Steuerung), Auftrag nicht gestartet: {c[:40]!r}")
        if self._only_wpos and any(may_burn(c) for c in cleaned):
            raise GrblError(NO_MACHINE_POS)
        pauses = PauseCheck()
        for c in cleaned:
            pauses.line(c, is_motion_line(c))
        refuse_firmware(cleaned)                 # start code, end code, a G-code file: the whole job stays here
        if self.check_settings:
            try:
                with self.order(stops):         # the settings line belongs to this start, even without a caller's order
                    self._check_laser_settings(cleaned)
            except GrblError:
                if self.stop_count != stops:    # refused because of a STOP, not because of the settings: say that
                    self._start_stopped()
                raise
        at = self._stand_still()                # before the zones: they are looked at from here
        self._still_there(first)                # a second Idle elsewhere cannot replace the first
        if self.lines_guard is not None:
            self.lines_guard(cleaned)           # raises: the job enters a no-go zone. It takes a while, so before:
        off = ends_off(cleaned)
        with self._stop_lock:
            if self.start_guard is not None:
                self.start_guard()
            if self.stop_count != stops:
                raise GrblError("Vorher gestoppt. Der Auftrag wurde nicht gestartet.")
            if self._off_open():
                raise GrblError("Das Ausschalten des Lasers ist noch nicht bestätigt. Der Auftrag wurde nicht gestartet.")
            self._still_there(at)               # the checks asked the controller: another work zero came with that
            if self._job_starting or (self._job_thread is not None and self._job_thread.is_alive()):
                raise GrblError("Es läuft schon ein Auftrag.")     # a second take-over at the same moment
            if self._check_keeps():
                raise GrblError("Es wird schon ein Start geprüft.")
            job = self._reserve(cleaned, off, stops)
        return self._run_job(job, cleaned, on_progress, stop_on_error, synchronous)

    def _reserve(self, cleaned: list[str], off: bool, stops: int, look=None) -> JobResult:
        """Under _stop_lock, after every check. stops: the count the yes belongs to. The reader handles a restart and
        a lost link under _cond: they came before (refused here) or find this job and its own stop, never in between.
        look: what else has to be right in this very moment, raises."""
        with self._cond:
            if self.stop_count != stops:
                raise GrblError("Vorher gestoppt. Der Auftrag wurde nicht gestartet.")
            if self.lost_reason or not self.connected:
                raise GrblError(f"Verbindung verloren: {self.lost_reason or 'getrennt'}")
            if self.alarm is not None:
                raise GrblError("Steuerung ist im Alarm. Mache zuerst eine Homefahrt.")
            if look is not None:
                look()
            self._power_wish = None
            self._job_starting = True           # reserved: busy from here on, not only when the thread lives
            self._job = JobResult(lines_total=len(cleaned), ends_off=off)
            self._off_failed = False
            self._job_stop = threading.Event()  # this job's own: every later STOP sets exactly this one
            return self._job

    def _run_job(self, job: JobResult, cleaned: list[str], on_progress, stop_on_error: bool, synchronous: bool) -> JobResult:
        js = self._job_stop                     # the job thread asks it before every single line
        if self.on_job is not None:
            try:
                self.on_job(job)                # raises: the window cannot note the danger, so nothing starts
            except BaseException:
                with self._stop_lock:
                    job.aborted = True
                    self._job_starting = False
                raise

        def run():
            t0 = time.monotonic()
            with self._stop_lock:
                self._job_starting = False      # the thread lives: abort() and busy see it from here on
            try:
                body(t0)
            except Exception as e:  # noqa: BLE001 - whatever breaks the job: beam off, stop the machine
                job.errors.append((job.lines_sent + 1, f"Auftrag abgebrochen: {e}", None))
                if not job.aborted or isinstance(e, _WireBroken):      # a broken wire marked it already: still try once
                    job.aborted = True
                    try:
                        self._abort_now()            # feed hold + soft reset: GRBL switches the beam off
                    except Exception:  # noqa: BLE001
                        pass
                job.seconds = time.monotonic() - t0
                job.finished = False
                if on_progress:
                    try:
                        on_progress(job)
                    except Exception:  # noqa: BLE001
                        pass

        def body(t0):
            # known modal state at the start (not a job line): absolute, mm, XY plane, beam off
            # and only a confirmed one: refused or unanswered, no line of the job follows it
            if not self._own_line_ok(job, js, JOB_PREFIX, PREPARE_WAIT):
                cleaned.clear()
            broken = lambda: job.errors and (stop_on_error or self._off_failed)     # noqa: E731
            for text in cleaned:
                if js.is_set() or broken():
                    break
                off = is_plain_off(text)
                if off:
                    self._beam_begins()
                p = self._queue_line(text, stop=js)
                if p is None:
                    break
                job.lines_sent += 1
                t1 = time.monotonic()
                while _ONLY_OFF.fullmatch(text) and not (p.done.wait(0.05) or js.is_set()):
                    if not off and self._stuck(t1):         # S0, M9: the watch knows only the M5
                        raise GrblError(f"Keine Antwort auf {text}")
                if synchronous:          # Transfer mode Synchronous: wait for ok of every line
                    with self._cond:
                        while self._pending and not js.is_set():
                            self._cond.wait(0.05)
                if on_progress:
                    on_progress(job)
            # G4 P0 is acknowledged only after all motion has finished
            end = None
            if not js.is_set() and not job.errors:
                end = self._queue_line("G4P0", stop=js, counted=False)   # not a job line
            # wait for the remaining acks and for the motion to finish (an error stops at once: the lines still in the
            # controller's buffer must not run on, e.g. error:20 for an unknown A axis). Without a report that it
            # stands the job is no success. The time runs from the G4 P0 on, also when its ok never comes; it rests
            # while the controller reports that it drives or is held (a long last line, a door), and a dwell or a
            # zero run at the end of the job, during which GRBL reports Idle or nothing, comes on top
            with self._cond:
                patience = STANDSTILL_WAIT + sum(_quiet_seconds(p.text, self._homing_limit) for p in self._pending)
            limit = time.monotonic() + patience
            proved = False
            while not js.is_set() and job.alarm is None and not broken():
                driven = end is not None and end.done.is_set()      # asked once a round, before the report below
                if driven and end.result.kind != Kind.OK:
                    job.errors.append((job.lines_sent, end.text, end.result.code))  # nobody knows whether all is driven
                    break
                if time.monotonic() > limit:
                    job.errors.append((job.lines_sent, "Kein Stillstand gemeldet. Bitte am Gerät nachsehen.", None))
                    self._off_failed = True     # its last M5 may wait behind whatever hangs: reset
                    break
                st = self._fresh(0.5)
                if driven and st is not None and st.state == "Idle":
                    proved = True
                    break
                if st is not None and st.state in ("Run", "Jog", "Hold", "Door", "Home"):
                    limit = time.monotonic() + patience
                js.wait(0.1)
            if js.is_set() and job.alarm is None:
                job.aborted = True        # stopped, disconnected, lost: whoever ended it, it is not finished
            elif broken() and not job.aborted:
                job.aborted = True        # before the reset: its welcome line is ours, not a restart
                self._abort_now()
            job.seconds = time.monotonic() - t0
            job.finished = proved and not job.aborted and job.alarm is None and not job.errors
            if on_progress:
                on_progress(job)

        try:
            self._job_thread = threading.Thread(target=run, daemon=True, name="grbl-job")
            self._job_thread.start()
        except BaseException:
            self._job_starting = False
            raise
        return job

    def _start_stopped(self) -> None:
        """A STOP overtook this start. Raises what the user has to do now; asks the controller nothing."""
        if self._settings_seen:                 # read on this connection: a laser with zero run needs one after a STOP
            self._require_xy_reference(self._settings_seen)
        raise GrblError("Vorher gestoppt. Der Auftrag wurde nicht gestartet.")

    def _own_line_ok(self, job: JobResult, js: threading.Event, text: str, wait: float) -> bool:
        """A line of the driver itself inside a job (not counted there): sent and answered with ok. Else the job has
        an error and goes no further."""
        p = self._queue_line(text, stop=js, counted=False)
        end = time.monotonic() + wait
        while p is not None and not js.is_set() and not p.done.wait(0.05):
            if time.monotonic() > end:
                job.errors.append((0, f"Keine Antwort auf die Vorbereitung ({text})", None))
                return False
        if p is None or js.is_set():
            return False
        if p.result.kind != Kind.OK:
            job.errors.append((0, text, p.result.code))
            return False
        return True

    def _check_laser_settings(self, cleaned: list[str]) -> None:
        try:
            s = self.settings()
        except GrblError as e:
            raise GrblError(f"Einstellungen $30/$32 nicht lesbar, Auftrag nicht gestartet: {e}") from None
        self._require_xy_reference(s)
        top = max((float(v) for c in cleaned for v in _S_WORD.findall(c)), default=0.0)
        s_max = self.s_max_of() if callable(self.s_max_of) else None
        if top <= 0:
            s_max = None                        # a job without any beam (a frame, a drive): only what is known
        bad = laser_settings_problem(s, s_max, top)
        if bad:
            raise GrblError(bad)

    def wait_job(self, timeout: float | None = None) -> JobResult | None:
        if self._job_thread:
            self._job_thread.join(timeout)
        return self._job

    def pause(self) -> None:
        self.realtime(RT_FEED_HOLD)

    def resume(self) -> None:
        self.realtime(RT_CYCLE_START)

    def _stop_number(self) -> int:
        """A new STOP: from now on its reset is due."""
        with self._reset_cond:
            self._stop_no += 1
            self._resets_due.add(self._stop_no)
            self._reset_done.clear()          # a new job waits for the welcome line of this reset
            self.reported = None
            return self._stop_no

    def reported_after_reset(self) -> tuple | None:
        """(state, substate) of the last report, if every reset is answered and it came after the answer; else None.
        Under _reset_cond, so no STOP and no answer falls between the two looks. _handle writes the report without
        this lock, but in the thread that also reads the answer: a report from before it is written before it."""
        with self._reset_cond:
            return self.reported if self._reset_done.is_set() else None

    def _stop_answered(self, n: int, timeout: float = 0.0) -> bool:
        """True once the controller has restarted after the reset of STOP number n (what abort() returned)."""
        with self._reset_cond:
            return self._reset_cond.wait_for(lambda: self._stops_answered >= n, timeout)

    def _abort_now(self, n: int | None = None) -> None:
        # Feed hold first so the head decelerates, then reset clears buffers.
        with self._stop_comes("reset"):       # nothing in between, also not between the hold and the reset
            n = self._stop_number() if n is None else n
            try:
                try:
                    self.realtime(RT_FEED_HOLD)
                finally:
                    held = self._resets_made  # only a reset after the hold may do for this one (_reset_serves)
                time.sleep(0.3)
            finally:                          # a failed hold must not keep the reset back
                self._tl.reset_for = n
                try:
                    if not self._reset_serves(n, held):
                        self.realtime(RT_SOFT_RESET)
                finally:
                    self._tl.reset_for = None
                    with self._reset_cond:
                        self._resets_due.discard(n)

    def _end_job(self):
        job, thread = self._job, self._job_thread
        if job:
            job.aborted = True
        self._job_stop.set()
        return thread

    def abort(self, wait: bool = True) -> int:
        """Stop the job: marked aborted at once (also with wait=False, so a Start right after
        Stop waits for this reset and the reset never lands in the new job)."""
        me = object()
        self._stops_coming[me] = "reset"        # from the click until the reset is written, whoever writes it
        thread = None
        free = False
        try:
            # wait=False comes from a button: a line that hangs in its write must not hold the window. Then the STOP
            # counts without the lock; it is announced, so that line and all others look again before they go
            free = self._stop_lock.acquire(blocking=wait)
            self.stop_count += 1        # at once, not only when the reset goes out from the other thread
            thread = self._end_job()
            n = self._stop_number()
        except BaseException:
            self._stops_coming.pop(me, None)
            raise
        finally:
            if free:
                self._stop_lock.release()

        def reset():
            if not free:                # a job that was being taken over just then
                with self._stop_lock:
                    self._end_job()
            with self._stop_comes("reset", me):
                self._abort_now(n)

        def alone():
            try:
                reset()
            except Exception as e:  # noqa: BLE001 - nobody waits for this thread: say it in the console
                self._emit(parse_line(f"[MSG:STOPP konnte nicht gesendet werden ({e}). "
                                      "Bitte den Not-Aus am Laser drücken.]"))
        if wait:
            reset()
            if thread:
                thread.join(timeout=5)
        else:
            try:
                threading.Thread(target=alone, daemon=True, name="grbl-abort").start()
            except RuntimeError:        # no thread to be had: from here, a STOP never stays undone
                alone()
        return n
