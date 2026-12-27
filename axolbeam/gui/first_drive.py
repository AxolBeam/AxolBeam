""
from __future__ import annotations

import time

from PySide6.QtWidgets import QApplication, QPushButton

from .texts import t


class NotNow(RuntimeError):
    """The head does not drive; the text says why."""


def has_stop(window) -> bool:
    """A window that shuts all others needs its own STOP in reach."""
    return own_stop(window) is not None


def own_stop(window) -> QPushButton | None:
    """Its own STOP, not the one of a window that was opened from it (Qt counts those among its children)."""
    return next((b for b in window.findChildren(QPushButton) if b.window() is window and b.isVisible() and b.isEnabled()
                 and b.text() == t("pad.stop") and b.objectName() != "strip_stop"), None)


class Consent:
    WAIT = 2.0          # s for all answers together: later nobody remembers what the click was for

    def __init__(self, host, window=None):
        """window: the assistant (or a part of it) that asks for the drive itself. It may be open and shut the others,
        if it has a STOP. Never guessed from what happens to be open; None = the main window asks."""
        self.host = host
        self.win = getattr(host, "win", None) or host
        self.d = self._driver()
        self.at = self._counted()
        self.window = window

    def _driver(self):
        w = self.win
        if hasattr(w, "drv_now"):
            return w.drv_now()
        return w.driver() if hasattr(w, "driver") else None

    def _counted(self) -> tuple:
        """Every STOP, every new link (also of the Pi, which keeps its driver) and every drive counts one up."""
        d = self.d
        return tuple(getattr(d, k, None) for k in ("stop_count", "reconnects", "instance", "drive_count"))

    @property
    def stops(self) -> int:
        return self.at[0] or 0

    def holds(self) -> bool:
        return self._driver() is self.d and self._counted() == self.at

    def homed(self) -> None:
        """Laserwerk's own homing run belongs to this consent: one drive, but no STOP and no other link."""
        if self.at[3] is not None:
            self.at = (*self.at[:3], self.at[3] + 1)

    def _window(self, job) -> str:
        """In the window thread: may the head drive as far as the window knows?"""
        modal = QApplication.activeModalWidget()
        mine = self.window is not None and modal is self.window.window()
        if modal is not None and not (mine and has_stop(modal)):
            return t("camera.drive.window")
        d = self.d
        from .camera_panel import _Runner
        if d.busy or any(o[0] is d for o in list(getattr(self.win, "_bg_orders", ()))) \
                or any(j is not job and j["drv"] is d and j["moving"] for r in list(_Runner.ALL) for j in list(r.jobs)):
            return t("camera.scan.busy")
        return ""

    def _stands(self) -> None:
        if self.d.query_status(0.5).state != "Idle":
            raise NotNow(t("camera.scan.busy"))

    def check(self, job) -> None:
        end = time.monotonic() + self.WAIT
        if not self.holds():
            raise NotNow(t("camera.drive.changed"))
        try:
            self._stands()
            # a report can be an old one. The answer to this line cannot: GRBL refuses it during a jog and says ok
            # only when all moves before it have ended (as in wait_idle)
            self.d.command("G4 P0", timeout=self.WAIT)
            self._stands()
            from .head_pad import position_problem
            unsure = position_problem(self.d)       # homed, or the corner confirmed on a laser without home switches
        except NotNow:
            raise
        except Exception as e:  # noqa: BLE001 - refused or no answer: nobody knows
            raise NotNow(t("camera.scan.busy")) from e
        if unsure:
            raise NotNow(unsure)
        why = job["runner"].in_window(lambda: self._window(job), max(0.0, end - time.monotonic()))
        if why is None or time.monotonic() > end:
            raise NotNow(t("camera.scan.busy"))
        if why:
            raise NotNow(why)
        if not self.holds():                    # last: whatever came during the questions
            raise NotNow(t("camera.drive.changed"))
