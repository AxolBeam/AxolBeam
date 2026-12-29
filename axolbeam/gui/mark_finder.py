""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .texts import t

NEXT, SET, OLD, FRAME, JOB = (QColor(c) for c in ("#ffb020", "#35d07f", "#35a7ff", "#ffd54a", "#ff5fb0"))
PLAIN_PPM = 2.0             # picture pixels per mm when there is no camera picture (only the bed is drawn)


class MarkView(QWidget):
    """The bed (work area mm, zero front left), with or without the straightened camera picture.
    mode "frame": the left button draws a frame; "point": a click points at a place; "look": only looking."""

    boxed = Signal()
    pointed = Signal(float, float)

    def __init__(self, bed_w: float, bed_h: float, mode: str = "look", parent=None):
        super().__init__(parent)
        self.bed_w, self.bed_h, self.mode = float(bed_w), float(bed_h), mode
        self.ppm = PLAIN_PPM
        self.pix: QPixmap | None = None
        self.zoom = 1.0                                     # 1 = the whole bed
        self.c = QPointF(self.bed_w / 2, self.bed_h / 2)     # mm in the middle of the view
        self.clip = 4.0
        self.note = ""                                      # said when no picture can come
        self.marks: list[tuple[float, float]] = []          # where each mark lies or is expected, work area mm
        self.set_marks: set[int] = set()
        self.left_out: set[int] = set()
        self.next: int | None = None
        self.group = False                                  # a dotted box around the marks: how big the frame should be
        self.head = None
        self.target = None                                  # the place last pointed at
        self.job: list[tuple[float, float, float, float]] = []   # what the job burns, at its new place
        self.box: QRectF | None = None                      # the frame, in mm (x, y of the lower left corner)
        self._raw = None
        self._a = self._pan = self._down = None
        self._pulse = QTimer(self)
        self._pulse.timeout.connect(self.update)
        self.setMinimumSize(360, 250)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.CrossCursor if mode != "look" else Qt.OpenHandCursor)

    # ------------------------------------------------------------------ picture
    def set_image(self, flat, ppm: float) -> None:
        """A straightened picture of the bed: row 0 is the back, ppm pixels per mm."""
        first = self._raw is None
        self._raw, self.ppm, self.note = flat, float(ppm), ""
        self.target = None                                  # pointed at in another picture
        self._render()
        if first:
            self.look_at_marks()

    def clear_image(self, note: str = "") -> None:
        """No picture (yet, or the new one failed): an older one, and what was shown in it, does not count on."""
        self._raw = self.pix = self.target = self.box = None
        self.note = note
        self.update()

    def set_contrast(self, clip: float) -> None:
        self.clip = clip
        if self._raw is not None:
            self._render()

    def _render(self) -> None:
        flat = self._raw
        a = np.ascontiguousarray(flat if flat.ndim == 3 else np.stack([flat] * 3, -1)).astype(np.uint8)
        if self.clip > 0:                    # burns on pale wood are faint: stretch the contrast locally
            try:
                import cv2
                lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB)
                lo, hi = np.percentile(lab[..., 0], (1, 99))
                l = np.clip((lab[..., 0].astype(np.float32) - lo) * 255.0 / max(1.0, hi - lo), 0, 255).astype(np.uint8)
                lab[..., 0] = cv2.createCLAHE(clipLimit=float(self.clip), tileGridSize=(12, 12)).apply(l)
                a = np.ascontiguousarray(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB))
            except Exception:  # noqa: BLE001 - the plain picture is still usable
                pass
        self.pix = QPixmap.fromImage(QImage(a.data, a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format_RGB888).copy())
        self.update()

    def look_at_marks(self, points=None, zoom_max: float = 6.0) -> None:
        """Zoom so that the marks (or the given places) fill most of the view."""
        pts = list(points or self.marks)
        if not pts:
            return
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.c = QPointF((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        w, h = max(xs) - min(xs) + 50.0, max(ys) - min(ys) + 50.0
        self.zoom = max(1.0, min(zoom_max, self.bed_w / w, self.bed_h / h))
        self.update()

    # ------------------------------------------------------------------ mm <-> view
    def scale(self) -> float:
        return min(self.width() / self.bed_w, self.height() / self.bed_h) * self.zoom

    def at(self, x: float, y: float) -> QPointF:
        s = self.scale()
        return QPointF(self.width() / 2 + (x - self.c.x()) * s, self.height() / 2 - (y - self.c.y()) * s)

    def mm(self, p: QPointF) -> QPointF:
        s = self.scale()
        return QPointF(self.c.x() + (p.x() - self.width() / 2) / s, self.c.y() - (p.y() - self.height() / 2) / s)

    # ------------------------------------------------------------------ mouse
    def wheelEvent(self, e):
        before = self.mm(e.position())
        self.zoom = max(1.0, min(40.0, self.zoom * (1.25 if e.angleDelta().y() > 0 else 0.8)))
        after = self.mm(e.position())
        self.c = QPointF(self.c.x() + before.x() - after.x(), self.c.y() + before.y() - after.y())
        self.update()
        e.accept()                                          # the page around it does not scroll away

    def mousePressEvent(self, e):
        self._down = e.position()
        if e.button() == Qt.LeftButton and self.mode == "frame":
            if self.pix is not None:
                self._a = self.mm(e.position())
                self.box = None
        else:
            self._pan = (e.position(), QPointF(self.c), e.button() == Qt.LeftButton)

    def mouseMoveEvent(self, e):
        if self._a is not None:
            self.box = QRectF(self._a, self.mm(e.position())).normalized()
        elif self._pan is not None:
            p0, c0, _left = self._pan
            d = e.position() - p0
            if d.manhattanLength() < 5:
                return
            s = self.scale()
            self.c = QPointF(c0.x() - d.x() / s, c0.y() + d.y() / s)
        self.update()

    def mouseReleaseEvent(self, e):
        if self._a is not None:
            self.box = QRectF(self._a, self.mm(e.position())).normalized()
            self._a = None
            self.boxed.emit()
        elif self._pan is not None:
            _p0, _c0, left = self._pan
            if left and self.mode == "point" and (e.position() - self._down).manhattanLength() < 5:
                q = self.mm(e.position())
                if 0 <= q.x() <= self.bed_w and 0 <= q.y() <= self.bed_h:
                    self.target = (q.x(), q.y())
                    self.pointed.emit(q.x(), q.y())
        self._pan = None
        self.update()

    def box_center(self):
        """Centre of the frame (work area mm) or None: a click without a frame counts for nothing."""
        b = self.box
        if b is None or b.width() * self.scale() < 6 or b.height() * self.scale() < 6:
            return None
        return b.center().x(), b.center().y()

    # ------------------------------------------------------------------ drawing
    def _cross(self, p, q: QPointF, col: QColor, r: float, w: float) -> None:
        p.setPen(QPen(QColor(0, 0, 0, 170), w + 2))         # readable on pale wood and on the dark bed
        for a, b in ((QPointF(-r, 0), QPointF(r, 0)), (QPointF(0, -r), QPointF(0, r))):
            p.drawLine(q + a, q + b)
        p.setPen(QPen(col, w))
        for a, b in ((QPointF(-r, 0), QPointF(r, 0)), (QPointF(0, -r), QPointF(0, r))):
            p.drawLine(q + a, q + b)

    def note_bottom(self, metrics):
        if not self.note or self.pix is not None:
            return 0
        return 14 + metrics.boundingRect(0, 0, max(1, self.width() - 40), self.height(),
                                         Qt.AlignHCenter | Qt.TextWordWrap, self.note).height()

    def label_rect(self, q, text, metrics):
        # Keep the text out of the picture notice and the zoom legend. Coordinates
        # of the mark and the conversion from a click to millimetres never change.
        w, h = metrics.horizontalAdvance(text) + 10, metrics.height() + 4
        x = q.x() + 10
        if x + w > self.width():
            x = q.x() - 10 - w
        top = self.note_bottom(metrics)
        y = q.y() - 8 - h
        if y < top:
            y = max(top, q.y() + 8)
        return QRectF(max(0, x), min(self.height() - 24 - h, y), w, h)

    def _label(self, p, q: QPointF, text: str, col: QColor) -> None:
        r = self.label_rect(q, text, p.fontMetrics())
        p.fillRect(r, QColor(10, 16, 22, 205))
        p.setPen(col)
        p.drawText(r, Qt.AlignCenter, text)

    def paintEvent(self, _e):
        breathing = self.next is not None and self.isVisible()
        if breathing != self._pulse.isActive():
            self._pulse.start(60) if breathing else self._pulse.stop()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#101418"))
        bed = QRectF(self.at(0, self.bed_h), self.at(self.bed_w, 0))
        if self.pix is not None:
            p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 6)
            p.drawPixmap(bed, self.pix, QRectF(self.pix.rect()))
        else:
            p.fillRect(bed, QColor("#1b242d"))
            p.setPen(QPen(QColor("#5b6b78"), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(bed)
            p.setPen(QColor("#9aa4ad"))
            if self.note:
                p.drawText(QRectF(self.rect()).adjusted(20, 10, -20, 0), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                           self.note)
        if self.job:
            p.setPen(QPen(JOB, 1.4))
            for x0, y0, x1, y1 in self.job:
                p.drawLine(self.at(x0, y0), self.at(x1, y1))
        if self.group and self.marks:
            xs, ys = [m[0] for m in self.marks], [m[1] for m in self.marks]
            r = QRectF(self.at(min(xs) - 5, max(ys) + 5), self.at(max(xs) + 5, min(ys) - 5))
            p.setPen(QPen(OLD, 1.4, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
        k = 0.5 + 0.5 * math.sin(time.monotonic() * 5.0)
        for i, (x, y) in enumerate(self.marks):
            if i in self.left_out:
                continue
            q = self.at(x, y)
            if i == self.next:
                ring = QColor(NEXT)
                ring.setAlpha(int(120 + 130 * k))
                p.setPen(QPen(ring, 3))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(q, 16 + 9 * k, 16 + 9 * k)
                self._cross(p, q, NEXT, 10, 3)
                self._label(p, q, t("finder.next", i=i + 1), NEXT)
            elif i in self.set_marks:
                self._cross(p, q, SET, 9, 2.4)
                self._label(p, q, f"✓ {i + 1}", SET)
            else:
                self._cross(p, q, OLD, 8, 2)
                self._label(p, q, str(i + 1), OLD)
        if self.target is not None:
            q = self.at(*self.target)
            p.setBrush(Qt.NoBrush)
            for col, wd in ((QColor(10, 16, 22), 4.5), (QColor("white"), 2.0)):     # readable on wood and on the bed
                p.setPen(QPen(col, wd))
                p.drawEllipse(q, 9, 9)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    p.drawLine(q + QPointF(9 * dx, 9 * dy), q + QPointF(18 * dx, 18 * dy))
        if self.head is not None:
            p.setPen(QPen(QColor("#ffffff"), 1.6))
            p.setBrush(QColor(230, 60, 60, 190))
            p.drawEllipse(self.at(*self.head), 5, 5)
        if self.box is not None:
            p.setPen(QPen(FRAME, 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            b = self.box
            p.drawRect(QRectF(self.at(b.left(), b.bottom()), self.at(b.right(), b.top())))
        foot = QRectF(0, self.height() - 22, self.width(), 22)
        p.fillRect(foot, QColor(10, 16, 22, 190))
        p.setPen(QColor("#e6edf3"))
        p.drawText(foot, Qt.AlignCenter, t("finder.foot.frame" if self.mode == "frame" else "finder.foot"))
        p.end()


class MarkFinder(QWidget):
    """One mark after the other: point at it in the picture or use the arrows, drive there, take the place where the
    head stands. The last one can be taken back; one that cannot be seen any more can be left out while two remain.
    The state lives in the main window (_resume_manual, _resume_skip, _resume_fit), so both windows show the same."""

    changed = Signal(str)                   # something was set, left out or taken back, with the sentence for it

    def __init__(self, win, cand: dict, expert: bool = False, parent=None):
        super().__init__(parent)
        from .head_pad import HeadPad
        self.win, self.cand = win, cand
        self.led = False                    # True: the assistant around it has "set here" and "back" at the bottom right
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        v.addWidget(self.text)
        self.pad = HeadPad(win, self, fire=True, bed_map=False)
        self.view = MarkView(win.doc.width, win.doc.height, "point")
        self.view.setMinimumSize(340, 300)
        self.view.pointed.connect(lambda *_: self.refresh())
        self.pad.layout().insertWidget(0, self.view, 1)
        v.addWidget(self.pad, 1)
        from .usb_controls import PictureControls
        self.picture_controls = PictureControls(v, self.view, getattr(win, "resume_photo_camera", None),
                                                getattr(win, "camera_panel", None))

        def key(text, slot, tip=""):
            b = QPushButton(text)
            b.setAutoDefault(False)         # Enter in the step width field never drives or sets
            b.setToolTip(tip)
            b.clicked.connect(slot)
            self.pad.side.addWidget(b)
            return b
        self.b_go = key(t("finder.go"), self.go, t("finder.go.tip"))
        self.b_here = key("", self.here)
        self.b_here.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 10px; }")
        self.b_picture = key(t("finder.picture"), self.from_picture, t("finder.picture.tip"))
        self.b_picture.setVisible(expert)   # only as exact as the picture: for people who know what that means
        self.b_unmark = key(t("resume.manual.undo"), self.undo)
        self.b_skip = key(t("finder.skip"), self.skip)
        if expert:
            actions = QHBoxLayout()
            for b in (self.b_go, self.b_unmark, self.b_skip, self.b_picture):
                self.pad.side.removeWidget(b)
                actions.addWidget(b)
            actions.addStretch(1)
            self.pad.side.removeWidget(self.b_here)
            self.b_here.setObjectName("primary")
            self.b_here.setStyleSheet("QPushButton { min-height: 20px; }")
            actions.addWidget(self.b_here)
            v.addLayout(actions)
        self._t = QTimer(self)
        self._t.timeout.connect(self.refresh)
        self.view.look_at_marks([win._to_ws(m) for m in self.marks()])
        self.refresh()

    def marks(self) -> list:
        return [tuple(m) for m in (self.cand.get("marks") or [])]

    def showEvent(self, e):
        super().showEvent(e)
        self._t.start(300)
        self.refresh()

    def hideEvent(self, e):
        self._t.stop()
        self.pad.fire_off()
        super().hideEvent(e)

    def stop(self) -> None:
        self._t.stop()
        self.pad.stop()

    # ------------------------------------------------------------------ actions
    def place(self):
        """Where "drive there" goes (work area mm): the place pointed at, else where the next mark is expected."""
        if self.view.target is not None:
            return self.view.target
        k = self.win.resume_mark_next(self.cand)
        return None if k is None else tuple(self.win._to_ws(self.win.resume_expected(self.cand)[k]))

    def go(self) -> None:
        p = self.place()
        if p is not None and self.pad.go_to(*p):
            self.view.target = None         # used: from here the arrows do the rest
        self.refresh()

    def here(self) -> None:
        k = self.win.resume_mark_next(self.cand)
        if k is not None and self.pad.still():
            self._took(self.win.resume_mark_here(k, self.cand))

    def from_picture(self) -> None:
        k = self.win.resume_mark_next(self.cand)
        if k is not None and self.view.target is not None and self.view.pix is not None:
            self._took(self.win._resume_mark(k, self.win._to_machine(self.view.target), self.cand))

    def skip(self) -> None:
        k = self.win.resume_mark_next(self.cand)
        if k is not None:
            self._took(self.win.resume_mark_skip(k, self.cand))

    def undo(self) -> None:
        self.win.resume_mark_undo()
        self._took("")

    def _took(self, text: str) -> None:
        self.view.target = None
        self.refresh()
        self.changed.emit(text)

    # ------------------------------------------------------------------ state
    def refresh(self) -> None:
        win = self.win
        man, skip, n = win._resume_manual, win._resume_skip, len(self.marks())
        k = win.resume_mark_next(self.cand)
        still = self.pad.still()
        self.text.setText(t("resume.manual.text", i=k + 1) if k is not None else
                          t("resume.manual.done" if win._resume_fit is not None else "resume.manual.bad"))
        self.b_go.setEnabled(still and self.place() is not None)
        self.b_here.setText(t("resume.manual.here", i=(k + 1) if k is not None else n))
        self.b_here.setVisible(k is not None and not self.led)
        self.b_here.setEnabled(still)
        self.b_picture.setEnabled(k is not None and self.view.target is not None and self.view.pix is not None)
        self.b_unmark.setEnabled(bool(man or skip))
        self.b_unmark.setVisible(not self.led)
        self.b_skip.setVisible(n > 2)
        self.b_skip.setEnabled(win.resume_skip_ok(self.cand))
        m = self.view
        m.marks = [tuple(win._to_ws(p)) for p in win.resume_expected(self.cand)]
        m.set_marks, m.left_out, m.next = set(man), set(skip), k
        m.head = self.pad.position()
        m.update()


__all__ = ["MarkView", "MarkFinder"]
