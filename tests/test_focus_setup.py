"""Focus setup records a method, never a workpiece reference or a motion."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from axolbeam.core.device import DeviceProfile
from axolbeam.core.material import FocusSettings
from axolbeam.gui.setup_wizard_ui import SetupWizard
from axolbeam.gui.texts import t


class FocusSetup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        env = patch.dict(os.environ, AXOLBEAM_CONFIG=folder.name, AXOLBEAM_NO_PROMPTS="1")
        env.start()
        self.addCleanup(env.stop)
        self.device = DeviceProfile(name="Example", enable_z=True)
        self.w = self.wizard()

    def wizard(self):
        w = SetupWizard(profile=self.device)
        self.addCleanup(QCoreApplication.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(w.deleteLater)
        w._rules_focus = lambda: FocusSettings()
        return w

    def probe(self):
        w = self.w
        w.results.update(focus="head", focus_route="auto", has_z=True, probe=True,
                         z={"enable_z": True, "reverse_z": False}, focus_method="probe")
        w.go_to("z")
        return w

    def advance(self):
        self.w._focus_return = "summary"
        self.assertTrue(self.w.b_next.isEnabled())
        self.w.b_next.click()
        self.assertEqual(self.w.current_key(), "summary")
        self.assertTrue(self.w.page_task_done("z"))
        self.assertEqual(self.w.status["z"], "done")
        self.assertNotEqual(self.w._summary_first_open, "z")

    def test_numeric_next(self):
        w = self.probe()
        w.probe_details.click()
        self.assertFalse(w.b_next.isEnabled())
        w.focus_value.setValue(3.5)
        self.assertEqual(w.b_next.text(), "Weiter")
        self.advance()
        self.assertEqual(self.device.focus_setup["extra"], 3.5)
        self.assertEqual(w._summary_text("z", "done"), t("setup.summary.focus.probe"))

    def test_macro_file_on_sidebar(self):
        w = self.probe()
        w.macro_option.click()
        path = self.folder / "example.txt"
        path.write_text("$HZ\nG91\nG1 Z0\n", encoding="ascii")
        w._read_macro_file(path)
        self.assertTrue(w.b_next.isEnabled())
        w.go_to("summary")
        self.assertTrue(w.page_task_done("z"))
        self.assertEqual(self.device.focus_setup["extra"], 0)
        self.assertEqual(self.device.focus_setup["source"], "macro")
        self.assertNotIn("$HZ", str(w.results) + str(self.device.focus_setup))

    def test_invalid_macro_never_marks_done(self):
        w = self.probe()
        w.macro_option.click()
        w.macro_text.setPlainText("unrecognized")
        self.assertFalse(w.b_next.isEnabled())
        w.go_to("summary")
        self.assertFalse(w.page_task_done("z"))
        self.assertFalse(self.device.focus_setup)

    def test_probe_manual_does_not_enable_automatic_probing(self):
        w = self.probe()
        w.manual_option.click()
        self.advance()
        self.assertEqual(self.device.focus_setup["method"], "optical")
        self.assertNotIn("verified", self.device.focus_setup)
        self.assertEqual(w._summary_text("z", "done"), t("setup.summary.focus.optical"))

    def test_spacer_and_manual_without_z(self):
        w = self.w
        for method in ("spacer", "optical"):
            w.go_to("z")
            w.set_focus("manual")
            w.method_buttons[method].click()
            self.advance()
            self.assertEqual(w._summary_text("z", "done"), t("setup.summary.focus." + method))
            self.assertTrue(self.device.no_z_axis)
            self.assertFalse(self.device.enable_z)

    def test_later_stays_open(self):
        w = self.probe()
        self.assertFalse(w.method_buttons["later"].isHidden())
        w.method_buttons["later"].click()
        w._neighbour = lambda key, step: "summary"
        w.next()
        self.assertEqual(w.current_key(), "summary")
        self.assertFalse(w.page_task_done("z"))
        self.assertEqual(w.status["z"], "open")
        self.assertEqual(self.device.focus_setup["method"], "pending")

    def test_do_not_save_model_suggestion_or_skip_direction(self):
        w = self.probe()
        w.go_to("summary")
        self.assertFalse(w.page_task_done("z"))
        w.results.pop("z")
        w.go_to("z")
        self.assertFalse(w._method_ready())
        self.assertFalse(w.page_task_done("z"))

    def test_save_failure_keeps_page_open(self):
        w = self.probe()
        w.probe_details.click()
        w.focus_value.setValue(3.5)
        with patch.object(w, "_save_profile", return_value=False):
            w.next()
        self.assertEqual(w.current_key(), "z")
        self.assertFalse(w.page_task_done("z"))
        self.assertFalse(self.device.focus_setup)

    def saved_probe(self):
        self.device.focus_setup = dict(method="probe", axis="head", lift=5.0, extra=3.5,
                                       module=self.device.name, verified=True, source="input")
        w = self.probe()
        w.macro_option.click()
        w.macro_text.setPlainText("$HZ\nG91\nG1 Z0")
        return w

    def test_saved_lift_wins_over_pending_macro_until_next(self):
        w = self.saved_probe()
        self.assertIn("3", w.focus_read.text())
        w.go_to("summary")
        self.assertEqual(w.current_key(), "z")
        self.assertEqual(self.device.focus_setup["extra"], 3.5)
        self.advance()
        self.assertEqual(self.device.focus_setup["extra"], 0)

    def test_resume_and_reopen_use_profile_correction(self):
        w = self.saved_probe()
        w.save_state()
        restored = self.wizard()
        restored._take_saved()
        self.assertEqual(restored.results["focus_extra"], 3.5)
        self.assertEqual(restored.results["focus_source"], "input")
        self.assertTrue(restored.page_task_done("z"))
        restored.go_to("summary")
        restored.save_state(finished=True)
        reopened = self.wizard()
        reopened.go_to("summary")
        self.assertTrue(reopened.page_task_done("z"))
        self.assertEqual(reopened.results["focus_extra"], 3.5)

    def test_no_inheritance_from_another_module_or_invalid_config(self):
        w = self.saved_probe()
        for change in ({"module": "Other"}, {"verified": False}, {"extra": 7.0}):
            with patch.dict(self.device.focus_setup, change):
                self.assertFalse(w._restore_profile_focus())
                self.assertFalse(w.page_task_done("z"))

    def test_partial_checkpoint_inherits_method_but_no_direction_or_workpiece(self):
        self.device.focus_setup = dict(method="probe", axis="head", lift=5.0, extra=3.5,
                                       module=self.device.name, verified=True, source="input")
        self.w.saved_state = dict(device=self.device.name, page="headcal", results={"headcal_step": 1})
        self.w._take_saved()
        self.assertTrue(self.w.page_task_done("z"))
        self.assertNotIn("z", self.w.results)
        self.assertNotIn("z_direction_ok", self.w.results)
        self.assertEqual(self.device.focus_setup["extra"], 3.5)

    def test_motor_and_device_autofocus(self):
        for route, key in (("auto", "internal"), ("motor", "fixed"), ("motor", "spacer")):
            w = self.probe()
            w.results.update(focus_route=route)
            w._enter_focus()
            w.method_buttons[key].click()
            self.advance()
            self.assertEqual(self.device.focus_setup["method"], key)
            self.assertIn(w._summary_text("z", "done"), (t("guide.method." + key), t("setup.summary.focus.spacer")))

    def test_reopening_with_missing_confirmation_and_zero_preview(self):
        w = self.saved_probe()
        w.save_state(finished=True)
        other = self.wizard()
        other.go_to("summary")
        self.assertTrue(other.page_task_done("z"))
        self.assertEqual(other.results["focus_extra"], 3.5)
        self.assertEqual(other.results["focus_source"], "input")
        self.assertTrue(other.results["lift_checked"])
