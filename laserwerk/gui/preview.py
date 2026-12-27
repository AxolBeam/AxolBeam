"""Preview (Alt+P): the laser path from the generated G-code.

Cut lines dark (or grey by power with "Shade according to power"), travel
moves pink, green outline of the work area, legend, playback 0.1x ... 40x,
the line "Cut distance / Rapid moves / Total time estimated", Save Image and
Start here (the job begins at the slider position)."""
from __future__ import annotations
from .glas_dialog import notice_style
from .winfit import fit_resize

import bisect
import itertools
import math
import random
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QTransform, QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QGraphicsScene, QGraphicsView,
                               QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget)

from ..core.estimate import Kinematics, fmt_time, parse_moves, plan_times, stats

SPEEDS = [0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 40]


# Illustrative colours only. Never feed appearance settings back into job generation.
MATERIALS = {
    "Path only": ("#ffffff", "#101010"),
    "Wood": ("#dbb37c", "#462512"),
    "Leather": ("#ae6340", "#311815"),
    "Slate": ("#343f48", "#e7ebdf"),
    "Coated metal": ("#203349", "#dae6ed"),
    "Cardboard": ("#c5a67c", "#4d321a"),
}


@lru_cache(maxsize=5)
def _surface(name):
    """Tile in scene millimetres. Repeatable grain, independent of the job."""
    image = QImage(256, 128, QImage.Format_RGB32)
    image.fill(QColor(MATERIALS[name][0]))
    rng = random.Random(273)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    if name in ("Wood", "Coated metal"):
        for i in range(120):
            painter.setPen(QPen(QColor(48, 23, 8, rng.randrange(5, 40)) if name == "Wood"
                                else QColor(180, 222, 255, rng.randrange(3, 20)), rng.uniform(.25, 1.15)))
            y = rng.uniform(0, 128)
            grain = QPainterPath()
            for x in range(0, 257, 4):
                dy = 0 if name != "Wood" else 3 * math.sin(math.tau*x/256 + y*.054) + math.sin(math.tau*x/64 + y*.07)
                (grain.lineTo if x else grain.moveTo)(x, y + dy)
            painter.drawPath(grain)
    else:
        for i in range(3200):
            a = rng.randrange(6, 40)
            painter.setPen(QPen(QColor(255, 255, 255, a) if i % 2 else QColor(0, 0, 0, a)))
            x, y = rng.randrange(256), rng.randrange(128)
            if name == "Cardboard":
                painter.drawLine(x, y, x + rng.randrange(-4, 5), y + rng.randrange(-2, 3))
            else:
                painter.drawPoint(x, y)
    painter.end()
    brush = QBrush(image)
    brush.setTransform(QTransform.fromScale(.25, .25))
    return brush


class _View(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(QColor("#111d2b"))
        self.auto_fit = True
        self.scale(1, -1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.auto_fit and not self.sceneRect().isEmpty():
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def wheelEvent(self, ev):
        self.auto_fit = False
        k = 1.2 if ev.angleDelta().y() > 0 else 1 / 1.2
        self.scale(k, k)


def layers_of_moves(lines, moves) -> list:
    """Layer index of every move, read from the comment line the generator writes before each layer
    ("; C01 …", "; T1 …"); -1 where the G-code names none (a foreign file)."""
    import re
    from ..core.document import TOOL_LAYERS
    tools = {v[0]: k for k, v in TOOL_LAYERS.items()}
    at, cur = [], -1
    for raw in lines:
        m = re.match(r"\s*;\s*(C(\d\d)|T\d)\b", raw)
        if m:
            cur = int(m.group(2)) if m.group(2) is not None else tools.get(m.group(1), -1)
        at.append(cur)
    return [at[m.line] if 0 <= m.line < len(at) else -1 for m in moves]


class PreviewDialog(QDialog):
    startHere = Signal(int)        # move index

    def __init__(self, lines: list[str], width: float, height: float, kin: Kinematics | None = None,
                 title: str = "Preview", parent=None, s_max: float = 1000.0, can_start: bool = False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.lines = lines
        self.s_max = s_max
        self.moves = parse_moves(lines, kin)
        self.times = plan_times(self.moves, kin)
        self.cum = list(itertools.accumulate(self.times))
        self.st = stats(self.moves, self.times)
        self.move_layer = layers_of_moves(lines, self.moves)
        self.cut_s = sum(t for m, t in zip(self.moves, self.times) if m.burning)
        self.trav_s = self.st.seconds - self.cut_s

        v = QVBoxLayout(self)
        self.view = _View()
        sc = self.view.scene()
        self.page = sc.addRect(QRectF(0, 0, width, height), QPen(QColor("#909090"), 0), QColor("#ffffff"))
        self.page.setZValue(-2)
        green = QPen(QColor("#20c020"), 0)
        green.setCosmetic(True)
        self.border = sc.addRect(QRectF(0, 0, width, height), green)
        self.border.setZValue(-1)
        self.pen_cut = QPen(QColor("#101010"), 0)
        self.pen_cut.setCosmetic(True)
        pen_trav = QPen(QColor("#ff5fa0"), 0, Qt.DashLine)
        pen_trav.setCosmetic(True)
        self.cut_items = []
        self.trav_item = sc.addPath(QPainterPath(), pen_trav)
        self.remaining = sc.addPath(QPainterPath(), QPen(QColor("#819bb3"), 0, Qt.DotLine))
        self.remaining.setZValue(-0.5)
        self._legend_ink = None
        self._geometry = None
        self._drawn = 0
        self._shade = None
        self._paths = {}
        self._travel = QPainterPath()
        head_pen = QPen(QColor("#00a0ff"), 0)
        head_pen.setCosmetic(True)
        self.head = sc.addEllipse(QRectF(-2, -2, 4, 4), head_pen)
        self.head.setZValue(3)
        sc.setSceneRect(QRectF(-10, -10, width + 20, height + 20))
        v.addWidget(self.view, 1)

        self.legend = QWidget()
        lg = QHBoxLayout(self.legend)
        lg.setContentsMargins(0, 0, 0, 0)
        self.legend_keys = {}
        from .texts import bind, t
        for key, color in (("cut", "#101010"), ("travel", "#ff5fa0"), ("bed", "#20c020"), ("head", "#00a0ff"),
                           ("rest", "#819bb3")):
            sw = QLabel()
            sw.setFixedSize(11, 11)
            sw.setStyleSheet(f"background:{color}; border:1px solid #8796a8; border-radius:3px;")
            label = bind(QLabel(), f"preview.key.{key}")
            self.legend_keys[key] = (sw, label)
            lg.addWidget(sw)
            lg.addWidget(label)
            lg.addSpacing(6)
        lg.addStretch(1)
        v.addWidget(self.legend)

        row = QHBoxLayout()
        self.play = QPushButton("▶")
        self.play.setFixedWidth(40)
        self.play.clicked.connect(self.toggle_play)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, len(self.moves))
        self.play.setEnabled(bool(self.moves))
        self.slider.setValue(len(self.moves))
        self.slider.valueChanged.connect(self.redraw)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g}x", s)
        self.speed.setCurrentIndex(SPEEDS.index(10))
        self.pos = QLabel()
        for w in (self.play, self.slider, bind(QLabel(), "preview.speed"), self.speed, self.pos):
            row.addWidget(w, 1 if w is self.slider else 0)
        v.addLayout(row)
        row = QHBoxLayout()
        self.show_trav = bind(QCheckBox(), "preview.show_travel")
        self.show_trav.setChecked(True)
        self.show_trav.toggled.connect(self.trav_item.setVisible)
        self.show_trav.toggled.connect(lambda on: self._show_key("travel", on))
        self.shade = bind(QCheckBox(), "preview.shade")
        self.shade.toggled.connect(lambda _: self.redraw(self.slider.value()))


        self.by_layer = QCheckBox()
        bind(self.by_layer, "preview.layer_colours")
        self.by_layer.setChecked(True)
        self.by_layer.toggled.connect(lambda _: self.redraw(self.slider.value()))
        self.invert = bind(QCheckBox(), "preview.invert")
        self.invert.toggled.connect(self._invert)
        self.show_legend = bind(QCheckBox(), "preview.show_legend")
        self.show_legend.setChecked(True)
        self.show_legend.toggled.connect(self.legend.setVisible)
        self.b_image = bind(QPushButton(), "preview.save_image")
        self.b_image.clicked.connect(lambda: self.save_image())
        self.b_start = bind(QPushButton(), "preview.start_here")
        bind(self.b_start, "preview.start_here_tip", "toolTip")
        self.b_start.setEnabled(can_start)
        self.b_start.clicked.connect(lambda: self.startHere.emit(max(0, self.slider.value() - 1)))
        self.b_more = bind(QPushButton(), "preview.more")
        self.b_more.setCheckable(True)
        row.addWidget(self.show_trav)
        row.addWidget(self.b_more)
        row.addStretch(1)
        row.addWidget(self.b_image)
        row.addWidget(self.b_start)
        v.addLayout(row)
        self.more = QWidget()                    # the rarely used views, one click away
        self.more.hide()
        self.b_more.toggled.connect(self.more.setVisible)
        mv = QVBoxLayout(self.more)
        mv.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        for w in (self.by_layer, self.shade, self.invert, self.show_legend):
            row.addWidget(w)
        self.rest = bind(QCheckBox(), "preview.show_rest")
        row.addWidget(self.rest)
        row.addStretch(1)
        mv.addLayout(row)
        row = QHBoxLayout()
        self.surface = QComboBox()
        for name in MATERIALS:
            self.surface.addItem(t("preview.surface." + name.lower().replace(" ", "_")), name)
        self.surface.currentIndexChanged.connect(self._surface_changed)
        row.addWidget(bind(QLabel(), "preview.material"))
        row.addWidget(self.surface)
        self.disclaimer = bind(QLabel(), "preview.disclaimer")
        self.disclaimer.setVisible(False)
        row.addStretch()
        self.rest.setChecked(True)
        self.rest.toggled.connect(lambda _: self.redraw(self.slider.value()))
        mv.addLayout(row)
        v.addWidget(self.more)
        v.addWidget(self.disclaimer)             # stays in sight while a material picture is on
        self.info = QLabel(self.summary())
        v.addWidget(self.info)
        if not any(m.burning for m in self.moves):

            self.empty_hint = bind(QLabel(), "preview.empty")
            self.empty_hint.setObjectName("empty_hint")
            self.empty_hint.setWordWrap(True)
            self.empty_hint.setStyleSheet(notice_style("note"))
            v.insertWidget(0, self.empty_hint)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        fit_resize(self, 1000, 880)
        self.redraw(len(self.moves))
        bind(self.play, "preview.play_tip", "toolTip")
        self.play.setAccessibleName(self.play.toolTip())
        self.slider.setAccessibleName(t("preview.position"))

    def _show_key(self, name, on):
        for widget in self.legend_keys[name]:
            widget.setVisible(on)

    def summary(self) -> str:
        from .texts import t
        cut, travel, total = t("preview.sum_cut"), t("preview.key.travel"), t("preview.sum_total")
        return (f"{cut}  {self.st.cut_mm:.0f} mm ({fmt_time(self.cut_s)})    ·    "
                f"{travel}  {self.st.travel_mm:.0f} mm ({fmt_time(self.trav_s)})    ·    "
                f"{total}  ≈ {fmt_time(self.st.seconds)}")

    def _surface_changed(self):
        name = self.surface.currentData()
        plain = name == "Path only"
        self.invert.setEnabled(plain)
        self.by_layer.setEnabled(plain)
        self.disclaimer.setVisible(not plain)
        if plain:
            self._invert(self.invert.isChecked())
        else:
            self.page.setBrush(_surface(name))
            self.redraw(self.slider.value())

    def _invert(self, on: bool):
        self.page.setBrush(QColor("#000000" if on else "#ffffff"))
        self.redraw(self.slider.value())

    def redraw(self, k: int):
        k = max(0, min(int(k), len(self.moves)))
        sc = self.view.scene()
        shade = self.shade.isChecked()
        # Cache the full path during playback. Only draw completed cuts on top.
        if self.rest.isChecked() and k < len(self.moves):
            if self._geometry is None:
                self._geometry = QPainterPath()
                for m in self.moves:
                    if m.burning:
                        self._geometry.moveTo(m.x0, m.y0)
                        self._geometry.lineTo(m.x1, m.y1)
            self.remaining.setPath(self._geometry)
            self.remaining.show()
        else:
            self.remaining.hide()
        self._show_key("rest", self.remaining.isVisible())
        for it in self.cut_items:
            sc.removeItem(it)
        self.cut_items = []
        # Forward playback only appends new segments. Rebuild when seeking back or
        # switching the power scale. Changing the surface only changes the pens.
        name = self.surface.currentData()
        coloured = self.by_layer.isChecked() and name == "Path only"
        if k < self._drawn or (shade, coloured) != self._shade:
            self._paths = {}
            self._travel = QPainterPath()
            self._drawn = 0
            self._shade = (shade, coloured)
        groups = self._paths
        trav = self._travel
        for index in range(self._drawn, k):
            m = self.moves[index]
            if m.burning:
                key = int(round(min(1.0, m.power / max(self.s_max, 1e-9)) * 10)) if shade else 10
                if coloured:
                    key = (self.move_layer[index], key)
                if key not in groups:
                    groups[key] = QPainterPath()
                p = groups[key]
            else:
                p = trav
            p.moveTo(m.x0, m.y0)
            p.lineTo(m.x1, m.y1)
        self._drawn = k
        name = self.surface.currentData()
        inv = self.invert.isChecked() and name == "Path only"
        ink = ("#ffffff" if inv else "#101010") if name == "Path only" else MATERIALS[name][1]
        if ink != self._legend_ink:
            self._legend_ink = ink
            self.legend_keys["cut"][0].setStyleSheet(
                f"background:{ink}; border:1px solid #8796a8; border-radius:3px;")
        for key, path in groups.items():
            if isinstance(key, tuple):
                c = self._layer_ink(key[0], inv)
                if shade:
                    c.setAlpha(60 + int(19.5 * key[1]))
            elif name == "Path only":
                g = int(235 - 235 * key / 10)
                g = 255 - g if inv else g
                c = QColor(g, g, g)
            else:
                c = QColor(MATERIALS[name][1])
                c.setAlpha(25 + 23 * key)
            pen = QPen(c, 0)
            pen.setCosmetic(True)
            self.cut_items.append(sc.addPath(path, pen))
        self.trav_item.setPath(trav)
        if k and self.moves:
            m = self.moves[k - 1]
            self.head.setPos(m.x1, m.y1)
        elif self.moves:
            self.head.setPos(self.moves[0].x0, self.moves[0].y0)
        t = self.cum[k - 1] if k and self.cum else 0.0
        self.pos.setText(f"{fmt_time(t)} / {fmt_time(self.st.seconds)}")

    @staticmethod
    def _layer_ink(layer: int, inverted: bool) -> QColor:
        """The layer's own colour; where it would vanish on the page (black on black, white-ish on white) the
        nearest readable one."""
        from ..core.document import PALETTE, TOOL_LAYERS
        if layer < 0:
            return QColor("#ffffff" if inverted else "#101010")
        c = QColor(TOOL_LAYERS[layer][1] if layer in TOOL_LAYERS else PALETTE[layer % len(PALETTE)])
        light = c.lightnessF()
        if inverted and light < 0.25:
            return QColor("#d8e2ee")
        if inverted and (0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()) / 255.0 < 0.4:

            return QColor((c.red() + 255) // 2, (c.green() + 255) // 2, (c.blue() + 255) // 2)
        if not inverted and light > 0.85:
            return c.darker(160)
        return c

    def save_image(self, path: str | None = None) -> str | None:
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, self.b_image.text(), "preview.png", "PNG (*.png)")
        if not path:
            return None
        sc = self.view.scene()
        r = sc.sceneRect()
        img = QImage(int(r.width() * 4), int(r.height() * 4), QImage.Format_ARGB32)
        img.fill(QColor("#5a5a5a"))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(0, img.height())
        p.scale(1, -1)
        sc.render(p, QRectF(0, 0, img.width(), img.height()), r)
        p.end()
        img.save(path)
        return path

    def hideEvent(self, event):
        if self.timer.isActive():
            self.toggle_play()
        super().hideEvent(event)

    def toggle_play(self):
        if self.timer.isActive():
            self.timer.stop()
            self.play.setText("▶")
            return
        if self.slider.value() >= len(self.moves):
            self.slider.setValue(0)
        self._t = self.cum[self.slider.value() - 1] if self.slider.value() else 0.0
        self.timer.start(40)
        self.play.setText("❚❚")

    def _tick(self):
        factor = self.speed.currentData()
        self._t += 0.04 * factor
        k = bisect.bisect_left(self.cum, self._t) + 1
        if k >= len(self.moves):
            k = len(self.moves)
            self.toggle_play()
        self.slider.setValue(k)
