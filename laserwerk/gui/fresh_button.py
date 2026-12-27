""
from __future__ import annotations

import time
import weakref

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QApplication, QPushButton

TICK = 0.05             # s, how often the window shows that it is alive while the button waits
LATE = 0.25             # s, a sign of life later than this: the window hung, that time does not count


_window = None          # weak: the main window, whose STOPs count for every button


def count_stops_of(win) -> None:
    global _window
    _window = weakref.ref(win)


def stops() -> tuple | None:
    """Every STOP so far: of the main window and of the driver, that sees those of every other window too."""
    win = _window() if _window is not None else None
    d = getattr(getattr(win, "bridge", None), "drv", None)
    return None if win is None else (getattr(win, "_stop_n", 0), id(d), getattr(d, "stop_count", 0))


def unless_stopped(button, act) -> None:
    """For the keys of the main window, that are pressed again at once and mean the same all the time: a STOP while one is
    held (Ctrl+Pause) takes the press back, letting go drives nowhere."""
    held = [stops()]
    button.pressed.connect(lambda: held.__setitem__(0, stops()))
    button.clicked.connect(lambda *_a: act() if held[0] == stops() else None)


class FreshButton(QPushButton):
    """A click counts when the button meant the same at the press and at the release, and nothing changed in between.

    task: what a click does now, any value that names it ("home", "check"), never the words on the button. Set it
    whenever that changes. A press that is held loses its effect with a new task, when the button goes grey or
    disappears, when it loses the focus, and when the mouse is drawn off it: coming back does not press it again.
    A STOP while it is held (Ctrl+Pause) takes the press back too: letting go starts nothing after it.

    After every change (new task, free again, shown) the button takes no press for the time of a double click, or
    for "rest" seconds if that is longer. Only time counts in which the window answered: a click made while it hung
    is handed over late, but still before that time is up. The clock of the events is not used, Qt does not say on
    every system whether it is the time of the click or of its delivery.

    Mouse and keyboard are kept apart: only the left button and the space bar press it, and only the one that went
    down lets go. Enter does nothing, and does not go on to the default button of the window either.
    For the program: never call click() or animateClick() on such a button and give it no shortcut, they know nothing
    of all this (tests/test_fresh_button.py looks for it). Connect to clicked, not to pressed.
    STOP and "off" are no such buttons: they must work at once, whatever happens."""

    def __init__(self, text: str = "", rest: float = 0.0, parent=None, task=None):
        super().__init__(text, parent)
        self.setAutoDefault(False)
        self.rest = rest
        self._task = task
        self._held = None                       # "mouse" or "key": what pressed it and still counts
        self._stops = None                      # stops() at the press
        self._alive, self._seen = 0.0, time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(int(TICK * 1000))
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    @staticmethod
    def double_s() -> float:
        """Long enough for the second click of a double click, however slow Windows is told to expect it."""
        return max(0.5, QApplication.doubleClickInterval() / 1000.0 + 0.1)

    @property
    def task(self):
        return self._task

    @task.setter
    def task(self, task) -> None:
        if task != self._task:
            self._task = task
            self._changed()

    # ------------------------------------------------------------ the wait
    def _changed(self) -> None:
        self._drop()
        self._alive, self._seen = 0.0, time.monotonic()
        if self.isVisible():
            self._timer.start()

    def _tick(self) -> None:
        now = time.monotonic()
        if now - self._seen <= LATE:
            self._alive += now - self._seen
        self._seen = now
        if self._fresh():
            self._timer.stop()

    def _fresh(self) -> bool:
        return self._alive >= max(self.rest, self.double_s())

    def _drop(self) -> None:
        self._held = None
        self.setDown(False)                     # Qt clicks only a button that is down at the release

    def _take(self, by: str) -> bool:
        """A press begins. While the other one is held neither counts."""
        if self._held is not None or not self._fresh():
            self._drop()
            return False
        self._held, self._stops = by, stops()
        return True

    def _stopped(self) -> bool:
        """At the release: a STOP came since the press."""
        if self._stops == stops():
            return False
        self._changed()
        return True

    # ------------------------------------------------------------ what Qt tells
    def event(self, e):
        if e.type() == QEvent.Shortcut:         # a letter underlined in the words
            e.accept()
            return True
        return super().event(e)

    def changeEvent(self, e):  # noqa: N802
        if e.type() == QEvent.EnabledChange:
            self._changed()
        super().changeEvent(e)

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self._changed()

    def hideEvent(self, e):  # noqa: N802
        self._drop()
        self._timer.stop()
        super().hideEvent(e)

    def focusOutEvent(self, e):  # noqa: N802
        self._drop()
        super().focusOutEvent(e)

    def mousePressEvent(self, e):  # noqa: N802
        e.accept()
        if e.button() == Qt.LeftButton and self._take("mouse"):
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):  # noqa: N802
        e.accept()
        if self._held == "mouse":
            if self.hitButton(e.position().toPoint()):
                super().mouseMoveEvent(e)
            else:
                self._drop()                    # Qt would press it again on the way back

    def mouseReleaseEvent(self, e):  # noqa: N802
        e.accept()
        if e.button() == Qt.LeftButton and self._held == "mouse" and not self._stopped():
            self._held = None
            super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        e.accept()                              # Qt would take it for a press
        self._drop()

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            e.accept()
        elif e.key() in (Qt.Key_Space, Qt.Key_Select):
            e.accept()
            if not e.isAutoRepeat() and self._take("key"):
                super().keyPressEvent(e)
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key_Space, Qt.Key_Select):
            e.accept()
            if not e.isAutoRepeat() and self._held == "key" and not self._stopped():
                self._held = None
                super().keyReleaseEvent(e)
        else:
            super().keyReleaseEvent(e)
