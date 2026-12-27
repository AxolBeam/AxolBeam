"""Glass look: every dialog that has a glossary entry gets the round "i" button with a short explanation box.

An application event filter looks at each dialog when it is shown (title -> glossary entry). Dialogs that already carry
their own info buttons (wizards) are left alone.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QBoxLayout, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

_TITLE_SPLIT = re.compile(r"\s*[:\u2013\u2014-]\s*")


def _entry(title: str):
    from . import glossary
    t = (title or "").strip()
    if not t:
        return None
    e = glossary.find(t)
    if e is None:
        e = glossary.find(_TITLE_SPLIT.split(t)[0])
    return e


def dark_title_bar(win: QWidget, on: bool = True):
    """Windows 10/11: dark title bar in the glass colours instead of the white system bar (no effect elsewhere)."""
    import sys
    if sys.platform != "win32" or QApplication.platformName() != "windows":
        return
    try:
        import ctypes
        hwnd = int(win.winId())
        dwm = ctypes.windll.dwmapi
        val = ctypes.c_int(1 if on else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))      # immersive dark mode
        cap = ctypes.c_uint(0x00110906 if on else 0xFFFFFFFF)     # COLORREF 0x00BBGGRR of #060911 / system default
        txt = ctypes.c_uint(0x00FFE8DB if on else 0xFFFFFFFF)     # #dbe8ff
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap), ctypes.sizeof(cap))  # caption colour (Win 11)
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(txt), ctypes.sizeof(txt))  # caption text colour
    except Exception:  # noqa: BLE001 - only a decoration
        pass


class _Filter(QObject):
    def eventFilter(self, obj, ev):
        if (ev.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow()
                and not (obj.windowFlags() & (Qt.Popup | Qt.ToolTip | Qt.FramelessWindowHint) & ~Qt.Window)
                and obj.property("glas_title_done") is None):
            obj.setProperty("glas_title_done", True)
            dark_title_bar(obj)
        if ev.type() == QEvent.Show and isinstance(obj, QDialog) and obj.property("glas_info_done") is None:
            obj.setProperty("glas_info_done", True)
            try:
                self._add(obj)
            except Exception:  # noqa: BLE001 - never break a dialog for a decoration
                pass
        return False

    def _add(self, dlg: QDialog):
        from . import glas_dialog, i18n_de
        if dlg.findChildren(glas_dialog.InfoButton):
            return
        lay = dlg.layout()
        if not isinstance(lay, QBoxLayout):
            return
        e = _entry(dlg.windowTitle())
        if e is None:
            return
        de = i18n_de.LANGUAGE != "en"
        short = e["de_short" if de else "en_short"]
        detail = e["de_detail" if de else "en_detail"]
        row = QWidget(dlg)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addStretch(1)
        btn = glas_dialog.InfoButton(row)
        rl.addWidget(btn)
        box = QLabel(f"<b>{short}</b><br>{detail}", dlg)
        box.setWordWrap(True)
        box.setObjectName("glas_info_box")
        box.setStyleSheet("QLabel#glas_info_box { background: rgba(79, 209, 255, 20); border: 1px solid rgba(79, 209, 255, 90);"
                          " border-radius: 3px; padding: 8px; }")
        box.hide()
        btn.toggled.connect(box.setVisible)
        lay.insertWidget(0, box)
        lay.insertWidget(0, row)


_filter: _Filter | None = None


def install():
    global _filter
    app = QApplication.instance()
    if app is None or _filter is not None:
        return
    _filter = _Filter(app)
    app.installEventFilter(_filter)
