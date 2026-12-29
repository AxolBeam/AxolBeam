import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from axolbeam.camera.live import controls, set_controls
from axolbeam.camera.store import CameraConfig, CameraStore
from axolbeam.camera.usb_controls import Control
from axolbeam.gui.camera_assign import CameraCheck
from axolbeam.gui.usb_controls import CameraControls


class UsbControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.DeferredDelete)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cam = CameraConfig("A", "overview", "dshow:Example@1920x1080")
        self.other = CameraConfig("B", "head", "dshow:Example [USB 2]")
        self.store = CameraStore([self.cam, self.other], str(Path(tmp.name, "cams.json")))
        self.addCleanup(set_controls, self.cam.source, {})
        self.check = CameraCheck(self.cam, save=self.store.save)
        self.addCleanup(self.check.deleteLater)
        self.ui = self.check.controls
        self.spec = Control(-13, 3, 1, -5, True, -7, False)
        self.ui._display({"exposure": self.spec})

    def test_driver_ranges_and_unsupported_controls(self):
        _, _, slider, auto = self.ui.rows["exposure"]
        self.assertEqual((slider.minimum(), slider.maximum(), slider.value()), (-13, 3, -7))
        self.assertTrue(self.ui.rows["focus"][2].isHidden())
        self.assertNotIn("white_balance", self.ui.rows)
        self.assertFalse(auto.isChecked())
        other = CameraCheck(CameraConfig("C", "head", "sim:640x480"), save=self.store.save)
        self.addCleanup(other.deleteLater)
        self.assertFalse(hasattr(other, "controls"))

    def test_save_reload_and_auto(self):
        _, _, slider, auto = self.ui.rows["exposure"]
        slider.setValue(-8)
        with patch.object(self.ui, "_read", return_value={"exposure": Control(-13, 3, 1, -5, True, -8, False)}):
            self.ui.flush()
        set_controls(self.cam.source, {})
        loaded = CameraStore.load(self.store.path)
        again = CameraControls(loaded.cameras[0], loaded.save)
        self.addCleanup(again.deleteLater)
        self.assertEqual(controls("dshow:Example"), {"exposure": -8})
        self.assertEqual(controls(self.other.source), {})
        auto.setChecked(True)
        with patch.object(self.ui, "_read", return_value={"exposure": Control(-13, 3, 1, -5, True, -5, True)}):
            self.ui.flush()
        self.assertEqual(controls(self.cam.source), {"exposure": None})
        self.assertFalse(slider.isEnabled())
        self.assertIn("exposure", CameraStore.load(self.store.path).cameras[0].settings["usb_auto"])

    def test_rejected_change_not_saved(self):
        self.ui.rows["exposure"][2].setValue(-8)
        with patch.object(self.ui, "_read", return_value={"exposure": self.spec}):
            self.ui.flush()
        self.assertFalse(Path(self.store.path).exists())
        self.assertFalse(self.ui.note.isHidden())
        self.assertEqual(self.ui.rows["exposure"][2].value(), -7)

    def test_auto_on_first_use_but_keep_saved_manual(self):
        manual = {"exposure": self.spec}
        auto = {"exposure": Control(-13, 3, 1, -5, True, -6, True)}
        with patch.object(self.ui, "_read", side_effect=[manual, auto]) as read:
            self.ui.refresh()
            read.assert_called_with({"exposure": None})
        self.assertTrue(self.ui.rows["exposure"][3].isChecked())
        self.cam.settings.update(exposure=-8, usb_auto=[])
        with patch.object(self.ui, "_read", return_value=manual) as read:
            self.ui.refresh()
            read.assert_called_once_with()

    def test_hidden_and_reconnected_head(self):
        check = CameraCheck(self.other, save=self.store.save)
        self.addCleanup(check.deleteLater)
        check.controls._display({})
        self.assertTrue(check.controls.isHidden())
        check.controls._display({"focus": Control(0, 110, 1, 0, False, 50, False)})
        self.assertFalse(check.controls.isHidden())
        self.assertTrue(check.controls.rows["focus"][3].isHidden())
        for src in ("endoskop", "http://pi:8081/stream", "rtsp://example/stream"):
            other = CameraCheck(CameraConfig("C", "head", src), save=self.store.save)
            self.addCleanup(other.deleteLater)
            self.assertFalse(hasattr(other, "controls"))

    def test_pi_head_automatic_step_and_readback(self):
        cam = CameraConfig("C", "head", "http://pi:8082/stream")
        check = CameraCheck(cam, save=self.store.save)
        self.addCleanup(check.deleteLater)
        ui = check.controls
        spec = dict(min=1, max=5000, step=1, default=20, can_auto=True,
                    auto=False, value=50, fresh=True)
        with patch.object(ui, "_go") as send:
            ui._answer({"exposure": spec}, None)
            send.assert_called_once_with({"exposure": None})
            ui._answer({"exposure": dict(spec, auto=True)}, {"exposure": None})
            self.assertEqual(cam.settings["pi_controls"], {"exposure": None})
            self.assertTrue(ui.rows["gain"][2].isHidden())
            self.assertFalse(ui.rows["exposure"][2].isEnabled())
            self.assertEqual(ui.rows["exposure"][2].maximum(), 200)
            ui._answer({}, None)
            self.assertTrue(ui.isHidden())

    def test_pi_helper_skips_readonly_and_rounds_steps(self):
        from install.pi.files.cam import snapshot_full as helper
        have = helper.parse_ctrls(
            "brightness 0x00980900 (int) : min=-64 max=64 step=2 default=0 value=0\n"
            "contrast 0x00980901 (int) : min=0 max=64 step=1 default=32 value=30 flags=read-only")
        self.assertEqual(list(helper.offered(have)), ["usb_brightness"])
        self.assertEqual(helper.to_ctrls(have, {"usb_brightness": 11}), {"brightness": 12})
        self.assertFalse(helper.offered(have)["usb_brightness"]["can_auto"])

    def test_existing_camera_panel_builds_for_each_source(self):
        from types import SimpleNamespace
        from axolbeam.gui.camera_panel import CameraRow
        panel = SimpleNamespace(store=self.store, stream_server=None)
        for cam in (self.cam, self.other, CameraConfig("C", "head", "endoskop"),
                    CameraConfig("D", "overview", "http://pi:8080/stream")):
            row = CameraRow(panel, cam)
            self.addCleanup(row.deleteLater)
            self.assertEqual(row.pi is not None, cam.name == "D")
            self.assertEqual(hasattr(row, "usb"), cam.source.startswith("dshow:"))
