""
from __future__ import annotations

import math
import re
from types import MappingProxyType

from .protocol import clean_gcode_line

# $30 (S value of full power) is the scale of every power Laserwerk sends: changed behind the device profile,
# the same job burns with another power. It is not written at all; the profile (S max) follows the controller.
PROTECTED = (30,)
# "$...=" that stores and starts nothing: a jog (the drivers check it), showing a file of the SD card
_HARMLESS = re.compile(r"^\$(J=|SD/SHOW=)")
_ERASES = re.compile(r"^\$(RST|NVX|.*ERASE)")
_STARTS = re.compile(r"^\$(F|SD/RUN)=.")
_NUMBER = re.compile(r"^-?\d+(\.\d*)?$|^-?\.\d+$")
_G_WORD = re.compile(r"G([-+]?[\d.]+)")
_STORED_G = (10.0, 28.1, 30.1)                  # work zero, the two stored places


class GrblError(Exception):
    pass


def _readings(line: str) -> set[str]:
    """The line as a controller may read it: without blanks and in capitals. A comment ends at its first ")" (GRBL)
    or at the matching one (clean_gcode_line, which prepares the lines of a job): both readings count."""
    raw = str(line).lstrip("\ufeff")
    ways = (re.sub(r"\([^)]*\)?", "", raw).split(";")[0], clean_gcode_line(raw))
    return {re.sub(r"\s", "", w).upper().lstrip("/") for w in ways}


def _writes(u: str) -> bool:
    if u.startswith("[ESP"):                    # settings of the ESP32 boards ([ESP401]...)
        return True
    if u.startswith("$"):
        return bool(_ERASES.match(u.replace("/", ""))) or ("=" in u and not _HARMLESS.match(u))
    for w in _G_WORD.findall(u):
        try:
            v = float(w)
        except ValueError:
            continue
        if any(abs(v - g) < 0.006 for g in _STORED_G):
            return True
    return False


def is_firmware_write(line: str) -> bool:
    """Does the controller store or start something when it gets this line? Unknown "$...=" counts as yes."""
    return any(_writes(u) for u in _readings(line))


def is_protected(line: str) -> bool:
    return any((m := re.match(r"^\$(\d+)=", u)) and int(m.group(1)) in PROTECTED for u in _readings(line))


def is_file_start(line: str) -> bool:
    return any(_STARTS.match(u) for u in _readings(line))


def refuse_firmware(lines) -> None:
    """Raises for the first of the lines that would change the controller: before anything of them goes out."""
    for ln in ([lines] if isinstance(lines, str) else lines):
        if not is_firmware_write(ln):
            continue
        what = f"Nicht gesendet: „{str(ln).strip()[:40]}“ "
        if is_file_start(ln):
            raise GrblError(what + "startet eine Datei auf der Steuerung. Das geht nur im Fenster „Dateien der "
                            "Speicherkarte“, mit Rückfrage.")
        raise GrblError(what + "ändert die Einstellungen der Steuerung. Das geht nur im Fenster "
                        "„Maschineneinstellungen“, mit Sicherung und Rückfrage.")


def outgoing(line: str) -> str:
    """The text that a driver sends for this line."""
    line = str(line)
    return line.strip() if line.strip().startswith("$") else clean_gcode_line(line)


def refuse_outgoing(lines) -> None:
    """refuse_firmware for what really goes out, by USB and at the Pi alike. For whoever sends several lines: asked
    before the first, because a line locked half way would keep back an M5 after it."""
    refuse_firmware([outgoing(x) for x in lines])


def same_value(a, b) -> bool:
    """6000 and 6000.000 are the same setting; anything that is no number is compared as text."""
    if a is None or b is None:
        return False
    a, b = str(a).strip(), str(b).strip()
    if _NUMBER.match(a) and _NUMBER.match(b):
        return abs(float(a) - float(b)) < 5e-4          # GRBL reports three decimals
    return a == b


def same_settings(a: dict, b: dict) -> bool:
    return set(a) == set(b) and all(same_value(a[k], b[k]) for k in a)


def _plain(v: float) -> str:
    v = float(v)
    if not math.isfinite(v):
        raise GrblError("Kein gültiger Versatz. Nichts geschrieben.")
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


class FirmwarePlan:
    """What would be written, bound to one connection and to the values read right before the question. Nothing of it
    can be changed afterwards: what was shown is what goes out."""

    __slots__ = ("driver", "link", "kind", "before", "changes", "lines", "_marks")

    def __init__(self, driver, link, kind: str, before: dict, changes, lines):
        for k, v in (("driver", driver), ("link", link), ("kind", kind), ("before", MappingProxyType(dict(before))),
                     ("changes", tuple(tuple(c) for c in changes)), ("lines", tuple(lines)), ("_marks", set())):
            object.__setattr__(self, k, v)

    def __setattr__(self, name, value):
        raise AttributeError("Ein Schreibplan lässt sich nicht ändern.")

    @classmethod
    def settings(cls, driver, link, before: dict, wanted: dict) -> "FirmwarePlan":
        if not before:
            raise GrblError("Die Steuerung hat keine Einstellungen gemeldet. Nichts geschrieben.")
        before = {int(k): str(v) for k, v in before.items()}
        changes = []
        for k, v in sorted((int(k), str(v).strip()) for k, v in wanted.items()):
            old = before.get(k)
            if old is None:
                raise GrblError(f"Die Steuerung kennt ${k} nicht. Nichts geschrieben.")
            if same_value(old, v):
                continue
            if k in PROTECTED:
                raise GrblError(f"${k} (volle Laserleistung) ist geschützt, sonst stimmt keine Leistung mehr. "
                                "Nichts geschrieben.")
            if not v or not v.isprintable() or (_NUMBER.match(old) and not _NUMBER.match(v)):
                raise GrblError(f"${k}={v[:20]} ist kein gültiger Wert. Nichts geschrieben.")
            changes.append((k, old, v))
        return cls(driver, link, "settings", before, changes, [f"${k}={v}" for k, _o, v in changes])

    @classmethod
    def offset(cls, driver, link, before: dict, x: float, y: float) -> "FirmwarePlan":
        new = {"X": _plain(x), "Y": _plain(y)}
        changes = [(a, before[a], new[a]) for a in "XY" if not same_value(before[a], new[a])]
        return cls(driver, link, "offset", before, changes, [offset_line(new)] if changes else [])

    @property
    def approved(self) -> bool:
        return "approved" in self._marks

    @property
    def used(self) -> bool:
        return "used" in self._marks

    def approve(self) -> None:
        """Call this only for the yes of the user to the list of changes shown."""
        self._marks.add("approved")

    def undo_line(self) -> str:
        return offset_line(self.before) if self.kind == "offset" else ""

    def wanted(self) -> dict:
        """What must stand in the controller afterwards. The line of the work zero writes both axes: both count,
        also the one that did not change."""
        new = {k: n for k, _o, n in self.changes}
        return {**self.before, **new} if self.kind == "offset" else new


def offset_line(at) -> str:
    """Always with its unit: after a G20 (a macro, the start code) the same numbers would be inches."""
    return f"G21 G10 L2 P1 X{_plain(at['X'])} Y{_plain(at['Y'])}"


class FirmwareGate:
    """The part both drivers share (USB and Pi). They say how one plan goes out: _send_plan(plan)."""

    def _firmware_link(self):
        """Another value after a STOP, a restart of the controller or a new connection: the yes was for before."""
        return (self.stop_count, getattr(self, "reconnects", 0), getattr(self, "instance", ""))

    def plan_firmware(self, wanted: dict) -> FirmwarePlan:
        link = self._firmware_link()
        return FirmwarePlan.settings(self, link, self.settings(), wanted)

    def plan_offset(self, x: float, y: float) -> FirmwarePlan:
        link = self._firmware_link()
        return FirmwarePlan.offset(self, link, self._read_offset(), x, y)

    def _read_offset(self) -> dict[str, str]:
        """The work zero G54 the controller has stored ($#), in mm. With $13=1 the controller reports inches, its
        position as well: nothing Laserwerk computes would be right then, so nothing is written."""
        inches = self.settings().get(13)
        if not same_value(inches, 0):
            raise GrblError("Die Steuerung meldet in Zoll ($13=1). Stelle $13 im Fenster „Maschineneinstellungen“ auf 0. "
                            "Nichts geschrieben." if same_value(inches, 1) else
                            "Die Steuerung sagt nicht, ob sie in Millimetern meldet ($13). Nichts geschrieben.")
        for r in self.command("$#"):
            m = re.match(r"\[G54:([-\d.]+),([-\d.]+)", str(getattr(r, "raw", None) or r).strip())
            if m:
                return {"X": m.group(1), "Y": m.group(2)}
        raise GrblError("Die Steuerung hat ihren Nullpunkt (G54) nicht gemeldet. Nichts geschrieben.")

    def _read_for(self, plan: FirmwarePlan) -> dict:
        return self.settings() if plan.kind == "settings" else self._read_offset()

    def write_firmware(self, plan: FirmwarePlan) -> list:
        """Writes an approved plan, once. Every line must be answered with ok, the first refusal ends it. In every
        case what the controller then holds is read back. Returns what was written; raises otherwise, and says
        what is in the controller now."""
        if type(plan) is not FirmwarePlan or plan.driver is not self or not plan.approved:
            raise GrblError("Einstellungen werden nur nach ausdrücklicher Zustimmung geschrieben.")
        if plan.used:
            raise GrblError("Diese Zustimmung ist schon verbraucht. Bitte neu auslesen.")
        plan._marks.add("used")
        if any(is_protected(ln) for ln in plan.lines):
            raise GrblError("$30 (volle Laserleistung) ist geschützt. Nichts geschrieben.")
        if self.busy:
            raise GrblError("Ein Auftrag läuft gerade.")
        if plan.link != self._firmware_link() or not self.connected:
            raise GrblError("Seit der Rückfrage wurde gestoppt oder neu verbunden. Nichts geschrieben, "
                            "bitte neu auslesen.")
        if not plan.changes:
            return []
        with self.order(plan.link[0]):          # a STOP while it writes holds back the rest
            state = self.query_status().state
            if state != "Idle":
                raise GrblError(f"Einstellungen nur im Ruhezustand schreiben (jetzt {state}).")
            if not same_settings(self._read_for(plan), plan.before):
                raise GrblError("Die Werte in der Steuerung sind inzwischen andere. Nichts geschrieben, "
                                "bitte neu auslesen.")
            failed = ""
            try:
                self._send_plan(plan)
            except Exception as e:  # noqa: BLE001 - a lost port as well: some of it may be stored already
                failed = str(e) or type(e).__name__
        wanted = plan.wanted()
        names = {k: f"${k}" if plan.kind == "settings" else f"G54 {k}" for k in wanted}
        try:
            with self.past_stop():              # reading moves nothing: also after a STOP
                after = self._read_for(plan)
        except Exception:  # noqa: BLE001
            raise GrblError((failed + " " if failed else "") + "Was jetzt in der Steuerung steht, ist unbekannt: Sie ließ "
                            "sich nicht zurücklesen. Bitte neu verbinden und neu auslesen.") from None
        right = [k for k, new in wanted.items() if same_value(after.get(k), new)]
        good = [k for k, _old, _new in plan.changes if k in right]
        if failed or len(right) != len(wanted):
            raise GrblError((failed or "Die Steuerung hat nicht alles übernommen.") + " Zurückgelesen, wie gewollt: "
                            + (", ".join(names[k] for k in right) or "nichts") + ". Anders als gewollt: "
                            + (", ".join(f"{names[k]} = {after.get(k, '?')}" for k in names if k not in right) or "nichts")
                            + ".")
        return good
