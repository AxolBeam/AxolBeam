"""Persist the relation between the drawing and its registration marks, never an old job."""
from __future__ import annotations

import hashlib
import json
import math


class RegistrationError(ValueError):
    """The message is a catalogue key."""


def _frame(device):
    return [device.width, device.height, device.origin, device.swap_xy]


def _checksum(data):
    # Also reads the earlier local version which included a cutting history.
    metadata = {k: v for k, v in data.items() if k not in ("registration", "cut")}
    return hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()


def _record(marks, frame, offset):
    data = dict(version=2, marks=[list(p) for p in marks], frame=frame, offset=list(offset))
    data["registration"] = _checksum(data)
    return data


def placement(marks, device, offset):
    return _record(marks, _frame(device), offset)


def load_placement(data, marks):
    """Discard obsolete geometry and object lists, including on inactive pages."""
    if (not isinstance(data, dict) or data.get("version") not in (0, 1, 2)
            or data.get("registration") != _checksum(data) or data.get("marks") != [list(m) for m in marks]):
        return {"version": -1}
    if data["version"] == 0:
        return {}  # old absolute drawing without a recorded offset
    offset = data.get("offset")
    if not isinstance(offset, list) or len(offset) != 2 or not all(
            type(x) in (float, int) and math.isfinite(x) for x in offset):
        return {"version": -1}
    return _record(marks, data.get("frame"), offset)


def drawing_offset(doc, opts):
    """The set of active layers can change without moving the drawing on the material."""
    marks, data, device = doc.regmarks, doc.workpiece, opts.device
    if (len(marks) != 3 or len(set(map(tuple, marks))) != 3
            or not all(0 <= x <= device.width and 0 <= y <= device.height for x, y in marks)):
        raise RegistrationError("alignment.invalid")
    if not data:
        if opts.start_from != "absolute":
            raise RegistrationError("alignment.absolute")
        return (0., 0.)
    if data.get("version") != 2 or load_placement(data, marks) != data:
        raise RegistrationError("alignment.invalid")
    if data["frame"] != _frame(device):
        raise RegistrationError("alignment.frame")
    return tuple(data["offset"])
