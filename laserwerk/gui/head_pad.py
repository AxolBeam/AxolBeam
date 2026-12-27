""
from __future__ import annotations

import math
import threading
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import burn_place
from .laser_point import PointButton
from .beside import beside
from .fresh_button import FreshButton
from .glas_dialog import InfoButton, info_box
from .texts import t
from .wizard_steps import BedMap, HeadArrows


def position_problem(d) -> str:
    """Why nothing may drive to a place now, in one sentence ("" = the position is confirmed): homed since the last
    connect, or, on a laser that reports it has no home switches ($22=0), the user confirmed the zero corner. What
    is not known counts as not confirmed. The driver alone lets a laser with $22=0 drive without that word."""
    if getattr(d, "alarm", None) is not None or (d.status.state or "").startswith(("Alarm", "Door")):
        return t("pos.alarm")
    if getattr(d, "homed", False):
        return ""
    try:
        homes = float(beside(d, d.settings)[22])        # asked beside the window: STOP stays usable
    except Exception:  # noqa: BLE001
        return t("pos.unknown")
    if homes == 1.0:
        return t("pos.home_first")
    if homes == 0.0:
        return "" if getattr(d, "manual_zero", False) else t("pos.corner_first")
    return t("pos.unknown")


def _now(host):
    """The driver, only to look at (MainWindow.drv_now)."""
    return host.drv_now() if hasattr(host, "drv_now") else host.driver()


def kept_back(d) -> str:
    """Why the driver lets nothing drive or burn since a reset nobody answered, in one sentence; "" when it does.
    While the beam may be on that is the emergency stop, not the way to connect."""
    if d is None or not getattr(d, "connected", False):
        return ""                               # head_hint and the footer have words of their own for that
    doubt = getattr(d, "_beam_doubt", None)
    if callable(doubt) and doubt() is True:
        return t("hint.beam_doubt")
    return t("hint.reset") if getattr(d, "_reset_told", False) is True else ""


def link_gone(win) -> bool:
    """What was reported last is old: the line broke, the Pi does not answer, or it has lost the laser itself."""
    d = getattr(getattr(win, "bridge", None), "drv", None)
    return getattr(win, "_link_gone", False) is True or d is not None and (
        getattr(d, "connected", True) is False or getattr(d, "link_ok", True) is False
        or getattr(d, "laser_ok", True) is False)


def beam_now(win):
    """For the displays: True / False as reported, None = nobody knows (no link, and no word that the beam is off)."""
    if getattr(win, "_beam_unknown", False) is True or link_gone(win) and getattr(win, "_link_gone", False) is not True:
        return None
    return bool(getattr(win.canvas, "beam_on", False))


def show_progress(bar, source, win) -> None:
    """The bar of the job, empty while nobody knows how far it is."""
    bar.setRange(source.minimum(), source.maximum())
    bar.setValue(source.minimum() if link_gone(win) else source.value())


def head_hint(host, window: bool = True) -> tuple[str, str]:
    ""
    try:
        d = _now(host)
        if d is None or not getattr(d, "connected", False):
            lost = getattr(host, "_link_gone", False) is True
            if lost and getattr(host, "_beam_unknown", False) is True:
                return t("hint.lost.beam"), "beam"      # the way to connect comes after his word that the beam is off
            return t("hint.offline" if not lost else "hint.lost.window" if window else "hint.lost"), ""
        state = d.status.state or ""
        if getattr(d, "remote", False) is True and hasattr(d, "connection_issue"):
            issue = d.connection_issue()
            if issue:
                return t(issue), ""
        if kept_back(d):
            return kept_back(d), ""             # every drive, also the zero run
        if host.home_ok() or getattr(d, "homing_active", False) is True or state.startswith("Home"):
            return "", ""
        homes = host.homes() if hasattr(host, "homes") else True
        if homes is None:
            asked = getattr(host, "_homes_ask", None)
            silent = asked is not None and asked[0] is d and asked[2]
            return t("pos.unknown" if silent else "hint.reading"), ""
        if not homes:
            if state.startswith(("Alarm", "Door")):
                return t("pos.alarm_corner"), ""
            return ("", "") if getattr(d, "manual_zero", False) else (t("pos.corner_first"), "")
        return t("pos.alarm" if state.startswith(("Alarm", "Door")) else "pos.home_first"), "home"
    except Exception:  # noqa: BLE001 - only a hint
        return "", ""


class HomeHint(QFrame):
    """The sentence of head_hint, big, with its one button. Whoever shows it calls refresh()."""

    def __init__(self, host, on_home, window: bool = True, parent=None):
        super().__init__(parent)
        self.host, self._on_home, self._act, self._window = host, on_home, "", window
        self.setObjectName("homehint")
        self.home_button = True                 # False: the main button of the window is the zero run, see StepButton
        self.danger = None
        self._look(False)
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 8, 10, 8)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setProperty("no_i18n", True)
        h.addWidget(self.label, 1)
        self.button = FreshButton()             # home or "the beam is off": never the second click for the other
        self.button.setProperty("no_i18n", True)
        self.button.setMinimumHeight(36)
        self.button.setStyleSheet("QPushButton { font-weight: bold; padding: 6px 16px; }")
        self.button.setAutoDefault(False)       # Enter never starts a zero run
        self.button.clicked.connect(self._go)
        h.addWidget(self.button)
        self.hide()

    def _look(self, danger: bool) -> None:
        """Red as soon as the beam may be on, blue for a way to go on."""
        if danger == self.danger:
            return
        self.danger = danger
        fill, edge = ("rgba(255, 60, 80, 0.32)", "2px solid #FF5A6E") if danger else ("rgba(38, 140, 220, 0.20)", "1px solid #37b6ff")
        self.setStyleSheet(f"QFrame#homehint {{ background: {fill}; border: {edge}; border-radius: 6px; }} "
                           f"QFrame#homehint QLabel {{ font-size: 14px; font-weight: {700 if danger else 600}; "
                           "background: transparent; border: none; }")

    def _go(self) -> None:
        if self._act == "home":
            self._on_home()
        elif self._act == "beam":
            self.host.beam_is_off()
        self.refresh()

    def refresh(self, offline: bool = True) -> None:
        """offline False: a laser that was simply never connected needs no hint here."""
        text, act = head_hint(self.host, self._window)
        if not offline and act != "home" and _now(self.host) is None and not getattr(self.host, "_link_gone", False):
            text, act = "", ""
        self._act = self.button.task = act
        self._look(text in (t("hint.beam_doubt"), t("hint.lost.beam")))
        if text != self.label.text():
            self.label.setText(text)
        name = t("hint.beam_off" if act == "beam" else "hint.home") if act else ""
        if name != self.button.text():
            self.button.setText(name)
        show = act == "beam" or bool(act) and self.home_button
        if self.button.isHidden() == show:
            self.button.setVisible(show)
        if self.isHidden() == bool(text):
            self.setVisible(bool(text))


class HeadPad(QWidget):
    """Arrows, home, step width and (where wanted) the weak laser dot, with the bed and the head beside them."""

    moved = Signal()
    halted = Signal()                           # STOP was pressed on this pad

    def __init__(self, host, parent=None, fire: bool = False, bed_map: bool = True):
        super().__init__(parent)
        self.host = host
        self._homes, self._asked, self._homes_of, self._answer = None, -1e9, None, None
        self._homing = False                    # a zero run asked for from here is on its way
        self.last_home = None                   # ticket of the last Home requested on this pad
        self._wait = None                       # (ticket, status number, time, moved, place): locked until the head stands
        self._drv_seen = None
        self._drives = (None, 0)                # (driver, its drive_count) when the last order went out
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.map = BedMap(host.doc.width, host.doc.height)
        self.map.setVisible(bed_map)
        row.addWidget(self.map, 1)
        side = QVBoxLayout()
        self.hint = HomeHint(host, self.home)   # a window with room for it puts it on top, over its whole width
        side.addWidget(self.hint)
        self.arrows = HeadArrows()
        self.arrows.step.connect(self.step)
        self.arrows.home.connect(self.home)
        side.addWidget(self.arrows)
        self.b_fire = PointButton(host, side)
        self.dot_power, self.fire_note = self.b_fire.power, self.b_fire.note
        self.b_fire.clicked.connect(self.fire_dot)
        self.b_fire.setVisible(fire)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        self.state.setMaximumWidth(220)
        side.addWidget(self.state)
        self.side = QVBoxLayout()               # the window puts its own buttons here: always in view beside the bed
        side.addLayout(self.side)
        self.b_stop = QPushButton(t("pad.stop"))
        self.b_stop.setStyleSheet("QPushButton { background: #d9262b; color: white; font-weight: bold; padding: 7px 14px; }")
        self.b_stop.setToolTip(t("pad.stop.tip"))
        self.b_stop.setAutoDefault(False)
        from .number_field import at_once
        at_once(self.b_stop).pressed.connect(self.halt)
        side.insertWidget(2, self.b_stop)       # right under the arrows: in view at every window size
        side.addStretch(1)
        row.addLayout(side)
        self.quiet = False                      # the window around it says what the state line would
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(300)
        self.refresh()

    # ------------------------------------------------------------------ state
    def _driver(self):
        try:
            return self.host.driver() if hasattr(self.host, "driver") else self.host._drv()
        except Exception:  # noqa: BLE001
            return None

    def ready(self) -> bool:
        """Connected, no alarm, position known: only then anything moves. A laser without home switches ($22=0,
        reported by the controller) counts when the user confirmed that the head stands in the zero corner."""
        try:
            d = self._driver()
            if kept_back(d):
                return False
            if self.host.home_ok():
                return True
            if d is None or not getattr(d, "connected", False):
                self._homes, self._wait, self._homing = None, None, False   # nothing waits over a cut
                return False
            if getattr(d, "alarm", None) is not None:
                return False
            if (d.status.state or "").startswith(("Alarm", "Door")) or not getattr(d, "manual_zero", False):
                return False
            if self._homes_of is not d:         # another connection, another controller: ask again
                self._homes, self._homes_of, self._answer = None, d, None
            if self._homes is None:
                self._ask_homes(d)
            return self._homes is False
        except Exception:  # noqa: BLE001
            return False

    def _ask_homes(self, d) -> None:
        ""
        a = self._answer
        if a is not None:
            if a.get("v") in (0.0, 1.0):
                self._homes, self._answer = a["v"] == 1.0, None
                return
            if not a["done"]:
                return                          # one question at a time
        if time.monotonic() - self._asked <= 2.0 or getattr(d, "busy", False):
            return
        self._asked = time.monotonic()
        a = self._answer = {"done": False}

        def ask():
            try:
                a["v"] = float(d.settings()[22])
            except Exception:  # noqa: BLE001 - no answer, not reported: stays unknown, asked again
                pass
            a["done"] = True
        threading.Thread(target=ask, daemon=True, name="homes").start()

    def _drop(self) -> None:
        self._wait, self._homing = None, False

    @staticmethod
    def locked() -> str:
        """Why the window around it lets nothing move yet ("" = it does), e.g. an open checklist. Set by that window."""
        return ""

    def still(self) -> bool:
        ""
        d = self._driver()
        try:
            if d is not self._drv_seen:         # another connection: nothing of the old one waits or homes on
                self._drv_seen = d
                self._drop()
            if self.locked() or not (self.ready() and d is not None and not d.busy):
                return False
            for w in (self.host, getattr(self.host, "win", None)):


                if w is not None and (getattr(w, "_beam_open", False) is True or getattr(w, "_firing", False) is True):
                    return False
            idle = (d.status.state or "").startswith("Idle") and not self._host_drives(d)
            if getattr(d, "homing_active", False) is True:
                return False
            if self._wait is not None:


                tk, seq0, t0, moved, pos0 = self._wait
                seq = getattr(d, "_status_seq", None)
                state = d.status.state or ""
                if state.startswith(("Jog", "Run", "Home")):
                    moved = True
                    self._wait = (tk, seq0, t0, True, pos0)
                    return False
                if isinstance(tk, dict):
                    if tk.get("drv") is not d:
                        self._drop()
                        return False
                    if not tk.get("done"):
                        if time.monotonic() - t0 > 10.0 and not self._homing:
                            self.state.setText(t("pad.no_report"))
                        return False
                    if not tk.get("ok"):        # refused: nothing moved, nothing to wait for
                        self._drop()
                        return idle
                    seq0 = tk.get("seq")
                    fresh = seq is not None and seq0 is not None and seq >= seq0 + 2
                else:
                    fresh = seq is not None and seq0 is not None and seq >= seq0 + 2
                    if seq is None or seq0 is None:     # a driver without a report counter: time has to do
                        fresh = time.monotonic() - t0 > 1.5
                    fresh = fresh and (moved or time.monotonic() - t0 > 0.6)
                if not (idle and fresh):


                    if time.monotonic() - t0 > 10.0:
                        self.state.setText(t("pad.no_report"))
                    return False
                if not moved and pos0 is not None and tk != "stop":
                    now = self.host.head_position() if hasattr(self.host, "head_position") else None
                    moved = bool(now) and math.hypot(now[0] - pos0[0], now[1] - pos0[1]) > 0.005
                moved = moved or (self._homing and isinstance(tk, dict))
                self._drop()
                if moved and tk != "stop":
                    self.moved.emit()           # the head stands where it was sent (a refused move moved nothing)
            return idle
        except Exception:  # noqa: BLE001
            return False

    def _host_drives(self, d) -> bool:
        """An order of the main window (an arrow, a macro, "Zu Position") is on its way, or was answered and no report
        has come since: "Idle" is then still the one from before the drive."""
        for w in (self.host, getattr(self.host, "win", None)):
            orders, last = getattr(w, "_bg_orders", None), getattr(w, "_bg_answered", None)
            if isinstance(orders, set) and any(o[0] is d for o in list(orders)):
                return True
            if isinstance(last, tuple) and last[0] is d and last[1] is not None:
                if getattr(d, "_status_seq", last[1]) < last[1] + 2:
                    return True
        return False

    def _order(self, tk) -> None:
        d = self._driver()
        pos = self.host.head_position() if hasattr(self.host, "head_position") else None
        self._drives = (d, getattr(d, "drive_count", 0))        # one more is the drive of this order
        self._wait = (tk, getattr(d, "_status_seq", None), time.monotonic(), False, tuple(pos[:2]) if pos else None)

    def position(self):
        """Where the head stands on the bed (work area mm), or None."""
        if not self.ready():
            return None
        pos = self.host.head_position() if hasattr(self.host, "head_position") else None
        return tuple(self.host._to_ws(pos)) if pos else None

    def _settle(self) -> None:
        ""
        d = self._driver()
        if d is not self._drv_seen:             # another connection: nothing of the old one waits, homes or stops
            self._drv_seen = d
            self._drop()
            self._stop_sent = None
        if self._wait is None:
            return
        tk = self._wait[0]
        if d is None or not getattr(d, "connected", False):
            self._drop()
            return
        if isinstance(tk, dict):
            if tk.get("drv") is not d or (tk.get("done") and not tk.get("ok")):
                self._drop()                    # refused or of another connection: nothing to wait for
        elif tk == "stop" and getattr(self, "_stop_sent", None) is None:
            try:
                known = bool(self.host.home_ok())
            except Exception:  # noqa: BLE001
                known = False
            if not known:
                self._drop()                    # stopped for certain, position lost: only Home goes from here

    def refresh(self) -> None:
        self._stop_report()
        self._settle()
        ok = self.ready()
        still = ok and self.still()
        kept, why = bool(kept_back(self._driver())), self.locked()
        for key, b in self.arrows.buttons.items():
            b.setEnabled(still or (key == "home" and not kept and not why and self._wait is None and not self._moving()))
        self.b_fire.refresh(still and self._may_fire())
        self.map.head = self.position()
        self.map.update()
        if why:
            self.state.setText(why)
        elif not ok:
            self.state.setText(t("pad.home.first"))
        elif self.state.text() in (t("pad.home.first"), self._why):
            self.state.setText("")
        self._why = why or self._why
        self.hint.refresh()
        self.state.setVisible(not self.quiet and (self.hint.isHidden() or self.state.text() != t("pad.home.first")))   # said once, big

    # ------------------------------------------------------------------ actions
    def _moving(self) -> bool:
        d = self._driver()
        try:
            return bool(d is not None and (d.busy or getattr(d, "homing_active", False) is True
                                           or (d.status.state or "").startswith(("Jog", "Home", "Run"))))
        except Exception:  # noqa: BLE001
            return False

    def halt(self) -> None:
        """STOP: the laser off and the move ended, at once. Always in reach where something can move."""
        self._halt()
        self.halted.emit()

    def hideEvent(self, e):  # noqa: N802 - Qt API
        ""
        if not e.spontaneous():
            self.end_own()
        super().hideEvent(e)

    def end_own(self) -> None:
        """The window closes: only the drive it began itself ends. A job or any other work on the laser goes on."""
        self.still()                            # a drive that has ended is noted as ended
        wait, d = self._wait, self._driver()
        if wait is None or wait[0] == "stop" or d is None or not getattr(d, "connected", False):
            return
        if getattr(d, "busy", False) or (d.status.state or "").startswith(("Run", "Hold")):
            return
        if d is not self._drives[0] or getattr(d, "drive_count", 0) > self._drives[1] + 1:
            return                              # somebody else has driven since: that one is not ended from here
        try:
            if self._homing:                    # a zero run does not end with a jog cancel
                d.abort(wait=False)
            else:
                d.jog_cancel()
        except Exception:  # noqa: BLE001 - said where it is still to be seen, and the full stop goes out
            show = getattr(self.host, "status_state", None)
            if show is not None:
                show.setText(t("pad.stop.failed"))
            try:
                d.abort(wait=False)
            except Exception:  # noqa: BLE001
                pass
        self._drop()

    def _halt(self) -> None:
        self.fire_off()
        try:
            if hasattr(self.host, "revoke_queued"):
                self.host.revoke_queued()       # what waits behind this step does not follow a STOP
        except Exception:  # noqa: BLE001
            pass
        d = self._driver()
        hard = False
        if d is None or not getattr(d, "connected", False):
            self.state.setText(t("pad.stop.failed"))    # nobody there to stop: never say "stopped"
            return
        try:
            if d is not None:
                from ..core.setup_wizard import stop as core_stop

                hard = core_stop(d, hard=self._homing, wait=False,
                                 abort_job=getattr(self.host, "stop_job", None))
        except Exception:  # noqa: BLE001
            self.state.setText(t("pad.stop.failed"))
            try:
                d.abort(wait=False)             # the full stop; over the Pi it stays open until the Pi confirms it
            except Exception:  # noqa: BLE001 - said above
                pass
            return
        self._homing = False
        self._order("stop")


        self._stop_sent = (hard, getattr(d, "_status_seq", None), time.monotonic())
        self.state.setText(t("pad.stop.sent"))

    def _stop_report(self) -> None:
        sent = getattr(self, "_stop_sent", None)
        if sent is None:
            return
        hard, seq0, t0 = sent
        d = self._driver()
        try:
            seq = getattr(d, "_status_seq", None)
            state = d.status.state or ""
            fresh = (seq is None or seq0 is None or seq >= seq0 + 2) and time.monotonic() - t0 > (0.5 if hard else 0.2)
            moving = ("Jog", "Run", "Home", "Hold") if hard else ("Jog", "Run", "Home")
            if hard:                            # the reset must have been answered (its welcome line), not only sent
                done = getattr(d, "_reset_done", None)
                fresh = fresh and (done is None or done.is_set())
            if d is not None and d.connected and fresh and not state.startswith(moving):
                self._stop_sent = None
                self.state.setText(t("pad.stopped.home") if hard else t("pad.stopped"))
                return
        except Exception:  # noqa: BLE001
            pass
        if time.monotonic() - t0 > 5.0:
            self._stop_sent = None
            self.state.setText(t("pad.stop.failed"))

    def _on_bed(self, pos) -> bool:
        ""
        w, h = float(self.host.doc.width), float(self.host.doc.height)
        if -0.05 <= pos[0] <= w + 0.05 and -0.05 <= pos[1] <= h + 0.05:
            return True
        self.state.setText(t("pad.outside"))
        return False

    def step(self, dx: float, dy: float) -> None:
        if self.arrows.width_mm() is None:
            self.state.setText(t("pad.width.bad"))
            return
        pos = self.position()
        if pos is None or not self.still():
            self.refresh()
            return
        w, h = float(self.host.doc.width), float(self.host.doc.height)
        if not self._on_bed(pos):
            return
        # an axis that was not asked for stays exactly where it is
        x = min(max(pos[0] + dx, 0.0), w) if dx else pos[0]
        y = min(max(pos[1] + dy, 0.0), h) if dy else pos[1]
        for got, want in ((x - pos[0], dx), (y - pos[1], dy)):
            if got * want < 0 or abs(got) > abs(want) + 1e-6:   # never the other way, never further than asked
                self.state.setText(t("pad.outside"))
                return
        if math.hypot(x - pos[0], y - pos[1]) < 1e-6:
            self.state.setText(t("pad.edge"))
            return
        self.state.setText(t("pad.edge") if (abs(x - pos[0] - dx) > 1e-6 or abs(y - pos[1] - dy) > 1e-6) else "")
        self._order(None)
        tk = self.host.move_head(*self.host._to_machine((x, y)))
        if isinstance(tk, dict) and self._wait is not None:
            self._wait = (tk,) + self._wait[1:]
        self.refresh()

    def go_to(self, x: float, y: float) -> bool:
        """Drive to a place on the bed (work area mm) after an explicit click, with the same locks as the arrows."""
        pos = self.position()
        if pos is None or not self.still():
            self.refresh()
            return False
        if not self._on_bed(pos):
            return False
        w, h = float(self.host.doc.width), float(self.host.doc.height)
        if not (0.0 <= x <= w and 0.0 <= y <= h):
            self.state.setText(t("pad.target.outside"))     # refused, never clamped to another place
            return False
        if math.hypot(x - pos[0], y - pos[1]) < 1e-6:
            return False
        self.state.setText("")
        self._order(None)
        tk = self.host.move_head(*self.host._to_machine((x, y)))
        if isinstance(tk, dict) and self._wait is not None:
            self._wait = (tk,) + self._wait[1:]
        self.refresh()
        return True

    def drive_to(self, place) -> bool:
        """go_to for a place given as one value."""
        return self.go_to(float(place[0]), float(place[1]))

    _why = ""

    def home(self) -> None:
        if self.locked() or self._moving() or self._wait is not None:
            return
        free = getattr(self.host, "home_free", None)        # asked before anything waits here: a no leaves the pad as it is
        if free is not None:
            if not free(self.window()) or self._moving() or self._wait is not None:
                self.refresh()
                return
        self._homing = True
        self._order(None)
        if hasattr(self.host, "home_head"):
            tk = self.host.home_head(asked=True) if free is not None else self.host.home_head()
            if isinstance(tk, dict):
                self.last_home = tk
                self._wait = (tk,) + self._wait[1:]
            return
        for name in ("move", "laser"):
            sig = getattr(getattr(self.host, name, None), "homeRequested", None)
            if sig is not None:
                sig.emit()
                return

    pi_fire = True

    def _may_fire(self) -> bool:
        return self.pi_fire or not burn_place.over_pi(self.host.driver() if hasattr(self.host, "driver") else None)

    def fire_dot(self) -> None:
        if self.b_fire.stop_if_active():
            return
        if not self.still() or not hasattr(self.host, "fire") or not self._may_fire():
            self.refresh()
            return
        if hasattr(self.host, "fire_dot"):
            self.b_fire.start_point()

    def fire_off(self) -> None:
        try:
            if hasattr(self.host, "fire"):
                self.host.fire(False)
        except Exception:  # noqa: BLE001
            pass

    def resume(self) -> None:
        """A window that was only hidden is shown again: watch the head again."""
        if not self._timer.isActive():
            self._timer.start(300)
        self.refresh()

    def stop_watching(self) -> None:
        """Out of sight for now, see resume()."""
        self._timer.stop()

    def stop(self) -> None:
        self._timer.stop()
        self.fire_off()


def _main(b) -> None:
    """The one button that leads on: blue, and as high as the others beside it."""
    b.setObjectName("primary")
    b.setStyleSheet("QPushButton#primary { min-height: 0px; }")


class StepButton(FreshButton):
    ""

    def __init__(self, ask, parent=None):
        """ask: brings the window up to date (and calls offer), asked again at the click."""
        super().__init__(parent=parent)
        self._ask, self._act = ask, None
        self.setObjectName("primary")
        _main(self)
        self.setAutoDefault(False)              # Enter in a number field never sends the head anywhere
        self.setProperty("no_i18n", True)
        self.clicked.connect(self._go)

    def offer(self, act, text: str, on: bool = True, pad=None) -> bool:
        """act: what the click does. pad: this step needs a head that knows where it is. True: the zero run is due."""
        due = pad is not None and pad.hint._act == "home"
        if pad is not None:
            pad.hint.home_button = False
            pad.hint.button.setVisible(pad.hint._act == "beam")
        if due:
            act, text, on = pad.home, t("hint.home"), not pad._moving() and pad._wait is None
        self._act = act
        self.task = text                        # another step: the second half of a double click does not press it
        if text != self.text():
            self.setText(text)
        self.setEnabled(bool(on))
        return due

    def _go(self) -> None:
        seen = self.text()
        self._ask()
        if self._act is not None and self.text() == seen and self.isEnabled():     # never a step that was not on it
            self._act()
            self._ask()


class ProbeAskDialog(QDialog):
    """Before the probe goes down: is it over the material? If not, move it with the arrows. No laser beam."""

    def __init__(self, host, parent=None):
        super().__init__(parent or host)
        self.setWindowTitle(t("probe.ask.title"))
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        from .glas_dialog import NoticeLabel
        self.text = text = NoticeLabel(t("probe.ask.text"), kind="attention")
        text.setWordWrap(True)
        v.addWidget(text)
        from .focus_anim import FocusAnim       # what happens next, moving: the probe goes down onto the plate
        self.anim = FocusAnim("probe", self)
        cfg = getattr(getattr(host, "device", None), "focus_setup", {}) or {}
        if cfg.get("method") == "probe":
            self.text.setTextFormat(Qt.PlainText)
            self.anim.set_value(cfg.get("extra", 0))
            self.text.setText(self.text.text()+"\\n"+t("guide.module_tip", module=cfg.get("module", ""),
                              extra=cfg.get("extra", 0), source=t("guide.origin."+cfg.get("source", "input"))))
        self.anim.setFixedHeight(150)
        v.addWidget(self.anim)
        self.pad = HeadPad(host, self)
        self.stopped = False                    # after a STOP nothing is measured any more, whoever asked starts anew
        self._began = self._link()
        self.pad.halted.connect(self.stop_seen)
        v.insertWidget(0, self.pad.hint)        # why the arrows are grey: first of all (B29)
        v.addWidget(self.pad, 1)
        row = QHBoxLayout()
        self.b_no = b_no = QPushButton(t("probe.ask.cancel"))
        b_no.setAutoDefault(False)
        b_no.clicked.connect(self.reject)
        self.b_go = StepButton(self.refresh)
        row.addWidget(b_no)
        row.addStretch(1)
        row.addWidget(self.b_go)
        v.addLayout(row)
        t_ = QTimer(self)
        t_.timeout.connect(self.refresh)
        t_.start(300)
        self._t = t_
        self.refresh()

    def _link(self) -> tuple:
        d = self.pad._driver()
        return connection(d), getattr(d, "stop_count", 0), getattr(self.pad.host, "_stop_n", 0)

    def refresh(self) -> None:
        now = self._link()
        if self._began[0][0] is None:
            self._began = now                   # opened before the laser was connected
        elif now != self._began:
            self.stop_seen()
        self.b_go.offer(self.accept, t("align.probe.go"), not self.stopped and self.pad.still(), self.pad)
        self.b_go.setVisible(not self.stopped)

    def stop_seen(self) -> None:
        """STOP, here or elsewhere, or another connection: only closing is left."""
        if self.stopped:
            return
        self.stopped = True
        self.text.setText(t("probe.ask.stopped"))
        self.b_go.hide()
        self.pad.arrows.setEnabled(False)
        self.b_no.setText(t("place.close_window"))

    def done(self, r):
        self._t.stop()
        self.pad.stop()
        super().done(r)


def connection(d) -> tuple:
    """Which connection this is. Over the Pi the driver stays the same one when the link breaks and comes back."""
    return (d, bool(getattr(d, "connected", False)), getattr(d, "link_ok", None), getattr(d, "reconnects", None),
            getattr(d, "laser_ok", None) is not False, getattr(d, "laser_drops", None))


class MarkPlaceDialog(QDialog):
    """Set n marks where the head stands: drive there, "Passmarke N hier setzen", and the last one can be taken
    back. Nothing is taken over by a click into a picture. points: the places in work area mm."""

    def __init__(self, host, n: int, parent=None, margin: float = 8.0, advice=None,
                 refuse=None):
        super().__init__(parent or host)
        self.n = int(n)
        self.refuse = refuse                    # refuse(points): these places are useless, "Fertig" stays closed
        self.advice = advice                    # advice(points): a sentence when all are set but lie badly, else ""
        self.margin = float(margin)             # the whole cross has to lie on the bed, not only its centre
        self.points: list[tuple[float, float]] = []
        self.setWindowTitle(t("place.title"))
        self.setMinimumSize(700, 420)
        self.link = None                        # connection() when the first mark was set
        self.aborted = False                    # a STOP or a lost connection: this start is over
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.text = QLabel("")
        self.text.setWordWrap(True)
        top.addWidget(self.text, 1)
        self.b_info = InfoButton()
        top.addWidget(self.b_info, 0, Qt.AlignTop)
        v.addLayout(top)
        self.info = info_box()
        self.info.setText(t("place.info"))
        self.info.hide()
        self.b_info.toggled.connect(self._show_info)
        v.addWidget(self.info)
        self.pad = HeadPad(host, self, fire=True)
        self.pad.halted.connect(self.abort)
        self._began = self._link()
        v.insertWidget(0, self.pad.hint)
        v.addWidget(self.pad, 1)
        row = QHBoxLayout()
        from .wizard_steps import BurnValues
        self.values = BurnValues(host, self, job_marks=host.marks_values())
        v.addWidget(self.values)
        self.b_place = StepButton(self._refresh)    # one clear next step: set the mark, and "Fertig" when all are set
        self.b_undo = QPushButton(t("place.undo"))
        self.b_undo.setToolTip(t("back.tip"))
        self.b_undo.setAutoDefault(False)
        self.b_undo.clicked.connect(self.undo)
        self.b_no = b_no = QPushButton(t("place.cancel"))
        b_no.setAutoDefault(False)
        b_no.clicked.connect(self.reject)
        self.b_done = FreshButton(t("place.done"))      # it comes where the last mark was set
        self.b_done.setAutoDefault(False)
        _main(self.b_done)
        self.b_done.clicked.connect(self.finish)
        row.addWidget(b_no)
        row.addStretch(1)
        row.addWidget(self.b_undo)
        row.addWidget(self.b_place)
        row.addWidget(self.b_done)
        v.addLayout(row)
        t_ = QTimer(self)
        t_.timeout.connect(self._refresh)
        t_.start(300)
        self._t = t_
        self._refresh()

    MIN_GAP = 10.0

    def _show_info(self, on: bool) -> None:
        """The window grows by the text: the arrows below keep their size."""
        self.info.setVisible(on)
        h = self.info.heightForWidth(self.text.width() + self.b_info.width()) + self.layout().spacing()
        self.resize(self.width(), self.height() + (h if on else -h))

    def _link(self) -> tuple:
        """The connection and its STOPs, those of the main window too."""
        d, host = self.pad._driver(), self.pad.host
        return connection(d), (getattr(d, "stop_count", 0), getattr(host, "_stop_n", 0))

    def abort(self) -> None:
        """A STOP ends the whole start that was prepared, not only this window: nothing can be set or finished any
        more. The window stays, so that it is seen whether the head really stopped."""
        if self.aborted:
            return
        self.aborted = True
        now = self._link()                      # no STOP was pressed, the connection is another one
        self._cut = now[0] != self._began[0] and now[1][1] == self._began[1][1]
        d = self.pad._driver()
        self._stop_at = (d, getattr(d, "_status_seq", None), time.monotonic())
        self.pad.quiet = True                   # one line tells it, the one at the top
        self.pad.state.hide()
        self.pad.arrows.setEnabled(False)
        for b in (self.pad.b_fire, self.b_place, self.b_undo, self.b_done):
            b.hide()
        self.b_no.setText(t("place.close_window"))
        self._refresh()

    def _stands(self) -> bool:
        """Reported after the STOP, not only sent: the head stands and the laser is off."""
        d, seq0, _t0 = self._stop_at
        host = self.pad.host
        if d is None or self.pad._driver() is not d or not getattr(d, "connected", False) \
                or not getattr(d, "link_ok", True) or getattr(d, "laser_ok", None) is False:
            return False
        if getattr(d, "_stop_open", None) is not None or d.busy or getattr(d, "homing_active", False) is True:
            return False                        # the Pi has not confirmed it yet, or something still runs
        reset, seq = getattr(d, "_reset_done", None), getattr(d, "_status_seq", None)
        if reset is not None and not reset.is_set():
            return False
        if any(getattr(host, x, False) is True for x in ("_beam_open", "_firing", "_fire_fault")):
            return False
        return (seq is not None and seq0 is not None and seq >= seq0 + 2
                and (d.status.state or "").startswith(("Idle", "Alarm")))

    def _stop_text(self) -> str:
        if self._cut:
            return t("place.link_gone")
        d = self._stop_at[0]
        pi = getattr(d, "over_pi", False) is True
        if pi and (not getattr(d, "connected", False) or not getattr(d, "link_ok", True)
                   or getattr(d, "_stop_open", None) is not None):
            return t("place.stop_unsent")       # the Pi has not taken it, it is only made up for later
        if self._stands():                      # the Pi repeats old reports, they prove nothing: only "sent" there
            return t("place.stop_pi" if pi else "place.stopped")
        if time.monotonic() - self._stop_at[2] > self.STOP_WAIT:
            return t("place.stop_open")
        return t("place.stop_pi" if pi else "place.stopping")

    STOP_WAIT = 3.0         # seconds without a report that it stands: then the emergency stop is named

    def free(self) -> bool:
        """Asked at the click: the head stands, nothing is on its way, and the laser is off for certain."""
        host = self.pad.host
        d = self.pad._driver()
        work = getattr(host, "_head_work", None)
        return (not self.aborted and self._link() == self._began and self.pad.still() and not getattr(host, "_fire_fault", False)
                and not (callable(work) and work(d)))

    def finish(self) -> None:
        self._refresh()
        from .number_field import commit_typing
        if self._complete() and self.free() and commit_typing(self):
            self.accept()

    def _complete(self) -> bool:
        return len(self.points) == self.n and not (self.refuse is not None and self.refuse(self.points))

    def place(self) -> None:
        pos = self.pad.position()
        if pos is None or len(self.points) >= self.n or not self.free():
            self._refresh()
            return
        w, h = float(self.pad.host.doc.width), float(self.pad.host.doc.height)
        if not (self.margin <= pos[0] <= w - self.margin and self.margin <= pos[1] <= h - self.margin):
            self.pad.state.setText(t("align.mark.edge"))
            return
        if any(math.dist(pos, p) < self.MIN_GAP for p in self.points):
            self.pad.state.setText(t("align.mark.near"))
            return
        if not self.points:
            self.link = self._began[0]          # the connection all of them belong to, not the one after the window
        self.points.append((float(pos[0]), float(pos[1])))
        self.pad.state.setText("")
        self._refresh()

    def undo(self) -> None:
        if self.points:
            self.points.pop()
        self._refresh()

    def _refresh(self) -> None:
        k = len(self.points)
        full = k >= self.n
        if self._began[0][0] is None:
            self._began = self._link()          # opened before the laser was connected
        elif not self.aborted and self._link() != self._began:
            self.abort()                        # STOP elsewhere, or another connection
            return
        if self.aborted:
            self.text.setText(self._stop_text())
            return
        free = self.free()
        said = t("place.all", n=self.n) if full else t("place.text", i=k + 1, n=self.n)
        if full and self.advice is not None:
            if getattr(self, "_advised", (None, ""))[0] != self.points:
                self._advised = (list(self.points), self.advice(self.points))
            said = self._advised[1] or said
        self.text.setText(said)
        home = self.b_place.offer(self.place, t("place.here", i=min(k + 1, self.n), n=self.n), free, self.pad)
        self.b_place.setVisible(home or not full)
        self.b_undo.setVisible(k > 0)
        self.b_done.setVisible(full and not home)
        self.b_done.setEnabled(free and self._complete())
        m = self.pad.map
        m.marks = list(self.points)
        m.done = set(range(k))
        m.selected = -1
        m.pulse(False)
        m.update()

    def done(self, r):
        self._t.stop()
        self.pad.end_own()                      # closed on the way: the drive ends too
        self.pad.stop()
        super().done(r)


__all__ = ["HeadPad", "HomeHint", "StepButton", "head_hint", "kept_back", "MarkPlaceDialog", "ProbeAskDialog"]
