""
from __future__ import annotations

import threading
import time
import uuid


class Reports:
    def __init__(self):
        self._lock = threading.Lock()       # innermost
        self._new_generation()
        self.asked = 0
        self._open: float | None = None     # since when a question is unanswered
        self.answered: float | None = None  # when the question of the last report went out
        self._restart: float | None = None  # ... and since when a restart may have swallowed it

    def _new_generation(self) -> None:
        self.gen = uuid.uuid4().hex[:12]    # also tells the PC that the service on the Pi has another driver now

    def ask(self) -> bool:
        """Before a "?" is written. False: one is still unanswered, this one stays here."""
        with self._lock:
            if self._open is not None:
                return False
            self.asked += 1
            self._open = time.monotonic()
            return True

    def now(self) -> tuple:
        """The stamp for a byte that has just been written: later questions have a higher number."""
        with self._lock:
            return self.gen, self.asked

    def came(self) -> tuple | None:
        """The stamp of the report that has just come in."""
        with self._lock:
            self.answered = self._open
            if self._open is None:
                return None
            self._open = self._restart = None
            return self.gen, self.asked

    def restarted(self) -> None:
        """A welcome line."""
        with self._lock:
            self._new_generation()
            if self._open is not None:
                self._restart = time.monotonic()

    def new_link(self) -> None:
        """Nothing of the old connection arrives any more."""
        with self._lock:
            self._new_generation()
            self._open = self._restart = None

    def swallowed(self) -> float:
        """Seconds since a restart with an open question that is still unanswered, else 0. Only a new link helps."""
        with self._lock:
            return 0.0 if self._restart is None else time.monotonic() - self._restart

    def silent(self) -> float:
        """Seconds since the open question, 0 when there is none."""
        with self._lock:
            return 0.0 if self._open is None else time.monotonic() - self._open


class After:
    """A note that `need` points of reports in a row take away, all made after written(stamp). points(status) -> int,
    0 begins anew. Open for certain as long as nothing is written yet."""

    def __init__(self, points, need: int):
        self.points, self.need, self.got = points, need, 0
        self.at: tuple | None = None

    def written(self, at) -> None:
        self.at, self.got = at, 0

    def seen(self, st) -> bool:
        """A report. True: the proof is there. Each one counts once (over the Pi the same report comes twice)."""
        at, was = getattr(st, "stamp", None), self.at
        if was is None or at is None:
            return False
        if at[0] != was[0]:
            self.written(at)            # the controller or the service began anew: that alone proves nothing
            return False
        if at[1] <= was[1]:
            return False
        self.at = at
        p = self.points(st)
        self.got = self.got + p if p else 0
        return self.got >= self.need


def stands(st) -> int:
    """One point: GRBL answers a move with ok when it is planned, and can report "Idle" once more before it starts."""
    return int(st.state in ("Idle", "Alarm", "Check", "Sleep"))


def halted(st) -> int:
    """Hold:0 and the closed door stand for sure, Hold:1 still slows down; else nothing ran that could be held."""
    return 2 if st.state in ("Hold", "Door") and not st.substate else stands(st)
