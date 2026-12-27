""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace

from .document import Layer

ACTIONS = ["cut", "score", "engrave", "offset_fill", "image"]
ACTION_LABELS = {"cut": "Schneiden", "score": "Linie (Gravur)", "engrave": "Fläche (gravieren)",
                 "offset_fill": "Versatzfüllung (gravieren)", "image": "Bild"}


@dataclass
class FocusSettings:
    """Geometry of the Z needle (end switch that touches the work piece)."""
    lift: float = 5.0            # up after touching, before X/Y homing
    focus_offset: float = 1.5    # down again: laser focus on the surface (= Engrave macro)
    needle_margin: float = 0.5   # keep the needle tip at least this far above the material
    cut_factor: float = 0.5      # single-pass cut: focus at this fraction of the thickness

    @property
    def max_depth(self) -> float:
        """How far below surface focus the head may go before the needle would touch."""
        return max(0.0, self.lift - self.focus_offset - self.needle_margin)

    def sequence(self) -> list[str]:
        ""
        return ["$HZ", f"G91 G0 Z{self.lift:g}", "G4 P0.1", "$HX", "$HY",
                f"G91 G0 Z{-self.focus_offset:g}", "G90"]


def macro_extra(text: str, lift: float):
    """Recognize only the existing probe cycle. Never send or store pasted G-code."""
    import re
    from decimal import Decimal

    if not text.isascii() or len(text) > 4096:
        return None
    lines = [line.partition(";")[0].strip().upper() for line in text.splitlines()]
    steps = [line for line in lines if line]


    if len(steps) == 3 and steps[:2] == ["$HZ", "G91"] and re.fullmatch(r"G0?1 +Z0(?:[.]0+)?", steps[2]):
        return 0.0
    if len(steps) != 7 or steps[0] != "$HZ" or steps[3:5] != ["$HX", "$HY"] or steps[6] != "G90":
        return None
    num = r"([0-9]{1,3}(?:[.][0-9]{1,2})?)"
    rise = re.fullmatch(r"G91 *G0?0 *Z[+]?" + num, steps[1])
    fall = re.fullmatch(r"G91 *G0?0 *Z-" + num, steps[5])
    if not rise or not fall or not re.fullmatch(r"G4 *P0[.]10?", steps[2]):
        return None
    up, down = Decimal(rise[1]), Decimal(fall[1])
    if not 0 < up == Decimal(str(lift)) or down > up:
        return None
    return float(up - down)


def reference_from_plate(surface_z, thickness):
    """Machine Z of the focused bed. Only for a known, normal positive-up Z axis."""
    import math
    if not math.isfinite(surface_z) or not math.isfinite(thickness) or thickness < 0:
        raise ValueError("Invalid height")
    return surface_z - thickness


def profile_focus(device, rules):
    """Only a checked module-specific correction can replace the shared settings."""
    from dataclasses import replace
    import math
    cfg = getattr(device, "focus_setup", {}) or {}
    if not cfg:  # Existing profiles keep their original material rules.
        return rules
    if (cfg.get("method") != "probe" or cfg.get("axis") != "head" or cfg.get("verified") is not True
            or not cfg.get("module") or not device.enable_z or device.no_z_axis or device.reverse_z):
        return None
    lift, extra = cfg.get("lift"), cfg.get("extra")
    if not all(type(v) in (float, int) and math.isfinite(v) for v in (lift, extra)):
        return None
    if not 0 < lift <= rules.lift or not 0 <= extra <= lift:
        return None
    return replace(rules, lift=lift, focus_offset=round(lift-extra, 4))


@dataclass
class FixedFocus(FocusSettings):
    """Z reference without the probe needle (plan 9.24): the bed height is set once by
    hand (laser focus on the empty bed) and stored as machine Z. Focus on the plate
    surface = bed + plate thickness. Cutting never focuses below the bed."""
    bed_z: float = 0.0
    thickness: float = 3.0
    bed_margin: float = 0.2

    @property
    def max_depth(self) -> float:
        return max(0.0, self.thickness - self.bed_margin)

    def surface_z(self) -> float:
        return self.bed_z + self.thickness

    def approach(self, z_now: float) -> list[str]:
        """Relative move from the current machine Z to surface focus."""
        d = round(self.surface_z() - z_now, 3)
        return [f"G91 G0 Z{d:g}", "G90"] if abs(d) > 1e-6 else []


def plate(thickness: float) -> float:
    """The thickness every part of Laserwerk reckons with: hundredths of a millimetre. The field, the table of values and
    the probing round here and nowhere else, so that none of them takes 3.054 mm for another plate than the others."""
    return round(float(thickness), 2)


@dataclass
class Preset:
    speed: float           # mm/min
    power: float           # %
    passes: int = 1
    mode: str = "line"
    interval: float = 0.1


@dataclass
class Rules:
    """Material values: cutting by plate thickness, starting values for engraving,
    and the needle geometry. Which layer does what is set on the layer itself."""
    # cutting by plate thickness (mm): speed, power, passes. 3 mm is the user's tested value
    # (Schneiden 3 mm Sperrholz: 600 mm/min, 100 %, 1 pass); the others are starting points.
    cut_table: dict = field(default_factory=lambda: {2.0: (800.0, 100.0, 1), 3.0: (600.0, 100.0, 1),
                                                      4.0: (450.0, 100.0, 1), 5.0: (600.0, 100.0, 2),
                                                      6.0: (500.0, 100.0, 2), 8.0: (450.0, 100.0, 3)})
    tested: tuple = (3.0,)
    # engraving start values for a diode laser on wood: 6000 mm/min (= 100 mm/s), 30 %
    score: Preset = field(default_factory=lambda: Preset(6000.0, 30.0))
    engrave: Preset = field(default_factory=lambda: Preset(6000.0, 30.0, 1, "fill", 0.1))
    focus: FocusSettings = field(default_factory=FocusSettings)

    SAME_PLATE = 0.05       # mm: closer than a calliper tells two plates apart

    def cut_values(self, thickness: float) -> tuple[float, float, int, bool]:
        """(speed, power, passes, tested) for the thinnest table entry >= thickness. A plate measured a hair thicker
        than an entry is that entry: 3.004 mm burns like 3 mm, not like 4 mm."""
        thickness = plate(thickness)
        keys = sorted(self.cut_table)
        near = min(keys, key=lambda k: abs(k - thickness))
        if abs(near - thickness) <= self.SAME_PLATE + 1e-9:
            thickness = near
        k = next((k for k in keys if k >= thickness - 1e-6), keys[-1])
        sp, pw, n = self.cut_table[k]
        if thickness > keys[-1] + 1e-6:   # thicker than the table: more passes
            n = int(n * thickness / keys[-1] + 0.999)
        return sp, pw, int(n), any(abs(k - t) < 1e-6 for t in self.tested)

    # ------------------------------------------------------------------ io
    def to_dict(self) -> dict:
        return {"cut_table": {str(k): list(v) for k, v in self.cut_table.items()},
                "tested": list(self.tested), "score": asdict(self.score), "engrave": asdict(self.engrave),
                "focus": asdict(self.focus)}

    @classmethod
    def from_dict(cls, d: dict) -> "Rules":
        r = cls()
        if d.get("cut_table"):
            r.cut_table = {float(k): tuple(v) for k, v in d["cut_table"].items()}
        r.tested = tuple(d.get("tested", r.tested))
        if "score" in d:
            r.score = Preset(**d["score"])
        if "engrave" in d:
            r.engrave = Preset(**d["engrave"])
        if "focus" in d:
            r.focus = FocusSettings(**d["focus"])
        return r

    @classmethod
    def load(cls, path: str | None = None) -> "Rules":
        path = path or default_rules_path()
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return cls.from_dict(json.load(f))
        return cls()

    def save(self, path: str | None = None) -> None:
        path = path or default_rules_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=1)


def default_rules_path() -> str:
    base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
    return os.path.join(base, "rules.json")


def resolve(layer: Layer, thickness: float, rules: Rules) -> tuple[Layer, list[str]]:
    """Effective settings: the layer's own values, the mode follows its action;
    a cutting layer with auto_values takes speed/power/passes from the thickness table."""
    from .document import ACTION_MODE
    notes: list[str] = []
    layer = replace(layer, mode=ACTION_MODE.get(layer.action, layer.mode))
    if layer.action == "cut" and layer.auto_values:
        sp, pw, n, tested = rules.cut_values(thickness)
        if not tested:
            notes.append(f"{layer.label}: Schneidwerte für {thickness:g} mm sind geschätzt "
                         f"({sp:g} mm/min, {pw:g} %, {n}x). Bitte an einem Rest testen.")
        layer = replace(layer, speed=sp, max_power=pw, passes=n)
        layer.estimated = "" if tested else layer.values_key()
    elif layer.action == "cut" and layer.estimated and layer.estimated == layer.values_key():
        # taken over as own values (a new material) and never changed since: still nobody has tried them
        notes.append(f"{layer.label}: Schneidwerte sind geschätzt ({layer.speed:g} mm/min, {layer.max_power:g} %, "
                     f"{layer.passes}x). Bitte an einem Rest testen.")
    return layer, notes


def preset_for(action: str, rules: Rules, thickness: float = 3.0) -> Preset | None:
    """Starting values when a layer is switched to this action (cutting: the table row of the plate thickness)."""
    if action == "cut":
        sp, pw, n, _ = rules.cut_values(thickness)
        return Preset(sp, pw, n)
    return {"score": rules.score, "engrave": rules.engrave, "offset_fill": rules.engrave,
            "image": rules.engrave}.get(action)


def pass_depths(layer: Layer, thickness: float, focus: FocusSettings) -> tuple[list[float], list[str]]:
    """Focus depth below surface focus for every pass (0 = on the surface).
    Cutting layers: centre of the slice each pass removes; one pass = half the
    thickness, like the Cut 2/3/5 mm macros. Clamped to the needle limit."""
    n = max(1, layer.passes)
    if layer.action != "cut":
        return [0.0] * n, []
    if n == 1:
        want = [thickness * focus.cut_factor]
    else:
        want = [thickness * (2 * k + 1) / (2 * n) for k in range(n)]
    lim = focus.max_depth
    notes = []
    if max(want) > lim + 1e-9:
        notes.append(f"{layer.label}: Fokus bis {max(want):.2f} mm unter der Oberfläche wäre nötig, "
                     f"der Taststift erlaubt nur {lim:.2f} mm. Begrenzt.")
    return [round(min(d, lim), 3) for d in want], notes
