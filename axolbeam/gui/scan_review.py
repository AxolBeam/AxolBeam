"""Optional bidirectional engraving calibration, opened only from Material Test."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QTimer
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QRadioButton

from ..camera.head_board import scaled
from ..core import setup_wizard as sw
from ..core.gcode import own_z
from ..core.scan_measure import measure_field
from . import burn_place
from .beside import beside
from .camera_live import FrameView, PreviewAge
from .fresh_button import FreshButton
from .head_pad import HeadPad
from .number_field import commit_typing
from .pattern_place import PatternPlaceDialog, height_word, leaves_height
from .texts import t
from .tool_window import ToolDialog, spin
from .usb_controls import PictureControls
from .wizard_steps import JobWatch


class ScanReview(ToolDialog):
    WIDTH = 980
    EMPTY = -3.01

    def __init__(self, win, parent):
        super().__init__(win, "fine", parent)
        self.device = win.device
        self.ground = self.pending = self.camera_key = None
        self.targets = {}
        self.occupied = []
        self.new_pattern = None
        self.locked = False
        self.selected = 0
        self.photos = {}
        self.stream = None
        self.age = PreviewAge()
        self.job = JobWatch(self)
        self.job.progress.connect(lambda n: self.say(t("fine.progress", n=n), "soft"))
        self.job.ended.connect(self._ended)
        self.pad = HeadPad(win, self, bed_map=False)
        self.pad.arrows.hide()
        self.pad.hint.hide()
        self.pad.quiet = True
        self.pad.state.hide()
        self.pad.halted.connect(self._invalidate)
        self.keep_stop(self.pad.b_stop)
        self.body.addWidget(self.pad)

        d = win.drv_now()
        self.speeds = sw.scan_speeds_for(self._top(d) or self.device.max_speed_x)
        line = QHBoxLayout()
        line.addWidget(QLabel(t("scan.power.label")))
        self.power = spin(1, 100, 20, 1, " %")
        line.addWidget(self.power)
        line.addStretch()
        self.b_read = self.button("fine.read", self.read_speed)
        line.addWidget(self.b_read)
        self.b_burn = FreshButton(t("fine.place"))
        self.b_burn.setAutoDefault(False)
        self.b_burn.clicked.connect(lambda: self.burn())
        line.addWidget(self.b_burn)
        self.body.addLayout(line)

        row = QHBoxLayout()
        self.view = FrameView()
        self.view.setMinimumSize(320, 235)
        self.view.painter_hook = self._edges
        row.addWidget(self.view, 1)
        fields = QGridLayout()
        self.edits, self.fields = [], []
        fields.addWidget(QLabel(t("fine.speed")), 0, 0)
        fields.addWidget(QLabel(t("fine.value")), 0, 1)
        for k in range(sw.SCAN_STEPS):
            choice = QRadioButton()
            choice.clicked.connect(lambda _=False, i=k: self.select(i))
            value = spin(self.EMPTY, 3, self.EMPTY, 3, " mm", .01, fine=True)
            value.setSpecialValueText(t("fine.empty"))
            value.valueChanged.connect(self._edited)
            self.edits.append(value)
            self.fields.append(choice)
            fields.addWidget(choice, k+1, 0)
            fields.addWidget(value, k+1, 1)
        self.b_measure = FreshButton(t("fine.measure"))
        self.b_measure.setAutoDefault(False)
        self.b_measure.clicked.connect(self.measure)
        fields.addWidget(self.b_measure, len(self.fields)+1, 0, 1, 2)
        self.b_repeat = FreshButton(t("fine.repeat"))
        self.b_repeat.clicked.connect(lambda: self.burn(single=True))
        fields.addWidget(self.b_repeat, len(self.fields)+2, 0, 1, 2)
        row.addLayout(fields)
        self.body.addLayout(row, 1)
        self.controls = PictureControls(self.body, self.view, self.cam, win.camera_panel)
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.body.addWidget(self.caption)
        self.confirm = QCheckBox(t("fine.confirm"))
        self.confirm.toggled.connect(self._buttons)
        self.body.addWidget(self.confirm)
        self.footer(("fine.apply", self.apply))
        self._show_speeds()
        if not self._top(d):
            self.say(t("fine.connection"), "soft")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(150)
        self._buttons()

    def cam(self):
        panel = self.win.camera_panel
        return panel.head_cam() if panel is not None else None

    def _identity(self):
        cam = self.cam()
        if cam is None or cam.head() is None:
            return None
        return cam.source, cam.orient(), cam.head().to_dict()

    def _top(self, d):
        if not d or burn_place.over_pi(d):
            return 0
        try:
            speed = float((getattr(d, "_settings_seen", None) or {}).get(110, 0))
            return min(speed, self.device.max_speed_x) if math.isfinite(speed) and speed > 0 else 0
        except (TypeError, ValueError):
            return 0

    def _show_speeds(self):
        for k, (choice, edit) in enumerate(zip(self.fields, self.edits)):
            choice.setVisible(k < len(self.speeds))
            edit.setVisible(k < len(self.speeds))
            if k < len(self.speeds):
                choice.setText(f"{self.speeds[k]:g}")
        if self.speeds:
            self.select(0)

    def read_speed(self):
        d = self.win.drv_now()
        if not self._idle() or not self._can_read(d) or self.values() or self.ground is not None:
            return
        self.locked = True
        self._buttons()
        try:
            beside(d, d.settings)
            if self._can_read(d) and self._top(d):
                self.speeds = sw.scan_speeds_for(self._top(d))
                self.photos.clear()
                self._show_speeds()
                self.say("")
                return
        except Exception:
            pass
        finally:
            self.locked = False
            self._buttons()
        self.say(t("fine.connection"))

    def _can_read(self, d):
        return (d is not None and d is self.win.drv_now() and self.device is self.win.device
                and getattr(d, "connected", False) and not d.busy and not burn_place.over_pi(d))

    def _holds(self):
        return (self.device is self.win.device and self.ground is not None
                and burn_place.holds(self.ground, self.win, self.win.drv_now()))

    def _idle(self):
        return not (self.pending or self.locked or self.job.running)

    def _buttons(self):
        idle = self._idle()
        self.b_close.setEnabled(idle)
        d = self.win.drv_now()
        self.b_read.setVisible(not self._top(d) or self.speeds != sw.scan_speeds_for(self._top(d)))
        self.b_read.setEnabled(idle and self._can_read(d) and self.ground is None and not self.values())
        self.b_burn.setEnabled(idle and bool(self._can_burn(d)))
        self.b_repeat.setEnabled(self.b_burn.isEnabled())
        self.power.setEnabled(idle)
        self.b_measure.setEnabled(idle and self.selected in self.targets and self._holds() and self.camera_key is not None
                                  and self._identity() == self.camera_key and self.pad.still())
        self.b_main.setEnabled(idle and self.confirm.isChecked() and bool(self.values()))
        self.confirm.setEnabled(idle and bool(self.values()))
        for widget in self.fields + self.edits:
            widget.setEnabled(idle)

    def _edited(self, *_):
        self.confirm.setChecked(False)
        self._buttons()

    def select(self, k):
        if not 0 <= k < len(self.speeds):
            return
        self.selected = k
        self.fields[k].setChecked(True)
        self.b_measure.task = ("field", k)
        self.b_repeat.task = ("repeat", k)
        image, result = self.photos.get(k, (None, None))
        self.view.message = t("fine.no_image")
        self.view.set_frame(image)
        self.view.fit()
        msg = t("fine.reading", value=f"{result.shift:+.3f}") if result else t("fine.manual")
        self.caption.setText(t("fine.field", n=k+1, speed=f"{self.speeds[k]:g}") + " · " + msg)

    def _edges(self, painter, width, height, scale):
        result = self.photos.get(self.selected, (None, None))[1]
        if result and self.stream is None:
            painter.setPen(QPen(QColor("#00ced1"), 3 / scale))
            for line in result.lines:
                for x, y in line:
                    painter.drawPoint(QPointF(x, y))

    def record(self, k, picture, reading):
        from .camera_panel import array_to_qimage
        import numpy as np
        if picture.ndim == 2:
            picture = np.repeat(picture[:, :, None], 3, axis=2)
        self.photos[k] = (array_to_qimage(np.ascontiguousarray(picture)).copy(), reading)
        self.edits[k].setValue(self.EMPTY if reading is None else reading.shift)
        self.confirm.setChecked(False)
        self.select(k)

    def values(self):
        return [(speed, field.value()) for speed, field in zip(self.speeds, self.edits)
                if -3 <= field.value() <= 3]

    def apply(self):
        if not commit_typing() or not self._idle() or self.win.device is not self.device:
            return
        if not self.confirm.isChecked() or not self.values():
            return
        rows = sw.scan_offsets_from_measurements(self.values())
        previous = self.device.scan_offsets, self.device.scan_offset_enabled
        sw.apply_scan_offsets(self.device, rows, enable=any(r[1] for r in rows))
        try:
            self.win.save_device_profile()
        except OSError:
            self.device.scan_offsets, self.device.scan_offset_enabled = previous
            self.say(t("fine.failed"), "bad")
            return
        self.accept()

    def _invalidate(self):
        self._stop_preview()
        self.ground = self.pending = self.new_pattern = None
        self.targets.clear()
        self.occupied.clear()
        self.confirm.setChecked(False)
        self._buttons()

    def _can_burn(self, d):
        return (self._can_read(d)
                and self.speeds and 0 < self.speeds[-1] <= self._top(d)
                and not (getattr(self.win, "rotary", None) or {}).get("enabled"))

    def _refuse(self, bounds, pos, count=None):
        x0, y0, x1, y1 = bounds
        w, h = (x1 - x0) / 2, (y1 - y0) / 2
        if self._holds():
            for left, bottom, right, top in self.occupied:
                if left - w < pos[0] < right + w and bottom - h < pos[1] < top + h:
                    return t("fine.overlap")
        cam = self.cam()
        if not cam or not cam.head():
            return ""
        ox, oy = cam.head().offset
        field = dict(x=sw.SCAN_FIELD["x"] + pos[0] - (x0 + x1) / 2,
                     y=sw.SCAN_FIELD["y"] + pos[1] - (y0 + y1) / 2)
        for k in range(count or len(self.speeds)):
            x, y = sw.scan_field_center(k, field)
            if not (0 <= x - ox <= self.device.width and 0 <= y - oy <= self.device.height):
                return t("scan.place.reach")
        return ""

    def burn(self, *, single=False):
        d = self.win.drv_now()
        if not self._idle() or not commit_typing() or not self._can_burn(d):
            self.say(t("fine.connection"))
            return
        indices = [self.selected] if single else list(range(len(self.speeds)))
        doc = sw.scan_offset_test([self.speeds[i] for i in indices], power=self.power.value())
        if own_z(self.device) or leaves_height(self.win, doc):
            self.say(height_word(self.device))
            return
        original = doc.bounds()
        self.locked = True
        self._buttons()
        try:
            place = PatternPlaceDialog(self.win, doc, over=self,
                                       refuse=lambda pos: self._refuse(original, pos, len(indices)))
            try:
                accepted = place.exec()
            finally:
                place.deleteLater()
            if not accepted or not getattr(doc, 'placed', False) or not self._can_burn(d) or not self.pad.still():
                return
            x, y, x1, y1 = doc.bounds()
            reason = self._refuse(original, ((x + x1) / 2, (y + y1) / 2), len(indices))
            if reason:
                self.say(reason)
                return
            if not self._holds() or self.camera_key != self._identity():
                self._invalidate()
            field = dict(x=sw.SCAN_FIELD["x"] + x - original[0], y=sw.SCAN_FIELD["y"] + y - original[1])
            before = getattr(d, "_job", None)
            self.win.run_test_doc(doc, "start", self.windowTitle())
            job = getattr(d, "_job", None)
            if job is None or job is before or not (d.busy or getattr(job, "finished", False)):
                self.say(t("fine.not_started"))
                return
            self.new_pattern = ({i: sw.scan_field_center(k, field) for k, i in enumerate(indices)}, doc.bounds())
            self.camera_key = self._identity()
            self.ground = burn_place.ground(self.win, d)
            self.confirm.setChecked(False)
            self.job.start(d)
        finally:
            self.locked = False
            self._buttons()

    def _ended(self, ok):
        if not ok or not self._holds() or not self.new_pattern:
            self._invalidate()
            self.say(t("fine.invalid"))
            return
        targets, bounds = self.new_pattern
        self.new_pattern = None
        self.occupied.append(bounds)
        self.targets.update(targets)
        for i in targets:
            self.photos.pop(i, None)
            self.edits[i].setValue(self.EMPTY)
        self.select(next(iter(targets)))
        self.say(t("fine.ready") if self.camera_key else t("fine.manual"), "ok")
        self._buttons()

    def measure(self):
        if not self._idle() or not self._holds() or not self.camera_key or self.camera_key != self._identity():
            return
        if not self.pad.still():
            return
        k = self.selected
        ox, oy = self.cam().head().offset
        if k not in self.targets:
            return
        x, y = self.targets[k]
        target = x - ox, y - oy
        pos = self.pad.position()
        if pos is None:
            return
        if math.dist(pos, target) > .05 and not self.pad.go_to(*target):
            self.say(t("scan.place.reach"))
            return
        self.pending = (k, target, time.monotonic())
        self.confirm.setChecked(False)
        self.view.set_frame(None)
        self.view.fit()
        self.caption.setText(t("fine.field", n=k+1, speed=f"{self.speeds[k]:g}"))
        from ..camera.live import feed
        try:
            self.stream = feed(self.cam().source).start()
            self.age.reset(self.stream.count)
        except Exception:
            self._stop_preview()
        self.say(t("fine.measuring", n=k+1), "soft")
        self._buttons()

    def _preview(self):
        if self.stream is None:
            return
        from .camera_panel import apply_image_settings, array_to_qimage
        count, frame = self.stream.count, self.stream.frame
        old = self.age.count
        if not self.age.observe(count, frame) or self.camera_key != self._identity():
            self.view.set_frame(None)
        elif old != count:
            try:
                view = apply_image_settings(frame, self.cam().settings)
                self.view.set_frame(array_to_qimage(view).copy())
            except (ValueError, TypeError, RuntimeError):
                self.view.set_frame(None)

    def _stop_preview(self):
        if self.stream is not None:
            self.stream.release()
            self.stream = None
            self.select(self.selected)

    def poll(self):
        self._preview()
        if self.locked or self.job.running:
            return
        if self.ground is not None and not self._holds():
            self._invalidate()
            self.say(t("fine.invalid"))
        self._buttons()
        if self.pending is None:
            return
        k, target, started = self.pending
        if time.monotonic() - started > 30 or self.camera_key != self._identity():
            self.pad.end_own()
            self._invalidate()
            self.say(t("fine.invalid"))
        elif self.pad.still():
            pos = self.pad.position()
            if pos is not None and math.dist(pos, target) <= .05:
                self._capture(k, target)

    def _capture(self, k, target):
        from .camera_panel import frame_from_feed, head_measure_picture
        from .head_board_ui import SETTLE_S
        cam, d = self.cam(), self.win.drv_now()
        cal = cam.head()
        expected = self.win._to_machine(target)

        def shoot():
            def standing():
                if self.pending is None:
                    return False
                state = d.query_status()
                return (state.state.startswith("Idle") and state.mpos is not None
                        and math.dist(expected[:2], state.mpos[:2]) <= .05)
            if not standing():
                return None
            time.sleep(SETTLE_S)
            if self.pending is None:
                return None
            frame = frame_from_feed(cam.source, max(2, int(cam.settings.get("warmup", 3))))
            return head_measure_picture(cam, frame) if standing() else None

        self.locked = True
        try:
            img = beside(d, shoot)
            if self.pending is None or not self._holds() or self.camera_key != self._identity():
                self.say(t("fine.invalid"))
                return
            if img is None:
                self.say(t("fine.retry"))
                return
            look = scaled(cal, (img.shape[1], img.shape[0]))
            result = measure_field(img, look.mm_per_px, look.rot_deg)
            self.record(k, img, result)
            self.say(t("fine.review") if result else t("fine.faint"), "ok" if result else "warn")
        except Exception:
            self.say(t("fine.retry"))
        finally:
            self._stop_preview()
            self.locked = False
            self.pending = None
            self._buttons()

    def done(self, result):
        if not self._idle():
            return
        self.timer.stop()
        self._stop_preview()
        self.view.painter_hook = None
        self.pad.stop()
        super().done(result)
