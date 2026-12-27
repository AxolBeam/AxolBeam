"""Bearbeiten II (stage 8): Convert to Path, booleans, weld, offset, path tools,
cut shapes, rubber band, resize slots, apply path to text, view style.

The interactive tools (Edit Nodes, Trim, Radius, Tangent Circle, Warp, Deform,
Text) live in canvas_tools.py; this mixin builds the menus and the dialogs.
"""
from __future__ import annotations

import copy
import math

from .dialog_actions import DialogActions
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
                               QFormLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout)

from .number_field import ExactSpin
from .texts import t as _txt
from .tips import msg_label
from ..core import geom
from ..core.curves import reverse, transform
from ..core.document import PALETTE, Shape

IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
CONVERTIBLE = ("rect", "ellipse", "text")


def path_shape(subs, layer, like: Shape | None = None) -> Shape:
    """A path shape from world subpaths, taking over groups and properties of `like`."""
    s = Shape("path", layer, IDENT, {"subpaths": [copy.deepcopy(sp) for sp in subs]})
    if like is not None:
        s.groups = list(like.groups)
        for k in ("priority", "power_scale"):
            if k in like.params:
                s.params[k] = like.params[k]
    return s


def local_curves(s: Shape) -> list[dict] | None:
    """Curve form in the shape's own coordinates (text too)."""
    subs = s.local_subpaths()
    if subs is None and s.kind == "text":
        from ..core.textpath import shape_params, text_subpaths
        p = s.params
        subs = text_subpaths(p.get("text", ""), p.get("font", "Arial"), p.get("height", 5.0), shape_params(p))
    return subs


def to_path(s: Shape) -> Shape:
    """In Pfad wandeln: same xform, the outline as editable curves (dimensions exact)."""
    if s.kind == "path":
        return s
    subs = local_curves(s) or []
    from ..core.curves import ellipse_subpath, to_curves
    a, b, c, d = s.xform[:4]
    if s.kind == "ellipse" and (abs(b) > 1e-12 or abs(c) > 1e-12):
        # turned or sheared: four arcs bulge out up to 2.7e-4 · r; 16 keep the size within 0.001 mm
        subs = [ellipse_subpath(s.params["rx"], s.params["ry"], max_step=math.pi / 8)]
    n = Shape("path", s.layer, s.xform, {"subpaths": [to_curves(sp) for sp in subs]})
    n.groups = list(s.groups)
    for k in ("priority", "power_scale", "locked"):
        if k in s.params:
            n.params[k] = s.params[k]
    return n


class ShapeToolsMixin:
    # ------------------------------------------------------------ menus
    def _build_shape_menus(self, em, am, tm, vm):
        A = self._act
        em.addSeparator()
        self.a_convert = A("Convert to Path", self.convert_to_path, "Ctrl+Shift+C")
        em.addAction(self.a_convert)
        em.addAction(A("Close Path", lambda: self.close_paths(None)))
        em.addAction(A("Close Selected Paths With Tolerance...", self.close_paths_dialog))
        em.addAction(A("Auto-Join Selected Shapes", self.auto_join_dialog, "Alt+J"))
        em.addAction(A("Optimize Selected Shapes...", self.optimize_dialog, "Alt+Shift+O"))
        em.addAction(A("Reverse Shape Direction", self.reverse_direction))
        am.addAction(A("Break Apart", self.break_apart, "Alt+B"))
        tm.addSeparator()
        tm.addAction(A("Edit Nodes", lambda: self.set_tool("nodes"), "Ctrl+`"))
        tm.addAction(A("Edit Text", lambda: self.set_tool("text"), "Ctrl+T"))
        tm.addAction(A("Trim Shapes", lambda: self.set_tool("trim"), "Ctrl+K"))
        tm.addAction(A("Radius / Fillet", lambda: self.set_tool("fillet")))
        self.a_offset = A("Offset Shapes...", self.offset_dialog, "Alt+O")
        tm.addAction(self.a_offset)
        bm = tm.addMenu("Boolean")
        self.a_weld = A("Weld", self.weld_selection, "Ctrl+W")
        bm.addAction(self.a_weld)
        bm.addAction(A("Boolean Union", lambda: self.boolean_selection("union"), "Alt++"))
        bm.addAction(A("Boolean Subtract", lambda: self.boolean_selection("subtract"), "Alt+-"))
        bm.addAction(A("Boolean Intersection", lambda: self.boolean_selection("intersect"), "Alt+*"))
        self.a_boolean = A("Boolean Assistant...", self.boolean_assistant, "Ctrl+B")
        bm.addAction(self.a_boolean)
        tm.addAction(A("Cut Shapes", self.cut_shapes, "Alt+Shift+C"))
        tm.addAction(A("Generate Tangent Circle", lambda: self.set_tool("tangent")))
        tm.addAction(A("Create rubber band outline", self.rubber_band))
        tm.addAction(A("Resize Slots in Selection...", self.resize_slots_dialog))
        tm.addAction(A("Warp Selection", lambda: self.set_tool("warp")))
        tm.addAction(A("Deform Selection", lambda: self.set_tool("deform")))
        self.a_path_text = A("Apply Path to Text", self.apply_path_to_text)
        tm.addAction(self.a_path_text)
        self.a_path_text_off = A("Remove Path from Text", self.remove_path_from_text)
        tm.addAction(self.a_path_text_off)
        vm.addSeparator()
        sm = vm.addMenu("View Style")
        g = QActionGroup(self)
        self.view_actions = {}
        for key, text in (("wire_coarse", "Wireframe / Coarse"), ("wire_smooth", "Wireframe / Smooth"),
                          ("fill_coarse", "Filled / Coarse"), ("fill_smooth", "Filled / Smooth")):
            a = QAction(text, self)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, k=key: self.set_view_style(k))
            g.addAction(a)
            sm.addAction(a)
            self.view_actions[key] = a
        vm.addAction(A("Toggle Wireframe / Filled", self.toggle_wireframe, "Alt+Shift+W"))
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence("Alt+W"), self, activated=self.toggle_wireframe)
        self.set_view_style(self.settings.value("view_style", "fill_smooth"), save=False)

    def _init_stage8_tools(self):
        from PySide6.QtWidgets import QToolBar
        from .canvas_tools import FilletTool, NodeTool, TangentTool, TextTool, TrimTool, WarpTool
        from .text_options import ShapePropertiesPanel, TextOptionsBar
        from .theme import icon
        c = self.canvas
        c.ext_tools = {"nodes": NodeTool(self), "trim": TrimTool(self), "fillet": FilletTool(self),
                       "tangent": TangentTool(self), "warp": WarpTool(self), "deform": WarpTool(self, True),
                       "text": TextTool(self)}
        # tool buttons next to the drawing tools
        tb = next((t for t in self.findChildren(QToolBar) if t.objectName() == "tools"), None)
        grp = self.tool_actions["select"].actionGroup()
        for name, label in (("nodes", "Edit Nodes (Ctrl+`)"), ("text", "Text (Ctrl+T)"), ("trim", "Trim (Ctrl+K)"),
                            ("fillet", "Radius / Fillet")):
            a = QAction(label.split(" (")[0], self)
            a.setToolTip(label)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, n=name: self.set_tool(n))
            if grp is not None:
                grp.addAction(a)
            if tb is not None:
                tb.addAction(a)
            self.tool_actions[name] = a
        # Text Options and tool options
        self.text_bar = TextOptionsBar(self)
        self.addToolBarBreak(Qt.TopToolBarArea)
        self.addToolBar(Qt.TopToolBarArea, self.text_bar)
        self.text_bar.changed.connect(self.apply_text_options)
        self.text_bar.committed.connect(self.close_merge)
        self.text_bar.setEnabled(False)
        self.tool_bar = QToolBar("Tool Options", self)
        self.tool_bar.setObjectName("tooloptions")
        from PySide6.QtWidgets import QLabel
        self.tool_bar.addWidget(QLabel(" Radius "))
        self.radius_spin = ExactSpin()
        self.radius_spin.setRange(-1000.0, 1000.0)
        self.radius_spin.setDecimals(3)
        self.radius_spin.setSuffix(" mm")
        self.radius_spin.setValue(float(self.settings.value("fillet_radius", 2.0)))
        self.radius_spin.valueChanged.connect(lambda v: self.settings.setValue("fillet_radius", v))
        self.tool_bar.addWidget(self.radius_spin)
        self.addToolBar(Qt.TopToolBarArea, self.tool_bar)
        self.tool_bar.hide()
        # Shape Properties window: behind Cuts / Layers
        self.shape_props = ShapePropertiesPanel()
        self.shape_props.edited.connect(self.apply_shape_property)
        d = self._dock("Shape Properties", self.shape_props)
        layers_dock = next((x for x in self.findChildren(QDockWidget) if x.widget() is self.layers), None)
        if layers_dock is not None:
            self.tabifyDockWidget(layers_dock, d)
            layers_dock.raise_()
        if hasattr(self, "window_menu"):
            self.window_menu.addAction(d.toggleViewAction())
        c.selectionChanged.connect(self._stage8_selection)
        self._stage8_selection()
        # context menu of the work area (selection tool)
        from PySide6.QtCore import QObject
        c.setContextMenuPolicy(Qt.CustomContextMenu)
        c.customContextMenuRequested.connect(self._canvas_context_menu)
        self._ctx_tool = None

        class _RightPress(QObject):
            def __init__(s, host):
                super().__init__(host)
                s.host = host

            def eventFilter(s, obj, ev):
                from PySide6.QtCore import QEvent
                if ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.RightButton:
                    s.host._ctx_tool = s.host.canvas.tool   # tool at the press (line tool ends on it)
                return False
        self._right_filter = _RightPress(self)
        c.viewport().installEventFilter(self._right_filter)

    def fillet_radius(self) -> float:
        return self.radius_spin.value()

    def text_options_values(self) -> dict:
        return self.text_bar.values()

    def _stage8_tool_changed(self, name):
        self.text_bar.setEnabled(name == "text" or any(s.kind == "text" for s in self.canvas.selected_shapes()))
        self.tool_bar.setVisible(name == "fillet")

    def _stage8_selection(self):
        sel = self.canvas.selected_shapes()
        from PySide6.QtWidgets import QApplication
        fw = QApplication.focusWidget()
        in_bar = fw is not None and self.text_bar.isAncestorOf(fw)
        in_props = fw is not None and self.shape_props.isAncestorOf(fw)
        if not sel and (in_bar or in_props):
            # a shape is being redrawn after a change from the bar / panel: its selection comes
            # back at once; hiding the field now would take the focus away while typing
            return
        self.shape_props.show_for(sel)
        texts = [s for s in sel if s.kind == "text"]
        if texts and not in_bar:
            self.text_bar.load(texts[0].params)
        self.text_bar.setEnabled(bool(texts) or self.canvas.tool == "text")

    def apply_text_options(self, vals: dict):
        texts = [s for s in self.canvas.selected_shapes() if s.kind == "text"]
        if any(s.params.get("locked") for s in texts):
            self.status_state.setText(_txt("edit.locked", what=_txt("edit.text_options")))
            texts = [s for s in texts if not s.params.get("locked")]
        if not texts:
            return
        # one undo step per change; only further typing in the same field joins it
        bar = self.text_bar
        key = getattr(bar, "last_key", None)
        merge = f"textopts:{key}" if key and getattr(bar, "typing", False) else None
        if merge is None:
            self.close_merge()
        self.snapshot("Text Options", merge=merge)
        vals = dict(vals)
        mode = vals.pop("var_mode", None)       # only the Mode field itself changes the text mode
        for s in texts:
            s.params.update(vals)
            if key == "var_mode" and mode is not None and hasattr(self, "render_vartext"):
                from .tools12_ui import set_var_mode
                set_var_mode(s, mode)
                if s.params.get("variable"):
                    s.params["text"] = self.render_vartext(s.params, s.layer)
            self.canvas.refresh_shape(s)
        self.canvas.select_ids([s.id for s in self.canvas.selected_shapes()] or [s.id for s in texts])
        self._selection_changed()
        self.drop_noop_step()

    def apply_shape_property(self, key, value):
        """A value from Shape Properties for all shown shapes (one undo step per change)."""
        from ..core import edit as E
        items = self.canvas.items_by_id
        sel = [items[s.id].shape_ref for s in self.shape_props.shapes if s.id in items]
        if not sel:
            return
        todo = sel if key == "locked" else [s for s in sel if not s.params.get("locked")]
        if len(todo) < len(sel):
            self.status_state.setText(_txt("edit.locked", what=_txt("edit.selection")))
        if not todo:
            self.shape_props.show_for(sel)
            return
        self.close_merge()
        self.snapshot("Shape Properties")
        for s in todo:
            p = s.params
            t = E.shape_type(s)
            if key in ("width", "height"):
                a, b, c, d = s.xform[:4]
                ax, ay = math.hypot(a, b), math.hypot(c, d)
                if t == "rect" and ax > 1e-12 and ay > 1e-12:
                    # own size: the corner radius stays round (no scaling of the matrix)
                    p["w" if key == "width" else "h"] = float(value) / (ax if key == "width" else ay)
                elif t == "ellipse" and ax > 1e-12 and ay > 1e-12:
                    p["rx" if key == "width" else "ry"] = float(value) / 2 / (ax if key == "width" else ay)
                else:
                    bb = s.bounds()
                    if bb:
                        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
                        w, h = bb[2] - bb[0], bb[3] - bb[1]
                        if key == "width" and w > 1e-9:
                            s.scale_about(value / w, 1.0, cx, cy)
                        elif key == "height" and h > 1e-9:
                            s.scale_about(1.0, value / h, cx, cy)
            elif key == "cr":
                if s.kind == "rect":
                    p["cr"] = float(value)
            elif key in ("sides", "points"):
                E.set_prim(s, **{key: int(value)})
            elif key in ("ratio", "bulge"):
                E.set_prim(s, **{key: float(value)})
            elif key == "priority":
                p["priority"] = int(value)
            elif key == "power_scale":
                p["power_scale"] = float(value)
            elif key == "locked":
                p["locked"] = bool(value)
            elif key == "path_offset":
                if s.kind == "text":
                    p["path_offset"] = float(value)
            elif key == "var_offset":
                if s.kind == "text":
                    p["var_offset"] = int(value)
                    if p.get("variable") and hasattr(self, "render_vartext"):
                        p["text"] = self.render_vartext(p, s.layer)
            elif key in ("gamma", "contrast", "brightness", "enh_radius", "enh_amount", "denoise"):
                if s.kind == "bitmap":
                    p[key] = float(value)
            else:
                p[key] = value
            self.canvas.refresh_shape(s)
        self.drop_noop_step()
        self._selection_changed()
        self.shape_props.show_for(sel)
        if key == "path_offset" and any(s.kind == "text" for s in sel):
            self.text_bar.load(next(s for s in sel if s.kind == "text").params)

    # ------------------------------------------------------------ helpers
    def _replace(self, label, old, new, select=True, snapshot=True):
        """One undo step: old shapes go, new ones come (in place of the first old one)."""
        if snapshot:
            self.snapshot(label)
        ids = {s.id for s in old}
        pos = min([i for i, s in enumerate(self.doc.shapes) if s.id in ids], default=len(self.doc.shapes))
        self.doc.shapes[:] = [s for s in self.doc.shapes if s.id not in ids]
        self.doc.shapes[pos:pos] = list(new)
        self.canvas.rebuild()
        if select:
            self.canvas.select_ids([s.id for s in new])
        self.layers.refresh()
        self._selection_changed()
        self.status_state.setText(f"{label}: fertig")     # replaces any stale message; callers may override

    def _need(self, label, n=1, kinds=None):
        sel = self.ordered_selection()
        if len(sel) < n:
            self.status_state.setText(f"{label}: mindestens {n} Form{'en' if n > 1 else ''} wählen")
            return None
        if any(s.params.get("locked") for s in sel):
            self.status_state.setText(_txt("edit.locked", what=msg_label(label)))
            return None
        return sel

    # ------------------------------------------------------------ 8.5 convert
    def convert_to_path(self):
        sel = self._need("Convert to Path")
        if not sel:
            return
        from ..core.edit import prim_of
        todo = [s for s in sel if s.kind in CONVERTIBLE or prim_of(s) is not None]
        if not todo:
            self.status_state.setText("In Pfad wandeln: Auswahl ist schon Pfad")
            return
        self.snapshot("Convert to Path")
        for s in todo:
            if s.kind == "path":                 # polygon / star: drop the definition
                n = copy.deepcopy(s)
                n.params.pop("prim", None)
            else:
                n = to_path(s)
            i = self.doc.shapes.index(s)
            n.id = s.id
            self.doc.shapes[i] = n
        self.canvas.rebuild()
        self.canvas.select_ids([s.id for s in sel])
        self._selection_changed()
        self.status_state.setText(f"{len(todo)} Formen in Pfade gewandelt")

    # ------------------------------------------------------------ 8.4.1 path tools
    def break_apart(self):
        sel = self._need("Break Apart")
        if not sel:
            return
        new = []
        for s in sel:
            subs = geom.world_subpaths(s)
            if len(subs) > 1:
                parts = [[sp] for sp in subs]
            else:
                parts = [[p] for sp in subs for p in geom.break_apart(sp)]
            new += [path_shape(p, s.layer, s) for p in parts]    # parts keep layer, group, priority, power scale
        self._replace("Break Apart", sel, new)
        self.status_state.setText(f"Auftrennen: {len(new)} Teile")

    def _ask_float(self, title, label, value, lo=0.0, hi=1000.0, dec=2, suffix=" mm"):
        if self._no_prompts():
            return value
        from PySide6.QtWidgets import QInputDialog
        v, ok = QInputDialog.getDouble(self, title, label, value, lo, hi, dec)
        return (value if v == round(value, dec) else v) if ok else None

    def auto_join_dialog(self, tol=None):
        sel = self._need("Auto-Join")
        if not sel:
            return
        tol = tol if tol is not None else self._ask_float("Auto-Join", "Toleranz (mm)", 0.05, 0.0, 100.0)
        if tol is None:
            return
        # only paths of the same layer are joined; results take layer and properties of the first shape of that layer
        by_layer: dict = {}
        for s in sel:
            by_layer.setdefault(s.layer, ([], s))[0].extend(geom.world_subpaths(s))
        new, n_in = [], 0
        for layer, (subs, first) in by_layer.items():
            n_in += len(subs)
            new += [path_shape([sp], layer, first) for sp in geom.auto_join(subs, tol)]
        self._replace("Auto-Join", sel, new)
        self.status_state.setText(f"Automatisch verbinden: {n_in} Stücke -> {len(new)} Formen")

    def close_paths(self, tol):
        sel = self._need("Close Path")
        if not sel:
            return
        changed, new = 0, []
        for s in sel:
            subs = []
            for sp in geom.world_subpaths(s):
                if not sp.get("closed"):
                    c = geom.close_path(sp, float("inf") if tol is None else tol)
                    if c is not None:
                        sp, changed = c, changed + 1
                subs.append(sp)
            new.append(path_shape(subs, s.layer, s))
        if not changed:
            self.status_state.setText(_txt("edit.nothing_to_close") if tol is None else
                                       _txt("edit.nothing_to_close_tol", tol=f"{tol:g}"))
            return
        self._replace("Close Path", sel, new)
        self.status_state.setText(f"{changed} Pfade geschlossen")

    def close_paths_dialog(self, tol=None):
        tol = tol if tol is not None else self._ask_float("Close Paths", "Toleranz (mm)", 0.5, 0.0, 100.0)
        if tol is not None:
            self.close_paths(tol)

    def reverse_direction(self):
        sel = self._need("Reverse")
        if not sel:
            return
        # rect and ellipse are symmetric about their own x axis: mirroring the local frame keeps the
        # shape (and its editable size) but turns the burn direction round. Everything else becomes a path.
        flipped = [s for s in sel if s.kind in ("rect", "ellipse")]
        self.snapshot("Reverse Shape Direction")
        for s in flipped:
            a, b, c, d, e, f = s.xform
            s.xform = (a, b, -c, -d, e, f)
        rest = [s for s in sel if s not in flipped]
        if rest:
            before = {x.id for x in self.doc.shapes}
            self._replace("Reverse Shape Direction", rest,
                          [path_shape([reverse(sp) for sp in geom.world_subpaths(s)], s.layer, s) for s in rest],
                          snapshot=False)
            self.canvas.select_ids([s.id for s in flipped] + [x.id for x in self.doc.shapes if x.id not in before])
            self._selection_changed()
        else:
            self.canvas.rebuild()
            self.canvas.select_ids([s.id for s in sel])
            self._selection_changed()
        self.status_state.setText("Richtung umkehren: fertig")

    def optimize_dialog(self, dlg=None):
        sel = self._need("Optimize")
        if not sel:
            return None
        dlg = dlg or OptimizeDialog(self, sel)
        if not (self._no_prompts() or dlg.exec()):
            return dlg
        self._replace("Optimize Shapes", sel, dlg.result_shapes())
        return dlg

    # ------------------------------------------------------------ 8.2 offset
    def offset_dialog(self, dlg=None):
        sel = self._need("Offset")
        if not sel:
            return None
        dlg = dlg or OffsetDialog(self, sel)
        ok = self._no_prompts() or dlg.exec()
        self.canvas.set_preview(None)
        if not ok:
            return dlg
        res = dlg.compute()
        if not res:
            self.status_state.setText("Versatz: kein Ergebnis (Abstand zu groß)")
            return dlg
        new = [path_shape([sp], sel[0].layer) for sp in res]
        if dlg.optimize.isChecked():
            new = [path_shape([geom.simplify(sp, 0.01)], s.layer) for s in new for sp in s.params["subpaths"]]
        self.snapshot("Offset")
        if dlg.delete_orig.isChecked():
            ids = {s.id for s in sel}
            self.doc.shapes[:] = [s for s in self.doc.shapes if s.id not in ids]
        for s in new:
            self.doc.add(s)
        self.canvas.rebuild()
        self.canvas.select_ids([s.id for s in (new if dlg.select_result.isChecked() else
                                               ([] if dlg.delete_orig.isChecked() else sel))])
        self.layers.refresh()
        self._selection_changed()
        self.status_state.setText(f"Versatz: {len(new)} Formen erzeugt")
        return dlg

    # ------------------------------------------------------------ 8.3 booleans
    def _boolean_refuse(self, key: str):
        ""
        from .hint import show_hint
        text = _txt(key)
        self.status_state.setText(text)
        view = self.canvas.viewport()
        show_hint(view, text, view.mapToGlobal(QPoint(view.width() // 2 - 190, view.height() // 3)))
        return None

    def _boolean_objects(self) -> list[list] | None:
        """The selected shapes in their order, a group as one. None (and a note) if they do not fit."""
        sel = self.ordered_selection()
        objs = _objects(sel)
        if len(objs) < 2:
            return self._boolean_refuse("bool.one_group" if len(sel) > 1 else "bool.two")
        if any(s.params.get("locked") for s in sel):
            return self._boolean_refuse("bool.locked")
        if any(s.kind == "image" for s in sel):
            return self._boolean_refuse("bool.image")
        if not all(_closed(s) for s in sel):
            return self._boolean_refuse("bool.open")
        return objs

    def boolean_selection(self, op, objs=None):
        """All of them joined, what all have in common, or everything else taken from the first one."""
        objs = objs or self._boolean_objects()
        if not objs:
            return False
        res = _boolean_result(op, objs)
        if not res:                             # nothing would be left: the shapes stay as they are
            self._boolean_refuse("bool.empty")
            return False
        old = [s for o in objs for s in o]
        new = path_shape(res, old[0].layer, old[0])
        ids = {s.id for s in old}
        left = {g for s in self.doc.shapes if s.id not in ids for g in s.groups}
        new.groups = [g for g in new.groups if g in left]       # a group that went into it is gone
        self._replace({"union": "Boolean Union", "subtract": "Boolean Subtract",
                       "intersect": "Boolean Intersection", "xor": "Boolean XOR"}.get(op, op), old, [new])
        return True

    def weld_selection(self):
        sel = self._need("Weld", 2)
        if not sel:
            return
        groups = [geom.world_subpaths(s) for s in sel]
        if not all(sp.get("closed") for g in groups for sp in g):
            self.status_state.setText("Verschweißen: nur geschlossene Formen")
            return
        res = geom.weld(groups)
        self._replace("Weld", sel, [path_shape(res, sel[0].layer, sel[0])])

    def boolean_assistant(self, dlg=None):
        objs = dlg.objects if dlg is not None else self._boolean_objects()
        if not objs:
            return None
        dlg = dlg or BooleanAssistant(self, *objs)
        ok = self._no_prompts() or dlg.exec()
        self.canvas.set_preview(None)
        if ok:
            self.boolean_selection(dlg.op(), dlg.order())
        return dlg

    # ------------------------------------------------------------ 8.4.3
    def cut_shapes(self):
        sel = self._need("Cut Shapes", 2)
        if not sel:
            return
        cutter = sel[-1]
        csubs = geom.world_subpaths(cutter)
        if not all(sp.get("closed") for sp in csubs):
            self.status_state.setText("Formen schneiden: die zuletzt gewählte Form muss geschlossen sein")
            return
        import uuid
        g_in, g_out = uuid.uuid4().hex[:8], uuid.uuid4().hex[:8]
        new = []
        for s in sel[:-1]:
            subs = geom.world_subpaths(s)
            if self.doc.layer(s.layer).mode not in ("fill", "offset"):
                # Line layers: only the outline is cut, the parts stay open (no doubled cut edge)
                subs = [dict(sp, closed=False) for sp in subs]
            closed = [sp for sp in subs if sp.get("closed")]
            opened = [sp for sp in subs if not sp.get("closed")]
            inside = (geom.boolean("intersect", closed, csubs) if closed else []) + \
                geom.clip_open(opened, csubs, True)
            outside = (geom.boolean("subtract", closed, csubs) if closed else []) + \
                geom.clip_open(opened, csubs, False)
            for res, gid in ((inside, g_in), (outside, g_out)):
                if res:
                    n = path_shape(res, s.layer, s)
                    n.groups = [gid]
                    new.append(n)
        self._replace("Cut Shapes", sel, new)
        self.status_state.setText(f"Formen schneiden: {len(new)} Teile (innen und außen je eine Gruppe)")

    def rubber_band(self):
        sel = self._need("Rubber band")
        if not sel:
            return
        pts = [p for s in sel for pl, _ in s.polylines(0.05) for p in pl]
        if len(pts) < 3:
            return
        hull = geom.rubber_band(pts)
        n = path_shape([hull], len(PALETTE) - 1)
        self.snapshot("Rubber band outline")
        self.doc.add(n)
        self.canvas._add_item(n)
        self.canvas.select_ids([n.id])
        self.layers.refresh()

    def resize_slots_dialog(self, dlg=None):
        sel = self._need("Resize Slots")
        if not sel:
            return None
        dlg = dlg or ResizeSlotsDialog(self, sel)
        ok = self._no_prompts() or dlg.exec()
        self.canvas.set_preview(None)
        if not ok:
            return dlg
        new, n = dlg.compute()
        if not n:
            done = getattr(dlg, "applied", 0)        # Apply already did it; OK has nothing left to change
            self.status_state.setText(f"Schlitze anpassen: {done} Schlitze/Zapfen mit „Apply“ geändert" if done
                                      else "Schlitze anpassen: keine passenden Schlitze gefunden")
            return dlg
        self._replace("Resize Slots", dlg.shapes if getattr(dlg, "applied", 0) else sel, new)
        w = dlg.warning()
        self.status_state.setText(f"Schlitze anpassen: {n} Schlitze/Zapfen geändert" + (f" – {w}" if w else ""))
        return dlg

    # ------------------------------------------------------------ 8.6.4
    def apply_path_to_text(self):
        sel = self.ordered_selection()
        texts = [s for s in sel if s.kind == "text"]
        paths = [s for s in sel if s.kind != "text"]
        if len(texts) != 1 or len(paths) != 1:
            self.status_state.setText("Pfad auf Text anwenden: einen Text und einen Pfad wählen")
            return False
        t, p = texts[0], paths[0]
        if t.params.get("locked"):
            self.status_state.setText("Pfad auf Text anwenden: der Text ist gesperrt (Unlock)")
            return False
        from ..core.textpath import link_text_to_path, path_for_text
        if p.kind == "bitmap" or path_for_text(p) is None:
            self.status_state.setText("Pfad auf Text anwenden: einen Text und einen Pfad wählen")
            return False
        self.snapshot("Apply Path to Text")
        # the text keeps a link to the path: moving or editing the path moves the text,
        # deleting the path makes it straight again (Remove Path from Text does that too)
        link_text_to_path(t, p)
        self.canvas.refresh_shape(t)
        self._selection_changed()
        self._stage8_selection()
        self.status_state.setText("Text folgt dem Pfad (lösen: Remove Path from Text oder Pfad löschen)")
        return True

    def remove_path_from_text(self):
        """Detach the selected texts from their paths: straight again, options stay."""
        texts = [s for s in self.canvas.selected_shapes() if s.kind == "text"
                 and (s.params.get("path_ref") or s.params.get("on_path"))]
        if not texts:
            self.status_state.setText("Pfad vom Text entfernen: einen Text auf einem Pfad wählen")
            return False
        if any(s.params.get("locked") for s in texts):
            self.status_state.setText(_txt("edit.locked", what=_txt("edit.text_path")))
            return False
        from ..core.textpath import unlink_text
        self.snapshot("Remove Path from Text")
        for t in texts:
            unlink_text(t)
            self.canvas.refresh_shape(t)
        self._selection_changed()
        self._stage8_selection()
        self.status_state.setText(f"{len(texts)} Text(e) vom Pfad gelöst")
        return True

    def canvas_context_menu(self):
        ""
        from PySide6.QtWidgets import QMenu
        sel = self.canvas.selected_shapes()
        m = QMenu(self)

        def grey(a):            # a stand-in: the action itself stays on, with its shortcut
            g = m.addAction(a.icon(), a.text())
            g.setEnabled(False)
        if not sel:
            # free area: what one wants there
            m.addActions([self.a_paste, self.a_paste_ip])
            m.addSeparator()
            m.addActions([self.a_selall, self.a_fit])
            return m
        texts = [s for s in sel if s.kind == "text"]
        if len(texts) == 1 and len(sel) == 2:
            m.addAction(self.a_path_text)
        if any(s.params.get("path_ref") or s.params.get("on_path") for s in texts):
            m.addAction(self.a_path_text_off)
        if m.actions():
            m.addSeparator()
        m.addActions([self.a_cut, self.a_copy, self.a_dup, self.a_delete])
        m.addSeparator()
        if len(sel) == 1:
            m.addAction(self.a_convert)
            m.addAction(self.a_unlock if sel[0].params.get("locked") else self.a_lock)
        else:
            m.addAction(self.a_group)
            if any(s.groups for s in sel):
                m.addAction(self.a_ungroup)
            m.addSeparator()
            closed = not any(s.params.get("locked") for s in sel) and all(_closed(s) for s in sel)
            if closed and len(_objects(sel)) >= 2:
                m.addAction(self.a_boolean)
            else:
                grey(self.a_boolean)
            m.addAction(self.a_weld) if closed else grey(self.a_weld)
            m.addMenu(self.align_menu)
        m.addSeparator()
        more = m.addMenu(_txt("canvas.menu.more"))
        more.menuAction().setProperty("no_i18n", True)
        more.addActions([self.a_offset, self.a_flip_h, self.a_flip_v, self.a_laser_to_sel, self.a_zsel])
        return m

    def _canvas_context_menu(self, pos):
        tool = self._ctx_tool if self._ctx_tool is not None else self.canvas.tool
        self._ctx_tool = None
        if tool != "select":
            return None
        # on the selection, also inside its frame, it stays as it is (with its order); a shape that is not selected is
        # taken alone, with its group; anywhere else nothing is selected
        c, p = self.canvas, self.canvas.mapToScene(pos)
        it, sel = c.shape_at(p), c.selected_shapes()
        if it is not None:
            if not it.isSelected():
                c.apply_selection(c._members([it]))
        elif sel:
            box = self.doc.bounds(sel)
            if box is None or not (box[0] <= p.x() <= box[2] and box[1] <= p.y() <= box[3]):
                c.apply_selection([])
        old, self._ctx_menu = getattr(self, "_ctx_menu", None), None
        if old is not None:
            old.deleteLater()
        m = self._ctx_menu = self.canvas_context_menu()
        if m.actions() and not self._no_prompts():
            m.exec(self.canvas.viewport().mapToGlobal(pos))
        return m

    # ------------------------------------------------------------ 8.7 view style
    def set_view_style(self, key, save=True):
        key = key if key in ("wire_coarse", "wire_smooth", "fill_coarse", "fill_smooth") else "fill_smooth"
        c = self.canvas
        c.view_filled = key.startswith("fill")
        c.view_coarse = key.endswith("coarse")
        if hasattr(self, "view_actions"):
            self.view_actions[key].setChecked(True)
        if save:
            self.settings.setValue("view_style", key)
        sel = [s.id for s in c.selected_shapes()]
        c.rebuild()
        c.select_ids(sel)

    def toggle_wireframe(self):
        c = self.canvas
        key = ("wire_" if c.view_filled else "fill_") + ("coarse" if c.view_coarse else "smooth")
        self.set_view_style(key)


def _invert(xf):
    a, b, c, d, e, f = xf
    det = a * d - b * c or 1e-12
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f))


# =================================================================== dialogs
class OffsetDialog(QDialog):
    """Offset Shapes: distance, direction, corner style, options; live preview."""

    def __init__(self, win, shapes):
        super().__init__(win)
        self.setWindowTitle("Offset Shapes")
        self.win, self.shapes = win, shapes
        f = QFormLayout(self)
        self.dist = ExactSpin()
        self.dist.setRange(0.0, 1000.0)
        self.dist.setDecimals(3, fine=True)
        self.dist.setSuffix(" mm")
        self.dist.setValue(float(win.settings.value("offset_dist", 1.0)))
        f.addRow("Offset Distance", self.dist)
        self.direction = QComboBox()
        for k, t in (("outward", "Outward"), ("inward", "Inward"), ("both", "Both")):
            self.direction.addItem(t, k)
        f.addRow("Direction", self.direction)
        self.corner = QComboBox()
        for k, t in (("round", "Round"), ("bevel", "Bevel"), ("corner", "Corner")):
            self.corner.addItem(t, k)
        f.addRow("Corner Style", self.corner)
        self.outer_only = QCheckBox("Outer shapes only")
        self.select_result = QCheckBox("Select resulting objects")
        self.select_result.setChecked(True)
        self.delete_orig = QCheckBox("Delete original objects")
        self.optimize = QCheckBox("Optimize results")
        for w in (self.outer_only, self.select_result, self.delete_orig, self.optimize):
            f.addRow("", w)
        self.info = QLabel("")
        f.addRow(self.info)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        for w in (self.dist,):
            w.valueChanged.connect(self.update_preview)
        for w in (self.direction, self.corner):
            w.currentIndexChanged.connect(self.update_preview)
        self.outer_only.toggled.connect(self.update_preview)
        self.update_preview()

    def compute(self):
        subs = [sp for s in self.shapes for sp in geom.world_subpaths(s)]
        return geom.offset(subs, self.dist.value(), self.direction.currentData(), self.corner.currentData(),
                           self.outer_only.isChecked())

    def update_preview(self, *_):
        res = self.compute()
        self.win.canvas.set_preview(res)
        self.info.setText("" if res else "Kein Ergebnis: der Abstand ist zu groß")
        self.win.settings.setValue("offset_dist", self.dist.value())


class OptimizeDialog(QDialog):
    """Optimize Selected Shapes: Smooth / Fit lines / Fit arcs with tolerance;
    footer Points / Lines / Curves before and after."""

    def __init__(self, win, shapes):
        super().__init__(win)
        self.setWindowTitle("Optimize Shapes")
        self.win, self.shapes = win, shapes
        f = QFormLayout(self)
        self.smooth = QCheckBox("Smooth")
        self.smooth_amt = ExactSpin()
        self.smooth_amt.setRange(0.0, 1.0)
        self.smooth_amt.setSingleStep(0.1)
        self.smooth_amt.setValue(0.3)
        self.fit = QCheckBox("Fit lines and curves")
        self.fit.setChecked(True)
        self.arcs = QCheckBox("Fit arcs (curves)")
        self.arcs.setChecked(True)
        self.tol = ExactSpin()
        self.tol.setRange(0.001, 10.0)
        self.tol.setDecimals(3, fine=True)
        self.tol.setValue(0.05)
        self.tol.setSuffix(" mm")
        f.addRow(self.smooth, self.smooth_amt)
        f.addRow("", self.fit)
        f.addRow("", self.arcs)
        f.addRow("Tolerance", self.tol)
        self.before = QLabel()
        self.after = QLabel()
        f.addRow("Vorher", self.before)
        f.addRow("Nachher", self.after)
        from .texts import bind
        hint = bind(QLabel(), "optimize.hint")
        hint.setWordWrap(True)
        hint.setObjectName("soft")
        f.addRow(hint)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        for w in (self.smooth, self.fit, self.arcs):
            w.toggled.connect(self.update_counts)
        for w in (self.smooth_amt, self.tol):
            w.valueChanged.connect(self.update_counts)
        self.update_counts()

    @staticmethod
    def _text(c):
        from .texts import t
        return t("optimize.counts", points=c["points"], lines=c["lines"], curves=c["curves"])

    def _opt(self, sp):
        if not self.fit.isChecked() and not self.smooth.isChecked():
            return sp
        return geom.simplify(sp, self.tol.value(), fit_curves=self.arcs.isChecked(),
                             smooth=self.smooth_amt.value() if self.smooth.isChecked() else 0.0)

    def result_shapes(self):
        return [path_shape([self._opt(sp) for sp in geom.world_subpaths(s)], s.layer, s) for s in self.shapes]

    def update_counts(self, *_):
        before = [sp for s in self.shapes for sp in geom.world_subpaths(s)]
        self.before.setText(self._text(geom.counts(before)))
        self.after.setText(self._text(geom.counts([self._opt(sp) for sp in before])))


def _objects(shapes) -> list[list]:
    """The shapes as the user sees them: a group is one, at the place of its first member."""
    out: dict = {}
    for s in shapes:
        out.setdefault(s.groups[0] if s.groups else s.id, []).append(s)
    return list(out.values())


def _closed(s: Shape) -> bool:
    subs = geom.world_subpaths(s)
    return bool(subs) and all(sp.get("closed") for sp in subs)


def _boolean_result(op: str, objs: list[list]) -> list[dict]:
    parts = [geom.group_region([geom.world_subpaths(s) for s in o]) for o in objs]
    res = parts[0]
    for p in parts[1:]:
        res = geom.boolean(op, res, p)
    return res


class BooleanAssistant(QDialog):
    """Two or more shapes (a list of shapes is a group, it counts as one) with preview on the work area. Two: A and B in
    both directions. More: all joined, all others taken from the first, or what all have in common."""

    TWO = (("union", "Union (A + B)"), ("a-b", "A minus B"), ("b-a", "B minus A"),
           ("intersect", "Intersection (A und B)"), ("xor", "Exclusive (A oder B)"))
    MORE = (("union", "bool.all.union"), ("a-b", "bool.all.subtract"), ("intersect", "bool.all.intersect"))

    def __init__(self, win, *objects):
        super().__init__(win)
        self.setWindowTitle(_txt("bool.title"))
        self.win = win
        self.objects = [o if isinstance(o, list) else [o] for o in objects]
        v = QVBoxLayout(self)
        many = len(self.objects) > 2
        top = QLabel(_txt("bool.count", n=len(self.objects)) if many else "A = zuerst gewählte Form, B = zweite")
        v.addWidget(top)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for k, t in self.MORE if many else self.TWO:
            r = QRadioButton(_txt(t) if many else t)
            self.group.addButton(r)
            self.buttons[k] = r
            v.addWidget(r)
        for w in [top, *self.buttons.values()] if many else []:
            w.setProperty("no_i18n", True)
        self.note = QLabel(_txt("bool.empty"))
        self.note.setProperty("no_i18n", True)
        self.note.setWordWrap(True)
        self.note.hide()
        v.addWidget(self.note)
        self.box = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.box.button(QDialogButtonBox.Cancel).setText(_txt("common.cancel"))
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        v.addWidget(self.box)
        self.buttons["union"].setChecked(True)
        self.group.buttonToggled.connect(lambda _b, on: on and self.update_preview())
        self.update_preview()

    def choice(self):
        return next(k for k, r in self.buttons.items() if r.isChecked())

    def set_choice(self, k):
        self.buttons[k].setChecked(True)

    def op(self):
        k = self.choice()
        return "subtract" if k in ("a-b", "b-a") else k

    def order(self):
        return self.objects[::-1] if self.choice() == "b-a" else self.objects

    def update_preview(self, *_):
        try:
            res = _boolean_result(self.op(), self.order())
        except Exception:  # noqa: BLE001
            res = []
        self.note.setVisible(not res)
        self.box.button(QDialogButtonBox.Ok).setEnabled(bool(res))
        self.win.canvas.set_preview(res)


class ResizeSlotsDialog(QDialog):
    def __init__(self, win, shapes):
        super().__init__(win)
        self.setWindowTitle("Resize Slots in Selection")
        self.win, self.shapes = win, shapes
        f = QFormLayout(self)

        def spin(v):
            s = ExactSpin()
            s.setRange(0.0, 100.0)
            s.setDecimals(3, fine=True)
            s.setSuffix(" mm")
            s.setValue(v)
            s.valueChanged.connect(self.update_preview)
            return s
        self.old = spin(3.0)
        self.new = spin(3.0)
        self.tol = spin(0.1)
        f.addRow("Old size", self.old)
        f.addRow("New size", self.new)
        f.addRow("Tolerance", self.tol)
        self.depth = QCheckBox("Adjust depth")
        self.width = QCheckBox("Adjust width")
        self.tab = QCheckBox("Adjust tab height")
        for w in (self.depth, self.width, self.tab):
            w.setChecked(True)
            w.toggled.connect(self.update_preview)
            f.addRow("", w)
        self.info = QLabel()
        f.addRow(self.info)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        f.addRow(bb)
        self.update_preview()

    def compute(self):
        """Resized copies of the shapes and the number of slots/tabs changed; self.overlaps
        counts the places where grown slots now run into each other or the outline (N-07)."""
        new, total, self.overlaps = [], 0, 0
        for s in self.shapes:
            subs, before, hit = [], geom.world_subpaths(s), 0
            for sp in before:
                if sp.get("closed"):
                    sp, n = geom.resize_slots(sp, self.old.value(), self.new.value(), self.tol.value(),
                                              self.depth.isChecked(), self.width.isChecked(), self.tab.isChecked())
                    total += n
                    hit += n
                subs.append(sp)
            if hit:
                self.overlaps += geom.resize_overlaps(before, subs)
            new.append(path_shape(subs, s.layer, s))
        return new, total

    def warning(self) -> str:
        if not getattr(self, "overlaps", 0):
            return ""
        return (f"Achtung: an {self.overlaps} Stelle(n) laufen vergrößerte Schlitze ineinander "
                f"oder in den Rand (neues Maß zu groß?)")

    def update_preview(self, *_):
        new, n = self.compute()
        self.win.canvas.set_preview([sp for s in new for sp in s.params["subpaths"]] if n else None)
        w = self.warning()
        self.info.setText(f"{n} Schlitze/Zapfen gefunden" + (f"\n{w}" if w else ""))
        self.info.setStyleSheet("color: #c03000;" if w else "")

    def apply(self):
        new, n = self.compute()
        if n:
            self.win._replace("Resize Slots", self.shapes, new)
            self.shapes = new
            self.applied = getattr(self, "applied", 0) + n
            self.update_preview()
