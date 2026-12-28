"""Exercise recutting with a real driver on an in-memory GRBL simulator only."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from axolbeam.core import checkpoint, regmarks
from axolbeam.core.document import Document, Shape
from axolbeam.core.estimate import parse_moves
from axolbeam.core.gcode import generate, GcodeOptions
from axolbeam.grbl.driver import GrblDriver, JobResult
from axolbeam.grbl.sim import GrblSim
from axolbeam.transport import SimTransport
from axolbeam.gui.main_window import MainWindow


def drawing():
    doc = Document()
    for i, action in enumerate(("score", "cut")):
        layer = doc.layer(i)
        layer.action = action
        layer.mode = "line"
        layer.max_power = 5
        layer.speed = 2000
        layer.passes = i + 1
        doc.shapes.append(Shape("rect", i, (1, 0, 0, 1, 40 + i * 30, 60), dict(w=12, h=8)))
    return doc


class Recut(unittest.TestCase):
    def test_selection_and_layers(self):
        doc = drawing()
        doc.layer(0).output = False
        self.assertEqual(sum(m.burning for m in parse_moves(generate(doc).lines)), 8)
        doc.layer(0).output = True
        opts = GcodeOptions(selection_only={doc.shapes[0].id})
        self.assertEqual(sum(m.burning for m in parse_moves(generate(doc, opts).lines)), 4)

    def test_interruption_still_uses_overlap(self):
        from axolbeam.gui.resume_ui import ResumeMixin
        from axolbeam.remote.resume import resume_lines
        lines = ["G90", "G21", "M4 S0", "G0 X10 Y10"] + [
            f"G1 X{x} Y10 S50 F1500" for x in range(11, 85)] + ["M5"]
        c = dict(gcode=lines, lines_acked=60)
        expected, index, _ = resume_lines(lines, 60, 30)
        self.assertGreater(index, 0)
        self.assertEqual(ResumeMixin.resume_build(None, c), (expected, index))
        with self.assertRaises(ValueError):
            ResumeMixin.resume_build(None, dict(c, aligned=True))

    def test_simulator(self):
        app = QApplication.instance() or QApplication([])
        import geraeteschutz
        geraeteschutz.install()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, AXOLBEAM_NO_PROMPTS="1", AXOLBEAM_CONFIG=folder))
        self.run_simulation(app)

    def run_simulation(self, app):
        win = MainWindow()
        self.addCleanup(win.close)
        app.processEvents()
        drv = GrblDriver(SimTransport(GrblSim(time_scale=20, homing_seconds=0.1)))
        win.bridge.attach(drv, "sim")
        self.addCleanup(drv.disconnect)
        drv.connect()
        drv.home()
        drv.wait_idle(5)
        app.processEvents()
        win.laser.material.zauto.setChecked(False)
        win.laser.cap.setValue(20)
        win.laser.start_from.setCurrentIndex(win.laser.start_from.findData("absolute"))
        win.doc = drawing()
        win.doc.thickness_set = True
        win.prefs["marks_answer"] = "yes"
        win._marks_check = False
        result = win._generate()
        marks = [(20, 20), (110, 30), (25, 100)]
        lines = regmarks.marks_gcode(marks, 40) + result.lines
        plain = win._ckpt_prepare(drv, result.lines, 0, result, None, "plain")
        self.assertIsNone(getattr(plain, "placement", None))
        held = win._ckpt_prepare(drv, lines, 0, result, marks, "rectangle")
        bad = JobResult(lines_total=1, lines_acked=1, finished=True, aborted=True)
        win._marks_pending = (bad, held.placement)
        win._marks_finished(bad)
        self.assertFalse(win.doc.regmarks)

        def finish():
            job = drv.wait_job(10)
            self.assertTrue(job.finished, job)
            self.assertTrue(job.ends_off)
            drv.wait_idle(5)
            for _ in range(10):
                app.processEvents()
                drv.query_status()
                app.processEvents()
                if win._job_ok is job:
                    break
                time.sleep(.02)
            self.assertIs(win._job_ok, job)
            self.assertIsNone(checkpoint.load())

        with patch.object(win, "_pick_marks", return_value=[win._to_ws(p) for p in marks]), patch.object(win, "_warn") as warn:
            win.start_job()
            self.assertFalse(warn.called, warn.call_args)
            self.assertIsNotNone(drv._job, win.status_state.text())
        finish()
        self.assertEqual(win.doc.regmarks, marks)
        from axolbeam.gui.glas_widgets import FootBar
        from axolbeam.gui.texts import t
        foot = win.findChild(FootBar)
        foot.sync(force=True)
        self.assertEqual(foot.text.text(), t("alignment.save"))
        self.assertFalse(hasattr(foot, "b_recut"))

        # Only the enabled layer is cut, at its current position and with its current passes.
        win.doc.layer(0).output = False
        win.doc.shapes[1].translate(4, 8)
        result = win._generate()
        with patch.dict(os.environ, AXOLBEAM_NO_PROMPTS=""), patch.object(win, "_ask_alignment", return_value=True):
            win.start_job()
        wiz = win._resume_wiz
        self.addCleanup(wiz.close)
        self.assertEqual(wiz.i, 1)
        self.assertTrue(wiz.b_next.isEnabled())
        wiz._next()
        self.assertEqual(wiz.i, 3)
        c = wiz.cand
        self.assertIs(win._marks_source(), c)
        wiz._by_hand()
        self.assertTrue(win.resume_blockers(c, True)[0])
        win._set_fit(marks, [marks[0], marks[1], (90, 90)], c)
        self.assertIsNone(win._resume_fit)
        self.assertTrue(win.resume_blockers(c, True)[0])
        win._set_fit(marks, [(120 - x, y) for x, y in marks], c)
        self.assertIsNone(win._resume_fit)
        win.resume_marks_reset()
        win._set_fit(marks, [(x + 1000, y) for x, y in marks], c)
        with self.assertRaises(ValueError):
            win.resume_build(c, fit=win._resume_fit)
        win.resume_marks_reset()
        transform = dict(angle=7., t=(12., 5.))
        for i, m in enumerate(marks):
            win._resume_mark(i, regmarks.apply(transform, *m), c)
        fit = win._resume_fit
        self.assertIsNotNone(fit)
        wiz._next()
        self.assertEqual(wiz.i, 5)
        self.assertFalse(wiz.b_next.isEnabled())
        self.assertEqual(len(wiz.check_view.job), 8)
        wiz.review.setChecked(True)
        wiz._back()
        wiz._next()
        self.assertFalse(wiz.review.isChecked())
        self.assertFalse(wiz.b_next.isEnabled())
        wiz.review.setChecked(True)
        with patch.object(win.bridge, "spec", "changed"):
            self.assertTrue(win.resume_blockers(c, False, fit)[0])
        self.assertFalse(win.resume_blockers(c, False, fit)[0])
        self.assertTrue(wiz.b_next.isEnabled())
        with patch.object(win, "_ask_start", return_value=False) as ask:
            wiz._go()
            ask.assert_called_once()
            self.assertIs(c, win._aligned_job)
        wiz._go()
        self.assertFalse(wiz.isVisible())
        finish()
        actual = [m for m in parse_moves(win._resume_lines) if m.burning]
        expected = [m for m in parse_moves(result.lines) if m.burning]
        self.assertEqual(len(actual), 8)
        self.assertIsNone(win._aligned_job)
        self.assertFalse(win._job_is_rest)
        self.assertTrue(win.resume_blockers(c, False, fit)[0])
        for m, old in zip(actual, expected):
            x, y = regmarks.apply(transform, old.x1, old.y1)
            self.assertAlmostEqual(m.x1, x, delta=.001)
            self.assertAlmostEqual(m.y1, y, delta=.001)
