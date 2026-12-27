""
from math import pi, sin

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .machine_pics import gantry, head_side, head_top
from .setup_wizard_parts import ground, palette
from .texts import t

KINDS = ("travel", "headcal", "headmeet", "scan", "wifi")
FRAMES = 300


def _ease(f, a, b):
    u = min(1.0, max(0.0, (f - a) / float(b - a)))
    return u * u * (3 - 2 * u)


class StepAnim(QWidget):
    """Starts when shown, stops when hidden. set_frame() is for tests and still pictures."""

    def __init__(self, kind="travel", parent=None):
        super().__init__(parent)
        if kind not in KINDS:
            raise ValueError(kind)
        self.kind = kind
        self.labels = ["1", "2", "3", "4", "5"]     # scan: the speeds written beside the fields
        self._frame = 0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setMinimumHeight(120)          # grows when there is room; a small window must not scroll (B15)

    def sizeHint(self):
        return QSize(420, 240)

    def set_labels(self, labels):
        self.labels = [str(x) for x in labels] or self.labels
        self.update()

    def set_frame(self, frame):
        self._frame = int(frame) % FRAMES
        self.update()

    def frame(self):
        return self._frame

    def phase(self):
        """A word for what the picture shows right now (tests, and the line under the picture)."""
        f = self._frame
        if self.kind == "travel":
            return "width" if f < 100 else "depth" if f < 200 else "speed"
        if self.kind == "headcal":
            return "burn" if f < 110 else "over" if f < 190 else "photo"
        if self.kind == "headmeet":
            return "over" if f < 190 else "photo"
        if self.kind == "scan":
            return "before" if f < 150 else "after"
        return "radio"

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self):
        self._frame = (self._frame + 1) % FRAMES
        self.update()

    # ------------------------------------------------------------------ drawing
    def paintEvent(self, _event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            ground(p, QRectF(self.rect()))
            scale = min(self.width() / 420.0, self.height() / 240.0)
            p.translate(self.width() / 2 - 210 * scale, self.height() / 2 - 120 * scale)
            p.scale(scale, scale)
            p.setClipRect(QRectF(0, 0, 420, 240))
            font = QFont(p.font())
            font.setPixelSize(12)
            p.setFont(font)
            getattr(self, "_draw_" + self.kind)(p, palette(), self._frame)

    @staticmethod
    def _line(p, c, x, y, x2, y2, color="edge", width=2.0, style=Qt.SolidLine):
        p.setPen(QPen(c[color], width, style, Qt.RoundCap))
        p.drawLine(QPointF(x, y), QPointF(x2, y2))

    @staticmethod
    def _box(p, c, x, y, w, h, fill="bed", edge="edge", radius=4, width=1.5):
        p.setPen(QPen(c[edge], width))
        p.setBrush(c[fill])
        p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

    @staticmethod
    def _disk(p, c, x, y, r, color="head"):
        p.setPen(Qt.NoPen)
        p.setBrush(c[color])
        p.drawEllipse(QPointF(x, y), r, r)

    @staticmethod
    def _text(p, c, x, y, w, text, color="text", align=Qt.AlignCenter):
        p.setPen(c[color])
        p.drawText(QRectF(x, y, w, 18), int(align), text)

    def _head(self, p, c, x, y):
        head_top(p, x, y, 0.62)

    def _draw_travel(self, p, c, f):
        x0, y0, w, h = 110, 30, 200, 150                    # the bed from above, front at the bottom
        from .glas_scenes import table
        table(p, ruler=False, bed=QRectF(x0, y0, w, h))
        self._text(p, c, x0, y0 + h + 34, w, t("setup.pic.front"), "soft")
        left, right, front, back = x0 + 14, x0 + w - 14, y0 + h - 14, y0 + 14
        if f < 100:                                         # along the width and back
            u = _ease(f, 5, 55) - _ease(f, 65, 95)
            hx, hy = left + (right - left) * u, front
        elif f < 200:                                       # along the depth and back
            u = _ease(f, 105, 155) - _ease(f, 165, 195)
            hx, hy = left, front - (front - back) * u
        else:                                               # fast to and fro: the speed test
            hx = (left + right) / 2 + (right - left) / 2 * sin((f - 200) / 100.0 * 6 * pi) * 0.9
            hy = (front + back) / 2
        if f >= 55:                                         # the measured width stays as a dimension line
            self._line(p, c, left, y0 + h + 10, right, y0 + h + 10, "x", 2)
            self._line(p, c, left, y0 + h + 6, left, y0 + h + 14, "x", 2)
            self._line(p, c, right, y0 + h + 6, right, y0 + h + 14, "x", 2)
            self._text(p, c, x0, y0 + h + 14, w, t("setup.pic.width"), "x")
        if f >= 155:
            self._line(p, c, x0 - 10, front, x0 - 10, back, "y", 2)
            self._line(p, c, x0 - 14, front, x0 - 6, front, "y", 2)
            self._line(p, c, x0 - 14, back, x0 - 6, back, "y", 2)
            self._text(p, c, x0 - 92, (front + back) / 2 - 9, 76, t("setup.pic.depth"), "y", Qt.AlignRight | Qt.AlignVCenter)
        if f >= 200:
            self._line(p, c, left, hy, right, hy, "accent", 1.5, Qt.DashLine)
            self._text(p, c, x0 + w + 8, hy - 9, 90, t("setup.pic.speed"), "accent", Qt.AlignLeft | Qt.AlignVCenter)
        gantry(p, QRectF(x0, y0, w, h), hy, 0.6)
        head_top(p, hx, hy, 0.6)

    def _cross(self, p, c, x, y, part=1.0, color="warn"):
        s = 9
        if part > 0:
            self._line(p, c, x - s, y, x - s + 2 * s * min(1.0, part * 2), y, color, 2.5)
        if part > 0.5:
            self._line(p, c, x, y - s, x, y - s + 2 * s * (part - 0.5) * 2, color, 2.5)

    def _draw_headcal(self, p, c, f, burn=True):
        """Illustration only. Both axes translate together over a stationary cross."""
        from .glas_scenes import board_base
        u = _ease(f, 90 if burn else 40, 185)
        x, dx = 210.0, 84.0
        hx = x - dx * u
        cx = hx + dx
        p.save()
        p.translate(x, 171)
        board_base(p, 330, 42, False)
        p.restore()
        self._line(p, c, 48, 62, 372, 62, "soft", 7)
        self._line(p, c, hx, 67, cx, 67, "edge", 14)
        head_side(p, hx, 108, 1.15)
        p.setPen(QPen(QColor("#892e27"), 1.3))
        p.setBrush(QColor("#e14424"))
        p.drawRoundedRect(QRectF(cx - 13, 36, 26, 65), 6, 6)
        p.setBrush(QColor("#ff7656"))
        p.drawEllipse(QRectF(cx - 13, 33, 26, 9))
        p.setBrush(QColor("#102232"))
        p.drawRoundedRect(QRectF(cx - 10, 97, 20, 9), 3, 3)
        for px in (hx, cx):
            self._line(p, c, px, 111, px, 166, "soft", 1.2, Qt.DashLine)
        self._line(p, c, hx, 130, cx, 130, "accent", 2)
        for sign in (-1, 1):
            self._line(p, c, hx, 130, hx + 7, 130 + sign * 4, "accent", 2)
            self._line(p, c, cx, 130, cx - 7, 130 + sign * 4, "accent", 2)
        self._text(p, c, hx - 60, 2, 120, t("pic.nozzle"))
        self._text(p, c, cx - 40, 2, 80, t("pic.camera"))
        p.setPen(QPen(QColor("#402813"), 3))
        p.drawLine(QPointF(x - 10, 171), QPointF(x + 10, 171))
        p.drawLine(QPointF(x, 161), QPointF(x, 181))
        self._text(p, c, 0, 205, 420, t("pic.offset"), "text")

    def _draw_headmeet(self, p, c, f):
        self._draw_headcal(p, c, f, burn=False)

    def _draw_scan(self, p, c, f):
        """The real pattern: one field per speed, labelled; lines to and fro, ragged edges before, clean after."""
        after = f >= 150
        g = f - 150 if after else f
        from .glas_scenes import board_base
        p.save()
        p.translate(210, 111)
        board_base(p, 320, 150, False)
        p.restore()
        c = dict(c, soft=QColor("#372312"), ink=QColor("#50301a"))
        self._text(p, c, 50, 12, 320, t("pic.after" if after else "pic.before"), "text")
        n = max(1, len(self.labels))
        pitch = 140.0 / n
        lines = 3
        total = n * lines
        shown = 1 + int(g * total / 140.0)                                # lines appear one after the other
        edge = "ink"
        for k in range(n):
            top = 42 + k * pitch
            self._text(p, c, 286, top + pitch / 2 - 9, 80, self.labels[k], "soft", Qt.AlignLeft | Qt.AlignVCenter)
            for i in range(lines):
                if k * lines + i >= shown:
                    break
                y = top + 4 + i * (pitch - 8) / max(1, lines - 1)
                shift = 0 if after else (5 + k if i % 2 else -(5 + k))  # faster: the way back lies further beside
                self._line(p, c, 110 + shift, y, 270 + shift, y, "ink", 3)
        cur = min(total - 1, shown - 1)
        k, i = divmod(cur, lines)
        u = (g * total / 140.0) % 1.0
        y = 42 + k * pitch + 4 + i * (pitch - 8) / max(1, lines - 1)
        hx = 110 + 160 * (u if i % 2 == 0 else 1 - u)
        self._head(p, c, hx, y)
        self._line(p, c, 110, 40, 110, 182, edge, 1, Qt.DashLine)        # where to look: the two edges
        self._line(p, c, 270, 40, 270, 182, edge, 1, Qt.DashLine)

    def _draw_wifi(self, p, c, f):
        self._box(p, c, 30, 80, 86, 58, "zero_fill", "edge", 5)       # the PC
        self._line(p, c, 52, 150, 94, 150, "edge", 3)
        self._text(p, c, 30, 158, 86, t("setup.pic.pc"), "text")
        self._box(p, c, 214, 96, 44, 30, "zero_fill", "ok", 4)        # the Raspberry Pi
        self._text(p, c, 186, 158, 100, t("setup.pic.pi"), "ok")
        self._line(p, c, 258, 111, 300, 111, "soft", 3)               # a short cable
        self._box(p, c, 300, 66, 96, 82, "bed", "edge", 4)            # the laser
        self._line(p, c, 308, 96, 388, 96, "soft", 3)
        self._disk(p, c, 340 + 22 * sin(f / 300.0 * 4 * pi), 96, 5, "head")
        self._text(p, c, 300, 158, 96, t("setup.pic.machine"), "text")
        self._text(p, c, 116, 60, 98, t("setup.pic.wlan"), "accent")
        self._text(p, c, 250, 116, 58, t("setup.pic.usb"), "soft")
        p.setBrush(Qt.NoBrush)
        for k in range(3):                                            # the radio between PC and Pi
            u = ((f / 50.0) + k / 3.0) % 1.0
            col = palette()["accent"]
            col.setAlphaF(max(0.0, 1.0 - u))
            p.setPen(QPen(col, 2.5))
            r = 12 + 70 * u
            p.drawArc(QRectF(116 - r, 109 - r, 2 * r, 2 * r), -40 * 16, 80 * 16)
