""
from __future__ import annotations

import math
import threading
import time

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget

from . import z_height
from ..core import beam_mark
from ..core.auxdev import rules_of, start_refused
from ..grbl.check import Check
from .fit_screen import Roll, fit_on_screen
from .fresh_button import FreshButton
from .number_field import at_once
from .glas_dialog import InfoButton
from .head_pad import _main
from .start_symbols import StartSymbols
from .texts import t

STEP_MS = 50
LINES = 8            # more than that roll in a list: STOP and the buttons stay where they are


def wanted(win, d) -> bool:
    return bool(win.bridge.is_real) and hasattr(d, "begin_check") and getattr(d, "remote", False) is not True


def made_of(win) -> tuple:
    """Everything the lines of a job are made of, by value: no "changed" mark that somebody could forget."""
    doc, L = win._burn_doc(), win.laser
    return (win.drawing_key(), doc.thickness, str(getattr(doc, "material", "")),
            repr([(k, vars(v)) for k, v in doc.layers.items()]) if hasattr(doc.layers, "items")
            else repr([vars(x) for x in doc.layers]),
            repr(win.device.to_dict()), repr(win.rules), L.cap.value(), L.material.zauto.isChecked(),
            L.material.zmode.currentData(), win._start_selection(), repr(win.user_origin), L.start_from.currentData(),
            repr(L.job_origin()), L.return_origin.isChecked(), L.remove_overlaps.isChecked(), L.optimize.isChecked())


def snapshot(win) -> tuple:
    return made_of(win), win.z_reference, win.bed_z, z_height.of(win).state(win.device), win.move.adj_speed.value(), win.move.adj_power.value()


def stop_button(halt) -> QPushButton:
    b = QPushButton(t("pad.stop"))
    b.setMinimumSize(110, 38)
    b.setAutoDefault(False)
    b.setStyleSheet("QPushButton { background: #d62828; color: white; font-weight: bold; border-radius: 6px;"
                    " padding: 4px 18px; } QPushButton:pressed { background: #900; }")
    at_once(b).pressed.connect(halt)        # counts when it goes down, not when it is let go
    return b


class StartDialog(QDialog):
    """Asks nothing of the controller itself: the timer looks what has come in (grbl/check.py)."""

    def __init__(self, win, d, chk: Check, what: str, beam: bool = True, aux: bool = False,
                 prep=None, held=None):
        """held: the window with the answers (start_prep.py). Then this is no window but its second half."""
        super().__init__(held or win)
        self.win, self.d, self.chk = win, d, chk
        self.setModal(held is None)
        if held:
            self.setWindowFlags(Qt.Widget)
            self.setAttribute(Qt.WA_Moved)              # the layout places it, not QDialog
            held.rejected.connect(self.reject)          # closed at its frame; never by the done() of ask()
        self.setWindowTitle(t("start.check.title"))
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        v.setSpacing(12)
        if held:
            self.setObjectName("half")
            self.setStyleSheet("QDialog#half { background: transparent; border: none; }")
            v.setContentsMargins(0, 0, 0, 0)
        page, outer = QWidget(), v
        v = QVBoxLayout(page)                           # rolls on a small screen; the state, STOP and "Start" do not
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        top = QHBoxLayout()
        first, _nl, rest = what.partition("\n")
        long = rest.count("\n") >= LINES
        self.text = QLabel(first if long else what)
        self.text.setWordWrap(True)
        self.b_info = InfoButton()
        top.addWidget(self.text, 1)
        top.addWidget(self.b_info, 0, Qt.AlignTop)
        v.addLayout(top)
        self.list = None
        if long:                                        # a test pattern has a layer for every field
            values = QLabel(rest)
            values.setWordWrap(True)
            self.list = QScrollArea()
            self.list.setWidget(values)
            self.list.setWidgetResizable(True)
            self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.list.setFixedHeight(LINES * values.fontMetrics().lineSpacing() + 12)
            self.list.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
            v.addWidget(self.list)
        self.symbols = StartSymbols(self) if beam else None     # goggles only where there is a beam
        if beam:
            v.addWidget(self.symbols)
        self.care = QLabel(t("start.check.care" if beam else "start.check.care_move"))
        self.care.setWordWrap(True)
        v.addWidget(self.care)
        self.info = QLabel(t("start.check.info"))
        self.info.setWordWrap(True)
        self.info.hide()
        self.b_info.toggled.connect(self.info.setVisible)
        v.addWidget(self.info)
        v = outer
        v.addWidget(Roll(page))
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        v.addWidget(self.bar)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        row = QHBoxLayout()
        self.b_stop = stop_button(self.halt)
        self.b_no = QPushButton(t("start.prep.cancel"))
        self.b_no.clicked.connect(self.reject)
        self.b_go = FreshButton(t("start.check.go" if beam else "start.check.go.frame"))    # says what comes: "Start" never for a mere drive
        _main(self.b_go)
        self.b_go.setEnabled(False)
        self.b_go.clicked.connect(self._go)
        for b in (self.b_no, self.b_go):
            b.setAutoDefault(False)                     # Enter never starts
        row.addWidget(self.b_stop)
        row.addStretch(1)
        row.addWidget(self.b_no)
        row.addWidget(self.b_go)
        v.addLayout(row)
        for keys in ("Ctrl+Pause", "Ctrl+Cancel"):      # Windows sends Ctrl+Pause as Cancel; here it ends the check
            QShortcut(QKeySequence(keys), self, activated=self.halt)
        self._failed = win.aux.failed if aux else None
        self._prep = prep
        chk.wait = True                                 # the button waits for all that must not come after the click
        self._first = threading.Thread(target=self._before, daemon=True, name="start-prepare")
        self._first.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.step)
        self.timer.start(STEP_MS)
        self.step()

    def _before(self) -> None:
        """Writing the danger mark and the checkpoint takes its time, so not in the window and not after the click."""
        chk = self.chk
        try:
            beam_mark.ready(chk, lambda: not chk.why)
        except OSError as e:
            chk.void(t("beam.mark.no_start", why=e))
        try:
            if self._prep is not None and not chk.why:
                self._prep()
        except Exception as e:  # noqa: BLE001 - said in the window, nothing starts
            chk.void(t("start.check.prep_failed", why=e))
        while self._failed is not None and self.win.aux.turning_off() and not chk.why:
            time.sleep(0.02)                            # a delayed "off" went out at the last moment: first off, then on
        if self._failed is not None and not chk.why:
            with self.d.order(chk.stops):               # a STOP takes back what has not gone out
                self.win.aux_event("start")

    def step(self) -> None:
        chk = self.chk
        aux = self._failed is not None
        if chk.wait and not self._first.is_alive() and not (aux and self.win.aux.busy()):
            if aux and self.win.aux.failed != self._failed:
                chk.void(t("start.check.aux_failed"))
            chk.wait = False
        ready = self.d.check_step(chk)
        self.b_go.setEnabled(ready)
        if chk.why:
            self.timer.stop()
            if self.win._zones_hit is not None:         # ask() shows them, with their places in the drawing
                QTimer.singleShot(0, self.reject)
            text = chk.why
            self.b_no.setText(t("start.check.close"))
        elif ready:
            text = t("start.check.ready")
        elif aux and chk.lines is not None and chk.wait:
            text = t("start.check.aux")
        else:
            text = t("start.check.running")
        if self.state.text() != text:
            self.state.setText(text)
            QTimer.singleShot(0, self, self.fit)        # a reason can be long
        busy = not ready and not chk.why and chk.lines is not None      # waits for the controller: the bar runs
        self.bar.setRange(0, 0 if busy else 100)
        if not busy:
            self.bar.setValue(0 if chk.why else 100 if ready else int(chk.share * 100))

    def fit(self) -> None:
        fit_on_screen(self.window())

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self.fit()

    def _go(self) -> None:
        if self.chk.ready:                              # the hand-over looks at everything once more
            self.accept()

    def halt(self) -> None:
        self.win.stop_job()
        self.reject()

    def done(self, r) -> None:
        self.timer.stop()
        if r != QDialog.Accepted:
            self.d.end_check(self.chk)
        super().done(r)


def ask(win, d, lines, what: str, beam: bool = True, z: float | None = None, aux: bool = False, made=None,
        prep=None) -> Check | None:
    """The window. A Check: "Start" was clicked, hand it over at once. None: nothing starts.
    made: made_of() when the lines were made. aux: this start switches the extraction on.
    prep: see _ask_start()."""
    if win._start_held is not None and not win._start_held.isVisible():
        return None                     # closed meanwhile
    if ending(win):                     # its "off" would hit the extraction of this start
        win._warn("Start", t("start.aux_running"))
        return None
    if d.busy:                          # since the first question: nothing below may reach the job that runs
        win._warn("Start", t("start.running"))
        return None
    rules = rules_of(win.device)
    no = start_refused(rules)
    if no:
        win._warn("Start", t("start.check.aux_rule", rule=no))
        return None
    if made is not None and made != made_of(win):
        win._warn("Start", t("start.changed"))
        return None
    win.move.adj_speed.setValue(100)
    win.move.adj_power.setValue(100)
    waiting = beam and bool(win.aux._pending)
    if beam:
        win.aux.cancel()                # none of them may come in between; the end rule follows below or after the job
    # the height the surface was measured at: whatever the lines step down counts from it, also with "Z automatisch"
    # off (an interrupted job goes on with its own steps)
    ref = None
    if win.z_reference is not None:
        ref = getattr(win, "_ref_z", None)
        ref = math.nan if ref is None else ref
    chk = d.begin_check(lines, lambda: snapshot(win), z, (100, 100) if getattr(d, "check_settings", True) else None, ref)
    win._zones_hit = None
    held, win._start_held = win._start_held, None
    dlg = StartDialog(win, d, chk, what, beam, aux, prep, held)
    win._start_window = dlg                             # no other program may put a question over its STOP
    try:
        if held is not None:
            loop = QEventLoop()
            dlg.finished.connect(loop.quit)
            held.second(dlg)
            dlg.b_no.setFocus()
            if dlg.isVisible():
                loop.exec()
            yes = dlg.result() == QDialog.Accepted
        else:
            yes = dlg.exec() == QDialog.Accepted
    finally:
        win._start_window = None
        if held is not None:
            held.done(QDialog.Accepted)
            held.deleteLater()
    dlg.deleteLater()
    if yes:
        return chk
    beam_mark.release(chk)                              # void since done(): _before() writes none any more
    hit, win._zones_hit = win._zones_hit, None
    if hit is not None:
        win._refuse("Start", hit.messages(), hit)
    from ..grbl.check import Z_MOVED
    if chk.why == Z_MOVED and win.z_reference is not None:
        win.invalidate_reference(t("start.check.z_away"))
    if aux or waiting:
        not_started(win, d, dlg._first)
    return None


def not_started(win, d, first=None) -> None:
    """The extraction goes off again, beside the window and once the controller takes lines."""
    if not any(r.enabled for r in rules_of(win.device)) and not win.aux.busy():
        return                              # nothing was switched on: the next start need not wait

    def run():
        if first is not None:
            first.join(15)
        done = getattr(d, "_reset_done", None)
        if done is not None:
            done.wait(3)
        win.aux_event("end")
    win._aux_ending = threading.Thread(target=run, daemon=True, name="aux-end")
    win._aux_ending.start()


def ending(win) -> bool:
    """The extraction is still being switched off: by an address after a job, or for a start that did not come
    (not_started)."""
    return win._aux_ending is not None and win._aux_ending.is_alive() or win.aux.turning_off()
