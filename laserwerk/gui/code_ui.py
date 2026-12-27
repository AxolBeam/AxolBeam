""
from __future__ import annotations

import copy
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QWidget)

from ..core import tools12 as T
from .pattern_ui import BURNT, WOOD
from .tool_window import Picture, ToolDialog, bind, ispin, on_change, spin, t

VT_DEFAULT_FMT = {"serial": "0ddd", "datetime": "dd.MM.yyyy", "merge": "%0", "cutsetting": "P 's' s",
                  "laserwerk": "%3n", "normal": ""}
COUNTING = ("serial", "merge", "laserwerk")         # these change from job to job


def core_text(message: str) -> str:
    """A sentence of the core (German) in the language of the window."""
    from . import i18n_de
    if i18n_de.LANGUAGE == "en":
        from .i18n_en_dialogs import en_of
        return en_of(message)
    return message


def _row(*widgets, stretch: int | None = None) -> QWidget:
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    for i, w in enumerate(widgets):
        h.addWidget(w, 1 if i == stretch else 0)
    if stretch is None:
        h.addStretch(1)
    return box


# ====================================================================== variable text
class TagPicture(Picture):
    """The next workpieces as small wooden tags; the first one is the one that is burnt now."""

    def __init__(self, parent=None):
        super().__init__(120, parent)
        self.texts: list[str] = []
        self.empty = ""

    def show_texts(self, texts: list[str], empty: str = "") -> None:
        self.texts, self.empty = texts, empty
        self.update()

    def draw(self, p, r, pal):
        if not any(self.texts):
            p.setPen(pal["warn"])
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, self.empty)
            return
        n = len(self.texts)
        gap = 12.0
        w = min(190.0, (r.width() - gap * (n - 1)) / n)
        h = min(62.0, r.height() - 24)
        x = r.center().x() - (w * n + gap * (n - 1)) / 2
        y = r.top() + (r.height() - 22 - h) / 2
        small = p.font()
        for i, text in enumerate(self.texts):
            tag = QRectF(x + i * (w + gap), y, w, h)
            p.setOpacity(1.0 if i == 0 else 0.62)
            p.setPen(QPen(pal["accent"] if i == 0 else QColor("#a87d45"), 2.5 if i == 0 else 1.2))
            p.setBrush(WOOD)
            p.drawRoundedRect(tag, 6, 6)
            p.setBrush(pal["ground"])
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(tag.left() + 11, tag.center().y()), 4, 4)
            f = p.font()
            f.setBold(True)
            inside = tag.adjusted(20, 4, -8, -4)
            for px in range(24, 9, -1):
                f.setPixelSize(px)
                if QFontMetricsF(f).horizontalAdvance(text) <= inside.width():
                    break
            p.setFont(f)
            p.setPen(BURNT)
            p.drawText(inside, Qt.AlignCenter, QFontMetricsF(f).elidedText(text, Qt.ElideRight, inside.width()))
            p.setFont(small)
            p.setPen(pal["text"] if i == 0 else pal["soft"])
            p.drawText(QRectF(tag.left(), tag.bottom() + 4, w, 18), Qt.AlignCenter,
                       t("var.now") if i == 0 else t("var.then"))
        p.setOpacity(1.0)


class VarTextWindow(ToolDialog):
    """Window > Variable Text: what the text shall show (number, list, date ...), only the fields that belong to it,
    and the next outputs as a picture. The counter itself lives in win.vartext, shared with the panel."""

    WIDTH = 560

    def __init__(self, win):
        super().__init__(win, "var")
        self.setModal(False)
        vt = win.vartext
        self.picture = TagPicture(self)
        self.body.addWidget(self.picture)
        self.b_prev = self.button("var.prev", lambda: win.advance_vartext(-1))
        self.b_next = self.button("var.next", lambda: win.advance_vartext(1))
        self.b_reset = self.button("var.reset", lambda: win.reset_vartext())
        self.nav = _row(self.b_prev, self.b_next, self.b_reset)
        self.body.addWidget(self.nav)

        f = self.main = self.form()
        self.mode = QComboBox()
        for m in T.VAR_MODES:
            if m != "normal":
                self.mode.addItem("", m)
        f.row("var.mode", self.mode)
        self.csv = QLabel()
        self.csv.setWordWrap(True)
        self.b_csv = self.button("var.csv.open", self._csv)
        self.b_csv_clear = self.button("var.csv.clear", self._csv_clear)
        self.csv_row = f.row("var.csv", _row(self.csv, self.b_csv, self.b_csv_clear, stretch=0))
        big = 999999999
        self.cur, self.start, self.end = ispin(-big, big, vt.current), ispin(-big, big, vt.start), ispin(-big, big, vt.end)
        self.step = ispin(-100000, 100000, vt.step)
        f.row("var.current", self.cur)
        self.fmt = QLineEdit(VT_DEFAULT_FMT["serial"])
        f.row("var.format", self.fmt)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: gray")
        f.row("", self.hint)
        self.auto = QCheckBox()
        bind(self.auto, "var.auto")
        self.auto.setChecked(vt.auto_advance)
        f.row("", self.auto, "var.auto.tip")

        m = self.extra = self.more()
        g = self.more_form = self.form(m.body)
        g.row("var.start", self.start)
        g.row("var.end", self.end)
        g.row("var.step", self.step)
        self.delim, self.enc = QComboBox(), QComboBox()
        for d in T.CSV_DELIMS:
            self.delim.addItem("", d)
        for e in T.CSV_ENCODINGS:
            self.enc.addItem("", e)
        self.delim.setCurrentIndex(max(0, self.delim.findData(vt.csv_delimiter)))
        self.enc.setCurrentIndex(max(0, self.enc.findData(vt.csv_encoding)))
        g.row("var.delim", self.delim)
        g.row("var.enc", self.enc)
        self.header = QCheckBox()
        bind(self.header, "var.header")
        self.header.setChecked(vt.csv_header)
        g.row("", self.header, "var.header.tip")
        self.b_test = QPushButton()
        bind(self.b_test, "var.test")
        bind(self.b_test, "var.test.tip", "toolTip")
        self.b_test.setAutoDefault(False)
        self.b_test.pressed.connect(self._test)
        self.b_test.released.connect(self.show_next)
        self.b_bake = self.button("var.bake", self._bake, "var.bake.tip")
        m.body.addWidget(_row(self.b_test, self.b_bake))
        self.footer(primary=("var.apply", self._make), close="tool.close")

        self._names()
        on_change(self, self._names)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        for w in (self.start, self.end, self.cur, self.step):
            w.valueChanged.connect(self._sync)
        self.auto.toggled.connect(self._sync)
        self.fmt.textChanged.connect(self._sync)
        for w in (self.delim, self.enc):
            w.currentIndexChanged.connect(self._csv_reload)
        self.header.toggled.connect(self._csv_reload)
        self._mode_changed()

    # ---------------------------------------------------------------- texts that no property holds
    def _names(self):
        for i in range(self.mode.count()):
            self.mode.setItemText(i, t("var.mode." + self.mode.itemData(i)))
        for i, k in enumerate(("auto", "comma", "semicolon", "tab", "bar")):
            self.delim.setItemText(i, t("var.delim." + k))
        for i, k in enumerate(("auto", "utf8", "ansi", "utf16")):
            self.enc.setItemText(i, t("var.enc." + k))
        self._csv_name()
        self.hint.setText(t("var.hint." + self.mode.currentData()))
        self.show_next()

    def _csv_name(self):
        vt = self.win.vartext
        name = os.path.basename(vt.csv_path)
        self.csv.setText(t("var.csv.file", name=name, n=len(vt._rows)) if name else t("var.csv.none"))
        self.csv.setToolTip(core_text(vt.csv_info) if name else "")
        self.b_csv_clear.setVisible(bool(name))

    def _mode_changed(self, *_):
        m = self.mode.currentData()
        if self.fmt.text() in VT_DEFAULT_FMT.values():
            self.fmt.setText(VT_DEFAULT_FMT.get(m, ""))
        self.hint.setText(t("var.hint." + m))
        count, csv = m in COUNTING, m in ("merge", "laserwerk")
        self.nav.setVisible(count)
        for w in (self.cur, self.auto):
            self.main.show_row(w, count)
        self.main.show_row(self.csv_row, csv)
        for w in (self.start, self.end, self.step):
            self.more_form.show_row(w, count)
        for w in (self.delim, self.enc, self.header):
            self.more_form.show_row(w, csv)
        self._sync()
        if self.isVisible():
            self.fit()

    # ---------------------------------------------------------------- state
    def load_from(self, vt):
        """Fields from the state (after Next / Previous / Reset / loading a project)."""
        for w, v in ((self.start, vt.start), (self.end, vt.end), (self.cur, vt.current), (self.step, vt.step)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self.auto.blockSignals(True)
        self.auto.setChecked(vt.auto_advance)
        self.auto.blockSignals(False)
        self._csv_name()
        self.show_next()

    def load_text(self, s) -> None:
        """Mode and pattern of a text that is variable already, so that applying does not overwrite them."""
        i = self.mode.findData(T.var_mode_of(s.params))
        if s.params.get("variable") and i >= 0:
            self.mode.setCurrentIndex(i)
            self.fmt.setText(s.params.get("format", ""))

    def _sync(self, *_):
        vt = self.win.vartext
        vt.start, vt.end, vt.current, vt.step = self.start.value(), self.end.value(), self.cur.value(), self.step.value()
        vt.auto_advance = self.auto.isChecked()
        self.show_next()
        self.win.refresh_vartext()

    def _params(self) -> dict:
        return {"variable": True, "var_mode": self.mode.currentData(), "format": self.fmt.text()}

    def _expr_output(self) -> str:
        return self.win.render_vartext(self._params(), self.win.current_layer)

    def show_next(self) -> None:
        """The outputs of this and the next workpieces; the counter itself stays where it is."""
        out = [self._expr_output()]
        if self.mode.currentData() in COUNTING:
            vt = copy.copy(self.win.vartext)
            for _ in range(2):
                vt.advance(1)
                if vt.current == self.win.vartext.current:
                    break                                   # only one number in the range
                out.append(T.render_variable(self._params(), vt, self.win.doc, self.win.current_layer))
        no_file = self.mode.currentData() == "merge" and not self.win.vartext.csv_path
        self.picture.show_texts(out, t("var.empty.csv" if no_file else "var.empty"))

    # ---------------------------------------------------------------- buttons
    def _test(self):
        texts = [s for s in self.win.canvas.selected_shapes() if s.kind == "text" and s.params.get("variable")] or \
            [s for s in self.win.doc.shapes if s.kind == "text" and s.params.get("variable")]
        self.say(" | ".join(self.win.render_vartext(s.params, s.layer) for s in texts[:6]) or t("var.test.none"), "soft")

    def _bake(self):
        only_sel = bool(QApplication.keyboardModifiers() & Qt.ShiftModifier)
        n = self.win.bake_vartext(only_selected=only_sel)
        self.say(t("var.baked", n=n) if n else t("var.test.none"), "ok" if n else "warn")

    def _csv(self, path: str | None = None):
        p = path
        if p is None:
            p, _ = QFileDialog.getOpenFileName(self, t("var.csv.open"), "", "CSV (*.csv *.txt)")
        if p:
            self._load_csv(p)

    def _load_csv(self, p):
        vt = self.win.vartext
        try:
            vt.load_csv(p, encoding=self.enc.currentData(), delimiter=self.delim.currentData(),
                        header=self.header.isChecked())
        except ValueError as e:
            self.say(core_text(str(e)), "bad")
            return
        self.say("")
        self.load_from(vt)
        self._sync()

    def _csv_reload(self, *_):
        vt = self.win.vartext
        vt.csv_delimiter, vt.csv_encoding = self.delim.currentData(), self.enc.currentData()
        vt.csv_header = self.header.isChecked()
        if vt.csv_path:
            self._load_csv(vt.csv_path)

    def _csv_clear(self):
        self.win.vartext.clear_csv()
        self.load_from(self.win.vartext)
        self._sync()

    def _make(self):
        n = self.win.make_variable_text(self.fmt.text(), self.mode.currentData())
        self.say(t("var.applied", n=n) if n else t("var.select"), "ok" if n else "warn")


# ====================================================================== bar code
class CodePicture(Picture):
    """The code as it will lie on the wood, or the reason why there is none."""

    def __init__(self, parent=None):
        super().__init__(200, parent)
        self.path, self.box, self.error = None, None, ""

    def show_code(self, shape, error: str = "") -> None:
        self.error, self.path, self.box = error, None, None
        if shape is not None:
            self.path = QPainterPath()
            self.path.setFillRule(Qt.OddEvenFill)
            for pts, closed in shape.polylines(0.1):
                for i, (x, y) in enumerate(pts):
                    self.path.lineTo(x, y) if i else self.path.moveTo(x, y)
                if closed:
                    self.path.closeSubpath()
            self.box = shape.bounds()
        self.update()

    def draw(self, p, r, pal):
        if self.path is None:
            p.setPen(pal["warn"])
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, self.error)
            return
        x0, y0, x1, y1 = self.box
        w, h = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
        k = min((r.width() - 60) / w, (r.height() - 50) / h)
        c = r.center()
        plate = QRectF(c.x() - w * k / 2 - 18, c.y() - h * k / 2 - 18 - 8, w * k + 36, h * k + 36)
        p.setPen(QPen(QColor("#a87d45"), 1.5))
        p.setBrush(WOOD)
        p.drawRoundedRect(plate, 5, 5)
        p.setPen(pal["soft"])
        p.drawText(QRectF(r.left(), plate.bottom() + 2, r.width(), 18), Qt.AlignCenter, f"{w:.1f} × {h:.1f} mm")
        p.save()
        p.translate(c.x() - (x0 + x1) / 2 * k, c.y() - 8 + (y0 + y1) / 2 * k)
        p.scale(k, -k)
        p.setRenderHint(p.RenderHint.Antialiasing, False)       # the modules touch without thin gaps
        p.fillPath(self.path, BURNT)
        p.restore()


class BarcodeDialog(ToolDialog):
    """Kind, content, size and the finished code. With kind given it changes the code in the drawing."""

    WIDTH = 460

    def __init__(self, win, kind=None, data=None, size=None, quiet=None):
        super().__init__(win, "barcode")
        self.quiet = 2 if quiet is None else int(quiet)
        if kind:
            bind(self, "barcode.edit.title", "windowTitle")
        self.picture = CodePicture(self)
        self.body.addWidget(self.picture)
        f = self.form()
        self.kind = QComboBox()
        for k in T.BARCODES:
            self.kind.addItem(T.BARCODE_LABEL[k], k)
        if kind:
            self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        self.data = QLineEdit(data if data is not None else "AxolBeam")
        self.size = spin(2, 500, size or 25, 1, " mm")
        f.row("barcode.data", self.data)
        f.row("barcode.kind", self.kind)
        f.row("barcode.size", self.size)
        self.footer(primary=("barcode.change" if kind else "barcode.insert", self.accept))
        self.kind.currentIndexChanged.connect(self.show_code)
        self.data.textChanged.connect(self.show_code)
        self.size.valueChanged.connect(self.show_code)
        on_change(self, self.show_code)
        if win.doc.layer(win.current_layer).mode != "fill" and not kind:
            self.say(t("barcode.fill"), "warn")
        self.show_code()

    def show_code(self, *_):
        shape, error = None, ""
        try:
            shape = T.barcode_shape(self.kind.currentData(), self.data.text(), self.size.value(), 0, 0, 0, quiet=self.quiet)
        except Exception as e:      # noqa: BLE001 - content the code cannot carry, also from the libraries
            error = core_text(str(e))
        self.picture.show_code(shape, error)
        self.b_main.setEnabled(shape is not None)
