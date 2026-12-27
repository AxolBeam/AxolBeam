"""Fenstergroessen an den Bildschirm anpassen (gemeinsame Hilfe fuer Dialoge und Assistenten)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QStackedWidget


def available_rect(widget=None) -> QRect | None:
    """Freier Bereich (ohne Taskleiste) des Bildschirms, auf dem das Fenster (oder sein Elternfenster) liegt."""
    scr = None
    try:
        if widget is not None:
            scr = widget.screen()
            par = widget.parentWidget() if hasattr(widget, "parentWidget") else None
            if par is not None and par.window() is not None and par.window().isVisible():
                scr = par.window().screen()
    except Exception:  # noqa: BLE001
        scr = None
    scr = scr or QGuiApplication.primaryScreen()
    return scr.availableGeometry() if scr is not None else None


def fit_size(w: int, h: int, avail: QRect | None, margin_w: int = 16, frame_h: int = 48) -> tuple[int, int]:
    """Gewuenschte Groesse, nie groesser als der freie Bildschirmbereich (Titelleiste und Rahmen eingerechnet)."""
    if avail is not None and avail.width() > 0 and avail.height() > 0:
        w = min(w, max(320, avail.width() - margin_w))
        h = min(h, max(240, avail.height() - frame_h))
    return int(w), int(h)


def fit_resize(win, w: int, h: int) -> None:
    """Ersatz fuer win.resize(w, h): passt die Groesse an den Bildschirm an und merkt die Obergrenze,
    damit auch spaeter nichts ueber den Rand wachsen muss."""
    avail = available_rect(win)
    fw, fh = fit_size(w, h, avail)
    win.resize(fw, fh)
    if avail is not None:
        mw, mh = win.minimumWidth(), win.minimumHeight()
        if mw > fw or mh > fh:
            win.setMinimumSize(min(mw, fw), min(mh, fh))


def clamp_into(win, avail: QRect | None = None) -> None:
    """Fenster ganz in den freien Bildschirmbereich schieben (Groesse begrenzen, Position korrigieren)."""
    avail = avail or available_rect(win)
    if avail is None:
        return
    w = min(win.width(), avail.width())
    h = min(win.height(), avail.height())
    if (w, h) != (win.width(), win.height()):
        win.resize(w, h)
    x = min(max(win.x(), avail.left()), avail.right() - w + 1)
    y = min(max(win.y(), avail.top()), avail.bottom() - h + 1)
    win.move(QPoint(x, y))


def center_over(win, host, avail: QRect | None = None) -> None:
    """Fenster mittig ueber das Hauptfenster setzen und in den Bildschirm schieben."""
    avail = avail or available_rect(host or win)
    if host is not None and host.isVisible():
        g = host.frameGeometry()
        x = g.center().x() - win.width() // 2
        y = g.center().y() - win.height() // 2
    elif avail is not None:
        x = avail.center().x() - win.width() // 2
        y = avail.center().y() - win.height() // 2
    else:
        return
    win.move(QPoint(x, y))
    clamp_into(win, avail)

class PageStack(QStackedWidget):
    ""

    def hasHeightForWidth(self) -> bool:
        w = self.currentWidget()
        return bool(w is not None and w.hasHeightForWidth())

    def heightForWidth(self, width: int) -> int:
        """The least height the page needs at this width, not its preferred one: the scroll area takes this as the
        page height, and the pictures may shrink in a small window instead of making the page scroll (B15)."""
        w = self.currentWidget()
        if w is None:
            return -1
        lay = w.layout()
        if lay is not None and lay.hasHeightForWidth():
            return lay.minimumHeightForWidth(width)
        return w.heightForWidth(width)

    def sizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.minimumSizeHint() if w is not None else super().minimumSizeHint()


def wizard_body(layout, stack=None):
    """Keep bottom navigation outside the scrolling content on short screens."""
    from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidgetResizable(True)

    class _Fit(QWidget):
        ""

        def heightForWidth(self, width):
            lay = self.layout()
            if lay is not None and lay.hasHeightForWidth():
                height = lay.minimumHeightForWidth(width)
                # Inside another layout Qt asks QStackedLayout directly, bypassing
                # PageStack.heightForWidth. Keep headers and notes, replace only that item.
                if isinstance(stack, PageStack) and lay.indexOf(stack) >= 0 and stack.hasHeightForWidth():
                    all_pages = stack.layout().minimumHeightForWidth(width)
                    current = stack.heightForWidth(width)
                    if 0 <= current < all_pages:
                        height = max(lay.minimumSize().height(), height - all_pages + current)
                return height
            return super().heightForWidth(width)
    content = _Fit()
    body = QVBoxLayout(content)
    body.setContentsMargins(0, 0, 0, 0)
    scroll.setWidget(content)
    layout.addWidget(scroll, 1)
    if stack is not None:
        def fit_page(_):
            stack.updateGeometry()
            scroll.setWidgetResizable(True)
            scroll.verticalScrollBar().setValue(0)
        stack.currentChanged.connect(fit_page)
    return body
