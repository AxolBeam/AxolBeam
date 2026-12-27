"""Laserwerk-Pi in the window (plan R2/R3): pairing dialog (Suchen, Koppeln …), the red bar while
the link to the Pi is down, upload progress, and the offer to resume an interrupted job.

The laser operations (laser_ops.py) stay unchanged: the RemoteDriver has the GrblDriver interface."""
from __future__ import annotations

import os

from .dialog_actions import DialogActions
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from ..pi import DEFAULT_PORT
from ..grbl.driver import GrblError
from ..remote import pairing
from .glas_dialog import InfoButton
from .texts import bind
from .texts import t as _t


def _no_prompts() -> bool:
    return bool(os.environ.get("LASERWERK_NO_PROMPTS"))


class PiPairDialog(QDialog):
    """Search a Laserwerk-Pi in the network, enter the 6-digit code from the Pi, pair.
    Result: self.spec = 'lwpi://host:port', entry in <config>/pi.json."""

    def __init__(self, parent=None, host: str = "", port: int = DEFAULT_PORT, discover_targets=None):
        super().__init__(parent)
        self.setWindowTitle("AxolBeam-Pi koppeln")
        self.discover_targets = discover_targets
        self.spec = ""
        self.entry: dict | None = None
        v = QVBoxLayout(self)
        intro, detail = bind(QLabel(), "pair.intro"), bind(QLabel(), "pair.detail")
        for w in (intro, detail):
            w.setWordWrap(True)
        self.b_info = InfoButton(self)
        self.b_info.toggled.connect(detail.setVisible)
        detail.hide()
        top = QHBoxLayout()
        top.addWidget(intro, 1)
        top.addWidget(self.b_info)
        v.addLayout(top)
        v.addWidget(detail)
        f = QFormLayout()
        v.addLayout(f)
        r = QHBoxLayout()
        self.host = QLineEdit(host)
        self.host.setPlaceholderText("axolbeam-pi.local")
        self.host.setMinimumWidth(190)               # the address must be readable, not cut after "loc…"
        self.port = QLineEdit(str(port))
        self.port.setMaximumWidth(70)
        self.b_find = QPushButton("Suchen")
        self.b_find.clicked.connect(self.search)
        r.addWidget(self.host, 1)
        r.addWidget(QLabel("Port"))
        r.addWidget(self.port)
        r.addWidget(self.b_find)
        f.addRow("Adresse", r)
        self.found = QListWidget()
        self.found.setMaximumHeight(90)
        self.found.itemClicked.connect(self._pick)
        f.addRow("Gefunden", self.found)
        self._found_note("pair.found.empty")
        self.code = QLineEdit()
        bind(self.code, "pair.code_hint", "placeholderText")
        self.code.setMaxLength(6)
        f.addRow("Code vom Pi", self.code)
        self.name = QLineEdit(os.environ.get("COMPUTERNAME", "AxolBeam-PC"))
        f.addRow("Name dieses PCs", self.name)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        bb = DialogActions()
        self.b_pair = bb.addButton("Koppeln", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self.do_pair)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _found_note(self, key: str) -> None:
        """An empty list says what belongs there (a grey line that cannot be picked)."""
        self.found.clear()
        it = QListWidgetItem(_t(key))
        it.setFlags(Qt.NoItemFlags)
        it.setData(257, key)
        self.found.addItem(it)

    def search(self):
        self.found.clear()
        try:
            res = pairing.discover(1.0, targets=self.discover_targets)
        except OSError as e:
            res = []
            self.info.setText(f"Suche fehlgeschlagen: {e}")
        for p in res:
            it = QListWidgetItem(f"{pairing.display_name(p.get('name') or '?')}  {p['host']}:{p.get('port')}  "
                                 f"(Fingerabdruck {p.get('fingerprint', '')[:16]}…)")
            it.setData(256, p)
            self.found.addItem(it)
        if res:
            self._pick(self.found.item(0))
        else:
            self._found_note("pair.found.none")
        return res

    def _pick(self, item):
        p = item.data(256)
        self.host.setText(p["host"])
        self.port.setText(str(p.get("port", DEFAULT_PORT)))

    def do_pair(self) -> bool:
        host = self.host.text().strip()
        try:
            port = int(self.port.text().strip() or DEFAULT_PORT)
        except ValueError:
            self.info.setText("Port ist keine Zahl.")
            return False
        code = self.code.text().strip()
        if not host or len(code) != 6 or not code.isdigit():
            self.info.setText("Adresse und den 6-stelligen Code vom Pi eingeben.")
            return False
        try:
            self.entry = pairing.pair(host, port, code, self.name.text().strip() or "AxolBeam-PC")
        except Exception as e:  # noqa: BLE001
            self.info.setText(f"Kopplung fehlgeschlagen: {e}")
            return False
        fp = self.entry["fingerprint"]
        self.spec = pairing.spec_of(host, port)
        self.info.setText(f"Gekoppelt mit {host}:{port}.\nFingerabdruck des Pi: "
                          + " ".join(fp[i:i + 4] for i in range(0, 32, 4)) + " …")
        self.accept()
        return True


class PiMixin:
    """Window side of the RemoteDriver."""

    def _init_pi(self):
        self.pi_bar = QLabel("")
        self.pi_bar.setWordWrap(True)
        self.pi_bar.setStyleSheet("background: #c62828; color: white; font-weight: bold; padding: 6px;")
        self.pi_bar.hide()
        lay = self.laser.layout()
        lay.insertWidget(0, self.pi_bar)
        # the Pi line: link, laser, job, progress, times; greyed "Stand von ..." while the link is down
        self.pi_info = QLabel("")
        self.pi_info.setWordWrap(True)
        self.pi_info.hide()
        lay.insertWidget(1, self.pi_info)
        self._pi_beats = 0
        self._pi_timer = QTimer(self)
        self._pi_timer.setInterval(1000)
        self._pi_timer.timeout.connect(self._pi_bar_refresh)
        # heartbeat of the window for the Pi's dead man: a hanging window stops the keepalives
        self._pi_heart = QTimer(self)
        self._pi_heart.setInterval(100)
        self._pi_heart.timeout.connect(self._pi_heartbeat)
        self._pi_heart.start()
        self.bridge.link.connect(self._pi_link)
        self.bridge.upload.connect(self._pi_upload)

    # ---------------------------------------------------------- connect
    def _pi_driver(self, spec: str, sim):
        """RemoteDriver for 'lwpi://...' or, in the test mode, for the simulator over a local Pi."""
        from ..core.jobcheck import limits_from_device
        from .laser_ops import _rotary_on_a
        if spec.startswith("lwpi://"):
            from ..remote.driver import RemoteDriver
            drv = RemoteDriver.from_spec(spec, name=os.environ.get("COMPUTERNAME", "AxolBeam-PC"))
        else:
            from ..remote.local import start_local_pi
            drv = start_local_pi(sim)

        def limits():
            lim = limits_from_device(self.device, cap_percent=self.laser.cap.value(),
                                     rotary=_rotary_on_a(getattr(self, "rotary", None)),
                                     allow_m3=drv.allow_m3)
            lim.zones = self._zone_list()        # the Pi checks them too, with the position it reads itself
            return lim
        drv.limits_provider = limits
        drv.pause_on_loss = 10.0 if getattr(self.device, "pi_pause_on_loss", False) else 0.0
        drv.on_link.append(self.bridge.link.emit)
        drv.on_upload = self.bridge.upload.emit
        drv.ui_alive()                    # from now on keepalives follow the window's heartbeat
        return drv

    def _pi_heartbeat(self):
        d = self._pi_remote()
        if d is not None and hasattr(d, "ui_alive"):
            d.ui_alive()
        self._pi_beats += 1
        if d is not None and getattr(d, "connected", False):
            self._sync_pi_access(d)
        if self._pi_beats % 5 == 0:          # the Pi line twice a second
            self.pi_info_refresh()

    def _sync_pi_access(self, d, force=False):
        issue = d.connection_issue() if hasattr(d, "connection_issue") else ("" if d.link_ok else "pi.link_down")
        state = (id(d), issue, getattr(d, "laser_drops", 0), _t(issue) if issue else "")
        last = getattr(self, "_pi_access", None)
        if not force and state == last:
            return
        self._pi_access = state
        if last and last[0] == state[0] and last[2] != state[2]:
            self.invalidate_reference(_t("pi.reference_lost"))
        self._pi_lock(bool(issue))
        if issue and d.link_ok:
            self.pi_bar.setText(_t(issue))
            self.pi_bar.show()
        elif not issue:
            self.pi_bar.hide()
        if getattr(self, "_glas_conn", None):
            self._glas_conn.refresh()

    def pi_info_refresh(self):
        d = self._pi_remote()
        if d is None or not getattr(d, "connected", False) or not hasattr(d, "pi_summary"):
            self.pi_info.hide()
            return
        text, stale = d.pi_summary()
        self.pi_info.setText(text)
        self.pi_info.setStyleSheet("color: #8a8a8a; font-style: italic; padding: 3px;" if stale
                                   else "font-weight: bold; padding: 3px;")
        self.pi_info.show()

    def _pi_connected(self, drv):
        if not getattr(drv, "remote", False):
            return
        self._pi_link(True)
        for line in getattr(drv, "connect_notes", []) or []:
            self.console.write(line, "alarm" if "ALARM" in line else "")
        self.pi_info_refresh()
        if drv.busy:
            drv.adopt_progress(self.bridge.progress.emit)
            if drv._job is not None:
                self.bridge.progress.emit(drv._job)     # a paused one reports nothing by itself
            self.console.write("Am Pi läuft ein Auftrag; der Fortschritt wird wieder angezeigt.", "")
        if drv.interrupted():
            QTimer.singleShot(0, self.pi_offer_resume)

    def pi_pair_dialog(self):
        dlg = PiPairDialog(self)
        if dlg.exec() and dlg.spec:
            self.console.write(f"AxolBeam-Pi gekoppelt: {dlg.spec}", "")
            if self.device.connection == "laserwerk_pi" or not self.device.address:
                self.device.connection = "laserwerk_pi"
                self.device.address = dlg.spec
                from ..camera.still import register_device
                register_device(self.device)
                try:
                    from ..core import devices as D
                    D.save(self.device)
                except Exception:  # noqa: BLE001
                    pass
                self._apply_profile_address()
        return dlg.spec

    def _pi_remote(self):
        d = self.bridge.drv
        return d if getattr(d, "remote", False) else None

    # ---------------------------------------------------------- red bar
    def _pi_link(self, ok: bool):
        d = self._pi_remote()
        if d is None:
            self.pi_bar.hide()
            self._pi_timer.stop()
            return
        self._sync_pi_access(d, force=True)
        if ok:
            self._pi_timer.stop()
            if d.reconnects:
                self.console.write("Verbindung zum Pi wieder da.", "")
            if getattr(d, "pi_warning", ""):
                QTimer.singleShot(0, self, self._pi_warning)
        else:
            self._pi_bar_refresh()
            self.pi_bar.show()
            self._pi_timer.start()
            self.console.write(d.link_text(), "error")

    def _pi_warning(self):
        """The laser may not have been switched off when the service at the Pi ended. The Pi repeats it at every
        connect until the user has confirmed it here."""
        d = self._pi_remote()
        if d is None or not d.pi_warning or _no_prompts() or getattr(self, "_pi_warning_open", False):
            return
        self._pi_warning_open = True
        try:
            box = QMessageBox(QMessageBox.Warning, "AxolBeam-Pi", d.pi_warning, parent=self)
            b = box.addButton(_t("pi.warning.seen"), QMessageBox.AcceptRole)
            box.setEscapeButton(box.addButton(_t("pi.warning.later"), QMessageBox.RejectRole))
            box.exec()
            if box.clickedButton() is b:
                d.warning_seen()
        except GrblError:                   # not delivered: it comes again with the next connect
            pass
        finally:
            self._pi_warning_open = False

    def _pi_bar_refresh(self):
        d = self._pi_remote()
        if d is not None and not d.link_ok:
            self.pi_bar.setText(d.link_text())

    def _pi_lock(self, locked: bool):
        """Link down: Start, Jog, Frame and console off; Stop stays."""
        l = self.laser
        self._pi_locked = bool(locked)
        self.sync_start()
        for name in ("btn_frame", "btn_frame_hull", "btn_home", "btn_run", "btn_origin"):
            w = getattr(l, name, None)
            if w is not None:
                w.setEnabled(not locked)
        self.move.setEnabled(not locked)
        inp = getattr(self.console, "inp", None)
        if inp is not None:
            inp.setEnabled(not locked)
        for name in ("btn_stop", "btn_pause"):
            w = getattr(l, name, None)
            if w is not None:
                w.setEnabled(name == "btn_stop" or not l.PAUSE_LOCKED)

    def _pi_upload(self, percent: int):
        self.laser.progress.setText(f"Übertrage … {percent} %")
        self.status_state.setText(f"Übertrage zum Pi … {percent} %")

    # ---------------------------------------------------------- disconnect
    def _pi_may_disconnect(self) -> bool:
        d = self._pi_remote()
        if d is None or not d.busy:
            return True
        if _no_prompts():
            return True
        return QMessageBox.question(self, "Trennen", "Auftrag läuft am Pi weiter. Trotzdem trennen?") \
            == QMessageBox.Yes

    # ---------------------------------------------------------- resume (plan 2.7, R3.6)
    def pi_resume_ready(self) -> str:
        """Why a resume is not possible yet ('' = possible)."""
        d = self._pi_remote()
        if d is None or not d.link_ok:
            return "Nicht mit einem AxolBeam-Pi verbunden."
        if d.busy:
            return "Es läuft ein Auftrag."
        if not d.homed:
            return "Erst Homing ($H): nach dem Neustart ist die Position nicht sicher."
        if not self._reference_fits(self.doc.thickness):
            return "Erst eine gültige Referenzmessung (Material antasten)."
        return ""

    def pi_offer_resume(self):
        d = self._pi_remote()
        if d is None:
            return
        for j in d.interrupted():
            self.console.write(f"Am Pi unterbrochen: „{j.get('name', '')}“ bei Zeile {j.get('lines_acked')} von "
                               f"{j.get('lines_total')}. Fortsetzen: Homing, Referenzmessung, dann "
                               "Laser > Unterbrochenen Auftrag fortsetzen …", "error")

    def pi_resume(self, job_id: str | None = None, confirm: bool = True) -> list[str] | None:
        """Build the resume job (BACK lines back, start_here) and start it after a question."""
        from ..grbl.driver import GrblError
        from ..remote.resume import BACK, resume_lines
        d = self._pi_remote()
        why = self.pi_resume_ready()
        if why:
            self._warn("Fortsetzen", why)
            return None
        jobs = d.interrupted()
        job = next((j for j in jobs if job_id in (None, j["id"])), None)
        if job is None:
            self._warn("Fortsetzen", "Kein unterbrochener Auftrag am Pi.")
            return None
        try:
            lines, _info = d.fetch_job(job["id"])
            new, raw_index, _mi = resume_lines(lines, int(job.get("lines_acked", 0)))
        except (GrblError, ValueError) as e:
            self._warn("Fortsetzen", str(e))
            return None
        if confirm and not _no_prompts():
            q = (f"„{job.get('name', '')}“ ab Zeile {raw_index + 1} fortsetzen ({BACK} Zeilen vor der Unterbrechung, "
                 "diese Stelle wird doppelt gelasert)?")
            if QMessageBox.question(self, "Fortsetzen", q) != QMessageBox.Yes:
                return None
        if d.busy or self._search_refuses(d):   # before the old job counts as resumed
            return None
        try:
            d.resolve_job(job["id"], "fortgesetzt")
        except GrblError as e:
            self._warn("Fortsetzen", str(e))
            return None
        self._pi_resume_lines = new
        try:
            d.start_job(new, on_progress=self.bridge.progress.emit)
        except GrblError as e:
            self._warn("Fortsetzen", str(e))
            return None
        self.console.write(f"Fortsetzen ab Zeile {raw_index + 1} gestartet.", "sent")
        return new

    def pi_discard_interrupted(self, job_id: str):
        d = self._pi_remote()
        if d is not None:
            d.resolve_job(job_id, "verworfen")
