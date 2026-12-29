import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from axolbeam.camera import pi_controls as controls
from axolbeam.camera.store import CameraConfig
from axolbeam.gui.pi_camera_check import transfer_all
from axolbeam.gui.pi_setup_ui import PiSetupWizard

URL = "http://pi.local:8080/stream"
HEAD = "http://pi.local:8081/stream"


def spec(value, auto=False, fresh=True):
    return dict(min=1, max=80000, step=1, can_auto=True, fresh=fresh, auto=auto, value=value)


class Transfer(unittest.TestCase):
    def test_confirm_transfers_and_persists_after_readback(self):
        app = QApplication.instance() or QApplication([])
        self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.DeferredDelete)
        w = PiSetupWizard()
        self.addCleanup(w.deleteLater)
        overview = CameraConfig("A", "overview", "dshow:Example")
        overview.settings.update(exposure=-7, brightness=30, mirror=True)
        head = CameraConfig("B", "head", "endoskop")
        panel = Mock()
        panel.store.cameras = [overview, head]
        w.win = SimpleNamespace(camera_panel=panel)
        w._controller_online = True
        w._check_host = "pi.local"
        w.go_to("done")
        w.check_grid.populate([overview, head], [
            dict(name="Example", url=URL, port=8080), dict(name="Endoscope", url=HEAD, port=8081)])
        for _, _, live, _ in w.check_grid.rows:
            live.has_picture = True
            live.view.img = QImage(640, 480, QImage.Format_RGB32)
        w._thread = lambda fn, tag: getattr(w, "_on_" + tag)(fn(), None)
        before = {"exposure": spec(999), "focus": spec(30)}
        after = {"exposure": spec(78), "focus": spec(40, auto=True)}
        with patch.object(controls, "read", side_effect=[before, after]), patch.object(controls, "write") as send:
            w._check_or_save()
            send.assert_called_once_with(URL, {"exposure": 78, "focus": None})
        panel.store.save.assert_called_once()
        self.assertTrue(w._checked)
        self.assertEqual(overview.source, URL)
        self.assertEqual(head.source, HEAD)
        self.assertEqual(overview.settings["usb_source"], "dshow:Example")
        self.assertEqual(head.settings["usb_source"], "endoskop")
        panel.refresh_sources.assert_called_once()
        self.assertEqual(overview.settings["pi_controls"], {"exposure": 78, "focus": None})
        self.assertEqual(overview.settings["exposure"], -7)
        self.assertEqual(overview.settings["brightness"], 30)
        self.assertTrue(overview.settings["mirror"])

    def test_existing_pi_values_are_not_converted_twice(self):
        data = {"exposure": spec(78), "focus": spec(50, fresh=False)}
        settings = {"exposure": -8, "pi_controls": {"exposure": 78}}
        with patch.object(controls, "read", return_value=data), patch.object(controls, "write") as send:
            self.assertEqual(controls.transfer(URL, settings, from_usb=False), ({"exposure": 78}, []))
            send.assert_called_once_with(URL, {"exposure": 78})

    def test_rejection_unsupported_and_out_of_range(self):
        data = {"exposure": spec(59), "focus": dict(spec(10), max=100)}
        with patch.object(controls, "read", return_value=data), patch.object(controls, "write") as send:
            result = controls.transfer(URL, {"exposure": -7, "focus": 500, "usb_contrast": 32}, from_usb=True)
            send.assert_called_once_with(URL, {"exposure": 78})
            self.assertEqual(result, ({}, ["exposure", "focus", "usb_contrast"]))

    def test_explicit_auto_and_network_failure_are_isolated(self):
        data = {"exposure": spec(100, auto=True, fresh=False)}
        with patch.object(controls, "read", side_effect=[TimeoutError(), data, data]), \
                patch.object(controls, "write") as send:
            second = URL.replace("8080", "8082")
            result = transfer_all([("A", URL, {}, True), ("B", second, {"usb_auto": ["exposure"]}, True)])
            self.assertEqual(result, ({second: {"exposure": None}}, ["A"]))
            send.assert_called_once_with(second, {"exposure": None})
