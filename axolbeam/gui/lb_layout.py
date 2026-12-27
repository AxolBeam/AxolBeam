"""Window arrangement modelled on the familiar laser-software layout: icon bars on top
(main + arrange, then numeric edits + text options), creation tools and modifiers on the
left, Cuts / Layers tab group and the Laser panel on the right, palette and mode switches
at the bottom. Only arranges what the other parts built; every action keeps its name,
shortcut and slot. Own code and own icons (theme.py)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QDockWidget, QLabel, QScrollArea, QToolBar

from .theme import ToggleSwitch, set_icon

LAYOUT_VERSION = 2          # saveState / restoreState: older saved arrangements are ignored

# bar contents in the order of the reference; None = separator. Entries: attribute or menu text, icon
MAIN = [("a_new", "new"), ("a_open", "open"), ("a_save", "save"), ("a_import", "import"), None,
        ("a_undo", "undo"), ("a_redo", "redo"), None,
        ("a_cut", "cut"), ("a_copy", "copy"), ("a_paste", "paste"), ("a_delete", "delete"), None,
        ("tool:pan", "pan"), ("a_zsel", "zoom_sel"), None,      # zoom in/out/fit: buttons in the work area, top right
        ("a_overlay", "camera"), ("Trace Image...", "trace"), ("Camera Live View...", "camera_live"), None,
        ("a_preview", "preview"), None, ("Settings...", "settings"), ("Device Settings...", "device")]
ARRANGE = [("a_group", "group"), ("a_ungroup", "ungroup"), None,
           ("Flip Horizontal", "flip_h"), ("Flip Vertical", "flip_v"), ("Mirror Across Line", "mirror"), None,
           ("a_laser_to_sel", "laser_to_sel"), ("Align Left", "align_left"), ("Align Right", "align_right"),
           ("Align Top", "align_top"), ("Align Bottom", "align_bottom"),
           ("Align Horizontal Centers", "align_hcenter"), ("Align Vertical Centers", "align_vcenter"),
           ("Align Centers", "align_centers"), None,
           ("Distribute Horizontal Centers", "dist_h"), ("Distribute Vertical Centers", "dist_v"),
           ("Distribute Horizontally (equal gaps)", "dist_hspace"),
           ("Distribute Vertically (equal gaps)", "dist_vspace"), None,
           ("Make Same Width", "same_w"), ("Make Same Height", "same_h")]
CREATION = [("tool:select", "select"), ("tool:nodes", "nodes"), ("tool:line", "line"), ("tool:rect", "rect"),
            ("tool:polygon", "polygon"), ("tool:ellipse", "ellipse"), ("tool:text", "text"),
            ("tool:position", "position"), ("tool:measure", "measure"), None,
            ("tool:trim", "trim"), ("tool:tabs", "tabs"), ("tool:fillet", "fillet")]
MODIFIERS = [("Offset Shapes...", "offset"), ("Weld", "weld"), ("Boolean Union", "union"),
             ("Boolean Subtract", "subtract"), ("Boolean Intersection", "intersect"), ("Cut Shapes", "cut_shapes"),
             ("Break Apart", "break_apart"), None, ("Grid Array...", "grid_array"),
             ("Circular Array...", "circ_array"), None, ("Set Start Point", "startpoint")]
TABS = ["Console", "Cuts / Layers", "Move", "Macros", "Cameras / Overlays", "Shape Properties", "Pages"]


class LayoutMixin:
    # ------------------------------------------------------------ actions
    def _menu_action(self, text):
        """The menu action with this text (menus first, so a bar never gets a private copy)."""
        def walk(menu):
            for a in menu.actions():
                if a.menu():
                    r = walk(a.menu())
                    if r is not None:
                        return r
                elif (a.property("en") or a.text()).replace("&", "") == text:
                    return a
            return None
        for top in self.menuBar().actions():
            if top.menu():
                r = walk(top.menu())
                if r is not None:
                    return r
        return self._find_action(text)

    def _extra_tool(self, name, label, tip=None):
        """A tool button for a canvas tool that had only a menu entry (Pan, Polygon, Tabs)."""
        a = self.tool_actions.get(name)
        if a is None:
            a = QAction(label, self)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False, n=name: self.set_tool(n))
            grp = self.tool_actions["select"].actionGroup()
            if grp is not None:
                grp.addAction(a)
            self.tool_actions[name] = a
        if tip:
            a.setStatusTip(tip)
        return a

    def _resolve(self, key):
        if key.startswith("tool:"):
            name = key[5:]
            if name not in self.tool_actions:
                labels = {"pan": ("Pan", "Ansicht verschieben: ziehen (auch Leertaste + ziehen, mittlere Maustaste)"),
                          "tabs": ("Tabs", "Brücken setzen: auf die Kontur klicken"),
                          "polygon": ("Polygon", None)}
                lab, tip = labels.get(name, (name.title(), None))
                return self._extra_tool(name, lab, tip)
            return self.tool_actions[name]
        if key.startswith("a_"):
            return getattr(self, key, None)
        return self._menu_action(key)

    def _fill_bar(self, bar: QToolBar, spec):
        # one by one: QToolBar.clear() in PySide deletes actions the bar took over (Modifiers)
        for a in list(bar.actions()):
            bar.removeAction(a)
        bar.setToolButtonStyle(Qt.ToolButtonIconOnly)
        sep = False
        for item in spec:
            if item is None:
                sep = True
                continue
            key, icon_name = item
            a = self._resolve(key)
            if a is None:
                continue
            if sep and bar.actions():
                bar.addSeparator()
            sep = False
            set_icon(a, icon_name)
            bar.addAction(a)
            self._bar_actions.append(a)
            if spec is MODIFIERS or spec is CREATION:
                w = bar.widgetForAction(a)
                if w is not None:
                    w.setProperty("tip_image", icon_name)        # the tooltip shows before/after (glass look)

    def _toolbar_tooltips(self):
        """Tooltips: name and shortcut, as the buttons show only their icon."""
        for a in getattr(self, "_bar_actions", []):
            try:
                name = (a.property("en") or a.text()).replace("&", "").rstrip(".")
                if a is getattr(self, "a_undo", None):
                    name = "Undo"
                elif a is getattr(self, "a_redo", None):
                    name = "Redo"
                ks = a.shortcut().toString(QKeySequence.NativeText)
                t_en = f"{name} ({ks})" if ks else name
                a.setProperty("en_tip", t_en)
                from . import i18n_de
                if i18n_de.LANGUAGE == "de":
                    from .ui14 import _de_tip
                    a.setToolTip(_de_tip(t_en))
                else:
                    a.setToolTip(t_en)
            except RuntimeError:
                pass

    # ------------------------------------------------------------ layout
    def _lightburn_layout(self):
        self._bar_actions = []
        bars = self.toolbars
        # Move Laser to Selection as one button (centre of the selection)
        a = QAction("Move Laser to Selection", self)
        a.triggered.connect(lambda: self.move_laser_to_selection(0.5, 0.5))
        self.a_laser_to_sel = a
        main, arrange = bars.get("Main"), bars.get("Arrange")
        numeric, text = bars.get("Numeric Edits"), bars.get("Text Options")
        tools, mods = bars.get("Creation Tools"), bars.get("Modifiers")
        tool_opts = getattr(self, "tool_bar", None)
        if main is not None:
            self._fill_bar(main, MAIN)
        if arrange is not None:
            self._fill_bar(arrange, ARRANGE)
        if tools is not None:
            self._fill_bar(tools, CREATION)
        if mods is not None:
            self._fill_bar(mods, MODIFIERS)
        # top: row 1 main + arrange, row 2 numeric edits + text options (+ tool options)
        top = [t for t in self.findChildren(QToolBar) if self.toolBarArea(t) == Qt.TopToolBarArea]
        for t in top + [x for x in (tools, mods) if x is not None]:
            if self.toolBarBreak(t):
                self.removeToolBarBreak(t)
        hidden_top = [t for t in top if t not in (main, arrange, numeric, text, tool_opts, mods)]
        vis = {t: t.isVisibleTo(self) for t in top}
        for t in top:
            self.removeToolBar(t)
        for t in (main, arrange):
            if t is not None:
                self.addToolBar(Qt.TopToolBarArea, t)
                t.show()
        self.addToolBarBreak(Qt.TopToolBarArea)
        for t in (numeric, text, tool_opts):
            if t is not None:
                self.addToolBar(Qt.TopToolBarArea, t)
        if numeric is not None:
            numeric.show()
            nb = getattr(self, "numbar", None)
            if nb is not None:
                # the widget action came over from the old main bar hidden and disabled: show it again
                for a in numeric.actions():
                    if numeric.widgetForAction(a) is nb:
                        a.setVisible(True)
                        a.setEnabled(True)
                nb.show()
        if text is not None:
            text.show()                    # always there, active only for text (see _stage8_selection)
        if tool_opts is not None:
            tool_opts.setVisible(vis.get(tool_opts, False))
        if hidden_top:
            self.addToolBarBreak(Qt.TopToolBarArea)
            for t in hidden_top:
                self.addToolBar(Qt.TopToolBarArea, t)
                t.setVisible(vis.get(t, False))
        # left: creation tools, modifiers below in the same column
        for t in (tools, mods):
            if t is not None:
                self.removeToolBar(t)
                self.addToolBar(Qt.LeftToolBarArea, t)
                t.setOrientation(Qt.Vertical)
                t.show()
        # bottom: the palette; Move / Size / Rotate / Shear live in the status bar
        modes = bars.get("Modes")
        if modes is not None:
            modes.hide()
        for t in self.findChildren(QToolBar):
            t.setMovable(True)
        self._arrange_docks()
        self._arrange_status_bar()
        self._sync_text_bar()
        self._toolbar_tooltips()
        QTimer.singleShot(0, self._toolbar_tooltips)       # after the saved hotkeys

    # ------------------------------------------------------------ left column(s)
    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_bars_soon()

    def _fit_bars_soon(self, _shown=None):
        if getattr(self, "_bar_actions", None) is not None and not getattr(self, "_fit_pending", False):
            self._fit_pending = True
            QTimer.singleShot(0, self._fit_bars)

    def _fit_bars(self):
        self._fit_left_bars()
        from .glas_layout import fit_top_bars
        fit_top_bars(self)

    def _fit_left_bars(self):
        """Creation tools and modifiers share one column when the window is tall enough,
        otherwise the modifiers get a second column (nothing hides behind an overflow arrow)."""
        self._fit_pending = False
        bars = getattr(self, "toolbars", {})
        tools, mods = bars.get("Creation Tools"), bars.get("Modifiers")
        try:
            if tools is None or mods is None or not mods.isVisible() or not tools.isVisible():
                return
        except RuntimeError:                  # the window was closed before this queued call ran
            return
        if self.toolBarArea(tools) != Qt.LeftToolBarArea or self.toolBarArea(mods) != Qt.LeftToolBarArea:
            return
        cw = self.centralWidget()
        need = tools.sizeHint().height() + mods.sizeHint().height() + 6
        two = cw is not None and cw.height() < need
        if two == self.toolBarBreak(mods):
            return
        if two:
            self.insertToolBarBreak(mods)
        else:
            self.removeToolBarBreak(mods)

    def _arrange_docks(self, reset=False):
        docks = getattr(self, "docks", {})
        tabs = [docks[t] for t in TABS if t in docks]
        laser = docks.get("Laser")
        if not tabs or laser is None:
            return
        for d in tabs + [laser]:
            d.setFloating(False)
            self.removeDockWidget(d)
            w = d.widget()
            if w is not None and not isinstance(w, QScrollArea):
                # tall panels scroll inside their dock instead of stretching the window
                sa = QScrollArea()
                sa.setObjectName(w.objectName() or d.objectName())
                sa.setWidgetResizable(True)
                sa.setFrameShape(QScrollArea.NoFrame)
                sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                d.setWidget(sa)
                sa.setWidget(w)
        if reset:
            # tab strips that no longer belong to a tab group stay visible in Qt: hide them
            # (the strip of the new group is shown again by Qt)
            from PySide6.QtWidgets import QTabBar
            for tb in self.findChildren(QTabBar):
                if tb.parent() is self:
                    tb.hide()
        self.addDockWidget(Qt.RightDockWidgetArea, tabs[0])
        self.splitDockWidget(tabs[0], laser, Qt.Vertical)
        for d in tabs[1:]:
            self.tabifyDockWidget(tabs[0], d)
        for d in tabs + [laser]:
            d.show()
        if "Cuts / Layers" in docks:
            docks["Cuts / Layers"].raise_()
            QTimer.singleShot(0, docks["Cuts / Layers"].raise_)
        self.setTabPosition(Qt.RightDockWidgetArea, self.tabPosition(Qt.RightDockWidgetArea))
        self.resizeDocks([tabs[0], laser], [430, 440], Qt.Vertical)
        self.resizeDocks([laser], [590], Qt.Horizontal)

    def _arrange_status_bar(self):
        sb = self.statusBar()
        modes_box = self.status_modes["move"].parentWidget() if getattr(self, "status_modes", None) else None
        for w in (modes_box, self.status_xy, self.status_state):
            if w is not None:
                sb.removeWidget(w)
        if modes_box is not None:
            sb.addWidget(modes_box)
            modes_box.show()
        sb.addWidget(self.status_xy)
        self.status_xy.show()
        self.status_xy.setMinimumWidth(230)
        self.status_xy.setContentsMargins(16, 0, 0, 0)       # gap after the Snap Grid switch
        sb.addWidget(self.status_state, 1)
        self.status_state.show()

    def _sync_text_bar(self):
        """Text Options stay in place and are active only with a text selected or the text tool."""
        if not hasattr(self, "text_bar"):
            return
        on = self.canvas.tool == "text" or any(s.kind == "text" for s in self.canvas.selected_shapes())
        self.text_bar.setEnabled(on)
