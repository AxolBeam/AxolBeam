from urllib.parse import urlparse, parse_qs
from unittest.mock import patch
import pytest
from PySide6.QtWidgets import QApplication
from laserwerk.gui import ui14
from laserwerk.gui.main_window import MainWindow
from laserwerk.gui.community_ui import ReportDialog
from laserwerk.core.community import newer, version_key, diagnostics


def test_versions():
    assert version_key("0.1.0b1") == version_key("v0.1.0-beta.1")
    assert version_key("v0.1.0-beta.10") > version_key("v0.1.0-beta.2")
    assert newer([dict(tag_name="v0.1.0",draft=False),dict(tag_name="v9.0.0",draft=True)]) == "v0.1.0"
    assert newer([dict(tag_name="v0.0.1",draft=False)]) == ""
    with pytest.raises(ValueError):
        newer([dict(tag_name="v1.0.0/other",draft=False)])


def test_allowlist():
    assert "private" not in diagnostics("private","de","6","Pi","private")


def test_review(monkeypatch):
    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    try:
        monkeypatch.setattr(ui14, "COMMUNITY_URL", "")
        with patch.object(win,"drv_now",return_value=type("Sim",(),{"simulated":True,"remote":True})()):
            local = ReportDialog(win)
            assert "Simulator" in local.preview.toPlainText()
        assert not local.base
        local.close()
        monkeypatch.setattr(ui14,"COMMUNITY_URL","https://github.com/example/example")
        dlg = ReportDialog(win)
        dlg.note.setPlainText("Öffnen & prüfen #1")
        assert not dlg.b_main.isEnabled()
        dlg.check.setChecked(True)
        assert dlg.b_main.isEnabled()
        dlg.note.insertPlainText("test ")
        assert not dlg.b_main.isEnabled()
        with patch("laserwerk.gui.community_ui.QDesktopServices.openUrl",return_value=True) as launch:
            dlg.send()
            launch.assert_not_called()
            dlg.check.setChecked(True)
            dlg.send()
            u = urlparse(bytes(launch.call_args.args[0].toEncoded()).decode())
            assert u.path == "/example/example/issues/new"
            assert parse_qs(u.query)["body"] == [dlg.preview.toPlainText()+"\n\n"+dlg.note.toPlainText().strip()]
    finally:
        win.close()
        app.processEvents()


def test_pi_assets(tmp_path):
    from laserwerk.pi_setup.provision import bundle_files
    folder = tmp_path / "install/pi"
    folder.mkdir(parents=True)
    manifest = folder / "release_files.txt"
    manifest.write_text("laserwerk/transport.py")
    (folder/"other.py").touch()
    assert "install/pi/other.py" not in bundle_files(str(tmp_path))
    manifest.write_text("../outside.py")
    with pytest.raises(ValueError):
        bundle_files(str(tmp_path))

def test_update_check(monkeypatch):
    from PySide6.QtWidgets import QDialog, QPushButton, QVBoxLayout, QLabel
    from laserwerk.gui.community_ui import update_row
    from unittest.mock import Mock
    app = QApplication.instance() or QApplication([])
    win = Mock()
    dlg = QDialog()
    layout = QVBoxLayout(dlg)
    with patch("laserwerk.gui.community_ui.QNetworkAccessManager") as network:
        update_row(win,dlg,layout,"https://github.com/example/example")
        get = network.return_value.get
        get.assert_not_called()
        btn = dlg.findChild(QPushButton)
        win.stop_bar.busy.return_value = True
        btn.click()
        get.assert_not_called()
        win.stop_bar.busy.return_value = False
        btn.click()
        assert get.call_args.args[0].url().host() == "api.github.com"
        reply = get.return_value
        reply.attribute.return_value = 200
        reply.readAll.return_value = b'[{"tag_name":"v3.0.0-beta.2","draft":false}]'
        reply.finished.connect.call_args.args[0]()
        assert "v3.0.0-beta.2" in dlg.findChild(QLabel).text()
        assert btn.isEnabled()
    dlg.close()
