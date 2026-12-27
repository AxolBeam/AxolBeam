""
from __future__ import annotations

from PySide6.QtCore import QObject

from .fresh_button import FreshButton


class MainButton(QObject):
    """Shows one of its buttons, or none."""

    STYLE = "QPushButton { font-weight: bold; padding: 6px 18px; min-height: 18px; }"

    def __init__(self, parent, row, buttons: list[FreshButton]):
        super().__init__(parent)
        self.buttons, self._shown, self._n = buttons, None, 0
        for b in buttons:
            b.setObjectName("primary")
            b.setMinimumHeight(38)
            b.setStyleSheet(self.STYLE)
            row.addWidget(b)

    def show(self, button: FreshButton | None, page=None) -> None:
        """page: where the assistant stands. The same words on another page are another task."""
        now = (button, page, button.text()) if button is not None else None
        if now != self._shown:
            self._shown = now
            self._n += 1                        # also when the same button comes back after another one
            if button is not None:
                button.task = self._n
        for b in self.buttons:
            b.setVisible(b is button)
