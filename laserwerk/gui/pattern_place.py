"""Where a test pattern goes: drive there with the arrows, let the head go round it without the beam, then start.
One step at a time with one main button; what is still missing (the zero run, the Z height) is a step of its own."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPen

from . import burn_place, z_height
from .fresh_button import FreshButton
from .head_pad import HeadPad, ProbeAskDialog, _main
from .texts import bind, t
from .tool_window import ToolDialog


def leaves_height(win, doc) -> bool:
    """The start would drive to height 0 instead of burning at the height the user confirmed: "relative Z moves only"
    and "optimize Z" are off. With the measured height (Z automatic) every Z counts from the material."""
    from ..core.gcode import absolute_z, generate, own_z
    if own_z(win.device):
        return True
    if win.laser.material.zauto.isChecked():
        return False
    was, win._doc_override = getattr(win, "_doc_override", None), doc
    try:
        opts = win._options(True)               # wherever the head is now: only the heights count here
        opts.start_from = "absolute"
        return absolute_z(generate(win._job_doc(), opts).lines)
    except Exception:  # noqa: BLE001 - nothing to judge: the start looks at the lines it really burns (laser_ops._start_job)
        return False
    finally:
        win._doc_override = was


def height_word(device) -> str:
    ""
    from ..core.gcode import own_z
    return t("z.owncode" if own_z(device) else "z.absolute")


class PatternPlaceDialog(ToolDialog):
    """doc: the finished pattern, wherever it lies now; accepted, its middle lies where the head was put and
    doc.placed is True. measure: the pattern cannot burn without a measured Z height (focus test).
    over: the window it opens from. refuse(pos): one more reason against a place there, a sentence or ""."""

    WIDTH = 760

    def __init__(self, win, doc, measure: bool = False, over=None, refuse=None):
        super().__init__(win, "pplace", over)
        self.refuse = refuse or (lambda _pos: "")
        self.doc, self.measure = doc, measure
        self.box = doc.bounds()
        self.at = None                          # the middle of the pattern on the bed, once it is chosen
        self.step = "place"                     # place, frame, fits, height, measure
        self._job = self._run = None            # the frame on its way: its job, and the link it began with
        self._measuring = False
        self.pad = HeadPad(win, self, fire=True)
        self.pad.halted.connect(self.again)
        self.pad.map.setCursor(Qt.ArrowCursor)
        self.pad.map.setMinimumHeight(260)
        self.pad.map.overlay = self._outline
        self.pad.hint.home_button = False       # the zero run is the main button here
        self.pad.hint.refresh()
        self.keep_stop(self.pad.b_stop)
        self.body.addWidget(self.pad.hint)      # why the arrows are grey: first of all
        self.body.addWidget(self.pad, 1)
        self.foot.addStretch(1)
        self.b_back = self.button("pplace.back", self.back)
        self.b_main = FreshButton(task="place")     # one button for all steps: a double click must not press the next one
        self.b_main.setObjectName("primary")
        _main(self.b_main)
        self.b_main.clicked.connect(lambda _=False: self.go())
        self.b_same = FreshButton()             # the old height still counts, says the user: never the first way
        bind(self.b_same, "z.same")
        self.b_same.clicked.connect(lambda _=False: self._z_word())
        self.b_same.hide()
        self.foot.addWidget(self.b_back)
        self.foot.addWidget(self.b_same)
        self.foot.addWidget(self.b_main)
        self._of = burn_place.ground(win, self.pad._driver())      # what the place was set with
        self._t = QTimer(self)
        self._t.timeout.connect(self.refresh)
        self._t.start(200)
        self.refresh()

    # ---------------------------------------------------------------- state
    def _drives(self) -> bool:
        return self._run is not None or self._measuring

    def fits(self, at) -> bool:
        w, h = self.box[2] - self.box[0], self.box[3] - self.box[1]
        return (at[0] - w / 2 > -1e-6 and at[1] - h / 2 > -1e-6 and at[0] + w / 2 < self.win.doc.width + 1e-6
                and at[1] + h / 2 < self.win.doc.height + 1e-6)

    def _outline(self, p, m, _pal) -> None:
        """The pattern around the head, or where it was put."""
        at = self.at or self.pad.position()
        if at is None:
            return
        w, h = self.box[2] - self.box[0], self.box[3] - self.box[1]
        r = QRectF(m.point(at[0] - w / 2, at[1] + h / 2), m.point(at[0] + w / 2, at[1] - h / 2)).normalized()
        col = QColor("#ffb020") if self.at is None else QColor("#3cbe6e")
        if not self.fits(at):
            col = QColor("#ff5a6e")
        p.setPen(QPen(col, 2, Qt.DashLine if self.at is None else Qt.SolidLine))
        p.setBrush(QColor(col.red(), col.green(), col.blue(), 40))
        p.drawRect(r)
        c = QPointF(m.point(*at))
        p.drawLine(c - QPointF(6, 0), c + QPointF(6, 0))
        p.drawLine(c - QPointF(0, 6), c + QPointF(0, 6))

    def refresh(self) -> None:
        """What is to be done now: one sentence and one button."""
        self._watch()
        act, still = self.pad.hint._act, self.pad.still()
        key, on, note = "pplace." + self.step, still, ""
        if act == "home" and not self._drives():
            key, on = "pplace.home", not self.pad._moving() and self.pad._wait is None
        elif self._run is not None:
            key, on = "pplace.framing", False
        elif self._measuring:
            key, on = "pplace.measuring", False
        elif self.step == "place":
            pos = self.pad.position()
            if pos is not None and not self.fits(pos):
                on, note = False, t("pplace.outside")
            elif pos is not None and self.refuse(pos):
                on, note = False, self.refuse(pos)
        elif self.step == "height":
            key = "pplace.z" if z_height.can_probe(self.win) else "pplace.z_word"
        elif self.step == "measure" and not self.win.laser.material.zauto.isChecked():
            key, on = "pplace.zauto", True
        if key != self.key:
            self.key = key
            if self.step != "height" or key not in ("pplace.z", "pplace.z_word"):
                bind(self.text, key + ".text")
            bind(self.b_main, {"pplace.z": "z.measure", "pplace.z_word": "z.right"}.get(key, key + ".go"))
            self.b_main.task = key
        z = z_height.of(self.win)
        if key in ("pplace.z", "pplace.z_word"):
            bind(self.text, "z.page", text=z.question())
        self.b_same.setVisible(key == "pplace.z" and z.may_confirm())
        self.b_same.setEnabled(on)
        self.b_main.setEnabled(on)
        self.b_back.setEnabled(not self._drives())
        if note != self.state.text():
            self.say(note)

    def _watch(self) -> None:
        d = self.pad._driver()
        if self._measuring:                     # its own zero run afterwards comes back to the same place
            now = burn_place.ground(self.win, d)
            holds = (*now[:4], *now[5:]) == (*self._of[:4], *self._of[5:])
        else:
            holds = burn_place.holds(self._of, self.win, d)
        if not holds:                           # a zero run, an alarm, a STOP, another connection: the place is gone
            self._of = burn_place.ground(self.win, d)
            self.again()
        elif self._run is not None and self.pad.still():
            job, self._run = self._job, None
            bad = job is not None and (getattr(job, "aborted", False) or getattr(job, "errors", None))
            self.step = "frame" if bad else "fits"

    # ---------------------------------------------------------------- actions
    def again(self) -> None:
        """Back to the arrows, the place is chosen anew."""
        self.at, self.step, self._run, self._measuring = None, "place", None, False

    def back(self) -> None:
        """To the arrows, and from there to the values."""
        if self.step == "place":
            self.reject()
            return
        self.again()
        self.refresh()

    def go(self) -> None:
        seen = self.key
        self.refresh()                          # what holds now, not what the timer last saw
        if self.key == seen and self.b_main.isEnabled():        # never a step that was not on the button
            getattr(self, "_" + self.key.rpartition(".")[2])()
            self.refresh()

    def _home(self) -> None:
        self.pad.home()

    def _place(self) -> None:
        pos = self.pad.position()
        if pos is None or not self.fits(pos) or self.refuse(pos):
            return
        dx, dy = pos[0] - (self.box[0] + self.box[2]) / 2, pos[1] - (self.box[1] + self.box[3]) / 2
        for s in self.doc.shapes:
            s.translate(dx, dy)
        self.box = self.doc.bounds()
        self.doc.placed = True
        self.at = tuple(pos)
        if self.win.own_laser_code():           # no frame with a laser-on code of its own, see _frame_locked
            self._fits()
        else:
            self.step = "frame"

    def _frame(self) -> None:
        d = self.pad._driver()
        before = getattr(d, "_job", None)
        self.win.run_test_doc(self.doc, "frame", self.windowTitle())
        job = getattr(d, "_job", None)
        if job is not before or getattr(d, "busy", False):      # else it was refused, and said so
            self._job, self._run = job, True

    def _fits(self) -> None:
        if self.measure and (self.win.z_reference is None or not self.win.laser.material.zauto.isChecked()):
            self.step = "measure"
        elif not self.measure and z_height.of(self.win).state() not in (z_height.NONE, z_height.VALID):
            self.step = "height"
        else:
            self.accept()

    def _z(self) -> None:
        self._measure()

    def _z_word(self) -> None:
        """The user says the head stands right as it is."""
        self._watch()
        if self.step == "height" and z_height.of(self.win).confirm():
            self.accept()

    def _zauto(self) -> None:
        self.win.laser.material.zauto.setChecked(True)
        self._fits()

    def _measure(self) -> None:
        yes = ProbeAskDialog(self.win, self).exec()
        self._watch()
        if not yes or self.step not in ("height", "measure"):   # a STOP or a zero run in that window
            return

        def ended(err=None):
            if self._measuring and err is None and self.isVisible() and self.win.z_reference is not None:
                self._watch()                   # a STOP since: not measuring any more
                if self._measuring:
                    self.accept()
            self._measuring = False
        self._measuring = True
        if not self.win.measure_reference(confirmed=True, done=ended):
            self._measuring = False

    def done(self, r):
        self._t.stop()
        if not r:
            self.pad.end_own()
        self.pad.stop()
        super().done(r)


__all__ = ["PatternPlaceDialog", "height_word", "leaves_height"]
