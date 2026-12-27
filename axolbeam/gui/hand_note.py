""
from __future__ import annotations

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QLabel

from .texts import bind


class HandNote(QLabel):
    def __init__(self, button):
        # Never show an unparented label: before the layout adopts it Qt
        # would create a separate popup and take focus from the drawing.
        super().__init__(button.parentWidget() or button)
        bind(self, "fire.hand")
        self.setObjectName("handNote")
        self.setStyleSheet("color: #e0a030; font-size: 11px;")
        self._button = button
        self.setVisible(not button.isHidden())
        button.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is getattr(self, "_button", None) and event.type() in (QEvent.ShowToParent, QEvent.HideToParent):
            self.setVisible(event.type() == QEvent.ShowToParent)
        return False
