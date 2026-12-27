""
from __future__ import annotations

import html
import math

from .curves import ellipse_subpath, from_points, rect_subpath, to_curves, transform
from .document import PALETTE, Document, Shape


def _f(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def shape_subpaths(s: Shape, world: bool = False) -> list[dict]:
    """Subpaths (curve form) of any vector shape, local or in world coordinates."""
    p = s.params
    if s.kind == "rect":
        subs = [rect_subpath(p["w"], p["h"], p.get("cr", 0))]
    elif s.kind == "ellipse":
        subs = [ellipse_subpath(p["rx"], p["ry"])]
    elif s.kind == "path":
        subs = [to_curves(sp) for sp in p["subpaths"]]
    elif s.kind == "text":
        subs = [from_points(pts, closed) for pts, closed in s.local_polylines(0.02) if len(pts) > 1]
    else:
        subs = []
    return [transform(sp, s.xform) for sp in subs] if world else subs


# ------------------------------------------------------------------ lbrn2
def _extra_layer_fields(l, written: set) -> dict:
    ""
    from dataclasses import asdict
    from .document import Layer
    base = asdict(Layer(l.index))
    d = asdict(l)
    skip = {"index", "mode", "sublayers"} | written
    from .document import infer_action
    if d.get("action") == infer_action(l.mode, l.max_power):     # the reader derives it again
        skip = skip | {"action"}
    return {k: v for k, v in d.items() if k not in skip and v != base.get(k)}


def _cut_setting(l, sub: bool = False, prio: int | None = None, report: list | None = None) -> str:
    ""
    from .lbrn import MODE_ATTRS
    mode = l.mode if l.mode in MODE_ATTRS else "line"
    typ = {"line": "Cut", "fill": "Scan", "image": "Image", "offset": "Offset"}[mode]
    own = (l.sub_name if sub else l.name) or ""
    out_on = l.sub_output if sub else l.output
    written = {"name", "min_power", "max_power", "speed", "passes", "priority", "output" if not sub else "sub_name"}
    if sub:
        written |= {"sub_output"}
    rows = [("index", l.index), ("name", html.escape(own or l.label, quote=True)),
            ("maxPower", _f(l.max_power))]
    if l.min_power:
        rows.append(("minPower", _f(l.min_power)))
    rows.append(("speed", _f(l.speed / 60.0)))                       # file: mm/s
    if not out_on or (l.is_tool and not sub):
        rows.append(("doOutput", 0))
    if l.passes != 1:
        rows.append(("numPasses", l.passes))
    from dataclasses import fields as _dc_fields
    from .document import Layer
    dflt = Layer(l.index)

    for xml, fld, kind in MODE_ATTRS[mode]:
        v = getattr(l, fld)
        written.add(fld)
        if v == getattr(dflt, fld):
            continue
        rows.append((xml, (1 if v else 0) if kind == "b" else html.escape(str(v), quote=True) if kind == "s"
                     else (int(v) if kind == "i" else _f(v))))
    if mode == "line":
        tabs_set = any(getattr(l, f) != getattr(dflt, f) for f in ("tabs", "tab_size", "tab_count", "tab_spacing",
                                                                    "tab_skip_inner", "tab_power", "tab_max", "tab_manual"))
        if tabs_set:
            sp = l.tab_spacing or getattr(l, "_lb_tab_spacing", 50.0)
            rows += [("manualTabs", 1 if l.tab_manual else 0), ("tabCountMax", max(1, int(l.tab_max or 1))), ("tabSpacing", _f(sp)),
                     ("tabsUseSpacing", 1 if l.tab_spacing else 0)]
        written |= {"tab_spacing", "tab_manual"}
    else:
        rows += [("tabCount", 1), ("tabCountMax", 1)]
    if mode == "fill" and l.fill_group == "groups":
        rows.append(("scanOpt", "byGroup"))                          # the other two names are not known
        written.add("fill_group")
    if mode == "image":
        if l.interval != dflt.interval and l.interval > 0:
            rows.append(("dpi", _f(25.4 / l.interval)))
        if l.dot_width > 0:
            rows += [("useDotCorrection", 1), ("dotWidth", _f(l.dot_width))]
        written.add("dot_width")
    rows.append(("fgPathAlgorithm", "CutGantry"))
    rows.append(("priority", prio if prio is not None else (l.priority if l.priority is not None else l.index)))
    extra = _extra_layer_fields(l, written)
    if report is not None:
        report.extend(extra)
    if extra:
        import json
        rows.append(("LaserwerkLayer", html.escape(json.dumps(extra, ensure_ascii=False), quote=True)))
    body = "".join(f'        <{k} Value="{v}"/>\n' for k, v in rows)
    tag = "CutSetting_Img" if mode == "image" else "CutSetting"
    return f'    <{tag} type="{typ}">\n{body}    </{tag}>\n'


def _lbrn_extra_keys(layers) -> list:
    ""
    rep: list = []
    for l in layers:
        for i, sl in enumerate(l.settings_list()):
            _cut_setting(sl, sub=i > 0, report=rep)
    return rep


def _cut_settings(l) -> str:
    ""
    prio = l.priority if l.priority is not None else l.index
    parts = [_cut_setting(l, prio=prio)]
    for sl in l.settings_list()[1:]:
        parts.append(_cut_setting(sl, sub=True, prio=sl.priority if sl.priority is not None else prio))
    return "".join(parts)


def _mask_attr(p) -> str:
    if not (p.get("mask_local") or p.get("mask")):
        return ""
    import json
    key = "LaserwerkMaskLocal" if p.get("mask_local") else "LaserwerkMask"
    return f' {key}="{html.escape(json.dumps(p.get("mask_local") or p["mask"]), quote=True)}"'


def _lbrn_path(subs: list[dict]) -> tuple[str, str]:
    """VertList / PrimList for subpaths in curve form (one vertex per node)."""
    verts: list[list] = []        # [x, y, c0 or None, c1 or None]
    prims: list[str] = []
    for sp in subs:
        segs = sp["segs"]
        if not segs:
            continue
        closed = sp.get("closed") and math.dist(tuple(sp["start"]), (segs[-1][-2], segs[-1][-1])) < 1e-6
        base = len(verts)
        verts.append([sp["start"][0], sp["start"][1], None, None])
        n = len(segs)
        for k, s in enumerate(segs):
            a = base + k
            last = closed and k == n - 1
            b = base if last else base + k + 1
            if not last:
                verts.append([s[-2], s[-1], None, None])
            if s[0] == "C":
                verts[a][2] = (s[1], s[2])
                verts[b][3] = (s[3], s[4])
                prims.append(f"B{a} {b}")
            else:
                prims.append(f"L{a} {b}")
    out = []
    for x, y, c0, c1 in verts:
        v = f"V{_f(x)} {_f(y)}"
        v += f"c0x{_f(c0[0])}c0y{_f(c0[1])}" if c0 else "c0x1"
        v += f"c1x{_f(c1[0])}c1y{_f(c1[1])}" if c1 else "c1x1"
        out.append(v)
    return "".join(out), "".join(prims)


def _xf(xf) -> str:
    # matrix entries need more digits than coordinates: 1e-4 of a 300 mm shape is 0.03 mm
    return " ".join(("0" if abs(v) < 5e-13 else f"{v:.12g}") for v in xf)


def _attr(text: str) -> str:
    """Attribute text; line breaks survive (XML turns raw newlines into spaces)."""
    return html.escape(text, quote=True).replace("\r", "&#13;").replace("\n", "&#10;")


def _single_line(s: Shape) -> bool:
    from .singleline import is_single_line
    return s.kind == "text" and is_single_line(s.params.get("font"))


def _lbrn_shape(s: Shape, ind: str) -> str:
    p = s.params
    if s.kind == "rect":
        return (f'{ind}<Shape Type="Rect" CutIndex="{s.layer}" W="{_f(p["w"])}" H="{_f(p["h"])}" '
                f'Cr="{_f(p.get("cr", 0))}">\n{ind}    <XForm>{_xf(s.xform)}</XForm>\n{ind}</Shape>\n')
    if s.kind == "ellipse":
        return (f'{ind}<Shape Type="Ellipse" CutIndex="{s.layer}" Rx="{_f(p["rx"])}" Ry="{_f(p["ry"])}">\n'
                f'{ind}    <XForm>{_xf(s.xform)}</XForm>\n{ind}</Shape>\n')
    if s.kind == "bitmap":
        adj = "".join(f' {attr}="{_f(float(p.get(key, dflt)))}"' for attr, key, dflt in (
            ("Gamma", "gamma", 1.0), ("Contrast", "contrast", 0.0), ("Brightness", "brightness", 0.0),
            ("EnhanceAmount", "enh_amount", 0.0), ("EnhanceRadius", "enh_radius", 0.0),
            ("EnhanceDenoise", "denoise", 0.0)))
        return (f'{ind}<Shape Type="Bitmap" CutIndex="{s.layer}" W="{_f(p["w"])}" H="{_f(p["h"])}"{adj} '
                f'File="{html.escape(p.get("file", ""), quote=True)}"{_mask_attr(p)} Data="{p.get("data", "")}">\n'
                f'{ind}    <XForm>{_xf(s.xform)}</XForm>\n{ind}</Shape>\n')
    if s.kind == "text" and not _single_line(s):     # Einlinienschrift: als offene Pfade (unten)
        spec = p.get("font_spec") or f'{p.get("font", "Arial")},-1,100,5,50,0,0,0,0,0'
        parts = spec.split(",")
        if len(parts) >= 6:         # Qt font string: weight (5th) and italic (6th) carry Bold / Italic
            if "bold" in p:
                parts[4] = "75" if p["bold"] else "50"
            if "italic" in p:
                parts[5] = "1" if p["italic"] else "0"
            spec = ",".join(parts)
        attrs = {"LS": "0", "LnS": "0", "Ah": "0", "Av": "0", "Weld": "0", "HasBackupPath": "0"}
        attrs.update(p.get("lbrn_attrs") or {})
        if "align_x" in p:
            attrs["Ah"] = {"left": "0", "middle": "1", "right": "2"}.get(p["align_x"], "1")
        if "welded" in p:
            attrs["Weld"] = "1" if p["welded"] else "0"
        if "hspace" in p:
            attrs["LS"] = _f(float(p["hspace"]))
        if "vspace" in p:
            attrs["LnS"] = _f(float(p["vspace"]))
        if "align_y" in p:
            attrs["Av"] = {"baseline": "0", "bottom": "1", "middle": "2", "top": "3"}.get(p["align_y"], "0")
        attrs["HasBackupPath"] = "0"
        extra = "".join(f' {k}="{html.escape(str(v), quote=True)}"' for k, v in attrs.items())
        return (f'{ind}<Shape Type="Text" CutIndex="{s.layer}" Font="{html.escape(spec, quote=True)}" '
                f'Str="{_attr(p.get("text", ""))}" H="{_f(p.get("height", 5.0))}"{extra}>\n'
                f'{ind}    <XForm>{_xf(s.xform)}</XForm>\n{ind}</Shape>\n')
    v, pr = _lbrn_path(shape_subpaths(s))
    if not pr:
        return ""
    return (f'{ind}<Shape Type="Path" CutIndex="{s.layer}">\n{ind}    <XForm>{_xf(s.xform)}</XForm>\n'
            f'{ind}    <VertList>{v}</VertList>\n{ind}    <PrimList>{pr}</PrimList>\n{ind}</Shape>\n')


def _grouped(shapes: list[Shape], depth: int, ind: str) -> str:
    """Write shapes, nesting Group elements by their group ids (outermost first)."""
    out, i = [], 0
    while i < len(shapes):
        s = shapes[i]
        if len(s.groups) > depth:
            gid = s.groups[depth]
            j = i
            while j < len(shapes) and len(shapes[j].groups) > depth and shapes[j].groups[depth] == gid:
                j += 1
            out.append(f'{ind}<Shape Type="Group">\n{ind}    <XForm>1 0 0 1 0 0</XForm>\n{ind}    <Children>\n'
                       + _grouped(shapes[i:j], depth + 1, ind + "        ")
                       + f'{ind}    </Children>\n{ind}</Shape>\n')
            i = j
        else:
            out.append(_lbrn_shape(s, ind))
            i += 1
    return "".join(out)


def _group_order(shapes: list[Shape]) -> list[Shape]:
    """Keep document order, but pull members of a group together."""
    first: dict[tuple, int] = {}
    for k, s in enumerate(shapes):
        for d in range(len(s.groups)):
            first.setdefault(tuple(s.groups[:d + 1]), k)
    return sorted(shapes, key=lambda s: [first[tuple(s.groups[:d + 1])] for d in range(len(s.groups))] or
                  [shapes.index(s)])


def lbrn2_text(doc: Document) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n',
           '<LightBurnProject AppVersion="AxolBeam" FormatVersion="1" MaterialHeight="'
           f'{_f(doc.thickness)}" MirrorX="False" MirrorY="False">\n']
    for l in doc.used_layers():
        out.append(_cut_settings(l))
    if doc.notes:
        out.append(f'    <Notes ShowOnLoad="{1 if doc.notes_show else 0}" '
                   f'Notes="{_attr(doc.notes)}"/>\n')
    out.append(_grouped(_group_order(doc.shapes), 0, "    "))
    out.append("</LightBurnProject>\n")
    return "".join(out)


def lbrn2_losses(doc: Document) -> list[str]:
    """What a .lbrn2 cannot carry from this document (shown before saving)."""
    out = []
    if len(doc.pages) > 1:
        out.append(f"Seiten: nur die aktuelle Seite wird gespeichert, die anderen {len(doc.pages) - 1} "
                   "Seiten gehen in der .lbrn2 verloren (als .lwk bleiben alle erhalten)")
    used = [l for l in doc.used_layers() if not l.is_tool]
    acts = sorted({l.action for l in used if l.action in ("cut", "score", "engrave")})
    if acts:
        out.append("Aktion je Ebene (Schneiden / Linie / Fläche) – LightBurn kennt nur den Modus")
    if any(l.action == "cut" and l.auto_values for l in used):
        out.append("Automatische Werte aus der Plattenstärke (die aktuellen Werte werden fest eingetragen)")
    if any(l.tabs for l in used):
        out.append("Brücken (Tabs) der Ebenen")
    if any(l.overcut for l in used):
        out.append("Overcut der Ebenen")
    texts = [s for s in doc.shapes if s.kind == "text"]
    if any(_single_line(s) for s in texts):
        out.append("Text in Einlinienschrift wird als offene Pfade (Mittellinie) gespeichert, nicht mehr als Text")
    if any(s.params.get("upper") for s in texts):
        out.append("Text: Großbuchstaben (Upper Case)")
    if any(s.params.get("bend") or s.params.get("on_path") for s in texts):
        out.append("Text: Biegen (Bend) und Text auf Pfad")
    if any(s.params.get("variable") for s in texts):
        out.append("Variabler Text: Modus, Ausdruck und Zählerstand (gespeichert wird der aktuelle Text)")
    if any(s.params.get("max_width") for s in texts):
        out.append("Text: maximale Breite")
    if any(s.params.get("power_scale") not in (None, 100, 100.0) for s in doc.shapes):
        out.append("Power Scale einzelner Formen")
    if any(s.params.get("tabs") for s in doc.shapes):
        out.append("Brücken von Hand (Add Tabs)")
    if any(s.params.get("locked") for s in doc.shapes):
        out.append("Sperre (Locked) einzelner Formen")
    if any(l.mode == "offset" for l in used):
        out.append("Offset Fill: LightBurn liest den Modus, AxolBeam-Feinheiten nicht")
    extra = sorted(set(_lbrn_extra_keys(used)) - {"action", "auto_values", "air", "estimated"})
    if extra:
        out.append("Ebenen-Werte, die nur AxolBeam wieder einliest (LightBurn überspringt sie): " + ", ".join(extra))
    if any(s.kind == "bitmap" and (s.params.get("mask") or s.params.get("mask_local")) for s in doc.shapes):
        out.append("Bildmaske (Apply Mask): nur AxolBeam liest sie wieder ein")
    return out


def save_lbrn2(doc: Document, path: str) -> None:
    from .fileio import write_text
    write_text(path, lbrn2_text(doc))


# -------------------------------------------------------------------- SVG
def _svg_d(subs: list[dict], H: float) -> str:
    Y = lambda y: H - y
    parts = []
    for sp in subs:
        parts.append(f"M{_f(sp['start'][0])} {_f(Y(sp['start'][1]))}")
        for s in sp["segs"]:
            if s[0] == "L":
                parts.append(f"L{_f(s[1])} {_f(Y(s[2]))}")
            else:
                parts.append(f"C{_f(s[1])} {_f(Y(s[2]))} {_f(s[3])} {_f(Y(s[4]))} {_f(s[5])} {_f(Y(s[6]))}")
        if sp.get("closed"):
            parts.append("Z")
    return "".join(parts)


def svg_text(doc: Document) -> str:
    W, H = doc.width, doc.height
    out = [f'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" '
           f'width="{_f(W)}mm" height="{_f(H)}mm" viewBox="0 0 {_f(W)} {_f(H)}">\n']
    open_groups: list[str] = []
    for s in _group_order(doc.shapes):
        while open_groups and open_groups != s.groups[:len(open_groups)]:
            out.append("</g>\n")
            open_groups.pop()
        for g in s.groups[len(open_groups):]:
            out.append(f'<g id="g{g}">\n')
            open_groups.append(g)
        if s.kind == "bitmap":
            continue
        color = PALETTE[s.layer % len(PALETTE)]
        d = _svg_d(shape_subpaths(s, world=True), H)
        if d:
            out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="0.1"/>\n')
    out.extend("</g>\n" for _ in open_groups)
    out.append("</svg>\n")
    return "".join(out)


def save_svg(doc: Document, path: str) -> None:
    from .fileio import write_text
    write_text(path, svg_text(doc))


# -------------------------------------------------------------------- DXF
def _similarity(xf):
    """(scale, rotation in degrees, mirrored) if xf keeps circles round, else None."""
    a, b, c, d, e, f = xf
    sx, sy = math.hypot(a, b), math.hypot(c, d)
    if sx < 1e-12 or abs(sx - sy) > 1e-9 * max(1.0, sx) or abs(a * c + b * d) > 1e-9 * sx * sy:
        return None
    return sx, math.degrees(math.atan2(b, a)), (a * d - b * c) < 0


def cubic_arc(p0, c1, c2, p1, tol: float = 1e-6):
    """If the cubic is (the usual approximation of) a circular arc: (centre, r,
    bulge). bulge = tan(angle / 4), positive counter-clockwise; else None."""
    t0 = (c1[0] - p0[0], c1[1] - p0[1])
    t1 = (p1[0] - c2[0], p1[1] - c2[1])
    l0, l1 = math.hypot(*t0), math.hypot(*t1)
    chord = math.dist(p0, p1)
    if l0 < 1e-12 or l1 < 1e-12 or chord < 1e-9 or abs(l0 - l1) > tol * max(1.0, l0):
        return None
    cross = t0[0] * t1[1] - t0[1] * t1[0]
    dot = t0[0] * t1[0] + t0[1] * t1[1]
    theta = math.atan2(cross, dot)          # turning angle = arc angle
    if abs(theta) < 1e-9 or abs(theta) > math.pi / 2 + 1e-9:
        return None
    r = chord / (2 * math.sin(abs(theta) / 2))
    k = 4 / 3 * math.tan(abs(theta) / 4) * r
    if abs(k - l0) > max(tol, 1e-9 * r) * 10:
        return None
    # centre: from p0 along the normal of the start tangent, on the turning side
    nx, ny = -t0[1] / l0, t0[0] / l0
    if theta < 0:
        nx, ny = -nx, -ny
    c = (p0[0] + nx * r, p0[1] + ny * r)
    if abs(math.dist(c, p1) - r) > max(tol, 1e-9 * r) * 10:
        return None
    return c, r, math.tan(theta / 4)


def bulge_centre(p0, p1, bulge):
    """Centre and radius of the arc from p0 to p1 with the given bulge."""
    theta = 4 * math.atan(bulge)
    chord = math.dist(p0, p1)
    r = chord / (2 * abs(math.sin(theta / 2)))
    mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    ux, uy = (p1[0] - p0[0]) / chord, (p1[1] - p0[1]) / chord
    d = r * math.cos(theta / 2) * (1 if theta > 0 else -1)   # signed distance mid -> centre
    return (mx - uy * d, my + ux * d), r


def _bulge_polyline(sp: dict):
    """LWPOLYLINE points (x, y, 0, 0, bulge) for a subpath of lines and circular
    arcs (pieces of one circle merged), or None if it holds other curves."""
    cur = tuple(sp["start"])
    pts = []
    last = None                      # (centre, r) of the previous arc piece
    for sg in sp["segs"]:
        if sg[0] == "L":
            pts.append((cur[0], cur[1], 0, 0, 0.0))
            cur, last = (sg[1], sg[2]), None
            continue
        arc = cubic_arc(cur, (sg[1], sg[2]), (sg[3], sg[4]), (sg[5], sg[6]))
        if arc is None:
            return None
        if last and math.dist(last[0], arc[0]) < 1e-6 and abs(last[1] - arc[1]) < 1e-6:
            a_tot = 4 * math.atan(pts[-1][4]) + 4 * math.atan(arc[2])
            if abs(a_tot) < 2 * math.pi - 1e-6 and abs(a_tot) <= math.pi + 1e-9:
                pts[-1] = (*pts[-1][:4], math.tan(a_tot / 4))
                cur = (sg[5], sg[6])
                continue
        pts.append((cur[0], cur[1], 0, 0, arc[2]))
        last = (arc[0], arc[1])
        cur = (sg[5], sg[6])
    if not sp.get("closed") or math.dist(cur, sp["start"]) > 1e-9:
        pts.append((cur[0], cur[1], 0, 0, 0.0))
    return pts


def save_dxf(doc: Document, path: str, arcs_to_lines: bool = False, tol: float = 0.05) -> None:
    """DXF R2010 in mm. Circles as CIRCLE, ellipses as ELLIPSE, rounded rectangles
    as LWPOLYLINE with arc bulges, straight runs as LWPOLYLINE, other curves as
    cubic SPLINE; one DXF layer per Laserwerk layer (C00 ...), coloured like the
    palette. arcs_to_lines: everything as polylines (for programs without curves)."""
    import ezdxf
    from ezdxf import colors
    from ezdxf.math import Vec3
    from ezdxf.math import Bezier4P, bezier_to_bspline

    dxf = ezdxf.new("R2010", setup=False)
    dxf.units = ezdxf.units.MM
    msp = dxf.modelspace()
    for l in doc.used_layers():
        h = PALETTE[l.index % len(PALETTE)]
        lay = dxf.layers.add(l.label)
        lay.rgb = (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))
    for s in doc.shapes:
        if s.kind == "bitmap":
            continue
        att = {"layer": f"C{s.layer:02d}"}
        a_, b_, c_, d_, e_, f_ = s.xform
        sim = _similarity(s.xform)
        if arcs_to_lines:
            for pts, closed in s.polylines(tol):
                if len(pts) > 1:
                    msp.add_lwpolyline(pts, close=closed, dxfattribs=att)
            continue
        if s.kind == "ellipse":
            rx, ry = s.params["rx"], s.params["ry"]
            if sim and abs(rx - ry) < 1e-12:
                msp.add_circle((e_, f_), rx * sim[0], dxfattribs=att)
                continue
            # general affine image of an ellipse: conjugate semi-axes -> ELLIPSE
            u = (a_ * rx, b_ * rx)
            v = (c_ * ry, d_ * ry)
            # principal axes of the image ellipse
            M = [[u[0] * u[0] + v[0] * v[0], u[0] * u[1] + v[0] * v[1]],
                 [u[0] * u[1] + v[0] * v[1], u[1] * u[1] + v[1] * v[1]]]
            tr, det = M[0][0] + M[1][1], M[0][0] * M[1][1] - M[0][1] ** 2
            l1 = tr / 2 + math.sqrt(max(0.0, tr * tr / 4 - det))
            l2 = max(1e-24, tr - l1)
            ang = 0.5 * math.atan2(2 * M[0][1], M[0][0] - M[1][1])
            major = (math.sqrt(l1) * math.cos(ang), math.sqrt(l1) * math.sin(ang), 0)
            msp.add_ellipse((e_, f_), major_axis=major, ratio=math.sqrt(l2 / l1), dxfattribs=att)
            continue
        if s.kind == "rect" and sim and s.params.get("cr", 0) > 0:
            w, h = s.params["w"], s.params["h"]
            r = max(0.0, min(s.params["cr"], w / 2, h / 2))
            x0, y0, x1, y1 = -w / 2, -h / 2, w / 2, h / 2
            bulge = math.tan(math.pi / 8) * (-1 if sim[2] else 1)
            loc = [(x1 - r, y0, bulge), (x1, y0 + r, 0), (x1, y1 - r, bulge), (x1 - r, y1, 0),
                   (x0 + r, y1, bulge), (x0, y1 - r, 0), (x0, y0 + r, bulge), (x0 + r, y0, 0)]
            if r >= min(w, h) / 2 - 1e-12:      # drop zero-length straight pieces
                loc = [p for i, p in enumerate(loc) if not (i % 2 == 1 and math.dist(p[:2], loc[(i + 1) % 8][:2]) < 1e-12)]
            pts = [(a_ * x + c_ * y + e_, b_ * x + d_ * y + f_, 0, 0, bg) for x, y, bg in loc]
            msp.add_lwpolyline(pts, format="xyseb", close=True, dxfattribs=att)
            continue
        for sp in shape_subpaths(s, world=True):
            closed = bool(sp.get("closed"))
            if sp["segs"] and any(sg[0] == "C" for sg in sp["segs"]):
                bp = _bulge_polyline(sp)
                if bp is not None:
                    arcs = [p for p in bp if p[4]]
                    if (closed and len(bp) == 2 and len(arcs) == 2
                            and abs(4 * math.atan(arcs[0][4]) + 4 * math.atan(arcs[1][4])) > 2 * math.pi - 1e-6):
                        pass   # full circle as two half arcs: handled as CIRCLE below
                    elif not closed and len(bp) == 2 and bp[0][4]:
                        # a single arc: ARC entity (counter-clockwise from start to end angle)
                        c, r = bulge_centre(bp[0][:2], bp[1][:2], bp[0][4])
                        a0 = math.degrees(math.atan2(bp[0][1] - c[1], bp[0][0] - c[0]))
                        a1 = math.degrees(math.atan2(bp[1][1] - c[1], bp[1][0] - c[0]))
                        if bp[0][4] < 0:
                            a0, a1 = a1, a0
                        msp.add_arc(c, r, a0, a1, dxfattribs=att)
                        continue
                    else:
                        msp.add_lwpolyline(bp, format="xyseb", close=closed, dxfattribs=att)
                        continue
                circ = _bulge_polyline(sp) if closed else None
                if circ is not None:
                    arc = cubic_arc(tuple(sp["start"]), *[(sp["segs"][0][i], sp["segs"][0][i + 1]) for i in (1, 3, 5)])
                    msp.add_circle(arc[0], arc[1], dxfattribs=att)
                    continue
            if all(sg[0] == "L" for sg in sp["segs"]):
                pts = [tuple(sp["start"])] + [(sg[1], sg[2]) for sg in sp["segs"]]
                if closed and math.dist(pts[0], pts[-1]) < 1e-9:
                    pts.pop()
                msp.add_lwpolyline(pts, close=closed, dxfattribs=att)
                continue
            # one SPLINE per subpath: lines become straight cubics
            beziers, cur = [], Vec3(*sp["start"])
            for sg in sp["segs"]:
                end = Vec3(sg[-2], sg[-1])
                if sg[0] == "L":
                    c1, c2 = cur.lerp(end, 1 / 3), cur.lerp(end, 2 / 3)
                else:
                    c1, c2 = Vec3(sg[1], sg[2]), Vec3(sg[3], sg[4])
                beziers.append(Bezier4P((cur, c1, c2, end)))
                cur = end
            spline = msp.add_spline(dxfattribs=att)
            spline.apply_construction_tool(bezier_to_bspline(beziers))
    _ = colors
    from .fileio import atomic_path
    with atomic_path(path) as tmp:
        dxf.saveas(tmp)
