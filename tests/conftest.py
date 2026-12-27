import os

# Die Tests prüfen die englischen Beschriftungen; Standard der Anwendung ist Deutsch.
os.environ.setdefault("LASERWERK_LANG", "en")


import pytest  # noqa: E402



import sys  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geraeteschutz  # noqa: E402
geraeteschutz.install()

# Die Tests dürfen die echten Einstellungen des Anwenders (Registry, Sprache, Theme, Layout) nie verändern: früher
# stand nach einem Testlauf die Sprache auf Englisch und das Programm startete gemischt. Alle QSettings der Tests
# gehen in einen Wegwerf-Ordner (INI-Format statt Registry).
import tempfile  # noqa: E402



_SETDIR = tempfile.mkdtemp(prefix="laserwerk_test_settings_")
os.environ["LASERWERK_CONFIG"] = _SETDIR

try:
    from PySide6 import QtCore as _QC
    _QS = _QC.QSettings
    _QS.setDefaultFormat(_QS.IniFormat)
    _QS.setPath(_QS.IniFormat, _QS.UserScope, _SETDIR)
    _QS.setPath(_QS.IniFormat, _QS.SystemScope, _SETDIR)

    class QSettings(_QS):
        """setDefaultFormat() does not reach QSettings(organisation, program): on Windows that is always the registry. The
        program asks core/usersettings.py and with it LASERWERK_CONFIG; this is the second lock, for a test that takes the
        variable away."""

        def __init__(self, *args, **kw):
            if len(args) >= 2 and isinstance(args[0], str) and isinstance(args[1], str):
                args = (os.path.join(_SETDIR, args[1] + ".ini"), _QS.IniFormat, *args[2:])
            super().__init__(*args, **kw)

    _QC.QSettings = QSettings           # before the program is imported
except Exception:  # noqa: BLE001 - Tests ohne Qt
    pass

# Windows: die C-Laufzeit erlaubt standardmäßig nur 512 offene Dateien; die GUI-Tests (Dialoge, Kameras, Pi-Server)
# bleiben in einem Lauf darüber. Nur für die Tests anheben.
try:
    import ctypes
    ctypes.cdll.msvcrt._setmaxstdio(4096)
except Exception:  # noqa: BLE001 - nicht Windows
    pass


@pytest.fixture(autouse=True)
def _reset_dialog_language(request, monkeypatch, tmp_path):
    """Einzelne Tests schalten die Oberfläche auf Englisch und stellen sie nicht zurück; die Sprache der Dialoge
    (i18n_de.LANGUAGE) darf nicht in den nächsten Test hinüberreichen."""
    # These suites assert the German wording, including dynamically opened dialogs.
    german = ("test_abschluss", "test_anchor_mini", "test_resume", "test_camera_height", "test_pi_",
              "test_setup_wizard", "test_wizard_connect", "test_resize_slots", "test_rest_lows",
              "test_gui_material", "test_gui_stage9", "test_gui_stage10_fixes", "test_rework_1213c", "test_rework_1213d")
    if request.path.stem.startswith(german):
        monkeypatch.setenv("LASERWERK_LANG", "de")
    # A previous window may have explicitly saved a language in its INI file.
    monkeypatch.setenv("LASERWERK_CONFIG", str(tmp_path))
    try:
        from laserwerk.gui import i18n_de
        i18n_de.LANGUAGE = "de"
    except Exception:  # noqa: BLE001 - Tests ohne GUI
        pass
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication, QMainWindow
    except ImportError:
        yield
        return
    app = QApplication.instance()
    existing = set(app.topLevelWidgets()) if isinstance(app, QApplication) else set()
    yield
    # Qt close() only hides windows. Their timers and signal connections otherwise
    # accumulate across the suite. Preserve class fixtures and any still-open window.
    app = QApplication.instance()
    if isinstance(app, QApplication):
        for window in app.topLevelWidgets():
            if isinstance(window, QMainWindow) and window not in existing and window.isHidden():
                window.deleteLater()
                QCoreApplication.sendPostedEvents(window, QEvent.DeferredDelete)


def pytest_sessionfinish(session, exitstatus):
    """The offscreen Qt platform crashes at interpreter exit (access violation, after all tests have passed) when the
    clipboard still holds data a test copied; the real Windows platform does not. Empty it before Python tears down,
    so that the exit code of a test run can be trusted."""
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.clipboard().clear()         # no processEvents(): a question planned by a timer would wait here for ever
    except Exception:  # noqa: BLE001 - tests without Qt
        pass
