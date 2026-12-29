"""Auftrag fortsetzen as a short assistant: one or two sentences and a picture per step,
details behind the (i) button. The expert view (ResumeDialog) opens as a page of the same window."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from ..core import regmarks
from . import z_height
from .fresh_button import FreshButton
from .glas_dialog import (GlasBackground, InfoButton, NoticeLabel, StepBar, T, body_label, heading_label, info_box,
                          title_label)
from .glas_scenes import SceneWidget
from .head_pad import StepButton, head_hint
from .mark_finder import MarkFinder, MarkView
from .number_field import numbered
from .texts import t as _tx
from .winfit import PageStack, fit_resize, wizard_body



class ResumeWizard(GlasBackground, QDialog):
    def __init__(self, win, cand: dict, expert):
        super().__init__(win)
        self.win, self.cand, self.expert = win, cand, expert
        self.aligned = bool(cand.get("aligned"))
        self.setWindowTitle(_tx("alignment.title") if self.aligned else "Auftrag fortsetzen")
        self.setMinimumWidth(520)
        self.marks = [tuple(m) for m in (cand.get("marks") or [])]
        self.can_find = len(self.marks) >= regmarks.MIN_MARKS       # one mark alone does not tell the turn
        self._pic = None                        # (straightened picture, pixels per mm) for all pages
        self.moved = False
        self._ref_ok = False
        self._height_step = "blocked"
        self._missing_picture = False
        self._home_due = False
        self._photo_id = 0
        self._park_pending = False
        self.shift = (0.0, 0.0)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        v.setContentsMargins(22, 14, 22, 20)
        v.setSpacing(10)
        self.title = title_label(_tx("alignment.title") if self.aligned else T("Resume job"))
        top.addWidget(self.title)
        self.b_i = InfoButton()
        self.b_i.toggled.connect(self._glas_info_toggle)
        top.addWidget(self.b_i)
        top.addStretch(1)
        b_x = QPushButton("✕")
        b_x.setFlat(True)
        b_x.setFixedWidth(34)
        b_x.setToolTip(T("Later"))
        b_x.clicked.connect(self.close)
        self._expert_stop = QWidget()
        stop = QHBoxLayout(self._expert_stop)
        stop.setContentsMargins(0, 0, 0, 0)
        self._expert_stop.hide()
        top.addWidget(self._expert_stop)
        top.addWidget(b_x)
        self.setMinimumWidth(640)
        v.addLayout(top)
        self.stack = PageStack()
        content = wizard_body(v, self.stack)
        content.addWidget(self.stack, 1)
        self._messages = {}
        self.info = info_box()
        content.addWidget(self.info)
        self.b_expert = QPushButton(T("Open all settings"))
        self.b_expert.clicked.connect(self._open_expert)
        self.b_expert.setVisible(False)
        content.addWidget(self.b_expert, 0, Qt.AlignLeft)
        self._stop_row = QHBoxLayout()          # below what scrolls: STOP by hand is in sight on every screen
        v.addLayout(self._stop_row)
        self.steps = StepBar(4 if self.aligned else 6)
        row = QHBoxLayout()
        self.b_back = QPushButton("Zurück")
        self.b_back.setToolTip(_tx("back.tip"))
        self.b_back.clicked.connect(self._back)
        self.b_step = StepButton(self._refresh)     # what this page needs first, in the place of "Weiter"
        self.b_step.hide()
        self.b_next = FreshButton("Weiter")         # on the last page it starts the laser: never by a double click
        self.b_next.clicked.connect(self._next)
        b_later = QPushButton("Später")
        b_later.clicked.connect(self.close)
        self.b_next.setObjectName("primary")
        row.addWidget(self.steps)
        row.addStretch(1)
        row.addWidget(b_later)
        row.addWidget(self.b_back)
        row.addWidget(self.b_step)
        row.addWidget(self.b_next)
        self._footer = row
        v.addLayout(row)
        self._build()
        # A registered drawing already answered the placement question at Start.
        self.i = 1 if self.aligned else 0
        self._show(self.i)
        fit_resize(self, 760, 760)
        self._t = QTimer(self)
        self._t.timeout.connect(self._refresh)
        self._t.start(500)

    # ------------------------------------------------------------------ pages
    def _page(self, kind, text, extra=None):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        gt = self._glas_texts()[self.stack.count()]
        sc = SceneWidget(("stop", "ready", "moved", "frame", "found", "go", "found")[self.stack.count()])
        if extra is not None:
            sc.setMaximumHeight(150)
        l.addWidget(sc)
        heading = heading_label(gt[0])
        l.addWidget(heading)
        if self.stack.count() == 3:
            self._frame_title = heading
        idx = self.stack.count()
        body = body_label(gt[1])
        sc.setVisible(idx not in (3, 6))    # here the camera picture itself is the picture
        l.addWidget(body)
        self._bodies = getattr(self, "_bodies", {})
        self._scenes = getattr(self, "_scenes", {})
        self._bodies[idx], self._scenes[idx] = body, sc
        self._messages[idx] = NoticeLabel(kind="note")
        l.addWidget(self._messages[idx])
        if extra is not None:
            l.addWidget(extra, 1 if idx in (3, 5, 6) else 0)    # a camera picture gets all the room there is
        if idx not in (5, 6):
            l.addStretch(1)
        self.stack.addWidget(w)
        return w

    def _glas_texts(self):
        """(title, short text, info text) per page for the glass look; English originals, DE2 translates them."""
        c = self.cand
        total = int(c.get("lines_total") or 0)
        pct = 100.0 * int(c.get("lines_acked") or 0) / total if total else 0.0
        name = c.get("name") or c.get("id") or ""
        pages = [
            (T("Job interrupted"), T("\u201c{name}\u201d stopped at {pct} %. Shall it carry on from there?").format(
                name=name, pct=f"{pct:.0f}"),
             T("AxolBeam saved a checkpoint of this job, so what is already burnt stays on the board. Resuming "
               "starts a little before the break (overlap), so no gap is left. If you do not want to carry on, "
               "you can discard the job in the expert view.")),
            (T("Get the machine ready"), _tx("resume.ready.text"),
             T("Homing is the reference run to the corner switches: it tells AxolBeam where the head is. The Z "
               "height measurement finds the surface of your material, so the focus is right. The beam stays off "
               "for both.")),
            (T("Did the board move?"), self._ask_text(), _tx("resume.info.moved")),
            (_tx("resume.frame.title"), _tx("resume.frame.text"), _tx("resume.info.frame")),
            (T("Finding the registration marks"), _tx("resume.search.text"), _tx("resume.info.search")),
            (T("Ready to continue"), T("Position found. The job continues a little before the break so nothing is "
                                       "missing."),
             T("The rest of the G-code is moved and turned onto the new position of the board. Kerf (the width the "
               "beam burns away) and the overlap are taken into account. The list above the buttons shows what is "
               "still blocking; Continue works when it is empty.")),
            (T("Aim at the registration marks by hand"), _tx("resume.manual.text", i=1), _tx("resume.info.manual")),
        ]

        if self.aligned:
            pages[1] = (pages[1][0], pages[1][1], _tx("alignment.info"))
            pages[5] = (_tx("alignment.check"), _tx("alignment.preview"), _tx("alignment.info"))
        return pages

    def _ask_text(self) -> str:
        """The question, and what the marks of this job can do."""
        n = len(self.marks)
        return _tx("resume.ask_no_marks" if n == 0 else "resume.ask_one_mark" if n == 1 else
                   "resume.ask_two_marks" if n == 2 else "resume.ask_marks", n=n)

    def _glas_info_toggle(self, on: bool):
        self.info.setVisible(on)
        self.b_expert.setVisible(on and not self.aligned)
        self._glas_info_text()

    def _glas_info_text(self):
        i = getattr(self, "i", 0)
        txt = self._glas_texts()[i][2]
        if i == 0:
            try:
                txt += "\n\n" + self.win.resume_details(self.cand)
            except Exception:  # noqa: BLE001 - details are a bonus
                pass
        self.info.setText(txt)

    def _open_expert(self):
        """The expert view as a page of this window: no second window on top of the first."""
        ex = self.expert
        if self.stack.indexOf(ex) < 0:
            ex.setWindowFlags(Qt.Widget)
            ex.b_later.hide()  # the surrounding window already has this action
            self.stack.addWidget(ex)
            self._footer.addWidget(ex.footer)
            ex.stop_area = self._expert_stop
            ex.finished.connect(lambda r: self.accept() if r else self.close())
        self._before_expert = self.i
        self.win.resume_marks_reset()       # the expert view starts afresh, nothing half measured goes with it
        ex.restart()
        self._forget_picture()              # the material may be moved there: this one does not count afterwards
        self._show(self.stack.indexOf(ex), act=False)
        ex.show()

    def _build(self):
        win, c = self.win, self.cand
        total = int(c.get("lines_total") or 0)
        pct = 100.0 * int(c.get("lines_acked") or 0) / total if total else 0.0
        self.pages = []
        self._page("stop", f"Der Auftrag „{c.get('name') or c.get('id')}“ wurde bei {pct:.0f} % unterbrochen. "
                           "Soll er an der Stelle weiterlaufen?")
        ready = QWidget()
        rl = QHBoxLayout(ready)
        self.b_ref = FreshButton(_tx("resume.measure_z"))       # once more, although the height is known
        self.b_ref.setAutoDefault(False)
        self.b_ref.clicked.connect(self._measure)
        rl.addWidget(self.b_ref)
        self.ready_state = QLabel("")
        self.ready_state.setWordWrap(True)
        rl.addWidget(self.ready_state, 1)
        self._page("ready", _tx("resume.ready.text"), ready)
        ch = QWidget()
        cl = QHBoxLayout(ch)
        b_same = QPushButton(_tx("resume.same"))
        b_same.clicked.connect(lambda: self._material(False))
        cl.addWidget(b_same)
        if self.can_find:
            b_move = QPushButton(_tx("resume.moved"))
            b_move.clicked.connect(lambda: self._material(True))
            cl.addWidget(b_move)
        else:


            b_unsure = QPushButton(_tx("resume.unsure"))
            b_unsure.clicked.connect(self.close)
            cl.addWidget(b_unsure)
            self.b_unsure = b_unsure
        self.b_same = b_same
        self._page("moved", self._ask_text(), ch)
        self.frame_view = MarkView(win.doc.width, win.doc.height, "frame")
        self.frame_view.marks = [tuple(win._to_ws(m)) for m in self.marks]
        self.frame_view.group = True
        self.frame_view.boxed.connect(self._framed)
        self.frame_view.setMinimumSize(480, 330)
        from PySide6.QtWidgets import QSlider
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.frame_view, 1)
        from .usb_controls import PictureControls
        panel = getattr(win, "camera_panel", None)
        camera = getattr(win, "resume_photo_camera", None)
        self.frame_controls = PictureControls(hl, self.frame_view, camera, panel)
        sr = QHBoxLayout()
        sr.addWidget(QLabel("Kontrast"))
        sl = QSlider(Qt.Horizontal)
        sl.setRange(0, 10)
        sl.setValue(4)
        sl.setToolTip("Automatische Kontrastverstärkung des Kamerabilds (0 = aus)")
        sl.valueChanged.connect(lambda v: [x.set_contrast(float(v)) for x in self._views()])
        sr.addWidget(numbered(sl), 1)
        b_man = QPushButton(_tx("resume.manual.button"))
        b_man.clicked.connect(self._by_hand)
        self.b_man = b_man
        sr.addWidget(b_man)
        hl.addLayout(sr)
        self.frame_page = self._page("frame", _tx("resume.frame.text"), holder)
        self._manual_needed = False
        self._frame_controls = holder
        self.search_page = self._page("found", _tx("resume.search.text"))
        self._scenes[4].setMaximumHeight(150)
        # before the start of a moved job: the rest of it drawn onto the picture, to be looked at once more
        go = QWidget()
        gl = QVBoxLayout(go)
        gl.setContentsMargins(0, 0, 0, 0)
        self.check_view = MarkView(win.doc.width, win.doc.height, "look")
        self.check_view.setMinimumSize(480, 300)
        gl.addWidget(self.check_view, 1)
        self.check_controls = PictureControls(gl, self.check_view, camera, panel)
        self.confirm = QCheckBox(_tx("resume.twins.confirm"))
        self.confirm.toggled.connect(self._confirmed)
        gl.addWidget(self.confirm)
        self.review = QCheckBox(_tx("alignment.review"))
        self.review.setVisible(self.aligned)
        self.review.toggled.connect(self._reviewed)
        gl.addWidget(self.review)
        self._page("go", "Alles bereit. Das Fortsetzen beginnt etwas vor der Unterbrechung, damit nichts fehlt.", go)


        self.finder = MarkFinder(win, self.cand)
        self.finder.text.setVisible(False)
        self.finder.led = True
        self.finder.changed.connect(self._by_hand_said)
        self.pad = self.finder.pad
        self._stop_row.addWidget(self.pad.b_stop)
        self.manual_page = self._page("found", _tx("resume.manual.text", i=1), self.finder)

    # ------------------------------------------------------------------ flow
    def _back(self):
        if self.i == 6 and (self.win._resume_manual or self.win._resume_skip):
            self.finder.undo()                      # one step back: first the last mark, then the page
            return
        # back from the expert view at most to the question about the wood: picture and marks are gone
        prev = {7: min(2, getattr(self, "_before_expert", 0)), 6: 3,
                5: (6 if self.win._resume_manual else (4 if self.moved else 2))}.get(self.i, self.i - 1)
        self._show(1 if self.aligned and prev == 2 else prev, act=False)

    def _show(self, i: int, act: bool = True):
        i = max(0, min(self.stack.count() - 1, i))
        if i != self.i:
            self._photo_id += 1
            self._park_pending = False
            self.win.resume_search_stop()       # another page (also the expert view): the head does not search on
        self.i = i
        self.stack.setCurrentIndex(i)
        for sc in getattr(self, "_scenes", {}).values():
            sc.crosses = len(self.marks)
        step = {1: 0, 3: 1, 4: 2, 6: 2, 5: 3}.get(i, 0) if self.aligned else {6: 4, 7: 0}.get(i, i)
        self.steps.set_index(step)
        self.steps.setVisible(i != 7)
        self.b_i.setVisible(i != 7)
        if self.stack.indexOf(self.expert) >= 0:
            self.expert.footer.setVisible(i == 7)
            self._expert_stop.setVisible(i == 7 and self.expert._finding)
        if i == 7:
            self.b_i.setChecked(False)
        elif self.info.isVisible():
            self._glas_info_text()
        self.b_back.setEnabled(i > (1 if self.aligned else 0))
        if 4 in getattr(self, "_bodies", {}):
            self._bodies[4].setVisible(True)
        self.msg = self._messages.get(i, self._messages[0])
        self.msg.setText("")

        go = "alignment.go" if self.aligned else "resume.go_now"
        self.b_next.setText(_tx(go) if i == 5 else "Weiter")
        self.b_next.setProperty("en_text", self.b_next.text())
        self.b_next.task = i
        bodies = getattr(self, "_bodies", {})
        if i == 2 and 2 in bodies:
            bodies[2].setText(self._ask_text())
        if i == 5 and 5 in bodies:
            bodies[5].setText(_tx("alignment.preview" if self.aligned else
                                  "resume.ready_measured" if self.moved else "resume.ready_confirmed"))
            sc = getattr(self, "_scenes", {}).get(5)
            if sc is not None:                     # crosses on a turned board only when something was measured
                sc.set_scene("go" if self.moved else "go_same")
                sc.setVisible(not self.moved)      # measured: the real position is the picture
            self.check_view.setVisible(self.moved)
            self._fill_check()


        if i == 3 and act:
            cam = self.win.resume_photo_camera()
            d, notes = self.win._drv(), []
            if getattr(cam, "park", False) and d is not None and self.win._may_park(d, True, notes):
                self._forget_picture()
                self._park_pending = True
                self.msg.setText(_tx("resume.park.note"))
            else:
                self._photo(park=False, note_before=" ".join(notes))
        self._refresh()

    def _material(self, moved: bool):
        self._manual_needed = False
        if self.aligned and not moved:
            return
        self.moved = moved
        self.win.resume_marks_reset()           # a new answer: nothing measured before counts any more
        self.expert.restart()                   # nor what was ticked in the expert view
        self._forget_picture()
        self._show(3 if moved else 5)

    def _next(self):
        if self.aligned and self.i == 1:
            return self._material(True)
        if self.i == 2:
            self.msg.setText("Bitte oben wählen, ob das Material bewegt wurde.")
            return
        if self.i == 5:
            return self._go()
        if self.i in (4, 6) and self.win._resume_fit is None:
            return self._refresh()              # nothing measured: no way on to the start
        self._show(5 if self.i == 6 else self.i + 1)

    def _measure(self):
        """Asks first whether the head is above the material."""
        if self.win.home_ok() and z_height.can_probe(self.win):
            self.win.measure_reference()

    def _confirm_height(self):
        if self.win.resume_height(self.cand)[0] == "confirm" and self.win.home_ok() and self.pad.still():
            z_height.of(self.win).confirm()

    def _step(self):
        """(what to do, its name, possible now, the pad when it needs a head that knows its place) or None."""
        win, free = self.win, not self.pad._moving()
        if self.i == 1 and not win.home_ok():
            if self._home_due:
                return win.laser.homeRequested.emit, _tx("resume.home"), free, None
            return None
        if self.i == 3 and self._park_pending:
            return self._park_photo, _tx("resume.park.photo"), free, None
        if self.i == 3 and self._missing_picture:
            return self._by_hand, _tx("resume.manual.button"), free, None
        if self.i == 1 and self._height_step == "measure" and z_height.can_probe(win):
            return self._measure, _tx("resume.measure_z"), free, None
        if self.i == 1 and self._height_step == "confirm":
            ready = self.pad.still() and z_height.of(win).may_confirm()
            return self._confirm_height, _tx("z.right"), ready, None
        if self.i == 4 and win._resume_fit is None:
            if self._manual_needed:
                return self._by_hand, _tx("resume.manual.button"), free, None
            return self._search, _tx("resume.search.go"), free and not getattr(win, "_marks_searching", None), None
        k = win.resume_mark_next(self.cand) if self.i == 6 else None
        if k is not None:
            return self.finder.here, _tx("resume.manual.here", i=k + 1), self.pad.still(), self.pad
        return None

    def _refresh(self):
        self._state()
        step = self._step()                         # one main button at a time: the step, or "Weiter" once it is done
        if step is not None:
            self.b_step.offer(*step)
        self.b_step.setVisible(step is not None)
        if self.i == 3:
            explain = self._missing_picture or self._park_pending
            self._frame_controls.setVisible(not explain)
            title = ("resume.frame.manual" if self._missing_picture else
                     "resume.frame.park" if self._park_pending else "resume.frame.title")
            self._frame_title.setText(_tx(title))
            self._scenes[3].still("frame", 0.0)
            self._scenes[3].setVisible(explain)
            self._bodies[3].setVisible(not explain)
            layout = self.frame_page.layout()
            layout.setStretch(layout.count() - 1, int(explain))
        self.pad.b_stop.setVisible(self.i == 6)
        self.b_next.setVisible(step is None and self.i not in (2, 7))   # there the answer or the expert view goes on

    def _state(self):
        win = self.win
        if self.i == 1:
            homed = bool(win.home_ok())
            step, issues = win.resume_height(self.cand)
            self._height_step = step
            self._ref_ok = homed and not issues
            label = "resume.height.by_hand" if step == "manual" else "resume.height.label"
            self.ready_state.setText(("✓ " if homed else "○ ") + _tx("hint.home") + "    "
                                     + ("✓ " if self._ref_ok and step != "manual" else "○ ") + _tx(label))
            self.b_next.setEnabled(self._ref_ok)
            probe = z_height.can_probe(win)
            self.b_ref.setVisible(self._ref_ok and probe)
            # This page waits for a decision. A looping home run or a probe touching the plate
            # would imply a move that has not been requested, even on a laser without a probe.
            scene = self._scenes[1]
            kind, note = "note", ""
            if not homed:
                scene.still("ready", 0.0)
                why, action = head_hint(win)
                self._home_due = action == "home"
                title = "resume.ready.text" if self._home_due else "resume.reference.missing"
                if not self._home_due:
                    self.ready_state.clear()
                    kind, note = "attention", why or _tx("resume.reference.required")
            elif step in ("manual", "confirm"):
                scene.still("z_manual", 0.6)
                title = "resume.ready.height"
                note = _tx("resume.height.manual" if step == "manual" else "z.ask.hand")
            elif step == "blocked" or (step == "measure" and not probe):
                scene.still("z_unknown", 0.25)
                title = "resume.height.check"
                kind = "attention"
                note = "\n".join(issues) if step == "blocked" else _tx("resume.height.no_probe")
            else:
                scene.still("z_check", 0.95 if self._ref_ok else 0.0)
                title = "resume.ready.done" if self._ref_ok else "resume.ready.height"
                note = _tx("resume.ready.z_ok" if self._ref_ok else "resume.ready.z")
            self._bodies[1].setText(_tx(title))
            self.msg._kind = kind
            self.msg.setText(note)
        elif self.i == 2:
            self.b_next.setEnabled(False)
        elif self.i == 3:
            self.b_next.setEnabled(self.frame_view.box_center() is not None)
        elif self.i == 4:
            # Never animate a successful search before a measurement.
            self._scenes[4].still("found", 0.96 if win._resume_fit is not None else 0.0)
            self.b_next.setEnabled(win._resume_fit is not None)
        elif self.i == 6:
            self.finder.refresh()
            body = getattr(self, "_bodies", {}).get(6)
            if body is not None:
                body.setText(self.finder.text.text())       # one sentence, in the assistant's own place
            self.b_next.setEnabled(win._resume_fit is not None)
        elif self.i == 7:
            pass                                    # the expert view watches itself
        elif self.i == 5:
            bl, warn = win.resume_blockers(self.cand, not self.moved, win._resume_fit if self.moved else None)
            self.b_next.setEnabled(not bl)
            self.msg.setText("\n".join(bl + (warn if self.moved else [])))
        else:
            self.b_next.setEnabled(True)

    def _views(self):
        return self.frame_view, self.check_view, self.finder.view

    def _forget_picture(self, text: str = "") -> None:
        """An older picture never stands in for a new one: nothing can be pointed at in it any more."""
        self._missing_picture = False
        self._pic = None
        for x in self._views():
            x.clear_image(text)

    def _park_photo(self):
        if self.i == 3 and self._park_pending:
            self._park_pending = False
            self._photo(park=None)              # check the current camera and reference again

    def _photo(self, park: bool | None = False, note_before=""):
        """park=False: a new picture without a drive for it."""
        self._photo_id += 1
        request = self._photo_id
        ppm = 4.0

        def note(text, missing=True):
            self._forget_picture(text)
            self._missing_picture = missing
            if self.i == 3:
                self.msg.setText(text if missing else "")
                self._refresh()

        def fin(flat, err):
            if self._photo_id != request:
                return
            if flat is None:
                note(_tx("resume.no_picture", why=err))         # never an endless "the picture is coming"
                return
            self._missing_picture = False
            self._pic = (flat, ppm)
            for x in self._views():
                x.set_image(flat, ppm)
            if self.i == 3:
                self.msg.setText(note_before or self.win.resume_photo_note)
        note(_tx("resume.picture.coming"), missing=False)
        if not self.win.resume_photo(fin, ppm, park=park, window=self):
            note(_tx("resume.no_camera"))

    def _by_hand(self):
        """The other way: what the camera search found does not count beside places set by hand, and the picture it
        worked with is replaced by a new one (without a drive)."""
        self.win.resume_marks_reset()
        self._show(6)
        self._photo(park=False)

    def _framed(self) -> None:
        ""
        self.win.resume_marks_reset()
        self._manual_needed = False
        self._refresh()

    def _by_hand_said(self, text: str):
        if self.i == 6:
            self.msg.setText(text)
        self._refresh()

    def _confirmed(self, on: bool):
        f = self.win._resume_fit
        if f is not None:
            f["confirmed"] = bool(on)
        self._refresh()

    def _reviewed(self, on):
        fit = self.win._resume_fit
        if fit is not None and fit is self._preview_fit:
            fit["reviewed"] = on
        self._refresh()

    def _fill_check(self):
        """The new position as a picture: the marks with their numbers and what the job burns, where it goes now."""
        f = self.win._resume_fit if self.moved else None
        self._preview_fit = f
        if self.aligned:
            if f is not None:
                f["reviewed"] = False
            self.review.setChecked(False)
        self.confirm.blockSignals(True)
        self.confirm.setChecked(bool(f and f.get("confirmed")))
        self.confirm.blockSignals(False)
        self.confirm.setVisible(bool(f and f.get("twins")))
        v = self.check_view
        v.marks, v.set_marks, v.job = [], set(), []
        if f is not None:
            ws = self.win._to_ws
            v.marks = [tuple(ws(regmarks.apply(f, *m))) for m in self.marks]
            # a mark that was left out, by hand or by the camera, is only where the fit puts it: no tick, its plain number
            v.set_marks = {i for i, m in enumerate(self.marks) if any(math.dist(m, s) < 0.01 for s in f["src"])}
            v.job = [(*ws(regmarks.apply(f, a, b)), *ws(regmarks.apply(f, c, d))) for a, b, c, d in self._job_lines()]
            v.look_at_marks(v.marks + [(x[0], x[1]) for x in v.job], zoom_max=4.0)
        v.update()

    def _job_lines(self, most: int = 4000) -> list:
        """What the job burns as lines (machine coordinates), thinned out for a long job."""
        if getattr(self, "_lines", None) is None:
            from ..core.estimate import parse_moves
            mv = [m for m in parse_moves(self.cand.get("gcode") or []) if m.burning]
            step = max(1, math.ceil(len(mv) / most))
            self._lines = [(m.x0, m.y0, m.x1, m.y1) for m in mv[::step]]
        return self._lines

    def _search(self):
        win = self.win
        bx = self.frame_view.box_center()
        if bx is None:
            self._show(3)
            return
        ws = [win._to_ws(m) for m in self.marks]
        cx = (min(p[0] for p in ws) + max(p[0] for p in ws)) / 2      # the frame is drawn around the whole group
        cy = (min(p[1] for p in ws) + max(p[1] for p in ws)) / 2
        tgt = win._to_machine((bx[0], bx[1]))
        nom = win._to_machine((cx, cy))
        self.shift = (tgt[0] - nom[0], tgt[1] - nom[1])
        win.resume_marks_reset()                    # places set by hand before do not mix with the camera's
        guess, several = win.resume_guess_from_image(*self._pic, self.cand) if self._pic is not None else (None, False)
        self._manual_needed = False
        self._bodies[4].setVisible(not several)     # "the head drives now" does not stand above the reason why not
        if several:                                 # old crosses too: the user shows the right ones, nothing is chosen
            self.msg.setText("✗ " + _tx("resume.several.photo"))
            self._manual_needed = True
            self._refresh()
            return
        if guess is not None and any(math.dist(g, (m[0] + self.shift[0], m[1] + self.shift[1])) > 60.0
                                     for g, m in zip(guess, self.marks)):
            guess = None                            # not where the user drew the frame
        self.finder.view.clear_image()              # nothing pointed at by hand before goes along
        self.msg.setText("Der Kopf fährt zu den Passmarken …")

        def done(text):
            if self.i != 4:
                return
            ok = win._resume_fit is not None
            self.msg.setText(("✓ " if ok else "✗ ") + text)
            self._manual_needed = not ok
            self._bodies[4].setVisible(False)
            self._refresh()
        win.resume_marks_head(done=done, shift=self.shift, guess=guess)

    def _go(self):
        w = self.win

        if w.resume_start(self.cand, material_ok=not self.moved,
                          fit=w._resume_fit if self.moved else None) is not None:
            self.accept()
        elif w.search_blocks(w._drv()):
            self.msg.setText(w.search_blocks(w._drv()))

    def _tidy(self):
        """However the window ends (started, X, Esc): nothing of it drives, shines or ticks on."""
        self._photo_id += 1
        if self.aligned:
            if getattr(self, "_preview_fit", None) is not None:
                self._preview_fit["reviewed"] = False
            self.win.resume_marks_reset()  # stops the search and discards this alignment
            if self.win._aligned_job is self.cand:
                self.win._aligned_job = None
        else:
            self.win.resume_search_stop()   # closing takes the running search back: nothing drives on
        self.finder.stop()              # the laser dot is off, whatever happened
        self._t.stop()
        ex = self.expert
        if ex is not None:              # no hidden expert view with a running timer
            ex.blockSignals(True)
            ex.close()

    def done(self, r):
        self._tidy()
        super().done(r)

    def closeEvent(self, e):
        self._tidy()
        super().closeEvent(e)
