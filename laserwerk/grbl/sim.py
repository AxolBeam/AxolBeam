""
from __future__ import annotations

import math
import os
import re
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

from .protocol import RX_BUFFER_SIZE, clean_gcode_line

WELCOME = "Grbl 1.1f ['$' for help]"
AXES = "XYZ"

DEFAULT_SETTINGS = {
    0: 10, 1: 25, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 10: 1, 11: 0.01, 12: 0.002,
    13: 0, 20: 0, 21: 1, 22: 1, 23: 3, 24: 100, 25: 3000, 26: 250, 27: 2,
    30: 1000, 31: 0, 32: 1,
    100: 80, 101: 80, 102: 400,
    110: 6000, 111: 6000, 112: 1000,
    120: 1000, 121: 1000, 122: 200,
    130: 443, 131: 397, 132: 63,
}

_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")


@dataclass
class Block:
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    duration: float           # simulated seconds
    jog: bool = False
    dwell: bool = False
    power: float = 0.0        # S value while laser is on, else 0
    feed: float = 0.0
    line_text: str = ""
    elapsed: float = 0.0
    ack_on_finish: bool = False  # G4: GRBL syncs the planner, dwells, then says ok


@dataclass
class SimEvent:
    t: float
    kind: str
    detail: str


@dataclass
class GrblSim:
    planner_size: int = 16
    rx_size: int = RX_BUFFER_SIZE
    time_scale: float = 1.0
    hz_bug: bool = False
    homing_seconds: float = 4.0
    limit_trip: float = -2.0
    settings: dict = field(default_factory=lambda: dict(DEFAULT_SETTINGS))
    firmware: str = "grbl"

    real_travel: tuple[float, float] | None = None
    steploss_speed: tuple[float, float] | None = None
    steploss_accel: tuple[float, float] | None = None
    steploss_mm: float = 0.5


    homing_semantics: str = "ts2"
    home_mpos: tuple[float, float] | None = None       # grbl_esp32: machine position of the switches
    # GRBL 1.1 runs no realtime protocol inside limits_go_home: "?" is not answered while it
    # homes (one report after the end). True = like the firmware.
    silent_homing: bool = True


    control_lights: bool = True

    def __post_init__(self):
        if self.homing_semantics not in ("ts2", "grbl", "grbl_force_origin", "grbl_esp32"):
            raise ValueError(f"homing_semantics {self.homing_semantics!r}")
        self._lock = threading.RLock()
        self._out: Callable[[bytes], None] = lambda b: None
        self.events: list[SimEvent] = []
        self.traffic: list[tuple[float, str, bytes]] = []  # (t, 'rx'|'tx', data)
        self.overflow = False
        self.burn_log: list[tuple[tuple[float, float], tuple[float, float], float]] = []
        self._thread: threading.Thread | None = None
        self._running = False
        self._t0 = time.monotonic()
        self._reset_state(power_on=True)

    # ------------------------------------------------------------------ io
    def attach(self, out: Callable[[bytes], None]) -> None:
        """Set the function that delivers bytes to the host and say hello."""
        self._out = out
        self._send(self._welcome())
        if self.state == "Alarm":
            self._send("[MSG:'$H'|'$X' to unlock]")

    def _welcome(self) -> str:
        return {"grblhal": "GrblHAL 1.1f ['$' or '$HELP' for help]",
                "fluidnc": "Grbl 3.9 [FluidNC v3.9.1 (wifi) '$' for help]",
                "grbl_lpc": "Grbl 1.1f ['$' for help]",
                "grbl_m3": "Grbl 1.1e ['$' for help]"}.get(self.firmware, WELCOME)

    def receive(self, data: bytes) -> None:
        """Bytes from the host."""
        with self._lock:
            self.traffic.append((self.now(), "rx", data))
            for b in data:
                ch = bytes([b])
                if ch == b"?":
                    if self.silent_homing and self.homing_left > 0:
                        self._status_owed = True          # answered when homing ends
                    else:
                        self._send(self._status_report())
                elif ch == b"!":
                    self.lit = 0.0
                    if self.state in ("Run", "Jog", "Idle"):    # GRBL 1.1 holds a standing head as well
                        self.state = "Hold"
                        self.hold_sub = 0
                elif ch == b"~":
                    if self.state == "Hold":
                        self.state = "Run" if self.planner else "Idle"
                elif ch == b"\x18":
                    self._soft_reset()
                elif ch == b"\x85":
                    self._jog_cancel()
                elif 0x90 <= b <= 0x94:
                    self.feed_ov = {0x90: 100, 0x91: self.feed_ov + 10, 0x92: self.feed_ov - 10,
                                    0x93: self.feed_ov + 1, 0x94: self.feed_ov - 1}[b]
                    self.feed_ov = max(10, min(200, self.feed_ov))
                elif 0x99 <= b <= 0x9D:
                    was = self.spindle_ov
                    self.spindle_ov = {0x99: 100, 0x9A: self.spindle_ov + 10, 0x9B: self.spindle_ov - 10,
                                       0x9C: self.spindle_ov + 1, 0x9D: self.spindle_ov - 1}[b]
                    self.spindle_ov = max(10, min(200, self.spindle_ov))
                    if self.control_lights and self.spindle_ov != was and self.laser != 5 and self.state not in ("Run", "Jog"):
                        self.lit = self.spindle * self.spindle_ov / 100.0
                        if self.lit:
                            self._event("beam", f"Strahl an im Stand ({self.state}): S{self.lit:g} durch den Leistungsregler")
                elif b >= 0x80:
                    pass  # other realtime commands: accepted and ignored
                else:
                    if len(self.rx) >= self.rx_size:
                        self.overflow = True
                        self._event("overflow", f"RX-Puffer voll, Byte {ch!r} verloren")
                        continue
                    self.rx.append(b)

    def _send(self, line: str) -> None:
        data = (line + "\r\n").encode()
        self.traffic.append((self.now(), "tx", data))
        self._out(data)

    def _event(self, kind: str, detail: str) -> None:
        self.events.append(SimEvent(self.now(), kind, detail))

    def now(self) -> float:
        return (time.monotonic() - self._t0) * self.time_scale

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="grbl-sim")
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=1)

    def _loop(self) -> None:
        last = self.now()
        while self._running:
            time.sleep(0.002)
            with self._lock:
                t = self.now()
                self._advance(t - last)
                last = t
                self._consume_lines()

    # --------------------------------------------------------------- state
    def _reset_state(self, power_on: bool = False) -> None:
        self.rx = bytearray()
        self.planner: deque[Block] = deque()
        if power_on:
            self.mpos = [0.0, 0.0, 0.0]
            self.loss = [0.0, 0.0, 0.0]   # reported minus true position (lost steps)
            self.wco = [0.0, 0.0, 0.0]
            self.state = "Alarm" if self.settings.get(22) else "Idle"
        self.hold_sub = 0
        self.absolute = True
        self.inches = False
        self.motion = 0
        self.feed = 0.0
        self.feed_ov = 100
        self.spindle_ov = 100
        self.lit = 0.0                  # S on the output of a head that stands, brought there by the power control
        self.spindle = 0.0
        self.laser = 5  # M5
        self.homing_left = 0.0
        self.homing_axes = ""
        self._status_owed = False
        self.pending_ok = False  # $H answered when done

    def _soft_reset(self) -> None:
        # A reset while the head moves loses position (ALARM:3). After a
        # completed feed hold the head stands still, so position is kept.
        moving = self.state in ("Run", "Jog", "Home") and bool(self.planner or self.homing_left > 0)
        self._event("reset", "Soft-Reset")
        alarm = moving or self.state == "Alarm"
        if self.planner:
            self.mpos = list(self._interp(self.planner[0]))
        if self._at_work():
            self._send("ok")
        self._reset_state(power_on=False)
        self.state = "Alarm" if alarm else "Idle"
        self._send(self._welcome())
        if moving:
            self._send("ALARM:3")
        if self.state == "Alarm":
            self._send("[MSG:'$H'|'$X' to unlock]")

    def _jog_cancel(self) -> None:
        if self.state == "Jog" or (self.planner and self.planner[0].jog):
            if self.planner:
                self.mpos = list(self._interp(self.planner[0]))
            self.planner = deque(b for b in self.planner if not b.jog)
            self.state = "Idle" if not self.planner else "Run"
            self._event("jog-cancel", "Jog abgebrochen")

    def _alarm(self, code: int, why: str) -> None:
        self.planner.clear()
        self.rx.clear()
        self.state = "Alarm"
        self._event("alarm", f"ALARM:{code} {why}")
        self._send(f"ALARM:{code}")
        self._send("[MSG:Reset to continue]")

    # --------------------------------------------------------------- motion
    def _interp(self, b: Block) -> tuple[float, float, float]:
        if b.duration <= 0:
            return b.end
        f = min(1.0, b.elapsed / b.duration)
        return tuple(s + (e - s) * f for s, e in zip(b.start, b.end))

    def _interp_at(self, b: Block, elapsed: float) -> tuple[float, float, float]:
        if b.duration <= 0:
            return b.end
        f = min(1.0, max(0.0, elapsed / b.duration))
        return tuple(s + (e - s) * f for s, e in zip(b.start, b.end))

    def pins(self) -> str:
        ""
        if self.homing_semantics != "ts2":
            return ""
        pos = self._interp(self.planner[0]) if self.planner and self.state in ("Run", "Jog", "Hold") else self.mpos
        return "".join(ax for i, ax in enumerate("XY") if pos[i] - self.loss[i] <= self.limit_trip + 1e-6)

    def _advance(self, dt: float) -> None:
        if self.homing_left > 0:
            self.homing_left -= dt
            if self.homing_left <= 0:
                self._finish_homing()
            return
        if self.state == "Hold":
            return
        if self.planner:
            self.lit = 0.0                      # every piece of a move sets the power anew
        while dt > 0 and self.planner:
            b = self.planner[0]
            if self.state not in ("Run", "Jog"):
                self.state = "Jog" if b.jog else "Run"
            use = min(dt, b.duration - b.elapsed)
            before = b.elapsed
            b.elapsed += use
            dt -= use
            pos = self._interp(b)
            self._stall(pos)
            true = [pos[i] - self.loss[i] for i in range(3)]
            if self._hits_switch(true) and not self._hits_switch(
                    [p - l for p, l in zip(self._interp_at(b, before), self.loss)]):
                # where exactly the switch trips (independent of the loop step and time_scale)
                lo, hi = before, b.elapsed
                for _ in range(40):
                    mid = (lo + hi) / 2
                    if self._hits_switch([p - l for p, l in zip(self._interp_at(b, mid), self.loss)]):
                        hi = mid
                    else:
                        lo = mid
                b.elapsed = hi
                pos = self._interp(b)
                true = [pos[i] - self.loss[i] for i in range(3)]
                if int(self.settings.get(21, 1) or 0):
                    self.mpos = list(pos)
                    self._alarm(1, "Endschalter X/Y")
                    return
            for i, ax in enumerate(AXES):
                lo, hi = self._range(i)
                if pos[i] > hi + 0.5 or (self.homing_semantics != "ts2" and pos[i] < lo - 0.5):
                    self._event("crash", f"{ax}={pos[i]:.2f} außerhalb Verfahrweg {lo:g} … {hi:g}: Schrittverlust")
            if b.elapsed >= b.duration - 1e-9:
                self.mpos = list(b.end)
                self._lose_steps(b)
                if b.power > 0 and b.start[:2] != b.end[:2]:
                    self.burn_log.append((b.start[:2], b.end[:2], b.power))
                self.planner.popleft()
                if b.ack_on_finish:
                    self._send("ok")
        if not self.planner and self.state in ("Run", "Jog"):
            self.state = "Idle"

    # ------------------------------------------------------- homing model
    def _axis_layout(self, i: int) -> tuple[float, float, bool, float]:
        ""
        T = float(self.settings[130 + i])
        sem = self.homing_semantics
        if sem == "ts2" or i > 1:
            return 0.0, T, False, 0.0
        minus = bool(int(self.settings.get(23, 0)) & (1 << i))
        pull = float(self.settings.get(27, 0) or 0)
        if sem == "grbl":
            return -T, 0.0, not minus, (-T + pull) if minus else -pull
        if sem == "grbl_force_origin":
            return (0.0, T, False, 0.0) if minus else (-T, 0.0, True, 0.0)
        hm = float((self.home_mpos or (0.0, 0.0))[i])
        return (hm, hm + T, False, hm + pull) if minus else (hm - T, hm, True, hm - pull)

    def _range(self, i: int) -> tuple[float, float]:
        lo, hi, _sw, _h = self._axis_layout(i)
        return lo, hi

    def _hits_switch(self, true) -> bool:
        if self.homing_semantics == "ts2":
            return true[0] < self.limit_trip or true[1] < self.limit_trip
        for i in range(2):
            lo, hi, at_hi, _h = self._axis_layout(i)
            if (at_hi and true[i] > hi - self.limit_trip) or (not at_hi and true[i] < lo + self.limit_trip):
                return True
        return False

    def _stall(self, pos) -> None:
        """Real travel smaller than $130/$131: the head stands at the stop, the motor
        goes on counting (the difference is lost)."""
        if not self.real_travel:
            return
        for i in range(2):
            if self.homing_semantics == "ts2":
                over = pos[i] - self.loss[i] - self.real_travel[i]
                if over > 1e-9:
                    self.loss[i] += over
                    self._event("stall", f"{AXES[i]} am Anschlag bei {self.real_travel[i]:g} mm: Schrittverlust")
                continue
            lo, hi, at_hi, _h = self._axis_layout(i)
            true = pos[i] - self.loss[i]
            if at_hi:       # far stop on the low side
                stop_at = hi - self.real_travel[i]
                over = stop_at - true
                if over > 1e-9:
                    self.loss[i] -= over
            else:
                stop_at = lo + self.real_travel[i]
                over = true - stop_at
                if over > 1e-9:
                    self.loss[i] += over
            if over > 1e-9:
                self._event("stall", f"{AXES[i]} am Anschlag bei {stop_at:g} mm: Schrittverlust")

    def _lose_steps(self, b: Block) -> None:
        """Step loss model: an axis driven above its limit speed (or with $120/$121 above the
        limit acceleration) loses steploss_mm on every move in + direction. One-sided on
        purpose, so back-and-forth runs drift like a real slipping axis."""
        if not (self.steploss_speed or self.steploss_accel) or b.dwell:
            return
        dist = math.dist(b.start, b.end)
        if dist <= 0:
            return
        for i in range(2):
            d = b.end[i] - b.start[i]
            if d <= 1e-9:
                continue
            v = min(b.feed * d / dist, float(self.settings.get(110 + i, b.feed)))
            over = bool(self.steploss_speed and v >= self.steploss_speed[i] - 1e-9)
            over |= bool(self.steploss_accel and float(self.settings.get(120 + i, 0)) > self.steploss_accel[i])
            if over:
                lost = min(d, self.steploss_mm)
                self.loss[i] += lost
                self._event("steploss", f"{AXES[i]} verliert {lost:g} mm bei {v:.0f} mm/min")

    def true_pos(self) -> tuple[float, float, float]:
        """Where the head really is, in machine coordinates (reported minus lost steps)."""
        with self._lock:
            pos = self._interp(self.planner[0]) if self.planner and self.state in ("Run", "Jog", "Hold") \
                else self.mpos
            return tuple(pos[i] - self.loss[i] for i in range(3))

    def bed_pos(self) -> tuple[float, float]:
        """Where the head physically stands, seen from the front: x from the left edge,
        y from the front edge. Sim convention: $23 bit set = the switch of that axis is
        left (X) or in front (Y), clear = right or back; machine 0 is at the switch and
        the machine coordinate grows away from it. Default $23=3: bed = machine."""
        x, y, _ = self.true_pos()
        if self.homing_semantics != "ts2":
            # GRBL: + runs right/back unless the $3 bit turns the motor round
            inv = int(self.settings.get(3, 0))
            out = []
            for i, m in enumerate((x, y)):
                lo, hi = self._range(i)
                out.append(hi - m if inv & (1 << i) else m - lo)
            return out[0], out[1]
        mask = int(self.settings.get(23, 3))
        w, h = self.real_travel or (float(self.settings[130]), float(self.settings[131]))
        return (x if mask & 1 else w - x, y if mask & 2 else h - y)

    def _finish_homing(self) -> None:
        axes = self.homing_axes
        if self.hz_bug and axes in ("X", "Y", "Z"):
            self.mpos = [0.0, 0.0, 0.0]
            self._event("hz-bug", f"$H{axes}: Firmwarefehler setzt alle Achsen auf 0")
        else:
            for ax in axes:
                i = AXES.index(ax)
                self.mpos[i] = self._axis_layout(i)[3]
                self.loss[i] = 0.0   # the switch finds the true position again
        self.homing_left = 0.0
        self.state = "Idle"
        self._send("ok")
        if self._status_owed:                  # the "?" that came during homing
            self._status_owed = False
            self._send(self._status_report())

    def _queue_move(self, target: list[float], rapid: bool, jog: bool, text: str, feed: float | None = None) -> None:
        start = tuple(self.planner[-1].end) if self.planner else tuple(self.mpos)
        end = tuple(target)
        dist = math.dist(start, end)
        if rapid:
            rate = min(self.settings[110], self.settings[111])
        else:
            rate = feed if feed is not None else self.feed
        dur = dist / rate * 60.0 if dist > 0 and rate > 0 else 0.0
        power = self.spindle if (self.laser in (3, 4) and not rapid and not jog) else 0.0
        self.planner.append(Block(start, end, dur, jog=jog, power=power, feed=rate, line_text=text))
        if self.state == "Idle":
            self.state = "Jog" if jog else "Run"

    # ---------------------------------------------------------- line input
    def _consume_lines(self) -> None:
        if self.state == "Hold" and not self.planner:
            return                      # held while it stood: no line is looked at before "~" or a reset
        while self.homing_left <= 0 and len(self.planner) < self.planner_size:
            nl = self.rx.find(b"\n")
            if nl < 0:
                return
            if self.planner and self.state != "Jog" and (self.planner[-1].ack_on_finish
                                 or self._syncs(clean_gcode_line(bytes(self.rx[:nl]).decode(errors="replace")))):
                return  # waits until the planner has run empty (while jogging: error:9 instead)
            raw = bytes(self.rx[:nl]).decode(errors="replace").strip("\r")
            del self.rx[:nl + 1]
            self._execute_line(raw)
            if self.homing_left > 0:
                return

    def _at_work(self) -> bool:
        """A line is taken up and not answered yet: a zero run, a dwell, or one that waits for the planner."""
        if self.homing_left > 0:
            return True
        if not self.planner or self.state == "Jog":
            return False
        if self.planner[-1].ack_on_finish:
            return True
        nl = self.rx.find(b"\n")
        return nl >= 0 and (len(self.planner) >= self.planner_size
                            or self._syncs(clean_gcode_line(bytes(self.rx[:nl]).decode(errors="replace"))))

    def _syncs(self, line: str) -> bool:
        """G4 and every change of the laser that is not part of a move. With M3 also the change between G1 and G0."""
        if line.startswith("$"):
            return False
        if "G4" in line:
            return True
        words = [(a, float(v)) for a, v in _WORD.findall(line)]
        if any(a == "M" and v in (3, 4, 5) and v != self.laser for a, v in words):
            return True
        if self.laser == 5 or any(a in AXES for a, _v in words):
            return False
        motion = next((v for a, v in words if a == "G" and v in (0, 1, 2, 3)), self.motion)
        return (any(a == "S" and v != self.spindle for a, v in words)
                or self.laser == 3 and (motion > 0) != (self.motion > 0))

    def _execute_line(self, raw: str) -> None:
        line = clean_gcode_line(raw)
        if not line:
            self._send("ok")
            return
        if len(raw) > 80 and not line.startswith("$"):
            self._send("error:11")
            return
        if line.startswith("$"):
            self._system(line)
            return
        if self.state in ("Alarm", "Jog"):

            self._send("error:9")
            return
        err = self._gcode(line, jog=False)
        if err >= 0:
            self._send(f"error:{err}" if err else "ok")

    def _system(self, line: str) -> None:
        if line.startswith("$J="):
            if self.state not in ("Idle", "Jog"):
                self._send("error:8")
                return
            err = self._gcode(line[3:], jog=True)
            self._send(f"error:{err}" if err else "ok")
            return
        if self.state not in ("Idle", "Alarm"):
            self._send("error:8")
            return
        if line == "$$":
            for k in sorted(self.settings):
                self._send(f"${k}={self.settings[k]}")
            self._send("ok")
        elif line == "$I":
            self._send({"grblhal": "[VER:1.1f.20251015:]\n[FIRMWARE:grblHAL]",
                        "fluidnc": "[VER:3.9 FluidNC v3.9.1:]",
                        "grbl_lpc": "[VER:1.1f.20260101:GRBL-LPC]",
                        "grbl_m3": "[VER:1.1e.20190101:GRBL-M3]"}.get(self.firmware, "[VER:1.1f.20261202:]"))
            self._send("[OPT:VML,15,128]")
            self._send("ok")
        elif line == "$G":
            g = "G90" if self.absolute else "G91"
            self._send(f"[GC:G{self.motion} G54 G17 G21 {g} G94 M{self.laser} M9 T0 F{self.feed:g} S{self.spindle:g}]")
            self._send("ok")
        elif line == "$#":
            self._send("[G54:" + ",".join(f"{v:.3f}" for v in self.wco) + "]")
            self._send("ok")
        elif line == "$X":
            if self.state == "Alarm":
                self._send("[MSG:Caution: Unlocked]")
            self.state = "Idle"
            self._send("ok")
        elif line in ("$H", "$HX", "$HY", "$HZ"):
            if not self.settings.get(22):
                self._send("error:5")
                return
            self.homing_axes = "ZXY" if line == "$H" else line[2]
            self.state = "Home"
            self.homing_left = self.homing_seconds
            self._event("homing", line)
            # ok is sent in _finish_homing
        elif line == "$":
            self._send("[HLP:$$ $# $G $I $N $x=val $Nx=line $J=line $SLP $C $X $H ~ ! ? ctrl-x]")
            self._send("ok")
        elif line == "$N":
            self._send("$N0=")
            self._send("$N1=")
            self._send("ok")
        else:
            m = re.match(r"^\$(\d+)=([-+]?\d*\.?\d+)$", line)
            if m:
                k = int(m.group(1))
                if k not in self.settings:
                    self._send("error:3")
                    return
                v = float(m.group(2))
                self.settings[k] = int(v) if v.is_integer() else v
                self._send("ok")
            else:
                self._send("error:3")

    def _gcode(self, line: str, jog: bool) -> int:
        words = _WORD.findall(line)
        if "".join(w[0] + w[1] for w in words) != line:
            return 1 if not jog else 16
        absolute = self.absolute
        motion = self.motion
        machine = False
        dwell = None
        g10 = False
        target: dict[str, float] = {}
        feed = None
        for letter, num in words:
            v = float(num)
            if letter == "G":
                if v in (0, 1, 2, 3):
                    motion = int(v)
                elif v == 4:
                    dwell = True
                elif v == 90:
                    absolute = True
                elif v == 91:
                    absolute = False
                elif v == 21:
                    self.inches = False
                elif v == 20:
                    self.inches = True
                elif v == 53:
                    machine = True
                elif v == 10 and not jog:
                    g10 = True              # G10 L2 P1 X.. Y..: set the G54 offset (stored in the controller)
                elif v in (17, 54, 94, 40, 49, 80, 92):
                    pass
                else:
                    return 20
            elif letter == "M":
                if v == 4 and self.firmware == "grbl_m3":
                    return 20
                if v in (3, 4, 5):
                    if not jog:
                        self.laser = int(v)
                        self.lit = 0.0
                elif v in (2, 30, 7, 8, 9):
                    pass
                else:
                    return 20
            elif letter == "S":
                self.spindle = v
            elif letter == "F":
                feed = v
            elif letter == "P":
                dwell = v if dwell else dwell
            elif letter in AXES:
                target[letter] = v * (25.4 if self.inches else 1.0)
            elif letter in "IJKRN" or (g10 and letter in "LP"):
                pass
            else:
                return 20
        if jog:
            if feed is None:
                return 22
            if not target:
                return 26
        if g10:
            for ax, v in target.items():
                self.wco[AXES.index(ax)] = v
            return 0
        if not jog:
            self.absolute = absolute
            self.motion = motion
            if feed is not None:
                self.feed = feed
        if dwell is not None and dwell is not True:
            start = tuple(self.mpos)
            self.planner.append(Block(start, start, float(dwell), dwell=True, line_text=line,
                                      ack_on_finish=True))
            if self.state == "Idle":
                self.state = "Run"
            return -1  # ok follows when the dwell has finished
        if not target:
            return 0
        base = list(self.planner[-1].end) if self.planner else list(self.mpos)
        dest = list(base)
        for ax, v in target.items():
            i = AXES.index(ax)
            if machine:
                dest[i] = v
            elif absolute:
                dest[i] = v + self.wco[i]       # work coordinates: G54 offset on top
            else:
                dest[i] = base[i] + v
        if jog and self.settings.get(20):
            for i in range(3):
                lo, hi = self._range(i)
                if dest[i] < lo or dest[i] > hi:
                    return 15
        if not jog and motion in (1, 2, 3) and (feed or self.feed) <= 0:
            return 22
        self._queue_move(dest, rapid=(motion == 0 and not jog), jog=jog, text=line,
                         feed=feed if jog else None)
        if jog and self.state == "Idle":
            self.state = "Jog"
        return 0

    def _standing_power(self) -> float:
        """What goes out while the head stands. M4: nothing. M3 with $32=1: on after G1, off after G0 (gcode.c, steps 4
        and 7: LASER_DISABLE)."""
        on = self.laser == 3 and (self.motion in (1, 2, 3) or not self.settings.get(32))
        return self.spindle if on else 0.0

    # --------------------------------------------------------------- report
    def _status_report(self) -> str:
        pos = self._interp(self.planner[0]) if self.planner and self.state in ("Run", "Jog", "Hold") else self.mpos
        st = self.state + (f":{self.hold_sub}" if self.state == "Hold" else "")
        speed = self.planner[0].feed if self.planner and self.state in ("Run", "Jog") else 0
        mp = ",".join(f"{v:.3f}" for v in pos)
        bf = f"{self.planner_size - len(self.planner)},{self.rx_size - len(self.rx)}"
        pn = self.pins()
        wco = ",".join(f"{v:.3f}" for v in self.wco)
        # like GRBL: the power that goes out now, not the S of the program (0 in rapids; M4: 0 while standing)
        if self.planner and self.state == "Run":
            b = self.planner[0]
            power = self._standing_power() if b.dwell else b.power
        else:
            power = self._standing_power() if self.state in ("Idle", "Run") else 0.0
        power = power or self.lit
        return (f"<{st}|MPos:{mp}|WCO:{wco}|Bf:{bf}|FS:{speed:g},{power:g}" + (f"|Pn:{pn}" if pn else "") +
                f"|Ov:{self.feed_ov},100,{self.spindle_ov}>")


# ---------------------------------------------------------------- other makers' machines
SIM_KINDS = {
    # a plain diode laser frame: no limit switches, no Z axis, 400 x 400
    "einfach": dict(settings={22: 0, 130: 400, 131: 400, 132: 0}),
    # as above, power scale 0-255 as some older boards have it
    "s255": dict(settings={22: 0, 30: 255, 130: 400, 131: 400, 132: 0}),
    # CNC style stock GRBL: homes to the rear right and counts into the negative
    "negativ": dict(settings={22: 1, 23: 0, 130: 300, 131: 180, 132: 45}, homing_semantics="grbl"),
}


def from_env(time_scale: float = 1.0) -> "GrblSim":
    ""
    kind = SIM_KINDS.get(os.environ.get("LASERWERK_SIM", "").strip().lower())
    if not kind:
        return GrblSim(time_scale=time_scale)
    sim = GrblSim(time_scale=time_scale, **{k: v for k, v in kind.items() if k != "settings"})
    sim.settings.update(kind["settings"])
    sim._reset_state(power_on=True)         # the alarm lock follows $22
    return sim


# ---------------------------------------------------------------- tcp mode
def serve_tcp(sim: GrblSim, host: str = "127.0.0.1", port: int = 2323,
              log_path: str | None = None, stop: threading.Event | None = None) -> None:
    """Make the simulator reachable over TCP (like a GRBL device on Ethernet).
    One client at a time. Every byte in both directions goes to log_path."""
    stop = stop or threading.Event()
    log = open(log_path, "a", encoding="utf-8") if log_path else None

    def write_log(direction: str, data: bytes) -> None:
        if log:
            log.write(f"{sim.now():10.3f} {direction} {data!r}\n")
            log.flush()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    srv.settimeout(0.5)
    sim.start()
    try:
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            conn.settimeout(0.2)

            def out(data: bytes, c=conn):
                write_log("<-", data)
                try:
                    c.sendall(data)
                except OSError:
                    pass

            sim.attach(out)
            while not stop.is_set():
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break
                write_log("->", data)
                sim.receive(data)
            conn.close()
            sim.attach(lambda b: None)
    finally:
        srv.close()
        sim.stop()
        if log:
            log.close()
