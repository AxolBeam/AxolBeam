""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPen, QRadialGradient

from . import glass

CYAN = QColor("#4FD1FF")
EDGE = QColor(150, 215, 255, 190)
SIDE_W, SIDE_H = 60.0, 67.0                 # head_side at scale 1: from the top of the housing to the lens


def _alpha(c: QColor, a: int) -> QColor:
    c = QColor(c)
    c.setAlpha(a)
    return c


def _metal(r: QRectF) -> QBrush:
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor("#41566e"))
    g.setColorAt(1, QColor("#1b2838"))
    return QBrush(g)


def head_side(p: QPainter, x: float, lens_y: float, k: float = 1.0) -> None:
    """Housing with cooling fins, nozzle and lens. x is the middle, lens_y the lower edge of the lens, k the scale."""
    p.save()
    p.translate(x, lens_y)
    p.scale(k, k)
    nozzle = QRectF(-20, -21, 40, 20)
    p.setPen(QPen(EDGE, 1.1))
    p.setBrush(_metal(nozzle))
    p.drawRoundedRect(nozzle, 3, 3)
    body = QRectF(-30, -SIDE_H, SIDE_W, 51)
    p.setBrush(_metal(body))
    p.drawRoundedRect(body, 4, 4)
    for y in (-56, -48, -40, -32):
        p.setPen(QPen(QColor("#101b27"), 2.4))
        p.drawLine(QPointF(-20, y), QPointF(20, y))
        p.setPen(QPen(QColor("#718ba4"), 0.8))
        p.drawLine(QPointF(-20, y + 1.6), QPointF(20, y + 1.6))
    p.setPen(QPen(CYAN, 3, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(-15, -5), QPointF(15, -5))
    p.restore()


def gantry(p: QPainter, bed: QRectF, y: float, k: float = 1.0) -> None:
    """The rail across the bed at the height y, on a carriage at each side."""
    r = QRectF(bed.left(), y - 5 * k, bed.width(), 10 * k)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor("#6c7f95"))
    g.setColorAt(0.5, QColor("#35465a"))
    g.setColorAt(1, QColor("#1c2735"))
    p.setPen(QPen(QColor(10, 20, 30, 200), 1))
    p.setBrush(QBrush(g))
    p.drawRect(r)
    p.setBrush(QColor("#243245"))
    for ex in (r.left() - 2 * k, r.right() - 6 * k):
        p.drawRect(QRectF(ex, y - 9 * k, 8 * k, 18 * k))


def head_top(p: QPainter, x: float, y: float, k: float = 1.0, beam: float = 0.0, pilot: bool = False, ring: float = 0.0,
             ring_col: QColor = CYAN) -> None:
    """The lens sits exactly at x, y + 2k. beam > 0 draws the burning spot, pilot a small red dot."""
    p.save()
    p.translate(x, y)
    p.scale(k, k)
    if not glass.REDUCE_EFFECTS:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 55))
        p.drawRoundedRect(QRectF(-17, -11, 36, 28), 4, 4)
    body = QRectF(-18, -14, 36, 28)
    p.setPen(QPen(EDGE, 1.1))
    p.setBrush(_metal(body))
    p.drawRoundedRect(body, 4, 4)
    for side in (-1, 1):
        for row in range(5):
            sy = -5 + row * 3
            p.setPen(QPen(QColor("#101b27"), 1.5))
            p.drawLine(QPointF(side * 10, sy), QPointF(side * 16, sy))
            p.setPen(QPen(QColor("#718ba4"), 0.7))
            p.drawLine(QPointF(side * 10, sy + 1), QPointF(side * 16, sy + 1))
    p.setPen(QPen(_alpha(CYAN, 220), 1.4))
    p.drawLine(QPointF(-13, -9), QPointF(13, -9))
    lens = QPointF(0, 2)
    p.setPen(QPen(QColor(10, 20, 30), 1))
    p.setBrush(QColor("#08121c"))
    p.drawEllipse(lens, 7, 7)
    p.setPen(QPen(_alpha(CYAN, 200), 1))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(lens, 4.2, 4.2)
    if beam > 0:
        gr = QRadialGradient(lens, 15 * beam + 3)
        gr.setColorAt(0, QColor(255, 250, 220, 255))
        gr.setColorAt(0.3, QColor(255, 170, 70, 210))
        gr.setColorAt(1, QColor(255, 120, 30, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(gr))
        p.drawEllipse(lens, 15 * beam + 3, 15 * beam + 3)
    if pilot:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 50, 50, 70))
        p.drawEllipse(lens, 8, 8)
        p.setBrush(QColor(255, 70, 70))
        p.drawEllipse(lens, 2.6, 2.6)
    if ring > 0:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_alpha(ring_col, 220), 1.6))
        p.drawEllipse(lens, ring, ring)
    p.restore()
