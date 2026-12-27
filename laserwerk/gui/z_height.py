""
from __future__ import annotations

import time

from . import burn_place
from .texts import num, t

NONE, VALID, UNSURE, UNKNOWN = "none", "valid", "unsure", "unknown"
MOVED_MM = 0.05
# what MainWindow.invalidate_reference is told (its line for the console), in the words of the page
WHY = (("Homing", "homed"), ("Alarm", "alarm"), ("Verbindung", "line"), ("Auftrag", "job"), ("andere Platten", "thick"),
       ("Kamerafahrt", "moved"), ("Makro", "moved"), ("Konsolen", "moved"), ("Z ", "moved"))


def of(win) -> "ZHeight":
    z = getattr(win, "z_height", None)
    if z is None:
        z = win.z_height = ZHeight(win)
    return z


def require_now(win, d) -> bool:
    """A separate start with no automatic probe, for a file or a repeat of the marks."""
    from PySide6.QtWidgets import QMessageBox
    from . import start_check as SC
    height = of(win)
    if height.state(win.device) in (NONE, VALID):
        return True
    if not height.may_confirm():
        win._warn("Start", height.question(win.device))
        return False
    place, basis = burn_place.ground(win, d), SC.snapshot(win)
    if QMessageBox.question(win, "Start", height.question(win.device) + "\n" + t("start.file.same"),
                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
        return False
    if (win._drv() is not d or not burn_place.holds(place, win, d) or SC.snapshot(win) != basis
            or not height.confirm()):
        win._warn("Start", t("start.changed"))
        return False
    return True


def can_probe(win, device=None) -> bool:
    """A Z motor with the probe needle, said so in the setup assistant, never guessed."""
    dev = device if device is not None else getattr(win, "device", None)
    if dev is None or not hasattr(win, "measure_reference") or getattr(dev, "no_z_axis", False) \
            or not getattr(dev, "enable_z", False) or not getattr(win, "probe_confirmed", False) \
            or getattr(dev, "reverse_z", False) or getattr(getattr(win, "device", None), "reverse_z", False):
        return False
    try:
        return win.laser.material.zmode.currentData() != "fixed"
    except Exception:  # noqa: BLE001
        return False


def task(win, d, device=None, by_hand: bool = False) -> str:
    """What a page asks before it burns. "" = the height counts, or this laser has no motor for it. "z": measure,
    "z_word": the user says that it is right (no needle, or by_hand: chosen to focus without it)."""
    if d is None or getattr(win, "doc", None) is None or not hasattr(win, "_reference_fits"):
        return ""
    if getattr(device or win.device, "focus_setup", {}).get("method") == "pending":
        return "z_word"
    if of(win).state(device) in (NONE, VALID):
        return ""
    return "z" if can_probe(win, device) and not by_hand else "z_word"


CAMERA_MM = 1.0         # so much higher or lower, a head camera a few centimetres over the material is off at its edge


def camera_note(win, cam) -> str:
    ""
    win = getattr(win, "win", None) or win
    made = (cam.alignments[-1] if cam is not None and cam.alignments else {}).get("z_over")
    if made is None or getattr(win, "doc", None) is None or not hasattr(win, "_reference_fits"):
        return ""
    now = of(win).over()
    if now is None or abs(now - made) <= CAMERA_MM:
        return ""
    return t("z.camera.higher" if now > made else "z.camera.lower", mm=num(abs(now - made), 1))


class ZHeight:
    def __init__(self, win):
        self.win = win
        self.old: dict | None = None
        self.why = ""                   # what made it unsure, in the user's words
        self._key = ""                  # the same as a key of WHY
        self._gen = self._z = None      # of the last report
        self._base = None               # the measured height in the count of the controller that runs now
        self._away = False              # Z had moved away from it before the count began anew
        self._thick = None
        self._word = None               # (burn_place.ground, z) when the user confirmed

    # ------------------------------------------------------------------ told by the main window
    def measured(self, z, place, thick) -> None:
        self.old = {"z": z, "place": place, "at": time.strftime("%H:%M"), "thick": thick}
        self._base, self._away, self._word, self.why, self._key = z, False, None, "", ""

    def lost(self, why: str) -> None:
        self._word = None
        if why:
            key = next((k for start, k in WHY if why.startswith(start)), None)
            if self._key in ("", "moved"):      # what makes the height unknown stays, a move after it does not count
                self._key = "restart" if why == t("z.why.restart") else key or "any"
            self.why = why if why == t("z.why.restart") else t(f"z.why.{key or 'any'}")

    def seen(self, st) -> None:
        """Every report of the controller. A restart shows here even without an alarm or a broken line ($22=0)."""
        pos = getattr(st, "mpos", None)
        if not pos or len(pos) < 3:
            return
        z, d = float(pos[2]), getattr(self.win.bridge, "drv", None)
        gen = (d, getattr(getattr(d, "reports", None), "gen", None))   # another connection is another count, too
        if gen != self._gen:
            if self._gen is not None:
                self._away = self._away or self._moved()
                self._base = None if self._base is None else z
                if getattr(self.win, "z_reference", None) is not None:
                    self.win.invalidate_reference(t("z.why.restart"))
                if getattr(self.win, "bed_z", None) is not None:
                    self.win.invalidate_bed(t("z.why.restart"))
                self.lost(self.why or t("z.why.restart"))
            self._gen = gen
        self._z = z

    # ------------------------------------------------------------------ asked by the pages
    def _moved(self) -> bool:
        return self._base is not None and self._z is not None and abs(self._z - self._base) > MOVED_MM

    def over(self) -> float | None:
        """How much higher than right over the material the head stands now (mm), None = nobody knows."""
        if self.state() == VALID:
            return 0.0
        o = self.old
        if self._key != "moved" or self._away or self._base is None or self._z is None or (
                o["thick"] is not None and abs(o["thick"] - float(self.win.doc.thickness)) > 1e-6):
            return None
        return self._z - self._base

    def state(self, device=None) -> str:
        win = self.win
        dev = device if device is not None else win.device
        cfg = getattr(dev, "focus_setup", {}) or {}
        if cfg.get("method") == "pending":
            return UNKNOWN
        if cfg.get("axis") == "manual" and getattr(dev, "no_z_axis", False):
            return VALID if (self._word and self._thick == win.doc.thickness
                             and burn_place.holds(self._word[0], win, win.drv_now())) else UNKNOWN
        if getattr(dev, "no_z_axis", False) or not getattr(dev, "enable_z", False):
            return NONE


        if win._reference_fits(win.doc.thickness) and self._base is not None and not self._moved():
            return VALID
        if self._word is not None:
            was, z = self._word
            if (self._thick == win.doc.thickness and burn_place.holds(was, win, win.drv_now())
                    and z is not None and self._z is not None and abs(self._z - z) <= MOVED_MM):
                return VALID
        return UNKNOWN if self.old is None else UNSURE

    def why_not(self, device=None) -> str:
        """Why the user's word is not enough, "" = it is. Without a probe it is all there is."""
        if getattr(device or self.win.device, "focus_setup", {}).get("method") == "pending":
            return t("guide.review_needed")
        if not can_probe(self.win, device):
            return ""
        if self.old is None:
            return t("z.never")
        if self.old["thick"] is not None and abs(self.old["thick"] - float(self.win.doc.thickness)) > 1e-6:
            return t("z.thick")
        if self._base is None or self._z is None or self._away or self._moved():
            return t("z.moved")
        return ""

    def _position_known(self, device=None):
        dev = device or self.win.device
        return (self._z is not None or (getattr(dev, "no_z_axis", False)
                and getattr(dev, "focus_setup", {}).get("axis") == "manual"))

    def may_confirm(self, device=None) -> bool:
        return self.win.drv_now() is not None and self._position_known(device) and not self.why_not(device)

    def confirm(self, by_hand: bool = False) -> bool:
        """by_hand: focused anew by hand just now, although there is a needle. Then nothing old is taken over."""
        if getattr(self.win.device, "focus_setup", {}).get("method") == "pending":
            return False
        if not (self.win.drv_now() is not None and self._position_known() if by_hand else self.may_confirm()):
            return False
        self._thick = self.win.doc.thickness
        self._word = (burn_place.ground(self.win, self.win.drv_now()), self._z)
        return True

    def question(self, device=None, by_hand: bool = False, spots: bool = False) -> str:
        """spots: there are places set already, they go with a new measuring (it homes X and Y)."""
        o = self.old
        cfg = getattr(device or self.win.device, "focus_setup", {}) or {}
        method = cfg.get("method")
        if method == "pending":
            return t("guide.review_needed")
        if o is None and method in ("optical", "internal", "spacer", "fixed"):
            hand = "focus.at_fallback" if cfg.get("probe_available") else "focus.at_" + method
            return t("focus.at_material", how=t(hand))
        if by_hand:
            return t("z.ask.hand")
        if o is None and method == "probe" and can_probe(self.win, device):
            return t("focus.at_probe") + " " + t("z.ask.first")
        if o is None:
            return t("z.ask.first" if can_probe(self.win, device) else "z.ask.hand")
        text = t("z.ask", why=self.why or t("z.why.any"))
        if o["z"] is not None:
            text += " " + (t("z.old", z=num(o["z"], 2), at=o["at"]) if o["place"] is None else
                           t("z.old.place", z=num(o["z"], 2), at=o["at"], x=num(o["place"][0], 0), y=num(o["place"][1], 0)))
        if not can_probe(self.win, device):
            return text + " " + t("z.do.hand")
        no = self.why_not(device)
        return text + " " + (t("z.do.measure", why=no) if no else t("z.do.either")) + (" " + t("z.spots") if spots else "")
