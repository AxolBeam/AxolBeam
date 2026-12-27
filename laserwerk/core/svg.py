"""Minimal SVG import: path, rect, circle, ellipse, line, polyline, polygon,
nested transforms. Stroke colour picks the layer (nearest palette colour).
Units: mm/cm/in/pt/px (96 dpi) from width/height + viewBox."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

from .document import PALETTE, Document, Shape
from .lbrn import _mul
from .curves import ellipse_subpath, quad_to_cubic, svg_arc_cubics

_NUM = r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?"
UNITS = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72, "pc": 25.4 / 6, "px": 25.4 / 96, "": 25.4 / 96}


def _len(s: str | None) -> float | None:
    if not s:
        return None
    m = re.match(rf"\s*({_NUM})\s*([a-z%]*)", s)
    if not m or m.group(2) == "%":
        return None
    return float(m.group(1)) * UNITS.get(m.group(2), 25.4 / 96)


def _transform(s: str | None):
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", s or ""):
        v = [float(x) for x in re.findall(_NUM, args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate":
            r = math.radians(v[0])
            c, si = math.cos(r), math.sin(r)
            t = (c, si, -si, c, 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX":
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewY":
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = _mul(m, t)
    return m


def _arc(p0, rx, ry, phi, large, sweep, p1, tol):
    if rx == 0 or ry == 0:
        return [p1]
    phi = math.radians(phi)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1 = cp * dx + sp * dy
    y1 = -sp * dx + cp * dy
    rx, ry = abs(rx), abs(ry)
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        rx *= math.sqrt(lam)
        ry *= math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    co = math.sqrt(max(0, num / den)) if den else 0
    if large == sweep:
        co = -co
    cx1, cy1 = co * rx * y1 / ry, -co * ry * x1 / rx
    cx = cp * cx1 - sp * cy1 + (p0[0] + p1[0]) / 2
    cy = sp * cx1 + cp * cy1 + (p0[1] + p1[1]) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(4, int(abs(dt) * max(rx, ry) / max(tol * 4, 0.05)))
    n = min(n, 720)
    out = []
    for i in range(1, n + 1):
        t = t1 + dt * i / n
        x, y = rx * math.cos(t), ry * math.sin(t)
        out.append((cp * x - sp * y + cx, sp * x + cp * y + cy))
    return out


def parse_d(d: str, tol: float = 0.05) -> list[dict]:
    """SVG path data → subpaths in curve form (curves.py); arcs become cubics."""
    toks = re.findall(rf"[MmLlHhVvCcSsQqTtAaZz]|{_NUM}", d or "")
    i, cmd = 0, None
    cur = (0.0, 0.0)
    start = cur
    prev_c = None      # last cubic control (for S) or quadratic control (for T)
    prev_kind = None
    subs: list[dict] = []
    sp = None

    def num():
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    def flag():
        """Arc flags may be written together with what follows ("1110" = 1, 1, 10)."""
        nonlocal i
        t = toks[i]
        if len(t) > 1 and t[0] in "01":
            toks[i] = t[1:]
            return int(t[0])
        i += 1
        return int(float(t))

    def flush(closed=False):
        nonlocal sp
        if sp and sp["segs"]:
            if closed:
                last = sp["segs"][-1]
                if math.dist((last[-2], last[-1]), tuple(sp["start"])) > 1e-9:
                    sp["segs"].append(["L", *sp["start"]])
            sp["closed"] = closed
            subs.append(sp)
        sp = None

    def seg(s_):
        nonlocal sp
        if sp is None:
            sp = {"start": list(cur), "segs": [], "closed": False}
        sp["segs"].append(list(s_))

    while i < len(toks):
        if re.match(r"[A-Za-z]", toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                flush(True)
                cur = start
                prev_c = prev_kind = None
                continue
        if cmd is None:
            break
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = cur if rel else (0.0, 0.0)
        if c == "M":
            flush()
            cur = (ox + num(), oy + num())
            start = cur
            cmd = "l" if rel else "L"
            prev_c = prev_kind = None
            continue
        if c == "L":
            p = (ox + num(), oy + num())
            seg(["L", *p]); cur = p; prev_kind = None
        elif c == "H":
            p = ((ox if rel else 0) + num(), cur[1])
            seg(["L", *p]); cur = p; prev_kind = None
        elif c == "V":
            p = (cur[0], (oy if rel else 0) + num())
            seg(["L", *p]); cur = p; prev_kind = None
        elif c in "CS":
            if c == "C":
                c1 = (ox + num(), oy + num())
            else:
                c1 = (2 * cur[0] - prev_c[0], 2 * cur[1] - prev_c[1]) if prev_kind == "C" else cur
            c2 = (ox + num(), oy + num())
            p = (ox + num(), oy + num())
            seg(["C", *c1, *c2, *p])
            prev_c, prev_kind, cur = c2, "C", p
        elif c in "QT":
            if c == "Q":
                q = (ox + num(), oy + num())
            else:
                q = (2 * cur[0] - prev_c[0], 2 * cur[1] - prev_c[1]) if prev_kind == "Q" else cur
            p = (ox + num(), oy + num())
            seg(quad_to_cubic(cur, q, p))
            prev_c, prev_kind, cur = q, "Q", p
        elif c == "A":
            rx, ry, phi = num(), num(), num()
            la, sw = flag(), flag()
            p = (ox + num(), oy + num())
            for s_ in svg_arc_cubics(cur, rx, ry, phi, int(la), int(sw), p):
                seg(s_)
            cur = p
            prev_kind = None
        else:
            i += 1
    flush()
    return subs


def _style(el, inherited: dict) -> dict:
    st = dict(inherited)
    for k in ("stroke", "fill", "display", "visibility", "opacity", "fill-opacity",
              "stroke-opacity", "clip-path", "mask"):
        if el.get(k):
            st[k] = el.get(k).strip()
    for decl in (el.get("style") or "").split(";"):
        if ":" in decl:
            k, v = decl.split(":", 1)
            st[k.strip().lower()] = v.split("!important")[0].strip()
    return st


def _hex(c: str | None):
    if not c or c == "none":
        return None
    c = c.strip()
    named = {"black": "#000000", "red": "#ff0000", "blue": "#0000ff", "green": "#008000", "lime": "#00ff00",
             "yellow": "#ffff00", "cyan": "#00ffff", "magenta": "#ff00ff", "orange": "#ffa500",
             "gray": "#808080", "grey": "#808080", "white": "#ffffff"}
    c = named.get(c.lower(), c)
    if re.match(r"^#[0-9a-fA-F]{3}$", c):
        c = "#" + "".join(ch * 2 for ch in c[1:])
    if re.match(r"^#[0-9a-fA-F]{6}$", c):
        return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
    m = re.match(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", c)
    if m:
        return tuple(int(v) for v in m.groups())
    return None


def nearest_layer(rgb) -> int:
    if rgb is None:
        return 0
    best, bi = 1e9, 0
    for i, h in enumerate(PALETTE):
        p = tuple(int(h[j:j + 2], 16) for j in (1, 3, 5))
        d = sum((a - b) ** 2 for a, b in zip(rgb, p))
        if d < best:
            best, bi = d, i
    return bi


def _invisible(value: str) -> bool:
    try:
        return float(value.strip().rstrip("%")) <= 0
    except ValueError:
        return False


def _unpainted(color):
    color = color.strip().lower()
    if color in ("none", "transparent") or re.fullmatch(r"#[\da-f]{3}0|#[\da-f]{6}00", color):
        return True
    alpha = re.fullmatch(r"(?:rgb|hsl)a?\([^)]*[/,]\s*([.\d]+%?)\s*\)", color)
    return bool(alpha and ("/" in color or color.count(",") == 3) and _invisible(alpha[1]))


def _coordinate(raw, scale, extent):
    """Return user units. Explicit physical lengths must survive viewport scaling."""
    if raw is None:
        return 0.0
    m = re.fullmatch(rf"\s*({_NUM})\s*([a-z%]*)\s*", raw.strip().lower())
    if not m:
        raise ValueError(f"Ungültiges SVG-Maß: {raw}")
    number, unit = float(m[1]), m[2]
    if unit in ("", "px"):
        return number
    if unit == "%" and extent:
        return number * extent / 100
    if unit not in UNITS:
        raise ValueError(f"Unbekannte SVG-Einheit: {unit}")
    return number * UNITS[unit] / scale


def load_svg(path: str) -> Document:
    """rect and circle/ellipse stay rectangles and ellipses (with corner radius),
    <g> with more than one shape becomes a group, <use> is resolved."""
    import uuid
    root = ET.parse(path).getroot()
    vb = [float(v) for v in re.findall(_NUM, root.get("viewBox", ""))]
    w_mm, h_mm = _len(root.get("width")), _len(root.get("height"))
    if len(vb) == 4:
        if vb[2] <= 0 or vb[3] <= 0:
            raise ValueError("Ungültige SVG-Zeichenfläche.")
        from .formats import PREFS as _P
        dpi = float(_P.get("svg_dpi", 96) or 96)
        sx = (w_mm / vb[2]) if w_mm else 25.4 / dpi
        sy = (h_mm / vb[3]) if h_mm else sx
        height_mm = h_mm or vb[3] * sy
        base = (sx, 0, 0, -sy, -vb[0] * sx, height_mm + vb[1] * sy)
    else:
        from .formats import PREFS as _P
        s = 25.4 / float(_P.get("svg_dpi", 96) or 96)
        height_mm = h_mm or 0
        base = (s, 0, 0, -s, 0, height_mm)
    sx, sy = base[0], -base[3]
    if not all(math.isfinite(v) and v > 0 for v in (sx, sy)):
        raise ValueError("Ungültiger SVG-Maßstab.")
    width = vb[2] if len(vb) == 4 else (w_mm or 0) / sx
    height = vb[3] if len(vb) == 4 else height_mm / sy
    doc = Document()
    doc.import_notes = []
    if any(el.tag.split("}")[-1] == "style" and
           re.search(r"(?:visibility|display|opacity|clip-path|mask)\s*:", el.text or "", re.I)
           for el in root.iter()):
        raise ValueError("SVG enthält CSS-Sichtbarkeitsregeln. Bitte sichtbare Konturen als Pfade exportieren.")
    by_id = {el.get("id"): el for el in root.iter() if el.get("id")}
    XL = "{http://www.w3.org/1999/xlink}href"

    def walk(el, xf, style, depth=0, in_use=False) -> list[Shape]:
        tag = el.tag.split("}")[-1]
        st = _style(el, style)
        if (st.get("display", "").lower() == "none" or _invisible(st.get("opacity", "1"))
                or tag in ("defs", "clipPath", "mask", "metadata", "title", "desc", "style")):
            return []
        if any(st.get(key, "none").lower() != "none" for key in ("clip-path", "mask")):
            note = "SVG: Maskierte oder beschnittene Objekte wurden ausgelassen. Bitte vor dem Import in Pfade umwandeln."
            if note not in doc.import_notes:
                doc.import_notes.append(note)
            return []
        if tag in ("rect", "circle", "ellipse", "line", "polygon", "polyline", "path"):
            if st.get("visibility", "").lower() in ("hidden", "collapse"):
                return []
            if all(_unpainted(st.get(k, default)) or
                   _invisible(st.get(k + "-opacity", "1"))
                   for k, default in (("fill", "black"), ("stroke", "none"))):
                return []
        if tag == "symbol" and not in_use:
            return []
        xf = _mul(xf, _transform(el.get("transform")))
        color = _hex(st.get("stroke")) or _hex(st.get("fill"))
        layer = nearest_layer(color)
        def f(k):
            if k in ("y", "y1", "y2", "cy", "ry", "height"):
                return _coordinate(el.get(k), sy, height)
            if k == "r":
                return _coordinate(el.get(k), sx, math.hypot(width, height) / math.sqrt(2))
            return _coordinate(el.get(k), sx, width)
        made: list[Shape] = []
        if tag == "path":
            sub = parse_d(el.get("d", ""))
            if sub:
                made.append(doc.add(Shape("path", layer, xf, {"subpaths": sub})))
        elif tag == "rect":
            x, y, w, h = f("x"), f("y"), f("width"), f("height")
            rx = el.get("rx")
            ry = el.get("ry")
            rx = f("rx") if rx is not None else (f("ry") if ry is not None else 0.0)
            ry = f("ry") if ry is not None else rx
            rx, ry = min(rx, w / 2), min(ry, h / 2)
            if w > 0 and h > 0:
                lx = _mul(xf, (1, 0, 0, 1, x + w / 2, y + h / 2))
                if abs(rx - ry) < 1e-9:
                    made.append(doc.add(Shape("rect", layer, lx, {"w": w, "h": h, "cr": rx})))
                else:      # elliptic corners: exact path
                    from .curves import arc_cubics
                    x0, y0, x1, y1 = -w / 2, -h / 2, w / 2, h / 2
                    segs = [["L", x1 - rx, y0]] + arc_cubics(x1 - rx, y0 + ry, rx, ry, 0, -math.pi / 2, math.pi / 2)
                    segs += [["L", x1, y1 - ry]] + arc_cubics(x1 - rx, y1 - ry, rx, ry, 0, 0, math.pi / 2)
                    segs += [["L", x0 + rx, y1]] + arc_cubics(x0 + rx, y1 - ry, rx, ry, 0, math.pi / 2, math.pi / 2)
                    segs += [["L", x0, y0 + ry]] + arc_cubics(x0 + rx, y0 + ry, rx, ry, 0, math.pi, math.pi / 2)
                    made.append(doc.add(Shape("path", layer, lx, {"subpaths": [
                        {"start": [x0 + rx, y0], "segs": segs, "closed": True}]})))
        elif tag in ("circle", "ellipse"):
            cx, cy = f("cx"), f("cy")
            rx = f("r") if tag == "circle" else f("rx")
            ry = f("r") if tag == "circle" else f("ry")
            if rx > 0 and ry > 0:
                made.append(doc.add(Shape("ellipse", layer, _mul(xf, (1, 0, 0, 1, cx, cy)), {"rx": rx, "ry": ry})))
        elif tag == "line":
            sub = [{"pts": [(f("x1"), f("y1")), (f("x2"), f("y2"))], "closed": False}]
            made.append(doc.add(Shape("path", layer, xf, {"subpaths": sub})))
        elif tag in ("polyline", "polygon"):
            v = [float(x) for x in re.findall(_NUM, el.get("points", ""))]
            if len(v) >= 4:
                sub = [{"pts": list(zip(v[0::2], v[1::2])), "closed": tag == "polygon"}]
                made.append(doc.add(Shape("path", layer, xf, {"subpaths": sub})))
        elif tag == "use" and depth < 20:
            ref = (el.get("href") or el.get(XL) or "").lstrip("#")
            tgt = by_id.get(ref)
            if tgt is not None and tgt is not el:
                uxf = _mul(xf, (1, 0, 0, 1, f("x"), f("y")))
                made += walk(tgt, uxf, st, depth + 1, in_use=True)
        for ch in el:
            made += walk(ch, xf, st, depth, in_use)
        if tag in ("g", "symbol", "use") and el is not root and len(made) > 1:
            gid = uuid.uuid4().hex[:8]
            for sh in made:
                sh.groups.insert(0, gid)
        return made

    walk(root, base, {})
    return doc
