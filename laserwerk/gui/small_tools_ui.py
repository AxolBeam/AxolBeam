""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QTableWidget, QTableWidgetItem)

from .code_ui import core_text
from .setup_wizard_parts import palette
from .tool_window import ToolDialog, bind, on_change, save_json, t


def empty_label(key: str) -> QLabel:
    """The sentence shown instead of an empty list: what appears here and how to begin."""
    lab = QLabel()
    lab.setWordWrap(True)
    lab.setMinimumWidth(200)                # else its narrowest, tallest form sets the height of a panel
    lab.setObjectName("soft")
    bind(lab, key)
    return lab


# ====================================================================== own programs
class UserToolsDialog(ToolDialog):
    """Own programs that make shapes. What is typed counts at once for the chosen entry; "Speichern" keeps it all."""

    WIDTH = 560

    def __init__(self, win):
        super().__init__(win, "usertools")
        self.tools = [dict(x) for x in win.user_tools]          # Cancel leaves the real list alone
        self.empty = empty_label("usertools.empty")
        self.body.addWidget(self.empty)
        self.list = QListWidget()
        self.list.setMinimumHeight(110)
        self.body.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(self.button("usertools.new", self._new))
        self.b_remove = self.button("usertools.remove", self._remove)
        row.addWidget(self.b_remove)
        row.addStretch(1)
        self.body.addLayout(row)
        self.fields = self.form()
        self.name, self.cmd = QLineEdit(), QLineEdit()
        self.cmd.setPlaceholderText('python "example.py" --out {out}')
        self.fields.row("usertools.name", self.name)
        self.fields.row("usertools.cmd", self.cmd, "usertools.cmd.tip")
        self.footer(primary=("usertools.save", self._ok))
        self.list.currentRowChanged.connect(self._pick)
        self.name.textEdited.connect(self._typed)
        self.cmd.textEdited.connect(self._typed)
        self._fill(0)

    def _fill(self, row: int):
        self.list.clear()
        for x in self.tools:
            self.list.addItem(x["name"])
        self.list.setCurrentRow(min(row, len(self.tools) - 1))
        self._pick(self.list.currentRow())

    def _pick(self, i):
        on = 0 <= i < len(self.tools)
        self.name.setText(self.tools[i]["name"] if on else "")
        self.cmd.setText(self.tools[i]["command"] if on else "")
        for w in (self.fields, self.b_remove):
            w.setEnabled(on)
        self.empty.setVisible(not self.tools)
        if self.list.isHidden() == bool(self.tools):
            self.list.setVisible(bool(self.tools))
            if self.isVisible():
                QTimer.singleShot(0, self.fit)

    def _typed(self, *_):
        i = self.list.currentRow()
        if 0 <= i < len(self.tools):
            self.tools[i] = {"name": self.name.text().strip() or t("usertools.unnamed"), "command": self.cmd.text().strip()}
            self.list.item(i).setText(self.tools[i]["name"])

    def _new(self):
        self.tools.append({"name": t("usertools.unnamed"), "command": ""})
        self._fill(len(self.tools) - 1)
        self.name.setFocus()
        self.name.selectAll()

    def _remove(self):
        i = self.list.currentRow()
        if 0 <= i < len(self.tools):
            del self.tools[i]
            self._fill(max(0, i - 1))

    def _ok(self):
        for i, x in enumerate(self.tools):
            if not x["command"]:                    # an entry without a command could only fail later
                self.list.setCurrentRow(i)
                self.say(t("usertools.nocmd", name=x["name"]), "warn")
                self.cmd.setFocus()
                return
        self.win.user_tools = self.tools
        save_json("user_tools.json", self.tools)
        self.win.rebuild_user_tools_menu()
        self.accept()


# ====================================================================== job log
def _clock(seconds: str) -> str:
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


class JobLogDialog(ToolDialog):
    WIDTH = 860
    COLS = ("start", "file", "result", "seconds", "estimated", "cut_mm", "device", "end")

    def __init__(self, parent=None):
        super().__init__(parent, "joblog")
        from ..core import joblog
        rows = list(reversed(joblog.read()))
        self.empty = empty_label("joblog.empty")
        self.empty.setVisible(not rows)
        self.body.addWidget(self.empty)
        self.table = QTableWidget(len(rows), len(self.COLS))
        self.table.setMinimumHeight(300 if rows else 120)
        self.table.setVisible(bool(rows))
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rows = rows
        self._names()
        on_change(self, self._names)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)     # no head is cut off (AP1)
        self.body.addWidget(self.table, 1)
        m = self.more("joblog.where")
        self.path = QLabel(joblog.path())
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.path.setWordWrap(True)
        m.body.addWidget(self.path)
        self.footer(close="tool.close")

    def _names(self):
        self.table.setHorizontalHeaderLabels([t("joblog.col." + k) for k in self.COLS])
        pal = palette()
        for r, row in enumerate(self.rows):
            for c, k in enumerate(self.COLS):
                v = row.get(k) or ""
                if k in ("seconds", "estimated"):
                    v = _clock(v)
                elif k == "cut_mm" and v:
                    v += " mm"
                elif k == "result":
                    v = core_text(v)
                it = QTableWidgetItem(v)
                it.setToolTip(v)
                if k == "result":
                    it.setForeground(QBrush(pal["ok" if row.get(k) == "fertig" else "warn"]))
                self.table.setItem(r, c, it)


# ====================================================================== checklist before the start
class ChecklistDialog(ToolDialog):
    """Every point has to be ticked before the job may start."""

    WIDTH = 420

    def __init__(self, items, parent=None):
        super().__init__(parent, "checklist")
        self.boxes = [QCheckBox(x) for x in items]
        for b in self.boxes:
            b.setStyleSheet("QCheckBox { font-size: 15px; padding: 5px 0; }")
            b.toggled.connect(self._check)
            self.body.addWidget(b)
        self.footer(primary=("checklist.go", self.accept))
        self._check()

    def _check(self, *_):
        self.b_main.setEnabled(all(b.isChecked() for b in self.boxes))


# ====================================================================== files on the card of the controller
class FileListDialog(ToolDialog):
    """Files on the controller's SD card (FluidNC: $SD/List, $SD/Run=; grblHAL: $F, $F=)."""

    WIDTH = 480

    def __init__(self, win):
        super().__init__(win, "files")
        self.empty = empty_label("files.empty")
        self.body.addWidget(self.empty)
        self.list = QListWidget()
        self.list.setMinimumHeight(180)
        self.body.addWidget(self.list, 1)
        self.footer(primary=("files.run", self.run), others=(("files.refresh", self.refresh),), close="tool.close")
        self.b_run = self.b_main
        # "Run" is only offered when a file is chosen (it stood there bright beside "has no file list")
        self.list.currentItemChanged.connect(lambda *_: self.b_run.setEnabled(self.list.currentItem() is not None))
        self.refresh()

    def refresh(self):
        self.say(core_text(fill_files(self.win, self.list)), "soft")
        self.empty.setVisible(self.list.count() == 0)
        self.list.setVisible(self.list.count() > 0)
        self.b_run.setEnabled(self.list.currentItem() is not None)

    def run(self):
        it = self.list.currentItem()
        if it is not None:
            self.say(core_text(self.win.run_controller_file(it.data(Qt.UserRole))), "soft")


def fill_files(win, lst: QListWidget) -> str:
    """Read the files into the list; returns what the controller said."""
    lst.clear()
    files, msg = win.controller_files()
    for name, size in files:
        it = QListWidgetItem(f"{name}   ({size / 1024:.1f} kB)")
        it.setToolTip(name)
        it.setData(Qt.UserRole, name)
        lst.addItem(it)
    return msg
