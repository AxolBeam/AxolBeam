"""Interactive tools of stage 8 on the work area: Edit Nodes, Trim, Radius,
Tangent Circle, Warp / Deform and Text. Each tool gets press / move / release /
double / key / paint from the canvas while it is the active tool."""
from __future__ import annotations

import copy
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from ..core import geom, nodes as N
from ..core.curves import reverse
from ..core.document import Shape
from .shape_tools import IDENT, to_path


class _Tool:
    def __init__(self, win):
        self.win = win
        self.c = win.canvas

    # canvas callbacks; tools override what they need
    def press(self, pt, mods, button):
        pass

    def move(self, pt, mods, buttons):
        pass

    def release(self, pt, mods):
        pass

    def key(self, ev) -> bool:
        if ev.key() == Qt.Key_Escape:
            self.win.set_tool("select")
            return True
        return False

    def takes_key(self, ev) -> bool:
        """True when this key belongs to the tool, not to a menu shortcut (P, ., D ...)."""
        return ev.key() == Qt.Key_Escape

    def locked(self, s) -> bool:
        if s is not None and s.params.get("locked"):
            self.status("Gesperrte Form (Locked): erst entsperren")
            return True
        return False

    def tol(self):
        return self.c.click_px * self.c.px() * 1.5

    def vp(self, x, y):
        return self.c.mapFromScene(QPointF(x, y))

    def status(self, text):
        self.win.status_state.setText(text)
        self.win._tool_hint = self.win.status_state.text()   # (as shown: the label may translate)  # so it can be cleared when the tool or selection changes

    def _bake(self, s: Shape):
        """Edit in world coordinates: the transform goes into the curves."""
        if s.kind != "path":
            n = to_path(s)
            s.kind, s.params = n.kind, n.params
        if tuple(s.xform) != IDENT:
            s.params["subpaths"] = geom.world_subpaths(s)
            s.xform = IDENT

    def others_subpaths(self, exclude_id=None):
        out = []
        for s in self.win.doc.shapes:
            if s.id == exclude_id or s.kind == "bitmap" or not self.c.items_by_id.get(s.id, None) \
                    or not self.c.items_by_id[s.id].isVisible():
                continue
            out += geom.world_subpaths(s)
        return out

    def hit_segment(self, pt, shapes=None):
        """(shape, subpath index, segment index, distance, t, point) nearest to pt."""
        best = None
        for s in shapes if shapes is not None else self.win.doc.shapes:
            if s.kind == "bitmap":
                continue
            it = self.c.items_by_id.get(s.id)
            if it is None or not it.isVisible():
                continue
            b = s.bounds()
            r = self.tol()
            if b and not (b[0] - r <= pt.x() <= b[2] + r and b[1] - r <= pt.y() <= b[3] + r):
                continue
            for i, sp in enumerate(geom.world_subpaths(s)):
                for j in range(len(sp["segs"])):
                    d, t, q = N.nearest_on_segment(sp, j, (pt.x(), pt.y()))
                    if best is None or d < best[3]:
                        best = (s, i, j, d, t, q)
        if best and best[3] <= self.tol():
            return best
        return None


# ===================================================================== Edit Nodes
class NodeTool(_Tool):
    """Ctrl+`: nodes, handles, segments of one path. Keys while hovering:
    node D C S B (E at an open end), segment I M D L S A T."""

    def __init__(self, win):
        super().__init__(win)
        self.shape = None
        self.sel = set()               # {(subpath, node)}
        self.hover = None              # ("node", i, k) / ("handle", i, j, which) / ("seg", i, j, t)
        self.drag = None
        self.last_pt = None

    def enter(self):
        sel = self.c.selected_shapes()
        self.shape = sel[0] if len(sel) == 1 else None
        self.sel = set()
        if self.locked(self.shape):
            self.shape = None
            return
        if self.shape is not None and self.shape.kind != "path":
            self.status("Rechteck, Ellipse und Text erst in Pfade wandeln: Doppelklick darauf (oder Ctrl+Shift+C)")
        else:
            self.status("Knoten bearbeiten: Knoten ziehen; Tasten beim Überfahren D I M C S B L A T E")

    def leave(self):
        self.shape = None
        self.sel = set()
        self.drag = None

    # -------------------------------------------------------------- data
    def subs(self):
        if self.shape is None:
            return []
        return geom.world_subpaths(self.shape)

    def _store(self, subs, label):
        """Write new subpaths into the shape (first change of a drag = one undo step)."""
        s = self.shape
        if label:
            self.win.snapshot(label)
        self._bake(s)
        subs = [sp for sp in subs if sp and sp.get("segs")]
        if not subs:
            self.win.doc.shapes[:] = [x for x in self.win.doc.shapes if x.id != s.id]
            self.c.rebuild()
            self.shape = None
            self.sel = set()
        else:
            s.params["subpaths"] = subs
            self.c.refresh_shape(s)
            self.c.select_ids([s.id])
        self.win._selection_changed()
        self.c.viewport().update()

    # -------------------------------------------------------------- hit tests
    def find(self, pt):
        if self.shape is None:
            return None
        x, y, r = pt.x(), pt.y(), self.tol()
        subs = self.subs()
        best = None
        for i, sp in enumerate(subs):            # handles of selected nodes and their neighbours first
            for j, seg in enumerate(sp["segs"]):
                if seg[0] != "C":
                    continue
                for which, (hx, hy) in ((1, seg[1:3]), (2, seg[3:5])):
                    d = math.hypot(hx - x, hy - y)
                    if d <= r and (best is None or d < best[0]):
                        best = (d, ("handle", i, j, which))
        for i, sp in enumerate(subs):
            for k in range(N.count(sp) + (0 if sp.get("closed") else 0)):
                px, py = N.node_pos(sp, k)
                d = math.hypot(px - x, py - y)
                if d <= r and (best is None or d < best[0] + 1e-9 or best[1][0] == "handle" and d < best[0]):
                    best = (d, ("node", i, k))
        if best:
            return best[1]
        for i, sp in enumerate(subs):
            for j in range(len(sp["segs"])):
                d, t, q = N.nearest_on_segment(sp, j, (x, y))
                if d <= r and (best is None or d < best[0]):
                    best = (d, ("seg", i, j, t))
        return best[1] if best else None

    def _shape_at(self, pt):
        h = self.hit_segment(pt)
        if h:
            return h[0]
        it = self.c.shape_at(pt)
        return getattr(it, "shape_ref", None) if it is not None else None

    # -------------------------------------------------------------- mouse
    def press(self, pt, mods, button):
        if button != Qt.LeftButton:
            return
        h = self.find(pt)
        if h is None:
            s = self._shape_at(pt)
            if s is not None and s is not self.shape and self.locked(s):
                return
            if s is not None and s is not self.shape:
                self.shape = s
                self.sel = set()
                self.c.select_ids([s.id])
                if s.kind in ("rect", "ellipse", "text"):
                    self.status("Das ist ein Objekt (Rechteck, Ellipse oder Text): Doppelklick wandelt es in einen "
                                "bearbeitbaren Pfad")
                elif s.groups:
                    self.status("Gruppe: erst Ungroup (Ctrl+U), dann Knoten bearbeiten")
            elif s is None or s is self.shape:
                # empty spot: a selection frame picks the nodes inside it
                if not (mods & Qt.ShiftModifier):
                    self.sel = set()
                self.band = [(pt.x(), pt.y()), (pt.x(), pt.y()), bool(mods & Qt.ShiftModifier)]
            self.c.viewport().update()
            return
        if self.shape is not None and (self.shape.kind != "path" or self.shape.groups):
            self.status("Erst in Pfad wandeln (Doppelklick) bzw. Gruppe auflösen")
            return
        if h[0] == "node":
            key = (h[1], h[2])
            if mods & Qt.ShiftModifier:
                self.sel ^= {key}
            elif key not in self.sel:
                self.sel = {key}
        self.drag = {"hit": h, "start": (pt.x(), pt.y()), "orig": self.subs(), "moved": False, "last": key
                     if h[0] == "node" else None}
        self.c.viewport().update()

    def _constrain(self, x, y, mods):
        if not (mods & Qt.ShiftModifier) or self.drag is None:
            return x, y
        x0, y0 = self.drag["start"]
        dx, dy = x - x0, y - y0
        a = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
        L = math.hypot(dx, dy)
        return x0 + L * math.cos(a), y0 + L * math.sin(a)

    def move(self, pt, mods, buttons):
        self.last_pt = pt
        if getattr(self, "band", None) and buttons & Qt.LeftButton:
            self.band[1] = (pt.x(), pt.y())
            self.c.viewport().update()
            return
        d = self.drag
        if d is None or not (buttons & Qt.LeftButton):
            h = self.find(pt)
            if h != self.hover:
                self.hover = h
                self.c.viewport().update()
            return
        x, y, *_ = self.c.snap_point(pt.x(), pt.y(), mods & ~Qt.ShiftModifier,
                                     exclude_ids=(self.shape.id,) if self.shape else ())
        x, y = self._constrain(x, y, mods)
        dx, dy = x - d["start"][0], y - d["start"][1]
        if not d["moved"] and math.hypot(dx, dy) < self.c.px() * 2:
            return
        h = d["hit"]
        subs = copy.deepcopy(d["orig"])
        if h[0] == "node":
            for (i, k) in self.sel or {(h[1], h[2])}:
                px, py = N.node_pos(d["orig"][i], k)
                subs[i] = N.move_node(subs[i], k, px + dx, py + dy)
        elif h[0] == "handle":
            _, i, j, which = h
            subs[i] = N.move_handle(subs[i], j, which, x, y)
        else:
            _, i, j, t = h
            subs[i] = N.drag_segment(subs[i], j, t, dx, dy)
        self._store(subs, None if d["moved"] else "Edit Nodes")
        d["moved"] = True

    def release(self, pt, mods):
        band, self.band = getattr(self, "band", None), None
        if band is not None:
            (x0, y0), (x1, y1) = band[0], (pt.x(), pt.y())
            if self.shape is not None and self.shape.kind == "path" and abs(x1 - x0) + abs(y1 - y0) > 0:
                lo_x, hi_x, lo_y, hi_y = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
                hit = {(i, k) for i, sp in enumerate(self.subs()) for k in range(N.count(sp))
                       if lo_x <= N.node_pos(sp, k)[0] <= hi_x and lo_y <= N.node_pos(sp, k)[1] <= hi_y}
                self.sel = (self.sel | hit) if band[2] else hit
                self.status(f"{len(self.sel)} Knoten gewählt")
            self.c.viewport().update()
            return
        d, self.drag = self.drag, None
        if not d or not d["moved"] or d["hit"][0] != "node":
            return
        # drag an open end onto another open end: join
        i, k = d["hit"][1], d["hit"][2]
        subs = self.subs()
        sp = subs[i]
        if sp.get("closed") or k not in (0, len(sp["segs"])):
            return
        here = N.node_pos(sp, k)
        for i2, sp2 in enumerate(subs):
            if sp2.get("closed"):
                continue
            for k2 in (0, len(sp2["segs"])):
                if (i2, k2) == (i, k):
                    continue
                if math.dist(here, N.node_pos(sp2, k2)) <= self.tol():
                    if i2 == i:
                        joined = N.join_ends(sp, True, sp, False)
                        subs[i] = joined
                    else:
                        a_end = k == len(sp["segs"])
                        b_end = k2 == len(sp2["segs"])
                        # move the dragged end exactly onto the other
                        joined = N.join_ends(sp, a_end, sp2, b_end)
                        subs = [s for n, s in enumerate(subs) if n not in (i, i2)] + [joined]
                    self.sel = set()
                    self._store(subs, None)
                    self.status("Enden verbunden")
                    return

    def double(self, pt, mods):
        s = self._shape_at(pt)
        if self.locked(s):
            return
        if s is not None and s.kind in ("rect", "ellipse", "text"):
            self.win.snapshot("Convert to Path")
            n = to_path(s)
            s.kind, s.params = n.kind, n.params
            self.c.refresh_shape(s)
            self.shape = s
            self.c.select_ids([s.id])
            self.status("In Pfad gewandelt: Knoten können jetzt bearbeitet werden")
            self.c.viewport().update()

    # -------------------------------------------------------------- keys
    def takes_key(self, ev):
        if ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        return ev.key() in (Qt.Key_Escape, Qt.Key_Delete, Qt.Key_Backspace) or (
            self.shape is not None and ev.text().upper() in tuple("DICSBLATEM"))

    def key(self, ev):
        k = ev.key()
        if k == Qt.Key_Escape:
            if self.sel:
                self.sel = set()
                self.c.viewport().update()
                return True
            self.win.set_tool("select")
            return True
        if self.shape is None or self.shape.kind != "path":
            return False
        if self.shape.groups:                      # grouped shapes are locked against node edits
            self.status("Gruppe: erst Ungroup (Ctrl+U), dann Knoten bearbeiten")
            return True
        if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.sel:
            step = float(self.win.settings.value("nudge", 1.0)) * (0.1 if ev.modifiers() & Qt.ShiftModifier else 1)
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0.0)
            dy = {Qt.Key_Down: -step, Qt.Key_Up: step}.get(k, 0.0)
            subs = self.subs()
            for (i, n) in self.sel:
                x, y = N.node_pos(subs[i], n)
                subs[i] = N.move_node(subs[i], n, x + dx, y + dy)
            self._store(subs, "Knoten verschieben")
            return True
        h = self.hover if self.last_pt is None else self.find(self.last_pt)
        letter = {Qt.Key_D: "D", Qt.Key_I: "I", Qt.Key_M: "M", Qt.Key_C: "C", Qt.Key_S: "S", Qt.Key_B: "B",
                  Qt.Key_L: "L", Qt.Key_A: "A", Qt.Key_T: "T", Qt.Key_E: "E", Qt.Key_Delete: "DEL"}.get(k)
        if letter is None or ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
            return False
        return self.apply_key(letter, h)

    def apply_key(self, letter, h) -> bool:
        if self.shape is not None and self.shape.groups:
            self.status("Gruppe: erst Ungroup (Ctrl+U), dann Knoten bearbeiten")
            return False
        subs = self.subs()
        if letter == "DEL" or (letter == "D" and self.sel and (h is None or h[0] != "seg")):
            if not self.sel and h and h[0] == "node":
                self.sel = {(h[1], h[2])}
            if not self.sel:
                return False
            by_sub = {}
            for i, k in self.sel:
                by_sub.setdefault(i, []).append(k)
            for i, ks in by_sub.items():
                for k in sorted(ks, reverse=True):
                    if subs[i] is None:
                        break
                    subs[i] = N.delete_node(subs[i], k)
            self.sel = set()
            self._store([s for s in subs if s], "Knoten löschen")
            return True
        if h is None:
            return False
        if h[0] == "node":
            _, i, k = h
            sp = subs[i]
            if letter == "D":
                subs[i] = N.delete_node(sp, k)
                self._store([s for s in subs if s], "Knoten löschen")
            elif letter == "C":
                subs[i] = N.make_corner(sp, k)
                self._store(subs, "Ecke")
            elif letter == "S":
                subs[i] = N.make_smooth(sp, k)
                self._store(subs, "Glätten")
            elif letter == "B":
                subs[i:i + 1] = N.break_at_node(sp, k)
                self.sel = set()
                self._store(subs, "Trennen")
            elif letter == "E":
                if sp.get("closed") or k not in (0, len(sp["segs"])):
                    self.status("E: nur an einem offenen Ende")
                    return True
                at_end = k == len(sp["segs"])
                others = self.others_subpaths(self.shape.id) + [s for n, s in enumerate(subs) if n != i]
                e = geom.extend_to(sp, at_end, others)
                if e is None:
                    self.status("E: kein Pfad in Verlängerung gefunden")
                    return True
                subs[i] = e
                self._store(subs, "Verlängern")
            else:
                return False
            return True
        if h[0] == "seg":
            _, i, j, t = h
            sp = subs[i]
            if letter in ("I", "M"):
                subs[i] = N.insert_node(sp, j, t if letter == "I" else 0.5)
                self._store(subs, "Knoten einfügen")
            elif letter == "D":
                subs[i:i + 1] = N.delete_segment(sp, j)
                self.sel = set()
                self._store(subs, "Stück löschen")
            elif letter == "L":
                subs[i] = N.curve_to_line(sp, j)
                self._store(subs, "Kurve zu Linie")
            elif letter == "S":
                subs[i] = N.line_to_curve(sp, j)
                self._store(subs, "Linie zu Kurve")
            elif letter == "A":
                turn = N.align_rotation(N.segment_angle(sp, j))
                self.win.rotate_selection(turn)
                self.status(f"Ausgerichtet: um {turn:.2f}° gedreht")
            elif letter == "T":
                others = self.others_subpaths(self.shape.id) + [s for n, s in enumerate(subs) if n != i]
                d, tt, q = N.nearest_on_segment(sp, j, (self.last_pt.x(), self.last_pt.y())) \
                    if self.last_pt is not None else (0, t, None)
                pieces = geom.trim(sp, others, q or N.node_pos(sp, j))
                if pieces is None:
                    return True
                subs[i:i + 1] = pieces
                self.sel = set()
                self._store(subs, "Kürzen")
            else:
                return False
            return True
        return False

    # -------------------------------------------------------------- drawing
    def paint(self, p):
        band = getattr(self, "band", None)
        if band is not None:
            p.save()
            p.resetTransform()
            pen = QPen(QColor("#77aaff"), 1, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            a, b = self.vp(*band[0]), self.vp(*band[1])
            p.drawRect(QRectF(a, b).normalized())
            p.restore()
        if self.shape is None or self.shape.kind != "path":
            return
        p.save()
        p.resetTransform()
        subs = self.subs()
        hp = QPen(QColor("#77aaff"), 1)
        for i, sp in enumerate(subs):
            for j, seg in enumerate(sp["segs"]):
                if seg[0] == "C":
                    a = N.seg_start(sp, j)
                    b = (seg[5], seg[6])
                    p.setPen(hp)
                    p.drawLine(self.vp(*a), self.vp(seg[1], seg[2]))
                    p.drawLine(self.vp(*b), self.vp(seg[3], seg[4]))
                    for hx, hy in (seg[1:3], seg[3:5]):
                        q = self.vp(hx, hy)
                        p.setBrush(QColor("#77aaff"))
                        p.drawEllipse(q, 2.5, 2.5)
            n = N.count(sp)
            for k in range(n + (0 if sp.get("closed") else 0)):
                x, y = N.node_pos(sp, k)
                q = self.vp(x, y)
                end = not sp.get("closed") and k in (0, len(sp["segs"]))
                r = 4.5 if end or (sp.get("closed") and k == 0) else 3.5
                if (i, k) in self.sel:
                    col = QColor("#ff4040")
                elif sp.get("closed") and k == 0:
                    col = QColor("#40ff40")
                elif end and k == 0:
                    col = QColor("#008800")
                else:
                    col = QColor("#ffffff")
                p.setPen(QPen(QColor("#000000") if not (end and k == len(sp["segs"])) else QColor("#c0c0c0"), 1))
                p.setBrush(col)
                if N.is_smooth(sp, k):
                    p.drawEllipse(q, r, r)
                else:
                    p.drawRect(QRectF(q.x() - r, q.y() - r, 2 * r, 2 * r))
        h = self.hover
        if h and h[0] == "seg" and h[1] < len(subs):
            sp = subs[h[1]]
            seg = sp["segs"][h[2]]
            a = N.seg_start(sp, h[2])
            pen = QPen(QColor("#ffcc00"), 2)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            from ..core.curves import flatten
            one = {"start": list(a), "segs": [seg], "closed": False}
            pts = flatten(one, self.c.px())[0]
            for u, v in zip(pts, pts[1:]):
                p.drawLine(self.vp(*u), self.vp(*v))
        p.restore()


# ===================================================================== Trim
class TrimTool(_Tool):
    """Ctrl+K: click a stretch to remove it back to the next crossings. The rest
    is joined again (Ctrl: not joined); Shift keeps a copy of the original."""

    def enter(self):
        self.status("Trim: auf das Stück klicken, das weg soll (Ctrl: nicht verbinden, Shift: Kopie behalten)")

    def press(self, pt, mods, button):
        if button != Qt.LeftButton:
            return
        h = self.hit_segment(pt)
        if h is None:
            return
        s, i, j, d, t, q = h
        if s.params.get("locked"):
            self.status("Trim: gesperrte Form")
            return
        if s.groups:
            self.status("Trim: Gruppe erst auflösen (Ungroup, Ctrl+U)")
            return
        subs = geom.world_subpaths(s)
        sp = subs[i]
        others = self.others_subpaths(s.id) + [x for n, x in enumerate(subs) if n != i]
        pieces = geom.trim(sp, others, q)
        if pieces is None:
            return
        self.win.snapshot("Trim")
        if mods & Qt.ShiftModifier:
            # Shift keeps the removed stretch as a shape of its own
            gone = geom.trim_removed(sp, others, q)
            if gone is not None:
                keep = Shape("path", s.layer, IDENT, {"subpaths": [gone]})
                keep.groups = list(s.groups)
                for key in ("priority", "power_scale"):
                    if key in s.params:
                        keep.params[key] = s.params[key]
                self.win.doc.add(keep)
        if not (mods & Qt.ControlModifier) and len(pieces) > 1:
            pieces = geom.auto_join(pieces, 1e-6)
        rest = [x for n, x in enumerate(subs) if n != i] + pieces
        self._bake(s)
        if rest:
            s.params["subpaths"] = rest
        else:
            self.win.doc.shapes[:] = [x for x in self.win.doc.shapes if x.id != s.id]
        self.c.rebuild()
        self.win.layers.refresh()
        self.status("Trim: Stück entfernt")


# ===================================================================== Radius
class FilletTool(_Tool):
    """Radius / Fillet: click a corner (between two straight lines) to round it.
    Negative radius bites in; clicking an existing radius removes it with radius 0."""

    def enter(self):
        self.status(f"Radius: Ecke anklicken (Radius {self.win.fillet_radius():g} mm im Feld oben)")

    def press(self, pt, mods, button):
        if button != Qt.LeftButton:
            return
        r = self.win.fillet_radius()
        best = None
        for s in self.win.doc.shapes:
            if s.kind == "bitmap" or s.params.get("locked"):
                continue
            for i, sp in enumerate(geom.world_subpaths(s)):
                for k in range(N.count(sp)):
                    d = math.dist(N.node_pos(sp, k), (pt.x(), pt.y()))
                    if best is None or d < best[0]:
                        best = (d, s, i, k)
        hit = self.hit_segment(pt)
        if r == 0 and hit is not None and hit[0].kind == "path":
            s, i, j = hit[0], hit[1], hit[2]
            subs = geom.world_subpaths(s)
            if subs[i]["segs"][j][0] == "C":
                u = geom.unfillet(subs[i], j)
                if u is not None:
                    self.win.snapshot("Radius entfernen")
                    self._bake(s)
                    subs[i] = u
                    s.params["subpaths"] = subs
                    self.c.refresh_shape(s)
                    return
        if best is None or best[0] > self.tol() * 3:
            self.status("Radius: keine Ecke in der Nähe")
            return
        _, s, i, k = best
        subs = geom.world_subpaths(s)
        f = geom.fillet(subs[i], k, r)
        if f is None:
            self.status("Radius: zu groß für diese Ecke oder keine Ecke zwischen zwei Linien")
            return
        self.win.snapshot("Radius")
        self._bake(s)
        subs[i] = f
        s.params["subpaths"] = subs
        self.c.refresh_shape(s)


# ===================================================================== Tangent circle
class TangentTool(_Tool):
    """Generate Tangent Circle: three circles selected; all solutions are shown,
    a click makes the nearest one (Shift: several)."""

    def enter(self):
        self.circles = []
        for s in self.c.selected_shapes():
            if s.kind == "ellipse":
                a, b, c_, d, e, f = s.xform
                rx = s.params["rx"] * math.hypot(a, b)
                ry = s.params["ry"] * math.hypot(c_, d)
                if abs(rx - ry) < 1e-6 and abs(a * c_ + b * d) < 1e-9:
                    self.circles.append((e, f, rx))
        if len(self.circles) != 3:
            self.status("Tangentenkreis: genau drei Kreise wählen")
            self.sol = []
            return
        self.sol = [c for c in geom.tangent_circles(*self.circles) if c[2] > 1e-6]
        from ..core.curves import ellipse_subpath
        self.c.set_preview([ellipse_subpath(r, r, x, y) for x, y, r in self.sol])
        self.status(f"Tangentenkreis: {len(self.sol)} Lösungen, Klick auf eine (Shift: mehrere)")

    def press(self, pt, mods, button):
        if button != Qt.LeftButton or not getattr(self, "sol", None):
            return
        x, y, r = min(self.sol, key=lambda c: abs(math.dist((c[0], c[1]), (pt.x(), pt.y())) - c[2]))
        layer = self.win.current_layer if hasattr(self.win, "current_layer") else 0
        self.win.add_shapes([Shape("ellipse", layer, (1, 0, 0, 1, x, y), {"rx": r, "ry": r})])
        if not (mods & Qt.ShiftModifier):
            self.win.set_tool("select")


# ===================================================================== Warp / Deform
class WarpTool(_Tool):
    """Warp (4 corner handles) or Deform (4 x 4 handles) of the selection.
    Double click on a handle puts it back."""

    def __init__(self, win, deform=False):
        super().__init__(win)
        self.deform = deform

    def enter(self):
        sel = [s for s in self.c.selected_shapes() if s.kind != "bitmap"]
        if any(s.params.get("locked") for s in sel):
            self.status("Verzerren / Verformen: gesperrte Formen in der Auswahl, erst entsperren")
            sel = []
        self.shapes = sel
        self.drag = None
        self.started = False
        if not sel:
            self.status("Verzerren / Verformen: erst Formen wählen")
            self.box = None
            return
        b = self.win.doc.bounds(sel)
        self.box = b
        self.orig = {s.id: geom.world_subpaths(s) for s in sel}
        self.original = {s.id: (s.kind, copy.deepcopy(s.params), tuple(s.xform)) for s in sel}
        if self.deform:
            self.grid = geom.deform_identity(b)
        else:
            x0, y0, x1, y1 = b
            self.quad = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        self.status(("Verformen: 16 Anfasser ziehen" if self.deform else "Verzerren: Ecken ziehen") +
                    "; Doppelklick setzt einen Anfasser zurück, Esc beendet")

    def leave(self):
        self.box = None

    def handles(self):
        if not getattr(self, "box", None):
            return []
        if self.deform:
            return [((r, c), self.grid[r][c]) for r in range(4) for c in range(4)]
        return [(i, p) for i, p in enumerate(self.quad)]

    def _set(self, key, p):
        if self.deform:
            r, c = key
            self.grid[r][c] = p
        else:
            self.quad[key] = p

    def _home(self, key):
        x0, y0, x1, y1 = self.box
        if self.deform:
            return geom.deform_identity(self.box)[key[0]][key[1]]
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)][key]

    def apply(self):
        fn = (lambda q: geom.deform_point(q, self.box, self.grid)) if self.deform else \
            (lambda q: geom.warp_point(q, self.box, self.quad))
        at_home = all(math.dist(p, self._home(k)) < 1e-9 for k, p in self.handles())
        for s in self.shapes:
            if at_home:                       # every handle back home: give the original shape back
                s.kind, params, s.xform = self.original[s.id]
                s.params = copy.deepcopy(params)
                self.c.refresh_shape(s)
                continue
            subs = [geom.map_subpath(sp, fn, 0.02) for sp in self.orig[s.id]]
            self._bake(s)
            s.params["subpaths"] = subs
            self.c.refresh_shape(s)
        self.c.select_ids([s.id for s in self.shapes])

    def press(self, pt, mods, button):
        if button != Qt.LeftButton:
            return
        for key, (x, y) in self.handles():
            if math.dist((x, y), (pt.x(), pt.y())) <= self.tol() * 1.5:
                self.drag = key
                return

    def move(self, pt, mods, buttons):
        if self.drag is None or not (buttons & Qt.LeftButton):
            return
        if not self.started:
            self.win.snapshot("Deform" if self.deform else "Warp")
            self.started = True
        self._set(self.drag, (pt.x(), pt.y()))
        self.apply()
        self.c.viewport().update()

    def release(self, pt, mods):
        self.drag = None

    def double(self, pt, mods):
        for key, (x, y) in self.handles():
            if math.dist((x, y), (pt.x(), pt.y())) <= self.tol() * 1.5:
                if not self.started:
                    self.win.snapshot("Deform" if self.deform else "Warp")
                    self.started = True
                self._set(key, self._home(key))
                self.apply()
                self.c.viewport().update()
                return

    def key(self, ev):
        if ev.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter):
            self.win.set_tool("select")
            return True
        return False

    def paint(self, p):
        hs = self.handles()
        if not hs:
            return
        p.save()
        p.resetTransform()
        p.setPen(QPen(QColor("#33aaff"), 1, Qt.DashLine))
        if self.deform:
            for r in range(4):
                for c in range(3):
                    p.drawLine(self.vp(*self.grid[r][c]), self.vp(*self.grid[r][c + 1]))
                    p.drawLine(self.vp(*self.grid[c][r]), self.vp(*self.grid[c + 1][r]))
        else:
            for i in range(4):
                p.drawLine(self.vp(*self.quad[i]), self.vp(*self.quad[(i + 1) % 4]))
        p.setPen(QPen(QColor("#000000"), 1))
        p.setBrush(QColor("#33aaff"))
        for _, (x, y) in hs:
            q = self.vp(x, y)
            p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))
        p.restore()


# ===================================================================== Text
def _fld(s) -> str:
    """The parameter the text tool edits: the expression of a variable text, else the text."""
    return "format" if s.params.get("variable") else "text"


class TextTool(_Tool):
    """Ctrl+T: click sets the insertion point (or picks a text), typing goes onto
    the work area, Enter = new line, Backspace, Esc ends."""

    def enter(self):
        self.shape = None
        self.started = False
        sel = self.c.selected_shapes()
        if len(sel) == 1 and sel[0].kind == "text" and not sel[0].params.get("locked"):
            self.shape = sel[0]
            self.cursor = len(self.shape.params.get(_fld(self.shape), ""))
        self.status("Text: Klick setzt die Einfügemarke, dann tippen; Enter neue Zeile, Esc fertig")

    def leave(self):
        if self.shape is not None and not self.shape.params.get("text") and not self.shape.params.get("format"):
            self.win.doc.shapes[:] = [x for x in self.win.doc.shapes if x.id != self.shape.id]
            self.c.rebuild()
        self.shape = None

    def press(self, pt, mods, button):
        if button != Qt.LeftButton:
            return
        it = self.c.shape_at(pt)
        s = getattr(it, "shape_ref", None) if it is not None else None
        if s is not None and s.kind == "text":
            if self.locked(s):
                return
            self.shape = s
            self.started = False
            self.cursor = len(s.params.get(_fld(s), ""))
            self.c.select_ids([s.id])
            return
        self.leave()
        self.anchor = (pt.x(), pt.y())
        self.shape = None
        self.started = False
        self.c.viewport().update()

    def _new(self):
        opts = self.win.text_options_values()
        x, y = getattr(self, "anchor", (self.win.doc.width / 2, self.win.doc.height / 2))
        s = Shape("text", self.win.current_layer if hasattr(self.win, "current_layer") else 0,
                  (1, 0, 0, 1, x, y), dict(opts, text=""))
        if opts.get("var_mode", "normal") != "normal":     # Text Options Mode: a variable text
            s.params.update(variable=True, format="")
        self.win.doc.add(s)
        self.c._add_item(s)
        self.shape = s
        return s

    def takes_key(self, ev):
        m = ev.modifiers()
        if m & (Qt.ControlModifier | Qt.AltModifier) and not (m & Qt.ControlModifier and m & Qt.AltModifier):
            return False            # AltGr (Ctrl+Alt) types characters such as @ and {
        if ev.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Backspace):
            return True
        if self.shape is not None and ev.key() in (Qt.Key_Delete, Qt.Key_Left, Qt.Key_Right, Qt.Key_Home,
                                                   Qt.Key_End):
            return True          # while typing these edit the text, they never delete or move the shape
        t = ev.text()
        return bool(t) and t.isprintable()

    def key(self, ev):
        k = ev.key()
        if k == Qt.Key_Escape:
            self.win.set_tool("select")
            if self.shape is not None:
                self.c.select_ids([self.shape.id])
            return True
        text = ev.text()
        if ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier) and not (ev.modifiers() & Qt.AltModifier
                                                                             and ev.modifiers() & Qt.ControlModifier):
            return False
        s0 = self.shape
        cur0 = s0.params.get(_fld(s0), "") if s0 is not None else ""
        pos = min(getattr(self, "cursor", len(cur0)), len(cur0)) if s0 is not None else 0
        if s0 is not None and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End):
            self.cursor = {Qt.Key_Left: max(0, pos - 1), Qt.Key_Right: min(len(cur0), pos + 1),
                           Qt.Key_Home: 0, Qt.Key_End: len(cur0)}[k]
            self.c.viewport().update()
            return True
        delete = False
        if k in (Qt.Key_Return, Qt.Key_Enter):
            text = "\n"
        elif k == Qt.Key_Backspace:
            text = None
        elif k == Qt.Key_Delete:
            if s0 is None:
                return False
            text, delete = None, True
        elif not text or not text.isprintable():
            return False
        if not self.started:
            self.win.snapshot("Text")
            self.started = True
        s = self.shape or self._new()
        fld = _fld(s)                 # a variable text: typing edits its expression
        cur = s.params.get(fld, "")
        pos = min(getattr(self, "cursor", len(cur)), len(cur)) if s is s0 else len(cur)
        if delete:                                   # Entf: the character after the cursor
            s.params[fld] = cur[:pos] + cur[pos + 1:]
        elif text is None:                           # Backspace: the character before the cursor
            s.params[fld] = cur[:max(0, pos - 1)] + cur[pos:]
            pos = max(0, pos - 1)
        else:
            s.params[fld] = cur[:pos] + text + cur[pos:]
            pos += len(text)
        if fld == "format" and hasattr(self.win, "render_vartext"):
            s.params["text"] = self.win.render_vartext(s.params, s.layer)
        self.cursor = pos
        self.c.refresh_shape(s)
        self.c.select_ids([s.id])
        self.win.layers.refresh()
        return True

    def paint(self, p):
        if self.shape is not None:
            b = self.shape.bounds()
            if not b:
                return
            x, y = b[2] + 0.5, b[1]
            h = b[3] - b[1]
            t = self.shape.params.get("text", "")
            pos = min(getattr(self, "cursor", len(t)), len(t))
            if t and pos < len(t) and "\n" not in t:     # one line: cursor in proportion
                x = b[0] + (b[2] - b[0]) * pos / len(t)
        elif getattr(self, "anchor", None):
            x, y = self.anchor
            h = float(self.win.text_options_values().get("height", 25.0))
        else:
            return
        p.save()
        p.resetTransform()
        p.setPen(QPen(QColor("#ffee55"), 1.5))
        p.drawLine(self.vp(x, y), self.vp(x, y + h))
        p.restore()
