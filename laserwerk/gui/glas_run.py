""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDockWidget, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                               QPushButton, QSizePolicy, QToolBar, QVBoxLayout, QWidget)
from shiboken6 import isValid

WIDTH = 330
CONSOLE_LINES = 80
KEY = "glas_run_view"


def _t(de: str) -> str:
    from .glas_widgets import _t as t
    return t(de)


def _truthy(v) -> bool:
    return str(v).lower() in ("1", "true", "yes", "on")


def enabled(win) -> bool:
    s = getattr(win, "settings", None)
    return _truthy(s.value(KEY, False)) if s is not None else False


def active(win) -> bool:
    return getattr(win, "_glas_run", None) is not None


# ------------------------------------------------------------------ camera picture
class CamView(QLabel):
    """One camera picture; the feed is started with the run mode and released when it ends."""

    def __init__(self, cam, big: bool):
        super().__init__()
        self.cam = cam
        self.big = big
        self.feed = None
        self.count = -1
        self.setObjectName("runcam")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(110 if big else 70)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)     # grows with the panel and the splitter
        self.setStyleSheet("background: rgba(8, 14, 26, 200); border: 1px solid rgba(148,163,184,60); "
                           "color: #9fb4d4; font-size: 11px;")
        self.setText(self.cam.name)
        try:
            from ..camera.live import feed
            self.feed = feed(cam.source).start()
        except Exception:  # noqa: BLE001
            self.feed = None
            self.setText(f"{cam.name}\n" + _t("kein Bild"))

    def tick(self):
        f = self.feed
        if f is None or f.frame is None or f.count == self.count:
            return
        self.count = f.count
        img = f.frame
        try:
            k = max(1, img.shape[1] // (self.width() * 2 or 640))
            small = img[::k, ::k]
            from ..camera.capture import array_to_qimage
            q = array_to_qimage(small)
            from PySide6.QtGui import QPixmap
            self.setPixmap(QPixmap.fromImage(q).scaled(self.size(), Qt.KeepAspectRatio, Qt.FastTransformation))
        except Exception:  # noqa: BLE001
            pass

    def release(self):
        if self.feed is not None:
            try:
                self.feed.release()
            except Exception:  # noqa: BLE001
                pass
            self.feed = None


# ------------------------------------------------------------------ command bar
class CommandBar(QFrame):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("card")
        self.setMinimumWidth(WIDTH)
        L = win.laser
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        head = QLabel(_t("BEFEHLSLEISTE"))
        head.setObjectName("soft")
        v.addWidget(head)
        # cameras: head camera big, the others small
        cams = self._cameras()
        self.cams: list[CamView] = []
        if cams:
            grid = QGridLayout()
            grid.setSpacing(6)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            for i, c in enumerate(cams):
                cv = CamView(c, big=(i == 0))
                self.cams.append(cv)
                if i == 0:
                    grid.addWidget(cv, 0, 0, 1, 2)
                else:
                    grid.addWidget(cv, 1 + (i - 1) // 2, (i - 1) % 2)
            self.cam_box = QWidget()
            self.cam_box.setLayout(grid)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setRowStretch(0, 3)
            grid.setRowStretch(1, 2)
        else:
            self.cam_box = None
            none = QLabel(_t("Keine Kamera eingerichtet"))
            none.setObjectName("soft")
            none.setAlignment(Qt.AlignCenter)
            none.setMinimumHeight(60)
            v.addWidget(none)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        v.addWidget(self.bar)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(CONSOLE_LINES + 5)
        self.console.setStyleSheet("font-family: Consolas, monospace; font-size: 12px; color: #9fe2ff; "
                                   "background: rgba(0,0,0,90); border: 1px solid rgba(148,163,184,60);")
        self.console.setMinimumHeight(70)
        # cameras and console share the height; the divider between them can be dragged
        from PySide6.QtWidgets import QSplitter
        self.split = QSplitter(Qt.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(8)
        if self.cam_box is not None:
            self.split.addWidget(self.cam_box)
            self.split.setStretchFactor(0, 3)
        self.split.addWidget(self.console)
        self.split.setStretchFactor(self.split.count() - 1, 1)
        v.addWidget(self.split, 1)
        row = QHBoxLayout()
        row.setSpacing(8)
        from .glas_widgets import _btn
        from .number_field import at_once
        self.b_pause = _btn("Pause", "pause", "Pause the job; press again to resume",
                            "Auftrag anhalten; nochmal drücken zum Weiterfahren", "warn")
        at_once(self.b_pause).clicked.connect(lambda: L.btn_pause.click())
        self.b_frame = _btn("Rahmen", "frame", "Trace the frame (not while a job runs)",
                            "Rahmen abfahren (nicht während ein Auftrag läuft)")
        from .fresh_button import unless_stopped
        unless_stopped(self.b_frame, lambda: L.btn_frame.click())
        from .glas_controls import BTN_QSS
        for b in (self.b_pause, self.b_frame):       # same look as the buttons of the start bar
            b.setObjectName("glasbtn")
            b.setStyleSheet(BTN_QSS)
        row.addWidget(self.b_pause, 1)
        row.addWidget(self.b_frame, 1)
        v.addLayout(row)
        self.b_stop = QPushButton(_t("STOPP"))
        self.b_stop.setObjectName("danger")
        self.b_stop.setMinimumHeight(58)
        self.b_stop.setCursor(Qt.PointingHandCursor)
        self.b_stop.setStyleSheet(
            "QPushButton { font-size: 20px; letter-spacing: 3px; color: #ffffff; font-weight: 600; "
            "background: rgba(255,90,104,0.18); border: 1px solid #ff5a68; border-radius: 6px; } "
            "QPushButton:hover { background: rgba(255,90,104,0.34); } "
            "QPushButton:pressed { background: rgba(255,90,104,0.5); } "
            "QPushButton:disabled { color: #8a6a70; border-color: #5a3a40; background: rgba(255,90,104,0.06); }")
        from .tips import tip
        tip(self.b_stop, "Stop the job at once (Ctrl+Pause)", "Auftrag sofort abbrechen (Strg+Pause)")
        at_once(self.b_stop).pressed.connect(lambda: L.btn_stop.click())
        v.addWidget(self.b_stop)
        self._sig = None

    def _cameras(self):
        p = getattr(self.win, "camera_panel", None)
        if p is None:
            return []
        try:
            allc = [c for c in p.store.cameras if getattr(c, "source", "")]
            first = p.head_cam() or p.main_cam() or (allc[0] if allc else None)
            rest = [c for c in allc if c is not first]
            return ([first] if first else []) + rest[:3]
        except Exception:  # noqa: BLE001
            return []

    def tick_cams(self):
        for c in self.cams:
            c.tick()

    def tick(self):
        """Console mirror (only the new lines), buttons mirror the Laser panel."""
        L, w = self.win.laser, self.win
        out = getattr(getattr(w, "console", None), "out", None)
        if out is not None:
            doc = out.document()
            last = doc.lastBlock()
            sig = (doc.blockCount(), last.text())
            if sig != self._sig:
                self._sig = sig
                lines, b = [], last
                while b.isValid() and len(lines) < CONSOLE_LINES:
                    lines.append(b.text())
                    b = b.previous()
                self.console.setPlainText("\n".join(reversed(lines)))
                sb = self.console.verticalScrollBar()
                sb.setValue(sb.maximum())
        from .head_pad import show_progress
        show_progress(self.bar, L.bar, w)
        self.b_pause.setEnabled(L.btn_pause.isEnabled())
        if L.PAUSE_LOCKED:
            from .texts import t as _tx
            self.b_pause.setToolTip(_tx("pause.locked"))
        self.b_stop.setEnabled(L.btn_stop.isEnabled())
        from .glas_widgets import FootBar
        self.b_frame.setEnabled(L.btn_frame.isEnabled() and not FootBar.job_running(w))
        want = "Weiter" if L.btn_pause.isChecked() else "Pause"
        if self.b_pause.property("de_text") != want:
            from .theme import set_icon
            self.b_pause.setProperty("de_text", want)
            self.b_pause.setText(_t(want))
            set_icon(self.b_pause, "start" if want == "Weiter" else "pause")     # resume shows the play symbol

    def release(self):
        for c in self.cams:
            c.release()


# ------------------------------------------------------------------ enter / leave
def _status_text(win) -> str:
    driver = getattr(getattr(win, "bridge", None), "drv", None)
    from .head_pad import beam_now, link_gone
    from .texts import t as _tx
    if not driver or not driver.connected or link_gone(win):      # nothing of the last report: all of it is old
        return " · ".join([_t("Nicht verbunden")] + ([_tx("move.beam_unknown")] if beam_now(win) is None else []))
    if getattr(driver, "alarm", None) is not None or driver.status.state == "Alarm":
        return _t("Alarm")
    L = win.laser
    pct = int(round(L.bar.value() * 100.0 / max(1, L.bar.maximum())))
    rest = L.remaining.text().replace("noch ~", "").strip()
    paused = L.btn_pause.isChecked()
    head = _t("PAUSE") if paused else _t("LÄUFT")
    xy = getattr(win.move, "current_xy", None)
    pos = f"X {xy[0]:.1f}  Y {xy[1]:.1f}" if xy else win.move.pos.text().split("Z:")[0].strip()
    parts = [head, f"{pct} %" + (" " + _tx("job.of_rest") if getattr(win, "_job_is_rest", False) else "")]
    if getattr(win, "_job_tail", False):
        parts.append(rest)
    elif rest:
        parts.append(f"{_t('Rest')} {rest}")
    if pos:
        parts.append(pos)
    if getattr(win.canvas, "beam_on", False):
        parts.append(_tx("move.beam_on"))
    return " · ".join(parts)


def enter(win) -> bool:
    """Switch to the run view. Returns False if it is already open."""
    if active(win):
        return False
    # First the bar with its STOP, whatever can go wrong with it; the one at the bottom goes last, when that one stands.
    bar = CommandBar(win)
    st = {"hidden": [], "docks": [], "foot_btns": []}
    foot = getattr(win, "_glas_state", None) or {}
    keep = foot.get("foot")
    for tb in win.findChildren(QToolBar):
        if tb is not keep and tb.isVisible():
            st["hidden"].append(tb)
            tb.hide()
    for d in win.findChildren(QDockWidget):
        if d.isVisible():
            st["docks"].append(d)
            d.hide()
    cv = win.canvas
    st["view"] = (cv.transform(), cv.mapToScene(cv.viewport().rect().center()))
    dock = QDockWidget("Lauf", win)
    dock.setObjectName("glas_run")
    dock.setTitleBarWidget(QWidget())
    dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
    dock.setWidget(bar)
    dock.setMinimumWidth(WIDTH + 12)           # the user can pull the border to the work area wider
    dock.setMaximumWidth(900)
    win.addDockWidget(Qt.RightDockWidgetArea, dock)
    dock.show()
    try:
        w0 = int(win.settings.value('glas_run_width', 420))
    except Exception:  # noqa: BLE001
        w0 = 420
    win.resizeDocks([dock], [max(WIDTH + 12, min(900, w0))], Qt.Horizontal)
    st.update(bar=bar, dock=dock)
    badge = QLabel(_status_text(win), cv.viewport())
    badge.setObjectName("runbadge")
    badge.setStyleSheet("padding: 5px 10px; color: #6fdcff; letter-spacing: 2px; font-size: 13px; "
                        "border: 1px solid rgba(79,209,255,100); background: rgba(5,8,15,190);")
    badge.move(10, 10)
    badge.adjustSize()
    badge.show()
    badge.raise_()
    st["badge"] = badge
    from . import glass
    fast = QTimer(dock)
    fast.setInterval(1000 if glass.REDUCE_EFFECTS else 400)
    fast.timeout.connect(bar.tick_cams)
    slow = QTimer(dock)
    slow.setInterval(500)
    slow.timeout.connect(lambda: _tick(win))
    st["timers"] = (fast, slow)
    esc = QShortcut(QKeySequence(Qt.Key_Escape), win)
    esc.setContext(Qt.WindowShortcut)
    esc.activated.connect(lambda: dismiss(win))
    st["esc"] = esc
    win._glas_run = st
    _tick(win)
    from .glas_widgets import FootBar
    fb = (keep or win).findChild(FootBar)
    if bar.b_stop.isVisible() and fb is not None:       # Pause and Stopp are in the command bar: not twice on screen
        st["foot_btns"] = [b for b in (fb.b_pause, fb.b_stop) if b.isVisible()]
        for b in st["foot_btns"]:
            b.hide()
    fast.start()
    slow.start()
    QTimer.singleShot(150, lambda: cv.fit() if active(win) else None)
    return True


def _tick(win):
    st = getattr(win, "_glas_run", None)
    if st is None:
        return
    st["bar"].tick()
    b = st["badge"]
    b.setText(_status_text(win))
    b.adjustSize()
    win.canvas.set_big_marker(True)            # make the laser position easy to see


def leave(win) -> bool:
    st = getattr(win, "_glas_run", None)
    if st is None:
        return False
    win._glas_run = None
    for b in st["foot_btns"]:                  # first of all: STOP at the bottom is back before the bar goes
        b.show()
    for t in st["timers"]:
        t.stop()
    st["esc"].setEnabled(False)
    st["esc"].deleteLater()
    st["bar"].release()
    st["badge"].deleteLater()
    win.canvas.set_big_marker(False)
    try:
        win.settings.setValue("glas_run_width", int(st["dock"].width()))
    except Exception:  # noqa: BLE001
        pass
    win.removeDockWidget(st["dock"])
    st["dock"].deleteLater()
    for d in st["docks"]:
        if isValid(d):                         # a card window is deleted when its card goes back into the column
            d.show()
    for tb in st["hidden"]:
        tb.show()
    cv = win.canvas
    tr, centre = st["view"]

    def back():
        cv.setTransform(tr)
        cv.centerOn(centre)
    QTimer.singleShot(150, back)
    return True


def dismiss(win):
    """Esc: back to the normal view; the job keeps running and the run mode does not come back for this job."""
    win._glas_run_dismissed = True
    leave(win)


def _on_progress(win, job):
    done = bool(getattr(job, "finished", False) or getattr(job, "aborted", False) or getattr(job, "errors", None)
                or getattr(job, "alarm", None) is not None)
    if done:
        win._glas_run_dismissed = False
        leave(win)
        return
    if (not active(win) and enabled(win) and not getattr(win, "_glas_run_dismissed", False)
            and win.isVisible()):
        from .glas_widgets import FootBar
        if FootBar.job_running(win):
            enter(win)


def install(win):
    """Hook the job progress and add the menu entry (Window > Lauf-Modus beim Start)."""
    if getattr(win, "_glas_run_hook", None) is not None:
        return
    from . import glossary          # help topic (F1) for the menu entry
    if not any(e["key"] == "run_mode" for e in glossary.GLOSSARY):
        grp = next((e["group"] for e in glossary.GLOSSARY if e["key"] == "reduce_effects"), "Fenster")
        glossary._g("run_mode", grp, "Lauf-Modus beim Start|Run mode on start", "Lauf-Modus beim Start",
                    "Run mode on start", "Zeigt beim Start eines Auftrags nur die Arbeitsfläche und eine Befehlsleiste.",
                    "On job start shows only the work area and a command bar.",
                    "Ab Werk aus. Eingeschaltet wechselt das Fenster beim Start in eine Vollansicht: Arbeitsfläche mit Laserposition und "
                    "Fortschritt, rechts Kameras, Konsole, Pause und ein großer Stopp-Knopf. Esc oder das Ende des "
                    "Auftrags bringt die normale Ansicht zurück. Die Kameras laufen nur in dieser Ansicht.",
                    "Off by default. When on, the window switches to a full view at the start of a job: work area with the laser position and "
                    "progress, on the right cameras, console, Pause and a big Stop button. Esc or the end of the job "
                    "brings the normal view back. The cameras only run in this view.")
    hook = lambda job, w=win: _on_progress(w, job)          # noqa: E731
    win.bridge.progress.connect(hook)
    act = None
    vm = getattr(win, "window_menu", None)
    if vm is not None:
        from .tips import tip
        act = QAction(_t("Lauf-Modus beim Start"), win)
        act.setObjectName("glas_run_mode")
        act.setCheckable(True)
        act.setChecked(enabled(win))
        tip(act, "On job start show only the work area, the laser position and a command bar (cameras, console, "
                 "Pause, Stop). Esc returns.",
            "Beim Start eines Auftrags nur Arbeitsfläche, Laserposition und eine Befehlsleiste zeigen (Kameras, "
            "Konsole, Pause, Stopp). Esc kehrt zurück.")

        def toggled(on):
            if getattr(win, "settings", None) is not None:
                win.settings.setValue(KEY, bool(on))
        act.toggled.connect(toggled)
        vm.addAction(act)
    win._glas_run_hook = {"hook": hook, "action": act}
