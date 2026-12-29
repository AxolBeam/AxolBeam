import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from axolbeam.camera import pi_controls as controls
from axolbeam.gui.pi_camera_check import transfer_all
from install.pi.files.cam import snapshot_full as helper


URL = "http://pi.local:8080/stream"


class Identity(unittest.TestCase):
    def test_device_properties_without_serial_and_with_serial(self):
        def identity(model, serial=""):
            data = f"ID_VENDOR_ID=1234\nID_MODEL_ID={model}\nID_SERIAL_SHORT={serial}\n"
            with patch.object(helper.subprocess, "run", return_value=SimpleNamespace(stdout=data)):
                return helper.camera_id("/dev/video0")

        self.assertTrue(identity("0111"))
        self.assertNotEqual(identity("0111"), identity("0112"))
        self.assertNotEqual(identity("0111", "one"), identity("0111", "two"))
        with patch.object(helper.subprocess, "run", side_effect=OSError()):
            self.assertEqual(helper.camera_id("/dev/video0"), "")

    def test_replaced_camera_cannot_receive_previous_controls(self):
        with tempfile.TemporaryDirectory() as folder:
            etc, keep = Path(folder, "etc"), Path(folder, "keep")
            etc.mkdir()
            keep.mkdir()
            with patch.object(helper, "ETC", str(etc)), patch.object(helper, "KEEP", str(keep)):
                base = "DEVICE=/dev/camera\nPORT=8080\nCTRLS=brightness=17\n"
                path = etc / "cam-1.env"
                path.write_text(base)
                self.assertEqual(helper.env_of(1)["CTRLS"], "")
                path.write_text(base + "CAMERA_ID=A\n")
                helper.save_ctrls(1, "/dev/camera", "A", "brightness=30")
                with patch.object(helper, "camera_id", return_value="A"):
                    self.assertEqual(helper.env_of(1)["CTRLS"], "brightness=30")
                with patch.object(helper, "camera_id", return_value="B"):
                    with self.assertRaises(LookupError):
                        helper.change(1, {"exposure": 10})
                    path.write_text("DEVICE=/dev/camera\nCAMERA_ID=B\nPORT=8080\nCTRLS=\n")
                    self.assertEqual(helper.env_of(1)["CTRLS"], "")

    def test_reused_stream_drops_old_pc_values(self):
        old = {"exposure": -7, "pi_controls": {"_camera_id": "A", "exposure": 78, "gain": 50}}
        data = {"exposure": dict(camera_id="B", fresh=True, can_auto=True, auto=True, value=200)}
        with patch.object(controls, "read", return_value=data), patch.object(controls, "write") as send:
            result, warnings = transfer_all([("B", URL, old, False)])
            send.assert_called_once_with(URL, {"exposure": None})
            self.assertEqual(result[URL], {"_camera_id": "B", "exposure": None})
            self.assertEqual(warnings, ["B"])

    def test_same_camera_and_missing_manual_capabilities(self):
        prefs = {"pi_controls": {"_camera_id": "A", "gain": 50, "focus": 45}}
        data = {"gain": dict(camera_id="A", min=0, max=100, step=1,
                             fresh=True, can_auto=False, auto=False, value=50)}
        with patch.object(controls, "read", return_value=data), patch.object(controls, "write") as send:
            values, missed = controls.transfer(URL, prefs, from_usb=False)
            send.assert_called_once_with(URL, {"gain": 50})
            self.assertEqual(values["gain"], 50)
            self.assertEqual(missed, ["focus"])

    def test_unadjustable_camera_has_no_write(self):
        with patch.object(controls, "read", return_value={}), patch.object(controls, "write") as send:
            self.assertEqual(controls.transfer(URL, {}, from_usb=True), ({}, []))
            send.assert_not_called()
