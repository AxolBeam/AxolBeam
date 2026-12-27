"""Positioning dot shared by alignment, head camera and manual placement."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import QHBoxLayout

from .fresh_button import FreshButton
from .hand_note import HandNote
from .number_field import ExactSpin
from .texts import num, t

PREVIEW_SECONDS = 5
DEVICE_MS = PREVIEW_SECONDS * 1000
MAX_PERCENT = 2.0


def point_ms(driver):
    """One positioning duration across transports. The driver enforces the deadline."""
    return DEVICE_MS


class PointButton(FreshButton):
    """Keep the power next to the button. The countdown only displays the driver's pulse."""
    def __init__(self, host, side):
        super().__init__()
        self.host = host
        self.setAutoDefault(False)
        self._own = self._pending = None
        self._available = False
        self._until = 0.
        self._clock = QTimer(self)
        self._clock.setInterval(100)
        self._clock.timeout.connect(self._display)
        self.power = ExactSpin()
        maximum = getattr(getattr(host, "device", None), "fire_max_power", MAX_PERCENT)
        self.power.setRange(0., min(MAX_PERCENT, max(0., float(maximum))))
        self.power.setSingleStep(0.1)
        self.power.setSuffix(" %")
        self.power.setAccessibleName(t("point.power"))
        self.power.setToolTip(t("point.power"))
        initial = getattr(getattr(host, "move", None), "fire_power", None)
        self.power.setValue(initial.value() if initial is not None else 0.5)
        self.power.wheelEvent = lambda event: event.ignore()
        row = QHBoxLayout()
        row.addWidget(self, 1)
        row.addWidget(self.power)
        side.addLayout(row)
        self.note = HandNote(self)
        side.addWidget(self.note)
        self._display()

    def event(self, event):
        if event.type() in (QEvent.ShowToParent, QEvent.HideToParent) and hasattr(self, "power"):
            self.power.setVisible(event.type() == QEvent.ShowToParent)
        return super().event(event)

    def _driver(self):
        driver = getattr(self.host, "driver", None)
        return driver() if callable(driver) else None

    def _active(self):
        if self._pending is not None:
            if self._pending is getattr(self.host, "_fire_check", None):
                return True
            check, token, started = getattr(self.host, "_checked_dot", (None, None, 0))
            if check is self._pending:
                self._own = token
                self._until = started + PREVIEW_SECONDS
            self._pending = None
        return (self._own is not None and getattr(self.host, "_fire_token", None) is self._own
                and getattr(self.host, "_pulse_running", False) is True)

    def refresh(self, available):
        self._available = bool(available)
        self._display()

    def _display(self):
        active = self._active()
        if active:
            self.setText(t("point.left", s=max(0, math.ceil(self._until - time.monotonic()))))
        else:
            self._clock.stop()
            if self._own is not None:
                # A press begun on "Off" must never start another dot on release.
                self._changed()
                self._own = None
            self.setText(t("point.show", s=num(point_ms(self._driver()) / 1000)))
        self.setToolTip(t("point.off") if active else t("align.mark.fire.tip"))
        self.power.setEnabled(not active and self._available)
        self.setEnabled(active or self._available)

    def stop_if_active(self):
        active = self._active()
        if self._own is None and not active:
            return False
        if active:
            self.host.fire(False)
        self.refresh(False)
        return True

    def start_point(self):
        started = time.monotonic()
        if self.host.fire_dot(power=self.power.value):
            self._pending = getattr(self.host, "_fire_check", None)
            self._own = None if self._pending is not None else getattr(self.host, "_fire_token", None)
            self._until = started + PREVIEW_SECONDS
            self._clock.start()
            self.refresh(False)
