"""Camera View (switch between cameras, picture-in-picture, straightened view,
design on top, crosshair at the laser spot, snapshot, recording, stream) and
the lens wizard (printed chessboard -> lens / fisheye correction)."""
from __future__ import annotations
from .number_field import ExactSpin
from .camera_state import show_waiting
from .glas_dialog import NOTICE_COLORS, GlasBackground, NoticeLabel
from .winfit import fit_resize, wizard_body

import os
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QHBoxLayout, QLabel, QListWidget, QMessageBox, QPushButton, QSlider, QToolButton,
                               QVBoxLayout, QWidget)

from ..camera import lens as L
from ..camera.orient import same as OR_same
from ..camera.capture import array_to_qimage
from ..camera.live import Recorder, encode_jpeg, feed
from ..camera.store import CameraConfig
from .texts import t
from . import trace as _trace


class PreviewAge:
    """A read of the same frame must not extend its lifetime in a measuring window."""

    LIMIT_S = 2.0

    def __init__(self):
        self.reset()

    def reset(self, count=None):
        self.count, self.changed = count, None

    def observe(self, count, img):
        if img is None:
            self.reset(count)
        elif count != self.count:
            self.count, self.changed = count, time.monotonic()
        return self.current()

    def current(self):
        return self.changed is not None and time.monotonic() - self.changed <= self.LIMIT_S


class FrameView(QWidget):
    """Shows frames; wheel zooms, drag pans, double click fits. Optional paint
    hook for overlays (in image pixels) and a small second picture (PiP)."""

    def __init__(self):
        super().__init__()
        self.img: QImage | None = None
        self.pip: QImage | None = None
        self.pip_corner = "br"
        self.pip_clicked = None
        self.painter_hook = None
        self.message = ""           # Hinweis mitten im Bildbereich, solange kein Bild da ist
        self.zoom = 1.0
        self.center = None          # image point at the view centre (None = fit)
        self._drag = None
        self.setMinimumSize(320, 240)

    def set_frame(self, img: QImage | None):
        self.img = img
        self.update()

    def fit(self):
        self.zoom, self.center = 1.0, None
        self.update()

    def image_rect(self) -> QRectF:
        if self.img is None:
            return QRectF()
        s = min(self.width() / self.img.width(), self.height() / self.img.height()) * self.zoom
        w, h = self.img.width() * s, self.img.height() * s
        if self.center is None:
            return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        cx, cy = self.center
        return QRectF(self.width() / 2 - cx * s, self.height() / 2 - cy * s, w, h)

    def pip_rect(self) -> QRectF:
        if self.pip is None:
            return QRectF()
        w = self.width() * 0.28
        h = w * self.pip.height() / max(1, self.pip.width())
        m = 8
        x = m if self.pip_corner in ("tl", "bl") else self.width() - w - m
        y = m if self.pip_corner in ("tl", "tr") else self.height() - h - m
        return QRectF(x, y, w, h)

    def paintEvent(self, _):
        p = QPainter(self)
        from . import theme
        p.fillRect(self.rect(), QColor(5, 8, 15))
        p.setPen(QPen(QColor(79, 209, 255, 70), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.img is None:
            p.setPen(QColor(160, 160, 160))
            from . import i18n_de
            from .texts import t
            txt = self.message
            if txt and getattr(i18n_de, "LANGUAGE", "de") == "en":
                txt = i18n_de.en_of(txt)
            txt = txt or t("camera.connecting")
            # waiting picture instead of a black area: a camera drawn in outline above the sentence
            p.setRenderHint(QPainter.Antialiasing)
            s = max(18.0, min(48.0, min(self.width(), self.height()) / 6))
            cx, cy = self.width() / 2, self.height() / 2 - s * 0.9
            col = QColor(79, 209, 255, 150)
            p.setPen(QPen(col, max(1.5, s / 16)))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(cx - s, cy - s * 0.6, 2 * s, s * 1.3), s * 0.18, s * 0.18)
            p.drawRect(QRectF(cx - s * 0.35, cy - s * 0.85, s * 0.7, s * 0.25))
            p.drawEllipse(QPointF(cx, cy + s * 0.05), s * 0.42, s * 0.42)
            p.setPen(QColor(160, 160, 160))
            p.drawText(QRectF(24, cy + s * 0.9, self.width() - 48, self.height() - cy - s * 0.9 - 12),
                       Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, txt)
            return
        r = self.image_rect()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(r, self.img)
        if self.painter_hook:
            p.save()
            p.translate(r.topLeft())
            s = r.width() / self.img.width()
            p.scale(s, s)
            self.painter_hook(p, self.img.width(), self.img.height(), s)
            p.restore()
        if self.pip is not None:
            pr = self.pip_rect()
            p.drawImage(pr, self.pip)
            p.setPen(QPen(QColor(230, 230, 230), 1))
            p.drawRect(pr)

    def wheelEvent(self, ev):
        if self.img is None:
            return
        r = self.image_rect()
        s = r.width() / self.img.width()
        pos = ev.position()
        ix, iy = (pos.x() - r.x()) / s, (pos.y() - r.y()) / s
        k = 1.25 if ev.angleDelta().y() > 0 else 0.8
        self.zoom = max(1.0, min(40.0, self.zoom * k))
        if self.zoom == 1.0:
            self.center = None
        else:
            s2 = min(self.width() / self.img.width(), self.height() / self.img.height()) * self.zoom
            self.center = (ix - (pos.x() - self.width() / 2) / s2, iy - (pos.y() - self.height() / 2) / s2)
        self.update()

    def mousePressEvent(self, ev):
        if self.pip is not None and self.pip_rect().contains(ev.position()):
            if self.pip_clicked:
                self.pip_clicked()
            return
        self._drag = ev.position()

    def mouseMoveEvent(self, ev):
        if self._drag is None or self.img is None or self.zoom == 1.0:
            return
        r = self.image_rect()
        s = r.width() / self.img.width()
        d = ev.position() - self._drag
        self._drag = ev.position()
        cx, cy = self.center or (self.img.width() / 2, self.img.height() / 2)
        self.center = (cx - d.x() / s, cy - d.y() / s)
        self.update()

    def mouseReleaseEvent(self, ev):
        self._drag = None

    def mouseDoubleClickEvent(self, ev):
        self.fit()


def _corner_icon(k: str):
    """A small frame with the chosen corner filled: where the second camera's picture sits."""
    from PySide6.QtGui import QIcon, QPixmap
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(170, 195, 230), 2))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(4, 7, 24, 18), 2, 2)
    x = 7 if k in ("tl", "bl") else 17
    y = 10 if k in ("tl", "tr") else 16
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(79, 209, 255))
    p.drawRect(QRectF(x, y, 8, 6))
    p.end()
    return QIcon(pm)


def _rec_icon(recording: bool, lit: bool = True):
    """Rec: a red dot. While recording: a red square (stop), blinking."""
    from PySide6.QtGui import QIcon, QPixmap
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 70, 70, 255 if lit else 90))
    if recording:
        p.drawRoundedRect(QRectF(8, 8, 16, 16), 2, 2)
    else:
        p.drawEllipse(QRectF(7, 7, 18, 18))
    p.end()
    return QIcon(pm)


class LiveWindow(QDialog):
    """Camera View: pick the camera (F9 cycles), second camera small in a corner
    (click swaps), straighten, design on top, crosshair at the laser spot,
    snapshot, recording / time lapse, stream."""

    closed = Signal()

    def __init__(self, panel, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Camera View")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setModal(False)
        self.panel = panel
        self.store = panel.store
        self.cur_feed = None
        self.pip_feed = None
        self.cur_cam: CameraConfig | None = None
        self.pip_cam: CameraConfig | None = None
        self.last = -1
        self.pip_last = -1
        self.recorder: Recorder | None = None
        self._last_frame: np.ndarray | None = None

        from .tips import tip
        from . import theme
        self.setObjectName("camlive")
        from .glas_controls import BTN_QSS
        # glass look like the other cards: transparent ground, glass buttons, no grey standard buttons
        self.setStyleSheet(BTN_QSS + "QDialog#camlive { background: transparent; }"
                           "QLabel#camsoft { color: #8fa6c8; }")
        H = 28                               # one height for every control: the rows line up cleanly
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 4, 6, 6)
        v.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.combo = QComboBox()
        for c in self.store.cameras:
            self.combo.addItem(("Hauptkamera: " if c.main else {"overview": "Übersicht: ", "head": "Kopf: "}.get(
                c.kind, "")) + c.name)
        self.combo.currentIndexChanged.connect(self.switch)
        tip(self.combo, "The camera shown large. F9 switches to the next camera.",
            "Die Kamera, die groß gezeigt wird. F9 schaltet zur nächsten Kamera.")
        self.pip_box = QComboBox()
        self.pip_box.addItem("aus", -1)
        for i, c in enumerate(self.store.cameras):
            self.pip_box.addItem(c.name, i)
        self.pip_box.currentIndexChanged.connect(self.switch_pip)
        tip(self.pip_box, "Second camera small: shows a second camera as a small picture in a corner of the view, "
            "e.g. the head camera next to the overview. A click on the small picture swaps the two.",
            "Zweite Kamera klein: zeigt eine zweite Kamera als kleines Bild in einer Ecke der Ansicht, z. B. die "
            "Kopfkamera neben der Übersicht. Ein Klick auf das kleine Bild tauscht die beiden.")
        self.corner_btns = {}
        corner_box = QWidget()
        cb = QHBoxLayout(corner_box)
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(2)
        self.corner_lbl = QLabel("Ecke")
        self.corner_lbl.setContentsMargins(8, 0, 2, 0)
        self.corner_lbl.setObjectName("camsoft")
        cb.addWidget(self.corner_lbl)
        from PySide6.QtWidgets import QButtonGroup, QToolButton
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        for k, de, en in (("tl", "oben links", "top left"), ("tr", "oben rechts", "top right"),
                          ("bl", "unten links", "bottom left"), ("br", "unten rechts", "bottom right")):
            b = QToolButton()
            b.setObjectName("glassym")
            b.setCheckable(True)
            b.setIcon(_corner_icon(k))
            b.setFixedSize(H, H)
            b.setCursor(Qt.PointingHandCursor)
            tip(b, f"Corner for the small picture: {en}.", f"Ecke für das kleine Bild: {de}.")
            b.clicked.connect(lambda _=False, k=k: self._set_corner(k))
            grp.addButton(b)
            cb.addWidget(b)
            self.corner_btns[k] = b
        self.corner_btns["br"].setChecked(True)
        self.corner_box = corner_box
        self.straight = QCheckBox("Entzerrt")
        self.straight.setToolTip("Linsenkorrektur anwenden. Übersichtskamera: Draufsicht der Arbeitsfläche.")
        self.straight.setChecked(True)
        self.design = QCheckBox("Entwurf")
        self.design.setChecked(True)
        tip(self.design, "Draws your design on top of the straightened overview picture, so you see where it will "
            "be lasered on the material.",
            "Zeichnet deinen Entwurf auf das entzerrte Übersichtsbild, damit du siehst, wo er auf dem Material "
            "gelasert wird.")
        self.cross = QCheckBox("Laserposition anzeigen (Fadenkreuz)")
        self.cross.setChecked(True)
        self.cross.setToolTip(
            "Zeichnet ein rotes Fadenkreuz (je eine Linie quer und senkrecht über das ganze Bild) auf die Stelle, "
            "an der der Laser gerade arbeitet. Kopfkamera mit Kalibrierung: Laserpunkt = Bildmitte abzüglich "
            "Kamera-Versatz. Übersichtskamera (entzerrt): aktuelle Kopfposition der Maschine. Sonst: Bildmitte.")
        l_cam = QLabel("Kamera (F9)")
        l_cam.setObjectName("camsoft")
        l_pip = QLabel("Zweite Kamera klein")
        l_pip.setObjectName("camsoft")
        tip(l_pip, self.pip_box.property("en_tip") or "", None)
        for w in (self.combo, self.pip_box):
            w.setFixedHeight(H)
        lw = max(l_cam.sizeHint().width(), l_pip.sizeHint().width())
        for lbl in (l_cam, l_pip):                  # both rows start their box at the same place
            lbl.setFixedWidth(lw)
            lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top.addWidget(l_cam, 0, Qt.AlignVCenter)
        top.addWidget(self.combo, 1, Qt.AlignVCenter)
        v.addLayout(top)
        second = QHBoxLayout()               # second camera small, and its corner (only shown with a second camera)
        second.setSpacing(6)
        second.addWidget(l_pip, 0, Qt.AlignVCenter)
        second.addWidget(self.pip_box, 1, Qt.AlignVCenter)
        second.addWidget(corner_box, 0, Qt.AlignVCenter)
        v.addLayout(second)
        opts = QHBoxLayout()                 # second row: the view options, so the bar also fits a narrow column
        opts.setSpacing(14)
        for w in (self.straight, self.design, self.cross):
            opts.addWidget(w, 0, Qt.AlignVCenter)
        opts.addStretch(1)
        v.addLayout(opts)
        self.view = FrameView()
        self.view.painter_hook = self._paint_overlay
        self.view.pip_clicked = self.swap
        v.addWidget(self.view, 1)
        from .usb_controls import PictureControls
        self.picture_controls = PictureControls(v, self.view, lambda: self.cur_cam, panel)
        self.b_add_cam = QPushButton("Kamera hinzufügen …")
        self.b_add_cam.setObjectName("glasbtn")
        self.b_add_cam.setFixedHeight(H)
        self.b_add_cam.clicked.connect(self._add_camera)
        tip(self.b_add_cam, "Set up a camera: pick it from the list of connected cameras.",
            "Eine Kamera einrichten: aus der Liste der angeschlossenen Kameras wählen.")
        v.addWidget(self.b_add_cam, 0, Qt.AlignHCenter)
        if self.store.cameras:
            self.b_add_cam.hide()
        else:
            self.view.message = ("Keine Kamera eingerichtet. Klicke auf „Kamera hinzufügen …“ und wähle deine "
                                 "Kamera aus der Liste.")
        row = QHBoxLayout()
        row.setSpacing(6)
        b_snap = QPushButton("Snapshot")
        b_snap.setObjectName("glasbtn")
        b_snap.clicked.connect(self.snapshot)
        tip(b_snap, "Save the current picture as a JPG file in Pictures\\AxolBeam.",
            "Speichert das aktuelle Bild als JPG-Datei in Bilder\\AxolBeam.")
        self.b_snap = b_snap
        self.b_rec = QPushButton(t("camera.rec"))
        self.b_rec.setProperty("no_i18n", True)
        self.b_rec.setObjectName("glasbtn")
        self.b_rec.setIcon(_rec_icon(False))
        self.b_rec.clicked.connect(self.toggle_record)
        tip(self.b_rec, "Record a video of the large camera (asks for the file name). With time-lapse > 0 only one "
            "picture every n seconds. Click again to stop.",
            "Nimmt ein Video der großen Kamera auf (fragt nach dem Dateinamen). Mit Zeitraffer > 0 nur ein Bild alle "
            "n Sekunden. Nochmal klicken beendet die Aufnahme.")
        self.lapse = ExactSpin()
        self.lapse.setRange(0, 600)
        self.lapse.setDecimals(1)
        self.lapse.setSuffix(" s")
        self.lapse.setToolTip("0 = normales Video; > 0 = Zeitraffer, ein Bild alle n Sekunden")
        self.stream = QCheckBox("Stream")
        self.stream.setToolTip("Alle Kameras als MJPEG-Stream (Einstellungen: Port, Hausnetz)")
        self.stream.setChecked(panel.stream_server is not None)
        self.stream.toggled.connect(panel.set_streaming)
        self.state = QLabel("")
        self.state.setObjectName("camsoft")
        self.state.setWordWrap(True)          # a line of its own above the buttons: never cut off
        self.state.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        l_lapse = QLabel("Zeitraffer")
        l_lapse.setObjectName("camsoft")
        l_lapse.setToolTip(self.lapse.toolTip())
        for w in (b_snap, self.b_rec, self.lapse):
            w.setFixedHeight(H)
        b_snap.setMinimumWidth(96)
        self.b_rec.setMinimumWidth(84)
        self.lapse.setFixedWidth(84)
        for w in (b_snap, self.b_rec, l_lapse, self.lapse, self.stream):
            row.addWidget(w, 0, Qt.AlignVCenter)
        row.addStretch(1)
        v.addWidget(self.state)
        v.addLayout(row)
        self._pip_controls()
        sc = QShortcut(QKeySequence("F9"), self, activated=self.next_camera)
        sc.setContext(Qt.ApplicationShortcut)     # docked in the main window: F9 works everywhere
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)
        fit_resize(self, 1100, 760)
        main = next((i for i, c in enumerate(self.store.cameras) if c.main), 0)
        self.combo.setCurrentIndex(main)
        self.switch()

    def _set_corner(self, k: str):
        self.view.pip_corner = k
        self.corner_btns[k].setChecked(True)
        self.view.update()

    def _pip_controls(self):
        """The corner choice only makes sense with a second camera: shown and usable only then."""
        j = self.pip_box.currentData()
        on = j is not None and j >= 0
        self.corner_box.setVisible(on)
        self.corner_box.setEnabled(on)

    def _add_camera(self):
        add = getattr(self.panel, "add_camera", None)
        if add is not None:
            add()

    # ---------------------------------------------------------------- feeds
    def next_camera(self):
        n = self.combo.count()
        if n:
            self.combo.setCurrentIndex((self.combo.currentIndex() + 1) % n)

    def swap(self):
        a, b = self.combo.currentIndex(), self.pip_box.currentData()
        if b is None or b < 0:
            return
        self.pip_box.setCurrentIndex(self.pip_box.findData(a))
        self.combo.setCurrentIndex(b)

    def switch(self, *_):
        i = self.combo.currentIndex()
        if self.cur_feed:
            self.cur_feed.release()
            self.cur_feed = None
        if not (0 <= i < len(self.store.cameras)):
            return
        self.cur_cam = self.store.cameras[i]

        self.view.img = None
        self.view.message = ""
        self._last_frame = None
        self.view.update()
        self.cur_feed = feed(self.cur_cam.source).start()
        self.picture_controls.refresh()
        self.last = -1
        self.view.fit()

    def switch_pip(self, *_):
        if self.pip_feed:
            self.pip_feed.release()
            self.pip_feed = None
        j = self.pip_box.currentData()
        self.view.pip = None
        self._pip_controls()
        if j is None or j < 0 or j >= len(self.store.cameras):
            self.pip_cam = None
            return
        self.pip_cam = self.store.cameras[j]
        self.pip_feed = feed(self.pip_cam.source).start()
        self.pip_last = -1

    def _process(self, cam: CameraConfig, img: np.ndarray, ppm: float = 1.5) -> np.ndarray:
        from .camera_panel import apply_image_settings
        if not self.straight.isChecked():
            return apply_image_settings(img, cam.settings)
        if cam.kind == "overview" and self.panel.calibration(cam) is not None:
            return self.panel.rectify_cam(cam, img, ppm=ppm)
        from .camera_panel import straighten
        return straighten(cam, img)

    def tick(self):
        if self.recorder:                    # recording: the red square blinks (twice a second)
            on = int(time.monotonic() * 2) % 2 == 0
            if getattr(self, "_rec_blink", None) != on:
                self._rec_blink = on
                self.b_rec.setIcon(_rec_icon(True, on))
        f = self.cur_feed
        if f is not None:
            n, img = f.count, f.frame
            if img is None:                  # one sentence, inside the picture area (not also below it)
                show_waiting(self.state, f)
                if self.view.message != self.state.text():
                    self.view.message = self.state.text()
                    self.view.setToolTip(self.state.toolTip())
                    self.view.update()
                self.state.setText("")
            elif n != self.last:
                self.view.message = ""
                self.view.setToolTip("")
                self.last = n
                bad = ""
                try:
                    out = self._process(self.cur_cam, img)
                except Exception as e:  # noqa: BLE001 - the raw picture is better than none, but it says so
                    out, bad = img, str(e)
                self._last_frame = out
                self.view.set_frame(array_to_qimage(out))
                rec = f" · Aufnahme {self.recorder.frames} Bilder" if self.recorder else ""
                self.state.setText((t("camera.not_straight") if bad else f.status) + rec)
                self.state.setToolTip(bad)
            if img is not None and getattr(f, "error", None):    # an old picture with a failing camera: say so
                self.state.setText(t("camera.stale"))
                self.state.setToolTip(str(f.status))
        g = self.pip_feed
        if g is not None and g.frame is not None and g.count != self.pip_last:
            self.pip_last = g.count
            try:
                small = self._process(self.pip_cam, g.frame, ppm=0.6)
            except Exception:
                small = g.frame
            self.view.pip = array_to_qimage(small)
            self.view.update()

    # ------------------------------------------------------------- overlay
    def _paint_overlay(self, p: QPainter, w: int, h: int, s: float):
        c = self.cur_cam
        if c is None:
            return
        straight_over = (c.kind == "overview" and self.straight.isChecked()
                         and self.panel.calibration(c) is not None)
        doc = self.panel.host.doc
        if self.cross.isChecked():
            p.setPen(QPen(QColor(255, 60, 60), 1.0 / s))
            cx, cy = w / 2, h / 2
            cal = c.head() if c.kind == "head" else None
            if cal is not None:
                # laser spot = image centre minus the camera offset, in pixels
                import math
                r = math.radians(cal.rot_deg)
                dx, dy = -cal.offset[0], -cal.offset[1]
                ux = (dx * math.cos(-r) - dy * math.sin(-r)) / cal.mm_per_px * (w / cal.image_size[0])
                uy = (dx * math.sin(-r) + dy * math.cos(-r)) / cal.mm_per_px * (w / cal.image_size[0])
                cx, cy = w / 2 + ux, h / 2 - uy
            elif straight_over:
                pos = self.panel.host.head_position()
                if pos:
                    pos = self.panel.host._to_ws(pos)
                    ppm = w / doc.width
                    cx, cy = pos[0] * ppm, (doc.height - pos[1]) * ppm
            p.drawLine(QPointF(cx, 0), QPointF(cx, h))
            p.drawLine(QPointF(0, cy), QPointF(w, cy))
        if not (self.design.isChecked() and straight_over):
            return
        ppm = w / doc.width
        path = QPainterPath()
        for s_ in doc.shapes:
            for pts, closed in s_.polylines(0.3):
                if len(pts) < 2:
                    continue
                path.moveTo(pts[0][0] * ppm, (doc.height - pts[0][1]) * ppm)
                for x, y in pts[1:]:
                    path.lineTo(x * ppm, (doc.height - y) * ppm)
                if closed:
                    path.closeSubpath()
        p.translate(c.adjust[0] * ppm, -c.adjust[1] * ppm)
        p.setPen(QPen(QColor(0, 200, 255), 1.5 / s))
        p.drawPath(path)

    # ------------------------------------------------------- snapshot, rec
    def snapshot(self):
        if self.cur_cam:
            self.panel.snapshot(self.cur_cam, notify=self.state.setText)

    def toggle_record(self):
        if self.recorder:
            self.recorder.stop()
            err = self.recorder.error
            self.state.setText(f"Aufnahme beendet: {self.recorder.path}" if not err else f"Aufnahme-Fehler: {err}")
            self.recorder = None
            self.b_rec.setText(t("camera.rec"))
            self.b_rec.setIcon(_rec_icon(False))
            return
        if not self.cur_cam:
            return
        name = time.strftime("axolbeam_%Y-%m-%d_%H-%M-%S.mp4")
        p, _ = QFileDialog.getSaveFileName(self, "Aufnahme", os.path.join(os.path.expanduser("~"), "Videos", name),
                                           "Video (*.mp4)")
        if not p:
            return
        os.makedirs(os.path.dirname(p), exist_ok=True)
        self.recorder = Recorder(self.cur_cam.source, p, self.lapse.value()).start()
        self.b_rec.setText("Stopp")
        self.b_rec.setIcon(_rec_icon(True))

    def done(self, r):
        if getattr(self, "_done", False):
            return super().done(r)
        self._done = True
        self.closed.emit()
        self.view.painter_hook = None      # break the Python <-> Qt reference cycle
        self.view.pip_clicked = None
        self.timer.stop()
        if self.recorder:
            self.recorder.stop()
            self.recorder = None
        for name in ("cur_feed", "pip_feed"):
            f = getattr(self, name)
            if f:
                f.release()
                setattr(self, name, None)
        super().done(r)


LIST_MAX_H = 112        # lens window: the list of captures, about five lines


class LensWizard(GlasBackground, QDialog):
    """Lens / fisheye correction from a printed chessboard (10 x 7 squares, 25 mm).
    Hold the board in many places and angles; AxolBeam finds the corners itself.
    The coverage map shows which parts of the picture are covered (9 fields)."""

    GRID = 3
    # guided plan: middle and corners flat, then tilted views (flat views alone cannot pin down the focal length),
    # then the edges. The first nine carry a good lens already: then it ends by itself (ENOUGH), the edges are
    # only asked for when the quality is not there yet
    TILTS = ["schräg: linke Kante 8–10 cm anheben (Buch oder Karton darunter)",
             "schräg: rechte Kante 8–10 cm anheben",
             "schräg: hintere Kante (oben im Bild) 8–10 cm anheben",
             "schräg: vordere Kante (unten im Bild) 8–10 cm anheben"]
    PLAN = ([(f, "flach") for f in ((1, 1), (0, 0), (2, 0), (2, 2), (0, 2))]
            + [((1, 1), what) for what in TILTS]
            + [(f, "flach") for f in ((1, 0), (2, 1), (1, 2), (0, 1))])
    ENOUGH = 9


    TILT_MIN = 10.0
    MOVE_FRAC = 0.3
    RETILT_DEG = 8.0
    TILT_SIDES = ["die linke", "die rechte", "die hintere", "die vordere"]
    ROWS = {0: "hinten", 1: "Mitte", 2: "vorne"}   # top of the picture = back of the machine
    COLS = {0: "links", 1: "Mitte", 2: "rechts"}

    def __init__(self, cam: CameraConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Linse kalibrieren: {cam.name}")
        _trace.event("Linse", f"Start, Kamera {cam.kind}")
        self.cam = cam
        self.panel = parent                     # the assistant may be shown inside another window
        self.sets: list[np.ndarray] = []
        self.size = None
        self.result: dict | None = None
        self.feed = feed(cam.source).start()
        self.last = -1
        self._frame = None
        self._corners = None
        self._found = None
        self._searching = False
        self._last_auto = 0.0
        self._corners_img = None        # the picture the corners were found in (N1)
        self._blocked = ""              # why a still board is not taken (shown in the bar, H2)
        self._still_since = None
        self._quick = None              # interim fit after each capture from 5 on (M4)
        self._rev = 0                   # counts every change of the captures: a fit of older ones never decides
        self._cut_plan = None           # the whole plan while an early end has shortened it
        self._to_the_end = False        # "more captures" after an early end: no second early end
        self._quick_n = 0
        self._job = None                # running background job: [kind, done, result, error]
        st = cam.settings

        outer = QVBoxLayout(self)


        self.step_lbl = QLabel("")
        self.step_lbl.setWordWrap(True)
        self.step_lbl.setStyleSheet("font-size: 17px; font-weight: bold; padding: 6px; "
                                    "background: #24323f; color: #ffffff; border-radius: 4px;")
        outer.addWidget(self.step_lbl)
        self.feedback = NoticeLabel(kind="attention", px=14, keep=True)       # comes and goes with the picture: the page must not jump
        outer.addWidget(self.feedback)

        self.tips = QLabel(t("lens.tips"))
        self.tips.setWordWrap(True)
        self.tips.setStyleSheet("font-size: 13px; padding: 4px 6px;")
        self.tips.setVisible(False)
        outer.addWidget(self.tips)
        self._rounds = 0                        # extra rounds of four captures: one at most
        v = wizard_body(outer)

        top = QHBoxLayout()
        b_print = QPushButton("Schachbrett drucken …")
        b_print.setToolTip(t("lens.print.tip"))
        self.print_action = b_print
        self.in_setup = False
        b_print.clicked.connect(self.print_board)


        self.model = QComboBox()
        self.model.addItem("Standard (normales Objektiv)", "standard")
        self.model.addItem("Fisheye (sehr weit)", "fisheye")
        if cam.kind == "head":
            self.model.setCurrentIndex(1)
        self.mirror = QCheckBox("Bild spiegeln")
        self.mirror.setChecked(bool(st.get("mirror")))
        self.rot = QComboBox(); self.rot.addItems(["0°", "90°", "180°", "270°"])
        self.rot.setCurrentIndex((int(st.get("rotate", 0)) // 90) % 4)
        self._orient = (self.mirror.isChecked(), self.rot.currentIndex())
        self.mirror.toggled.connect(self._orient_changed)
        self.rot.currentIndexChanged.connect(self._orient_changed)
        self.bright = QSlider(Qt.Horizontal); self.bright.setRange(-100, 100); self.bright.setValue(int(st.get("brightness", 0)))
        self.contrast = QSlider(Qt.Horizontal); self.contrast.setRange(-100, 100); self.contrast.setValue(int(st.get("contrast", 0)))
        self.bright.setMaximumWidth(90); self.contrast.setMaximumWidth(90)

        mid = QHBoxLayout()
        side = QVBoxLayout()
        from .chessboard_anim import ChessboardAnim
        self.anim = ChessboardAnim("head" if cam.kind == "head" else "overview", self)
        self.anim.set_plan(self._anim_poses())


        self.anim.setMinimumSize(300, 225)
        self.anim.setMaximumSize(440, 330)
        self.anim.resize(440, 330)  # preferred size before Qt fits it to the live image
        from PySide6.QtWidgets import QSizePolicy
        self.anim.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        side.addWidget(self.anim)
        from .head_lens_anim import CardAnim
        self.straight = CardAnim(mode="straight")
        self.straight.hide()
        side.addWidget(self.straight, 1)
        self.capture_only = [self.anim]


        if cam.kind == "overview":
            hint = NoticeLabel(t("lens.head.hint"), kind="attention")
            hint.setMaximumWidth(440)
            self.capture_only.append(hint)
            side.addWidget(hint)
        self.view = FrameView()
        self.view.painter_hook = self._paint
        self._flash = None                      # (time, corners, good): the taken board lights up for a moment
        self._flash_at = None
        self._more = False
        self.cover = QLabel()
        self.cover.setFixedSize(150, 100)
        self.cover.setVisible(False)   # a 3x3 grid over the whole picture misleads when the bed fills
                                       # only its middle; the board outlines in the picture show coverage
        self.list = QListWidget()
        self.list.setMaximumWidth(440)

        self.list.setMaximumHeight(LIST_MAX_H)
        self.list.setMinimumHeight(48)
        self.list.setStyleSheet("QListWidget { font-size: 12px; } QListWidget::item { padding: 0px 2px; }")
        list_title = QLabel("Aufnahmen")
        side.addWidget(list_title)
        self.list_title = list_title
        side.addWidget(self.list)
        side.addStretch(1)
        mid.addLayout(side, 2)
        mid.addWidget(self.view, 3)
        v.addLayout(mid, 1)
        from .usb_controls import PictureControls
        self.picture_controls = PictureControls(v, self.view, self.cam, self.panel)
        row = QHBoxLayout()
        self.b_take = QPushButton("Aufnehmen")
        self.b_take.setStyleSheet("font-size: 15px; font-weight: bold; padding: 6px 18px;")
        self.b_take.clicked.connect(self.take)
        self.auto = QCheckBox("Automatisch aufnehmen")
        self.auto.setChecked(True)
        self.auto.setToolTip("Nimmt selbst ein Bild, wenn das Brett ruhig an einer neuen Stelle oder neu gekippt liegt")
        self.auto.toggled.connect(lambda *_: self._update_step())
        self.auto.toggled.connect(lambda on: self.b_take.setVisible(not on))
        self.b_take.setVisible(False)           # automatic by default: one button less
        self.b_more = QPushButton(t("lens.more.button"))
        self.b_more.setToolTip(t("lens.more.tip"))
        self.b_more.clicked.connect(self.more_captures)
        self.b_more.setVisible(False)
        b_del = QPushButton("Letztes verwerfen")
        b_del.setToolTip("Letztes Bild verwerfen")
        b_del.clicked.connect(self.drop_last)


        self.b_calc = QPushButton("Berechnen")
        self.b_calc.clicked.connect(self.compute)
        self.b_calc.setVisible(False)
        self.b_show = QCheckBox("Vorschau entzerrt")
        self.state = QLabel("")
        self.state.setWordWrap(True)            # a long result line pushed the window wider than the screen
        self.state.setMinimumWidth(0)
        self.state.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        for w in (self.b_take, self.auto, b_del):
            row.addWidget(w)
        row.addStretch(1)
        self.capture_only.extend([self.auto, b_del])
        row.addWidget(b_print)
        v.addLayout(row)
        v.addWidget(self.state)
        self.state.setVisible(False)            # the numbers live in the tooltip of the verdict
        nav = QHBoxLayout()
        b_cancel = QPushButton("Abbrechen")
        b_cancel.clicked.connect(self.reject)
        self.b_done = QPushButton("Fertig")
        self.b_done.setDefault(True)
        self.b_done.setObjectName("primary")
        self.b_done.setStyleSheet("min-height: 18px;")
        self.b_done.clicked.connect(self.accept_if_ready)
        self.cancel_button = b_cancel
        self.details = QPushButton("ⓘ")
        self.details.setCheckable(True)
        self.details.setFixedWidth(40)
        self.details.toggled.connect(self.state.setVisible)
        nav.addWidget(b_cancel)
        nav.addWidget(self.details)
        nav.addStretch(1)
        nav.addWidget(self.b_more)
        nav.addWidget(self.b_done)
        self._review(False)
        outer.addLayout(nav)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(150)
        fit_resize(self, 1150, 820)
        self._draw_cover()
        self._update_step()
        QTimer.singleShot(800, lambda: self._say_step("Linsenkalibrierung. Ich sage dir jede Position an "
                                                      "und nehme selbst auf, wenn das Brett still liegt. "))

    # ------------------------------------------------------------ guidance
    def embedded(self):
        self.in_setup = True
        self.cancel_button.setText(t("wizard.back"))
        self.print_action.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "list_title"):
            self._fit_list()

    def _fit_list(self):
        # The step counter stays visible even when the history no longer fits.
        for w in (self.list_title, self.list):
            w.setVisible(self.straight.isHidden() and self.height() >= 595)

    def _review(self, on):
        for widget in self.capture_only:
            widget.setVisible(not on)
        self.b_take.setVisible(not on and not self.auto.isChecked())
        self.print_action.setVisible(not on and not self.in_setup)
        self.straight.setVisible(on)
        self._fit_list()
        self.details.setVisible(on)
        self.details.setChecked(False)
        self.b_done.setEnabled(on or len(self.sets) >= 5)
        self.b_done.setText(t("guide.check" if on else "guide.compute"))
        if on:
            self.b_done.setToolTip("")
        else:
            self.b_more.hide()

    def _target(self):
        k = len(self.sets)
        return self.PLAN[k] if k < len(self.PLAN) else None

    def _where(self, field) -> str:
        i, j = field
        if (i, j) == (1, 1):
            return "Mitte"
        if j == 1:
            return f"Rand {self.COLS[i]}"
        if i == 1:
            return f"Rand {self.ROWS[j]}"
        return f"Ecke {self.ROWS[j]} {self.COLS[i]}"

    POSE_KEYS = {(1, 1): "center", (0, 0): "tl", (1, 0): "top", (2, 0): "tr", (2, 1): "right", (2, 2): "br",
                 (1, 2): "bottom", (0, 2): "bl", (0, 1): "left"}
    TILT_KEYS = ["tilt_left", "tilt_right", "tilt_back", "tilt_front"]
    TILT_DIR = [(-1, 0), (1, 0), (0, -1), (0, 1)]

    def _pose_text(self, k: int) -> str:
        edge = self._edge(k)
        if edge is None:
            return t("lens.pose." + self.POSE_KEYS[self.PLAN[k][0]])
        where = t("lens.place." + self.POSE_KEYS[self.PLAN[k][0]])
        return t("lens.pose." + self.TILT_KEYS[edge], where=where)

    def _edge(self, k: int) -> int | None:
        """Which edge is lifted at step k (index of TILTS), None: the board lies flat."""
        what = self.PLAN[k][1]
        return self.TILTS.index(what) if what in self.TILTS else None

    def _board_frac(self) -> float:
        ""
        if self.cam.kind != "overview":
            return 0.62
        try:
            doc = getattr(getattr(self.panel, "host", None), "doc", None)
            bw, bh = float(doc.width), float(doc.height)
            if bw > 50 and bh > 50:
                return max(0.2, min(0.92, max(275.0 / bw, 200.0 / bh)))
        except Exception:  # noqa: BLE001
            pass
        return 0.46

    def _anim_poses(self) -> list:
        out = []
        size = self._board_frac()
        for k, (field, _what) in enumerate(self.PLAN):
            edge = self._edge(k)
            if edge is None:
                out.append((self._pose_text(k), field[0] / 2, field[1] / 2, size, 0, 0))
            else:
                dx, dy = self.TILT_DIR[edge]
                out.append((self._pose_text(k), field[0] / 2, field[1] / 2, min(0.92, size * 1.1), dx, dy))
        return out

    def _say_step(self, prefix: str = ""):
        if not self.cam.settings.get("speak", False):   # no speakers at most lasers: off unless asked
            return
        from .speech import speak
        n, total = len(self.sets), len(self.PLAN)
        if n >= total:
            speak(prefix + t("lens.check"))
        elif self._edge(n) is None:
            speak(f"{prefix}Aufnahme {n + 1} von {total}. Brett flach an eine neue Stelle schieben.")
        else:
            side = ["die linke", "die rechte", "die hintere", "die vordere"][self._edge(n)]
            speak(f"{prefix}Aufnahme {n + 1} von {total}. Jetzt schräg: {side} Kante 8 bis 10 Zentimeter anheben.")

    def _step_text(self) -> str:
        n, total = len(self.sets), len(self.PLAN)
        then = ("Kurz still liegen lassen, dann zählt es hoch." if self.auto.isChecked()
                else "Dann „Aufnehmen“ drücken.")
        if n >= total:
            return f"Alle {total} Aufnahmen da – AxolBeam rechnet jetzt selbst, bitte kurz warten …"
        more = (t("lens.more") + "\n") if getattr(self, "_more", False) else ""
        return more + t("lens.step", n=n + 1, total=total, what=self._pose_text(n)) + ("" if self.auto.isChecked() else f" {then}")

    def _update_step(self):
        n = len(self.sets)
        self._blocked = ""
        if self.result is None:
            self._review(False)
        if hasattr(self, "anim"):
            self.anim.set_step(n, t("lens.pose.done"))
        if self._job is None or self._job[0] != "lens":
            self.step_lbl.setText(self._step_text())
        self.b_calc.setEnabled(n >= 5)
        if hasattr(self, "b_done"):
            self.b_done.setEnabled(n >= 5 or self.result is not None)
            self.b_done.setToolTip("" if n >= 5 else "Mindestens 5 Aufnahmen nötig (besser alle).")

    def _show_block(self, why: str):
        """A still board that is not taken: say why in the big bar (no speakers at the laser)."""
        if why == self._blocked:
            return
        self._blocked = why
        _trace.event("Linse", f"nicht genommen: {why}")
        self.step_lbl.setText(f"{self._step_text()}\n⚠ {why}")

    def _clear_block(self):
        if self._blocked:
            self._update_step()

    def _quality(self, corners, size) -> tuple[bool, str]:
        """How good one picture is for the plan: board found, in the target field, big enough."""
        w, h = size
        t = self._target()
        got = self._field(corners, w, h)
        span = (corners.max(0) - corners.min(0))
        x0, y0, x1, y1 = self._region(w, h)
        small = span[0] < (x1 - x0) * 0.18 and span[1] < (y1 - y0) * 0.18
        msg = []
        ok = True
        if t is not None and got != t[0]:
            pass
        if small:
            msg.append("Brett wirkt sehr klein (weiter weg als das Bett?)")
        return ok, ", ".join(msg)

    def image_settings(self) -> dict:
        return {"mirror": self.mirror.isChecked(), "rotate": self.rot.currentIndex() * 90,
                "brightness": self.bright.value(), "contrast": self.contrast.value()}

    def _prep(self, img):
        from .camera_panel import apply_image_settings
        return apply_image_settings(img, self.image_settings())

    def tick(self):
        self._poll_job()
        if self._job is not None and self._job[0] == "still":
            return
        if self.feed is None:
            return
        n, img = self.feed.count, self.feed.frame
        if img is None or n == self.last:
            return
        self.last = n
        img = self._prep(img)
        self._frame = img
        small, k = img, 1.0
        if img.shape[1] > 1280:   # detection on a reduced copy keeps the preview fluid
            import cv2
            k = img.shape[1] / 1280
            small = cv2.resize(img, (1280, int(round(img.shape[0] / k))))
        # the board search runs beside the window (it can take a while on an empty bed); the
        # picture keeps updating and the newest finished result is used
        prev = self._corners
        self._start_search(small, k, img)
        found = self._found
        self._corners, self._corners_img = found if found is not None else (None, None)
        show = img
        if self.b_show.isChecked() and self.result is not None:
            try:
                show = L.undistort_image(self.result, img)
            except Exception:
                pass
        self.view.set_frame(array_to_qimage(show))
        self.b_take.setEnabled(self._corners is not None)
        if self.result is not None and self.b_show.isChecked():
            return
        if (self._corners is None) != getattr(self, "_lost", None):
            self._lost = self._corners is None
            _trace.event("Linse", "Brett nicht erkannt" if self._lost else "Brett erkannt")
        if self._corners is None:
            if not self.feedback.property("sticky") and self._target() is not None:   # all done: nothing to find
                if not hasattr(self, "_missing_since"):
                    self._missing_since = time.monotonic()
                self.feedback.setText(t("lens.not_found") if time.monotonic()-self._missing_since >= 2
                                      else t("guide.lay"))
        elif not self.feedback.property("sticky"):
            if hasattr(self, "_missing_since"):
                del self._missing_since
            self.feedback.setText("" if self.auto.isChecked() else
                                  "<span style='color:#30b050'>Brett erkannt – „Aufnehmen“ drücken.</span>")
        if self.auto.isChecked() and self._target() is not None and (self._job is None or self._job[0] != "lens"):
            still = (self._corners is not None and prev is not None and prev.shape == self._corners.shape
                     and np.abs(prev - self._corners).max() < 3.0 * k)
            if not still:
                self._still_since = None
                if self._corners is None or prev is None or np.abs(prev - self._corners).max() > 15.0 * k:
                    self._clear_block()                 # the board is moving again: back to the plan
            elif self._still_since is None:
                self._still_since = time.time()
            elif time.time() - self._still_since > 1.5:
                ok, why = self._judge_pose(self._corners, img.shape[1], img.shape[0])
                if not ok:
                    # the board still lies where it was just taken: that is no mistake, say nothing for a while
                    if time.time() - (self._flash_at or 0.0) > 6.0:
                        self._show_block(why)
                elif time.time() - self._last_auto > 3.0:
                    self._still_since = None
                    self._last_auto = time.time()
                    self.take()

    def _lens_guess(self, w, h):
        """Camera matrix and distortion for judging tilts: the interim fit, else the stored lens,
        else a rough guess."""
        if self._quick is not None and tuple(self.size or ()) == (w, h):
            return np.array(self._quick["K"], float), np.array(self._quick["D"], float)
        try:
            if self.cam.lens and OR_same(self.cam.lens.get("orient"), self.image_settings()):
                Ls = L.scaled(self.cam.lens, w, h)
                return np.array(Ls["K"], float), np.array(Ls["D"], float)
        except Exception:  # noqa: BLE001
            pass
        f = 0.7 * w
        return np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], float), None

    def _tilt_known(self, w, h) -> bool:
        """True when the tilt rests on a fitted lens, not on a guessed focal length."""
        if self._quick is not None and tuple(self.size or (w, h)) == (w, h):
            return True
        return self._lens_guess(w, h)[1] is not None

    def _features(self, corners, w, h) -> dict:
        K, D = self._lens_guess(w, h)
        return L.pose_features(corners, K, D)

    def _tilted_step(self) -> bool:
        t = self._target()
        return bool(t and t[1].startswith("schräg"))

    def _judge_pose(self, corners, w, h) -> tuple[bool, str]:
        """(take it?, why not). A new pose is one that is clearly different from every picture so
        far: moved by 30 % of the board's own size (not of the picture - the bed may fill only a
        third of it), or tilted differently by 8°. In the tilted steps the board must be tilted by
        at least TILT_MIN. The plan's field is only a suggestion - any new pose helps."""
        if self.size and (w, h) != tuple(self.size):
            corners = np.asarray(corners) * (np.asarray(self.size) / (w, h))
            w, h = self.size
        f = self._features(corners, w, h)
        tilted = self._tilted_step()
        if tilted and f["tilt"] < self.TILT_MIN:
            return False, (f"Noch schräger: das Brett ist erst etwa {f['tilt']:.0f}° gekippt, nötig sind mindestens "
                           f"{self.TILT_MIN:.0f}°. Die Kante höher anheben – oder „Aufnehmen“ drücken.")
        for k, old in enumerate(self.sets):
            o = self._features(old, w, h)
            moved = np.hypot(*(f["c"] - o["c"])) > self.MOVE_FRAC * min(f["size"], o["size"])
            retilt = np.hypot(*(f["tvec"] - o["tvec"])) > self.RETILT_DEG
            if not (moved or retilt):
                return False, (f"Diese Lage gibt es schon (wie Aufnahme {k + 1}). Brett mindestens 6 cm weiter "
                               "schieben" + (" oder anders kippen" if tilted else "") + " – oder „Aufnehmen“ drücken.")
        return True, ""

    def _new_pose(self, corners, w, h) -> bool:
        return self._judge_pose(corners, w, h)[0]

    @staticmethod
    def _outline(corners):
        import cv2
        h = cv2.convexHull(np.asarray(corners, np.float32).reshape(-1, 1, 2))
        return h.reshape(-1, 2)

    def _start_search(self, small, k, full=None):
        """Board search beside the window. The result keeps the picture it was found in, so
        "Aufnehmen" refines the corners on exactly that picture (N1)."""
        import threading
        if getattr(self, "_searching", False):
            return
        self._searching = True

        def run():
            try:
                c = L.find_corners(small, fast=True)
                self._found = None if c is None else (c * k, full if full is not None else small)
            except Exception:  # noqa: BLE001
                self._found = None
            finally:
                self._searching = False
        threading.Thread(target=run, daemon=True).start()

    def _run_job(self, kind: str, fn, wait: bool = False):
        """Lens fits run beside the window (a full fit with cross validation takes seconds);
        tick() picks up the result."""
        import threading
        job = [kind, False, None, None, self._rev]

        def run():
            try:
                job[2] = fn()
            except Exception as e:  # noqa: BLE001
                job[3] = e
            finally:
                job[1] = True
        if wait:
            run()
            self._finish_job(job)
            return
        self._job = job
        threading.Thread(target=run, daemon=True).start()

    def _poll_job(self):
        job = self._job
        if job is not None and job[1]:
            self._job = None
            self._finish_job(job)

    def _finish_job(self, job):
        kind, _done, res, err, rev = job
        if rev != self._rev:
            # a capture was dropped or added meanwhile: this result counts captures that are no longer the ones here
            self._update_step()
            if len(self.sets) >= len(self.PLAN):
                self.compute()
            else:
                self._start_quick()
        elif kind == "still":
            self._last_auto = time.time()
            self._still_since = None
            self._corners = self._corners_img = None
            if err or res is None:
                self.feedback.setText(t("still.failed"))
            elif res[2] == self.image_settings() and self.feed is not None:
                corners, size = res[:2]
                if self.size and self.size != size:
                    if self.size[0] * size[1] != self.size[1] * size[0]:
                        self.feedback.setText(t("still.aspect"))
                        return
                    corners = np.asarray(corners) * (np.asarray(self.size) / size)
                    size = self.size
                self._add(corners, size, f"Live {len(self.sets) + 1}")
        elif kind == "lens":
            self._computed(res, err)
        elif kind == "quick" and err is None and res is not None:
            self._quick = res
            if res.get("_lens") is not None:
                self._finish_early(res["_lens"])
            else:
                self._show_quick()

    def _region(self, w, h):
        """The laser bed in the picture (pixels). Fields are laid out on the bed, not on the whole
        picture: an overview camera usually sees much more than the bed. From the alignment when
        there is one, else the whole picture."""
        r = self.cam.settings.get("bed_region") if isinstance(self.cam.settings, dict) else None
        if r and len(r) == 4:
            return r[0] * w, r[1] * h, r[2] * w, r[3] * h
        out = self._bed_outline(w, h)
        if out is not None:
            return (float(out[:, 0].min()), float(out[:, 1].min()), float(out[:, 0].max()), float(out[:, 1].max()))
        return 0.0, 0.0, float(w), float(h)

    def _bed_outline(self, w, h):
        """Corners of the bed in this picture (from the camera's alignment), or None."""
        key = (w, h, self.mirror.isChecked(), self.rot.currentIndex())
        if getattr(self, "_outline_key", None) == key:
            return self._outline_px
        self._outline_key, self._outline_px = key, None
        try:
            if self.cam.kind != "overview" or not self.cam.alignments:
                return None
            if not OR_same(self.cam.orient(), self.image_settings()):
                return None
            doc = getattr(getattr(self.panel, "host", None), "doc", None)
            if doc is None:
                return None
            cal = self.cam.overview(0.0)
            if cal is None:
                return None
            bw, bh = float(doc.width), float(doc.height)
            ring = np.array([[0, 0], [bw, 0], [bw, bh], [0, bh]], float)
            px = cal.for_image(w, h).bed_to_raw(ring, 0.0)
            if np.isfinite(px).all():
                self._outline_px = px
        except Exception:  # noqa: BLE001
            self._outline_px = None
        return self._outline_px

    def coverage(self) -> float | None:
        """Part of the bed (0..1) covered by the boards so far, or None if the bed is unknown."""
        if not self.size or not self.sets:
            return None
        import cv2
        w, h = self.size
        out = self._bed_outline(w, h)
        if out is None:
            return None
        s = 8.0
        mw, mh = int(w / s) + 1, int(h / s) + 1
        bed = np.zeros((mh, mw), np.uint8)
        cv2.fillPoly(bed, [np.round(out / s).astype(np.int32)], 1)
        cov = np.zeros_like(bed)
        for c in self.sets:
            cv2.fillPoly(cov, [np.round(self._outline(c) / s).astype(np.int32)], 1)
        area = int(bed.sum())
        return float((cov & bed).sum()) / area if area else None

    def _field(self, corners, w, h):
        cx, cy = corners.mean(0)
        x0, y0, x1, y1 = self._region(w, h)
        i = int((cx - x0) / max(1e-9, x1 - x0) * self.GRID)
        j = int((cy - y0) / max(1e-9, y1 - y0) * self.GRID)
        return min(self.GRID - 1, max(0, i)), min(self.GRID - 1, max(0, j))

    def _covered(self):
        if not self.size:
            return set()
        w, h = self.size
        return {self._field(c, w, h) for c in self.sets}

    def _new_field(self, corners):
        h, w = self._frame.shape[:2]
        return self._field(corners, w, h) not in self._covered() or len(self.sets) < 5

    def _draw_cover(self):
        from PySide6.QtGui import QPixmap
        pm = QPixmap(self.cover.size())
        pm.fill(QColor(40, 40, 40))
        p = QPainter(pm)
        cov = self._covered()
        cw, ch = pm.width() / self.GRID, pm.height() / self.GRID
        for i in range(self.GRID):
            for j in range(self.GRID):
                p.fillRect(QRectF(i * cw + 1, j * ch + 1, cw - 2, ch - 2),
                           QColor(40, 160, 60) if (i, j) in cov else QColor(80, 80, 80))
        p.end()
        self.cover.setPixmap(pm)

    def _paint(self, p: QPainter, w, h, s):
        if self.result is not None and self.b_show.isChecked():
            # the result: only the straightened picture and a few straight lines to hold the bed edges against
            # (page list: the result picture was overloaded; the old outlines belong to the bent picture anyway)
            p.setPen(QPen(QColor(79, 209, 255, 150), max(1.0, 1.5 / s), Qt.DashLine))
            for k in (1, 2, 3):
                p.drawLine(QPointF(w * k / 4, 0), QPointF(w * k / 4, h))
                p.drawLine(QPointF(0, h * k / 4), QPointF(w, h * k / 4))
            return
        # where the board already lay: filled grey outlines, so a new spot is easy to see
        from PySide6.QtGui import QPolygonF
        ratio = np.array([w, h]) / (self.size or (w, h))
        for k, old in enumerate(self.sets):
            old = old * ratio
            hull = self._outline(old)
            p.setPen(QPen(QColor(255, 255, 255, 160), 2 / s))
            p.setBrush(QColor(120, 120, 255, 70))
            p.drawPolygon(QPolygonF([QPointF(*q) for q in hull]))
            cx, cy = old.mean(0)
            p.setPen(QColor(255, 255, 255))
            f = p.font(); f.setPointSizeF(max(6.0, 22 / s)); p.setFont(f)
            if k >= len(self.PLAN) or self._edge(k) is None or k == len(self.sets) - 1:      # the tilted ones all lie in the middle: only the newest number
                p.drawText(QPointF(cx, cy), str(k + 1))
        p.setBrush(Qt.NoBrush)
        fl = self._flash
        if fl is not None:                      # just taken: the board lights up with a tick, then fades
            age = time.time() - fl[0]
            if age > 1.4:
                self._flash = None
            else:
                a = max(0.0, 1.0 - age / 1.4)
                col = (40, 220, 60) if fl[2] else (230, 150, 30)
                flashed = fl[1] * ratio
                hull = self._outline(flashed)
                p.setPen(QPen(QColor(*col, int(255 * a)), 6 / s))
                p.setBrush(QColor(*col, int(150 * a)))
                p.drawPolygon(QPolygonF([QPointF(*q) for q in hull]))
                cx, cy = flashed.mean(0)
                r = 0.22 * float(np.ptp(flashed, axis=0).max())
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(255, 255, 255, int(255 * a)), max(8 / s, r / 5), Qt.SolidLine, Qt.RoundCap,
                              Qt.RoundJoin))
                if fl[2]:
                    p.drawPolyline(QPolygonF([QPointF(cx - r, cy), QPointF(cx - r * .3, cy + r * .7),
                                              QPointF(cx + r, cy - r * .7)]))
                else:
                    p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r * .3))
                    p.drawPoint(QPointF(cx, cy + r * .8))
                p.setBrush(Qt.NoBrush)
        if self._corners is None:
            return
        p.setPen(QPen(QColor(40, 220, 60), 3 / s))
        pts = self._corners
        for a, b in zip(pts[:-1], pts[1:]):
            p.drawLine(QPointF(*a), QPointF(*b))

    def _orient_changed(self, *_):
        """Rotate/Mirror changed while pictures exist: old and new turn must not be mixed (N-17)."""
        now = (self.mirror.isChecked(), self.rot.currentIndex())
        if now == self._orient:
            return
        self._orient = now
        if self.sets:
            n = len(self.sets)
            self.sets.clear()
            self._rev += 1
            self.list.clear()
            self.size = None
            self.result = None
            self._quick = None
            self._cut_plan, self._to_the_end = None, False      # from the beginning: the whole plan, no extra round
            self.PLAN = list(type(self).PLAN)
            self._rounds, self._more = 0, False
            self.b_more.setVisible(False)
            self.tips.setVisible(False)
            self.anim.set_plan(self._anim_poses())
            self._draw_cover()
            self._update_step()
            self.feedback.setText(f"<span style='color:#d08020'>Drehung/Spiegelung geändert: die {n} bisherigen "
                                  "Aufnahmen passen nicht mehr und wurden verworfen. Bitte neu aufnehmen.</span>")
            self.state.setText("0 Aufnahmen")

    def _add(self, corners, size, label, quiet: bool = False) -> bool:
        if self.size and tuple(size) != tuple(self.size):
            if not quiet:
                QMessageBox.warning(self, "Linse", "Alle Bilder brauchen dieselbe Auflösung.")
            return False
        ok, why = self._quality(np.asarray(corners, float), size)
        tilted = self._tilted_step()
        w, h = size
        f = self._features(np.asarray(corners, float), w, h)
        if tilted and f["tilt"] < self.TILT_MIN:
            ok, why = False, (f"nur etwa {f['tilt']:.0f}° schräg (mindestens {self.TILT_MIN:.0f}° nötig, Kante höher "
                              "anheben)" + (f", {why}" if why else ""))
        self.size = tuple(size)
        self.sets.append(np.asarray(corners, float))
        self._rev += 1
        self._flash = (time.time(), np.asarray(corners, float), bool(ok))
        self._flash_at = time.time()
        _trace.event("Linse", f"Aufnahme {len(self.sets)} von {len(self.PLAN)} ({label}), " + ("gut" if ok else f"Warnung: {why}")
                     + f", Neigung {f['tilt']:.0f}°")
        # the tilt is only meaningful with a fitted lens (interim fit from 5 pictures, or the stored
        # one); before that a flat board near the edge would show 20° and more (N-N8)
        known = self._tilt_known(w, h)
        if not known:
            tilt_txt = ""
        elif tilted or f["tilt"] >= 5:
            tilt_txt = f"{f['tilt']:.0f}°"
        else:
            tilt_txt = "flach"
        self.list.addItem(("✓ " if ok else "⚠ ") + label + (f" · {tilt_txt}" if tilt_txt else ""))
        self.result = None
        self.state.setText(f"{len(self.sets)} von {len(self.PLAN)} Aufnahmen")
        cov = self.coverage()
        parts = [f"Neigung {tilt_txt}"] if tilt_txt else []
        if cov is not None:
            parts.append(f"Bett zu {100 * cov:.0f} % abgedeckt")
        info = ", ".join(parts)
        if ok:
            self.feedback.setText(f"<span style='color:#30b050'>Aufnahme {len(self.sets)} ist gut"
                                  + (f" ({info})" if info else "") + ".</span>")
        else:
            self.feedback.setText(f"<span style='color:#d08020'>Aufnahme {len(self.sets)} genommen, aber {why}. "
                                  "Behalten geht, oder „Letztes verwerfen“ und neu legen.</span>")
        self._start_quick()
        self._stick(2.5)
        self._draw_cover()
        self._update_step()
        QApplication.beep()
        if len(self.sets) >= len(self.PLAN):
            self.step_lbl.setText("Alle Aufnahmen da – AxolBeam rechnet jetzt, bitte kurz warten …")
            QTimer.singleShot(100, self.compute)
        return True

    def _start_quick(self) -> None:
        """The interim fit of the captures that are here now; from ENOUGH on also: is that enough already?"""
        n = len(self.sets)
        if not 5 <= n < len(self.PLAN) or self._job is not None:
            return
        sets, sz = [s.copy() for s in self.sets], tuple(self.size)
        tilted = [k for k in range(n) if self._edge(k) is not None]
        early = self._rounds == 0 and n >= self.ENOUGH and not self._to_the_end and self._spread_out()
        model = self.model.currentData()
        self._run_job("quick", lambda: {**L.quick_check(sets, sz),
                                        "_lens": self._good_already(sets, sz, model, tilted) if early else None})

    def _spread_out(self) -> bool:
        """Do the captures reach towards all four corners? The error of the fit does not tell: it knows only the
        places where a board lay. Measured on the bed, for the head camera on the whole picture. An overview camera
        whose bed is not known yet sees much more than the bed: there the boards must lie around their middle."""
        w, h = self.size
        x0, y0, x1, y1 = self._region(w, h)
        known = self.cam.kind != "overview" or (x0, y0, x1, y1) != (0.0, 0.0, float(w), float(h))
        if known:
            pts = (np.concatenate(self.sets) - [(x0 + x1) / 2, (y0 + y1) / 2]) / [(x1 - x0) / 2, (y1 - y0) / 2]
            need = 0.5
        else:
            mid = np.array([c.mean(0) for c in self.sets])
            size = float(np.median([np.ptp(c, 0).max() for c in self.sets]))
            pts, need = (mid - (mid.min(0) + mid.max(0)) / 2) / max(size, 1e-9), 0.25
        return all(bool(((pts[:, 0] * sx >= need) & (pts[:, 1] * sy >= need)).any())
                   for sx in (-1, 1) for sy in (-1, 1))

    @staticmethod
    def _all_around(tvecs) -> bool:
        """Tilted to every side: no gap of 135 degrees or more between the directions (the same edge again and
        again tells nothing new, whatever the plan had asked for)."""
        a = np.sort([np.degrees(np.arctan2(v[1], v[0])) for v in tvecs])
        return bool(np.diff(np.append(a, a[0] + 360.0)).max() < 135.0)

    @classmethod
    def _good_already(cls, sets, size, model, tilted) -> dict | None:
        """The full lens fit, when its quality is good without a "but" and all four tilted views really are tilted,
        to every side (measured with this lens: for a fisheye the fit itself does not say how sure the focal length
        is)."""
        try:
            lens = L.calibrate(sets, size, model)
            if L.lens_grade(lens)[0] != "good" or len(tilted) < 4:
                return None
            K = np.array(lens["K"], float)
            seen = [L.pose_features(L.undistort_points(lens, sets[k]), K) for k in tilted]
            if any(f["tilt"] < cls.TILT_MIN for f in seen) or not cls._all_around([f["tvec"] for f in seen]):
                return None
            return lens
        except Exception:  # noqa: BLE001 - not yet: the plan goes on
            return None

    def _finish_early(self, lens: dict) -> None:
        n = len(self.sets)
        _trace.event("Linse", f"Berechnung ausreichend nach {n} von {len(self.PLAN)} Aufnahmen, Sichtprüfung offen")
        self._cut_plan = list(self.PLAN)
        self.PLAN = list(self.PLAN[:n])         # nothing more is asked for or taken, until _whole_plan()
        self.anim.set_plan(self._anim_poses())
        self._update_step()
        self._computed(lens, None)
        color = NOTICE_COLORS.get(self.feedback.shown_kind)             # the sentence before this one keeps its look
        text = t("lens.enough", n=n) + " " + self.feedback.text()
        self.feedback.setText(f"<span style='color:{color}'>{text}</span>" if color else text)

    def _whole_plan(self) -> bool:
        """Undo the early end: the plan is asked for to its end again. False = it was not shortened."""
        if self._cut_plan is None:
            return False
        self.PLAN, self._cut_plan = self._cut_plan, None
        self.anim.set_plan(self._anim_poses())
        return True

    def take(self):
        if self._frame is None or self._corners is None:
            return
        from ..camera.still import available
        if available(self.cam.source):
            if self._job is not None:
                return
            from .camera_panel import apply_image_settings, frame_from_feed
            source, settings = self.cam.source, self.image_settings()
            self.feedback.setText(t("still.hold"))
            self.b_take.setEnabled(False)

            def capture():
                photo = apply_image_settings(frame_from_feed(source), settings)
                found = L.find_corners(photo)
                if found is not None:
                    return self._refine(photo, found), (photo.shape[1], photo.shape[0]), settings
            self._run_job("still", capture)
            return
        img = self._corners_img if self._corners_img is not None else self._frame
        c = self._refine(img, self._corners)            # sub-pixel on the picture of these corners (N1)
        self._add(c, (img.shape[1], img.shape[0]), f"Live {len(self.sets) + 1}")

    def _show_quick(self):
        """Interim result after a capture (M4): rest per picture and how sure the focal length is."""
        q = self._quick
        if not q:
            return
        pv = np.asarray(q["per_view"], float)
        med = float(np.median(pv)) if pv.size else 0.0
        bad = [i for i, e in enumerate(pv) if e > max(1.0, 2.5 * med)]
        for i in range(min(self.list.count(), pv.size)):
            it = self.list.item(i)
            base = it.text().lstrip("✓⚠ ").split("  (")[0]
            it.setText(("⚠ " if i in bad else "✓ ") + f"{base}  ({pv[i]:.2f} px)")
            if i in bad:
                it.setToolTip("Passt schlecht zu den anderen Aufnahmen – unscharf, verwackelt oder Brett gewölbt?")
        txt = f"Zwischenstand: Restfehler {q['rms_px']:.2f} Pixel, Brennweite ±{100 * q['f_rel']:.0f} %"
        if q["f_rel"] > 0.03 and len(self.sets) >= 9:
            txt += " – noch schräge Aufnahmen nötig"
        self.state.setText(f"{len(self.sets)} von {len(self.PLAN)} Aufnahmen. {txt}")
        if bad and bad[-1] == len(self.sets) - 1:
            self.feedback.setText(f"<span style='color:#d08020'>Aufnahme {len(self.sets)} passt schlecht zu den "
                                  f"anderen ({pv[-1]:.2f} Pixel) – unscharf oder verwackelt? „Letztes verwerfen“ "
                                  "und neu aufnehmen.</span>")

    @staticmethod
    def _refine(img, corners):
        try:
            import cv2
            gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
            c = np.asarray(corners, np.float32).reshape(-1, 1, 2).copy()
            c = cv2.cornerSubPix(gray, c, (11, 11), (-1, -1),
                                 (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01))
            return c.reshape(-1, 2).astype(np.float64)
        except Exception:  # noqa: BLE001
            return np.asarray(corners, float)

    def load_files(self):
        ps, _ = QFileDialog.getOpenFileNames(self, "Bilder", "", "Bilder (*.png *.jpg *.jpeg *.bmp)")
        from ..camera.capture import qimage_to_array
        miss = wrong = 0
        for p in ps:
            img = self._prep(qimage_to_array(QImage(p)))
            c = L.find_corners(img)
            if c is None:
                miss += 1
                continue
            if not self._add(c, (img.shape[1], img.shape[0]), os.path.basename(p), quiet=True):
                wrong += 1
        notes = []
        if miss:
            notes.append(f"{miss} Bild(er) ohne erkanntes Muster übersprungen")
        if wrong:
            notes.append(f"{wrong} Bild(er) mit anderer Auflösung übersprungen")
        if notes:
            self.state.setText(", ".join(notes))

    def drop_last(self):
        if self.sets:
            self.sets.pop()
            self._rev += 1
            self._quick = None                  # it had this capture in it
            self._whole_plan()
            self.b_more.setVisible(False)
            self.list.takeItem(self.list.count() - 1)
            if not self.sets:
                self.size = None
            self.result = None
            self.state.setText(f"{len(self.sets)} von {len(self.PLAN)} Aufnahmen")
            self.feedback.setText("Letzte Aufnahme verworfen.")
            self._draw_cover()
            self._update_step()
            self._start_quick()

    def print_board(self):
        """The chessboard at its true size (25 mm squares) on A4 across; without a printer as a picture file."""
        from PySide6.QtCore import QMarginsF
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
        if not QPrinterInfo.availablePrinterNames():
            self.save_board()
            return
        pr = QPrinter(QPrinter.HighResolution)
        pr.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Landscape, QMarginsF(0, 0, 0, 0)))
        pr.setFullPage(True)
        if QPrintDialog(pr, self).exec() != QDialog.Accepted:
            return
        self.draw_board(pr)
        self.state.setText("Miss ein Kästchen nach: Es muss 25 mm breit sein.")

    @staticmethod
    def draw_board(pr) -> QRectF:
        """Paint the board centred on the page of pr, in true size. Returns its place in mm."""
        from PySide6.QtGui import QPageLayout
        img = L.chessboard_image(dpi=300)
        q = QImage(img.data, img.shape[1], img.shape[0], img.shape[1], QImage.Format_Grayscale8)
        w, h = img.shape[1] / 300 * 25.4, img.shape[0] / 300 * 25.4
        page = pr.pageLayout().fullRect(QPageLayout.Millimeter)
        r = QRectF((page.width() - w) / 2, (page.height() - h) / 2, w, h)
        k = pr.resolution() / 25.4
        p = QPainter(pr)
        p.drawImage(QRectF(r.x() * k, r.y() * k, w * k, h * k), q)
        p.end()
        return r

    def save_board(self):
        p, _ = QFileDialog.getSaveFileName(self, "Schachbrett", "schachbrett_25mm.png", "PNG (*.png)")
        if p:
            img = L.chessboard_image(dpi=300)
            q = QImage(img.data, img.shape[1], img.shape[0], img.shape[1], QImage.Format_Grayscale8).copy()
            q.setDotsPerMeterX(int(300 / 0.0254))
            q.setDotsPerMeterY(int(300 / 0.0254))
            q.save(p)
            self.state.setText("Gespeichert. Mit 100 % drucken, Kästchen nachmessen: 25 mm.")

    def compute(self, wait: bool = False):
        """Full lens fit (all variants with cross validation, some seconds) beside the window;
        wait=True computes right here (tests, "Fertig")."""
        if len(self.sets) < 5:
            if not os.environ.get("AXOLBEAM_NO_PROMPTS"):
                QMessageBox.information(self, "Linse", "Mindestens 5 Bilder (besser 9).")
            return
        if self._job is not None and self._job[0] == "lens":
            return
        sets, size, model = [s.copy() for s in self.sets], self.size, self.model.currentData()
        self.step_lbl.setText("AxolBeam rechnet die Linse – bitte kurz warten (einige Sekunden) …")
        self.b_calc.setEnabled(False)

        def fit():
            """The usual model of this kind of camera; when that does not fit, the other one gets its chance."""
            best = L.calibrate(sets, size, model)
            if L.lens_grade(best)[0] == "bad" and len(sets) >= 10:
                # a few captures that do not fit the others (moved board, refocused camera) spoil the whole fit:
                # leave out up to three clear outliers instead of asking for more and more pictures
                try:
                    per = list(best.get("per_view") or [])
                    med = sorted(per)[len(per) // 2] if per else 0.0
                    bad = sorted((k for k, e in enumerate(per) if e > 1.8 * med), key=lambda k: -per[k])[:3]
                    if bad and len(per) == len(sets):
                        kept = [s for k, s in enumerate(sets) if k not in bad]
                        lean = L.calibrate(kept, size, model)
                        if L.lens_grade(lean)[0] != "bad":
                            lean["dropped"] = len(bad)
                            return lean
                except Exception:  # noqa: BLE001
                    pass
            if L.lens_grade(best)[0] == "bad":
                try:
                    other = L.calibrate(sets, size, "standard" if model == "fisheye" else "fisheye")
                except Exception:  # noqa: BLE001 - the other model does not fit at all
                    return best
                if L.lens_grade(other)[0] != "bad":
                    return other
            return best
        self._run_job("lens", fit, wait=wait)

    def _computed(self, result, err):
        self.b_calc.setEnabled(len(self.sets) >= 5)
        if err is not None or result is None:
            self._update_step()
            self.feedback.setText(f"<span style='color:#e04040'>Berechnung fehlgeschlagen: {err}</span>")
            _trace.event("Linse", f"Berechnung fehlgeschlagen: {err}")
            return
        self.result = result
        grade, text = L.lens_grade(self.result)
        _trace.event("Linse", f"Ergebnis {grade}: {text}")
        ok = grade != "bad"
        self.state.setText(text)                # the numbers: only in the tooltip of the verdict
        self.feedback.setToolTip(text)
        self.b_show.setChecked(True)
        if ok:
            self._review(True)
            self.step_lbl.setText(t("lens.check"))
            color = "#30b050" if grade == "good" else "#d08020"
            self.feedback.setText(f"<span style='color:{color}'>{self._verdict(grade)}</span>")
            self.b_more.setVisible(self._rounds < 1)     # the way on when the picture does not look straight
            if self.result.get("dropped"):
                _trace.event("Linse", f"{self.result['dropped']} Aufnahmen nicht mitgerechnet (passten nicht zu den anderen)")
        elif self._rounds < 1:
            self.feedback.setText(f"<span style='color:#e04040'>{self._verdict(grade)}</span>")
            self._extend_plan()
        else:

            self.feedback.setText(f"<span style='color:#e04040'>{self._verdict('bad_final')}</span>")
            self.tips.setVisible(True)
            self.step_lbl.setText(t("lens.final.step"))
            _trace.event("Linse", "Nach der Nachrunde nicht gut: Tipps gezeigt, keine weiteren Aufnahmen")
        self._stick()                           # the verdict stays, also when a timer of a capture before runs out

    def _stick(self, seconds: float | None = None) -> None:
        ""
        self._sticky_n = n = getattr(self, "_sticky_n", 0) + 1
        self.feedback.setProperty("sticky", True)
        if seconds:
            QTimer.singleShot(int(seconds * 1000),
                              lambda: self._sticky_n == n and self.feedback.setProperty("sticky", False))

    def weak_fields(self) -> list[tuple[int, int]]:
        ""
        r = self.result or {}
        per = list(r.get("per_view") or [])
        try:
            w, h = r["size"][0], r["size"][1]
        except Exception:  # noqa: BLE001
            w = h = None
        count = {(i, j): 0 for i in range(3) for j in range(3)}
        worst = dict.fromkeys(count, 0.0)
        for k, c in enumerate(self.sets):
            try:
                f = tuple(self._field(c, w, h)) if w else self.PLAN[k][0]
            except Exception:  # noqa: BLE001
                f = self.PLAN[k][0] if k < len(self.PLAN) else (1, 1)
            if f in count:
                count[f] += 1
                if k < len(per):
                    worst[f] = max(worst[f], float(per[k]))
        order = sorted(count, key=lambda f: (count[f], -worst[f], f != (1, 1), f))
        return order[:4]

    def _extend_plan(self) -> None:
        """Four more tilted captures exactly where they are missing; then AxolBeam computes again."""
        fields = self.weak_fields()
        self.PLAN = list(self.PLAN) + [(f, self.TILTS[i]) for i, f in enumerate(fields)]
        self._more = True
        self._rounds += 1
        self.tips.setVisible(False)
        self.result = None
        self.b_more.setVisible(False)
        self.b_show.setChecked(False)
        self.anim.set_plan(self._anim_poses())       # one counter: the left picture follows the longer plan
        _trace.event("Linse", "Vier weitere Aufnahmen: " + ", ".join(self._where(f) for f in fields))
        self._update_step()

    def more_captures(self) -> None:
        """The straightened picture does not look right: more captures instead of "Fertig"."""
        self.feedback.setProperty("sticky", False)
        self.feedback.setText("")
        if self._target() is not None and self._cut_plan is None:
            self.result = None
            self.b_show.setChecked(False)
            self._to_the_end = True
            self._update_step()
            return
        if self._whole_plan():                  # ended early: first the rest of the plan, the extra round stays
            self._to_the_end = True
            self.result = None
            self.b_more.setVisible(False)
            self.b_show.setChecked(False)
            self._update_step()
            return
        self._extend_plan()

    def _verdict(self, grade: str) -> str:
        ""
        r = self.result or {}
        e = max(float(r.get("rms_px", 0.0)), float(r.get("cv_px") or 0.0))
        value = f"{e:.1f} Pixel".replace(".", ",")
        try:
            w, h = r["size"][0], r["size"][1]
            out = self._bed_outline(w, h)
            doc = getattr(getattr(self.panel, "host", None), "doc", None)
            if out is not None and doc is not None:
                px = float(out[:, 0].max() - out[:, 0].min())
                if px > 10:
                    value = f"{e * float(doc.width) / px:.1f} mm".replace(".", ",")
            k = max(1.0, float(w) / 1920.0)
        except Exception:  # noqa: BLE001
            k = 1.0
        key = grade
        if grade == "good" and e / k < 0.5:
            key = "verygood"
        return t("lens.result." + key, value=value)

    def accept_if_ready(self):
        if self._job is not None:
            return
        if self.result is None:
            self.compute(wait=False)
            return
        _text, ok = L.lens_quality(self.result)
        if not ok:
            r = QMessageBox.question(self, "Linse", "Das Ergebnis ist nicht gut genug. Trotzdem übernehmen?\n\n"
                                     "Besser: „Nein“ und noch ein paar Aufnahmen an den Rändern und schräg machen.")
            if r != QMessageBox.Yes:
                return
        _trace.event("Linse", f"Sichtprüfung bestätigt, {len(self.sets)} Aufnahmen übernommen")
        self.accept()

    def done(self, r):
        self.view.painter_hook = None
        self.timer.stop()
        if self.feed:
            self.feed.release()
            self.feed = None
        super().done(r)
