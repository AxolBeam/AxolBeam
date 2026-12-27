"""Text Options bar (stage 8.6.2), tool option field for the radius tool and the
Shape Properties window (8.8)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSlider, QSpinBox,
                               QToolBar, QToolButton, QVBoxLayout, QWidget)

from .number_field import ExactSpin
from .number_field import numbered
from .texts import bind, t


def _star_icon():
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
    pm = QPixmap(16, 16)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setPen(QColor("#e8b400"))
    f = p.font()
    f.setPixelSize(14)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "\u2605")
    p.end()
    return QIcon(pm)


class FontCombo(QComboBox):
    ""
    currentFontChanged = Signal(QFont)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self._menu(self.currentText(), self.mapToGlobal(pos)))
        self.view().setContextMenuPolicy(Qt.CustomContextMenu)
        self.view().customContextMenuRequested.connect(self._view_menu)
        self.reload()
        self.currentIndexChanged.connect(lambda *_: self.currentFontChanged.emit(self.currentFont()))

    def all_names(self) -> tuple[list[str], list[str]]:
        from PySide6.QtGui import QFontDatabase
        from ..core import singleline
        return singleline.list_fonts(), list(QFontDatabase.families())

    def reload(self, select: str | None = None):
        from ..core import fontprefs
        keep = select or self.currentText()
        singles, families = self.all_names()
        fav, rec, _rest = fontprefs.ordered(singles + families, keep)
        hid = fontprefs.hidden() - {keep}
        star = _star_icon()
        self.blockSignals(True)
        self.clear()
        for n in fav:
            self.addItem(star, n)
        if fav:
            self.insertSeparator(self.count())
        for n in rec:
            self.addItem(n)
        if rec:
            self.insertSeparator(self.count())
        shown = [n for n in singles if n not in hid]
        for n in shown:
            self.addItem(star if n in fav else QIcon(), n)
        if shown:
            self.insertSeparator(self.count())
        for fam in families:
            if fam not in hid:
                self.addItem(star if fam in fav else QIcon(), fam)
        self.blockSignals(False)
        if keep:
            self.setCurrentFont(QFont(keep))

    def currentFamily(self) -> str:
        return self.currentText()

    def currentFont(self) -> QFont:
        return QFont(self.currentText())

    def setCurrentFont(self, f: QFont):
        name = f.family()
        i = self.findText(name, Qt.MatchFixedString)
        if i < 0:
            self.addItem(name)              # gespeicherte Schrift, die es hier nicht gibt: bleibt sichtbar
            i = self.count() - 1
        self.setCurrentIndex(i)

    def remember_current(self):
        """Die gewaehlte Schrift kommt in die Liste der zuletzt benutzten."""
        from ..core import fontprefs
        fontprefs.add_recent(self.currentText())

    # -- Favoriten / Font Manager
    def _view_menu(self, pos):
        idx = self.view().indexAt(pos)
        if idx.isValid():
            self._menu(idx.data(), self.view().viewport().mapToGlobal(pos))

    def _menu(self, name: str, gpos):
        from PySide6.QtWidgets import QMenu
        from ..core import fontprefs
        m = QMenu(self)
        if name:
            fav = fontprefs.is_favorite(name)
            m.addAction("Remove from favorites" if fav else "Add to favorites",
                        lambda: self.set_favorite(name, not fav))
        m.addAction("Open Font Manager...", self.open_manager)
        m.exec(gpos)

    def set_favorite(self, name: str, on: bool):
        from ..core import fontprefs
        fontprefs.set_favorite(name, on)
        self.reload(self.currentText())

    def open_manager(self):
        dlg = FontManagerDialog(self)
        dlg.exec()
        self.reload(self.currentText())


class FontManagerDialog(QDialog):
    ""
    CATEGORIES = ("All", "Favorites", "Recent", "Active", "Inactive", "SHX", "True Type")

    def __init__(self, combo: FontCombo):
        super().__init__(combo)
        self.setWindowTitle("Font Manager")
        self.resize(640, 520)
        self._singles, self._families = combo.all_names()
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search fonts")
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.search, 1)
        top.addWidget(QLabel("Zoom"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(8, 36)
        self.zoom.setValue(14)
        self.zoom.setFixedWidth(120)
        top.addWidget(numbered(self.zoom))
        self.cats = QListWidget()
        self.cats.setFixedWidth(130)
        for c in self.CATEGORIES:                     # the list shows the language, the code keeps the ids
            self.cats.addItem(t("fonts.cat." + c.lower().replace(" ", "_")))
        self.cats.setCurrentRow(0)
        self.rows = QListWidget()
        self.rows.setUniformItemSizes(False)
        body = QHBoxLayout()
        body.addWidget(self.cats)
        body.addWidget(self.rows, 1)
        v = QVBoxLayout(self)
        v.addLayout(top)
        v.addLayout(body, 1)
        self.search.textChanged.connect(self.fill)
        self.cats.currentRowChanged.connect(self.fill)
        self.zoom.valueChanged.connect(self.fill)
        self.fill()

    def names(self) -> list[str]:
        from ..core import fontprefs
        cat = self.CATEGORIES[max(0, self.cats.currentRow())]
        allf = self._singles + self._families
        hid = fontprefs.hidden()
        pool = {"All": allf, "Favorites": fontprefs.favorites(), "Recent": fontprefs.recent(),
                "Active": [n for n in allf if n not in hid], "Inactive": [n for n in allf if n in hid],
                "SHX": self._singles, "True Type": self._families}[cat]
        q = self.search.text().strip().casefold()
        have = set(allf)
        return [n for n in pool if n in have and (not q or q in n.casefold())]

    def fill(self, *_):
        from ..core import fontprefs
        self.rows.clear()
        hid = fontprefs.hidden()
        px = self.zoom.value()
        for name in self.names()[:400]:                 # more rows make the dialog slow: narrow it with the search
            item = QListWidgetItem()
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(4, 2, 4, 2)
            star = QToolButton()
            star.setText("\u2605" if fontprefs.is_favorite(name) else "\u2606")
            star.setToolTip(t("fonts.favorite"))
            star.setAutoRaise(True)
            star.clicked.connect(lambda _=False, n=name: self._toggle_fav(n))
            eye = QToolButton()
            eye.setText("\u25cb" if name in hid else "\u25cf")
            eye.setToolTip(t("fonts.show") if name in hid else t("fonts.hide"))
            eye.setAutoRaise(True)
            eye.clicked.connect(lambda _=False, n=name, hh=(name in hid): self._toggle_hidden(n, hh))
            lab = QLabel(f"{name}   " + t("fonts.sample"))
            lab.setProperty("no_i18n", True)
            from ..core import singleline
            if not singleline.is_single_line(name):
                f = QFont(name)
                f.setPixelSize(px)
                lab.setFont(f)
            h.addWidget(star)
            h.addWidget(eye)
            h.addWidget(lab, 1)
            item.setSizeHint(w.sizeHint())
            self.rows.addItem(item)
            self.rows.setItemWidget(item, w)

    def _toggle_fav(self, name):
        from ..core import fontprefs
        fontprefs.toggle_favorite(name)
        self.fill()

    def _toggle_hidden(self, name, was_hidden):
        from ..core import fontprefs
        fontprefs.set_hidden(name, not was_hidden)
        self.fill()


class TextOptionsBar(QToolBar):
    """Font, Height, HSpace, VSpace, Align X, Align Y, Bold, Italic, Upper Case,
    Distort, Welded, Mode, Offset, Bend. Changes go to the selected texts."""
    changed = Signal(dict)
    committed = Signal()               # Enter / leaving a field: the next change is a new undo step

    def __init__(self, parent=None):
        super().__init__("Text Options", parent)
        self.setObjectName("textoptions")
        self._updating = False
        self.font = FontCombo()
        self.font.setCurrentFont(QFont("Arial"))
        self.font.setMaximumWidth(170)

        def dspin(v, lo, hi, suffix, dec=2, w=72):
            s = ExactSpin()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setValue(v)
            s.setSuffix(suffix)
            s.setFixedWidth(w)
            return s
        self.height = dspin(25.0, 0.1, 1000.0, "")
        self.hspace = dspin(0.0, -100.0, 500.0, "")
        self.vspace = dspin(0.0, -100.0, 500.0, "")
        self.align_x = QComboBox()
        for k, t in (("left", "Left"), ("middle", "Middle"), ("right", "Right")):
            self.align_x.addItem(t, k)
        self.align_x.setCurrentIndex(1)
        self.align_y = QComboBox()
        for k, t in (("baseline", "Baseline"), ("top", "Top"), ("middle", "Middle"), ("bottom", "Bottom")):
            self.align_y.addItem(t, k)
        self.align_y.setCurrentIndex(2)
        from .theme import ToggleSwitch
        self.bold = ToggleSwitch("Bold")
        self.italic = ToggleSwitch("Italic")
        self.upper = ToggleSwitch("Upper Case")
        self.distort = ToggleSwitch("Distort")
        self.welded = ToggleSwitch("Welded")
        from .tips import tip
        for _w, _en, _de in (
                (self.bold, "Bold text.", "Fetter Text."),
                (self.italic, "Slanted (italic) text.", "Kursiver (schräger) Text."),
                (self.upper, "Writes all letters as capitals.", "Schreibt alle Buchstaben als Großbuchstaben."),
                (self.distort, "The letters are bent along with the curve (Bend).",
                 "Die Buchstaben werden beim Biegen (Bend) mit verzerrt."),
                (self.welded, "Overlapping letters are merged into one outline, so nothing is cut twice.",
                 "Überlappende Buchstaben werden zu einer Umrisslinie verschmolzen, damit nichts doppelt geschnitten wird."),
                (self.align_x, "Which point of the text sits on the click position (left, middle, right).",
                 "Welcher Punkt des Textes auf der angeklickten Stelle liegt (links, mitte, rechts)."),
                (self.align_y, "Which height of the text sits on the click position (top, middle, bottom).",
                 "Welche Höhe des Textes auf der angeklickten Stelle liegt (oben, mitte, unten)."),
                (self.hspace, "Extra space between the letters, in millimetres.",
                 "Zusätzlicher Abstand zwischen den Buchstaben, in Millimetern."),
                (self.vspace, "Extra space between the lines, in millimetres.",
                 "Zusätzlicher Abstand zwischen den Zeilen, in Millimetern.")):
            if not _w.toolTip():
                tip(_w, _en, _de)
        from ..core.tools12 import VAR_MODE_LABEL, VAR_MODES
        self.mode = QComboBox()
        for m in VAR_MODES:
            self.mode.addItem(VAR_MODE_LABEL[m], m)
        self.mode.setToolTip("Variable Text: der Text ist ein Ausdruck (Serial Number 0ddd, Date/Time dd.MM.yyyy,\n"
                             "Merge/CSV %0 %1, Cut Setting p s). Zähler und CSV: Fenster > Variabler Text")
        self.offset = dspin(0.0, -100000.0, 100000.0, " mm", 2, 86)
        self.offset.setEnabled(False)
        self.offset.setToolTip("Versatz: Startversatz des Textes entlang des Pfads (nur Text auf Pfad)")
        self.bend = dspin(0.0, -10000.0, 10000.0, " mm", 1, 86)
        self.bend.setToolTip("Bogenradius: Text um einen Kreis biegen (0 = gerade); Distort verzerrt die Buchstaben mit")
        # two rows as in the familiar layout, split into groups: each group is its own bar
        # item, so a narrow window moves the last groups behind the overflow arrow
        def lab(text):
            l = QLabel(text)
            l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            return l

        def group(cells):
            box = QWidget()
            g = QGridLayout(box)
            g.setContentsMargins(6, 1, 6, 1)
            g.setHorizontalSpacing(6)
            g.setVerticalSpacing(2)
            for w, r, c, *span in cells:
                g.addWidget(w, r, c, *(span or (1, 1)))
            return box
        self.font.setMinimumWidth(170)
        self.shx_btn = QPushButton("SHX-Schrift laden …")
        self.shx_btn.setToolTip("Lädt eine AutoCAD-Einlinienschrift (.shx) und legt sie im Benutzerordner "
                                "(~/.laserwerk/fonts/) ab. Sie erscheint danach in der Schriftliste mit \"(Einlinie)\".")
        self.shx_btn.clicked.connect(self.load_shx)
        groups = [
            group([(lab("Font"), 0, 0), (self.font, 0, 1, 1, 3), (lab("Height"), 0, 4), (self.height, 0, 5),
                   (self.bold, 1, 1), (self.italic, 1, 2), (self.upper, 1, 3), (self.shx_btn, 1, 4, 1, 2)]),
            group([(self.welded, 0, 0), (self.distort, 1, 0), (lab("HSpace"), 0, 1), (self.hspace, 0, 2),
                   (lab("VSpace"), 1, 1), (self.vspace, 1, 2)]),
            group([(lab("Align X"), 0, 0), (self.align_x, 0, 1), (lab("Align Y"), 1, 0), (self.align_y, 1, 1)]),
            group([(self.mode, 0, 0, 1, 2), (lab("Offset"), 1, 0), (self.offset, 1, 1),
                   (lab("Bend"), 0, 2), (self.bend, 0, 3)]),
        ]
        for i, box in enumerate(groups):
            if i:
                self.addSeparator()
            self.addWidget(box)
        # last_key: the field behind the latest change; typing: it came from the keyboard
        # (the field has the focus), so further keystrokes in the same field form one undo step
        self.last_key, self.typing = None, False
        self.font.currentFontChanged.connect(lambda *_: self._font_changed())
        for k in ("height", "hspace", "vspace", "bend", "offset"):
            w = getattr(self, k)
            w.valueChanged.connect(lambda *_, k=k, w=w: self._emit_key(k, w))
            w.editingFinished.connect(self.committed.emit)
        if self.font.lineEdit() is not None:
            self.font.lineEdit().editingFinished.connect(self.committed.emit)
        self.mode.currentIndexChanged.connect(lambda *_: self._emit_key("var_mode", None))
        for k in ("align_x", "align_y"):
            getattr(self, k).currentIndexChanged.connect(lambda *_, k=k: self._emit_key(k, None))
        for k in ("bold", "italic", "upper", "distort", "welded"):
            getattr(self, k).toggled.connect(lambda *_, k=k: self._emit_key(k, None))

    def _sync_single(self):
        """Einlinienschrift: Fett und Verschmelzen (Welded) haben keine Wirkung und sind ausgegraut."""
        from ..core.singleline import is_single_line
        single = is_single_line(self.font.currentFamily())
        for w in (self.bold, self.welded):
            w.setEnabled(not single)
        return single

    def _font_changed(self):
        if self._updating:
            return
        self._sync_single()
        self.font.remember_current()
        self._emit_key("font", self.font)

    def load_shx(self):
        """SHX-Datei wählen, in ~/.laserwerk/fonts/ kopieren, Liste neu laden, Schrift wählen."""
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from ..core import singleline
        path, _ = QFileDialog.getOpenFileName(self, "SHX-Schrift laden", "", "AutoCAD-Schriften (*.shx)")
        if not path:
            return
        try:
            name = singleline.install_shx(path)
        except (OSError, ValueError, Exception) as e:
            QMessageBox.warning(self, "SHX-Schrift laden", f"Die Schrift konnte nicht geladen werden: {e}")
            return
        self.font.reload(name)
        self._font_changed()

    def values(self) -> dict:
        ""
        v = {"font": self.font.currentFamily(), "height": self.height.value(),
             "hspace": self.hspace.value(), "vspace": self.vspace.value(),
             "align_x": self.align_x.currentData(), "align_y": self.align_y.currentData(),
             "bold": self.bold.isChecked(), "italic": self.italic.isChecked(), "upper": self.upper.isChecked(),
             "distort": self.distort.isChecked(), "welded": self.welded.isChecked(), "bend": self.bend.value(),
             "var_mode": self.mode.currentData()}
        if self.offset.isEnabled():
            v["path_offset"] = self.offset.value()
        return v

    def load(self, p: dict):
        from ..core.textpath import shape_params
        self._updating = True
        q = dict(shape_params(p), font=p.get("font", "Arial"), height=p.get("height", 25.0))
        self.font.setCurrentFont(QFont(q["font"]))
        self._sync_single()
        self.height.setValue(float(q["height"]))
        self.hspace.setValue(float(q.get("hspace", 0.0)))
        self.vspace.setValue(float(q.get("vspace", 0.0)))
        self.align_x.setCurrentIndex(max(0, self.align_x.findData(q.get("align_x", "middle"))))
        self.align_y.setCurrentIndex(max(0, self.align_y.findData(q.get("align_y", "middle"))))
        for w, k in ((self.bold, "bold"), (self.italic, "italic"), (self.upper, "upper"),
                     (self.distort, "distort"), (self.welded, "welded")):
            w.setChecked(bool(q.get(k, False)))
        self.bend.setValue(float(q.get("bend") or 0.0))
        from ..core.tools12 import var_mode_of
        self.mode.setCurrentIndex(max(0, self.mode.findData(var_mode_of(p))))
        on_path = bool(p.get("path_ref") or p.get("on_path"))
        self.offset.setEnabled(on_path)
        self.offset.setValue(float(p.get("path_offset") or 0.0) if on_path else 0.0)
        self._updating = False

    def _emit_key(self, key, widget):
        if self._updating:
            return
        from PySide6.QtWidgets import QApplication
        fw = QApplication.focusWidget()
        self.last_key = key
        self.typing = widget is not None and fw is not None and (fw is widget or widget.isAncestorOf(fw))
        self.changed.emit(self.values())

    def _emit(self, *_):
        if not self._updating:
            self.last_key, self.typing = None, False
            self.changed.emit(self.values())


def shape_size(s) -> tuple[float, float]:
    """Width and height Shape Properties shows: a rectangle's or ellipse's own size
    (w, h or 2 rx, 2 ry times the scale of its axes), else the bounding box."""
    import math
    a, b, c, d = s.xform[:4]
    if s.kind == "rect":
        return s.params["w"] * math.hypot(a, b), s.params["h"] * math.hypot(c, d)
    if s.kind == "ellipse":
        return 2 * s.params["rx"] * math.hypot(a, b), 2 * s.params["ry"] * math.hypot(c, d)
    bb = s.bounds() or (0, 0, 0, 0)
    return bb[2] - bb[0], bb[3] - bb[1]


IMAGE_KEYS = (("gamma", "Gamma", 0.1, 5.0, 1.0, 2), ("contrast", "Contrast", -100.0, 100.0, 0.0, 0),
              ("brightness", "Brightness", -100.0, 100.0, 0.0, 0),
              ("enh_radius", "Enhance Radius", 0.0, 50.0, 0.0, 1),
              ("enh_amount", "Enhance Amount", 0.0, 500.0, 0.0, 0),
              ("denoise", "Enhance Denoise", 0.0, 10.0, 0.0, 0))

# rows per shape type (besides Cut Order Priority, Power Scale and Locked for all)
TYPE_ROWS = {
    "rect": ("width", "height", "cr"),
    "ellipse": ("width", "height"),
    "polygon": ("width", "height", "sides"),
    "star": ("width", "height", "points", "ratio", "bulge"),
    "path": ("width", "height"),
    "text": ("max_width", "squeeze", "ignore_empty", "path_offset", "var_offset"),
    "bitmap": tuple(k for k, *_ in IMAGE_KEYS),
}


class ShapePropertiesPanel(QWidget):
    """Empty without a selection. For all: Cut Order Priority, Power Scale, Locked;
    rectangle W/H/Corner Radius, ellipse W/H, polygon Sides, star Points/Ratio/Bulge,
    text Max Width/Squeeze/Ignore Empty Vars/Offset (on a path), image Gamma/Contrast/
    Brightness/Enhance. Several shapes: the values they share; a change goes to all."""
    edited = Signal(str, object)       # key, value

    MIXED = "–"

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        bind(self.empty, "shape.empty")
        v.addWidget(self.empty)
        self.count = QLabel("")
        v.addWidget(self.count)
        self.box = QWidget()
        self.form = QFormLayout(self.box)
        v.addWidget(self.box)
        v.addStretch(1)
        self._updating = False
        self.shapes: list = []
        self.shape = None

        def dspin(lo, hi, suffix="", dec=3):
            s = ExactSpin()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSuffix(suffix)
            s.setKeyboardTracking(False)
            return s

        def ispin(lo, hi):
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setKeyboardTracking(False)
            return s
        self.w = {
            "priority": ispin(-1000, 1000), "power_scale": dspin(0, 100, " %", 1), "locked": QCheckBox(),
            "width": dspin(0.001, 100000, " mm"), "height": dspin(0.001, 100000, " mm"),
            "cr": dspin(-10000, 10000, " mm"), "sides": ispin(3, 100), "points": ispin(3, 100),
            "ratio": dspin(0.01, 1.0, "", 3), "bulge": dspin(-1.0, 1.0, "", 3),
            "max_width": dspin(0, 100000, " mm"),
            "squeeze": QCheckBox(), "ignore_empty": QCheckBox(),
            "path_offset": dspin(-100000, 100000, " mm"),
            "var_offset": ispin(-1000000, 1000000),
        }
        self.w["ratio"].setSingleStep(0.05)
        self.w["bulge"].setSingleStep(0.05)
        for k, _label, lo, hi, _default, dec in IMAGE_KEYS:
            self.w[k] = dspin(lo, hi, "", dec)
        self._min = {k: w.minimum() for k, w in self.w.items() if not isinstance(w, QCheckBox)}
        for k, w in self.w.items():
            lab = QLabel()
            bind(lab, "shape." + k)
            for x in (lab, w):
                bind(x, f"shape.{k}.tip", "toolTip")
            self.form.addRow(lab, w)
            if isinstance(w, QCheckBox):
                w.stateChanged.connect(lambda st, k=k, w=w: self._check(k, w))
            else:
                w.valueChanged.connect(lambda v, k=k: self._edit(k, v))
        self.show_for(None)

    def _row(self, key, on):
        w = self.w[key]
        w.setVisible(on)
        lab = self.form.labelForField(w)
        if lab:
            lab.setVisible(on)

    # ------------------------------------------------------------ values
    def _set(self, key, values):
        """Show one value, or a dash when the shapes differ."""
        w = self.w[key]
        if isinstance(w, QCheckBox):
            same = all(bool(x) == bool(values[0]) for x in values)
            w.setTristate(not same)
            w.setCheckState(Qt.PartiallyChecked if not same else Qt.Checked if values[0] else Qt.Unchecked)
            return
        vals = [float(x) for x in values]
        same = all(abs(x - vals[0]) <= 1e-9 for x in vals)
        lo = self._min[key]
        if same:
            w.setSpecialValueText("")
            w.setMinimum(lo)
            w.setValue(vals[0] if isinstance(w, QDoubleSpinBox) else int(round(vals[0])))
        else:
            step = 1 if isinstance(w, QSpinBox) else 10 ** -w.decimals()
            w.setMinimum(lo - step)
            w.setSpecialValueText(self.MIXED)
            w.setValue(w.minimum())

    def mixed(self, key) -> bool:
        w = self.w[key]
        if isinstance(w, QCheckBox):
            return w.checkState() == Qt.PartiallyChecked
        return w.value() < self._min[key]

    def show_for(self, shapes):
        from ..core.edit import prim_of, shape_type
        if shapes is None:
            shapes = []
        elif not isinstance(shapes, (list, tuple)):
            shapes = [shapes]
        self._updating = True
        self.shapes = list(shapes)
        self.shape = shapes[0] if len(shapes) == 1 else None
        self.empty.setVisible(not shapes)
        self.box.setVisible(bool(shapes))
        self.count.setVisible(len(shapes) > 1)
        bind(self.count, "shape.count", n=len(shapes))
        types = {shape_type(s) for s in shapes}
        common = next(iter(types)) if len(types) == 1 else None
        rows = set(TYPE_ROWS.get(common, ()))
        if common == "text" and not all(s.params.get("path_ref") or s.params.get("on_path") for s in shapes):
            rows.discard("path_offset")
        if common == "text" and not all(s.params.get("variable") for s in shapes):
            rows.discard("var_offset")
        for k in self.w:
            self._row(k, k in ("priority", "power_scale", "locked") or k in rows)
        if shapes:
            P = [s.params for s in shapes]
            self._set("priority", [int(p.get("priority", 0) or 0) for p in P])
            self._set("power_scale", [float(p.get("power_scale", 100.0)) for p in P])
            self._set("locked", [bool(p.get("locked")) for p in P])
            if "width" in rows:
                sizes = [shape_size(s) for s in shapes]
                self._set("width", [max(0.001, w) for w, _ in sizes])
                self._set("height", [max(0.001, h) for _, h in sizes])
            if "cr" in rows:
                self._set("cr", [float(p.get("cr", 0.0)) for p in P])
            prims = [prim_of(s) or {} for s in shapes]
            if "sides" in rows:
                self._set("sides", [int(q.get("sides", 6)) for q in prims])
            if "points" in rows:
                self._set("points", [int(q.get("points", 5)) for q in prims])
                self._set("ratio", [float(q.get("ratio", 0.5)) for q in prims])
                self._set("bulge", [float(q.get("bulge", 0.0)) for q in prims])
            if common == "text":
                self._set("max_width", [float(p.get("max_width", 0.0) or 0.0) for p in P])
                self._set("squeeze", [bool(p.get("squeeze")) for p in P])
                self._set("ignore_empty", [bool(p.get("ignore_empty")) for p in P])
                self._set("path_offset", [float(p.get("path_offset", 0.0) or 0.0) for p in P])
                self._set("var_offset", [int(p.get("var_offset", 0) or 0) for p in P])
            if common == "bitmap":
                for k, _l, _lo, _hi, default, _d in IMAGE_KEYS:
                    self._set(k, [float(p.get(k, default)) for p in P])
        self._updating = False

    def _check(self, key, w):
        if self._updating or not self.shapes:
            return
        if w.checkState() == Qt.PartiallyChecked:
            return
        if w.isTristate():
            self._updating = True
            w.setTristate(False)
            self._updating = False
        self.edited.emit(key, w.checkState() == Qt.Checked)

    def _edit(self, key, value):
        if self._updating or not self.shapes:
            return
        if value < self._min[key]:         # the "different values" mark itself
            return
        self.edited.emit(key, value)
