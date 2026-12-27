""
from __future__ import annotations

import json
import os

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from .number_field import ExactSpin
from .glas_dialog import GlasBackground, InfoButton, NoticeLabel
from .setup_wizard_parts import ground, palette
from .texts import bind, on_change, t


# ------------------------------------------------------------------ small settings files, number fields
def cfg_path(name: str) -> str:
    base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, name)


def load_json(name, default):
    try:
        with open(cfg_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(name, data):
    with open(cfg_path(name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def spin(lo, hi, val, dec=2, suffix="", step=None, fine=False) -> ExactSpin:
    w = ExactSpin()
    w.setRange(lo, hi)
    w.setDecimals(dec, fine)
    w.setValue(val)
    if suffix:
        w.setSuffix(suffix)
    if step:
        w.setSingleStep(step)
    return w


def ispin(lo, hi, val) -> QSpinBox:
    w = QSpinBox()
    w.setRange(lo, hi)
    w.setValue(val)
    return w


# ------------------------------------------------------------------ parts
class Form(QWidget):
    """Fields with catalogue texts as names; a row can be hidden together with its name."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QFormLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

    def row(self, key: str, w, tip: str | None = None):
        """key: text of the name ("" = the field has none); tip: explanation shown over the field."""
        if key:
            lab = QLabel()
            bind(lab, key)
            self.lay.addRow(lab, w)
            if tip:
                bind(lab, tip, "toolTip")
        else:
            self.lay.addRow(w)
        if tip and isinstance(w, QWidget):
            bind(w, tip, "toolTip")
        return w

    def show_row(self, w, on: bool) -> None:
        self.lay.setRowVisible(w, bool(on))


class More(QWidget):
    """ "Mehr Einstellungen": closed at first, everything a beginner does not need lies in ``body``."""

    def __init__(self, key: str = "tool.more", parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.button = QToolButton()
        self.button.setCheckable(True)
        self.button.setAutoRaise(True)
        self.button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.button.setArrowType(Qt.RightArrow)
        bind(self.button, key)
        v.addWidget(self.button, 0, Qt.AlignLeft)
        self.box = QWidget()
        self.body = QVBoxLayout(self.box)
        self.body.setContentsMargins(12, 0, 0, 4)
        self.box.hide()
        v.addWidget(self.box)
        self.button.toggled.connect(self._toggle)

    def _toggle(self, on: bool) -> None:
        self.button.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.box.setVisible(on)
        win = self.window()
        if isinstance(win, ToolDialog):
            QTimer.singleShot(0, win.fit)


class Picture(QWidget):
    """Base of the drawings: ground and colours of the current look. Subclasses implement draw(p, r, pal) and may
    animate with ``phase`` (0..1 over PERIOD seconds); with reduced effects the picture stands still at REST."""

    PERIOD = 0.0
    REST = 0.0

    def __init__(self, height: int = 150, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(height)
        self.setMinimumWidth(280)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._hint = height
        self.phase = self.REST
        self._clock = QTimer(self)
        self._clock.setInterval(40)
        self._clock.timeout.connect(self._tick)

    def sizeHint(self):
        return QSize(420, self._hint)

    def showEvent(self, e):
        super().showEvent(e)
        from . import glass
        if self.PERIOD and not glass.REDUCE_EFFECTS:
            self._clock.start()

    def hideEvent(self, e):
        self._clock.stop()                      # nothing is computed while the window is closed
        super().hideEvent(e)

    def _tick(self):
        self.phase = (self.phase + 0.04 / self.PERIOD) % 1.0
        self.update()

    def draw(self, p: QPainter, r: QRectF, pal: dict) -> None:
        raise NotImplementedError

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ground(p, QRectF(self.rect()))
        self.draw(p, QRectF(self.rect()).adjusted(14, 12, -14, -12), palette())
        p.end()


def smooth(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


class ToolDialog(GlasBackground, QDialog):
    """Frame of a tool window: sentence and i button on top, ``body`` in the middle (scrolls on a short screen),
    the buttons at the bottom always in sight."""

    WIDTH = 520

    def __init__(self, win, key: str, over=None):
        """over: the window it belongs in front of, when that is not the main window."""
        super().__init__(over or win)
        self.win, self.key = win, key
        self.setProperty("lw_no_i18n", True)
        bind(self, key + ".title", "windowTitle")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 14)
        outer.setSpacing(8)
        top = self.top = QHBoxLayout()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setProperty("no_i18n", True)
        self.text.setStyleSheet("QLabel { font-size: 14px; font-weight: 600; }")
        bind(self.text, key + ".text")
        top.addWidget(self.text, 1)
        self.info_button = InfoButton()
        self.info_button.setAutoDefault(False) if hasattr(self.info_button, "setAutoDefault") else None
        bind(self.info_button, "tool.info.tip", "toolTip")
        top.addWidget(self.info_button, 0, Qt.AlignTop)
        outer.addLayout(top)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setObjectName("tool_info")
        self.info.setStyleSheet("QLabel#tool_info { border: 1px solid rgba(79,209,255,90); "
                                "border-radius: 3px; padding: 8px 10px; }")
        bind(self.info, key + ".info")
        self.info.hide()
        self.info_button.toggled.connect(self._info)
        outer.addWidget(self.info)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setStyleSheet("QScrollArea { background: transparent; } QWidget#tool_page { background: transparent; }")
        self.area.viewport().setAutoFillBackground(False)
        page = QWidget()
        page.setObjectName("tool_page")
        self.body = QVBoxLayout(page)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        self.area.setWidget(page)
        self.state = NoticeLabel(kind="note")
        self.state.hide()
        outer.addWidget(self.state)
        outer.addWidget(self.area, 1)
        self.foot = QHBoxLayout()
        self.foot.setSpacing(8)
        outer.addLayout(self.foot)

    # ---------------------------------------------------------------- building
    def keep_stop(self, b) -> None:
        """STOP belongs on top, outside the part that scrolls: in sight on the smallest screen too."""
        self.top.insertWidget(1, b, 0, Qt.AlignTop)

    def form(self, into=None) -> Form:
        f = Form()
        (into if into is not None else self.body).addWidget(f)
        return f

    def more(self, key: str = "tool.more") -> More:
        m = More(key)
        self.body.addWidget(m)
        return m

    def button(self, key: str, fn, tip: str | None = None, primary: bool = False) -> QPushButton:
        b = QPushButton()
        bind(b, key)
        if tip:
            bind(b, tip, "toolTip")
        if primary:
            b.setObjectName("primary")
            b.setMinimumHeight(34)
        b.setAutoDefault(False)                 # Enter in a field never starts anything
        b.clicked.connect(lambda _=False: fn())
        return b

    def footer(self, primary=None, others=(), close: str = "common.cancel") -> None:
        """Bottom row: close on the left, further buttons, the one main button on the right."""
        self.b_close = self.button(close, self.reject)
        self.foot.addWidget(self.b_close)
        self.foot.addStretch(1)
        for key, fn in others:
            self.foot.addWidget(self.button(key, fn))
        self.b_main = None
        if primary:
            self.b_main = self.button(primary[0], primary[1], primary=True)
            self.foot.addWidget(self.b_main)

    # ---------------------------------------------------------------- showing
    def say(self, text: str, kind: str = "warn") -> None:
        """One notice below the task: kind ok / warn / bad / soft."""
        was = self.state.isHidden()
        self.state._kind = {"ok": "ok", "warn": "attention", "bad": "warn"}.get(kind, "note")
        self.state.setText(text)
        self.state.setVisible(bool(text))
        if self.isVisible() and was and text:
            QTimer.singleShot(0, self.fit)      # the line needs its own room, it must not cover the fields

    def _info(self, on: bool) -> None:
        self.info.setVisible(on)
        QTimer.singleShot(0, self.fit)

    def fit(self) -> None:
        """As high as the content needs, never higher than the screen (then the middle scrolls)."""
        from .winfit import available_rect, clamp_into
        self.layout().activate()
        page = self.area.widget()
        page.layout().activate()
        w = max(self.width(), self.WIDTH, page.minimumSizeHint().width() + 48)
        inner = w - 32
        need = page.layout().heightForWidth(inner) if page.layout().hasHeightForWidth() else page.sizeHint().height()
        need = max(need, page.sizeHint().height())
        rest = 12 + 14 + 8 * 2 + self.foot.sizeHint().height()
        rest += max(0, self.top.sizeHint().height() - self.text.sizeHint().height())    # STOP or the i, higher than one line
        for lab in (self.text, self.info, self.state):
            if lab is self.text or not lab.isHidden():
                rest += lab.heightForWidth(inner - (34 if lab is self.text else 0)) + 8
        h = need + rest + 6
        avail = available_rect(self)
        if avail is not None:
            h = min(h, avail.height() - 48)
            w = min(w, avail.width() - 16)
        self.resize(int(w), int(h))
        self.layout().activate()
        over = self.area.verticalScrollBar().maximum()          # a few lines short: rather higher than a scroll bar
        if over > 0 and (avail is None or h + over <= avail.height() - 48):
            self.resize(int(w), int(h) + over)
        if self.isVisible():
            clamp_into(self, avail)

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_fitted", False):
            self._fitted = True
            self.ensurePolished()
            self.fit()


__all__ = ["Form", "More", "Picture", "ToolDialog", "bind", "cfg_path", "ispin", "load_json", "on_change", "save_json",
           "smooth", "spin", "t"]
