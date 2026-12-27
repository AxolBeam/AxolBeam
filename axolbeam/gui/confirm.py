"""One short question before something is thrown away for good."""
from __future__ import annotations

import os

from PySide6.QtWidgets import QMessageBox

from .texts import t


def ask_delete(parent, name: str) -> bool:
    """Ask before ``name`` is deleted; Cancel is the default answer. Without prompts (scripts) the answer is yes."""
    if os.environ.get("LASERWERK_NO_PROMPTS"):
        return True
    box = QMessageBox(QMessageBox.Question, t("delete.title"), t("delete.text", name=name), parent=parent)
    yes = box.addButton(t("delete.yes"), QMessageBox.DestructiveRole)
    box.setDefaultButton(box.addButton(t("delete.no"), QMessageBox.RejectRole))
    box.exec()
    return box.clickedButton() is yes
