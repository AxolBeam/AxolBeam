""
from __future__ import annotations

import math
import os
import re
import time
from dataclasses import dataclass, field

from ..grbl.driver import SWITCH_FEED_MAX, SWITCH_MAX, SWITCH_START_MAX, GrblError, MoveRefused, standing_report

SLOW_FEED = 1000.0
SLOW_FEED_MAX = 1500.0
MARGIN = 2.0
SPEED_RESERVE = 0.0
SHIFT_TOLERANCE = 0.2
MIN_INNER = 10.0
MIN_RUN = 5.0
FRAME_TOLERANCE = 0.5
HOME_QUESTION = "In welche Ecke ist der Kopf bei der Homefahrt gefahren?"



PROBE_FROM = 5.0
PROBE_DEPTH = 4.0
PROBE_MAX = SWITCH_MAX
PROBE_START_MAX = SWITCH_START_MAX
PROBE_FEED = 100.0
PROBE_FEED_MAX = SWITCH_FEED_MAX
PROBE_FEED_PIN = 25.0       # without hard limits ($21=0) the Pn: signal is polled: slower for the same accuracy
PROBE_TOLERANCE = 0.2       # mm
RESET_SETTLE = 1.5          # s after the welcome line of a soft reset (Grbl_ESP32 prints more)
FAR_MARGIN = 1.0            # the area run keeps this from 0 and from $130/$131
AREA_COARSE, AREA_FINE, AREA_RESERVE = 5.0, 1.0, 1.0     # narrowing an axis that lost steps (mm)
SPEED_NAMES = ("langsam", "mittel", "schnell")

CHECKLIST = ("Deckel bzw. Abdeckung offen genug, Bett frei",
             "Nichts liegt im Fahrweg des Kopfes (auch keine Kabel)",
             "Eine Hand ist am Stop-Knopf")

# Start modes with the names under which they stand in the program (Laser panel "Start From",
# review M9), each with a German explanation in brackets
START_MODES = {
    "absolute": ("Absolute Coords (absolute Koordinaten)",
                 "Die Arbeit landet genau dort auf dem Bett, wo sie im Bild liegt. Dafür muss die Maschine "
                 "wissen, wo sie ist (Homefahrt bzw. Kopf beim Einschalten in der Nullpunkt-Ecke). "
                 "Einstellung: Laser-Feld → Start From → Absolute Coords."),
    "current": ("Current Position (aktuelle Position)",
                "Die Arbeit beginnt dort, wo der Kopf gerade steht. Welcher Punkt der Arbeit am Kopf liegt, "
                "bestimmt „Job Origin“ im Laser-Feld (Standard: links unten, also die linke vordere Ecke der "
                "Arbeit). Einstellung: Start From → Current Position."),
    "user": ("User Origin (Benutzer-Nullpunkt)",
             "Die Arbeit beginnt an einem Punkt, den du vorher festgelegt hast: Kopf hinfahren, im "
             "Move-Feld „Set Origin“ drücken. Auch hier bestimmt „Job Origin“ den Ankerpunkt der Arbeit. Gut "
             "für Serien an derselben Stelle. Einstellung: Start From → User Origin."),
}

NEED_HOMING = ("Bitte zuerst die Homefahrt: Knopf „Homefahrt“ auf dieser Seite. Seit dem Verbinden bzw. seit "
               "dem letzten Reset oder Alarm weiß die Maschine nicht sicher, wo der Kopf steht – auch nicht nach "
               "„Entsperren“ ($X).")
NEED_MANUAL_ZERO = ("Dein Gerät hat keine Homefahrt. Bitte zuerst die Maschine ausschalten, den Kopf von Hand in die "
                    "Nullpunkt-Ecke schieben, wieder einschalten und das bestätigen (Seite „Nullpunkt“, Schritt 1).")
MANUAL_ZERO_QUESTION = ("Dein Gerät hat keine Homefahrt: Es nimmt beim Einschalten an, dass der Kopf auf dem Nullpunkt "
                        "steht.\n\nBitte jetzt: Maschine ausschalten, den Kopf von Hand in die Nullpunkt-Ecke "
                        "schieben (weißt du sie nicht: meist vorne links), Maschine wieder einschalten.\n\n"
                        "Steht der Kopf jetzt in der Nullpunkt-Ecke?")

CORNER_NAMES = {"bl": "vorne links", "br": "vorne rechts", "tl": "hinten links", "tr": "hinten rechts"}
DIRECTIONS = ("right", "left", "back", "front")
DIRECTION_NAMES = {"right": "nach rechts", "left": "nach links", "back": "nach hinten", "front": "nach vorne"}

SETTING_NAMES = {
    20: "Software-Grenzen", 21: "Endschalter", 22: "Homing", 23: "Homing-Richtung",
    30: "S max (volle Leistung)", 31: "S min", 32: "Laser-Modus",
    100: "Schritte/mm X", 101: "Schritte/mm Y", 102: "Schritte/mm Z",
    110: "Höchstgeschwindigkeit X", 111: "Höchstgeschwindigkeit Y", 112: "Höchstgeschwindigkeit Z",
    120: "Beschleunigung X", 121: "Beschleunigung Y", 122: "Beschleunigung Z",
    130: "Verfahrweg X", 131: "Verfahrweg Y", 132: "Verfahrweg Z",
}


def slow_feed(requested: float | None = None) -> float:
    """The exploring feed (S3): default 1000 mm/min, never above 1500."""
    v = SLOW_FEED if requested is None else float(requested)
    return max(10.0, min(SLOW_FEED_MAX, v))


def needs_checklist(simulator: bool) -> bool:
    """S6: the checklist comes before the first move on a real machine, not in the simulator."""
    return not simulator


def _num(settings: dict, key: int) -> float | None:
    """A $$ value as a finite float; None when missing, unreadable, nan or inf."""
    v = settings.get(key, settings.get(str(key)))
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _raw(settings: dict, key: int):
    return settings.get(key, settings.get(str(key)))


def _mask(settings: dict, key: int) -> int:
    v = _num(settings, key)
    return int(v) if v is not None and v >= 0 else 0


def _check_area(width, height, margin) -> tuple[float, float, float]:
    """Bed size and margin for a test: finite, margin >= 0, and room for a test inside the margins."""
    try:
        w, h, m = float(width), float(height), float(margin)
    except (TypeError, ValueError):
        raise ValueError("Arbeitsfläche bzw. Rand ist keine Zahl") from None
    if not all(math.isfinite(v) for v in (w, h, m)):
        raise ValueError("Arbeitsfläche bzw. Rand ist ungültig (nan/inf)")
    if m < 0:
        raise ValueError(f"Rand {m:g} mm ist negativ")
    need = 2 * m + MIN_INNER
    if w < need or h < need:
        raise ValueError(f"Arbeitsfläche {w:g} × {h:g} mm ist zu klein für den Test: mit {m:g} mm Rand "
                         f"braucht es mindestens {need:g} × {need:g} mm. Bitte $130/$131 bzw. die "
                         "Arbeitsfläche prüfen.")
    return w, h, m


# ===================================================================== 1. proposal from $$
@dataclass
class Item:
    key: str            # profile field or topic ("width", "s_max", "homing" ...)
    label: str
    value: float | bool | None
    text: str           # plain-language hint
    warning: str = ""


@dataclass
class Proposal:
    width: float | None = None
    height: float | None = None
    s_max: float | None = None
    laser_mode: bool | None = None
    max_speed_x: float | None = None
    max_speed_y: float | None = None
    accel_x: float | None = None
    accel_y: float | None = None
    homing: bool | None = None
    homing_mask: int | None = None
    soft_limits: bool | None = None
    has_z: bool | None = None       # motorised Z axis: only the user knows (review M8); None = not asked
    z_reported: bool = False        # $132 > 0 (stock GRBL reports 200 even without a Z motor)
    z_travel: float | None = None
    items: list[Item] = field(default_factory=list)

    @property
    def warnings(self) -> list[str]:
        return [i.warning for i in self.items if i.warning]


def propose(settings: dict) -> Proposal:
    """Turn the $$ values ({number: value}, as parse_settings or GrblDriver.settings give them)
    into a proposal for the device profile, each value with a short hint."""
    g = lambda k: _num(settings, k)    # noqa: E731
    p = Proposal()
    pos = lambda k: (lambda v: v if v is not None and v > 0 else None)(g(k))    # noqa: E731
    p.width, p.height = pos(130), pos(131)
    if p.width and p.height:
        p.items.append(Item("area", "Arbeitsfläche", None,
                            f"Die Steuerung meldet {p.width:g} × {p.height:g} mm Verfahrweg ($130/$131). "
                            "Der Flächentest prüft, ob der Kopf das wirklich schafft."))
    else:
        p.items.append(Item("area", "Arbeitsfläche", None, "Kein Verfahrweg gemeldet.",
                            "$130/$131 fehlen oder sind ungültig (0, negativ oder keine Zahl): die Arbeitsfläche "
                            "bitte von Hand eintragen."))
    s30 = g(30)
    if _raw(settings, 30) is not None:
        p.s_max = s30 if s30 is not None and s30 > 0 else None
        warn = "" if p.s_max else (f"Die volle Laserleistung ist in der Steuerung nicht eingestellt ($30={_raw(settings, 30)}). Der Laser würde nie "
                                   "Leistung bekommen. Der Wert wird nicht übernommen.")
        p.items.append(Item("s_max", "S max", p.s_max,
                            f"Volle Laserleistung entspricht S{p.s_max:g} ($30). AxolBeam rechnet Prozent damit um."
                            if p.s_max else "S max ($30) ist ungültig.", warn))
    lm = g(32)
    if lm is not None:
        p.laser_mode = lm >= 1
        p.items.append(Item("laser_mode", "Laser-Modus", p.laser_mode,
                            "Laser-Modus an ($32=1): der Laser brennt nur, während sich der Kopf bewegt."
                            if p.laser_mode else "Laser-Modus ist aus ($32=0).",
                            "" if p.laser_mode else
                            "Laser-Modus aus ($32=0): Der Laser kann im Stillstand weiterbrennen und an Ecken "
                            "Löcher brennen. Schalte den Laser-Modus in der Steuerung ein. AxolBeam startet so keinen Auftrag."))
    p.max_speed_x, p.max_speed_y = pos(110), pos(111)
    if p.max_speed_x and p.max_speed_y:
        p.items.append(Item("speed", "Höchstgeschwindigkeit", min(p.max_speed_x, p.max_speed_y),
                            f"X bis {p.max_speed_x:g}, Y bis {p.max_speed_y:g} mm/min ($110/$111). "
                            "Ob das ohne Schrittverlust geht, zeigt der Geschwindigkeitstest."))
    p.accel_x, p.accel_y = pos(120), pos(121)
    if p.accel_x and p.accel_y:
        low = min(p.accel_x, p.accel_y)
        p.items.append(Item("accel", "Beschleunigung", low,
                            f"X {p.accel_x:g}, Y {p.accel_y:g} mm/s² ($120/$121): so schnell kommt der Kopf "
                            "auf Tempo. Zu hoch kann Schritte kosten, zu niedrig macht Gravuren langsam.",
                            "Sehr niedrige Beschleunigung (unter 100 mm/s²): Gravieren wird langsam."
                            if low < 100 else ""))
    hm = g(22)
    if hm is not None:
        p.homing = hm >= 1
        p.homing_mask = _mask(settings, 23)
        p.items.append(Item("homing", "Homing", p.homing,
                            "Die Homefahrt ist eingeschaltet ($22=1): der Kopf kann seine Endschalter suchen und weiß dann genau, "
                            "wo er steht." if p.homing else "Die Homefahrt ist ausgeschaltet ($22=0).",
                            "" if p.homing else "Ohne Homefahrt kennt die Maschine ihre Position nach dem Einschalten "
                            "nicht. Vor dem Test den Kopf von Hand an den Nullpunkt schieben."))
    sl = g(20)
    if sl is not None:
        p.soft_limits = sl >= 1
    for k in (110, 111, 120, 121):
        if _raw(settings, k) is not None and pos(k) is None:
            p.items.append(Item(f"invalid_{k}", SETTING_NAMES[k], None, f"${k}={_raw(settings, k)} ist ungültig.",
                                f"{SETTING_NAMES[k]} ist in der Steuerung ungültig (${k}={_raw(settings, k)}) und wird "
                                "nicht übernommen. Bitte den Wert in der Steuerung prüfen."))
    zt = g(132)
    p.z_travel = zt if zt and zt > 0 else None
    p.z_reported = bool(p.z_travel)
    p.items.append(Item("z", "Z-Achse", None,
                        f"Die Steuerung meldet {p.z_travel:g} mm Z-Verfahrweg ($132). Das heißt noch nicht, dass "
                        "es einen Z-Motor gibt: Standard-GRBL meldet das auch ohne. Die Seite „Z-Achse“ fragt nach."
                        if p.z_reported else "Keine Z-Achse gemeldet ($132 fehlt oder ist 0)."))
    return p


def apply_proposal(profile, proposal: Proposal) -> list[str]:
    """Take the proposal into a DeviceProfile (only the profile, never the firmware)."""
    done = []
    pairs = (("width", proposal.width), ("height", proposal.height), ("s_max", proposal.s_max),
             ("max_speed_x", proposal.max_speed_x), ("max_speed_y", proposal.max_speed_y),
             ("cut_accel_x", proposal.accel_x), ("cut_accel_y", proposal.accel_y),
             ("engrave_accel_x", proposal.accel_x), ("engrave_accel_y", proposal.accel_y))
    for name, v in pairs:
        if v is not None and math.isfinite(float(v)) and float(v) > 0:
            setattr(profile, name, float(v))
            done.append(name)
    rapid = min(profile.max_speed_x, profile.max_speed_y)
    if math.isfinite(rapid) and rapid > 0:
        profile.rapid_speed = rapid
    if proposal.has_z is not None:          # only after the user answered (review M8)
        profile.enable_z = bool(proposal.has_z)
        done.append("enable_z")
    return done


# ===================================================================== zero point (page N)
def explain_zero(settings: dict) -> list[str]:
    """Plain-language lines for the page "Wo ist der Nullpunkt?" from $22/$23."""
    out = ["Maschinen-Nullpunkt: Hier ist für die Steuerung X 0 / Y 0. Meist ist das die Ecke, "
           "in die der Kopf bei der Homefahrt fährt.",
           "Nullpunkt im AxolBeam-Bild: Die Bildecke, die zu X 0 / Y 0 der Maschine passt "
           "(Geräteeinstellung „Origin“). Stimmt sie nicht, erscheint die Arbeit gespiegelt."]
    hm = _num(settings, 22)
    if hm is not None and hm >= 1:
        m = _mask(settings, 23)
        xs = "Minus" if m & 1 else "Plus"
        ys = "Minus" if m & 2 else "Plus"
        out.append(f"Die Homefahrt ist eingeschaltet. Laut $23={m} sucht X den Endschalter in {xs}-Richtung, "
                   f"Y in {ys}-Richtung. Welche Ecke das am Gerät ist, zeigt der Test.")
    elif hm is not None:
        out.append("Die Homefahrt ist ausgeschaltet: Die Maschine nimmt beim Einschalten an, dass der Kopf auf dem Nullpunkt steht.")
    out += [f"{name}: {text}" for name, text in START_MODES.values()]
    return out


@dataclass
class OriginResult:
    origin: str | None              # bl/br/tl/tr, None when the answers do not fit together
    ok: bool
    warnings: list[str] = field(default_factory=list)
    swapped: bool = False           # X and Y exchanged
    reversed_axes: str = ""         # "x", "y" or "xy": direction does not fit the corner


def origin_test_steps(width: float, height: float, margin: float = MARGIN, feed: float | None = None,
                      distance: float = 50.0, homing: bool = False) -> list["Step"]:
    """Three moves: near X0 Y0, then +X, then +Y. After each the user says what he saw.
    homing=True puts the zero run (Homing) in front, with the question in which corner the
    head went (answer = home_corner for evaluate_origin / check_home_corner). Raises
    ValueError for an area too small for the test (see _check_area)."""
    w, h, m = _check_area(width, height, margin)
    try:
        dist = float(distance)
    except (TypeError, ValueError):
        raise ValueError("Testweg ist keine Zahl") from None
    if not math.isfinite(dist) or dist < MIN_RUN:
        raise ValueError(f"Testweg {distance} mm: mindestens {MIN_RUN:g} mm")
    f = slow_feed(feed)
    x0 = y0 = m + MIN_RUN
    d = min(dist, max(MIN_RUN, min(w, h) / 3), w - m - x0, h - m - y0)
    steps = []
    if homing:
        steps.append(Step("home", "Homefahrt", [], HOME_QUESTION, answers=tuple(CORNER_NAMES)))
    return steps + [
        Step("move", "Kopf an den Nullpunkt", [Move(x0, y0, f)],
             "In welcher Ecke des Betts steht der Kopf jetzt?", answers=tuple(CORNER_NAMES)),
        Step("move", f"{d:g} mm in +X", [Move(x0 + d, y0, f)],
             "In welche Richtung ist der Kopf eben gefahren?", answers=DIRECTIONS),
        Step("move", f"{d:g} mm in +Y", [Move(x0 + d, y0 + d, f)],
             "In welche Richtung ist der Kopf eben gefahren?", answers=DIRECTIONS),
    ]


_FLIP = {"l": "r", "r": "l", "b": "t", "t": "b"}


def expected_home_corner(mask: int, origin: str | None = None, invert: int = 0) -> str:
    """Corner the zero run should go to, after GRBL 1.1: homing searches the switch in +
    direction, a set bit of $23 (mask) = in - direction. origin is the corner of X0 Y0 (the
    low machine coordinates, from the corner test). Without it the direction of + is
    assumed: +X to the right, +Y to the back, each turned round by the bit in $3 (invert)."""
    if origin not in CORNER_NAMES:
        origin = ("t" if invert & 2 else "b") + ("r" if invert & 1 else "l")
    y = origin[0] if mask & 2 else _FLIP[origin[0]]
    x = origin[1] if mask & 1 else _FLIP[origin[1]]
    return y + x


def check_home_corner(settings: dict, home_corner: str | None, origin: str | None = None) -> list[str]:
    """Compare the corner the user saw at the zero run with $23 (and $3 as a hint). Gives
    warnings (empty = fits). Without homing ($22=0) or without an answer: nothing to check."""
    if home_corner not in CORNER_NAMES:
        return []
    hm = _num(settings, 22)
    if hm is None or hm < 1:
        return []
    mask, inv = _mask(settings, 23), _mask(settings, 3)
    exp = expected_home_corner(mask, origin, inv)
    if exp == home_corner:
        return []
    xs = "Minus" if mask & 1 else "Plus"
    ys = "Minus" if mask & 2 else "Plus"
    text = (f"$23={mask} passt nicht zur beobachteten Homefahrt: Laut $23 sucht X den Endschalter in "
            f"{xs}-Richtung und Y in {ys}-Richtung (GRBL 1.1: Bit gesetzt = Minus, sonst Plus). Dann müsste der "
            f"Kopf nach {CORNER_NAMES[exp]} fahren, er fuhr aber nach {CORNER_NAMES[home_corner]}.")
    if origin in CORNER_NAMES:
        text += f" (Der Nullpunkt X 0 / Y 0 liegt laut Ecken-Test {CORNER_NAMES[origin]}.)"
    else:
        text += (" Angenommen ist dabei: +X fährt nach rechts, +Y nach hinten"
                 + (f", umgedreht durch $3={inv} (Richtung umkehren)" if inv else "")
                 + ". Der Ecken-Test zeigt, wo der Nullpunkt wirklich liegt.")
    text += " Bitte $23, $3 und die Endschalter prüfen. AxolBeam ändert dafür nichts von selbst."
    return [text]


def evaluate_origin(corner: str, dir_x: str, dir_y: str, home_corner: str | None = None,
                    settings: dict | None = None) -> OriginResult:
    """corner: where the head stood near X0 Y0 (bl = front left as seen in the bed picture);
    dir_x / dir_y: where it went on +X / +Y (right, left, back, front). Contradicting answers
    give ok=False and origin=None with a clear warning, never a silent result. With settings
    ($22/$23/$3) the zero run corner is also checked against $23 (check_home_corner)."""
    if corner not in CORNER_NAMES or dir_x not in DIRECTIONS or dir_y not in DIRECTIONS:
        raise ValueError("Ecke bzw. Richtung unbekannt")
    horiz = ("right", "left")
    res = OriginResult(None, False)
    if dir_x not in horiz and dir_y in horiz:
        res.swapped = True
        res.warnings.append("X und Y scheinen vertauscht: Bei +X fuhr der Kopf nach vorne/hinten, bei +Y zur Seite. "
                            "Das Profil wird nicht geändert. Bitte Verkabelung bzw. Achsentausch prüfen "
                            "(oder „Swap X/Y“ in den Geräteeinstellungen) und den Test wiederholen.")
        return res
    if (dir_x in horiz) == (dir_y in horiz):
        res.warnings.append(f"Beide Fahrten gingen in dieselbe Richtung-Achse ({DIRECTION_NAMES[dir_x]}, "
                            f"{DIRECTION_NAMES[dir_y]}). Das kann nicht stimmen. Bitte den Test wiederholen "
                            "und genau hinsehen.")
        return res
    from_dir = ("b" if dir_y == "back" else "t") + ("l" if dir_x == "right" else "r")
    rev = ""
    if from_dir[1] != corner[1]:
        rev += "x"
        side = "links" if corner[1] == "l" else "rechts"
        res.warnings.append(f"Der Kopf stand {side}, fuhr bei +X aber {DIRECTION_NAMES[dir_x]} – zum Rand hin. "
                            "Ecke und Richtung passen nicht zusammen. Vielleicht ist die X-Richtung umgekehrt "
                            "($3) oder die Ecke wurde falsch gewählt. Bitte prüfen und wiederholen.")
    if from_dir[0] != corner[0]:
        rev += "y"
        side = "vorne" if corner[0] == "b" else "hinten"
        res.warnings.append(f"Der Kopf stand {side}, fuhr bei +Y aber {DIRECTION_NAMES[dir_y]} – zum Rand hin. "
                            "Ecke und Richtung passen nicht zusammen. Vielleicht ist die Y-Richtung umgekehrt "
                            "($3) oder die Ecke wurde falsch gewählt. Bitte prüfen und wiederholen.")
    res.reversed_axes = rev
    if rev:
        return res
    res.origin, res.ok = corner, True
    if home_corner and home_corner in CORNER_NAMES and home_corner != corner:
        res.warnings.append(f"Die Homefahrt fährt nach {CORNER_NAMES[home_corner]}, der Nullpunkt X 0 / Y 0 liegt "
                            f"aber {CORNER_NAMES[corner]}. Das ist bei manchen Steuerungen normal (z. B. Grbl_ESP32/"
                            "FluidNC mit eigener Homing-Position), bei Standard-GRBL ein Hinweis auf Homing- bzw. Motorrichtung. "
                            "Bitte prüfen, ob die angegebene Ecke der Homefahrt stimmt.")
    if home_corner and settings:
        res.warnings += check_home_corner(settings, home_corner, origin=corner)
    return res


def apply_origin(profile, result: OriginResult, force: bool = False) -> bool:
    """Set DeviceProfile.origin. Refused for contradicting answers unless force=True."""
    if result.origin is None or (not result.ok and not force):
        return False
    profile.origin = result.origin
    return True


# ===================================================================== steps
@dataclass
class Move:
    x: float
    y: float
    feed: float


@dataclass
class Step:
    kind: str                   # move, run (fast stage), home, manual, check (no motion)
    label: str
    moves: list[Move] = field(default_factory=list)
    question: str = ""
    answers: tuple = ("ja", "nein")
    stage: int = -1             # index of the area/speed stage it belongs to
    capture: bool = False       # take the "before" head camera picture after this step
    axis: str = ""              # "probe": the axis that is driven slowly against its home switch
    reset: bool = False         # "home": soft reset first (after the expected alarm of a probe)

    def gcode(self) -> list[str]:
        """The lines this step sends: jogs only, laser never on."""
        if self.kind == "home":
            return ["$H"]
        if self.kind == "probe":
            m = self.moves[0] if self.moves else Move(0.0, 0.0, PROBE_FEED)
            v = m.x if self.axis == "x" else m.y
            return [f"$J=G90 G21 {self.axis.upper()}{v:.3f} F{m.feed:g}"]
        return [f"$J=G90 G21 X{m.x:.3f} Y{m.y:.3f} F{m.feed:g}" for m in self.moves]


_JOG = re.compile(r"^\$J=(.*)$")
_W = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")


def check_steps(steps, width: float, height: float, margin: float = MARGIN, slow: float = SLOW_FEED,
                fast: float | None = None, z_range: tuple[float, float] | None = None) -> list[str]:
    """Problems of a step list (empty = fine): M3/M4 or S > 0 (S2), a target outside
    margin ... size - margin (S7), a feed above slow (S3; "run" steps above fast), a missing
    or non-positive F, a jog without G90 G21 or with G20 (inch), G53 or G91, and Z targets
    (only allowed inside z_range when one is given)."""
    out = []
    for n, st in enumerate(steps):
        lines = st.gcode() if isinstance(st, Step) else list(st)
        kind = st.kind if isinstance(st, Step) else "move"
        for line in lines:
            u = line.upper().replace(" ", "")
            if u == "$H":
                continue
            m = _JOG.match(u)
            body = m.group(1) if m else u
            words = {}
            for k, v in _W.findall(body):
                words.setdefault(k, []).append(float(v))
            if any(v in (3, 4) for v in words.get("M", [])):
                out.append(f"Schritt {n + 1}: M3/M4 in {line}")
            if any(v > 0 for v in words.get("S", [])):
                out.append(f"Schritt {n + 1}: S > 0 in {line}")
            if not m:
                out.append(f"Schritt {n + 1}: kein Jog: {line}")
                continue
            g = words.get("G", [])
            if 91 in g or "G91" in u:
                out.append(f"Schritt {n + 1}: relativer Jog: {line}")
            elif 90 not in g:
                out.append(f"Schritt {n + 1}: G90 (absolut) fehlt: {line}")
            if 20 in g:
                out.append(f"Schritt {n + 1}: G20 (Zoll) nicht erlaubt: {line}")
            elif 21 not in g:
                out.append(f"Schritt {n + 1}: G21 (mm) fehlt: {line}")
            if 53 in g:
                out.append(f"Schritt {n + 1}: G53 (Maschinenkoordinaten) nicht erlaubt: {line}")
            for ax, top in (("X", width), ("Y", height)):
                for v in words.get(ax, []):
                    if v < margin - 1e-6 or v > top - margin + 1e-6:
                        out.append(f"Schritt {n + 1}: {ax}{v:g} außerhalb {margin:g} … {top - margin:g}")
            for v in words.get("Z", []):
                if z_range is None or not (z_range[0] - 1e-6 <= v <= z_range[1] + 1e-6):
                    out.append(f"Schritt {n + 1}: Z{v:g} nicht erlaubt" +
                               (f" (außerhalb {z_range[0]:g} … {z_range[1]:g})" if z_range else ""))
            feeds = words.get("F", [])
            if not feeds:
                out.append(f"Schritt {n + 1}: kein F (Geschwindigkeit) in {line}")
            limit = fast if (kind == "run" and fast) else slow
            for f in feeds:
                if f <= 0:
                    out.append(f"Schritt {n + 1}: F{f:g} ist nicht größer als 0")
                elif f > limit + 1e-6:
                    out.append(f"Schritt {n + 1}: F{f:g} über {limit:g} mm/min")
    return out


# ------------------------------------------------------------------ coordinate frame (H1)
def machine_position(status) -> tuple[float, float] | None:
    """X/Y machine position from a status (MPos, or WPos + WCO); None when unknown."""
    if status is None:
        return None
    mp = getattr(status, "mpos", None)
    if mp is None:
        wp, wco = getattr(status, "wpos", None), getattr(status, "wco", None)
        if wp is not None and wco is not None and len(wp) >= 2 and len(wco) >= 2:
            mp = (wp[0] + wco[0], wp[1] + wco[1])
    if mp is None or len(mp) < 2:
        return None
    try:
        x, y = float(mp[0]), float(mp[1])
    except (TypeError, ValueError):
        return None
    return (x, y) if math.isfinite(x) and math.isfinite(y) else None


def coordinate_frame(settings: dict | None, mpos) -> str:
    """Where the work area lies in machine coordinates, from the position the controller
    reports (best right after homing): "positive" (0 ... $130/$131, what Laserwerk needs),
    "negative" (stock GRBL without HOMING_FORCE_SET_ORIGIN: 0 ... -$130) or "unknown"
    (no position, or beyond the read travel)."""
    if mpos is None or len(mpos) < 2:
        return "unknown"
    x, y = float(mpos[0]), float(mpos[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        return "unknown"
    if x < -FRAME_TOLERANCE or y < -FRAME_TOLERANCE:
        return "negative"
    w, h = (_num(settings, 130), _num(settings, 131)) if settings else (None, None)
    if (w and w > 0 and x > w + FRAME_TOLERANCE) or (h and h > 0 and y > h + FRAME_TOLERANCE):
        return "unknown"
    return "positive"


def frame_offset(settings: dict | None, mpos) -> tuple[float, float] | None:
    ""
    if coordinate_frame(settings, mpos) != "negative":
        return None
    w, h = (_num(settings, 130), _num(settings, 131)) if settings else (None, None)
    x, y = float(mpos[0]), float(mpos[1])
    if (x < -FRAME_TOLERANCE and not (w and w > 0)) or (y < -FRAME_TOLERANCE and not (h and h > 0)):
        return None
    return (-float(w) if x < -FRAME_TOLERANCE else 0.0, -float(h) if y < -FRAME_TOLERANCE else 0.0)


def offset_command(offset) -> str:
    """The line that stores the offset in the controller (G54). Undo: offset_command((0, 0))."""
    return f"G10 L2 P1 X{float(offset[0]):g} Y{float(offset[1]):g}"


def frame_problem(mpos, settings: dict | None = None) -> str:
    """Plain-language reason why the wizard must not move in this coordinate frame ("" = fine)."""
    frame = coordinate_frame(settings, mpos)
    if frame == "negative":
        x, y = float(mpos[0]), float(mpos[1])
        return (f"Die Maschine meldet negative Positionen (X {x:.1f}, Y {y:.1f}). Dann liegt die Arbeitsfläche bei "
                "0 bis minus Verfahrweg, und die Tests dieses Assistenten würden über den Rand fahren. AxolBeam "
                "legt Aufträge immer zwischen 0 und der Arbeitsfläche ab, deshalb fährt der Assistent so nicht. "
                "Abhilfe: den Nullpunkt der Steuerung verschieben (Seite „Nullpunkt“, Knopf „Nullpunkt verschieben“).")
    if mpos is None or len(mpos) < 2:
        return "Maschinenposition fehlt. Bitte Verbindung und Homefahrt prüfen."
    if frame == "unknown":
        x, y = float(mpos[0]), float(mpos[1])
        return (f"Die Maschine meldet X {x:.1f}, Y {y:.1f} – das liegt außerhalb des Verfahrwegs ($130/$131). "
                "Mache zuerst eine Homefahrt ($130/$131).")
    return ""


# ------------------------------------------------------------------ running steps (driver)
class StepRefused(RuntimeError):
    """send_step refused a step (outside the bed, laser word, negative frame, alarm ...)."""


@dataclass(frozen=True)
class Bounds:
    """What send_step checks every step against (S3, S7): bed size, margin, the slow feed
    for exploring moves and the fast limit for "run" steps. homing says how the position is
    known (review M4/M5): True = only after a zero run since the last connect/reset/alarm
    (driver.homed), False = the machine has no homing, the user must have confirmed that the
    head stood in the zero corner at power-on (driver.manual_zero), None = not checked."""
    width: float
    height: float
    margin: float = MARGIN
    slow: float = SLOW_FEED_MAX
    fast: float | None = None
    homing: bool | None = None

    def __post_init__(self):
        for name in ("width", "height", "margin", "slow"):
            v = getattr(self, name)
            if not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                raise ValueError(f"Grenze {name}={v!r} ungültig")
        if self.fast is not None and (not math.isfinite(self.fast) or self.fast <= 0):
            raise ValueError(f"Grenze fast={self.fast!r} ungültig")


def _bounds_for(driver, bounds: Bounds | None) -> Bounds:
    if bounds is not None:
        return bounds
    travel = getattr(driver, "travel", None)
    if travel:
        return Bounds(float(travel[0]), float(travel[1]))
    raise StepRefused("Arbeitsfläche unbekannt: ohne Grenzen fährt der Assistent nicht.")


def _stopped(driver) -> bool:
    """A STOP came since the click (arm): the wizard's own button or any other one, the driver counts them all."""
    return driver._order_stopped()


def position_known(driver, homing: bool | None) -> str:
    ""
    if homing is None:
        return ""
    if homing:
        return "" if getattr(driver, "homed", False) else NEED_HOMING
    return "" if getattr(driver, "manual_zero", False) else NEED_MANUAL_ZERO


def confirm_manual_zero(driver) -> None:
    """The user confirmed: machine switched on with the head in the zero corner (no homing)."""
    driver.manual_zero = True


def check_probe(step: Step) -> list[str]:
    """Problems of a "probe" step (empty = fine). The only move of the wizard that may leave the
    work area: one jog on one axis (G90 G21) towards its home switch, to at most PROBE_MAX mm beyond 0,
    at most PROBE_FEED_MAX mm/min, laser words never."""
    out = []
    if step.kind != "probe":
        return [f"Schritt „{step.label}“ ist keine Prüffahrt"]
    if step.axis not in ("x", "y"):
        return ["Prüffahrt ohne Achse (x oder y)"]
    if len(step.moves) != 1:
        return ["Prüffahrt muss genau eine Fahrt sein"]
    m = step.moves[0]
    v = m.x if step.axis == "x" else m.y
    ax = step.axis.upper()
    if not (math.isfinite(v) and -PROBE_MAX - 1e-6 <= v < 0):
        out.append(f"Prüffahrt {ax}{v:g} außerhalb 0 … -{PROBE_MAX:g} mm")
    if not (math.isfinite(m.feed) and 0 < m.feed <= PROBE_FEED_MAX + 1e-9):
        out.append(f"Prüffahrt mit F{m.feed:g} (höchstens {PROBE_FEED_MAX:g} mm/min)")
    for line in step.gcode():
        u = line.upper().replace(" ", "")
        if not u.startswith("$J=G90G21"):
            out.append(f"Prüffahrt kein absoluter Jog in mm: {line}")
        words = _W.findall(u[3:])
        axes = {k for k, _v in words if k in "XYZ"}
        if axes != {ax}:
            out.append(f"Prüffahrt darf nur {ax} fahren: {line}")
        if any(k in "MS" for k, _v in words):
            out.append(f"Prüffahrt mit M/S-Wort: {line}")
    return out


def refuse_reason(driver, step: Step, bounds: Bounds | None = None) -> str:
    """Checks that need no answer from the controller (the window calls it before it starts a
    step, send_step again): step kind, check_steps against the bounds, a known position
    (zero run / head pushed into the corner) and an alarm already reported. "" = may move."""
    if step.kind == "home" or not step.moves:
        return ""
    if step.kind == "probe":
        problems = check_probe(step)
        if problems:
            return "Prüffahrt nicht gefahren (Sicherheitsprüfung): " + "; ".join(problems)
        if getattr(driver, "alarm", None) is not None or \
                getattr(getattr(driver, "status", None), "state", "") == "Alarm":
            return "Steuerung ist im Alarm. Mache zuerst eine Homefahrt."
        try:
            b = _bounds_for(driver, bounds)
        except StepRefused as e:
            return str(e)
        if b.homing is not True:
            return "Prüffahrt am Endschalter nur bei Maschinen mit Homefahrt"
        return position_known(driver, True)
    if step.kind not in ("move", "run"):
        return f"Schritt „{step.label}“ ({step.kind}) fährt nicht"
    try:
        b = _bounds_for(driver, bounds)
    except StepRefused as e:
        return str(e)
    problems = check_steps([step], b.width, b.height, b.margin, slow=b.slow, fast=b.fast)
    if problems:
        return "Schritt nicht gefahren (Sicherheitsprüfung): " + "; ".join(problems)
    if getattr(driver, "alarm", None) is not None or getattr(getattr(driver, "status", None), "state", "") == "Alarm":
        return "Steuerung ist im Alarm. Mache zuerst eine Homefahrt."
    return position_known(driver, b.homing)


def prepare(driver, timeout: float = 2.0) -> None:
    """Before a test: laser off (S2). Refused in Alarm: home or unlock first. Short time
    limits (status 1 s, M5 S0 timeout s): the window calls it in the GUI thread (review N2).
    send_step does the same check and M5 S0 itself before every move step."""
    st = driver.query_status()
    if st.state == "Alarm":
        from ..grbl.driver import GrblError
        raise GrblError("Steuerung ist im Alarm. Mache zuerst eine Homefahrt.")
    driver.command("M5 S0", timeout=timeout)


def arm(driver) -> int:
    """The click: every STOP from now on belongs to this step. A window that starts send_step in a worker keeps the
    returned count and hands it over as stops=, so a STOP right after the click is never lost. Each run has its own:
    a count kept in one place was overwritten by the next click."""
    return driver.stop_count


def send_step(driver, step: Step, confirmed: bool, bounds: Bounds | None = None, stops: int | None = None) -> bool:
    """Queue the step's jogs and return once they are acknowledged (for a worker thread; the
    window polls motion_state). S1: only after the user pressed "Fahren" (confirmed=True).
    Before anything moves the step is checked (refuse_reason: check_steps against bounds,
    default driver.travel with MARGIN; with bounds.homing the position must be known), the
    machine must be Idle and in the positive coordinate frame, and M5 S0 is sent (S2). The step
    is one order of the driver (order()): after a STOP no further line of it goes out. Returns
    False when stopped. A failing jog (no ok, error) cancels the jogs already queued (review N1)
    and raises. A "home" step waits for the end of homing: run it in a worker thread; stop()
    during homing always resets (jog cancel does not stop $H). stops: what arm() returned at the click."""
    if not confirmed:
        raise PermissionError("Fahren nur nach Bestätigung")
    with driver.order(arm(driver) if stops is None else stops):
        if _stopped(driver):                    # STOP before this thread got to run
            return False
        try:
            if step.kind == "home":
                return _home(driver, step)
            if not step.moves:
                return True
            return _drive(driver, step, bounds)
        except MoveRefused as e:                # the driver's own locks: the same words as by hand
            raise StepRefused(str(e)) from None


def _home(driver, step: Step) -> bool:
    driver._setup_homing = True
    try:
        if step.reset:
            driver.restart(RESET_SETTLE)        # after the expected alarm of a probe
            if _stopped(driver):
                return False
        driver.home()                           # the time comes from the machine: its ways and its seek rate
        if step.reset:
            try:
                driver.query_status(2.0)        # the alarm of the probe is over: a fresh report says so
            except Exception:  # noqa: BLE001
                pass
    finally:
        driver._setup_homing = False
    return True


def _drive(driver, step: Step, bounds: Bounds | None) -> bool:
    b = bounds if step.kind == "probe" else _bounds_for(driver, bounds)
    why = refuse_reason(driver, step, b)
    if why:
        raise StepRefused(why)
    st = standing_report(driver)                # before M5 as well: a refused step sends nothing
    if step.kind != "probe":                    # a probe starts at the edge and has its own limits (switch_run)
        problem = frame_problem(machine_position(st), {130: b.width, 131: b.height})
        if problem:
            raise StepRefused(problem)
    sent = 0
    try:
        driver.command("M5 S0")
        for m in step.moves:
            if _stopped(driver):
                break
            if step.kind == "probe":
                driver.jog_to_switch(step.axis, m.x if step.axis == "x" else m.y, m.feed)
            else:
                driver.jog_to(m.x, m.y, feed=m.feed)
            sent += 1
    except Exception as e:
        stopped = _stopped(driver)
        if sent:
            try:
                driver.jog_cancel()     # N1: the jogs already queued must not run on alone
            except Exception:  # noqa: BLE001 - connection gone: nothing left to stop
                pass
        if stopped and isinstance(e, GrblError):
            return False                # held back by the driver's gate
        raise
    return not _stopped(driver)


def step_done(driver) -> bool:
    """True when the machine stands still again (polls the status once). Alarm counts as
    standing; whether the step really ended is told by motion_state."""
    try:
        return driver.query_status().state in ("Idle", "Alarm")
    except Exception:  # noqa: BLE001
        return False


def status_count(driver) -> int:
    """Number of status reports received so far (to tell a fresh report from an old one)."""
    return int(getattr(driver, "_status_seq", 0) or 0)


def motion_state(driver, since: int | None = None) -> str:
    """One non-blocking look at a running step (for a Qt timer; asks for a new report):
    "lost" (connection gone), "alarm" (the controller reported an alarm: position lost),
    "wait" (no report newer than since yet), "moving" or "done" (Idle). A silent controller
    shows as "wait" for ever: the caller needs a time limit (review M3)."""
    if driver is None or not getattr(driver, "connected", True) or getattr(driver, "lost_reason", ""):
        return "lost"
    state = getattr(getattr(driver, "status", None), "state", "") or ""
    if getattr(driver, "alarm", None) is not None or state == "Alarm":
        return "alarm"
    try:
        from ..grbl.protocol import RT_STATUS
        driver.realtime(RT_STATUS)
    except Exception:  # noqa: BLE001
        return "lost"
    if since is not None and status_count(driver) <= since:
        return "wait"
    # A reply may have arrived while sending the request. Never pair an older
    # Idle state with the sequence number of that newer report.
    state = getattr(getattr(driver, "status", None), "state", "")
    if getattr(driver, "alarm", None) is not None or state == "Alarm":
        return "alarm"
    return "done" if state == "Idle" else "moving"


def step_seconds(step: Step, start: tuple[float, float] | None = None) -> float:
    """Rough driving time of a step in seconds (path length / feed), for a time limit."""
    t, pos = 0.0, start
    for m in step.moves:
        if pos is not None:
            t += math.hypot(m.x - pos[0], m.y - pos[1]) / max(1e-6, m.feed) * 60.0
        else:
            t += 1000.0 / max(1e-6, m.feed) * 60.0       # unknown start: assume a long way
        pos = (m.x, m.y)
    return t


def run_step(driver, step: Step, confirmed: bool, timeout: float = 300.0, bounds: Bounds | None = None):
    """Run a step and wait until the head stands (for a worker thread or tests)."""
    send_step(driver, step, confirmed, bounds)
    if step.moves:
        return driver.wait_idle(timeout)
    return driver.query_status()


def job_running(driver) -> bool:
    """A G-code job (e.g. the scan offset test burn) or other G-code motion runs: jog cancel
    does not stop it (review H1)."""
    if driver is None:
        return False
    if getattr(driver, "busy", False):
        return True
    state = getattr(getattr(driver, "status", None), "state", "") or ""
    return state == "Run" or state.startswith("Hold")


def stop_unsure(driver) -> bool:
    """The beam may be on, or a reset is not answered: a jog cancel would switch nothing off and prove nothing. The one
    answer for every STOP that otherwise only ends a move."""
    try:
        if isinstance(getattr(driver, "_stop_open", None), dict):       # over the Pi: a STOP it has not confirmed
            return True
        beam = getattr(driver, "_beam_possible", None)
        if callable(beam) and beam() is True:
            return True
        done = getattr(driver, "_reset_done", None)
        if done is not None and done.is_set() is False:
            return True
        coming = getattr(driver, "_coming", None)
        coming = coming() if callable(coming) else ()
        return isinstance(coming, (list, tuple)) and "reset" in coming
    except Exception:  # noqa: BLE001 - not known: the whole STOP
        return True


def _needs_hard_stop(driver) -> bool:
    if stop_unsure(driver):
        return True
    state = getattr(getattr(driver, "status", None), "state", "")
    try:
        homing_now = bool(getattr(driver, "homing_active", False))     # $H of one axis shows no "Home" on GRBL
    except Exception:  # noqa: BLE001
        homing_now = False

    return (bool(getattr(driver, "_setup_homing", False)) or state == "Home" or homing_now
            or getattr(driver, "probing", False) is True
            or getattr(driver, "jog_cancel_is_enough", lambda: True)() is False)     # G0 out, the report still "Idle"


def stop(driver, hard: bool = False, wait: bool = True, abort_job=None) -> bool:
    """Stop button (S4), everything through the driver: jog cancel, which also ends the running order (no further
    line of a step); hard=True also its abort (feed hold + soft reset). During homing ($H from send_step, or the
    controller reports Home) the stop is always hard: jog cancel does not end a homing
    cycle. A running job or other G-code motion (Run/Hold, review H1) is aborted like the
    Stop button of the main window: abort_job() when given (the window's stop_job), else
    driver.abort (feed hold + reset, laser off). wait=False does not block (GUI thread): the
    reset follows from a thread. Returns True when it was a hard stop (position lost:
    home again).
    What surely runs and is no jog is broken off at once. Else the STOP is counted first and only then it is decided what runs: whatever a worker sends after the count stays
    back at the gate of the driver, and what went out before is seen here ($H went out after "nothing runs")."""
    if not job_running(driver) and (hard or _needs_hard_stop(driver)):
        driver.abort(wait=wait)         # counts itself. Nothing to wait for: at the Pi the jog cancel can take 5 s
        return True
    failed = None
    try:
        driver.jog_cancel()
    except Exception as e:  # noqa: BLE001 - counted all the same; the abort below still has to go out
        failed = e
    if job_running(driver):
        if abort_job is not None:
            abort_job()
        else:
            driver.abort(wait=wait)
        return True
    hard = hard or _needs_hard_stop(driver)     # asked for hard stays hard, also when the job has ended meanwhile
    if hard:
        driver.abort(wait=wait)
    elif failed is not None:
        raise failed
    return hard


def device_fingerprint(settings: dict | None, version: str = "") -> str:
    """What tells one controller from another for "Weitermachen" (review M6): the firmware
    line and the steps per mm ($100/$101/$102), which the wizard never writes."""
    parts = [str(version or "").strip()]
    for k in (100, 101, 102):
        v = _num(settings or {}, k)
        parts.append(f"${k}={v:g}" if v is not None else f"${k}=?")
    return "|".join(parts)


# ===================================================================== 2. area test
@dataclass
class AreaResult:
    width: float | None
    height: float | None
    full: bool                       # the read $130/$131 hold
    notes: list[str] = field(default_factory=list)
    uncertain: bool = False          # the far corner failed: not taken over without an explicit force


class AreaTest:
    """Approaches the edges of the work area step by step (S7: from inside, slowly).

    Order: corners of an inner rectangle (start_fraction of the read size), then X in
    stages towards width - margin, then Y the same, then the far corner. A "nein" (head
    knocked, rattled) ends that axis; with homing the head is homed and the last gap is
    approached again in fine stages. Result: the confirmed usable area (the last stage the
    head reached safely when an axis failed, the read $130/$131 when all went well).

    ValueError for an area too small for the margins (_check_area) and for a start_fraction
    outside 0 ... 1 (the inner rectangle must lie inside the margins)."""

    def __init__(self, width: float, height: float, margin: float = MARGIN, feed: float | None = None,
                 start_fraction: float = 0.75, stages: int = 4, fine_stages: int = 5, homing: bool = True):
        self.W, self.H, self.m = _check_area(width, height, margin)
        try:
            sf = float(start_fraction)
        except (TypeError, ValueError):
            raise ValueError("start_fraction ist keine Zahl") from None
        if not (math.isfinite(sf) and 0 < sf < 1):
            raise ValueError(f"start_fraction {start_fraction} muss zwischen 0 und 1 liegen")
        self.feed = slow_feed(feed)
        self.homing = homing
        self.stages, self.fine = max(1, int(stages)), max(0, int(fine_stages))
        self.inner = (max(self.m + 1, self.W * sf), max(self.m + 1, self.H * sf))
        if self.inner[0] >= self.W - self.m or self.inner[1] >= self.H - self.m:
            raise ValueError(f"start_fraction {sf:g}: die innere Fläche reicht schon bis an den Rand")
        self.far_failed = False
        self._fraction = sf
        self.ok = {"x": self.inner[0], "y": self.inner[1]}
        self.full = {"x": False, "y": False}
        self.notes: list[str] = []
        self._queue: list[tuple[str, Step]] = []     # (role, step)
        self._current: tuple[str, Step] | None = None
        self._failed = False
        ix, iy = self.inner
        m = self.m
        for k, (x, y) in enumerate(((m, m), (ix, m), (ix, iy), (m, iy))):
            self._queue.append(("corner", Step("move", f"Ecke {k + 1} der inneren Fläche", [Move(x, y, self.feed)],
                                               "Ist der Kopf ruhig hierher gefahren, ohne Anstoßen oder Rattern?",
                                               stage=k)))
        self._queue_axis("x", self._stages("x", self.inner[0], self._top("x"), self.stages))

    def _top(self, ax: str) -> float:
        return (self.W if ax == "x" else self.H) - self.m

    def _stages(self, ax, lo, hi, n):
        return [lo + (hi - lo) * k / n for k in range(1, n + 1)]

    def _queue_axis(self, ax: str, targets, fine: bool = False) -> None:
        for k, t in enumerate(targets):
            # across the middle of the inner rectangle (never inside the margin on small beds)
            x, y = (t, (self.m + self.inner[1]) / 2) if ax == "x" else ((self.m + self.inner[0]) / 2, t)
            name = "fein" if fine else "Stufe"
            self._queue.append((ax + ("_fine" if fine else ""),
                                Step("move", f"{ax.upper()} {name} {k + 1}: bis {t:.1f} mm", [Move(x, y, self.feed)],
                                     "Ist der Kopf ruhig bis hierher gefahren, ohne Anstoßen, Rattern oder Knacken?",
                                     stage=k)))

    def planned_steps(self) -> list[Step]:
        """All steps if every answer is "ja" (for display and check_steps)."""
        t = AreaTest(self.W, self.H, self.m, self.feed, self._fraction, self.stages, self.fine, self.homing)
        out = []
        while (s := t.next_step()) is not None:
            out.append(s)
            t.answer(True)
        return out

    def next_step(self) -> Step | None:
        if self._current is not None:
            return self._current[1]
        if not self._queue:
            return None
        self._current = self._queue.pop(0)
        return self._current[1]

    def _recover(self) -> None:
        if self.homing:
            self._queue.insert(0, ("home", Step("home", "Homefahrt (Position neu finden)", [],
                                                "Der Kopf hat Schritte verloren. Jetzt die Homefahrt machen?")))
        else:
            self._queue.insert(0, ("manual", Step("manual", "Kopf von Hand zurück",
                                                  [], "Bitte Maschine ausschalten, den Kopf von Hand an den Nullpunkt "
                                                  "schieben, wieder einschalten und dann „ja“ drücken.")))

    def answer(self, ok: bool) -> None:
        if self._current is None:
            raise RuntimeError("Kein Schritt offen")
        role, st = self._current
        self._current = None
        if role in ("home", "manual"):
            return
        if role == "corner":
            if not ok:
                self._failed = True
                self.notes.append("Schon die innere Fläche macht Probleme. Bitte Mechanik, Riemen und "
                                  "die Schritte pro mm prüfen ($100/$101). Test beendet.")
                self._queue.clear()
                self._recover()
            return
        if role == "far":
            if not ok:
                self.far_failed = True
                self.notes.append("Die äußerste Ecke ging nicht sauber: Bitte Kabel und Schleppkette prüfen. "
                                  "Die Fläche wird deshalb nicht übernommen. Bitte prüfen und den Test wiederholen.")
                self._recover()
            return
        ax = role[0]
        target = st.moves[0].x if ax == "x" else st.moves[0].y
        if ok:
            self.ok[ax] = target
            if not role.endswith("_fine") and abs(target - self._top(ax)) < 1e-6:
                self.full[ax] = True
            if not any(r[0] == role for r in self._queue):
                self._axis_done(ax)
            return
        # failed: drop the rest of this axis
        self._queue = [q for q in self._queue if q[0][0] != ax]
        self._recover()
        fine = self._stages(ax, self.ok[ax], target, self.fine + 1)[:-1] if not role.endswith("_fine") else []
        if fine:
            self._queue_axis(ax, fine, fine=True)
        else:
            self._axis_done(ax)

    def _axis_done(self, ax: str) -> None:
        if ax == "x":
            self._queue_axis("y", self._stages("y", self.inner[1], self._top("y"), self.stages))
        else:
            x, y = self.ok["x"], self.ok["y"]
            self._queue.append(("far", Step("move", "Äußerste Ecke", [Move(x, y, self.feed)],
                                            "Ist der Kopf ruhig in die äußerste Ecke gefahren?")))

    @property
    def done(self) -> bool:
        return self._current is None and not self._queue

    def result(self) -> AreaResult:
        if self._failed:
            return AreaResult(None, None, False, list(self.notes))
        w = self.W if self.full["x"] else round(self.ok["x"], 1)
        h = self.H if self.full["y"] else round(self.ok["y"], 1)
        notes = list(self.notes)
        if w < self.W or h < self.H:
            notes.append(f"Nutzbar sind etwa {w:g} × {h:g} mm statt der gemeldeten {self.W:g} × {self.H:g} mm "
                         "(bis zur letzten Stufe, die der Kopf sicher erreicht hat). AxolBeam übernimmt die "
                         "kleinere Fläche ins Geräteprofil.")
        full = w >= self.W and h >= self.H and not self.far_failed
        return AreaResult(w, h, full, notes, uncertain=self.far_failed)


# ===================================================================== 3. speed test
@dataclass
class SpeedResult:
    axis: str
    best: float | None           # fastest stage without step loss
    failed: float | None         # first stage with step loss
    proposal: float | None       # best minus reserve
    notes: list[str] = field(default_factory=list)


class SpeedTest:
    """Back-and-forth runs along one axis with rising speed, back to the reference point
    after every stage. The page then asks "Steht der Kopf/Laserpunkt wieder genau auf der
    Marke?" (answer) or compares head camera pictures (answer_shift). First loss ends the
    test; result = fastest stage without loss minus the reserve (default 20 %).

    Acceleration is not varied: that needs $120/$121 written into the firmware (S5). With
    accel ($120/$121, mm/s²) the stages only go up to the speed the head can reach on the
    test distance at all (v = sqrt(accel · distance), accelerate half way, brake half way);
    without it a stage on a short distance could pass without ever being driven.

    Limit: the check only sees the shift that is left at the end of a stage (the mark is set
    again every stage); steps lost evenly in both directions cancel out.

    ValueError for an area too small, a reference point outside the margins or without room
    for MIN_RUN mm in + direction, and a max_speed that is not a positive number."""

    def __init__(self, axis: str, max_speed: float, width: float, height: float, margin: float = MARGIN,
                 ref: tuple[float, float] | None = None, feed: float | None = None, stages: int = 6,
                 start: float | None = None, distance: float = 100.0, repeats: int = 3,
                 reserve: float = SPEED_RESERVE, tolerance: float = SHIFT_TOLERANCE, homing: bool = True,
                 accel: float | None = None):
        if axis not in ("x", "y"):
            raise ValueError("Achse x oder y")
        self.W, self.H, self.m = _check_area(width, height, margin)
        try:
            self.max_speed = float(max_speed)
        except (TypeError, ValueError):
            raise ValueError("Höchstgeschwindigkeit ist keine Zahl") from None
        if not math.isfinite(self.max_speed) or self.max_speed <= 0:
            raise ValueError(f"Höchstgeschwindigkeit {max_speed} mm/min ist ungültig (muss größer als 0 sein)")
        self.axis = axis
        self.feed = slow_feed(feed)
        self.reserve, self.tolerance, self.homing = reserve, tolerance, homing
        self.ref = (float(ref[0]), float(ref[1])) if ref is not None else (self.W / 2, self.H / 2)
        for v, top_ in ((self.ref[0], self.W - self.m), (self.ref[1], self.H - self.m)):
            if not (math.isfinite(v) and self.m <= v <= top_):
                raise ValueError(f"Bezugspunkt {self.ref} liegt außerhalb {self.m:g} … Fläche − Rand")
        i = 0 if axis == "x" else 1
        top = (self.W if axis == "x" else self.H) - self.m
        room = top - self.ref[i]
        if room < MIN_RUN:
            raise ValueError(f"Vom Bezugspunkt aus ist in +{axis.upper()} nur {room:.1f} mm Platz "
                             f"(mindestens {MIN_RUN:g} mm)")
        if not (isinstance(distance, (int, float)) and math.isfinite(distance) and distance >= MIN_RUN):
            raise ValueError(f"Testweg {distance!r} ungültig (mindestens {MIN_RUN:g} mm)")
        self.distance = min(float(distance), room)
        self.accel = float(accel) if accel is not None and math.isfinite(float(accel)) and accel > 0 else None
        self.reachable = (math.sqrt(self.accel * self.distance) * 60.0) if self.accel else None
        self.notes: list[str] = []
        top_speed = self.max_speed
        if self.reachable is not None and self.reachable < self.max_speed:
            top_speed = float(math.floor(self.reachable))
            self.notes.append(f"Auf {self.distance:g} mm Testweg erreicht der Kopf mit {self.accel:g} mm/s² "
                              f"Beschleunigung höchstens etwa {top_speed:g} mm/min. Schnellere Stufen werden "
                              "nicht getestet.")
        if start is not None and not (math.isfinite(float(start)) and float(start) > 0):
            raise ValueError(f"Startgeschwindigkeit {start!r} ungültig")
        n = max(1, int(stages))
        lo = min(top_speed, float(start) if start else top_speed / n)
        self.speeds = [round(lo + (top_speed - lo) * k / max(1, n - 1)) if n > 1 else top_speed
                       for k in range(n)]
        self.repeats = max(1, repeats)
        self.best: float | None = None
        self.failed: float | None = None
        self._stage = 0
        self._phase = 0          # 0 ref, 1 run, 2 check
        self._current: Step | None = None
        self._recover: Step | None = None
        self._finished = False

    def _far(self) -> tuple[float, float]:
        x, y = self.ref
        return (x + self.distance, y) if self.axis == "x" else (x, y + self.distance)

    def _build(self) -> Step:
        v = self.speeds[self._stage]
        rx, ry = self.ref
        if self._phase == 0:
            return Step("move", f"Stufe {self._stage + 1}: zum Bezugspunkt", [Move(rx, ry, self.feed)],
                        "Bitte eine Marke setzen (z. B. Klebeband unter dem Laserpunkt) bzw. das Vorher-Bild "
                        "der Kopfkamera aufnehmen.", answers=("weiter",), stage=self._stage, capture=True)
        if self._phase == 1:
            fx, fy = self._far()
            moves = []
            for _ in range(self.repeats):
                moves += [Move(fx, fy, v), Move(rx, ry, v)]
            return Step("run", f"Stufe {self._stage + 1}: {self.repeats}× hin und her mit {v:g} mm/min", moves,
                        "", answers=("weiter",), stage=self._stage)
        return Step("check", f"Stufe {self._stage + 1}: Prüfen", [],
                    "Steht der Kopf/Laserpunkt wieder genau auf der Marke?", stage=self._stage)

    def planned_steps(self) -> list[Step]:
        t = SpeedTest(self.axis, self.max_speed, self.W, self.H, self.m, self.ref, self.feed, len(self.speeds),
                      self.speeds[0], self.distance, self.repeats, self.reserve, self.tolerance, self.homing,
                      self.accel)
        out = []
        while (s := t.next_step()) is not None:
            out.append(s)
            t.answer(True)
        return out

    def next_step(self) -> Step | None:
        if self._current is None:
            if self._recover is not None:
                self._current, self._recover = self._recover, None
            elif self._finished:
                return None
            else:
                self._current = self._build()
        return self._current

    def answer(self, ok: bool = True) -> None:
        """Answer the open step: for "check" ok = head back on the mark; others: done."""
        st = self._current
        if st is None:
            raise RuntimeError("Kein Schritt offen")
        self._current = None
        if st.kind in ("home", "manual"):
            return
        if st.kind != "check":
            self._phase += 1
            return
        v = self.speeds[self._stage]
        if ok:
            self.best = v
            self._stage += 1
            self._phase = 0
            if self._stage >= len(self.speeds):
                self._finished = True
            return
        self.failed = v
        self._finished = True
        self.notes.append(f"Bei {v:g} mm/min hat die {self.axis.upper()}-Achse Schritte verloren.")
        if self.homing:
            self._recover = Step("home", "Homefahrt (Position neu finden)", [],
                                 "Die Position stimmt nicht mehr. Jetzt die Homefahrt machen?")
        else:
            self._recover = Step("manual", "Kopf von Hand zurück", [],
                                 "Bitte Maschine ausschalten, den Kopf von Hand an den Nullpunkt schieben, "
                                 "wieder einschalten und dann „ja“ drücken.")

    def answer_shift(self, dx: float, dy: float) -> bool:
        """Answer the check from the head camera: shift in mm (head_shift_mm). True = on the mark."""
        ok = math.hypot(dx, dy) <= self.tolerance
        self.answer(ok)
        return ok

    @property
    def done(self) -> bool:
        return self._finished and self._current is None and self._recover is None

    def result(self) -> SpeedResult:
        prop = round(self.best * (1.0 - self.reserve)) if self.best else None
        notes = list(self.notes)
        if self.best is None and self.failed is not None:
            notes.append("Schon die langsamste Stufe verliert Schritte: bitte Mechanik und Riemen prüfen.")
        elif prop is not None:
            notes.append(f"Vorschlag {self.axis.upper()}: {prop:g} mm/min"
                         + (f" ({self.best:g} ohne Verlust, minus {self.reserve * 100:g} % Reserve)."
                            if self.reserve else " (ohne Schrittverlust getestet)."))
            if self.failed is None and self.best == self.speeds[-1]:
                notes.append(f"Alle Stufen liefen ohne Verlust: {self.best:g} mm/min ist nur die höchste getestete "
                             "Stufe, nicht unbedingt die Grenze der Maschine.")
            notes.append("Hinweis: Der Test sieht nur einen Versatz, der nach dem Hin- und Herfahren übrig bleibt. "
                         "Gehen in beide Richtungen gleich viele Schritte verloren, fällt das nicht auf.")
        return SpeedResult(self.axis, self.best, self.failed, prop, notes)


# ===================================================================== 3b. combined automatic test
AUTO_AREA_STAGES = 3        # stages from the inner rectangle to the edge (each followed by a check)
AUTO_SPEED_STAGES = 5       # speed stages from SLOW_FEED up to $110/$111
AUTO_RETRIES = 2            # back-off re-checks between the last good and the first bad speed
CAREFUL_FACTOR = 0.6        # careful retest: top speed = this x the speed found before


@dataclass
class AutoResult:
    width: float | None
    height: float | None
    full: bool                       # the read $130/$131 hold
    speed_x: float | None            # proposal (fastest stage without loss minus reserve)
    speed_y: float | None
    best: dict = field(default_factory=dict)       # axis -> fastest stage without loss
    failed: dict = field(default_factory=dict)     # axis -> slowest stage with loss
    checked: bool = False            # step loss was measured (head camera); False = only watched
    problem: bool = False            # mechanical problem already in the inner area: nothing to take over
    uncertain: bool = False          # the far corner failed: the area is not taken over
    notes: list[str] = field(default_factory=list)
    lost: bool = False               # steps were lost already in the area run or in the test before this one


def light(r: AutoResult, careful: bool = False) -> str:
    ""
    if r.problem:
        return "red" if r.checked else ""
    if not r.checked or r.uncertain or not (r.speed_x and r.speed_y):
        return ""
    if r.lost:
        return "lost"
    if careful or any(v is not None for v in r.failed.values()):
        return "yellow"
    return "green" if r.full else "area"


class AutoTest:
    ""

    def __init__(self, width: float, height: float, max_speed=(6000.0, 6000.0), accel=(None, None),
                 margin: float = MARGIN, feed: float | None = None, homing: bool = True, camera: bool = True,
                 area_stages: int = AUTO_AREA_STAGES, speed_stages: int = AUTO_SPEED_STAGES,
                 tolerance: float = SHIFT_TOLERANCE, reserve: float = SPEED_RESERVE,
                 top_limit: float | None = None, retries: int = AUTO_RETRIES, start_speed: float | None = None,
                 fine_stages: int = 3):
        self.W, self.H, self.m = _check_area(width, height, margin)
        tops = []
        for v in max_speed:
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise ValueError("Höchstgeschwindigkeit ist keine Zahl") from None
            if not math.isfinite(f) or f <= 0:
                raise ValueError(f"Höchstgeschwindigkeit {v} mm/min ist ungültig")
            if top_limit:
                f = min(f, float(top_limit))
            tops.append(f)
        self.max_speed = {"x": tops[0], "y": tops[1]}
        self.accel = {"x": accel[0], "y": accel[1]}
        self.feed = slow_feed(feed)
        self.homing, self.camera, self.tolerance, self.reserve = homing, bool(camera), tolerance, reserve
        self.speed_stages, self.retries = max(2, int(speed_stages)), max(0, int(retries))
        self.start_speed = min(float(start_speed or SLOW_FEED), min(tops))
        self.area = AreaTest(self.W, self.H, self.m, self.feed, stages=area_stages, fine_stages=fine_stages,
                             homing=homing)
        ix, iy = self.area.inner
        self.ref = ((self.m + ix) / 2, (self.m + iy) / 2)
        self.phase = "area"
        self.area_result: AreaResult | None = None
        self.notes: list[str] = []
        self.history: list[tuple[str, bool | None]] = []     # (what, True ok / False loss / None not checked)
        self.speed = {"x": {"best": None, "failed": None}, "y": {"best": None, "failed": None}}
        self.problem = False
        self._axes = ["x", "y"]
        self._axis: str | None = None
        self._st: SpeedTest | None = None
        self._tries = 0
        self._pending: list[tuple[str, Step]] = [("ref", self._ref_step())]
        self._current: tuple[str, Step] | None = None

    # -------------------------------------------------------------- helpers
    def _ref_step(self) -> Step:
        rx, ry = self.ref
        return Step("move", "Zum Bezugspunkt", [Move(rx, ry, self.feed)], answers=("weiter",), capture=True)

    def _recover_step(self) -> Step:
        if self.homing:
            return Step("home", "Homefahrt (Position neu finden)", [], "")
        return Step("manual", "Kopf von Hand zurück", [], "Bitte Maschine ausschalten, den Kopf von Hand an den "
                    "Nullpunkt schieben, wieder einschalten und dann bestätigen.")

    @property
    def current_speed(self) -> float:
        """Feed of the stage that runs now (for the display)."""
        if self.phase == "speed" and self._st is not None and self._st._stage < len(self._st.speeds):
            return float(self._st.speeds[self._st._stage])
        return self.feed

    @property
    def axis(self) -> str | None:
        return self._axis if self.phase == "speed" else None

    def confirmed_area(self) -> tuple[float, float]:
        """The area confirmed so far (for the drawing)."""
        if self.area_result is not None and self.area_result.width:
            return float(self.area_result.width), float(self.area_result.height)
        return float(self.area.ok["x"]), float(self.area.ok["y"])

    # -------------------------------------------------------------- steps
    def next_step(self) -> Step | None:
        if self._current is not None:
            return self._current[1]
        while True:
            if self._pending:
                self._current = self._pending.pop(0)
                return self._current[1]
            if self.phase == "area":
                a = self.area.next_step()
                if a is None:
                    self._area_done()
                    continue
                if a.kind in ("home", "manual"):
                    self._current = ("area_recover", a)
                    return a
                rx, ry = self.ref
                st = Step("move", a.label, list(a.moves) + [Move(rx, ry, self.feed)], stage=a.stage)
                self._current = ("area_move", st)
                return st
            if self.phase == "speed":
                s = self._st.next_step() if self._st is not None else None
                if s is None:
                    self._axis_done()
                    continue
                if s.kind == "check" and not self.camera:
                    self.history.append((f"{self._axis.upper()} {self.current_speed:g} mm/min", None))
                    self._st.answer(True)
                    continue
                self._current = ("speed", s)
                return s
            return None

    def answer(self, ok: bool = True) -> None:
        if self._current is None:
            raise RuntimeError("Kein Schritt offen")
        role, st = self._current
        self._current = None
        if role in ("ref", "recover"):
            return
        if role == "area_recover":
            self.area.answer(True)
            if self.camera:
                self._pending.insert(0, ("ref", self._ref_step()))
            return
        if role == "area_move":
            if self.camera:
                self._current = ("area_check", Step("check", st.label + " – prüfen", [], stage=st.stage))
            else:
                self.history.append((st.label, None))
                self.area.answer(True)
            return
        if role == "area_check":
            self.history.append((st.label, bool(ok)))
            self.area.answer(bool(ok))
            return
        if st.kind == "check":
            self.history.append((f"{self._axis.upper()} {self.current_speed:g} mm/min", bool(ok)))
        self._st.answer(bool(ok))

    def answer_shift(self, dx: float, dy: float) -> bool:
        """Answer the open check from the head camera (shift in mm). True = back on the reference point."""
        ok = math.hypot(dx, dy) <= self.tolerance
        self.answer(ok)
        return ok

    def stopped(self) -> None:
        """The user pressed STOP (or the move ended with an alarm): a problem at the step that ran. The
        position is no longer sure: the back-off starts with a zero run (or the head pushed back by hand)."""
        if self._current is None:
            return
        role, st = self._current
        self._current = None
        if role in ("area_move", "area_check"):
            self.history.append((st.label, False))
            self.area.answer(False)
            return
        if role == "area_recover":
            self._current = (role, st)             # zero run interrupted: run it again
            return
        if role in ("ref", "recover"):
            self._pending[0:0] = [("recover", self._recover_step()), ("ref", self._ref_step())]
            return
        t = self._st
        if st.kind in ("home", "manual"):
            self._current = (role, st)
            return
        self.history.append((f"{self._axis.upper()} {self.current_speed:g} mm/min", False))
        t._current = None
        t._phase = 2
        t._current = t._build()
        t.answer(False)

    # -------------------------------------------------------------- phases
    def _area_done(self) -> None:
        r = self.area.result()
        self.area_result = r
        if not r.width or not r.height:
            self.problem = True
            self.phase = "done"
            self.notes += r.notes
            return
        self.notes += [n for n in r.notes if n not in self.notes]
        self.phase = "speed"
        self._next_axis()

    def _next_axis(self) -> None:
        while self._axes:
            ax = self._axes.pop(0)
            self._axis = ax
            self._tries = 0
            if self._make_speed(ax, self.max_speed[ax], self.speed_stages, self.start_speed):
                return
        self._st = None
        self.phase = "done"

    def _make_speed(self, ax: str, top: float, stages: int, start: float) -> bool:
        w, h = self.confirmed_area()
        try:
            self._st = SpeedTest(ax, top, w, h, self.m, feed=self.feed, stages=stages, start=start,
                                 homing=self.homing, accel=self.accel[ax], reserve=self.reserve,
                                 tolerance=self.tolerance)
        except ValueError as e:
            self.notes.append(f"{ax.upper()}-Achse: Tempotest nicht möglich ({e}).")
            self._st = None
            return False
        for n in self._st.notes:
            if n not in self.notes:
                self.notes.append(n)
        return True

    def _axis_done(self) -> None:
        ax, t = self._axis, self._st
        rec = self.speed[ax]
        if t is not None:
            if t.best is not None:
                rec["best"] = t.best if rec["best"] is None else max(rec["best"], t.best)
            if t.failed is not None:
                rec["failed"] = t.failed if rec["failed"] is None else min(rec["failed"], t.failed)
        best, bad = rec["best"], rec["failed"]
        if bad is not None and best is not None and self._tries < self.retries and bad - best > 0.1 * bad:
            self._tries += 1
            mid = float(round((best + bad) / 2))
            if self._make_speed(ax, mid, 1, mid):
                return
        if bad is not None and best is None:
            self.notes.append(f"{ax.upper()}-Achse verliert schon bei {bad:g} mm/min Schritte: bitte Riemen, "
                              "Mechanik prüfen ($100/$101).")
        self._next_axis()

    @property
    def done(self) -> bool:
        return self.phase == "done" and self._current is None and not self._pending

    def result(self) -> AutoResult:
        r = self.area_result
        prop = {}
        for ax in ("x", "y"):
            b = self.speed[ax]["best"]
            prop[ax] = round(b * (1.0 - self.reserve)) if b else None
        notes = list(self.notes)
        for ax in ("x", "y"):
            if prop[ax]:
                notes.append(f"{ax.upper()}: sicher bis {self.speed[ax]['best']:g} mm/min, Vorschlag {prop[ax]:g} "
                             f"mm/min ({self.reserve * 100:g} % Reserve).")
        return AutoResult(r.width if r else None, r.height if r else None, bool(r and r.full and not r.uncertain),
                          prop["x"], prop["y"], {a: self.speed[a]["best"] for a in "xy"},
                          {a: self.speed[a]["failed"] for a in "xy"}, self.camera, self.problem,
                          bool(r and r.uncertain), notes)

    def planned_steps(self) -> list[Step]:
        """All steps if nothing is lost (display and check_steps)."""
        t = AutoTest(self.W, self.H, (self.max_speed["x"], self.max_speed["y"]), (self.accel["x"], self.accel["y"]),
                     self.m, self.feed, self.homing, self.camera, self.area.stages, self.speed_stages,
                     self.tolerance, self.reserve, None, self.retries, self.start_speed, self.area.fine)
        out = []
        while (s := t.next_step()) is not None:
            out.append(s)
            t.answer(True)
            if len(out) > 2000:
                break
        return out


def careful_retest(prev: AutoTest, result: AutoResult) -> AutoTest:
    """After "Nein, war auffällig": the same test again, slower (top = CAREFUL_FACTOR x the speeds found, at
    least the start feed), with finer stages towards the edges and more speed stages."""
    tops = []
    for ax in ("x", "y"):
        b = result.best.get(ax) or prev.max_speed[ax]
        tops.append(max(prev.start_speed, b * CAREFUL_FACTOR))
    return AutoTest(prev.W, prev.H, tuple(tops), (prev.accel["x"], prev.accel["y"]), prev.m, prev.feed, prev.homing,
                    prev.camera, area_stages=prev.area.stages + 2, speed_stages=prev.speed_stages + 2,
                    tolerance=prev.tolerance, reserve=prev.reserve, retries=prev.retries + 1,
                    start_speed=min(prev.start_speed, min(tops)), fine_stages=prev.area.fine + 2)



# ===================================================================== 3c. area and speed, home switch as gauge
_STOP = object()
_FAIL = object()


class AreaSpeedTest:
    ""

    def __init__(self, width: float, height: float, max_speed=(6000.0, 6000.0), feed: float | None = None,
                 homing: bool = True, probe: bool = True, margin: float = FAR_MARGIN,
                 tolerance: float = PROBE_TOLERANCE, reserve: float = SPEED_RESERVE, retries: int = AUTO_RETRIES,
                 stages: int = len(SPEED_NAMES), repeats: int = 2, probe_feed: float = PROBE_FEED):
        self.W, self.H, self.m = _check_area(width, height, margin)
        self.probe_feed = max(1.0, min(PROBE_FEED_MAX, float(probe_feed)))
        tops = []
        for v in max_speed:
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise ValueError("Höchstgeschwindigkeit ist keine Zahl") from None
            if not math.isfinite(f) or f <= 0:
                raise ValueError(f"Höchstgeschwindigkeit {v} mm/min ist ungültig")
            tops.append(f)
        self.max_speed = {"x": tops[0], "y": tops[1]}
        self.feed = slow_feed(feed)
        self.homing = bool(homing)
        self.probe = bool(probe) and self.homing
        self.camera = False
        self.tolerance, self.reserve = float(tolerance), float(reserve)
        self.retries, self.repeats = max(0, int(retries)), max(1, int(repeats))
        self.stages = max(1, int(stages))
        self.speeds = {ax: self._stage_speeds(tops[i]) for i, ax in enumerate("xy")}
        self.P = max(PROBE_FROM, self.m)
        self.ref: dict[str, float] = {}
        self.trips: list[tuple[str, str, float]] = []        # (what, axis, trip position)
        self.width, self.height = self.W, self.H
        self.full = {"x": True, "y": True}
        self.best: dict[str, float | None] = {"x": None, "y": None}
        self.failed: dict[str, float | None] = {"x": None, "y": None}
        self.notes: list[str] = []
        self.history: list[tuple[str, bool | None]] = []
        self.problem = False
        self.deviated = False                # a loss was really measured, in the area or at a speed; a STOP is none
        self.lost = False                    # stays for the whole test, whatever a repetition says
        self._was_stop = False
        self._fail_why = ""
        self.phase = "start"
        self.what = ""
        self._gen = self._script()
        self._current: Step | None = None
        self._send = None
        self._done = False

    def _stage_speeds(self, top: float) -> list[float]:
        n = self.stages
        if top <= self.feed:
            return [float(top)]
        return [float(round(self.feed + (top - self.feed) * k / n)) for k in range(1, n + 1)]

    @property
    def stage_names(self) -> tuple:
        n = self.stages
        return SPEED_NAMES if n == len(SPEED_NAMES) else tuple(f"Stufe {k + 1}" for k in range(n))

    # -------------------------------------------------------------- protocol
    def next_step(self) -> Step | None:
        if self._current is None and not self._done:
            try:
                self._current = self._gen.send(self._send)
            except StopIteration:
                self._done = True
                self.phase = "done"
            self._send = None
        return self._current

    def _resume(self, value) -> None:
        if self._current is None:
            raise RuntimeError("Kein Schritt offen")
        self._current = None
        self._send = value

    def answer(self, ok: bool = True) -> None:
        self._resume(True if ok else _STOP)

    def answer_probe(self, trip: float | None) -> None:
        self._resume(None if trip is None or not math.isfinite(trip) else float(trip))

    def stopped(self) -> None:
        if self._current is not None:
            self._resume(_STOP)

    def probe_failed(self, why: str) -> None:
        """The probe jog could not be sent (e.g. error:15 with soft limits $20=1): no more measuring."""
        self._fail_why = why
        self._resume(_FAIL)

    @property
    def done(self) -> bool:
        return self._done

    @property
    def checked(self) -> bool:
        return self.probe and len(self.ref) == 2

    def confirmed_area(self) -> tuple[float, float]:
        if not self.checked or self.phase not in ("speed", "done") or self.problem:
            return 0.0, 0.0
        return float(self.width), float(self.height)

    @property
    def current_speed(self) -> float:
        st = self._current
        if st is not None and st.moves:
            return max(m.feed for m in st.moves)
        return self.feed

    @property
    def axis(self) -> str | None:
        st = self._current
        return st.axis or None if st is not None else None

    # -------------------------------------------------------------- building blocks (generators)
    def _home(self, label: str = "Homefahrt", reset: bool = True):
        while True:
            if self.homing:
                r = yield Step("home", label, [], reset=reset)
            else:
                r = yield Step("manual", "Kopf von Hand zurück", [], "Bitte Maschine ausschalten, den Kopf von Hand "
                               "in die Nullpunkt-Ecke schieben, wieder einschalten und dann bestätigen.")
            if r is not _STOP:
                return

    def _move(self, step: Step):
        """One run; a STOP: back home first. Returns True, or _STOP."""
        r = yield step
        if r is _STOP:
            yield from self._home("Homefahrt nach STOP")
            return _STOP
        return True

    def _probe(self, ax: str):
        """Trip position of the home switch of ax, None (did not trip) or _STOP. Homes again afterwards."""
        P = self.P
        r = yield from self._move(Step("move", "Zum Messpunkt am Endschalter", [Move(P, P, self.feed)]))
        if r is _STOP:
            return _STOP
        f = self.probe_feed
        mv = Move(-PROBE_DEPTH, P, f) if ax == "x" else Move(P, -PROBE_DEPTH, f)
        r = yield Step("probe", f"{ax.upper()}-Endschalter langsam antasten (Messung)", [mv], axis=ax)
        if r is _FAIL or r is None:
            return r  # no automatic motion after a missing or refused measurement
        if ax not in self.ref and isinstance(r, float) and not (-PROBE_MAX < r < -0.3):
            return r  # let _reference report the fault without scheduling another move
        yield from self._home("Homefahrt nach der Messung")
        if r is _STOP or r is _FAIL:
            return r
        return r if isinstance(r, float) else None

    def _no_probe(self, why: str) -> None:
        if self.probe:
            self.probe = False
            self.notes.append(why + " Keine bestätigten Messwerte. Bitte Maschine prüfen.")

    def _reference(self):
        for ax in ("x", "y"):
            t = yield from self._probe(ax)
            if t is _STOP:
                self._no_probe("Messung am Endschalter abgebrochen (STOP).")
                return
            if t is _FAIL:
                self._no_probe(f"Messfahrt zum Endschalter nicht möglich ({self._fail_why}). Bitte die Verfahrgrenzen prüfen.")
                return
            if t is None:
                self._no_probe(f"Endschalter {ax.upper()} nicht gefunden (bis {ax.upper()}-{PROBE_DEPTH:g} mm kein "
                               "Alarm und kein Signal; Hard Limits $21 aus?).")
                return
            if not (-PROBE_MAX < t < -0.3):
                self._no_probe(f"Endschalter {ax.upper()} löst bei {t:+.2f} mm aus – unplausibel (erwartet etwa "
                               f"-1 bis -{PROBE_DEPTH:g}).")
                return
            self.ref[ax] = t
            self.trips.append(("Bezug", ax, t))

    def _check(self, axes, what: str):
        """Probe the axes after a run: the set of axes that lost steps (empty without measurement)."""
        if not self.checked:
            self.history.append((what, None))
            return set()
        lost = set()
        for ax in axes:
            t = yield from self._probe(ax)
            if t is _STOP:
                lost.add(ax)
                continue
            if t is _FAIL:
                self._no_probe(f"Messfahrt zum Endschalter nicht möglich ({self._fail_why}).")
                self.history.append((what, None))
                return set()
            if t is None:
                self._no_probe(f"{what}: Endschalter {ax.upper()} nicht erreicht.")
                self.history.append((what, None))
                return set()
            self.trips.append((what, ax, t))
            if abs(t - self.ref[ax]) > self.tolerance + 1e-9:
                lost.add(ax)
                self.deviated = True
                self.lost = self.lost or self.phase == "area"     # at a speed it stands in failed
        self.history.append((what, not lost))
        return lost

    def _rect(self, tx: float, ty: float, vx: float, vy: float, label: str, kind: str = "run") -> Step:
        m = self.m
        moves = [Move(m, m, self.feed)]
        for _ in range(self.repeats if kind == "run" else 1):
            moves += [Move(tx, m, vx), Move(tx, ty, vy), Move(m, ty, vx), Move(m, m, vy)]
        return Step(kind, label, moves)

    def _run_check(self, step: Step, axes, what: str):
        # A full home after each probe erases the other axis' error. Exercise
        # only the axis about to be measured, including on intermediate retries.
        lost = set()
        for ax in axes:
            if not self.checked:
                return set()
            moves = []
            for mv in step.moves:
                point = (mv.x, self.P) if ax == "x" else (self.P, mv.y)
                if not moves or point != (moves[-1].x, moves[-1].y):
                    moves.append(Move(*point, mv.feed))
            run = Step(step.kind, step.label, moves, axis=ax)
            if (yield from self._move(run)) is _STOP:
                self._was_stop = True
                self.history.append((what, False))
                return set(axes)
            lost.update((yield from self._check((ax,), what)))
        return lost

    # -------------------------------------------------------------- the test
    def _script(self):
        self.phase = "home"
        if self.homing:                      # without homing the user has just pushed the head into the corner
            yield from self._home("Homefahrt", reset=False)
        if self.probe:
            self.phase = "ref"
            yield from self._reference()
        if not self.checked:
            return
        self.phase = "area"
        tx, ty = self.W - self.m, self.H - self.m
        what = "Arbeitsfläche langsam (beide Achsen)"
        self._was_stop = False
        lost = yield from self._run_check(self._rect(tx, ty, self.feed, self.feed, what, kind="move"), "xy", what)
        if not self.checked:
            return
        unsure = self._was_stop          # stopped (or alarm): which axis it was is not known yet
        for ax in ("x", "y"):
            if ax in lost:
                ok = yield from self._narrow(ax, unsure)
                if not self.checked:
                    return
                if not ok:
                    self.problem = True
                    self.phase = "done"
                    return
        if self.checked:
            self.best = {"x": self.feed, "y": self.feed}
        self.phase = "speed"
        tx, ty = self.width - self.m, self.height - self.m
        for k, name in enumerate(self.stage_names):
            v = {ax: self.speeds[ax][k] for ax in "xy" if self.failed[ax] is None and k < len(self.speeds[ax])}
            if not v:
                break
            vx = v.get("x", self.best["x"] or self.feed)
            vy = v.get("y", self.best["y"] or self.feed)
            what = f"Tempo {name}: X {vx:g} / Y {vy:g} mm/min"
            lost = yield from self._run_check(self._rect(tx, ty, vx, vy, what), tuple(v), what)
            if not self.checked:
                return
            for ax, sp in v.items():
                if ax in lost:
                    self.failed[ax] = sp
                    self.notes.append(f"Bei {sp:g} mm/min hat die {ax.upper()}-Achse Schritte verloren.")
                else:
                    self.best[ax] = sp
        for ax in ("x", "y"):
            tries = 0
            while self.failed[ax] is not None and tries < self.retries:
                good, bad = self.best[ax] or self.feed, self.failed[ax]
                if bad - good <= 0.1 * bad:
                    break
                tries += 1
                mid = float(round((good + bad) / 2))
                other = "y" if ax == "x" else "x"
                vo = self.best[other] or self.feed
                vx, vy = (mid, vo) if ax == "x" else (vo, mid)
                what = f"Nachprüfung {ax.upper()}: {mid:g} mm/min"
                lost = yield from self._run_check(self._rect(tx, ty, vx, vy, what), (ax,), what)
                if not self.checked:
                    return
                if ax in lost:
                    self.failed[ax] = mid
                else:
                    self.best[ax] = mid
        self.phase = "done"

    def _narrow(self, ax: str, unsure: bool = False):
        """An axis lost steps on the way to the edge: coarse down until clean, then fine up again. unsure: the
        run was stopped, first this axis alone up to the edge."""
        self.phase = "area"
        top = (self.W if ax == "x" else self.H) - self.m
        if unsure:
            ok = yield from self._axis_try(ax, top)
            if not self.checked or ok:
                return self.checked
        low = max(self.P + MIN_RUN, 0.5 * (self.W if ax == "x" else self.H))
        bad, good = top, None
        t = top - AREA_COARSE
        while t >= low:
            ok = yield from self._axis_try(ax, t)
            if not self.checked:
                return False
            if ok:
                good = t
                break
            bad = t
            t -= AREA_COARSE
        if good is None:
            self.notes.append(f"Die {ax.upper()}-Achse verliert schon bis {max(low, t + AREA_COARSE):.0f} mm Schritte. "
                              "Bitte Mechanik, Riemen und die Schritte pro mm prüfen ($100/$101). Nichts übernommen.")
            return False
        t = good + AREA_FINE
        while t < bad - 1e-6:
            ok = yield from self._axis_try(ax, t)
            if not self.checked:
                return False
            if not ok:
                bad = t
                break
            good = t
            t += AREA_FINE
        size = min(float(math.floor(good - AREA_RESERVE)), self.W if ax == "x" else self.H)
        if ax == "x":
            self.width = size
        else:
            self.height = size
        self.full[ax] = False
        self.notes.append(f"{ax.upper()}: sauber bis {good:g} mm, Schritte verloren ab {bad:g} mm. Nutzbar: "
                          f"{size:g} mm ({AREA_RESERVE:g} mm Reserve).")
        return True

    def _axis_try(self, ax: str, t: float):
        P = self.P
        if ax == "x":
            moves = [Move(P, P, self.feed), Move(t, P, self.feed), Move(P, P, self.feed)]
        else:
            moves = [Move(P, P, self.feed), Move(P, t, self.feed), Move(P, P, self.feed)]
        what = f"{ax.upper()} bis {t:g} mm"
        lost = yield from self._run_check(Step("move", what, moves), (ax,), what)
        return ax not in lost

    # -------------------------------------------------------------- result
    def result(self) -> AutoResult:
        if not self.checked or not self.done:
            return AutoResult(None, None, False, None, None, uncertain=True, notes=list(self.notes))
        prop = {}
        for ax in ("x", "y"):
            b = self.best[ax]
            prop[ax] = round(b * (1.0 - self.reserve)) if b else None
        notes = list(self.notes)
        if self.checked:
            notes.insert(0, f"Schrittverluste mit dem Endschalter gemessen (Bezug X {self.ref['x']:+.2f} / "
                            f"Y {self.ref['y']:+.2f} mm, Grenze {self.tolerance:g} mm).")
        for ax in ("x", "y"):
            if prop[ax]:
                notes.append(f"{ax.upper()}: sicher bis {self.best[ax]:g} mm/min, Vorschlag {prop[ax]:g} mm/min "
                             f"({self.reserve * 100:g} % Reserve).")
        if self.problem:
            return AutoResult(None, None, False, None, None, dict(self.best), dict(self.failed), self.checked, True,
                              False, notes)
        return AutoResult(self.width, self.height, self.full["x"] and self.full["y"], prop["x"], prop["y"],
                          dict(self.best), dict(self.failed), self.checked, False, False, notes, self.lost)


def careful_area_speed(prev: AreaSpeedTest, result: AutoResult) -> AreaSpeedTest:
    """After "Nein, war auffällig": the same test again, slower (top = CAREFUL_FACTOR x the speeds found) and
    with more stages."""
    tops = []
    for ax in ("x", "y"):
        b = result.best.get(ax) or prev.max_speed[ax]
        tops.append(max(prev.feed, b * CAREFUL_FACTOR))
    test = AreaSpeedTest(prev.W, prev.H, tuple(tops), prev.feed, prev.homing, prev.probe or bool(prev.ref), prev.m,
                         prev.tolerance, prev.reserve, prev.retries + 1, prev.stages + 2, prev.repeats,
                         prev.probe_feed)
    test.lost = prev.lost or prev.deviated      # only "Test starten" forgets it; failed also holds stopped stages
    return test


def apply_speed_results(profile, results) -> list[str]:
    """Take SpeedResult proposals into the profile (max_speed_x/y, rapid_speed)."""
    done = []
    for r in results:
        if r.proposal:
            name = "max_speed_x" if r.axis == "x" else "max_speed_y"
            setattr(profile, name, float(r.proposal))
            done.append(name)
    profile.rapid_speed = min(profile.max_speed_x, profile.max_speed_y)
    return done


def apply_area_result(profile, result: AreaResult, force: bool = False) -> bool:
    """Take the area into the profile. Refused when the far corner failed (uncertain) unless force=True."""
    if result.uncertain and not force:
        return False
    if result.width and result.height:
        profile.width, profile.height = float(result.width), float(result.height)
        return True
    return False


# ===================================================================== head camera
def _gray(img):
    import numpy as np
    a = np.asarray(img, dtype=float)
    if a.ndim == 3:
        a = a[..., :3].mean(axis=2)
    return a


def phase_shift(before, after) -> tuple[float, float]:
    """Shift of the picture content from before to after in pixels (x right, y down),
    by phase correlation with a sub-pixel peak fit."""
    import numpy as np
    a, b = _gray(before), _gray(after)
    if a.shape != b.shape:
        raise ValueError("Bilder verschieden groß")
    h, w = a.shape
    win = np.outer(np.hanning(h), np.hanning(w))
    fa = np.fft.fft2((a - a.mean()) * win)
    fb = np.fft.fft2((b - b.mean()) * win)
    r = fb * np.conj(fa)
    m = np.abs(r)
    # whitened cross power; frequencies without picture content stay out (else the fixed
    # window edge wins over a smooth surface and the peak sticks at 0)
    r = np.where(m > m.max() * 1e-3, r / np.maximum(m, 1e-12), 0)
    c = np.fft.ifft2(r).real
    py, px = np.unravel_index(int(np.argmax(c)), c.shape)

    def sub(m1, m0, p1):
        den = m1 - 2 * m0 + p1
        return 0.0 if abs(den) < 1e-12 else 0.5 * (m1 - p1) / den
    dy = py + sub(c[(py - 1) % h, px], c[py, px], c[(py + 1) % h, px])
    dx = px + sub(c[py, (px - 1) % w], c[py, px], c[py, (px + 1) % w])
    if dx > w / 2:
        dx -= w
    if dy > h / 2:
        dy -= h
    return float(dx), float(dy)


def head_shift_mm(before, after, cal=None, mm_per_px: float | None = None,
                  rot_deg: float = 0.0) -> tuple[float, float]:
    """How far the head stands away from where it stood for the before picture, in bed mm
    (x, y as the machine). cal: camera.calib.HeadCalibration (mm_per_px, rot_deg)."""
    if cal is not None:
        mm_per_px, rot_deg = cal.mm_per_px, cal.rot_deg
    if not mm_per_px:
        raise ValueError("Kopfkamera nicht kalibriert (mm pro Pixel fehlt)")
    dx, dy = phase_shift(before, after)
    ux, uy = dx * mm_per_px, -dy * mm_per_px        # image y runs down
    r = math.radians(rot_deg)
    wx, wy = ux * math.cos(r) - uy * math.sin(r), ux * math.sin(r) + uy * math.cos(r)
    return -wx, -wy        # content moved one way: the head moved the other


# ===================================================================== 5. scanning offset
SCAN_SPEEDS = (1000.0, 3000.0, 6000.0, 9000.0, 12000.0)
SCAN_STEPS = 5


def scan_speeds_for(top: float) -> list[float]:
    """Five fixed speeds up to the top speed of this laser: 1/5 ... 5/5 of it, rounded to 100 mm/min.
    No top speed: no speeds (never one of another laser)."""
    top = float(top or 0)
    if top <= 0:
        return []
    out: list[float] = []
    for k in range(1, SCAN_STEPS + 1):
        v = top if k == SCAN_STEPS else max(100.0, round(top * k / SCAN_STEPS / 100.0) * 100.0)
        if v not in out and v <= top:
            out.append(float(v))
    return out
# fields of the test pattern in picture (document) coordinates: 10 mm high so the head camera
# hits a field even with a few mm of camera offset left (review M7)
SCAN_FIELD = {"x": 20.0, "y": 20.0, "width": 20.0, "height": 10.0, "gap": 4.0}


def scan_field_center(k: int, field: dict | None = None) -> tuple[float, float]:
    """Middle of field k of the scan test pattern in picture coordinates (front left = 0/0)."""
    f = {**SCAN_FIELD, **(field or {})}
    return (f["x"] + f["width"] / 2, f["y"] + k * (f["height"] + f["gap"]) + f["height"] / 2)


def picture_to_machine(x: float, y: float, width: float, height: float, origin: str = "bl",
                       swap_xy: bool = False) -> tuple[float, float]:
    """A point of the Laserwerk picture (front left = 0/0) in machine coordinates, the same
    mapping as the G-code generator (origin mirrors, swap_xy exchanges the axes)."""
    if origin in ("br", "tr"):
        x = width - x
    if origin in ("tl", "tr"):
        y = height - y
    if swap_xy:
        x, y = y, x
    return x, y


def machine_to_picture(x: float, y: float, width: float, height: float, origin: str = "bl",
                       swap_xy: bool = False) -> tuple[float, float]:
    """The other way round: machine coordinates to the Laserwerk picture (front left = 0/0)."""
    if swap_xy:
        x, y = y, x
    if origin in ("br", "tr"):
        x = width - x
    if origin in ("tl", "tr"):
        y = height - y
    return x, y


def scan_field_target(k: int, profile, cam_offset=(0.0, 0.0), field: dict | None = None) -> tuple[float, float]:
    """Where the head must stand (machine coordinates) so the head camera looks at the middle of field k
    (review M7). The camera offset (image centre relative to the laser spot, HeadCalibration.offset) is
    measured on the bed picture, so it is taken off there, before the zero corner and swap_xy."""
    cx, cy = scan_field_center(k, field)
    ox, oy = (float(cam_offset[0]), float(cam_offset[1])) if cam_offset else (0.0, 0.0)
    return picture_to_machine(cx - ox, cy - oy, float(profile.width), float(profile.height),
                              getattr(profile, "origin", "bl"), bool(getattr(profile, "swap_xy", False)))


def scan_offset_test(speeds=SCAN_SPEEDS, x: float = SCAN_FIELD["x"], y: float = SCAN_FIELD["y"],
                     width: float = SCAN_FIELD["width"], height: float = SCAN_FIELD["height"],
                     gap: float = SCAN_FIELD["gap"], interval: float = 0.5, power: float = 20.0):
    """Test pattern: one bidirectional fill field per speed, stacked in Y, labelled.
    Laser on only here; the caller starts it the normal way (all job checks) and with
    scan offset switched off (device_for_scan_test), so the fields show the raw shift."""
    from .document import Document, Layer
    from .tools12 import TEST_LAYER0, _rect, _text
    doc = Document()
    speeds = [float(v) for v in speeds]
    text_idx = TEST_LAYER0 + len(speeds)
    for k, v in enumerate(speeds):
        idx = TEST_LAYER0 + k
        doc.layers[idx] = Layer(idx, mode="fill", action="engrave", auto_values=False, speed=v,
                                max_power=power, interval=float(interval), bidirectional=True,
                                name=f"Scan {v:g}")
        cy = y + k * (height + gap) + height / 2
        doc.add(_rect(x + width / 2, cy, width, height, idx))
        doc.add(_text(f"{v:g}", x + width + 3.0, cy, 2.0, text_idx, "left"))
    label_speed = min([3000.0] + [max(speeds)] if speeds else [3000.0])   # never faster than this laser can go
    doc.layers[text_idx] = Layer(text_idx, mode="line", action="score", auto_values=False, speed=label_speed,
                                 max_power=power * 0.6, name="Text")
    doc.scan_speeds = speeds
    return doc


def device_for_scan_test(profile):
    """Copy of the profile with scan offset off (the test must burn the raw shift)."""
    import copy
    p = copy.deepcopy(profile)
    p.scan_offset_enabled = False
    return p


def scan_offsets_from_measurements(measured) -> list[list[float]]:
    """measured: [(speed mm/min, shift mm)], shift = how far the lines burnt right-to-left lie
    to the right (+X) of the left-to-right lines. Gives scan_offsets rows
    [speed, line shift, initial offset] that move the return lines back."""
    rows = []
    for v, d in sorted((float(a), float(b)) for a, b in measured):
        rows.append([v, round(-d, 4), 0.0])
    return rows


def apply_scan_offsets(profile, rows, enable: bool = True) -> None:
    profile.scan_offsets = [list(r) for r in rows]
    profile.scan_offset_enabled = bool(enable and rows)


def measure_scan_offset(img, mm_per_px: float, forward_rows: str = "even", threshold: float | None = None,
                        min_rows: int = 4) -> float | None:
    """Head camera picture of one field (lines horizontal, dark on light, picture not
    rotated): the mean shift of the odd lines against the even lines, counted from the
    bottom of the picture (front of the bed), in mm, from both line ends. The fill starts
    with a forward (left to right) line at the front, so forward_rows="even" fits a picture
    that shows the whole field; the result is "return lines minus forward lines" as
    scan_offsets_from_measurements expects."""
    import numpy as np
    g = _gray(img)
    t = threshold if threshold is not None else (g.min() + g.max()) / 2
    dark = g < t
    rows = dark.any(axis=1)
    runs, y = [], 0
    h = len(rows)
    while y < h:
        if rows[y]:
            y0 = y
            while y < h and rows[y]:
                y += 1
            runs.append((y0, y))
        y += 1
    ends = []
    for y0, y1 in runs:
        cols = np.nonzero(dark[y0:y1].any(axis=0))[0]
        if len(cols):
            ends.append((float(cols[0]), float(cols[-1])))
    ends.reverse()                      # from the bottom of the picture
    if len(ends) < min_rows:
        return None
    even = np.array(ends[0::2])
    odd = np.array(ends[1::2])
    d = ((odd[:, 0].mean() - even[:, 0].mean()) + (odd[:, 1].mean() - even[:, 1].mean())) / 2 * mm_per_px
    return float(d if forward_rows == "even" else -d)


# ===================================================================== firmware (S5)
@dataclass
class FirmwareWrite:
    backup_path: str
    written: list[int]
    verified: bool
    changes: list[tuple[int, str, str, str]]


def settings_backup_text(settings: dict) -> str:
    head = f"; AxolBeam: Sicherung aller GRBL-Einstellungen ($$), {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
    return head + "".join(f"${int(k)}={settings[k]}\n" for k in sorted(settings, key=int))


FIRMWARE_ALLOWED = (110, 111, 120, 121, 130, 131)    # what the wizard may write (speeds, accel, travel)


def plain_number(v) -> str:
    """A value as GRBL reads it: plain decimal, no exponent, no lost digits (1600.125, 1000000)."""
    from decimal import Decimal
    f = float(v)
    if not math.isfinite(f):
        raise ValueError(f"Wert {v!r} ist keine endliche Zahl")
    s = format(Decimal(repr(f)), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def firmware_changes(current: dict, wanted: dict) -> list[tuple[int, str, str, str]]:
    """List (number, old, new, name) of the values that would really change (for the question)."""
    out = []
    for k, v in sorted(wanted.items(), key=lambda kv: int(kv[0])):
        k = int(k)
        old = current.get(k, current.get(str(k)))
        new = plain_number(v)
        try:
            same = old is not None and abs(float(old) - float(v)) < 1e-9
        except (TypeError, ValueError):
            same = False
        if not same:
            out.append((k, "" if old is None else str(old), new, SETTING_NAMES.get(k, "")))
    return out


def plan_firmware(driver, wanted: dict, *, allow_other: bool = False):
    """The changes old -> new the wizard wants to write (grbl/firmware.py), to be shown and approved. Only the
    numbers in FIRMWARE_ALLOWED (with values > 0) unless allow_other=True; never nan/inf."""
    for k, v in wanted.items():
        k = int(k)
        if k not in FIRMWARE_ALLOWED and not allow_other:
            raise ValueError(f"${k} ({SETTING_NAMES.get(k, 'unbekannt')}) schreibt der Assistent nicht. "
                             f"Erlaubt sind {', '.join(f'${n}' for n in FIRMWARE_ALLOWED)}.")
        f = float(v)
        if not math.isfinite(f) or (k in FIRMWARE_ALLOWED and f <= 0):
            raise ValueError(f"${k}={v} ist ungültig, nichts geschrieben")
    return driver.plan_firmware({int(k): plain_number(v) for k, v in wanted.items()})


def write_firmware(driver, plan, backup_dir: str) -> FirmwareWrite:
    """The only place of the wizard that writes $N= (S5): a plan the user has approved. First all $$ as they were
    shown go to a backup file in backup_dir; the driver writes, reads back and raises unless all of it is there."""
    if not plan.approved:
        raise PermissionError("Firmware wird nur nach ausdrücklicher Zustimmung geschrieben")
    from .fileio import write_new
    changes = [(k, old, new, SETTING_NAMES.get(k, "")) for k, old, new in plan.changes]
    os.makedirs(backup_dir, exist_ok=True)
    path = os.path.join(backup_dir, f"grbl_backup_{time.strftime('%Y%m%d-%H%M%S')}.txt")
    path = write_new(path, settings_backup_text(plan.before))
    if not changes:
        return FirmwareWrite(path, [], True, [])
    return FirmwareWrite(path, driver.write_firmware(plan), True, changes)
