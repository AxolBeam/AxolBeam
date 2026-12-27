"""Laser Tools > No-go zones: places on the bed the laser must not enter (clamps, screws). They belong to the device
profile and are drawn red on the bed; the check is core/jobcheck.py, asked by the driver before every job."""
from __future__ import annotations

import copy

from PySide6.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .number_field import ExactSpin
from . import glas_dialog
from .texts import t


class ZonesDialog(glas_dialog.GlasBackground, QDialog):
    def __init__(self, win):
        super().__init__(win)
        from .glas_cards import sheet
        self.win = win
        self.before = win.device.no_go_zones
        self.zones = win.device.no_go_zones = copy.deepcopy(self.before)      # shown on the bed while editing
        self.setWindowTitle(t("zones.title"))
        self.setStyleSheet(sheet() + "QLabel { background: transparent; }")
        self.setMinimumSize(720, 360)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 20)
        v.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(glas_dialog.title_label(t("zones.title")))
        head.addStretch(1)
        b_i = glas_dialog.InfoButton(self)
        head.addWidget(b_i)
        v.addLayout(head)
        v.addWidget(glas_dialog.body_label(t("zones.text")))
        info = glas_dialog.info_box()
        info.setText(t("zones.info"))
        b_i.toggled.connect(info.setVisible)
        v.addWidget(info)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }")
        v.addWidget(self.area, 1)
        row = QHBoxLayout()
        self.b_sel = QPushButton(t("zones.from_selection"))
        self.b_sel.setObjectName("ghost")
        self.b_sel.setEnabled(bool(win.canvas.selected_shapes()))
        self.b_sel.setToolTip(t("zones.from_selection_tip"))
        self.b_sel.clicked.connect(self.from_selection)
        self.b_new = QPushButton(t("zones.new"))
        self.b_new.setObjectName("ghost")
        self.b_new.clicked.connect(lambda: self.add(20.0, 20.0, 40.0, 20.0))
        cancel = QPushButton(t("jobcheck.cancel"))
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.reject)
        self.b_ok = QPushButton(t("zones.save"))
        self.b_ok.setObjectName("primary")
        self.b_ok.setDefault(True)
        self.b_ok.clicked.connect(self.accept)
        for b in (self.b_sel, self.b_new):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.b_ok)
        v.addLayout(row)
        self._fill()

    # ------------------------------------------------------------ rows
    def _fill(self):
        body = QWidget()
        g = QGridLayout(body)
        g.setHorizontalSpacing(8)
        self.rows = []
        if self.zones:
            for c, key in enumerate(("on", "name", "x", "y", "w", "h", "pass")):
                g.addWidget(glas_dialog.body_label(t("zones.col." + key)), 0, c)
        else:
            g.addWidget(glas_dialog.body_label(t("zones.none")), 0, 0)
        dev = self.win.device
        for r, z in enumerate(self.zones, 1):
            on, over = QCheckBox(), QCheckBox()
            on.setChecked(bool(z.get("on", True)))
            over.setChecked(bool(z.get("pass")))
            over.setToolTip(t("zones.pass_tip"))
            name = QLineEdit(z.get("name", ""))
            on.toggled.connect(lambda v, z=z: self._set(z, "on", v))
            over.toggled.connect(lambda v, z=z: self._set(z, "pass", v))
            name.textChanged.connect(lambda v, z=z: self._set(z, "name", v.strip()))
            spins = []
            for key, top in (("x", dev.width), ("y", dev.height), ("w", dev.width), ("h", dev.height)):
                s = ExactSpin()
                s.setDecimals(1)
                s.setRange(1.0 if key in "wh" else 0.0, max(1.0, float(top)))
                s.setMinimumHeight(30)
                s.setValue(float(z[key]))
                z[key] = s.value()
                s.valueChanged.connect(lambda v, z=z, k=key: self._set(z, k, v))
                spins.append(s)
            b = QPushButton("✕")
            b.setObjectName("ghost")
            b.setFixedWidth(34)
            b.setToolTip(t("zones.delete"))
            b.clicked.connect(lambda _=False, z=z: self.remove(z))
            for c, w in enumerate((on, name, *spins, over, b)):
                g.addWidget(w, r, c)
            self.rows.append((on, name, *spins, over, b))
        g.setColumnStretch(1, 1)
        g.setRowStretch(len(self.zones) + 1, 1)
        self.area.setWidget(body)
        self.win.canvas.viewport().update()

    def _set(self, z, key, value):
        z[key] = value
        self.win.canvas.viewport().update()

    def add(self, x, y, w, h):
        names = {z.get("name") for z in self.zones}
        n = next(i for i in range(1, 1000) if t("zones.name", n=i) not in names)
        self.zones.append({"name": t("zones.name", n=n), "x": round(x, 1), "y": round(y, 1), "w": round(w, 1),
                           "h": round(h, 1), "on": True, "pass": False})
        self._fill()

    def remove(self, z):
        self.zones[:] = [q for q in self.zones if q is not z]
        self._fill()

    def from_selection(self):
        """The box around the selected shapes, cut at the edge of the bed."""
        sel = self.win.canvas.selected_shapes()
        if not sel:
            return
        x0, y0, x1, y1 = self.win.doc.bounds(sel)
        dev = self.win.device
        x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(dev.width, x1), min(dev.height, y1)
        if x1 > x0 and y1 > y0:
            self.add(x0, y0, x1 - x0, y1 - y0)

    # ------------------------------------------------------------ end
    def accept(self):
        self.win.device.no_go_zones = self.zones
        self.win.save_device_profile()
        super().accept()

    def reject(self):
        self.win.device.no_go_zones = self.before
        self.win.canvas.viewport().update()
        super().reject()
