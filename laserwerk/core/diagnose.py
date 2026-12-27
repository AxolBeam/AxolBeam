""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
import time
import traceback

HISTORY = "verlauf.log"         # what the program said and did (rolling, 2 x 1 MB)
ERRORS = "fehler.log"           # unhandled errors with their traceback (2 x 1 MB as well)
MAX_BYTES = 1_000_000
SENDERS: list = []              # prepared, empty: nothing is sent anywhere
_state = {"dir": None, "handler": None}


def log_dir(config_dir: str) -> str:
    d = os.path.join(config_dir, "logs")
    os.makedirs(d, exist_ok=True)
    return d


def tail(path: str, lines: int) -> str:
    """The last lines of a log, also when it was just begun anew: then the rest comes from the file before it."""
    out: list[str] = []
    for p in (path, path + ".1"):
        if len(out) >= lines:
            break
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                out = f.read().splitlines()[-(lines - len(out)):] + out
        except OSError:
            continue
    return "\n".join(out)


def keep_picture(name: str, png: bytes) -> str:
    """Keep one picture beside the logs (the last one only, the older one is replaced) for looking at a failed
    measurement on this computer. It is never put into an error report, see LEFT_OUT_DE. Returns the path or ""."""
    if _state["dir"] is None:
        return ""
    path = os.path.join(_state["dir"], name)
    try:
        with open(path, "wb") as f:
            f.write(png)
    except OSError:
        return ""
    return path


def _keep_end(path: str, size: int) -> None:
    """Shorten a log that cannot be changed for a new one: its last lines stay, an error report needs them."""
    with open(path, "rb") as f:
        f.seek(-min(size, os.path.getsize(path)), os.SEEK_END)
        end = f.read()
    end = end[end.find(b"\n") + 1:]             # begin with a whole line
    with open(path, "wb") as f:
        f.write(end)


def write_error(kind: str, text: str) -> None:
    d = _state["dir"]
    if not d:
        return
    path = os.path.join(d, ERRORS)
    try:
        size = os.path.getsize(path)
        if size > MAX_BYTES:                                    # an error that repeats fills no disk
            try:
                os.replace(path, path + ".1")
            except OSError:         # Windows: somebody has the file open. It goes on, far beyond its size without the oldest
                if size > 3 * MAX_BYTES:
                    _keep_end(path, MAX_BYTES)
    except OSError:
        pass                                                    # no file yet
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {kind} ===\n{text.rstrip()}\n")
    except OSError:
        pass
    logging.getLogger("laserwerk").error("%s: %s", kind, text.strip().splitlines()[-1] if text.strip() else "")


class _History(logging.handlers.RotatingFileHandler):
    """When the file cannot be changed (open in another program), the line goes into the old one instead of nowhere; far
    beyond its size the oldest lines go, so that a file that stays blocked never fills the disk."""

    def doRollover(self):
        try:
            super().doRollover()
        except OSError:
            try:
                if os.path.getsize(self.baseFilename) > 3 * self.maxBytes:
                    _keep_end(self.baseFilename, self.maxBytes)
            except OSError:
                pass
            if self.stream is None:
                self.stream = self._open()


def install(config_dir: str, version: str = "", on_error=None) -> str:
    """Start the rolling history and catch unhandled errors (main thread and worker threads).
    on_error(text) is called after an error was written (the window shows a hint). Safe to call twice."""
    d = log_dir(config_dir)
    log = logging.getLogger("laserwerk")
    if _state["handler"] is not None:
        log.removeHandler(_state["handler"])
        _state["handler"].close()
    h = _History(os.path.join(d, HISTORY), maxBytes=MAX_BYTES, backupCount=1,
                 encoding="utf-8", delay=True)
    h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(h)
    if log.level == logging.NOTSET or log.level > logging.INFO:
        log.setLevel(logging.INFO)
    _state.update(dir=d, handler=h)
    log.info("=== Start AxolBeam %s ===", version)

    def hook(etype, value, tb):
        if issubclass(etype, KeyboardInterrupt):
            return
        text = "".join(traceback.format_exception(etype, value, tb))
        write_error("Unbehandelter Fehler", text)
        if on_error is not None:
            try:
                on_error(text)
            except Exception:  # noqa: BLE001
                pass

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)
    return d


def uninstall() -> None:
    if _state["handler"] is not None:
        logging.getLogger("laserwerk").removeHandler(_state["handler"])
        _state["handler"].close()
    _state.update(dir=None, handler=None)
    sys.excepthook = sys.__excepthook__
    threading.excepthook = threading.__excepthook__


CONTENTS_DE = ("Version von AxolBeam, Windows und Python", "Geräteprofil ohne Name und Adresse",
               "Einstellungen des Programms", "Werte der Steuerung ($$) und ihre Version, wenn verbunden",
               "Verlauf: Klicks auf Knöpfe, geöffnete Fenster, Meldungen, Schritte der Assistenten, Befehle und Antworten der Steuerung", "aufgetretene Fehler")
LEFT_OUT_DE = ("Zeichnungen und Dateinamen", "Kamerabilder", "Passwörter, Schlüssel und der Kopplungsschlüssel zum Pi",
               "WLAN-Daten, Netzwerkadressen, Benutzername")
