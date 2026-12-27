""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import glas_dialog
from .camera_assign import LiveView
from .first_drive import Consent
from .texts import t

MARGIN = 5.0                    # mm around the selection, as the button "Selected" of the camera panel
MIN_SIDE = 5.0                  # mm: a smaller frame was a click, not a frame


def cameras(panel) -> list:
    """What can scan: every overview camera that is shown (its eye) and the head camera."""
    head = panel.head_cam()
    return [c for c in panel.cameras("overview") if c.include] + ([head] if head is not None else [])


def same(cam) -> tuple:
    """What the user sees and chooses by: edited in place, it is another camera."""
    return cam.name, cam.source, cam.kind


def aligned(panel, cam) -> bool:
    """Ready for a picture; the head camera also with its lens alone, then only to look at (panel.scan_head)."""
    return bool((cam.head() or cam.head_look()) if cam.kind == "head" else panel.calibration(cam) is not None)


def drives_first(win, cam) -> bool:
    """The photo of this overview camera moves the head out of the picture first (its own setting)."""
    return cam.kind == "overview" and bool(cam.park) and win.drv_now() is not None


def photo(win, cam) -> None:
    """The photo of an overview camera. When the head drives for it, that is asked like every drive at the real laser,
    and nothing else may be on its way."""
    if not drives_first(win, cam) or not aligned(win.camera_panel, cam):
        win.camera_panel.update_overlay(cam, park=False)    # not asked: a connection that comes now drives nothing
        return
    seen, panel = same(cam), win.camera_panel

    why = panel.moving()
    if not why:
        given = Consent(win)
        back = win.camera_panel.store.return_head
        if not win._confirm_real(t("scan.park.back" if back else "scan.park.what"), beam=False):
            return
        if same(cam) != seen:
            win.status_state.setText(t("scan.changed"))
            return
        # behind the question the way back may have been switched on; all the rest is looked at before the drive
        if win.camera_panel.store.return_head == back:
            win.camera_panel.update_overlay(cam, park=True, consent=given)
            return
    panel.line(why or t("scan.changed"))


def scan(win) -> None:
    """A click on "Scannen"; while the head camera scans the same click ends it."""
    panel = win.camera_panel
    if panel.scanning():
        panel.stop_scan()
        return
    if panel._busy:                                 # a photo is on its way
        return
    old = getattr(win, "_scan_dialog", None)
    if old is not None:
        if old.picker is not None:
            old._finish_pick()
            return
        old.raise_()
        old.activateWindow()
        return
    panel.when_still(lambda: _scan(win))


def _scan(win) -> None:
    # the window comes after the question; nothing drives
    if not win.camera_panel.ask_head_orient(lambda _ok: win.camera_panel.when_still(lambda: choose(win))):
        choose(win, straight=True)


def choose(win, straight: bool = False) -> None:
    """The window with the cameras. straight: just clicked, so a single overview camera takes its photo at once."""
    panel = win.camera_panel
    if panel.scanning() or getattr(win, "_scan_dialog", None) is not None:
        return
    cams = cameras(panel)
    if not cams:
        panel.line(t("scan.none"))
        return
    if straight and len(cams) == 1 and cams[0].kind == "overview" and aligned(panel, cams[0]):
        photo(win, cams[0])                         # not aligned yet: the window offers that
        return
    dlg = win._scan_dialog = ScanDialog(win, cams)
    dlg.show()


class FramePicker(QWidget):
    """Temporary input layer over the real bed. Never forward a click to a drawing or positioning tool."""

    def __init__(self, dialog):
        self.canvas = dialog.win.canvas
        vp = self.canvas.viewport()
        super().__init__(vp)
        self.dialog = dialog
        self.start = self.end = None
        self.setGeometry(vp.rect())
        vp.installEventFilter(self)
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.hint = QLabel(t("scan.draw"), self)
        self.hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hint.setStyleSheet(glas_dialog.notice_style("attention", 15))
        self.hint.setWordWrap(True)
        self.hint.move(8, 8)
        self.show()
        self.raise_()
        self.setFocus()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
        return False

    def resizeEvent(self, ev):
        w = max(1, min(440, self.width() - 16))
        self.hint.resize(w, max(36, self.hint.heightForWidth(w)))

    def point(self, ev):
        q = self.canvas.mapToScene(ev.position().toPoint())
        doc = self.dialog.win.doc
        return QPointF(max(0., min(doc.width, q.x())), max(0., min(doc.height, q.y())))

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.start = self.end = self.point(ev)
            self.hint.hide()
            self.update()

    def mouseMoveEvent(self, ev):
        if self.start is not None:
            self.end = self.point(ev)
            self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.RightButton:
            self.dialog._finish_pick()
        elif ev.button() == Qt.LeftButton and self.start is not None:
            r = QRectF(self.start, self.point(ev)).normalized()
            if r.width() >= MIN_SIDE and r.height() >= MIN_SIDE:
                self.dialog._finish_pick(r.getCoords())
            else:
                self.start = None
                self.hint.show()
                self.update()

    def event(self, ev):
        if ev.type() in (QEvent.ShortcutOverride, QEvent.KeyPress) and ev.key() == Qt.Key_Escape:
            ev.accept()
            if ev.type() == QEvent.KeyPress:
                self.dialog._finish_pick()
            return True
        return super().event(ev)

    def paintEvent(self, ev):
        if self.start is None:
            return
        p = QPainter(self)
        p.setPen(QPen(QColor("#04FBFE"), 2))
        p.setBrush(QColor(4, 251, 254, 35))
        p.drawRect(QRectF(self.canvas.mapFromScene(self.start), self.canvas.mapFromScene(self.end)).normalized())


class ScanDialog(glas_dialog.GlasBackground, QDialog):
    def __init__(self, win, cams: list):
        from .glas_cards import sheet
        super().__init__(win)
        self.win, self.panel, self.cams = win, win.camera_panel, cams
        self._shown = [same(c) for c in cams]
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setModal(False)
        self.setWindowTitle(t("scan.title"))
        self.setStyleSheet(sheet() + "QLabel { background: transparent; }")
        prefs = getattr(win, "prefs", {}) or {}
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 14, 22, 16)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(glas_dialog.title_label(t("scan.which" if len(cams) > 1 else "scan.title")), 1)
        self.b_info = glas_dialog.InfoButton()
        top.addWidget(self.b_info)
        v.addLayout(top)
        info = self.info = glas_dialog.info_box()
        info.setText(t("scan.info"))
        self.b_info.toggled.connect(info.setVisible)
        self.b_info.toggled.connect(lambda _on: self._fit())
        v.addWidget(info)
        self.hint = glas_dialog.NoticeLabel(kind="note", px=16)
        v.addWidget(self.hint)

        # ---- the cameras, each with its live picture; the last choice is chosen again
        self.cam_group = QButtonGroup(self)
        self.cam_buttons: list[QPushButton] = []
        self.views: list[LiveView] = []
        self.notes: list = []
        last = next((i for i, c in enumerate(cams) if c.name == prefs.get("scan_camera")), None)
        if last is None:
            last = next((i for i, c in enumerate(cams) if c.main), 0)
        row = QHBoxLayout()
        row.setSpacing(12)
        for i, c in enumerate(cams):
            b = self._chip(self.cam_group, c.name)
            b.setChecked(i == last)
            self.cam_buttons.append(b)
            if len(cams) == 1:
                b.hide()
                continue
            col = QVBoxLayout()
            view = LiveView(c.source)
            view.setFixedSize(210, 130)
            view.view.setCursor(Qt.PointingHandCursor)
            view.view.installEventFilter(self)              # a click on the picture chooses it too
            self.views.append(view)
            note = glas_dialog.body_label(self._note(c))
            self.notes.append((note, c))
            note.setFixedWidth(210)
            col.addWidget(view)
            col.addWidget(b)
            col.addWidget(note)
            col.addStretch(1)
            row.addLayout(col)
        row.addStretch(1)
        v.addLayout(row)

        # ---- the area, only for the head camera
        self.area_box = QWidget()
        a = QVBoxLayout(self.area_box)
        a.setContentsMargins(0, 0, 0, 0)
        a.setSpacing(8)
        a.addWidget(glas_dialog.title_label(t("scan.area"), 11))
        self.area_group = QButtonGroup(self)
        self.area = {k: self._chip(self.area_group, t("scan.area." + k)) for k in ("bed", "own", "selection")}
        chips = QHBoxLayout()
        for b in self.area.values():
            chips.addWidget(b)
        chips.addStretch(1)
        a.addLayout(chips)
        doc = win.doc
        self.picker = None
        self.area["own"].pressed.connect(self._remember_mode)
        self.area["own"].clicked.connect(self._pick)
        self.count = glas_dialog.body_label("")
        a.addWidget(self.count)
        self.focus_note = glas_dialog.NoticeLabel(kind="attention", px=15)
        self.focus_note.setText(t("scan.focus_note"))
        a.addWidget(self.focus_note)
        self.focus_action = QPushButton(t("scan.focus_action"))
        self.focus_action.setAutoDefault(False)
        self.focus_action.clicked.connect(self._focus)
        a.addWidget(self.focus_action, 0, Qt.AlignLeft)
        self.look = glas_dialog.body_label(t("scan.look.note"))
        self.look.setStyleSheet(glas_dialog.notice_style("note", 16))
        a.addWidget(self.look)
        v.addWidget(self.area_box)
        own = prefs.get("scan_frame")
        self.own = self._inside(own) if isinstance(own, (list, tuple)) and len(own) == 4 else None
        self.area["own" if self.own and prefs.get("scan_area") == "own" else "bed"].setChecked(True)
        if prefs.get("scan_area") == "selection" and self._selection() is not None:
            self.area["selection"].setChecked(True)

        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = QPushButton(t("scan.cancel"))
        cancel.setObjectName("ghost")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.b_go = QPushButton(t("scan.go"))
        self.b_go.setObjectName("primary")
        self.b_go.setAutoDefault(False)
        from .head_pad import StepButton
        self.b_home = StepButton(self.refresh, self)
        self.b_home.hide()
        self.b_go.setDefault(False)
        self.b_go.clicked.connect(self._go)
        foot.addWidget(cancel)
        foot.addWidget(self.b_home)
        foot.addWidget(self.b_go)
        v.addLayout(foot)

        self._planned: tuple | None = None
        self._refused = ""
        self._look = True                                   # opened from when_still(): the head stands at this moment
        self._silent = False
        self._reckoning = self._gone = False
        for b in self.cam_buttons + list(self.area.values()):
            b.toggled.connect(lambda _on: self.refresh())
        self.timer = QTimer(self)                           # connection, zero run and selection change beside us
        self.timer.timeout.connect(self.refresh)
        self.timer.start(300)
        self.finished.connect(self._closed)
        self.refresh()
        self._look = None

    def _chip(self, group, text: str) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName("chip")
        b.setCheckable(True)
        b.setAutoDefault(False)
        if group is not None:
            group.addButton(b)
        return b

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.MouseButtonPress:
            for view, b in zip(self.views, self.cam_buttons):
                if obj is view.view:
                    b.setChecked(True)
        return super().eventFilter(obj, ev)

    # ------------------------------------------------------------ state
    def _note(self, c) -> str:
        if not aligned(self.panel, c):
            return t("scan.not_aligned")
        if c.kind == "head":
            return t("scan.kind.head")
        return t("scan.kind.overview.park" if drives_first(self.win, c) else "scan.kind.overview")

    def camera(self):
        return next(c for c, b in zip(self.cams, self.cam_buttons) if b.isChecked())

    def _inside(self, r) -> tuple | None:
        """Cut to the bed; None when nothing worth a photo is left."""
        try:
            x0, y0, x1, y1 = (float(q) for q in r)
        except (TypeError, ValueError):
            return None
        doc = self.win.doc
        r = (max(0.0, x0), max(0.0, y0), min(float(doc.width), x1), min(float(doc.height), y1))
        return r if r[2] - r[0] >= MIN_SIDE and r[3] - r[1] >= MIN_SIDE else None

    def _selection(self) -> tuple | None:
        b = self.win.selection_bounds()
        return self._inside((b[0] - MARGIN, b[1] - MARGIN, b[2] + MARGIN, b[3] + MARGIN)) if b else None

    def mode(self) -> str:
        return next(k for k, b in self.area.items() if b.isChecked())

    def area_mm(self) -> tuple | None:
        k = self.mode()
        if k == "selection":
            return self._selection()
        return self._inside(self.own if k == "own" else (0.0, 0.0, self.win.doc.width, self.win.doc.height))

    def _focus(self):
        from .glas_controls import ControlButtons
        controls = self.win.findChild(ControlButtons)
        if controls and controls.b_zref.isEnabled():
            self.reject()
            controls.b_zref.click()

    def _remember_mode(self):
        self._previous = self.mode()

    def _pick(self):
        self.hide()
        self.win.activateWindow()
        self.picker = FramePicker(self)

    def _clear_picker(self):
        if self.picker is not None:
            self.picker.hide()
            self.picker.deleteLater()
            self.picker = None

    def _finish_pick(self, r=None):
        self._clear_picker()
        if r is None:
            self.area[self._previous].setChecked(True)
        else:
            self._drawn(r)
        if not self._gone:
            self.show()
            self.raise_()
            self.activateWindow()
            self.refresh()
            self._fit()

    def _drawn(self, r) -> None:
        self.own = r
        self.area["own"].setChecked(True)
        self.refresh()

    def why(self) -> str:
        """Why the head camera cannot scan now ("" = it can). The panel and the driver check again."""
        d = self.win.drv_now()                      # only to look: driver() sets the travel limits anew
        if d is None:
            return t("scan.why.offline")
        if d.busy or self.win._head_work(d):
            return t("camera.scan.busy")
        if self.panel._evening:
            return t("camera.scan.wait")
        block = self.win.search_blocks(d)
        if block:
            return block
        from .head_pad import head_hint
        if self.win.need_home():
            self._needs_home = head_hint(self.win)[1] == "home"
            return t("scan.why.home")
        return head_hint(self.win)[0]

    def _stands(self) -> bool:
        """The plan takes time in the thread of the window, so each new one only on a fresh report."""
        if self._look is True:
            return True
        if self._look is None or not (self._look.fresh() or self._look.holds()):
            self._silent = self._look is not None           # no answer the last time: said until there is one
            self._look = self.panel.look()
        ok = bool(self._look.fresh())
        self._silent = self._silent and not ok
        return ok

    def refresh(self) -> None:
        if self.picker is not None or self._reckoning:
            return
        now = cameras(self.panel)
        if len(now) != len(self.cams) or any(a is not b for a, b in zip(now, self.cams)) \
                or [same(c) for c in now] != self._shown:
            self.win.status_state.setText(t("scan.changed"))    # another list of cameras: what is shown is gone
            self.reject()
            return
        c = self.camera()
        ready = aligned(self.panel, c)
        head = c.kind == "head" and ready
        changed = self.area_box.isHidden() == head
        self.area_box.setVisible(head)
        self.area["selection"].setEnabled(self._selection() is not None)
        for note, cam in self.notes:                # connected or not decides whether the head drives for the photo
            said = self._note(cam)
            if said != note.text():
                note.setText(said)
                changed = True
        self._needs_home = False
        why, waits = "", False
        look = head and self.panel.scan_head()[2]
        said = t("scan.info") + ("\n\n" + self.panel.scan_look_info() if look else "")
        if said != self.info.text() or self.look.isHidden() == look:
            self.info.setText(said)
            self.look.setVisible(look)
            changed = True
        if head:
            from . import z_height
            from .glas_controls import ControlButtons
            show_focus = not look and z_height.of(self.win).state(self.win.device) != z_height.VALID
            controls = self.win.findChild(ControlButtons)
            offer = bool(show_focus and controls and controls.b_zref.isEnabled()
                         and not controls.b_zref.isHidden() and self.win.drv_now() and not self.win.need_home())
            changed |= self.focus_note.isHidden() == show_focus or self.focus_action.isHidden() == offer
            self.focus_note.setVisible(show_focus)
            self.focus_action.setVisible(offer)
            r = self.area_mm()
            why = self.panel.moving()
            if why:                                 # nothing is reckoned while the head drives: STOP comes first
                self._planned = self._look = None
                self.count.setText("")
            elif r is None:
                self._planned = None
                self.count.setText("")
                why = t("scan.draw" if self.mode() == "own" else "scan.why.selection")
            else:
                # everything the plan is made of, a new alignment or another crop of the picture too
                key = (r, c.name, self.panel.overlap.value(), self.win.jog_speed(), self.win.doc.width,
                       self.win.doc.height, c.tile_region(), repr(self.panel.scan_head()[1].to_dict()))
                if key != self._planned and not self._stands():
                    self._planned, self._refused, waits = None, "", True
                    why = t("camera.scan.busy") if self._silent else ""
                    self.count.setText("")
                elif key != self._planned:
                    self._planned, self._refused, self._look = key, "", None
                    self.b_home.setEnabled(False)
                    self.b_go.setEnabled(False)
                    self._reckoning = True
                    try:
                        n, minutes, edge = self.panel.scan_estimate(r)
                        if self._gone:                  # closed meanwhile
                            return
                    except ValueError as e:             # too many pictures
                        if self._gone:
                            return
                        self._refused = str(e)
                        self.count.setText("")
                    else:
                        size = f"{r[2] - r[0]:.0f} × {r[3] - r[1]:.0f} mm"
                        said = t("scan.count.one" if n == 1 else "scan.count", size=size, n=n,
                                 minutes=max(1, round(minutes)))
                        self.count.setText(said + (" " + edge if edge else ""))
                    finally:
                        self._reckoning = False
                why = why or self._refused
            why = why or self.why()
        elif not ready:
            why = t("scan.align_first")
        due = head and self._needs_home
        self.b_home.offer(self.win.laser.homeRequested.emit, t("hint.home"), due and not waits)
        self.b_home.setVisible(due)
        self.b_go.setVisible(not due)
        self.hint._kind = "attention" if head and why and not waits else "note"
        self.b_go.setText(t("scan.go" if ready else "scan.align"))
        self.b_go.setEnabled(not (head and (why or waits)))
        changed = changed or self.hint.isHidden() == bool(why)
        self.hint.setText(why)
        self.hint.setVisible(bool(why))
        if changed:
            self._fit()

    def _fit(self) -> None:
        QTimer.singleShot(0, self, self._resize)

    def _resize(self) -> None:
        """As high as the wrapped lines need; adjustSize() would count them as one line each."""
        lay = self.layout()
        lay.activate()
        w = max(460, lay.sizeHint().width())
        h = lay.totalHeightForWidth(w)
        self.setMinimumSize(w, h)
        self.resize(w, h)

    # ------------------------------------------------------------ the answer
    def _go(self) -> None:
        self.refresh()
        if not self.isVisible() or not self.b_go.isVisible() or not self.b_go.isEnabled():
            return
        c, panel, r = self.camera(), self.panel, self.area_mm()
        ready = aligned(panel, c)
        if ready:
            self.win.set_pref_only("scan_camera", c.name)
            if c.kind == "head":
                self.win.set_pref_only("scan_area", self.mode())
                if self.own:
                    self.win.set_pref_only("scan_frame", [round(q, 1) for q in self.own])
        self.accept()                                       # its live pictures end before the camera is used
        if not ready:
            panel.calibrate(c)
        elif c.kind == "head":
            panel.scan_area(r)
        else:
            photo(self.win, c)

    def _closed(self, *_a) -> None:
        self._clear_picker()
        self.timer.stop()
        self._gone = True
        for view in self.views:
            view.stop()
        self.win._scan_dialog = None
