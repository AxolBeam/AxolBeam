"""Read DXF drawings (CAD, SolidCraft exports) with ezdxf.

Every drawable entity becomes a path shape with real curves: arcs, circles,
ellipses, bulges and splines arrive as cubic Béziers (ezdxf.path). Units follow
$INSUNITS (default mm).

Layers: the colour of the entity (true colour, or colour number, or the colour
of its DXF layer) goes to the nearest of the 30 palette colours. A DXF layer
named like ours (C00 … C29, written by Laserwerk) keeps its number.

Loose LINE / ARC / open polylines whose ends meet (within 0.01 mm) are joined
into one path; a path whose ends lie that close is closed. TEXT and MTEXT are
skipped and counted (Document.import_notes)."""
from __future__ import annotations

import math
import re

from .document import PALETTE, Document, Shape

_UNIT_MM = {0: 1.0, 1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0}
JOIN_TOL = 0.01


def _segs_of(p, scale: float) -> list[dict]:
    from ezdxf.path import Command
    subs = []
    for sub in p.sub_paths() if p.has_sub_paths else [p]:
        start = sub.start
        sp = {"start": [start.x * scale, start.y * scale], "segs": [], "closed": False}
        cur = start
        for cmd in sub.commands():
            e = cmd.end
            if cmd.type == Command.LINE_TO:
                sp["segs"].append(["L", e.x * scale, e.y * scale])
            elif cmd.type == Command.CURVE3_TO:
                c = cmd.ctrl
                c1 = cur + (c - cur) * (2 / 3)
                c2 = e + (c - e) * (2 / 3)
                sp["segs"].append(["C", c1.x * scale, c1.y * scale, c2.x * scale, c2.y * scale,
                                   e.x * scale, e.y * scale])
            elif cmd.type == Command.CURVE4_TO:
                sp["segs"].append(["C", cmd.ctrl1.x * scale, cmd.ctrl1.y * scale, cmd.ctrl2.x * scale,
                                   cmd.ctrl2.y * scale, e.x * scale, e.y * scale])
            elif cmd.type == Command.MOVE_TO:
                if sp["segs"]:
                    subs.append(sp)
                sp = {"start": [e.x * scale, e.y * scale], "segs": [], "closed": False}
            cur = e
        if sp["segs"]:
            sp["closed"] = sub.is_closed
            subs.append(sp)
    return subs


def _hex_rgb(h: str):
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


_PAL_RGB = [_hex_rgb(h) for h in PALETTE]


def nearest_palette(rgb) -> int:
    r, g, b = rgb
    if min(r, g, b) > 230:          # white on a CAD screen = black on paper
        return 0
    return min(range(len(_PAL_RGB)),
               key=lambda i: (_PAL_RGB[i][0] - r) ** 2 + (_PAL_RGB[i][1] - g) ** 2 + (_PAL_RGB[i][2] - b) ** 2)


def _entity_rgb(e, dxf):
    from ezdxf import colors
    if e.dxf.hasattr("true_color"):
        return colors.int2rgb(e.dxf.true_color)
    aci = e.dxf.get("color", 256)
    if aci in (0, 256):              # BYBLOCK / BYLAYER: the layer decides
        try:
            lay = dxf.layers.get(e.dxf.get("layer", "0"))
        except Exception:
            lay = None
        if lay is not None:
            if lay.dxf.hasattr("true_color"):
                return colors.int2rgb(lay.dxf.true_color)
            aci = abs(lay.dxf.get("color", 7))
        else:
            aci = 7
    if aci == 7:
        return (0, 0, 0)
    return colors.aci2rgb(aci)


def _close_if_near(sp: dict, tol: float) -> dict:
    if sp.get("closed") or not sp["segs"]:
        return sp
    end = sp["segs"][-1][-2:]
    if math.dist(sp["start"], end) <= tol:
        sp["segs"][-1][-2], sp["segs"][-1][-1] = sp["start"][0], sp["start"][1]
        sp["closed"] = True
    return sp


def _join(subs: list[dict], tol: float) -> list[dict]:
    """Join open subpaths whose ends meet (reversing pieces where needed)."""
    from .curves import reverse
    open_ = [s for s in subs if not s.get("closed")]
    done = [s for s in subs if s.get("closed")]
    while open_:
        cur = open_.pop(0)
        grown = True
        while grown:
            grown = False
            end = cur["segs"][-1][-2:]
            start = cur["start"]
            for i, o in enumerate(open_):
                o_end = o["segs"][-1][-2:]
                if math.dist(end, o["start"]) <= tol:
                    nxt = o
                elif math.dist(end, o_end) <= tol:
                    nxt = reverse(o)
                elif math.dist(start, o_end) <= tol:
                    cur = {"start": list(o["start"]), "segs": o["segs"] + cur["segs"], "closed": False}
                    open_.pop(i)
                    grown = True
                    break
                elif math.dist(start, o["start"]) <= tol:
                    r = reverse(o)
                    cur = {"start": list(r["start"]), "segs": r["segs"] + cur["segs"], "closed": False}
                    open_.pop(i)
                    grown = True
                    break
                else:
                    continue
                cur = {"start": cur["start"], "segs": cur["segs"] + nxt["segs"], "closed": False}
                open_.pop(i)
                grown = True
                break
        done.append(_close_if_near(cur, tol))
    return done


def load_dxf(path: str, tol: float = JOIN_TOL) -> Document:
    import ezdxf
    from ezdxf import disassemble
    from ezdxf.path import make_path

    try:
        dxf = ezdxf.readfile(path)
    except IOError as e:
        raise ValueError(f"Die DXF-Datei lässt sich nicht öffnen: {e}") from e
    except ezdxf.DXFError as e:
        raise ValueError(f"Die DXF-Datei ist fehlerhaft oder kein unterstütztes DXF: {e}") from e
    from .formats import PREFS as _P
    units = dxf.header.get("$INSUNITS", 0)
    if not units:          # no unit in the file: Settings > Import / Export
        units = 1 if _P.get("dxf_units") == "in" else 4
        if tol == JOIN_TOL and "dxf_close_tol" in _P:
            tol = float(_P["dxf_close_tol"]) or JOIN_TOL
    scale = _UNIT_MM.get(units, 1.0)
    doc = Document()
    texts = 0
    skipped: dict[str, int] = {}
    loose: dict[int, list[dict]] = {}       # layer -> open single pieces to join
    names: dict[int, str] = {}
    for e in disassemble.recursive_decompose(dxf.modelspace()):
        t = e.dxftype()
        if t in ("TEXT", "MTEXT", "ATTRIB"):
            texts += 1
            continue
        if t in ("DIMENSION", "HATCH", "POINT", "IMAGE", "VIEWPORT", "SOLID", "3DFACE", "LEADER", "MLEADER"):
            skipped[t] = skipped.get(t, 0) + 1
            continue
        try:
            p = make_path(e)
        except (TypeError, ValueError):
            skipped[t] = skipped.get(t, 0) + 1
            continue
        subs = _segs_of(p, scale)
        if not subs:
            continue
        lname = e.dxf.get("layer", "0")
        m = re.fullmatch(r"C(\d\d)", lname)
        idx = int(m.group(1)) % 30 if m else nearest_palette(_entity_rgb(e, dxf))
        names.setdefault(idx, lname)
        subs = [_close_if_near(s, tol) for s in subs]
        if t in ("LINE", "ARC") or (len(subs) == 1 and not subs[0]["closed"]):
            loose.setdefault(idx, []).extend(s for s in subs if not s["closed"])
            closed = [s for s in subs if s["closed"]]
            if closed:
                doc.add(Shape("path", idx, params={"subpaths": closed}))
            continue
        doc.add(Shape("path", idx, params={"subpaths": subs}))
    for idx, pieces in loose.items():
        for sp in _join(pieces, tol):
            doc.add(Shape("path", idx, params={"subpaths": [sp]}))
    for idx, name in names.items():
        if not re.fullmatch(r"C\d\d", name) and not doc.layer(idx).name:
            doc.layer(idx).name = name
    notes = []
    if texts:
        notes.append(f"{texts} Text(e) übersprungen (TEXT/MTEXT werden nicht übernommen)")
    for k, n in sorted(skipped.items()):
        notes.append(f"{n} × {k} übersprungen")
    doc.import_notes = notes
    return doc
