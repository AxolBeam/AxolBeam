"""Structure of the glass look: floating panels on the light-spot backdrop, one context bar, one tool rail.

apply(window) builds it once into a new main window, there is no other look.
Every action of a hidden bar stays in a menu or shortcut.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import QDockWidget, QFrame, QToolBar, QWidget

from .side_cards import CONTROL, HOST_WIDTH, SideCards

# icon rows a new layout begins without: the context bar and the menus have the same. "main" (New, Save, Undo ...) is shown.
HIDE_IN_GLAS = ("align", "modifiers", "modes", "arrange_long", "docking")
KEEP_IN_RAIL = ("Verschieben", "Laser zur Auswahl fahren")      # actions that only exist in those rows


class _RailFit(QObject):
    """Tool rail: smaller icons when the window is low, so every tool stays visible (no hidden overflow).
    The padding is set once; on resize only the icon size follows (deferred, so it never feeds back into the resize)."""
    CSS = "QToolButton { padding: 2px; }"

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar
        bar.setStyleSheet(self.CSS)
        self._pending = False
        bar.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize and not self._pending:
            self._pending = True
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self.fit)
        return False

    def fit(self):
        self._pending = False
        bar = self.bar
        try:
            if bar.orientation() != Qt.Vertical:
                return
            n = sum(1 for a in bar.actions() if a.isVisible() and not a.isSeparator())
        except RuntimeError:
            return
        if not n:
            return
        now = bar.iconSize().height()
        around = max(0, bar.sizeHint().height() - n * (now + 8))    # grip, separators and margins, as they really are
        size = max(14, min(22, (bar.height() - around) // n - 8))   # 8 = padding, frame and spacing per button
        if bar.iconSize().height() != size:
            bar.setIconSize(QSize(size, size))


def paint_ground(p: QPainter, w: int, h: int):
    from . import glass
    p.fillRect(0, 0, w, h, QColor("#060911"))
    for cx, cy, rad, col in ((0.2, 0.1, 0.6, QColor(0, 80, 190, 70)), (0.8, 0.95, 0.6, QColor(0, 55, 150, 70)),
                             (0.55, 0.5, 0.35, QColor(40, 90, 160, 30))):
        g = QRadialGradient(QPointF(w * cx, h * cy), w * rad)
        g.setColorAt(0, col)
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, w, h, QBrush(g))


def apply(win):
    """Builds the look into the window, once."""
    if getattr(win, "_glas_state", None) is not None:
        return
    from . import glas_dialog_info, glas_run
    from .glas_widgets import no_wheel_values, rail_glow, restyle_palette
    bars = {t.objectName(): t for t in win.findChildren(QToolBar)}
    st = win._glas_state = {}
    for n in HIDE_IN_GLAS:
        if n in bars:
            bars[n].setVisible(False)
    rail = bars.get("tools")
    if rail is not None:
        rail.setIconSize(QSize(20, 20))
        for src in (bars.get("main"), bars.get("align")):
            for a in src.actions() if src is not None else ():
                if a.text().replace("&", "") in KEEP_IN_RAIL:
                    rail.addAction(a)
    if getattr(win, "canvas_area", None) is not None:
        win.canvas_area.setObjectName("canvas_area")
    if rail is not None:
        rail_glow(rail)
        st["railfit"] = _RailFit(rail)
        st["railfit"].fit()
    _cards_on(win)
    _bar_infos(win)
    no_wheel_values()
    glas_dialog_info.install()
    glas_dialog_info.dark_title_bar(win)
    L = getattr(win, "laser", None)
    if L is not None:
        for b in (L.btn_pause, L.btn_stop, L.btn_start):
            b.setFixedHeight(34)
    _foot_on(win)
    glas_run.install(win)
    _menu_dim_on(win)
    restyle_palette(win)
    _chrome_on(win)
    win.setContentsMargins(10, 4, 10, 8)
    win.update()


MIN_H = {"Schnitte / Ebenen": 300, "Laser": 420, "Bewegen": 300, "Konsole": 240}
CARD_ORDER = (("Schnitte / Ebenen", True), ("Laser", True), ("Bewegen", True), ("Kameras / Overlays", False),
              ("Konsole", False))          # Macros, Shape Properties, Pages: no cards, still in the Window menu
NO_CARD = ("Makros", "Formeigenschaften", "Seiten")
CONTROL_DOCK = "Bewegen"                   # its card goes into the always visible dock "Lasersteuerung"


_EN_NAMES = {"Schnitte / Ebenen": "Cuts / Layers", "Bewegen": "Move", "Konsole": "Console", "Makros": "Macros",
             "Formeigenschaften": "Shape Properties", "Seiten": "Pages", "Kameras / Overlays": "Cameras / Overlays"}


def _docks(win):
    """Docks by their German title; also found by object name, because the early glass start runs before the
    titles are translated (language independent)."""
    out = {d.windowTitle(): d for d in win.findChildren(QDockWidget)}
    by_name = {d.objectName(): d for d in win.findChildren(QDockWidget)}
    for de, en in _EN_NAMES.items():
        if de not in out and en in by_name:
            out[de] = by_name[en]
    return out


def _cards_on(win):
    from .glas_widgets import CardColumn
    st = win._glas_state
    docks = _docks(win)
    col = CardColumn()
    old = st["old_docks"] = []             # their content sits in the cards, they stay hidden
    for title, open_ in CARD_ORDER:
        d = docks.get(title)
        if d is None or d.widget() is None:
            continue
        w = d.widget()
        old.append(d)
        w.setMinimumHeight(MIN_H.get(title, 240))
        from .glas_cards import card_for
        ctitle, body = card_for(win, title, w)
        if body is w:
            from PySide6.QtWidgets import QScrollArea
            panel = w.widget() if isinstance(w, QScrollArea) else w
            own = [w] if isinstance(w, QScrollArea) else []
            if panel is not None:                     # a panel with a scroll area of its own (the camera panel)
                own += panel.findChildren(QScrollArea, options=Qt.FindDirectChildrenOnly)
            for inner_sa in own:
                _one_scroll(inner_sa)
        if title == CONTROL_DOCK:
            st["control_body"] = body
            st.setdefault("dock_card", []).append((d, "control"))
        elif title == "Laser":
            st["laser_body"] = body            # no card of its own: it sits below the layers in the Ebenen card
            st.setdefault("dock_card", []).append((d, "Ebenen"))
        else:
            col.add(ctitle, body, open_)
            st.setdefault("dock_card", []).append((d, ctitle))
        d.hide()
    lb = st.pop("laser_body", None)
    if lb is not None:
        card = next((c for c in col.cards if c.title == "Ebenen"), None)
        if card is not None:


            lay = card.holder.layout()
            lay.addWidget(lb)
            lb.hide()
            lb._hidden_for_good = True
        else:
            col.add("Laserparameter", lb, open_)
    add_card_infos(col)
    for title in NO_CARD:                  # no cards: hidden at the start, shown again from the Window menu
        d = docks.get(title)
        if d is not None:
            old.append(d)
            d.hide()
    ctl, body = None, st.pop("control_body", None)
    from . import glas_controls
    try:
        ctl = glas_controls.make_dock(win, body)
    except Exception:  # noqa: BLE001 - never lose the Move card because of the new dock
        import traceback
        traceback.print_exc()
        if body is not None:                # still inside the except: what was half built holds the body until here
            glas_controls.take_back(body)
            col.add(CONTROL, body, True, always=True)
            body.show()
        for d in win.findChildren(QDockWidget, "glas_control"):
            d.setObjectName("")
            d.hide()
            d.deleteLater()
    host = QDockWidget("Karten", win)
    host.setObjectName("glas_cards")
    host.setTitleBarWidget(QWidget())
    host.setFeatures(QDockWidget.NoDockWidgetFeatures)
    host.setWidget(col)
    if ctl is not None:
        win.addDockWidget(Qt.RightDockWidgetArea, ctl)
        win.splitDockWidget(ctl, host, Qt.Vertical)
        st["control_dock"] = ctl
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, lambda: _size_control(win))
        QTimer.singleShot(500, lambda: _size_control(win))
        st["control_resize"] = _ControlResize(win, host)
        host.installEventFilter(st["control_resize"])
        st["control_need"] = _ControlNeed(win, ctl)
    else:
        win.addDockWidget(Qt.RightDockWidgetArea, host)
    host.setMinimumWidth(HOST_WIDTH)
    st["cards_host"] = host
    _route_dock_toggles(win, col)
    st["side"] = SideCards(win, col, ctl)
    if ctl is not None:                 # each kind of card window knows how many of the other are open
        ctl._float_watch.others = lambda: len(col._floats())
        col.others = lambda: ctl.isFloating()
    show_sides(win)
    from PySide6.QtCore import QTimer
    QTimer.singleShot(0, lambda: _restore_floating(win))


def show_sides(win, hidden=()):
    """The two docks of the right side as they were left: closed by their cross, or away with F12 (object names)."""
    st = win._glas_state
    side, ctl = st["side"], st.get("control_dock")
    if ctl is not None:
        ctl.setVisible(ctl.objectName() not in hidden and not side.closed(CONTROL))
    side.place_host(hidden)


def _restore_floating(win):
    """Cards (and the laser control) that were windows of their own at the last close become windows again."""
    st = getattr(win, "_glas_state", None) or {}
    host = st.get("cards_host")
    try:
        if host is not None and host.widget() is not None:
            host.widget().restore_floating()
        w = getattr(st.get("control_dock"), "_float_watch", None)
        if w is not None and not st["side"].closed(CONTROL):
            w.restore()
        # with F12 on at the last close they stay away, and F12 brings them back with the rest
        import json
        try:
            names = json.loads(win.settings.value("win/side_hidden", "") or "[]") if win.side_hidden() else []
        except (TypeError, ValueError):
            names = []
        # also one that is hidden right now: with no room above STOP it waits for its second look (keep_off_stop)
        away = [d for d in win.findChildren(QDockWidget) if d.objectName() in names]
        for d in away:
            d.hide()
        if away:
            win.remember_side_hidden(win.side_hidden() + away)
        st["side"].sync()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(600, win, lambda: _windows_off_stop(win))       # the main window has its place by now
    except RuntimeError:
        pass


def _windows_off_stop(win):
    st = getattr(win, "_glas_state", None) or {}
    host, ctl = st.get("cards_host"), st.get("control_dock")
    places = [d._place for _c, d in host.widget()._floats().values()] if host is not None else []
    if getattr(ctl, "_float_watch", None) is not None:
        places.append(ctl._float_watch.place)
    for p in places:
        p.keep_off_stop()


def _route_dock_toggles(win, col):
    """Window menu: an old dock whose content now lives in a card opens that card, not an empty dock."""
    st = win._glas_state
    for d, which in st.get("dock_card", []):
        def go(_checked=False, d=d, which=which):
            d.hide()
            if which == "control":
                st["side"].show_card(CONTROL, True)
                return
            card = next((c for c in col.cards if c.title == which), None)
            if card is not None:
                st["side"].show_card(card.title, True)
        d.toggleViewAction().triggered.connect(go)


LOW = 800        # a window lower than this has no room for two rows above the work area: the laser control was cut off


def fit_top_bars(win, low=None):
    """In a low window the file bar and the number fields share one row (what does not fit there is behind the arrow of
    the bar and in the menus). Only these two: with the text bar or another one beside them the rows stay, and so does
    an arrangement the user made. low: None = by the height of the window."""
    import shiboken6
    if not shiboken6.isValid(win) or not (st := getattr(win, "_glas_state", None)):       # a queued call
        return
    main, numeric = win.findChild(QToolBar, "main"), win.findChild(QToolBar, "numeric")
    if main is None or numeric is None:
        return
    if low is None:
        top = {b for b in win.findChildren(QToolBar)
               if not b.isHidden() and not b.isFloating() and win.toolBarArea(b) == Qt.TopToolBarArea}
        low = win.height() < LOW and top == {main, numeric}
    if win.toolBarBreak(numeric):
        st["one_row"] = low
        # beside another bar its last button must not go behind an arrow
        numeric.setMinimumWidth(numeric.sizeHint().width() if low else 0)
        if low:
            win.removeToolBarBreak(numeric)
    elif st.get("one_row") and not low:
        st["one_row"] = False
        numeric.setMinimumWidth(0)
        # only where this function left it: moved by hand in the meantime, it stays where the user put it
        if not numeric.isFloating() and win.toolBarArea(numeric) == win.toolBarArea(main) == Qt.TopToolBarArea \
                and numeric.y() == main.y() and numeric.x() > main.x():
            win.insertToolBarBreak(numeric)


def _bar_infos(win):
    """An (i) at the end of the top bar (position and size) and of the colour bar."""
    from .glas_controls import InfoDot
    for name, key in (("numeric", "numeric_bar"), ("palette", "palette_bar")):
        tb = win.findChild(QToolBar, name)
        if tb is not None:
            tb.addWidget(InfoDot(key))


CARD_INFO = {"Ebenen": "layers_card", "Konsole": "console", "Layers": "layers_card", "Console": "console"}


def add_card_infos(col):
    """Every card explains itself: cards without an (i) of their own get one in the header."""
    from .glas_controls import InfoDot
    for c in col.cards:
        if getattr(c, "_info_btn", None) is None and not c.body.findChildren(InfoDot):
            c.add_info(CARD_INFO.get(c.title, "cards"))


class _GrowFilter(QObject):
    """Keeps the minimum height of an old panel (a scroll area) at the height of its content."""

    def __init__(self, sa):
        super().__init__(sa)
        self.sa = sa

    def eventFilter(self, o, e):
        if e.type() in (QEvent.LayoutRequest, QEvent.Resize, QEvent.Show):
            h = o.sizeHint().height() if o is self.sa.widget() else 0
            if h and self.sa.minimumHeight() != h + 4:
                self.sa.setMinimumHeight(h + 4)
        return False


def _one_scroll(sa):
    """An old panel in a card scrolled by itself next to the column: one scroll bar (the column's) is enough."""
    from PySide6.QtWidgets import QScrollArea
    if not isinstance(sa, QScrollArea) or sa.widget() is None:
        return
    sa.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sa.setFrameShape(QFrame.NoFrame)
    f = _GrowFilter(sa)
    sa._glas_grow = f
    sa.widget().installEventFilter(f)
    sa.setMinimumHeight(sa.widget().sizeHint().height() + 4)


CARDS_MIN = 90                             # px the cards below the laser control keep: a header and a bit to scroll


class _ControlNeed(QObject):
    """The laser control needs another height (the hint comes or goes, its sentence wraps): share out again."""

    def __init__(self, win, ctl):
        from PySide6.QtCore import QTimer
        super().__init__(ctl)
        self.win, self.ctl, self.need = win, ctl, 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.look)
        ctl.widget().widget().installEventFilter(self)

    def look(self):
        need = _control_need(self.ctl)
        if need != self.need:                   # only then: a splitter the user moved stays where it is
            self.need = need
            _size_control(self.win)

    def eventFilter(self, o, e):
        if e.type() == QEvent.LayoutRequest and not self.timer.isActive():
            self.timer.start(30)
        return False


def _control_need(ctl) -> int:
    """The height at which nothing of the laser control is cut off, at its present width."""
    inner = ctl.widget().widget()
    lay = inner.layout()
    lay.activate()
    if lay.hasHeightForWidth():
        return lay.totalHeightForWidth(ctl.widget().viewport().width()) + 2
    return inner.sizeHint().height() + 2


def _size_control(win):
    st = getattr(win, "_glas_state", None) or {}
    ctl, host = st.get("control_dock"), st.get("cards_host")
    from shiboken6 import isValid
    if ctl is None or host is None or not isValid(ctl) or not isValid(host):
        return
    total = max(ctl.height() + host.height(), 300)          # the height the right side really has
    card = getattr(ctl, "card", None)
    if card is not None and card.holder.isHidden():
        want = _control_need(ctl)                                # folded: the header, and what stays in view
    else:
        need = _control_need(ctl)
        if ctl.isFloating():                    # a window of its own only grows: its size is the user's
            if need > ctl.height():
                ctl.resize(ctl.width(), min(need, ctl.screen().availableGeometry().height() - 60))
            return
        # all of it, whatever the hint after an emergency stop adds (B34); the cards below scroll by themselves
        want = min(need, total - CARDS_MIN)                      # no empty strip below
        if want < need:
            want = whole_rows(ctl.widget().widget(), want)
    st["control_total"] = total
    win.resizeDocks([ctl, host], [want, total - want], Qt.Vertical)


def whole_rows(inner, cap: int) -> int:
    """The largest height up to cap at which no button, field or label of the card is cut through."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLabel, QLineEdit, QWidget
    spans = []
    for w in inner.findChildren(QWidget):
        if isinstance(w, (QAbstractButton, QAbstractSpinBox, QComboBox, QLabel, QLineEdit)) \
                and w.isVisibleTo(inner) and w.height() > 4:
            top = w.mapTo(inner, QPoint(0, 0)).y()
            spans.append((top, top + w.height()))
    for y in sorted({b + 6 for _t, b in spans if b + 6 <= cap}, reverse=True):
        if not any(t < y < b for t, b in spans):
            return max(y, 60)
    return cap


class _ControlResize(QObject):
    """The window got another height: share it out between the laser control and the cards again."""

    def __init__(self, win, host):
        super().__init__(host)
        self.win = win

    def eventFilter(self, o, e):
        if e.type() == QEvent.Resize:
            st = getattr(self.win, "_glas_state", None) or {}
            ctl = st.get("control_dock")
            if ctl is not None and abs(ctl.height() + o.height() - st.get("control_total", 0)) > 8:
                from PySide6.QtCore import QTimer
                QTimer.singleShot(60, lambda: _size_control(self.win))
        return False


def _foot_on(win):
    from .glas_widgets import make_foot_toolbar
    st = win._glas_state
    tb = make_foot_toolbar(win)
    win.addToolBarBreak(Qt.BottomToolBarArea)
    win.addToolBar(Qt.BottomToolBarArea, tb)
    tb.toggleViewAction().setVisible(False)       # no menu may offer to switch it off: STOP is on it
    from PySide6.QtCore import QTimer
    pal = win.findChild(QToolBar, "palette")
    if pal is not None:
        win.removeToolBar(pal)
        win.addToolBarBreak(Qt.BottomToolBarArea)
        win.addToolBar(Qt.BottomToolBarArea, pal)
        pal.show()
    QTimer.singleShot(400, win.canvas.fit_again)
    st["foot"] = tb
    from . import glas_controls
    glas_controls.install_mode_icons(win)
    glas_controls.install_text_bar(win)


def show_stop(win):
    ""
    foot = (getattr(win, "_glas_state", None) or {}).get("foot")
    if foot is None:
        return
    if foot.isFloating():
        win.addToolBar(Qt.BottomToolBarArea, foot)
    foot.show()


def _menu_dim_on(win):
    """While a menu is open the work area darkens and blurs a little (focus on the menu)."""
    from PySide6.QtWidgets import QGraphicsBlurEffect
    ca = getattr(win, "canvas_area", None)
    if ca is None:
        return
    st = win._glas_state
    veil = QWidget(ca)
    veil.setStyleSheet("background: rgba(2, 4, 9, 140);")
    veil.hide()
    st["veil"] = veil

    def show():
        veil.setGeometry(ca.rect())
        veil.raise_()
        veil.show()
        fx = QGraphicsBlurEffect(ca)
        fx.setBlurRadius(2.0)
        ca.setGraphicsEffect(fx)

    def hide():
        veil.hide()
        ca.setGraphicsEffect(None)
    for a in win.menuBar().actions():
        m = a.menu()
        if m is not None:
            m.aboutToShow.connect(show)
            m.aboutToHide.connect(hide)


def _chrome_on(win):
    """Connection element in the menu bar, glass menus and glass tooltips."""
    for mod in ("glas_connect", "glas_menus"):
        try:
            getattr(__import__(f"{__package__}.{mod}", fromlist=["install"]), "install")(win)
        except Exception:  # noqa: BLE001
            pass
