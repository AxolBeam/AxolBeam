"""Reading G-code into moves and estimating the run time like a GRBL planner
(acceleration and junction deviation), for the preview and job time."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass


@dataclass
class Kinematics:
    accel: float = 500.0
    max_rate: float = 10000.0
    junction_dev: float = 0.01


@dataclass
class Move:
    x0: float
    y0: float
    x1: float
    y1: float
    feed: float        # mm/min (max_rate for rapids)
    rapid: bool
    power: float       # S value (0 = laser off)
    line: int          # index of the G-code line

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    @property
    def burning(self) -> bool:
        return not self.rapid and self.power > 0


_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")


def parse_moves(lines, kin: Kinematics | None = None) -> list[Move]:
    kin = kin or Kinematics()
    x = y = 0.0
    absolute = True
    motion = 0
    feed = 1000.0
    s = 0.0
    laser_on = False
    k = 1.0                      # mm per file unit: G20 (inches) -> 25.4, G21 -> 1
    out = []
    for n, raw in enumerate(lines):
        line = raw.split(";")[0].upper()
        line = re.sub(r"\(.*?\)", "", line).replace(" ", "")
        if not line or line.startswith("$"):
            continue
        words = _WORD.findall(line)
        nx, ny = x, y
        has_xy = False
        for w, v in words:
            v = float(v)
            if w == "G":
                g = int(v) if v.is_integer() else v
                if g in (0, 1, 2, 3):
                    motion = g
                elif g == 90:
                    absolute = True
                elif g == 91:
                    absolute = False
                elif g == 20:
                    k = 25.4
                elif g == 21:
                    k = 1.0
            elif w == "M":
                if v in (3, 4):
                    laser_on = True
                elif v == 5:
                    laser_on = False
            elif w == "F":
                feed = v * k
            elif w == "S":
                s = v
            elif w == "X":
                nx = v * k if absolute else nx + v * k
                has_xy = True
            elif w == "Y":
                ny = v * k if absolute else ny + v * k
                has_xy = True
        if has_xy and (nx, ny) != (x, y):
            rapid = motion == 0
            out.append(Move(x, y, nx, ny, kin.max_rate if rapid else min(feed, kin.max_rate), rapid,
                            0.0 if (rapid or not laser_on) else s, n))
            x, y = nx, ny
    return out


def plan_times(moves: list[Move], kin: Kinematics | None = None) -> list[float]:
    """Seconds for every move: trapezoid profiles with junction speeds as GRBL computes them."""
    kin = kin or Kinematics()
    a = kin.accel
    n = len(moves)
    if not n:
        return []
    v = [m.feed / 60.0 for m in moves]
    L = [m.length for m in moves]
    u = [((m.x1 - m.x0) / l, (m.y1 - m.y0) / l) if l > 0 else (0.0, 0.0) for m, l in zip(moves, L)]
    entry_max = [0.0] * (n + 1)          # entry speed of move i; entry_max[n] = final stop
    for i in range(1, n):
        cos_t = -(u[i - 1][0] * u[i][0] + u[i - 1][1] * u[i][1])
        if cos_t > 0.999999:        # full reversal
            vj = 0.0
        elif cos_t < -0.999999:     # straight on
            vj = 1e9
        else:
            sin_h = math.sqrt(0.5 * (1.0 - cos_t))
            vj = math.sqrt(a * kin.junction_dev * sin_h / (1.0 - sin_h))
        entry_max[i] = min(vj, v[i - 1], v[i])
    ent = entry_max[:]
    for i in range(n - 1, -1, -1):      # backward: must be able to brake
        ent[i] = min(ent[i], math.sqrt(ent[i + 1] ** 2 + 2 * a * L[i]))
    for i in range(n):                  # forward: must be able to reach
        ent[i + 1] = min(ent[i + 1], math.sqrt(ent[i] ** 2 + 2 * a * L[i]))
    times = []
    for i in range(n):
        v0, v1, vm, l = ent[i], ent[i + 1], v[i], L[i]
        if l <= 0:
            times.append(0.0)
            continue
        vp = math.sqrt(max(0.0, (2 * a * l + v0 * v0 + v1 * v1) / 2))
        if vp <= vm:
            times.append(max(0.0, (vp - v0) / a + (vp - v1) / a))
        else:
            d1 = (vm * vm - v0 * v0) / (2 * a)
            d2 = (vm * vm - v1 * v1) / (2 * a)
            times.append((vm - v0) / a + (vm - v1) / a + max(0.0, l - d1 - d2) / vm)
    return times


@dataclass
class JobStats:
    cut_mm: float
    travel_mm: float
    seconds: float


def stats(moves: list[Move], times: list[float]) -> JobStats:
    cut = sum(m.length for m in moves if m.burning)
    travel = sum(m.length for m in moves if not m.burning)
    return JobStats(cut, travel, sum(times))


def fmt_time(sec: float) -> str:
    sec = int(round(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
