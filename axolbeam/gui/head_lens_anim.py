""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QPainterPath
from .texts import t
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..camera import head_lens as HL
from . import glas_scenes, machine_pics

CYAN = QColor(80, 200, 255)


def camera_head(p, bed, x, y, k):
    machine_pics.gantry(p, bed, y - 18*k, k)
    p.setPen(QPen(QColor("#74869b"), 5*k))
    p.drawLine(QPointF(x - 34*k, y), QPointF(x, y))
    machine_pics.head_top(p, x - 34*k, y - 2*k, k)
    p.setPen(QPen(QColor("#ed492e"), 5*k))
    p.setBrush(QColor("#102232"))
    p.drawEllipse(QPointF(x, y), 8*k, 8*k)
    p.setPen(QPen(CYAN, k))
    p.drawEllipse(QPointF(x, y), 3*k, 3*k)


def overview(p, x, y, k):
    p.save()
    p.translate(x, y)
    p.scale(k, k)
    p.setPen(QPen(CYAN, 1.5))
    p.setBrush(QColor("#263b54"))
    p.drawRoundedRect(QRectF(-23, -10, 46, 20), 6, 6)
    p.setBrush(QColor("#061a2e"))
    p.drawEllipse(QPointF(), 8, 8)
    p.setBrush(CYAN)
    p.drawEllipse(QPointF(), 3, 3)
    p.restore()


class MarkExample(QWidget):
    """Pure illustration, never linked to coordinates or machine controls."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(192, 132)
        self.setAccessibleName(t("align.example.help"))
        self.setToolTip(t("align.example.help"))
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.advance)
        self.count, self.current = 8, 0
        self.frame = 0

    def showEvent(self, event):
        super().showEvent(event)
        from . import glass
        self.frame = 0
        if not glass.REDUCE_EFFECTS:
            self.clock.start(60)

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def advance(self):
        self.frame = (self.frame + 1) % 30
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            glas_scenes.label(p, 96, 13, t("guide.example"), px=11, align=Qt.AlignHCenter)
            p.save()
            p.translate(96, 64)
            glas_scenes.board_base(p, 166, 84, shadow=False)
            p.restore()
            # Match the numbering in the photo step, starting at front left.
            points = [(34, 91), (96, 91), (158, 91), (158, 64),
                      (158, 37), (96, 37), (34, 37), (34, 64)]
            if self.count == 4:
                points = points[::2]
            n = self.current
            for i, (x, y) in enumerate(points):
                p.setPen(QPen(QColor("#263449" if i <= n else "#856948"), 2))
                p.drawLine(x-4, y, x+4, y)
                p.drawLine(x, y-4, x, y+4)
                glas_scenes.label(p, x+6, y+4, str(i+1), QColor("#18243a"), px=11)
                if i == n:
                    p.setPen(QPen(QColor("#03698b"), 2))
                    p.setBrush(Qt.NoBrush)
                    radius = 8 + min(self.frame, 30-self.frame) / 5
                    p.drawEllipse(QPointF(x, y), radius, radius)
            glas_scenes.label(p, 96, 124, t("align.example.front"), px=11, align=Qt.AlignHCenter)


class CardAnim(QWidget):
    """Illustration only. The physical card stays put. Each arrow moves the camera one step."""
    def __init__(self, parent=None, mode="card"):
        super().__init__(parent)
        self.mode = mode
        self.role = ""
        self.setMinimumSize(160, 105 if mode == "guide" else 85 if mode == "roles" else 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.k = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)

    def show_role(self, role):
        self.role = role
        self.k = 0
        self.show()
        self.raise_()
        self._timer.start(50)
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if self.mode not in ("roles", "place"):
            self._timer.start(50)

    def hideEvent(self, e):
        self.stop()
        super().hideEvent(e)

    def stop(self):
        self._timer.stop()

    def _step(self):
        if self.mode == "roles" and self.k >= 55:
            self.hide()
            return
        self.k = (self.k + 1) % 120
        self.update()

    @staticmethod
    def _card(p: QPainter, r: QRectF):
        nx, ny = HL.HEAD_PATTERN[0] + 1, HL.HEAD_PATTERN[1] + 1
        p.fillRect(r.adjusted(-r.width() * 0.08, -r.height() * 0.08, r.width() * 0.08, r.height() * 0.08),
                   QColor(245, 245, 240))
        sw, sh = r.width() / nx, r.height() / ny
        for j in range(ny):
            for i in range(nx):
                if (i + j) % 2 == 0:
                    p.fillRect(QRectF(r.x() + i * sw, r.y() + j * sh, sw + 0.3, sh + 0.3), QColor(20, 20, 24))

    def _role_picture(self, p):
        p.fillRect(self.rect(), QColor("#091529"))
        scale = min(self.width()/300, self.height()/200)
        p.translate((self.width()-300*scale)/2, (self.height()-200*scale)/2)
        p.scale(scale, scale)
        bed = QRectF(22, 56, 256, 111)
        glas_scenes.table(p, False, bed)
        if self.role == "overview":
            # The fixed camera sees the entire bed. Only the field of view opens.
            span = 116 * glas_scenes.seg(self.k, 2, 26)
            p.setPen(QPen(CYAN, 1.5, Qt.DashLine))
            p.setBrush(QColor(80, 200, 255, 40))
            p.drawPolygon(QPolygonF([QPointF(150, 25), QPointF(150-span, 156),
                                     QPointF(150+span, 156)]))
            overview(p, 150, 25, 1.45)
        else:
            # The red camera and the head travel together on the same gantry.
            x = 89 + 154 * glas_scenes.seg(self.k, 3, 43)
            camera_head(p, bed, x, 120, 1.5)
        glas_scenes.label(p, 150, 186, t("camera.role." + self.role), px=14, align=Qt.AlignHCenter)

    def paintEvent(self, e):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            if self.mode == "straight":
                self._straight(p)
                return
            if self.mode == "roles":
                self._role_picture(p)
                return
            compact = self.mode in ("card", "place")
            width, height = (292, 236) if compact else (420, 230)
            scale = min(self.width()/width, self.height()/height)
            p.translate((self.width()-width*scale)/2, (self.height()-height*scale)/2)
            p.scale(scale, scale)
            bed = QRectF(6, 6, 280, 210)
            glas_scenes.table(p, False, bed)
            self._card(p, QRectF(180, 126, 48, 42))
            n, f = divmod(self.k, 20)
            step = 0 if self.mode == "place" else min(4, n + glas_scenes.seg(f, 6, 15))
            x, y = 84 + 60 * min(2, step), 65 + 41 * max(0, step-2)
            p.setPen(QPen(CYAN, 1.5, Qt.DashLine))
            p.setBrush(QColor(80, 200, 255, 24))
            p.drawRect(QRectF(x-40, y-32, 80, 64))
            camera_head(p, bed, x, y, .96)
            if compact:
                glas_scenes.label(p, 146, 229, t("guide.example"), px=10, align=Qt.AlignHCenter)
                return
            glas_scenes.label(p, 354, 36, t("guide.example"), px=17, align=Qt.AlignHCenter)
            arrow = 1 if n < 2 else 2
            for i, (ax, ay) in enumerate(((354, 80), (392, 118), (354, 156), (316, 118))):
                lit = i == arrow and n < 4 and 4 <= f <= 15
                p.setPen(QPen(CYAN if lit else QColor("#607791"), 1.5))
                p.setBrush(QColor("#106b87" if lit else "#122133"))
                p.drawRoundedRect(QRectF(ax-16, ay-16, 32, 32), 4, 4)
                p.save()
                p.translate(ax, ay)
                p.rotate(90*i)
                glas_scenes.arrow(p, QPointF(0, 9), QPointF(0, -9), CYAN, False, 2)
                p.restore()
            if n < 4:
                p.translate(394 if arrow == 1 else 356, 122 if arrow == 1 else 160)
                p.setBrush(Qt.white)
                p.setPen(QPen(Qt.black, 1.4))
                p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in
                                         [(0,0),(2,23),(7,17),(12,26),(16,24),(11,15),(19,15)]]))

    def _straight(self, p):
        w, h = self.width(), self.height()
        p.translate(w/2, h/2)
        p.scale(w/300, h/230)
        bend = (1-glas_scenes.seg(self.k, 22, 79))*33
        p.setPen(QPen(QColor("#456580"), 1, Qt.DashLine))
        p.drawRect(QRectF(-115, -77, 230, 154))
        p.setPen(QPen(CYAN, 3))
        path = QPainterPath(QPointF(-115, -77))
        path.quadTo(0, -77-bend, 115, -77)
        path.quadTo(115+bend, 0, 115, 77)
        path.quadTo(0, 77+bend, -115, 77)
        path.quadTo(-115-bend, 0, -115, -77)
        p.drawPath(path)
        glas_scenes.label(p, 0, 4, t("guide.example"), px=13, align=Qt.AlignHCenter)
