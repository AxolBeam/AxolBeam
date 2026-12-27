""
from __future__ import annotations

import json
import math
import os

from .tool_window import cfg_path, load_json

FILE = "last_values.json"


def _all() -> dict:
    d = load_json(FILE, {})
    return d if isinstance(d, dict) else {}


def last(laser: str, kind: str, limits=((60.0, 60000.0), (0.0, 100.0))) -> tuple[float, float] | None:
    """(speed mm/min, power %) or None. limits: what the fields can show; anything outside is not taken over."""
    of = _all().get(laser) if laser else None
    v = of.get(kind) if isinstance(of, dict) else None
    if not isinstance(v, list) or len(v) != 2 or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v):
        return None
    if any(not lo <= x <= hi or not math.isfinite(x) for x, (lo, hi) in zip(v, limits)):
        return None
    return float(v[0]), float(v[1])


def keep(laser: str, kind: str, speed: float, power: float) -> None:
    """A laser without a name keeps nothing: the next one without a name may be another one."""
    if not laser or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (speed, power)):
        return
    if not (0 < speed <= 1e6 and 0 <= power <= 100):
        return
    d = _all()
    of = d.get(laser)
    d[laser] = {**(of if isinstance(of, dict) else {}), kind: [float(speed), float(power)]}
    path = cfg_path(FILE)
    try:
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(path + ".new", path)             # whole or not at all
    except OSError:
        pass                                        # no disk space: the values hold until Laserwerk is closed
