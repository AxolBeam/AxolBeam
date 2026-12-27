"""Glass look: laser control (jog pad + origin, reference, frame), symbol switches and the info pop-ups.

* ControlButtons: origin, reference run and the frame choices (rectangle / outline / selection only) in one row; every
  button forwards to the button of the Laser panel (same slots, same enabled state).
* ControlDock: the always visible dock "Lasersteuerung" above the cards. It re-hangs the existing Move card (jog pad,
  XYZ, steps) and adds ControlButtons - nothing is built twice.
* install_mode_icons: the bottom switch row (Move, Size, Rotate, Shear, Snap, Effects) as small symbol switches.
* install_text_bar: the font bar shows only with the text tool or a text selected; weld / distort as symbols.
* InfoDot / InfoPop: round "i" button with a small animated explanation (no timer while closed or with reduced effects).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QDockWidget, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

FG = "#cfe3ff"
CY = "#4FD1FF"
RED = "#ff8a8a"

BTN_QSS = """
QPushButton#glasbtn, QToolButton#glasbtn { background: rgba(255,255,255,13); border: 1px solid rgba(150,172,205,70);
    border-radius: 3px; color: #dbe8ff; font-weight: 600; padding: 0 12px; }
QPushButton#glasbtn:hover, QToolButton#glasbtn:hover { border-color: #4FD1FF; background: rgba(79,209,255,26); color: #ffffff; }
QPushButton#glasbtn:pressed, QToolButton#glasbtn:pressed, QPushButton#glasbtn:checked { background: rgba(79,209,255,46); border-color: #4FD1FF; }
QPushButton#glasbtn:disabled, QToolButton#glasbtn:disabled { color: rgba(190,215,240,77); border-color: rgba(150,172,205,30); background: transparent; }
QPushButton#glasstop { background: rgba(255,90,90,36); border: 1px solid rgba(255,120,120,140); border-radius: 3px;
    color: #ffc2c2; font-weight: 600; padding: 0 12px; }
QPushButton#glasstop:hover { background: rgba(255,90,90,70); border-color: #ff8a8a; color: #ffffff; }
QPushButton#glasstop:disabled { color: rgba(255,190,190,70); border-color: rgba(255,120,120,40); background: rgba(255,90,90,10); }
QToolButton#glassym { background: transparent; border: 1px solid rgba(150,172,205,60); border-radius: 3px; padding: 0; }
QToolButton#glassym:hover { border-color: #4FD1FF; background: rgba(79,209,255,22); }
QToolButton#glassym:checked { background: rgba(79,209,255,48); border: 1px solid #4FD1FF; }
QToolButton#glassym:disabled { border-color: rgba(150,172,205,25); }
"""


def _t(de: str) -> str:
    from .glas_widgets import _t as t
    return t(de)


def _tip(w, en: str, de: str):
    from .tips import tip
    tip(w, en, de)


def _reduced() -> bool:
    from . import glass
    return bool(glass.REDUCE_EFFECTS)


# ------------------------------------------------------------------------------------------- drawn icons
def _pen(col, w=2.0):
    pen = QPen(QColor(col), w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _arrowhead(p, x, y, dx, dy, col, s=4.0):
    a = math.atan2(dy, dx)
    pts = [QPointF(x, y), QPointF(x - s * math.cos(a - 0.5), y - s * math.sin(a - 0.5)),
           QPointF(x - s * math.cos(a + 0.5), y - s * math.sin(a + 0.5))]
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(col))
    p.drawPolygon(QPolygonF(pts))
    p.setBrush(Qt.NoBrush)


def _d_move(p, fg, ac):
    p.setPen(_pen(fg, 2))
    p.drawLine(QPointF(16, 5), QPointF(16, 27))
    p.drawLine(QPointF(5, 16), QPointF(27, 16))
    for x, y, dx, dy in ((16, 3, 0, -1), (16, 29, 0, 1), (3, 16, -1, 0), (29, 16, 1, 0)):
        _arrowhead(p, x, y, dx, dy, ac, 5.5)


def _d_size(p, fg, ac):
    p.setPen(_pen(fg, 2))
    p.drawRect(QRectF(5, 12, 14, 14))
    p.setPen(_pen(ac, 2))
    p.drawLine(QPointF(14, 17), QPointF(26, 5))
    _arrowhead(p, 27, 4, 1, -1, ac, 6)


def _d_rotate(p, fg, ac):
    p.setPen(_pen(fg, 2.2))
    path = QPainterPath()
    path.arcMoveTo(QRectF(6, 6, 20, 20), 40)
    path.arcTo(QRectF(6, 6, 20, 20), 40, 270)
    p.drawPath(path)
    _arrowhead(p, 22.5, 7.8, 1, 0.9, ac, 6.5)


def _d_shear(p, fg, ac):
    p.setPen(_pen(fg, 2))
    p.drawPolygon(QPolygonF([QPointF(11, 8), QPointF(27, 8), QPointF(21, 25), QPointF(5, 25)]))
    p.setPen(_pen(ac, 1.6))
    p.drawLine(QPointF(5, 25), QPointF(5, 25))
    _arrowhead(p, 29, 8, 1, 0, ac, 4)


def _d_snap_obj(p, fg, ac):          # magnet
    p.setPen(_pen(fg, 4.2))
    path = QPainterPath()
    path.moveTo(8, 26)
    path.lineTo(8, 14)
    path.arcTo(QRectF(8, 4, 16, 20), 180, -180)
    path.lineTo(24, 26)
    p.drawPath(path)
    p.setPen(_pen(ac, 4.2))
    p.drawLine(QPointF(8, 22), QPointF(8, 27))
    p.drawLine(QPointF(24, 22), QPointF(24, 27))


def _d_snap_grid(p, fg, ac):
    p.setPen(_pen(fg, 1.2))
    for v in (6, 16, 26):
        p.drawLine(QPointF(v, 4), QPointF(v, 28))
        p.drawLine(QPointF(4, v), QPointF(28, v))
    p.setPen(_pen(ac, 3.4))
    p.drawPoint(QPointF(16, 16))
    p.setPen(_pen(ac, 1.6))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(16, 16), 5, 5)


def _d_fx(p, fg, ac):                 # sparkle
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(ac))
    for cx, cy, r in ((14, 17, 10), (25, 7, 4.5)):
        path = QPainterPath()
        path.moveTo(cx, cy - r)
        path.quadTo(cx, cy, cx + r, cy)
        path.quadTo(cx, cy, cx, cy + r)
        path.quadTo(cx, cy, cx - r, cy)
        path.quadTo(cx, cy, cx, cy - r)
        p.drawPath(path)
    p.setBrush(QColor(fg))
    p.drawEllipse(QPointF(24, 25), 1.8, 1.8)


def _d_distort(p, fg, ac):            # a grid bent like a flag
    p.setPen(_pen(fg, 1.8))
    for k in range(4):
        y = 8 + k * 6
        path = QPainterPath(QPointF(4, y))
        path.cubicTo(11, y - 6, 21, y + 6, 28, y - 1)
        p.drawPath(path)
    p.setPen(_pen(ac, 1.8))
    for x0, x1 in ((4, 4), (28, 28)):
        p.drawLine(QPointF(x0, 8), QPointF(x1 - 0, 23))


def _d_weld(p, fg, ac):               # two overlapping rings -> one outline
    p.setPen(_pen(fg, 2))
    p.drawEllipse(QRectF(4, 9, 15, 15))
    p.setPen(_pen(ac, 2))
    p.drawEllipse(QRectF(13, 9, 15, 15))


def _d_fit(p, fg, ac):
    p.setPen(_pen(fg, 2))
    p.drawRect(QRectF(11, 11, 10, 10))
    p.setPen(_pen(ac, 2))
    for x, y, sx, sy in ((4, 4, 1, 1), (28, 4, -1, 1), (4, 28, 1, -1), (28, 28, -1, -1)):
        p.drawLine(QPointF(x, y), QPointF(x + 6 * sx, y))
        p.drawLine(QPointF(x, y), QPointF(x, y + 6 * sy))


def _d_plus(p, fg, ac):
    p.setPen(_pen(fg, 2.4))
    p.drawLine(QPointF(8, 16), QPointF(24, 16))
    p.drawLine(QPointF(16, 8), QPointF(16, 24))


def _d_minus(p, fg, ac):
    p.setPen(_pen(fg, 2.4))
    p.drawLine(QPointF(8, 16), QPointF(24, 16))


def _bars(p, fg, ac, which):          # align icons: three bars against a line
    p.setPen(_pen(ac, 2))
    horizontal = which in ("left", "hmid", "right")
    if horizontal:
        x = {"left": 6, "hmid": 16, "right": 26}[which]
        p.drawLine(QPointF(x, 4), QPointF(x, 28))
        p.setPen(_pen(fg, 3))
        for y, w in ((9, 16), (16, 10), (23, 14)):
            x0 = {"left": x + 2, "hmid": x - w / 2, "right": x - 2 - w}[which]
            p.drawLine(QPointF(x0, y), QPointF(x0 + w, y))
    else:
        y = {"top": 6, "vmid": 16, "bottom": 26, "base": 22}[which]
        p.drawLine(QPointF(4, y), QPointF(28, y))
        p.setPen(_pen(fg, 3))
        for x, h in ((9, 16), (16, 10), (23, 14)):
            y0 = {"top": y + 2, "vmid": y - h / 2, "bottom": y - 2 - h, "base": y - 1 - h}[which]
            p.drawLine(QPointF(x, y0), QPointF(x, y0 + h))


_DRAW = {"move": _d_move, "size": _d_size, "rotate": _d_rotate, "shear": _d_shear, "snap_objects": _d_snap_obj,
         "snap_grid": _d_snap_grid, "fx": _d_fx, "distort": _d_distort, "weld": _d_weld, "fit": _d_fit,
         "plus": _d_plus, "minus": _d_minus}
for _k in ("left", "hmid", "right", "top", "vmid", "bottom", "base"):
    _DRAW["al_" + _k] = (lambda p, fg, ac, k=_k: _bars(p, fg, ac, k))


def _pixmap(kind: str, fg: str, ac: str, size: int = 48) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 32.0, size / 32.0)
    p.setBrush(Qt.NoBrush)
    _DRAW[kind](p, fg, ac)
    p.end()
    return pm


_icons: dict = {}


def sym_icon(kind: str) -> QIcon:
    """Symbol of the glass look: grey-blue lines, cyan accent; the checked state is drawn all cyan."""
    ic = _icons.get(kind)
    if ic is None:
        ic = QIcon()
        ic.addPixmap(_pixmap(kind, FG, CY), QIcon.Normal, QIcon.Off)
        ic.addPixmap(_pixmap(kind, "#ffffff", CY), QIcon.Normal, QIcon.On)
        ic.addPixmap(_pixmap(kind, "#6a7b95", "#6a7b95"), QIcon.Disabled, QIcon.Off)
        _icons[kind] = ic
    return ic


def sym_button(kind: str, en: str, de: str, size: int = 28, checkable: bool = True) -> QToolButton:
    b = QToolButton()
    b.setObjectName("glassym")
    b.setIcon(sym_icon(kind))
    b.setIconSize(QSize(size - 8, size - 8))
    b.setFixedSize(size + 4, size - 2)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setStyleSheet(BTN_QSS)
    _tip(b, en, de)
    return b


# ------------------------------------------------------------------------------------------- info pop-up
def _mini_draw(p: QPainter, kind: str, t: float, w: float, h: float):
    """Tiny looping pictures, t runs 0..1. Everything in a 120 x 56 field."""
    cx, cy = 60.0, 28.0
    c = QColor(CY)
    soft = QColor(150, 172, 205, 150)
    p.setBrush(Qt.NoBrush)
    k = 0.5 - 0.5 * math.cos(t * 2 * math.pi)          # 0..1..0
    if kind == "fit":
        p.setPen(_pen(soft, 1.2))
        p.drawRect(QRectF(20, 6, 80, 44))
        s = 0.35 + 0.65 * k
        p.setPen(_pen(c, 1.6))
        p.drawRect(QRectF(cx - 70 * s / 1.0 * 0.5, cy - 40 * s * 0.5, 70 * s, 40 * s))
    elif kind == "align":
        x = 22 + 8 * k
        p.setPen(_pen(c, 1.4))
        p.drawLine(QPointF(24, 6), QPointF(24, 50))
        p.setPen(_pen(soft, 2.6))
        for y, wd, off in ((14, 50, 10), (28, 34, 22), (42, 44, 4)):
            x0 = 24 + (off) * (1 - min(1.0, t * 2 if t < 0.5 else 2 - t * 2))
            p.drawLine(QPointF(x0, y), QPointF(x0 + wd, y))
    elif kind == "weld":
        d = 24 - 12 * k
        p.setPen(_pen(c if k > 0.9 else soft, 1.8))
        p.drawEllipse(QPointF(cx - d / 2, cy), 14, 14)
        p.drawEllipse(QPointF(cx + d / 2, cy), 14, 14)
        if k > 0.9:
            p.setPen(_pen(QColor(255, 255, 255, 200), 1.0))
            p.drawLine(QPointF(cx, cy - 12), QPointF(cx, cy + 12))
    elif kind == "distort":
        bend = k
        p.setPen(_pen(c, 1.8))
        for row in (-6, 6):
            path = QPainterPath()
            for i in range(0, 41):
                x = -40 + 2 * i
                y = row - bend * 0.012 * x * x * 0.55 + bend * 10
                (path.moveTo if i == 0 else path.lineTo)(QPointF(cx + x, cy + y))
            p.drawPath(path)
    elif kind == "modes":
        p.setPen(_pen(soft, 1.0))
        p.drawRect(QRectF(10, 6, 100, 44))
        ph = t * 4
        s = int(ph) % 4
        f = ph - int(ph)
        p.setPen(_pen(c, 1.8))
        if s == 0:
            p.drawRect(QRectF(20 + 40 * f, 20, 18, 14))
        elif s == 1:
            p.drawRect(QRectF(60, 20, 18 + 24 * f, 14 + 8 * f))
        elif s == 2:
            p.save()
            p.translate(cx, cy)
            p.rotate(90 * f)
            p.drawRect(QRectF(-12, -8, 24, 16))
            p.restore()
        else:
            p.drawPolygon(QPolygonF([QPointF(40 + 14 * f, 20), QPointF(80 + 14 * f, 20), QPointF(76, 36), QPointF(36, 36)]))
    elif kind == "frame":
        p.setPen(_pen(soft, 1.0))
        p.drawRect(QRectF(26, 10, 68, 36))
        per = 2 * (68 + 36)
        d = t * per
        pts = [(26, 10), (94, 10), (94, 46), (26, 46), (26, 10)]
        x, y = pts[0]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            L = abs(x1 - x0) + abs(y1 - y0)
            if d <= L:
                x, y = x0 + (x1 - x0) * d / L, y0 + (y1 - y0) * d / L
                break
            d -= L
        p.setPen(_pen(c, 1.6))
        p.drawEllipse(QPointF(x, y), 3, 3)
    elif kind == "photo":
        p.setPen(_pen(soft, 1.2))
        p.drawRect(QRectF(20, 8, 80, 40))
        if t > 0.35:
            a = min(1.0, (t - 0.35) * 3)
            p.setPen(_pen(QColor(79, 209, 255, int(200 * a)), 1.6))
            p.drawEllipse(QPointF(46, 24), 7, 7)
            p.drawLine(QPointF(60, 42), QPointF(74, 22))
            p.drawLine(QPointF(74, 22), QPointF(90, 42))
        if t < 0.35:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, int(160 * math.sin(t / 0.35 * math.pi))))
            p.drawRect(QRectF(20, 8, 80, 40))
    elif kind == "control":
        p.setPen(_pen(soft, 1.0))
        p.drawRect(QRectF(14, 6, 92, 44))
        ph = t * 4
        s = int(ph) % 4
        f = ph - int(ph)
        pos = [(26, 14), (94, 14), (94, 42), (26, 42), (26, 14)]
        (x0, y0), (x1, y1) = pos[s], pos[s + 1]
        x, y = x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
        p.setPen(_pen(c, 1.6))
        p.drawLine(QPointF(x - 6, y), QPointF(x + 6, y))
        p.drawLine(QPointF(x, y - 6), QPointF(x, y + 6))
    else:                                              # "fx": sparks
        p.setPen(_pen(soft, 1.0))
        p.drawLine(QPointF(14, 38), QPointF(106, 38))
        x = 20 + 80 * t
        p.setPen(_pen(c, 1.4))
        for i in range(7):
            a = -0.3 - i * 0.35
            p.drawLine(QPointF(x, 38), QPointF(x + 12 * math.cos(a + math.pi), 38 + 12 * math.sin(a)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 220))
        p.drawEllipse(QPointF(x, 38), 2.4, 2.4)


class MiniAnim(QWidget):
    """A small looping picture; its timer runs only while it is visible and effects are not reduced."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.t = 0.35
        self.setFixedSize(120, 56)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def showEvent(self, e):
        if not _reduced():
            self.timer.start(40)
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def _tick(self):
        if _reduced():
            self.timer.stop()
            return
        self.t = (self.t + 0.025) % 1.0
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        _mini_draw(p, self.kind, self.t, self.width(), self.height())
        p.end()


class InfoPop(QFrame):
    """Pop-up box under an info button: optional animation, title, short text and rows (symbol, name, explanation)."""

    def __init__(self, anim: str | None, title: str, short: str, detail: str, rows=()):
        super().__init__(None, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("glas_info_pop")
        self.setStyleSheet("QFrame#glas_info_pop { background: rgba(8,16,30,245); border: 1px solid rgba(79,209,255,150);"
                           " border-radius: 4px; } QLabel { color: #dbe8ff; background: transparent; }")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)
        box_w = 430 if any(str(r[0]).startswith("img:") for r in rows) else 340
        inner = box_w - 24 - 2
        top = QHBoxLayout()
        top.setSpacing(10)
        head_w = inner
        if anim:
            ma = MiniAnim(anim)
            top.addWidget(ma, 0, Qt.AlignTop)
            head_w = inner - max(ma.width(), ma.sizeHint().width()) - 10
        head = QLabel(f"<b style='color:{CY}'>{title}</b><br>{short}")
        head.setWordWrap(True)
        head.setTextFormat(Qt.RichText)
        # wrapped labels report too little height before they know their width (the last lines were cut off):
        # give each its real width and the height that text needs there
        head.setFixedWidth(max(120, head_w))
        head.setMinimumHeight(head.heightForWidth(head.width()) + 4)
        top.addWidget(head, 1)
        v.addLayout(top)
        if detail:
            d = QLabel(detail)
            d.setWordWrap(True)
            d.setStyleSheet("color: #9fb4d4;")
            d.setFixedWidth(inner)
            d.setMinimumHeight(d.heightForWidth(inner) + 6)
            v.addWidget(d)
        if rows:
            g = QGridLayout()
            g.setHorizontalSpacing(8)
            g.setVerticalSpacing(4)
            for i, (kind, name, text) in enumerate(rows):
                ic = QLabel()
                if kind and kind.startswith("img:"):
                    from .glas_examples import example
                    ic.setPixmap(example(kind[4:], self.devicePixelRatioF()))
                elif kind:
                    ic.setPixmap(sym_icon(kind).pixmap(18, 18, QIcon.Normal, QIcon.Off))
                g.addWidget(ic, i, 0, Qt.AlignTop)
                lab = QLabel(f"<b>{name}</b> – {text}" if name else text)
                lab.setWordWrap(True)
                lab.setTextFormat(Qt.RichText)
                wide = any(str(r[0]).startswith("img:") for r in rows)
                lw = (430 if wide else 340) - 24 - (104 if wide else 18) - 8
                lab.setFixedWidth(lw)
                lab.setMinimumHeight(lab.heightForWidth(lw) + 8)      # wrapped text gets its full height at once
                g.addWidget(lab, i, 1)
            g.setColumnStretch(1, 1)
            v.addLayout(g)
        self.setFixedWidth(430 if any(str(r[0]).startswith("img:") for r in rows) else 340)
        self.adjustSize()

    def _fit_labels(self):
        """Every wrapped text gets the height it needs at its real width and with its final font (the font of the
        style sheet is only known once the box is polished; measured earlier, the last line was cut off)."""
        self.ensurePolished()
        for lab in self.findChildren(QLabel):
            if lab.wordWrap() and lab.text() and lab.minimumWidth() == lab.maximumWidth():
                lab.ensurePolished()
                lab.setMinimumHeight(lab.heightForWidth(lab.width() if lab.width() == lab.minimumWidth()
                                                        else lab.minimumWidth()) + 6)

    def popup_at(self, anchor: QWidget):
        self._fit_labels()
        self.adjustSize()
        pt = anchor.mapToGlobal(anchor.rect().bottomRight())
        scr = anchor.screen().availableGeometry() if anchor.screen() else None
        x, y = pt.x() - self.width(), pt.y() + 4
        if scr is not None:
            x = max(scr.left() + 4, min(x, scr.right() - self.width() - 4))
            if y + self.height() > scr.bottom():
                y = anchor.mapToGlobal(anchor.rect().topLeft()).y() - self.height() - 4
        self.move(x, y)
        if not _reduced():
            from PySide6.QtCore import QPropertyAnimation
            self.setWindowOpacity(0.0)
            self.show()
            a = QPropertyAnimation(self, b"windowOpacity", self)
            a.setDuration(140)
            a.setStartValue(0.0)
            a.setEndValue(1.0)
            a.start(QPropertyAnimation.DeleteWhenStopped)
        else:
            self.show()


def info_entry(key: str):
    """(name, short, detail) of a glossary entry in the language of the window."""
    from . import glossary, i18n_de
    e = glossary.find(key)
    if e is None:
        return key, "", ""
    lang = "en" if i18n_de.LANGUAGE == "en" else "de"
    return e[f"{lang}_name"], e[f"{lang}_short"], e[f"{lang}_detail"]


class InfoDot(QToolButton):
    """Round "i" button; click opens the explanation of a glossary entry (optionally with rows and an animation)."""

    def __init__(self, key: str, anim: str | None = None, rows_fn=None, parent=None):
        super().__init__(parent)
        self.key, self.anim, self.rows_fn = key, anim, rows_fn
        self.setFixedSize(22, 22)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("glasinfo")
        self.setAutoRaise(True)
        self.setStyleSheet("")
        _tip(self, "More information", "Mehr Informationen")
        self.clicked.connect(self.open)
        self.pop = None

    def paintEvent(self, _e):
        from . import glass
        from PySide6.QtGui import QFont
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.underMouse()
        if self.property("card"):               # in a card header: the same line symbols as its neighbours
            from . import glas_icons as gi
            if on:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#1b314b"))
                p.drawRoundedRect(QRectF(self.rect()), 6, 6)
            pm = gi.pixmap("info", gi.HOVER if on else gi.NORMAL, 18)
            p.drawPixmap(int((self.width() - 18) / 2), int((self.height() - 18) / 2), pm)
            p.end()
            return
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setBrush(QColor(79, 209, 255, 31) if on else Qt.NoBrush)
        p.setPen(QPen(glass.CYAN if on else glass.GLASS_EDGE, 1.1))
        p.drawEllipse(r)
        # the "i" is drawn (dot and stem), so it sits exactly in the middle of the circle on every font and screen
        c = QRectF(self.rect()).center()
        pen = QPen(glass.CYAN, 1.7)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawPoint(QPointF(c.x(), c.y() - 3.6))
        p.drawLine(QPointF(c.x(), c.y() - 0.8), QPointF(c.x(), c.y() + 4.0))
        p.end()

    def open(self):
        name, short, detail = info_entry(self.key)
        rows = self.rows_fn() if self.rows_fn else ()
        self.pop = InfoPop(self.anim, name, short, detail if not rows else "", rows)
        self.pop.popup_at(self)


# ------------------------------------------------------------------------------------------- laser control
class ControlButtons(QWidget):
    """Origin, reference run and frame choices; forwards to the buttons of the Laser panel."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        L = win.laser
        self.L = L
        self.setStyleSheet(BTN_QSS)
        from .glas_dialog import NoticeLabel
        from PySide6.QtWidgets import QVBoxLayout
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        h = QHBoxLayout()
        outer.addLayout(h)
        self.focus_note = NoticeLabel(kind="warn")
        self.focus_note.hide()
        outer.addWidget(self.focus_note)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        from .fresh_button import unless_stopped
        from .theme import set_icon
        self.b_origin = QPushButton(_t("Nullpunkt"))
        self.b_origin.setProperty("de_text", "Nullpunkt")
        self.b_home = QPushButton(_t("Referenz"))
        self.b_home.setProperty("de_text", "Referenz")
        for b, name, src, en, de in (
                (self.b_origin, "origin", L.btn_origin, "Go to the origin (job zero)", "Zum Nullpunkt des Auftrags fahren"),
                (self.b_home, "home", L.btn_home, "Reference run (homing)", "Referenzfahrt (Home)")):
            b.setObjectName("glasbtn")
            b.setFixedHeight(34)
            set_icon(b, name, FG)
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.PointingHandCursor)
            unless_stopped(b, src.click)
            _tip(b, en, de)
            h.addWidget(b)
        self.b_home.hide()

        from .texts import on_change
        self.b_zref = QPushButton(_t("Z-Referenz"))
        self.b_zref.setProperty("de_text", "Z-Referenz")
        self.b_zref.setObjectName("glasbtn")
        self.b_zref.setFixedHeight(34)
        set_icon(self.b_zref, "z_ref", FG)
        self.b_zref.setIconSize(QSize(18, 18))
        self.b_zref.setCursor(Qt.PointingHandCursor)
        unless_stopped(self.b_zref, self._zref)
        self._zref_fixed = False
        self._tip_zref()
        on_change(self, self._tip_zref)
        h.addWidget(self.b_zref)
        self.frame = QToolButton()
        self.frame.setObjectName("glasbtn")
        self.frame.setText(_t("Rahmen"))
        self.frame.setProperty("de_text", "Rahmen")
        set_icon(self.frame, "frame", FG)
        self.frame.setIconSize(QSize(18, 18))
        self.frame.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.frame.setPopupMode(QToolButton.MenuButtonPopup)
        self.frame.setFixedHeight(34)
        self.frame.setCursor(Qt.PointingHandCursor)
        unless_stopped(self.frame, lambda: L.btn_frame.click())
        _tip(self.frame, "Trace the frame of the job (rectangle). The arrow opens more frame choices: outline, selection only.",
             "Rahmen des Auftrags abfahren (Rechteck). Der Pfeil öffnet weitere Rahmen: Umriss, nur Auswahl.")
        from PySide6.QtGui import QAction
        m = QMenu(self.frame)
        self.act_rect = QAction(_t("Rahmen (Rechteck)"), m)
        self.act_hull = QAction(_t("Rahmen (Umriss)"), m)
        self.act_sel = QAction(_t("Nur Auswahl"), m)
        self.act_sel.setCheckable(True)
        self.act_sel.setChecked(L.only_selected.isChecked())
        self.act_rect.triggered.connect(lambda: L.btn_frame.click())
        self.act_hull.triggered.connect(lambda: L.btn_frame_hull.click())
        self.act_sel.toggled.connect(lambda on: L.only_selected.setChecked(on))
        L.only_selected.toggled.connect(self._sel_back)
        _tip(self.act_rect, "Frame (Rectangle)", "Rechteck um die Ausgabe abfahren")
        _tip(self.act_hull, "Frame (Outline)", "Gummiband-Umriss der Ausgabe abfahren")
        _tip(self.act_sel, "Frame and cut the selection only", "Nur die Auswahl rahmen und schneiden")
        for a, label in ((self.act_rect, "Frame (rectangle)"), (self.act_hull, "Frame (outline)"),
                         (self.act_sel, "Selection only")):
            a.setProperty("en_text", label)
            m.addAction(a)
        self.frame.setMenu(m)
        h.addWidget(self.frame)
        from .texts import t
        self.focus_pattern = QPushButton(t("guide.testfocus"))
        self.focus_pattern.setObjectName("glasbtn")
        self.focus_pattern.hide()
        self.focus_pattern.clicked.connect(lambda: self.win.test_patterns("focus"))
        outer.addWidget(self.focus_pattern, 0, Qt.AlignLeft)
        h.addStretch(1)
        self.info = None                       # its (i) sits in the card header (make_dock)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sync)
        self.timer.start(300)
        self.sync()

    @staticmethod
    def _rows():
        de = _lang_de()

        def t(d, e):
            return d if de else e
        return (("fit", t("Nullpunkt", "Origin"), t("Der Kopf fährt zum Nullpunkt des Auftrags.",
                                                    "The head drives to the job's zero point.")),
                ("snap_grid", t("Z-Referenz", "Z reference"),
                 t("Erst den Kopf über die Messstelle fahren, dann tastet der Taststift die Materialoberfläche an. "
                   "Danach stimmt die Fokushöhe. Nur bei Maschinen mit Z.", "First move the head over the spot, then "
                   "the probe touches the material surface. Then the focus height is right. Only on machines with Z.")),
                ("move", t("Rahmen", "Frame"),
                 t("Der Kopf fährt den Umriss ab, der Laser bleibt aus: Rechteck, Umriss oder nur die Auswahl. Schwach an nur mit "
                   "„Laser beim Rahmen an“ oder Umschalt+Klick.",
                   "The head traces the outline with the laser off: rectangle, outline or selection only. Weakly on only "
                   "with 'Laser On When Framing' or Shift+click.")),
                (None, t("Pfeile und Haus", "Arrows and house"),
                 t("Die Pfeile fahren den Kopf in Schritten. Das Haus in der Mitte ist die Referenzfahrt: der Kopf "
                   "fährt an die Endschalter und lernt, wo null ist.",
                   "The arrows move the head in steps. The house in the middle is homing: the head drives to the "
                   "end switches and learns where zero is.")),
                (None, t("0,1 / 1 / 10 / 50", "0.1 / 1 / 10 / 50"),
                 t("Schrittweite in Millimetern für Pfeile und Z-Tasten.", "Step size in millimetres for arrows and Z keys.")),
                (None, t("Z ↑ / Z ↓", "Z up / down"),
                 t("Hebt oder senkt den Kopf (Fokushöhe) in der gewählten Schrittweite.",
                   "Raises or lowers the head (focus height) by the chosen step.")),
                (None, t("X, Y, Z", "X, Y, Z"), t("Aktuelle Position des Kopfes in Millimetern.",
                                                   "Current position of the head in millimetres.")),
                (None, t("Laser 5 s", "Fire 5 s"),
                 t("Zuerst die Taste freigeben. Der nächste Klick schaltet den Laser für 5 Sekunden mit der "
                   "eingestellten Leistung ein. Erneut klicken zum Ausschalten. Werkstück unterlegen, Schutzbrille tragen.",
                   "Enable the button first. The next click turns the laser on at the selected power for "
                   "5 seconds. Click again to stop early. Put a workpiece underneath and wear safety goggles.")),
                (None, t("Status", "Status"),
                 t("Grün: Referenzfahrt erledigt und Z gemessen. Gelb: noch nicht erledigt, dann das Haus drücken "
                   "beziehungsweise Z-Referenz.", "Green: homed and Z measured. Amber: not done yet, press the house "
                   "or Z reference.")))

    def _tip_zref(self):
        if self._zref_fixed:
            from .texts import t
            self.b_zref.setToolTip(t("zref.fixed"))
            return
        _tip(self.b_zref, "Z reference: move the head over the spot to measure, then the Z probe touches the "
                          "material surface there, so the focus height is known.",
             "Z-Referenz: Kopf über die Messstelle fahren, dann tastet der Taststift dort die Materialoberfläche "
             "an, damit die Fokushöhe stimmt.")

    def _zref(self):
        cfg = getattr(self.win.device, "focus_setup", {}) or {}
        if cfg and cfg.get("method") != "probe":
            if cfg.get("method") in ("fixed", "internal", "optical", "spacer"):
                from .work_focus import start
                start(self.win)
            return
        from .glas_cards import DeviceCard
        dc = self.win.findChild(DeviceCard)
        if dc is not None:
            dc.measure_z()

    def _sel_back(self, on):
        if self.act_sel.isChecked() != on:
            self.act_sel.blockSignals(True)
            self.act_sel.setChecked(on)
            self.act_sel.blockSignals(False)

    def sync(self):
        if not self.isVisible():
            return
        L = self.L
        for b, src in ((self.frame, L.btn_frame), (self.b_origin, L.btn_origin), (self.b_home, L.btn_home)):
            if b.isEnabled() != src.isEnabled():
                b.setEnabled(src.isEnabled())
        # with a fixed Z reference nothing is measured: the lock of the hidden second button (b_z) holds for this one
        fixed = self.win.laser.material.zmode.currentData() == "fixed"
        from .texts import t, num
        cfg = getattr(self.win.device, "focus_setup", {}) or {}
        method = cfg.get("method")
        adjust = method in ("fixed", "internal", "optical", "spacer")
        z = has_z(self.win) or adjust
        self.b_zref.setText(t("guide.adjust" if adjust else "zref.title"))
        enabled = L.btn_home.isEnabled() and (adjust or not fixed) and method != "pending"
        self.b_zref.setEnabled(enabled)
        if adjust:
            self.b_zref.setToolTip(t("guide.adjust_plate" if method == "fixed" else "guide.adjust_help"))
        elif method == "pending":
            self.b_zref.setToolTip(t("guide.review_needed"))
        else:
            self._zref_fixed = fixed
            self._tip_zref()
        if method == "probe" and cfg.get("verified") and cfg.get("module") and cfg.get("extra") is not None:
            from html import escape
            self.b_zref.setToolTip(t("guide.module_tip", module=escape(cfg["module"]),
                                     extra=num(cfg["extra"], 2), source=t("guide.origin."+cfg.get("source", "input"))))
        at = getattr(self.win, "z_reference", None)
        thick = getattr(self.win, "z_reference_thick", None)
        measured = bool(at and thick is not None and not fixed and z)
        self.focus_note.setVisible(measured)
        if measured:
            self.focus_note.setText(t("guide.measured_ref", time=at, mm=num(thick)))
        self.focus_pattern.setVisible(measured and method == "probe" and bool(cfg.get("verified"))
                                      and not (getattr(self.win, "rotary", {}) or {}).get("enabled"))
        self.focus_pattern.setEnabled(enabled)
        if self.b_zref.isVisible() != z:
            self.b_zref.setVisible(z)
        self.act_hull.setEnabled(L.btn_frame_hull.isEnabled())


def has_z(win) -> bool:
    """The machine can move Z (Z axis on in the device) or measures with the Z probe (Z automatic)."""
    try:
        if getattr(getattr(win, "device", None), "no_z_axis", False):
            return False
        if getattr(getattr(win, "device", None), "focus_setup", {}):
            return bool(win.device.enable_z)
        if getattr(getattr(win, "device", None), "enable_z", False):
            return True
        return bool(win.laser.material.zauto.isChecked())
    except Exception:  # noqa: BLE001
        return True


def _lang_de() -> bool:
    from . import i18n_de
    return i18n_de.LANGUAGE != "en"


def take_back(device_body):
    """Undoes what build_control_card does to the Move card: it gets everything back it needs to stand alone."""
    for n in ("strip", "b_goto"):
        w = getattr(device_body, n, None)
        if w is not None and not device_body.isAncestorOf(w):
            device_body.layout().insertWidget(0, w)
            w.show()
    for n in ("b_frame", "b_z"):                # not b_ref: it stands in no layout, shown it would be a window of its own
        w = getattr(device_body, n, None)
        if w is not None:
            w.show()
    device_body.z_above = False
    device_body.folded = lambda: False


def build_control_card(win, device_body) -> QWidget | None:
    """Card body of the dock: the existing Move card (device_body) plus ControlButtons."""
    from .glas_widgets import Card
    body = QWidget()
    v = QVBoxLayout(body)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(6)
    cb = ControlButtons(win)
    v.addWidget(cb)                                  # origin / reference / frame on top: always in sight
    if device_body is not None:
        for n in ("b_frame", "b_ref", "b_z"):       # frame and Z reference now live in ControlButtons
            w = getattr(device_body, n, None)
            if w is not None:
                w.hide()
        device_body.z_above = True                  # its sync() leaves the second Z-Referenz hidden (B34)
        goto = getattr(device_body, "b_goto", None)
        if goto is not None:                        # one row less: the whole card fits without scrolling
            goto.setObjectName("glasbtn")
            goto.setFixedHeight(34)
            goto.setCursor(Qt.PointingHandCursor)
            cb.layout().insertWidget(cb.layout().indexOf(cb.frame) + 1, goto)
        v.addWidget(device_body)
    card = Card(_t("Lasersteuerung"), body, True, None)
    card.control = cb
    strip = getattr(device_body, "strip", None)
    if strip is not None:                           # the hint and "laser off" stay in view when the card is folded
        card.layout().insertWidget(1, strip)
        device_body.folded = card.holder.isHidden
    return card


def make_dock(win, device_body) -> QDockWidget:
    card = build_control_card(win, device_body)
    sa = QScrollArea()
    sa.setObjectName("glas_control_scroll")
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sa.setStyleSheet("QScrollArea#glas_control_scroll, QScrollArea#glas_control_scroll > QWidget > QWidget "
                     "{ background: transparent; }")
    inner = QWidget()
    inner.setObjectName("cardinner")
    il = QVBoxLayout(inner)
    il.setContentsMargins(0, 0, 4, 0)
    il.addWidget(card)
    il.addStretch(1)
    sa.setWidget(inner)
    sa.setMinimumHeight(36)                         # folded card = header only, no empty strip below it
    d = QDockWidget(_t("Lasersteuerung"), win)
    d.setObjectName("glas_control")
    d.setTitleBarWidget(QWidget())
    d.setFeatures(QDockWidget.NoDockWidgetFeatures)
    d.setWidget(sa)
    d.setMinimumWidth(500)
    d.card = card
    card.add_info("control_dock", "control", ControlButtons._rows)
    from PySide6.QtCore import QTimer
    from . import glas_layout

    def folded():                                   # the dock shrinks, the cards below move up
        if hasattr(device_body, "_off_sync"):
            device_body._off_sync()                 # "laser off" at once, not with the next look at the laser
        glas_layout._size_control(win)
    card.on_fold = folded
    from .glas_widgets import make_dock_floatable
    make_dock_floatable(d, card)                    # can be taken out as a window of its own and docked back



    def follow(on):
        try:
            if not on and getattr(win, "_link_gone", False):
                return                      # emergency stop, cable: stays open and says what to do now (B21)
            if card.holder.isHidden() == bool(on):       # also while the whole card is out of sight (F12)
                card.set_open(bool(on))
        except RuntimeError:
            pass
    win.laser.connectedChanged.connect(follow)
    d.follow_connection = follow
    QTimer.singleShot(0, lambda: follow(bool(win.laser.btn_conn.isChecked())))
    return d


# ------------------------------------------------------------------------------------------- bottom switch row
MODE_SPEC = (("move", "move", "Move: shapes can be dragged.", "Verschieben: Formen lassen sich ziehen."),
             ("size", "size", "Size: shapes can be scaled with the handles.", "Größe: Formen lassen sich an den Griffen skalieren."),
             ("rotate", "rotate", "Rotate: shapes can be turned with the corner handles.",
              "Drehen: Formen lassen sich an den Eckgriffen drehen."),
             ("shear", "shear", "Shear: shapes can be slanted with the side handles.",
              "Scheren: Formen lassen sich an den Seitengriffen schräg stellen."),
             ("snap_objects", "snap_objects", "Snap to objects: shapes catch on corners, centres and edges of other shapes.",
              "An Objekten einrasten: Formen rasten an Ecken, Mitten und Kanten anderer Formen ein."),
             ("snap_grid", "snap_grid", "Snap to grid: shapes catch on the grid points.",
              "Am Raster einrasten: Formen rasten an den Rasterpunkten ein."))
MODE_NAMES = {"move": ("Verschieben", "Move"), "size": ("Größe", "Size"), "rotate": ("Drehen", "Rotate"),
              "shear": ("Scheren", "Shear"), "snap_objects": ("An Objekten einrasten", "Snap to objects"),
              "snap_grid": ("Am Raster einrasten", "Snap to grid"), "fx": ("Effekte", "Effects")}
FX_TIP = ("Effects: shows on the work area what each layer mode does (cut spark, engraving lines, rings, dots). "
          "Off = plain layer colours.",
          "Effekte: zeigt auf der Arbeitsfläche, was jeder Ebenen-Modus tut (Schneid-Funke, Gravurzeilen, Ringe, "
          "Punkte). Aus = nur die Ebenenfarben.")


def install_mode_icons(win):
    """Replace the switch row of the status bar by small symbol switches (same functions) and add the Effects switch."""
    if getattr(win, "_glas_ctl_modes", None) is not None:
        return
    sm = getattr(win, "status_modes", None)
    if not sm:
        return
    st = {"btns": [], "dot": None}
    box = None
    for key, cb in sm.items():
        box = cb.parentWidget()
        lay = box.layout() if box is not None else None
        if lay is None:
            continue
        spec = next((s for s in MODE_SPEC if s[0] == key), None)
        if spec is None:
            continue
        btn = sym_button(spec[1], spec[2], spec[3])
        btn.setChecked(cb.isChecked())
        btn.toggled.connect(cb.setChecked)
        cb.toggled.connect(btn.setChecked)
        lay.insertWidget(lay.indexOf(cb), btn)
        cb.hide()
        st["btns"].append(btn)
    if box is None:
        return
    lay = box.layout()
    from . import glas_menus, glass
    fx = sym_button("fx", FX_TIP[0], FX_TIP[1])
    fx.setChecked(bool(glass.MODE_FX))

    def fx_toggled(on):
        glas_menus.set_mode_fx(win, on)
        ms = getattr(win, "_glas_menus", None) or {}
        act = ms.get("mode_action")
        if act is not None and act.isChecked() != on:
            act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(False)
    fx.toggled.connect(fx_toggled)
    lay.addWidget(fx)
    st["btns"].append(fx)
    st["fx"] = fx

    def rows():
        de = _lang_de()
        out = []
        for key, kind, en, dd in MODE_SPEC:
            nm = MODE_NAMES[key][0 if de else 1]
            out.append(("img:" + kind, nm, (dd if de else en).split(": ", 1)[1]))
        out.append(("fx", MODE_NAMES["fx"][0 if de else 1], (FX_TIP[1] if de else FX_TIP[0]).split(": ", 1)[1]))
        return out
    dot = InfoDot("mode_switches", "modes", rows)
    lay.addWidget(dot)
    st["dot"] = dot
    t = QTimer(box)
    t.timeout.connect(lambda: (fx.isVisible() and fx.isChecked() != bool(glass.MODE_FX)) and
                      (fx.blockSignals(True), fx.setChecked(bool(glass.MODE_FX)), fx.blockSignals(False)))
    t.start(600)
    win._glas_ctl_modes = st


# ------------------------------------------------------------------------------------------- text bar
class _EnableWatch(QObject):
    """Shows the text bar only while it is enabled (text tool or a text selected)."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.EnabledChange:
            obj.setVisible(obj.isEnabled())
        return False


_ALIGN_X = {"left": "al_left", "middle": "al_hmid", "right": "al_right"}
_ALIGN_Y = {"baseline": "al_base", "top": "al_top", "middle": "al_vmid", "bottom": "al_bottom"}


def install_text_bar(win):
    bar = getattr(win, "text_bar", None)
    if bar is None or getattr(win, "_glas_ctl_text", None) is not None:
        return
    st = {"bar": bar}
    # weld / distort: symbol switches in place of the text switches
    for attr, kind, en, de in (
            ("welded", "weld", "Weld: letters that overlap are merged into one outline, so nothing is cut twice.",
             "Verschweißen: überlappende Buchstaben werden zu einer Umrisslinie verschmolzen, damit nichts doppelt geschnitten wird."),
            ("distort", "distort", "Distort: with Bend the letters are bent along the curve themselves, not only placed on it.",
             "Verzerren: beim Biegen (Bend) werden die Buchstaben selbst mit gekrümmt, nicht nur auf den Bogen gesetzt.")):
        sw = getattr(bar, attr, None)
        lay = sw.parentWidget().layout() if sw is not None and sw.parentWidget() is not None else None
        if lay is None or not hasattr(lay, "getItemPosition"):
            continue
        r, c, rs, cs = lay.getItemPosition(lay.indexOf(sw))
        btn = sym_button(kind, en, de, 28)
        btn.setChecked(sw.isChecked())
        btn.toggled.connect(sw.setChecked)
        sw.toggled.connect(btn.setChecked)
        sw.hide()
        lay.addWidget(btn, r, c, rs, cs)
    # align X / Y: the combo boxes show a symbol per entry, their labels go
    for attr, table in (("align_x", _ALIGN_X), ("align_y", _ALIGN_Y)):
        cmb = getattr(bar, attr, None)
        if cmb is None:
            continue
        for i in range(cmb.count()):
            k = table.get(cmb.itemData(i))
            if k:
                cmb.setItemIcon(i, sym_icon(k))
        cmb.setIconSize(QSize(18, 18))
        lay = cmb.parentWidget().layout()
        r, c, rs, cs = lay.getItemPosition(lay.indexOf(cmb))
        it = lay.itemAtPosition(r, c - 1) if c > 0 else None
        if it is not None and it.widget() is not None:
            it.widget().hide()
    dot = InfoDot("text_bar", "align", _text_rows)
    first = bar.actions()[0] if bar.actions() else None
    bar.insertWidget(first, dot) if first is not None else bar.addWidget(dot)
    watch = _EnableWatch(bar)
    bar.installEventFilter(watch)
    bar.setVisible(bar.isEnabled())
    win._glas_ctl_text = st


def refresh_text_bar(win):
    st = getattr(win, "_glas_ctl_text", None)
    if st is not None:
        st["bar"].setVisible(st["bar"].isEnabled())


def _text_rows():
    de = _lang_de()
    return (("al_hmid", "Ausrichten X / Y" if de else "Align X / Y",
             "Welcher Punkt des Textes auf der angeklickten Stelle liegt (links, Mitte, rechts; Grundlinie, oben, Mitte, unten)."
             if de else "Which point of the text sits on the clicked position (left, middle, right; baseline, top, middle, bottom)."),
            ("weld", "Verschweißt" if de else "Welded",
             "Überlappende Buchstaben verschmelzen zu einer Linie, nichts wird doppelt geschnitten." if de else
             "Overlapping letters merge into one outline, nothing is cut twice."),
            ("distort", "Verzerren" if de else "Distort",
             "Beim Biegen werden die Buchstaben selbst mit gekrümmt (nicht nur auf den Bogen gesetzt)." if de else
             "When bending, the letters themselves are curved (not only placed on the arc)."))
