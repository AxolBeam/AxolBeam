""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .document import Document, Layer, Shape, infer_action

_NUM = r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?"
_VERT = re.compile(rf"V({_NUM})\s+({_NUM})((?:c[01][xy]{_NUM})*)")
_CTRL = re.compile(rf"c([01])([xy])({_NUM})")
_PRIM = re.compile(r"([LB])(\d+)\s+(\d+)")


def _val(el, name, default=None, conv=float):
    c = el.find(name)
    if c is None:
        return default
    try:
        return conv(c.get("Value"))
    except (TypeError, ValueError):
        return default


def _mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def parse_path(vert_text: str, prim_text: str) -> list[dict]:
    """Subpaths in curve form (see curves.py): B primitives stay Béziers."""
    verts, c0s, c1s = [], [], []
    for m in _VERT.finditer(vert_text or ""):
        p = (float(m.group(1)), float(m.group(2)))
        ctrl = {}
        for cm in _CTRL.finditer(m.group(3)):
            ctrl[(cm.group(1), cm.group(2))] = float(cm.group(3))
        verts.append(p)
        c0s.append((ctrl[("0", "x")], ctrl[("0", "y")]) if ("0", "y") in ctrl else p)
        c1s.append((ctrl[("1", "x")], ctrl[("1", "y")]) if ("1", "y") in ctrl else p)
    subpaths: list[dict] = []
    word = (prim_text or "").strip()
    if word in ("LineClosed", "LineOpen", "BezierClosed", "BezierOpen") and len(verts) >= 2:
        # short form: all vertices in order, as lines or Béziers, closed or open
        closed = word.endswith("Closed")
        n = len(verts)
        sp = {"start": list(verts[0]), "segs": [], "closed": closed}
        for i in range(n if closed else n - 1):
            j = (i + 1) % n
            if word.startswith("Line"):
                sp["segs"].append(["L", *verts[j]])
            else:
                sp["segs"].append(["C", *c0s[i], *c1s[j], *verts[j]])
        return [sp]
    cur = None
    last = start = None
    for kind, a, b in _PRIM.findall(prim_text or ""):
        a, b = int(a), int(b)
        if a >= len(verts) or b >= len(verts):
            continue
        if last != a:
            if cur and cur["segs"]:
                subpaths.append(cur)
            cur = {"start": list(verts[a]), "segs": [], "closed": False}
            start = a
        if kind == "L":
            cur["segs"].append(["L", *verts[b]])
        else:
            cur["segs"].append(["C", *c0s[a], *c1s[b], *verts[b]])
        last = b
        if b == start:
            cur["closed"] = True
            subpaths.append(cur)
            cur, last = None, None
    if cur and cur["segs"]:
        subpaths.append(cur)
    return subpaths


def _shapes(el, parent_xf, out: list[Shape], groups=(), unknown=None) -> None:
    import uuid
    for sh in el.findall("Shape"):
        n0 = len(out)
        xf_el = sh.find("XForm")
        xf = tuple(float(v) for v in xf_el.text.split()) if xf_el is not None and xf_el.text else (1, 0, 0, 1, 0, 0)
        xf = _mul(parent_xf, xf)
        t = sh.get("Type")
        layer = int(sh.get("CutIndex", "0"))
        if t == "Group":
            children = sh.find("Children")
            _shapes(children if children is not None else sh, xf, out, groups + (uuid.uuid4().hex[:8],), unknown)
            continue
        elif t == "Rect":
            out.append(Shape("rect", layer, xf, {"w": float(sh.get("W")), "h": float(sh.get("H")),
                                                  "cr": float(sh.get("Cr", 0))}))
        elif t == "Ellipse":
            out.append(Shape("ellipse", layer, xf, {"rx": float(sh.get("Rx")), "ry": float(sh.get("Ry"))}))
        elif t == "Path":
            sp = parse_path(sh.findtext("VertList"), sh.findtext("PrimList"))
            if sp:
                out.append(Shape("path", layer, xf, {"subpaths": sp}))
        elif t == "Text":
            spec = sh.get("Font") or "Arial"
            extra = {k: v for k, v in sh.attrib.items() if k not in ("Type", "CutIndex", "Font", "Str", "H")}
            out.append(Shape("text", layer, xf, {"text": sh.get("Str", ""), "font": spec.split(",")[0],
                                                  "font_spec": spec, "height": float(sh.get("H", 5)),
                                                  "lbrn_attrs": extra}))
        elif t == "Bitmap":
            bp = {"w": float(sh.get("W")), "h": float(sh.get("H")), "data": sh.get("Data", ""),
                  "file": sh.get("File", "")}
            for attr, key in (("AxolBeamMaskLocal", "mask_local"), ("AxolBeamMask", "mask"),
                              ("LaserwerkMaskLocal", "mask_local"), ("LaserwerkMask", "mask")):
                if key not in bp and sh.get(attr):
                    import json
                    try:
                        bp[key] = json.loads(sh.get(attr))
                    except ValueError:
                        pass
            for attr, key in (("Gamma", "gamma"), ("Contrast", "contrast"), ("Brightness", "brightness"),
                              ("EnhanceAmount", "enh_amount"), ("EnhanceRadius", "enh_radius"),
                              ("EnhanceDenoise", "denoise")):
                if sh.get(attr) is not None:
                    bp[key] = float(sh.get(attr))
            out.append(Shape("bitmap", layer, xf, bp))
        else:
            if unknown is not None:
                key = f"Form „{t}“"
                unknown[key] = unknown.get(key, 0) + 1
        for s_ in out[n0:]:
            s_.groups = list(groups)





LINE_ATTRS = [("kerf", "kerf", "f"), ("startDelay", "start_pause", "f"), ("endDelay", "end_pause", "f"),
              ("throughPower", "pause_power", "f"), ("enableCutThroughStart", "start_through", "b"),
              ("enableCutThroughEnd", "end_through", "b"), ("overcut", "overcut", "f"),
              ("perforate", "perforation", "b"), ("perfLen", "perf_cut", "f"), ("perfSkip", "perf_skip", "f"),
              ("leadIn", "lead_in", "b"), ("leadOut", "lead_out", "b"), ("leadLength", "lead_length", "f"),
              ("leadAngle", "lead_angle", "f"), ("leadStyle", "lead_style", "s"),
              ("forceConstantPower", "constant_power", "b"), ("tabsEnabled", "tabs", "b"),
              ("tabSize", "tab_size", "f"), ("tabCount", "tab_count", "i"), ("skipInnerTabs", "tab_skip_inner", "b"),
              ("tabCutPower", "tab_power", "f")]
FILL_ATTRS = [("rampLength", "ramp_length", "f"), ("rampOuter", "ramp_outer", "b"),
              ("crossHatch", "crosshatch", "b"), ("overscanPercent", "overscan", "f"),
              ("floodFill", "flood_fill", "b"), ("interval", "interval", "f"), ("angle", "angle", "f"),
              ("bidir", "bidirectional", "b")]
OFFSET_ATTRS = [("interval", "interval", "f")]
IMAGE_ATTRS = [("bidir", "bidirectional", "b"), ("overscanPercent", "overscan", "f"), ("interval", "interval", "f"),
               ("angle", "angle", "f"), ("negative", "negative", "b"), ("ditherMode", "image_mode", "s")]
ALL_ATTRS = LINE_ATTRS + FILL_ATTRS + OFFSET_ATTRS + IMAGE_ATTRS
MODE_ATTRS = {"line": LINE_ATTRS, "fill": FILL_ATTRS, "offset": OFFSET_ATTRS, "image": IMAGE_ATTRS}



KNOWN_CUT = ({"index", "name", "minPower", "maxPower", "speed", "numPasses", "priority", "doOutput",
              "overscanning", "overscan", "maxPower2", "minPower2", "fgPathAlgorithm", "AxolBeamLayer", "LaserwerkLayer",
              "manualTabs", "tabCountMax", "tabSpacing", "tabsUseSpacing", "scanOpt", "dotWidth",
              "useDotCorrection", "dpi"} | {a[0] for a in ALL_ATTRS})
KNOWN_TOP = {"CutSetting", "CutSetting_Img", "Shape", "Notes", "Thumbnail", "VariableText", "UIPrefs"}


def _bool(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "-1")


def layer_from_cut_setting(cs, sub: bool = False, main_label: str = "") -> Layer:
    """One <CutSetting> element (project file or material library) as a layer.
    sub=True: an additional element of an already read layer index (sub-layer): name and
    doOutput then go to sub_name / sub_output."""
    idx = _val(cs, "index", 0, int)
    typ = cs.get("type", "Cut")
    l = Layer(idx)
    nm = _val(cs, "name", "", str) or ""
    if nm == l.label or (sub and nm == main_label):
        nm = ""
    if sub:
        l.sub_name = nm
    else:
        l.name = nm
    l.mode = {"Cut": "line", "Scan": "fill", "Image": "image", "Offset": "offset"}.get(typ, "line")
    l.speed = round(_val(cs, "speed", l.speed / 60) * 60.0, 1)       # file: mm/s, here mm/min
    l.min_power = _val(cs, "minPower", l.min_power)
    l.max_power = _val(cs, "maxPower", l.max_power)
    l.passes = _val(cs, "numPasses", 1, int)
    l.priority = _val(cs, "priority", None, int)
    out = _val(cs, "doOutput", 1, int) != 0
    if sub:
        l.sub_output = out
    else:
        l.output = out
    l.overscan = _val(cs, "overscanning", _val(cs, "overscan", l.overscan))     # older AxolBeam files
    for xml, fld, kind in ALL_ATTRS:
        c = cs.find(xml)
        if c is None:
            continue
        v = c.get("Value")
        try:
            if kind == "b":
                setattr(l, fld, _bool(v))
            elif kind == "i":
                setattr(l, fld, int(float(v)))
            elif kind == "s":
                setattr(l, fld, str(v))
            else:
                setattr(l, fld, float(v))
        except (TypeError, ValueError):
            pass


    l.tab_manual = bool(_val(cs, "manualTabs", 0, int))
    if cs.find("tabSpacing") is not None or cs.find("tabsUseSpacing") is not None:
        spacing = _val(cs, "tabSpacing", l.tab_spacing)
        if _val(cs, "tabsUseSpacing", 1, int):
            l.tab_spacing = spacing
        else:
            l.tab_spacing = 0.0
            l._lb_tab_spacing = spacing
    if cs.find("scanOpt") is not None:
        l.fill_group = "groups" if _val(cs, "scanOpt", "", str) == "byGroup" else l.fill_group
    if typ == "Image":
        if cs.find("interval") is None and _val(cs, "dpi", 0) > 0:
            l.interval = 25.4 / _val(cs, "dpi", 254.0)
        if cs.find("useDotCorrection") is not None or cs.find("dotWidth") is not None:
            l.dot_width = _val(cs, "dotWidth", 0.0) if _val(cs, "useDotCorrection", 1, int) else 0.0
    l.action = infer_action(l.mode, l.max_power)
    extra = _val(cs, "AxolBeamLayer", None, str) or _val(cs, "LaserwerkLayer", None, str)
    if extra:
        import json
        try:
            known = Layer.__dataclass_fields__
            for k, v in json.loads(extra).items():
                if k in known and k not in ("index", "mode"):
                    setattr(l, k, v)
        except (ValueError, TypeError):
            pass
    return l


def _sublayer_dict(l: Layer, main_priority=None) -> dict:
    from dataclasses import asdict
    base = asdict(Layer(l.index))
    d = {k: v for k, v in asdict(l).items() if k not in ("index", "sublayers") and v != base.get(k)}
    d["mode"] = l.mode
    d["action"] = l.action
    if d.get("priority") is not None and d["priority"] == main_priority:   # written for a sub-layer without own one
        d.pop("priority")
    return d


def load_lbrn(path: str) -> Document:
    """Reads layers, shapes, groups, notes and the material height. Anything not
    understood is listed in doc.import_notes (shown to the user), not dropped silently."""
    root = ET.parse(path).getroot()
    doc = Document()
    unknown: dict[str, int] = {}
    try:
        mh = float(root.get("MaterialHeight", 0) or 0)
        if mh > 0:                      # 0 = not set in the reference program: keep the measured value
            doc.thickness = mh
    except ValueError:
        pass
    n = root.find("Notes")
    if n is not None:
        doc.notes = n.get("Notes", "") or ""
        doc.notes_show = n.get("ShowOnLoad", "0") == "1"
    for el in root:
        if el.tag not in KNOWN_TOP:
            unknown[el.tag] = unknown.get(el.tag, 0) + 1
    seen: set[int] = set()
    for cs in [c for c in root if c.tag in ("CutSetting", "CutSetting_Img")]:
        for ch in cs:
            if ch.tag not in KNOWN_CUT:
                key = f"Ebenen-Einstellung „{ch.tag}“"
                unknown[key] = unknown.get(key, 0) + 1
        idx = _val(cs, "index", 0, int)
        if idx in doc.layers and idx in seen:       # same index again: a sub-layer of that layer
            main = doc.layers[idx]
            sl = layer_from_cut_setting(cs, sub=True, main_label=main.name or main.label)
            main.sublayers = list(main.sublayers or []) + [_sublayer_dict(sl, main.priority if main.priority is not None else idx)]
            continue
        l = layer_from_cut_setting(cs)
        seen.add(idx)
        doc.layers[idx] = l
    shapes: list[Shape] = []
    _shapes(root, (1, 0, 0, 1, 0, 0), shapes, unknown=unknown)
    for s in shapes:
        doc.add(s)
    doc.import_notes = [f"{n} × {k} nicht übernommen" for k, n in sorted(unknown.items())]
    return doc
