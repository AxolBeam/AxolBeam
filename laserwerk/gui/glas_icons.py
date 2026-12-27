""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap

PATHS = {
    "griff": ("M9 5v1m6-1v1M9 11.5v1m6-1v1M9 18v1m6-1v1", 2.0),
    "info": ("M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 16v-5h-1.5M12 7.5v.25", 1.8),
    "loesen": ("M10 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5M14 3h7v7M21 3 11 13", 1.8),
    "andocken": ("M9 4h10a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H9M16 4v16M3 12h9m-4-4 4 4-4 4", 1.8),
    "anheften": ("M12 3l9 9M13.5 4.5 9 8l-4 .2-1.5 1.5 10.8 10.8 1.5-1.5.2-4 3.5-4.5M9 15l-6 6", 1.8),
    "angeheftet": ("M7 3h10M9 3 8 9l-3 3v2h14v-2l-3-3-1-6M12 14v7M9 17h6", 1.8),
    "auf": ("M6 9l6 6 6-6", 1.8),
    "zu": ("M9 6l6 6-6 6", 1.8),
    "schliessen": ("M6 6l12 12M18 6 6 18", 1.8),
}

NORMAL, GRIP, HOVER, ACTIVE = "#96aec9", "#7994b3", "#e6f0fc", "#60d8ff"
_CACHE: dict = {}


def _svg(name: str, color: str) -> bytes:
    d, w = PATHS[name]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"><path d="{d}"/></svg>').encode()


def pixmap(name: str, color: str = NORMAL, size: int = 18, ratio: float = 2.0) -> QPixmap:
    key = (name, color, size, ratio)
    pm = _CACHE.get(key)
    if pm is None:
        from PySide6.QtSvg import QSvgRenderer
        pm = QPixmap(round(size * ratio), round(size * ratio))
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        QSvgRenderer(QByteArray(_svg(name, color))).render(p, QRectF(0, 0, pm.width(), pm.height()))
        p.end()
        pm.setDevicePixelRatio(ratio)
        _CACHE[key] = pm
    return pm


def icon(name: str, color: str = NORMAL, size: int = 18, hover: str | None = HOVER) -> QIcon:
    """The symbol as an icon; with `hover` the brighter picture is used while the button is under the mouse."""
    ic = QIcon(pixmap(name, color, size))
    if hover:
        ic.addPixmap(pixmap(name, hover, size), QIcon.Active)
    return ic


def head_icon(open_: bool, size: int = 18, grip: bool = True) -> QIcon:
    """Grip and fold arrow side by side: the left end of a card header. Without grip: only the arrow."""
    left = size + 4 if grip else 0

    def one(arrow_col: str) -> QPixmap:
        pm = QPixmap((left + size) * 2, size * 2)
        pm.setDevicePixelRatio(2.0)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        if grip:
            p.drawPixmap(0, 0, pixmap("griff", GRIP, size))
        p.drawPixmap(left, 0, pixmap("auf" if open_ else "zu", arrow_col, size))
        p.end()
        return pm
    ic = QIcon(one(NORMAL))
    ic.addPixmap(one(HOVER), QIcon.Active)
    return ic
