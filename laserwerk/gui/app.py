"""Start the program:  python -m laserwerk.gui.app [datei]"""
from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time

from PySide6.QtWidgets import QApplication

from . import theme
from .main_window import MainWindow


def _hang_watchdog(app) -> None:
    """If the window thread does not react for 2 s, write all thread stacks to a log file
    (~/Laserwerk_haenger.log) so a freeze can be diagnosed afterwards."""
    from PySide6.QtCore import QTimer
    beat = [time.monotonic()]
    t = QTimer(app)
    t.timeout.connect(lambda: beat.__setitem__(0, time.monotonic()))
    t.start(500)
    app._hang_timer = t
    path = os.path.join(os.path.expanduser("~"), "Laserwerk_haenger.log")

    def watch():
        dumped = False
        while True:
            time.sleep(0.7)
            stale = time.monotonic() - beat[0] > 2.0     # a stall of 2 s already leaves its stack in the log
            if stale and not dumped:
                try:
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(f"\n=== Fenster reagiert nicht {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
                        f.flush()
                        faulthandler.dump_traceback(file=f, all_threads=True)
                except Exception:  # noqa: BLE001
                    pass
                dumped = True
            elif not stale:
                dumped = False
    threading.Thread(target=watch, daemon=True, name="hang-watchdog").start()


def main(argv=None) -> int:
    argv = sys.argv if argv is None else argv
    from . import branding
    branding.windows_identity()
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("Laserwerk")  # Stable Qt paths for existing profiles
    app.setApplicationDisplayName("AxolBeam")
    app.setWindowIcon(branding.application_icon())
    theme.apply(app)
    from . import i18n_de
    i18n_de.install(app)
    _hang_watchdog(app)
    from . import ui14
    w = MainWindow(argv[1] if len(argv) > 1 else None)
    try:                                    # history and crash capture for error reports (stays on this computer)
        from .. import __version__
        from ..core import devices, diagnose
        diagnose.install(devices.config_dir(), __version__, on_error=w.on_unhandled_error)
    except Exception:  # noqa: BLE001
        pass
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
