"""Hilfe-Fenster "Glossar": Suche ueber alle Funktionen und Begriffe (axolbeam/gui/glossary.py)."""
from __future__ import annotations
from .winfit import fit_resize

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QTextBrowser,
                               QVBoxLayout)

from . import glossary


def _lang() -> str:
    from . import i18n_de
    return "en" if i18n_de.LANGUAGE == "en" else "de"


PICTURES = {"layers_card": "layer_row"}          # glossary key -> picture in gui/help_img (one file per language)


def picture_html(key: str, lang: str) -> str:
    """A labelled picture for the entries where a picture says more than a paragraph; "" when there is none."""
    import os
    name = PICTURES.get(key)
    if not name:
        return ""
    folder = os.path.join(os.path.dirname(__file__), "help_img")
    path = os.path.join(folder, f"{name}_{lang}.png")
    if not os.path.isfile(path):
        path = os.path.join(folder, f"{name}_en.png")
    if not os.path.isfile(path):
        return ""
    from PySide6.QtCore import QUrl
    return f"<p><img src='{QUrl.fromLocalFile(path).toString()}' width='460'></p>"


def entry_html(e: dict, lang: str | None = None) -> str:
    """Name, ein Satz und Detailtext eines Eintrags als HTML."""
    lang = lang or _lang()
    head = html.escape(e[f"{lang}_name"])
    other = e["en_name"] if lang == "de" else e["de_name"]
    mine = e[f"{lang}_name"].lower()
    core = other.split(" (")[0].lower()                 # "Rahmen (Frame)" beside "Frame": show "Rahmen" only
    sub = "" if lang == "en" or other.lower() in mine or core in mine else f" <span style='color:gray'>({html.escape(other.split(' (')[0])})</span>"
    from .texts import t as _tx
    label = "Was macht es" if lang == "de" else "What it does"
    return (f"<h3>{head}{sub}</h3><p><b>{label}:</b> {html.escape(e[f'{lang}_short'])}</p>"
            f"{picture_html(e['key'], lang)}"
            f"<p>{html.escape(e[f'{lang}_detail'])}</p>"
            f"<p style='color:gray'>{html.escape(_tx('glossary.group.' + e['group'], lang))}</p>")


class GlossaryDialog(QDialog):
    """Suchfeld, Trefferliste, Erklaerung. `show_entry(key)` waehlt einen Eintrag vor."""

    def __init__(self, parent=None, query: str = ""):
        super().__init__(parent)
        lang = _lang()
        self.setWindowTitle("Glossar - Funktionen und Begriffe" if lang == "de" else "Glossary - functions and terms")
        v = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Suchen (z. B. Homing, Kerf, Rahmen)" if lang == "de"
                                       else "Search (e.g. homing, kerf, frame)")
        v.addWidget(self.search)
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMaximumWidth(280)
        self.list.setWordWrap(True)
        self.list.setTextElideMode(Qt.ElideNone)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListWidget.Adjust)
        self.view = QTextBrowser()
        row.addWidget(self.list)
        row.addWidget(self.view, 1)
        v.addLayout(row, 1)
        self.count = QLabel()
        v.addWidget(self.count)
        self.search.textChanged.connect(self.refill)
        self.list.currentItemChanged.connect(self._shown)
        fit_resize(self, 820, 520)
        self.search.setText(query)
        self.refill()

    def refill(self, *_):
        lang = _lang()
        hits = glossary.search(self.search.text(), lang)
        self.list.blockSignals(True)
        self.list.clear()
        for e in hits:
            it = QListWidgetItem(e[f"{lang}_name"])
            it.setData(Qt.UserRole, e["key"])
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.count.setText((f"{len(hits)} Eintrag" if len(hits) == 1 else f"{len(hits)} Einträge") if lang == "de"
                           else (f"{len(hits)} entry" if len(hits) == 1 else f"{len(hits)} entries"))
        if hits:
            self.list.setCurrentRow(0)
            self._shown(self.list.currentItem())
        else:
            self.view.setHtml("<p>" + ("Nichts gefunden." if lang == "de" else "Nothing found.") + "</p>")

    def _shown(self, item, *_):
        if item is None:
            return
        e = glossary.find(item.data(Qt.UserRole))
        if e:
            self.view.setHtml(entry_html(e))

    def show_entry(self, key: str) -> bool:
        e = glossary.find(key)
        if not e:
            return False
        self.search.setText("")
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == e["key"]:
                self.list.setCurrentRow(i)
                return True
        return False
