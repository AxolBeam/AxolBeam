"""Three look variants of the glass UI for comparison (A prompt, B glass_ui, C Glass-OS 2046).

python -m laserwerk.gui.glass_variants OUTDIR   writes <variant>_<state>.png for state rest, hover, menu
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import glass
from .glass import (AMBER, CYAN, GlassPanel, GlowLabel, PlayButton, OK)

GLYPHS = "◇▭○⌖✎A⌗⟲✂"
TOOLTIPS = {2: "Ellipse zeichnen   (E)"}


class GlowSlider(QWidget):
    def __init__(self, value: float, color=CYAN, parent=None):
        super().__init__(parent)
        self.value, self.color = value, color
        self.setFixedHeight(22)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y = self.height() / 2
        w = self.width() - 16
        p.setPen(QPen(QColor(160, 200, 255, 40), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(8, y), QPointF(8 + w, y))
        x = 8 + w * self.value
        for lw, a in ((11, 40), (7, 80), (3, 255)):
            c = QColor(self.color)
            c.setAlpha(a)
            p.setPen(QPen(c, lw, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(8, y), QPointF(x, y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(x, y), 6, 6)


class VariantBackdrop(glass.Backdrop):
    variant = "A"

    def _paint_scene(self, p: QPainter):
        super()._paint_scene(p)
        cr = self.canvas_rect
        if cr is None or self.variant not in ("C", "D"):
            return
        p.save()                                              # C: rulers with dimension numbers and a deep-blue Score line
        p.setClipRect(cr)
        from PySide6.QtGui import QFont
        p.setFont(glass.font("mono", 10, QFont.Normal))
        p.setPen(QColor(160, 200, 255, 150))
        for i, x in enumerate(range(int(cr.left()) + 18 * 5, int(cr.right()) - 20, 18 * 5)):
            p.drawText(QPointF(x + 3, cr.top() + 14), str((i + 1) * 50))
        for i, y in enumerate(range(int(cr.top()) + 18 * 5, int(cr.bottom()) - 10, 18 * 5)):
            p.drawText(QPointF(cr.left() + 4, y - 3), str((i + 1) * 50))
        c = cr.center()
        for lw, a in ((8, 40), (4, 90)):
            col = QColor(40, 110, 255, a)
            p.setPen(QPen(col, lw))
            p.drawLine(QPointF(c.x() - 150, c.y() + 130), QPointF(c.x() + 190, c.y() + 130))
        p.setPen(QPen(QColor("#2F7BFF"), 1.6))
        p.drawLine(QPointF(c.x() - 150, c.y() + 130), QPointF(c.x() + 190, c.y() + 130))
        p.restore()


def build(variant: str, state: str) -> QWidget:
    glass.configure(variant)
    w = QWidget()
    w.resize(1280, 760)
    bd = VariantBackdrop(w)
    bd.variant = variant
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(bd)
    menu = state == "menu"
    hover = state == "hover"
    dim = 0 if (menu or hover) else 1
    root = QVBoxLayout(bd)
    root.setContentsMargins(14, 8, 14, 10)
    root.setSpacing(2)
    bar = GlassPanel(radius=16)
    bar.setFixedHeight(58)
    hl = QHBoxLayout(bar)
    hl.setContentsMargins(26, 8, 26, 14)
    hl.addWidget(GlowLabel("AxolBeam", "title" if variant in ("A", "C") else "ui", 15 if variant in ("A", "C") else 18,
                           0.18 if variant in ("A", "C") else 0.04, variant in ("A", "C"), 1 if menu else 2))
    hl.addSpacing(24)
    for m in ("Datei", "Bearbeiten", "Werkzeuge", "Anordnen", "Laser", "Fenster", "Hilfe"):
        up = variant in ("A", "C")
        hl.addWidget(GlowLabel(m, "ui", 15, 0.16 if up else 0.03, up, 2 if (m == "Datei" and menu) else (0 if menu else 1)))
        hl.addSpacing(10)
    hl.addStretch(1)
    dot = QLabel("●")
    dot.setStyleSheet(f"color: {OK.name()}; background: transparent;")
    hl.addWidget(dot)
    hl.addWidget(GlowLabel("Verbunden · Pi Wohnzimmer", "ui", 14, level=0 if menu else 1))
    root.addWidget(bar)
    mid = QHBoxLayout()
    mid.setSpacing(2)
    root.addLayout(mid, 1)
    rail = GlassPanel(radius=18)
    rail.setFixedWidth(84)
    rl = QVBoxLayout(rail)
    rl.setContentsMargins(14, 18, 14, 22)
    active = 0 if variant in ("A", "C") else 3          # B: tool change, active tool stays lit
    for i, g in enumerate(GLYPHS):
        if hover:
            lvl = 2 if i == 2 else 0
        elif menu:
            lvl = 0
        else:
            lvl = 2 if i == active else 1
        b = GlowLabel(g, "ui", 22, level=lvl)
        b.setAlignment(Qt.AlignCenter)
        b.setFixedSize(48, 48)
        rl.addWidget(b)
    rl.addStretch(1)
    mid.addWidget(rail)
    canvas = GlassPanel(radius=20)
    canvas.blur = False
    mid.addWidget(canvas, 1)
    side = GlassPanel()
    side.setFixedWidth(330)
    sl = QVBoxLayout(side)
    sl.setContentsMargins(26, 22, 26, 26)
    lv = dim
    sl.addWidget(GlowLabel("Ebenen", "title", 13, 0.2, True, 2 if not (menu or hover) else 0))
    layers = [("Schneiden", CYAN, "20 mm/s · 80 %"), ("Gravur", AMBER, "300 mm/s · 12 %")]
    if variant in ("C", "D"):
        layers.append(("Ritzen", QColor("#2F7BFF"), "40 mm/s · 20 %"))
    for name, col, spec in layers:
        row = QHBoxLayout()
        chip = QLabel()
        chip.setFixedSize(18, 18) if variant != 'D' else chip.setFixedSize(14, 14)
        chip.setStyleSheet(f"background: {col.name()}; border-radius: {2 if variant == 'D' else 9}px;")
        row.addWidget(chip)
        row.addWidget(GlowLabel(name, "ui", 16, level=lv))
        row.addStretch(1)
        row.addWidget(GlowLabel(spec, "mono", 13, level=lv))
        sl.addLayout(row)
    sl.addSpacing(10)
    if variant in ("C", "D"):
        sl.addWidget(GlowLabel("Telemetrie", "title", 13, 0.2, True, 2 if not (menu or hover) else 0))
        for name, val, col in (("Speed", 0.35, CYAN), ("Power", 0.8, AMBER), ("Passes", 0.2, QColor("#2F7BFF"))):
            r = QHBoxLayout()
            r.addWidget(GlowLabel(name, "ui", 15, level=lv))
            r.addStretch(1)
            r.addWidget(GlowLabel({"Speed": "20 mm/s", "Power": "80 %", "Passes": "2"}[name], "mono", 13, level=lv))
            sl.addLayout(r)
            sl.addWidget(GlowSlider(val, col))
    else:
        sl.addWidget(GlowLabel("Laser", "title", 13, 0.2, True, 2 if not (menu or hover) else 0))
        sl.addWidget(GlowLabel("Bereit · Nullpunkt gesetzt", "ui", 15, level=lv))
    sl.addStretch(1)
    play = PlayButton()
    play.running = state == "run"
    sl.addWidget(play, 0, Qt.AlignHCenter)
    mid.addWidget(side)
    status = GlassPanel(radius=14)
    status.setFixedHeight(46)
    st = QHBoxLayout(status)
    st.setContentsMargins(24, 4, 24, 12)
    st.addWidget(GlowLabel("X 123,191   Y 344,318 mm", "mono", 14, level=lv))
    st.addStretch(1)
    st.addWidget(GlowLabel("GRBL · USB · 115200", "mono", 13, level=lv))
    root.addWidget(status)

    def place():
        pt = canvas.mapTo(bd, canvas.rect().topLeft())
        bd.set_canvas_rect(QRectF(pt.x() + 22, pt.y() + 18, canvas.width() - 44, canvas.height() - 40))
    QTimer.singleShot(0, place)
    if menu:
        bd.set_dim(True)
        m = GlassPanel(bd, radius=18)
        m.setGeometry(150, 60, 270, 250)
        ml = QVBoxLayout(m)
        ml.setContentsMargins(22, 20, 22, 26)
        items = (("Neu", "Strg+N"), ("Öffnen…", "Strg+O"), ("Importieren…", "Strg+I"), ("Speichern", "Strg+S"),
                 ("Speichern unter…", "Strg+Umschalt+S"))
        for k, (txt, key) in enumerate(items):
            row = QHBoxLayout()
            lab = GlowLabel(txt, "ui", 16, 0.05, False, 2 if txt.startswith("Öffnen") else 0)
            kl = GlowLabel(key, "mono", 11, level=0)
            if variant == "A":                       # ignition moment: lines light up one after another with a flicker
                lab.op = (1.0, 1.0, 0.55, 0.25, 0.1)[k]
                kl.op = lab.op
            row.addWidget(lab)
            row.addStretch(1)
            row.addWidget(kl)
            ml.addLayout(row)
        m.raise_()
    if hover and variant in ("B", "C", "D"):
        tip = GlassPanel(bd, radius=12)
        tip.setGeometry(100, 218, 190, 46)
        tl = QHBoxLayout(tip)
        tl.setContentsMargins(16, 6, 16, 14)
        tl.addWidget(GlowLabel(TOOLTIPS[2], "ui", 14, level=2))
        tip.raise_()
    return w


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    app = QApplication.instance() or QApplication([])
    glass.load_fonts()
    out = argv[0]
    jobs = [(v, st) for v in (argv[1] if len(argv) > 1 else "ABC") for st in ("rest", "hover", "menu")]
    wins = []

    def run():
        for v, st in jobs:
            w = build(v, st)
            w.show()
            app.processEvents()
            QTimer.singleShot(0, lambda: None)
            for _ in range(5):
                app.processEvents()
            w.grab().save(f"{out}/{v}_{st}.png")
            w.close()
        app.quit()
    QTimer.singleShot(300, run)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
