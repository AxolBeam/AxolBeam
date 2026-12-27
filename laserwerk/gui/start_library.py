"""Abfragen beim Start eines Auftrags: Materialwerte je Ebene (Bibliothek) und Fokus (Z-Achse).

Die Logik steht in reinen Funktionen (ohne Oberfläche, testbar). Der Dialog ganz unten
wird nur gebraucht, wenn wirklich gefragt wird (nicht bei Test / LASERWERK_NO_PROMPTS)."""
from __future__ import annotations

from .dialog_actions import DialogActions
from dataclasses import dataclass

from ..core.matlib import LibEntry, MaterialLibrary, layer_values
from .texts import num

CMP_FIELDS = ("action", "mode", "speed", "max_power", "min_power", "passes")
KEEP, TAKE, SAVE = "keep", "take", "save"
THICK_TOL = 0.25


@dataclass
class Row:
    layer: object
    entry: LibEntry | None        # passender Bibliothekseintrag (None = keiner)
    kind: str                     # "compare" (Eintrag weicht ab) oder "new" (Werte noch nirgends gespeichert)


def _vals(layer) -> dict:
    v = layer_values(layer)
    return {k: v.get(k) for k in CMP_FIELDS}


def _same(a: dict, b: dict) -> bool:
    for k in CMP_FIELDS:
        x, y = a.get(k), b.get(k)
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            if abs(float(x) - float(y)) > 1e-6:
                return False
        elif x != y:
            return False
    return True


def _device_ok(e: LibEntry, device: str) -> bool:
    return (e.device or "") in ("", device or "")


def find_entry(lib: MaterialLibrary, layer, material: str, thickness: float, device: str) -> LibEntry | None:
    """Eintrag fuer Material + Staerke + Geraet + Art der Ebene. Geraetespezifische vor allgemeinen."""
    if lib is None or not material:
        return None
    act = getattr(layer, "action", None)
    cands = [e for e in lib.for_thickness(material, thickness, THICK_TOL)
             if _device_ok(e, device) and (e.values.get("action") in (None, act))]
    if not cands:
        return None
    name = getattr(layer, "name", "")
    cands.sort(key=lambda e: (e.device != device, e.desc != name, abs((e.thickness or 0.0) - thickness)))
    return cands[0]


def stored_anywhere(lib: MaterialLibrary, layer, device: str) -> bool:
    """Stehen genau diese Werte schon in irgendeinem Eintrag (dieses Geraet oder allgemein)?"""
    if lib is None:
        return False
    cur = _vals(layer)
    return any(_device_ok(e, device) and _same(cur, {k: e.values.get(k) for k in CMP_FIELDS}) for e in lib.entries)


def signature(layer, material: str, thickness: float, device: str) -> tuple:
    return (layer.index, material, round(float(thickness), 2), device or "",
            tuple(sorted((k, v) for k, v in _vals(layer).items())))


def plan_rows(lib: MaterialLibrary, layers, material: str, thickness: float, device: str,
              asked: set | None = None) -> list[Row]:
    """Ebenen, bei denen es etwas zu entscheiden gibt. Leer = keine Abfrage."""
    rows: list[Row] = []
    if lib is None or not material:
        return rows
    for l in layers:
        if not getattr(l, "output", True) or getattr(l, "material_link", ""):
            continue                      # verknuepfte Ebenen brennen ohnehin die Bibliothekswerte
        if asked is not None and signature(l, material, thickness, device) in asked:
            continue
        e = find_entry(lib, l, material, thickness, device)
        if e is not None:
            if not _same(_vals(l), {k: e.values.get(k) for k in CMP_FIELDS}):
                rows.append(Row(l, e, "compare"))
        elif not stored_anywhere(lib, l, device):
            rows.append(Row(l, None, "new"))
    return rows


def mark_asked(asked: set, layers, material: str, thickness: float, device: str) -> None:
    for l in layers:
        asked.add(signature(l, material, thickness, device))


def apply_choice(lib: MaterialLibrary, row: Row, choice: str, material: str, thickness: float,
                 device: str) -> str:
    """Fuehrt die Wahl aus; liefert eine Zeile fuers Protokoll ('' = nichts getan)."""
    l = row.layer
    if choice == TAKE and row.entry is not None:
        lib.assign(l, row.entry, link=False)
        return f"{l.label}: Werte aus der Bibliothek übernommen ({row.entry.title()})"
    if choice == SAVE:
        desc = (getattr(l, "name", "") or "Eintrag")
        e = LibEntry(material, float(thickness), desc, layer_values(l), device=device or "")
        old = lib.find(e.key)
        if old is not None:
            old.values = e.values
            lib.modified = True
        else:
            lib.add(e)
        return f"{l.label}: Werte als Bibliothekseintrag gespeichert ({desc}, {num(thickness)} mm)"
    return ""


def describe(layer_or_entry) -> str:
    v = layer_values(layer_or_entry) if not isinstance(layer_or_entry, LibEntry) else layer_or_entry.values
    return f"{num(v.get('speed', 0))} mm/min · {num(v.get('max_power', 0))} % · {int(v.get('passes', 1))}×"


# ------------------------------------------------------------------ Fokus
FOCUS_YES, FOCUS_PROBE, FOCUS_CANCEL = "yes", "probe", "cancel"


def device_has_z(device, zauto_on: bool) -> bool:
    """Z-Achse vorhanden? enable_z des Profils; ist es aus, gilt Z nur bei eingeschaltetem 'Z automatisch'."""
    if getattr(device, "no_z_axis", False):       # the owner said: focus by hand, no motor
        return False
    return bool(getattr(device, "enable_z", False)) or bool(zauto_on)


def focus_question_needed(device, zauto_on: bool, fixed: bool, probe: bool, z_reference) -> bool:
    """Einmal fragen: Z automatisch an, Z-Achse da, kein fester Bezug, nicht schon Antasten gewaehlt, keine Messung."""
    return bool(zauto_on) and device_has_z(device, zauto_on) and not fixed and not probe and z_reference is None


def decide_focus(answer: str | None) -> tuple[bool, bool]:
    """(weiter?, antasten?) aus der Antwort."""
    if answer == FOCUS_YES:
        return True, False
    if answer == FOCUS_PROBE:
        return True, True
    return False, False


# ------------------------------------------------------------------ Oberflaeche
def ask_start_values(parent, rows: list[Row], material: str, thickness: float):
    """Tabelle, eine Zeile je Ebene. Liefert ({layer.index: Wahl}, nicht_mehr_fragen) oder None bei Abbruch."""
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel, QTableWidget,
                                   QTableWidgetItem, QVBoxLayout)
    dlg = QDialog(parent)
    dlg.setWindowTitle("Materialwerte beim Start")
    lay = QVBoxLayout(dlg)
    lay.addWidget(QLabel(f"Material: {material}, {num(thickness)} mm. Welche Werte sollen für den Auftrag gelten?"))
    tab = QTableWidget(len(rows), 4)
    tab.setHorizontalHeaderLabels(["Ebene", "Eingestellt", "Bibliothek", "Aktion"])
    combos = {}
    for i, r in enumerate(rows):
        tab.setItem(i, 0, QTableWidgetItem(r.layer.label))
        tab.setItem(i, 1, QTableWidgetItem(describe(r.layer)))
        tab.setItem(i, 2, QTableWidgetItem(describe(r.entry) if r.entry is not None else "kein Eintrag"))
        cb = QComboBox()
        cb.addItem("Eingestellte Werte behalten", KEEP)
        if r.entry is not None:
            cb.addItem("Werte aus der Bibliothek nehmen", TAKE)
        cb.addItem("Eingestellte Werte als neuen Bibliothekseintrag speichern", SAVE)
        tab.setCellWidget(i, 3, cb)
        combos[r.layer.index] = cb
    tab.resizeColumnsToContents()
    # Reserve room for the combo inside the cell, including the theme's padding.
    for i, cb in enumerate(combos.values()):
        tab.setRowHeight(i, max(tab.rowHeight(i), cb.sizeHint().height() + 12))
    tab.horizontalHeader().setStretchLastSection(True)
    lay.addWidget(tab)
    nomore = QCheckBox("Nicht mehr fragen")
    lay.addWidget(nomore)
    bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    lay.addWidget(bb)
    from .winfit import fit_resize
    fit_resize(dlg, max(760, tab.horizontalHeader().length() + 64), 150 + tab.verticalHeader().length())
    if not dlg.exec():
        return None
    return {k: c.currentData() for k, c in combos.items()}, nomore.isChecked()


def ask_focus(parent) -> str:
    from PySide6.QtWidgets import QMessageBox
    from .texts import t
    box = QMessageBox(QMessageBox.Question, t("start.focus.title"), t("start.focus.question"), parent=parent)
    box.setInformativeText(t("start.focus.info"))
    b_yes = box.addButton(t("start.prep.focus_yes"), QMessageBox.AcceptRole)
    b_probe = box.addButton(t("start.prep.focus_probe"), QMessageBox.ActionRole)
    box.addButton(t("start.prep.cancel"), QMessageBox.RejectRole)
    box.exec()
    c = box.clickedButton()
    return FOCUS_YES if c is b_yes else FOCUS_PROBE if c is b_probe else FOCUS_CANCEL
