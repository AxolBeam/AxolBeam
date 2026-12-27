"""The look: colours, style sheet, self-drawn icons (QPainter, no external image files) and the
small toggle switch used for on/off options."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox



C = {"bg": "#060911", "panel": "#0b1320", "base": "#070d17", "raised": "#111c2c", "text": "#eef8ff",
     "fg": "#cfe0f0", "button": "#101b2b", "border": "#1e3147", "line": "#14212f", "hl": "#13354d",
     "mute": "#7f9bb3", "dim": "#4a6176", "accent": "#4fd1ff", "accent2": "#d6f4ff", "focus_bg": "#0a1a28",
     "ruler": "#060911", "ruler_text": "#6f8aa0", "radio": "#6f8aa0", "title1": "#0b1320", "title2": "#0b1320",
     "canvas_out": "#04060c", "danger_bg": "#2a0f16", "danger_fg": "#ff6a76", "danger_bd": "#ff4d5e",
     "pill_bg": "#101a27", "pill_fg": "#9fc3dd", "pill_bd": "#1d3047", "primary_fg": "#f4fbff"}

GLAS_FONT_STACK = '"Rajdhani", "Segoe UI Semibold", "Segoe UI", sans-serif'
GLAS_MONO_STACK = '"Share Tech Mono", "Cascadia Mono", Consolas, monospace'
GLAS_TITLE_STACK = '"Orbitron", "Bahnschrift", "Segoe UI", sans-serif'

BLUE, RED, GREEN, YELLOW, ORANGE = "#2f86e0", "#d93a2f", "#2f9e48", "#e2a40c", "#ef7d1a"
FONT_STACK = '"Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue", sans-serif'
MONO_STACK = '"Cascadia Mono", "JetBrains Mono", Consolas, monospace'

BED_GLAS = "#484848"          # work area: neutral grey, so black layers (C00) show as black


def _glas_extra(c: dict) -> str:
    """Chosen look (variant D): calm graphite with deep-blue tint, square corners (3 px), restrained glow."""
    a = c["accent"]
    return f"""
* {{ font-family: {GLAS_FONT_STACK}; }}
QWidget {{ font-size: 10.5pt; font-weight: 600; }}
QSpinBox, QDoubleSpinBox, QStatusBar QLabel {{ font-family: {GLAS_MONO_STACK}; font-size: 10pt; font-weight: 400; }}
QDockWidget {{ font-family: {GLAS_TITLE_STACK}; font-size: 8pt; letter-spacing: 1px; }}
QDockWidget::title {{ border-left: 2px solid {a}; border-top-right-radius: 0; background: #0c1624; }}
QPushButton, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QToolButton, QTabBar::tab, QGroupBox, QTableWidget,
QListWidget, QTextEdit, QPlainTextEdit, QMenu, QToolTip, QLabel#statePill {{ border-radius: 3px; }}
QMenu::item {{ border-radius: 2px; border: 1px solid transparent; padding: 6px 25px; }}
QToolTip {{ background: #0c1624; border: 1px solid {a}; padding: 6px 10px; }}
QPushButton:hover, QToolButton:hover {{ background: #0f2236; border-color: {a}; color: #ffffff; }}
QToolButton:checked {{ background: #12304a; border: 1px solid {a}; }}
QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #2f7bff, stop:1 #0d3bb0); color: #ffffff;
    border: 1px solid #6fdcff; border-radius: 3px; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #5a9bff, stop:1 #1d55d6); border-color: #ffffff; }}
QMenuBar {{ background: #060911; }}
QMenuBar::item {{ padding: 5px 12px; border-radius: 2px; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: #0f2236; color: #ffffff; border: 1px solid #1f4a6e; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #2f7bff, stop:1 #4fd1ff); border-radius: 0; }}
QWidget {{ background: transparent; }}
QMainWindow, QDialog, QMessageBox {{ background: #060911; }}
QMainWindow::separator {{ background: transparent; width: 10px; height: 10px; }}
QDockWidget {{ background: rgba(14, 24, 40, 150); border: 1px solid rgba(150, 180, 215, 46); }}
QDockWidget::title {{ background: transparent; padding: 9px 12px 7px 12px; border-bottom: 1px solid rgba(150, 180, 215, 30); }}
QToolBar {{ background: rgba(14, 24, 40, 150); border: 1px solid rgba(150, 180, 215, 46); margin: 3px; padding: 4px; }}
QStatusBar {{ background: rgba(14, 24, 40, 150); border: 1px solid rgba(150, 180, 215, 46); }}
QMenuBar {{ background: rgba(14, 24, 40, 150); border: 1px solid rgba(150, 180, 215, 46); margin: 3px 3px 0 3px; }}
QMenu {{ background: rgba(12, 20, 34, 235); }}
QTabBar {{ background: transparent; }}
#canvas_area {{ background: rgba(8, 14, 24, 170); border: 1px solid rgba(150, 180, 215, 46); margin: 3px; }}
QToolTip {{ background: rgba(12, 22, 36, 235); }}
QTableWidget {{ background: transparent; gridline-color: transparent; border: 1px solid rgba(150, 180, 215, 36); alternate-background-color: transparent; }}
QTableWidget::item {{ padding: 7px 6px; border-bottom: 1px solid rgba(150, 180, 215, 26); }}
QTableWidget::item:selected {{ background: rgba(79, 209, 255, 30); border: 1px solid rgba(79, 209, 255, 120); color: #ffffff; }}
QTableWidget::item:hover {{ background: rgba(79, 209, 255, 16); }}
QHeaderView::section {{ background: transparent; color: {c['mute']}; font-family: {GLAS_TITLE_STACK}; font-size: 7pt; letter-spacing: 1px; border-bottom: 1px solid rgba(150, 180, 215, 46); }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: rgba(0, 0, 0, 80); border: 1px solid rgba(150, 180, 215, 46); }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {a}; background: rgba(0, 20, 40, 120); }}
QAbstractItemView QLineEdit, QAbstractItemView QAbstractSpinBox {{ background: #0b1626; }}
QDoubleSpinBox#mininumber {{ padding: 0 2px; }}
QFrame#card {{ background: rgba(16, 28, 48, 150); border: 1px solid rgba(150, 180, 215, 46); border-radius: 3px; }}
QPushButton#cardhead {{ text-align: left; border: none; background: transparent; padding: 10px 14px; font-family: {GLAS_TITLE_STACK};
    font-size: 8pt; letter-spacing: 2px; color: {c['mute']}; }}
QPushButton#cardhead:hover {{ color: #ffffff; background: transparent; }}
QPushButton#cardpin {{ border: none; background: transparent; border-radius: 6px; padding: 0; }}
QPushButton#cardpin:hover {{ background: #1b314b; }}
QPushButton#cardpin:pressed {{ background: #254561; }}
QPushButton#cardpin:checked {{ background: #103148; }}
QPushButton#cardpin:focus {{ border: 1.5px solid #80daff; }}
QCheckBox:focus, QRadioButton:focus {{ border: 1px solid #80daff; border-radius: 4px; background: rgba(96, 216, 255, 28); }}
QCheckBox, QRadioButton {{ border: 1px solid transparent; padding: 1px 3px; }}
QTabBar::tab:focus {{ border: 1px solid #80daff; }}
QToolBar#foot {{ padding: 0; margin: 3px; }}
QToolBarExtension {{ background: rgba(79, 209, 255, 60); border: 1px solid #4fd1ff; border-radius: 4px; }}
QToolBarExtension:hover {{ background: rgba(79, 209, 255, 120); }}
QLabel#footcoords {{ font-family: {GLAS_MONO_STACK}; font-weight: 400; color: {c['mute']}; }}
#cardcolumn, #cardinner {{ background: transparent; border: none; }}
QSlider::groove:horizontal {{ height: 3px; background: #1a2a3d; border-radius: 1px; }}
QSlider::sub-page:horizontal {{ background: {a}; border-radius: 1px; }}
QSlider::handle:horizontal {{ background: #ffffff; width: 12px; margin: -5px 0; border-radius: 6px; }}
QCheckBox::indicator, QGroupBox::indicator {{ width: 12px; height: 12px; border: 1.5px solid rgba(170, 200, 235, 150);
    border-radius: 3px; background: rgba(0, 0, 0, 70); }}
QCheckBox::indicator:hover, QGroupBox::indicator:hover {{ border-color: {a}; }}
QCheckBox::indicator:checked, QGroupBox::indicator:checked {{ border-color: {a}; background: qradialgradient(cx:0.5, cy:0.5,
    radius:0.7, fx:0.5, fy:0.5, stop:0 #ffffff, stop:0.35 {a}, stop:0.55 {a}, stop:0.6 rgba(0, 0, 0, 70), stop:1 rgba(0, 0, 0, 70)); }}
QCheckBox::indicator:disabled, QGroupBox::indicator:disabled {{ border-color: rgba(150, 172, 205, 50); }}
"""


def _style(c: dict) -> str:
    return _style_base(c) + _glas_extra(c)


def _style_base(c: dict) -> str:
    a, a2 = c["accent"], c["accent2"]
    return f"""
* {{ font-family: {FONT_STACK}; }}
QWidget {{ background: {c['panel']}; color: {c['text']}; font-size: 9pt; }}
QMainWindow {{ background: {c['bg']}; }}
QMainWindow::separator {{ background: {c['bg']}; width: 8px; height: 8px; }}
QMainWindow::separator:hover {{ background: {a}; }}
QToolBar {{ background: {c['bg']}; border: none; spacing: 3px; padding: 4px 8px; }}
QToolBar::separator {{ background: {c['border']}; width: 1px; margin: 8px 7px; }}
QToolBar QLabel {{ background: transparent; color: {c['mute']}; font-size: 8.5pt; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 3px; }}
QToolButton:hover {{ background: {c['raised']}; border-color: {c['border']}; }}
QToolButton:checked {{ background: {c['hl']}; border: 1px solid {c['border']}; }}
QToolButton:disabled {{ color: {c['mute']}; }}
QToolBar#main QToolButton {{ padding: 4px 8px; font-size: 8pt; color: {c['mute']}; }}
QToolBar#main QToolButton:hover {{ color: {c['text']}; }}
QToolBar#tools QToolButton {{ padding: 5px; border-radius: 10px; }}
QDockWidget {{ color: {c['mute']}; font-weight: 700; font-size: 8pt; }}
QDockWidget::title {{ background: {c['panel']}; padding: 9px 12px 7px 12px; text-align: left;
    border-left: 3px solid {a}; border-bottom: 1px solid {c['line']}; }}
QDockWidget > QWidget {{ border: none; }}
QDockWidget::close-button, QDockWidget::float-button {{ background: transparent; border: none; border-radius: 4px; }}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {{ background: {c['raised']}; }}
QTabWidget::pane {{ border: none; }}
QTabBar {{ background: {c['panel']}; qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {c['mute']}; padding: 5px 8px; border: 1px solid transparent;
    border-radius: 12px; margin: 4px 1px; }}
QTabBar::tab:hover {{ color: {c['text']}; background: {c['raised']}; }}
QTabBar::tab:selected {{ color: {a2}; background: {c['hl']}; border: 1px solid {c['border']}; font-weight: 600; }}
QPushButton {{ background: {c['button']}; border: 1px solid {c['border']}; border-radius: 9px; padding: 5px 12px; }}
QPushButton:hover {{ border-color: {a}; }}
QPushButton:pressed, QPushButton:checked {{ background: {c['hl']}; border-color: {a}; color: {a2}; }}
QPushButton:disabled {{ color: {c['dim']}; background: {c['panel']}; border-color: {c['line']}; }}
QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #ff6a1a, stop:1 #ff8a3d);
    color: {c['primary_fg']}; border: none; border-radius: 12px; font-weight: 800; min-height: 44px; }}
QPushButton#primary:hover {{ background: #ff8238; }}
QPushButton#primary:disabled {{ background: {c['raised']}; color: {c['dim']}; border: 1px solid {c['line']}; }}
QPushButton#danger {{ background: {c['danger_bg']}; color: {c['danger_fg']}; border: 1px solid {c['danger_bd']};
    border-radius: 12px; font-weight: 800; min-height: 44px; }}
QPushButton#danger:hover {{ background: {c['danger_bd']}; color: white; }}
QPushButton#danger:disabled {{ background: {c['panel']}; color: {c['dim']}; border: 1px solid {c['line']}; }}
QPushButton#warn {{ background: transparent; color: {c['text']}; border: 1px solid {c['border']};
    border-radius: 12px; font-weight: 700; min-height: 44px; }}
QPushButton#warn:checked {{ background: {c['hl']}; border-color: {a}; }}
QLabel#statePill {{ background: {c['pill_bg']}; color: {c['pill_fg']}; border: 1px solid {c['pill_bd']};
    border-radius: 11px; padding: 2px 12px; font-weight: 600; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QTableWidget, QListWidget, QTreeWidget {{
    background: {c['base']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 3px 7px;
    selection-background-color: {c['hl']}; selection-color: {c['text']}; }}
QSpinBox, QDoubleSpinBox {{ font-family: {MONO_STACK}; font-size: 8.5pt; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 1px solid {a};
    background: {c['focus_bg']}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {c['dim']};
    background: {c['panel']}; border-color: {c['line']}; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    border: none; background: transparent; width: 14px; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QTableWidget {{ gridline-color: transparent; border-radius: 10px; background: {c['base']}; }}
QHeaderView::section {{ background: {c['base']}; color: {c['mute']}; border: none;
    border-bottom: 1px solid {c['border']}; padding: 6px 4px; font-weight: 700; font-size: 8pt; }}
QStatusBar {{ background: {c['bg']}; color: {c['mute']}; border-top: 1px solid {c['line']}; }}
QStatusBar QLabel {{ background: transparent; font-family: {MONO_STACK}; font-size: 8.5pt; }}
QStatusBar QCheckBox {{ background: transparent; }}
QMenuBar {{ background: {c['bg']}; padding: 3px 6px; }}
QMenuBar::item {{ padding: 4px 10px; border-radius: 6px; background: transparent; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {c['hl']}; color: {a2}; }}
QMenu {{ background: {c['raised']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 5px; }}
QMenu::item {{ padding: 6px 24px; border-radius: 6px; }}
QToolButton#tile {{ background: {c['button']}; border: 1px solid {c['border']}; border-radius: 12px; padding: 6px 4px; font-weight: 700; }}
QToolButton#tile:hover {{ border-color: {a}; }}
QToolButton#tile:checked {{ background: {a}; color: {c['primary_fg']}; border-color: {a}; }}
QGroupBox {{ border: 1px solid {c['line']}; border-radius: 10px; margin-top: 12px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; color: {c['mute']}; }}
QGroupBox[flat="true"] {{ border: none; margin-top: 0; padding-top: 0; }}
QToolTip {{ background: {c['raised']}; color: {c['text']}; border: 1px solid {a}; border-radius: 8px; padding: 5px 8px; }}
QProgressBar {{ border: none; background: {c['line']}; border-radius: 3px; }}
QProgressBar::chunk {{ background: {a}; border-radius: 3px; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 2px; border: none; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 2px; border: none; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {c['border']}; min-height: 28px;
    min-width: 28px; border-radius: 3px; }}
QScrollBar::handle:hover {{ background: {a}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QRadioButton {{ background: transparent; }}
QRadioButton::indicator {{ width: 12px; height: 12px; border-radius: 7px; border: 1.5px solid {c['radio']};
    background: {c['base']}; }}
QRadioButton::indicator:checked {{ background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
    stop:0 {a2}, stop:0.45 {a}, stop:0.6 {c['base']}, stop:1 {c['base']}); border-color: {a}; }}
QRadioButton::indicator:hover {{ border-color: {a}; }}
QRadioButton::indicator:disabled {{ border-color: {c['dim']}; }}
"""


STYLE = _style(C)


def apply(app) -> None:
    """Fusion style with the colours of the look, once per program: restyling every window is slow."""
    if app.property("laserwerk_look"):
        return
    app.setProperty("laserwerk_look", True)
    try:
        from .glass import load_fonts
        load_fonts()
    except Exception:  # noqa: BLE001 - without the fonts the fallback stack is used
        pass
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, C["panel"]), (QPalette.WindowText, C["text"]), (QPalette.Base, C["base"]),
                      (QPalette.AlternateBase, C["bg"]), (QPalette.Text, C["text"]), (QPalette.Button, C["button"]),
                      (QPalette.ButtonText, C["text"]), (QPalette.Highlight, C["hl"]),
                      (QPalette.HighlightedText, C["text"]), (QPalette.ToolTipBase, C["base"]),
                      (QPalette.ToolTipText, C["text"]), (QPalette.PlaceholderText, C["mute"])):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(C["mute"]))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(C["mute"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(C["mute"]))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)


def set_icon(obj, name: str, fg: str | None = None) -> None:
    """Give an action or button an icon. fg: fixed line colour (for icons on coloured buttons), else the text colour."""
    obj.setIcon(icon(name, fg))


# ------------------------------------------------------------------- icons
def _canvas(size=32):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 32, size / 32)
    return pm, p


def _pen(color=None, w=2.0, style=Qt.SolidLine):
    pen = QPen(QColor(color or C["fg"]), w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setStyle(style)
    return pen


def _pts(*xy):
    return QPolygonF([QPointF(x, y) for x, y in xy])


def _clear(p, shape):
    """Punch a transparent hole (labels of the floppy, gap between two pages)."""
    p.save()
    p.setCompositionMode(QPainter.CompositionMode_Clear)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(0, 0, 0))
    shape()
    p.restore()


def _arrowhead(p, tip, angle, size=5.0, color=None):
    a = math.radians(angle)
    l = QPointF(tip[0] - size * math.cos(a - 0.5), tip[1] - size * math.sin(a - 0.5))
    r = QPointF(tip[0] - size * math.cos(a + 0.5), tip[1] - size * math.sin(a + 0.5))
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color or C["fg"]))
    p.drawPolygon(QPolygonF([QPointF(*tip), l, r]))
    p.restore()


def _magnifier(p, cx=13, cy=13, r=8):
    p.setPen(_pen(None, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.setPen(_pen(None, 4))
    p.drawLine(QPointF(cx + r * 0.72, cy + r * 0.72), QPointF(28, 28))


def _page(p, x0=7, y0=4, x1=25, y1=28, fold=6):
    p.drawPolygon(_pts((x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)))
    p.drawPolyline(_pts((x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)))


def _bars(p, rects):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(C["fg"]))
    for r in rects:
        p.drawRect(QRectF(*r))


def _icon_paint(name: str, p: QPainter):
    fg = C["fg"]
    p.setPen(_pen())
    p.setBrush(Qt.NoBrush)
    if name == "select":
        p.setBrush(QColor(fg))
        p.setPen(_pen(fg, 1.2))
        p.drawPolygon(_pts((8, 3), (8, 26), (13, 21), (17, 29), (20.5, 27.5), (16.5, 20), (23, 20)))
        _clear(p, lambda: p.drawPolygon(_pts((10, 8), (10, 21.5), (13.5, 18), (17.5, 26), (18.5, 25.5),
                                              (14.5, 18), (18.5, 18))))
    elif name == "nodes":
        p.setPen(_pen(None, 1.8))
        path = QPainterPath(QPointF(5, 25))
        path.cubicTo(9, 6, 23, 6, 27, 25)
        p.drawPath(path)
        p.setPen(_pen(BLUE, 1.6, Qt.DashLine))
        p.drawLine(QPointF(5, 25), QPointF(9, 7))
        p.drawLine(QPointF(27, 25), QPointF(23, 7))
        p.setPen(_pen(None, 1.2))
        p.setBrush(QColor(C["base"]))
        for x, y in ((5, 25), (27, 25)):
            p.drawRect(QRectF(x - 3, y - 3, 6, 6))
        p.setBrush(QColor(BLUE))
        for x, y in ((9, 7), (23, 7)):
            p.drawEllipse(QPointF(x, y), 2.4, 2.4)
    elif name == "line":            # pencil
        p.setPen(_pen(None, 1.6))
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((21, 4), (27, 10), (12, 25), (6, 19)))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(_pts((6, 19), (12, 25), (4, 28)))
        _clear(p, lambda: p.drawRect(QRectF(0, 0, 0, 0)))
        p.setPen(_pen(C["base"], 1.2))
        p.drawLine(QPointF(9, 20), QPointF(22, 7))
    elif name == "rect":
        p.setPen(_pen(None, 2.6))
        p.drawRect(QRectF(5, 6, 22, 20))
    elif name == "polygon":
        p.setPen(_pen(None, 2.4))
        pts = [(16 + 12 * math.cos(math.radians(-90 + 72 * i)), 17 + 12 * math.sin(math.radians(-90 + 72 * i)))
               for i in range(5)]
        p.drawPolygon(_pts(*pts))
    elif name == "ellipse":
        p.setPen(_pen(None, 2.4))
        p.drawEllipse(QRectF(4, 7, 24, 18))
    elif name == "text":
        f = QFont("Arial", 22, QFont.Black)
        p.setFont(f)
        p.setPen(_pen())
        p.drawText(QRectF(0, 0, 32, 31), Qt.AlignCenter, "A")
    elif name == "position":       # map pin
        path = QPainterPath(QPointF(16, 30))
        path.cubicTo(10, 21, 6, 17, 6, 12)
        path.arcTo(QRectF(6, 2, 20, 20), 180, -180)
        path.cubicTo(26, 17, 22, 21, 16, 30)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawPath(path)
        _clear(p, lambda: p.drawEllipse(QPointF(16, 12), 4, 4))
    elif name == "z_ref":           # the pin of the head touches the plate, the arrow is the height it finds
        p.setPen(_pen(None, 2.4))
        p.drawLine(QPointF(3, 28), QPointF(29, 28))
        p.setPen(_pen(None, 2))
        p.drawRoundedRect(QRectF(14, 3, 13, 10), 2, 2)
        p.drawLine(QPointF(20.5, 13), QPointF(20.5, 21))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(BLUE))
        p.drawEllipse(QPointF(20.5, 23.6), 2.9, 2.9)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(BLUE, 2.2))
        p.drawLine(QPointF(7, 5), QPointF(7, 23))
        p.drawPolyline(_pts((3.5, 8.5), (7, 5), (10.5, 8.5)))
        p.drawPolyline(_pts((3.5, 19.5), (7, 23), (10.5, 19.5)))
    elif name == "measure":         # ruler
        p.save()
        p.translate(16, 16)
        p.rotate(-40)
        p.setPen(_pen(None, 1.8))
        p.drawRect(QRectF(-14, -4.5, 28, 9))
        for i in range(-11, 12, 3):
            p.drawLine(QPointF(i, -4.5), QPointF(i, -1 if i % 2 else 0.5))
        p.restore()
    elif name == "trim":            # scissors over a line
        p.setPen(_pen(None, 2))
        p.drawEllipse(QPointF(9, 24), 3.6, 3.6)
        p.drawEllipse(QPointF(23, 24), 3.6, 3.6)
        p.drawLine(QPointF(11.5, 21), QPointF(22, 5))
        p.drawLine(QPointF(20.5, 21), QPointF(10, 5))
        p.setPen(_pen(RED, 1.6, Qt.DashLine))
        p.drawLine(QPointF(2, 14), QPointF(30, 14))
    elif name == "tabs":            # a round cut with two small bridges that keep the part in place
        p.setPen(_pen(None, 2.4))
        r = QRectF(6, 6, 20, 20)
        p.drawArc(r, 24 * 16, 132 * 16)       # upper arc (gaps left and right stay uncut)
        p.drawArc(r, 204 * 16, 132 * 16)      # lower arc
        p.setPen(_pen(RED, 3.0))              # the bridges: the uncut piece of material in each gap
        p.drawLine(QPointF(26, 12.2), QPointF(26, 19.8))
        p.drawLine(QPointF(6, 12.2), QPointF(6, 19.8))
    elif name == "fillet":
        p.setPen(_pen(None, 2.4))
        path = QPainterPath(QPointF(5, 27))
        path.lineTo(5, 15)
        path.quadTo(5, 5, 15, 5)
        path.lineTo(27, 5)
        p.drawPath(path)
        p.setPen(_pen(BLUE, 1.4, Qt.DashLine))
        p.drawPolyline(_pts((5, 15), (5, 5), (15, 5)))
    elif name == "pan":
        p.setPen(_pen(None, 2.6))
        p.drawLine(QPointF(16, 6), QPointF(16, 26))
        p.drawLine(QPointF(6, 16), QPointF(26, 16))
        for tip, ang in (((16, 2), -90), ((16, 30), 90), ((2, 16), 180), ((30, 16), 0)):
            _arrowhead(p, tip, ang, 7)
    elif name in ("zoom_in", "zoom_out", "zoom_sel", "zoom_page"):
        if name == "zoom_page":
            p.setPen(_pen(None, 1.6, Qt.DashLine))
            p.drawRect(QRectF(2, 2, 28, 28))
            p.save()
            p.translate(5, 5)
            p.scale(0.72, 0.72)
            _magnifier(p)
            p.restore()
        else:
            _magnifier(p)
            p.setPen(_pen(None, 2))
            if name == "zoom_in":
                p.drawLine(QPointF(9, 13), QPointF(17, 13))
                p.drawLine(QPointF(13, 9), QPointF(13, 17))
            elif name == "zoom_out":
                p.drawLine(QPointF(9, 13), QPointF(17, 13))
            else:
                p.setPen(_pen(None, 1.5))
                p.drawRect(QRectF(9.5, 9.5, 7, 7))
    elif name == "new":
        p.setPen(_pen(None, 1.8))
        _page(p, 6, 3, 23, 28)
        p.setPen(_pen(GREEN, 2.6))
        p.drawLine(QPointF(19, 24), QPointF(29, 24))
        p.drawLine(QPointF(24, 19), QPointF(24, 29))
    elif name == "open":
        p.setPen(_pen(None, 1.8))
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((3, 7), (11, 7), (13, 10), (25, 10), (25, 14), (3, 14)))
        p.setBrush(QColor(YELLOW))
        p.drawPolygon(_pts((3, 26), (8, 14), (30, 14), (25, 26)))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(3, 7), QPointF(3, 26))
    elif name == "save":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((4, 4), (24, 4), (28, 8), (28, 28), (4, 28)))
        _clear(p, lambda: (p.drawRect(QRectF(9, 4, 12, 8)), p.drawRect(QRectF(8, 16, 16, 9))))
        p.setBrush(QColor(fg))
        p.drawRect(QRectF(16, 5.5, 3, 5))
    elif name == "import":
        p.setPen(_pen(None, 1.8))
        _page(p, 10, 3, 27, 28)
        p.setPen(_pen(BLUE, 2.6))
        p.drawLine(QPointF(2, 18), QPointF(16, 18))
        _arrowhead(p, (20, 18), 0, 8, BLUE)
    elif name == "export":
        p.setPen(_pen(None, 1.8))
        _page(p, 4, 3, 21, 28)
        p.setPen(_pen(BLUE, 2.6))
        p.drawLine(QPointF(12, 18), QPointF(25, 18))
        _arrowhead(p, (30, 18), 0, 8, BLUE)
    elif name in ("undo", "redo"):
        if name == "redo":
            p.translate(32, 0)
            p.scale(-1, 1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawEllipse(QPointF(16, 16), 14, 14)
        p.setPen(_pen(C["base"], 2.6))
        path = QPainterPath(QPointF(22.5, 22))
        path.cubicTo(26, 14, 18, 7, 11, 12.5)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        _arrowhead(p, (8, 15), 150, 8, C["base"])
    elif name == "cut":
        p.setPen(_pen(None, 2))
        p.drawEllipse(QPointF(10, 24), 4, 4)
        p.drawEllipse(QPointF(22, 24), 4, 4)
        p.drawLine(QPointF(12.5, 20.5), QPointF(22, 3))
        p.drawLine(QPointF(19.5, 20.5), QPointF(10, 3))
    elif name == "copy":
        p.setPen(_pen(None, 1.8))
        p.drawRect(QRectF(11, 3, 16, 20))
        _clear(p, lambda: p.drawRect(QRectF(3, 8, 18, 22)))
        p.drawRect(QRectF(5, 9, 15, 20))
        for y in (15, 19, 23):
            p.drawLine(QPointF(8, y), QPointF(17, y))
    elif name == "paste":
        p.setPen(_pen(None, 2))
        p.drawRoundedRect(QRectF(5, 6, 19, 23), 2, 2)
        p.setBrush(QColor(fg))
        p.drawRoundedRect(QRectF(10, 3, 9, 6), 1.5, 1.5)
        p.setBrush(QColor(C["base"]))
        p.setPen(_pen(None, 1.6))
        p.drawRect(QRectF(15, 13, 13, 16))
        for y in (18, 22, 26):
            p.drawLine(QPointF(18, y), QPointF(25, y))
    elif name in ("delete", "trash"):
        p.setPen(_pen(None, 2))
        p.drawLine(QPointF(5, 8), QPointF(27, 8))
        p.drawPolyline(_pts((12, 8), (12, 4), (20, 4), (20, 8)))
        p.drawPolygon(_pts((8, 8), (10, 29), (22, 29), (24, 8)))
        p.setPen(_pen(None, 1.6))
        for x in (13, 16, 19):
            p.drawLine(QPointF(x, 12), QPointF(x, 25))
    elif name == "camera":
        p.setPen(_pen(None, 1.8))
        p.drawRoundedRect(QRectF(3, 9, 26, 18), 3, 3)
        p.drawRect(QRectF(11, 5, 10, 4))
        p.setPen(_pen(BLUE, 2))
        p.drawEllipse(QPointF(16, 18), 5, 5)
    elif name == "camera_live":
        p.setPen(_pen(None, 1.8))
        p.drawRoundedRect(QRectF(2, 9, 20, 16), 3, 3)
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((22, 14), (30, 9), (30, 25), (22, 20)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(RED))
        p.drawEllipse(QPointF(8, 14), 2.4, 2.4)
    elif name == "trace":
        p.setPen(Qt.NoPen)
        for i in range(4):
            for j in range(4):
                if (i + j) % 2 == 0:
                    p.setBrush(QColor(C["mute"]))
                    p.drawRect(QRectF(3 + 6 * i, 6 + 6 * j, 6, 6))
        p.setPen(_pen(BLUE, 2.2))
        path = QPainterPath(QPointF(4, 28))
        path.cubicTo(10, 2, 20, 30, 29, 5)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    elif name == "preview":         # monitor
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawRoundedRect(QRectF(2, 4, 28, 19), 1.5, 1.5)
        _clear(p, lambda: p.drawRect(QRectF(4.5, 6.5, 23, 14)))
        p.setBrush(QColor(fg))
        p.drawRect(QRectF(14, 23, 4, 4))
        p.drawRect(QRectF(9, 27, 14, 2.5))
        p.setPen(_pen(RED, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(_pts((7, 17), (12, 10), (17, 15), (24, 9)))
    elif name == "settings":        # two gears
        _gear(p, 12, 13, 9, 8, fg)
        _gear(p, 24, 23, 6, 7, fg)
    elif name == "device":          # wrench and screwdriver
        p.setPen(_pen(None, 4.2))
        p.drawLine(QPointF(7, 26), QPointF(19, 13))
        p.setPen(_pen(None, 2.2))
        p.drawEllipse(QPointF(22, 9), 6, 6)
        _clear(p, lambda: p.drawPolygon(_pts((22, 9), (30, 1), (32, 7))))
        p.setPen(_pen(None, 2.6))
        p.drawLine(QPointF(7, 6), QPointF(24, 26))
        p.setPen(_pen(None, 5))
        p.drawLine(QPointF(21, 22.5), QPointF(26.5, 29))
    elif name in ("group", "ungroup"):
        if name == "group":
            p.setPen(_pen(BLUE, 1.4, Qt.DashLine))
            p.drawRect(QRectF(2, 2, 28, 28))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        if name == "group":
            p.drawRect(QRectF(6, 7, 10, 10))
            p.drawEllipse(QPointF(20, 20), 6.5, 6.5)
        else:
            p.drawRect(QRectF(3, 4, 10, 10))
            p.drawEllipse(QPointF(23, 23), 6.5, 6.5)
            p.setPen(_pen(None, 1.5))
            p.drawLine(QPointF(14, 18), QPointF(18, 14))
    elif name in ("flip_h", "flip_v"):
        if name == "flip_v":
            p.translate(32, 0)
            p.rotate(90)
        p.setPen(_pen(BLUE, 1.4, Qt.DashLine))
        p.drawLine(QPointF(16, 2), QPointF(16, 30))
        p.setPen(_pen(None, 1.6))
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((13, 7), (13, 26), (3, 26)))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(_pts((19, 7), (19, 26), (29, 26)))
    elif name == "mirror":
        p.setPen(_pen(BLUE, 1.4, Qt.DashLine))
        p.drawLine(QPointF(4, 28), QPointF(28, 4))
        p.setPen(_pen(None, 1.6))
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((3, 4), (14, 4), (3, 15)))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(_pts((29, 28), (18, 28), (29, 17)))
    elif name == "laser_to_sel":
        p.setPen(_pen(None, 1.4, Qt.DashLine))
        p.drawRect(QRectF(3, 3, 26, 26))
        p.setPen(_pen(RED, 2))
        p.drawEllipse(QPointF(16, 16), 6, 6)
        for a, b in (((16, 6), (16, 11)), ((16, 21), (16, 26)), ((6, 16), (11, 16)), ((21, 16), (26, 16))):
            p.drawLine(QPointF(*a), QPointF(*b))
    elif name.startswith("align_") or name.startswith("dist_") or name.startswith("same_"):
        _align_icon(p, name)
    elif name == "offset":
        p.setPen(_pen(None, 2))
        p.drawRoundedRect(QRectF(10, 9, 12, 14), 4, 4)
        p.drawRoundedRect(QRectF(5, 4, 22, 24), 8, 8)
        p.setPen(_pen(None, 1.2))
        p.drawRoundedRect(QRectF(2, 1, 28, 30), 11, 11)
    elif name == "grid_array":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        for i in range(3):
            for j in range(3):
                p.drawRect(QRectF(4 + 9 * i, 4 + 9 * j, 6.5, 6.5))
    elif name == "circ_array":
        p.setPen(_pen(None, 1.6))
        for k in range(8):
            a = math.radians(45 * k)
            p.drawRect(QRectF(16 + 10.5 * math.cos(a) - 3, 16 + 10.5 * math.sin(a) - 3, 6, 6))
    elif name == "startpoint":
        p.setPen(_pen(None, 2.2))
        pts = [(16 + 11 * math.cos(math.radians(-90 + 72 * i)), 18 + 11 * math.sin(math.radians(-90 + 72 * i)))
               for i in range(5)]
        p.drawPolygon(_pts(*pts))
        p.setPen(_pen(RED, 2.2))
        p.drawLine(QPointF(9, 4), QPointF(14, 6))
        _arrowhead(p, (19, 7.5), 15, 7, RED)
    elif name in ("weld", "union", "subtract", "intersect"):
        a, b = QPainterPath(), QPainterPath()
        a.addRect(QRectF(3, 3, 17, 17))
        b.addEllipse(QRectF(11, 11, 18, 18))
        res = {"weld": a.united(b), "union": a.united(b), "subtract": a.subtracted(b),
               "intersect": a.intersected(b)}[name]
        p.setPen(_pen(None, 1.0, Qt.DotLine))
        p.drawPath(a)
        p.drawPath(b)
        p.setPen(_pen(None, 2) if name != "weld" else _pen(BLUE, 2.2))
        p.setBrush(QColor(C["mute"]) if name != "weld" else Qt.NoBrush)
        p.drawPath(res)
    elif name == "cut_shapes":
        p.setPen(_pen(None, 2))
        p.drawRect(QRectF(3, 3, 19, 19))
        p.setPen(_pen(RED, 2))
        p.drawEllipse(QRectF(12, 12, 17, 17))
    elif name == "break_apart":
        p.setPen(_pen(None, 2))
        p.drawRect(QRectF(3, 3, 11, 11))
        p.drawEllipse(QRectF(17, 17, 12, 12))
        p.setPen(_pen(RED, 1.4, Qt.DashLine))
        p.drawLine(QPointF(4, 28), QPointF(28, 4))
    elif name == "start":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((8, 5), (27, 16), (8, 27)))
    elif name == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawRect(QRectF(8, 6, 6, 20))
        p.drawRect(QRectF(18, 6, 6, 20))
    elif name == "stop":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawRect(QRectF(6, 6, 20, 20))
    elif name == "frame":
        p.setPen(_pen(None, 2.4))
        for x, y, dx, dy in ((4, 4, 1, 1), (28, 4, -1, 1), (4, 28, 1, -1), (28, 28, -1, -1)):
            p.drawPolyline(_pts((x + 7 * dx, y), (x, y), (x, y + 7 * dy)))
    elif name == "frame_hull":
        p.setPen(_pen(None, 2.4, Qt.DashLine))
        p.drawEllipse(QPointF(16, 16), 11, 11)
    elif name == "run_gcode":
        p.setPen(_pen(None, 1.8))
        _page(p, 4, 3, 21, 28)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(GREEN))
        p.drawPolygon(_pts((17, 14), (30, 22), (17, 30)))
    elif name == "home":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts((3, 16), (16, 4), (29, 16), (25, 16), (25, 28), (7, 28), (7, 16)))
        _clear(p, lambda: p.drawRect(QRectF(13, 19, 6, 9)))
    elif name == "origin":
        p.setPen(_pen(None, 2))
        p.drawLine(QPointF(6, 26), QPointF(29, 26))
        p.drawLine(QPointF(6, 26), QPointF(6, 3))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(RED))
        p.drawEllipse(QPointF(6, 26), 3.5, 3.5)
    elif name == "last_pos":
        p.setPen(_pen(RED, 2))
        p.drawLine(QPointF(16, 3), QPointF(16, 29))
        p.drawLine(QPointF(3, 16), QPointF(29, 16))
        p.setBrush(QColor(RED))
        p.drawEllipse(QPointF(16, 16), 3, 3)
    elif name == "send":
        p.setPen(_pen(GREEN, 2))
        p.drawLine(QPointF(5, 16), QPointF(24, 16))
        p.drawPolyline(_pts((18, 10), (25, 16), (18, 22)))
    elif name == "connect":
        p.setPen(_pen(GREEN, 2))
        p.drawLine(QPointF(4, 16), QPointF(12, 16))
        p.drawLine(QPointF(20, 16), QPointF(28, 16))
        p.drawRect(QRectF(12, 10, 8, 12))
    elif name == "macro":
        p.setPen(_pen(YELLOW, 2))
        p.drawPolyline(_pts((6, 10), (12, 16), (6, 22)))
        p.drawLine(QPointF(15, 23), QPointF(26, 23))
    elif name == "lock":
        p.setPen(_pen(None, 2.6))
        p.drawArc(QRectF(9, 3, 14, 16), 0, 180 * 16)
        p.drawLine(QPointF(9, 11), QPointF(9, 15))
        p.drawLine(QPointF(23, 11), QPointF(23, 15))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawRoundedRect(QRectF(6, 14, 20, 15), 2, 2)
    elif name == "unlock":
        p.setPen(_pen(None, 2.6))
        p.drawArc(QRectF(15, 3, 14, 16), 0, 180 * 16)
        p.drawLine(QPointF(29, 11), QPointF(29, 14))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawRoundedRect(QRectF(3, 14, 20, 15), 2, 2)
    elif name.startswith("arrow-"):
        d = name[6:]
        pts = {"up": [(16, 7), (6, 21), (26, 21)], "down": [(16, 25), (6, 11), (26, 11)],
               "left": [(6, 16), (20, 6), (20, 26)], "right": [(26, 16), (12, 6), (12, 26)]}[d]
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fg))
        p.drawPolygon(_pts(*pts))
    elif name == "optimize":
        p.setPen(_pen(None, 1.8))
        p.drawEllipse(QPointF(7, 24), 3, 3)
        p.drawEllipse(QPointF(25, 8), 3, 3)
        p.setPen(_pen(GREEN, 2, Qt.DashLine))
        path = QPainterPath(QPointF(9, 21))
        path.cubicTo(14, 8, 18, 26, 23, 11)
        p.drawPath(path)
    else:
        p.drawText(QRectF(0, 0, 32, 32), Qt.AlignCenter, name[:2])


def _gear(p, cx, cy, r, teeth, color):
    path = QPainterPath()
    n = teeth * 2
    for i in range(n * 2 + 1):
        a = 2 * math.pi * i / (n * 2)
        rr = r * (1.0 if (i // 2) % 2 == 0 else 0.72)
        pt = QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(path)
    _clear(p, lambda: p.drawEllipse(QPointF(cx, cy), r * 0.32, r * 0.32))


def _align_icon(p, name):
    """Align / distribute / same size: bars against a guide line, drawn for 'left' and
    turned for the other sides."""
    rot = {"align_left": 0, "align_top": 90, "align_right": 180, "align_bottom": 270,
           "align_hcenter": 0, "align_vcenter": 90, "dist_h": 0, "dist_v": 90, "dist_hspace": 0,
           "dist_vspace": 90, "same_w": 0, "same_h": 90}.get(name, 0)
    p.save()
    p.translate(16, 16)
    p.rotate(rot)
    p.translate(-16, -16)
    if name in ("align_left", "align_right", "align_top", "align_bottom"):
        p.setPen(_pen(BLUE, 2.2))
        p.drawLine(QPointF(4, 3), QPointF(4, 29))
        _bars(p, [(7, 7, 20, 6), (7, 18, 12, 6)])
    elif name in ("align_hcenter", "align_vcenter"):
        _bars(p, [(6, 6, 20, 6), (10, 19, 12, 6)])
        p.setPen(_pen(BLUE, 2.2))
        p.drawLine(QPointF(16, 2), QPointF(16, 30))
    elif name == "align_centers":
        _bars(p, [(5, 9, 22, 14)])
        _clear(p, lambda: p.drawRect(QRectF(10, 12, 12, 8)))
        p.setPen(_pen(BLUE, 1.8))
        p.drawLine(QPointF(16, 2), QPointF(16, 30))
        p.drawLine(QPointF(2, 16), QPointF(30, 16))
    elif name in ("dist_h", "dist_v"):
        _bars(p, [(4, 6, 5, 20), (13.5, 10, 5, 12), (23, 4, 5, 24)])
        p.setPen(_pen(BLUE, 1.4, Qt.DashLine))
        p.drawLine(QPointF(2, 16), QPointF(30, 16))
    elif name in ("dist_hspace", "dist_vspace"):
        _bars(p, [(3, 6, 6, 20), (13, 6, 6, 20), (23, 6, 6, 20)])
        p.setPen(_pen(BLUE, 1.6))
        for x in (9, 19):
            p.drawLine(QPointF(x + 1, 28), QPointF(x + 3, 28))
    elif name in ("same_w", "same_h"):
        p.setPen(_pen(None, 1.8))
        p.drawRect(QRectF(5, 4, 22, 7))
        p.drawRect(QRectF(5, 15, 22, 13))
        p.setPen(_pen(BLUE, 1.6))
        p.drawLine(QPointF(7, 21.5), QPointF(25, 21.5))
        _arrowhead(p, (5.5, 21.5), 180, 5, BLUE)
        _arrowhead(p, (26.5, 21.5), 0, 5, BLUE)
    p.restore()


def icon(name: str, fg: str | None = None) -> QIcon:
    pm, p = _canvas(64)
    if fg:
        saved = C["fg"]
        C["fg"] = fg
    try:
        _icon_paint(name, p)
    finally:
        if fg:
            C["fg"] = saved
    p.end()
    return QIcon(pm)


def swatch(color: str, label: str = "", size=(28, 20)) -> QIcon:
    w, h = size
    pm = QPixmap(w, h)
    pm.fill(QColor(color))
    if label:
        p = QPainter(pm)
        c = QColor(color)
        p.setPen(QColor("#000" if c.lightness() > 140 else "#fff"))
        f = QFont()
        f.setPointSize(7)
        p.setFont(f)
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, label)
        p.end()
    return QIcon(pm)


# ------------------------------------------------------------- toggle switch
def paint_switch(p: QPainter, rect: QRectF, on: bool, enabled: bool = True, off_color: str | None = None):
    """A small pill switch: green with the knob right when on, grey (or off_color) when off."""
    h = rect.height()
    track = QColor(C.get("accent", GREEN) if on else (off_color or "#8c8c8c"))
    if not enabled:
        track = QColor("#555555")
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(track.darker(130), 1))
    p.setBrush(track)
    p.drawRoundedRect(rect, h / 2, h / 2)
    knob = h - 4
    x = rect.right() - knob - 2 if on else rect.left() + 2
    p.setPen(QPen(QColor("#5a5a5a"), 0.8))
    p.setBrush(QColor("#ffffff") if enabled else QColor("#dddddd"))
    p.drawEllipse(QRectF(x, rect.top() + 2, knob, knob))
    p.restore()


class ToggleSwitch(QCheckBox):
    """A check box drawn as a small switch with its text beside it (same API as QCheckBox)."""
    TRACK = QSize(24, 13)

    def sizeHint(self):
        fm = self.fontMetrics()
        w = self.TRACK.width() + 6 + (fm.horizontalAdvance(self.text()) if self.text() else 0)
        return QSize(w + 2, max(self.TRACK.height() + 4, fm.height() + 2))

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, ev):
        p = QPainter(self)
        th = self.TRACK.height()
        r = QRectF(1, (self.height() - th) / 2, self.TRACK.width(), th)
        paint_switch(p, r, self.isChecked(), self.isEnabled(), getattr(self, "off_color", None))
        if self.text():
            p.setPen(self.palette().color(QPalette.Active if self.isEnabled() else QPalette.Disabled,
                                          QPalette.WindowText))
            p.drawText(QRectF(r.right() + 6, 0, self.width() - r.right() - 6, self.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.end()
