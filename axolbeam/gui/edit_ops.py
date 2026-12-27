"""Editing commands of the main window (stage 7): numeric edits, handles,
align / distribute / size / move / dock, z-order, arrays, mirror across line,
two-point transform, auto-group, selections, lock, measure, snapping settings."""
from __future__ import annotations

import math

from .dialog_actions import DialogActions
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                               QMessageBox, QSpinBox, QToolBar)

from ..core import edit
from .number_field import ExactSpin
from .numeric_bar import NumericBar
from .texts import bind



def i18n_de_lang() -> str:
    from . import i18n_de
    return i18n_de.LANGUAGE

class EditOpsMixin:
    # ------------------------------------------------------------ set-up
    def _init_edit_ops(self):
        self._sel_order: list[str] = []
        self.dock_gap = 0.0
        c = self.canvas
        st = self.settings
        c.snap_objects = st.value("snap_objects", True, type=bool)
        c.snap_grid = st.value("snap_grid", True, type=bool)
        c.grid_spacing = float(st.value("grid_spacing", 10.0))
        c.grid_snap = float(st.value("grid_snap", 1.0))
        c.snap_px = int(st.value("snap_px", 10))
        c.click_px = int(st.value("click_px", 5))
        c.return_to_select = st.value("return_to_select", False, type=bool)

    def _build_numeric_bar(self, toolbar):
        self.numbar = NumericBar()
        toolbar.addWidget(self.numbar)
        self.numbar.edited.connect(self._numeric_edit)
        self.numbar.unitChanged.connect(self._unit_changed)
        self.numbar.anchor_group.idClicked.connect(lambda *_: self._selection_changed())

    def _show_measure(self, t: str):
        if t:
            self.status_state.setText(t)
            self._tool_hint = self.status_state.text()     # as shown: the label may translate

    def clear_tool_hint(self):
        """A hint of the old tool or of the last drag must not stay under a new tool or selection."""
        hint = getattr(self, "_tool_hint", "")
        if hint and self.status_state.text() == hint:
            self.status_state.setText("")
        self._tool_hint = ""

    def _wire_edit_ops(self):
        c = self.canvas
        c.transformRequested.connect(self.apply_transform)
        c.rotateRequested.connect(self.rotate_selection)
        c.measured.connect(self._show_measure)
        c.selectionChanged.connect(self.clear_tool_hint)
        c.toolFinished.connect(lambda: self.set_tool("select"))
        c.twoPointDone.connect(self._two_point_done)
        c.guidesAboutToChange.connect(lambda: self.snapshot("Hilfslinie"))
        c.selectionChanged.connect(self._track_selection_order)
        c.pathExtended.connect(self.extend_path)
        c.cornerRequested.connect(lambda v: self._numeric_edit("cr", v))

    def set_tool(self, name: str):
        self.canvas.set_tool(name)
        a = self.tool_actions.get(name)
        if a is not None:
            a.setChecked(True)
        if hasattr(self, "_stage8_tool_changed"):
            self._stage8_tool_changed(name)

    def _build_modes_bar(self):
        bar = QToolBar("Modes")
        bar.setObjectName("modes")
        bar.addWidget(QLabel(" Modes: "))
        self.mode_actions = {}
        for key, label in (("move", "Move"), ("size", "Size"), ("rotate", "Rotate"), ("shear", "Shear")):
            a = QAction(label, self)
            a.setCheckable(True)
            a.setChecked(True)
            a.toggled.connect(lambda on, k=key: self._set_mode(k, on))
            bar.addAction(a)
            self.mode_actions[key] = a
        bar.addSeparator()
        for label, slot in (("Snap Objects", "snap_objects"), ("Snap Grid", "snap_grid")):
            a = QAction(label, self)
            a.setCheckable(True)
            a.setChecked(getattr(self.canvas, slot))
            a.toggled.connect(lambda on, s=slot: self._set_snap(s, on))
            bar.addAction(a)
            setattr(self, "a_" + slot, a)
        self.addToolBar(Qt.BottomToolBarArea, bar)

        al = QToolBar("Align")
        al.setObjectName("align")
        for label, how in (("Links", "left"), ("Mitte ↔", "hcenter"), ("Rechts", "right"), ("Oben", "top"),
                           ("Mitte ↕", "vcenter"), ("Unten", "bottom"), ("Mitten", "centers")):
            a = QAction(label, self)
            bind(a, f"align.tip.{how}", "toolTip")
            a.triggered.connect(lambda _=False, h=how: self.align_selection(h))
            al.addAction(a)
        al.addSeparator()
        for label, how in (("Verteilen ↔", "hcenters"), ("Verteilen ↕", "vcenters"),
                           ("Abstand ↔", "hspace"), ("Abstand ↕", "vspace")):
            a = QAction(label, self)
            a.triggered.connect(lambda _=False, h=how: self.distribute_selection(h))
            al.addAction(a)
        self.addToolBar(Qt.TopToolBarArea, al)

    def _set_mode(self, key, on):
        self.canvas.modes[key] = on
        self.canvas.viewport().update()

    def _set_snap(self, slot, on):
        setattr(self.canvas, slot, on)
        self.settings.setValue(slot, on)

    def _build_edit_menus(self, menubar, em, am, tm):
        A = self._act
        sm = em.addMenu("Select")
        for text, fn in (("Select Open Shapes", lambda: self._select(edit.open_shapes(self.doc))),
                         ("Select Open Shapes Set to Fill", lambda: self._select(edit.open_shapes_on_fill(self.doc))),
                         ("Select All Shapes in Current Layer",
                          lambda: self._select(edit.shapes_in_layer(self.doc, self._layer_now()))),
                         ("Select Contained Shapes", self.select_contained),
                         ("Select Shapes Smaller Than Selected", self.select_smaller),
                         ("Select Circles...", self.select_circles),
                         ("Flash Shapes in Current Layer",
                          lambda: self.canvas.flash(edit.shapes_in_layer(self.doc, self._layer_now())))):
            sm.addAction(A(text, fn))
        em.addSeparator()
        self.a_lock = A("Lock Shapes", lambda: self.lock_selection(True))
        self.a_unlock = A("Unlock Shapes", lambda: self.lock_selection(False))
        em.addAction(self.a_lock)
        em.addAction(self.a_unlock)
        em.addAction(A("Snapping / Grid Settings...", self.edit_settings))

        al = self.align_menu = am.addMenu("Align")
        for text, how, key in (("Align Left", "left", None), ("Align Right", "right", None),
                               ("Align Top", "top", None), ("Align Bottom", "bottom", None),
                               ("Align Centers", "centers", None),
                               ("Align Horizontal Centers", "hcenter", None),
                               ("Align Vertical Centers", "vcenter", None)):
            al.addAction(A(text, lambda _=False, h=how: self.align_selection(h), key))
        dm = am.addMenu("Distribute")
        for text, how in (("Distribute Horizontal Centers", "hcenters"), ("Distribute Vertical Centers", "vcenters"),
                          ("Distribute Horizontally (equal gaps)", "hspace"),
                          ("Distribute Vertically (equal gaps)", "vspace")):
            dm.addAction(A(text, lambda _=False, h=how: self.distribute_selection(h)))
        dm.addAction(A("Move Together", self.move_together))
        am.addAction(A("Make Same Width", lambda: self.same_size(True)))
        am.addAction(A("Make Same Height", lambda: self.same_size(False)))
        mv = am.addMenu("Move Selected Objects")
        for text, where in (("Center of Page", "center"), ("Top Left", "tl"), ("Top Right", "tr"),
                            ("Bottom Left", "bl"), ("Bottom Right", "br"), ("Top Middle", "top"),
                            ("Bottom Middle", "bottom"), ("Left Middle", "left"), ("Right Middle", "right"),
                            ("Laser Position", "laser")):
            mv.addAction(A(text, lambda _=False, w=where: self.move_selection_to(w)))
        dk = am.addMenu("Dock")
        for text, d in (("Dock Left", "left"), ("Dock Right", "right"), ("Dock Up", "up"), ("Dock Down", "down")):
            dk.addAction(A(text, lambda _=False, d=d: self.dock_selection(d)))
        dk.addAction(A("Dock Spacing...", self.set_dock_gap))
        zo = am.addMenu("Order")
        for text, how, key in (("Push Forward", "forward", "PgUp"), ("Push Backward", "backward", "PgDown"),
                               ("Push to Front", "front", "Ctrl+PgUp"), ("Push to Back", "back", "Ctrl+PgDown")):
            zo.addAction(A(text, lambda _=False, h=how: self.reorder_selection(h), key))
        am.addSeparator()
        am.addAction(A("Grid Array...", self.grid_array))
        am.addAction(A("Circular Array...", self.circular_array))
        am.addAction(A("Copy Along Path...", self.copy_along_path))
        am.addAction(A("Mirror Across Line", self.mirror_across_line, "Ctrl+Shift+M"))
        am.addAction(A("Two-Point Rotate / Scale", lambda: (self.set_tool("twopoint"),
                       self.status_state.setText("Zwei-Punkte: zwei Punkte an der Form, dann zwei Zielpunkte")),
                       "Ctrl+2"))
        self.a_twopoint_scale = QAction("Zwei-Punkte: auch skalieren", self)
        self.a_twopoint_scale.setCheckable(True)
        self.a_twopoint_scale.setChecked(True)
        am.addAction(self.a_twopoint_scale)
        am.addAction(A("Auto-Group", self.auto_group))
        tm.addAction(A("Measure", lambda: self.set_tool("measure"), "Alt+M"))

    def _build_draw_tools(self, toolbar, group):
        from .theme import icon
        dm = None
        for name, label, key in (("triangle", "Triangle", None), ("pentagon", "Pentagon", None),
                                 ("polygon", "Polygon", None), ("octagon", "Octagon", None),
                                 ("star", "Star", None), ("dualstar", "Dual Radius Star", None),
                                 ("circle3", "Circle from 3 Points", None)):
            a = QAction(icon("ellipse") if name == "circle3" else icon("rect"), label, self)
            a.setCheckable(True)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda _=False, n=name: self.canvas.set_tool(n))
            group.addAction(a)
            self.tool_actions[name] = a
            if dm is None:
                dm = self.menuBar().addMenu("&Draw")
                dm.addAction(self.tool_actions["rect"])
                dm.addAction(self.tool_actions["ellipse"])
                dm.addAction(self.tool_actions["line"])
            dm.addAction(a)
        dm.addSeparator()
        self.a_return_select = QAction("Nach dem Zeichnen zurück zum Auswahlwerkzeug", self)
        self.a_return_select.setCheckable(True)
        self.a_return_select.setChecked(self.canvas.return_to_select)
        self.a_return_select.toggled.connect(self._set_return_select)
        dm.addAction(self.a_return_select)
        m = QAction("Measure", self)
        m.setCheckable(True)
        m.triggered.connect(lambda: self.canvas.set_tool("measure"))
        group.addAction(m)
        toolbar.addAction(m)
        self.tool_actions["measure"] = m
        tp = QAction("Two-Point", self)
        tp.setCheckable(True)
        tp.triggered.connect(lambda: self.canvas.set_tool("twopoint"))
        group.addAction(tp)
        self.tool_actions["twopoint"] = tp

    def _set_return_select(self, on):
        self.canvas.return_to_select = on
        self.settings.setValue("return_to_select", on)

    # ------------------------------------------------------- selection
    def _track_selection_order(self):
        ids = [s.id for s in self.canvas.selected_shapes()]
        idset = set(ids)
        keep = [i for i in self._sel_order if i in idset]
        kset = set(keep)
        self._sel_order = keep + [i for i in ids if i not in kset]

    def ordered_selection(self):
        """Selected shapes in the order they were picked (last = reference)."""
        by_id = {s.id: s for s in self.canvas.selected_shapes()}
        self._track_selection_order()
        return [by_id[i] for i in self._sel_order if i in by_id]

    def last_selected(self):
        sel = self.ordered_selection()
        if not sel:
            return None
        last = sel[-1]
        if last.groups:     # a group is one object: its members all count as the reference
            return last
        return last

    def _select(self, shapes):
        self.canvas.select_ids([s.id for s in shapes])
        self.status_state.setText(f"{len(shapes)} Formen gewählt")

    def _layer_now(self) -> int:
        i = self.layers.current_index()
        return self.current_layer if i is None else i

    def select_contained(self):
        sel = self.canvas.selected_shapes()
        self._select(edit.contained_shapes(self.doc, sel) if sel else [])

    def select_smaller(self):
        sel = self.canvas.selected_shapes()
        if sel:
            self._select(edit.smaller_than(self.doc, sel))

    def select_circles(self, dlg=None):
        from .edit_dialogs import SelectCirclesDialog
        dlg = dlg or SelectCirclesDialog(self)
        if self._no_prompts() or dlg.exec():
            lo, hi = dlg.limits()
            self._select(edit.circles(self.doc, lo, hi))
        return dlg

    # ---------------------------------------------------------- helpers
    def _edit(self, label, fn, shapes=None, need=1, allow_locked=False):
        """Run fn(shapes) as one undo step and redraw. Locked shapes are refused."""
        sel = shapes if shapes is not None else self.ordered_selection()
        if len(sel) < need:
            from .tips import msg_label
            self.status_state.setText(f"{msg_label(label)}: mindestens {need} Formen wählen" if i18n_de_lang() == "de"
                                      else f"{label}: select at least {need} shapes")
            return False
        if not allow_locked and any(s.params.get("locked") for s in sel):
            from .tips import msg_label
            self.status_state.setText(f"{msg_label(label)}: gesperrte Formen, erst entsperren"
                                      if i18n_de_lang() == "de" else f"{label}: locked shapes, unlock them first")
            return False
        self.snapshot(label)
        res = fn(sel)
        self.canvas.refresh_shapes(sel)
        self._selection_changed()
        return res if res is not None else True

    def _add_new(self, label, shapes, select=True):
        for s in shapes:
            s.layer = s.layer
            self.doc.add(s)
            self.canvas._add_item(s)
        if select:
            self.canvas.select_ids([s.id for s in shapes])
        self.layers.refresh()

    @staticmethod
    def _no_prompts():
        import os
        return bool(os.environ.get("LASERWERK_NO_PROMPTS"))

    # --------------------------------------------------- numeric edits
    def _selection_changed(self):
        sel = self.canvas.selected_shapes()
        b = self.doc.bounds(sel) if sel else None
        corner = sel[0].params.get("cr", 0.0) if len(sel) == 1 and sel[0].kind == "rect" else None
        if hasattr(self, "numbar"):
            self.numbar.set_box(b, corner)
            self.numbar.set_outline(b, sel)
        self.canvas.viewport().update()


        layers = {s.layer for s in sel}
        self._sel_layers = layers
        try:
            if len(layers) == 1 and hasattr(self, "layers"):
                idx = next(iter(layers))
                if self.layers.current_index() != idx:
                    self.layers.select_index(idx)
                # a shape just drawn on a new layer: its row exists only after the list is rebuilt, so look again
                from PySide6.QtCore import QTimer

                def again(idx=idx):
                    try:
                        now = {s.layer for s in self.canvas.selected_shapes()}
                        if now == {idx} and self.layers.current_index() != idx:
                            self.layers.select_index(idx)
                    except RuntimeError:
                        pass
                QTimer.singleShot(0, again)
                QTimer.singleShot(250, again)
            if getattr(self, "_glas_state", None) is not None:
                from .glas_cards import LayerRow
                host = self._glas_state.get("cards_host")
                for r in (host.findChildren(LayerRow) if host is not None else ()):
                    r.update()
        except RuntimeError:
            pass

    def _numeric_edit(self, key, v):
        sel = self.canvas.selected_shapes()
        if not sel:
            return
        a = self.numbar.anchor() if hasattr(self, "numbar") else (0.0, 0.0)
        lock = self.numbar.lock.isChecked() if hasattr(self, "numbar") else True
        labels = {"x": "XPos", "y": "YPos", "w": "Width", "h": "Height", "px": "Width %", "py": "Height %",
                  "rot": "Rotate", "cr": "Corner"}

        def fn(ss):
            if key == "x":
                edit.set_position(ss, a, x=v)
            elif key == "y":
                edit.set_position(ss, a, y=v)
            elif key == "w":
                edit.set_size(ss, a, w=v, lock=lock)
            elif key == "h":
                edit.set_size(ss, a, h=v, lock=lock)
            elif key == "px":
                edit.scale_percent(ss, a, px=v, lock=lock)
            elif key == "py":
                edit.scale_percent(ss, a, py=v, lock=lock)
            elif key == "rot":
                edit.rotate(ss, a, v)
            elif key == "cr" and len(ss) == 1 and ss[0].kind == "rect":
                ss[0].params["cr"] = v
        if key in ("w", "h") and v <= 0 or key in ("px", "py") and v <= 0:
            return
        if self._edit(labels.get(key, key), fn, sel) is False:
            self._selection_changed()                   # refused (locked): the bar shows again where the shape is

    def _unit_changed(self, u):
        self.canvas.unit_mm = u
        self.canvas.viewChanged.emit()
        self.settings.setValue("unit_inch", u != 1.0)
        dev = getattr(self, "device", None)
        if dev is not None and getattr(dev, "link_units", False):      # Link Control and Design Units
            from ..core.units import is_inch, norm_unit, with_length_unit
            cu = norm_unit(getattr(dev, "speed_units", "mm/min"))
            if is_inch(cu) != (u != 1.0):
                dev.speed_units = with_length_unit(cu, u != 1.0)
                try:
                    dev.save()
                except Exception:  # noqa: BLE001 - the unit is kept for this session
                    pass
        self.status_xy.setText("")
        self._selection_changed()

    def _cursor_text(self, x, y):
        u = self.canvas.unit_mm
        return f"x: {x / u:8.3f}, y: {y / u:8.3f} {'in' if u != 1.0 else 'mm'}"

    # --------------------------------------------- handles and keys
    def apply_transform(self, kind, m):
        labels = {"move": "Move", "size": "Resize", "rotate": "Rotate", "shear": "Shear"}
        self._edit(labels.get(kind, kind), lambda ss: [edit.apply_matrix(s, m) for s in ss])

    def rotate_selection(self, deg):
        """deg > 0 = counter-clockwise, about the centre of the selection."""
        self._edit("Rotate", lambda ss: edit.rotate(ss, (0.5, 0.5), -deg))

    def flip_selection(self, horizontal):
        def fn(ss):
            b = edit.union_bounds(ss)
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            for s in ss:
                s.scale_about(-1 if horizontal else 1, 1 if horizontal else -1, cx, cy)
        self._edit("Flip", fn)

    def nudge(self, dx, dy):
        self._edit("Move", lambda ss: [s.translate(dx, dy) for s in ss])

    def center_selection(self):
        self.move_selection_to("center")

    # ------------------------------------------- align, distribute ...
    def align_selection(self, how):
        """Align to the last selected object (a group counts as one object)."""
        sel = self.ordered_selection()
        if not sel:
            return False
        units = _units(sel)
        last = sel[-1]
        ref_unit = next(u for u in units if last in u)

        def fn(ss):
            rb = edit.union_bounds(ref_unit)
            for unit in units:
                if unit is not ref_unit:
                    _align_unit(unit, how, rb)
        return self._edit("Align", fn, need=2)

    def distribute_selection(self, how):
        def fn(ss):
            units = _units(ss)
            proxies = [_UnitShape(u) for u in units]
            edit.distribute(proxies, how)
        return self._edit("Distribute", fn, need=3)

    def move_together(self):
        """Distribute so that the gaps become 0 (move the shapes together)."""
        def fn(ss):
            units = sorted(_units(ss), key=lambda u: edit.union_bounds(u)[0])
            if not units:
                return
            x = edit.union_bounds(units[0])[2]
            for u in units[1:]:
                b = edit.union_bounds(u)
                for s in u:
                    s.translate(x - b[0], 0)
                x += b[2] - b[0]
        return self._edit("Move Together", fn, need=2)

    def same_size(self, width: bool):
        sel = self.ordered_selection()
        ref = sel[-1] if sel else None
        return self._edit("Make Same Width" if width else "Make Same Height",
                          lambda ss: edit.same_size(ss, ref, width), need=2)

    def move_selection_to(self, where):
        laser = self.head_position() if where == "laser" else None
        if laser is not None:
            laser = self._to_ws(laser)
        if where == "laser" and laser is None:
            self.status_state.setText("Laserposition unbekannt (nicht verbunden)")
            return False
        key = "history.move_to." + (where if where in ("center", "tl", "tr", "bl", "br", "laser") else "other")
        return self._edit(key, lambda ss: edit.move_selection_to(ss, self.doc, where, laser))

    def dock_selection(self, direction):
        return self._edit("Dock", lambda ss: edit.dock(ss, self.doc, direction, self.dock_gap))

    def set_dock_gap(self):
        from PySide6.QtWidgets import QInputDialog
        v, ok = QInputDialog.getDouble(self, "Dock", "Abstand beim Andocken (mm)", self.dock_gap, 0, 1000, 2)
        if ok and v != round(self.dock_gap, 2):
            self.dock_gap = v

    def reorder_selection(self, how):
        sel = self.canvas.selected_shapes()
        if not sel:
            return
        self.snapshot("Order")
        edit.reorder(self.doc, {s.id for s in sel}, how)
        ids = [s.id for s in sel]
        self.canvas.rebuild()
        self.canvas.select_ids(ids)

    # --------------------------------------------------------- arrays
    def grid_array(self, dlg=None):
        sel = self.canvas.selected_shapes()
        if not sel:
            return None
        from .edit_dialogs import GridArrayDialog
        dlg = dlg or GridArrayDialog(sel, self.canvas, self)
        if not (self._no_prompts() or dlg.exec()):
            return dlg
        dlg.done(1) if self._no_prompts() else None
        self.snapshot("Grid Array")
        new = dlg.copies(group=dlg.group.isChecked())
        self._add_new("Grid Array", new, select=False)
        self.canvas.refresh_shapes(sel)       # one selection change (A-01)
        if dlg.select.isChecked():
            self.canvas.select_ids([s.id for s in sel + new])
        return dlg

    def circular_array(self, dlg=None):
        sel = self.ordered_selection()
        if not sel:
            return None
        from .edit_dialogs import CircularArrayDialog
        last = sel[-1] if len(sel) > 1 else None
        dlg = dlg or CircularArrayDialog(sel, last, self)
        if not (self._no_prompts() or dlg.exec()):
            return dlg
        self.snapshot("Circular Array")
        new = dlg.copies()
        dlg.move_originals()
        self.canvas.refresh_shapes(dlg.array_shapes())       # one selection change (A-01)
        self._add_new("Circular Array", new)
        return dlg

    def copy_along_path(self, dlg=None):
        sel = self.ordered_selection()
        if len(sel) < 2:
            self.status_state.setText("Copy Along Path: Formen und zuletzt den Pfad wählen")
            return None
        from .edit_dialogs import CopyAlongPathDialog
        dlg = dlg or CopyAlongPathDialog(self)
        if not (self._no_prompts() or dlg.exec()):
            return dlg
        self.snapshot("Copy Along Path")
        new = dlg.copies(sel[:-1], sel[-1])
        self._add_new("Copy Along Path", new)
        return dlg

    def mirror_across_line(self):
        sel = self.ordered_selection()
        if len(sel) < 2:
            self.status_state.setText("Mirror Across Line: Formen und zuletzt die Spiegellinie wählen")
            return
        line = sel[-1]
        pts = line.polylines()[0][0]
        if len(pts) < 2:
            return
        self.snapshot("Mirror Across Line")
        new = edit.mirror_across_line(sel[:-1], pts[0], pts[-1])
        self._add_new("Mirror Across Line", new)

    def _two_point_done(self, pts):
        a0, a1, b0, b1 = pts
        scale = self.a_twopoint_scale.isChecked() if hasattr(self, "a_twopoint_scale") else True
        self._edit("Two-Point Rotate / Scale", lambda ss: edit.two_point_transform(ss, a0, a1, b0, b1, scale))
        self.set_tool("select")

    def auto_group(self):
        sel = self.canvas.selected_shapes() or list(self.doc.shapes)
        self.snapshot("Auto-Group")
        n = edit.auto_group(sel)
        self.canvas.refresh_shapes(sel)       # one selection change (A-01)
        self.status_state.setText(f"Automatisch gruppieren: {n} Gruppen")
        self._update_edit_actions()
        return n

    def extend_path(self, shape, k, at_end, sp):
        if shape.params.get("locked"):
            return
        self.snapshot("Draw Lines")
        extend_subpath(shape, k, at_end, sp)
        self.canvas.refresh_shape(shape)
        self.canvas.select_ids([shape.id])

    # ------------------------------------------------------------ lock
    def lock_selection(self, on: bool):
        def fn(ss):
            for s in ss:
                if on:
                    s.params["locked"] = True
                else:
                    s.params.pop("locked", None)
        self._edit("Lock" if on else "Unlock", fn, allow_locked=True)

    # -------------------------------------------------------- settings
    def edit_settings(self):
        c = self.canvas
        dlg = QDialog(self)
        dlg.setWindowTitle("Fangen, Gitter, Auswahl")
        f = QFormLayout(dlg)
        grid = ExactSpin(); grid.setRange(0.1, 500); grid.setValue(c.grid_spacing); grid.setSuffix(" mm")
        gsnap = ExactSpin(); gsnap.setRange(0.01, 100); gsnap.setDecimals(3); gsnap.setValue(c.grid_snap)
        gsnap.setSuffix(" mm")
        spx = QSpinBox(); spx.setRange(1, 100); spx.setValue(c.snap_px); spx.setSuffix(" px")
        cpx = QSpinBox(); cpx.setRange(1, 50); cpx.setValue(c.click_px); cpx.setSuffix(" px")
        obj = QCheckBox("An Objekten fangen"); obj.setChecked(c.snap_objects)
        gr = QCheckBox("Am Gitter fangen"); gr.setChecked(c.snap_grid)
        for label, w in (("Visual Grid Spacing", grid), ("Grid Snap Distance", gsnap), ("Objektfang-Abstand", spx),
                         ("Klick-Toleranz", cpx), ("", obj), ("", gr)):
            f.addRow(label, w)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        dlg.fields = dict(grid=grid, gsnap=gsnap, spx=spx, cpx=cpx, obj=obj, gr=gr)

        def apply():
            c.grid_spacing, c.grid_snap = grid.value(), gsnap.value()
            c.snap_px, c.click_px = spx.value(), cpx.value()
            c.snap_objects, c.snap_grid = obj.isChecked(), gr.isChecked()
            for k, v in (("grid_spacing", c.grid_spacing), ("grid_snap", c.grid_snap), ("snap_px", c.snap_px),
                         ("click_px", c.click_px), ("snap_objects", c.snap_objects), ("snap_grid", c.snap_grid)):
                self.settings.setValue(k, v)
            self.a_snap_objects.setChecked(c.snap_objects)
            self.a_snap_grid.setChecked(c.snap_grid)
            c.viewport().update()
        dlg.apply = apply
        if self._no_prompts():
            return dlg
        if dlg.exec():
            apply()
        return dlg


# ------------------------------------------------------------- helpers
def _units(shapes):
    """Selection split into units: a group moves as one."""
    out, seen = [], {}
    for s in shapes:
        if s.groups:
            g = s.groups[0]
            if g in seen:
                out[seen[g]].append(s)
                continue
            seen[g] = len(out)
        out.append([s])
    return out


def _align_unit(unit, how, rb):
    b = edit.union_bounds(unit)
    dx = dy = 0.0
    if how == "left":
        dx = rb[0] - b[0]
    elif how == "right":
        dx = rb[2] - b[2]
    elif how == "top":
        dy = rb[3] - b[3]
    elif how == "bottom":
        dy = rb[1] - b[1]
    if how in ("centers", "hcenter"):
        dx = (rb[0] + rb[2]) / 2 - (b[0] + b[2]) / 2
    if how in ("centers", "vcenter"):
        dy = (rb[1] + rb[3]) / 2 - (b[1] + b[3]) / 2
    for s in unit:
        s.translate(dx, dy)


class _UnitShape:
    """A group seen as one shape (bounds, translate) for distribute."""

    def __init__(self, unit):
        self.unit = unit

    def bounds(self):
        return edit.union_bounds(self.unit)

    def translate(self, dx, dy):
        for s in self.unit:
            s.translate(dx, dy)


def invert_xform(xf):
    a, b, c, d, e, f = xf
    det = a * d - b * c
    if abs(det) < 1e-15:
        raise ValueError("singular")
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f))


def extend_subpath(shape, k: int, at_end: bool, sp_scene: dict) -> None:
    """Continue an open subpath of a path shape with a newly drawn line (scene coordinates)."""
    from ..core import curves
    new = curves.transform(sp_scene, invert_xform(shape.xform))
    subs = shape.params["subpaths"]
    old = curves.to_curves(subs[k])
    if at_end:
        merged = {"start": list(old["start"]), "segs": old["segs"] + new["segs"], "closed": False}
    else:
        rev = curves.reverse(new)
        merged = {"start": list(rev["start"]), "segs": rev["segs"] + old["segs"], "closed": False}
    end = merged["segs"][-1][-2:]
    if math.dist(merged["start"], end) < 1e-6:
        merged["closed"] = True
    subs[k] = merged
