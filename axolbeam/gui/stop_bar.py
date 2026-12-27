""
from __future__ import annotations

import time

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QSpacerItem, QWidget)
from shiboken6 import isValid

from .texts import t

DRIVES = ("Jog", "Run", "Home", "Hold")
KEYS = (Qt.Key_Pause, Qt.Key_Cancel)
LOOK_MS = 200
DRIVES_S = 0.7          # a tap on an arrow is over before that: no STOP comes and stays for it
ACTS = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.KeyPress, QEvent.Shortcut)       # what opens a file window
SAYS = ("stopbar.running", "stopbar.beam", "stopbar.over", "hint.beam_doubt", "hint.lost.beam", "pad.stopped.home",
        "pad.stop.failed", "pad.stop.unsure")


class _Host:
    """What the STOP of a strip needs to know of the main window."""

    def __init__(self, win, since: float):
        self.win, self.since = win, since

    def driver(self):
        return self.win.drv_now()                   # only looks: _drv() would set the travel limits anew

    def stop_job(self):
        if getattr(self.win, "_stop_at", 0.0) < self.since:         # not when the STOP of an assistant did it already
            self.win.stop_job()


class Strip(QFrame):
    LOUD = ("QFrame#stopstrip { background: #2a0f16; border-bottom: 1px solid #ff5a68; }"
            "QFrame#stopstrip QLabel { color: #ffd9dc; background: transparent; }")
    WIDTH = 460

    def __init__(self, bar, parent: QWidget):
        super().__init__(parent)
        from .camera_panel import stop_button
        self.setObjectName("stopstrip")
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 6, 12, 6)
        self.say = QLabel("")
        self.say.setWordWrap(True)
        h.addWidget(self.say, 1)
        self.b_stop = stop_button(None)
        self.b_stop.setObjectName("strip_stop")
        self.b_stop.pressed.disconnect()
        self.b_stop.pressed.connect(bar.stop)
        self.b_stop.setFocusPolicy(Qt.NoFocus)          # Enter and the space bar stay with the window
        h.addWidget(self.b_stop)
        keep = self.b_stop.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.b_stop.setSizePolicy(keep)
        self.b_stop.hide()
        self.loud = False
        text = self.WIDTH - 24 - h.spacing() - self.b_stop.sizeHint().width()
        self.setMinimumWidth(self.WIDTH)
        self.setMinimumHeight(12 + max([self.b_stop.sizeHint().height()] + [
            self.fontMetrics().boundingRect(QRect(0, 0, text, 999), Qt.TextWordWrap, t(k)).height() for k in SAYS]))

    def tell(self, text: str) -> None:
        """From the first word on it stays red until the window closes: what became of a STOP is still to be read."""
        if not self.loud:
            self.loud = True
            self.setStyleSheet(self.LOUD)
            self.b_stop.show()
            if self.parentWidget().layout() is None or self.parentWidget().layout().menuBar() is not self:
                self.show()
                self.raise_()
        self.say.setText(text)


def _put(bar, dlg: QWidget) -> Strip:
    """On top of what the window shows; the window grows by that much and stays on the screen."""
    strip = Strip(bar, dlg)
    lay, need = dlg.layout(), strip.sizeHint().expandedTo(strip.minimumSize())
    if lay is None or lay.menuBar() is not None:        # nothing to make room with: over the upper edge
        strip.setMinimumWidth(0)
        strip.setGeometry(0, 0, dlg.width(), need.height())
        strip.hide()                                    # until there is something to say
        return strip
    fixed = dlg.minimumSize() == dlg.maximumSize()
    size = dlg.size()
    lay.setMenuBar(strip)
    strip.show()
    if isinstance(dlg, QMessageBox) and isinstance(lay, QGridLayout):       # reckons its size anew, from its rows only
        lay.addItem(QSpacerItem(need.width(), 0), lay.rowCount(), 0, 1, lay.columnCount())
    if dlg.isVisible():
        size.setHeight(size.height() + need.height())
        size.setWidth(max(size.width(), need.width()))
        title = max(0, dlg.frameGeometry().height() - dlg.height())
        size.setHeight(min(size.height(), dlg.screen().availableGeometry().height() - title))      # a small screen
        (dlg.setFixedSize if fixed else dlg.resize)(size.expandedTo(dlg.minimumSizeHint()))
        room, frame = dlg.screen().availableGeometry(), dlg.frameGeometry()
        if frame.bottom() > room.bottom():
            up = frame.bottom() - room.bottom()
            dlg.move(dlg.x(), max(room.top(), dlg.y() - up))
    lay.activate()
    return strip


class _Filter(QObject):
    """One for the whole application: it sees every event, a second one would cost the same again."""

    def __init__(self, app):
        super().__init__(app)
        self.bars: list = []
        self.files = QTimer(self)
        self.files.setInterval(LOOK_MS)
        self.files.timeout.connect(self._files_back)
        app.installEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        kind = ev.type()
        if kind in ACTS:                                # now, not with the next report: a zero run may bring none for long
            for b in self.alive():
                b.file_windows(b.busy())
        if kind == QEvent.KeyPress:
            if ev.key() in KEYS and ev.modifiers() & Qt.ControlModifier:
                bars = [b for b in self.alive() if b.win.isVisible()]
                for b in bars if not ev.isAutoRepeat() else ():
                    b.stop()
                return bool(bars)
        elif kind in (QEvent.Show, QEvent.Hide, QEvent.EnabledChange) and isinstance(obj, QPushButton) \
                and obj.objectName() != "strip_stop" and obj.text() == t("pad.stop") and obj.window().isModal():
            for b in self.alive():                      # another page of an assistant: one STOP, at once
                b.look()
        elif kind == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow() and obj.isModal():
            for b in self.alive():
                QTimer.singleShot(0, b, b.look)         # as soon as it stands
                b.timer.start()
        return False

    def _files_back(self) -> None:
        """By its own clock, not one of a window: no report comes any more once the link is lost or the window is gone."""
        if not any(b.busy() for b in self.alive()):
            self.files.stop()
            own_file_windows(False)

    def alive(self) -> list:
        self.bars = [b for b in self.bars if isValid(b)]
        return self.bars


_filter: _Filter | None = None


class StopBar(QObject):
    def __init__(self, win):
        global _filter
        super().__init__(win)
        self.win = win
        self.timer = QTimer(self)
        self.timer.setInterval(LOOK_MS)
        self.timer.timeout.connect(self.look)
        self._drives_since, self._stood = None, False
        self._good = True
        self._said = self._said_of = None               # what became of the last STOP, and of what it was
        if _filter is None or not isValid(_filter):
            _filter = _Filter(QApplication.instance())
        _filter.bars.append(self)

    def running(self) -> str:
        """The sentence for the strip: a job or a frame, or a beam that is or may be on. "" when STOP has nothing to do."""
        w = self.win
        d = w.drv_now()                                 # only looks: _drv() would set the travel limits anew
        if d is None:
            return ""
        if d.busy is True or getattr(w, "_frame_loop", False):      # the loop also between two of its rounds
            return t("stopbar.running")
        asked = getattr(w, "_fire_check", None) is not None     # goes on as soon as its check says yes
        return t("stopbar.beam") if asked or self._beam(d) else ""

    def _beam(self, d) -> bool:
        """On, or nobody has confirmed that it is off."""
        from .head_pad import kept_back
        w = self.win
        beam = (getattr(w, "_firing", False), getattr(w, "_beam_open", False), getattr(w, "_fire_fault", False),
                getattr(w.canvas, "beam_on", False), d._beam_possible() if hasattr(d, "_beam_possible") else False)
        return any(b is True for b in beam) or kept_back(d) == t("hint.beam_doubt")

    def driving(self) -> bool:
        """The head drives without a job: arrows, zero run, camera. A scan counts from its first drive to its last photo.
        Kept apart from running(): the STOP of an assistant ends such a drive by itself, without a reset."""
        from .head_pad import link_gone
        w = self.win
        d = w.drv_now()
        if d is None or link_gone(w):                   # the last report of a drive is old
            return False
        return bool(getattr(d, "homing_active", False) is True
                    or str(getattr(getattr(d, "status", None), "state", "") or "").startswith(DRIVES)
                    or w.search_blocks(d))

    def _why(self) -> str:
        """For the strip. A drive only once it has lasted a moment, a zero run at once: that is no tap."""
        now = time.monotonic()
        if not self.driving():
            self._drives_since = None
        elif self._drives_since is None:
            self._drives_since = now
        homing = getattr(self.win.drv_now(), "homing_active", False) is True and self._drives_since is not None
        long = homing or self._drives_since is not None and now - self._drives_since >= DRIVES_S
        return self.running() or (t("stopbar.driving") if long else "")

    def look(self) -> None:
        shut = [w for w in QApplication.topLevelWidgets() if w.isModal() and w.isVisible()]
        if not shut:
            self.timer.stop()
            self._drives_since = None
            if self._good:                              # nobody was there to see it out: not a word on what comes next
                self._said = None
            return
        if self.win.drv_now() is None:                  # the link is gone: nobody knows what the machine does
            for strip in filter(None, map(self.strip, shut)):
                if strip.loud:
                    strip.tell(self._line(""))
            return
        why = self._why()
        drives = self.driving()
        self._stood = self._stood or not drives
        if self._said is not None and (self._said_of != self._what() or self._stood and drives):    # a new job, beam or drive
            self._said = None
        from .first_drive import has_stop
        for w in shut:
            strip, own = self.strip(w), has_stop(w)
            if strip is None and not own:
                strip = _put(self, w)
            if strip is None:
                continue
            if why or strip.loud:
                strip.tell(self._line(why))
            if w.layout() is not None and w.layout().menuBar() is strip or own or strip.loud:
                strip.setVisible(not own)               # never two of them

    def _line(self, why: str) -> str:
        """What the strip says. First whether the beam may be on: that is never covered by an older "stopped" or by
        "nothing runs". As long as a reset is not answered nothing drives any more: then also the way out."""
        from .head_pad import kept_back, link_gone
        d = self.win.drv_now()
        if d is None or link_gone(self.win) and not d.busy:     # nobody knows what the machine does
            if getattr(self.win, "_beam_unknown", False) is True or d is not None and self._beam(d):      # at the Pi
                return t("hint.lost.beam")
            return self._said if self._said and not self._good else t("hint.lost")      # a STOP that failed: press it
        kept = kept_back(d)
        if kept == t("hint.beam_doubt"):
            return kept
        if kept == t("hint.reset"):
            home = [t("stopbar.home_after")] if self.win.homes() is not False else []
            return " ".join(([self._said] if self._said and not self._good else []) + [kept] + home)
        if self._said and (not self._good or why != t("stopbar.beam")):
            return self._said
        return why or t("stopbar.over")

    @staticmethod
    def strip(dlg):
        """Its own, not that of a window that was opened from it."""
        return next((s for s in dlg.findChildren(QFrame, "stopstrip") if s.window() is dlg), None)

    # ------------------------------------------------------------------------------------------------- the one STOP
    def _what(self) -> tuple:
        d = self.win.drv_now()
        return (id(d), id(getattr(d, "_job", None)), id(getattr(self.win, "_beam_token", None)),
                getattr(d, "drive_count", 0))

    def _assistant(self):
        """(the STOP of the assistant in front, whether it is the window in front itself). A question of an assistant has
        none, then the one behind it: the assistant has to know."""
        from .first_drive import own_stop
        front = QApplication.activeModalWidget() or QApplication.activeWindow()
        w = front
        while w is not None and w is not self.win:
            b = own_stop(w)
            if b is not None:
                return b, w is front
            w = w.parentWidget().window() if w.parentWidget() is not None else None
        for w in reversed([x for x in QApplication.topLevelWidgets() if x.isModal() and x.isVisible()]):
            b = own_stop(w)
            if b is not None:
                return b, False
        return None, False

    def stop(self) -> None:
        """Ctrl+Pause and the STOP of every strip."""
        from .camera_panel import _stop_whole
        since, w = time.monotonic(), self.win
        b, in_front = self._assistant()
        if b is not None:
            resets = getattr(w.drv_now(), "_stop_no", None)
            b.click()
            if resets != getattr(w.drv_now(), "_stop_no", None):       # that was the whole STOP: one press, one reset
                since = 0.0
            if in_front and not (self.running() and getattr(w, "_stop_at", 0.0) < since):       # it stopped all there is
                return
        self._said_of, self._stood = self._what(), False
        _stop_whole(_Host(w, since), self, self._say)

    def _say(self, text: str, good: bool) -> None:
        self._said, self._good = text, good
        self.look()

    # ---------------------------------------------------------------------------------------------- the file windows
    def file_windows(self, busy: bool) -> None:
        """Asked with every report of the controller and with every click and key, before a file window opens."""
        if busy:
            own_file_windows(True)
            if not _filter.files.isActive():
                _filter.files.start()

    def busy(self) -> bool:
        """Something STOP has to be in reach for, a dot or Fire from the click on too. A job at the Pi goes on without the link."""
        d = self.win.drv_now()
        return d is not None and bool(d.busy or self.running() or self.driving())


def own_file_windows(on: bool) -> None:
    if QCoreApplication.testAttribute(Qt.AA_DontUseNativeDialogs) != on:
        QCoreApplication.setAttribute(Qt.AA_DontUseNativeDialogs, on)


class _KeepOff(QObject):
    """While something runs, help that was moved over the STOP (or the STOP that moved under it) gives way."""

    def __init__(self, win, dlg):
        super().__init__(dlg)
        self.win, self.dlg = win, dlg
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.look)
        self.timer.start(LOOK_MS)

    def look(self) -> None:
        from .glas_menus import _stop_places
        places = _stop_places() if self.dlg.isVisible() and (
            self.win.stop_bar.running() or self.win.stop_bar.driving()) else None
        if places is None:
            return
        stop, at, room = places[0], self.dlg.frameGeometry(), self.dlg.screen().availableGeometry()
        room = room.united(self.win.frameGeometry())
        if not at.intersects(stop):
            return
        ax = max(room.left(), min(at.x(), room.right() + 1 - at.width()))
        ay = max(room.top(), min(at.y(), room.bottom() + 1 - at.height()))
        for x, y in ((ax, stop.top() - at.height()), (stop.left() - at.width(), ay), (stop.right() + 1, ay),
                     (ax, stop.bottom() + 1)):
            if room.contains(QRect(QPoint(x, y), at.size())):
                self.dlg.move(x, y)
                return
        self.dlg.close()                                # no place without covering it


def show_beside(win, dlg) -> None:
    """Help that shuts nothing: STOP and everything else stay in reach. It opens above STOP."""
    if QApplication.activeModalWidget() is not None:    # opened from a window that shuts the others: it would be dead
        dlg.exec()
        return
    dlg.setAttribute(Qt.WA_DeleteOnClose)
    from .glas_menus import _stop_places
    top = win.canvas.mapToGlobal(win.canvas.rect().topLeft())
    room, stop = QRect(top, win.canvas.size()), _stop_places()
    if stop is not None:
        room.setBottom(min(room.bottom(), stop[0].top()) - 40)      # 40: its title bar
    dlg.resize(dlg.width(), max(dlg.minimumSizeHint().height(), min(dlg.height(), room.height())))
    dlg.move(top)
    dlg.show()
    dlg.raise_()
    _KeepOff(win, dlg)
