"""Cross-process test of registered projects. All machine traffic stays in GrblSim."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axolbeam.core.document import Document, Shape
from axolbeam.core.device import DeviceProfile
from axolbeam.core.gcode import generate, GcodeOptions
from axolbeam.core import regmarks, workpiece
from axolbeam.core.estimate import parse_moves


MARKS = [(20, 20), (110, 30), (25, 100)]
CHANGE = dict(angle=7., t=(12., 5.))


def sample():
    doc = Document(thickness_set=True)
    layer = doc.layer(0)
    layer.action, layer.max_power, layer.speed = "cut", 5, 2000
    doc.add(Shape("rect", 0, (1, 0, 0, 1, 40, 60), dict(w=12, h=8)))
    return doc


def red_circle(doc):
    layer = doc.layer(2)
    layer.action, layer.max_power, layer.speed = "cut", 5, 2000
    return doc.add(Shape("ellipse", 2, (1, 0, 0, 1, 90, 75), dict(rx=5, ry=5)))


def registered():
    doc = sample()
    opts = GcodeOptions(device=DeviceProfile(), start_from="current", current_pos=(45, 50))
    offset = generate(doc, opts).offset
    doc.regmarks = MARKS.copy()
    doc.workpiece = workpiece.placement(MARKS, opts.device, offset)
    return doc, opts, offset


class Workpiece(unittest.TestCase):
    def test_roundtrip(self):
        doc, opts, offset = registered()
        with tempfile.TemporaryDirectory() as folder:
            for ext in (".axb", ".lwk", ".AXb", ".lwpkg"):
                path = str(Path(folder) / ("sample" + ext))
                doc.save(path)
                saved = json.loads(Path(path).read_text(encoding="utf-8"))
                self.assertEqual(set(saved["workpiece"]), {"version", "frame", "marks", "offset", "registration"})
                loaded = Document.load(path)
                self.assertEqual(loaded.regmarks, MARKS)
                red_circle(loaded)
                loaded.layer(0).output = False
                fresh = GcodeOptions(device=opts.device, start_from="current", current_pos=(125, 70))
                fresh.registered_offset = workpiece.drawing_offset(loaded, fresh)
                r = generate(loaded, fresh)
                self.assertEqual(r.offset, offset)
                for m in parse_moves(r.lines):
                    if m.burning:
                        self.assertAlmostEqual(math.dist((m.x1, m.y1), (90+offset[0], 75+offset[1])), 5, delta=.002)

    def test_isolation(self):
        doc, opts, offset = registered()
        doc.switch_page(doc.add_page(copy_current=True))
        self.assertFalse(doc.regmarks or doc.workpiece)
        doc = Document.from_json(doc.to_json())
        doc.switch_page(0)
        self.assertEqual(doc.regmarks, MARKS)
        self.assertEqual(workpiece.drawing_offset(doc, opts), offset)

    def test_older_projects(self):
        doc, opts, offset = registered()
        old = dict(doc.workpiece, version=1, cut={"shapes": ["discard"]}, known=["past"])
        old["registration"] = workpiece._checksum(old)
        doc.workpiece = old
        loaded = Document.from_json(doc.to_json())
        self.assertNotIn("cut", loaded.workpiece)
        self.assertNotIn("known", loaded.workpiece)
        self.assertEqual(workpiece.drawing_offset(loaded, opts), offset)
        doc.workpiece = {}
        legacy = Document.from_json(doc.to_json())
        with self.assertRaisesRegex(workpiece.RegistrationError, "alignment.absolute"):
            workpiece.drawing_offset(legacy, opts)
        opts.start_from = "absolute"
        self.assertEqual(workpiece.drawing_offset(legacy, opts), (0, 0))

    def test_reject_damaged_project(self):
        doc, opts, _ = registered()
        for key, value in (("marks", [[0, 0]]), ("offset", [2, 5])):
            changed = Document.from_json(doc.to_json())
            changed.workpiece[key] = value
            with self.assertRaisesRegex(workpiece.RegistrationError, "alignment.invalid"):
                workpiece.drawing_offset(changed, opts)
        broken = json.loads(doc.to_json())
        broken["regmarks"] = None
        loaded = Document.from_json(json.dumps(broken))
        with self.assertRaisesRegex(workpiece.RegistrationError, "alignment.invalid"):
            workpiece.drawing_offset(loaded, opts)
        opts.device.width += 1
        with self.assertRaisesRegex(workpiece.RegistrationError, "alignment.frame"):
            workpiece.drawing_offset(doc, opts)

    def test_native_formats(self):
        from axolbeam.core.formats import FileFormat, index_formats
        from axolbeam.gui.main_window import _file_filter
        for ext in (".axb", ".lwk"):
            self.assertIn("*" + ext, _file_filter())
            with self.assertRaises(ValueError):
                index_formats([FileFormat("Example", (ext,), Document.load)])

    def test_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            for stage in ("first", "red", "black", "engrave", "no"):
                env = dict(os.environ, AXOLBEAM_CONFIG=str(Path(temp) / stage),
                           AXOLBEAM_NO_PROMPTS="1", QT_QPA_PLATFORM="offscreen")
                process = subprocess.run([sys.executable, str(Path(__file__).resolve()), stage, temp],
                                         env=env, capture_output=True, timeout=50)
                self.assertEqual(process.returncode, 0, (stage, process.stdout, process.stderr))
                self.assertIn(b"PASS", process.stdout)


def simulation(stage, folder):
    import geraeteschutz
    geraeteschutz.install()
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from axolbeam.grbl.driver import GrblDriver
    from axolbeam.grbl.sim import GrblSim
    from axolbeam.transport import SimTransport
    from axolbeam.gui.main_window import MainWindow
    from PySide6.QtCore import QTimer
    from axolbeam.gui.texts import t
    from axolbeam.core import checkpoint

    Path(os.environ["AXOLBEAM_CONFIG"]).mkdir()
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, os.environ["AXOLBEAM_CONFIG"])
    app = QApplication([])
    win = MainWindow()
    app.processEvents()
    drv = GrblDriver(SimTransport(GrblSim(time_scale=20, homing_seconds=0.1)))
    win.bridge.attach(drv, "sim")

    def finish():
        job = drv.wait_job(10)
        assert job and job.finished and job.ends_off and not job.errors, job
        drv.wait_idle(5)
        for _ in range(25):
            app.processEvents()
            drv.query_status()
            app.processEvents()
            if win._job_ok is job:
                break
            time.sleep(.025)
        assert win._job_ok is job
        assert checkpoint.load() is None

    def start_with(answer):
        # Exercise the actual modal question. Never permit a second mark-placement dialog.
        seen, details = [], []

        def respond():
            box = app.activeModalWidget()
            if isinstance(box, QMessageBox):
                seen.append(box.text())
                details.append(box.informativeText())
                for b in box.buttons():
                    if b.text() == t(answer):
                        b.click()
                        return
                box.reject()

        QTimer.singleShot(0, respond)
        with patch.dict(os.environ, AXOLBEAM_NO_PROMPTS=""), patch.object(win, "_warn") as warn, \
                patch.object(win, "_pick_marks", side_effect=AssertionError("unexpected new marks")):
            win.start_job()
            assert not warn.called, warn.call_args
        assert seen == [t("alignment.question")], seen
        return details[0]

    try:
        drv.connect()
        drv.home()
        drv.wait_idle(5)
        app.processEvents()
        win.laser.material.zauto.setChecked(False)
        win.laser.cap.setValue(20)
        win.laser.start_from.setCurrentIndex(win.laser.start_from.findData("absolute"))
        base = folder / "marked"
        if stage == "first":
            win._replace_doc(sample())
            win.prefs["marks_answer"] = "yes"
            win._marks_check = False
            with patch.object(win, "_pick_marks", return_value=[win._to_ws(p) for p in MARKS]):
                win.start_job()
            finish()
            assert win.dirty and win.doc.regmarks == MARKS
            assert win.doc.workpiece["version"] == 2
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(base), "AxolBeam (*.lwk)")):
                assert win.save_as() and win.path == str(base.with_suffix(".lwk"))
        else:
            path = base.with_suffix(".lwk" if stage == "red" else ".axb")
            with patch.dict(os.environ, AXOLBEAM_NO_PROMPTS=""), \
                    patch.object(win, "_ask_alignment", side_effect=AssertionError("asked on open")):
                win.open_path(str(path))
            assert win.path == str(path) and win.doc.regmarks == MARKS
            assert not app.activeModalWidget() and drv._job is None and not win._resume_fit
            win.prefs["marks_answer"] = "yes"
            if stage == "red":
                win.snapshot("Circle")
                red_circle(win.doc)
                win.doc.layer(0).show = False
                assert win.doc.layer(0).color == "#000000" and win.doc.layer(2).color == "#ff0000"
                assert "C00" in start_with("common.cancel")
                win.doc.layer(0).output = False
                assert "C00" not in start_with("common.cancel")
                assert drv._job is None and win._aligned_job is None
            elif stage == "black":
                win.doc.layer(0).output = win.doc.layer(0).show = True
                win.doc.layer(2).output = False
                win.doc.shapes[0].translate(4, 8)
                win.doc.layer(0).passes = 2
            elif stage == "engrave":
                win.doc.layer(0).output = True
                win.doc.layer(2).action = "engrave"
                win.doc.layer(2).mode = "fill"
                win.laser.only_selected.setChecked(True)
                win.canvas.select_ids([win.doc.shapes[1].id])
            expected = [m for m in parse_moves(win._generate().lines) if m.burning]
            if stage == "no":
                win.doc._thickness_asked = True
                with patch.object(drv, "start_job", wraps=drv.start_job) as sent:
                    start_with("alignment.no")
                    finish()
                    sent.assert_called_once()
                    actual = [m for m in parse_moves(sent.call_args.args[0]) if m.burning]
                assert [(m.x1, m.y1) for m in actual] == [(m.x1, m.y1) for m in expected]
                assert win.doc.regmarks == MARKS and not win._resume_fit
                return

            start_with("alignment.yes")
            wizard = win._resume_wiz
            assert wizard and wizard.isVisible() and wizard.i == 1
            assert drv._job is None and not win._resume_fit
            assert wizard.b_next.isEnabled()
            wizard._next()
            assert wizard.i == 3
            wizard._by_hand()
            for i, pos in enumerate(MARKS):
                win._resume_mark(i, regmarks.apply(CHANGE, *pos), wizard.cand)
            wizard._next()
            assert wizard.i == 5 and not wizard.b_next.isEnabled()
            assert len(wizard.check_view.job) == len(expected)
            wizard.review.click()
            assert wizard.b_next.isEnabled(), wizard.msg.text()
            if stage == "red":
                win.doc.layer(0).output = True
                assert win.resume_blockers(wizard.cand, False, win._resume_fit)[0]
                win.doc.layer(0).output = False
            if stage == "engrave":
                win.canvas.select_ids([win.doc.shapes[0].id])
                assert win.resume_blockers(wizard.cand, False, win._resume_fit)[0]
                win.canvas.select_ids([win.doc.shapes[1].id])
            with patch.object(drv, "start_job", wraps=drv.start_job) as sent:
                wizard._go()
                finish()
                sent.assert_called_once()
                moves = [m for m in parse_moves(sent.call_args.args[0]) if m.burning]
            assert len(moves) == len(expected) > 0
            for m, old in zip(moves, expected):
                assert math.dist((m.x1, m.y1), regmarks.apply(CHANGE, old.x1, old.y1)) < .002
            assert win.doc.regmarks == MARKS and not win._resume_fit
            if stage == "red":
                center = regmarks.apply(CHANGE, 90, 75)
                assert len(moves) > 8
                for m in moves:
                    assert abs(math.dist((m.x1, m.y1), center) - 5) < .003
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(base), "AxolBeam (*.axb)")):
                    assert win.save_as() and win.path == str(base.with_suffix(".axb"))
                assert len(Document.load(str(path)).shapes) == 1
            elif stage == "black":
                assert len(moves) == 8
                assert all(38 <= m.x1 <= 50 and 64 <= m.y1 <= 72 for m in expected)
            elif stage == "engrave":
                assert len(moves) > 20
                assert all(84 <= m.x1 <= 96 and 69 <= m.y1 <= 81 for m in expected)
                win.new_doc()
                assert not win.doc.regmarks and not win.doc.workpiece
    finally:
        drv.disconnect()
        win.close()

if __name__ == "__main__":
    simulation(sys.argv[1], Path(sys.argv[2]))
    print("PASS", sys.argv[1])
