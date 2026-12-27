""
from __future__ import annotations

import os


def settings():
    """The settings of this profile. AXOLBEAM_CONFIG is read at every call: a test may set it later."""
    from PySide6.QtCore import QSettings
    cfg = os.environ.get("AXOLBEAM_CONFIG") or os.environ.get("LASERWERK_CONFIG")
    if cfg:
        current = os.path.join(cfg, "axolbeam.ini")
        legacy = os.path.join(cfg, "laserwerk.ini")
        path = legacy if os.path.isfile(legacy) and not os.path.exists(current) else current
        return QSettings(path, QSettings.IniFormat)
    current = QSettings("AxolBeam", "AxolBeam")
    legacy = QSettings("Laserwerk", "Laserwerk")
    return legacy if not current.allKeys() and legacy.allKeys() else current
