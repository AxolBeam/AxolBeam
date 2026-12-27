""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPen
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QVBoxLayout, QWidget)

from ..core import devices as D
from ..core.dialect import FIRMWARES
from .code_ui import core_text
from .tool_window import Picture, ToolDialog, bind, on_change, t


def _no_prompts():
    return bool(os.environ.get("LASERWERK_NO_PROMPTS"))


class BedPicture(Picture):
    """The work area of the chosen laser with its size."""

    def __init__(self, parent=None):
        super().__init__(150, parent)
        self.setMinimumWidth(220)
        self.device = None

    def draw(self, p, r, pal):
        d = self.device
        if d is None or not (d.width > 0 and d.height > 0):
            return
        room = r.adjusted(26, 0, -4, -22)
        k = min(room.width() / d.width, room.height() / d.height)
        bed = QRectF(0, 0, d.width * k, d.height * k)
        bed.moveCenter(room.center())
        p.setPen(QPen(pal["edge"], 2))
        p.setBrush(pal["bed"])
        p.drawRect(bed)
        p.setPen(QPen(pal["grid"], 1))
        for i in range(1, 6):
            x, y = bed.left() + bed.width() * i / 6, bed.top() + bed.height() * i / 6
            p.drawLine(int(x), int(bed.top()), int(x), int(bed.bottom()))
            p.drawLine(int(bed.left()), int(y), int(bed.right()), int(y))
        p.setPen(QPen(pal["text"], 1))
        p.drawText(QRectF(bed.left() - 60, bed.bottom() + 3, bed.width() + 120, 18), Qt.AlignCenter, f"{d.width:g} mm")
        p.save()
        p.translate(bed.left() - 12, bed.center().y())
        p.rotate(-90)
        p.drawText(QRectF(-80, -9, 160, 18), Qt.AlignCenter, f"{d.height:g} mm")
        p.restore()


class DevicesDialog(ToolDialog):
    WIDTH = 640

    def __init__(self, win):
        super().__init__(win, "devices")
        row = QHBoxLayout()
        row.setSpacing(12)
        self.body.addLayout(row, 1)
        self.list = QListWidget()
        self.list.setMinimumSize(230, 200)
        self.list.setWordWrap(True)
        self.list.setSpacing(2)
        row.addWidget(self.list, 1)
        side = QWidget()
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        row.addWidget(side, 1)
        self.picture = BedPicture()
        col.addWidget(self.picture, 1)
        grid = QGridLayout()
        self.one = [self.button("devices.edit", self.edit, "devices.edit.tip"),
                    self.button("devices.rename", self.rename),
                    self.button("devices.duplicate", self.duplicate, "devices.duplicate.tip"),
                    self.button("devices.remove", self.remove)]
        for i, b in enumerate(self.one):
            grid.addWidget(b, i // 2, i % 2)
        col.addLayout(grid)
        lab = QLabel()
        bind(lab, "devices.new")
        self.body.addWidget(lab)
        add = QHBoxLayout()
        for key, fn in (("devices.find", self.find), ("devices.create", self.create), ("devices.import", self.do_import)):
            add.addWidget(self.button(key, fn, key + ".tip"))
        add.addStretch(1)
        self.body.addLayout(add)
        more = self.more()
        extra = QHBoxLayout()
        extra.addWidget(self.button("devices.make_default", self.make_default, "devices.make_default.tip"))
        extra.addWidget(self.button("devices.export", self.do_export, "devices.export.tip"))
        extra.addStretch(1)
        more.body.addLayout(extra)
        self.footer(primary=("devices.use", self.use), close="tool.close")
        self.list.currentItemChanged.connect(self._shown)
        self.refresh()
        on_change(self, self.refresh)

    # ---------------------------------------------------------------- list
    def refresh(self, select: str | None = None):
        self.list.clear()
        act, dflt = D.active(), D.default()
        for n in D.names():
            mark = [t(k) for k, on in (("devices.active", n == act), ("devices.default", n == dflt)) if on]
            p = D.load(n)

            it = QListWidgetItem(n + (f"  ({', '.join(mark)})" if mark else "")
                                 + f"\n{FIRMWARES.get(p.firmware, p.firmware)}, {p.width:g} × {p.height:g} mm")
            it.setToolTip(it.text())
            it.setData(Qt.UserRole, n)
            self.list.addItem(it)
            if n == (select or act):
                self.list.setCurrentItem(it)
        self._shown()

    def _shown(self, *_):
        n = self.current()
        for b in self.one:
            b.setEnabled(n is not None)
        self.b_main.setEnabled(n is not None and n != D.active())       # the active one is in use already
        self.picture.device = D.load(n) if n else None
        self.picture.update()

    def current(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    # ---------------------------------------------------------------- use
    def make_active(self):
        """Use the selected device now (the connection to the present one is closed after a question)."""
        n = self.current()
        if n and n != D.active():
            self.win.switch_device(n)
            self.refresh(n)

    def use(self):
        """The main button: switch and close; stays open when the switch was refused."""
        n = self.current()
        self.make_active()
        if n and n == D.active():
            self.accept()

    def make_default(self):
        n = self.current()
        if n:
            try:
                D.make_default(n)
            except ValueError as e:
                self.say(core_text(str(e)), "bad")
            self.refresh(n)

    # ---------------------------------------------------------------- new ones
    def find(self):
        found = self.win.find_my_laser()
        if found is None:
            return
        if not found:
            key, vals = D.none_found("devices.find.none")
            self.say(t(key, **vals), "warn")
            return
        f = found[0]
        if len(found) > 1:
            items = [f"{x['port']}  {FIRMWARES.get(x['firmware'], x['firmware'])}  {x['info']}" for x in found]
            name, ok = QInputDialog.getItem(self, t("devices.find"), t("devices.find.which"), items, 0, False)
            if not ok:
                return
            f = found[items.index(name)]
        name = self._ask_new(f)
        if name and hasattr(self.win, "offer_setup_wizard"):      # a new laser: offer the setup wizard
            self.win.offer_setup_wizard("new_device", name, found=f)

    def create(self):
        self._ask_new()

    def _ask_new(self, found: dict | None = None) -> str | None:
        from .devices_ui import CreateDeviceDialog
        dlg = CreateDeviceDialog(self, found) if found else CreateDeviceDialog(self)
        if not dlg.exec():
            return None
        try:
            return self._create_profile(dlg.profile())
        except (ValueError, OSError) as e:
            self.say(core_text(str(e)), "bad")
            return None

    def _create_profile(self, prof):
        asked = prof.name
        name = D.create(prof).name
        self.refresh(name)
        note = D.clash_note(asked, name)
        if note:              # never rename silently
            self.note = note
            self.say(core_text(note), "warn")
        return name

    def do_import(self):
        p, _ = QFileDialog.getOpenFileName(self, t("devices.import"), "", t("devices.file") + " (*.lwdev *.json)")
        if p:
            try:
                self.refresh(D.import_file(p, seen=self.win.tell_air_replaced))
            except Exception as e:     # noqa: BLE001
                self.say(core_text(str(e)), "bad")

    # ---------------------------------------------------------------- the chosen one
    def do_export(self):
        n = self.current()
        if not n:
            return
        p, _ = QFileDialog.getSaveFileName(self, t("devices.export"), f"{n}.lwdev", t("devices.file") + " (*.lwdev)")
        if p:
            D.export(n, p)

    def edit(self):
        n = self.current()
        if not n:
            return
        if n == D.active():
            self.win.device_settings()
            D.save(self.win.device)
        else:
            from .device_dialogs import DeviceSettingsDialog
            p = D.load(n)
            self.win.tell_air_replaced(p)
            dlg = DeviceSettingsDialog(p, self)
            if dlg.exec():
                dlg.apply()
                D.save(p)
        self.refresh(n)

    def duplicate(self):
        n = self.current()
        if n:
            self.refresh(D.duplicate(n))

    def rename(self):
        n = self.current()
        if not n:
            return
        new, ok = QInputDialog.getText(self, t("devices.rename"), t("devices.rename.new"), text=n)
        new = new.strip()
        if ok and new and new != n:
            try:
                D.rename(n, new)
            except ValueError as e:
                self.say(core_text(str(e)), "bad")
                return
            if D.active() == new:
                self.win.device.name = new
                self.win._apply_device()
            self.refresh(new)

    def _sure(self, text: str) -> bool:
        return _no_prompts() or QMessageBox.question(self, t("devices.remove"), text, QMessageBox.Yes | QMessageBox.No,
                                                     QMessageBox.No) == QMessageBox.Yes

    def remove(self):
        n = self.current()
        if not n:
            return
        if n == D.active():
            others = [x for x in D.names() if x != n]
            if not others:
                self.say(t("devices.remove.last"), "warn")
                return
            if not self._sure(t("devices.remove.active", name=n, other=others[0])):
                return
            if self.win.switch_device(others[0]) is False or D.active() == n:
                return
        elif not self._sure(t("devices.remove.ask", name=n)):
            return
        try:
            D.remove(n)
        except ValueError as e:
            self.say(core_text(str(e)), "bad")
        self.refresh()
