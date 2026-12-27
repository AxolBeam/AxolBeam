"""Reine Seitenansicht der drei Fokusverfahren, ohne Gerätezugriff."""
from math import isfinite

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .machine_pics import head_side
from .setup_wizard_parts import ground, palette
from .texts import t


_DE = {
    "probe": "Taststift über der Platte absenken",
    "touch": "Der Stift berührt die Platte",
    "lift": "Kopf um den angezeigten Wert anheben",
    "insert": "Abstandsstück unter die Linse legen",
    "lower": "Kopf von Hand bis zur Auflage senken",
    "lock": "Schraube festziehen",
    "remove": "Abstandsstück herausziehen",
    "dot": "Mit Schutzbrille kurze Testpunkte vergleichen",
    "small": "Beim kleinsten Punkt stoppen",
    "ready": "Der Fokus liegt auf der Oberfläche",
    "mm": "{value} mm",
}


def _label(name, **values):
    key = "focus.anim." + name
    try:
        result = t(key, **values)
    except KeyError:
        result = key
    return _DE[name].format(**values) if result == key else result


def _ease(frame, start, end):
    u = min(1., max(0., (frame - start) / (end - start)))
    return u * u * (3 - 2 * u)


class FocusAnim(QWidget):
    """Startet beim Anzeigen. stop() bleibt bis start() wirksam."""

    def __init__(self, mode="probe", parent=None):
        super().__init__(parent)
        self._running = True
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.set_value(3.8)
        self.set_mode(mode)

    def sizeHint(self):
        return QSize(360, 240)

    def minimumSizeHint(self):
        return QSize(240, 130)              # it may shrink in a small window instead of making the page scroll

    def set_mode(self, mode):
        if mode not in ("probe", "spacer", "dot", "extra"):
            raise ValueError(mode)
        self._mode = mode
        self._frame = 0
        self.update()

    def set_value(self, mm):
        mm = float(mm)
        if not isfinite(mm) or mm < 0:
            raise ValueError(mm)
        self._mm = mm
        self.update()

    def start(self):
        self._running = True
        if self.isVisible():
            self._timer.start()

    def stop(self):
        self._running = False
        self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        if self._running:
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self):
        self._frame = (self._frame + 1) % 240
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            ground(p, QRectF(self.rect()))
            scale = min(self.width() / 360, self.height() / 240)
            p.translate(self.width() / 2 - 180 * scale, self.height() / 2 - 120 * scale)
            p.scale(scale, scale)
            p.setClipRect(QRectF(0, 0, 360, 240))
            self._draw(p, palette())

    def _draw(self, p, c):
        def line(x, y, x2, y2, color="edge", width=2):
            p.setPen(QPen(c[color], width, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y), QPointF(x2, y2))

        def box(x, y, w, h, fill, edge="edge", radius=3):
            p.setPen(QPen(c[edge], 1.5))
            p.setBrush(c[fill])
            p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

        def disk(x, y, r, color):
            p.setPen(Qt.NoPen)
            p.setBrush(c[color])
            p.drawEllipse(QPointF(x, y), r, r)

        f = self._frame
        demo = self._mode == "extra"
        probe = self._mode == "probe" or demo
        spacer = self._mode == "spacer"
        # Oberfläche y=180, Linsenaustritt bei y=126 im Fokus.
        box(20, 195, 320, 11, "grid", "soft")
        for x in range(30, 331, 12):
            line(x, 198, x - 4, 203, "soft", 1)
        box(34, 180, 292, 15, "bed", radius=1)
        line(35, 180, 325, 180, "accent")
        if probe:
            lift = 40. if demo else min(40., 7 * self._mm)
            y = 94 + (32 + lift) * _ease(f, 12, 86) - lift * _ease(f, 116, 173)
            phase = "probe" if f < 86 else "touch" if f < 116 else "lift"
            done = f >= 173 and not demo
            if demo and f >= 116:
                # The controller may already retract. Only the second distance belongs in the field.
                y = 126 + lift - 14 * _ease(f, 116, 140) - 26 * _ease(f, 150, 178)
                phase = "controller" if f < 150 else "extra"
            pin = y + 54 - lift
            line(198, y - 25, 207, y - 25, "text", 4)
            line(207, y - 25, 207, pin - 2, "text", 4)
            if 86 <= f < 116:
                disk(207, 180, 10 - 6 * _ease(f, 86, 116), "warn")
                disk(207, 180, 3, "zero_fill")
            if f >= (150 if demo else 116):
                base = 166 if demo else 180
                for end, sign in ((180 - lift, 1), (base, -1)):
                    line(214, end, 253, end, "soft", 1)
                    for dx in (-3, 3):
                        line(244, end, 244 + dx, end + sign * min(5, lift / 3), "accent")
                line(244, base, 244, 180 - lift, "accent")
                value = str(self._mm).removesuffix(".0").replace(".", ",")
                p.setPen(c["text"])
                p.drawText(QRectF(255, (base + 180 - lift) / 2 - 14, 98, 28), Qt.AlignCenter,
                           _label("distance") if demo else _label("mm", value=value))
        elif spacer:
            y = 94 + 32 * _ease(f, 52, 97)
            phase = ("insert" if f < 52 else "lower" if f < 97 else
                     "lock" if f < 144 else "remove")
            done = f >= 191
            x = 138 - 210 * (1 - _ease(f, 0, 46) + _ease(f, 144, 191))
            box(x, 126, 64, 54, "warn", "text")
            for dx in range(10, 56, 10):
                line(x + dx, 140, x + dx, 166, "text", 1)
            box(201, 49, 12, 86, "grid")
            box(195, y - 51, 24, 28, "zero_fill")
            disk(207, y - 37, 10, "ok" if f >= 137 else "accent")
            p.save()
            p.translate(207, y - 37)
            p.rotate(225 * _ease(f, 99, 137))
            line(-6, 0, 6, 0, "zero_fill", 3)
            p.restore()
        else:
            y = 96 + 55 * _ease(f, 0, 102) - 25 * _ease(f, 108, 174)
            done = f >= 174
            phase = "small" if done else "dot"
            for x in (267, 294):
                box(x, 57, 22, 16, "bed", "accent", 6)
                line(x + 6, 66, x + 10, 62, "accent", 1.5)
            line(289, 62, 294, 62, "accent", 3)
            line(267, 60, 260, 55, "accent", 3)
            line(316, 60, 323, 55, "accent", 3)

        # Gestrichelte Optik bei ausgeschaltetem Strahl, kurze Lichtimpulse beim Punkt.
        if done or self._mode == "dot":
            pulse = self._mode == "dot" and f < 180 and f % 15 < 5
            color = "bad" if pulse else "accent"
            tint = QColor(c[color])
            tint.setAlpha(63 if pulse else 25)
            p.setBrush(tint)
            p.setPen(QPen(c[color], 1.5, Qt.SolidLine if pulse else Qt.DashLine))
            p.drawPolygon(QPolygonF([QPointF(154, y), QPointF(186, y), QPointF(170, y + 54)]))
            if y < 126:
                for side in (-1, 1):
                    line(170, y + 54, 170 + side * (126 - y) * .3, 180, color, 1)
            radius = 3 + abs(y - 126) * .34
            disk(170, 180, radius, "ok" if done else "bad")
            if pulse:
                disk(170, 180, radius * .55, "warn")

        # Kühlrippen, Gehäuse und Linse
        head_side(p, 170, y)
        if done:
            disk(80, 107, 17, "ok")
            line(71, 107, 78, 114, "zero_fill", 4)
            line(78, 114, 90, 100, "zero_fill", 4)
            if self._mode != "dot":
                phase = "ready"
        caption = _label(phase)
        font = p.font()
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        width = p.fontMetrics().horizontalAdvance(caption)
        if width > 342:
            font.setPixelSize(max(1, int(14 * 342 / width)))
            p.setFont(font)
        p.setPen(c["text"])
        p.drawText(QRectF(4, 208, 352, 30), Qt.AlignCenter, caption)
