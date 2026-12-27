"""Dialogs of stage 7: Grid Array, Circular Array, Copy Along Path, Select Circles."""
from __future__ import annotations

from .dialog_actions import DialogActions
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QRadioButton, QSpinBox, QVBoxLayout)

from ..core import edit
from .number_field import ExactSpin
from .texts import bind, num, t
from .winfit import fit_resize


def _dsb(lo, hi, val, dec=3, suffix=" mm"):
    w = ExactSpin()
    w.setRange(lo, hi)
    w.setDecimals(dec)
    w.setValue(val)
    w.setSuffix(suffix)
    return w


class _Ghosts:
    """Live preview: dashed outlines of the copies on the work area."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.items = []

    def show(self, shapes):
        from .canvas import qtransform, shape_path
        self.clear()
        pen = QPen(QColor("#ffcc00"), 0)
        pen.setStyle(Qt.DashLine)
        for s in shapes[:2000]:
            it = self.canvas.scene().addPath(qtransform(s.xform).map(shape_path(s)), pen)
            it.setZValue(50)
            self.items.append(it)

    def clear(self):
        for it in self.items:
            self.canvas.scene().removeItem(it)
        self.items = []


class GridArrayDialog(QDialog):
    def __init__(self, shapes, canvas=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Grid / Array")
        self.shapes = shapes
        self.ghosts = _Ghosts(canvas) if canvas is not None else None
        b = edit.union_bounds(shapes)
        self.w0, self.h0 = b[2] - b[0], b[3] - b[1]
        f = QFormLayout(self)
        self.cols = QSpinBox(); self.cols.setRange(1, 500); self.cols.setValue(3)
        self.rows = QSpinBox(); self.rows.setRange(1, 500); self.rows.setValue(1)
        self.sx = _dsb(-1000, 1000, 5)
        self.sy = _dsb(-1000, 1000, 5)
        self.spacing = QComboBox()
        self.spacing.addItem("Rand zu Rand", False)
        self.spacing.addItem("Mitte zu Mitte", True)
        self.tw = _dsb(0, 10000, 0)
        self.th = _dsb(0, 10000, 0)
        self.col_shift = _dsb(-1000, 1000, 0)
        self.row_shift = _dsb(-1000, 1000, 0)
        self.reverse = QCheckBox("Reverse Direction")
        self.half = QCheckBox("Shift by half")
        self.mcols = QCheckBox("Mirror Alternate Columns")
        self.mrows = QCheckBox("Mirror Alternate Rows")
        self.rnd = QCheckBox("Random Orientation")
        self.seed = QSpinBox(); self.seed.setRange(0, 99999)
        self.group = QCheckBox("Group Results")
        self.select = QCheckBox("Select Results")
        self.select.setChecked(True)
        self.info = QLabel()
        for label, w in (("X Columns", self.cols), ("Y Rows", self.rows), ("X Spacing", self.sx),
                         ("Y Spacing", self.sy), ("Spacing", self.spacing), ("Total Width", self.tw),
                         ("Total Height", self.th), ("X Column Shift", self.col_shift),
                         ("Y Row Shift", self.row_shift), ("", self.reverse), ("", self.half), ("", self.mcols),
                         ("", self.mrows), ("", self.rnd), ("Seed", self.seed), ("", self.group), ("", self.select)):
            f.addRow(label, w)
        self.b_more = bind(QPushButton(), "array.more")
        self.b_more.setCheckable(True)
        f.insertRow(7, "", self.b_more)
        extra = (self.col_shift, self.row_shift, self.reverse, self.half, self.mcols, self.mrows, self.rnd, self.seed)

        def more(on):
            for w in extra:
                f.setRowVisible(w, on)
            fit_resize(self, self.width(), self.sizeHint().height())
        self.b_more.toggled.connect(more)
        for w in extra:
            f.setRowVisible(w, False)
        bind(self.seed, "array.seed_tip", "toolTip")
        self.seed.setEnabled(False)
        self.rnd.toggled.connect(self.seed.setEnabled)
        f.addRow("", self.info)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        for w in (self.cols, self.rows, self.sx, self.sy, self.col_shift, self.row_shift, self.seed):
            w.valueChanged.connect(self._update)
        for w in (self.reverse, self.half, self.mcols, self.mrows, self.rnd):
            w.toggled.connect(self._update)
        self.spacing.currentIndexChanged.connect(self._update)
        self.tw.editingFinished.connect(lambda: self._total(True))
        self.th.editingFinished.connect(lambda: self._total(False))
        self._update()

    def _steps(self):
        c2c = self.spacing.currentData()
        return (self.sx.value() if c2c else self.w0 + self.sx.value(),
                self.sy.value() if c2c else self.h0 + self.sy.value())

    def _total(self, width):
        """Typing a total size sets the spacing."""
        n = self.cols.value() if width else self.rows.value()
        if n < 2:
            return
        size = self.w0 if width else self.h0
        total = self.tw.value() if width else self.th.value()
        step = (total - size) / (n - 1)
        sp = self.sx if width else self.sy
        sp.setValue(step if self.spacing.currentData() else step - size)

    def params(self) -> dict:
        return dict(cols=self.cols.value(), rows=self.rows.value(), sx=self.sx.value(), sy=self.sy.value(),
                    center_to_center=bool(self.spacing.currentData()), col_shift=self.col_shift.value(),
                    row_shift=self.row_shift.value(), reverse=self.reverse.isChecked(), half=self.half.isChecked(),
                    mirror_cols=self.mcols.isChecked(), mirror_rows=self.mrows.isChecked(),
                    random_rot=self.rnd.isChecked(), seed=self.seed.value())

    def copies(self, group=False):
        import copy
        src = [copy.deepcopy(s) for s in self.shapes] if not group else self.shapes
        return edit.grid_array(src, group=group, **self.params())

    def _update(self, *_):
        stx, sty = self._steps()
        n = self.cols.value() * self.rows.value()
        tw = stx * (self.cols.value() - 1) + self.w0
        th = sty * (self.rows.value() - 1) + self.h0
        for w, v in ((self.tw, tw), (self.th, th)):
            w.blockSignals(True)
            w.setValue(max(0.0, v))
            w.blockSignals(False)
        self.info.setText(f"{n} Stück, gesamt {num(tw)} × {num(th)} mm")
        if self.ghosts:
            self.ghosts.show(self.copies())

    def done(self, r):
        if self.ghosts:
            self.ghosts.clear()
        super().done(r)


class CircularArrayDialog(QDialog):
    def __init__(self, shapes, last=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Circular Array")
        self.shapes, self.last = shapes, last
        b = edit.union_bounds(shapes)
        f = QFormLayout(self)
        self.count = QSpinBox(); self.count.setRange(2, 1000); self.count.setValue(6)
        self.center_mode = QComboBox()
        self.center_mode.addItem("Mittelpunkt X / Y", "xy")
        self.center_mode.addItem("Mitte der Auswahl", "sel")
        if last is not None:
            self.center_mode.addItem("Mitte der zuletzt gewählten Form", "last")
        self.cx = _dsb(-5000, 5000, (b[0] + b[2]) / 2)
        self.cy = _dsb(-5000, 5000, b[1] - 20)
        self.start = _dsb(-3600, 3600, 0, 2, " °")
        self.end = _dsb(-3600, 3600, 360, 2, " °")
        self.step = _dsb(-3600, 3600, 60, 3, " °")
        self.use_step = QCheckBox("Schritt statt Endwinkel")
        self.radius = _dsb(0, 5000, 0)
        self.radius.setToolTip("0 = Abstand wie jetzt; sonst wird der Mittelpunkt so gelegt, dass der Radius stimmt")
        self.rotate = QCheckBox("Objekte mitdrehen")
        self.rotate.setChecked(True)
        for label, w in (("Kopien (gesamt)", self.count), ("Mittelpunkt", self.center_mode), ("X", self.cx),
                         ("Y", self.cy), ("Startwinkel", self.start), ("Endwinkel", self.end), ("", self.use_step),
                         ("Schritt", self.step), ("Radius", self.radius), ("", self.rotate)):
            f.addRow(label, w)
        self.radius.setSpecialValueText(t("array.radius_keep"))
        self.center_mode.currentIndexChanged.connect(self._enable)
        self.use_step.toggled.connect(self._enable)
        self._enable()
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _enable(self, *_):
        """Only the fields that count can be used."""
        for w in (self.cx, self.cy):
            w.setEnabled(self.center_mode.currentData() == "xy")
        self.step.setEnabled(self.use_step.isChecked())
        self.end.setEnabled(not self.use_step.isChecked())

    def array_shapes(self):
        """What is copied: everything selected, except the centre shape in mode "last"."""
        if self.center_mode.currentData() == "last" and self.last is not None:
            return [s for s in self.shapes if s is not self.last]
        return list(self.shapes)

    def center(self):
        m = self.center_mode.currentData()
        if m == "sel":
            b = edit.union_bounds(self.array_shapes())
            return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if m == "last":
            b = self.last.bounds()
            return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return self.cx.value(), self.cy.value()

    def copies(self):
        import math
        c = self.center()
        shapes = self.array_shapes()
        if self.radius.value() > 0:
            b = edit.union_bounds(shapes)
            bc = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            d = math.dist(bc, c)
            if d > 1e-9:
                k = self.radius.value() / d
                c = (bc[0] - (bc[0] - c[0]) * k, bc[1] - (bc[1] - c[1]) * k)
        start = self.start.value()
        end = start + self.step.value() * (self.count.value() - 1) if self.use_step.isChecked() else self.end.value()
        out = edit.circular_array(shapes, self.count.value(), c, 0.0, end - start, self.rotate.isChecked())
        self._start_center = (start, c)
        if abs(start) > 1e-12:
            for s in out:
                self._place(s, start, c)
        return out

    def _place(self, s, ang, c):
        if self.rotate.isChecked():
            edit.apply_matrix(s, edit.rotation(ang, *c))
        else:
            import math
            b = s.bounds()
            bc = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            r = math.radians(ang)
            x, y = bc[0] - c[0], bc[1] - c[1]
            s.translate(c[0] + x * math.cos(r) - y * math.sin(r) - bc[0], c[1] + x * math.sin(r) + y * math.cos(r) - bc[1])

    def move_originals(self):
        """The originals are the first item of the array: they go to the start angle."""
        start, c = getattr(self, "_start_center", (0.0, None))
        if c is not None and abs(start) > 1e-12:
            for s in self.array_shapes():
                self._place(s, start, c)


class CopyAlongPathDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Copy Along Path")
        f = QFormLayout(self)
        row = QHBoxLayout()
        self.by_count = QRadioButton("Anzahl")
        self.by_count.setChecked(True)
        self.by_space = QRadioButton("Abstand")
        row.addWidget(self.by_count)
        row.addWidget(self.by_space)
        f.addRow(row)
        self.count = QSpinBox(); self.count.setRange(1, 5000); self.count.setValue(10)
        self.spacing = _dsb(0.1, 5000, 10)
        self.rotate = QCheckBox("Kopien mitdrehen")
        self.rotate.setChecked(True)
        f.addRow("Anzahl", self.count)
        f.addRow("Abstand", self.spacing)
        f.addRow("", self.rotate)
        self.spacing.setEnabled(False)
        self.by_space.toggled.connect(self.spacing.setEnabled)
        self.by_count.toggled.connect(self.count.setEnabled)
        f.addRow(QLabel("Der zuletzt gewählte Pfad ist die Bahn, die übrigen Formen werden kopiert."))
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def copies(self, shapes, path):
        if self.by_space.isChecked():
            return edit.copy_along_path(shapes, path, spacing=self.spacing.value(), rotate_objects=self.rotate.isChecked())
        return edit.copy_along_path(shapes, path, count=self.count.value(), rotate_objects=self.rotate.isChecked())


class SelectCirclesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select Circles")
        v = QVBoxLayout(self)
        f = QFormLayout()
        self.exact = QRadioButton("Genaue Größe")
        self.exact.setChecked(True)
        self.range = QRadioButton("Bereich")
        self.d = _dsb(0, 5000, 5)
        self.tol = _dsb(0, 100, 0.01)
        self.dmin = _dsb(0, 5000, 1)
        self.dmax = _dsb(0, 5000, 10)
        for w in (self.d, self.tol, self.dmin, self.dmax):
            w.setDecimals(3, fine=True)                 # a tolerance of 0.005 mm has to be seen
        f.addRow(self.exact)
        f.addRow("Durchmesser", self.d)
        f.addRow("Toleranz", self.tol)
        f.addRow(self.range)
        f.addRow("von", self.dmin)
        f.addRow("bis", self.dmax)
        for rb, ws in ((self.exact, (self.d, self.tol)), (self.range, (self.dmin, self.dmax))):
            for w in ws:
                w.setEnabled(rb.isChecked())
                rb.toggled.connect(w.setEnabled)
        v.addLayout(f)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def limits(self):
        if self.exact.isChecked():
            return self.d.value() - self.tol.value(), self.d.value() + self.tol.value()
        return self.dmin.value(), self.dmax.value()
