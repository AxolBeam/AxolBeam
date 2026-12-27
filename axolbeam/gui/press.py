"""A button that starts something and, while that runs, ends it."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt


class _Press(QObject):
    """What the press that is under way began as. Qt says "pressed" again whenever the mouse is dragged off the button
    and back on: that is still the same press, until the mouse button is really let go."""

    def __init__(self, button, running, end, start):
        super().__init__(button)
        self.running, self.end, self.start = running, end, start
        self.ended = False                      # this press ended something: it never starts anything
        self.mouse = ""                         # "": not held, "new": just went down, "held": already counted
        button.installEventFilter(self)
        button.pressed.connect(self.down)
        button.clicked.connect(self.click)

    def eventFilter(self, _o, e):
        if e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) and e.button() == Qt.LeftButton:
            self.mouse = "new"
        elif e.type() == QEvent.MouseButtonRelease and e.button() == Qt.LeftButton:
            self.mouse = ""
        return False

    def down(self):
        on = bool(self.running())
        if self.mouse != "held":
            self.ended = on
        self.ended = self.ended or on
        if self.mouse:
            self.mouse = "held"
        if on:
            self.end()

    def click(self, *_a):
        if not self.ended:
            self.start()


def start_or_end(button, running, end, start) -> None:
    """Ending counts when the button goes down, like every STOP; starting when it is let go. The release that belongs
    to an ending starts nothing."""
    from .number_field import at_once
    at_once(button, lambda: bool(running()))
    _Press(button, running, end, start)
