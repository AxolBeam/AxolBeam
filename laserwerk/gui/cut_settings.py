"""Cut Settings Editor (double-click a layer): all settings of one layer.

Layout like the reference program: head (Name, Output, Speed, Max/Min Power,
Mode, Constant Power Mode, Air Assist), a sub-layer bar (+, Clone, -,
Sub-Layer Name, Output Sub-Layer), and for Line the pages Common and Advanced,
for Fill the fill values. Buttons Reset to Default, Make Default, Make Default
for All, OK, Cancel."""
from __future__ import annotations
from .dialog_actions import DialogActions
from .number_field import ExactSpin
from .texts import t as _tx

from dataclasses import asdict, fields, replace

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSpinBox,
                               QTabBar, QTabWidget, QVBoxLayout, QWidget)

from ..core.document import ACTION_MODE, Document, Layer
from ..core.material import ACTION_LABELS, ACTIONS, resolve

_SKIP = ("index", "sublayers", "show", "priority")


def _dsb(lo, hi, dec, suffix, step=None, fine=False):
    w = ExactSpin()
    w.setRange(lo, hi)
    w.setDecimals(dec, fine)
    w.setSuffix(suffix)
    if step:
        w.setSingleStep(step)
    return w


class SpeedBox(ExactSpin):
    """Speed field for the Control Units of the device (mm/s, mm/min, inch/s, inch/min): shows the unit, the value
    stays mm/min inside (value() and setValue() work in mm/min)."""

    _unit = "mm/min"

    def __init__(self, unit: str = "mm/min"):
        super().__init__()
        self._unit = "mm/min"
        self.set_unit(unit)

    def unit(self) -> str:
        return self._unit

    def set_unit(self, unit: str):
        from ..core.units import norm_unit, speed_decimals
        unit = norm_unit(unit)
        if unit == self._unit and self.suffix():
            return
        self._unit = unit
        self.setDecimals(max(speed_decimals(unit), 0) + 2)      # the internal mm/min value must not be rounded
        self.setSuffix(" " + unit)
        self.setRange(1, 100000)
        self.setSingleStep(100)      # in mm/min, the internal unit
        self.setValue(self.value())

    def textFromValue(self, v):
        from ..core.units import speed_decimals, speed_to_display
        s = f"{speed_to_display(v, self._unit):.{speed_decimals(self._unit)}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s

    def read(self, t):
        from ..core.units import speed_from_display
        try:
            return speed_from_display(float(t.replace(",", ".").replace(self._unit, "").strip()), self._unit)
        except ValueError:
            return self.value()


def _speed_box(parent):
    """Speed spin box; it shows the Control Units of Device Settings (mm/s, mm/min, inch/s, inch/min)."""
    dev = getattr(parent.window(), "device", None) if parent is not None else None
    unit = getattr(dev, "speed_units", "mm/min") if dev is not None else "mm/min"
    return SpeedBox(unit)


def layer_values(l: Layer) -> dict:
    d = asdict(l)
    for k in _SKIP:
        d.pop(k, None)
    return d


def _t(de: str) -> str:
    from . import i18n_de
    if i18n_de.LANGUAGE == "en":
        from .i18n_de_extra import en_of
        return en_of(de)
    return de


class CutSettingsDialog(QDialog):
    def __init__(self, layer: Layer, parent=None, rules=None, thickness: float = 3.0, remember=None,
                 remember_all=None):
        super().__init__(parent)
        self.layer = layer
        self.rules, self.thickness = rules, thickness
        self.remember, self.remember_all = remember, remember_all
        self.entries: list[Layer] = [replace(s, sublayers=[]) for s in layer.settings_list()]
        self.cur = 0
        self.setWindowTitle(f"Cut Settings Editor – {layer.label}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        scroll = QScrollArea()                    # N9: on small screens the fields scroll, the buttons stay in view
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 6, 0)
        info = QLabel("Tipp: Halte die Maus über ein Feld, dann siehst du eine kurze Erklärung.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #b0b0b0")
        v.addWidget(info)

        # ------------------------------------------------------------ head
        head = QFormLayout()
        self.name = QLineEdit(layer.name)
        self.output = QCheckBox("Output")
        self.output.setChecked(layer.output)
        row = QHBoxLayout(); row.addWidget(self.name, 1); row.addWidget(self.output)
        head.addRow("Name", row)
        v.addLayout(head)

        # ------------------------------------------------------ sub-layers
        sub = QHBoxLayout()
        self.tabbar = QTabBar()
        self.tabbar.setExpanding(False)
        self.b_add = QPushButton("+")
        self.b_add.setToolTip("Unterebene hinzufügen")
        self.b_clone = QPushButton("Clone")
        self.b_del = QPushButton("−")
        self.b_del.setToolTip("Unterebene entfernen")
        for b in (self.b_add, self.b_clone, self.b_del):
            b.setMaximumWidth(90)
            b.setMinimumWidth(max(72, b.sizeHint().width() + 6))       # "Clone" / "Klonen" must not be cut off
        sub.addWidget(self.tabbar, 1)
        sub.addWidget(self.b_add)
        sub.addWidget(self.b_clone)
        sub.addWidget(self.b_del)
        v.addLayout(sub)
        subf = QHBoxLayout()
        self.sub_name = QLineEdit()
        self.sub_output = QCheckBox("Output Sub-Layer")
        subf.addWidget(QLabel("Sub-Layer Name"))
        subf.addWidget(self.sub_name, 1)
        subf.addWidget(self.sub_output)
        self.sub_row = QWidget()
        self.sub_row.setLayout(subf)
        v.addWidget(self.sub_row)

        top = QFormLayout()
        self.mode = QComboBox()
        for a in ACTIONS:
            self.mode.addItem(ACTION_LABELS[a], a)
        self.mode.setToolTip("Schneiden: Fokus ins Material, je Durchgang tiefer. Linie/Fläche: Fokus auf der Oberfläche.")
        self.speed = _speed_box(parent)
        self.power = _dsb(0, 100, 1, " %")
        self.minpower = _dsb(0, 100, 1, " %")
        self.minpower.setToolTip("Bei GRBL im Lasermodus (M4) regelt die Firmware die Leistung selbst; "
                                 "Min Power wirkt nur bei Graustufen")
        self.constant = QCheckBox("Constant Power Mode")
        self.constant.setToolTip("Leistung bleibt in Kurven und Ecken gleich, statt mit dem Tempo herunterzuregeln. "
                                 "Standard: aus (dynamisch).")
        self.air = QCheckBox("Air Assist")
        self.auto_values = QCheckBox("Werte aus Plattenstärke (Schneidtabelle)")
        self.auto_info = QLabel()
        self.auto_info.setWordWrap(True)
        self.auto_info.setStyleSheet("color: #b0b0b0")
        top.addRow("Mode", self.mode)
        top.addRow(self.auto_values)
        top.addRow(self.auto_info)
        top.addRow("Speed", self.speed)
        top.addRow("Max Power", self.power)
        top.addRow("Min Power", self.minpower)
        top.addRow(self.constant)
        top.addRow(self.air)
        columns = QHBoxLayout()
        main = QVBoxLayout()
        main.addLayout(top)
        main.addStretch(1)
        columns.addLayout(main, 4)
        v.addLayout(columns, 1)

        # ------------------------------------------------------- Line pages
        self.pages = QTabWidget()
        common = QWidget()
        fc = QFormLayout(common)
        self.passes = QSpinBox(); self.passes.setRange(1, 99)
        self.z_offset = _dsb(-20, 20, 3, " mm", 0.1, fine=True)
        self.z_offset.setToolTip("Positiv: Kopf für diese Ebene tiefer (Fokus ins Material)")
        self.z_step = _dsb(-10, 10, 3, " mm", 0.1, fine=True)
        self.z_step.setToolTip("Je weiterem Durchgang so viel tiefer")
        self.kerf = _dsb(-2, 2, 3, " mm", 0.01, fine=True)
        self.kerf.setToolTip("Breite der Schnittfuge. Außenkonturen wachsen, Löcher schrumpfen um die halbe Fuge.")
        self.kerf_info = QLabel()
        self.perforation = QCheckBox("Perforation Mode")
        self.perf_cut = _dsb(0.01, 100, 2, " mm", 0.1)
        self.perf_skip = _dsb(0.01, 100, 2, " mm", 0.1)
        fc.addRow("Number of Passes", self.passes)
        fc.addRow("Z Offset", self.z_offset)
        fc.addRow("Z step per pass", self.z_step)
        kr = QHBoxLayout(); kr.addWidget(self.kerf); kr.addWidget(self.kerf_info)
        fc.addRow("Kerf Offset", kr)
        fc.addRow(self.perforation)
        fc.addRow("Cut", self.perf_cut)
        fc.addRow("Skip", self.perf_skip)
        self.g_tabs = QGroupBox("Tabs / Bridges")
        self.g_tabs.setCheckable(True)
        ft = QFormLayout(self.g_tabs)
        self.tab_auto = QComboBox(); self.tab_auto.addItem(_tx("tabs.auto"), "auto")
        self.tab_auto.addItem(_tx("tabs.manual"), "manual")
        self.tab_size = _dsb(0.05, 10, 2, " mm", 0.1)
        self.tab_count = QSpinBox(); self.tab_count.setRange(0, 50)
        # 0 = only manual tabs (set by Add Tabs / old files); must survive OK unchanged
        self.tab_count.setSpecialValueText("0 (nur Hand-Brücken)")
        self.tab_spacing = _dsb(0, 1000, 2, " mm", 5)
        self.tab_spacing.setSpecialValueText("aus (Stege pro Form gilt)")
        self.tab_max = QSpinBox(); self.tab_max.setRange(0, 999); self.tab_max.setSpecialValueText("keine Grenze")
        self.tab_power = _dsb(0, 100, 0, _t(" % der Maximalleistung"), 5)
        self.tab_skip = QCheckBox("Skip Inner Shapes")
        ft.addRow("Tab Generation", self.tab_auto)
        ft.addRow("Tab Size", self.tab_size)
        ft.addRow("Tabs Per Shape", self.tab_count)
        ft.addRow("Even Spacing", self.tab_spacing)
        ft.addRow("Limit Max Tabs", self.tab_max)
        ft.addRow("Tab Cut Power", self.tab_power)
        ft.addRow(self.tab_skip)
        self.pages.addTab(common, _t("Allgemein"))

        adv = QWidget()
        fa = QFormLayout(adv)
        self.start_pause = _dsb(0, 10000, 2, " ms", 1)
        self.start_through = QCheckBox("Cut Through")
        self.end_pause = _dsb(0, 10000, 2, " ms", 1)
        self.end_through = QCheckBox("Cut Through")
        self.pause_power = _dsb(0, 100, 2, " %")
        self.overcut = _dsb(0, 50, 2, " mm", 0.1)
        self.lead_in = QCheckBox("Add Lead-In")
        self.lead_out = QCheckBox("Add Lead-Out")
        self.lead_style = QComboBox(); self.lead_style.addItem("Line", "line"); self.lead_style.addItem("Arc", "arc")
        self.lead_angle = _dsb(-180, 180, 2, "°")
        self.lead_length = _dsb(0, 50, 1, " mm", 0.5)
        r = QHBoxLayout(); r.addWidget(self.start_pause); r.addWidget(self.start_through)
        fa.addRow("Start Pause Time", r)
        r = QHBoxLayout(); r.addWidget(self.end_pause); r.addWidget(self.end_through)
        fa.addRow("End Pause Time", r)
        fa.addRow("Power", self.pause_power)
        fa.addRow("Overcut", self.overcut)
        r = QHBoxLayout(); r.addWidget(self.lead_in); r.addWidget(self.lead_out)
        fa.addRow(r)
        fa.addRow("Lead In/Out style", self.lead_style)
        fa.addRow("Angle", self.lead_angle)
        fa.addRow("Length", self.lead_length)
        self.pages.addTab(adv, "Advanced")
        self.pages.addTab(self.g_tabs, _tx("layout.tabs"))
        columns.addWidget(self.pages, 5)

        self.g_fill = QTabWidget()
        scan, depth, details = QWidget(), QWidget(), QWidget()
        ff, zform, extra = QFormLayout(scan), QFormLayout(depth), QFormLayout(details)
        self.g_fill.addTab(scan, "")
        self.g_fill.addTab(depth, _tx("layout.depth"))
        self.g_fill.addTab(details, _tx("layout.detail"))
        self.interval = _dsb(0.01, 5, 4, " mm", 0.01, fine=True)
        self.lpi = _dsb(5, 2540, 2, "", 1)
        self.lpi.setToolTip("Lines per Inch / DPI = 25,4 / Line Interval")
        self.overscan = _dsb(0, 100, 2, " %", 0.5)
        self.overscan_mm = QLabel()
        self.bidir = QCheckBox("Bi-directional fill")
        self.crosshatch = QCheckBox("Cross-Hatch")
        self.f_passes = QSpinBox(); self.f_passes.setRange(1, 99)
        self.scan_angle = _dsb(-360, 360, 2, "°", 1)
        self.angle_inc = _dsb(-360, 360, 2, "°", 1)
        self.fill_group = QComboBox()
        for k, t in (("all", "Fill All Shapes at Once"), ("groups", "Fill Groups Together"),
                     ("individual", "Fill Shapes Individually")):
            self.fill_group.addItem(t, k)
        self.ramp = _dsb(0, 50, 2, " mm", 0.1)
        self.ramp_outer = QCheckBox("Ramp Outer Edge")
        self.flood = QCheckBox("Flood Fill")
        # image only
        self.image_mode = QComboBox()
        from ..core.raster import IMAGE_MODES, MODE_LABELS as IMG_LABELS
        for k in IMAGE_MODES:
            self.image_mode.addItem(_t(IMG_LABELS[k]), k)
        self.negative = QCheckBox("Negative Image")
        self.pass_through = QCheckBox("Pass-Through")
        self.dot_width = _dsb(0, 5, 3, " mm", 0.01, fine=True)
        self.cells = _dsb(1, 300, 1, "", 1)
        self.ht_angle = _dsb(-180, 180, 1, "°", 1)
        self.fz_offset = _dsb(-20, 20, 3, " mm", 0.1, fine=True)
        self.fz_step = _dsb(-10, 10, 3, " mm", 0.1, fine=True)
        for a, b in ((self.z_offset, self.fz_offset), (self.z_step, self.fz_step)):     # same value on both pages
            a.valueChanged.connect(lambda v, b=b: b.setValue(v) if abs(b.value() - v) > 1e-9 else None)
            b.valueChanged.connect(lambda v, a=a: a.setValue(v) if abs(a.value() - v) > 1e-9 else None)
        self.ramp.setToolTip("Ramp Length: the laser power slopes from Min Power at the edge to full power this far "
                             "inside (hole edges; with Ramp Outer Edge also the outer edges).")
        self.flood.setToolTip("Flood Fill: the fill follows neighbouring rows so the head crosses less blank space.")
        rows = (("Image Mode", self.image_mode), ("", self.negative), ("", self.pass_through),
                ("Line Interval", self.interval), ("Lines per Inch", self.lpi),
                ("Overscanning", self.overscan), ("", self.overscan_mm), ("Scan Angle", self.scan_angle),
                ("Angle Increment", self.angle_inc), ("Number of Passes", self.f_passes), ("Z Offset", self.fz_offset),
                ("Z step per pass", self.fz_step), ("", self.bidir),
                ("", self.crosshatch), ("", self.fill_group), ("Dot Width Correction", self.dot_width),
                ("Cells per Inch", self.cells), ("Halftone Angle", self.ht_angle),
                ("Ramp Length", self.ramp), ("", self.ramp_outer), ("", self.flood))
        self._forms = {}
        for label, w in rows:
            form = ff
            if w in (self.f_passes, self.fz_offset, self.fz_step):
                form = zform
            elif w in (self.negative, self.pass_through, self.crosshatch, self.fill_group, self.dot_width,
                       self.cells, self.ht_angle, self.ramp, self.ramp_outer, self.flood):
                form = extra
            form.addRow(label, w)
            self._forms[w] = form
        columns.addWidget(self.g_fill, 5)

        # ---------------------------------------------------------- buttons
        bl = QHBoxLayout()
        self.b_reset = QPushButton("Reset to Default")
        self.b_default = QPushButton("Make Default")
        self.b_default_all = QPushButton("Make Default for All")
        for b in (self.b_reset, self.b_default, self.b_default_all):
            bl.addWidget(b)
        bl.addStretch(1)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bl.addWidget(bb)
        self._default_wish = None                # "one" / "all": carried out with OK, forgotten with Cancel
        self.default_note = QLabel()
        self.default_note.setObjectName("soft")
        self.default_note.hide()
        outer.addWidget(self.default_note)
        outer.addLayout(bl)

        # ---------------------------------------------------------- wiring
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.mode.currentIndexChanged.connect(self._action_changed)
        self.auto_values.toggled.connect(self._action_changed)
        self.interval.valueChanged.connect(self._lpi)
        self.lpi.valueChanged.connect(self._from_lpi)
        self.overscan.valueChanged.connect(self._overscan_info)
        self.speed.valueChanged.connect(self._overscan_info)
        self.image_mode.currentIndexChanged.connect(self._mode_changed)
        self.interval.valueChanged.connect(lambda v: self.dot_width.setMaximum(v * 0.9))
        self.kerf.valueChanged.connect(self._kerf_info)
        self.perforation.toggled.connect(self._enable)
        self.lead_in.toggled.connect(self._enable)
        self.lead_out.toggled.connect(self._enable)
        self.start_through.toggled.connect(self._enable)
        self.end_through.toggled.connect(self._enable)

        self.tab_count.valueChanged.connect(self._tabs_by_count)
        self.tab_auto.currentIndexChanged.connect(self._tabs_kind)
        self.tabbar.currentChanged.connect(self._switch)
        self.b_add.clicked.connect(self.add_sub)
        self.b_clone.clicked.connect(self.clone_sub)
        self.b_del.clicked.connect(self.remove_sub)
        self.b_reset.clicked.connect(self.reset_default)
        self.b_default.clicked.connect(self.make_default)
        self.b_default_all.clicked.connect(self.make_default_all)
        self._fill_tabs()
        self._load(self.entries[0])
        from .cut_tips import apply_cut_tips
        apply_cut_tips(self)
        from .winfit import fit_resize
        fit_resize(self, 940, 610)

    # ------------------------------------------------------------ entries
    def _tab_name(self, i):
        e = self.entries[i]
        return e.sub_name or (f"{ACTION_LABELS.get(e.action, e.action)}" if i else _tx("cut.sub_main"))

    def _fill_tabs(self):
        self.tabbar.blockSignals(True)
        while self.tabbar.count():
            self.tabbar.removeTab(0)
        for i in range(len(self.entries)):
            self.tabbar.addTab(self._tab_name(i))
        self.tabbar.setCurrentIndex(self.cur)
        self.tabbar.blockSignals(False)
        self.b_del.setEnabled(len(self.entries) > 1 and self.cur > 0)
        self.sub_row.setVisible(len(self.entries) > 1)

    def _switch(self, i):
        if i < 0 or i == self.cur:
            return
        self._store()
        self.cur = i
        self._load(self.entries[i])
        self.b_del.setEnabled(i > 0)

    def add_sub(self):
        self._store()
        base = self.entries[0]
        new = Layer(base.index, action="score", mode="line", speed=base.speed, max_power=base.max_power,
                    sub_name=f"Sub {len(self.entries)}")
        self.entries.append(new)
        self.cur = len(self.entries) - 1
        self._fill_tabs()
        self._load(new)

    def clone_sub(self):
        self._store()
        new = replace(self.entries[self.cur], sublayers=[], sub_name=f"Sub {len(self.entries)}", sub_output=True)
        self.entries.append(new)
        self.cur = len(self.entries) - 1
        self._fill_tabs()
        self._load(new)

    def remove_sub(self):
        if self.cur == 0 or len(self.entries) < 2:
            return
        del self.entries[self.cur]
        self.cur -= 1
        self._fill_tabs()
        self._load(self.entries[self.cur])

    # ----------------------------------------------------------- defaults
    def reset_default(self):
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import Qt
        shift = bool(QGuiApplication.keyboardModifiers() & Qt.ShiftModifier)   # Shift: the universal defaults
        d = None if shift else Document.layer_defaults.get(self.layer.index)
        base = Layer(self.layer.index)
        if d:
            known = {f.name for f in fields(Layer)}
            base = Layer(self.layer.index, **{k: v for k, v in d.items() if k in known and k not in _SKIP})
        keep = (self.entries[self.cur].sub_name, self.entries[self.cur].sub_output)
        self.entries[self.cur] = replace(base, sublayers=[], sub_name=keep[0], sub_output=keep[1])
        self._load(self.entries[self.cur])

    def make_default(self):
        self._note_default("one", "cut.default_noted")

    def make_default_all(self):
        self._note_default("all", "cut.default_all_noted")

    def _note_default(self, wish, key):
        self._default_wish = wish
        self.default_note.setText(_tx(key))
        self.default_note.show()

    # --------------------------------------------------------------- form
    def _load(self, e: Layer):
        self._loading = True
        self.mode.setCurrentIndex(max(0, self.mode.findData(e.action)))
        self.auto_values.setChecked(e.auto_values)
        self.speed.setValue(e.speed)
        self.power.setValue(e.max_power)
        self.minpower.setValue(e.min_power)
        self.constant.setChecked(e.constant_power)
        self.air.setChecked(e.air)
        self.passes.setValue(e.passes)
        self.f_passes.setValue(e.passes)
        self.z_offset.setValue(e.z_offset)
        self.z_step.setValue(e.z_step)
        self.kerf.setValue(e.kerf)
        self.perforation.setChecked(e.perforation)
        self.perf_cut.setValue(e.perf_cut)
        self.perf_skip.setValue(e.perf_skip)
        self.g_tabs.setChecked(e.tabs)
        self.tab_size.setValue(e.tab_size)
        self.tab_count.setValue(e.tab_count)
        self.tab_spacing.setValue(e.tab_spacing)
        self.tab_max.setValue(e.tab_max)
        self.tab_power.setValue(e.tab_power)
        self.tab_skip.setChecked(e.tab_skip_inner)
        self.tab_auto.setCurrentIndex(self.tab_auto.findData("manual" if e.tab_manual else "auto"))
        self._tabs_kind()
        self.start_pause.setValue(e.start_pause)
        self.end_pause.setValue(e.end_pause)
        self.start_through.setChecked(e.start_through)
        self.end_through.setChecked(e.end_through)
        self.pause_power.setValue(e.pause_power)
        self.overcut.setValue(e.overcut)
        self.lead_in.setChecked(e.lead_in)
        self.lead_out.setChecked(e.lead_out)
        self.lead_style.setCurrentIndex(max(0, self.lead_style.findData(e.lead_style)))
        self.lead_angle.setValue(e.lead_angle)
        self.lead_length.setValue(e.lead_length)
        self.interval.setValue(e.interval)
        self.overscan.setValue(e.overscan)
        self.bidir.setChecked(e.bidirectional)
        self.crosshatch.setChecked(e.crosshatch)
        self.scan_angle.setValue(e.angle)
        self.angle_inc.setValue(e.angle_increment)
        self.fill_group.setCurrentIndex(max(0, self.fill_group.findData(e.fill_group)))
        self.ramp.setValue(e.ramp_length)
        self.ramp_outer.setChecked(e.ramp_outer)
        self.flood.setChecked(e.flood_fill)
        self.image_mode.setCurrentIndex(max(0, self.image_mode.findData(e.image_mode)))
        self.negative.setChecked(e.negative)
        self.pass_through.setChecked(e.pass_through)
        self.dot_width.setMaximum(max(e.interval * 0.9, 0.001))
        self.dot_width.setValue(e.dot_width)
        self.cells.setValue(e.cells_per_inch)
        self.ht_angle.setValue(e.halftone_angle)
        self.sub_name.setText(e.sub_name)
        self.sub_output.setChecked(e.sub_output)
        self.sub_name.setEnabled(self.cur > 0)
        self.sub_output.setEnabled(self.cur > 0)
        self._loading = False
        self._mode_changed()
        self._action_changed()
        self._lpi()
        self._kerf_info()
        self._enable()

    def _store(self):
        e = self.entries[self.cur]
        e.action = self.mode.currentData()
        e.mode = ACTION_MODE[e.action]
        e.auto_values = self.auto_values.isChecked()
        e.speed = self.speed.value()
        e.max_power = self.power.value()
        e.min_power = self.minpower.value()
        e.constant_power = self.constant.isChecked()
        e.air = self.air.isChecked()
        e.passes = self.f_passes.value() if e.mode in ("fill", "offset", "image") else self.passes.value()
        e.z_offset = self.z_offset.value()
        e.z_step = self.z_step.value()
        e.kerf = self.kerf.value()
        e.perforation = self.perforation.isChecked()
        e.perf_cut = self.perf_cut.value()
        e.perf_skip = self.perf_skip.value()
        e.tabs = self.g_tabs.isChecked()
        e.tab_size = self.tab_size.value()
        e.tab_count = self.tab_count.value()
        e.tab_spacing = self.tab_spacing.value()
        e.tab_max = self.tab_max.value()
        e.tab_manual = self.tab_auto.currentData() == "manual"
        e.tab_power = self.tab_power.value()
        e.tab_skip_inner = self.tab_skip.isChecked()
        e.start_pause = self.start_pause.value()
        e.end_pause = self.end_pause.value()
        e.start_through = self.start_through.isChecked()
        e.end_through = self.end_through.isChecked()
        e.pause_power = self.pause_power.value()
        e.overcut = self.overcut.value()
        e.lead_in = self.lead_in.isChecked()
        e.lead_out = self.lead_out.isChecked()
        e.lead_style = self.lead_style.currentData()
        e.lead_angle = self.lead_angle.value()
        e.lead_length = self.lead_length.value()
        e.interval = self.interval.value()
        e.overscan = self.overscan.value()
        e.bidirectional = self.bidir.isChecked()
        e.crosshatch = self.crosshatch.isChecked()
        e.angle = self.scan_angle.value()
        e.angle_increment = self.angle_inc.value()
        e.fill_group = self.fill_group.currentData()
        e.ramp_length = self.ramp.value()
        e.ramp_outer = self.ramp_outer.isChecked()
        e.flood_fill = self.flood.isChecked()
        e.image_mode = self.image_mode.currentData()
        e.negative = self.negative.isChecked()
        e.pass_through = self.pass_through.isChecked()
        e.dot_width = self.dot_width.value()
        e.cells_per_inch = self.cells.value()
        e.halftone_angle = self.ht_angle.value()
        if self.cur > 0:
            e.sub_name = self.sub_name.text().strip()
            e.sub_output = self.sub_output.isChecked()
            self.tabbar.setTabText(self.cur, self._tab_name(self.cur))

    def _action_changed(self, *_):
        if getattr(self, "_loading", False):
            return
        a = self.mode.currentData()
        self.auto_values.setVisible(a == "cut")
        auto = a == "cut" and self.auto_values.isChecked() and self.rules is not None
        for w in (self.speed, self.power, self.passes):
            w.setEnabled(not auto)
        self.auto_info.setVisible(auto)
        if not auto:
            self.auto_info.setText("")
            return
        eff, notes = resolve(replace(self.entries[self.cur], action=a, auto_values=True), self.thickness, self.rules)
        self.speed.setValue(eff.speed)
        self.power.setValue(eff.max_power)
        self.passes.setValue(eff.passes)
        self.auto_info.setText(f"Bei {self.thickness:g} mm Plattenstärke" + ("\n" + notes[0] if notes else ""))

    def _row(self, w, on):
        w.setVisible(on)
        lab = self._forms[w].labelForField(w)
        if lab is not None:
            lab.setVisible(on)

    def _mode_changed(self, *_):
        m = ACTION_MODE.get(self.mode.currentData(), "line")
        self.pages.setVisible(m == "line")
        self.g_fill.setVisible(m in ("fill", "offset", "image"))
        img, fill = m == "image", m == "fill"
        im = self.image_mode.currentData()
        for w in (self.image_mode, self.negative, self.pass_through, self.dot_width):
            self._row(w, img)
        for w in (self.cells, self.ht_angle):
            self._row(w, img and im == "halftone")
        self._row(self.ramp, fill)
        for w in (self.crosshatch, self.fill_group, self.ramp_outer, self.flood):
            self._row(w, fill)
        for w in (self.overscan, self.overscan_mm, self.scan_angle, self.angle_inc, self.bidir):
            self._row(w, m != "offset")
        self.g_fill.setTabText(0, {"image": _t("Bild"), "offset": _t("Versatzfüllung")}.get(m, _t("Füllen")))
        self.g_fill.setTabVisible(2, fill or img)
        self.g_fill.setCurrentIndex(0)

    def _tabs_kind(self, *_):
        """Only tabs set by hand: number, spacing and limit have nothing to say."""
        auto = self.tab_auto.currentData() == "auto"
        for w in (self.tab_count, self.tab_spacing, self.tab_max, self.tab_skip):
            w.setEnabled(auto)

    def _tabs_by_count(self, *_):
        if not getattr(self, "_loading", False) and self.tab_spacing.value() > 0:
            self.tab_spacing.setValue(0.0)

    def _from_lpi(self, v):
        if getattr(self, "_lpi_busy", False) or v <= 0:
            return
        self._lpi_busy = True
        self.interval.setValue(25.4 / v)
        self._lpi_busy = False

    def _overscan_info(self, *_):
        mm = self.speed.value() / 60.0 * self.overscan.value() / 100.0
        self.overscan_mm.setText(f"{mm:.2f}mm")

    def _enable(self, *_):
        for w in (self.perf_cut, self.perf_skip):
            w.setEnabled(self.perforation.isChecked())
        lead = self.lead_in.isChecked() or self.lead_out.isChecked()
        for w in (self.lead_style, self.lead_angle, self.lead_length):
            w.setEnabled(lead)
        self.pause_power.setEnabled(self.start_through.isChecked() or self.end_through.isChecked())

    def _lpi(self, *_):
        if getattr(self, "_lpi_busy", False):
            return
        self._lpi_busy = True
        self.lpi.setValue(25.4 / self.interval.value())
        self._lpi_busy = False
        self._overscan_info()

    def _kerf_info(self, *_):
        k = self.kerf.value()
        self.kerf_info.setText(_t("(aus)") if abs(k) < 1e-9 else (_t("nach außen") if k > 0 else _t("nach innen")))

    # --------------------------------------------------------------- apply
    def _result_layer(self) -> Layer:
        main = replace(self.entries[0], index=self.layer.index, name=self.name.text().strip(),
                       output=self.output.isChecked(), show=self.layer.show, priority=self.layer.priority)
        main.sublayers = [layer_values(e) for e in self.entries[1:]]
        return main

    def apply(self):
        self._store()
        res = self._result_layer()
        for f in fields(Layer):
            setattr(self.layer, f.name, getattr(res, f.name))
        save = {"one": self.remember, "all": self.remember_all}.get(self._default_wish)
        if save:
            save(res)
