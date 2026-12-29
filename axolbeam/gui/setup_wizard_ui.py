""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import threading
import time

from PySide6.QtCore import QEventLoop, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .hand_note import HandNote
from .main_button import MainButton
from .winfit import PageStack
from .number_field import ExactSpin
from .beside import asking, beside
from . import burn_place, last_values, z_height
from ..core.laser_models import MODELS, suggestions
from .texts import num, t
from ..core import devices as D
from ..core import setup_wizard as sw
from ..core.device import DeviceProfile
from .camera_assign import CameraAssign, CameraCheck, find_streams
from .glas_dialog import MARGINS, GlasBackground, StepBar, info_box, notice_style, NoticeLabel
from .glas_scenes import SceneWidget
from .head_board_ui import SETTLE_S, BoardPage, BoardPicture, RowView
from .fresh_button import FreshButton
from .head_cross_ui import CrossPage
from .wizard_steps import BigSteps, BurnValues, JobWatch
from .wizard_pics import StepAnim
from .setup_wizard_parts import AutoSketch, ChecklistBox, FactCard, HomeBar, ground, palette, tr

PAGES = (("connect", "Laser verbinden"), ("origin", "Nullpunkt"), ("autotest", "Fläche & Tempo"), ("z", "Fokus"),
         ("cameras", "Kameras einrichten"), ("headcal", "Kopfkamera einmessen"),
         ("scan", "Gravur-Feinschliff"), ("wifi", "Kabellos arbeiten"), ("summary", "Zusammenfassung"))

GROUPS = (("Verbinden", ("connect",)), ("Nullpunkt", ("origin",)),
          ("Fläche & Tempo", ("autotest",)), ("Fokus", ("z",)), ("Kameras", ("cameras", "headcal")),
          ("Abschluss", ("scan", "wifi", "summary")))
GROUP_OF = {k: i for i, (_n, keys) in enumerate(GROUPS) for k in keys}
# the animated picture of pages that have no drawing of their own (one drawing per page)
GLAS_SCENES = {"connect": "link", "wifi": "link", "z": "z", "cameras": "camera", "summary": "done"}
OWN_DRAWING = {"origin", "autotest", "headcal", "scan"}     # these draw the bed or their steps themselves
PAGE_KEYS = tuple(k for k, _ in PAGES)
PAGE_NAMES = dict(PAGES)
MOVING_PAGES = {"origin", "autotest", "z", "cameras", "headcal", "scan"}   # these show the STOP button
OPTIONAL = {"scan", "wifi"}                 # never counted as missing
SKIP_NOTES = {"origin", "autotest", "z", "cameras", "headcal", "scan"}   # "Überspringen" says after the click what is then missing
SKIP_SAID_MS = 8000        # how long that line stays
# "none": this machine does not have it (no homing, no camera) - neither done nor forgotten (review W05)
STATUS_TEXT = {"done": "erledigt", "skipped": "übersprungen", "open": "offen", "none": "nicht nötig"}
STATUS_MARK = {"done": "✓", "skipped": "–", "open": "·", "none": "○"}

# profile fields the result page can take over: name, label, unit
PROFILE_FIELDS = (("width", "Arbeitsfläche Breite", "mm"), ("height", "Arbeitsfläche Höhe", "mm"),
                  ("origin", "Nullpunkt (Ecke)", ""), ("s_max", "S max", ""),
                  ("max_speed_x", "Höchstgeschwindigkeit X", "mm/min"),
                  ("max_speed_y", "Höchstgeschwindigkeit Y", "mm/min"),
                  ("rapid_speed", "Eilgang", "mm/min"),
                  ("cut_accel_x", "Beschleunigung X", "mm/s²"), ("cut_accel_y", "Beschleunigung Y", "mm/s²"),
                  ("engrave_accel_x", "Beschleunigung X (Gravur)", "mm/s²"),
                  ("engrave_accel_y", "Beschleunigung Y (Gravur)", "mm/s²"),
                  ("enable_z", "Z-Achse eingeschaltet", ""),
                  ("no_z_axis", "Fokus von Hand (kein Z-Motor)", ""),
                  ("no_homing", "Nullpunkt von Hand (keine Homefahrt)", ""))

WIFI_ASK = "Dein Laser läuft jetzt per USB. Möchtest du ihn auch kabellos benutzen?"
ORIGIN_ASK = ("Wo ist der Nullpunkt? Drücke „Homefahrt“ und klicke danach im Bild die Ecke an, in die der Kopf "
              "gefahren ist.")
ORIGIN_ASK_HAND = ("Wo ist der Nullpunkt? Schiebe den Kopf von Hand in seine Ecke, bestätige das unten und klicke "
                   "danach im Bild die Ecke an, in der er steht.")
Z_ASK = {"head": "AxolBeam prüft jetzt die Richtung: Der Laserkopf fährt 1 mm auf das Material zu. Du sagst, ob das "
                 "stimmt, dann fährt er wieder zurück.",
         "table": "AxolBeam prüft jetzt die Richtung: Der Tisch fährt 1 mm auf den Laserkopf zu. Du sagst, ob das "
                  "stimmt, dann fährt er wieder zurück."}
Z_SCENE = {"head": "z", "table": "z_table", "manual": "z_manual", "unknown": "z_unknown"}


def burn_head_crosses(win, a, b, speed: float, power: float, size: float = 4.0) -> bool:
    """Burns two small crosses at bed positions a and b through the normal burn path of the main window (work
    area, power cap, its own question before the real laser fires). True only when the controller took the job."""
    if win is None or not hasattr(win, "burn_shapes"):
        return False
    from .camera_panel import cross_shape
    shapes = [cross_shape(*a, size, 0), cross_shape(*b, size, 0)]
    return win.burn_shapes(shapes, float(speed), float(power), "start") is True


Z_FEED = 200.0          # mm/min for the small Z steps
HEAD_FEED = 3000.0      # mm/min for the moves of the head camera (laser off)


def _no_prompts() -> bool:
    return bool(os.environ.get("AXOLBEAM_NO_PROMPTS"))


def state_path(device: str = "") -> str:
    """The progress file of one device (review F22: every laser keeps its own)."""
    if not device:
        return os.path.join(D.config_dir(), "setup_state.json")         # the one file of older versions
    slug = re.sub(r"[^\w-]+", "_", device).strip("_") or "geraet"
    tag = hashlib.sha1(device.encode("utf-8")).hexdigest()[:6]          # "A/B" and "A:B" stay apart
    return os.path.join(D.config_dir(), f"setup_state_{slug}_{tag}.json")


def load_state(device: str = "") -> dict:
    for path in dict.fromkeys((state_path(device), state_path())):
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and (not device or d.get("device") == device):
            return d
    return {}


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "an" if v else "aus"
    if isinstance(v, float):
        return f"{v:g}"
    if v is None:
        return "–"
    if isinstance(v, str) and v in sw.CORNER_NAMES:
        return f"{sw.CORNER_NAMES[v]} ({v})"
    return str(v)


def plain(text: str) -> str:
    """Without the setting numbers of the controller (they stay in the log and in the tooltips)."""
    return re.sub(r"\s*\([^()]*\$\d[^()]*\)", "", text)


def _info_button(*targets, text: str = "") -> "QPushButton":
    """Round "i" button: shows/hides the long explanation (widgets in targets and/or a text)."""
    b = QPushButton("i")
    b.setCheckable(True)
    b.setFixedSize(26, 26)
    b.setToolTip("Mehr Infos ein-/ausblenden")
    b.setStyleSheet("QPushButton { border: 1px solid rgba(160,220,255,70); border-radius: 13px; color: #4fd1ff; "
                    "font-family: 'Share Tech Mono', Consolas, monospace; font-weight: 400; background: transparent; "
                    "padding: 0px; margin: 0px; min-width: 26px; } QPushButton:hover, QPushButton:checked { "
                    "border-color: #4fd1ff; background: rgba(79,209,255,31); color: #eef8ff; }")
    lab = None
    if text:
        lab = _label(text, style=("QLabel { color: #eef8ff; background: rgba(79,209,255,18); border: 1px solid "
                                  "rgba(79,209,255,90); padding: 10px 12px; border-radius: 3px; font-weight: 500; }"))
        lab.setVisible(False)
    def toggle(on):
        for t in targets:
            t.setVisible(on)
        if lab is not None:
            lab.setVisible(on)
    b.toggled.connect(toggle)
    b._info_label = lab
    return b


def _label(text: str = "", bold: bool = False, wrap: bool = True, style: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setTextFormat(Qt.PlainText)
    if bold:
        f = lab.font()
        f.setBold(True)
        lab.setFont(f)
    if style:
        lab.setStyleSheet(_st(style))
    return lab



BED_UNKNOWN = "Die Größe der Arbeitsfläche ist nicht bekannt. Trage sie zuerst auf der Seite „Laser verbinden“ ein."
SAVE_FAILED = "✗ Nicht gespeichert: Das Geräteprofil ließ sich nicht schreiben. Bitte noch einmal versuchen."
WARN_STYLE = "QLabel { background: #fde2e1; color: #8a1010; border: 1px solid #d33; padding: 6px; }"
NOTE_STYLE = "QLabel { background: #fff4d6; color: #6a4a00; border: 1px solid #d9a400; padding: 6px; }"
OK_STYLE = "QLabel { background: #e3f6e3; color: #135c13; border: 1px solid #3a3; padding: 6px; }"

# Glas: the same notices in the one look of all windows
_GLAS_STYLES = {WARN_STYLE: notice_style("warn"), NOTE_STYLE: notice_style("attention"), OK_STYLE: notice_style("ok"),
                "QLabel { color: #666; }": "QLabel { color: #8a93a0; }",
                "QLabel { color: #555; }": "QLabel { color: #9aa4b2; }"}


def _st(style: str) -> str:
    """A label style as it looks here: the light notice boxes become dark glass panels."""
    return _GLAS_STYLES.get(style, style)


# ====================================================================== drawings
def _bed_rect(widget: QWidget, pad: float = 48.0, aspect: float = 1.0) -> QRectF:
    w, h = widget.width() - 2 * pad, widget.height() - 2 * pad
    if w <= 0 or h <= 0:
        return QRectF(pad, pad, 1, 1)
    if w / h > aspect:
        nw = h * aspect
        return QRectF(pad + (w - nw) / 2, pad, nw, h)
    nh = w / aspect
    return QRectF(pad, pad + (h - nh) / 2, w, nh)


def _corner_point(r: QRectF, corner: str) -> QPointF:
    x = r.left() if corner[1] == "l" else r.right()
    y = r.bottom() if corner[0] == "b" else r.top()
    return QPointF(x, y)


def _arrow(p: QPainter, a: QPointF, b: QPointF, color: QColor, width: float = 2.5) -> None:
    p.setPen(QPen(color, width))
    p.drawLine(a, b)
    v = b - a
    n = max(1e-6, (v.x() ** 2 + v.y() ** 2) ** 0.5)
    ux, uy = v.x() / n, v.y() / n
    s = 9.0
    left = QPointF(b.x() - ux * s - uy * s * 0.6, b.y() - uy * s + ux * s * 0.6)
    right = QPointF(b.x() - ux * s + uy * s * 0.6, b.y() - uy * s - ux * s * 0.6)
    p.setBrush(QBrush(color))
    p.drawPolygon(QPolygonF([b, left, right]))
    p.setBrush(Qt.NoBrush)


class BedSketch(QWidget):
    """The bed seen from above, front (where the user stands) at the bottom. Shows the corner
    of the zero run (house), the zero point of the AxolBeam picture with its X/Y arrows,
    the head and the directions of the test. In pick mode a click picks a corner."""

    cornerPicked = Signal(str)
    DIR_VEC = {"right": (1, 0), "left": (-1, 0), "back": (0, -1), "front": (0, 1)}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.aspect = 443.0 / 397.0
        self.home_corner: str | None = None
        self.origin_corner: str | None = None
        self.profile_corner: str | None = None     # zero point of the device profile (before the test)
        self.head_corner: str | None = None
        self.moves: list[str] = []          # directions answered in the test
        self.pick = False
        self.suggest: str | None = None     # the corner AxolBeam proposes while the question is open
        self.hover: str | None = None
        self.setMouseTracking(True)
        self._t = 0.0
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._tick)
        self._anim.setInterval(40)
        self.setMinimumSize(260, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self):
        return QSize(380, 300)

    def _tick(self) -> None:
        self._t = (self._t + 0.04) % 1000.0
        if self.isVisible() and (self.pick or self._demo_corner()):
            self.update()

    def _demo_corner(self) -> str | None:
        ""
        return None if self.pick or self.origin_corner else self.home_corner

    def show_origin(self, home: str, zero: str) -> None:
        """Keep the home symbol and coordinate axes still once the choice is confirmed."""
        self.home_corner, self.origin_corner = home, zero
        self._anim.stop()
        self.update()

    def set_size(self, w: float | None, h: float | None) -> None:
        if w and h and w > 0 and h > 0:
            self.aspect = float(w) / float(h)
        self.update()

    def set_pick(self, on: bool) -> None:
        self.pick = on
        if on:
            self._anim.start()
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.update()

    def corner_at(self, pos) -> str:
        r = _bed_rect(self, aspect=self.aspect)
        return ("b" if pos.y() > r.center().y() else "t") + ("l" if pos.x() < r.center().x() else "r")

    def click_corner(self, corner: str) -> None:
        """Pick a corner as a click would (also for tests)."""
        if self.pick and corner in sw.CORNER_NAMES:
            self.cornerPicked.emit(corner)

    def mouseMoveEvent(self, ev):
        if self.pick:
            c = self.corner_at(ev.position())
            if c != self.hover:
                self.hover = c
                self.update()

    def leaveEvent(self, ev):
        self.hover = None
        self.update()

    def mousePressEvent(self, ev):
        if self.pick and ev.button() == Qt.LeftButton:
            self.click_corner(self.corner_at(ev.position()))

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = _bed_rect(self, aspect=self.aspect)
        pal = palette()
        ground(p, QRectF(self.rect()))
        from .glas_scenes import table
        table(p, ruler=False, bed=r)
        p.setPen(pal["text"])
        f = p.font()
        f.setPointSizeF(max(8.0, f.pointSizeF()))
        p.setFont(f)
        p.drawText(QRectF(r.left() + 40, r.bottom() + 24, r.width() - 80, 22), Qt.AlignCenter,
                   t("setup.pic.front"))
        # pick highlight: pulsing rings on the corners
        if self.pick:
            pulse = 0.5 + 0.5 * math.sin(self._t * 4.0)
            for c in sw.CORNER_NAMES:
                q = _corner_point(r, c)
                col = QColor(pal["accent"])
                col.setAlpha(190 if c == self.hover else 70 + int(60 * pulse))
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                rad = 18 + (4 if c == self.hover else 5 * pulse)
                p.drawEllipse(q, rad, rad)
            if self.suggest in sw.CORNER_NAMES:           # "Steht der Kopf hier?": the head drawn in that corner
                q = _corner_point(r, self.suggest)
                p.setPen(QPen(pal["accent"], 3))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(q, 26 + 3 * pulse, 26 + 3 * pulse)
                p.setPen(QPen(pal["head"], 2))
                p.setBrush(pal["head"])
                p.drawEllipse(q, 9, 9)
            p.setBrush(Qt.NoBrush)
        # animated head gliding from the middle of the bed into the corner (loop)
        dc = self._demo_corner()
        if dc and not self.head_corner:
            tgt = _corner_point(r, dc)
            u = (self._t % 1.6) / 1.6 if not self.home_corner else (self._t % 2.4) / 2.4
            e = min(1.0, u / 0.7)
            e = e * e * (3 - 2 * e)                       # ease in/out
            a = r.center()
            pos = QPointF(a.x() + (tgt.x() - a.x()) * e, a.y() + (tgt.y() - a.y()) * e)
            p.setPen(QPen(pal["accent"], 2, Qt.DashLine))
            p.drawLine(a, pos)
            p.setPen(QPen(pal["head"], 2))
            p.setBrush(pal["head"])
            p.drawEllipse(pos, 9, 9)
            p.setBrush(Qt.NoBrush)
        # zero run corner: a little house
        if self.home_corner:
            q = _corner_point(r, self.home_corner)
            dx = -1 if self.home_corner[1] == "l" else 1          # outside the bed, beyond the corner
            dy = 1 if self.home_corner[0] == "b" else -1
            c = QPointF(q.x() + dx * 26, q.y() + dy * 22)
            path = QPainterPath()
            path.moveTo(c.x() - 9, c.y() + 8)
            path.lineTo(c.x() - 9, c.y() - 2)
            path.lineTo(c.x(), c.y() - 11)
            path.lineTo(c.x() + 9, c.y() - 2)
            path.lineTo(c.x() + 9, c.y() + 8)
            path.closeSubpath()
            p.setPen(QPen(pal["warn"], 2))
            p.setBrush(QColor(pal["warn"].red(), pal["warn"].green(), pal["warn"].blue(), 90))
            p.drawPath(path)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(pal["warn"], 1.5, Qt.DashLine))
            p.drawLine(c, q)
            p.setPen(pal["warn"])
            ty = c.y() + 10 if dy > 0 else c.y() - 30
            tx = max(2.0, min(self.width() - 82.0, c.x() - 40))
            p.drawText(QRectF(tx, ty, 80, 18), Qt.AlignCenter, tr("Homefahrt"))
        # zero point of the picture with X/Y arrows: from the test, else the profile's (grey, N9)
        corner = self.origin_corner or self.profile_corner
        if corner:
            faint = self.origin_corner is None
            q = _corner_point(r, corner)
            sx = 1 if corner[1] == "l" else -1
            sy = -1 if corner[0] == "b" else 1
            L = min(r.width(), r.height()) * 0.32
            cx, cy = (QColor(pal["x"]), QColor(pal["y"]))
            if faint:
                cx.setAlpha(130)
                cy.setAlpha(130)
            _arrow(p, q, QPointF(q.x() + sx * L, q.y()), cx, 1.5 if faint else 2.5)
            _arrow(p, q, QPointF(q.x(), q.y() + sy * L), cy, 1.5 if faint else 2.5)
            p.setPen(cx)
            p.drawText(QPointF(q.x() + sx * L + (4 if sx > 0 else -18), q.y() + sy * -6), "+X")
            p.setPen(cy)
            p.drawText(QPointF(q.x() + 6 * sx - (14 if sx < 0 else 0), q.y() + sy * L + (14 if sy > 0 else -4)), "+Y")
            p.setPen(QPen(pal["soft"] if faint else pal["text"], 2, Qt.DashLine if faint else Qt.SolidLine))
            p.setBrush(pal["zero_fill"])
            p.drawEllipse(q, 11, 11)
            p.drawText(QRectF(q.x() - 11, q.y() - 11, 22, 22), Qt.AlignCenter, "0")
            p.setBrush(Qt.NoBrush)
            if faint:
                p.setPen(pal["soft"])
                tx = q.x() + (16 if sx > 0 else -96)
                p.drawText(QRectF(tx, q.y() + (6 if sy < 0 else -24), 80, 18),
                           Qt.AlignLeft if sx > 0 else Qt.AlignRight, tr("laut Profil"))
        # head and the answered directions
        if self.head_corner:
            q = _corner_point(r, self.head_corner)
            sx = 1 if self.head_corner[1] == "l" else -1
            sy = -1 if self.head_corner[0] == "b" else 1
            h = QPointF(q.x() + sx * r.width() * 0.2, q.y() + sy * r.height() * 0.2)
            L = min(r.width(), r.height()) * 0.25
            pos = h
            for d in self.moves:
                vx, vy = self.DIR_VEC[d]
                nxt = QPointF(pos.x() + vx * L, pos.y() + vy * L)
                _arrow(p, pos, nxt, pal["accent"], 3)
                pos = nxt
            p.setPen(QPen(pal["head"], 2))
            p.setBrush(pal["head"])
            p.drawEllipse(h, 7, 7)
            p.setBrush(Qt.NoBrush)
            p.drawLine(QPointF(h.x() - 12, h.y()), QPointF(h.x() + 12, h.y()))
            p.drawLine(QPointF(h.x(), h.y() - 12), QPointF(h.x(), h.y() + 12))
        p.end()


# ====================================================================== the wizard
def _other_xy(pins, ax: str) -> bool:
    """True if the status reports the X/Y switch of the OTHER axis (Z, probe, door pins are ignored)."""
    return bool(({"X", "Y"} & set((pins or "").upper())) - {ax.upper()})


class SetupWizard(BoardPage, CrossPage, GlasBackground, QDialog):
    """The setup assistant. win: the main window (connection, device profile, cameras, test
    patterns); without win a driver and a profile can be given directly (tests)."""
    _row_now = None                     # which buttons stand left and right in the bottom row

    def __init__(self, win=None, driver=None, profile: DeviceProfile | None = None,
                 simulator: bool | None = None, parent=None):
        super().__init__(parent or win)
        self.win = win
        self._driver = driver
        self._simulator = simulator
        self.profile = profile if profile is not None else (win.device if win is not None else DeviceProfile())
        self.settings: dict[int, float] = {}
        self.proposal: sw.Proposal | None = None
        self.results: dict = {}
        self.status = {k: "open" for k in PAGE_KEYS}
        self.moving = False
        self._photo_on = False                  # the head camera takes a photo right now
        self.feed = sw.SLOW_FEED
        self.confirm_hook = None        # tests: function(title, text) -> bool instead of a question
        self.checklist_hook = None      # tests: function() -> bool instead of the checklist (S6)
        self.cam_finder = None          # tests: function() -> [(source, [sizes])] instead of asking Windows
        self.grab_hook = None           # tests: function() -> picture of the head camera
        self._origin_asking = False     # zero point page: waiting for the click on the corner
        self.probe_tolerance = sw.PROBE_TOLERANCE     # mm: trip point off the reference = steps lost
        from . import trace as _trace
        self.log: list[str] = _trace.TraceList("Einrichtung")
        self._checked = False
        self._stopped = False
        self._on_done = None
        self._thread: threading.Thread | None = None
        self._thread_err: list = []
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._poll)
        told = getattr(getattr(win, "laser", None), "connectedChanged", None)
        if told is not None:                    # the timer above runs only while something moves
            told.connect(self._link_went, Qt.QueuedConnection)
        self._closing = False
        self._settle = False
        self._step = None
        self._seq0 = None
        self._limit = None
        self.stop_reason = ""
        self.checklists: list[ChecklistBox] = []    # inline safety checklists (one per moving page, one state)
        self.home_bars: dict[str, HomeBar] = {}
        self.head_scale = None          # tests: mm per pixel of the head camera when no calibration is there
        self.auto = None                # the running sw.AutoTest
        self.saved_state = load_state(getattr(self.profile, "name", ""))
        self.setWindowTitle("Einrichtungsassistent")
        self.setProperty("glas_info_done", True)    # no extra "i" for the whole window: each step has its own
        self._build()
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
            b.setDefault(False)
        self.fit_to_screen()
        self.go_to("connect")
        if self.driver() is not None:
            self.read_values()
        self._init_who()
        self._update_resume()

    # ------------------------------------------------------------ building
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*MARGINS)
        outer.setSpacing(4)              # 800 x 600: every page without a scroll bar
        top = QHBoxLayout()
        self.head = _label("", bold=True)
        f = self.head.font()
        f.setPointSizeF(f.pointSizeF() * 1.3)
        self.head.setFont(f)
        tv = QVBoxLayout()
        tv.setSpacing(0)
        tv.addWidget(self.head)
        self.sub_head = _label("", style="QLabel { color: #8a93a0; }")
        tv.addWidget(self.sub_head)
        top.addLayout(tv, 1)
        self.head.setStyleSheet('QLabel { font-family: "Orbitron", "Bahnschrift", sans-serif; font-size: 15px; '
                                'font-weight: 700; letter-spacing: 1px; color: #eef8ff; }')
        self.head.setProperty("no_i18n", True)
        self.steps = StepBar(len(GROUPS))
        top.addWidget(self.steps)
        self.b_stop = QPushButton(t("pad.stop"))
        self.b_stop.setToolTip("Hält den Kopf sofort an (Jog abbrechen; während der Homefahrt: Halt und Reset).")
        self.b_stop.setMinimumSize(160, 52)
        self.b_stop.setStyleSheet("QPushButton { background: #d62828; color: white; font-size: 20px; "
                                  "font-weight: bold; border-radius: 6px; } QPushButton:pressed { background: #900; }")
        from .number_field import at_once
        at_once(self.b_stop).pressed.connect(lambda: self.stop())
        top.addWidget(self.b_stop)


        self.b_info = _info_button()
        self.b_info.toggled.connect(self._show_page_info)
        top.addWidget(self.b_info, 0, Qt.AlignTop)
        outer.addLayout(top)
        mid = self.mid = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setMaximumWidth(250)
        self.nav.setMinimumWidth(190)
        self.nav.setWordWrap(True)
        self.nav.itemClicked.connect(self._nav_clicked)
        from .branding import Logo
        side = QVBoxLayout()
        self.mascot = Logo(82)
        side.addWidget(self.nav, 1)
        side.addWidget(self.mascot)
        mid.addLayout(side)
        self.stack = PageStack()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.stack)
        self.scroll.setFrameShape(QFrame.NoFrame)
        mid.addWidget(self.scroll, 1)
        outer.addLayout(mid, 1)
        bottom = self.bottom = QHBoxLayout()
        self.b_back = QPushButton("Zurück")
        self.b_next = QPushButton("Weiter")
        self.b_back.clicked.connect(self.back)
        self.b_next.clicked.connect(self.next)
        for b in (self.b_back, self.b_next):
            b.setAutoDefault(False)         # N4: Enter in an input field must not turn the page
        self.state_note = _label("", style="QLabel { color: #8a96a5; font-size: 12px; }")   # readable on both themes
        outer.insertWidget(1, self.state_note)
        self.state_note.hide()
        bottom.addStretch(1)
        for b in (self.b_back, self.b_next):
            bottom.addWidget(b)
        outer.addLayout(bottom)
        self.pages: dict[str, QWidget] = {}
        self.page_scenes: dict[str, QWidget] = {}
        self.page_info: dict[str, list] = {}        # page -> its explanation boxes (behind the one "i")
        for k, _ in PAGES:
            self._building = k
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(6, 0, 6, 0)
            if k not in OWN_DRAWING:


                sc = StepAnim("wifi") if k == "wifi" else SceneWidget(GLAS_SCENES.get(k, "done"))
                # Give the illustration the spare height, without raising the minimum on small screens.
                sc.setMaximumHeight(300 if k in ("connect", "z", "wifi") else 170)
                v.addWidget(sc, 3 if k in ("connect", "z", "wifi") else 0)
                v.addSpacing(8)
                self.page_scenes[k] = sc
            getattr(self, f"_page_{k}")(v)
            if k != "cameras":
                v.addStretch(1)
            self.pages[k] = w
            self.stack.addWidget(w)

    def fit_to_screen(self, avail=None) -> None:
        """N5: 1040 x 700 where it fits, else the free screen area (e.g. 125 % scaling on
        1366 x 768 leaves about 1093 x 614 logical pixels minus the task bar); the pages scroll."""
        if avail is None:
            scr = self.screen() or (self.parent().screen() if self.parent() is not None else None)
            avail = scr.availableGeometry() if scr is not None else None
        w, h = 1040, 700
        if avail is not None and avail.width() > 0 and avail.height() > 0:
            frame = 40           # title bar and window frame
            w = min(w, max(480, avail.width() - 16))
            h = min(h, max(360, avail.height() - frame))
        self.resize(w, h)

    def _intro(self, v, text: str, info: str = "") -> QLabel:
        """One or two plain sentences; the long explanation hides behind the one "i" of the page (top right)."""
        lab = _label(text)
        v.addWidget(lab)
        if info:
            box = _info_button(text=info)._info_label
            v.addWidget(box)
            self.page_info.setdefault(getattr(self, "_building", ""), []).append(box)
        return lab

    def _size_to_page(self, key: str) -> None:
        ""
        self.stack.updateGeometry()                 # PageStack: only the page shown counts
        self._refit_page()
        QTimer.singleShot(0, self._refit_page)      # again once the header (STOPP, i) has its new height

    def _refit_page(self) -> None:
        """Let the scroll area size the page anew: it kept the height of an earlier, taller page."""
        if not self._closing:
            self.scroll.setWidgetResizable(True)

    def _show_page_info(self, on: bool) -> None:
        key = self.current_key() if hasattr(self, "stack") else ""
        for k, boxes in self.page_info.items():
            for b in boxes:
                b.setVisible(bool(on) and k == key and not (b is getattr(self, "auto_details", None) and not b.text()))

    def _update_info_button(self, key: str) -> None:
        """A new page starts with its explanation closed; pages without one show no "i"."""
        self.b_info.blockSignals(True)
        self.b_info.setChecked(False)
        self.b_info.blockSignals(False)
        self._show_page_info(False)
        self.b_info.setVisible(bool(self.page_info.get(key)))

    # ---- wireless (optional, last)
    def _page_wifi(self, v) -> None:
        ""
        self.wifi_intro = self._intro(v, WIFI_ASK,
                    "Dafür hängt am Laser ein kleiner Zusatzrechner (Raspberry Pi), und der PC spricht über das "
                    "WLAN mit ihm. Alles, was du gerade eingerichtet hast, bleibt gültig.")
        self.mode_usb = QRadioButton("Nein, per USB reicht mir")
        self.mode_wifi = QRadioButton("Ja, über einen Raspberry Pi")
        self.mode_usb.setChecked(True)
        v.addWidget(self.mode_usb)
        v.addWidget(self.mode_wifi)
        self.mode_usb.toggled.connect(lambda _on: self._mode_changed())
        self.wifi_box = QWidget()
        wf = QVBoxLayout(self.wifi_box)
        wf.setContentsMargins(0, 8, 0, 0)
        wf.setSpacing(10)
        wf.addWidget(_label(t("pi.setup.hardware")))
        row = QHBoxLayout()
        self.b_pi_setup = QPushButton("1. Raspberry Pi einrichten …")
        self.b_pi_setup.setToolTip("Schreibt die SD-Karte und richtet den Pi als AxolBeam-Pi ein.")
        self.b_pi_setup.clicked.connect(self.open_pi_setup)
        self.b_pi_pair = QPushButton("2. Pi koppeln …")
        self.b_pi_pair.setToolTip("Sucht den eingerichteten Pi im Netzwerk und koppelt ihn mit dem 6-stelligen Code.")
        self.b_pi_pair.clicked.connect(self.open_pi_pair)
        row.addWidget(self.b_pi_setup)
        row.addWidget(self.b_pi_pair)
        row.addStretch(1)
        wf.addLayout(row)
        self.wifi_box.setVisible(False)
        v.addWidget(self.wifi_box)

    def _enter_wifi(self) -> None:
        pi = type(self.driver()).__name__ == "RemoteDriver"
        if self.driver() is None:
            from .texts import t
            self.wifi_intro.setText(t("setup.wifi.offline"))
        else:
            self.wifi_intro.setText("Dein Laser läuft schon kabellos über den Raspberry Pi. Hier ist nichts mehr zu "
                                    "tun." if pi else WIFI_ASK)
        off = self.driver() is None
        for w in (self.mode_usb, self.mode_wifi):
            w.setVisible(not pi and not off)
        self.wifi_box.setVisible(not pi and not off and self.mode_wifi.isChecked())
        if pi:
            self.status["wifi"] = "done"

    def _mode_changed(self) -> None:
        wifi = self.mode_wifi.isChecked()
        self.wifi_box.setVisible(wifi)
        self.results["connection"] = "wifi" if wifi else "usb"

    def open_pi_setup(self):
        """Opens the existing Raspberry Pi assistant (like Laser-Werkzeuge, Raspberry Pi einrichten)."""
        if self.win is not None and hasattr(self.win, "pi_setup_wizard"):
            return self.win.pi_setup_wizard()
        from .pi_setup_ui import PiSetupWizard
        dlg = PiSetupWizard(self.win, self)
        self._pi_setup_dlg = dlg
        if not _no_prompts():
            dlg.exec()
        return dlg

    def open_pi_pair(self):
        """Opens the pairing dialog of the AxolBeam-Pi."""
        if self.win is not None and hasattr(self.win, "pi_pair_dialog"):
            return self.win.pi_pair_dialog()
        from .pi_ui import PiPairDialog
        dlg = PiPairDialog(self)
        self._pi_pair_dlg = dlg
        if not _no_prompts():
            dlg.exec()
        return dlg

    # ---- 1 connect
    def _page_connect(self, v) -> None:
        self._intro(v, "Willkommen! Wir richten deinen Laser in ein paar kurzen Schritten ein.",
                    "AxolBeam liest, was die Steuerung über sich weiß, und fragt nur, was fehlt. Der Kopf fährt nur, "
                    "wenn du auf einen Fahr-Knopf klickst; der rote STOP hält ihn jederzeit an. Dein Stand wird "
                    "gespeichert, du kannst das Fenster jederzeit schließen.")
        self.resume_box = QGroupBox("Weitermachen")
        rb = QHBoxLayout(self.resume_box)
        self.resume_label = _label("")
        rb.addWidget(self.resume_label, 1)

        self.b_resume = QPushButton()
        self.b_resume.clicked.connect(lambda: self.resume())
        rb.addWidget(self.b_resume)
        self.b_fresh = QPushButton("Von vorn beginnen")
        self.b_fresh.clicked.connect(self.start_fresh)
        rb.addWidget(self.b_fresh)
        self.b_new_device = QPushButton("Neues Gerät anlegen")
        self.b_new_device.clicked.connect(self.new_device)
        rb.addWidget(self.b_new_device)

        from .texts import bind
        self.who_box = QGroupBox()
        bind(self.who_box, "setup.who.title", "title")
        wb = QVBoxLayout(self.who_box)
        self.rb_new, self.rb_old = QRadioButton(), QRadioButton()
        bind(self.rb_new, "setup.who.new")
        wb.addWidget(self.rb_new)
        wb.addWidget(self.rb_old)
        self._who = QButtonGroup(self)
        self._who.addButton(self.rb_new)
        self._who.addButton(self.rb_old)
        self._who.buttonToggled.connect(lambda *_: self._who_changed())
        v.addWidget(self.who_box)
        v.addWidget(self.resume_box)
        self.resume_box.setVisible(False)
        self.conn_label = _label("")
        v.addWidget(self.conn_label)
        self.name_box = QGroupBox()
        bind(self.name_box, "setup.name.title", "title")
        nb = QHBoxLayout(self.name_box)
        self.dev_name = QLineEdit()
        self.dev_name.setMinimumHeight(34)
        bind(self.dev_name, "setup.name.hint", "placeholderText")
        self.dev_name.returnPressed.connect(lambda: self.create_named())     # "Weiter" does the same
        nb.addWidget(self.dev_name, 1)
        self.name_box.setVisible(False)
        v.addWidget(self.name_box)
        self._pending_found: dict | None = None
        row = QHBoxLayout()
        self.b_find = QPushButton(t("setup.search.device"))
        self.b_find.setMinimumHeight(40)
        self.b_find.setToolTip(t("setup.search.tip"))
        self.b_find.clicked.connect(self.find_laser)
        self.b_sim = QPushButton("Simulator (zum Ausprobieren)")
        self.b_sim.clicked.connect(lambda: self._found({"port": "sim", "firmware": "grbl"}))

        self.b_manual = QPushButton()
        self.b_manual.setVisible(False)
        self.b_read = QPushButton("Werte noch einmal lesen")
        self.b_read.setMinimumHeight(40)
        self.b_read.clicked.connect(self.read_values)
        self.b_read.setVisible(False)
        self.bottom.addWidget(self.b_find)
        self.b_find.setAutoDefault(False)
        self.b_find.setStyleSheet(self.MAIN_STYLE)
        self.b_find.hide()
        row.addWidget(self.b_read)
        row.addWidget(self.b_sim)
        row.addStretch(1)
        v.addLayout(row)

        self.find_state = _label("")
        self.find_state.setStyleSheet(_st(NOTE_STYLE))
        self.find_state.setVisible(False)
        v.addWidget(self.find_state)
        # what is known about this laser, and where it comes from (review F01)
        self.model_box = QWidget()
        ml = QVBoxLayout(self.model_box)
        ml.setContentsMargins(0, 0, 0, 0)
        self.model_title = _label()
        bind(self.model_title, "setup.model.title")
        ml.addWidget(self.model_title)
        self.model_pick = QComboBox()
        self.model_pick.setMaxVisibleItems(8)
        self.model_pick.currentIndexChanged.connect(self._choose_model)
        ml.addWidget(self.model_pick)
        self.model_note = NoticeLabel(kind="attention")
        ml.addWidget(self.model_note)
        self.model_info = QPushButton()
        self.model_info.setAutoDefault(False)
        bind(self.model_info, "reference.open")
        self.model_info.clicked.connect(self._reference_info)
        self.model_info.hide()
        self.area_editor = QWidget()
        row = QHBoxLayout(self.area_editor)
        row.setContentsMargins(0, 0, 0, 0)
        self.area_fields = (ExactSpin(), ExactSpin())
        self._area_source = None
        for field, key in zip(self.area_fields, ("setup.area.width", "setup.area.depth")):
            row.addWidget(_label(t(key), wrap=False))
            field.setDecimals(3)
            field.setSuffix(" mm")
            field.valueChanged.connect(self._area_edited)
            row.addWidget(field)
        row.addStretch()
        self.area_editor.hide()
        ml.addWidget(self.area_editor)
        ml.addWidget(self.model_info, 0, Qt.AlignLeft)
        self.model_box.hide()
        v.addWidget(self.model_box)
        self._model_matches = []
        self.card = FactCard()
        self.card.setVisible(False)
        v.addWidget(self.card)
        self.bed_box = QGroupBox("Wie groß ist die Arbeitsfläche?")
        bf = QVBoxLayout(self.bed_box)
        bf.addWidget(_label("Deine Steuerung meldet keine Größe. Miss mit dem Zollstock, wie weit der Kopf nach rechts "
                            "und nach hinten fahren kann."))
        br = QHBoxLayout()
        self.bed_w, self.bed_h = ExactSpin(), ExactSpin()
        for text, sb in (("Breite", self.bed_w), ("Tiefe", self.bed_h)):
            sb.setRange(0, 3000)
            sb.setDecimals(0)
            sb.setSuffix(" mm")
            sb.setSpecialValueText(tr("bitte eintragen"))
            sb.setMinimumWidth(150)
            sb.valueChanged.connect(self._bed_typed)
            br.addWidget(_label(text, wrap=False))
            br.addWidget(sb)
        br.addStretch(1)
        bf.addLayout(br)
        self.bed_box.setVisible(False)
        v.addWidget(self.bed_box)
        self.values_warn = _label("", style=WARN_STYLE)
        self.values_warn.setVisible(False)
        v.addWidget(self.values_warn)
        # everything technical behind one "i"
        self.details = QWidget()
        dv = QVBoxLayout(self.details)
        dv.setContentsMargins(0, 0, 0, 0)
        self.values_table = self._value_table(("Wert", "Gelesen", "Bedeutung"), 2)
        self.raw_table = self._value_table(("Nr.", "Bedeutung", "Wert"), 1)
        dv.addWidget(self.values_table)
        dv.addWidget(self.raw_table)
        self.details.setVisible(False)
        self.details_row = QWidget()
        ir = QHBoxLayout(self.details_row)
        ir.setContentsMargins(0, 0, 0, 0)

        self.b_details = QPushButton(t("setup.values.all"))
        self.b_details.setCheckable(True)
        self.b_details.setFlat(True)
        self.b_details.setStyleSheet("QPushButton { color: #8a93a0; text-decoration: underline; border: none; "
                                     "background: transparent; padding: 2px 0px; }")
        self.b_details.toggled.connect(self.details.setVisible)
        ir.addWidget(self.b_details)
        ir.addStretch(1)
        self.details_row.setVisible(False)
        v.addWidget(self.details_row)
        v.addWidget(self.details)
        if self.win is None:
            self.b_find.setVisible(False)
            self.b_sim.setVisible(False)

    @staticmethod
    def _value_table(heads: tuple, stretch: int) -> QTableWidget:
        t = QTableWidget(0, len(heads))
        t.setHorizontalHeaderLabels(list(heads))
        for c in range(len(heads)):
            t.horizontalHeader().setSectionResizeMode(c, QHeaderView.Stretch if c == stretch
                                                      else QHeaderView.ResizeToContents)
        t.verticalHeader().setVisible(False)
        t.setWordWrap(True)
        t.setMinimumHeight(200)
        return t

    # ---- 2 values
    # ---- 3 zero point
    def _page_origin(self, v) -> None:
        self.origin_intro = self._intro(v, ORIGIN_ASK,
                    "Bei der Homefahrt sucht der Kopf seine Endschalter und weiß danach genau, wo er steht. Im Bild: "
                    "Haus = Ecke der Homefahrt, weißer Kreis „0“ = Nullpunkt mit +X und +Y (gestrichelt, solange er "
                    "nur aus dem Geräteprofil stammt).")
        self.sketch = BedSketch()
        self.sketch.cornerPicked.connect(self._corner_picked)
        self._safety(v, "origin", home_bar=False)

        bar = HomeBar(self.run_homing, self.confirm_manual_zero)
        bar.button.setText("Homefahrt")
        bar.button.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.home_bars["origin"] = bar
        v.addWidget(bar)
        self.sketch.setMaximumHeight(440)
        v.addWidget(self.sketch, 4)
        self.b_home = bar.button
        self.b_manual_zero = bar.manual
        from PySide6.QtWidgets import QCheckBox
        from .texts import bind
        self.c_no_switches = QCheckBox()
        bind(self.c_no_switches, "setup.origin.no_switches")
        bind(self.c_no_switches, "setup.origin.no_switches.tip", "toolTip")
        self.c_no_switches.toggled.connect(lambda on: self.set_no_switches(on))
        self.c_no_switches.setVisible(False)
        v.addWidget(self.c_no_switches)

        self.b_shift_zero = QPushButton()
        bind(self.b_shift_zero, "setup.origin.shift")
        self.b_shift_zero.clicked.connect(lambda: self.shift_zero())
        self.b_shift_zero.setVisible(False)
        v.addWidget(self.b_shift_zero, 0, Qt.AlignLeft)
        self.home_question = _label("")
        v.addWidget(self.home_question)
        # only when the click contradicts what the controller says (review F06)
        self.corner_ask = QWidget()
        cr = QHBoxLayout(self.corner_ask)
        cr.setContentsMargins(0, 0, 0, 0)
        self.b_corner_yes = QPushButton("Ja, der Kopf steht dort")
        self.b_corner_yes.clicked.connect(self.corner_confirmed)
        self.b_corner_no = QPushButton("Nein, andere Ecke anklicken")
        self.b_corner_no.clicked.connect(self._ask_home_corner)
        cr.addWidget(self.b_corner_yes)
        cr.addWidget(self.b_corner_no)
        cr.addStretch(1)


        self.b_suggest_yes = QPushButton()
        bind(self.b_suggest_yes, "setup.origin.suggest.yes")
        self.b_suggest_yes.setMinimumHeight(36)
        self.b_suggest_yes.clicked.connect(lambda: self.suggest_confirmed())
        self.b_suggest_yes.setVisible(False)
        v.addWidget(self.b_suggest_yes, 0, Qt.AlignLeft)
        self.corner_ask.setVisible(False)
        v.addWidget(self.corner_ask)
        self.manual_zero_label = _label("")
        self.manual_zero_label.setVisible(False)
        v.addWidget(self.manual_zero_label)
        self.b_origin_restart = QPushButton("Ecke neu bestimmen")
        self.b_origin_restart.clicked.connect(self.origin_restart)
        self.b_origin_restart.setVisible(False)
        v.addWidget(self.b_origin_restart, 0, Qt.AlignLeft)
        self._home_pick = False
        self._origin_asking = False

    # ---- 4 area and speed: one automatic test
    def _page_autotest(self, v) -> None:
        # before the test a moving picture shows what will happen (width, depth, speed); once the test runs, the
        # live drawing with the measured area takes its place (page list F1: the still picture said nothing)
        self.auto_pic = StepAnim("travel")
        self.auto_sketch = AutoSketch()
        live_state = self.auto_sketch.show_state

        def show_state(*a, **k):
            live_state(*a, **k)
            self._auto_pic_sync()
        self.auto_sketch.show_state = show_state
        self._auto_pic_sync()
        self._intro(v, t("setup.auto.intro"),
                    "Nach der Homefahrt misst AxolBeam die Schaltpunkte. X und Y fahren getrennt, zuerst langsam, "
                    "dann in Stufen. Nach jeder Fahrt wird dieselbe Achse geprüft. Ohne vollständige Messung "
                    "gibt es keine Empfehlung. Der Laser bleibt aus.")
        self.auto_hint = _label("")
        v.addWidget(self.auto_hint)
        self._safety(v, "autotest", home_bar=False)
        self.auto_pic.setMaximumHeight(400)
        v.addWidget(self.auto_pic, 4)
        v.addWidget(self.auto_sketch)
        row = QHBoxLayout()
        self.b_auto_start = FreshButton("Test starten")
        self.b_auto_start.setMinimumHeight(40)
        self.b_auto_start.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.b_auto_start.clicked.connect(lambda: self.auto_start())
        row.addWidget(self.b_auto_start)
        row.addStretch(1)
        v.addLayout(row)
        self.auto_watch = NoticeLabel(t("guide.stop"), kind="attention")
        self.auto_watch.setVisible(False)
        v.addWidget(self.auto_watch)
        self.auto_status = _label("")
        v.addWidget(self.auto_status)
        # paused (after a STOP, or the head must be pushed back by hand)
        self.auto_pause = QWidget()
        pv = QVBoxLayout(self.auto_pause)
        pv.setContentsMargins(0, 0, 0, 0)
        self.auto_pause_text = _label("", style=NOTE_STYLE)
        pv.addWidget(self.auto_pause_text)
        pr = QHBoxLayout()
        self.b_auto_resume = FreshButton("Vorsichtig weiter testen")
        self.b_auto_resume.clicked.connect(self.auto_resume)
        self.b_auto_manual = FreshButton("Erledigt – weiter")
        self.b_auto_manual.clicked.connect(self.auto_manual_done)
        self.b_auto_abort = QPushButton("Test beenden")
        from .number_field import at_once
        at_once(self.b_auto_abort).clicked.connect(self.auto_abort)
        for b in (self.b_auto_resume, self.b_auto_manual, self.b_auto_abort):
            pr.addWidget(b)
        pr.addStretch(1)
        pv.addLayout(pr)
        self.auto_pause.setVisible(False)
        v.addWidget(self.auto_pause)
        from .setup_wizard_parts import TrafficLight
        self.auto_light = TrafficLight()
        v.addWidget(self.auto_light)
        self.auto_details = info_box()                  # behind the "i": values, no notice
        self.auto_details.setVisible(False)
        v.addWidget(self.auto_details)
        self.page_info.setdefault("autotest", []).append(self.auto_details)
        self.auto_result = _label("")
        self.auto_result.setVisible(False)
        v.addWidget(self.auto_result)
        # the one question at the end
        self.auto_ask = QWidget()
        av = QVBoxLayout(self.auto_ask)
        av.setContentsMargins(0, 0, 0, 0)
        av.addWidget(_label("War etwas auffällig, zum Beispiel ein Rattern oder Anstoßen? Dann teste vorsichtiger. Sonst "
                            "einfach „Weiter“, das Ergebnis wird gespeichert."))
        ar = QHBoxLayout()
        self.b_auto_no = FreshButton("Vorsichtiger testen")
        self.b_auto_no.clicked.connect(lambda: self.auto_answer(False))
        ar.addWidget(self.b_auto_no)
        ar.addStretch(1)
        av.addLayout(ar)
        self.auto_ask.setVisible(False)
        v.addWidget(self.auto_ask)
        self.apply_done = _label("")
        self.apply_done.setVisible(False)
        v.addWidget(self.apply_done)
        self.apply_notes = _label("")
        self.apply_notes.setVisible(False)
        v.addWidget(self.apply_notes)
        self._auto_ref = None
        self._auto_res = None
        self._auto_careful = 0
        self._auto_state = "idle"

    # ---- 7 Z
    def _page_z(self, v) -> None:
        self.z_kind_intro = self._intro(v, "Wie stellst du bei deinem Laser den Fokus ein, also den Abstand zwischen "
                    "Laserkopf und Material?",
                    "Nur mit dem richtigen Abstand wird der Laserpunkt klein und die Linie fein. Manche Laser haben dafür "
                    "einen Motor. Viele Steuerungen melden eine Höhenachse, auch wenn gar kein Motor da ist; deshalb "
                    "fragt AxolBeam dich.")
        self.z_kind_intro.setText(t("focus.route_title"))
        self.route_group = QButtonGroup(self)
        self.route_buttons = {}
        self.focus_group = QButtonGroup(self)
        self.focus_buttons = {}
        for route in ("auto", "motor", "manual", "unknown"):
            button = QRadioButton(t("focus.route." + route))
            self.route_buttons[route] = button
            self.route_group.addButton(button)
            if route in ("manual", "unknown"):
                self.focus_buttons[route] = button
                button.clicked.connect(lambda _=False, k=route: self.set_focus(k))
            else:
                button.clicked.connect(lambda _=False, k=route: self._select_route(k))
            v.addWidget(button)
        self.axis_title = _label(t("focus.axis_title"), bold=True)
        v.addWidget(self.axis_title)
        axis_row = QHBoxLayout()
        for key in ("head", "table"):
            b = QRadioButton(t("focus.axis." + key))
            b.clicked.connect(lambda _=False, k=key: self.set_focus(k))
            self.focus_group.addButton(b)
            self.focus_buttons[key] = b
            axis_row.addWidget(b)
        axis_row.addStretch()
        v.addLayout(axis_row)
        self.focus_firmware = NoticeLabel(kind="attention")
        v.addWidget(self.focus_firmware)
        self.focus_note = NoticeLabel(kind="attention")
        v.addWidget(self.focus_note)
        self.z_box = QWidget()
        zv = QVBoxLayout(self.z_box)
        zv.setContentsMargins(0, 0, 0, 0)
        zv.setSpacing(10)

        self._safety(v, "z")
        self.z_intro = self._intro(zv, Z_ASK["head"],
                    "Diese Achse darf nicht einzeln ihre Ausgangsposition suchen: Bei manchen Steuerungen setzt das alle "
                    "Achsen auf 0. AxolBeam macht deshalb immer die ganze Homefahrt.")
        self.z_intro.setStyleSheet(notice_style("attention"))
        self.b_z_test = FreshButton(t("guide.test"))
        self.b_z_test.setMinimumHeight(38)
        self.b_z_test.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.b_z_test.clicked.connect(self.z_test)
        zv.addWidget(self.b_z_test, 0, Qt.AlignLeft)
        self.z_question = _label("")
        zv.addWidget(self.z_question)
        qr = QHBoxLayout()
        self.b_z_right = FreshButton(t("guide.near"))
        self.b_z_wrong = FreshButton(t("guide.far"))
        self.b_z_right.clicked.connect(lambda: self.z_answer(True))
        self.b_z_wrong.clicked.connect(lambda: self.z_answer(False))
        self.b_z_unsure = FreshButton(t("guide.repeat"))
        self.b_z_unsure.clicked.connect(self.z_unsure)
        for b in (self.b_z_right, self.b_z_wrong, self.b_z_unsure):
            b.setVisible(False)
            qr.addWidget(b)
        qr.addStretch(1)
        zv.addLayout(qr)
        self.z_box.setVisible(False)
        v.addWidget(self.z_box)

        from .focus_anim import FocusAnim
        self.focus_box = QWidget()
        fv = QVBoxLayout(self.focus_box)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(8)
        self.method_title = _label(t("focus.how"), bold=True)
        fv.addWidget(self.method_title)
        self.method_group = QButtonGroup(self)
        self.method_buttons = {}
        for key in ("probe", "internal", "spacer", "fixed", "optical", "later"):
            b = QRadioButton(t("guide.method." + key))
            self.method_buttons[key] = b
            self.method_group.addButton(b)
            b.clicked.connect(lambda _=False, k=key: self._method_changed(k))
            fv.addWidget(b)
        self.macro_hint = NoticeLabel(kind="attention")
        self.macro_hint.setText(t("focus.macro_hint"))
        fv.addWidget(self.macro_hint)
        self.probe_details = QRadioButton(t("focus.use_known"))
        self.probe_details.clicked.connect(self._probe_details_changed)
        from PySide6.QtWidgets import QPlainTextEdit
        options = QHBoxLayout()
        self.macro_option = QRadioButton(t("focus.macro"))
        self.macro_option.clicked.connect(self._macro_selected)
        self.manual_option = QRadioButton(t("focus.manual_later"))
        self.manual_option.clicked.connect(lambda: self._probe_details_changed(False))
        self.probe_options = QButtonGroup(self)
        for option in (self.macro_option, self.probe_details, self.manual_option):
            self.probe_options.addButton(option)
            options.addWidget(option)
        options.addStretch()
        fv.addLayout(options)
        self.macro_file = QPushButton(t("focus.file"))
        self.macro_file.setAutoDefault(False)
        self.macro_file.clicked.connect(self._load_macro_file)
        self.macro_list = QComboBox()
        self.macro_list.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.macro_list.activated.connect(self._pick_macro)
        file_row = QHBoxLayout()
        file_row.addWidget(self.macro_file)
        file_row.addWidget(self.macro_list, 1)
        fv.addLayout(file_row)
        self.probe_more = QPushButton(t("focus.more"))
        self.probe_more.setCheckable(True)
        self.probe_more.setAutoDefault(False)
        self.probe_more.toggled.connect(self._probe_technical)
        fv.addWidget(self.probe_more, 0, Qt.AlignLeft)
        self.raw_probe = _label()
        fv.addWidget(self.raw_probe)
        self.cut_summary = QLabel()
        self.cut_summary.setWordWrap(True)
        self.cut_summary.hide()
        fv.addWidget(self.cut_summary)
        self.macro_text = QPlainTextEdit()
        self.macro_text.setPlaceholderText(t("focus.paste"))
        self.macro_text.setFixedHeight(max(105, self.macro_text.fontMetrics().lineSpacing() * 5 + 14))
        self.macro_text.textChanged.connect(self._macro_changed)
        fv.addWidget(self.macro_text)
        self.focus_anim = FocusAnim("spacer")
        self.focus_row = QHBoxLayout()          # beside the picture: the arrows, once dots are burnt (_dot_ways)
        self.focus_row.addWidget(self.focus_anim, 0, Qt.AlignLeft | Qt.AlignTop)
        self.focus_row.addStretch(1)
        fv.addLayout(self.focus_row)
        self.focus_pad = None
        self.focus_text = NoticeLabel(kind="attention")
        fv.addWidget(self.focus_text)


        self.focus_read = NoticeLabel(kind="attention")
        fv.addWidget(self.focus_read)
        hr = QHBoxLayout()
        self.focus_value_label = QLabel(t("focus.extra"))
        self.focus_value = ExactSpin()
        self.focus_value.setDecimals(2)
        self.focus_value.setSpecialValueText(t("focus.missing"))
        self.focus_value.setSingleStep(0.1)
        self.focus_value.setSuffix(" mm")
        self.focus_value.setToolTip(t("focus.extra.tip"))
        self.focus_value.valueChanged.connect(self._focus_value_changed)
        hr.addWidget(self.focus_value_label)
        hr.addWidget(self.focus_value)
        hr.addStretch(1)
        fv.addLayout(hr)
        self.b_lift_help = QPushButton(t("focus.explain"))
        self.b_lift_help.setAutoDefault(False)
        self.b_lift_help.setCheckable(True)
        self.b_lift_help.clicked.connect(self._lift_help)
        hr.insertWidget(1, self.b_lift_help)
        self.lift_demo = FocusAnim("extra")
        self.lift_demo.setMaximumHeight(190)
        self.lift_demo.hide()
        fv.addWidget(self.lift_demo)
        dr = QHBoxLayout()
        self.dot_power_label = _label(t("focus.dot.power"), wrap=False)
        self.dot_power = ExactSpin()            # its own, the Fire button of the main window keeps its value
        self.dot_power.setRange(0, 100)
        self.dot_power.setDecimals(2)
        self.dot_power.setSuffix(" %")
        self.dot_power.setValue(0.5)            # as Fire begins; the last one used here comes back (_dot_ways)
        dr.addWidget(self.dot_power_label)
        dr.addWidget(self.dot_power)
        self.b_dot = FreshButton(t("focus.dot.fire"))       # one press, one dot: no held key, no double click
        self.b_dot.setToolTip(t("focus.dot.tip"))
        self.b_dot.clicked.connect(self.focus_dot)
        self.b_dot_up = FreshButton(t("focus.dot.up"))
        self.b_dot_down = FreshButton(t("focus.dot.down"))
        self.b_dot_up.clicked.connect(lambda: self.focus_nudge(+1))
        self.b_dot_down.clicked.connect(lambda: self.focus_nudge(-1))
        dr.addWidget(self.b_dot)
        self.dot_note = HandNote(self.b_dot)
        dr.addWidget(self.dot_note)
        dr.addStretch(1)
        fv.addLayout(dr)
        hd = QHBoxLayout()                      # a row of its own: all of it in one would not fit the small window
        for b in (self.b_dot_up, self.b_dot_down):
            hd.addWidget(b)
        hd.addStretch(1)
        fv.addLayout(hd)


        self.focus_box.setVisible(False)
        v.addWidget(self.focus_box)
        self._focus_edited = False
        self._z_view = None                     # a part of the page chosen with "Zurück" (else the open one)
        self._z_last = None
        self._z_pending = False                 # 1 mm away from the start, the answer is missing
        self._z_return = False
        self._z_after = ("", OK_STYLE)

    # ---- 8 cameras: guided, one task per step
    def _page_cameras(self, v) -> None:
        # step 1: every camera live, one click says which is which
        self.model_camera_hint = NoticeLabel(kind="attention")
        self.model_camera_hint.hide()
        v.addWidget(self.model_camera_hint)
        self.assign = CameraAssign([], self._find_cameras)
        self.assign.changed.connect(self._cams_changed)
        v.addWidget(self.assign)
        # then per camera one task after the other, built in _build_cam_tasks
        self.cam_box = QWidget()
        self.cam_layout = QVBoxLayout(self.cam_box)
        self.cam_layout.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.cam_box, 1)
        self._safety(v, "cameras")              # checklist only on the camera steps that move the head
        self.cam_calls: list[tuple[str, str]] = []
        self.cam_tasks: list[tuple[str, object]] = [("which", None)]
        self.cam_task_widgets: dict = {}
        self.cam_action_ui: dict = {}
        self.cam_buttons: dict = {}
        self.cam_i = 0

    # ---- 8b head camera offset
    def _page_headcal(self, v) -> None:
        v.setSpacing(3)  # keep the picture and the full checklist together on short displays
        self._hc_texts = (t("setup.hc.goal"),
                          "AxolBeam brennt zwei kleine Kreuze, fährt die Kamera darüber, macht ein Foto und rechnet den "
                          "Abstand aus. Vor dem Brennen fragt es noch einmal nach.")
        self._hc_summary = self._hc_review = False
        self.hc_result_space = QWidget()
        self.hc_result_space.hide()
        v.addWidget(self.hc_result_space, 1)
        self.hc_intro = self._intro(v, *self._hc_texts)
        self.b_review = QPushButton(t("setup.hc.review"))
        self.b_review.setAutoDefault(False)
        self.b_review.clicked.connect(self._review_camera)
        v.addWidget(self.b_review, 0, Qt.AlignLeft)
        self.b_review.hide()
        self.hc_board = BoardPicture()              # the way over the marks of the burnt board (BoardPage)
        self.hc_board.hide()
        self.hc_see = RowView()                     # beside it what the head camera sees on the way
        self.hc_see.hide()
        way = QHBoxLayout()
        way.addWidget(self.hc_board, 3)
        way.addWidget(self.hc_see, 2)
        v.addLayout(way)
        self.hc_meet = StepAnim("headmeet")         # and what it is good for, until the row runs
        self.hc_meet.hide()
        self.hc_meet.setMaximumHeight(370)
        v.addWidget(self.hc_meet, 4)
        self.hc_steps = BigSteps(("Kreuze brennen", "Darüberfahren", "Foto"))
        v.addWidget(self.hc_steps)
        self.hc_pic = StepAnim("headcal")
        self.hc_pic.setMaximumHeight(370)
        v.addWidget(self.hc_pic, 4)
        self._safety(v, "headcal")
        self._build_crosses(v)

        self.hc_values = BurnValues(self.win)
        self.hc_values.for_device(self.profile)
        self.hc_values.cap(self.reported_top())
        v.addWidget(self.hc_values)
        self.b_hc = FreshButton()                   # it burns and drives: only a press of its own counts
        self.b_hc.setMinimumHeight(38)
        self.b_hc.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.b_hc.clicked.connect(self.headcal_run)
        self.b_hc_photo = QPushButton(t("headcal.photo.again"))      # small, beside the one main button
        self.b_hc_photo.setFlat(True)
        self.b_hc_photo.clicked.connect(self.headcal_photo_again)
        self.b_hc_photo.hide()
        v.addWidget(self.b_hc_photo, 0, Qt.AlignLeft)
        self.b_hc_other = QPushButton("")
        self.b_hc_other.setFlat(True)
        self.b_hc_other.clicked.connect(lambda: self.other_way())
        self.b_hc_other.hide()
        v.addWidget(self.b_hc_other, 0, Qt.AlignLeft)
        self.hc_why = _label("")
        self.hc_why.setStyleSheet(_st(NOTE_STYLE))
        v.addWidget(self.hc_why)
        self._hc_ask = False                        # burnt: are both visible? Else the values can be changed first
        self.hc_ask = QWidget()
        ar = QHBoxLayout(self.hc_ask)
        ar.setContentsMargins(0, 0, 0, 0)
        self.b_hc_seen = QPushButton(t("headcal.both.seen"))
        self.b_hc_seen.setMinimumHeight(38)
        self.b_hc_seen.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.b_hc_seen.clicked.connect(self.headcal_seen)
        self.b_hc_again = QPushButton(t("align.mark.again"))
        self.b_hc_again.setMinimumHeight(38)
        self.b_hc_again.clicked.connect(self.headcal_again)
        ar.addWidget(self.b_hc_again)
        ar.addStretch(1)
        v.addWidget(self.hc_ask)
        self.hc_result = _label("")
        v.addWidget(self.hc_result)
        # the photo with a ring on each cross: a look shows whether they sit right, a click puts them right
        from .camera_panel import ClickView
        self.hc_view = ClickView()
        self.hc_view.setMinimumSize(360, 340)
        self.hc_view.setToolTip(t("headcal.photo.tip"))
        self.hc_view.clicked.connect(self.headcal_click)
        self.hc_view.hide()
        v.addWidget(self.hc_view, 1)
        self._hc_homes = False                      # the page asks for the zero run
        self.hc_draft = self.hc_shot_cam = None     # measured but not taken over; the camera of the photo
        self.hc_shot, self.hc_marks = None, []      # (size, head position, cross A, cross B) of the photo; pixels of A, B
        self.hc_cal = None
        self.hc_job = JobWatch(self)
        self.hc_job.progress.connect(lambda p: self._hc_say(t("headcal.both.burning", pct=p)))
        self.hc_job.ended.connect(self._headcal_burnt)

    # ---- 9 scan offset
    def _page_scan(self, v) -> None:
        self.scan_intro = self._intro(
            v, t("setup.scan.intro"),
            "AxolBeam brennt ein kleines Testmuster mit einem Feld je Tempo. In jedem Feld wird gemessen, wie weit "
            "die Rückzeilen neben den Hinzeilen liegen. Daraus entsteht eine Korrektur für jedes Tempo.")
        self.scan_state = _label("")
        self.scan_state.hide()
        v.addWidget(self.scan_state)
        self.scan_why = _label("", style=notice_style("attention"))
        v.addWidget(self.scan_why)
        self.scan_check = self._safety(v, "scan")
        self.scan_active = QWidget()
        ar = QHBoxLayout(self.scan_active)
        ar.setContentsMargins(0, 0, 0, 0)
        ar.addWidget(_label("In deinem Gerät ist schon eine Korrektur eingeschaltet."), 1)
        self.b_scan_off = QPushButton("Korrektur ausschalten")
        from .number_field import at_once
        at_once(self.b_scan_off).clicked.connect(self.scan_switch_off)
        ar.addWidget(self.b_scan_off)
        v.addWidget(self.scan_active)
        self.scan_steps = BigSteps(("Testmuster brennen", "Messen"))
        v.addWidget(self.scan_steps)
        self.scan_pic = StepAnim("scan")
        self.scan_pic.setMinimumHeight(120)
        self.scan_pic.setMaximumHeight(350)
        v.addWidget(self.scan_pic, 4)
        self.scan_list = _label("")
        v.addWidget(self.scan_list)
        pr = QHBoxLayout()
        self.scan_power = ExactSpin()
        self.scan_power.setRange(1, 100)
        self.scan_power.setDecimals(2)
        self.scan_power.setValue(20)
        self.scan_power.setSuffix(" %")
        self.scan_power.setToolTip("So stark, dass auf deinem Probestück deutliche Linien entstehen.")
        pr.addWidget(_label(t("scan.power.label"), wrap=False))
        pr.addWidget(self.scan_power)
        pr.addStretch(1)
        self.scan_power_row = QWidget()
        prv = QVBoxLayout(self.scan_power_row)
        prv.setContentsMargins(0, 0, 0, 0)
        prv.addLayout(pr)
        self.scan_power_hint = _label(t("scan.power.hint"))
        self.scan_power_hint.setStyleSheet(notice_style("attention"))
        prv.addWidget(self.scan_power_hint)
        pr.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.scan_power_row)
        self.b_scan_burn = FreshButton("Testmuster brennen")
        self.b_scan_burn.setMinimumHeight(38)
        self.b_scan_burn.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.b_scan_burn.clicked.connect(self.scan_run)
        sr = QHBoxLayout()
        sr.addWidget(self.b_scan_burn)
        self.b_scan_new = FreshButton("Neues Testmuster brennen")
        self.b_scan_new.setMinimumHeight(38)
        self.b_scan_new.clicked.connect(self.scan_pattern)
        self.b_scan_new.setVisible(False)
        sr.addWidget(self.b_scan_new)
        sr.addStretch(1)
        v.addLayout(sr)
        self._scan_power_kept = None
        self._scan_tried = False                # the camera looked at this pattern and could read nothing
        # without a head camera: one value per speed, read with a loupe; empty = not measured (review F18)
        self.scan_hand = QWidget()
        hv = QVBoxLayout(self.scan_hand)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.addWidget(_label("Schau dir jedes Feld mit einer Lupe an: Wie weit liegen die Rückzeilen neben den Hinzeilen? Nach "
                            "rechts ist plus, nach links ist minus. Was du nicht messen kannst, lässt du leer."))
        self.scan_grid = QGridLayout()
        self.scan_grid.setHorizontalSpacing(14)
        self.scan_grid.setColumnStretch(2, 1)
        hv.addLayout(self.scan_grid)
        v.addWidget(self.scan_hand)
        self.scan_spins: list[QDoubleSpinBox] = []
        self.scan_speeds: list[float] = []
        self.scan_done = _label("")
        v.addWidget(self.scan_done)
        self.scan_job = JobWatch(self)
        self.scan_job.progress.connect(lambda p: self._scan_say(f"Das Testmuster wird gebrannt … {p} %"))
        self.scan_job.ended.connect(self._scan_burnt)

    # ---- 10 summary
    def _page_summary(self, v) -> None:
        self.summary_head = _label("", bold=True)
        v.addWidget(self.summary_head)
        self.summary = FactCard()
        v.addWidget(self.summary)
        # one button to the first open point: the list alone was not clickable (page list S2)
        self.b_summary_open = QPushButton("")
        self.b_summary_open.setMinimumHeight(38)
        self.b_summary_open.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.b_summary_open.clicked.connect(lambda: self.go_to(self._summary_first_open) if self._summary_first_open else None)
        self.b_summary_open.setVisible(False)
        self._summary_first_open = ""
        v.addWidget(self.b_summary_open, 0, Qt.AlignLeft)
        self.summary_note = _label("")
        v.addWidget(self.summary_note)

    # ------------------------------------------------------------ safety on the page (checklist, homing)
    def _safety(self, v, key: str, checklist: bool = True, home_bar: bool = True) -> ChecklistBox | None:
        """The inline checklist (S6) and the "Homefahrt jetzt" bar of a moving page."""
        if checklist:
            box = ChecklistBox(sw.CHECKLIST)
            box.changed.connect(self._checklist_changed)
            box.setVisible(False)
            box.setProperty("page_key", key)
            self.checklists.append(box)
            v.addWidget(box)
        if home_bar:
            bar = HomeBar(self.home_now, self.confirm_manual_zero)
            self.home_bars[key] = bar
            v.addWidget(bar)
        return box if checklist else None

    def checklist_needed(self) -> bool:
        return sw.needs_checklist(self.is_simulator()) and not self._checked

    def _checklist_changed(self, on: bool) -> None:
        self._checked = bool(on)
        self._update_safety()
        if self.current_key() == "headcal" and not self.burning() and not self.moving:
            self._enter_headcal()               # its arrows come with the last tick, and go without it

    def tick_checklist(self, on: bool = True) -> None:
        """Tick (or untick) every item, as clicks would (also for tests)."""
        for b in self.checklists[:1]:
            for it in b.items:
                if it.isChecked() != on:
                    it.click()

    def position_problem(self) -> str:
        """Why X/Y moves must wait for a zero run / the head in the corner ("" = position known)."""
        d = self.driver()
        if d is None:
            return ""
        return sw.position_known(d, self.homing())

    def _link_went(self, on: bool) -> None:
        """The line was cut while the assistant was open and nothing moved: the page still said "connected"."""
        if on or self._closing or not self.isVisible() or self.driver() is not None:
            return
        self._update_safety()
        if self.current_key() == "connect" and not self.moving:
            self._enter_connect()

    def _update_safety(self) -> None:
        d = self.driver()
        need = sw.needs_checklist(self.is_simulator()) and d is not None
        for b in self.checklists:

            b.setVisible(need and (b.property("page_key") != "cameras" or self.cam_moves())
                         and (b.property("page_key") != "z" or self._z_phase() == "dir")
                         and not (b.property("page_key") == "headcal" and self._hc_summary))
            if b.all_checked() != self._checked:
                b.set_all(self._checked)
        self._dot_lock()
        why = self.position_problem()
        homing = self.homing()
        lost = d is None and getattr(self.win, "_link_gone", False) is True
        if (self.state_note.text() == t("hint.lost.beam")) != (getattr(self.win, "_beam_unknown", False) is True):
            self._next_label()                   # the danger came or went by itself, without a click here
        for key, bar in self.home_bars.items():
            if key == "autotest" and getattr(self, "_auto_state", "idle") in ("running", "paused"):
                show = False                     # the test homes by itself
            elif key == "origin":
                # the zero point page: its own button until the corner is clicked (also when homed elsewhere)
                show = d is not None and not self._origin_asking and "origin" not in self.results
            else:
                show = (bool(why) and d is not None or lost) and (key != "z" or (self.has_z() and self._z_phase() == "dir" and not self._z_pending)) and (
                    key != "cameras" or self.cam_moves())
            # emergency stop (B8, B9): not connected, or connected and nothing read yet. Then nobody knows whether this
            # laser homes by itself, and the sentence "head by hand into the corner" would be wrong. Only the sentence
            # changes, the buttons stay as they are (a controller without $22 is confirmed by hand)
            unread = key != "origin" and (lost or not self.homing_known())
            show = show and not (key == "headcal" and self._hc_summary)
            led = key == "headcal"              # there the one main button of the page does it
            show = show and not (led and self.homing_known() and not lost)
            bar.setVisible(show)
            bar.action = None if not show or lost or led else bar.button if homing else bar.manual
            for button in (bar.button, bar.manual):
                if button.parent() is bar:
                    button.setVisible(button is bar.action)
            bar.button.setEnabled(not self.moving and not self.checklist_needed())
            bar.manual.setEnabled(not self.moving)
            if key == "origin":
                bar.text.setText(self.origin_bar_text())
            elif unread:
                bar.text.setText(t("hint.lost.beam" if lost and getattr(self.win, "_beam_unknown", False) is True
                                   else "setup.estop.how"))
            else:
                bar.text.setText("Der Laser weiß noch nicht, wo der Kopf steht. Bitte zuerst die Homefahrt."
                                 if homing else "Bitte den Kopf von Hand in die Nullpunkt-Ecke schieben "
                                                "(Maschine dabei aus), dann bestätigen.")
            if not show:
                bar.highlight(False)
        if hasattr(self, "b_auto_start"):
            self._auto_buttons()
        if hasattr(self, "scan_done") and self.current_key() == "scan":
            self._scan_refresh()                # the last tick unlocks the burn button (it stayed grey until now)
        elif hasattr(self, "scan_done") and self.current_key() == "headcal":
            if self._hc_summary:
                return
            if not self.moving and not self.burning() and (self._hc_task() in ("home", "corner")) != self._hc_homes:
                self._enter_headcal()           # the zero run is the next step, or it is done
            else:
                self._hc_lock()
        if hasattr(self, "b_scan_burn") and self.current_key() in self.home_bars:
            self._place_buttons(self.current_key())

    def home_now(self) -> bool:
        """"Homefahrt jetzt" on any page: the zero run (the click is the confirmation, the checklist comes first)."""
        if self.moving:
            return False
        if self.win is not None and hasattr(self.win, "invalidate_bed"):
            try:
                self.win.invalidate_bed("Homing")
            except Exception:  # noqa: BLE001
                pass
        ok = self.run_step(sw.Step("home", "Homefahrt", [], ""), self._homed_any)
        self._update_safety()
        return ok

    def _homed_any(self, stopped: bool) -> None:
        if not stopped:
            self.results["homed"] = True
        self.drop_spots()
        self._update_safety()

    # ------------------------------------------------------------ helpers
    def driver(self):
        if self._driver is not None:
            return self._driver if getattr(self._driver, "connected", True) else None
        if self.win is not None:
            d = getattr(self.win.bridge, "drv", None)
            if d is not None and d.connected:
                from . import trace as _trace
                _trace.attach_driver(d)         # commands and answers of the controller go to the record
                return d
        return None

    def is_simulator(self) -> bool:
        if self._simulator is not None:
            return bool(self._simulator)
        if self._driver is not None:
            return type(getattr(self._driver, "transport", None)).__name__ == "SimTransport" \
                or bool(getattr(self._driver, "simulated", False))
        if self.win is not None:
            return not self.win.bridge.is_real
        return False

    def bed(self) -> tuple[float, float]:
        """The travel as the controller reports it ($130/$131), else as typed in; the profile only for the
        drawings (moves ask bed_known() first, review F01)."""
        if self._bed_reported():
            return self._reviewed_area() or self._reported_area()
        typed = self.results.get("user_bed")
        if typed:
            return float(typed[0]), float(typed[1])
        return float(self.profile.width), float(self.profile.height)

    def _reported_area(self):
        return float(self.settings[130]), float(self.settings[131])

    def _area_conflict(self):
        model = self._selected_model()
        if not (model and model.area and self._bed_reported()):
            return None
        nominal = tuple(float(part) for part in model.area.split("×"))
        actual = self._reported_area()
        if nominal != actual:
            return [self.profile.model_id, model.area, *actual]

    def _reviewed_area(self):
        review = getattr(self.profile, "area_review", None)
        if not isinstance(review, dict) or not review.get("source") or review["source"] != self._area_conflict():
            return None
        size = review.get("size")
        if isinstance(size, list) and len(size) == 2 and all(
                type(v) in (float, int) and 0 < v <= limit for v, limit in zip(size, self._reported_area())):
            return tuple(size)

    def _area_pending(self):
        if not self._area_conflict() or self.driver() is None or self.new_mode():
            return False
        return self._reviewed_area() != tuple(field.value() for field in self.area_fields)

    def _area_edited(self):
        self._model_details()
        self._next_label()

    def _confirm_area(self):
        source = self._area_conflict()
        if source != self._area_source or self.identity_open():
            self._fill_card()
            return
        size = [field.value() for field in self.area_fields]
        if not all(0 < v <= limit for v, limit in zip(size, self._reported_area())):
            return
        p = self.profile
        previous = p.area_review, p.width, p.height
        p.area_review = {"source": source, "size": size}
        p.width, p.height = size
        if not self._save_profile():
            p.area_review, p.width, p.height = previous
            return
        self.sketch.set_size(*size)
        self._fill_card()
        self._next_label()

    def _bed_reported(self) -> bool:
        return all(0 < (self.settings.get(k) or 0) < math.inf for k in (130, 131))

    def bed_known(self) -> bool:
        """Size of the work area known for THIS laser (reported or typed in), not borrowed from a profile."""
        return self._bed_reported() or bool(self.results.get("user_bed"))

    def _bed_typed(self, *_a) -> None:
        w, h = self.bed_w.value(), self.bed_h.value()
        if w >= 20 and h >= 20:
            self.results["user_bed"] = [w, h]
        else:
            self.results.pop("user_bed", None)
        self.sketch.set_size(*self.bed())
        self._fill_card()

    def laser_facts(self) -> list[tuple[str, str, str]]:
        """What AxolBeam knows about this laser: (name, value, source); source reported / typed / unknown."""
        from ..core.dialect import FIRMWARES
        d, s = self.driver(), self.settings
        fw = FIRMWARES.get(getattr(self.profile, "firmware", ""), "GRBL")
        out = [("Steuerung", f"{fw.split(' ')[0]} {getattr(d, 'version', '')}".strip(), "reported")]
        w, h = self.bed()
        if self.bed_known():
            out.append(("Arbeitsfläche", f"{w:g} × {h:g} mm", "reported" if self._bed_reported() and (w, h) == self._reported_area() else "typed"))
        else:
            out.append(("Arbeitsfläche", "", "unknown"))
        hm = self.proposal.homing if self.proposal is not None else None
        out.append(("Homefahrt", "" if hm is None else ("ja" if hm else "nein"),
                    "unknown" if hm is None else "reported"))
        x, y = s.get(110) or 0, s.get(111) or 0
        known = x > 0 and y > 0
        out.append(("Höchsttempo", f"X {x:g} / Y {y:g} mm/min" if known else "", "reported" if known else "unknown"))
        return out

    def _selected_model(self):
        return MODELS.get(str(getattr(self.profile, "model_id", "")))

    def _controller_area(self):
        return f"{num(self.settings[130])} × {num(self.settings[131])}" if self._bed_reported() else ""

    def _show_models(self):
        visible = self.driver() is not None and bool(self.settings) and not self.new_mode()
        self.model_box.setVisible(visible)
        if not visible:
            return
        matches = self._model_matches or suggestions(str(getattr(self.driver(), "version", "")))
        pick = self.model_pick
        pick.blockSignals(True)
        try:
            pick.clear()
            pick.addItem(t("setup.model.unknown"), "")
            for key in matches + sorted((k for k in MODELS if k not in matches), key=lambda k: MODELS[k].name.lower()):
                name = MODELS[key].name
                pick.addItem(t("setup.model.suggest", name=name) if key in matches else name, key)
            pick.setCurrentIndex(max(0, pick.findData(self.profile.model_id)))
        finally:
            pick.blockSignals(False)
        self.model_title.setText(t("setup.model.match" if matches else "setup.model.title"))
        self._model_details()

    def _reference_info(self):
        from .model_reference_ui import ReferenceDialog
        ReferenceDialog(self, self.profile.model_id).exec()

    def _model_details(self):
        from ..core.model_references import REFERENCES
        model = self._selected_model()
        entry = REFERENCES.get(self.profile.model_id, {})
        self.model_info.setVisible(bool(entry))
        source = self._area_conflict()
        if source != self._area_source:
            self._area_source = source
            if source:
                size = self._reviewed_area() or self._reported_area()
                for field, value, limit in zip(self.area_fields, size, self._reported_area()):
                    field.blockSignals(True)
                    field.setRange(min(20., limit), limit)
                    field.setValue(value)
                    field.blockSignals(False)
        self.area_editor.setVisible(bool(source))
        self.model_note.setVisible(bool(model))
        if not model:
            self.model_note.clear()
            return
        lines = [t("setup.model.note")]
        if model.area:
            lines.append(t("setup.model.area", area=model.area))
            area = self._controller_area()
            if source:
                lines.append(t("setup.model.diff" if self._area_pending() else "setup.area.saved", area=area))
        if entry.get("note") == "ts2":
            lines.append(t("reference.note.ts2"))
        if model.focus != "unknown":
            lines.append(t("setup.model." + model.focus))
        if entry.get("distance"):
            lines.append(t("reference.distance", mm=num(entry["distance"]), datum=t("reference." + entry["datum"])))
        self.model_note.setText("\n".join(lines))
        self.model_note.setToolTip(model.source)

    def _choose_model(self, index):
        key = self.model_pick.itemData(index)
        if key is None or self.moving or self._reading():
            self._show_models()
            return
        old = self.profile.model_id
        self.profile.model_id = key
        try:
            if self.win is not None:
                self.win.device_changed()
        except (ValueError, OSError):
            self.profile.model_id = old
            self._show_models()
            self._say(t("setup.model.failed"))
            return
        self._fill_card()
        self._next_label()

    def _fill_card(self) -> None:
        on = self.driver() is not None
        self._show_models()
        self.card.setVisible(on)
        if on:
            self.card.show_facts(self.laser_facts())
        self.bed_box.setVisible(on and not self._bed_reported())

    def homing(self) -> bool:
        """Homing only when the controller says so; unknown is not yes (review F05: unknown hardware)."""
        if getattr(self.profile, "no_limit_switches", False):
            return False                    # $22 says homing, the owner says there are no switches
        if self.proposal is not None and self.proposal.homing is not None:
            return bool(self.proposal.homing)
        return False

    def homing_reported(self) -> bool:
        """The controller has homing switched on ($22=1), whether or not there are switches."""
        return self.proposal is not None and bool(self.proposal.homing)

    def set_no_switches(self, on: bool) -> bool:
        """Zero point page: "my laser has no limit switches" although the controller wants to home."""
        if self.moving:
            return False
        old = bool(getattr(self.profile, "no_limit_switches", False))
        self.profile.no_limit_switches = bool(on)
        if not self._save_profile():
            self.profile.no_limit_switches = old
            return False
        self.results.pop("homed", None)
        if self.current_key() == "origin":
            self._enter_origin()
        self._refresh_nav()
        return True

    def homing_known(self) -> bool:
        return self.proposal is not None and self.proposal.homing is not None

    def confirm(self, title: str, text: str) -> bool:
        """An own question; in the test mode without a hook it says no (safe default)."""
        if self.confirm_hook is not None:
            return bool(self.confirm_hook(title, text))
        if _no_prompts():
            return False
        return QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def _say(self, text: str, title: str = "Einrichtungsassistent") -> None:
        self.log.append(text)
        if self.win is not None and hasattr(self.win, "console"):
            try:
                self.win.console.write(f"Einrichtung: {text}", "")
            except Exception:  # noqa: BLE001
                pass
        if not _no_prompts():
            QMessageBox.information(self, title, plain(text))

    def head_cam(self):
        panel = getattr(self.win, "camera_panel", None) if self.win is not None else None
        if panel is None:
            return None
        try:
            return panel.head_cam()
        except Exception:  # noqa: BLE001
            return None

    def ask_head_orient(self, after=None) -> str:
        """The question of the camera panel; "" = go on."""
        panel = getattr(self.win, "camera_panel", None)
        return panel.ask_head_orient(after) if hasattr(panel, "ask_head_orient") else ""

    def head_calibration(self):
        cam = self.head_cam()
        if cam is None:
            return None
        try:
            return cam.head()
        except Exception:  # noqa: BLE001
            return None

    def grab_head(self):
        if self.grab_hook is not None:
            return self.grab_hook()
        cam = self.head_cam()
        if cam is None:
            return None

        from .camera_panel import frame_from_feed
        return frame_from_feed(cam.source, max(2, int(cam.settings.get("warmup", 3))))

    # ------------------------------------------------------------ head camera offset
    def has_head_cam(self) -> bool:
        return self.head_cam() is not None or self.grab_hook is not None

    HC_WARN, HC_OK, HC_NOTE = WARN_STYLE, OK_STYLE, NOTE_STYLE
    HC_GAP = 10.0                       # mm between the two crosses

    def _hc_say(self, text: str, style: str = "") -> None:
        self.hc_result.setText(text)
        self.hc_result.setVisible(bool(text) and not self._hc_summary)
        self.hc_result.setStyleSheet(_st(style) if style else "")

    def _review_camera(self):
        # Reveal the checks. Never run a move from this button.
        self._hc_review = True
        self._hc_summary = False
        if self.hc_way is None and self._headcal_points() is not None:
            self.results["headcal_step"] = 1
            self.hc_shot = None
            self._hc_say("")
            self._enter_headcal()
        else:
            self._hc_again()
        self._update_safety()

    def _enter_headcal(self) -> None:
        self._settle_profile()
        self.hc_values.for_device(self.profile)
        self.hc_values.cap(self.reported_top())
        if self.hc_shot is not None and self.hc_shot_cam != self._hc_cam_key():
            self.hc_shot, self.hc_draft, self.hc_marks = None, None, []      # another camera now: its photo is gone
            if self.results.get("headcal_step") == 2:
                self._hc_say(t("headcal.photo.othercam"), WARN_STYLE)
        self.spots_hold()
        step = int(self.results.get("headcal_step", 0))
        if self.hc_draft is None and not self._row_on():
            self._pick_way()
        # Earlier profiles can record burnt crosses without recording where they are.
        # Recover only from the user's two confirmations. Never substitute a bed centre.
        if self.hc_way is None and step in (1, 2) and self._headcal_points() is None:
            self.results.update(headcal_step=0, headcal_spots=[], headcal_locate=True)
            step = 0
        self._hc_summary = bool(self.page_task_done("headcal") and not self._hc_review and not self._hc_open()
                                and not self.results.get("headcal_locate"))
        self.hc_result_space.setVisible(self._hc_summary)
        self.hc_intro.setStyleSheet("")
        self.b_review.setVisible(self._hc_summary)
        self.hc_result.setVisible(bool(self.hc_result.text()) and not self._hc_summary)
        if self._hc_summary:
            note = z_height.camera_note(self.win, self.head_cam()) if self.win is not None else ""
            self.hc_intro.setText(t("setup.hc.ready") if not note else note)
            self.hc_intro.setStyleSheet(notice_style("attention" if note else "ok", 16))
            for item in (self.hc_steps, self.hc_place, self.hc_ask, self.hc_board, self.hc_see, self.hc_meet,
                         self.hc_pic, self.hc_view, self.hc_values, self.hc_why, self.b_hc_photo, self.b_hc_other):
                item.hide()
            self._next_label()
            return
        self._hc_homes = self._hc_task() in ("home", "corner")
        self._show_way()
        self.hc_steps.setVisible(self.hc_way is None and not self._hc_homes)
        if self.hc_way is not None:
            self._enter_board()
            return
        task = self._hc_task()
        self.hc_steps.set_index(step)
        n, by_hand = len(self._spots()), self._by_hand()
        if task in ("home", "corner", "accept", "z", "z_word"):
            pass                                    # one thing after the other: said by _show_way
        elif step == 0 and self.results.get("headcal_locate"):
            self.hc_intro.setText(t("headcal.locate", n=n+1))
        elif step == 0 and not self._hc_ask:
            self.hc_intro.setText(t(("headcal.spot.first", "headcal.spot.second", "headcal.spot.ready")[n]))
        elif step == 1 and by_hand:
            self.hc_intro.setText(t("headcal.spot.look"))
        self._show_crosses(step)
        self._hc_button(task)
        self._show_small()
        self.hc_ask.setVisible(self._hc_ask)
        self._hc_lock()
        self._next_label()
        self.hc_values.setVisible(task in ("here", "burn") and not self._hc_ask and not self.results.get("headcal_locate"))
        photo = self.hc_shot is not None and step in (2, 3)
        self.hc_view.setVisible(photo)
        self.hc_pic.setVisible(not photo and self.hc_place.isHidden())
        if not self._hc_review and step == 0 and not n and not self._hc_ask and self.head_calibration() is not None and not self.hc_result.text():
            self._hc_say(self._cam_saved_note(self.head_cam(), "setup.headcal.saved") + " " + t("setup.cam.redo"),
                         OK_STYLE)

    def _hc_lock(self) -> None:
        """The one button of the page: ready, or locked with the reason under it."""
        why = "" if self.hc_draft is not None else \
            t("setup.hc.why.offline") if self.driver() is None else \
            t("setup.hc.why.checklist") if self.checklist_needed() else \
            t("headcal.spot.pi") if self._pi_refuses() and self._hc_task() not in ("home", "corner") else ""
        able = self.win is not None or self._hc_task() in ("home", "corner")        # the zero run needs no main window
        self.b_hc.setEnabled(not why and able and not self.burning() and not self.moving)
        for b in (self.b_hc_other, self.b_hc_photo):
            b.setEnabled(self.driver() is not None and not self.burning() and not self.moving)
        if self._hc_summary:
            self.hc_why.hide()
            return
        self.hc_why.setText(why)
        self.hc_why.setVisible(bool(why))

    def _burn_ready(self) -> bool:
        ""
        d = self.driver()
        if d is None or self.moving or self.burning():
            return False
        if not self.bed_known():
            self._say(BED_UNKNOWN)
            return False
        return self._ready(d) and self._position_ready(d)

    def headcal_photo_again(self) -> None:
        """The small button beside the photo."""
        if self.hc_way is not None:
            self.board_start()
        elif self.hc_draft is not None:
            self.headcal_measure()
        elif not self.moving and not self.burning():        # not found, or beside the crosses: drive there again
            self.hc_shot, self.hc_marks = None, []
            self.results["headcal_step"] = 1
            self._hc_say("")
            self._enter_headcal()

    def _hc_button(self, task: str) -> None:
        """The words and the task of the one button change together."""
        self._hc_shown, text = task, self._hc_words(task)
        if task == "z_word" and self._focus_pending():
            text = t("focus.choose")
        self.b_hc.task = text
        if self.b_hc.text() != text:
            self.b_hc.setText(text)

    def headcal_burn(self) -> bool:
        """Both crosses in one go, where the user put them, through the normal start of the main window."""
        self.spots_hold()
        if self.results.get("headcal_locate") or len(self._spots()) != 2 or self._pi_refuses() or not self._burn_ready():
            return False
        if self._z_task():                          # the height went away since the page was drawn
            self._enter_headcal()
            return False
        self._settle_profile()
        if not self.spots_hold():               # zero run or confirmation just now, another size of the bed
            return False
        d = self.driver()
        a, b = self._headcal_points()
        top = self.reported_top()
        self.hc_values.cap(top)
        if top is not None and self.hc_values.values()[0] > top:     # slower than the field can hold
            self._hc_say("Deine Steuerung meldet ein Höchsttempo unter 1 mm/min. So kann AxolBeam die Kreuze nicht "
                         "brennen.", NOTE_STYLE)
            return False
        if not burn_head_crosses(self.win, a, b, *self.hc_values.values()):
            self._hc_say("Es wurde nichts gebrannt.", NOTE_STYLE)
            return False
        self.results["headcal_step"] = 0
        self.results["headcal_frame"] = self._bed_frame()
        self.hc_draft = None
        self.hc_shot = None                         # new crosses: the old photo no longer belongs to them
        self.hc_job.start(d)
        self._update_nav_lock()
        self._enter_headcal()
        return True

    def _headcal_burnt(self, ok: bool) -> None:
        """The next step opens only when the crosses are burnt to the end (review F15)."""
        self._update_nav_lock()
        if not ok:
            self._hc_say("Das Brennen wurde abgebrochen. Nimm eine frische Stelle und versuche es noch einmal.", WARN_STYLE)
            self.results["headcal_spots"] = []
            self._enter_headcal()
            return
        self._hc_ask = True
        self._hc_say(t("headcal.both.ask"))
        self._enter_headcal()

    def headcal_seen(self) -> None:
        ""
        if not self._hc_ask:
            return
        self._hc_ask = False
        self.results["headcal_step"] = 1
        self.save_state()
        self._hc_say("" if self._by_hand() else t("headcal.over.next"))
        self._enter_headcal()

    def headcal_again(self) -> None:
        """Not visible: the same two once more, after the user changed power or speed."""
        self._hc_ask = False
        self._hc_say(t("headcal.cross.weak"), NOTE_STYLE)
        self._enter_headcal()

    def headcal_go(self) -> None:
        d = self.driver()
        if d is None or not self._position_ready(d):
            return
        if not self.bed_known():
            self._say(BED_UNKNOWN)
            return
        self.hc_shot = self.hc_draft = None
        points = self._headcal_points()
        if not points:
            self._hc_say(t("headcal.no_places"), self.HC_WARN)
            return
        a, b = points
        ox, oy = self._head_offset()
        x, y = (a[0] + b[0]) / 2 - ox, (a[1] + b[1]) / 2 - oy

        def arrived(stopped: bool) -> None:
            # the photo comes only when the head really stands over the crosses (review F16)
            if stopped:
                self._hc_say("Die Fahrt wurde gestoppt.", WARN_STYLE)
                self._enter_headcal()
                return
            pos = self._head_on_bed()
            if pos is None or math.dist(pos, (x, y)) > 0.3:     # standing is not enough: it must stand there
                self._hc_say(t("headcal.photo.elsewhere"), WARN_STYLE)
                self._enter_headcal()
                return
            self.results["headcal_step"] = 2
            self.save_state()
            self._enter_headcal()
            QTimer.singleShot(600, self._headcal_photo)          # let the picture settle
        w, h = self.bed()

        def move(dd) -> None:
            dd.travel = (w, h)              # like run_step: the driver refuses targets outside the area
            dd.jog_to(*sw.picture_to_machine(x, y, w, h, self.profile.origin, self.profile.swap_xy), HEAD_FEED)
        self._hc_say("Der Kopf fährt über die Kreuze.")
        self.run_custom(move, "Über die Kreuze fahren", arrived)

    def _headcal_photo(self) -> None:
        if not self._closing and self.current_key() == "headcal" and self.results.get("headcal_step") == 2:
            self.headcal_measure()

    def headcal_measure(self) -> bool:
        """Photo -> crosses found, or clicked by hand in the photo -> a draft (headcal_accept saves it)."""
        if self.moving or self.burning():
            return False
        from ..camera.cross_detect import find_two_crosses
        self.hc_draft = None
        key = self._hc_cam_key()
        self._hc_say(t("headcal.photo.taking"))
        img, problem = self._photo_standing()
        if self._closing or self.current_key() != "headcal":
            return False
        if not problem and key != self._hc_cam_key():
            problem = t("headcal.photo.othercam")
        if problem:
            self._hc_say(problem, WARN_STYLE)
            self._enter_headcal()
            return False
        cam = self.head_cam()
        if cam is not None and self.grab_hook is None:
            try:
                from .camera_panel import straighten
                img = straighten(cam, img)
            except Exception:  # noqa: BLE001
                pass
        pos = self._head_on_bed()
        if pos is None:
            self._hc_say("Die Position des Kopfes ist nicht bekannt. Mache zuerst eine Homefahrt.", WARN_STYLE)
            return False
        self._show_headcal_photo(img, pos, key)
        found = find_two_crosses(img)
        if found is None:
            self.hc_failed = True
            self._hc_say(t("headcal.photo.first"), NOTE_STYLE)
            self._enter_headcal()
            return False
        return self._headcal_fit(list(found))

    def _photo_standing(self):
        """(picture, "") or (None, reason). Taken beside the window, so STOP works meanwhile; it only counts when the
        head stood still at one place before and after it and no STOP came."""
        d = self.driver()
        stops = getattr(d, "stop_count", 0)

        def place():
            if d is None:
                return None
            st = d.query_status()
            return tuple(st.mpos[:2]) if st.mpos is not None and (st.state or "").startswith("Idle") else ()

        def shoot():
            before = place()
            if d is not None and self.grab_hook is None:
                time.sleep(SETTLE_S)            # the head stands, the picture calms down
            img = self.grab_head()
            after = place()
            still = before is None or (before and after and math.dist(before, after) <= 0.05)
            return img, still
        self._photo_on = True
        self._update_nav_lock()
        self._hc_lock()
        if self.current_key() == "scan":
            self._scan_refresh()                # the end of the drive had just unlocked its button again
        try:
            img, still = beside(self, shoot)
        except Exception as e:  # noqa: BLE001 - no answer of the laser, camera broken off
            img, still = e, False
        finally:
            self._photo_on = False
            self._update_nav_lock()
        if d is not None and (getattr(d, "stop_count", 0) != stops or self.driver() is not d):
            return None, t("headcal.photo.stopped")
        if isinstance(img, Exception):
            return None, str(img)
        if img is None:
            return None, "Die Kopfkamera liefert kein Bild. Prüfe das Kabel und mache das Foto noch einmal."
        return (img, "") if still else (None, t("headcal.photo.moved"))

    def _hc_cam_key(self):
        """Which camera a photo belongs to, and how its picture is turned and straightened: another role, source or
        lens makes an old photo worthless."""
        cam = self.head_cam()
        if cam is None:
            return None
        s = getattr(cam, "settings", None) or {}
        return repr((cam.name, cam.source, cam.kind, getattr(cam, "lens", None), s.get("mirror"), s.get("rotate")))

    def _show_headcal_photo(self, img, pos, key) -> None:
        """The photo with the head position and the crosses that belong to it: clicks later count for this photo."""
        import numpy as np
        from ..camera.capture import array_to_qimage
        img = np.asarray(img)
        if img.dtype != np.uint8:
            img = np.clip(img, 0, 255).astype(np.uint8)
        if img.ndim == 2:
            img = np.repeat(img[..., None], 3, axis=2)
        points = self._headcal_points()
        if not points:
            self.hc_shot = None
            self._hc_say(t("headcal.no_places"), self.HC_WARN)
            return
        self.hc_shot = ((img.shape[1], img.shape[0]), tuple(pos), *points)
        self.hc_shot_cam = key
        self.hc_marks = []
        self.results["headcal_step"] = 2
        self.hc_view.set_image(array_to_qimage(np.ascontiguousarray(img)))

    HC_CLICK_MIN = 8.0                  # pixels: two clicks closer than this are the same cross

    def headcal_click(self, x: float, y: float) -> None:
        """First the left, then the right cross; with both there the click moves the nearer ring."""
        if self.hc_shot is None or self.hc_shot[2] is None or self.moving or self.burning() or self.hc_way is not None:
            return
        if self.hc_shot_cam != self._hc_cam_key():
            self._enter_headcal()               # drops the photo of the other camera
            return
        w, h = self.hc_shot[0]
        if not (0 <= x < w and 0 <= y < h):
            self._hc_say(t("headcal.photo.outside"), NOTE_STYLE)
            return
        marks, p = list(self.hc_marks), (float(x), float(y))
        if len(marks) == 2:
            marks[min((0, 1), key=lambda i: math.dist(marks[i], p))] = p
        else:
            marks.append(p)
        if len(marks) == 2 and math.dist(*marks) < self.HC_CLICK_MIN:
            self._hc_say(t("headcal.photo.close"), NOTE_STYLE)
            return
        if len(marks) == 2:
            self._headcal_fit(marks)
            return
        self.hc_marks = marks
        self.hc_view.set_marks(marks, ["A"], size=3.0)
        self._hc_say(t("headcal.photo.second"), NOTE_STYLE)

    def _headcal_fit(self, marks) -> bool:
        ""
        from ..camera.calib import HeadCalibration
        size, pos, a, b = self.hc_shot
        ways = [(HeadCalibration.fit_two_points(pos, *two, a, b, size), two) for two in (marks, marks[::-1])]
        look = getattr(self.head_cam(), "turn_and_scale", lambda: None)()
        if look is not None:                    # how the picture is turned is known: which cross is which as well
            ways.sort(key=lambda w: abs((w[0].rot_deg - look.rot_deg + 180) % 360 - 180))
        self.hc_draft, marks = ways[0]
        self.hc_failed = self.hc_loose = False
        self.hc_marks = marks
        self.hc_view.set_marks(marks, ["A", "B"], size=3.0)
        self.results["headcal_step"] = 2
        self._hc_say(t("headcal.photo.check"), NOTE_STYLE)
        self._enter_headcal()
        return True

    def headcal_accept(self) -> bool:
        """"Einmessung übernehmen": the draft becomes the measurement of the camera the photo is from."""
        cal = self.hc_draft
        if cal is None or self.moving or self.burning():
            return False
        if self.hc_shot is None or self.hc_shot_cam != self._hc_cam_key():
            self._enter_headcal()
            return False
        if not self._save_head_calibration(self.head_cam(), cal):
            self._hc_say(t("headcal.photo.unsaved"), WARN_STYLE)
            return False
        self.hc_cal, self.hc_draft = cal, None
        fw, fh = cal.footprint_mm()
        self._hc_say(t("headcal.photo.saved"), OK_STYLE)
        self.hc_result.setToolTip(f"{cal.mm_per_px * 1000:.1f} µm/Pixel, Bildfeld {fw:.1f} × {fh:.1f} mm, Bildmitte zum "
                                  f"Laserpunkt X {cal.offset[0]:+.2f}  Y {cal.offset[1]:+.2f} mm.")
        self.results["head_offset"] = [round(cal.offset[0], 3), round(cal.offset[1], 3)]
        self._hc_review = False
        self.results["headcal_step"] = 3
        self._enter_headcal()
        self._refresh_nav()
        return True

    def _head_on_bed(self):
        """Head position in bed coordinates (front left = 0), whatever corner the machine counts from."""
        mp = sw.machine_position(getattr(self.driver(), "status", None))
        if mp is None:
            return None
        w, h = self.bed()
        return sw.machine_to_picture(*mp, w, h, self.profile.origin, self.profile.swap_xy)

    def _save_head_calibration(self, cam, cal) -> bool:
        ""
        if cam is None:
            return True
        panel = getattr(self.win, "camera_panel", None)
        old = list(getattr(cam, "alignments", None) or [])
        try:
            cam.alignments = []
            cam.add_alignment(cal, 0.0)
            if hasattr(self.win, "_reference_fits"):
                cam.alignments[-1]["z_over"] = z_height.of(self.win).over()     # its pictures fit from here only
            if panel is not None:
                panel.store.save()
        except Exception as e:  # noqa: BLE001
            cam.alignments = old
            self.log.append(f"Einmessung nicht gespeichert: {e}")
            return False
        if panel is not None:
            panel._fill_rows()
        return True

    # ------------------------------------------------------------ navigation
    def current_key(self) -> str:
        return PAGE_KEYS[self.stack.currentIndex()]

    def visible_pages(self, group: int) -> list[str]:
        """The sub-steps of a main point that exist here ("Kopfkamera einmessen" only with a head camera)."""
        return [k for k in GROUPS[group][1] if k != "headcal" or self.has_head_cam()]

    def burning(self) -> bool:
        ""
        return self.hc_job.running or self.scan_job.running or self._photo_on or self._row_on() \
            or self._pad_on() or self._z_on

    def held(self) -> bool:
        """Leaving the page is not possible now: a move, a burn, or the open question of the Z test."""
        if self.moving or self.burning() or asking(self.driver()) or self._focus_pad_drives():
            return True
        if self._z_pending:
            self._z_remind()
            return True
        return False

    def _next_label(self) -> None:
        ""
        key = self.current_key()
        if key == "headcal" and not self._hc_review and not self._row_on():
            summary = bool(self.page_task_done(key) and not self._hc_open() and not self.results.get("headcal_locate"))
            if summary != self._hc_summary:
                self._enter_headcal()
                return
        if key == "summary":
            text = "Fertig"
        elif key == "cameras" and self.cam_tasks[self.cam_i][0] == "which":
            if len(self.cam_tasks) == 1:
                text = t("setup.cam.without")
            else:
                first = self.cam_tasks[1][1]
                text = t("setup.cam.head_first" if first.kind == "head" else "setup.cam.overview_first")
        elif key == "cameras" and self.cam_tasks[self.cam_i][0] == "align":
            if self._cam_task_done(self.cam_tasks[self.cam_i]):
                if self.cam_i + 1 < len(self.cam_tasks):
                    task = self.cam_tasks[self.cam_i + 1]
                    name = self.CAM_ACTIONS["height"][2] if task[0] == "height" else self.cam_nav_name(task)
                else:
                    name = PAGE_NAMES[self._neighbour(key, 1)]
                text = t("setup.next.named", name=tr(name))
            else:
                text = t("setup.next.skip")
        elif key == "cameras" and self.cam_i < len(self.cam_tasks) - 1:

            done = self._cam_task_done(self.cam_tasks[self.cam_i]) or self.driver() is None
            text = "Weiter" if done else t("setup.next.skip")
        elif key == "autotest" and getattr(self, "_auto_state", "") == "ask":
            text = "Weiter"                     # a checked result waits: "Weiter" takes it over
        elif key == "scan" and self.scan_measurements() \
                and self.scan_measurements() != [tuple(m) for m in self.results.get("scan_measured") or []]:
            text = "Weiter"                     # typed values wait: "Weiter" saves them
        elif key == "z" and self._z_view is not None and self._z_phase(free=True) != self._z_view:
            text = "Weiter"                     # a part looked at again: on to the open one
        elif key == "z" and self.focus_needs_ok():
            text = t("setup.next.skip") if self.results.get("focus_method") == "later" else "Weiter"
        elif key not in ("connect", "wifi") and self.driver() is not None and self.page_result(key) == "skipped":


            text = t("setup.next.skip")
        else:
            text = "Weiter"
        if key == "connect" and self.new_mode() and getattr(self, "_pending_found", None):
            text = t("setup.name.connect")
        elif key == "headcal" and self._hc_summary:
            text = t("setup.next.named", name=tr(PAGE_NAMES[self._neighbour(key, 1)]))
        elif key == "cameras" and self.cam_tasks[self.cam_i][0] == "check":
            task = self.cam_tasks[self.cam_i]
            if not self._cam_task_done(task):
                text = t("setup.next.skip")
            elif task[1].name not in self.results.get("cameras_ok", []):
                text = t("setup.check.saved")
        if key == "z" and self.results.get("focus") == "unknown":
            text = t("setup.next.skip")
        if key == "z" and self.has_z() and self._z_phase() == "kind":
            text = t("focus.configure" if "z" in self.results else "focus.dir.check")
        elif key == "z" and self._z_phase() == "dir" and "z" not in self.results:
            text = t("setup.next.skip")
        if key == "z" and not self.results.get("focus") and self.route_group.checkedButton():
            text = t("focus.accept_hint")
        if key == "z" and self._z_phase() == "kind" and self.results.get("focus_route") and not self.has_z():
            text = t("focus.dir.check")
        if key == "connect" and self._area_pending() and not self.identity_open():
            text = t("setup.area.confirm")
        if self.b_next.text() != text:
            self.b_next.setText(text)
        self.b_next.setEnabled(not self.moving and not self.burning() and not self._reading()
                               and not (key == "z" and self._focus_incomplete()))
        # Only the main action names the destination. Explain a skipped step briefly after the click.
        said = getattr(self, "_skip_said", "")
        # The warning stays above the scroll area so it remains visible.
        danger = t("hint.lost.beam") if getattr(self.win, "_beam_unknown", False) is True else ""
        note = danger or said
        self.state_note.setVisible(bool(note))
        if self.state_note.text() != note:
            self.state_note.setText(note)
            self.state_note.setStyleSheet(notice_style("warn", 15) if danger else notice_style("attention", 15) if said
                                          else "QLabel { color: #8a96a5; font-size: 12px; }")
        self._rank_buttons(key, text)
        if key == "headcal" and self._hc_summary:
            self.b_hc.setStyleSheet("")
        self._place_buttons(key)

    def _say_skipped(self, what: str) -> None:
        """After "Überspringen": what is then missing and that it can be done later, for a few seconds."""
        self._skip_said = t("setup.skipped", what=what) if what else ""
        self._skip_n = n = getattr(self, "_skip_n", 0) + 1

        def over():
            if self._skip_n == n:
                self._skip_said = ""
                self._next_label()
        if what:
            QTimer.singleShot(SKIP_SAID_MS, self, over)

    def _next_note(self, key: str, text: str) -> str:
        in_cams = key == "cameras" and self.cam_i < len(self.cam_tasks) - 1
        if text == t("setup.next.skip"):
            if in_cams:
                return t("setup.skip.cam." + self.cam_tasks[self.cam_i][0])
            return t("setup.skip." + key) if key in SKIP_NOTES else ""
        if text != "Weiter":
            return ""
        if in_cams:
            return t("setup.next.coming", name=self.cam_task_name(self.cam_tasks[self.cam_i + 1]))
        nxt = self._neighbour(key, 1)
        return t("setup.next.coming", name=PAGE_NAMES[nxt]) if nxt != key else ""

    # the button of a page that does its task ("Homefahrt", "Test starten" ...): bold while the task is open
    MAIN_STYLE = MainButton.STYLE

    @staticmethod
    def _footer_role(button, name):
        # Changing the object name alone leaves the old blue QSS and minimum
        # height cached, especially when Next turns into the secondary Skip.
        if button.objectName() != name:
            button.setObjectName(name)
            button.style().unpolish(button)
            button.style().polish(button)
            button.updateGeometry()
            button.update()

    PAGE_BUTTONS = {"origin": "b_home", "autotest": "b_auto_start", "headcal": "b_hc", "scan": "b_scan_burn"}

    def _rank_buttons(self, key: str, text: str) -> None:
        ""
        if key == "cameras" and self.cam_tasks[self.cam_i][0] == "align":
            done = self._cam_task_done(self.cam_tasks[self.cam_i])
        elif key == "z" and self._z_phase() == "set":
            done = self._method_ready()
        else:
            done = None
        done = done or text in ("Weiter", "Fertig") and (
            key == "summary" or self.page_task_done(key)
            or (key == "autotest" and getattr(self, "_auto_state", "") == "ask"))
        own = getattr(self, self.PAGE_BUTTONS.get(key, ""), None) if key in self.PAGE_BUTTONS else None
        want_next = self.MAIN_STYLE if done else ""
        if self.b_next.styleSheet() != want_next:
            self.b_next.setStyleSheet(want_next)
        if own is not None:
            want_own = "" if done else self.MAIN_STYLE
            if own.styleSheet() != want_own:
                own.setStyleSheet(want_own)

    def _no_next(self, key: str) -> bool:
        """While something is measured or waits to be taken over, "Weiter" would only drop it: "Zurück" does that."""
        return key == "headcal" and self.page_task_done(key) and bool(self._hc_begun() or self._row_on())

    @staticmethod
    def _source_row(layout, button):
        if layout is None:
            return None
        if layout.indexOf(button) >= 0:
            return layout
        for i in range(layout.count()):
            found = SetupWizard._source_row(layout.itemAt(i).layout(), button)
            if found is not None:
                return found
        return None

    def _place_buttons(self, key: str) -> None:
        """Move the actual button, keeping its click and stop guards. No forwarding of clicks."""
        if getattr(self, "_inside", None) is not None:
            return
        here = key == "headcal" and not self._hc_summary
        search = key == "connect" and self.win is not None and self.driver() is None and not (
            getattr(self, "_pending_found", None) or getattr(self.win, "_beam_unknown", False) is True)
        action = (self.b_hc_seen if self._hc_ask else self.b_hc) if here else self.b_find if search else None
        home = getattr(self.home_bars.get(key), "action", None)
        if key == "autotest" and self._auto_state == "ask":
            home = None
        if home is not None:
            action = home
        elif key == "autotest" and self._auto_state in ("idle", "") and not self.page_task_done(key):
            action = self.b_auto_start
        elif key == "scan" and self.b_next.text() == t("setup.next.skip"):
            action = self.b_scan_burn
        elif key == "z" and not self.z_box.isHidden() and not self._z_pending:
            action = self.b_z_test
        elif key == "cameras" and 0 <= self.cam_i < len(self.cam_tasks):
            current = self.cam_tasks[self.cam_i]
            if not self._cam_task_done(current):
                if current[0] == "check":
                    check = self.cam_task_widgets.get(self.cam_i)
                    if check is not None and check.live.has_picture:
                        action = check.b_ok
                elif self.cam_i in self.cam_action_ui:
                    action = self.cam_action_ui[self.cam_i][1]
        previous = getattr(self, "_footer_action", None)
        if previous is not None and previous is not action:
            from shiboken6 import isValid
            if isValid(previous):
                self._footer_role(previous, self._footer_name)
                self.bottom.removeWidget(previous)
                previous.hide()
                if self._footer_origin:
                    owner, row, idx, style = self._footer_origin
                    if isValid(owner) and isValid(row):
                        previous.setParent(owner)
                        row.insertWidget(idx, previous)
                        previous.setStyleSheet(style)
                        if isinstance(owner, HomeBar):
                            previous.setVisible(owner.action is previous)
                        else:
                            previous.show()
        if action is not previous:
            self._footer_action, self._footer_origin = action, None
            if action is not None:
                self._footer_name = action.objectName()
                self._footer_role(action, "primary")
            if action is not None and action.parentWidget() not in (None, self):
                owner = action.parentWidget()
                row = self._source_row(owner.layout(), action)
                if row is not None:
                    self._footer_origin = (owner, row, row.indexOf(action), action.styleSheet())
                    row.removeWidget(action)
        if key in ("autotest", "scan", "z"):
            secondary = {"autotest": self.b_auto_start, "scan": self.b_scan_burn, "z": self.b_z_test}[key]
            if secondary is not action:
                secondary.setStyleSheet("")
                secondary.setVisible(home is None and not (key == "autotest" and self._auto_state == "ask"))
        if key == "cameras" and self.cam_i in self.cam_action_ui:
            self.cam_action_ui[self.cam_i][1].setVisible(home is None)
        skip = (action is not None and not search and self.b_next.text() == t("setup.next.skip")
                and not self._no_next(key) and not self._hc_ask)
        layout = (action, skip)
        if self._row_now != layout:
            self._row_now = layout
            for b in (self.b_next, self.b_back, self.b_hc, self.b_hc_seen, self.b_find):
                self.bottom.removeWidget(b)
            if skip:
                self.bottom.insertWidget(0, self.b_next)
            self.bottom.addWidget(self.b_back)
            self.bottom.addWidget(action or self.b_next)
        self.b_next.setFlat(skip)
        primary = "" if action is not None else self.MAIN_STYLE
        self._footer_role(self.b_next, "primary" if primary else "")
        if self.b_next.styleSheet() != primary:
            self.b_next.setStyleSheet(primary)
        if getattr(self, "_inside", None) is None:
            hide_z = key == "z" and (self._z_pending or self._z_return or self.moving)
            self.b_next.setVisible(not hide_z and (action is None or skip))
            if hide_z:
                self.b_z_test.hide()
                self.b_back.hide()
            elif key == "z":
                self.b_back.show()
            for b in (self.b_hc, self.b_hc_seen, self.b_find):
                b.setVisible(b is action)
            if action is not None:
                action.setStyleSheet(self.MAIN_STYLE)
                action.show()
        if search:
            self.b_find.setEnabled(not self.who_open() and not self._reading())

    def _update_nav_lock(self) -> None:
        self._next_label()
        free = not self.moving and not self.burning() and not self._reading()
        self.nav.setEnabled(free)
        self.b_back.setEnabled(free and self.stack.currentIndex() > 0)

    def go_to_group(self, g: int) -> None:
        """Click on a main point: its first open sub-step (else its first)."""
        if not 0 <= g < len(GROUPS) or self.held():
            return
        keys = self.visible_pages(g) or list(GROUPS[g][1])
        first = next((k for k in keys if self.status.get(k) == "open"), keys[0])
        self.go_to(first)

    def identity_open(self) -> bool:
        ""
        return self.other_laser() or self.twin_question()

    def _reading(self) -> bool:
        """The values of this laser are still to come: until then nobody knows whether the saved progress is its own."""
        return self._read_active or self._read_waits and self.current_key() == "connect"

    def _laser_unknown(self) -> bool:
        """There is saved progress of a laser, and which one is here now cannot be told."""
        return bool(self.saved_state.get("fingerprint")) and not self.fingerprint() and not self._own_taken

    def _must_connect(self) -> bool:
        """No page further on while the laser of the saved progress is not known: the answers would be lost."""
        if not self._laser_unknown():
            return False
        self._update_resume()
        self._say(t("setup.save.connect_first"))
        return True

    def go_to(self, key: str) -> None:
        if key not in PAGE_KEYS or self.burning() or key != "connect" and self._reading():
            return
        if key != "connect" and getattr(self, "_who_ready", False) and (self.who_open() or self.new_mode()):
            self._enter_connect()               # first: which laser, and for a new one its name
            return
        if key != "connect" and self.identity_open():
            self.resume_box.setVisible(True)
            return
        if key != "connect" and self.current_key() == "connect" and self._area_pending():
            self.scroll.ensureWidgetVisible(self.area_editor)
            return
        if key != "connect" and self._must_connect():
            return
        # Forward navigation through the sidebar must keep an explicit choice too.
        # Merely displaying a model suggestion is not a user selection.
        if (self.current_key() == "z" and PAGE_KEYS.index(key) > PAGE_KEYS.index("z")
                and self._focus_edited and self.focus_needs_ok() and self._method_ready()):
            # A different saved lift is only replaced by the explicit Next action.
            if self._lift_replacement():
                self.scroll.ensureWidgetVisible(self.focus_read)
                return
            if not self._save_focus_choice():
                return
        if key != "connect" and self.current_key() == "connect":
            self._restore_existing_focus()
        if key != "connect" and self.fingerprint():
            self._own_taken = True              # this run belongs to this laser, also when its line is lost
        if key != "headcal" and self.current_key() == "headcal" and not self._hc_open():
            self._hc_review = False
        if key == "headcal":
            # what is measured in may still hold: then the page is done
            self.ask_head_orient(lambda ok: ok and self.isVisible() and self.current_key() == key and self.go_to(key))
        self._recheck()
        from . import trace as _trace
        _trace.event("Einrichtung", f"Seite {key}")
        self._last_camera_step = None
        i = PAGE_KEYS.index(key)
        g = GROUP_OF[key]
        self.stack.setCurrentIndex(i)
        self.mascot.setVisible(key in {"connect", "summary"})
        self._size_to_page(key)
        self.head.setText(f"{g + 1}/{len(GROUPS)} · {GROUPS[g][0]}")
        subs = self.visible_pages(g)
        if len(subs) > 1 and key in subs:
            self.sub_head.setText(f"Schritt {subs.index(key) + 1} von {len(subs)}: {PAGE_NAMES[key]}")
        else:
            self.sub_head.setText("")
        self.sub_head.setVisible(bool(self.sub_head.text()))
        self.steps.set_index(g)
        self.b_stop.setVisible(key in MOVING_PAGES)
        self._update_info_button(key)
        self.b_back.show()
        if key == "z":
            self._z_view = None                 # the focus page opens at its first open part
        self.b_back.setEnabled(i > 0)
        self._next_label()
        getattr(self, f"_enter_{key}", lambda: None)()
        self._update_safety()
        self.scroll.verticalScrollBar().setValue(0)
        self._refresh_nav()
        self.save_state()

    def group_status(self, g: int) -> str:
        keys = self.visible_pages(g) or list(GROUPS[g][1])
        real = [x for x in (self.status.get(k, "open") for k in keys if k not in OPTIONAL) if x != "none"]
        if not real:                        # only optional steps, or nothing of it exists here
            st = [self.status.get(k, "open") for k in keys]
            return "done" if "done" in st else "none" if "none" in st else "open"
        for only in ("skipped", "done"):
            if all(x == only for x in real):
                return only
        return "open"                       # a skipped task is not made good by a done one (review F03)

    def nav_entries(self) -> list[tuple]:
        """The left list: every main point, and under the current one its sub-steps (camera steps one by one).
        Entries: ("main", g, text, state) and ("sub", (key, cam_index or None), text, state);
        state is done / skipped / current / open."""
        cur = self.current_key() if hasattr(self, "stack") else PAGE_KEYS[0]
        cg = GROUP_OF[cur]
        out: list[tuple] = []
        for g, (name, _keys) in enumerate(GROUPS):
            out.append(("main", g, name, "current" if g == cg else self.group_status(g)))
            if g != cg:
                continue
            subs = self.visible_pages(g)
            if len(subs) == 1 and subs[0] != "cameras":
                continue                          # one step only: the main point says it all
            for key in subs:
                if key == "cameras" and getattr(self, "cam_tasks", None):
                    for j, task in enumerate(self.cam_tasks):
                        if task[0] == "align" and self._cam_task_done(task):
                            state = "done"
                        elif cur == "cameras" and j == self.cam_i:
                            state = "current"
                        elif j < self.cam_i or self.status.get("cameras") == "done":
                            state = "done" if self._cam_task_done(task) else "skipped"
                        else:
                            state = "open"
                        out.append(("sub", ("cameras", j), self.cam_nav_name(task), state))
                    continue
                state = "current" if key == cur else self.status.get(key, "open")
                out.append(("sub", (key, None), PAGE_NAMES[key], state))
        return out

    def saved_place(self):
        """(group, page key) of the saved progress while it is still on offer, else None."""
        box = getattr(self, "resume_box", None)
        st = getattr(self, "saved_state", None) or {}
        if box is None or box.isHidden() or st.get("page") not in PAGE_KEYS or st.get("finished"):
            return None
        return GROUP_OF[st["page"]], st["page"]

    def _refresh_nav(self) -> None:
        marks = {**STATUS_MARK, "current": "▶"}
        self.nav.blockSignals(True)
        self.nav.clear()
        cur_item = None
        saved = self.saved_place()
        for kind, ref, text, state in self.nav_entries():
            here = saved is not None and (ref == saved[0] if kind == "main" else ref[0] == saved[1])
            if here:
                text = f"{tr(text)}  ⚑ {t('setup.nav.saved')}"
            if kind == "main":
                it = QListWidgetItem(f"{marks[state] if state != 'current' else '▼'}  {tr(text)}")
                f = it.font()
                f.setBold(True)
                it.setFont(f)
            else:
                it = QListWidgetItem(f"      {marks[state]}  {tr(text)}")
                f = it.font()
                current = state == "current" or (self.current_key() == "cameras" and ref == ("cameras", self.cam_i))
                f.setBold(current)
                it.setFont(f)
                if current:
                    it.setForeground(QColor("#4fd1ff"))
                    cur_item = it
                elif state in ("done", "skipped", "none"):
                    it.setForeground(QColor("#8a93a0"))
            it.setData(Qt.UserRole, (kind, ref))
            self.nav.addItem(it)
        if cur_item is not None:
            self.nav.setCurrentItem(cur_item)
        self.nav.blockSignals(False)
        if hasattr(self, "b_next"):
            self._next_label()                  # a step just done: the button says "Weiter", not "Überspringen"

    def _nav_clicked(self, it) -> None:
        kind, ref = it.data(Qt.UserRole)
        if self.held():
            return
        if self.identity_open():
            self._update_resume()
            return
        if self.current_key() == "connect" and self._area_pending():
            self.scroll.ensureWidgetVisible(self.area_editor)
            return
        if self.resume_box.isVisible() and not self.resume_problem():

            self._take_saved()
        if kind == "main":
            self.go_to_group(ref)
            return
        key, j = ref
        if key == "cameras" and j is not None:
            if self.current_key() != "cameras":
                self.go_to("cameras")
                if self.current_key() != "cameras":
                    return
            self.cam_i = max(0, min(j, len(self.cam_tasks) - 1))
            self._show_cam_task()
        else:
            self.go_to(key)

    def next(self) -> None:
        k = self.current_key()
        if self.held() or self._reading():
            return
        if k == "connect" and getattr(self, "_who_ready", False) and self.new_mode():
            # a new laser: "Weiter" takes the name, makes the device and connects (no button of its own)
            if self._pending_found and self.dev_name.text().strip():
                self.create_named()
            elif self._pending_found:
                self._say(t("setup.name.missing"))
                self.dev_name.setFocus()
            else:
                self._say(t("setup.find.first"))
            return
        if k == "connect" and getattr(self, "_who_ready", False) and self.who_open():
            self._say(t("setup.who.first"))
            return
        if k == "connect" and self._area_pending() and not self.identity_open():
            self._confirm_area()
            return
        if k == "connect" and self.resume_box.isVisible():
            if self.other_laser() or self.twin_question():             # decide first: a new device or the same laser
                self.scroll.verticalScrollBar().setValue(0)
                self.b_new_device.setFocus()
                return
            if self._must_connect():
                return
            if not self.resume_problem():
                self._take_saved()             # the saved ticks stay; the pages come one after the other
        if k == "connect":
            if self._must_connect():
                return
            self._restore_existing_focus()
            self.saved_state = {}              # from here on the new run counts
        text = self.b_next.text()
        note = self._next_note(k, text) if text == t("setup.next.skip") else ""
        self._say_skipped("")
        if k == "cameras" and self.cam_i < len(self.cam_tasks) - 1:
            self._say_skipped(note)
            self.cam_step(1)                   # the camera steps one after the other
            return
        if k == "summary":
            self.finish()
            return
        if k == "z" and not self.results.get("focus") and self.route_buttons["manual"].isChecked():
            self.set_focus("manual")
            return
        if k == "z" and not self.results.get("focus") and self.focus_group.checkedButton():
            self.results["focus_route"] = "auto" if self.route_buttons["auto"].isChecked() else "motor"
            kind = next(k for k, b in self.focus_buttons.items() if b.isChecked())
            self.set_focus(kind)
            if kind == "manual":
                return
        if k == "z" and self.has_z() and self._z_phase() == "kind":
            self._z_view = "dir" if "z" not in self.results else "set"
            self._enter_z()
            self._next_label()
            return
        if k == "z" and self._z_view is not None and self._z_phase(free=True) != self._z_view:
            self._z_view = None                # the part looked at again is fine: on to the open one
            self._enter_z()
            self._next_label()
            return
        if k == "z" and self._focus_incomplete():
            return
        if k == "z" and self.focus_needs_ok() and self._method_ready():
            if not self._save_focus_choice():
                return
        if k == "z" and not self.results.get("focus_ok") and self.results.get("focus"):
            if not self._store_method({"method": "pending", "axis": self.results["focus"]}):
                return
        if k == "autotest":
            self.auto_answer(True)             # a good result waits: taken over without an extra button
        if k == "scan" and self.scan_measurements() != [tuple(m) for m in self.results.get("scan_measured") or []]:
            if self.scan_measurements() and not self.scan_apply():     # "Weiter" takes typed values over
                self.scroll.ensureWidgetVisible(self.scan_done)        # not saved: stay, the text says so (M5)
                return
        self.status[k] = self.page_result(k)
        if self.status[k] == "skipped":
            self._say_skipped(note)
        target = self._neighbour(k, 1)
        if k == "z":
            if self._focus_return and self.results.get("focus_ok"):
                target = self._focus_return
            self._focus_return = None
        self.go_to(target)

    def page_result(self, k: str) -> str:
        """Status of a page that is left with "Weiter"."""
        if self.page_task_done(k):
            return "done"
        if k == "z" and (self.results.get("focus_method") == "later" or self.results.get("focus") == "unknown"):
            return "open"
        if k == "autotest" and self.settings and not self.homing():
            return "none" if self.homing_known() else "skipped"   # no home switches: nothing to measure
        if k == "autotest" and self._switch_far():
            return "none"                      # switches not beside X0/Y0: nothing to measure there
        if k == "cameras" and len(self.cam_tasks) == 1:
            return "none"                      # no camera in use
        if k == "wifi":
            return "none"                      # stays on USB
        return "skipped"

    def finish(self) -> bool:
        """"Fertig": everything into the device profile; only when that is written the wizard closes (F20)."""
        self.apply_profile()
        if self.profile_changes():
            self._enter_summary(failed=True)
            return False
        self.status["summary"] = "done"
        if not self.save_state(finished=True):
            self.status["summary"] = "open"
            self._enter_summary(failed=True)
            return False
        self.accept()
        return True

    def page_task_done(self, k: str) -> bool:
        """Whether the work of a page was really done ("Weiter" without it counts as skipped)."""
        r = self.results
        if k == "connect":                      # 0 values read is no success (review F02)
            return self.driver() is not None and bool(self.settings) and self.bed_known()
        if k == "origin":
            return "origin" in r
        if k == "autotest":
            return "area" in r
        if k == "z":
            if not r.get("focus"):
                return self.status["z"] == "done" and bool(self._saved_focus_method())
            return bool(r.get("focus_ok") and r.get("focus_method") in self._focus_choices())
        if k == "cameras":
            tasks = getattr(self, "cam_tasks", [])
            return len(tasks) > 1 and all(self._cam_task_done(t) for t in tasks)
        if k == "headcal":
            return self.head_calibration() is not None or (self.head_cam() is None and "head_offset" in r)
        if k == "scan":
            return "scan_offsets" in r
        # choosing it is not enough: the laser has to answer over the Pi
        return k == "wifi" and type(self.driver()).__name__ == "RemoteDriver"

    def _recheck(self) -> None:
        ""
        keys = ("origin", "autotest", "z", "scan") + (("connect", "wifi") if self.driver() is not None else ())
        for k in keys:
            if self.status.get(k) == "done" and not self.page_task_done(k):
                self.status[k] = "open"

    def _neighbour(self, key: str, step: int) -> str:
        """Next/previous page; "Kopfkamera einmessen" only exists when a head camera is configured."""
        i = PAGE_KEYS.index(key) + step
        if 0 <= i < len(PAGE_KEYS) and PAGE_KEYS[i] == "headcal" and not self.has_head_cam():
            self.status["headcal"] = "none"
            i += step
        return PAGE_KEYS[max(0, min(i, len(PAGE_KEYS) - 1))]

    def back(self) -> None:
        if self.held():
            return
        if self.current_key() == "cameras" and self.cam_i > 0:
            self.cam_step(-1)
            return
        if self.current_key() == "headcal" and self.step_back():
            return
        if self.current_key() == "z":
            order = self._z_phases()
            cur = self._z_phase()
            if cur in order and order.index(cur) > 0:
                self._z_view = order[order.index(cur) - 1]      # one part of the focus page back
                self._enter_z()
                self._next_label()
                return
        i = PAGE_KEYS.index(self.current_key())
        if i > 0:
            self.go_to(self._neighbour(PAGE_KEYS[i], -1))

    def fingerprint(self) -> str:
        """Firmware line and steps per mm of the connected controller ("" = not connected/read)."""
        d = self.driver()
        if d is None or not self.settings:
            return ""
        return sw.device_fingerprint(self.settings, getattr(d, "version", ""))

    def resume_problem(self) -> str:
        """M6: why the saved progress must not be continued here ("" = same device)."""
        st = self.saved_state
        if not (st.get("page") in PAGE_KEYS and not st.get("finished")):
            return "none"
        if st.get("fingerprint") and not self.fingerprint():
            return "connect"
        return "other" if self.other_laser() else ""

    FP_NAMES = ("Firmware", "Schritte je mm X", "Schritte je mm Y", "Schritte je mm Z")

    def laser_differences(self) -> list[str]:
        ""
        fp, now = self.saved_state.get("fingerprint") or "", self.fingerprint()
        if not fp or not now:
            return []
        a, b = fp.split("|"), now.split("|")
        if len(a) != len(b):
            return ["Kennung der Steuerung"]
        out = []
        for name, x, y in zip(self.FP_NAMES, a, b):
            x, y = x.split("=")[-1].strip(), y.split("=")[-1].strip()
            if x and y and "?" not in (x, y) and x != y:
                out.append(f"{name} vorher {x}, jetzt {y}")
        return out

    def other_laser(self) -> bool:
        """The connected controller is not the one this profile was set up with (firmware, steps per mm)."""
        return bool(self.laser_differences())

    def _best_fingerprint(self) -> str:
        """The more complete of the saved and the current one (a partly read one never replaces a full one)."""
        now, old = self.fingerprint(), self.saved_state.get("fingerprint") or ""
        if not now and not old:
            return self._fp_seen                # the line is gone: it is still the laser of this run
        return old if old and (not now or now.count("?") > old.count("?")) else now

    def port_id(self) -> str:
        """USB chip / socket of the connection: tells two lasers of the same model apart (review F22)."""
        spec = str(getattr(getattr(self.win, "bridge", None), "spec", "") or "")
        return D.port_id(spec) if spec else ""

    def other_port(self) -> bool:
        a, b = self.saved_state.get("port_id") or "", self.port_id()
        return bool(a and b and a != b)

    def twin_question(self) -> bool:
        ""
        return bool(self.saved_state.get("finished")) and self.other_port()

    def _update_resume(self) -> None:
        why = self.resume_problem()
        st = self.saved_state
        other, twin = self.other_laser(), self.twin_question()
        self.b_new_device.setVisible((other or twin) and self.win is not None)
        self.b_fresh.setText("Es ist derselbe Laser" if other or twin else "Von vorn beginnen")
        self.b_fresh.setVisible(other or twin or why == "")
        self.resume_label.setStyleSheet(_st(NOTE_STYLE) if other or twin else "")
        if other:                               # also after a finished setup: never overwrite the other laser
            self.resume_label.setText(f"Das ist ein anderer Laser als beim letzten Mal unter „{self.profile.name}“. Die "
                                      "alten Ergebnisse werden nicht benutzt. Lege für den neuen Laser ein eigenes "
                                      "Gerät an, sonst werden die Werte des alten überschrieben. Unterschied: "
                                      + "; ".join(self.laser_differences()) + ".")
        elif twin:
            self.resume_label.setText("Der Laser steckt an einem anderen USB-Anschluss als bei der Einrichtung. Ist es "
                                      "derselbe Laser? Für einen zweiten, baugleichen Laser lege ein eigenes Gerät an.")
        elif why == "connect":
            self.resume_label.setText(f"Du warst zuletzt auf der Seite „{PAGE_NAMES[st['page']]}“. Verbinde zuerst "
                                      "deinen Laser, dann geht es dort weiter.")
        elif why == "":
            from .texts import t
            text = t("setup.resume.ask", device=self.profile.name, page=PAGE_NAMES[st['page']])
            if self.other_port():
                text += " " + t("setup.resume.other_port")
            self.resume_label.setText(text)
        from .texts import t as _t
        self.b_resume.setVisible(why == "" and not (other or twin))
        if why == "":
            self.b_resume.setText(_t("setup.resume.go", page=PAGE_NAMES[st['page']]))
        self.resume_box.setVisible(other or twin or why != "none")
        if (hasattr(self, "rb_old") and self.win is not None and why == "" and not (other or twin)
                and self.who_open() and self.driver() is not None):


            self.rb_old.blockSignals(True)
            self.rb_old.setChecked(True)
            self.rb_old.blockSignals(False)
            self.name_box.setVisible(False)
        if hasattr(self, "rb_old") and self.win is not None and not self.rb_old.isChecked():
            self.resume_box.setVisible(False)       # the saved progress belongs to the device that exists
        if hasattr(self, "nav") and hasattr(self, "stack"):
            self._refresh_nav()                 # the list marks where the saved progress stopped

    def new_device(self) -> bool:
        """An own profile for a laser that is not the one of the current profile, then connect again."""
        if self.win is None or self.moving:
            return False
        spec = str(getattr(self.win.bridge, "spec", "") or "")
        p = DeviceProfile(name="Neuer Laser", focus_setup={"method": "pending"})
        try:
            name = D.create(p).name
            if self.win.switch_device(name) is False:
                D.remove(name)
                return False
        except (OSError, ValueError) as e:
            self._say(f"Gerät nicht angelegt: {e}")
            return False
        self._model_matches = []
        self.profile = self.win.device
        self.log.append(t("guide.created"))
        self.saved_state, self._own_taken, self._fp_seen = {}, False, ""
        self.settings, self.proposal, self._auto_read = {}, None, False
        self.results.clear()
        self.status = {k: "open" for k in PAGE_KEYS}
        self._update_resume()
        return self.connect_to(spec) if spec else True

    def resume(self) -> None:
        if self._area_pending():
            self.scroll.ensureWidgetVisible(self.area_editor)
            return
        if self.resume_problem():
            self._update_resume()
            return
        st = self.saved_state
        self._take_saved()
        page = st.get("page")
        if page == "headcal" and not self.has_head_cam():
            page = "cameras"
        self.go_to(page)
        if page == "cameras" and st.get("cam_task"):
            names = [[w, c.name if c is not None else ""] for w, c in self.cam_tasks]
            if st["cam_task"] in names:
                self.cam_i = names.index(st["cam_task"])
                self._show_cam_task()

    def start_fresh(self) -> None:
        """"Von vorn beginnen" / "Es ist derselbe Laser": the old progress is history."""
        if self.twin_question() and not self.other_laser():
            data = dict(self.saved_state, port_id=self.port_id())       # same laser, new socket: stays finished
            if self._write_state(data):
                self.saved_state = data
                self.resume_box.setVisible(False)
            return
        self.saved_state = {}
        self.resume_box.setVisible(False)
        self.save_state()

    def _take_saved(self) -> None:
        """The saved ticks and results into this run (once)."""
        st = self.saved_state
        for k, v in (st.get("status") or {}).items():
            if k in self.status and v in STATUS_TEXT:
                self.status[k] = v
        res = st.get("results") or {}
        if isinstance(res, dict):
            self.results.update(res)
            if not self._restore_profile_focus():
                self.results.pop("focus_ok", None)
                self.results.pop("lift_checked", None)
                if self.status.get("z") == "done":
                    self.status["z"] = "open"
            if self.results.get("headcal_step") == 2 and self.hc_draft is None:
                self.results["headcal_step"] = 1    # a lost photo does not mean the crosses disappeared
            if not self.results.get("headcal_step"):
                self.results.pop("headcal_spots", None)     # set but not burnt: chosen again
        if self.driver() is not None and not self.settings:
            self.read_values()
        elif self.settings:
            self._update_proposal()
        self._show_typed_bed()
        self.resume_box.setVisible(False)

    _own_taken = False          # gone on from the first page with the laser connected: saved on, also without the line
    _fp_seen = ""               # the laser of this run, as it was read last

    def save_state(self, finished: bool = False) -> bool:
        """True only when it stands in the file."""
        self._fp_seen = self.fingerprint() or self._fp_seen
        if self._laser_unknown():
            return False            # never over the progress of a laser that may be this one
        if self.identity_open() or (self.current_key() == "connect" and self.saved_state and not finished):
            return False            # the saved progress stays until the user goes on or starts anew
        data = {"version": 1, "page": self.current_key(), "status": dict(self.status),
                "results": self._json_results(), "finished": bool(finished),
                "device": getattr(self.profile, "name", ""),
                "fingerprint": self._best_fingerprint(),
                "port_id": self.port_id() or self.saved_state.get("port_id", "")}
        if data["page"] == "cameras" and self.cam_i < len(self.cam_tasks):
            what, cam = self.cam_tasks[self.cam_i]
            data["cam_task"] = [what, cam.name if cam is not None else ""]
        return self._write_state(data)

    def _write_state(self, data: dict) -> bool:
        path = state_path(data.get("device") or "Laser")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(path + ".tmp", path)         # never half a file
        except OSError as e:
            self.log.append(f"Stand nicht gespeichert: {e}")
            return False
        return True

    def _json_results(self) -> dict:
        out = {}
        for k, v in self.results.items():
            try:
                json.dumps(v)
                out[k] = v
            except (TypeError, ValueError):
                pass
        return out

    # ------------------------------------------------------------ connection
    def connect_to(self, spec: str) -> bool:
        if self.win is None:
            return self.driver() is not None
        if self.driver() is None:
            before = getattr(self.win, "_no_auto_home", False)
            self.win._no_auto_home = True       # the assistant has its own page for it, and the values are read next
            try:
                self.win.connect_device(spec)
            finally:
                self.win._no_auto_home = before
        ok = self.driver() is not None
        if ok:
            self.read_values()
        self._enter_connect()
        return ok

    def find_laser(self) -> None:
        if self.win is None:
            return
        self.find_state.setVisible(False)
        scene = self.page_scenes.get("connect")
        if scene is not None:
            scene.transfer(True)
        try:
            found = self.win.find_my_laser()
        finally:
            if scene is not None:
                scene.transfer(False)
        if found is None:
            return
        self.found_unsupported = ""
        if not found:
            key, vals = D.none_found("setup.find.none")
            self.log.append(t(key, **vals))
            self.find_state.setText(t(key, **vals))
            self.find_state.setVisible(True)
            return
        f = found[0]
        if len(found) > 1 and not _no_prompts():
            items = [f"{x['port']}  {x.get('info', '')}" for x in found]
            pick, ok = QInputDialog.getItem(self, "Laser suchen", "Welcher ist es?", items, 0, False)
            if not ok:
                return
            f = found[items.index(pick)]
        self._found(f)

    # ---- which laser: a new device is made here, in the wizard itself
    def _init_who(self, existing: bool = False) -> None:
        """Called once after the pages exist. No main window (tests of the pages): the profile given.
        A fresh installation (one device, never set up): no question, the laser gets its name here.
        Else the page asks: a new laser, or the device that exists once more."""
        self._who_ready = True
        if self.win is None:
            self.who_box.setVisible(False)
            self.rb_old.setChecked(True)
            return
        from .texts import t
        self.rb_old.setText(t("setup.who.old", device=self.profile.name))
        fresh = self._fresh_default()
        self.who_box.setVisible(not fresh and not existing)
        if existing or _no_prompts():
            self.rb_old.setChecked(True)
        elif fresh:
            self.rb_new.setChecked(True)
        self._who_changed()

    def _fresh_default(self) -> bool:
        """Only the device AxolBeam made by itself at the first start, and it was never set up."""
        try:
            return (len(D.names()) == 1 and not self.saved_state
                    and self.profile.name == DeviceProfile().name)
        except Exception:  # noqa: BLE001
            return False

    def new_mode(self) -> bool:
        return self.win is not None and self.rb_new.isChecked()

    def who_open(self) -> bool:
        """The question "new laser or this device?" is still to be answered."""
        return self.win is not None and not self.rb_new.isChecked() and not self.rb_old.isChecked()

    def _who_changed(self) -> None:
        if not getattr(self, "_who_ready", False):
            return
        if not self.new_mode():
            self._pending_found = None
            self.name_box.setVisible(False)
        elif self.driver() is not None and self.win is not None and not self._pending_found:
            # already connected (to the device that exists): this laser is the new one, it only needs its name
            spec = str(getattr(self.win.bridge, "spec", "") or "")
            f = {"port": spec, "firmware": self.profile.firmware, "baud": self.profile.baud}
            self.win.disconnect_device()
            self.settings, self.proposal, self._auto_read = {}, None, False
            self._found(f)
            return
        self._update_resume()
        if self.current_key() == "connect":
            self._enter_connect()

    def _found(self, f: dict) -> bool:
        """A controller was found (or the simulator chosen). A new laser gets its name first."""
        if not self.new_mode():
            return self.connect_to("sim") if f.get("port") == "sim" else self.use_found(f)
        from ..core.dialect import FIRMWARES, LIVE
        fw = f.get("firmware") or ""
        if fw and fw not in LIVE:
            self.found_unsupported = FIRMWARES.get(fw, fw)
            self._enter_connect()
            return False
        import re
        port = str(f.get("port", ""))
        self.log.append(t("guide.found", port=port if re.fullmatch(r"COM\d+|sim", port, re.I) else "USB"))
        self._pending_found = dict(f)
        self.name_box.setVisible(True)
        self._enter_connect()
        self.dev_name.setFocus()
        return True

    def create_named(self) -> bool:
        """"Gerät anlegen": the found laser becomes a device of its own with the typed name, then connect."""
        f, name = self._pending_found, self.dev_name.text().strip()
        if not f or not name or self.win is None:
            return False
        from .devices_ui import CreateDeviceDialog
        dlg = CreateDeviceDialog(self, None if f.get("port") == "sim" else f)      # its rules, not shown
        dlg.name.setText(name)
        prof = dlg.profile()
        if not self._adopt(prof):
            return False
        self._model_matches = f.get("model_matches") or suggestions(str(f.get("info", "")))
        return self.connect_to("sim") if f.get("port") == "sim" else self.use_found(f)

    def create_manually(self) -> bool:
        """"Von Hand anlegen": the same window as in "Geräte...", for a laser the search does not find."""
        if self.win is None or self.moving:
            return False
        from .devices_ui import CreateDeviceDialog
        dlg = CreateDeviceDialog(self)
        self._manual_dlg = dlg
        if _no_prompts() or not dlg.exec():
            return False
        prof = dlg.profile()
        if not self._adopt(prof):
            return False
        return self.connect_to(prof.address) if prof.address and prof.connection == "serial" else True

    def _adopt(self, prof) -> bool:
        """Make the profile a device, switch to it and start the wizard for it with nothing saved."""
        old, drop = D.active(), self._fresh_default()
        try:
            name = D.create(prof).name
            if self.win.switch_device(name) is False:
                D.remove(name)
                return False
            if drop and old and old != name:
                D.remove(old)


            D.make_default(name)
        except (OSError, ValueError) as e:
            self._say(f"Gerät nicht angelegt: {e}")
            return False
        self._model_matches = []
        self.profile = self.win.device
        self.log.append(t("guide.created"))
        self.saved_state, self._own_taken, self._fp_seen = {}, False, ""
        self.settings, self.proposal, self._auto_read = {}, None, False
        self.results.clear()
        self.status = {k: "open" for k in PAGE_KEYS}
        self._pending_found = None
        self.name_box.setVisible(False)
        self.rb_old.setText(t("setup.who.old", device=self.profile.name))
        self.rb_old.setChecked(True)
        self.who_box.setVisible(False)
        self._update_resume()
        return True

    def use_found(self, f: dict) -> bool:
        """Connect to a controller the search found, with the kind it reported (review F21)."""
        from ..core.dialect import FIRMWARES, LIVE
        fw = f.get("firmware") or ""
        if fw and fw not in LIVE:
            self.found_unsupported = FIRMWARES.get(fw, fw)
            self._enter_connect()
            return False
        self._model_matches = f.get("model_matches") or suggestions(str(f.get("info", "")))
        baud = int(f.get("baud") or 0) or int(getattr(self.profile, "baud", 115200))
        if (fw and getattr(self.profile, "firmware", fw) != fw) or baud != int(getattr(self.profile, "baud", baud)):
            old = (self.profile.firmware, self.profile.baud)
            self.profile.firmware, self.profile.baud = fw or self.profile.firmware, baud
            if not self._save_profile():
                self.profile.firmware, self.profile.baud = old
                return False
        return self.connect_to(f["port"])

    _read_waits = False
    _read_active = False

    def _read_after_home(self) -> None:
        self._read_waits = False
        if self.driver() is not None:
            self.read_values()
            if not self._read_waits:
                self._enter_connect()
        self._update_nav_lock()

    def read_values(self) -> bool:
        if self._read_active or self._closing:
            return False
        d = self.driver()
        if d is None:
            self._enter_connect()
            return False
        if (getattr(d, "homing_active", False) is True
                or any(o[0] is d for o in list(getattr(self.win, "_bg_orders", None) or ()))):
            # the controller answers only after the zero run, and the window would take no STOP until then. Any order
            # on its way may be one, or bring one
            if not self._read_waits:
                self._read_waits = True
                self._update_nav_lock()
                QTimer.singleShot(300, self._read_after_home)
            self.conn_label.setText(t("setup.read_later"))
            self.conn_label.setStyleSheet(_st(NOTE_STYLE))
            return False
        stops = getattr(d, "stop_count", 0)

        def collect():
            raw = dict(d.settings())
            for _ in range(2):
                if getattr(d, "stop_count", 0) != stops:
                    break
                again = d.settings()
                if set(again) == set(raw):
                    break
                raw.update(again)
            return raw

        self._read_active = True
        self._update_nav_lock()
        try:
            try:
                raw = beside(d, collect)
            finally:
                self._read_active = False
                if not self._closing:
                    self._update_nav_lock()
            if self._closing or self.driver() is not d:
                return False
            if getattr(d, "stop_count", 0) != stops:
                raise RuntimeError(t("beside.running"))
        except Exception as e:  # noqa: BLE001
            if self._closing or self.driver() is not d:
                return False

            self.settings = {}
            self._auto_read = True
            self.status["connect"] = "open"
            self._update_proposal()
            self._enter_connect()
            self._refresh_nav()
            self._update_safety()
            self.conn_label.setText(f"Werte konnten nicht gelesen werden: {e}")
            self.conn_label.setStyleSheet(_st(WARN_STYLE))
            return False
        vals = {}
        for k, v in raw.items():
            try:
                f = float(v)
                if math.isfinite(f):
                    vals[int(k)] = f
            except (TypeError, ValueError):
                pass
        self.settings = vals
        self.log.append(t("guide.values", values=" · ".join(f"${k}={num(vals[k])}" for k in
                                                           (130, 131, 132, 110, 111) if k in vals) or "–"))
        self._update_proposal()
        self._enter_connect()
        self._update_resume()
        return True

    def _update_proposal(self) -> None:
        self.proposal = sw.propose(self.settings)
        if "has_z" in self.results:
            self.proposal.has_z = bool(self.results["has_z"])
        self._fill_values()
        w, h = self.bed()
        self.sketch.set_size(w, h)

    # ------------------------------------------------------------ page entries
    def _enter_connect(self) -> None:
        d = self.driver()
        found = getattr(self, "found_unsupported", "")
        danger = d is None and getattr(self.win, "_beam_unknown", False) is True
        if danger:                              # not "switch it on and search": the line below says why
            text, style = t("setup.connect.beam"), WARN_STYLE
        elif d is None and found:
            text, style = (f"Gefunden: {found}. Diese Steuerung kann AxolBeam nicht direkt bedienen. Du kannst "
                           "Aufträge zeichnen und als G-Code-Datei speichern. Dieser Assistent geht nur mit Lasern, die "
                           "GRBL sprechen."), WARN_STYLE
        elif d is None and self.who_open():
            text, style = t("setup.who.first"), NOTE_STYLE
        elif d is None and getattr(self, "_pending_found", None):
            f = self._pending_found
            text, style = (t("setup.name.found_sim") if f.get("port") == "sim" else
                           t("setup.name.found", port=f.get("port", ""))), OK_STYLE
        elif d is None:
            text, style = t("setup.usb.connect"), NOTE_STYLE
        elif self.settings:
            text, style = ("✓ Der Simulator ist verbunden." if self.is_simulator() else
                           "✓ Dein Laser ist verbunden."), OK_STYLE
        else:
            text, style = ("⚠ Verbunden, aber die Steuerung hat keine Werte geliefert. Fläche, Tempo und Homefahrt sind "
                           "deshalb unbekannt; AxolBeam fährt dann nicht von allein."), NOTE_STYLE
        if self._read_waits:
            text, style = t("setup.read_later"), NOTE_STYLE
        self.conn_label.setText(text)
        self.conn_label.setStyleSheet(_st(style))
        can = d is None and self.win is not None and not danger
        self.b_find.setVisible(can and not self._pending_found and self.current_key() == "connect")
        self.b_sim.setVisible(can and bool(os.environ.get("AXOLBEAM_DEV")))
        for b in (self.b_find, self.b_sim):
            b.setEnabled(not self.who_open())
        if d is not None and not self.settings and not getattr(self, "_auto_read", False):
            self._auto_read = True
            self.read_values()          # read-only ($$), once
        self.b_read.setVisible(d is not None and not self.settings)
        self._show_typed_bed()
        self._fill_card()
        if self.current_key() == "connect":
            self._next_label()

    def _show_typed_bed(self) -> None:
        ""
        for sb, val in zip((self.bed_w, self.bed_h), self.results.get("user_bed") or ()):
            sb.blockSignals(True)
            sb.setValue(float(val))
            sb.blockSignals(False)

    def _fill_values(self) -> None:
        """Card with the facts, the problems in red; all values stay behind the "i"."""
        self._fill_card()
        have = bool(self.settings)
        self.details_row.setVisible(have)
        if not have:
            self.b_details.setChecked(False)
        warns = [item.warning for item in self.proposal.items if item.warning and item.key != "area"]
        self.values_warn.setText("⚠ " + "\n\n⚠ ".join(plain(w) for w in warns) if warns else "")
        self.values_warn.setToolTip("\n".join(warns))
        self.values_warn.setVisible(bool(warns) and have)
        rows = []
        for item in self.proposal.items:
            unit = {"speed": " mm/min", "accel": " mm/s²"}.get(item.key, "")
            if item.key == "area" and self.proposal.width and self.proposal.height:
                val = f"{self.proposal.width:g} × {self.proposal.height:g} mm"
            elif item.value is not None:
                val = f"{_fmt(item.value)}{unit}"
            else:
                val = "–"
            rows.append((tr(item.label), tr(val), tr(item.text)))
        self._fill_table(self.values_table, rows)
        self.values_table.resizeRowsToContents()
        self._fill_table(self.raw_table, [(f"${k}", tr(sw.SETTING_NAMES.get(k, "")), f"{self.settings[k]:g}")
                                          for k in sorted(self.settings)])

    @staticmethod
    def _fill_table(table: QTableWidget, rows: list) -> None:
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, t in enumerate(row):
                it = QTableWidgetItem(t)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                table.setItem(r, c, it)

    # ------------------------------------------------------------ moving (S1, S4, S6)
    def _ready(self, d, homing: bool = False) -> bool:
        if not self._checked and sw.needs_checklist(self.is_simulator()):
            if not self.checklist():
                return False
            self._checked = True
        if homing:
            return True
        try:
            sw.prepare(d)
        except Exception as e:  # noqa: BLE001 - GrblError from the alarm check
            self._say(f"{e}\nAuf der Seite „Nullpunkt“ kannst du die Homefahrt fahren.", "Nicht bereit")
            return False
        warn = self.negative_frame(d)
        if warn:
            self._say(warn, "Nicht bereit")
            return False
        return True

    def negative_frame(self, d) -> str:
        """The tests move between 0 and $130/$131. A stock GRBL that homes without "force set
        origin" works at negative coordinates: then nothing may move (decided in the core,
        sw.frame_problem; send_step refuses the same by itself)."""
        mp = sw.machine_position(getattr(d, "status", None))
        if mp is None:
            return ""
        return sw.frame_problem(mp, self.settings)

    def checklist(self) -> bool:
        """S6: before the first move on a real machine: the checklist right on the page (no own window).
        True when every item is ticked; else the page shows the list and nothing moves."""
        if self.checklist_hook is not None:
            return bool(self.checklist_hook())
        if self.checklists and self.checklists[0].all_checked():
            return True
        self._update_safety()
        self.log.append("Checkliste noch nicht abgehakt")
        return False

    def bounds(self) -> sw.Bounds:
        """What the core checks every step against: read travel, margin, slow and fast feed."""
        w, h = self.bed()
        fast = max(self.settings.get(110, 0) or 0, self.settings.get(111, 0) or 0) \
            or max(self.profile.max_speed_x, self.profile.max_speed_y)
        return sw.Bounds(float(w), float(h), sw.MARGIN, max(self.feed, sw.SLOW_FEED_MAX), float(fast),
                         homing=self.homing())

    def run_step(self, step: sw.Step, on_done, bounds: sw.Bounds | None = None) -> bool:
        """Start one step (the click on "Fahren" is the confirmation, S1). on_done(stopped)
        is called from the GUI thread when the head stands again; stopped=True also after an
        alarm, a lost connection, a silent controller or a failed send (the reason is in
        stop_reason). The jogs are sent from a worker thread (review N2): the window and its
        STOP button stay usable while the controller answers."""
        if self.moving:
            return False
        if step.kind in ("check", "manual"):
            on_done(False)
            return True
        d = self.driver()
        if d is None:
            self._say("Nicht verbunden.")
            return False
        if self._search_runs(d):
            return False
        if step.kind != "home" and not self.bed_known():
            self._say(BED_UNKNOWN)
            return False
        if not self._ready(d, homing=step.kind == "home"):
            return False
        if step.kind == "home" and not (self._auto_state == "running" and self._auto_yes) and not self._probe_free():
            return False                        # the test of the area asks once, at its click: that yes is noted
        w, h = self.bed()
        b = bounds or self.bounds()
        if step.kind != "home":
            problems = (sw.check_probe(step) if step.kind == "probe" else
                        sw.check_steps([step], b.width, b.height, b.margin, slow=b.slow, fast=b.fast))
            if problems:
                self._say("Schritt nicht gefahren (Sicherheitsprüfung):\n" + "\n".join(problems))
                return False
            if not self._position_ready(d):
                return False
            why = sw.refuse_reason(d, step, b)
            if why:
                self._say(f"Fahrt nicht möglich: {why}", "Nicht bereit")
                return False
        d.travel = (w, h)           # the wizard works with the read travel (S7 keeps the margin)
        self._stopped = False
        self.stop_reason = ""
        self._on_done = on_done
        self._thread_err = []
        self._step = step
        self._seq0 = None
        self._limit = None
        self.probe_hit = None
        self.probe_error = ""

        stops = sw.arm(d)           # a STOP from now on counts, even before the worker runs
        self._timer.setInterval(20 if step.kind == "probe" else 100)     # the Pn: signal is polled

        def work():
            try:
                sw.send_step(d, step, confirmed=True, bounds=b, stops=stops)
            except Exception as e:  # noqa: BLE001
                self._thread_err.append(e)
        self._thread = threading.Thread(target=work, daemon=True, name="setup-step")
        self._set_moving(True)
        self._thread.start()
        self.log.append(f"Fahrt: {step.label}")
        self._watch_start()
        self._timer.start()
        return True

    def _search_runs(self, d) -> bool:
        """The camera search of the main window drives: no step on top of it."""
        why = self.win.search_blocks(d) if hasattr(self.win, "search_blocks") else ""
        if why:
            self._say(why)
        return bool(why)

    def _probe_free(self) -> bool:
        """The one question before a zero run (home_free of the main window)."""
        if self.win is None or not hasattr(self.win, "home_free") or self.win.home_free(self):
            return True
        self._update_safety()
        return False

    def run_custom(self, fn, label: str, on_done) -> bool:
        """A small move outside the step lists (Z steps): fn(driver) queues it."""
        if self.moving:
            return False
        d = self.driver()
        if d is None:
            self._say("Nicht verbunden.")
            return False
        if self._search_runs(d) or not self._ready(d):
            return False
        self._stopped = False
        self.stop_reason = ""
        self._on_done = on_done
        self._thread = None
        self._step = None
        try:
            fn(d)
        except Exception as e:  # noqa: BLE001
            self._say(f"Fahrt nicht möglich: {e}")
            return False
        self._set_moving(True)
        self.log.append(f"Fahrt: {label}")
        self._seq0 = sw.status_count(d)
        self._watch_start()
        self._timer.start()
        return True

    def _position_ready(self, d) -> bool:
        """M4/M5: X/Y moves only with a known position. With homing: after a zero run since
        the last connect/reset/alarm. Without homing: the user confirms once (until the next
        reset) that the head stood in the zero corner at power-on."""
        homing = self.homing()
        if homing:
            if not getattr(d, "homed", False):
                self._update_safety()          # "Homefahrt" appears right on the page
                if not self._flash_home_bar():
                    self._say(sw.NEED_HOMING, "Bitte zuerst Homefahrt")
                else:
                    self.log.append(sw.NEED_HOMING)
                return False
            return True
        if getattr(d, "manual_zero", False):
            return True
        if not self.confirm("Kopf in die Nullpunkt-Ecke", sw.MANUAL_ZERO_QUESTION):
            self._say(sw.NEED_MANUAL_ZERO, "Kopf in die Nullpunkt-Ecke")
            return False
        sw.confirm_manual_zero(d)
        self._show_manual_zero()
        return True

    def _flash_home_bar(self) -> bool:
        """Highlight the "Homefahrt" bar of the page in front instead of a message box. False: no bar there."""
        bar = self.home_bars.get(self.current_key()) if hasattr(self, "stack") else None
        if bar is None or not bar.isVisible():
            return False
        bar.highlight(True)
        return True

    def confirm_manual_zero(self) -> None:
        """Button on the zero point page (no homing): head pushed into the zero corner, machine on."""
        d = self.driver()
        if d is None:
            self._say("Nicht verbunden.")
            return
        if getattr(self.profile, "no_limit_switches", False) and str(getattr(d.status, "state", "")).startswith("Alarm"):
            try:                        # $22=1 without switches: the controller waits locked for a homing run
                d.unlock()
                d.query_status()
            except Exception as e:  # noqa: BLE001
                self._say(f"Sperre nicht aufgehoben: {e}")
                return
        sw.confirm_manual_zero(d)
        self._show_manual_zero()
        self._update_safety()
        if self.current_key() == "origin" and "origin" not in self.results:
            self._ask_home_corner()             # the head stands in the zero corner: which one?

    def _show_manual_zero(self) -> None:
        self.manual_zero_label.setText("Bestätigt: Der Kopf stand beim Einschalten in der Nullpunkt-Ecke. Nach "
                                       "einem STOP mit Reset, einem Alarm oder neuem Verbinden fragt der Assistent "
                                       "noch einmal.")
        self.manual_zero_label.setStyleSheet(_st(OK_STYLE))

    def _set_moving(self, on: bool) -> None:
        self.moving = on
        for b in (self.b_next, self.b_back, self.b_home, self.b_origin_restart, self.b_auto_start,
                  self.b_manual_zero, self.b_z_test, self.b_scan_burn, self.b_hc):
            if on:
                b.setProperty("_was_enabled", b.isEnabled())
                b.setEnabled(False)
            else:
                was = b.property("_was_enabled")
                b.setEnabled(True if was is None else bool(was))
        self._update_nav_lock()

    # M3: how long the controller may stay silent during a move, and the reserve on top of
    # the driving time of a step
    SILENT_SECONDS = 5.0
    MOVE_TIME_FACTOR = 2.0
    MOVE_RESERVE_SECONDS = 30.0

    def _silent_text(self) -> str:
        """The message when no status report came for SILENT_SECONDS, worded for the connection in use."""
        d = self.driver()
        pi = type(d).__name__ == "RemoteDriver"
        where = ("Bitte prüfen, ob der Raspberry Pi läuft und im WLAN ist, dann neu verbinden"
                 if pi else "Bitte USB-Kabel und Steuerung prüfen, dann neu verbinden")
        return (f"Seit {self.SILENT_SECONDS:g} s kam keine Rückmeldung vom Laser. Zur Sicherheit wurde die Fahrt "
                f"gestoppt. {where} und die Position prüfen.")

    def _watch_start(self) -> None:
        import time
        self._t0 = time.monotonic()
        d = self.driver()
        self._last_seq = sw.status_count(d) if d is not None else 0
        self._last_seq_t = self._t0

    def _poll(self) -> None:
        import time
        if not self.moving:
            self._timer.stop()
            return
        d = self.driver()
        now = time.monotonic()
        if self._thread is not None:
            if self._thread.is_alive():
                if d is None or sw.motion_state(d) == "lost":
                    self._end("Die Verbindung zur Steuerung ist während der Fahrt abgebrochen. Die Fahrt gilt "
                              "als abgebrochen; bitte neu verbinden und die Position prüfen (Homefahrt).")
                    return
                seq = sw.status_count(d)
                homing = self._step is not None and self._step.kind == "home"
                if seq != self._last_seq or homing:
                    # GRBL answers no "?" while it homes ($H has its own 2 min limit)
                    self._last_seq, self._last_seq_t = seq, now
                elif now - self._last_seq_t > self.SILENT_SECONDS:
                    self._end(self._silent_text(), cancel=True, hard=True)
                return
            step, self._thread = self._step, None
            if self._thread_err and not self._stopped:
                e = self._thread_err[0]
                if step is not None and step.kind == "probe" and d is not None and sw.motion_state(d) != "lost":
                    # the probe jog was refused (error:15 with soft limits, not Idle ...): no measuring, no stop
                    self.probe_error = str(e)
                    self.log.append(f"Messfahrt nicht möglich: {e}")
                    self._finish()
                    return
                if step is not None and step.kind == "home":
                    self._end(f"Homefahrt nicht fertig: {e}")
                    return
                if d is None or sw.motion_state(d) == "lost":
                    self._end(f"Die Verbindung zur Steuerung ist abgebrochen: {e}")
                    return
                # N1: send_step cancelled what was already queued; wait until the head stands
                self._stopped = True
                self.stop_reason = f"Fahrt nicht möglich: {e}"
                self._say(self.stop_reason, "Fahrt abgebrochen")
                self._settle = True
                self._seq0 = sw.status_count(d)
                self._watch_start()
                return
            if step is None or step.kind == "home" or not step.moves or d is None:
                if d is None and not self._stopped:
                    self._end("Die Verbindung zur Steuerung ist abgebrochen.")
                    return
                self._finish()
                return
            self._seq0 = sw.status_count(d)
            start = sw.machine_position(getattr(d, "status", None))
            self._limit = sw.step_seconds(step, start) * self.MOVE_TIME_FACTOR + self.MOVE_RESERVE_SECONDS
            self._watch_start()
            return
        state = sw.motion_state(d, self._seq0)
        seq = sw.status_count(d) if d is not None else 0
        if seq != self._last_seq:
            self._last_seq, self._last_seq_t = seq, now
            if getattr(self, "_auto_state", "") == "running":
                self.auto_sketch.head = sw.machine_position(getattr(d, "status", None))
                self.auto_sketch.update()
        if getattr(self, "_settle", False):
            if (not self._stopped and state == "alarm" and self.probe_hit is not None
                    and self._step is not None and self._step.kind == "probe"
                    and getattr(d, "alarm", None) in (None, 1, 3)
                    and not _other_xy(getattr(getattr(d, "status", None), "pins", "") or "", self._step.axis)):



                self._settle = False
                self.log.append("Endschalter-Alarm nach der Messung: erwartet, Kopf steht")
                self._finish()
                return
            if not self._stopped and (state in ("lost", "alarm") or now - self._last_seq_t > self.SILENT_SECONDS):
                self._settle = False
                self._end("Stillstand nicht bestätigt. Bitte Maschine prüfen.", cancel=True, hard=True)
                return
            if state in ("done", "alarm", "lost") or now - self._last_seq_t > self.SILENT_SECONDS:
                self._settle = False
                self._finish()
            return
        if not self._stopped and self._step is not None and self._step.kind == "probe" and state not in ("lost", "wait"):
            if self._probe_poll(d, state):
                return
        if state == "lost":
            self._end("Die Verbindung zur Steuerung ist während der Fahrt abgebrochen. Die Fahrt gilt als "
                      "abgebrochen; bitte neu verbinden und die Position prüfen (Homefahrt).")
            return
        if state == "alarm":
            code = getattr(d, "alarm", None)
            from ..grbl import codes
            what = f"ALARM:{code} ({codes.describe_alarm(code)})" if code is not None else "Alarm"
            self._end(f"Die Steuerung meldet {what}. Die Fahrt ist abgebrochen, die Position ist nicht mehr "
                      "sicher. Bitte zuerst die Homefahrt (Seite „Nullpunkt“) bzw. den Kopf von Hand in die "
                      "Nullpunkt-Ecke schieben, dann den Schritt neu fahren.")
            return
        if now - self._last_seq_t > self.SILENT_SECONDS:
            self._end(self._silent_text(), cancel=True, hard=True)
            return
        if self._limit is not None and now - self._t0 > self._limit:
            self._end(f"Die Fahrt dauert ungewöhnlich lange (über {self._limit:.0f} s). Der Assistent hat STOP "
                      "gesendet. Bitte die Maschine prüfen.", cancel=True)
            return
        if state == "done":
            st = self._step
            if st is not None and st.moves:
                pos = sw.machine_position(getattr(d, "status", None))
                last = st.moves[-1]
                if pos is None or abs(pos[0] - last.x) + abs(pos[1] - last.y) > 0.5:
                    if now - self._t0 < 2.0:
                        return  # late Idle report from before the jog
                    self._end("Zielposition nicht bestätigt. Bitte Maschine prüfen.", cancel=True)
                    return
            self._finish()

    def _probe_poll(self, d, state: str) -> bool:
        """A probe against the home switch: the hard-limit alarm (or Pn: with $21=0) is the expected end,
        not an error. probe_hit = machine position at that moment (None: the switch did not trip)."""
        ax = self._step.axis
        i = 0 if ax == "x" else 1
        if state == "alarm":


            if getattr(d, "alarm", None) not in (1, 3):
                return False
            try:
                st = d.query_status(1.0)
            except Exception:
                return False
            pos = sw.machine_position(st)
            if (self._stopped or st.state != "Alarm" or pos is None or
                    _other_xy(getattr(st, "pins", ""), ax) or
                    not -sw.PROBE_MAX <= pos[i] <= sw.PROBE_START_MAX):
                return False
            self.probe_hit = float(pos[i])
            self.log.append(f"Endschalter {ax.upper()} ausgelöst bei {self.probe_hit}")
            self._finish()
            return True
        st = getattr(d, "status", None)
        pins = (getattr(st, "pins", "") or "").upper()
        mine = ax.upper() in pins
        if _other_xy(pins, ax) or (mine and (sw.machine_position(st) is None or
                                             getattr(st, "state", "") not in ("Jog", "Run", "Idle"))):
            self._end("Unerwartetes Schaltersignal. Bitte Maschine prüfen.", cancel=True, hard=True)
            return True
        if mine and self.probe_hit is None:
            pos = sw.machine_position(st)
            try:
                d.jog_cancel()                    # no hard limit ($21=0): stop the probe ourselves
            except Exception:
                self._end("Stillstand nicht bestätigt. Bitte Maschine prüfen.", cancel=True, hard=True)
                return True
            self.probe_hit = float(pos[i])
            self.log.append(f"Endschalter {ax.upper()} meldet Pn bei {self.probe_hit}")
            self._settle = True
            return True
        if state == "done":
            import time
            pos = sw.machine_position(st)
            target = self._step.moves[0].x if ax == "x" else self._step.moves[0].y
            if (pos is None or pos[i] > target + 0.05) and time.monotonic() - self._t0 < 2.0:
                return True                      # an Idle report from before the jog started: wait
            self.log.append(f"Endschalter {ax.upper()} nicht ausgelöst")
            self._finish()
            return True
        return False

    def _end(self, why: str, cancel: bool = False, hard: bool = False) -> None:
        """The step did not end normally (M1-M3): stop if needed, say why, free the buttons;
        the page gets stopped=True and asks no next question."""
        self._stopped = True
        self.stop_reason = why
        if cancel:
            d = self.driver()
            if d is not None:
                try:
                    sw.stop(d, hard=hard, wait=False)
                except Exception:  # noqa: BLE001
                    pass
                self.log.append("STOP" + (" (Halt und Reset)" if hard else ""))
        self._say(why, "Fahrt abgebrochen")
        self._write_trace(why)
        self._finish()

    def _write_trace(self, why: str) -> None:
        """What led to an aborted move, into <config>/logs/setup_wizard.log (nothing leaves the computer)."""
        try:
            import time as _time
            d = self.driver()
            st = getattr(d, "status", None)
            folder = os.path.join(D.config_dir(), "logs")
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "setup_wizard.log"), "a", encoding="utf-8") as fh:
                fh.write(f"{_time.strftime('%Y-%m-%d %H:%M:%S')}  {why}\n"
                         f"  Seite {self.current_key()}, Schritt {getattr(self._step, 'label', '')!r} "
                         f"({getattr(self._step, 'kind', '')}), Alarm {getattr(d, 'alarm', None)}, "
                         f"Status {getattr(st, 'state', '')}, Pn {getattr(st, 'pins', '')}, "
                         f"Position {sw.machine_position(st)}, Messpunkt {getattr(self, 'probe_hit', None)}\n"
                         + "".join(f"  {line}\n" for line in self.log[-12:]))
        except Exception:  # noqa: BLE001
            pass

    def _finish(self) -> None:
        self._timer.stop()
        self._set_moving(False)
        self._update_safety()
        self._thread = None
        self._step = None
        cb, self._on_done = self._on_done, None
        if cb is not None:
            cb(self._stopped)

    def wait_motion(self, timeout: float = 60.0) -> bool:
        """For tests and scripts: let the timer run until the head stands."""
        import time
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + timeout
        while self.moving and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.02)
        QApplication.processEvents()
        return not self.moving

    def _abort_job(self) -> None:
        """A job (test burn) runs: stop it like the Stop button of the main window."""
        if self.win is not None and hasattr(self.win, "stop_job"):
            self.win.stop_job()
        else:
            d = self.driver()
            if d is not None:
                d.abort(wait=False)

    def stop(self, hard: bool = False, wait: bool = False) -> None:
        """The STOP button (S4): jog cancel; during homing or with hard=True also feed hold and
        reset (the core makes a stop during $H hard by itself). A running job such as the scan
        test burn (or other G-code motion) is aborted like with the Stop button of the main
        window (review H1). wait=False: the reset follows from a timer, the GUI thread does not
        sleep."""
        d = self.driver()
        try:
            if self.win is not None and hasattr(self.win, "fire_revoke"):
                self.win.fire_revoke()          # every STOP takes Fire back first
                if hasattr(self.win, "revoke_queued"):
                    self.win.revoke_queued()
        except Exception:  # noqa: BLE001
            pass
        hard = hard or (self._thread is not None and self._step is not None and self._step.kind == "home")




        inside = getattr(self, "_inside", None) or self._pad_holder()
        inside_hard = False
        job = sw.job_running(d) if d is not None else False
        if inside is not None and callable(getattr(inside, "halt", None)):
            pad = getattr(inside, "_pad", None)
            homing_inside = bool(getattr(pad, "_homing", False))
            if pad is not None:
                pad._stop_sent = None           # what it says below is of this click
            try:
                inside.halt()
                sent = getattr(pad, "_stop_sent", None)
                inside_hard = bool(sent and sent[0])
            except Exception:  # noqa: BLE001 - the stop below goes out all the same
                pass
            hard = hard or (homing_inside and not inside_hard)
        if inside_hard and not wait:            # feed hold and reset are out, for a job through the main window
            hard = True
        elif d is not None:
            job = sw.job_running(d) or job
            try:
                hard = sw.stop(d, hard=hard, wait=wait, abort_job=self._abort_job if job else None)
            except Exception:  # noqa: BLE001
                pass
        if self._row_on():                      # the row over the marks ends with it, nothing of it follows
            self.hc_row.stop()
        self.log.append("STOP" + (" (Auftrag abgebrochen)" if job else " (Halt und Reset)" if hard else ""))
        self._stop_clicks = getattr(self, "_stop_clicks", 0) + 1
        if self._z_pending:

            self._z_ask(False)
            self._next_label()
            self.z_question.setText(t("setup.z.stopped"))
            self.z_question.setStyleSheet(_st(WARN_STYLE))
        if not self.moving and self.auto is not None and self._auto_state == "running":

            self._auto_pause("stop", t("setup.auto.stopped"))
        if job:
            self._scan_broken_off()
        if self.moving:
            self._stopped = True
            if not self.stop_reason:
                self.stop_reason = ("Gestoppt (Halt und Reset): Die Position ist nicht mehr sicher, bitte erst die "
                                    "Homefahrt." if hard else "")
            if self._thread is None and d is not None:
                self._poll()

    def _shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        if hasattr(self.win, "fire_revoke"):
            self.win.fire_revoke()              # a test dot that is still checked never comes, one that shines ends
        if self.focus_pad is not None:
            self.focus_pad.end_own()
            self.focus_pad.stop_watching()
        if getattr(self, "_inside", None) is not None:
            self._inside.reject()               # an assistant inside this window ends with it
        if self._row_on():
            self.hc_row.stop()
        if self._pad_on():
            self.hc_pad.halt()                  # closed while the arrows of the page drive: it ends here
        self._leave_crosses()
        d = self.driver()
        if self._z_pending:


            self._z_pending = False
            self.log.append("Geschlossen ohne Antwort: Z steht noch 1 mm anders als vor dem Richtungstest")
        if getattr(self, "_auto_state", "idle") in ("running", "paused"):
            self._auto_state = "idle"           # a closed window drives no further step of the area test
        if self.moving or self._z_on or (d is not None and sw.job_running(d)):       # _z_on: the probe measures
            self.stop(hard=True, wait=True)
            self._timer.stop()
            self.moving = False
        self.save_state(finished=self.status.get("summary") == "done")

    def done(self, r) -> None:
        self._shutdown()
        super().done(r)

    def closeEvent(self, ev):
        self._shutdown()
        super().closeEvent(ev)

    def keyPressEvent(self, ev):
        """N4: Enter only presses the button that has the focus; in an input field it does
        nothing (no hidden default button that turns the page)."""
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            from PySide6.QtWidgets import QApplication
            w = QApplication.focusWidget()
            if isinstance(w, QPushButton) and w.isEnabled() and w.isVisible() and not ev.isAutoRepeat():
                w.click()                       # once: a held key presses nothing again
            ev.accept()
            return
        super().keyPressEvent(ev)

    # ------------------------------------------------------------ zero point page
    def _enter_origin(self) -> None:
        w, h = self.bed()
        self.sketch.set_size(w, h)
        self._show_profile_origin()
        corner = self.results.get("origin")
        if corner in sw.CORNER_NAMES and not self._origin_asking:
            self.sketch.show_origin(self.results.get("home_corner", corner), corner)
            self.b_origin_restart.setVisible(True)
        self._show_no_switches()
        self._origin_intro()
        self._update_safety()

    def _show_no_switches(self) -> None:
        ""
        on = bool(getattr(self.profile, "no_limit_switches", False))
        self.c_no_switches.blockSignals(True)
        self.c_no_switches.setChecked(on)
        self.c_no_switches.blockSignals(False)
        self.c_no_switches.setVisible(self.homing_reported() and (on or getattr(self, "_home_failed", False)))

    def _origin_intro(self) -> None:
        corner = self.results.get("origin")
        known = corner in sw.CORNER_NAMES and not self._origin_asking
        if not known and self.driver() is None:


            from .texts import t
            self.origin_intro.setText(t("setup.origin.offline"))
            return
        if not known and self._home_pick:
            from .texts import t            # the run is over: only the corner is left to click
            self.origin_intro.setText(t("setup.origin.pick_now"))
            return
        self.origin_intro.setText(f"Der Nullpunkt ist bekannt: {sw.CORNER_NAMES[corner]}. Mit „Ecke neu bestimmen“ "
                                  "legst du ihn neu fest." if known else
                                  ORIGIN_ASK if self.homing() else ORIGIN_ASK_HAND)

    def origin_bar_text(self) -> str:
        if self.homing():
            return t("setup.origin.home.note")
        if self.homing_reported():      # no switches, but the controller locks itself until it has homed
            return t("setup.origin.no_switches.bar")
        if not self.homing_known():
            return ("Ob dein Laser eine Homefahrt kann, ist nicht bekannt. Schiebe den Kopf bei ausgeschalteter "
                    "Maschine von Hand in die Nullpunkt-Ecke, schalte ein und bestätige.")
        return ("Dein Gerät hat keine Homefahrt: Maschine ausschalten, den Kopf von Hand in die Nullpunkt-Ecke "
                "schieben, wieder einschalten, dann bestätigen.")

    def run_homing(self) -> bool:
        """The button "Homefahrt" of the zero point page: afterwards the corner is asked."""
        if self.moving:             # N3: a second click during the zero run does nothing
            return False
        st = sw.Step("home", "Homefahrt", [], "")
        if self.win is not None and hasattr(self.win, "invalidate_bed"):
            try:
                self.win.invalidate_bed("Homing")
            except Exception:  # noqa: BLE001
                pass
        self.home_question.setStyleSheet("")
        self.home_question.setText("Homefahrt läuft … (STOP hält sie an)")
        ok = self.run_step(st, self._homed)
        if not ok:
            self.home_question.setText("")
        return ok

    def _homed(self, stopped: bool) -> None:
        if stopped:
            from .texts import t
            self._home_failed = True            # perhaps there are no switches at all: offer to say so
            self._show_no_switches()
            self.home_question.setText("Homefahrt abgebrochen." + (f" {self.stop_reason}" if self.stop_reason else "")
                                       + " " + t("setup.origin.no_switches.ask"))
            self.home_question.setStyleSheet(_st(NOTE_STYLE))
            return
        self.results["homed"] = True
        d = self.driver()
        if d is not None:
            try:
                d.query_status()
            except Exception:  # noqa: BLE001
                pass
        self._home_pos = sw.machine_position(getattr(d, "status", None)) if d is not None else None
        warn = self.negative_frame(d) if d is not None else ""
        can_shift = d is not None and self.zero_shift(d) is not None
        self.b_shift_zero.setVisible(can_shift)
        if can_shift:


            from .texts import t
            self._home_pick = False
            self.sketch.set_pick(False)
            self.home_question.setText("⚠ " + t("setup.origin.shift.first"))
            self.home_question.setStyleSheet(_st(WARN_STYLE))
            self.origin_intro.setText(t("setup.origin.shift.intro"))
            self._update_safety()
            return
        self._ask_home_corner()
        if warn:
            self.home_question.setText(self.home_question.text() + "\n\n⚠ " + warn)
            self.home_question.setStyleSheet(_st(WARN_STYLE))

    def zero_shift(self, d):
        """The G54 offset that would make this machine count from 0 upwards; None when not needed or not
        possible (travel unknown, laser behind the Pi)."""
        if d is None or getattr(d, "remote", False):
            return None
        st = getattr(d, "status", None)
        raw = getattr(st, "machine", None) or sw.machine_position(st)
        return sw.frame_offset(self.settings, raw) if raw is not None else None

    def shift_zero(self) -> bool:
        """Store the offset in the controller (G10 L2 P1, after the owner said yes) and in the profile."""
        from .texts import t
        d = self.driver()
        off = self.zero_shift(d)
        if off is None or self.moving or asking(d):
            return False
        try:                                    # beside the window: STOP stays usable while the controller answers
            plan = beside(d, lambda: d.plan_offset(*off))       # reads what is stored now: that is the way back
        except Exception as e:  # noqa: BLE001
            self._say(t("setup.origin.shift.failed", why=str(e)))
            return False
        self.results["offset_before"] = [float(plan.before[a]) for a in "XY"]
        if not self.confirm(t("setup.origin.shift"), t("setup.origin.shift.ask", undo=plan.undo_line(),
                                                       cmd=plan.lines[0] if plan.lines else sw.offset_command(off))):
            return False
        plan.approve()
        old = (getattr(self.profile, "work_offset_x", 0.0), getattr(self.profile, "work_offset_y", 0.0))
        try:
            beside(d, lambda: d.write_firmware(plan))
            self.profile.work_offset_x, self.profile.work_offset_y = off
            if not self._save_profile():
                raise RuntimeError(t("setup.origin.shift.not_saved"))
            d.work_offset = off
            d.last_wco = None
            beside(d, d.query_status)
        except Exception as e:  # noqa: BLE001
            self.profile.work_offset_x, self.profile.work_offset_y = old
            d.work_offset = old if any(old) else None
            d.last_wco = None
            self._zero_back(d, plan, str(e))
            return False
        self.b_shift_zero.setVisible(False)
        self._ask_home_corner()
        self._origin_intro()
        self.home_question.setText(t("setup.origin.shift.done") + "\n\n" + self.home_question.text())
        return True

    def _zero_back(self, d, plan, why: str) -> None:
        ""
        from .texts import t
        try:
            back = beside(d, lambda: d.plan_offset(*(float(plan.before[a]) for a in "XY")))
        except Exception as e:  # noqa: BLE001
            self._say(t("setup.origin.shift.failed", why=f"{why} {e}"))
            return
        if not back.changes:                    # the controller still has (or again has) the old zero
            self._say(t("setup.origin.shift.failed", why=why))
            return
        if not self.confirm(t("setup.origin.shift"), t("setup.origin.shift.back", why=why, cmd=back.lines[0])):
            self._say(t("setup.origin.shift.stays"))
            return
        back.approve()
        try:
            beside(d, lambda: d.write_firmware(back))
        except Exception as e:  # noqa: BLE001
            self._say(f"{e}\n\n" + t("setup.origin.shift.stays"))

    def _ask_home_corner(self) -> None:
        self._origin_asking = True
        self._home_pick = True
        self.sketch.set_pick(True)
        self.corner_ask.setVisible(False)
        self.b_origin_restart.setVisible(False)
        self.home_question.setStyleSheet(_st(NOTE_STYLE))
        self.home_question.setText("In welcher Ecke steht der Kopf jetzt? Klicke sie im Bild an.")
        guess = self.suggested_corner()
        self.sketch.suggest = guess or None
        self.b_suggest_yes.setVisible(bool(guess))
        if guess:
            from .texts import t
            self.home_question.setText(t("setup.origin.suggest.ask", corner=sw.CORNER_NAMES[guess]))
        self._origin_intro()
        self._update_safety()

    def suggested_corner(self) -> str:
        """The corner AxolBeam proposes for the question "Steht der Kopf hier?". With homing: what the
        controller's $23 says with the usual directions (+X right, +Y back). Without: the zero corner of the
        profile, front left on most diode lasers. "" = no idea, the plain click question."""
        if self.homing():
            m = self.settings.get(23)
            try:
                return sw.expected_home_corner(int(m), None, 0) if m is not None else ""
            except (TypeError, ValueError):
                return ""
        o = getattr(self.profile, "origin", "")
        return o if o in sw.CORNER_NAMES else "bl"

    def suggest_confirmed(self) -> None:
        """"Ja, der Kopf steht dort": the proposed corner, as if it had been clicked. It comes from the
        controller's own values, so there is no second question."""
        c = self.sketch.suggest
        if c in sw.CORNER_NAMES and self._home_pick:
            self.set_home_corner(c)

    def set_home_corner(self, corner: str) -> None:
        """The corner clicked after the zero run. It fits the controller: saved at once. It does not: one
        question first (review F06), nothing is saved until it is answered."""
        if corner not in sw.CORNER_NAMES:
            return
        self._home_pick = False
        self.sketch.set_pick(False)
        self.sketch.suggest = None
        self.b_suggest_yes.setVisible(False)
        self.results["home_corner"] = corner
        self.sketch.home_corner = corner
        self.sketch.update()
        exp = self._unexpected_corner(corner)
        if exp:
            self.results["home_warnings"] = [f"Laut Steuerung fährt der Kopf nach {sw.CORNER_NAMES[exp]}, angeklickt "
                                             f"wurde {sw.CORNER_NAMES[corner]}."]
            self.home_question.setStyleSheet(_st(NOTE_STYLE))
            self.home_question.setText(self.results["home_warnings"][0] + " Steht der Kopf wirklich dort?")
            self.corner_ask.setVisible(True)
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.corner_ask))
            self.save_state()
            return
        self.corner_confirmed()

    def corner_confirmed(self) -> None:
        """Home corner settled: the zero point follows from the position the controller reports there."""
        corner = self.results.get("home_corner")
        if corner not in sw.CORNER_NAMES:
            return
        self._origin_asking = False
        self.corner_ask.setVisible(False)
        zero, sure = self._zero_corner(corner)
        self.results["origin"] = zero
        self.results.pop("origin_warnings", None)
        self.results.pop("home_warnings", None)             # asked and answered
        if not sure:
            self.results["origin_warnings"] = ["Die Steuerung meldet keine eindeutige Position; der Nullpunkt wurde "
                                               "in der Ecke der Homefahrt angenommen."]
        self.sketch.show_origin(corner, zero)
        self._next_label()                      # done: the button says "Weiter" again
        self.home_question.setStyleSheet(_st(OK_STYLE if sure else NOTE_STYLE))
        self.home_question.setText(f"✓ Nullpunkt: {sw.CORNER_NAMES[zero]}. Gespeichert."
                                   + ("" if zero == corner else
                                      f" Die Homefahrt endet {sw.CORNER_NAMES[corner]}, dein Laser zählt von der "
                                      "anderen Seite.")
                                   + ("" if sure else "\n\n" + self.results["origin_warnings"][0]))
        self.log.append(self.home_question.text())
        self.status["origin"] = "done"
        self.b_origin_restart.setVisible(True)
        self._origin_intro()
        self._show_profile_origin()
        self._update_safety()
        self._refresh_nav()
        self.save_state()

    def _zero_corner(self, home: str) -> tuple[str, bool]:
        """Corner of X 0 / Y 0 from the machine position in the home corner: near 0 = here, near the end of
        the travel = the other side. (corner, sure); without homing the head stands at zero by definition."""
        if not self.homing():
            return home, True
        mp = sw.machine_position(getattr(self.driver(), "status", None))
        if mp is None or not self.bed_known():
            return home, False
        near = max(15.0, float(self.settings.get(27) or 0) + 5.0)
        flip = {"l": "r", "r": "l", "b": "t", "t": "b"}
        out, sure = [], True
        for side, val, top in ((home[0], mp[1], self.bed()[1]), (home[1], mp[0], self.bed()[0])):
            if abs(val) <= near:
                out.append(side)
            elif abs(val - top) <= near:
                out.append(flip[side])
            else:
                out.append(side)
                sure = False
        return "".join(out), sure

    def _unexpected_corner(self, corner: str) -> str:
        ""
        m = self.settings.get(23)
        if m is None or not self.homing():
            return ""
        try:
            exp = [sw.expected_home_corner(int(m), None, inv) for inv in (0, int(self.settings.get(3) or 0))]
        except (TypeError, ValueError):
            return ""
        return "" if corner in exp else exp[0]

    def _corner_picked(self, corner: str) -> None:
        if self._home_pick:
            self.set_home_corner(corner)

    def origin_restart(self) -> None:
        """"Ecke neu bestimmen": back to the start of the page (Homefahrt, then the click)."""
        self._home_pick = False
        self._origin_asking = False
        for k in ("origin", "home_corner", "home_warnings", "origin_warnings"):
            self.results.pop(k, None)
        self.status["origin"] = "open"
        self.sketch.home_corner = None
        self.sketch.origin_corner = None
        self.sketch.set_pick(False)
        self.sketch.suggest = None
        self.b_suggest_yes.setVisible(False)
        self.home_question.setText("")
        self.home_question.setStyleSheet("")
        self.corner_ask.setVisible(False)
        self.b_origin_restart.setVisible(False)
        self._origin_intro()
        self._show_profile_origin()
        self._update_safety()
        self._refresh_nav()

    def _show_profile_origin(self) -> None:
        """N9: the sketch shows the real zero point; until it is known the profile's (dashed)."""
        prof = getattr(self.profile, "origin", "bl")
        self.sketch.profile_corner = prof if prof in sw.CORNER_NAMES else "bl"
        self.sketch.update()

    # ------------------------------------------------------------ area and speed: one automatic test
    def _auto_pic_sync(self) -> None:
        idle = getattr(self.auto_sketch, "state", "idle") in ("idle", "", None)
        self.auto_pic.setVisible(idle)
        self.auto_sketch.setVisible(not idle)

    def _auto_top(self) -> float:
        return float(max(self.settings.get(110, 0) or 0, self.settings.get(111, 0) or 0))

    def _enter_autotest(self) -> None:
        w, h = self.bed()
        self.auto_sketch.show_state(size=(w, h), top=self._auto_top())
        self._auto_buttons()

    def _auto_buttons(self) -> None:
        d = self.driver()
        busy = self._auto_state in ("running", "paused")
        why = ""
        if d is None:
            why = "Erst den Laser verbinden (Schritt „Laser verbinden“)."
        elif self.checklist_needed():
            why = "Erst die Punkte der Checkliste oben abhaken."
        else:
            why = self.auto_problem()
        self.b_auto_start.setEnabled(not why and not busy and not self.moving)
        self.b_auto_start.setText("Test noch einmal starten" if self._auto_state in ("ask", "done") else
                                  "Test starten")
        if not busy and self._auto_state == "idle":
            if why:
                self.auto_hint.setText(why)
                self.auto_hint.setStyleSheet(_st(NOTE_STYLE))
            else:
                self.auto_hint.setText(t("setup.auto.caution"))
                self.auto_hint.setStyleSheet(notice_style("attention"))
        self.auto_hint.setVisible(not busy and self._auto_state == "idle")

    def _switch_far(self) -> bool:
        """The home switches are not in the zero corner (a machine that counts from the far side)."""
        hc, oc = self.results.get("home_corner"), self.results.get("origin")
        return hc in sw.CORNER_NAMES and oc in sw.CORNER_NAMES and hc != oc

    def auto_problem(self) -> str:
        """Why this laser cannot be measured ("" = it can). Only values of this controller count, never the
        ones of the profile (review F08)."""
        if not self.settings:
            return ("Die Steuerung hat keine Werte geliefert. Ohne sie fährt AxolBeam nicht von allein. „Weiter“ geht "
                    "trotzdem.")
        if not self.homing_known():
            return ("Die Steuerung meldet nicht, ob dein Laser eine Homefahrt kann. Ohne diese Angabe misst AxolBeam "
                    "nicht von allein. „Weiter“ geht trotzdem.")
        if not self.homing():
            return ("Dein Laser hat keine Homefahrt. Ohne Endschalter lassen sich Schrittverluste nicht messen, "
                    "deshalb entfällt dieser Schritt.")
        if self._switch_far():
            from .texts import t            # the measurement drives slowly against the switch beside X0/Y0
            return t("setup.auto.switch_far")
        if not self.bed_known():
            return "Die Größe der Arbeitsfläche fehlt noch. Trage sie auf der Seite „Laser verbinden“ ein."
        if not (self.settings.get(110, 0) > 0 and self.settings.get(111, 0) > 0):
            return "Die Steuerung meldet kein Höchsttempo. Ohne diesen Wert kann AxolBeam das Tempo nicht prüfen."
        return ""

    def auto_start(self, careful_from=None) -> bool:
        """The one button: start the combined test (careful_from=(test, result): the careful retest)."""
        if self.moving or self._auto_state in ("running", "paused"):
            return False
        d = self.driver()
        if d is None:
            self._say("Nicht verbunden.")
            return False
        if sw.needs_checklist(self.is_simulator()) and not self._checked:
            if not self.checklist():
                return False
            self._checked = True
        why = self.auto_problem()
        if why:
            self._say(why)
            return False
        self._auto_yes = False
        if self.homing():
            if not self._probe_free():
                return False
            self._auto_yes = True
        w, h = self.bed()
        mx, my = self.settings[110], self.settings[111]
        try:
            if careful_from is not None:
                self.auto = sw.careful_area_speed(*careful_from)
            else:

                hard = self.settings.get(21)
                self._auto_first = True
                self._auto_careful = 0          # the full test again: judged as such
                self.auto = sw.AreaSpeedTest(w, h, (mx, my), feed=self.feed, homing=self.homing(),
                                             tolerance=self.probe_tolerance,
                                             probe_feed=sw.PROBE_FEED_PIN if hard is not None and not int(hard)
                                             else sw.PROBE_FEED)
        except ValueError as e:
            self._say(f"Test nicht möglich: {e}")
            return False
        self._auto_bounds = sw.Bounds(float(w), float(h), self.auto.m, max(self.feed, sw.SLOW_FEED_MAX),
                                      float(max(mx, my)), homing=self.homing())
        for k in ("area", "speed_x", "speed_y", "auto_failed"):
            self.results.pop(k, None)
        self.status["autotest"] = "open"
        self._auto_res = None
        self._auto_state = "running"
        self.auto_details.setText("")
        self.auto_details.setVisible(False)
        for wdg in (self.auto_ask, self.auto_light, self.auto_result, self.apply_done, self.apply_notes, self.auto_pause):
            wdg.setVisible(False)
        self.auto_watch.setVisible(True)
        self.auto_status.setStyleSheet("")
        self.sub_head.setText("Test läuft")
        self.sub_head.setVisible(True)
        self.auto_sketch.show_state(size=(w, h), confirmed=(0, 0), top=max(mx, my), state="running")
        self._auto_buttons()
        self._update_safety()
        self.log.append("Automatischer Test gestartet" + (" (vorsichtig)" if careful_from else ""))
        self._auto_next()
        return True

    def _auto_next(self) -> None:
        t = self.auto
        if t is None or self._auto_state != "running":
            return
        st = t.next_step()
        if st is None:
            self._auto_finished()
            return
        first, self._auto_first = getattr(self, "_auto_first", False), False
        if first and st.kind == "home" and self._fresh_home():
            # the head still stands where the homing run of the zero point page left it: not again
            self._auto_show(st)
            self._auto_moved(False)             # at once, no timer: nothing waits that a STOP or closing could miss
            return
        if st.kind == "manual":
            self._auto_pause("manual", st.question or "Bitte den Kopf von Hand in die Nullpunkt-Ecke schieben.")
            return
        self._auto_show(st)
        if not self.run_step(st, self._auto_moved, bounds=self._auto_bounds):
            self._auto_pause("refused", "Test angehalten: " + (self.log[-1] if self.log else "nicht bereit")
                             + " Danach „Vorsichtig weiter testen“.")

    def _fresh_home(self) -> bool:
        """Homed, idle, and not moved since the homing run of the zero point page."""
        d, at = self.driver(), getattr(self, "_home_pos", None)
        if d is None or at is None or not getattr(d, "homed", False):
            return False
        try:
            d.query_status()
        except Exception:  # noqa: BLE001
            return False
        now = sw.machine_position(getattr(d, "status", None))
        return (str(getattr(d.status, "state", "")).startswith("Idle") and now is not None
                and abs(now[0] - at[0]) < 0.02 and abs(now[1] - at[1]) < 0.02)

    def _auto_show(self, st) -> None:
        t = self.auto
        if st.kind == "home":
            text = "Homefahrt – der Kopf sucht seine Position neu."
        elif st.kind == "probe":
            text = f"Messung: der Kopf tastet sich langsam an den {st.axis.upper()}-Endschalter (das Klicken und " \
                   "der Alarm gehören dazu)."
        else:
            text = st.label
        self.auto_status.setText(text)
        self.auto_sketch.head = None
        self.auto_sketch.planned = [(m.x, m.y) for m in st.moves] if st.kind != "probe" else []
        self.auto_sketch.show_state(confirmed=t.confirmed_area(),
                                    speed=t.current_speed if st.moves else 0, axis=st.axis or None, state="running")

    def _auto_moved(self, stopped: bool) -> None:
        if self.auto is None or self._auto_state != "running":
            return
        if stopped:
            self._auto_pause("stop", (self.stop_reason + " " if self.stop_reason else "Gestoppt. ") +
                             "Mit „Vorsichtig weiter testen“ fährt AxolBeam die Homefahrt und testet an dieser "
                             "Stelle enger bzw. langsamer weiter.")
            return
        st = self.auto.next_step()
        if st is not None and st.kind == "probe" and self.probe_error:
            self.auto.probe_failed(self.probe_error)
        elif st is not None and st.kind == "probe":
            self.auto.answer_probe(self.probe_hit)
        elif st is not None:
            self.auto.answer(True)
        self._auto_next()

    _auto_yes = False           # "Ist der Taststift frei?" was answered for the zero runs of this test, up to the next halt

    def _auto_pause(self, kind: str, text: str) -> None:
        self._auto_state = "paused"
        self._auto_yes = False
        self._auto_pause_kind = kind
        self.auto_pause_text.setText(plain(text))
        self.auto_pause_text.setStyleSheet(_st(WARN_STYLE if kind in ("stop", "refused") else NOTE_STYLE))
        self.b_auto_resume.setVisible(kind in ("stop", "refused"))
        self.b_auto_manual.setVisible(kind == "manual")
        self.auto_pause.setVisible(True)
        self.auto_watch.setVisible(False)
        self._auto_buttons()

    def auto_resume(self) -> None:
        if self._auto_state != "paused" or self.moving:
            return
        self._auto_yes = False
        if self.homing():                                   # it goes on with the zero run
            if not self._probe_free():
                return
            self._auto_yes = True
        if getattr(self, "_auto_pause_kind", "") == "stop":
            self.auto.stopped()
        self.auto_pause.setVisible(False)
        self.auto_watch.setVisible(True)
        self._auto_state = "running"
        self._auto_buttons()
        self._auto_next()

    def auto_manual_done(self) -> None:
        if self._auto_state != "paused" or getattr(self, "_auto_pause_kind", "") != "manual":
            return
        d = self.driver()
        if d is not None:
            sw.confirm_manual_zero(d)
        self.auto.answer(True)
        self._auto_pause_kind = ""
        self.auto_resume_running()

    def auto_resume_running(self) -> None:
        self.auto_pause.setVisible(False)
        self.auto_watch.setVisible(True)
        self._auto_state = "running"
        self._auto_buttons()
        self._auto_next()

    def auto_abort(self) -> None:
        if self.moving:
            self.stop()
            self.wait_motion(10)
        self._auto_state = "idle"
        self.auto_pause.setVisible(False)
        self.auto_watch.setVisible(False)
        self.auto_status.setText("Test beendet. Es wurde nichts übernommen.")
        self.auto_sketch.show_state(state="idle")
        self._auto_buttons()

    def wait_auto(self, timeout: float = 120.0) -> bool:
        """For tests: let the automatic test run until it asks, pauses or ends."""
        import time
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + timeout
        while self._auto_state == "running" and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.01)
        QApplication.processEvents()
        return self._auto_state != "running"

    def _auto_finished(self) -> None:
        r = self.auto.result()
        self._auto_res = r
        self.auto_watch.setVisible(False)
        self.sub_head.setText("Ergebnis")
        lines, tech = self.auto_summary(r)
        self.auto_status.setText("Messung unvollständig. Keine Übernahme." if r.uncertain else "Test fertig.")
        self.auto_result.setText(plain("\n".join(lines)))
        self.auto_result.setToolTip("\n".join(tech))
        light = sw.light(r, careful=self._auto_careful > 0)
        self.auto_light.show_light("yellow" if light in ("area", "lost") else light, t("setup.light." + light) if light else "")
        self.auto_details.setText(plain("\n".join(lines + tech)) if light else "")
        self.auto_result.setVisible(not light)      # not measured: no judgement, the reason stays in view
        self.auto_sketch.head = None
        verified = r.checked and not r.problem and not r.uncertain
        self.results["auto_failed"] = not verified      # then the reported speeds are not taken over unseen
        area = (r.width or 0, r.height or 0) if verified else (0, 0)
        self.auto_sketch.tested = (r.speed_x or 0, r.speed_y or 0) if verified else (0, 0)
        self.auto_sketch.show_state(confirmed=area, speed=0, state="done" if verified else "problem")
        if r.problem or r.uncertain or not r.checked:
            self._auto_state = "done"
            self.auto_result.setStyleSheet(_st(WARN_STYLE))
            self.auto_ask.setVisible(False)
        else:
            self._auto_state = "ask"
            self.auto_result.setStyleSheet(_st(NOTE_STYLE if (r.uncertain or not r.full) else OK_STYLE))
            self.auto_ask.setVisible(True)
        self._auto_buttons()
        self._next_label()
        self.save_state()

    def auto_summary(self, r) -> tuple[list[str], list[str]]:
        ""
        t = self.auto
        trips = [x for x in getattr(t, "trips", []) if x[0] != "Bezug"]
        ref = getattr(t, "ref", {}) or {}
        tol = getattr(t, "tolerance", sw.PROBE_TOLERANCE)
        bad = [(w, ax, pos - ref[ax]) for w, ax, pos in trips if ax in ref and abs(pos - ref[ax]) > tol + 1e-9]
        lines = []
        if not r.checked:
            lines.append("⚠ Schrittverluste nicht gemessen. Keine Empfehlung.")
        elif bad:
            lines.append("✗ Schrittverluste gefunden:")
            for w, ax, d in bad:
                lines.append(f"   {ax.upper()}-Achse bei „{w}“: {d:+.2f} mm verschoben")
        else:
            lines.append("✓ Keine Schrittverluste – fertig.")
        lines.append("")
        if r.width and r.height:
            lines.append(f"Arbeitsfläche: {r.width:g} × {r.height:g} mm" + ("" if r.full else " (kleiner als gemeldet)"))
        if r.speed_x or r.speed_y:
            lines.append(f"Tempo: X {_fmt(r.speed_x)} / Y {_fmt(r.speed_y)} mm/min (so getestet)")
        runs_out = lines if (bad or not r.checked) else []    # no loss: short, the runs only in the tooltip
        tech_runs: list[str] = []
        if trips:
            target = runs_out if runs_out is lines else tech_runs
            target.append("")
            target.append("Geprüft (nach jedem Lauf am Endschalter nachgemessen):")
            runs: dict[str, list[str]] = {}
            for w, ax, pos in trips:
                if ax not in ref:
                    continue
                d = pos - ref[ax]
                mark = "✓" if abs(d) <= tol + 1e-9 else "✗"
                runs.setdefault(w, []).append(f"{ax.upper()} {mark} ({d:+.2f} mm)")
            for w, parts in runs.items():
                target.append(f"   {w}: {', '.join(parts)}")
        other = [n for n in r.notes if not n.startswith("Schrittverluste mit dem Endschalter") and " sicher bis " not in f" {n}"]
        if other:
            lines.append("")
            lines += other
        tech = [n for n in r.notes if n not in other] + tech_runs
        if ref:
            tech.append(f"So wird gemessen: Nach jedem Lauf fährt der Kopf langsam gegen den Endschalter. Löst er mehr "
                        f"als {tol:g} mm anders aus als beim Bezug (X {ref.get('x', 0):+.2f} / Y {ref.get('y', 0):+.2f} "
                        "mm), hat die Achse Schritte verloren.")
        return lines, tech

    def auto_answer(self, calm: bool) -> None:
        """After a good test: "Weiter" (calm) takes the result over, "Vorsichtiger testen" runs it again slower."""
        r = self._auto_res
        if self._auto_state != "ask" or r is None or r.uncertain or r.problem or not r.checked:
            return
        self.auto_ask.setVisible(False)
        if not calm:
            self._auto_careful += 1
            self._auto_state = "idle"
            self.auto_start(careful_from=(self.auto, r))     # slower, more stages
            return
        if r.width and r.height and not r.uncertain:
            self.results["area"] = {"width": r.width, "height": r.height, "full": r.full, "notes": r.notes}
        for ax in ("x", "y"):
            prop = r.speed_x if ax == "x" else r.speed_y
            if prop:
                self.results[f"speed_{ax}"] = {"best": r.best.get(ax), "failed": r.failed.get(ax), "proposal": prop,
                                               "notes": []}
        self.log.append(t("guide.measured", w=r.width, h=r.height, x=r.speed_x, y=r.speed_y,
                          valid=not r.uncertain))
        self._auto_state = "done"
        self.apply_profile()
        self.log.append(t("guide.applied", w=self.profile.width, h=self.profile.height,
                          x=self.profile.max_speed_x, y=self.profile.max_speed_y))
        self.status["autotest"] = "done"
        self._auto_buttons()
        self._refresh_nav()
        self.save_state()

    # ------------------------------------------------------------ taking the results over
    def proposed_profile(self) -> DeviceProfile:
        """The profile as it would be with everything taken over."""
        new = copy.deepcopy(self.profile)
        if self.proposal is not None:
            sw.apply_proposal(new, self.proposal)
            if self.results.get("auto_failed"):         # tested and not passed: no reported top speed
                for n in ("max_speed_x", "max_speed_y", "rapid_speed"):
                    setattr(new, n, getattr(self.profile, n))
        if self.results.get("has_z") is False:
            new.enable_z = False
            new.no_z_axis = True
        elif "z" not in self.results:
            new.enable_z = self.profile.enable_z
        if self.results.get("has_z") is True:
            new.no_z_axis = False
        if self.settings and self.homing_known():
            new.no_homing = not self.homing()
        typed = self.results.get("user_bed")
        if typed and not self._bed_reported():
            new.width, new.height = float(typed[0]), float(typed[1])
        a = self.results.get("area")
        if a:
            sw.apply_area_result(new, sw.AreaResult(a["width"], a["height"], a.get("full", False)))
        if reviewed := self._reviewed_area():
            new.width, new.height = min(new.width, reviewed[0]), min(new.height, reviewed[1])
        speeds = [sw.SpeedResult(ax, s.get("best"), s.get("failed"), s.get("proposal"))
                  for ax in ("x", "y") if (s := self.results.get(f"speed_{ax}"))]
        if speeds:
            sw.apply_speed_results(new, speeds)
        if self.results.get("origin") in sw.CORNER_NAMES:
            new.origin = self.results["origin"]
        return new

    def _settle_profile(self) -> None:
        """Marks and test patterns are placed by the profile: size and zero corner of THIS laser go in first."""
        if self.driver() is None or not self.bed_known():
            return
        new, before = self.proposed_profile(), {}
        for n in ("width", "height", "origin"):         # speeds and the rest wait for the test and "Fertig"
            if getattr(new, n) != getattr(self.profile, n):
                before[n] = getattr(self.profile, n)
                setattr(self.profile, n, getattr(new, n))
        if before and not self._save_profile():
            for n, old in before.items():
                setattr(self.profile, n, old)

    def profile_changes(self) -> list[tuple[str, str, str, str, object]]:
        """What would change in the device profile: (name, label, old text, new text, new value)."""
        new = self.proposed_profile()
        out = []
        for n, label, unit in PROFILE_FIELDS:
            if getattr(new, n) != getattr(self.profile, n):
                out.append((n, label, f"{_fmt(getattr(self.profile, n))} {unit}".strip(),
                            f"{_fmt(getattr(new, n))} {unit}".strip(), getattr(new, n)))
        return out

    def apply_profile(self) -> list[str]:
        """Take the results into the device profile (not into the controller) and show what was written."""
        rows = self.profile_changes()
        self._apply_rows = [(n, None, val) for n, _l, _o, _nw, val in rows]
        done = []
        before = {n: getattr(self.profile, n) for n, *_rest in rows}
        for n, _label, _old, _new, val in rows:
            setattr(self.profile, n, val)
            done.append(n)
        if done and not self._save_profile():
            for n, _label, _old, _new, _val in rows:
                setattr(self.profile, n, before[n])
            self.apply_done.setText(SAVE_FAILED)
            self.apply_done.setStyleSheet(_st(WARN_STYLE))
            self.apply_done.setVisible(True)
            return []
        if done:
            self.results["applied"] = sorted(set(self.results.get("applied", [])) | set(done))
            self.apply_done.setToolTip("\n".join(f"{label}: {old} → {new}" for _n, label, old, new, _v in rows))
        self.apply_done.setText(f"✓ Gespeichert in „{self.profile.name}“.")
        self.apply_done.setStyleSheet(_st(OK_STYLE))
        self.apply_done.setVisible(True)
        notes = self.origin_notes()
        if self.proposal is not None:
            notes += self.proposal.warnings
        self.apply_notes.setText("⚠ " + "\n".join(notes) if notes else "")
        self.apply_notes.setStyleSheet(_st(NOTE_STYLE))
        self.apply_notes.setVisible(bool(notes))
        self.save_state()
        return done

    def _save_profile(self) -> bool:
        """False when the profile could not be written: no caller may then report success (review F20)."""
        if self.win is not None:
            try:
                if hasattr(self.win, "device_changed"):
                    self.win.device_changed()
                else:
                    self.profile.save()
                self.win._apply_device()
            except Exception as e:  # noqa: BLE001
                self._say(f"Profil nicht gespeichert: {e}")
                return False
        return True

    # ------------------------------------------------------------ Z page
    def has_z(self) -> bool:
        """Only what the user answered (M8); $132 is just a hint."""
        return self.results.get("has_z") is True

    def _select_route(self, route):
        if self.held() or self.results.get("focus_route") == route:
            return
        model = self._selected_model()
        axis = self.results.get("focus") or (model.axis if model else "")
        self.results["focus_route"] = route
        self.set_focus(axis if axis in Z_ASK else "unknown", choosing_axis=True)

    def set_focus(self, kind: str, *, choosing_axis=False) -> None:
        """The answer; the motor has to pass the direction test before the page counts as done."""
        if self.held():                         # first the answer to the 1 mm move
            old = self.focus_buttons.get(self.results.get("focus"))
            if old is not None:
                old.setChecked(True)
            return
        if kind in ("manual", "unknown") and not choosing_axis:
            self.results.pop("focus_route", None)
        if kind in Z_ASK and "focus_route" not in self.results and self.route_group.checkedButton():
            for route in ("auto", "motor"):
                if self.route_buttons[route].isChecked():
                    self.results["focus_route"] = route
        same_axis = kind in Z_ASK and kind == self.results.get("focus") and "z" in self.results
        self._focus_edited = False
        self.results["focus"] = kind
        self._z_view = "kind" if kind in Z_ASK else None
        if self.win is not None and hasattr(self.win, "invalidate_reference"):
            self.win.invalidate_reference(t("guide.changed"))
            if hasattr(self.win, "invalidate_bed"):
                self.win.invalidate_bed(t("guide.changed"))
        for key in ("probe", "focus_method", "probe_kind", "focus_height", "focus_extra"):
            self.results.pop(key, None)
        self.results.pop("focus_ok", None)
        if kind == "manual":
            self.results["focus_method"] = "spacer"
        for key in ("focus_module", "lift_checked", "focus_source", "probe_details"):
            self.results.pop(key, None)
        if kind == "unknown":
            self.results.pop("has_z", None)
        else:
            self.results["has_z"] = kind in ("head", "table")
        if not same_axis:
            self.results.pop("z", None)
            self.results.pop("z_direction_ok", None)
        if self.proposal is not None:
            self.proposal.has_z = self.results.get("has_z")
        self.status["z"] = "open"
        self.z_question.setText("")
        self._z_ask(False)
        self._tell_probe()
        self.save_state()
        self._enter_z()
        self._refresh_nav()
        self._next_label()

    def _enter_z(self) -> None:
        kind = self.results.get("focus")
        model = self._selected_model()
        proposed = model.axis if model and not kind else ""
        axis = kind or proposed
        route = self.results.get("focus_route")
        if not route:
            if axis in ("head", "table"):
                method = self.results.get("focus_method") or (model.method if model else "")
                route = "motor" if method in ("optical", "fixed", "spacer") else "auto"
            else:
                route = axis
        self.route_group.setExclusive(False)
        for k, btn in self.route_buttons.items():
            btn.setChecked(k == route)
        self.route_group.setExclusive(True)
        self.focus_group.setExclusive(False)
        for k in ("head", "table"):
            self.focus_buttons[k].setChecked(k == axis)
        self.focus_group.setExclusive(True)
        if not kind and "z" in self.page_scenes:
            self.page_scenes["z"].set_scene("z")
        self.z_box.setVisible(self.has_z())
        if kind in Z_ASK:
            self.z_intro.setText(t("guide.dir."+kind))
        if "z" in self.page_scenes and kind:               # the picture follows the answer (page list Z1)
            self.page_scenes["z"].set_scene(("direction_"+kind) if kind in Z_ASK else Z_SCENE.get(kind, "z"))
        self.b_z_test.setEnabled(self.driver() is not None and not self._z_pending)
        self.focus_note.setText({
            "manual": "Gut. Stelle den Fokus vor jedem Auftrag von Hand ein, am einfachsten mit dem Abstandsklotz, der bei "
                      "deinem Laser dabei war. AxolBeam fährt die Höhe dann nie von allein.",
            "unknown": t("focus.unknown.help")}.get(kind, ""))
        self.focus_note.setVisible(bool(self.focus_note.text()))
        self._enter_focus()
        self._show_z_phase()
        self._update_safety()

    # ---- how the focus is set
    def _pull_off(self) -> float:
        """Raw setting only. Never count the homing pull-off as a probe setting."""
        value = self.settings.get(42)
        return value if isinstance(value, (float, int)) and 0 < value < math.inf else 0.0

    def _rules_focus(self):
        rules = getattr(self.win, "rules", None) if self.win is not None else None
        f = getattr(rules, "focus", None)
        cfg = getattr(self.profile, "focus_setup", {}) or {}
        if f is None or not cfg:
            return f
        from ..core.material import FocusSettings, profile_focus
        # A previous device may have changed the shared material settings.
        checked = profile_focus(self.profile, f)
        if checked and cfg.get("module") == (self.results.get("focus_module") or self.profile.name):
            return checked
        default = FocusSettings()
        return default if default.lift <= f.lift else None

    def _enter_focus(self) -> None:
        kind = self.results.get("focus")
        motor = self.has_z() and "z" in self.results          # the direction is known
        # direction checked: that part shrinks to one small button, the page stays short
        small = motor and not self._z_pending
        self.z_intro.setVisible(not self._z_pending)
        self.b_z_test.setText(t("guide.test"))
        self.b_z_test.setStyleSheet("" if small else "QPushButton { font-weight: bold; padding: 6px 18px; }")
        self.b_z_test.setMinimumHeight(0 if small else 38)
        show = kind == "manual" or motor
        self._focus_show = show
        self.focus_box.setVisible(show)
        if not show:
            self._show_z_phase()
            return
        keys = self._focus_choices()
        self.method_title.show()
        # Older sessions saved "unknown" automatically. Only an explicit "later" may skip this step.
        method = self.results.get("focus_method")
        model = self._selected_model()
        if not method and model and model.axis == kind and model.method in keys:
            method = model.method
            self.results.update(focus_method=method, probe=method == "probe")
        self.method_group.setExclusive(False)
        for key, button in self.method_buttons.items():
            visible = key in keys or key == "later"
            button.setVisible(visible)
            button.setChecked(visible and key == method)
        self.method_group.setExclusive(True)
        if self.method_group.checkedButton() is None:
            method = None
        mode = "spacer" if method == "spacer" else "probe"
        self.focus_anim.setVisible(method == "spacer")
        self.focus_anim.set_mode(mode)
        # Only the manual spacer has the entire row. Motor modes keep room for their controls.
        manual = mode == "spacer"
        if manual:
            self.focus_anim.setMinimumSize(self.focus_anim.minimumSizeHint())
            self.focus_anim.setMaximumSize(16777215, 400)
        else:
            self.focus_anim.setFixedSize(320, 210)
        self.focus_row.setAlignment(self.focus_anim, Qt.AlignmentFlag(0) if manual else Qt.AlignLeft | Qt.AlignTop)
        self.focus_box.layout().setStretchFactor(self.focus_row, int(manual))
        self.focus_row.setStretch(0, int(manual))
        self.focus_row.setStretch(self.focus_row.count() - 1, int(not manual))
        self.pages["z"].layout().setStretchFactor(self.focus_box, 4 if manual else 0)
        f = self._rules_focus()
        supported = bool(motor and kind == "head" and not self.profile.reverse_z and f is not None)
        probe = method == "probe"
        self.probe_details.setVisible(probe and supported)
        with_value = probe and supported and self._use_probe_settings()
        macro = with_value and self.results.get("focus_source") == "macro"
        self.macro_option.setVisible(probe and supported)
        self.macro_hint.setVisible(probe and supported and not with_value)
        self.macro_option.setChecked(macro)
        self.probe_details.setChecked(with_value and not macro)
        self.manual_option.setVisible(probe and supported)
        self.manual_option.setChecked(not with_value)
        self.probe_more.setVisible(with_value)
        self.probe_more.setChecked(False)
        self._probe_technical(False)
        self.macro_file.setVisible(macro)
        self.macro_list.setVisible(macro and self.macro_list.count() > 1)
        if not macro or self.results.get("focus_ok"):
            self.macro_list.clear()
            self.macro_list.hide()
            self.cut_summary.clear()
            self.macro_text.blockSignals(True)
            self.macro_text.clear()
            self.macro_text.blockSignals(False)
        for wdg in (self.focus_read, self.focus_value_label, self.focus_value, self.b_lift_help):
            wdg.setVisible(with_value and (not macro or wdg is self.focus_read))
        if not with_value or macro:
            self.b_lift_help.setChecked(False)
            self.lift_demo.hide()
        if with_value:
            self.focus_value.blockSignals(True)
            self.focus_value.setRange(-0.1, f.lift)
            if macro and not self.results.get("focus_ok") and not self.macro_text.toPlainText():
                self.results.pop("focus_extra", None)
            extra = self.results.get("focus_extra")
            self.focus_value.setValue(extra if isinstance(extra, (int, float)) and 0 <= extra <= f.lift else -0.1)
            self.focus_value.blockSignals(False)
            self._source_text()
        # Method only. No live dots or jog controls before the actual workpiece is in place.
        for b in (self.b_dot, self.b_dot_up, self.b_dot_down, self.dot_note):
            b.hide()
        self._dot_ways(False)
        self._dot_lock()
        hint = "guide.help."+method if method else "guide.later"
        if probe and not supported:
            hint = "focus.special"
        self.focus_text.setText(t(hint))
        self.focus_text.setVisible(not with_value and not (probe and supported))
        self._show_z_phase()

    def _z_phases(self) -> list[str]:
        ""
        kind = self.results.get("focus")
        out = ["kind"]
        if self.has_z():
            out.append("dir")
        if kind == "manual" or (self.has_z() and "z" in self.results):
            out.append("set")
        return out

    def _z_phase(self, free: bool = False) -> str:
        """The part shown now: the one chosen with "Zurück", else the first open one (free=True: ignore the choice)."""
        if not free and self._z_view is not None and self._z_view in self._z_phases():
            return self._z_view
        r = self.results
        if not r.get("focus") or r.get("focus") == "unknown":
            return "kind"
        if self.has_z() and ("z" not in r or self._z_pending or self._z_return):
            return "dir"
        return "set" if "set" in self._z_phases() else "kind"

    def _show_z_phase(self) -> None:
        phase = self._z_phase()
        travel = self.settings.get(132, 0)
        show_hint = phase == "kind" and math.isfinite(travel) and travel > 0
        hint = t("focus.firmware", travel=num(travel)) if show_hint else ""
        if self.results.get("focus") == "unknown" and show_hint:
            hint += "\n" + t("focus.unknown.help")
        model = self._selected_model()
        if phase == "kind" and model:
            hint = (hint + "\n" if hint else "") + model.name + " · " + t("setup.model.note") + "\n" + t(
                "setup.model.check" if model.focus == "unknown" else "setup.model." + model.focus)
            from ..core.model_references import REFERENCES
            entry = REFERENCES.get(self.profile.model_id, {})
            if entry.get("distance"):
                hint += "\n" + t("reference.distance", mm=num(entry["distance"]), datum=t("reference." + entry["datum"]))
            if not show_hint and self.results.get("focus") == "unknown":
                hint += "\n" + t("focus.unknown.help")
            show_hint = True
        self.focus_firmware.setText(hint)
        self.focus_firmware.setVisible(show_hint)
        axis_visible = phase == "kind" and any(self.route_buttons[k].isChecked() for k in ("auto", "motor"))
        for w in (self.axis_title, self.focus_buttons["head"], self.focus_buttons["table"]):
            w.setVisible(axis_visible)
        if axis_visible and not self.focus_group.checkedButton():
            self.focus_note.clear()
            self.focus_firmware.setText(t("focus.firmware", travel=num(travel)) if travel > 0 else "")
            self.focus_firmware.setVisible(math.isfinite(travel) and travel > 0)
        for w in [self.z_kind_intro, self.focus_note] + list(self.route_buttons.values()):
            if w is self.focus_note:
                w.setVisible(phase == "kind" and not show_hint and bool(w.text()))
            else:
                w.setVisible(phase == "kind")
        if phase != "kind":
            for b in self.page_info.get("z", []):
                if b.isVisible() and not self.b_info.isChecked():
                    b.setVisible(False)
        self.z_box.setVisible(phase == "dir")
        self.z_intro.setVisible(not self._z_pending and not self._z_return)
        self.focus_box.setVisible(phase == "set" and getattr(self, "_focus_show", False))


        scene = self.page_scenes.get("z")
        if scene is not None:
            scene.setVisible(phase != "set")

    def _probe_technical(self, show):
        macro = self.results.get("focus_source") == "macro"
        self.probe_more.setText(t("focus.less" if show else "focus.more"))
        self.macro_text.setVisible(show and macro)
        self.cut_summary.setVisible(show and macro and bool(self.cut_summary.text()))
        base = self._pull_off()
        self.raw_probe.setText(t("guide.raw", mm=num(base)) if base else "")
        self.raw_probe.setVisible(show and bool(base))

    def _lift_replacement(self):
        if (self.results.get("focus_method") != "probe" or not self._use_probe_settings()
                or self._saved_focus_method() != "probe"):
            return ""
        cfg = self.profile.focus_setup
        new = self.focus_value.value()
        if new >= 0 and new != cfg["extra"]:
            return t("focus.replace", old=num(cfg["extra"]), new=num(new))
        return ""

    def _source_text(self):
        f = self._rules_focus()
        if not f:
            return
        extra = self.focus_value.value()
        if self.results.get("focus_source") == "macro":
            if extra < 0:
                code = self.macro_text.toPlainText().strip()
                key = "focus.incompatible" if code else "focus.macro_help"
                if code.upper() in {"$HZ1", "$HZ", "M368"}:
                    key = "focus.device_command"
                self.focus_read.setText(t(key, lift=num(f.lift)))
            else:
                key = "focus.zero_macro" if extra == 0 else "focus.preview"
                preview = t(key, lift=num(f.lift), back=num(f.lift-extra), extra=num(extra))
                self.focus_read.setText((preview + "\n" + self._lift_replacement()).strip())
            return
        if extra < 0:
            self.focus_read.setText(t("focus.need_value", lift=num(f.lift)))
            return
        source = self.results.get("focus_source", "input" if "focus_extra" in self.results else "default")
        text = t("guide.source."+source, lift=num(f.lift), back=num(f.lift-extra))
        if self.results.get("lift_checked"):
            text += " " + t("guide.verified")
        self.focus_read.setText((t("guide.help.probe") + "\n" + text + "\n" + self._lift_replacement()).strip())

    def _tell_probe(self):
        if self.win is not None:
            self.win.probe_confirmed = bool(self.results.get("focus_ok") and
                                            self.results.get("focus_method") == "probe" and self._use_probe_settings())

    def _method_changed(self, method):
        if self.results.get("focus_method") == method:
            self._focus_edited = True
            return
        self.results["focus_method"] = method
        self.results["probe"] = method == "probe"
        self.results.pop("focus_extra", None)
        self.results.pop("focus_source", None)
        self.results.pop("probe_details", None)
        self._forget_lift()
        self._enter_focus()
        self._next_label()

    def _forget_lift(self):
        self.status["z"] = "open"
        self._focus_edited = True
        self.results.pop("focus_ok", None)
        self.results.pop("lift_checked", None)
        self._tell_probe()
        self.save_state()

    def _lift_help(self, on):
        self.lift_demo.setVisible(on)
        self._source_text()

    _focus_return = None

    def _focus_pending(self):
        return (getattr(self.profile, "focus_setup", {}) or {}).get("method") == "pending"

    def _choose_focus(self):
        if self.held():
            return
        self._focus_return = self.current_key()
        self.results.pop("focus_ok", None)
        if self.results.get("focus_method") == "later":
            self.results.pop("focus_method")
        self.go_to("z")

    def _saved_focus_method(self):
        """A usable profile method is independent of the current workpiece and wizard page."""
        from ..core.material import profile_focus
        cfg = self.profile.focus_setup or {}
        axis, method = cfg.get("axis"), cfg.get("method")
        if axis == "manual":
            if self.profile.no_z_axis and not self.profile.enable_z and method in ("optical", "spacer"):
                return method
            return None
        if axis not in ("head", "table") or not self.profile.enable_z or self.profile.no_z_axis:
            return None
        if method == "probe":
            rules = self._rules_focus()
            if (rules and cfg.get("module") == (self.results.get("focus_module") or self.profile.name)
                    and profile_focus(self.profile, rules)):
                return method
        elif method in ("internal", "optical", "spacer"):
            return method
        elif method == "fixed" and axis == "head" and not self.profile.reverse_z:
            return method
        return None

    def _restore_existing_focus(self):
        """Reuse only matching focus data, never a workpiece reference or a guessed direction."""
        st = self.saved_state
        if "focus" in self.results or (st and st.get("device") != self.profile.name):
            return
        old = st.get("results") or {}
        if st.get("finished") and old.get("focus"):
            fields = ("focus", "focus_module", "focus_route", "focus_method", "has_z", "z", "z_direction_ok")
            self.results.update({k: old[k] for k in fields if k in old})
            if not self._restore_profile_focus():
                for k in fields:
                    self.results.pop(k, None)
        elif not old.get("focus") and self._saved_focus_method():
            self.status["z"] = "done"

    def _restore_profile_focus(self):
        """A stored device correction takes precedence over a wizard preview."""
        cfg = self.profile.focus_setup or {}
        r = self.results
        method = self._saved_focus_method()
        if not method or r.get("focus_method") == "later":
            return False
        if not r.get("focus"):
            self.status["z"] = "done"
            return True
        axis = r.get("focus")
        manual_probe = method == "optical" and cfg.get("probe_available")
        choice = "probe" if manual_probe else method
        if (cfg.get("axis") != axis or choice not in self._focus_choices()
                or choice != r.get("focus_method")):
            return False
        if self.has_z():
            z = r.get("z") or {}
            if (not isinstance(z, dict) or z.get("enable_z") is not True
                    or z.get("reverse_z") != self.profile.reverse_z):
                return False
        if method == "probe":
            r.update(focus_extra=cfg["extra"], lift_checked=True,
                     focus_source=cfg.get("source", "input"))
        else:
            for field in ("focus_extra", "lift_checked", "focus_source"):
                r.pop(field, None)
        r.update(probe=choice == "probe", probe_details=method == "probe", focus_ok=True)
        self.status["z"] = "done"
        self._focus_edited = False
        self._tell_probe()
        return True

    def _focus_choices(self):
        if self.results.get("focus") == "manual":
            return ("spacer", "optical")
        if not self.has_z() or "z" not in self.results:
            return ()
        route = self.results.get("focus_route")
        if route == "auto":
            return ("probe", "internal")
        if route == "motor":
            if self.results.get("focus") == "table" or self.profile.reverse_z:
                return ("spacer", "optical")
            return ("spacer", "fixed", "optical")
        if self.results.get("focus") == "table" or self.profile.reverse_z:
            return ("probe", "internal", "spacer", "optical")
        return ("probe", "internal", "spacer", "fixed", "optical")

    def _use_probe_settings(self):
        cfg = self.profile.focus_setup or {}
        return self.results.get("probe_details", bool(self.results.get("focus_ok")
                                and cfg.get("method") == "probe" and cfg.get("verified")))

    def _load_macro_file(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, t("focus.file"), "", t("focus.formats"))
        if path:
            self._read_macro_file(path)

    def _read_macro_file(self, path):
        from ..core.focus_files import compare_cuts, read_macros
        self.probe_more.setChecked(False)
        self.cut_summary.clear()
        self.cut_summary.hide()
        self.macro_list.clear()
        self.macro_list.hide()
        self.macro_text.clear()
        self._macro_changed()
        try:
            entries = read_macros(path)
        except (ValueError, OSError, TypeError, AttributeError, RecursionError, ImportError, OverflowError):
            self.focus_read.setText(t("focus.bad_file"))
            return
        rules = self._rules_focus()
        if rules:
            rows, factor = compare_cuts(entries, rules.lift)
            if rows:
                values = [f"{num(mm)} → {num(depth, 3)}" for mm, depth in rows]
                rule = t("focus.ratio", pct=num(100 * factor, 2)) if factor else t("focus.no_ratio")
                summary = "   ·   ".join(values[:4]) + (" …" if len(values) > 4 else "")
                self.cut_summary.setText(t("focus.compare", pairs=summary, rule=rule))
                self.cut_summary.setToolTip("\n".join(values))
                self.cut_summary.setVisible(self.probe_more.isChecked())
        self.macro_list.addItem(t("focus.choose_macro"))
        for name, code in entries:
            self.macro_list.addItem(name, code)
        self.macro_list.show()
        if len(entries) == 1:
            self.macro_list.setCurrentIndex(1)
            self._pick_macro(1)
        else:
            self.focus_read.setText(t("focus.choose_macro"))

    def _pick_macro(self, index):
        self.macro_text.setPlainText(self.macro_list.itemData(index) or "")

    def _macro_selected(self, on):
        if on and self.results.get("focus_source") == "macro":
            return
        self.results.pop("focus_extra", None)
        self.results.pop("focus_source", None)
        if on:
            self.results["focus_source"] = "macro"
        self.results["probe_details"] = on
        self._forget_lift()
        self._enter_focus()
        self._next_label()

    def _macro_changed(self):
        if self.results.get("focus_source") != "macro":
            return
        if self.macro_list.currentIndex() > 0 and self.macro_list.currentData() != self.macro_text.toPlainText():
            self.macro_list.setCurrentIndex(0)
        from ..core.material import macro_extra
        rules = self._rules_focus()
        extra = macro_extra(self.macro_text.toPlainText(), rules.lift) if rules else None
        self.results.pop("focus_extra", None)
        if extra is not None:
            self.results["focus_extra"] = extra
        self.focus_value.blockSignals(True)
        self.focus_value.setValue(extra if extra is not None else -0.1)
        self.focus_value.blockSignals(False)
        self._forget_lift()
        self._source_text()
        self._next_label()

    def _probe_details_changed(self, on):
        if on == self._use_probe_settings() and self.results.get("focus_source") != "macro":
            self._focus_edited = True
            return
        if not on or self.results.get("focus_source") == "macro":
            self.results.pop("focus_extra", None)
            self.results.pop("focus_source", None)
        self.results["probe_details"] = on
        self._forget_lift()
        self._enter_focus()
        self._next_label()

    def _method_ready(self):
        method = self.results.get("focus_method")
        if method not in self._focus_choices():
            return False
        if method != "probe" or not self._use_probe_settings():
            return True
        f = self._rules_focus()
        extra = self.results.get("focus_extra")
        if self.results.get("focus_source") == "macro" and not self.results.get("focus_ok"):
            from ..core.material import macro_extra
            if not f or macro_extra(self.macro_text.toPlainText(), f.lift) != extra:
                return False
        return bool(f and self.results.get("focus") == "head" and not self.profile.reverse_z
                    and self.results.get("probe")
                    and isinstance(extra, (int, float)) and 0 <= extra <= f.lift
                    and self.focus_value.value() == extra and self.profile.enable_z
                    and not self.profile.no_z_axis)

    def focus_needs_ok(self) -> bool:
        return bool(self._z_phase() == "set" and not self.results.get("focus_ok"))

    def _focus_incomplete(self) -> bool:
        if self._z_phase() == "kind" and self.results.get("focus_route") and not self.has_z():
            return True
        return (self.focus_needs_ok() and self.results.get("focus_method") != "later"
                and not self._method_ready())

    def _store_method(self, data):
        previous = (self.profile.focus_setup, self.profile.no_z_axis, self.profile.enable_z)
        self.profile.focus_setup = data
        if self.results.get("has_z") is False:
            self.profile.no_z_axis, self.profile.enable_z = True, False
        if not self._save_profile():
            self.profile.focus_setup, self.profile.no_z_axis, self.profile.enable_z = previous
            return False
        if self.win is not None and hasattr(self.win, "invalidate_reference") and previous[0] != data:
            self.win.invalidate_reference(t("guide.changed"))
        return True

    def _save_focus_choice(self) -> bool:
        """Persist the method only. Focusing on the workpiece is a separate operation."""
        if self.held() or not self._method_ready():
            return False
        method = self.results["focus_method"]
        data = {"method": method, "axis": self.results["focus"]}
        if method == "probe" and self._use_probe_settings():
            data.update(lift=float(self._rules_focus().lift), extra=self.focus_value.value(),
                        module=self.results.get("focus_module") or self.profile.name, verified=True,
                        source=self.results.get("focus_source", "input"))
        elif method == "probe":
            # Remember the hardware, but only allow manual focusing until the sequence is verified.
            data.update(method="optical", probe_available=True)
        if not self._store_method(data):
            return False
        self._focus_edited = False
        self.status["z"] = "done"
        self.results["focus_ok"] = True
        if data.get("verified"):
            self.results["lift_checked"] = True
        self.log.append(t("guide.configured", method=t("guide.method."+data["method"])))
        self.save_state()
        self._tell_probe()
        return True

    def set_probe(self, yes: bool) -> None:
        """Compatibility for the simulator walkthroughs."""
        self._method_changed("probe" if yes else "optical")

    def _focus_value_changed(self, value: float) -> None:
        self.results.pop("focus_source", None)
        self.results["focus_extra"] = float(value)
        self._forget_lift()
        self._source_text()
        self._next_label()

    _dot_power_kept = None      # the laser whose last power stands in the field

    def _dot_lock(self) -> None:
        ""
        free = self.driver() is not None and not self.moving and not self.checklist_needed()
        for b in (self.b_dot, self.b_dot_up, self.b_dot_down):
            b.setEnabled(free)
        if self.focus_pad is not None and self.focus_pad.isVisible():
            self.focus_pad.refresh()

    def _dot_ways(self, on: bool) -> None:
        ""
        if on and self._dot_power_kept != self.profile.name:
            self._dot_power_kept = self.profile.name
            kept = last_values.last(self.profile.name, "focus", ((1.0, 1e6), (0.0, 100.0)))
            self.dot_power.setValue(kept[1] if kept else 0.5)
        for w in (self.dot_power_label, self.dot_power):
            w.setVisible(on)
        if on and self.focus_pad is None and hasattr(self.win, "move_head"):
            from .head_pad import HeadPad
            self.focus_pad = HeadPad(self.win, self, bed_map=False)
            self.focus_pad.locked = lambda: t("focus.dot.checklist") if self.checklist_needed() else ""
            self.focus_pad.b_stop.hide()        # the assistant has its own STOP on top, never two
            self.focus_row.insertWidget(1, self.focus_pad, 0, Qt.AlignTop)
        if self.focus_pad is not None:
            self.focus_pad.setVisible(on)
            if on:
                self.focus_pad.resume()
            else:
                self.focus_pad.stop_watching()

    def _focus_pad_drives(self) -> bool:
        p = self.focus_pad
        return p is not None and p.isVisible() and p._moving()

    def focus_dot(self) -> None:
        """One short test dot with the Fire rules of the main window (its question, its power limit)."""
        if self.win is None or self.driver() is None or self.moving or not hasattr(self.win, "fire") \
                or self._focus_pad_drives() or self.checklist_needed():
            return
        from .number_field import commit_typing
        if not commit_typing():                 # what stands in the field is what burns
            return
        self.log.append("Fokus: Testpunkt")
        if hasattr(self.win, "fire_dot"):       # nothing else: Fire itself burns with another number
            last_values.keep(self.profile.name, "focus", 1000, self.dot_power.value())      # 1000: no speed here
            # the one pulse of the main window, with its confirmed off
            self.win.fire_dot(ms=1000, limit=None, power=self.dot_power.value)

    FOCUS_REACH = 5.0       # mm up or down from where the first step began: the controller knows no end for Z

    def _nudge_goes(self, sign: int) -> bool:
        """The next half millimetre stays within FOCUS_REACH of the height the steps began at."""
        d = self.driver()
        pos = getattr(getattr(d, "status", None), "mpos", None)
        if not pos or len(pos) < 3:
            return False
        count = (d, getattr(getattr(d, "reports", None), "gen", None))      # after a restart Z is counted anew
        if self._nudge_from is None or self._nudge_from[0] != count:
            self._nudge_from = (count, float(pos[2]))
        gone = (float(pos[2]) - self._nudge_from[1]) * (-1.0 if self.profile.reverse_z else 1.0)
        return abs(gone + 0.5 * sign) <= self.FOCUS_REACH + 0.01 or gone * sign < 0

    _nudge_from = None      # (count of the controller, Z) at the first step

    def focus_nudge(self, sign: int) -> None:
        """0.5 mm up or down for the smallest dot; the beam is off while the head moves."""
        if self.held() or self.driver() is None:
            return
        if not self._z_direction_ok(sign):
            return
        if not self._nudge_goes(sign):
            self._say(t("focus.dot.reach", mm=f"{self.FOCUS_REACH:g}"))
            return
        if self.win is not None and hasattr(self.win, "fire"):
            self.win.fire(False)
        away = 0.5 * sign * (-1.0 if self.profile.reverse_z else 1.0)
        feed = min(Z_FEED, float(self.settings.get(112) or Z_FEED))
        self.run_custom(lambda d: d.jog(0, 0, away, feed), f"Z {away:+g} mm", lambda stopped: self._enter_focus())

    def z_test(self) -> bool:
        ""
        if self.held() or self._z_return or not self.has_z():
            return False
        self._z_view = "dir"
        self.z_question.clear()
        return self.z_move(1.0 if self.profile.reverse_z else -1.0)

    def _z_direction_ok(self, up):
        d = self.driver()
        if d is None:
            return False
        if up < 0 and not (getattr(d, "homed", False) or getattr(d, "manual_zero", False)):
            self._say(t("manual.z_up_only"))
            return False
        return True

    def z_move(self, dz: float) -> bool:
        if not self._z_direction_ok(-dz if self.profile.reverse_z else dz):
            return False
        feed = min(Z_FEED, float(self.settings.get(112) or Z_FEED))
        self._z_last = dz
        if self.win is not None and hasattr(self.win, "invalidate_reference"):
            try:
                self.win.invalidate_reference("Z im Einrichtungsassistenten bewegt")
            except Exception:  # noqa: BLE001
                pass
        return self.run_custom(lambda d: d.jog(0, 0, dz, feed), f"Z {dz:+g} mm", self._z_moved)

    def _z_ask(self, on: bool) -> None:
        self._z_pending = on
        self.z_intro.setVisible(not on)
        kind = self.results.get("focus")
        if kind in Z_ASK and "z" in self.page_scenes:
            self.page_scenes["z"].set_scene(("compare_" if on else "direction_")+kind)
        for b in (self.b_z_right, self.b_z_wrong, self.b_z_unsure):
            b.setVisible(on)
        self.b_z_test.setEnabled(not on and self.driver() is not None)

    def _z_remind(self) -> None:
        self.z_question.setStyleSheet(notice_style("attention"))
        self.z_question.setText(t("guide.change"))
        self.scroll.ensureWidgetVisible(self.b_z_right)

    def _z_moved(self, stopped: bool) -> None:
        if self._z_return:                            # the move back after the answer, reported on its own (F10)
            self._z_return = False
            if stopped:
                self._z_view = "dir"                  # the warning stays in sight, "Weiter" goes on
            QTimer.singleShot(0, self._enter_focus)
            QTimer.singleShot(0, self._next_label)
            text, style = self._z_after
            self.z_question.setText(text + (" Achtung: Die Rückfahrt wurde gestoppt, die Höhe steht noch bis zu 1 mm "
                                            "anders als vorher." if stopped else ""))
            self.z_question.setStyleSheet(_st(WARN_STYLE if stopped else style))
            return
        if stopped:
            self.z_question.setText((self.stop_reason or "Gestoppt.") + " Die Höhe kann bis zu 1 mm anders stehen als "
                                    "vorher. Prüfe den Abstand zum Material.")
            self.z_question.setStyleSheet(_st(WARN_STYLE))
            return
        # head or table may move: ask for the distance, that fits both
        self._z_ask(True)
        self._z_remind()
        self._next_label()

    def _z_go_back(self, text: str, style: str) -> None:
        ""
        self._z_ask(False)
        self._z_after = (text, style)
        self.z_question.setText(text + " Der Motor fährt jetzt wieder zurück.")
        self.z_question.setStyleSheet(_st(style))
        self._z_return = True
        self.z_intro.hide()
        self._next_label()
        if not self.z_move(-self._z_last):            # same raw direction, other way round
            self._z_return = False
            self._z_view = "dir"                      # the warning stays in sight
            self.z_intro.show()
            self._next_label()
            self.z_question.setText(text + " Achtung: Die Rückfahrt war nicht möglich, die Höhe steht noch 1 mm anders "
                                    "als vorher.")
            self.z_question.setStyleSheet(_st(WARN_STYLE))

    def z_unsure(self) -> None:
        if self._z_pending and not self.moving:
            self._z_view = "dir"
            self._z_go_back(t("guide.again"), NOTE_STYLE)

    def z_answer(self, right: bool) -> None:
        if not self._z_pending or self.moving:
            return
        old = (self.profile.enable_z, self.profile.reverse_z, self.profile.no_z_axis, self.profile.focus_setup)
        self.profile.focus_setup = {"method": "pending", "axis": self.results.get("focus")}
        self.profile.enable_z = True
        self.profile.no_z_axis = False
        if not right:
            self.profile.reverse_z = not self.profile.reverse_z
        if not self._save_profile():
            self.profile.enable_z, self.profile.reverse_z, self.profile.no_z_axis, self.profile.focus_setup = old
            self._z_go_back(SAVE_FAILED, WARN_STYLE)
            return
        self.results["z"] = {"enable_z": True, "reverse_z": self.profile.reverse_z}
        self._z_view = None
        self.results["z_direction_ok"] = right
        self.save_state()
        self.results.pop("focus_ok", None)
        self._z_go_back("✓ Die Richtung stimmt und ist gespeichert." if right else
                        "✓ Die Richtung war verkehrt herum. AxolBeam dreht sie um, das ist gespeichert.", OK_STYLE)
        self._next_label()

    # ------------------------------------------------------------ cameras page
    def cameras(self) -> list:
        panel = getattr(self.win, "camera_panel", None) if self.win is not None else None
        if panel is None:                       # no main window: the saved cameras (cameras.json)
            try:
                from ..camera.store import CameraStore, config_dir
                path = os.path.join(config_dir(), "cameras.json")
                # only an existing file (load() would create and save the default cameras)
                return list(CameraStore.load(path).cameras) if os.path.exists(path) else []
            except Exception:  # noqa: BLE001
                return []
        try:
            return list(panel.cameras())
        except Exception:  # noqa: BLE001
            return []

    CAM_KIND = {"overview": "Übersichtskamera", "head": "Kopfkamera"}
    # camera steps in their fixed order: button, explanation, short name
    CAM_ACTIONS = {
        "lens": ("Linse kalibrieren …", "Die Linse wird einmal vermessen, damit gerade Linien im Bild gerade sind. "
                 "Du hältst dafür ein Schachbrettmuster in verschiedenen Lagen vor die Kamera. Nichts bewegt sich.",
                 "Linse kalibrieren"),
        "align": ("setup.cam.align.start", "setup.cam.align.text", "Ausrichten"),
        "height": ("Kamerahöhe und Lage …", "AxolBeam bestimmt, wie hoch die Kamera über dem Bett hängt. Damit "
                   "stimmt das Bild auch bei dickem Material.", "Kamerahöhe"),
    }

    def _cam_title(self, cam) -> str:
        kind = self.CAM_KIND.get(cam.kind, "Kamera")
        # name the role only when the name does not say it already (no "Kopfkamera (Kopfkamera)")
        return cam.name if kind.lower()[:6] in cam.name.lower() else f"{cam.name} ({kind})"

    def _find_cameras(self) -> list:
        """USB cameras of this PC (the test mode never touches real devices)."""
        if self.cam_finder is not None:
            return self.cam_finder()
        if _no_prompts():
            return []
        from .camera_dialogs import list_usb_cameras
        return list_usb_cameras(on_notice=self.assign.endoscope_notice)

    def _enter_cameras(self) -> None:
        self._settle_profile()
        store = getattr(getattr(self.win, "camera_panel", None), "store", None)
        self.assign.cams = store.cameras if store is not None else self.cameras()
        # No connected laser is needed for network cameras. Only an actual simulator opts out.
        bridge = getattr(self.win, "bridge", None)
        sim = self._simulator or ((self._driver or getattr(bridge, "spec", "")) and self.is_simulator())
        self.assign.network = None if self.cam_finder is not None or _no_prompts() or sim else find_streams
        self.assign.search()
        self._log_cameras()
        self._build_cam_tasks()
        self._show_cam_task()

    def _log_cameras(self):
        self.log.append(t("guide.roles", n=len(self.assign.tiles), roles=", ".join(
            c.kind for c in self.assign.cams if c.kind in ("overview", "head")) or "–"))

    def _cams_changed(self) -> None:
        """A camera got its role: saved at once, the steps follow the choice."""
        self._log_cameras()
        panel = getattr(self.win, "camera_panel", None)
        if panel is not None:
            panel.cameras_changed()
        self.status["cameras"] = self.status["headcal"] = "open"
        self._build_cam_tasks()
        self._show_cam_task()

    def _build_cam_tasks(self) -> None:
        for old in self.cam_task_widgets.values():
            if getattr(old, "external_ok", False):
                old.b_ok.hide()
                old.b_ok.deleteLater()
        while self.cam_layout.count():
            it = self.cam_layout.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self.cam_buttons = {}
        self.cam_task_widgets = {}
        self.cam_action_ui = {}




        self.cam_tasks = [("which", None)]


        for kind, steps in (("overview", ("check", "lens")), ("head", ("check", "lens")),
                            ("overview", ("align", "height"))):
            self.cam_tasks += [(what, c) for c in self.cameras() if c.kind == kind for what in steps
                               if what != "height" or self._needs_height(c)]
        for n, (what, cam) in enumerate(self.cam_tasks):
            if what == "which":
                continue
            if what == "check":
                panel = getattr(self.win, "camera_panel", None)
                store = getattr(panel, "store", None)
                w = CameraCheck(cam, save=getattr(store, "save", None))
                w.b_ok.setParent(self)
                w.b_ok.hide()
                w.external_ok = True
                w.live.pictured.connect(lambda _on: self._next_label() if self.current_key() == "cameras" else None)
                w.set_confirmed(cam.name in self.results.get("cameras_ok", []))
                if cam.kind == "overview" and cam.name in self.results.get("cameras_cropped", []):
                    w.state = "cropped"
                    w.refresh()
                elif cam.name in self.results.get("cameras_blur", []):
                    w.state = "blur"
                    w.refresh()
                w.answered.connect(lambda a, c=cam: self._cam_answered(c, a))
            else:
                w = QWidget()
                lv = QVBoxLayout(w)
                lv.setContentsMargins(0, 0, 0, 0)
                lv.setSpacing(10)
                head_lens = what == "lens" and cam.kind == "head"
                button, description, _ = self.CAM_ACTIONS[what]
                if what == "align":
                    button, description = t(button), t(description)
                if what == "lens":
                    from .glas_dialog import NoticeLabel
                    from .head_cards import print_sheet
                    lv.addWidget(NoticeLabel(t("guide.card" if head_lens else "guide.board"), kind="attention"))
                    printing = QPushButton(t("headlens.print" if head_lens else "guide.print"))
                    printing.setAutoDefault(False)
                    printing.clicked.connect(lambda _, head=head_lens: print_sheet(self, overview=not head))
                    lv.addWidget(printing, 0, Qt.AlignLeft)
                    if head_lens:
                        from .head_lens_anim import CardAnim
                        an = CardAnim()
                    else:
                        from .chessboard_anim import ChessboardAnim
                        an = ChessboardAnim("overview")
                        an.in_machine = True
                        an.set_plan([("center", .5, .5, .53, 0, 0), ("tl", .12, .15, .53, 0, 0),
                                     ("br", .87, .85, .53, 0, 0), ("center", .5, .5, .53, 0, 0),
                                     ("left", .5, .5, .53, -1, 0)])
                        an.start()
                    lv.addWidget(an, 1)
                    button = t("guide.open")
                else:
                    w.explanation = _label(tr(description))
                    lv.addWidget(w.explanation)
                state = _label("")
                b = QPushButton(button)
                if what == "align":
                    b.setAutoDefault(False)
                b.clicked.connect(lambda _=False, c=cam, k=what: self._cam_action(c, k))
                if what == "align":
                    result_row = QHBoxLayout()
                    w.success = _label("✓", bold=True)
                    w.success.setStyleSheet("color:#60e5ac; font-size:18px;")
                    result_row.addWidget(w.success)
                    result_row.addWidget(state, 1)
                    lv.addLayout(result_row)
                else:
                    lv.addWidget(state)
                lv.addWidget(b, 0, Qt.AlignLeft)
                if what == "align":
                    lv.addStretch(1)


                self.cam_buttons[(cam.name, what)] = b
                self.cam_action_ui[n] = (state, b)
            w.setVisible(False)
            self.cam_layout.addWidget(w)
            self.cam_task_widgets[n] = w
        self.cam_i = max(0, min(self.cam_i, len(self.cam_tasks) - 1))

    def _cam_answered(self, cam, what: str) -> None:
        ok = self.results.setdefault("cameras_ok", [])
        blur = self.results.setdefault("cameras_blur", [])
        cropped = self.results.setdefault("cameras_cropped", [])
        if cam.name in cropped:
            cropped.remove(cam.name)
        if what == "ok":
            if cam.name not in ok:
                ok.append(cam.name)
            if cam.name in blur:
                blur.remove(cam.name)
        elif what in ("blur", "cropped"):
            if what == "cropped":
                cropped.append(cam.name)
            if cam.name in ok:
                ok.remove(cam.name)
            if cam.name not in blur:
                blur.append(cam.name)
            self.status["cameras"] = "open"
        elif what == "wrong":                       # back to the live tiles: click the right one
            if cam.name in ok:
                ok.remove(cam.name)
            self.cam_i = 0
            self.assign.search()
            self._show_cam_task()
        self.save_state()
        self._refresh_nav()
        self._next_label()

    def cam_task_name(self, task) -> str:
        what, cam = task
        if what == "which":
            return t("setup.cam.question")
        return f"{self._cam_title(cam)}: {self.CAM_ACTIONS[what][2] if what in self.CAM_ACTIONS else 'Bild prüfen'}"

    def _cam_short(self, cam) -> str:
        """Short camera name for the left list (no line break): "Übersicht"/"Kopf", or the own name if there
        are several cameras of that kind."""
        same = [c for c in self.cameras() if getattr(c, "kind", "") == cam.kind]
        short = {"overview": "Übersicht", "head": "Kopf"}.get(cam.kind)
        return short if short and len(same) <= 1 else cam.name

    def _cam_task_done(self, task) -> bool:
        """A passed camera step counts as done only if it really happened (picture confirmed, set-up measured)."""
        what, cam = task
        if what == "which":
            return True
        if what == "check" and cam.name in self.results.get("cameras_blur", []):
            return False
        if what == "check":
            return cam.name in self.results.get("cameras_ok", []) or self._cam_has(cam, "lens")
        return what in self.CAM_ACTIONS and self._cam_has(cam, what)      # unknown steps never count as done

    def _cam_has(self, cam, what: str) -> bool:
        """Is this camera step already done (also from an earlier session: the stored calibration counts)?"""

        attr = {"lens": "lens", "align": "alignments", "height": "cam_height"}.get(what, "-")
        if [cam.name, what] in self.results.get("cameras", []) and not hasattr(cam, attr):
            return True
        if what == "lens":
            return bool(getattr(cam, "lens", None))
        if what == "align":


            return any(not (isinstance(a, dict) and a.get("stale")) for a in getattr(cam, "alignments", None) or ())
        if what == "height":
            return float(getattr(cam, "cam_height", 0.0) or 0.0) > 0.0
        return False

    def _needs_height(self, cam) -> bool:
        """The height follows from lens and alignment by itself; the assistant only comes when that failed."""
        return self._cam_has(cam, "align") and not self._cam_has(cam, "height")

    def _cam_blocked(self, cam, what: str) -> str:
        """Why this step cannot start yet ("" = it can): the steps of a camera go strictly in order."""
        order = ["lens", "align", "height"]
        if not self._cam_task_done(("check", cam)):
            return "Bestätige zuerst das Bild der Kamera (ein Schritt zurück)."
        for before in order[:order.index(what)]:
            if not self._cam_has(cam, before):
                return f"Mache zuerst „{self.CAM_ACTIONS[before][2]}“ (mit „Zurück“), dann geht dieser Schritt."
        return ""

    def _cam_saved_note(self, cam, key: str = "setup.cam.saved") -> str:
        ""
        seen = cam is not None and cam.name in self.results.get("cameras_ok", [])
        return t(key) + ("" if seen else " " + t("setup.cam.picture_open"))

    def _alignment_note(self, cam) -> str:
        """Stored alignments are sorted by material height. Use the newest one's own lens and point pairs."""
        import numpy as np
        from ..camera.calib import OverviewCalibration
        from ..camera.orient import lens_to

        done = t("setup.cam.align.done")
        saved = (a for a in getattr(cam, "alignments", ()) if isinstance(a, dict) and not a.get("stale"))
        plane = self.results.get("align_plane", {}).get(cam.name)
        a = max(saved, default={}, key=lambda a: (a.get("date") or "",
                                                  [a.get("height"), a.get("bed_offset")] == plane))
        raw, bed = a.get("pts_raw"), a.get("pts_bed")
        if not raw or not bed or len(raw) != len(bed):
            return done
        try:
            cal = OverviewCalibration.from_dict(a)
            cal.lens = lens_to(a.get("lens_used", cal.lens), a.get("orient"))
            error = cal.raw_to_bed(raw) - bed
            worst = float(np.linalg.norm(error, axis=1).max())
        except (ImportError, KeyError, TypeError, ValueError, IndexError, np.linalg.LinAlgError):
            return done
        return t("setup.cam.align.error", mm=num(worst, 2)) if math.isfinite(worst) else done

    @staticmethod
    def _cam_step_moves(cam, what: str) -> bool:
        """The camera steps that move the head: alignment, camera height, and the lens of the head camera (the head
        drives over the small card)."""
        return what in ("align", "height") or (what == "lens" and getattr(cam, "kind", None) == "head")

    def _cam_gate(self, what: str, cam=None) -> bool:
        ""
        if not self._cam_step_moves(cam, what):
            return True
        d = self.driver()
        if d is None:
            if self.win is not None and not self.is_simulator():
                if getattr(self.win, "_beam_unknown", False) is True:       # not "release it" and no waiting
                    self._park_say(t("hint.lost.beam"), WARN_STYLE)
                    return False
                self._back_tries = 0
                self._park_say(t("setup.estop.release.here"), WARN_STYLE)
                self._wait_start()
                return False
            return True                     # no laser at all (tests, camera only): the step says so itself
        if self.checklist_needed():
            self._update_safety()
            self._park_say(t("setup.cam.checklist_first"), WARN_STYLE)
            return False
        return self._position_ready(d)

    def _cam_action(self, cam, what: str) -> None:
        if self._cam_blocked(cam, what):
            return
        if what == "align" and self._focus_pending():
            self._choose_focus()
            return
        if not self._cam_gate(what, cam):
            return
        previous = list(getattr(cam, "alignments", ()) or ()) if what == "align" else []
        try:
            before = repr(cam.to_dict())
        except Exception:  # noqa: BLE001
            before = None
        self.camera_wizard(cam, what)
        self._build_cam_tasks()                 # the camera height may have become a step (or not needed)
        try:
            changed = before is not None and repr(cam.to_dict()) != before
        except Exception:  # noqa: BLE001
            changed = False
        if what == "align":
            # Stay on the result. add_alignment replaces one entry, sorted by height. Remember the plane
            # to break ties in its minute-precision date on resume. Cancelling leaves all entries in place.
            for a in getattr(cam, "alignments", ()) or ():
                if isinstance(a, dict) and all(a is not old for old in previous):
                    self.results.setdefault("align_plane", {})[cam.name] = [a.get("height"), a.get("bed_offset")]
                    break
        elif changed and self._cam_has(cam, what):

            i = next((k for k, (w2, c2) in enumerate(self.cam_tasks) if w2 == what and c2 is cam), self.cam_i)
            if i + 1 < len(self.cam_tasks):
                self.cam_i = i + 1
        self._show_cam_task()

    def cam_nav_name(self, task) -> str:
        """Short name of a camera step for the left list."""
        what, cam = task
        if what == "which":
            return "Kameras zuordnen"
        if what in self.CAM_ACTIONS:
            return f"{self._cam_short(cam)}: {self.CAM_ACTIONS[what][2]}"


        earlier = self._cam_task_done(task) and cam.name not in self.results.get("cameras_ok", [])
        return f"{self._cam_short(cam)}: " + t("setup.cam.check_earlier" if earlier else "setup.cam.check")

    def _show_cam_task(self) -> None:
        what, cam = self.cam_tasks[self.cam_i]
        if self.current_key() == "cameras":
            step = (self.cam_i, what, getattr(cam, "kind", ""))
            if step != getattr(self, "_last_camera_step", None):
                self.log.append(f"Kameras {step[0]+1} · {what} · {step[2] or '-'}")
                self._last_camera_step = step
        self.sub_head.setText(tr(self.cam_task_name(self.cam_tasks[self.cam_i])))
        self.sub_head.show()
        self.model_camera_hint.setVisible(what == "which" and self.profile.model_id == "p2s")
        self.model_camera_hint.setText(t("setup.model.note") + "\n" + t("setup.model.cams"))
        self.assign.setVisible(what == "which")
        self.cam_box.setVisible(what != "which")
        scene = self.pages["cameras"].findChild(SceneWidget) if "cameras" in self.pages else None
        if scene is not None:                   # live pictures on the page: no drawing next to them
            scene.set_scene("align" if what == "align" else "camera")
            scene.setVisible(what in self.CAM_ACTIONS and what != "lens")
        for j, w in self.cam_task_widgets.items():
            w.setVisible(j == self.cam_i)
        ui = self.cam_action_ui.get(self.cam_i)
        if ui is not None:
            state, b = ui
            why = self._cam_blocked(cam, what)
            done = self._cam_has(cam, what)
            if what == "align":
                page = self.cam_task_widgets[self.cam_i]
                page.explanation.setVisible(not done)
                page.success.setVisible(done)
                b.setText(t("focus.choose" if self._focus_pending() else
                            "setup.cam.align.again" if done else "setup.cam.align.start"))
                b.setStyleSheet("" if done else self.MAIN_STYLE)
            if done:
                note = self._alignment_note(cam) if what == "align" else self._cam_saved_note(cam)
                if why:
                    note += " " + t("setup.cam.redo_blocked", why=why)
                elif what != "align":
                    note += " " + t("setup.cam.redo")
                state.setText(note)
                state.setStyleSheet("font-weight:bold; color:#f2f6ff; padding:4px;" if what == "align" else _st(OK_STYLE))
            else:
                state.setText(why or (t("guide.review_needed") if what == "align" and self._focus_pending() else ""))
                state.setStyleSheet(_st(WARN_STYLE))
            state.setVisible(bool(state.text()))
            b.setEnabled(not why)
        self._next_label()
        self._update_safety()
        self._refresh_nav()

    def _park_say(self, text: str, style: str = "") -> None:
        note = getattr(self, "park_note", None)
        if note is None:                    # the status line of the camera step that is shown
            ui = getattr(self, "cam_action_ui", {}).get(getattr(self, "cam_i", -1))
            note = ui[0] if ui else None
        self.log.append(text)
        if note is not None:
            try:
                note.setText(text)
                note.setStyleSheet(_st(style) if style else "")
                note.setVisible(True)
            except RuntimeError:            # the steps were rebuilt meanwhile
                pass

    def park_head(self) -> bool:
        """Cameras page: drive the head into the corner so it does not hide the chessboard. No beam; the
        usual checks apply (connected, safety list, known position)."""
        if self.moving:
            return False
        if self.driver() is None:
            self._park_say(t("setup.cam.head_away.offline"), WARN_STYLE)
            return False
        p = max(sw.PROBE_FROM, sw.MARGIN)
        st = sw.Step("move", t("setup.cam.head_away.go"), [sw.Move(p, p, self.feed)])

        def done(stopped: bool) -> None:
            self._park_say(t("setup.cam.head_away.stopped") if stopped else t("setup.cam.head_away.done"),
                           NOTE_STYLE if stopped else OK_STYLE)
        ok = self.run_step(st, done)
        if ok:
            self._park_say(t("setup.cam.head_away.running"))
        return ok

    def _after_lens(self, home: bool = True) -> None:
        """During the lens calibration the head may have been pushed by hand (emergency stop, motors off) -
        the program cannot see that. So the position counts as unknown afterwards: the next step that moves
        asks for the zero run first. A connection that the emergency stop cut is made again."""
        self.head_moved_by_hand()
        self._update_safety()
        if not home:
            self._park_say(t("setup.lens.cancelled.home"), NOTE_STYLE)
            return
        if self.driver() is None and self.win is not None and not self.is_simulator():
            if getattr(self.win, "_beam_unknown", False) is True:       # not "release it", and nothing connects
                self._park_say(t("hint.lost.beam"), WARN_STYLE)
                return

            self._back_tries = 0
            self._park_say(t("setup.estop.release"), NOTE_STYLE)
            self._wait_start()
            return
        self._home_after_lens()

    def _wait_start(self) -> None:
        ""
        if getattr(self, "_waiting", False):
            return
        self._waiting = True
        QTimer.singleShot(1500, self._wait_for_laser)

    def _port_there(self) -> bool:
        prof = self.profile
        if getattr(prof, "connection", "serial") != "serial":
            return True
        try:
            from serial.tools import list_ports
            return any(p.device == prof.address for p in list_ports.comports())
        except Exception:  # noqa: BLE001
            return True

    def _wait_for_laser(self) -> None:
        """After an emergency stop: connect again as soon as the port is back, without any message box."""
        self._waiting = False
        if self.driver() is None and not self.isVisible():
            return
        if self.driver() is None and getattr(self.win, "_beam_unknown", False) is True:
            self._park_say(t("hint.lost.beam"), WARN_STYLE)     # the waiting ends: connecting is his, by hand
            return
        if self.driver() is None:
            self._back_tries = getattr(self, "_back_tries", 0) + 1
            if self._back_tries == 90:               # three minutes: name the way by hand too, and keep waiting
                self._park_say(t("setup.estop.gone"), WARN_STYLE)
            if self._port_there():
                self.win._no_auto_home = True       # the assistant plans its own, revocable zero run: no second
                try:
                    self.win.connect_device(self.profile.address, quiet=True)
                except TypeError:
                    self.win.connect_device(self.profile.address)
                except Exception as e:  # noqa: BLE001
                    self.log.append(f"Neu verbinden: {e}")
                finally:
                    self.win._no_auto_home = False
            if self.driver() is None:
                self._waiting = True
                QTimer.singleShot(2000, self._wait_for_laser)
                return
        try:
            self.read_values()
        except Exception:  # noqa: BLE001
            pass
        self._update_safety()
        # the zero run is his click, always; the button is named only where it is in view
        self._park_say(t("setup.estop.back.home" if self._flash_home_bar() else "setup.estop.back.later"), OK_STYLE)

    def _home_after_lens(self) -> None:
        ""
        self._update_safety()
        if self.driver() is not None and self.homing():
            self._park_say(t("setup.lens.home" if self._flash_home_bar() else "setup.lens.home.later"), NOTE_STYLE)

    def head_moved_by_hand(self) -> None:
        """The head was pushed by hand (motors off): its position is unknown from now on. Nothing moves
        again before a zero run."""
        d = self.driver()
        if d is not None:


            for forget in (lambda: d.homed_axes.clear(), lambda: d._homed_axes.clear(),
                           lambda: setattr(d, "homed", False), lambda: setattr(d, "manual_zero", False)):
                try:
                    forget()
                except Exception:  # noqa: BLE001
                    pass
        self.results.pop("homed", None)
        self._home_pos = None
        self.save_state()
        self._update_safety()
        self._park_say(t("setup.cam.head_away.hand_done"), NOTE_STYLE)

    def cam_moves(self) -> bool:
        """Only a set-up step that can start now moves the head (choosing and the picture check do not)."""
        what, cam = self.cam_tasks[min(self.cam_i, len(self.cam_tasks) - 1)]
        return self._cam_step_moves(cam, what) and not self._cam_blocked(cam, what)

    def cam_step(self, step: int) -> None:
        self.cam_i = max(0, min(len(self.cam_tasks) - 1, self.cam_i + step))
        self._show_cam_task()
        self.scroll.verticalScrollBar().setValue(0)    # the next step starts at the top (was left scrolled down)

    def camera_wizard(self, cam, what: str) -> None:
        """Run a camera assistant (lens, alignment, camera height) inside this window."""
        panel = self.win.camera_panel
        self.cam_calls.append((cam.name, what))
        try:
            before = repr(cam.to_dict())
        except Exception:  # noqa: BLE001 - test doubles: count the call as done
            before = None
        start = {"lens": panel.calibrate_lens, "align": panel.calibrate, "height": panel.height_wizard}[what]
        ended = []

        def run(d):
            if what == "lens" and hasattr(d, "embedded"):
                d.embedded()
            ended.append(bool(self.run_inside(d)))
            return ended[-1]
        start(cam, run=run)
        cancelled = False
        try:
            cancelled = before is not None and repr(cam.to_dict()) == before
        except Exception:  # noqa: BLE001
            pass
        if what == "lens" and getattr(cam, "kind", None) != "head":



            self._after_lens(home=bool(ended and ended[-1]) and not cancelled)
        if cancelled:
            return
        self.results.setdefault("cameras", [])
        if [cam.name, what] not in self.results["cameras"]:
            self.results["cameras"].append([cam.name, what])

    def run_inside(self, dlg: QDialog) -> bool:
        """Show an assistant in place of the page instead of a second window; STOP stays in reach. Its own
        "Weiter" is then the only one. Returns True when it ended with "Fertig"."""
        if _no_prompts():
            return bool(dlg.exec())
        shown = [w for w in (self.nav, self.mascot, self.scroll, self.b_back, self.b_next, self.state_note) if not w.isHidden()]
        if getattr(self, "_footer_action", None) is not None:
            self._footer_action.hide()
        for w in (*shown, self.b_hc, self.b_hc_seen):
            w.setVisible(False)
        head, sub = self.head.text(), self.sub_head.text()
        self.sub_head.setText(dlg.windowTitle())
        self.sub_head.setVisible(True)
        dlg.setParent(self, Qt.Widget)
        dlg.setMinimumSize(0, 0)
        own = getattr(dlg, "b_stop_own", None)
        if own is not None:
            own.setVisible(False)               # the red STOP of this window is in reach
        self.mid.addWidget(dlg, 1)
        self._inside = dlg
        loop = QEventLoop(self)
        dlg.finished.connect(loop.quit)
        dlg.show()
        loop.exec()
        self._inside = None
        ok = QDialog.result(dlg) == QDialog.Accepted          # some assistants have an own .result
        self.mid.removeWidget(dlg)
        dlg.hide()
        dlg.setParent(None)
        for w in shown:
            w.setVisible(True)
        self.head.setText(head)
        self.sub_head.setText(sub)
        self.sub_head.setVisible(bool(sub))
        self._next_label()                      # the buttons of this page come back
        return ok

    # ------------------------------------------------------------ scan offset page
    NOT_MEASURED = -3.01                # lowest value of a field: shown as "nicht gemessen"

    def reported_top(self) -> float | None:
        """The slower of the reported top speeds of X and Y ($110/$111), None when not reported."""
        tops = [float(self.settings.get(k) or 0) for k in (110, 111)]
        tops = [t for t in tops if 0 < t < math.inf]
        return min(tops) if tops else None

    def scan_top(self) -> list[float]:
        """Speeds of the test: never faster than this laser can go."""
        rep = self.settings.get(110) or 0
        if rep <= 0:
            return []

        limits = (self.profile.max_speed_x, self.profile.max_speed_y, rep, self.settings.get(111) or 0)
        top = min(x for x in limits if x and x > 0)
        return sw.scan_speeds_for(top)

    def _enter_scan(self) -> None:
        self._settle_profile()
        speeds = self.scan_top()
        if speeds != self.scan_speeds:
            self._build_scan_rows(speeds)
        if self._scan_power_kept != self.profile.name:
            kept = last_values.last(self.profile.name, "scan", ((1, 1e6), (1, 100)))
            self.scan_power.setValue(kept[1] if kept else 20)
            self._scan_power_kept = self.profile.name


        if [float(x) for x in self.results.get("scan_speeds_used") or []] == [float(x) for x in self.scan_speeds]:
            for v, d in self.results.get("scan_measured") or []:
                if v in self.scan_speeds:
                    self.scan_spins[self.scan_speeds.index(v)].setValue(float(d))
        self._scan_refresh()

    def _build_scan_rows(self, speeds: list[float]) -> None:
        while self.scan_grid.count():
            w = self.scan_grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.scan_speeds, self.scan_spins = list(speeds), []
        self.scan_pic.set_labels([f"{sp:g}" for sp in speeds])
        self.scan_list.setText(t("scan.speeds", speeds=" · ".join(f"{sp:g}" for sp in speeds)) if speeds else "")
        for k, sp in enumerate(speeds):
            sb = ExactSpin()
            sb.setRange(self.NOT_MEASURED, 3)
            sb.setDecimals(2)
            sb.setSingleStep(0.01)
            sb.setSuffix(" mm")
            sb.setSpecialValueText(tr("nicht gemessen"))
            sb.setValue(self.NOT_MEASURED)
            sb.setMinimumWidth(150)
            self.scan_grid.addWidget(_label(f"Tempo {sp:g}", wrap=False), k, 0)
            self.scan_grid.addWidget(sb, k, 1)
            sb.valueChanged.connect(self._next_label)
            self.scan_spins.append(sb)

    def _scan_camera(self) -> bool:
        return self.head_calibration() is not None or self.grab_hook is not None

    def _scan_say(self, text: str, style: str = "") -> None:
        self.scan_state.setText(text)
        self.scan_state.setStyleSheet(_st(style) if style else notice_style("attention"))
        self.scan_state.setVisible(bool(text))

    def _scan_refresh(self) -> None:
        step = int(self.results.get("scan_step", 0))
        busy = self.scan_job.running
        self.scan_steps.set_index(step)
        self.scan_active.setVisible(bool(self.profile.scan_offset_enabled))
        again = step == 1 and self._scan_camera() and self._scan_holds()
        self._scan_again = again
        self.b_scan_burn.setText("Noch einmal messen" if again else
                                 "Testmuster brennen" if step == 0 else "Neues Testmuster brennen")
        self.b_scan_burn.setEnabled(self.win is not None and self.driver() is not None and not busy and not self.moving
                                    and not self._photo_on and bool(self.scan_speeds) and not self.checklist_needed())
        why = self._scan_locked()
        self.scan_why.setText(why)
        # Only describe the current prerequisite. Leave the actual safety controls and
        # any job/stop messages alone. The measurement page still needs its input rows.
        home = not self.home_bars["scan"].isHidden()
        pending = step == 0 and not busy and not self.moving and (home or bool(why))
        checking = bool(why and self.scan_speeds and self.driver() is not None and self.checklist_needed())
        self.scan_why.setVisible(bool(why) and (not home or checking))
        # The instruction above the ticks already serves as their heading.
        self.scan_check.title.setVisible(not checking and not self.scan_check.all_checked())
        self.scan_steps.setVisible(not pending)
        self.scan_list.setVisible(not pending)
        self.scan_intro.setVisible(not busy and step == 0)
        unread = again and self._scan_tried and not busy and not self.moving and not self._photo_on
        self.b_scan_new.setVisible(unread)          # nothing readable: burn again stronger, or measure by hand (M3)
        self.b_scan_new.setEnabled(self.b_scan_burn.isEnabled())
        self.scan_power_row.setVisible(not pending and (not again or unread))
        self.scan_power_hint.setVisible(unread)
        self.scan_hand.setVisible(step >= 1 and (unread or not again))

    def _scan_locked(self) -> str:
        """Why the burn button is locked, in one sentence ("" = it is not, or a burn or move says so itself)."""
        if self.driver() is None:
            return t("setup.scan.why.offline")
        if self.scan_job.running or self.moving:
            return ""
        if not self.scan_speeds:
            return "Die Steuerung meldet kein Höchsttempo. Ohne diesen Wert brennt AxolBeam kein Testmuster."
        if self.checklist_needed():
            return t("setup.scan.why.checklist")
        return t("setup.scan.why.window") if self.win is None else ""

    def scan_doc(self):
        return sw.scan_offset_test(speeds=self.scan_speeds, power=self.scan_power.value())

    def scan_run(self) -> None:
        """The one button: burn the pattern, then (with a head camera) measure every field by itself."""
        if self.moving or self.burning():
            return
        if self._scan_again:                        # what stands on the button
            self.scan_measure_all()
        else:
            self.scan_pattern()

    def _scan_offset(self):
        """How far the head camera looks beside the laser spot."""
        off = getattr(self.head_calibration(), "offset", None)
        return off if off is not None else (self.profile.head_camera_offset_x, self.profile.head_camera_offset_y)

    _scan_again = False     # "Noch einmal messen" stands on the button
    _scan_of = None         # burn_place.ground when the pattern was burnt here; a saved run has none

    def _scan_holds(self) -> bool:
        """Is the burnt pattern still where "scan_at" says? Not after a zero run, a STOP or another connection."""
        return burn_place.holds(self._scan_of, self.win, self.driver())

    def _scan_place(self, doc) -> bool:
        ""
        from .pattern_place import PatternPlaceDialog
        x0, y0, x1, y1 = doc.bounds()
        width, height = float(self.profile.width), float(self.profile.height)

        def refuse(pos) -> str:                     # afterwards the head camera must get over every field
            if not self._scan_camera():
                return ""
            field = {"x": sw.SCAN_FIELD["x"] + pos[0] - (x0 + x1) / 2, "y": sw.SCAN_FIELD["y"] + pos[1] - (y0 + y1) / 2}
            ox, oy = self._scan_offset()
            for k in range(len(self.scan_speeds)):
                cx, cy = sw.scan_field_center(k, field)
                if not (0 <= cx - ox <= width and 0 <= cy - oy <= height):
                    return t("scan.place.reach")
            return ""
        dlg = PatternPlaceDialog(self.win, doc, over=self, refuse=refuse)
        try:
            return bool(dlg.exec())
        finally:
            dlg.deleteLater()

    def scan_pattern(self) -> bool:
        """Burn the test pattern through the normal start path (all job checks), with the scan offset switched
        off for this job and at the place the user drove to, whatever the Laser panel says."""
        if self.win is None or not self.scan_speeds or not self._burn_ready():
            return False
        if burn_place.over_pi(self.driver()):
            self._scan_say(t("pattern.pi"), NOTE_STYLE)
            return False
        if (getattr(self.win, "rotary", None) or {}).get("enabled"):    # as pattern_ui.go: Y is the angle there
            self._scan_say(t("pattern.rotary"), NOTE_STYLE)
            return False
        self._settle_profile()
        doc = self.scan_doc()
        from .pattern_place import height_word, leaves_height
        if leaves_height(self.win, doc):
            self._scan_say(height_word(self.win.device), NOTE_STYLE)
            return False
        was = doc.bounds()
        if not self._scan_place(doc) or not self._burn_ready():     # that window was open for a while
            return False
        now = doc.bounds()
        at = [sw.SCAN_FIELD["x"] + now[0] - was[0], sw.SCAN_FIELD["y"] + now[1] - was[1]]
        dev0, box = self.win.device, getattr(getattr(self.win, "laser", None), "start_from", None)
        before = box.currentIndex() if box is not None else -1
        self.win.device = sw.device_for_scan_test(dev0)
        try:
            if box is not None:
                box.setCurrentIndex(box.findData("absolute"))
            self.win.run_test_doc(doc, "start", "Gravur-Feinschliff")
        finally:
            self.win.device = dev0
            if box is not None:
                box.setCurrentIndex(before)
        d = self.driver()
        if d is None or not getattr(d, "busy", False):
            self._scan_say("Es wurde nichts gebrannt.", NOTE_STYLE)
            return False
        for sb in self.scan_spins:                  # a new pattern: old numbers do not belong to it
            sb.setValue(self.NOT_MEASURED)
        self.results.pop("scan_measured", None)
        self.results.pop("scan_speeds_used", None)
        self.results["scan_at"] = at                # the head camera looks for the fields there
        self._scan_of = burn_place.ground(self.win, d)
        last_values.keep(self.profile.name, "scan", max(self.scan_speeds), self.scan_power.value())
        self._scan_tried = False
        self.results["scan_step"] = 0
        if hasattr(self, "_scan_off"):
            self._scan_off.stop()                   # the word on the burn before it
        self.scan_job.start(d)
        self._update_nav_lock()
        self._scan_refresh()
        return True

    def _scan_broken_off(self) -> None:
        """The test burn ended early. "The laser is off" is said only once the controller has confirmed it."""
        if not hasattr(self, "_scan_off"):
            self._scan_off = QTimer(self)
            self._scan_off.setInterval(200)
            self._scan_off.timeout.connect(self._scan_off_look)
        self._scan_off_drv = self.driver()
        self._scan_off.start()
        self._scan_off_look()

    def _scan_off_look(self) -> None:
        from .head_pad import kept_back
        d = self._scan_off_drv
        if d is None or not getattr(d, "connected", False) or d is not self.driver():
            self._scan_off.stop()                   # nobody will ever confirm it
            self._scan_say(t("hint.lost.beam"), WARN_STYLE)
        elif getattr(d, "over_pi", False) is True:  # the Pi confirms the STOP, not the beam
            self._scan_off.stop()
            self._scan_say(t("pad.stop.unsure"), WARN_STYLE)
        elif kept_back(d):
            self._scan_say(kept_back(d), WARN_STYLE)
        elif sw.stop_unsure(d):
            self._scan_say(t("stopbar.beam"), WARN_STYLE)
        elif not getattr(d, "busy", False):
            self._scan_off.stop()
            self._scan_say("Der Testbrand wurde abgebrochen. Der Laser ist aus.", NOTE_STYLE)

    def _scan_burnt(self, ok: bool) -> None:
        self._update_nav_lock()
        if not ok:
            self._scan_broken_off()
            self._scan_refresh()
            return
        self.results["scan_step"] = 1
        self.save_state()
        self._scan_refresh()
        if self._scan_camera():
            self.scan_measure_all()
        else:
            self._scan_say(t("scan.hand.now"), OK_STYLE)       # no head camera: straight to measuring by hand

    def scan_measure_all(self, k: int = 0) -> None:
        """Field after field with the head camera; what cannot be read stays "not measured"."""
        if k >= len(self.scan_speeds):
            n = len(self.scan_measurements())
            self._scan_tried = not n
            self._scan_say(f"{n} von {k} Feldern gemessen." if n else t("scan.manual.first"),
                           OK_STYLE if n else notice_style("attention"))
            if n:
                self.scan_apply()
            self._scan_refresh()
            return
        if k == 0:
            why = self.ask_head_orient()
            if why:
                self._scan_say(why, NOTE_STYLE)
                self._scan_refresh()
                return
        self._scan_say(f"Feld {k + 1} von {len(self.scan_speeds)} wird gemessen …")
        if not self.scan_measure(k, lambda: self._scan_next(k)):
            self._scan_refresh()

    def _scan_next(self, k: int) -> None:
        ""
        if k == 0 and self.scan_spins and self.scan_spins[0].value() <= self.NOT_MEASURED + 1e-6:
            self._scan_tried = True
            self._scan_say(t("scan.camera.unsure"), WARN_STYLE)
            self._scan_refresh()
            return
        self.scan_measure_all(k + 1)

    def scan_measure(self, k: int, then=None) -> bool:
        """Head camera: move over field k, take a picture, measure; then() afterwards. False = did not start."""
        if self.moving or self.burning():
            return False
        cal, cam = self.head_calibration(), copy.deepcopy(self.head_cam())      # one state for the whole way
        mm_per_px = getattr(cal, "mm_per_px", None) or self.head_scale
        if not mm_per_px and self.grab_hook is None:
            self._scan_say("Miss zuerst die Kopfkamera ein.", NOTE_STYLE)
            return False
        if not self._scan_holds():
            self._scan_say(t("scan.place.gone"), NOTE_STYLE)
            self._scan_refresh()
            return False
        at = self.results.get("scan_at")
        cx, cy = sw.scan_field_target(k, self.profile, self._scan_offset(), {"x": at[0], "y": at[1]} if at else None)
        st = sw.Step("move", f"Über Feld {self.scan_speeds[k]:g} mm/min", [sw.Move(cx, cy, self.feed)])

        def moved(stopped):
            if stopped:
                self._scan_say("Die Messung wurde gestoppt.", NOTE_STYLE)
                self._scan_refresh()
                return
            img, problem = self._photo_standing()
            if self._closing:
                return
            if problem == t("headcal.photo.stopped"):       # a STOP during the photo ends the row as well
                moved(True)
                return
            if img is not None and self.grab_hook is None:
                from .camera_panel import head_measure_picture
                img = head_measure_picture(cam, img)    # as when the head was measured in
            scale = mm_per_px or 0.05
            if img is not None and self.grab_hook is None and getattr(cal, "image_size", None):
                from ..camera.head_board import scaled, BoardError
                try:
                    scale = scaled(cal, (img.shape[1], img.shape[0])).mm_per_px
                except BoardError:
                    self._scan_say(t("still.aspect"), WARN_STYLE)
                    self._scan_refresh()
                    return
            d = None if img is None else sw.measure_scan_offset(img, scale)
            self.scan_spins[k].setValue(self.NOT_MEASURED if d is None else d)
            if then is not None:
                then()
        return self.run_step(st, moved)

    def scan_measurements(self) -> list[tuple[float, float]]:
        """Only what was measured: (speed, shift). An empty field is no zero (review F18)."""
        return [(sp, round(sb.value(), 3)) for sp, sb in zip(self.scan_speeds, self.scan_spins)
                if sb.value() > self.NOT_MEASURED + 1e-6]

    def scan_apply(self) -> list:
        """Measured shifts into the profile. All zero: nothing to correct, an old curve goes off (review F19).
        Nothing measured: everything stays as it is."""
        meas = self.scan_measurements()
        if not meas:
            return []
        rows = sw.scan_offsets_from_measurements(meas)
        flat = all(abs(r[1]) < 0.005 for r in rows)
        if not self._set_scan_curve([] if flat else rows):
            return []
        self.results["scan_measured"] = [list(m) for m in meas]
        self.results["scan_speeds_used"] = list(self.scan_speeds)
        self.results["scan_offsets"] = rows
        self.scan_done.setText("✓ Die Rückzeilen liegen genau. Eine Korrektur ist nicht nötig." if flat else
                               "✓ Die Korrektur ist gespeichert und eingeschaltet.")
        self.scan_done.setToolTip("\n".join(f"{v:g} mm/min: {d:+.2f} mm" for v, d in meas))
        self.scan_done.setStyleSheet(_st(OK_STYLE))
        self.save_state()
        return rows

    def _set_scan_curve(self, rows: list) -> bool:
        old = (self.profile.scan_offsets, self.profile.scan_offset_enabled)
        sw.apply_scan_offsets(self.profile, rows)
        if not self._save_profile():
            self.profile.scan_offsets, self.profile.scan_offset_enabled = old
            self.scan_done.setText(SAVE_FAILED)
            self.scan_done.setStyleSheet(_st(WARN_STYLE))
            return False
        return True

    def scan_switch_off(self) -> None:
        if self._set_scan_curve([]):
            for k in ("scan_offsets", "scan_measured", "scan_speeds_used"):
                self.results.pop(k, None)
            for sb in self.scan_spins:
                sb.setValue(self.NOT_MEASURED)
            self.status["scan"] = "open"
            self._refresh_nav()
            self.scan_done.setText("Die Korrektur ist ausgeschaltet.")
            self.scan_done.setStyleSheet(_st(NOTE_STYLE))
            self.save_state()
        self._scan_refresh()

    # ------------------------------------------------------------ summary page
    def origin_notes(self) -> list:
        """Warnings of the zero-point page: the corner check writes "home_warnings" (older states
        "origin_warnings"); both were meant, only one was read (review F: summary never showed them)."""
        out = []
        for k in ("home_warnings", "origin_warnings"):
            for n in self.results.get(k) or []:
                if n not in out:
                    out.append(n)
        return out

    def _summary_text(self, key: str, st: str) -> str:
        """What stands behind a point of the summary: for the connection and the cameras what it really is."""
        if key == "connect" and st == "done":
            if self.driver() is None:
                return t("setup.summary.offline")
            if type(self.driver()).__name__ == "RemoteDriver":
                return t("setup.summary.pi")
            return t("setup.summary.sim" if self.is_simulator() else "setup.summary.usb")
        if key == "z" and st == "done":
            method = (self.profile.focus_setup or {}).get("method")
            if method in ("probe", "optical", "spacer"):
                return t("setup.summary.focus." + method)
            if method in ("fixed", "internal"):
                return t("guide.method." + method)
        if key == "cameras" and st == "none":
            return t("setup.summary.cam_unused" if self.assign.tiles else "setup.summary.cam_none")
        if key == "autotest" and st == "none":
            return t("setup.summary.no_switches")
        return STATUS_TEXT[st]

    def _enter_summary(self, failed: bool = False) -> None:
        rows, missing, first = [], False, ""
        for g in range(len(GROUPS)):
            for k in self.visible_pages(g):
                if k == "summary":
                    continue
                if k == "wifi":

                    pi = type(self.driver()).__name__ == "RemoteDriver"
                    if pi or self.mode_wifi.isChecked():
                        rows.append((PAGE_NAMES[k], t("setup.summary.wifi_on" if pi else "setup.summary.wifi_open"),
                                     "ok" if pi else "missing"))
                        missing = missing or not pi
                        first = first or ("" if pi else k)
                    continue
                st = self.status.get(k, "open")
                if st != "done" and self.page_task_done(k):
                    st = "done"                 # really done (connected, homed ...), only never left with "Weiter" (S1)
                if not first and k not in OPTIONAL and st not in ("done", "none"):
                    first = k
                if k in OPTIONAL and st != "done":
                    rows.append((PAGE_NAMES[k], "freiwillig, nicht gemacht", "none"))
                    continue
                rows.append((PAGE_NAMES[k], self._summary_text(k, st), {"done": "ok", "none": "none"}.get(st, "missing")))
                missing = missing or st not in ("done", "none")
        self.summary.show_facts(rows)
        self._summary_first_open = first
        self.b_summary_open.setVisible(bool(first))
        if first:
            self.b_summary_open.setText(t("setup.summary.go_open", name=tr(PAGE_NAMES[first])))

        self.summary_head.setText("Fast fertig. Ein paar Punkte sind noch offen:" if missing else
                                  "Geschafft! Dein Laser ist eingerichtet.")
        scene = self.pages["summary"].findChild(SceneWidget) if "summary" in self.pages else None
        if scene is not None:                   # the big green tick only when everything is done
            scene.setVisible(not missing)
        notes = ["⚠ " + n for n in self.origin_notes()]
        if failed:
            notes.insert(0, t("setup.save.no_laser") if self._laser_unknown() else SAVE_FAILED)
        elif missing:
            notes.insert(0, t("setup.summary.open_note"))
        else:
            notes.insert(0, t("setup.summary.save_profile"))
        self.summary_note.setText("\n\n".join(notes))
        self.summary_note.setStyleSheet(_st(WARN_STYLE) if failed else "")

def open_wizard(win, modal: bool = True, page: str = "", found: dict | None = None) -> SetupWizard:
    dlg = SetupWizard(win)
    win._setup_dlg = dlg
    if found or page:
        dlg._init_who(existing=True)
    if found:
        if modal and not _no_prompts():
            QTimer.singleShot(0, lambda: dlg.use_found(found))
        else:
            dlg.use_found(found)
    if page and page in dlg.status:
        dlg.go_to(page)
    if modal and not _no_prompts():
        dlg.exec()
    return dlg
