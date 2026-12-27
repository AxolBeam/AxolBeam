""
from __future__ import annotations

import re

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QFont, QKeySequence, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMenu, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

CYAN = QColor(79, 209, 255)
TEXT = QColor(234, 244, 255)
SOFT = QColor(190, 215, 240, 199)
EDGE = QColor(150, 172, 205, 70)
MONO_FAMILIES = ["Share Tech Mono", "Cascadia Mono", "Consolas"]
ROW_DELAY, ROW_TIME, DIM_OPACITY = 7, 120, 0.84  # keep neighbouring commands readable on hover


def reduced() -> bool:
    from . import glass
    return bool(glass.REDUCE_EFFECTS)


def ignite(t: float) -> tuple[float, float]:
    """Short calm fade-in of a menu row for t in 0..1 -> (opacity, brightness 0..1); a faint flash at the start only."""
    if t <= 0:
        return 0.0, 0.0
    k = min(1.0, t)
    return k * (2 - k), max(0.0, 0.55 * (1.0 - k) ** 2)     # ease-out opacity, soft brightness that dies down


def plain_text(a: QAction) -> tuple[str, str]:
    """Row text without mnemonic and the shortcut text."""
    t = a.text()
    sc = ""
    if "\t" in t:
        t, _, sc = t.partition("\t")
    t = t.replace("&&", "\x00").replace("&", "").replace("\x00", "&")
    if not sc and not a.shortcut().isEmpty():
        sc = a.shortcut().toString(QKeySequence.NativeText)
    return t, sc


class MenuOverlay(QWidget):
    """Paints one open QMenu in the glass look. Transparent for the mouse."""

    def __init__(self, menu: QMenu):
        super().__init__(menu)
        self.menu = menu
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setGeometry(menu.rect())
        self.clock = QElapsedTimer()
        self.clock.start()
        self.fx = not reduced()
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)
        self.n_rows = sum(1 for a in menu.actions() if a.isVisible())
        self.total = ROW_TIME + ROW_DELAY * min(self.n_rows, 12) + 40
        if self.fx:
            self.timer.start()
        menu.hovered.connect(self._hovered)
        self.back = self._backdrop()
        from shiboken6 import isValid
        if not isValid(self):                   # painting the picture behind it can close the menu
            return
        self.show()
        self.raise_()

    def _hovered(self, *_a) -> None:


        try:
            from shiboken6 import isValid
            if isValid(self):
                self.update()
        except Exception:  # noqa: BLE001
            pass

    def _backdrop(self):
        """Real backdrop blur: the part of the main window behind the menu, blurred (Gaussian, saturation 150 %)."""
        if reduced():
            return None
        try:
            from PySide6.QtCore import QPoint, QRect
            win = QApplication.activeWindow()
            if win is None or win is self.menu:
                return None
            tl = win.mapFromGlobal(self.menu.mapToGlobal(QPoint(0, 0)))
            rect = QRect(tl, self.menu.size()).intersected(win.rect())
            if rect.width() < 4 or rect.height() < 4:
                return None
            from . import glass
            img = win.grab(rect).toImage()
            return glass.blur_image(img, 9.0, 1.5)
        except Exception:  # noqa: BLE001 - the menu works without the blur
            return None

    def _tick(self):
        if self.clock.elapsed() > self.total:
            self.timer.stop()
        self.update()

    def _row_state(self, i: int) -> tuple[float, float]:
        if not self.fx or not self.timer.isActive():
            return 1.0, 0.0
        t = (self.clock.elapsed() - ROW_DELAY * min(i, 12)) / ROW_TIME
        return ignite(max(0.0, min(1.0, t))) if t < 1 else (1.0, 0.0)

    def paintEvent(self, _e):
        m = self.menu
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        g = QLinearGradient(0, 0, 0, self.height())
        a = 150 if self.back is not None else 255
        g.setColorAt(0, QColor(24, 39, 63, a))
        g.setColorAt(1, QColor(11, 19, 34, a))
        if self.back is not None:
            p.drawImage(self.rect(), self.back)
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(self.rect()), 3, 3)
        font = QFont(m.font())
        mono = QFont(font)
        mono.setFamilies(MONO_FAMILIES)
        mono.setWeight(QFont.Normal)
        mono.setPointSizeF(max(8.0, font.pointSizeF() - 1.5))
        active = m.activeAction()
        any_active = active is not None and not active.isSeparator()
        for i, a in enumerate((x for x in m.actions() if x.isVisible())):
            geo = QRectF(m.actionGeometry(a))
            if geo.isEmpty():
                continue
            if isinstance(a, QWidgetAction) and a.defaultWidget() is not None:
                continue
            if a.isSeparator():
                y = geo.center().y()
                p.save()
                p.setOpacity(self._row_state(i)[0])
                p.setPen(QPen(QColor(150, 172, 205, 51), 1))
                p.drawLine(QPoint(int(geo.left()) + 10, int(y)), QPoint(int(geo.right()) - 10, int(y)))
                p.restore()
                continue
            op, bright = self._row_state(i)
            hot = a is active and a.isEnabled()
            if any_active and not hot:
                op *= DIM_OPACITY
            if op <= 0.003:
                continue
            p.save()
            p.setOpacity(op)
            row = geo.adjusted(3, 1, -3, -1)
            if hot:
                p.setBrush(QColor(79, 209, 255, 34))
                p.setPen(QPen(QColor(79, 209, 255, 128), 1))
                p.drawRoundedRect(row.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)
            elif bright > 0:
                p.setBrush(QColor(79, 209, 255, int(30 * bright)))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(row, 2, 2)
            text, sc = plain_text(a)
            col = QColor(255, 255, 255) if hot else QColor(TEXT)
            if not a.isEnabled():
                col = QColor(SOFT)
                col.setAlpha(144)
            if bright > 0:
                col = QColor(min(255, col.red() + int(80 * bright)), min(255, col.green() + int(80 * bright)), 255)
            x0 = row.left() + 12
            if a.isCheckable():
                if a.isChecked():
                    p.setPen(QPen(CYAN, 1.8))
                    cx, cy = row.left() + 14, row.center().y()
                    p.drawLine(QPoint(int(cx - 4), int(cy)), QPoint(int(cx - 1), int(cy + 3)))
                    p.drawLine(QPoint(int(cx - 1), int(cy + 3)), QPoint(int(cx + 5), int(cy - 4)))
                x0 = row.left() + 28
            elif not a.icon().isNull():
                pm = a.icon().pixmap(16, 16, QIcon_mode(a.isEnabled()))
                p.drawPixmap(int(row.left() + 8), int(row.center().y() - 8), pm)
                x0 = row.left() + 30
            right = row.right() - 12
            if a.menu() is not None:
                p.setPen(Qt.NoPen)
                p.setBrush(CYAN if hot else SOFT)
                cy = row.center().y()
                from PySide6.QtGui import QPolygonF
                from PySide6.QtCore import QPointF
                p.drawPolygon(QPolygonF([QPointF(right - 6, cy - 4), QPointF(right, cy), QPointF(right - 6, cy + 4)]))
                right -= 14
            if sc:
                p.setFont(mono)
                p.setPen(QColor(79, 209, 255, 230) if hot else QColor(SOFT))
                w = p.fontMetrics().horizontalAdvance(sc)
                p.drawText(QRectF(right - w - 2, row.top(), w + 4, row.height()), Qt.AlignVCenter | Qt.AlignRight, sc)
                right -= w + 18
            f = QFont(font)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.setPen(col)
            if hot:                                    # glow of the row under the mouse
                glow = QColor(79, 209, 255, 70)
                p.setPen(glow)
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    p.drawText(QRectF(x0 + dx, row.top() + dy, right - x0, row.height()), Qt.AlignVCenter | Qt.AlignLeft, text)
                p.setPen(col)
            el = p.fontMetrics().elidedText(text, Qt.ElideRight, int(right - x0))
            p.drawText(QRectF(x0, row.top(), right - x0, row.height()), Qt.AlignVCenter | Qt.AlignLeft, el)
            p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(EDGE, 1))
        p.drawRoundedRect(r, 3, 3)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawLine(QPoint(4, 1), QPoint(self.width() - 5, 1))


def QIcon_mode(enabled: bool):
    from PySide6.QtGui import QIcon
    return QIcon.Normal if enabled else QIcon.Disabled


class Tip(QWidget):
    """Glass shield tooltip: text left, shortcut (mono, cyan) right."""

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setProperty("lw_no_i18n", True)      # the language filter must not remember and restore old tip texts
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 6, 12, 6)
        outer.setSpacing(6)
        self.pic = QLabel()
        self.pic.setStyleSheet("background: transparent;")
        self.pic.hide()
        outer.addWidget(self.pic, 0, Qt.AlignLeft)
        lay = QHBoxLayout()
        lay.setSpacing(8)
        outer.addLayout(lay)
        self.label = QLabel()
        self.label.setStyleSheet("background: transparent; color: #eaf4ff;")
        self.kbd = QLabel()
        kf = QFont()
        kf.setFamilies(MONO_FAMILIES)
        kf.setPointSizeF(9.5)
        self.kbd.setFont(kf)
        self.kbd.setStyleSheet("background: transparent; color: #4fd1ff;")
        lay.addWidget(self.label)
        lay.addWidget(self.kbd)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.hide)
        self.src = None
        self.item = None
        self.watch = QTimer(self)                 # a tip never outlives its widget or the mouse leaving it
        self.watch.setInterval(250)
        self.watch.timeout.connect(self._check)

    def _check(self):
        if not self.isVisible():
            self.watch.stop()
            return
        try:
            src = self.src
            if src is None:
                self.hide()
                return
            under = QApplication.widgetAt(QCursor.pos())
            if under is None or not (under is src or src.isAncestorOf(under) or src.isVisible() and under.isAncestorOf(src)):
                self.hide()
                return
            if not src.isVisible() or not src.window().isActiveWindow():
                self.hide()
        except RuntimeError:                      # the widget is gone
            self.hide()

    def hideEvent(self, e):
        self.watch.stop()
        self.src, self.item = None, None
        self.label.clear()                        # nothing of the old tip can be left over, whatever the screen redraws
        self.kbd.clear()
        self.pic.clear()
        super().hideEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, QColor(26, 42, 68, 245))
        g.setColorAt(1, QColor(12, 20, 36, 240))
        p.setBrush(g)
        p.setPen(QPen(QColor(150, 172, 205, 80), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawLine(QPoint(4, 1), QPoint(self.width() - 5, 1))

    def show_for(self, text: str, kbd: str, pos: QPoint, image=None):
        src, item = self.src, self.item
        if self.isVisible():
            self.hide()
        # a fresh native window for every tip: Windows kept showing the picture of the PREVIOUS tip in the reused
        # window (seen with the real mouse: the text was right, the screen showed the old one)
        if self.testAttribute(Qt.WA_WState_Created):
            self.destroy(True, True)
        self.src, self.item = src, item
        if image is not None:
            self.pic.setPixmap(image)
            self.pic.show()
        else:
            self.pic.hide()
        self.label.setText(text)
        self.kbd.setText(kbd)
        self.kbd.setVisible(bool(kbd))
        self.label.setMaximumWidth(520)
        self.label.setWordWrap(False)
        self.label.adjustSize()
        self.kbd.adjustSize()
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        self.setMinimumSize(0, 0)
        self.resize(lay.sizeHint())               # shrink to THIS text: a short tip must not keep the old width
        scr = QApplication.screenAt(pos) or QApplication.primaryScreen()
        if scr is not None:
            ag = scr.availableGeometry()
            x = min(pos.x() + 4, ag.right() - self.width() - 2)
            y = pos.y() + 18
            if y + self.height() > ag.bottom():
                y = pos.y() - self.height() - 8
            pos = QPoint(max(ag.left(), x), y)
        self.move(pos)
        self.setWindowOpacity(1.0)                # no fade: an invisible half-shown window is what kept old pictures
        self.show()
        self.repaint()
        self.hide_timer.start(12000)

    def _step(self):
        if not self.isVisible():
            return
        self._fade += 1
        self.setWindowOpacity(min(1.0, self._fade / 6.0))
        if self._fade < 6:
            QTimer.singleShot(25, self._step)


_KEY_AT_END = re.compile(r"^(.*?)\s*[\(\[]((?:Strg|Ctrl|Alt|Umschalt|Shift|Cmd|Meta)\+[^()\[\]]+|F\d{1,2}|Entf|Del)[\)\]]\s*$",
                         re.S)


def split_tip(widget: QWidget, text: str) -> tuple[str, str]:
    """Text and shortcut: from '(Strg+Z)' at the end of the text or from the default action of a tool button."""
    m = _KEY_AT_END.match(text)
    if m and "\n" not in m.group(1):
        return m.group(1), m.group(2)
    if isinstance(widget, QToolButton) and widget.defaultAction() is not None:
        sc = widget.defaultAction().shortcut()
        if not sc.isEmpty():
            return text, sc.toString(QKeySequence.NativeText)
    return text, ""


def stays_open(act: QAction) -> bool:
    """A tick of its own: not one choice out of a group (tool, language, view style)."""
    group = act.actionGroup()
    return bool(act.isCheckable() and act.isEnabled() and act.menu() is None
                and (group is None or group.exclusionPolicy() == QActionGroup.ExclusionPolicy.None_))


STOP_GAP = 9                    # free rows and columns between an open menu and STOP


def _stop_places():
    """(what has to stay free above all, the whole bar with it) of the STOP that can be seen; None without one."""
    for win in QApplication.topLevelWidgets():
        if getattr(win, "_glas_state", None) is None or not win.isVisible():
            continue
        run = (getattr(win, "_glas_run", None) or {}).get("bar")
        for b in win.findChildren(QWidget, "glasstop") + ([run.b_stop] if run is not None else []):
            if b.isVisible():
                foot = win._glas_state.get("foot")
                bar = foot if foot is not None and foot.isAncestorOf(b) else b
                return tuple(QRect(w.mapToGlobal(QPoint(0, 0)), w.size()) for w in (b, bar))
    return None


def _free_place(menu: QRect, stop: QRect, bar: QRect, screen: QRect, drop_down: bool) -> QPoint:
    """Where the menu leaves STOP free. It ends above the bar with STOP. A menu of the menu bar stays under its title
    and only moves aside from STOP, and so does one that is too high for the room above the bar. Always on the screen;
    where there is no room at all it still covers STOP (covers_stop)."""
    menu = QRect(QPoint(max(screen.left(), min(menu.x(), screen.right() + 1 - menu.width())),
                        max(screen.top(), min(menu.y(), screen.bottom() + 1 - menu.height()))), menu.size())
    keep = stop.adjusted(-STOP_GAP, -STOP_GAP, STOP_GAP, STOP_GAP)
    if not menu.intersects(keep if drop_down else bar):
        return menu.topLeft()
    up = QPoint(menu.x(), bar.top() - STOP_GAP - menu.height())
    beside = [QPoint(x, menu.y()) for x in (keep.left() - menu.width(), keep.right() + 1)
              if x >= screen.left() and x + menu.width() <= screen.right() + 1]
    beside = min(beside, key=lambda p: abs(p.x() - menu.x()), default=None)
    if not menu.intersects(keep):
        beside = menu.topLeft()
    fits = up.y() >= screen.top()
    if fits and not (drop_down and beside is not None):
        return up
    return beside if beside is not None else QPoint(menu.x(), max(up.y(), screen.top()))


def keep_off_stop(menu: QMenu) -> None:
    ""
    from PySide6.QtWidgets import QMenuBar
    places = _stop_places()
    if places is None:
        return
    title = menu.menuAction()
    drop_down = any(isinstance(w, QMenuBar) for w in title.associatedObjects())
    to = _free_place(menu.geometry(), *places, menu.screen().availableGeometry(), drop_down)
    if to != menu.pos():
        menu.move(to)


def covers_stop(menu: QMenu) -> bool:
    """This menu, or one it was opened from, lies over STOP: then it does not stay open after a tick."""
    places = _stop_places()
    if places is None:
        return False
    return any(isinstance(m, QMenu) and m.isVisible() and (m is menu or m.activeAction() is not None)
               and m.geometry().intersects(places[0]) for m in QApplication.topLevelWidgets())


def _new_backdrop(menu: QMenu) -> None:
    """The window behind an open menu has changed (a card came or went): the blurred picture of it as well."""
    from shiboken6 import isValid
    if not isValid(menu) or not menu.isVisible():
        return
    keep_off_stop(menu)                             # the bar can have moved as well
    if covers_stop(menu):
        while isinstance(QApplication.activePopupWidget(), QMenu) and QApplication.activePopupWidget().close():
            pass
        return
    ov = menu.findChild(MenuOverlay)
    if ov is not None:
        back = ov._backdrop()
        if isValid(ov):
            ov.back = back
            ov.update()


class GlasFx(QObject):
    """Application event filter: menus get the overlay, tooltips become glass shields."""
    WATCH = (QEvent.Show, QEvent.Hide, QEvent.Resize, QEvent.ToolTip, QEvent.Leave, QEvent.MouseButtonPress,
             QEvent.KeyPress, QEvent.Wheel, QEvent.WindowDeactivate, QEvent.MouseMove, QEvent.Enter,
             QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick)

    def __init__(self):
        super().__init__()
        self.tip = Tip()
        self._down = None                # the menu in which the button went down (or was dragged into)
        self._from = QPoint()            # where the mouse was when the last menu opened

    def eventFilter(self, obj, ev):
        try:
            return self._filter(obj, ev)
        except RuntimeError:             # widgets already deleted while the application shuts down
            return False

    def _item_event(self, obj, ev):
        """Tip of an item (menu bar entry, menu line, tab): always ours, never the stale Qt one."""
        from PySide6.QtWidgets import QToolTip
        QToolTip.hideText()
        pos = ev.globalPos() if hasattr(ev, "globalPos") else QCursor.pos()
        key, text = item_tip(obj, pos)
        cur = QApplication.widgetAt(QCursor.pos())
        if not text or (cur is not None and cur is not obj and not obj.isAncestorOf(cur)):
            self.tip.hide()
            return True
        text, kbd = split_tip(obj, text)
        self.tip.src, self.tip.item = obj, key
        self.tip.show_for(text, kbd, pos, None)
        self.tip.watch.start()
        return True

    def _tick_event(self, menu: QMenu, ev) -> bool:
        ""
        t = ev.type()
        if t == QEvent.KeyPress:
            if ev.key() not in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                return False
            act = menu.activeAction()
        else:
            act = menu.actionAt(ev.position().toPoint())
            if t == QEvent.MouseMove:           # drawn into the menu, not only trembled on the opening click
                if ev.buttons() & Qt.LeftButton and \
                        (ev.globalPosition().toPoint() - self._from).manhattanLength() >= QApplication.startDragDistance():
                    self._down = menu
                return False
            if ev.button() != Qt.LeftButton:    # the other buttons switch no tick and leave the menu open
                return act is not None and stays_open(act)
            if t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):  # the second of two quick clicks
                self._down = menu
                return False
            down, self._down = self._down, None
            if down is not menu:            # the release of the click that opened the menu
                return False
        if act is None or not stays_open(act):
            return False
        if t == QEvent.KeyPress and ev.isAutoRepeat():                  # a key held down does not flicker
            return True
        act.trigger()
        QTimer.singleShot(0, lambda: _new_backdrop(menu))
        return True

    def _filter(self, obj, ev):
        t = ev.type()
        if t not in self.WATCH:
            return False
        if isinstance(obj, QMenu) and t == QEvent.ToolTip:
            return self._item_event(obj, ev)
        if isinstance(obj, QMenu) and t in (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.MouseMove,
                                            QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            return self._tick_event(obj, ev)
        if isinstance(obj, QMenu):
            if t == QEvent.Show:
                self._from = QCursor.pos()
                keep_off_stop(obj)              # before it is on the screen
                ov = obj.findChild(MenuOverlay)
                if ov is not None:
                    ov.deleteLater()
                MenuOverlay(obj)
            elif t == QEvent.Resize:
                ov = obj.findChild(MenuOverlay)
                if ov is not None:
                    ov.setGeometry(obj.rect())
            elif t == QEvent.Hide:
                ov = obj.findChild(MenuOverlay)
                if ov is not None:
                    ov.timer.stop()
                    ov.deleteLater()
            return False
        if t in (QEvent.MouseMove, QEvent.Enter):
            # a shown tip belongs to the widget under the mouse and to nothing else: any move onto another widget
            # hides it at once (the old tip must never stay over the next button)
            if self.tip.isVisible() and isinstance(obj, QWidget) and not isinstance(obj, Tip):
                src = self.tip.src
                try:
                    if src is None or not (obj is src or src.isAncestorOf(obj) or obj.isAncestorOf(src)):
                        self.tip.hide()
                    elif obj is src and self.tip.item is not None and t == QEvent.MouseMove:
                        if item_tip(obj, QCursor.pos())[0] != self.tip.item:       # the next item of the same bar
                            self.tip.hide()
                except RuntimeError:
                    self.tip.hide()
            return False
        if t == QEvent.ToolTip and isinstance(obj, QWidget) and item_tip(obj, QPoint(0, 0))[0] is not None:
            return self._item_event(obj, ev)
        if t == QEvent.ToolTip and isinstance(obj, QWidget) and not isinstance(obj, Tip):
            pos = ev.globalPos() if hasattr(ev, "globalPos") else obj.mapToGlobal(QPoint(0, obj.height()))
            # only the widget really under the mouse speaks: a tip of a foreign widget (e.g. a layer row) must never
            # appear over another symbol
            orig = obj
            under = QApplication.widgetAt(pos)
            if under is not None and under is not obj and not obj.isAncestorOf(under):
                obj = under
            cur = QApplication.widgetAt(QCursor.pos())       # the tip is late: the mouse may be on another widget now
            _tiplog(orig, under, cur, obj, pos)
            if cur is not None and cur is not obj and not obj.isAncestorOf(cur) and not cur.isAncestorOf(obj):
                self.tip.hide()
                return not _native_items(orig)
            w = obj
            text = w.toolTip()
            while not text and w.parentWidget() is not None and not w.isWindow() and not _own_tip_only(w):
                w = w.parentWidget()
                text = w.toolTip()
                if text and not _tip_for_children(w):
                    text = ""
                    break
            if not text:
                self.tip.hide()
                return not _native_items(orig)
            text, kbd = split_tip(obj, text)
            self.tip.src, self.tip.item = obj, None
            img = None
            kind = obj.property("tip_image") if isinstance(obj, QWidget) else None
            if kind:
                from .glas_examples import before_after
                img = before_after(str(kind), obj.devicePixelRatioF())
            self.tip.show_for(text, kbd, pos, img)
            self.tip.watch.start()
            return True
        if t in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.Wheel, QEvent.WindowDeactivate):
            if self.tip.isVisible():
                self.tip.hide()
        return False


def _remote_session() -> bool:
    """Remote desktop: fading layered windows leave ghosts there, so tips appear without a fade."""
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetSystemMetrics(0x1000))     # SM_REMOTESESSION
    except Exception:  # noqa: BLE001
        return False


def item_tip(obj: QWidget, gpos: QPoint):
    """(key, text) of the item under the mouse in widgets that hold items instead of child widgets (menu bar, menu,
    tab bar); (None, '') for any other widget. The key changes with the item, so a tip never outlives its item."""
    from PySide6.QtWidgets import QMenuBar, QTabBar
    loc = obj.mapFromGlobal(gpos)
    if isinstance(obj, QMenuBar):
        a = obj.actionAt(loc)
        if a is None:
            return ("none", ""), ""
        t = a.toolTip()
        return ("a", id(a)), ("" if t.replace("&", "") == a.text().replace("&", "") else t)
    if isinstance(obj, QMenu):
        a = obj.actionAt(loc)
        if a is None:
            return ("none", ""), ""
        t = a.toolTip()
        return ("a", id(a)), ("" if t.replace("&", "") == a.text().replace("&", "") else t)
    if isinstance(obj, QTabBar):
        i = obj.tabAt(loc)
        return ("t", i), (obj.tabToolTip(i) if i >= 0 else "")
    return None, ""


def _tiplog(*ws):
    """LASERWERK_TIPLOG=1: every tooltip decision goes to ~/laserwerk_tips.log (for hunting wrong tips)."""
    import os
    if not os.environ.get("LASERWERK_TIPLOG"):
        return
    def d(w):
        if isinstance(w, QWidget):
            return f"{type(w).__name__}#{w.objectName()}[{w.toolTip()[:30]!r}]"
        return repr(w)
    try:
        with open(os.path.join(os.path.expanduser("~"), "laserwerk_tips.log"), "a", encoding="utf-8") as f:
            f.write(" | ".join(d(w) for w in ws) + f" | cursor={QCursor.pos().x()},{QCursor.pos().y()}\n")
    except Exception:  # noqa: BLE001
        pass


def _native_items(w: QWidget) -> bool:
    """Item views keep Qt's own item tips (the glass tip cannot tell their items apart); everything else is ours.
    Letting the event through for any other widget made Qt show the tip of the OLD widget at the new place."""
    from PySide6.QtWidgets import QAbstractItemView, QAbstractScrollArea
    p = w
    while p is not None:
        if isinstance(p, QAbstractItemView):
            return True
        p = p.parentWidget()
    return False


def _own_tip_only(w: QWidget) -> bool:
    """Buttons and toolbar widgets only show their own tip, never the one of a container."""
    from PySide6.QtWidgets import QAbstractButton, QToolBar
    return isinstance(w, (QAbstractButton, QToolBar))


def _tip_for_children(w: QWidget) -> bool:
    """A container may pass its tip on to plain child widgets (labels) only when it says so (property tip_children)."""
    return bool(w.property("tip_children"))


def _window_menu(win):
    for a in win.menuBar().actions():
        if a.menu() is not None and a.text().replace("&", "") in ("Window", "Fenster"):
            return a.menu()
    return None


def _truthy(v) -> bool:
    return str(v).lower() in ("1", "true", "yes", "on")


def set_reduce(win, on: bool, save: bool = True):
    from . import glass
    glass.REDUCE_EFFECTS = bool(on)
    from PySide6.QtWidgets import QApplication
    for widget in QApplication.allWidgets():
        sync = getattr(widget, "sync_effects", None)
        if callable(sync):
            sync()
    if save and getattr(win, "settings", None) is not None:
        win.settings.setValue("glas_reduce_effects", bool(on))
    win.update()


def set_mode_fx(win, on: bool, save: bool = True):
    from . import glass
    glass.MODE_FX = bool(on)
    if save and getattr(win, "settings", None) is not None:
        win.settings.setValue("glas_mode_fx", bool(on))
    cv = getattr(win, "canvas", None)
    if cv is not None:
        for it in list(getattr(cv, "items_by_id", {}).values()):
            if hasattr(it, "fx_mode"):
                lay = cv.doc.layer(it.shape_ref.layer)
                it.fx_mode = (lay.mode, float(lay.max_power)) if on else None
        if hasattr(cv, "_schedule_fills"):
            cv._schedule_fills()
        if on and hasattr(cv, "fx_play"):
            cv.fx_play()
        cv.viewport().update()


_fx: GlasFx | None = None


def install(win):
    st = getattr(win, "_glas_menus", None)
    if st is not None:
        return
    global _fx
    if _fx is None:                                 # one for the whole program, not one more with every window
        _fx = GlasFx()
        QApplication.instance().installEventFilter(_fx)
        # our own lighting-up; the one of Windows would first show the menu where it is not going to stay
        QApplication.setEffectEnabled(Qt.UI_AnimateMenu, False)
    st = {"fx": _fx}
    win._glas_menus = st
    from . import glass
    if getattr(win, "settings", None) is not None:
        glass.REDUCE_EFFECTS = _truthy(win.settings.value("glas_reduce_effects", False))
    vm = _window_menu(win)
    if vm is not None:
        act = QAction("Effekte reduzieren", win)
        act.setObjectName("glas_reduce_effects")
        act.setCheckable(True)
        act.setChecked(glass.REDUCE_EFFECTS)
        from .tips import tip as _tipf
        _tipf(act, "Turns off glow, the lighting-up of menu rows and blur (for weak computers)",
              "Schaltet Leuchten, Zünden der Menüzeilen und Weichzeichner ab (für schwache Rechner)")
        act.toggled.connect(lambda on: set_reduce(win, on))
        vm.addSeparator()
        vm.addAction(act)
        # separate switch: the mode effects on the work area (cut spark, engrave lines); off = plain layer colour
        glass.MODE_FX = _truthy(win.settings.value("glas_mode_fx", True)) if getattr(win, "settings", None) is not None else True
        mact = QAction("Modus-Effekte auf der Arbeitsfläche", win)
        mact.setObjectName("glas_mode_fx")
        mact.setCheckable(True)
        mact.setChecked(glass.MODE_FX)
        _tipf(mact, "Shows on the work area what the layer does: cutting with a light spot, filling with a line "
                    "pattern. Off = only the layer colour as before.",
              "Zeigt auf der Fläche, was die Ebene tut: Schneiden mit Lichtpunkt, Füllen mit Zeilenmuster. "
              "Aus = nur die Ebenenfarbe wie bisher.")
        mact.toggled.connect(lambda on: set_mode_fx(win, on))
        vm.addAction(mact)
        st.update(menu=vm, action=act, mode_action=mact)
