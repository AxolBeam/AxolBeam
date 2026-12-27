"""Official artwork, sized in logical pixels and rendered at the screen's native resolution."""
from importlib.resources import files
import sys

from PySide6.QtCore import QEvent, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QSizePolicy, QWidget


ASSETS = files("laserwerk").joinpath("branding")


def windows_identity():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Laserwerk.Desktop")


def application_icon():
    return QIcon(str(ASSETS.joinpath("laserwerk.ico")))


def artwork(name):
    return QSvgRenderer(ASSETS.joinpath(f"axolbeam-{name}.svg").read_bytes())


class Logo(QWidget):
    def __init__(self, height, name="maskottchen"):
        super().__init__()
        self.art = artwork(name)
        self.setAccessibleName("AxolBeam")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMaximumHeight(height)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def sizeHint(self):
        return QSize(0, self.maximumHeight())

    def paintEvent(self, event):
        area = QRectF(self.contentsRect())
        if area.isEmpty():
            return
        size = QSizeF(self.art.defaultSize()).scaled(area.size(), Qt.KeepAspectRatio)
        target = QRectF(0, 0, size.width(), size.height())
        target.moveCenter(area.center())
        with QPainter(self) as painter:
            self.art.render(painter, target)


class MenuLogo(Logo):
    """Separate compact header above the menu actions. Keep the native window controls."""
    def __init__(self, bar, status):
        super().__init__(46, "kopf")
        self.setParent(bar)
        self.word = artwork("schriftzug")
        self.setFixedSize(94, 46)
        self.move(10, 4)
        self.status = status
        status.setParent(bar)
        bar.installEventFilter(self)
        status.installEventFilter(self)
        bar.setStyleSheet("QMenuBar { padding: 51px 6px 2px 6px; } QMenuBar::item { padding: 4px 10px; }")
        self.show()
        self.place()

    def place(self):
        bar = self.parentWidget()
        self.status.move(max(116, bar.width() - self.status.width() - 6), 9)
        bar.setFixedHeight(74 + bar.fontMetrics().height())

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Resize, QEvent.Show, QEvent.FontChange):
            self.place()
        return False

    def paintEvent(self, event):
        with QPainter(self) as painter:
            for art, box in ((self.art, QRectF(0, 0, self.width(), 30)),
                             (self.word, QRectF(0, 33, self.width(), 12))):
                size = QSizeF(art.defaultSize()).scaled(box.size(), Qt.KeepAspectRatio)
                rect = QRectF(0, 0, size.width(), size.height())
                rect.moveCenter(box.center())
                art.render(painter, rect)
