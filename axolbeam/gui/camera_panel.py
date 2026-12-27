"""Cameras / Overlays panel and the camera assistants.

Overhead camera (fixed above the bed): photo through the main camera ->
lens correction -> alignment for the current plate thickness -> picture under
the work area. Head camera (moves with the laser): pictures placed at the
head position; Single / Selected / Workspace. Any further camera: live only.
"""
from __future__ import annotations
from .dialog_actions import DialogActions
from .laser_point import PointButton
from .number_field import ExactSpin
from . import z_height
from .camera_state import show_waiting
from .number_field import numbered
from .texts import duration, num, t
from .winfit import fit_resize, wizard_body

import copy
import math
import base64
import os
import threading
import time
import traceback
import weakref

import numpy as np
from PySide6.QtCore import QBuffer, QIODevice, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog,
                               QFormLayout, QFrame, QGraphicsEllipseItem, QGraphicsPixmapItem,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..camera.calib import HeadCalibration, OverviewCalibration, alignment_targets, rectify, scan_cover, scan_grid, \
    seam_alpha
from ..camera.capture import array_to_qimage, grab, qimage_to_array
from ..camera.evenout import coloured, measure as measure_scan, small_copy
from ..camera import head_board as HB
from ..camera.head_board import HAND_SHIFT_MM, BoardError, BurntBoard, numbers
from ..camera.live import StreamServer, feed
from ..camera.store import ROLES, CameraConfig, CameraStore
from ..core.document import Shape
from . import burn_place, burnt_marks
from .glas_dialog import NoticeLabel
from .camera_live import FrameView, LensWizard, LiveWindow
from .beside import beside, reckon
from .first_drive import Consent, NotNow
from .press import start_or_end
from .theme import icon
from .glas_dialog import GlasBackground
from .fresh_button import FreshButton
from .main_button import MainButton

PX_PER_MM = 2.0           # default resolution of the rectified overview picture
PARK_XY = (0.0, 397.0)    # head back-left, out of the overview camera's view
TOOL_LAYER_T1 = 30


def _no_prompts() -> bool:
    return bool(os.environ.get("LASERWERK_NO_PROMPTS"))


def cross_shape(x: float, y: float, size: float, layer: int) -> Shape:
    h = size / 2
    return Shape("path", layer, (1, 0, 0, 1, x, y),
                 {"subpaths": [{"pts": [(-h, 0), (h, 0)], "closed": False},
                               {"pts": [(0, -h), (0, h)], "closed": False}]})


def marks_shapes(marks, layer: int) -> list[Shape]:
    """The marks of the overview camera, and the orientation key next to mark 1: a turned or mirrored camera is
    recognised."""
    from ..camera.detect import key_strokes
    size = OverviewWizard.MARK_MM
    out = [cross_shape(x, y, size, layer) for x, y in marks]
    out.append(Shape("path", layer, (1, 0, 0, 1, 0, 0),
                     {"subpaths": [{"pts": [a, b], "closed": False} for a, b in key_strokes(marks, size)]}))
    return out


def number_shape(text: str, x: float, y: float, height: float, layer: int) -> Shape | None:
    try:
        from ..core.textpath import text_polylines
        polys = text_polylines(text, "Arial", height)
    except Exception:
        return None
    subs = [{"pts": [tuple(p) for p in pts], "closed": closed} for pts, closed in polys]
    return Shape("path", layer, (1, 0, 0, 1, x, y), {"subpaths": subs}) if subs else None


def polygon_shape(pts_mm, layer: int) -> Shape:
    return Shape("path", layer, (1, 0, 0, 1, 0, 0),
                 {"subpaths": [{"pts": [(float(x), float(y)) for x, y in pts_mm], "closed": True}]})


def frame_from_feed(source: str, warmup: int = 3, timeout: float = 8.0, *, stream_only=False) -> np.ndarray:
    """A fresh picture: skips `warmup` frames after the request (exposure settles,
    no stale buffered frame). A camera that has stopped raises: its last picture may show another place or the
    material before it was moved."""
    from ..camera.still import full_frame
    full = None if stream_only else full_frame(source)
    if full is not None:
        return full
    f = feed(source)
    n = f.count                         # whatever is there already was taken before the request
    f.start()
    try:
        for _ in range(1 + max(0, warmup)):
            n, img = f.wait_frame(n, timeout)
            if img is None:
                raise RuntimeError(f.error or t("camera.no_new_picture", source=source))
        return img
    finally:
        f.release()


def apply_image_settings(img: np.ndarray, st: dict) -> np.ndarray:
    """Mirror / rotate / brightness / contrast of a camera (software)."""
    if st.get("mirror"):
        img = img[:, ::-1]
    r = int(st.get("rotate", 0)) % 360
    if r:
        img = np.rot90(img, k=-(r // 90))
    b, c = float(st.get("brightness", 0)), float(st.get("contrast", 0))
    if b or c:
        k = 1.0 + c / 100.0
        img = np.clip((img.astype(np.float32) - 128) * k + 128 + b * 1.28, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(img)


def head_measure_picture(cam: CameraConfig | None, img: np.ndarray) -> np.ndarray:
    ""
    if cam is None:
        return img
    return straighten(cam, img)


LIVE_PX = 960           # wide enough for the small live pictures


def head_live_picture(cam: CameraConfig | None, img: np.ndarray) -> np.ndarray:
    ""
    h, w = img.shape[:2]
    if w > LIVE_PX:
        import cv2
        img = cv2.resize(img, (LIVE_PX, max(1, round(h * LIVE_PX / w))), interpolation=cv2.INTER_AREA)
    return head_measure_picture(cam, img)


def straighten(cam: CameraConfig, img: np.ndarray, settings: bool = True) -> np.ndarray:
    """Picture turned like the camera settings and with the lens taken out. The lens follows the
    current Rotate/Mirror (store.CameraConfig.lens_now); a lens that does not fit the picture
    (other aspect ratio) leaves the picture uncorrected instead of distorting it."""
    if settings:
        img = apply_image_settings(img, cam.settings)
    if not cam.lens:
        return img
    from ..camera.lens import undistort_image
    try:
        return undistort_image(cam.lens_now(), img)
    except ValueError as e:
        print(f"Linse nicht angewandt ({cam.name}): {e}")
        return img


def geometry_only(st: dict) -> dict:
    """Only the Rotate/Mirror part of the image settings (alignment clicks need no brightness)."""
    return {"rotate": st.get("rotate", 0), "mirror": st.get("mirror", False)}


def bed_aligned_footprint(foot, rot_deg: float) -> tuple[float, float]:
    ""
    w, h = float(foot[0]), float(foot[1])
    r = math.radians(rot_deg or 0.0)
    c, s_ = abs(math.cos(r)), abs(math.sin(r))
    best = (0.0, 0.0)
    for a, b in ((w, h), (h, w)):
        k = min(w / max(1e-9, a * c + b * s_), h / max(1e-9, a * s_ + b * c))
        k = min(1.0, k)
        if k * k * a * b > best[0] * best[1] + 1e-9:
            best = (k * a, k * b)
    return best

def tile_place(item) -> tuple:
    """(m, h, w) of a head picture on the canvas, m as qt_transform_params."""
    q = item.transform()
    return (q.m11(), q.m12(), q.m21(), q.m22(), q.dx(), q.dy()), item.pixmap().height(), item.pixmap().width()


class _CloseWatcher(QObject):
    """Calls fn when the watched widget gets a Close event."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.Close:
            QTimer.singleShot(0, self.fn)
        return False


_RUN = threading.local()            # .drv: the connection the running camera work was started on (at the click)


SCAN_MAX = 2000         # pictures of one scan; more is a wrong alignment or crop, not a bed
SCAN_PX = 60e6          # pixels all pictures of one scan keep together (240 MB): many or large ones are made smaller


def click_driver(host):
    ""
    now = host.driver() if host is not None and hasattr(host, "driver") else None
    job = getattr(_RUN, "job", None)
    if job is None:
        return now, False                       # not inside a camera work (called directly)
    if job["revoked"].is_set():
        return None, True                       # its window is gone: nothing of it drives any more
    if now is not job["drv"]:


        return None, now is not None
    return now, False


class camera_move:
    """Around a drive that belongs to the running camera work: only then closing its window cancels a jog, and
    only on its own connection (round 9: the revoke could hit a jog of somebody else). Before the first drive of
    each work stands the one check of first_drive.py."""

    def __enter__(self):
        self.job = getattr(_RUN, "job", None)
        if self.job is not None:
            if not self.job["checked"] and self.job["drv"] is not None:
                self.job["consent"].check(self.job)
                self.job["checked"] = True
            if self.job["revoked"].is_set():
                raise RuntimeError("Fenster geschlossen: nicht gefahren")
            self.job["moving"] = True
        return self

    def __exit__(self, *exc):
        if self.job is not None:
            self.job["moving"] = False
        return False


class _Runner(QObject):
    """Runs work on a thread and hands the result back to the GUI thread."""
    done = Signal(object, object, object)
    ALL = weakref.WeakSet()         # every runner there is: the camera search asks whether one of them works

    def __init__(self, host=None):
        super().__init__()
        self.host = host            # the window with the laser: its driver and stop count are taken at the click
        self.active = 0             # camera works on their way
        _Runner.ALL.add(self)
        self.jobs: list[dict] = []  # one entry per work: its connection, its stop count, its revoke
        self._drv = None
        self.done.connect(lambda cb, res, err: cb(res, err))

    def revoke(self, only: dict | None = None) -> None:
        """The window closes: whatever of its camera work still waits to drive (the way to the photo place, the
        way back, the focus lift) does not follow. Only when something is on its way; a running job is not
        touched by this. `only`: one work (what run() returned), for a window that shares this runner.
        A jog is cancelled only inside a drive of the work itself (camera_move); should another jog wait behind
        it on the same connection, it stops as well - stopping is the safe side."""
        for job in ([only] if only is not None else list(self.jobs)):
            job["revoked"].set()                # every own work, also while the driver is busy
            d = job["drv"]
            if job.get("moving") and d is not None:     # a jog is cancelled only when it is OURS
                try:
                    d.jog_cancel()
                except Exception:  # noqa: BLE001
                    pass

    def in_window(self, fn, wait: float):
        """fn() in the window thread, asked from a work; None when the window does not answer in time."""
        got, there = [], threading.Event()

        def ask(_r, _e):
            try:
                got.append(fn())
            finally:
                there.set()
        self.done.emit(ask, None, None)
        there.wait(wait)
        return got[0] if got else None

    def run(self, fn, cb, consent: Consent | None = None):
        """consent: the yes of the user this work belongs to, when it was given earlier than now."""


        d = None
        try:
            d = self.host.driver() if self.host is not None and hasattr(self.host, "driver") else None
        except Exception:  # noqa: BLE001
            d = None
        stops = getattr(d, "stop_count", 0) if d is not None else 0
        if consent is None:
            consent = Consent(self.host)
        elif d is consent.d:
            stops = consent.stops
        win = getattr(self.host, "win", None) or self.host
        why = win.search_blocks(d) if d is not None and hasattr(win, "search_blocks") \
            and self is not getattr(win, "_pc_runner", None) else ""
        if why:                             # the camera search has the head and the camera: this work fails, as said
            def fn():
                raise RuntimeError(why)
        plain = fn
        self._drv = d
        job = {"drv": d, "stops": stops, "revoked": threading.Event(), "moving": False,
               "runner": self, "consent": consent, "checked": False}
        self.jobs.append(job)

        def fn():
            import contextlib
            _RUN.job = job                      # also with no connection at the click: that is remembered too
            try:
                with (d.order(stops) if d is not None and hasattr(d, "order") else contextlib.nullcontext()):
                    return plain()
            finally:
                _RUN.job = None
                if job in self.jobs:
                    self.jobs.remove(job)
        self.active += 1
        self.last_job = job

        def emit(*a):
            try:
                self.done.emit(*a)
            except RuntimeError:          # the window was closed while the work ran (N7)
                pass

        def work():
            try:
                res = fn()
            except Exception as e:  # shown to the user by cb
                traceback.print_exc()
                self.active -= 1
                emit(cb, None, e)
                return
            self.active -= 1
            emit(cb, res, None)
        threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------------ click view
class _Tag(QGraphicsSimpleTextItem):
    """A number on a dark plate, to be read on any wood and at every zoom."""

    def __init__(self, text: str, color, px: int = 18):
        super().__init__(text)
        f = QFont()
        f.setBold(True)
        f.setPixelSize(px)
        self.setFont(f)
        self.setBrush(QColor(color))
        self.setFlag(QGraphicsSimpleTextItem.ItemIgnoresTransformations)

    def boundingRect(self):
        return super().boundingRect().adjusted(-5, -1, 5, 1)

    def paint(self, p, option, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(12, 18, 28, 215))
        p.drawRoundedRect(self.boundingRect(), 5, 5)
        super().paint(p, option, widget)


class ClickView(QGraphicsView):
    """Photo with zoom (wheel), pan (right or middle drag), fit (double click).
    Left click = point; in region mode a drag selects a rectangle. A loupe
    follows the mouse."""
    clicked = Signal(float, float)
    doubleClicked = Signal(float, float)      # nudge the nearest mark here
    regionChanged = Signal(float, float, float, float)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)        # wheelEvent holds the point itself
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)    # they would show the room around the picture
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QColor("#303030"))
        self.setMinimumSize(640, 400)
        self.setMouseTracking(True)
        self.pix: QGraphicsPixmapItem | None = None
        self.qimg: QImage | None = None
        self.marks = []
        self.extra = []
        self._pan = None
        self._hold = None               # (place in the window, point of the picture) the wheel zooms at
        self.region_mode = False
        self._rstart = None
        self._ritem: QGraphicsRectItem | None = None
        self._mouse = None
        self.loupe = True
        self._moved = False             # zoomed or panned by the user: a new window size leaves the view alone

    def fit(self):
        self._moved = False
        self._hold = None
        if self.pix is not None:
            self.fitInView(self.pix, Qt.KeepAspectRatio)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if not self._moved:             # also the first real size: before that the picture was fitted to nothing
            self.fit()

    def set_image(self, img: QImage):
        self.scene().clear()
        self.marks, self.extra, self._ritem = [], [], None
        self.qimg = img
        self.pix = self.scene().addPixmap(QPixmap.fromImage(img))
        r = self.pix.boundingRect()
        self.scene().setSceneRect(r)
        # room to all sides: without it Qt pushes the picture back to its middle as long as it fits into the window
        self.setSceneRect(r.adjusted(-2 * r.width(), -2 * r.height(), 2 * r.width(), 2 * r.height()))
        self.fit()

    def set_marks(self, pts, labels, color="#ff3030", size=1.0):
        for m in self.marks:
            self.scene().removeItem(m)
        self.marks = []
        if not self.pix:
            return
        r = max(6.0, self.pix.boundingRect().width() / 90) * size
        pen = QPen(QColor(color), 3)
        pen.setCosmetic(True)
        for (x, y), lab in zip(pts, labels):
            e = QGraphicsEllipseItem(x - r, y - r, 2 * r, 2 * r)
            e.setPen(pen)
            t = _Tag(lab, color)
            t.setPos(x + 1.3 * r, y + 0.5 * r)
            for it in (e, t):
                self.scene().addItem(it)
                self.marks.append(it)

    def draw_polylines(self, polys, color="#00c8ff", labels=(), width: float = 0):
        for it in self.extra:
            self.scene().removeItem(it)
        self.extra = []
        pen = QPen(QColor(color), width)
        pen.setCosmetic(True)
        from PySide6.QtGui import QPainterPath
        for pts in polys:
            path = QPainterPath()
            path.moveTo(*pts[0])
            for p in pts[1:]:
                path.lineTo(*p)
            self.extra.append(self.scene().addPath(path, pen))
        for text, x, y in labels:
            it = _Tag(text, color, 20)
            it.setPos(x, y)
            self.scene().addItem(it)
            self.extra.append(it)

    def wheelEvent(self, ev):
        ""
        if self.pix is None or not ev.angleDelta().y():
            return
        k = 1.25 if ev.angleDelta().y() > 0 else 0.8
        r = self.pix.boundingRect()
        whole = min(self.viewport().width() / r.width(), self.viewport().height() / r.height())
        if k < 1 and self.transform().m11() * k <= whole:       # not smaller than the whole picture
            self.fit()
            return
        self._moved = True
        at = ev.position().toPoint()
        if self._hold is None or self._hold[0] != at:           # the same point for all steps: rounding does not add up
            self._hold = (at, self.mapToScene(at))
        p = self._hold[1]
        self.scale(k, k)
        d = self.mapFromScene(p) - at
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + d.y())

    def mouseDoubleClickEvent(self, ev):
        """Double click on a photo with marks moves the nearest mark there;
        without marks (or with the middle button) it fits the picture."""
        if not self.pix:
            return
        if ev.button() == Qt.LeftButton and self.marks and not self.region_mode:
            p = self.mapToScene(ev.position().toPoint())
            self.doubleClicked.emit(p.x(), p.y())
            return
        self.fit()

    def mousePressEvent(self, ev):
        if ev.button() in (Qt.RightButton, Qt.MiddleButton):
            self._pan = ev.position()
            return
        if ev.button() == Qt.LeftButton and self.pix:
            p = self.mapToScene(ev.position().toPoint())
            if self.region_mode:
                self._rstart = p
                if self._ritem is None:
                    pen = QPen(QColor("#40ff40"), 0)
                    pen.setCosmetic(True)
                    self._ritem = self.scene().addRect(QRectF(p, p), pen)
                return
            self.clicked.emit(p.x(), p.y())

    def mouseMoveEvent(self, ev):
        self._mouse = ev.position()
        if self._pan is not None:
            d = ev.position() - self._pan
            self._pan = ev.position()
            self._hold = None
            self._moved = True
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - d.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - d.y()))
        elif self._rstart is not None and self._ritem is not None:
            p = self.mapToScene(ev.position().toPoint())
            self._ritem.setRect(QRectF(self._rstart, p).normalized())
        self.viewport().update()

    def mouseReleaseEvent(self, ev):
        self._pan = None
        if self._rstart is not None and self._ritem is not None:
            r = self._ritem.rect()
            self.regionChanged.emit(r.left(), r.top(), r.right(), r.bottom())
        self._rstart = None

    def leaveEvent(self, ev):
        self._mouse = None
        self.viewport().update()

    def drawForeground(self, p: QPainter, rect):
        if not (self.loupe and self._mouse is not None and self.qimg is not None and self._pan is None):
            return
        sp = self.mapToScene(self._mouse.toPoint())
        if self.pix is None or not self.pix.boundingRect().contains(sp):
            return                          # beside the picture there is nothing to enlarge
        src = QRectF(sp.x() - 20, sp.y() - 20, 40, 40)
        p.save()
        p.resetTransform()
        size = 160
        x, y = self._mouse.x() + 20, self._mouse.y() + 20
        if x + size > self.viewport().width():
            x = self._mouse.x() - 20 - size
        if y + size > self.viewport().height():
            y = self._mouse.y() - 20 - size
        dst = QRectF(x, y, size, size)
        p.drawImage(dst, self.qimg, src)
        p.setPen(QPen(QColor("#ff3030"), 1))
        p.drawRect(dst)
        p.drawLine(QPointF(dst.center().x(), dst.top()), QPointF(dst.center().x(), dst.bottom()))
        p.drawLine(QPointF(dst.left(), dst.center().y()), QPointF(dst.right(), dst.center().y()))
        p.restore()


# ---------------------------------------------------- overview alignment wizard
HOMES_UNKNOWN = ("Die Steuerung meldet nicht, ob sie eine Homefahrt kann. Solange das offen ist, fährt und brennt "
                 "AxolBeam hier nicht. Prüfe die Verbindung und drücke „Noch einmal prüfen“. Hilft das nicht, öffne "
                 "den Einrichtungsassistenten: Dort werden die Werte der Steuerung neu gelesen.")


def _stands_still(state, substate) -> bool:
    """Only the states in which GRBL 1.1 surely does not drive. An unknown one, a hold, and a door that still parks
    (Door:2) or drives on (Door:3) prove nothing."""
    return state in ("Idle", "Alarm", "Sleep") or (state == "Door" and substate in (0, 1))


def _stop_whole(host, button, say) -> None:
    """The STOP of the main window, whatever runs, and what came of it: say(text, good)."""
    old = getattr(button, "_stop_look", None)
    if old is not None:
        old.stop()                                  # the answer to this newer STOP counts
    d = None
    try:
        d = host.driver()
        host.stop_job()
    except Exception:  # noqa: BLE001 - said below; the controller gets its stop all the same
        say(t("pad.stop.failed"), False)
        try:
            if d is not None:
                d.abort(wait=False)
        except Exception:  # noqa: BLE001 - said already
            pass
        return
    pi = getattr(d, "over_pi", False) is True

    def linked() -> bool:
        return bool(getattr(d, "connected", False)) and (not pi or d.link_ok)
    if d is None or not linked():
        say(t("pad.stop.failed"), False)            # nobody there to stop: never say "stopped"
        return
    if pi:                                          # it repeats old reports: nothing here proves that the head stands
        say(t("pad.stop.unsure"), False)
        return
    say(t("pad.stop.sent"), True)
    end, timer = time.monotonic() + 5.0, QTimer(button)
    button._stop_look = timer

    def look():
        # the reset goes out beside the window: only a report from after its answer counts, and only what the report
        # itself says (a line ALARM:n sets d.status too, and proves nothing). A further STOP starts this anew.
        said = d.reported_after_reset()
        if said is not None and _stands_still(*said) and linked():
            say(t("pad.stopped.home"), True)
        elif time.monotonic() > end or not linked():
            say(t("pad.stop.failed"), False)
        else:
            return
        timer.stop()
    timer.timeout.connect(look)
    timer.start(200)


def stop_button(host, say=None) -> QPushButton:
    ""
    b = QPushButton(t("pad.stop"))
    b.setToolTip("Hält den Kopf sofort an. Ein laufender Brennauftrag wird abgebrochen, der Laser geht aus.")
    b.setMinimumSize(110, 38)
    b.setAutoDefault(False)
    b.setStyleSheet("QPushButton { background: #d62828; color: white; font-weight: bold; border-radius: 6px; "
                    "padding: 4px 18px; } QPushButton:pressed { background: #900; }")

    def stop() -> None:
        if say is not None:
            _stop_whole(host, b, say)
            return
        from ..core import setup_wizard as sw
        d = host.driver() if hasattr(host, "driver") else None
        if d is None:
            return
        try:
            if hasattr(host, "fire_revoke"):
                host.fire_revoke()              # every STOP takes Fire back first
            if hasattr(host, "revoke_queued"):
                host.revoke_queued()
        except Exception:  # noqa: BLE001
            pass
        try:
            sw.stop(d, hard=False, wait=False, abort_job=getattr(host, "stop_job", None))
        except Exception:  # noqa: BLE001
            pass
    from .number_field import at_once
    at_once(b).pressed.connect(stop)                   # when it goes down, not when it is let go
    return b


def board_key(cam: CameraConfig) -> str:
    """The camera and how its photos are turned: places in two photos compare only when both are the same."""
    return repr((cam.name, cam.source, sorted(geometry_only(cam.settings).items())))


class OverviewWizard(GlasBackground, QDialog):
    """Align to Workspace in four steps: sample piece, place each mark by hand and burn the confirmed positions,
    photo (Laserwerk finds the marks, clicking them is the fallback), check."""

    MARK_MM = 10.0
    MAX_ALIGN_MM = 2.0              # a photo that fits its marks worse than this gives no alignment at all

    def __init__(self, cam: CameraConfig, host, parent=None, panel=None):
        super().__init__(parent)
        from .wizard_steps import BedMap, BigSteps, BurnValues, HeadArrows, JobWatch
        self.setWindowTitle(f"Kamera ausrichten: {cam.name}")
        self.cam, self.host, self.panel = cam, host, panel
        self.runner = _Runner(host)             # with the window: STOP and the one order guard its photo drives
        self.result: OverviewCalibration | None = None
        self.worst = None
        self.img: np.ndarray | None = None
        self.clicks: list[tuple[float, float]] = []
        self._early: dict[int, tuple] = {}      # clicked before their turn: mark number -> place
        self._order: list[int] = []             # the marks in the order of the clicks, for "back"
        doc = host.doc


        self.sample_height = float(getattr(doc, "thickness", 0.0) or 0.0)
        overviews = [c for c in (panel.store.cameras if panel is not None else []) if c.kind == "overview"]
        self.zone = "full" if len(overviews) < 2 else "left" if overviews[0] is cam else "right"
        size = None if self.zone != "full" else (doc.width * 0.8, doc.height * 0.8)
        self.marks = [tuple(map(float, t)) for t in
                      alignment_targets("auto", doc.width, doc.height, *(size or (None, None)), self.zone)]
        self.step = 0
        self._shot = None                   # the photo on its way
        self._stored = None
        self._burned = False
        self._previous = self._load_burnt()


        self.place_i = len(self.marks) if self._burned else 0
        self._placed: set[int] = set(range(self.place_i))       # confirmed spots; going back to one does not drop it
        self._spots_of = None                    # what the set marks were set with (burn_place.ground)
        self._why = ""                  # what speaks against this photo although its marks are set
        self._ask_seen = False
        self._traced: list | None = None    # the burnt marks driven to with the laser point: place or None each
        self._trace_of = None                    # what the first of them was found with (burn_place.ground)
        self._there = False                 # the head was sent to the next of them
        self._way = None                    # (ticket, x, y) of the drive to it, until the head stands again
        self._probe_ask = False
        self._probe_running = False
        self._probe_driver = None
        self._probe_reconnects = 0
        # (driver, report count at return). A failed order has no planner barrier: wait for a successful Home.
        self._probe_settle = None
        self._upright = True            # the front of the bed is thought to be at the bottom of the photo
        self._found = False             # the marks of this photo come from the search, not from clicks
        self._hand = False
        self.job = JobWatch(self)
        self.job.progress.connect(lambda pct: self.burn_state.setText(t("align.marks.burning", pct=pct)))
        self.job.ended.connect(self._burn_ended)

        outer = QVBoxLayout(self)
        self.STEP_NAMES = (self.STEP_NAMES[0], t("align.positions"), *self.STEP_NAMES[2:])
        self.steps = BigSteps(self.STEP_NAMES)
        outer.addWidget(self.steps)
        v = wizard_body(outer)
        self.step_text = NoticeLabel(kind="attention")
        self.step_text.setWordWrap(True)
        v.addWidget(self.step_text)




        self.scene = BedMap(doc.width, doc.height)
        self.scene.setEnabled(False)
        self.b_reuse = QPushButton(t("board.reuse"))
        self.b_reuse.setAutoDefault(False)
        self.b_reuse.clicked.connect(self._reuse_board)
        v.addWidget(self.b_reuse, 0, Qt.AlignLeft)
        self.scene.setMinimumHeight(260)
        v.addWidget(self.scene, 1)
        self.b_focus = FreshButton(t("align.focus.button"))
        self.b_focus.setToolTip(t("align.focus.tip"))
        self.b_focus.clicked.connect(self.focus_sample)
        # the height counts already: "Weiter" leads on, measuring once more is only offered
        self.b_refocus = FreshButton(t("align.focus.button"))
        self.b_refocus.setObjectName("ghost")
        self.b_refocus.setToolTip(t("align.focus.tip"))
        self.b_refocus.clicked.connect(self.focus_sample)
        v.addWidget(self.b_refocus, 0, Qt.AlignLeft)
        self.focus_state = NoticeLabel(kind="attention")
        self.focus_state.setWordWrap(True)
        v.addWidget(self.focus_state)

        self.probe_box = QWidget()
        pr = QHBoxLayout(self.probe_box)
        pr.setContentsMargins(0, 0, 0, 0)


        from .head_pad import HeadPad
        self._pad = HeadPad(host, self, fire=False, bed_map=False)
        self._pad.hide()
        self.probe_arrows = HeadArrows()
        self.probe_arrows.step.connect(self.step_head)
        self.probe_arrows.home.connect(self._home_clicked)
        pr.addWidget(self.probe_arrows)
        self.b_probe = FreshButton(t("align.probe.go"))
        self.b_probe.clicked.connect(self.probe_sample)

        self.b_probe_skip = QPushButton(t("align.probe.skip"))
        self.b_probe_skip.setObjectName("ghost")
        self.b_probe_skip.setAutoDefault(False)
        self.b_probe_skip.clicked.connect(self.skip_probe)
        manual = QVBoxLayout()
        manual.addWidget(self.b_probe_skip, 0, Qt.AlignLeft)
        manual_note = QLabel(t("align.manual.help"))
        manual_note.setWordWrap(True)
        manual_note.setMaximumWidth(360)
        manual.addWidget(manual_note)
        pr.addLayout(manual, 1)
        pr.addStretch(1)
        self.probe_box.setVisible(False)
        v.addWidget(self.probe_box)

        # step 2: the marks. The picture only shows roughly where the next one belongs; the head is driven with
        # the arrows, "Marke hier" remembers the spot. Nothing is driven by a click into the picture.
        self.page_burn = QWidget()
        bv = QVBoxLayout(self.page_burn)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(10)
        mid = QHBoxLayout()
        self.map = BedMap(doc.width, doc.height)
        self.map.marks, self.map.numbers = list(self.marks), numbers(self.marks)
        mid.addWidget(self.map, 1)
        side = QVBoxLayout()
        self.arrows = HeadArrows()
        self.arrows.width_box.setCurrentIndex(0)             # 50 mm: the spots lie far apart
        self.arrows.step.connect(self.step_head)
        self.arrows.home.connect(self._home_clicked)
        side.addWidget(self.arrows, 0, Qt.AlignHCenter)
        self.side_box = side
        self.b_fire = PointButton(host, side)
        self.dot_power, self.fire_note = self.b_fire.power, self.b_fire.note
        self.b_fire.clicked.connect(self.fire_dot)
        from .head_lens_anim import MarkExample
        self.mark_example = MarkExample()
        side.addWidget(self.mark_example, 0, Qt.AlignHCenter)
        side.addStretch(1)
        mid.addLayout(side)
        bv.addLayout(mid, 1)
        self.settings_title = QLabel(t("align.settings"))
        self.settings_title.setWordWrap(True)
        bv.addWidget(self.settings_title)
        self.values = BurnValues(host)
        bv.addWidget(self.values)
        self.b_home = FreshButton("Homefahrt")
        self.b_home.setToolTip("Der Kopf fährt in seine Ecke und weiß danach, wo er steht. Der Laser bleibt aus.")
        self.b_home.clicked.connect(self._home_clicked)
        self._homes = None                       # can this laser home? asked once ($22)
        self._without = False                   # the user goes on without a laser: pushes the head away by hand
        self.b_place = FreshButton("")
        self.b_place.clicked.connect(lambda: self.place_mark() if self._traced is None else self.trace_mark())
        self.b_leave = QPushButton(t("align.trace.skip"))      # this one cannot be found any more
        self.b_leave.clicked.connect(lambda: self._trace_next(None))
        self.b_burn = FreshButton("")
        self.b_burn.clicked.connect(self.burn)
        self.b_seen = FreshButton(t("align.marks.seen"))
        self.b_seen.clicked.connect(self.mark_seen)
        self.b_again = QPushButton(t("align.marks.again"))
        self.b_again.clicked.connect(self.mark_again)

        self.b_keep = QPushButton(t("align.mark.keep"))
        self.b_keep.clicked.connect(self.keep_mark)
        self.b_replace = QPushButton(t("align.marks.replace"))
        self.b_replace.setToolTip(t("align.reset.tip"))
        self.b_replace.clicked.connect(self.burn_anew)
        # does the height still count? The same question and the same two answers as for the crosses of the head camera
        self.b_z = FreshButton("")
        self.b_z.clicked.connect(self.z_run)
        self.b_z_same = QPushButton(t("z.same"))
        self.b_z_same.clicked.connect(self.z_confirm)
        self._z_back = self._z_hand = False     # measured from the page of the marks / focused by hand instead
        self._z_shown = ""
        brow = QHBoxLayout()
        for b in (self.b_z_same, self.b_again, self.b_leave, self.b_keep, self.b_replace):
            b.setAutoDefault(False)
            brow.addWidget(b)
        brow.addStretch(1)
        bv.addLayout(brow)
        self.burn_state = QLabel("")
        self.burn_state.setWordWrap(True)
        bv.addWidget(self.burn_state)
        self.map.blink(True)
        v.addWidget(self.page_burn, 1)

        # step 3: photo and marks / step 4: check (share the picture)
        self.page_photo = QWidget()
        row = QHBoxLayout(self.page_photo)
        row.setContentsMargins(0, 0, 0, 0)
        self.b_shot = FreshButton("Foto machen")
        self.b_shot.setIcon(icon("camera"))
        self.b_shot.clicked.connect(self.take_photo)
        self.b_without = QPushButton(t("align.link.without"))
        self.b_without.clicked.connect(self.without_laser)
        self.b_new_shot = FreshButton(t("align.photo.new"))     # beside "Weiter", when the photo is good; it may drive away
        self.b_new_shot.setIcon(icon("camera"))
        self.b_new_shot.clicked.connect(self.take_photo)
        # only when the automatic search failed: click the marks in the photo
        from .way_card import WayCard
        self.b_revert = WayCard("mouse", t("align.by_mouse"))
        self.b_revert.clicked.connect(self.revert_manual)
        self.b_laser = WayCard("laser", t("align.by_laser"))
        self.b_laser.clicked.connect(self.by_laser)
        self.b_right = QPushButton(t("align.board.right"))
        self.b_right.clicked.connect(self.board_is_right)
        self.b_skip = QPushButton("Marke fehlt")
        self.b_skip.setToolTip("Diese Marke ist nicht zu sehen: überspringen (mindestens 4 müssen gesetzt sein)")
        self.b_skip.clicked.connect(self.skip_mark)
        self.b_undo = QPushButton("Letzten Punkt zurück")
        self.b_undo.clicked.connect(self.undo)
        for w in (self.b_without, self.b_new_shot, self.b_right, self.b_revert, self.b_laser, self.b_skip, self.b_undo):
            w.setAutoDefault(False)
            row.addWidget(w)
        self.b_revert.setVisible(False)
        row.addStretch(1)
        self.info = QLabel("")
        self.info.setWordWrap(True)

        self.guide = QWidget()
        g = QHBoxLayout(self.guide)
        g.setContentsMargins(0, 0, 0, 0)
        self.where_map = BedMap(doc.width, doc.height)
        self.where_map.setMinimumSize(0, 0)
        self.where_map.setFixedSize(190, 130)
        self.where_map.setAttribute(Qt.WA_TransparentForMouseEvents)
        g.addWidget(self.where_map, 0, Qt.AlignTop)
        beside = QVBoxLayout()
        g.addLayout(beside, 1)
        self.now = NoticeLabel(kind="attention", px=16)
        beside.addWidget(self.now)
        beside.addWidget(self.info)             # first what happened, then the ways on
        self.photo_arrows = HeadArrows()        # connected, but not sent away by itself: out of the picture with these
        self.photo_arrows.width_box.setCurrentIndex(0)
        self.photo_arrows.step.connect(self.step_head)
        self.photo_arrows.home.connect(self._home_clicked)
        beside.addWidget(self.photo_arrows, 0, Qt.AlignLeft)
        beside.addWidget(self.page_photo)
        v.addWidget(self.guide)
        self.view = ClickView()
        self.view.clicked.connect(self.on_click)
        self.view.doubleClicked.connect(self.nudge)
        self.view.setMinimumSize(300, 180)
        v.addWidget(self.view, 1)
        self.zoom_hint = NoticeLabel(t("align.zoom"), kind="attention")
        self.zoom_hint.setWordWrap(True)
        beside.insertWidget(1, self.zoom_hint)
        self.res = QLabel("")
        self.res.setWordWrap(True)
        v.addWidget(self.res)
        self.filler = QWidget()                  # keeps the text at the top while no picture is shown
        v.addWidget(self.filler, 1)

        nav = QHBoxLayout()
        b_cancel = QPushButton("Abbrechen")
        b_cancel.clicked.connect(self.reject)
        self.b_back = QPushButton("Zurück")
        self.b_back.clicked.connect(self.go_back)
        self.b_next = FreshButton("Weiter")
        self.b_next.setDefault(True)
        self.b_next.clicked.connect(self.next_step)
        nav.addWidget(b_cancel)



        self.b_stop_own = stop_button(host)
        self.b_stop_own.pressed.disconnect()
        self.b_stop_own.pressed.connect(self._halt)
        self.b_stop_own.setToolTip(t("pad.stop.tip"))
        nav.addWidget(self.b_stop_own)
        nav.addStretch(1)
        nav.addWidget(self.b_back)
        self.main = MainButton(self, nav, [self.b_focus, self.b_probe, self.b_home, self.b_z, self.b_place, self.b_burn, self.b_seen, self.b_shot, self.b_next])
        outer.addLayout(nav)
        fit_resize(self, 1000, 760)
        self.head_timer = QTimer(self)
        self.head_timer.timeout.connect(self._show_head)
        self.head_timer.start(250)
        self._update_info()
        self.go(0)

    # ----------------------------------------------------------------- steps
    STEP_NAMES = ("Probestück", "Marken brennen", "Foto", "Prüfen")

    def step_ready(self) -> str:
        """Empty when "Weiter" may go on, else what is still missing."""
        if self.step == 0 and self._probe_ask:     # the question is open: its answer is the one way on
            return t("align.probe.open")
        if self.step == 0 and self._probe_running:  # the stylus measures: nobody reaches in or goes on now
            return t("align.focus.running")
        if self.step == 0 and self._probe_settle is not None:   # measured, the standstill is not confirmed yet
            return t("align.machine.moving")
        if self.step == 0 and self._can_probe() and not self._z_hand and self._z_task():
            return t("align.sample.probe")
        if self.step == 1 and self._traced is not None:
            return t("align.trace.first")
        if self.step == 1 and self.job.running:
            return "Die Marken werden noch gebrannt."
        if self.step == 1 and not self._burned:
            return t("align.marks.first")
        if self.step == 2 and self.result is None:
            return "Mache zuerst das Foto; AxolBeam muss die Marken darin gefunden haben."
        return ""

    def go(self, i: int):
        k = max(0, min(len(self.STEP_NAMES) - 1, i))
        if k < self.step and self._shot is not None:    # gone back: the photo on its way no longer counts
            self._shot = None
            self.runner.revoke()
        self.step = k
        self.steps.set_index(k)
        xs, ys = [m[0] for m in self.marks], [m[1] for m in self.marks]
        w, h = max(xs) - min(xs) + 20, max(ys) - min(ys) + 20
        probe = self._can_probe()
        cfg = getattr(getattr(self.host, "device", None), "focus_setup", {}) or {}
        method = cfg.get("method")
        hand = "align.sample.hand"
        if method in ("optical", "internal", "spacer", "fixed"):
            hand = "focus.at_fallback" if cfg.get("probe_available") else "focus.at_" + method
        elif method == "pending":
            hand = "guide.review_needed"
        busy = self._probe_running or self._probe_settle is not None
        self.probe_box.setVisible(k == 0 and self._probe_ask and not busy)
        self.focus_state.setVisible(k == 0 and bool(self.focus_state.text()))
        self.step_text.setText((
            "" if busy or self._probe_ask else t("align.sample", w=f"{w:.0f}", h=f"{h:.0f}")
            + ("" if self._probe_ask else " " + t("align.sample.probe" if probe and not self._z_hand else hand)),
            "",                                  # the marks: said by _refresh_step, it changes with every mark
            self._photo_text(self._need()) if k == 2 else "",
            "Liegen die blauen Kreuze auf den gebrannten Marken? Dann ist die Kamera ausgerichtet.")[k])
        self.scene.sample = (min(xs) - 10, min(ys) - 10, max(xs) + 10, max(ys) + 10, t("align.sample.label", w=f"{w:.0f}", h=f"{h:.0f}"))
        self.scene.setVisible(k == 0)
        self.b_reuse.setVisible(k == 0 and bool(self._previous) and not self._placed and not busy and not self._probe_ask)
        self.scene.update()
        self.page_burn.setVisible(k == 1)
        self.page_photo.setVisible(k == 2)
        for wdg in (self.info, self.res):
            wdg.setVisible(k >= 2)
        self.view.setVisible(k >= 2 and self.img is not None)
        self.filler.setVisible(k == 2 and self.img is None)
        if k == 3:
            self.validate()
        self._refresh_step()
        from PySide6.QtWidgets import QScrollArea
        area = self.findChild(QScrollArea)
        if area is not None:
            area.verticalScrollBar().setValue(0)

    def _photo_help(self):
        return t("align.zoom") + ("<br>" + t("align.correct") if self.clicks or self._early else "")

    def _photo_instruction(self, task):
        self.now.setText(f"{task}<br><span style='font-size:14px'>{self._photo_help()}</span>")

    def _refresh_step(self):
        hand = self._hand and self.img is not None
        self.b_right.setVisible(self.img is not None and bool(self._why))
        self.b_laser.setVisible(self.img is not None and (bool(self._why) or self.result is None)
                                and not self._pi_refuses())
        self.b_laser.plain(self.b_revert.isHidden())        # two cards to choose from, else one button among others
        asking = self.step == 2 and self.img is not None and (
            hand if len(self.clicks) < len(self.marks) else bool(self._gaps()))
        self.where_map.marks, self.where_map.numbers = list(self.marks), numbers(self.marks)
        self.where_map.blink(asking)
        self.where_map.setVisible(asking)
        self.zoom_hint.setText(self._photo_help())
        self.zoom_hint.setVisible(self.step == 2 and self.img is not None and not asking and self.result is None)
        self.now.setVisible(asking)
        self.b_skip.setVisible(hand)
        self.b_undo.setVisible(hand)
        self.b_shot.setText(t("align.photo.take" if self.img is None else "align.photo.new"))
        busy = self.job.running
        need = self._need_shown = self._need()
        self.b_new_shot.setVisible(self.result is not None and need not in ("link", "home"))
        self.b_without.setVisible(self.step == 2 and need == "link")
        self.photo_arrows.setVisible(need == "arrows" and self.result is None and not asking)
        self.photo_arrows.setEnabled(self._shot is None)
        off = need == "link"
        lost = need == "home"
        if self.step == 2:                      # with a good photo the marks have the word
            self.step_text.setText(self._photo_text(need) if self.result is None and (self.img is None or need) else "")
        self._homes_shown = self._homes
        self.b_home.setText("Noch einmal prüfen" if self._homes is None else
                            "Homefahrt" if self._homes else "Kopf steht in der Nullpunkt-Ecke …")
        self.b_home.setToolTip(HOMES_UNKNOWN if self._homes is None else
                               "Der Kopf fährt in seine Ecke und weiß danach, wo er steht. Der Laser bleibt aus."
                               if self._homes else "Dein Laser meldet keine Homefahrt. Schiebe den Kopf von Hand in die "
                                                   "Nullpunkt-Ecke und bestätige das.")
        if lost and self.step == 1 and self._homes is None:
            self.burn_state.setText(HOMES_UNKNOWN)
            self._unknown_shown = True
        elif getattr(self, "_unknown_shown", False):
            self._unknown_shown = False
            self.burn_state.setText("")
        home0 = False
        if self.step == 0:
            home0 = not busy and not self._probe_running and self._needs_home() and bool(self._homes)
            self.b_focus.setText(t("align.focus.home.button" if home0 else "align.focus.button"))
            self.b_focus.task = home0           # a press held over the change does neither
            if home0:
                self._probe_ask = False
                self.probe_box.setVisible(False)
                self.focus_state.setText(t("align.focus.home"))
                self.focus_state.setVisible(True)
        measure = self.step == 0 and self._can_probe() and not self._probe_ask and not self._probe_running \
            and self._probe_settle is None
        # the zero run or the focus is the next step; the run is free also while a stopped measuring settles
        first = home0 and self._can_probe() or measure and bool(self._z_task()) and not self._z_hand
        self.b_refocus.setVisible(measure and not first)
        n = len(self.marks)
        placing = self.place_i < n
        ask = self._ask_seen and not busy
        tracing = self._traced is not None
        free = not busy and not lost and not off
        pi = self.step == 1 and self._pi_refuses() and not self._burned
        if pi:
            self.burn_state.setText(t("align.marks.pi"))
        self.b_fire.refresh(free and not pi)
        for wdg in (self.b_burn, self.arrows, self.b_place):
            wdg.setEnabled(free and not pi)
        z = self._z_shown = self._z_due() if self.step == 1 else ""       # first the height, then marks or burning
        self.b_z.setText(t("z.measure" if z == "z" else "z.right"))
        self.b_z_same.setVisible(z == "z" and z_height.of(self.host).may_confirm())
        steer = (placing or tracing) and not z
        self.arrows.setVisible(steer)
        self.b_fire.setVisible(steer)
        self.mark_example.count, self.mark_example.current = n, self.place_i
        self.mark_example.setVisible(placing and n in (4, 8) and not z and not tracing and free and not pi)
        self.mark_example.update()
        self.b_fire.task = self.place_i
        self.b_place.setText(t("align.mark.here", n=min(self.place_i + 1, n), total=n))
        self.b_keep.setVisible(placing and self.place_i in self._placed and not z)
        self.b_keep.setText(t("align.mark.keep", n=self.place_i + 1))
        show_values = not (placing or z or self._burned or ask or busy or tracing)
        self.values.setVisible(show_values)
        self.settings_title.setVisible(show_values)
        self.b_burn.setText(t("align.marks.burn_all", n=n))
        self.b_again.setVisible(ask)
        self.b_replace.setVisible(self._burned and not busy and not ask)
        if self.step == 1:
            self.step_text.setText(self._link_text() if off else
                                   z_height.of(self.host).question(by_hand=self._z_hand, spots=bool(self._placed)) if z else
                                   t("align.marks.place", n=self.place_i + 1, total=n) if placing else
                                   t("align.marks.ask", n=n) if ask else
                                   t("align.stored" if self._stored else "align.marks.done") if self._burned else t("align.marks.ready", n=n))
        self.map.only_confirmed = not self._burned
        self.map.done = set(self._placed)
        self.map.selected = self.place_i if placing else -1
        self.map.update()
        self.b_leave.setVisible(self._traced is not None)
        if self._traced is not None and self.step == 1:
            if lost or off:                 # stopped or a new connection: nobody knows where the head stands
                self._there, self._way = False, None
            self._show_trace(free)
            if off:
                self.step_text.setText(self._link_text())
        self.b_back.setEnabled(self.step > 0 and not busy)
        self.b_next.setText("Fertig" if self.step == len(self.STEP_NAMES) - 1 else t("align.to_marks") if self.step == 0 else "Weiter")
        why = self.step_ready()
        self.b_next.setEnabled(not why)
        self.b_next.setToolTip(why)
        self.main.show(None if off and self.result is None else       # connected at the top right, one place for it
                       self.b_home if lost and self.result is None else
                       None if self.step == 1 and busy else
                       self.b_focus if first else
                       self.b_probe if self.step == 0 and self._probe_ask and not self._probe_running
                       and self._probe_settle is None else
                       self.b_z if z else
                       self.b_place if self.step == 1 and (tracing or placing) else
                       self.b_seen if self.step == 1 and ask else
                       self.b_burn if self.step == 1 and not self._burned else
                       self.b_shot if self.step == 2 and self.result is None else
                       None if why else self.b_next, self.step)

    def next_step(self):
        if self.step == len(self.STEP_NAMES) - 1:
            self.accept_if_ready()
            return
        if not self.step_ready():
            self.go(self.step + 1)

    def done(self, r):
        if self._probe_running:                 # closed while the stylus measures: the measuring ends with a STOP
            self._halt()
        self.head_timer.stop()
        self._quiet(closing=True)
        self._pad._timer.stop()
        self.runner.revoke()                    # a photo drive on its way: no way back after the window is gone
        if self.job.running:                    # closed while burning: laser off at once
            self.host.stop_job()
        self._fire_off()
        super().done(r)

    # ------------------------------------------------------------ driving to the marks
    def _head_on_bed(self):
        pos = self.host.head_position() if hasattr(self.host, "head_position") else None
        return self.host._to_ws(pos) if pos else None

    def _needs_home(self) -> bool:
        ""
        d = self.host.driver() if hasattr(self.host, "driver") else None
        if d is None or getattr(d, "homed", False):
            return False
        self._ask_homes(d)
        if self._homes is None:
            return True
        return self._homes or not getattr(d, "manual_zero", False)

    def _need(self) -> str:
        ""
        photo = self.step == 2
        if self.step not in (1, 2) or self.job.running or photo and self.panel is None:
            return ""
        d = self.host.driver() if hasattr(self.host, "driver") else None
        if d is None or getattr(d, "connected", True) is False:
            if photo and (self._without or not self._port() or not self.cam.park):
                return "hand"
            return "link" if self._port() and (photo or self._traced is not None or not self._burned) else ""
        if self._needs_home():
            return "home"
        return "arrows" if photo and not self.cam.park else ""      # this camera never sends the head away by itself

    def _port(self) -> str:
        """The laser that is chosen at the top right of the main window, "" when there is none."""
        spec = getattr(getattr(self.host, "laser", None), "spec", None)
        return str(spec() or "") if callable(spec) else ""

    def _link_text(self) -> str:
        if getattr(self.host, "_beam_unknown", False) is True:
            return t("hint.lost.beam")
        if getattr(self.host, "_link_gone", False) is True:
            return t("align.link.lost")
        dev = getattr(self.host, "device", None)
        homes = getattr(dev, "auto_home", False) is True and not getattr(dev, "no_limit_switches", False)
        return t("align.link.off") + (" " + t("align.link.homes") if homes else "")

    def _photo_text(self, need: str) -> str:
        return (self._link_text() if need == "link" else
                t("align.photo.hand") if need == "hand" else
                t("align.photo.arrows") if need == "arrows" else
                HOMES_UNKNOWN if need == "home" and self._homes is None else
                t("align.photo.home" if self._homes else "align.photo.corner") if need == "home" else
                t("align.stored") if self._stored else t("align.photo.drives"))

    def without_laser(self) -> None:
        self._without = True
        self._refresh_step()

    def _ask_homes(self, d, now: bool = False) -> None:
        """Can this laser home ($22)? Only a reported value counts, the same rule as in the driver. Not reported or
        not readable: stays unknown and is asked again (every few seconds, and with the button)."""
        if self._homes is not None or self.job.running or getattr(d, "busy", False):
            return
        if getattr(self, "_probe_running", False):



            return
        t = time.monotonic()
        if not now and t - getattr(self, "_homes_asked", -1e9) < 1.5:
            return
        self._homes_asked = t
        try:
            v = float(beside(d, d.settings)[22])
        except Exception:  # noqa: BLE001
            return
        if v in (0.0, 1.0):                 # exactly what the driver accepts; anything else stays unknown (R4)
            self._homes = v == 1.0

    def _home_clicked(self) -> None:
        if self._homes is None:             # asked again; still silent: say what to do
            d = self.host.driver() if hasattr(self.host, "driver") else None
            if d is not None:
                self._ask_homes(d, now=True)
            self._refresh_step()
            return                          # the button now says what the next click does: never home unasked
        if self._homes:
            self._pad.home()                    # one zero run, locked until it has ended, STOPP ends it hard
            return
        if os.environ.get("LASERWERK_NO_PROMPTS"):
            return
        from ..core import setup_wizard as sw
        if QMessageBox.question(self, "Kopf in die Nullpunkt-Ecke", sw.MANUAL_ZERO_QUESTION,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            d = self.host.driver()
            if d is not None:
                sw.confirm_manual_zero(d)
            self._refresh_step()

    def _show_head(self):
        if self.step == 0:
            self.scene.head = self._head_on_bed() if self._probe_ask else None
            self.scene.update()
            want = t("align.focus.home.button" if (not self.job.running and self._needs_home() and self._homes)
                     else "align.focus.button")
            if want != self.b_focus.text():
                self._refresh_step()
        if self.step == 1:
            self.spots_hold()
            if not self._trace_holds():
                self._refresh_step()
            self.map.head = self._head_on_bed()
            self.map.update()
            self._arrive()
        if self.step in (1, 2) and (self._need() != self._need_shown or self._z_due() != self._z_shown
                                    or self._homes is not getattr(self, "_homes_shown", self._homes)):
            self._refresh_step()
        if not self.b_home.isHidden():
            self.b_home.setEnabled(not self._pad._moving())     # grey while the zero run is on its way

    def halt(self) -> None:
        """The one halt of this window, also for a window that shows it inside (setup assistant): arrows and their
        orders, zero run, camera drive, burn, laser, Fire."""
        self._halt()

    def _halt(self) -> None:
        try:
            if hasattr(self.host, "fire_revoke"):
                self.host.fire_revoke()         # every STOP takes Fire back first
        except Exception:  # noqa: BLE001
            pass
        self._pad.halt()                        # a measuring ends with it; free again when its order came back
        self._halt_text()

    def _halt_text(self) -> None:
        """The word of the pad, until it has its final one ("stopped" only after the controller reported)."""
        self._pad.refresh()
        for lbl in (self.burn_state, self.focus_state):
            lbl.setText(self._pad.state.text())
        if getattr(self._pad, "_stop_sent", None) is not None and self.isVisible():
            QTimer.singleShot(300, self._halt_text)

    def _stands(self) -> bool:
        """The head stands and nothing is on its way: the rule of the shared pad."""
        return bool(self._pad.still())

    def _drive(self, x: float, y: float):
        """The order on its way and its place (ticket, x, y), or None: nothing went out."""
        if self.job.running or self._needs_home() or not self._stands():
            self._refresh_step()
            return None
        x = min(max(x, 0.0), self.host.doc.width)
        y = min(max(y, 0.0), self.host.doc.height)
        self._pad._order(None)
        tk = self.host.move_head(*self.host._to_machine((x, y)))
        if isinstance(tk, dict) and self._pad._wait is not None:
            self._pad._wait = (tk,) + self._pad._wait[1:]
        return tk, x, y

    def step_head(self, dx: float, dy: float) -> None:
        if not dx and not dy:
            self.burn_state.setText(t("pad.width.bad"))
            return
        pos = self._head_on_bed()
        if pos is None:
            self.burn_state.setText("Verbinde zuerst den Laser und mache eine Homefahrt.")
            return
        w, h = float(self.host.doc.width), float(self.host.doc.height)
        if not (-0.05 <= pos[0] <= w + 0.05 and -0.05 <= pos[1] <= h + 0.05):
            self.burn_state.setText(t("pad.outside"))      # as the pad: no long drive back out of a 1 mm step
            return
        # an axis that was not asked for stays exactly where it is
        self._drive(pos[0] + dx if dx else pos[0], pos[1] + dy if dy else pos[1])

    def fire_dot(self) -> None:
        if self.b_fire.stop_if_active():
            return
        if self.job.running or self._needs_home() or not hasattr(self.host, "fire") or not self._stands():
            self._refresh_step()
            return
        if hasattr(self.host, "fire_dot"):
            self.b_fire.start_point()

    def _fire_off(self) -> None:
        try:
            if hasattr(self.host, "fire"):
                self.host.fire(False)
        except Exception:  # noqa: BLE001
            pass

    def place_mark(self) -> None:
        """The current mark goes where the head stands now; then the next one."""
        pos, i = self._head_on_bed(), self.place_i
        if (pos is None or not 0 <= i < len(self.marks) or self.job.running or self._needs_home()
                or not self._stands() or self._pi_refuses() or not self.spots_hold() or self._z_task()):
            self._refresh_step()
            return
        edge = self.MARK_MM
        if not (edge <= pos[0] <= self.host.doc.width - edge and edge <= pos[1] <= self.host.doc.height - edge):
            self.burn_state.setText(t("align.mark.edge"))
            return
        if any(np.hypot(pos[0] - m[0], pos[1] - m[1]) < 4 * self.MARK_MM for j, m in enumerate(self.marks)
               if j in self._placed and j != i):
            self.burn_state.setText(t("align.mark.near"))
            return
        marks = list(self.marks)                # refused below, nothing of it may stay behind
        marks[i] = (round(float(pos[0]), 2), round(float(pos[1]), 2))
        if len(self._placed | {i}) == len(marks):
            xs, ys = [m[0] for m in marks], [m[1] for m in marks]
            if max(xs) - min(xs) < 60 or max(ys) - min(ys) < 60:      # all in one line: no picture can be fitted
                self.burn_state.setText(t("align.mark.spread"))
                return
        self.marks = marks
        self._placed.add(i)
        self.place_i = self._next_open()
        self._spots_of = self._ground()
        self.map.marks, self.map.numbers = list(self.marks), None        # set now, one after the other
        self._burned = False
        self._forget_burnt()
        self.burn_state.setText("")
        self._mode_changed()
        self._refresh_step()

    def spots_hold(self) -> bool:
        """False: the marks that are set and not burnt yet no longer count (burn_place), they are to be set again."""
        if not self._placed or self._burned or self._ask_seen or self.job.running:
            return True
        d = self.host.driver() if hasattr(self.host, "driver") else None
        if burn_place.holds(self._spots_of, self.host, d):
            return True
        self.drop_spots()
        return False

    def _ground(self):
        return burn_place.ground(self.host, self.host.driver() if hasattr(self.host, "driver") else None)

    def _from_first(self) -> None:
        """All marks are set again: now in the order of their numbers, also those of an older Laserwerk."""
        self.place_i, self._placed, self._spots_of = 0, set(), None
        self.marks = [m for _n, m in sorted(zip(numbers(self.marks), self.marks))]
        self.map.marks, self.map.numbers = list(self.marks), None

    def drop_spots(self) -> None:
        self._from_first()
        self._ask_seen = False
        self._mode_changed()
        self._refresh_step()
        self.burn_state.setText(t("align.marks.dropped"))

    def _z_task(self) -> str:
        if self.step not in (0, 1) or self._burned or self._ask_seen or self.job.running:
            return ""
        return z_height.task(self.host, self.host.driver() if hasattr(self.host, "driver") else None,
                             by_hand=self._z_hand)

    def _z_due(self) -> str:
        """The height is asked for last: first the connection and the zero run."""
        return "" if self._need() in ("link", "home") or self._pi_refuses() else self._z_task()

    def z_run(self) -> None:
        """The one button while the height does not count. It does only what it says."""
        task = self._z_task()
        if task != self._z_shown or self._needs_home():
            self._refresh_step()
        elif task == "z_word":
            self.z_confirm()
        elif task == "z" and self._stands():
            self._z_back = True                 # the question with the arrows, as after "Fokus einstellen"; no drive
            self._probe_ask = True
            self.focus_state.setText(t("align.probe.ask"))
            self.go(0)

    def z_confirm(self) -> None:
        if self._z_shown:
            z_height.of(self.host).confirm(self._z_hand)
        self._refresh_step()

    def _pi_refuses(self) -> bool:
        return burn_place.over_pi(self.host.driver() if hasattr(self.host, "driver") else None)

    # ------------------------------------------------------------ the burnt marks, found again with the laser point
    TRACE_MIN = 3

    def by_laser(self) -> None:
        ""
        if self.job.running or not self._burned:
            return
        self._traced, self._there, self._way = [], False, None
        self.arrows.width_box.setCurrentIndex(2)          # 1 mm: only the last bit
        self.go(1)

    def _trace_holds(self) -> bool:
        """False: the places found so far no longer count (STOP, zero run, new connection), it begins once more."""
        if self._traced is None:
            return True
        if not self._there and not any(p is not None for p in self._traced):
            self._trace_of = self._ground()     # nothing found yet
            return True
        if burn_place.holds(self._trace_of, self.host, self.host.driver() if hasattr(self.host, "driver") else None):
            return True
        self._fire_off()
        self._traced, self._there, self._way = [], False, None
        self.burn_state.setText(t("align.trace.dropped"))
        return False

    def _quiet(self, closing: bool = False) -> None:
        """The page or the mark is left: the own drive ends, a laser point that shines or is still to come goes off. A
        zero run ends only with the window. The own jog cancel loses no place: what counted before it still counts (a
        reset would show up as a restart afterwards)."""
        self._fire_off()
        if self._pad._homing and not closing:
            return
        d = self.host.driver() if hasattr(self.host, "driver") else None
        kept = [k for k in ("_spots_of", "_trace_of") if burn_place.holds(getattr(self, k), self.host, d)]
        self._pad.end_own()
        for k in kept:
            setattr(self, k, self._ground())

    def _show_trace(self, free: bool) -> None:
        k, n = len(self._traced), len(self.marks)
        nr = numbers(self.marks)[min(k, n - 1)]
        for w in (self.b_again, self.b_keep, self.b_replace, self.values):
            w.hide()
        self.b_leave.setEnabled(free and self._way is None)
        self.b_place.setEnabled(free and self._way is None)
        self.b_place.setText(t("align.trace.hit" if self._there else "align.trace.go", n=nr, total=n))
        self.step_text.setText(t("align.trace.adjust" if self._there else "align.trace", n=nr))
        self.map.marks = HB.lie_now(self.marks, self._traced)
        self.map.done, self.map.selected = set(range(k)), k
        self.map.update()

    def trace_mark(self) -> None:
        """The one button: drive to the next mark, then: the laser point lies on it."""
        if self.job.running or self._needs_home() or not self._stands():
            self._refresh_step()
            return
        if not self._trace_holds():
            self._refresh_step()
            return
        if self._way is not None:
            return
        self.burn_state.setText("")
        if self._there:
            pos = self._head_on_bed()
            if pos is not None:
                self._trace_next((round(float(pos[0]), 2), round(float(pos[1]), 2)))
            return
        self._way = self._drive(*HB.lie_now(self.marks, self._traced)[len(self._traced)])
        self._refresh_step()

    def _arrive(self) -> None:
        """The head stands again: at the mark only when the drive was carried out and it stands there. Refused, stopped
        or ended elsewhere, the button offers the drive once more."""
        if self._way is None or not self._stands():
            return
        (tk, x, y), self._way, pos = self._way, None, self._head_on_bed()
        self._there = bool(pos is not None and np.hypot(pos[0] - x, pos[1] - y) < 0.3
                           and (not isinstance(tk, dict) or tk.get("ok")))
        self.burn_state.setText("" if self._there else t("align.trace.missed", n=numbers(self.marks)[len(self._traced)]))
        self._refresh_step()

    def _trace_next(self, place) -> None:
        self._fire_off()                        # for the mark before: it shines at no other one
        if not self._trace_holds():
            self._refresh_step()
            return
        found = [p for p in self._traced + [place] if p is not None]
        if len(self._traced) + 1 == len(self.marks) and len(found) < self.TRACE_MIN:
            self.burn_state.setText(t("align.trace.few", n=self.TRACE_MIN))
            return
        self._traced.append(place)
        self._there, self._way = False, None
        if len(self._traced) == len(self.marks):
            self.marks = HB.lie_now(self.marks, self._traced)
            self.host.burnt_marks, self.host.burnt_board = list(self.marks), None   # the first photo shows them elsewhere
            burnt_marks.save(self.marks, self._frame(), board_key(self.cam), profile=burnt_marks.owner(self.host))
            self._trace_end()
            return
        self._refresh_step()

    def _trace_back(self) -> None:
        if not self._there and self._traced:
            self._traced.pop()
        self._there, self._way = False, None
        self._refresh_step()

    def _trace_end(self) -> None:
        """Back to the photo: with the places found, or, left before the last one, with those it had."""
        self._traced, self._there, self._way = None, False, None
        self.map.marks = list(self.marks)
        self._no_photo()                    # the head has driven since: a new one
        self.info.setText("")
        self.go(2)

    def _next_open(self) -> int:
        return next((k for k in range(len(self.marks)) if k not in self._placed), len(self.marks))

    def keep_mark(self) -> None:
        """Gone back to a spot that is fine as it is."""
        if not self.job.running and self.place_i in self._placed:
            self.place_i = self._next_open()
            self.burn_state.setText("")
            self._refresh_step()

    def go_back(self) -> None:
        """One step back: among the marks to the one before, from the first one to the page before."""
        if self.job.running:
            return
        self._quiet()
        if self._traced is not None:
            self._trace_back() if self._traced or self._there else self._trace_end()
        elif self.step == 1 and not self._burned and not self._ask_seen and self.place_i > 0:
            self.place_i -= 1
            self.burn_state.setText("")
            self._refresh_step()
        else:
            self.go(self.step - 1)

    def burn_anew(self) -> None:
        ""
        if self.job.running:
            return
        self._from_first()
        self._burned = self._ask_seen = False
        self._forget_burnt()
        self.burn_state.setText("")
        self._mode_changed()
        self._refresh_step()

    # --------------------------------------------------------------- pattern
    def _mode_changed(self, *_):
        self.clicks = []
        self._early, self._order = {}, []
        self.result = None
        self._update_info()

    def targets(self):
        return list(self.marks)

    def pattern_shapes(self, layer: int) -> list[Shape]:
        return marks_shapes(self.marks, layer)

    def burn(self) -> bool:
        """Burn all marks in one go through the normal start of the window (work area, power cap, its safety
        question). Only possible when every spot was confirmed."""
        if self.job.running or not hasattr(self.host, "burn_shapes") or self._needs_home():
            return False
        if not self.marks or self._placed != set(range(len(self.marks))) or self._burned:
            return False
        if self.place_i < len(self.marks) or not self._stands() or self._pi_refuses():
            return False
        self._ask_seen = False                  # also burnt once already: the same places, or none
        if not self.spots_hold() or self._z_task():     # the height went away: the page asks for it again
            self._refresh_step()
            return False
        speed, power = self.values.values()
        if self.host.burn_shapes(self.pattern_shapes(0), speed, power, "start") is not True:
            self.burn_state.setText("Es wurde nichts gebrannt.")
            return False
        self._burned = False
        self._ask_seen = False
        self._forget_burnt()
        self.job.start(self.host.driver())
        self._refresh_step()
        return True

    def _burn_ended(self, ok: bool) -> None:
        """Burnt to the end: ask once whether all marks can be seen. Only "yes" opens the next step."""
        self._ask_seen = ok
        self.burn_state.setText("")
        if not ok:                              # half burnt: set them on a free place
            self.drop_spots()
            self.burn_state.setText(t("align.marks.broken"))
        if ok:
            self._first_look()
        self._refresh_step()

    def _first_look(self) -> None:
        """The board as it was burnt: one picture at once, by itself and without any drive (the head may cover a mark).
        Later photos are compared with it - a board pushed since then cannot be seen by the head camera (head_board).
        Without this photo there is no board: a later one could show it pushed already."""
        from ..camera.detect import find_crosses
        from .head_board_ui import host_frame
        marks = list(self.marks)
        board = self.host.burnt_board = BurntBoard(marks, host_frame(self.host), board_key(self.cam))
        source, turn = self.cam.source, geometry_only(self.cam.settings)
        warmup = int(self.cam.settings.get("warmup", 3))

        def look():
            img = apply_image_settings(frame_from_feed(source, warmup), turn)
            return find_crosses(img, np.array(marks, float)), (img.shape[1], img.shape[0])

        def got(res, err):
            if (err or res[0] is None or not board.first(*res)) and self.host.burnt_board is board:
                self.host.burnt_board = None
        self.runner.run(look, got)

    def _board(self) -> BurntBoard | None:
        """The board these marks were burnt on in this run of the program, seen by this camera."""
        b = getattr(self.host, "burnt_board", None)
        return b if b is not None and b.camera == board_key(self.cam) and b.marks == list(self.marks) else None

    def _frame(self) -> tuple | None:
        from .head_board_ui import host_frame
        try:
            return host_frame(self.host)
        except AttributeError:                  # no device yet
            return None

    def _load_burnt(self) -> list | None:
        return burnt_marks.load(self._frame(), board_key(self.cam), len(self.marks),
                                (self.host.doc.width, self.host.doc.height), profile=burnt_marks.owner(self.host))

    def _reuse_board(self):
        if not self._previous or self._placed or self._probe_ask or self._probe_running or self.step != 0:
            return
        if self._previous != self._load_burnt():
            self.b_reuse.hide()
            return
        self._stored = self._previous
        self.marks = list(self._stored)
        self.map.marks, self.map.numbers = list(self.marks), numbers(self.marks)
        self._placed = set(range(len(self.marks)))
        self.place_i = len(self.marks)
        self._burned = True
        self.go(1)

    def _forget_burnt(self) -> None:
        """Other spots, or a new burning: what was burnt before counts no more."""
        self.host.burnt_marks = self.host.burnt_board = None
        self._stored = self._previous = None
        burnt_marks.forget()

    def mark_seen(self) -> None:
        if not self._ask_seen:
            return
        self._ask_seen = False
        self._burned = True
        self.host.burnt_marks = list(self.marks)
        burnt_marks.save(self.marks, self._frame(), board_key(self.cam), profile=burnt_marks.owner(self.host))
        self._refresh_step()
        self.go(2)

    def mark_again(self) -> None:
        """Not all visible: the same spots once more, after the user changed power or speed."""
        self._ask_seen = False
        self._refresh_step()
        self.burn_state.setText(t("align.marks.weak"))


    # ----------------------------------------------------------------- focus on the sample
    def _can_probe(self) -> bool:
        """A Z motor with the probe needle: Laserwerk can set the focus on the sample itself."""
        return z_height.can_probe(self.host)

    def focus_sample(self) -> None:
        """Show the positioning arrows. The user chooses the probe position."""
        if self._probe_running:                 # one measuring at a time; STOP is the way out
            return
        d = self.host.driver() if hasattr(self.host, "driver") else None
        if d is None or self.job.running or getattr(d, "busy", False):
            self.focus_state.setText(t("align.focus.offline"))
            self.focus_state.setVisible(True)
            return
        if self._needs_home():
            # e.g. after an emergency stop: the button of this step says "Homefahrt" and does exactly that
            self.focus_state.setText(t("align.focus.home"))
            self.focus_state.setVisible(True)
            if self._homes and self.b_focus.text() == t("align.focus.home.button"):
                self._pad.home()                # the one zero run with its lock
            self._refresh_step()
            return
        if self._probe_settle is not None or self.b_focus.text() == t("align.focus.home.button"):
            self._refresh_step()                # a Home click never turns into a drive to the sample
            return
        if not self._can_probe():
            return
        self._probe_ask = True
        self.focus_state.setText(t("align.probe.ask"))
        self.go(0)

    def _idle(self) -> bool:
        ""
        d = self.host.driver() if hasattr(self.host, "driver") else None
        st = str(getattr(getattr(d, "status", None), "state", "") or "")
        return d is not None and not getattr(d, "busy", False) and st.startswith("Idle") and self._stands()

    def skip_probe(self) -> None:
        """No probing: focus by hand with the spacer, then "Weiter" as without a stylus. Only at a confirmed
        standstill; else it says that the machine can still move."""
        if self._probe_running or self._probe_settle is not None:   # measuring, or its standstill not confirmed
            return
        if not self._idle():
            d = self.host.driver() if hasattr(self.host, "driver") else None
            self.focus_state.setText(t("align.machine.moving" if d is not None else "align.machine.unknown"))
            return
        self._probe_ask = self._z_back = False
        self._z_hand = True
        self.focus_state.setText(t("align.probe.skipped"))
        self.go(0)

    def probe_sample(self) -> None:
        """The user saw the probe over the sample: now it goes down (no beam, so no burn question)."""
        if self._probe_running or self._probe_settle is not None:
            return
        d = self.host.driver() if hasattr(self.host, "driver") else None
        if d is None or self.job.running or getattr(d, "busy", False) or self._needs_home():
            self.focus_state.setText(t("align.focus.offline" if d is None else "align.focus.home"))
            return
        if not self._stands():                  # still driving, or stopped a moment ago: not yet
            return
        self._probe_ask = self._z_hand = False
        self._probe_running = True
        self._probe_driver = d
        self._probe_reconnects = getattr(d, "reconnects", 0)
        self.focus_state.setText(t("align.focus.running"))
        self.go(0)
        # Only a refusal releases immediately. A started order reports its end, without a time limit.
        if not self.host.measure_reference(confirmed=True, done=self._probe_ended):
            self._probe_running = False
            self.focus_state.setText(t("align.focus.offline"))
            self.go(0)

    def _probe_ended(self, err=None) -> None:
        """The order returned. On failure, Idle alone cannot rule out a queued Z move."""
        try:
            self.isVisible()
        except RuntimeError:                    # the window is gone
            return
        d = self._probe_driver
        self._probe_settle = (d, getattr(d, "_status_seq", None) if err is None else None)
        self._home_at_end = self._pad.last_home
        self._probe_idle_seq = None
        self._probe_running = False
        self._after_probe()

    def _probe_stands(self, d) -> bool:
        """Two separate Idle observations after the order. The Pi can repeat a cached status."""
        _, seq0 = self._probe_settle
        if seq0 is None:
            home = self._pad.last_home
            if (not home or home is self._home_at_end or home["drv"] is not d or not home["done"]
                    or not home["ok"] or home["stops"] != d.stop_count):
                return False
            seq0 = home["seq"]
        seq = getattr(d, "_status_seq", None)
        if (seq is None or seq0 is None or seq <= seq0 or not self._idle()
                or seq != d._status_seq):
            self._probe_idle_seq = None
            return False
        if self._probe_idle_seq is None:
            self._probe_idle_seq = seq
        return seq > self._probe_idle_seq and seq >= seq0 + 2

    def _after_probe(self) -> None:
        try:
            if not self.isVisible():
                return
        except RuntimeError:
            return
        if self._probe_running or self._probe_settle is None:   # a new measuring began, or already released
            return
        d = self.host.driver() if hasattr(self.host, "driver") else None
        if (d is None or d is not self._probe_settle[0] or getattr(d, "reconnects", 0) != self._probe_reconnects
                or not getattr(d, "link_ok", True) or not getattr(d, "laser_ok", True)):
            # Another connection cannot confirm the old order. Close this dialog to start over.
            self._probe_settle = (None, None)
            self.go(0)
            self.focus_state.setText(t("align.probe.interrupted"))
            self.focus_state.setVisible(True)
            return
        if self._probe_stands(d):
            self._probe_settle = None
            back, self._z_back = self._z_back and getattr(self.host, "z_reference", None) is not None, False
            self.focus_state.setText(t("align.focus.done" if getattr(self.host, "z_reference", None) is not None
                                       else "align.focus.failed"))
            self.go(1 if back else 0)
            return
        # No confirmed standstill yet. Home remains available after an alarm.
        if str(getattr(getattr(d, "status", None), "state", "") or "").startswith("Alarm"):
            self.focus_state.setText(t("align.focus.home"))        # after a STOP with reset: first the zero run
        elif self._probe_settle[1] is None:
            self.focus_state.setText(t("align.probe.interrupted"))
        else:
            self.focus_state.setText(t("align.machine.moving"))
        self.go(0)
        QTimer.singleShot(300, self._after_probe)

    # ----------------------------------------------------------------- photo
    def take_photo(self):
        need = self._need()
        if need in ("link", "home") or need == "arrows" and not self._stands():      # the head would stand in the picture
            self._refresh_step()
            return
        self._no_photo()                        # the old one, and what was measured in it, counts no more
        self.info.setText("Foto wird gemacht …")
        shot = self._shot = object()

        def got(img, err):
            if self._shot is shot:          # else: gone back meanwhile, or a newer photo is on its way
                self._shot = None
                self._got_photo(img, err)
        if self.panel is not None:
            self.runner.run(lambda: self.panel.main_photo(self.cam), got, Consent(self.host, self))
        else:
            self.runner.run(lambda: frame_from_feed(self.cam.source), got)

    def _no_photo(self) -> None:
        self.img = None
        self.clicks = []
        self._early, self._order = {}, []
        self._hand = False
        self._no_result()
        self.view.set_marks([], [])
        self.view.setVisible(False)
        self.filler.setVisible(self.step == 2)
        self.b_revert.setVisible(False)
        self._refresh_step()

    def _no_result(self) -> None:
        self._why = ""
        self.result = self.worst = None
        self.res.setText("")
        self.res.setToolTip("")

    def _got_photo(self, img, err):
        if err:
            self._no_photo()
            QMessageBox.warning(self, "Kamera", str(err))
            self.info.setText(f"Kein Foto: {err}")
            return
        # the overlay turns every photo by Rotate/Mirror before the alignment is used, so the marks
        # are found / clicked on the turned photo as well
        img = apply_image_settings(img, geometry_only(self.cam.settings))
        self.img = img
        self.clicks = []
        self._early, self._order = {}, []
        self._no_result()
        self.view.set_image(array_to_qimage(img))
        self.view.setVisible(True)
        self.filler.setVisible(False)
        self._hand = False
        if self.step != 2:
            self._burned = True              # a photo of the marks: the pattern is there
            self.go(2)
        self._update_info()
        self.auto_find()
        self._refresh_step()

    def auto_find(self):
        if self.img is None:
            return
        from ..camera.detect import find_crosses
        info = {}
        self.last_info = info
        try:
            found = find_crosses(self.img, np.array(self.targets(), float), info=info)
        except Exception as e:
            found = None
            info.setdefault("why", f"Suche fehlgeschlagen: {e}")
            info.setdefault("reason", "error")
        board = self._board()
        if board is not None and found is not None:     # does it still lie as burnt? Else nothing of this photo may count,
            board.compare(found, (self.img.shape[1], self.img.shape[0]))        # also when it gives no alignment itself
        if found is None or info.get("reason") == "line":
            if found is not None and board is not None and board.suspect:
                self._why = self._pushed(board)
            self.info.setText(self._why or self.failure_text(info) + "\n\n" + t("align.photo.retry"))
            self.b_revert.setVisible(True)
            return
        self.b_revert.setVisible(False)
        self.clicks = [tuple(map(float, p)) for p in found]
        self._found = True
        self._update_info()
        self.compute()
        self.b_revert.setVisible(self.result is None)       # too far off: the hand is the way on
        lacks = self._gaps()
        msg = f"{len(self.clicks) - len(lacks)} von {len(self.clicks)} Marken gefunden"
        if lacks:
            msg += f" (nicht gefunden: {self._missing()})"
        msg += ". "
        if self.result is not None and lacks:
            msg += t("align.gaps") + " "
        if info.get("legacy_key"):
            msg += ("Altes Muster erkannt (Kennmarke auf der Diagonale): "
                    "eine Spiegelung lässt sich damit nicht sicher prüfen, Nummern bitte kontrollieren. "
                    "Besser: Muster neu brennen. ")
        if info.get("rotation"):
            msg += (f"Die Kamera ist um {info['rotation']}° gedreht; die Nummern folgen der Kennmarke an Marke 1. "
                    "Besser: in den Kamera-Einstellungen „Rotate“ passend stellen und neu fotografieren "
                    "(die Linsenkalibrierung rechnet AxolBeam dabei selbst um). ")
        elif not info.get("key_seen") and not self._own_layout(info):
            msg += "Kennmarke an Marke 1 nicht gesehen: Lage nicht geprüft, Nummern bitte selbst prüfen. "
        self.info.setText(self._why or msg + ("Dann „Weiter“." if self.result and not lacks else ""))

    def _own_layout(self, info: dict) -> bool:
        """Marks set by hand lie in no regular grid: with six or more of them found, only one numbering fits the
        picture at all (a turned or mirrored one would not), so the little key next to mark 1 is not needed -
        and its place can fall onto another mark. No warning about it then."""
        xs = {round(m[0], 0) for m in self.marks}
        ys = {round(m[1], 0) for m in self.marks}
        return (len(xs) > 3 or len(ys) > 3) and int(info.get("found") or 0) >= 6

    @staticmethod
    def failure_text(info: dict) -> str:
        """Why the automatic search gave up, in words that fit the reason."""
        why = info.get("why", "")
        reason = info.get("reason")
        n = info.get("candidates")
        if reason == "mirrored":
            return ("Das Foto ist offenbar gespiegelt: die Kennmarke an Marke 1 liegt spiegelverkehrt. "
                    "In den Kamera-Einstellungen „Mirror“ umschalten und neu fotografieren.")
        if reason == "few":
            return t("align.marks.few", n=int(n or 0))
        if reason == "line":
            return t("align.marks.line")
        if reason == "uncertain":
            return ("Nur 4 Marken gefunden und die Kennmarke an Marke 1 nicht gesehen: die Lage ist nicht "
                    "eindeutig. Mehr Marken ins Bild bringen oder von Hand anklicken.")
        if reason == "ambiguous":
            return ("Marken nicht eindeutig: verschiedene Passmarken passen gleich gut (z. B. ein altes Muster "
                    "daneben). Auf frischer Fläche neu brennen oder von Hand anklicken.")
        if reason == "nofit":
            return (f"Die {n} gefundenen Passmarken ergeben kein stimmiges Muster ({why}). "
                    if n is not None else f"Kein stimmiges Muster ({why}). ") + \
                "Ist das ganze Muster im Bild? Ein kleines Muster (unter etwa 12 % der kurzen Bildseite) " \
                "wird nicht gefunden: größer brennen oder die Kamera näher stellen."
        if why:
            return f"Marken nicht gefunden: {why}."
        return "Marken nicht gefunden."

    def revert_manual(self):
        """Keep the burned automatic pattern, click its marks by hand."""
        self.clicks = []
        self._early, self._order = {}, []
        self._no_result()
        self.b_revert.setVisible(False)
        self._hand = True
        self._update_info()
        self._refresh_step()

    def on_click(self, x, y):
        if self.img is None:
            return
        if len(self.clicks) >= len(self.targets()):
            i = self._gap_at(x, y) if self.step != 3 else None      # (3: the straightened picture) one that is still missing; the others stay as they were found
            if i is not None:
                self.clicks[i] = (float(x), float(y))
                self._update_info()
                self._all_set()
            return
        i = self._which(x, y)
        if i is not None:
            self._set_mark(i, (float(x), float(y)))

    def _set_mark(self, i: int, place: tuple) -> None:
        """self.clicks holds the marks from the first one on without a hole; one clicked before its turn waits beside it."""
        self._found = False
        self._early[i] = place
        self._order.append(i)
        while len(self.clicks) in self._early:
            self.clicks.append(self._early.pop(len(self.clicks)))
        self._update_info()
        if len(self.clicks) == len(self.targets()):
            self._all_set()

    def _which(self, x, y) -> int | None:
        ""
        n = len(self.clicks)
        at, sure = self._on_bed(x, y)
        if at is None:
            return n
        far = [float(np.hypot(at[0] - m[0], at[1] - m[1])) for m in self.marks]
        near = 1.5 * self.MARK_MM
        i = min(range(len(far)), key=far.__getitem__)
        done = i < n or i in self._early
        if done and sure and far[i] <= near:
            self.info.setText(t("align.click.done", n=numbers(self.marks)[i]))
            return None
        i = min((k for k in range(n, len(far)) if k not in self._early), key=far.__getitem__)
        if i == n or sure and far[i] <= near:
            return i
        if os.environ.get("LASERWERK_NO_PROMPTS"):
            return n
        box = QMessageBox(self)
        box.setWindowTitle(t("align.which.title"))
        box.setText(t("align.which"))
        names = {box.addButton(self._named(k), QMessageBox.AcceptRole): k for k in (i, n)}
        box.setEscapeButton(box.addButton(QMessageBox.Cancel))
        box.exec()
        k = names.get(box.clickedButton())
        if k == n:
            self._upright = False               # the picture shows the bed another way round than thought
        return k

    def _on_bed(self, x, y):
        """(place on the bed, sure) of a point in the photo. Not sure: from two or three clicks, from the last alignment of
        this camera, or as if the front of the bed were at the bottom of the photo. (None, False): nothing is known."""
        p, size = np.array([[x, y]], float), (self.img.shape[1], self.img.shape[0])
        fit = self._so_far()
        if fit is not None:
            return fit.raw_to_bed(p)[0], True
        px, bed = self._pairs()
        if len(px) >= 2 and np.ptp(bed, axis=0).max() > 60:        # turned, moved, scaled; y runs down in the photo
            w, z = px[:, 0] - 1j * px[:, 1], bed[:, 0] + 1j * bed[:, 1]
            k = np.vdot(w - w.mean(), z - z.mean()) / np.vdot(w - w.mean(), w - w.mean())
            q = z.mean() + k * (x - 1j * y - w.mean())
            off = np.abs(z.mean() + k * (w - w.mean()) - z).max()       # three that agree and are not in one line
            wide = len(px) >= 3 and np.linalg.svd(bed - bed.mean(0), compute_uv=False)[1] > 60
            return np.array([q.real, q.imag]), bool(wide and off <= self.MARK_MM)
        if not self._upright:
            return None, False
        old = self.panel.calibration(self.cam) if self.panel is not None and self.cam.alignments else None
        if old is not None and abs(2 * old.C[0] - size[0]) < 2 and abs(2 * old.C[1] - size[1]) < 2:
            return old.raw_to_bed(p)[0], False
        W, H = float(self.host.doc.width), float(self.host.doc.height)
        s = max(W / size[0], H / size[1])
        return np.array([W / 2 + (x - size[0] / 2) * s, H / 2 - (y - size[1] / 2) * s]), False

    def _named(self, i: int) -> str:
        return t("align.mark.named", n=numbers(self.marks)[i], where=self._where(i))

    def _where(self, i: int) -> str:
        """"vorne links": where mark i lies among the marks."""
        def third(k):
            v = [m[k] for m in self.marks]
            u = (self.marks[i][k] - min(v)) / max(1e-6, max(v) - min(v))
            return 0 if u < 1 / 3 else 1 if u <= 2 / 3 else 2
        return t("align.where." + "fmb"[third(1)] + "lmr"[third(0)])

    def _gaps(self) -> list[int]:
        """The marks that are not set although the search, or the user, is through with all of them."""
        return [i for i, p in enumerate(self.clicks) if p[0] != p[0]]

    def _missing(self) -> str:
        """All marks that are still missing, with the numbers shown."""
        nr = numbers(self.marks)
        return ", ".join(map(str, sorted(nr[i] for i in self._gaps())))

    def _so_far(self) -> OverviewCalibration | None:
        """Picture to bed from the marks set in this photo, else from the photo right after the burning."""
        from ..camera.detect import spread_out
        size = (self.img.shape[1], self.img.shape[0])
        sets = [self._pairs()]
        board = self._board()
        if board is not None and board.px is not None and tuple(board.size) == size:
            px, bed = np.array(board.px, float), np.array(self.marks, float)
            ok = np.isfinite(px).all(1)
            sets.append((px[ok], bed[ok]))
        for pts, bed in sets:
            if len(pts) >= 4 and spread_out(bed):
                return OverviewCalibration.fit(pts, bed, size)
        return None

    def _expected(self, i: int) -> tuple | None:
        fit = self._so_far()
        return None if fit is None else tuple(fit.bed_to_raw(np.array([self.marks[i]], float))[0])

    def _gap_at(self, x, y) -> int | None:
        """The missing mark that belongs to a click there: the one whose burnt place is near. None: a click beside."""
        gaps, fit = self._gaps(), self._so_far()
        if not gaps or fit is None:                     # no picture of the bed yet: in their order
            return gaps[0] if gaps else None
        at = fit.raw_to_bed(np.array([[x, y]], float))[0]
        i = min(gaps, key=lambda k: np.hypot(*(at - self.marks[k])))
        return i if np.hypot(*(at - self.marks[i])) <= 1.5 * self.MARK_MM else None

    def board_is_right(self) -> None:
        """The user sees that the board lies as it was burnt: no comparison any more, the 2 mm of compute() still hold."""
        board = self._board()
        if board is not None:
            board.trust()
        burnt_marks.by_word()
        if len(self.clicks) == len(self.targets()):
            self._all_set()
        else:
            self.auto_find()
            self._refresh_step()

    def nudge(self, x, y):
        """Double click: move the nearest set mark to this point and recompute."""
        some = {k: p for k, p in {**dict(enumerate(self.clicks)), **self._early}.items() if p[0] == p[0]}
        if not some:
            return
        i = min(some, key=lambda k: (some[k][0] - x) ** 2 + (some[k][1] - y) ** 2)
        (self._early if i in self._early else self.clicks)[i] = (float(x), float(y))
        self._found = False
        self._no_result()
        self._update_info()
        if len(self.clicks) == len(self.targets()):
            self._all_set()

    def skip_mark(self):
        if self.img is None or len(self.clicks) >= len(self.targets()):
            return
        self._set_mark(len(self.clicks), (float("nan"), float("nan")))

    def undo(self):
        """The last click, whichever mark it was."""
        if self.clicks or self._early:
            i = self._order.pop() if self._order else len(self.clicks) - 1
            if i < len(self.clicks):            # those behind it wait for it again
                self._early.update({k: p for k, p in enumerate(self.clicks) if k > i})
                del self.clicks[i:]
            self._early.pop(i, None)
            self._no_result()
            self._update_info()
            self._refresh_step()

    def _pairs(self):
        """(image points, bed points) of the marks that are set (skipped ones left out)."""
        some = {**dict(enumerate(self.clicks)), **self._early}
        t = np.array([self.targets()[i] for i in some], float).reshape(-1, 2)
        c = np.array(list(some.values()), float).reshape(-1, 2)
        ok = ~np.isnan(c[:, 0])
        return c[ok], t[ok]

    def _update_info(self):
        marks = self.targets()
        nr = numbers(self.marks)
        shown = [(p, str(nr[i])) for i, p in sorted({**dict(enumerate(self.clicks)), **self._early}.items()) if p[0] == p[0]]
        self.view.set_marks([p for p, _ in shown], [lab for _, lab in shown])
        if self.img is None:
            return
        # where the marks still to click should be: other crosses may lie close by
        todo = sorted(self._gaps(), key=nr.__getitem__) or ([len(self.clicks)] if len(self.clicks) < len(marks) else [])
        r = self.img.shape[1] / 60
        ring = [(r * math.cos(a), r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 33)]
        at = [(str(nr[i]), p) for i, p in ((i, self._expected(i)) for i in todo) if p is not None]
        self.view.draw_polylines([[(p[0] + x, p[1] + y) for x, y in ring] for _, p in at],
                                 labels=[(lab, p[0] + 1.3 * r, p[1]) for lab, p in at], width=3)
        n = len(self.clicks)
        self.where_map.selected = todo[0] if todo else -1
        self.where_map.done = set(range(len(marks))) - set(todo) if n >= len(marks) else \
            {i for i, p in enumerate(self.clicks) if p[0] == p[0]} | set(self._early)
        self.where_map.update()
        if n < len(marks):
            self._photo_instruction(t("align.click", n=nr[n], total=len(marks), where=self._where(n)))
            self.info.setText("")
        else:
            if todo:
                self._photo_instruction(t("align.miss.now", n=nr[todo[0]], where=self._where(todo[0])))
            self.info.setText("Alle Marken gesetzt.")

    def _all_set(self) -> None:
        """The last mark was clicked, moved or left out: calculate, and say how it goes on."""
        self.compute()
        self.info.setText("Alle Marken gesetzt. Weiter zum Prüfen." if self.result is not None and not self._gaps() else
                          t("align.miss.left", marks=self._missing()) + " " + t("align.gaps")
                          if self.result is not None else
                          self._why or t("align.marks.correct"))
        self.b_revert.setVisible(self.result is None)       # all once more
        self._refresh_step()

    def _slipped(self) -> str:
        """Why nothing of this photo counts because the board need not lie as burnt any more, "" when it does: seen in a
        photo by itself, or by marks clicked by hand that are off their place in the first photo."""
        board = self._board()
        if board is None:
            return ""
        if board.suspect:
            return self._pushed(board)
        # those the first photo has and this one lacks: the farthest move may be at just such a mark
        nr = numbers(self.marks)
        lacks = sorted(nr[i] for i, (a, b) in enumerate(zip(board.px or (), self.clicks))
                       if a[0] == a[0] and b[0] != b[0])
        missing = t("align.board.compare", marks=", ".join(map(str, lacks)))
        try:
            k, far = board.off_by_hand(self.clicks, (self.img.shape[1], self.img.shape[0]))
        except BoardError as e:
            return t("align.board.shape") + " " + self._pushed_way() if e.args[0] == "shape" else missing
        same = board.size is not None and tuple(board.size) == (self.img.shape[1], self.img.shape[0])
        if lacks and not (self._found and same):    # only a search at the same resolution was compared to 0.5 mm
            return missing
        return t("align.board.mark", i=nr[k], mm=num(far, 1)) + " " + self._pushed_way() if far > HAND_SHIFT_MM else ""

    def _pushed(self, board) -> str:
        if not board.moved:
            return t("align.board.suspect", mm=num(board.far, 1))
        return t("align.board.pushed", mm=num(board.far, 1)) + " " + self._pushed_way()

    def _pushed_way(self) -> str:
        ""
        return t("align.board.back" if self._pi_refuses() else "align.board.search")

    # --------------------------------------------------------------- compute
    def compute(self):
        pts, bed = self._pairs()
        self._no_result()
        self._why = self._slipped()
        if self._why:                                   # said above the picture (info), once
            return
        if len(pts) < 4:
            if not _no_prompts():
                QMessageBox.information(self, "Ausrichten", "Mindestens 4 Marken nötig (besser alle).")
            return
        from ..camera.detect import spread_out
        if not spread_out(bed):                         # such a map tips over: metres off, and no deviation shows it
            self.res.setText(t("align.marks.line"))
            return
        h, w = self.img.shape[:2]
        try:
            lens = self.cam.lens_now()
        except ValueError:
            lens = None
        self.result = OverviewCalibration.fit(pts, bed, (w, h), lens=lens)
        err = self.result.raw_to_bed(pts) - bed
        self.worst = float(np.sqrt((err ** 2).sum(1)).max())
        if not self.worst <= self.MAX_ALIGN_MM:         # also NaN
            self.result = None                          # nothing to take over: the next step stays shut
            self.res.setText(t("align.marks.far", mm=num(self.worst, 1)))
            self._refresh_step()
            return
        good = self.worst <= 1.0
        self.res.setText(t("align.marks.good" if good else "align.marks.rough", mm=num(self.worst, 1))
                         + ("" if good else " " + t("align.marks.correct")))
        self.res.setToolTip(f"Mittlere Abweichung {self.result.rms_mm:.2f} mm, "
                            + ("Linse aus Kalibrierung" if self.cam.lens else f"Linse {self.result.LAM:.2e}"))
        self._refresh_step()

    def validate(self):
        """Straightened photo with the target pattern drawn in."""
        if self.result is None and self.img is not None:
            self.compute()
        if self.result is None:
            return
        doc = self.host.doc
        ppm = 1.5
        h, w = self.img.shape[:2]
        grid = self.result.for_image(w, h).remap_grid(doc.width, doc.height, ppm, 0.0)
        self.view.set_image(array_to_qimage(rectify(self.img, grid)))
        d = self.MARK_MM / 2 * ppm
        polys = []
        for x, y in self.targets():
            X, Y = x * ppm, (doc.height - y) * ppm
            polys += [[(X - d, Y), (X + d, Y)], [(X, Y - d), (X, Y + d)]]
        nr, r = numbers(self.marks), 1.4 * d
        ring = [(r * math.cos(a), r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 33)]
        lost = [(nr[i], x * ppm, (doc.height - y) * ppm) for i, (x, y) in enumerate(self.targets()) if i in self._gaps()]
        self.view.draw_polylines(polys + [[(X + u, Y + v) for u, v in ring] for _n, X, Y in lost],
                                 labels=[(t("align.miss.tag", n=n), X + 1.3 * r, Y) for n, X, Y in lost], width=2)
        self.info.setText((t("align.miss.check", marks=self._missing()) + " " if lost else "")    # nothing proves these
                          + "Passt es nicht, gehe zurück und mache ein neues Foto.")

    def accept_if_ready(self):
        if self.result is None and self.img is not None:
            self.compute()
        if self.result is not None:
            self.accept()


# --------------------------------------------------------- head camera wizard
# ------------------------------------------------------------------ camera row
class StatusDot(QToolButton):
    def __init__(self, tip: str, short: str = ""):
        super().__init__()
        self.base_tip = tip
        self.short = short or tip
        self.setCursor(Qt.PointingHandCursor)
        self.ok = False
        self.set_ok(False)

    def set_ok(self, ok: bool, text: str = ""):
        self.ok = ok
        col = "#40c040" if ok else "#e06060"
        ss = (f"QToolButton {{ color: {col}; border: 1px solid {col}; border-radius: 8px; padding: 1px 7px; "
              "background: transparent; }")
        if self.styleSheet() != ss:                  # unchanged state: no re-polish, no repaint
            self.setStyleSheet(ss)
        tip = self.base_tip + (": " + text if text else (": OK" if ok else ": fehlt"))
        label = self.short
        from . import i18n_de
        if i18n_de.LANGUAGE == "en":                 # the dots are written in German: English mode shows English
            from .i18n_en_dialogs import en_of
            tip, label = en_of(tip), en_of(label)
        label = ("✓ " if ok else "✗ ") + label
        if self.text() != label:
            self.setText(label)
        if self.toolTip() != tip:
            self.setToolTip(tip)


class CameraRow(QFrame):
    """One camera: expand arrow, streaming sign, update button, eye, name,
    three dots (connection, lens, alignment); expanded: live picture,
    Camera Settings, Adjust Overlay, Advanced."""

    def __init__(self, panel, cam: CameraConfig):
        super().__init__()
        self.panel, self.cam = panel, cam
        self.setFrameShape(QFrame.StyledPanel)
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 2, 4, 2)
        h = QHBoxLayout()
        self.arrow = QToolButton()
        self.arrow.setArrowType(Qt.RightArrow)
        self.arrow.setCheckable(True)
        self.arrow.toggled.connect(self._expand)
        self.streaming = QLabel("")
        self.streaming.setToolTip("streamt")
        self.b_upd = QToolButton()
        self.b_upd.setIcon(icon("camera"))
        self.b_upd.setToolTip("Overlay von dieser Kamera aktualisieren")
        self.b_upd.clicked.connect(lambda: panel.update_overlay(cam))
        self.eye = QCheckBox()
        self.eye.setToolTip("In das Gesamt-Overlay einbeziehen")
        self.eye.setChecked(cam.include)
        self.eye.toggled.connect(self._eye)
        self.name = QLabel()
        self.d_conn = StatusDot("Verbindung")
        self.d_lens = StatusDot("Linsenkalibrierung", "Linse")
        self.d_align = StatusDot("Ausrichtung")
        self.d_conn.clicked.connect(lambda: panel.edit_camera(cam))
        self.d_lens.clicked.connect(lambda: panel.calibrate_lens(cam))
        self.d_align.clicked.connect(lambda: panel.calibrate(cam))
        for w in (self.arrow, self.streaming, self.b_upd, self.eye):
            h.addWidget(w)
        h.addWidget(self.name, 1)
        v.addLayout(h)
        h2 = QHBoxLayout()
        h2.setContentsMargins(22, 0, 0, 2)
        for w in (self.d_conn, self.d_lens, self.d_align):
            w.setProperty("no_i18n", True)
            h2.addWidget(w)
        h2.addStretch(1)
        v.addLayout(h2)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        self.view = FrameView()
        self.view.setMinimumSize(240, 150)
        self.conn_text = QLabel("Connecting…")
        bl.addWidget(self.view)
        bl.addWidget(self.conn_text)
        g = QGroupBox("Camera Settings")
        gf = QFormLayout(g)
        st = cam.settings
        from ..camera.live import CONTROL_RANGES, controls_supported, set_controls
        can = controls_supported(cam.source)
        self.ctrl = {}
        for key, lab in (("exposure", "Exposure"), ("focus", "Focus"), ("white_balance", "White Balance")):
            row = QHBoxLayout()
            lo, hi, default = CONTROL_RANGES[key]
            s = QSlider(Qt.Horizontal)
            s.setRange(lo, hi)
            val = st.get(key)
            s.setValue(int(val) if val is not None else default)
            a = QCheckBox("Auto")
            a.setChecked(val is None)
            if can:
                s.setEnabled(val is not None)
                s.setToolTip({"exposure": "Belichtung (DirectShow-Stufen, −13 kurz … 0 lang)",
                              "focus": "Fester Fokus (0 … 255)",
                              "white_balance": "Weißabgleich in Kelvin"}[key])
                a.toggled.connect(lambda on, s=s: (s.setEnabled(not on), self._controls()))
                s.valueChanged.connect(lambda *_: self._controls())
            else:
                s.setEnabled(False)
                a.setEnabled(False)
                s.setToolTip(t("cam.ctrl.none"))
            self.ctrl[key] = (s, a)
            row.addWidget(numbered(s), 1)
            row.addWidget(a)
            gf.addRow(lab, row)
        if can:
            set_controls(cam.source, {k: (None if a.isChecked() else s.value()) for k, (s, a) in self.ctrl.items()})
        from .camera_pi import PiSliders
        self.pi = PiSliders(self, gf) if PiSliders.fits(cam.source) else None     # a camera at the Raspberry
        self.bright = QSlider(Qt.Horizontal); self.bright.setRange(-100, 100); self.bright.setValue(int(st.get("brightness", 0)))
        self.contrast = QSlider(Qt.Horizontal); self.contrast.setRange(-100, 100); self.contrast.setValue(int(st.get("contrast", 0)))
        self.mirror = QCheckBox("Mirror"); self.mirror.setChecked(bool(st.get("mirror")))
        self.rot = QComboBox(); self.rot.addItems(["0°", "90°", "180°", "270°"])
        self.rot.setCurrentIndex((int(st.get("rotate", 0)) // 90) % 4)
        for w in (self.bright, self.contrast):
            w.valueChanged.connect(self._settings)
        self.mirror.toggled.connect(self._settings)
        self.rot.currentIndexChanged.connect(self._settings)
        gf.addRow("Brightness", numbered(self.bright))
        gf.addRow("Contrast", numbered(self.contrast))
        gf.addRow(self.mirror, self.rot)
        bl.addWidget(g)
        if cam.kind == "overview":
            g = QGroupBox("Adjust Overlay")
            gf = QFormLayout(g)
            self.ow = ExactSpin(); self.oh = ExactSpin()
            self.sx = ExactSpin(); self.sy = ExactSpin()
            for sb in (self.ow, self.oh):
                sb.setRange(0, 3000); sb.setDecimals(1); sb.setSuffix(" mm"); sb.setSpecialValueText("Arbeitsbereich")
            for sb in (self.sx, self.sy):
                sb.setRange(-50, 50); sb.setDecimals(1); sb.setSingleStep(0.1); sb.setSuffix(" mm")
            self.ow.setValue(cam.overlay_size[0]); self.oh.setValue(cam.overlay_size[1])
            self.sx.setValue(cam.adjust[0]); self.sy.setValue(cam.adjust[1])
            for sb in (self.ow, self.oh, self.sx, self.sy):
                sb.valueChanged.connect(self._adjust)
            gf.addRow("Overlay Width", self.ow)
            gf.addRow("Overlay Height", self.oh)
            gf.addRow("X Shift", self.sx)
            gf.addRow("Y Shift", self.sy)
            bl.addWidget(g)
        g = QGroupBox("Advanced")
        gf = QFormLayout(g)
        self.fps = QComboBox()
        for f in (1, 5, 10, 15, 30):
            self.fps.addItem(str(f), f)
        cur = int(st.get("preview_fps", 10))
        self.fps.setCurrentIndex([1, 5, 10, 15, 30].index(cur) if cur in (1, 5, 10, 15, 30) else 2)
        self.fps.currentIndexChanged.connect(self._settings)
        row = QHBoxLayout()
        b_cal = QPushButton("Capture Image (Calibrated)")
        b_unc = QPushButton("Uncalibrated")
        b_cal.clicked.connect(lambda: panel.capture_image(cam, True))
        b_unc.clicked.connect(lambda: panel.capture_image(cam, False))
        row.addWidget(b_cal)
        row.addWidget(b_unc)
        gf.addRow("Preview FPS", self.fps)
        gf.addRow(row)
        bl.addWidget(g)
        self.body.setVisible(False)
        v.addWidget(self.body)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.feed = None
        self.last = -1
        self.refresh()

    def refresh(self):
        c = self.cam
        star = " ★" if c.main else ""
        self.name.setText(f"{c.name}{star}")
        self.name.setToolTip(f"{ROLES.get(c.kind, c.kind)} · {c.source}")
        f = feed(c.source)
        if f.error:
            self.d_conn.set_ok(False, f.status)
        elif f.count:
            self.d_conn.set_ok(True, f.status)
        else:
            self.d_conn.set_ok(False, "nicht verbunden (Live öffnen)")
        self.d_lens.set_ok(c.is_calibrated())
        stale = c.stale_alignments() if c.kind == "overview" else []
        self.d_align.set_ok(c.is_aligned() and not stale,
                            ("passt nicht zur Linse – neu ausrichten" if stale else
                             f"{len(c.alignments)} Ausrichtung(en)") if c.alignments else "")
        self.d_align.setVisible(c.kind != "other")
        self.b_upd.setVisible(c.kind == "overview")
        self.eye.setVisible(c.kind == "overview")
        self.streaming.setText("⦿" if self.panel.stream_server is not None else "")

    def _expand(self, on):
        self.arrow.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.body.setVisible(on)
        if on and self.feed is None:
            self.feed = feed(self.cam.source).start()
            if self.pi is not None:
                self.pi.load()
        elif not on and self.feed is not None:
            self.feed.release()
            self.feed = None

    def tick(self):
        if self.feed is None:
            return
        f = self.feed
        if f.frame is None:
            show_waiting(self.conn_text, f)
            return
        if f.count == self.last:            # no newer picture yet; "Verbinde" would be wrong, one is there
            if f.error:
                self.conn_text.setText(t("camera.stale"))
                self.conn_text.setToolTip(str(f.status))
            return
        self.last = f.count
        self.view.set_frame(array_to_qimage(apply_image_settings(f.frame, self.cam.settings)))
        self.conn_text.setText(f.status)
        self.conn_text.setToolTip("")

    def _eye(self, on):
        self.cam.include = on
        self.panel.store.save()
        self.panel.place_overlay()

    def _settings(self, *_):
        st = self.cam.settings
        st["brightness"] = self.bright.value()
        st["contrast"] = self.contrast.value()
        st["mirror"] = self.mirror.isChecked()
        st["rotate"] = self.rot.currentIndex() * 90
        st["preview_fps"] = self.fps.currentData()
        self.panel.store.save()
        self.panel.settings_changed()
        note = self.cam.orientation_note()
        if note:
            try:
                self.cam.lens_now()
            except ValueError as e:
                note = f"{e}"
            self.panel._say(f"{self.cam.name}: {note}")
        if self.cam.head_turned():
            self.panel._say(t("camera.head.turned", name=self.cam.name))

    def _controls(self):
        """Exposure / focus / white balance: saved per camera and sent to the running feed."""
        from ..camera.live import set_controls
        vals = {k: (None if a.isChecked() else s.value()) for k, (s, a) in self.ctrl.items()}
        for k, v in vals.items():
            if v is None:
                self.cam.settings.pop(k, None)
            else:
                self.cam.settings[k] = v
        set_controls(self.cam.source, vals)
        self.panel.store.save()

    def _adjust(self, *_):
        self.cam.overlay_size = (self.ow.value(), self.oh.value())
        self.cam.adjust = (self.sx.value(), self.sy.value())
        self.panel.store.save()
        self.panel.place_overlay()

    def _menu(self, pos):
        m = QMenu(self)
        m.addAction("Edit...", lambda: self.panel.edit_camera(self.cam))
        if self.cam.kind == "overview":
            from . import i18n_de
            title = "Camera height && pose…" if i18n_de.LANGUAGE == "en" else "Kamerahöhe und Lage…"
            m.addAction(title, lambda: self.panel.height_wizard(self.cam))
        m.addAction("Remove", lambda: self.panel.remove_camera(self.cam))
        m.addAction("Export...", lambda: self.panel.export_camera(self.cam))
        m.exec(self.mapToGlobal(pos))

    def close_feed(self):
        if self.feed is not None:
            self.feed.release()
            self.feed = None


# -------------------------------------------------------------------- panel
class _Look:
    ""
    WAIT = 2.0                  # s without an answer: nobody knows, so it counts as driving

    def __init__(self, host):
        self.given = Consent(host)
        self.d = self.given.d
        self.seq = getattr(self.d, "_status_seq", None)
        self.end = time.monotonic() + self.WAIT
        self.answered = None
        if getattr(self.d, "remote", False) is True:
            self.answered = False
            threading.Thread(target=self._ask, daemon=True, name="look").start()

    def _ask(self) -> None:
        try:
            for _ in range(2):              # as over USB: the head may only be about to begin at the first one
                self.d.query_status(0.5)
            self.answered = True
        except Exception:  # noqa: BLE001 - no report: it stays unknown
            pass

    def holds(self) -> bool:
        """Still worth waiting for: the same connection, no STOP and no drive since, and not too long."""
        return self.given.holds() and time.monotonic() < self.end

    def fresh(self) -> bool | None:
        """True: reported since. None: not yet, or never (holds)."""
        if self.d is not None and not self.holds():         # an answer that comes too late is none
            return None
        if self.answered is not None:
            return self.answered or None
        return self.d is None or self.seq is None or self.d._status_seq >= self.seq + 2 or None


class CameraPanel(QWidget):
    """Cameras / Overlays."""
    message = Signal(str)

    def __init__(self, host, canvas):
        super().__init__()
        self.host, self.canvas = host, canvas
        self.store = CameraStore.load()
        self.runner = _Runner(host)
        self._grid_cache: dict = {}
        self._busy = False
        self._stop_scan = False
        self._asking = False            # when_still() waits for a fresh report
        self._orient_box: QMessageBox | None = None     # the open question of ask_head_orient()
        self._scans: list = []                  # the scans on the bed with their photos as taken, see _even_out
        self._evening = False                   # the pictures of the last scan are still being evened out
        self._scan_job: dict | None = None      # the running scan of the head camera, see scanning()
        self.stream_server: StreamServer | None = None
        self.live: LiveWindow | None = None
        self.rows: list[CameraRow] = []
        self._overlay_parts: dict = {}     # camera name -> rectified picture
        self._raw_photos: dict = {}        # camera name -> last raw photo (for thickness changes)
        self._overlay_image = None
        self._drift: dict = {}             # camera name -> (time, drift.DriftResult) of the last photo
        self._live_feed = None
        self._slow = 0.0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        v = QVBoxLayout(inner)
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        # ---- overhead section
        self.g_over = QGroupBox("Overhead Camera Overlay")
        self.g_over.setCheckable(True)
        self.g_over.setChecked(True)
        self.g_over.toggled.connect(self._show_over)
        go = QGridLayout(self.g_over)
        self.b_update = QPushButton(icon("camera"), "Update Overlay")
        self.b_update.clicked.connect(lambda: self.update_overlay())
        self.live_ov = QCheckBox("Live")
        self.live_ov.setToolTip("Entzerrtes Bild fortlaufend unter die Arbeitsfläche legen")
        self.live_ov.toggled.connect(self._live_overlay)
        self.b_trace_o = QPushButton("Trace")
        self.b_trace_o.clicked.connect(lambda: self.trace("overview"))
        self.b_clear_o = QPushButton("Clear")
        self.b_clear_o.clicked.connect(self.clear_overlay)
        self.op_o = QSlider(Qt.Horizontal); self.op_o.setRange(10, 100); self.op_o.setValue(100)
        self.op_o.valueChanged.connect(self._opacity_over)
        self.park = QCheckBox("Kopf vorher auf die Foto-Position fahren")
        self.park.toggled.connect(self._park_changed)
        from ..core.usersettings import settings
        _st = settings()
        self.ck_wp = QCheckBox("Werkstück erkennen und andeuten")
        self.ck_wp.setToolTip("Nach jedem Foto sucht AxolBeam das Werkstück und zeichnet es leicht als gestrichelten "
                              "Umriss auf die Arbeitsfläche. Es ist nur eine Hilfe und wird nie gelasert.")
        self.ck_wp.setChecked(str(_st.value("wp_auto", "true")).lower() in ("1", "true"))
        self.ck_wp.toggled.connect(self._wp_auto_changed)
        self.ck_wp_limit = QCheckBox("Ansicht auf das Werkstück begrenzen")
        self.ck_wp_limit.setToolTip("Zeigt und scrollt nur den Bereich um das erkannte Werkstück statt der ganzen "
                                    "Arbeitsfläche. Ohne erkanntes Werkstück bleibt die ganze Fläche.")
        self.ck_wp_limit.setChecked(str(_st.value("wp_limit", "false")).lower() in ("1", "true"))
        self.ck_wp_limit.toggled.connect(self._wp_limit_changed)
        self.ppm_l = QLabel("")
        self.b_height = QPushButton("Kamerahöhe && Lage…")
        self.b_height.setToolTip("Assistent: Kamerahöhe aus Linse und Ausrichtung berechnen (dann stimmt das Bild "
                                 "für jede Plattenstärke), Wabengitter-Höhe, feste Marken gegen Verrutschen")
        self.b_height.clicked.connect(lambda: self.height_wizard())
        go.addWidget(self.b_update, 0, 0, 1, 2)
        go.addWidget(self.live_ov, 0, 2)
        from .glas_controls import InfoDot
        self.info_over = InfoDot("camera_overlay", None, self._over_rows)
        go.addWidget(self.info_over, 0, 3)
        go.addWidget(self.b_trace_o, 1, 0, 1, 2)
        go.addWidget(self.b_clear_o, 1, 2)
        go.addWidget(QLabel("Opacity"), 2, 0)
        go.addWidget(numbered(self.op_o, " %"), 2, 1, 1, 2)
        go.addWidget(self.park, 3, 0, 1, 3)
        go.addWidget(self.ck_wp, 4, 0, 1, 3)
        go.addWidget(self.ck_wp_limit, 5, 0, 1, 3)
        go.addWidget(self.b_height, 6, 0, 1, 3)
        go.addWidget(self.ppm_l, 7, 0, 1, 3)
        v.addWidget(self.g_over)

        # ---- head section
        self.g_head = QGroupBox("Head Camera Overlay")
        self.g_head.setCheckable(True)
        self.g_head.setChecked(True)
        self.g_head.toggled.connect(self._show_head)
        gh = QGridLayout(self.g_head)
        self.b_here = QPushButton(icon("camera"), "Single")
        self.b_here.setToolTip("Bild an der aktuellen Kopfposition lagerichtig unterlegen")
        self.b_here.clicked.connect(self.capture_here)
        self.b_sel = QPushButton("Selected")
        self.b_sel.setToolTip("Fährt den Bereich der Auswahl ab (Laser aus) und setzt die Bilder zusammen")
        start_or_end(self.b_sel, lambda: self._busy, lambda: self.stop_scan(), self.capture_selection)
        self.b_ws = QPushButton("Workspace")
        self.b_ws.setToolTip("Fährt den ganzen Arbeitsbereich ab und setzt die Bilder zusammen")
        start_or_end(self.b_ws, lambda: self._busy, lambda: self.stop_scan(), self.capture_workspace)
        self.b_trace_h = QPushButton("Trace")
        self.b_trace_h.clicked.connect(lambda: self.trace("head"))
        self.b_clear = QPushButton("Clear")
        self.b_clear.clicked.connect(self.clear_head_pictures)
        self.canvas.tilesCleared.connect(lambda: self._scans.clear())   # and their photos
        self.op_h = QSlider(Qt.Horizontal); self.op_h.setRange(10, 100); self.op_h.setValue(100)
        self.op_h.valueChanged.connect(self._opacity_head)
        self.overlap = QSpinBox(); self.overlap.setRange(0, 60); self.overlap.setValue(15); self.overlap.setSuffix(" %")
        self.focus_z = QCheckBox("Focus Z")
        self.focus_z.setToolTip("Vor der Aufnahme auf die Fokushöhe der Kamera fahren "
                                "(nur mit Z-Achse und gültiger Messung)")
        self.display_label = QLabel()
        self.display_mode = QComboBox()
        self.display_mode.addItem("", "color")
        self.display_mode.addItem("", "gray")
        self.display_mode.setEnabled(False)
        self.display_mode.activated.connect(lambda i: self.show_scan_as(self.display_mode.itemData(i)))
        self.canvas.tilesCleared.connect(lambda: self.display_mode.setEnabled(False))
        gh.addWidget(self.display_label, 3, 0)
        gh.addWidget(self.display_mode, 3, 1)
        from .texts import on_change
        on_change(self, self._overlay_words)
        self._overlay_words()
        gh.addWidget(self.b_here, 0, 0)
        gh.addWidget(self.b_sel, 0, 1)
        gh.addWidget(self.b_ws, 1, 0)
        gh.addWidget(self.focus_z, 1, 1)
        gh.addWidget(self.b_trace_h, 2, 0)
        gh.addWidget(self.b_clear, 2, 1)
        op = QHBoxLayout()
        op.addWidget(numbered(self.op_h, " %"), 1)
        gh.addWidget(QLabel("Opacity"), 4, 0)
        gh.addLayout(op, 4, 1)
        gh.addWidget(QLabel("Überlappung"), 5, 0)
        gh.addWidget(self.overlap, 5, 1)
        v.addWidget(self.g_head)

        # ---- recording
        g = QGroupBox("Aufnahme")
        gr = QGridLayout(g)
        b_snap = QPushButton("Snapshot")
        b_snap.clicked.connect(lambda: self.snapshot())
        self.b_live = QPushButton("Camera View")
        self.b_live.clicked.connect(self.open_live)
        gr.addWidget(b_snap, 0, 0)
        gr.addWidget(self.b_live, 0, 1)
        self.capture_box = g
        v.addWidget(g)

        # ---- camera list
        self.list_box = QVBoxLayout()
        v.addLayout(self.list_box)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        v.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self.live_timer = QTimer(self)
        self.live_timer.timeout.connect(self._live_tick)
        self._fill_rows()
        if self.store.stream_on:
            QTimer.singleShot(0, lambda: self.set_streaming(True))

    # --------------------------------------------------------------- rows
    def cameras(self, kind: str | None = None) -> list[CameraConfig]:
        return [c for c in self.store.cameras if kind is None or c.kind == kind]

    def main_cam(self) -> CameraConfig | None:
        return self.store.main()

    def head_cam(self) -> CameraConfig | None:
        return next(iter(self.cameras("head")), None)

    def cam(self) -> CameraConfig | None:
        """The main overhead camera, else the first camera."""
        return self.main_cam() or (self.store.cameras[0] if self.store.cameras else None)

    def _fill_rows(self, *_):
        from ..camera.still import register_device
        register_device(getattr(self.host, "device", None))
        for r in self.rows:
            r.close_feed()
            r.setParent(None)
            r.deleteLater()
        self.rows = []
        for c in self.store.cameras:
            r = CameraRow(self, c)
            self.rows.append(r)
            self.list_box.addWidget(r)
        self.capture_box.setVisible(bool(self.store.cameras))
        self.g_over.setVisible(bool(self.cameras("overview")))
        self.g_head.setVisible(bool(self.cameras("head")))
        self._look_without_camera()
        m = self.main_cam()
        self.park.blockSignals(True)
        self.park.setChecked(bool(m and m.park))
        self.park.blockSignals(False)
        self._update_ppm()

    def _tick(self):
        busy = False
        for r in self.rows:
            r.tick()
            busy = busy or r.feed is not None
        want = 100 if busy else 400                 # no camera feed running: poll slowly
        if self.timer.interval() != want:
            self.timer.setInterval(want)
        if time.time() - self._slow > 1.0:
            self._slow = time.time()
            for r in self.rows:
                r.refresh()

    def settings_changed(self):
        self._grid_cache.clear()
        self._drift.clear()

    def _update_ppm(self):
        self.ppm_l.setText(f"Overlay: {self.store.preview_ppm:g} Pixel je mm")

    def _say(self, text):
        self.state.setText(text)
        self.message.emit(text)

    # ------------------------------------------------------- show/opacity
    def _overlay_words(self):
        for widget, key in ((self.b_here, "here"), (self.b_sel, "selection"), (self.b_ws, "bed"),
                            (self.b_trace_h, "trace"), (self.b_trace_o, "trace"), (self.b_clear, "remove"),
                            (self.b_clear_o, "remove"), (self.focus_z, "focus"), (self.display_label, "display")):
            widget.setText(t("overlay." + key))
        for button in (self.b_trace_o, self.b_trace_h):
            button.setToolTip(t("overlay.trace_help"))
        self.focus_z.setToolTip(t("overlay.focus_help"))
        self.display_mode.setItemText(0, t("overlay.color"))
        self.display_mode.setItemText(1, t("overlay.gray"))

    def _highlight_display(self):
        from .glas_widgets import Card
        target = self.display_mode
        parent = self.parentWidget()
        while parent and not target.isVisible():
            if isinstance(parent, Card):
                target = parent.head
                break
            parent = parent.parentWidget()
        previous = target.styleSheet()
        target.setStyleSheet(previous + " border: 1px solid #04FBFE;")
        QTimer.singleShot(2000, target, lambda: target.setStyleSheet(previous))

    def _show_over(self, on):
        if self.canvas.overlay:
            self.canvas.overlay.setVisible(on)
        if on:
            self._auto_workpiece()
        else:
            self.canvas.set_workpiece(None)
        self.canvas.viewport().update()

    def _show_head(self, on):
        for t in self.canvas.camera_tiles:
            t.setVisible(on)
        self.canvas.viewport().update()

    def _opacity_over(self, val):
        if self.canvas.overlay:
            self.canvas.overlay.setOpacity(val / 100)

    def _opacity_head(self, val):
        for t in self.canvas.camera_tiles:
            t.setOpacity(val / 100)

    def _park_changed(self, on):
        m = self.main_cam()
        if m:
            m.park = on
            self.store.save()

    # ------------------------------------------------------------ geometry
    def surface(self) -> float:
        """Height of the work piece surface above the bed (the plate thickness)."""
        return float(getattr(self.host.doc, "thickness", 0.0) or 0.0)

    def _positioning_height(self, cams) -> bool:
        """Ask only for a scaled overview, never from a frame callback or a raw preview."""
        from .material_panel import THICKNESS
        from PySide6.QtWidgets import QInputDialog
        doc = self.host.doc
        mm = self.surface()
        if _no_prompts() or (doc.thickness_set and THICKNESS[0] <= mm <= THICKNESS[1]):
            return True
        if not any(c.kind == "overview" and (c.cam_height > 0 or len(c.alignments) > 1)
                   and self.calibration(c) is not None for c in cams):
            return True
        if self.host.stop_bar.busy():
            self._say(t("plate.camera.busy"))
            return False
        value, ok = QInputDialog.getDouble(self.host, t("plate.camera.title"),
                                           t("plate.camera.ask"), mm, *THICKNESS, 2)
        if not ok or doc is not self.host.doc or self.host.stop_bar.busy():
            return False
        self.host.laser.material.thickness.setValue(value)
        if self.surface() != value:
            self.host._material_changed()
        doc.thickness_set = True
        return True

    def bed_offset(self) -> float:
        """Support (honeycomb) above the bare bed, entered once in the camera height assistant."""
        return float(getattr(self.store, "bed_offset", 0.0) or 0.0)

    def height_text(self) -> str:
        b = self.bed_offset()
        return f"Materialhöhe {self.surface():g} mm" + (f" + Auflage {b:g} mm" if b else "")

    def calibration(self, cam: CameraConfig) -> OverviewCalibration | None:
        try:
            return cam.overview(self.surface(), self.bed_offset())
        except ValueError as e:        # lens cannot be turned to the current Rotate/Mirror
            self._say(f"{cam.name}: {e}")
            return None

    def check_drift(self, cam: CameraConfig, img: np.ndarray, cal: OverviewCalibration):
        """Fixed frame marks: has the camera slipped since they were set up? (img already turned)"""
        from ..camera import drift
        from ..camera import orient as OR
        if not cam.marks or not getattr(self.store, "drift_check", True):
            return None
        if not OR.same(cam.marks.get("orient"), cam.orient()):
            return drift.DriftResult("fail", "Feste Marken bei anderer Drehung eingemessen: neu einmessen "
                                             "(Assistent „Kamerahöhe & Lage“).")
        h, w = img.shape[:2]
        return drift.check(img, cam.marks, cal.for_image(w, h))

    def grid_for(self, cal: OverviewCalibration, w: int, h: int, px_per_mm: float | None = None):
        doc = self.host.doc
        ppm = px_per_mm or self.store.preview_ppm
        key = (repr(cal.to_dict()), cal.surface, cal.nadir_xy, w, h, doc.width, doc.height, ppm)
        if key not in self._grid_cache:
            if len(self._grid_cache) > 6:
                self._grid_cache.clear()
            self._grid_cache[key] = cal.for_image(w, h).remap_grid(doc.width, doc.height, ppm)
        return self._grid_cache[key]

    def rectify_cam(self, cam: CameraConfig, img: np.ndarray, ppm: float | None = None,
                    drift_every: float = 0.0) -> np.ndarray | None:
        """Turned, lens-corrected, aligned picture of the bed. With fixed frame marks the camera
        position is checked on the photo and a slip is corrected (drift_every > 0: at most that
        often, for the live overlay; in between the last result is used)."""
        cal = self.calibration(cam)
        if cal is None:
            return None
        img = apply_image_settings(img, cam.settings)
        h, w = img.shape[:2]
        if cam.marks:
            from ..camera import drift
            last = self._drift.get(cam.name)
            if drift_every <= 0 or last is None or time.time() - last[0] > drift_every:
                try:
                    res = self.check_drift(cam, img, cal)
                except Exception as e:  # noqa: BLE001 - never lose the overlay over the check
                    res = drift.DriftResult("fail", f"Lageprüfung fehlgeschlagen: {e}")
                self._drift[cam.name] = (time.time(), res)
            res = self._drift[cam.name][1]
            if res is not None and res.G is not None:
                fixed = drift.corrected(cal.for_image(w, h), res)
                return rectify(img, self.grid_for(fixed, w, h, ppm))
        return rectify(img, self.grid_for(cal, w, h, ppm))

    def overlay_rect(self, cam: CameraConfig) -> tuple[float, float, float, float]:
        """Where the straightened picture of this camera lies on the work area (mm: x, y of its front left corner,
        width, height) after "Adjust Overlay". The one place that knows it."""
        doc = self.host.doc
        ow, oh = cam.overlay_size
        return float(cam.adjust[0]), float(cam.adjust[1]), float(ow or doc.width), float(oh or doc.height)

    def bed_picture(self, cam: CameraConfig, flat: np.ndarray | None) -> np.ndarray | None:
        """The straightened picture moved to where overlay_rect puts it: every pixel then is its place on the bed
        (0 ... width, 0 ... height) and whoever measures in it needs no shift. Uncovered parts are black."""
        doc = self.host.doc
        x, y, w, h = self.overlay_rect(cam)
        if flat is None or (x, y, w, h) == (0.0, 0.0, float(doc.width), float(doc.height)):
            return flat
        import cv2
        ph, pw = flat.shape[:2]
        m = np.array([[w / doc.width, 0.0, x * pw / doc.width],
                      [0.0, h / doc.height, (doc.height - y - h) * ph / doc.height]], np.float64)
        return cv2.warpAffine(flat, m, (pw, ph))

    def drift_note(self, cams) -> str:
        notes = []
        for c in cams:
            r = self._drift.get(c.name)
            if r and r[1] is not None and r[1].level in ("corrected", "warn", "fail"):
                notes.append(r[1].text)
        return " ".join(notes)

    def place_overlay(self):
        """Compose the overhead pictures (main camera first, further cameras
        fill the gaps) and put the result under the work area."""
        parts = [(c, self._overlay_parts.get(c.name)) for c in self.cameras("overview")
                 if c.include and self._overlay_parts.get(c.name) is not None]
        if not parts:
            self.canvas.set_overlay(None)
            self._overlay_image = None
            return
        parts.sort(key=lambda t: not t[0].main)
        out = parts[0][1].copy()
        for c, img in parts[1:]:
            if img.shape != out.shape:
                continue
            empty = out.max(axis=2) == 0
            out[empty] = img[empty]
        if self.store.overlay_bw:
            g = (out @ np.array([0.299, 0.587, 0.114])).astype(np.uint8)
            out = np.dstack([g, g, g])
        main = parts[0][0]
        self.canvas.set_overlay(array_to_qimage(out), self.op_o.value() / 100, main.adjust)
        if self.canvas.overlay and any(main.overlay_size):
            from PySide6.QtGui import QTransform
            pm = self.canvas.overlay.pixmap()
            x, y, w, h = self.overlay_rect(main)
            self.canvas.overlay.setTransform(QTransform(w / pm.width(), 0, 0, -h / pm.height(), x, y + h))
        if self.canvas.overlay:
            self.canvas.overlay.setVisible(self.g_over.isChecked())
        self._overlay_image = out

    def clear_overlay(self):
        self._overlay_parts.clear()
        self._raw_photos.clear()
        self._overlay_image = None
        self.canvas.set_overlay(None)
        self.canvas.set_workpiece(None)

    def thickness_changed(self):
        """Plate thickness changed: recompute the overlay from the stored raw photos."""
        if not self._raw_photos:
            return
        for c in self.cameras("overview"):
            img = self._raw_photos.get(c.name)
            if img is not None:
                flat = self.rectify_cam(c, img)
                if flat is not None:
                    self._overlay_parts[c.name] = flat
        self.place_overlay()
        self._say(f"Overlay neu gerechnet für {self.height_text()}")

    # ------------------------------------------------- main camera sequence
    def main_photo(self, cam: CameraConfig | None = None, park: bool | None = None,
                   back: bool | None = None, *, stream_only=False) -> np.ndarray:
        """Worker thread: the preview photo through the main camera.
        No travel while a job runs or in alarm; otherwise remember the head
        position, move to the photo position (XY only, no laser, no Z), wait
        for Idle, drop warm-up frames, take the photo, optionally return."""
        cam = cam or self.main_cam()
        if cam is None:
            raise RuntimeError("Keine Hauptkamera")
        drv, changed = click_driver(self.host)
        park = cam.park if park is None else park
        back = self.store.return_head if back is None else back
        note = t("camera.photo.other_connection") if changed else ""
        moved_from = None
        if drv is not None and park:
            st = getattr(drv, "status", None)
            state = getattr(st, "state", "") or ""
            if drv.busy or state.startswith(("Alarm", "Run", "Hold", "Door")):
                note = "Auftrag läuft oder Alarm: Foto ohne Fahrt"
            else:
                px, py = self.store.park_xy or (0.0, self.host.doc.height)
                with camera_move():
                    moved_from = self.host.head_position()      # now that it stands for sure
                    drv.jog_to(*self.host._to_machine((px, py)), self.host.jog_speed())
                    drv.wait_idle()
        warm = int(cam.settings.get("warmup", 3))
        img = frame_from_feed(cam.source, warm, stream_only=True) if stream_only else frame_from_feed(cam.source, warm)
        if drv is not None and moved_from is not None and back:
            job = getattr(_RUN, "job", None)
            if job is None or not job["revoked"].is_set():      # the window closed meanwhile: no way back
                with camera_move():
                    drv.jog_to(moved_from[0], moved_from[1], self.host.jog_speed())
                    drv.wait_idle()
        self._last_note = note
        from ..camera.detect import looks_like_no_signal
        if looks_like_no_signal(img):
            raise RuntimeError("Kein Signal von der Kamera (Kabel, Strom oder Eingang prüfen). Das Bild wird nicht eingebunden.")
        return img

    def update_overlay(self, cam: CameraConfig | None = None, park: bool | None = None,
                       consent: Consent | None = None):
        """park: whether the head drives out of the picture, as answered before (scan_dialog.photo); None = the setting
        of the camera. Fixed here at the click: the work in the background does not read the settings again."""
        cams = [cam] if cam else [c for c in self.cameras("overview") if c.include]
        if not cams or self._busy:
            return
        cams = sorted(cams, key=lambda c: not c.main)
        first, back = bool(cams[0].park if park is None else park), bool(self.store.return_head)
        given = consent or Consent(self.host)
        self.when_still(lambda: self._update_overlay(cams, first, back, given))

    def _update_overlay(self, cams, first: bool, back: bool, given: Consent) -> None:
        if self._busy:
            return
        missing = [c for c in cams if self.calibration(c) is None]
        if missing:
            self.line(t("camera.photo.not_aligned", name=missing[0].name))
            return
        if not self._positioning_height(cams):
            return
        self._busy = True
        self.b_update.setEnabled(False)
        t0 = time.time()
        self._say("Foto über die Hauptkamera ...")

        asked = [copy.deepcopy(c) for c in cams]    # as they are now: picture, source and alignment stay together

        def work():
            res = {}
            for i, c in enumerate(asked):
                img = self.main_photo(c, park=(first and i == 0), back=back)
                res[c.name] = (img, self.rectify_cam(c, img))
            return res

        def done(res, err):
            self._busy = False
            self.b_update.setEnabled(True)
            if isinstance(err, NotNow):
                self.line(str(err))
                return
            if err:
                self._say(f"Kein Overlay: {err}")
                return
            gone = False
            for c, was in zip(cams, asked):         # edited or removed meanwhile: its picture is not theirs
                if not any(c is x for x in self.store.cameras) or (c.name, c.source) != (was.name, was.source):
                    res.pop(was.name, None)
                    gone = True
            if not res:
                self._say(t("scan.changed"))
                return
            for k, (raw, flat) in res.items():
                self._raw_photos[k] = raw
                self._overlay_parts[k] = flat
            self.place_overlay()
            self._auto_workpiece()
            note = getattr(self, "_last_note", "")
            dn = self.drift_note(cams)
            self._say(f"Overlay aktualisiert ({time.time() - t0:.1f} s), {self.height_text()}"
                      + (f". {note}" if note else "") + (f". {dn}" if dn else "")
                      + (". " + t("scan.changed") if gone else ""))
        self.runner.run(work, done, given)

    # -------------------------------------------------------- live overlay
    def _live_overlay(self, on):
        if on:
            m = self.main_cam()
            if not m or self.calibration(m) is None:
                self._say("Live-Overlay braucht eine ausgerichtete Hauptkamera.")
                self.live_ov.blockSignals(True)
                self.live_ov.setChecked(False)
                self.live_ov.blockSignals(False)
                return
            if not self._positioning_height([m]):
                self.live_ov.setChecked(False)
                return
            self._live_feed = feed(m.source).start()
            self._live_last = -1
            self._live_t = 0.0
            self.live_timer.start(50)
        else:
            self.live_timer.stop()
            if self._live_feed:
                self._live_feed.release()
                self._live_feed = None

    def live_rate(self) -> float:
        m = self.main_cam()
        fps = float(m.settings.get("preview_fps", 10)) if m else 10.0
        drv = self.host.driver()
        if drv is not None and drv.busy:
            fps = min(fps, 2.0)           # keep the G-code stream fast
        return fps

    def _live_tick(self):
        m = self.main_cam()
        f = self._live_feed
        if not m or f is None or f.frame is None or f.count == self._live_last:
            return
        if time.time() - self._live_t < 1.0 / max(self.live_rate(), 0.1):
            return
        self._live_t = time.time()
        self._live_last = f.count
        flat = self.rectify_cam(m, f.frame, ppm=min(self.store.preview_ppm, 1.5), drift_every=5.0)
        if flat is not None:
            self._overlay_parts[m.name] = flat
            self.place_overlay()

    # --------------------------------------------------------- live window
    def open_live(self):
        """Camera View as its own dock window (floating at first, can be docked anywhere)."""
        col = self._card_column()
        if col is not None and getattr(self, "live_card", None) is not None and self.live is not None:
            self.live_card.show()                               # already open as a card: just bring it into view
            self.live_card.set_open(True)
            col.ensureWidgetVisible(self.live_card)
            return
        if self.live is None:
            self.live = LiveWindow(self)
            self.live.setWindowFlags(Qt.Widget)
            self.live.closed.connect(self.close_live)
            if col is not None:
                # glass look: the camera view is a card of the right column, like Console and Layers: folds, moves,
                # closes with its cross (no loose window with a foreign title bar)
                self.live.setMinimumSize(300, 300)
                self.live_card = col.add("Kameraansicht", self.live, True)
                self.live_card.make_closable(self.close_live)
                self.live_card.show()
                col.ensureWidgetVisible(self.live_card)
                return
            if hasattr(self.host, "_dock"):
                self.live_dock = self.host._dock("Camera View", self.live, Qt.RightDockWidgetArea)
                self.live_dock.setProperty("en", "Camera View")
                if getattr(self.host, "language", "en") == "de":      # gleich deutsch anlegen, nicht erst nach Sprachwechsel
                    from .ui14 import _de_action
                    self.live_dock.setWindowTitle(_de_action("Camera View"))
                from PySide6.QtWidgets import QDockWidget
                cards = self.host.findChild(QDockWidget, "glas_cards")
                if cards is not None and cards.isVisible():
                    # glass look: the camera view is a tab next to the cards in the right column (full height,
                    # nothing is covered, no loose window)
                    self.live_dock.setFloating(False)
                    self.host.addDockWidget(Qt.RightDockWidgetArea, self.live_dock)
                    self.host.tabifyDockWidget(cards, self.live_dock)
                    self.live.setMinimumSize(300, 260)
                    self.live_dock.setMinimumWidth(cards.minimumWidth())
                else:
                    self.live_dock.setFloating(True)
                    self._place_live_dock()
                # only a real close ends the feeds (not docking, floating or tabbing)
                self._live_watch = _CloseWatcher(self.close_live)
                self.live_dock.installEventFilter(self._live_watch)
        dock = getattr(self, "live_dock", None)
        if dock is not None:
            dock.show()
            dock.raise_()
        else:
            self.live.show()
        self.live.raise_()

    def _place_live_dock(self):
        """First opening: centred over the main window, never bigger than the free screen; the position
        of the last session is remembered."""
        from PySide6.QtCore import QByteArray
        from .winfit import available_rect, center_over, clamp_into, fit_size
        dock, host = self.live_dock, self.host
        avail = available_rect(host)
        w, h = fit_size(1000, 720, avail)
        dock.resize(w, h)
        saved = None
        st = getattr(host, "settings", None)
        try:
            saved = st.value("live_dock_geometry") if st is not None else None
        except Exception:  # noqa: BLE001
            saved = None
        if saved:
            try:
                dock.restoreGeometry(QByteArray(saved) if not isinstance(saved, QByteArray) else saved)
                clamp_into(dock, avail)
                return
            except Exception:  # noqa: BLE001
                pass
        center_over(dock, host, avail)

    def _save_live_geometry(self):
        dock, st = getattr(self, "live_dock", None), getattr(self.host, "settings", None)
        if dock is None or st is None:
            return
        try:
            if dock.isFloating():
                st.setValue("live_dock_geometry", dock.saveGeometry())
        except Exception:  # noqa: BLE001
            pass

    def _card_column(self):
        """The CardColumn of the glass look, or None (other looks keep the dock window)."""
        try:
            from .glas_widgets import CardColumn
            st = getattr(self.host, "_glas_state", None) or {}
            host = st.get("cards_host")
            w = host.widget() if host is not None else None
            # an empty column is put away by itself and comes back with its first card
            return w if isinstance(w, CardColumn) and (host.isVisible() or not w.has_cards()) else None
        except Exception:  # noqa: BLE001
            return None

    def close_live(self):
        card = getattr(self, "live_card", None)
        if card is not None:
            self.live_card = None
            live, self.live = self.live, None
            if live is not None:
                try:
                    live.closed.disconnect(self.close_live)
                except (RuntimeError, TypeError):
                    pass
                live.done(0)
            card.column.remove_card(card)               # also while the column is out of sight (F12, run view)
            return
        self._save_live_geometry()
        live, self.live = self.live, None
        dock = getattr(self, "live_dock", None)
        self.live_dock = None
        if live is not None:
            live.closed.disconnect(self.close_live)
            live.done(0)
        if dock is not None:
            try:
                self.host.window_menu.removeAction(dock.toggleViewAction())
            except Exception:
                pass
            self.host.removeDockWidget(dock)
            dock.deleteLater()

    def set_streaming(self, on: bool):
        if on and self.stream_server is None:
            cams = []
            for c in self.store.cameras:
                def proc(img, c=c):
                    if c.kind == "overview" and self.calibration(c) is not None:
                        return self.rectify_cam(c, img, ppm=1.5)
                    return straighten(c, img)
                cams.append((c.name, c.source, proc))
            srv = StreamServer(cams, port=self.store.stream_port, lan=self.store.stream_lan)
            try:
                srv.start()
            except OSError as e:
                self._say(f"Stream nicht möglich: {e}")
                on = False
            else:
                self.stream_server = srv
                host = "127.0.0.1"
                if self.store.stream_lan:
                    import socket
                    try:
                        host = socket.gethostbyname(socket.gethostname())
                    except OSError:
                        pass
                self._say(f"Stream läuft: http://{host}:{self.store.stream_port}/")
        elif not on and self.stream_server is not None:
            self.stream_server.stop()
            self.stream_server = None
            self._say("Stream beendet.")
        if self.store.stream_on != on:
            self.store.stream_on = on
            self.store.save()
        w = getattr(self.live, "stream", None) if self.live is not None else None
        if w is not None and w.isChecked() != on:
            w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(False)

    def shutdown(self):
        self.timer.stop()
        self.live_timer.stop()
        self.close_live()
        for r in self.rows:
            r.close_feed()
        if self.stream_server:
            self.stream_server.stop()
            self.stream_server = None
        from ..camera.live import stop_all
        stop_all()

    # ------------------------------------------------------------ dialogs
    def _run_pending(self, pending):
        for cam, what in pending:
            if what == "lens":
                self.calibrate_lens(cam)
            elif what == "align":
                self.calibrate(cam)

    def add_camera(self):
        from .camera_dialogs import AddCameraDialog
        dlg = AddCameraDialog(self.store.cameras, self)
        if dlg.exec():
            self.store.cameras = dlg.cams
            self.cameras_changed()
            if dlg.added:
                self._say("Kamera hinzugefügt. Als Nächstes: Linse kalibrieren, dann ausrichten.")

    def cameras_changed(self):
        """The list or a role changed: save and show it."""
        self.store.ensure_main()
        self.store.save()
        self._grid_cache.clear()
        self._fill_rows()

    def manage(self):
        from .camera_dialogs import ManageCamerasDialog
        dlg = ManageCamerasDialog(self.store, self, self)
        if dlg.exec():
            self._grid_cache.clear()
            self._fill_rows()
            self._run_pending(dlg.pending)

    def import_camera(self):
        p, _ = QFileDialog.getOpenFileName(self, "Kamera importieren", "", "AxolBeam-Kamera (*.lwcam)")
        if not p:
            return
        try:
            self.store.cameras.append(CameraConfig.import_file(p))
        except Exception as e:
            QMessageBox.warning(self, "Import", str(e))
            return
        self.store.ensure_main()
        self.store.save()
        self._fill_rows()

    def edit_camera(self, cam: CameraConfig):
        from .camera_dialogs import EditCameraDialog
        dlg = EditCameraDialog(cam, self, self)
        if dlg.exec():
            if cam.main:
                for c in self.store.cameras:
                    if c is not cam:
                        c.main = False
            self.store.ensure_main()
            self.store.save()
            self._grid_cache.clear()
            self._fill_rows()
            if dlg.action:
                self._run_pending([(cam, dlg.action)])

    def remove_camera(self, cam: CameraConfig):
        if QMessageBox.question(self, "Kamera", f"„{cam.name}“ entfernen?") == QMessageBox.Yes:
            self.store.cameras = [c for c in self.store.cameras if c is not cam]
            self.store.ensure_main()
            self.store.save()
            self._fill_rows()

    def export_camera(self, cam: CameraConfig):
        p, _ = QFileDialog.getSaveFileName(self, "Kamera exportieren", f"{cam.name}.lwcam",
                                           "AxolBeam-Kamera (*.lwcam)")
        if p:
            cam.export(p)
            self._say(f"Exportiert: {p}")

    def settings_dialog(self):
        from .camera_dialogs import CameraSettingsDialog
        was = (self.store.stream_on, self.store.stream_port, self.store.stream_lan)
        if CameraSettingsDialog(self.store, self).exec():
            self._grid_cache.clear()
            self._update_ppm()
            now = (self.store.stream_on, self.store.stream_port, self.store.stream_lan)
            if now != was:
                on = self.store.stream_on
                self.set_streaming(False)
                if on:
                    self.set_streaming(True)

    def import_calib(self):
        c = self.main_cam()
        if not c:
            return
        p, _ = QFileDialog.getOpenFileName(self, "calib.json", "", "Kalibrierung (*.json)")
        if not p:
            return
        try:
            c.add_alignment(OverviewCalibration.load(p), 0.0, os.path.basename(p),
                            bed=(self.host.doc.width, self.host.doc.height))
        except Exception as e:
            QMessageBox.warning(self, "Import", f"Nicht lesbar: {e}")
            return
        self.store.save()
        self._grid_cache.clear()
        self._fill_rows()
        note = c.alignment_note()
        self._say("Kalibrierung übernommen." + (f" {note}" if note else ""))

    def load_overlay_file(self):
        p, _ = QFileDialog.getOpenFileName(self, "Overlay", "", "Bilder (*.png *.jpg *.jpeg *.bmp)")
        if p:
            c = self.main_cam()
            self.canvas.set_overlay(QImage(p), self.op_o.value() / 100, c.adjust if c else (0, 0))
            self._overlay_image = qimage_to_array(QImage(p))

    def save_background(self):
        if self._overlay_image is None:
            QMessageBox.information(self, "Background", "Kein Overlay vorhanden.")
            return
        p, _ = QFileDialog.getSaveFileName(self, "Save Background Capture", "hintergrund.png", "PNG (*.png)")
        if p:
            array_to_qimage(self._overlay_image).save(p)
            self._say(f"Gespeichert: {p}")

    # -------------------------------------------------------------- lens
    def calibrate_lens(self, cam: CameraConfig | None = None, run=None):
        """run(dlg) -> accepted: shows the assistant (default: an own window; the setup wizard shows it inside)."""
        c = cam or self.cam()
        if not c:
            return
        if getattr(c, "kind", None) == "head":   # small card, the head moves over it (the board does not fit under it)
            from .head_lens_ui import HeadLensWizard
            dlg = HeadLensWizard(c, self.host, self)
        else:
            dlg = LensWizard(c, self)
        if (run(dlg) if run else dlg.exec()) and dlg.result is not None:
            if getattr(c, "kind", None) == "head" and c.lens and not self.replace_head_lens(c, dlg.result):
                self._say(t("headlens.kept"))
                return
            c.settings.update(dlg.image_settings())
            # remembers Rotate/Mirror of the pictures; alignments made with the old lens are fitted
            # to the new one (H1), then the camera position follows
            notes = c.set_lens(dlg.result, dlg.image_settings(), bed=(self.host.doc.width, self.host.doc.height))
            extra = self._after_alignment(c, None) if c.kind == "overview" and c.alignments else ""
            self.store.save()
            self._grid_cache.clear()
            self._drift.clear()
            self._fill_rows()
            if c.kind == "overview" and not c.alignments:
                tail = " Jetzt noch am Arbeitsbereich ausrichten (Align)."
            else:
                tail = "".join(f" {n}" for n in notes) + (f" {extra}" if extra else "")
            self._say("Linse gespeichert." + tail)

    def replace_head_lens(self, c: CameraConfig, new: dict) -> bool:
        ""
        def px(lens):
            v = lens.get("rms_px") if isinstance(lens, dict) else None
            return t("headlens.replace.unknown") if v is None else f"{float(v):.2f}".replace(".", ",")
        text = t("headlens.replace.ask", old=px(c.lens), new=px(new)) + (
            " " + t("headlens.replace.measured_in") if c.alignments else "")
        if os.environ.get("LASERWERK_NO_PROMPTS"):
            return True
        return QMessageBox.question(self, t("headlens.title"), text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    # --------------------------------------------------------- alignment
    def calibrate(self, cam: CameraConfig | None = None, run=None):
        c = cam or self.cam()
        if not c or c.kind == "other":
            return
        if c.kind == "overview":
            dlg = OverviewWizard(c, self.host, self, panel=self)
            if (run(dlg) if run else dlg.exec()) and dlg.result is not None:
                c.add_alignment(dlg.result, dlg.sample_height, bed_offset=self.bed_offset())
                extra = self._after_alignment(c, dlg.img)
                self._finish_align(extra)
        else:
            from .setup_wizard_ui import open_wizard        # the one place that measures the head camera (M11)
            try:
                open_wizard(self.host, page="headcal")
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "AxolBeam", t("headcal.open.failed", why=e))
            self._fill_rows()

    def _finish_align(self, extra: str = ""):
        self.store.save()
        self._grid_cache.clear()
        self._drift.clear()
        self._fill_rows()
        self._say("Ausrichtung gespeichert." + (f" {extra}" if extra else ""))

    def _after_alignment(self, c: CameraConfig, img: np.ndarray | None) -> str:
        """A new alignment: recompute the camera position (if it came from lens + alignment or is
        unknown) and move the fixed frame marks onto the new photo."""
        out = []
        if c.lens and (c.cam_height <= 0 or (c.pose or {}).get("from") == "lens+alignment"):
            from ..camera.pose import decide, pose_from_camera
            try:
                p = pose_from_camera(c)
                ok, _, use, verdict = decide(p, self.host.doc.width, self.host.doc.height, lens=c.lens,
                                             measured=(c.pose or {}).get("measured_mm"))
                if ok:
                    c.pose = {k: v for k, v in use.items() if k not in ("R", "centre")}
                    c.cam_height, c.nadir = use["height"], tuple(use["nadir"])
                    out.append(f"Kamerahöhe neu berechnet: {use['height']:.0f} mm." if verdict == "computed" else
                               f"Kamerahöhe {use['height']:.0f} mm (gemessen; Rechnung unsicher).")
                elif verdict == "need_measure":
                    out.append("Kamerahöhe nicht übernommen: die Linse ist unsicher – im Assistenten „Kamerahöhe & "
                               "Lage“ mit dem Zollstock gemessene Höhe eintragen.")
            except ValueError:
                pass
        if c.marks and img is not None:
            from ..camera import drift
            try:
                now, _ = drift.track(img, c.marks)
                if np.isnan(now).any():
                    raise ValueError("nicht alle gefunden")
                c.marks = drift.make_marks(img, now.tolist(), c.orient())
                out.append("Feste Marken übernommen.")
            except Exception:  # noqa: BLE001
                c.marks = None
                out.append("Feste Marken im neuen Foto nicht alle gefunden: bitte im Assistenten "
                           "„Kamerahöhe & Lage“ neu einmessen.")
        return " ".join(out)

    def height_wizard(self, cam: CameraConfig | None = None, run=None):
        """Assistant: camera position from lens + alignment, honeycomb offset, fixed frame marks."""
        c = cam or self.main_cam()
        if not c or c.kind != "overview":
            self._say("Der Assistent ist für die Übersichtskamera.")
            return
        from .camera_height import CameraHeightWizard
        dlg = CameraHeightWizard(c, self, self)
        if run(dlg) if run else dlg.exec():
            dlg.apply()
            self.store.save()
            self._grid_cache.clear()
            self._drift.clear()
            self._fill_rows()
            self.thickness_changed()
            self._say(dlg.summary())

    # ----------------------------------------------------------- head cam
    def _tile(self, cal: HeadCalibration, pos, img: np.ndarray, cam: CameraConfig | None = None, look: bool = False):
        """Lay one head picture on the bed. look: only to look at, its place towards the laser is not known
        (scan_head)."""
        c = cam or self.head_cam()
        self._tiles_for(look)
        below = [tile_place(it) for it in self.canvas.camera_tiles]
        return self._lay(self._tile_ready(cal, pos, img, c, self.overlap.value() / 100, below))

    def _look_without_camera(self) -> None:
        """The last head camera is gone: its picture only to look at goes too, and with it what it locks. A scan or
        its finishing that still runs comes first."""
        if not self.canvas.tiles_note or self.cameras("head"):
            return
        if self._scan_job is not None or self._evening:
            QTimer.singleShot(500, self, self._look_without_camera)
            return
        self.canvas.clear_camera_tiles()

    def _tiles_for(self, look: bool) -> None:
        """Before new pictures: never one only to look at beside one that is in its place."""
        note = t("scan.look.note") if look else ""
        if note != self.canvas.tiles_note:
            self.canvas.clear_camera_tiles()
            self.canvas.tiles_note = note

    @staticmethod
    def _tile_ready(cal: HeadCalibration, pos, img: np.ndarray, c: CameraConfig | None, overlap: float, below: list,
                    max_px: float = math.inf):
        """The picture as it goes onto the bed: (QImage with soft seams, small copy, how it lies, (h, w)). Without
        any widget, a scan calls it on its own thread. below: the pictures under it as (m, h, w), its own is added;
        max_px: larger ones are made smaller, so that many pictures do not fill the memory."""
        from ..camera.capture import array_to_qimage_alpha
        if c is not None:
            img = straighten(c, img)
        h, w = img.shape[:2]
        if (w, h) != tuple(cal.image_size):  # other resolution than at alignment
            if cal.image_size[0] * h != cal.image_size[1] * w:
                raise ValueError(t("still.aspect"))
            k = cal.image_size[0] / w
            cal = HeadCalibration(cal.mm_per_px * k, cal.rot_deg, cal.offset, (w, h))
        m = list(cal.qt_transform_params(pos))
        region = c.tile_region() if c is not None else None
        if region:
            x0, y0 = int(region[0] * w), int(region[1] * h)
            x1, y1 = int(region[2] * w), int(region[3] * h)
            if x1 - x0 > 4 and y1 - y0 > 4:
                img = np.ascontiguousarray(img[y0:y1, x0:x1])
                m[4] += m[0] * x0 + m[2] * y0
                m[5] += m[1] * x0 + m[3] * y0
        if img.ndim == 2:
            img = np.dstack([img] * 3)
        th, tw = img.shape[:2]
        side = min(bed_aligned_footprint((tw * cal.mm_per_px, th * cal.mm_per_px), cal.rot_deg))
        if th * tw > max_px:
            import cv2
            k = math.sqrt(max_px / (th * tw))
            nw, nh = max(8, int(tw * k)), max(8, int(th * k))
            img = cv2.resize(img[..., :3], (nw, nh), interpolation=cv2.INTER_AREA)
            m = [m[0] * tw / nw, m[1] * tw / nw, m[2] * th / nh, m[3] * th / nh, m[4], m[5]]
            th, tw = nh, nw
        m = tuple(m)
        alpha = seam_alpha(th, tw, m, below, overlap / 2 * side)
        below.append((m, th, tw))
        return array_to_qimage_alpha(img[..., :3], alpha), small_copy(img), m, (th, tw)

    def _lay(self, ready):
        """What _tile_ready() made, onto the bed: (item, small copy, how it lies, (h, w))."""
        q, small, m, size = ready
        self.canvas.add_camera_tile(q, m, self.op_h.value() / 100)
        item = self.canvas.camera_tiles[-1]
        item.setVisible(self.g_head.isChecked())
        return item, small, m, size

    def _even_out(self, laid, then=None, show: str | None = None):
        """Even brightness and colour over the pictures of one scan (camera/evenout.py), in colour or in black and
        white. laid: what _lay gave for each of them. show: "color" or "gray" as the user chose for this camera, None =
        what the photos suggest. The photos themselves are kept, so that the other one can be shown at any time.
        then(how) is called at the end: "ok", "failed" (the pictures stay as they are) or "cleared"."""
        there = set(self.canvas.camera_tiles)
        laid = [x for x in laid if x is not None and x[0] in there]
        if not laid:                                    # ended before its first photo: what lay there stays as it is
            if then is not None:
                then("ok")
            return
        self._scans.append({"laid": laid, "raw": None, "gray": False})
        self._show_scans(self._scans[-1:], show, then, highlight=not self._stop_scan)

    def show_scan_as(self, show: str) -> None:
        """The head overlay selector: "color" or "gray", kept for the camera and used for its next scans too."""
        if self._evening or self._scan_job is not None:
            self._say(t("camera.scan.wait"))
            return
        c = self.head_cam()
        if c is not None:
            c.settings["scan_show"] = show
            self.store.save()
        self._show_scans(list(self._scans), show, lambda how: how == "failed" and self._say(t("camera.scan.uneven")))

    def _show_scans(self, scans, show, then, highlight=False) -> None:
        """Reckoned on a thread of its own on small copies; the pictures change at the very end, a few at a time so
        that STOP answers at once also with thousands of them. No other scan starts and nothing is cleared meanwhile
        (_evening)."""
        done, canvas = self.runner.done, self.canvas
        begun = canvas.tiles_cleared
        self._evening = True

        def here(fn):
            """fn on the thread of the window; its result."""
            box, there = [], threading.Event()

            def call(_r, _e):
                try:
                    box.append((fn(), None))
                except Exception as e:  # noqa: BLE001 - raised again on the other thread
                    box.append((None, e))
                finally:
                    there.set()
            done.emit(call, None, None)
            there.wait(20)
            if not box:
                raise RuntimeError("the window does not answer")
            if box[0][1] is not None:
                raise box[0][1]
            return box[0][0]

        def gone() -> bool:
            return canvas.tiles_cleared != begun

        def swap(pics, before=None) -> bool:
            """[(item, picture)] onto the bed, for the window in portions of a few milliseconds. False: cleared."""
            at = 0

            def some() -> int:
                end, k = time.perf_counter() + 0.01, at
                while k < len(pics) and not gone():
                    if before is not None:
                        before.append((pics[k][0], pics[k][0].pixmap()))
                    canvas.change_camera_tile(*pics[k])
                    k += 1
                    if time.perf_counter() > end:
                        break
                return -1 if gone() else k
            while 0 <= at < len(pics):
                at = here(some)
            return at >= 0

        def work() -> str:
            from ..camera.capture import array_to_qimage_alpha
            new = []
            for scan in scans:
                laid, raw = scan["laid"], scan["raw"]
                small = [x[1] for x in laid]
                ev = measure_scan(small, [x[2] for x in laid], [x[3] for x in laid], show)
                if raw is None and ev is not None:      # the photos as they were taken
                    raw = [here(lambda it=x[0]: None if gone() else it.pixmap().toImage()) for x in laid]
                    if any(q is None for q in raw):
                        return "cleared"
                out = raw                               # nothing to gain, or not sure: they are shown as taken
                if ev is not None:
                    out = []
                    for i, q in enumerate(raw):
                        q = q.convertToFormat(QImage.Format_RGBA8888)
                        a = np.frombuffer(q.constBits(), np.uint8).reshape(q.height(), q.bytesPerLine() // 4, 4)
                        a = a[:, :q.width()]
                        out.append(array_to_qimage_alpha(ev.apply(i, a), a[..., 3]))
                new.append((scan, raw, out, bool(ev and ev.gray), coloured(small)))

            before = []                             # what is changed, as it was
            try:
                if not swap([(x[0], q) for scan, _r, out, *_n in new for x, q in zip(scan["laid"], out or ())], before):
                    return "cleared"
            except Exception:
                swap(before)                            # never half of them
                raise

            def change() -> str:
                if gone():
                    return "cleared"
                for scan, raw, _out, gray, _colour in new:
                    scan["raw"], scan["gray"] = raw, gray
                if new:
                    gray, colour = new[-1][3:]
                    self.display_mode.setCurrentIndex(int(gray))
                    self.display_mode.setEnabled(bool(colour or gray))
                    self.display_mode.setToolTip(t("camera.scan.gray" if show is None else "camera.scan.gray.chosen")
                                                 if gray else "")
                    if highlight and self.display_mode.isEnabled():
                        self._highlight_display()
                return "ok"
            return here(change)

        def run():
            try:
                how = work()
            except Exception:  # noqa: BLE001 - the scan itself is good, it only shows its tiles
                traceback.print_exc()
                how = "failed"

            def end(_r, _e):
                from shiboken6 import isValid
                if not isValid(self.state):         # closed meanwhile
                    return
                self._evening = False
                if then is not None:
                    then(how)
            try:
                done.emit(end, None, None)
            except RuntimeError:                    # the window is gone
                pass
        # not runner.run(): nothing here needs the head or the camera, so it must not hold up a job
        threading.Thread(target=run, daemon=True).start()

    def line(self, text: str) -> None:
        ""
        self._say(text)
        bar = getattr(getattr(self.host, "win", None) or self.host, "status_state", None)
        if bar is not None:
            bar.setText(text)
            bar.hint_until = time.monotonic() + 6.0     # the state of the laser comes five times a second

    def moving(self) -> str:
        """Does anything drive or work, as far as is known right now? "" = nothing; else the line to show, and then
        nothing further happens: no window, no reckoning. Right after a move began the last report can still say Idle:
        what is about to use the camera goes through when_still(), and the head drives only after first_drive.py."""
        win = getattr(self.host, "win", None) or self.host
        d = win.drv_now() if hasattr(win, "drv_now") else self.host.driver()
        if d is None:
            return t("camera.scan.busy") if getattr(win, "_connecting", False) else ""
        why = win.search_blocks(d) if hasattr(win, "search_blocks") else ""
        if why:
            return why
        if d.busy or hasattr(win, "_head_work") and win._head_work(d):
            return t("camera.scan.busy")
        state = str(getattr(getattr(d, "status", None), "state", "Idle"))
        return "" if state.startswith(("Idle", "Check", "Alarm", "Sleep")) else t("camera.scan.busy")

    def look(self) -> _Look:
        return _Look(self.host)

    def when_still(self, go) -> None:
        """The one way into everything that takes a picture, and again after every answer of the user: go() runs once a
        fresh report says that nothing drives. The window stays alive meanwhile, STOP above all; the buttons for
        pictures are off for that moment. Something drives, or no report comes: one line, and go() never runs."""
        if self._asking:                            # a second click while the first one still waits
            return
        why = self.moving()
        if why:
            self.line(why)
            return
        asked = self.look()
        if asked.fresh():                           # no connection: nothing can drive
            go()
            return
        self._asking = True
        off = [b for b in (self.b_update, self.b_here, self.b_sel, self.b_ws) if b.isEnabled()]
        for b in off:
            b.setEnabled(False)
        timer = QTimer(self)

        def look():
            ok, why = asked.fresh(), self.moving()
            if ok is None and not why and asked.holds():
                return
            timer.stop()
            timer.deleteLater()
            self._asking = False
            for b in off:
                b.setEnabled(True)
            if ok and not why:
                go()
            else:
                self.line(why or t("camera.scan.busy"))
        timer.timeout.connect(look)
        timer.start(40)

    def ask_head_orient(self, after=None, over=None) -> str:
        ""
        c = self.head_cam()
        if c is None or not c.head_orient_open():
            return ""
        why = t("camera.head.orient.open")
        if os.environ.get("LASERWERK_NO_PROMPTS"):
            return why
        busy = self.moving()                            # it blocks nothing, so what is known is enough
        if busy:
            return busy
        from shiboken6 import isValid
        if self._orient_box is not None and isValid(self._orient_box):
            self._orient_box.dropped = True             # asked from somewhere else now: it belongs in front of that
            self._orient_box.close()
        over = over or QApplication.activeWindow() or self.window()
        box = self._orient_box = QMessageBox(over)
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.setAttribute(Qt.WA_ShowWithoutActivating)
        box.setWindowTitle(t("camera.head.orient.title"))
        box.setText(t("camera.head.orient.ask", name=c.name))
        yes = box.addButton(t("camera.head.orient.yes"), QMessageBox.AcceptRole)
        no = box.addButton(t("camera.head.orient.no"), QMessageBox.DestructiveRole)
        later = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(later)
        box.setEscapeButton(later)
        box.dropped = False

        def looks() -> tuple:
            return self.head_cam() is c, c.source, c.kind, repr(c.orient()), c.head_orient_open()
        asked = looks()

        def look():
            if looks() != asked:
                box.dropped = True
                box.close()
        watch = QTimer(box)
        watch.timeout.connect(look)
        watch.start(150)

        def ended(_r):
            watch.stop()
            if self._orient_box is box:
                self._orient_box = None
            hit = box.clickedButton()
            if box.dropped or looks() != asked:         # it was about another picture than there is now
                return
            answered = hit in (yes, no)
            if answered:
                c.answer_head_orient(hit is yes)
                self.store.save()
            if after is not None:
                after(answered)
        box.finished.connect(ended)
        box.setWindowModality(Qt.NonModal)
        box.show()
        box.adjustSize()
        g = over.frameGeometry()                        # at the top: every STOP sits at the bottom or the right
        box.move(g.x() + max(0, (g.width() - box.width()) // 2), g.y() + 70)
        return why

    def _head(self):
        c = self.head_cam()
        return c, (c.head() if c else None)

    def scan_head(self):
        """(camera, calibration, only to look at) for a scan. Without a measuring-in the head camera may still scan
        with scale and turn out of its lens; everything that aligns asks _head() and stays shut."""
        c, cal = self._head()
        if cal or c is None:
            return c, cal, False
        cal = c.head_look()
        return c, cal, cal is not None

    def scan_look_info(self) -> str:
        """The rest about a scan only to look at, behind the i button; the height only when it does not fit."""
        c = self.head_cam()
        then = (c.lens or {}).get("z_mm") if c is not None else None
        win = getattr(self.host, "win", None) or self.host
        d = win.drv_now() if hasattr(win, "drv_now") else None     # only to look
        at = getattr(getattr(d, "status", None), "mpos", None)
        now = at[2] if at and len(at) > 2 and getattr(win, "z_reference", None) is not None else None
        if then is None or now is None:
            return t("scan.look.info") + " " + t("scan.look.height.unknown")
        if abs(now - then) > 1.0:
            return t("scan.look.info") + " " + t("scan.look.height.other", now=f"{now:.1f}".replace(".", ","),
                                                 then=f"{then:.1f}".replace(".", ","))
        return t("scan.look.info")

    def capture_here(self):
        given = Consent(self.host)
        self.when_still(lambda: self._capture_here(given))

    def _capture_here(self, given: Consent) -> None:
        why = self.ask_head_orient()
        if why:
            self.line(why)
            return
        c, cal = self._head()
        if not cal:
            self.line(t("camera.head.not_aligned"))
            return
        pos = self.host._to_ws(self.host.head_position())
        if pos is None:
            self.line(t("camera.head.no_position"))
            return
        self._say("Foto ...")
        warm = int(c.settings.get("warmup", 3))
        self.runner.run(lambda: self._focus_wrap(lambda: frame_from_feed(c.source, warm)),
                        lambda img, err: self.line(str(err)) if isinstance(err, NotNow) else
                        self._say(f"Kein Foto: {err}") if err else
                        (self._tile(cal, pos, img, c),
                         self._say(f"Bild bei X {pos[0]:.1f} Y {pos[1]:.1f} gesetzt. "
                                   + z_height.camera_note(self.host, c))),
                        given)

    def _focus_wrap(self, fn):
        """Focus Z: lift to the camera's focus height (relative) and back, only
        with a valid surface measurement."""
        c = self.head_cam()
        drv, _changed = click_driver(self.host)
        dz = float(c.focus_height or 0.0) if c else 0.0
        dev = getattr(self.host, "device", None)
        z_on = bool(dev is not None and getattr(dev, "enable_z", False))
        ok = bool(self.focus_z.isChecked() and dz and drv is not None and z_on
                  and getattr(self.host, "z_reference", None) is not None)
        if self.focus_z.isChecked() and dz and not ok:
            self.message.emit("Focus Z übersprungen: Z-Achse aus oder keine gültige Referenzmessung. Z bleibt unberührt.")
        job = getattr(_RUN, "job", None)

        def lost():                             # the head no longer stands where the surface was measured from
            if hasattr(self.host, "invalidate_reference"):
                self.host.invalidate_reference("Kamerafahrt abgebrochen, Z steht höher")
        if ok:
            try:
                with camera_move():             # the lift belongs to this camera work: revoked with its window
                    drv.jog(z=dz, feed=600)
                    drv.wait_idle()
            except Exception:                   # stopped on the way up: nobody knows how far it came
                lost()
                raise
        try:
            return fn()
        finally:
            # the way back down only while the work still counts: after a revoke or a STOP nothing drives, the
            # head then stays lifted (the safe side) and the reference no longer holds
            if ok and (job is None or not job["revoked"].is_set()):
                try:
                    with camera_move():
                        drv.jog(z=-dz, feed=600)
                        drv.wait_idle()
                except Exception:               # refused after a STOP ("Scan beenden" too), or stopped on the way
                    lost()
                    raise
            elif ok:
                lost()

    def capture_selection(self):
        b = self.host.selection_bounds()
        if not b:
            self.line(t("camera.scan.no_selection"))
            return
        m = 5.0
        self._scan((b[0] - m, b[1] - m, b[2] + m, b[3] + m), self.b_sel, "Selected")

    def capture_workspace(self):
        doc = self.host.doc
        self._scan((0.0, 0.0, doc.width, doc.height), self.b_ws, "Workspace", ask=True)

    def scan_area(self, rect) -> None:
        """The scan for a window that has already said how many pictures it takes (scan_dialog.py)."""
        self._scan(rect, self.b_ws, "Workspace")

    def clear_head_pictures(self) -> None:
        """Not while a scan runs or its pictures are still being finished."""
        if self._scan_job is not None or self._evening:
            self._say(t("camera.scan.no_clear"))
            return
        self.canvas.clear_camera_tiles()

    def stop_scan(self) -> None:
        if self._busy:
            self._scan(None, self.b_ws, "")         # a running scan: the same call ends it

    def scan_estimate(self, rect) -> tuple[int, float, str]:
        """(pictures, minutes, what stays uncovered at the edge or "") of a scan of rect."""
        return self._scan_size(self.scan_plan(rect, self.scan_head()[1]))

    def _scan_size(self, pos) -> tuple[int, float, str]:
        """The same of a plan that is just made."""
        edge = t("camera.scan.edge") if getattr(self, "scan_edge_open", False) else ""
        way = sum(np.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pos, pos[1:]))
        return len(pos), float(len(pos) * 1.2 + way / (self.host.jog_speed() / 60)) / 60, edge

    def scan_plan(self, rect, cal: HeadCalibration, overlap: float | None = None):
        doc = self.host.doc
        foot, shift = cal.footprint_mm(), (0.0, 0.0)
        c = self.head_cam()
        # without lens data only the middle of the picture is used (more pictures): say so once, before the scan
        self.scan_note = " ".join(x for x in (t("camera.scan.nolens") if c is not None and not c.lens else "",
                                              z_height.camera_note(self.host, c)) if x)
        if self.scan_note and hasattr(self, "_say"):
            self._say(self.scan_note)
        region = c.tile_region() if c is not None else None
        if region:      # only the cropped part goes onto the bed: the photos must lie that close together
            w, h = cal.image_size
            x0, x1, y0, y1 = (int(q) for q in (region[0] * w, region[2] * w, region[1] * h, region[3] * h))
            foot = ((x1 - x0) * cal.mm_per_px, (y1 - y0) * cal.mm_per_px)       # whole pixels, as _tile_ready cuts it
            mid = ((x0 + x1) / 2, (y0 + y1) / 2)
            shift = tuple(cal.pixel_to_world((0.0, 0.0), mid) - cal.pixel_to_world((0.0, 0.0), (w / 2, h / 2)))
        size, rot = foot, getattr(cal, "rot_deg", 0.0)
        foot = bed_aligned_footprint(size, rot)
        if overlap is None:
            overlap = self.overlap.value() / 100
        # travel stays inside the work area, even if the picture reaches over the edge
        how = (foot, overlap, (doc.width, doc.height), (cal.offset[0] + shift[0], cal.offset[1] + shift[1]))
        # counted before the list is made: a tiny field or a wrong scale would fill the memory here
        if math.prod(scan_grid(*rect, *how)) > SCAN_MAX:
            raise ValueError(t("camera.scan.too_many", n=SCAN_MAX))


        pos, self.scan_edge_open = reckon(lambda: scan_cover(rect, size, rot, *how[1:], foot))
        if len(pos) > SCAN_MAX:
            raise ValueError(t("camera.scan.too_many", n=SCAN_MAX))
        return pos

    def scanning(self, d=None) -> bool:
        """Does the head camera scan right now (on this connection)? Read from the work itself, never a flag somebody
        has to take back: its entry goes when its thread ends, however it ends (done, alarm, lost link, no picture),
        and after a STOP or a revoke nothing of it can drive any more."""
        job = self._scan_job
        return (job is not None and job in self.runner.jobs and not job["revoked"].is_set()
                and (d is None or d is job["drv"]) and getattr(job["drv"], "stop_count", 0) == job["stops"])

    SCAN_TOL = 0.1          # mm the head may stand beside the place a photo is put

    def _check_place(self, drv, target) -> None:
        """Before and after every photo, asked now: the picture goes onto the bed at `target`, so the head has to
        stand there."""
        st = drv.query_status()
        at = st.mpos
        if st.state != "Idle" or not at or any(not abs(a - b) <= self.SCAN_TOL for a, b in zip(at, target)):
            raise RuntimeError(t("camera.scan.moved"))

    def _scan(self, rect, button, label, ask=False):
        if self._busy:
            self._stop_scan = True
            # the connection the scan began on; another one that came since is not touched
            drv = self._scan_job["drv"] if self._scan_job is not None else self.host.driver()
            if drv is not None:
                try:
                    drv.jog_cancel()
                except Exception:
                    pass
            return
        if self._evening:                               # the picture before this one is still being finished
            self.line(t("camera.scan.wait"))
            return
        self.when_still(lambda: self._scan_ask(rect, button, label, ask))

    def _scan_ask(self, rect, button, label, ask) -> None:
        """The head stands: the plan and the questions, each answer followed by when_still()."""
        why = (t("camera.scan.wait") if self._evening else "") or self.ask_head_orient()
        if why:
            self.line(why)
            return
        c, cal, look = self.scan_head()
        if not cal or self.host.driver() is None:
            self.line(t("camera.head.not_aligned") if not cal else t("scan.why.offline"))
            return
        drv = self.host.driver()
        given = Consent(self.host)                  # a STOP, another drive or link from here on ends it
        stops = given.stops
        source, name = c.source, c.name             # the camera this scan was asked for, also in the background

        def taken() -> str:
            """After an answer of the user: only so that nobody is asked in vain, first_drive.py has the last word."""
            return t("camera.drive.changed") if not given.holds() else t("camera.scan.busy") if self._busy \
                else t("camera.scan.wait") if self._evening else ""
        # as it is now, to the last picture: changed in the panel meanwhile, the pictures would no longer fit the plan
        overlap, shot = self.overlap.value() / 100, copy.deepcopy(c)
        show = shot.settings.get("scan_show")           # colour or black and white, once chosen for this camera
        try:
            self._asking = True                     # the window lives on meanwhile: no second scan begins
            pos = self.scan_plan(rect, cal, overlap)
            _n, minutes, edge = self._scan_size(pos)
        except ValueError as e:
            self._say(str(e))
            return
        finally:
            self._asking = False
        if edge:
            self._say(edge)
        if look:
            self._say(t("scan.look.note"))
        speed = self.host.jog_speed()

        def ask_first():
            why = taken()
            if why:
                self.line(why)
            elif QMessageBox.question(self, label, t("scan.ask", n=len(pos), time=duration(minutes * 60))
                                      + ("\n\n" + edge if edge else "")
                                      + ("\n\n" + self.scan_note if getattr(self, "scan_note", "") else "")
                                      + ("\n\n" + t("scan.look.note") if look else "")
                                      ) == QMessageBox.Yes:
                why = taken()
                self.line(why) if why else self.when_still(sure)

        def sure():
            why = taken()
            if why:
                self.line(why)
            elif self.host.confirm_real(t("scan.drive.what"), beam=False):
                start()

        def start():
            why = taken()
            if why:
                self.line(why)
                return
            if (c.source, c.name) != (source, name):    # edited behind the questions
                self.line(t("scan.changed"))
                return
            self._busy, self._stop_scan = True, False
            old = button.text()
            button.setText("Stop")
            warm = int(c.settings.get("warmup", 3))
            runner = self.runner
            laid = []
            # pictures of the other kind (only to look at or not) go with the first photo and are no neighbours
            other = self.canvas.tiles_note != (t("scan.look.note") if look else "")
            below = [] if other else [tile_place(it) for it in self.canvas.camera_tiles]
            max_px = SCAN_PX / max(1, len(pos))

            def lay(ready, i):
                self._tiles_for(look)                       # never both kinds, and the note with its pictures
                laid.append(self._lay(ready))
                self._say(f"Bild {i + 1} / {len(pos)}")

            def stopped() -> bool:
                return self._stop_scan or getattr(drv, "stop_count", 0) != stops

            def work():
                for i, (x, y) in enumerate(pos):
                    if stopped():
                        break
                    target = self.host._to_machine((x, y))
                    with camera_move():             # raises when the window of this work was closed meanwhile
                        drv.jog_to(*target, speed)
                        drv.wait_idle()
                    time.sleep(0.3)  # let the picture settle
                    if stopped():
                        break
                    self._check_place(drv, target)
                    img = self._focus_wrap(lambda: frame_from_feed(source, warm))
                    if stopped():
                        break
                    self._check_place(drv, target)
                    ready = self._tile_ready(cal, (x, y), img, shot, overlap, below, max_px)
                    runner.done.emit(lambda r, e, args=(ready, i): lay(*args), None, None)
                return len(pos)

            def done(n, err):
                self._busy, self._scan_job = False, None
                button.setText(old)
                if isinstance(err, NotNow):                     # it has not begun
                    self.line(str(err))
                    return
                if stopped() or err:                            # said at once; the pictures there are still get even
                    self._say(t("camera.scan.stopped") if stopped() else t("camera.scan.failed", why=err))
                    self._even_out(laid, lambda how: how == "failed" and self._say(t("camera.scan.uneven")), show)
                    return
                self._say(t("camera.scan.evening"))

                def end(how):                                   # done is said when the picture stands
                    self._say({"ok": "Fertig." + (" " + edge if edge else ""), "failed": t("camera.scan.uneven"),
                               "cleared": t("camera.scan.cleared")}[how])
                self._even_out(laid, end, show)
            self.runner.run(work, done, given)
            self._scan_job = self.runner.last_job
        # a drive may have begun while the plan was made: a question would lie over the STOP of the main window
        why = taken()
        self.line(why) if why else self.when_still(ask_first if ask else sure)

    # --------------------------------------------------------- image tools
    def capture_image(self, cam: CameraConfig, calibrated: bool):
        """Insert the current picture of a camera as an image object."""
        if calibrated and cam.kind == "overview" and not self._positioning_height([cam]):
            return
        doc = self.host.doc
        source = cam.source

        def done(img, err):
            if err or img is None or self.host.doc is not doc or cam.source != source:
                self._say(t("still.failed"))
                return
            self._insert_capture(cam, calibrated, img)
        self.runner.run(lambda: frame_from_feed(source), done)

    def _insert_capture(self, cam, calibrated, img):
        doc = self.host.doc
        if calibrated and cam.kind == "overview" and self.calibration(cam) is not None:
            img = self.rectify_cam(cam, img)
            w_mm, h_mm = doc.width, doc.height
            cx, cy = doc.width / 2 + cam.adjust[0], doc.height / 2 + cam.adjust[1]
        else:
            img = straighten(cam, img) if calibrated else apply_image_settings(img, cam.settings)
            k = min(doc.width * 0.5 / img.shape[1], doc.height * 0.5 / img.shape[0])
            w_mm, h_mm, cx, cy = img.shape[1] * k, img.shape[0] * k, doc.width / 2, doc.height / 2
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        array_to_qimage(img).save(buf, "PNG")
        data = base64.b64encode(bytes(buf.data())).decode()
        s = Shape("bitmap", self.host.current_layer, (1, 0, 0, 1, cx, cy), {"data": data, "w": w_mm, "h": h_mm})
        self.host.add_shapes([s])
        self._say("Kamerabild als Bild-Objekt eingefügt.")

    def _source_image(self, role: str):
        """(picture, px per mm, shift) of the overlay of a role for tracing."""
        doc = self.host.doc
        if role == "overview":
            img = self._overlay_image
            if img is None:
                return None
            c = self.main_cam()
            return img, img.shape[1] / doc.width, (c.adjust if c else (0.0, 0.0))
        if not self.canvas.camera_tiles or self.canvas.tiles_note:
            return None
        ppm = 4.0      # render the head tiles of the whole bed into one picture
        W, H = int(doc.width * ppm), int(doc.height * ppm)
        out = QImage(W, H, QImage.Format_RGB888)
        out.fill(QColor(0, 0, 0))
        p = QPainter(out)
        from PySide6.QtGui import QTransform
        p.setTransform(QTransform(ppm, 0, 0, -ppm, 0, H))
        for t in self.canvas.camera_tiles:
            p.save()
            p.setTransform(t.transform(), True)
            p.drawPixmap(0, 0, t.pixmap())
            p.restore()
        p.end()
        return qimage_to_array(out), ppm, (0.0, 0.0)

    def trace(self, role: str):
        if role != "overview" and (self._evening or self._scan_job is not None):
            self._say(t("camera.scan.wait"))            # half a scan, or one whose pictures still change
            return
        if role != "overview" and self.canvas.camera_tiles and self.canvas.tiles_note:
            self._say(t("scan.look.trace"))         # the lines would lie beside the real thing
            return
        src = self._source_image(role)
        if src is None:
            QMessageBox.information(self, "Trace", "Erst ein Overlay aufnehmen.")
            return
        dlg = TraceDialog(self)
        if not dlg.exec():
            return
        self.trace_to_doc(src, dlg.threshold(), dlg.dark.isChecked())

    def trace_to_doc(self, src, threshold=None, dark=True) -> int:
        polys = self.trace_polylines(src[0], src[1], src[2], threshold, dark)
        if not polys:
            self._say("Nichts gefunden.")
            return 0
        s = Shape("path", self.host.current_layer, (1, 0, 0, 1, 0, 0),
                  {"subpaths": [{"pts": [tuple(map(float, p)) for p in poly], "closed": True} for poly in polys]})
        self.host.add_shapes([s])
        self._say(f"{len(polys)} Umrisse nachgezeichnet.")
        return len(polys)

    def trace_polylines(self, img, ppm, shift, threshold=None, dark=True):
        from ..camera.detect import image_to_bed, trace_contours
        doc = self.host.doc
        return [image_to_bed(p, ppm, doc.height, shift)
                for p in trace_contours(img, threshold, min_len_px=8 * ppm, tol_px=max(0.5, 0.15 * ppm), dark=dark)]

    @staticmethod
    def _over_rows():
        from . import i18n_de

        def t(d, e):
            return d if i18n_de.LANGUAGE != "en" else e
        return (("img:photo", t("Overlay aktualisieren", "Update overlay"),
                 t("Die Übersichtskamera fotografiert das Material und legt das Bild unter die Arbeitsfläche. So siehst "
                   "du genau, wo dein Werkstück liegt, und kannst die Zeichnung darauf platzieren.",
                   "The overview camera photographs the material and puts the picture under the work area, so you see "
                   "where the workpiece lies and can place the drawing on it.")),
                ("img:live", "Live", t("Das Bild wird laufend erneuert statt nur einmal.",
                                       "The picture is renewed continuously instead of once.")),
                ("img:trace", t("Konturen übernehmen", "Trace outlines"),
                 t("Zieht die Umrisse im Foto als Linien nach, zum Beispiel für eine Schablone.",
                   "Traces the outlines in the photo as lines, for example for a template.")),
                ("img:clear", t("Overlay entfernen", "Remove overlay"), t("Entfernt das Foto wieder von der Arbeitsfläche.",
                                                      "Removes the photo from the work area again.")),
                ("img:plate", t("Werkstück erkennen und andeuten", "Detect workpiece"),
                 t("Findet das Brett im Foto und zeichnet einen gestrichelten Umriss darum. Er wird nie gelasert.",
                   "Finds the board in the photo and draws a dashed outline around it. It is never burnt.")),
                ("img:view", t("Ansicht auf das Werkstück begrenzen", "Limit the view"),
                 t("Zeigt nur den Bereich um das erkannte Werkstück statt der ganzen Fläche.",
                   "Shows only the area around the detected workpiece instead of the whole bed.")),
                ("img:opacity", t("Deckkraft", "Opacity"), t("Wie stark das Foto durchscheint: unten nach links ziehen "
                                                             "macht es blasser.", "How strongly the photo shows.")),
                ("img:park", t("Kopf vorher fahren", "Park head first"),
                 t("Der Kopf fährt vor dem Foto aus dem Bild, damit er nichts verdeckt.",
                   "The head moves out of the picture first so it hides nothing.")),
                ("img:height", t("Kamerahöhe und Lage", "Camera height"),
                 t("Assistent: rechnet die Kamerahöhe aus, damit das Foto für jede Plattenstärke maßstäblich stimmt.",
                   "Assistant: works out the camera height so the photo is true to scale for any plate thickness.")))

    # ------------------------------------------- workpiece frame (a drawing aid)
    def _wp_auto_changed(self, on):
        from ..core.usersettings import settings
        settings().setValue("wp_auto", bool(on))
        if on:
            self._auto_workpiece()
        else:
            self.canvas.set_workpiece(None)

    def _wp_limit_changed(self, on):
        from ..core.usersettings import settings
        settings().setValue("wp_limit", bool(on))
        self.canvas.limit_to_workpiece(bool(on))

    def _auto_workpiece(self):
        """After a photo: find the workpiece (rectangle, otherwise its outline) and show it as a light dashed frame.
        Silent when nothing clear is found: then there is no frame and the whole work area stays."""
        if not self.g_over.isChecked() or not self.ck_wp.isChecked():
            return
        img = self._overlay_image
        if img is None:
            self.canvas.set_workpiece(None)
            return
        try:
            from ..camera.detect import find_plate
            doc = self.host.doc
            why = {}
            pts = find_plate(img, img.shape[1] / doc.width, doc.height, info=why, any_shape=True)
            if pts is None:
                self.canvas.set_workpiece(None)
                self._say(f"Kein Werkstück erkannt ({why.get('why', 'unklar')}).")
                return
            c = self.main_cam()
            if c:
                pts = pts + np.array(c.adjust)
            self.canvas.set_workpiece([tuple(p) for p in pts])
            self.canvas.limit_to_workpiece(self.ck_wp_limit.isChecked())
            xs, ys = pts[:, 0], pts[:, 1]
            self._say(f"Werkstück erkannt: etwa {xs.max() - xs.min():.0f} × {ys.max() - ys.min():.0f} mm, "
                      "als Umriss angedeutet (nur eine Hilfe, wird nicht gelasert).")
        except Exception as e:  # noqa: BLE001 - a drawing aid must never break the photo
            self._say(f"Werkstückerkennung übersprungen: {e}")

    def find_plate(self):
        img = self._overlay_image
        if img is None:
            QMessageBox.information(self, "Material", "Erst „Update Overlay“.")
            return None
        from ..camera.detect import find_plate
        doc = self.host.doc
        why = {}
        corners = find_plate(img, img.shape[1] / doc.width, doc.height, info=why)
        if corners is None:
            self._say(f"Kein Material eindeutig erkannt ({why.get('why', 'unklar')}). Es wurde keine Form angelegt.")
            return None
        c = self.main_cam()
        if c:
            corners = corners + np.array(c.adjust)
        w = float(np.linalg.norm(corners[1] - corners[0]))
        h = float(np.linalg.norm(corners[2] - corners[1]))
        self.host.add_shapes([polygon_shape(corners, TOOL_LAYER_T1)])
        self._say(f"Material {w:.0f} × {h:.0f} mm erkannt, Umriss auf T1 (wird nie gelasert).")
        return corners

    # --------------------------------------------------- snapshot, record
    def snapshot(self, cam=None, folder=None, notify=None):
        c = copy.deepcopy(cam or self.main_cam() or self.cam())
        if not c:
            return
        say = notify or self._say
        say(t("still.wait"))

        def work():
            img = frame_from_feed(c.source)
            target = folder or os.path.join(os.path.expanduser("~"), "Pictures", "AxolBeam")
            os.makedirs(target, exist_ok=True)
            safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in c.name)
            p = os.path.join(target, f"{safe}_{time.time_ns()}.jpg")
            from ..camera.live import encode_jpeg
            data = encode_jpeg(apply_image_settings(img, c.settings), 92)
            with open(p, "xb") as fh:
                fh.write(data)
            return t("still.saved", path=p, w=img.shape[1], h=img.shape[0])
        self.runner.run(work, lambda msg, err: say(t("still.failed") if err else msg))

class TraceDialog(QDialog):
    """Simple trace: threshold (automatic or fixed), dark or light objects."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Trace")
        f = QFormLayout(self)
        self.auto = QCheckBox("Schwelle automatisch")
        self.auto.setChecked(True)
        self.th = QSlider(Qt.Horizontal)
        self.th.setRange(1, 254)
        self.th.setValue(128)
        self.dark = QCheckBox("Dunkle Gegenstände auf hellem Grund")
        self.dark.setChecked(True)
        f.addRow(self.auto)
        f.addRow("Threshold", numbered(self.th))
        f.addRow(self.dark)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def threshold(self):
        return None if self.auto.isChecked() else self.th.value()
