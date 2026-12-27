"""Parts the assistants share: the big step line, the burn values (own numbers or from the material library),
the bed map with movable marks, and the watch over a running burn job (a step is only done when the job is)."""
from __future__ import annotations
import math

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import last_values
from .number_field import ExactSpin
from .setup_wizard_parts import ground, palette, tr
from .texts import t


class BigSteps(QWidget):
    """Numbered circles with names, joined by a line: done (tick), current (filled), still to come."""

    def __init__(self, names, parent=None):
        super().__init__(parent)
        self.names = list(names)
        self.index = 0
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(58)

    def set_index(self, i: int) -> None:
        self.index = i
        self.update()

    def sizeHint(self):
        return QSize(420, 58)

    def paintEvent(self, _e):
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = len(self.names)
        cell = self.width() / max(1, n)
        y = 18.0
        for i in range(n - 1):
            p.setPen(QPen(pal["ok"] if i < self.index else pal["soft"], 2))
            p.drawLine(QPointF(cell * (i + 0.5) + 16, y), QPointF(cell * (i + 1.5) - 16, y))
        f = p.font()
        for i, name in enumerate(self.names):
            c = QPointF(cell * (i + 0.5), y)
            col = pal["ok"] if i < self.index else pal["accent"] if i == self.index else pal["soft"]
            p.setPen(QPen(col, 2))
            p.setBrush(col if i == self.index else Qt.NoBrush)
            p.drawEllipse(c, 13, 13)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#0b1220") if i == self.index else col)
            p.drawText(QRectF(c.x() - 13, y - 13, 26, 26), Qt.AlignCenter, "✓" if i < self.index else str(i + 1))
            f.setBold(i == self.index)
            p.setFont(f)
            p.setPen(pal["text"] if i == self.index else pal["soft"])
            p.drawText(QRectF(cell * i, 36, cell, 20), Qt.AlignCenter,
                       p.fontMetrics().elidedText(tr(name), Qt.ElideRight, int(cell) - 4))
        p.end()


class BurnValues(QWidget):
    ""

    START = (6000.0, 15.0)
    last: dict[str, tuple[float, float]] = {}

    def __init__(self, host, parent=None, *, job_marks=None):
        super().__init__(parent)
        self._job_marks = job_marks is not None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self._host = host
        self.pick = QComboBox()
        self.pick.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pick.setMinimumContentsLength(18)
        self.speed, self.power = ExactSpin(), ExactSpin()
        self.speed.setRange(60, 60000)
        self.speed.setDecimals(2)
        self.speed.setSingleStep(100)
        self.speed.setSuffix(" mm/min")
        self.power.setRange(1, 100)
        self.power.setDecimals(2)
        self.power.setSuffix(" %")
        self.dev_name = None
        self._write = QTimer(self)                  # once per pause in typing, not for every digit
        self._write.setSingleShot(True)
        self._write.setInterval(400)
        self._write.timeout.connect(self._save)
        if job_marks is not None:
            # Job marks have their own remembered values. Never import the last calibration power.
            power, speed = job_marks
            self.speed.setRange(30, 20000)
            self.power.setRange(0.1, 100)
            self.speed.setValue(speed)
            self.power.setValue(power)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        self.library_label = QLabel(t("burn.library"))
        g.addWidget(self.library_label, 0, 0)
        g.addWidget(self.pick, 0, 1)
        for r, (text, w) in enumerate([(t("burn.speed"), self.speed), (t("burn.power"), self.power)], 1):
            g.addWidget(QLabel(text), r, 0)
            g.addWidget(w, r, 1)
        g.setColumnStretch(2, 1)
        v.addLayout(g)
        if self._job_marks:
            self._library(getattr(getattr(host, "device", None), "name", ""))
        else:
            self.for_device(getattr(host, "device", None))
        self.pick.currentIndexChanged.connect(self._picked)
        for s in (self.speed, self.power):
            s.valueChanged.connect(self._typed)

    def _library(self, name):
        self.entries = self.library_entries(self._host, name)
        self.pick.blockSignals(True)
        self.pick.clear()
        self.pick.addItem(t("burn.type"))
        for e in self.entries:
            self.pick.addItem(f"{e.material}: {e.title()}")
        self.pick.blockSignals(False)
        for widget in (self.library_label, self.pick):
            widget.setVisible(bool(self.entries))

    def for_device(self, dev) -> None:
        """Show the values last used with this laser, else careful ones within its speed."""
        name = str(getattr(dev, "name", "") or "")
        if name == self.dev_name:
            return
        self._save()                                # still belongs to the laser before
        self.dev_name = name
        self._library(name)
        if name not in self.last:
            kept = last_values.last(name, "marks", ((60.0, 60000.0), (1.0, 100.0)))
            if kept is not None:
                BurnValues.last[name] = kept
        tops = [float(t) for t in (getattr(dev, "max_speed_x", 0), getattr(dev, "max_speed_y", 0)) if t]
        speed, power = self.last.get(name) or (min([self.START[0], *tops]), self.START[1])
        for s, val in ((self.speed, speed), (self.power, power)):
            s.blockSignals(True)
            s.setValue(val)
            s.blockSignals(False)

    def cap(self, top) -> None:
        ""
        if not top:
            return
        top = float(math.floor(float(top)))         # the field holds whole numbers: never round up over the limit
        if top < 1:
            return
        self.speed.setMinimum(min(self.speed.minimum(), top))
        if self.speed.value() > top:
            self.speed.blockSignals(True)
            self.speed.setValue(top)
            self.speed.blockSignals(False)
            if (self.dev_name or "") in BurnValues.last:
                self._keep()

    @staticmethod
    def library_entries(host, name=None) -> list:
        lib = getattr(host, "matlib", None)
        dev = (getattr(getattr(host, "device", None), "name", "") if name is None else name) or ""
        return [e for e in getattr(lib, "entries", [])
                if (e.device or "") in ("", dev) and e.values.get("action") in ("score", "engrave")
                and float(e.values.get("speed") or 0) > 0 and float(e.values.get("max_power") or 0) > 0]

    def _picked(self, i: int) -> None:
        if i <= 0:
            return
        v = self.entries[i - 1].values
        for s, val in ((self.speed, v["speed"]), (self.power, v["max_power"])):
            s.blockSignals(True)
            s.setValue(float(val))
            s.blockSignals(False)
        self._keep()

    def _typed(self, *_a) -> None:
        self.pick.setCurrentIndex(0)
        self._keep()

    def _keep(self) -> None:
        if self._job_marks or not self.dev_name:
            return
        BurnValues.last[self.dev_name or ""] = self.values()
        self._write.start()

    def _save(self) -> None:
        if self._write.isActive() or self.sender() is self._write:
            self._write.stop()
            last_values.keep(self.dev_name or "", "marks", *self.values())

    def hideEvent(self, e):
        super().hideEvent(e)
        self._save()                                # the window closes: nothing waits any more

    def values(self) -> tuple[float, float]:
        """(speed mm/min, power %)"""
        return float(self.speed.value()), float(self.power.value())


class JobWatch(QObject):
    """Follows the job that was just started: progress(percent), then ended(ok). ok only when the controller
    worked through all of it (review F15: started is not finished)."""

    progress = Signal(int)
    ended = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drv = None
        self._job = None
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.poll)

    @property
    def running(self) -> bool:
        return self._drv is not None

    def start(self, driver) -> bool:
        if driver is None:
            return False
        self._drv, self._job = driver, getattr(driver, "_job", None)
        self._timer.start()
        return True

    def poll(self) -> None:
        d, j = self._drv, self._job
        if d is None:
            return
        if getattr(d, "busy", False):
            total = max(1, int(getattr(j, "lines_total", 0) or 1))
            self.progress.emit(min(99, int(100 * int(getattr(j, "lines_acked", 0) or 0) / total)))
            return
        self._timer.stop()
        self._drv = self._job = None
        self.ended.emit(bool(getattr(j, "finished", False)))


class BedMap(QWidget):
    """The bed from above with the marks and the head. A click on a mark selects it (the assistant drives the
    head there)."""

    picked = Signal(int)

    def __init__(self, w: float, h: float, parent=None):
        super().__init__(parent)
        self.bed = (float(w), float(h))
        self.marks: list[tuple[float, float]] = []
        self.numbers: list[int] | None = None       # shown at the marks, None = 1, 2, 3 ... as they come
        self.selected = -1
        self.done: set[int] = set()
        self._pulse = None
        self.head = None
        self.overlay = None     # fn(painter, map, palette): a window draws its own figure over the marks
        self.sample = None      # (x0, y0, x1, y1, label): the sample piece, drawn as a board (step "Probestück")
        self.setMinimumSize(260, 190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

    def _rect(self) -> QRectF:
        w, h = max(1.0, self.width() - 36.0), max(1.0, self.height() - 36.0)
        s = min(w / self.bed[0], h / self.bed[1])
        bw, bh = self.bed[0] * s, self.bed[1] * s
        return QRectF((self.width() - bw) / 2, (self.height() - bh) / 2, bw, bh)

    def point(self, x: float, y: float) -> QPointF:
        r = self._rect()
        return QPointF(r.left() + x / self.bed[0] * r.width(), r.bottom() - y / self.bed[1] * r.height())

    def mark_at(self, pos) -> int:
        best = [((self.point(*m) - pos).manhattanLength(), i) for i, m in enumerate(self.marks)]
        return min(best)[1] if best and min(best)[0] <= 30 else -1

    def mousePressEvent(self, e):
        i = self.mark_at(e.position())
        if i >= 0 and self.isEnabled():
            self.selected = i
            self.update()
            self.picked.emit(i)

    def pulse(self, on: bool) -> None:
        """The selected mark breathes, so the eye finds the one that is next."""
        from PySide6.QtCore import QTimer
        if on and self._pulse is None:
            self._pulse = QTimer(self)
            self._pulse.timeout.connect(self.update)
            self._pulse.start(60)
        elif not on and self._pulse is not None:
            self._pulse.stop()
            self._pulse = None

    blink = pulse               # for windows where "pulse" would read like the beam (tests/test_fresh_button.py)

    def paintEvent(self, _e):
        import math
        import time as _time
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ground(p, QRectF(self.rect()))
        r = self._rect()
        p.setPen(QPen(pal["edge"], 1.5))
        p.setBrush(pal["bed"])
        p.drawRect(r)
        green = QColor(60, 190, 110)
        if self.sample is not None:
            from .glas_scenes import table, board_base
            table(p, False, r)
            a, b = self.point(self.sample[0], self.sample[3]), self.point(self.sample[2], self.sample[1])
            board = QRectF(a, b).normalized()
            p.setPen(QPen(QColor(150, 105, 55), 2))
            p.setBrush(QColor(214, 170, 110))
            p.save()
            p.translate(board.center())
            board_base(p, board.width(), board.height())
            p.restore()
            p.setPen(QColor(60, 40, 20))
            f = p.font(); f.setBold(True); p.setFont(f)
            p.drawText(board, Qt.AlignCenter, self.sample[4])
            f.setBold(False); p.setFont(f)
        for i, m in enumerate(self.marks):
            if getattr(self, "only_confirmed", False) and i not in self.done:
                continue
            c = self.point(*m)
            on = i == self.selected
            done = i in self.done
            if on and self._pulse is not None and self.isVisible():
                k = 0.5 + 0.5 * math.sin(_time.monotonic() * 5.0)
                ring = QColor(pal["accent"])
                ring.setAlpha(int(90 + 120 * k))
                p.setPen(QPen(ring, 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, 11 + 6 * k, 11 + 6 * k)
            # on the light board white can hardly be read
            on_board = self.sample is not None and board.contains(c)
            plain, small = (QColor(60, 40, 20),) * 2 if on_board else (pal["text"], pal["soft"])
            ok, now = (QColor(0, 105, 50), QColor(0, 75, 170)) if on_board else (green, pal["accent"])
            p.setPen(QPen(ok if done and not on else now if on else plain, 3 if on else 2))
            p.drawLine(c + QPointF(-7, 0), c + QPointF(7, 0))
            p.drawLine(c + QPointF(0, -7), c + QPointF(0, 7))
            p.setPen(ok if done and not on else now if on else small)
            # on the board towards its middle, so no number lies half beside it
            left, low = on_board and c.x() > board.center().x(), on_board and c.y() < board.center().y()
            p.drawText(QRectF(c.x() - 37 if left else c.x() + 7, c.y() + 5 if low else c.y() - 20, 30, 16),
                       Qt.AlignRight if left else Qt.AlignLeft, ("✓" if done and not on else "") + str(self.numbers[i] if self.numbers else i + 1))
        if self.overlay is not None:
            self.overlay(p, self, pal)
        if self.head is not None:
            p.setPen(QPen(pal["head"], 2))
            p.setBrush(QColor(pal["head"].red(), pal["head"].green(), pal["head"].blue(), 110))
            p.drawEllipse(self.point(*self.head), 6, 6)
        p.setPen(pal["soft"])
        p.drawText(QRectF(0, r.bottom() + 1, self.width(), 17), Qt.AlignCenter, tr("vorne"))
        p.end()


class HeadArrows(QWidget):
    """Four arrows and the step width: step(dx, dy) in mm, x to the right, y to the back."""

    step = Signal(float, float)
    home = Signal()                         # the button in the middle: the zero run
    z_step = Signal(float)                  # head up (+) or down (-) by the step width

    def __init__(self, parent=None, z: bool = False):
        ""
        super().__init__(parent)
        from PySide6.QtWidgets import QFrame
        from .glas_cards import PadButton               # the very keys of the laser control in the main window
        outer = QGridLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setObjectName("headpad")
        panel.setStyleSheet("QFrame#headpad { background: #0e1626; border: 1px solid #24405e; border-radius: 6px; }")
        outer.addWidget(panel, 0, 0)
        g = QGridLayout(panel)
        g.setContentsMargins(8, 8, 8, 8)
        g.setSpacing(4)
        self.buttons: dict = {}
        K = 40
        hb = PadButton("home", t("arrows.home.tip"))
        hb.setFixedSize(K, K)
        hb.clicked.connect(lambda _=False: self._free(self.home.emit))
        g.addWidget(hb, 1, 1)
        self.buttons["home"] = hb
        for key, kind, row, sign, tip in (("up", "zup", 0, 1.0, "arrows.z.up"), ("down", "zdown", 2, -1.0, "arrows.z.down")):
            zb = PadButton(kind, t(tip))
            zb.setFixedSize(K, K)
            zb.clicked.connect(lambda _=False, s=sign: self._free(lambda: self._step_z(s)))
            zb.setVisible(z)
            g.addWidget(zb, row, 3)
            self.buttons[key] = zb
        for key, kind, row, col, d, tip in (("back", "up", 0, 1, (0, 1), "arrows.back"), ("left", "left", 1, 0, (-1, 0), "arrows.left"),
                                            ("right", "right", 1, 2, (1, 0), "arrows.right"),
                                            ("front", "down", 2, 1, (0, -1), "arrows.front")):
            b = PadButton(kind, t(tip))
            b.setFixedSize(K, K)
            b.clicked.connect(lambda _=False, d=d: self._free(
                lambda: self.step.emit(d[0] * (self.width_mm() or 0.0), d[1] * (self.width_mm() or 0.0))))
            g.addWidget(b, row, col)
            self.buttons[key] = b
        from .fresh_button import stops         # a STOP while a key is held: letting go drives nowhere
        self._stops = stops()
        for b in self.buttons.values():
            b.pressed.connect(lambda: setattr(self, "_stops", stops()))
        row = QHBoxLayout()


        self.width_box = QComboBox()
        self.width_box.setEditable(True)
        self.width_box.setInsertPolicy(QComboBox.NoInsert)
        for mm in (50, 10, 1, 0.1):
            self.width_box.addItem(f"{mm:g} mm".replace(".", ","), mm)
        self.width_box.setCurrentIndex(1)
        self.width_box.setToolTip(t("arrows.width.tip"))
        self.width_box.setMinimumWidth(96)
        row.addWidget(self.width_box)
        g.addLayout(row, 3, 0, 1, 3)

    def _free(self, act) -> None:
        from .fresh_button import stops
        if self._stops == stops():
            act()

    def _step_z(self, sign):
        width = self.width_mm()
        if width is None:
            return
        if width > 10:
            from .hint import show_hint
            show_hint(self.buttons["up" if sign > 0 else "down"], t("pad.z_too_far", max="10"))
            return
        self.z_step.emit(sign * width)

    def width_mm(self):
        ""
        import re
        m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:mm)?", self.width_box.currentText().strip().lower())
        if not m:                                # the unit once, at the end, nothing else ("1mm2" is no 12)
            return None
        mm = float(m.group(1).replace(",", "."))
        return mm if 0.1 <= mm <= 500.0 else None


__all__ = ["BedMap", "BigSteps", "BurnValues", "HeadArrows", "JobWatch"]
