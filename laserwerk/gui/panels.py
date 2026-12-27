"""Docked panels: Cuts / Layers, Laser, Move, Console, colour palette."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFormLayout, QGridLayout,
                               QStyledItemDelegate,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
                               QWidget)

from ..core.document import MODE_LABELS, MODES, PALETTE, TOOL_LAYERS, Document
from ..grbl import codes
from ..grbl.driver import GrblDriver, GrblError
from ..grbl.off_watch import BEAM_DOUBT
from ..grbl.protocol import Kind
from .hand_note import HandNote
from .fresh_button import unless_stopped
from .number_field import ExactSpin, at_once
from .theme import icon, swatch


# ------------------------------------------------------------- palette bar

import re as _re_console
_GERMANISH = _re_console.compile(r"\b(und|oder|der|die|das|nicht|mit|ist|wird|kein|keine|Verbinde|Verbindung|"
                                 r"Steuerung|Erst|Auftrag|Ebene|fehlgeschlagen|gekoppelt)\b")

class PaletteBar(QWidget):
    layerPicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(0)
        self.grid = QGridLayout()             # one row; the glass look folds it into two rows when room is short
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(1)
        outer.addLayout(self.grid)
        outer.addStretch(1)
        self.rows = 1

        class _Row:                            # the buttons are added in order: column = how many there are
            def addWidget(_s, w):
                self.grid.addWidget(w, 0, self.grid.count())

            def addStretch(_s, _n):
                pass
        lay = _Row()
        self.buttons: list[tuple] = []        # (button, colour, label)
        self.labels = True
        for i, c in enumerate(PALETTE):
            b = QToolButton()
            b.setIcon(swatch(c, f"{i:02d}", (26, 18)))
            b.setIconSize(b.icon().availableSizes()[0])
            b.setToolTip(f"Ebene C{i:02d}: Auswahl auf diese Ebene legen")
            b.clicked.connect(lambda _=False, i=i: self.layerPicked.emit(i))
            lay.addWidget(b)
            self.buttons.append((b, c, f"{i:02d}"))
        for i, (name, c) in TOOL_LAYERS.items():
            b = QToolButton()
            b.setIcon(swatch(c, name, (26, 18)))
            b.setIconSize(b.icon().availableSizes()[0])
            b.setToolTip(f"Werkzeugebene {name}: wird nie gelasert (Hilfslinien, Notizen)")
            b.clicked.connect(lambda _=False, i=i: self.layerPicked.emit(i))
            lay.addWidget(b)
            self.buttons.append((b, c, name))
        lay.addStretch(1)

    def set_rows(self, rows: int):
        """One row of colours or two rows of sixteen (00 to 15 above 16 to T2)."""
        rows = 2 if rows == 2 else 1
        if rows == self.rows:
            return False
        self.rows = rows
        per = (len(self.buttons) + 1) // 2 if rows == 2 else len(self.buttons)
        for b, _c, _l in self.buttons:
            self.grid.removeWidget(b)
        for i, (b, _c, _l) in enumerate(self.buttons):
            self.grid.addWidget(b, i // per, i % per)
        self.grid.invalidate()
        self.updateGeometry()
        return True

    def set_labels(self, on: bool):
        """Settings > Show Palette Button Labels: numbers on the colour buttons or plain colours."""
        on = bool(on)
        if on == self.labels:
            return
        self.labels = on
        for b, c, label in self.buttons:
            b.setIcon(swatch(c, label if on else "", (26, 18)))


# -------------------------------------------------------------- layers
class _LayerTable(QTableWidget):
    """Table whose rows can be dragged into a new order."""
    rowMoved = Signal(int, int)

    def __init__(self, rows, cols):
        super().__init__(rows, cols)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDropIndicatorShown(True)
        self.setDragDropOverwriteMode(False)

    def dropEvent(self, ev):
        src = self.currentRow()
        idx = self.indexAt(ev.position().toPoint())
        dst = idx.row() if idx.isValid() else self.rowCount() - 1
        ev.ignore()          # never let Qt move the cells; the panel rebuilds the table
        if src >= 0 and dst != src:
            self.rowMoved.emit(src, dst)


class _SwitchDelegate(QStyledItemDelegate):
    """Output / Show / Air cells drawn as small switches (the cell text stays ✔ / –)."""

    def paint(self, painter, option, index):
        from .theme import paint_switch
        from PySide6.QtCore import QRectF
        from PySide6.QtWidgets import QStyle
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        text = index.data() or ""
        if text not in ("✔", "–"):
            return super().paint(painter, option, index)
        r = option.rect
        w, h = 24, 13
        rect = QRectF(r.x() + (r.width() - w) / 2, r.y() + (r.height() - h) / 2, w, h)
        off = "#c0392b" if index.column() == 4 else None
        paint_switch(painter, rect, text == "✔", True, off)


class LayersPanel(QWidget):
    changed = Signal()
    deleteRequested = Signal(int)          # layer index: remove the layer with its shapes
    selectShapesRequested = Signal(int)
    flashRequested = Signal(int)

    COLS = ["#", "Layer", "Mode", "Spd/Pwr", "Output", "Show", "Air"]

    def __init__(self, doc: Document, parent=None):
        super().__init__(parent)
        self.doc = doc
        self._updating = False
        self.before_change = None      # host callback (label, merge key): undo step before an edit
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        self.table = _LayerTable(0, len(self.COLS))
        self.table.rowMoved.connect(self.move_row)
        self.clip = None
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setMinimumSectionSize(28)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setItemDelegate(_SwitchDelegate(self.table))
        self.table.setMinimumHeight(70)
        self.table.itemSelectionChanged.connect(self._load_selected)
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.cellDoubleClicked.connect(lambda *_: self.edit_current())
        self.table.setToolTip("Doppelklick: Cut Settings Editor (Kerf, Brücken, Overcut ...)\n"
                              "Shift+Klick: alle Formen der Ebene wählen; Ziehen: Reihenfolge")
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        hh0 = self.table.horizontalHeader()
        hh0.setContextMenuPolicy(Qt.CustomContextMenu)
        hh0.customContextMenuRequested.connect(self._header_menu)
        row = QHBoxLayout()
        row.setSpacing(3)
        row.addWidget(self.table, 1)
        btns = QVBoxLayout()
        btns.setSpacing(3)
        from PySide6.QtCore import QSize
        from .theme import set_icon
        self.layer_buttons = []
        for name, tip, fn in (("arrow-up", "Ebene nach oben (früher ausgeben)", lambda: self.move_current(-1)),
                              ("arrow-down", "Ebene nach unten (später ausgeben)", lambda: self.move_current(1)),
                              (None, None, None),
                              ("trash", "Ebene samt Formen löschen (Shift: ohne Rückfrage)", self.delete_current),
                              (None, None, None),
                              ("copy", "Werte der Ebene kopieren", self.copy_values),
                              ("paste", "Kopierte Werte auf diese Ebene übertragen", self.paste_values)):
            if name is None:
                btns.addSpacing(12)
                continue
            b = QToolButton()
            set_icon(b, name)
            b.setIconSize(QSize(18, 18))
            b.setFixedSize(30, 28)
            b.setToolTip(tip)
            b.setStyleSheet("QToolButton { border: 1px solid palette(mid); }")
            b.clicked.connect(lambda _=False, f=fn: f())
            btns.addWidget(b)
            self.layer_buttons.append(b)
        btns.addStretch(1)
        row.addLayout(btns)
        v.addLayout(row, 1)

        # quick settings below the table, as in the familiar layout (Layer Color, Speed, Pass Count,
        # Power Max, Interval); everything else in the Cut Settings Editor (double click)
        box = QGroupBox("")
        box.setFlat(True)
        self.settings_box = box
        f = QGridLayout(box)
        f.setContentsMargins(2, 4, 2, 2)
        f.setHorizontalSpacing(6)
        f.setVerticalSpacing(3)
        self.name = QLineEdit()
        from ..core.material import ACTION_LABELS, ACTIONS
        self.mode = QComboBox()
        for a in ACTIONS:
            self.mode.addItem(ACTION_LABELS[a], a)
        self.mode.setToolTip("Was die Ebene tut. Daraus folgen Fokus/Z und Linie oder Fläche:\n"
                             "Schneiden: Fokus ins Material, je Durchgang tiefer\n"
                             "Linie / Fläche: Fokus auf der Oberfläche")
        from .theme import ToggleSwitch
        self.auto_values = ToggleSwitch("Werte aus Plattenstärke")
        self.auto_values.setToolTip("Speed, Power und Durchgänge aus der Schneidtabelle für die eingetragene Stärke "
                                    "(standardmäßig aus: du gibst die Werte selbst ein)")
        from .cut_settings import SpeedBox
        self.speed = SpeedBox(); self.speed.setRange(1, 20000)       # shows the Control Units of the device
        self.speed.setToolTip("Tempo des Kopfes in der Einheit der Geräteeinstellungen (Control Units; intern mm/min, "
                              "60 mm/min = 1 mm/s). Die Obergrenze ist die Höchstgeschwindigkeit des Geräts ($110/$111).")
        self.power = ExactSpin(); self.power.setRange(0, 100); self.power.setDecimals(2)
        self.minpower = ExactSpin(); self.minpower.setRange(0, 100); self.minpower.setDecimals(2)
        self.passes = QSpinBox(); self.passes.setRange(1, 99)
        self.interval = ExactSpin(); self.interval.setRange(0.01, 5); self.interval.setDecimals(3, fine=True)
        self.overscan = ExactSpin(); self.overscan.setRange(0, 100); self.overscan.setSuffix(" %")
        self.bidir = QCheckBox("Bi-directional fill")
        self.output = QCheckBox("Output")
        for w in (self.speed, self.power, self.minpower, self.passes, self.interval):
            w.setAlignment(Qt.AlignRight)
            w.setMinimumWidth(80)
        self.color = QComboBox()
        self.color.setToolTip("Farbe der Ebene: die Formen wandern mit ihren Einstellungen auf diese Farbe")
        from ..core.document import PALETTE
        from PySide6.QtGui import QIcon, QPixmap
        for i, col in enumerate(PALETTE):
            pm = QPixmap(14, 14)
            pm.fill(QColor(col))
            self.color.addItem(QIcon(pm), f"{i:02d}", i)
        self.color.activated.connect(self._recolor)

        def lab(text):
            l = QLabel(text)
            l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            return l
        for r, (l1, w1, l2, w2) in enumerate((("Layer Color", self.color, "Speed", self.speed),
                                              ("Mode", self.mode, "Power Max (%)", self.power),
                                              ("Pass Count", self.passes, "Power Min (%)", self.minpower),
                                              ("Interval (mm)", self.interval, "", self.auto_values))):
            f.addWidget(lab(l1), r, 0)
            f.addWidget(w1, r, 1)
            if l2:
                f.addWidget(lab(l2), r, 2)
                f.addWidget(w2, r, 3)
            else:
                f.addWidget(w2, r, 2, 1, 2)
        f.setColumnStretch(1, 1)
        f.setColumnStretch(3, 1)
        # name, overscan, bi-directional and output live in the Cut Settings Editor and the table;
        # the fields stay (hidden) so the quick panel keeps loading and storing them
        for w in (self.name, self.overscan, self.bidir, self.output):
            w.setParent(box)
            w.hide()
        for w in (self.speed, self.power, self.minpower, self.interval, self.overscan):
            w.valueChanged.connect(self._store)
        self.passes.valueChanged.connect(self._store)
        self.mode.currentIndexChanged.connect(self._store)
        self.name.editingFinished.connect(self._store)
        self.bidir.toggled.connect(self._store)
        self.auto_values.toggled.connect(self._store)
        self.output.toggled.connect(self._store)
        v.addWidget(box)
        self.refresh()

    def speed_unit(self) -> str:
        """Control Units of the active device (mm/min when no device is known)."""
        dev = getattr(self.window(), "device", None)
        return getattr(dev, "speed_units", "mm/min") if dev is not None else "mm/min"

    def speed_text(self, mm_per_min: float) -> str:
        """A speed (mm/min inside) as the Control Units show it, with the unit."""
        from ..core.units import norm_unit, speed_decimals, speed_to_display
        u = norm_unit(self.speed_unit())
        v = round(speed_to_display(mm_per_min, u), speed_decimals(u) + 1)
        return f"{v:g} {u}"

    def sync_speed_unit(self):
        """Follow a change of the Control Units: field suffix and the speed column of the table."""
        u = self.speed_unit()
        if self.speed.unit() != u:
            self.speed.set_unit(u)
            self.refresh()

    def set_speed_limit(self, mm_per_min: float):
        """Highest speed of the Speed field (mm/min): the top speed of the device, the same for every mode."""
        top = max([float(mm_per_min), 1.0] + [float(l.speed) for l in self.doc.layers.values()])
        if abs(self.speed.maximum() - top) > 1e-6:      # a stored value above the limit is never cut off silently
            self.speed.setMaximum(top)

    def current_index(self) -> int | None:
        r = self.table.currentRow()
        if r < 0:
            return None
        it = self.table.item(r, 0)
        return it.data(Qt.UserRole) if it else None

    def refresh(self):
        self._updating = True
        sel = self.current_index()
        layers = self.doc.used_layers()
        self.table.setRowCount(len(layers))
        for r, l in enumerate(layers):
            it = QTableWidgetItem(l.label if l.is_tool else f"{l.index:02d}")
            it.setData(Qt.UserRole, l.index)
            it.setBackground(QColor(l.color))
            it.setForeground(QColor("#000" if QColor(l.color).lightness() > 140 else "#fff"))
            it.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(r, 0, it)
            self.table.setItem(r, 1, QTableWidgetItem(l.name or l.label))
            self.table.setItem(r, 2, QTableWidgetItem(self._mode_text(l)))
            e = self._effective(l)
            self.table.setItem(r, 3, QTableWidgetItem("–" if l.is_tool else f"{self.speed_text(e.speed)} · {e.max_power:g} %"))
            extras = []
            if l.mode == "line" and l.kerf:
                extras.append(f"Kerf {l.kerf:g}")
            if l.mode == "line" and l.tabs:
                extras.append("Tabs")
            if extras:
                self.table.item(r, 1).setToolTip(", ".join(extras))
                self.table.item(r, 1).setText((l.name or l.label) + "  [" + ", ".join(extras) + "]")
            for c, val in ((4, l.output and not l.is_tool), (5, l.show), (6, l.air)):
                cell = QTableWidgetItem("✔" if val else "–")
                cell.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, cell)
            if l.index == sel:
                self.table.selectRow(r)
        if self.table.currentRow() < 0 and layers:
            self.table.selectRow(0)
        self._updating = False
        self.settings_box.setEnabled(bool(layers))
        if not layers:
            self._show_template()
        self._load_selected()

    template_index = 0      # colour of the next new layer (set by the main window: current palette colour)

    def _show_template(self):
        """No layer yet: show what a new layer of the current colour starts with (its
        remembered default or the built-in values), not the bare limits of the fields."""
        from ..core.document import Document, Layer
        idx = int(getattr(self, "template_index", 0) or 0)
        l = Layer(idx)
        for k, v in Document.layer_defaults.get(idx, {}).items():
            if k in Layer.__dataclass_fields__ and k != "index":
                setattr(l, k, v)
        self._updating = True
        self.name.setText(l.name)
        self.color.setCurrentIndex(max(0, self.color.findData(idx)))
        self.mode.setCurrentIndex(max(0, self.mode.findData(l.action)))
        self.auto_values.setChecked(l.auto_values)
        e = self._effective(l)
        self.speed.setValue(e.speed)
        self.power.setValue(e.max_power)
        self.minpower.setValue(l.min_power)
        self.passes.setValue(e.passes)
        self.interval.setValue(l.interval)
        self.overscan.setValue(l.overscan)
        self.bidir.setChecked(l.bidirectional)
        self.output.setChecked(l.output)
        self._enable(l)
        self._updating = False

    recolorRequested = None   # callback(old_index, new_index), set by the main window

    def select_index(self, idx: int):
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is not None and it.data(Qt.UserRole) == idx:
                self.table.selectRow(r)
                return True
        return False

    def _recolor(self, *_):
        idx = self.current_index()
        new = self.color.currentData()
        if idx is None or new is None or new == idx:
            return
        if self.recolorRequested:
            self.recolorRequested(idx, new)

    rules = None   # material values, set by the main window
    remember = None  # callback(layer): remember settings for this colour
    remember_all = None  # callback(layer): these settings for every colour

    def _mode_text(self, l) -> str:
        from ..core.material import ACTION_LABELS
        if l.sublayers:
            return "Multi"
        return ACTION_LABELS.get(l.action, MODE_LABELS[l.mode])

    def _effective(self, l):
        if self.rules is None:
            return l
        from ..core.material import resolve
        return resolve(l, self.doc.thickness, self.rules)[0]

    def edit_current(self):
        idx = self.current_index()
        if idx is None:
            return
        from .cut_settings import CutSettingsDialog
        dlg = CutSettingsDialog(self.doc.layer(idx), self, self.rules, self.doc.thickness,
                                remember=self.remember, remember_all=self.remember_all)
        if dlg.exec():
            if self.before_change:
                self.before_change("Cut Settings", None)
            dlg.apply()
            if self.remember:
                self.remember(self.doc.layer(idx))
            self.refresh()
            self.changed.emit()

    def _cell_clicked(self, row, col):
        idx = self.table.item(row, 0).data(Qt.UserRole)
        l = self.doc.layer(idx)
        from PySide6.QtWidgets import QApplication
        if QApplication.keyboardModifiers() & Qt.ShiftModifier:
            self.selectShapesRequested.emit(idx)
            return
        if col in (4, 5, 6) and self.before_change:
            self.before_change({4: "Output", 5: "Show", 6: "Air"}[col], None)
        if col == 4 and not l.is_tool:
            l.output = not l.output
        elif col == 5:
            l.show = not l.show
        elif col == 6:
            l.air = not l.air
        else:
            return
        self.refresh()
        self.changed.emit()

    # ------------------------------------------------ order, copy, delete
    def ordered(self):
        return self.doc.used_layers()

    def move_row(self, src, dst):
        layers = self.ordered()
        if not (0 <= src < len(layers) and 0 <= dst < len(layers)):
            return
        if self.before_change:
            self.before_change("Layer Order", None)
        l = layers.pop(src)
        layers.insert(dst, l)
        for i, x in enumerate(layers):       # table order = output order (priority, as in .lbrn2)
            x.priority = i
        self.refresh()
        self.table.selectRow(dst)
        self.changed.emit()

    def move_current(self, step):
        r = self.table.currentRow()
        if r >= 0:
            self.move_row(r, max(0, min(self.table.rowCount() - 1, r + step)))

    def copy_values(self):
        idx = self.current_index()
        if idx is None:
            return
        from dataclasses import asdict
        d = asdict(self.doc.layer(idx))
        for k in ("index", "priority", "show", "name"):
            d.pop(k, None)
        self.clip = d

    def paste_values(self):
        idx = self.current_index()
        if idx is None or not self.clip:
            return
        if self.before_change:
            self.before_change("Paste Layer Settings", None)
        l = self.doc.layer(idx)
        for k, v in self.clip.items():
            setattr(l, k, v)
        self.refresh()
        self.changed.emit()

    def delete_current(self):
        idx = self.current_index()
        if idx is None:
            return
        from PySide6.QtWidgets import QApplication, QMessageBox
        import os
        n = sum(1 for s in self.doc.shapes if s.layer == idx)
        if not (QApplication.keyboardModifiers() & Qt.ShiftModifier) and not os.environ.get("LASERWERK_NO_PROMPTS"):
            if QMessageBox.question(self, "Ebene löschen",
                                    f"Ebene {self.doc.layer(idx).label} mit {n} Formen löschen?") != QMessageBox.Yes:
                return
        self.deleteRequested.emit(idx)

    def _header_menu(self, pos):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        for text, fn in self.header_actions():
            m.addAction(text, fn)
        m.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def header_actions(self):
        def all_(attr, val):
            def f():
                if self.before_change:
                    self.before_change(attr, None)
                for l in self.ordered():
                    if attr == "invert":
                        if not l.is_tool:
                            l.output = not l.output
                    else:
                        setattr(l, attr, val)
                self.refresh()
                self.changed.emit()
            return f

        def cuts_last():
            layers = self.ordered()
            order = [l for l in layers if l.action != "cut"] + [l for l in layers if l.action == "cut"]
            if self.before_change:
                self.before_change("Sort Cuts Last", None)
            for i, l in enumerate(order):
                l.priority = i
            self.refresh()
            self.changed.emit()
        return [("Enable all layers", all_("output", True)), ("Disable all layers", all_("output", False)),
                ("Show all", all_("show", True)), ("Hide all", all_("show", False)),
                ("Invert output", all_("invert", None)), ("Air on for all", all_("air", True)),
                ("Air off for all", all_("air", False)), ("Sort Cuts Last", cuts_last)]

    def _row_menu(self, pos):
        from PySide6.QtWidgets import QMenu
        r = self.table.rowAt(pos.y())
        if r < 0:
            return
        idx = self.table.item(r, 0).data(Qt.UserRole)
        m = QMenu(self)
        for text, fn in self.row_actions(idx):
            m.addAction(text, fn)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def row_actions(self, idx):
        def only(attr):
            def f():
                if self.before_change:
                    self.before_change(attr, None)
                for l in self.ordered():
                    setattr(l, attr, l.index == idx)
                self.refresh()
                self.changed.emit()
            return f
        return [("Output only this layer", only("output")), ("Show only this layer", only("show")),
                ("Select all shapes in layer", lambda: self.selectShapesRequested.emit(idx)),
                ("Flash shapes in layer", lambda: self.flashRequested.emit(idx))]

    def _load_selected(self):
        if self._updating:
            return
        idx = self.current_index()
        if idx is None:
            return
        l = self.doc.layer(idx)
        self._updating = True
        self.name.setText(l.name)
        self.color.setEnabled(not l.is_tool)
        self.color.setCurrentIndex(max(0, self.color.findData(l.index)))
        self.mode.setCurrentIndex(max(0, self.mode.findData(l.action)))
        self.auto_values.setChecked(l.auto_values)
        e = self._effective(l)
        self.speed.setValue(e.speed)
        self.power.setValue(e.max_power)
        self.minpower.setValue(l.min_power)
        self.passes.setValue(e.passes)
        self._enable(l)
        self.interval.setValue(l.interval)
        self.overscan.setValue(l.overscan)
        self.bidir.setChecked(l.bidirectional)
        self.output.setChecked(l.output)
        self._updating = False

    def _store(self, *_):
        if self._updating:
            return
        idx = self.current_index()
        if idx is None:
            return
        if self.before_change:     # quick fields: one step per layer while typing
            self.before_change(f"Ebene C{idx:02d}", f"layer{idx}")
        l = self.doc.layer(idx)
        l.name = self.name.text()
        new_action = self.mode.currentData()
        from ..core.document import ACTION_MODE
        from ..core.material import preset_for
        if new_action != l.action:
            l.action = new_action
            l.mode = ACTION_MODE[new_action]
            p = preset_for(new_action, self.rules, self.doc.thickness) if self.rules else None
            if p:  # sensible starting values when switching, like a fresh layer of that kind
                l.speed, l.max_power, l.passes, l.interval = p.speed, p.power, p.passes, p.interval
            self._load_selected_now(l)
        else:
            l.auto_values = self.auto_values.isChecked()
            if not (l.action == "cut" and l.auto_values):
                l.speed = self.speed.value()
                l.max_power = self.power.value()
                l.passes = self.passes.value()
            else:
                self._load_selected_now(l)
        l.min_power = self.minpower.value()
        l.interval = self.interval.value()
        l.overscan = self.overscan.value()
        l.bidirectional = self.bidir.isChecked()
        l.output = self.output.isChecked()
        r = self.table.currentRow()
        self._updating = True
        self.table.item(r, 1).setText(l.name or l.label)
        self.table.item(r, 2).setText(self._mode_text(l))
        e = self._effective(l)
        self.table.item(r, 3).setText("–" if l.is_tool else f"{self.speed_text(e.speed)} · {e.max_power:g} %")
        self.table.item(r, 4).setText("✔" if (l.output and not l.is_tool) else "–")
        self._updating = False
        if self.remember:
            self.remember(l)
        self.changed.emit()

    def _enable(self, l):
        auto = l.action == "cut" and l.auto_values
        self.auto_values.setVisible(l.action == "cut")
        for w in (self.speed, self.power, self.passes):
            w.setEnabled(not auto)
        fill = l.action in ("engrave", "image", "offset_fill")
        for w in (self.interval, self.overscan, self.bidir):
            w.setEnabled(fill)

    def _load_selected_now(self, l):
        was = self._updating
        self._updating = True
        self.mode.setCurrentIndex(max(0, self.mode.findData(l.action)))
        self.auto_values.setChecked(l.auto_values)
        e = self._effective(l)
        self.speed.setValue(e.speed)
        self.power.setValue(e.max_power)
        self.passes.setValue(e.passes)
        self.interval.setValue(l.interval)
        self._enable(l)
        self._updating = was


# ------------------------------------------------------------ driver bridge
class DriverBridge(QObject):
    """Carries driver events from background threads into the GUI thread."""
    line = Signal(str, str)        # text, kind
    refused = Signal(str)      # an order the driver did not carry out, and why
    status = Signal(object)
    progress = Signal(object)
    connectedChanged = Signal(bool)
    referenced = Signal()          # surface measurement finished
    link = Signal(bool)            # Laserwerk-Pi: link up / down
    upload = Signal(int)           # Laserwerk-Pi: upload in %
    lost = Signal(str)             # direct link (USB) to the controller lost: why
    doubt = Signal(object)         # the driver that cannot say whether the beam is off (grbl/off_watch.py)
    ended = Signal(object)         # a callable run in the GUI thread: the end of a background order (_bg done=)

    def __init__(self):
        super().__init__()
        self.drv: GrblDriver | None = None
        self.spec = ""

    def attach(self, drv: GrblDriver, spec: str):
        self.drv, self.spec = drv, spec

        def on(r):
            if r.kind == Kind.STATUS:
                self.status.emit(r.status)
                return
            extra = ""
            if r.kind == Kind.ERROR:
                extra = f"  ({codes.describe_error(r.code)})"
            elif r.kind == Kind.ALARM:
                extra = f"  ({codes.describe_alarm(r.code)})"
            prefix = ""
            if r.kind in (Kind.MESSAGE, Kind.ALARM, Kind.ERROR):
                # messages, alarms and errors with their time; Laserwerk-Pi: when the Pi got them
                # (also those from a link outage), directly: when they arrived (same form both ways)
                import time as _time
                prefix = _time.strftime("[%H:%M:%S] ", _time.localtime(getattr(r, "time", None) or _time.time()))
            self.line.emit(prefix + r.raw + extra, r.kind.value)
            if BEAM_DOUBT in r.raw:
                self.doubt.emit(drv)

        drv.on(on)

    @property
    def is_real(self) -> bool:
        if getattr(self.drv, "simulated", False):        # Laserwerk-Pi with its simulator
            return False
        return self.spec not in ("", "sim")


# -------------------------------------------------------------- laser
class Section(QWidget):
    """A titled part of a panel that folds away with a click on its title; open or closed is
    remembered (QSettings key)."""

    def __init__(self, title: str, body: QWidget, key: str = "", default_open: bool = True, parent=None):
        super().__init__(parent)
        from ..core.usersettings import settings
        self.key = key
        self._settings = settings()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 2, 0, 0)
        v.setSpacing(1)
        self.head = QToolButton()
        self.head.setText(title)
        self.head.setCheckable(True)
        self.head.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        from PySide6.QtWidgets import QSizePolicy
        self.head.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.head.setStyleSheet("QToolButton { font-weight: bold; text-align: left; border: none;"
                                " border-top: 1px solid palette(mid); padding: 2px; }"
                                "QToolButton:checked { background: transparent; }")
        self.body = body
        v.addWidget(self.head)
        v.addWidget(body)
        is_open = self._settings.value(key, default_open, type=bool) if key else default_open
        self.head.toggled.connect(self.set_open)
        self.head.setChecked(is_open)
        self.set_open(is_open)

    def set_open(self, on: bool):
        self.head.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.body.setVisible(on)
        if self.key:
            self._settings.setValue(self.key, bool(on))

    def is_open(self) -> bool:
        return self.head.isChecked()


START_FROM = [("absolute", "Absolute Coords"), ("user", "User Origin"), ("current", "Current Position")]


class LaserPanel(QWidget):
    connectedChanged = Signal(bool)      # the panel shows connected / not connected (the control card follows)

    connectRequested = Signal(str)
    disconnectRequested = Signal()
    startRequested = Signal()
    frameRequested = Signal()
    frameHullRequested = Signal()
    saveGcodeRequested = Signal()
    homeRequested = Signal()
    pauseRequested = Signal()
    stopRequested = Signal()
    previewRequested = Signal()
    runGcodeRequested = Signal()
    originRequested = Signal()
    lastPositionRequested = Signal()
    optimizationRequested = Signal()
    devicesRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        # status line: Disconnected / Ready / Busy with progress and remaining time
        st = QHBoxLayout()
        self.state = QLabel("Disconnected")
        self.state.setObjectName("statePill")
        from PySide6.QtWidgets import QProgressBar
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(10)
        self.remaining = QLabel("")
        st.addWidget(self.state)
        st.addWidget(self.bar, 1)
        st.addWidget(self.remaining)
        v.addLayout(st)
        # job progress text sits in the status line (no empty row above the big buttons)
        self.progress = QLabel("")
        st.insertWidget(1, self.progress)
        from PySide6.QtCore import QSize
        from .theme import ToggleSwitch, set_icon

        def btn(text, name=None, h=30):
            b = QPushButton(text)
            if name:
                set_icon(b, name)
                b.setIconSize(QSize(18, 18) if h < 36 else QSize(22, 22))
            b.setMinimumHeight(h)
            return b
        # the three big buttons show only their symbol (tool tip names them); Start is the one
        # coloured accent, Stop is red, Pause is quiet
        self.btn_pause = btn("", "pause", 44)
        self.btn_pause.setObjectName("warn")
        self.btn_pause.setToolTip("Pause (Pause-Taste)")
        self.btn_stop = btn("", "stop", 44)
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setToolTip("Stop (Ctrl+Pause)")
        self.btn_start = btn("", "start", 44)
        self.btn_start.setObjectName("primary")
        self.btn_start.setToolTip("Start")
        set_icon(self.btn_start, "start", "#140b03")
        set_icon(self.btn_stop, "stop", "#ff5a62")
        for _b in (self.btn_pause, self.btn_stop, self.btn_start):
            _b.setIconSize(QSize(26, 26))
        self.btn_frame = btn("Frame (Rectangle)", "frame", 32)
        self.btn_frame.setToolTip("Rechteck um die Ausgabe abfahren (Shift+Klick: mit Laser)")
        self.btn_frame_hull = btn("Frame (Outline)", "frame_hull", 32)
        self.btn_frame_hull.setToolTip("Gummiband-Umriss der Ausgabe abfahren (Shift+Klick: mit Laser)")
        self.btn_save = btn("Save G-code", None, 32)
        self.btn_run = btn("Run G-code", None, 32)
        self.btn_home = btn("Home", "home", 24)
        self.btn_origin = btn("Go to Origin", None, 24)
        self.btn_last = btn("Show Last Position", "last_pos", 24)
        self.btn_preview = btn("Preview", "preview", 24)
        self.btn_preview.setToolTip("Vorschau des Auftrags (Alt+P)")
        self.btn_opt = btn("Optimization Settings", None, 24)
        self.btn_pause.setCheckable(True)
        at_once(self.btn_pause)
        at_once(self.btn_stop).pressed.connect(self.stopRequested.emit)      # a STOP counts when it goes down (every one)
        for b, sig in ((self.btn_pause, self.pauseRequested),
                       (self.btn_start, self.startRequested), (self.btn_frame, self.frameRequested),
                       (self.btn_frame_hull, self.frameHullRequested), (self.btn_save, self.saveGcodeRequested),
                       (self.btn_run, self.runGcodeRequested), (self.btn_home, self.homeRequested),
                       (self.btn_origin, self.originRequested), (self.btn_last, self.lastPositionRequested),
                       (self.btn_preview, self.previewRequested), (self.btn_opt, self.optimizationRequested)):
            b.clicked.connect(sig.emit)
        g = QGridLayout()
        g.setSpacing(3)
        # 12 columns: three big buttons, then four, then the rest in halves
        g.addWidget(self.btn_pause, 0, 0, 1, 4)
        g.addWidget(self.btn_stop, 0, 4, 1, 4)
        g.addWidget(self.btn_start, 0, 8, 1, 4)
        for i, b in enumerate((self.btn_frame, self.btn_frame_hull, self.btn_save, self.btn_run)):
            g.addWidget(b, 1, 3 * i, 1, 3)
        g.addWidget(self.btn_home, 2, 0, 1, 3)
        g.addWidget(self.btn_origin, 2, 3, 1, 3)
        # start from / job origin
        self.start_from = QComboBox()
        for key, text in START_FROM:
            self.start_from.addItem(text, key)
        sf = QLabel("Start From:")
        sf.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        g.addWidget(sf, 2, 6, 1, 2)
        g.addWidget(self.start_from, 2, 8, 1, 4)
        from PySide6.QtWidgets import QFrame
        og = QFrame()
        og.setFrameShape(QFrame.StyledPanel)
        og.setFixedWidth(120)
        ogl = QGridLayout(og)
        ogl.setContentsMargins(4, 1, 4, 1)
        ogl.setSpacing(0)
        from PySide6.QtWidgets import QButtonGroup, QRadioButton
        self.origin_group = QButtonGroup(self)
        self.origin_btns = {}
        for r in range(3):
            for c in range(3):
                rb = QRadioButton()
                fx, fy = c / 2.0, (2 - r) / 2.0       # top row = top of the job
                self.origin_btns[(fx, fy)] = rb
                self.origin_group.addButton(rb)
                ogl.addWidget(rb, r, c)
        self.origin_btns[(0.0, 0.0)].setChecked(True)
        jo = QLabel("Job Origin")
        jo.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        g.addWidget(self.btn_preview, 3, 0, 1, 3)
        g.addWidget(jo, 3, 6, 1, 2)
        g.addWidget(og, 3, 8, 1, 4, Qt.AlignLeft)
        self.only_selected = ToggleSwitch("Cut Selected Graphics")
        self.only_selected.off_color = "#c0392b"
        self.sel_origin = ToggleSwitch("Use Selection Origin")
        g.addWidget(self.only_selected, 4, 0, 1, 6)
        g.addWidget(self.btn_last, 4, 6, 1, 6)
        g.addWidget(self.sel_origin, 5, 0, 1, 6)
        g.addWidget(self.btn_opt, 5, 6, 1, 6)
        # devices row: Devices, port, device profile, connect
        self.btn_devices = QPushButton("Devices")
        self.btn_devices.setToolTip("Geräteeinstellungen (Rechtsklick: Ports neu lesen)")
        self.btn_devices.setContextMenuPolicy(Qt.CustomContextMenu)
        self.btn_devices.customContextMenuRequested.connect(lambda *_: self.refresh_ports())
        self.btn_devices.clicked.connect(self.devicesRequested.emit)
        self.port = QComboBox()
        self.port.setEditable(True)
        self._preselected_addr = None      # the profile address already offered once (see refresh_ports)
        self.refresh_ports()
        self.device_box = QComboBox()
        self.device_box.setToolTip("Gerät (Profil) wählen: Arbeitsfläche, Ursprung, Kameras und Makros wechseln mit")
        self.btn_conn = QPushButton("Connect")
        set_icon(self.btn_conn, "connect")
        self.btn_conn.setCheckable(True)
        self.btn_conn.clicked.connect(self._toggle_conn)
        self.profile = QLabel("")
        self.profile.setStyleSheet("color: palette(mid);")
        g.addWidget(self.btn_devices, 6, 0, 1, 2)
        g.addWidget(self.port, 6, 2, 1, 4)
        g.addWidget(self.device_box, 6, 6, 1, 4)
        g.addWidget(self.btn_conn, 6, 10, 1, 2)
        for c in range(12):
            g.setColumnStretch(c, 1)
        v.addLayout(g)
        v.addWidget(self.profile)
        # Laserwerk's own job options: a section that folds away
        self.optimize = ToggleSwitch("Optimize Cut Path")
        self.optimize.setChecked(True)
        self.cap = ExactSpin(); self.cap.setRange(1, 100); self.cap.setValue(100); self.cap.setSuffix(" %")
        self.cap.setToolTip("Sicherheitsgrenze: keine Ebene lasert stärker als dieser Wert")
        self.return_origin = ToggleSwitch("Return to origin when finished"); self.return_origin.setChecked(True)
        self.remove_overlaps = ToggleSwitch("Remove overlapping lines")
        self.remove_overlaps.setToolTip("Gemeinsame Kanten benachbarter Teile nur einmal schneiden")
        self.remove_overlaps.setChecked(True)
        opts = QWidget()
        og2 = QGridLayout(opts)
        og2.setContentsMargins(6, 0, 0, 0)
        og2.setSpacing(3)
        og2.addWidget(self.optimize, 0, 0)
        og2.addWidget(self.return_origin, 0, 1)
        og2.addWidget(self.remove_overlaps, 1, 0)
        cap_row = QHBoxLayout()
        cap_row.addWidget(QLabel("Power limit"))
        cap_row.addWidget(self.cap, 1)
        og2.addLayout(cap_row, 1, 1)
        self.options_section = Section("Job Options", opts, "laser/options_open", False)
        v.addWidget(self.options_section)
        from .material_panel import MaterialBox
        self.material = MaterialBox()
        self.material.setTitle("")
        self.material.setFlat(True)
        self.material_section = Section("Material", self.material, "laser/material_open", True)
        v.addWidget(self.material_section)
        v.addStretch(1)
        self.start_from.currentIndexChanged.connect(self._enable_origin)
        self.only_selected.toggled.connect(self._enable_origin)
        self._enable_origin()
        self.set_connected(False)
        # USB devices plugged in later show up without a restart
        self._port_names = self._current_port_names()
        self._port_timer = QTimer(self)
        self._port_timer.timeout.connect(self._poll_ports)
        self._port_timer.start(2000)
        from .panel_tips import apply_laser_tips
        apply_laser_tips(self)

    @staticmethod
    def _current_port_names():
        try:
            from PySide6.QtSerialPort import QSerialPortInfo
            return sorted(p.portName() for p in QSerialPortInfo.availablePorts())
        except Exception:
            return []

    def _poll_ports(self):
        if self.btn_conn.isChecked() or self.port.view().isVisible():
            return
        names = self._current_port_names()
        if names != self._port_names:
            self._port_names = names
            self.refresh_ports()

    def _enable_origin(self, *_):
        on = self.start_from.currentData() != "absolute"
        for rb in self.origin_btns.values():
            rb.setEnabled(on)
        self.sel_origin.setEnabled(self.only_selected.isChecked() and on)
        if not self.sel_origin.isEnabled():
            self.sel_origin.setChecked(False)

    def job_origin(self) -> tuple:
        for k, rb in self.origin_btns.items():
            if rb.isChecked():
                return k
        return (0.0, 0.0)

    def set_job_origin(self, k):
        if k in self.origin_btns:
            self.origin_btns[k].setChecked(True)

    def refresh_ports(self):
        """Fill the list again. The device's address is chosen once, when it is new (device
        changed); after that a port the user picked by hand stays chosen."""
        cur = self.port.currentText()
        cur_data = self.port.currentData()
        self.port.clear()
        dev = bool(os.environ.get("LASERWERK_DEV"))      # simulator/test entries only in developer mode
        if dev:
            self.port.addItem("Simulator", "sim")
        try:
            from PySide6.QtSerialPort import QSerialPortInfo
            for p in QSerialPortInfo.availablePorts():
                self.port.addItem(f"{p.portName()}  {p.description()}", p.portName())
        except Exception:
            pass
        if dev:
            self.port.addItem("tcp://127.0.0.1:2323", "tcp://127.0.0.1:2323")
        addr = getattr(self, "profile_address", "") or ""
        if addr and self.port.findData(addr) < 0:      # the device's own address (network, ws://, COM)
            self.port.addItem(f"{addr}  (Gerät)", addr)
        if addr and addr != self._preselected_addr:
            self.port.setCurrentIndex(self.port.findData(addr))
            self._preselected_addr = addr
        elif cur:
            i = self.port.findData(cur_data) if cur_data is not None else -1
            if i < 0:
                i = self.port.findText(cur)
            if i >= 0:
                self.port.setCurrentIndex(i)
            else:                            # a typed address stays as typed
                self.port.setEditText(cur)
        if not addr:
            self._preselected_addr = None

    def spec(self) -> str:
        d = self.port.currentData()
        if d and self.port.currentText() == self.port.itemText(self.port.currentIndex()):
            return d
        return self.port.currentText().strip()

    def _toggle_conn(self, checked):
        if checked:
            self.connectRequested.emit(self.spec())
        else:
            self.disconnectRequested.emit()


    PAUSE_LOCKED = True

    def set_connected(self, on: bool):
        self.btn_conn.setChecked(on)
        self.btn_conn.setText("Disconnect" if on else "Connect")
        self.port.setEnabled(not on)
        for b in (self.btn_pause, self.btn_stop, self.btn_start, self.btn_frame, self.btn_frame_hull,
                  self.btn_home, self.btn_origin, self.btn_last):
            b.setEnabled(on and not (b is self.btn_pause and self.PAUSE_LOCKED))
        if not on:
            self.state.setText("Disconnected")
        if getattr(self, "_conn_told", None) != bool(on):       # only real changes
            self._conn_told = bool(on)
            self.connectedChanged.emit(bool(on))
            self.bar.setValue(0)
            self.remaining.setText("")


# --------------------------------------------------------------- move
class MovePanel(QWidget):
    jogRequested = Signal(float, float, float)
    zStepTooLarge = Signal()
    goRequested = Signal(float, float)
    jogCancel = Signal()
    stopPressed = Signal()                           # the button between the arrows: a STOP, not the end of a held arrow
    continuousJog = Signal(float, float, float)      # direction, released = jogCancel
    setOriginRequested = Signal()
    clearOriginRequested = Signal()
    setFinishRequested = Signal()
    fireChanged = Signal(bool)
    overrideChanged = Signal(str, int)              # "feed" / "power", percent
    homeRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        row = QHBoxLayout()
        self.pos = QLabel("X: -   Y: -   Z: -   U: -")
        self.pos.setStyleSheet("font-size: 17px; font-weight: 600;")
        getp = QPushButton("Get Position")
        getp.setToolTip("Aktuelle Kopfposition in X/Y übernehmen")
        getp.clicked.connect(self._get_position)
        self.b_getp = getp
        row.addWidget(self.pos, 1)
        row.addWidget(getp)
        v.addLayout(row)
        row = QHBoxLayout()
        self.gx = ExactSpin(); self.gx.setRange(-2000, 2000); self.gx.setDecimals(2)
        self.gy = ExactSpin(); self.gy.setRange(-2000, 2000); self.gy.setDecimals(2)
        go = QPushButton("Go"); go.clicked.connect(lambda: self.goRequested.emit(self.gx.value(), self.gy.value()))
        self.b_go = go
        from .texts import bind
        bind(go, "move.go_xy.tip", "toolTip")
        row.addWidget(QLabel("Move to Position  X")); row.addWidget(self.gx); row.addWidget(QLabel("Y"))
        row.addWidget(self.gy); row.addWidget(go)
        v.addLayout(row)
        # saved positions
        row = QHBoxLayout()
        self.saved = QComboBox()
        self.saved.setToolTip("Saved Positions")
        go2 = QPushButton("Go")
        go2.clicked.connect(self._go_saved)
        from .texts import bind as _bind
        _bind(go2, "move.go_saved.tip", "toolTip")
        save = QPushButton("Add New")
        save.setToolTip("X/Y oben unter einem Namen speichern")
        save.clicked.connect(self._save_position)
        dele = QPushButton("Delete")
        dele.clicked.connect(self._delete_position)
        sort = QPushButton("Sort by Name")
        sort.clicked.connect(self._sort_positions)
        self.b_go_saved, self.b_add_pos, self.b_del_pos, self.b_sort_pos = go2, save, dele, sort
        row.addWidget(QLabel("Saved Positions"))
        for w in (self.saved, go2, save, dele, sort):
            row.addWidget(w, 1 if w is self.saved else 0)
        v.addLayout(row)
        # jog cross
        g = QGridLayout()
        self.jog_buttons = {}
        btns = {"up": (0, 1, 0, 1), "left": (1, 0, -1, 0), "right": (1, 2, 1, 0), "down": (2, 1, 0, -1),
                "up-left": (0, 0, -1, 1), "up-right": (0, 2, 1, 1), "down-left": (2, 0, -1, -1),
                "down-right": (2, 2, 1, -1)}
        for name, (r, c, dx, dy) in btns.items():
            b = QToolButton()
            if "-" in name and name not in ("up", "down"):
                b.setText({"up-left": "↖", "up-right": "↗", "down-left": "↙", "down-right": "↘"}[name])
            else:
                b.setIcon(icon("arrow-" + name))
            b.setIconSize(b.iconSize() * 1.6)
            b.pressed.connect(lambda dx=dx, dy=dy: self._press(dx, dy, 0))
            b.released.connect(self._release)
            b.clicked.connect(lambda _=False, dx=dx, dy=dy: self._click(dx, dy, 0))
            g.addWidget(b, r, c)
            self.jog_buttons[name] = b
        home = QToolButton(); home.setIcon(icon("home")); home.setToolTip("Home")
        unless_stopped(home, self.homeRequested.emit)
        g.addWidget(home, 1, 1)
        self.b_home_jog = home
        zu = QPushButton("Z ↑"); zd = QPushButton("Z ↓")
        self.b_zup, self.b_zdown = zu, zd
        for b, dz in ((zu, 1), (zd, -1)):
            b.pressed.connect(lambda dz=dz: self._press(0, 0, dz))
            b.released.connect(self._release)
            b.clicked.connect(lambda _=False, dz=dz: self._click(0, 0, dz))
        g.addWidget(zu, 0, 3)
        g.addWidget(zd, 2, 3)
        stop = at_once(QToolButton()); stop.setIcon(icon("stop")); stop.pressed.connect(self.stopPressed.emit)
        stop.setToolTip("Jog abbrechen")
        self.b_jog_stop = stop
        g.addWidget(stop, 1, 3)
        v.addLayout(g)
        f = QFormLayout()
        self.dist = ExactSpin(); self.dist.setRange(0.01, 1000); self.dist.setValue(50); self.dist.setSuffix(" mm")
        self.speed = ExactSpin(); self.speed.setRange(10, 20000); self.speed.setValue(6000); self.speed.setSuffix(" mm/min")
        self.zdist = ExactSpin(); self.zdist.setRange(0.01, self.Z_SHOWN_MAX); self.zdist.setValue(10); self.zdist.setSuffix(" mm")
        self.zspeed = ExactSpin(); self.zspeed.setRange(1, 5000); self.zspeed.setValue(600); self.zspeed.setSuffix(" mm/min")
        self.continuous = QCheckBox("Continuous Jog")
        self.continuous.setToolTip("Fahren, solange der Knopf gedrückt ist ($J=, Abbruch beim Loslassen)")
        self.from_zero = QCheckBox("Move From Machine Zero")
        self.from_zero.setChecked(True)
        f.addRow("Distance", self.dist)
        f.addRow("Speed", self.speed)
        f.addRow("Z-Distance", self.zdist)
        f.addRow("Z-Speed", self.zspeed)
        r = QHBoxLayout(); r.addWidget(self.continuous); r.addWidget(self.from_zero)
        f.addRow("", r)
        v.addLayout(f)
        row = QHBoxLayout()
        self.b_set_origin = QPushButton("Set Origin")
        self.b_clear_origin = QPushButton("Clear Origin")
        self.b_finish = QPushButton("Set Finish Position")
        for b, sig in ((self.b_set_origin, self.setOriginRequested), (self.b_clear_origin, self.clearOriginRequested),
                       (self.b_finish, self.setFinishRequested)):
            b.clicked.connect(sig.emit)
            row.addWidget(b)
        v.addLayout(row)
        row = QHBoxLayout()
        self.fire_power = ExactSpin(); self.fire_power.setRange(0, 100); self.fire_power.setDecimals(2)
        self.fire_power.setValue(0.5); self.fire_power.setSuffix(" %")
        self.b_fire = QPushButton("Fire")
        self.b_fire.setToolTip("Laser an, solange gedrückt (nur wenn im Gerät erlaubt; über 5 % gesperrt)")
        self.b_fire.pressed.connect(lambda: self.fireChanged.emit(True))
        self.b_fire.released.connect(lambda: self.fireChanged.emit(False))
        row.addWidget(QLabel("Power")); row.addWidget(self.fire_power); row.addWidget(self.b_fire)
        v.addLayout(row)
        self.fire_note = HandNote(self.b_fire)
        v.addWidget(self.fire_note)
        self.g_adjust = QGroupBox("Während des Auftrags")
        ga = QGridLayout(self.g_adjust)
        self.adj_speed = QSpinBox(); self.adj_speed.setRange(10, 200); self.adj_speed.setValue(100); self.adj_speed.setSuffix(" %")
        self.adj_power = QSpinBox(); self.adj_power.setRange(10, 200); self.adj_power.setValue(100); self.adj_power.setSuffix(" %")
        for w in (self.adj_speed, self.adj_power):      # goes to the running laser: never 15 on the way to 150
            w.setKeyboardTracking(False)
        r1 = QPushButton("Reset"); r2 = QPushButton("Reset")
        self.b_reset_speed, self.b_reset_power = r1, r2
        r1.clicked.connect(lambda: self.adj_speed.setValue(100))
        r2.clicked.connect(lambda: self.adj_power.setValue(100))
        ga.addWidget(QLabel("Adjust Speed"), 0, 0); ga.addWidget(self.adj_speed, 0, 1); ga.addWidget(r1, 0, 2)
        ga.addWidget(QLabel("Adjust Power"), 1, 0); ga.addWidget(self.adj_power, 1, 1); ga.addWidget(r2, 1, 2)
        self.power_waits = QLabel("")           # what is set in a pause goes out once the job runs on
        self.power_waits.setWordWrap(True)
        self.power_waits.hide()
        ga.addWidget(self.power_waits, 2, 0, 1, 3)
        self.adj_speed.valueChanged.connect(lambda v_: self.overrideChanged.emit("feed", v_))
        self.adj_power.valueChanged.connect(lambda v_: self.overrideChanged.emit("power", v_))
        v.addWidget(self.g_adjust)
        v.addStretch(1)
        self.current_xy = None
        self._held = False
        self.positions = self._load_positions()
        self._fill_positions()
        from .panel_tips import apply_move_tips
        apply_move_tips(self)

    # jog: a click moves by Distance; with Continuous Jog the head moves while pressed
    def _press(self, dx, dy, dz):
        if self.continuous.isChecked():
            self._held = True
            self.continuousJog.emit(dx, dy, dz)

    def _release(self):
        if self._held:
            self._held = False
            self.jogCancel.emit()

    Z_SHOWN_MAX = 10.0

    def _click_z_shown(self, dz):
        ""
        if self.dist.value() > self.Z_SHOWN_MAX + 1e-9:
            self.zStepTooLarge.emit()
            return
        self.jogRequested.emit(0, 0, dz * self.dist.value())

    def _click(self, dx, dy, dz):
        if self.continuous.isChecked():
            return
        self.jogRequested.emit(dx * self.dist.value(), dy * self.dist.value(), dz * self.zdist.value())

    # saved positions (e.g. the photo position for the overview camera)
    def _pos_file(self):
        import os
        from ..camera.store import config_dir
        return os.path.join(config_dir(), "positions.json")

    def _load_positions(self):
        import json
        import os
        p = self._pos_file()
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return [tuple(x) for x in json.load(f)]
        return [("Ursprung", 0.0, 0.0), ("Foto-Position", 0.0, 397.0), ("Mitte", 221.5, 198.5)]

    def _write_positions(self):
        import json
        import os
        os.makedirs(os.path.dirname(self._pos_file()), exist_ok=True)
        with open(self._pos_file(), "w", encoding="utf-8") as f:
            json.dump(self.positions, f, indent=1)

    def _fill_positions(self):
        self.saved.clear()
        for name, x, y in self.positions:
            self.saved.addItem(f"{name}  (X {x:g}  Y {y:g})")

    def _get_position(self):
        if self.current_xy:
            self.gx.setValue(self.current_xy[0])
            self.gy.setValue(self.current_xy[1])

    def _go_saved(self):
        i = self.saved.currentIndex()
        if 0 <= i < len(self.positions):
            _, x, y = self.positions[i]
            self.gx.setValue(x)
            self.gy.setValue(y)
            self.goRequested.emit(x, y)

    def _save_position(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Position speichern", "Name")
        if ok and name.strip():
            self.add_position(name.strip(), self.gx.value(), self.gy.value())

    def add_position(self, name, x, y):
        self.positions.append((name, x, y))
        self._write_positions()
        self._fill_positions()
        self.saved.setCurrentIndex(len(self.positions) - 1)

    def _sort_positions(self):
        self.positions.sort(key=lambda p: p[0].lower())
        self._write_positions()
        self._fill_positions()

    def _delete_position(self):
        i = self.saved.currentIndex()
        if 0 <= i < len(self.positions):
            del self.positions[i]
            self._write_positions()
            self._fill_positions()

    def _jog(self, dx, dy, dz):
        self.jogRequested.emit(dx * self.dist.value(), dy * self.dist.value(), dz * self.zdist.value())


# ------------------------------------------------------------- console
class ConsolePanel(QWidget):
    commandEntered = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setMaximumBlockCount(3000)
        self.out.setStyleSheet("font-family: Consolas, monospace;")
        self.inp = QLineEdit()
        self.inp.setPlaceholderText("Befehl eingeben, z. B. $$ oder G0 X10")
        self.inp.returnPressed.connect(self._enter)
        self.history: list[str] = []
        v.addWidget(self.out, 1)
        v.addWidget(self.inp)

    def _enter(self):
        t = self.inp.text().strip()
        if t:
            self.history.append(t)
            self.commandEntered.emit(t)
            self.inp.clear()

    def write(self, text: str, kind: str = ""):
        from . import i18n_de
        if i18n_de.LANGUAGE == "en" and text and (_GERMANISH.search(text) or
                                                  (kind != "sent" and any(c in text for c in "äöüßÄÖÜ„"))):
            try:                                   # messages are written in German: English mode shows English
                from .i18n_en_dialogs import en_of
                text = en_of(text)
            except Exception:  # noqa: BLE001
                pass
        color = {"error": "#ff7070", "alarm": "#ff4040", "ok": "#7f7f7f", "sent": "#8fc8ff"}.get(kind, "#dcdcdc")
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.out.appendHtml(f'<span style="color:{color}">{safe}</span>')
