""
from __future__ import annotations

import math
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..camera import head_lens as HL
from ..camera.capture import array_to_qimage
from .first_drive import Consent
from .texts import t
from .wizard_base import GOOD, WARN, Page, WizardBase

SETTLE_S = 0.3          # after the head reported that it stands: the picture calms down
TOLERANCE_MM = 0.05     # the head must stand where it was sent
NOTE = "#c8d0d8"


class _Mail(QObject):
    """Results of the background work back into the window thread."""
    got = Signal(object, object)            # (callback, value)


class _End(Exception):
    """The row ends here. args[0] is the catalogue key explaining why."""


def note(text: str) -> None:
    """One line of the running record (core/diagnose.py), for looking at a measurement afterwards."""
    from . import trace
    trace.event("Linse der Kopfkamera", text)


def _keep(img) -> str:
    """The picture without the card, kept beside the record on this computer."""
    try:
        import cv2
        from ..core import diagnose
        ok, png = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR) if img.ndim == 3 else img)
        path = diagnose.keep_picture("linse_kopfkamera_fehlbild.png", png.tobytes()) if ok else ""
        return f", gespeichert: {path}" if path else ""
    except Exception:  # noqa: BLE001 - the record must never end a measurement
        return ""


class _Lost(_End):
    """The card was not found at this place, twice."""


class HeadLensWizard(WizardBase):
    TITLE = "headlens.title"
    _card_said = ""

    def __init__(self, cam, host, parent=None):
        self.cam, self.host = cam, host
        self.result: dict | None = None
        self.sets: list[np.ndarray] = []
        self.moves: list[tuple[float, float]] = []
        self._run = None                     # the measuring run while it goes, see _start
        self._starting = False
        self._closed = False
        self._mail = _Mail()
        self._mail.got.connect(lambda fn, v: fn(v))
        self._preview_corners = None
        self._preview_size = None
        self._looking = False
        self._preview_epoch = 0
        self._detected_at = None
        self._preview_at = None
        from .camera_live import PreviewAge
        self._preview_age = PreviewAge()
        super().__init__(parent)
        from .camera_panel import feed, geometry_only
        self._live = feed(cam.source).start()     # released when the window ends
        self._geom = geometry_only(cam.settings)
        self._source = cam.source
        self.start()



        self.b_stop_own = self.pad.b_stop
        top = QHBoxLayout()
        top.addStretch(1)
        top.addWidget(self.b_stop_own)
        self.layout().insertLayout(0, top)
        self.nav.insertWidget(self.nav.indexOf(self.b_next), self.b_measure)     # the main button of its page
        self.feedback.setVisible(bool(self.feedback.text()))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(100)

    # ------------------------------------------------------------------ pages
    def make_pages(self):
        return [Page("card", "headlens.page.card", build=self._build_card, headline="headlens.card.head"),
                Page("measure", "headlens.page.measure", build=self._build_measure, enter=self._enter_measure,
                     can_leave=lambda: self.result is not None or t("headlens.need"),
                     done=lambda: self.result is not None, headline="headlens.measure.head"),
                Page("done", "headlens.page.done", build=self._build_done, enter=self._enter_done,
                     headline="headlens.done.head")]

    def _build_card(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        from .glas_dialog import NoticeLabel
        lab = NoticeLabel(t("headlens.card.body"), kind="attention")
        lab.setWordWrap(True)
        v.addWidget(lab)
        from .head_lens_anim import CardAnim
        self.anim = CardAnim(mode="place")
        v.addWidget(self.anim, 1)
        self.b_print = QPushButton(t("headlens.print"))
        self.b_print.clicked.connect(self.print_cards)
        v.addWidget(self.b_print, 0, Qt.AlignLeft)
        return w

    def _build_measure(self) -> QWidget:
        from .camera_live import FrameView
        from .head_pad import HeadPad, StepButton
        w = QWidget()
        v = QVBoxLayout(w)
        from .glas_dialog import NoticeLabel
        self.instructions = QLabel(t("headlens.measure.body"))
        self.instructions.setWordWrap(True)
        v.addWidget(self.instructions)
        self.fit_lbl = NoticeLabel(kind="attention")
        v.addWidget(self.fit_lbl)
        row = QHBoxLayout()
        self.view = FrameView()
        self.view.setMinimumSize(320, 178)  # fit the full frame beside the arrow pad on small windows
        self.view.painter_hook = self._paint_corners
        row.addWidget(self.view, 3)
        self.pad = HeadPad(self.host, w, bed_map=False)
        self._pad = self.pad                     # the setup assistant's STOP looks for it (one hard stop per click)
        self.pad.b_stop.pressed.connect(self.stop_run)     # STOP of the pad: the run ends, nothing moves on
        self.pad.hint.home_button = False
        v.addWidget(self.pad.hint)
        self.pad.moved.connect(self._forget_card)
        from .head_lens_anim import CardAnim
        right = QVBoxLayout()
        self.pad_column = right
        right.addWidget(self.pad)
        self.example = CardAnim(mode="guide")
        self.example.setMaximumHeight(175)
        right.addWidget(self.example, 1)
        row.addLayout(right, 2)
        v.addLayout(row, 1)
        from .usb_controls import PictureControls
        self.picture_controls = PictureControls(v, self.view, self.cam, getattr(self.host, "camera_panel", None))
        self.keep_z = QCheckBox(t("headlens.keep_z"))
        v.addWidget(self.keep_z)
        self.b_measure = StepButton(self._offer_measure, parent=self)
        self.b_measure.hide()
        return w

    def _build_done(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.done_lbl = QLabel("")
        self.done_lbl.setWordWrap(True)
        self.detail_lbl = QLabel("")
        self.detail_lbl.setWordWrap(True)
        self.detail_lbl.setStyleSheet("color: #8a96a5;")
        v.addWidget(self.done_lbl)
        v.addWidget(self.detail_lbl)
        v.addStretch(1)
        return w

    def _enter_measure(self):
        self._forget_card()
        self.pad.resume()
        self.keep_z.setChecked(False)
        self.keep_z.setVisible(self.host.z_reference is not None)

    def _enter_done(self):
        r = self.result or {}
        key = HL.grade(r) if r else "headlens.need"
        self.done_lbl.setText(t(key) + ("" if key == "camera.headlens.uneven" else " " + t("headlens.done.next")))
        if r:
            n = lambda v, d: f"{v:.{d}f}".replace(".", ",")     # noqa: E731
            self.detail_lbl.setText(t("headlens.done.detail", px=n(r["rms_px"], 2), mm=n(r["rms_mm"], 3),
                                      tilt=n(r["tilt_deg"], 1), mmpp=n(r["mm_per_px"], 4))
                                    + ("" if r.get("z_mm") is not None else " " + t("headlens.done.z_unknown")))

    # ------------------------------------------------------------------ the card sheet
    def print_cards(self):
        from .head_cards import print_sheet
        print_sheet(self)

    def embedded(self):
        self.b_close.hide()
        self.b_print.hide()
        self._inside_setup = True
        self.refresh()

    def back(self):
        if getattr(self, "_inside_setup", False) and self.page.key == "card" and not self.busy:
            self.reject()
        else:
            super().back()

    # ------------------------------------------------------------------ live picture
    def _prep(self, img):
        from .camera_panel import apply_image_settings
        return apply_image_settings(img, self._geom)

    def _forget_card(self):
        """Neither an old overlay nor a late worker result belongs to a new place."""
        self._preview_epoch += 1
        self._detected_at = None
        self._preview_at = self._preview_corners = self._preview_size = None
        self._preview_age.reset(self._live.count)
        self._show_example(True)
        self.fit_lbl._kind = "attention"
        self.fit_lbl.setText(t("headlens.card.none"))
        self.view.set_frame(None)

    def _place(self):
        d = self.pad._driver()
        return (d, getattr(d, "reconnects", 0), getattr(d, "stop_count", 0),
                self.pad.position(), self.cam.source)

    def _card_ready(self):
        moved = self._preview_at is not None and self._preview_at != self._place()
        late = self._detected_at is not None and time.monotonic() - self._detected_at > self._preview_age.LIMIT_S
        if moved or late or not self._preview_age.current() or self._live.frame is None:
            self._forget_card()
        if self._preview_corners is None or self._preview_size is None:
            self._say_card(t("camera.no_picture" if self.view.img is None else "headlens.card.none"))
            return False
        fit = HL.card_fit(self._preview_corners, self._preview_size)
        if fit != "ok":
            self._say_card(t("camera.headlens.fit." + fit))
            return False
        return True

    def _tick(self):
        if self._run is not None and not self._run["valid"]():
            self.stop_run()           # also during a slow photo, wait_idle or fit
        if self.page is None or self.page.key != "measure":
            return
        self._offer_measure()
        if self.host.z_reference is None:
            self.keep_z.setChecked(False)
            self.keep_z.hide()
        try:
            img = self._live.frame
        except Exception:  # noqa: BLE001
            img = None
        count = self._live.count
        same = count == self._preview_age.count
        if not self._preview_age.observe(count, img):
            self._forget_card()
            self.fit_lbl.setText(t("camera.no_picture"))
            return
        if same:
            return
        img = self._prep(img)
        size = (img.shape[1], img.shape[0])
        if self._run is None:
            place = self._place()
            epoch = self._preview_epoch
            changed = self._preview_at is not None and (place != self._preview_at or size != self._preview_size)
            if not self.pad.still() or epoch != self._preview_epoch or changed:
                self._forget_card()
            elif not self._looking:
                self._preview_at, self._preview_size = place, size
                self._looking = True
                threading.Thread(target=self._look, args=(img, self._preview_epoch, self._preview_age.changed),
                                 daemon=True, name="karte").start()
        self.view.set_frame(array_to_qimage(img))

    def _look(self, img, epoch, captured):
        try:
            c = HL.find_corners(img, fast=True)
        except Exception:  # noqa: BLE001
            c = None
        self._mail.got.emit(self._accept_look, (epoch, captured, c, (img.shape[1], img.shape[0])))

    def _accept_look(self, reply):
        self._looking = False
        epoch, captured, c, size = reply
        if (self._closed or self.page.key != "measure" or self._run is not None
                or epoch != self._preview_epoch or self._preview_at != self._place()):
            return
        if time.monotonic() - captured > self._preview_age.LIMIT_S:
            self._forget_card()
            return
        self._detected_at = captured
        self._looked((c, size))

    def _show_example(self, show):
        self._example_needed = show
        from PySide6.QtWidgets import QBoxLayout
        compact = self.height() < 605
        self.pad_column.setDirection(QBoxLayout.LeftToRight if compact else QBoxLayout.TopToBottom)
        self.example.setVisible(show and (not compact or self.width() >= 765))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_example_needed"):
            self._show_example(self._example_needed)

    def _looked(self, v):
        c, size = v
        self._preview_corners = c
        self._show_example(c is None)
        self.fit_lbl._kind = "attention"
        if c is None:
            self.fit_lbl.setText(t("headlens.card.none"))
        else:
            fit = HL.card_fit(c, size)
            self.fit_lbl._kind = "ok" if fit == "ok" else "attention"
            self.fit_lbl.setText(t("camera.headlens.fit." + fit))
        # A later good frame must not restore a confirmation for a card that disappeared meanwhile.
        if self._starting and (c is None or fit != "ok"):
            self._preview_epoch += 1
        if self._card_said and self._card_said != self.fit_lbl.text():
            self.say("")
        self.view.update()

    def say(self, text: str, color: str = GOOD):
        self._card_said = ""
        if hasattr(self, "fit_lbl"):
            self.fit_lbl.setVisible(not text)
        super().say(text, color)
        self.feedback.setVisible(bool(text))

    def _say_card(self, text: str):
        """What is wrong with the card in the live picture, said at a click on "Messen": it goes when it is put right."""
        self.say(text, WARN)
        self._card_said = text

    def _paint_corners(self, p, w, h, s):
        c = self._preview_corners
        if c is None:
            return
        p.setPen(QPen(QColor(GOOD), 2.0 / max(s, 1e-6)))
        r = 3.0 / max(s, 1e-6)
        for x, y in c:
            p.drawEllipse(QPointF(float(x), float(y)), r, r)

    # ------------------------------------------------------------------ the run
    # The run follows the camera search of Print & Cut (tools12_ui.camera_print_cut): it belongs to the click, which
    # keeps the STOP count and the connection number; it runs as one camera work beside the window
    # (camera_panel._Runner: the driver's one gate refuses every line after a STOP, the main window knows that camera
    # work is on its way); valid() is asked before every move and after every picture; a head that does not stand
    # where the run put it ends the run. Nothing of it touches a widget.
    def start_run(self):
        """Measure from where the head stands now: two small probe moves, then the places of the plan."""
        if self._closed or self._starting or self._run is not None or self.page.key != "measure":
            return
        self._starting = True         # _search_waits and the confirmation both dispatch events
        try:
            self._start()
        finally:
            self._starting = False
            self._offer_measure()

    def _start(self):
        from .camera_panel import _Runner, geometry_only
        host = self.host
        d = self.pad._driver()
        stops, link = getattr(d, "stop_count", 0), getattr(d, "reconnects", 0)
        cancelled = getattr(host, "_stop_n", 0)

        def frame():
            return (host.drawing_key(), host.doc.width, host.doc.height, host.device.width, host.device.height,
                    host.device.origin, host.device.swap_xy)

        original = frame()
        pos = self.pad.position()
        if d is None or pos is None:
            self.say(t("headlens.run.home"), WARN)
            return
        if not self.pad.still():
            self.say(t("headlens.run.wait"), WARN)
            return
        if getattr(d, "remote", False):          # same delayed end rules as in camera_print_cut
            self.say(t("headlens.direct"), WARN)
            return
        if not self._card_ready():
            return
        epoch = self._preview_epoch

        def valid():
            """No STOP since the click, the same connection, no alarm, position known, nothing else on its way."""
            return (not self._closed and getattr(d, "stop_count", 0) == stops and self.pad._driver() is d
                    and getattr(d, "connected", True) and getattr(d, "link_ok", True)
                    and getattr(d, "reconnects", 0) == link and getattr(d, "alarm", None) is None
                    and not d.busy and not getattr(d, "homing_active", False)
                    and not (d.status.state or "").startswith(("Alarm", "Door", "Hold", "Home"))
                    and getattr(host, "_stop_n", 0) == cancelled and frame() == original
                    and self.cam.source == self._source
                    and self.cam.kind == "head" and geometry_only(self.cam.settings) == self._geom
                    and (getattr(d, "homed", False) or getattr(d, "manual_zero", False)))

        def ready():
            why = host._search_waits(d) or host.search_blocks(d)
            if self._closed:
                return False
            if (not valid() or self.page.key != "measure" or self.pad.position() != pos
                    or not self.pad.still() or self._preview_epoch != epoch):
                self._forget_card()
                self.say(t("headlens.run.stopped"), WARN)
                return False
            if not self._card_ready():
                return False
            if why:
                self.say(why, WARN)
                return False
            return True

        what = t("headlens.what", mm=f"{HL.MAX_TRAVEL_MM:g}")
        if not ready() or not host._confirm_real(what, beam=False) or not ready():
            return
        start, feed, z = tuple(pos), host.jog_speed(), self._z()
        self.keep_z.setChecked(False)
        self._runner = _Runner(host)
        self.sets, self.moves, self.result = [], [], None
        run = {"drv": d, "valid": valid, "stopped": False, "stops": stops}
        self._forget_card()
        self._run = run
        self.set_busy(True)
        self._lock(True)

        def work():
            with d.order(stops):                # the count at the click, even if STOP overtook _Runner.run
                return self._steps(run, d, start, feed, z)

        try:
            self._runner.run(work, lambda res, err: self._ended(run, res, err), Consent(host, self))
        except Exception as e:  # no worker to remove this runner's job when Thread.start fails
            self._runner.jobs.clear()
            self._runner.active = 0
            self.stop_run(t("headlens.run.failed", why=e))
            return
        if self._run is run:                    # run() itself asks search_blocks before starting
            host._headlens_owner = run
            host._headlens_drv = d

    def _release(self, run):
        if getattr(self.host, "_headlens_owner", None) is run:
            self.host._headlens_drv = None
            self.host._headlens_owner = None

    def _lock(self, on: bool):
        """While the row runs only STOP is free: no arrows, no Home, no second "Messen", no page change."""
        self.pad.arrows.setEnabled(not on)
        if hasattr(self.pad, "hint"):           # separate Home button
            self.pad.hint.setEnabled(not on)
        self.keep_z.setEnabled(not on)
        self._offer_measure()
        if not on:
            self.pad.refresh()

    def halt(self):
        """The STOP of a window this one is shown in (the setup assistant): the same as the STOP beside the arrows -
        the move ends and the whole row with it, nothing of it follows."""
        try:
            self.pad.halt()
        finally:
            self.stop_run()

    def stop_run(self, why: str | None = None):
        """STOP, a refused move, a lost position or the window closes: the run ends here, nothing moves on. The
        worker sees it at its next question (valid()) and the driver's gate refuses whatever it would still send."""
        r = self._run
        if r is None:
            return
        self._forget_card()
        r["stopped"] = True
        self._run = None
        self.sets, self.moves = [], []
        try:
            self._runner.revoke()
        except Exception:  # noqa: BLE001
            pass
        self._release(r)
        if (self.pad._wait is None and self.pad._driver() is r["drv"]
                and r["drv"].stop_count != r["stops"]):
            self.pad._order("stop")             # external STOP: arrows wait for fresh reports too
        self.set_busy(False)
        self._lock(False)
        self.say(why or (t("headlens.run.stopped") + " " + t("headlens.run.again")), WARN)

    def _stands_at(self, st, at) -> bool:
        return (st.state or "").startswith("Idle") and st.mpos is not None and len(st.mpos) >= 2 \
            and all(abs(float(st.mpos[i]) - float(at[i])) <= TOLERANCE_MM for i in (0, 1))

    def _steps(self, run, d, start, feed, z):
        """One camera job through the fit: (sets, moves, size, lens) or a catalogue key why it ended."""
        from .camera_panel import camera_move, click_driver, frame_from_feed
        host = self.host

        def ok():
            return not run["stopped"] and run["valid"]() and click_driver(host)[0] is d

        def check():
            if not ok():
                raise _End("headlens.run.stopped")

        def standing(at):
            check()
            st = d.query_status()
            check()
            if not self._stands_at(st, at):
                raise _End("headlens.run.moved")
            return st

        w, h = float(host.doc.width), float(host.doc.height)
        origin = last = host._to_machine(start)
        size = None

        def take(m, n):
            nonlocal last, size
            x, y = start[0] + m[0], start[1] + m[1]
            if not (0.0 <= x <= w and 0.0 <= y <= h):
                raise _End("headlens.run.outside")
            at = host._to_machine((x, y))
            st = standing(last)                 # never drive back from an unexpected position
            if not self._stands_at(st, at):
                if not (math.dist(origin, at) <= HL.MAX_TRAVEL_MM
                        and math.dist(st.mpos[:2], at) <= HL.MAX_TRAVEL_MM):
                    raise _End("camera.headlens.nofollow")
                with camera_move():
                    check()
                    try:
                        d.jog_to(*at, feed)
                        check()
                        st = d.wait_idle(60.0)
                    except Exception:
                        if not run["stopped"] and d.connected and d.stop_count == run["stops"]:
                            d.jog_cancel()      # timeout or lost answer: a jog may still be running
                        raise
                check()
                if not self._stands_at(st, at):
                    raise _End("headlens.run.refused")
            time.sleep(SETTLE_S)
            standing(at)
            self._mail.got.emit(self._progress, (run, n))
            c = None
            for _ in range(2):                  # one bad picture is taken once more, without moving
                img = self._prep(frame_from_feed(self._source, max(2, int(self.cam.settings.get("warmup", 3)))))
                standing(at)
                last = run["last"] = at
                run["away"] = math.dist(at, origin) > HL.PROBE_MM + 0.1    # the probes hardly leave it
                current = (img.shape[1], img.shape[0])
                if size is not None and current != size:
                    raise _End("camera.headlens.invalid")
                size = current
                c = HL.find_corners(img)
                if c is not None and first is not None:
                    try:
                        HL.same_order([first, c])      # something else read as the card: no picture either
                    except HL.HeadLensError:
                        c = None
                if c is not None:
                    break
            if c is None:
                note(f"Bild {n}: Karte zweimal nicht gefunden, Kopf {m[0]:+.1f}/{m[1]:+.1f} mm vom Start, "
                     f"Bild {size[0]} x {size[1]}{_keep(img)}")
                raise _Lost("headlens.run.lost")
            if n == 1:                         # the preview can predate the final jog or the confirmation
                fit = HL.card_fit(c, size)
                note(f"Karte: ein Feld {HL.square_px(c):.1f} Pixel, Bild {size[0]} x {size[1]}, {fit}")
                if fit != "ok":
                    raise _End("camera.headlens.fit." + fit)
            return c

        first = None                            # corners of the first picture: which way round the card lies
        try:
            p = HL.PROBE_MM
            c0 = first = take((0.0, 0.0), 1)
            probes = [(p, 0.0), (0.0, p)]
            shifted = [take(m, i).mean(0) for i, m in enumerate(probes, 2)]
            try:
                A = HL.follow_matrix(c0.mean(0), shifted, probes)
                moves = HL.head_moves(c0.mean(0), A, size, c0)
            except HL.HeadLensError:
                raise                           # says itself what to do
            except ValueError:
                return "camera.headlens.nofollow"
            for mx, my in moves:                 # every place is checked before the first big move
                if not (0.0 <= start[0] + mx <= w and 0.0 <= start[1] + my <= h):
                    return "headlens.run.outside"
            sets, seen, missed = [], [], []
            for i, m in enumerate(moves, 4):
                try:
                    sets.append(take(m, i))
                    seen.append(m)
                except _Lost:
                    missed.append(m)
                    if len(missed) > HL.may_miss(len(moves)):
                        raise
            moves = seen
            note(f"{len(sets)} Bilder gut, {len(missed)} ausgelassen")
            check()
            self._mail.got.emit(self._progress, (run, None))
            lens = HL.calibrate(sets, moves, size, z_mm=z, missed_mm=missed)
            note(f"Ergebnis: Abweichung {lens['rms_px']:.2f} Pixel = {lens['rms_mm']:.3f} mm, ein Feld "
                 f"{lens['square_mm']:.3f} mm, {lens['mm_per_px']:.4f} mm je Pixel, Kamera {lens['tilt_deg']:.1f} Grad "
                 f"schräg, größter Versatz {lens['slip_mm']:.2f} mm")
            return sets, moves, size, lens
        except (_End, HL.HeadLensError) as e:
            return e.args[0]
        except Exception as e:  # noqa: BLE001 - a refused line, no report, an alarm on the way
            return "headlens.run.stopped" if not ok() else ("headlens.run.failed", str(e))

    def _progress(self, progress):
        run, n = progress
        if self._run is run:
            self.say(t("headlens.run.calc") if n is None else t("headlens.run.step", i=n), NOTE)

    def _ended(self, run, res, err):
        if self._run is not run:                 # stopped meanwhile: nothing of it is used
            return
        if not run["valid"]():
            self.stop_run()
            return
        if err is not None:
            res = ("headlens.run.failed", str(err))
        if isinstance(res, str) or (isinstance(res, tuple) and len(res) == 2):
            key, why = (res, None) if isinstance(res, str) else res
            said = t(key, why=why) if why is not None else t(key)
            if run.get("away") and key not in ("headlens.run.stopped", "headlens.run.moved", "headlens.run.refused"):
                said += " " + t("headlens.run.again")
            self.stop_run(said)
            return
        sets, moves, size, lens = res
        if not self._stands_at(run["drv"].status, run["last"]):
            self.stop_run(t("headlens.run.moved"))
            return
        self._release(run)
        self._run = None
        self.set_busy(False)
        self._lock(False)
        self.sets, self.moves, self._size = sets, moves, size
        self.result = lens
        self.say(t(HL.grade(lens)), GOOD)
        self.refresh()
        self.next()

    def _z(self):
        """A reference alone cannot detect a hand turn. Only keep the height when explicitly confirmed."""
        if not self.keep_z.isChecked() or self.host.z_reference is None:
            return None
        try:
            mpos = self.pad._driver().status.mpos
            return float(mpos[2]) if mpos is not None and len(mpos) > 2 else None
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------ for the caller
    def _offer_measure(self):
        if self._closed or self.page.key != "measure" or self.busy or self._starting or self._run is not None:
            self.b_measure.setEnabled(False)
            self.instructions.hide()
            return
        self.pad.hint.refresh()
        self.instructions.setVisible(self.pad.hint.isHidden() and self.pad._wait is None)
        seen = (self._preview_corners is not None and self._preview_size is not None
                and self._preview_age.current() and self._preview_at == self._place()
                and HL.card_fit(self._preview_corners, self._preview_size) == "ok")
        self.b_measure.offer(self.start_run, t("headlens.measure.start"), self.pad._wait is None and seen, self.pad)

    def refresh(self):
        super().refresh()
        if self.page is not None and self.page.key == "card":
            self.b_next.setText(t("guide.card.go"))
            if getattr(self, "_inside_setup", False):
                self.b_back.setEnabled(not self.busy)
        if getattr(self, "page", None) is not None and self.page.key == "measure" and self.result is None:
            self.b_next.setVisible(False)        # one main button per page: "Messen"; after the measurement it
                                                 # goes on to the result by itself
        b = getattr(self, "b_measure", None)
        if b is not None and getattr(self, "page", None) is not None:
            b.setVisible(self.page.key == "measure")
            b.setObjectName("primary" if self.result is None else "ghost")
            b.setStyleSheet(self.b_next.styleSheet() if self.result is None else "")
            self._offer_measure()

    def image_settings(self) -> dict:
        return dict(self.cam.settings)

    def confirm_close(self) -> bool:
        """Closing while the head moves: STOP first, then close."""
        self.halt()
        return True

    def done(self, r):
        from .camera_panel import _no_prompts
        if self.cam.lens and _no_prompts():
            # Without the panel's replacement question an existing lens must survive even an accepted dialog.
            self.result = None
        self._closed = True
        self._timer.stop()
        pad = getattr(self, "pad", None)
        if self._run is not None or (pad is not None and (pad._moving() or (pad._wait and pad._wait[0] != "stop"))):
            self.halt()
        self.stop_run()
        for fn in (getattr(self, "pad", None) and self.pad.stop, self._live.release,
                   getattr(self, "anim", None) and self.anim.stop):
            try:
                if fn:
                    fn()
            except Exception:  # noqa: BLE001
                pass
        super().done(r)
