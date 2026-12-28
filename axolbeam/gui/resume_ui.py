"""Continue a job after an abort, like a 3D printer (USB drop, alarm, Stop, AxolBeam or Pi
restart), and the registration marks for a workpiece that was moved or put back.

* Every job gets a checkpoint (core/checkpoint.py): G-code, acknowledged lines, device, Z
  reference and thickness, Start From / origin, layers, marks.
* After a reconnect or when AxolBeam starts with an open checkpoint a window asks:
  "Auftrag X wurde bei 63 % unterbrochen (Zeile N, Grund). Fortsetzen?" (Fortsetzen,
  Verwerfen, Später). Jobs the AxolBeam-Pi interrupted (service restart) come into the same
  window.
* Fortsetzen only after homing, a valid Z reference as at the start, the same device and
  origin, and either "Material nicht bewegt" or the marks found again (camera or by hand).
  The job restarts 30 lines (overlap setting, at least 25) before the stop with start_here: air, laser mode
  with S0 and net Z as there, the beam never switches on standing still.
"""
from __future__ import annotations

import copy
import math
import os
import re
import time

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from ..core import checkpoint as CK
from ..core import regmarks, workpiece
from ..remote.resume import BACK, MIN_BACK, resume_lines
from .fresh_button import FreshButton
from .number_field import ExactSpin
from . import burn_place, last_values, start_check as SC, z_height
from .first_drive import Consent
from .texts import num, t as _t


def _no_prompts() -> bool:
    return bool(os.environ.get("AXOLBEAM_NO_PROMPTS"))


class ResumeDialog(QDialog):
    """Not modal: homing and the reference measurement are done in the window meanwhile."""

    def __init__(self, win, cand: dict):
        super().__init__(win)
        self.win, self.cand = win, cand
        self.setWindowTitle("Auftrag fortsetzen")
        from .glas_dialog import NoticeLabel
        self._body = QVBoxLayout(self)
        self._overview = QWidget()
        v = QVBoxLayout(self._overview)
        v.setContentsMargins(0, 0, 0, 0)
        self._body.addWidget(self._overview)
        self.why = NoticeLabel(kind="warn")
        self._body.insertWidget(0, self.why)
        self._finding = False
        self.stop_area = None
        self.head = QLabel(win.resume_text(cand))
        self.head.setWordWrap(True)
        self.head.setStyleSheet("font-weight: bold;")
        v.addWidget(self.head)
        self.details = QLabel(win.resume_details(cand))
        self.details.setWordWrap(True)
        v.addWidget(self.details)
        r = QHBoxLayout()
        b_home = FreshButton("Referenzfahrt ($H)")
        b_home.setToolTip("Homefahrt: Der Kopf fährt an die Endschalter und lernt, wo der Nullpunkt ist.")
        b_home.clicked.connect(win.laser.homeRequested.emit)     # the same as the Home button
        self.b_ref = FreshButton(_t("resume.measure_z"))
        self.b_ref.clicked.connect(self._measure)
        r.addWidget(b_home)
        r.addWidget(self.b_ref)
        r.addStretch(1)
        v.addLayout(r)
        self.material = QCheckBox("Das Material liegt unverändert (nicht bewegt, nicht neu aufgelegt)")
        v.addWidget(self.material)
        r = QHBoxLayout()
        r.addWidget(QLabel("Überlappung: so viele Zeilen vor der Unterbrechung neu beginnen"))
        self.back = QSpinBox()
        self.back.setRange(MIN_BACK, 500)         # below this the buffered, unburnt lines would be skipped
        self.back.setValue(max(MIN_BACK, int(win.settings.value("resume_back", BACK))))
        r.addWidget(self.back)
        v.addLayout(r)
        self.marks_box = None
        self.finder = None
        n = len(cand.get("marks") or [])
        if n >= regmarks.MIN_MARKS:
            mb = QVBoxLayout()
            head = QLabel(_t("resume.expert.marks", n=n))
            head.setWordWrap(True)
            mb.addWidget(head)
            rr = QHBoxLayout()
            b_cam = QPushButton("Passmarken mit der Kamera suchen")
            b_cam.clicked.connect(self._by_camera)
            rr.addWidget(b_cam)
            self.b_hand = QPushButton(_t("resume.manual.button"))
            self.b_hand.clicked.connect(self._by_hand)
            rr.addWidget(self.b_hand)
            rr.addStretch(1)
            mb.addLayout(rr)
            self.marks_info = NoticeLabel(kind="note")
            self.marks_info.hide()
            self._body.addWidget(self.marks_info)
            self.use_fit = QCheckBox("Rest des Auftrags mit dieser Verschiebung/Drehung lasern")
            self.use_fit.setEnabled(False)
            mb.addWidget(self.use_fit)
            self.confirm = QCheckBox(_t("resume.twins.expert"))
            self.confirm.setVisible(False)
            self.confirm.toggled.connect(self._confirmed)
            mb.addWidget(self.confirm)
            v.addLayout(mb)
            self.marks_box = mb
        elif n:
            one = QLabel(_t("resume.fit.few"))
            one.setWordWrap(True)
            v.addWidget(one)
        self.footer = QWidget()
        r = QHBoxLayout(self.footer)
        r.setContentsMargins(0, 0, 0, 0)
        self.b_go = FreshButton(_t("resume.go_now"))
        self.b_go.setObjectName("primary")
        self.b_go.setStyleSheet('QPushButton { min-height: 18px; }')
        self.b_go.clicked.connect(self._go)
        b_drop = self.b_drop = QPushButton("Verwerfen")
        b_drop.clicked.connect(self._drop)
        b_later = self.b_later = QPushButton("Später")
        b_later.clicked.connect(self._later)
        self.b_summary = QPushButton(_t("resume.back_to_summary"))
        self.b_summary.setAutoDefault(False)
        self.b_summary.clicked.connect(self._summary)
        self.b_summary.hide()
        r.addWidget(b_drop)
        r.addStretch(1)
        r.addWidget(b_later)
        r.addWidget(self.b_summary)
        r.addWidget(self.b_go)
        self._body.addWidget(self.footer)
        self.material.toggled.connect(self.refresh)
        self._t = QTimer(self)
        self._t.timeout.connect(self.refresh)
        self.refresh()                      # the timer only runs while the window is visible

    def showEvent(self, e):
        super().showEvent(e)
        self._t.start(500)

    def hideEvent(self, e):
        self._t.stop()
        super().hideEvent(e)

    def _fit(self):
        if self.marks_box is not None and self.use_fit.isChecked():
            return self.win._resume_fit
        return None

    def restart(self):
        """The assistant asks anew: no tick, no picture and no measured position of an earlier look into this view
        counts. A picture still on its way does not arrive here either."""
        self.material.setChecked(False)
        self._way = None
        self.win.resume_photo_stop()
        self._set_finding(False)
        if self.finder is not None:
            self.finder.view.clear_image()
        if self.marks_box is not None:
            self._marks_done("")

    _way = None                 # the way of measuring chosen last: only its answers count

    def _set_finding(self, on):
        self._finding = on
        self._overview.setVisible(not on)
        self.b_go.setVisible(not on)
        self.b_drop.setVisible(not on)
        self.b_summary.setVisible(on)
        if self.stop_area is not None:
            self.stop_area.setVisible(on)
        if self.finder is not None:
            self.finder.setVisible(on)
            self.finder.b_here.setVisible(on and self.win.resume_mark_next(self.cand) is not None)
        self.refresh()

    def _summary(self):
        if self.finder is not None and not self.finder.pad._moving():
            self.win.resume_photo_stop()
            self._set_finding(False)

    def _by_camera(self):
        self.win.resume_marks_reset()           # places set by hand before do not mix with the camera's
        self._marks_done("")
        if self.finder is not None:
            self.finder.view.clear_image()      # nor does the picture of that way
            self.finder.refresh()
        way = self._way = object()
        self.win.resume_marks_camera(lambda text: self._marks_done(text) if self._way is way else None, window=self)

    def _by_hand(self):
        """The same picture and head control as in the assistant, in this window. One start from the beginning."""
        self.win.resume_marks_reset()
        self._way = object()
        self._marks_done("")
        if self.finder is None:
            from .mark_finder import MarkFinder
            self.finder = MarkFinder(self.win, self.cand, expert=True, parent=self)
            self.finder.view.setMinimumHeight(190)
            self.finder.changed.connect(self._marks_done)
            self._body.insertWidget(self._body.indexOf(self.marks_info) + 1, self.finder, 1)
            self.footer.layout().addWidget(self.finder.b_here)
            if self.stop_area is not None:
                self.stop_area.layout().addWidget(self.finder.pad.b_stop)
        self._set_finding(True)
        view = self.finder.view

        def fin(flat, err):
            if flat is not None:
                view.set_image(flat, 4.0)
            else:
                view.clear_image(_t("resume.no_picture", why=err))
        # a new picture with every click, and never a drive for it: nothing here has announced one
        view.clear_image(_t("resume.picture.coming"))
        if not self.win.resume_photo(fin, park=False):
            view.clear_image(_t("resume.no_camera.expert"))
        self.finder.refresh()

    def _confirmed(self, on: bool):
        f = self.win._resume_fit
        if f is not None:
            f["confirmed"] = bool(on)
        self.refresh()

    def _marks_done(self, text: str):
        self.marks_info.setText(text or "")
        self.marks_info.setVisible(bool(text))
        ok = self.win._resume_fit is not None
        self.confirm.blockSignals(True)
        self.confirm.setChecked(False)          # every new measurement is confirmed anew
        self.confirm.blockSignals(False)
        self.confirm.setVisible(bool(ok and self.win._resume_fit.get("twins")))
        self.use_fit.setEnabled(ok)
        self.use_fit.setChecked(ok)
        self.refresh()

    def _measure(self):
        if self.win.home_ok() and z_height.can_probe(self.win):
            self.win.measure_reference()

    def refresh(self):
        self.b_ref.setVisible(self.win.home_ok() and z_height.can_probe(self.win))
        bl, warn = self.win.resume_blockers(self.cand, self.material.isChecked(), self._fit())
        self.why._kind = "warn" if bl else "attention"
        self.why.setText("\n".join(bl + [f"Hinweis: {w}" for w in warn]))
        self.why.setVisible(bool(bl or warn))
        self.b_go.setEnabled(not bl and not self._finding)
        if self._finding:
            self.b_summary.setEnabled(not self.finder.pad._moving())

    def _go(self):
        self.win.settings.setValue("resume_back", self.back.value())
        if self.win.resume_start(self.cand, back=self.back.value(), material_ok=self.material.isChecked(),
                                 fit=self._fit()) is not None:
            self.accept()

    def _drop(self):
        if QMessageBox.question(self, "Verwerfen", "Unterbrochenen Auftrag verwerfen? Er kann danach nicht mehr "
                                "fortgesetzt werden.") == QMessageBox.Yes:
            self.win.resume_discard(self.cand)
            self.accept()

    def _later(self):
        self.win.console.write("Fortsetzen später: Laser > Unterbrochenen Auftrag fortsetzen …", "")
        self.reject()

    def done(self, r):
        self._t.stop()
        if self.finder is not None:
            self.finder.stop()                  # the laser dot is off, whatever happened
        super().done(r)


class ResumeMixin:
    def _init_resume(self):
        self._ckpt: CK.Checkpoint | None = None
        self._marks_pending = None
        self._resume_fit: dict | None = None
        self._resume_manual: dict[int, tuple[float, float]] = {}
        self._resume_skip: set[int] = set()     # marks that cannot be seen any more, left out by the user
        self._resume_dlg = None
        self._resume_wiz = None
        QTimer.singleShot(0, lambda: self.resume_check("start"))

    # ------------------------------------------------------- checkpoint
    def _ckpt_info(self, d, r, marks, name):
        """Capture the current device and height context. Never load these from a drawing."""
        mat = self.laser.material
        zmode = "off" if not mat.zauto.isChecked() else ("fixed" if mat.zmode.currentData() == "fixed" else "probe")
        layers = []
        for x in r.lines if r is not None else []:
            s = x.strip()
            if s.startswith("; ") and s[2:3] in ("C", "T") and s[3:5].isdigit():
                lab = s[2:].split()[0]
                lay = getattr(self.doc, "layers", {}).get(lab) if hasattr(self.doc, "layers") else None
                layers.append({"layer": s[2:], "passes": int(getattr(lay, "passes", 1) or 1)})
        head = self._place[1] if self._place else self._head_xy()
        info = {"name": name, "device": self.device.name, "spec": self.bridge.spec,
                "remote": bool(getattr(d, "remote", False)),
                "z": {"mode": zmode, "thickness": float(self._burn_doc().thickness), "bed_z": self.bed_z},
                "origin": {"start_from": self.laser.start_from.currentData(),
                           "job_origin": list(self.laser.job_origin()) if isinstance(self.laser.job_origin(), tuple)
                           else self.laser.job_origin(),
                           "user_origin": list(self.user_origin) if self.user_origin else None,
                           "current_pos": list(head) if head else None,
                           "wco": list(self._current_wco(d)) if self._current_wco(d) else None},
                "layers": layers, "estimated": float(getattr(r, "seconds", 0.0) or 0.0),
                "marks": [list(p) for p in marks] if marks else None}
        return info

    def _ckpt_prepare(self, d, lines: list[str], prefix: int, r, marks, name: str):
        info = self._ckpt_info(d, r, marks, name)
        held = CK.Prepared(info, lines, prefix)
        if (marks and len(marks) == 3 and r is not None and not self.print_cut.get("xform")
                and not (self.rotary or {}).get("enabled") and getattr(self, "_doc_override", None) is None):
            points = [tuple(self._to_ws(p)) for p in marks]
            held.placement = (self.drawing_key()[:2], points, workpiece.placement(points, self.device, r.offset))
        return held

    def _marks_finished(self, job):
        """Only save newly placed marks after this exact job succeeds and reports Idle."""
        pending = self._marks_pending
        if not pending or pending[0] is not job:
            return
        self._marks_pending = None
        page, marks, placement = pending[1]
        if (page == self.drawing_key()[:2] and job.finished and job.lines_total > 0
                and job.lines_acked == job.lines_total and not (job.aborted or job.errors
                or job.alarm is not None or getattr(job, "lost", "") or getattr(job, "restarted", False))):
            self.snapshot(_t("alignment.title"))
            self.doc.regmarks, self.doc.workpiece = marks, placement
            self.status_state.setText(_t("alignment.save"))

    def _ckpt_begin(self, d, held):
        """The yes is there; returns the on_progress for the driver. Written already with a checked start (held.make()
        in _ask_start()), else now."""
        self._marks_pending = None
        held.make(hold=False)
        if held.ck is None:
            self.console.write(f"Prüfpunkt für Fortsetzen nicht geschrieben: {held.error}", "error")
            return self.bridge.progress.emit
        self._ckpt = held.ck
        self.resume_marks_reset()
        return self._ckpt_progress(held.ck, d, getattr(held, "placement", None))

    def _ckpt_progress(self, ck, d, placement=None):
        def prog(job):
            try:
                if ck.data.get("remote") and not ck.data.get("pi_job_id") and getattr(d, "_job_id", None):
                    ck.data["pi_job_id"] = d._job_id
                ck.progress(job)
                if placement is not None and job.finished and ck is self._ckpt:
                    self._marks_pending = (job, placement)
            except Exception:  # noqa: BLE001 - a full disk must never stop the job
                pass
            self.bridge.progress.emit(job)
        return prog

    def _current_wco(self, d):
        w = getattr(d, "_wco", None) or getattr(d.status, "wco", None) or getattr(self, "_wco_seen", None)
        return tuple(float(v) for v in w) if w else None

    def _ckpt_running(self) -> bool:
        ck = self._ckpt
        d = self._drv() if hasattr(self, "_drv") else None
        return ck is not None and not ck.closed and d is not None and d.busy

    # ------------------------------------------------------- candidate
    def resume_candidate(self) -> dict | None:
        """The job to offer: the PC checkpoint (direct or Pi job) merged with what the Pi says,
        or a job the Pi interrupted without a checkpoint here."""
        if self._ckpt_running():
            return None
        c = CK.load()
        if c is not None and self._ckpt is not None and self._ckpt.data["id"] == c["id"] and not self._ckpt.closed:
            c.pop("crashed", None)              # our own job, its driver went away (lost link)
        rd = self._pi_remote() if hasattr(self, "_pi_remote") else None
        pi_list = rd.interrupted() if rd is not None and rd.link_ok else []
        if c is not None and c.get("remote"):
            if rd is None:
                c["wait_pi"] = True             # decided only with the Pi
                return c
            pj = getattr(rd, "pi_job", None) or {}
            pid = c.get("pi_job_id")
            if pid and pj.get("id") == pid:
                if pj.get("state") in ("läuft", "pausiert", "stoppt", "lädt", "geprüft"):
                    return None                  # still running at the Pi: shown in the Pi line
                if pj.get("state") == "fertig":
                    CK.discard()
                    return None
                if pj.get("lines_acked") is not None:
                    c["lines_acked"] = max(0, int(pj["lines_acked"]) - int(c.get("prefix", 0)))
                if c.get("crashed"):
                    c["reason"] = f"am Pi {pj.get('state')}"
            hit = next((j for j in pi_list if pid and j.get("id") == pid), None)
            if hit is not None:
                c["pi_interrupted"] = hit["id"]
                c["lines_acked"] = max(0, int(hit.get("lines_acked", 0)) - int(c.get("prefix", 0)))
                c["reason"] = "Pi-Dienst neu gestartet"
            return c
        if c is not None:
            return c
        if pi_list:
            j = pi_list[-1]
            try:
                lines, _info = rd.fetch_job(j["id"])
            except Exception as e:  # noqa: BLE001
                self.console.write(f"Unterbrochener Auftrag am Pi nicht lesbar: {e}", "error")
                return None
            return {"id": j["id"], "name": j.get("name") or j["id"], "gcode": lines, "remote": True,
                    "pi_interrupted": j["id"], "lines_acked": int(j.get("lines_acked", 0)),
                    "lines_total": int(j.get("lines_total", 0)) or len(lines), "prefix": 0,
                    "reason": "Pi-Dienst neu gestartet", "no_context": True,
                    "t": float(getattr(self, "_connected_at", 0.0) or 0.0)}   # Z must be measured after connecting
        return None

    def resume_text(self, c: dict) -> str:
        total = int(c.get("lines_total") or 0)
        acked = int(c.get("lines_acked") or 0)
        pct = 100.0 * acked / total if total else 0.0
        return (f"Auftrag „{c.get('name') or c.get('id')}“ wurde bei {pct:.0f} % unterbrochen "
                f"(Zeile {acked}, {c.get('reason') or 'Grund unbekannt'}). Fortsetzen?")

    def resume_details(self, c: dict) -> str:
        out = []
        layer, _i = CK.where(c.get("gcode") or [], int(c.get("lines_acked") or 0))
        if layer:
            out.append(f"Stelle: {layer}")
        if c.get("layers"):
            out.append("Ebenen: " + ", ".join(f"{x['layer']} ({x['passes']} Durchg.)" for x in c["layers"]))
        if c.get("device"):
            out.append(f"Gerät: {c['device']}" + (" über AxolBeam-Pi" if c.get("remote") else ""))
        z = c.get("z") or {}
        if z:
            out.append({"probe": "Z: Referenzmessung (Taststift)", "fixed": "Z: feste Bett-Null",
                        "off": "Z: ohne Automatik"}.get(z.get("mode"), "Z: ?") + f", Platte {z.get('thickness', 0):g} mm")
        o = c.get("origin") or {}
        if o:
            out.append(f"Start von: {o.get('start_from')}")
        if c.get("marks"):
            out.append(_t("resume.marks.count", n=len(c["marks"])))
        if c.get("started"):
            out.append(f"Gestartet {c['started']}, letzter Stand {c.get('time', '')}")
        return "\n".join(out)

    # ------------------------------------------------------- offer
    def resume_check(self, when: str = "connect"):
        c = self.resume_candidate()
        if c is None:
            return None
        if c.get("wait_pi"):
            if when == "start":
                self.console.write(f"Auftrag „{c.get('name')}“ lief über den AxolBeam-Pi; nach dem Verbinden "
                                   "mit dem Pi wird gezeigt, wie er ausgegangen ist.", "")
            return c
        self.console.write(self.resume_text(c).replace(" Fortsetzen?", "")
                           + " Fortsetzen: Laser > Unterbrochenen Auftrag fortsetzen …", "error")
        if not _no_prompts():
            self.resume_offer(c)
        return c

    def resume_offer(self, c: dict | None = None):
        c = c or self.resume_candidate()
        if c is None or c.get("wait_pi"):
            if not _no_prompts():
                QMessageBox.information(self, "Fortsetzen", "Es gibt nichts fortzusetzen (oder der Auftrag läuft noch am Pi).")
            return None
        wiz = getattr(self, "_resume_wiz", None)
        if wiz is not None and wiz.isVisible():          # one window only: bring it to the front
            wiz.raise_()
            wiz.activateWindow()
            return self._resume_dlg
        if self._resume_dlg is not None:
            self._resume_dlg.close()
        dlg = ResumeDialog(self, c)
        self._resume_dlg = dlg
        if not _no_prompts():
            from .resume_wizard import ResumeWizard
            self._resume_wiz = ResumeWizard(self, c, dlg)
            self._resume_wiz.show()
        return dlg

    # ------------------------------------------------------- conditions
    def home_ok(self) -> bool:
        """Connected, no alarm and homed: the one answer every display uses (laser card, line before Start,
        resume assistant)."""
        d = self.drv_now()
        try:
            if d is None or not getattr(d, "connected", False):
                return False
            if getattr(d, "alarm", None) is not None or (d.status.state or "").startswith(("Alarm", "Door")):
                return False
            return bool(d.homed)
        except Exception:  # noqa: BLE001
            return False

    def resume_height(self, c: dict) -> tuple[str, list[str]]:
        """One decision for both the page and the final check. No state inferred from translated sentences."""
        mat = self.laser.material
        auto = mat.zauto.isChecked()
        fixed = auto and mat.zmode.currentData() == "fixed"
        z = c.get("z") or {}
        if not isinstance(z, dict):
            return "blocked", [_t("manual.z_change")]
        mode = z.get("mode")
        issues = []
        if c.get("no_context"):
            # A Pi job with no local checkpoint has no recorded fixed approach. Never invent one.
            if not auto:
                issues.append(_t("resume.height.unknown"))
            if fixed:
                issues.append(_t("manual.z_change"))
            mode = "probe"
        elif mode not in ("fixed", "probe", "off") or (mode == "fixed") != fixed:
            issues.append(_t("manual.z_change"))
        try:
            old, now = float(z.get("thickness", self.doc.thickness)), float(self.doc.thickness)
            if not math.isfinite(old) or not math.isfinite(now) or abs(old - now) > 1e-6:
                issues.append(_t("resume.height.thickness", old=f"{old:g}", now=f"{now:g}"))
        except (ValueError, TypeError):
            return "blocked", [_t("manual.z_change")]
        if mode == "fixed" and (self.bed_z is None or not math.isfinite(self.bed_z)):
            issues.append(_t("resume.height.bed"))
        if mode == "probe" and (not self._reference_fits(now)
                                or float(getattr(self, "z_reference_t", 0.0) or 0.0) < float(c.get("t") or 0.0)):
            task = "blocked" if issues else "measure"
            return task, issues + [_t("resume.height.probe")]
        if issues:
            return "blocked", issues
        if mode == "off":
            state = z_height.of(self).state(self.device)
            if state == z_height.NONE:
                return "manual", []
            if state != z_height.VALID:
                if z_height.can_probe(self):
                    return "measure", [_t("resume.height.probe")]
                return "confirm", [_t("z.ask.hand")]
        return "ready", []

    def resume_blockers(self, c: dict, material_ok: bool, fit: dict | None = None) -> tuple[list[str], list[str]]:
        bl, warn = [], []
        if c.get("aligned"):
            if not self._alignment_current(c):
                bl.append(_t("alignment.changed"))
            if (fit is None or fit is not self._resume_fit or len(fit.get("src", [])) != 3
                    or not fit.get("reviewed")):
                bl.append(_t("alignment.required"))
        if c.get("invalid"):
            bl.append(c["invalid"] + " Nur Verwerfen möglich.")
        age = time.time() - float(c.get("t") or 0.0) if c.get("t") else 0.0
        if age > CK.MAX_AGE:
            bl.append(f"Der Prüfpunkt ist {age / 86400:.0f} Tage alt: nicht mehr fortsetzen, verwerfen.")
        elif age > CK.WARN_AGE:
            warn.append(f"Der Prüfpunkt ist {age / 3600:.0f} Stunden alt.")
        d = self._drv()
        if d is None or not getattr(d, "connected", False) or (getattr(d, "remote", False) and not d.link_ok):
            bl.append("Erst mit dem Laser verbinden.")
            return bl, warn
        if d.busy:
            bl.append("Es läuft ein Auftrag.")
            return bl, warn
        if c.get("remote") and not getattr(d, "remote", False):
            bl.append("Der Auftrag lief über den AxolBeam-Pi: mit dem Pi verbinden.")
        if c.get("device") and c["device"] != self.device.name:
            bl.append(f"Anderes Gerät: der Auftrag lief auf „{c['device']}“, gewählt ist „{self.device.name}“.")
        if d.alarm is not None or d.status.state.startswith("Alarm"):
            bl.append("Steuerung ist im Alarm: Homing.")
        elif not d.homed:
            bl.append("Erst Homing ($H): nach der Unterbrechung ist die Position nicht sicher.")
        height, issues = self.resume_height(c)
        bl.extend(issues)
        if height == "manual":
            warn.append(_t("resume.height.manual"))
        if c.get("no_context"):
            if any(re.search(r"G\+?(92|10)(?![.\d])", x.split(";")[0].upper().replace(" ", "")) for x in c.get("gcode") or []):
                bl.append("Der Auftrag setzt selbst einen Nullpunkt (G92/G10): Fortsetzen nicht sicher.")
        o = c.get("origin") or {}
        if o:
            sf = self.laser.start_from.currentData()
            if o.get("start_from") != sf:
                bl.append(f"Start From war „{o.get('start_from')}“, jetzt „{sf}“: zurückstellen oder verwerfen.")
            elif sf == "user":
                uo = o.get("user_origin")
                if not uo or not self.user_origin or math.dist(uo, self.user_origin) > 0.01:
                    bl.append("Der Nutzer-Nullpunkt wurde geändert: erst wieder auf den alten Punkt setzen "
                              f"({uo[0]:.2f}, {uo[1]:.2f})." if uo else "Kein Nutzer-Nullpunkt gespeichert.")
            elif sf == "current":
                cp = o.get("current_pos")
                warn.append("Der Auftrag lief ab der damaligen Kopfposition"
                            + (f" ({cp[0]:.2f}, {cp[1]:.2f})" if cp else "")
                            + "; seine Koordinaten stimmen erst nach dem Homing wieder.")
            wco = o.get("wco")
            now = self._current_wco(d)
            if wco and now and max(abs(a - b) for a, b in zip(wco[:2], now[:2])) > 0.01:
                bl.append("Der Werkstück-Nullpunkt (G54) hat sich geändert: Auftrag passt nicht mehr.")
            elif wco and not now:
                warn.append("Werkstück-Nullpunkt (G54) noch nicht gemeldet, nicht geprüft.")
        elif c.get("no_context"):
            warn.append("Kein Prüfpunkt auf diesem PC: Startposition wie beim Start herstellen.")
        if fit is not None:
            b2, w2 = self._fit_blockers(c, fit)
            bl += b2
            warn += w2
        elif not material_ok and not c.get("aligned"):
            bl.append("Bestätigen, dass das Material nicht bewegt wurde"
                      + (", oder die Passmarken wiederfinden." if c.get("marks") else "."))
        return bl, warn

    def _fit_blockers(self, c: dict, fit: dict) -> tuple[list[str], list[str]]:
        """What speaks against this new position. Nothing here is only a matter of the window: resume_start asks
        the same, and a fit that does not say how it was made is not used."""
        marks = [tuple(float(v) for v in p) for p in (c.get("marks") or [])]
        src = [tuple(p) for p in (fit.get("src") or [])]
        if len(src) < regmarks.MIN_MARKS or any(min((math.dist(p, m) for m in marks), default=9.0) > 0.01 for p in src):
            return [_t("resume.fit.foreign")], []
        if not regmarks.may_miss(len(marks), len(src)):
            return [_t("resume.fit.missing")], []
        if "twins" not in fit or "error" not in fit:
            regmarks.judge(fit, self._burn_points(c))
        bl, warn = [], []
        if fit.get("mirrored"):
            bl.append(_t("resume.fit.mirrored"))
        if not fit["residual"] <= regmarks.MAX_RESIDUAL:
            bl.append(f"Passmarken: Restfehler {fit['residual']:.2f}".replace(".", ",") + " mm zu groß.")
        if not fit["error"] <= regmarks.MAX_ERROR:
            bl.append(_t("resume.fit.close"))
        elif fit["error"] > regmarks.WARN_ERROR:
            warn.append(_t("resume.fit.error", mm=num(fit["error"], 1)))
        if (fit["twins"] or len(src) < len(marks)) and not fit.get("confirmed"):
            bl.append(_t("resume.fit.confirm"))
        return bl, warn

    def _burn_points(self, c: dict | None) -> list:
        """Corners of what the job burns, read once per job (a long job takes a moment)."""
        if "burn" in (c or {}):                 # the check at the start: known from the job that waits
            return list(c["burn"])
        lines = (c or {}).get("gcode") or []
        key = (c or {}).get("id"), len(lines)
        old = getattr(self, "_burn_points_of", None)
        if old is None or old[0] != key or key[0] is None:
            old = self._burn_points_of = (key, regmarks.burn_points(lines) if lines else [])
        return old[1]

    # ------------------------------------------------------- start
    def resume_build(self, c: dict, back: int = BACK, fit: dict | None = None) -> tuple[list[str], int]:
        """(lines to send, raw index in the job where it starts again). Raises ValueError."""
        job = list(c.get("gcode") or [])
        if fit is not None:
            job = regmarks.transform_gcode(job, fit)
            from ..core.jobcheck import check_job, limits_from_device
            res = check_job(job, limits_from_device(self.device, cap_percent=self.laser.cap.value(),
                                                         allow_m3=not callable(getattr(self._drv(), "check_job", None))))
            msgs = res.messages()
            if msgs:
                raise ValueError("Verschobener Auftrag passt nicht: " + "; ".join(msgs[:3]))
        if c.get("aligned"):
            if fit is None:
                raise ValueError(_t("alignment.required"))
            return job, 0
        new, raw_index, _mi = resume_lines(job, int(c.get("lines_acked") or 0), max(int(back), MIN_BACK))
        return new, raw_index

    def resume_start(self, c: dict | None = None, back: int = BACK, material_ok: bool = False,
                     fit: dict | None = None, confirm: bool = True) -> list[str] | None:
        from ..grbl.driver import GrblError
        d = self._drv()
        if self._search_refuses(d) or d is not None and self._start_refused(d):
            return None
        c = c or self.resume_candidate()
        if c is None or c.get("wait_pi"):
            self._warn("Fortsetzen", "Kein unterbrochener Auftrag.")
            return None
        bl, warn = self.resume_blockers(c, material_ok, fit)
        if bl:
            self._warn("Fortsetzen", "\n".join(bl))
            return None
        # On the Pi or simulator there is no USB Check watching the question. Keep the same
        # material, reference and connection until the answer, before touching either checkpoint.
        place = burn_place.ground(self, d)
        basis = SC.snapshot(self)
        try:
            new, raw_index = self.resume_build(c, back, fit)
        except ValueError as e:
            self._warn("Fortsetzen", str(e))
            return None
        if d is not self._drv():
            self._warn("Fortsetzen", _t("start.changed"))
            return None
        prefix, z_now = 0, None
        z = c.get("z") or {}
        from ..core.gcode import absolute_z, own_z
        from ..grbl.protocol import clean_gcode_line
        from .laser_ops import _to_last_burn
        before_cut = _to_last_burn(new)
        if own_z(self.device) or any(clean_gcode_line(x).startswith("$H") for x in before_cut) or (
                z.get("mode") != "fixed" and absolute_z(before_cut)):
            self._warn("Fortsetzen", _t("start.z_fixed"))
            return None
        if z.get("mode") == "fixed":
            pos = d.status.mpos
            if not pos or len(pos) < 3:           # reckoned from 0 the head would drive into the work piece
                self._warn("Fortsetzen", _t("start.no_position"))
                return None
            z_now = float(pos[2])
            focus = self._focus()
            if focus is None:
                self._warn("Fortsetzen", _t("manual.z_change"))
                return None
            approach = focus.approach(z_now)
            prefix = len(approach)
            new = approach + new
        check = getattr(d, "check_job", None)
        if callable(check):
            refused = check(new)
            if refused:
                self._warn("Fortsetzen", "\n".join(refused))
                return None
        for w in warn:
            self.console.write(w, "error")
        info = {k: c.get(k) for k in ("device", "spec", "remote", "z", "origin", "layers", "estimated")}
        aligned = c.get("aligned")
        info["name"] = info_name = f"{c.get('name')} (Fortsetzung)" \
            if not aligned and not str(c.get("name", "")).endswith("(Fortsetzung)") else c.get("name")
        info["marks"] = ([list(regmarks.apply(fit, *p)) for p in c["marks"]] if fit is not None and c.get("marks")
                         else c.get("marks"))
        if aligned and (self.resume_candidate() is not None or self._zones_refuse(_t("alignment.title"), new)):
            return None
        held, before = CK.Prepared(info, new, prefix), self._ckpt
        yes = True
        if aligned or SC.wanted(self, d) or confirm and not _no_prompts():
            question = (_t("alignment.ask", name=c["name"]) if aligned else
                        f"„{c.get('name')}“ ab Zeile {raw_index + 1} fortsetzen ({back} Zeilen "
                        "vor der Unterbrechung, diese Stelle wird doppelt gelasert)")
            yes = self._ask_start(d, new, question, z=z_now, aux=True, prep=held.make)
            if not yes:
                held.drop()
                return None
        if yes is True:
            if d.busy or self._search_refuses(d):
                held.drop()
                return None
            if (not burn_place.holds(place, self, self._drv()) or basis != SC.snapshot(self)
                    or self.resume_blockers(c, material_ok, fit)[0]):
                held.drop()
                self._warn("Fortsetzen", _t("start.changed"))
                return None
        if yes is True and z_now is not None and not self._at_height(d, z_now):     # refused while the old job is still there to go on
            self._warn("Fortsetzen", _t("start.z_moved"))
            return None
        if c.get("pi_interrupted"):
            try:
                d.resolve_job(c["pi_interrupted"], "fortgesetzt")
            except GrblError as e:
                self._warn("Fortsetzen", str(e))
                return None
        import datetime as _dt
        import time as _time
        self._job_meta = {"start": _dt.datetime.now(), "estimated": float(c.get("estimated") or 0.0) *
                          max(0.0, 1 - int(c.get("lines_acked") or 0) / max(1, int(c.get("lines_total") or 1))),
                          "cut_mm": 0.0, "file": info_name, "logged": False, "t0": _time.monotonic(),
                          **self._meta_before()}
        held.make(hold=False)                       # with a checked start written already
        prog = self.bridge.progress.emit
        if held.ck is not None:
            self._ckpt = held.ck
            prog = self._ckpt_progress(held.ck, d)
        self._resume_lines = new
        self._marks_pending = None
        self._job_is_rest = not aligned                    # the percentage now counts the rest, the run view says so
        self.laser.progress.setText(f"0 / {len(new)}")
        try:
            self._hand_over(d, yes, new, z_now, on_progress=prog)
        except GrblError as e:
            if yes is not True:
                self._ckpt = before                 # nothing ran: the old job can still be continued
            self._aux_off_again(d, yes)
            self._warn("Fortsetzen", str(e))
            return None
        self.resume_marks_reset()
        self.console.write((_t("alignment.title") if aligned else f"Fortsetzen ab Zeile {raw_index + 1} gestartet")
                           + (f" ({regmarks.describe(fit, self._axes_mirrored())})" if fit is not None else "") + ".", "sent")
        return new

    def resume_discard(self, c: dict | None = None):
        c = c or self.resume_candidate()
        if c is None:
            return
        if c.get("pi_interrupted"):
            d = self._pi_remote()
            if d is not None:
                try:
                    d.resolve_job(c["pi_interrupted"], "verworfen")
                except Exception as e:  # noqa: BLE001
                    self.console.write(f"Am Pi nicht verworfen: {e}", "error")
        if not c.get("no_context"):
            CK.discard()
        self.console.write(f"Unterbrochener Auftrag „{c.get('name')}“ verworfen.", "")

    # ------------------------------------------------------- marks
    def _axes_mirrored(self) -> bool:
        """Do the machine numbers run the other way round than the bed as the user sees it from the front?"""
        o, x, y = (self._to_ws(p) for p in ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))
        return (x[0] - o[0]) * (y[1] - o[1]) - (x[1] - o[1]) * (y[0] - o[0]) < 0

    def _set_fit(self, nominal_machine, found_machine, c: dict | None = None) -> str:
        """Fit the found places to the nominal ones (same order, two or more). The text says what came out."""
        self._resume_fit, why, f = regmarks.locate(nominal_machine, found_machine, self._burn_points(c),
                                                     count=len((c or {}).get("marks") or nominal_machine))
        self._fit_why = why
        if why == "residual":
            return (f"Die Passmarken passen nicht zusammen (Restfehler {f['residual']:.2f}".replace(".", ",") + " mm > "
                    f"{regmarks.MAX_RESIDUAL:g} mm). Genauer anfahren oder anklicken.")
        if why:
            return _t("resume.fit." + why)
        return regmarks.describe(f, self._axes_mirrored()) + f" (Restfehler {f['residual']:.2f} mm).".replace(".", ",", 1)

    def resume_marks_from_image(self, img, px_per_mm: float, shift=(0.0, 0.0), c: dict | None = None) -> str:
        """Find the crosses in a rectified bed picture (work area coordinates)."""
        c = c or self._marks_source()
        marks = (c or {}).get("marks")
        if not marks:
            return "Dieser Auftrag hat keine Passmarken."
        nominal_ws = [self._to_ws(tuple(p)) for p in marks]
        res = regmarks.find_marks(img, px_per_mm, self.doc.height, nominal_ws, shift)
        if not res["ok"]:
            self._resume_fit = None
            return res["why"] + "  Passmarken von Hand zeigen (Kopf auf die Passmarke fahren oder im Kamerabild klicken)."
        found = [self._to_machine(p) for p in res["points"]]
        return self._set_fit([tuple(p) for p in marks], found, c)

    def resume_guess_from_image(self, img, px_per_mm: float, c: dict) -> tuple[list | None, bool]:
        """Where the crosses roughly are (machine coordinates, nominal order), read from the overview picture, or
        None. Only tells the head camera where to look; the position itself is measured there.
        True as the second: more than one group of crosses, anywhere on the bed, could be the marks. The head camera sees
        one cross at a time and cannot tell either, so the user has to show them."""
        marks = c.get("marks") or []
        if len(marks) < regmarks.MIN_MARKS:
            return None, False
        try:
            res = regmarks.find_marks(img, px_per_mm, self.doc.height, [self._to_ws(tuple(p)) for p in marks])
        except Exception:  # noqa: BLE001 - a guess: without it the frame alone says where to look
            return None, False
        return ([tuple(self._to_machine(p)) for p in res["points"]] if res["ok"] else None), bool(res.get("several"))

    def resume_photo_camera(self):
        cp = getattr(self, "camera_panel", None)
        cams = [x for x in cp.cameras("overview") if x.include] if cp is not None else []
        cams = sorted(cams, key=lambda x: not x.main)       # the camera that is used is the one that is checked
        if not cams or cp.calibration(cams[0]) is None:
            return None
        return cams[0]

    def resume_photo(self, done, ppm: float = 4.0, park: bool | None = None, window=None) -> bool:
        """The straightened overview picture for the marks windows: done(picture, error text). False when there is
        no aligned overview camera. The camera's own setting decides whether the head parks first; park=False: the
        head stays where it is. window: the window that asks (first_drive.py)."""
        cam = self.resume_photo_camera()
        if cam is None:
            return False
        cp = self.camera_panel
        self.resume_photo_stop()
        self.resume_photo_note = ""
        notes, drv = [], self._drv()

        def work():
            img = _snapshot_4k(cam)
            if img is None:
                from ..camera.still import available
                options = {"stream_only": True} if available(cam.source) else {}
                img = cp.main_photo(cam, park=self._may_park(drv, cam.park if park is None else park, notes), **options)
            return cp.bed_picture(cam, cp.rectify_cam(cam, img, ppm=ppm))

        mine = self._photo_job = {}

        def fin(flat, err):
            if self._photo_job is not mine:         # a newer picture is on its way or here
                return
            self._photo_job = None
            if mine.get("stopped"):                 # its window or page was left: nothing of it counts any more
                flat, err = None, _t("resume.photo.stopped")
            self.resume_photo_note = " ".join(notes)
            done(flat, str(err) if err else ("" if flat is not None else "?"))
        cp.runner.run(work, fin, Consent(self, window))
        mine.update(runner=cp.runner, job=getattr(cp.runner, "last_job", None))
        return True

    resume_photo_note = ""      # what the user should know about the last picture ("" = nothing)
    _photo_job = None           # the picture on its way: its runner and work, "stopped" once it was taken back

    @staticmethod
    def _may_park(d, park: bool, notes: list | None = None) -> bool:
        """Asked right before the photo drive: the head parks only from a confirmed position (homed, or the zero
        corner confirmed on a laser without home switches). Otherwise it stays, and the picture is taken like that."""
        if not park or d is None:
            return bool(park)
        from .head_pad import position_problem
        why = position_problem(d)
        if why and notes is not None:
            notes.append(_t("resume.photo.no_drive", why=why))
        return not why

    def resume_photo_stop(self) -> None:
        """Takes a picture on its way back (its page or window was left): its drive ends, no way back follows."""
        p = self._photo_job
        if p and not p.get("stopped"):
            p["stopped"] = True
            if p.get("job") is not None:
                p["runner"].revoke(p["job"])

    def resume_marks_camera(self, done=None, window=None):
        """Overview photo, rectified, then the search (the camera's own worker thread). window: the one that asks."""
        cp = getattr(self, "camera_panel", None)
        cams = [x for x in cp.cameras("overview") if x.include] if cp is not None else []
        if not cams or cp.calibration(cams[0]) is None:
            text = "Keine ausgerichtete Übersichtskamera. Passmarken von Hand zeigen."
            if done:
                done(text)
            return text
        cam = sorted(cams, key=lambda x: not x.main)[0]
        notes, drv = [], self._drv()
        self.resume_photo_stop()
        mine = self._photo_job = {"search": True}       # taken back like a picture: another way was chosen, or it was left

        def work():
            img = cp.main_photo(cam, park=self._may_park(drv, cam.park, notes))
            return cp.bed_picture(cam, cp.rectify_cam(cam, img, ppm=max(cp.store.preview_ppm, 4.0)))

        def fin(flat, err):
            stopped = self._photo_job is not mine or mine.get("stopped")
            if self._photo_job is mine:
                self._photo_job = None
            if stopped:                         # a late result takes nothing over
                if done:
                    done(_t("resume.photo.stopped"))
                return
            try:
                text = f"Kein Kamerabild: {err}" if err or flat is None else \
                    self.resume_marks_from_image(flat, max(cp.store.preview_ppm, 4.0))
            except BaseException:
                self._marks_checking = None     # done() never comes: the check of burnt marks is over
                raise
            self.console.write(f"Passmarken: {' '.join([text] + notes)}", "")
            if done:
                done(text)
        cp.runner.run(work, fin, Consent(self, window))
        mine.update(runner=cp.runner, job=getattr(cp.runner, "last_job", None))
        return ""

    def resume_marks_head(self, done=None, shift=(0.0, 0.0), guess=None):
        """Head camera search: the head drives to each nominal cross, the camera (about 0.05 mm per
        pixel) finds the cross, the centres give the fit. Needs the head camera calibration. guess: where the
        crosses roughly are (machine coordinates). With more than three marks one that cannot be read is left out
        as long as three remain."""
        import time as _t_
        d = self._drv()
        cp = getattr(self, "camera_panel", None)
        why = cp.ask_head_orient() if cp is not None and d is not None else ""
        # one state for the whole search: turned or mirrored meanwhile, the pictures would no longer fit the measuring-in
        cam = copy.deepcopy(cp.head_cam()) if cp is not None else None
        hc = cam.head() if cam is not None else None
        c = self._marks_source()
        marks = (c or {}).get("marks")

        def fail(text):
            self.console.write(f"Passmarken (Kopfkamera): {text}", "error")
            if done:
                done(text)
            return text
        if d is None:
            return fail("Nicht verbunden.")
        if not marks:
            return fail("Dieser Auftrag hat keine Passmarken.")
        if why:
            return fail(why)
        if hc is None:
            return fail("Die Kopfkamera ist nicht ausgerichtet (Versatz zum Laser fehlt).")
        from ..camera import live
        from ..grbl.driver import GrblError
        mm_px = float(hc.mm_per_px)

        if getattr(self, "_marks_thread", False):
            return fail("Die Passmarkensuche läuft schon.")
        token = object()
        self._marks_searching = token
        self._marks_thread = True

        def work(drv):
            found: dict[int, tuple[float, float]] = {}
            sh = (float(shift[0]), float(shift[1]))
            f = None
            try:
                f = live.feed(cam.source).start()
                _t_.sleep(1.0)
                w, h = float(self.device.width), float(self.device.height)
                if self.device.swap_xy:
                    w, h = h, w
                missing = []

                def leave_out(k, why):
                    """One unreadable mark: left out when three remain, else the search ends with the reason."""
                    if not regmarks.may_miss(len(marks), len(marks) - len(missing) - 1):
                        raise GrblError(why)
                    missing.append(k)
                    self.bridge.line.emit("Passmarken: " + why + " " + _t("resume.left_out"), "")

                for k, (mx, my) in enumerate(marks):
                    if getattr(self, "_marks_searching", None) is not token or not drv.connected:
                        raise GrblError("Passmarkensuche abgebrochen.")
                    if len(found) >= 2:                   # two known: they also tell the turn
                        gx, gy = regmarks.apply(regmarks.fit_rigid([marks[i] for i in found], list(found.values())), mx, my)
                    elif guess is not None and len(guess) == len(marks):
                        gx, gy = guess[k]
                    else:
                        gx, gy = mx + sh[0], my + sh[1]
                    # marks and shift are machine places, the offset of the camera belongs to the axes of the bed: with
                    # the zero corner elsewhere, or swapped axes, the two are not the same
                    bx, by = self._to_ws((gx, gy))
                    at = (bx - hc.offset[0], by - hc.offset[1])
                    world = None
                    for attempt in range(2):          # second pass: re-centred on what the first one saw
                        pos = self._to_machine(at)
                        if not (0.0 <= pos[0] <= w and 0.0 <= pos[1] <= h):
                            world = None              # the camera sits beside the laser: this place is out of its reach
                            leave_out(k, _t("resume.cam_reach", i=k + 1))
                            break
                        self.bridge.line.emit(f"Passmarken: Kopf fährt zu Passmarke {k + 1} (X{pos[0]:.2f} Y{pos[1]:.2f})", "sent")


                        if getattr(self, "_marks_searching", None) is not token:
                            raise GrblError("Passmarkensuche abgebrochen.")
                        drv.jog_to(pos[0], pos[1], 3000)
                        drv.wait_idle()
                        _t_.sleep(0.8)
                        fr = _snapshot_4k(cam)
                        if fr is None:
                            _c, fr = f.wait_frame(after=f.count, timeout=10)   # a picture taken after the head arrived
                        if fr is None:          # no camera, no mark: the search ends with the reason
                            raise GrblError(_t("camera.no_new_picture", source=cam.name))
                        if getattr(self, "_marks_searching", None) is not token:
                            raise GrblError("Passmarkensuche abgebrochen.")
                        from .camera_panel import head_measure_picture
                        fr = head_measure_picture(cam, fr)  # as when the head was measured in
                        h, w_px = fr.shape[:2]
                        cw, ch = hc.image_size
                        if cw * h != ch * w_px:
                            raise GrblError(_t("still.aspect"))
                        scale = cw / w_px
                        r = regmarks.find_cross_in_head_image(fr, mm_px * scale, max_off_mm=10.0)
                        if r is None:
                            world = None
                            leave_out(k, f"Passmarke {k + 1} im Kamerabild nicht gefunden.")
                            break
                        seen = hc.pixel_to_world(at, (r[0] * scale, r[1] * scale))
                        world = self._to_machine((float(seen[0]), float(seen[1])))
                        self.bridge.line.emit(f"Passmarken: Passmarke {k + 1} gefunden bei X{world[0]:.2f} Y{world[1]:.2f} "
                                              f"(Sicherheit {r[2]:.2f})", "")
                        if attempt == 0 and math.hypot(world[0] - gx, world[1] - gy) > 0.3:
                            at = (float(seen[0]) - hc.offset[0], float(seen[1]) - hc.offset[1])
                            continue
                        break
                    if world is None:
                        continue
                    found[k] = (float(world[0]), float(world[1]))
                    sh = (found[k][0] - mx, found[k][1] - my)      # the next cross is near the same shift
                good = True
            finally:
                if f is not None:
                    f.release()             # one user less; stop() would switch the camera off for everyone

                def end(ok=bool(locals().get("good"))):



                    self._marks_thread = False
                    if getattr(self, "_marks_searching", None) is not token:
                        self._check_marks = None        # stopped: no leftover for a later search
                        return
                    self._marks_searching = False
                    if not ok:
                        self._check_marks = None
                        if done:
                            done("Passmarkensuche abgebrochen.")    # the asking window hears that it ended
                        return
                    try:
                        text = self._set_fit([tuple(marks[k]) for k in found], list(found.values()), c)
                    except BaseException:
                        self._marks_checking = None         # done() never comes: the check is over
                        raise
                    self.bridge.line.emit(f"Passmarken (Kopfkamera): {text}", "")
                    if done:
                        done(text)
                QTimer.singleShot(0, self, end)

        if self._bg(work, "Passmarken suchen") is False:        # refused: work() and its end never come
            self._marks_thread, self._marks_searching, self._check_marks = False, None, None
            return fail(self.search_blocks(d) or _t("resume.photo.stopped"))
        return ""

    def resume_mark_here(self, k: int, c: dict | None = None) -> str:
        """Jog the head (red dot / laser pointer) onto cross k, then this."""
        xy = self._head_xy()
        if xy is None:
            return "Kopfposition unbekannt."
        return self._resume_mark(k, xy, c)

    def _resume_mark(self, k: int, xy, c: dict | None = None) -> str:
        c = c or self.resume_candidate()
        marks = (c or {}).get("marks")
        if not marks:
            return "Dieser Auftrag hat keine Passmarken."
        self._resume_manual[k] = (float(xy[0]), float(xy[1]))
        self._resume_skip.discard(k)
        return self._resume_by_hand(c, _t("resume.taken", i=k + 1, k=len(self._resume_manual), n=len(marks)))

    def resume_skip_ok(self, c: dict) -> bool:
        """May the next mark be left out? Only one, and three have to remain."""
        marks = c.get("marks") or []
        return (len(self._resume_manual) + len(self._resume_skip) < len(marks)
                and regmarks.may_miss(len(marks), len(marks) - len(self._resume_skip) - 1))

    def resume_mark_skip(self, k: int, c: dict) -> str:
        """Mark k cannot be seen any more: go on without it (resume_skip_ok)."""
        if k in self._resume_manual or not self.resume_skip_ok(c):
            return ""
        self._resume_skip.add(k)
        return self._resume_by_hand(c, _t("resume.skipped", i=k + 1))

    def resume_mark_undo(self) -> None:
        """Take the last mark back (set or left out): nothing set by hand is final before the start."""
        last = max(set(self._resume_manual) | self._resume_skip, default=None)
        if last is not None:
            self._resume_manual.pop(last, None)
            self._resume_skip.discard(last)
            self._resume_fit = None

    def resume_mark_next(self, c: dict) -> int | None:
        """The mark that is to be set next, None when every one is set or left out."""
        return next((k for k in range(len(c.get("marks") or []))
                     if k not in self._resume_manual and k not in self._resume_skip), None)

    def resume_search_stop(self) -> None:
        """Takes a running head camera search back: the move ends, no further one follows, its result is dropped.
        The same for a picture on its way."""
        self.resume_photo_stop()
        if not getattr(self, "_marks_searching", None):
            return
        self._marks_searching = self._marks_checking = None
        d = self._drv()
        try:
            if d is not None:
                d.jog_cancel()
        except Exception:  # noqa: BLE001 - no link: the Pi ends a jog without its operator by itself
            pass

    def resume_marks_reset(self) -> None:
        """A new answer or another way of finding them: nothing measured before counts any more."""
        self.resume_search_stop()
        self._resume_manual = {}
        self._resume_skip = set()
        self._resume_fit = None

    def _resume_by_hand(self, c: dict, so_far: str) -> str:
        if getattr(self, "_marks_searching", None) or (self._photo_job or {}).get("search"):
            self.resume_search_stop()           # set by hand: the camera's late result must not replace it
        self._resume_fit = None
        if self.resume_mark_next(c) is not None:
            return so_far
        ks = sorted(self._resume_manual)
        return self._set_fit([tuple(c["marks"][k]) for k in ks], [self._resume_manual[k] for k in ks], c)

    def resume_expected(self, c: dict) -> list[tuple[float, float]]:
        """Where each mark should lie now (machine coordinates): as set, else moved like the ones already set, else
        where it was burnt."""
        marks = [tuple(float(v) for v in p) for p in (c.get("marks") or [])]
        man = self._resume_manual
        ks = sorted(man)
        fit = self._resume_fit
        if fit is None and len(ks) >= 2:
            fit = regmarks.fit_rigid([marks[k] for k in ks], [man[k] for k in ks])
        sh = (man[ks[0]][0] - marks[ks[0]][0], man[ks[0]][1] - marks[ks[0]][1]) if ks else (0.0, 0.0)
        return [man[k] if k in man else regmarks.apply(fit, *m) if fit is not None else (m[0] + sh[0], m[1] + sh[1])
                for k, m in enumerate(marks)]

    # ------------------------------------------------------- marks at start
    def marks_wanted(self) -> bool | None:
        """Start: "Passmarken ins Material lasern …?" with "Antwort merken" (Settings > Editor).
        Never for a test pattern (_doc_override): there is nothing to put back and go on with."""
        if getattr(self, "_doc_override", None) is not None:
            return False
        ans = (getattr(self, "prefs", {}) or {}).get("marks_answer", "ask")
        if ans in ("yes", "no"):
            return ans == "yes"
        prep = getattr(self, "_prep", {})
        if "marks" in prep:                    # answered in the one window before the start (start_prep.py)
            return bool(prep["marks"])
        if _no_prompts():
            return False
        yes, remember_on = self._marks_dialog()
        if remember_on and hasattr(self, "set_pref_only"):
            self.set_pref_only("marks_answer", "yes" if yes else "no")      # never the selection of this start
        return yes

    def _marks_dialog(self):
        """Question with a picture (three crosses beside the parts), power and speed to type or to take from a
        layer of the document. Returns (yes, remember)."""
        from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                                       QLabel, QVBoxLayout)
        from PySide6.QtGui import QPixmap
        from .texts import t
        prefs = getattr(self, "prefs", {}) or {}
        dlg = QDialog(self)
        dlg.setWindowTitle(t("start.prep.marks"))
        v = QVBoxLayout(dlg)
        top = QHBoxLayout()
        pic = QLabel()
        pic.setPixmap(_marks_picture())
        top.addWidget(pic, 0, Qt.AlignTop)
        txt = QLabel(t("marks.question"))
        txt.setWordWrap(True)
        txt.setMinimumWidth(320)
        top.addWidget(txt, 1)
        v.addLayout(top)
        form = QFormLayout()
        src = QComboBox()
        src.addItem(t("marks.own_values"), None)
        mat_vals = self._marks_material_values()
        if mat_vals is not None:
            src.addItem(t("marks.from_material", name=mat_vals[2], power=num(mat_vals[0]), speed=num(mat_vals[1])), mat_vals[:2])
        try:
            for l in self.panel_layers():
                src.addItem(t("marks.from_layer", name=l.label, power=num(l.max_power), speed=num(l.speed)),
                            (l.max_power, l.speed))
        except Exception:  # noqa: BLE001
            pass
        pw, sp = ExactSpin(), ExactSpin()
        pw.setRange(0.1, 100), pw.setDecimals(2), pw.setSuffix(" %")
        sp.setRange(30, 20000), sp.setDecimals(2), sp.setSuffix(" mm/min")
        power, speed = self.marks_values()
        pw.setValue(power)
        sp.setValue(speed)
        for w in (pw, sp):
            w.wheelEvent = lambda e: e.ignore()
        src.currentIndexChanged.connect(lambda _i: (src.currentData() is not None) and
                                        (pw.setValue(src.currentData()[0]), sp.setValue(src.currentData()[1])))
        if mat_vals is not None:
            src.setCurrentIndex(1)
        form.addRow(t("marks.take_from"), src)
        form.addRow(t("marks.power"), pw)
        form.addRow(t("marks.speed"), sp)
        v.addLayout(form)
        check = QCheckBox(t("marks.check"))
        check.setToolTip(t("marks.check_tip"))
        check.setChecked(bool(prefs.get("marks_check", True)))
        can_check = self.marks_check_possible() is not None

        def head_known(answered):               # the question about the head camera, in front of this window
            nonlocal can_check
            from shiboken6 import isValid
            if answered and isValid(dlg) and not can_check and self.marks_check_possible() is not None:
                can_check = True
                check.setEnabled(True)
                check.setText(t("marks.check"))
                check.setChecked(bool(prefs.get("marks_check", True)))
        if getattr(self, "camera_panel", None) is not None:
            QTimer.singleShot(0, dlg, lambda: self.camera_panel.ask_head_orient(head_known, dlg))
        if not can_check:


            check.setChecked(False)
            check.setEnabled(False)
            check.setText(t("marks.check") + " – " + t("marks.check.unavailable"))
        v.addWidget(check)
        remember = QCheckBox(t("marks.remember"))
        v.addWidget(remember)
        bb = QDialogButtonBox(QDialogButtonBox.Yes | QDialogButtonBox.No)
        bb.accepted.connect(dlg.accept)
        bb.button(QDialogButtonBox.Yes).clicked.connect(dlg.accept)
        declined = []
        bb.button(QDialogButtonBox.No).clicked.connect(lambda: (declined.append(True), dlg.reject()))
        v.addWidget(bb)
        yes = dlg.exec() == QDialog.Accepted
        if not yes and not declined:
            return None, False
        if yes:
            self._remember_marks(pw.value(), sp.value())


            keep = {}
            if can_check:       # a switch that is grey is no answer: the stored choice stays, marks_check_refused() asks
                self._marks_check = keep["marks_check"] = bool(check.isChecked())
            if hasattr(self, "set_pref_only"):      # never apply_prefs(): the job of this start is made already
                for k, x in keep.items():
                    self.set_pref_only(k, x)
        return yes, remember.isChecked()


    def _marks_source(self):
        m = getattr(self, "_check_marks", None)
        if m:
            return {"marks": m, "burn": getattr(self, "_check_burn", [])}
        wiz = getattr(self, "_resume_wiz", None)
        if wiz is not None and wiz.isVisible() and wiz.cand.get("aligned"):
            return wiz.cand if self._alignment_current(wiz.cand) else None
        return self.resume_candidate()

    def marks_check_possible(self) -> str | None:
        """"head" (head camera aligned, preferred), "overview" (overview camera aligned) or None."""
        cp = getattr(self, "camera_panel", None)
        if cp is None:
            return None
        try:
            cam = cp.head_cam()
            if cam is not None and cam.head() is not None:
                return "head"
        except Exception:  # noqa: BLE001
            pass
        try:
            cams = [x for x in cp.cameras("overview") if x.include]
            if cams and cp.calibration(cams[0]) is not None:
                return "overview"
        except Exception:  # noqa: BLE001
            pass
        return None

    def marks_check_chosen(self) -> bool:
        """The tick itself, whatever the cameras can do right now."""
        v = getattr(self, "_marks_check", None)
        if v is None:                           # stored = chosen once with the camera there; it holds after a restart
            v = (getattr(self, "prefs", {}) or {}).get("marks_check")
        if v is None:
            v = self.marks_check_possible() is not None      # never chosen: only where it can run
        return bool(v)

    def marks_check_refused(self, count: int) -> str:
        ""
        from .texts import t as _tx
        if _no_prompts() or not self.marks_check_chosen():
            return ""
        kind = self.marks_check_possible()
        if kind is None:
            # the choice stays and nothing is noted: a yes counts for this start only, the next one asks again
            box = QMessageBox(QMessageBox.Question, "Passmarken", _tx("marks.check.once"), QMessageBox.Cancel, self)
            go = box.addButton(_tx("marks.check.once.yes"), QMessageBox.AcceptRole)
            box.setDefaultButton(QMessageBox.Cancel)
            box.exec()
            return "" if box.clickedButton() is go else _tx("marks.check.gone")
        if not regmarks.MIN_MARKS <= int(count) <= regmarks.MAX_MARKS:
            return _tx("marks.check.count", n=int(count), a=regmarks.MIN_MARKS, b=regmarks.MAX_MARKS)
        return ""

    def marks_check_wanted(self) -> bool:
        if _no_prompts() or self.marks_check_possible() is None:
            return False
        v = getattr(self, "_marks_check", None)
        if v is None:
            v = bool((getattr(self, "prefs", {}) or {}).get("marks_check", True))
        return bool(v)

    def _marks_meta(self, name: str):
        import datetime as _dt
        self._job_meta = {"start": _dt.datetime.now(), "estimated": 0.0, "cut_mm": 0.0, "file": name,
                          "logged": False, "t0": time.monotonic(), **self._meta_before()}

    def _marks_phase_done(self, job):
        """Called when a job ends: after the crosses alone were burnt, look at them with the camera."""
        ph = getattr(self, "_marks_phase", None)
        if ph is None:
            return
        self._marks_phase = None
        if not job.finished:
            self.console.write("Passmarken nicht fertig gebrannt: der Auftrag startet nicht.", "error")
            return
        # a STOP from here on, or another connection: nothing of this follows
        ph = dict(ph)
        ph.setdefault("stop_n", getattr(self, "_stop_n", 0))    # the tag of the start stays (round 8)
        ph.setdefault("drv", self._drv())
        ph["ref"] = getattr(self, "z_reference", None) is not None     # the focus the marks were burnt with
        self._marks_checking = ph               # one row of work from the burn to the end of the check (_head_work)
        QTimer.singleShot(300, self, lambda: self._marks_check_run(ph))     # after the job end is handled

    _marks_checking = None      # the check of just burnt marks that is under way

    def _marks_checked(self, ph) -> None:
        if self._marks_checking is ph:
            self._marks_checking = None
            self.sync_start()

    def _marks_stopped(self, ph) -> bool:
        if "drv" in ph and ph["drv"] is not self._drv():
            return True                         # the connection this was started on is gone
        if "stops" in ph and getattr(ph.get("drv"), "stop_count", ph["stops"]) != ph["stops"]:
            return True                         # a STOP reached the driver (not only a button of a window)
        return "stop_n" in ph and ph["stop_n"] != getattr(self, "_stop_n", 0)

    def _marks_check_run(self, ph):
        try:
            if not self._marks_check_begin(ph):
                self._marks_checked(ph)
        except BaseException:
            self._marks_checked(ph)
            raise

    def _marks_check_begin(self, ph) -> bool:
        """True once the camera looks: _marks_check_result follows."""
        if self._marks_stopped(ph):
            return False
        kind = self.marks_check_possible()
        n, a, b = len(ph["marks"]), regmarks.MIN_MARKS, regmarks.MAX_MARKS
        if kind is not None and not a <= n <= b:
            # the camera kind is asked again after the burn: the count is checked again with it (round 10)
            self._warn("Start", _t("marks.check.count", n=n, a=a, b=b))
            return False
        self._check_marks = [tuple(p) for p in ph["marks"]]
        self._check_burn = [tuple(p) for p in ph.get("burn", [])]
        self._resume_fit = None
        self._fit_why = ""

        def fin(text):
            QTimer.singleShot(0, self, lambda: self._marks_check_result(ph, text))
        self.console.write("Passmarken: die Kamera kontrolliert die Kreuze …", "")
        if kind == "head":
            self.resume_marks_head(done=fin)
        elif kind == "overview":
            self.resume_marks_camera(done=fin)
        else:
            self._marks_check_result(ph, "Keine ausgerichtete Kamera.")
        return True

    def _marks_check_result(self, ph, text: str):
        try:
            self._marks_check_answer(ph, text)
        finally:
            self._marks_checked(ph)

    def _marks_check_answer(self, ph, text: str):
        fit = getattr(self, "_resume_fit", None)
        ok, off = regmarks.check_burnt(fit, len(ph["marks"]))
        if fit is not None and not ok:          # a position was found, but not that of marks that were just burnt
            seen = len(fit.get("src") or [])
            text = (_t("marks.check.missing", k=seen, n=len(ph["marks"])) if seen < len(ph["marks"])
                    else _t("marks.check.off", mm=num(off, 1)))
        self._check_marks = None
        self._resume_fit = None
        if self._marks_stopped(ph):
            self.console.write("Gestoppt: der Auftrag startet nicht.", "error")
            return
        if ok and fit["twins"] and not self._marks_lie(ph):
            return
        if ok:
            self.console.write("Passmarken erkannt. Der Auftrag startet.", "")
            self._marks_go_on(ph)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Passmarken")
        box.setIcon(QMessageBox.Question)
        close = getattr(self, "_fit_why", "") == "close"       # clearly seen, but useless for this job
        weak = not close and off == math.inf or (fit is not None and len(fit.get("src") or []) < len(ph["marks"]))
        box.setText(_t("marks.check.useless") if close else "Die Kamera erkennt die Passmarken nicht sicher.")
        box.setInformativeText((text + "\n\n" if text else "") + (
            "Kräftiger nachbrennen (anderthalbfache Leistung), oder weitermachen, wenn du sie "
            "selbst siehst und später mit dem Laserpunkt ausrichten willst." if weak else _t("marks.check.anyway")))
        b_more = box.addButton("Kräftiger nachbrennen", QMessageBox.ActionRole) if weak else None
        b_ok = box.addButton("Erkennbar, ich richte später selbst aus" if weak else _t("marks.check.go_on"),
                             QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if b_more is not None and box.clickedButton() is b_more:
            self._marks_reburn(ph)
        elif box.clickedButton() is b_ok and self._marks_lie(ph):       # the camera vouches for nothing here
            self._marks_go_on(ph)

    def _marks_lie(self, ph) -> bool:
        """The user confirms that the workpiece lies as it did when the marks were burnt: the camera cannot say it
        (they look the same swapped or turned round), or it has not seen them where they were burnt."""
        text = _t("marks.check.twins" if regmarks.twins(ph["marks"]) else "marks.check.lies")
        if QMessageBox.question(self, "Passmarken", text, QMessageBox.Yes | QMessageBox.Cancel,
                                QMessageBox.Cancel) == QMessageBox.Yes:
            return True
        self.console.write(_t("marks.check.not_confirmed"), "error")
        return False

    def _marks_go_on(self, ph):
        if self._marks_stopped(ph):
            return
        self._marks_burnt = list(ph["marks"])
        self._start_pos_fixed, self._marks_sig = ph.get("pos"), ph.get("sig")
        self._marks_ref = bool(ph.get("ref"))
        try:
            self.start_job(ph["from_move"])
        finally:
            self._marks_burnt = None            # used or not: a later start never skips its measurement for it
            self._start_pos_fixed = self._marks_sig = None
            self._marks_ref = False

    def marks_values_line(self) -> str:
        """Power and speed the marks will really be burnt with, for the question before the burn."""
        from .texts import t as _tx
        try:
            pct, feed = self.marks_values()
        except Exception:  # noqa: BLE001
            return ""
        return _tx("marks.values.line", pct=num(self._marks_cap(pct)), feed=num(feed))

    def _marks_cap(self, pct: float) -> float:
        ""
        try:
            cap = float(self.laser.cap.value())
        except Exception:  # noqa: BLE001
            cap = 100.0
        return max(0.0, min(float(pct), cap, 100.0))

    def _marks_reburn(self, ph):
        from ..core.dialect import s_max_for
        from ..grbl.driver import GrblError
        d = self._drv()
        if not d or self._marks_stopped(ph) or not z_height.require_now(self, d) or self._marks_stopped(ph):
            return
        pct, feed = self.marks_values()            # what was burnt just now
        from .texts import t as _tx
        pct = self._marks_cap(round(pct * 1.5, 1))
        s = round(pct / 100.0 * s_max_for(self.device), 3)
        block = regmarks.marks_gcode(list(ph["marks"]), s, feed=feed, mode=ph.get("mode", "M4"))
        lines = block + ["M5 S0"]
        yes = self._confirm_start(d, _tx("marks.reburn.ask", pct=num(pct), feed=num(feed)), True,
                                  lines=lines, aux=True, drawing=False)
        if not yes:
            return
        if self._marks_stopped(ph):             # a STOP while the question stood
            self._start_off(d, yes)
            self._aux_off_again(d, yes)
            return
        self._remember_marks(pct, feed, persist=False)   # no automatic power increase next time
        self._marks_phase = dict(ph)
        self._marks_meta("Passmarken")
        try:
            self._hand_over(d, yes, lines, on_progress=self.bridge.progress.emit,
                            synchronous=self.device.transfer_mode == "synchronous")
        except Exception as e:
            self._marks_phase = None
            self._aux_off_again(d, yes)
            if not isinstance(e, (GrblError, OSError)):
                raise
            QMessageBox.warning(self, "Passmarken", str(e))

    def _remember_marks(self, power, speed, persist=True):
        self._marks_values = (power, speed)
        self._marks_values_for = str(getattr(self.doc, "material", "") or "")
        self._marks_device = getattr(getattr(self, "device", None), "name", "") or ""
        if persist:
            last_values.keep(self._marks_device, "job_marks", speed, power)

    def marks_values(self, material: str | None = None, thickness: float | None = None) -> tuple[float, float]:
        """(power %, speed mm/min) for the registration marks: what was typed for this material, else the values of
        the material in the library, else the last ones of the settings."""
        doc = self.doc
        material = str(getattr(doc, "material", "") or "") if material is None else material
        typed = getattr(self, "_marks_values", None)
        name = getattr(getattr(self, "device", None), "name", "") or ""
        if (typed is not None and getattr(self, "_marks_values_for", None) in (None, material)
                and getattr(self, "_marks_device", name) == name):
            return typed
        v = self._marks_material_values(material, thickness)
        if v is not None:
            return v[0], v[1]
        kept = last_values.last(name, "job_marks", ((30, 20000), (0.1, 100)))
        return (kept[1], kept[0]) if kept else (8.0, 600.0)

    def _marks_material_values(self, material: str | None = None, thickness: float | None = None):
        """(power, speed, name) for the marks from the chosen material: its score (else engrave) entry in the
        Material Library for this thickness. None when no material is chosen or nothing fits."""
        doc = self.doc
        material = str(getattr(doc, "material", "") or "") if material is None else material
        thickness = float(doc.thickness if thickness is None else thickness)
        lib = getattr(self, "matlib", None)
        item = getattr(self, "_prep", {}).get("new_material")
        if item and getattr(self, "_starting", False) and doc is item[0] and lib is item[1]:
            lib = item[2]
        if not material or material == "Standard" or lib is None:
            return None
        from types import SimpleNamespace
        from . import start_library as SL
        dev = getattr(getattr(self, "device", None), "name", "") or ""
        for act in ("score", "engrave"):
            e = SL.find_entry(lib, SimpleNamespace(action=act, name=""), material, thickness, dev)
            if e is None:
                continue
            pw, sp = e.values.get("max_power"), e.values.get("speed")
            if pw and sp:
                return float(pw), float(sp), material
        return None

    def _pick_marks(self, n: int, w: float, h: float, box=None, bed=None):
        ""
        if _no_prompts():
            return None
        from .head_pad import MarkPlaceDialog
        corners = []
        if box is not None:
            corners = [tuple(self._to_ws((x, y))) for x in (box[0], box[2]) for y in (box[1], box[3])]

        def advice(pts):
            if regmarks.error_at(pts, corners) > regmarks.MAX_ERROR:
                return _t("place.close")
            return _t("place.twins") if n > 2 and regmarks.twins(pts) else ""
        dlg = MarkPlaceDialog(self, n, margin=regmarks.SIZE + 2.0, advice=advice,
                              refuse=lambda pts: regmarks.error_at(pts, corners) > regmarks.MAX_ERROR)
        ok = dlg.exec()
        if dlg.aborted and dlg.points:          # a STOP: the places stay to be seen, the next start sets them anew
            self.canvas.marks_preview = list(dlg.points)
            self.canvas.viewport().update()
        if not ok or dlg.aborted or len(dlg.points) != n:   # all of them or none: the number never shrinks silently
            return None
        speed, power = dlg.values.values()
        self._remember_marks(power, speed)
        pts = [(float(x), float(y)) for x, y in dlg.points]
        # they hold only for the connection the first one was set on (_confirm_start)
        self._prep = {**(getattr(self, "_prep", None) or {}), "marks_link": dlg.link}
        self.canvas.marks_preview = list(pts)       # the crosses with their numbers stay on the work area
        self.canvas.viewport().update()
        return pts

    def panel_layers(self):
        return [l for l in self.doc.used_layers() if not l.is_tool]

    def marks_block(self, lines: list[str]) -> tuple[list | None, list[str]]:
        """(nominal mark places, G-code of the crosses) for a job, or (None, []) with a warning."""
        from ..core.estimate import parse_moves
        self._marks_cancelled = True
        moves = [m for m in parse_moves(lines) if m.burning]
        if not moves:
            return None, []
        xs = [v for m in moves for v in (m.x0, m.x1)]
        ys = [v for m in moves for v in (m.y0, m.y1)]
        w, h = self.device.width, self.device.height
        if self.device.swap_xy:
            w, h = h, w
        # Old profiles and saved nominal marks never decide the positions of a new job.
        getattr(self, "_prep", {}).pop("marks_own", None)
        self._marks_by_hand = False
        box = (min(xs), min(ys), max(xs), max(ys))

        def made_of():
            return (self.z_reference, self.bed_z), (self.drawing_key(), self._burn_doc().thickness)
        before = made_of()
        picked = self._pick_marks(3, self.doc.width, self.doc.height, box=box, bed=(w, h))
        if not picked or len(picked) != 3:
            return None, []
        now = made_of()
        if now[1] != before[1] or (now[0] != before[0] and self.laser.material.zauto.isChecked()):
            from .texts import t as _tx
            self._warn("Start", _tx("start.changed" if now[1] != before[1] else "place.z_gone"))
            return None, []
        pts = [tuple(self._to_machine(p)) for p in picked]
        if len(set(pts)) != 3:
            return None, []
        m = regmarks.SIZE / 2 + 0.5
        if any(not (m <= float(x) <= w - m and m <= float(y) <= h - m) for x, y in pts):
            from .texts import t as _tx
            self.console.write(_tx("start.marks.edge"), "error")
            if not _no_prompts():
                QMessageBox.warning(self, "Passmarken", _tx("start.marks.edge"))
            self._marks_cancelled = True
            return None, []
        self._marks_cancelled = False
        self._marks_by_hand = True
        from ..core.dialect import s_max_for
        pct, feed = self.marks_values()
        pct = self._marks_cap(pct)                                # never past the power limit of the window
        s = round(pct / 100.0 * s_max_for(self.device), 3)        # standard: 8 %, 600 mm/min (looked good)
        mode = "M3" if any(x.strip().upper().startswith("M3") for x in lines) else "M4"
        shown = [tuple(float(v) for v in self._to_ws(p)) for p in pts]
        # Save only after successful completion, never during the preview.
        cv = getattr(self, "canvas", None)
        if cv is not None:                                       # the marks show in the preview at once
            cv.marks_preview = list(shown)
            cv.viewport().update()
        return pts, regmarks.marks_gcode(pts, s, feed=feed, mode=mode)


def _snapshot_4k(cam):
    from ..camera.still import full_frame
    return full_frame(getattr(cam, "source", ""))


def _marks_picture():
    """Little picture for the question: a board, two parts and three crosses beside them."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
    from .glas_scenes import board_base, cross
    pm = QPixmap(150, 110)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.save()
    p.translate(75, 55)
    board_base(p, 134, 94, shadow=False)
    p.restore()
    p.setBrush(QColor(140, 100, 60))
    p.setPen(QPen(QColor(60, 40, 20), 1.4))
    p.drawEllipse(QPointF(62, 56), 26, 26)
    p.drawRect(QRectF(92, 36, 32, 40))
    for x, y in ((22, 20), (22, 92), (130, 20)):
        cross(p, x, y, r=5)
    p.end()
    return pm
