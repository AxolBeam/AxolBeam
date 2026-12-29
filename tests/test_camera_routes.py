import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from axolbeam.camera.store import CameraConfig, CameraStore
from axolbeam.gui.camera_panel import CameraPanel
from axolbeam.gui.camera_assign import CameraAssign
from axolbeam.gui.pi_camera_check import CameraCheck, suggestion


class Routes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name, "cameras.json"))
        self.cams = [CameraConfig("Overview", "overview", "dshow:Camera@3840x2160"),
                     CameraConfig("Head", "head", "endoskop")]
        for i, cam in enumerate(self.cams):
            cam.settings.update(usb_source=cam.source, pi_stream=f"http://pi.local:{8080+i}/stream")
        self.store = CameraStore(self.cams, self.path)
        self.store.ensure_main()
        self.store.save()

    def test_roundtrip(self):
        expected = [c.to_dict() for c in self.cams]
        for _ in range(3):
            store = CameraStore.load(self.path)
            self.assertTrue(store.select_connection("lwpi://pi.local:7420"))
            after = CameraStore.load(self.path)
            for cam in after.cameras:
                self.assertEqual(cam.source, cam.settings["pi_stream"])
                chooser = SimpleNamespace(cams=after.cameras)
                self.assertIs(CameraAssign.camera_of(chooser, cam.settings["usb_source"]), cam)
            self.assertTrue(after.select_connection("COM11"))
            self.assertEqual([c.to_dict() for c in CameraStore.load(self.path).cameras], expected)

    def test_unknown_hosts_and_ambiguous_routes(self):
        for spec in ("sim", "lwpi://another.local:7420", "tcp://example"):
            self.assertFalse(self.store.select_connection(spec))
        self.cams[1].settings["pi_stream"] = self.cams[0].settings["pi_stream"]
        self.assertFalse(self.store.select_connection("lwpi://pi.local:7420"))
        self.assertEqual(self.cams[1].source, "endoskop")

    def test_rollback(self):
        before = Path(self.path).read_bytes()
        with patch("axolbeam.camera.store.os.replace", side_effect=OSError()):
            with self.assertRaises(OSError):
                self.store.select_connection("lwpi://pi.local:7420")
        self.assertEqual(Path(self.path).read_bytes(), before)
        self.assertTrue(all(c.source == c.settings["usb_source"] for c in self.cams))

    def test_live_and_picture_in_picture(self):
        panel = SimpleNamespace(store=self.store, rows=[], settings_changed=Mock(), _fill_rows=Mock(),
                                live=Mock(store=self.store), _live_feed=None, stream_server=None)
        panel.refresh_sources = lambda: CameraPanel.refresh_sources(panel)
        CameraPanel.select_connection(panel, "lwpi://pi.local:7420")
        panel.live.switch.assert_called_once()
        panel.live.switch_pip.assert_called_once()
        CameraPanel.select_connection(panel, "COM11")
        self.assertEqual(panel.live.switch.call_count, 2)

    def test_suggest_only_unique_identity(self):
        self.cams[0].settings["pi_controls"] = {"_camera_id": "id"}
        streams = [{"port": 8081, "url": "head"}, {"port": 8082, "url": "overview", "camera_id": "id"}]
        self.assertEqual(suggestion(self.cams[0], streams), "overview")
        self.assertEqual(suggestion(self.cams[1], streams), "head")
        streams.append({"port": 8080, "url": "other", "camera_id": "id"})
        self.assertEqual(suggestion(self.cams[0], streams), "")

    def test_calibrated_camera_rejects_replaced_device(self):
        overview, head = self.cams
        overview.lens = head.lens = {"size": [640, 480]}
        overview.settings["pi_controls"] = {"_camera_id": "original"}
        url = overview.settings["pi_stream"]
        check = SimpleNamespace(identities={url: "replacement"})
        self.assertFalse(CameraCheck.compatible(check, overview, url))
        self.assertFalse(CameraCheck.compatible(check, head, url))
        check.identities[url] = "original"
        self.assertTrue(CameraCheck.compatible(check, overview, url))
        self.assertTrue(CameraCheck.compatible(check, head, head.settings["pi_stream"]))
