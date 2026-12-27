""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QPushButton, QSizePolicy

from .glas_controls import _reduced
from .setup_wizard_parts import palette

GREEN = QColor(60, 190, 110)
WOOD, BURNT, BEAM = QColor(206, 170, 118), QColor(70, 42, 20), QColor(80, 150, 255)


def _ease(t: float, a: float, b: float) -> float:
    u = min(1.0, max(0.0, (t - a) / (b - a)))
    return u * u * (3 - 2 * u)


def _cross(p: QPainter, c: QPointF, r: float, col, w: float) -> None:
    p.setPen(QPen(col, w))
    p.drawLine(c + QPointF(-r, 0), c + QPointF(r, 0))
    p.drawLine(c + QPointF(0, -r), c + QPointF(0, r))


class WayCard(QPushButton):
    """kind "mouse" or "laser". As a card it moves; plain(True) makes it an ordinary button again. The timer runs only
    while the card can be seen and effects are not reduced (then it shows the last picture, which explains the most)."""

    LOOP_S, STILL = 5.0, 0.9

    def __init__(self, kind: str, text: str, parent=None):
        super().__init__(text, parent)
        self.kind, self.t, self._plain = kind, self.STILL, False
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def plain(self, on: bool) -> None:
        if on != self._plain:
            self._plain = on
            self.updateGeometry()
            self._run()
            self.update()

    def sizeHint(self) -> QSize:
        return super().sizeHint() if self._plain else QSize(max(230, super().sizeHint().width()), 132)

    def minimumSizeHint(self) -> QSize:
        return super().minimumSizeHint() if self._plain else QSize(super().minimumSizeHint().width(), 132)

    def _run(self) -> None:
        if self.isVisible() and not self._plain and not _reduced():
            if not self.timer.isActive():
                self.t = 0.0
                self.timer.start()
        else:
            self.timer.stop()
            self.t = self.STILL

    def showEvent(self, e):
        super().showEvent(e)
        self._run()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def _tick(self) -> None:
        if _reduced():
            self._run()
        else:
            self.t = (self.t + self.timer.interval() / 1000.0 / self.LOOP_S) % 1.0
        self.update()

    # ------------------------------------------------------------------------------------ the picture
    def paintEvent(self, e):
        if self._plain:
            super().paintEvent(e)
            return
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hot = self.isEnabled() and (self.underMouse() or self.hasFocus())
        p.setPen(QPen(pal["accent"] if hot else pal["edge"], 2 if hot else 1.2))
        p.setBrush(pal["bed"])
        p.drawRoundedRect(box, 6, 6)
        pic = box.adjusted(8, 8, -8, -32)
        p.save()
        p.setClipRect(pic)
        p.fillRect(pic, WOOD)
        (self._mouse if self.kind == "mouse" else self._laser)(p, pic)
        p.restore()
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        p.setPen(pal["text"] if self.isEnabled() else pal["soft"])
        p.drawText(QRectF(box.left() + 4, pic.bottom() + 4, box.width() - 8, 26), Qt.AlignCenter, self.text())
        if self.isDown():
            p.fillRect(box, QColor(0, 0, 0, 60))
        p.end()

    def _mouse(self, p: QPainter, r: QRectF) -> None:
        """The pointer goes to a cross, the wheel makes it large, a click sets the green cross."""
        t = self.t
        at = QPointF(r.left() + r.width() * 0.62, r.top() + r.height() * 0.52)
        size = 1.0 + 2.4 * _ease(t, 0.28, 0.58)
        for fx, fy in ((0.62, 0.52), (0.14, 0.24), (0.36, 0.80), (0.90, 0.20)):
            c = QPointF(r.left() + r.width() * fx, r.top() + r.height() * fy)
            _cross(p, at + (c - at) * size, 5 * size, BURNT, 1.6 * size)
        if t > 0.68:
            _cross(p, at, 26, GREEN, 2)
            k = _ease(t, 0.68, 0.82)
            if k < 1:
                p.setPen(QPen(QColor(60, 190, 110, int(255 * (1 - k))), 2.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(at, 8 + 26 * k, 8 + 26 * k)
        start = QPointF(r.left() + r.width() * 0.12, r.bottom() - 10)
        tip = start + (at - start) * _ease(t, 0.04, 0.24)
        shape = QPolygonF([QPointF(x, y) for x, y in ((0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12))])
        p.setPen(QPen(QColor(20, 26, 36), 1.2))
        p.setBrush(QColor(255, 255, 255))
        p.drawPolygon(shape.translated(tip))
        # the mouse itself: its wheel turns while the picture grows, its left button lights up with the click
        m = QRectF(r.right() - 32, r.bottom() - 42, 24, 36)
        p.setBrush(QColor(24, 32, 46, 225))
        p.setPen(QPen(QColor(210, 222, 240), 1.4))
        p.drawRoundedRect(m, 11, 11)
        if 0.66 < t < 0.78:
            p.setBrush(GREEN)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(m.left() + 2, m.top() + 2, 8, 14), 4, 4)
        turning = 0.28 < t < 0.58
        p.setPen(Qt.NoPen)
        p.setBrush(BEAM if turning else QColor(150, 165, 190))
        y = m.top() + 7 + (3 - (t * 60) % 4 if turning else 0)
        p.drawRoundedRect(QRectF(m.center().x() - 2, y, 4, 8), 2, 2)

    def _laser(self, p: QPainter, r: QRectF) -> None:
        """Seen from above: the head moves in steps, the point flashes after each, until it lies on the cross."""
        t = self.t
        at = QPointF(r.left() + r.width() * 0.60, r.top() + r.height() * 0.74)
        _cross(p, at, 13, BURNT, 4)
        s = r.height() / 100.0
        stops = ((-70, -24), (-26, -24), (-26, 0), (0, 0))      # beside the mark, one arrow step after the other
        begin = (0.0, 0.20, 0.40, 0.60)
        k = max(i for i, b in enumerate(begin) if t >= b)
        a, b = stops[max(0, k - 1)], stops[k]
        u = _ease(t, begin[k], begin[k] + 0.08) if k else 1.0
        dot = at + QPointF(a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u) * s
        hit = t > 0.74
        # the head stands beside its point in this picture, so that the point stays in sight
        head = QRectF(dot.x() - 18, dot.y() - 37, 36, 18)
        p.setPen(QPen(QColor(210, 222, 240), 1.4))
        p.setBrush(QColor(24, 32, 46, 235))
        p.drawRoundedRect(head, 4, 4)
        nozzle = QPointF(dot.x(), head.bottom())
        p.drawRect(QRectF(nozzle.x() - 4, nozzle.y(), 8, 5))
        if hit or begin[k] + 0.10 < t < begin[k] + 0.16:
            p.setPen(QPen(QColor(40, 110, 255, 200), 2))
            p.drawLine(nozzle + QPointF(0, 5), dot)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(40, 110, 255, 170))
            p.drawEllipse(dot, 7, 7)
            p.setBrush(QColor(235, 244, 255))
            p.drawEllipse(dot, 3, 3)
        if hit:
            grow = _ease(t, 0.74, 0.84)
            p.setPen(QPen(GREEN, 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(at, 8 + 10 * grow, 8 + 10 * grow)
