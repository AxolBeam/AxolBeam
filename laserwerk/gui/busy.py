""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QPushButton, QVBoxLayout

from .texts import t

SHOW_AFTER = 1.0                            # seconds


class Cancelled(Exception):
    """Raised in the calculation at its next step after "Abbrechen"."""


class Task:
    """What the calculation says about itself. Written in its thread, read by the window."""

    def __init__(self, key: str):
        self.text, self.seconds, self.since = t(key), 0.0, time.monotonic()
        self.stopped = False
        self.over = False
        self.result = self.error = None
        self.cancel = lambda: None          # run_long: the loop of the window

    def step(self, key: str | None, seconds: float = 0.0, **values) -> None:
        """The next piece of work takes at most so many seconds; 0: nobody knows."""
        if self.stopped:
            raise Cancelled
        if key:
            self.text = t(key, **values)
        self.seconds, self.since = seconds, time.monotonic()

    def share(self) -> float | None:
        return min(1.0, (time.monotonic() - self.since) / self.seconds) if self.seconds > 0 else None


class BusyPanel(QFrame):
    def __init__(self, view, task: Task, cancel):
        super().__init__(view)
        self.task, self.view = task, view
        self.setObjectName("busy")
        self.setProperty("no_i18n", True)
        self.setStyleSheet("QFrame#busy { background: #101b2e; border: 1px solid rgba(79,209,255,140); }")
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(10)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setStyleSheet("QLabel { font-size: 14px; font-weight: 600; }")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.b_cancel = QPushButton(t("common.cancel"))
        from .number_field import at_once
        at_once(self.b_cancel).clicked.connect(cancel)
        for w in (self.label, self.b_cancel):
            w.setProperty("no_i18n", True)
        v.addWidget(self.label)
        v.addWidget(self.bar)
        v.addWidget(self.b_cancel, 0, Qt.AlignRight)
        self.setFixedWidth(320)
        view.installEventFilter(self)
        self.sync()

    def sync(self) -> None:
        share = self.task.share()
        self.bar.setRange(0, 0 if share is None else 100)
        if share is not None:
            self.bar.setValue(round(100 * share))
        if self.label.text() != self.task.text:
            self.label.setText(self.task.text)
            self.place()

    def place(self) -> None:
        self.adjustSize()
        self.move(max(0, (self.view.width() - self.width()) // 2), max(0, (self.view.height() - self.height()) // 3))

    def eventFilter(self, _obj, ev):
        if ev.type() == QEvent.Resize:
            self.place()
        return False


def running(win) -> bool:
    return getattr(win, "_busy_task", None) is not None


def cancel_running(win) -> None:
    """The window closes: first of all, before the connection goes and while everything is still there."""
    if running(win):
        win._busy_task.cancel()


def run_long(win, key: str, fn):
    """The result of fn(task), or None after "Abbrechen" and when the program is closed. One at a time (running)."""
    task = win._busy_task = Task(key)

    def work():
        try:
            task.result = fn(task)
        except Cancelled:
            pass
        except BaseException as e:  # noqa: BLE001 - handed to the caller
            task.error = e
        task.over = True

    seen = win.isVisible()
    loop, panel, began = QEventLoop(), None, time.monotonic()

    def cancel():
        task.stopped = True                 # the thread ends at its next step, nobody waits for it
        loop.quit()
    task.cancel = cancel

    def look():
        nonlocal panel
        if task.over:
            loop.quit()
        elif seen and not win.isVisible():  # the program is closed
            cancel()
        elif panel is not None:
            panel.sync()
        elif time.monotonic() - began >= SHOW_AFTER:
            panel = BusyPanel(win.canvas, task, cancel)
            panel.show()
            panel.raise_()
    timer = QTimer()
    timer.setInterval(40)
    timer.timeout.connect(look)
    timer.start()
    try:
        threading.Thread(target=work, daemon=True, name="long").start()     # may fail: the lock goes in any case
        loop.exec()
    finally:
        timer.stop()
        done, task.stopped = task.over and not task.stopped, True
        from shiboken6 import isValid
        if panel is not None and isValid(panel):
            panel.hide()
            panel.deleteLater()
        win._busy_task = None
    if not done:
        return None
    if task.error is not None:
        raise task.error
    return task.result


__all__ = ["BusyPanel", "Cancelled", "Task", "cancel_running", "run_long", "running"]
