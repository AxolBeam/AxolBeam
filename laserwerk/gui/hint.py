"""A short note right where the user has just clicked: seen at once, gone by itself, never in the way of a click."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QWidget

SECONDS = 6
_now: "Hint | None" = None


class Hint(QLabel):
    def __init__(self, near: QWidget, text: str):
        super().__init__(text, near.window(), Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)
        self.setObjectName("hint")
        self.setProperty("no_i18n", True)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWordWrap(True)
        self.setStyleSheet("QLabel#hint { background: #101b2e; color: #ffd591; border: 1px solid #ffb347; "
                           "padding: 8px 12px; font-size: 14px; font-weight: 600; }")
        self.setFixedWidth(min(380, self.fontMetrics().horizontalAdvance(text) * 3 // 2 + 40))
        self.adjustSize()
        QApplication.instance().applicationStateChanged.connect(self._state)     # not over another program
        QTimer.singleShot(max(SECONDS * 1000, 70 * len(text)), self, self.close)

    def _state(self, state) -> None:
        if state != Qt.ApplicationActive:
            self.close()


def show_hint(near: QWidget, text: str, at: QPoint | None = None) -> Hint:
    """Below ``at`` (global) or below the widget; on the screen and never over STOP."""
    from shiboken6 import isValid
    from .glas_menus import _free_place, _stop_places
    global _now
    if _now is not None and isValid(_now):
        _now.close()
    h = _now = Hint(near, text)
    if at is None:
        at = near.mapToGlobal(QPoint(0, near.height()))
    screen = near.screen().availableGeometry()
    stop = _stop_places() or (QRect(), QRect())
    h.move(_free_place(QRect(at + QPoint(0, 8), h.size()), *stop, screen, False))
    h.show()
    return h


__all__ = ["Hint", "show_hint"]
