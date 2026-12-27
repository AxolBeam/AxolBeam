""
from __future__ import annotations


def ground(win, d, frame=None) -> tuple:
    """What a place on the bed was set with. frame: how it becomes a place of the machine, when the window has a device
    of its own (setup assistant)."""
    from .head_board_ui import host_frame
    from .head_pad import connection
    if frame is None:
        try:
            frame = host_frame(win)
        except AttributeError:                  # no device yet
            pass
    return (connection(d), getattr(getattr(d, "reports", None), "gen", None),
            getattr(d, "hard_stops", getattr(d, "stop_count", 0)),
            getattr(win, "_stop_n", 0), getattr(win, "place_changes", 0), None if frame is None else tuple(frame))


def holds(was, win, d, frame=None) -> bool:
    if d is None or was is None or getattr(d, "homing_active", False) is True \
            or str(getattr(getattr(d, "status", None), "state", "") or "").startswith(("Alarm", "Home")):
        return False
    return was == ground(win, d, frame)


def over_pi(d) -> bool:
    ""
    return getattr(d, "remote", False) is True or getattr(d, "over_pi", False) is True
