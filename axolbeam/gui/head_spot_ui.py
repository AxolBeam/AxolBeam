"""Where does the head camera sit, roughly? Asked once, when nobody knows it yet: one of the crosses that lie burnt on the
bed is brought into the middle of the head picture by hand, then "Hier steht es". Burnt place minus head place is the way
from the laser spot to the camera, good enough to find the other marks (head_board_ui.BoardRow measures it exactly).

Nothing burns here and nothing is stored: the window that opened this one uses `offset`. HeadHandDialog measures the
offset itself by eye, where the camera does not find the crosses."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QLabel

from ..camera import head_board as HB
from ..camera.calib import HeadCalibration
from ..camera.capture import array_to_qimage
from .camera_live import FrameView, PreviewAge
from .head_pad import HeadPad, StepButton, connection
from .texts import t, num
from .tool_window import ToolDialog
from .wizard_base import GOOD

LOOK_MS = 300
REST_S = 0.6            # the head has stood this long: the picture shows the place where it stands
SAME_MM = 0.05


def best_mark(marks, bed) -> int:
    """The mark with the most room around it in both directions: nobody knows yet to which side the camera sits, and the
    head has to stand beside the mark by just that much."""
    def room(m):
        return min(m[0], bed[0] - m[0]) + min(m[1], bed[1] - m[1])
    return max(range(len(marks)), key=lambda i: (round(room(marks[i]), 3), -i))


class _HeadView(ToolDialog):
    """The picture of the head camera with a crosshair beside the arrows of the laser control."""
    WIDTH = 900

    def __init__(self, host, key: str, cam, look, fire: bool = False):
        super().__init__(host, key)
        self.cam, self.look = cam, look
        self.offset: tuple[float, float] | None = None
        row = QHBoxLayout()
        self.view = FrameView()
        # Small scaled screens still need the controls beside the camera and
        # the selectable marks. Both drawings scale to their available area.
        self.view.setMinimumSize(142, 144)
        self.view.message = t("spot.wait")
        self.view.painter_hook = self._aim
        row.addWidget(self.view, 5)
        self.pad = self._pad = HeadPad(host, self, fire=fire)
        self.pad.map.setMinimumSize(128, 144)
        self.pad.pi_fire = False
        self.b_stop_own = self.pad.b_stop       # shown inside the setup assistant: its STOP is the one
        self.keep_stop(self.b_stop_own)
        self.pad.hint.home_button = False
        self.body.addWidget(self.pad.hint)
        self._age = PreviewAge()
        row.addWidget(self.pad, 4)
        self.body.addLayout(row, 1)
        from .usb_controls import PictureControls
        self.picture_controls = PictureControls(self.body, self.view, self.cam, getattr(host, "camera_panel", None))

    def _buttons(self, key):
        self._action = key
        self.footer()
        self.b_main = StepButton(self._offer)
        self.foot.addWidget(self.b_main)
        self._offer()

    def _offer(self):
        self.pad.hint.refresh()
        self.b_main.offer(self.here, t(self._action), pad=self.pad)

    def _picture(self):
        """Only take a picture captured after the head came to rest at this place."""
        from .camera_panel import head_measure_picture
        n, img = self._live.count, self._live.frame
        at = self.pad.position() if self.pad.still() else None
        if not self._age.observe(n, img):
            self._stood = None
            self.view.set_frame(None)
            return None, None
        if at is None or self._stood is None or math.dist(at, self._stood[1]) > SAME_MM:
            self._stood = None if at is None else (time.monotonic(), at, n)
        img = head_measure_picture(self.cam, img)
        self.view.set_frame(array_to_qimage(img))
        if self._stood is None or time.monotonic() - self._stood[0] < REST_S or n <= self._stood[2]:
            return None, None
        return at, img

    def _look_on(self) -> None:
        from .camera_panel import feed
        self._live = feed(self.cam.source).start()
        self._t = QTimer(self)
        self._t.timeout.connect(self._tick)
        self._t.start(LOOK_MS)

    def _tick(self) -> None:
        raise NotImplementedError

    def _aim(self, p, w, h, s) -> None:
        """Crosshair in the middle."""
        c, r = QPointF(w / 2, h / 2), min(w, h) / 6
        for col, wide in ((QColor(0, 0, 0, 150), 4.0), (QColor("#ffb020"), 2.0)):
            p.setPen(QPen(col, wide / max(s, 1e-6)))
            for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                p.drawLine(c + QPointF(x * r * 0.3, y * r * 0.3), c + QPointF(x * r * 1.5, y * r * 1.5))

    def halt(self) -> None:
        """The STOP of the window this one is shown in."""
        self._still_request = None
        self.pad.halt()

    def done(self, r) -> None:
        self._still_request = None
        self._t.stop()
        if self.pad._moving() or (self.pad._wait and self.pad._wait[0] != "stop"):
            self.halt()                         # closed during a drive: it ends here
        self.pad.map.pulse(False)
        self.pad.stop()
        self._live.release()
        super().done(r)


class HeadSpotDialog(_HeadView):
    def __init__(self, host, cam, look, marks, check):
        """look: scale and turn of the head picture. check(offset): "" or the sentence why this offset is of no use."""
        super().__init__(host, "spot", cam, look)
        self._still_request = None
        self.first = None
        self.text.setStyleSheet("color:#ffdc91; background:#392e20; border-left:3px solid #ffbd55; padding:7px;")
        self.pad.side.addWidget(QLabel(t("spot.width")))
        widths = QHBoxLayout()
        widths.setSpacing(2)
        box = self.pad.arrows.width_box
        self.width_buttons = {}
        for step in (0.1, 1, 10, 50):
            button = QPushButton(num(step))
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.setStyleSheet("QPushButton {padding: 4px; min-width: 24px;} QPushButton:checked {background:#0d7897;color:white;}")
            button.clicked.connect(lambda _, mm=step: self._width(mm))
            widths.addWidget(button)
            self.width_buttons[step] = button
        box.currentTextChanged.connect(self._width)
        self._width()
        self.pad.side.addLayout(widths)
        self.b_retry = QPushButton(t("spot.retry"))
        self.b_retry.setAutoDefault(False)
        self.b_retry.clicked.connect(self._reset_pair)
        self.b_retry.hide()
        self.pad.side.addWidget(self.b_retry)
        self.marks, self.check = [tuple(m) for m in marks], check
        self.cross = None                       # (pixel, head place): the cross seen while the head stands there
        self._stood = None                      # (since when, head place, number of the picture then)
        self.pad.map.marks, self.pad.map.numbers = list(self.marks), HB.numbers(self.marks)
        self.pad.map.selected = best_mark(self.marks, self.pad.map.bed)
        self.pad.map.pulse(True)
        self.pad.map.picked.connect(lambda _i: self._named())
        self.b_go = QPushButton()
        self.b_go.setAutoDefault(False)
        self.b_go.clicked.connect(self.go)
        self.pad.side.addWidget(self.b_go)
        self._buttons("spot.here")
        self._named()
        self._look_on()

    @property
    def mark(self) -> int:
        return self.pad.map.selected

    def _width(self, value=None):
        box = self.pad.arrows.width_box
        if isinstance(value, (float, int)):
            index = box.findData(value)
            box.setCurrentIndex(index)
            box.setEditText(box.itemText(index))
        for mm, button in self.width_buttons.items():
            button.setChecked(self.pad.arrows.width_mm() == mm)

    def _reset_pair(self):
        self.first = self.cross = self._stood = None
        self.b_retry.hide()
        self.pad.map.done = set()
        self._named()

    def _named(self) -> None:
        self._still_request = None
        self.text.setText(t("spot.text", i=self.pad.map.numbers[self.mark], step=2 if self.first else 1))
        self.pad.map.update()
        self.b_go.setText(t("spot.go", i=self.pad.map.numbers[self.mark]))
        self.say("")

    def go(self) -> None:
        """The laser over the mark: from there it is not far, the camera sits somewhere beside it."""
        self.pad.go_to(*self.marks[self.mark])

    # ------------------------------------------------------------------ picture
    def _tick(self) -> None:
        self._offer()
        if self._still_request is not None:
            pos = self.pad.position() if self.pad.still() else None
            if pos is None or math.dist(pos, self._still_request[0]) > SAME_MM:
                self._still_request = None
                self.say(t("spot.moving"))
            return
        at, img = self._picture()
        if img is None:
            self.cross = None
            return
        try:
            px = HB.find_mark(img, self.look)
            self.cross = None if px is None else (px, at, (img.shape[1], img.shape[0]))
        except HB.BoardError:                   # a picture the measured lens does not belong to
            self.cross = None
            self.say(t("board.why.compare"))

    def _aim(self, p, w, h, s) -> None:
        """The cross that was recognised gets a green ring."""
        super()._aim(p, w, h, s)
        r = min(w, h) / 6
        if self.cross is not None:
            p.setPen(QPen(QColor(GOOD), 4.0 / max(s, 1e-6)))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(*self.cross[0]), r, r)

    # ------------------------------------------------------------------ the one button
    def here(self) -> None:
        at = self.pad.position() if self.pad.still() else None
        if at is None:
            self.say(t("spot.moving"))
            return
        from ..camera.still import available
        if self._still_request is not None:
            return
        if available(self.cam.source):
            from .camera_panel import _Runner, frame_from_feed, head_measure_picture
            if not hasattr(self, "_still_runner"):
                self._still_runner = _Runner()
            drv = self.pad._driver()
            req = self._still_request = (at, self.mark, connection(drv), getattr(drv, "hard_stops", None))
            self.say(t("still.wait"))

            def capture():
                img = head_measure_picture(self.cam, frame_from_feed(self.cam.source))
                return HB.find_mark(img, self.look), (img.shape[1], img.shape[0])

            def done(result, error):
                if self._still_request is not req:
                    return
                self._still_request = None
                pos = self.pad.position() if self.pad.still() else None
                now = self.pad._driver()
                if (pos is None or math.dist(pos, at) > SAME_MM or
                        req[1:] != (self.mark, connection(now), getattr(now, "hard_stops", None))):
                    self.say(t("spot.moving"))
                elif error or not result or result[0] is None:
                    self.say(t("spot.none"))
                else:
                    self._confirm_cross(result[0], at, result[1])
            self._still_runner.run(capture, done)
            return
        if (self.cross is None or not self._age.current() or self._live.frame is None
                or math.dist(self.cross[1], at) > SAME_MM):
            self.say(t("spot.none"))
            return
        self._confirm_cross(*self.cross)

    def _confirm_cross(self, px, at, size):
        there = HB.scaled(self.look, size).pixel_to_world(at, px)      # as if the camera sat at the laser spot
        m = self.marks[self.mark]
        offset = float(m[0] - there[0]), float(m[1] - there[1])
        driver = self.pad._driver()
        context = (connection(driver), getattr(driver, "hard_stops", None))
        if self.first is None:
            candidates = [(i, HB.head_place(mark, offset)) for i, mark in enumerate(self.marks)
                          if i != self.mark and math.dist(mark, m) > 2 * HB.MAX_COARSE_MM]
            options = [i for i, target in candidates
                       if all(0 <= v <= limit for v, limit in zip(target, self.pad.map.bed))]
            if not options:
                self.say(t("spot.unreachable"))
                return
            self.first = (self.mark, offset, context)
            self.pad.map.done = {self.mark}
            self.pad.map.selected = max(options, key=lambda i: math.dist(m, self.marks[i]))
            self.cross = self._stood = None
            self.b_retry.show()
            self._named()
            self.say(t("spot.first", x=num(offset[0]), y=num(offset[1])))
            return
        index, earlier, previous = self.first
        if previous != context:
            self._reset_pair()
            self.say(t("spot.reset"))
            return
        if index == self.mark or math.dist(m, self.marks[index]) <= 2 * HB.MAX_COARSE_MM:
            self.say(t("spot.different"))
            return
        try:
            offset = HB.paired_offset(earlier, offset)
        except HB.BoardError:
            self.say(t("spot.disagree", x=num(abs(offset[0]-earlier[0])), y=num(abs(offset[1]-earlier[1]))))
            return
        why = self.check(offset)
        if why:
            self.say(why)
            return
        self.offset = offset
        self.accept()


class HeadHandDialog(_HeadView):
    ""

    LEAST_MM = 2.0          # laser spot and camera cannot be at one place: the head was not driven on
    MOST_MM = 250.0

    def __init__(self, host, cam, look):
        super().__init__(host, "hand", cam, look, fire=True)
        self.cal = self.picture = None
        self.seen_at = None                     # head place of the first step
        self._ground = None
        self._stood = None                      # (since when, head place, number of the picture then)
        self._buttons("hand.middle")
        self._step(True)
        self._look_on()

    def _step(self, camera: bool, why: str = "") -> None:
        if camera:
            self.seen_at = self.picture = self._stood = None
            self.view.set_frame(None)
        self.text.setText(t("hand.camera" if camera else "hand.laser", fire=t("align.mark.fire")))
        self._action = "hand.middle" if camera else "hand.spot"
        self._offer()
        self.view.setVisible(camera)
        self.pad.b_fire.setVisible(not camera)          # no beam while the camera is looked through
        self.say(why)

    def _place_ground(self):
        """Another connection, a restart or a zero run in between: the two places cannot be compared."""
        d = self.pad._driver()
        return connection(d), getattr(getattr(d, "reports", None), "gen", None), getattr(self.pad.host, "place_changes", 0)

    def _tick(self) -> None:
        self._offer()
        if self.seen_at is not None:
            if self._ground != self._place_ground():
                self._step(True, t("hand.lost"))
            return
        _, self.picture = self._picture()

    def here(self) -> None:
        at = self.pad.position() if self.pad.still() else None
        if at is None:
            self.say(t("spot.moving"))
            return
        if self.seen_at is None:
            if (self.picture is None or not self._age.current() or self._live.frame is None
                    or math.dist(self._stood[1], at) > SAME_MM):
                self.say(t("hand.wait"))
                return
            self.seen_at, self._ground = at, self._place_ground()
            self._step(False)
            return
        if self._ground != self._place_ground():
            self._step(True, t("hand.lost"))
            return
        offset = float(at[0] - self.seen_at[0]), float(at[1] - self.seen_at[1])
        far = math.hypot(*offset)
        if far < self.LEAST_MM:
            self.say(t("hand.same"))
            return
        if far > self.MOST_MM:
            self._step(True, t("hand.far", mm=f"{far:.0f}"))
            return
        try:
            look = HB.scaled(self.look, (self.picture.shape[1], self.picture.shape[0]))
        except HB.BoardError:
            self.say(t("board.why.compare"))
            return
        self.offset = offset
        self.cal = HeadCalibration(look.mm_per_px, look.rot_deg, offset, look.image_size)
        self.accept()
