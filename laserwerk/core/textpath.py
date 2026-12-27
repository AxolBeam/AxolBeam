"""Text to outlines via Qt's font engine (works without a window).

text_subpaths() gives real curves (lines and cubic Béziers) and knows the Text
Options: HSpace, VSpace (percent of the height), Align X / Align Y, Bold,
Italic, Upper Case, Welded, bending around a circle (Distort) and text on a path.
"""
from __future__ import annotations

import math

_app = None


def _ensure_app():
    global _app
    # Qt permits a single application per process. A font-only QGuiApplication
    # cannot later host widgets, even if QApplication.instance() returns it.
    from PySide6.QtWidgets import QApplication
    if QApplication.instance() is None:
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _app = QApplication([])


DEFAULTS = {"font": "Arial", "height": 25.0, "hspace": 0.0, "vspace": 0.0, "align_x": "middle",
            "align_y": "middle", "bold": False, "italic": False, "upper": False, "welded": False,
            "distort": False, "bend": 0.0, "on_path": None, "rtl": False}


OPTION_KEYS = ("hspace", "vspace", "align_x", "align_y", "bold", "italic", "upper", "welded",
               "distort", "bend", "on_path", "path_offset", "max_width", "squeeze", "rtl")


def shape_params(p: dict) -> dict:
    """Text options of a text shape. Old shapes (and imported ones) without options
    keep their former placement: left end of the baseline at the shape origin."""
    out = {"align_x": "left", "align_y": "baseline"}
    a = p.get("lbrn_attrs") or {}
    out["align_x"] = {"0": "left", "1": "middle", "2": "right"}.get(str(a.get("Ah", "0")), "left")
    if str(a.get("Weld", "0")) == "1":
        out["welded"] = True
    try:
        if float(a.get("LS", 0) or 0):
            out["hspace"] = float(a["LS"])
        if float(a.get("LnS", 0) or 0):
            out["vspace"] = float(a["LnS"])
    except (TypeError, ValueError):
        pass
    av = {"1": "bottom", "2": "middle", "3": "top"}.get(str(a.get("Av", "0")))
    if av:
        out["align_y"] = av
    fs = str(p.get("font_spec") or "").split(",")
    if len(fs) >= 6:
        if fs[4].strip().isdigit() and int(fs[4]) >= 63:
            out["bold"] = True
        if fs[5].strip() == "1":
            out["italic"] = True
    for k in OPTION_KEYS:
        if k in p:
            out[k] = p[k]
    return out


def _font(name, bold, italic):
    from PySide6.QtGui import QFont
    f = QFont(name)
    f.setPointSizeF(100.0)
    f.setBold(bool(bold))
    f.setItalic(bool(italic))
    return f


def _cap_scale(f, height):
    from PySide6.QtGui import QPainterPath
    probe = QPainterPath()
    probe.addText(0, 0, f, "H")
    cap = probe.boundingRect().height() or 1.0
    return height / cap


def _path_to_subpaths(path, s, dx=0.0, dy=0.0):
    """QPainterPath (y down) -> subpaths in mm (y up), curves kept."""
    out, cur = [], None
    i, n = 0, path.elementCount()
    while i < n:
        e = path.elementAt(i)
        x, y = e.x * s + dx, -e.y * s + dy
        if e.isMoveTo():
            if cur and cur["segs"]:
                out.append(cur)
            cur = {"start": [x, y], "segs": [], "closed": True}
            i += 1
        elif e.isLineTo():
            cur["segs"].append(["L", x, y])
            i += 1
        else:                                 # CurveTo + 2 data
            c2 = path.elementAt(i + 1)
            p3 = path.elementAt(i + 2)
            cur["segs"].append(["C", x, y, c2.x * s + dx, -c2.y * s + dy, p3.x * s + dx, -p3.y * s + dy])
            i += 3
    if cur and cur["segs"]:
        out.append(cur)
    for sp in out:                            # Qt closes with a line back to the start: keep it exact
        last = sp["segs"][-1]
        if math.dist((last[-2], last[-1]), sp["start"]) < 1e-9 and len(sp["segs"]) > 1:
            last[-2], last[-1] = sp["start"]
        elif math.dist((last[-2], last[-1]), sp["start"]) > 1e-9:
            sp["segs"].append(["L", sp["start"][0], sp["start"][1]])
    return out


def _has_complex(line: str) -> bool:
    """True when a line holds right-to-left letters (Hebrew, Arabic ...) or Arabic-type digits: those need the
    shaping and reordering of the text layout (joined letters, visual order)."""
    import unicodedata
    return any(unicodedata.bidirectional(c) in ("R", "AL", "AN", "RLE", "RLO", "RLI") for c in line)


def visual_order(line: str, rtl: bool) -> str:
    """Characters of a line in visual (left to right) order, for fonts without shaping (single-line fonts).
    Runs of right-to-left letters are reversed; with rtl the run order is reversed as well."""
    import unicodedata
    runs, cur, cur_r = [], "", None
    for c in line:
        b = unicodedata.bidirectional(c)
        r = True if b in ("R", "AL") else (False if b in ("L", "EN", "AN") else cur_r)   # neutral: keeps the run
        if cur and r != cur_r and r is not None and cur_r is not None:
            runs.append((cur, cur_r))
            cur = ""
        cur += c
        cur_r = r if r is not None else cur_r
    if cur:
        runs.append((cur, bool(cur_r)))
    if rtl:
        runs.reverse()
    return "".join(t[::-1] if r else t for t, r in runs)


def _shaped_line(f, s, line, rtl, x0, base, gap):
    """One line through the text layout (shaping, bidi): glyphs in visual order as
    (placeholder, subpaths, (x, baseline, advance)), plus the line width in mm."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainterPath, QTextLayout, QTextOption, QTransform
    lay = QTextLayout(line, f)
    opt = QTextOption()
    opt.setTextDirection(Qt.RightToLeft if rtl else Qt.LeftToRight)
    lay.setTextOption(opt)
    lay.beginLayout()
    ln = lay.createLine()
    ln.setLineWidth(1.0e7)
    ln.setPosition(QPointF(0, 0))
    lay.endLayout()
    base_y = ln.y() + ln.ascent()
    items = []
    for run in lay.glyphRuns():
        rf = run.rawFont()
        idx, pos = run.glyphIndexes(), run.positions()
        adv = rf.advancesForGlyphIndexes(idx)
        for g, ps, ad in zip(idx, pos, adv):
            items.append((ps.x(), ps.y() - base_y, ad.x(), rf.pathForGlyph(g)))
    items.sort(key=lambda t: t[0])
    out = []
    for i, (px, py, ad, gp) in enumerate(items):
        shifted = QTransform.fromTranslate(px, py).map(gp) if not gp.isEmpty() else QPainterPath()
        x = px * s + x0 + i * gap
        out.append(("", _path_to_subpaths(shifted, s, x0 + i * gap, base) if not gp.isEmpty() else [],
                    (x, base, ad * s)))
    width = ln.naturalTextWidth() * s + max(0, len(items) - 1) * gap
    return out, width


def glyphs(text: str, params: dict | None = None):
    """Laid-out glyphs: list of (char, subpaths in mm, (x_left, baseline_y, advance))
    before alignment, plus the line boxes."""
    _ensure_app()
    from PySide6.QtGui import QFontMetricsF, QPainterPath
    p = dict(DEFAULTS, **(params or {}))
    from . import singleline
    rtl = bool(p.get("rtl"))
    if singleline.is_single_line(p["font"]):          # Einlinienschrift: nur offene Mittellinien
        if rtl or _has_complex(text):
            text = "\n".join(visual_order(ln, rtl) for ln in text.split("\n"))
        return singleline.layout(text, p)
    if p["upper"]:
        text = text.upper()
    f = _font(p["font"], p["bold"], p["italic"])
    s = _cap_scale(f, float(p["height"]))
    fm = QFontMetricsF(f)
    size = float(p["height"])
    line_h = fm.lineSpacing() * s + size * float(p["vspace"]) / 100.0
    out, lines = [], []
    for li, line in enumerate(text.split("\n")):
        x = 0.0
        base = -li * line_h
        start = len(out)
        if rtl or _has_complex(line):                     # Hebrew / Arabic: shaping and bidi by the Qt layout
            gl_, width = _shaped_line(f, s, line, rtl, 0.0, base, size * float(p["hspace"]) / 100.0)
            out.extend(gl_)
            lines.append((start, len(out), width, base))
            continue
        for ch in line:
            gp = QPainterPath()
            gp.addText(0, 0, f, ch)
            adv = fm.horizontalAdvance(ch) * s
            out.append((ch, _path_to_subpaths(gp, s, x, base), (x, base, adv)))
            x += adv + size * float(p["hspace"]) / 100.0
        width = x - (size * float(p["hspace"]) / 100.0 if line else 0.0)
        lines.append((start, len(out), width, base))
    return out, lines, s, fm


def text_subpaths(text: str, font: str = "Arial", height: float = 25.0, params: dict | None = None) -> list[dict]:
    """Outlines of a text object in its own coordinates (curves)."""
    p = dict(DEFAULTS, **(params or {}))
    p["font"], p["height"] = font or p["font"], height or p["height"]
    gl, lines, s, fm = glyphs(text, p)
    if not gl:
        return []
    size = float(p["height"])
    # align: x per line; y over the whole block (cap height of the first line = top)
    top = size
    bottom = lines[-1][3]
    ay = {"bottom": -bottom, "top": -top, "middle": -(top + bottom) / 2, "baseline": 0.0}.get(p["align_y"], 0.0)
    placed = []
    for start, end, width, base in lines:
        ax = {"left": 0.0, "right": -width, "middle": -width / 2}.get(p["align_x"], -width / 2)
        for ch, subs, (x, b, adv) in gl[start:end]:
            from .curves import transform
            placed.append((ch, [transform(sp, (1, 0, 0, 1, ax, ay)) for sp in subs], (x + ax, b + ay, adv)))
    if p.get("on_path"):
        placed = _on_path(placed, p["on_path"], p)
    elif abs(float(p.get("bend") or 0.0)) > 1e-9:
        placed = _bend(placed, float(p["bend"]), bool(p["distort"]))
    subs = [sp for _, ss, _ in placed for sp in ss]
    mw = float(p.get("max_width") or 0.0)
    if mw > 0 and subs:                     # Max Width: shrink (Squeeze: only sideways)
        from .curves import subpath_bounds, transform
        bs = [subpath_bounds(sp) for sp in subs]
        x0, x1 = min(b[0] for b in bs), max(b[2] for b in bs)
        if x1 - x0 > mw:
            k = mw / (x1 - x0)
            ax = {"left": x0, "right": x1}.get(p.get("align_x"), (x0 + x1) / 2)
            ky = 1.0 if p.get("squeeze") else k
            subs = [transform(sp, (k, 0, 0, ky, ax * (1 - k), 0.0)) for sp in subs]
            placed = None
    from . import singleline
    if singleline.is_single_line(p["font"]):
        p = dict(p, welded=False)                     # offene Linien lassen sich nicht verschmelzen
    if p["welded"] and subs and placed is not None:
        from .geom import weld
        subs = weld([ss for _, ss, _ in placed if ss])
    elif p["welded"] and subs:
        subs = weld([[sp] for sp in subs])
    return subs


def _rigid(subs, x_mid, y_base, px, py, ang):
    """Move a glyph so its bottom middle (x_mid, y_base) sits at (px, py), turned by ang."""
    from .curves import transform
    c, s_ = math.cos(ang), math.sin(ang)
    xf = (c, s_, -s_, c, px - (c * x_mid - s_ * y_base), py - (s_ * x_mid + c * y_base))
    return [transform(sp, xf) for sp in subs]


def _bend(placed, radius, distort):
    """Bend the text around a circle (positive radius: arc bulges up, centre below)."""
    from .geom import map_subpath
    out = []
    R = radius
    for ch, subs, (x, b, adv) in placed:
        if distort:
            def fn(q, R=R):
                a = q[0] / R
                r = R + q[1] if R > 0 else R + q[1]
                return (r * math.sin(a), r * math.cos(a) - R)
            out.append((ch, [map_subpath(sp, fn, 0.02) for sp in subs], (x, b, adv)))
        else:
            xm = x + adv / 2
            a = xm / R
            r = R + b
            px, py = r * math.sin(a), r * math.cos(a) - R
            out.append((ch, _rigid(subs, xm, b, px, py, -a), (x, b, adv)))
    return out


def _on_path(placed, path_sp, p):
    """Each glyph on the path: its middle at the arc length of its x position, turned
    with the tangent. Align X sets where along the path the text runs; Align Y which
    part of the text sits on the line."""
    from .curves import flatten
    pts, closed = flatten(path_sp, 0.02)
    if closed:
        pts = pts + [pts[0]]
    if len(pts) < 2:
        return placed
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.dist(a, b))
    L = cum[-1]
    xs = [x for _, _, (x, _, _) in placed] + [x + adv for _, _, (x, _, adv) in placed]
    tx0, tx1 = min(xs), max(xs)
    width = tx1 - tx0
    start = {"left": 0.0, "right": L - width, "middle": (L - width) / 2}.get(p.get("align_x"), 0.0)
    try:
        start += float(p.get("path_offset") or 0.0)     # Offset: shift the text along the path
    except (TypeError, ValueError):
        pass
    import bisect

    def at(sv):
        sv = sv % L if closed and L > 0 else min(max(sv, 0.0), L)
        i = min(max(bisect.bisect_right(cum, sv) - 1, 0), len(pts) - 2)
        seg = cum[i + 1] - cum[i] or 1.0
        t = (sv - cum[i]) / seg
        a, b = pts[i], pts[i + 1]
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), math.atan2(b[1] - a[1], b[0] - a[0])
    out = []
    for ch, subs, (x, b, adv) in placed:
        xm = x + adv / 2
        (px, py), ang = at(start + (xm - tx0))
        # the alignment line (y = 0 after Align Y) runs on the path; each glyph keeps its height
        # above or below it, so Align Y and a second line work as on a straight baseline
        out.append((ch, _rigid(subs, xm, 0.0, px, py, ang), (x, b, adv)))
    return out


def text_polylines(text: str, font: str, height: float, tol: float = 0.05, params: dict | None = None):
    from .curves import flatten
    return [flatten(sp, tol) for sp in text_subpaths(text, font, height, params)]








def _invert(xf):
    a, b, c, d, e, f = xf
    det = a * d - b * c or 1e-12
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f))


def path_for_text(path_shape) -> dict | None:
    """First subpath of a shape in world coordinates (the line a text can follow)."""
    if path_shape is None or path_shape.kind in ("text", "bitmap"):
        return None
    from .geom import world_subpaths
    subs = world_subpaths(path_shape)
    return subs[0] if subs else None


def link_text_to_path(text_shape, path_shape) -> bool:
    world = path_for_text(path_shape)
    if world is None:
        return False
    from .curves import transform
    text_shape.params["path_ref"] = path_shape.id
    text_shape.params["on_path"] = transform(world, _invert(text_shape.xform))
    return True


def unlink_text(text_shape) -> bool:
    """Remove Path from Text: the text is straight again, its options stay."""
    had = "on_path" in text_shape.params or "path_ref" in text_shape.params
    text_shape.params.pop("on_path", None)
    text_shape.params.pop("path_ref", None)
    return had


def sync_text_paths(shapes, changed_ids=None) -> list:
    """Bring linked texts up to date with their paths. changed_ids: only texts whose path
    or which themselves are in this set (None: all). Returns the texts that changed."""
    from .curves import transform
    by_id = {s.id: s for s in shapes}
    out = []
    for t in shapes:
        if t.kind != "text":
            continue
        ref = t.params.get("path_ref")
        if not ref:
            continue
        if changed_ids is not None and ref not in changed_ids and t.id not in changed_ids:
            continue
        world = path_for_text(by_id.get(ref))
        if world is None:
            unlink_text(t)
            out.append(t)
            continue
        new = transform(world, _invert(t.xform))
        if not _close(new, t.params.get("on_path")):
            t.params["on_path"] = new
            out.append(t)
    return out


def _close(a, b, tol=1e-9) -> bool:
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    if len(a.get("segs", [])) != len(b.get("segs", [])) or bool(a.get("closed")) != bool(b.get("closed")):
        return False
    if any(abs(float(u) - float(v)) > tol for u, v in zip(a["start"], b["start"])):
        return False
    for s, q in zip(a["segs"], b["segs"]):
        if s[0] != q[0] or any(abs(float(u) - float(v)) > tol for u, v in zip(s[1:], q[1:])):
            return False
    return True


def remap_path_refs(shapes, id_map: dict) -> None:
    """After copying shapes: a copied text follows the copied path (if it was copied too)."""
    for s in shapes:
        ref = s.params.get("path_ref") if s.kind == "text" else None
        if ref and ref in id_map:
            s.params["path_ref"] = id_map[ref]
