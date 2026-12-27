"""Macros panel for the macros saved with this Laserwerk device."""
from __future__ import annotations
from .dialog_actions import DialogActions
from .winfit import fit_resize

import json
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout, QLineEdit,
                               QMenu, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from ..camera.store import config_dir


def describe_macro(content: str) -> tuple[str, str]:
    """Plain description of what a macro does: (English, German). The G-code itself stays in the edit dialog."""
    import re
    en: list[str] = []
    de: list[str] = []
    rel = False
    names = {"X": ("X", "X"), "Y": ("Y", "Y"), "Z": ("Z", "Z")}
    for raw in content.splitlines():
        line = re.sub(r"\(.*?\)|;.*$", "", raw).strip().upper()
        if not line:
            continue
        if line.startswith("$HZ") or line.startswith("$HX") or line.startswith("$HY"):
            ax = line[2:3]
            en.append(f"homes the {ax} axis")
            de.append(f"fährt die {ax}-Achse in die Referenz")
            continue
        if line.startswith("$H"):
            en.append("homes the machine")
            de.append("fährt alle Achsen in die Referenz")
            continue
        if line.startswith("$X"):
            en.append("unlocks the alarm")
            de.append("hebt die Sperre nach einem Alarm auf")
            continue
        if line.startswith("$J="):
            line = "G91 G1 " + line[3:] if "G91" in line else line[3:]
        words = re.findall(r"([A-Z])\s*(-?\d+\.?\d*)", line)
        gs = {int(float(v)) for k, v in words if k == "G"}
        if 91 in gs:
            rel = True
        if 90 in gs:
            rel = False
        if 92 in gs:
            en.append("sets the current position as the zero point")
            de.append("setzt die aktuelle Position als Nullpunkt")
            continue
        if 28 in gs:
            en.append("moves to the stored home position")
            de.append("fährt zur gespeicherten Heimposition")
            continue
        m = {k: float(v) for k, v in words if k in "XYZ"}
        if m and (0 in gs or 1 in gs or not gs):
            for ax, val in m.items():
                if rel:
                    if ax == "Z":
                        en.append(f"moves Z {'up' if val > 0 else 'down'} by {abs(val):g} mm")
                        de.append(f"fährt Z um {abs(val):g} mm {'hoch' if val > 0 else 'runter'}")
                    else:
                        en.append(f"moves {ax} by {val:+g} mm")
                        de.append(f"fährt {ax} um {val:+g} mm")
                else:
                    en.append(f"moves {ax} to position {val:g} mm")
                    de.append(f"fährt {ax} auf Position {val:g} mm")
            continue
        if any(k == "M" and int(float(v)) in (3, 4) for k, v in words):
            en.append("switches the laser on")
            de.append("schaltet den Laser ein")
            continue
        if any(k == "M" and int(float(v)) == 5 for k, v in words):
            en.append("switches the laser off")
            de.append("schaltet den Laser aus")
            continue
        if any(k == "M" and int(float(v)) in (7, 8) for k, v in words):
            en.append("switches the air assist on")
            de.append("schaltet die Luftunterstützung ein")
            continue
        if any(k == "M" and int(float(v)) == 9 for k, v in words):
            en.append("switches the air assist off")
            de.append("schaltet die Luftunterstützung aus")
            continue
        if gs and gs <= {90, 91, 21, 20, 17, 94, 54}:
            continue                                  # only modes, nothing visible happens
        en.append(f"sends: {raw.strip()}")
        de.append(f"sendet: {raw.strip()}")
    if not en:
        return "Sends your own command to the laser.", "Schickt deinen eigenen Befehl an den Laser."
    e = "Click to run: " + ", then ".join(en) + "."
    d = "Klick startet: " + ", dann ".join(de) + "."
    return e[0:1].upper() + e[1:], d[0:1].upper() + d[1:]


class MacroDialog(QDialog):
    def __init__(self, macro: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Macro")
        f = QFormLayout(self)
        self.label = QLineEdit(macro.get("label", ""))
        self.content = QPlainTextEdit(macro.get("content", ""))
        self.content.setStyleSheet("font-family: Consolas, monospace;")
        self.content.setPlaceholderText("G-Code, eine Zeile pro Befehl. Am Ende auf G90 zurückstellen.")
        f.addRow("Name", self.label)
        f.addRow("G-Code", self.content)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        fit_resize(self, 460, 320)

    def macro(self) -> dict:
        return {"label": self.label.text().strip() or "Macro", "content": self.content.toPlainText()}


class MacrosPanel(QWidget):
    runRequested = Signal(str, list)   # label, G-code lines

    def __init__(self, path: str | None = None, parent=None):
        super().__init__(parent)
        self.path = path or os.path.join(config_dir(), "macros.json")
        self.macros = self._load()
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        self.grid = QGridLayout()
        v.addLayout(self.grid)
        row = QHBoxLayout()
        add = QPushButton("Add")
        add.clicked.connect(self.add)
        row.addWidget(add)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        self._build()

    def _load(self) -> list[dict]:
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)
        return []

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.macros, f, indent=1, ensure_ascii=False)

    def _build(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        for i, m in enumerate(self.macros):
            b = QPushButton(m["label"])
            en, de = describe_macro(m["content"])
            from . import i18n_de
            tip_en = en + "\n\nRight-click: edit or delete (the G-code is shown there)."
            i18n_de.DE2.setdefault(tip_en, de + "\n\nRechtsklick: bearbeiten oder löschen (dort steht auch der G-Code).")
            b.setProperty("en_tip", tip_en)
            b.setToolTip(i18n_de.de(tip_en) if i18n_de.LANGUAGE == "de" else tip_en)
            b.clicked.connect(lambda _=False, m=m: self.run(m))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, i=i, b=b: self._menu(i, b.mapToGlobal(pos)))
            self.grid.addWidget(b, i // 3, i % 3)

    def run(self, m: dict):
        lines = [l.strip() for l in m["content"].splitlines() if l.strip()]
        self.runRequested.emit(m["label"], lines)

    def _menu(self, i, gpos):
        menu = QMenu(self)
        menu.addAction("Edit...", lambda: self.edit(i))
        menu.addAction("Delete", lambda: self.delete(i))
        menu.exec(gpos)

    def edit(self, i):
        dlg = MacroDialog(self.macros[i], self)
        if dlg.exec():
            self.macros[i] = dlg.macro()
            self._save()
            self._build()

    def delete(self, i):
        del self.macros[i]
        self._save()
        self._build()

    def add(self):
        dlg = MacroDialog({}, self)
        if dlg.exec():
            self.macros.append(dlg.macro())
            self._save()
            self._build()
