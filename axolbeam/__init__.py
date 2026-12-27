"""AxolBeam: laser control software."""
__version__ = "0.1.0b2"

import os as _os
if _os.name == "nt":      # headless Qt (tests, command line) finds the Windows fonts too
    _os.environ.setdefault("QT_QPA_FONTDIR", _os.path.join(_os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

# Accept the previous launcher's environment when upgrading in place.
for _option in ("CONFIG", "NO_PROMPTS", "NO_SPEECH", "LANG", "SIM", "SIM_VIA_PI",
                "SIM_VIA_PI_LOG", "DEV", "TIPLOG", "TEST_CALIB"):
    if "LASERWERK_" + _option in _os.environ:
        _os.environ.setdefault("AXOLBEAM_" + _option, _os.environ["LASERWERK_" + _option])


def profile_dir():
    """Resolve the current profile on each call, including pre-upgrade profiles."""
    custom = _os.environ.get("AXOLBEAM_CONFIG") or _os.environ.get("LASERWERK_CONFIG")
    if custom:
        return custom
    home = _os.path.expanduser("~")
    current = _os.path.join(home, ".axolbeam")
    legacy = _os.path.join(home, ".laserwerk")
    return legacy if _os.path.isdir(legacy) and not _os.path.exists(current) else current
