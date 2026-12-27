"""Running record for error reports: what was clicked, which windows and messages came up, what the
assistants did and what the controller answered. Everything goes to the logger "laserwerk" (the rolling
history of core/diagnose.py, logs/verlauf.log) and stays on this computer. Never recorded: what is typed
into fields (names, WLAN data, keys), camera pictures, drawings."""
from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractButton, QDialog, QMessageBox

_log = logging.getLogger("laserwerk")
_state = {"filter": None}


def event(source: str, text) -> None:
    """One line: [source] text (one line, at most 400 characters). Never raises."""
    try:
        _log.info("[%s] %s", source, " ".join(str(text).split())[:400])
    except Exception:  # noqa: BLE001
        pass


class TraceList(list):
    """The log list of an assistant: every entry also goes to the running record."""

    def __init__(self, source: str):
        super().__init__()
        self.source = source

    def append(self, text) -> None:
        super().append(text)
        event(self.source, text)


def _window_title(w) -> str:
    try:
        return w.window().windowTitle()
    except Exception:  # noqa: BLE001
        return ""


def private(obj) -> bool:
    """Inside the Pi / WLAN set-up nothing is named (network names and addresses stay out of the record)."""
    try:
        w = obj
        while w is not None:
            n = type(w).__name__.lower()
            if n.startswith("pi") or "wifi" in n or "wlan" in n or w.property("trace_private"):
                return True
            w = w.parent()
    except Exception:  # noqa: BLE001
        pass
    return False


class _Filter(QObject):
    def eventFilter(self, obj, ev):  # noqa: N802
        try:
            ty = ev.type()
            if ty == QEvent.MouseButtonRelease and isinstance(obj, QAbstractButton):
                if obj.isEnabled() and obj.rect().contains(ev.position().toPoint()):
                    name = obj.text() or obj.toolTip() or obj.objectName() or type(obj).__name__
                    event("Klick", f"„{'(WLAN-Einrichtung)' if private(obj) else name}“ in „{_window_title(obj)}“")
            elif ty == QEvent.Show and isinstance(obj, QDialog) and obj.isWindow():
                text = f"„{obj.windowTitle()}“"
                if isinstance(obj, QMessageBox) and not private(obj):
                    text += f": {obj.text()} {obj.informativeText()}"
                event("Fenster auf", text)
            elif ty == QEvent.Hide and isinstance(obj, QDialog) and obj.isWindow():
                event("Fenster zu", f"„{obj.windowTitle()}“")
        except Exception:  # noqa: BLE001
            pass
        return False


def install(app) -> None:
    """Record clicks on buttons and the windows that open (once per application)."""
    if _state["filter"] is None and app is not None:
        _state["filter"] = _Filter(app)
        app.installEventFilter(_state["filter"])


class _SentList(list):
    def __init__(self, old, driver):
        super().__init__(old)
        self._driver = driver

    def append(self, line) -> None:
        super().append(line)
        if not getattr(self._driver, "busy", False):     # a running job would flood the record
            event("an Steuerung", line)


def attach_driver(driver) -> None:
    """Record what goes to the controller and what it answers (status reports only when the state or the
    switches change; nothing while a job runs). Safe to call again and again."""
    if driver is None or getattr(driver, "_trace_on", False):
        return
    try:
        driver._trace_on = True
        last = {"state": None, "pins": None}

        def heard(r) -> None:
            if getattr(driver, "busy", False):
                return
            st = getattr(r, "status", None)
            if st is not None:
                now = (str(getattr(st, "state", "")), str(getattr(st, "pins", "") or ""))
                if now != (last["state"], last["pins"]):
                    last["state"], last["pins"] = now
                    event("von Steuerung", f"Status {now[0]}" + (f", Schalter {now[1]}" if now[1] else "")
                          + f", Position {getattr(st, 'mpos', '')}")
                return
            event("von Steuerung", getattr(r, "raw", r))
        driver.on(heard)
        if isinstance(getattr(driver, "sent_log", None), list):
            driver.sent_log = _SentList(driver.sent_log, driver)
    except Exception:  # noqa: BLE001
        pass
