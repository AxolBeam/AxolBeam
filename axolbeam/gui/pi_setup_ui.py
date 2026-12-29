"""Assistant "Raspberry Pi einrichten" (menu Laser Tools): from an empty card to a paired AxolBeam-Pi.

Pages: Start (model, newest image from the official list) -> Karte (only removable cards, explicit
"erase" tick) -> Einstellungen (name, WLAN) -> Schreiben (download, check, write with one Windows
admin question) -> Einschalten (card into the Pi; AxolBeam service, cameras and pairing over SSH)
-> Fertig. All work runs in threads; the window polls a queue. The logic is in axolbeam.pi_setup."""
from __future__ import annotations
from .winfit import PageStack, fit_resize, wizard_body

import dataclasses
import json
import math
import os
import time
import queue
import subprocess
import tempfile
import threading

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from ..pi_setup import customize, disks, flash, images, provision, writer
from .texts import t
from . import pi_camera_check as pc
from .fresh_button import FreshButton
from .glas_dialog import NoticeLabel, notice_style
from .setup_wizard_ui import NOTE_STYLE, OK_STYLE, WARN_STYLE, _info_button, _label, _st

PAGES = (("start", "Start"), ("card", "Karte"), ("settings", "Einstellungen"), ("write", "Schreiben"),
         ("boot", "Einschalten"), ("done", "Fertig"))
PAGE_KEYS = tuple(k for k, _ in PAGES)
DECLINED = ("Die Windows-Frage nach Adminrechten wurde abgelehnt oder geschlossen. Die Karte ist unverändert. "
            "Zum Schreiben nochmal auf „Karte schreiben“ und die Frage mit Ja beantworten.")
STAGE_TEXT = {"download": "Lade das Image", "verify": "Prüfe das Image", "clear": "Leere die Karte",
              "write": "Schreibe die Karte", "readback": "Lese die Karte zur Kontrolle", "boot": "Bereite den Start vor",
              "done": "Fertig"}


def _no_prompts() -> bool:
    return bool(os.environ.get("AXOLBEAM_NO_PROMPTS"))


def config_dir() -> str:
    from axolbeam import profile_dir
    return profile_dir()


SMALL_CARD = 8 << 30          # below this the card is tight; 16 GB recommended


def _decode(raw: bytes) -> str:
    """netsh writes in the console code page (cp850 on a German Windows), sometimes UTF-8."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        for enc in ("oem", "cp850", "cp1252"):
            try:
                return raw.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
    return raw.decode("latin-1")


def _netsh(*args: str) -> tuple[str, str]:
    """Return WLAN data and a diagnostic key, never show raw command output."""
    if os.name != "nt":
        return "", "unavailable"
    try:
        r = subprocess.run(["netsh", "wlan", *args], capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return "", "unavailable"
    output = _decode(r.stdout or b"")
    if "ms-settings:privacy-location" in (output + _decode(r.stderr or b"")).lower():
        return "", "location"
    return ("", "unavailable") if r.returncode else (output, "")


def parse_wifi_interfaces(text: str) -> str:
    """SSID of the connected WLAN from `netsh wlan show interfaces` (German or English Windows). The key is
    exactly "SSID" (not "BSSID" / "AP BSSID"); the name may contain colons."""
    for line in (text or "").splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() == "SSID" and v.strip():
            return v.strip()
    return ""


def parse_wifi_networks(text: str) -> list[str]:
    """Names of the WLANs in reach from `netsh wlan show networks` ("SSID 1 : Name" in every language);
    hidden networks (empty names) and doubles are left out, the order is kept."""
    import re
    out: list[str] = []
    for line in (text or "").splitlines():
        m = re.match(r"^\s*SSID\s+\d+\s*:\s?(.*)$", line)
        if m:
            name = m.group(1).strip()
            if name and name not in out:
                out.append(name)
    return out


def _connected_ssid() -> str:
    """Ask Windows for the connected Wi-Fi name only. Never read profile secrets."""
    if os.name != "nt":
        return ""
    # Windows PowerShell 5 exposes WinRT on a standard Windows installation.
    script = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$net = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType=WindowsRuntime]
foreach ($p in $net::GetConnectionProfiles()) {
    if ($p.IsWlanConnectionProfile) {
        try {
            $name = $p.WlanConnectionProfileDetails.GetConnectedSsid()
            if ($name) { ConvertTo-Json -Compress -InputObject $name }
        } catch { continue }
    }
}
"""
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            return ""
        names = {json.loads(line) for line in result.stdout.decode("utf-8-sig").splitlines() if line}
        if len(names) == 1:
            name = names.pop()
            if isinstance(name, str) and name.isprintable():
                return name
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass
    return ""


def _wifi_scan():
    current, first_error = _netsh("show", "interfaces")
    nearby, scan_error = _netsh("show", "networks")
    error = "location" if "location" in (first_error, scan_error) else scan_error
    name = parse_wifi_interfaces(current)
    if not name and first_error == "location":
        name = _connected_ssid()
    return name, parse_wifi_networks(nearby), error


# ====================================================================== picture
class PiAnim(QWidget):
    """Small looping picture: "card" = the card slides into the Pi; "boot" = the Pi sends waves to the PC;
    "done" = Pi, laser and cameras connected with a tick."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._t = 0.0
        self._tm = QTimer(self)
        self._tm.timeout.connect(self._tick)
        self._tm.start(40)
        self.setFixedHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def _tick(self):
        self._t = (self._t + 0.04) % 1000.0
        if self.isVisible():
            self.update()

    def _board(self, p: QPainter, r: QRectF) -> None:
        p.setPen(QPen(QColor("#0b5d2a"), 2))
        p.setBrush(QColor("#1f9d55"))
        p.drawRoundedRect(r, 8, 8)
        p.setBrush(QColor("#c7c7c7"))
        p.setPen(QPen(QColor("#666"), 1))
        for i in range(2):
            p.drawRect(QRectF(r.right() - 26, r.top() + 12 + i * 30, 30, 22))          # USB
        p.setBrush(QColor("#222"))
        p.drawRect(QRectF(r.left() + r.width() * 0.35, r.top() + r.height() * 0.3, 34, 34))   # chip
        p.setPen(QPen(QColor("#e8c34a"), 3))
        for i in range(10):
            x = r.left() + 14 + i * 9
            p.drawPoint(QPointF(x, r.top() + 8))
        p.setPen(QColor("white"))
        p.drawText(QRectF(r.left(), r.bottom() - 22, r.width(), 18), Qt.AlignCenter, "Raspberry Pi")

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        from .setup_wizard_parts import ground          # the same ground as the setup assistant (Glas: dark, not white)
        ground(p, QRectF(self.rect()))
        w, h = self.width(), self.height()
        board = QRectF(w / 2 - 80, h / 2 - 50, 160, 100)
        self._board(p, board)
        if self.kind == "card":
            u = (self._t % 2.5) / 2.5
            k = min(1.0, u / 0.6)
            x = board.left() - 70 + 62 * (1 - (1 - k) ** 3)
            p.setPen(QPen(QColor("#333"), 1.5))
            p.setBrush(QColor("#2b6cb0"))
            path = QPainterPath()
            cr = QRectF(x, h / 2 - 14, 46, 30)
            path.moveTo(cr.left(), cr.top())
            path.lineTo(cr.right() - 8, cr.top())
            path.lineTo(cr.right(), cr.top() + 8)
            path.lineTo(cr.right(), cr.bottom())
            path.lineTo(cr.left(), cr.bottom())
            path.closeSubpath()
            p.drawPath(path)
            p.setPen(QColor("white"))
            p.drawText(cr, Qt.AlignCenter, "SD")
        elif self.kind == "boot":
            cx, cy = board.right() + 10, board.top() + 10
            for i in range(3):
                ph = (self._t * 0.8 + i / 3) % 1.0
                c = QColor("#1f5fbf")
                c.setAlphaF(max(0.0, 1 - ph))
                p.setPen(QPen(c, 3))
                rad = 14 + ph * 60
                p.drawArc(QRectF(cx - rad, cy - rad, 2 * rad, 2 * rad), 0 * 16, 90 * 16)
            led = QColor("#3cd65a") if int(self._t * 4) % 2 else QColor("#0b5d2a")
            p.setBrush(led)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(board.left() + 12, board.bottom() - 30), 5, 5)
        else:
            p.setPen(QPen(QColor("#1e7b34"), 6, Qt.SolidLine, Qt.RoundCap))
            s = 0.6 + 0.08 * math.sin(self._t * 3)
            c = QPointF(board.right() + 50, board.center().y())
            p.drawLine(c + QPointF(-18 * s, 0), c + QPointF(-4 * s, 14 * s))
            p.drawLine(c + QPointF(-4 * s, 14 * s), c + QPointF(24 * s, -18 * s))
        p.end()


# ====================================================================== the assistant
class PiSetupWizard(QDialog):
    """win: the main window (for taking over the connection). Test hooks: os_list_hook (dict),
    disks_hook (callable -> list[Disk]), target_file (write into this file instead of a card; the boot
    files then go to boot_dir_hook), image_opener (download from a file), provision_hook (callable)."""

    def __init__(self, win=None, parent=None):
        super().__init__(parent or win)
        self.win = win
        self.setWindowTitle("Raspberry Pi einrichten")
        self.os_list: dict | None = None
        self.model_list: list[images.Model] = []
        self.image: images.ImageInfo | None = None
        self.card: disks.Disk | None = None
        self.result: dict = {}
        self.boot_files: dict[str, str] = {}
        self.os_list_hook = None
        self.disks_hook = None
        self.target_file = ""
        self.boot_dir_hook = ""
        self.image_opener = None
        self.provision_hook = None
        self.list_fetcher = None          # tests: callable -> dict, or raising (offline)
        self.discover_hook = None         # tests: callable -> list[dict] (never the real network in the tests)
        self.wifi_hook = None             # tests: callable -> (current ssid, [networks])
        self.launch_hook = None           # tests: callable(job) -> bool instead of the Windows admin question
        self.cache_dir = ""
        self.list_age: float | None = None
        self._launch_t = 0.0
        self._launched = False
        self.written = False
        self._q: queue.Queue = queue.Queue()
        self._busy = False
        self._cancel = threading.Event()
        self._job = ""
        self._job_handle = None
        self._poll = QTimer(self)
        self._poll.setInterval(150)
        self._poll.timeout.connect(self._drain)
        self._poll.start()
        self._check_host = ""
        self._check_user = ""
        self._controller_online = False
        self._controller_seen = False
        self._cameras_done = False
        self._watch_stop = threading.Event()
        self.finished.connect(self._stop_watch)
        self._build()
        fit_resize(self, 920, 640)
        self.go_to("start")

    # ------------------------------------------------------------ building
    def _build(self):
        outer = QVBoxLayout(self)
        self.head = _label("", bold=True)
        f = self.head.font()
        f.setPointSizeF(f.pointSizeF() * 1.3)
        self.head.setFont(f)
        outer.addWidget(self.head)
        self.note = NoticeLabel(kind="note")
        self.note.setTextFormat(Qt.PlainText)
        outer.addWidget(self.note)
        mid = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setMaximumWidth(170)
        for k, name in PAGES:
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, k)
            self.nav.addItem(it)
        self.nav.setEnabled(False)          # the order matters; Weiter/Zurück lead
        mid.addWidget(self.nav)
        self.stack = PageStack()
        wizard_body(mid, self.stack).addWidget(self.stack)
        outer.addLayout(mid, 1)
        bottom = self.footer = QHBoxLayout()
        self.b_back = QPushButton("Zurück")
        self.b_next = QPushButton("Weiter")
        self.b_close = QPushButton("Schließen")
        self.b_back.clicked.connect(self.back)
        self.b_next.clicked.connect(self.next)
        self.b_close.clicked.connect(self.close)
        self.b_close.setAutoDefault(False)
        bottom.addWidget(self.b_close)
        bottom.addStretch(1)
        self.b_back.setAutoDefault(False)
        bottom.addWidget(self.b_back)
        self.b_next.setAutoDefault(False)
        outer.addLayout(bottom)
        self.pages: dict[str, QWidget] = {}
        for k, _ in PAGES:
            w = QWidget()
            v = QVBoxLayout(w)
            getattr(self, f"_page_{k}")(v)
            v.addStretch(1)
            self.pages[k] = w
            self.stack.addWidget(w)
        for b in (self.b_write, self.b_prov, self.b_check, self.b_next):
            bottom.addWidget(b)

    @staticmethod
    def _intro(v, text: str, info: str) -> None:
        row = QHBoxLayout()
        row.addWidget(_label(text), 1)
        ib = _info_button(text=info)
        row.addWidget(ib, 0, Qt.AlignTop)
        v.addLayout(row)
        v.addWidget(ib._info_label)

    def _page_start(self, v):
        self._intro(v, "Wir machen aus einer leeren SD-Karte einen fertigen AxolBeam-Pi. Du brauchst die Karte "
                       "im PC und den Namen und das Passwort deines WLANs.",
                    "AxolBeam holt die aktuelle Liste von Raspberry Pi (downloads.raspberrypi.com) und nimmt das "
                    "neueste „Raspberry Pi OS Lite“ für dein Modell, ohne Bildschirmoberfläche. Das Image wird "
                    "einmal geladen (etwa 0,5 GB) und für weitere Karten aufbewahrt. Danach schreibt AxolBeam die "
                    "Karte, legt Name, WLAN und einen SSH-Schlüssel dieses PCs darauf und richtet nach dem ersten "
                    "Start den AxolBeam-Dienst und die Kamera-Streams ein. Am Ende ist der PC gekoppelt.")
        v.addWidget(PiAnim("card"))
        form = QFormLayout()
        self.model = QComboBox()
        self.model.currentIndexChanged.connect(self._model_changed)
        form.addRow("Modell", self.model)
        self.image_label = _label("Lade die Liste von Raspberry Pi …")
        form.addRow("System", self.image_label)
        v.addLayout(form)
        self.b_reload = QPushButton("Liste neu laden")
        self.b_reload.clicked.connect(self.load_list)
        v.addWidget(self.b_reload, 0, Qt.AlignLeft)
        self.offline_note = _label("", style=NOTE_STYLE)
        self.offline_note.setVisible(False)
        v.addWidget(self.offline_note)
        v.addWidget(_label("Hinweis: Beim Schreiben der Karte fragt Windows einmal nach Administratorrechten. "
                           "Bitte dann mit Ja bestätigen."))

    def _page_card(self, v):
        self._intro(v, "Wähle die SD-Karte. Alles, was darauf ist, wird gelöscht.",
                    "Angezeigt werden nur Wechseldatenträger (USB-Kartenleser, SD-Steckplatz) zwischen 1 und 512 GB. "
                    "Die Festplatte, von der Windows startet, erscheint hier nie. Kurz vor dem Schreiben prüft "
                    "AxolBeam noch einmal, ob es noch dieselbe Karte ist.")
        row = QHBoxLayout()
        self.card_list = QListWidget()
        self.card_list.setMaximumHeight(140)
        self.card_list.currentItemChanged.connect(lambda *_: self._card_changed())
        row.addWidget(self.card_list, 1)
        self.b_cards = QPushButton("Neu suchen")
        self.b_cards.clicked.connect(self.load_cards)
        row.addWidget(self.b_cards, 0, Qt.AlignTop)
        v.addLayout(row)
        self.erase_ok = QCheckBox("Ja, alles auf dieser Karte darf gelöscht werden")
        self.erase_ok.toggled.connect(lambda *_: self._refresh_nav())
        v.addWidget(self.erase_ok)
        self.card_note = _label("", style=NOTE_STYLE)
        self.card_note.setVisible(False)
        v.addWidget(self.card_note)

    def _page_settings(self, v):
        self._intro(v, t("pi.network.intro"), t("pi.network.help"))
        form = QFormLayout()
        self.hostname = QLineEdit(customize.Settings().hostname)
        self.hostname.textChanged.connect(lambda *_: self._show_existing())
        form.addRow("Name des Pi", self.hostname)
        self.host_note = _label("", style=WARN_STYLE)
        self.host_note.setVisible(False)
        form.addRow("", self.host_note)
        ssid_row = QHBoxLayout()
        self.ssid = QLineEdit()
        self.ssid.setPlaceholderText("Name deines WLANs")
        ssid_row.addWidget(self.ssid, 1)
        self.ssid_pick = QComboBox()
        self.ssid_pick.setToolTip("WLANs in der Nähe – eins auswählen trägt den Namen ein.")
        self.ssid_pick.activated.connect(self._ssid_picked)
        ssid_row.addWidget(self.ssid_pick)
        form.addRow("WLAN", ssid_row)
        self.wifi_help = QWidget()
        help_layout = QVBoxLayout(self.wifi_help)
        help_layout.setContentsMargins(0, 0, 0, 0)
        self.wifi_note = _label("", style=NOTE_STYLE)
        help_layout.addWidget(self.wifi_note)
        actions = QHBoxLayout()
        self.location_settings = QPushButton(t("pi.wifi.settings"))
        self.location_settings.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("ms-settings:privacy-location")))
        actions.addWidget(self.location_settings)
        self.retry_wifi = QPushButton(t("pi.wifi.retry"))
        self.retry_wifi.clicked.connect(self.rescan_wifi)
        actions.addWidget(self.retry_wifi)
        actions.addStretch()
        help_layout.addLayout(actions)
        self._scanning = False
        form.addRow("", self.wifi_help)
        self.wifi_pw = QLineEdit()
        self.wifi_pw.setEchoMode(QLineEdit.Password)
        self.wifi_pw.setPlaceholderText(t("pi.network.password"))
        self.eye_wifi = self._eye(self.wifi_pw)
        form.addRow("WLAN-Passwort", self._with_eye(self.wifi_pw, self.eye_wifi))
        self.country = QLineEdit("DE")
        self.country.setMaxLength(2)
        self.country.setMaximumWidth(50)
        form.addRow("Land", self.country)
        self.user = QLineEdit("pi")
        form.addRow("Benutzer", self.user)
        self.user_pw = QLineEdit()
        self.user_pw.setEchoMode(QLineEdit.Password)
        self.user_pw.setPlaceholderText(t("pi.network.optional"))
        self.eye_user = self._eye(self.user_pw)
        form.addRow("Passwort (freiwillig)", self._with_eye(self.user_pw, self.eye_user))
        v.addLayout(form)
        self.settings_note = _label("", style=WARN_STYLE)
        self.settings_note.setVisible(False)
        v.addWidget(self.settings_note)
        for field in (self.hostname, self.ssid, self.wifi_pw, self.country, self.user, self.user_pw):
            field.textChanged.connect(self._settings_changed)

    def _settings_changed(self, *_):
        if self.current_key() == "settings":
            self.settings_note.hide()
            self._refresh_nav()

    @staticmethod
    def _eye(edit: QLineEdit) -> QPushButton:
        """Toggle password visibility without changing the value."""
        from . import i18n_de
        labels = ("Show", "Hide") if i18n_de.LANGUAGE == "en" else ("Zeigen", "Verbergen")
        b = QPushButton(labels[0])
        b.setCheckable(True)
        b.setMinimumWidth(max(b.fontMetrics().horizontalAdvance(t) for t in labels) + 32)
        b.toggled.connect(lambda on: b.setText(labels[int(on)]))
        b.setToolTip("Passwort zeigen / verbergen")
        b.toggled.connect(lambda on: edit.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        return b

    @staticmethod
    def _with_eye(edit: QLineEdit, eye: QPushButton) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        h.addWidget(eye)
        return w

    def _page_write(self, v):
        self._intro(v, t("pi.write.review"),
                    "Ablauf: Image laden (nur beim ersten Mal), Prüfsumme kontrollieren, Karte leeren, schreiben, "
                    "zur Kontrolle zurücklesen und die Einstellungen auf die Startpartition legen. Auf einem "
                    "USB-2-Kartenleser dauert das etwa 5 bis 10 Minuten.")
        self.b_write = FreshButton("Karte schreiben", task="write")
        self.b_write.setMinimumHeight(40)
        self.b_write.clicked.connect(self.start_write)
        self.stage = _label("")
        v.addWidget(self.stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFormat("%p %")
        self.bar.setTextVisible(True)
        v.addWidget(self.bar)
        self.b_cancel = QPushButton("Abbrechen")
        self.b_cancel.clicked.connect(self.cancel)
        self.b_cancel.setVisible(False)
        v.addWidget(self.b_cancel, 0, Qt.AlignLeft)
        self.write_note = _label("")
        self.write_note.setVisible(False)
        v.addWidget(self.write_note)

    def _page_boot(self, v):
        v.addWidget(_label(t("pi.boot.instructions")))
        self.boot_hint = _label(t("pi.boot.wait"), style=NOTE_STYLE)
        v.addWidget(self.boot_hint)
        v.addWidget(PiAnim("boot"))
        self.b_prov = FreshButton("Pi einrichten", task="provision")
        self.b_prov.setMinimumHeight(40)
        self.b_prov.clicked.connect(self.start_provision)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(140)
        v.addWidget(self.log_view)

    def _page_done(self, v):
        self.done_anim = PiAnim("done")
        v.addWidget(self.done_anim)
        self.done_label = _label("Noch nicht fertig. Hier steht die Zusammenfassung, sobald der Pi eingerichtet ist: "
                                 "Name, Adresse und wie du ihn verbindest.")
        v.addWidget(self.done_label)
        self.laser_note = _label()
        self.laser_note.hide()
        v.addWidget(self.laser_note)
        self.check_note = _label()
        self.check_note.hide()
        v.addWidget(self.check_note)
        self.check_grid = pc.CameraCheck()
        self.check_grid.changed.connect(self._check_action)
        v.addWidget(self.check_grid)
        self.b_check = FreshButton(t("pi.check.start"), task="pi-check")
        self.b_check.clicked.connect(self._check_or_save)
        self.b_retry = QPushButton(t("pi.check.retry"))
        self.b_retry.setAutoDefault(False)
        self.b_retry.clicked.connect(self._check_devices)
        self.b_retry.hide()
        v.addWidget(self.b_retry, 0, Qt.AlignLeft)

    # ------------------------------------------------------------ navigation
    def current_key(self) -> str:
        return PAGE_KEYS[self.stack.currentIndex()]

    def go_to(self, key: str) -> None:
        i = PAGE_KEYS.index(key)
        self.stack.setCurrentIndex(i)
        self.nav.setCurrentRow(i)
        self.head.setText(f"{i + 1}. {self.nav.item(i).text()}")
        if key == "card":
            self.load_cards()
        if key == "settings":
            self.fill_wifi()
            if not self.wifi_hook and not _no_prompts():
                self.rescan_wifi()
            self.check_existing()
        self._refresh_nav()

    def can_leave(self) -> str:
        k = self.current_key()
        if k == "start" and self.image is None:
            return "Erst muss die Liste geladen sein."
        if k == "card" and (self.card is None or not self.erase_ok.isChecked()):
            return "Karte wählen und das Löschen bestätigen."
        if k == "settings":
            pr = self.settings().problems()
            return pr[0] if pr else ""
        if k == "write" and not self.written:
            return "Die Karte ist noch nicht geschrieben."
        if k == "boot" and not self.result:
            return "Der Pi ist noch nicht eingerichtet."
        return ""

    def _refresh_nav(self) -> None:
        k = self.current_key()
        self.b_back.setEnabled(k != "start" and not self._busy and not (k == "done"))
        checking = k == "done" and bool(self._check_host) and not self._cameras_done
        done = k == "done" and not checking
        self.b_check.setVisible(checking)
        self.b_check.setEnabled(checking and not self._busy and
                                (not self.check_grid.rows or self.check_grid.ready()))
        self.b_back.setVisible(k != "done")
        if (done and self.footer.indexOf(self.b_close) == 0) or (not done and self.footer.indexOf(self.b_close) != 0):
            self.footer.removeWidget(self.b_close)
            self.footer.insertWidget(-1 if done else 0, self.b_close)
        # Keep the original confirmation dialogs and separate clicks. A return to a
        # completed page still offers the operation as an optional secondary action.
        for button, page in ((self.b_write, "write"), (self.b_prov, "boot")):
            button.setVisible(k == page and not (page == "write" and self.written))
            button.setEnabled(k == page and not self._busy)
        ready = self.image is not None and self.card is not None and self.erase_ok.isChecked()
        self.b_write.setEnabled(k == "write" and not self.written and ready and not self._busy)
        primary = self.b_next
        if checking:
            primary = self.b_check
        elif done:
            primary = self.b_close
        elif k == "write" and not self.written:
            primary = self.b_write
        elif k == "boot" and not self.result:
            primary = self.b_prov
        for button in (self.b_close, self.b_write, self.b_prov, self.b_check, self.b_next):
            name = "primary" if button is primary else ""
            if button.objectName() != name:
                button.setObjectName(name)
                button.style().unpolish(button)
                button.style().polish(button)
        self.b_next.setVisible(primary is self.b_next)
        why = self.can_leave()
        self.b_next.setEnabled(not why and not self._busy)
        self.note._kind = "note"
        if k == "write" and not self.written:
            self.note._kind = "attention"
            why = t("pi.write.target", target=self.card.label()) if ready else t("pi.write.select")
        self.note.setText("" if self._busy else why)
        self.note.setVisible(bool(self.note.text()))

    def next(self) -> None:
        if self.current_key() == "settings":
            pr = self.settings().problems()
            self.settings_note.setText("\n".join(pr))
            self.settings_note.setVisible(bool(pr))
        if self.can_leave() or self._busy:
            return
        i = self.stack.currentIndex()
        if i + 1 < len(PAGE_KEYS):
            self.go_to(PAGE_KEYS[i + 1])

    def back(self) -> None:
        i = self.stack.currentIndex()
        if i > 0 and not self._busy:
            self.go_to(PAGE_KEYS[i - 1])

    # ------------------------------------------------------------ threads
    def _thread(self, fn, done_tag: str) -> None:
        self._busy = True
        self._refresh_nav()

        def run():
            try:
                self._q.put((done_tag, fn(), None))
            except Exception as e:  # noqa: BLE001
                self._q.put((done_tag, None, e))
        threading.Thread(target=run, daemon=True, name="pi-setup").start()

    def _progress(self, stage: str, done: int, total: int) -> None:
        self._q.put(("progress", (stage, done, total), None))

    def _log(self, line: str) -> None:
        self._q.put(("log", line, None))

    def _drain(self) -> None:
        if self._job:
            self._poll_job()
        while True:
            try:
                tag, val, err = self._q.get_nowait()
            except queue.Empty:
                break
            if tag == "progress":
                self._show_progress(*val)
            elif tag == "log":
                self.log_view.appendPlainText(val)
            else:
                getattr(self, f"_on_{tag}")(val, err)

    def _show_progress(self, stage: str, done: int, total: int) -> None:
        pct = f" {100 * done / total:.0f} %" if total else ""
        self.stage.setText(STAGE_TEXT.get(stage, stage) + " …" + pct)
        self.bar.setValue(int(1000 * done / total) if total else 0)

    # ------------------------------------------------------------ 1 list
    def image_dir(self) -> str:
        return self.cache_dir or writer.cache_dir()

    def load_list(self) -> None:
        self.image_label.setText("Lade die Liste von Raspberry Pi …")
        hook = self.os_list_hook
        if isinstance(hook, dict):
            self._thread(lambda: (hook, None), "list")
            return
        folder, fetcher = self.image_dir(), self.list_fetcher
        self._thread(lambda: images.fetch_cached(folder, fetcher), "list")

    def _on_list(self, res, err) -> None:
        self._busy = False
        if err is not None:
            self.image_label.setText(f"Liste nicht erreichbar: {err}. Internet prüfen, dann „Liste neu laden“.")
            self.offline_note.setVisible(False)
            self._refresh_nav()
            return
        d, self.list_age = res
        self.os_list = d
        self.model_list = [m for m in images.models(d) if any(t.endswith("64bit") or t.endswith("32bit")
                                                               for t in m.tags)]
        self.model.blockSignals(True)
        self.model.clear()
        for m in self.model_list:
            self.model.addItem(m.name)
        pick = next((i for i, m in enumerate(self.model_list) if "pi3" in " ".join(m.tags)), 0)
        self.model.setCurrentIndex(pick)
        self.model.blockSignals(False)
        self._model_changed()

    def _model_changed(self) -> None:
        self.image = None
        i = self.model.currentIndex()
        if self.os_list is not None and 0 <= i < len(self.model_list):
            try:
                self.image = images.choose(self.os_list, self.model_list[i].tags)
                im = self.image
                self.image_label.setText(f"{im.name}, Stand {im.release_date}, Download "
                                         f"{images.human_size(im.download_size)}")
            except LookupError as e:
                self.image_label.setText(str(e))
        self._show_offline()
        self._refresh_nav()

    def image_cached(self) -> bool:
        im = self.image
        if im is None:
            return False
        path = os.path.join(self.image_dir(), im.file_name)
        return os.path.exists(path) and (not im.download_size or os.path.getsize(path) == im.download_size)

    def _show_offline(self) -> None:
        """Offline: say that the saved list is used, and whether the image is already here."""
        if self.list_age is None:
            self.offline_note.setVisible(False)
            return
        day = time.strftime("%d.%m.%Y", time.localtime(self.list_age))
        text = f"Kein Internet: AxolBeam nimmt die gespeicherte Liste vom {day}."
        if self.image is not None:
            text += (" Das Image ist schon geladen – Schreiben geht auch ohne Internet." if self.image_cached() else
                     " Das Image ist aber noch nicht geladen. Dafür braucht es einmal Internet.")
        self.offline_note.setText(text)
        self.offline_note.setVisible(True)

    # ------------------------------------------------------------ 2 card
    def load_cards(self) -> None:
        self.card_list.clear()
        self.card = None
        try:
            found = self.disks_hook() if self.disks_hook else disks.cards()
        except Exception as e:  # noqa: BLE001
            found = []
            self.card_note.setText(f"Laufwerke lesen ging nicht: {e}")
        for d in found:
            it = QListWidgetItem(d.label())
            it.setData(Qt.UserRole, d)
            self.card_list.addItem(it)
        if found:
            self.card_list.setCurrentRow(0)
            self.card_note.setVisible(False)
        else:
            self.card_note.setText("Keine SD-Karte gefunden. Karte in den Kartenleser stecken und „Neu suchen“.")
            self.card_note.setVisible(True)
        self._refresh_nav()

    def _card_changed(self) -> None:
        it = self.card_list.currentItem()
        new = it.data(Qt.UserRole) if it is not None else None
        if new is not self.card:
            self.erase_ok.setChecked(False)          # a new card needs a new yes
        self.card = new
        if new is not None and new.size < SMALL_CARD:
            self.card_note.setText(f"Die Karte hat nur {images.human_size(new.size)}. Das kann knapp werden – "
                                   "empfohlen sind 16 GB oder mehr.")
            self.card_note.setVisible(True)
        elif new is not None:
            self.card_note.setVisible(False)
        self._refresh_nav()

    # ------------------------------------------------------------ 3 WLAN and name
    def fill_wifi(self) -> None:
        """WLAN name from this PC, the networks in reach as a list."""
        cur, nets, error = (*self.wifi_hook(), "") if self.wifi_hook else _wifi_scan()
        self._display_wifi(cur, nets, error)

    def rescan_wifi(self):
        if self._scanning:
            return
        if self.wifi_hook or _no_prompts():
            return self.fill_wifi()
        self._scanning = True
        self.retry_wifi.setEnabled(False)
        self.retry_wifi.setText(t("pi.wifi.scanning"))

        def scan():
            from ..pi_setup.wifi import request_scan
            state = request_scan()
            if not state:
                time.sleep(4)  # Windows updates its network list asynchronously.
            cur, nets, err = _wifi_scan()
            return cur, nets, err or state

        def run():
            try:
                result = scan()
            except Exception:
                result = ("", [], "unavailable")
            self._q.put(("wifi", result, None))
        threading.Thread(target=run, daemon=True, name="pi-wifi").start()

    def _on_wifi(self, result, err):
        self._scanning = False
        self.retry_wifi.setEnabled(True)
        self.retry_wifi.setText(t("pi.wifi.retry"))
        if self.current_key() == "settings":
            self._display_wifi(*result, prefill=False)

    def _display_wifi(self, cur, nets, error, *, prefill=True):
        nets = list(nets)
        self.wifi_note.setVisible(bool(error))
        self.location_settings.setVisible(error == "location")
        hint = "connected" if cur and error == "location" and self.ssid.text() in ("", cur) else error
        self.wifi_note.setText(t("pi.wifi." + hint) if hint else "")
        if cur and cur not in nets:
            nets = [cur] + nets
        if prefill and not self.ssid.text() and cur:
            self.ssid.setText(cur)
        self.ssid_pick.clear()
        self.ssid_pick.addItem(t("pi.network.scan" if nets or error else "pi.network.empty"))
        self.ssid_pick.setVisible(not error or bool(nets and nets != [self.ssid.text()]))
        for n in nets:
            self.ssid_pick.addItem(n)
        self.ssid_pick.setEnabled(bool(nets))

    def _ssid_picked(self, i: int) -> None:
        if i > 0:
            self.ssid.setText(self.ssid_pick.itemText(i))
            self.wifi_pw.setFocus()

    def check_existing(self) -> None:
        """Is a AxolBeam-Pi already on the network? Then the new one needs another name. In the test mode only
        with a hook (never the real network)."""
        fn = self.discover_hook
        if fn is None:
            if _no_prompts():
                return
            from ..remote.pairing import discover
            fn = discover

        def run():
            try:
                self._q.put(("existing", fn(), None))
            except Exception as e:  # noqa: BLE001
                self._q.put(("existing", [], e))
        threading.Thread(target=run, daemon=True, name="pi-find").start()

    def _on_existing(self, found, err) -> None:
        self.existing = list(found or [])
        self._show_existing()

    def _show_existing(self) -> None:
        name = self.hostname.text().strip().lower()
        same = [p for p in getattr(self, "existing", []) if str(p.get("name", "")).lower() == name]
        if same:
            self.host_note.setText(f"Im Netz gibt es schon einen „{name}“ ({same[0].get('host', '')}). Gib dem neuen "
                                   f"Pi einen anderen Namen, z. B. {name}-2.")
        self.host_note.setVisible(bool(same))

    # ------------------------------------------------------------ 3 settings
    def settings(self) -> customize.Settings:
        return customize.Settings(hostname=self.hostname.text().strip().lower(), user=self.user.text().strip(),
                                  ssh_key=self.ssh_public_key(), wifi_ssid=self.ssid.text().strip(),
                                  wifi_password=self.wifi_pw.text(), country=self.country.text().strip().upper(),
                                  password=self.user_pw.text())

    def key_dir(self) -> str:
        return os.path.join(config_dir(), "pi_ssh")

    def ssh_public_key(self) -> str:
        try:
            return customize.ssh_key_pair(self.key_dir())[1]
        except Exception:  # noqa: BLE001
            return ""

    # ------------------------------------------------------------ 4 write
    def start_write(self) -> None:
        if self._busy or self.image is None or self.card is None:
            return
        st = self.settings()
        pr = st.problems()
        if pr:
            self.write_note.setText("\n".join(pr))
            self.write_note.setStyleSheet(_st(WARN_STYLE))
            self.write_note.setVisible(True)
            return
        if not _no_prompts() and QMessageBox.question(
                self, "Karte schreiben", f"„{self.card.label()}“ wird komplett gelöscht und neu beschrieben. "
                                         "Weiter?") != QMessageBox.Yes:
            return
        self.boot_files = customize.files_for(st, self.image.cloud_init)
        self.written = False
        self.write_note.setVisible(False)
        self.b_write.setEnabled(False)
        self.b_cancel.setVisible(True)
        self._cancel.clear()
        im = self.image

        def prepare():
            path = writer.download(im, self.cache_dir or None, self._progress, self._cancel,
                                   opener=self.image_opener)
            writer.verify(path, im, self._progress, self._cancel)
            if self.target_file:                   # tests: into a file, never onto a card
                writer.write(path, self.target_file, im, self._progress, self._cancel)
                if self.boot_dir_hook:
                    customize.apply(self.boot_dir_hook, self.boot_files)
                return "file"
            return path
        self._thread(prepare, "prepared")

    def _on_prepared(self, path, err) -> None:
        if err is not None:
            return self._write_failed(err)
        if path == "file":
            return self._write_ok()



        import secrets
        job_dir = os.path.join(tempfile.gettempdir(), "axolbeam-flash-" + secrets.token_hex(16))
        try:
            os.mkdir(job_dir)
            self._job = os.path.join(job_dir, "job.json")
            # On Windows the OS removes the payload when the last process closes it,
            # including abnormal exits. The helper opens it with matching sharing.
            self._job_handle = open(self._job, "x", encoding="utf-8", opener=flash.job_opener)
            json.dump({"disk": dataclasses.asdict(self.card), "image": path,
                       "info": dataclasses.asdict(self.image), "files": self.boot_files}, self._job_handle)
            self._job_handle.flush()
        except (OSError, ValueError, TypeError) as exc:
            self._clear_job()
            return self._write_failed(exc)
        self.stage.setText("Warte auf die Freigabe von Windows (Adminrechte). Bitte die Windows-Frage mit Ja "
                           "beantworten – sie blinkt evtl. unten in der Taskleiste.")
        self._launched = False
        self._launch_t = time.time()
        job, hook = self._job, self.launch_hook

        def launch():
            if hook is not None:
                return hook(job)
            try:                              # ShellExecute from a worker thread wants COM
                import ctypes
                ctypes.windll.ole32.CoInitializeEx(None, 0x2 | 0x4)
            except Exception:  # noqa: BLE001
                pass
            return flash.launch_elevated(job)
        self._thread(launch, "launched")      # the question blocks: not in the window's thread

    def _on_launched(self, ok, err) -> None:
        if not self._job:
            return
        if ok and err is None:
            self._launched = True
            self._launch_t = time.time()
            if not flash.read_status(self._job[:-5] + ".status.json"):
                self.stage.setText("Freigabe erteilt. Der Schreib-Helfer startet …")
            return
        self._clear_job()
        self._write_failed(err or RuntimeError(DECLINED))

    def _clear_job(self):
        path, self._job = self._job, ""
        handle, self._job_handle = self._job_handle, None
        if handle is None:
            return
        from contextlib import suppress
        with suppress(OSError):
            handle.close()
        status = path[:-5] + ".status.json"
        for item in (path, path + ".cancel", status, status + ".result", status + ".tmp", status + ".result.tmp"):
            with suppress(OSError):
                os.unlink(item)
        with suppress(OSError):
            os.rmdir(os.path.dirname(path))

    def _poll_job(self) -> None:
        stp = self._job[:-5] + ".status.json"
        s = flash.read_status(stp)
        if not s:
            if self._launched and time.time() - self._launch_t > 30:
                self.stage.setText("Der Schreib-Helfer meldet sich noch nicht. Läuft er? Sonst „Abbrechen“ und "
                                   "nochmal „Karte schreiben“.")
            return
        if s.get("total"):
            self._show_progress(s.get("stage", ""), int(s.get("done", 0)), int(s.get("total", 0)))
        elif s.get("stage"):
            self.stage.setText(STAGE_TEXT.get(s["stage"], s["stage"]) + " …")
        if s.get("finished"):
            self._clear_job()
            if s.get("error"):
                self._write_failed(RuntimeError(s["error"]))
            else:
                self._write_ok(s.get("boot", ""))

    def _write_ok(self, letter: str = "") -> None:
        self._busy = False
        self.written = True
        self.b_cancel.setVisible(False)
        self.b_write.setEnabled(True)
        self.bar.setValue(1000)
        self.stage.setText("Karte fertig geschrieben und geprüft.")
        if letter and os.name == "nt":
            _eject(letter)
        self.write_note.setText("Du kannst die Karte jetzt herausnehmen.")
        self.write_note.setStyleSheet(_st(OK_STYLE))
        self.write_note.setVisible(True)
        self._refresh_nav()

    def _write_failed(self, err) -> None:
        self._busy = False
        self.b_cancel.setVisible(False)
        self.b_write.setEnabled(True)
        self.write_note.setText(f"Schreiben ging nicht: {err}")
        self.write_note.setStyleSheet(_st(WARN_STYLE))
        self.write_note.setVisible(True)
        self._refresh_nav()

    def cancel(self) -> None:
        self._cancel.set()
        if self._job:
            open(self._job + ".cancel", "w").close()

    # ------------------------------------------------------------ 5 provision
    def start_provision(self) -> None:
        if self._busy:
            return
        st = self.settings()
        key = os.path.join(self.key_dir(), "id_ed25519")
        known = os.path.join(self.key_dir(), "known_hosts")
        host = f"{st.hostname}.local"
        self.log_view.clear()
        self.b_prov.setEnabled(False)
        self._cancel.clear()
        fn = self.provision_hook or provision.provision
        # The user plugs USB devices in after boot. Only install streams on explicit request.
        options = {} if self.provision_hook else {"setup_cameras": False}
        self._check_user = st.user
        self._thread(lambda: fn(host, st.user, key, known, log=self._log, stop=self._cancel,
                                **options), "provisioned")

    def _on_provisioned(self, res, err) -> None:
        self._busy = False
        self.b_prov.setEnabled(True)
        if err is not None:
            self.log_view.appendPlainText(f"Fehler: {err}")
            self._refresh_nav()
            return
        self.result = res
        self._take_over(res.get("spec", ""))
        self._check_host = res.get("host", "")
        panel = getattr(self.win, "camera_panel", None)
        cameras = pc.configured(panel)
        usb = any(pc.is_usb(c) for c in cameras)
        self._cameras_done = not cameras
        self._controller_online = False
        self._controller_seen = False
        self.done_label.setStyleSheet(_st(OK_STYLE))
        summary = t("pi.check.paired", host=self._check_host, ip=res.get("ip", ""))
        self.done_label.setText("\n".join([summary] + [c["url"] for c in res.get("cameras", [])]))
        self._camera_note(t("pi.check.usb" if usb else "pi.check.review"))
        self.check_note.setVisible(bool(cameras))
        self.go_to("done")
        if self._check_host:
            self._start_watch()

    def _camera_note(self, text, kind="note"):
        self.check_note.setStyleSheet(notice_style(kind))
        self.check_note.setText(text)

    @property
    def _checked(self):
        return self._controller_online and self._cameras_done

    def _stop_watch(self):
        self._watch_stop.set()

    def _start_watch(self):
        self._stop_watch()
        stop = self._watch_stop = threading.Event()
        self.destroyed.connect(stop.set)
        self._on_laser((stop, "waiting"), None)
        out = self._q

        def report(state):
            out.put(("laser", (stop, state), None))

        threading.Thread(target=provision.watch_controller, args=(self._check_host, stop, report),
                         daemon=True, name="pi-laser-status").start()

    def _on_laser(self, result, err):
        stop, state = result
        if stop is not self._watch_stop or stop.is_set():
            return
        if state == "waiting" and self._controller_seen:
            state = "lost"
        self._controller_online = state == "online"
        self._controller_seen |= self._controller_online
        kind = {"online": "ok", "waiting": "note"}.get(state, "attention")
        self.laser_note.setStyleSheet(notice_style(kind))
        self.laser_note.setText(t("pi.controller." + state))
        self.laser_note.show()

    def _check_action(self):
        saving = bool(self.check_grid.rows)
        self.b_check.setText(t("pi.check.confirm" if saving else "pi.check.start"))
        self.b_check.task = "pi-confirm" if saving else "pi-check"
        self._refresh_nav()

    def _check_or_save(self):
        if self._busy or self._cameras_done:
            return
        if not self.check_grid.rows:
            self._check_devices()
            return
        if not self.check_grid.ready():
            return
        jobs = self.check_grid.transfers()
        if jobs:
            self.check_grid.setEnabled(False)
            self.b_retry.setEnabled(False)
            self._camera_note(t("pi.transfer.running"))
            self._thread(lambda: pc.transfer_all(jobs), "controls")
        else:
            self._on_controls(({}, []), None)

    def _on_controls(self, result, err):
        self._busy = False
        self.check_grid.setEnabled(True)
        self.b_retry.setEnabled(True)
        self._refresh_nav()
        if err or not self.check_grid.ready():
            self._camera_note(t("pi.check.review"), "attention")
            return
        verified, failed = result
        try:
            if not self.check_grid.apply(self.win.camera_panel, verified):
                self._camera_note(t("pi.check.review"), "attention")
                return
        except OSError:
            self._camera_note(t("pi.check.save_error"), "attention")
            return
        self._cameras_done = True
        notes = [t("pi.check.saved")]
        if failed:
            notes.append(t("pi.transfer.failed", names=", ".join(failed)))
        elif any(set(values) - {"_camera_id"} for values in verified.values()):
            notes.append(t("pi.transfer.ok"))
        self._camera_note("\n".join(notes), "attention" if failed else "ok")
        self.b_retry.hide()
        self._check_action()

    def _check_devices(self):
        if self._busy or not self._check_host:
            return
        self.check_grid.clear()
        self.b_retry.hide()
        self.done_anim.hide()
        self._camera_note(t("pi.check.running"))
        self._check_action()
        usb = any(pc.is_usb(c) for c in pc.configured(getattr(self.win, "camera_panel", None)))
        host, user, folder = self._check_host, self._check_user, self.key_dir()
        def check():
            from ..camera import pi_controls
            if not usb:
                return [], False
            result = provision.setup_camera_streams(host, user, folder)
            for stream in result[0]:
                if pi_controls.camera_number(stream["url"]) is not None:
                    try:
                        stream["camera_id"] = pi_controls.camera_id(pi_controls.read(stream["url"], timeout=3))
                    except Exception:
                        pass  # Keep the manual live comparison available.
            return result
        self._thread(check, "peripherals")

    def _on_peripherals(self, result, err):
        self._busy = False
        if err:
            self._camera_note(t("pi.check.failed"), "attention")
            self._refresh_nav()
            return
        streams, failed = result
        cameras = pc.configured(getattr(self.win, "camera_panel", None))
        self.check_grid.populate(cameras, streams)
        self._camera_note(t("pi.check.install_error" if failed else "pi.check.review"),
                          "attention" if failed else "note")
        self.b_retry.show()
        self._check_action()

    def _take_over(self, spec: str) -> None:
        w = self.win
        if w is None or not spec:
            return
        try:
            w.device.connection = "axolbeam_pi"
            w.device.address = spec
            from ..camera.still import register_device
            register_device(w.device)
            from ..core import devices as D
            D.save(w.device)
            if hasattr(w, "_apply_profile_address"):
                w._apply_profile_address()
            w.console.write(f"AxolBeam-Pi eingerichtet und gekoppelt: {spec}", "")
        except Exception:  # noqa: BLE001
            pass

    def showEvent(self, ev):
        super().showEvent(ev)
        if self.os_list is None and not self._busy:
            self.load_list()

    def closeEvent(self, ev):
        if self._busy and self.current_key() == "write" and not _no_prompts():
            if QMessageBox.question(self, "Schließen", "Die Karte wird gerade geschrieben. Abbrechen und "
                                                       "schließen?") != QMessageBox.Yes:
                ev.ignore()
                return
            self.cancel()
        self._cancel.set()
        super().closeEvent(ev)


def _eject(letter: str) -> None:
    """Make the card safe to pull (the boot partition is the only volume)."""
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        ps = (f"$v=(New-Object -ComObject Shell.Application).Namespace(17).ParseName('{letter}:');"
              "if($v){$v.InvokeVerb('Eject')}")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=20,
                       creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        pass
