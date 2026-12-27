""
from __future__ import annotations

import time

FRESH = 0.3             # s, a report "Run" older than this proves nothing any more
TICK = 0.05             # s between two looks while a wish waits
NOT_NOW = "Die Leistung lässt sich nur ändern, während der Auftrag läuft."
POWER_BYTES = frozenset(range(0x99, 0x9F))      # reset, +10, -10, +1, -1 and "spindle stop", which switches on again


class PowerWait:
    _power_wish: tuple | None = None        # (percent, when, the job it is meant for)
    _run_at = 0.0                           # when the controller last reported "Run"; 0: it does not run, or was halted

    @property
    def power_waits(self) -> int | None:
        """The percent that waits for the job to run on, None: nothing waits."""
        w = self._power_wish
        return w[0] if w is not None and self._wish_lives(w) else None

    def _wish_lives(self, w: tuple) -> bool:
        job = w[2]
        return job is self._job and self.busy and not getattr(job, "aborted", False)

    def _power_seen(self, st) -> None:
        """A report came."""
        self._run_at = time.monotonic() if st.state == "Run" else 0.0

    def _no_power(self) -> str:
        """Why the power must not be changed now, "" when it may."""
        ok = self.busy and getattr(self, "_halt", None) is None and self.status.state == "Run" \
            and time.monotonic() - self._run_at < FRESH
        return "" if ok else NOT_NOW

    def _wish_power(self, percent: int) -> None:
        if not self.busy:
            raise self._power_error(NOT_NOW)
        self._power_wish = (percent, time.monotonic(), self._job)

    def _wish_due(self) -> tuple | None:
        """The wish, once a report made after it says that the job runs. A wish whose job is over lapses."""
        w = self._power_wish
        if w is None:
            return None
        if not self._wish_lives(w):
            self._wish_done(w)
            return None
        return w if self._run_at > w[1] and not self._no_power() else None

    def _wish_done(self, w: tuple) -> None:
        if self._power_wish is w:           # a newer one stays
            self._power_wish = None
