"""Laser operations of the main window: job options from the device
profile, Start From / Job Origin, checks before the start, frame (rectangle
and rubber band, with laser on request), Fire, overrides, origins, finish
position, continuous jog, machine settings, job log, start point tool,
Generate Path from Cut, fixed Z reference."""
from __future__ import annotations

import contextlib
import datetime as _dt
import math
import os
import re
import threading
import time

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from ..core import beam_mark, joblog
from .texts import duration, num, t as _txt
from ..core.device import DeviceProfile
from ..core.document import Shape
from ..core.gcode import (GcodeOptions, OutOfBounds, absolute_z, frame_lines, generate, hull_frame_lines, job_offset,
                          job_overhang, overhang_text, own_z,
                          job_shapes, paths_from_cut, start_here)
from ..core.material import FixedFocus
from ..grbl.driver import GrblError
from . import start_check as SC, start_library as _SL, z_height
from .number_field import commit_typing
from .laser_point import DEVICE_MS, MAX_PERCENT, point_ms


def _rotary_on_a(r) -> bool:
    """Rotary enabled on its own A axis: machine Y of the job is the turn, not the bed."""
    r = r or {}
    return bool(r.get("enabled")) and r.get("axis") == "A"


def _no_prompts() -> bool:
    return bool(os.environ.get("AXOLBEAM_NO_PROMPTS"))


_STATE_DE = {"Idle": "Leerlauf", "Run": "Läuft", "Hold": "Pause", "Jog": "Fährt", "Home": "Referenzfahrt",
             "Alarm": "Alarm", "Door": "Tür offen", "Check": "Prüfmodus", "Sleep": "Ruhezustand",
             "Ready": "Bereit", "Busy": "Beschäftigt", "Hold (Pause)": "Pause", "Paused": "Pausiert"}


def _state_de(text: str) -> str:
    """Controller state in the interface language (GRBL reports English words)."""
    from . import i18n_de
    if i18n_de.LANGUAGE != "de" or not text:
        return text
    head, sep, tail = text.partition(":")
    key = head.split(" (")[0]
    if text in _STATE_DE:
        return _STATE_DE[text]
    if key in _STATE_DE:
        return text.replace(key, _STATE_DE[key], 1)
    return text


def burnt_lines(r, from_move=None) -> list[str]:
    """Each layer and sub-layer of a made job with its values, only to read, for the last question before the beam."""
    from .texts import t as _tx
    from ..core.gcode import burnt_values

    def span(a, b):
        a, b = (num(v, 1) for v in (a, b))
        return a if a == b else f"{a}–{b}"
    here = [_tx("start.real.here")] if from_move is not None else []
    if r.own_codes:                     # own commands of the device: nothing is guessed
        return [_tx("start.real.own")] + here
    return [_tx("start.real.layer.one" if n == 1 else "start.real.layer", name=name,
                power=span(p0, p1), speed=span(f0, f1), n=n)
            for name, p0, p1, f0, f1, n in burnt_values(r, from_move)
            ] + here


def job_signature(lines) -> int:
    """What a job really sends, as one number: the cleaned lines only. The header comment carries date and time,
    so the plain lines differed after a change of the minute and an unchanged job was refused (round 10)."""
    from ..grbl.protocol import clean_gcode_line
    return hash(tuple(c for c in (clean_gcode_line(x) for x in lines) if c))


def unsafe_switches(device) -> bool:
    """An override must preserve the meaning of the switch it replaces, including off."""
    allowed = {"cmd_laser_on": ("M3S0", "M4S0"), "cmd_laser_off": ("M5", "M5S0"),
               "cmd_air_on": ("M7", "M8"), "cmd_air_off": ("M9",),
               "air_command": ("NONE", "M7", "M8")}
    for key, safe in allowed.items():
        raw = str(getattr(device, key, "") or "").strip()
        if raw and (len(raw.splitlines()) != 1 or raw.upper().replace(" ", "") not in safe):
            return True
    return False


def _to_last_burn(lines) -> list:
    """The lines up to the last one that may burn: a Z after that spoils nothing. None found: all of them.
    S and G1 stay in force without being written again: a second pass of the same power names neither."""
    at, power, rapid, on = len(lines) - 1, False, False, True
    burnt = False
    for i, x in enumerate(lines):
        s = re.sub(r"\(.*?\)|;.*", "", str(x)).upper().replace(" ", "")
        named = re.findall(r"S\+?(\d+\.?\d*|\.\d+)", s)
        if named:
            power = float(named[-1]) > 0
        for v in re.findall(r"G(\d+(?:\.\d+)?)", s):
            if float(v) in (0.0, 1.0, 2.0, 3.0):
                rapid = float(v) == 0.0
        for v in re.findall(r"M0*([345])(?![\d.])", s):
            on = v != "5"
        if power and (named or on and not rapid and re.search(r"[XYIJ]", s)):
            at, burnt = i, True
    return list(lines[:at + 1]) if burnt else list(lines)


class LaserOpsMixin:
    place_changes = 0                   # zero runs, alarms, cut connections since the program started
    # ------------------------------------------------------------ set-up
    def _init_laser_ops(self):
        self.device = DeviceProfile.load()
        self.user_origin = None
        self.last_position = None
        self.bed_z = None                 # fixed Z reference (machine Z of the bed), None = not set
        self._fire_confirmed = False
        self._point_confirmed = None
        self._job_meta = None
        self._frame_loop = False
        self._apply_device()

    def _apply_device(self):
        self._frame_loop = False            # another profile: no further round with the lines of the old one
        if self.device.air_replaced:        # said once the window stands; stored then, so it is said only once
            QTimer.singleShot(0, self, lambda dev=self.device: self.tell_air_replaced(dev))
        d = self.device
        self.doc.width, self.doc.height = d.width, d.height
        if hasattr(self, "laser"):
            self.laser.profile.setText(f"Profil: {d.name}  ({d.width:g} × {d.height:g} mm)")
            self.laser.optimize.blockSignals(True)
            self.laser.optimize.setChecked(d.optimize.enabled)
            self.laser.optimize.blockSignals(False)
            self.act_optimize.setChecked(d.optimize.enabled)
            self.move.b_fire.setEnabled(d.fire_button)
            # focus by hand (setup wizard): nothing offers a Z move, a probe or "Z automatic"
            cfg = getattr(d, "focus_setup", {}) or {}
            no_z = bool(getattr(d, "no_z_axis", False) or (cfg and not d.enable_z))
            mat = self.laser.material
            if cfg and getattr(self, "_focus_applied", None) != (id(d), cfg):
                from ..core.material import profile_focus
                self._focus_applied = (id(d), dict(cfg))
                self.probe_confirmed = profile_focus(d, self.rules.focus) is not None
                mat.probe.setChecked(False)
                mat.zauto.setChecked(False)
                mat.zmode.setCurrentIndex(mat.zmode.findData("probe" if self.probe_confirmed else "fixed"))
                mat.zmode.setEnabled(False)
            elif not cfg:
                mat.zmode.setEnabled(True)
                self._focus_applied = None
            for b in (getattr(self.move, "b_zup", None), getattr(self.move, "b_zdown", None)):
                if b is not None:
                    b.setVisible(not no_z)
            za = getattr(getattr(self.laser, "material", None), "zauto", None)
            if za is not None:
                manual = bool(cfg and cfg.get("method") not in ("probe", "fixed"))
                if (no_z or manual) and za.isChecked():
                    za.setChecked(False)
                za.setEnabled(not no_z and not manual)
                mat.b_bed.setVisible(not no_z and not manual and mat.zmode.currentData() == "fixed")
        self._link_design_units()
        if hasattr(self, "canvas"):
            self.canvas.set_origin_markers(self._to_ws(self.user_origin), self._machine_origin_xy())
            self.canvas.refresh_page() if hasattr(self.canvas, "refresh_page") else None

    def tell_air_replaced(self, dev) -> None:
        """The file of this device held an air command that AxolBeam does not know, M7 took its place."""
        old, dev.air_replaced = dev.air_replaced, ""
        if not old:
            return
        old = "".join(c for c in old if c.isprintable() and c not in "<>&")[:40]     # text of a foreign file
        if dev is self.device:
            self.save_device_profile()
        self._warn(_txt("device.air_replaced.title"), _txt("device.air_replaced", name=dev.name, old=old))

    def _link_design_units(self):
        """Link Control and Design Units: the length unit of the Control Units (Device Settings) sets the design
        unit (mm / in) of the numeric bar."""
        from ..core.units import is_inch
        d = self.device
        nb = getattr(self, "numbar", None)
        if nb is None or not getattr(d, "link_units", False):
            return
        want = is_inch(getattr(d, "speed_units", "mm/min"))
        if nb.unit.isChecked() != want:
            (nb.unit if want else nb.unit_mm_btn).setChecked(True)

    def _machine_origin_xy(self):
        d = self.device
        return (d.width if d.origin in ("br", "tr") else 0.0, d.height if d.origin in ("tl", "tr") else 0.0)

    def _wire_laser_ops(self):
        l, m = self.laser, self.move
        self.canvas.no_go = lambda: self.device.no_go_zones
        l.frameHullRequested.connect(self.frame_hull)
        l.lastPositionRequested.connect(self.show_last_position)
        l.optimizationRequested.connect(self.optimization_settings)
        l.devicesRequested.connect(self.device_settings)
        l.optimize.toggled.connect(self._optimize_toggled)
        l.start_from.currentIndexChanged.connect(self._update_job_marker)
        l.origin_group.buttonClicked.connect(self._update_job_marker)
        m.setOriginRequested.connect(self.set_user_origin)
        m.clearOriginRequested.connect(self.clear_user_origin)
        m.setFinishRequested.connect(self.set_finish_position)
        m.fireChanged.connect(self.fire)
        m.overrideChanged.connect(self.set_override)
        m.continuousJog.connect(self.continuous_jog)
        m.homeRequested.connect(lambda: self.home_head())
        self.canvas.startPointClicked.connect(self.set_start_point)
        self.laser.material.bedRequested.connect(self.set_bed_reference)
        self.laser.material.zmode.currentIndexChanged.connect(lambda *_: self.invalidate_reference("Z-Bezug gewechselt"))
        self.canvas.set_origin_markers(None, self._machine_origin_xy())

    def _optimize_toggled(self, on):
        self.device.optimize.enabled = on
        self.device.save()

    # ------------------------------------------------------------ options
    def _to_ws(self, xy):
        """Machine coordinates -> work area coordinates (origin front left), the
        inverse of the device origin mirror / axis swap."""
        if xy is None:
            return None
        x, y = xy
        dev = self.device
        if dev.swap_xy:
            x, y = y, x
        if dev.origin in ("br", "tr"):
            x = dev.width - x
        if dev.origin in ("tl", "tr"):
            y = dev.height - y
        return x, y

    def _to_machine(self, xy):
        """Work area coordinates -> machine coordinates (see _to_ws)."""
        x, y = xy
        dev = self.device
        if dev.origin in ("br", "tr"):
            x = dev.width - x
        if dev.origin in ("tl", "tr"):
            y = dev.height - y
        if dev.swap_xy:
            x, y = y, x
        return x, y

    def _head_xy(self):
        d = self._drv()
        if d:                       # connected: the last report counts, an older position never stands in for it
            pos = d.status.mpos
            return (float(pos[0]), float(pos[1])) if pos else None
        return self.last_position

    _place = None               # (connection, head) that a start or a frame from "Aktuelle Position" is reckoned from

    def _stands(self, d) -> bool:
        """The head stands for sure: nothing on its way or under way, and two reports since the last order was answered
        (GRBL can say "Idle" once more before it begins). An alarm stands as well: what it means for a start is asked
        elsewhere."""
        st, seq = d.status, getattr(d, "_status_seq", 0)
        if d.busy or getattr(d, "homing_active", False) is True or getattr(d, "drive_unseen", False) is True \
                or any(o[0] is d for o in list(self._bg_orders)) or (st.state or "").startswith(("Jog", "Run", "Home", "Hold")):
            return False
        last = getattr(self, "_bg_answered", None)
        seen = [last[1]] if last and last[0] is d and last[1] is not None else []
        jog = getattr(d, "_jog_seq", -1)
        return all(seq >= n + 2 for n in seen + ([jog] if jog >= 0 else []))

    def _reports_stand(self, d) -> bool:
        """Only the reports are missing (a start that goes on by itself right after a measurement): asked for now. Each
        comes at once or not at all, and one that says "Jog" ends it. Never over the Pi: the way there takes its time,
        and the window would answer no STOP until then."""
        if getattr(d, "remote", False) is True:
            return False
        try:
            for _ in range(2):
                if d.busy or getattr(d, "homing_active", False) is True or any(o[0] is d for o in list(self._bg_orders)):
                    return False
                if not (d.query_status(0.3).state or "").startswith(("Idle", "Check", "Alarm")):
                    return False
        except GrblError:
            return False
        return self._stands(d)

    def _take_place(self, d, title: str) -> bool:
        """Before the lines are reckoned. A job from "Aktuelle Position" taken during a move would burn in the wrong
        place; and while they are reckoned the window answers no STOP, so nothing may move then in any case."""
        self._place = None
        here = self.laser.start_from.currentData() == "current" and not getattr(self, "_start_pos_fixed", None)
        why = ""
        if here and getattr(d, "remote", False) is True:
            why = _txt("start.current_pi")          # the service there would have to compare the place, and does not
        elif not self._stands(d) and not self._reports_stand(d):
            why = _txt("start.moving")
        if why:                                     # no window: it would lie over the STOP of the drive
            self.console.write(f"{title}: {why}", "error")
            self.status_state.setText(why)
            return False
        pos = self._head_xy() if here else None
        if pos is not None:                 # unknown: _generate() says so
            self._place = d, pos
        return True

    @staticmethod
    def _at_place(place) -> bool:
        """Is the head still where the lines begin? By the last report."""
        d, xy = place
        st = d.status
        return (st.state or "").startswith(("Idle", "Check")) and bool(st.mpos) and math.dist(xy, st.mpos[:2]) <= 0.02

    def _look_at_place(self, d, place) -> None:
        """Before a start that measures first, in its thread: the measuring moves the head away, so now or never."""
        if place is None:
            return
        d.query_status(2.0)
        if place[0] is not d or not self._at_place(place):
            raise GrblError(_txt("start.xy_moved"))

    def _burn_doc(self):
        """The document that Start burns: a test pattern while one runs (run_test_doc), else the open project."""
        return getattr(self, "_doc_override", None) or self.doc

    def _focus(self):
        mat = self.laser.material
        if not mat.zauto.isChecked():
            return None
        if mat.zmode.currentData() == "fixed":
            f = self.rules.focus
            return FixedFocus(f.lift, f.focus_offset, f.needle_margin, f.cut_factor,
                              bed_z=self.bed_z or 0.0, thickness=self._burn_doc().thickness)
        from ..core.material import profile_focus
        return profile_focus(self.device, self.rules.focus)

    def _options(self, ignore_oob: bool = False) -> GcodeOptions:
        sel = self.canvas.selected_shapes()
        test_doc = getattr(self, "_doc_override", None) is not None     # a test pattern: the selection is not in it
        # nothing marked is an empty set, never None: None means everything
        only = {s.id for s in sel} if (self.laser.only_selected.isChecked() and not test_doc) else None
        self.device.optimize.enabled = self.laser.optimize.isChecked()
        self.device.optimize.remove_overlaps = self.laser.remove_overlaps.isChecked()   # one switch, shown in three places
        device = self.device
        if test_doc and getattr(self._doc_override, "scan_speeds", None):
            from ..core.setup_wizard import device_for_scan_test
            device = device_for_scan_test(device)
        return GcodeOptions(max_power_cap=self.laser.cap.value(),
                            return_to_origin=self.laser.return_origin.isChecked(),
                            remove_overlaps=self.laser.remove_overlaps.isChecked(),
                            rules=self.rules,
                            focus=self._focus(),
                            selection_only=only,
                            device=device,
                            # a pattern whose place was driven to with the arrows lies exactly there
                            start_from="absolute" if test_doc and getattr(self._doc_override, "placed", False)
                            else self.laser.start_from.currentData(),
                            job_origin=self.laser.job_origin(),
                            user_origin=self._to_ws(self.user_origin),


                            current_pos=self._to_ws(getattr(self, "_start_pos_fixed", None)
                                                    or (self._place[1] if self._place else self._head_xy())),
                            selection_origin=self.laser.sel_origin.isChecked() and not test_doc,
                            ignore_out_of_bounds=ignore_oob,
                            # lines run with dynamic power (M4) like the original; constant power only per layer switch
                            free_machine_y=_rotary_on_a(getattr(self, "rotary", None)),
                            kinematics=self.device.kinematics())

    def _start_selection(self):
        """What "Nur Auswahl" stands for right now: the switches and, where one of them is on, what is marked."""
        if getattr(self, "_doc_override", None) is not None:
            return None                              # a test pattern: neither counts
        on = self.laser.only_selected.isChecked(), self.laser.sel_origin.isChecked()
        return on + (self.canvas.marked_ids() if any(on) else None,)

    def _selection_changed_since_start(self) -> bool:
        """The start belongs to what was marked when it was pressed: anything else ends it, and it is said."""
        if self._start_selection() == self._start_sel:
            return False
        from .texts import t as _tx
        self._warn("Start", _tx("start.selection_changed"))
        return True

    def _nothing_marked(self, title: str) -> bool:
        ""
        if self._options().selection_only != set():
            return False
        from .texts import t as _tx
        self._warn(title, _tx("job.nothing_marked"))
        return True

    def _generate(self, ask_oob: bool = True, what: str = "", *, align_marks=False):
        if not commit_typing():                         # a number that is still being typed counts
            return None
        if self._nothing_marked(what or "Start"):
            return None
        lib = getattr(self, "matlib", None)
        if lib is not None:                       # linked layers always burn the library values
            changed = lib.refresh_links(self.doc.layers.values())
            gone = getattr(lib, "unlinked", [])
            if (changed or gone) and hasattr(self, "layers"):
                self.layers.refresh()
            if gone:
                self._warn("Material Library", "Von Hand geänderte Ebene(n) " + ", ".join(gone) +
                           ": Verknüpfung mit der Materialbibliothek gelöst, es gelten deine Werte.")
        opts = self._options()
        P = getattr(self, "prefs", None)
        if P:
            opts.tol = float(P.get("curve_tol", opts.tol))
            if P.get("ignore_oob"):
                opts.ignore_out_of_bounds = True
        if align_marks:
            from ..core import workpiece
            try:
                opts.registered_offset = workpiece.drawing_offset(self.doc, opts)
            except workpiece.RegistrationError as exc:
                self._warn(what, _txt(str(exc)))
                return None
            opts.start_from, opts.current_pos = "absolute", None
            opts.ignore_out_of_bounds = False
        if opts.start_from == "user" and self.user_origin is None:
            self._warn("Start von", "Es ist kein Benutzer-Nullpunkt gesetzt (Bewegen-Feld: Nullpunkt setzen).")
            return None
        if opts.start_from == "current" and opts.current_pos is None:
            from .texts import t as _tx
            self._warn("Start von", _tx("start.no_position"))
            return None
        if opts.start_from != "absolute" and getattr(self, "print_cut", {}).get("xform"):
            self._warn("Print and Cut", "Print and Cut braucht Start From: Absolute Coords "
                                        "(die Ausrichtung gilt für die Maschinenkoordinaten).")
            return None
        try:
            return generate(self._job_doc(), opts)
        except OutOfBounds as e:
            if align_marks:
                self._warn(what, str(e))
                return None
            if not self.device.out_of_bounds_warning or not ask_oob:
                opts.ignore_out_of_bounds = True
                try:
                    return generate(self._job_doc(), opts)
                except OutOfBounds as e2:      # e.g. only a lead-in, kerf or overscan leaves the bed
                    self._warn("Außerhalb des Arbeitsbereichs", str(e2))
                    return None
            msg = self._overhang_message(opts, e)
            if _no_prompts():
                self.console.write(f"{what}: {msg}" if what else msg, "error")
                self.status_state.setText(msg.splitlines()[0])
                return None
            box = QMessageBox(QMessageBox.Warning, "Außerhalb des Arbeitsbereichs",
                              f"{msg}\n\nAbbrechen oder nur die Formen im Arbeitsbereich "
                              f"{'rahmen' if what == 'Frame' else 'ausgeben'}?", parent=self)
            b_ign = box.addButton("Ignore out-of-bounds shapes", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is b_ign:
                opts.ignore_out_of_bounds = True
                try:
                    return generate(self._job_doc(), opts)
                except OutOfBounds as e2:
                    self._warn("Außerhalb des Arbeitsbereichs", str(e2))
        return None

    def _overhang_message(self, opts, e) -> str:
        """"Auftrag passt nicht ins Bett: … mm über den Rand" plus the first point outside."""
        try:
            text = overhang_text(job_overhang(self._job_doc(), opts))
        except Exception:  # noqa: BLE001 - the plain message still says enough
            text = ""
        return f"{text}\n{e}" if text else str(e)

    def _warn(self, title, text):
        self.console.write(f"{title}: {text}", "error")
        self.status_state.setText(text)
        if not _no_prompts():
            QMessageBox.warning(self, title, text)

    def _update_job_marker(self, *_):
        sf = self.laser.start_from.currentData()
        target = self._to_ws(self.user_origin if sf == "user" else (self._head_xy() if sf == "current" else None))
        self.canvas.set_origin_markers(target, self._machine_origin_xy())

    # ----------------------------------------------------- checks (9.14)
    def job_problems(self, r) -> list[str]:
        """Problems that block the start (empty list = ok)."""
        out = []
        if r is None or r.cut_length <= 0:
            out.append("Nichts auszugeben: keine sichtbare Ebene mit Output enthält Formen.")
        return out

    def job_warnings(self) -> list[str]:
        out = []
        for l in self._burn_doc().used_layers():
            if not l.output:
                continue
            if l.max_power <= 0:
                out.append(f"{l.label}: Leistung 0 %")
        return out                  # speed 0, open shapes and the power limit: the generator says it

    def _hints_ok(self, hints: list[str]) -> bool:
        """Things that do not stop the job but may surprise. Each is asked once per project; False = cancelled."""
        for h in hints:
            self.console.write(h, "error")
        seen = self.doc.__dict__.setdefault("_hints_seen", set())
        new = [h for h in dict.fromkeys(hints) if h not in seen]
        if not new or _no_prompts():
            return True
        from .job_check_ui import JobCheckDialog
        if not JobCheckDialog(self, hints=new).exec():
            return False
        seen.update(new)
        return True

    def _refuse(self, what: str, messages: list[str], res=None) -> None:
        """The job cannot start: every line in the console, in the window one point per kind of problem."""
        if res is None or res.messages() != list(messages) or _no_prompts():
            self._warn(what, "\n".join(messages))
            return
        self.console.write(f"{what}: " + "\n".join(messages), "error")
        self.status_state.setText(messages[0])
        from .job_check_ui import JobCheckDialog
        JobCheckDialog(self, result=res).exec()

    # ----------------------------------------------------- no-go zones
    def _zone_list(self) -> list:
        """The active zones in the coordinates of the job: [name, x0, y0, x1, y1, may pass]."""
        out = []
        for z in self.device.no_go_zones:
            if not z.get("on", True) or z["w"] <= 0 or z["h"] <= 0:
                continue
            a = self._to_machine((z["x"], z["y"]))
            b = self._to_machine((z["x"] + z["w"], z["y"] + z["h"]))
            out.append([z.get("name") or "?", min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]),
                        bool(z.get("pass"))])
        return out

    def _zone_check(self, lines, fresh: bool = False):
        """fresh: ask the controller for the position now (the last word before a start), else the last report."""
        zones = self._zone_list()
        if not zones:
            return None
        from ..core.jobcheck import zone_problems
        d = self._drv()
        if fresh and d is not None:
            self._standing(d)
        st = d.status if d is not None else None
        pos = st.mpos if st is not None else None
        raw = getattr(st, "machine", None) if st is not None else None
        off = (raw[0] - pos[0], raw[1] - pos[1]) if raw and pos else (0.0, 0.0)
        return zone_problems(lines, zones, start=pos, offset=off)

    @staticmethod
    def _standing(d) -> None:
        """Where the head is while it still drives is not where the job starts: a report with "Idle", or no start.
        One second at most, the window may be waiting for it."""
        from ..grbl.driver import NO_ANSWER, START_WAIT
        end = time.monotonic() + START_WAIT
        kw = {"spare": 0.3} if getattr(d, "remote", False) is True else {}      # for the way to the Pi and back
        while True:
            try:
                st = d.query_status(max(0.05, end - time.monotonic()), **kw)
            except GrblError:
                raise GrblError(NO_ANSWER) from None
            if st.state == "Idle" and st.mpos is not None:
                return
            if time.monotonic() > end:
                raise GrblError("Der Kopf fährt noch. Starte den Auftrag, sobald er steht.")
            time.sleep(0.05)

    def _zones_refuse(self, what: str, lines) -> bool:
        res = self._zone_check(lines)
        if res is None or res.ok:
            return False
        self._refuse(what, res.messages(), res)
        return True

    def _lines_steps(self, lines, st):
        """_lines_guard for the check before a start: the same look, but it can pause. st: where the head stands."""
        zones = self._zone_list()
        if not zones:
            return
        from ..core.jobcheck import zone_steps
        raw = getattr(st, "machine", None)
        off = (raw[0] - st.mpos[0], raw[1] - st.mpos[1]) if raw else (0.0, 0.0)
        res = yield from zone_steps(lines, zones, st.mpos, off)
        if not res.ok:
            self._zones_hit = res
            raise GrblError(res.messages()[0])

    def _lines_guard(self, lines) -> None:
        """Asked by the driver for the lines of EVERY job (also macros, test patterns, resume, camera marks)."""
        res = self._zone_check(lines, fresh=True)
        if res is not None and not res.ok:
            raise GrblError(res.messages()[0])

    def save_device_profile(self):
        """The working copy and the entry in the list of devices."""
        self._frame_loop = False
        self.device.save()
        try:
            from ..core import devices as D
            D.save(self.device)
        except Exception as e:  # noqa: BLE001 - the working copy holds it
            self.console.write(f"Geräteliste nicht gespeichert: {e}", "error")

    def zones_dialog(self):
        from .zones_ui import ZonesDialog
        dlg = ZonesDialog(self)
        if _no_prompts():
            return dlg
        dlg.exec()
        return dlg

    def _alarm_blocks(self, what: str) -> bool:
        d = self._drv()
        if not d:
            return False
        st = d.status.state or ""
        if st.startswith(("Alarm", "Door")) and not d.busy:
            try:                                   # the last report may be old (e.g. right after $X)
                st = d.query_status(0.5).state or st
            except Exception:  # noqa: BLE001
                pass
        if st.startswith(("Alarm", "Door")):
            self._warn(what, f"Steuerung meldet {st or 'Alarm'}. Erst Home oder $X (Entsperren).")
            return True
        return False

    # ------------------------------------------------------------- start
    def preview(self):
        r = self._generate()
        if not r:
            return
        extra = f"  ·  {r.removed_overlap:.0f} mm doppelte Linien weggelassen" if r.removed_overlap > 0.5 else ""
        from .preview import PreviewDialog
        dlg = PreviewDialog(r.lines, self.device.width, self.device.height, kin=self.device.kinematics(),
                            title="Preview" + extra, parent=self, s_max=self._out_s_max(),
                            can_start=self._drv() is not None and getattr(self, "_doc_override", None) is None)
        seen = job_signature(r.lines)                  # the move number counts in these lines only
        if getattr(self, "_doc_override", None) is None:
            dlg.startHere.connect(lambda k: (dlg.accept(), self.start_job(from_move=k, seen=seen)))
        self._preview_dlg = dlg
        if not _no_prompts():
            dlg.exec()

    def save_gcode(self):
        from PySide6.QtWidgets import QFileDialog
        r = self._generate()
        if not r:
            return
        p, _ = QFileDialog.getSaveFileName(self, _txt("filedlg.save_gcode"), self.settings.value("lastdir", ""),
                                           "G-Code (*.gc *.gcode *.nc)")
        if p:
            from ..core.fileio import write_text
            out = self._rotary_out(r.lines) if hasattr(self, "_rotary_out") else r.lines
            write_text(p, "\n".join(out) + "\n")
            self.status_state.setText(_txt("gcode.saved", time=duration(r.seconds)))
            if hasattr(self, "_vartext_after_output"):      # Variable Text: Auto-Advance on Save GCode
                self._vartext_after_output()

    def save_ruida(self):
        """File > Als Ruida-Datei speichern (ungetestet): .rd for the SD/USB of a Ruida controller. No device, no network."""
        from PySide6.QtWidgets import QFileDialog, QInputDialog
        from ..core import ruida
        if self._nothing_marked("Ruida"):
            return
        if not _no_prompts():
            if QMessageBox.warning(self, "Ruida-Datei (ungetestet)", ruida.WARNING_DE,
                                   QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
                return
        key = int(self.settings.value("ruida_key", ruida.DEFAULT_KEY))
        if not _no_prompts():
            names = list(ruida.KNOWN_KEYS)
            cur = next((i for i, n in enumerate(names) if ruida.KNOWN_KEYS[n] == key), 0)
            name, ok = QInputDialog.getItem(self, "Ruida-Schlüssel", "Steuerung (bestimmt das Schlüsselbyte):",
                                            names, cur, False)
            if not ok:
                return
            key = ruida.KNOWN_KEYS[name]
            self.settings.setValue("ruida_key", key)
        job = ruida.job_from_document(self._job_doc(), self.device, key=key,
                                      selection_only=self._options().selection_only)
        if not job.layers:
            self._warn("Ruida", "Keine Wege zum Ausgeben.")
            return
        p, _ = QFileDialog.getSaveFileName(self, "Als Ruida-Datei speichern", self.settings.value("lastdir", ""),
                                           "Ruida (*.rd)")
        if p:
            ruida.write_rd(p, job)
            self.status_state.setText("Ruida-Datei gespeichert (ungetestet). " + "; ".join(job.warnings))

    def _checklist_ok(self) -> bool:
        if not self.device.job_checklist or _no_prompts():
            return True
        from .device_dialogs import ChecklistDialog
        return bool(ChecklistDialog(self.device.job_checklist_items, self).exec())

    def _ask_probe_position(self, from_move, seen=None) -> bool:
        """"Jetzt messen" at the start: the common window with the arrows and its own STOP first, the head is moved over
        the spot there. True = this start is through: cancelled, or gone on from here. A job is reckoned anew, the head
        may stand elsewhere now; a test pattern goes on right away."""
        from . import burn_place
        from .head_pad import ProbeAskDialog
        drawing, before, ask = self.drawing_key(), burn_place.ground(self, self.drv_now()), not _no_prompts()
        if ask:
            if not ProbeAskDialog(self, self.activeModalOrSelf()).exec():
                self.status_state.setText(_txt("start.probe.cancelled"))
                return True
            if not burn_place.holds(before, self, self.drv_now()):      # a STOP, a zero run in between
                self._warn("Start", _txt("start.probe.place_gone"))
                return True
        self._probe_positioned = True
        if getattr(self, "_doc_override", None) is not None:
            return False
        try:
            if self.drawing_key() != drawing:         # what was asked and answered belonged to another drawing
                self._warn("Start", _txt("start.drawing_changed"))      # the user starts anew, with every question
            else:
                self._start_job(self.drv_now(), from_move, seen)
        finally:
            self._probe_positioned = False      # used or not: a later start asks for everything again
        return True

    def _ask_thickness(self) -> str:
        """What the window before the start (start_prep.py) said about the thickness: "probe" = measure the surface
        with the Z probe before this start, else "ok"."""
        if getattr(self, "_prep", {}).pop("thick_probe", False):
            return "probe"                     # chosen in the one window before the start (start_prep.py)
        return "ok"

    def _ask_start_prep(self, from_move=None) -> bool:
        """Ask the open questions together, even when only one remains. False means cancelled."""
        fresh = not getattr(self, "_probe_positioned", False) and getattr(self, "_marks_burnt", None) is None
        if not fresh:
            return True                        # second pass ("Hier messen", marks checked): answers are kept
        self._prep = {}
        if _no_prompts():
            return True
        from . import start_prep
        need = start_prep.needed(self, from_move)
        if self._has_saved_marks():   # Already answered: start without alignment or new crosses.
            need["marks"] = False
        if not any(need.values()):
            return True
        # one window for the answers and "Start" where the check is; the simulator and the AxolBeam-Pi as before
        marks = not self._has_saved_marks() and from_move is None and getattr(self, "_doc_override", None) is None \
            and not (hasattr(self, "_rotary_out") and _rotary_on_a(getattr(self, "rotary", None))) \
            and (getattr(self, "prefs", {}) or {}).get("marks_answer", "ask") == "yes"
        res = start_prep.ask(self, need, True, marks) if SC.wanted(self, self._drv()) else start_prep.ask(self, need)
        if res is None:
            return False
        self._prep["look_said"] = True         # what start_prep.py says: a picture only to look at, no alignment
        doc = self.doc
        if "thickness" in res:
            doc._thickness_asked = bool(res.get("material_quiet"))
            if res["thick_probe"]:
                self._prep["thick_probe"] = True
            elif self._burn_doc() is not doc:
                self._burn_doc().thickness = res["thickness"]        # a test pattern: the project stays as it is
            else:
                doc.material = res["material"]
                doc.thickness_set = True
                self.laser.material.thickness.setValue(res["thickness"])
                self._material_changed()        # also when the field stood there already and the project did not
                self._prepare_new_material(res)
        if "focus" in res:
            self._prep["focus"] = res["focus"]
            if res["focus"] == _SL.FOCUS_PROBE and not self.laser.material.zauto.isChecked():
                self._prep["thick_probe"] = True        # nothing asks for the focus then, the height is measured all the same
        if res.get("z_word"):
            z_height.of(self).confirm()                 # after the thickness was taken over; not possible: _height_open() says so
        if "marks" in res:
            self._prep["marks"] = res["marks"]
            self._prep["marks_own"] = bool(res["marks"])    # yes = three, driven to by hand; for this start only
        return True

    def _height_open(self, asked: str) -> bool:
        """Right before the lines are reckoned: does the height count, or is it measured first? True: no start."""
        from . import start_prep
        if _no_prompts() or asked == "probe" or getattr(self, "_probe_positioned", False) \
                or getattr(self, "_prep", {}).get("focus") == _SL.FOCUS_PROBE or not start_prep.height_open(self):
            return False
        self._marks_burnt = None
        self._warn("Start", z_height.of(self).question(self.device))
        return True

    def _prepare_new_material(self, res: dict) -> None:
        """Calculate the mark settings on copies. A cancelled check must not create library entries."""
        if not res.get("material_new") or getattr(self, "matlib", None) is None:
            return
        from ..core.material import resolve
        from . import start_library as SL
        dev = getattr(self.device, "name", "") or ""
        pending = SL.MaterialLibrary()
        rows = []
        for layer in self.doc.used_layers():
            if layer.output and not layer.is_tool:
                eff = resolve(layer, res["thickness"], self.rules)[0]
                eff.auto_values = False
                msg = SL.apply_choice(pending, SL.Row(eff, None, "new"), SL.SAVE,
                                      res["material"], res["thickness"], dev)
                rows.append((layer, eff, msg))
        self._prep["new_material"] = (self.doc, self.matlib, pending, rows)

    def _store_new_material(self) -> None:
        """Called only after the driver accepted the checked start, never between check and dispatch."""
        item = getattr(self, "_prep", {}).pop("new_material", None)
        if item is None:
            return
        doc, lib, pending, rows = item
        if doc is not self.doc or lib is not self.matlib:
            return
        for entry in pending.entries:
            lib.add(entry)
        for layer, eff, msg in rows:
            layer.max_power, layer.speed, layer.passes = eff.max_power, eff.speed, eff.passes
            layer.auto_values, layer.estimated = False, eff.estimated
            self.console.write(msg, "info")
        if lib.path:
            try:
                lib.save()
            except Exception as e:  # noqa: BLE001 - a library error must not abort a running job
                self.console.write(_txt("start.library_failed", why=str(e)), "error")
        self.layers.refresh()
        self.layers.changed.emit()

    def _ask_start_values(self) -> bool:
        """Start only: per used layer offer the Material Library values (see start_library.py). False = cancelled."""
        if getattr(self, "_prep", {}).get("new_material") or _no_prompts() or self._burn_doc() is not self.doc:
            return True
        from . import start_library as SL
        doc, lib = self.doc, getattr(self, "matlib", None)
        material = getattr(doc, "material", "") or ""
        if lib is None or not material:
            return True
        if str(self.settings.value("start_lib_ask", "true")).lower() in ("false", "0"):
            return True
        dev = getattr(self.device, "name", "") or ""
        asked = doc.__dict__.setdefault("_start_lib_asked", set())
        layers = [l for l in doc.used_layers() if l.output]
        rows = SL.plan_rows(lib, layers, material, doc.thickness, dev, asked)
        if not rows:
            return True
        res = SL.ask_start_values(self, rows, material, doc.thickness)
        if res is None:
            return False
        choices, nomore = res
        if nomore:
            self.settings.setValue("start_lib_ask", "false")
        done = False
        for r in rows:
            msg = SL.apply_choice(lib, r, choices.get(r.layer.index, SL.KEEP), material, doc.thickness, dev)
            if msg:
                self.console.write(msg, "info")
                done = True
        SL.mark_asked(asked, layers, material, doc.thickness, dev)
        if done:
            if lib.modified and lib.path:
                try:
                    lib.save()
                except Exception as e:  # noqa: BLE001 - the job may still start
                    self.console.write(f"Bibliothek nicht gespeichert: {e}", "error")
            if hasattr(self, "layers"):
                self.layers.refresh()
        return True

    def start_job(self, from_move: int | None = None, seen: int | None = None):
        """from_move: start at this move of the preview ("Hier starten"); seen = job_signature of the lines the
        preview showed, so that the number is never used on another job.

        One start at a time: while a job runs or another start still asks its questions, nothing opens (A2)."""
        if not commit_typing():                         # no valid number in a field: it says so there
            return
        d = self._drv()
        if not d:
            return
        if self._start_refused(d) or self.arranging_refuses():
            return
        self._starting = True
        self.sync_start()
        try:
            if self._has_saved_marks() and not getattr(self, "_marks_burnt", None):
                if self._resume_wiz is not None and self._resume_wiz.isVisible():
                    self._resume_wiz.raise_()
                    return
                key = self.drawing_key()
                align = self._ask_alignment()
                if align is None or d is not self._drv() or key != self.drawing_key() or d.busy:
                    return
                if align:
                    if from_move is not None:
                        self._warn(_txt("alignment.title"), _txt("alignment.start_here"))
                        return
                    return self._align_job(d)
            self._start_job(d, from_move, seen)
        finally:
            held, self._start_held = self._start_held, None
            if held is not None:                    # the start ended before its check
                held.close()
                held.deleteLater()
            self._starting = False
            self._place = None
            self.sync_start()

    _aux_ending = None          # switches the extraction off after a start that did not come (start_check.py)
    _start_held = None          # the window with the answers, open until the check takes its place (start_prep.py)
    _zones_hit = None           # what that check found in the no-go zones
    _start_window = None        # the last window before the beam (start_check.py), open right now

    def _start_open(self) -> bool:
        """A start still asks: its windows, or the camera on the marks just burnt.
        The start that follows that check itself carries _marks_burnt."""
        marks = getattr(self, "_marks_checking", None) or getattr(self, "_marks_phase", None)
        return (bool(getattr(self, "_starting", False))
                or marks is not None and not getattr(self, "_marks_burnt", None)
                and marks.get("drv", self.bridge.drv) is self.bridge.drv)

    def _start_refused(self, d) -> bool:
        """The very first question of whatever starts, before it touches a control, a timer or a rule: the job that runs
        would get it (the power back at 100 % in the middle of a cut)."""
        if self._start_open() or d.busy:
            self.status_state.setText(_txt("start.running"))
            return True
        if SC.ending(self):
            self.status_state.setText(_txt("start.aux_running"))
            return True
        return False

    def _aux_refuses(self, beam: bool) -> bool:
        """For a frame, a pattern or a file: they bring no rules of their own, so the extraction of the job before has
        to be off first. Its rule could not get through while they drive, and dropped it would never come. Said
        without a window: the head may move, and STOP stays in reach."""
        aux = getattr(self, "aux", None)
        if aux is None or not (aux.busy() or beam and aux._pending):
            return False
        self.console.write(_txt("start.aux_running"), "error")
        self.status_state.setText(_txt("start.aux_running"))
        return True

    def sync_start(self) -> None:
        """Start is grey at once while a start asks or a job runs. STOP is never touched here."""
        from .head_pad import kept_back
        d = self.bridge.drv
        self.stop_bar.file_windows(self.stop_bar.busy())
        self.laser.btn_start.setEnabled(bool(d is not None and d.connected and not d.busy
                                             and not self._start_open() and not kept_back(d)
                                             and not getattr(self, "_pi_locked", False)
                                             and not (hasattr(d, "connection_issue") and d.connection_issue())))
        self.act_cap.setEnabled(not (d is not None and d.busy))     # its window would lie over the STOP

    def _start_job(self, d, from_move: int | None, seen: int | None):
        why = self.search_blocks(d)
        if why:
            self.status_state.setText(why)
            return
        if getattr(self, "_probe_start", False):    # another start measures the surface and burns after it
            from .texts import t as _tx
            self.status_state.setText(_tx("start.probing"))
            return
        self._job_is_rest = False
        if self._alarm_blocks("Start") or self._beam_blocks("Start"):
            return
        if not getattr(self, "_probe_positioned", False):
            self._start_sel = self._start_selection()
        elif self._selection_changed_since_start():      # marked or unmarked while "Hier messen" stood open
            return
        if hasattr(self, "_rotary_a_blocks") and self._rotary_a_blocks(d, "Start"):
            return
        self._drop_foreign_reference()             # before the window: it asks for the focus only without one
        if not self._ask_start_prep(from_move):
            return
        self._drop_foreign_reference()             # and after it: another thickness may have been chosen there
        asked = self._ask_thickness()
        if self._height_open(asked):
            return
        if not self._ask_start_values():
            return
        if not self._take_place(d, "Start"):
            return
        self._gen_pos = getattr(self, "_start_pos_fixed", None) or (self._place[1] if self._place else self._head_xy())
        r = self._generate()
        if not r:
            return
        made = SC.made_of(self)
        self._gen_sig = job_signature(r.lines)
        if from_move is not None and seen is not None and seen != self._gen_sig:
            # other passes, values or drawing since the preview: the same number is another place, a cut could be
            # burnt twice or left out
            from .texts import t as _tx
            self._warn("Start", _tx("start.here_changed"))
            return
        want = getattr(self, "_marks_sig", None)
        if want is not None and want != self._gen_sig:
            # the drawing or a setting changed between the marks and the job: the checked marks no longer belong
            # to this job. A new start, with new marks.
            from .texts import t as _tx
            self._marks_burnt = None
            self._warn("Start", _tx("marks.job_changed"))
            return
        problems = self.job_problems(r)
        if problems:
            self._warn("Start", "\n".join(problems))
            return
        if not self._hints_ok(r.warnings + self.job_warnings()):
            return
        if not self._checklist_ok():
            return
        lines = r.lines if from_move is None else start_here(r.lines, from_move)
        rotary = hasattr(self, "_rotary_out") and _rotary_on_a(getattr(self, "rotary", None))
        if hasattr(self, "_rotary_out"):          # rotary on the A axis: Y moves go out as A
            lines = self._rotary_out(lines)
        marks = None
        prefix = 0
        mat = self.laser.material
        needs_z = mat.zauto.isChecked()
        if getattr(self, "_doc_override", None) is None and (
                own_z(self.device) or not needs_z and absolute_z(_to_last_burn(lines))):
            # every start burns at the height that was measured or confirmed for it. A Z of its own on the way there,
            # from the settings or the own commands of the device, would leave it again: refused before the measuring
            self._marks_burnt = None
            self._warn("Start", _txt("start.z_fixed"))
            return
        fixed = mat.zmode.currentData() == "fixed"
        z_now = None                              # fixed Z: the height from which the approach is reckoned
        probe = (mat.probe.isChecked() or asked == "probe") and not fixed
        if getattr(self, "_probe_positioned", False) and not fixed:
            probe = True                          # second pass after "Hier messen"
        burnt = getattr(self, "_marks_burnt", None) is not None
        if burnt:
            probe = False                         # second part after the marks check: measured already
            if getattr(self, "_marks_ref", False) and self.z_reference is None and not fixed:


                from .texts import t as _tx
                self._marks_burnt = None
                self._warn("Start", _tx("marks.ref_gone"))
                return
        if needs_z and fixed:
            if self.bed_z is None:
                if getattr(self.device, "focus_setup", {}).get("method") == "fixed":
                    self._warn(_txt("guide.adjust"), _txt("guide.adjust_plate"))
                    return
                self._warn("Fester Z-Bezug fehlt", "Bett-Null ist nicht gesetzt oder ungültig (nach Homing, Alarm "
                           "oder Abbruch). Kopf auf das Bett fokussieren und „Bett-Null hier setzen“.")
                return
            pos = d.status.mpos                   # one look: the next report may come in between
            if not pos or len(pos) < 3:           # reckoned from 0 the head would drive into the work piece
                from .texts import t as _tx
                self._warn("Start", _tx("start.no_position"))
                return
            z_now = float(pos[2])
            focus = self._focus()
            if focus is None:
                self._warn("Start", _txt("manual.z_change"))
                return
            if getattr(self.device, "focus_setup", {}) and (
                    self.device.reverse_z or (getattr(self, "rotary", {}) or {}).get("enabled")):
                self._warn(_txt("guide.adjust"), _txt("guide.no_rotary" if not self.device.reverse_z else "guide.unsupported"))
                return
            approach = focus.approach(z_now)
            if approach and getattr(self.device, "focus_setup", {}) and not _no_prompts():
                from .head_pad import connection
                def place():
                    return (connection(self._drv()), getattr(self, "_stop_n", 0), self.bed_z,
                            self._burn_doc().thickness, tuple(d.status.mpos or ()), self.drawing_key(),
                            repr(self.rotary), id(self.device), repr(self.device.focus_setup))
                before = place()
                if QMessageBox.question(self, _txt("guide.adjust"), _txt("guide.focus_move",
                        z=round(focus.surface_z(), 3), mm=focus.thickness),
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
                if before != place() or d.busy or d.status.state != "Idle":
                    self._warn(_txt("guide.adjust"), _txt("start.changed"))
                    return
            prefix = len(approach)
            lines = approach + lines
        elif not burnt and _SL.focus_question_needed(self.device, needs_z, fixed, probe, self.z_reference):
            if _no_prompts():             # tests: the old safety question (probe or cancel)
                ans = QMessageBox.question(
                    self, "Referenzmessung fehlt",
                    "Es gibt noch keine gültige Referenzmessung der Plattenoberfläche.\n"
                    "Ohne Messung weiß AxolBeam nicht, wo der Fokus steht.\n\nJetzt antasten und danach starten?",
                    QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
                go_on, probe = (ans == QMessageBox.Yes), True
            elif getattr(self, "_probe_positioned", False):
                go_on, probe = True, True         # the head was just moved over the measuring spot
            else:
                go_on, probe = _SL.decide_focus(getattr(self, "_prep", {}).pop("focus", None) or _SL.ask_focus(self))
                if go_on and probe and self._ask_probe_position(from_move, seen):
                    return                        # continues when the user pressed "Hier messen"
            if not go_on:
                return
        if probe and not fixed and not getattr(self, "_probe_positioned", False) and not _no_prompts() \
                and self._ask_probe_position(from_move, seen):
            return                                # probing chosen in the thickness dialog: position first
        self._probe_positioned = False

        choice = False
        if burnt:
            marks = self._marks_burnt              # the crosses are burnt and were checked
            self._marks_burnt = None
        elif from_move is None and not rotary and not self._has_saved_marks() and hasattr(self, "marks_wanted"):
            choice = self.marks_wanted()
            if choice is None:
                self.status_state.setText(_txt("start.marks.cancelled"))
                return
        if choice and getattr(self.device, "focus_setup", {}):
            if self.device.focus_setup.get("method") == "pending":
                self._warn("Start", _txt("guide.review_needed"))
                return
            if probe:
                # The return home changes the work coordinates. Never carry mark positions across it.
                self._warn("Start", _txt("guide.first_measure"))
                return
            if not z_height.require_now(self, d):
                return
        if choice:
            marks, block = self.marks_block(lines)   # three crosses first: the workpiece can be put back
            if getattr(self, "_marks_cancelled", False):
                self._marks_cancelled = False
                from .texts import t as _tx
                self.status_state.setText(_tx("start.marks.cancelled"))
                return
            if probe and getattr(self, "_marks_by_hand", False):


                self._marks_by_hand = False
                if not self._probe_place_ok():
                    from .texts import t as _tx
                    self.status_state.setText(_tx("start.probe.cancelled"))
                    return
            if marks and block and hasattr(self, "marks_check_refused"):
                no = self.marks_check_refused(len(marks))
                if no:
                    self._warn("Start", no)
                    return
            if marks and block and hasattr(self, "marks_check_wanted") and self.marks_check_wanted():
                self._start_marks_phase(d, lines[:prefix], block, marks, from_move, probe, burn=lines, z_now=z_now,
                                        made=made)
                return                                # the job follows after the camera check
            lines = lines[:prefix] + block + lines[prefix:]
        if getattr(self, "_doc_override", None) is not None and (own_z(self.device) or not needs_z and absolute_z(lines)):
            from .pattern_place import height_word      # a pattern burns at the height the user confirmed: the last word,
            self._warn("Start", height_word(self.device))       # on the lines that go out (leaves_height asks earlier)
            return
        check = getattr(d, "check_job", None)     # AxolBeam-Pi: the same check as on the Pi (jobcheck)
        if callable(check):
            refused = check(lines)
            if refused:
                self._refuse("Start", refused, getattr(d, "last_check", None))
                return
        # with the check before a start only ahead of a measurement: that check looks at the zones itself, in pieces, and
        # a long job does not hold the window up twice
        if (probe or not SC.wanted(self, d)) and self._zones_refuse("Start", lines):
            return
        self._burn(d, lines, prefix, r, marks, from_move, needs_z, probe, z_now, made)

    def _burn(self, d, lines, prefix, r, marks, from_move, needs_z, probe, z_now, made):
        """The last question and the start. With the check before a start (start_check.py) the surface is measured
        first, and only then comes the question for the beam."""
        checked = SC.wanted(self, d)
        if probe and checked:
            self._probe_first(d, needs_z, lambda: self._burn(d, lines, prefix, r, marks, from_move, needs_z, False,
                                                             z_now, made))
            return
        what = _txt("start.ask.job", time=duration(r.seconds))
        if probe:
            what += "\n" + _txt("start.ask.probe", mm=num(self._burn_doc().thickness))
        if marks and hasattr(self, "marks_values_line"):
            what += "\n" + self.marks_values_line()
        what += "".join("\n" + x for x in burnt_lines(r, from_move))
        if self._selection_changed_since_start():
            return
        name = os.path.basename(getattr(self, "path", "") or "Unbenannt")
        # checkpoint for "continue after an abort" (resume_ui.py); the Z approach is not resumed
        held = self._ckpt_prepare(d, lines, prefix, r, marks, name) if hasattr(self, "_ckpt_prepare") else None
        yes = self._confirm_start(d, what, needs_z, probe, lines=lines, z=z_now, made=made, aux=True,
                                  prep=held.make if held is not None else None)
        if not yes or yes is True and self._selection_changed_since_start():
            if held is not None:
                held.drop()
            return
        self.laser.progress.setText(f"0 / {len(lines)}")
        self._job_meta = {"start": _dt.datetime.now(), "estimated": r.seconds, "cut_mm": r.cut_length,
                          "file": name, "logged": False,
                          "t0": time.monotonic(), **self._meta_before()}
        sync = self.device.transfer_mode == "synchronous"
        if yes is True:                           # else done before the check, nothing may wait or change after it
            self.move.adj_speed.setValue(100)
            self.move.adj_power.setValue(100)
            if hasattr(self, "aux_event"):
                self.aux_event("start")
        before = getattr(self, "_ckpt", None)
        prog = self._ckpt_begin(d, held) if held is not None else self.bridge.progress.emit
        if not probe:
            try:
                self._hand_over(d, yes, lines, z_now, on_progress=prog, synchronous=sync)
            except GrblError as e:
                if yes is not True and held is not None:
                    self._ckpt = before             # nothing ran: what was interrupted before can still be continued
                self._warn("Start", str(e))
                self._aux_off_again(d, yes)
                if yes is True and hasattr(self, "aux_event"):
                    self.aux_event("error")
            else:
                self._store_new_material()
            return

        thick = self._burn_doc().thickness

        place = self._place

        def go(d):
            self._look_at_place(d, place)
            self._probe_for(d, thick)
            d.start_job(lines, on_progress=prog, synchronous=sync)
        self._bg_probe_start(go)

    def _bg_probe_start(self, go) -> None:
        """Measure and burn as one start: until it has begun (or failed) no other start is prepared."""
        def ended(_err):
            self._probe_start = False
            if _err is None:
                self._store_new_material()
        self._probe_start = True
        if self._bg(go, "Antasten", done=ended) is False:
            self._probe_start = False

    def _probe_first(self, d, needs_z: bool, then) -> None:
        """Measure the surface as a step of its own. then() goes on in the window thread, only after a measurement
        that counts and without a STOP since: it checks and asks for the beam."""
        thick = self._burn_doc().thickness
        if not self._confirm_start(d, _txt("start.ask.probe_first", mm=num(thick)), needs_z, True, beam=False):
            return
        stop_n, place = getattr(self, "_stop_n", 0), self._place
        pattern = getattr(self, "_doc_override", None)      # a test pattern: what goes on is still that one

        def measure(d):
            self._look_at_place(d, place)
            self._probe_for(d, thick)

        def ended(err):
            self._probe_start = False
            if err is not None:
                return                              # said already (_bg)
            if self.z_reference is None or stop_n != getattr(self, "_stop_n", 0) or self._drv() is not d:
                self._warn("Start", _txt("probe.failed.stop"))
                return
            self._starting = True
            self.sync_start()
            before, self._doc_override = getattr(self, "_doc_override", None), pattern
            try:
                then()
            finally:
                self._doc_override = before
                self._starting = False
                self.sync_start()
        self._probe_start = True
        if self._bg(measure, "Antasten", done=ended) is False:
            self._probe_start = False

    def _ask_start(self, d, lines, what: str, beam: bool = True, z=None, aux: bool = False, made=None,
                   prep=None):
        """The yes before a job. False: no. A Check (start_check.py): yes to exactly these lines, checked already.
        After it there is only _hand_over(): whatever has to be reckoned or saved for the start is done by prep(),
        in a thread of its own while the check runs (no widgets in there), so that a STOP is never late.
        True: yes on a way without that check (simulator, AxolBeam-Pi)."""
        if beam and unsafe_switches(self.device):
            self._warn("Start", _txt("start.switches"))
            return False
        if not SC.wanted(self, d):
            return self._confirm_real(what, beam)
        if z is None and self.laser.material.zauto.isChecked() and self.z_reference is not None:
            z = getattr(self, "_ref_z", None)       # the height the surface was measured at: the depths count from it
        return SC.ask(self, d, lines, what, beam, z, aux, made, prep) or False

    def _hand_over(self, d, yes, lines, z_now=None, **kw):
        """The start itself, with the answer of _ask_start()."""
        if yes is not True:
            self._handing = yes
            try:
                return d.start_job(yes.lines, check=yes, **kw)
            except BaseException:
                self._start_off(d, yes)
                raise
            finally:
                self._handing = None
        with self._from_height(d, z_now):
            return d.start_job(lines, **kw)

    def _aux_off_again(self, d, yes) -> None:
        """The check had switched the extraction on, and the start did not come."""
        if yes is not True:
            SC.not_started(self, d)

    def _start_off(self, d, yes) -> None:
        """A checked start that does not come after all."""
        if yes is not True and yes:
            d.end_check(yes)
            beam_mark.release(yes)              # not when the job has it already

    def _confirm_start(self, d, what: str, needs_z: bool, probe: bool = False, lines=None, z=None, made=None,
                       aux: bool = False, beam: bool = True, prep=None, drawing: bool = True):
        """The last question before the beam. Other work goes on while it stands open: after a STOP, on another
        connection, with another drawing or thickness (a timer or another program loads one) or without the Z height
        that the lines were made with, the yes no longer counts. probe: this start measures first; the Z reference may
        have been fixed behind one of the windows before. lines: what starts then, see _ask_start()."""
        from .head_pad import connection

        def made_of():
            return self.drawing_key(), self._burn_doc().thickness, connection(d), z_height.of(self).state(self.device)
        before = made_of()
        link = getattr(self, "_prep", {}).pop("marks_link", None)
        if link is not None and link != before[2]:      # marks set by hand, and the connection is another one since
            from .texts import t as _tx
            self._warn("Start", _tx("place.link_gone"))
            return False
        stops = getattr(d, "stop_count", 0)
        refs = (self.z_reference, self.bed_z) if needs_z else None
        if probe and self._probe_locked():
            return False
        notes = []
        if self.canvas.only_to_look() and not getattr(self, "_prep", {}).get("look_said"):
            from .texts import t as _tx
            notes.append(_tx("scan.look.start"))
        if drawing and self.unaligned_note() and not getattr(self, "_prep", {}).get("look_said"):
            notes.append(self.unaligned_note())
        if notes:                               # in front of the values, those may be a long list
            first, nl, rest = what.partition("\n")
            what = "\n".join([first, *notes]) + nl + rest
        if beam and unsafe_switches(self.device):
            self._warn("Start", _txt("start.switches"))
            return False
        if lines is not None and SC.wanted(self, d):
            return self._ask_start(d, lines, what, beam, z, aux, made, prep)      # looks at all that itself, to the end
        if not self._confirm_real(what, beam):
            return False
        if probe and self._probe_locked():
            return False
        if self._drv() is d and not d.busy and getattr(d, "stop_count", 0) == stops and made_of() == before \
                and (refs is None or refs == (self.z_reference, self.bed_z)):
            return True
        from .texts import t as _tx
        self._warn("Start", _tx("start.changed"))
        return False

    def _probe_for(self, d, thickness: float) -> None:
        """Measure the surface for the job that starts: the measurement belongs to its plate."""
        self._probe_thick = thickness
        try:
            self._probe_steps(d)
        finally:
            self._probe_thick = None

    def _start_marks_phase(self, d, head, block, marks, from_move, probe, burn=(), z_now=None, made=None):
        """First part of a start with the marks check: only the crosses (after the Z approach / probing). burn: the
        lines of the job that follows; the check has to know how far it reaches (marks close together)."""
        from ..core.regmarks import burn_points
        lines = head + block + ["M5 S0"]
        if self._zones_refuse("Start", lines):
            return
        needs_z = self.laser.material.zauto.isChecked()
        if probe and SC.wanted(self, d):
            self._probe_first(d, needs_z, lambda: self._start_marks_phase(d, head, block, marks, from_move, False, burn,
                                                                          z_now, made))
            return
        what = _txt("start.ask.marks", count=len(marks))
        if probe:
            what += "\n" + _txt("start.ask.probe", mm=num(self._burn_doc().thickness))
        if hasattr(self, "marks_values_line"):
            what += "\n" + self.marks_values_line()
        points = []

        def prep():
            points[:] = [burn_points(burn)]
        yes = self._confirm_start(d, what, needs_z, probe, lines=lines, z=z_now, made=made, aux=True, prep=prep)
        if not yes:
            return
        if not points:                          # a way without the check
            prep()
        mode = "M3" if any(x.strip().upper().startswith("M3") for x in block) else "M4"

        self._marks_phase = {"marks": [tuple(p) for p in marks], "from_move": from_move, "mode": mode,
                             "burn": points[0],
                             "stop_n": getattr(self, "_stop_n", 0), "drv": d, "stops": getattr(d, "stop_count", 0),
                             "pos": getattr(self, "_gen_pos", None), "sig": getattr(self, "_gen_sig", None)}
        self._marks_meta("Passmarken")
        sync = self.device.transfer_mode == "synchronous"
        prog = self.bridge.progress.emit
        if not probe:
            try:
                self._hand_over(d, yes, lines, z_now, on_progress=prog, synchronous=sync)
            except Exception as e:
                self._marks_phase = None        # even a failed status write must not tag the next job as marks
                self._aux_off_again(d, yes)
                if not isinstance(e, (GrblError, OSError)):
                    raise
                self._warn("Start", str(e))
            else:
                self._store_new_material()
            return

        thick = self._burn_doc().thickness

        place = self._place

        def go(d):
            try:
                self._look_at_place(d, place)
                self._probe_for(d, thick)
                d.start_job(lines, on_progress=prog, synchronous=sync)
            except Exception:
                self._marks_phase = None        # stopped or refused: the check that would follow is dropped too
                raise
        self._bg_probe_start(go)

    # ------------------------------------------------------------- frame
    def _out_s_max(self) -> float:
        """Full power in the G-code as it goes out: Smoothieware gets S 0..1 (the generator
        works with 0..1000 and the dialect divides), every other controller its S max."""
        if (getattr(self.device, "firmware", "grbl") or "grbl") == "smoothie":
            return 1.0
        from ..core.dialect import s_max_for
        return s_max_for(self.device)

    def _frame_power(self, shift: bool) -> float:
        if not (shift or self.device.laser_on_framing):
            return 0.0
        pct = min(self.device.framing_power, self.device.fire_max_power)
        from ..core.dialect import s_max_for
        return round(pct * s_max_for(self.device) / 100.0)

    def _frame_lines(self, hull: bool, dark: bool = False):
        # a job that does not fit is refused as at Start: a frame around only the part
        # inside the bed would say "fits" for a job that does not (A-02)
        r = self._generate(ask_oob=True, what="Frame")
        if not r or not r.bounds:
            return None
        if r.skipped:          # out-of-bounds shapes left out (setting, or chosen in the question)
            msg = (f"Rahmen nur um die Formen im Arbeitsbereich: {len(r.skipped)} Form(en) liegen außerhalb "
                   f"und werden nicht ausgegeben")
            self.console.write(f"Frame: {msg}", "error")
            self.status_state.setText(msg)
        shift = bool(QApplication.keyboardModifiers() & Qt.ShiftModifier)
        s = 0.0 if dark else self._frame_power(shift)
        feed = self.move.speed.value()
        from ..core.dialect import adapt
        rot = getattr(self, "_rotary_out", None) or (lambda ls: ls)   # rotary on A: Y moves go out as A
        if hull:
            return rot(adapt(hull_frame_lines(r, feed, s), self.device)), s
        # rectangle around what is burnt (not the travel to the origin)
        from ..core.estimate import parse_moves
        pts = [(m.x0, m.y0) for m in parse_moves(r.lines) if m.burning] + \
              [(m.x1, m.y1) for m in parse_moves(r.lines) if m.burning]
        if not pts:
            return None
        b = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
        return rot(adapt(frame_lines(b, feed=feed, laser_power_s=s), self.device)), s

    def own_laser_code(self) -> bool:
        return any(str(getattr(self.device, k, "") or "").strip() for k in ("cmd_laser_on", "cmd_laser_off"))

    def _frame_locked(self) -> bool:
        """An own laser-on code of the profile takes the place of "M4 S0", also in a frame without power: it could
        switch the beam on. Nobody can tell what an own code does, so there is no frame with one."""
        if not self.own_laser_code():
            return False
        self._warn("Frame", _txt("frame.own_code"))
        return True

    def frame(self, hull: bool = False, dark: bool = False):
        """dark: one round without the beam, whatever the device settings say (the place for a test pattern)."""
        if not commit_typing():                         # no valid number in a field: it says so there
            return
        d = self._drv()
        if not d or self._start_refused(d) or self._search_refuses(d) or self._aux_refuses(False) \
                or self._alarm_blocks("Frame") or self._beam_blocks("Frame"):
            return
        if self._frame_locked():
            return
        if hasattr(self, "_rotary_a_blocks") and self._rotary_a_blocks(d, "Frame"):
            return
        if self.laser.only_selected.isChecked() and self.look_blocks():     # as "Move Laser to Selection"
            return
        if not self._take_place(d, "Frame"):
            return
        try:
            self._frame(d, hull, dark)
        finally:
            self._place = None

    def _frame(self, d, hull: bool, dark: bool = False) -> None:
        res = self._frame_lines(hull, dark)
        if not res:
            return
        lines, s = res
        if self._zones_refuse("Frame", lines):
            return
        from ..core.dialect import s_max_for
        checked = SC.wanted(self, d)
        if s > 0 and checked:                   # comes back with the check before a start, as a step of its own
            self._warn("Frame", _txt("frame.no_beam"))
            return
        if s > 0 and not self._confirm_real(f"Rahmen mit eingeschaltetem Laser ({num(s)} von {num(s_max_for(self.device))}, "
                                            f"{100.0 * s / s_max_for(self.device):.0f} %)"):
            return
        if self._search_refuses(d):             # again after the question, before anything is noted as running
            return
        if self.device.frame_continuously and not dark:
            self._frame_loop = mine = object()      # its own mark: a new loop never wakes up an ended one

            stops, place = getattr(d, "stop_count", 0), self._place

            def loop(d):
                me = threading.current_thread()
                me.frame_mark, me.frame_place = mine, place         # _start_guard asks for them at the take-over
                try:
                    with d.order(stops):            # every round belongs to this click: a STOP between two ends it
                        while self._frame_loop is mine and d.connected:
                            d.start_job(lines)
                            me.frame_place = None                   # from the second round on the frame begins at its own end
                            j = d.wait_job()
                            if j is None or j.aborted:
                                break
                except GrblError as e:
                    self.bridge.line.emit(f"! {e}", "error")
                finally:                        # refused, stopped or cut off: nothing frames any more, the camera is free
                    if self._frame_loop is mine:
                        self._frame_loop = False
            try:
                threading.Thread(target=loop, args=(d,), daemon=True).start()
            except BaseException:
                self._frame_loop = False
                raise
            return
        yes = self._ask_start(d, lines, _txt("frame.ask"), beam=False) if checked else True
        if not yes:
            return
        try:
            self._hand_over(d, yes, lines)
            self._frame_job = getattr(d, "_job", None)
        except GrblError as e:
            self._warn("Frame", str(e))

    def framing(self) -> bool:
        """The driver is busy with a frame, not with a job."""
        mine = getattr(self, "_frame_job", None)
        return bool(self._frame_loop) or (mine is not None and mine is getattr(self.bridge.drv, "_job", None))

    def frame_hull(self):
        self.frame(hull=True)

    # -------------------------------------------------------- job control
    def no_success(self) -> None:
        """STOP, a lost, a cut or a new connection: the job of now is no success any more, also when its last report
        is still on its way to the window."""
        self._job_ended = self._job_ok = None
        self._job_void = getattr(self.bridge.drv, "_job", None)

    def stop_job(self):
        self._stop_at = time.monotonic()
        self._frame_loop = False
        self.no_success()                       # a STOP on the last millimetres: not "abgeschlossen"
        # looked at before the off goes out: its thread may confirm it before the lines below
        tok = getattr(self, "_beam_token", None)
        beam = tok is not None and (getattr(self, "_beam_open", False) or getattr(self, "_pulse_running", False))
        self.fire_revoke()
        self.revoke_queued()                    # whatever was queued behind this job is revoked
        self._marks_searching = self._marks_checking = None     # the head-camera search drives no further mark
        self.invalidate_reference("Auftrag abgebrochen, Z steht evtl. tiefer")
        self.bed_z = None if self.laser.material.zmode.currentData() == "fixed" else self.bed_z
        d = self._drv()
        if d:
            self.laser.btn_pause.setChecked(False)
            if beam:
                self._reset_once(tok)   # the reset of this STOP is the one reset of that beam (round 10)
            d.abort(wait=False)     # marks the job at once, the reset follows in the background
            if beam:
                self._stop_reset_watch(d, tok)   # ... and somebody looks whether that reset really came (round 11)

    def set_override(self, kind: str, percent: int):
        d = self._drv()
        if d and d.busy:
            try:
                d.set_override(kind, percent)
            except GrblError as e:              # stopped in the meantime
                self.console.write(str(e), "error")
        self._show_power_wait(d)

    def _show_power_wait(self, d) -> None:
        """A power set in a pause waits in the driver (grbl/power_wait.py): say so beside the field."""
        waits, box = getattr(d, "power_waits", None), self.move
        if isinstance(waits, int):
            box.power_waits.setText(_txt("power.waits", power=waits))
        elif not box.power_waits.isHidden() and not (d and d.busy):     # its job is over: it was never sent
            box.adj_power.blockSignals(True)
            box.adj_power.setValue(100)
            box.adj_power.blockSignals(False)
        box.power_waits.setVisible(isinstance(waits, int))

    DOT_PERCENT = MAX_PERCENT

    FIRE_UI_TIMEOUT_S = 0.5  # stop requesting Fire if the window no longer processes input
    FIRE_MAX_S = 15.0       # a Fire that nobody switched off goes off by itself after this (independent of the window)

    def _fire_gate(self):
        import threading
        lock = getattr(self, "_fire_lock", None)
        if lock is None:
            lock = self._fire_lock = threading.Lock()   # on and off go out in the order they were asked for
        return lock

    def _beam_blocks(self, what: str) -> bool:
        ""
        from .texts import t as _tx
        if getattr(self, "_fire_fault", False):
            self._warn(what, _tx("fire.locked"))
            return True
        if getattr(self, "_beam_open", False):
            self.status_state.setText(_tx("fire.off.pending"))
            return True
        return self._fire_check is not None     # a dot or Fire is just being checked: nothing beside it

    def _send_short(self, d, line, guard=None):
        """One line of the beam itself (on or off). `guard` is asked at the write point of the driver; every line
        of the beam carries one, so the driver knows it from a foreign line."""
        import inspect
        guard = guard or (lambda: True)
        try:
            names = inspect.signature(d.send).parameters
        except (TypeError, ValueError):
            names = {}
        kw = {}
        any_kw = any(p.kind == p.VAR_KEYWORD for p in getattr(names, "values", lambda: [])())
        if "timeout" in names or any_kw:
            kw["timeout"] = 2.0                  # a blocked line must not hold the off for ten seconds
        if "guard" in names or any_kw:
            kw["guard"] = guard
        elif not guard():                        # a driver without the write-point word: asked here at least
            from ..grbl.driver import REVOKED
            raise GrblError(REVOKED)
        return d.send(line, **kw)

    class _Beam:
        ""

        def __init__(self):
            import threading
            self.closed = threading.Event()

    def _profile_s_max(self):
        """S max of the device profile for the one power check of the driver; None where $30/$32 do not exist."""
        from ..core.dialect import s_max_for
        fw = getattr(self.device, "firmware", "grbl") or "grbl"
        return float(s_max_for(self.device)) if fw.startswith("grbl") else None

    SAFE_WHILE_BEAM = ("$X", "$$", "$I", "$G", "$#")     # reading and unlocking; nothing that drives or burns

    def _line_guard(self, text: str) -> None:
        ""
        from .texts import t as _tx
        if not (getattr(self, "_beam_open", False) or getattr(self, "_firing", False)
                or getattr(self, "_pulse_running", False)):
            return
        if str(text).strip().upper() in self.SAFE_WHILE_BEAM:
            return
        raise GrblError(_tx("move.beam.open"))

    def revoke_queued(self) -> None:
        ""
        self._stop_n = getattr(self, "_stop_n", 0) + 1
        pc = getattr(self, "print_cut", None)
        if pc and any(k in pc for k in ("real_a", "real_b", "xform")):
            for key in ("real_a", "real_b", "xform"):
                pc.pop(key, None)
            pc["unaligned"] = True
        self._marks_phase = None
        self._marks_burnt = None
        self._check_marks = None
        self._marks_searching = self._marks_checking = None
        self._ref_tag = None

    def fire_revoke(self) -> None:
        ""
        self._fire_check = None                 # still being checked: it never goes on (_fire_after_check)
        tok = getattr(self, "_fire_token", None)
        open_ = getattr(self, "_beam_open", False) or getattr(self, "_firing", False)
        self._fire_token = None
        self._firing = False
        ev = getattr(self, "_fire_stop", None)
        if ev is not None:
            ev.set()
        d = self._drv()
        if d is None or not open_ or getattr(self, "_pulse_running", False):
            return                              # the pulse thread itself switches off: one off per pulse
        import threading
        gate, btok = self._fire_gate(), getattr(self, "_beam_token", None)

        def off():
            with gate:
                self._laser_off_confirmed(d, btok)
        threading.Thread(target=off, daemon=True, name="laser-off").start()
        _ = tok

    OFF_GRACE_S = 1.0


    def _beam_watch(self, d, token, seconds: float):
        ""
        import threading
        import time as _time
        end = _time.monotonic() + float(seconds) + self.OFF_GRACE_S

        def watch():
            while _time.monotonic() < min(end, getattr(token, "ui_deadline", end) + self.OFF_GRACE_S):
                if getattr(self, "_beam_token", None) is not token or not getattr(self, "_beam_open", False):
                    return                      # confirmed off (or another beam, with its own watchman)
                _time.sleep(0.05)
            if getattr(self, "_beam_token", None) is not token or not getattr(self, "_beam_open", False):
                return
            if not self._reset_once(token):
                return                          # the failed off has reset already: not once more into a later homing
            self._fire_token = None
            ev = getattr(self, "_fire_stop", None)
            if ev is not None:
                ev.set()
            if self._drv() is d:
                self._fire_fault = True
                self._firing = False
            try:
                from ..grbl.protocol import RT_SOFT_RESET
                d.realtime(RT_SOFT_RESET)
            except Exception:  # noqa: BLE001
                pass
            from .texts import t as _tx
            text = _tx("fire.off.unconfirmed")
            self.bridge.line.emit("! " + text, "error")
            try:
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, self, lambda: self._warn("Laser", text))
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=watch, daemon=True, name="laser-watch").start()

    STOP_RESET_S = 3.0      # so long the controller may take to answer the reset of a STOP on an open beam

    def _stop_reset_watch(self, d, token) -> None:
        ""
        import threading

        def watch():
            ev = getattr(d, "_reset_done", None)
            if ev is None or ev.wait(self.STOP_RESET_S):
                return                          # answered (or a driver without this mark: its own abort reports)
            try:
                from ..grbl.protocol import RT_SOFT_RESET
                d.realtime(RT_SOFT_RESET)
            except Exception:  # noqa: BLE001 - a dead line is the case this is for
                pass
            if self._drv() is d:
                self._fire_fault = True
                self._firing = False
            from .texts import t as _tx
            text = _tx("fire.off.unconfirmed")
            self.bridge.line.emit("! " + text, "error")
            try:
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, self, lambda: self._warn("Laser", text))
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=watch, daemon=True, name="stop-reset-watch").start()

    def _reset_once(self, token) -> bool:
        """True for the ONE caller that may reset for this beam (watchman, deadline thread, pulse thread and STOP
        can all fail on the same beam; a late second reset went into the next homing run or job - round 9)."""
        import threading
        lock = self.__dict__.setdefault("_reset_lock", threading.Lock())
        with lock:
            done = self.__dict__.setdefault("_beam_resets", [])     # the last beams, not only the very last one
            if token is not None and any(x is token for x in done):
                return False
            done.append(token)
            del done[:-16]
            self._beam_reset_for = token
            return True

    def _move_guard(self) -> None:
        ""
        from .texts import t as _tx
        if getattr(self, "_beam_open", False) or getattr(self, "_firing", False) \
                or getattr(self, "_pulse_running", False):
            raise GrblError(_tx("move.beam.open"))

    def _start_guard(self) -> None:
        """The driver asks this right before ANY job starts (camera patterns, marks, resume, reburn, macros: all
        of them end in start_job): no beam while the last laser-off is not confirmed."""
        from .texts import t as _tx
        mark = getattr(threading.current_thread(), "frame_mark", None)      # the loop looked before the checks of
        if mark is not None and self._frame_loop is not mark:               # start_job, and those take their time
            raise GrblError(_tx("frame.ended"))
        why = self.search_blocks(self._drv())
        if why:
            raise GrblError(why)
        if getattr(self, "_fire_fault", False):
            raise GrblError(_tx("fire.locked"))
        if getattr(self, "_beam_open", False) or getattr(self, "_pulse_running", False):
            raise GrblError(_tx("fire.off.pending"))    # also while the pulse thread still works (round 9)
        drv, z = getattr(self, "_start_z", None) or (None, None)
        if drv is not None and not self._at_height(drv, z):     # fresh: the driver has just asked
            raise GrblError(_tx("start.z_moved"))
        place = self._place if mark is None else getattr(threading.current_thread(), "frame_place", None)
        if place is not None and not self._at_place(place):
            raise GrblError(_tx("start.xy_moved"))

    @staticmethod
    def _at_height(d, z: float) -> bool:
        pos = d.status.mpos
        return bool(pos) and len(pos) > 2 and abs(float(pos[2]) - z) <= 0.02

    @contextlib.contextmanager
    def _from_height(self, d, z):
        """Around start_job: the relative approach of a fixed Z was reckoned from this height. A Z move that was still
        running then, or one at the machine while a question stood open, and the head would end too low."""
        self._start_z = None if z is None else (d, z)
        try:
            yield
        finally:
            self._start_z = None

    def _laser_off_confirmed(self, d, token=None) -> bool:
        ""
        from ..core.dialect import adapt
        from ..grbl.protocol import Kind
        from .texts import t as _tx
        off_lines = adapt(["M5 S0"], self.device)



        fw = getattr(self.device, "firmware", "grbl") or "grbl"
        import re as _re
        # only a FIRST line that is exactly the plain off stands for the fixed one (a later M5, or "M50", does not)
        fixed = [] if off_lines and _re.fullmatch(r"M0*5(\s*S0*(\.0*)?)?", off_lines[0].strip().upper()) else ["M5"]
        must_fixed = fw.startswith("grbl")
        mine = lambda: self._drv() is d      # noqa: E731
        closing = token if token is not None else getattr(self, "_beam_token", None)
        if getattr(closing, "closed", None) is not None:
            closing.closed.set()             # before the first off line: no on-line of this beam after it

        def one(x):
            try:
                return getattr(self._send_short(d, x), "kind", None) == Kind.OK
            except Exception:  # noqa: BLE001
                return False

        def send_all():


            ok = True
            for x in fixed:
                ok = (one(x) or not must_fixed) and ok
            for x in off_lines:
                ok = one(x) and ok
            return ok

        def send_off():
            if hasattr(d, "past_stop"):
                with d.past_stop():          # the off goes out exactly because a STOP came
                    return send_all()
            return send_all()
        for _try in (1, 2):
            try:
                if send_off():
                    beam_mark.release(closing)


                    if mine() and (token is None or getattr(self, "_beam_token", None) is token):
                        self._beam_open = False
                    return True
            except Exception:  # noqa: BLE001 - a dead line is the case this is for
                pass
        if mine():
            self._fire_fault = True
        if not self._reset_once(token if token is not None else getattr(self, "_beam_token", None)):
            return False                        # this beam was reset already: one reset per beam, whoever failed
        try:
            from ..grbl.protocol import RT_SOFT_RESET
            d.realtime(RT_SOFT_RESET)
        except Exception:  # noqa: BLE001
            pass
        text = _tx("fire.off.unconfirmed")
        self.bridge.line.emit("! " + text, "error")
        try:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, lambda: self._warn("Laser", text))
        except Exception:  # noqa: BLE001
            pass
        return False

    def fire_dot(self, ms: int | None = None, limit: float | None = DOT_PERCENT, power=None) -> bool:
        ""
        d = self._drv()
        if not d or getattr(self, "_firing", False):
            return False
        ms = point_ms(d) if ms is None else int(ms)
        on_lines = self._fire_on_lines(d, limit, pulse_ms=ms, **({} if power is None else {"power": power}))
        return on_lines is not None and self._fire_after_check(
            d, on_lines, lambda stops: self._pulse(d, on_lines, ms, stops), power)

    _fire_check = None      # the check of a dot or of Fire that is under way

    def _fire_after_check(self, d, lines, go, power=None) -> bool:
        """go(count of the STOPs) once the check before a start (grbl/check.py) has let the lines through: controls at
        100 %, homed since the last reset, $30/$32 read now, the head standing where it stood. No window and no waiting:
        a timer looks. Meanwhile the driver keeps every move back; STOP, letting go and closing revoke it
        (fire_revoke). Simulator and Pi keep their way, as for a job."""
        if not SC.wanted(self, d):
            go(getattr(d, "stop_count", 0))
            return True

        def made():
            return repr(self.device.to_dict()), (power or self.move.fire_power.value)()
        chk = self._fire_check = d.begin_check(lines, made, overrides=(100, 100) if getattr(d, "check_settings", True) else None)
        self._zones_hit = None
        timer = QTimer(self)

        def step():
            if self._fire_check is chk and self._drv() is d and not d.check_step(chk) and not chk.why:
                return
            timer.stop()
            timer.deleteLater()
            on = self._fire_check is chk and self._drv() is d and chk.ready
            if on:
                self._firing = True             # keeps the moves back from here on; only then the gate opens
            d.end_check(chk)
            if self._fire_check is not chk:
                if on:
                    self._firing = False        # in this very moment, by another thread
                return                          # revoked: nothing went out, nothing has to go off
            self._fire_check = None
            if on:
                from time import monotonic
                started = monotonic()
                go(chk.stops)
                self._checked_dot = (chk, getattr(self, "_fire_token", None), started)
            elif self._drv() is d:
                self._warn("Laser", chk.why)
        timer.timeout.connect(step)
        timer.start(SC.STEP_MS)
        return True

    def _pulse(self, d, on_lines, ms: int, stops: int) -> None:
        import threading
        import time as _time
        self._firing = True
        self._beam_open = True
        gate = self._fire_gate()
        token = self._fire_token = self._beam_token = self._Beam()
        stop = self._fire_stop = threading.Event()
        self._pulse_running = True
        from ..grbl.protocol import Kind

        t0 = _time.monotonic()                  # the time of the pulse counts from here, answers included
        self._beam_watch(d, token, ms / 1000.0)

        checked = SC.wanted(self, d)

        def may_go_on():
            # asked by the driver at the write point: revoked, over its time or already switched off -> not written.
            # A job taken over meanwhile: neither (its start asks _beam_open under the same lock, so one of the two
            # always sees the other)
            return (getattr(self, "_fire_token", None) is token and not stop.is_set() and not getattr(d, "busy", False)
                    and not token.closed.is_set() and _time.monotonic() - t0 < ms / 1000.0
                    and (not checked or d.beam_may_begin()))

        def pulse():
            try:
                import contextlib
                self._mark_beam(d, token)
                with (d.order(stops) if hasattr(d, "order") else contextlib.nullcontext()):
                    for x in on_lines:
                        with gate:              # the lock is held for one line only, never for the wait
                            if getattr(self, "_fire_token", None) is not token or stop.is_set():
                                return          # switched off before (or between) the lines
                            if _time.monotonic() - t0 >= ms / 1000.0:
                                return          # the time is over: no on-line any more
                            if getattr(self._send_short(d, x, may_go_on), "kind", None) != Kind.OK:
                                return          # anything but ok: straight to the off
                stop.wait(max(0.0, ms / 1000.0 - (_time.monotonic() - t0)))
            except Exception as e:  # noqa: BLE001
                self.bridge.line.emit(f"! {e}", "error")
            finally:
                with gate:
                    self._laser_off_confirmed(d, token)     # the one off of this pulse
                if getattr(self, "_beam_token", None) is token:
                    self._pulse_running = False
                    if self._drv() is d:
                        self._firing = False
        def deadline():




            if not stop.wait(ms / 1000.0):
                _time.sleep(0.15)               # the normal end: give the pulse thread its own off first
            if getattr(self, "_beam_token", None) is token and getattr(self, "_beam_open", False):
                self._laser_off_confirmed(d, token)
        threading.Thread(target=pulse, daemon=True, name="laser-dot").start()
        threading.Thread(target=deadline, daemon=True, name="laser-dot-end").start()

    def _mark_beam(self, d, token) -> None:
        """Before the first line of a dot or of Fire, in the thread that sends it: should AxolBeam break down while the
        beam is on, the next start says so, as after a job (_job_begins). Goes with the confirmed off. Not over the Pi,
        whose dead man switches off, and not for the simulator. Raises: the beam stays off."""
        if not self.bridge.is_real or getattr(d, "remote", False) is True:
            return
        try:
            beam_mark.ready(token, lambda: self._fire_token is token and not token.closed.is_set(), job=False)
        except OSError as e:
            raise GrblError(_txt("beam.mark.no_dot", why=e)) from e

    def _confirm_position_point(self, d, pct):
        """A dot approval never authorizes Fire, a marking pulse or another power."""
        from .head_pad import connection
        from .texts import t
        request = (connection(d), pct, DEVICE_MS)
        if self._point_confirmed != request:
            if not self._ask_real("start.real.title", t("point.ask", pct=num(pct), s=num(DEVICE_MS / 1000, 3))):
                return False
            self._point_confirmed = request
        return True

    def _fire_on_lines(self, d, limit, pulse_ms=None, power=None):
        """The checks every laser-on goes through; the G-code lines for it, or None when it must not go on."""
        from .texts import t as _tx
        if not self.device.fire_button:
            self._warn("Fire", "Fire ist im Gerät ausgeschaltet (Enable Laser Fire Button).")
            return None
        if not commit_typing():
            return None
        if self._beam_blocks("Fire"):
            return None
        if self.search_blocks(d):
            self.status_state.setText(self.search_blocks(d))
            return None
        pct = (power or self.move.fire_power.value)()
        if limit is not None:
            pct = min(pct, float(limit), float(self.device.fire_max_power))
        if pct > self.device.fire_max_power:
            self._warn("Fire", f"Fire ist über {num(self.device.fire_max_power)} % gesperrt.")
            return None
        if d.busy or self._alarm_blocks("Fire"):
            return None
        if self.bridge.is_real and pulse_ms == DEVICE_MS and limit == MAX_PERCENT:
            if not self._confirm_position_point(d, pct):
                return None
        elif self.bridge.is_real and not self._fire_confirmed:
            what = (_tx("fire.ask.pulse", pct=num(pct), s=num(pulse_ms / 1000.0, 3)) if pulse_ms
                    else f"Laser feuern mit {num(pct)} %, solange der Knopf gedrückt ist")
            if not self._confirm_real(what):
                return None
            self._fire_confirmed = True
        from ..core.dialect import adapt, s_max_for
        lines = adapt([f"M3 S{int(round(pct * s_max_for(self.device) / 100.0))}", "G1 F1000"], self.device)






        if getattr(d, "check_settings", False) and not SC.wanted(self, d):
            from ..grbl.driver import laser_settings_problem
            seen = getattr(d, "_settings_seen", None) or {}
            if not (30 in seen and 32 in seen):
                try:
                    seen = d.settings() or {}
                except Exception:  # noqa: BLE001
                    seen = {}
            bad = laser_settings_problem(seen, self._profile_s_max())
            if bad:
                self._warn("Fire", bad)
                return None
        return lines

    def fire(self, on: bool, limit: float | None = None):
        d = self._drv()
        if not d:
            return
        if on:
            on_lines = self._fire_on_lines(d, limit)
            if on_lines is not None:
                self._fire_after_check(d, on_lines, lambda stops: self._fire_on(d, on_lines, stops))
        elif getattr(self, "_firing", False) or getattr(self, "_beam_open", False) or self._fire_check is not None:
            self.fire_revoke()          # takes back a waiting "on", ends a pulse, one confirmed off

    def _fire_on(self, d, on_lines, stops: int) -> None:
        gate = self._fire_gate()
        self._firing = True
        self._beam_open = True
        token = self._fire_token = self._beam_token = self._Beam()
        self._fire_stop = threading.Event()
        self._pulse_running = False

        checked = SC.wanted(self, d)
        stop = self._fire_stop
        hard_end = time.monotonic() + self.FIRE_MAX_S
        token.ui_deadline = min(hard_end, time.monotonic() + self.FIRE_UI_TIMEOUT_S)

        def heartbeat():
            now = time.monotonic()
            if self._fire_token is token and not stop.is_set() and now < token.ui_deadline:
                token.ui_deadline = min(hard_end, now + self.FIRE_UI_TIMEOUT_S)
                QTimer.singleShot(100, self, heartbeat)

        heartbeat()

        def may_go_on():                    # as in fire_dot; never into a job that was taken over meanwhile
            return (getattr(self, "_fire_token", None) is token and not token.closed.is_set()
                    and not stop.is_set() and time.monotonic() < token.ui_deadline
                    and not getattr(d, "busy", False) and getattr(d, "stop_count", 0) == stops
                    and (not checked or d.beam_may_begin()))
        from ..grbl.protocol import Kind

        self._beam_watch(d, token, self.FIRE_MAX_S)

        def go(d):
            try:
                self._mark_beam(d, token)
                for x in on_lines:
                    with gate:

                        if getattr(self, "_fire_token", None) is not token:
                            return
                        if getattr(self._send_short(d, x, may_go_on), "kind", None) != Kind.OK:
                            break
                else:
                    return
            except Exception:               # noqa: BLE001 - no answer, dead line: the same way out
                self.fire_revoke()
                raise
            self.fire_revoke()                      # an "on" line was refused: off, confirmed

        def guard():
            while not stop.is_set() and self._fire_token is token:
                left = token.ui_deadline - time.monotonic()
                if left > 0:
                    stop.wait(left)
                    continue
                stop.set()
                with gate:
                    if self._fire_token is token:
                        self._fire_token = None
                        self._laser_off_confirmed(d, token)
                        if self._drv() is d and self._beam_token is token:
                            self._firing = False
                return

        threading.Thread(target=guard, daemon=True, name="fire-ui-watch").start()
        self._bg(go, None)

    def continuous_jog(self, dx, dy, dz):
        d = self._drv()
        if not d or self._alarm_blocks("Jog"):
            return
        if dz:
            if not self._z_arrow_allowed(dz):
                return
            dz = -dz if getattr(self.device, "reverse_z", False) else dz
            self.invalidate_reference("Z von Hand bewegt")
            z = self.move.Z_SHOWN_MAX * dz          # one press never goes further, however long it is held
            self._bg(lambda d: d.jog(0, 0, z, self.move.zspeed.value()), None)
            return
        pos = self._head_xy()
        if pos is None:
            self.status_state.setText(_txt("jog.no_position"))
            return
        W, H = self.device.width, self.device.height
        tx = (W if dx > 0 else 0.0) if dx else pos[0]
        ty = (H if dy > 0 else 0.0) if dy else pos[1]
        if dx and dy:     # diagonal: same distance in both axes
            k = min(abs(tx - pos[0]), abs(ty - pos[1]))
            tx, ty = pos[0] + dx * k, pos[1] + dy * k
        from ..core.jobcheck import zone_ahead
        part, name = zone_ahead(self._zone_list(), pos[0], pos[1], tx, ty)
        if part < 1.0:                      # a held arrow ends at the zone
            self.status_state.setText(_txt("zones.ahead", name=name))
            if math.hypot(tx - pos[0], ty - pos[1]) * part < 0.05:
                return
            tx, ty = pos[0] + (tx - pos[0]) * part, pos[1] + (ty - pos[1]) * part
        self._bg(lambda d: d.jog_to(tx, ty, self.move.speed.value()), None)

    # ------------------------------------------------------------ origins
    def set_user_origin(self):
        xy = self._head_xy()
        if xy is None:
            self._warn("Set Origin", "Kopfposition unbekannt.")
            return
        self.user_origin = (float(xy[0]), float(xy[1]))
        self.settings.setValue("user_origin", list(self.user_origin))
        self.console.write(f"User Origin gesetzt: X{xy[0]:.2f} Y{xy[1]:.2f}", "")
        self._update_job_marker()

    def clear_user_origin(self):
        self.user_origin = None
        self.settings.remove("user_origin")
        self._update_job_marker()

    def go_to_origin(self):
        x, y = self.user_origin if self.user_origin else (0.0, 0.0)
        self._bg(lambda d: d.jog_to(x, y, self.jog_speed()), "Zum Ursprung")

    def set_finish_position(self):
        xy = self._head_xy()
        if xy is None:
            self._warn("Set Finish Position", "Kopfposition unbekannt.")
            return
        self.device.finish_x, self.device.finish_y = float(xy[0]), float(xy[1])
        self.device.return_to_finish = True
        self.device.save()
        self.console.write(f"Finish Position: X{xy[0]:.2f} Y{xy[1]:.2f}", "")

    def show_last_position(self):
        xy = self._head_xy() or self.last_position
        if xy is None:
            self.status_state.setText("Keine Position bekannt")
            return
        self.canvas.show_last_position(*self._to_ws(xy))

    def move_laser_to_selection(self, fx: float, fy: float):
        sel = self.canvas.selected_shapes()
        if not sel or self.look_blocks():
            return
        b = self.doc.bounds(sel)
        x, y = self._to_machine((b[0] + fx * (b[2] - b[0]), b[1] + fy * (b[3] - b[1])))
        self._bg(lambda d: d.jog_to(x, y, self.jog_speed()), "Positioniere")

    # ---------------------------------------------------------- dialogs
    def ask_power_cap(self):
        from PySide6.QtWidgets import QInputDialog
        from .texts import t
        d = self.bridge.drv
        if d is not None and d.busy:            # no window over the STOP of a job
            self.sync_start()
            return
        box = self.laser.cap
        v, ok = QInputDialog.getDouble(self, t("job.cap.title"), t("job.cap.tip", value=f"{box.value():g}"), box.value(), box.minimum(), box.maximum(), 0)
        if ok:
            box.setValue(v)

    def optimization_settings(self):
        from .device_dialogs import OptimizationDialog
        self.device.optimize.remove_overlaps = self.laser.remove_overlaps.isChecked()
        dlg = OptimizationDialog(self.device.optimize, self)
        self._opt_dlg = dlg
        if _no_prompts():
            return dlg
        if dlg.exec():
            dlg.apply()
            self.laser.remove_overlaps.setChecked(self.device.optimize.remove_overlaps)
            self.device.save()
            self._apply_device()
        return dlg

    def device_settings(self):
        from .device_dialogs import DeviceSettingsDialog
        d = self._drv()
        dlg = DeviceSettingsDialog(self.device, self, read_controller=(lambda: d.settings()) if d else None)
        self._dev_dlg = dlg
        if _no_prompts():
            return dlg
        if dlg.exec():
            self.device_settings_ok(dlg)
        return dlg

    def device_settings_ok(self, dlg):
        """OK in Device Settings: apply, rename the profile if the name changed, save."""
        dlg.apply()
        if hasattr(self, "device_changed"):
            self.device_changed()            # renames the profile and saves it
        else:
            self.device.save()
        self._apply_device()

    def machine_settings(self):
        from .device_dialogs import MachineSettingsDialog
        dlg = MachineSettingsDialog(self._drv, self)
        self._mach_dlg = dlg
        if self._drv():
            dlg.read()
        if not _no_prompts():
            dlg.exec()
        return dlg

    def job_log(self):
        from .device_dialogs import JobLogDialog
        dlg = JobLogDialog(self)
        if not _no_prompts():
            dlg.exec()
        return dlg

    # ------------------------------------------------- start point tool
    def set_start_point(self, x, y):
        """Set Start Point: click next to a closed shape sets its start; a click on
        the same start again turns the direction around."""
        best, shape = 5.0, None
        for s in self.doc.shapes:
            for pts, closed in s.polylines(0.1):
                if not closed:
                    continue
                for p in pts:
                    dd = math.dist(p, (x, y))
                    if dd < best:
                        best, shape, at = dd, s, p
        if shape is None:
            return
        self.snapshot("Set Start Point")
        old = shape.params.get("start_point")
        if old is not None and math.dist(old, at) < 1e-6:
            shape.params["reverse"] = not shape.params.get("reverse", False)
        else:
            shape.params["start_point"] = [float(at[0]), float(at[1])]
        self.device.optimize.best_start = False      # the manual start counts only without "Choose Best Start"
        self.show_start_arrows()

    def show_start_arrows(self):
        arrows = []
        for s in self.doc.shapes:
            sp = s.params.get("start_point")
            if sp is None:
                continue
            for pts, closed in s.polylines(0.1):
                if not closed:
                    continue
                k = min(range(len(pts)), key=lambda n: math.dist(sp, pts[n]))
                nxt = pts[(k - 1) % len(pts)] if s.params.get("reverse") else pts[(k + 1) % len(pts)]
                arrows.append((pts[k][0], pts[k][1], nxt[0] - pts[k][0], nxt[1] - pts[k][1]))
                break
        self.canvas.set_start_arrows(arrows)

    def generate_path_from_cut(self):
        """F-017: what really gets burnt (kerf, tabs, fill lines) as new shapes."""
        r = self._generate()
        if not r:
            return []
        ox, oy = r.offset
        polys = paths_from_cut(r)
        if not polys:
            self.status_state.setText("Pfad aus Schnitt erzeugen: Es gibt nichts auszugeben (keine Form auf einer "
                                      "Ebene mit Ausgabe).")
            return []
        shapes = []
        layer = self.current_layer
        for pts in polys:
            pts = [(x - ox, y - oy) for x, y in pts]
            sp = {"start": list(pts[0]), "segs": [["L", x, y] for x, y in pts[1:]], "closed": False}
            shapes.append(Shape("path", layer, (1, 0, 0, 1, 0, 0), {"subpaths": [sp]}))
        self.add_shapes(shapes)
        self.console.write(f"Pfad aus Schnitt erzeugen: {len(shapes)} Pfade", "")
        return shapes

    # ----------------------------------------------------- fixed Z (9.24)
    def set_bed_reference(self):
        if getattr(self.device, "focus_setup", {}).get("method") == "fixed":
            from .work_focus import start
            start(self)
            return
        d = self._drv()
        if not d or not d.status.mpos or len(d.status.mpos) < 3:
            self._warn("Bett-Null", "Nicht verbunden oder Z unbekannt.")
            return
        self.bed_z = float(d.status.mpos[2])
        self._set_reference()
        self.laser.material.set_reference(f"Bett-Null Z{self.bed_z:.2f}")

    # -------------------------------------------------------- status/log
    def _on_status(self, st):
        if getattr(st, "wco", None):          # GRBL reports WCO only now and then: keep the last one
            self._wco_seen = tuple(float(v) for v in st.wco)
        z_height.of(self).seen(st)
        if st.mpos:
            x, y = st.mpos[0], st.mpos[1]
            z = st.mpos[2] if len(st.mpos) > 2 else 0
            u = st.mpos[3] if len(st.mpos) > 3 else None
            # after its start the controller reports 0/0/0 wherever the head stands (B23), and does so while the
            # connection is still being made
            if self.drv_now() is None or self.need_home():
                self.no_position()
            else:
                self.move.pos.setText(f"X: {x:.2f}   Y: {y:.2f}   Z: {z:.2f}"
                                      + (f"   U: {u:.2f}" if u is not None else ""))
                self.canvas.set_laser_position(*self._to_ws((x, y)))
                self.move.current_xy = (x, y)
                self.last_position = (float(x), float(y))
        from ..grbl.protocol import beam_on
        self._spindle_mode = (getattr(st, "extra", None) or {}).get("A") or (
            None if getattr(st, "overrides", None) else getattr(self, "_spindle_mode", None))
        # GRBL sends A: together with Ov:, and leaves it out when nothing is on: with Ov: an older M4 is over
        # the report, or a Fire of this window whose off is not confirmed yet
        self._beam_seen = beam_on(st, self._spindle_mode, getattr(self, "_spindle_seen", None))
        self.canvas.set_beam(self._beam_seen or getattr(self, "_beam_open", False))
        if st.spindle is not None:
            self._spindle_seen = st.spindle
        side = (getattr(self, "_glas_state", None) or {}).get("side")
        if side is not None:                                # laser on, zero run missing: the laser control is there
            side.watch()
        d = self.bridge.drv
        busy = bool(d and d.busy)
        self._show_power_wait(d)
        self.sync_start()
        if st.state == "Idle" and not busy:
            self._job_seen_still = getattr(d, "_job", None)
            self._job_is_over(d)
        if st.state.startswith("Alarm") or (getattr(self, "_job_ok", None) or getattr(self, "_job_ended", None)) \
                is not getattr(d, "_job", None):        # and a success of another job (a frame ran since) is an old one
            self._job_ended = self._job_ok = None
        elif st.state == "Idle" and not busy and getattr(self, "_job_ended", None) is not None:
            self._job_ok, self._job_ended = self._job_ended, None
            if hasattr(self, "_marks_finished"):
                self._marks_finished(self._job_ok)
        if st.state.startswith(("Alarm", "Door")):
            text = st.state
        else:
            text = "Busy" if busy or st.state in ("Run", "Jog", "Home", "Hold") else "Ready"
            if st.state.startswith("Hold"):       # one word for the pause everywhere, not "busy" and "pause" at once
                text = "Paused"
        self.laser.state.setText(_state_de(text))
        from .head_pad import kept_back
        if kept_back(d):
            self.status_state.setText(kept_back(d))
        elif not st.state.startswith(("Idle", "Run", "Jog", "Home")) \
                or time.monotonic() >= getattr(self.status_state, "hint_until", 0.0):   # a hint just given stays a moment
            said = _state_de(st.state)
            if st.state.startswith("Alarm") and self.need_home():       # what to do, beside the alarm, never instead of it
                said += " · " + _txt("move.home_missing")
            self.status_state.setText(said)
        if st.state.startswith("Alarm"):
            if self.z_reference is not None:
                self.invalidate_reference("Alarm")
            self.invalidate_bed("Alarm")
        elif st.state.startswith("Home"):
            self.invalidate_bed("Homing")

    def no_position(self) -> None:
        """Nobody knows where the head stands: dashes, and no marker on the work area."""
        self.move.pos.setText("X: –   Y: –   Z: –")
        self.move.current_xy = None
        self.canvas.hide_laser_position()

    def invalidate_bed(self, why: str = ""):
        """The fixed bed reference is only valid until homing, an alarm or a disconnect."""
        self.place_changes += 1                 # whoever keeps a place of the head looks at this too
        if self.bed_z is None:
            return
        self.bed_z = None
        if why and hasattr(self, "console"):
            self.console.write(f"Bett-Null ungültig ({why}). Vor dem Lasern neu setzen.", "error")
        if self.laser.material.zmode.currentData() == "fixed":
            self.laser.material.set_reference(None)

    def _meta_before(self) -> dict:
        """For a new _job_meta: whose reports do NOT belong to it. The last report of the job before can still be on
        its way to the window."""
        old = {k: v for k, v in (self._job_meta or {}).items() if k not in ("before", "prev")}
        return {"before": getattr(self.bridge.drv, "_job", None), "prev": old or None}

    def _log_job(self, meta: dict, job) -> None:
        """One line in the job log, once per job."""
        meta["logged"] = True
        result = ("fertig" if job.finished else
                  "abgebrochen (Steuerung neu gestartet)" if getattr(job, "restarted", False) else
                  f"Alarm {job.alarm}" if job.alarm is not None else
                  f"Fehler {job.errors[0]}" if job.errors else "abgebrochen")
        if getattr(self, "prefs", {}).get("save_job_log", True):   # Settings > Save Job Log
            joblog.append({"start": f"{meta['start']:%Y-%m-%d %H:%M:%S}",
                           "end": f"{_dt.datetime.now():%Y-%m-%d %H:%M:%S}", "file": meta["file"],
                           "seconds": f"{job.seconds:.0f}", "estimated": f"{meta['estimated']:.0f}",
                           "cut_mm": f"{meta['cut_mm']:.0f}", "result": result,
                           "device": f"{self.device.name} ({self.bridge.spec})"})

    def _on_progress(self, job):
        now = self._job_meta
        if now and job is not None and job is now.get("before"):
            # a late report of the job before: it goes into the log under its own name, the new job stays untouched
            old = now.get("prev")
            if old and not old["logged"] and (job.finished or job.aborted or job.alarm is not None or job.errors):
                self._log_job(old, job)
            return
        # "Auftrag abgeschlossen" never comes from the bar (it is full before the last move ends, and stays full after
        # an error or a STOP): only a job that ended without one, and then a report of its own that says Idle
        good = job.finished and not (job.aborted or job.errors or job.alarm is not None or getattr(job, "lost", "")) \
            and job is getattr(self.bridge.drv, "_job", None) and job is not getattr(self, "_job_void", None)
        self._job_ended, self._job_ok = (job if good else None), None
        txt = f"{job.lines_acked} / {job.lines_total}"
        frac = job.lines_acked / job.lines_total if job.lines_total else 0.0
        runs = not (job.finished or job.aborted or job.errors or job.alarm is not None)
        # every line is sent, but the controller still drives what it holds: neither 100 % nor "0:00 left"
        tail = self._job_tail = runs and job.lines_total > 0 and job.lines_sent >= job.lines_total
        whole = job.finished and not (job.aborted or job.errors or job.alarm is not None)     # full only after a good end
        self.laser.bar.setValue(int(frac * 1000) if whole else min(int(frac * 1000), 990))
        meta = self._job_meta
        if tail:
            self.laser.remaining.setText(_txt("job.last_moves"))
        elif meta and runs:
            left = max(0.0, meta["estimated"] * (1 - frac))
            from ..core.estimate import fmt_time
            self.laser.remaining.setText(f"noch ~{fmt_time(left)}")
        elif not runs:                         # also after a STOP or an error: nothing is left then
            self.laser.remaining.setText("")
        if job.finished:
            txt += f"  fertig in {job.seconds:.0f} s"
        elif getattr(job, "restarted", False):     # before the alarm: the restart is the cause
            txt += "  abgebrochen (Steuerung neu gestartet)"
        elif job.alarm is not None:
            txt += f"  ALARM:{job.alarm}"
        elif job.errors:                       # an error aborts the job: name the error, not just "aborted"
            txt += f"  Fehler: {job.errors[0]}"
            if job.errors[0][2] == 20 and (getattr(self, "rotary", {}) or {}).get("axis") == "A" \
                    and (getattr(self, "rotary", {}) or {}).get("enabled"):
                txt += " (Steuerung kennt die A-Achse nicht: Rotary Setup auf Y stellen)"
        elif job.aborted:
            txt += "  abgebrochen"
        self.laser.progress.setText(txt)
        done = job.finished or job.aborted or job.alarm is not None or bool(job.errors)
        if done and not job.finished and meta and not meta.get("z_dropped"):
            # whatever ended the job early (error, a stop from elsewhere, send backlog, controller
            # restart): Z may stand lower than the reference says, the bed zero is not sure either
            meta["z_dropped"] = True
            if hasattr(self, "invalidate_reference"):
                self.invalidate_reference("Auftrag nicht fertig, Z steht evtl. tiefer")
            if hasattr(self, "invalidate_bed"):
                self.invalidate_bed("Auftrag nicht fertig")
        if meta and done and not meta["logged"] and (job.finished or job.seconds > 0 or job.aborted):
            meta["logged"] = True
            if getattr(self, "_marks_phase", None) is not None:
                self._marks_phase_done(job)      # only the crosses ran: no job end yet (serial numbers ...)
            elif hasattr(self, "_job_finished") and not meta.get("foreign"):
                self._job_finished(job)
            if hasattr(self, "aux_event"):
                restarted = getattr(job, "restarted", False)
                self.aux_event("end" if job.finished else "abort" if job.aborted and job.alarm is None
                               and not job.errors and not restarted else "error")
            self._log_job(meta, job)
