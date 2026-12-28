"""Widgets of the glass look: collapsible cards, the foot bar with the round plasma start button, layer chips."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QFont, QIcon, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QToolBar, QVBoxLayout, QWidget)

from ..core.usersettings import settings
from .press import start_or_end
from .texts import bind, on_change


def _tr(en: str, de: str) -> str:
    from . import i18n_de
    return en if i18n_de.LANGUAGE == "en" else de


def _undock_icon() -> QIcon:
    """Arrow out of a frame: take the card out as its own window (the cross of that window puts it back)."""
    from . import glas_icons as gi
    return gi.icon("loesen")


def _grip_icon(open_: bool = True, grip: bool = True) -> QIcon:
    from . import glas_icons as gi
    return gi.head_icon(open_, grip=grip)


def _pin_icon_old(on: bool) -> QIcon:
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    col = QColor(79, 209, 255) if on else QColor(150, 172, 205, 150)
    p.setPen(QPen(col, 2.4, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(col if on else Qt.NoBrush)
    p.translate(16, 16)
    p.rotate(35)
    p.drawRoundedRect(QRectF(-5, -12, 10, 10), 2, 2)       # head
    p.drawLine(QPointF(0, -2), QPointF(0, 5))              # neck
    p.drawLine(QPointF(0, 5), QPointF(0, 12))              # needle
    p.end()
    return QIcon(pm)


def _undock_icon_old(floating: bool) -> QIcon:
    """A small window with an arrow: pointing out (take the card out as its own window) or, while the card is a
    window of its own, pointing in (put it back into the column). Drawn, so it needs no font."""
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    col = QColor(79, 209, 255) if floating else QColor(150, 172, 205, 170)
    p.setPen(QPen(col, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(5, 10, 17, 16), 2, 2)                    # the window
    p.drawLine(QPointF(5, 14.5), QPointF(22, 14.5))                    # its title bar
    if floating:                                                       # arrow back in (to the lower left)
        p.drawLine(QPointF(27, 5), QPointF(17, 15))
        p.drawLine(QPointF(17, 15), QPointF(17, 9))
        p.drawLine(QPointF(17, 15), QPointF(23, 15))
    else:                                                              # arrow out (to the upper right)
        p.drawLine(QPointF(16, 16), QPointF(27, 5))
        p.drawLine(QPointF(27, 5), QPointF(20, 5))
        p.drawLine(QPointF(27, 5), QPointF(27, 12))
    p.end()
    return QIcon(pm)


def _grip_icon_old() -> QIcon:
    """Six dots (2 x 3): the usual 'grab here to move' sign, drawn so it needs no font."""
    pm = QPixmap(32, 32)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(150, 172, 205, 170))
    for cx in (11, 21):
        for cy in (7, 16, 25):
            p.drawEllipse(QPointF(cx, cy), 2.4, 2.4)
    p.end()
    return QIcon(pm)


class Card(QFrame):
    """A floating glass card with a header that folds the body away. Siblings dim while one card is hovered."""

    def __init__(self, title: str, body: QWidget, open_: bool = True, column=None):
        super().__init__()
        self.setObjectName("card")
        self.column = column
        self.body = body
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.title = title
        self.head = QPushButton(self.shown_title().upper())
        self.head.setObjectName("cardhead")
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setFlat(True)
        # grip and fold arrow, one set of line symbols; no grip where nothing can be dragged (laser control, B43)
        self.head.setIcon(_grip_icon(open_, column is not None))
        self.head.setIconSize(QSize(40 if column is not None else 18, 18))
        self.head.setStyleSheet("text-align:left; padding-left:8px;")
        bind(self.head, "cards.head.tip" if column is not None else "cards.head.fixed.tip", "toolTip")
        self.head.clicked.connect(self._clicked)
        self.head.installEventFilter(self)          # drag the header to move the card
        self._press = None
        self._dragging = False
        self._suppress_click = False
        # take the card out as a window of its own (e.g. onto a second screen) and put it back
        self.floating = False
        self.on_float = None                        # cards outside the column (laser control dock): fn(on)
        self.undock = QPushButton("", self.head)
        self.undock.setIcon(_undock_icon())
        self.undock.setIconSize(QSize(18, 18))
        self.undock.setObjectName("cardpin")
        self.undock.setFlat(True)
        self.undock.setFixedSize(28, 28)
        self.undock.setCursor(Qt.PointingHandCursor)
        self.undock.clicked.connect(self._undock_clicked)
        bind(self.undock, "cards.undock.tip", "toolTip")
        self.undock.setVisible(column is not None)
        lay.addWidget(self.head)
        self.holder = QWidget()
        hl = QVBoxLayout(self.holder)
        hl.setContentsMargins(6, 0, 6, 8)
        hl.addWidget(body)
        lay.addWidget(self.holder)
        self.holder.setVisible(open_)
        self.fx = QGraphicsOpacityEffect(self)
        self.fx.setOpacity(1.0)
        self.fx.setEnabled(False)               # an enabled effect caches the card: stale pixels after folding
        self.setGraphicsEffect(self.fx)
        self.setAttribute(Qt.WA_Hover)

    def make_closable(self, fn):
        """The cross at the right end of the header: closes the card. A second call replaces what it does."""
        from . import glas_icons as gi
        old = getattr(self, "_close_btn", None)
        if old is not None:
            old.hide()
            old.deleteLater()
        b = QPushButton("", self.head)
        b.setIcon(gi.icon("schliessen"))
        b.setIconSize(QSize(18, 18))
        b.setObjectName("cardpin")
        b.setFlat(True)
        b.setFixedSize(28, 28)
        b.setCursor(Qt.PointingHandCursor)
        bind(b, "cards.close.tip", "toolTip")
        b.clicked.connect(fn)
        self._close_btn = b
        self._place_close()

    def add_info(self, key: str, anim=None, rows_fn=None):
        """A round (i) in the header, left of the other symbols: explains the whole card."""
        from .glas_controls import InfoDot
        self._info_btn = InfoDot(key, anim, rows_fn, self.head)
        self._info_btn.setProperty("card", True)        # drawn as one of the header's line symbols
        self._info_btn.setFixedSize(28, 28)
        self._place_close()

    def enable_float(self, fn):
        """For a card outside the column (the laser control dock): the button calls fn(True)."""
        self.on_float = fn
        self.undock.setVisible(True)
        self._place_close()

    def set_floating_look(self, on: bool):
        self.floating = bool(on)

        self.head.setVisible(not self.floating)
        if self.floating:
            self.set_open(True)                 # nothing there to unfold it again
        else:
            i = getattr(self, "_info_btn", None)
            if i is not None:
                i.setParent(self.head)
                i.show()
            self._place_close()

    def _undock_clicked(self):
        if self.column is not None:
            self.column.float_card(self, True)
        elif self.on_float is not None:
            self.on_float(True)

    def _place_close(self):
        y = max(0, (self.head.height() - 28) // 2)
        x = self.head.width() - 36
        for b in (getattr(self, "_close_btn", None), getattr(self, "undock", None)):
            if b is not None and not b.isHidden():
                b.move(x, y)
                b.raise_()
                x -= 32
        i = getattr(self, "_info_btn", None)
        if i is not None and i.parentWidget() is self.head:        # not while it sits in the title of the card window
            i.move(x + (28 - i.width()) // 2, y + (28 - i.height()) // 2)
            i.raise_()

    def _clicked(self):
        if self._suppress_click:
            self._suppress_click = False
            return
        self.toggle()

    def shown_title(self) -> str:
        """The title in the current language (the stored title stays German: card order and settings use it)."""
        if self.title == "Ebenen":
            from .texts import t
            return t("cards.layers")
        return _t(self.title)

    def retitle(self):
        self.head.setText(self.shown_title().upper())

    def set_open(self, on: bool):
        on = bool(on) or self.floating          # a card window has no arrow: never folded to nothing
        self.holder.setVisible(on)
        self.head.setText(self.shown_title().upper())
        self.head.setIcon(_grip_icon(on, self.column is not None))
        if self.column is not None:
            self.column.relayout()
        cb = getattr(self, "on_fold", None)
        if cb is not None:
            QTimer.singleShot(0, cb)

    def toggle(self):
        on = not self.holder.isVisible()
        self.set_open(on)
        if self.column is not None:
            self.column.save()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_close()

    def eventFilter(self, obj, ev):
        if obj is getattr(self, "head", None) and getattr(self, "column", None) is not None:   # safe while closing
            t = ev.type()
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                self._press = ev.globalPosition().toPoint()
                self._dragging = False
            elif (t == QEvent.MouseMove and self._press is not None and (ev.buttons() & Qt.LeftButton)
                  and not self.floating):            # a card in its own window moves with its window frame
                gp = ev.globalPosition().toPoint()
                d = gp - self._press
                if not self._dragging and (abs(d.y()) > 8 or abs(d.x()) > 8):
                    self._dragging = True
                    self.head.setCursor(Qt.ClosedHandCursor)
                if self._dragging:
                    col = self.column
                    r = col.rect().translated(col.mapToGlobal(col.rect().topLeft()))
                    if gp.x() < r.left() - 60 or gp.x() > r.right() + 60:      # pulled out to the side
                        self._press = None
                        self._dragging = False
                        self.head.setDown(False)              # the release must not fold the card
                        self.head.setCursor(Qt.PointingHandCursor)
                        col.float_card(self, True, gp)
                        return True
                    col.drag(self, gp)
                    return True
            elif t == QEvent.MouseButtonRelease and self._press is not None:
                if self._dragging:
                    self._suppress_click = True
                    self.head.setCursor(Qt.PointingHandCursor)
                    self.column.save()
                self._press = None
                self._dragging = False
        try:
            return super().eventFilter(obj, ev)
        except (AttributeError, RuntimeError):
            return False

    def enterEvent(self, e):
        if self.column is not None:
            self.column.focus(self)
        super().enterEvent(e)

    def leaveEvent(self, e):
        if self.column is not None:
            self.column.focus(None)
        super().leaveEvent(e)


class FloatTitle(QWidget):
    ""

    def __init__(self, card: Card, dock):
        super().__init__(dock)
        from . import glas_icons as gi
        self.dock, self._held = dock, None
        self.setObjectName("cardwindowtitle")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("QWidget#cardwindowtitle { background: #0a1424; }")
        self.setFixedHeight(36)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 0, 4, 0)
        h.setSpacing(4)
        self.name = QLabel(card.shown_title())
        self.name.setAttribute(Qt.WA_TransparentForMouseEvents)
        h.addWidget(self.name, 1)
        on_change(self, lambda: self.name.setText(card.shown_title()))
        info = getattr(card, "_info_btn", None)
        if info is not None:
            h.addWidget(info)
            info.show()
        self.close_btn = QPushButton("", self)
        self.close_btn.setIcon(gi.icon("schliessen"))
        self.close_btn.setIconSize(QSize(18, 18))
        self.close_btn.setObjectName("cardpin")
        self.close_btn.setFlat(True)
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.setCursor(Qt.PointingHandCursor)
        bind(self.close_btn, "cards.window_close.tip", "toolTip")
        self.close_btn.clicked.connect(lambda: QTimer.singleShot(0, dock, dock._place.back))
        h.addWidget(self.close_btn)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.dock.isFloating():
            self._held = e.globalPosition().toPoint() - self.dock.frameGeometry().topLeft()
        e.accept()

    def mouseMoveEvent(self, e):
        if self._held is not None and e.buttons() & Qt.LeftButton:
            want = QRect(e.globalPosition().toPoint() - self._held, self.dock.frameGeometry().size())
            at = stop_bar(self.dock.parentWidget())
            lifted = at is not None and want.intersects(at[0])
            if lifted:
                want.moveBottom(at[0].top() - STOP_GAP)
            # only a window put above the bar has to end on the screen of the bar: anywhere else the mouse leads, also to
            # a second screen above this one
            if not lifted or want.top() >= at[1] or want.top() >= self.dock.y():
                self.dock.move(want.topLeft())
        e.accept()

    def mouseReleaseEvent(self, e):
        self._held = None
        e.accept()

    def mouseDoubleClickEvent(self, e):         # a dock would jump back into the column: only the cross does that
        e.accept()


def stop_bar(win) -> tuple[QRect, int] | None:
    """Where the bar with STOP and Start is, and the top of its screen. None while there is none to keep free."""
    foot = (getattr(win, "_glas_state", None) or {}).get("foot")
    try:
        if foot is None or not foot.isVisible():
            return None
        return QRect(foot.mapToGlobal(QPoint(0, 0)), foot.size()), win.screen().availableGeometry().top()
    except RuntimeError:
        return None


STOP_GAP = 9                                # rows between a card window and the bar with STOP
FLOAT_MIN = QSize(360, 160)                 # a card window never gets smaller: below it shows only a part of a row


def open_beside(dock, side, want: QSize, n: int):
    """First place of a card window: left of the right side, whole content visible, each further one a step beside the
    others, so none lies exactly on another (B44, B47)."""
    from .winfit import available_rect, clamp_into
    win = dock.parentWidget()
    avail = available_rect(win)
    foot = (getattr(win, "_glas_state", None) or {}).get("foot")
    h = want.height()
    if avail is not None:
        low = foot.mapToGlobal(QPoint(0, 0)).y() - 8 if foot is not None and foot.isVisible() else avail.bottom()
        h = min(h, low - avail.top())
    dock.resize(want.width(), max(h, dock.minimumHeight()))
    dock.move(side.x() - want.width() - 30 - 36 * n, side.y() + 40 + 36 * n)
    clamp_into(dock, avail)


class _WindowPlace(QObject):
    """What both kinds of card windows share. Place and size are remembered, but only what the user did: what Qt moves
    while the window is being built once overwrote the stored place before it was read (B49).

    And one rule for the bar with STOP (B48): after every change of place or size, of this window or of the main window,
    the real frame is looked at. Does it cover the bar, it goes above it; is there no room, back into the column."""

    def __init__(self, dock, key: str, st, back):
        super().__init__(dock)
        self.dock, self.key, self.st, self.back = dock, key, st, back
        self.placed = False
        self.foot = None
        self._busy = False
        dock.installEventFilter(self)
        if dock.parentWidget() is not None:
            dock.parentWidget().installEventFilter(self)        # the bar moves with the main window

    def stored(self) -> bool:
        """Put the window where it was the last time. False if there is no such place."""
        geo = self.st.value(self.key)
        return geo is not None and bool(self.dock.restoreGeometry(geo))

    def ready(self):
        self.placed = True
        foot = (getattr(self.dock.parentWidget(), "_glas_state", None) or {}).get("foot")
        if foot is not None and foot is not self.foot:
            self.foot = foot
            foot.installEventFilter(self)
        self.keep_off_stop()

    def eventFilter(self, obj, ev):
        if self.placed and not self._busy and ev.type() in (QEvent.Move, QEvent.Resize, QEvent.Show) \
                and self.dock.isFloating():
            ok = self.keep_off_stop(pulled=obj is self.dock and ev.type() == QEvent.Resize)
            if ok and obj is self.dock and ev.type() != QEvent.Show:
                self.st.setValue(self.key, self.dock.saveGeometry())
        return False

    def keep_off_stop(self, pulled: bool = False) -> bool:
        """True: the bar is free. pulled: by an edge, so the upper edge stays where there is room for it."""
        if self._busy or not self.placed or not self.dock.isFloating() or self.dock.isHidden():
            return True                         # put away with F12: looked at when it is shown again
        self._busy = True
        try:
            if self._place_free(pulled):
                return True
            self.dock.hide()                    # at once: nothing may cover STOP, not even until the next event
            QTimer.singleShot(0, self, self._again)
            return False
        finally:
            self._busy = False

    def _place_free(self, pulled: bool = False) -> bool:
        d = self.dock
        at = stop_bar(d.parentWidget())
        if at is None or not d.frameGeometry().intersects(at[0]):
            return True
        low, top = at[0].top() - STOP_GAP + 1, at[1]            # the first row below the window, the first of the screen
        for up in ((d.frameGeometry().top(), top) if pulled else (top,)):
            r = d.frameGeometry()
            if r.height() > low - up:
                d.resize(d.width(), max(d.height() - (r.height() - (low - up)), 1))      # not below its real minimum
            h = d.frameGeometry().height()
            if h <= low - top:
                d.move(r.left(), low - h)
                return not d.frameGeometry().intersects(at[0])
        return False

    def _again(self):
        """No room: while the main window is being built its bar stands anywhere for a moment, so look once more."""
        d = self.dock
        if not self.placed or not d.isFloating() or not d.isHidden():
            return
        put_away = getattr(d.parentWidget(), "side_hidden", None)
        if put_away is not None and d in put_away():
            return                              # F12 has it: looked at when it is shown again
        self._busy = True
        try:
            free = self._place_free()
        finally:
            self._busy = False
        d.show() if free else self.back()


CLOSED_MS = 300                             # a card window was closed: long enough to see whether the program ends


def back_unless_program_ends(dock, back, stays: bool = False):
    """A card window was closed by the system (Alt+F4, task bar): its card goes back beside the others. Not when the whole
    program is being closed, which closes the card windows too: then they come back at the next start (B49).
    stays: the window stands there again at once and until this is decided (the laser control is never out of sight)."""
    def again():
        win = dock.parentWidget()
        if win is not None and win.isVisible() and dock.isFloating() and dock._going_back:
            dock.show()

    def look():
        win = dock.parentWidget()
        if win is None or not win.isVisible():
            return
        if QApplication.activeModalWidget() is not None:            # "Save?" at the end: not decided yet
            QTimer.singleShot(CLOSED_MS, dock, look)
        elif dock.isFloating() and (dock._going_back if stays else dock.isHidden()):    # not when taken out again meanwhile
            back()
    if stays:
        dock._going_back = True
        QTimer.singleShot(0, dock, again)
    QTimer.singleShot(CLOSED_MS, dock, look)


class _FloatWatch(QObject):
    """A card window: closing it puts the card back into the column."""

    def __init__(self, column, card, dock):
        super().__init__(dock)
        self.column, self.card = column, card

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Close:
            back_unless_program_ends(obj, lambda: self.column.float_card(self.card, False))
        return False


class _DockFloatWatch(QObject):
    """The laser control dock as a window of its own: one title line while floating (so it can be moved and
    closed), the empty glass title while docked; closing the window docks it again; the state is remembered."""

    def __init__(self, dock, card, key):
        super().__init__(dock)
        self.dock, self.card, self.key = dock, card, key
        self._docked_min = dock.minimumSize()
        self.others = None                      # fn(): how many card windows are already open
        self.st = settings()
        dock._going_back = False                # its window was closed, the card is about to dock
        self.place = dock._place = _WindowPlace(dock, key + "_place", self.st, self.back)
        dock.topLevelChanged.connect(self.top_changed)
        dock.installEventFilter(self)

    def set_floating(self, on: bool):
        d = self.dock
        if on and not self.place.placed:
            side = d.mapToGlobal(QPoint(0, 0))              # before it leaves
            if not d.isFloating():
                d.setFloating(True)
            d.setMinimumSize(max(FLOAT_MIN.width(), self._docked_min.width()), 240)
            if not self.place.stored():
                inner = d.widget().widget()
                inner.layout().activate()
                n = self.others() if self.others is not None else 0
                open_beside(d, side, QSize(max(d.width(), 500), inner.sizeHint().height() + 44), n)
            d.show()
            self.place.ready()
        elif not on and d.isFloating():
            self.place.placed = False
            d.setMinimumSize(self._docked_min)      # before it docks: with the height of a window the main window grew
            d.setFloating(False)
        self.st.setValue(self.key, bool(on))

    def back(self):
        self.set_floating(False)
        self.dock.show()

    def top_changed(self, top: bool):
        d = self.dock
        d._going_back = False
        if not top:
            self.place.placed = False
            d.setMinimumSize(self._docked_min)
        try:
            old = d.titleBarWidget()
            if top:
                d.setTitleBarWidget(FloatTitle(self.card, d))
            self.card.set_floating_look(top)            # takes the (i) back before the title of the window goes
            if not top:
                d.setTitleBarWidget(QWidget())
            if old is not None:
                old.deleteLater()
            sa = d.widget()
            if sa is not None:                  # a window of its own: dark glass ground instead of see-through
                if not hasattr(self, "_css"):
                    self._css = sa.styleSheet()
                sa.setStyleSheet(self._css + (" QScrollArea#%s { background: #070b14; }" % sa.objectName()
                                              if top else ""))
            if top:
                from . import glas_dialog_info
                glas_dialog_info.dark_title_bar(d)
        except Exception:  # noqa: BLE001
            pass
        self.st.setValue(self.key, bool(top))
        if not top:
            win = d.parentWidget()
            try:
                from . import glas_layout
                QTimer.singleShot(0, lambda: glas_layout._size_control(win))
            except Exception:  # noqa: BLE001
                pass

    def restore(self):
        if str(self.st.value(self.key, "false")).lower() in ("1", "true"):
            self.set_floating(True)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Close and self.dock.isFloating():
            ev.accept()                                     # Qt itself refuses, the dock has no closing of its own
            back_unless_program_ends(self.dock, self.back, stays=True)
            return True
        return False


def make_dock_floatable(dock, card, key: str = "glas_control_float"):
    """The laser control dock can be taken out as a window of its own (button in the card header) and docked back
    (closing the window, or dragging it onto the right side)."""
    from PySide6.QtWidgets import QDockWidget
    dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
    dock.setAllowedAreas(Qt.RightDockWidgetArea | Qt.LeftDockWidgetArea)
    w = _DockFloatWatch(dock, card, key)
    dock._float_watch = w
    card.enable_float(w.set_floating)
    return w


class CardColumn(QScrollArea):
    """The right column: cards fold, can be dragged by their header, taken out as windows and closed.
    Order, open state and the closed cards are remembered."""
    changed = Signal()                       # a card was closed or came back

    def __init__(self):
        super().__init__()
        self.setObjectName("cardcolumn")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("cardinner")
        self.vl = QVBoxLayout(inner)
        self.vl.setContentsMargins(0, 0, 4, 0)
        self.vl.setSpacing(10)
        self._st = settings()
        self.vl.addStretch(1)
        self.setWidget(inner)
        self.cards: list[Card] = []
        gone = self._st.value("glas_cards_closed") or []
        self.others = None                      # fn(): card windows outside this column (the laser control)
        self.closed: set[str] = {gone} if isinstance(gone, str) else set(gone)      # titles, hidden by their cross
        self.default_order: list[str] = []
        self.default_open: dict[str, bool] = {}
        self.setMinimumWidth(360)

    # -- cards
    def add(self, title: str, body: QWidget, open_=True, always: bool = False) -> Card:
        """always: stands at the top and has no cross."""
        c = Card(title, body, open_, self)
        c.make_closable(lambda: self.close_card(title))
        self.default_order.append(title)
        self.default_open[title] = bool(open_)
        self.vl.insertWidget(self.vl.count() - 1, c)
        self.cards.append(c)
        if always:
            self.closed.discard(title)
            c._close_btn.hide()
        c.setVisible(title not in self.closed)
        self._restore()
        if always:
            self.default_order.insert(0, self.default_order.pop())
            self.cards.insert(0, self.cards.pop(self.cards.index(c)))
            self.vl.removeWidget(c)
            self.vl.insertWidget(0, c)
            c.set_open(True)
        self.changed.emit()
        return c

    # -- closing (the cross) and bringing back (menu "Fenster")
    def floating_titles(self) -> set[str]:
        return set(self._floats())

    def has_cards(self) -> bool:
        return any(c.title not in self.closed for c in self.cards)

    def close_card(self, title: str):
        item = self._floats().get(title)
        if item is not None:
            self.float_card(item[0], False, save=False)
        self.closed.add(title)
        self._show_closed()
        self.save()                             # it is no card window any more, also after a restart

    def show_card(self, title: str):
        self.closed.discard(title)
        self._show_closed()
        c = next((c for c in self.cards if c.title == title), None)
        if c is not None:
            c.set_open(True)
            QTimer.singleShot(0, c, lambda: self.ensureWidgetVisible(c, 0, 0))
        self.save()

    def _show_closed(self):
        for c in self.cards:
            c.setVisible(c.title not in self.closed)
        self._st.setValue("glas_cards_closed", sorted(self.closed))
        self.relayout()
        self.changed.emit()

    def remove_card(self, card: Card):
        if card.title in self._floats():
            self.float_card(card, False, save=False)
        if card in self.cards:
            self.cards.remove(card)
            self.default_order.remove(card.title)       # opened again it is added again: not twice in the list
            self.default_open.pop(card.title, None)
        self.vl.removeWidget(card)
        card.hide()
        card.deleteLater()
        self.relayout()
        self.changed.emit()

    def focus(self, which):
        for c in self.cards:
            dim = which is not None and c is not which
            c.fx.setEnabled(dim)
            c.fx.setOpacity(0.55 if dim else 1.0)

    # -- arranging
    def _index_of(self, card: Card) -> int:
        return self.vl.indexOf(card)

    def drag(self, card: Card, gpos):
        """Move the card to where the mouse is (live): swap when the mouse crosses the middle of a neighbour."""
        y = self.widget().mapFromGlobal(gpos).y()
        cur = self._index_of(card)
        for other in self.cards:
            if other is card:
                continue
            r = other.geometry()
            idx = self._index_of(other)
            if r.top() <= y <= r.bottom():
                mid = r.center().y()
                if (idx < cur and y < mid) or (idx > cur and y > mid):
                    self.vl.removeWidget(card)
                    self.vl.insertWidget(idx, card)
                    self.cards.remove(card)
                    self.cards.insert(self.cards.index(other) + (1 if idx > cur else 0), card)
                break

    def relayout(self):
        """After folding or unfolding: lay the cards out again and repaint everything (no gap, no stale picture)."""
        inner = self.widget()
        if inner is None:
            return
        lay = inner.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()
        inner.updateGeometry()
        QTimer.singleShot(0, self._repaint_all)

    def _repaint_all(self):
        inner = self.widget()
        if inner is None:
            return
        inner.updateGeometry()
        inner.update()
        self.viewport().update()
        for c in self.cards:
            c.update()

    def save(self):
        order = [c.title for c in self.cards]
        every = list(self.cards)
        for card, _d in sorted(self._floats().values(), key=lambda x: getattr(x[0], "_home_index", 0)):
            i = min(getattr(card, "_home_index", len(order)), len(order))
            order.insert(i, card.title)          # a card in its own window keeps its place in the column order
            every.insert(i, card)
        self._st.setValue("glas_cards_order", order)
        self._st.setValue("glas_cards_open", [c.title for c in every if (not c.holder.isHidden())])
        self._st.setValue("glas_cards_float", [c.title for c, _d in self._floats().values()])

    # -- cards as windows of their own (same mechanism as the colour bar and the tool bars: a floating Qt window)
    def _floats(self) -> dict:
        if not hasattr(self, "_float_docks"):
            self._float_docks = {}
        return self._float_docks

    def float_card(self, card: Card, on: bool, gpos=None, save: bool = True):
        """on: the card leaves the column and becomes a window of its own (a floating QDockWidget, which can go
        onto a second screen). off: back to its old place in the column. Closing the window also puts it back."""
        from PySide6.QtWidgets import QDockWidget
        fl = self._floats()
        if on:
            if card.title in fl or card not in self.cards:
                return
            win = self.window()
            idx = self.cards.index(card)
            card._home_index = idx
            side, n = self.mapToGlobal(QPoint(0, 0)), len(fl) + int(self.others() if self.others is not None else 0)
            self.cards.remove(card)
            self.vl.removeWidget(card)
            d = QDockWidget(card.title, win)
            d.setObjectName("glas_float_" + card.title)
            d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                          | QDockWidget.DockWidgetClosable)
            d.setAllowedAreas(Qt.RightDockWidgetArea)
            box = QWidget()                      # dark glass ground behind the card (alone it would look grey)
            box.setObjectName("glas_floathost")
            box.setAttribute(Qt.WA_StyledBackground, True)
            box.setStyleSheet("QWidget#glas_floathost { background: #070b14; }")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(6, 6, 6, 6)
            # it scrolls: the camera card alone needs more height than the screen has above the bar with STOP
            sa = QScrollArea()
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.NoFrame)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            sa.setStyleSheet("QScrollArea { background: transparent; }")
            sa.setWidget(card)
            sa.viewport().setAutoFillBackground(False)
            bl.addWidget(sa)
            d.setWidget(box)
            d.setTitleBarWidget(FloatTitle(card, d))
            card.fx.setEnabled(False)
            card.show()
            if hasattr(win, "addDockWidget"):
                win.addDockWidget(Qt.RightDockWidgetArea, d)
            card.set_floating_look(True)            # unfolded, before its size is asked (B46)
            d.setMinimumSize(FLOAT_MIN)
            d.setFloating(True)
            d._place = _WindowPlace(d, "glas_cards_float_geo/" + card.title, self._st,
                                    lambda: self.float_card(card, False))
            if not d._place.stored():
                open_beside(d, side, QSize(max(self.width(), 360), min(card.sizeHint().height() + 52, 760)), n)
                if gpos is not None:
                    d.move(gpos.x() - 40, gpos.y() - 12)
            f = _FloatWatch(self, card, d)
            d.installEventFilter(f)
            d._watch = f
            d.topLevelChanged.connect(lambda top, c=card: None if top else
                                      QTimer.singleShot(0, lambda: self.float_card(c, False)))
            d.show()
            try:
                from . import glas_dialog_info
                glas_dialog_info.dark_title_bar(d)
            except Exception:  # noqa: BLE001
                pass
            fl[card.title] = (card, d)
            d._place.ready()
            self.relayout()
            if save:
                self.save()
            self.changed.emit()                 # the last card gone: the empty column leaves its place
            return
        item = fl.pop(card.title, None)
        if item is None:
            return
        d = item[1]
        try:
            d._place.placed = False
            d.removeEventFilter(d._watch)
            d.topLevelChanged.disconnect()
        except (RuntimeError, AttributeError, TypeError):
            pass
        card.set_floating_look(False)            # takes the (i) back before the window goes
        card.setParent(None)
        idx = min(getattr(card, "_home_index", len(self.cards)), len(self.cards))
        pos = self.vl.indexOf(self.cards[idx]) if idx < len(self.cards) else self.vl.count() - 1
        self.vl.insertWidget(pos, card)
        self.cards.insert(idx, card)
        card.show()
        try:
            win = d.parentWidget()
            if win is not None and hasattr(win, "removeDockWidget"):
                win.removeDockWidget(d)
            d.hide()
            d.deleteLater()
        except RuntimeError:
            pass
        self.relayout()
        if save:
            self.save()
        self.changed.emit()                     # and it is back with the first one that returns

    def restore_floating(self):
        """After the start: cards that were windows of their own become windows again (saved place and size)."""
        names = self._st.value("glas_cards_float") or []
        names = [names] if isinstance(names, str) else list(names)
        for c in list(self.cards):
            if c.title in names and c.title not in self.closed:
                self.float_card(c, True, save=False)

    def dock_all(self, save: bool = True):
        """Every card window back into the column (save=False keeps the remembered state, e.g. when the glass look
        is switched off)."""
        for card, _d in list(self._floats().values()):
            self.float_card(card, False, save=save)

    def _restore(self):
        order = self._st.value("glas_cards_order")
        if not order:
            return
        order = [order] if isinstance(order, str) else list(order)
        known = [t for t in order if any(c.title == t for c in self.cards)]
        rest = [c for c in self.cards if c.title not in known]
        new = [next(c for c in self.cards if c.title == t) for t in known] + rest
        if [c.title for c in new] != [c.title for c in self.cards]:
            for c in self.cards:
                self.vl.removeWidget(c)
            for i, c in enumerate(new):
                self.vl.insertWidget(i, c)
            self.cards = new
        opened = self._st.value("glas_cards_open")
        if opened is not None:
            opened = [opened] if isinstance(opened, str) else list(opened)
            for c in self.cards:
                if c.title in order:            # only cards the saved state knows about
                    c.set_open(c.title in opened)       # no save(): the restore never overwrites the saved state

    def reset(self):
        self.dock_all(save=False)
        for k in ("glas_cards_order", "glas_cards_open", "glas_cards_float", "glas_control_float"):
            self._st.remove(k)
        self.closed.clear()
        self._show_closed()
        by = {c.title: c for c in self.cards}
        for c in self.cards:
            self.vl.removeWidget(c)
        self.cards = [by[t] for t in self.default_order if t in by]
        for i, c in enumerate(self.cards):
            self.vl.insertWidget(i, c)
            c.set_open(self.default_open.get(c.title, True))


class PlasmaStart(QWidget):
    ""
    FRAME_MS = 33
    SWEEP_MS = 3800            # one sweep while free
    SWEEP_RUN_MS = 1600        # and while a job runs

    def __init__(self, on_click, parent=None):
        super().__init__(parent)
        self.setFixedSize(118, 44)
        self._running = False
        self._locked = True
        self.hover = False
        self._a = 0.0
        self._t = QTimer(self)
        self._t.setInterval(self.FRAME_MS)
        self._t.timeout.connect(self._tick)
        self.on_click = on_click
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)

    @property
    def running(self) -> bool:
        return self._running

    @running.setter
    def running(self, on: bool):
        if bool(on) != self._running:
            self._running = bool(on)
            self._sweep()

    @property
    def locked(self) -> bool:
        return self._locked

    @locked.setter
    def locked(self, on: bool):
        if bool(on) != self._locked:
            self._locked = bool(on)
            self._sweep()

    def _can_sweep(self) -> bool:
        from . import glass
        return not (self._locked or glass.REDUCE_EFFECTS or not self.isVisible() or self.window().isMinimized())

    def _sweep(self):
        """Start one sweep from the left (none when there is nothing to show)."""
        self._a = 0.0
        if self._can_sweep():
            self._t.start()
        else:
            self._t.stop()
        self.update()

    def _tick(self):
        if not self._can_sweep():
            self._t.stop()
            self._a = 0.0
            return
        self._a += self.FRAME_MS / float(self.SWEEP_RUN_MS if self._running else self.SWEEP_MS)
        if self._a >= 1.0:
            self._a = 0.0                      # the light has left the button on the right: same picture as at 0
            if not self._running:
                self._t.stop()
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self._sweep()

    def enterEvent(self, e):
        self.hover = True
        if not self._t.isActive():
            self._sweep()
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and not self.locked and self.rect().contains(e.position().toPoint()):
            self.on_click()

    def paintEvent(self, _e):
        """Same shape as Read photo / Pause / Stop (44 px high, 3 px corners); the accent colour and a slow light
        sweep mark it as the start button."""
        from PySide6.QtGui import QLinearGradient, QPainterPath
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 3, 3)
        if self.locked:
            fill, edge, fg = QColor(40, 55, 85, 90), QColor(110, 135, 175, 110), QColor(150, 170, 200, 140)
        else:
            g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            top, bot = (QColor("#3f8cff"), QColor("#1d4fd0")) if not self.hover else (QColor("#5aa0ff"), QColor("#2860e0"))
            g.setColorAt(0, top)
            g.setColorAt(1, bot)
            fill, edge, fg = QBrush(g), QColor(160, 220, 255, 200), QColor(255, 255, 255, 245)
        p.setPen(QPen(edge, 1))
        p.setBrush(fill if isinstance(fill, QBrush) else QBrush(fill))
        p.drawPath(path)
        if not self.locked:
            from . import glass
            if not glass.REDUCE_EFFECTS:           # slow light sweep inside the button (clipped to its shape)
                p.save()
                p.setClipPath(path)
                x = rect.left() - 40 + (rect.width() + 80) * self._a
                sweep = QLinearGradient(x - 30, 0, x + 30, 0)
                sweep.setColorAt(0, QColor(255, 255, 255, 0))
                sweep.setColorAt(0.5, QColor(255, 255, 255, 70 if self.running else 40))
                sweep.setColorAt(1, QColor(255, 255, 255, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(sweep))
                p.drawRect(rect)
                p.restore()
        cx, cy = rect.left() + 30, rect.center().y()
        p.setPen(Qt.NoPen)
        p.setBrush(fg)
        if not self.running:                    # in a job only the word: two bars would look like a pause button
            tri = QPainterPath()
            tri.moveTo(cx - 6, cy - 9)
            tri.lineTo(cx + 9, cy)
            tri.lineTo(cx - 6, cy + 9)
            tri.closeSubpath()
            p.drawPath(tri)
        f = p.font()
        f.setPixelSize(15)
        f.setBold(True)
        p.setFont(f)
        p.setPen(fg)
        p.drawText(QRectF(cx + 18, rect.top(), rect.width() - 56, rect.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   self.caption())

    def caption(self) -> str:
        from .texts import t
        if self.running and getattr(self, "paused", False):
            return t("job.paused")
        return t("job.running") if self.running else "Start"


def _is_de() -> bool:
    from . import i18n_de
    return i18n_de.LANGUAGE != "en"


def _t(de: str) -> str:
    """German original text; in English mode its English version (EN_OF)."""
    from . import i18n_de
    if i18n_de.LANGUAGE == "en":
        from .i18n_de_extra import en_of
        return en_of(de)
    return de


def _btn(text: str, icon_name: str, en_tip: str, de_tip: str, name: str | None = None) -> QPushButton:
    from PySide6.QtCore import QSize
    from .theme import set_icon
    from .tips import tip
    b = QPushButton(_t(text))
    b.setProperty("de_text", text)
    if icon_name:
        set_icon(b, icon_name)
        b.setIconSize(QSize(18, 18))
    if name:
        b.setObjectName(name)
    b.setFixedHeight(40)
    tip(b, en_tip, de_tip)
    return b


class FootBar(QWidget):
    """Start bar: coordinates, zoom, fit, progress and on the right the uniform buttons Read photo, Pause, Stop and the
    round Start button. Frame, origin and reference run live in the laser control dock. Every button forwards to the
    button of the Laser panel (same slots, same enabled state)."""

    def __init__(self, win):
        super().__init__()
        from .glas_controls import BTN_QSS, InfoDot, sym_icon
        from .theme import set_icon
        from .tips import tip
        self.win = win
        self.setObjectName("footbar")
        self.setFixedHeight(64)
        self.setStyleSheet(BTN_QSS)
        L = win.laser
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 2, 6, 2)
        h.setSpacing(8)
        self.coords = QLabel("x: -  y: -")          # kept (the status bar shows the same), not shown here
        self.coords.setObjectName("footcoords")
        self.coords.hide()
        col = QVBoxLayout()
        col.setSpacing(2)
        self.text = QLabel("")
        # before the start, in one line: what will be lasered, from which origin, what is still missing
        self.summary = QLabel("")
        self.summary.setObjectName("footsummary")
        self.summary.setTextFormat(Qt.RichText)
        self.summary.setProperty("no_i18n", True)
        self.summary.setStyleSheet("font-size: 12px; color: #c8d6e6; background: transparent;")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        col.addWidget(self.summary)
        col.addWidget(self.text)
        col.addWidget(self.bar)
        h.addLayout(col, 1)

        from .texts import bind
        self.b_resume = QPushButton()
        self.b_resume.setObjectName("glasbtn")
        self.b_resume.setFixedHeight(44)
        self.b_resume.setCursor(Qt.PointingHandCursor)
        bind(self.b_resume, "job.summary.resume")
        self.b_resume.clicked.connect(lambda: self.win.resume_offer())
        self.b_resume.hide()
        h.addWidget(self.b_resume)
        self._tick_n = 0
        self._ok_seen = None
        self._done_until = 0.0
        self.info = InfoDot("foot_bar")
        h.addWidget(self.info)
        # right side, one design: Scan, Pause, Stop (all 44 px high, 3 px corners, same width) and the Start button
        self.b_photo = self._mk("Scannen", "camera", "glasbtn", FG_ICON,
                                "Put a picture under the work area. With several cameras AxolBeam asks which one; the head "
                                "camera travels over the area and joins its pictures",
                                "Ein Bild unter die Arbeitsfläche legen. Bei mehreren Kameras fragt AxolBeam, welche; die "
                                "Kopfkamera fährt die Fläche ab und setzt ihre Bilder zusammen")
        cp = lambda: getattr(self.win, "camera_panel", None)        # noqa: E731
        start_or_end(self.b_photo, lambda: cp() is not None and cp().scanning(), lambda: cp().stop_scan(), self._photo)
        h.addWidget(self.b_photo)
        from .number_field import at_once
        self.b_pause = self._mk("Pause", "pause", "glasbtn", FG_ICON,
                                "Pause the job (Pause key); press again to resume",
                                "Auftrag anhalten (Pause-Taste); nochmal drücken zum Weiterfahren")
        at_once(self.b_pause).clicked.connect(lambda: L.btn_pause.click())
        h.addWidget(self.b_pause)
        self.b_stop = self._mk("Stopp", "stop", "glasstop", "#ff9a9a",
                               "Stop the job at once (Ctrl+Pause)", "Auftrag sofort abbrechen (Strg+Pause)")
        at_once(self.b_stop).pressed.connect(lambda: L.btn_stop.click())
        h.addWidget(self.b_stop)
        self.play = PlasmaStart(self._go)
        tip(self.play, "Start the job (asks for material and frame as usual)",
            "Auftrag starten (fragt wie bisher nach Material und Rahmen)")
        h.addWidget(self.play)
        self.job = None                                     # the one whose progress was reported last
        win.bridge.progress.connect(self._job_moves)
        t = QTimer(self)
        t.timeout.connect(self.sync)
        t.start(250)
        self._t = t
        self.sync(True)

    def _job_moves(self, job):
        self.job = job

    def _mk(self, text, icon_name, obj, fg, en, de) -> QPushButton:
        from PySide6.QtCore import QSize
        from .theme import set_icon
        from .tips import tip
        b = QPushButton(_t(text))
        b.setProperty("de_text", text)
        b.setObjectName(obj)
        set_icon(b, icon_name, fg)
        b.setIconSize(QSize(20, 20))
        b.setFixedHeight(44)
        b.setMinimumWidth(112)
        b.setCursor(Qt.PointingHandCursor)
        tip(b, en, de)
        return b

    def _photo(self):
        """Scan: which camera and which area, see scan_dialog.py."""
        from .scan_dialog import scan
        scan(self.win)

    def _go(self):
        self.win.laser.btn_start.click()

    def job_summary(self, conn: bool) -> str:
        """One quiet line: output layers as coloured dots, the origin of the job, and what is missing."""
        from .glas_cards import accent
        from .texts import t
        w, L = self.win, self.win.laser
        soft = "#7994b3"
        try:
            used = w.doc.used_layers()
        except Exception:  # noqa: BLE001
            used = []
        on = [l for l in used if l.output]
        off = len(used) - len(on)

        def name(l):
            return l.name or (f"T{l.index - 29}" if l.index >= 30 else f"C{l.index:02d}")
        def mode(l):
            a = getattr(l, "action", "") or ""
            return t("layers.mode_short." + (a if a in ("cut", "score", "engrave", "offset_fill", "image") else "cut"))


        arrow = "&nbsp;&nbsp;&nbsp;"
        dots = arrow.join(f"<span style='color:{accent(l.color).name()}; font-size: 15px'>●</span>&nbsp;{name(l)}"
                          f"&nbsp;<span style='color:{soft}'>{mode(l)}</span>" for l in on[:4])
        if len(on) > 4:
            dots += f"{arrow}+{len(on) - 4}"
        if not on:
            dots = t("job.summary.none")
        if off:
            dots += f"&nbsp;&nbsp;<span style='color:{soft}'>" + t("job.summary.off", n=off) + "</span>"
        try:
            if L.only_selected.isChecked():
                dots += f"&nbsp;&nbsp;<span style='color:{soft}'>(" + t("job.summary.selection_only") + ")</span>"
        except Exception:  # noqa: BLE001
            pass
        parts = [f"<span style='color:{soft}'>{t('job.summary.output')}</span>&nbsp;&nbsp;{dots}",
                 f"<span style='color:{soft}'>{t('job.summary.origin')}</span>&nbsp;&nbsp;{L.start_from.currentText()}"]
        missing = []
        unmarked = L.only_selected.isChecked() and not w.canvas.selected_shapes()
        if not conn:
            missing.append(t("job.summary.need_connection"))
        else:                                   # the same condition that blocks Start and Frame (_alarm_blocks)
            d = getattr(getattr(w, "bridge", None), "drv", None)
            try:
                state = d.status.state or ""
            except Exception:  # noqa: BLE001
                state = ""
            from .head_pad import kept_back
            why = kept_back(d)
            if why and why != t("hint.reset"):          # the beam may be on: nothing else matters now
                return f"<span style='color:#ff6a50; font-weight: 600'>{why}</span>"
            if why:
                missing.append(t("job.summary.need_link"))
            elif state.startswith(("Alarm", "Door")):
                # always with the alarm: after a new connection its number is gone, and nobody can tell a harmless one
                # (after switching on) from an end switch that was hit
                missing.append(t("job.summary.need_home" if w.homes() is not False else "job.summary.in_alarm"))
            elif used and on and not unmarked and not getattr(d, "homed", True) and w.homes() is not False:
                # start is possible, but the card above says "Homefahrt fehlt": do not answer that with a green ready
                return (f"&nbsp;&nbsp;<span style='color:{soft}'>·</span>&nbsp;&nbsp;".join(
                    parts + [f"<span style='color:#e0a030'>{t('job.summary.no_home')}</span>"]))
        if not used:
            missing.append(t("job.summary.need_shapes"))
        elif not on:
            missing.append(t("job.summary.need_output"))
        elif unmarked:
            missing.append(t("job.summary.need_marked"))
        if missing:
            parts.append(f"<span style='color:#e0a030'>{t('job.summary.missing')}: {', '.join(missing)}</span>")
        else:
            parts.append(f"<span style='color:#35c46a'>{t('job.summary.ready')}</span>")
        return f"&nbsp;&nbsp;<span style='color:{soft}'>·</span>&nbsp;&nbsp;".join(parts)

    def job_line(self) -> str:
        """While a job runs, beside the bar: per cent, the time left, and whether the beam is on. A frame has no
        progress of its own, the bar still shows the job before it."""
        from .texts import t
        w, L = self.win, self.win.laser
        d = getattr(getattr(w, "bridge", None), "drv", None)
        from .head_pad import link_gone
        if link_gone(w):                        # the Pi, or the laser behind it, is out of reach: all of this would be old
            return ""
        parts = [t("job.paused")] if L.btn_pause.isChecked() else []
        if self.job is not None and self.job is getattr(d, "_job", None):
            pct = int(round(L.bar.value() * 100.0 / max(1, L.bar.maximum())))
            parts.append(f"{pct} %" + (" " + t("job.of_rest") if getattr(w, "_job_is_rest", False) else ""))
            left = L.remaining.text().strip()
            if left.startswith("noch ~"):
                left = t("job.left", time=left[6:])
            if left:
                parts.append(left)
        if getattr(w.canvas, "beam_on", False):
            parts.append(f"<span style='color:{w.canvas.HEAD_ON}'>&#9679;&nbsp;{t('move.beam_on')}</span>")
        return "&nbsp;&nbsp;·&nbsp;&nbsp;".join(parts)

    @staticmethod
    def job_running(win) -> bool:
        d = getattr(getattr(win, "bridge", None), "drv", None)
        try:
            return bool(d is not None and d.busy)
        except Exception:  # noqa: BLE001
            return False

    def sync(self, force=False):
        if not force and not self.isVisible():
            return
        from .texts import t as _tx
        L, w = self.win.laser, self.win
        self.coords.setText(w.status_xy.text() if hasattr(w, "status_xy") else "")
        cp = getattr(w, "camera_panel", None)
        scans = _tx("scan.end") if cp is not None and cp.scanning() else _t("Scannen")
        if self.b_photo.text() != scans:            # while the head camera scans the same button ends it
            self.b_photo.setText(scans)
        running = self.job_running(w)
        w.canvas.set_big_marker(running)            # the head is easy to see on the drawing, which stays as it is
        from .head_pad import kept_back, link_gone
        if link_gone(w):                            # its place and its colour are old; the next report brings it back
            w.canvas.hide_laser_position()
        kept = kept_back(getattr(getattr(w, "bridge", None), "drv", None))
        if kept:                                # here, because the controller may not report any more
            if L.btn_start.isEnabled():
                w.sync_start()
            if w.status_state.text() != kept:
                w.status_state.setText(kept)
        locked = not L.btn_start.isEnabled() and not running       # a running job shows its own look; the click is dead
        if (self.play.running, self.play.locked) != (running, locked):
            self.play.running, self.play.locked = running, locked
            self.play.update()
        from .head_pad import show_progress
        show_progress(self.bar, L.bar, w)
        st_txt = L.state.text()
        sb = getattr(w, "status_state", None)
        same = sb is not None and sb.text().strip() == st_txt.strip()        # the status bar says it already
        d = getattr(getattr(w, "bridge", None), "drv", None)
        try:
            conn = bool(d is not None and d.connected)
        except Exception:  # noqa: BLE001
            conn = False
        if not conn:

            st_new = _tr("Connect at the top right, then Start, Pause and Stop become active.",
                         "Oben rechts verbinden, dann werden Start, Pause und Stopp aktiv.")
            if getattr(w, "_beam_unknown", False):      # stays until he says the beam is off, or a new connection
                from .texts import t as _tx
                st_new = _tx("hint.lost.beam")
        else:
            st_new = "" if same or kept else st_txt             # never "ready" beside the reason below
        import time
        ok = getattr(w, "_job_ok", None)                        # ended well and seen standing (_on_progress, _on_status)
        if ok is not self._ok_seen:
            self._ok_seen = ok
            self._done_until = time.monotonic() + 60.0 if ok is not None else 0.0      # say plainly that it is over
        if conn and not running and time.monotonic() < self._done_until:
            st_new = _tx("alignment.save" if w.doc.regmarks and w.dirty else "job.done")
        if self.text.text() != st_new:
            self.text.setText(st_new)
        self._tick_n += 1
        if force or self._tick_n % 12 == 0 or (running and not self.b_resume.isHidden()):
            try:                                               # reads the checkpoint: not on every tick
                c = None if running else w.resume_candidate()
                offer = c is not None and not c.get("wait_pi")
            except Exception:  # noqa: BLE001
                offer = False
            if self.b_resume.isHidden() == offer:
                self.b_resume.setVisible(offer)
        from . import glas_run
        sm = self.job_summary(conn) if not running or kept else "" if glas_run.active(w) else self.job_line()
        if self.summary.text() != sm:
            self.summary.setText(sm)
            self.summary.setVisible(bool(sm))
        for b, src in ((self.b_pause, L.btn_pause), (self.b_stop, L.btn_stop)):
            if b.isEnabled() != src.isEnabled():
                b.setEnabled(src.isEnabled())
            if b.property("tip_base") is None:
                b.setProperty("tip_base", b.toolTip())
            from .texts import t as _tx
            why = "" if src.isEnabled() else _tx("pause.locked") if conn and src is L.btn_pause and L.PAUSE_LOCKED else (
                _tr("Grey because no laser is connected.", "Grau, weil kein Laser verbunden ist.") if not conn
                else _tr("Grey because no job is running.", "Grau, weil gerade kein Auftrag läuft."))
            if b.property("tip_why") != why:
                b.setProperty("tip_why", why)
                b.setToolTip((why + "\n" if why else "") + str(b.property("tip_base") or ""))
        photo_ok = not running
        if self.b_photo.isEnabled() != photo_ok:
            self.b_photo.setEnabled(photo_ok)
        paused = L.btn_pause.isChecked()
        want = "Weiter" if paused else "Pause"
        if self.b_pause.property("de_text") != want:
            from .theme import set_icon
            self.b_pause.setProperty("de_text", want)
            self.b_pause.setText(_t(want))
            set_icon(self.b_pause, "start" if paused else "pause", FG_ICON)      # resume shows the play symbol
        if getattr(self.play, "paused", False) != bool(paused and running):
            self.play.paused = bool(paused and running)
            self.play.update()


FG_ICON = "#cfe3ff"


class ZoomOverlay(QWidget):
    """Zoom out / fit / zoom in as three small glass buttons in the top right corner of the work area: the one place
    for zooming (the bottom bar and the tool bar no longer repeat them)."""

    def __init__(self, win):
        super().__init__(win.canvas.viewport())
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QToolButton
        from .glas_controls import BTN_QSS, sym_icon
        from .tips import tip
        self.cv = win.canvas
        self.setStyleSheet(BTN_QSS)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        for kind, fn, en, de in (("minus", lambda: win.canvas.zoom(1 / 1.25), "Zoom out", "Verkleinern"),
                                 ("fit", win.canvas.fit, "Fit: zoom the view so the whole work area fits in the window",
                                  "Einpassen: Ansicht so zoomen, dass die ganze Arbeitsfläche ins Fenster passt"),
                                 ("plus", lambda: win.canvas.zoom(1.25), "Zoom in", "Vergrößern")):
            b = QToolButton()
            b.setObjectName("glassym")
            b.setIcon(sym_icon(kind))
            b.setIconSize(QSize(18, 18))
            b.setFixedSize(30, 28)
            b.setCursor(Qt.PointingHandCursor)
            tip(b, en, de)
            b.clicked.connect(lambda _=False, f=fn: f())
            h.addWidget(b)
        self.adjustSize()
        self.cv.viewport().installEventFilter(self)
        self._place()
        self.show()

    def _place(self):
        vp = self.cv.viewport()
        self.move(max(4, vp.width() - self.width() - 16), 10)
        self.raise_()

    def eventFilter(self, o, e):
        if e.type() in (QEvent.Resize, QEvent.Show):
            self._place()
        return False


def make_foot_toolbar(win) -> QToolBar:
    tb = QToolBar("Fußleiste")
    tb.setObjectName("foot")
    tb.setMovable(False)
    tb.setFloatable(False)
    tb.addWidget(FootBar(win))
    win._zoom_overlay = ZoomOverlay(win)
    tb.widgetForAction(tb.actions()[0]).setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return tb


class _ChipHover(QObject):
    """Mouse over a chip: it shines at full strength, the other chips step back (focus dimming)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Enter, QEvent.Leave):
            _apply_palette(self.win, hover=obj if ev.type() == QEvent.Enter else None)
        return False


def _chip_pixmap(color: str, label: str, used: bool, current: bool, hover: bool, labels: bool,
                 compact: bool = False) -> QPixmap:
    ""
    from .glas_cards import _lum, accent
    key = (color, label, used, current, hover, labels, compact)
    pm = _CHIPS.get(key)
    if pm is not None:
        return pm
    W, H = CHIP_COMPACT if compact else CHIP_WIDE
    pm = QPixmap(W * 2, H * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    true, a = QColor(color), accent(color)
    field = QRectF(0.75, 0.75, W - 1.5, H - 1.5)
    bg = QColor("#20334a" if hover else "#101d30")
    if current:
        bg = QColor(round(bg.red() + (a.red() - bg.red()) * 0.15), round(bg.green() + (a.green() - bg.green()) * 0.15),
                    round(bg.blue() + (a.blue() - bg.blue()) * 0.15))
    p.setPen(QPen(a, 1.5) if current else QPen(QColor("#283b55"), 1))
    p.setBrush(bg)
    p.drawRoundedRect(field, 6, 6)
    if compact:
        sw = QRectF(5, (H - 12) / 2.0 - 1, 12, 12) if labels else QRectF(5, 5, W - 10, H - 12)
        text = QRectF(18, 0, W - 21, H - 3)
        line = QRectF(5, H - 5.5, 12, 2)
    else:
        sw = QRectF(5, 6, 24, 9) if labels else QRectF(5, 6, 24, 20)
        text = QRectF(0, 15, W, 15)
        line = QRectF((W - 12) / 2.0, H - 5.0, 12, 2)
    p.setPen(QPen(QColor("#93a8c6"), 1) if _lum(true) < 0.16 else Qt.NoPen)
    p.setBrush(true)
    p.drawRoundedRect(sw, 3, 3)
    if labels:
        f = QFont("Segoe UI")
        f.setPixelSize(11)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor("#e6f0fc" if used or current else "#c8d6e6"))
        p.drawText(text, Qt.AlignCenter, label)
    if used:
        p.setPen(Qt.NoPen)
        p.setBrush(a)
        p.drawRoundedRect(line, 1, 1)
    p.end()
    _CHIPS[key] = pm
    return pm


_CHIPS: dict = {}
CHIP_WIDE, CHIP_COMPACT = (34, 36), (38, 29)
PALETTE_ONE_ROW = 32 * 36 + 3 * 6 + 12         # width the single row needs
PALETTE_TWO_ROWS = 16 * 38 + 15 * 2 + 9 + 12   # width two rows of sixteen need (647 px of chips)


def _palette_rows(win) -> int:
    """Two rows when the colour bar really has less room than one row needs (for example next to the start bar).
    When even two rows do not fit beside the start bar, the colour bar gets a line of its own."""
    try:
        ps = getattr(win, "palette_scroll", None)
        tb = win.findChild(QToolBar, "palette")
        room = ps.width() if ps is not None and ps.isVisible() and ps.width() > 50 else win.width() - 60
        foot = win.findChild(QToolBar, "foot")
        split = getattr(win, "_pal_split", None)         # (bar that got the line break, window width then)
        if split is not None and win.width() >= split[1] + 40:
            # the window is clearly wider again than when the bars were split: back side by side, two rows
            win._pal_split = None
            win.removeToolBarBreak(split[0])
            return 2
        if room >= PALETTE_ONE_ROW:
            return 1
        if room < PALETTE_TWO_ROWS and tb is not None and foot is not None and foot.isVisible() \
                and not tb.isFloating() and not foot.isFloating() \
                and abs(tb.geometry().center().y() - foot.geometry().center().y()) \
                < max(10, min(tb.height(), foot.height()) // 2):
            right = foot if foot.x() > tb.x() else tb
            win.insertToolBarBreak(right)                       # both shared one line: split them
            win._pal_split = (right, win.width())
        return 2
    except RuntimeError:
        return 1


def _fit_palette(win, pal, rows: int):
    ps = getattr(win, "palette_scroll", None)
    changed = pal.set_rows(rows)
    if pal.grid.spacing() != 2:
        pal.grid.setSpacing(2)
    if ps is not None:
        h = pal.sizeHint().height() + (ps.horizontalScrollBar().sizeHint().height() if rows == 1 else 4)
        if ps.height() != h:
            ps.setFixedHeight(h)
            changed = True
    return changed


def _apply_palette(win, hover=None):
    pal = getattr(win, "palette", None)
    if pal is None:
        return
    try:
        used = {l.index for l in win.doc.used_layers()}
    except Exception:  # noqa: BLE001
        used = set()
    cur = getattr(win, "current_layer", None)
    labels = bool(getattr(pal, "labels", True))
    rows = _palette_rows(win)
    compact = rows == 2
    size = QSize(*(CHIP_COMPACT if compact else CHIP_WIDE))
    per = 16 if compact else 99
    for k, (b, c, label) in enumerate(pal.buttons):
        try:
            state = (k in used, k == cur, b is hover, labels, compact)
            if b.property("chip_state") == repr(state):
                continue
            b.setProperty("chip_state", repr(state))
            b.setIcon(QIcon(_chip_pixmap(c, label, *state)))
            if b.iconSize() != size or not b.styleSheet():
                b.setIconSize(size)
                col = k % per
                gap = (4 if col == 8 else 5 if col == 14 else 0) if compact else (6 if k in (10, 20, 30) else 0)
                b.setFixedSize(size.width() + gap, size.height())      # exact fields, so sixteen fit in 647 px
                b.setStyleSheet("QToolButton { border: none; background: transparent; padding: 0; "
                                f"margin: 0 0 0 {gap}px; }}")
        except (RuntimeError, SystemError):        # the chip is already gone (window closing)
            continue
    _fit_palette(win, pal, rows)


def restyle_palette(win):
    """Layer chips of the glass look."""
    pal = getattr(win, "palette", None)
    if pal is None:
        return
    st = getattr(win, "_chip_state", None)
    if st is None:
        hover = _ChipHover(win)
        timer = QTimer(win)
        timer.setInterval(500)
        timer.timeout.connect(lambda: _apply_palette(win))
        win._chip_state = {"hover": hover, "timer": timer}
        for b, _c, _l in pal.buttons:
            b.installEventFilter(hover)
        timer.start()
        if not getattr(pal, "_glas_pick", False):          # a click shows at once, not at the next tick
            pal._glas_pick = True
            pal.layerPicked.connect(lambda _i: QTimer.singleShot(0, lambda: _apply_palette(win)))
    _apply_palette(win)


# ------------------------------------------------------------------ OLED-style glowing icons (tool rail)
def glow_icon(icon, size: int = 22):
    """The icon itself shines like an OLED symbol: cyan tint plus a soft halo (cheap: 3 pixmaps, made once)."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon, QPainter, QPixmap, QColor
    src = icon.pixmap(QSize(size, size), 2.0)
    out = QPixmap(2 * (size + 10), 2 * (size + 10))
    out.setDevicePixelRatio(2)
    out.fill(Qt.transparent)
    tint = QPixmap(2 * size, 2 * size)
    tint.setDevicePixelRatio(2)
    tint.fill(Qt.transparent)
    tp = QPainter(tint)
    tp.setRenderHint(QPainter.SmoothPixmapTransform)
    tp.drawPixmap(0, 0, size, size, src)
    tp.setCompositionMode(QPainter.CompositionMode_SourceIn)
    tp.fillRect(tint.rect(), QColor(120, 225, 255))
    tp.end()
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    for grow, alpha in ((8, 0.10), (5, 0.16), (2, 0.28)):
        p.setOpacity(alpha)
        p.drawPixmap(5 - grow // 2, 5 - grow // 2, size + grow, size + grow, tint)
    p.setOpacity(1.0)
    p.drawPixmap(5, 5, tint)
    p.end()
    return QIcon(out)


class _IconGlow(QObject):
    """Mouse over a rail button: its symbol (not the button) shines; the neighbours step back."""

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar
        self.cache = {}

    def _buttons(self):
        from PySide6.QtWidgets import QToolButton
        return [b for b in self.bar.findChildren(QToolButton)]

    def eventFilter(self, obj, ev):
        from . import glass
        if glass.REDUCE_EFFECTS:
            return False
        if ev.type() == QEvent.Enter:
            self._set(obj, True)
        elif ev.type() == QEvent.Leave:
            self._set(obj, False)
        return False

    def _set(self, b, on):
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        ic = b.property("_orig_icon")
        if on:
            if ic is None:
                ic = b.icon()
                b.setProperty("_orig_icon", ic)
            key = ic.cacheKey()
            if key not in self.cache:
                self.cache[key] = glow_icon(ic, 22)
            b.setIcon(self.cache[key])
        elif ic is not None:
            b.setIcon(ic)
        for o in self._buttons():
            fx = o.graphicsEffect()
            if not isinstance(fx, QGraphicsOpacityEffect):
                fx = QGraphicsOpacityEffect(o)
                o.setGraphicsEffect(fx)
            fx.setOpacity(1.0 if (not on or o is b) else 0.82)


def rail_glow(bar):
    from PySide6.QtWidgets import QToolButton
    if getattr(bar, "_icon_glow", None) is None:
        bar._icon_glow = _IconGlow(bar)
        for b in bar.findChildren(QToolButton):
            b.installEventFilter(bar._icon_glow)


class NoWheelValues(QObject):
    """Glass rule: the mouse wheel never changes a value (spin box, combo box, slider), anywhere in the app.
    The wheel scrolls the surrounding list or column instead, so scrolling never changes a setting unnoticed.
    And a press of the mouse outside of a number field takes the typed number over (number_field)."""

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.MouseButtonPress and isinstance(obj, QWidget):
            from .number_field import leave_field
            leave_field(obj)                            # before the button acts: a typed number counts already
            return False
        if t == QEvent.FocusOut and ev.reason() == Qt.ActiveWindowFocusReason:
            from .number_field import window_left
            return window_left(obj)                     # the number waits, a STOP over there does not
        if t == QEvent.FocusOut and ev.reason() == Qt.MouseFocusReason:
            from .number_field import left_by_mouse
            left_by_mouse(obj)                          # a button that takes the cursor gets it before its press
            return False
        if t == QEvent.MouseButtonRelease and isinstance(obj, QWidget):
            from .number_field import press_done
            press_done()
            return False
        if t != QEvent.Wheel or not isinstance(obj, QWidget):
            return False
        from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QComboBox, QScrollBar
        x, value = obj, None
        for _ in range(3):                          # the spin box's line edit, the combo's own child widgets
            if x is None:
                break
            if isinstance(x, (QAbstractSpinBox, QComboBox)) or (isinstance(x, QAbstractSlider)
                                                                 and not isinstance(x, QScrollBar)):
                value = x
                break
            if x.isWindow():
                break
            x = x.parentWidget()
        if value is None:
            return False
        p = value.parentWidget()
        while p is not None and not p.isWindow():
            if isinstance(p, QAbstractScrollArea):
                sb = p.verticalScrollBar()
                if sb is not None and sb.maximum() > sb.minimum():
                    from PySide6.QtWidgets import QApplication
                    QApplication.sendEvent(sb, ev)
                break
            p = p.parentWidget()
        return True


_NO_WHEEL = None


def no_wheel_values():
    global _NO_WHEEL
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is not None and _NO_WHEEL is None:
        _NO_WHEEL = NoWheelValues(app)
        app.installEventFilter(_NO_WHEEL)
