""
from __future__ import annotations

import math
from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QWidget

from . import burn_place, burnt_marks, z_height
from .texts import t

EDGE_MM = 5.0
NEAR_MM, FAR_MM = 6.0, 15.0     # between the two: apart in the photo, and both in it
OLD_MM = 15.0                   # to a cross that lies there already: the photo must not show it


class CrossPage:
    hc_pad = None               # HeadPad, made when the page is opened with a main window behind it
    _hc_live = None             # the head camera, only while its live picture is on the page
    _hc_last = None             # its picture that is shown

    def _build_crosses(self, v) -> None:
        from .camera_live import FrameView
        self.hc_place = QWidget()
        self.hc_place_row = QHBoxLayout(self.hc_place)
        self.hc_place_row.setContentsMargins(0, 0, 0, 0)
        self.hc_look = FrameView()
        self.hc_look.message = t("spot.wait")
        self.hc_look.hide()
        self.hc_place_row.addWidget(self.hc_look, 1)
        self.hc_place.hide()
        v.addWidget(self.hc_place, 4)
        self._hc_tick = QTimer(self)
        self._hc_tick.timeout.connect(self._crosses_tick)
        self._hc_was_on = False

        self._spots_of = None                   # what the spots were set with (_spot_ground)
        self._spot_watch = QTimer(self)
        self._spot_watch.timeout.connect(self.spots_hold)

    # ------------------------------------------------------------------ the height
    _z_on = False               # the probe measures now

    def _z_task(self) -> str:
        return z_height.task(self.win, self.driver(), self.profile)

    def z_confirm(self) -> bool:
        ok = z_height.of(self.win).confirm()
        self._hc_say("")
        self._enter_headcal()
        return ok

    def z_measure(self) -> bool:
        """The measuring of the main window, with its own question and arrows ("is the needle above the material?")."""
        d = self.driver()
        if d is None or self.moving or self.burning() or self.checklist_needed() or not self._position_ready(d):
            return False

        def done(err) -> None:
            self._z_on = False
            if self._closing:
                return
            self._update_nav_lock()
            if self.current_key() == "headcal":
                self._hc_say(t("z.failed", why=err) if err else "", self.HC_WARN)
                self._enter_headcal()
        self._hc_say(t("z.measuring"))
        self._z_on = True
        if not self.win.measure_reference(done=done):
            self._z_on = False
            self._hc_say("")
        self._update_nav_lock()
        self._hc_lock()
        return self._z_on

    # ------------------------------------------------------------------ do the spots still count?
    def _bed_frame(self) -> list:
        """How a place on the bed becomes a place of the machine, as this assistant sees it."""
        p = self.profile
        return [*map(float, self.bed()), str(p.origin), bool(p.swap_xy)]

    def _spot_ground(self):
        return burn_place.ground(self.win, self.driver(), self._bed_frame())

    def spots_hold(self) -> bool:
        """False: the head was homed or stopped, the line broke, the controller restarted or the bed is another one since the spots
        were set. The same numbers are another place then, so nothing may burn there."""
        if not self._spots() or self.burning() and not self._pad_on():
            return True
        if int(self.results.get("headcal_step", 0)) != 0 or self._hc_ask:       # burnt: only another bed moves them
            was = self.results.get("headcal_frame")
            if was is None or list(was) == self._bed_frame() or self.hc_way is not None:
                return True
        else:
            d = self.driver()
            if burn_place.holds(self._spots_of, self.win, d, self._bed_frame()) and not self.position_problem():
                return True
        self.drop_spots(burnt=True)
        return False

    def drop_spots(self, burnt: bool = False) -> None:
        if not self._spots() or not burnt and (int(self.results.get("headcal_step", 0)) != 0 or self._hc_ask):
            return
        self._spot_watch.stop()
        self.results["headcal_spots"], self.results["headcal_step"] = [], 0
        self.hc_draft = self.hc_shot = None
        self._hc_ask, self.hc_marks, self._spots_of = False, [], None
        self._hc_say(t("headcal.spot.dropped"), self.HC_WARN)
        if self.current_key() == "headcal" and not self._closing and not self.moving:
            self._enter_headcal()

    def _pi_refuses(self) -> bool:
        """No crosses of its own over the Pi (burn_place.over_pi)."""
        return burn_place.over_pi(self.driver()) and self.hc_way is None and int(self.results.get("headcal_step", 0)) in (0, 3)

    # ------------------------------------------------------------------ the spots
    def _spots(self) -> list[tuple[float, float]]:
        return [tuple(map(float, p)) for p in self.results.get("headcal_spots") or []]

    def _headcal_points(self):
        """Only measured or manually confirmed positions. Legacy profiles may lack both."""
        spots = self._spots()
        return tuple(sorted(spots)) if len(spots) == 2 else None

    def _spot_problem(self, pos) -> str:
        """Why the next cross cannot be here, "" = it can."""
        w, h = self.bed()
        if not (EDGE_MM <= pos[0] <= w - EDGE_MM and EDGE_MM <= pos[1] <= h - EDGE_MM):
            return t("align.mark.edge")
        if any(math.dist(pos, m) < OLD_MM for m in self._old_marks()):
            return t("headcal.spot.old")
        set_ = self._spots()
        if set_:
            dx, dy = abs(pos[0] - set_[0][0]), abs(pos[1] - set_[0][1])
            if not NEAR_MM <= math.hypot(dx, dy) <= FAR_MM or dy > dx / 2:
                return t("headcal.spot.apart")
            ox, oy = self._head_offset()        # (0, 0): not known, then the user drives there
            at = (pos[0] + set_[0][0]) / 2 - ox, (pos[1] + set_[0][1]) / 2 - oy
            if not (0 <= at[0] <= w and 0 <= at[1] <= h):
                return t("headcal.spot.reach")
        return ""

    def _old_marks(self) -> list:
        """The marks of the overview camera that lie burnt on the bed, as far as known."""
        from .head_board_ui import _key, host_frame
        for cam in [c for c in self.cameras() if c.kind == "overview"]:
            try:
                frame = host_frame(self.win)
            except AttributeError:
                return []
            marks = burnt_marks.load(frame, _key(cam), None, frame[:2])
            if marks:
                return marks
        return []

    def spot_here(self) -> bool:
        """"Kreuz n von 2 hier": where the head stands now. Refused spots are not kept."""
        d = self.driver()
        if d is None or self.moving or self.burning() or len(self._spots()) >= 2 or self._pi_refuses() \
                or self.checklist_needed() or not self._position_ready(d) or not self.spots_hold():
            return False
        pos = self._head_on_bed()
        if self.hc_pad is not None:
            at = self.hc_pad.position() if self.hc_pad.still() else None
            if at is None or pos is None or math.dist(at, pos) > 0.1:   # still driving, or two opinions about the place
                self._hc_say(t("spot.moving"), self.HC_WARN)
                return False
        if pos is None:
            self._hc_say(t("spot.moving"), self.HC_WARN)
            return False
        why = self._spot_problem(pos)
        if why:
            self._hc_say(why, self.HC_WARN)
            return False
        self.results["headcal_spots"] = [*map(list, self._spots()), [round(pos[0], 2), round(pos[1], 2)]]
        if self.results.get("headcal_locate") and len(self._spots()) == 2:
            self.results.update(headcal_step=1, headcal_frame=self._bed_frame())
            self.results.pop("headcal_locate", None)
        self._spots_of = self._spot_ground()
        self._spot_watch.start(200)
        self._hc_say("")
        self._enter_headcal()
        return True

    def spots_back(self) -> bool:
        """"Zurück" takes the last cross back before it leaves the page. False: there is none to take back."""
        if self.hc_way is not None or int(self.results.get("headcal_step", 0)) != 0 or not self._spots():
            return False
        self._hc_ask = False
        self.results["headcal_spots"] = [list(p) for p in self._spots()[:-1]]
        self._hc_say("")
        self._enter_headcal()
        return True

    # ------------------------------------------------------------------ arrows and live picture
    def _by_hand(self) -> bool:
        """Nobody knows where the camera sits: the user drives it over the two crosses."""
        return self._head_offset() == (0.0, 0.0)

    def _show_crosses(self, step: int) -> None:
        """Arrows with the bed while the spots are chosen, arrows with the live picture for the first look."""
        # nothing drives and nothing shines before the checklist is ticked
        own = self.hc_way is None and self.hc_draft is None and not self.checklist_needed() and not self._pi_refuses() \
            and self._hc_task() not in ("home", "corner", "z", "z_word")
        place = own and step == 0 and len(self._spots()) < 2
        look = own and step == 1 and self._by_hand()
        if (place or look) and self.hc_pad is None and getattr(self.win, "doc", None) is not None:
            from .head_pad import HeadPad
            self.hc_pad = HeadPad(self.win, self.hc_place, fire=True)
            self.hc_pad.pi_fire = False
            self.hc_pad.b_stop.hide()           # the STOP of this window is the one, it halts these arrows as well
            self.hc_pad.map.pulse(True)
            self.hc_place_row.addWidget(self.hc_pad, 1)
        on = (place or look) and self.hc_pad is not None
        self.hc_place.setVisible(on)
        self.hc_look.setVisible(on and look)
        if self.hc_pad is not None:
            m = self.hc_pad.map
            m.setVisible(place)
            m.marks, m.done, m.selected = self._spots(), set(range(len(self._spots()))), -1
            m.update()
            if on:
                self.hc_pad.resume()
                self._hc_tick.start(300)
        self._live_camera(on and look)
        if not on:
            self._leave_crosses()

    def _live_camera(self, on: bool) -> None:
        if on and self._hc_live is None and self.head_cam() is not None:
            from .camera_panel import feed
            self._hc_live = feed(self.head_cam().source).start()
        elif not on and self._hc_live is not None:
            self._hc_live.release()
            self._hc_live = self._hc_last = None

    def _leave_crosses(self) -> None:
        """Another page, or the window closes. A drive of these arrows has ended before (burning())."""
        self._hc_tick.stop()
        self._live_camera(False)
        if not self._row_on():
            self.hc_see.follow(None)
        if self.hc_pad is not None:
            self.hc_pad.stop()

    def _pad_on(self) -> bool:
        """The arrows of this page drive the head, or their STOP is not confirmed yet."""
        p = self.hc_pad
        return p is not None and p._timer.isActive() and bool(p._moving() or p._wait)

    def _pad_holder(self):
        """For stop(): these arrows like those of an assistant shown inside this window."""
        return SimpleNamespace(halt=self.hc_pad.halt, _pad=self.hc_pad) if self._pad_on() else None

    def _crosses_tick(self) -> None:
        if self.current_key() != "headcal":
            self._leave_crosses()
            return
        self.hc_pad.still()                     # notes a drive that has ended
        on = self._pad_on()
        if on != self._hc_was_on:
            self._hc_was_on = on
            self._update_nav_lock()
            self._hc_lock()
        img = self._hc_live.frame if self._hc_live is not None else None
        if img is not None and img is not self._hc_last:
            from ..camera.capture import array_to_qimage
            from .camera_panel import head_live_picture
            self._hc_last = img
            self.hc_look.set_frame(array_to_qimage(head_live_picture(self.head_cam(), img)))
