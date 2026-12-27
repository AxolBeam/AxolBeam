"""Small example pictures for the info pop-ups (drawn, no files): what a button does, shown instead of told."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

W, H = 104, 64
CY = QColor(79, 209, 255)
GREY = QColor(86, 88, 92)
LINE = QColor(255, 255, 255, 40)
WOOD = QColor(172, 128, 82)
_cache: dict = {}


def _picture(width, height):
    # Keep logical dimensions fixed when moving between standard and HiDPI screens.
    pm = QPixmap(2 * width, 2 * height)
    pm.setDevicePixelRatio(2)
    return pm


def _for_screen(pm, scale):
    if pm is None or scale >= 2:
        return pm
    size = pm.deviceIndependentSize() * scale
    result = pm.scaled(size.toSize(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    result.setDevicePixelRatio(scale)
    return result


def _base():
    pm = _picture(W, H)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(150, 172, 205, 90), 1))
    p.setBrush(QColor(12, 22, 38))
    p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 4, 4)
    return pm, p


def _grid(p, r):
    p.setPen(QPen(LINE, 1))
    x = r.left()
    while x <= r.right():
        p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        x += 8
    y = r.top()
    while y <= r.bottom():
        p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        y += 8


def _bed(p, plate=True, rot=0.0, faint=False):
    r = QRectF(8, 8, W - 16, H - 16)
    p.setPen(Qt.NoPen)
    p.setBrush(GREY)
    p.drawRect(r)
    _grid(p, r)
    if plate:
        p.save()
        p.translate(W * 0.52, H * 0.52)
        p.rotate(rot)
        p.setBrush(QColor(WOOD.red(), WOOD.green(), WOOD.blue(), 120 if faint else 255))
        p.setPen(QPen(QColor(110, 80, 50), 1))
        p.drawRect(QRectF(-26, -15, 52, 30))
        p.restore()
    return r


def _arrow(p, a, b, col=CY, w=1.6):
    p.setPen(QPen(col, w, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(a, b)
    import math
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    for d in (2.5, -2.5):
        p.drawLine(b, QPointF(b.x() - 6 * math.cos(ang + d * 0.12), b.y() - 6 * math.sin(ang + d * 0.12)))


def _cam(p, x, y, col=CY):
    p.setPen(QPen(col, 1.5))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(x, y + 3, 14, 9), 2, 2)
    p.drawEllipse(QPointF(x + 7, y + 7.5), 2.6, 2.6)
    p.drawRect(QRectF(x + 3, y, 6, 3))


def example(kind: str, scale: float = 1.0) -> QPixmap:
    key = ("example", kind, scale)
    if key in _cache:
        return _cache[key]
    pm, p = _base()
    c = QPointF(W / 2, H / 2)
    dash = QPen(CY, 1.6, Qt.DashLine)
    if kind == "photo":
        _bed(p)
        _cam(p, W - 24, 10)
    elif kind == "live":
        _bed(p, rot=3)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 80, 80))
        p.drawEllipse(QPointF(18, 16), 4, 4)
        p.setPen(QColor(255, 255, 255))
        p.drawText(QPointF(25, 20), "LIVE")
    elif kind == "trace":
        _bed(p, plate=False)
        path = QPainterPath()
        import math
        for i in range(10):
            a = i * math.pi / 5 - math.pi / 2
            rr = 22 if i % 2 == 0 else 10
            q = QPointF(c.x() + rr * math.cos(a), c.y() + rr * math.sin(a))
            path.moveTo(q) if i == 0 else path.lineTo(q)
        path.closeSubpath()
        p.setPen(QPen(CY, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    elif kind == "clear":
        _bed(p, faint=True)
        p.setPen(QPen(QColor(255, 120, 120), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(c.x() - 14, c.y() - 12), QPointF(c.x() + 14, c.y() + 12))
        p.drawLine(QPointF(c.x() - 14, c.y() + 12), QPointF(c.x() + 14, c.y() - 12))
    elif kind == "plate":
        _bed(p, rot=-6)
        p.setPen(dash)
        p.setBrush(QColor(79, 209, 255, 30))
        p.save()
        p.translate(c.x(), c.y())
        p.rotate(-6)
        p.drawRect(QRectF(-30, -19, 60, 38))
        p.restore()
    elif kind == "opacity":
        r = _bed(p)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(86, 88, 92, 190))
        p.drawRect(QRectF(W / 2, r.top(), r.width() / 2, r.height()))
        p.setPen(QPen(CY, 1.4))
        p.drawLine(QPointF(W / 2, r.top()), QPointF(W / 2, r.bottom()))
    elif kind == "view":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(60, 62, 66))
        p.drawRect(QRectF(8, 8, W - 16, H - 16))
        p.setBrush(WOOD)
        p.drawRect(QRectF(34, 22, 36, 22))
        p.setPen(QPen(CY, 1.8))
        p.setBrush(Qt.NoBrush)
        for (x, y, dx, dy) in ((28, 16, 1, 1), (76, 16, -1, 1), (28, 50, 1, -1), (76, 50, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + 7 * dx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + 7 * dy))
    elif kind == "park":
        _bed(p)
        p.setPen(QPen(QColor(255, 181, 71), 1.6))
        p.setBrush(QColor(255, 181, 71, 90))
        p.drawEllipse(QPointF(c.x() + 4, c.y()), 6, 6)
        _arrow(p, QPointF(c.x() + 12, c.y()), QPointF(W - 12, 14), QColor(255, 181, 71))
    elif kind == "height":
        _bed(p)
        _cam(p, W / 2 - 7, 6)
        p.setPen(QPen(CY, 1, Qt.DashLine))
        p.drawLine(QPointF(W / 2, 20), QPointF(W / 2, 40))
        _arrow(p, QPointF(W - 20, 22), QPointF(W - 20, 44))
    elif kind in ("move", "size", "rotate", "shear", "snap_objects", "snap_grid"):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawRoundedRect(QRectF(4, 4, W - 8, H - 8), 3, 3)
        sq = QRectF(c.x() - 15, c.y() - 11, 30, 22)
        p.setPen(QPen(QColor(220, 230, 245), 1.6))
        p.setBrush(QColor(79, 209, 255, 36))
        if kind == "move":
            p.drawRect(sq)
            for a, b in ((QPointF(c.x() + 18, c.y()), QPointF(c.x() + 42, c.y())),
                         (QPointF(c.x() - 18, c.y()), QPointF(c.x() - 42, c.y())),
                         (QPointF(c.x(), c.y() - 14), QPointF(c.x(), 8)),
                         (QPointF(c.x(), c.y() + 14), QPointF(c.x(), H - 8))):
                _arrow(p, a, b)
        elif kind == "size":
            p.drawRect(sq)
            p.setBrush(CY)
            p.setPen(Qt.NoPen)
            for q in (sq.topLeft(), sq.topRight(), sq.bottomLeft(), sq.bottomRight()):
                p.drawRect(QRectF(q.x() - 2.5, q.y() - 2.5, 5, 5))
            _arrow(p, sq.bottomRight() + QPointF(3, 3), QPointF(W - 10, H - 8))
        elif kind == "rotate":
            p.save()
            p.translate(c)
            p.rotate(-18)
            p.drawRect(QRectF(-15, -11, 30, 22))
            p.restore()
            p.setPen(QPen(CY, 1.6))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(c.x() - 28, c.y() - 24, 56, 48), 20 * 16, 70 * 16)
            _arrow(p, QPointF(c.x() + 20, c.y() - 20), QPointF(c.x() + 27, c.y() - 11))
        elif kind == "shear":
            poly = QPolygonF([QPointF(c.x() - 8, c.y() - 11), QPointF(c.x() + 22, c.y() - 11),
                              QPointF(c.x() + 8, c.y() + 11), QPointF(c.x() - 22, c.y() + 11)])
            p.drawPolygon(poly)
            _arrow(p, QPointF(c.x() - 30, c.y() - 16), QPointF(c.x() - 8, c.y() - 16))
        elif kind == "snap_objects":
            p.drawRect(QRectF(14, 14, 26, 20))
            p.drawRect(QRectF(40, 34, 26, 20))
            p.setBrush(CY)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(40, 34), 3.4, 3.4)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 55), 1))
            for gx in range(10, W - 6, 12):
                for gy in range(10, H - 6, 12):
                    p.drawPoint(QPointF(gx, gy))
            p.setPen(QPen(QColor(220, 230, 245), 1.6))
            p.drawRect(QRectF(34, 22, 36, 24))
            p.setBrush(CY)
            p.setPen(Qt.NoPen)
            for q in (QPointF(34, 22), QPointF(70, 46)):
                p.drawEllipse(q, 2.6, 2.6)
    p.end()
    pm = _for_screen(pm, scale)
    _cache[key] = pm
    return pm


# ------------------------------------------------------------------ before / after pictures for tool tips
BW, BH = 214, 78


def _shape_pen(p, col=QColor(220, 230, 245), w=1.8):
    p.setPen(QPen(col, w))
    p.setBrush(QColor(79, 209, 255, 30))


def _two(draw_before, draw_after):
    pm = _picture(BW, BH)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    for x0 in (2, BW // 2 + 8):
        p.setPen(QPen(QColor(150, 172, 205, 70), 1))
        p.setBrush(QColor(12, 22, 38))
        p.drawRoundedRect(QRectF(x0, 2, BW // 2 - 12, BH - 4), 4, 4)
    p.save()
    p.translate(2, 2)
    draw_before(p)
    p.restore()
    p.save()
    p.translate(BW // 2 + 8, 2)
    draw_after(p)
    p.restore()
    p.setPen(QPen(CY, 1.8))
    p.drawLine(QPointF(BW / 2 - 8, BH / 2), QPointF(BW / 2 + 4, BH / 2))
    p.drawLine(QPointF(BW / 2 + 4, BH / 2), QPointF(BW / 2 - 1, BH / 2 - 4))
    p.drawLine(QPointF(BW / 2 + 4, BH / 2), QPointF(BW / 2 - 1, BH / 2 + 4))
    p.end()
    return pm


def _circ(p, cx, cy, r=18):
    p.drawEllipse(QPointF(cx, cy), r, r)


def before_after(kind: str, scale: float = 1.0):
    """A before/after picture for a modifier tool, or None."""
    key = ("pair", kind, scale)
    if key in _cache:
        return _cache[key]
    cx, cy = 46, 37
    pm = None
    if kind == "union":
        pm = _two(lambda p: (_shape_pen(p), _circ(p, cx - 9, cy), _circ(p, cx + 9, cy)),
                  lambda p: (_shape_pen(p, QColor(120, 230, 160)), p.drawPath(_union_path(cx))))
    elif kind == "subtract":
        def after(p):
            path = QPainterPath()
            a = QPainterPath(); a.addEllipse(QPointF(cx - 9, cy), 18, 18)
            b = QPainterPath(); b.addEllipse(QPointF(cx + 9, cy), 18, 18)
            _shape_pen(p, QColor(120, 230, 160))
            p.drawPath(a.subtracted(b))
        pm = _two(lambda p: (_shape_pen(p), _circ(p, cx - 9, cy), p.setPen(QPen(QColor(255, 150, 150), 1.8)), _circ(p, cx + 9, cy)),
                  after)
    elif kind == "intersect":
        def after(p):
            a = QPainterPath(); a.addEllipse(QPointF(cx - 9, cy), 18, 18)
            b = QPainterPath(); b.addEllipse(QPointF(cx + 9, cy), 18, 18)
            _shape_pen(p, QColor(120, 230, 160))
            p.drawPath(a.intersected(b))
        pm = _two(lambda p: (_shape_pen(p), _circ(p, cx - 9, cy), _circ(p, cx + 9, cy)), after)
    elif kind == "weld":
        def pieces(p, joined=False):
            parts = []
            for x, y in ((-15, 6), (0, -7), (15, 6)):
                part = QPainterPath()
                part.addEllipse(QPointF(cx + x, cy + y), 14, 14)
                parts.append(part)
            if joined:
                _shape_pen(p, QColor(120, 230, 160))
                p.drawPath(parts[0].united(parts[1]).united(parts[2]))
            else:
                _shape_pen(p)
                for part in parts:
                    p.drawPath(part)
        pm = _two(pieces, lambda p: pieces(p, True))
    elif kind == "offset":
        pm = _two(lambda p: (_shape_pen(p), p.drawRoundedRect(QRectF(cx - 22, cy - 14, 44, 28), 3, 3)),
                  lambda p: (_shape_pen(p), p.drawRoundedRect(QRectF(cx - 22, cy - 14, 44, 28), 3, 3),
                             p.setPen(QPen(QColor(120, 230, 160), 1.6, Qt.DashLine)),
                             p.drawRoundedRect(QRectF(cx - 30, cy - 22, 60, 44), 8, 8)))
    elif kind == "cut_shapes":
        pm = _two(lambda p: (_shape_pen(p), p.drawRect(QRectF(cx - 22, cy - 14, 44, 28)), _circ(p, cx + 15, cy, 13)),
                  lambda p: (_shape_pen(p, QColor(120, 230, 160)), p.drawPath(_cut_path(cx - 10, cy))))
    elif kind == "break_apart":
        pm = _two(lambda p: (_shape_pen(p, QColor(255, 220, 120)), p.drawPath(_compound(cx - 12, cy))),
                  lambda p: (_shape_pen(p), p.drawRect(QRectF(cx - 36, cy - 14, 28, 28)), _circ(p, cx + 16, cy, 12)))
    elif kind == "grid_array":
        pm = _two(lambda p: (_shape_pen(p), p.drawRect(QRectF(cx - 8, cy - 6, 14, 12))),
                  lambda p: (_shape_pen(p), [p.drawRect(QRectF(cx - 36 + i * 24, cy - 26 + j * 22, 14, 12))
                                             for i in range(3) for j in range(3)]))
    elif kind == "circ_array":
        import math

        def after(p):
            _shape_pen(p)
            for i in range(6):
                a = i * math.pi / 3
                p.drawEllipse(QPointF(cx + 24 * math.cos(a), cy + 24 * math.sin(a)), 6, 6)
        pm = _two(lambda p: (_shape_pen(p), p.drawEllipse(QPointF(cx + 24, cy), 6, 6)), after)
    elif kind == "startpoint":
        def draw(start):
            def f(p):
                _shape_pen(p)
                p.drawRect(QRectF(cx - 22, cy - 14, 44, 28))
                p.setBrush(QColor(80, 220, 120)); p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(*start), 4, 4)
            return f
        pm = _two(draw((cx - 22, cy - 14)), draw((cx + 22, cy + 14)))
    elif kind == "trim":
        pm = _two(lambda p: (_shape_pen(p), p.drawLine(QPointF(10, cy), QPointF(86, cy)), p.drawLine(QPointF(48, 8), QPointF(48, 66))),
                  lambda p: (_shape_pen(p), p.drawLine(QPointF(48, cy), QPointF(86, cy)), p.drawLine(QPointF(48, 8), QPointF(48, 66))))
    elif kind == "fillet":
        def sq(r):
            def f(p):
                _shape_pen(p)
                p.drawRoundedRect(QRectF(cx - 22, cy - 14, 44, 28), r, r)
            return f
        pm = _two(sq(0), sq(9))
    elif kind == "tabs":
        def after(p):
            _shape_pen(p)
            p.drawRect(QRectF(cx - 22, cy - 14, 44, 28))
            p.setPen(QPen(QColor(12, 22, 38), 5))
            for x, y, dx, dy in ((cx, cy - 14, 6, 0), (cx, cy + 14, 6, 0), (cx - 22, cy, 0, 6), (cx + 22, cy, 0, 6)):
                p.drawLine(QPointF(x - dx, y - dy), QPointF(x + dx, y + dy))
        pm = _two(lambda p: (_shape_pen(p), p.drawRect(QRectF(cx - 22, cy - 14, 44, 28))), after)
    pm = _for_screen(pm, scale)
    _cache[key] = pm
    return pm


def _union_path(cx, cy=37):
    a = QPainterPath(); a.addEllipse(QPointF(cx - 9, cy), 18, 18)
    b = QPainterPath(); b.addEllipse(QPointF(cx + 9, cy), 18, 18)
    return a.united(b)


def _cut_path(cx, cy):
    r = QPainterPath(); r.addRect(QRectF(cx - 22, cy - 14, 44, 28))
    c = QPainterPath(); c.addEllipse(QPointF(cx + 15, cy), 13, 13)
    out = QPainterPath()
    out.addPath(r.subtracted(c))
    out.closeSubpath()
    out.addPath(r.intersected(c).translated(22, 0))
    out.closeSubpath()
    return out


def _compound(cx, cy):
    path = QPainterPath()
    path.addRect(QRectF(cx - 24, cy - 14, 28, 28))
    path.addEllipse(QPointF(cx + 28, cy), 12, 12)
    return path
