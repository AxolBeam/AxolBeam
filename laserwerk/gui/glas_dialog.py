""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QSize
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QLabel, QSizePolicy, QWidget

from . import glass, theme


def T(text: str) -> str:
    """German or English version of a new English original text (DE2 in i18n_de), following the UI language."""
    from . import i18n_de
    return i18n_de.de(text) if getattr(i18n_de, "LANGUAGE", "de") == "de" else text


def paint_dialog_background(widget: QWidget):
    """Dark ground with two soft light spots and a glass panel filling the dialog."""
    p = QPainter(widget)
    r = QRectF(widget.rect())
    p.fillRect(r, glass.GROUND)
    for fx, fy, fr, col in glass.SPOTS[:2]:
        g = QRadialGradient(QPointF(r.width() * fx, r.height() * fy), max(r.width(), r.height()) * fr)
        g.setColorAt(0, col)
        g.setColorAt(1, QColor(col.red(), col.green(), col.blue(), 0))
        p.fillRect(r, g)
    glass.paint_glass(p, r.adjusted(5, 3, -5, -9), glass.RADIUS_PANEL, shadow=False)
    p.end()




MARGINS = (22, 8, 22, 18)


class GlasBackground:
    """Mixin for QDialog subclasses: paints the glass surface and keeps the contents off its rounded edge."""

    def event(self, e):  # noqa: N802 - Qt API
        if e.type() == QEvent.Polish and self.layout() is not None:      # once, before the window is laid out
            m = self.layout().contentsMargins()
            self.layout().setContentsMargins(*(max(a, b) for a, b in zip(
                (m.left(), m.top(), m.right(), m.bottom()), MARGINS)))
        return super().event(e)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        paint_dialog_background(self)


class InfoButton(QAbstractButton):
    """Round cyan "i" button (checkable): lit when the info box is open."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(T("More information"))
        self.setAccessibleName("info")

    def sizeHint(self):
        return QSize(26, 26)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked() or self.underMouse()
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if on and not glass.REDUCE_EFFECTS:
            for i in range(4, 0, -1):
                p.setPen(QPen(QColor(79, 209, 255, 18), i * 1.6))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(r)
        p.setBrush(QColor(79, 209, 255, 31) if on else Qt.NoBrush)
        p.setPen(QPen(glass.CYAN if on else glass.GLASS_EDGE, 1.2))
        p.drawEllipse(r)
        p.setPen(glass.CYAN)
        p.setFont(glass.font("mono", 14, QFont.Normal))
        p.drawText(self.rect(), Qt.AlignCenter, "i")
        p.end()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class StepBar(QWidget):
    """Thin glowing strokes, one per step; the current and the earlier ones are lit."""

    def __init__(self, n: int, parent=None):
        super().__init__(parent)
        self.n, self.idx = n, 0
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_index(self, i: int):
        self.idx = i
        self.update()

    def sizeHint(self):
        return QSize(self.n * 28, 12)

    def paintEvent(self, _e):
        p = QPainter(self)
        y = self.height() / 2
        for i in range(self.n):
            x = i * 28
            on = i <= self.idx
            if on and not glass.REDUCE_EFFECTS:
                p.fillRect(QRectF(x - 1, y - 3, 24, 7), QColor(79, 209, 255, 40))
            p.fillRect(QRectF(x, y - 1.5, 22, 3), glass.CYAN if on else QColor(160, 200, 255, 46))
        p.end()


def info_box() -> QLabel:
    lab = QLabel("")
    lab.setWordWrap(True)
    lab.setTextFormat(Qt.PlainText)
    lab.setProperty("no_i18n", True)
    lab.setStyleSheet("QLabel { border: 1px solid rgba(79,209,255,90); border-radius: 3px; "
                      "background: rgba(79,209,255,18); padding: 10px 12px; color: #eef8ff; font-size: 14px; font-weight: 500; }")
    lab.setVisible(False)
    return lab


NOTICE_COLORS = {"warn": "#FF5A6E", "attention": "#FFB547", "note": "#E3EDF6", "ok": "#39F0A0"}     # danger or failed / look here / done


def notice_style(kind: str = "note", px: int = 0) -> str:
    ""
    if kind == "note":
        size = f"font-size: {px}px; " if px else ""
        return "QLabel { color: #e3edf6; font-weight: 700; background: transparent; padding: 5px 8px; border: none; " + size + "}"
    c = QColor(NOTICE_COLORS[kind])
    rgb = f"{c.red()},{c.green()},{c.blue()}"
    text = {"warn": "#ffd9de", "attention": "#ffe0ad", "ok": "#d2ffe9"}[kind]
    size = f"font-size: {px}px; " if px else ""
    return (f"QLabel {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba({rgb},80), "
            f"stop:0.5 rgba({rgb},32), stop:1 rgba({rgb},20)); color: {text}; border: 1px solid rgba({rgb},190); "
            f"border-left: 4px solid {c.name()}; border-radius: 6px; padding: 7px 10px; {size}font-weight: 700; }}")


class NoticeLabel(QLabel):
    """A line for what has just happened. The colour in the text (<span style='color:#...'>) decides the look:
    reddish = warn, orange = attention, green = ok; text without a colour takes kind ("" = plain). Empty: nothing to see.
    keep: the empty line has the same padding, so that a line that comes and goes does not move the page."""
    _COLOR = re.compile(r"color: ?(#[0-9a-fA-F]{6})")

    def __init__(self, text: str = "", kind: str = "", px: int = 0, keep: bool = False, parent=None):
        super().__init__(parent)
        self.setWordWrap(True)
        self._kind, self._px = kind, px
        self._plain = ("QLabel { " + ("padding: 8px 11px; " if keep else "")
                       + (f"font-size: {px}px; " if px else "") + "}")
        self.shown_kind = None
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        kind = self._kind if text else ""
        found = self._COLOR.search(text or "")
        if found:
            hue = QColor(found.group(1)).hue()
            kind = "warn" if hue < 18 or hue > 320 else "attention" if hue < 70 else "ok"
            text = self._COLOR.sub("", text)
        if kind != self.shown_kind:
            self.shown_kind = kind
            self.setStyleSheet(notice_style(kind, self._px) if kind else self._plain)
        super().setText(text)


def title_label(text: str, px: int = 14) -> QLabel:
    """Dialog title: Orbitron, glowing cyan-white. Written as given: lower case made German nouns look wrong
    ("stärke und material")."""
    lab = QLabel(text)
    lab.setProperty("no_i18n", True)
    lab.setFont(glass.font("title", px, QFont.Bold, 0.04))
    lab.setStyleSheet('QLabel { color: #eef8ff; font-family: "Orbitron", "Bahnschrift", sans-serif; font-size: %dpx; '
                      'font-weight: 700; letter-spacing: 1px; }' % px)
    return lab


def heading_label(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("no_i18n", True)
    lab.setWordWrap(True)
    lab.setStyleSheet("QLabel { color: #eef8ff; font-size: 21px; font-weight: 700; }")
    return lab


def body_label(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setProperty("no_i18n", True)
    lab.setWordWrap(True)
    lab.setStyleSheet("QLabel { color: rgba(200,228,255,0.8); font-size: 16px; font-weight: 500; }")
    return lab
