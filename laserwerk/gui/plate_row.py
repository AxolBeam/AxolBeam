"""Material selection and library access above the layers."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QWidget

from .texts import bind, t


class PlateRow(QWidget):
    changed = Signal()

    def __init__(self, win):
        super().__init__()
        self.win, self._names = win, None
        h = QHBoxLayout(self)
        h.setContentsMargins(4, 0, 0, 0)
        h.setSpacing(6)
        self.material = bind(QComboBox(), "plate.material.tip", "toolTip")
        self.material.setMinimumWidth(100)
        self.library = bind(bind(QPushButton(), "plate.library"), "plate.library.tip", "toolTip")
        self.library.setObjectName("ghost")
        self.library.clicked.connect(lambda: self._panel().rulesRequested.emit())
        h.addWidget(self.material, 1)
        h.addWidget(self.library)
        self.material.activated.connect(self._picked)
        self.sync()

    def _panel(self):
        return self.win.laser.material

    def _picked(self, _i: int):
        self.win.doc.material = str(self.material.currentData() or "")
        self.changed.emit()

    def sync(self):
        doc = self.win.doc
        lib = getattr(self.win, "matlib", None)
        names = [n for n in (lib.materials() if lib is not None else []) if n != "Standard"]
        cur = str(getattr(doc, "material", "") or "")
        if cur and cur != "Standard" and cur not in names:
            names.append(cur)
        sig = (tuple(names), cur, t("plate.own"))
        if sig != self._names:
            self._names = sig
            self.material.blockSignals(True)
            self.material.clear()
            self.material.addItem(t("plate.own"), "")
            for n in names:
                self.material.addItem(n, n)
            self.material.setCurrentIndex(max(0, self.material.findData(cur)))
            self.material.blockSignals(False)
