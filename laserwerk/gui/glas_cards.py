""
from __future__ import annotations

import os
import re
import time

from .dialog_actions import DialogActions
from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QFrame, QHBoxLayout, QLabel, QLayout, QMenu, QPushButton,
                               QScrollArea, QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget, QGridLayout)
from .hand_note import HandNote
from .laser_point import PREVIEW_SECONDS
from .fresh_button import unless_stopped
from .number_field import ExactSpin

CYAN, AMBER, BLUE, OK = "#4fd1ff", "#ffb547", "#2f7bff", "#39f0a0"
EDGE = QColor(150, 172, 205, 51)         # .20
SOFT = QColor(190, 215, 240, 194)
DIM = QColor(190, 215, 240, 119)
TEXT = QColor("#eaf4ff")

CARD_TITLES = {"Schnitte / Ebenen": "Ebenen", "Laser": "Laserparameter", "Bewegen": "Gerätesteuerung"}

# ------------------------------------------------------------------ texts (English source -> German)
_DE = {
    "No layers yet. Draw a shape.": "Noch keine Ebenen. Zeichne eine Form.",
    "No output": "keine Ausgabe",
    "More settings": "Weitere Einstellungen",
    "Visibility: show or hide this layer on the canvas.":
        "Sichtbarkeit: Ebene auf der Zeichenfläche zeigen oder ausblenden.",
    "Output: this layer is sent to the laser.": "Ausgabe: Die Ebene wird gelasert.",
    "Air Assist for this layer: a stream of air at the cutting point that keeps smoke and flames away.":
        "Air Assist für diese Ebene: ein Luftstrom an der Schnittstelle, der Rauch und Flammen fernhält.",
    "Click selects the layer. Double click opens the Cut Settings Editor. Shift+click selects all shapes of the layer. "
    "Right click: more actions.":
        "Klick wählt die Ebene. Doppelklick öffnet den Cut Settings Editor. Umschalt+Klick wählt alle Formen der Ebene. "
        "Rechtsklick: weitere Aktionen.",
    "Actions for all layers (enable, show, Air Assist, sort cuts last).":
        "Aktionen für alle Ebenen (aktivieren, zeigen, Air Assist, Schnitte zuletzt).",
    "Layer table with all columns, colour, mode, Power Min, interval and Cut Settings.":
        "Ebenentabelle mit allen Spalten, Farbe, Modus, Mindestleistung, Linienabstand und Schnitteinstellungen.",
    "All layers": "Alle Ebenen",
    "Plate thickness. The cutting values follow from it.": "Plattenstärke. Daraus folgen die Schneidwerte.",
    "Material thickness (mm)": "Materialstärke (mm)",
    "Thickness of the plate in mm, measured with calipers. Type it in; it sets the focus depth when cutting. "
    "If it is missing, AxolBeam asks once before the start.":
        "Stärke der Platte in mm, mit dem Messschieber gemessen. Einfach eintippen; sie bestimmt beim Schneiden die "
        "Fokustiefe. Fehlt sie, fragt AxolBeam einmal vor dem Start.",
    "Material": "Material", "Not chosen": "Nicht gewählt", "Default": "Standard",
    "Material of the plate. The list comes from the Material Library; \"Default\" is a plain plate without a name.":
        "Material der Platte. Die Liste kommt aus der Materialbibliothek; „Standard“ ist eine Platte ohne besonderen Namen.",
    "Thickness and material": "Stärke und Material",
    "Before the start: how thick is the plate and what is it made of? AxolBeam needs this for the focus depth.":
        "Vor dem Start: Wie dick ist die Platte und woraus besteht sie? AxolBeam braucht das für die Fokustiefe.",
    "Probe the surface with the Z probe first":
        "Stattdessen Oberfläche antasten (Z-Taststift)",
    "The head probes the plate surface first; the thickness is not asked. Only offered when the Z reference is valid.":
        "Der Kopf tastet zuerst die Plattenoberfläche an; die Stärke wird nicht abgefragt. Wird nur angeboten, "
        "wenn der Z-Bezug gültig ist.",
    "Start": "Start", "Cancel": "Abbrechen",
    "Material values": "Materialwerte",
    "Cutting table per plate thickness and start values for engraving.":
        "Schneidtabelle je Plattenstärke und Startwerte fürs Gravieren.",
    "Laser power in percent of the maximum. Too much burns, too little does not cut through. "
    "Locked while the values come from the plate thickness.":
        "Laserleistung in Prozent des Maximums. Zu viel verbrennt, zu wenig schneidet nicht durch. "
        "Gesperrt, solange die Werte aus der Plattenstärke kommen.",
    "Speed of the head while burning, in mm per second (1 mm/s = 60 mm/min). Slower burns deeper. The scale ends at "
    "the top speed of the device. Locked while the values come from the plate thickness.":
        "Geschwindigkeit des Kopfes beim Brennen, in mm pro Sekunde (1 mm/s = 60 mm/min). Langsamer brennt tiefer. Die "
        "Skala endet bei der Höchstgeschwindigkeit des Geräts. Gesperrt, solange die Werte aus der Plattenstärke kommen.",
    "How often the line is traced. More passes cut deeper. "
    "Locked while the values come from the plate thickness.":
        "Wie oft die Linie abgefahren wird. Mehr Durchgänge schneiden tiefer. "
        "Gesperrt, solange die Werte aus der Plattenstärke kommen.",
    "Passes": "Durchgänge",
    "Values from plate thickness": "Werte aus Plattenstärke",
    "Step size in mm for every click on the arrows.": "Schrittweite in mm für jeden Klick auf die Pfeile.",
    "Move the head up by one step": "Kopf einen Schritt nach oben",
    "Move the head down by one step": "Kopf einen Schritt nach unten",
    "Move the head left by one step": "Kopf einen Schritt nach links",
    "Move the head right by one step": "Kopf einen Schritt nach rechts",
    "Homing: the head drives to the end switches and learns where zero is.":
        "Homing: Der Kopf fährt an die Endschalter und lernt dort, wo Null ist.",
    "Raise the head (Z) by one step": "Kopf (Z) einen Schritt anheben",
    "Lower the head (Z) by one step": "Kopf (Z) einen Schritt absenken",
    "Reference": "Referenz",
    "Reference run (Homing): the head drives to the end switches and learns where zero is.":
        "Referenzfahrt (Homing): Der Kopf fährt an die Endschalter und lernt dort, wo Null ist.",
    "Frame the job: the head traces the outline of the job without burning (Shift+click: with laser).":
        "Rahmen: Der Kopf fährt den Umriss des Auftrags ab, ohne zu brennen (Umschalt+Klick: mit Laser).",
    "Measure Z height": "Z-Höhe messen",
    "Probe the material surface with the Z probe, so the focus height is known.":
        "Die Materialoberfläche mit dem Taststift antasten, damit die Fokushöhe bekannt ist.",
    "Connect the laser first.": "Verbinde zuerst den Laser.",
    "Click opens the settings of the layer right below. Double click opens the Cut Settings Editor. "
    "Shift+click selects all shapes of the layer. Right click: more actions.":
        "Klick öffnet die Einstellungen der Ebene direkt darunter. Doppelklick öffnet den Cut Settings Editor. "
        "Umschalt+Klick wählt alle Formen der Ebene. Rechtsklick: weitere Aktionen.",
    "Power (top bar) and speed (bottom bar) of this layer. The numbers stand under the name.":
        "Leistung (obere Leiste) und Tempo (untere Leiste) dieser Ebene. Die Zahlen stehen unter dem Namen.",
    "Line · Cut": "Linie · Schneiden", "Line · Engrave": "Linie · Gravur", "Surface fill": "Fläche füllen",
    "Offset fill": "Versatzfüllung", "Burn image": "Bild brennen",
    "Line · Cut: the head follows the line and cuts through. Focus goes into the material.":
        "Linie · Schneiden: Der Kopf fährt die Linie ab und schneidet durch. Der Fokus liegt im Material.",
    "Line · Engrave: the head follows the line and burns it into the surface (low power).":
        "Linie · Gravur: Der Kopf fährt die Linie ab und brennt sie in die Oberfläche (wenig Leistung).",
    "Surface fill: the surface is burnt line by line (engraving).":
        "Fläche füllen: Die Fläche wird Zeile für Zeile gebrannt (Gravur).",
    "Offset fill: the surface is burnt in rings that follow the outline.":
        "Versatzfüllung: Die Fläche wird in Ringen gebrannt, die der Kontur folgen.",
    "Burn image: a picture is burnt as dots.": "Bild brennen: Ein Bild wird als Punkte gebrannt.",
    "Locked while the values come from the plate thickness.": "Gesperrt, solange die Werte aus der Plattenstärke kommen.",
    "Laser power in percent of the maximum. Too much burns, too little does not cut through.":
        "Laserleistung in Prozent des Maximums. Zu viel verbrennt, zu wenig schneidet nicht durch.",
    "Speed of the head while burning, in mm per second (1 mm/s = 60 mm/min). Slower burns deeper. The scale ends at "
    "the top speed of the device.":
        "Geschwindigkeit des Kopfes beim Brennen, in mm pro Sekunde (1 mm/s = 60 mm/min). Langsamer brennt tiefer. Die "
        "Skala endet bei der Höchstgeschwindigkeit des Geräts.",
    "How often the line is traced. More passes cut deeper.": "Wie oft die Linie abgefahren wird. Mehr Durchgänge schneiden tiefer.",
    "Speed (mm/s)": "Tempo (mm/s)",
    "Output to laser": "Ausgabe",
    "ADVANCED": "ERWEITERT",
    "More values of this layer: interval, minimum power, run-out, kerf, overcut, bridges.":
        "Weitere Werte dieser Ebene: Linienabstand, Mindestleistung, Auslauf, Kerf, Überschnitt, Stege.",
    "Line interval": "Linienabstand", "Minimum power": "Mindestleistung", "Overscan (run-out)": "Überlauf (Auslauf)",
    "Kerf compensation": "Kerf-Ausgleich", "Overcut": "Überschnitt", "Bi-directional fill": "Zwei-Richtungs-Gravur",
    "Bridges (tabs)": "Stege", "Constant power (M3)": "Konstante Leistung (M3)",
    "Distance between the burnt lines when filling. Smaller is finer and slower.":
        "Abstand der gebrannten Linien beim Füllen. Kleiner ist feiner und langsamer.",
    "Lowest power while the head slows down in corners (Power Min).":
        "Kleinste Leistung, solange der Kopf in Ecken langsamer wird (Power Min).",
    "Run-out at the line ends when filling, so the head is at full speed inside the shape. In percent of the speed.":
        "Auslauf an den Zeilenenden beim Füllen, damit der Kopf in der Form schon volle Fahrt hat. In Prozent des Tempos.",
    "Width of the beam: outer outlines grow and holes shrink by half of this value.":
        "Breite des Strahls: Außenkonturen werden größer und Löcher kleiner, um die Hälfte dieses Werts.",
    "The cut runs this far past its start on closed outlines, so the part falls out cleanly.":
        "Der Schnitt läuft bei geschlossenen Konturen so weit über den Anfang hinaus, damit das Teil sauber herausfällt.",
    "Fill lines are burnt back and forth. Faster; one direction only is more exact.":
        "Die Füllzeilen werden hin und zurück gebrannt. Schneller; nur in eine Richtung ist genauer.",
    "Small bridges keep cut parts in the sheet. Number and size: Cut Settings Editor.":
        "Kleine Stege halten geschnittene Teile in der Platte. Anzahl und Größe: Cut Settings Editor.",
    "Power stays the same in curves and corners instead of being reduced with the speed. Default: off (dynamic).":
        "Leistung bleibt in Kurven und Ecken gleich, statt mit dem Tempo herunterzuregeln. Standard: aus (dynamisch).",
    "Power, speed and passes of a layer: click the layer in the Layers card.":
        "Leistung, Tempo und Durchgänge einer Ebene: Klicke die Ebene in der Karte „Ebenen“ an.",
    "The settings of each layer open right below its row in the Layers card.":
        "Die Einstellungen jeder Ebene öffnen sich direkt unter ihrer Zeile in der Karte „Ebenen“.",
}


def _register_texts():
    from . import i18n_de
    for k, v in _DE.items():
        i18n_de.DE2.setdefault(k, v)
    i18n_de.DE2.setdefault("Frame", "Rahmen")
    for k, v in (("Cut", "Schneiden"), ("Line", "Linie"), ("Fill", "Füllen"), ("Offset", "Versatz"),
                 ("Image", "Bild")):
        i18n_de.DE2.setdefault(k, v)


_BACK: dict = {}      # shown text -> English original, so a language switch can find the original again


def _t(text: str) -> str:
    """Text for the current language (for texts that are set while running)."""
    from . import i18n_de
    out = i18n_de.de(text) if i18n_de.LANGUAGE == "de" else text
    _BACK[out] = text
    return out


def _retag(root: QWidget):
    """Tell the language switch (i18n_de.translate_widgets) the English original of every text built with _t()."""
    for w in [root] + root.findChildren(QWidget):
        for prop, getter in (("text", "text"), ("tip", "toolTip")):
            fn = getattr(w, getter, None)
            if fn is None:
                continue
            v = fn()
            if v in _BACK and w.property("en_" + prop) is None:
                w.setProperty("en_" + prop, _BACK[v])


def _num(x: float, dec: int = 1) -> str:
    from . import i18n_de
    s = f"{x:.{dec}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",") if i18n_de.LANGUAGE == "de" else s


def _fix(x: float, dec: int = 2) -> str:
    from . import i18n_de
    s = f"{x:.{dec}f}"
    return s.replace(".", ",") if i18n_de.LANGUAGE == "de" else s


def _reduce() -> bool:
    from . import glass
    return bool(glass.REDUCE_EFFECTS)


def _mono(px: int) -> QFont:
    f = QFont()
    f.setFamilies(["Share Tech Mono", "Cascadia Mono", "Consolas"])
    f.setPixelSize(px)
    f.setWeight(QFont.Normal)
    return f


def _glow(p: QPainter, c: QPointF, r: float, col: QColor, alpha: int):
    g = QRadialGradient(c, r)
    a = QColor(col)
    a.setAlpha(alpha)
    b = QColor(col)
    b.setAlpha(0)
    g.setColorAt(0, a)
    g.setColorAt(1, b)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(c, r, r)


def sheet() -> str:
    return f"""
QPushButton#chip, QPushButton#ghost, QToolButton#moretoggle {{ background: transparent; border: 1px solid rgba(150,172,205,51);
    border-radius: 2px; color: rgba(190,215,240,158); padding: 4px 10px; }}
QPushButton#chip:hover, QPushButton#ghost:hover {{ color: #ffffff; border-color: {CYAN}; background: rgba(79,209,255,26); }}
QPushButton#chip:checked {{ color: {CYAN}; border: 1px solid rgba(79,209,255,153); background: rgba(79,209,255,26); }}
QPushButton#chip:disabled, QPushButton#ghost:disabled {{ color: rgba(190,215,240,77); border-color: rgba(150,172,205,30); background: transparent; }}
QPushButton#ghost {{ padding: 7px 6px; }}
QToolButton#moretoggle {{ border: none; padding: 4px 2px; font-family: "Orbitron", "Bahnschrift", "Segoe UI"; font-size: 7.5pt;
    letter-spacing: 1px; text-align: left; }}
QToolButton#moretoggle:hover {{ color: #ffffff; background: transparent; }}
QToolButton#tbtn {{ background: transparent; border: 1px solid rgba(150,172,205,51); border-radius: 2px; padding: 3px; }}
QToolButton#tbtn:hover {{ border-color: {CYAN}; background: rgba(79,209,255,26); }}
QToolButton#tbtn:disabled {{ border-color: rgba(150,172,205,30); }}
QFrame#lrow {{ border: 1px solid transparent; border-radius: 2px; background: transparent; }}
QFrame#lrow[sel="true"] {{ border: 1px solid transparent; background: transparent; }}
QToolButton#advtoggle {{ background: transparent; border: none; color: {CYAN}; padding: 4px 2px; text-align: left;
    font-family: "Orbitron", "Bahnschrift", "Segoe UI"; font-size: 7.5pt; letter-spacing: 1px; }}
QToolButton#advtoggle:hover {{ color: #ffffff; }}
QFrame#xyzrow {{ border: 1px solid rgba(150,172,205,51); border-radius: 2px; }}
QLabel#soft {{ color: rgba(190,215,240,158); }}
QLabel#empty {{ color: rgba(190,215,240,158); padding: 10px 4px; }}
"""


# ------------------------------------------------------------------ small widgets
class FlowLayout(QLayout):
    """Chips that wrap onto the next line when the card is narrow."""

    def __init__(self, parent=None, h=6, v=6):
        super().__init__(parent)
        self._items, self._h, self._v = [], h, v
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._lay(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._lay(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _lay(self, rect, test):
        x, y, row_h = rect.x(), rect.y(), 0
        for it in self._items:
            w, h = it.sizeHint().width(), it.sizeHint().height()
            if x + w > rect.right() + 1 and row_h > 0:
                x, y, row_h = rect.x(), y + row_h + self._v, 0
            if not test:
                it.setGeometry(QRect(x, y, w, h))
            x += w + self._h
            row_h = max(row_h, h)
        return y + row_h - rect.y()


class GlowSlider(QSlider):
    """Thin track with a glowing fill and a white round thumb (.slider in the target).
    The mouse sets round numbers, so close together that none of them is skipped. curve 2 leaves more room for the
    low values: the speeds one cuts and engraves with are a small part of what the head can do."""

    def __init__(self, color: str, curve: float = 1.0):
        super().__init__(Qt.Horizontal)
        self.curve = curve
        self.col = QColor(color)
        self.setFixedHeight(22)
        self.setCursor(Qt.PointingHandCursor)

    def _x(self, v):
        span = max(1, self.maximum() - self.minimum())
        return 8 + (self.width() - 16) * max(0.0, (v - self.minimum()) / span) ** (1 / self.curve)

    def _at(self, x: float) -> float:
        f = max(0.0, min(1.0, (x - 8) / max(1, self.width() - 16)))
        return self.minimum() + (self.maximum() - self.minimum()) * f ** self.curve

    def value_at(self, x: float) -> int:
        return max(self._round(x), self._round(x - 1))  # never back while the mouse goes on: where the steps change

    def _round(self, x: float) -> int:
        from .number_field import nice_step
        v = self._at(x)
        if v in (self.minimum(), self.maximum()):
            return int(v)
        step = nice_step(max(self._at(x + 1) - v, v - self._at(x - 1)))
        return max(self.minimum(), min(self.maximum(), round(v / step) * step))

    def _jump(self, e):
        self.setValue(self.value_at(e.position().x()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.isEnabled():
            self.setSliderDown(True)
            self._jump(e)
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self._jump(e)

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.setSliderDown(False)

    def wheelEvent(self, e):
        """The mouse wheel never changes a value: it would go unnoticed when scrolling the column."""
        e.ignore()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.38)
        mid = self.height() / 2
        x0, x1, xs = 8.0, self.width() - 8.0, self._x(self.value())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(160, 200, 255, 41))
        p.drawRoundedRect(QRectF(x0, mid - 1.5, x1 - x0, 3), 1.5, 1.5)
        if not _reduce():
            for w, a in ((9, 28), (5, 46)):
                c = QColor(self.col)
                c.setAlpha(a)
                p.setPen(QPen(c, w, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(x0, mid), QPointF(xs, mid))
        p.setPen(QPen(self.col, 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x0, mid), QPointF(xs, mid))
        if not _reduce():
            _glow(p, QPointF(xs, mid), 12, self.col, 110)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(xs, mid), 6.5, 6.5)


class IconToggle(QAbstractButton):
    """Square 26 px toggle with a painted symbol: eye (visibility), out (output) or air (Air Assist)."""

    def __init__(self, kind: str, tip: str):
        super().__init__()
        self.kind = kind
        self.setCheckable(True)
        self.setFixedSize(26, 26)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(tip)
        self.setToolTip(tip)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, hov = self.isChecked(), self.underMouse()
        col = QColor(CYAN) if on else QColor("#96aabd")
        edge = QColor(CYAN) if self.hasFocus() else (QColor(79, 209, 255, 165) if hov else QColor(EDGE))
        p.setPen(QPen(edge, 1))
        p.setBrush(QColor(79, 209, 255, 20) if on else Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, 25, 25), 2, 2)
        p.translate(13, 13)
        p.setPen(QPen(col, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if self.kind == "eye":
            path = QPainterPath()
            path.moveTo(-8, 0)
            path.quadTo(0, -9.5, 8, 0)
            path.quadTo(0, 9.5, -8, 0)
            p.drawPath(path)
            if on:
                p.setBrush(col)
                p.drawEllipse(QPointF(0, 0), 2.8, 2.8)
            else:
                p.drawLine(QPointF(-7, 7), QPointF(7, -7))
        elif self.kind == "out":
            # laser head with a status dot: green tick = this layer is sent to the laser, grey = not
            p.resetTransform()
            k = 1.15
            _draw_laser_head(p, col, k, ox=1.2, oy=1.6)
            p.setPen(QPen(col, 1.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(10.7 * k + 1.4, 10.6 * k + 1.8), QPointF(10.7 * k + 1.4, 13.0 * k + 1.8))
            dot = QColor(70, 220, 120) if on else QColor(DIM)
            p.setPen(QPen(QColor(10, 18, 32), 1.2))
            p.setBrush(dot)
            p.drawEllipse(QPointF(18.5, 18.5), 5.3, 5.3)
            p.setPen(QPen(QColor(10, 18, 32) if on else QColor(40, 50, 66), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if on:
                p.drawPolyline([QPointF(16.6, 18.6), QPointF(18.1, 20.0), QPointF(20.6, 17.0)])
            else:
                p.drawLine(QPointF(16.8, 18.5), QPointF(20.2, 18.5))
            p.setBrush(Qt.NoBrush)
        else:
            # Compressed air jet. Three streamlines, distinct from a ventilation fan.
            for x, y, radius, turn in ((-8, -3, 2.6, -1), (-9, 0, 3.2, -1), (-6, 3, 2.7, 1)):
                end = 6 if y == 0 else 0
                path = QPainterPath(QPointF(x, y))
                path.lineTo(end, y)
                path.cubicTo(end + 1.5 * radius, y, end + 1.5 * radius, y + turn * radius * 2,
                             end, y + turn * radius * 2)
                path.quadTo(end - radius, y + turn * radius * 2,
                            end - radius, y + turn * radius)
                p.drawPath(path)
        if self.kind == "air" and not on:
            p.setPen(QPen(QColor("#0c1826"), 4))
            p.drawLine(QPointF(-8, 8), QPointF(8, -8))
            p.setPen(QPen(col, 1.6))
            p.drawLine(QPointF(-8, 8), QPointF(8, -8))
        if on and not _reduce():
            p.resetTransform()
            _glow(p, QPointF(13, 13), 14, QColor(CYAN), 38)


class ModeBox(QComboBox):
    ""

    def __init__(self, action: str, color: str):
        super().__init__()
        from ..core.material import ACTION_LABELS, ACTIONS
        self.setFixedWidth(176)
        self.setToolTip(_t("What the layer does: cut, score, engrave a surface (fill), offset fill or burn an image. "
                           "The canvas shows the effect at once."))
        for a in ACTIONS:
            self.addItem(self._icon(a, color), ACTION_LABELS[a], a)
        self.setCurrentIndex(max(0, self.findData(action)))

    @staticmethod
    def _icon(action: str, color: str) -> QIcon:
        pm = QPixmap(26, 16)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(color)
        r = QRectF(1, 1, 24, 14)
        if action == "cut":
            p.setPen(QPen(QColor(235, 240, 250), 2))
            p.drawLine(QPointF(2, 8), QPointF(24, 8))
            p.setPen(QPen(QColor(255, 255, 255), 3))
            p.drawPoint(QPointF(13, 8))
        elif action == "score":
            p.setPen(QPen(c.lighter(150), 1))
            p.drawLine(QPointF(2, 8), QPointF(24, 8))
        elif action == "engrave":
            p.setPen(QPen(c, 1))
            for y in range(3, 15, 3):
                p.drawLine(QPointF(2, y), QPointF(24, y))
        elif action == "offset_fill":
            p.setPen(QPen(c, 1))
            p.setBrush(Qt.NoBrush)
            for k in range(3):
                p.drawRect(r.adjusted(k * 3, k * 2, -k * 3, -k * 2))
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            for x in range(3, 25, 4):
                for y in range(3, 15, 4):
                    p.drawEllipse(QPointF(x, y), 1.1, 1.1)
        p.end()
        return QIcon(pm)


class Swatch(QWidget):
    """Colour square with a glow (.lsw)."""

    def __init__(self, color: str):
        super().__init__()
        self.col = QColor(color)
        self.setFixedSize(24, 24)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(12, 12)
        if not _reduce():
            _glow(p, c, 12, self.col, 120)
        p.setPen(Qt.NoPen)
        p.setBrush(self.col)
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 1, 1)


class PadButton(QAbstractButton):
    """One key of the 3x3 jog cross: arrow or HOME."""
    LOCKED = 0.6                                    # plainly weaker than a free key, and still to be read

    def __init__(self, kind: str, tip: str):
        super().__init__()
        self.kind = kind
        self.setFixedSize(33, 33)                     # compact jog cross (3 x 33 + gaps = 105 px)
        self.setToolTip(tip)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        home = self.kind == "home"
        hov, down, ena = self.underMouse(), self.isDown(), self.isEnabled()
        if not ena:
            p.setOpacity(self.LOCKED)
        edge = QColor(79, 209, 255, 140) if (home or hov) else QColor(EDGE)
        p.setPen(QPen(edge, 1))
        p.setBrush(QColor(79, 209, 255, 46 if down else (30 if hov else 0)))
        sz = self.width()
        p.drawRoundedRect(QRectF(0.5, 0.5, sz - 1, sz - 1), 2, 2)
        col = QColor(CYAN) if home else (QColor("#ffffff") if hov else QColor(SOFT))
        if home:                                      # a little house instead of the word
            p.translate(sz / 2, sz / 2 + 1)
            p.setPen(QPen(col, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            roof = QPainterPath()
            roof.moveTo(-8, -1)
            roof.lineTo(0, -8.5)
            roof.lineTo(8, -1)
            p.drawPath(roof)
            p.drawRect(QRectF(-5.5, -2.5, 11, 9))
            p.setBrush(col)
            p.drawRect(QRectF(-1.6, 1.8, 3.2, 4.7))
            return
        if self.kind in ("zup", "zdown"):              # "Z" with an arrow above (up) or below (down)
            up = self.kind == "zup"
            p.setPen(col)
            p.setFont(_mono(11))
            p.drawText(QRectF(0, (4 if up else -4), sz, sz), Qt.AlignCenter, "Z")
            p.translate(sz / 2, 8 if up else sz - 8)
            p.setPen(QPen(col, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if not up:
                p.rotate(180)
            p.drawLine(QPointF(-5, 2.5), QPointF(0, -2.5))
            p.drawLine(QPointF(5, 2.5), QPointF(0, -2.5))
            return
        p.translate(sz / 2, sz / 2)
        p.setPen(QPen(col, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        rot = {"up": 0, "right": 90, "down": 180, "left": 270}[self.kind]
        p.rotate(rot)
        p.drawLine(QPointF(0, 7), QPointF(0, -7))
        p.drawLine(QPointF(-5.5, -1.5), QPointF(0, -7))
        p.drawLine(QPointF(5.5, -1.5), QPointF(0, -7))


class MoreSection(QWidget):
    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self, "_hidden_for_good", False):
            self.hide()

    """'Weitere Einstellungen': folds the complete old panel away. The panel sits in a holder widget, so it is never
    hidden by itself and shows normally again when it is handed back to its dock."""

    def __init__(self, title_en: str, tip_en: str, inner: QWidget):
        self._hidden_for_good = True
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 2, 0, 0)
        v.setSpacing(2)
        self.head = QToolButton()
        self.head.setObjectName("moretoggle")
        self.head.setText(title_en)
        self.head.setToolTip(tip_en)
        self.head.setArrowType(Qt.RightArrow)
        self.head.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setCheckable(True)
        self.head.toggled.connect(self._toggle)
        v.addWidget(self.head)
        self.holder = QWidget()
        hl = QVBoxLayout(self.holder)
        hl.setContentsMargins(0, 4, 0, 0)
        hl.addWidget(inner)
        self.inner = inner
        v.addWidget(self.holder)
        self.holder.setVisible(False)

    def _toggle(self, on: bool):
        self.head.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.holder.setVisible(on)


def _title(text: str) -> QLabel:
    l = QLabel(text)
    l.setObjectName("soft")
    return l


class _CardBody(QWidget):
    """Common base: own style sheet, a poll timer that keeps the view in step with the old panel."""

    def __init__(self, win, panel):
        super().__init__()
        self.win, self.panel = win, panel
        self._fx = _reduce()
        self.setStyleSheet(sheet())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def link(self, signal, slot):
        signal.connect(slot)

    def start(self, ms=250):
        self.timer.start(ms)

    def _tick(self):
        if self._fx != _reduce():
            self._fx = _reduce()
            for w in self.findChildren(QWidget):
                w.update()
        self.sync()

    def sync(self):
        pass




def _vivid(color) -> QColor:
    """Layer colours like black or deep blue vanish on the dark glass: lift them to a readable brightness."""
    c = QColor(color)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    if lum >= 150:
        return c
    t = (150 - lum) / (255 - lum)
    return QColor(int(c.red() + (255 - c.red()) * t), int(c.green() + (255 - c.green()) * t),
                  int(c.blue() + (255 - c.blue()) * t))


def _lum(c: QColor) -> float:
    """Relative luminance (sRGB) of a colour, 0 to 1."""
    def lin(v):
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(c.red()) + 0.7152 * lin(c.green()) + 0.0722 * lin(c.blue())


_ACCENT: dict = {}


def accent(color) -> QColor:
    ""
    c = QColor(color)
    key = c.rgb()
    a = _ACCENT.get(key)
    if a is None:
        if key == QColor("#000000").rgb():
            a = QColor("#cddaea")
        else:
            a = QColor(c)
            t = 0
            while _lum(a) < 0.32 and t < 100:
                t += 1
                k = t / 100.0
                a = QColor(round(c.red() + (255 - c.red()) * k), round(c.green() + (255 - c.green()) * k),
                           round(c.blue() + (255 - c.blue()) * k))
        _ACCENT[key] = a
    return QColor(a)


def draw_pattern(p: QPainter, action: str, color, glow: bool = True):
    """Mode symbol on a 30 x 22 grid: line + dot (cut), thin line (score), lines (fill), rings (offset fill),
    dots (image). With glow (OLED look) unless effects are reduced."""
    true = QColor(color)
    c = accent(color)
    dark = c.rgb() != true.rgb()          # a dark colour: the true colour on a light underline, so black stays black
    g = glow and not _reduce()
    lines, rects, dots, width = [], [], [], 1.0
    if action == "cut":
        lines, width = [(3, 11, 27, 11)], 2.0
    elif action == "score":
        lines = [(3, 11, 27, 11)]
    elif action == "engrave":
        lines = [(3, y, 27, y) for y in range(4, 20, 3)]
    elif action == "offset_fill":
        rects = [(3 + k * 3, 3 + k * 2, 24 - k * 6, 16 - k * 4) for k in range(4)]
    else:
        dots = [(x, y) for x in range(5, 28, 4) for y in range(5, 20, 4)]
    p.setBrush(Qt.NoBrush)
    if dark and (lines or rects):
        width = max(width, 1.6)
        passes = ((width + 2.2, c), (width, true))
    else:
        passes = (((width + 3, QColor(c.red(), c.green(), c.blue(), 46)),) if g else ()) + ((width, c),)
    for wd, col in passes:
        p.setPen(QPen(col, wd, Qt.SolidLine, Qt.RoundCap))
        for x1, y1, x2, y2 in lines:
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        for x, y, w, h in rects:
            p.drawRect(QRectF(x, y, w, h))
    p.setPen(Qt.NoPen)
    for x, y in dots:
        if dark:
            p.setBrush(c)
            p.drawEllipse(QPointF(x, y), 1.9, 1.9)
            p.setBrush(true)
            p.drawEllipse(QPointF(x, y), 1.0, 1.0)
            continue
        if g:
            p.setBrush(QColor(c.red(), c.green(), c.blue(), 55))
            p.drawEllipse(QPointF(x, y), 2.6, 2.6)
        p.setBrush(c)
        p.drawEllipse(QPointF(x, y), 1.2, 1.2)
    if action == "cut":
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(15, 11), 2.2, 2.2)


def pattern_icon(action: str, color, w: int = 24, h: int = 18) -> QIcon:
    pm = QPixmap(w * 2, h * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(w / 30.0, h / 22.0)
    draw_pattern(p, action, color)
    p.end()
    return QIcon(pm)


class PatternIcon(QWidget):
    """The mode symbol of a layer in its head."""

    def __init__(self, action: str, color: str):
        super().__init__()
        self.action, self.color = action, color
        self.setFixedSize(30, 22)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        draw_pattern(p, self.action, self.color)


class Gauges(QWidget):
    """Two small glowing bars in the layer colour: power (top) and speed (bottom)."""

    def __init__(self, color: str):
        super().__init__()
        self.color = _vivid(color)
        self.pw = self.sp = 0.0
        self.live = True
        self.setFixedSize(52, 22)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_values(self, pw: float, sp: float, live: bool):
        pw, sp = max(0.0, min(1.0, pw)), max(0.0, min(1.0, sp))
        if (pw, sp, live) != (self.pw, self.sp, self.live):
            self.pw, self.sp, self.live = pw, sp, live
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.live:
            p.setOpacity(0.35)
        p.setPen(Qt.NoPen)
        for y, f in ((4, self.pw), (13, self.sp)):
            p.setBrush(QColor(160, 200, 255, 41))
            p.drawRoundedRect(QRectF(1, y, 50, 4), 2, 2)
            if f <= 0:
                continue
            w = max(3.0, 50 * f)
            if not _reduce():
                g = QColor(self.color)
                g.setAlpha(55)
                p.setBrush(g)
                p.drawRoundedRect(QRectF(-1, y - 2, w + 4, 8), 4, 4)
            p.setBrush(self.color)
            p.drawRoundedRect(QRectF(1, y, w, 4), 2, 2)


class Field(QWidget):
    """Label + number field + glowing slider. The slider works on whole numbers (value * scale)."""

    def __init__(self, label: str, color: str, lo: float, hi: float, scale: int, decimals: int, suffix: str, tip: str,
                 apply, step: float = 0.0, curve: float = 1.0):
        super().__init__()
        from .number_field import NumberField, SliderNumber
        step = step or 1 / scale
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(1)
        row = QHBoxLayout()
        self.name = QLabel(label)
        self.name.setObjectName("soft")
        self.number = NumberField(lo, hi, decimals, suffix, step)
        self.number.setFont(_mono(13))
        self.number.setFixedWidth(132)
        self.number.setAccessibleName(label)
        self.name.setBuddy(self.number)
        row.addWidget(self.name)
        row.addStretch(1)
        row.addWidget(self.number)
        self.slider = GlowSlider(color, curve)
        self.slider.setRange(int(round(lo * scale)), int(round(hi * scale)))
        self.slider.setSingleStep(max(1, int(round(step * scale))))
        self.slider.setPageStep(max(1, int(round((hi - lo) * scale / 10))))
        for w in (self, self.name, self.number, self.slider):
            w.setToolTip(tip)
        v.addLayout(row)
        v.addWidget(self.slider)
        self.pair = SliderNumber(self.slider, self.number, scale, apply)
        self.apply, self.set_value, self.set_max = apply, self.pair.set_value, self.pair.set_max

    def set_enabled(self, on: bool):
        for w in (self.slider, self.name, self.number):
            w.setEnabled(on)


_MODE_TEXT = {"cut": "Line · Cut", "score": "Line · Engrave", "engrave": "Surface fill", "offset_fill": "Offset fill",
              "image": "Burn image"}

_MODE_SHORT = {"cut": "Cut", "score": "Line", "engrave": "Fill", "offset_fill": "Offset", "image": "Image"}
_MODE_TIP = {
    "cut": "Line · Cut: the head follows the line and cuts through. Focus goes into the material.",
    "score": "Line · Engrave: the head follows the line and burns it into the surface (low power).",
    "engrave": "Surface fill: the surface is burnt line by line (engraving).",
    "offset_fill": "Offset fill: the surface is burnt in rings that follow the outline.",
    "image": "Burn image: a picture is burnt as dots.",
}


class RowBody(QWidget):
    """Settings of one layer, right below its row: mode chips, three glowing sliders, switches, and an ADVANCED part.
    All values are read from and written to the old panel fields, so saving and undo work as before."""

    def __init__(self, card: "LayersCard", l):
        super().__init__()
        from ..core.material import ACTIONS
        self.card, self.idx, self.color = card, l.index, l.color
        p = card.panel
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 2, 8, 8)
        v.setSpacing(8)
        host = QWidget()
        fl = FlowLayout(host, 4, 4)
        self.chips: dict = {}
        for a in ACTIONS:
            b = QPushButton(_t(_MODE_TEXT[a]))
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setIcon(pattern_icon(a, l.color, 24, 18))
            b.setIconSize(QSize(24, 18))
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(_t(_MODE_TIP[a]))
            b.clicked.connect(lambda _=False, act=a: card.set_action(self.idx, act))
            fl.addWidget(b)
            self.chips[a] = b
        v.addWidget(host)

        def put(name, setter):
            return lambda val: card.edit(self.idx, lambda: setter(val))
        locked = " " + _t("Locked while the values come from the plate thickness.")
        self.f_pow = Field(_t("Power"), CYAN, 0, 100, 10, 2, " %",
                           _t("Laser power in percent of the maximum. Too much burns, too little does not cut through.")
                           + locked, put("power", lambda x: p.power.setValue(x)), 1)
        from ..core.units import norm_unit, speed_decimals, speed_factor
        self.unit = norm_unit(getattr(getattr(card.win, "device", None), "speed_units", "mm/min"))
        k = speed_factor(self.unit)
        self.k = k
        dec = speed_decimals(self.unit)
        self.f_spd = Field(_t(f"Speed ({self.unit})"), AMBER,
                           round(30.0 / k, 3), card.speed_max() * 60.0 / k, {"mm/s": 10, "mm/min": 1, "inch/s": 100,
                                                                         "inch/min": 10}[self.unit],
                           dec, f" {self.unit}",
                           _t("Speed of the head while burning, in mm per second (1 mm/s = 60 mm/min). Slower burns "
                              "deeper. The scale ends at the top speed of the device.") + locked,
                           put("speed", lambda x, k=k: p.speed.setValue(x * k)), 10 if k == 1 else 0.0, 2)
        self.f_pas = Field(_t("Passes"), BLUE, 1, 10, 1, 0, "",
                           _t("How often the line is traced. More passes cut deeper.") + locked,
                           put("passes", lambda x: p.passes.setValue(int(round(x)))))
        for f in (self.f_pow, self.f_spd, self.f_pas):
            v.addWidget(f)
        from .theme import ToggleSwitch
        tg = QWidget()
        tl = FlowLayout(tg, 14, 4)
        self.sw_air = ToggleSwitch("Air\u00a0Assist")
        self.sw_air.setToolTip(_t("Air Assist for this layer: a stream of air at the cutting point that keeps smoke and "
                                  "flames away."))
        self.sw_air.clicked.connect(lambda _c=False: card.toggle(self.idx, 6))
        self.sw_out = ToggleSwitch(_t("Output to laser"))
        self.sw_out.setToolTip(_t("Output: this layer is sent to the laser."))
        self.sw_out.clicked.connect(lambda _c=False: card.toggle(self.idx, 4))
        self.sw_auto = ToggleSwitch(_t("Values from plate thickness"))
        self.sw_auto.setToolTip(p.auto_values.toolTip())
        self.sw_auto.clicked.connect(lambda c: card.edit(self.idx, lambda: p.auto_values.setChecked(bool(c))))
        for w in (self.sw_air, self.sw_out, self.sw_auto):
            tl.addWidget(w)
        v.addWidget(tg)
        # ---- Z / focus: plate thickness (manual or from the material library), Z offset, Z step per pass
        self.zsec = QWidget()
        zv = QVBoxLayout(self.zsec)
        zv.setContentsMargins(0, 2, 0, 0)
        zv.setSpacing(6)
        zh = QLabel(_t("Z / FOCUS"))
        zh.setObjectName("soft")
        zh.setToolTip(_t("How deep the laser focuses for this layer. Cutting: from the plate thickness after the Z "
                         "reference, a little deeper with every pass. Engraving: on the measured surface."))
        zv.addWidget(zh)
        self.f_zoff = Field(_t("Z offset"), BLUE, -5, 5, 20, 3, " mm",
                            _t("Z offset: positive = this layer focuses deeper into the material, negative = higher. "
                               "Comes on top of the automatic depth."),
                            lambda x: card.set_attr(self.idx, "z_offset", round(x, 3)))
        self.f_zst = Field(_t("Z step per pass"), BLUE, -3, 3, 20, 3, " mm",
                           _t("Every further pass goes this much deeper (positive) or higher (negative)."),
                           lambda x: card.set_attr(self.idx, "z_step", round(x, 3)))
        zv.addWidget(self.f_zoff)
        zv.addWidget(self.f_zst)
        self.z_info = QLabel("")
        self.z_info.setObjectName("soft")
        self.z_info.setWordWrap(True)
        self.z_info.setStyleSheet("font-size: 11px;")
        self.z_info.setToolTip(_t("Focus depth below the measured surface for every pass, as the job will run it."))
        zv.addWidget(self.z_info)
        v.addWidget(self.zsec)
        # ---- advanced
        self.adv_btn = QToolButton()
        self.adv_btn.setObjectName("advtoggle")
        self.adv_btn.setText(_t("ADVANCED"))
        self.adv_btn.setToolTip(_t("More values of this layer: interval, minimum power, run-out, kerf, overcut, bridges."))
        self.adv_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.adv_btn.setCursor(Qt.PointingHandCursor)
        self.adv_btn.setCheckable(True)
        self.adv_btn.toggled.connect(self._adv)
        v.addWidget(self.adv_btn)
        self.adv = QWidget()
        av = QVBoxLayout(self.adv)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(8)
        self.f_int = Field(_t("Line interval"), CYAN, 0.01, 1.0, 100, 3, " mm",
                           _t("Distance between the burnt lines when filling. Smaller is finer and slower."),
                           put("interval", lambda x: p.interval.setValue(x)))
        self.f_min = Field(_t("Minimum power"), CYAN, 0, 100, 10, 2, " %",
                           _t("Lowest power while the head slows down in corners (Power Min)."),
                           put("minpower", lambda x: p.minpower.setValue(x)), 1)
        self.f_ovs = Field(_t("Overscan (run-out)"), CYAN, 0, 20, 10, 2, " %",
                           _t("Run-out at the line ends when filling, so the head is at full speed inside the shape. "
                              "In percent of the speed."), put("overscan", lambda x: p.overscan.setValue(x)), 1)
        self.f_kerf = Field(_t("Kerf compensation"), CYAN, 0, 1, 100, 3, " mm",
                            _t("Width of the beam: outer outlines grow and holes shrink by half of this value."),
                            lambda x: card.set_attr(self.idx, "kerf", x))
        self.f_ovc = Field(_t("Overcut"), CYAN, 0, 5, 20, 2, " mm",
                           _t("The cut runs this far past its start on closed outlines, so the part falls out cleanly."),
                           lambda x: card.set_attr(self.idx, "overcut", x))
        for f in (self.f_int, self.f_min, self.f_ovs, self.f_kerf, self.f_ovc):
            av.addWidget(f)
        ag = QWidget()
        al = FlowLayout(ag, 14, 4)
        self.sw_bi = ToggleSwitch(_t("Bi-directional fill"))
        self.sw_bi.setToolTip(_t("Fill lines are burnt back and forth. Faster; one direction only is more exact."))
        self.sw_bi.clicked.connect(lambda c: card.edit(self.idx, lambda: p.bidir.setChecked(bool(c))))
        self.sw_tab = ToggleSwitch(_t("Bridges (tabs)"))
        self.sw_tab.setToolTip(_t("Small bridges keep cut parts in the sheet. Number and size: Cut Settings Editor."))
        self.sw_tab.clicked.connect(lambda c: card.set_attr(self.idx, "tabs", bool(c)))
        self.sw_cp = ToggleSwitch(_t("Constant power (M3)"))
        self.sw_cp.setToolTip(_t("Power stays the same in curves and corners instead of being reduced with the speed. Default: off (dynamic)."))
        self.sw_cp.clicked.connect(lambda c: card.set_attr(self.idx, "constant_power", bool(c)))
        for w in (self.sw_bi, self.sw_tab, self.sw_cp):
            al.addWidget(w)
        av.addWidget(ag)
        v.addWidget(self.adv)
        self.adv_btn.setChecked(card._adv_open)
        self._adv(card._adv_open)
        self.update_values()

    # -- Z / focus
    def _z_refresh(self):
        """Thickness, material and the focus depth of every pass, as the G-code generator computes it."""
        win = self.card.win
        try:
            from .glas_controls import has_z
            show = has_z(win)
        except Exception:  # noqa: BLE001
            show = True
        self.zsec.setVisible(show)
        if not show:
            return
        try:
            l = win.doc.layers[self.idx]
        except Exception:  # noqa: BLE001
            return
        self.f_zoff.set_value(l.z_offset)
        self.f_zst.set_value(l.z_step)
        self.z_info.setText(z_depth_text(win, l))

    def _adv(self, on: bool):
        self.card._adv_open = bool(on)
        self.adv_btn.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.adv.setVisible(bool(on))

    def update_values(self):
        c = self.card
        p = c.panel
        try:
            l = p.doc.layers[self.idx]
            e = p._effective(l)
        except Exception:  # noqa: BLE001 - layer vanished while the view is rebuilt
            return
        auto = l.action == "cut" and l.auto_values
        fill = l.action in ("engrave", "image", "offset_fill")
        line = l.action in ("cut", "score")
        for a, b in self.chips.items():
            b.setChecked(a == l.action)
        self.f_spd.set_max(c.speed_max() * 60.0 / self.k)
        for f, x in ((self.f_pow, e.max_power), (self.f_spd, e.speed / self.k), (self.f_pas, e.passes),
                     (self.f_int, l.interval), (self.f_min, l.min_power), (self.f_ovs, l.overscan),
                     (self.f_kerf, l.kerf), (self.f_ovc, l.overcut)):
            f.set_value(x)
        for f in (self.f_pow, self.f_spd, self.f_pas):
            f.set_enabled(not auto)
        for f in (self.f_int, self.f_ovs):
            f.set_enabled(fill)
        self.f_min.set_enabled(True)
        for f in (self.f_kerf, self.f_ovc):
            f.set_enabled(line)
        for sw, val, ena in ((self.sw_air, l.air, True), (self.sw_out, l.output, True),
                             (self.sw_auto, l.auto_values, True), (self.sw_bi, l.bidirectional, fill),
                             (self.sw_tab, l.tabs, line), (self.sw_cp, l.constant_power, True)):
            sw.blockSignals(True)
            sw.setChecked(bool(val))
            sw.blockSignals(False)
            sw.setEnabled(ena)
        self.sw_auto.setVisible(l.action == "cut")
        self._z_refresh()


def z_depth_text(win, l) -> str:
    """One line: focus depth of every pass of layer l below the measured surface (same rule as the G-code)."""
    from ..core.material import pass_depths
    n = max(1, int(l.passes))
    focus = None
    try:
        focus = win._focus()
    except Exception:  # noqa: BLE001
        focus = None
    th = float(getattr(win.doc, "thickness", 3.0) or 3.0)
    if focus is None:
        if abs(l.z_offset) < 1e-9 and abs(l.z_step) < 1e-9:
            return _t("Z automatic is off: the head stays at its height.")
        d = [l.z_offset + k * l.z_step for k in range(n)]
    else:
        base, _ = pass_depths(l, th, focus)
        d = [min(b + l.z_offset + k * l.z_step, focus.max_depth) for k, b in enumerate(base)]
    parts = "  ·  ".join(f"{k + 1}: {_num(x, 3)} mm" for k, x in enumerate(d[:6]))
    if n > 6:
        parts += "  …"
    kind = _t("cutting") if l.action == "cut" else _t("engraving, no allowance")
    return _t("Focus below the surface per pass (%s): %s") % (kind, parts)


def _draw_laser_head(p, c, k, ox=0.0, oy=0.0):
    """Laser module seen from the side: cooling body, nozzle cone, short beam. Shared by power and output."""
    from PySide6.QtCore import QRectF
    p.setPen(QPen(c, 1.3 * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF((ox + 4.5) * k, (oy + 0.8) * k, 9 * k, 4.2 * k))          # body
    for x in (6.8, 9.0, 11.2):                                                   # cooling fins
        p.drawLine(QPointF((ox + x) * k, (oy + 1.4) * k), QPointF((ox + x) * k, (oy + 4.4) * k))
    cone = QPainterPath()
    cone.moveTo((ox + 6) * k, (oy + 5.2) * k)
    cone.lineTo((ox + 12) * k, (oy + 5.2) * k)
    cone.lineTo((ox + 10) * k, (oy + 8.4) * k)
    cone.lineTo((ox + 8) * k, (oy + 8.4) * k)
    cone.closeSubpath()
    p.setBrush(c)
    p.drawPath(cone)
    p.setBrush(Qt.NoBrush)


def _beam_pixmap(color, size: int = 20):
    """Laser head firing onto the material with sparks: the symbol for power."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    k = size / 18.0
    c = QColor(color)
    _draw_laser_head(p, c, k)
    p.setPen(QPen(QColor(255, 255, 255), 1.6 * k, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(9 * k, 8.8 * k), QPointF(9 * k, 14 * k))                  # beam
    p.setPen(QPen(c, 1.2 * k, Qt.SolidLine, Qt.RoundCap))
    for dx, dy in ((-4, -2.2), (-2.6, -3.4), (2.6, -3.4), (4, -2.2)):            # sparks at the hit point
        p.drawLine(QPointF((9 + dx * 0.35) * k, (14 + dy * 0.35) * k), QPointF((9 + dx) * k, (14 + dy) * k))
    p.setPen(QPen(c, 1.6 * k, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(2 * k, 15.6 * k), QPointF(16 * k, 15.6 * k))              # material
    p.end()
    return pm


def _speed_pixmap(color, size: int = 20):
    """Little speedometer: the symbol for speed."""
    from PySide6.QtCore import QRectF
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    k = size / 16.0
    c = QColor(color)
    p.setPen(QPen(c, 1.6 * k))
    p.drawArc(QRectF(1.5 * k, 2.5 * k, 13 * k, 13 * k), 0, 180 * 16)
    p.drawLine(int(8 * k), int(9 * k), int(12 * k), int(5 * k))
    p.drawLine(int(2 * k), int(9 * k), int(3.5 * k), int(9 * k))
    p.drawLine(int(12.5 * k), int(9 * k), int(14 * k), int(9 * k))
    p.end()
    return pm


class MiniControls(QWidget):
    """The real controls of a layer in miniature, always visible in its row: power and speed sliders, passes,
    Air Assist and Output. They write through the same panel fields as the unfolded settings."""

    def __init__(self, card: "LayersCard", l):
        super().__init__()
        self.card, self.idx = card, l.index
        p = card.panel
        from ..core.units import norm_unit, speed_factor
        self._k = speed_factor(norm_unit(getattr(getattr(card.win, "device", None), "speed_units", "mm/min")))
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(3)
        from ..core.units import speed_decimals
        from .number_field import NumberField, SliderNumber
        from .texts import bind
        top, dec = card.speed_max() * 60.0 / self._k, speed_decimals(card.speed_unit())
        fine = 10 ** dec                               # the slider counts in whole numbers
        self.pw, self.sp = GlowSlider(CYAN), GlowSlider(AMBER, 2)
        self.pw.setRange(0, 1000)
        self.sp.setRange(round(30.0 / self._k * fine), round(top * fine))
        self.sp.setSingleStep(10)
        self.vp = NumberField(0, 100, 1, " %", buttons=False)
        self.vs = NumberField(round(30.0 / self._k, dec), top, dec, step=10 if self._k == 1 else 1, buttons=False)
        self.power = SliderNumber(self.pw, self.vp, 10, lambda x: self._apply(lambda: p.power.setValue(x)))
        self.speed = SliderNumber(self.sp, self.vs, fine, lambda x: self._apply(lambda: p.speed.setValue(x * self._k)))
        for sl, tip in ((self.pw, "layers.power_tip"), (self.sp, "layers.speed_tip")):
            sl.setFixedHeight(18)
            bind(sl, tip, "toolTip")
        self.lp = QLabel()
        self.ls = QLabel()
        self.lp.setPixmap(_beam_pixmap(CYAN))
        self.ls.setPixmap(_speed_pixmap(AMBER))
        bind(self.lp, "layers.power_tip", "toolTip")
        bind(self.ls, "layers.speed_tip", "toolTip")
        for v, which in ((self.vp, "power"), (self.vs, "speed")):
            v.setObjectName("mininumber")
            v.setFont(_mono(12))
            v.setFixedWidth(52 if which == "power" else 50)
            v.setAccessibleName(_t("Power" if which == "power" else "Speed"))
            bind(v, f"layers.{which}_tip", "toolTip")
        self.pw.setMinimumWidth(34)
        self.sp.setMinimumWidth(34)
        h.addWidget(self.lp)
        h.addWidget(self.pw, 1)
        h.addWidget(self.vp)
        h.addSpacing(2)
        h.addWidget(self.ls)
        h.addWidget(self.sp, 1)
        self.unit = QLabel("")                         # the unit of the speed, small under the number
        self.unit.setObjectName("soft")
        self.unit.setStyleSheet("font-size: 9px;")
        self.unit.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.unit.setAttribute(Qt.WA_TransparentForMouseEvents)
        vcol = QVBoxLayout()
        vcol.setContentsMargins(0, 0, 0, 0)
        vcol.setSpacing(0)
        vcol.addStretch(1)
        vcol.addWidget(self.vs)
        vcol.addWidget(self.unit)
        vcol.addStretch(1)
        h.addLayout(vcol)
        self.passes = _NoWheelSpin(self)               # lives in the unfolded settings; not part of the one-line row
        self.passes.setRange(1, 99)
        self.passes.setValue(int(getattr(l, "passes", 1)))
        self.passes.valueChanged.connect(lambda v: card.edit(self.idx, lambda: p.passes.setValue(int(v))))
        self.passes.hide()
        self.air = IconToggle("air", _t("Air Assist for this layer."))
        self.air.setChecked(bool(getattr(l, "air", True)))
        self.air.clicked.connect(lambda: card.toggle(self.idx, 6))
        self.out = IconToggle("out", _t("Output: this layer is sent to the laser."))
        self.out.setChecked(bool(l.output))
        self.out.clicked.connect(lambda: card.toggle(self.idx, 4))
        h.addWidget(self.air)
        h.addWidget(self.out)

    def _apply(self, put):
        self.card.edit(self.idx, put)

    def set_values(self, pw: float, sp: float, live: bool):
        from .texts import bind
        try:
            l = next(x for x in self.card.panel.doc.used_layers() if x.index == self.idx)
        except StopIteration:
            return
        if l.action == "cut" and l.auto_values:         # the table of the plate decides, as in the unfolded settings
            live = False
        for w in (self.pw, self.sp, self.vp, self.vs):
            w.setEnabled(live)
        for w, which in ((self.vp, "power"), (self.vs, "speed"), (self.pw, "power"), (self.sp, "speed")):
            key = "layers.auto_tip" if l.action == "cut" and l.auto_values else f"layers.{which}_tip"
            if w.property("tip_key") != key:
                w.setProperty("tip_key", key)
                bind(w, key, "toolTip")
        e, u = self.card.panel._effective(l), self.card.speed_unit()        # another unit builds the rows anew
        self.speed.set_max(self.card.speed_max() * 60.0 / self._k)
        self.power.set_value(e.max_power)
        self.speed.set_value(e.speed / self._k)
        if self.unit.text() != u:
            self.unit.setText(u)
            self.vs.setAccessibleName(f"{_t('Speed')} ({u})")
        for w, val in ((self.air, bool(getattr(l, "air", True))), (self.out, bool(l.output))):
            if w.isChecked() != val:
                w.blockSignals(True)
                w.setChecked(val)
                w.blockSignals(False)
        if not self.passes.hasFocus() and self.passes.value() != int(getattr(l, "passes", 1)):
            self.passes.blockSignals(True)
            self.passes.setValue(int(getattr(l, "passes", 1)))
            self.passes.blockSignals(False)


class _NoWheelSpin(QSpinBox):
    def wheelEvent(self, e):
        e.ignore()


def _goggles_pixmap(size: int = 64):
    """Eye protection symbol for the fire question: safety goggles."""
    from PySide6.QtCore import QRectF
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    k = size / 64.0
    p.setPen(QPen(QColor(79, 209, 255), 3 * k))
    p.setBrush(QColor(79, 209, 255, 60))
    p.drawRoundedRect(QRectF(6 * k, 22 * k, 23 * k, 20 * k), 8 * k, 8 * k)
    p.drawRoundedRect(QRectF(35 * k, 22 * k, 23 * k, 20 * k), 8 * k, 8 * k)
    p.drawLine(int(29 * k), int(30 * k), int(35 * k), int(30 * k))
    p.drawLine(int(6 * k), int(30 * k), int(1 * k), int(27 * k))
    p.drawLine(int(58 * k), int(30 * k), int(63 * k), int(27 * k))
    p.end()
    return pm


class LayerRow(QFrame):
    """One layer: colour stripe, mode symbol, name, real mini controls (power, speed, passes, air, output), eye.
    A click only selects the layer; the arrow at the right unfolds its settings."""
    HEAD_H = 46

    def __init__(self, card: "LayersCard", l, name: str, info: str, selected: bool, opened: bool, animate: bool):
        super().__init__()
        self.card, self.idx = card, l.index
        self.layer_color = accent(l.color)          # frames and marks
        self.true_color = QColor(l.color)           # the colour sample
        self._hover = False
        self.tool = bool(l.is_tool)
        self.setObjectName("lrow")
        self.setProperty("sel", selected)
        self.setToolTip(_t("Click selects the layer and its drawings. The arrow at the right unfolds the settings. "
                           "Double click opens the Cut Settings Editor. Shift+click selects all shapes of the layer. "
                           "Right click: more actions."))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QWidget()
        head.setFixedHeight(self.HEAD_H if not self.tool else 46)
        head.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        h = QHBoxLayout(head)
        h.setContentsMargins(17, 2, 4, 2)
        h.setSpacing(5)
        self.pat = None
        self.nm = QLabel(name)
        self.nm.setStyleSheet("font-weight: 600;")
        self.inf = QLabel(info)
        self.inf.setFont(_mono(12))
        self.inf.setObjectName("soft")
        for w in (self.nm, self.inf):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.mode = None
        self.mini = None
        if self.tool:
            self.pat = PatternIcon(getattr(l, "action", "engrave"), l.color)
            h.addWidget(self.pat)
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(self.nm)
            col.addWidget(self.inf)
            h.addLayout(col, 1)
        else:
            from PySide6.QtWidgets import QMenu
            from ..core.material import ACTIONS
            self.inf.hide()
            self.mode_name = QLabel("")
            self.mode_name.setObjectName("soft")
            self.mode_name.setStyleSheet("font-size: 10px;")
            self.mode_name.setAttribute(Qt.WA_TransparentForMouseEvents)
            namecol = QVBoxLayout()
            namecol.setContentsMargins(0, 0, 0, 0)
            namecol.setSpacing(0)
            namecol.addStretch(1)
            namecol.addWidget(self.nm)
            namecol.addWidget(self.mode_name)
            namecol.addStretch(1)
            h.addLayout(namecol)
            # the mode: one symbol button, the list opens on a click (cut / engrave / fill / offset fill / image)
            self.mode = QToolButton()
            self.mode.setObjectName("rowmode")
            self.mode.setCursor(Qt.PointingHandCursor)
            self.mode.setIconSize(QSize(24, 18))
            self.mode.setAccessibleName(_t("Mode"))
            self.mode.setPopupMode(QToolButton.InstantPopup)
            self.mode.setStyleSheet(
                "QToolButton#rowmode { background: rgba(14, 26, 44, 200); border: 1px solid rgba(150, 180, 215, 80);"
                " border-radius: 6px; padding: 2px 4px; }"
                "QToolButton#rowmode:hover { border-color: #4fd1ff; }"
                "QToolButton#rowmode::menu-indicator { image: none; width: 0px; }")
            menu = QMenu(self.mode)
            self._mode_actions = {}
            for a in ACTIONS:
                act = menu.addAction(pattern_icon(a, l.color, 26, 20), _t(_MODE_TEXT[a]))
                act.triggered.connect(lambda _c=False, aa=a: card.set_action(self.idx, aa))
                self._mode_actions[a] = act
            self.mode.setMenu(menu)
            self._set_mode_button(getattr(l, "action", "engrave"), l.color)
            h.addWidget(self.mode)
            self.mini = MiniControls(card, l)
            h.addWidget(self.mini, 1)
        self.t_eye = IconToggle("eye", _t("Visibility: show or hide this layer on the canvas."))
        self.t_eye.setChecked(bool(l.show))
        self.t_eye.clicked.connect(lambda: card.toggle(self.idx, 5))
        h.addWidget(self.t_eye)
        self.b_open = QToolButton()
        self.b_open.setObjectName("advtoggle")
        self.b_open.setCursor(Qt.PointingHandCursor)
        self.b_open.setToolTip(_t("Unfold or fold the settings of this layer."))
        self.b_open.setArrowType(Qt.DownArrow if opened else Qt.RightArrow)
        self.b_open.clicked.connect(lambda: card.toggle_open(self.idx))
        h.addWidget(self.b_open)
        self.b_open.setHidden(self.tool)    # only now that it has a parent: before, it flashed up as a window of its own
        outer.addWidget(head)
        self.body = None
        if opened and not self.tool:
            self.body = RowBody(card, l)
            outer.addWidget(self.body)
            if animate and not _reduce():
                self._open_anim()
        self.veil = QWidget(self)
        self.veil.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.veil.setAttribute(Qt.WA_StyledBackground)
        self.veil.setStyleSheet("background: rgba(6, 10, 18, 125);")
        self.veil.hide()

    def _set_mode_button(self, action: str, color):
        self._mode_now = action
        if getattr(self, "mode_name", None) is not None:
            from .texts import bind
            bind(self.mode_name, "layers.mode_short." + (action if action in _MODE_SHORT else "cut"))
        self.mode.setIcon(pattern_icon(action, color, 26, 20))
        from .texts import t
        self.mode.setToolTip(t("layer.mode.direct") + "  [" + _t(_MODE_TEXT.get(action, action)) + "]")

    def _open_anim(self):
        """The one short unfold effect (150 ms); no timer is left running afterwards."""
        from PySide6.QtCore import QPropertyAnimation, QEasingCurve
        b = self.body
        b.adjustSize()
        full = max(1, b.sizeHint().height())
        b.setMaximumHeight(0)
        a = QPropertyAnimation(b, b"maximumHeight", self)
        a.setDuration(150)
        a.setStartValue(0)
        a.setEndValue(full)
        a.setEasingCurve(QEasingCurve.OutCubic)
        a.finished.connect(lambda: b.setMaximumHeight(16777215))
        a.start(QPropertyAnimation.DeleteWhenStopped)

    def set_dim(self, on: bool):
        self.veil.setGeometry(self.rect())
        self.veil.setVisible(on and not _reduce())
        if on:
            self.veil.raise_()

    def refresh_values(self, name: str, info: str, pw: float, sp: float, live: bool):
        if self.nm.text() != name:
            self.nm.setText(name)
        if self.inf.text() != info:
            self.inf.setText(info)
        if self.mini is not None:
            self.mini.set_values(pw, sp, live)
        if self.mode is not None:
            try:
                lay = self.card.panel.doc.layer(self.idx)
                if getattr(self, "_mode_now", None) != lay.action:
                    self._set_mode_button(lay.action, lay.color)
            except Exception:  # noqa: BLE001
                pass
        if self.body is not None:
            self.body.update_values()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.veil.setGeometry(self.rect())

    def enterEvent(self, e):
        self.card.hover(self.idx)
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.card.hover(None)
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        ""
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.75, 1.75, -0.75, -1.75)
        c = self.layer_color
        sel = bool(self.property("sel"))
        left, right = (0.15, 0.055) if sel else ((0.11, 0.04) if self._hover else (0.065, 0.01))

        def mixed(base: str, k: float) -> QColor:
            b = QColor(base)
            return QColor(round(b.red() + (c.red() - b.red()) * k), round(b.green() + (c.green() - b.green()) * k),
                          round(b.blue() + (c.blue() - b.blue()) * k))
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        g.setColorAt(0, mixed("#101d32", left))
        g.setColorAt(1, mixed("#0e1b30", right))
        p.setPen(QPen(c, 1.5) if sel else Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawRoundedRect(r, 7, 7)
        s = QRectF(6.5, 1.75 + (self.HEAD_H - 3.5 - 30) / 2.0, 5, 30)        # the sample: always the true colour
        p.setPen(QPen(c, 1))
        p.setBrush(self.true_color)
        p.drawRoundedRect(s, 2.5, 2.5)
        if not sel and self.idx in (getattr(self.card.win, "_sel_layers", None) or ()):
            # another row has the frame, but shapes of this layer are selected on the canvas: a small bright mark
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#e6f0fc"))
            p.drawRoundedRect(QRectF(1.5, 1.75 + (self.HEAD_H - 3.5 - 18) / 2.0, 3, 18), 1.5, 1.5)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < self.HEAD_H:
            self.card.click_row(self.idx, bool(e.modifiers() & Qt.ShiftModifier), self.tool)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < self.HEAD_H:
            self.card.select(self.idx, False)
            self.card.panel.edit_current()

    def contextMenuEvent(self, e):
        self.card.select(self.idx, False)
        m = QMenu(self)
        for text, fn in self.card.panel.row_actions(self.idx):
            m.addAction(text, fn)
        m.exec(e.globalPos())


class LayersCard(_CardBody):
    """Layers as rows. One click opens the settings of that layer right below its row (only one at a time); everything
    is the same for every layer. Select, order, delete, copy/paste, visibility, output and Air Assist go to the
    LayersPanel."""

    def __init__(self, win, panel, holder):
        super().__init__(win, panel)
        _register_texts()
        self._open = None            # layer index whose settings are open
        self._adv_open = False
        self._shown = True          # False: a field was changed, it must show the layer again
        self._animate = None
        self.rows: dict = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(2, 2, 2, 2)
        v.setSpacing(6)
        from .plate_row import PlateRow
        self.plate = PlateRow(win)
        self.plate.changed.connect(self._plate_changed)
        v.addWidget(self.plate)
        self.rows_host = QWidget()
        self.rows_lay = QVBoxLayout(self.rows_host)
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows_lay.setSpacing(2)
        v.addWidget(self.rows_host)
        # tool row: the same functions as the old buttons
        tb = QHBoxLayout()
        tb.setSpacing(4)
        from .theme import set_icon
        self.tools = []
        for name, fn, k in (("arrow-up", panel.move_current, -1), ("arrow-down", panel.move_current, 1),
                            ("copy", panel.copy_values, None), ("paste", panel.paste_values, None),
                            ("trash", panel.delete_current, None)):
            b = QToolButton()
            b.setObjectName("tbtn")
            set_icon(b, name)
            b.setIconSize(QSize(16, 16))
            b.setFixedSize(30, 28)
            b.clicked.connect((lambda _=False, f=fn, k=k: f(k) if k is not None else f()))
            tb.addWidget(b)
            self.tools.append(b)
        for b, src in zip(self.tools, panel.layer_buttons[:2] + panel.layer_buttons[3:5] + panel.layer_buttons[2:3]):
            b.setToolTip(src.toolTip())
        tb.addStretch(1)
        self.menu_btn = QToolButton()
        self.menu_btn.setObjectName("tbtn")
        self.menu_btn.setText(_t("All layers"))
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu_btn.setStyleSheet("QToolButton { padding-right: 18px; } "      # arrow beside the text, not on it
                                    "QToolButton::menu-indicator { subcontrol-position: right center; right: 5px; }")
        self.menu_btn.setToolTip(_t("Actions for all layers (enable, show, Air Assist, sort cuts last)."))
        self.menu = QMenu(self.menu_btn)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.menu_btn.setMenu(self.menu)
        tb.addWidget(self.menu_btn)
        v.addLayout(tb)
        self.more = MoreSection(_t("More settings"),
                                _t("Layer table with all columns, colour, mode, Power Min, interval and Cut Settings."),
                                holder)
        v.addWidget(self.more)
        self._sig = None
        self._pending = False
        self.link(panel.changed, self.schedule)
        self.link(panel.table.itemSelectionChanged, self.schedule)
        self.rebuild()
        self.start(250)

    def speed_unit(self) -> str:
        """Control Units of the device (Device Settings): the unit of every speed shown here."""
        from ..core.units import norm_unit
        return norm_unit(getattr(getattr(self.win, "device", None), "speed_units", "mm/min"))

    def speed_max(self) -> float:
        """Top of every speed scale in mm/s: the top speed of the device ($110/$111 of the profile), the same for all
        modes."""
        try:
            return float(self.win.device.max_feed_mm_s())
        except Exception:  # noqa: BLE001 - no device profile yet
            return 100.0

    def _fill_menu(self):
        self.menu.clear()
        for text, fn in self.panel.header_actions():
            self.menu.addAction(text, fn)

    # -- panel access
    def _follow_selection(self, layers):
        """The open row is always the selected layer (the old fields hold its values)."""
        if self._open is None:
            return
        if not any(l.index == self._open for l in layers):
            self._open = None
            return
        cur = self.panel.current_index()
        if cur is not None and cur != self._open and any(l.index == cur and not l.is_tool for l in layers):
            self._open = cur

    def _signatures(self):
        p = self.panel
        from . import i18n_de
        layers = p.doc.used_layers()
        self._follow_selection(layers)
        struct = [i18n_de.LANGUAGE, p.current_index(), _reduce(), self._open, self._adv_open]
        vals = []
        for l in layers:
            try:
                e = p._effective(l)
                sp, pw, pa = round(e.speed, 2), round(e.max_power, 2), e.passes
            except Exception:  # noqa: BLE001
                sp = pw = pa = 0
            struct.append((l.index, l.name, l.color, l.output, l.show, l.air, l.action, l.is_tool, bool(l.sublayers),
                           l.auto_values))
            vals.append((sp, pw, pa, repr(l)))        # every value: after an undo no field may show another one than burns
        vals.append(self.panel.doc.thickness)
        struct.append(self.speed_unit())              # another Control Unit: rebuild the rows
        return tuple(struct), tuple(vals)

    def schedule(self, *_):
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self, self._run)

    def _plate_changed(self):
        self._shown = False                  # the focus depth of the open layer follows the thickness
        self.schedule()

    def _run(self):
        self._pending = False
        self.sync()

    def sync(self):
        """Rebuild when the structure changed; otherwise only refresh the numbers in place (so a slider that is
        being dragged is never torn down)."""
        self.plate.sync()
        if hasattr(self.panel, "sync_speed_unit"):
            self.panel.sync_speed_unit()
        if hasattr(self.panel, "set_speed_limit"):
            self.panel.set_speed_limit(self.speed_max() * 60.0)
        struct, vals = self._signatures()
        if self._sig is None or struct != self._sig[0]:
            self.rebuild()
        elif vals != self._sig[1] or not self._shown:
            self._sig, self._shown = (struct, vals), True
            self._update_values()

    def select(self, idx: int, shift: bool):
        self.panel.select_index(idx)
        cv = getattr(self.win, "canvas", None)
        if cv is not None and hasattr(cv, "fx_play"):
            cv.fx_play(idx)                      # picking a layer plays its mode effect once (when effects are on)
        if shift:
            self.panel.selectShapesRequested.emit(idx)

    def click_row(self, idx: int, shift: bool, tool: bool):
        """A click only selects (so the drawings of the layer can be found); unfolding is the arrow's job."""
        self.select(idx, shift)
        if tool and self._open is not None:
            self._open = None
            self.schedule()

    def toggle_open(self, idx: int):
        self._open = None if self._open == idx else idx
        self._animate = idx if self._open is not None else None
        self.select(idx, False)
        self.rebuild()

    def hover(self, idx):
        """Rows next to the one under the mouse dim to about 55 %."""
        for i, r in self.rows.items():
            try:
                r.set_dim(idx is not None and i != idx)
            except RuntimeError:
                pass

    def _has(self, idx: int) -> bool:
        """doc.layer() would make a layer that is gone anew."""
        return any(x.index == idx for x in self.panel.doc.used_layers())

    def edit(self, idx: int, fn):
        """Run fn (it sets one of the old panel fields) with the layer idx selected."""
        if not self._has(idx) or self.panel.current_index() != idx and not self.panel.select_index(idx):
            self.schedule()                             # the layer went while its number was being typed
            return
        fn()
        self._shown = False
        self.schedule()                                 # the fields show what the layer has taken, also when that is the old value

    def set_attr(self, idx: int, attr: str, val):
        """Layer value that has no field in the quick panel (kerf, overcut, bridges ...): same undo step and
        notification as the quick fields."""
        p = self.panel
        if not self._has(idx):
            self.schedule()
            return
        l = p.doc.layer(idx)
        if getattr(l, attr) == val:
            return
        if p.before_change:
            p.before_change(f"Ebene C{idx:02d}", f"layer{idx}")
        setattr(l, attr, val)
        if p.remember:
            p.remember(l)
        p.changed.emit()

    def set_action(self, idx: int, action: str):
        """Mode chip in the open row: same as the Mode box of the old panel (sets what the layer does). The canvas
        plays the effect of the new mode once."""
        if not self._has(idx):
            self.schedule()
            return
        self.select(idx, False)
        before = self.panel.doc.layer(idx).action
        pm = self.panel.mode
        pm.setCurrentIndex(max(0, pm.findData(action)))
        if self.panel.doc.layer(idx).action != before:
            cv = getattr(self.win, "canvas", None)
            if cv is not None and hasattr(cv, "fx_play"):
                cv.fx_play(idx)
        self.schedule()

    def toggle(self, idx: int, col: int):
        """Same as a click in the table cell: undo step, flip, refresh, signal."""
        t = self.panel.table
        for r in range(t.rowCount()):
            it = t.item(r, 0)
            if it is not None and it.data(Qt.UserRole) == idx:
                self.panel._cell_clicked(r, col)
                break
        self.schedule()

    def _row_texts(self, l):
        p = self.panel
        e = p._effective(l)
        name = f"{l.label}  {l.name}" if l.name else f"{l.label}"
        live = bool(l.output) and not l.is_tool
        from ..core.units import speed_decimals, speed_factor
        u = self.speed_unit()
        info = _t("No output") if (l.is_tool or not l.output) else \
            f"{_num(e.max_power)} % · {_num(e.speed / speed_factor(u), speed_decimals(u))} {u}"
        return name, info, e.max_power / 100.0, min(1.0, (e.speed / 60.0) / max(1.0, self.speed_max())), live

    def _update_values(self):
        for l in self.panel.doc.used_layers():
            row = self.rows.get(l.index)
            if row is not None:
                try:
                    row.refresh_values(*self._row_texts(l))
                except RuntimeError:
                    pass

    def rebuild(self):
        from .number_field import commit_typing
        commit_typing(self)                             # the rows go: a number that is being typed counts first
        p = self.panel
        self._sig = self._signatures()
        self.rows.clear()
        while self.rows_lay.count():
            it = self.rows_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        layers = p.doc.used_layers()
        sel = p.current_index()
        if not layers:
            from .texts import bind
            e = bind(QLabel(), "layers.empty")
            e.setObjectName("empty")
            e.setWordWrap(True)
            self.rows_lay.addWidget(e)
            fn = getattr(self.win, "import_dialog", None)
            if fn is not None:
                b = bind(QPushButton(), "layers.empty_import")
                b.setObjectName("empty_import")
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False: fn())
                self.rows_lay.addWidget(b, 0, Qt.AlignLeft)
        for l in layers:
            name, info, pw, sp, live = self._row_texts(l)
            row = LayerRow(self, l, name, info, l.index == sel, l.index == self._open, l.index == self._animate)
            (row.mini.set_values(pw, sp, live) if row.mini is not None else None)
            self.rows[l.index] = row
            self.rows_lay.addWidget(row)
        self._animate = None
        self.rows_lay.addStretch(1)
        _retag(self)


# ------------------------------------------------------------------ card 2: Laserparameter
class LaserCard(_CardBody):
    """Material selection and library access. The settings of a
    layer (power, speed, passes, Air Assist ...) are in the opened layer row of the Ebenen card; the old Laser panel
    folds below."""

    def __init__(self, win, panel, holder):
        super().__init__(win, panel)
        _register_texts()
        self.mat = panel.material
        v = QVBoxLayout(self)
        v.setContentsMargins(2, 2, 2, 2)
        v.setSpacing(8)
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        mlab = QLabel(_t("Material"))
        mlab.setObjectName("soft")
        self.material = QComboBox()
        self.material.setMinimumWidth(96)
        mtip = _t("Material of the plate. The list comes from the Material Library; \"Default\" is a plain plate "
                  "without a name.")
        for w in (mlab, self.material):
            w.setToolTip(mtip)
        rules = QPushButton(_t("Material values"))
        rules.setObjectName("ghost")
        rules.setToolTip(_t("Cutting table per plate thickness and start values for engraving."))
        rules.clicked.connect(self.mat.rulesRequested.emit)
        g.addWidget(mlab, 1, 0)
        g.addWidget(self.material, 1, 1)
        g.addWidget(rules, 2, 0, 1, 2)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        self.more = MoreSection(_t("More settings"),
                                _t("Everything of the Laser panel: Start, Frame, G-code, Start From, Job Origin, "
                                   "connection, Job Options and Material."), holder)
        v.addWidget(self.more)
        self._mat_sig = None
        self._fill_materials()
        self.material.activated.connect(self._material_picked)
        self.start(250)

    def _doc(self):
        return self.win.doc

    # -- material
    def _materials(self) -> list:
        lib = getattr(self.win, "matlib", None)
        names = list(lib.materials()) if lib is not None else []
        cur = getattr(self._doc(), "material", "")
        if cur and cur != "Standard" and cur not in names:
            names.append(cur)
        return names

    def _fill_materials(self):
        from . import i18n_de
        names = self._materials()
        cur = getattr(self._doc(), "material", "")
        sig = (tuple(names), cur, i18n_de.LANGUAGE)
        if sig == self._mat_sig:
            return
        self._mat_sig = sig
        self.material.blockSignals(True)
        self.material.clear()
        self.material.addItem(_t("Not chosen"), "")
        self.material.addItem(_t("Default"), "Standard")
        for n in names:
            if n != "Standard":
                self.material.addItem(n, n)
        self.material.setCurrentIndex(max(0, self.material.findData(cur)))
        self.material.blockSignals(False)
        _retag(self)

    def _material_picked(self, _i: int):
        self._doc().material = str(self.material.currentData() or "")

    def sync(self):
        self._fill_materials()

# ------------------------------------------------------------------ card 3: Gerätesteuerung
class DeviceCard(_CardBody):
    """Jog cross, step chips, X/Y/Z display, Frame / Reference / Measure Z; the old Move panel folds below."""
    z_above = False                 # the dock shows "Z-Referenz" in its top row: never a second one here
    STEPS = (0.1, 1.0, 10.0, 50.0)
    VAL_CSS = "font-size: 20px; font-weight: 600;"

    def __init__(self, win, panel, holder):
        super().__init__(win, panel)
        _register_texts()
        self.laser = win.laser
        self.mat = win.laser.material
        v = QVBoxLayout(self)
        v.setContentsMargins(2, 2, 2, 2)
        v.setSpacing(4)                                  # compact: laptop 1366x768 (dock about 230 px high)
        from .head_pad import HomeHint
        self.hint = HomeHint(win, panel.homeRequested.emit, window=False)
        # what must stay in view when the card is folded: the hint, and "off" while the laser point is on
        self.strip = QWidget()
        self.strip.setStyleSheet(sheet())
        self.folded = lambda: False
        sl = QVBoxLayout(self.strip)
        sl.setContentsMargins(6, 0, 6, 0)
        sl.setSpacing(4)
        sl.addWidget(self.hint)
        self.b_off = QPushButton()
        self.b_off.setFixedHeight(30)
        self.b_off.setStyleSheet("QPushButton { color: #ffb0a0; border: 1px solid #ff6a50; font-weight: 600; }")
        from .number_field import at_once
        at_once(self.b_off).pressed.connect(self._dot_off)           # only off, when it goes down
        self.b_off.hide()
        sl.addWidget(self.b_off)
        v.addWidget(self.strip)
        top = QHBoxLayout()
        top.setSpacing(8)
        pad = QGridLayout()
        pad.setSpacing(3)
        self.pad_btns = []
        spec = {(0, 1): ("up", 0, 1, _t("Move the head up by one step")),
                (1, 0): ("left", -1, 0, _t("Move the head left by one step")),
                (1, 2): ("right", 1, 0, _t("Move the head right by one step")),
                (2, 1): ("down", 0, -1, _t("Move the head down by one step"))}
        for (r, c), (kind, dx, dy, tip) in spec.items():
            b = PadButton(kind, tip)
            b.pressed.connect(lambda dx=dx, dy=dy: panel._press(dx, dy, 0))
            b.released.connect(panel._release)
            b.clicked.connect(lambda _=False, dx=dx, dy=dy: panel._click(dx, dy, 0))
            pad.addWidget(b, r, c)
            self.pad_btns.append(b)
        home = PadButton("home", _t("Homing: the head drives to the end switches and learns where zero is."))
        unless_stopped(home, panel.homeRequested.emit)          # as the old Home key
        pad.addWidget(home, 1, 1)
        self.pad_btns.append(home)
        top.addLayout(pad)
        xyz = QVBoxLayout()
        xyz.setSpacing(3)
        self.val = {}
        for ax in "XYZ":
            f = QFrame()
            f.setObjectName("xyzrow")
            f.setFixedHeight(26)
            hl = QHBoxLayout(f)
            hl.setContentsMargins(8, 0, 8, 0)
            a = QLabel(ax)
            a.setObjectName("soft")
            a.setFont(_mono(12))
            val = QLabel("–")
            val.setStyleSheet(self.VAL_CSS)
            hl.addWidget(a)
            hl.addStretch(1)
            hl.addWidget(val)
            self.val[ax] = val
            xyz.addWidget(f)
        zr = QVBoxLayout()                               # Z up / down: narrow column right of the numbers
        zr.setSpacing(3)
        self.zbtns = []
        for kind, dz, tip in (("zup", 1, _t("Raise the head (Z) by one step")),
                              ("zdown", -1, _t("Lower the head (Z) by one step"))):
            b = PadButton(kind, tip)

            b.clicked.connect(lambda _=False, dz=dz: panel._click_z_shown(dz))
            zr.addWidget(b)
            self.zbtns.append(b)

        from .hint import show_hint
        from .texts import t as tt
        cap = _num(panel.Z_SHOWN_MAX)
        for b in self.zbtns:
            b.setToolTip(b.toolTip() + "\n" + tt("pad.z_cap.tip", max=cap))
        self.link(panel.zStepTooLarge, lambda: show_hint(self.zbtns[-1], tt("pad.z_too_far", max=cap)))
        zr.addStretch(1)
        # step chips = the old Distance field, under the numbers
        host = QWidget()
        fl = FlowLayout(host, 4, 4)
        self.steps = {}
        for s in self.STEPS:
            b = QPushButton(_num(s))
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setToolTip(_t("Step size in mm for every click on the arrows."))
            b.clicked.connect(lambda _=False, s=s: panel.dist.setValue(s))
            self.steps[s] = b
            fl.addWidget(b)
        xyz.addWidget(host)
        xyz.addStretch(1)
        top.addLayout(xyz, 1)
        top.addLayout(zr)
        v.addLayout(top)
        # Frame / Reference / Measure Z
        row = QHBoxLayout()
        row.setSpacing(6)
        row.setContentsMargins(0, 0, 0, 0)
        self.b_frame = QPushButton("Frame")
        self.b_frame.setToolTip(_t("Frame the job: the head traces the outline of the job without burning "
                                   "(Shift+click: with laser)."))
        unless_stopped(self.b_frame, lambda: self.laser.btn_frame.click())
        self.b_ref = QPushButton(_t("Reference"))
        self.b_ref.setToolTip(_t("Reference run (Homing): the head drives to the end switches and learns where zero is."))
        unless_stopped(self.b_ref, lambda: self.laser.btn_home.click())
        self.b_ref.hide()
        self.b_z = QPushButton(_t("Z reference"))
        self.b_z.setToolTip(_t("Z reference: AxolBeam asks you to move the head over the spot to measure, then the "
                               "Z probe touches the material surface there, so the focus height is known."))
        unless_stopped(self.b_z, lambda: self.measure_z())
        from .texts import bind as _bind
        self.b_goto = QPushButton()
        _bind(self.b_goto, "move.goto")
        _bind(self.b_goto, "move.goto.tip", "toolTip")
        self.b_goto.clicked.connect(lambda _=False: self.ask_goto())    # clicked sends a bool, not a target
        for b in (self.b_frame, self.b_goto, self.b_z):
            b.setObjectName("ghost")
            row.addWidget(b, 1)
        self.dot = QLabel("●")
        self.zinfo = QLabel("")
        self.zinfo.setObjectName("soft")
        self.zinfo.setStyleSheet("font-size: 11px;")
        self.zinfo.setWordWrap(True)
        zi = QHBoxLayout()
        zi.setSpacing(6)
        zi.setContentsMargins(0, 0, 0, 0)
        # Laser point: the laser shines weakly as long as the button is held, to see where it is aiming. Own safety
        # question once per program start; the real fire logic (device switch, power limit, real-device question) is
        # the one of the Move panel.
        self.b_dot = QPushButton(_t("Fire 5 s"))
        self.b_dot.setObjectName("ghost")
        self.b_dot.setFixedHeight(24)
        self.b_dot.setStyleSheet("padding: 0 10px; font-size: 11px;")
        from .tips import tip as _tip
        _tip(self.b_dot,
             "If the device supports this feature, confirm once to enable it. The next click turns the laser "
             "on at the selected power for 5 seconds. Click again to stop early. Wear safety goggles and "
             "place a workpiece under the head.",
             "Wenn das Gerät die Funktion unterstützt, gib sie einmal frei. Der nächste Klick schaltet den "
             "Laser für 5 Sekunden mit der eingestellten Leistung ein. Erneut klicken zum Ausschalten. "
             "Schutzbrille tragen und ein Werkstück unter den Kopf legen.")
        self._dot_armed = False
        self._dot_on = False
        self._dot_left = 0
        self._dot_timer = QTimer(self)               # 5 s on by itself, a tick per second for the countdown
        self._dot_timer.setInterval(1000)
        self._dot_timer.timeout.connect(self._dot_tick)
        self._dot_wait = QTimer(self)                # the check before it (laser_ops._fire_after_check): counted from its yes on
        self._dot_wait.setInterval(50)
        self._dot_wait.timeout.connect(self._dot_begin)
        from .press import start_or_end
        self._dot_ended = -1e9                       # when it last went off (monotonic)
        start_or_end(self.b_dot, lambda: self._dot_on, self._dot_off, self._dot_start)
        zi.addWidget(self.b_dot)

        class _Pct(ExactSpin):
            def wheelEvent(self, e):
                e.ignore()
        self.fire_pct = _Pct()
        self.fire_pct.setRange(0, 100)
        self.fire_pct.setDecimals(2)            # as the field behind it: what burns is what stands here
        self.fire_pct.setSingleStep(0.5)
        self.fire_pct.setSuffix(" %")
        self.fire_pct.setFixedHeight(24)
        self.fire_pct.setFixedWidth(66)
        self.fire_pct.setValue(float(self.win.move.fire_power.value()))
        self.fire_pct.setToolTip(_t("Power of Fire in percent of the maximum. Standard 0.5 %."))
        self.fire_pct.valueChanged.connect(lambda v: self.win.move.fire_power.setValue(v))
        self.win.move.fire_power.valueChanged.connect(self.fire_pct.setValue)       # changed there: seen here
        zi.addWidget(self.fire_pct)
        self.fire_note = HandNote(self.b_dot)
        zi.addWidget(self.fire_note)        # in this row: the card must not get higher (test_control_height)
        zi.addWidget(self.dot)
        zi.addWidget(self.zinfo, 1)
        v.addLayout(row)                       # frame / reference (hidden in the glass control dock)
        v.addLayout(zi)
        self.more = MoreSection(_t("More settings"),
                                _t("Everything of the Move panel: saved positions, Go to position, Z steps, speeds, "
                                   "Continuous Jog, Set Origin, Fire and the job adjustments."), holder)
        v.addWidget(self.more)
        self.link(panel.dist.valueChanged, self._steps_sync)
        self._steps_sync()
        self.sync()
        self.start(250)

    def _steps_sync(self, *_):
        d = self.panel.dist.value()
        for s, b in self.steps.items():
            b.setChecked(abs(d - s) < 1e-6)

    FIRE_SECONDS = PREVIEW_SECONDS

    def measure_z(self) -> None:
        ""
        from .laser_ops import _no_prompts
        self._close_zbox()                      # an open question of a start ends here, it never goes on beside this
        win, d = self.win, self.win._drv()
        if _no_prompts():
            self.ask_z_reference()
        elif d is None or d.busy:
            win.measure_reference()             # says why it does not measure
        elif self.mat.measure.isEnabled():
            from .head_pad import ProbeAskDialog
            if ProbeAskDialog(win, win.activeModalOrSelf()).exec():
                win.measure_reference(confirmed=True)

    def _close_zbox(self) -> None:
        """Take back an open "Hier messen": closing it is no yes, so the start that asked does not go on."""
        old = getattr(self, "_zbox", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass

    def ask_z_reference(self, then=None, measure: bool = True):
        """Z reference as at the machine: first move the head over the spot (the box stays open and does not block
        the jog cross), then "Hier messen" lets the probe touch the surface. `then` runs after the measuring was
        started (the start flow continues with it)."""
        from PySide6.QtWidgets import QMessageBox
        self._close_zbox()
        box = QMessageBox(self.window())
        box.setWindowTitle(_t("Z reference"))
        box.setIcon(QMessageBox.Question)
        box.setText(_t("Move the head over the spot where it should measure."))
        box.setInformativeText(_t("Move with the arrows of the laser control. Then \"Measure here\": the probe touches the "
                                  "material surface."))
        b_go = box.addButton(_t("Measure here"), QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setModal(False)
        box.setWindowModality(Qt.NonModal)

        def done(_r=None):
            if self._zbox is box:                   # before `then`: that may ask again, with a box of its own
                self._zbox = None
            if box.clickedButton() is b_go:
                if measure:
                    self.mat.measure.click()
                if callable(then):
                    then()
        box.finished.connect(done)
        self._zbox = box
        box.show()
        return box

    AFTER_OFF_S = 0.8

    def _dot_start(self):
        """A press meant for "Aus" that comes a moment after the countdown has ended starts no new beam."""
        if time.monotonic() - self._dot_ended >= self.AFTER_OFF_S:
            self._dot_click()

    def _dot_click(self):
        """One click: (after the safety question) the laser shines FIRE_SECONDS by itself, then goes off.
        A click while it shines switches it off at once."""
        pm = self.win.move
        if self._dot_on:
            self._dot_off()
            return
        from .number_field import commit_typing
        if not commit_typing():                      # an empty power field does not fire with the old power
            return
        if not self._dot_armed:
            from PySide6.QtWidgets import QMessageBox
            pct = pm.fire_power.value()
            box = QMessageBox(self)
            box.setWindowTitle(_t("Laser fire"))
            box.setIconPixmap(_goggles_pixmap())
            box.setText(_t("Enable the laser button?"))
            box.setInformativeText(_t("Wear safety goggles. The next click starts the laser at %s %% for 5 seconds. Click again to stop early.")
                                   % f"{pct:g}")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
            box.setDefaultButton(QMessageBox.Cancel)
            if box.exec() != QMessageBox.Yes:
                return
            self._dot_armed = True
            return                                   # the click that asked does not fire; the next one does
        self._dot_on = True
        self._dot_left = self.FIRE_SECONDS
        # the timed pulse: its end hangs on no timer of this window (Fire itself only ends after FIRE_MAX_S then)
        self.win.fire_dot(ms=self.FIRE_SECONDS * 1000, limit=None)
        self._dot_wait.start()
        self._dot_begin()

    def _dot_begin(self):
        """Counts only when the laser was really asked to go on; refused or taken back: the button is as before."""
        if self.win._fire_check is not None:
            return                                   # still being checked: a click takes it back
        self._dot_wait.stop()
        if getattr(self.win, "_firing", False):
            self._dot_timer.start()
            self._dot_show()
        else:
            self._dot_over()

    def _dot_tick(self):
        self._dot_left -= 1
        if not getattr(self.win, "_firing", False):  # ended elsewhere (STOP, a refused line), with its own off
            self._dot_over()
        elif self._dot_left <= 0:
            self._dot_off()
        else:
            self._dot_show()

    def _dot_show(self):
        self._off_sync()
        if self._dot_timer.isActive():
            self.b_dot.setText(_t("Off (%d s)") % self._dot_left)
            self.b_dot.setStyleSheet("padding: 0 10px; font-size: 11px; color: #ffb0a0; border-color: #ff6a50;")
        else:
            self.b_dot.setText(_t("Fire 5 s"))
            self.b_dot.setStyleSheet("padding: 0 10px; font-size: 11px;")

    def _off_sync(self):
        from shiboken6 import isValid
        if not isValid(self._dot_timer) or not isValid(self.b_off):
            return
        on = self._dot_timer.isActive() and self.folded()
        if on:
            from .texts import t as _tx
            self.b_off.setText(_tx("move.off", s=self._dot_left))
        if self.b_off.isHidden() == on:
            self.b_off.setVisible(on)

    def _dot_off(self):
        was = self._dot_on
        self._dot_over()
        if was:
            self.win.move.fireChanged.emit(False)

    def _dot_over(self):
        """The button is as before; nothing is sent."""
        self._dot_wait.stop()
        self._dot_timer.stop()
        if self._dot_on:
            self._dot_ended = time.monotonic()
        self._dot_on = False
        self._dot_left = 0
        self._dot_show()

    # old names (hold to fire) kept for callers and tests
    def _dot_press(self):
        self._dot_click()

    def _dot_release(self):
        pass

    def ask_goto(self, xy=None) -> bool:
        """"Zu Position …": type X and Y, the head drives there (the Move panel's own check and limits apply).
        xy = values for the tests, no dialog."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout
        from .texts import t
        dev = getattr(self.win, "device", None)
        if xy is None:
            dlg = QDialog(self)
            dlg.setWindowTitle(t("move.goto.title"))
            f = QFormLayout(dlg)
            boxes = []
            for ax, top in (("X", getattr(dev, "width", 400.0)), ("Y", getattr(dev, "height", 400.0))):
                s = ExactSpin()


                s.setRange(-99999.0, 99999.0)
                s.setProperty("top", float(top))
                s.setKeyboardTracking(True)
                s.setDecimals(2)
                s.setSuffix(" mm")
                cur = self.val.get(ax)
                try:
                    s.setValue(float(cur.text().replace(",", ".")))
                except (AttributeError, ValueError):
                    pass
                f.addRow(ax, s)
                boxes.append(s)
            bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.button(QDialogButtonBox.Ok).setText(t("move.goto.go"))
            bb.button(QDialogButtonBox.Cancel).setText(t("common.cancel"))
            bb.accepted.connect(dlg.accept)
            bb.rejected.connect(dlg.reject)
            from .glas_dialog import NoticeLabel
            note = NoticeLabel(kind="note")
            f.addRow(note)
            f.addRow(bb)

            def check(*_):
                bad = [(ax, s) for ax, s in zip("XY", boxes) if not 0.0 <= s.value() <= s.property("top")]
                note.setText(" ".join(t("move.goto.range", axis=ax, top=f"{s.property('top'):g}") for ax, s in bad))
                bb.button(QDialogButtonBox.Ok).setEnabled(not bad)
            for s in boxes:
                s.valueChanged.connect(check)
            check()
            dlg.boxes, dlg.note, dlg.ok = boxes, note, bb.button(QDialogButtonBox.Ok)
            self._goto_dialog = dlg
            if os.environ.get("LASERWERK_NO_PROMPTS") == "1":       # tests: the dialog is built, never shown
                return False
            if dlg.exec() != QDialog.Accepted:
                return False
            xy = (boxes[0].value(), boxes[1].value())
        if not (0.0 <= float(xy[0]) <= float(getattr(dev, "width", 1e9))
                and 0.0 <= float(xy[1]) <= float(getattr(dev, "height", 1e9))):
            return False
        self.panel.goRequested.emit(float(xy[0]), float(xy[1]))
        return True

    def sync(self):
        L = self.laser
        from .head_pad import kept_back
        kept = bool(kept_back(getattr(getattr(self.win, "bridge", None), "drv", None)))
        connected = L.btn_home.isEnabled() and not kept
        was = self.hint.isHidden()
        self.hint.refresh(offline=False)
        self._off_sync()
        if was != self.hint.isHidden():             # the card needs more or less room now: nothing cut off below
            from . import glas_layout
            QTimer.singleShot(0, self, lambda: glas_layout._size_control(self.win))

        free = connected and not self.win.need_home()
        for b in self.pad_btns + self.zbtns:
            b.setEnabled(connected if b not in self.pad_btns[:-1] else free)
        self.b_frame.setEnabled(L.btn_frame.isEnabled() and not kept)
        self.b_ref.setEnabled(connected)
        fixed = self.mat.zmode.currentData() == "fixed"
        self.b_z.setEnabled(connected and not fixed)
        self.b_goto.setEnabled(free)
        from .texts import t as _tx
        tip = (_tx("zref.fixed") if fixed
               else _t("Z reference: AxolBeam asks you to move the head over the spot to measure, then the Z probe "
                       "touches the material surface there, so the focus height is known."))
        if self.b_z.toolTip() != tip:
            self.b_z.setToolTip(tip)
        from .glas_controls import has_z
        z = has_z(self.win)                          # no Z on the machine: the Z keys are not shown at all
        for b in self.zbtns + ([] if self.z_above else [self.b_z]):
            if b.isVisible() != z and (self.isVisible() or not z):
                b.setVisible(z)
        txt = self.panel.pos.text()
        for ax, lab in self.val.items():
            m = re.search(ax + r":\s*(-?\d+(?:\.\d+)?)", txt)
            new_txt = _fix(float(m.group(1)), 2) if m else "–"
            if lab.text() != new_txt:               # only on change: every setText repaints the glass window
                lab.setText(new_txt)
        from .head_pad import beam_now
        now = beam_now(self.win)
        beam = now is True
        if beam != getattr(self, "_beam_shown", False):
            self._beam_shown = beam
            for lab in self.val.values():
                lab.setStyleSheet(self.VAL_CSS + (f" color: {self.win.canvas.HEAD_ON};" if beam else ""))
        ref = self.mat.ref
        z_ok = "#5fd35f" in ref.styleSheet()
        drv = getattr(getattr(self.win, "bridge", None), "drv", None)
        homed = bool(drv is not None and getattr(drv, "homed", False))

        def chip(ok, good, bad):
            col = OK if ok else AMBER
            return f"<span style='color:{col}'>&#9679;</span> {good if ok else bad}"
        by_hand = not homed and self.win.homes() is False      # asked only where need_home asks too: it may send $$
        if not connected:
            html = ""                          # the connect button top right says it already
        else:
            # a laser without homing is not asked for a run it cannot do; without a Z motor nothing about Z
            html = (f"<span style='color:{OK}'>&#9679;</span> " + _tx("move.zero_by_hand") if by_hand
                    else chip(homed, _t("Homed"), _t("Not homed")))
            if z:
                html += "&nbsp;&nbsp; " + chip(z_ok, _t("Z set"), _t("Z not set"))
        if now is None:
            html = f"<span style='color:{AMBER}'>&#9679; {_tx('move.beam_unknown')}</span>"
        elif beam:                               # first, so it is never cut off
            html = f"<span style='color:{self.win.canvas.HEAD_ON}'>&#9679; {_tx('move.beam_on')}</span>&nbsp;&nbsp; " + html
        if self.zinfo.text() != html:
            self.zinfo.setTextFormat(Qt.RichText)
            self.zinfo.setText(html)
            self.zinfo.setToolTip(_tx("move.zero_by_hand.tip") if by_hand else _t("Homed: the head found the limit switches, so the work area position is known "
                                     "(button Reference). Z set: the material height was measured, so focus is "
                                     "right (button Measure Z height)."))
        self.dot.setVisible(False)
        self._steps_sync()


# ------------------------------------------------------------------ hooks for glas_layout
_CLASSES = {"Schnitte / Ebenen": ("layers", LayersCard), "Laser": ("laser", LaserCard), "Bewegen": ("move", DeviceCard)}


def card_for(win, title: str, w: QWidget):
    """(card title, body) for a dock panel. Without a new view (or on any error) the old panel is used as before."""
    spec = _CLASSES.get(title)
    panel = getattr(win, spec[0], None) if spec else None
    inner = w.widget() if hasattr(w, "widget") and callable(w.widget) else None     # the dock holds a scroll area
    if panel is None or (w is not panel and inner is not panel):
        return title, w
    try:
        body = spec[1](win, panel, w)
    except Exception:  # noqa: BLE001 - never lose the old card because of the new look
        import traceback
        traceback.print_exc()
        return title, w
    win.__dict__.setdefault("_glas_cards", []).append(body)
    from . import i18n_de
    _retag(body)
    i18n_de.translate_widgets(body, i18n_de.LANGUAGE)
    return CARD_TITLES[title], body
