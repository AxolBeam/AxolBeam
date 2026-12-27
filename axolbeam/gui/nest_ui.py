""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QComboBox

from .pattern_ui import WOOD
from .tool_window import Picture, ToolDialog, bind, ispin, on_change, smooth, spin, t

PLATE_LAYER = 30                # tool layer T1: a shape there can be the plate


def drawn_plates(shapes) -> list:
    """The closed outlines on T1. A single guide line there is no plate."""
    from ..core.nest import closed_shape
    return [s for s in shapes if s.layer == PLATE_LAYER and closed_shape(s)]


class NestPicture(Picture):
    """Loose parts slide close together on the plate; the distance shows as a gap, the margin as a dashed line."""

    PERIOD = 5.0
    REST = 0.75
    # loose place (x, y, angle) and packed place, on a plate 10 x 6
    PARTS = (("L", (1.6, 4.4, 25), (1.6, 1.7, 0)), ("L", (6.6, 1.3, -20), (2.9, 2.3, 180)),
             ("R", (4.3, 2.4, 15), (5.0, 1.2, 0)), ("R", (8.4, 4.6, -35), (5.0, 2.8, 0)),
             ("O", (4.5, 5.0, 0), (7.4, 1.5, 0)), ("O", (1.5, 1.2, 0), (7.4, 3.7, 0)))

    def __init__(self, dlg):
        super().__init__(170, dlg)
        self.dlg = dlg

    def draw(self, p, r, pal):
        d = self.dlg
        size = d.plate_size()
        ratio = min(2.4, max(0.8, size[0] / max(1e-6, size[1]))) if size else 1.6
        h = min(r.height() - 20, r.width() / ratio)
        plate = QRectF(r.center().x() - h * ratio / 2, r.top(), h * ratio, h)
        p.setPen(QPen(pal["edge"], 1.5))
        p.setBrush(WOOD)
        p.drawRect(plate)
        if d.margin.value() > 0:
            p.setPen(QPen(pal["ground"].darker(), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(plate.adjusted(7, 7, -7, -7))
        p.setPen(pal["soft"])
        p.drawText(QRectF(r.left(), plate.bottom() + 3, r.width(), 17), Qt.AlignCenter,
                   f"{size[0]:g} × {size[1]:g} mm" if size else t("nest.plate.none"))
        u = self.phase
        go = smooth((u - 0.15) / 0.35) if u < 0.9 else 1 - smooth((u - 0.9) / 0.1)
        k = min(plate.width() / 10, plate.height() / 6)
        gap = 0.04 + min(0.22, d.spacing.value() * 0.03)
        p.save()
        p.translate(plate.center().x() - 5 * k, plate.center().y() - 3 * k)
        p.scale(k, k)
        turn = d.rot.currentData() != 1
        for kind, a, b in self.PARTS:
            p.save()
            p.translate(a[0] + (b[0] - a[0]) * go, a[1] + (b[1] - a[1]) * go)
            if turn:
                p.rotate(a[2] + (b[2] - a[2]) * go)
            p.scale(1 - gap, 1 - gap)
            path = QPainterPath()
            if kind == "L":
                path.addPolygon([QPointF(*q) for q in ((-1, -1.3), (-0.1, -1.3), (-0.1, 0.4), (1, 0.4), (1, 1.3), (-1, 1.3))])
                path.closeSubpath()
            elif kind == "R":
                path.addRect(QRectF(-0.95, -0.7, 1.9, 1.4))
            else:
                path.addEllipse(QPointF(0, 0), 1.05, 1.05)
            fill = pal["accent"].darker(150)
            fill.setAlpha(150)
            p.setBrush(fill)
            pen = QPen(pal["accent"].darker(170), 2)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawPath(path)
            p.restore()
        p.restore()


class NestDialog(ToolDialog):
    WIDTH = 480

    def __init__(self, win):
        super().__init__(win, "nest")
        self.plate = QComboBox()
        for k in ("work", "a3", "a4", "own", "t1"):
            self.plate.addItem("", k)
        self.pw, self.ph = spin(1, 5000, 420, 1, " mm"), spin(1, 5000, 297, 1, " mm")
        self.px, self.py = spin(-5000, 5000, 0, 1, " mm"), spin(-5000, 5000, 0, 1, " mm")
        self.spacing, self.margin = spin(0, 50, 2.0, 2, " mm"), spin(0, 100, 0.0, 1, " mm")
        self.rot = QComboBox()
        for v in (1, 2, 4, 8, 0):
            self.rot.addItem("", v)
        self.rot.setCurrentIndex(2)
        self.inner = QCheckBox()
        bind(self.inner, "nest.inner")
        self.inner.setChecked(True)
        self.secs = ispin(1, 600, 10)
        self.secs.setSuffix(" s")
        self.picture = NestPicture(self)
        self.body.addWidget(self.picture)
        f = self.main = self.form()
        f.row("nest.plate", self.plate)
        f.row("nest.width", self.pw)
        f.row("nest.height", self.ph)
        f.row("nest.spacing", self.spacing)
        f.row("nest.rot", self.rot)
        g = self.more_form = self.form(self.more().body)
        g.row("nest.margin", self.margin)
        g.row("nest.x", self.px)
        g.row("nest.y", self.py)
        g.row("nest.secs", self.secs, "nest.secs.tip")
        g.row("", self.inner, "nest.inner.tip")
        self.footer(primary=("nest.go", self.accept))
        self._names()
        on_change(self, self._names)
        for w in (self.pw, self.ph, self.spacing, self.margin):
            w.valueChanged.connect(self.picture.update)
        self.plate.currentIndexChanged.connect(self._plate)
        if drawn_plates(win.doc.shapes):                                # drawn it, so it is meant
            self.plate.setCurrentIndex(self.plate.findData("t1"))
        self._plate()

    def _names(self):
        for i in range(self.plate.count()):
            self.plate.setItemText(i, t("nest.plate." + self.plate.itemData(i)))
        for i in range(self.rot.count()):
            self.rot.setItemText(i, t(f"nest.rot.{self.rot.itemData(i)}"))

    def _plate(self, *_):
        k = self.plate.currentData()
        doc = self.win.doc
        if k == "work":
            self.pw.setValue(doc.width)
            self.ph.setValue(doc.height)
            self.px.setValue(0)
            self.py.setValue(0)
        elif k in ("a3", "a4"):
            self.pw.setValue(420 if k == "a3" else 297)
            self.ph.setValue(297 if k == "a3" else 210)
        for w in (self.pw, self.ph):
            self.main.show_row(w, k == "own")
        for w in (self.px, self.py):
            self.more_form.show_row(w, k in ("own", "a3", "a4"))
        ok = self.plate_rect() is not None              # said here, not only after the click
        self.b_main.setEnabled(ok)
        self.say("" if ok else t("nest.plate.missing"), "warn")
        self.picture.update()
        if self.isVisible():
            self.fit()

    def plate_rect(self):
        k = self.plate.currentData()
        if k == "t1":
            t1 = drawn_plates(self.win.doc.shapes)
            sel = drawn_plates(self.win.canvas.selected_shapes())
            t1 = sel or t1                                             # the selected T1 shape wins
            if t1:
                return self.win.doc.bounds(t1[:1] if sel else t1)
            return None
        x, y = self.px.value(), self.py.value()
        return (x, y, x + self.pw.value(), y + self.ph.value())

    def plate_size(self):
        b = self.plate_rect()
        return (round(b[2] - b[0], 1), round(b[3] - b[1], 1)) if b else None
