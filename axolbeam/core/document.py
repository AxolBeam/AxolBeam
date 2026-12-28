"""Document model: shapes on colour layers ("Cuts / Layers"), like the workflow
the user knows. Coordinates in mm, origin front-left, Y up (machine coords).

Speeds are stored in mm/min (GRBL feed units). Power in percent of $30.
"""
from __future__ import annotations

import json
import math
import os
import uuid
from dataclasses import asdict, dataclass, field

Point = tuple[float, float]
Polyline = list[Point]

# 30 layer colours, index 00..29. Common colour sequence for laser layer
# palettes (black, blue, red, green, ...); own values.
PALETTE = [
    "#000000", "#0000ff", "#ff0000", "#00e000", "#d0d000", "#ff8000", "#00e0e0", "#ff00ff",
    "#b4b4b4", "#0000a0", "#a00000", "#00a000", "#a0a000", "#c08000", "#00a0ff", "#a000a0",
    "#808080", "#7d87b9", "#bb7784", "#4a6fe3", "#d33f6a", "#8cd78c", "#f0b98d", "#f6c4e1",
    "#fa9ed4", "#500a78", "#b45a00", "#004754", "#86fa88", "#ffdb66",
]


TOOL_LAYERS = {30: ("T1", "#ff9900"), 31: ("T2", "#22aa88")}

MODES = ("line", "fill", "offset", "image")
MODE_LABELS = {"line": "Line", "fill": "Fill", "offset": "Offset Fill", "image": "Image"}


@dataclass
class Layer:
    index: int
    name: str = ""
    mode: str = "line"
    speed: float = 6000.0
    min_power: float = 0.0
    max_power: float = 20.0
    passes: int = 1
    output: bool = True
    show: bool = True
    interval: float = 0.1       # fill line spacing, mm
    bidirectional: bool = True
    overscan: float = 2.5       # %: run-out in mm = speed (mm/s) * overscan / 100
    angle: float = 0.0          # fill scan angle (0 = horizontal)
    priority: int | None = None
    kerf: float = 0.0
    overcut: float = 0.0
    tabs: bool = False
    tab_size: float = 0.5
    tab_count: int = 1
    tab_spacing: float = 50.0
    tab_manual: bool = False
    tab_skip_inner: bool = False
    action: str = "score"
    auto_values: bool = False
    estimated: str = ""

    constant_power: bool = False
    air: bool = True
    z_offset: float = 0.0
    z_step: float = 0.0
    perforation: bool = False
    perf_cut: float = 0.1          # mm burnt
    perf_skip: float = 0.1         # mm skipped
    tab_power: float = 0.0         # % of the layer power across a tab (0 = laser off)
    tab_max: int = 0               # Limit Max Tabs (0 = no limit)
    start_pause: float = 0.0       # ms at the start of each shape
    end_pause: float = 0.0         # ms at the end of each shape
    start_through: bool = False    # Cut Through: laser stays on during the start pause
    end_through: bool = False
    pause_power: float = 0.0       # % during a cut-through pause
    lead_in: bool = False
    lead_out: bool = False
    lead_style: str = "arc"
    lead_angle: float = 0.0
    lead_length: float = 0.0

    crosshatch: bool = False
    angle_increment: float = 0.0
    fill_group: str = "all"
    ramp_length: float = 0.0
    ramp_outer: bool = False
    flood_fill: bool = False
    image_mode: str = "stucki"
    negative: bool = False
    dot_width: float = 0.0         # mm, Dot Width Correction
    pass_through: bool = False
    cells_per_inch: float = 20.0   # Halftone
    halftone_angle: float = 45.0
    sublayers: list = field(default_factory=list)   # further settings run after this one (dicts of Layer fields)
    sub_name: str = ""
    sub_output: bool = True
    material_link: str = ""        # key of a Material Library entry the values follow ("" = none)
    material_applied: dict | None = None   # library values as last applied (a hand change unlinks)

    def values_key(self) -> str:
        """Speed, power and passes as one text: tells whether the estimated values are still the ones in use."""
        return f"{self.speed:g}/{self.max_power:g}/{self.passes}"

    def settings_list(self) -> list["Layer"]:
        """This layer followed by its sub-layers (each a full Layer with the same index)."""
        out = [self]
        known = Layer.__dataclass_fields__
        for d in self.sublayers or []:
            d = {k: v for k, v in d.items() if k in known and k not in ("index", "sublayers")}
            out.append(Layer(self.index, **d))
        return out

    @property
    def is_tool(self) -> bool:
        return self.index in TOOL_LAYERS

    @property
    def color(self) -> str:
        if self.index in TOOL_LAYERS:
            return TOOL_LAYERS[self.index][1]
        return PALETTE[self.index % len(PALETTE)]

    @property
    def label(self) -> str:
        if self.index in TOOL_LAYERS:
            return TOOL_LAYERS[self.index][0]
        return f"C{self.index:02d}"


@dataclass
class Shape:
    kind: str                         # rect, ellipse, path, text, bitmap
    layer: int = 0
    xform: tuple = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)  # a b c d e f: x' = a x + c y + e
    params: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    groups: list = field(default_factory=list)   # group ids, outermost first (Ctrl+G nests)

    # -------------------------------------------------------------- geometry
    def local_polylines(self, tol: float = 0.05) -> list[tuple[Polyline, bool]]:
        k, p = self.kind, self.params
        if k == "rect":
            w, h = p["w"], p["h"]
            if p.get("cr", 0):
                from .curves import flatten, rect_subpath
                return [flatten(rect_subpath(w, h, p["cr"]), tol)]
            pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
            return [(pts, True)]
        if k == "ellipse":
            rx, ry = p["rx"], p["ry"]
            r = max(rx, ry, 0.01)
            n = max(24, int(math.ceil(math.pi / math.acos(max(-1.0, 1 - tol / r)))))
            pts = [(rx * math.cos(2 * math.pi * i / n), ry * math.sin(2 * math.pi * i / n)) for i in range(n)]
            return [(pts, True)]
        if k == "path":
            from .curves import flatten
            return [flatten(sp, tol) for sp in p["subpaths"]]
        if k == "text":
            from .textpath import shape_params, text_polylines
            return text_polylines(p.get("text", ""), p.get("font", "Arial"), p.get("height", 5.0), tol, shape_params(p))
        return []

    def local_subpaths(self) -> list[dict] | None:
        """Curve form (lines and cubic Béziers) of rect, ellipse and path shapes,
        in the shape's own coordinates; None for text and bitmaps."""
        from .curves import ellipse_subpath, rect_subpath
        k, p = self.kind, self.params
        if k == "rect":
            return [rect_subpath(p["w"], p["h"], p.get("cr", 0.0))]
        if k == "ellipse":
            return [ellipse_subpath(p["rx"], p["ry"])]
        if k == "path":
            return list(p["subpaths"])
        return None

    def polylines(self, tol: float = 0.05) -> list[tuple[Polyline, bool]]:
        a, b, c, d, e, f = self.xform
        return [([(a * x + c * y + e, b * x + d * y + f) for x, y in pts], closed)
                for pts, closed in self.local_polylines(tol)]

    def bounds(self) -> tuple[float, float, float, float] | None:
        xs, ys = [], []
        if self.kind == "bitmap":
            w, h = self.params["w"], self.params["h"]
            corners = [(-w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2), (w / 2, -h / 2)]
            a, b, c, d, e, f = self.xform
            for x, y in corners:
                xs.append(a * x + c * y + e)
                ys.append(b * x + d * y + f)
        elif self.kind == "ellipse":
            # exact: an affine image of an ellipse has half extents |(a rx, c ry)|, |(b rx, d ry)|
            a, b, c, d, e, f = self.xform
            rx, ry = self.params["rx"], self.params["ry"]
            hw, hh = math.hypot(a * rx, c * ry), math.hypot(b * rx, d * ry)
            return e - hw, f - hh, e + hw, f + hh
        elif self.kind in ("rect", "path"):
            from .curves import subpath_bounds
            for sp in self.local_subpaths():
                bb = subpath_bounds(sp, self.xform)
                if bb:
                    xs += [bb[0], bb[2]]
                    ys += [bb[1], bb[3]]
        else:
            for pts, _ in self.polylines(0.01):
                for x, y in pts:
                    xs.append(x)
                    ys.append(y)
        if not xs:
            return None
        return min(xs), min(ys), max(xs), max(ys)

    def translate(self, dx: float, dy: float) -> None:
        a, b, c, d, e, f = self.xform
        self.xform = (a, b, c, d, e + dx, f + dy)

    def scale_about(self, sx: float, sy: float, cx: float, cy: float) -> None:
        a, b, c, d, e, f = self.xform
        self.xform = (a * sx, b * sy, c * sx, d * sy, cx + (e - cx) * sx, cy + (f - cy) * sy)

    def rotate_about(self, deg: float, cx: float, cy: float) -> None:
        r = math.radians(deg)
        co, si = math.cos(r), math.sin(r)
        a, b, c, d, e, f = self.xform
        e2, f2 = e - cx, f - cy
        self.xform = (co * a - si * b, si * a + co * b, co * c - si * d, si * c + co * d,
                      cx + co * e2 - si * f2, cy + si * e2 + co * f2)


ACTION_MODE = {"cut": "line", "score": "line", "engrave": "fill", "offset_fill": "offset", "image": "image"}


def overscan_mm(layer) -> float:
    """Overscanning in mm: speed in mm/s times the percentage."""
    return max(0.0, layer.speed / 60.0 * layer.overscan / 100.0)


def infer_action(mode: str, max_power: float) -> str:
    ""
    if mode == "fill":
        return "engrave"
    if mode == "image":
        return "image"
    if mode == "offset":
        return "offset_fill"
    return "cut" if max_power >= 90 else "score"


def make_own(shapes) -> None:
    """Shapes that come from elsewhere get ids and groups of their own, before they stand next to others: the same file
    imported twice gave two shapes with one id, and marking one of them burnt both. A text stays on its path."""
    ids, groups = {}, {}
    for s in shapes:
        old, s.id = s.id, uuid.uuid4().hex[:10]
        ids[old] = s.id
        s.groups = [groups.setdefault(g, uuid.uuid4().hex[:8]) for g in s.groups]
    from .textpath import remap_path_refs
    remap_path_refs(shapes, ids)


def _one_id_each(shapes) -> list:
    """A stored project may hold two shapes with one id (written before make_own): the later one gets its own.
    Not where a text follows that id: nobody knows any more which of the two is its path, so both stay as they
    are (id_unclear says so)."""
    linked = {s.params.get("path_ref") for s in shapes if s.kind == "text"}
    seen = set()
    for s in shapes:
        if s.id in seen and s.id not in linked:
            s.id = uuid.uuid4().hex[:10]
        seen.add(s.id)
    return shapes


def id_unclear(shapes) -> bool:
    """Two shapes still share one id: marked, moved and burnt as one."""
    return len({s.id for s in shapes}) < len(shapes)


@dataclass
class Document:
    width: float = 443.0
    height: float = 397.0
    layers: dict[int, Layer] = field(default_factory=dict)
    shapes: list[Shape] = field(default_factory=list)
    thickness: float = 3.0      # plate thickness in mm (calliper)
    material: str = ""          # material of the plate (name from the Material Library), "" = not chosen
    thickness_set: bool = False # the user has entered/confirmed thickness and material for this project
    notes: str = ""             # project notes (Notes in .lbrn2)
    notes_show: bool = False    # show the notes when the file is opened
    guides: list = field(default_factory=list)   # ("h"|"v", mm) helper lines, never lasered
    # Pages: the shapes of the other pages (the current page is self.shapes); names of all pages
    pages: list = field(default_factory=list)    # [{"name": str, "shapes": [shape dicts]}], one per page
    page: int = 0                                # index of the current page in pages
    vartext: dict = field(default_factory=dict)  # Variable Text window state (Current, Start, End, CSV ...)

    regmarks: list[Point] = field(default_factory=list)  # nominal workspace coordinates, in mm
    workpiece: dict = field(default_factory=dict)  # drawing placement of this page, never a live alignment

    layer_defaults = {}         # class level: last settings per colour index ("Make Default")

    def layer(self, index: int) -> Layer:
        if index not in self.layers:
            l = Layer(index)
            known = Layer.__dataclass_fields__
            d = Document.layer_defaults.get(index, {})
            if d.get("mode") == "image":        # picture values are no start for drawn or imported shapes:
                d = {}                          # an outline would come out as a solid area (pictures set Image themselves)
            for k, v in d.items():
                if k in known and k != "index":
                    setattr(l, k, v)
            self.layers[index] = l
        return self.layers[index]

    def used_layers(self) -> list[Layer]:
        used = {s.layer for s in self.shapes}
        for i in used:
            self.layer(i)
        return sorted((self.layers[i] for i in used),
                      key=lambda l: (l.priority if l.priority is not None else l.index, l.index))

    def add(self, shape: Shape) -> Shape:
        self.layer(shape.layer)
        self.shapes.append(shape)
        return shape

    def bounds(self, shapes=None):
        bs = [b for b in ((s.bounds()) for s in (shapes or self.shapes)) if b]
        if not bs:
            return None
        return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))

    # ------------------------------------------------------------ pages
    def _page_list(self):
        if not self.pages:
            self.pages = [{"name": "Page 1", "shapes": []}]
            self.page = 0
        return self.pages

    def _shape_dicts(self, shapes):
        return [asdict(s) for s in shapes]

    @staticmethod
    def _shapes_from(dicts):
        out = []
        for s in dicts:
            s = dict(s)
            s["xform"] = tuple(s["xform"])
            s["params"] = dict(s.get("params") or {})       # never the ones of the library or page it comes from
            out.append(Shape(**{k: v for k, v in s.items() if k in Shape.__dataclass_fields__}))
        return _one_id_each(out)

    def switch_page(self, i: int) -> None:
        pages = self._page_list()
        if not 0 <= i < len(pages) or i == self.page:
            return
        pages[self.page]["shapes"] = self._shape_dicts(self.shapes)
        pages[self.page].update(self._registration())
        self.page = i
        self._load_registration(pages[i])
        pages[i].pop("workpiece", None)
        pages[i].pop("regmarks", None)
        self.shapes[:] = self._shapes_from(pages[i]["shapes"])
        pages[i]["shapes"] = []

    def add_page(self, name: str | None = None, copy_current: bool = False) -> int:
        pages = self._page_list()
        shapes = []
        if copy_current:
            import uuid
            shapes = self._shape_dicts(self.shapes)
            for s in shapes:
                s["id"] = uuid.uuid4().hex[:12]
        pages.append({"name": name or f"Page {len(pages) + 1}", "shapes": shapes})
        return len(pages) - 1

    def remove_page(self, i: int) -> None:
        pages = self._page_list()
        if len(pages) <= 1:
            raise ValueError("Die letzte Seite kann nicht gelöscht werden")
        if i == self.page:
            j = i - 1 if i > 0 else 1
            self.switch_page(j)
        del pages[i]
        if self.page > i:
            self.page -= 1

    def page_names(self) -> list[str]:
        return [p["name"] for p in self._page_list()]

    # ------------------------------------------------------------ file io
    def _registration(self):
        if not self.regmarks and not self.workpiece:
            return {}
        return {"regmarks": [list(p) for p in self.regmarks],
                **({"workpiece": self.workpiece} if self.workpiece else {})}

    def _load_registration(self, data):
        # Keep a damaged registration distinguishable from a new, unmarked drawing.
        self.regmarks = []
        self.workpiece = {"version": -1} if data.get("regmarks") or "workpiece" in data else {}
        try:
            marks = [(float(x), float(y)) for x, y in data.get("regmarks", [])]
        except (ValueError, TypeError, OverflowError):
            return
        if not 1 <= len(marks) <= 6 or not all(math.isfinite(v) for p in marks for v in p):
            return
        self.regmarks = marks
        # A malformed new record must not be interpreted as a legacy project.
        if "workpiece" not in data:
            self.workpiece = {}
        else:
            from .workpiece import load_placement
            self.workpiece = load_placement(data["workpiece"], marks)

    def to_json(self) -> str:
        return json.dumps({
            "format": "axolbeam", "version": 1, "width": self.width, "height": self.height,
            "thickness": self.thickness, "material": self.material, "thickness_set": self.thickness_set,
            "notes": self.notes, "notes_show": self.notes_show,
            "guides": [list(g) for g in getattr(self, "guides", [])],
            "pages": [{"name": p["name"], "shapes": p["shapes"] if i != self.page else [],
                       **{k: p[k] for k in ("regmarks", "workpiece") if i != self.page and k in p}}
                      for i, p in enumerate(self.pages)] if len(self.pages) > 1 else [],
            "page": self.page if len(self.pages) > 1 else 0,
            "layers": [asdict(l) for l in self.layers.values()],
            "shapes": [asdict(s) for s in self.shapes],
            **({"vartext": self.vartext} if getattr(self, "vartext", None) else {}),
            **self._registration(),
        }, indent=1)

    @classmethod
    def from_json(cls, text: str) -> "Document":
        d = json.loads(text)
        doc = cls(d.get("width", 443.0), d.get("height", 397.0))
        doc.thickness = float(d.get("thickness", 3.0))
        doc.material = str(d.get("material", "") or "")
        doc.thickness_set = bool(d.get("thickness_set", False))
        doc.notes = str(d.get("notes", ""))
        doc.notes_show = bool(d.get("notes_show", False))
        doc.guides = [(str(k), float(v)) for k, v in d.get("guides", []) if k in ("h", "v")]
        doc.pages = [{"name": str(p.get("name", f"Page {i + 1}")), "shapes": list(p.get("shapes", [])),
                      **{k: p[k] for k in ("regmarks", "workpiece") if k in p}}
                     for i, p in enumerate(d.get("pages", []))]
        doc.page = int(d.get("page", 0)) if doc.pages else 0
        doc.vartext = d.get("vartext") if isinstance(d.get("vartext"), dict) else {}
        doc._load_registration(d)
        for i, page in enumerate(doc.pages):
            if i != doc.page and "workpiece" in page:
                saved = cls()
                saved._load_registration(page)
                page.pop("workpiece")
                page.update(saved._registration())
        if doc.pages and 0 <= doc.page < len(doc.pages):
            for key in ("workpiece", "regmarks"):
                doc.pages[doc.page].pop(key, None)
        for l in d.get("layers", []):
            known = Layer.__dataclass_fields__
            if l.get("action") in (None, "auto", "", "ignore"):
                l["action"] = infer_action(l.get("mode", "line"), l.get("max_power", 20.0))
            doc.layers[l["index"]] = Layer(**{k: v for k, v in l.items() if k in known})
        for s in d.get("shapes", []):
            s["xform"] = tuple(s["xform"])
            s = {k: v for k, v in s.items() if k in Shape.__dataclass_fields__}
            doc.shapes.append(Shape(**s))
        _one_id_each(doc.shapes)
        # older files: tabs set by hand counted even with the layer's Tabs switch off. Today the
        # switch rules (off = no tabs, and switching off removes them), so such a file comes from
        # before: switch Tabs on for that layer with hand tabs only, and say so
        old = sorted({s.layer for s in doc.shapes if s.params.get("tabs") and not doc.layer(s.layer).tabs})
        for i in old:
            l = doc.layers[i]
            l.tabs, l.tab_count, l.tab_spacing = True, 0, 0.0
        if old:
            doc.import_notes = ["Brücken von Hand auf Ebene " + ", ".join(f"C{i:02d}" for i in old) +
                                " (ältere Datei): Schalter Tabs eingeschaltet, nur die von Hand gesetzten Brücken"]
        return doc

    def save(self, path: str) -> None:
        low = path.lower()
        from .formats import BY_SUFFIX
        fmt = BY_SUFFIX.get(os.path.splitext(low)[1])
        if fmt and fmt.write is not None:
            fmt.write(self, path)
            return
        if low.endswith(".lwpkg"):
            from .formats import save_package
            save_package(self, path)
            return
        if low.endswith(".lbrn2"):
            from .export import save_lbrn2
            save_lbrn2(self, path)
            return
        from .fileio import write_text
        write_text(path, self.to_json())

    @classmethod
    def load(cls, path: str) -> "Document":
        if path.lower().endswith((".lbrn2", ".lbrn")):
            from .lbrn import load_lbrn
            return load_lbrn(path)
        from .formats import load_any
        imported = load_any(path)
        if imported is not None:
            return imported
        from .imageio import is_image, load_image
        if is_image(path):
            return load_image(path)
        with open(path, encoding="utf-8") as f:
            return cls.from_json(f.read())
