"""An offline drawing and registration exercise. No machine, controller or camera required."""
from pathlib import Path
import math

import cv2
import numpy as np
from laserwerk.core import regmarks
from laserwerk.core.document import Document

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/Rosette.lwk"
if not SAMPLE.is_file():
    SAMPLE = ROOT / "docs/beta-preview/examples/Rosette.lwk"


def test_first_drawing(tmp_path):
    doc = Document.load(str(SAMPLE))
    assert len(doc.shapes) == 123 and set(doc.layers) == {3, 8}
    assert not doc.regmarks and not doc.thickness_set
    assert all(not x.max_power and not x.min_power for x in doc.layers.values())
    for item in doc.shapes:
        a, b, c, d, x, y = item.xform
        item.xform = a, b, c, d, x + 5, y
    copy = str(tmp_path / "flower.lwk")
    doc.save(copy)
    assert Document.load(copy).to_json() == doc.to_json()


def example_scene():
    """A synthetic board and the three registration marks chosen in this example."""
    original = [(55, 62), (305, 74), (290, 268)]
    change = {"angle": -7., "t": (21., 40.)}
    ppm = 5
    image = np.full((340 * ppm, 400 * ppm, 3), (18, 38, 53), np.uint8)

    def xy(x, y):
        u, v = regmarks.apply(change, x, y)
        return round(u * ppm), round((340 - v) * ppm)

    corners = [xy(32, 30), xy(328, 30), xy(328, 290), xy(32, 290)]
    cv2.fillConvexPoly(image, np.array(corners), (226, 186, 136))
    doc = Document.load(str(SAMPLE))
    lines = []
    for shape in doc.shapes:
        a, b, c, d, x, y = shape.xform
        points = []
        for i in range(49):
            u = shape.params["rx"] * math.cos(math.tau * i / 48)
            v = shape.params["ry"] * math.sin(math.tau * i / 48)
            points.append((x + a*u + c*v, y + b*u + d*v))
        lines.extend((*p, *q) for p, q in zip(points, points[1:]))
        if shape.layer == 3:
            cv2.polylines(image, [np.array([xy(*p) for p in points])], True, (90, 50, 23), 1, cv2.LINE_AA)
    for x, y in original:
        cv2.line(image, xy(x-2, y), xy(x+2, y), (35, 20, 12), 2)
        cv2.line(image, xy(x, y-2), xy(x, y+2), (35, 20, 12), 2)
    return original, change, image, ppm, lines


def measure(original, change, image, ppm):
    overview = regmarks.find_marks(image, ppm, 340, original)
    assert overview["ok"], overview.get("why")
    measured = []
    for (x, y), guess in zip(original, overview["points"]):
        def px(u, v):
            a, b = regmarks.apply(change, u, v)
            return round(200 + (a - guess[0])*20), round(150 - (b - guess[1])*20)
        closeup = np.full((300, 400), 190, np.uint8)
        cv2.line(closeup, px(x-2, y), px(x+2, y), 30, 5)
        cv2.line(closeup, px(x, y-2), px(x, y+2), 30, 5)
        hit = regmarks.find_cross_in_head_image(closeup, .05)
        assert hit is not None
        measured.append((guess[0] + (hit[0]-200)/20, guess[1] - (hit[1]-150)/20))
    return measured


def test_registration_review():
    original, change, image, ppm, lines = example_scene()
    measured = measure(original, change, image, ppm)
    fit, why, _ = regmarks.locate(original, measured, [(a, b) for a, b, _, _ in lines])
    assert fit and not why
    for p in original + [(180, 160)]:
        assert math.dist(regmarks.apply(change, *p), regmarks.apply(fit, *p)) < .1
    assert regmarks.locate(original[:1], measured[:1])[0] is None
    assert regmarks.locate(original, measured[:-1] + [(0, 0)])[0] is None


def test_first_run_in_editor(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog
    from PySide6.QtCore import Qt, QPoint, QPointF
    from PySide6.QtTest import QTest
    from laserwerk.gui import theme
    from laserwerk.gui.main_window import MainWindow
    from laserwerk.gui.glas_cards import LayerRow

    monkeypatch.setenv("LASERWERK_NO_PROMPTS", "1")
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    win = MainWindow()
    try:
        win.set_language("en", persist=False)
        win.resize(1510, 960)
        win.show()
        win.open_path(str(SAMPLE))
        app.processEvents()
        assert win.drv_now() is None
        for visible in (False, True):
            for _ in range(50):
                row = next((r for r in win.findChildren(LayerRow) if r.idx == 8 and r.isVisible()), None)
                if row is not None:
                    break
                QTest.qWait(20)
            assert row is not None
            row.t_eye.click()
            app.processEvents()
            assert win.doc.layer(8).show == visible and win.doc.layer(3).show
        win.a_selall.trigger()
        app.processEvents()
        assert len(win.canvas.selected_shapes()) == 123
        start = win.canvas.mapFromScene(QPointF(276, 160))
        view = win.canvas.viewport()
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(view, start + QPoint(12, 0), 12)
        QTest.mouseMove(view, start + QPoint(25, 0), 12)
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, start + QPoint(25, 0))
        app.processEvents()
        dest = str(tmp_path / "copy.lwk")
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (dest, ""))
        assert win.save_as()
        win.open_path(dest)
        before = Document.load(str(SAMPLE))
        assert len(win.doc.shapes) == len(before.shapes)
        dx = [s.xform[4] - p.xform[4] for s, p in zip(win.doc.shapes, before.shapes)]
        assert min(dx) > 0 and max(dx) - min(dx) < .001
        assert win.drv_now() is None
    finally:
        win.hide()
        win.deleteLater()
        app.processEvents()
