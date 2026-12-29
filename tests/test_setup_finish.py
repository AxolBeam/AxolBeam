"""Finish setup directly after the cameras, including when resuming older profiles."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from axolbeam.core.device import DeviceProfile
from axolbeam.gui.setup_wizard_ui import GROUPS, SetupWizard, state_path


class SetupFinish(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, AXOLBEAM_CONFIG=folder.name, AXOLBEAM_NO_PROMPTS="1")
        env.start()
        self.addCleanup(env.stop)
        self.device = DeviceProfile(name="Example", scan_offsets=[[2000, -0.1, 0]],
                                    scan_offset_enabled=True)

    def wizard(self):
        w = SetupWizard(profile=self.device)
        self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(w.deleteLater)
        return w

    def test_next_and_back_with_or_without_head(self):
        w = self.wizard()
        self.assertEqual(GROUPS[-1][1], ("wifi", "summary"))
        self.assertNotIn("scan", w.pages)
        for head in (True, False):
            with patch.object(w, "has_head_cam", return_value=head):
                last = "headcal" if head else "cameras"
                self.assertEqual(w._neighbour(last, 1), "wifi")
                self.assertEqual(w._neighbour("wifi", -1), last)
        self.assertEqual(w._neighbour("wifi", 1), "summary")
        self.assertEqual(w._neighbour("summary", -1), "wifi")

    def test_resume_old_page_keeps_device_table_and_camera_progress(self):
        path = Path(state_path(self.device.name))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(device=self.device.name, page="scan",
                                        status=dict(scan="skipped", cameras="done"),
                                        results=dict(scan_step=1, scan_at=[12, 14], cameras_ok=True))))
        w = self.wizard()
        w.resume()
        self.assertEqual(w.current_key(), "wifi")
        self.assertEqual(w.status["cameras"], "done")
        self.assertTrue(w.results["cameras_ok"])
        self.assertNotIn("scan", w.status)
        w.save_state()
        state = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("scan_step", state["results"])
        self.assertNotIn("scan_at", state["results"])
        self.assertTrue(self.device.scan_offset_enabled)
        self.assertEqual(self.device.scan_offsets, [[2000, -0.1, 0]])

    def test_summary_has_no_fine_tuning_row(self):
        w = self.wizard()
        w._set_moving(True)
        w._set_moving(False)
        with patch.object(w.summary, "show_facts") as facts:
            w.go_to("summary")
            rows = facts.call_args.args[0]
            self.assertTrue(rows)
            self.assertFalse(any("Feinschliff" in r[0] or "fine-tuning" in r[0] for r in rows))
        self.assertFalse(hasattr(w, "b_scan_burn"))

    def test_abort_notice_does_not_depend_on_the_removed_page(self):
        w = self.wizard()
        with patch.object(w, "driver", return_value=None):
            w._job_broken_off()
        self.assertFalse(w._job_off.isActive())
        self.assertFalse(w.job_notice.isHidden())
        self.assertTrue(w.job_notice.text())
