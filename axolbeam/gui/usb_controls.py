"""Compact driver controls shared by the camera check and the camera panel."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QLabel, QPushButton, QSlider, QWidget

from ..camera.live import set_controls
from ..camera.usb_controls import adjust
from .texts import t

KEYS = ("exposure", "usb_brightness", "usb_contrast", "focus", "white_balance")


def saved_settings(settings):
    # Older profiles used None for both untouched controls and automatic mode.
    auto = settings.get("usb_auto", [])
    return {k: settings.get(k) for k in KEYS if settings.get(k) is not None or k in auto}


class CameraControls(QWidget):
    keys = KEYS

    def __init__(self, cam, save, *, advanced=False):
        super().__init__()
        self.cam, self.save = cam, save
        self.keys = self.keys if advanced else self.keys[:-1]
        self.rows = {}
        self.pending = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(140)
        self.timer.timeout.connect(self.flush)
        if cam.source.startswith("dshow:"):
            set_controls(cam.source, saved_settings(cam.settings))
        self.setStyleSheet("""
            QSlider:horizontal {min-height: 20px; margin-bottom: 5px;}
            QSlider::groove:horizontal {height: 5px; background: #61758b; border-radius: 2px;}
            QSlider::sub-page:horizontal {background: #268ad1; border-radius: 2px;}
            QSlider::handle:horizontal {background: #52baff; width: 14px; margin: -5px 0; border-radius: 7px;}
            QSlider::handle:horizontal:disabled, QSlider::sub-page:horizontal:disabled {background: #8496aa;}
        """)
        grid = QGridLayout(self)
        grid.setContentsMargins(6, 2, 6, 2)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(0, 1)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setMaximumWidth(228)
        grid.addWidget(self.note, 0, 0, 1, 3)
        for i, key in enumerate(self.keys):
            title = QLabel(t("cam.ctrl.gain_label" if key == "gain" else "cam.quick." + key))
            number = QLabel()
            number.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            slider = QSlider(Qt.Horizontal)
            slider.setAccessibleName(title.text())
            slider.setMinimumWidth(140)
            auto = QCheckBox(t("cam.quick.auto"))
            auto.setAccessibleName(title.text() + " " + auto.text())
            slider.valueChanged.connect(lambda value, k=key: self._changed(k))
            auto.toggled.connect(lambda checked, k=key: self._changed(k))
            self.rows[key] = (title, number, slider, auto)
            grid.addWidget(title, 1 + i * 2, 0)
            grid.addWidget(number, 1 + i * 2, 1)
            grid.addWidget(auto, 1 + i * 2, 2)
            grid.addWidget(slider, 2 + i * 2, 0, 1, 3)
        self.reset = QPushButton(t("cam.quick.reset"))
        self.reset.setAutoDefault(False)
        self.reset.clicked.connect(self.defaults)
        grid.addWidget(self.reset, 1 + len(self.keys) * 2, 0, 1, 3)
        self.available = {}
        self.selector = None

    def compact(self, picture):
        """One shared row below the picture, leaving space for the picture and STOP."""
        self.picture = picture
        grid = self.layout()
        self.selector = QComboBox()
        self.selector.setAccessibleName(t("cam.quick.choose"))
        self.selector.currentIndexChanged.connect(self._select)
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 1)
        grid.addWidget(self.selector, 0, 0)
        for title, number, slider, auto in self.rows.values():
            grid.removeWidget(title)
            title.hide()
            grid.addWidget(slider, 0, 1)
            grid.addWidget(number, 0, 2)
            grid.addWidget(auto, 0, 3)
        grid.addWidget(self.reset, 0, 4)
        grid.addWidget(self.note, 1, 0, 1, 5)
        self.setMaximumHeight(88)
        self._display(self.available)

    def _select(self):
        selected = self.selector.currentData()
        for key, (title, number, slider, auto) in self.rows.items():
            on = key == selected and key in self.available
            title.hide()
            number.setVisible(on)
            slider.setVisible(on)
            auto.setVisible(on and self.available[key].supports_auto)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.available:
            self.refresh()

    def hideEvent(self, event):
        self.flush()
        super().hideEvent(event)

    def refresh(self):
        if self.pending:
            return
        values = self._read()
        saved = saved_settings(self.cam.settings)
        defaults = {k: None for k, spec in values.items()
                    if k in self.rows and spec.supports_auto and k not in saved}
        if defaults:
            self.pending = defaults
            self.flush()
        else:
            self._display(values)

    def _read(self, changes=None):
        try:
            return adjust(self.cam.source, changes)
        except OSError:
            return {}

    def _display(self, values):
        self.available = values
        for key, row in self.rows.items():
            spec = values.get(key)
            for widget in row:
                widget.setVisible(spec is not None)
            if spec is None:
                continue
            _, label, slider, auto = row
            with QSignalBlocker(slider), QSignalBlocker(auto):
                low, high, step = self._range(key, spec)
                slider.setRange(low, high)
                slider.setSingleStep(step)
                slider.setPageStep(max(step, (high - low) // 10))
                slider.setValue(self._position(key, spec))
                auto.setVisible(spec.supports_auto)
                auto.setChecked(spec.automatic)
                slider.setEnabled(not spec.automatic)
                label.setText(str(spec.value))
        enabled = bool(self.rows.keys() & values.keys())
        if self.selector is not None:
            previous = self.selector.currentData()
            with QSignalBlocker(self.selector):
                self.selector.clear()
                for key, row in self.rows.items():
                    if key in values:
                        self.selector.addItem(row[0].text(), key)
                self.selector.setCurrentIndex(max(0, self.selector.findData(previous)))
            self._select()
        self.reset.setVisible(enabled)
        self.note.hide()
        if self.parentWidget() is not None:
            self.setVisible(enabled and (self.selector is None or self.picture.isVisible()))

    def _range(self, key, spec):
        return spec.low, spec.high, spec.step

    def _position(self, key, spec):
        return spec.value

    def _value(self, key, spec, position):
        return min(spec.high, spec.low + round((position - spec.low) / spec.step) * spec.step)

    def _changed(self, key):
        spec = self.available[key]
        _, label, slider, auto = self.rows[key]
        value = self._value(key, spec, slider.value())
        slider.setEnabled(not auto.isChecked())
        label.setText(str(value))
        self.pending[key] = None if auto.isChecked() else value
        self.timer.start()

    def defaults(self):
        self.pending = {k: None if spec.supports_auto else spec.default
                        for k, spec in self.available.items() if k in self.rows}
        self.flush()

    def flush(self):
        self.timer.stop()
        if not self.pending:
            return
        changes, self.pending = self.pending, {}
        self._accept(self._read(changes), changes)

    def _accept(self, values, changes):
        self._display(values)
        accepted = {}
        for key, value in changes.items():
            spec = values.get(key)
            if spec and (None if spec.automatic else spec.value) == value:
                accepted[key] = value
        if accepted != changes:
            self.note.setText(t("cam.quick.rejected"))
            self.note.show()
        if accepted:
            st = self.cam.settings
            if not self.cam.source.startswith("dshow:"):
                st.setdefault("pi_controls", {}).update(accepted)
                self.save()
                return
            current = saved_settings(st)
            current.update(accepted)
            st.update(accepted)
            st["usb_auto"] = [k for k, v in current.items() if v is None]
            if self.cam.source.startswith("dshow:"):
                set_controls(self.cam.source, current)
            self.save()


class PictureControls(QObject):
    """Follow a visible camera view. Do not query hidden wizard pages or unsupported sources."""

    def __init__(self, layout, view, camera, panel, *, save=None):
        super().__init__(view)
        self.layout, self.view = layout, view
        self.camera, self.panel, self.save = camera, panel, save
        self.bar = self.bound = None
        self.index = layout.count()
        view.installEventFilter(self)
        if view.isVisible():
            self.refresh()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show:
            self.refresh()
        elif event.type() == QEvent.Hide and self.bar is not None:
            self.bar.hide()
        return False

    def refresh(self):
        from .camera_pi import PiSliders
        cam = self.camera() if callable(self.camera) else self.camera
        src = getattr(cam, "source", "") or ""
        key = (id(cam), src)
        if self.bar is not None and key != self.bound:
            self.bar.hide()
            self.layout.removeWidget(self.bar)
            self.bar.deleteLater()
            self.bar = None
        if not src or not self.view.isVisible():
            return
        save = self.save or getattr(getattr(self.panel, "store", None), "save", None)
        if save is None:
            return
        if self.bar is None:
            factory = PiSliders if PiSliders.fits(src) else CameraControls
            if factory is CameraControls and not src.startswith("dshow:"):
                return
            self.bar = factory(cam, save)
            self.bound = key
            self.bar.hide()
            self.bar.compact(self.view)
            self.layout.insertWidget(self.index, self.bar)
        self.bar.refresh()
