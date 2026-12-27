""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
                           QTransform)
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import glass, machine_pics

VW, VH = 520.0, 200.0
CY = QColor("#4FD1FF")
AMBER = QColor("#FFB547")
GREEN = QColor("#39F0A0")
BURN = QColor("#4a2a12")
BOARD_W, BOARD_H = 250.0, 128.0
MOTIF_CX = -22.0                       # the burnt motif (a fir tree) sits left of the board middle
_TREE = [(0, -48), (-24, -18), (-12, -18), (-34, 8), (-16, 8), (-42, 34), (-8, 34), (-8, 46), (8, 46), (8, 34),
         (42, 34), (16, 8), (34, 8), (12, -18), (24, -18)]
MOTIF_L, MOTIF_R = MOTIF_CX - 42.0, MOTIF_CX + 42.0
CROSSES = [(-BOARD_W / 2 + 18, -BOARD_H / 2 + 18), (BOARD_W / 2 - 18, -BOARD_H / 2 + 18),
           (BOARD_W / 2 - 18, BOARD_H / 2 - 18)]
MORE_CROSSES = [(-BOARD_W / 2 + 34, BOARD_H / 2 - 18), (0.0, -BOARD_H / 2 + 14), (BOARD_W / 2 - 18, -4.0)]
POSE_A = (250.0, 102.0, 0.0)
POSE_B = (282.0, 92.0, 7.0)


def ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def seg(t: float, a: float, b: float) -> float:
    """0 before a, 1 after b, eased in between."""
    return ease((t - a) / (b - a)) if b > a else (1.0 if t >= a else 0.0)


def lerp(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


def _c(col: QColor, a: int) -> QColor:
    q = QColor(col)
    q.setAlpha(max(0, min(255, a)))
    return q


# ------------------------------------------------------------------ building blocks
_honey: QPainterPath | None = None
_grain: dict = {}


def _honeycomb() -> QPainterPath:
    global _honey
    if _honey is None:
        path = QPainterPath()
        r = 8.0
        dx, dy = r * math.sqrt(3), r * 1.5
        row = 0
        y = 0.0
        while y < VH + r:
            x = (dx / 2) if row % 2 else 0.0
            while x < VW + r:
                pts = [QPointF(x + r * math.cos(math.radians(60 * k + 30)), y + r * math.sin(math.radians(60 * k + 30)))
                       for k in range(6)]
                path.addPolygon(QPolygonF(pts + [pts[0]]))
                x += dx
            y += dy
            row += 1
        _honey = path
    return _honey


def table(p: QPainter, ruler: bool = True, bed: QRectF | None = None):
    """Laser table seen from above: dark steel plate with honeycomb grid and a corner ruler."""
    r = bed if bed is not None else QRectF(8, 8, VW - 16, VH - 16)
    if r.isEmpty():
        return
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor("#0d1826"))
    g.setColorAt(1, QColor("#08101a"))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawRect(r)
    p.save()
    p.setClipRect(r)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(120, 175, 215, 38), 0.8))
    if bed is not None:
        p.translate(r.topLeft())
        scale = max(r.width() / VW, r.height() / VH, 0.6)
        p.scale(scale, scale)
    p.drawPath(_honeycomb())
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(150, 200, 235, 70), 1.2))
    p.drawRect(r)
    if ruler:
        p.setPen(QPen(QColor(150, 200, 235, 90), 1))
        for i in range(0, 40):
            x = r.left() + 6 + i * 12
            if x > r.right() - 4:
                break
            p.drawLine(QPointF(x, r.bottom()), QPointF(x, r.bottom() - (6 if i % 5 == 0 else 3)))


def _grain_lines(w: float, h: float):
    key = (round(w), round(h))
    if key not in _grain:
        rnd = random.Random(11)
        lines = []
        n = int(h / 4.2)
        for i in range(n):
            y0 = -h / 2 + (i + 0.5) * h / n + rnd.uniform(-1.2, 1.2)
            amp, fr, ph = rnd.uniform(0.6, 2.4), rnd.uniform(0.012, 0.03), rnd.uniform(0, 6.28)
            a = rnd.randint(28, 78)
            path = QPainterPath()
            x = -w / 2
            path.moveTo(x, y0 + amp * math.sin(ph))
            while x < w / 2:
                x += 6
                path.lineTo(x, y0 + amp * math.sin(ph + x * fr) + 0.7 * math.sin(x * 0.11 + i))
            lines.append((path, a, rnd.choice([0.5, 0.7, 1.0])))
        knots = [(rnd.uniform(-w / 2 + 40, w / 2 - 40), rnd.uniform(-h / 2 + 25, h / 2 - 25)) for _ in range(2)]
        _grain[key] = (lines, knots)
    return _grain[key]


def board_base(p: QPainter, w: float = BOARD_W, h: float = BOARD_H, shadow: bool = True, alpha: int = 255):
    """A wooden board centred on the origin: warm gradient, fine grain lines, two knots, dark edge, soft shadow."""
    r = QRectF(-w / 2, -h / 2, w, h)
    if shadow and not glass.REDUCE_EFFECTS:
        p.setPen(Qt.NoPen)
        for i in range(8, 0, -1):
            p.setBrush(QColor(0, 0, 0, 9))
            p.drawRoundedRect(r.adjusted(-i, -i + 5, i, i + 7), 4 + i, 4 + i)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor(225, 188, 130, alpha))
    g.setColorAt(0.5, QColor(204, 164, 104, alpha))
    g.setColorAt(1, QColor(184, 142, 86, alpha))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawRoundedRect(r, 3, 3)
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(r, 3, 3)
    p.setClipPath(clip)
    lines, knots = _grain_lines(w, h)
    p.setBrush(Qt.NoBrush)
    for path, a, wd in lines:
        p.setPen(QPen(QColor(112, 72, 32, int(a * alpha / 255)), wd))
        p.drawPath(path)
    for kx, ky in knots:
        for j in range(4):
            p.setPen(QPen(QColor(100, 62, 28, int((70 - j * 12) * alpha / 255)), 0.9))
            p.drawEllipse(QPointF(kx, ky), 4 + j * 3.2, 2.2 + j * 1.6)
        p.setBrush(QColor(92, 56, 24, int(150 * alpha / 255)))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(kx, ky), 2.4, 1.5)
        p.setBrush(Qt.NoBrush)
    sh = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + 10))
    sh.setColorAt(0, QColor(255, 240, 210, 70))
    sh.setColorAt(1, QColor(255, 240, 210, 0))
    p.fillRect(QRectF(r.left(), r.top(), r.width(), 10), QBrush(sh))
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(70, 40, 16, alpha), 1.3))
    p.drawRoundedRect(r, 3, 3)


def motif_path() -> QPainterPath:
    path = QPainterPath()
    pts = [QPointF(MOTIF_CX + x, y) for x, y in _TREE]
    path.addPolygon(QPolygonF(pts + [pts[0]]))
    return path


def motif(p: QPainter, burnt: float = 0.0, plan: bool = True, plan_col: QColor = CY, plan_alpha: int = 200):
    """The part in board coordinates: burnt dark up to `burnt` (0..1 across its width), the rest as cyan plan outline."""
    path = motif_path()
    if burnt > 0:
        xr = MOTIF_L + (MOTIF_R - MOTIF_L) * burnt
        p.save()
        p.setClipRect(QRectF(MOTIF_L - 4, -80, xr - MOTIF_L + 4, 160))
        p.setPen(QPen(QColor(40, 20, 8), 1.6))
        p.setBrush(QColor(86, 50, 22, 235))
        p.drawPath(path)
        p.restore()
    if plan:
        p.save()
        if burnt > 0:
            xr = MOTIF_L + (MOTIF_R - MOTIF_L) * burnt
            p.setClipRect(QRectF(xr, -80, 200, 160))
        pen = QPen(_c(plan_col, plan_alpha), 1.2, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.restore()


def cross(p: QPainter, x: float, y: float, r: float = 7.0, col: QColor | None = None, glow: float = 0.0,
          ring: float = 0.0, ring_col: QColor = CY):
    """A burnt registration cross; glow lights it up in cyan, ring draws a circle around it."""
    if glow > 0 and not glass.REDUCE_EFFECTS:
        p.setPen(QPen(_c(CY, int(60 * glow)), 7, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x - r, y), QPointF(x + r, y))
        p.drawLine(QPointF(x, y - r), QPointF(x, y + r))
    p.setPen(QPen(col or QColor(48, 24, 8), 2.2, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x - r, y), QPointF(x + r, y))
    p.drawLine(QPointF(x, y - r), QPointF(x, y + r))
    if ring > 0:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_c(ring_col, 230), 1.6))
        p.drawEllipse(QPointF(x, y), ring, ring)


def with_pose(p: QPainter, pose):
    cx, cy, ang = pose
    p.translate(cx, cy)
    p.rotate(ang)


def to_world(pose, lx: float, ly: float) -> QPointF:
    cx, cy, ang = pose
    tr = QTransform()
    tr.translate(cx, cy)
    tr.rotate(ang)
    return tr.map(QPointF(lx, ly))


def mix_pose(a, b, k: float):
    return tuple(lerp(a[i], b[i], k) for i in range(3))


def head(p: QPainter, x: float, y: float, beam: float = 0.0, rail: bool = True, ring: float = 0.0,
         ring_col: QColor = CY, pilot: bool = False):
    """Laser head from above on its gantry rail; beam > 0 draws the burning spot, pilot a small red dot."""
    if rail:
        machine_pics.gantry(p, QRectF(8, 0, VW - 16, VH), y)
    machine_pics.head_top(p, x, y, 1.0, beam, pilot, ring, ring_col)


def label(p: QPainter, x: float, y: float, text: str, col: QColor = CY, px: int = 11, align=Qt.AlignLeft):
    p.setFont(glass.font("mono", px, QFont.Normal))
    p.setPen(col)
    fm = p.fontMetrics()
    w = fm.horizontalAdvance(text)
    ox = x - (w / 2 if align == Qt.AlignHCenter else (w if align == Qt.AlignRight else 0))
    p.drawText(QPointF(ox, y), text)


def arrow(p: QPainter, a: QPointF, b: QPointF, col: QColor = CY, dash: bool = True, w: float = 1.4):
    p.setPen(QPen(col, w, Qt.DashLine if dash else Qt.SolidLine))
    p.drawLine(a, b)
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    p.setPen(QPen(col, w))
    for s in (-0.45, 0.45):
        p.drawLine(b, QPointF(b.x() - 8 * math.cos(ang + s), b.y() - 8 * math.sin(ang + s)))


def check(p: QPainter, x: float, y: float, r: float, k: float = 1.0, col: QColor = GREEN):
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_c(col, 120), 1.4))
    p.drawEllipse(QPointF(x, y), r, r)
    p.setPen(QPen(col, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    pts = [QPointF(x - r * 0.45, y + r * 0.02), QPointF(x - r * 0.1, y + r * 0.38), QPointF(x + r * 0.5, y - r * 0.32)]
    if k >= 1:
        p.drawPolyline(QPolygonF(pts))
    elif k > 0:
        p.drawPolyline(QPolygonF(pts[:2] if k < 0.6 else pts))


def crosses_now() -> list:
    """As many crosses as the job has (SceneWidget.crosses), three when nothing else is said."""
    return (CROSSES + MORE_CROSSES)[:_CROSSES_N]


def crosses_world(pose) -> list[QPointF]:
    return [to_world(pose, x, y) for x, y in crosses_now()]


def bbox(points, pad: float) -> QRectF:
    xs = [q.x() for q in points]
    ys = [q.y() for q in points]
    return QRectF(min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad)


def brackets(p: QPainter, r: QRectF, col: QColor = CY, ln: float = 14.0, w: float = 2.0, dashed: bool = True):
    if dashed:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_c(col, 150), 1.1, Qt.DashLine))
        p.drawRect(r)
    p.setPen(QPen(col, w, Qt.SolidLine, Qt.SquareCap))
    for (cx, cy, sx, sy) in ((r.left(), r.top(), 1, 1), (r.right(), r.top(), -1, 1),
                             (r.left(), r.bottom(), 1, -1), (r.right(), r.bottom(), -1, -1)):
        p.drawLine(QPointF(cx, cy), QPointF(cx + sx * ln, cy))
        p.drawLine(QPointF(cx, cy), QPointF(cx, cy + sy * ln))


_CROSSES_N = 3


def board_scene(p: QPainter, pose, burnt: float = 0.62, plan: bool = True, cross_glow: float = 0.0,
                cross_col=None, cross_rings=None, crosses: bool = True):
    p.save()
    with_pose(p, pose)
    board_base(p)
    motif(p, burnt, plan)
    for i, (x, y) in enumerate(crosses_now() if crosses else ()):
        col = cross_col[i] if isinstance(cross_col, list) else cross_col
        ring = cross_rings[i] if cross_rings else 0.0
        cross(p, x, y, 6.5, col, cross_glow, ring)
    p.restore()


def _progress_bar(p: QPainter, x: float, y: float, w: float, k: float, col: QColor = CY):
    p.setPen(QPen(QColor(150, 200, 235, 80), 1))
    p.setBrush(QColor(0, 0, 0, 90))
    p.drawRect(QRectF(x, y, w, 6))
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawRect(QRectF(x + 1, y + 1, (w - 2) * k, 4))


# ------------------------------------------------------------------ scenes: resume a job
def scene_go_same(p: QPainter, t: float):
    """Resume without registration marks: the board lies as it lay, nothing was measured (no crosses, no ticks);
    the head burns on from just before the break."""
    table(p)
    prog = lerp(0.55, 1.0, seg(t, 0.2, 0.98))
    board_scene(p, POSE_A, burnt=max(0.62, prog) if t > 0.2 else 0.62, plan=False, crosses=False)
    hx = POSE_A[0] + MOTIF_L + (MOTIF_R - MOTIF_L) * (prog if t > 0.2 else 0.55)
    head(p, hx, POSE_A[1] + 4, beam=0.85 if 0.2 < t and prog < 1 else 0.0)


def scene_stop(p: QPainter, t: float):
    """The job stops: the head burns the motif from the left, halts at 62 %, amber pause mark pulses."""
    table(p)
    run = seg(t, 0.02, 0.5)
    prog = 0.62 * run
    board_scene(p, POSE_A, burnt=prog)
    hx = POSE_A[0] + MOTIF_L + (MOTIF_R - MOTIF_L) * prog
    hy = POSE_A[1] + 4
    stopped = t > 0.5
    head(p, hx, hy, beam=0.0 if stopped else 0.9)
    if stopped:
        k = 0.5 + 0.5 * math.sin((t - 0.5) * 6.28 * 2.2)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_c(AMBER, int(110 + 120 * k)), 1.8))
        p.drawEllipse(QPointF(hx, hy + 2), 22 + 5 * k, 22 + 5 * k)
        p.setPen(Qt.NoPen)
        p.setBrush(_c(AMBER, 235))
        p.drawRect(QRectF(hx - 6, hy - 40, 4.5, 14))
        p.drawRect(QRectF(hx + 2, hy - 40, 4.5, 14))
        p.setPen(QPen(_c(AMBER, 160), 1))
        p.setBrush(QColor(4, 10, 18, 235))
        p.drawRoundedRect(QRectF(hx - 24, hy + 30, 48, 20), 3, 3)
        label(p, hx, hy + 44, "62 %", AMBER, 13, Qt.AlignHCenter)
    _progress_bar(p, 190, 182, 140, 0.62 * run, AMBER if stopped else CY)


def scene_ready(p: QPainter, t: float):
    """Homing to the front-left corner switch, then a small side view measures the surface height (Z)."""
    table(p)
    ox, oy = 26.0, VH - 26.0
    go = seg(t, 0.05, 0.5)
    hx, hy = lerp(300, ox + 4, go), lerp(70, oy - 4, go)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_c(CY, 70), 1.2, Qt.DashLine))
    p.drawLine(QPointF(300, 70), QPointF(ox, oy))
    flash = seg(t, 0.5, 0.62) * (1 - seg(t, 0.85, 1.0))
    p.setPen(QPen(_c(GREEN if flash > 0.3 else CY, 150 + int(90 * flash)), 1.6))
    p.drawEllipse(QPointF(ox, oy), 9 + 4 * flash, 9 + 4 * flash)
    label(p, ox + 14, oy - 8, "0", GREEN if t > 0.5 else CY, 13)
    head(p, hx, hy)
    if t > 0.5:                                          # side view inset: nozzle touches the board surface
        a = seg(t, 0.52, 0.62) * (1 - seg(t, 0.92, 1.0))
        r = QRectF(384, 34, 112, 104)
        p.setPen(QPen(_c(CY, int(140 * a)), 1))
        p.setBrush(QColor(4, 10, 18, int(215 * a)))
        p.drawRect(r)
        p.setOpacity(a)
        down = seg(t, 0.6, 0.8)
        top = lerp(r.top() + 14, r.top() + 50, down)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(196, 154, 96))
        p.drawRect(QRectF(r.left() + 10, r.bottom() - 30, r.width() - 20, 14))
        p.setBrush(QColor("#4a6078"))
        p.drawPolygon(QPolygonF([QPointF(r.center().x() - 11, top), QPointF(r.center().x() + 11, top),
                                 QPointF(r.center().x() + 4, top + 22), QPointF(r.center().x() - 4, top + 22)]))
        p.setPen(QPen(CY, 1.4))
        p.drawLine(QPointF(r.center().x() + 22, r.top() + 12), QPointF(r.center().x() + 22, r.bottom() - 30))
        label(p, r.center().x() + 28, r.top() + 36, "Z", CY, 12)
        if down > 0.97:
            check(p, r.right() - 16, r.top() + 14, 8, 1.0)
        p.setOpacity(1)


def scene_moved(p: QPainter, t: float):
    """The board is pushed and turned on the table; the ghost shows where it lay, the crosses are marked."""
    table(p)
    k = seg(t, 0.12, 0.5) * (1 - seg(t, 0.9, 1.0))
    pose = mix_pose(POSE_A, POSE_B, k)
    # ghost of the old position
    p.save()
    with_pose(p, POSE_A)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_c(CY, 120), 1.2, Qt.DashLine))
    p.drawRoundedRect(QRectF(-BOARD_W / 2, -BOARD_H / 2, BOARD_W, BOARD_H), 3, 3)
    for x, y in crosses_now():
        p.setPen(QPen(_c(CY, 120), 1.2, Qt.DashLine))
        p.drawLine(QPointF(x - 6, y), QPointF(x + 6, y))
        p.drawLine(QPointF(x, y - 6), QPointF(x, y + 6))
    p.restore()
    board_scene(p, pose, burnt=0.62, cross_glow=1.0 if k > 0.05 else 0.0)
    if 0.02 < k < 0.98:
        arrow(p, QPointF(POSE_A[0] - 30, POSE_A[1] + 78), QPointF(lerp(POSE_A[0] - 30, POSE_B[0] - 30, 1) + 6,
                                                                  POSE_B[1] + 78), CY)
    cur = crosses_world(pose)
    if k > 0.95:
        for q in cur:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(_c(AMBER, 230), 1.6))
            p.drawEllipse(q, 11, 11)


def scene_frame(p: QPainter, t: float):
    """A frame is drawn around the three crosses: it contracts from a wide frame onto the group, crosses get rings."""
    table(p)
    pts = crosses_world(POSE_B)
    tight = bbox(pts, 20)
    wide = QRectF(60, 20, 400, 160)
    k = seg(t, 0.15, 0.62)
    a = seg(t, 0.12, 0.2)
    r = QRectF(lerp(wide.left(), tight.left(), k), lerp(wide.top(), tight.top(), k),
               lerp(wide.width(), tight.width(), k), lerp(wide.height(), tight.height(), k))
    done = seg(t, 0.62, 0.8)
    pulse = 0.5 + 0.5 * math.sin(t * 6.28 * 3)
    board_scene(p, POSE_B, burnt=0.62, cross_glow=0.4 + 0.6 * done,
                cross_rings=[(10 + 3 * pulse) * done] * 6 if done > 0 else None)
    p.setOpacity(a)
    brackets(p, r, CY if done < 1 else GREEN)
    p.setOpacity(1)
    if k < 0.98:                                       # mouse pointer dragging the lower right corner
        pt = QPointF(r.right() + 4, r.bottom() + 4)
        poly = QPolygonF([pt, QPointF(pt.x() + 12, pt.y() + 5), QPointF(pt.x() + 6, pt.y() + 7),
                          QPointF(pt.x() + 9, pt.y() + 14), QPointF(pt.x() + 6, pt.y() + 15),
                          QPointF(pt.x() + 3, pt.y() + 8), QPointF(pt.x(), pt.y() + 11)])
        p.setPen(QPen(QColor(10, 20, 30), 1))
        p.setBrush(QColor(240, 250, 255))
        p.drawPolygon(poly)
    if done > 0.9:
        label(p, r.center().x(), r.top() - 6, f"{len(pts)} x", GREEN, 12, Qt.AlignHCenter)


def scene_find(p: QPainter, t: float):
    """Head drives to cross 1, 2, 3; the camera ring appears and each cross turns green (beam stays off)."""
    table(p)
    pts = crosses_world(POSE_B)
    way = [QPointF(400, 150)] + pts
    n = max(1, len(pts))
    step = 0.81 / n
    cols = []
    rings = []
    hx, hy = way[0].x(), way[0].y()
    ringk = 0.0
    for i in range(len(pts)):
        a, b = 0.04 + i * step, 0.04 + i * step + 0.13 * 3 / max(3, n)
        s = seg(t, a, b)
        if t >= a:
            hx, hy = lerp(way[i].x(), way[i + 1].x(), s), lerp(way[i].y(), way[i + 1].y(), s)
        found = t > b + 0.1
        cols.append(GREEN if found else None)
        rings.append(0.0)
        if b < t <= b + 0.14:
            ringk = (t - b) / 0.14
    board_scene(p, POSE_B, burnt=0.62, cross_col=[c if c else QColor(48, 24, 8) for c in cols], cross_glow=0.0)
    for i, c in enumerate(cols):
        if c is not None:
            check(p, pts[i].x() + 14, pts[i].y() - 12, 6, 1.0)
    p.save()
    head(p, hx, hy, ring=14 * ringk + 6 if ringk > 0 else 0.0, pilot=True)
    p.restore()
    if t > 0.9:
        label(p, 260, 190, "OK", GREEN, 12, Qt.AlignHCenter)


def scene_go(p: QPainter, t: float):
    """The plan outline snaps onto the board, then the head burns on from just before the break."""
    table(p)
    snap = seg(t, 0.02, 0.28)
    opose = mix_pose(POSE_A, POSE_B, snap)
    prog = lerp(0.55, 1.0, seg(t, 0.32, 0.98))
    burnt = max(0.62, prog) if t > 0.32 else 0.62
    board_scene(p, POSE_B, burnt=burnt, plan=False, cross_col=[GREEN] * 6)
    p.save()                                            # plan outline in the pose it was planned at
    with_pose(p, opose)
    pen = QPen(_c(CY, 255 if snap < 1 else 170), 1.4, Qt.DashLine)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawPath(motif_path())
    p.restore()
    if t > 0.3:
        w = to_world(POSE_B, MOTIF_L + (MOTIF_R - MOTIF_L) * prog, 4)
        head(p, w.x(), w.y(), beam=0.85 if prog < 1 else 0.0)
    else:
        w = to_world(POSE_B, MOTIF_L + (MOTIF_R - MOTIF_L) * 0.55, 4)
        head(p, w.x(), w.y())
    for q in crosses_world(POSE_B):
        check(p, q.x() + 14, q.y() - 12, 5, 1.0)
    if t > 0.97:
        check(p, 470, 40, 12, 1.0)


# ------------------------------------------------------------------ scenes: setup assistant
def scene_link(p: QPainter, t: float):
    """Computer and laser connected by a cable; data pulses run along it."""
    table(p)
    pc = QRectF(30, 28, 56, 40)
    p.setPen(QPen(_c(CY, 200), 1.4))
    p.setBrush(QColor(8, 20, 34, 230))
    p.drawRoundedRect(pc, 3, 3)
    p.drawLine(QPointF(pc.center().x() - 14, pc.bottom() + 8), QPointF(pc.center().x() + 14, pc.bottom() + 8))
    label(p, pc.center().x(), pc.center().y() + 4, "PC", CY, 12, Qt.AlignHCenter)
    hx, hy = 330.0, 120.0
    path = QPainterPath(QPointF(pc.right(), pc.center().y()))
    path.cubicTo(QPointF(180, 40), QPointF(200, 120), QPointF(hx - 18, hy))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_c(CY, 110), 1.5))
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    if t >= 0:
        p.setBrush(CY)
        for i in range(4):
            q = path.pointAtPercent((t + i / 4) % 1)
            p.drawRoundedRect(QRectF(q.x() - 5, q.y() - 2, 10, 4), 1, 1)
    head(p, hx, hy)


def scene_origin(p: QPainter, t: float):
    """The zero point: bottom-left corner of the table lights up, X and Y arrows start there."""
    table(p)
    ox, oy = 34.0, VH - 34.0
    k = 0.5 + 0.5 * math.sin(t * 6.28 * 2)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_c(CY, 120 + int(110 * k)), 1.6))
    p.drawEllipse(QPointF(ox, oy), 10 + 6 * k, 10 + 6 * k)
    p.setPen(QPen(_c(WHITE, 240), 1.8))
    p.drawEllipse(QPointF(ox, oy), 7, 7)
    label(p, ox - 3.5, oy + 4.5, "0", WHITE, 11)
    arrow(p, QPointF(ox + 16, oy), QPointF(ox + 150 * (0.6 + 0.4 * seg(t, 0, 0.5)), oy), CY, False)
    arrow(p, QPointF(ox, oy - 16), QPointF(ox, oy - 120 * (0.6 + 0.4 * seg(t, 0, 0.5))), CY, False)
    label(p, ox + 160, oy + 4, "X", CY, 12)
    label(p, ox - 4, oy - 132, "Y", CY, 12)
    head(p, ox + 70 + 10 * math.sin(t * 6.28), oy - 52, rail=False)


WHITE = QColor("#EEF8FF")


def scene_area(p: QPainter, t: float):
    """The head drives the outline of the work area slowly; the trace stays, width and height are measured."""
    table(p, ruler=False)
    x0, y0, x1, y1 = 40.0, 40.0, 480.0, 162.0
    corners = [QPointF(x0, y1), QPointF(x1, y1), QPointF(x1, y0), QPointF(x0, y0), QPointF(x0, y1)]
    lens = [math.hypot(corners[i + 1].x() - corners[i].x(), corners[i + 1].y() - corners[i].y()) for i in range(4)]
    total = sum(lens)
    d = seg(t, 0.03, 0.92) * total
    path = QPainterPath(corners[0])
    pos = corners[0]
    acc = 0.0
    for i in range(4):
        if d <= acc:
            break
        take = min(lens[i], d - acc)
        f = take / lens[i]
        pos = QPointF(lerp(corners[i].x(), corners[i + 1].x(), f), lerp(corners[i].y(), corners[i + 1].y(), f))
        path.lineTo(pos)
        acc += lens[i]
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_c(CY, 70), 5))
    p.drawPath(path)
    p.setPen(QPen(CY, 1.6))
    p.drawPath(path)
    for switch in corners[:4]:
        distance = math.hypot(pos.x() - switch.x(), pos.y() - switch.y())
        p.setPen(QPen(_c(CY, 160), 1))
        p.setBrush(QColor("#162a40"))
        sensor = QPointF(switch.x() + (23 if switch.x() == x1 else -23), switch.y())
        p.drawRoundedRect(QRectF(sensor.x() - 6, sensor.y() - 9, 12, 18), 2, 2)
        p.setBrush(GREEN if distance < 15 else QColor("#60798a"))
        p.drawEllipse(sensor, 3, 3)
    head(p, pos.x(), pos.y(), rail=False)
    if t > 0.92:
        label(p, 260, y1 + 16, "W", GREEN, 12, Qt.AlignHCenter)
        label(p, x1 + 10, 104, "H", GREEN, 12)


def scene_speed(p: QPainter, t: float):
    """Head sweeping fast to and fro with speed streaks and a speed gauge."""
    table(p)
    x = 260 + 170 * math.sin(t * 6.28 * 2)
    v = math.cos(t * 6.28 * 2)
    for i in range(1, 7):
        sx = x - v * i * 11
        p.setPen(QPen(_c(CY, int(90 - i * 12)), 2))
        p.drawLine(QPointF(sx - 6, 78 + i % 3 * 6), QPointF(sx, 78 + i % 3 * 6))
    head(p, x, 100)
    g = QPointF(440, 152)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_c(CY, 110), 3))
    p.drawArc(QRectF(g.x() - 34, g.y() - 34, 68, 68), 200 * 16, -220 * 16)
    ang = math.radians(200 - 220 * (0.5 + 0.5 * abs(v)))
    p.setPen(QPen(AMBER, 2))
    p.drawLine(g, QPointF(g.x() + 28 * math.cos(ang), g.y() - 28 * math.sin(ang)))
    label(p, g.x(), g.y() + 24, "mm/min", CY, 10, Qt.AlignHCenter)


def scene_z_table(p: QPainter, t: float):
    """Like scene_z, but the head stands and the table comes up to it (lifting table)."""
    scene_z(p, t, lift=True)


def _z_head_and_board(p, mid, ny, surf):
    p.save()
    p.translate(260, surf + 9)
    board_base(p, 400, 18, shadow=False)
    p.restore()
    machine_pics.head_side(p, mid, ny, 0.62)


def scene_z(p: QPainter, t: float, lift: bool = False):
    """Side view: nozzle drives down to the material, touches it, and goes back up; focus beam cone below."""
    table(p, ruler=False)
    mid = 260.0
    cyc = 0.5 - 0.5 * math.cos(t * 6.28)
    if lift:
        ny = 62.0
        surf = lerp(160, ny + 40, cyc)
    else:
        surf = 150.0
        ny = lerp(48, surf - 40, cyc)
    _z_head_and_board(p, mid, ny, surf)
    focus = ny + 40
    spread = (surf - focus) * 0.14
    cone = QLinearGradient(mid, ny, mid, surf)
    cone.setColorAt(0, _c(CY, 35))
    cone.setColorAt(40 / (surf - ny), _c(CY, 245))
    if spread > 0.01:
        cone.setColorAt(1, _c(CY, 65))
    p.setBrush(QBrush(cone))
    p.setPen(QPen(_c(CY, 155), 0.8))
    for height, radius in ((ny, 5), (surf, spread)):
        p.drawPolygon(QPolygonF([QPointF(mid - radius, height), QPointF(mid, focus),
                                 QPointF(mid + radius, height)]))
    p.setBrush(QColor("#ecffff"))
    p.drawEllipse(QPointF(mid, focus), 2, 2)
    p.setPen(QPen(_c(CY, 180), 2))
    p.drawLine(QPointF(mid - spread - 1, surf), QPointF(mid + spread + 1, surf))
    p.setPen(QPen(CY, 1.4))
    p.drawLine(QPointF(mid + 70, 24), QPointF(mid + 70, surf))
    arrow(p, QPointF(mid + 70, 50), QPointF(mid + 70, 24), CY, False)
    label(p, mid + 78, 90, "Z", CY, 13)


def _z_side(p: QPainter, ny: float, surf: float = 150.0, mid: float = 260.0, beam: bool = False):
    """The side view of scene_z without its moving parts: board, head at height ny, optional focus cone."""
    _z_head_and_board(p, mid, ny, surf)
    if beam:
        focus = ny + 40
        spread = abs(surf - focus) * 0.14
        p.setBrush(_c(CY, 120))
        p.setPen(QPen(_c(CY, 155), 0.8))
        p.drawPolygon(QPolygonF([QPointF(mid - 5, ny), QPointF(mid, focus), QPointF(mid + 5, ny)]))
        p.drawPolygon(QPolygonF([QPointF(mid - spread, surf), QPointF(mid, focus), QPointF(mid + spread, surf)]))


def _direction_demo(p, phase, lift=False, compare=False):
    from .texts import t as tx
    table(p, ruler=False)
    if compare:
        # Both outcomes are examples. No indication of what the physical motor did.
        for center, change, key in ((135, 14, "near"), (385, -14, "far")):
            p.save()
            p.translate(center, 20)
            p.scale(.55, .72)
            p.translate(-260, 0)
            _z_side(p, 82 if lift else 82+change, 150-change if lift else 150)
            y = 150 if lift else 82
            p.setPen(QPen(AMBER, 2, Qt.DashLine))
            p.drawLine(QPointF(170, y), QPointF(350, y))
            arrow(p, QPointF(340, y), QPointF(340, y-change if lift else y+change), CY, False, 2)
            p.restore()
            label(p, center, 174, tx("guide."+key), px=14, align=Qt.AlignHCenter)
    else:
        d = 22*seg(phase, .15, .65)
        _z_side(p, 76 if lift else 76+d, 150-d if lift else 150)
        a,b = (150,128) if lift else (76,98)
        arrow(p, QPointF(330,a), QPointF(330,b), CY, False, 2)
        label(p, 345, (a+b)/2+4, "1 mm", px=14)


def scene_z_check(p: QPainter, t: float):
    """Height check without the focus cone. The probe does not switch on a beam."""
    table(p, ruler=False)
    ny = lerp(62, 110, t)
    _z_side(p, ny)
    p.setPen(QPen(CY, 1.4))
    p.drawLine(QPointF(330, ny), QPointF(330, 150))
    arrow(p, QPointF(330, ny + 18), QPointF(330, ny), CY, False)
    arrow(p, QPointF(330, 132), QPointF(330, 150), CY, False)
    label(p, 338, (ny + 150) / 2, "Z", CY, 13)


def scene_z_manual(p: QPainter, t: float):
    """Focus by hand: a spacer slides under the nozzle, the head is lowered onto it, the spacer comes out."""
    from .texts import t as tx
    table(p, ruler=False)
    surf, gap, mid = 150.0, 40.0, 260.0
    k_in, k_down, k_out = seg(t, 0.05, 0.3), seg(t, 0.35, 0.6), seg(t, 0.7, 0.9)
    ny = lerp(70, surf - gap, k_down)
    _z_side(p, ny, surf, mid)
    sx = lerp(80, mid - 16, k_in) + lerp(0, -200, k_out)          # the spacer, as tall as the focus distance
    p.setPen(QPen(_c(AMBER, 230), 1.2))
    p.setBrush(_c(AMBER, 150))
    p.drawRect(QRectF(sx, surf - gap, 32, gap))
    if k_out < 0.5:
        label(p, sx - 10, surf - gap - 8, tx("scene.z.spacer"), AMBER, 11)


def scene_z_unknown(p: QPainter, t: float):
    """Not known yet how this laser focuses: head and table each with a question mark, nothing is burnt
    (the page only asks for the kind of machine)."""
    table(p, ruler=False)
    surf, mid = 150.0, 260.0
    _z_side(p, 80.0, surf, mid)
    pulse = 0.5 + 0.5 * math.sin(t * 6.28)
    col = _c(CY, int(110 + 120 * pulse))
    for x, y0, y1 in ((mid + 60, 30, 70), (mid + 150, surf - 30, surf + 18)):    # can the head move? the table?
        p.setPen(QPen(col, 1.4, Qt.DashLine))
        p.drawLine(QPointF(x, y0), QPointF(x, y1))
        arrow(p, QPointF(x, (y0 + y1) / 2), QPointF(x, y0), col, False)
        arrow(p, QPointF(x, (y0 + y1) / 2), QPointF(x, y1), col, False)
        label(p, x + 8, (y0 + y1) / 2 + 5, "?", col, 16)


def scene_camera(p: QPainter, t: float):
    """Camera above the table: viewing cone and a scan line move over the board and its crosses."""
    table(p)
    board_scene(p, POSE_A, burnt=0.62)
    _camera_scan(p, t, crosses_world(POSE_A))


def scene_align(p: QPainter, t: float):
    """The overview pattern, then a photo with the head out of the way."""
    from ..camera.calib import alignment_targets

    table(p)
    w, h = 380, 140
    p.save()
    p.translate(VW / 2, VH / 2)
    board_base(p, w, h)
    p.restore()
    points = [QPointF(x + (VW - w) / 2, y + (VH - h) / 2) for x, y in alignment_targets("auto", w, h)]
    park = QPointF(40, 20)
    pos = park
    photo = 0.64
    phase = t / photo * (len(points) + 1)
    for i, point in enumerate(points):
        cross(p, point.x(), point.y(), col=CY if phase < i + 0.6 else BURN)
        pos = pos + (point - pos) * seg(phase, i, i + 0.6)
    pos = pos + (park - pos) * seg(phase, len(points), len(points) + 1)
    burning = phase < len(points) and phase % 1 >= 0.6
    head(p, pos.x(), pos.y() - 2, beam=0.8 if burning else 0.0)
    if t >= photo:
        _camera_scan(p, 0.5 * (t - photo) / (1 - photo), points)


def _camera_scan(p: QPainter, t: float, points):
    cx = 260.0
    p.setPen(Qt.NoPen)
    g = QLinearGradient(QPointF(cx, 8), QPointF(cx, 190))
    g.setColorAt(0, _c(CY, 90))
    g.setColorAt(1, _c(CY, 10))
    p.setBrush(QBrush(g))
    p.drawPolygon(QPolygonF([QPointF(cx - 10, 14), QPointF(cx + 10, 14), QPointF(440, 192), QPointF(80, 192)]))
    p.setPen(QPen(QColor(150, 215, 255, 220), 1.2))
    p.setBrush(QColor("#243448"))
    p.drawRoundedRect(QRectF(cx - 14, 4, 28, 16), 3, 3)
    p.setBrush(QColor("#08121c"))
    p.drawEllipse(QPointF(cx, 20), 6, 6)
    sy = 40 + 140 * (0.5 - 0.5 * math.cos(t * 6.28))
    tail = sy + (-32 if t < 0.5 else 32)
    sweep = QLinearGradient(cx, sy, cx, tail)
    sweep.setColorAt(0, _c(CY, 78))
    sweep.setColorAt(1, _c(CY, 0))
    p.fillRect(QRectF(60, min(sy, tail), 400, 32), QBrush(sweep))
    for point in points:
        distance = sy - point.y()
        radius = 10 + min(8, abs(distance) * 0.25)
        brackets(p, QRectF(point.x() - radius, point.y() - radius, 2 * radius, 2 * radius),
                 GREEN if distance >= 0 else CY, ln=6, w=1.5, dashed=False)
    p.setPen(QPen(_c(CY, 230), 1.6))
    p.drawLine(QPointF(60, sy), QPointF(460, sy))


def scene_done(p: QPainter, t: float):
    """Finished: the board with its burnt motif and a green check ring that pulses."""
    table(p)
    board_scene(p, POSE_A, burnt=1.0, plan=False, cross_col=[GREEN] * 6)
    k = seg(t, 0.1, 0.4)
    check(p, 436, 52, 22 + 2 * math.sin(t * 6.28 * 2), k)


SCENES = {                                       # name: (function, typical moment for the static picture)
    "stop": (scene_stop, 0.8), "ready": (scene_ready, 0.75), "moved": (scene_moved, 0.7), "frame": (scene_frame, 0.8),
    "found": (scene_find, 0.7), "go": (scene_go, 0.6), "link": (scene_link, 0.2), "origin": (scene_origin, 0.1),
    "area": (scene_area, 0.55), "speed": (scene_speed, 0.1), "z": (scene_z, 0.5), "z_table": (scene_z_table, 0.5),
    "direction_head": (_direction_demo, .4),
    "direction_table": (lambda p, t: _direction_demo(p, t, True), .4),
    "compare_head": (lambda p, t: _direction_demo(p, t, False, True), .4),
    "compare_table": (lambda p, t: _direction_demo(p, t, True, True), .4),
    "z_check": (scene_z_check, 0.5), "z_manual": (scene_z_manual, 0.5), "z_unknown": (scene_z_unknown, 0.5), "camera": (scene_camera, 0.4),
    "align": (scene_align, 0.96), "done": (scene_done, 0.6), "go_same": (scene_go_same, 0.6),
}


class SceneWidget(QWidget):
    """Plays one scene (a key of SCENES) in a rounded dark picture frame; static when effects are reduced."""

    PERIOD_MS = 6000

    def __init__(self, scene: str = "stop", parent=None):
        super().__init__(parent)
        self.setMinimumHeight(110)          # grows when there is room; a small window must not scroll (B15)
        self.setMaximumHeight(230)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)
        self.scene = scene if scene in SCENES else "stop"
        self.t = SCENES[self.scene][1]
        self._still = None
        self._clock = 0
        self._tm = QTimer(self)
        self._tm.setInterval(40)
        self._tm.timeout.connect(self._tick)

    def set_scene(self, scene: str):
        if scene in SCENES and scene != self.scene:
            self.scene = scene
            self._clock = 0
            self.t = SCENES[scene][1] if glass.REDUCE_EFFECTS else 0.0
            self.update()

    def still(self, scene: str, at: float):
        """Keep a single explanatory frame, also when the page is opened again."""
        if self.scene != scene or self._still != at:
            self.set_scene(scene)
            self._still = at
            self.sync_effects()

    def set_time(self, t: float):
        self.t = t % 1.0
        self.update()

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(520, 200)

    def showEvent(self, e):
        super().showEvent(e)
        self.sync_effects()

    def transfer(self, active):
        self._transferring = active
        self.sync_effects()

    def sync_effects(self):
        if self._still is not None:
            self._tm.stop()
            self.set_time(self._still)
        elif self.scene == "link" and not getattr(self, "_transferring", False):
            self._tm.stop()
            self.t = -1
            self.update()
        elif self.isVisible() and not glass.REDUCE_EFFECTS:
            self._tm.start()
        else:
            self._tm.stop()
            self.t = SCENES[self.scene][1]
            self.update()

    def hideEvent(self, e):
        self._tm.stop()
        super().hideEvent(e)

    def _tick(self):
        if glass.REDUCE_EFFECTS:
            self._tm.stop()
            return
        self._clock += self._tm.interval()
        self.t = (self._clock % self.PERIOD_MS) / self.PERIOD_MS
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(r, 3, 3)
        p.setClipPath(clip)
        p.fillRect(r, QColor(0, 0, 0, 72))
        s = min(r.width() / VW, r.height() / VH)
        p.translate(r.center().x() - VW * s / 2, r.center().y() - VH * s / 2)
        p.scale(s, s)
        global _CROSSES_N
        c = getattr(self, "crosses", True)              # a number, or yes/no: a job without registration marks shows none
        _CROSSES_N = 3 if c is True else max(0, min(6, int(c)))
        try:
            SCENES[self.scene][0](p, self.t)
        finally:
            _CROSSES_N = 3
        p.resetTransform()
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(glass.GLASS_EDGE, 1))
        p.drawRoundedRect(r, 3, 3)
        p.end()
