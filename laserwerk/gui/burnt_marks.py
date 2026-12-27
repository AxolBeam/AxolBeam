"""The places of the marks that lie burnt on the bed, kept over a restart of Laserwerk.

<config>/marken_gebrannt.json. Only "marken_mm" (bed mm, mark 1 first) is needed; "bett" and "kamera", when they are there,
must be those of now. The board itself nobody can check after a restart: the page asks the user to make sure."""
from __future__ import annotations

import json
import math
import os


def path() -> str:
    from .ui14 import config_dir
    return os.path.join(config_dir(), "marken_gebrannt.json")


def owner(host):
    device = getattr(host, "device", None)
    return getattr(device, "board_profile_id", "") or getattr(device, "name", "")


def save(marks, frame, camera: str, *, profile="") -> None:
    _write({"profil": profile, "marken_mm": [list(m) for m in marks], "bett": list(frame) if frame else None, "kamera": camera})


def _write(d: dict) -> None:
    try:
        os.makedirs(os.path.dirname(path()), exist_ok=True)
        with open(path() + ".neu", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(path() + ".neu", path())
    except OSError:
        pass                                    # then they last until Laserwerk is closed, as before


def _read() -> dict:
    """What the file holds, {} = nothing of use."""
    try:
        with open(path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def by_word() -> None:
    """The user said that the board lies right although a photo spoke against it (BurntBoard.trust). It is kept: that is
    enough for the overview camera, not for measuring the head camera in on these marks."""
    d = _read()
    if d:
        _write({**d, "nach_wort": True})


def only_by_word() -> bool:
    return bool(_read().get("nach_wort"))


def forget() -> None:
    try:
        os.remove(path())
    except OSError:
        pass


def load(frame, camera: str, count: int | None, bed, *, profile=None, legacy=False) -> list | None:
    """The burnt places (count None: any number), or None: none kept, another bed or camera, or not what this file should hold."""
    try:
        d = _read()
        if profile is not None and d.get("profil") != profile and not (legacy and not d.get("profil")):
            return None
        marks = [(float(x), float(y)) for x, y in d["marken_mm"]]
        if d.get("bett") and d["bett"] != (list(frame) if frame else None) or d.get("kamera") not in (None, camera):
            return None
    except (ValueError, TypeError, KeyError):
        return None
    inside = all(math.isfinite(x + y) and 0 <= x <= bed[0] and 0 <= y <= bed[1] for x, y in marks)
    return marks if count in (None, len(marks)) and inside else None
