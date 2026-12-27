"""Confirm the current workpiece height without moving any axis."""
import math

from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QRadioButton,
                               QDoubleSpinBox)
from .glas_dialog import NoticeLabel
from .head_pad import connection
from .texts import t, num
from . import z_height
from ..core.material import reference_from_plate


def start(win):
    old = getattr(win, "_work_focus", None)
    if old is not None and old.isVisible():
        old.raise_()
        return
    win._work_focus = WorkFocus(win)
    win._work_focus.show()  # the arrows of the main window stay available


class WorkFocus(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(t("guide.adjust"))
        self.setMinimumWidth(440)
        self.resize(490, 260)
        self.cfg = dict(win.device.focus_setup)
        self.original = self._key()
        method = self.cfg.get("method")
        self.rotary = bool((getattr(win, "rotary", {}) or {}).get("enabled"))
        self.fixed = method == "fixed" and not self.rotary
        v = QVBoxLayout(self)
        self.info = NoticeLabel(kind="attention")
        v.addWidget(self.info)
        if self.fixed:
            self.info.setText(t("guide.adjust_plate"))
            self.empty = QRadioButton(t("guide.bed"))
            self.plate = QRadioButton(t("guide.plate"))
            self.mm = QDoubleSpinBox()
            self.mm.setRange(0, 1000)
            self.mm.setSuffix(" mm")
            self.mm.setEnabled(False)
            self.plate.toggled.connect(self.mm.setEnabled)
            for w in (self.empty, self.plate, self.mm):
                v.addWidget(w)
        else:
            self.info.setText(t("guide.no_rotary") if self.rotary else
                              t("guide.help."+method) + " " + t("guide.adjust_help"))
        self.warning = NoticeLabel(t("guide.reference"), kind="warn")
        v.addWidget(self.warning)
        row = QHBoxLayout()
        cancel = QPushButton(t("wizard.close"))
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton(t("guide.save_ref" if self.fixed else "guide.confirm"))
        self.ok.setObjectName("primary")
        self.ok.clicked.connect(self.save)
        for b in (cancel, self.ok):
            b.setAutoDefault(False)
        row.addWidget(cancel)
        row.addStretch(1)
        row.addWidget(self.ok)
        v.addLayout(row)
        if self.fixed:
            self.ok.setEnabled(False)
            def refresh():
                self.ok.setEnabled(self.empty.isChecked() or self.plate.isChecked() and self.mm.value() > 0)
            self.mm.valueChanged.connect(refresh)
            self.plate.toggled.connect(refresh)
            self.empty.toggled.connect(refresh)

    def _key(self):
        w = self.win
        d = w.drv_now()
        return (connection(d), getattr(d, "stop_count", 0), getattr(w, "_stop_n", 0),
                id(w.device), repr(w.device.focus_setup), repr(w.rotary), w.doc.thickness)

    def save(self):
        if self.ok.isHidden():
            return
        w, d = self.win, self.win.drv_now()
        pos = d.status.mpos if d is not None else None
        if not w.device.no_z_axis:
            if (self._key() != self.original or d is None or d.busy or d.status.state != "Idle"
                    or not w.device.enable_z or w.need_home() or not pos or len(pos) < 3
                    or not math.isfinite(pos[2]) or not getattr(d, "connected", False)):
                self.warning.setText(t("guide.unready"))
                return
        elif self._key() != self.original or d is None or d.busy or d.status.state != "Idle":
            self.warning.setText(t("guide.unready"))
            return
        if self.fixed:
            if not self.empty.isChecked() and (not self.plate.isChecked() or self.mm.value() <= 0):
                return
            if w.device.reverse_z or w.device.no_z_axis:
                self.warning.setText(t("guide.unsupported"))
                return
            mm = self.mm.value() if self.plate.isChecked() else 0
            w.invalidate_reference()
            w.bed_z = reference_from_plate(float(pos[2]), mm)
            if mm > 0 and math.isclose(mm, w.doc.thickness, abs_tol=1e-6):
                z_height.of(w).confirm(by_hand=True)
            msg = t("guide.ref_done", mm=num(mm))
            w.laser.material.set_reference(msg)
        else:
            if not z_height.of(w).confirm(by_hand=True):
                self.warning.setText(t("guide.unready"))
                return
            msg = t("guide.ready")
        self.info._kind = "ok"
        self.info.setText(msg)
        self.ok.setEnabled(False)
        self.ok.hide()
        if self.fixed:
            self.empty.setEnabled(False)
            self.plate.setEnabled(False)
            self.mm.setEnabled(False)
        w.status_state_text(msg)
