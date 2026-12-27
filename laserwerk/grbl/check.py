""
from __future__ import annotations

import math
import re
import time

from .firmware import GrblError, refuse_firmware
from .off_watch import NO_MACHINE_POS, PauseCheck, may_burn
from .protocol import Kind, clean_gcode_line, unsafe_char

LIMIT = 5.0         # s for all answers of the controller together
VALID = 30.0        # s a check stays good
FRESH = 0.5         # s since the question the last report answers, at the click
NEAR = 0.02         # mm the head may differ, each axis
POLL = 0.1          # s between two status questions while a check is open

STOPPED = "Gestoppt, oder die Steuerung hat neu gestartet. Es wurde nichts gestartet."
CHANGED = "Während der Prüfung hat sich etwas geändert. Es wurde nichts gestartet. Starte bitte noch einmal."
MOVED = "Der Kopf hat sich während der Prüfung bewegt. Es wurde nichts gestartet. Starte bitte noch einmal."
Z_MOVED = "Der Kopf steht nicht mehr auf der Höhe, für die der Auftrag berechnet wurde. Es wurde nichts gestartet."
NOT_MEASURED = "Der Auftrag senkt den Kopf in Stufen. Miss zuerst die Z-Höhe und starte dann noch einmal."
NO_HEIGHT = "Die gemessene Höhe ist nicht sicher bekannt. Miss die Z-Höhe neu und starte noch einmal."
DRIVES = "Der Kopf fährt noch oder die Steuerung ist nicht bereit. Starte, sobald er steht."
BUSY = "Die Steuerung arbeitet noch. Starte, sobald sie fertig ist."
SILENT = "Die Steuerung hat nicht geantwortet. Drücke STOPP und verbinde neu."
ALARM = "Steuerung ist im Alarm. Mache zuerst eine Homefahrt."
EXPIRED = "Die Prüfung ist abgelaufen. Starte bitte noch einmal."
NO_CONTROLS = "Die Steuerung meldet ihre Regler für Tempo und Leistung nicht. Es wurde nichts gestartet."
CONTROLS = ("Die Steuerung steht auf {feed} % Tempo und {power} % Leistung, eingestellt sind {feed_set} % und "
            "{power_set} %. Es wurde nichts gestartet. Verbinde neu und starte noch einmal.")
OPEN = "Ein Start wird gerade geprüft, nicht gesendet"
USED = "Diese Prüfung ist schon benutzt."
_G_WORD = re.compile(r"G([-+]?(?:\d+\.?\d*|\.\d+))")        # read as numbers, as core/jobcheck.py does


def _off(a: float, b: float) -> bool:
    return not abs(a - b) <= NEAR + 1e-6        # also for a number that is none


class Check:
    def __init__(self, lines, stops: int, made_of=None, z: float | None = None, overrides=None,
                 z_rel: float | None = None):
        """made_of: callable, everything the job was made of (asked again and again, compared by value). z: the height
        the lines were reckoned from. z_rel: the height of the last valid measurement, counts as z as soon as a line
        moves Z by a step (G91): such a step is only right from there (None: not measured, nan: measured, but nobody
        knows where; both refuse the steps). overrides: (feed, power) in percent the controller has to report, None: a
        controller that knows no such report."""
        self.raw, self.stops, self.z, self.overrides = lines, stops, z, overrides
        self.z_rel = z_rel
        self.made_of = made_of
        self.made = made_of() if made_of is not None else None
        self.why = ""                   # why it is void; never taken back
        self.passed = False
        self.lines: list[str] | None = None     # as they go out, once all are looked at
        self.beam_words = ["5"]                 # the last word about the beam is an off?
        self.top = 0.0                          # highest S
        self.steps = None
        self.wait = False                       # the window has something to finish first (extraction): not opened yet
        self.since: float | None = None         # when the answers of the controller began to count
        self.link = None                        # the connection it belongs to
        self.opened = None                      # stamp: the gate is closed for everything else
        self.asked = None                       # its "$$"
        self.written = None                     # stamp after its last byte
        self.settings_ok = False
        self.from_pos = self.pos = None         # where the lines begin, where the head was reported
        self.last = None                        # (number, time of the question) of the last good report
        self.seen_overrides = None

    def void(self, why: str) -> None:
        self.why = self.why or why

    @property
    def ready(self) -> bool:
        """The start is free."""
        return self.passed and not self.why

    @property
    def share(self) -> float:
        """How much of the lines is looked at, 0 ... 1."""
        return self._done / max(1, 2 * len(self.raw)) if self.lines is None else 1.0
    _done = 0


class StartCheck:
    """The part of the driver."""
    _check: Check | None = None
    lines_steps = None          # as lines_guard, but a generator that may pause: callable(lines, status)

    def begin_check(self, lines, made_of=None, z: float | None = None, overrides=None,
                    z_rel: float | None = None) -> Check:
        """In the window thread. Nothing is asked and nothing is closed yet, see check_step()."""
        stops = getattr(self._tl, "stops", None)
        chk = Check(list(lines), self.stop_count if stops is None else stops, made_of, z, overrides, z_rel)
        chk.link = self.reports.gen
        return chk

    def end_check(self, chk: Check) -> None:
        """Closed, cancelled or refused: the normal way is free again."""
        chk.void(EXPIRED)
        if self._check is chk:
            self._check = None

    def _check_on(self) -> Check | None:
        """The check that keeps everything else back. One that nobody looks after any more locks nothing for ever."""
        chk = self._check
        return chk if chk is not None and not chk.why and time.monotonic() - chk.since <= VALID + 1.0 else None

    def _check_keeps(self) -> bool:
        chk = self._check_on()
        return chk is not None and getattr(self._tl, "check", None) is not chk

    # ------------------------------------------------------------ the window, from its timer
    def check_step(self, chk: Check, budget: float = 0.03) -> bool:
        """Goes on with the check for at most `budget` seconds. True: the start is free now. chk.why: it is void."""
        if not chk.why:
            why = self._check_void(chk)
            try:
                if not why and self._look_at_lines(chk, budget):
                    self._answers(chk)
            except GrblError as e:
                why = str(e)
            if why:
                chk.void(why)
        if chk.why:
            self.end_check(chk)
        return chk.ready

    def _check_void(self, chk: Check) -> str:
        """What ends a check at any time. Asks nothing."""
        if self.lost_reason or not self.connected:
            return f"Verbindung verloren: {self.lost_reason or 'getrennt'}"
        if self.stop_count != chk.stops or self._coming() or self.reports.gen != chk.link:
            return STOPPED
        if chk.made_of is not None and chk.made_of() != chk.made:
            return CHANGED
        if self.alarm is not None or self.status.state == "Alarm":
            return ALARM
        if chk.since is not None:
            age = time.monotonic() - chk.since
            if age > VALID:
                return EXPIRED
            if not chk.ready and age > LIMIT:
                return self._too_late(chk)
            if chk.ready and self._controls_wrong(chk):
                return self._controls_wrong(chk)
        return ""

    def _too_late(self, chk: Check) -> str:
        if self._pending:
            return SILENT
        if chk.opened is None:
            return BUSY
        if chk.last is None:
            return SILENT
        return NO_CONTROLS if chk.overrides is not None and chk.seen_overrides is None else SILENT

    def _controls_wrong(self, chk: Check) -> str:
        got = chk.seen_overrides
        if chk.overrides is None or got is None or tuple(got) == tuple(chk.overrides):
            return ""
        return CONTROLS.format(feed=got[0], power=got[1], feed_set=chk.overrides[0], power_set=chk.overrides[1])

    def _look_at_lines(self, chk: Check, budget: float) -> bool:
        """The text of the job, before the controller is asked anything: a long one takes its time, and nothing is
        locked for so long. It reckons from where the head stands now; the check itself then has to find it there."""
        if chk.lines is not None:
            if chk.wait:
                return False
            if chk.since is None:
                chk.since = time.monotonic()
            return True
        if chk.steps is None:
            chk.steps = self._line_steps(chk)
        end = time.monotonic() + budget
        while time.monotonic() < end:
            try:
                next(chk.steps)
            except StopIteration as e:
                chk.lines = e.value
                chk.raw = ()
                return False
            chk._done += 1
        return False

    def _line_steps(self, chk: Check):
        from .driver import _BEAM_WORD, _S_WORD, is_motion_line
        pauses = PauseCheck()
        st = self.status
        if st.state != "Idle" or st.mpos is None or len(st.mpos) < 3:
            raise GrblError(DRIVES)
        chk.from_pos = tuple(float(v) for v in st.mpos[:3])
        out, step, steps_z, burns = [], False, False, False
        for k, raw in enumerate(chk.raw):
            yield
            c = clean_gcode_line(raw)
            if not c:
                continue
            bad = unsafe_char(c)
            if bad is not None:
                raise GrblError(f"Auftragszeile {k + 1} enthält das Steuerzeichen {bad!r} "
                                f"(Echtzeitbefehl für die Steuerung), Auftrag nicht gestartet: {c[:40]!r}")
            refuse_firmware(c)
            up = c.upper().replace(" ", "")
            for g in _G_WORD.findall(up):
                g = round(float(g), 1)          # 90.1 and 91.1 are about arc centres only
                step = g == 91 or step and g != 90
            steps_z = steps_z or step and "Z" in up
            burns = burns or may_burn(c)
            pauses.line(c, is_motion_line(c))
            chk.beam_words = _BEAM_WORD.findall(up) or chk.beam_words
            chk.top = max(chk.top, max((float(v) for v in _S_WORD.findall(c)), default=0.0))
            out.append(c)
        if burns and self._only_wpos:
            raise GrblError(NO_MACHINE_POS)
        if steps_z and chk.z is None:
            if chk.z_rel is None:
                raise GrblError(NOT_MEASURED)
            if math.isnan(chk.z_rel):
                raise GrblError(NO_HEIGHT)
            chk.z = chk.z_rel
        if self.lines_steps is not None:
            yield from self.lines_steps(out, st)
        elif self.lines_guard is not None:
            self.lines_guard(out)
        return out

    def _answers(self, chk: Check) -> None:
        from .driver import laser_settings_problem
        if chk.opened is None:
            self._open_check(chk)
            return
        p = chk.asked
        if chk.written is None:
            return
        if not chk.settings_ok:
            if p is not None:
                if not p.done.is_set():
                    return
                if p.result.kind != Kind.OK:
                    raise GrblError("Einstellungen $30/$32 nicht lesbar, Auftrag nicht gestartet.")
                s = {r.code: r.text for r in p.lines if r.kind == Kind.SETTING}
                self._settings_seen = s or self._settings_seen
                self._require_xy_reference(s)
                s_max = self.s_max_of() if callable(self.s_max_of) and chk.top > 0 else None
                bad = laser_settings_problem(s, s_max, chk.top)
                if bad:
                    raise GrblError(bad)
            chk.settings_ok = True
        if self.last_wco is None or chk.last is None or chk.last[0] <= chk.written[1] \
                or chk.overrides is not None and chk.seen_overrides is None:
            return
        self._require_bed_frame(ask=False)
        wrong = self._controls_wrong(chk)
        if wrong:
            raise GrblError(wrong)
        chk.passed = True

    def _open_check(self, chk: Check) -> None:
        """Closes the gate for all others. Not possible right now (a line is under way): tried again at the next step,
        until the time is over."""
        if not self._stop_lock.acquire(blocking=False):
            return
        try:
            if self._check_on() is not None:
                raise GrblError("Es wird schon ein Start geprüft.")
            if self.busy or self._pending or self.probing or self.homing_active or self._off_open() \
                    or not self._reset_done.is_set():
                return
            chk.opened = self.reports.now()     # first: the reader looks at it
            self._check = chk
        finally:
            self._stop_lock.release()

    # ------------------------------------------------------------ the poll thread
    def _check_asks(self) -> None:
        chk = self._check
        if chk is None or chk.why or chk.written is not None:
            return
        self._tl.check = chk
        try:
            if self.check_settings:
                with self.order(chk.stops):
                    chk.asked = self._queue_line("$$", counted=False)
            chk.written = self.reports.now()
        except GrblError as e:
            chk.void(str(e))
        finally:
            self._tl.check = None

    # ------------------------------------------------------------ the reader
    def _check_seen(self, st) -> None:
        chk = self._check
        if st.mpos is None or len(st.mpos) < 3 or "Ov" in st.broken:
            self._check_blind()                 # whoever asked for it
        if chk is not None and "Ov" in st.broken:
            chk.seen_overrides = None           # what the controls stand at has to be reported anew
        elif chk is not None and st.stamp is None and st.mpos is not None and (
                st.state != "Idle" or any(_off(a, b) for a, b in zip(st.mpos, chk.from_pos))):
            self._check_blind()                 # nobody asked: no proof, but reason enough to look again
        if chk is None or chk.why or st.stamp is None or st.stamp[0] != chk.opened[0] or st.stamp[1] <= chk.opened[1]:
            return
        if st.overrides is not None:
            chk.seen_overrides = st.overrides[0], st.overrides[2]
        if st.state != "Idle":
            chk.void(MOVED if chk.pos is not None else DRIVES)
            return
        if st.mpos is None or len(st.mpos) < 3:
            return
        here = tuple(float(v) for v in st.mpos[:3])
        if chk.z is not None and _off(here[2], chk.z):
            chk.void(Z_MOVED)
        elif any(_off(a, b) for a, b in zip(here, chk.from_pos)):
            chk.void(MOVED)
        chk.pos = here
        if "Ov" in st.broken:
            return
        chk.last = st.stamp[1], st.asked_at

    def _check_blind(self) -> None:
        """A report that does not say where the head is, or cannot be read at all: the ones before count no more."""
        if self._check is not None:
            self._check.last = None
            self._check.passed = False

    # ------------------------------------------------------------ the click
    def _hand_over_problem(self, chk: Check) -> str:
        """Under _stop_lock, with what is known already."""
        if chk.why or self._check is not chk or not chk.ready:
            return chk.why or EXPIRED
        why = self._check_void(chk)
        if why:
            return why
        if self.busy or self._off_open() or not self._reset_done.is_set():
            return BUSY
        if self.start_guard is not None:
            try:
                self.start_guard()
            except GrblError as e:
                return str(e)
        return ""

    def beam_may_begin(self) -> bool:
        """Asked at the write point of a dot or of Fire, after its check: no alarm since, and a fresh report that the head
        stands. A job has _last_look() for that."""
        with self._cond:
            st = self.status
            return (self.alarm is None and st.state == "Idle" and st.mpos is not None and st.asked_at is not None
                    and time.monotonic() - st.asked_at <= FRESH)

    def _last_look(self, chk: Check) -> None:
        """Under _cond, in one go with the reservation: all that the reader changes. A report is either seen here or
        comes after the start. Raises."""
        if chk.why or not chk.ready:
            raise GrblError(chk.why or EXPIRED)
        if self._pending:
            raise GrblError(BUSY)
        if self.status.state != "Idle":
            raise GrblError(MOVED)
        if chk.last is None or time.monotonic() - chk.last[1] > FRESH:
            raise GrblError("Die Steuerung antwortet gerade nicht. Es wurde nichts gestartet. Starte bitte noch einmal.")
        if self._controls_wrong(chk):
            raise GrblError(self._controls_wrong(chk))
        self._require_bed_frame(ask=False)

    def _start_checked(self, chk: Check, on_progress, stop_on_error: bool, synchronous: bool):
        if not self._stop_lock.acquire(blocking=False):
            why = BUSY                          # somebody writes: a STOP, or the line hangs
        else:
            try:
                why = self._hand_over_problem(chk)
                if not why:
                    try:
                        job = self._reserve(chk.lines, chk.beam_words[-1] == "5", chk.stops,
                                            lambda: self._last_look(chk))
                    except GrblError as e:      # in this very moment
                        why = str(e)
                if not why:
                    self._check = None          # busy from here on, that keeps the others back
                    chk.void(USED)
            finally:
                self._stop_lock.release()
        if why:
            chk.void(why)
            self.end_check(chk)
            raise GrblError(why)
        return self._run_job(job, chk.lines, on_progress, stop_on_error, synchronous)
