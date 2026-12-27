"""The three things to look at before the beam, as pictures with two or three words each."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .texts import t

SIZE = 52


def _goggles(p: QPainter) -> None:
    for x in (6, 35):
        p.drawRoundedRect(QRectF(x, 22, 23, 20), 8, 8)
    p.setBrush(Qt.NoBrush)
    for a, b in (((29, 30), (35, 30)), ((6, 30), (1, 27)), ((58, 30), (63, 27))):
        p.drawLine(QPointF(*a), QPointF(*b))


def _extraction(p: QPainter) -> None:
    """A hood that draws the smoke up."""
    p.drawPolygon([QPointF(*q) for q in ((24, 5), (40, 5), (40, 15), (57, 29), (7, 29), (24, 15))])
    p.setBrush(Qt.NoBrush)
    for x in (18, 32, 46):
        p.drawLine(QPointF(x, 58), QPointF(x, 38))
        p.drawPolyline([QPointF(x - 5, 43), QPointF(x, 38), QPointF(x + 5, 43)])


def _stay(p: QPainter) -> None:
    """Somebody who stands beside it."""
    p.drawEllipse(QRectF(23, 5, 18, 18))
    p.drawRoundedRect(QRectF(14, 29, 36, 30), 14, 14)


SYMBOLS = (("start.sym.goggles", _goggles), ("start.sym.extraction", _extraction), ("start.sym.stay", _stay))


def pixmap(draw, size: int, ratio: float = 1.0) -> QPixmap:
    """The same stroke as the goggles of the question before Fire (glas_cards.py)."""
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(pm.width() / 64, pm.height() / 64)
    p.setPen(QPen(QColor(79, 209, 255), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(QColor(79, 209, 255, 60))
    draw(p)
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


class StartSymbols(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.words = []
        for key, draw in SYMBOLS:
            col = QVBoxLayout()
            col.setSpacing(4)
            pic, word = QLabel(), QLabel(t(key))
            pic.setPixmap(pixmap(draw, SIZE, self.devicePixelRatioF()))
            word.setWordWrap(True)
            for w in (pic, word):
                w.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
                col.addWidget(w)
            self.words.append(word)
            row.addLayout(col, 1)
