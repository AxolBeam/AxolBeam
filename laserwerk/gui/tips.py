"""Tooltips mit englischem Original und deutscher Uebersetzung (i18n_de.DE2), optional aus dem Glossar."""
from __future__ import annotations

from . import glossary, i18n_de


def tip(w, en: str, de: str | None = None) -> None:
    """Tooltip `en` (Original) mit deutscher Fassung `de`; bei Sprache Deutsch wird sofort die deutsche gesetzt."""
    if not en:
        return
    if de:
        i18n_de.DE2.setdefault(en, de)
    w.setProperty("en_tip", en)
    w.setToolTip(i18n_de.de(en) if i18n_de.LANGUAGE == "de" else en)


def gtip(w, *keys: str, extra_en: str = "", extra_de: str = "") -> bool:
    """Tooltip aus dem Glossar (erster Treffer unter keys); extra_* wird angehaengt. False, wenn nichts gefunden."""
    for k in keys:
        e = glossary.find(k)
        if e:
            en, de = e["en_short"], e["de_short"]
            if extra_en:
                en, de = f"{en} {extra_en}", f"{de} {extra_de or extra_en}"
            tip(w, en, de)
            return True
    return False


def bulk(win, mapping: dict, glossary_first: bool = True) -> None:
    """mapping: Attributname -> (glossar-key | None, en, de). Setzt nur, wenn das Widget existiert."""
    for attr, spec in mapping.items():
        w = getattr(win, attr, None)
        if w is None:
            continue
        key, en, de = spec
        if key and glossary_first and gtip(w, key):
            continue
        if en:
            tip(w, en, de)


def untipped(root):
    """Widgets (Knoepfe, Eingabefelder, Haken, Listen) unter root ohne Tooltip - fuer Tests und Pruefungen."""
    from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QCheckBox, QComboBox, QLineEdit,
                                   QPlainTextEdit)
    out = []
    from PySide6.QtWidgets import QWidget
    kinds = (QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit)
    for w in root.findChildren(QWidget):
        if not isinstance(w, kinds):
            continue
        if isinstance(w, QLineEdit) and w.parent() is not None and isinstance(w.parent(), QAbstractSpinBox):
            continue
        if isinstance(w, QLineEdit) and w.objectName() == "qt_spinbox_lineedit":
            continue
        if not w.toolTip():
            out.append(w)
    return out


def msg_label(label: str) -> str:
    """Name einer Aktion für Statuszeilen-Meldungen: bei Deutsch übersetzt („Align“ -> „Ausrichten“)."""
    return i18n_de.de(label) if i18n_de.LANGUAGE == "de" else label
