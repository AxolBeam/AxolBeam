"""Glass UI prototype: theme tokens, GlassPanel, GlowLabel, PlayButton and a demo window.

Qt widgets have no real backdrop blur. The equivalent used here: the window paints its own dark backdrop
with two soft blue light spots, glass panels are translucent gradient fills with a light edge and a soft
shadow painted by the widget itself, and when a menu is open the canvas is dimmed (and optionally blurred
once, cached). Run the demo:  python -m laserwerk.gui.glass [screenshot.png]
"""
from __future__ import annotations

import math
import sys

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

# ---------------------------------------------------------------- tokens (the only place for colours)
GROUND = QColor("#04070C")
CYAN = QColor("#4FD1FF")
AMBER = QColor("#FFB547")
BLUE = QColor("#2F7BFF")
BLUE_HI = QColor("#6FDCFF")
VIOLET = QColor("#5A5CFF")
OK = QColor("#39F0A0")
TEXT = QColor("#EEF8FF")
TEXT_SOFT = QColor(200, 228, 255, 199)
GLASS_TOP = QColor(255, 255, 255, 19)      # 0.075
GLASS_BOTTOM = QColor(255, 255, 255, 5)    # 0.02
GLASS_EDGE = QColor(160, 220, 255, 36)     # 0.14
GLASS_LIGHT = QColor(255, 255, 255, 36)
RADIUS_PANEL = 20
RADIUS_BUTTON = 13
FONT_UI = ["Rajdhani", "Segoe UI Semibold", "Segoe UI"]
FONT_TITLE = ["Orbitron", "Bahnschrift", "Segoe UI"]
FONT_MONO = ["Share Tech Mono", "Consolas", "Courier New"]
SQUARE = False          # chosen look: square corners (radius 3 px)
GLOW_K = 1.0            # strength of text/icon glow (variant B is calmer)
BLUR_SIGMA = 11.0       # 11 = CSS blur 22 px, 8 = CSS blur 16 px
SPOTS = ((0.18, 0.15, 0.55, QColor(40, 110, 255, 70)), (0.85, 0.9, 0.6, QColor(60, 80, 255, 60)),
         (0.62, 0.45, 0.35, QColor(255, 181, 71, 38)))


def configure(variant: str):
    """A = Glas-UI Prompt (Leuchtschrift, neon), B = glass_ui (Graphit, ruhig), C = Glass-OS 2046 (VisionOS, Telemetrie)."""
    global GROUND, GLASS_TOP, GLASS_BOTTOM, GLASS_EDGE, GLOW_K, BLUR_SIGMA, SPOTS, SQUARE
    SQUARE = variant == "D"
    if variant == "D":          # chosen: B calm graphite + C deep blue tint, square corners
        GROUND = QColor("#060911")
        GLASS_TOP, GLASS_BOTTOM, GLASS_EDGE = QColor(34, 52, 82, 110), QColor(18, 28, 45, 85), QColor(150, 170, 200, 48)
        GLOW_K, BLUR_SIGMA = 0.4, 9.0
        SPOTS = ((0.2, 0.1, 0.6, QColor(0, 80, 190, 62)), (0.8, 0.95, 0.6, QColor(0, 55, 150, 60)))
    if variant == "B":
        GROUND = QColor("#070b10")
        GLASS_TOP, GLASS_BOTTOM, GLASS_EDGE = QColor(190, 205, 225, 26), QColor(190, 205, 225, 8), QColor(170, 190, 215, 40)
        GLOW_K, BLUR_SIGMA = 0.35, 11.0
        SPOTS = ((0.15, 0.12, 0.5, QColor(30, 60, 110, 60)), (0.9, 0.9, 0.55, QColor(25, 45, 90, 55)))
    elif variant == "C":
        GROUND = QColor("#060911")
        GLASS_TOP, GLASS_BOTTOM, GLASS_EDGE = QColor(30, 46, 74, 120), QColor(18, 28, 45, 90), QColor(148, 163, 184, 46)
        GLOW_K, BLUR_SIGMA = 0.8, 8.0
        SPOTS = ((0.2, 0.1, 0.6, QColor(0, 90, 200, 70)), (0.8, 0.95, 0.6, QColor(0, 60, 160, 70)))


MODE_FX = True                              # menu "Fenster > Modus-Effekte auf der Arbeitsfläche"
REDUCE_EFFECTS = False                      # menu "Fenster > Effekte reduzieren"


_FONT_FAMILIES: list[str] | None = None


def load_fonts() -> list[str]:
    """Register the bundled fonts once (SIL Open Font License, licence files lie beside them).

    addApplicationFont keeps the font file open; calling it again and again used up the file handles."""
    global _FONT_FAMILIES
    if _FONT_FAMILIES is not None:
        return list(_FONT_FAMILIES)
    from pathlib import Path

    from PySide6.QtGui import QFontDatabase
    fams = []
    for f in sorted((Path(__file__).parent / "fonts").glob("*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(f))
        if fid >= 0:
            fams += QFontDatabase.applicationFontFamilies(fid)
    _FONT_FAMILIES = list(fams)
    return fams


def font(kind: str, px: int, weight=QFont.DemiBold, spacing: float = 0.0) -> QFont:
    f = QFont()
    f.setFamilies({"ui": FONT_UI, "title": FONT_TITLE, "mono": FONT_MONO}[kind])
    f.setPixelSize(px)
    f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.PercentageSpacing, 100 + spacing * 100)
    return f


def paint_glass(p: QPainter, r: QRectF, radius: float = RADIUS_PANEL, shadow: bool = True):
    radius = 3 if SQUARE else radius
    p.setRenderHint(QPainter.Antialiasing)
    if shadow and not REDUCE_EFFECTS:                           # soft shadow: stacked translucent outlines
        for i in range(10, 0, -1):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(r.adjusted(-i, -i + 8, i, i + 10), radius + i, radius + i)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, GLASS_TOP)
    g.setColorAt(1, GLASS_BOTTOM)
    p.setPen(QPen(GLASS_EDGE, 1))
    p.setBrush(QBrush(g))
    p.drawRoundedRect(r, radius, radius)
    hi = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + 26))        # light on the upper edge
    hi.setColorAt(0, GLASS_LIGHT)
    hi.setColorAt(1, QColor(255, 255, 255, 0))
    path = QPainterPath()
    path.addRoundedRect(r.adjusted(1, 1, -1, -1), radius - 1, radius - 1)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(hi))
    p.drawPath(path)


def blur_image(img, sigma: float = 11.0, saturation: float = 1.5, brightness: float = 1.0):
    """Real backdrop blur: Gaussian blur of the pixels behind a panel (sigma 11 = CSS blur 22 px), saturation 150 %."""
    import cv2
    import numpy as np
    from PySide6.QtGui import QImage
    im = img.convertToFormat(QImage.Format_RGB888)
    w, h = im.width(), im.height()
    arr = np.frombuffer(im.constBits(), np.uint8).reshape(h, im.bytesPerLine())[:, :w * 3].reshape(h, w, 3).copy()
    if sigma > 0:
        arr = cv2.GaussianBlur(arr, (0, 0), sigma)
    if saturation != 1.0:
        hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV).astype(np.float32)
        hsv[..., 1] = np.clip(hsv[..., 1] * saturation, 0, 255)
        arr = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)
    if brightness != 1.0:
        arr = np.clip(arr.astype(np.float32) * brightness, 0, 255).astype(np.uint8)
    out = QImage(arr.data, w, h, w * 3, QImage.Format_RGB888)
    return out.copy()


class GlassPanel(QFrame):
    """Glass: the area behind the panel is cut out of the window's scene, blurred (cached) and drawn under the
    translucent fill, light edge and shadow. Needs an ancestor with scene_image() (the Backdrop)."""

    def __init__(self, parent=None, radius: float = RADIUS_PANEL):
        super().__init__(parent)
        self.radius = radius
        self._cache = None
        self.blur = True
        self.setAttribute(Qt.WA_TranslucentBackground)

    def _backdrop(self):
        w = self.parentWidget()
        while w is not None and not hasattr(w, "scene_image"):
            w = w.parentWidget()
        return w

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(10, 6, -10, -12)
        bd = self._backdrop()
        if bd is not None and self.blur and not REDUCE_EFFECTS:
            scene, ver = bd.scene_image()
            origin = self.mapTo(bd, self.rect().topLeft())
            key = (ver, origin.x(), origin.y(), self.width(), self.height())
            if not self._cache or self._cache[0] != key:
                crop = scene.copy(origin.x(), origin.y(), self.width(), self.height())
                self._cache = (key, blur_image(crop, BLUR_SIGMA, 1.5))
            clip = QPainterPath()
            rad = 3 if SQUARE else self.radius
            clip.addRoundedRect(r, rad, rad)
            p.setRenderHint(QPainter.Antialiasing)
            p.save()
            p.setClipPath(clip)
            p.drawImage(0, 0, self._cache[1])
            p.restore()
        paint_glass(p, r, self.radius)


class GlowLabel(QLabel):
    """Text that glows. level: 0 dim neighbour, 1 normal glimmer, 2 focused."""

    def __init__(self, text="", kind="ui", px=15, spacing=0.0, upper=False, level=1, color=TEXT, parent=None):
        super().__init__(text.upper() if upper else text, parent)
        self.level, self.color = level, color
        self._cache = {}
        self.op = 1.0
        self.setFont(font(kind, px, spacing=spacing))
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_level(self, level: int):
        self.level = level
        self.update()

    def _glow(self, rect_w: int, rect_h: int, flags: int):
        """Soft halo: the text drawn small and scaled up smoothly (a cheap blur), cached per text and level."""
        key = (self.text(), self.level, self.font().pixelSize(), rect_w, rect_h, flags)
        hit = self._cache.get("k")
        if hit and hit[0] == key:
            return hit
        from PySide6.QtGui import QImage
        pad = 18
        img = QImage(rect_w + 2 * pad, rect_h + 2 * pad, QImage.Format_ARGB32_Premultiplied)
        img.fill(0)
        q = QPainter(img)
        q.setFont(self.font())
        q.setPen(QColor(79, 209, 255, 255))
        q.drawText(QRectF(pad, pad, rect_w, rect_h), flags, self.text())
        q.end()
        halo = QImage(img.size(), QImage.Format_ARGB32_Premultiplied)
        halo.fill(0)
        hp = QPainter(halo)
        hp.setRenderHint(QPainter.SmoothPixmapTransform)
        for div, op in ({0: ((6, 0.25),), 1: ((5, 0.45), (3, 0.3)), 2: ((8, 0.7), (5, 0.9), (3, 0.9))}[self.level]):
            small = img.scaled(max(1, img.width() // div), max(1, img.height() // div), Qt.IgnoreAspectRatio,
                               Qt.SmoothTransformation)
            hp.setOpacity(op)
            hp.drawImage(halo.rect(), small)
        hp.end()
        self._cache["k"] = (key, halo, pad)
        return self._cache["k"]

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self.font())
        rect = self.rect()
        flags = int(self.alignment()) or int(Qt.AlignVCenter | Qt.AlignLeft)
        if not REDUCE_EFFECTS:
            _key, halo, pad = self._glow(rect.width(), rect.height(), flags)
            p.setOpacity((0.55 if self.font().pixelSize() < 13 else 1.0) * GLOW_K * self.op)
            p.drawImage(-pad, -pad, halo)
            p.setOpacity(self.op)
        c = QColor("#FFFFFF") if self.level == 2 else (QColor("#DCF0FF") if self.level == 1 else QColor(220, 240, 255, 128))
        p.setPen(c)
        p.drawText(rect, flags, self.text())


class PlayButton(QWidget):
    """Round start button with two counter-rotating plasma rings. running speeds them up, locked mutes."""

    def __init__(self, parent=None, size=96):
        super().__init__(parent)
        self.setFixedSize(size + 56, size + 56)
        self.size_px = size
        self.running = False
        self.locked = False
        self._a = 0.0
        self._t = QTimer(self)
        self._t.timeout.connect(self._tick)
        self._t.start(33)
        self.hover = False
        self.setAttribute(Qt.WA_Hover)

    def _tick(self):
        if self.locked or REDUCE_EFFECTS or not self.isVisible() or self.window().isMinimized():
            if self._t.interval() != 400:           # nothing to animate: wake up rarely
                self._t.setInterval(400)
            return
        if self._t.interval() != 33:
            self._t.setInterval(33)
        self._a = (self._a + (33 / 1400.0 if self.running else 33 / 3400.0)) % 1.0
        self.update()

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        r = self.size_px / 2 * (1.05 if self.hover and not self.locked else 1.0)
        if not self.locked and not REDUCE_EFFECTS:
            for ring, (speed, cols) in enumerate(((1.0, (BLUE_HI, BLUE, VIOLET)), (-1.55, (VIOLET, CYAN, BLUE)))):
                ang = self._a * 360.0 * speed
                for w, a in ((22, 0.10), (15, 0.16), (9, 0.26), (4, 0.4)):          # blur by layering
                    g = QConicalGradient(c, ang)
                    for k, col in enumerate(cols):
                        cc = QColor(col)
                        cc.setAlphaF(a * (0.8 if ring else 1.0))
                        g.setColorAt(k / 3.0, cc)
                        gap = QColor(col)
                        gap.setAlphaF(0.0)
                        g.setColorAt(k / 3.0 + 0.2, gap)
                    cc = QColor(cols[0])
                    cc.setAlphaF(a)
                    g.setColorAt(1.0, cc)
                    p.setPen(QPen(QBrush(g), w))
                    p.setBrush(Qt.NoBrush)
                    rr = r + 4 + ring * 3
                    p.drawEllipse(c, rr, rr)
        core = QRadialGradient(QPointF(c.x(), c.y() - r * 0.35), r * 1.2)
        if self.locked:
            core.setColorAt(0, QColor(120, 140, 170, 70))
            core.setColorAt(1, QColor(40, 50, 70, 60))
        else:
            core.setColorAt(0, QColor("#4C9BFF"))
            core.setColorAt(0.6, QColor("#0D3BB0"))
            core.setColorAt(1, QColor("#071A55"))
        p.setPen(QPen(QColor(160, 220, 255, 60), 1))
        p.setBrush(QBrush(core))
        p.drawEllipse(c, r, r)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 235 if not self.locked else 90))
        if self.running:
            for dx in (-9, 3):
                p.drawRoundedRect(QRectF(c.x() + dx, c.y() - 13, 7, 26), 2, 2)
        else:
            tri = QPainterPath()
            tri.moveTo(c.x() - 8, c.y() - 15)
            tri.lineTo(c.x() + 16, c.y())
            tri.lineTo(c.x() - 8, c.y() + 15)
            tri.closeSubpath()
            p.drawPath(tri)


class Backdrop(QWidget):
    """The scene behind the glass: near black, two soft light spots and the drawing. scene_image() caches it;
    dim darkens/blurs it while a menu is open."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._img = None
        self._ver = 0
        self.dim = False
        self.canvas_rect = None

    def resizeEvent(self, e):
        self._img = None
        super().resizeEvent(e)

    def set_dim(self, on: bool):
        self.dim = on
        self._img = None
        self.update()

    def _paint_scene(self, p: QPainter):
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, GROUND)
        for cx, cy, rad, col in SPOTS:
            g = QRadialGradient(QPointF(w * cx, h * cy), w * rad)
            g.setColorAt(0, col)
            g.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(0, 0, w, h, QBrush(g))
        p.setRenderHint(QPainter.Antialiasing)
        cr = self.canvas_rect
        if cr is None:
            return
        p.save()
        p.setClipRect(cr)
        step = 18
        for i, x in enumerate(range(int(cr.left()), int(cr.right()), step)):
            p.setPen(QPen(QColor(160, 220, 255, 30 if i % 5 else 55), 1))
            p.drawLine(x, int(cr.top()), x, int(cr.bottom()))
        for i, y in enumerate(range(int(cr.top()), int(cr.bottom()), step)):
            p.setPen(QPen(QColor(160, 220, 255, 30 if i % 5 else 55), 1))
            p.drawLine(int(cr.left()), y, int(cr.right()), y)
        c = cr.center()
        for col, shape in ((CYAN, "circle"), (AMBER, "rect")):                       # drawings glow in the layer colour
            path = QPainterPath()
            if shape == "circle":
                path.addEllipse(QPointF(c.x() - 60, c.y()), 70, 70)
            else:
                path.addRoundedRect(QRectF(c.x() + 10, c.y() - 50, 150, 100), *(2, 2) if SQUARE else (6, 6))
            for lw, a in ((9, 40), (5, 70)):
                gc = QColor(col)
                gc.setAlpha(a)
                p.setPen(QPen(gc, lw))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
            p.setPen(QPen(col, 1.6))
            p.setBrush(QColor(255, 181, 71, 40) if shape == "rect" else Qt.NoBrush)
            p.drawPath(path)
        sel = QRectF(c.x() - 140, c.y() - 85, 180, 170)
        p.setPen(QPen(QColor("#FFFFFF"), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(sel)
        p.setBrush(CYAN)
        p.setPen(Qt.NoPen)
        for pt in (sel.topLeft(), sel.topRight(), sel.bottomLeft(), sel.bottomRight()):
            p.drawRect(QRectF(pt.x() - 3, pt.y() - 3, 6, 6))
        p.restore()

    def set_canvas_rect(self, r):
        self.canvas_rect = r
        self._img = None
        self.update()

    def scene_image(self):
        if self._img is None:
            from PySide6.QtGui import QImage
            img = QImage(self.size(), QImage.Format_RGB888)
            q = QPainter(img)
            self._paint_scene(q)
            q.end()
            if self.dim:
                img = blur_image(img, 1.5, 1.0, 0.45)
            self._img = img
            self._ver += 1
        return self._img, self._ver

    def paintEvent(self, _e):
        QPainter(self).drawImage(0, 0, self.scene_image()[0])


class DemoWindow(QWidget):
    def _place_canvas(self):
        pt = self.canvas.mapTo(self.bd, self.canvas.rect().topLeft())
        self.bd.set_canvas_rect(QRectF(pt.x() + 22, pt.y() + 18, self.canvas.width() - 44, self.canvas.height() - 40))

    def __init__(self, menu=False):
        super().__init__()
        self.setWindowTitle("AxolBeam Glas-UI Prototyp")
        self.resize(1280, 760)
        bd = Backdrop(self)
        self.bd = bd
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(bd)
        root = QVBoxLayout(bd)
        root.setContentsMargins(14, 8, 14, 10)
        root.setSpacing(2)
        bar = GlassPanel(radius=16)
        bar.setFixedHeight(58)
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(26, 8, 26, 14)
        hl.addWidget(GlowLabel("AxolBeam", "title", 15, 0.18, True, 2 if not menu else 1))
        hl.addSpacing(24)
        self.menu_labels = []
        for m in ("Datei", "Bearbeiten", "Werkzeuge", "Anordnen", "Laser", "Fenster", "Hilfe"):
            lab = GlowLabel(m, "ui", 15, 0.16, True, (2 if m == "Datei" else (0 if menu else 1)))
            self.menu_labels.append(lab)
            hl.addWidget(lab)
            hl.addSpacing(10)
        hl.addStretch(1)
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {OK.name()}; background: transparent;")
        hl.addWidget(dot)
        hl.addWidget(GlowLabel("Verbunden · Pi Wohnzimmer", "ui", 14, 0.05, False, 0 if menu else 1))
        root.addWidget(bar)
        mid = QHBoxLayout()
        mid.setSpacing(2)
        root.addLayout(mid, 1)
        rail = GlassPanel(radius=18)
        rail.setFixedWidth(84)
        rl = QVBoxLayout(rail)
        rl.setContentsMargins(14, 18, 14, 22)
        for i in range(9):
            b = GlowLabel("◇▭○⌖✎A⌗⟲✂"[i], "ui", 22, level=(2 if i == 0 and not menu else (0 if menu else 1)))
            b.setAlignment(Qt.AlignCenter)
            b.setFixedSize(48, 48)
            rl.addWidget(b)
        rl.addStretch(1)
        mid.addWidget(rail)
        self.canvas = GlassPanel(radius=20)
        self.canvas.blur = False
        mid.addWidget(self.canvas, 1)
        side = GlassPanel()
        side.setFixedWidth(330)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(26, 22, 26, 26)
        lv = 0 if menu else 1
        sl.addWidget(GlowLabel("Ebenen", "title", 13, 0.2, True, 2 if not menu else 0))
        for name, col, spec in (("Schneiden", CYAN, "20 mm/s · 80 %"), ("Gravur", AMBER, "300 mm/s · 12 %")):
            row = QHBoxLayout()
            chip = QLabel()
            chip.setFixedSize(18, 18)
            chip.setStyleSheet(f"background: {col.name()}; border-radius: 9px;")
            row.addWidget(chip)
            row.addWidget(GlowLabel(name, "ui", 16, level=lv))
            row.addStretch(1)
            row.addWidget(GlowLabel(spec, "mono", 13, level=lv))
            sl.addLayout(row)
        sl.addSpacing(10)
        sl.addWidget(GlowLabel("Laser", "title", 13, 0.2, True, 2 if not menu else 0))
        sl.addWidget(GlowLabel("Bereit · Nullpunkt gesetzt", "ui", 15, level=lv))
        sl.addStretch(1)
        self.play = PlayButton()
        sl.addWidget(self.play, 0, Qt.AlignHCenter)
        mid.addWidget(side)
        status = GlassPanel(radius=14)
        status.setFixedHeight(46)
        st = QHBoxLayout(status)
        st.setContentsMargins(24, 4, 24, 12)
        st.addWidget(GlowLabel("X 123,191   Y 344,318 mm", "mono", 14, level=lv))
        st.addStretch(1)
        st.addWidget(GlowLabel("GRBL · USB · 115200", "mono", 13, level=lv))
        root.addWidget(status)
        QTimer.singleShot(0, self._place_canvas)
        if menu:
            bd.set_dim(True)
            self.menu = GlassPanel(bd, radius=18)
            self.menu.setGeometry(150, 60, 270, 250)
            ml = QVBoxLayout(self.menu)
            ml.setContentsMargins(22, 20, 22, 26)
            for k, (txt, key) in enumerate((("Neu", "Strg+N"), ("Öffnen…", "Strg+O"), ("Importieren…", "Strg+I"),
                                            ("Speichern", "Strg+S"), ("Speichern unter…", "Strg+Umschalt+S"))):
                row = QHBoxLayout()
                row.addWidget(GlowLabel(txt, "ui", 16, 0.05, False, 2 if txt.startswith("Öffnen") else 0))
                row.addStretch(1)
                row.addWidget(GlowLabel(key, "mono", 11, level=0))
                ml.addLayout(row)
            self.menu.raise_()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    app = QApplication.instance() or QApplication([])
    print(load_fonts())
    w = DemoWindow()
    w2 = DemoWindow(menu=True)
    w.show()
    w2.show()
    if argv:
        def shot():
            w.grab().save(argv[0])
            w2.grab().save(argv[0].replace(".png", "_menu.png"))
            for mode in ("locked", "running"):
                w.play.locked, w.play.running = mode == "locked", mode == "running"
                w.play.update()
                w.play.grab().save(argv[0].replace(".png", f"_play_{mode}.png"))
            app.quit()
        QTimer.singleShot(1200, shot)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
