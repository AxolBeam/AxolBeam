"""Stage 13 in the window: Devices (Alt+Shift+D) with Find My Laser and Create Manually,
controller kinds and connections, Custom GCode, extra devices (rules), the interface for
other programs (port 19000, only this computer) and the File List of the controller."""
from __future__ import annotations
from .dialog_actions import DialogActions
from .number_field import ExactSpin
from .winfit import fit_resize

import os
import re
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QTableWidget, QTabWidget, QVBoxLayout, QWidget)

from ..core import devices as D
from ..core.auxdev import EVENTS, KINDS, AuxRunner, rule_problems, rules_of
from ..core.device import DeviceProfile
from ..core.dialect import FIRMWARES, LATER, LIVE
from .device_list_ui import DevicesDialog
from .small_tools_ui import FileListDialog


def _no_prompts():
    return bool(os.environ.get("LASERWERK_NO_PROMPTS"))


class WelcomeDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        from .branding import Logo
        from .texts import t
        self.setWindowTitle(t("brand.setup"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(Logo(116), 1)
        message = QLabel(t("brand.welcome"))
        message.setWordWrap(True)
        message.setAlignment(Qt.AlignCenter)
        layout.addWidget(message)
        self.never = QCheckBox(t("brand.never"))
        layout.addWidget(self.never, 0, Qt.AlignHCenter)
        actions = QHBoxLayout()
        actions.addStretch()
        later = QPushButton(t("brand.later"))
        later.clicked.connect(self.reject)
        actions.addWidget(later)
        start = QPushButton(t("brand.start"))
        start.setObjectName("primary")
        start.setDefault(True)
        start.clicked.connect(self.accept)
        actions.addWidget(start)
        layout.addLayout(actions)
        fit_resize(self, 400, 308)


# ====================================================================== create manually
class CreateDeviceDialog(QDialog):
    def __init__(self, parent=None, found: dict | None = None):
        super().__init__(parent)
        from . import i18n_de
        english = i18n_de.LANGUAGE == "en"
        from .texts import t as _tx
        self.setWindowTitle(_tx("device.new.title_found") if found else "Create Manually")
        self.setMinimumWidth(490)
        f = QFormLayout(self)
        self.kind = QComboBox()
        for k, t in FIRMWARES.items():
            self.kind.addItem(t, k)
        for t in LATER:                                  # shown, not selectable (rank C)
            self.kind.addItem(f"{t} (unavailable)" if english else f"{t} (nicht verfügbar)", "")
            it = self.kind.model().item(self.kind.count() - 1)
            it.setEnabled(False)
        self.conn = QComboBox()
        for k, t in (("serial", "Seriell / USB"), ("tcp", "Netzwerk (TCP/Telnet)"), ("websocket", "WebSocket"),
                     ("laserwerk_pi", "Netzwerk (AxolBeam-Pi)")):
            self.conn.addItem(t, k)
        self.address = QLineEdit()
        examples = {"serial": "COM7", "tcp": "192.168.1.50:23", "websocket": "ws://192.168.1.50:81",
                    "laserwerk_pi": "lwpi://axolbeam-pi.local"}
        self.conn.currentIndexChanged.connect(
            lambda: self.address.setPlaceholderText(examples.get(self.conn.currentData(), "")))
        self.address.setPlaceholderText(examples["serial"])
        # Laserwerk-Pi: search and pair (6-digit code shown by the Pi), the address becomes lwpi://host:port
        self.b_pi_pair = QPushButton("Suchen / Koppeln …")
        self.b_pi_pair.clicked.connect(self.pi_pair)
        self.b_pi_pair.setVisible(False)
        self.conn.currentIndexChanged.connect(
            lambda _i: self.b_pi_pair.setVisible(self.conn.currentData() == "laserwerk_pi"))
        self.name = QLineEdit()
        self.name.setPlaceholderText(_tx("device.new.name_hint"))
        self.w, self.h = ExactSpin(), ExactSpin()
        for s, v in ((self.w, 400.0), (self.h, 400.0)):
            s.setRange(1, 5000)
            s.setDecimals(1)
            s.setSuffix(" mm")
            s.setValue(v)
        self.origin = QComboBox()
        for k, t in (("bl", "unten links"), ("tl", "oben links"), ("tr", "oben rechts"), ("br", "unten rechts")):
            self.origin.addItem(t, k)
        self.home = QCheckBox("Homefahrt beim Verbinden")
        self.smax = QSpinBox()
        self.smax.setRange(1, 100000)
        self.smax.setValue(1000)
        from .tips import tip
        tip(self.origin, "The corner of the work area where the machine counts from zero (X0 Y0). Most lasers: bottom left or top left.",
            "Die Ecke der Arbeitsfläche, von der die Maschine ab Null zählt (X0 Y0). Bei den meisten Lasern unten links oder oben links.")
        tip(self.smax, "The highest power value your controller understands (GRBL setting $30). 1000 is usual, some use 255.",
            "Der höchste Leistungswert, den deine Steuerung versteht (GRBL-Einstellung $30). Üblich sind 1000, manche nutzen 255.")
        tip(self.home, "After connecting, the head first drives to its end switches to learn where zero is (homing). "
                       "Leave it off when your laser has no limit switches.",
            "Nach dem Verbinden fährt der Kopf zuerst an die Endschalter, um den Nullpunkt zu lernen (Homefahrt). "
            "Lass es aus, wenn dein Laser keine Endschalter hat.")
        tip(self.name, "Any name, for example the model of your laser.",
            "Ein beliebiger Name, zum Beispiel das Modell deines Lasers.")

        from .glas_dialog import InfoButton
        self.info = InfoButton()
        f.addRow(self.info)
        f.setAlignment(self.info, Qt.AlignRight)
        from .texts import bind as _bind
        self.hint_origin, self.hint_home, self.hint_smax = QLabel(), QLabel(), QLabel()
        for lab, key in ((self.hint_origin, "device.new.origin_hint"), (self.hint_home, "device.new.home_hint"),
                         (self.hint_smax, "device.new.smax_hint")):
            lab.setWordWrap(True)
            lab.setObjectName("soft")
            lab.setMinimumWidth(280)
            lab.setVisible(False)
            _bind(lab, key)
            self.info.toggled.connect(lab.setVisible)
            f.addRow(lab)
        self.l_smax = QLabel()
        _bind(self.l_smax, "device.new.smax")
        for t, w in ((_tx("device.new.name"), self.name), ("Steuerung", self.kind), ("Verbindung", self.conn),
                     ("Adresse / Port", self.address), ("Breite", self.w), ("Höhe", self.h),
                     ("Nullpunkt", self.origin), (self.l_smax, self.smax),
                     ("", self.home), ("", self.b_pi_pair)):
            f.addRow(t, w)
        self.support = QLabel()
        self.support.setWordWrap(True)
        self.support.setMinimumWidth(280)
        f.addRow(self.support)
        self._show_support()
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.b_ok = bb.button(QDialogButtonBox.Ok)
        self.name.textChanged.connect(lambda s: self.b_ok.setEnabled(bool(s.strip())))
        self.b_ok.setEnabled(False)             # a name is needed, the grey hint says so
        self.name.setFocus()
        self.kind.currentIndexChanged.connect(self._kind)
        if found:
            i = self.kind.findData(found.get("firmware", "grbl"))
            self.kind.setCurrentIndex(max(0, i))
            self.address.setText(found.get("port", ""))
            self.name.setText(found.get("name", ""))
        # values read from the controller ($$) during Find My Laser: shown, the user confirms
        self.settings = dict((found or {}).get("settings") or {})
        if self.settings:
            if 130 in self.settings and self.settings[130] > 0:
                self.w.setValue(self.settings[130])
            if 131 in self.settings and self.settings[131] > 0:
                self.h.setValue(self.settings[131])
            if 30 in self.settings and self.settings[30] > 0:
                self.smax.setValue(int(self.settings[30]))
            self.read_note = QLabel()
            _bind(self.read_note, "device.new.read_note")
            self.read_note.setWordWrap(True)
            f.insertRow(0, self.read_note)

    def pi_pair(self):
        from ..remote import pairing
        from .pi_ui import PiPairDialog
        host, port = "", 7420
        try:
            if self.address.text().strip():
                host, port = pairing.parse_spec(self.address.text().strip())
        except ValueError:
            pass
        dlg = PiPairDialog(self, host=host, port=port)
        if dlg.exec() and dlg.spec:
            self.address.setText(dlg.spec)
        return dlg

    def _show_support(self):
        live = self.kind.currentData() in LIVE
        self.support.setText("" if live else
                             "Nur Dateiausgabe. Dieses Profil unterstützt keine direkte Maschinensteuerung.")
        self.support.setVisible(not live)
        for widget in (self.conn, self.address, self.home, self.b_pi_pair):
            widget.setEnabled(live)
        if not live:
            self.home.setChecked(False)

    def _kind(self):
        self._show_support()
        k = self.kind.currentData()
        # S max always follows the kind (also when switching back to GRBL)
        self.smax.setValue({"marlin": 255, "smoothie": 1}.get(k, 1000))

    def profile(self) -> DeviceProfile:
        p = DeviceProfile(name=self.name.text().strip() or "Laser", width=self.w.value(), height=self.h.value(),
                          origin=self.origin.currentData(), auto_home=self.home.isChecked(),
                          s_max=float(self.smax.value()))
        p.focus_setup = {"method": "pending"}
        p.firmware = self.kind.currentData() or "grbl"
        p.connection = self.conn.currentData()
        p.address = self.address.text().strip()
        if p.connection == "laserwerk_pi" and p.address and not p.address.startswith("lwpi://"):
            from ..remote import pairing
            try:
                p.address = pairing.spec_of(*pairing.parse_spec(p.address))
            except ValueError:
                pass
        if p.firmware == "marlin":
            p.transfer_mode = "synchronous"         # no character counting
        if getattr(self, "settings", None):
            # speeds, accelerations, corner accuracy from $$; the size and S max the user saw win
            w, h, smax = p.width, p.height, p.s_max
            p.from_controller(self.settings)
            p.width, p.height, p.s_max = w, h, smax
        return p


# ====================================================================== custom gcode and extra devices
class ExtrasDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        dev = win.device
        self.setWindowTitle("Eigener G-Code und Zusatzgeräte")
        v = QVBoxLayout(self)
        tabs = QTabWidget()
        v.addWidget(tabs)
        w = QWidget()
        f = QFormLayout(w)
        self.fields = {}
        for key, label, hint in (("cmd_laser_on", "Laser an", "statt M3 S0 / M4 S0; {power} = Leistung der Ebene (S)"),
                                 ("cmd_laser_off", "Laser aus", "statt M5 S0"),
                                 ("cmd_air_on", "Air an", f"statt {dev.air_command}"),
                                 ("cmd_air_off", "Air aus", "statt M9")):
            e = QLineEdit(getattr(dev, key, ""))
            e.setPlaceholderText(hint)
            f.addRow(label, e)
            self.fields[key] = e
        self.start = QPlainTextEdit(dev.start_gcode)
        self.end = QPlainTextEdit(dev.end_gcode)
        for t in (self.start, self.end):
            t.setMaximumHeight(70)
        f.addRow("Start", self.start)
        f.addRow("Ende", self.end)
        tabs.addTab(w, "Custom GCode")
        w = QWidget()
        lv = QVBoxLayout(w)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Aktiv", "Wann", "Was", "Befehl / Makro / Adresse", "Nachlauf (s)"])
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.setColumnWidth(3, 280)
        lv.addWidget(self.table)
        r = QHBoxLayout()
        for t, fn in (("Neue Regel", lambda: self._add_row({})), ("Entfernen", self._del_row),
                      ("Absaugung mit Nachlauf", self._preset_extract)):
            b = QPushButton(t)
            b.clicked.connect(lambda _=False, f=fn: f())
            r.addWidget(b)
        lv.addLayout(r)
        lv.addWidget(QLabel("Adressen nur im eigenen Netz (z. B. Home Assistant Webhook). Ein neuer Start bricht "
                            "noch laufende Nachläufe ab."))
        for rule in dev.aux_rules or []:
            self._add_row(rule)
        tabs.addTab(w, "Zusatzgeräte")
        w = QWidget()
        f = QFormLayout(w)
        self.api_on = QCheckBox("Enable Permanent API Access Port (nur dieser Rechner)")
        self.api_on.setChecked(dev.api_port_enabled)
        self.api_port = QSpinBox()
        self.api_port.setRange(1024, 65535)
        self.api_port.setValue(dev.api_port)
        f.addRow(self.api_on)
        f.addRow("Fixed Port Number", self.api_port)
        f.addRow(QLabel("Befehle: PING, STATUS, LOAD <Datei>, START (nur nach Bestätigung im Programm)"))
        tabs.addTab(w, "Schnittstelle")
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        fit_resize(self, 760, 420)

    def _add_row(self, rule: dict):
        r = self.table.rowCount()
        self.table.insertRow(r)
        on = QCheckBox()
        on.setChecked(rule.get("enabled", True))
        ev, kd = QComboBox(), QComboBox()
        for k, t in EVENTS.items():
            ev.addItem(t, k)
        for k, t in KINDS.items():
            kd.addItem(t, k)
        ev.setCurrentIndex(max(0, ev.findData(rule.get("event", "start"))))
        kd.setCurrentIndex(max(0, kd.findData(rule.get("kind", "gcode"))))
        val = QLineEdit(rule.get("value", "M8"))
        dl = ExactSpin()
        dl.setRange(0, 3600)
        dl.setValue(float(rule.get("delay", 0)))
        for c, w in enumerate((on, ev, kd, val, dl)):
            self.table.setCellWidget(r, c, w)

    def _del_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def _preset_extract(self):
        self._add_row({"event": "start", "kind": "gcode", "value": "M8"})
        self._add_row({"event": "end", "kind": "gcode", "value": "M9", "delay": 60})
        self._add_row({"event": "error", "kind": "gcode", "value": "M9", "delay": 60})

    def rules(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            w = [self.table.cellWidget(r, c) for c in range(5)]
            out.append({"enabled": w[0].isChecked(), "event": w[1].currentData(), "kind": w[2].currentData(),
                        "value": w[3].text().strip(), "delay": w[4].value()})
        return out

    def _ok(self):
        bad = rule_problems(self.rules())
        if bad:                      # never store a rule that cannot work
            self.win._warn("Zusatzgeräte", "\n".join(bad))
            return
        dev = self.win.device
        for k, e in self.fields.items():
            setattr(dev, k, e.text().strip())
        dev.start_gcode = self.start.toPlainText()
        dev.end_gcode = self.end.toPlainText()
        dev.aux_rules = self.rules()
        dev.api_port_enabled = self.api_on.isChecked()
        dev.api_port = self.api_port.value()
        self.win.device_changed()
        self.accept()


# SD card per firmware: (list, run prefix). FluidNC: $SD/List and $SD/Run=<file> (FluidNC wiki);
# grblHAL SD card plugin: $F lists, $F=<file> runs (grblHAL/Plugin_SD_card README).
FILE_COMMANDS = {"fluidnc": ("$SD/List", "$SD/Run="), "grblhal": ("$F", "$F=")}


# ====================================================================== API bridge
class _ApiBridge(QObject):
    request = Signal(str, str, object)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.request.connect(self._do, Qt.QueuedConnection)

    @Slot(str, str, object)
    def _do(self, cmd, arg, box):
        try:
            box["answer"] = self.win.api_command(cmd, arg)
        except Exception as e:
            box["answer"] = f"ERR {e}"
        box["event"].set()

    def dispatch(self, cmd, arg):
        box = {"event": threading.Event(), "answer": "ERR Zeitüberschreitung"}
        self.request.emit(cmd, arg, box)
        box["event"].wait(30)
        return box["answer"]


class _AuxFailBridge(QObject):
    """A failed extra-device rule (often in a timer or URL thread) -> status bar in the GUI thread."""
    failed = Signal(str)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.failed.connect(self._show, Qt.QueuedConnection)

    @Slot(str)
    def _show(self, text):
        if hasattr(self.win, "status_state"):
            self.win.status_state.setText(text)


# ====================================================================== mixin
class DevicesMixin:
    def _init_devices(self):
        # first start: no device profile yet (no profile file, no device.json) -> offer the setup wizard
        try:
            from ..core.device import default_path
            dd = os.path.join(D.config_dir(), "devices")
            have = os.path.isdir(dd) and any(n.endswith(".json") and n != "index.json" for n in os.listdir(dd))
            self._first_start = not have and not os.path.exists(default_path())
        except OSError:
            self._first_start = False
        self.setup_offer = None             # why the setup wizard was offered last ("first_start", "new_device")
        self._aux_fail_bridge = _AuxFailBridge(self)
        self.aux = AuxRunner(self._aux_gcode, self._aux_macro,
                             lambda t: self.bridge.line.emit(t, "") if hasattr(self, "bridge") else None,
                             on_fail=self._aux_fail_bridge.failed.emit, check=self._aux_check)
        self.api = None
        self._api_bridge = None
        self.api_confirm = None            # tests: function(text) -> bool instead of the question

    def _build_devices_menu(self, lt):
        lt.addSeparator()
        lt.addAction(self._act("Einrichtungsassistent...", self.setup_wizard, None, None,
                               "Neuen Laser Schritt für Schritt einrichten: Werte lesen, Nullpunkt, Fläche, Tempo"))
        lt.addAction(self._act("Devices...", self.devices_dialog, "Alt+Shift+D"))
        lt.addAction(self._act("Custom GCode und Zusatzgeräte...", self.extras_dialog))
        lt.addAction(self._act("Raspberry Pi einrichten...", self.pi_setup_wizard, None, None,
                               "Write the SD card and set up the Pi as AxolBeam-Pi (service, cameras, pairing)"))
        lt.addAction(self._act("AxolBeam-Pi koppeln...", self.pi_pair_dialog))
        lt.addAction(self._act("Unterbrochenen Auftrag fortsetzen...", lambda: self.resume_offer()))
        lt.addAction(self._act("File List...", self.file_list))

    def _finish_devices(self):
        # Make Default: the program starts with the default device
        try:
            dflt, act = D.default(), D.active()
            if dflt and act and dflt != act and dflt in D.names():
                self.switch_device(dflt)
        except Exception as e:      # noqa: BLE001
            self.status_state_text(f"Standardgerät nicht geladen: {e}")
        self._apply_profile_address()
        self.update_api()
        if getattr(self.device, "auto_connect", False) and self.device.address and not _no_prompts():
            QTimer.singleShot(800, lambda: self.connect_device(self.device.address))
        if getattr(self, "_first_start", False):
            self.offer_setup_wizard("first_start")


    def setup_wizard(self, found: dict | None = None):
        from .setup_wizard_ui import open_wizard
        return open_wizard(self, found=found)

    def pi_setup_wizard(self):
        from .pi_setup_ui import PiSetupWizard
        dlg = PiSetupWizard(self)
        self._pi_setup_dlg = dlg
        if not os.environ.get("LASERWERK_NO_PROMPTS"):
            dlg.exec()
        return dlg

    def setup_offer_enabled(self) -> bool:
        v = self.settings.value("setup_wizard_offer", True)
        return str(v).lower() not in ("false", "0", "no")

    def set_setup_offer_enabled(self, on: bool) -> None:
        self.settings.setValue("setup_wizard_offer", bool(on))

    def offer_setup_wizard(self, reason: str, device_name: str | None = None, found: dict | None = None) -> bool:
        """Offer the setup wizard (first start without a device profile, new device after Find My
        Laser). Can be switched off ("Nicht mehr anbieten"). Test mode: noted, never asked."""
        if not self.setup_offer_enabled():
            return False
        self.setup_offer = reason
        if _no_prompts():
            return True

        def ask():
            if reason == "first_start" and not self.isVisible():
                return                  # closed again meanwhile (or never shown): nobody would see the question
            from .texts import t
            if reason == "first_start":
                welcome = WelcomeDialog(self)
                accepted = welcome.exec() == QDialog.Accepted
                never = welcome.never
            else:
                box = QMessageBox(self)
                box.setWindowTitle(t("brand.setup"))
                box.setText(t("brand.new_device"))
                box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
                box.button(QMessageBox.Yes).setText(t("brand.start"))
                box.button(QMessageBox.No).setText(t("brand.later"))
                never = QCheckBox(t("brand.never"))
                box.setCheckBox(never)
                accepted = box.exec() == QMessageBox.Yes
            if never.isChecked():
                self.set_setup_offer_enabled(False)
            if accepted:
                if device_name and device_name != D.active() and not self.switch_device(device_name):
                    return
                self.setup_wizard(found=found)
        if reason == "first_start":
            QTimer.singleShot(1200, self, ask)
        else:
            ask()
        return True

    def _apply_profile_address(self):
        if hasattr(self, "laser"):
            self.laser.profile_address = getattr(self.device, "address", "") or ""
            self.laser.refresh_ports()
            self.fill_device_box()

    def fill_device_box(self):
        """Device choice in the Laser panel (beside the port): the profiles, the active one chosen."""
        box = getattr(self.laser, "device_box", None)
        if box is None:
            return
        try:
            names, act = D.names(), D.active()
        except Exception:      # noqa: BLE001
            names, act = [], None
        if not getattr(self, "_device_box_wired", False):
            box.activated.connect(lambda _i: self._device_box_picked())
            self._device_box_wired = True
        box.blockSignals(True)
        box.clear()
        for n in names:
            box.addItem(n, n)
        if not names:
            box.addItem(self.device.name or "Device", None)
        i = box.findData(act) if act else -1
        box.setCurrentIndex(i if i >= 0 else 0)
        box.blockSignals(False)

    def _device_box_picked(self):
        name = self.laser.device_box.currentData()
        try:
            act = D.active()
        except Exception:      # noqa: BLE001
            act = None
        if name and name != act and not self.switch_device(name):
            self.fill_device_box()

    # ---- devices
    def devices_dialog(self):
        dlg = DevicesDialog(self)
        if _no_prompts():
            return dlg
        dlg.exec()
        return dlg

    def switch_device(self, name: str):
        d = self.bridge.drv
        if d is not None:
            if getattr(d, "busy", False):            # never cut a running job short
                self._warn("Devices", "Ein Auftrag läuft. Das Gerät lässt sich erst danach wechseln.")
                return False
            if not _no_prompts() and QMessageBox.question(
                    self, "Devices", f"Die Verbindung zum aktuellen Gerät wird getrennt und „{name}“ aktiviert.\n\n"
                                     "Fortfahren?", QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No) != QMessageBox.Yes:
                return False
            self.disconnect_device()
        self.device = D.activate(name)
        self.probe_confirmed = False
        self._ref_tag = None
        self.invalidate_bed()
        self.invalidate_reference()
        self._apply_device()
        self.device_changed()
        if hasattr(self, "camera_panel"):
            try:
                from ..camera.store import CameraStore
                self.camera_panel.store = CameraStore.load()
                self.camera_panel._grid_cache.clear()
                self.camera_panel._fill_rows()
            except (OSError, ValueError, TypeError):
                self.camera_panel.store = CameraStore(path=os.path.join(D.config_dir(), "cameras.json"))
                self.camera_panel._grid_cache.clear()
                self.camera_panel._fill_rows()
                from .texts import t
                self._warn("AxolBeam", t("guide.camera_error"))
        if hasattr(self, "macros"):
            self.macros.macros = self.macros._load()
            self.macros._build()
        # every file of the device bundle: rotary and saved positions belong to the device too
        try:
            from .tools12_ui import _load_json
            self.rotary = _load_json("rotary.json", {})
        except Exception:
            self.rotary = {}
        if hasattr(self, "move") and hasattr(self.move, "_load_positions"):
            self.move.positions = self.move._load_positions()
            self.move._fill_positions()
        if hasattr(self, "print_cut"):
            if self.print_cut.get("xform"):
                from .texts import t as _tx
                self.alignment_gone(_tx("printcut.reset.done"))
            self.print_cut.clear()
        if hasattr(self, "update_enabled_modes"):
            self.update_enabled_modes()
        self._apply_profile_address()
        self.status_state_text(f"Gerät: {name}")
        return True

    def device_changed(self):
        self._frame_loop = False                # its lines were made with the old profile: this round is the last
        # a new name in Device Settings renames the profile (never a second profile)
        try:
            act = D.active()
            if act and self.device.name and self.device.name != act:
                try:
                    D.rename(act, self.device.name)
                except ValueError as e:
                    self._warn("Device Settings", f"Name nicht geändert: {e}")
                    self.device.name = act
        except Exception:      # noqa: BLE001
            pass
        self.device.save()
        try:
            D.save(self.device)
        except Exception:
            pass
        self.update_api()

    def find_my_laser(self, ports=None, factory=None):
        """Ask the serial ports with $I (nothing moves); only after the user agrees."""
        ports = D.serial_ports() if ports is None else ports
        if not ports:
            return []
        from .texts import t as _tx
        if self.beam_blocks_link():             # asking the ports opens them too
            return None
        d = self.bridge.drv
        held = d is not None and self.bridge.spec in ports
        if held and getattr(d, "busy", False):
            self._warn("Find My Laser", _tx("find.job_running"))
            return None
        if not _no_prompts() and QMessageBox.question(
                self, "Find My Laser", _tx("find.ask", ports=", ".join(ports))
                + ("\n\n" + _tx("find.ask.connected", port=self.bridge.spec) if held else "")
                + "\n\n" + _tx("find.ask.go"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return None
        if held:                    # a held port answers nobody: "Kein Laser gefunden" although it is there
            self.disconnect_device()
        scan = None
        if factory is None:
            from ..transport import SerialTransport
            first = int(self.device.baud or 115200)
            # other makers use other speeds (xTool 230400): try them too, the profile's own first
            scan = (lambda p: D.probe_bauds(lambda port, baud: SerialTransport(port, baud=baud), p, first=first))
        busy = {self.bridge.spec} if self.bridge.drv is not None else set()
        todo = [p for p in ports if p not in busy]
        # all ports at once in the background; the window keeps drawing meanwhile
        res: dict = {}
        threads = [threading.Thread(target=lambda p=p: res.__setitem__(p, scan(p) if scan else D.probe(factory, p)), daemon=True)
                   for p in todo]
        for t in threads:
            t.start()
        from PySide6.QtWidgets import QApplication
        import time as _time
        while any(t.is_alive() for t in threads):
            QApplication.processEvents()
            _time.sleep(0.03)
        return [res[p] for p in todo if res.get(p)]

    def extras_dialog(self):
        dlg = ExtrasDialog(self)
        if _no_prompts():
            return dlg
        dlg.exec()
        return dlg

    def file_list(self):
        FileListDialog(self).exec()

    def controller_files(self):
        d = self._drv()
        if not d:
            return [], "Nicht verbunden."
        cmds = FILE_COMMANDS.get(self.device.firmware)
        if not cmds:
            return [], "Diese Steuerung hat keine Dateiliste (nur FluidNC und grblHAL mit SD-Karte)."
        try:
            lines = d.command(cmds[0])
        except Exception as e:
            return [], f"Keine Antwort: {e}"
        out = []
        import re
        for l in lines:
            # FluidNC/grblHAL: [FILE:/a.nc|SIZE:123]; older Grbl_Esp32: [FILE:/a.nc SIZE:123]
            m = re.search(r"\[FILE:\s*(.+?)\s*[| ]SIZE:\s*(\d+)", str(getattr(l, "raw", None) or l))
            if m:
                out.append((m.group(1).strip(), int(m.group(2))))
        return out, f"{len(out)} Dateien"

    def run_controller_file(self, name: str) -> str:
        """Run a file from the controller's SD card - only after the same checks as Start
        (job running, alarm, rotary A, checklist, confirmation) and with the start rule."""
        d = self._drv()
        if not d:
            return "Nicht verbunden."
        cmds = FILE_COMMANDS.get(self.device.firmware)
        if not cmds:
            return "Diese Steuerung kann keine Dateien von der Karte starten."
        if getattr(d, "remote", False):          # a refused start must not fire start and error rules
            from .texts import t
            return t("files.usb_only")
        why = self.search_blocks(d)
        if why:
            return why
        if getattr(d, "busy", False):
            self._warn("File List", "Ein Auftrag läuft.")
            return "Ein Auftrag läuft."
        if self._alarm_blocks("File List"):
            return "Steuerung im Alarm, nicht gestartet."
        if hasattr(self, "_rotary_a_blocks") and self._rotary_a_blocks(d, "File List"):
            return "Rotary A: nicht gestartet."
        if hasattr(self, "_checklist_ok") and not self._checklist_ok():
            return "Nicht gestartet."
        if not self._confirm_real(f"Datei {name} auf der Steuerung starten"):
            return "Nicht gestartet."
        if self._start_refused(d):              # something began while the question stood
            return "Ein Auftrag läuft."
        failed = self.aux.failed
        self.aux_event("start")
        if self.aux.failed != failed:           # no job without the extraction; an address answers later, not waited for
            from .texts import t
            self.aux_event("error")
            return t("start.check.aux_failed")
        from ..grbl.driver import LOST, NoAnswer
        try:
            r = d.start_file(f"{cmds[1]}{name}")        # directly, like every start
            if getattr(r, "raw", None) == LOST:         # the line broke while it waited: no answer either
                raise NoAnswer(LOST)
        except NoAnswer:            # it may run all the same: a rule that still waits switches on now, nothing goes off
            from .texts import t
            self.aux.flush()
            return t("files.unclear")
        except Exception as e:      # noqa: BLE001
            self.aux_event("error")
            return f"Nicht gestartet: {e}"
        if getattr(r, "kind", None) is not None and r.kind.value != "ok":
            self.aux_event("error")
            return f"Steuerung lehnt ab: {getattr(r, 'raw', r)}"
        return f"{name} läuft auf der Steuerung."

    # ---- extra devices
    def _aux_check(self, lines):
        d = self._drv()
        if d:
            d.refuse_lines(lines)

    def _aux_gcode(self, line):
        """Raises when the line could not go out: the runner then logs a failure, not a success."""
        from ..core.auxdev import FIXED_LINES
        from .main_window import is_off_line
        if line.strip().upper() not in FIXED_LINES and not is_off_line(line):
            from .texts import t
            raise RuntimeError(t("start.check.aux_rule", rule=line))
        d = self._drv()
        if not d:
            raise RuntimeError("nicht verbunden")
        if getattr(d, "busy", False):
            # during a job the line joins the controller's queue only as a realtime-safe command is
            # impossible: refuse clearly (use a macro or an address for pause rules)
            raise RuntimeError("ein Auftrag läuft, G-Code geht erst danach (für Pause eine Adresse nehmen)")
        from ..grbl.driver import need_ok
        need_ok(line, d.send(line))             # refused by the controller: the extraction is not on

    def _aux_macro(self, label):
        # A macro could have been edited after the rule was scheduled.
        from .texts import t
        raise RuntimeError(t("start.check.aux_rule", rule=label))

    def aux_event(self, event: str) -> int:
        return self.aux.fire(event, rules_of(self.device))

    # ---- interface for other programs
    def update_api(self):
        want = bool(self.device.api_port_enabled)
        port = int(self.device.api_port)
        if self.api is not None and (not want or self.api.port != port):
            self.api.stop()
            self.api = None
        if want and self.api is None:
            if self._api_bridge is None:
                self._api_bridge = _ApiBridge(self)
            from ..core.api import ApiServer
            try:
                self.api = ApiServer(port, self._api_bridge.dispatch).start()
                self.status_state_text(f"Schnittstelle offen auf 127.0.0.1:{port}")
            except OSError as e:
                self.api = None
                self.status_state_text(f"Schnittstelle: Port {port} belegt ({e})")

    def api_command(self, cmd: str, arg: str) -> str:
        if cmd == "PING":
            return "OK PONG"
        if cmd == "STATUS":
            d = self._drv()
            st = d.status.state if d and d.status else "Disconnected"
            return f"OK {st} {os.path.basename(getattr(self, 'path', '') or 'Unbenannt')}"
        why = self.search_blocks() if cmd in ("LOAD", "START") else ""
        if not why and cmd in ("LOAD", "START") and (self._start_window or self._start_open()):
            from .texts import t as _tx
            why = _tx("start.running")          # a question now would lie over the STOP of that window
        if why:                                 # before any question comes up
            return "ERR " + why
        if cmd == "LOAD":
            # local drives only: a \\server\share path would make Windows log in to another computer
            if not arg or arg.startswith(("\\\\", "//")) or not re.match(r"^[A-Za-z]:[\\/]", arg):
                return "ERR nur Dateien auf einem lokalen Laufwerk (C:\\...)"
            if not os.path.isfile(arg):
                return "ERR Datei nicht gefunden"
            if arg.lower().endswith((".lwk", ".lbrn2", ".lbrn", ".lwpkg")):
                if not self.maybe_save():          # unsaved work is never replaced without asking
                    return "ERR abgelehnt (ungespeicherte Änderungen)"
                self.open_path(arg)
            else:
                self.import_path(arg, ask_project=False)
            return "OK"
        if cmd == "START":
            if getattr(self, "_api_asking", False):
                return "ERR eine Rückfrage ist schon offen"
            if not self._drv():
                return "ERR nicht verbunden"
            if self._drv().busy:
                return "ERR ein Auftrag läuft"
            ask = self.api_confirm or (lambda t: QMessageBox.question(
                self, "Schnittstelle", t, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes)
            self._api_asking = True
            try:
                if not ask("Ein anderes Programm möchte den Auftrag starten. Erlauben?"):
                    return "ERR abgelehnt"
            finally:
                self._api_asking = False
            self.start_job()
            d = self._drv()
            return "OK started" if d is not None and d.busy else "ERR nicht gestartet (siehe AxolBeam)"
        return "ERR unbekannter Befehl"

    def closeEvent_devices(self):
        if self.api is not None:
            self.api.stop()
            self.api = None
        self.aux.flush()
