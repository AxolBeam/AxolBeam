"""AxolBeam: eigene Lasersteuerung."""
__version__ = "0.1.0b1"

import os as _os
if _os.name == "nt":      # headless Qt (tests, command line) finds the Windows fonts too
    _os.environ.setdefault("QT_QPA_FONTDIR", _os.path.join(_os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
