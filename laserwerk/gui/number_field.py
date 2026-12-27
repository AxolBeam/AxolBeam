""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QFocusEvent, QValidator
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QDoubleSpinBox, QHBoxLayout, QLineEdit,
                               QSlider, QWidget)
from shiboken6 import isValid

from .texts import t

_TYPED = re.compile(r"-?\d*[.,]?\d*")


def nice_step(least: float) -> int:
    """The smallest of 1, 2, 5, 10, 20, 50 ... that is not below least."""
    if least <= 1:
        return 1
    ten = 10 ** math.floor(math.log10(least))
    return int(next(k * ten for k in (1, 2, 5, 10) if k * ten >= least - 1e-9))


class ExactSpin(QDoubleSpinBox):
    ""
    KEPT = 6

    def __init__(self, parent=None):
        self._typed = False                             # not isModified(): Qt forgets that with Enter, before it reads
        super().__init__(parent)
        self.setDecimals(2)
        self.lineEdit().textEdited.connect(self._edited)
        self.lineEdit().textChanged.connect(self._changed)
        self.editingFinished.connect(self._taken)

    def _edited(self, *_):
        self._typed = True

    def _changed(self, *_):
        if not self.lineEdit().isModified():            # written by the program
            self._typed = False

    def _taken(self, *_):
        self._typed = False
        self.lineEdit().setModified(False)

    def setValue(self, x: float):  # noqa: N802
        self._typed = False
        super().setValue(x)

    def typing(self) -> bool:
        return self._typed and (self.hasFocus() or self in _waiting)

    def setDecimals(self, n: int, fine: bool = False):  # noqa: N802
        self._typed_dec, self._shown = n, min(n, 3 if fine else 2)
        super().setDecimals(max(n, self.KEPT))

    def decimals(self) -> int:
        return self._typed_dec

    def textFromValue(self, x: float) -> str:  # noqa: N802
        s = f"{x:.{self._shown}f}"
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return ("0" if s == "-0" else s).replace(".", self.locale().decimalPoint())

    def valueFromText(self, text: str) -> float:  # noqa: N802
        """Qt reads the text again with every Enter. Untouched it stands for the exact number, not for the shown one."""
        plain = text.removeprefix(self.prefix()).removesuffix(self.suffix()).strip()
        if not self._typed and plain == self.textFromValue(self.value()).strip():
            return self.value()
        return self.read(text)

    def read(self, text: str) -> float:
        return round(super().valueFromText(text), self._typed_dec)


class NumberField(ExactSpin):
    def __init__(self, lo: float, hi: float, decimals: int = 0, suffix: str = "", step: float = 1.0,
                 buttons: bool = True, parent=None):
        super().__init__(parent)
        self.setDecimals(decimals, fine=True)
        self.setRange(lo, hi)
        self.setSuffix(suffix)
        self.setSingleStep(step)
        self.setKeyboardTracking(False)
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.setFocusPolicy(Qt.StrongFocus)             # not by the wheel
        if not buttons:
            self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.valueChanged.connect(self._taken)

    # -- text and number
    def textFromValue(self, x: float) -> str:  # noqa: N802
        from .glas_cards import _num
        return _num(x, self._shown)

    def _number(self, text: str) -> str:
        text = text.strip()
        return text.removesuffix(self.suffix().strip()).strip()

    def validate(self, text: str, pos: int):
        s = self._number(text)
        if not self._typed and s == self.textFromValue(self.value()):
            return QValidator.Acceptable, text, pos     # shown shorter than it is, that can lie outside by a hair
        if not _TYPED.fullmatch(s) or s.startswith("-") and self.minimum() >= 0:
            return QValidator.Invalid, text, pos
        try:
            ok = self.minimum() <= float(s.replace(",", ".")) <= self.maximum()
        except ValueError:                              # nothing yet, or only a sign
            ok = False
        ok = ok and self._digits(s) <= self.decimals()  # 1,6 passes are neither one nor two
        return QValidator.Acceptable if ok else QValidator.Intermediate, text, pos

    @staticmethod
    def _digits(s: str) -> int:
        return len(s.replace(",", ".").partition(".")[2].rstrip("0"))

    def read(self, text: str) -> float:
        try:
            return float(self._number(text).replace(",", "."))
        except ValueError:
            return self.value()

    def fixup(self, text: str) -> str:
        """Asked when a value that does not fit is to be taken over. Qt puts the old one back."""
        s = self._number(text)
        if any(c.isdigit() for c in s):
            from .hint import show_hint
            says = t("number.range", low=self.textFromValue(self.minimum()),
                     high=self.textFromValue(self.maximum()) + self.suffix())
            if self._digits(s) > self.decimals():
                says = t("number.digits", n=self.decimals()) if self.decimals() else t("number.whole")
            QTimer.singleShot(0, self, lambda: isValid(self) and self.isVisible() and show_hint(self, says))
        return text

    # -- typing
    def keyPressEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key_Escape and self.typing():
            self.setValue(self.value())                 # writes the old number again
            self._taken()
            self.selectAll()
            e.accept()
            return
        super().keyPressEvent(e)

    def focusInEvent(self, e):  # noqa: N802
        super().focusInEvent(e)
        if e.reason() == Qt.MouseFocusReason:           # typing replaces the number
            QTimer.singleShot(0, self, self.selectAll)

    def wheelEvent(self, e):  # noqa: N802
        e.ignore()


class SliderNumber(QObject):
    """One value, a slider (whole numbers: value * scale) and a field. apply(value) only for what the user changes."""

    def __init__(self, slider: QSlider, number: NumberField, scale: float, apply):
        super().__init__(number)
        self.slider, self.number, self.scale, self.apply, self._busy = slider, number, scale, apply, False
        slider.valueChanged.connect(self._moved)
        number.valueChanged.connect(self._typed)

    def _quiet(self, fn, *a):
        self._busy = True
        try:
            fn(*a)
        finally:
            self._busy = False

    def _moved(self, ui: int):
        if not self._busy:
            self._quiet(self.number.setValue, ui / self.scale)
            self.apply(ui / self.scale)

    def _typed(self, x: float):
        if not self._busy:
            self._quiet(self.slider.setValue, int(round(x * self.scale)))
            self.apply(x)

    def set_value(self, x: float):
        """From the layer. Never into what is being typed or dragged."""
        if self.slider.isSliderDown() or self.number.typing():
            return
        ui = int(round(x * self.scale))

        def show():
            if ui > self.slider.maximum():
                self.slider.setMaximum(ui)
            self.number.setMaximum(max(self.number.maximum(), x))
            self.number.setMinimum(min(self.number.minimum(), x))
            self.slider.setValue(ui)
            self.number.setValue(x)
        self._quiet(show)

    def set_max(self, hi: float):
        """New upper end (e.g. the top speed of the device); never below the value shown now."""
        def put():
            self.slider.setMaximum(max(int(round(hi * self.scale)), self.slider.value()))
            self.number.setMaximum(max(hi, self.number.value()))
        if not self.number.typing():
            self._quiet(put)


class _Beside(QObject):
    """A field beside a plain slider: it follows its range, value and lock, also when the signals of the slider are blocked."""
    changed = Signal()

    def __init__(self, slider: QSlider, number: NumberField):
        super().__init__(slider)
        self.slider, self.number = slider, number
        self.to_number, self.to_slider = float, round   # a camera at the Raspberry has a scale of its own
        slider.valueChanged.connect(self.follow)
        slider.rangeChanged.connect(self.follow)
        number.valueChanged.connect(self._typed)
        slider.installEventFilter(self)
        self.follow()

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if ev.type() == ev.Type.EnabledChange:
            self.follow()
        return False

    def follow(self, *_):
        s, n = self.slider, self.number
        n.setEnabled(s.isEnabled())
        if n.typing():
            return
        n.blockSignals(True)
        n.setRange(self.to_number(s.minimum()), self.to_number(s.maximum()))
        n.setValue(self.to_number(s.value()))
        n.blockSignals(False)

    def _typed(self, x: float):
        self.slider.setValue(int(self.to_slider(x)))
        self.slider.sliderReleased.emit()
        self.follow()                                   # what the slider can really do


def numbered(slider: QSlider, suffix: str = "", width: int = 62) -> QWidget:
    """The slider with its number beside it, for a layout."""
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(6)
    number = NumberField(slider.minimum(), slider.maximum(), 0, suffix, buttons=False)
    number.setFixedWidth(width)
    slider.number = number
    slider.beside = _Beside(slider, number)
    h.addWidget(slider, 1)
    h.addWidget(number)
    return box


# --------------------------------------------------------------------------------------- what is being typed right now
_waiting: list = []     # fields whose window went to the back while something was being typed
_refused = None         # the field whose text was no valid number when this press of the mouse left it


def at_once(b: QWidget, now=True) -> QWidget:
    """STOP, pause, "Laser aus": acts before any typed number is taken over. Without the focus on a click Qt leaves the
    field alone as well. now can be a function, for a button that ends something only while that runs."""
    b.setProperty("at_once", now)
    b.setFocusPolicy(Qt.FocusPolicy(b.focusPolicy().value & Qt.TabFocus.value))
    return b


def _is_field(w) -> bool:
    """It holds a number; also the one inside the cell of a table."""
    from .numeric_bar import FormulaEdit
    return isinstance(w, (QAbstractSpinBox, FormulaEdit)) or (
        isinstance(w, QLineEdit) and w.parentWidget() is not None
        and isinstance(w.parentWidget().parentWidget(), QAbstractItemView))


def _has_typed(w) -> bool:
    if isinstance(w, ExactSpin):
        return w._typed
    return (w.lineEdit() if isinstance(w, QAbstractSpinBox) else w).isModified()


def _typed_in() -> list:
    """The field with the cursor and those that still wait in a window behind."""
    _waiting[:] = [w for w in _waiting if isValid(w) and _has_typed(w)]
    w = QApplication.focusWidget()
    return _waiting + ([w] if w is not None and w not in _waiting and _is_field(w) else [])


def _unfit(w) -> bool:
    """Something was typed that is no number the field can take."""
    if isinstance(w, QAbstractSpinBox):
        return _has_typed(w) and not w.hasAcceptableInput()
    return hasattr(w, "unfit") and w.unfit()


def _take(w) -> None:
    if w in _waiting:                                   # now it gets what was held back
        _waiting.remove(w)
        QApplication.sendEvent(w, QFocusEvent(QEvent.FocusOut, Qt.OtherFocusReason))
        return
    if isinstance(w, ExactSpin) and not w._typed:
        return                                          # the cursor only stands there: nobody has said anything
    if isinstance(w, QAbstractSpinBox):
        w.interpretText()
    w.editingFinished.emit()


def window_left(w) -> bool:
    """Another window comes to the front, perhaps for the STOP in it: nothing is taken over. What was typed stays in the
    field until Enter, a click on anything but a STOP, saving, a start or the end of the field (_typed_in). True: the
    field must not hear that the cursor went."""
    if not _is_field(w) or not _has_typed(w):
        return False
    if w not in _waiting:
        _waiting.append(w)
    return True


def commit_typing(inside: QWidget | None = None) -> bool:
    """Takes the typed number over, as Enter does. The cursor stays where it is. False: there was no valid number, so
    nothing may be made from the drawing now; the field has its old value back and a note says so."""
    from .hint import show_hint
    from .numeric_bar import FormulaEdit
    fields = _typed_in()
    if inside is not None:
        fields = [w for w in fields if inside.isAncestorOf(w)]
        bad = any([_unfit(w) for w in fields])
        for w in fields:
            _take(w)
        if bad:                                         # the field itself goes in a moment
            QTimer.singleShot(0, inside, lambda: inside.isVisible() and show_hint(inside, t("number.start")))
        return not bad
    bad = _refused if _refused is not None and isValid(_refused) else None
    for w in fields:
        if _unfit(w):
            bad = w
        _take(w)
    if bad is None:                                     # a red field keeps its text, wherever the cursor is
        bad = next((f for top in QApplication.topLevelWidgets() if top.isVisible()
                    for f in top.findChildren(FormulaEdit) if f.isVisible() and f.unfit()), None)
    if bad is None:
        return True
    QTimer.singleShot(0, bad, lambda: isValid(bad) and bad.isVisible() and show_hint(bad, t("number.start")))
    return False


def _acts_at_once(b: QWidget) -> bool:
    now = b.property("at_once")
    return bool(now() if callable(now) else now)


def leave_field(pressed: QWidget) -> None:
    """A press of the mouse anywhere else ends the typing, also on something that does not take the cursor itself."""
    fields = _typed_in()
    if not fields or _acts_at_once(pressed) or pressed.window().windowType() in (Qt.Popup, Qt.ToolTip):
        return
    for w in fields:
        if pressed is w or w.isAncestorOf(pressed):
            continue
        left_by_mouse(w)
        if w in _waiting:
            _take(w)
        else:
            w.clearFocus()


def left_by_mouse(w) -> None:
    """Before the field puts its old value back: the button that was pressed must know."""
    global _refused
    if _unfit(w):
        _refused = w


def press_done() -> None:
    """The button was let go and has acted: the next start is a new one."""
    def forget():
        global _refused
        _refused = None
    if _refused is not None:
        QTimer.singleShot(0, forget)
