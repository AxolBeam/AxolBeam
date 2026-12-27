"""One action on the right, only for our own editing dialogs. Keep Qt roles and signals."""
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QDialogButtonBox


class DialogActions(QDialogButtonBox):
    """Native button order varies with the platform. Keep Apply secondary and OK at the end."""

    def _order(self):
        row = self.layout()
        for button in self.buttons():
            if self.buttonRole(button) == QDialogButtonBox.AcceptRole:
                if button.objectName() != "primary":
                    button.setObjectName("primary")
                    button.setStyleSheet("QPushButton#primary { min-height: 18px; min-width: 76px; }")
                    button.style().unpolish(button)
                    button.style().polish(button)
                if 0 <= row.indexOf(button) < row.count() - 1:
                    row.removeWidget(button)
                    row.addWidget(button)
                break

    def showEvent(self, event):
        super().showEvent(event)
        self._order()

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.LayoutRequest:
            self._order()
        return result
