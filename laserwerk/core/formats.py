"""More file formats (stage 14.7).

Import: PDF and AI (vector part, via pypdf; AI files since CS are PDF inside), EPS (through
Ghostscript when it is installed), HPGL/PLT, G-code (the burnt geometry). Export: PDF and AI.
Project package: one file with the project, images embedded, text turned into paths.
Coordinates in Laserwerk: millimetres, Y up, origin bottom left."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType
import math
import os
import re
import shutil
import subprocess
import tempfile

from .document import PALETTE, Document, Shape

PT = 25.4 / 72.0
PREFS: dict = {}          # the Settings values, set by the window (svg_dpi, dxf_units, ...)


def _nearest(rgb) -> int:
    from .svg import nearest_layer
    if rgb is None:
        return 0
    return nearest_layer(tuple(int(round(c * 255)) for c in rgb[:3]) if max(rgb[:3]) <= 1.0 else rgb)


# ------------------------------------------------------------------ PDF / AI / EPS
def _ghostscript() -> str | None:
    for n in ("gswin64c", "gswin32c", "gs"):
        p = shutil.which(n)
        if p:
            return p
    for base in (r"C:\Program Files\gs", r"C:\Program Files (x86)\gs"):
        if os.path.isdir(base):
            for v in sorted(os.listdir(base), reverse=True):
                p = os.path.join(base, v, "bin", "gswin64c.exe")
                if os.path.exists(p):
                    return p
    return None


def eps_to_pdf(path: str) -> str:
    gs = _ghostscript()
    if not gs:
        raise RuntimeError("Für EPS wird Ghostscript gebraucht (nicht gefunden). Alternativ die Datei als PDF oder "
                           "SVG speichern.")
    out = os.path.join(tempfile.mkdtemp(prefix="lw_eps_"), "x.pdf")
    subprocess.run([gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-dEPSCrop", "-sDEVICE=pdfwrite",
                    f"-sOutputFile={out}", path], check=True, capture_output=True, timeout=120)
    return out


def load_pdf(path: str, page: int = 0) -> Document:
    """Vector paths of one page; strokes and fills become shapes on the nearest colour.
    Text that is still text in the PDF is not taken (noted); pictures are taken as bitmaps."""
    from .pdf_io import read_page
    return read_page(eps_to_pdf(path) if path.lower().endswith(".eps") else path, page)


def save_pdf(doc: Document, path: str) -> None:
    from .pdf_io import write_page
    write_page(doc, path)


# ------------------------------------------------------------------ HPGL / PLT
_HPGL_IGNORED = {"DF", "SP", "LT", "PW", "VS", "FS", "SI", "SR", "DI", "DR", "IW", "PG", "NR", "PT", "CA", "CS",
                 "SS", "SM", "SL", "TL", "XT", "YT", "ES", "OP", "OI", "OS", "OE", "OW", "OA", "OC", "OD", "OF", "OH",
                 "OT", "BP", "DS", "DC", "DP", "IM", "IV", "IN", "PS", "FT", "TD", "UC", "DT", "FP"}


def load_hpgl(path: str) -> Document:
    """HPGL: IN, SP (pen = colour), PU/PD/PA/PR with coordinate lists, CI circles, AA/AR arcs,
    EA/ER rectangles, IP/SC user units. Commands may follow each other without ';' (two letters
    start a new command). 40 plotter units per millimetre. Unsupported commands are listed in
    import_notes (never silently dropped)."""
    from .curves import arc_cubics
    with open(path, "rb") as fh:
        raw = fh.read().decode("latin-1", "replace")
    raw = re.sub(r"\x1b%[-0-9]*[A-Za-z]", " ", raw)           # PCL wrapper
    unsupported: dict[str, int] = {}
    n_lb = len(re.findall(r"LB[^\x03]*\x03", raw, re.I))
    raw = re.sub(r"LB[^\x03]*\x03", ";", raw, flags=re.I)       # labels (text) are not taken
    doc = Document()
    U = 1 / 40.0
    x = y = 0.0
    pen_down, relative, pen = False, False, 1
    ip = None                      # P1x, P1y, P2x, P2y in plotter units
    sc = None                      # xmin, xmax, ymin, ymax in user units
    paths: dict[int, list] = {}
    cur = None
    sc_note = False

    def scales():
        """mm = o + u * s for each axis (user units -> mm)."""
        if sc is None:
            return U, 0.0, U, 0.0
        p1x, p1y, p2x, p2y = ip if ip else (0.0, 0.0, 0.0, 0.0)
        xmin, xmax, ymin, ymax = sc
        if not ip:
            return U, 0.0, U, 0.0
        kx = (p2x - p1x) / (xmax - xmin) if xmax != xmin else 1.0
        ky = (p2y - p1y) / (ymax - ymin) if ymax != ymin else 1.0
        return kx * U, (p1x - xmin * kx) * U, ky * U, (p1y - ymin * ky) * U

    def flush():
        nonlocal cur
        if cur and cur["segs"]:
            end = cur["segs"][-1]
            ex, ey = (end[1], end[2]) if end[0] == "L" else (end[5], end[6])
            if math.dist(cur["start"], (ex, ey)) < 1e-6:
                cur["closed"] = True
            paths.setdefault(pen, []).append(cur)
        cur = None

    def layer_of(p):
        return max(0, p - 1) % 30

    for m in re.finditer(r"([A-Za-z]{2})([^A-Za-z;]*)", raw):
        op, args = m.group(1).upper(), m.group(2)
        nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)", args)]
        sx, ox, sy, oy = scales()
        if op == "IN":
            x = y = 0.0
            pen_down, relative = False, False
            ip = sc = None
            flush()
        elif op == "SP":
            flush()
            pen = int(nums[0]) if nums else 1
        elif op == "IP":
            ip = tuple(nums[:4]) if len(nums) >= 4 else None
        elif op == "SC":
            if len(nums) >= 4:
                sc = tuple(nums[:4])
                if len(nums) > 4 and int(nums[4]) != 0:
                    sc_note = True
            else:
                sc = None
            if sc is not None and ip is None:
                sc_note = True
        elif op in ("PU", "PD", "PA", "PR"):
            if op == "PU":
                pen_down = False
                flush()
            elif op == "PD":
                pen_down = True
            elif op == "PA":
                relative = False
            elif op == "PR":
                relative = True
            for i in range(0, len(nums) - 1, 2):
                nx, ny = (x + nums[i] * sx, y + nums[i + 1] * sy) if relative else \
                    (ox + nums[i] * sx, oy + nums[i + 1] * sy)
                if pen_down:
                    if cur is None:
                        cur = {"start": [x, y], "segs": [], "closed": False}
                    cur["segs"].append(["L", nx, ny])
                else:
                    flush()
                x, y = nx, ny
        elif op == "CI" and nums:
            flush()
            r = abs(nums[0] * sx)
            doc.add(Shape("ellipse", layer_of(pen), (1, 0, 0, 1, x, y), {"rx": r, "ry": r}))
        elif op in ("AA", "AR") and len(nums) >= 3:
            cx, cy = (x + nums[0] * sx, y + nums[1] * sy) if op == "AR" else (ox + nums[0] * sx, oy + nums[1] * sy)
            sweep = math.radians(nums[2])
            r = math.hypot(x - cx, y - cy)
            a0 = math.atan2(y - cy, x - cx)
            if r > 1e-9 and abs(sweep) > 1e-12:
                segs = arc_cubics(cx, cy, r, r, 0, a0, sweep)
                ex, ey = cx + r * math.cos(a0 + sweep), cy + r * math.sin(a0 + sweep)
                if segs:
                    segs[-1][-2:] = [ex, ey]
                if pen_down:
                    if cur is None:
                        cur = {"start": [x, y], "segs": [], "closed": False}
                    cur["segs"].extend(segs)
                else:
                    flush()
                x, y = ex, ey
        elif op in ("EA", "ER") and len(nums) >= 2:
            flush()
            nx, ny = (x + nums[0] * sx, y + nums[1] * sy) if op == "ER" else (ox + nums[0] * sx, oy + nums[1] * sy)
            pts = [(x, y), (nx, y), (nx, ny), (x, ny)]
            paths.setdefault(pen, []).append({"start": list(pts[0]), "closed": True,
                                              "segs": [["L", *q] for q in pts[1:]] + [["L", *pts[0]]]})
            # the pen stays at the start corner (HPGL: edge commands do not move the pen)
        elif op in _HPGL_IGNORED:
            pass
        else:
            unsupported[op] = unsupported.get(op, 0) + 1
    flush()
    for p, subs in paths.items():
        doc.add(Shape("path", layer_of(p), (1, 0, 0, 1, 0, 0), {"subpaths": subs}))
    notes = []
    if unsupported:
        notes.append("HPGL: nicht unterstützte Befehle übersprungen: "
                     + ", ".join(f"{k} ({v}x)" for k, v in sorted(unsupported.items())))
    if n_lb:
        notes.append(f"HPGL: {n_lb} Beschriftung(en) (LB) nicht übernommen")
    if sc_note:
        notes.append("HPGL: Benutzereinheiten (SC) ohne IP oder mit Seitenverhältnis-Modus: Maßstab nicht sicher, "
                     "Maße prüfen")
    if not doc.shapes:
        notes.append("HPGL: keine Zeichenbefehle gefunden")
    doc.import_notes = notes
    return doc


# ------------------------------------------------------------------ G-code
def load_gcode(path: str) -> Document:
    """The geometry a G-code file burns: G1/G2/G3 with the laser on (M3/M4 and S > 0).
    Rapid moves and moves with the laser off separate the paths. Layers by S value."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    x = y = 0.0
    absolute, motion, laser, s = True, 0, False, 0.0
    groups: dict[float, list] = {}
    cur = None
    cur_s = None
    word = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
    unit = 1.0                      # G20 (inch) -> 25.4 mm per unit, G21 (mm) -> 1
    unknown: dict[str, int] = {}
    known_g = {0, 1, 2, 3, 4, 17, 20, 21, 40, 49, 54, 55, 56, 57, 58, 59, 61, 64, 80, 90, 91, 92, 94, 53, 28, 30}
    known_m = {0, 1, 2, 3, 4, 5, 7, 8, 9, 30}

    def flush():
        nonlocal cur
        if cur and cur["segs"]:
            end = cur["segs"][-1]
            ex, ey = (end[1], end[2]) if end[0] == "L" else (end[5], end[6])
            if math.dist(cur["start"], (ex, ey)) < 1e-4:
                cur["closed"] = True
            groups.setdefault(cur_s, []).append(cur)
        cur = None

    for raw in lines:
        t = re.sub(r"\(.*?\)", "", raw.split(";")[0]).upper()
        if not t.strip() or t.strip().startswith("$"):
            continue
        w = {}
        gs = []
        for k, v in word.findall(t):
            if k == "G":
                gs.append(float(v))
            else:
                w[k] = float(v)
        for g in gs:
            if g in (0, 1, 2, 3):
                motion = int(g)
            elif g == 90:
                absolute = True
            elif g == 91:
                absolute = False
            elif g == 20:
                unit = 25.4
            elif g == 21:
                unit = 1.0
            if g not in known_g:
                unknown[f"G{g:g}"] = unknown.get(f"G{g:g}", 0) + 1
            elif g in (18, 19):
                unknown[f"G{g:g}"] = unknown.get(f"G{g:g}", 0) + 1
        for k in ("X", "Y", "I", "J", "R"):          # lengths are in the active unit
            if k in w:
                w[k] *= unit
        if "M" in w and w["M"] not in known_m:
            unknown[f"M{w['M']:g}"] = unknown.get(f"M{w['M']:g}", 0) + 1
        if "M" in w:
            if w["M"] in (3, 4):
                laser = True
            elif w["M"] == 5:
                laser = False
                flush()
        if "S" in w:
            s = w["S"]
        if "X" not in w and "Y" not in w:
            continue
        nx = (w["X"] if absolute else x + w["X"]) if "X" in w else x
        ny = (w["Y"] if absolute else y + w["Y"]) if "Y" in w else y
        burning = motion in (1, 2, 3) and laser and s > 0
        if not burning:
            flush()
            x, y = nx, ny
            continue
        if cur is None or cur_s != s:
            flush()
            cur_s = s
            cur = {"start": [x, y], "segs": [], "closed": False}
        if motion == 1:
            cur["segs"].append(["L", nx, ny])
        else:
            from .curves import arc_cubics
            if "R" in w and "I" not in w and "J" not in w:
                # radius form: centre from the chord; R > 0 = arc up to 180 degrees, R < 0 = more
                dx, dy = nx - x, ny - y
                d = math.hypot(dx, dy)
                if d < 1e-9:
                    cx, cy = x, y                  # a full circle cannot be given with R
                else:
                    h = math.sqrt(max(w["R"] ** 2 - (d / 2) ** 2, 0.0))
                    side = 1.0 if motion == 3 else -1.0      # CCW: centre on the left of the chord
                    if w["R"] < 0:
                        side = -side
                    cx = x + dx / 2 + side * h * (-dy / d)
                    cy = y + dy / 2 + side * h * (dx / d)
            else:
                cx, cy = x + w.get("I", 0.0), y + w.get("J", 0.0)
            r = math.hypot(x - cx, y - cy)
            a0 = math.atan2(y - cy, x - cx)
            a1 = math.atan2(ny - cy, nx - cx)
            sweep = a1 - a0
            if motion == 2:          # clockwise
                if sweep >= -1e-12:
                    sweep -= 2 * math.pi
            else:
                if sweep <= 1e-12:
                    sweep += 2 * math.pi
            segs = arc_cubics(cx, cy, r, r, 0, a0, sweep)
            if segs:
                segs[-1][-2:] = [nx, ny]
            cur["segs"].extend(segs)
        x, y = nx, ny
    flush()
    doc = Document()
    for i, sv in enumerate(sorted(groups, reverse=True)):
        doc.add(Shape("path", i % 30, (1, 0, 0, 1, 0, 0), {"subpaths": groups[sv]}))
        from .document import Layer
        doc.layers[i % 30] = Layer(i % 30, mode="line", max_power=0.0)
        doc.layers[i % 30].name = f"S{sv:g}"
    doc.import_notes = ["G-Code: nur die Geometrie übernommen; Werte je Ebene neu einstellen"] if groups else \
        ["G-Code: keine gebrannten Bewegungen gefunden"]
    if unknown:
        doc.import_notes.append("G-Code: nicht ausgewertete Befehle: "
                                + ", ".join(f"{k} ({v}x)" for k, v in sorted(unknown.items())))
    return doc


# ------------------------------------------------------------------ project package
def save_package(doc: Document, path: str) -> int:
    """One file that opens anywhere: images stay embedded, text becomes paths
    (no font needed on the other computer). Returns the number of texts converted."""
    from ..gui.shape_tools import to_path       # pure function, no window needed
    d = Document.from_json(doc.to_json())
    n = 0

    def convert(shapes):
        k = 0
        for i, s in enumerate(shapes):
            if s.kind == "text":
                p = to_path(s)
                p.id = s.id
                shapes[i] = p
                k += 1
        return k

    n += convert(d.shapes)
    for pg in d.pages:                       # the other pages hold their shapes as dicts
        if pg.get("shapes"):
            sh = Document._shapes_from(pg["shapes"])
            k = convert(sh)
            if k:
                pg["shapes"] = d._shape_dicts(sh)
                n += k
    from .fileio import write_text
    write_text(path, d.to_json())
    return n


@dataclass(frozen=True)
class FileFormat:
    """Built-in converters only. Each writer owns one explicit export extension."""
    label: str
    suffixes: tuple[str, ...]
    read: Callable[[str], Document]
    write: Callable[[Document, str], None] | None = None


def _save_dxf(doc, path):
    from .export import save_dxf
    save_dxf(doc, path, arcs_to_lines=not PREFS.get("dxf_export_arcs", True))


def _save_svg(doc, path):
    from .export import save_svg
    save_svg(doc, path)


def _read_svg(path):
    from .svg import load_svg
    return load_svg(path)


def _read_dxf(path):
    from .dxf import load_dxf
    return load_dxf(path)


def index_formats(formats):
    from .imageio import IMAGE_EXT
    reserved = {".lwk", ".lwpkg", ".lbrn", ".lbrn2", ".lbart", ".clb", *IMAGE_EXT}
    result = {}
    for fmt in formats:
        if not fmt.suffixes or (fmt.write is not None and len(fmt.suffixes) != 1):
            raise ValueError(fmt.label)
        for ext in fmt.suffixes:
            if not re.fullmatch(r"[.][a-z0-9]+", ext) or ext in reserved or ext in result:
                raise ValueError(ext)
            result[ext] = fmt
    return MappingProxyType(result)


FORMATS = (
    FileFormat("SVG", (".svg",), _read_svg, _save_svg),
    FileFormat("DXF", (".dxf",), _read_dxf, _save_dxf),
    FileFormat("PDF", (".pdf",), load_pdf, save_pdf),
    FileFormat("Adobe Illustrator", (".ai",), load_pdf, save_pdf),
    FileFormat("EPS", (".eps",), load_pdf),
    FileFormat("HPGL", (".plt", ".hpgl", ".hpg"), load_hpgl),
    FileFormat("G-Code", (".nc", ".gc", ".gcode", ".ngc", ".tap"), load_gcode),
)
BY_SUFFIX = index_formats(FORMATS)
IMPORT_EXT = tuple(BY_SUFFIX)
EXPORT_EXT = tuple(ext for ext, fmt in BY_SUFFIX.items() if fmt.write is not None)


def load_any(path: str) -> Document | None:
    fmt = BY_SUFFIX.get(os.path.splitext(path)[1].lower())
    return fmt.read(path) if fmt else None
