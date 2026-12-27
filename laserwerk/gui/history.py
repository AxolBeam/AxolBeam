"""Undo History: the steps in plain words; a click jumps to that state."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QLabel, QListWidget, QListWidgetItem, QVBoxLayout


STEP_DE = {"Draw Rectangle": "Rechteck zeichnen", "Draw Ellipse": "Ellipse zeichnen", "Draw Path": "Linie zeichnen",
           "Draw Text": "Text schreiben", "Draw Image": "Bild einfügen", "Draw": "Zeichnen",
           "Cut Settings": "Schnitteinstellungen ändern", "Bake Variable Text": "Variablen Text festschreiben",
           "Order": "Reihenfolge", "Shape Properties": "Formeigenschaften", "Text Options": "Textoptionen",
           "Variable Text": "Variabler Text", "Import": "Importieren", "Radius": "Ecken abrunden",
           "Text": "Text ändern"}
DRAW_STEP = {"rect": "Draw Rectangle", "ellipse": "Draw Ellipse", "path": "Draw Path", "text": "Draw Text",
             "bitmap": "Draw Image"}


def step_label(label: str, language: str) -> str:
    """The name of an undo step in the language of the window. A label may be a key of the text catalogue
    (the new way: it follows every language), English (old tables) or German (old dialogs)."""
    from .texts import t
    if "." in label and " " not in label:
        out = t(label, language)
        if out != label:
            return out
    if language != "de":
        try:
            from .i18n_en_dialogs import en_of
            return en_of(label) or label
        except Exception:  # noqa: BLE001
            return label
    from .i18n_de import de
    import re
    m = re.fullmatch(r"Delete (\d+)", label)
    if m:
        return f"{m.group(1)} Objekt{'' if m.group(1) == '1' else 'e'} löschen"
    m = re.fullmatch(r"Delete Layer (C\d+)", label)
    if m:
        return f"Ebene {m.group(1)} löschen"
    return STEP_DE.get(label) or de(label)


class UndoHistory(QDialog):
    def __init__(self, host):
        super().__init__(host)
        from .texts import bind
        bind(self, "history.title", "windowTitle")
        self.host = host
        v = QVBoxLayout(self)
        hint = bind(QLabel(), "history.hint")
        hint.setWordWrap(True)
        hint.setObjectName("soft")
        v.addWidget(hint)
        self.list = QListWidget()
        v.addWidget(self.list)
        self.list.itemClicked.connect(self._jump)
        self.resize(320, 420)
        self.refresh()

    def refresh(self):
        h = self.host
        self.list.blockSignals(True)
        self.list.clear()
        from .texts import t
        it = QListWidgetItem(t("history.initial"))
        it.setData(256, 0)
        self.list.addItem(it)
        for i, e in enumerate(h.undo_stack):
            it = QListWidgetItem(step_label(e[0], getattr(h, "language", "en")))
            it.setData(256, i + 1)
            self.list.addItem(it)
        n = len(h.undo_stack)
        for i, e in enumerate(reversed(h.redo_stack)):
            it = QListWidgetItem(t("history.undone", step=step_label(e[0], getattr(h, "language", "en"))))
            it.setData(256, n + i + 1)
            it.setForeground(self.palette().mid())
            self.list.addItem(it)
        self.list.setCurrentRow(n)
        self.list.blockSignals(False)

    def _jump(self, item):
        self.host.undo_to(int(item.data(256)))
