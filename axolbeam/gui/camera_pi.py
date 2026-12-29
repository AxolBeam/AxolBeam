"""Capability-based Pi controls. Network requests run serially off the UI thread."""
from __future__ import annotations

import math
import threading

from PySide6.QtCore import Signal

from ..camera import pi_controls as P
from ..camera.usb_controls import Control
from .usb_controls import CameraControls
from .texts import t


class PiSliders(CameraControls):
    keys = P.KEYS
    got = Signal(object, object)

    @staticmethod
    def fits(source):
        return P.camera_number(source) is not None

    def __init__(self, cam, save, *, advanced=False):
        super().__init__(cam, save, advanced=advanced)
        self.busy = False
        self.timer.setInterval(300)
        self.got.connect(self._answer)
        self.hide()

    def refresh(self):
        if not self.busy and not self.pending:
            self._go(None)

    def _go(self, wish):
        src = self.cam.source

        def work():
            try:
                res = P.read(src) if wish is None else P.write(src, wish)
            except Exception as exc:
                res = exc
            try:
                self.got.emit(res, wish)
            except RuntimeError:
                pass  # The dialog closed meanwhile.

        self.busy = True
        threading.Thread(target=work, daemon=True, name="pi-cam").start()

    def flush(self):
        self.timer.stop()
        if self.pending and not self.busy:
            changes, self.pending = self.pending, {}
            self._go(changes)

    def _answer(self, res, wish):
        self.busy = False
        if isinstance(res, Exception):
            if wish is None:
                self._display({})
            else:
                self._display(self.available)
                self.note.setText(t("cam.ctrl.not_paired" if isinstance(res, P.NotPaired)
                                    else "cam.quick.rejected"))
                self.note.show()
        else:
            values = {}
            for key, i in res.items():
                try:
                    spec = Control(*(i[k] for k in ("min", "max", "step", "default",
                                                    "can_auto", "value", "auto")))
                    if spec.high > spec.low and spec.step > 0 and key in self.rows:
                        values[key] = spec
                except (KeyError, TypeError):
                    continue
            identity = P.camera_id(res)
            saved = self.cam.settings.get("pi_controls", {})
            replaced = identity and saved.get("_camera_id") != identity
            if wish is None:
                self._display(values)
                # Older helpers cannot distinguish manual preferences from factory defaults.
                self.pending.update({k: None for k, s in values.items() if s.supports_auto
                                     and not s.automatic and res[k].get("fresh")
                                     and (replaced or k not in saved)})
            else:
                if replaced:
                    self.cam.settings["pi_controls"] = {"_camera_id": identity}
                self._accept(values, wish)
        self.flush()

    def _scale(self, key, spec):
        return key == "exposure" and spec.low >= 1 and spec.high > 800

    def _range(self, key, spec):
        return (0, 200, 1) if self._scale(key, spec) else super()._range(key, spec)

    def _position(self, key, spec):
        if self._scale(key, spec):
            return round(200 * math.log(max(spec.value, spec.low) / spec.low) / math.log(spec.high / spec.low))
        return spec.value

    def _value(self, key, spec, position):
        if self._scale(key, spec):
            position = spec.low * (spec.high / spec.low) ** (position / 200)
        return super()._value(key, spec, position)
