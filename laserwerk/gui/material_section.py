""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ..core.material import plate
from .number_field import ExactSpin
from .material_panel import THICKNESS
from .texts import num, t

NEW = "__new__"


def job_thickness(doc) -> float:
    """The thickness the job gets when nobody types one: the answer goes through the field of the project, and that
    keeps two decimals (3.004 mm burns as 3.00 mm). The window has to reckon with the same number."""
    return plate(float(doc.thickness or 3.0))


class MaterialSection(QWidget):
    """Thickness and material of the job."""

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.on_change = lambda *_: None
        self.doc = doc = getattr(win, "_doc_override", None) or win.doc
        # a test pattern brings its own values, only the plate is asked for; nothing of it belongs in the library
        self.test = doc is not win.doc
        self.asks = True                                 # False: the plate is probed, its thickness is not asked
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        self.spin = ExactSpin()
        self.spin.setRange(*THICKNESS)
        self.spin.setDecimals(2)
        self.spin.setSingleStep(0.1)
        self.spin.setSuffix(" mm")
        self.spin.setValue(float(doc.thickness or 3.0))
        self._thick_unfit, self._no_text = self._project_unfit(), False
        self.spin.valueChanged.connect(self._thick_typed)
        # the field shows the largest value it can; typing that same value has to count as an answer too
        self.spin.lineEdit().textEdited.connect(self._thick_edited)
        self.combo = QComboBox()
        self.combo.addItem(t("start.prep.material_values"), "")
        self.combo.addItem(t("start.prep.material_new"), NEW)
        self.combo.addItem(t("start.prep.material_default"), "Standard")
        lib = getattr(win, "matlib", None)
        self.known = list(lib.materials()) if lib is not None else []
        for name in self.known:
            if name != "Standard":
                self.combo.addItem(name, name)
        cur = getattr(doc, "material", "")
        if cur and self.combo.findData(cur) < 0:
            self.combo.addItem(cur, cur)
        self.combo.setCurrentIndex(max(0, self.combo.findData(cur)))
        self.name = QLineEdit()
        self.name.setPlaceholderText(t("start.prep.name_hint"))
        self.name_label = self._label("start.prep.name")
        self.combo_label = self._label("start.prep.material_label")
        self.thick_label = self._label("start.prep.thickness")
        self.note = self._label("start.prep.thick_from_test" if self.test else "start.prep.thick_from",
                                value=num(job_thickness(doc)))
        self.note.hide()
        for r, (lab, w) in enumerate(((self.thick_label, self.spin),
                                      (self.combo_label, self.combo),
                                      (self.name_label, self.name))):
            w.setMinimumHeight(30)                    # never squeezed unreadable
            g.addWidget(lab, r, 0)
            g.addWidget(w, r, 1)
            # the window is tall: without a floor the layout squeezes the fields until the text is unreadable
            w.setMinimumHeight(w.fontMetrics().height() + 14)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        v.addWidget(self.note)
        self.combo.currentIndexChanged.connect(self._changed)
        self.name.textChanged.connect(self._changed)
        self._changed()

    @staticmethod
    def _label(key: str, **kw) -> QLabel:
        lab = QLabel(t(key, **kw))
        lab.setObjectName("soft")
        return lab

    # ------------------------------------------------------------ state
    def ask_thickness(self, on: bool) -> None:
        """Either the thickness is typed, or the surface is probed: then the project keeps its thickness."""
        self.asks = bool(on)
        self.spin.setVisible(self.asks)
        self.thick_label.setVisible(self.asks)
        self._changed()

    def thickness(self) -> float:
        return float(self.spin.value()) if self.asks else job_thickness(self.doc)

    def _thick_typed(self, *_):
        self._thick_unfit = self._no_text               # Qt reports the old value it puts back as a new one
        self.on_change()

    def _thick_edited(self, *_):
        """An emptied field gets its old value back when it is left. That is no answer: it still has to be typed."""
        self._no_text = self._thick_unfit = not self.spin.hasAcceptableInput()
        self.on_change()

    def _project_unfit(self) -> bool:
        return not THICKNESS[0] <= float(self.doc.thickness or 3.0) <= THICKNESS[1]

    def unfit_thickness(self) -> bool:
        """No start with a plate thicker than the field allows. While probing the job is reckoned with the thickness
        of the project, so that one counts, whatever was typed before - as it stands there, never rounded."""
        if self.asks:
            return self._thick_unfit
        return self._project_unfit()

    def is_new(self) -> bool:
        return not self.test and self.combo.currentData() == NEW

    def _changed(self, *_):
        new = self.is_new()
        self.combo.setVisible(not self.test)
        self.combo_label.setVisible(not self.test)
        self.name.setVisible(new)
        self.name_label.setVisible(new)
        self.note.setVisible(not self.asks)
        self.on_change()
        QTimer.singleShot(0, self, self._fit)           # only then the layouts know the new heights

    def _fit(self):
        win = self.window()
        if win is self or win.layout() is None:
            return
        self.layout().activate()
        self.setMinimumHeight(self.layout().sizeHint().height())     # the window may not squeeze the fields
        win.layout().activate()
        win.resize(win.width(), win.layout().totalHeightForWidth(win.width()) if win.layout().hasHeightForWidth()
                   else win.layout().totalSizeHint().height())

    def material(self) -> str:
        return self.name.text().strip() if self.is_new() else str(self.combo.currentData() or "")

    def warning(self) -> str:
        """A whole sentence the window shows on a line of its own ("" = none): the project is thicker
        than the field allows."""
        if self.unfit_thickness():
            v, top = float(self.doc.thickness), float(THICKNESS[1])
            digits = next((n for n in range(3, 12) if round(v, n) != top), 12)     # never "50 mm, at most 50 mm"
            return t("start.prep.thick_unfit" if self.asks else "start.prep.thick_unfit_probe",
                     value=num(v, digits), max=num(top))
        return ""

    def missing(self) -> str:
        """What keeps the start locked ("" = nothing)."""
        if self.unfit_thickness():
            return t("start.prep.thickness")
        if not self.is_new():
            return ""
        name = self.name.text().strip()
        if not name:
            return t("start.prep.name")
        taken = {"standard"} | {k.casefold() for k in self.known}
        return t("start.prep.name_taken", name=name) if name.casefold() in taken else ""

    def result(self) -> dict:
        return {"thickness": self.thickness(), "material": self.material(), "material_new": self.is_new()}
