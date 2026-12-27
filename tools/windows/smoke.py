"""Portable build check, no real profile or device."""
import os
from pathlib import Path
import tempfile

with tempfile.TemporaryDirectory() as profile:
    os.environ.update(QT_QPA_PLATFORM="offscreen", LASERWERK_CONFIG=profile, LASERWERK_NO_PROMPTS="1")
    import av, cv2, ezdxf, numba, pypdf, serial, pyclipr, spyrrow, shiboken6
    from PySide6 import QtNetwork, QtMultimedia, QtPrintSupport, QtSerialPort, QtSvg
    from PySide6.QtWidgets import QApplication
    from axolbeam.gui.main_window import MainWindow
    from axolbeam.gui.community_ui import ReportDialog
    from axolbeam.pi_setup.provision import bundle_files
    assert all(Path(f).is_file() for f in bundle_files())
    app = QApplication([])
    win = MainWindow()
    assert win.drv_now() is None
    win.show()
    app.processEvents()
    assert win.isVisible()
    from axolbeam.gui import ui14
    assert Path(ui14._help_file()).is_file()
    assert "Verteilen ↔" in ui14.help_topics()
    for lang in ("de", "en"):
        win.set_language(lang, persist=False)
        glossary = win.open_glossary()
        assert glossary.list.count() >= 169 and glossary.show_entry("layers_card")
        assert "MPL 2.0" in win.updates_info()
        glossary.close()
    sample = Path(__file__).resolve().parents[1] / "examples" / "Rosette.lwk"
    win.open_path(str(sample))
    assert len(win.doc.shapes) == 123 and set(win.doc.layers) == {3, 8}
    assert win.drv_now() is None
    dlg = ReportDialog(win)
    assert "AxolBeam" in dlg.preview.toPlainText()
    dlg.close()
    win.close()
    app.processEvents()
