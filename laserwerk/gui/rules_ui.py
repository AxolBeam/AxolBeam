""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QHeaderView, QLabel, QSpinBox, QTableWidget, QTabWidget,
                               QVBoxLayout, QWidget)

from ..core.material import FocusSettings, Preset, Rules
from .machine_pics import head_side
from .pattern_ui import WOOD
from .tool_window import Picture, ToolDialog, bind, on_change, smooth, spin, t


class ProbePicture(Picture):
    """The pin touches the plate, the head goes up, then down to the focus; below stays only the safe rest."""

    PERIOD = 6.0
    REST = 0.95

    def __init__(self, dlg):
        super().__init__(170, dlg)
        self.dlg = dlg

    def draw(self, p, r, pal):
        lift, off, margin = self.dlg.lift.value(), self.dlg.offset.value(), self.dlg.margin.value()
        k = (r.height() - 74) / max(1.0, lift)              # px per mm; the pin tip moves between plate and lift
        plate = r.bottom() - 22
        u = self.phase
        h = lift * smooth((u - 0.15) / 0.25) - off * smooth((u - 0.5) / 0.15)
        x = r.left() + r.width() * 0.30
        p.setPen(QPen(QColor("#a87d45"), 1.5))
        p.setBrush(WOOD)
        p.drawRect(QRectF(r.left() + 10, plate, r.width() - 20, 20))
        tip = plate - h * k
        head_side(p, x - 12, tip - 16, 0.6)
        p.setPen(QPen(pal["accent"], 4))
        p.drawLine(QPointF(x + 22, tip - 16), QPointF(x + 22, tip))             # pin
        if u > 0.65:
            beam = QColor(pal["head"])
            p.setPen(QPen(beam, 1.5, Qt.DashLine))
            p.drawLine(QPointF(x - 12, tip - 16), QPointF(x - 12, plate))       # the focus lies on the surface now

        def dim(cx, y0, y1, text, col, on):
            if not on or abs(y1 - y0) < 1:
                return
            p.setPen(QPen(col, 1.6))
            p.drawLine(QPointF(cx, y0), QPointF(cx, y1))
            for y in (y0, y1):
                p.drawLine(QPointF(cx - 5, y), QPointF(cx + 5, y))
            p.drawText(QRectF(cx + 9, (y0 + y1) / 2 - 9, 150, 18), Qt.AlignVCenter | Qt.AlignLeft, text)
        dim(x + 60, plate, plate - lift * k, f"{lift:g} mm", pal["accent"], u > 0.4)
        dim(x + 135, plate - lift * k, plate - (lift - off) * k, f"{off:g} mm", pal["warn"], u > 0.65)
        rest = max(0.0, lift - off - margin)
        dim(x + 210, plate - (lift - off) * k, plate - (lift - off - rest) * k, f"{rest:.2f} mm", pal["ok"], u > 0.75)


class RulesDialog(ToolDialog):
    WIDTH = 580

    def __init__(self, rules: Rules, parent=None):
        super().__init__(parent, "rules")
        self.rules = rules
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs, 1)
        self._cutting(rules)
        self._engraving(rules)
        self._probe(rules.focus)
        self.footer(primary=("tool.apply", self.accept))
        self._names()
        on_change(self, self._names)

    def _page(self, text_key: str) -> QVBoxLayout:
        w = QWidget()
        v = QVBoxLayout(w)
        lab = QLabel()
        lab.setWordWrap(True)
        bind(lab, text_key)
        v.addWidget(lab)
        self.tabs.addTab(w, "")
        return v

    def _names(self):
        for i, k in enumerate(("cut", "engrave", "probe")):
            self.tabs.setTabText(i, t("rules.tab." + k))
        self.cut.setHorizontalHeaderLabels([t("rules.col." + k) for k in ("thick", "speed", "power", "passes", "tested")])
        self._maxd()

    def _cutting(self, rules):
        v = self._page("rules.cut.text")
        self.cut = QTableWidget(0, 5)
        self.cut.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.cut.verticalHeader().hide()
        self.cut.setMinimumHeight(260)


        self.cut.verticalHeader().setDefaultSectionSize(46)
        self.cut.verticalHeader().setMinimumSectionSize(46)
        for thick in sorted(rules.cut_table):
            self._add_cut_row(thick, *rules.cut_table[thick], tested=any(abs(thick - x) < 1e-6 for x in rules.tested))
        v.addWidget(self.cut, 1)
        row = QHBoxLayout()
        row.addWidget(self.button("rules.row.add", lambda: self._add_cut_row(10.0, 400.0, 100.0, 3, False)))
        row.addWidget(self.button("rules.row.del", lambda: self.cut.removeRow(self.cut.currentRow())
                                  if self.cut.currentRow() >= 0 else self.say(t("rules.row.select"), "warn")))
        row.addStretch(1)
        v.addLayout(row)

    def _engraving(self, rules):
        v = self._page("rules.engrave.text")
        self.score_speed = spin(10, 20000, rules.score.speed, 0, " mm/min", 100)
        self.score_power = spin(0, 100, rules.score.power, 1, " %", 1)
        self.eng_speed = spin(10, 20000, rules.engrave.speed, 0, " mm/min", 100)
        self.eng_power = spin(0, 100, rules.engrave.power, 1, " %", 1)
        self.eng_interval = spin(0.02, 2, rules.engrave.interval, 3, " mm", 0.01, fine=True)
        for head, rows in (("rules.line", (("rules.speed", self.score_speed), ("rules.power", self.score_power))),
                           ("rules.area", (("rules.speed", self.eng_speed), ("rules.power", self.eng_power),
                                           ("rules.interval", self.eng_interval)))):
            lab = QLabel()
            lab.setStyleSheet("QLabel { font-weight: 600; }")
            bind(lab, head)
            v.addWidget(lab)
            f = self.form(v)
            for key, w in rows:
                f.row(key, w)
        v.addStretch(1)

    def _probe(self, fo):
        v = self._page("rules.probe.text")
        self.lift = spin(1, 20, fo.lift, 2, " mm", 0.5)
        self.offset = spin(0, 10, fo.focus_offset, 2, " mm", 0.1)
        self.margin = spin(0, 5, fo.needle_margin, 2, " mm", 0.1)
        self.factor = spin(0, 1, fo.cut_factor, 2, "", 0.05)
        self.maxd = QLabel()
        self.maxd.setWordWrap(True)
        self.picture = ProbePicture(self)
        v.addWidget(self.picture)
        f = self.form(v)
        f.row("rules.lift", self.lift, "rules.lift.tip")
        f.row("rules.offset", self.offset, "rules.offset.tip")
        f.row("rules.margin", self.margin, "rules.margin.tip")
        f.row("rules.factor", self.factor, "rules.factor.tip")
        f.row("", self.maxd)
        for sb in (self.lift, self.offset, self.margin):
            sb.valueChanged.connect(self._maxd)
        v.addStretch(1)

    def _maxd(self, *_):
        d = max(0.0, self.lift.value() - self.offset.value() - self.margin.value())
        self.maxd.setText(t("rules.maxd", d=f"{d:.2f}"))
        self.picture.update()

    def _add_cut_row(self, thick, sp, pw, n, tested):
        r = self.cut.rowCount()
        self.cut.insertRow(r)
        n_sb = QSpinBox()
        n_sb.setRange(1, 20)
        n_sb.setValue(int(n))
        cb = QCheckBox()
        cb.setChecked(tested)
        for c, w in enumerate((spin(0.5, 30, thick, 2, "", 0.5), spin(10, 20000, sp, 0, "", 50),
                               spin(0, 100, pw, 1, "", 1), n_sb, cb)):
            self.cut.setCellWidget(r, c, w)

    def duplicate_thickness(self):
        """The first thickness that stands in two rows, else None (the later row silently replaced the earlier)."""
        seen = set()
        for row in range(self.cut.rowCount()):
            thick = round(self.cut.cellWidget(row, 0).value(), 3)
            if thick in seen:
                return thick
            seen.add(thick)
        return None

    def accept(self):
        dup = self.duplicate_thickness()
        if dup is not None:                 # stays open: nothing is thrown away without the user seeing it
            self.dup_text = t("rules.duplicate", t=f"{dup:g}")
            self.tabs.setCurrentIndex(0)
            self.say(self.dup_text, "warn")
            return
        super().accept()

    def apply(self):
        r = self.rules
        table, tested = {}, []
        for row in range(self.cut.rowCount()):
            thick, speed, power, passes, ok = (self.cut.cellWidget(row, c) for c in range(5))
            table[thick.value()] = (speed.value(), power.value(), passes.value())
            if ok.isChecked():
                tested.append(thick.value())
        if table:
            r.cut_table = table
        r.tested = tuple(tested)
        r.score = Preset(self.score_speed.value(), self.score_power.value())
        r.engrave = Preset(self.eng_speed.value(), self.eng_power.value(), 1, "fill", self.eng_interval.value())
        r.focus = FocusSettings(self.lift.value(), self.offset.value(), self.margin.value(), self.factor.value())
