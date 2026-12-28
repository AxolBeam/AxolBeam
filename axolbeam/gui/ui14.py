"""menus as in the reference, Edit Hotkeys, Window menu with every
bar and panel, Settings, status bar, Language, Help, files (recent, templates, auto-save,
package, print, clipboard with other programs, watched folder, drag and drop), Art Library,
Pages, preferences and bundles."""
from __future__ import annotations
from .dialog_actions import DialogActions
from .number_field import ExactSpin
from .winfit import fit_resize

import base64
import datetime as _dt
import json
import logging
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PySide6.QtCore import QEvent, QMimeData, QObject, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QImage, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QLayout, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
                               QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog,
                               QKeySequenceEdit, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QTabBar, QTabWidget, QTextBrowser, QToolBar, QToolButton, QVBoxLayout, QWidget)

from .. import __version__
from .lb_layout import LAYOUT_VERSION
from .texts import bind, num, bind as _tx_bind, on_change as _tx_change, t as _tx, t as _txt
from ..core.document import Document, Shape, make_own

RECENT_MAX = 10


def _tip(action, en: str, de: str) -> None:
    from .tips import tip
    tip(action, en, de)


GONE_PREFS = ("theme", "dark_background", "rtl_support", "beginner_mode")


def _without_gone(saved: dict) -> dict:
    ""
    return {k: v for k, v in saved.items() if k not in GONE_PREFS}


def _no_prompts():
    return bool(os.environ.get("AXOLBEAM_NO_PROMPTS"))


def config_dir() -> str:
    from axolbeam import profile_dir
    return profile_dir()


def _try_lock(path: str):
    """Open path and lock its first byte without waiting; the open file or None (held by another
    window). The OS drops the lock when the process ends, also after a crash."""
    try:
        fh = open(path, "a+b")
    except OSError:
        return None
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh
    except OSError:
        fh.close()
        return None


def _unlock(fh):
    if fh is None:
        return
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    try:
        fh.close()
    except OSError:
        pass


_PRIVATE_TLD = r"(?:local|lan|box|home|internal|intranet|localdomain|corp|home\.arpa)"


def scrub_private(text: str, home: str | None = None, host: str | None = None) -> str:
    """Remove private data from support files (M-06): the user folder becomes %USERPROFILE%
    (any case, any user), other absolute paths <pfad> (the extension stays), host names
    (URLs, .local/.lan/.box ..., this computer), IP and MAC addresses, mail addresses, and
    tokens, passwords and keys (key=value in any case, Bearer, webhook ids, user:pass@)."""
    import re
    home = os.path.expanduser("~") if home is None else home
    host = platform.node() if host is None else host
    sep = r"(?:\\\\|\\|/)+"

    if home:
        parts = [re.escape(p) for p in re.split(r"[\\/]+", home) if p]
        if parts:
            text = re.sub(sep.join(parts), "%USERPROFILE%", text, flags=re.I)
    text = re.sub(r"(?i)\b[a-z]:" + sep + r"(?:users|dokumente und einstellungen|documents and settings)" + sep +
                  r"[^\\/\s\"'<>|:*?]+", "%USERPROFILE%", text)
    text = re.sub(r"(?i)(?<![\w%])/(?:home|Users)/[^/\s\"']+", "%USERPROFILE%", text)
    # secrets before the host names (a token can sit in a URL)
    text = re.sub(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@\"']+:[^/\s@\"']+@", r"\1<geheim>@", text)
    text = re.sub(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{6,}", r"\1 <geheim>", text)
    text = re.sub(r"(?i)\b((?:[a-z0-9]+[_-])*(?:token|apikey|api[_-]?key|key|secret|password|passwort|passwd|pwd|"
                  r"pass|auth|authorization|webhook|webhook[_-]?id|sig|signature|session|sid))"
                  r"(\s*[:=]\s*|\"\s*:\s*\")(\"?)[^\s\"&;,)}\]]+",
                  lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}<geheim>", text)
    text = re.sub(r"(?i)(/(?:api/)?(?:webhooks?|hooks?|trigger|services/[^/\s]+)/)[^/\s?\"'#]+", r"\1<geheim>", text)
    text = re.sub(r"(?<![\w%<])(?=[A-Za-z0-9_-]{20,})(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[a-z])[A-Za-z0-9_-]+",
                  "<geheim>", text)
    # mail before host names
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "<mail>", text)
    # host names: in URLs, with private endings, this computer
    text = re.sub(r"(?i)\b([a-z][a-z0-9+.-]*://)(?!<)[^/\s:\"'?#<>]+", r"\1<host>", text)
    text = re.sub(r"(<geheim>@)[^/\s:\"'?#<>]+", r"\1<host>", text)
    text = re.sub(r"(?i)\b(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+" + _PRIVATE_TLD + r"\b", "<host>", text)
    if host and len(host) >= 2:
        text = re.sub(r"(?i)(?<![\w-])" + re.escape(host) + r"(?![\w-])", "<host>", text)
    # addresses
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<ip>", text)
    text = re.sub(r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", "<mac>", text)
    text = re.sub(r"(?i)(?<![\w:])(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}(?![\w:])", "<ip>", text)
    text = re.sub(r"(?i)(?<![\w:])(?:[0-9a-f]{1,4}:)+:(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*)?(?![\w:])", "<ip>", text)
    # below the user folder: folders and file name go too (a customer's name can sit there), the extension stays
    text = re.sub(r"%USERPROFILE%" + sep + r"(?:[^\\/\n\r\"'<>|:*?]*?" + sep + r")*(?:[^\\/\n\r\"'<>|:*?]*?(\.[A-Za-z0-9]{1,6})\b|[^\\/\s\"'<>|:*?]*)",
                  lambda m: "%USERPROFILE%\\<pfad>" + (m.group(1) or ""), text)
    # other absolute paths (drive or UNC): folders and name go, the extension stays
    text = re.sub(r"(?i)(?<![\w%])(?:[a-z]:|\\\\\\\\[^\\/\s]+|\\\\[^\\/\s]+)" + sep +
                  r"(?:[^\\/\n\r\"'<>|:*?]*?" + sep + r")*(?:[^\\/\n\r\"'<>|:*?]*?(\.[a-z0-9]{1,6})\b)?",
                  lambda m: "<pfad>" + (m.group(1) or ""), text)
    return text


# ====================================================================== preferences (Settings dialog)
PREFS = {
    # Editor (F-119)
    "autosave_min": 5, "cut_selected_default": False, "use_sel_origin_default": False,
    "ignore_oob": False, "start_no_focus": True, "invert_wheel": False, "save_job_log": True,
    "return_to_select": False, "system_clipboard": True, "marks_answer": "ask",
    # Units and Grids (F-120)
    "click_px": 5, "grid_contrast": 50, "grid_snap": 1.0, "snap_px": 10, "nudge_step": 5.0,
    "snap_objects": True, "snap_grid": True, "grid_spacing": 10.0,
    # Display (F-121)
    "cursor_size": 16, "curve_quality": 0.05, "antialias": True, "font_size": 9,
    "icon_size": 24, "center_cross": False, "line_cursor": False, "palette_labels": True,
    # Import / Export (F-122)
    "group_imported": True, "select_imported": True, "center_imported": False, "import_tool_layers": False,
    "dxf_units": "mm", "dxf_close_tol": 0.05, "dxf_export_arcs": True, "svg_dpi": 96, "curve_tol": 0.05,
}
LATER = {"cursor_size": "Cursor-Größe: später",
         "curve_quality": "Ohne Wirkung: Kurven werden als echte Bézierkurven gezeichnet, in jeder Zoomstufe "
                          "scharf. Für den Auftrag gilt Curve Tolerance (Import / Export).",
         "import_tool_layers": "Später: importierte Formen landen immer auf den Ebenen der Datei, Werkzeugebenen "
                               "(T1, T2) nur aus .axb, .lwk und .lbrn2."}


# ====================================================================== German menu texts
DE = {
    "&File": "&Datei", "&Edit": "&Bearbeiten", "&Arrange": "&Anordnen", "&Tools": "&Werkzeuge",
    "&Laser Tools": "&Laser-Werkzeuge", "&Window": "&Fenster", "&Draw": "&Zeichnen", "&Language": "&Sprache",
    "&Help": "&Hilfe",
    "New": "Neu", "Open...": "Öffnen...", "Import...": "Importieren...", "Save": "Speichern",
    "Save As...": "Speichern unter...", "Export...": "Exportieren...", "Save G-code...": "G-Code speichern...",
    "Run GCode...": "G-Code ausführen...", "Exit": "Beenden", "Undo": "Rückgängig", "Redo": "Wiederholen",
    "Cut": "Ausschneiden", "Copy": "Kopieren", "Paste": "Einfügen", "Paste in Place": "An Ort einfügen",
    "Select All": "Alles auswählen", "Invert Selection": "Auswahl umkehren", "Duplicate": "Duplizieren",
    "Delete": "Löschen", "Group": "Gruppieren", "Ungroup": "Gruppierung aufheben",
    "Flip Horizontal": "Horizontal spiegeln", "Flip Vertical": "Vertikal spiegeln", "Align": "Ausrichten",
    "Distribute": "Verteilen", "Order": "Reihenfolge", "Preview": "Vorschau", "Zoom to Page": "Ganze Seite",
    "Zoom In": "Vergrößern", "Zoom Out": "Verkleinern", "Zoom to Selection": "Auf Auswahl zoomen",
    "Show Notes": "Notizen anzeigen", "New Window": "Neues Fenster", "Recent Projects": "Zuletzt geöffnet",
    "Print (Black Only)": "Drucken (nur Schwarz)", "Print (Keep Colors)": "Drucken (mit Farben)",
    "Settings...": "Einstellungen...", "Edit Hotkeys...": "Tastenkürzel bearbeiten...",
    "Reset to Default Layout": "Standard-Layout wiederherstellen", "Toggle Side Panels": "Seitenleisten ein/aus",
    "About AxolBeam": "Über AxolBeam", "Quick Help and Notes": "Schnellhilfe und Notizen",
    "Generate Support Data": "Fehlerbericht erstellen",
    "Tool Options": "Werkzeugoptionen", "Online Documentation": "Hilfe (Dokumentation)", "Glossary": "Glossar (Funktionen und Begriffe)", "Save As Template...": "Als Vorlage speichern...",
    "New from Template": "Neu aus Vorlage", "Save Package...": "Projekt-Paket speichern...",
    "Bundle": "Sicherung", "Export Bundle...": "Alles sichern...", "Import Bundle...": "Sicherung zurückholen...",
    "Restore Automatic Backup...": "Automatische Sicherung zurückholen...",
    "Device Settings...": "Geräteeinstellungen...", "Machine Settings...": "Maschineneinstellungen...",
    "Material Test...": "Materialtest...", "Focus Test...": "Fokustest...", "Interval Test...": "Intervalltest...",
    "Devices...": "Geräte...", "Measure": "Messen", "Edit Nodes": "Knoten bearbeiten", "Edit Text": "Text bearbeiten",
    "Trim Shapes": "Formen trimmen", "Offset Shapes...": "Versatz...", "Boolean": "Boolesche Operationen",
    "Weld": "Verschweißen", "Rectangle": "Rechteck", "Ellipse": "Ellipse", "Draw Lines": "Linien zeichnen",
    "Position Laser": "Laser positionieren", "Arrange All Objects...": "Alle Objekte anordnen...", "Break Apart": "Aufbrechen",
    "Convert to Path": "In Pfad wandeln", "Close Path": "Pfad schließen", "Lock Shapes": "Formen sperren",
    "Unlock Shapes": "Formen entsperren", "Main": "Dateileiste", "Numeric Edits": "Zahlenfelder",
    "Creation Tools": "Zeichenwerkzeuge", "Text Options": "Textoptionen", "Modifiers": "Modifikatoren",
    "Arrange (long)": "Anordnen (lang)", "Color Palette": "Farbpalette", "Docking": "Andocken", "Modes": "Modi",
    "Art Library": "Formenbibliothek", "Pages": "Seiten", "File List": "Dateiliste", "Variable Text": "Variabler Text",
    "Camera Print & Cut": "Kamera Drucken und Schneiden", "Cuts / Layers": "Schnitte / Ebenen", "Laser": "Laser",
    "Move": "Bewegen", "Console": "Konsole", "Cameras / Overlays": "Kameras / Overlays", "Macros": "Makros",
    "Shape Properties": "Formeigenschaften", "Material Library": "Materialbibliothek",
}


def _de_tip(en: str) -> str:
    """Kurzinfo „Name (Kürzel)“: den Namen übersetzen, das Kürzel behalten."""
    if not en:
        return en
    import re
    m = re.match(r"^(.*?)(\s*\([^()]*\))?$", en)
    name, suffix = (m.group(1), m.group(2) or "") if m else (en, "")
    de = _de_action(name)
    if de == name:                          # Menüeinträge heißen oft „Name...“, die Kurzinfo nur „Name“
        d2 = _de_action(name + "...")
        if d2 != name + "...":
            de = d2.rstrip(".").rstrip("…")
    if de == name and name != en:
        de = _de_action(en)
        return de
    return de + suffix


def _de_action(en: str) -> str:
    """Deutscher Menütext: erst die kleine Menütabelle DE, dann die große Tabelle i18n_de.DE2."""
    if en in DE:
        return DE[en]
    plain = en.replace("&", "")
    if plain in DE:
        return DE[plain]
    from . import i18n_de
    t = i18n_de.de(en)
    if t == en:                     # entries built from a German source while English was on: reverse table
        try:
            from . import i18n_de_extra
            rev = getattr(_de_action, "_rev", None)
            if rev is None or len(rev) != len(i18n_de_extra.EN_OF):
                rev = {v: k for k, v in i18n_de_extra.EN_OF.items()}
                _de_action._rev = rev
            t = rev.get(plain, t)
        except Exception:  # noqa: BLE001
            pass
    return t


def _en_action(txt: str) -> str:
    """Englischer Menütext zu einem (evtl. deutschen) Originaltext."""
    try:
        from .i18n_de_extra import en_of
        return en_of(txt)
    except ImportError:
        return txt


# ====================================================================== help texts (F1)
HELP = {
    "Rectangle": "Rechteck zeichnen: ziehen. Strg hält quadratisch, Umschalt zieht von der Mitte.",
    "Ellipse": "Ellipse zeichnen: ziehen. Strg hält rund, Umschalt zieht von der Mitte.",
    "Draw Lines": "Linien zeichnen: klicken setzt Punkte, ziehen macht Kurven, Enter beendet, Klick auf den Start "
                  "schließt.",
    "Edit Nodes": "Knoten bearbeiten: Knoten ziehen, Doppelklick fügt ein, Entf löscht, I teilt, B bricht.",
    "Position Laser": "Laser positionieren: Klick fährt den Kopf an diese Stelle (nur verbunden).",
    "Preview": "Vorschau: zeigt den Weg des Lasers mit Zeitschätzung, Schieberegler läuft den Auftrag ab.",
    "Start": "Start: schickt den Auftrag zum Laser. Vorher Messung und Rahmen prüfen.",
    "Frame": "Frame: fährt den Rahmen der Auswahl oder des Auftrags ab, Laser aus.",
    "Frame (Rectangle)": "Rahmen (Rechteck): fährt das Rechteck um den Auftrag ab, Laser aus.",
    "Frame (Outline)": "Rahmen (Umriss): fährt den Gummiband-Umriss um den Auftrag ab, Laser aus.",
    "Cuts / Layers": "Schnitte / Ebenen: jede Farbe ist eine Ebene mit Modus (Line, Fill, Offset Fill, Image) und "
                     "Werten. Doppelklick öffnet die Einstellungen.",
    "Laser": "Laser: Verbinden, Start, Pause, Stop, Rahmen, Startpunkt und Ursprung des Auftrags.",
    "Move": "Move: Kopf verfahren, Positionen speichern, Z relativ.",
    "Console": "Konsole: Befehle direkt an die Steuerung, Antworten der Steuerung.",
}


# Public support URL.
COMMUNITY_URL = "https://github.com/AxolBeam/AxolBeam"


def license_directory():
    """Find the source preview or the PEP 639 license files of this installation."""
    from pathlib import Path
    from importlib.metadata import distribution, PackageNotFoundError
    root = Path(__file__).resolve().parents[2]
    for folder in (root / "docs/beta-preview", root):
        if (folder / "LICENSE").is_file() and (folder / "THIRD_PARTY.md").is_file():
            return folder
    for name in ("axolbeam", "laserwerk"):
        try:
            package = distribution(name)
        except PackageNotFoundError:
            continue
        for item in package.files or ():
            if str(item).endswith(".dist-info/licenses/LICENSE"):
                return Path(package.locate_file(item)).parent
    return None



def _help_file() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "docs", "de", "HILFE.md")


def help_topics(lang="de") -> dict:
    ""
    import re
    out = {}
    try:
        from . import glossary
        for e in glossary.GLOSSARY:
            for n in [e["key"], e["de_name"], e["en_name"]] + e["aliases"]:
                out.setdefault(n.replace("&", "").rstrip(".").strip(), e[f"{lang}_short"])
    except Exception:  # noqa: BLE001 - Hilfe darf das Programm nie stoeren
        pass
    if lang == "en":
        actions = {
            "Links": "Align left edges", "Mitte ↔": "Center horizontally",
            "Rechts": "Align right edges", "Oben": "Align top edges",
            "Mitte ↕": "Center vertically", "Unten": "Align bottom edges",
            "Mitten": "Align centers", "Verteilen ↔": "Distribute horizontally",
            "Verteilen ↕": "Distribute vertically", "Abstand ↔": "Equal horizontal gaps",
            "Abstand ↕": "Equal vertical gaps",
            "Rotary / Taper Warp": "Use Laser Tools to set up a rotary axis or adapt the drawing to a tapered object.",
        }
        out.update(actions)
        out.update({label: label for label in actions.values() if not label.endswith(".")})
        return out
    out.update(HELP)
    try:
        with open(_help_file(), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return out
    for m in re.finditer(r"^- \*\*(.+?)\*\*:\s*(.+)$", text, flags=re.M):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


# ====================================================================== dialogs
def _no_prompts_env() -> bool:
    import os as _os
    return bool(_os.environ.get("AXOLBEAM_NO_PROMPTS")) or bool(_os.environ.get("PYTEST_CURRENT_TEST"))


class HotkeysDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Edit Hotkeys")
        v = QVBoxLayout(self)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Suchen")
        v.addWidget(self.filter)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Befehl", "Kürzel", "Vorgabe"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 210)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)        # room for the key field, it was cut off
        v.addWidget(self.table)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        v.addWidget(self.msg)
        r = QHBoxLayout()
        for t, fn in (("Zurücksetzen (Zeile)", self.reset_row), ("Alle auf Vorgabe", self.reset_all)):
            b = QPushButton(t)
            b.clicked.connect(lambda _=False, f=fn: f())
            r.addWidget(b)
        r.addStretch(1)
        v.addLayout(r)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.names = win.hotkey_names()
        self.keys = sorted(win.hotkey_actions, key=lambda k: self.names[k].lower())
        self.edits = {}
        for k in self.keys:
            a = win.hotkey_actions[k]
            r_ = self.table.rowCount()
            self.table.insertRow(r_)
            it = QTableWidgetItem(self.names[k])
            it.setData(Qt.UserRole, k)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r_, 0, it)
            e = QKeySequenceEdit(a.shortcut())
            e.keySequenceChanged.connect(self.check)
            self.table.setCellWidget(r_, 1, e)
            d = QTableWidgetItem(QKeySequence(win.hotkey_defaults.get(k, "")).toString(QKeySequence.NativeText))
            d.setFlags(d.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r_, 2, d)
            self.edits[k] = e
        # the key fields are taller than a text row: rows as high as a field, else the text is cut ("Press sho")
        hoch = max((e.sizeHint().height() for e in self.edits.values()), default=0)
        self.table.verticalHeader().setDefaultSectionSize(max(hoch + 16, self.fontMetrics().height() + 22))  # the glass style insets each cell
        self.filter.textChanged.connect(self._filter)
        fit_resize(self, 640, 560)
        self.check()

    def _filter(self, t):
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            self.table.setRowHidden(r, t.lower() not in f"{it.text()} {it.data(Qt.UserRole)}".lower())

    def conflicts(self) -> dict:
        """Key text -> names: two commands, a fixed shortcut (Alt+W, Pause ...) or a menu mnemonic
        (Alt+letter that opens a menu)."""
        seen = {}
        for k, e in self.edits.items():
            s = e.keySequence().toString()
            if s:
                seen.setdefault(s, []).append(k)
        fixed = self.win.fixed_shortcuts() if hasattr(self.win, "fixed_shortcuts") else {}
        mn = self.win.menu_mnemonics() if hasattr(self.win, "menu_mnemonics") else {}
        out = {}
        for s, ks in seen.items():
            extra = []
            if s in fixed:
                extra.append(_txt("hotkeys.fixed", name=fixed[s]))
            if s.startswith("Alt+") and len(s) == 5 and s[4].upper() in mn:
                extra.append(_txt("hotkeys.menu", name=mn[s[4].upper()]))
            if len(ks) > 1 or extra:
                out[s] = ks + extra
        return out

    def check(self, *_):
        c = self.conflicts()
        self.msg.setText(_txt("hotkeys.double", list="; ".join(
            f"{s}: {', '.join(self.names.get(k, k) for k in ks)}" for s, ks in c.items())) if c else "")
        self.msg.setStyleSheet("color: #ff6060" if c else "")
        return c

    def set_key(self, name, seq):
        self.edits[name].setKeySequence(QKeySequence(seq))

    def reset_row(self):
        r = self.table.currentRow()
        if r >= 0:
            k = self.table.item(r, 0).data(Qt.UserRole)
            self.set_key(k, self.win.hotkey_defaults.get(k, ""))

    def reset_all(self):
        for k in self.keys:
            self.set_key(k, self.win.hotkey_defaults.get(k, ""))

    def _ok(self):
        c = self.check()
        if c:
            if _no_prompts() or QMessageBox.question(
                    self, "Edit Hotkeys", "Es gibt doppelt belegte Kürzel. Trotzdem übernehmen?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
        self.win.apply_hotkeys({k: e.keySequence().toString() for k, e in self.edits.items()})
        self.accept()
        return True


class SettingsDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Settings")
        v = QVBoxLayout(self)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        self.w = {}
        self._forms = {}
        P = win.prefs

        from .texts import t

        def page(title, rows):
            from .settings_tips import PAGE_HINTS
            w = QWidget()
            f = QFormLayout(w)
            hint = PAGE_HINTS.get(title)
            if hint:
                from . import i18n_de
                from .tips import tip
                hl = QLabel(hint[0])
                hl.setWordWrap(True)
                tip(hl, hint[0], hint[1])
                hl.setText(i18n_de.de(hint[0]) if i18n_de.LANGUAGE == "de" else hint[0])
                f.addRow(hl)
            for key, label, kind, *rng in rows:
                label = t(label)                            # texts by key: axolbeam/lang/<code>.json
                val = P.get(key, PREFS[key])
                if kind == "bool":
                    e = QCheckBox(label)
                    e.setChecked(bool(val))
                    f.addRow(e)
                elif kind == "int":
                    e = QSpinBox()
                    e.setRange(*rng[0])
                    e.setValue(int(val))
                    f.addRow(label, e)
                elif kind == "float":
                    e = ExactSpin()
                    e.setRange(*rng[0])
                    e.setDecimals(3, fine=True)     # curve tolerance and the like
                    e.setValue(float(val))
                    f.addRow(label, e)
                else:
                    e = QComboBox()
                    for k, name in rng[0]:
                        e.addItem(t(name), k)
                    e.setCurrentIndex(max(0, e.findData(val)))
                    f.addRow(label, e)
                if key in LATER:
                    e.setEnabled(False)
                    e.setToolTip(LATER[key])
                self.w[key] = e
                self._forms[key] = f
            self.tabs.addTab(w, t("settings.page." + title.lower().replace(" / ", "_").replace(" ", "_")))

        page("Editor", [
            ("autosave_min", "settings.autosave_min", "int", (0, 120)),
            ("cut_selected_default", "settings.cut_selected_default", "bool"),
            ("use_sel_origin_default", "settings.use_sel_origin_default", "bool"),
            ("ignore_oob", "settings.ignore_oob", "bool"),
            ("start_no_focus", "settings.start_no_focus", "bool"),
            ("invert_wheel", "settings.invert_wheel", "bool"),
            ("save_job_log", "settings.save_job_log", "bool"),
            ("marks_answer", "settings.marks_answer", "combo",
             (("ask", "settings.marks_answer.ask"), ("yes", "settings.marks_answer.yes"), ("no", "settings.marks_answer.no"))),
            ("return_to_select", "settings.return_to_select", "bool"),
            ("system_clipboard", "settings.system_clipboard", "bool")])
        page("Units and Grids", [
            ("click_px", "settings.click_px", "int", (1, 50)),
            ("grid_contrast", "settings.grid_contrast", "int", (0, 100)),
            ("grid_snap", "settings.grid_snap", "float", (0.01, 100)),
            ("snap_px", "settings.snap_px", "int", (1, 100)),
            ("nudge_step", "settings.nudge_step", "float", (0.01, 100)),
            ("snap_objects", "settings.snap_objects", "bool"),
            ("snap_grid", "settings.snap_grid", "bool"),
            ("grid_spacing", "settings.grid_spacing", "float", (0.1, 500))])
        page("Display", [
            ("cursor_size", "settings.cursor_size", "int", (8, 64)),
            ("curve_quality", "settings.curve_quality", "float", (0.005, 1)),
            ("antialias", "settings.antialias", "bool"),
            ("font_size", "settings.font_size", "int", (6, 20)),
            ("icon_size", "settings.icon_size", "int", (16, 48)),
            ("center_cross", "settings.center_cross", "bool"),
            ("line_cursor", "settings.line_cursor", "bool"),
            ("palette_labels", "settings.palette_labels", "bool")])
        page("Import / Export", [
            ("group_imported", "settings.group_imported", "bool"),
            ("select_imported", "settings.select_imported", "bool"),
            ("center_imported", "settings.center_imported", "bool"),
            ("import_tool_layers", "settings.import_tool_layers", "bool"),
            ("dxf_units", "settings.dxf_units", "combo", (("mm", "settings.dxf_units.mm"), ("in", "settings.dxf_units.in"))),
            ("dxf_close_tol", "settings.dxf_close_tol", "float", (0, 5)),
            ("dxf_export_arcs", "settings.dxf_export_arcs", "bool"),
            ("svg_dpi", "settings.svg_dpi", "combo", ((96, "settings.svg_dpi.96"), (72, "settings.svg_dpi.72"))),
            ("curve_tol", "settings.curve_tol", "float", (0.001, 1))])
        from .settings_tips import apply_settings_tips
        apply_settings_tips(self)
        cam = QWidget()
        f = QFormLayout(cam)
        b = QPushButton("Kamera-Einstellungen öffnen...")
        b.clicked.connect(lambda: win.camera_panel.settings_dialog())
        f.addRow(QLabel("Standard-Overlaybild, Vorschauqualität, Zeitraffer, Stream-Server und "
                        "Parkposition stehen in den Kamera-Einstellungen."))
        f.addRow(b)
        self.tabs.addTab(cam, t("settings.page.camera"))
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def values(self) -> dict:
        out = {}
        for k, e in self.w.items():
            if isinstance(e, QCheckBox):
                out[k] = e.isChecked()
            elif isinstance(e, QComboBox):
                out[k] = e.currentData()
            else:
                out[k] = e.value()
        return out

    def _ok(self):
        self.win.apply_prefs(self.values())
        self.accept()


class NotesDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Notes")
        v = QVBoxLayout(self)
        self.text = QPlainTextEdit(win.doc.notes)
        v.addWidget(self.text)
        self.show_on_load = QCheckBox("Beim Öffnen anzeigen")
        self.show_on_load.setChecked(win.doc.notes_show)
        v.addWidget(self.show_on_load)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        fit_resize(self, 480, 360)

    def _ok(self):
        if (self.text.toPlainText(), self.show_on_load.isChecked()) != (self.win.doc.notes, self.win.doc.notes_show):
            self.win.snapshot("Notes")
            self.win.doc.notes = self.text.toPlainText()
            self.win.doc.notes_show = self.show_on_load.isChecked()
        self.accept()


# ====================================================================== panels
def _panel_button(key: str, fn) -> QPushButton:
    b = _tx_bind(_tx_bind(QPushButton(), key), key + ".tip", "toolTip")
    b.clicked.connect(lambda _=False: fn())
    return b


class ArtLibraryPanel(QWidget):
    ""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.path = os.path.join(config_dir(), "art_library.lwart")
        self.items: list[dict] = []
        v = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setIconSize(QSize(48, 48))
        self.list.itemDoubleClicked.connect(lambda *_: self.insert())
        self.list.currentRowChanged.connect(lambda *_: self._enable())
        from .tools12_ui import _FlowBox
        self.empty_hint = bind(QLabel(), "art.empty")
        self.empty_hint.setMinimumWidth(240)
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setObjectName("soft")
        v.addWidget(self.empty_hint)
        v.addWidget(self.list, 1)
        box = _FlowBox()
        self.buttons = {}
        for key, fn in (("add", self.add_selection), ("insert", self.insert), ("delete", self.remove),
                        ("import", self.import_lbart), ("open", self.load_dialog), ("save_as", self.save_as)):
            b = self.buttons[key] = bind(QPushButton(), f"art.{key}")
            b.clicked.connect(lambda _=False, f=fn: f())
            box.add(b)
        for key, tip in (("import", "art.import_tip"), ("add", "art.add.tip"), ("insert", "art.insert.tip")):
            bind(self.buttons[key], tip, "toolTip")
        v.addWidget(box)
        self.load(self.path)

    def load(self, path):
        """Read a library file. A damaged one changes nothing: the next "Add" would write over it."""
        items = []
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    items = json.load(f)["items"]
                for it in items:
                    _ = it["name"], it["shapes"]
            except (OSError, ValueError, KeyError, TypeError):
                self._say(_txt("art.unreadable", file=os.path.basename(path)))
                if path == self.path and not self.items:           # the own file at the start: keep it aside
                    try:
                        os.replace(path, path + ".defekt")
                    except OSError:
                        pass
                    self.refresh()
                return False
        self.items = items
        self.path = path
        self.refresh()
        return True

    def _say(self, text):
        if hasattr(self.win, "status_state_text"):
            self.win.status_state_text(text)

    def _enable(self):
        on = 0 <= self.list.currentRow() < len(self.items)
        for key in ("insert", "delete"):
            self.buttons[key].setEnabled(on)

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"format": "axolbeam-art", "items": self.items}, f, indent=1)

    def refresh(self):
        self.list.clear()
        for it in self.items:
            self.list.addItem(QListWidgetItem(_thumb(it["shapes"]), it["name"]))
        self.empty_hint.setVisible(not self.items)
        self._enable()

    def add_selection(self, name: str | None = None):
        from dataclasses import asdict
        sel = self.win.canvas.selected_shapes()
        if not sel:
            self._say(_txt("art.nothing_selected"))
            return
        if name is None:
            fresh = _txt("art.fresh", n=len(self.items) + 1)
            if _no_prompts():
                name = fresh
            else:
                name, ok = QInputDialog.getText(self, _txt("art.title"), _txt("art.name"), text=fresh)
                if not ok:
                    return
        self.items.append({"name": name, "shapes": [asdict(s) for s in sel]})
        self.save()
        self.refresh()

    def insert(self, row: int | None = None):
        row = self.list.currentRow() if row is None else row
        if not 0 <= row < len(self.items):
            return
        d = Document()
        d.shapes = Document._shapes_from(self.items[row]["shapes"])
        self.win.insert_shapes(d.shapes, f"Formenbibliothek: {self.items[row]['name']}")

    def remove(self):
        from .confirm import ask_delete
        r = self.list.currentRow()
        if 0 <= r < len(self.items) and ask_delete(self, self.items[r]["name"]):
            del self.items[r]
            self.save()
            self.refresh()

    def import_lbart(self, path: str | None = None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, _txt("art.title"), "", "LightBurn (*.lbart)")
            if not path:
                return 0
        n = 0
        try:
            entries = read_lbart(path)
        except Exception as e:           # broken or foreign file: a message, no traceback (M-15)
            msg = _txt("art.unreadable", file=os.path.basename(path)) + f"\n{e}"
            if hasattr(self.win, "status_state_text"):
                self.win.status_state_text(msg.replace("\n", " "))
            if not _no_prompts():
                QMessageBox.warning(self, _txt("art.title"), msg)
            return 0
        for name, shapes in entries:
            from dataclasses import asdict
            self.items.append({"name": name, "shapes": [asdict(s) for s in shapes]})
            n += 1
        self.save()
        self.refresh()
        return n

    def load_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, _txt("art.title"), config_dir(), "AxolBeam Art (*.lwart)")
        if p:
            self.load(p)

    def save_as(self):
        p, _ = QFileDialog.getSaveFileName(self, _txt("art.title"), self.path, "AxolBeam Art (*.lwart)")
        if p:
            self.path = p
            self.save()


def read_lbart(path: str):
    ""
    import xml.etree.ElementTree as ET
    from ..core.lbrn import _shapes
    root = ET.parse(path).getroot()
    out = []
    parent = {c: p for p in root.iter() for c in p}

    def inside_shape(el):              # <Children> of a group shape is part of that shape (M-15)
        p = parent.get(el)
        while p is not None:
            if p.tag == "Shape":
                return True
            p = parent.get(p)
        return False
    entries = [el for el in root.iter() if el is not root and el.tag != "Shape" and not inside_shape(el)
               and any(c.tag == "Shape" for c in el)]
    if not entries and any(c.tag == "Shape" for c in root):
        entries = [root]
    for i, el in enumerate(entries):
        shapes: list[Shape] = []
        _shapes(el, (1, 0, 0, 1, 0, 0), shapes, (), {})
        if shapes:
            out.append((el.get("Name") or el.get("Title") or el.get("name") or f"Eintrag {i + 1}", shapes))
    return out


def _thumb(shape_dicts, size=48):
    from PySide6.QtGui import QIcon, QPixmap
    from ..core.export import shape_subpaths
    shapes = Document._shapes_from(shape_dicts)
    d = Document()
    d.shapes = shapes
    b = d.bounds()
    img = QPixmap(size, size)
    img.fill(QColor("#202020"))
    if b:
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#e0e0e0"), 1))
        w, h = max(b[2] - b[0], 1e-6), max(b[3] - b[1], 1e-6)
        k = (size - 6) / max(w, h)
        for s in shapes:
            if s.kind == "bitmap":
                continue
            for sp in shape_subpaths(s, world=True):
                pts = [sp["start"]] + [seg[-2:] for seg in sp["segs"]]
                if sp.get("closed"):
                    pts.append(sp["start"])
                for a, c in zip(pts, pts[1:]):
                    p.drawLine(QPointF(3 + (a[0] - b[0]) * k, size - 3 - (a[1] - b[1]) * k),
                               QPointF(3 + (c[0] - b[0]) * k, size - 3 - (c[1] - b[1]) * k))
        p.end()
    return QIcon(img)


class PagesPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        v = QVBoxLayout(self)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.currentChanged.connect(self._switch)
        v.addWidget(self.tabs)
        r = QHBoxLayout()
        for key, fn in (("pages.new", lambda: self.win.page_add(False)), ("pages.copy", lambda: self.win.page_add(True)),
                        ("pages.remove", lambda: self.win.page_remove(self.win.doc.page)), ("pages.rename", self.rename)):
            r.addWidget(_panel_button(key, fn))
        v.addLayout(r)
        v.addStretch(1)
        self.refresh()
        _tx_change(self, self.refresh)

    def refresh(self):
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for n in self.win.doc.page_names():
            self.tabs.addTab(self.shown(n))
        self.tabs.setCurrentIndex(self.win.doc.page)
        self.tabs.blockSignals(False)

    @staticmethod
    def shown(name: str) -> str:
        """The given names ("Page 1", as in the file) in the language of the window; own names stay."""
        kind, _, no = name.partition(" ")
        return _tx("pages.given", n=no) if kind == "Page" and no.isdigit() else name

    def _switch(self, i):
        if i >= 0 and i != self.win.doc.page:
            self.win.page_switch(i)

    def rename(self):
        i = self.win.doc.page
        old = self.shown(self.win.doc.page_names()[i])
        name, ok = QInputDialog.getText(self, _tx("pages.rename"), _tx("art.name"), text=old)
        if ok and name.strip() and name.strip() != old:
            self.win.page_rename(i, name)


class CameraPrintCutPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        v = QVBoxLayout(self)
        text = _tx_bind(QLabel(), "campc.text")
        text.setWordWrap(True)
        v.addWidget(text)
        for key, fn in (("campc.window", lambda: win.print_cut_dialog()), ("campc.find", self.run)):
            v.addWidget(_panel_button(key, fn))
        self._found_for = None                  # the drawing the result on show belongs to
        self._done = False                      # the card says that the drawing is aligned
        self._was_aligned = False               # an alignment was there when the search began
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        v.addWidget(self.msg)
        self.b_accept = _panel_button("campc.accept", self.accept)
        self.b_accept.hide()                    # only with a result
        v.addWidget(self.b_accept)
        v.addStretch(1)

    def run(self):
        """Find both marks beside the window and show what came out. Aligning is the click after that."""
        from .texts import t
        self._found_for = None
        self.b_accept.hide()
        self._was_aligned = bool(self.win.print_cut.get("xform"))       # the search takes it back
        msg = self.win.camera_print_cut(done=self._found)
        self.msg.setText(msg or t("printcut.camera.busy"))

    def _found(self, msg: str, ok: bool):
        if ok:
            from ..core import tools12 as T
            pc = self.win.print_cut
            fit = T.alignment_report(*(pc[k] for k in ("doc_a", "doc_b", "real_a", "real_b")))
            doc, real = fit["doc_length"], fit["real_length"]
            num = lambda v: f"{v:.1f}".replace(".", _tx("number.point"))   # noqa: E731
            msg = _tx("campc.good" if abs(real - doc) <= max(0.5, 0.005 * doc) else "campc.off", doc=num(doc), real=num(real))
            if self._was_aligned:
                msg += " " + _tx("printcut.camera.unaligned")
            self._found_for = self._key()
        self.msg.setText(msg)
        self.b_accept.setVisible(ok)

    def _key(self):
        pc = self.win.print_cut
        return self.win.drawing_key(), tuple(pc.get(k) for k in ("doc_a", "doc_b", "real_a", "real_b"))

    def accept(self):
        self.b_accept.hide()
        if self._found_for is None or self._key() != self._found_for:      # edited, another page, other marks since
            self.msg.setText(_tx("printcut.camera.changed"))
            return
        try:
            self.win.print_cut_align()
        except ValueError as e:
            self.msg.setText(str(e))
            return
        self.aligned()

    def aligned(self) -> None:
        """The drawing is aligned, by this card or in another window: whatever stood here before is out of date."""
        self.b_accept.hide()
        self.msg.setText(_tx("campc.done"))
        self._done = True

    def alignment_gone(self, text: str) -> None:
        """The alignment was taken back elsewhere (another window, another drawing): this card no longer says it is there."""
        if self._done:
            self._done = False
            self.msg.setText(text)


class VariableTextPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        v = QVBoxLayout(self)
        from .tools12_ui import _FlowBox
        self.info = QLabel()
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        box = _FlowBox()
        for key, fn in (("varpanel.open", lambda: win.var_text_window()), ("var.prev", self._prev), ("var.next", self._next),
                        ("var.reset", lambda: (win.reset_vartext(), self.refresh()))):
            b = _tx_bind(QPushButton(), key)
            b.clicked.connect(lambda _=False, f=fn: f())
            box.add(b)
        v.addWidget(box)
        v.addStretch(1)
        self.refresh()

    def refresh(self):
        vt = getattr(self.win, "vartext", None)
        if vt is not None:
            _tx_bind(self.info, "varpanel.info", now=vt.current, first=vt.start, last=vt.end, step=vt.step)

    def _next(self):
        self.win.advance_vartext(1)
        self.refresh()

    def _prev(self):
        self.win.advance_vartext(-1)
        self.refresh()


class FileListPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        from .small_tools_ui import empty_label
        self.win = win
        v = QVBoxLayout(self)
        self.empty = empty_label("files.empty")
        v.addWidget(self.empty)
        self.list = QListWidget()
        v.addWidget(self.list, 1)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        v.addWidget(self.msg)
        v.addWidget(_panel_button("files.refresh", self.refresh))

    def refresh(self):
        from .code_ui import core_text
        from .small_tools_ui import fill_files
        self.msg.setText(core_text(fill_files(self.win, self.list)))
        self.empty.setVisible(self.list.count() == 0)


# ====================================================================== drop filter
class _DropFilter(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t in (QEvent.DragEnter, QEvent.DragMove) and ev.mimeData().hasUrls():
            ev.acceptProposedAction()
            return True
        if t == QEvent.Drop and ev.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
            self.win.drop_files(paths)
            ev.acceptProposedAction()
            return True
        return False


# ====================================================================== mixin
class UiMixin:
    # ---------------------------------------------------------------- set-up
    def _init_ui14(self):
        self.prefs = dict(PREFS)
        raw = self.settings.value("prefs_json", "")
        if raw:
            try:
                saved = _without_gone(json.loads(raw))


                if not saved.get("nudge_step_v2"):
                    saved.pop("nudge_step", None)
                self.prefs.update(saved)
            except ValueError:
                pass
        self.prefs["nudge_step_v2"] = True
        self.language = self.settings.value("language", os.environ.get("AXOLBEAM_LANG", "en"))
        self.log = logging.getLogger("axolbeam")
        try:                                    # clicks, windows and messages go to the running record
            from . import trace
            from PySide6.QtWidgets import QApplication as _QA
            trace.install(_QA.instance())
        except Exception:  # noqa: BLE001
            pass
        self._sys_clip_svg = None

    def _build_ui14(self):
        """After all menus and panels exist."""
        m = self.menuBar()
        menus = {a.text(): a.menu() for a in m.actions() if a.menu()}
        fm, em, vm = menus["&File"], menus["&Edit"], menus["&Window"]
        self._file_menu_extras(fm)
        em.addSeparator()
        em.addAction(self._act("Settings...", self.settings_dialog))
        em.addAction(self._act("Edit Hotkeys...", self.hotkeys_dialog))
        self._window_menu_extras(vm)
        lm = m.addMenu("&Language")
        grp = QActionGroup(self)
        from . import texts
        codes = [c for c in ("en", "de") if c in texts.languages()] + [c for c in texts.languages() if c not in ("en", "de")]
        for code, label in ((c, texts.t("language.name", c)) for c in codes):     # one file in axolbeam/lang = one entry
            a = QAction(label, self, checkable=True)
            a.setChecked(code == self.language)
            a.triggered.connect(lambda _=False, c=code: self.set_language(c))
            grp.addAction(a)
            lm.addAction(a)
        # everything the console shows also goes to the logger "axolbeam" (the always-on history of
        # core/diagnose.py listens there when the program was started normally)
        if not getattr(self.console, "_history", False):
            _orig = self.console.write

            def _write(text, kind="", _o=_orig):
                _o(text, kind)
                self.log.info(f"[{kind or 'info'}] {text}")
            self.console.write = _write
            self.console._history = True
        hm = m.addMenu("&Help")
        hm.addAction(self._act("About AxolBeam", self.about))
        hm.addAction(self._act("Quick Help and Notes", self.quick_help, "F1"))
        hm.addAction(self._act("Glossary", self.open_glossary))
        hm.addAction(self._act("Online Documentation", self.open_docs))
        hm.addSeparator()
        from .community_ui import open_report
        from .texts import bind as bind_action
        hm.addAction(bind_action(self._act("", lambda: open_report(self)), "feedback.title"))
        hm.addAction(self._act("Generate Support Data", lambda: self.support_data()))
        hm.addAction(self._act("Updates and License", self.updates_info))
        self._status_extras()
        if hasattr(self, "_lightburn_layout"):
            self._lightburn_layout()
        self._collect_hotkeys()
        self._apply_saved_hotkeys()
        self.apply_prefs(self.prefs, save=False)
        self.set_language(self.language, persist=False)
        self._fix_mnemonics()
        # drag and drop
        self.setAcceptDrops(True)
        self._drop = _DropFilter(self)
        self.canvas.viewport().setAcceptDrops(True)
        self.canvas.viewport().installEventFilter(self._drop)
        self.installEventFilter(self._drop)
        # Paste follows the system clipboard (another program copies, our own Copy)
        QApplication.clipboard().dataChanged.connect(self._clip_changed)
        # auto-save
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self.autosave_now)
        self._set_autosave_interval()
        self.settings.remove("watch_folder")    # the watched folder of older versions no longer exists
        # window layout: default first, then the saved one
        self._default_state = self.saveState(LAYOUT_VERSION)
        self._restore_layout()
        for tb in self.findChildren(QToolBar):
            tb.visibilityChanged.connect(self._fit_bars_soon)      # e.g. the text bar comes and goes
        self._autosave_claim()              # own backup file, locked while this window runs
        QTimer.singleShot(0, self.check_recovery)
        if not _no_prompts_env() and not hasattr(QApplication.instance(), "_hang_timer"):
            from .app import _hang_watchdog           # stalls of 2 s and more leave their stack in ~/AxolBeam_freeze.log
            _hang_watchdog(QApplication.instance())

    # ---------------------------------------------------------------- File menu
    def _file_menu_extras(self, fm):
        acts = fm.actions()
        first_sep = next((a for a in acts if a.isSeparator()), None)
        exit_a = next(a for a in acts if a.text() == "Exit")
        self.recent_menu = QMenu("Recent Projects", self)
        self.template_menu = QMenu("New from Template", self)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.template_menu.aboutToShow.connect(self._fill_templates)
        a_win = self._act("New Window", self.new_window)
        _tip(a_win, "Opens a second AxolBeam window, for example to compare two projects.",
             "Öffnet ein zweites AxolBeam-Fenster, zum Beispiel um zwei Projekte zu vergleichen.")
        fm.insertAction(first_sep, a_win)
        fm.insertMenu(first_sep, self.template_menu)
        fm.insertMenu(first_sep, self.recent_menu)
        fm.insertAction(exit_a, self._act("Show Notes", self.show_notes, "Ctrl+Alt+N"))
        fm.insertAction(exit_a, self._act("Save As Template...", self.save_template))
        a_pkg = self._act("Save Package...", self.save_package)
        _tip(a_pkg, "Packs the project with its images and fonts into one file you can pass on. A bundle (below) "
                    "packs your settings, materials and devices instead.",
             "Packt das Projekt mit Bildern und Schriften in eine Datei zum Weitergeben. Ein Bundle (unten) packt "
             "stattdessen deine Einstellungen, Materialien und Geräte.")
        fm.insertAction(exit_a, a_pkg)
        fm.insertSeparator(exit_a)
        fm.insertAction(exit_a, self._act("Print (Black Only)", lambda: self.print_doc(False), "Ctrl+P"))
        fm.insertAction(exit_a, self._act("Print (Keep Colors)", lambda: self.print_doc(True), "Ctrl+Shift+P"))
        fm.insertSeparator(exit_a)
        bm = QMenu("Bundle", self)
        a_bx = self._act("Export Bundle...", self.save_bundle)
        _tip(a_bx, "Packs your settings, materials and devices into one file, for example to move them to another PC.",
             "Packt deine Einstellungen, Materialien und Geräte in eine Datei, zum Beispiel für einen anderen PC.")
        bm.addAction(a_bx)
        bm.addAction(self._act("Import Bundle...", self.import_bundle))
        a_br = self._act("Restore Automatic Backup...", self.restore_auto_backup)
        _tip(a_br, "AxolBeam saves all settings once a day and before every bundle import (the last 14 are kept). "
                   "Pick one here to go back to it.",
             "AxolBeam sichert einmal am Tag und vor jedem Bundle-Import alle Einstellungen (die letzten 14 bleiben). "
             "Hier holst du eine davon zurück.")
        bm.addAction(a_br)
        fm.insertMenu(exit_a, bm)
        fm.insertSeparator(exit_a)

    # recent
    def recent_files(self) -> list[str]:
        v = self.settings.value("recent", [])
        if isinstance(v, str):
            v = [v] if v else []
        return [p for p in (v or []) if p]

    def add_recent(self, p: str):
        if not p:
            return
        p = os.path.abspath(p)
        r = [x for x in self.recent_files() if os.path.normcase(x) != os.path.normcase(p)]
        r.insert(0, p)
        self.settings.setValue("recent", r[:RECENT_MAX])

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self.recent_files():
            a = self.recent_menu.addAction(os.path.basename(p))
            a.setToolTip(p)
            a.setEnabled(os.path.exists(p))
            a.triggered.connect(lambda _=False, p=p: self.maybe_save() and self.open_path(p))
        if not self.recent_files():
            self.recent_menu.addAction("(No recent projects)" if self.language == "en" else "(Keine letzten Projekte)").setEnabled(False)

    # templates
    def templates_dir(self) -> str:
        d = os.path.join(config_dir(), "templates")
        os.makedirs(d, exist_ok=True)
        return d

    def save_template(self, name: str | None = None) -> str | None:
        if name is None:
            if _no_prompts():
                return None
            name, ok = QInputDialog.getText(self, "Save As Template", "Name der Vorlage")
            if not ok or not name.strip():
                return None
        p = os.path.join(self.templates_dir(), "".join(c for c in name if c not in '\\/:*?"<>|') + ".axb")
        self.doc.save(p)
        return p

    def _fill_templates(self):
        self.template_menu.clear()
        names = sorted(n for n in os.listdir(self.templates_dir()) if n.lower().endswith((".axb", ".lwk")))
        for n in names:
            self.template_menu.addAction(os.path.splitext(n)[0]).triggered.connect(
                lambda _=False, n=n: self.new_from_template(os.path.join(self.templates_dir(), n)))
        if not names:
            self.template_menu.addAction("(No templates)" if self.language == "en" else "(Keine Vorlagen)").setEnabled(False)

    def new_from_template(self, p: str):
        if not self.maybe_save():
            return
        self.open_path(p)
        self.path = None              # a template is never overwritten by Save
        self._title_name = None
        self.setWindowTitle("AxolBeam - Unbenannt")

    def save_package(self, path: str | None = None):
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, _txt("filedlg.save_package"), self.settings.value("lastdir", ""),
                                                  "AxolBeam-Paket (*.lwpkg)")
            if not path:
                return 0
        if not path.lower().endswith(".lwpkg"):
            path += ".lwpkg"
        from ..core.formats import save_package
        n = save_package(self.doc, path)
        self.status_state_text(f"Paket gespeichert ({n} Texte als Pfade)")
        return n

    def new_window(self):
        return subprocess.Popen([sys.executable, "-m", "axolbeam.gui.app"],
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def show_notes(self):
        dlg = NotesDialog(self)
        if _no_prompts():
            return dlg
        dlg.exec()
        return dlg

    # print
    def render_page(self, painter: QPainter, target: QRectF, keep_colors: bool, shapes=None, region=None):
        """The work area 1:1 (millimetres) into target; black hairlines or layer colours.
        shapes / region (x0, y0, x1, y1 in mm): only these shapes, only this part of the page."""
        from ..core.document import PALETTE
        from ..core.export import shape_subpaths
        x0, y0, x1, y1 = region or (0.0, 0.0, self.doc.width, self.doc.height)
        W, H = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
        k = min(target.width() / W, target.height() / H)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        target = QRectF(target.left() - x0 * k, target.top() - (self.doc.height - y1) * k, target.width(),
                        target.height())
        H = self.doc.height
        for s in (self.doc.shapes if shapes is None else shapes):
            if s.kind == "bitmap" or not self.doc.layer(s.layer).output:
                continue
            col = QColor(PALETTE[s.layer % len(PALETTE)]) if keep_colors else QColor("black")
            painter.setPen(QPen(col, 0))
            for sp in shape_subpaths(s, world=True):
                from ..core.curves import flatten
                pts, _ = flatten(sp, 0.05)
                if sp.get("closed") and pts and tuple(pts[0]) != tuple(pts[-1]):
                    pts = list(pts) + [pts[0]]
                for a, b in zip(pts, pts[1:]):
                    painter.drawLine(QPointF(target.left() + a[0] * k, target.top() + (H - a[1]) * k),
                                     QPointF(target.left() + b[0] * k, target.top() + (H - b[1]) * k))
        painter.restore()
        return k

    def print_doc(self, keep_colors: bool, printer=None):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        if printer is None:
            printer = QPrinter(QPrinter.HighResolution)
            if _no_prompts() or QPrintDialog(printer, self).exec() != QDialog.Accepted:
                return None
        p = QPainter(printer)
        page = printer.pageRect(QPrinter.DevicePixel) if hasattr(printer, "pageRect") else None
        dpi = printer.resolution()
        mm = dpi / 25.4                      # 1:1, true size
        target = QRectF(0, 0, self.doc.width * mm, self.doc.height * mm)
        self.render_page(p, target, keep_colors)
        p.end()
        return printer

    # bundles (all settings in one file)
    def _init_ui14_prefs_reload(self):
        raw = self.settings.value("prefs_json", "")
        # not put into self.prefs first: apply_prefs() compares with it to see which default is a new one
        self.apply_prefs(_without_gone(json.loads(raw)) if raw else self.prefs, save=False)
        self._apply_saved_hotkeys()
        self._fix_mnemonics()

    BUNDLE_FILES = ("device.json", "macros.json", "cameras.json", "positions.json", "rotary.json",
                    "material_library.lwlib", "art_library.lwart", "user_tools.json", "material_test_presets.json",
                    "layer_defaults.json", "pi.json")
    BUNDLE_DIRS = ("devices", "templates", "machine_backups")
    AUTO_BACKUPS = 14

    @staticmethod
    def _bundle_state(name: str) -> bool:
        """The setup assistant's state files (one per laser) belong to a bundle too."""
        return name.startswith("setup_state") and name.endswith(".json") and "/" not in name and "\\" not in name

    def auto_backup_dir(self) -> str:
        return os.path.join(config_dir(), "backups")

    def auto_backup(self, tag: str = "") -> str:
        """All settings into the backups folder: once a day (tag ""), or always with a tag such as
        "vor-import". Keeps the newest AUTO_BACKUPS files. Returns the file ("" = nothing written)."""
        try:
            d = self.auto_backup_dir()
            os.makedirs(d, exist_ok=True)
            now = _dt.datetime.now()
            name = "axolbeam_" + (now.strftime("%Y-%m-%d_%H%M%S_") + tag if tag else now.strftime("%Y-%m-%d"))
            path = os.path.join(d, name + ".lwbundle")
            if not tag and os.path.exists(path):
                return ""
            tmp = path + ".tmp"
            self.export_bundle(tmp)
            os.replace(tmp, path)
            old = sorted((n for n in os.listdir(d) if n.endswith(".lwbundle")),
                         key=lambda n: os.path.getmtime(os.path.join(d, n)))
            for n in old[:-self.AUTO_BACKUPS]:
                os.remove(os.path.join(d, n))
            return path
        except Exception:  # noqa: BLE001 - a failed backup must never stop the program
            logging.getLogger("axolbeam").exception("automatic backup failed")
            return ""

    def restore_auto_backup(self):
        d = self.auto_backup_dir()
        if not os.path.isdir(d) or not any(n.endswith(".lwbundle") for n in os.listdir(d)):
            QMessageBox.information(self, "Automatische Sicherung", "Es gibt noch keine automatische Sicherung.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Automatische Sicherung zurückholen", d,
                                              "AxolBeam-Bundle (*.lwbundle)")
        if not path:
            return
        if QMessageBox.question(self, "Automatische Sicherung zurückholen",
                                "Einstellungen, Geräte, Makros, Kameras und Bibliotheken werden durch diese Sicherung "
                                "ersetzt. Der jetzige Stand wird vorher gesichert. Fortfahren?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.import_bundle(path)

    def save_bundle(self):
        """Menu "Alles sichern...": save, then say that the file holds the key to the Raspberry (if there is one)."""
        path = self.export_bundle()
        if not path:
            return
        if os.path.exists(os.path.join(config_dir(), "pi.json")):
            QMessageBox.information(self, _txt("filedlg.export_bundle"), _txt("bundle.saved.pi"))
        else:
            self.status_state_text(_txt("bundle.saved"))

    def export_bundle(self, path: str | None = None):
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, _txt("filedlg.export_bundle"), "axolbeam.lwbundle",
                                                  "AxolBeam-Bundle (*.lwbundle)")
            if not path:
                return
        cfg = config_dir()
        self.settings.sync()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            prefs = {k: self.settings.value(k) for k in self.settings.allKeys()
                     if not k.startswith(("recent", "lastdir", "win/"))}
            z.writestr("preferences.json", json.dumps(prefs, ensure_ascii=False, default=str))
            for n in self.BUNDLE_FILES:
                p = os.path.join(cfg, n)
                if os.path.exists(p):
                    z.write(p, n)
            for n in sorted(os.listdir(cfg)) if os.path.isdir(cfg) else ():
                if self._bundle_state(n):
                    z.write(os.path.join(cfg, n), n)
            for sub in self.BUNDLE_DIRS:
                d = os.path.join(cfg, sub)
                if os.path.isdir(d):
                    for n in os.listdir(d):
                        if os.path.isfile(os.path.join(d, n)):
                            z.write(os.path.join(d, n), f"{sub}/{n}")
        return path

    def import_bundle(self, path: str | None = None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, _txt("filedlg.import_bundle"), "", "AxolBeam-Bundle (*.lwbundle)")
            if not path:
                return
            if QMessageBox.question(self, "Import Bundle", "Einstellungen, Geräte, Makros, Kameras und Bibliotheken "
                                    "werden ersetzt. Der jetzige Stand wird vorher gesichert. Fortfahren?",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        cfg = config_dir()
        self.auto_backup("vor-import")          # the import can be taken back
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n == "preferences.json":
                    for k, v in json.loads(z.read(n)).items():
                        self.settings.setValue(k, v)
                    continue
                norm = os.path.normpath(n)
                if norm.startswith("..") or os.path.isabs(norm) or os.path.splitdrive(norm)[0]:
                    continue


                clean = norm.replace(os.sep, "/")
                if clean != n.replace("\\", "/"):
                    continue                    # a name with "..", "./" or doubled separators is not one of ours
                if (clean in self.BUNDLE_FILES or self._bundle_state(clean)
                        or clean.startswith(tuple(s + "/" for s in self.BUNDLE_DIRS))):
                    dest = os.path.join(cfg, norm)
                    root = os.path.realpath(cfg)
                    if os.path.commonpath([root, os.path.realpath(dest)]) != root:
                        continue                # a link in the folder must not lead outside either
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    with open(dest, "wb") as f:
                        f.write(z.read(n))
        from ..core.device import DeviceProfile
        self.device = DeviceProfile.load()
        self._apply_device()
        self._init_ui14_prefs_reload()
        if hasattr(self, "macros"):
            self.macros.macros = self.macros._load()
            self.macros._build()
        if hasattr(self, "art_panel"):
            self.art_panel.load(self.art_panel.path)

    # drag and drop
    def drop_files(self, paths: list[str]):
        """Dropped files: pictures and drawings are imported (one undo step each). A project
        file opens directly only into an empty, unchanged document; otherwise the user chooses
        Open (asks to save the current document first) or Import (one undo step). Without
        prompts it is imported, never replaces the document (M-02)."""
        for p in paths:
            if not os.path.isfile(p):
                continue
            if not p.lower().endswith((".axb", ".lwk", ".lwpkg", ".lbrn2", ".lbrn")):
                self.import_path(p, ask_project=False)
                continue
            if not self.doc_has_content() and not self.dirty and len(self.doc.pages or []) <= 1:
                self.open_path(p)
                continue
            choice = self.ask_open_or_import(p)
            if choice == "open":
                if self.maybe_save():
                    self.open_path(p)
            elif choice == "import":
                self.import_path(p, ask_project=False)

    def ask_open_or_import(self, p: str) -> str | None:
        """'open', 'import' or None (cancel); without prompts 'import' (keeps the document)."""
        if _no_prompts():
            return "import"
        pages = len(self.doc.pages or []) or 1
        box = QMessageBox(QMessageBox.Question, "Projekt ablegen",
                          f"{os.path.basename(p)} ist eine Projektdatei.\n\nÖffnen ersetzt das ganze Dokument"
                          f"{f' ({pages} Seiten)' if pages > 1 else ''}, vorher wird nach dem Speichern gefragt. "
                          "Importieren fügt nur die Formen in die aktuelle Seite ein (rückgängig mit Strg+Z).",
                          parent=self)
        b_imp = box.addButton("Importieren", QMessageBox.AcceptRole)
        b_open = box.addButton("Öffnen", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(b_imp)
        box.exec()
        if box.clickedButton() is b_imp:
            return "import"
        if box.clickedButton() is b_open:
            return "open"
        return None

    # system clipboard
    CLIP_MARK = "application/x-axolbeam-shapes"     # set by our own Copy: paste the internal shapes

    def _clip_token(self) -> bytes:
        return f"{os.getpid()}:{id(self)}".encode()

    def sys_clip_copy(self, shapes):
        if not self.prefs.get("system_clipboard", True) or not shapes:
            return
        from ..core.export import svg_text
        d = Document(self.doc.width, self.doc.height)
        d.layers = self.doc.layers
        d.shapes = list(shapes)
        svg = svg_text(d)
        md = QMimeData()
        md.setData("image/svg+xml", svg.encode("utf-8"))
        md.setData(self.CLIP_MARK, self._clip_token())
        md.setText(svg)
        b = d.bounds()
        if b:
            # the picture shows only the copied shapes (M-18), longest side 400 px
            m = max(1.0, 0.03 * max(b[2] - b[0], b[3] - b[1]))
            region = (b[0] - m, b[1] - m, b[2] + m, b[3] + m)
            rw, rh = region[2] - region[0], region[3] - region[1]
            k = 400 / max(rw, rh)
            img = QImage(max(1, round(rw * k)), max(1, round(rh * k)), QImage.Format_ARGB32)
            img.fill(Qt.white)
            p = QPainter(img)
            self.render_page(p, QRectF(0, 0, img.width(), img.height()), True, shapes=d.shapes, region=region)
            p.end()
            md.setImageData(img)
        self._sys_clip_svg = svg
        QApplication.clipboard().setMimeData(md)

    @staticmethod
    def _clip_files(md) -> list[str]:
        """Files on the clipboard: copied in Explorer (URLs) or paths as text, one per line."""
        from ..core.formats import IMPORT_EXT
        from ..core.imageio import IMAGE_EXT
        ok_ext = (".axb", ".lwk", ".lbrn2", ".lbrn") + IMAGE_EXT + IMPORT_EXT
        out = []
        if md.hasUrls():
            out = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        elif md.hasText():
            lines = [ln.strip().strip('"') for ln in md.text().splitlines() if ln.strip()]
            if lines and len(lines) <= 50 and all(len(ln) < 400 for ln in lines):
                out = [ln for ln in lines if os.path.isfile(ln)]
                if len(out) != len(lines):
                    out = []
        return [p for p in out if os.path.isfile(p) and p.lower().endswith(ok_ext)]

    def sys_clip_kind(self) -> str | None:
        """What Paste would take from the system clipboard: 'own' (our last Copy: the internal
        shapes), 'svg', 'image', 'files' (from another program) or None."""
        md = QApplication.clipboard().mimeData()
        if md is None:
            return None
        svg_txt = md.hasText() and md.text().lstrip().startswith(("<svg", "<?xml")) and "<svg" in md.text()
        mine = md.hasFormat(self.CLIP_MARK) and bytes(md.data(self.CLIP_MARK)) == self._clip_token()
        if (mine and self.clipboard) or (self._sys_clip_svg and self.clipboard and (
                (md.hasFormat("image/svg+xml")
                 and bytes(md.data("image/svg+xml")).decode("utf-8", "replace") == self._sys_clip_svg)
                or (svg_txt and md.text() == self._sys_clip_svg))):
            return "own"
        if not self.prefs.get("system_clipboard", True):
            return "image" if md.hasImage() and not self.clipboard else None
        if md.hasFormat("image/svg+xml") or svg_txt:
            return "svg"
        if self._clip_files(md):
            return "files"
        if md.hasImage():
            return "image"
        return None

    def sys_clip_paste(self) -> bool:
        """Something from another program on the clipboard (SVG text or data from Inkscape or a
        browser, a picture, files copied in Explorer or their paths) → import. False when the
        clipboard holds our own copy or nothing usable: then the internal shapes are pasted."""
        kind = self.sys_clip_kind()
        md = QApplication.clipboard().mimeData()
        if kind == "svg":
            if md.hasFormat("image/svg+xml"):
                svg = bytes(md.data("image/svg+xml")).decode("utf-8", "replace")
            else:
                svg = md.text()
            p = os.path.join(tempfile.mkdtemp(prefix="lw_clip_"), "clip.svg")
            with open(p, "w", encoding="utf-8") as f:
                f.write(svg)
            self.import_path(p, ask_project=False)
            return True
        if kind == "files":
            for p in self._clip_files(md):
                self.import_path(p, ask_project=False)
            return True
        if kind == "image":
            return bool(self.paste_image())
        return False

    def _clip_changed(self):
        try:
            self._update_edit_actions()
        except RuntimeError:          # window already gone
            pass

    # ---------------------------------------------------------------- pages and art
    def insert_shapes(self, shapes, label="Insert"):
        if not shapes:
            return
        import uuid
        self.snapshot(label)
        b = Document(shapes=shapes).bounds()
        cx, cy = self.doc.width / 2, self.doc.height / 2
        dx, dy = (cx - (b[0] + b[2]) / 2, cy - (b[1] + b[3]) / 2) if b else (0, 0)
        g = uuid.uuid4().hex[:8] if len(shapes) > 1 else None
        make_own(shapes)
        for s in shapes:
            s.translate(dx, dy)
            if g:
                s.groups = [g] + list(s.groups)
            self.doc.add(s)
        self.canvas.rebuild()
        self.canvas.select_ids([s.id for s in shapes])
        self.layers.refresh()

    def page_switch(self, i: int):
        self.snapshot("Page")
        before = self.doc.page
        self.doc.switch_page(i)
        self._after_page(self.doc.page != before)

    def page_add(self, copy_current: bool):
        self.snapshot("Add Page")
        i = self.doc.add_page(copy_current=copy_current)
        self.doc.switch_page(i)
        self._after_page()

    def page_remove(self, i: int):
        if len(self.doc._page_list()) <= 1:          # fails: no undo step (M-20)
            self.status_state_text("Die letzte Seite kann nicht gelöscht werden")
            return
        js = self.doc.to_json()
        try:
            self.snapshot("Delete Page")
            current = i == self.doc.page
            self.doc.remove_page(i)
        except ValueError as e:
            if self.undo_stack and self.undo_stack[-1][1] == js:
                self.undo_stack.pop()
            self.status_state_text(str(e))
            return
        self._after_page(current)

    def page_rename(self, i: int, name: str):
        name = (name or "").strip()
        pages = self.doc._page_list()
        if not name or not 0 <= i < len(pages) or pages[i]["name"] == name:
            return False
        self.snapshot("Rename Page")                 # undo and star (M-20)
        pages[i]["name"] = name
        if hasattr(self, "pages_panel"):
            self.pages_panel.refresh()
        return True

    def _after_page(self, other: bool = True):
        if other:
            self._reset_alignment()             # another drawing: the marks of the page before mean nothing here
        self.canvas.rebuild()
        self.layers.refresh()
        if hasattr(self, "pages_panel"):
            self.pages_panel.refresh()

    # ---------------------------------------------------------------- Window menu
    def _window_menu_extras(self, vm):
        top = vm.actions()[0] if vm.actions() else None
        vm.insertAction(top, self._act("Reset to Default Layout", self.reset_layout))
        vm.insertSeparator(top)
        self.a_side = self._act("Toggle Side Panels", self.toggle_side_panels, "F12")
        vm.addSeparator()
        vm.addAction(self.a_side)
        # bars as in the reference
        # by their fixed names: a title may be translated or changed already, and then nothing was arranged at all
        fixed = {"main": "Main", "tools": "Tools", "palette": "Colors", "align": "Align", "modes": "Modes",
                 "textoptions": "Text Options"}
        bars = {fixed.get(t.objectName(), t.windowTitle()): t for t in self.findChildren(QToolBar)}
        ren = {"Tools": "Creation Tools", "Colors": "Color Palette", "Align": "Arrange"}
        for old, new in ren.items():
            if old in bars:
                bars[old].setWindowTitle(new)
                bars[new] = bars.pop(old)
        main = bars.get("Main")
        num = QToolBar("Numeric Edits")
        num.setObjectName("numeric")
        if main is not None:
            for a in main.actions():
                if main.widgetForAction(a) is self.numbar:
                    main.removeAction(a)
            num.addWidget(self.numbar)
            self.numbar.show()
        self.insertToolBar(main, num) if False else self.addToolBar(Qt.TopToolBarArea, num)
        bars["Numeric Edits"] = num
        find = self._find_action

        def bar(name, obj, texts, area=Qt.TopToolBarArea):
            tb = QToolBar(name)
            tb.setObjectName(obj)
            for t in texts:
                a = find(t)
                if a is not None:
                    tb.addAction(a)
            self.addToolBar(area, tb)
            bars[name] = tb
            return tb
        bar("Modifiers", "modifiers", ["Weld", "Boolean Union", "Boolean Subtract", "Boolean Intersection",
                                       "Offset Shapes...", "Cut Shapes", "Break Apart"])
        long_ = bar("Arrange (long)", "arrange_long", ["Group", "Ungroup", "Align Left", "Align Right", "Align Top",
                                                       "Align Bottom", "Align Centers", "Distribute Horizontal Centers",
                                                       "Distribute Vertical Centers", "Push Forward", "Push Backward",
                                                       "Push to Front", "Push to Back", "Flip Horizontal",
                                                       "Flip Vertical"])
        long_.hide()
        bar("Docking", "docking", ["Dock Left", "Dock Right", "Dock Up", "Dock Down"]).hide()
        self.toolbars = bars
        vm.addSeparator()
        tbm = vm.addMenu("Toolbars")            # die Leisten sind keine Fenster: eigenes Untermenü
        for name in ("Main", "Numeric Edits", "Creation Tools", "Text Options", "Modifiers", "Arrange",
                     "Arrange (long)", "Color Palette", "Docking", "Modes"):
            if name in bars:
                tbm.addAction(bars[name].toggleViewAction())
        # panels that were missing
        self.art_panel = ArtLibraryPanel(self)
        self.pages_panel = PagesPanel(self)
        self.file_list_panel = FileListPanel(self)
        self.vartext_panel = VariableTextPanel(self)
        self.cam_pc_panel = CameraPrintCutPanel(self)
        for title, w in (("Art Library", self.art_panel), ("Pages", self.pages_panel),
                         ("File List", self.file_list_panel), ("Variable Text", self.vartext_panel),
                         ("Camera Print & Cut", self.cam_pc_panel)):
            d = QDockWidget(title, self)
            d.setObjectName(title)
            d.setWidget(w)
            self.addDockWidget(Qt.RightDockWidgetArea, d)
            d.hide()
        # Window menu lists every panel alphabetically, as in the reference
        docks = sorted(self.findChildren(QDockWidget), key=lambda d: d.windowTitle().lower())
        old = [a for a in vm.actions() if any(a is d.toggleViewAction() for d in docks)]
        for a in old:
            vm.removeAction(a)
        vm.addSeparator()
        for d in docks:
            vm.addAction(d.toggleViewAction())
        self.docks = {d.windowTitle(): d for d in docks}

    def _find_action(self, text):
        for a in self.findChildren(QAction):
            if a.text().replace("&", "") == text:
                return a
        return None

    def reset_layout(self):
        # Qt must not let the window grow for what stands in between, also a maximized one, which nothing brings back: the
        # bar with STOP lay below the edge of the screen (B50). It does not follow its contents until all stands again.
        from . import glas_layout, glas_run, glas_widgets
        # its bar and what it has put away must not get mixed up with the new order; like Esc it stays away for this job
        (glas_run.dismiss if glas_widgets.FootBar.job_running(self) else glas_run.leave)(self)
        self.remember_side_hidden([])
        lay, size = self.layout(), self.size()
        lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        try:
            st = self._glas_state
            st["side"].show_card(glas_layout.CONTROL, True)
            st["cards_host"].widget().reset()               # card windows go home, all open, in their usual order
            self.restoreState(self._default_state, LAYOUT_VERSION)
            self._stand_glas([])
            if st.get("control_dock") is not None:              # folded without a laser, as at the start
                st["control_dock"].follow_connection(self.laser.btn_conn.isChecked())
            lay.activate()
        finally:
            lay.setSizeConstraint(QLayout.SizeConstraint.SetDefaultConstraint)
        if not (self.isMaximized() or self.isFullScreen()):
            self.resize(size)
        st["side"].sync()
        self._fit_bars_soon()

    def _stand_glas(self, names: list):
        """After restoreState, which knows nothing of the cards. names: what F12 has put away."""
        from . import glas_controls, glas_layout
        st = self._glas_state
        # the old docks that the cards replace stay away
        for d in st["old_docks"]:
            d.hide()
        # the icon rows (New, Save, Undo ...) stay as the user left them; only a new layout begins without them
        glas_layout.show_sides(self, names)
        glas_layout._size_control(self)
        glas_controls.refresh_text_bar(self)
        glas_layout.show_stop(self)              # a layout stored without the foot bar must not hide it

    def toggle_side_panels(self):
        from . import glas_layout, glas_run
        if glas_run.active(self):              # while a job runs the only STOP is in the bar on the right: F12 rests
            return
        hidden = self.side_hidden()
        if hidden:
            for d in hidden:
                d.show()
            self.remember_side_hidden([])
        else:
            side = (getattr(self, "_glas_state", None) or {}).get("side")
            keep = side.dock_of(glas_layout.CONTROL) if side is not None and side.needs_control() else None     # laser on, zero run missing
            vis = [d for d in self.findChildren(QDockWidget) if d.isVisible() and d is not keep]
            self.remember_side_hidden(vis)
            for d in vis:
                d.hide()
        side = (getattr(self, "_glas_state", None) or {}).get("side")
        if side is not None:
            side.sync()

    def side_hidden(self) -> list:
        """What F12 has put away and what still exists: a card window is deleted when its card goes back or is closed."""
        from shiboken6 import isValid
        return [d for d in getattr(self, "_side_hidden", None) or [] if isValid(d)]

    def remember_side_hidden(self, docks: list):
        """What F12 has put away. Kept over a restart: F12 after the next start brings the panels back (M-08)."""
        docks = list(dict.fromkeys(docks))              # each once: showing one again takes it out once
        self._side_hidden = docks or None
        self.settings.setValue("win/side_hidden", json.dumps([d.objectName() for d in docks]))

    def _restore_layout(self):
        g = self.settings.value("win/geometry")
        s = self.settings.value("win/state")
        if g is not None:
            self.restoreGeometry(g)
        if s is not None:
            self.restoreState(s, LAYOUT_VERSION)
        try:
            names = json.loads(self.settings.value("win/side_hidden", "") or "[]")
        except (TypeError, ValueError):
            names = []
        self._stand_glas(names)
        docks = {d.objectName(): d for d in self.findChildren(QDockWidget)}
        hidden = [docks[n] for n in names if n in docks and not docks[n].isVisible()]
        self._side_hidden = hidden or None
        self._glas_state["side"].sync()

    def createPopupMenu(self):
        ""
        return None

    def save_layout(self):
        self.settings.setValue("win/geometry", self.saveGeometry())
        from .glas_layout import fit_top_bars
        fit_top_bars(self, low=False)                       # one row belongs to this height, not to the layout
        self.settings.setValue("win/state", self.saveState(LAYOUT_VERSION))
        fit_top_bars(self)
        self.settings.setValue("win/side_hidden",
                               json.dumps([d.objectName() for d in self.side_hidden()]))

    # ---------------------------------------------------------------- hotkeys
    def _collect_hotkeys(self):
        self.hotkey_actions: dict[str, QAction] = {}
        self.hotkey_defaults: dict[str, str] = {}

        def walk(menu, path):
            for a in menu.actions():
                if a.isSeparator():
                    continue
                t = a.text().replace("&", "")
                if a.menu():
                    walk(a.menu(), f"{path}/{t}")
                elif t:
                    self.hotkey_actions[f"{path}/{t}"] = a
        for a in self.menuBar().actions():
            if a.menu():
                walk(a.menu(), (a.property("en") or a.text()).replace("&", ""))
        for name, a in getattr(self, "tool_actions", {}).items():
            k = f"Tools/{a.text()}"
            if k in self.hotkey_actions and self.hotkey_actions[k] is not a:
                k = f"Creation Tools/{a.text()}"
            self.hotkey_actions[k] = a
        # one entry per action (the same action can sit in a menu and in a bar)
        seen, uniq = set(), {}
        for k in sorted(self.hotkey_actions, key=lambda k: (not self.hotkey_actions[k].shortcut().isEmpty(), k),
                        reverse=True):
            a = self.hotkey_actions[k]
            if id(a) not in seen:
                seen.add(id(a))
                uniq[k] = a
        self.hotkey_actions = uniq
        for k, a in self.hotkey_actions.items():
            self.hotkey_defaults[k] = a.shortcut().toString()

    def hotkey_names(self) -> dict:
        """The name of every command as the menus show it now; the keys stay English, they are saved."""
        shown = {}

        def walk(menu, path):
            for a in menu.actions():
                t = a.text().replace("&", "")
                if a.menu():
                    walk(a.menu(), path + [t])
                elif t:
                    shown.setdefault(id(a), " › ".join(path + [t]))
        for a in self.menuBar().actions():
            if a.menu():
                walk(a.menu(), [a.text().replace("&", "")])
        return {k: shown.get(id(a)) or a.text().replace("&", "") or k for k, a in self.hotkey_actions.items()}

    def _apply_saved_hotkeys(self):
        raw = self.settings.value("hotkeys_json", "")
        if not raw:
            return
        try:
            data = json.loads(raw)
        except ValueError:
            return
        for k, seq in data.items():
            if k in self.hotkey_actions:
                self.hotkey_actions[k].setShortcut(QKeySequence(seq))

    def apply_hotkeys(self, mapping: dict):
        changed = {}
        for k, seq in mapping.items():
            if k in self.hotkey_actions:
                self.hotkey_actions[k].setShortcut(QKeySequence(seq))
                if seq != self.hotkey_defaults.get(k, ""):
                    changed[k] = seq
        self.settings.setValue("hotkeys_json", json.dumps(changed))
        self._fix_mnemonics()

    # menu mnemonics must not swallow the Alt shortcuts (Alt+T Trace Image, Alt+D, Alt+L ...)
    FIXED_KEYS = {"Alt+W": "Wireframe", "Pause": "Pause / Fortsetzen", "F9": "Nächste Kamera"}

    def fixed_shortcuts(self) -> dict:
        """Shortcuts that are not in Edit Hotkeys (QShortcut): key text -> what it does."""
        from PySide6.QtGui import QShortcut
        out = {"Ctrl+Pause": "Stop"}            # stop_bar.py, works from every window
        for sc in self.findChildren(QShortcut):
            if sc.parent() is not self:
                continue
            s = sc.key().toString()
            if s:
                out[s] = sc.objectName() or self.FIXED_KEYS.get(s, "festes Kürzel")
        return out

    def _alt_letters_in_use(self) -> set:
        used = set()
        keys = [seq.toString() for a in self.findChildren(QAction) for seq in a.shortcuts()]
        keys += list(self.fixed_shortcuts())
        for s in keys:
            if s.startswith("Alt+") and len(s) == 5 and s[4].isalnum():
                used.add(s[4].upper())
        return used

    def menu_mnemonics(self) -> dict:
        """Letter -> menu title (without &) of the menu bar as it is now."""
        out = {}
        for a in self.menuBar().actions():
            t = a.text()
            i = t.find("&")
            while i >= 0 and i + 1 < len(t) and t[i + 1] == "&":
                i = t.find("&", i + 2)
            if 0 <= i < len(t) - 1:
                out[t[i + 1].upper()] = t.replace("&", "")
        return out

    def _fix_mnemonics(self):
        """Give every menu a mnemonic letter that no Alt+letter shortcut uses; the shortcut wins
        (as in the reference, where Alt+T is Trace Image). Without a free letter: no mnemonic."""
        used = self._alt_letters_in_use()
        taken: set = set()
        for a in self.menuBar().actions():
            if not a.menu():
                continue
            if a.property("en") is None:
                a.setProperty("en", a.text())          # the original text for the language switch
            t = a.text()
            plain = t.replace("&", "")
            en = a.property("en") or t
            dflt = DE.get(en, en) if getattr(self, "language", "en") == "de" else en
            cur = dflt.find("&") if dflt.replace("&", "") == plain else t.find("&")   # its usual letter first
            order = []
            if 0 <= cur < len(plain):
                order.append(cur)                                   # the letter it had
            order += [i for i, c in enumerate(plain) if c.isalnum() and (i == 0 or plain[i - 1] in " -/")]
            order += list(range(len(plain)))
            pick = next((i for i in order if plain[i].isalnum() and plain[i].upper() not in used
                         and plain[i].upper() not in taken), None)
            new = plain if pick is None else plain[:pick] + "&" + plain[pick:]
            if pick is not None:
                taken.add(plain[pick].upper())
            if new != t:
                a.setText(new)

    def hotkeys_dialog(self):
        dlg = HotkeysDialog(self)
        if _no_prompts():
            return dlg
        dlg.exec()
        return dlg

    # ---------------------------------------------------------------- settings
    def settings_dialog(self):
        dlg = SettingsDialog(self)
        if _no_prompts():
            return dlg
        dlg.exec()
        return dlg

    def set_pref_only(self, key: str, value) -> None:
        ""
        self.prefs[key] = value
        try:
            from ..core import formats
            formats.PREFS = self.prefs
            self.settings.setValue("prefs_json", json.dumps(self.prefs))
        except Exception:  # noqa: BLE001
            pass

    def apply_prefs(self, values: dict, save: bool = True):


        start = not getattr(self, "_prefs_applied", False)
        self._prefs_applied = True
        new = {k for k in ("cut_selected_default", "use_sel_origin_default")
               if start or (k in values and bool(values[k]) != bool(self.prefs.get(k)))}
        self.prefs.update(values)
        P = self.prefs
        c = self.canvas
        c.click_px, c.snap_px = int(P["click_px"]), int(P["snap_px"])
        c.grid_snap, c.grid_spacing = float(P["grid_snap"]), float(P["grid_spacing"])
        c.snap_objects, c.snap_grid = bool(P["snap_objects"]), bool(P["snap_grid"])
        c.nudge_step = float(P["nudge_step"])
        c.return_to_select = bool(P["return_to_select"])
        c.grid_contrast = int(P["grid_contrast"])
        c.show_center_cross = bool(P["center_cross"])
        c.line_cursor = bool(P["line_cursor"])
        c.invert_wheel = bool(P["invert_wheel"])
        c.setRenderHint(QPainter.Antialiasing, bool(P["antialias"]))
        if hasattr(self, "a_snap_objects"):
            self.a_snap_objects.setChecked(c.snap_objects)
            self.a_snap_grid.setChecked(c.snap_grid)
        if hasattr(self, "laser"):
            if "cut_selected_default" in new:
                self.laser.only_selected.setChecked(bool(P["cut_selected_default"]))
            if ("use_sel_origin_default" in new and hasattr(self.laser, "sel_origin")
                    and self.laser.sel_origin.isEnabled()):
                self.laser.sel_origin.setChecked(bool(P["use_sel_origin_default"]))
            self.laser.btn_start.setFocusPolicy(Qt.NoFocus if P["start_no_focus"] else Qt.StrongFocus)
        for tb in self.findChildren(QToolBar):
            tb.setIconSize(QSize(int(P["icon_size"]), int(P["icon_size"])))
        f = QApplication.font()
        if f.pointSize() != int(P["font_size"]):
            f.setPointSize(int(P["font_size"]))
            QApplication.setFont(f)
        if hasattr(self, "palette") and hasattr(self.palette, "set_labels"):
            self.palette.set_labels(bool(P["palette_labels"]))
        self._build_glas()
        from ..core import formats
        formats.PREFS = P
        if save:
            for k in ("grid_spacing", "grid_snap", "snap_px", "click_px", "snap_objects", "snap_grid",
                      "return_to_select"):
                self.settings.setValue(k, P[k])
            self.settings.setValue("prefs_json", json.dumps(P))
        self._set_autosave_interval()
        c.viewport().update()

    def _build_glas(self):
        from . import glas_layout
        if getattr(self, "_glas_state", None) is not None:
            return
        english = getattr(self, "language", "de") == "en"
        titles = []
        if english:
            # the cards find the docks by their German titles: a start in English names them in German for a moment
            titles = [(d, d.windowTitle()) for d in self.findChildren(QDockWidget)]
            for d, t in titles:
                d.setWindowTitle(_de_action(t))
        try:
            glas_layout.apply(self)
        finally:
            for d, t in titles:
                d.setWindowTitle(t)
        if titles:
            self.set_language("en")

    def gcode_prefs(self, opts):
        opts.ignore_out_of_bounds = bool(self.prefs.get("ignore_oob", False))
        return opts

    # ---------------------------------------------------------------- status bar
    def _status_extras(self):
        sb = self.statusBar()
        self.status_modes = {}
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        from .theme import ToggleSwitch
        h.setSpacing(10)
        for key, label in (("move", "Move"), ("size", "Size"), ("rotate", "Rotate"), ("shear", "Shear")):
            cb = ToggleSwitch(label)
            cb.setChecked(self.canvas.modes.get(key, True))
            ma = getattr(self, "mode_actions", {}).get(key)
            if ma is not None:
                cb.toggled.connect(ma.setChecked)
                ma.toggled.connect(cb.setChecked)
            else:
                cb.toggled.connect(lambda on, k=key: self.canvas.modes.__setitem__(k, on))
            h.addWidget(cb)
            self.status_modes[key] = cb
        for label, slot in (("Snap Objects", "a_snap_objects"), ("Snap Grid", "a_snap_grid")):
            act = getattr(self, slot, None)
            if act is None:
                continue
            cb = ToggleSwitch(label)
            cb.setChecked(act.isChecked())
            cb.toggled.connect(act.setChecked)
            act.toggled.connect(cb.setChecked)
            h.addWidget(cb)
            self.status_modes[slot[2:]] = cb
        sb.insertPermanentWidget(0, box)
        # enabled modes that change every job: always visible (Print and Cut, Rotary)
        self.status_enabled = QLabel("")
        self.status_enabled.setStyleSheet("color: #e0a000; font-weight: bold;")
        sb.addPermanentWidget(self.status_enabled)
        self._enabled_timer = QTimer(self)
        self._enabled_timer.timeout.connect(self.update_enabled_modes)
        self._enabled_timer.start(1000)
        self.status_sel = QLabel("")
        self.status_draw = QLabel("")
        self.status_draw.setProperty("no_i18n", True)       # numbers of the moment: never restored from a cache
        sb.addPermanentWidget(self.status_draw)
        sb.addPermanentWidget(self.status_sel)
        self.canvas.selectionChanged.connect(self._status_selection)
        self.canvas.cursorMoved.connect(self._status_drawing)

    def enabled_modes(self) -> list[str]:
        out = []
        if getattr(self, "print_cut", {}).get("xform"):
            out.append("Print and Cut")
        from .tools12_ui import rotary_scale
        r = getattr(self, "rotary", {}) or {}
        if r.get("enabled"):
            out.append("Rotary")
        return out

    def update_enabled_modes(self):
        m = self.enabled_modes()
        self.status_enabled.setText(("Enabled Mode(s): " + ", ".join(m)) if m else "")
        self.status_enabled.setToolTip("Diese Einstellungen verändern jeden Auftrag" if m else "")

    def _status_selection(self):
        sel = self.canvas.selected_shapes()
        b = self.doc.bounds(sel) if sel else None
        u = self.canvas.unit_mm
        word = "Selection" if getattr(self, "language", "de") == "en" else "Auswahl"
        self.status_sel.setText(f"{word}: {num((b[2] - b[0]) / u)} × {num((b[3] - b[1]) / u)}" if b else "")

    def _status_drawing(self, x, y):
        c = self.canvas
        st = getattr(c, "_start", None)
        poly = getattr(c, "_poly", None)
        ref = st if st is not None else (poly[-1] if poly else None)
        if ref is None or c.tool == "select":
            if self.status_draw.text():
                self.status_draw.setText("")
            return
        dx, dy = x - ref.x(), y - ref.y()
        u = c.unit_mm
        self.status_draw.setText(f"dx {num(dx / u)}  dy {num(dy / u)}  len {num(math.hypot(dx, dy) / u)}  "
                                 f"∠ {math.degrees(math.atan2(dy, dx)):.1f}°")

    # ---------------------------------------------------------------- language
    def set_language(self, code: str, *, persist: bool = True):
        self.language = code
        if persist:
            self.settings.setValue("language", code)

        def walk(actions):
            for a in actions:
                en = a.property("en")
                if en is None:
                    en = a.text()
                    a.setProperty("en", en)
                a.setText(_de_action(en) if code == "de" else _en_action(en))
                if a.menu():
                    walk(a.menu().actions())
        walk(self.menuBar().actions())
        for tb in self.findChildren(QToolBar):
            en = tb.property("en") or tb.windowTitle()
            tb.setProperty("en", en)
            tb.setWindowTitle(_de_action(en) if code == "de" else _en_action(en))
            for a in tb.actions():          # Kurzinfos der Leistenknöpfe: „Open (Strg+O)“ -> „Öffnen (Strg+O)“
                if a.isSeparator():
                    continue
                t_en = a.property("en_tip")
                if t_en is None:
                    t_en = a.toolTip()
                    a.setProperty("en_tip", t_en)
                a.setToolTip(_de_tip(t_en) if code == "de" else t_en)
        for d in self.findChildren(QDockWidget):
            en = d.property("en") or d.windowTitle()
            d.setProperty("en", en)
            d.setWindowTitle(_de_action(en) if code == "de" else _en_action(en))
        from . import i18n_de
        i18n_de.LANGUAGE = code
        i18n_de.translate_widgets(self, code)
        from . import texts
        texts.retranslate()                          # texts by key (new catalogue, axolbeam/lang)
        QTimer.singleShot(0, self._history_changed)  # "Undo: <step>" and the window title in the new language
        if hasattr(self, "status_draw"):
            self.status_draw.setText("")             # drawing values are rebuilt from the next mouse move
        if hasattr(self, "status_sel"):
            self._status_selection()
        if hasattr(self, "hotkey_actions"):
            self._fix_mnemonics()
        try:                                         # card headers: German title stored, shown in the language
            from .glas_widgets import Card
            for c in self.findChildren(Card):
                c.retitle()
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- help
    def about(self):
        from .branding import Logo
        from .stop_bar import show_beside
        text = (f"AxolBeam {__version__}\n\n" + _tx("brand.description") + "\n"
                f"Python {platform.python_version()}, Qt {__import__('PySide6').__version__}\n"
                + _tx("brand.settings", path=config_dir()))
        if _no_prompts():
            return text
        dlg = QDialog(self)
        dlg.setWindowTitle(_tx("brand.about"))
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(16)
        layout.addWidget(Logo(154), 1)
        details = QLabel(text)
        details.setTextFormat(Qt.PlainText)
        details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        details.setAlignment(Qt.AlignCenter)
        details.setWordWrap(True)
        layout.addWidget(details)
        close = QPushButton(_tx("brand.close"))
        close.clicked.connect(dlg.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        fit_resize(dlg, 480, 352)
        show_beside(self, dlg)
        return text

    def updates_info(self):
        from .texts import t
        text = t("beta.public" if COMMUNITY_URL else "beta.updates")
        if COMMUNITY_URL:
            text += f"\n\n{COMMUNITY_URL}/releases\n{COMMUNITY_URL}/issues\n{COMMUNITY_URL}/blob/HEAD/LICENSE\n{COMMUNITY_URL}/blob/HEAD/SECURITY.md"
        if _no_prompts():
            return text
        from .stop_bar import show_beside
        from PySide6.QtWidgets import QTabWidget
        dialog = QDialog(self)
        dialog.setWindowTitle(t("beta.title"))
        layout = QVBoxLayout(dialog)
        intro = QLabel(text)
        intro.setWordWrap(True)
        intro.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if COMMUNITY_URL:
            from html import escape
            intro.setTextFormat(Qt.RichText)
            links = (("releases", "beta.releases"), ("issues", "beta.issues"),
                     ("blob/HEAD/LICENSE", "beta.license"), ("blob/HEAD/SECURITY.md", "beta.security"))
            intro.setText(escape(t("beta.public")).replace("\n", "<br>") + "<br>" +
                          " · ".join(f'<a href="{escape(COMMUNITY_URL)}/{path}">{escape(t(key))}</a>'
                                     for path, key in links))
            intro.setTextInteractionFlags(Qt.TextBrowserInteraction)
            intro.setOpenExternalLinks(True)
        layout.addWidget(intro)
        if COMMUNITY_URL:
            from .community_ui import update_row
            update_row(self, dialog, layout, COMMUNITY_URL)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        folder = license_directory()
        for caption, name in (("MPL 2.0", "LICENSE"), (t("beta.components"), "THIRD_PARTY.md"),
                              (t("beta.art"), "BRANDING.md")):
            view = QTextBrowser()
            try:
                if folder is None:
                    raise FileNotFoundError
                contents = (folder / name).read_text(encoding="utf-8")
                if name == "THIRD_PARTY.md":
                    for notice in sorted((folder / "notices").glob("*.txt")):
                        contents += f"\n\n{notice.stem}\n\n" + notice.read_text(encoding="utf-8", errors="replace")
                view.setPlainText(contents)
            except OSError:
                view.setPlainText(t("beta.unavailable", name=name))
            tabs.addTab(view, caption)
        fit_resize(dialog, 700, 500)
        show_beside(self, dialog)
        return text

    def help_topic_under_mouse(self) -> str:
        return self.help_topic_for(QApplication.widgetAt(QCursor.pos()))

    def help_topic_for(self, w) -> str:
        """The F1 topic for a widget: its button (with the bar's name first, e.g. Modes/Move),
        tooltip, panel or bar, else the current drawing tool."""
        topics = help_topics(self.language)
        names = []
        while w is not None:
            if isinstance(w, QToolButton) and w.defaultAction() is not None:
                t = w.defaultAction().property("en") or w.defaultAction().text()
                bar = w.parentWidget()
                if isinstance(bar, QToolBar):
                    names.append(f"{bar.property('en') or bar.windowTitle()}/{t}")
                names.append(t)
            if w.toolTip():
                names.append(w.toolTip())
            if isinstance(w, (QDockWidget, QToolBar)):
                names.append(w.property("en") or w.windowTitle())
            if w.objectName() == "lrow":            # a layer row: the help of the layer list, not the card frame
                names.append("layers_card")
            if w.objectName():
                names.append(w.objectName())
            w = w.parentWidget()
        tool = self.canvas.tool
        for k, a in getattr(self, "tool_actions", {}).items():
            if k == tool:
                names.append(a.text())
        for n in names:
            n = n.replace("&", "")
            if n in topics:
                return n
        return ""

    def quick_help(self):
        topic = self.help_topic_under_mouse()
        text = help_topics(self.language).get(topic, "Hover over a control and press F1 for help." if self.language == "en" else "Die Maus über ein Element halten und F1 drücken zeigt Hilfe dazu.")
        notes = self.doc.notes
        import html
        body = f"<h3>{html.escape(topic or 'Schnellhilfe')}</h3><p>{html.escape(text)}</p>"
        if not topic:
            hint = ("Hover over a button, field or menu and press F1: you get a short explanation here. "
                    "For everything else use Help > Glossary. Below you can also see the notes of this project."
                    if self.language == "en" else
                    "Halte die Maus über einen Knopf, ein Feld oder einen Menüpunkt und drücke F1: "
                    "Dann siehst du hier eine kurze Erklärung. Alles andere findest du unter Hilfe > Glossar. "
                    "Darunter stehen auch die Notizen zu diesem Projekt.")
            body = f"<h3>{html.escape('Quick help' if self.language == 'en' else 'Schnellhilfe')}</h3><p>{html.escape(hint)}</p>"
        try:
            from . import glossary
            from .glossary_dialog import entry_html
            ge = glossary.find(topic) if topic else None
            if ge is not None:
                body = entry_html(ge, self.language)       # the glossary entry says it once; no second paragraph repeating it
        except Exception:  # noqa: BLE001
            pass
        if notes:                       # plain text, never HTML (M-24)
            body += f"<h4>{_tx('brand.notes')}</h4><pre>{html.escape(notes)}</pre>"
        if _no_prompts():
            return topic, text
        from .stop_bar import show_beside
        dlg = QDialog(self)
        dlg.setWindowTitle(_tx("brand.help"))
        v = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setHtml(body)
        v.addWidget(tb)
        fit_resize(dlg, 480, 320)
        show_beside(self, dlg)
        return topic, text

    def open_glossary(self, query: str = ""):
        """Hilfe > Glossar: Suche ueber alle Funktionen und Begriffe."""
        from .glossary_dialog import GlossaryDialog
        dlg = GlossaryDialog(self, query if isinstance(query, str) else "")
        self._glossary_dlg = dlg
        if _no_prompts():
            return dlg
        from .stop_bar import show_beside
        show_beside(self, dlg)
        return dlg

    def open_docs(self):
        """Hilfe (Dokumentation): das eingebaute Hilfefenster (Glossar), kein externes Programm."""
        return self.open_glossary("")

    def support_data(self, path: str | None = None) -> str | None:
        """A zip for a bug report without private data: no file paths, no recent files,
        no addresses; the user's folder in the log is replaced by ~."""
        from .texts import t
        interactive = path is None
        if path is None:
            if not _no_prompts() and not self._support_preview():       # first show what goes in, then ask where
                return None
            path, _ = QFileDialog.getSaveFileName(self, t("support.preview.title"),
                                                  f"axolbeam_report_{_dt.date.today()}.zip", "ZIP (*.zip)")
            if not path:
                return None
        clean = scrub_private
        info = {"axolbeam": __version__, "python": platform.python_version(), "os": platform.platform(),
                "qt": __import__("PySide6").__version__}
        # A new preference or user script must never silently become part of a support report.
        dev = {k: getattr(self.device, k) for k in ("width", "height", "enable_z", "swap_xy",
               "max_speed_x", "max_speed_y", "auto_home", "auto_connect")
               if type(getattr(self.device, k, None)) in (int, float, bool)}
        prefs = {k: self.prefs[k] for k in ("svg_dpi", "grid", "snap", "autosave", "show_grid")
                 if type(self.prefs.get(k)) in (int, float, bool)}
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("system.json", json.dumps(info, indent=1))
            z.writestr("device.json", clean(json.dumps(dev, indent=1)))
            z.writestr("prefs.json", clean(json.dumps(prefs, indent=1)))
            # for reports of other users: the always-on history, unhandled errors, hangs, the controller
            from ..core import diagnose
            logs = diagnose.log_dir(config_dir())
            for name, src, n in (("history.txt", os.path.join(logs, diagnose.HISTORY), 1500),
                                 ("errors.txt", os.path.join(logs, diagnose.ERRORS), 400),
                                 ("freeze.txt", os.path.join(os.path.expanduser("~"), "AxolBeam_freeze.log"), 400)):
                text = diagnose.tail(src, n)
                if text:
                    z.writestr(name, clean(text))
            ctl = self._support_controller()
            if ctl:
                z.writestr("controller.json", clean(json.dumps(ctl, indent=1, ensure_ascii=False)))
            included = [t(f"support.in.{i}", "en") for i in range(len(diagnose.CONTENTS_DE))]
            excluded = [t(f"support.out.{i}", "en") for i in range(len(diagnose.LEFT_OUT_DE))]
            z.writestr("README.txt", "AxolBeam support report\n\nIncluded\n- " + "\n- ".join(included) +
                       "\n\nExcluded\n- " + "\n- ".join(excluded) + "\n")
        if interactive and not _no_prompts():
            self._support_done(path)
        return path

    def _support_preview(self) -> bool:
        """Before anything is written: what the file will contain and what stays out."""
        from ..core import diagnose
        from .texts import t
        box = QMessageBox(self)
        box.setWindowTitle(t("support.preview.title"))
        box.setText(t("support.preview.text"))
        box.setInformativeText(t("support.preview.in") + "\n• " + "\n• ".join(t(f"support.in.{i}") for i in range(len(diagnose.CONTENTS_DE)))
                               + "\n\n" + t("support.preview.out") + "\n• " +
                               "\n• ".join(t(f"support.out.{i}") for i in range(len(diagnose.LEFT_OUT_DE))))
        box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        return box.exec() == QMessageBox.Ok

    def _support_controller(self) -> dict:
        """What the controller says about itself ($$ and version; read only, only while it stands idle)."""
        d = getattr(self.bridge, "drv", None)
        if d is None or not getattr(d, "connected", False):
            return {}
        try:
            if not getattr(d, "busy", False):
                d.query_status()
        except Exception:  # noqa: BLE001
            pass
        out = {"firmware": getattr(self.device, "firmware", ""), "version": str(getattr(d, "version", "")),
               "state": str(getattr(getattr(d, "status", None), "state", "")),
               "last_wco": list(getattr(d, "last_wco", None) or [])}
        if not getattr(d, "busy", False) and out["state"] in ("Idle", "Alarm") and not getattr(d, "remote", False):
            try:
                out["settings"] = {f"${k}": str(v) for k, v in sorted(dict(d.settings()).items())}
            except Exception as e:  # noqa: BLE001
                out["settings_error"] = str(e)
        return out

    def on_unhandled_error(self, text: str) -> None:
        """Called by the crash capture (any thread): one line in the console, once per minute at most."""
        import time as _t
        if _t.monotonic() - getattr(self, "_err_said", -100.0) < 60:
            return
        self._err_said = _t.monotonic()
        from .texts import t
        QTimer.singleShot(0, lambda: self.console.write(t("support.error_hint"), "error"))

    def _support_done(self, path: str) -> None:
        """Nach dem Erzeugen: wohin die Datei geschrieben wurde, was darin steht und ein Knopf zum Ordner."""
        from .texts import t
        box = QMessageBox(self)
        box.setWindowTitle(t("support.done.title"))
        box.setText(t("support.done.text", path=path))
        info = t("support.done.info")
        if COMMUNITY_URL:
            info += f"\n{COMMUNITY_URL}/issues"
        box.setInformativeText(info)
        b_open = box.addButton(t("support.done.folder"), QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec()
        if box.clickedButton() is b_open:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(os.path.abspath(path))))

    # ---------------------------------------------------------------- auto-save
    # Every window has its own backup "autosave-<id>.lwk" (+ .meta) and holds an OS lock on
    # "autosave-<id>.lock" while it runs. A backup whose lock is free belongs to a window that
    # ended without closing normally (crash): only such backups are offered for recovery (M-07).
    def doc_has_content(self) -> bool:
        """Shapes on any page or project notes (not only the current page)."""
        d = self.doc
        return bool(d.shapes) or any(p.get("shapes") for i, p in enumerate(d.pages or []) if i != d.page) \
            or bool(d.notes or d.regmarks)

    def _autosave_dir(self) -> str:
        d = getattr(self, "_as_dir", None) or os.path.join(config_dir(), "autosave")
        self._as_dir = d
        os.makedirs(d, exist_ok=True)
        return d

    def _autosave_claim(self):
        """A new backup name for this window and the lock that says 'this window is running'."""
        if getattr(self, "_as_name", None):
            return
        import uuid
        d = self._autosave_dir()
        for _ in range(20):
            name = f"autosave-{uuid.uuid4().hex[:10]}"
            fh = _try_lock(os.path.join(d, name + ".lock"))
            if fh is not None:
                self._as_name, self._as_lock = name, fh
                return
        self._as_name, self._as_lock = f"autosave-{os.getpid()}-{id(self):x}", None

    def _autosave_release(self, remove_lock: bool = True):
        fh = getattr(self, "_as_lock", None)
        if fh is not None:
            _unlock(fh)
            self._as_lock = None
        if remove_lock and getattr(self, "_as_name", None):
            try:
                os.remove(os.path.join(self._autosave_dir(), self._as_name + ".lock"))
            except OSError:
                pass

    def autosave_path(self) -> str:
        self._autosave_claim()
        return os.path.join(self._autosave_dir(), self._as_name + ".lwk")

    def _set_autosave_interval(self):
        t = getattr(self, "_autosave_timer", None)
        if t is None:
            return
        m = int(self.prefs.get("autosave_min", 5))
        if m <= 0:
            t.stop()
        else:
            t.start(m * 60 * 1000)

    def autosave_now(self):
        # all pages count (M-21); an unchanged document needs no backup
        if not self.doc_has_content() or not self.dirty:
            return None
        p = self.autosave_path()
        from ..core.fileio import write_text
        write_text(p, self.doc.to_json())
        with open(p + ".meta", "w", encoding="utf-8") as f:
            json.dump({"path": self.path or "", "time": _dt.datetime.now().isoformat(timespec="seconds"),
                       "clean": False, "pid": os.getpid()}, f)
        return p

    def clear_autosave(self):
        """Delete this window's backup (after a successful save or a deliberate discard)."""
        if not getattr(self, "_as_name", None):
            return
        p = self.autosave_path()
        for q in (p, p + ".meta"):
            try:
                if os.path.exists(q):
                    os.remove(q)
            except OSError:
                pass

    def orphan_autosaves(self) -> list:
        """Backups of windows that are no longer running: [(lwk path, meta, lock handle)], newest
        first. The caller owns the lock handles (release with _unlock)."""
        d = self._autosave_dir()
        own = getattr(self, "_as_name", None)
        out = []
        try:
            names = os.listdir(d)
        except OSError:
            return out
        for n in names:                        # stray locks of crashed windows without a backup
            if n.startswith("autosave") and n.endswith(".lock") and n[:-5] != own and \
                    n[:-5] + ".lwk" not in names:
                fh = _try_lock(os.path.join(d, n))
                if fh is not None:
                    _unlock(fh)
                    try:
                        os.remove(os.path.join(d, n))
                    except OSError:
                        pass
        for n in names:
            if not (n.startswith("autosave") and n.endswith(".lwk")) or n[:-4] == own:
                continue
            p = os.path.join(d, n)
            if not os.path.exists(p + ".meta"):
                continue
            try:
                with open(p + ".meta", encoding="utf-8") as fm:
                    meta = json.load(fm)
            except (OSError, ValueError):
                continue
            if meta.get("clean"):
                continue
            fh = _try_lock(os.path.join(d, n[:-4] + ".lock"))
            if fh is None:                     # its window is still running (M-07)
                continue
            out.append((p, meta, fh))
        out.sort(key=lambda t: os.path.getmtime(t[0]), reverse=True)
        return out

    def check_recovery(self, answer: bool | None = None):
        """Offer the newest backup of a window that crashed. Yes: it is opened, marked as changed
        (star, Close asks) and the backup stays until it is saved or deliberately discarded.
        No: the backup is deleted. No answer possible (tests): nothing happens."""
        cands = self.orphan_autosaves()
        if not cands:
            return False
        p, meta, fh = cands[0]
        for _p, _m, other in cands[1:]:
            _unlock(other)                    # older ones stay for the next start
        if answer is None:
            if _no_prompts():
                _unlock(fh)
                return False
            answer = QMessageBox.question(
                self, "Wiederherstellen", f"AxolBeam wurde nicht normal beendet. Die automatische Sicherung vom "
                f"{meta.get('time', '?')} wiederherstellen?", QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes) == QMessageBox.Yes
        name = os.path.basename(p)[:-4]
        if not answer:                        # deliberately discarded
            for q in (p, p + ".meta"):
                try:
                    os.remove(q)
                except OSError:
                    pass
            _unlock(fh)
            try:
                os.remove(os.path.join(self._autosave_dir(), name + ".lock"))
            except OSError:
                pass
            return False
        # this window takes the backup over: it is kept (and updated) until Save or Discard
        self.clear_autosave()
        self._autosave_release()
        self._as_name, self._as_lock = name, fh
        self.open_path(p)
        orig = meta.get("path") or None
        self.path = orig if orig and orig.lower().endswith((".axb", ".lwk")) else None
        self._title_name = os.path.basename(orig) if orig else None
        self._saved_state = -1                # changed: star in the title, Close asks
        self._history_changed()
        self.status_state_text("Automatische Sicherung wiederhergestellt - bitte speichern")
        return True

    def close_ui14(self):
        self.save_layout()
        self.clear_autosave()
        self._autosave_release()
