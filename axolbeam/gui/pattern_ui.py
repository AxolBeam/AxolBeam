"""Material test and the test patterns (focus, line interval, kerf): a picture of the very pattern that will be
burned, the few values that matter, everything else behind "Mehr Einstellungen". Speed and power are always in
view and those last used with this laser. The next step is the place (pattern_place.py). Output goes through
MainWindow.run_test_doc, so preview, frame and start are those of the main window with all their checks."""
from __future__ import annotations

import json
from dataclasses import asdict

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                               QMessageBox, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..core import tools12 as T
from ..core.gcode import own_z
from ..core.document import Document
from . import burn_place, last_values
from .texts import bind, t
from .pattern_place import PatternPlaceDialog, height_word, leaves_height
from .tool_window import Form, Picture, ToolDialog, ispin, load_json, save_json, spin

WOOD, BURNT = QColor("#d9b27c"), QColor("#2b1608")


def _no_prompts() -> bool:
    import os
    return bool(os.environ.get("AXOLBEAM_NO_PROMPTS"))


class PatternPicture(Picture):
    """A test document as it will look on wood: the more energy a field gets, the darker it is."""

    def __init__(self, height=230, parent=None):
        super().__init__(height, parent)
        self.doc, self.error, self.box = None, "", None
        self._items: list = []

    def show_doc(self, doc: Document | None, error: str = "") -> None:
        self.doc, self.error, self.box = doc, error, None
        self._items = []
        if doc is not None:
            energy = {i: l.max_power * l.passes / max(1e-9, l.speed) / (max(1e-3, l.interval) if l.mode == "fill" else 1.0)
                      for i, l in doc.layers.items() if l.name not in ("Text", "Border")}
            top = max(energy.values(), default=1.0) or 1.0
            self.box = doc.bounds()
            for s in doc.shapes:
                l = doc.layers[s.layer]
                dark = 0.25 + 0.75 * min(1.0, energy.get(s.layer, top) / top)
                if s.kind == "text":
                    self._items.append(("text", s, dark, l))
                else:
                    self._items.append(("shape", s.polylines(0.1), dark, l))
        self.update()

    @staticmethod
    def _tone(k: float) -> QColor:
        return QColor(*(int(a + (b - a) * k) for a, b in zip(WOOD.getRgb()[:3], BURNT.getRgb()[:3])))

    def draw(self, p, r, pal):
        if self.doc is None or not self.box:
            p.setPen(pal["warn"])
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, self.error)
            return
        x0, y0, x1, y1 = self.box
        pad = 0.06 * max(x1 - x0, y1 - y0) + 1.0
        x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
        k = min(r.width() / (x1 - x0), r.height() / (y1 - y0))
        ox, oy = r.center().x() - (x0 + x1) / 2 * k, r.center().y() + (y0 + y1) / 2 * k

        def at(x, y):
            return QPointF(ox + x * k, oy - y * k)
        p.setPen(QPen(QColor("#a87d45"), 1.5))
        p.setBrush(WOOD)
        p.drawRoundedRect(QRectF(at(x0, y1), at(x1, y0)), 4, 4)
        for kind, what, dark, l in self._items:
            col = self._tone(dark)
            if kind == "text":
                h = float(what.params["height"]) * k
                if h < 5:
                    continue                    # too small to read: rather nothing than a smear
                f = QFont("Arial")
                f.setPixelSize(max(6, int(h * 1.25)))
                p.setFont(f)
                p.setPen(BURNT)
                p.save()
                p.translate(at(what.xform[4], what.xform[5]))
                import math
                p.rotate(-math.degrees(math.atan2(what.xform[1], what.xform[0])))
                flag = Qt.AlignRight if what.params.get("align_x") == "right" else Qt.AlignHCenter
                p.drawText(QRectF(-400 if flag == Qt.AlignRight else -200, -h, 400, 2 * h), flag | Qt.AlignVCenter,
                           what.params["text"])
                p.restore()
                continue
            path = QPainterPath()
            for pts, closed in what:
                for i, q in enumerate(pts):
                    path.lineTo(at(*q)) if i else path.moveTo(at(*q))
                if closed:
                    path.closeSubpath()
            if l.mode == "fill":
                p.fillPath(path, col)
            else:
                # out of focus a line gets wide and pale; in focus it is thin and dark
                off = abs(float(getattr(l, "z_offset", 0.0) or 0.0))
                pen = QPen(self._tone(max(0.35, 1.0 - 0.25 * off)) if off else col, 1.4 + 2.2 * off)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)


class _RunDialog(ToolDialog):
    """Buttons both windows share: close, more (preview, save G-code, into the document) and the one that goes on."""

    LIMITS = ((1.0, 100000.0), (0.0, 100.0))

    def run_footer(self) -> None:
        self.b_close = self.button("tool.close", self.accept)
        self.foot.addWidget(self.b_close)
        b = QToolButton()
        bind(b, "pattern.more")
        b.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b)
        for key, what in (("pattern.preview", "preview"), ("pattern.save", "save"),
                          ("pattern.insert", "insert")):
            a = m.addAction("")
            bind(a, key)
            a.triggered.connect(lambda _=False, w=what: self.run(w))
        b.setMenu(m)
        self.foot.addWidget(b)
        self.foot.addStretch(1)
        self.b_main = self.button("pattern.next", self.go, primary=True)
        self.foot.addWidget(self.b_main)
        self._later = QTimer(self)              # the picture follows the fields, once per pause in typing
        self._later.setSingleShot(True)
        self._later.setInterval(120)
        self._later.timeout.connect(self.redraw)

    def watch(self, *widgets) -> None:
        for w in widgets:
            for name in ("valueChanged", "currentIndexChanged", "toggled", "textChanged"):
                sig = getattr(w, name, None)
                if sig is not None:
                    sig.connect(self.changed)
                    break

    def changed(self, *_):
        self._later.start()

    def recall(self) -> None:
        """Speed and power as last burnt with this laser."""
        for kind, (speed, power) in self.burns().items():
            kept = last_values.last(getattr(self.win.device, "name", ""), kind, self.LIMITS)
            if kept is not None:
                speed.setValue(kept[0])
                power.setValue(kept[1])

    def go(self) -> None:
        """The values are fine: now the place, then the start."""
        from .number_field import commit_typing
        if not commit_typing():
            return
        if (getattr(self.win, "rotary", None) or {}).get("enabled"):    # Y is the angle there, a place on the bed says nothing
            self.say(t("pattern.rotary"))
            return
        if burn_place.over_pi(self.win.drv_now()):
            self.say(t("pattern.pi"))
            return
        self.redraw()
        if not self.b_main.isEnabled():
            return
        for kind, (speed, power) in self.burns().items():
            last_values.keep(getattr(self.win.device, "name", ""), kind, speed.value(), power.value())
        doc = self.finished_doc()
        if own_z(self.win.device) or not self.needs_height() and leaves_height(self.win, doc):
            self.say(height_word(self.win.device))
            return
        dlg = PatternPlaceDialog(self.win, doc, measure=self.needs_height())
        try:
            if dlg.exec():
                self.run("start", doc)
        finally:
            dlg.deleteLater()

    def needs_height(self) -> bool:
        return False

    def fits(self, doc) -> str:
        """"" or the sentence that the pattern is larger than the bed. Where it goes comes in the next step."""
        b = doc.bounds() if doc is not None else None
        if b and (b[2] - b[0] > self.win.doc.width + 1e-6 or b[3] - b[1] > self.win.doc.height + 1e-6):
            return t("pattern.outside")
        return ""

    def size_text(self, doc) -> str:
        b = doc.bounds()
        return t("pattern.size", w=f"{b[2] - b[0]:.0f}", h=f"{b[3] - b[1]:.0f}") if b else ""


UNIT = {"power": (" %", 1, 100.0), "speed": (" mm/min", 0, 100000.0), "interval": (" mm", 3, 5.0), "passes": (" ×", 0, 50.0)}


class MaterialTestDialog(_RunDialog):
    PRESETS = "material_test_presets.json"
    WIDTH = 640

    def __init__(self, win):
        super().__init__(win, "mtest")
        self.body.addWidget(self.button("fine.title", self._fine))
        self.preset = QComboBox()
        self._fill_presets()
        self.preset.activated.connect(self._load_preset)
        self.form().row("mtest.preset", self.preset, "mtest.preset.tip")
        self.pic = PatternPicture(250)
        self.body.addWidget(self.pic, 1)
        self.size_line = QLabel("")
        self.body.addWidget(self.size_line)
        # the grid: from, to and how many fields, for the columns and the rows
        self.ax, self.ax_name = {}, {}
        grid = self.form()
        for name, param, cnt, lo, hi in (("x", "power", 10, 10, 100), ("y", "speed", 10, 1000, 6000)):
            p = QComboBox()
            for k in T.PARAMS:
                p.addItem("", k)
            p.setCurrentIndex(T.PARAMS.index(param))
            mn, mx, c = spin(0, 100000, lo, 3), spin(0, 100000, hi, 3), ispin(1, 50, cnt)
            row = QHBoxLayout()
            for key, w in (("mtest.from", mn), ("mtest.to", mx), ("mtest.count", c)):
                lab = QLabel()
                bind(lab, key)
                row.addWidget(lab)
                row.addWidget(w, 1)
            lab = QLabel()
            self.ax_name[name] = lab
            grid.lay.addRow(lab, row)
            self.ax[name] = (p, c, mn, mx)
            p.currentIndexChanged.connect(lambda _=0, n=name: self._unit(n))
        self.power, self.speed = spin(0, 100, 30, 1, " %"), spin(1, 100000, 3000, 0, " mm/min")
        self.fixed_form = {}
        for k, w in (("speed", self.speed), ("power", self.power)):
            grid.row("mtest.p." + k, w, "mtest.fixed.tip")
            self.fixed_form[k] = grid
        self.tpower, self.tspeed = spin(0, 100, 15, 1, " %"), spin(1, 100000, 3000, 0, " mm/min")
        self.bpower, self.bspeed = spin(0, 100, 20, 1, " %"), spin(1, 100000, 3000, 0, " mm/min")
        self.pairs = {}
        for key, sp, pw in (("text", self.tspeed, self.tpower), ("border", self.bspeed, self.bpower)):
            both = self.pairs[key] = QWidget()
            row = QHBoxLayout(both)
            row.setContentsMargins(0, 0, 0, 0)
            for name, w in (("mtest.p.speed", sp), ("mtest.p.power", pw)):
                lab = QLabel()
                bind(lab, name)
                row.addWidget(lab)
                row.addWidget(w, 1)
            grid.row("mtest.pair." + key, both)
        more = self.more()
        tabs = QTabWidget()
        more.body.addWidget(tabs)
        self.tabs = tabs

        def page(key) -> Form:
            f = Form()
            f.lay.setContentsMargins(8, 8, 8, 8)
            tabs.addTab(f, t(key))
            return f
        f = page("mtest.tab.fields")
        f.row("mtest.columns", self.ax["x"][0])
        f.row("mtest.rows", self.ax["y"][0])
        self.mode = QComboBox()
        for key, k in (("mtest.mode.fill", "fill"), ("mtest.mode.line", "line")):
            self.mode.addItem(t(key), k)
        self.interval, self.passes = spin(0.01, 5, 0.1, 3, " mm", fine=True), ispin(1, 50, 1)
        self.fixed = {"power": self.power, "speed": self.speed, "interval": self.interval, "passes": self.passes}
        f.row("mtest.mode", self.mode)
        for k in ("interval", "passes"):
            f.row("mtest.p." + k, self.fixed[k], "mtest.fixed.tip")
            self.fixed_form[k] = f
        f = page("mtest.tab.place")
        self.w, self.h = spin(0.5, 200, 5, 2, " mm"), spin(0.5, 200, 5, 2, " mm")
        self.gap = spin(0, 50, 2, 2, " mm")
        self.centre = win.doc.width / 2, win.doc.height / 2     # until the place is chosen with the arrows
        for key, w in (("mtest.width", self.w), ("mtest.height", self.h), ("mtest.gap", self.gap)):
            f.row(key, w)
        f = page("mtest.tab.text")
        self.text_on = QCheckBox()
        bind(self.text_on, "mtest.text.on")
        self.text_on.setChecked(True)
        self.theight = spin(0.5, 20, 2.5, 2, " mm")
        for key, w in (("", self.text_on), ("mtest.text.height", self.theight)):
            f.row(key, w)
        self.border_on = QCheckBox()
        bind(self.border_on, "mtest.border.on")
        self.border_on.setChecked(True)
        f.row("", self.border_on)
        for name, box in (("text", self.text_on), ("border", self.border_on)):      # values only of what is burnt
            box.toggled.connect(lambda on, n=name: (grid.show_row(self.pairs[n], on), QTimer.singleShot(0, self.fit)))
        row = QHBoxLayout()
        for key, fn in (("mtest.preset.save", self._save_preset), ("mtest.preset.delete", self._delete_preset),
                        ("mtest.preset.export", self._export_presets), ("mtest.preset.import", self._import_presets)):
            row.addWidget(self.button(key, fn))
        row.addStretch(1)
        more.body.addLayout(row)
        self.run_footer()
        self.watch(self.mode, *self.fixed.values(), self.w, self.h, self.gap, self.text_on, self.tpower,
                   self.tspeed, self.theight, self.border_on, self.bpower, self.bspeed)
        for p, c, mn, mx in self.ax.values():
            self.watch(p, c, mn, mx)
        self._names()
        self._set(self._engrave())
        self.recall()
        self.redraw()

    def burns(self) -> dict:
        """The pairs of numbers that are remembered; what the grid varies is the test itself."""
        return {"mtest.text": (self.tspeed, self.tpower), "mtest.border": (self.bspeed, self.bpower)}

    def finished_doc(self) -> Document:
        return self._build()

    # ---------------------------------------------------------------- templates
    def _fine(self):
        from .scan_review import ScanReview
        dialog = ScanReview(self.win, self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _engrave(self) -> T.MaterialTest:
        return T.MaterialTest(x_center=self.win.doc.width / 2, y_center=self.win.doc.height / 2)

    def _cut(self) -> T.MaterialTest:
        """Around the cutting value of the material rules for this plate: 60 to 100 % of its power, half to one and a
        half times its speed, with its number of passes."""
        sp, pw, n, _tested = self.win.rules.cut_values(self._thickness())
        return T.MaterialTest(mode="line", x_count=5, x_min=round(pw * 0.6), x_max=pw, y_count=5, y_min=round(sp * 0.5),
                              y_max=round(sp * 1.5), width=10, height=10, gap=3, passes=n, power=pw, speed=sp,
                              x_center=self.win.doc.width / 2, y_center=self.win.doc.height / 2)

    def _thickness(self) -> float:
        return float(self.win.doc.thickness or 3.0)

    def _fill_presets(self) -> None:
        self.preset.addItem(t("mtest.engrave"), "@engrave")
        self.preset.addItem(t("mtest.cut", mm=f"{self._thickness():g}".replace(".", t("number.point"))), "@cut")
        for name in sorted(load_json(self.PRESETS, {})):
            self.preset.addItem(name, None)

    # ---------------------------------------------------------------- fields
    def _names(self) -> None:
        for name in self.ax:
            for i, k in enumerate(T.PARAMS):
                self.ax[name][0].setItemText(i, t("mtest.p." + k))
        for name in self.ax:
            self._unit(name)

    def _unit(self, name: str) -> None:
        """Unit, decimals and limits of an axis follow what it varies; its name says it."""
        p, _c, mn, mx = self.ax[name]
        param = p.currentData()
        suffix, dec, top = UNIT[param]
        for w in (mn, mx):
            w.setSuffix(suffix)
            w.setDecimals(dec, fine=param == "interval")
            w.setMaximum(top)
        self.ax_name[name].setText(t("mtest.axis." + name, what=t("mtest.p." + param)))
        if hasattr(self, "fixed_form"):         # what an axis varies has no fixed value
            used = {self.ax[n][0].currentData() for n in self.ax}
            for k, w in self.fixed.items():
                if k in self.fixed_form:
                    self.fixed_form[k].show_row(w, k not in used)

    def test(self) -> T.MaterialTest:
        px, cx, nx, mx = self.ax["x"]
        py, cy, ny, my = self.ax["y"]
        return T.MaterialTest(mode=self.mode.currentData(), x_param=px.currentData(), x_count=cx.value(),
                              x_min=nx.value(), x_max=mx.value(), y_param=py.currentData(), y_count=cy.value(),
                              y_min=ny.value(), y_max=my.value(), width=self.w.value(), height=self.h.value(),
                              gap=self.gap.value(), x_center=self.centre[0], y_center=self.centre[1],
                              power=self.power.value(), speed=self.speed.value(), interval=self.interval.value(),
                              passes=self.passes.value(), text=self.text_on.isChecked(),
                              text_power=self.tpower.value(), text_speed=self.tspeed.value(),
                              text_height=self.theight.value(), border=self.border_on.isChecked(),
                              border_power=self.bpower.value(), border_speed=self.bspeed.value())

    def _set(self, m: T.MaterialTest) -> None:
        for name in ("x", "y"):
            p, c, mn, mx = self.ax[name]
            p.setCurrentIndex(T.PARAMS.index(getattr(m, f"{name}_param")))
            self._unit(name)
            c.setValue(getattr(m, f"{name}_count"))
            for w, v in ((mn, getattr(m, f"{name}_min")), (mx, getattr(m, f"{name}_max"))):
                w.setValue(v)
        for w, v in ((self.w, m.width), (self.h, m.height), (self.gap, m.gap), (self.power, m.power), (self.speed, m.speed), (self.interval, m.interval),
                     (self.passes, m.passes), (self.tpower, m.text_power), (self.tspeed, m.text_speed),
                     (self.theight, m.text_height), (self.bpower, m.border_power), (self.bspeed, m.border_speed)):
            w.setValue(v)
        self.centre = m.x_center, m.y_center
        self.mode.setCurrentIndex(0 if m.mode == "fill" else 1)
        self.text_on.setChecked(m.text)
        self.border_on.setChecked(m.border)

    def _build(self) -> Document:
        if self.ax["x"][0].currentData() == self.ax["y"][0].currentData() and \
                self.ax["x"][1].value() > 1 and self.ax["y"][1].value() > 1:
            raise ValueError(t("mtest.same_axis"))
        return self.test().build(self.win.doc.width, self.win.doc.height,
                                 labels={p: t("mtest.p." + p) for p in T.PARAMS})

    def redraw(self) -> None:
        try:
            doc = self._build()
        except ValueError as e:
            self.pic.show_doc(None, str(e))
            self.size_line.setText("")
            self.say("")
            self.b_main.setEnabled(False)
            return
        self.pic.show_doc(doc)
        self.size_line.setText(self.size_text(doc))
        self.say(self.fits(doc))
        self.b_main.setEnabled(True)

    def run(self, what, doc=None):
        """doc: the pattern in its place, for the start."""
        try:
            doc = doc or self._build()
        except ValueError as e:
            self.win._warn(self.windowTitle(), str(e))
            return
        self.win.run_test_doc(doc, what, "Material Test")

    # ---------------------------------------------------------------- own templates
    def _delete_preset(self, name: str | None = None):
        name = name or self.preset.currentText()
        d = load_json(self.PRESETS, {})
        if name not in d:
            self.say(t("mtest.preset.builtin"))
            return False
        if not _no_prompts() and QMessageBox.question(self, self.windowTitle(), t("mtest.preset.ask", name=name)) \
                != QMessageBox.Yes:
            return False
        del d[name]
        save_json(self.PRESETS, d)
        i = self.preset.findText(name)
        if i > 0:
            self.preset.removeItem(i)
        return True

    def _export_presets(self, path: str | None = None):
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, t("mtest.preset.export"), "material_test_presets.json",
                                                  "JSON (*.json)")
        if not path:
            return False
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(load_json(self.PRESETS, {}), fh, indent=1, ensure_ascii=False)
        return True

    def _import_presets(self, path: str | None = None) -> int:
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, t("mtest.preset.import"), "", "JSON (*.json)")
        if not path:
            return 0
        try:
            with open(path, encoding="utf-8") as fh:
                new = json.load(fh)
            known = T.MaterialTest.__dataclass_fields__
            good = {str(k): {kk: vv for kk, vv in v.items() if kk in known}
                    for k, v in new.items() if isinstance(v, dict)}
            for v in good.values():
                T.MaterialTest(**v)
        except Exception as e:  # noqa: BLE001
            self.win._warn(self.windowTitle(), t("mtest.preset.bad", error=e))
            return 0
        d = load_json(self.PRESETS, {})
        d.update(good)
        save_json(self.PRESETS, d)
        for k in good:
            if self.preset.findText(k) < 0:
                self.preset.addItem(k, None)
        return len(good)

    def _save_preset(self, name: str | None = None):
        if name is None:
            name, ok = QInputDialog.getText(self, t("mtest.preset.save"), t("mtest.preset.name"))
            if not ok:
                return
        name = name.strip()
        if not name:
            return
        i = self.preset.findText(name)
        if i >= 0 and self.preset.itemData(i):
            self.say(t("mtest.preset.builtin"))     # the two templates of AxolBeam keep their names
            return
        d = load_json(self.PRESETS, {})
        d[name] = asdict(self.test())
        save_json(self.PRESETS, d)
        if i < 0:
            self.preset.addItem(name, None)
        self.preset.setCurrentIndex(self.preset.findText(name))

    def _load_preset(self, *_):
        kind = self.preset.currentData()
        if kind == "@engrave":
            self._set(self._engrave())
            self.recall()
        elif kind == "@cut":
            self._set(self._cut())
            self.recall()
        else:
            d = load_json(self.PRESETS, {}).get(self.preset.currentText())
            if d:
                self._set(T.MaterialTest(**d))
        self.redraw()


class TestPatternsDialog(_RunDialog):
    """Focus test, interval test and the kerf comb of AxolBeam, one page each."""

    WIDTH = 600
    PAGES = ("focus", "interval", "kerf")
    TITLES = {"focus": "Focus Test", "interval": "Interval Test", "kerf": "Kerf-Test"}
    __test__ = False                            # no test class for pytest

    def __init__(self, win, page: str = "focus"):
        super().__init__(win, "ptest")
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs, 1)
        self.corner = win.doc.width / 4, win.doc.height / 4     # until the place is chosen with the arrows
        self.pics, self.sizes = {}, {}

        def make(key):
            w = QWidget()
            v = QVBoxLayout(w)
            pic = self.pics[key] = PatternPicture(200)
            v.addWidget(pic, 1)
            size = self.sizes[key] = QLabel("")
            v.addWidget(size)
            f = Form()
            v.addWidget(f)
            self.tabs.addTab(w, t(f"ptest.{key}.tab"))
            return f
        f = make("focus")
        self.f_from, self.f_to = spin(-10, 10, -2, 2, " mm"), spin(-10, 10, 2, 2, " mm")
        self.f_n = ispin(2, 30, 9)
        self.f_speed, self.f_power = spin(1, 100000, 3000, 0, " mm/min"), spin(0, 100, 20, 1, " %")
        f.row("ptest.focus.from", self.f_from, "ptest.focus.sign")
        f.row("ptest.focus.to", self.f_to, "ptest.focus.sign")
        f.row("ptest.focus.n", self.f_n)
        self._common(f, self.f_speed, self.f_power)
        from ..core.material import profile_focus
        cfg = getattr(win.device, "focus_setup", {}) or {}
        if cfg and profile_focus(win.device, win.rules.focus) is not None:
            from PySide6.QtWidgets import QPushButton
            self._focus_profile = (win.device, dict(cfg))
            self.correction = QPushButton(t("guide.correct"))
            self.correction.setAutoDefault(False)
            self.correction.clicked.connect(self._take_line)
            self.tabs.widget(0).layout().addWidget(self.correction, 0, Qt.AlignLeft)
        f = make("interval")
        self.i_list = QLineEdit("0.05, 0.08, 0.1, 0.12, 0.15, 0.2")
        self.i_speed, self.i_power = spin(1, 100000, 3000, 0, " mm/min"), spin(0, 100, 30, 1, " %")
        f.row("ptest.interval.list", self.i_list, "ptest.interval.tip")
        self._common(f, self.i_speed, self.i_power)
        f = make("kerf")
        self.k_nom = spin(0.5, 20, win.doc.thickness or 3.0, 2, " mm")
        # 11 slots: 2.75 ... 3.25 at 3 mm, the confirmed press fit 2.75 is in
        self.k_step, self.k_n = spin(0.01, 1, 0.05, 2, " mm"), ispin(3, 21, 11)
        self.k_speed, self.k_power = spin(1, 100000, 600, 0, " mm/min"), spin(0, 100, 100, 1, " %")
        self.k_passes = ispin(1, 20, 1)
        f.row("ptest.kerf.nominal", self.k_nom)
        f.row("ptest.kerf.step", self.k_step, "ptest.kerf.step.tip")
        f.row("ptest.kerf.n", self.k_n)
        self._common(f, self.k_speed, self.k_power)
        f.row("mtest.p.passes", self.k_passes)
        self.run_footer()
        self.watch(self.f_from, self.f_to, self.f_n, self.f_speed, self.f_power, self.i_list,
                   self.i_speed, self.i_power, self.k_nom, self.k_step, self.k_n, self.k_speed, self.k_power, self.k_passes)
        self.tabs.setCurrentIndex(self.PAGES.index(page) if page in self.PAGES else 0)
        self.tabs.currentChanged.connect(self._page)
        self.recall()
        self._page()

    def _take_line(self):
        """Review a previously made pattern. Selecting a result only changes the local profile."""
        from ..core.material import profile_focus
        from .texts import num
        dev, cfg = self._focus_profile
        win = self.win

        def current():
            d = win.drv_now()
            return (dev is win.device and cfg == dev.focus_setup and self.kind == "focus"
                    and profile_focus(dev, win.rules.focus) is not None
                    and not (win.rotary or {}).get("enabled") and not (d and d.busy))

        if not current():
            self.say(t("guide.unsuitable"))
            return
        doc = T.focus_test(self.f_from.value(), self.f_to.value(), self.f_n.value(), 0, 0)
        lines = [doc.layers[T.TEST_LAYER0+i].z_offset for i in range(self.f_n.value())]
        # Labels on the material have one decimal place. Ambiguous labels are unusable.
        names = [f"{v:+.1f}" for v in lines]
        rule = win.rules.focus
        options = {}
        for i, z in enumerate(lines):
            # Layer offsets are positive TOWARDS the material, extra lift is positive UP.
            extra = round(cfg["extra"] - z, 2)
            if (names.count(names[i]) == 1 and extra != cfg["extra"]
                    and rule.needle_margin <= extra <= cfg["lift"]):
                options[f"{i+1} · {names[i]} mm"] = (names[i], extra)
        if not options:
            self.say(t("guide.unsuitable"))
            return
        label, ok = QInputDialog.getItem(self, t("guide.adjust"), t("guide.correction"),
                                         [t("guide.line"), *options], 0, False)
        if not ok or label not in options:
            return
        line, extra = options[label]
        from html import escape
        msg = t("guide.save_change", module=escape(cfg["module"]), line=line,
                old=num(cfg["extra"], 2), new=num(extra, 2))
        if QMessageBox.question(self, t("guide.adjust"), msg, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return
        if not current():
            self.say(t("start.changed"))
            return
        dev.focus_setup = dict(cfg, extra=extra, source="pattern")
        try:
            win.save_device_profile()
        except OSError as exc:
            dev.focus_setup = cfg
            self.say(str(exc))
            return
        win.invalidate_reference(t("guide.changed"))
        self.correction.setEnabled(False)
        self.say(t("guide.changed") + " · " + t("guide.reference"))

    @staticmethod
    def _common(f: Form, speed, power) -> None:
        for key, w in (("mtest.p.speed", speed), ("mtest.p.power", power)):
            f.row(key, w)

    def burns(self) -> dict:
        speed, power = {"focus": (self.f_speed, self.f_power), "interval": (self.i_speed, self.i_power),
                        "kerf": (self.k_speed, self.k_power)}[self.kind]
        return {"ptest." + self.kind: (speed, power)}

    def recall(self) -> None:
        was = self.tabs.currentIndex()
        self.tabs.blockSignals(True)
        for i in range(self.tabs.count()):
            self.tabs.setCurrentIndex(i)
            super().recall()
        self.tabs.setCurrentIndex(was)
        self.tabs.blockSignals(False)

    def finished_doc(self) -> Document:
        return self.build()[0]

    def needs_height(self) -> bool:
        return self.kind == "focus" and self.win.laser.material.zmode.currentData() != "fixed"

    @property
    def kind(self) -> str:
        return self.PAGES[max(0, min(2, self.tabs.currentIndex()))]

    def _page(self, *_) -> None:
        """Title, sentence and explanation belong to the test that is open."""
        bind(self, f"ptest.{self.kind}.title", "windowTitle")
        bind(self.text, f"ptest.{self.kind}.text")
        bind(self.info, f"ptest.{self.kind}.info")
        self.redraw()

    def _intervals(self) -> list[float]:
        """The typed list: separated by ; or by a comma with a space; a decimal comma counts as a point."""
        import re
        raw = self.i_list.text().strip()
        parts = re.split(r"\s*;\s*|\s*,\s+|\s+", raw)
        if len(parts) == 1 and raw.count(",") > 1:
            parts = raw.split(",")                  # "0.1,0.2,0.3" without spaces
        try:
            out = [float(v.replace(",", ".")) for v in parts if v.strip(" ,")]
        except ValueError:
            out = []
        if not out or any(not 0.01 <= v <= 5 for v in out):
            raise ValueError(t("ptest.interval.bad"))
        return out

    def build(self) -> tuple[Document, str]:
        kind = self.kind
        if kind == "focus":
            doc = T.focus_test(self.f_from.value(), self.f_to.value(), self.f_n.value(), *self.corner,
                               speed=self.f_speed.value(), power=self.f_power.value())
        elif kind == "interval":
            doc = T.interval_test(self._intervals(), *self.corner, speed=self.i_speed.value(),
                                  power=self.i_power.value())
        else:
            doc = T.kerf_test(self.k_nom.value(), self.k_step.value(), self.k_n.value(), *self.corner,
                              cut_speed=self.k_speed.value(), cut_power=self.k_power.value(),
                              passes=self.k_passes.value())
        return doc, self.TITLES[kind]

    def redraw(self) -> None:
        try:
            doc, _ = self.build()
        except ValueError as e:
            self.pics[self.kind].show_doc(None, str(e))
            self.sizes[self.kind].setText("")
            self.say("")
            self.b_main.setEnabled(False)
            return
        self.pics[self.kind].show_doc(doc)
        self.sizes[self.kind].setText(self.size_text(doc))
        missing = self._focus_missing() if self.kind == "focus" and not self._can_measure() else ""
        self.say(missing or self.fits(doc))
        self.b_main.setEnabled(not missing)

    def _can_measure(self) -> bool:
        """The Z height is no obstacle: it is measured as a step of its own (pattern_place.py)."""
        return getattr(self.win.device, "enable_z", False) and self.needs_height()

    def _focus_missing(self) -> str:
        """What the focus test still needs before it can be framed or started ("" = nothing)."""
        if not getattr(self.win.device, "enable_z", False):
            return t("ptest.focus.no_z")
        if not self.win.laser.material.zauto.isChecked() or (self.win.z_reference is None and self.win.bed_z is None):
            return t("ptest.focus.no_ref")
        return ""

    def run(self, what, placed=None):
        """placed: the pattern in its place, for the start."""
        try:
            doc, title = self.build()
            doc = placed or doc
        except ValueError as e:
            self.win._warn(self.windowTitle(), str(e))
            return
        if self.kind == "focus":
            has_z = getattr(self.win.device, "enable_z", False)
            if not has_z and what in ("preview", "save"):
                if what == "save":
                    self.win._warn(self.windowTitle(), t("ptest.focus.no_z"))
                    return
                self.win.console.write(f"{self.windowTitle()}: {t('ptest.focus.no_z')}", "error")
                self.win.status_state.setText(t("ptest.focus.no_z"))
            if has_z and what in ("start", "save", "preview"):
                r = self.win.run_test_doc(doc, "generate", title)
                capped = [w for w in (r.warnings if r else []) if "begrenzt" in w and "Z" in w]
                if capped:
                    msg = t("ptest.focus.capped") + "\n" + capped[0]
                    if what != "preview":
                        self.win._warn(self.windowTitle(), msg)
                        return
                    self.win.console.write(f"{self.windowTitle()}: {msg}", "error")
            if what in ("start", "frame") and self._focus_missing():
                self.win._warn(self.windowTitle(), self._focus_missing())
                return
        self.win.run_test_doc(doc, what, title)


__all__ = ["MaterialTestDialog", "PatternPicture", "TestPatternsDialog"]
