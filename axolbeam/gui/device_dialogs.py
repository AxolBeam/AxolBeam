"""Dialogs of stage 9: Optimization Settings, Device Settings (Dimensions /
Basic Settings / G-code / Additional Settings / Extensions), Machine Settings
($-values) with backup, compare and axis calibration, Job Log, Job Checklist."""
from __future__ import annotations
from .dialog_actions import DialogActions
from .number_field import ExactSpin
from .winfit import fit_resize

import json
import os
from dataclasses import fields

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from ..core.device import AIR_COMMANDS, DeviceProfile, OptimizeSettings
from .machine_ui import MachineSettingsDialog, backup_dir  # noqa: F401 - opened from here
from .small_tools_ui import ChecklistDialog, JobLogDialog  # noqa: F401 - opened from here
from .texts import t as _txt


def _dsb(lo, hi, dec, suffix="", value=0.0, step=None):
    """A length that may be below 0.01 shows its third decimal."""
    w = ExactSpin()
    w.setRange(lo, hi)
    w.setDecimals(dec, fine=0 < lo < 0.01)
    w.setSuffix(suffix)
    w.setValue(value)
    if step:
        w.setSingleStep(step)
    return w


def _defaults_path() -> str:
    base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
    return os.path.join(base, "optimize_defaults.json")


# =================================================================== optimize
class OptimizationDialog(QDialog):
    def __init__(self, opt: OptimizeSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Optimization Settings")
        self.opt = opt
        v = QVBoxLayout(self)
        self.enabled = QCheckBox("Enable Optimization and output re-ordering")
        v.addWidget(self.enabled)
        g = QGroupBox("These are optional, and can be re-ordered.")
        gl = QHBoxLayout(g)
        self.orders = QListWidget()
        self.orders.setDragDropMode(QAbstractItemView.InternalMove)
        gl.addWidget(self.orders, 1)
        bl = QVBoxLayout()
        self.b_layer = QPushButton("Order by Layer")
        self.b_group = QPushButton("Order by Group")
        self.b_prio = QPushButton("Order by Priority")
        self.b_remove = QPushButton("Remove")
        self.b_up = QPushButton("▲")
        self.b_down = QPushButton("▼")
        for b in (self.b_layer, self.b_group, self.b_prio, self.b_remove, self.b_up, self.b_down):
            bl.addWidget(b)
        bl.addStretch(1)
        gl.addLayout(bl)
        v.addWidget(g)
        a = QGroupBox("Additional Options")
        al = QGridLayout(a)
        self.inner = QCheckBox("Cut Inner Shapes First")
        self.by_dir = QCheckBox("Cut in Direction Order")
        self.dirs = {}
        self.dir_group = QButtonGroup(self)
        for i, (key, text) in enumerate((("top", "From Top"), ("bottom", "From Bottom"), ("left", "From Left"),
                                         ("right", "From Right"))):
            rb = QRadioButton(text)
            self.dirs[key] = rb
            self.dir_group.addButton(rb)
            al.addWidget(rb, 2 + i // 2, 1 + i % 2)
        self.travel = QCheckBox("Reduce Travel Moves")
        self.backlash = QCheckBox("Hide Backlash")
        self.dir_changes = QCheckBox("Reduce Direction Changes")
        self.best_start = QCheckBox("Choose Best Starting Point")
        self.corners = QCheckBox("Choose Corners, if Possible")
        self.best_dir = QCheckBox("Choose Best Direction")
        self.overlaps = QCheckBox("Remove Overlapping Lines")
        self.overlap_dist = _dsb(0.001, 1, 3, " mm", 0.025, 0.005)
        al.addWidget(self.inner, 0, 0)
        al.addWidget(self.by_dir, 1, 0)
        al.addWidget(self.travel, 4, 0)
        al.addWidget(self.backlash, 5, 0)
        al.addWidget(self.dir_changes, 6, 0)
        al.addWidget(self.best_start, 7, 0)
        al.addWidget(self.corners, 8, 0)
        al.addWidget(self.best_dir, 9, 0)
        al.addWidget(self.overlaps, 10, 0)
        r = QHBoxLayout(); r.addWidget(QLabel("Distance:")); r.addWidget(self.overlap_dist)
        al.addLayout(r, 10, 1, 1, 2)
        v.addWidget(a)
        bb = QHBoxLayout()
        self.b_set_def = QPushButton("Set as Defaults")
        self.b_reset_def = QPushButton("Reset to Defaults")
        bb.addWidget(self.b_set_def)
        bb.addWidget(self.b_reset_def)
        bb.addStretch(1)
        box = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        bb.addWidget(box)
        v.addLayout(bb)
        self.b_layer.clicked.connect(lambda: self._add("layer"))
        self.b_group.clicked.connect(lambda: self._add("group"))
        self.b_prio.clicked.connect(lambda: self._add("priority"))
        self.b_remove.clicked.connect(self._remove)
        self.b_up.clicked.connect(lambda: self._move(-1))
        self.b_down.clicked.connect(lambda: self._move(1))
        self.b_set_def.clicked.connect(self.set_defaults)
        self.b_reset_def.clicked.connect(self.reset_defaults)
        self.enabled.toggled.connect(self._enable)
        self.by_dir.toggled.connect(self._enable)
        self.best_start.toggled.connect(self._enable)
        self.overlaps.toggled.connect(self._enable)
        self.load(opt)

    def load(self, o: OptimizeSettings):
        self.enabled.setChecked(o.enabled)
        self.orders.clear()
        for k in o.orders:
            it = QListWidgetItem(_txt(f"order.{k}"))
            it.setData(Qt.UserRole, k)
            self.orders.addItem(it)
        self.inner.setChecked(o.inner_first)
        self.by_dir.setChecked(o.by_direction)
        self.dirs.get(o.direction, self.dirs["bottom"]).setChecked(True)
        self.travel.setChecked(o.reduce_travel)
        self.backlash.setChecked(o.hide_backlash)
        self.dir_changes.setChecked(o.reduce_direction_changes)
        self.best_start.setChecked(o.best_start)
        self.corners.setChecked(o.corners)
        self.best_dir.setChecked(o.best_direction)
        self.overlaps.setChecked(o.remove_overlaps)
        self.overlap_dist.setValue(o.overlap_distance)
        self._enable()

    def _enable(self, *_):
        on = self.enabled.isChecked()
        for w in (self.orders, self.b_layer, self.b_group, self.b_prio, self.b_remove, self.b_up, self.b_down,
                  self.inner, self.by_dir, self.travel, self.backlash, self.dir_changes, self.best_start,
                  self.best_dir, self.overlaps):
            w.setEnabled(on)
        for rb in self.dirs.values():
            rb.setEnabled(on and self.by_dir.isChecked())
        self.corners.setEnabled(on and self.best_start.isChecked())
        self.overlap_dist.setEnabled(on and self.overlaps.isChecked())

    def _keys(self):
        return [self.orders.item(i).data(Qt.UserRole) for i in range(self.orders.count())]

    def _add(self, k):
        if k in self._keys():
            return
        it = QListWidgetItem(_txt(f"order.{k}"))
        it.setData(Qt.UserRole, k)
        self.orders.addItem(it)

    def _remove(self):
        r = self.orders.currentRow()
        if r >= 0:
            self.orders.takeItem(r)

    def _move(self, d):
        r = self.orders.currentRow()
        if r < 0 or not 0 <= r + d < self.orders.count():
            return
        it = self.orders.takeItem(r)
        self.orders.insertItem(r + d, it)
        self.orders.setCurrentRow(r + d)

    def result_settings(self) -> OptimizeSettings:
        direction = next(k for k, rb in self.dirs.items() if rb.isChecked()) if any(
            rb.isChecked() for rb in self.dirs.values()) else "bottom"
        return OptimizeSettings(self.enabled.isChecked(), self._keys(), self.inner.isChecked(),
                                self.by_dir.isChecked(), direction, self.travel.isChecked(),
                                self.backlash.isChecked(), self.dir_changes.isChecked(),
                                self.best_start.isChecked(), self.corners.isChecked(),
                                self.best_dir.isChecked(), self.overlaps.isChecked(), self.overlap_dist.value())

    def set_defaults(self):
        from dataclasses import asdict
        from ..core.fileio import write_text
        p = _defaults_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        write_text(p, json.dumps(asdict(self.result_settings()), indent=1))

    def reset_defaults(self):
        p = _defaults_path()
        o = OptimizeSettings()
        from PySide6.QtGui import QGuiApplication
        shift = bool(QGuiApplication.keyboardModifiers() & Qt.ShiftModifier)   # Shift: the universal defaults
        if os.path.exists(p) and not shift:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            known = {f.name for f in fields(OptimizeSettings)}
            o = OptimizeSettings(**{k: v for k, v in d.items() if k in known})
        self.load(o)

    def apply(self):
        r = self.result_settings()
        for f in fields(OptimizeSettings):
            setattr(self.opt, f.name, getattr(r, f.name))


# ===================================================================== device
NOT_YET = {       # shown, locked: no effect in Laserwerk (yet); the tooltip says why
    "cnc_machine": "nicht umgesetzt", "machine_coords": "nicht umgesetzt",
    "tab_pulse_width": "GRBL im M4-Modus fährt Teilleistung direkt; Pulsen würde den Planer fluten",
    "rotary_in_project": "Rotary gehört zum Gerät, nicht zum Projekt",
    "jog_with_j": "AxolBeam fährt immer mit $J, sicher abbrechbar",
    "query_position": "AxolBeam fragt die Position immer über den Status ab", "gcode_clustering": "nicht umgesetzt",
}


class DeviceSettingsDialog(QDialog):
    """Device Settings with the tabs observed in the reference program."""

    def __init__(self, dev: DeviceProfile, parent=None, read_controller=None):
        super().__init__(parent)
        self.dev = dev
        self.read_controller = read_controller
        self.setWindowTitle(f"Device Settings – {dev.name}")
        self.w: dict[str, QWidget] = {}
        v = QVBoxLayout(self)
        from .device_tips import warn_label
        v.addWidget(warn_label())                  # safety values: visible warning on top
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        self._dimensions()
        self._basic()
        self._gcode()
        self._additional()
        self._extensions()
        box = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        v.addWidget(box)
        self.load(dev)
        from .device_tips import apply_device_tips
        apply_device_tips(self)
        fit_resize(self, 560, 880)
        self.w["speed_units"].currentIndexChanged.connect(self._units_changed)
        # switches that do not act yet are greyed out, with the stage that brings them
        for key, later in NOT_YET.items():
            if key in self.w:
                self.w[key].setEnabled(False)
                self.w[key].setToolTip(f"Noch ohne Wirkung ({later})")

    # ---- helpers
    def _chk(self, key, text):
        w = QCheckBox(text)
        self.w[key] = w
        return w

    def _num(self, key, lo, hi, dec, suffix="", step=None):
        w = _dsb(lo, hi, dec, suffix, 0, step)
        self.w[key] = w
        return w

    def _int(self, key, lo, hi):
        w = QSpinBox()
        w.setRange(lo, hi)
        self.w[key] = w
        return w

    def _scroll_tab(self, p, title):
        """Tab page that scrolls when the window is smaller than the page (small screens)."""
        from PySide6.QtWidgets import QScrollArea
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QScrollArea.NoFrame)
        sa.setWidget(p)
        self.tabs.addTab(sa, title)

    def _page(self, title):
        p = QWidget()
        f = QFormLayout(p)
        self._scroll_tab(p, title)
        return f

    def _dimensions(self):
        f = self._page("Dimensions / Units")
        self.name = QLineEdit()
        f.addRow("Device Name", self.name)
        f.addRow("Width", self._num("width", 10, 5000, 1, " mm"))
        f.addRow("Height", self._num("height", 10, 5000, 1, " mm"))
        f.addRow(self._chk("cnc_machine", "CNC Machine"))
        f.addRow(self._chk("machine_coords", "Machine Coordinates"))
        r = QHBoxLayout()
        r.addWidget(self._chk("pointer_offset", "Enable pointer offset"))
        r.addWidget(QLabel("X")); r.addWidget(self._num("pointer_x", -500, 500, 2, " mm"))
        r.addWidget(QLabel("Y")); r.addWidget(self._num("pointer_y", -500, 500, 2, " mm"))
        f.addRow(r)
        og = QGroupBox("Origin")
        gl = QGridLayout(og)
        self.origin_btns = {}
        grp = QButtonGroup(self)
        for key, (r_, c_) in {"tl": (0, 0), "tr": (0, 1), "bl": (1, 0), "br": (1, 1)}.items():
            rb = QRadioButton({"tl": "Top Left", "tr": "Top Right", "bl": "Bottom Left", "br": "Bottom Right"}[key])
            grp.addButton(rb)
            self.origin_btns[key] = rb
            gl.addWidget(rb, r_, c_)
        f.addRow(og)
        f.addRow(self._chk("enable_z", "Enable Z Axis"))
        f.addRow(self._chk("reverse_z", "Reverse Z Direction"))
        f.addRow(self._chk("relative_z_only", "Relative Z Moves Only"))
        f.addRow(self._chk("optimize_z", "Optimize Z Moves"))
        self.cb_metric = QComboBox(); self.cb_metric.addItems([_txt("devset.units.metric"), _txt("devset.units.imperial")])
        f.addRow("Device Units", self.cb_metric)
        su = QComboBox(); su.addItems(["mm/min", "mm/s", "inch/min", "inch/s"])
        self.w["speed_units"] = su
        f.addRow("Control Units", su)
        f.addRow(self._chk("link_units", "Link Control and Design Units"))

    def _basic(self):
        f = self._page("Basic Settings")
        f.addRow("Tab Pulse Width", self._num("tab_pulse_width", 0, 5, 3, " mm", 0.01))
        r = QHBoxLayout()
        r.addWidget(self._chk("job_checklist", "Enable Job Checklist"))
        self.b_checklist = QPushButton("Edit")
        self.b_checklist.clicked.connect(self.edit_checklist)
        r.addWidget(self.b_checklist)
        f.addRow(r)
        f.addRow(self._chk("frame_continuously", "Frame Continuously"))
        f.addRow(self._chk("swap_xy", "Swap X/Y Output to Laser"))
        f.addRow(self._chk("rotary_in_project", "Save/Load Rotary Settings with Project Files"))
        f.addRow(self._chk("scan_offset_enabled", "Scanning Offset Adjust"))
        self.scan_table = QTableWidget(0, 3)
        self.scan_table.setHorizontalHeaderLabels(["Speed (mm/min)", "Line Shift (mm)", "Initial Offset (mm)"])
        self.scan_table.setMaximumHeight(120)
        f.addRow(self.scan_table)
        r = QHBoxLayout()
        for text, fn in (("Add", self._scan_add), ("Delete", self._scan_del), ("Import", self._scan_import),
                         ("Export", self._scan_export)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fn: f())
            r.addWidget(b)
        f.addRow(r)
        f.addRow(self._chk("auto_home", "Auto-Home on Startup"))
        r = QHBoxLayout()
        r.addWidget(self._chk("fast_whitespace", "Fast Whitespace Scan"))
        r.addWidget(self._num("fast_whitespace_speed", 100, 100000, 0, " mm/min", 500))
        f.addRow(r)
        f.addRow(self._chk("jog_with_j", "Enable $J Jogging"))
        f.addRow(self._chk("dtr", "Enable DTR signal"))
        f.addRow(self._chk("fire_button", "Enable Laser Fire Button"))
        r = QHBoxLayout()
        r.addWidget(self._chk("laser_on_framing", "Laser On When Framing"))
        r.addWidget(self._num("framing_power", 0, 5, 2, " %", 0.1))
        f.addRow(r)
        f.addRow(self._chk("out_of_bounds_warning", "Enable 'Out of Bounds' Warning"))
        f.addRow(self._chk("gcode_clustering", "Enable G-code Clustering"))
        r = QHBoxLayout()
        r.addWidget(self._chk("return_to_finish", "Return to Finish Position"))
        r.addWidget(QLabel("X")); r.addWidget(self._num("finish_x", 0, 5000, 1, " mm"))
        r.addWidget(QLabel("Y")); r.addWidget(self._num("finish_y", 0, 5000, 1, " mm"))
        f.addRow(r)
        f.addRow(self._chk("query_position", "Query regularly for laser position"))
        air = QComboBox(); air.addItems(AIR_COMMANDS)
        self.w["air_command"] = air
        f.addRow("Air Assist", air)
        f.addRow("S-value Max", self._num("s_max", 1, 100000, 0))
        mp = QComboBox()
        mp.addItem("Inline (M3 I, Leistung an G1) - ungeprüft", "inline")
        mp.addItem("M3 S / M5 je Strecke - ungeprüft", "m3")
        mp.setToolTip("Nur für Marlin. Beide Formen sind nur am Simulator geprüft, nicht an einem echten Marlin.")
        self.w["marlin_power"] = mp
        f.addRow("Marlin-Leistung", mp)
        baud = QComboBox(); baud.setEditable(True)
        baud.addItems(["9600", "19200", "38400", "57600", "115200", "230400", "250000", "500000", "921600"])
        self.w["baud"] = baud
        f.addRow("Baud Rate", baud)
        tm = QComboBox(); tm.addItem("Buffered", "buffered"); tm.addItem("Synchronous", "synchronous")
        self.w["transfer_mode"] = tm
        f.addRow("Transfer mode", tm)
        r = QHBoxLayout()
        r.addWidget(self._chk("override_buffer", "Override Buffer Size"))
        r.addWidget(QLabel("Target Buffer")); r.addWidget(self._int("buffer_size", 16, 1024))
        f.addRow(r)

    def _gcode(self):
        p = QWidget()
        v = QVBoxLayout(p)
        v.addWidget(QLabel("Start G-code"))
        self.start_code = QPlainTextEdit()
        v.addWidget(self.start_code)
        v.addWidget(QLabel("End G-code"))
        self.end_code = QPlainTextEdit()
        v.addWidget(self.end_code)
        hint = QLabel("Start G-code steht am Anfang jeder Ausgabe, End G-code am Ende. "
                      "Z wird bei diesem Gerät nur relativ gefahren.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        for key, text in (("g0_overscan", "Use G0 Moves for Overscan"),
                          ("emit_s_every_g1", "Emit S Value With Every G1 Command"),
                          ("fetch_settings_on_connect", "Fetch Settings on Connect"),
                          ("check_offsets_on_connect", "Check for workpiece offsets on Connect")):
            v.addWidget(self._chk(key, text))
        self._scroll_tab(p, "G-code")

    def _additional(self):
        f = self._page("Additional Settings")
        f.addRow("Maximum Speed X", self._num("max_speed_x", 1, 200000, 1, " mm/min"))
        f.addRow("Maximum Speed Y", self._num("max_speed_y", 1, 200000, 1, " mm/min"))
        f.addRow("Cut Acceleration X", self._num("cut_accel_x", 1, 100000, 0, " mm/s²"))
        f.addRow("Cut Acceleration Y", self._num("cut_accel_y", 1, 100000, 0, " mm/s²"))
        f.addRow("Engrave Acceleration X", self._num("engrave_accel_x", 1, 100000, 0, " mm/s²"))
        f.addRow("Engrave Acceleration Y", self._num("engrave_accel_y", 1, 100000, 0, " mm/s²"))
        f.addRow("Rapid Speed", self._num("rapid_speed", 1, 200000, 1, " mm/min"))
        f.addRow("Corner Accuracy", self._num("corner_accuracy", 0.001, 1, 3, " mm", 0.001))
        f.addRow("Minimum Corner Speed", self._num("min_corner_speed", 0, 10000, 1, " mm/min"))
        f.addRow("Cut Speed Scale", self._num("cut_speed_scale", 1, 1000, 0, " %"))
        f.addRow("Global Speed Scale", self._num("global_speed_scale", 1, 1000, 0, " %"))
        self.b_read = QPushButton("Read From Controller")
        self.b_read.setToolTip("Füllt die Werte aus $110, $111, $120, $121 und $11 (nur für die Zeitschätzung)")
        self.b_read.clicked.connect(self.read_from_controller)
        f.addRow(self.b_read)

    def _extensions(self):
        f = self._page(_txt("devset.tab.extensions"))
        f.addRow(self._chk("api_port_enabled", "Enable Permanent API Access Port"))
        f.addRow("Fixed Port Number", self._int("api_port", 1024, 65535))
        pl = self._chk("pi_pause_on_loss", "AxolBeam-Pi: bei Verbindungsverlust pausieren nach 10 s")
        pl.setToolTip("Ohne Haken läuft ein Auftrag am Pi weiter, wenn das WLAN wegbricht. Mit Haken setzt der Pi "
                      "nach 10 s ohne Lebenszeichen vom PC Feed Hold; weiter nur nach Wiederverbindung mit Weiter. "
                      "Bei M4 ist der Laser im Hold aus; ein langes Hold kann eine sichtbare Stelle hinterlassen.")
        f.addRow(pl)

    # ---- scanning offset table
    def _scan_add(self):
        r = self.scan_table.rowCount()
        self.scan_table.insertRow(r)
        for c, val in enumerate(("1000", "0", "0")):
            self.scan_table.setItem(r, c, QTableWidgetItem(val))

    def _scan_del(self):
        r = self.scan_table.currentRow()
        if r >= 0:
            self.scan_table.removeRow(r)

    def _scan_rows(self):
        out = []
        for r in range(self.scan_table.rowCount()):
            try:
                out.append([float(self.scan_table.item(r, c).text().replace(",", ".")) for c in range(3)])
            except (AttributeError, ValueError):
                pass
        return out

    def _set_scan_rows(self, rows):
        self.scan_table.setRowCount(0)
        for row in rows:
            r = self.scan_table.rowCount()
            self.scan_table.insertRow(r)
            for c in range(3):
                self.scan_table.setItem(r, c, QTableWidgetItem(f"{float(row[c]):g}" if c < len(row) else "0"))

    def _scan_import(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import Scanning Offsets", "", "JSON (*.json)")
        if p:
            with open(p, encoding="utf-8") as f:
                self._set_scan_rows(json.load(f))

    def _scan_export(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export Scanning Offsets", "scan_offsets.json", "JSON (*.json)")
        if p:
            from ..core.fileio import write_text
            write_text(p, json.dumps(self._scan_rows(), indent=1))

    def edit_checklist(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Job Checklist")
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel("Ein Punkt je Zeile; vor jedem Start abzuhaken."))
        ed = QPlainTextEdit("\n".join(self.dev.job_checklist_items))
        v.addWidget(ed)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec():
            self.dev.job_checklist_items = [l.strip() for l in ed.toPlainText().splitlines() if l.strip()]

    def read_from_controller(self):
        if not self.read_controller:
            QMessageBox.information(self, "Read From Controller", "Nicht verbunden.")
            return
        try:
            values = {int(k): float(v) for k, v in self.read_controller().items()
                      if str(v).replace(".", "", 1).lstrip("-").isdigit()}
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Read From Controller", str(e))
            return
        tmp = DeviceProfile()
        self._store(tmp)
        done = tmp.from_controller(values)
        self.load(tmp, keep_name=True)
        QMessageBox.information(self, "Read From Controller", f"{len(done)} Werte übernommen.")

    def _units_changed(self, *_):
        """Nothing to do while the dialog is open: the design unit follows the Control Units when it is confirmed
        (Link Control and Design Units, see _link_design_units)."""


    # ---- load / store
    def load(self, d: DeviceProfile, keep_name: bool = False):
        if not keep_name:
            self.name.setText(d.name)
        for key, w in self.w.items():
            val = getattr(d, key)
            if isinstance(w, QCheckBox):
                w.setChecked(bool(val))
            elif isinstance(w, QDoubleSpinBox):
                w.setValue(float(val))
            elif isinstance(w, QSpinBox):
                w.setValue(int(val))
            elif isinstance(w, QComboBox):
                i = w.findData(val)
                if i < 0:
                    i = w.findText(str(val))
                if i >= 0:
                    w.setCurrentIndex(i)
                elif w.isEditable():
                    w.setEditText(str(val))
        self.origin_btns.get(d.origin, self.origin_btns["bl"]).setChecked(True)
        self.cb_metric.setCurrentIndex(0 if d.metric else 1)
        self.start_code.setPlainText(d.start_gcode)
        self.end_code.setPlainText(d.end_gcode)
        self._set_scan_rows(d.scan_offsets)

    def _store(self, d: DeviceProfile):
        d.name = self.name.text().strip() or d.name
        types = {f.name: f.type for f in fields(DeviceProfile)}
        for key, w in self.w.items():
            if isinstance(w, QCheckBox):
                val = w.isChecked()
            elif isinstance(w, QDoubleSpinBox):
                val = w.value()
            elif isinstance(w, QSpinBox):
                val = w.value()
            else:
                val = w.currentData() if w.currentData() is not None else w.currentText()
                if types.get(key) in (int, "int"):
                    try:
                        val = int(val)
                    except ValueError:
                        val = getattr(d, key)
            setattr(d, key, val)
        d.origin = next(k for k, rb in self.origin_btns.items() if rb.isChecked())
        d.metric = self.cb_metric.currentIndex() == 0
        d.start_gcode = self.start_code.toPlainText()
        d.end_gcode = self.end_code.toPlainText()
        d.scan_offsets = self._scan_rows()

    def apply(self):
        self._store(self.dev)
