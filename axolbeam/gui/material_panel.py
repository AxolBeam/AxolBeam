"""Material box in the Laser panel (plate thickness, focus) and the colour rules dialog."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QPushButton)

from ..core.material import ACTION_LABELS, Rules, pass_depths, resolve
from .fresh_button import unless_stopped
from .number_field import ExactSpin
from .rules_ui import RulesDialog  # noqa: F401 - opened from here by the main window


def _dsb(lo, hi, dec, suffix, step=None, val=None):
    w = ExactSpin()
    w.setRange(lo, hi)
    w.setDecimals(dec)
    w.setSuffix(suffix)
    if step:
        w.setSingleStep(step)
    if val is not None:
        w.setValue(val)
    return w


THICKNESS = (0.1, 50.0)          # mm: the one range of every field for the plate thickness


class MaterialBox(QGroupBox):
    """Plate thickness from the calliper; focus is set from it."""
    changed = Signal()
    rulesRequested = Signal()
    measureRequested = Signal()
    bedRequested = Signal()

    def __init__(self, parent=None):
        super().__init__("Material", parent)
        f = QFormLayout(self)
        self.thickness = _dsb(*THICKNESS, 2, " mm", 0.1, 3.0)
        self.thickness.setParent(self)
        self.thickness.hide()  # Shared value for start preparation and camera geometry.
        rules = QPushButton("Materialwerte...")
        rules.setToolTip("Schneidtabelle je Plattenstärke, Startwerte fürs Gravieren, Taststift")
        rules.clicked.connect(self.rulesRequested.emit)
        f.addRow(rules)
        self.zmode = QComboBox()
        self.zmode.addItem("Taststift (antasten)", "probe")
        self.zmode.addItem("Fester Z-Bezug (ohne Taststift)", "fixed")
        self.zmode.setToolTip("Fester Z-Bezug: Bett-Höhe einmal von Hand setzen;\n"
                              "Fokus = Bett + Plattenstärke. Ungültig nach Homing, Alarm oder Abbruch.")
        f.addRow("Z-Bezug", self.zmode)
        self.b_bed = QPushButton("Bett-Null hier setzen")
        self.b_bed.setToolTip("Kopf vorher so stellen, dass der Fokus auf dem leeren Bett liegt")
        self.b_bed.clicked.connect(self.bedRequested.emit)
        f.addRow(self.b_bed)
        row = QHBoxLayout()
        self.measure = QPushButton("Antasten")
        self.measure.setToolTip("Referenzmessung wie dein Engrave-Makro: Taststift auf die Platte ($HZ),\n"
                                "X/Y homen, Fokus auf die Oberfläche. Alle Z-Werte gehen von hier aus.")
        unless_stopped(self.measure, self.measureRequested.emit)
        self.ref = QLabel("Referenz: keine Messung")
        row.addWidget(self.measure)
        row.addWidget(self.ref, 1)
        f.addRow(row)
        self.probe = QCheckBox("Vor jedem Start neu antasten")
        self.probe.setToolTip("Aus: es gilt die letzte Messung. Ohne gültige Messung fragt Start nach.")
        self.probe.setChecked(False)
        self.zauto = QCheckBox("Z automatisch (Schneiden tiefer, je Durchgang tiefer)")
        self.zauto.setChecked(True)
        f.addRow(self.probe)
        f.addRow(self.zauto)
        self.plan = QLabel("")
        self.plan.setWordWrap(True)
        self.plan.setStyleSheet("color: #b0b0b0")
        f.addRow(self.plan)
        self.zmode.currentIndexChanged.connect(self._zmode)
        self._zmode()
        self.thickness.valueChanged.connect(lambda *_: self.changed.emit())
        self.zauto.toggled.connect(lambda *_: self.changed.emit())

    def _zmode(self, *_):
        fixed = self.zmode.currentData() == "fixed"
        self.b_bed.setVisible(fixed)
        self.measure.setVisible(not fixed)
        self.probe.setVisible(not fixed)

    def set_reference(self, text: str | None):
        if text:
            self.ref.setText(f"Referenz: {text}")
            self.ref.setStyleSheet("color: #5fd35f")
        else:
            from . import i18n_de
            from .i18n_de_extra import en_of
            t = "Referenz: keine gültige Messung"
            self.ref.setText(en_of(t) if i18n_de.LANGUAGE == "en" else t)
            self.ref.setStyleSheet("color: #ffb04a")

    def show_plan(self, doc, rules: Rules):
        """One line per cutting layer: values and focus depths, so nothing is hidden."""
        t = self.thickness.value()
        out = []
        for l in doc.used_layers():
            eff, _ = resolve(l, t, rules)
            if not eff.output:
                continue
            label = ACTION_LABELS.get(eff.action, eff.mode)
            txt = f"{l.label} {label}: {eff.speed:g} mm/min, {eff.max_power:g} %, {eff.passes}×"
            if self.zauto.isChecked() and eff.action == "cut":
                d, notes = pass_depths(eff, t, rules.focus)
                txt += "  ·  Fokus " + " / ".join(f"{x:g}" for x in d) + " mm tief"
                if notes:
                    txt += "  ⚠ Taststift-Grenze"
            if eff.action == "cut" and eff.auto_values and not rules.cut_values(t)[3]:
                txt += "  (geschätzt)"
            out.append(txt)
        self.plan.setText("\n".join(out) if out else "")
