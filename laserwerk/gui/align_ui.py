"""Print and Cut and the circle centre: places on the workpiece are always set the same way (head_pad.HeadPad):
drive there, "here", take back. Nothing here burns."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core import tools12 as T
from . import burn_place
from .glas_dialog import InfoButton
from .head_pad import HeadPad, StepButton
from .texts import bind, t
from .tool_window import Picture, ToolDialog, smooth
from .wizard_base import WARN, Page, WizardBase

DOC_KEYS, REAL_KEYS = ("doc_a", "doc_b"), ("real_a", "real_b")
MIN_GAP = 5.0               # marks closer than this give no usable direction


def _outline(doc, limit: int = 4000) -> list:
    """The drawing as polylines for a small picture (never more points than a picture can show)."""
    out, n = [], 0
    for s in doc.shapes:
        try:
            for pts, closed in s.polylines(0.3):
                pts = [(float(q[0]), float(q[1])) for q in pts]
                if closed and pts:
                    pts.append(pts[0])
                out.append(pts)
                n += len(pts)
        except Exception:  # noqa: BLE001 - a picture (bitmap) without outline: its box
            b = s.bounds()
            if b:
                out.append([(b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]), (b[0], b[1])])
                n += 5
        if n > limit:
            break
    return out


class DrawingPicture(Picture):
    """The bed with the drawing and the chosen marks. With ``xform`` the drawing glides onto the workpiece."""

    PERIOD = 4.0
    REST = 0.6

    def __init__(self, win, parent=None):
        super().__init__(230, parent)
        self.win = win
        self.lines: list = []
        self.marks: list = []                   # numbered, in the drawing
        self.real: list = []                    # numbered, on the workpiece
        self.candidate = None                   # box of the selected shape: what "this shape" would take
        self.xform = None

    def reload(self) -> None:
        self.lines = _outline(self.win.doc)
        self.update()

    def draw(self, p, r, pal):
        w, h = max(1.0, float(self.win.doc.width)), max(1.0, float(self.win.doc.height))
        # look at what matters: the drawing and the marks, not the whole empty bed
        pts = [q for ln in self.lines for q in ln] + list(self.marks) + list(self.real)
        if pts:
            x0, x1 = min(q[0] for q in pts), max(q[0] for q in pts)
            y0, y1 = min(q[1] for q in pts), max(q[1] for q in pts)
            pad = max(12.0, 0.12 * max(x1 - x0, y1 - y0))
            x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
        else:
            x0, y0, x1, y1 = 0.0, 0.0, w, h
        k = min(r.width() / (x1 - x0), r.height() / (y1 - y0))
        ox = r.center().x() - (x0 + x1) / 2 * k
        oy = r.center().y() + (y0 + y1) / 2 * k

        def at(q):
            return QPointF(ox + q[0] * k, oy - q[1] * k)

        p.setClipRect(r.adjusted(-8, -8, 8, 8))
        p.setPen(QPen(pal["grid"], 1))
        p.setBrush(pal["bed"])
        p.drawRect(QRectF(at((0, h)), at((w, 0))))
        p.setBrush(Qt.NoBrush)
        m = (1, 0, 0, 1, 0, 0)
        if self.xform:
            # hold, glide, hold: from the drawing to the place on the workpiece
            u = smooth((self.phase - 0.2) / 0.4)
            m = tuple(a + (b - a) * u for a, b in zip(m, self.xform))

        def tr(q):
            return m[0] * q[0] + m[2] * q[1] + m[4], m[1] * q[0] + m[3] * q[1] + m[5]

        def path(turned):
            pp = QPainterPath()
            for ln in self.lines:
                for i, q in enumerate(ln):
                    pt = at(tr(q) if turned else q)
                    pp.lineTo(pt) if i else pp.moveTo(pt)
            return pp
        if self.xform:
            ghost = QColor(pal["soft"])
            ghost.setAlpha(70)
            p.setPen(QPen(ghost, 1, Qt.DashLine))
            p.drawPath(path(False))
        p.setPen(QPen(pal["accent"] if self.xform else pal["text"], 1.4))
        p.drawPath(path(True))
        if self.candidate:
            b = self.candidate
            c, d = at((b[0], b[3])), at((b[2], b[1]))
            p.setPen(QPen(pal["accent"], 2, Qt.DashLine))
            p.drawRect(QRectF(c, d).adjusted(-5, -5, 5, 5))
        for i, q in enumerate(self.real):
            self._cross(p, at(q), i + 1, pal["warn"], 9, ring=True)
        for i, q in enumerate(self.marks):
            self._cross(p, at(tr(q)), i + 1, pal["ok"], 7, number=not self.xform)

    @staticmethod
    def _cross(p, c, n, col, size, ring=False, number=True):
        p.setPen(QPen(col, 2))
        p.drawLine(c - QPointF(size, 0), c + QPointF(size, 0))
        p.drawLine(c - QPointF(0, size), c + QPointF(0, size))
        if ring:
            p.drawEllipse(c, size + 3, size + 3)
        if number:
            p.drawText(c + QPointF(size + 5, -size + 2), str(n))


class PrintCutDialog(WizardBase):
    """Three pages: two marks in the drawing, the same two on the workpiece, align. The window stays open beside
    the main window (not modal), because the marks are clicked there. The marks live in win.print_cut."""

    TITLE = "printcut.title"

    def __init__(self, win):
        self.win = win
        super().__init__(win)
        self.setProperty("lw_no_i18n", True)
        self.setModal(False)
        self.resize(760, 640)
        self.b_finish.setText(t("printcut.align.go"))
        for b in (self.b_close, self.b_back, self.b_next, self.b_finish):
            b.setAutoDefault(False)
        self.b_step = StepButton(self._live)    # the one thing to do on a page, in the place of Next until it is done
        self.nav.insertWidget(self.nav.indexOf(self.b_next), self.b_step)
        bind(self.b_back, "back.tip", "toolTip")
        self.b_next.setObjectName("primary")
        self.b_finish.setObjectName("primary")
        self._t = QTimer(self)
        self._t.timeout.connect(self._live)
        self._t.start(300)
        self.start()

    # ---------------------------------------------------------------- marks
    @property
    def pc(self) -> dict:
        return self.win.print_cut

    def _marks(self, keys) -> list:
        """The marks set so far, in order (the second only counts with the first)."""
        out = []
        for k in keys:
            if self.pc.get(k) is None:
                break
            out.append(tuple(self.pc[k]))
        return out

    def _drop_old(self) -> bool:
        """The drawing was edited since the first mark: the marks no longer fit it, so they are set again."""
        if self.busy or not self._marks(DOC_KEYS) or self.win.print_cut_current():
            return False
        for k in (*DOC_KEYS, *REAL_KEYS, "drawing"):
            self.pc.pop(k, None)
        self.go("doc")
        self.say(t("printcut.changed"), WARN)
        return True

    def _undo(self, keys) -> None:
        for k in reversed(keys):
            if self.pc.get(k) is not None:
                self.pc[k] = None
                break
        self.say("")
        self._live()

    # ---------------------------------------------------------------- pages
    def make_pages(self):
        return [Page("doc", "printcut.page.doc", build=self._page_doc, enter=self._enter_doc,
                     headline="printcut.doc.head", done=lambda: len(self._marks(DOC_KEYS)) == 2,
                     can_leave=lambda: True if len(self._marks(DOC_KEYS)) == 2 else t("printcut.doc.need")),
                Page("real", "printcut.page.real", build=self._page_real, enter=self._live,
                     headline="printcut.real.head", done=lambda: len(self._marks(REAL_KEYS)) == 2,
                     can_leave=lambda: True if len(self._marks(REAL_KEYS)) == 2 else t("printcut.real.need")),
                Page("align", "printcut.page.align", build=self._page_align, enter=self._enter_align,
                     headline="printcut.align.head")]

    @staticmethod
    def _wrap(text="") -> QLabel:
        lab = QLabel(text)
        lab.setWordWrap(True)
        return lab

    def _page_doc(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.doc_text = self._wrap()
        top.addWidget(self.doc_text, 1)
        i = InfoButton()
        top.addWidget(i, 0, Qt.AlignTop)
        v.addLayout(top)
        info = self._wrap()
        bind(info, "printcut.info")
        info.hide()
        i.toggled.connect(info.setVisible)
        v.addWidget(info)
        self.active = QWidget()
        a = QHBoxLayout(self.active)
        a.setContentsMargins(0, 0, 0, 0)
        lab = QLabel()
        bind(lab, "printcut.active")
        a.addWidget(lab, 1)
        self.b_reset = QPushButton()
        bind(self.b_reset, "printcut.reset")
        self.b_reset.setAutoDefault(False)
        self.b_reset.clicked.connect(self.reset)
        a.addWidget(self.b_reset)
        v.addWidget(self.active)
        self.pic = DrawingPicture(self.win)
        v.addWidget(self.pic, 1)
        return w

    def _page_real(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.real_text = self._wrap()
        v.addWidget(self.real_text)
        self.pad = HeadPad(self.win, self, fire=True)
        self.nav.insertSpacing(1, 24)           # not a slip away from "Schließen"
        self.nav.insertWidget(2, self.pad.b_stop)       # outside the part that scrolls, see _next_state
        v.addWidget(self.pad.hint)
        self.b_cam = QPushButton()
        bind(self.b_cam, "printcut.camera")
        bind(self.b_cam, "printcut.camera.tip", "toolTip")
        self.b_cam.setAutoDefault(False)
        self.b_cam.clicked.connect(self.camera)
        self.pad.side.addWidget(self.b_cam)
        v.addWidget(self.pad, 1)
        return w

    def _page_align(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.align_text = self._wrap()
        v.addWidget(self.align_text)
        self.align_pic = DrawingPicture(self.win)
        v.addWidget(self.align_pic, 1)
        self.align_check = self._wrap()
        v.addWidget(self.align_check)
        self.scale = QCheckBox()
        bind(self.scale, "printcut.align.scale")
        self.scale.toggled.connect(self._enter_align)
        v.addWidget(self.scale)
        self.align_start = self._wrap()
        v.addWidget(self.align_start)
        return w

    # ---------------------------------------------------------------- page 1
    def _enter_doc(self):
        self.pic.reload()
        self._live()

    def _selected_box(self):
        return self.win.selection_bounds()

    def take_doc(self) -> None:
        if self._drop_old():
            return
        b, have = self._selected_box(), self._marks(DOC_KEYS)
        if not b or len(have) >= 2:
            return
        c = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        if have and math.dist(c, have[0]) < MIN_GAP:
            self.say(t("printcut.doc.near"), WARN)
            return
        if not have:
            if not self.win.print_cut_current():            # places measured for another state of the drawing
                for k in REAL_KEYS:
                    self.pc.pop(k, None)
            self.pc["drawing"] = self.win.drawing_key()     # the marks count for this drawing only
        self.pc[DOC_KEYS[len(have)]] = c
        self.say("")
        self._live()

    def reset(self) -> None:
        self.pc.clear()
        self.say(t("printcut.reset.done"))
        self.win.alignment_gone(t("printcut.reset.done"))
        self._live()

    # ---------------------------------------------------------------- page 2
    def take_real(self) -> None:
        if self._drop_old():
            return
        have = self._marks(REAL_KEYS)
        pos = self.pad.position()
        if pos is None or len(have) >= 2 or not self.pad.still():
            return
        if have and math.dist(pos, have[0]) < MIN_GAP:
            self.say(t("printcut.doc.near"), WARN)
            return
        self.pc[REAL_KEYS[len(have)]] = (float(pos[0]), float(pos[1]))
        self.say("")
        self._live()

    def camera(self) -> None:
        self.set_busy(True)
        self.say(t("printcut.camera.busy"))
        msg = self.win.camera_print_cut(done=self._camera_done)
        if msg:                                 # nothing was started
            self._camera_done(msg, False)

    def _camera_done(self, msg: str, ok: bool) -> None:
        self.set_busy(False)
        self.say(msg, "#35c46a" if ok else WARN)
        self._live()
        self.refresh()

    # ---------------------------------------------------------------- page 3
    def _enter_align(self, *_):
        dm, rm = self._marks(DOC_KEYS), self._marks(REAL_KEYS)
        if len(dm) < 2 or len(rm) < 2:
            return
        fit = T.alignment_report(*dm, *rm)
        xf = T.align_two_points(*dm, *rm, self.scale.isChecked())
        self.align_pic.marks, self.align_pic.real, self.align_pic.xform = dm, rm, xf
        self.align_pic.reload()
        num = lambda v, n: f"{v:.{n}f}".replace(".", t("number.point"))   # noqa: E731
        self.align_text.setText(t("printcut.align.text", deg=num(fit["angle"], 1), dx=num(fit["dx"], 1), dy=num(fit["dy"], 1)))
        good = abs(fit["real_length"] - fit["doc_length"]) <= max(0.5, 0.005 * fit["doc_length"])
        self.align_check.setText(t("printcut.align.good" if good else "printcut.align.off",
                                   doc=num(fit["doc_length"], 1), real=num(fit["real_length"], 1)))
        self.align_check.setStyleSheet("QLabel { color: %s; font-weight: 600; }" % ("#35c46a" if good else WARN))
        self.align_start.setText("" if self.win.laser.start_from.currentData() == "absolute" else t("printcut.align.start"))

    def on_finish(self) -> bool:
        try:
            self.win.print_cut_align(self.scale.isChecked())
        except ValueError as e:
            self.say(str(e), WARN)
            return False
        return True

    # ---------------------------------------------------------------- live state
    def _live(self) -> None:
        if self.page is None or not hasattr(self, "pic") or self._drop_old():
            return
        dm, rm = self._marks(DOC_KEYS), self._marks(REAL_KEYS)
        if self.page.key == "align" and (len(dm) != 2 or len(rm) != 2):
            # STOP invalidates the measured pair even when the preview is already visible.
            self.align_pic.marks, self.align_pic.real, self.align_pic.xform = [], [], None
            self.align_pic.update()
            self.align_text.clear()
            self.align_check.clear()
            self.go("real" if len(dm) == 2 else "doc")
            return
        if self.page.key == "doc":
            n = min(len(dm) + 1, 2)
            box = self._selected_box()
            full = len(dm) == 2
            self.doc_text.setText(t("printcut.doc.all") if full else t("printcut.doc.text", n=n))
            self.b_step.offer(self.take_doc, t("printcut.doc.take", n=n), bool(box))
            self.active.setVisible(bool(self.pc.get("xform")))
            self.pic.marks, self.pic.candidate = dm, None if full else box
            self.pic.update()
        elif self.page.key == "real":
            n = min(len(rm) + 1, 2)
            full = len(rm) == 2
            self.real_text.setText(t("printcut.real.all") if full else t("printcut.real.text", n=n))
            still = self.pad.still() and not self.busy
            self.b_step.offer(self.take_real, t("printcut.real.take", n=n), still, None if full else self.pad)
            cam, cal = self.win.camera_panel._head()        # still to be asked about: the click asks
            self.b_cam.setVisible(bool(cal or cam is not None and cam.head_orient_open()))
            self.b_cam.setEnabled(still)
            self._hints(dm, rm)

        self._next_state()

    def _next_state(self) -> None:
        """Next takes the place of the step button once the page is complete: never two main buttons at a time."""
        if self.page is None:
            return
        self.pad.b_stop.setVisible(self.page.key == "real")
        full = self.page.can_leave is None or self.page.can_leave() is True
        last = self.page.key == "align"
        self.b_step.setVisible(not full and not last)
        self.b_next.setVisible(full and not last)
        self.b_next.setEnabled(full and not self.busy)
        self.b_back.setEnabled(not self.busy and (self.page.key != "doc" or bool(self._marks(DOC_KEYS))))

    def back(self):
        """One step back: first the last mark of this page, then the page before."""
        keys = {"doc": DOC_KEYS, "real": REAL_KEYS}.get(self.page.key if self.page else "")
        if keys and self._marks(keys) and not self.busy:
            self._undo(keys)
            return True
        return super().back()

    def refresh(self):
        super().refresh()
        self._next_state()

    def _hints(self, dm, rm) -> None:
        """On the bed: the marks set (tick), and where the next one should be about (it breathes)."""
        m = self.pad.map
        marks = list(rm)
        if len(rm) < 2 and len(dm) == 2:
            i = len(rm)
            sh = (rm[0][0] - dm[0][0], rm[0][1] - dm[0][1]) if rm else (0.0, 0.0)
            q = (dm[i][0] + sh[0], dm[i][1] + sh[1])
            if 0 <= q[0] <= m.bed[0] and 0 <= q[1] <= m.bed[1]:
                marks.append(q)
        m.marks = marks
        m.done = set(range(len(rm)))
        m.selected = len(rm) if len(marks) > len(rm) else -1
        m.pulse(m.selected >= 0)
        m.update()

    def confirm_close(self) -> bool:
        self.pad.halt()                         # closing while the camera drives: stop first
        return True

    def done(self, r):
        self._t.stop()
        if hasattr(self, "pad"):
            self.pad.stop()
        super().done(r)

    def closeEvent(self, e):  # noqa: N802 - Qt API
        super().closeEvent(e)
        if e.isAccepted():
            self._t.stop()
            self.pad.stop()


class CenterFinderDialog(ToolDialog):
    """Three points on the edge of a round part give its centre; then the head can go there."""

    WIDTH = 680

    def __init__(self, win):
        super().__init__(win, "center")
        self.setModal(False)
        self.pts: list = []
        self._of = None                         # burn_place.ground at the first point
        self.center, self.radius = None, 0.0
        self.pad = HeadPad(win, self, fire=True)
        self.pad.setMinimumHeight(300)
        self.pad.map.overlay = self._circle
        self.keep_stop(self.pad.b_stop)
        self.body.addWidget(self.pad.hint)
        self.body.addWidget(self.pad, 1)
        self.b_undo = self.button("wizard.back", self.undo)
        bind(self.b_undo, "back.tip", "toolTip")
        self.b_main = StepButton(self._live)
        self.foot.addWidget(self.button("tool.close", self.close))
        self.foot.addStretch(1)
        self.foot.addWidget(self.b_undo)
        self.foot.addWidget(self.b_main)
        self._t = QTimer(self)
        self._t.timeout.connect(self._live)
        self._live()

    def take(self, pos=None) -> None:
        pos = pos or (self.pad.position() if self.pad.still() else None)
        if pos is None or len(self.pts) >= 3:
            return
        if any(math.dist(pos, q) < 1.0 for q in self.pts):
            self.say(t("align.mark.near"))
            return
        self._look()                            # a STOP or a zero run since the last one: begins anew
        if not self.pts:
            self._of = burn_place.ground(self.win, self.pad._driver())
        self.pts.append((float(pos[0]), float(pos[1])))
        self._solve()

    def undo(self) -> None:
        if self.pts:
            self.pts.pop()
        self._solve()

    def _solve(self) -> None:
        self.center = None
        self.say("")
        if len(self.pts) == 3:
            try:
                self.center, self.radius = T.circle_from_3(*self.pts)
            except ValueError:
                pass                            # the sentence on top says what to do
            else:
                num = lambda v: f"{v:.1f}".replace(".", t("number.point"))  # noqa: E731
                self.say(t("center.result", x=num(self.center[0]), y=num(self.center[1]), d=num(2 * self.radius)), "ok")
                if not self._reachable():
                    self.say(t("center.outside"))
        self._live()

    def _look(self) -> None:
        """The points count together only while the bed is counted as at the first one."""
        d = self.pad._driver()
        if self.pts and not (burn_place.holds(self._of, self.win, d) if d is not None
                             else self._of == burn_place.ground(self.win, d)):
            self.pts.clear()
            self.center = None
            self.say(t("center.again"))

    def _reachable(self) -> bool:
        c = self.center
        return c is not None and 0 <= c[0] <= self.win.doc.width and 0 <= c[1] <= self.win.doc.height

    def go(self) -> None:
        self._look()
        if self._reachable():
            self.pad.drive_to(self.center)

    def _live(self) -> None:
        self._look()
        n = len(self.pts)
        still = self.pad.still()
        self.text.setText(t("center.step", n=n + 1) if n < 3 else t("center.done" if self.center else "center.line"))
        self.b_undo.setVisible(n > 0)
        if n < 3:
            self.b_main.offer(self.take, t("center.take", n=n + 1), still, self.pad)
        else:
            self.b_main.offer(self.go, t("center.go"), still and self._reachable(), self.pad)
        m = self.pad.map
        m.marks, m.done, m.selected = list(self.pts), set(range(n)), -1
        m.update()

    def _circle(self, p, m, pal) -> None:
        if self.center is None:
            return
        c, e = m.point(*self.center), m.point(self.center[0] + self.radius, self.center[1])
        r = abs(e.x() - c.x())
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pal["accent"], 2, Qt.DashLine))
        p.drawEllipse(c, r, r)
        p.setPen(QPen(pal["accent"], 3))
        p.drawLine(c - QPointF(9, 0), c + QPointF(9, 0))
        p.drawLine(c - QPointF(0, 9), c + QPointF(0, 9))

    def showEvent(self, e):
        super().showEvent(e)
        self.pad.resume()                       # the window is kept and shown again
        self._t.start(300)

    def hideEvent(self, e):
        self._t.stop()
        self.pad.stop()
        super().hideEvent(e)


__all__ = ["CenterFinderDialog", "DrawingPicture", "PrintCutDialog"]


class CameraSearchDialog(QDialog):
    """While the head camera looks for the marks: where the head is, and STOP. Nothing else can be clicked, so the
    head drives for the search only. It closes by itself when the search has ended; closing it by hand is a STOP."""

    def __init__(self, win):
        super().__init__(win)
        self._ended = False
        self.setWindowModality(Qt.ApplicationModal)
        bind(self, "printcut.camera.title", "windowTitle")
        v = QVBoxLayout(self)
        text = QLabel()
        text.setWordWrap(True)
        bind(text, "printcut.camera.text")
        v.addWidget(text)
        self.pad = HeadPad(win, self)
        self.pad.arrows.hide()                  # only the bed with the head, and STOP
        v.addWidget(self.pad, 1)
        self.resize(560, 420)

    def finish(self) -> None:
        self._ended = True
        self.pad.stop()
        self.close()
        self.deleteLater()

    def reject(self) -> None:                   # Esc, and the cross of the window as well (QDialog.closeEvent)
        if self._ended:
            super().reject()
        else:
            self.pad.halt()
