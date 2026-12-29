"""Main window: layout and workflow modelled on the familiar laser-software
arrangement (tools left, work area centre, colour palette bottom,
Cuts / Layers and Laser panels right). Own code and own icons."""
from __future__ import annotations
from .winfit import fit_resize

import copy
import os
import threading
from itertools import takewhile

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QImage, QKeySequence
from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QSlider, QToolBar, QVBoxLayout, QWidget)

from . import start_check as SC, z_height
from ..core import usersettings
from ..core.document import Document, Layer, Shape, id_unclear, make_own
from ..core.material import Rules
from ..core.gcode import GcodeOptions, OutOfBounds, absolute_z, frame_lines, generate, own_z
from ..grbl.driver import GrblDriver, GrblError
from ..grbl.sim import GrblSim, from_env as _sim_from_env
from ..transport import open_transport
from .camera_panel import PARK_XY, CameraPanel
from .first_drive import Consent
from .macros import MacrosPanel
from .number_field import commit_typing
from .preview import PreviewDialog
from .texts import num, t as _txt
from .canvas import Canvas, CanvasArea
from .shape_tools import ShapeToolsMixin
from .tools12_ui import Tools12Mixin
from .devices_ui import DevicesMixin
from .ui14 import UiMixin
from .lb_layout import LayoutMixin
from .image_tools import ImageToolsMixin
from .edit_ops import EditOpsMixin
from .panels import ConsolePanel, DriverBridge, LaserPanel, LayersPanel, MovePanel, PaletteBar
from .theme import icon
from .laser_ops import LaserOpsMixin
from .pi_ui import PiMixin
from .resume_ui import ResumeMixin
from .workpiece_ui import WorkpieceMixin

from ..core.formats import FORMATS, EXPORT_EXT, IMPORT_EXT
from ..core.imageio import IMAGE_EXT


def _patterns(suffixes):
    return " ".join("*" + ext for ext in suffixes)


def _file_filter():
    patterns = _patterns(IMPORT_EXT + IMAGE_EXT)
    return ";;".join([
        f"{_txt('filedlg.all')} (*.axb *.lwk *.lwpkg *.lbrn2 *.lbrn {patterns})",
        "AxolBeam (*.axb *.lwk *.lwpkg)", "LightBurn (*.lbrn2 *.lbrn)",
        *(f"{fmt.label} ({_patterns(fmt.suffixes)})" for fmt in FORMATS),
        f"{_txt('filedlg.images')} ({_patterns(IMAGE_EXT)})",
    ])


FILE_FILTER = _file_filter()
EXPORT_FILTER = ";;".join(f"{fmt.label} (*{fmt.suffixes[0]})" for fmt in FORMATS if fmt.write)
IMPORT_ONLY = (".lbrn", ".lbrn2", ".lbart", ".clb")



def macro_has_beam(lines) -> bool:
    ""
    import re as _re
    from ..grbl.protocol import clean_gcode_line
    for l in lines:
        if "\n" in str(l).rstrip("\r\n") or "\r" in str(l).rstrip("\r\n"):
            return True
        u = clean_gcode_line(str(l))
        if _re.search(r"S\+?0*[1-9]", u) or _re.search(r"S\+?0*\.0*[1-9]", u):
            return True
        if _re.search(r"M[+]?0*[34](?![0-9])", u) and not _re.search(r"S[+]?(?:0+(?:[.]0*)?|[.]0+)(?![0-9.])", u):
            return True
    return False


def unreferenced_z(driver, lines):
    """Free text has modal units, direction and offsets. Only the jog buttons know physical up."""
    from ..grbl.protocol import clean_gcode_line
    return (driver is not None and not (getattr(driver, "homed", False) or getattr(driver, "manual_zero", False))
            and any("Z" in clean_gcode_line(line) for line in lines))


def with_beam_off(lines):
    """Terminate an external job before the program end or EOF. Never edit the user's file."""
    import re
    from ..grbl.protocol import clean_gcode_line
    out, stopped, dark, any_code = [], False, False, False
    for line in lines:
        word = re.sub(r"^N\d+", "", clean_gcode_line(line))
        if word:
            any_code = True
            end = re.search(r"M\+?0*(?:2|30)(?:\.0*)?(?![\d.])", word)
            air = re.search(r"M\+?0*9(?:\.0*)?(?![\d.])", word)
            if end or air:
                # A switch in a motion block cannot safely be split out or reordered.
                if not re.fullmatch(r"(?:M\+?0*(?:2|30|5|9)(?:\.0*)?|S0+(?:\.0*)?)+", word):
                    raise ValueError(_txt("start.file.mixed"))
                if end and not stopped:
                    out.append("M5 S0")
                    stopped = dark = True
                elif air and not dark:
                    out.append("S0")
                    dark = True
                stopped |= "5" in word
            else:
                stopped = is_off_line(word) and "5" in word
                dark = is_beam_off(word)
        out.append(line)
    if any_code and not stopped:
        out.append("M5 S0")
    return out


def is_beam_off(line) -> bool:
    """An off line that says something about the beam: M5 or S0, not the air alone."""
    from ..grbl.protocol import clean_gcode_line
    return is_off_line(line) and any(w in clean_gcode_line(str(line)).upper() for w in "5S")


def is_off_line(line) -> bool:
    """Only switches something off (M5, M9, S0): goes out also while the camera drives. Judged is the line as the
    driver sends it, cleaned by the same function: nested brackets were read differently here and hid a move."""
    import re as _re
    from ..grbl.protocol import clean_gcode_line
    if "\n" in str(line) or "\r" in str(line):
        return False
    return bool(_re.fullmatch(r"(M0*[59]|S0+(\.0*)?)+", clean_gcode_line(str(line))))


class MainWindow(PiMixin, WorkpieceMixin, ResumeMixin, EditOpsMixin, LaserOpsMixin, ShapeToolsMixin, ImageToolsMixin, Tools12Mixin, DevicesMixin,
                 UiMixin, LayoutMixin, QMainWindow):
    manual_beam_refused = Signal(str)

    def __init__(self, path: str | None = None):
        super().__init__()
        self.doc = Document()
        self.path: str | None = None
        self.undo_stack: list[tuple] = []   # (label, document json, selected ids, state id)
        self.redo_stack: list[tuple] = []
        self.undo_depth = 100
        self._state = 0          # id of the current document state
        self._state_seq = 0
        self._bg_orders: set = set()     # orders to the laser on their way (_bg): (connection, own mark)
        self._saved_state = 0    # state id at the last save / open (no star in the title)
        self._merge = (None, 0.0)
        self.clipboard: list[dict] = []
        self.current_layer = 0
        self.bridge = DriverBridge()
        from .fresh_button import count_stops_of
        count_stops_of(self)
        self.sim: GrblSim | None = None
        self.settings = usersettings.settings()     # with AXOLBEAM_CONFIG (tests, second profile) not the registry
        self._early_theme()
        self.rules = Rules.load()
        self._load_layer_defaults()
        self.z_reference: str | None = None   # time of the last valid surface measurement
        from ..core import beam_mark
        mark = beam_mark.get()                # a danger that was open when the program ended is still open
        self._link_gone = bool(mark)          # the line broke (emergency stop, cable), nobody disconnected
        self._beam_unknown = bool(mark)       # ... during a job or with the beam on: nobody knows whether it is off
        self._beam_was_unknown = bool(mark)   # ... and the next connection starts nothing that drives
        self._job_was_lost = mark == "job"
        self._beam_seen = False               # by the last status report
        self._job_mark = None                 # the job the mark was put for at its start: a crash is a danger too
        self._job_seen_still = None           # the last job after whose end the controller reported "Idle"
        self._init_laser_ops()
        self._init_tools12()
        self._init_devices()
        self._init_ui14()
        QTimer.singleShot(5000, self, self.auto_backup)      # all settings, once a day
        self._title_name = None
        self.setWindowTitle("Unbenannt")
        fit_resize(self, 1600, 950)

        self.canvas = Canvas(self.doc)
        self._init_edit_ops()
        self.canvas_area = CanvasArea(self.canvas)
        self.setCentralWidget(self.canvas_area)
        self._build_actions()
        self._build_toolbars()
        self._build_docks()
        self._wire()
        self.status_xy = QLabel("x: -  y: -")
        self.status_state = QLabel("Ready")
        self.statusBar().addWidget(self.status_state, 1)
        self.statusBar().addPermanentWidget(self.status_xy)
        self._init_stage8_tools()
        self._init_pi()
        self._init_resume()
        self._finish_tools12()
        self._finish_devices()
        self._build_ui14()
        from .menu_groups import group_commands
        group_commands(self)
        if path:
            self.open_path(path)
        self._history_changed()
        self._update_edit_actions()
        QTimer.singleShot(0, self.canvas.fit)

    # ------------------------------------------------------------ building
    def paintEvent(self, e):
        from PySide6.QtGui import QPainter

        from .glas_layout import paint_ground
        p = QPainter(self)
        paint_ground(p, self.width(), self.height())

    def _early_theme(self):
        """The look before anything is built: the icons and the widgets are made for it."""
        from PySide6.QtWidgets import QApplication
        from . import theme
        theme.apply(QApplication.instance())

    def _act(self, text, slot, shortcut=None, icon_name=None, tip=None):
        a = QAction(icon(icon_name) if icon_name else text, text, self) if icon_name else QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
        # the click's "checked" flag is not passed on: slots with optional parameters
        # (values, path, dlg ...) must start empty, as from the menu
        a.triggered.connect(lambda _checked=False, s=slot: s())
        return a

    def _build_actions(self):
        self.a_new = self._act("New", self.new_doc, "Ctrl+N", "new")
        self.a_open = self._act("Open...", self.open_dialog, "Ctrl+O", "open")
        self.a_import = self._act("Import...", self.import_dialog, "Ctrl+I", "import")
        self.a_save = self._act("Save", self.save, "Ctrl+S", "save")
        self.a_saveas = self._act("Save As...", self.save_as, "Ctrl+Shift+S")
        self.a_export = self._act("Save G-code...", self.save_gcode, "Alt+Shift+L")
        self.a_rungc = self._act("Run GCode...", self.run_gcode_file, None)
        self.a_ruida = self._act("Save as Ruida file (untested)...", self.save_ruida, None)
        self.a_undo = self._act("Undo", self.undo, "Ctrl+Z", "undo")
        self.a_redo = self._act("Redo", self.redo, "Ctrl+Shift+Z")
        self.a_cut = self._act("Cut", self.cut_sel, "Ctrl+X")
        self.a_copy = self._act("Copy", self.copy_sel, "Ctrl+C")
        self.a_paste = self._act("Paste", lambda: self.paste(False), "Ctrl+V")
        self.a_paste_ip = self._act("Paste in Place", lambda: self.paste(True), "Alt+V")
        self.a_invert = self._act("Invert Selection", self.invert_selection, "Ctrl+Shift+I")
        self.a_dupdel = self._act("Delete Duplicates", self.delete_duplicates, "Alt+D")
        self.a_preview = self._act("Preview", self.preview, "Alt+P", "preview")
        self.a_zsel = self._act("Zoom to Selection", self.zoom_selection, "Ctrl+Shift+A")
        self.a_zin = self._act("Zoom In", lambda: self.canvas.scale(1.25, 1.25), "Ctrl+=")
        self.a_zout = self._act("Zoom Out", lambda: self.canvas.scale(0.8, 0.8), "Ctrl+-")
        self.a_delete = self._act("Delete", self.delete_selected, "Delete", "delete")
        self.a_selall = self._act("Select All", lambda: self.canvas.select_ids(list(self.canvas.items_by_id)), "Ctrl+A")
        self.a_dup = self._act("Duplicate", self.duplicate, "Ctrl+D")
        self.a_group = self._act("Group", self.group_selected, "Ctrl+G")
        self.a_ungroup = self._act("Ungroup", self.ungroup_selected, "Ctrl+U")
        self.a_exportf = self._act("Export...", self.export_dialog, "Alt+X")
        self.a_fit = self._act("Zoom to Page", self.canvas.fit, "Ctrl+0")
        m = self.menuBar()
        fm = m.addMenu("&File")
        for a in (self.a_new, self.a_open, self.a_import, None, self.a_save, self.a_saveas, self.a_exportf, self.a_export,
                  self.a_ruida, self.a_rungc, None):
            fm.addSeparator() if a is None else fm.addAction(a)
        fm.addSeparator()
        fm.addAction(self._act("Save Background Capture...", lambda: self.camera_panel.save_background()))
        fm.addAction(self._act("Exit", self.close, "Ctrl+Q"))
        em = m.addMenu("&Edit")
        self.a_history = self._act("Undo History...", self.show_history)
        for a in (self.a_undo, self.a_redo, self.a_history, None, self.a_cut, self.a_copy, self.a_paste,
                  self.a_paste_ip, None, self.a_selall, self.a_invert, self.a_dup, self.a_delete, None, self.a_dupdel):
            em.addSeparator() if a is None else em.addAction(a)
        am = m.addMenu("&Arrange")
        am.addAction(self.a_group)
        am.addAction(self.a_ungroup)
        am.addSeparator()
        am.addAction(self._act("Move to Center of Page", self.center_selection, "P"))
        am.addAction(self._act("Rotate 90° clockwise", lambda: self.rotate_selection(-90), "."))
        am.addAction(self._act("Rotate 90° counter-clockwise", lambda: self.rotate_selection(90), ","))
        self.a_flip_h = self._act("Flip Horizontal", lambda: self.flip_selection(True), "Ctrl+Shift+H")
        am.addAction(self.a_flip_h)
        self.a_flip_v = self._act("Flip Vertical", lambda: self.flip_selection(False), "Ctrl+Shift+V")
        am.addAction(self.a_flip_v)
        self.a_overlay = self._act("Update Overlay", lambda: self.camera_panel.update_overlay(), None, "camera",
                                   "Kamerabild der ausgewählten Kamera unter die Arbeitsfläche legen")
        tm = m.addMenu("&Tools")
        tm.addAction(self.a_overlay)
        self._build_edit_menus(m, em, am, tm)
        self._build_image_menus(em, tm, am)
        tm.addAction(self._act("Calibrate Camera...", lambda: self.camera_panel.calibrate()))
        tm.addAction(self._act("Calibrate Lens...", lambda: self.camera_panel.calibrate_lens()))
        tm.addAction(self._act("Manage Cameras...", lambda: self.camera_panel.manage()))
        tm.addAction(self._act("Camera Settings...", lambda: self.camera_panel.settings_dialog()))
        tm.addAction(self._act("Camera Live View...", lambda: self.camera_panel.open_live(), "Ctrl+Shift+L", "camera",
                               "Live-Bild der Kameras, umschaltbar"))
        lt = m.addMenu("&Laser Tools")
        lt.addAction(self._act("Device Settings...", lambda: self.device_settings()))
        lt.addAction(self._act("Machine Settings...", lambda: self.machine_settings()))
        lt.addAction(self._act("Optimization Settings...", lambda: self.optimization_settings()))
        # the job options, which the glass look shows nowhere; the panel stays the one that holds the values
        from .texts import bind, t as _tx
        self.act_return_origin, self.act_optimize, self.act_remove_overlaps = (
            bind(QAction(self, checkable=True), k) for k in ("job.return_origin", "job.optimize", "job.remove_overlaps"))
        self.act_cap = bind(QAction(self), "job.cap")
        self.act_cap.triggered.connect(lambda: self.ask_power_cap())
        for a, k in ((self.act_optimize, "job.optimize"), (self.act_remove_overlaps, "job.remove_overlaps"),
                     (self.act_return_origin, "job.return_origin"), (self.act_cap, "job.cap")):
            bind(a, k + ".tip", "toolTip", value="100")
            lt.addAction(a)
        lt.addAction(self._act(_tx("zones.menu"), lambda: self.zones_dialog(), None, None, _tx("zones.tip")))
        lt.addSeparator()
        lt.addAction(self._act("Set Start Point", lambda: (self.canvas.set_tool("startpoint"),
                                                           self.show_start_arrows())))
        lt.addAction(self._act("Show Last Position", lambda: self.show_last_position()))
        em.addSeparator()
        em.addAction(self._act("Generate Path from Cut", lambda: self.generate_path_from_cut()))
        ml = am.addMenu("Move Laser to Selection")
        for text, fx, fy in (("Center", 0.5, 0.5), ("Upper Left", 0, 1), ("Upper Right", 1, 1),
                             ("Lower Left", 0, 0), ("Lower Right", 1, 0), ("Top Center", 0.5, 1),
                             ("Bottom Center", 0.5, 0), ("Left Center", 0, 0.5), ("Right Center", 1, 0.5)):
            ml.addAction(self._act(text, lambda _=False, fx=fx, fy=fy: self.move_laser_to_selection(fx, fy)))
        vm = m.addMenu("&Window")
        self.window_menu = vm
        for a in (self.a_fit, self.a_zsel, self.a_zin, self.a_zout, None, self.a_preview):
            vm.addSeparator() if a is None else vm.addAction(a)
        vm.addAction(self._act("Job Log...", lambda: self.job_log()))
        self._build_shape_menus(em, am, tm, vm)
        self._build_tools12(tm, lt, am)
        self._build_devices_menu(lt)
        vm.addSeparator()
        from PySide6.QtGui import QShortcut
        QShortcut(QKeySequence("Pause"), self, activated=lambda: (self.laser.btn_pause.toggle(), self.toggle_pause()))
        from .stop_bar import StopBar
        self.stop_bar = StopBar(self)               # Ctrl+Pause, also where a window shuts this one

    def _build_toolbars(self):
        top = QToolBar("Main")
        top.setObjectName("main")
        for a in (self.a_new, self.a_open, self.a_save, self.a_import, None, self.a_undo, self.a_delete,
                  None, self.a_preview, self.a_overlay):
            top.addSeparator() if a is None else top.addAction(a)
        top.addSeparator()
        self._build_numeric_bar(top)
        self.addToolBar(Qt.TopToolBarArea, top)

        tools = QToolBar("Tools")
        tools.setObjectName("tools")
        grp = QActionGroup(self)
        self.tool_actions = {}
        for name, label, key in (("select", "Select", "Ctrl+Shift+Space"), ("line", "Draw Lines", "Ctrl+L"),
                                 ("rect", "Rectangle", "Ctrl+R"), ("ellipse", "Ellipse", "Ctrl+E"),
                                 ("position", "Position Laser", "Alt+L")):
            a = QAction(icon(name), label, self)
            a.setCheckable(True)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(lambda _=False, n=name: self.canvas.set_tool(n))
            grp.addAction(a)
            tools.addAction(a)
            self.tool_actions[name] = a
        self._build_draw_tools(tools, grp)
        self.tool_actions["select"].setChecked(True)
        self.addToolBar(Qt.LeftToolBarArea, tools)
        self._build_modes_bar()

        pal = QToolBar("Colors")
        pal.setObjectName("palette")
        self.palette = PaletteBar()
        # the colour row scrolls sideways in a narrow window instead of forcing its width
        from PySide6.QtWidgets import QScrollArea, QSizePolicy
        class _PaletteScroll(QScrollArea):
            """Asks for the full width of the colour row: when the colour bar shares one row with the start bar,
            the colours get all the room the start buttons do not need (no empty strip next to the buttons)."""

            def sizeHint(self):
                s = super().sizeHint()
                w = self.widget()
                if w is not None:
                    s.setWidth(max(s.width(), w.sizeHint().width() + 4))
                return s

        ps = _PaletteScroll()
        ps.setObjectName("palette_scroll")
        ps.setFrameShape(QScrollArea.NoFrame)
        ps.setWidgetResizable(True)
        ps.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        ps.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        ps.setWidget(self.palette)
        ps.setMinimumWidth(200)
        ps.setFixedHeight(self.palette.sizeHint().height() + ps.horizontalScrollBar().sizeHint().height())
        ps.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.palette_scroll = ps
        pal.addWidget(ps)
        self.addToolBar(Qt.BottomToolBarArea, pal)

    def _dock(self, title, widget, area=Qt.RightDockWidgetArea):
        d = QDockWidget(title, self)
        d.setObjectName(title)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(area, d)
        self.window_menu.addAction(d.toggleViewAction())
        return d

    def _build_docks(self):
        # right side as in the familiar layout: tab group on top, Laser panel below
        self.layers = LayersPanel(self.doc)
        self.layers.rules = self.rules
        self.layers.remember = self.remember_layer
        self.layers.remember_all = self.remember_layer_all
        self.layers.recolorRequested = self.recolor_layer
        self.laser = LaserPanel()
        for act, box in ((self.act_return_origin, self.laser.return_origin), (self.act_optimize, self.laser.optimize),
                         (self.act_remove_overlaps, self.laser.remove_overlaps)):
            act.setChecked(box.isChecked())
            act.toggled.connect(box.setChecked)
            box.toggled.connect(act.setChecked)
        from .texts import bind
        self.laser.cap.valueChanged.connect(lambda v: bind(self.act_cap, "job.cap.tip", "toolTip", value=f"{v:g}"))
        self.move = MovePanel()
        self.console = ConsolePanel()
        self.camera_panel = CameraPanel(self, self.canvas)
        d_layers = self._dock("Cuts / Layers", self.layers)
        d_laser = self._dock("Laser", self.laser)
        d_move = self._dock("Move", self.move)
        d_console = self._dock("Console", self.console)
        d_cam = self._dock("Cameras / Overlays", self.camera_panel)
        self.macros = MacrosPanel()
        d_macros = self._dock("Macros", self.macros)
        self.splitDockWidget(d_layers, d_laser, Qt.Vertical)
        self.tabifyDockWidget(d_layers, d_move)
        self.tabifyDockWidget(d_move, d_console)
        self.tabifyDockWidget(d_console, d_macros)
        self.tabifyDockWidget(d_macros, d_cam)
        d_layers.raise_()
        self.resizeDocks([d_layers, d_laser], [520, 340], Qt.Vertical)
        self.resizeDocks([d_layers], [430], Qt.Horizontal)
        self.camera_panel.message.connect(self.status_state_text)

    def look_blocks(self) -> bool:
        """Before a drive to a place aimed at on the bed: what is seen in a picture only to look at lies centimetres
        beside its real place."""
        if not self.canvas.only_to_look():
            return False
        from .texts import t
        self.camera_panel.line(t("scan.look.position"))
        return True

    def _position_clicked(self, x: float, y: float) -> None:
        """The tool "Position Laser": the head drives to the click."""
        if self.look_blocks():
            return
        m = self._to_machine((x, y))
        self._bg(lambda d: d.jog_to(m[0], m[1], self.move.speed.value()), "Positioniere")

    def status_state_text(self, text: str):
        if hasattr(self, "status_state"):
            self.status_state.setText(text)

    # ------------------------------------------------- services for the camera panel
    def driver(self) -> GrblDriver | None:
        return self._drv()

    def head_position(self):
        d = self._drv()
        if d and d.status.mpos:
            return float(d.status.mpos[0]), float(d.status.mpos[1])
        return None

    def jog_speed(self) -> float:
        return self.move.speed.value()

    def park_head(self):
        """Called from a worker thread: move the head out of the overview camera's view."""
        d = self._drv()
        if d:
            d.jog_to(*PARK_XY, self.jog_speed())
            d.wait_idle()

    def move_order(self, fn, label):
        ""
        d = self._drv()
        tk = {"done": d is None, "ok": False, "seq": None, "drv": d, "stops": getattr(d, "stop_count", 0)}

        def go(d):
            try:
                if getattr(d, "stop_count", 0) != tk["stops"]:
                    raise GrblError("Vorher gestoppt, nicht gefahren.")
                fn(d)
                tk["ok"] = True
            finally:
                tk["seq"] = getattr(d, "_status_seq", None)
                tk["done"] = True
        self._last_move = tk
        if self._bg(go, label) is False:
            tk["done"] = True                   # no worker to finish this refused order
        return tk

    def move_head(self, x, y):
        return self.move_order(lambda d: d.jog_to(x, y, self.jog_speed()), "Positioniere")

    def homes(self):
        """Has this laser a zero run? True / False, None = not known. Then it is asked beside the window, once per
        connection and only when the controller already reports a state; without an answer it stays unknown."""
        if getattr(self.device, "no_homing", False) or getattr(self.device, "no_limit_switches", False):
            return False
        d = self.drv_now()
        if d is None:
            return None
        asked = getattr(self, "_homes_ask", None)       # [connection, values, answered or given up]
        mine = asked is not None and asked[0] is d
        seen = getattr(d, "_settings_seen", None) or (asked[1] if mine else {})
        try:
            return float(seen[22]) != 0.0
        except (KeyError, TypeError, ValueError):
            pass
        state = getattr(d.status, "state", "") or ""
        if mine or getattr(d, "busy", False) or not state.startswith(("Idle", "Alarm")):
            return None
        self._homes_ask = asked = [d, {}, False]

        def ask():
            try:
                asked[1] = dict(d.settings())
            except Exception:  # noqa: BLE001 - no answer: stays unknown
                pass
            asked[2] = True
        threading.Thread(target=ask, daemon=True, name="homes").start()
        return None

    def _move_stop(self) -> None:
        """STOP between the arrows: decided where the STOP of every window is (sw.stop), the beam included."""
        from ..core.setup_wizard import stop
        d = self.bridge.drv
        if d is not None:
            stop(d, wait=False, abort_job=self.stop_job)

    def need_home(self) -> bool:
        """Connected, but the place of the head is not known before a zero run: the displays show no numbers and the
        arrows (and Z down) are grey. Only for what is shown; the driver keeps its own lock. A laser without a zero
        run is not asked for one."""
        d = self.drv_now()
        if d is None or not getattr(d, "connected", False) or self.home_ok():
            return False
        return self.homes() is not False

    def home_free(self, parent=None) -> bool:
        ""
        from .glas_controls import has_z
        if self._drv() is None or not has_z(self):
            return True                         # not connected: said where it was asked for
        if not self.bridge.is_real:
            return True
        # the yes belongs to the place the head stands at: not while it drives (also when the last report still says
        # "Idle" from before the step), and not after it was driven
        d = self._drv()
        def stands():
            return self._stands(d) or self._reports_stand(d)
        if stands():
            pos, count = d.status.mpos, getattr(d, "drive_count", 0)
            if not self._ask_real("home.free.title", _txt("home.free.text"), parent):
                return False
            still, now = stands(), d.status.mpos
            if still and getattr(d, "drive_count", 0) == count \
                    and (pos is None or now is not None and all(abs(a - b) <= 0.02 for a, b in zip(pos, now))):
                return True
        self.status_state.setText(_txt("home.free.moving"))
        return False

    def home_head(self, asked: bool = False):
        """asked: whoever calls has put the question of home_free() already."""
        if not asked and not self.home_free():
            d = self.drv_now()
            return {"done": True, "ok": False, "seq": None, "drv": d, "stops": getattr(d, "stop_count", 0)}
        self.invalidate_reference("Homing")
        self.invalidate_bed("Homing")
        return self.move_order(lambda d: d.home(), "Homing")

    def add_shapes(self, shapes):
        self.snapshot("Add")
        for s in shapes:
            self.doc.add(s)
            self.canvas._add_item(s)
        self.canvas.select_ids([s.id for s in shapes])
        self.layers.refresh()

    def selection_bounds(self):
        sel = self.canvas.selected_shapes()
        return self.doc.bounds(sel) if sel else None

    def confirm_real(self, what: str, beam: bool = True) -> bool:
        return self._confirm_real(what, beam)

    def burn_shapes(self, shapes, speed: float, power: float, what: str = "start"):
        """Camera alignment pattern: preview, frame or burn only these shapes, as a
        line engraving (never a cut layer), absolute coordinates, through the normal
        checks (work area, power cap, confirmation on the real laser)."""
        d = self._drv() if what != "preview" else None
        if what != "preview" and (self._search_refuses(d) or d is not None and (
                self._start_refused(d) or self._aux_refuses(what != "frame"))):
            return False
        tmp = Document(self.doc.width, self.doc.height)
        tmp.thickness = self.doc.thickness


        l = tmp.layers[0] = Layer(0)
        l.mode, l.action, l.auto_values = "line", "score", False
        l.speed, l.max_power, l.min_power, l.passes = float(speed), float(power), 0.0, 1
        for s in shapes:
            s = copy.deepcopy(s)
            s.layer = 0
            tmp.add(s)
        if what == "frame":
            d = self._drv()
            b = tmp.bounds()
            if d and b and not self._frame_locked():
                try:
                    from ..core.dialect import adapt
                    lines = adapt(frame_lines(b, feed=self.move.speed.value()), self.device)
                    yes = self._ask_start(d, lines, _txt("frame.ask"), beam=False) if SC.wanted(self, d) else True
                    if yes:
                        self._hand_over(d, yes, lines)
                except GrblError as e:
                    QMessageBox.warning(self, "Frame", str(e))
            return
        try:
            r = generate(tmp, GcodeOptions(max_power_cap=self.laser.cap.value(), device=self.device,
                                           return_to_origin=self.laser.return_origin.isChecked()))
        except OutOfBounds as e:
            QMessageBox.warning(self, "Außerhalb des Arbeitsbereichs", str(e))
            return False
        if what == "preview":
            PreviewDialog(r.lines, self.doc.width, self.doc.height, title="Kamera-Muster", parent=self).exec()
            return
        d = self._drv()
        if not d:
            QMessageBox.information(self, "Muster", "Nicht verbunden.")
            return False
        from . import burn_place
        place, basis = burn_place.ground(self, d), SC.snapshot(self)
        if not self._checklist_ok():
            return False
        if self._drv() is not d or not burn_place.holds(place, self, d) or SC.snapshot(self) != basis:
            self._warn("Start", _txt("start.changed"))
            return False
        if not z_height.require_now(self, d):
            return False
        # marks and patterns are burnt at the height and the place the head has now: no Z and no zero run of the
        # owner's own commands, and no absolute Z of the job
        if own_z(self.device):
            self._warn(_txt("zref.title"), _txt("z.owncode"))
            return False
        if absolute_z(r.lines):
            self._warn(_txt("zref.title"), _txt("z.absolute"))
            return False
        # what really comes out: the power cap and the limits of the device are in the lines, not in the fields
        from ..core.gcode import burnt_values
        real = [] if r.own_codes else burnt_values(r)
        if real:
            power, speed = max(v[2] for v in real), max(v[4] for v in real)
        else:
            power = min(float(power), self.laser.cap.value())
        yes = self._confirm_start(d, _txt("start.ask.pattern", speed=num(speed), power=num(power, 1)), True,
                                  lines=r.lines, aux=True, drawing=False)
        if not yes:
            return False
        before = self._job_meta
        self._marks_meta(_txt("start.pattern.name"))
        self._job_meta["foreign"] = True        # its end switches the extraction off, and counts no serial number
        if yes is True:                         # else done before the check
            self.move.adj_speed.setValue(100)
            self.move.adj_power.setValue(100)
            self.aux_event("start")
        try:
            self._hand_over(d, yes, r.lines, on_progress=self.bridge.progress.emit)
        except GrblError as e:
            self._job_meta = before
            self._aux_off_again(d, yes)
            if yes is True:
                self.aux_event("error")
            QMessageBox.warning(self, "Muster", str(e))
            return False
        return True             # the job was taken by the controller (review F15: callers need to know)

    def _wire(self):
        c = self.canvas
        c.cursorMoved.connect(lambda x, y: self.status_xy.setText(self._cursor_text(x, y)))
        self._wire_edit_ops()
        c.shapeCreated.connect(self.add_shape)
        c.shapesMoved.connect(self._after_move)
        c.moveStarting.connect(lambda: self.snapshot("Move"))
        c.nudgeRequested.connect(self.nudge)
        c.selectionChanged.connect(self._selection_changed)
        c.selectionChanged.connect(self._update_edit_actions)
        self.layers.before_change = self.snapshot
        c.positionClicked.connect(self._position_clicked)
        self.palette.layerPicked.connect(self.assign_layer)
        self.layers.changed.connect(c.refresh_colors)
        self.layers.deleteRequested.connect(self.delete_layer)
        self.layers.selectShapesRequested.connect(lambda i: self._select([s for s in self.doc.shapes if s.layer == i]))
        self.layers.flashRequested.connect(lambda i: c.flash([s for s in self.doc.shapes if s.layer == i]))
        l = self.laser
        l.connectRequested.connect(self.connect_device)
        l.disconnectRequested.connect(self.disconnect_device)
        l.startRequested.connect(self.start_job)
        l.frameRequested.connect(self.frame)
        l.saveGcodeRequested.connect(self.save_gcode)
        l.homeRequested.connect(lambda: self.home_head())
        l.pauseRequested.connect(self.toggle_pause)
        l.stopRequested.connect(self.stop_job)
        l.previewRequested.connect(self.preview)
        l.runGcodeRequested.connect(self.run_gcode_file)
        l.originRequested.connect(self.go_to_origin)
        self.macros.runRequested.connect(self.run_macro)
        m = self.laser.material
        m.thickness.setValue(self.doc.thickness)
        m.changed.connect(self._material_changed)
        m.rulesRequested.connect(self.edit_rules)
        m.measureRequested.connect(self.measure_reference)
        m.set_reference(None)
        self.bridge.referenced.connect(self._reference_measured)
        self.bridge.ended.connect(lambda f: f())
        self.layers.changed.connect(self._refresh_plan)
        self._refresh_plan()
        self.move.jogRequested.connect(self.jog_step)
        self.move.goRequested.connect(lambda x, y: self._alarm_blocks("Jog") or
                                      self._bg(lambda d: d.jog_to(x, y, self.move.speed.value()), None))
        self.move.jogCancel.connect(lambda: self.bridge.drv and self.bridge.drv.jog_release())     # an arrow let go
        self.move.stopPressed.connect(self._move_stop)
        self.console.commandEntered.connect(self.console_command)
        self.bridge.line.connect(self.console.write)
        self.bridge.refused.connect(lambda why: self.status_state.setText(why))      # seen without the console too
        self.bridge.status.connect(self._on_status)
        self.bridge.progress.connect(self._on_progress)
        self.bridge.lost.connect(self._on_link_lost)
        self.bridge.doubt.connect(self._on_beam_doubt)
        self._wire_laser_ops()
        uo = self.settings.value("user_origin")
        if uo:
            try:
                self.user_origin = (float(uo[0]), float(uo[1]))
            except (TypeError, ValueError, IndexError):
                self.user_origin = None
        self._apply_device()

    # ------------------------------------------------------------ document
    def snapshot(self, label: str = "Änderung", merge: str | None = None):
        """Undo step before a change. Edits with the same merge key within 2 s form one
        step. Callers pass a merge key only for continued typing in one field (key names
        the field); close_merge() (Enter, leaving the field) ends it."""
        import time as _t
        now = _t.time()
        if merge and self._merge[0] == merge and now - self._merge[1] < 2.0 and self.undo_stack:
            self._merge = (merge, now)
            return
        self._merge = (merge, now)
        self.undo_stack.append((label, self.doc.to_json(), [s.id for s in self.canvas.selected_shapes()], self._state))
        self.undo_stack = self.undo_stack[-self.undo_depth:]
        self.redo_stack.clear()
        self._state_seq += 1
        self._state = self._state_seq
        self._history_changed()

    def close_merge(self):
        """The next change starts a new undo step (a field was confirmed or left)."""
        self._merge = (None, 0.0)

    def drop_noop_step(self) -> bool:
        """After an edit: if the document is back where the last undo step started
        (typed and deleted again), that step is dropped instead of left empty."""
        if not self.undo_stack:
            return False
        label, js, sel, state = self.undo_stack[-1]
        if js != self.doc.to_json():
            return False
        self.undo_stack.pop()
        self._state = state
        self._merge = (None, 0.0)
        self._history_changed()
        return True

    def _clear_history(self):
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._merge = (None, 0.0)
        self._state_seq += 1
        self._state = self._saved_state = self._state_seq
        self._history_changed()

    @property
    def dirty(self) -> bool:
        return self._state != self._saved_state

    def _history_changed(self):
        from .texts import t as _tx
        name = os.path.basename(self.path) if self.path else (self._title_name or _tx("doc.untitled"))
        self.setWindowTitle(f"{name}{' *' if self.dirty else ''}")
        if hasattr(self, "a_undo"):
            self.a_undo.setEnabled(bool(self.undo_stack))
            self.a_redo.setEnabled(bool(self.redo_stack))
            de_ = getattr(self, "language", "en") == "de"
            u, r = ("Rückgängig", "Wiederholen") if de_ else ("Undo", "Redo")
            from .history import step_label
            lang = "de" if de_ else "en"
            self.a_undo.setText(f"{u}: {step_label(self.undo_stack[-1][0], lang)}" if self.undo_stack else u)
            self.a_redo.setText(f"{r}: {step_label(self.redo_stack[-1][0], lang)}" if self.redo_stack else r)
        if getattr(self, "history_dlg", None) is not None:
            self.history_dlg.refresh()
        if getattr(self, "_import_btn", None) is not None and getattr(self, "_import_state", None) != self._state:
            self._drop_import_offer()                # undo, move, recolour: the offer no longer fits

    def _update_edit_actions(self):
        sel = self.canvas.selected_shapes()
        self.a_group.setEnabled(len(sel) >= 2)
        self.a_ungroup.setEnabled(any(s.groups for s in sel))
        for a in (self.a_cut, self.a_copy, self.a_delete, self.a_dup):
            a.setEnabled(bool(sel))
        can = bool(self.clipboard)
        if not can and hasattr(self, "sys_clip_kind"):
            can = self.sys_clip_kind() not in (None, "own")
        self.a_paste.setEnabled(can)
        self.a_paste_ip.setEnabled(can)

    def maybe_save(self) -> bool:
        """Unsaved changes: Save / Discard / Cancel. True = go on."""
        if not commit_typing():                         # a typed number is a change too, and it must be a number
            return False
        content = self.doc_has_content() if hasattr(self, "doc_has_content") else bool(self.doc.shapes)
        if not self.dirty or not content and not self.undo_stack:
            return True
        if os.environ.get("AXOLBEAM_NO_PROMPTS"):      # automatic tests
            return True
        ans = QMessageBox.question(self, "AxolBeam", "Das Dokument wurde geändert. Änderungen speichern?",
                                   QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if ans == QMessageBox.Cancel:
            return False
        if ans == QMessageBox.Save:
            return bool(self.save())
        return True

    def _replace_doc(self, new: Document, keep_thickness: bool = False):
        self.doc._thickness_asked = False
        self.doc.__dict__.pop("_start_lib_asked", None)
        self.doc.width, self.doc.height = new.width, new.height
        if not keep_thickness:
            self.doc.thickness = new.thickness
            self.laser.material.thickness.blockSignals(True)
            self.laser.material.thickness.setValue(new.thickness)
            self.laser.material.thickness.blockSignals(False)
        self.doc.material = getattr(new, "material", "")
        self.doc.thickness_set = bool(getattr(new, "thickness_set", False))
        self.doc.layers.clear()
        self.doc.layers.update(new.layers)
        self.doc.shapes[:] = new.shapes
        self.doc.notes, self.doc.notes_show = new.notes, new.notes_show
        self.doc.guides[:] = list(getattr(new, "guides", []))
        self.doc.pages = list(getattr(new, "pages", []))
        self.doc.page = getattr(new, "page", 0)
        self.doc.regmarks = list(new.regmarks)
        self.doc.workpiece = new.workpiece
        self._clear_mark_alignment()
        self.canvas.rebuild()
        if hasattr(self, "pages_panel"):
            self.pages_panel.refresh()
        self.layers.refresh()
        if hasattr(self, "laser"):
            self._refresh_plan()

    def _restore(self, entry, sel_now):
        label, js, sel, state = entry
        before = {s.id for s in self.doc.shapes}
        page = self.doc.page, len(self.doc.pages)
        self._replace_doc(Document.from_json(js))
        if (self.doc.page, len(self.doc.pages)) != page:
            self._reset_alignment()             # undo led to another page
        after = {s.id for s in self.doc.shapes}
        # sensible selection: shapes that came back are selected, else keep what still exists
        back = after - before
        self.canvas.select_ids(list(back) if back else [i for i in (sel_now or sel) if i in after])
        self._state = state
        self._merge = (None, 0.0)

    def undo(self):
        if self.undo_stack:
            sel_now = [s.id for s in self.canvas.selected_shapes()]
            entry = self.undo_stack.pop()
            self.redo_stack.append((entry[0], self.doc.to_json(), sel_now, self._state))
            self._restore(entry, sel_now)
            self._history_changed()

    def redo(self):
        if self.redo_stack:
            sel_now = [s.id for s in self.canvas.selected_shapes()]
            entry = self.redo_stack.pop()
            self.undo_stack.append((entry[0], self.doc.to_json(), sel_now, self._state))
            self._restore(entry, sel_now)
            self._history_changed()

    def undo_to(self, n: int):
        """Undo History: go to the state after the first n steps."""
        while len(self.undo_stack) > n and self.undo_stack:
            self.undo()
        while len(self.undo_stack) < n and self.redo_stack:
            self.redo()

    def show_history(self):
        from .history import UndoHistory
        if getattr(self, "history_dlg", None) is None:
            self.history_dlg = UndoHistory(self)
        self.history_dlg.refresh()
        self.history_dlg.show()
        self.history_dlg.raise_()

    # ----------------------------------------------------------- clipboard
    def copy_sel(self):
        from dataclasses import asdict
        self.clipboard = [asdict(s) for s in self.canvas.selected_shapes()]
        if hasattr(self, "sys_clip_copy"):
            self.sys_clip_copy(self.canvas.selected_shapes())
        self._update_edit_actions()          # Ctrl+C, then Ctrl+V at once

    def cut_sel(self):
        self.copy_sel()
        self.delete_selected()

    def paste(self, in_place: bool):
        # something newer from another program (SVG, picture, files) wins over the internal shapes;
        # our own last Copy on the system clipboard pastes the internal shapes
        if hasattr(self, "sys_clip_paste") and self.sys_clip_paste():
            return
        if not self.clipboard:
            return
        self.snapshot("Paste")
        new = []
        id_map = {}
        for d in self.clipboard:
            sh = Shape(**{k: copy.deepcopy(v) for k, v in d.items() if k != "id"})
            if not in_place:
                sh.translate(10, -10)
            if d.get("id"):
                id_map[d["id"]] = sh.id
            new.append(sh)
        from ..core.textpath import remap_path_refs
        remap_path_refs(new, id_map)             # a pasted text follows the pasted path
        self._fresh_groups(new)
        for sh in new:
            self.doc.add(sh)
            self.canvas._add_item(sh)
        for sh in new:
            if sh.kind == "text" and sh.params.get("path_ref"):
                self.canvas.refresh_shape(sh)    # lands on its path
        new = [sh.id for sh in new]
        if not in_place:  # next paste lands a step further on
            self.clipboard = [{**d, "xform": tuple(d["xform"][:4]) + (d["xform"][4] + 10, d["xform"][5] - 10)}
                              for d in self.clipboard]
        self.canvas.select_ids(new)
        self.layers.refresh()

    def invert_selection(self):
        # one selection change for all shapes (A-01)
        self.canvas.select_ids([i for i, it in self.canvas.items_by_id.items() if not it.isSelected()])

    def _offer_show_import(self, shapes):
        ""
        from PySide6.QtCore import QRectF
        b = self.doc.bounds(shapes) if shapes else None
        self._drop_import_offer()
        if not b:
            return
        r = QRectF(b[0], b[1], max(b[2] - b[0], 1e-6), max(b[3] - b[1], 1e-6))
        vp = self.canvas.viewport()
        seen = self.canvas.mapToScene(vp.rect()).boundingRect()
        part = seen.intersected(r)
        outside = part.width() * part.height() < 0.6 * r.width() * r.height()
        try:
            px = max(r.width(), r.height()) / max(self.canvas.px(), 1e-9)        # size on the screen
        except Exception:  # noqa: BLE001
            px = 1e9
        tiny = px < 40
        if not outside and not tiny:
            return
        from .texts import bind
        btn = bind(QPushButton(vp), "import.show")
        btn.setObjectName("import_show")
        btn.setCursor(Qt.PointingHandCursor)
        bind(btn, "import.show_tip_tiny" if tiny and not outside else "import.show_tip_outside", "toolTip")
        btn.adjustSize()
        btn.move(max(8, (vp.width() - btn.width()) // 2), 10)

        def show_it():
            ids = [s.id for s in shapes if s in self.doc.shapes]
            self._drop_import_offer()
            if ids:
                self.canvas.select_ids(ids)
                self.zoom_selection()
        btn.clicked.connect(show_it)
        btn.show()
        self._import_btn = btn
        self._import_state = self._state
        from .texts import t
        self._import_hint = t("import.show_tip_tiny" if tiny and not outside else "import.show_tip_outside")
        self.status_state.setText(self._import_hint)
        QTimer.singleShot(20000, btn, lambda b=btn: self._drop_import_offer(b))

    def _forget_measure(self):
        """Lengths and angles of the document before do not belong to the new one."""
        c = self.canvas
        c._measure = None
        if getattr(c, "_start", None) is not None:       # a half-drawn shape of the old document
            c._start = None
        self._tool_hint = ""
        for name in ("status_measure", "status_delta", "status_draw"):
            lab = getattr(self, name, None)
            if lab is not None:
                lab.setText("")
        c.viewport().update()

    def _drop_import_offer(self, only=None):
        ""
        btn = getattr(self, "_import_btn", None)
        if btn is None or (only is not None and only is not btn):
            return
        self._import_btn = None
        try:
            btn.deleteLater()
        except RuntimeError:
            pass
        if self.status_state.text() == getattr(self, "_import_hint", None):
            self.status_state.setText("")

    def zoom_selection(self):
        sel = self.canvas.selected_shapes()
        b = self.doc.bounds(sel) if sel else None
        if b:
            m = max(2.0, 0.05 * max(b[2] - b[0], b[3] - b[1]))
            from PySide6.QtCore import QRectF
            self.canvas.fitInView(QRectF(b[0] - m, b[1] - m, b[2] - b[0] + 2 * m, b[3] - b[1] + 2 * m),
                                  Qt.KeepAspectRatio)

    def delete_duplicates(self):
        from ..core.pathops import duplicate_ids
        dup = set(duplicate_ids(self.canvas.selected_shapes() or self.doc.shapes))
        if not dup:
            self.status_state.setText("Keine doppelten Formen gefunden")
            return
        self.snapshot("Delete Duplicates")
        self.doc.shapes[:] = [s for s in self.doc.shapes if s.id not in dup]
        self.canvas.rebuild()
        self.layers.refresh()
        self.status_state.setText(f"{len(dup)} doppelte Formen gelöscht")

    def new_doc(self):
        if not self.maybe_save():
            return
        self._replace_doc(Document(), keep_thickness=True)
        self.doc.regmarks = []
        self._reset_alignment()
        self.path = None
        self._title_name = None
        self._clear_history()
        from .texts import t
        self.status_state.setText(t("status.new_document"))     # not the "saved" of the document before
        self._forget_measure()
        if hasattr(self, "_status_selection"):
            self._status_selection()

    def _reset_alignment(self):
        """Print and Cut belongs to the targets of one drawing: a new or opened document and another page
        start without it, also without the marks chosen so far."""
        self._drawing_n = getattr(self, "_drawing_n", 0) + 1
        self._clear_mark_alignment()
        self.canvas.marks_preview = None        # nor with its registration marks on the work area
        pc = getattr(self, "print_cut", None)
        if pc:
            aligned = bool(pc.get("xform"))
            pc.clear()
            if aligned:
                from .texts import t as _tx
                self.status_state.setText(_tx("printcut.reset.drawing"))
                self.alignment_gone(_tx("printcut.reset.drawing"))

    def drawing_key(self) -> tuple:
        """Which drawing is open, and in which state: another file, another page and every edit give another key.
        What was measured for one drawing (camera search) never goes to another one."""
        return getattr(self, "_drawing_n", 0), self.doc.page, self._state

    def open_dialog(self):
        if not self.maybe_save():
            return
        p, _ = QFileDialog.getOpenFileName(self, _txt("filedlg.open"), self.settings.value("lastdir", ""), _file_filter())
        if p:
            self.open_path(p)

    def open_path(self, p: str):
        try:
            d = Document.load(p)
        except Exception as e:
            QMessageBox.warning(self, "Open", f"Datei konnte nicht gelesen werden:\n{e}")
            return
        keep = not p.lower().endswith((".axb", ".lwk", ".lwpkg", ".lbrn2", ".lbrn"))
        self._replace_doc(d, keep_thickness=keep)
        self._reset_alignment()
        self.doc.notes, self.doc.notes_show = d.notes, d.notes_show
        if hasattr(self, "_vartext_from_doc"):
            self._vartext_from_doc(d)
        self.path = p if p.lower().endswith((".axb", ".lwk")) else None
        backup = os.path.basename(p).startswith("autosave")      # a recovered backup: its folder is not the person's
        if hasattr(self, "add_recent") and not backup:
            self.add_recent(p)
        self._title_name = os.path.basename(p)
        if not backup:
            self.settings.setValue("lastdir", os.path.dirname(p))
        self._clear_history()
        self.canvas.fit()
        from .texts import t
        self.status_state.setText(t("status.opened", name=os.path.basename(p)))
        self._forget_measure()
        if hasattr(self, "_status_selection"):
            self._status_selection()
        self._show_import_notes(d, "Open")
        self._say_id_unclear(d)
        if d.notes and d.notes_show and not os.environ.get("AXOLBEAM_NO_PROMPTS"):
            QMessageBox.information(self, "Notes", d.notes)

    def _say_id_unclear(self, d):
        """An old project whose double ids could not be put right (document._one_id_each), on any of its pages."""
        pages = [Document._shapes_from(pg.get("shapes") or []) for i, pg in enumerate(d.pages) if i != d.page]
        if any(id_unclear(shapes) for shapes in [d.shapes, *pages]):
            self._warn("Open", _txt("open.id_unclear"))

    def _show_import_notes(self, d, title):
        notes = getattr(d, "import_notes", None) or []
        if notes:
            self.console.write(f"{title}: " + "; ".join(notes), "error")
            QMessageBox.information(self, title, "Nicht alles aus der Datei wurde übernommen:\n\n" +
                                    "\n".join("• " + n for n in notes))

    def import_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, _txt("filedlg.import"), self.settings.value("lastdir", ""), _file_filter())
        if p:
            self.import_path(p)

    def import_path(self, p: str, ask_project: bool = True):
        if ask_project and p.lower().endswith((".lbrn2", ".lbrn", ".axb", ".lwk")):
            box = QMessageBox(QMessageBox.Question, "Import", "Das ist eine Projektdatei. Öffnen (ersetzt das "
                              "Dokument) oder nur die Formen importieren?", parent=self)
            b_open = box.addButton("Open", QMessageBox.AcceptRole)
            b_imp = box.addButton("Import", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is b_open:
                if self.maybe_save():
                    self.open_path(p)
                return
            if box.clickedButton() is not b_imp:
                return
        try:
            d = Document.load(p)
        except Exception as e:
            QMessageBox.warning(self, "Import", f"Datei konnte nicht gelesen werden:\n{e}")
            return
        from ..core.imageio import is_image
        if is_image(p):        # the picture goes onto a free colour set to Image
            used = {s.layer for s in self.doc.shapes}
            free = next((i for i in range(30) if i not in used and self.doc.layers.get(i) is None), None)
            free = free if free is not None else next((i for i in range(30) if i not in used), 0)
            for s in d.shapes:
                s.layer = free
            l0 = d.layers.pop(0)
            l0.index = free
            self.doc.layers[free] = l0
        self.snapshot("Import")
        make_own(d.shapes)                     # the same file may be imported again
        for idx, l in d.layers.items():
            if idx not in self.doc.layers:     # layers of the open document keep their values
                self.doc.layers[idx] = l
        P = getattr(self, "prefs", {})
        if P.get("center_imported") and d.shapes:
            b = d.bounds()
            if b:
                dx = self.doc.width / 2 - (b[0] + b[2]) / 2
                dy = self.doc.height / 2 - (b[1] + b[3]) / 2
                for s in d.shapes:
                    s.translate(dx, dy)
        if len(d.shapes) > 1 and P.get("group_imported", True):
            import uuid
            g = uuid.uuid4().hex[:8]
            for s in d.shapes:
                s.groups = [g] + list(s.groups)
        for s in d.shapes:
            self.doc.add(s)
        self.canvas.rebuild()
        if P.get("select_imported", True):
            self.canvas.select_ids([s.id for s in d.shapes])
        self.layers.refresh()
        self._offer_show_import(d.shapes)
        odd = sorted({s.layer for s in d.shapes if s.kind != "bitmap" and self.doc.layer(s.layer).mode == "image"})
        if odd:                                 # vectors on a picture layer: they would be burnt as solid areas
            names = ", ".join(self.doc.layer(i).name or f"C{i:02d}" for i in odd)
            msg = (f"Achtung: Die importierten Formen liegen auf der Bild-Ebene {names}. Dort werden sie als "
                   "gefüllte Fläche gebrannt. Für Umrisse eine andere Farbe wählen oder den Modus auf Linie stellen.")
            self.status_state.setText(msg)
            self.console.write("Import: " + msg, "error")
            if not os.environ.get("AXOLBEAM_NO_PROMPTS"):
                QMessageBox.information(self, "Import", msg)
        self._show_import_notes(d, "Import")

    def save(self) -> bool:
        if not commit_typing():
            return False
        if not self.path or self.path.lower().endswith(IMPORT_ONLY):
            return self.save_as()
        if hasattr(self, "_sync_vartext_to_doc"):
            self._sync_vartext_to_doc()
        try:
            self.doc.save(self.path)
        except Exception as e:
            QMessageBox.warning(self, "Save", f"Speichern fehlgeschlagen, die alte Datei ist unverändert:\n{e}")
            return False
        self._saved_state = self._state
        self.close_merge()                  # the next change is one, also in the same field within the 2 s of a step
        if hasattr(self, "clear_autosave"):
            self.clear_autosave()           # saved for real: the crash backup is no longer needed
        self._history_changed()
        from .texts import t
        self.status_state.setText(t("status.saved", path=self.path))
        if hasattr(self, "add_recent"):
            self.add_recent(self.path)
        return True

    def save_as(self):
        if not commit_typing():
            return False
        p, fmt = QFileDialog.getSaveFileName(self, _txt("filedlg.save_as"), self.settings.value("lastdir", ""),
                                            "AxolBeam (*.axb);;AxolBeam (*.lwk)")
        if not p:
            return False
        if p.lower().endswith(IMPORT_ONLY):
            QMessageBox.warning(self, _txt("filedlg.save_as"), _txt("filedlg.read_only"))
            return False
        if not p.lower().endswith((".axb", ".lwk")):
            p += ".lwk" if fmt == "AxolBeam (*.lwk)" else ".axb"
            if os.path.exists(p) and QMessageBox.question(
                    self, _txt("filedlg.save_as"), _txt("project.replace", name=os.path.basename(p)),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
        old, self.path = self.path, p
        if not self.save():
            self.path = old
            return False
        self._history_changed()
        return True

    def export_dialog(self):
        p, flt = QFileDialog.getSaveFileName(self, _txt("filedlg.export"), self.settings.value("lastdir", ""), EXPORT_FILTER)
        if not p:
            return
        if p.lower().endswith(IMPORT_ONLY):
            QMessageBox.warning(self, _txt("filedlg.export"), _txt("filedlg.read_only"))
            return
        if flt not in EXPORT_FILTER.split(";;"):
            flt = EXPORT_FILTER.split(";;")[0]
        ext = "." + flt.split("*.")[1].rstrip(")")
        if not p.lower().endswith(EXPORT_EXT):
            p += ext
        sel = self.canvas.selected_shapes()
        out = self.doc
        if sel:
            out = copy.deepcopy(self.doc)
            ids = {s.id for s in sel}
            out.shapes = [s for s in out.shapes if s.id in ids]
        try:
            out.save(p)
        except Exception as e:
            QMessageBox.warning(self, "Export", f"Export fehlgeschlagen:\n{e}")
            return
        self.status_state.setText(f"Exportiert: {p}")

    # ------------------------------------------------------------ groups
    @staticmethod
    def _fresh_groups(shapes):
        """Copies get their own group ids, so they do not join the original's group."""
        import uuid
        m = {}
        for sh in shapes:
            sh.groups = [m.setdefault(g, uuid.uuid4().hex[:8]) for g in sh.groups]

    def group_selected(self):
        sel = self.canvas.selected_shapes()
        if len(sel) < 2:
            return
        import uuid
        self.snapshot("Group")
        g = uuid.uuid4().hex[:8]
        for sh in sel:
            sh.groups = [g] + list(sh.groups)
        self.status_state.setText(f"{len(sel)} Formen gruppiert")
        self._update_edit_actions()

    def ungroup_selected(self):
        sel = [sh for sh in self.canvas.selected_shapes() if sh.groups]
        if not sel:
            return
        self.snapshot("Ungroup")
        for sh in sel:
            sh.groups = list(sh.groups[1:])
        self.status_state.setText("Gruppe aufgelöst")
        self._update_edit_actions()

    def add_shape(self, s: Shape):
        from .history import DRAW_STEP
        self.snapshot(DRAW_STEP.get(s.kind, "Draw"))
        s.layer = self.current_layer
        self.doc.add(s)
        it = self.canvas._add_item(s)
        self.canvas.scene().clearSelection()
        it.setSelected(True)
        self.layers.refresh()

    def assign_layer(self, idx: int):
        self.current_layer = idx
        sel = self.canvas.selected_shapes()
        if not sel:
            from ..core.document import TOOL_LAYERS
            name = TOOL_LAYERS[idx][0] if idx in TOOL_LAYERS else f"C{idx:02d}"      # the name the chip shows
            self.status_state.setText(f"Neue Formen kommen auf Ebene {name}")
            return
        locked = [s for s in sel if s.params.get("locked")]
        sel = [s for s in sel if not s.params.get("locked")]
        if locked:
            self.status_state.setText(f"{len(locked)} gesperrte Formen bleiben auf ihrer Ebene (Unlock)")
        if not sel:
            return
        self.snapshot("history.assign_layer")
        for s in sel:
            s.layer = idx
        self.doc.layer(idx)
        self.canvas.refresh_colors()
        self.layers.refresh()
        self._selection_changed()                    # frame and marks of the layer list follow the new layer

    def recolor_layer(self, old: int, new: int):
        """Colour quick field: the layer with its settings and shapes moves to another colour."""
        if any(s.layer == new for s in self.doc.shapes):
            self.status_state.setText(f"Farbe {new:02d} ist schon belegt; erst deren Formen umlegen")
            self.layers.refresh()
            return
        import dataclasses
        self.snapshot("history.layer_colour")
        src = self.doc.layer(old)
        dst = self.doc.layer(new)
        for f in dataclasses.fields(src):
            if f.name != "index":
                setattr(dst, f.name, copy.deepcopy(getattr(src, f.name)))
        for s in self.doc.shapes:
            if s.layer == old:
                s.layer = new
        if self.current_layer == old:
            self.current_layer = new
        self.canvas.rebuild()
        self.layers.refresh()
        self.layers.select_index(new)

    def delete_selected(self):
        sel = self.canvas.selected_shapes()
        locked = [s for s in sel if s.params.get("locked")]
        sel = [s for s in sel if not s.params.get("locked")]
        if locked:
            self.status_state.setText(f"{len(locked)} gesperrte Formen werden nicht gelöscht (Unlock)")
        if not sel:
            return
        self.snapshot(f"Delete {len(sel)}")
        ids = {s.id for s in sel}
        self.doc.shapes[:] = [s for s in self.doc.shapes if s.id not in ids]
        self.canvas.rebuild()
        self.layers.refresh()

    def duplicate(self):
        sel = self.canvas.selected_shapes()
        if not sel:
            return
        self.snapshot("Duplicate")
        new = []
        copies = []
        id_map = {}
        for s in sel:
            c = copy.deepcopy(s)
            c.id = Shape("rect").id
            id_map[s.id] = c.id
            copies.append(c)
        from ..core.textpath import remap_path_refs
        remap_path_refs(copies, id_map)          # a copied text follows the copied path
        self._fresh_groups(copies)
        for c in copies:
            self.doc.add(c)
            self.canvas._add_item(c)
            new.append(c.id)
        self.canvas.select_ids(new)

    def _sel_bounds(self):
        sel = self.canvas.selected_shapes()
        return sel, (self.doc.bounds(sel) if sel else None)

    def _after_move(self):
        self._selection_changed()

    _connecting = False

    def _open_link(self, drv) -> None:
        """drv.connect() beside the window: a silent controller takes some seconds to be given up, and the window
        keeps drawing meanwhile. Clicks wait; until the end no other part of the window gets this driver (_drv)."""
        import contextvars
        import threading
        from PySide6.QtCore import QEventLoop
        failed = []
        ctx = contextvars.copy_context()      # who asked for it (person or AI) stays known in the thread

        def work():
            try:
                ctx.run(drv.connect)
            except BaseException as e:  # noqa: BLE001 - raised again in the window
                failed.append(e)
        t = threading.Thread(target=work, daemon=True, name="connect")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self._connecting = True
        try:
            t.start()
            while t.is_alive():
                QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 20)
                t.join(0.01)
        finally:
            self._connecting = False
            QApplication.restoreOverrideCursor()
        if failed:
            raise failed[0]

    def _drv(self) -> GrblDriver | None:
        if self._connecting:
            return None
        d = self.bridge.drv if self.bridge.drv and self.bridge.drv.connected else None
        if d is not None:
            dev = self.device
            d.travel = (dev.height, dev.width) if dev.swap_xy else (dev.width, dev.height)
            d.z_reversed = bool(getattr(dev, "reverse_z", False))
        return d

    def drv_now(self) -> GrblDriver | None:
        """The connected driver, only to look at it: _drv() also sets its travel limits anew, and what is asked with
        every report must not undo the narrower ones of a running set-up test."""
        d = self.bridge.drv
        return d if d and d.connected and not self._connecting else None

    def _bg(self, fn, label, done=None, off=False):
        """fn(driver) beside the window. True: it has begun, and done(error) follows exactly once in the window thread
        when fn has really returned (error None = normally, else what ended it: a refusal, a STOP, a lost link).
        False: it does not run at all (no driver, camera search, no thread) and done is NOT called: whoever noted it
        as running takes that back at the call. off: fn sends only lines of is_off_line(), nothing holds them back."""
        d = self._drv()
        if not d:
            self.status_state.setText("Nicht verbunden")
            return False
        why = "" if off else self.search_blocks(d)
        if why:                                 # whoever asks: button, console, macro, another program
            self.status_state.setText(why)
            self.bridge.line.emit(f"! {why}", "error")
            return False
        if label:
            self.status_state.setText(_txt("move.homing") if label == "Homing" else label + " ...")
        stops = getattr(d, "stop_count", 0)     # the order is given NOW: a STOP from here on revokes all of it
        order = (d, object())
        self._bg_orders.add(order)              # the camera search waits until nothing of this is on its way

        def run():
            err = None
            try:
                if hasattr(d, "order"):
                    with d.order(stops):        # the driver's one gate refuses every line after a STOP
                        fn(d)
                else:
                    fn(d)
            except GrblError as e:
                err = e
                self.bridge.line.emit(f"! {e}", "error")
                self.bridge.refused.emit(str(e))
            except BaseException as e:  # noqa: BLE001 - only reported to done; the thread ends either way
                err = e
                raise
            finally:
                # the head may only begin to move now: whoever waits for it to stand needs a report after this
                self._bg_answered = (d, getattr(d, "_status_seq", None))
                self._bg_orders.discard(order)  # before done: it may begin the next work
                if done is not None:
                    self.bridge.ended.emit(lambda: done(err))

        try:
            threading.Thread(target=run, daemon=True).start()
        except RuntimeError as e:               # no thread could be started: nothing runs, done never comes
            self._bg_orders.discard(order)
            self.bridge.refused.emit(str(e))
            return False
        return True

    def connect_device(self, spec: str, quiet: bool = False):
        if self._connecting:
            return
        if self.beam_blocks_link(quiet):
            self.laser.set_connected(False)
            return
        from ..core.dialect import FIRMWARES, LIVE
        if spec != "sim" and self.device.firmware not in LIVE:
            msg = (f"{FIRMWARES.get(self.device.firmware, self.device.firmware)} steuert AxolBeam nicht direkt. "
                   "G-Code dafür speichern (File > Save G-code) und an der Steuerung starten.")
            self.console.write(msg, "error")
            if not os.environ.get("AXOLBEAM_NO_PROMPTS"):
                QMessageBox.information(self, "Connect", msg)
            self.laser.set_connected(False)
            return
        from ..remote import local as pi_local
        drv = None
        self._wco_seen = None
        self._connected_at = __import__("time").time()
        try:
            sim = _sim_from_env() if spec == "sim" else None
            if spec.startswith("lwpi://") or (spec == "sim" and pi_local.wanted()):
                drv = self._pi_driver(spec, sim)       # AxolBeam-Pi (test mode: simulator behind a local Pi)
            else:
                drv = GrblDriver(open_transport(spec, sim=sim, baud=self.device.baud, dtr=self.device.dtr),
                                 rx_size=self.device.rx_size())
                drv.link_watch = 3.0                 # USB pulled / controller off: job counts as broken off
                off = (float(getattr(self.device, "work_offset_x", 0.0)), float(getattr(self.device, "work_offset_y", 0.0)))
                drv.work_offset = off if any(off) else None      # controller counts negative: work coordinates
                drv.on_lost.append(self.bridge.lost.emit)
            self.no_success()
            self.bridge.attach(drv, spec)
            self._fire_fault = False; self._beam_open = False; self._fire_confirmed = False         # the yes to "Fire" belongs to one connection, not to the session
            self._point_confirmed = None
            self._firing = False
            self._spindle_mode = None
            self.canvas.set_beam(False)
            self._pulse_running = False
            try:
                from . import trace as _trace
                _trace.attach_driver(drv)
            except Exception:  # noqa: BLE001
                pass
            self.console.write(f"Verbinde mit {spec} ...", "sent")
            self._open_link(drv)
        except Exception as e:
            from ..core.devices import why_refused
            from .texts import t
            why = why_refused(e)                 # a sentence that says what to do, the raw one only in the console
            said = t(f"connect.fail.{why}", port=spec) if why else f"Verbindung fehlgeschlagen:\n{e}"
            self.console.write(f"Verbindung fehlgeschlagen: {e}", "error")
            if not quiet:
                QMessageBox.warning(self, "Connect", said)
            self.laser.set_connected(False)
            if getattr(drv, "remote", False):
                drv.disconnect()
            self.bridge.drv = None
            return
        self.sim = sim
        self._link_gone = False
        by_itself = not self._beam_was_unknown  # after a danger nothing drives by itself: no zero run, no camera park
        self._beam_was_unknown = False
        try:
            drv.on_job = lambda job, d=drv: self._job_begins(d, job)
            drv.start_guard = self._start_guard     # the last word before any job starts, whoever asks for it
            drv.lines_guard = self._lines_guard     # the same for its lines: no job enters a no-go zone
            drv.lines_steps = self._lines_steps
            drv.no_go = self._zone_list             # arrows and targets end before a no-go zone
            drv.move_guard = self._move_guard       # and before any move: nothing drives while a beam is open
            drv.line_guard = self._line_guard       # and no foreign line at all while a dot or Fire is on
            drv.s_max_of = self._profile_s_max      # one check of power scale and laser mode for every beam
        except Exception:  # noqa: BLE001
            pass
        self.laser.set_connected(True)
        if getattr(self, "_pi_locked", False) and not getattr(drv, "remote", False):
            self._pi_lock(False)                # the lock of a broken Pi link does not outlive the change to USB
        if getattr(drv, "remote", False) and (getattr(drv, "welcome", None) or {}).get("state") == "getrennt":
            from .texts import t as _tx
            self.laser.state.setText(_tx("connect.pi_no_laser"))      # the Pi answers, the laser behind it does not
        else:
            self.laser.state.setText(f"Verbunden: {spec}  (Grbl {drv.version})")
        self._pi_connected(drv)
        if not sim and hasattr(self, "camera_panel"):
            self.camera_panel.select_connection(spec)
        # asked before anything is on its way: an order under way counts as driving
        home = (by_itself and self.device.auto_home and not getattr(self.device, "no_limit_switches", False)
                and not getattr(self, "_no_auto_home", False))
        home_free = home and self.home_free()
        if self.device.fetch_settings_on_connect:
            self._bg(self._fetch_settings, "Lese Maschineneinstellungen")
        if self.device.check_offsets_on_connect or getattr(self.bridge.drv, "work_offset", None):
            self._bg(self._check_workpiece_offsets, "Prüfe Werkstück-Versatz")
        homing = photo = None
        if by_itself and self.camera_panel.store.update_on_connect:
            # the photo may move the head: a STOP, another drive or link from now on takes it back (first_drive.py)
            given = Consent(self)

            def photo(err):
                if err is None:
                    given.homed()
                    self._photo_when_still(given)
        if home:
            if home_free:
                self.invalidate_bed("Homing")
                homing = self._bg(lambda d: d.home(), "Homing", photo)
            else:
                photo = None                    # it would drive the head without the zero run
        if photo is not None and homing is None:
            QTimer.singleShot(500, lambda: self._photo_when_still(given))
        QTimer.singleShot(0, lambda: self.resume_check("connect"))   # an interrupted job: offer to continue

    def _photo_when_still(self, given, tries: int = 90) -> None:
        """The photo on connecting, after the homing that began with it: once the rest of the connecting is through."""
        if not given.holds():
            return
        panel = self.camera_panel
        if tries and (panel._asking or panel.moving()):
            QTimer.singleShot(1000, self, lambda: self._photo_when_still(given, tries - 1))
            return
        panel.update_overlay(consent=given)

    def _on_link_lost(self, why: str):
        """Direct link (USB) gone: the job is broken off (checkpoint stays), position and Z
        reference are no longer sure. Connect again, home, measure, then continue."""
        d = self.bridge.drv
        if d is None or getattr(d, "remote", False):
            return
        # the raw reason stands in the console already (the line of the driver)
        doubt, broken = self._lost_in_doubt(d)
        self._left_in_doubt(doubt, broken)
        self.console.write(_txt("link.lost.job" if broken else "hint.lost.beam" if self._beam_unknown else "link.lost"),
                           "error")
        self._link_gone = True
        self.no_success()
        self.invalidate_bed("Verbindung verloren")
        self.invalidate_reference("Verbindung verloren")
        try:
            d.disconnect()
        except Exception:  # noqa: BLE001
            pass
        self.bridge.drv = None
        self.laser.set_connected(False)
        self.sync_start()
        self.no_position()
        self._say_link_gone(d)

    def _lost_in_doubt(self, d) -> tuple[bool, bool]:
        """(the beam may still be on, a job was broken off), for a line that is lost."""
        # also a job that a failed write ended before the loss was seen: nobody saw the machine stand after it
        job = getattr(d, "_job", None)
        broken = job is not None and not job.finished and (bool(job.lost) or job is not self._job_seen_still)
        # "connect again" only when it is sure that nothing burnt: no job, no dot or Fire, and the last report was one
        # without a beam. In doubt the emergency stop stays pressed until the user has looked (first cut, A4)
        doubt = bool(broken or getattr(self, "_beam_open", False) or getattr(self, "_firing", False)
                     or getattr(self, "_pulse_running", False) or self.canvas.beam_on or d._beam_possible()
                     or (d.status.state or "").split(":")[0] not in ("Idle", "Alarm", "Jog", "Home"))
        return doubt, broken

    def _left_in_doubt(self, doubt: bool, job: bool) -> None:
        """The line is cut, by itself or by hand. doubt: the beam may still be on."""
        self._beam_unknown = self._beam_was_unknown = doubt
        self._job_was_lost = job
        self._job_mark = None                   # from here on only his word takes the mark away
        if doubt:
            self._put_beam_mark(job)

    def _say_link_gone(self, d) -> None:
        self.laser.state.setText("Verbindung verloren")
        side = (getattr(self, "_glas_state", None) or {}).get("side")
        if side is not None:
            side.watch(lost=True)
        self.status_state.setText(_txt("hint.lost.beam" if self._beam_unknown else "hint.lost"))
        if self._beam_unknown and self._doubt_told is not d:
            self._doubt_told = d
            self._warn("Laser", _txt("hint.lost.beam"))     # last: the window waits for him

    _doubt_told = None                          # the connection this was said for

    def _on_beam_doubt(self, drv) -> None:
        """The watch could not switch off for sure. A lost link says it by itself (_on_link_lost)."""
        if drv is self.bridge.drv:
            self._doubt_told = drv
            self._warn("Laser", _txt("beam.doubt"))

    def _put_beam_mark(self, job: bool) -> None:
        from ..core import beam_mark
        try:
            beam_mark.put(job)
        except OSError as e:                    # by the signal: a job may start in another thread
            self.bridge.line.emit(_txt("beam.mark.failed", why=e), "error")

    def _job_begins(self, d, job) -> None:
        """The mark is there before the first line of the job: should AxolBeam itself break down, the next start asks.
        Not over the Pi (it goes on by itself) and not for the simulator."""
        if self.bridge.is_real:
            from ..core import beam_mark
            try:
                if getattr(self, "_handing", None) is None:
                    beam_mark.put(True, job)
                elif not beam_mark.hand_on(self._handing, job):     # written during the check (start_check.py)
                    raise GrblError(_txt("start.changed"))
            except OSError as e:                # by the driver: the job is not started
                raise GrblError(_txt("beam.mark.no_start", why=e)) from e
            self._job_mark = job, d._stop_no

    _off_noted = None

    def _job_is_over(self, d) -> None:
        """The mark goes only when the beam is off for sure: every line of the job is answered with ok and its last
        word about the beam is an off, or the controller has restarted since. A standing head proves nothing."""
        job, stops = self._job_mark or (None, 0)        # read once: the next job may begin in another thread
        if job is None or self._beam_unknown or d is None or d.busy or d._job is not job or not d._reset_done.is_set():
            return
        if not ((job.finished and job.ends_off and not self._beam_seen) or job.restarted
                or d._stops_answered > stops):
            return
        from ..core import beam_mark
        from . import trace
        if self._off_noted is not job:          # the proof for the record, once per job
            self._off_noted = job
            trace.event("Auftrag", "Laser aus, bestätigt durch " + (
                "Reset" if job.restarted or d._stops_answered > stops else "M5") + f" ({job.lines_acked}/{job.lines_total} Zeilen)")
        try:
            beam_mark.clear(job)
        except OSError:                         # asked once after the next start: the safe side
            pass

    def beam_blocks_link(self, quiet: bool = False) -> bool:
        """True: nobody has said yet that the beam is off, so no connection is made and no port opened. By hand the
        question comes here; what connects by itself (quiet) never asks and never gets through."""
        if not self._beam_unknown:
            return False
        if not quiet and not os.environ.get("AXOLBEAM_NO_PROMPTS") and QMessageBox.question(
                self, _txt("beam.ask.title"), _txt("beam.ask"), QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) == QMessageBox.Yes:
            self.beam_is_off()
            return False
        self.status_state.setText(_txt("hint.lost.beam"))
        return True

    def beam_is_off(self) -> None:
        """The user has looked: the beam is off. Only now the way back to the connection is shown."""
        from ..core import beam_mark
        self._beam_unknown = False
        self.canvas.set_beam(False)             # the last report before the line broke is over with his word
        try:
            beam_mark.clear()
        except OSError:                         # asked once more after the next start: the safe side
            pass
        self.status_state.setText(_txt("hint.lost"))
        self.console.write(_txt("link.lost.job.next" if self._job_was_lost else "link.lost"), "")

    def _fetch_settings(self, d):
        """Fetch Settings on connect: read $$ and take the axis values into the device profile."""
        vals = d.settings()
        if vals:
            names = self.device.from_controller(vals)
            self.bridge.line.emit(f"Maschineneinstellungen gelesen: {', '.join(names) or '-'}", "")

    def _check_workpiece_offsets(self, d):
        """Check For Workpiece Offsets on Connect: `$#` only reads, nothing moves."""
        from ..core.device import workpiece_offset_note
        note = workpiece_offset_note([r.raw or r.text for r in d.command("$#")], getattr(d, "work_offset", None))
        if note:
            self.bridge.line.emit(note, "error")

    def disconnect_device(self):
        if not self._pi_may_disconnect():     # "Auftrag läuft am Pi weiter. Trotzdem trennen?"
            return
        if hasattr(self, "aux") and self.bridge.drv is not None and not self.bridge.drv.busy:
            self.aux.flush()        # after-run actions (air, extraction off) go out before the line is cut
        self._link_gone = self._beam_unknown    # on purpose; an open danger stays open
        self.no_success()
        self.invalidate_bed("Verbindung getrennt")
        if hasattr(self, "z_reference"):
            self.invalidate_reference("Verbindung getrennt")
        d = self.bridge.drv
        direct = d is not None and not getattr(d, "remote", False)
        made, job = (d._resets_made, d.busy) if direct else (0, False)
        before = self._lost_in_doubt(d)[0] or job if direct else False      # counts when the line breaks in the middle of this
        if d and (getattr(self, "_firing", False) or getattr(self, "_beam_open", False)
                  or direct and not d.busy and d._beam_possible()):
            # never leave with the beam on: the same confirmed off as everywhere, before the line is cut
            self._firing = False
            self._fire_token = None
            ev = getattr(self, "_fire_stop", None)
            if ev is not None:
                ev.set()
            try:
                with self._fire_gate():
                    self._laser_off_confirmed(d)
            except Exception:  # noqa: BLE001
                pass
        doubt = direct and getattr(self, "_beam_open", False) and d._resets_made == made
        self._beam_open = False
        self._fire_confirmed = False
        self._point_confirmed = None
        if direct:                              # AxolBeam-Pi: disconnect is not stop
            if d.busy:
                try:
                    d.abort()
                except Exception:  # noqa: BLE001 - the line is dead: said below
                    pass
            d._reset_done.wait(2.0)
            if self._job_mark is not None:
                self._job_is_over(d)            # else the mark stays, and the next start asks
            # a STOP without an answer, or a beam without a confirmed off: the same danger as a lost line
            doubt = bool(doubt or not d._reset_done.is_set() or d._beam_possible() or d.lost_reason and before)
            if doubt:
                self._left_in_doubt(True, job)  # first: a dead port raises when it is closed
        if d:
            try:
                d.disconnect()
            except Exception as e:  # noqa: BLE001
                self.console.write(str(e), "error")
        self.bridge.drv = None
        self.canvas.set_beam(False)
        self.laser.set_connected(False)
        self.sync_start()
        self._pi_link(True)
        if doubt:
            self._link_gone = True
            self.no_position()
            self.console.write(_txt("hint.lost.beam"), "error")
            self._say_link_gone(d)

    # -------------------------------------------- per-colour layer defaults
    def _defaults_path(self):
        from ..camera.store import config_dir
        return os.path.join(config_dir(), "layer_defaults.json")

    def _load_layer_defaults(self):
        import json
        p = self._defaults_path()
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                Document.layer_defaults = {int(k): v for k, v in json.load(f).items()}

    def remember_layer(self, layer):
        ""
        import json
        from dataclasses import asdict
        d = asdict(layer)
        for k in ("index", "show", "priority"):
            d.pop(k, None)
        Document.layer_defaults[layer.index] = d
        os.makedirs(os.path.dirname(self._defaults_path()), exist_ok=True)
        with open(self._defaults_path(), "w", encoding="utf-8") as f:
            json.dump({str(k): v for k, v in Document.layer_defaults.items()}, f, indent=1, ensure_ascii=False)

    def remember_layer_all(self, layer):
        """Make Default for All: these settings start every new layer of any colour."""
        from ..core.document import PALETTE
        for i in range(len(PALETTE)):
            src = layer
            import copy as _c
            l = _c.copy(src)
            l.index = i
            self.remember_layer(l)

    def delete_layer(self, idx: int):
        self.snapshot(f"Delete Layer C{idx:02d}")
        self.doc.shapes[:] = [s for s in self.doc.shapes if s.layer != idx]
        self.doc.layers.pop(idx, None)
        self.canvas.rebuild()
        self.layers.refresh()

    # ------------------------------------------------------------ material
    def _material_changed(self):
        if abs(self.doc.thickness - self.laser.material.thickness.value()) > 1e-6:
            self.invalidate_reference("andere Plattenstärke")
        changed = abs(self.doc.thickness - self.laser.material.thickness.value()) > 1e-6
        if changed:
            self.snapshot("Plattenstärke", merge="thickness")
        self.doc.thickness = self.laser.material.thickness.value()
        self._refresh_plan()
        if changed:
            self.camera_panel.thickness_changed()

    def _refresh_plan(self):
        self.laser.material.show_plan(self.doc, self.rules)

    # ------------------------------------------------ Z reference (safety)
    def invalidate_reference(self, why: str = ""):
        if self.z_reference is not None and why:
            self.console.write(f"Referenzmessung ungültig ({why}). Vor dem Lasern neu antasten.", "error")
        self.z_reference = self.z_reference_thick = None
        z_height.of(self).lost(why)             # the value stays to be shown, as unsure
        self.laser.material.set_reference(None)

    def _reference_fits(self, thickness: float) -> bool:
        """Is there a surface measurement, and was it made for a plate of this thickness?"""
        made = getattr(self, "z_reference_thick", None)         # None: not known (nothing says otherwise)
        return self.z_reference is not None and (made is None or abs(made - float(thickness)) <= 1e-6)

    def _drop_foreign_reference(self) -> None:
        """Start: a measurement of another plate gives no focus for this one. A test pattern can have its own
        thickness, which the field of the open project never sees (so _material_changed does not notice)."""
        if self.z_reference is not None and not self._reference_fits(self._burn_doc().thickness):
            self.invalidate_reference("andere Plattenstärke")

    def _reference_measured(self):
        ""
        tag = getattr(self, "_ref_tag", None)
        if tag is None:
            return
        if len(tag) > 2 and tag[2] != getattr(self, "_stop_n", 0):
            self._ref_tag = None
            return          # a STOP button of a window came in between
        self._set_reference()

    def _set_reference(self):
        import time as _t
        tag, self._ref_tag = getattr(self, "_ref_tag", None), None
        if tag is not None and (tag[0] is not self.bridge.drv or getattr(tag[0], "stop_count", 0) != tag[1]):
            return          # measured on another connection, or a STOP came before the window took it over
        self.z_reference = _t.strftime("%H:%M")
        thick = tag[3] if tag is not None and len(tag) > 3 else None
        self.z_reference_thick = float(self.doc.thickness if thick is None else thick)
        self._ref_z = tag[4] if tag is not None and len(tag) > 4 else None      # where the head stood then
        self.z_reference_t = _t.time()          # resume: the reference must be newer than the abort
        self.laser.material.set_reference(f"gemessen {self.z_reference} Uhr")
        xy = tag[5] if tag is not None and len(tag) > 5 else None
        z_height.of(self).measured(self._ref_z, None if xy is None else self._to_ws(xy), self.z_reference_thick)

    def _probe_steps(self, d):
        from ..grbl.protocol import Kind
        from .texts import t as _tx
        self.place_changes += 1                 # it homes X and Y, too: places set before may lie elsewhere now
        stops = getattr(d, "stop_count", 0)
        stop_n = getattr(self, "_stop_n", 0)



        need = getattr(d, "_require_xy_reference", None)
        if callable(need):
            need()
        at = d.status.mpos                      # the place that is measured, the needle may drive aside for it
        # every STOP is the hard one from here on (core stop). It ends with a measuring that came to its end; one
        # that broke off leaves it, a move the controller already took may still run: until the next zero run
        from ..core.material import profile_focus
        focus = profile_focus(self.device, self.rules.focus)
        if focus is None:
            raise GrblError(_tx("guide.block"))
        d.probing = True
        for ln in focus.sequence():
            if getattr(d, "stop_count", 0) != stops:
                raise GrblError(_tx("probe.failed.stop"))
            self.bridge.line.emit(ln, "sent")
            try:
                r = d.send(ln, timeout=300)
            except GrblError:
                if getattr(d, "lost_reason", None):
                    raise GrblError(_tx("probe.failed.lost")) from None
                raise


            if getattr(r, "kind", None) != Kind.OK or getattr(d, "stop_count", 0) != stops:


                if getattr(d, "lost_reason", None):
                    raise GrblError(_tx("probe.failed.lost"))
                if getattr(d, "stop_count", 0) != stops:
                    raise GrblError(_tx("probe.failed.stop"))
                self.bridge.line.emit(f"{ln}: {getattr(r, 'text', '')}", "error")      # the raw answer, for the record
                raise GrblError(_tx("probe.failed"))
        d.wait_idle()
        if getattr(d, "stop_count", 0) != stops or stop_n != getattr(self, "_stop_n", 0):
            raise GrblError(_tx("probe.failed.stop"))
        # which connection, which order and which STOP count of the window this measurement belongs to
        pos = d.status.mpos
        self._ref_tag = (d, stops, stop_n, getattr(self, "_probe_thick", None),
                         float(pos[2]) if pos and len(pos) > 2 else None,
                         None if at is None else tuple(map(float, at[:2])))
        d.probing = False
        self.bridge.referenced.emit()

    def measure_reference(self, confirmed: bool = False, done=None) -> bool:
        """confirmed: the caller asked already, with the head in view (alignment assistant). done(error) is called
        in the window thread when the measuring order has really returned (result, error or stop); True = started,
        False = not started (then done is not called)."""
        d = self._drv()
        if not d:
            self.status_state.setText("Nicht verbunden")
            return False
        if d.busy:
            return False
        if self._probe_locked():
            return False
        if not confirmed and not self._probe_place_ok():
            return False
        self.invalidate_reference()
        return bool(self._bg(self._probe_steps, "Antasten", done=done))

    def _probe_locked(self) -> bool:
        ""
        from ..core.material import profile_focus
        if getattr(self.device, "focus_setup", {}) and profile_focus(self.device, self.rules.focus) is None:
            self._warn(_txt("zref.title"), _txt("guide.block"))
            return True
        if getattr(self.device, "reverse_z", False):
            self._warn(_txt("zref.title"), _txt("z.reversed"))
            return True
        if self.laser.material.zmode.currentData() != "fixed":
            return False
        from .texts import t as _tx
        self._warn(_tx("zref.title"), _tx("zref.fixed"))
        return True

    def _probe_place_ok(self) -> bool:
        ""
        if not self.bridge.is_real:
            return True
        from .laser_ops import _no_prompts
        if _no_prompts():
            return True
        from .head_pad import ProbeAskDialog
        return bool(ProbeAskDialog(self, self.activeModalOrSelf()).exec())

    def activeModalOrSelf(self):
        from PySide6.QtWidgets import QApplication
        return QApplication.activeModalWidget() or QApplication.activeWindow() or self

    def edit_rules(self):
        from .material_panel import RulesDialog
        dlg = RulesDialog(self.rules, self)
        if dlg.exec():
            dlg.apply()
            self.rules.save()
            self.layers.refresh()
            self._refresh_plan()

    def run_gcode_file(self):
        d = self._drv()
        if d and (self._start_refused(d) or self._search_refuses(d) or self._aux_refuses(True)):
            return
        p, _ = QFileDialog.getOpenFileName(self, _txt("filedlg.run_gcode"), self.settings.value("lastdir", ""),
                                           "G-Code (*.gc *.gcode *.nc *.txt)")
        if not p:
            return
        with open(p, encoding="utf-8", errors="replace") as f:
            lines = [l.rstrip("\n") for l in f]
        d = self._drv()
        if not d:
            PreviewDialog(lines, self.doc.width, self.doc.height, title=f"Vorschau: {os.path.basename(p)} "
                          "(nicht verbunden)", parent=self).exec()
            return
        if self._search_refuses(d):
            return
        from ..grbl.protocol import clean_gcode_line
        try:
            lines = with_beam_off(lines)
        except ValueError as exc:
            self._warn("Start", str(exc))
            return
        if absolute_z(map(clean_gcode_line, lines)) or any(clean_gcode_line(l).startswith("$H") for l in lines):
            self._warn("Start", _txt("start.file.fixed"))
            return
        if not z_height.require_now(self, d):
            return
        yes = self._confirm_start(d, _txt("start.ask.file", name=os.path.basename(p)), True,
                                  lines=lines, aux=True, drawing=False)
        if not yes:
            return
        before = self._job_meta
        if yes is not True:                             # the extraction went on for it:
            self._marks_meta(os.path.basename(p))       # its end switches that off again ...
            self._job_meta["foreign"] = True            # ... and counts no serial number of the drawing
        try:
            self._hand_over(d, yes, lines, on_progress=self.bridge.progress.emit)
        except GrblError as e:
            self._job_meta = before
            self._aux_off_again(d, yes)
            QMessageBox.warning(self, "Run GCode", str(e))

    def _macro_off(self, d, label: str, lines: list) -> None:
        """A macro while the camera drives: only its off lines before the first other line."""
        from ..grbl.protocol import clean_gcode_line
        lines = [l for l in lines if clean_gcode_line(str(l))]      # a comment alone holds nothing back
        off = list(takewhile(is_off_line, lines))
        if off:
            self.console.write(f"Makro {label}", "sent")
            self._bg(lambda d: self._send_offs(d, off), None, off=True)
        if len(off) < len(lines):
            self._search_refuses(d)

    def _send_offs(self, d, lines) -> None:
        """Every one of these off lines goes out, also when one before it fails. That is said, not raised."""
        from ..grbl.driver import need_ok
        for off in lines:
            self.bridge.line.emit(off, "sent")
            try:
                need_ok(off, d.send(off))
            except GrblError as e:
                self.bridge.line.emit(f"! {e}", "error")

    def _go_on_locked(self, lines) -> bool:
        """Console and macros: "go on" is locked with the pause. "!" still halts, and a "~" in a comment is no
        command."""
        from ..grbl.protocol import clean_gcode_line
        if not self.laser.PAUSE_LOCKED or not any("~" in clean_gcode_line(str(ln)) for ln in lines):
            return False
        self.console.write(_txt("pause.locked"), "error")
        self.status_state.setText(_txt("pause.locked"))
        return True

    def run_macro(self, label: str, lines: list):  # noqa: C901
        d = self._drv()
        if self._go_on_locked(lines):           # nothing of it runs, but what it switches off first goes out
            if d:
                self._macro_off(d, label, lines)
            return
        if d and self.search_blocks(d):         # refused before any question, but what it switches off first goes out
            self._macro_off(d, label, lines)
            return
        if any(("Z" in l.upper()) or l.upper().startswith("$H") for l in lines):
            self.invalidate_reference(f"Makro {label} bewegt Z")
        if any(l.strip().upper().startswith("$H") for l in lines):
            self.invalidate_bed(f"Makro {label} referenziert")
        if not d:
            self.status_state.setText("Nicht verbunden")
            return
        beam = macro_has_beam(lines)
        if beam or unreferenced_z(d, lines):
            # Reject the entire macro. Dedicated off lines are never suppressed.
            off = [line for line in lines if is_off_line(line)]
            if off:
                self._bg(lambda driver: self._send_offs(driver, off), None, off=True)
            message = _txt("manual.beam_blocked" if beam else "manual.z_text")
            self.status_state.setText(message)
            if beam:
                self.manual_beam_refused.emit(message)
            return
        self.console.write(f"Makro {label}", "sent")
        from ..grbl.driver import need_ok

        def go(d):
            for k, ln in enumerate(lines):
                self.bridge.line.emit(ln, "sent")
                try:
                    need_ok(ln, d.send(ln, timeout=300))        # nothing drives on after an error
                except GrblError:
                    # stopped or refused: what the macro would still have switched off goes out. On this connection
                    # only (d), and never into a job: send() refuses it there, and no job starts before its ok
                    self._send_offs(d, [x for x in lines[k + 1:] if is_beam_off(x)])
                    raise
        self._bg(go, f"Makro {label}")

    def _confirm_real(self, what: str, beam: bool = True) -> bool:
        ""
        if not self.bridge.is_real:
            return True
        from .texts import t as _tx
        what, _nl, more = what.partition("\n")          # the first line is the sentence, the rest stands below it
        said, gap, care = _tx("start.real.question" if beam else "move.real.question", what=what).partition("\n\n")
        return self._ask_real("start.real.title", said + ("\n" + more if more else "") + gap + care)

    def _ask_real(self, title: str, text: str, parent=None) -> bool:
        """Yes or no before something happens at the real laser. A STOP or another link meanwhile makes the yes void."""
        if not self.bridge.is_real:
            return True
        from .head_pad import connection
        from .texts import t as _tx

        def now():                              # over the Pi the driver stays the same one when the link comes back
            return connection(self.drv_now()), getattr(self.drv_now(), "stop_count", 0)
        asked = now()
        yes = QMessageBox.question(
            parent or self, _tx(title), text,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
        if yes and now() != asked:
            self.status_state.setText(_tx("start.real.stopped"))       # the question was still open: its yes is void
            return False
        return yes

    def toggle_pause(self):
        if self.laser.PAUSE_LOCKED:                 # button, key and every other way in
            self.laser.btn_pause.setChecked(False)
            self.status_state.setText(_txt("pause.locked"))
            return
        d = self._drv()
        if not d:
            return
        if self.laser.btn_pause.isChecked():
            d.pause()
            self.aux_event("pause")
        else:
            try:
                d.resume()
            except GrblError as e:           # stopped in the meantime: it does not go on
                self.console.write(str(e), "error")
                self.laser.btn_pause.setChecked(bool(d.busy))       # still halted: it can be pressed again
                return
            self.aux_event("resume")

    def _z_arrow_allowed(self, dz):
        d = self._drv()
        if d is None:
            return False
        if dz < 0 and not (d.homed or getattr(d, "manual_zero", False)):
            self.status_state.setText(_txt("manual.z_up_only"))
            return False
        return True

    def jog_step(self, dx, dy, dz):
        if self._alarm_blocks("Jog"):
            return
        if dz:
            if not self._z_arrow_allowed(dz):
                return
            dz = -dz if getattr(self.device, "reverse_z", False) else dz
            self.invalidate_reference("Z von Hand bewegt")
            self._bg(lambda d: d.jog(0, 0, dz, self.move.zspeed.value()), None)
            return
        self._bg(lambda d: d.jog(dx, dy, 0, self.move.speed.value()), None)

    def console_command(self, text: str):
        if self._go_on_locked([text]):
            return
        if macro_has_beam([text]):
            message = _txt("manual.beam_blocked")
            self.status_state.setText(message)
            self.manual_beam_refused.emit(message)
            return
        if text.strip().upper().startswith("$H"):
            self.invalidate_bed("Homing")
        if "Z" in text.upper() or text.upper().startswith("$H"):
            self.invalidate_reference("Konsolenbefehl mit Z oder Homing")
        if unreferenced_z(self._drv(), [text]):
            self.status_state.setText(_txt("manual.z_text"))
            return
        self.console.write(text, "sent")
        if self._console_offset(text):
            return
        self._bg(lambda d: d.send(text, timeout=120), None, off=is_off_line(text))

    def _console_offset(self, text: str) -> bool:
        """"G10 L2 P1 X.. Y.." typed in the console (the connect note names it): the work zero is stored in the
        controller, so it is asked for and written like every setting. False: another line."""
        import re as _re
        m = _re.fullmatch(r"\s*(?:G21\s*)?G10\s*L2\s*P1\s*X\s*(-?[\d.]+)\s*Y\s*(-?[\d.]+)\s*", text, _re.I)
        d = self._drv()
        if m is None or d is None:
            return False
        from .beside import beside
        from .texts import t as _tx
        try:                                        # reading and writing beside the window: STOP stays usable
            plan = beside(d, lambda: d.plan_offset(float(m.group(1)), float(m.group(2))))
            if plan.changes and QMessageBox.question(
                    self, _tx("console.offset.title"), _tx("console.offset.ask", cmd=plan.lines[0], undo=plan.undo_line()),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                plan.approve()
                beside(d, lambda: d.write_firmware(plan))
                self.console.write("ok", "")
            else:
                self.console.write(_tx("console.offset.none"), "")
        except (GrblError, ValueError) as e:
            self.console.write(str(e), "error")
        return True

    def closeEvent(self, ev):
        from .busy import cancel_running
        self.fire_revoke()                      # no dot and no Fire goes on behind the question below
        cancel_running(self)
        if not self.maybe_save():
            ev.ignore()
            return
        panel = getattr(self, "matlib_panel", None)
        if panel is not None and not panel._ask_save():
            ev.ignore()
            return
        self.disconnect_device()
        self.camera_panel.shutdown()
        self.closeEvent_devices()
        self.close_ui14()
        super().closeEvent(ev)
