"""Numeric Edits bar (stage 7.1): XPos, YPos, lock, Width, Height, %-fields,
3x3 anchor, Rotate, corner radius and the mm / in switch. Fields take formulas
(100/3, 2in, sqrt(2)*10 ...); nonsense turns the field red and changes nothing."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QLabel, QLineEdit, QRadioButton,
                               QToolButton, QWidget)

from ..core.edit import evaluate

ANCHORS = [((0, 1), "↖"), ((0.5, 1), "↑"), ((1, 1), "↗"), ((0, 0.5), "←"), ((0.5, 0.5), "•"),
           ((1, 0.5), "→"), ((0, 0), "↙"), ((0.5, 0), "↓"), ((1, 0), "↘")]


class FormulaEdit(QLineEdit):
    """Number field with formulas and units. Emits applied(value in mm or plain
    number) on Enter; red on nonsense."""
    applied = Signal(float)

    def __init__(self, length=True, width=78, parent=None):
        super().__init__(parent)
        self.length = length          # a length (unit applies) or a plain number (%, degrees)
        self.positive = False         # width, height, percent: only values above 0
        self.unit_mm = 1.0
        self.decimals = 2             # shown, without zeros at the end; the exact value stays in _exact
        self._exact = None
        self.setFixedWidth(width)
        self.setAlignment(Qt.AlignRight)
        self.returnPressed.connect(self._apply)
        self._bad = False             # stays red until the text is changed
        self.editingFinished.connect(self._finished)
        self.textEdited.connect(self._clear_bad)

    def _finished(self):


        if self.isModified() and self.text().strip():
            from PySide6.QtWidgets import QApplication
            nxt = QApplication.focusWidget()          # with Tab the next field has the focus already
            self._apply()
            if isinstance(nxt, FormulaEdit) and nxt is not self:

                def back():
                    try:
                        if nxt.isEnabled() and nxt.isVisible() and QApplication.focusWidget() is not nxt:
                            nxt.setFocus(Qt.TabFocusReason)
                        if nxt.hasFocus():
                            nxt.selectAll()
                    except RuntimeError:
                        pass
                back()
                QTimer.singleShot(0, back)
        elif not self._bad:
            if self.isModified() and self._exact is not None:
                self.set_value(self._exact)       # left empty: what counts stands there again
            self.setStyleSheet("")

    def unfit(self) -> bool:
        """The text is no number the shape could have."""
        if self._bad or not self.isModified():
            return self._bad
        try:
            return self.value() <= 0 and self.positive
        except ValueError:
            return True

    def _clear_bad(self, *_):
        if self._bad:
            self._bad = False
            self.setStyleSheet("")

    def set_value(self, v: float | None):
        self._bad = False
        if v is None:
            # nothing selected: empty field showing zero greyed, as the reference shows zeros
            self.setText("")
            self._exact = None
            self.setPlaceholderText("0")
            return
        self._exact = v
        if self.length:
            v = v / self.unit_mm
        self.setText(self._shown(v))
        self.setStyleSheet("")

    def _shown(self, v: float) -> str:
        s = f"{v:.{self.decimals}f}".rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s

    def value(self) -> float:
        if self._exact is not None and not self.isModified():
            v = self._exact / (self.unit_mm if self.length else 1.0)
            if self.text() == self._shown(v):       # Enter in an untouched field changes nothing
                return self._exact
        return evaluate(self.text(), self.unit_mm if self.length else 1.0)

    def _apply(self):
        try:
            v = self.value()
            if self.positive and v <= 0:
                raise ValueError("muss größer 0 sein")
        except ValueError as e:
            self._bad = True
            self.setStyleSheet("background:#802020; color:white")
            self.setToolTip(str(e))
            return
        self._bad = False
        self.setStyleSheet("")
        self.setModified(False)
        self.applied.emit(v)


class AnchorMini(QWidget):
    """Glass look: the anchor choice as a miniature of the selected shape (cyan outline, dashed bounding box, nine
    tappable points). It only steers the nine radio buttons of the NumericBar (same state, same signals).
    Repaints only when the selection changes or on a click, never on a timer."""
    SIZE = 74
    MAX_POINTS = 600                    # polyline points kept for the miniature (cheap to paint)

    def __init__(self, bar, parent=None):
        super().__init__(parent)
        self.bar = bar
        self._outline: list = []        # [(points, closed)] in document mm, y up
        self._box = None                # (x0, y0, x1, y1) or None
        self._hover = None
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Bezugspunkt: Auf welche Stelle der Form sich X und Y beziehen.")

    def set_shape(self, box, outline=None):
        self._box = box
        self._outline = outline or []
        self.update()

    def _frame(self):
        """Square drawing area; the box is scaled into it, aspect kept."""
        m = 9.0
        s = self.SIZE - 2 * m
        if self._box is None:
            w, h = 1.0, 0.7                                   # neutral rectangle
            x0 = y0 = 0.0
        else:
            x0, y0 = self._box[0], self._box[1]
            w, h = max(self._box[2] - x0, 1e-9), max(self._box[3] - y0, 1e-9)
        k = s / max(w, h)
        pw, ph = w * k, h * k
        ox, oy = m + (s - pw) / 2, m + (s - ph) / 2
        return x0, y0, k, ox, oy, pw, ph

    def _pt(self, a):
        x0, y0, k, ox, oy, pw, ph = self._frame()
        return QPointF(ox + a[0] * pw, oy + (1 - a[1]) * ph)

    def paintEvent(self, _e):
        from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QBrush
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        x0, y0, k, ox, oy, pw, ph = self._frame()
        cyan = QColor(79, 209, 255)
        if self._box is not None and self._outline:
            path = QPainterPath()
            for pts, closed in self._outline:
                if len(pts) < 2:
                    continue
                path.moveTo(ox + (pts[0][0] - x0) * k, oy + ph - (pts[0][1] - y0) * k)
                for x, y in pts[1:]:
                    path.lineTo(ox + (x - x0) * k, oy + ph - (y - y0) * k)
                if closed:
                    path.closeSubpath()
            p.setPen(QPen(cyan, 1.3))
            p.setBrush(QColor(79, 209, 255, 26))
            p.drawPath(path)
        elif self._box is not None:
            p.setPen(QPen(cyan, 1.3))
            p.setBrush(QColor(79, 209, 255, 26))
            p.drawRect(QRectF(ox, oy, pw, ph))
        else:
            p.setPen(QPen(QColor(200, 228, 255, 110), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(ox, oy, pw, ph))
        pen = QPen(QColor(160, 220, 255, 150), 1.0, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(ox, oy, pw, ph))
        cur = self.bar.anchor()
        for a, _t in ANCHORS:
            c = self._pt(a)
            if a == cur:
                for r, al in ((7.0, 40), (5.5, 90)):
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(79, 209, 255, al))
                    p.drawEllipse(c, r, r)
                p.setBrush(QColor(238, 248, 255))
                p.drawEllipse(c, 3.0, 3.0)
            else:
                p.setPen(QPen(QColor(79, 209, 255, 220 if a == self._hover else 150), 1.0))
                p.setBrush(QColor(4, 7, 12, 200))
                p.drawEllipse(c, 2.4, 2.4)
        p.end()

    def _hit(self, pos):
        best, bd = None, 81.0                                  # within 9 px
        for a, _t in ANCHORS:
            c = self._pt(a)
            d = (c.x() - pos.x()) ** 2 + (c.y() - pos.y()) ** 2
            if d < bd:
                best, bd = a, d
        return best

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        if h != self._hover:
            self._hover = h
            self.update()

    def leaveEvent(self, _e):
        if self._hover is not None:
            self._hover = None
            self.update()

    def mousePressEvent(self, e):
        a = self._hit(e.position())
        if a is not None and e.button() == Qt.LeftButton:
            self.bar.anchor_btns[a].click()                    # same path as the old circles
            self.update()


class NumericBar(QWidget):
    edited = Signal(str, float)        # key (x, y, w, h, px, py, rot, cr), value in mm / % / degrees
    unitChanged = Signal(float)        # mm per unit

    def __init__(self, parent=None):
        super().__init__(parent)
        # two rows as in the familiar layout: XPos / YPos, lock, Width / Height, %, anchor, Rotate, unit
        g = QGridLayout(self)
        g.setContentsMargins(4, 1, 4, 1)
        g.setHorizontalSpacing(3)
        g.setVerticalSpacing(2)
        self.f = {}

        def add(key, label, row, col, length=True, width=78, unit=None):
            if label:
                lab = QLabel(label)
                lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                g.addWidget(lab, row, col)
            e = FormulaEdit(length, width)
            e.positive = key in ("w", "h", "px", "py")
            e.applied.connect(lambda v, k=key: self.edited.emit(k, v))
            self.f[key] = e
            g.addWidget(e, row, col + 1)
            if unit:
                u = QLabel(unit)
                g.addWidget(u, row, col + 2)
                self._unit_labels.append(u) if unit == "mm" else None
            return e

        self._unit_labels: list[QLabel] = []
        add("x", "XPos", 0, 0, unit="mm")
        add("y", "YPos", 1, 0, unit="mm")
        self.lock = QToolButton()
        self.lock.setCheckable(True)
        self.lock.setChecked(True)
        self.lock.setFixedSize(30, 40)
        self.lock.setIconSize(QSize(22, 22))
        self.lock.setToolTip("Seitenverhältnis sperren")
        self.lock.toggled.connect(self._lock_icon)
        self._lock_icon(True)
        g.addWidget(self.lock, 0, 3, 2, 1)
        g.setColumnMinimumWidth(3, 34)
        add("w", "Width", 0, 4, unit="mm")
        add("h", "Height", 1, 4, unit="mm")
        add("px", "", 0, 7, False, 70, "%").setToolTip("Breite in %")
        add("py", "", 1, 7, False, 70, "%").setToolTip("Höhe in %")
        for k in ("px", "py"):
            self.f[k].decimals = 3
        grid = QFrame()
        grid.setFrameShape(QFrame.StyledPanel)
        ga = QGridLayout(grid)
        ga.setContentsMargins(2, 2, 2, 2)
        ga.setSpacing(1)
        self.anchor_group = QButtonGroup(self)
        self.anchor_btns = {}
        for i, (a, txt) in enumerate(ANCHORS):
            b = QRadioButton()
            b.setToolTip("Bezugspunkt für Position, Größe und Drehen")
            self.anchor_group.addButton(b, i)
            self.anchor_btns[a] = b
            ga.addWidget(b, i // 3, i % 3)
        self.anchor_btns[(0.5, 0.5)].setChecked(True)
        g.addWidget(grid, 0, 10, 2, 1)
        self.anchor_grid = grid
        grid.hide()                                   # the circles only hold the state, the miniature is what one sees
        self.mini = AnchorMini(self)
        g.addWidget(self.mini, 0, 10, 2, 1)
        self.anchor_group.idClicked.connect(lambda *_: self.mini.update())
        add("rot", "Rotate", 0, 11, False, 62)
        add("cr", "Corner", 1, 11, True, 62).setToolTip("Eckenradius (nur Rechteck; negativ = ausgebissen)")
        # unit: mm / in; self.unit is the "in" choice (checked = inches)
        self.unit_mm_btn = QRadioButton("mm")
        self.unit = QRadioButton("in")
        ug = QButtonGroup(self)
        ug.addButton(self.unit_mm_btn)
        ug.addButton(self.unit)
        self.unit_mm_btn.setChecked(True)
        for b in (self.unit_mm_btn, self.unit):
            b.setToolTip("Einheit aller Längenfelder (gespeichert wird immer in mm)")
        g.addWidget(self.unit_mm_btn, 0, 13)
        g.addWidget(self.unit, 1, 13)
        self.unit.toggled.connect(self._unit)
        g.setColumnStretch(14, 1)            # the free width goes to the right: the fields stay close together
        self.set_box(None)

    def _lock_icon(self, on):
        from .theme import set_icon
        set_icon(self.lock, "lock" if on else "unlock")

    def anchor(self) -> tuple:
        for a, b in self.anchor_btns.items():
            if b.isChecked():
                return a
        return (0.5, 0.5)

    def set_anchor(self, a):
        self.anchor_btns[tuple(a)].setChecked(True)
        self.mini.update()

    def set_outline(self, box, shapes=None):
        """Shape miniature. One shape: its own outline; several: the box of the group."""
        outline = []
        if box is not None and shapes and len(shapes) == 1:
            try:
                total = 0
                for pts, closed in shapes[0].polylines(0.3):
                    total += len(pts)
                    outline.append((pts, closed))
                if total > AnchorMini.MAX_POINTS:            # thin out long outlines
                    step = -(-total // AnchorMini.MAX_POINTS)
                    outline = [(pts[::step] + ([pts[-1]] if (len(pts) - 1) % step else []), c) for pts, c in outline]
            except Exception:  # noqa: BLE001 - the miniature falls back to the box
                outline = []
        self.mini.set_shape(box, outline)

    def _unit(self, inch: bool):
        u = 25.4 if inch else 1.0
        for lab in self._unit_labels:
            lab.setText("in" if inch else "mm")
        for e in self.f.values():
            e.unit_mm = u
            e.decimals = 3 if inch else 2
        self.unitChanged.emit(u)

    @property
    def unit_mm(self) -> float:
        return 25.4 if self.unit.isChecked() else 1.0

    def set_box(self, b, corner=None):
        """Show the selection box b = (x0, y0, x1, y1) at the anchor; None = no selection."""
        on = b is not None
        for k, e in self.f.items():
            e.setEnabled(on if k != "cr" else corner is not None)
        self.lock.setEnabled(on)
        if not on:
            for e in self.f.values():
                e.set_value(None)
            return
        ax, ay = self.anchor()
        self.f["x"].set_value(b[0] + ax * (b[2] - b[0]))
        self.f["y"].set_value(b[1] + ay * (b[3] - b[1]))
        self.f["w"].set_value(b[2] - b[0])
        self.f["h"].set_value(b[3] - b[1])
        self.f["px"].set_value(100.0)
        self.f["py"].set_value(100.0)
        self.f["rot"].set_value(0.0)
        self.f["cr"].set_value(corner)
