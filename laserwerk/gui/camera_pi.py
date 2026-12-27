"""The sliders of a camera at the Raspberry: the same rows as for a USB camera (CameraRow.ctrl), filled with what the
camera really offers as soon as the row is opened. Network only in threads; the Pi keeps the values."""
from __future__ import annotations

import math
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QSlider

from ..camera import pi_controls as P
from .number_field import numbered
from .texts import t

LOG_STEPS = 200         # the exposure time spans 1 ... 5000: even steps to the eye need a logarithmic slider


class PiSliders(QObject):
    got = Signal(object, object, object)    # answer, error, what was sent (None = only read)

    @staticmethod
    def fits(source: str) -> bool:
        return P.address(source) is not None

    def __init__(self, row, form):
        super().__init__(row)
        self.row, self.info, self._busy = row, {}, False
        self.wish: dict = {}
        s, a = QSlider(Qt.Horizontal), QCheckBox("Auto")
        s.setEnabled(False), a.setEnabled(False)
        h = QHBoxLayout()
        h.addWidget(numbered(s), 1)
        h.addWidget(a)
        form.insertRow(1, t("cam.ctrl.gain_label"), h)
        self.ctrl = {**row.ctrl, "gain": (s, a)}
        for key, (sl, au) in self.ctrl.items():
            sl.valueChanged.connect(lambda _v, k=key: self._changed(k))
            sl.beside.to_number = lambda p, k=key: self._from_slider(k, p) if k in self.info else p     # the value, not the step
            sl.beside.to_slider = lambda x, k=key: self._to_slider(k, x) if k in self.info else round(x)
            au.toggled.connect(lambda _on, k=key: self._changed(k))
        self.timer = QTimer(self)               # while a slider moves only the last value goes out
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self._send)
        self.got.connect(self._answer)

    # ------------------------------------------------------------ slider <-> value
    def _log(self, key) -> bool:
        i = self.info[key]
        return key == "exposure" and i["min"] >= 1 and i["max"] > 4 * LOG_STEPS

    def _to_slider(self, key, v) -> int:
        i = self.info[key]
        if self._log(key):
            return round(LOG_STEPS * math.log(max(v, i["min"]) / i["min"]) / math.log(i["max"] / i["min"]))
        return int(v)

    def _from_slider(self, key, p) -> int:
        i = self.info[key]
        if self._log(key):
            return round(i["min"] * (i["max"] / i["min"]) ** (p / LOG_STEPS))
        return int(p)

    # ------------------------------------------------------------ network
    def load(self):
        self._go(None)

    def _go(self, wish):
        src = self.row.cam.source

        def work():
            res = err = None
            try:
                res = P.read(src) if wish is None else P.write(src, wish)
            except Exception as e:  # noqa: BLE001 - shown in the row
                err = e
            try:
                self.got.emit(res, err, wish)
            except RuntimeError:
                pass                            # the row is gone meanwhile
        self._busy = True
        threading.Thread(target=work, daemon=True, name="pi-cam").start()

    def _changed(self, key):
        if key not in self.info:
            return
        s, a = self.ctrl[key]
        auto = a.isChecked()
        s.setEnabled(not auto)
        self.wish[key] = None if auto else self._from_slider(key, s.value())
        self.timer.start()

    def _send(self):
        if self._busy:                          # one after the other: the last word must arrive last
            self.timer.start()
        elif self.wish:
            wish, self.wish = self.wish, {}
            self._go(wish)

    def _answer(self, res, err, wish):
        self._busy = False
        if err is not None:
            old = isinstance(err, P.NotOffered)
            if wish is not None:
                self.row.panel._say(t("cam.ctrl.not_paired") if isinstance(err, P.NotPaired) else
                                    t("cam.ctrl.old_pi") if old else t("cam.ctrl.failed", why=err))
            else:
                for s, a in self.ctrl.values():
                    s.setToolTip(t("cam.ctrl.old_pi" if old else "cam.ctrl.none"))
            return
        self.info = res
        for key, (s, a) in self.ctrl.items():
            i = res.get(key)
            if i is None:
                s.setEnabled(False), a.setEnabled(False)
                s.setToolTip(t("cam.ctrl.none"))
                continue
            if key in self.wish:
                continue                        # moved on meanwhile: that value goes out next
            for w in (s, a):
                w.blockSignals(True)
            if self._log(key):
                s.setRange(0, LOG_STEPS)
            else:
                s.setRange(i["min"], i["max"])
                s.setSingleStep(i["step"])
            if not s.isSliderDown():
                s.setValue(self._to_slider(key, i["value"]))
            a.setVisible(i["can_auto"])
            a.setEnabled(i["can_auto"])
            a.setChecked(i["auto"])
            s.setEnabled(not i["auto"])
            s.setToolTip(t("cam.ctrl." + key))
            for w in (s, a):
                w.blockSignals(False)
            s.beside.follow()
