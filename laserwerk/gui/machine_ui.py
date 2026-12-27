""
from __future__ import annotations

import datetime as _dt
import json
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QPen
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QMessageBox, QTableWidget,
                               QTableWidgetItem, QWidget)

from ..grbl.firmware import PROTECTED, GrblError, same_value
from .beside import asking, beside
from .code_ui import core_text
from .setup_wizard_parts import palette
from .tool_window import Picture, ToolDialog, on_change, spin, t

# number -> unit; the names stand in the catalogue as machine.v.<number>
GRBL_UNITS = {
    0: "µs", 1: "ms", 2: "mask", 3: "mask", 4: "bool", 5: "bool", 6: "bool", 10: "mask", 11: "mm", 12: "mm", 13: "bool",
    20: "bool", 21: "bool", 22: "bool", 23: "mask", 24: "mm/min", 25: "mm/min", 26: "ms", 27: "mm", 30: "S", 31: "S",
    32: "bool", 100: "step", 101: "step", 102: "step", 110: "mm/min", 111: "mm/min", 112: "mm/min", 120: "mm/s²",
    121: "mm/s²", 122: "mm/s²", 130: "mm", 131: "mm", 132: "mm"}


def backup_dir() -> str:
    base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
    return os.path.join(base, "machine_backups")


class RulerPicture(Picture):
    """The distance that was ordered above the one that was measured."""

    def __init__(self, dlg):
        super().__init__(110, dlg)
        self.dlg = dlg

    def draw(self, p, r, pal):
        want, got = self.dlg.cal_req.value(), self.dlg.cal_act.value()
        k = (r.width() - 24) / max(want, got, 0.1)
        for y, val, key, col in ((r.top() + 24, want, "machine.cal.req", pal["accent"]),
                                 (r.top() + 72, got, "machine.cal.act", pal["ok"] if abs(want - got) < 0.05 else pal["warn"])):
            x0, x1 = r.left() + 12, r.left() + 12 + val * k
            p.setPen(QPen(col, 3))
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
            for x in (x0, x1):
                p.drawLine(QPointF(x, y - 7), QPointF(x, y + 7))
            p.setPen(pal["text"])
            p.drawText(QRectF(r.left(), y - 26, r.width(), 18), Qt.AlignCenter, f"{t(key)}: {val:g} mm")


class MachineSettingsDialog(ToolDialog):
    """All $-values with name and unit. Read, Write, Save/Load file, Load from Backup, compare a file with the
    controller, Calibrate Axis."""

    WIDTH = 660

    def __init__(self, driver_fn, parent=None):
        super().__init__(parent, "machine")
        self.driver_fn = driver_fn          # returns the GrblDriver or None
        self.read_values: dict[int, str] = {}
        self._filling = False
        self.table = QTableWidget(0, 4)
        self.table.verticalHeader().hide()
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setMinimumHeight(250)
        self.table.itemChanged.connect(self._edited)
        self.body.addWidget(self.table, 1)

        files = self.more("machine.files")
        row = QWidget()
        r = QHBoxLayout(row)
        r.setContentsMargins(0, 0, 0, 0)
        self.b_save = self.button("machine.save", self.save_file, "machine.save.tip")
        self.b_load = self.button("machine.load", self.load_file, "machine.load.tip")
        self.b_backup = self.button("machine.backup", self.load_backup, "machine.backup.tip")
        self.b_compare = self.button("machine.compare", self.compare_file, "machine.compare.tip")
        for b in (self.b_save, self.b_load, self.b_backup, self.b_compare):
            r.addWidget(b)
        r.addStretch(1)
        files.body.addWidget(row)

        cal = self.more("machine.cal")
        self.cal_axis = QComboBox()
        self.cal_axis.addItems(["X", "Y", "Z"])
        self.cal_req, self.cal_act = spin(0.1, 2000, 100, 2, " mm"), spin(0.1, 2000, 100, 2, " mm")
        self.ruler = RulerPicture(self)
        cal.body.addWidget(self.ruler)
        f = self.form(cal.body)
        f.row("machine.cal.axis", self.cal_axis)
        f.row("machine.cal.req", self.cal_req, "machine.cal.req.tip")
        f.row("machine.cal.act", self.cal_act, "machine.cal.act.tip")
        self.b_cal = self.button("machine.cal.go", self.calibrate, "machine.cal.go.tip")
        cal.body.addWidget(self.b_cal, 0, Qt.AlignLeft)
        for w in (self.cal_req, self.cal_act):
            w.valueChanged.connect(self.ruler.update)

        self.footer(primary=("machine.write", self.write), close="tool.close")
        self.b_write = self.b_main
        self.b_read = self.button("machine.read", self.read, "machine.read.tip")
        self.foot.insertWidget(self.foot.count() - 1, self.b_read)
        self._names()
        on_change(self, self._names)
        self._marks()
        if driver_fn() is None:
            self.say(t("machine.connect"), "warn")          # an empty table explains itself

    # ---------------------------------------------------------------- table
    def _names(self):
        self.table.setHorizontalHeaderLabels(["$", t("machine.col.name"), t("machine.col.value"), t("machine.col.unit")])
        self._filling = True
        for r in range(self.table.rowCount()):
            k = self._key(r)
            self.table.item(r, 1).setText(self.name_of(k))
            self.table.item(r, 3).setText(self.unit_of(k))
        self._filling = False

    @staticmethod
    def name_of(k: int) -> str:
        return t(f"machine.v.{k}") if k in GRBL_UNITS else t("machine.v.unknown")

    @staticmethod
    def unit_of(k: int) -> str:
        u = GRBL_UNITS.get(k, "")
        return t("machine.unit." + u) if u in ("bool", "mask", "step") else u

    def _key(self, r: int) -> int:
        return self.table.item(r, 0).data(Qt.UserRole)

    def set_values(self, values: dict[int, str], mark: set[int] | None = None):
        """mark: rows to highlight besides those that differ from the controller. Protected values ($30, the scale of
        every power) always show what the controller holds: neither typing nor a file changes them."""
        values = {k: self.read_values.get(k, v) if k in PROTECTED else v for k, v in values.items()}
        self._filling = True
        self._extra = set(mark or ())
        self.table.setRowCount(len(values))
        for r, k in enumerate(sorted(values)):
            for c, text in enumerate((f"${k}", self.name_of(k), str(values[k]), self.unit_of(k))):
                it = QTableWidgetItem(text)
                if c != 2 or k in PROTECTED:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if k in PROTECTED:
                    it.setToolTip(t("machine.protected"))
                self.table.setItem(r, c, it)
            self.table.item(r, 0).setData(Qt.UserRole, k)
        self._filling = False
        self._marks()

    def _edited(self, *_):
        if not self._filling:
            self._marks()

    def _marks(self):
        """What differs from the controller is coloured; the main button is ready only when there is something."""
        ch = self.changed()
        extra = getattr(self, "_extra", set())
        self._filling = True
        for r in range(self.table.rowCount()):
            k = self._key(r)
            on = k in ch or k in extra
            for c in range(4):
                it = self.table.item(r, c)
                it.setForeground(QBrush(palette()["warn"]) if on else QBrush())     # the glass look paints no cell ground
                f = it.font()
                f.setBold(on)
                it.setFont(f)
        self._filling = False
        self.b_main.setEnabled(bool(ch) and self.driver_fn() is not None)

    def values(self) -> dict[int, str]:
        return {self._key(r): self.table.item(r, 2).text().strip() for r in range(self.table.rowCount())}

    def changed(self) -> dict[int, str]:
        return {k: v for k, v in self.values().items() if k not in PROTECTED and not same_value(self.read_values.get(k), v)}

    # ---------------------------------------------------------------- controller
    def _driver(self):
        d = self.driver_fn()
        if d is None:
            self.say(t("machine.connect"), "warn")
            return None
        if d.busy:
            self.say(t("machine.busy"), "warn")
            return None
        if asking(d):                       # a second click while the laser still answers the first
            self.say(t("beside.running"), "warn")
            return None
        return d

    def read(self):
        d = self._driver()
        if d is None:
            return False
        try:
            self.read_values = {int(k): str(v) for k, v in beside(d, d.settings).items()}
        except GrblError as e:
            self.say(core_text(str(e)), "bad")
            return False
        self.set_values(self.read_values)
        self.say(t("machine.read.done", n=len(self.read_values)), "soft")
        return True

    def write(self):
        d = self._driver()
        if d is None:
            return []
        ch = self.changed()
        if not ch:
            self.say(t("machine.same"), "soft")
            return []
        try:
            plan = beside(d, lambda: d.plan_firmware(ch))          # reads the laser once more: old values, question and backup are of now
        except GrblError as e:
            self.say(core_text(str(e)), "bad")
            return []
        if not plan.changes:
            self.read()
            self.say(t("machine.same"), "soft")
            return []
        text = "\n".join(f"${k} {self.name_of(k)}: {old} → {new}" for k, old, new in plan.changes)
        if QMessageBox.question(self, t("machine.write"), t("machine.ask") + "\n\n" + text,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return []
        try:
            self.backup(plan.before)
        except OSError as e:
            self.say(t("machine.backup.failed", error=e), "bad")
            return []
        plan.approve()
        try:
            done, wrong = beside(d, lambda: d.write_firmware(plan)), ""
        except GrblError as e:
            done, wrong = [], core_text(str(e))
        if not self.read():                     # also after a failure: the table shows what the laser holds now
            self.read_values = {}               # nobody knows: no old numbers that look like the state of the laser
            self.set_values({})
            self.say((wrong + " " if wrong else "") + t("machine.unread"), "bad")
            return done
        self.say(wrong or t("machine.written", n=len(done)), "bad" if wrong else "ok")
        return done

    # ---------------------------------------------------------------- files
    def backup(self, values: dict[int, str]) -> str:
        """A new dated file every time, never over an older one."""
        from ..core.fileio import write_new
        os.makedirs(backup_dir(), exist_ok=True)
        p = os.path.join(backup_dir(), f"grbl_{_dt.datetime.now():%Y-%m-%d_%H%M%S}.json")
        return write_new(p, json.dumps({str(k): v for k, v in values.items()}, indent=1))

    def save_file(self, path: str | None = None):
        from ..core.fileio import write_text
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, t("machine.save"), "grbl_settings.json", "JSON (*.json)")
        if path:
            write_text(path, json.dumps({str(k): v for k, v in self.values().items()}, indent=1))
            self.say(t("machine.saved"), "ok")

    def _read_file(self, path) -> dict[int, str] | None:
        try:
            with open(path, encoding="utf-8") as f:
                return {int(k): str(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError):
            self.say(t("machine.file.bad"), "bad")
            return None

    def load_file(self, path: str | None = None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, t("machine.load"), "", "JSON (*.json)")
        vals = self._read_file(path) if path else None
        if vals is not None:
            self.set_values(vals)
            self.say(t("machine.loaded"), "soft")

    def load_backup(self):
        d = backup_dir()
        if not os.path.isdir(d) or not os.listdir(d):
            self.say(t("machine.backup.none"), "warn")
            return
        p, _ = QFileDialog.getOpenFileName(self, t("machine.backup"), d, "JSON (*.json)")
        if p:
            self.load_file(p)

    def compare_file(self, path: str | None = None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, t("machine.compare"), "", "JSON (*.json)")
        vals = self._read_file(path) if path else None
        if vals is None:
            return set()
        diff = {k for k in set(vals) | set(self.read_values) if str(vals.get(k)) != str(self.read_values.get(k))}
        self.set_values(self.read_values or vals, diff)
        for r in range(self.table.rowCount()):
            k = self._key(r)
            if k in diff:
                self.table.item(r, 2).setToolTip(t("machine.compare.other", value=vals.get(k, "–")))
        names = ", ".join(f"${k}" for k in sorted(diff))
        self.say(t("machine.compare.done", n=len(diff), names=names) if diff else t("machine.compare.same"), "soft")
        return diff

    def calibrate(self):
        key = {"X": 100, "Y": 101, "Z": 102}[self.cal_axis.currentText()]
        cur = self.values().get(key)
        if cur is None:
            self.say(t("machine.cal.first"), "warn")
            return None
        new = float(cur) * self.cal_req.value() / self.cal_act.value()
        for r in range(self.table.rowCount()):
            if self._key(r) == key:
                self.table.item(r, 2).setText(f"{new:.3f}")
                self.table.scrollToItem(self.table.item(r, 2))
        self.say(t("machine.cal.done", no=key, value=f"{new:.3f}"), "ok")
        return new
