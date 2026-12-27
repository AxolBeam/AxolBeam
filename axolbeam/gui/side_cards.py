"""The right side of the window: close a card with its cross, bring it back with the short list in the menu "Fenster".

The laser control holds "laser off" and the hint to the zero run. So it opens by itself when the connection is lost,
when a zero run is needed and while the laser is on, also after F12. STOP does not depend on it: it sits in the bar at
the bottom, which cannot be switched off."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QToolBar

from .texts import bind, t

CONTROL = "Lasersteuerung"
CARDS = ((CONTROL, "cards.control"), ("Ebenen", "cards.layers"), ("Kameras / Overlays", "cards.cameras"),
         ("Konsole", "cards.console"))
KEY_CONTROL = "glas_control_closed"
HOST_WIDTH = 500            # the layer row is one line: it needs this width
STRIP_WIDTH = 22            # what stays of the right side with everything closed: a place for the right click
BARS = ("tools", "palette", "numeric", "main", "align", "modifiers")       # the bars worth a tick; the others come by themselves


class SideCards(QObject):
    def __init__(self, win, column, control):
        super().__init__(win)
        self.win, self.column, self.control = win, column, control
        self.st = column._st
        self.actions: dict[str, QAction] = {}
        self._needed = set()
        self._width = HOST_WIDTH
        column.changed.connect(self.sync)
        if control is not None:
            control.card.make_closable(lambda: self.show_card(CONTROL, False))
            control.visibilityChanged.connect(lambda _on: self.sync())
            control.topLevelChanged.connect(lambda _on: self.sync())

        for area in (column, control.widget() if control is not None else None):
            if area is not None:
                inner = area.widget()
                inner.setContextMenuPolicy(Qt.CustomContextMenu)
                inner.customContextMenuRequested.connect(lambda pos, w=inner: self.free_click(w, pos))
        self._menu()
        self.sync()

    # ------------------------------------------------------------------------------------------------- the menu
    def _menu(self):
        vm = getattr(self.win, "window_menu", None)
        if vm is None:
            return
        docks = getattr(self.win, "docks", {})
        cards = {d for d, _which in self.win._glas_state.get("dock_card", [])}
        panels = {d.toggleViewAction() for d in docks.values()}
        first = next((a for a in vm.actions() if a in panels), None)
        for title, key in CARDS:
            a = QAction(self.win)
            a.setObjectName("card_" + key.split(".")[1])
            a.setCheckable(True)
            bind(a, key)
            a.triggered.connect(lambda on, title=title: self.show_card(title, on))
            vm.insertAction(first, a)
            self.actions[title] = a
        # the panels whose content sits in a card, and the bars nobody needs in this look
        old = [d.toggleViewAction() for d in cards]
        old += [b.toggleViewAction() for b in self.win.findChildren(QToolBar) if b.objectName() not in BARS]
        for a in old:
            a.setVisible(False)
        ours = panels | set(self.actions.values())
        self.menu_actions = [a for a in vm.actions() if a in ours]

    def free_click(self, area, pos):
        if area.childAt(pos) is not None:                   # a card and what is in it have their own right click
            return
        m = QMenu(self.win)
        m.setObjectName("side_menu")
        m.setAttribute(Qt.WA_DeleteOnClose)
        m.addActions(self.menu_actions)
        m.popup(area.mapToGlobal(pos))

    # ------------------------------------------------------------------------------------------------ the state
    def closed(self, title: str) -> bool:
        if self._own_dock(title):
            return str(self.st.value(KEY_CONTROL, "false")).lower() in ("1", "true")
        return title in self.column.closed

    def _own_dock(self, title: str) -> bool:
        """The laser control has a dock of its own. If that could not be built, it is a card of the column that
        cannot be closed (glas_layout)."""
        return title == CONTROL and self.control is not None

    def control_card(self):
        return self.control.card if self.control is not None else \
            next((c for c in self.column.cards if c.title == CONTROL), None)

    def _side_hidden(self) -> list:
        return self.win.side_hidden()

    def dock_of(self, title: str):
        """Where the card is now: the laser control, its own window or the column."""
        if self._own_dock(title):
            return self.control
        own = self.column._floats().get(title)
        return own[1] if own is not None else self.win._glas_state.get("cards_host")

    def shown(self, title: str) -> bool:
        return not self.closed(title) and self.dock_of(title) not in self._side_hidden()

    def sync(self):
        """Ticks and the empty column: with every card closed the column gives its place to the laser control."""
        st = getattr(self.win, "_glas_state", None)
        if not st:
            return
        if not self.running():
            self.place_host([d.objectName() for d in self._side_hidden()])
        for title, a in self.actions.items():
            a.setChecked(self.shown(title))

    def place_host(self, hidden=()):
        """The column: with its cards, not at all beside the laser control alone, or as a narrow strip when nothing is
        left on the right, so that there is still a place for the right click. hidden: names of what F12 has put away."""
        host, ctl = self.win._glas_state.get("cards_host"), self.control
        if host is None or host.objectName() in hidden:
            if host is not None:
                host.hide()
            return
        cards = self.column.has_cards()
        alone = not cards and not hidden and (ctl is None or ctl.isHidden() or ctl.isFloating())
        back = cards and host.maximumWidth() == STRIP_WIDTH
        if alone and host.maximumWidth() != STRIP_WIDTH:
            was = host if host.isVisible() or ctl is None or ctl.isFloating() else ctl
            self._width = max(was.width(), HOST_WIDTH)
        self.column.setMinimumWidth(STRIP_WIDTH if alone else 360)
        host.setMinimumWidth(STRIP_WIDTH if alone else HOST_WIDTH)
        host.setMaximumWidth(STRIP_WIDTH if alone else 16777215)
        self.column.widget().setToolTip(t("cards.strip.tip") if alone else "")
        if host.isHidden() == (cards or alone):
            host.setVisible(cards or alone)
        if back:                                            # as wide as the user had it
            self.win.resizeDocks([host], [self._width], Qt.Horizontal)

    def running(self) -> bool:
        """The run view shows its own bar on the right; the cards come back when it ends."""
        from . import glas_run
        return glas_run.active(self.win)

    def show_card(self, title: str, on: bool):
        win = self.win
        hidden = self._side_hidden()
        if self.running():                                  # its bar with STOP keeps the right side for itself
            self.sync()
            return
        if not on:
            if title == CONTROL and self.control is None:
                pass
            elif title == CONTROL:
                if self.needs_control():
                    win.status_state_text(t("cards.control_stays"))
                    self.sync()
                    return
                self.st.setValue(KEY_CONTROL, True)
                if self.control.isFloating():
                    self.control._float_watch.set_floating(False)
                self.control.hide()
            else:
                self.column.close_card(title)
            self.sync()
            return
        d = self.dock_of(title)
        if d in hidden:                                     # F12 is on: only this part comes back
            hidden.remove(d)
            win.remember_side_hidden(hidden)
        if self._own_dock(title):
            self.st.setValue(KEY_CONTROL, False)
            self.control.show()
            self.control.card.set_open(True)
        else:
            self.column.show_card(title)
            d.show()
        self.sync()

    # ----------------------------------------------------------------------------- the laser control when it counts
    def needs_control(self, of_a_job: bool = True) -> bool:
        """of_a_job: whether the beam of a running job counts too. That of a frame always does."""
        from .glas_widgets import FootBar
        w = self.win
        beam = getattr(w.canvas, "beam_on", False) and (of_a_job or w.framing() or not FootBar.job_running(w))
        return bool(getattr(w, "_firing", False) or getattr(w, "_beam_open", False) or beam or w.need_home())

    def watch(self, lost: bool = False):
        """Called with every status and when the line breaks. Opens once per reason: folding it by hand afterwards
        is allowed, closing only when neither the laser is on nor a zero run is missing. The beam of a job goes on and
        off with every line: that opens nothing, the view stays as it is and STOP is in the start bar."""
        need = {why for why, is_so in (("lost", lost), ("laser or zero run", self.needs_control(False))) if is_so}
        # a new reason opens it again: closed after the line broke, it is back when the zero run is missing afterwards
        card = self.control_card()
        if need - self._needed and card is not None and not self.running():
            if not self.shown(CONTROL):
                self.show_card(CONTROL, True)
            elif card.holder.isHidden():
                card.set_open(True)
        if not self.running():
            self._needed = need


def of(win) -> SideCards | None:
    return (getattr(win, "_glas_state", None) or {}).get("side")
