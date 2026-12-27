"""The window of the job check: what keeps a job from starting (red) or what to look at before it starts (amber).
One point per kind of problem, with what to do; the single lines are behind the i button."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ..core.jobcheck import groups
from . import glas_dialog
from .texts import t

SHOWN = 6           # lines behind the i button


class _Sign(QWidget):
    """Red cross: stops the job. Amber triangle: a hint."""

    def __init__(self, stop: bool):
        super().__init__()
        self.stop = stop
        self.setFixedSize(30, 30)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor("#ff5a62" if self.stop else "#ffb454")
        p.setPen(QPen(c, 2, Qt.SolidLine, Qt.RoundCap))
        if self.stop:
            p.drawEllipse(QRectF(3, 3, 24, 24))
            p.drawLine(11, 11, 19, 19)
            p.drawLine(19, 11, 11, 19)
        else:
            p.drawPolygon([_pt(15, 4), _pt(27, 25), _pt(3, 25)])
            p.drawLine(15, 12, 15, 18)
            p.drawPoint(15, 22)
        p.end()


def _pt(x, y):
    from PySide6.QtCore import QPoint
    return QPoint(x, y)


class JobCheckDialog(glas_dialog.GlasBackground, QDialog):
    def __init__(self, win, result=None, hints=()):
        super().__init__(win)
        from .glas_cards import sheet
        self.stop = result is not None
        self.setWindowTitle(t("jobcheck.title"))
        self.setStyleSheet(sheet() + "QLabel { background: transparent; }")
        self.setMinimumWidth(540)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 20)
        v.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(glas_dialog.title_label(t("jobcheck.stop" if self.stop else "jobcheck.hints")), 1)
        v.addLayout(header)
        self.details = glas_dialog.info_box()
        self.kinds = QComboBox()
        self.kinds.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.kinds.hide()
        self.points: list[str] = []
        if self.stop:
            for kind, ps in groups(result.problems):
                names = ", ".join(dict.fromkeys(p.reason.split("„")[-1].rstrip("“") for p in ps)) if kind == "zone" else ""
                lines = [p.message for p in ps[:SHOWN]]
                if len(ps) > SHOWN:
                    lines.append(t("jobcheck.more", n=len(ps) - SHOWN))
                self._point(v, t(f"jobcheck.{kind}", names=names), t(f"jobcheck.{kind}.fix"), lines)
        else:
            for h in list(hints)[:SHOWN]:
                self._point(v, h, "", [])
            if len(hints) > SHOWN:
                v.addWidget(glas_dialog.body_label(t("jobcheck.more", n=len(hints) - SHOWN)))
        if self.kinds.count():
            info = glas_dialog.InfoButton(self)
            header.addWidget(info)
            v.addWidget(self.kinds)
            v.addWidget(self.details)
            self.kinds.currentIndexChanged.connect(self._details)
            info.toggled.connect(self._expand)
        v.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_go = QPushButton(t("jobcheck.close" if self.stop else "jobcheck.go"))
        self.b_go.setObjectName("primary")
        self.b_go.setDefault(True)
        if self.stop:
            self.b_go.clicked.connect(self.reject)
        else:
            cancel = QPushButton(t("jobcheck.cancel"))
            cancel.setObjectName("ghost")
            cancel.clicked.connect(self.reject)
            row.addWidget(cancel)
            self.b_go.clicked.connect(self.accept)
        row.addWidget(self.b_go)
        v.addSpacing(4)
        v.addLayout(row)

    def _point(self, v, text: str, fix: str, lines: list[str]):
        self.points.append(text)
        h = QHBoxLayout()
        h.setSpacing(12)
        h.addWidget(_Sign(self.stop), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        lab = glas_dialog.body_label(text)
        lab.setStyleSheet("QLabel { color: #eef8ff; font-size: 16px; font-weight: 600; }")
        col.addWidget(lab)
        if fix:
            col.addWidget(glas_dialog.body_label(fix))
        h.addLayout(col, 1)
        v.addLayout(h)
        if lines:
            self.kinds.addItem(text, "\n".join(lines))

    def _details(self, *_):
        self.details.setText(self.kinds.currentData() or "")
        self.adjustSize()

    def _expand(self, on):
        self.kinds.setVisible(on and self.kinds.count() > 1)
        self.details.setVisible(on)
        self._details()
