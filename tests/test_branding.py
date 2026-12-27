"""Run under pytest only, with the settings and hardware guards from conftest."""
import os
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QLabel
from axolbeam.gui import branding, theme, i18n_de, devices_ui, ui14
from axolbeam.gui.main_window import MainWindow
from axolbeam.gui.setup_wizard_ui import SetupWizard


def test_artwork(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    app = QApplication.instance() or QApplication([])
    app.setWindowIcon(branding.application_icon())
    sizes = [size.width() for size in app.windowIcon().availableSizes()]
    assert len(sizes) == 10 and min(sizes) == 16 and max(sizes) == 256, sizes
    for name in ("maskottchen", "kopf", "horizontal", "schriftzug"):
        assert branding.artwork(name).isValid()


def test_windows(monkeypatch):
    monkeypatch.setenv("AXOLBEAM_NO_PROMPTS", "1")
    app = QApplication.instance() or QApplication([])
    app.setWindowIcon(branding.application_icon())
    theme.apply(app)
    i18n_de.install(app)
    w = MainWindow()
    w.show()
    lang = os.getenv("BRAND_LANG", "de")
    w.set_language(lang, persist=False)
    assert w.windowTitle() and "AxolBeam - " not in w.windowTitle()
    out = os.getenv("BRAND_CAPTURE")

    def capture(widget, name):
        widget.show()
        app.processEvents()
        assert not widget.windowIcon().isNull()
        if out:
            assert widget.grab().save(str(Path(out) / f"{name}-{lang}.png"))
        if widget != w:
            widget.hide()

    if out and lang == "de":
        from PySide6.QtGui import QPixmap, QPainter, QColor
        banner = QPixmap(1140, 244)
        banner.fill(QColor("#02081A"))
        with QPainter(banner) as painter:
            from PySide6.QtCore import QRectF
            branding.artwork("horizontal").render(painter, QRectF(46, 22, 1048, 1048 * 340 / 1784))
        assert banner.save(str(Path(out) / "header.png"))
    for width in (960, 1120, 1440):
        w.resize(width, 780)
        app.processEvents()
        logo = w._glas_conn.brand
        assert logo.geometry().right() < w._glas_conn.holder.geometry().left()
        first = w.menuBar().actionGeometry(w.menuBar().actions()[0])
        assert first.left() < 30 and first.top() > logo.geometry().bottom(), (first, logo.geometry())
        assert logo.art.isValid() and logo.word.isValid()
        assert logo.width() <= 100 and logo.height() <= 50
        if width == 1440:
            assert logo.isVisible()
        capture(w, f"main-{width}")

    def welcome(box):
        capture(box, "welcome")
        logo = box.findChild(branding.Logo)
        assert abs(logo.geometry().center().x() - box.rect().center().x()) <= 1
        assert logo.geometry().bottom() < box.findChild(QLabel).y()
        return QDialog.Rejected

    with patch.object(devices_ui, "_no_prompts", lambda: False), \
         patch.object(devices_ui.QTimer, "singleShot", lambda *args: args[-1]()), \
         patch.object(devices_ui.WelcomeDialog, "exec", welcome):
        w.offer_setup_wizard("first_start")
    dlg = SetupWizard(w)
    assert not dlg.mascot.isHidden()
    capture(dlg, "setup")
    with patch.object(dlg, "_must_connect", return_value=False):
        dlg.go_to("summary")
        assert dlg.current_key() == "summary" and not dlg.mascot.isHidden()
        capture(dlg, "summary")
    dlg.close()
    with patch.object(ui14, "_no_prompts", lambda: False), \
         patch.object(ui14, "config_dir", lambda: "D:/AxolBeam"), \
         patch.object(w, "help_topic_under_mouse", lambda: ""):
        for i, method in enumerate((w.about, w.quick_help, w.open_glossary)):
            method()
            dlg = next(d for d in app.topLevelWidgets() if isinstance(d, QDialog) and d.isVisible())
            assert bool(dlg.findChild(branding.Logo)) == (i == 0)
            capture(dlg, ("about", "help", "glossary")[i])
            dlg.close()
    w.close()


def test_existing_job_signature_survives_rename():
    from axolbeam.gui.laser_ops import job_signature
    job = ["G90", "G1 X5 F600", "M5"]
    old = job_signature(["; Laserwerk", *job])
    assert old == job_signature(["; Axol Beam", *job])
    assert old == job_signature(["; AxolBeam", *job])
    assert old != job_signature(["; AxolBeam", "G90", "G1 X6 F600", "M5"])


def test_previous_profile_and_english_help():
    from axolbeam.core.device import DeviceProfile
    from axolbeam.gui import glossary, glossary_dialog
    assert DeviceProfile.from_dict({"connection": "laserwerk_pi"}).connection == "axolbeam_pi"
    entry = glossary.find("layers_card")
    assert entry["de_name"] not in glossary_dialog.entry_html(entry, "en")
    assert ui14.help_topics("en")["layers_card"] == entry["en_short"]
    assert ui14.help_topics("de")["layers_card"] == entry["de_short"]


def test_pi_archive_and_camera_messages(tmp_path):
    import tarfile
    from axolbeam.pi_setup import provision
    archive = tmp_path / "pi.tar.gz"
    provision.build_bundle(str(archive))
    with tarfile.open(archive) as bundle:
        assert set(bundle.getnames()) == set(provision.bundle_files())
        assert "install/pi/files/axolbeam-pi" in bundle.getnames()
    for prefix in ("CAMERA", "KAMERA"):
        assert provision.parse_cameras(prefix + " 8080 Test", "localhost")[0]["port"] == 8080
