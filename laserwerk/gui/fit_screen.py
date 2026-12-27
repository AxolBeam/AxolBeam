"""A window that never grows beyond the screen: its STOP and its buttons stay in sight, the rest rolls."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

LEAST = 48          # px, what a part that rolls keeps at least
FRAME = 40          # px, title bar and border, as long as the window is not shown and nobody knows


class Roll(QScrollArea):
    """Holds what may roll. As high as its contents, unless fit_on_screen() finds no room for that."""

    def __init__(self, content: QWidget, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setObjectName("roll")
        self.setStyleSheet("QScrollArea#roll, QWidget#rollview { background: transparent; border: none; }")
        self.viewport().setObjectName("rollview")
        content.setAutoFillBackground(False)
        self.setWidget(content)
        content.setAutoFillBackground(False)            # setWidget() switches it on
        self._given = 0
        content.installEventFilter(self)

    def wanted(self) -> int:
        """The height of the contents at the width they get in this window."""
        w, p = self.window().width(), self.parentWidget()
        while p is not None:
            if p.layout() is not None:
                m = p.layout().contentsMargins()
                w -= m.left() + m.right()
            if p.isWindow():
                break
            p = p.parentWidget()
        c = self.widget()
        lay = c.layout()
        if lay is None:
            return c.heightForWidth(w) if c.hasHeightForWidth() else c.sizeHint().height()
        lay.activate()
        return lay.totalHeightForWidth(w) if lay.hasHeightForWidth() else lay.totalSizeHint().height()

    def eventFilter(self, o, e):  # noqa: N802
        if e.type() == QEvent.LayoutRequest and self.isVisible():
            QTimer.singleShot(0, self, self._grown)
        return super().eventFilter(o, e)

    def _grown(self) -> None:
        if self.isVisible() and self.wanted() != self._given:
            fit_on_screen(self.window())


def _free(win) -> QRect:
    return (win.screen() or QGuiApplication.primaryScreen()).availableGeometry()


def fit_on_screen(win: QWidget) -> None:
    """The height its contents need, at most that of the screen, and moved up when it would hang out below."""
    lay = win.layout()
    if lay is None:
        return
    rolls = [r for r in win.findChildren(Roll) if r.isVisibleTo(win)]
    for r in rolls:
        r._given = r.wanted()
        r.setFixedHeight(r._given)

    def need() -> int:
        lay.activate()
        return lay.totalHeightForWidth(win.width()) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
    free = _free(win)
    frame = win.frameGeometry().height() - win.height() if win.isVisible() else FRAME
    room = free.height() - frame
    for r in rolls:
        over = need() - room
        if over > 0:
            r.setFixedHeight(max(min(LEAST, r._given), r._given - over))
    win.resize(win.width(), min(need(), room))
    if win.isVisible():
        g = win.frameGeometry()
        x = max(free.left(), min(g.left(), free.right() + 1 - g.width()))
        y = max(free.top(), min(g.top(), free.bottom() + 1 - g.height()))
        if (x, y) != (g.left(), g.top()):
            win.move(x, y)
