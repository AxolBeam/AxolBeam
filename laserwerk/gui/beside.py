""
from __future__ import annotations

import contextlib
import threading

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, Qt, QThread, Signal

from ..grbl.driver import GrblError
from .texts import t


class _Done(QObject):
    sig = Signal()


def asking(d) -> bool:
    return getattr(d, "_beside", False) is True


def _in_window_thread() -> bool:
    app = QCoreApplication.instance()
    return app is not None and QThread.currentThread() is app.thread()


def _apart(fn, around=contextlib.nullcontext) -> dict:
    """fn() in its own thread while the window lives on: {"res": ...} or {"err": ...}, {} when the program closes."""
    got: dict = {}
    loop, done = QEventLoop(), _Done()
    done.sig.connect(loop.quit, Qt.QueuedConnection)

    def run():
        try:
            with around():
                got["res"] = fn()
        except BaseException as e:  # noqa: BLE001 - handed to the caller
            got["err"] = e
        with contextlib.suppress(RuntimeError):     # the program ended meanwhile
            done.sig.emit()

    threading.Thread(target=run, daemon=True, name="beside").start()
    loop.exec()
    return got


def reckon(fn):
    """The caller sees to it that nothing starts it a second time meanwhile, and that its window is still there."""
    got = _apart(fn) if _in_window_thread() else {"res": fn()}
    if "err" in got:
        raise got["err"]
    if "res" not in got:                            # the program is closing: nobody waits for the answer
        raise ValueError(t("beside.running"))
    return got["res"]


def beside(d, fn):
    if not _in_window_thread():
        return fn()
    if asking(d):
        raise GrblError(t("beside.running"))
    stops = getattr(d, "stop_count", 0)             # of this moment, not of the moment the thread gets to run
    d._beside = True
    try:
        got = _apart(fn, lambda: d.order(stops) if hasattr(d, "order") else contextlib.nullcontext())
    finally:
        d._beside = False
    if "err" in got:
        raise got["err"]
    if "res" not in got:                            # the program is closing: nobody waits for the answer
        raise GrblError(t("beside.running"))
    return got["res"]
