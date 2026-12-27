"""The frame every assistant shares: steps, headline, feedback line, navigation, busy state, closing.

An assistant is described as a list of pages; the frame does the walking. A new assistant is: subclass
``WizardBase``, return pages from ``make_pages()``.

    class MyWizard(WizardBase):
        TITLE = "wizard.my.title"                       # key in laserwerk/lang, or plain text

        def make_pages(self):
            return [Page("ready", "wizard.my.ready", build=self._build_ready, enter=self._enter_ready,
                         can_leave=lambda: self.ok or "Erst die Messung machen."),
                    Page("done", "wizard.my.done", build=self._build_done)]

Rules the frame enforces (they come from the reviews of the existing assistants):
- A step gets its tick only when its page says it is done (``done()``), not for walking past it.
- A page that is not needed right now (``visible()`` false) is skipped in both directions and hidden in the step line.
- ``can_leave()`` returns True, or the sentence that tells the user what is still missing; it is shown, Next stays.
- While something runs (``set_busy(True)``) Back, Next and Finish are locked and closing asks ``confirm_close()``.
  A STOP button is the page's own business and stays usable: the frame never disables page content.
- ``state()`` / ``restore(state)`` let an assistant keep its place; the frame calls ``on_leave_page`` on every change.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .glas_dialog import GlasBackground, NoticeLabel
from .winfit import PageStack, wizard_body

GOOD, WARN, BAD = "#35c46a", "#e0a030", "#e05050"


def _text(s: str, **values) -> str:
    """A catalogue key (contains a dot, no space) or plain text."""
    if s and "." in s and " " not in s:
        from .texts import t
        out = t(s, **values)
        if out != s:
            return out
    return s


@dataclass
class Page:
    key: str                                           # stable name (for saving the place and for tests)
    title: str                                         # catalogue key or text: name in the step line
    build: Callable[[], QWidget] | None = None         # makes the page content once
    enter: Callable[[], None] | None = None            # called every time the page is shown
    can_leave: Callable[[], object] | None = None      # True, or the sentence saying what is missing
    done: Callable[[], object] | None = None           # True/False for the tick, None = no judgement
    visible: Callable[[], bool] | None = None          # False = skip the page now
    headline: str = ""                                 # catalogue key or text: what to do on this page
    widget: QWidget | None = None

    def is_visible(self) -> bool:
        return True if self.visible is None else bool(self.visible())


class WizardBase(GlasBackground, QDialog):
    TITLE = ""
    pageChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._at = -1
        self.pages: list[Page] = []
        self.setWindowTitle(_text(self.TITLE))
        outer = QVBoxLayout(self)
        self.steps_lbl = QLabel("")
        self.steps_lbl.setObjectName("wizard_steps")
        self.steps_lbl.setTextFormat(Qt.RichText)
        self.steps_lbl.setWordWrap(True)
        self.headline = QLabel("")
        self.headline.setObjectName("wizard_headline")
        self.headline.setWordWrap(True)
        self.headline.setStyleSheet("font-size: 17px; font-weight: bold; padding: 6px; background: #24323f; "
                                    "color: #ffffff; border-radius: 4px;")
        self.feedback = NoticeLabel()
        self.feedback.setObjectName("wizard_feedback")
        self.feedback.setTextFormat(Qt.RichText)
        self.stack = PageStack()
        # headline, steps and page scroll together on a short screen; the navigation below always stays in sight
        body = wizard_body(outer, self.stack)
        for w in (self.headline, self.steps_lbl, self.feedback):
            body.addWidget(w)
        body.addWidget(self.stack, 1)
        nav = self.nav = QHBoxLayout()
        self.b_close = QPushButton(_text("wizard.close"))
        self.b_back = QPushButton(_text("wizard.back"))
        self.b_next = QPushButton(_text("wizard.next"))
        self.b_finish = QPushButton(_text("wizard.finish"))
        for b in (self.b_next, self.b_finish):
            b.setObjectName("primary")
            b.setStyleSheet("font-size: 15px; font-weight: bold; padding: 6px 18px; min-height: 18px;")
        self.b_close.clicked.connect(self.close)
        self.b_back.clicked.connect(self.back)
        self.b_next.clicked.connect(self.next)
        self.b_finish.clicked.connect(self.finish)
        nav.addWidget(self.b_close)
        nav.addStretch(1)
        for b in (self.b_back, self.b_next, self.b_finish):
            nav.addWidget(b)
        outer.addLayout(nav)

    # ------------------------------------------------------------------ to be provided by the assistant
    def make_pages(self) -> list[Page]:
        raise NotImplementedError

    def on_leave_page(self, page: Page) -> None:
        """Called before another page is shown and before closing: save what must be kept."""

    def on_finish(self) -> bool:
        """Finish was clicked on the last page; False keeps the dialog open."""
        return True

    def confirm_close(self) -> bool:
        """Closing while something runs: return True to close anyway (after stopping it)."""
        return False

    # ------------------------------------------------------------------ start
    def start(self, key: str | None = None):
        self._left = False
        """Build the pages and show the first visible one, or the page ``key`` (a saved place) when all pages
        before it still let you pass; otherwise the first page."""
        self.pages = list(self.make_pages())
        for p in self.pages:
            if p.widget is None:
                p.widget = p.build() if p.build is not None else QWidget()
            self.stack.addWidget(p.widget)
        if not self.pages:
            raise ValueError("an assistant needs at least one page")
        i = self.index_of(key) if key else -1
        if i < 0 or not self._reachable(i):          # a saved place counts only if every page before it lets you pass
            i = self._step(-1, +1)
        if i < 0:
            raise ValueError("no page of the assistant is visible")
        self._show(i)

    def index_of(self, key) -> int:
        return next((i for i, p in enumerate(self.pages) if p.key == key), -1)

    @property
    def page(self) -> Page | None:
        return self.pages[self._at] if 0 <= self._at < len(self.pages) else None

    def state(self) -> dict:
        return {"page": self.page.key if self.page else None}

    def restore(self, state: dict | None) -> bool:
        """Back to a saved place. Not while something runs, and only if every page before it lets you pass
        (a saved place is no proof that its prerequisites still hold: other device, lost homing)."""
        i = self.index_of((state or {}).get("page"))
        if self._busy or i < 0 or not self._reachable(i):
            return False
        self._show(i)
        return True

    def _reachable(self, i: int) -> bool:
        if not self.pages[i].is_visible():
            return False
        return all(p.can_leave is None or p.can_leave() is True
                   for p in self.pages[:i] if p.is_visible())

    # ------------------------------------------------------------------ walking
    def _step(self, i: int, d: int) -> int:
        """The next visible page from ``i`` in direction ``d``; ``i`` itself when there is none."""
        k = i + d
        while 0 <= k < len(self.pages):
            if self.pages[k].is_visible():
                return k
            k += d
        return i

    def next(self):
        if self._busy or self.page is None:
            return False
        ok = True if self.page.can_leave is None else self.page.can_leave()
        if ok is not True:
            self.say(str(ok) if ok else _text("wizard.not_yet"), WARN)
            return False
        k = self._step(self._at, +1)
        if k == self._at:
            return False
        self._show(k)
        return True

    def back(self):
        if self._busy:
            return False
        k = self._step(self._at, -1)
        if k == self._at:
            return False
        self._show(k)
        return True

    def go(self, key: str) -> bool:
        """Jump to a page by key (for example from a button 'take me there'); not while busy, not to a hidden page."""
        i = self.index_of(key)
        if self._busy or i < 0 or not self.pages[i].is_visible():
            return False
        if i > self._at and not self._reachable(i):      # forward only past pages that let you pass
            self.say(_text("wizard.not_yet"), WARN)
            return False
        self._show(i)
        return True

    def finish(self):
        if self._busy or self.page is None or self._step(self._at, +1) != self._at:     # only on the last visible page
            return False
        ok = True if self.page.can_leave is None else self.page.can_leave()
        if ok is not True:
            self.say(str(ok) if ok else _text("wizard.not_yet"), WARN)
            return False
        if self.on_finish():
            self._leave_once()
            self.accept()
            return True
        return False

    def _leave_once(self):
        """on_leave_page exactly once when the dialog ends, whichever way (Finish, X, Esc, close())."""
        if not getattr(self, "_left", False) and self.page is not None:
            self._left = True
            self.on_leave_page(self.page)

    def _show(self, i: int):
        if self.page is not None and i != self._at:
            self.on_leave_page(self.page)
        self._at = i
        p = self.pages[i]
        try:
            from . import trace as _trace
            _trace.event(self.windowTitle() or type(self).__name__, f"Seite {i + 1}: {getattr(p, 'title', '')}")
        except Exception:  # noqa: BLE001
            pass
        self.stack.setCurrentWidget(p.widget)
        self.say("")
        self.headline.setText(_text(p.headline) if p.headline else _text(p.title))
        if p.enter is not None:
            p.enter()
        self.refresh()
        self.pageChanged.emit(p.key)

    def refresh(self):
        """Step line and buttons again (call it when a page's done()/visible() answer changed)."""
        if self.page is None:
            return
        parts = []
        for k, p in enumerate(self.pages):
            if not p.is_visible():
                continue
            name = _text(p.title)
            if k == self._at:
                parts.append(f"<b>● {name}</b>")
            elif k < self._at:
                d = None if p.done is None else p.done()
                mark = "○" if d is None else ("✓" if d else "✗")
                col = "" if d is None else (GOOD if d else BAD)
                parts.append(f"<span style='color:{col}'>{mark} {name}</span>" if col else f"{mark} {name}")
            else:
                parts.append(f"○ {name}")
        self.steps_lbl.setText("&nbsp;&nbsp;&nbsp;".join(parts))
        last = self._step(self._at, +1) == self._at
        first = self._step(self._at, -1) == self._at
        self.b_back.setEnabled(not first and not self._busy)
        self.b_next.setVisible(not last)
        self.b_next.setEnabled(not self._busy)
        self.b_finish.setVisible(last)
        self.b_finish.setEnabled(not self._busy)

    # ------------------------------------------------------------------ feedback, busy, closing
    def say(self, text: str, color: str = GOOD):
        self.feedback.setText(f"<span style='color:{color}'>{_text(text)}</span>" if text else "")
        if text:
            from . import trace as _trace
            if not _trace.private(self):
                _trace.event(self.windowTitle() or type(self).__name__, f"Meldung: {_text(text)}")

    def set_busy(self, on: bool):
        """Something runs (a move, a burn, a measurement): no page change until it is over."""
        self._busy = bool(on)
        self.refresh()

    @property
    def busy(self) -> bool:
        return self._busy

    def closeEvent(self, e):  # noqa: N802 - Qt API
        if self._busy and not self.confirm_close():
            self.say(_text("wizard.busy_close"), WARN)
            e.ignore()
            return
        self._leave_once()
        super().closeEvent(e)

    def reject(self):
        if self._busy and not self.confirm_close():        # Esc while something runs
            self.say(_text("wizard.busy_close"), WARN)
            return
        self._leave_once()
        super().reject()
