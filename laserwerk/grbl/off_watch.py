""
from __future__ import annotations

import re
import threading
import time

from .firmware import GrblError
from .protocol import parse_line

OFF_WAIT = 3.0          # seconds a possible beam may stand; also the time of a laser-off after a STOP
PAUSE_MAX = 2.0         # the longest pause of a job with a possible beam
PAUSE_TOO_LONG = ("Im Auftrag ist eine Pause von mehr als 2 Sekunden, während der Laser an sein kann. So startet er nicht. "
                  "Bitte die Pause kürzen.")
WRITE_WAIT = 1.0        # ... and so long the reset may take to get out before the user is told
BEAM_DOUBT = "Der Laser kann noch an sein. Not-Aus drücken und gedrückt lassen."
NO_MACHINE_POS = ("Die Steuerung meldet nur die Werkstückposition ($10). So kann AxolBeam nicht überwachen, ob der Kopf mit "
                  "Strahl stehen bleibt. Der Laser bleibt aus.")
RESET_OPEN = ("Der letzte Reset ist noch nicht bestätigt. So lange fährt und startet nichts. Bleibt das so, bitte neu "
              "verbinden.")
STANDS = "Der Kopf stand, und der Laser war vielleicht an. Reset angefordert, noch nicht bestätigt."
STOOD = "Der Reset ist bestätigt, der Laser ist aus. Bitte eine Homefahrt machen."

_ON = re.compile(r"M\+?0*[34](?![0-9])")
_S = re.compile(r"S\+?([0-9]*\.?[0-9]+)")
_OFF = re.compile(r"((M0*[59]|S0+(\.0*)?))+")
_DWELL = re.compile(r"G\+?0*4(?![0-9.]).*?P\+?([0-9]*\.?[0-9]+)")


def _words(text: str) -> str:
    return text.upper().replace(" ", "")


def may_burn(text: str) -> bool:
    """M3, M4 or an S above 0. Not a word of a $ line."""
    u = _words(text)
    return not u.startswith("$") and (_ON.search(u) is not None or any(float(v) > 0 for v in _S.findall(u)))


def is_plain_off(text: str) -> bool:
    """M5 and at most M9 and S0 beside it."""
    u = _words(text)
    return _OFF.fullmatch(u) is not None and re.search(r"M0*5", u) is not None


class PauseCheck:
    """The lines of a job before it starts, one after the other: a pause with a possible beam has to be over before the
    watch is due. Several without a move between them count as one."""
    def __init__(self):
        self.lit, self.stands = False, 0.0

    def line(self, text: str, moves: bool) -> None:
        if may_burn(text):
            self.lit = True
        elif is_plain_off(text):
            self.lit, self.stands = False, 0.0
        if moves:
            self.stands = 0.0
        m = _DWELL.search(_words(text))
        if m and self.lit:
            self.stands += float(m[1])
            if self.stands > PAUSE_MAX + 1e-6:
                raise GrblError(PAUSE_TOO_LONG)


class _Beam:
    def __init__(self, stamp, stops: int, resets: tuple):
        self.moved = time.monotonic()                   # the beginning, later the last proved move
        self.stamp, self.stops = stamp, stops           # only reports asked for after this one, and the STOPs so far
        self.resets = resets                            # ... and the resets
        self.fixed: float | None = None                 # a STOP came: no move prolongs it any more
        self.last: tuple | None = None                  # (number of the question, machine position)
        self.told = False                               # the user was told that it may still be on
        self.lines = 0                                  # with a beam; 0: only a laser-off that waits


class OffWatch:
    """Part of the driver. _beam_lock is held for a few steps only and nothing else is taken inside, so the reader
    thread may take it, and the watch never waits for the way out."""
    _beam: _Beam | None = None
    _beam_thread = False            # the watch is at work
    _only_wpos = False              # the last report had a work position, but no machine position
    _resets_made = 0                # every reset that was written, and how many of them the watch gave
    _beam_resets = 0
    _watch_no = 0                   # the number of its last one, counted like a STOP

    # ------------------------------------------------------------ the lines
    def _beam_begins(self, line=None, own: bool = False) -> None:
        """Right before the write of `line`, which stands among the waiting ones already; without a line: a laser-off
        is about to wait. own: a dot or Fire. Raises when nothing could watch the beam: then the line stays here."""
        if own:
            return
        on = line is not None and may_burn(line.text)
        if on and self._only_wpos:
            raise GrblError(NO_MACHINE_POS)
        with self._beam_lock:
            b = self._beam
            if b is None:
                if line is not None and not on:
                    return
                b = _Beam(self.reports.now(), self.stop_count, self._resets_so_far())
            b.lines += on
            self._beam = b
            if self._beam_thread:
                return
            self._beam_thread = True
        try:
            threading.Thread(target=self._beam_watch, daemon=True, name="grbl-off-watch").start()
        except RuntimeError as e:
            with self._beam_lock:
                self._beam_thread = False
                b.lines -= on
                if not b.lines:
                    self._beam = None
            if on:                              # an off goes out all the same
                raise GrblError("Die Überwachung des Strahls startet nicht. Der Laser bleibt aus.") from e

    def _beam_unsent(self, line) -> None:
        """This line never went out. What began before it goes on."""
        with self._beam_lock:
            b = self._beam
            if b is not None and may_burn(line.text):
                b.lines -= 1
                if b.lines <= 0:
                    self._beam = None

    def _beam_answered(self, line, ok: bool) -> None:
        """The controller answers in order: with the ok to an off all lines before it are done, and what was written
        after it still waits (under _cond). Once a reset is written, an ok proves nothing: GRBL also answers the line
        that the reset breaks off, before it starts anew."""
        if ok and not self._resets_sent and is_plain_off(line.text) and not any(may_burn(p.text) for p in self._pending if p is not line):
            self._beam_is_off()

    def _beam_is_off(self) -> None:
        """By the ok to the off, or by a confirmed restart."""
        with self._beam_lock:
            self._beam = None

    def _beam_possible(self) -> bool:
        """A line with a beam went out, and no off after it is confirmed."""
        b = self._beam
        return b is not None and b.lines > 0

    def _beam_doubt(self) -> bool:
        ""
        b = self._beam
        return b is not None and (b.told or b.lines > 0 and (not self._reset_done.is_set() or "reset" in self._coming()))

    def _beam_waits_over(self) -> None:
        """The laser-off ended without an ok and without a reset: refused in an alarm, or there is no link. Without a
        line with a beam before it there is nothing to watch."""
        with self._beam_lock:
            if self._beam is not None and not self._beam.lines:
                self._beam = None

    # ------------------------------------------------------------ the reports
    def _beam_seen(self, st, machine) -> None:
        """A report, with the position of the machine itself. A gap in the numbers: one was lost or not readable."""
        self._only_wpos = machine is None and st.wpos is not None
        at = st.stamp
        if at is None:
            return                              # nobody asked for it
        with self._beam_lock:
            b = self._beam
            if b is None:
                return
            if at[0] != b.stamp[0]:             # another connection or a restart: begins anew
                b.stamp, b.last = at, None
                return
            if at[1] <= b.stamp[1]:
                return
            was, b.last = b.last, (at[1], tuple(machine)) if machine is not None else None
            if was is None or b.last is None or at[1] != was[0] + 1 or was[1] == b.last[1]:
                return
            b.moved = max(b.moved, st.asked_at or b.moved)

    # ------------------------------------------------------------ the watch
    def _beam_end(self, b: _Beam) -> float:
        """Until when it may stand. A dwell prolongs nothing (PauseCheck)."""
        if b.fixed is None and self.stop_count != b.stops:
            b.fixed = time.monotonic()
        return (b.moved if b.fixed is None else b.fixed) + OFF_WAIT

    def _beam_watch(self) -> None:
        while True:
            with self._beam_lock:
                b = self._beam
                if b is None:
                    self._beam_thread = False
                    return
                late = time.monotonic() > self._beam_end(b)
            if late:
                self._beam_reset(b)
            else:
                time.sleep(0.05)

    def _beam_reset(self, b: _Beam) -> None:
        """It is due. The way out may hang behind a lock or the port, so that goes in a thread of its own and this one
        only looks: not written in WRITE_WAIT, or written and not answered, is told. Returns when the beam is off, or
        told and without a link."""
        out, failed = threading.Event(), []

        def reset():
            try:
                self._reset_for_beam(b)
            except Exception as e:  # noqa: BLE001 - the link is gone or hangs
                failed.append(e)
            out.set()
        told = written = False
        until = time.monotonic() + WRITE_WAIT
        try:
            threading.Thread(target=reset, daemon=True, name="grbl-off-reset").start()
        except RuntimeError:                    # no thread to be had: told first, then from here
            self._beam_told()
            told = True
            reset()
        while self._beam is b:
            if out.is_set() and not self._resets_due and not written:
                written = True
                until = time.monotonic() + (0.0 if failed else self._RESET_WARN)
            if not told and time.monotonic() >= until:
                self._beam_told(f" (Reset nicht gesendet: {failed[0]})" if failed else "")
                told = True
            if told and out.is_set() and not self.connected:
                with self._beam_lock:           # nobody will answer any more
                    if self._beam is b:
                        self._beam = None
                return
            time.sleep(0.05)
        out.wait(WRITE_WAIT)
        if self._reset_done.is_set() and self.connected and not failed:
            self._emit(parse_line(f"[MSG:{STOOD}]"))        # only now: the restart answered it

    def _resets_so_far(self) -> tuple:
        return self._stop_no, self._resets_made

    def _reset_unless_under_way(self, since: tuple) -> bool:
        """The one reset for a beam that is not off. When one has been given since (a STOP, the watch) and is not
        answered yet, no second one: two can end in one restart, and one of them would stay unanswered."""
        with self._reset_cond:
            if self._resets_so_far() != since and (self._resets_due or self._resets_sent or self._reset_done.is_set()):
                return False                    # answered already: the beam is off
            n = self._watch_no = self._stop_number()
        self._abort_now(n)
        return True

    def _reset_for_beam(self, b: _Beam) -> None:
        """Job and macro are revoked with it."""
        job = self._job if self.busy else None
        if job is not None and not job.aborted:
            job.errors.append((job.lines_sent, STANDS, None))
        self._end_job()
        self._beam_resets += 1
        self._reset_unless_under_way(b.resets)
        self._emit(parse_line(f"[MSG:{STANDS}]"))   # after it: nobody who listens may keep the reset back

    def _beam_told(self, why: str = "") -> None:
        with self._beam_lock:
            if self._beam is not None:
                self._beam.told = True
        self._emit(parse_line(f"[MSG:{BEAM_DOUBT}{why}]"))
