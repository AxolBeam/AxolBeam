""
from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field, fields

from .document import Layer

# layer values a library entry carries (not index, colour, output/show or the link itself)
VALUE_FIELDS = tuple(f.name for f in fields(Layer) if f.name not in ("index", "output", "show", "name",
                                                                       "material_link", "material_applied", "sublayers"))


@dataclass
class LibEntry:
    material: str
    thickness: float | None          # None: no thickness (engraving)
    desc: str
    values: dict = field(default_factory=dict)
    no_thick_title: str = ""
    device: str = ""

    @property
    def key(self) -> str:
        t = "-" if self.thickness is None else f"{self.thickness:.2f}"
        k = f"{self.material}|{t}|{self.desc}"
        return f"{k}|@{self.device}" if self.device else k

    def thick_text(self) -> str:
        return (self.no_thick_title or "–") if self.thickness is None else f"{self.thickness:g} mm"

    def title(self) -> str:
        t = (f"{self.no_thick_title} – " if self.no_thick_title else "") if self.thickness is None \
            else f"{self.thickness:g} mm – "
        return f"{t}{self.desc}"


def layer_values(layer: Layer) -> dict:
    d = asdict(layer)
    return {k: d[k] for k in VALUE_FIELDS if k in d}


def apply_values(layer: Layer, values: dict) -> None:
    for k, v in values.items():
        if k in VALUE_FIELDS and hasattr(layer, k):
            setattr(layer, k, v)


class MaterialLibrary:
    def __init__(self, path: str | None = None):
        self.path = path
        self.entries: list[LibEntry] = []
        self.modified = False

    # ------------------------------------------------------------ edit
    def add(self, e: LibEntry) -> LibEntry:
        self.entries.append(e)
        self.modified = True
        return e

    def remove(self, e: LibEntry) -> None:
        self.entries.remove(e)
        self.modified = True

    def from_layer(self, layer: Layer, material: str, thickness: float | None, desc: str) -> LibEntry:
        return self.add(LibEntry(material, thickness, desc or layer.name or "Eintrag", layer_values(layer)))

    def find(self, key: str) -> LibEntry | None:
        return next((e for e in self.entries if e.key == key), None)

    def materials(self) -> list[str]:
        out = []
        for e in self.entries:
            if e.material not in out:
                out.append(e.material)
        return out

    def by_material(self, material: str) -> list[LibEntry]:
        return sorted((e for e in self.entries if e.material == material),
                      key=lambda e: (e.thickness is None, e.thickness or 0.0, e.desc))

    def for_thickness(self, material: str, thickness: float, tol: float = 0.25) -> list[LibEntry]:
        return [e for e in self.by_material(material) if e.thickness is not None and abs(e.thickness - thickness) <= tol]

    # ------------------------------------------------------------ links
    def assign(self, layer: Layer, e: LibEntry, link: bool = False) -> None:
        apply_values(layer, e.values)
        layer.auto_values = False
        layer.material_link = e.key if link else ""

    def refresh_links(self, layers) -> int:
        """Linked layers take the current entry values; returns how many changed."""
        n = 0
        self.unlinked = []
        for l in layers:
            key = getattr(l, "material_link", "")
            if not key:
                continue
            e = self.find(key)
            if e is None:
                continue
            cur = layer_values(l)
            applied = getattr(l, "material_applied", None)
            if applied and any(k in cur and cur[k] != v for k, v in applied.items()):
                # changed by hand since the library values were applied: the hand values win,
                # the link is released and reported (never burn silently with other values)
                l.material_link = ""
                l.material_applied = None
                self.unlinked.append(getattr(l, "name", "") or f"C{getattr(l, 'index', '')}")
                continue
            if cur != {**cur, **e.values}:
                apply_values(l, e.values)
                n += 1
            l.material_applied = {k: v for k, v in layer_values(l).items() if k in e.values}
        return n

    # ------------------------------------------------------------ files
    def save(self, path: str | None = None) -> None:
        path = path or self.path
        if not path:
            raise ValueError("Kein Dateiname")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": "laserwerk-material-library", "version": 1,
                       "entries": [asdict(e) for e in self.entries]}, f, ensure_ascii=False, indent=1)
        self.path = path
        self.modified = False

    @classmethod
    def load(cls, path: str) -> "MaterialLibrary":
        if path.lower().endswith(".clb"):
            lib = cls()
            lib.import_clb(path)
            lib.path = None
            lib.modified = False
            return lib
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            lib = cls(path)
            for e in d.get("entries", []):
                lib.entries.append(LibEntry(e["material"], e.get("thickness"), e.get("desc", ""), e.get("values", {}),
                                            e.get("no_thick_title", "") or "",
                                            e.get("device", "") or ""))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise ValueError(f"Bibliothek nicht lesbar: {e}") from e
        return lib

    def add_cut_table(self, rules, material: str = "Sperrholz") -> tuple[int, int]:
        """M-22: the cutting table by plate thickness (Phase 5, Rules.cut_table) as library entries,
        one per thickness ("Schneiden"). An entry of the same key is updated, never doubled.
        Returns (added or changed, already identical)."""
        from .document import ACTION_MODE
        added = same = 0
        for t in sorted(rules.cut_table):
            speed, power, passes = rules.cut_table[t]
            tested = any(abs(t - x) < 1e-6 for x in rules.tested)
            lay = Layer(index=0, name="Schneiden", action="cut", mode=ACTION_MODE.get("cut", "line"),
                        speed=float(speed), max_power=float(power), passes=int(passes), auto_values=False)
            new = LibEntry(material, float(t), "Schneiden (getestet)" if tested else "Schneiden (geschätzt)",
                           layer_values(lay))
            old = next((e for e in self.entries if e.material == material and e.thickness is not None
                        and abs(e.thickness - t) < 1e-6 and e.desc.startswith("Schneiden (")), None)
            if old is not None:
                if old.values == new.values and old.desc == new.desc:
                    same += 1
                    continue
                old.values, old.desc = new.values, new.desc
                self.modified = True
            else:
                self.add(new)
            added += 1
        return added, same

    def import_clb(self, path: str) -> int:
        ""
        from .lbrn import layer_from_cut_setting
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as e:
            raise ValueError(f"Keine lesbare Materialbibliothek: {e}") from e
        n = 0
        self.import_skipped = 0
        for mat in root.findall("Material"):
            name = mat.get("name", "Material")
            for ent in mat.findall("Entry"):
                cs = ent.find("CutSetting")
                if cs is None:
                    cs = ent.find("CutSetting_Img")
                if cs is None:
                    continue
                l = layer_from_cut_setting(cs)
                try:
                    t = float(ent.get("Thickness", ""))
                    t = None if t < 0 else t
                except ValueError:
                    t = None
                vals = layer_values(l)
                for k in ("speed", "max_power", "min_power", "interval"):   # mm/s * 60 gives 799.998
                    if isinstance(vals.get(k), float):
                        vals[k] = round(vals[k], 3 if k == "interval" else 2)
                new = LibEntry(name, t, ent.get("Desc", "") or l.name, vals, ent.get("NoThickTitle", "") or "")
                old = self.find(new.key)
                if old is not None:          # the same entry again: update it, never a second copy
                    if old.values == new.values and old.no_thick_title == new.no_thick_title:
                        self.import_skipped += 1
                        continue
                    old.values, old.no_thick_title = new.values, new.no_thick_title
                else:
                    self.entries.append(new)
                n += 1
        self.modified = self.modified or n > 0
        return n


def default_path() -> str:
    base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "material_library.lwlib")
