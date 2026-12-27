"""Illustration der Kamerakalibrierung ohne Zugriff auf eine Kamera."""
from math import cos, radians, sin

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from .setup_wizard_parts import ground, palette
from .texts import t


_DE = {
    "count": "Lage {pos} von {total}",
    "overview": "Übersichtskamera",
    "head": "Kopfkamera",
    "center": "Flach in die Mitte legen",
    "tl": "Nach links oben schieben",
    "tr": "Nach rechts oben schieben",
    "br": "Nach rechts unten schieben",
    "bl": "Nach links unten schieben",
    "back": "Hinten leicht anheben",
    "right": "Rechts leicht anheben",
    "front": "Vorn leicht anheben",
    "left": "Links leicht anheben",
    "near": "Näher an die Kamera halten",
    "pad_back": "Hinten etwas unterlegen",
    "pad_right": "Rechts etwas unterlegen",
    "pad_front": "Vorn etwas unterlegen",
    "pad_left": "Links etwas unterlegen",
}


def _label(name, **values):
    key = "cam.chess." + name
    try:
        value = t(key, **values)
    except KeyError:
        value = key
    if name not in _DE:                     # a finished text from the caller (guided plan)
        return name
    return _DE[name].format(**values) if value == key else value


# Position im freien Platz, relative Größe, angehobene Kante (x, y).
_POSES = (
    ("center", .5, .5, .36, 0, 0),
    ("tl", 0, 0, .51, 0, 0),
    ("back", .5, 0, .58, 0, -1),
    ("tr", 1, 0, .51, 0, 0),
    ("right", 1, .5, .62, 1, 0),
    ("br", 1, 1, .51, 0, 0),
    ("front", .5, 1, .58, 0, 1),
    ("bl", 0, 1, .51, 0, 0),
    ("left", 0, .5, .62, -1, 0),
    ("near", .5, .5, .92, 0, 0),
)
# 9 × 6 innere Ecken wie beim Ausdruck, rundum ein weißer Rand.
_PAPER = QRectF(-5.5, -4, 11, 8)
_HOLD, _MOVE = 48, 27
_PERIOD = _HOLD + _MOVE


class ChessboardAnim(QWidget):
    """Startet beim Anzeigen. stop() pausiert bis zum nächsten start()."""

    def __init__(self, mode="overview", parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 210)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.in_machine = False
        self._running = True
        self._step = None                   # guided: only this step of the plan is shown
        self._done_text = ""
        self.set_mode(mode)

    def sizeHint(self):
        return QSize(520, 320)

    def set_mode(self, mode):
        if mode not in ("overview", "head"):
            raise ValueError(mode)
        self._mode = mode
        self._poses = _POSES[:-1] if mode == 'head' else _POSES
        self._frame = 0
        self.update()

    def set_plan(self, poses):
        """Own list of positions (text, x, y, size, dx, dy) instead of the built-in tour."""
        self._poses = tuple(poses)
        self._frame = 0
        self.update()

    def set_step(self, index, done_text=""):
        """Guided: the board moves from the last position to position index and stays there, again and
        again. index = number of positions: everything is done (tick and done_text). None = free tour."""
        if index != self._step:
            self._frame = 0
        self._step = index
        self._done_text = done_text
        self.update()

    def step(self):
        return self._step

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
        if self._step is not None:
            self._frame += 1
        else:
            self._frame = (self._frame + 1) % (_PERIOD * len(self._poses))
        self.update()

    def _scene(self):
        guided = self._step is not None
        if guided:
            n = len(self._poses)
            target = min(self._step, n - 1)
            done = self._step >= n


            b = self._poses[target]
            a = self._poses[target - 1] if target > 0 else (b[0], b[1], 1.6, b[3], 0, 0)
            tilted = bool(b[4] or b[5])
            phase = self._frame % (_MOVE + (_MOVE if tilted else 0) + _HOLD + 20)
            u = 1.0 if done else min(1.0, phase / _MOVE)
            u = u * u * (3 - 2 * u)
            x, y, size = (s + (e - s) * u for s, e in zip(a[1:4], b[1:4]))
            lift = 0.0 if not tilted else 1.0 if done else max(0.0, min(1.0, (phase - _MOVE) / _MOVE))
            lift = lift * lift * (3 - 2 * lift)
            dx, dy = b[4] * lift, b[5] * lift
            if done:                                # finished: the board lies flat in the middle, nothing to lift
                x, y, dx, dy = 0.5, 0.5, 0.0, 0.0
            name = self._done_text if done else b[0]
            angle = radians(10 if self._mode == "head" else 32)
            ax, ay = angle * dx, angle * dy
            tilt = QTransform(cos(ax), 0, -sin(ax) / 18,
                              0, cos(ay), -sin(ay) / 18, 0, 0, 1)
            frame = QRectF(14, 36, self.width() - 28, self.height() - 88)
            space = frame.adjusted(14, 14, -14, -14)
            bounds = tilt.mapRect(_PAPER)
            scale = size * min(space.width() / 11, space.height() / 8)
            tx = space.left() + x * (space.width() - scale * bounds.width()) - scale * bounds.left()
            ty = space.top() + y * (space.height() - scale * bounds.height()) - scale * bounds.top()
            transform = tilt * QTransform(scale, 0, 0, scale, tx, ty)
            return frame, transform, (n if done else target), name, done, dx, dy
        index, phase = divmod(self._frame, _PERIOD)
        target = (index + int(phase >= _HOLD)) % len(self._poses)
        u = max(0, phase - _HOLD) / _MOVE
        u = u * u * (3 - 2 * u)
        a, b = self._poses[index], self._poses[target]
        x, y, size, dx, dy = (s + (e - s) * u for s, e in zip(a[1:], b[1:]))
        name = b[0]
        if self._mode == "head":
            size = .64
            if b[4] or b[5]:
                name = "pad_" + name

        # Perspektive in Einheiten eines Feldes, positive Höhe zur Kamera hin.
        angle = radians(10 if self._mode == "head" else 32)
        ax, ay = angle * dx, angle * dy
        tilt = QTransform(cos(ax), 0, -sin(ax) / 18,
                          0, cos(ay), -sin(ay) / 18, 0, 0, 1)
        frame = QRectF(14, 36, self.width() - 28, self.height() - 88)
        space = frame.adjusted(14, 14, -14, -14)
        bounds = tilt.mapRect(_PAPER)
        scale = size * min(space.width() / 11, space.height() / 8)
        tx = space.left() + x * (space.width() - scale * bounds.width()) - scale * bounds.left()
        ty = space.top() + y * (space.height() - scale * bounds.height()) - scale * bounds.top()
        transform = tilt * QTransform(scale, 0, 0, scale, tx, ty)
        return frame, transform, target, name, 13 <= phase < _HOLD, dx, dy

    def paintEvent(self, event):
        frame, transform, index, name, captured, dx, dy = self._scene()
        pal = palette()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            ground(p, QRectF(self.rect()))
            p.setBrush(pal["bed"])
            p.setPen(QPen(pal["edge"], 1))
            p.drawRoundedRect(frame, 9, 9)
            p.setPen(QPen(pal["grid"], 1))
            c = frame.center()
            step = 44 if self._mode == "head" else 24
            for sign in (-1, 1):
                for i in range(0 if sign == 1 else step, int(frame.width()/2)-5, step):
                    x = c.x() + sign * i
                    p.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
                for i in range(0 if sign == 1 else step, int(frame.height()/2)-5, step):
                    y = c.y() + sign * i
                    p.drawLine(QPointF(frame.left(), y), QPointF(frame.right(), y))
                for side in (-1, 1):
                    corner = c + QPointF(sign * (frame.width()/2-7), side * (frame.height()/2-7))
                    p.setPen(QPen(pal["accent"], 2))
                    p.drawPolyline(QPolygonF([corner - QPointF(sign*15, 0), corner,
                                              corner - QPointF(0, side*15)]))
                    p.setPen(QPen(pal["grid"], 1))

            if self.in_machine:
                from . import glas_scenes, machine_pics
                from .head_lens_anim import overview
                glas_scenes.table(p, False, frame)
                machine_pics.gantry(p, frame, frame.top()+6, .75)
                machine_pics.head_top(p, frame.left()+20, frame.top()+15, .78)
                overview(p, frame.center().x(), 17, 1)
            p.save()
            p.setClipRect(frame)
            p.setPen(Qt.NoPen)
            shadow = transform.map(QPolygonF(_PAPER))
            for offset in range(1, 6):
                p.setBrush(QColor(0, 0, 0, 18))
                p.drawPolygon(shadow.translated(0, offset))
            p.setTransform(transform)
            if self._mode == "head" and (dx or dy):
                pad = QRectF(-1.6, 4*dy-.5, 3.2, 1) if dy else QRectF(5.5*dx-.5, -1.3, 1, 2.6)
                p.fillRect(pad, pal["warn"])
            p.fillRect(_PAPER, Qt.white)
            for row in range(7):
                for col in range(row % 2, 10, 2):
                    p.fillRect(QRectF(col-5, row-3.5, 1, 1), QColor("#10151b"))
            # the marking of the raised edge only when the board has arrived (while it turns over, the
            # in-between values would draw the edge in the middle of the board)
            arrived = abs(dx) > 0.95 or abs(dy) > 0.95
            if arrived:
                dx, dy = round(dx), round(dy)
            if (self._step is not None or self.in_machine) and arrived:

                p.setPen(Qt.NoPen)
                p.setBrush(pal["warn"])
                if dx:
                    p.drawRect(QRectF(5.5 * dx - (.45 if dx > 0 else 0), -4, .45, 8))
                    p.drawRect(QRectF(5.5 * dx + (0 if dx > 0 else -1.5), -1.5, 1.5, 3))
                else:
                    p.drawRect(QRectF(-5.5, 4 * dy - (.45 if dy > 0 else 0), 11, .45))
                    p.drawRect(QRectF(-2, 4 * dy + (0 if dy > 0 else -1.5), 4, 1.5))
            p.restore()
            if (self._step is not None or self.in_machine) and arrived:
                edge = transform.map(QPointF(5.5 * dx, 4 * dy))
                f2 = self.font(); f2.setPixelSize(13); f2.setBold(True); p.setFont(f2)
                p.setPen(pal["warn"])
                box = QRectF(edge.x() - 45 + 38 * dx, edge.y() - 11 + 22 * dy, 90, 22)
                box.moveLeft(max(frame.left() + 2, min(frame.right() - 92, box.left())))
                box.moveTop(max(frame.top() + 2, min(frame.bottom() - 24, box.top())))
                p.drawText(box, Qt.AlignCenter, "↑ 8–10 cm")

            if self.in_machine or self._step is not None:
                p.setPen(pal["text"])
                p.drawText(QRectF(0, frame.bottom()+3, self.width(), 20), Qt.AlignCenter, t("guide.front"))
                if self.in_machine:
                    p.setPen(pal["accent"])
                    p.drawText(QRectF(0, frame.bottom()+22, self.width(), 29),
                               Qt.AlignCenter | Qt.TextWordWrap, t("guide.demo"))
                return
            font = self.font()
            font.setPixelSize(13)
            font.setBold(True)
            p.setFont(font)
            header = QRectF(16, 0, self.width()-32, 36)
            p.setPen(pal["text"])
            p.drawText(header, Qt.AlignLeft | Qt.AlignVCenter, _label(self._mode))
            p.setPen(pal["accent"])
            p.drawText(header, Qt.AlignRight | Qt.AlignVCenter,
                       _label("count", pos=min(index+1, len(self._poses)), total=len(self._poses)))
            for i in range(len(self._poses)):
                p.fillRect(QRectF(16 + i*(self.width()-28)/len(self._poses), self.height()-10,
                                  (self.width()-28)/len(self._poses)-4, 3),
                           pal["accent"] if i == index else
                           (pal["ok"] if self._step is not None and i < index else pal["grid"]))
            font.setPixelSize(16 if self.width() >= 360 and len(name) < 34 else 13)
            p.setFont(font)
            p.setPen(pal["text"])
            p.drawText(QRectF(30, self.height()-51, self.width()-60, 39), Qt.AlignCenter | Qt.TextWordWrap,
                       _label(name))
            if captured:
                p.translate(self.width()-22, self.height()-32)
                p.setPen(Qt.NoPen)
                p.setBrush(pal["ok"])
                p.drawEllipse(QPointF(), 10, 10)
                p.setPen(QPen(pal["zero_fill"], 2.5))
                p.drawPolyline(QPolygonF([QPointF(-5, 0), QPointF(-1, 4), QPointF(5, -4)]))
