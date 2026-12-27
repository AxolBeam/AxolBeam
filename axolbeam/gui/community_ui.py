"""Review locally before opening a public issue. No background telemetry."""
import json
from PySide6 import __version__ as qt_version
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import QPushButton, QPlainTextEdit, QCheckBox, QLabel
from .. import __version__
from ..core.community import diagnostics, issue_url, newer
from .texts import t, bind, current
from .tool_window import ToolDialog


class ReportDialog(ToolDialog):
    def __init__(self, win):
        from .ui14 import COMMUNITY_URL
        super().__init__(win, "feedback")
        self.base = COMMUNITY_URL
        d = win.drv_now()
        transport = ("—" if d is None else
                     "Simulator" if not win.bridge.is_real or getattr(d, "simulated", False) else
                     "Pi" if getattr(d, "remote", False) else "USB")
        dev = win.device
        summary = diagnostics(getattr(dev, "model_id", ""), current(), qt_version,
                              transport, str(getattr(dev, "firmware", "")))
        self.preview = QPlainTextEdit(summary)
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(95)
        self.body.addWidget(self.preview)
        self.note = QPlainTextEdit()
        bind(self.note, "feedback.example", "placeholderText")
        self.body.addWidget(self.note)
        self.check = bind(QCheckBox(), "feedback.consent")
        if self.base:
            self.body.addWidget(self.check)
        else:
            self.check.hide()
            self.say(t("feedback.local"), "soft")
        self.footer(primary=("feedback.open" if self.base else "feedback.copy", self.send))
        self.note.textChanged.connect(self.changed)
        self.check.toggled.connect(self.validate)
        self.changed()
        self.resize(610, 470)

    def changed(self):
        self.check.setChecked(False)
        self.validate()

    def validate(self):
        self.b_main.setEnabled(bool(self.note.toPlainText().strip()) and
                               (not self.base or self.check.isChecked()))

    def send(self):
        from PySide6.QtWidgets import QApplication
        if not self.b_main.isEnabled():
            return
        report = self.preview.toPlainText() + "\n\n" + self.note.toPlainText().strip()
        if not self.base:
            QApplication.clipboard().setText(report)
            self.say(t("feedback.copied"), "ok")
            return
        url = issue_url(self.base, report)
        if len(url) > 1900:
            self.say(t("feedback.long"))
        elif QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii"))):
            self.accept()
        else:
            self.say(t("feedback.failed"))


def open_report(win):
    from .stop_bar import show_beside
    show_beside(win, ReportDialog(win))


def update_row(win, dialog, layout, base):
    status = QLabel(t("updates.prompt", version=__version__))
    status.setWordWrap(True)
    button = QPushButton(t("updates.check"))
    button.setAutoDefault(False)
    layout.addWidget(status)
    layout.addWidget(button)
    network = QNetworkAccessManager(dialog)

    def check():
        if win.stop_bar.busy():
            status.setText(t("updates.busy"))
            return
        button.setEnabled(False)
        status.setText(t("updates.wait"))
        request = QNetworkRequest(QUrl("https://api.github.com/repos/" +
                                        base.removeprefix("https://github.com/") + "/releases?per_page=30"))
        request.setTransferTimeout(10000)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        reply = network.get(request)

        def finish():
            try:
                if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) != 200:
                    raise ValueError()
                tag = newer(json.loads(bytes(reply.readAll())))
                status.setText(t("updates.new", version=tag) if tag else t("updates.current", version=__version__))
            except (ValueError, RecursionError):
                status.setText(t("updates.failed"))
            finally:
                button.setEnabled(True)
                reply.deleteLater()
        reply.finished.connect(finish)
    button.clicked.connect(check)
