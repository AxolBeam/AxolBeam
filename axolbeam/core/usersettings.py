""
from __future__ import annotations

import os


def settings():
    """The settings of this profile. LASERWERK_CONFIG is read at every call: a test may set it later."""
    from PySide6.QtCore import QSettings
    cfg = os.environ.get("LASERWERK_CONFIG")
    if cfg:
        return QSettings(os.path.join(cfg, "laserwerk.ini"), QSettings.IniFormat)
    return QSettings("Laserwerk", "Laserwerk")
