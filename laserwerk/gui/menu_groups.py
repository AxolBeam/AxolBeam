"""Group existing actions after shortcut registration, without changing their saved keys."""
from PySide6.QtWidgets import QMenu

from .texts import bind


# Original QAction names, independent of the currently displayed language.
_GROUPS = {
    "&File": {
        "menu.group.machine": (
            "Save G-code...", "Save as Ruida file (untested)...", "Run GCode..."),
        "menu.group.save": (
            "Save Background Capture...", "Save As Template...", "Save Package..."),
        "menu.group.print": (
            "Print (Black Only)", "Print (Keep Colors)"),
    },
    "&Edit": {
        "menu.group.locks": (
            "Lock Shapes", "Unlock Shapes"),
        "menu.group.paths": (
            "Generate Path from Cut", "Convert to Path", "Close Path",
            "Close Selected Paths With Tolerance...", "Auto-Join Selected Shapes",
            "Optimize Selected Shapes...", "Reverse Shape Direction"),
        "menu.group.prefs": (
            "Snapping / Grid Settings...", "Settings...", "Edit Hotkeys..."),
    },
    "&Arrange": {
        "menu.group.rotate": (
            "Rotate 90° clockwise", "Rotate 90° counter-clockwise", "Flip Horizontal", "Flip Vertical",
            "Mirror Across Line", "Two-Point Rotate / Scale", "Zwei-Punkte: auch skalieren"),
        "menu.group.patterns": (
            "Grid Array...", "Circular Array...", "Copy Along Path..."),
    },
    "&Tools": {
        "menu.group.camera": (
            "Calibrate Camera...", "Calibrate Lens...", "Manage Cameras...", "Camera Settings...",
            "Camera Live View..."),
        "menu.group.text": (
            "Edit Text", "Apply Path to Text", "Remove Path from Text"),
        "menu.group.contour": (
            "Generate Tangent Circle", "Create rubber band outline", "Resize Slots in Selection...",
            "Warp Selection", "Deform Selection"),
    },
    "&Laser Tools": {
        "menu.group.devices": (
            "Device Settings...", "Machine Settings...", "Optimization Settings...", "Devices...",
            "Custom GCode und Zusatzgeräte..."),
        "menu.group.tests": (
            "Material Test...", "Focus Test...", "Interval Test...", "Kerf-Test..."),
        "menu.group.pi": (
            "Raspberry Pi einrichten...", "AxolBeam-Pi koppeln..."),
    },
    "&Window": {
        "menu.group.zoom": (
            "Zoom to Page", "Zoom to Selection", "Zoom In", "Zoom Out"),
        "menu.group.panels": (
            "Art Library", "Camera Print & Cut", "File List", "Macros", "Material Library", "Pages",
            "Shape Properties", "Variable Text"),
    },
}


def group_commands(win):
    for top in win.menuBar().actions():
        menu = top.menu()
        groups = _GROUPS.get(top.property("en"))
        if menu is None or not groups:
            continue
        actions = {a.property("en"): a for a in menu.actions() if not a.isSeparator()}
        for key, names in groups.items():
            items = [actions[name] for name in names if name in actions]
            if len(items) < 2:
                continue
            sub = QMenu(menu)
            sub.setObjectName(key)
            bind(sub, key, "title")
            menu.insertMenu(items[0], sub)
            for item in items:
                sub.addAction(item)
                menu.removeAction(item)
