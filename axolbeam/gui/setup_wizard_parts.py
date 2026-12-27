""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from .fresh_button import FreshButton
from .machine_pics import gantry, head_top
from .texts import t
from . import glass


def tr(text: str) -> str:
    """Text painted by hand (drawText): English when the UI language is English."""
    from . import i18n_de
    if getattr(i18n_de, "LANGUAGE", "de") == "en":
        from .i18n_en_dialogs import en_of
        return en_of(text)
    return text


class TrafficLight(QWidget):
    """Three lamps beside one sentence: the result of a test at a glance. show_light("") hides it."""
    LAMPS = ("red", "yellow", "green")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on = ""
        self.lamps = QWidget(self)
        self.lamps.setFixedSize(34, 88)
        self.lamps.paintEvent = self._paint
        self.text = QLabel("")
        self.text.setWordWrap(True)
        self.text.setStyleSheet("font-size: 16px; font-weight: bold;")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        row.setSpacing(14)
        row.addWidget(self.lamps)
        row.addWidget(self.text, 1)
        self.hide()

    def show_light(self, lamp: str, text: str = "") -> None:
        self.on = lamp
        self.text.setText(text)
        self.setVisible(bool(lamp))
        self.lamps.update()

    def _paint(self, _e) -> None:
        pal = palette()
        cols = {"red": pal["bad"], "yellow": pal["warn"], "green": pal["ok"]}
        p = QPainter(self.lamps)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(pal["edge"], 1))
        p.setBrush(pal["ground"])
        p.drawRoundedRect(QRectF(1, 1, 32, 86), 8, 8)
        p.setPen(Qt.NoPen)
        for i, name in enumerate(self.LAMPS):
            c = QColor(cols[name])
            at = QPointF(17, 17 + i * 27)
            if name == self.on:
                glow = QColor(c)
                glow.setAlpha(70)
                p.setBrush(glow)
                p.drawEllipse(at, 13, 13)
            else:
                c.setAlpha(45)
            p.setBrush(c)
            p.drawEllipse(at, 9, 9)
        p.end()


# ---------------------------------------------------------------- colours of the drawings
def palette() -> dict:
    """Colours for the wizard drawings."""
    return {"ground": QColor(8, 18, 32, 150), "bed": QColor(79, 209, 255, 26), "edge": QColor("#4FD1FF"),
            "grid": QColor(79, 209, 255, 40), "text": QColor("#eef8ff"), "soft": QColor(200, 228, 255, 170),
            "accent": QColor("#4FD1FF"), "ok": QColor("#39F0A0"), "warn": QColor("#FFB547"),
            "bad": QColor("#FF5A6E"), "head": QColor("#FF5A6E"), "x": QColor("#FF7A6E"),
            "y": QColor("#39F0A0"), "zero_fill": QColor(8, 18, 32, 230)}


def ground(p: QPainter, r: QRectF) -> None:
    pal = palette()
    p.setPen(QPen(QColor(79, 209, 255, 60), 1))
    p.setBrush(pal["ground"])
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)


# ---------------------------------------------------------------- check item with a visible tick
class CheckItem(QAbstractButton):
    """One line of a checklist: a big box that shows a drawn tick when checked, and the text. The whole line
    is clickable (the old checklist used QCheckBox with a filled indicator, which showed no tick)."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.toggled.connect(lambda _on: self.update())

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(min(640, fm.horizontalAdvance(self.text()) + 60), max(40, fm.height() + 18))

    def minimumSizeHint(self):
        return QSize(160, 40)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        fm = self.fontMetrics()
        r = fm.boundingRect(0, 0, max(40, w - 52), 1000, Qt.TextWordWrap, self.text())
        return max(40, r.height() + 16)

    def paintEvent(self, _e):
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(6, (self.height() - 26) / 2, 26, 26)
        on = self.isChecked()
        col = pal["ok"]
        p.setPen(QPen(col if (on or self.underMouse()) else pal["soft"], 2))
        p.setBrush(QColor(col.red(), col.green(), col.blue(), 50) if on else Qt.NoBrush)
        p.drawRoundedRect(box, 5, 5)
        if on:
            pen = QPen(col, 3.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            a = QPointF(box.left() + 6, box.center().y() + 1)
            b = QPointF(box.left() + 11, box.bottom() - 6)
            c = QPointF(box.right() - 5, box.top() + 6)
            p.drawPolyline([a, b, c])
        p.setPen(pal["text"])
        f = QFont(self.font())
        f.setPointSizeF(max(f.pointSizeF(), 10.5))
        p.setFont(f)
        p.drawText(QRectF(44, 0, self.width() - 48, self.height()), Qt.AlignVCenter | Qt.TextWordWrap, self.text())
        p.end()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class ChecklistBox(QWidget):
    """The safety checklist right on the page (no own window). `changed(bool)` says whether all are ticked.
    Several boxes (one per moving page) share one state through the wizard."""

    changed = Signal(bool)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.title = QLabel("Vor der ersten Fahrt bitte prüfen und abhaken:")
        self.title.setWordWrap(True)
        v.addWidget(self.title)
        self.items = [CheckItem(t) for t in items]
        for it in self.items:
            it.toggled.connect(self._toggled)
            v.addWidget(it)
        self.done_label = QLabel("✓ Sicherheits-Check erledigt")
        self.done_label.setStyleSheet("QLabel { color: #39F0A0; font-weight: 600; }")
        self.done_label.setVisible(False)
        v.addWidget(self.done_label)
        self._sync = False

    def all_checked(self) -> bool:
        return all(it.isChecked() for it in self.items)

    def set_all(self, on: bool) -> None:
        self._sync = True
        try:
            for it in self.items:
                it.setChecked(on)
        finally:
            self._sync = False
        self._show_state()

    def _show_state(self) -> None:
        done = self.all_checked()
        self.done_label.setVisible(done)
        for w in (self.title, *self.items):          # ticked: one line is enough, the page needs the room
            w.setVisible(not done)

    def _toggled(self, _on: bool) -> None:
        self._show_state()
        if not self._sync:
            self.changed.emit(self.all_checked())


GREEN, YELLOW, RED = "#39F0A0", "#FFB547", "#FF5A6E"        # speed zones: slow, medium, fast


# ---------------------------------------------------------------- facts with their source
class FactCard(QWidget):
    """Rows "mark - name - value - source": what is known about the laser (reported / typed / unknown) or what
    is done in the summary (ok / none / missing)."""

    MARK = {"reported": ("✓", GREEN, "von der Steuerung gemeldet"), "typed": ("✓", GREEN, "von dir eingetragen"),
            "unknown": ("?", YELLOW, "unbekannt"), "ok": ("✓", GREEN, ""), "none": ("○", "#8a93a0", ""),
            "missing": ("·", YELLOW, "")}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(4, 6, 4, 6)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(3, 1)
        self.facts: list[tuple[str, str, str]] = []

    def show_facts(self, facts) -> None:
        self.facts = list(facts)
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        for r, (name, value, state) in enumerate(self.facts):
            mark, col, source = self.MARK[state]
            for c, (text, style) in enumerate(((mark, f"color: {col}; font-weight: bold; font-size: 15px;"),
                                               (name, "font-weight: 600;"), (value or "–", ""),
                                               (source, "color: #8a93a0;"))):
                if state == "reported" and c == 3:
                    continue  # Keep the source on the value instead of repeating it down the column.
                lab = QLabel(text)
                if state == "reported" and c == 2:
                    lab.setToolTip(tr(source))
                if style:
                    lab.setStyleSheet(f"QLabel {{ {style} }}")
                self.grid.addWidget(lab, r, c)

    def text(self) -> str:
        """All rows as plain text (tests, log)."""
        return "\n".join(f"{self.MARK[s][0]} {n}: {v or self.MARK[s][2]}" for n, v, s in self.facts)


# ---------------------------------------------------------------- "Homefahrt jetzt" right on the page
class HomeBar(QWidget):
    """Shown where a move needs a known position: a short line and the button. The wizard decides when it
    is visible (homing needed and not homed yet) and what the button does."""

    def __init__(self, on_home, on_manual, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 2, 0, 2)
        from .glas_dialog import NoticeLabel
        self.text = NoticeLabel(kind="attention")
        h.addWidget(self.text, 1)
        self.button = FreshButton("Homefahrt")
        self.button.setToolTip("Der Kopf fährt in die Ecke mit den Endschaltern und weiß danach, wo er steht. "
                               "Der Laser bleibt aus.")
        self.button.setMinimumHeight(34)
        self.button.clicked.connect(on_home)
        h.addWidget(self.button)
        self.manual = QPushButton("Kopf steht in der Nullpunkt-Ecke – bestätigen")
        self.manual.clicked.connect(on_manual)
        h.addWidget(self.manual)
        self.setObjectName("homeBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setVisible(False)



    GLAS_MARK = ("QWidget#homeBar { background: rgba(14,22,34,215); border: 1px solid rgba(255,255,255,28); "
                 "border-left: 3px solid #f0a030; border-radius: 6px; } QWidget#homeBar QLabel { color: #e8f1fb; "
                 "background: transparent; }")

    def highlight(self, on: bool) -> None:
        """Draw the eye to the bar (instead of a message box)."""
        self.setStyleSheet(self.GLAS_MARK if on else "")


# ---------------------------------------------------------------- drawing of the automatic test
class AutoSketch(QWidget):
    """The bed from above (front at the bottom): the reported area (dashed), the safety margin, the area
    confirmed so far (filled) and the head. While the speed stages run, a bar under the bed shows the speed
    zone of the stage. Live: the wizard calls show_state()."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.size_mm = (443.0, 397.0)
        self.confirmed = (0.0, 0.0)
        self.planned = []
        self.head = None              # (x, y) mm or None
        self.speed = 0.0
        self.tested = (0.0, 0.0)      # the result: the speed found good for X and Y
        self.top = 6000.0
        self.axis = None
        self.state = "idle"           # idle, running, done, problem
        self._t = 0.0
        self._tm = QTimer(self)
        self._tm.timeout.connect(self._tick)
        self._tm.setInterval(50)
        self.setMinimumSize(260, 190)
        self.setMaximumHeight(260)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def sizeHint(self):
        return QSize(420, 240)

    def sync_effects(self):
        animate = self.isVisible() and self.state == "idle" and not glass.REDUCE_EFFECTS
        if animate and not self._tm.isActive():
            self._tm.start()
        elif not animate:
            self._tm.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_effects()

    def hideEvent(self, event):
        self._tm.stop()
        super().hideEvent(event)

    def _tick(self):
        if glass.REDUCE_EFFECTS:
            self.sync_effects()
            return
        self._t = (self._t + 0.05) % 1000.0
        if self.isVisible() and self.state in ("idle", "running"):
            self.update()

    def show_state(self, size=None, confirmed=None, head=None, speed=None, top=None, axis=None, state=None):
        if size:
            self.size_mm = (float(size[0]), float(size[1]))
        if confirmed is not None:
            self.confirmed = (float(confirmed[0]), float(confirmed[1]))
        if head is not None:
            self.head = head
        if speed is not None:
            self.speed = float(speed)
        if top:
            self.top = float(top)
        self.axis = axis
        if state:
            self.state = state
        self.sync_effects()

    def paintEvent(self, _e):
        pal = palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ground(p, QRectF(self.rect()))
        W, H = self.size_mm
        line_h = max(18, self.fontMetrics().height() + 2)
        avail_h = max(1, self.height() - 40 - 4 * line_h)
        avail_w = self.width() - 70
        k = min(avail_w / max(1.0, W), avail_h / max(1.0, H))
        bw, bh = W * k, H * k
        r = QRectF((self.width() - bw) / 2, 9 + line_h, bw, bh)

        def pt(x, y):
            return QPointF(r.left() + x * k, r.bottom() - y * k)
        from .glas_scenes import table
        table(p, ruler=False, bed=r)
        cw, ch = self.confirmed
        if cw > 0 and ch > 0:
            ok = QColor(pal["ok"])
            ok.setAlpha(55)
            p.setPen(QPen(pal["ok"], 2))
            p.setBrush(ok)
            p.drawRect(QRectF(pt(0, ch), pt(cw, 0)))
        if self.state == "running" and self.planned:
            p.setPen(QPen(pal["warn"], 1.8, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            points = [pt(x, y) for x, y in self.planned]
            for a, b in zip(points, points[1:]):
                p.drawLine(a, b)
            p.setPen(QPen(pal["warn"], 2))
            p.drawEllipse(points[-1], 5, 5)
            p.drawText(QRectF(9, 5, self.width() - 18, line_h),
                       Qt.AlignRight | Qt.AlignVCenter, "○ " + tr("Soll"))
        if self.state == "idle":                      # gentle hint: head goes out towards the edges and back
            c = pt(W / 2, H / 2)
            u = 0 if glass.REDUCE_EFFECTS else (self._t % 3.2) / 3.2
            e = 1 - abs(2 * u - 1)
            e = e * e * (3 - 2 * e)
            tgt = (pt(W - 6, H / 2), pt(W / 2, H - 6), pt(6, H / 2), pt(W / 2, 6))[int(self._t / 3.2) % 4]
            hp = QPointF(c.x() + (tgt.x() - c.x()) * e, c.y() + (tgt.y() - c.y()) * e)
        elif self.head is not None:
            hp = pt(*self.head)
        else:
            hp = None
        if hp is not None:
            gantry(p, r, hp.y(), 0.55)
            head_top(p, hp.x(), hp.y(), 0.55)
        p.setPen(pal["soft"])
        p.drawText(QRectF(0, r.bottom() + 8, self.width(), line_h), Qt.AlignCenter, tr("vorne"))
        status = {"idle": "Schema", "done": "Geprüft", "problem": "Keine Messung"}.get(
            self.state, "Messwert" if self.head is not None else "Unbestätigt")
        p.drawText(QRectF(9, 5, self.width()-18, line_h), Qt.AlignLeft | Qt.AlignVCenter, tr(status))
        # speed bar, only when it has something to show; its zones are named
        text = self.speed_text()
        if not text:
            p.end()
            return
        by = self.height() - line_h - 12
        x0, x1 = 18, self.width() - 18
        for a, b, col, name in ((0.0, 0.45, GREEN, "auto.zone.slow"), (0.45, 0.8, YELLOW, "auto.zone.medium"),
                                (0.8, 1.0, RED, "auto.zone.fast")):
            c = QColor(col)
            c.setAlpha(110)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            zone = QRectF(x0 + (x1 - x0) * a, by, (x1 - x0) * (b - a), 5)
            p.drawRect(zone)
            p.setPen(pal["soft"])
            p.drawText(QRectF(zone.left(), by + 8, zone.width(), line_h), Qt.AlignCenter, t(name))
        p.setPen(pal["text"])
        p.drawText(QRectF(x0, by - line_h - 4, x1 - x0, line_h), Qt.AlignCenter, text)
        if self.state == "done" and self.top > 0:           # what was found good is a good thing: green, not red
            p.setPen(Qt.NoPen)
            p.setBrush(pal["ok"])
            for v in {v for v in self.tested if v}:
                p.drawEllipse(QPointF(x0 + (x1 - x0) * min(1.0, v / self.top), by + 2.5), 6, 6)
        if self.speed > 0 and self.top > 0:
            f = max(0.0, min(1.0, self.speed / self.top))
            col = QColor(GREEN if f <= 0.45 else YELLOW if f <= 0.8 else RED)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(x0 + (x1 - x0) * f, by + 2.5), 6, 6)
        p.end()

    def speed_text(self) -> str:
        """The caption of the speed bar ("" = no bar): the speed driven now, or in the result the one found good."""
        if self.speed > 0:
            return tr("Soll") + f"  {self.speed:.0f} mm/min" + (f" · {self.axis.upper()}" if self.axis else "")
        x, y = self.tested
        if self.state != "done" or not (x or y):
            return ""
        return t("auto.tested", speed=f"{x or y:.0f}" if not (x and y) or x == y else f"X {x:.0f} · Y {y:.0f}")


def zone_of(speed: float, top: float) -> str:
    """Zone of a speed relative to the top speed (the same split as the drawing)."""
    f = speed / top if top > 0 else 0.0
    return "green" if f <= 0.45 else ("yellow" if f <= 0.8 else "red")


__all__ = ["CheckItem", "ChecklistBox", "FactCard", "HomeBar", "AutoSketch", "palette", "ground", "zone_of"]
