"""Assistant "Kamerahöhe & Lage" for the overview camera.

Once instead of burning crosses for every plate thickness:
  1. check: lens calibrated, alignment present
  2. support: how high the honeycomb (or any support) lies above the bare bed
  3. camera position: computed from lens + alignment (height above the bed, point below the lens)
  4. optional fixed frame marks: four stickers, clicked once; every photo is then checked
     for a slipped camera and corrected
  5. summary
Afterwards the overlay is right for every plate thickness entered in the Laser panel.
Guidance like the lens assistant: one big bar says what to do now, a progress line shows the
step, a coloured line says whether the result is good.
"""
from __future__ import annotations
from .number_field import ExactSpin
from .winfit import fit_resize

import copy

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QRadioButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from ..camera import drift
from ..camera.lens import lens_grade
from ..camera.capture import array_to_qimage, qimage_to_array
from ..camera.pose import decide, edge_shift, pose_from_camera
from ..camera.store import CameraConfig
from . import trace
from .first_drive import Consent
from .texts import t
from .glas_dialog import InfoButton, NoticeLabel, info_box
from .head_pad import StepButton
from .tool_window import Picture
from .wizard_base import Page, WizardBase

GOOD, WARN, BAD = "#30b050", "#d08020", "#e04040"
MARK_HINT = {0: "vorne links (unten links im Bild)", 1: "vorne rechts (unten rechts im Bild)",
             2: "hinten rechts (oben rechts im Bild)", 3: "hinten links (oben links im Bild)"}


def _big(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet("font-size: 15px; padding: 2px;")
    return lab


class SidePicture(Picture):
    """The machine from the side: bed, support, material and the camera above, with what is known of the heights."""

    def __init__(self, dlg):
        super().__init__(136, dlg)
        self.dlg = dlg

    def draw(self, p, r, pal):
        d = self.dlg
        if not hasattr(d, "offset"):
            return
        b, pose = d.offset.value(), d.pose or {}
        high = float(pose.get("height") or 0.0) if d.pose_ok else 0.0
        bed = r.bottom() - 24
        x0, x1 = r.left() + r.width() * 0.18, r.right() - r.width() * 0.18
        support = 0.0 if b <= 0 else min(34.0, 10.0 + b * 0.5)
        p.setPen(QPen(pal["edge"], 3))
        p.drawLine(QPointF(x0, bed), QPointF(x1, bed))
        p.setPen(pal["soft"])
        p.drawText(QRectF(x0, bed + 4, x1 - x0, 18), Qt.AlignCenter, t("camheight.pic.bed"))
        if support:                                         # honeycomb
            p.setPen(QPen(pal["soft"], 1.2))
            step = 12.0
            n = int((x1 - x0 - 40) / step)
            for i in range(n + 1):
                x = x0 + 20 + i * step
                p.drawLine(QPointF(x, bed - 1), QPointF(x, bed - support))
            p.drawLine(QPointF(x0 + 20, bed - support), QPointF(x0 + 20 + n * step, bed - support))
            p.setPen(pal["accent"])
            p.drawText(QRectF(x1 + 4, bed - support / 2 - 10, 90, 20), Qt.AlignVCenter | Qt.AlignLeft, f"{b:g} mm")
        p.setPen(QPen(QColor("#a87d45"), 1))
        p.setBrush(QColor("#d9b27c"))
        p.drawRect(QRectF(x0 + 50, bed - support - 9, x1 - x0 - 100, 8))
        cx, cy = r.center().x(), r.top() + 14
        p.setPen(Qt.NoPen)
        view = QColor(pal["accent"])
        view.setAlpha(38)
        p.setBrush(view)
        p.drawPolygon([QPointF(cx, cy + 12), QPointF(x0 + 50, bed - support - 9), QPointF(x1 - 50, bed - support - 9)])
        p.setPen(QPen(pal["accent"], 2))
        p.setBrush(pal["ground"].lighter(160))
        p.drawRoundedRect(QRectF(cx - 18, cy - 10, 36, 20), 3, 3)
        p.drawEllipse(QPointF(cx, cy + 12), 5, 5)
        lx = x0 - 14                                        # height of the camera above the bare bed
        p.setPen(QPen(pal["ok"] if high > 0 else pal["soft"], 1.6, Qt.SolidLine if high > 0 else Qt.DashLine))
        p.drawLine(QPointF(lx, cy + 12), QPointF(lx, bed))
        for y in (cy + 12, bed):
            p.drawLine(QPointF(lx - 5, y), QPointF(lx + 5, y))
        p.drawText(QRectF(lx - 86, (cy + bed) / 2 - 10, 78, 20), Qt.AlignVCenter | Qt.AlignRight,
                   f"{high:.0f} mm" if high > 0 else "?")


class CameraHeightWizard(WizardBase):
    """The first assistant on the shared frame (wizard_base): the frame walks, ticks and locks; this class only
    describes its five pages. ``go(i)``, ``step_lbl``, ``progress``, ``b_prev`` and ``b_done`` stay as names for
    the callers and tests that knew the old dialog."""
    STEPS = ["Voraussetzungen", "Auflage", "Kamera-Lage", "Feste Marken", "Fertig"]
    KEYS = ("pre", "support", "pose", "marks", "summary")

    def __init__(self, cam: CameraConfig, panel, parent=None):
        super().__init__(parent)
        from .camera_panel import ClickView, _Runner, stop_button
        self.setWindowTitle(f"Kamerahöhe & Lage: {cam.name}")
        self.orig, self.panel = cam, panel
        self.cam = copy.deepcopy(cam)
        self.runner = _Runner(getattr(panel, "host", None))
        # what came of the STOP has its own line: a photo that arrives late must not write over the emergency stop
        self.b_stop_own, self.stop_note = stop_button(panel.host, self._stop_say), QLabel()
        self.stop_note.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.b_stop_own)
        row.addWidget(self.stop_note, 1)
        self.layout().insertLayout(0, row)
        self._photo_revision = 0
        self.pose: dict | None = None
        self.pose_ok = False
        self.img: np.ndarray | None = None
        self.clicks: list[tuple[float, float]] = []
        self.new_marks: dict | None = cam.marks
        self.test_result: drift.DriftResult | None = None
        doc = panel.host.doc
        self.bed = (float(doc.width), float(doc.height))

        self._built: list[QWidget] = []
        self._ok: dict[int, bool] = {}
        self.step_lbl, self.progress = self.headline, self.steps_lbl       # the old names
        self.b_prev, self.b_done = self.b_back, self.b_finish

        # ---- 0 prerequisites
        p = QWidget(); pl = QVBoxLayout(p)
        self.pre_lens = _big(); self.pre_align = _big(); self.pre_orient = _big()
        for w in (self.pre_lens, self.pre_align):
            w.setTextFormat(Qt.RichText)
        self.pre_hint = NoticeLabel(t("camheight.save_hint"), kind="attention")
        pl.addWidget(self.pre_hint)
        row = QHBoxLayout()
        self.b_lens = QPushButton("Linse kalibrieren…"); self.b_lens.clicked.connect(self._do_lens)
        self.b_align = StepButton(self.refresh, self)
        self.b_capture = StepButton(self.refresh, self)
        self.nav.insertWidget(self.nav.indexOf(self.b_next), self.b_align)
        self.nav.insertWidget(self.nav.indexOf(self.b_next), self.b_capture)
        row.addWidget(self.b_lens); row.addStretch(1)
        for w in (self.pre_lens, self.pre_align, self.pre_orient):
            pl.addWidget(w)
        pl.addLayout(row)
        pl.addWidget(SidePicture(self), 1)
        self._built.append(p)

        # ---- 1 support (honeycomb)
        p = QWidget(); pl = QVBoxLayout(p)
        self.side_support = SidePicture(self)
        pl.addWidget(self.side_support, 1)
        f = QFormLayout()
        self.offset = ExactSpin(); self.offset.setRange(0, 150); self.offset.setDecimals(1)
        self.offset.setSuffix(" mm"); self.offset.setValue(float(panel.bed_offset()))
        self.offset.setStyleSheet("font-size: 16px;")
        self.offset.valueChanged.connect(lambda *_: self._show_offset())
        f.addRow("Auflage über dem Bett", self.offset)
        pl.addLayout(f)
        self.b_z = QPushButton("Aus der Z-Position übernehmen")
        self.b_z.setToolTip("Nur mit „Fester Z-Bezug“: vorher „Bett-Null hier setzen“ auf dem nackten Bett, dann "
                            "Auflage einlegen und den Fokus von Hand auf ihre Oberfläche stellen")
        self.b_z.clicked.connect(self._offset_from_z)
        pl.addWidget(self.b_z)
        pl.addWidget(_big("Die vorhandenen Ausrichtungen (gebrannte Passmarken) lagen:"))
        self.r_bare = QRadioButton("direkt auf dem Bett (ohne diese Auflage)")
        self.r_on = QRadioButton("auf dieser Auflage")
        grp = QButtonGroup(self); grp.addButton(self.r_bare); grp.addButton(self.r_on)
        on = any(float(a.get("bed_offset", 0.0)) > 0 for a in cam.alignments)
        (self.r_on if on else self.r_bare).setChecked(True)
        for r in (self.r_bare, self.r_on):
            r.toggled.connect(lambda *_: self._show_offset())
            pl.addWidget(r)
        pl.addStretch(1)
        self._built.append(p)

        # ---- 2 camera position
        p = QWidget(); pl = QVBoxLayout(p)
        self.pose_txt = _big()
        self.pose_txt.setTextFormat(Qt.RichText)
        self.side_pose = SidePicture(self)
        self.pose_info = info_box()
        self.pose_more = InfoButton()
        self.pose_more.toggled.connect(self.pose_info.setVisible)
        self.pose_more.toggled.connect(self.side_pose.setHidden)
        pl.addWidget(self.side_pose, 1)
        pl.addWidget(self.pose_info)
        pl.addWidget(self.pose_txt)
        self.pose_form = f = QFormLayout()
        self.manual = ExactSpin(); self.manual.setRange(0, 3000); self.manual.setDecimals(1)
        self.manual.setSuffix(" mm"); self.manual.setSpecialValueText("unbekannt")
        self.manual.setValue(cam.cam_height)
        self.manual.setToolTip("Nur ohne Linsenkalibrierung: Abstand Objektiv – nacktes Bett, mit dem Zollstock")
        self.manual.valueChanged.connect(lambda *_: self._manual_changed())
        f.addRow("Kamerahöhe von Hand", self.manual)
        # cross check (M3): the focal length - and with it the height - is hard to see from one
        # alignment of an almost straight-down camera; a rough folding-rule value catches big errors
        self.measured = ExactSpin(); self.measured.setRange(0, 3000); self.measured.setDecimals(0)
        self.measured.setSuffix(" mm"); self.measured.setSpecialValueText("nicht gemessen")
        self.measured.setSingleStep(10)
        self.measured.setValue(float((cam.pose or {}).get("measured_mm") or 0.0))
        self.measured.setToolTip("Zur Kontrolle: Abstand Objektiv – nacktes Bett mit dem Zollstock, auf 2–3 cm "
                                 "genügt. Weicht die Rechnung um mehr als 10 % ab, sagt AxolBeam Bescheid.")
        self.measured.valueChanged.connect(lambda *_: self._measured_changed())
        f.addRow("Gegencheck: mit Zollstock gemessen", self.measured)
        pl.addLayout(f)
        b = QPushButton("Neu berechnen"); b.clicked.connect(self._compute_pose)
        actions = QHBoxLayout()
        actions.addWidget(b)
        actions.addStretch(1)
        actions.addWidget(self.pose_more)
        pl.addLayout(actions)
        self._built.append(p)

        # ---- 3 fixed frame marks
        p = QWidget(); pl = QVBoxLayout(p)
        self.use_marks = QCheckBox("Feste Marken benutzen (empfohlen, wenn die Kamera verrutschen kann)")
        self.use_marks.setChecked(bool(cam.marks))
        self.use_marks.toggled.connect(lambda *_: self._marks_step())
        pl.addWidget(self.use_marks)
        from .tools12_ui import _FlowBox
        row = _FlowBox()             # wraps: one long row made every page wider than a small screen
        self.b_photo = QPushButton(t("camheight.new_picture"))
        self.b_photo.setAutoDefault(False)
        self.b_photo.clicked.connect(self._take_photo)
        self.b_file = QPushButton("Foto laden…"); self.b_file.clicked.connect(self._load_photo)
        self.b_back_mark = QPushButton("Letzte Marke zurück"); self.b_back_mark.clicked.connect(self._undo_mark)
        self.b_test = QPushButton("Prüfen (neues Foto)"); self.b_test.clicked.connect(self._test_marks)
        self.check_each = QCheckBox("Bei jedem Foto prüfen und ausgleichen")
        self.check_each.setChecked(bool(getattr(panel.store, "drift_check", True)))
        self.mark_tools = row
        for w in (self.b_photo, self.b_file, self.b_back_mark, self.b_test, self.check_each):
            row.add(w)
        pl.addWidget(row)
        self.view = ClickView()
        self.view.setMinimumSize(320, 165)
        self.frame_summary = SidePicture(self)
        pl.addWidget(self.frame_summary, 1)
        self.view.clicked.connect(self._click)
        pl.addWidget(self.view, 1)
        from .usb_controls import PictureControls
        self.picture_controls = PictureControls(pl, self.mark_tools, self.orig, self.panel)
        self._built.append(p)

        # ---- 4 summary
        p = QWidget(); pl = QVBoxLayout(p)
        self.sum_txt = _big()
        self.sum_txt.setTextFormat(Qt.RichText)
        pl.addWidget(self.sum_txt)
        pl.addWidget(SidePicture(self), 1)
        self._built.append(p)

        fit_resize(self, 1050, 760)
        self.start()

    # ------------------------------------------------------------ navigation
    def make_pages(self):
        from . import i18n_de
        names = (("Requirements", "Support", "Camera pose", "Fixed marks", "Finish") if i18n_de.LANGUAGE == "en"
                 else self.STEPS)
        enter = (self._pre_step, self._offset_step, self._pose_step, self._marks_step, self._sum_step)

        done = {0: lambda: getattr(self, "pre_ok", True), 2: lambda: self.pose_ok}
        return [Page(self.KEYS[i], names[i], build=lambda i=i: self._built[i], enter=enter[i],
                     can_leave=lambda i=i: self._ok.get(i, True) or "wizard.not_yet", done=done.get(i))
                for i in range(5)]

    def _stop_say(self, text: str, good: bool):
        """Stays until the next STOP or until the window closes: nothing here watches the laser for it."""
        self.stop_note.setText(f"<span style='color:{GOOD if good else BAD}'>{text}</span>")
        trace.event(self.windowTitle(), f"Meldung: {text}")

    def _say(self, text: str, color: str = GOOD):
        self.say(text, color)

    def go(self, i):
        """By number (the old way: no questions asked, used by the pages' own buttons and the tests) or by key."""
        if isinstance(i, str):
            return super().go(i)
        self._show(max(0, min(len(self.STEPS) - 1, int(i))))
        return True

    def _set_next(self, ok: bool):
        self._ok[self._at] = bool(ok)
        self.side_pose.update()
        self.b_next.setEnabled(bool(ok) and not self.busy)

    def refresh(self):
        super().refresh()
        align = self._at == 0 and not self.pre_ok
        photo = self._at == 3 and self.use_marks.isChecked() and self.img is None and not self.new_marks
        self.b_align.setVisible(align)
        self.b_capture.setVisible(photo)
        self.b_align.offer(self._do_align, t(self._align_key), align and not self.busy)
        self.b_capture.offer(self._take_photo, t("camheight.photo"), photo and not self.busy)
        if align or photo:
            self.b_next.hide()
        if not self._ok.get(self._at, True):
            self.b_next.setEnabled(False)

    # ------------------------------------------------------------ step 0
    def _pre_step(self):
        c = self.cam
        aligned = any("C" in a for a in c.alignments)
        stale = c.stale_alignments()
        usable = aligned and len(stale) < sum(1 for a in c.alignments if "C" in a)
        self.pre_ok = aligned and (usable or not c.lens)
        grade = None
        if c.lens:
            grade, qtext = lens_grade(c.lens)
            col = {"good": GOOD, "warn": WARN}.get(grade, BAD)
            sign = {"good": "✓", "warn": "⚠"}.get(grade, "✗")
            self.pre_lens.setText(f"<span style='color:{col}'>{sign} Linse kalibriert: {qtext}</span>")
        else:
            self.pre_lens.setText("✗ Linse nicht kalibriert – ohne sie muss die Kamerahöhe von Hand gemessen "
                                  "werden. Besser: „Linse kalibrieren“.")
        if not aligned:
            self.pre_align.setText(t("camheight.no_align"))
        elif stale:
            self.pre_align.setText(f"<span style='color:{BAD}'>✗ {c.alignment_note()}</span>")
        else:
            note = c.alignment_note()
            check = any((a.get("rebased") or {}).get("how") == "Prüfung" for a in c.alignments)
            txt = t("camheight.align_count", n=len(c.alignments)) + (f" – {note}" if note else "")
            self.pre_align.setText(f"<span style='color:{WARN}'>⚠ {txt}</span>" if check else f"✓ {txt}")
        note = c.orientation_note()
        self.pre_orient.setText(f"ℹ {note}" if note else "")
        self.b_lens.setVisible(not c.lens or grade == "bad")
        self.pre_hint.setVisible(not self.pre_ok or not self.b_lens.isHidden())
        self.b_lens.setText("Linse kalibrieren…" if not c.lens else "Linse neu kalibrieren…")
        self._align_key = "camheight.realign" if aligned else "camheight.align"
        if aligned and not usable and c.lens:
            self.step_lbl.setText("Schritt 1 von 5: Die Ausrichtung gehört zu einer anderen Linse. Bitte „Neu "
                                  "ausrichten…“ – sonst lässt sich die Kamerahöhe nicht berechnen.")
            self._say("Ausrichtung passt nicht zur Linse.", BAD)
        elif aligned:
            if c.lens and grade == "bad":
                self.step_lbl.setText("Schritt 1 von 5: Die Linse ist unsicher – besser neu kalibrieren. Sonst die "
                                      "Kamerahöhe in Schritt 3 mit dem Zollstock gegenprüfen. „Weiter“ geht.")
                self._say("Linse unsicher.", BAD)
            elif not c.lens:            # the headline fits the red line below it (KH1)
                self.step_lbl.setText(t("camheight.nolens"))
                self._say(t("camheight.nolens.state"), WARN)
            else:
                self.step_lbl.setText("Schritt 1 von 5: Alles Nötige ist da. „Weiter“ drücken.")
                self._say("Linse und Ausrichtung vorhanden.", WARN if grade == "warn" else GOOD)
        else:
            self.step_lbl.setText("Schritt 1 von 5: Zuerst „Am Arbeitsbereich ausrichten“ (einmalig).")
            self._say("Ohne Ausrichtung geht es nicht weiter.", BAD)
        self._set_next(self.pre_ok)
        self.refresh()

    def _refresh_copy(self):
        self.cam = copy.deepcopy(self.orig)
        self.new_marks = self.orig.marks
        self.img, self.clicks, self.test_result = None, [], None
        self.view.set_image(QImage())
        self.view.set_marks([], [])
        self._pre_step()

    def _do_lens(self):
        self.panel.calibrate_lens(self.orig)
        self._refresh_copy()

    def _do_align(self):
        self.panel.calibrate(self.orig)
        self._refresh_copy()

    # ------------------------------------------------------------ step 1
    def _offset_step(self):
        self.step_lbl.setText(t("camheight.support_title"))
        host = self.panel.host
        self.b_z.setVisible(getattr(host, "bed_z", None) is not None)
        self._show_offset()
        self._set_next(True)

    def _apply_offset(self, cam: CameraConfig):
        b = self.offset.value() if self.r_on.isChecked() else 0.0
        for a in cam.alignments:
            if "C" in a:
                a["bed_offset"] = float(b)

    def _show_offset(self):
        b = self.offset.value()
        self.side_support.update()
        if b <= 0:
            self._say("Keine Auflage: das Material liegt auf dem Bett.")
        else:
            self._say(f"Auflage {b:g} mm: AxolBeam rechnet jede Plattenstärke auf diese Höhe obendrauf.")

    def _offset_from_z(self):
        host = self.panel.host
        drv = host.driver() if hasattr(host, "driver") else None
        st = getattr(drv, "status", None)
        mpos = getattr(st, "mpos", None)
        bed_z = getattr(host, "bed_z", None)
        if bed_z is None or not mpos or len(mpos) < 3:
            self._say("Dafür „Fester Z-Bezug“ wählen, auf dem nackten Bett „Bett-Null hier setzen“, dann den "
                      "Fokus auf die Auflage stellen.", WARN)
            return
        self.offset.setValue(abs(float(mpos[2]) - float(bed_z)))
        self._say(f"Übernommen: {self.offset.value():.1f} mm (Unterschied der Z-Position).")

    # ------------------------------------------------------------ step 2
    def _pose_step(self):
        self.pose_more.setChecked(False)
        self.step_lbl.setText(t("camheight.pose_title"))
        self._compute_pose()

    def _compute_pose(self):
        c = copy.deepcopy(self.cam)
        self._apply_offset(c)
        self.pose_form.setRowVisible(self.manual, not c.lens)
        self.pose_form.setRowVisible(self.measured, bool(c.lens))
        self.pose_more.hide()
        self.pose_more.setChecked(False)
        self.pose, self.pose_ok = None, False
        if not c.lens:
            h = self.manual.value()
            self.pose_txt.setText("Ohne Linsenkalibrierung lässt sich die Höhe nicht berechnen. Abstand vom "
                                  "Objektiv bis zum nackten Bett messen und unten eintragen (auf 1 cm genügt).")
            self.pose_ok = h > 0
            if h > 0:
                self.pose = {"from": "manual", "height": h, "nadir": None}
                self._say(f"Höhe {h:.0f} mm von Hand. Der Punkt unter der Kamera wird in der Bildmitte "
                          "angenommen.", WARN)
            else:
                self._say("Bitte die Kamerahöhe eintragen.", BAD)
            self._set_next(True)
            return
        try:
            p = pose_from_camera(c)
        except ValueError as e:
            self.pose_txt.setText(f"Nicht berechenbar: {e}")
            self._say("Lage nicht berechenbar. Linse oder Ausrichtung neu machen.", BAD)
            self._set_next(True)
            return
        measured = self.measured.value() or None
        ok, notes, use, verdict = decide(p, *self.bed, lens=c.lens, measured=measured)
        self.pose, self.pose_ok = use, ok
        H = use["height"]
        shift = edge_shift(H, p["nadir"], 6.0, *self.bed)
        if verdict == "measured":
            head = (f"AxolBeam nimmt die <b>gemessene Höhe {H:.0f} mm</b> (berechnet wären {p['height']:.0f} mm – "
                    "die Rechnung ist hier nicht verlässlich).<br>")
        else:
            head = f"Die Kamera hängt <b>{p['height']:.0f} mm</b> über dem nackten Bett.<br>"
        txt = head.removesuffix("<br>")
        details = (f"X {p['nadir'][0]:.0f} mm · Y {p['nadir'][1]:.0f} mm · {p['tilt_deg']:.1f}° · "
                   f"{p['rms_px']:.2f} px")
        if p.get("n", 1) > 1:
            details += t("camheight.alignments", count=p["n"], spread=f"{p['spread_mm']:.1f}")
        self.pose_info.setText(t("camheight.details", values=details, shift=f"{shift:.1f}"))
        self.pose_more.show()
        if notes:
            txt += "<br>" + "<br>".join("⚠ " + n for n in notes)
        self.pose_txt.setText(txt)
        if verdict == "need_measure":
            self.step_lbl.setText("Schritt 3 von 5: Die Linse ist unsicher, die berechnete Höhe darum auch. Bitte "
                                  "den Abstand Objektiv – nacktes Bett mit dem Zollstock messen und unten bei "
                                  "„Gegencheck“ eintragen. Ohne Messung wird die Höhe nicht übernommen.")
            self._say(f"Höhe unsicher (berechnet {p['height']:.0f} mm) – mit dem Zollstock messen und eintragen.", BAD)
        elif verdict == "measured":
            self.step_lbl.setText("Schritt 3 von 5: AxolBeam übernimmt die gemessene Höhe. Besser später die Linse "
                                  "neu kalibrieren (Brett deutlich schräg). „Weiter“ drücken.")
            self._say(f"Gemessene Höhe {H:.0f} mm wird übernommen (Rechnung {p['height']:.0f} mm verworfen).", WARN)
        elif ok:
            self._say("Gut: die Lage ist plausibel." if not notes else
                      "Lage übernommen, aber Hinweise beachten.", WARN if notes else GOOD)
        else:
            self._say("Ergebnis unplausibel – wird nicht übernommen. Linse oder Ausrichtung neu machen.", BAD)
        self._set_next(True)

    def _measured_changed(self):
        if self.cam.lens and self._at == 2:
            self._compute_pose()

    def _manual_changed(self):
        if not self.cam.lens and self._at == 2:
            self._compute_pose()

    # ------------------------------------------------------------ step 3
    def _marks_step(self):
        on = self.use_marks.isChecked()
        if self._at != 3:
            return
        if not on:
            self._cancel_picture()
        self._set_next(not on or bool(self.new_marks))
        self.b_photo.setVisible(on and (self.img is not None or bool(self.new_marks)))
        for w in (self.b_file, self.b_back_mark, self.b_test, self.check_each):
            w.setVisible(on)
        self.view.setVisible(on and self.img is not None)
        self.frame_summary.setVisible(not on or self.img is None)
        self.mark_tools.setVisible(on)
        self.b_back_mark.setVisible(on and bool(self.clicks))
        self.b_test.setVisible(on and bool(self.new_marks))
        self.b_test.setEnabled(on and bool(self.new_marks))
        self.refresh()
        if not on:
            self.step_lbl.setText("Schritt 4 von 5 (freiwillig): Feste Marken. Ohne sie „Weiter“ drücken.")
            self._say("Ohne feste Marken merkt AxolBeam nicht, wenn die Kamera verrutscht.", WARN)
            return
        if self.img is None:
            self.step_lbl.setText(t("camheight.existing" if self.new_marks else "camheight.stickers"))
            self._say("")
            if self.new_marks:
                self._say(t("camheight.saved"))
            return
        n = len(self.clicks)
        if n < 4:
            self.step_lbl.setText(f"Schritt 4 von 5: Klicke Marke {n + 1} von 4: {MARK_HINT[n]}. "
                                  "Mausrad zoomt.")
        else:
            self.step_lbl.setText(t("camheight.mark_complete"))

    def _cancel_picture(self):
        self._photo_revision += 1
        self.runner.revoke()

    def on_leave_page(self, page):
        if self._at == 3:
            self._cancel_picture()

    def done(self, r):
        self._cancel_picture()
        super().done(r)

    def _request_picture(self, callback):
        self._cancel_picture()
        revision = self._photo_revision

        def receive(img, err):
            if revision == self._photo_revision:
                callback(img, err)

        self.runner.run(lambda: self.panel.main_photo(self.orig), receive, Consent(self.runner.host, self))

    def _take_photo(self):
        self._say("Foto über die Hauptkamera …", WARN)
        self._request_picture(self._got_photo)

    def _load_photo(self):
        p, _ = QFileDialog.getOpenFileName(self, "Foto", "", "Bilder (*.png *.jpg *.jpeg *.bmp)")
        if p:
            self._cancel_picture()
            self._got_photo(qimage_to_array(QImage(p)), None)

    def _turn(self, img: np.ndarray) -> np.ndarray:
        from .camera_panel import apply_image_settings, geometry_only
        return apply_image_settings(img, geometry_only(self.cam.settings))

    def _got_photo(self, img, err):
        if err is not None or img is None:
            self._say(f"Kein Foto: {err}", BAD)
            return
        self.new_marks = self.test_result = None
        self.img = self._turn(img)
        self.clicks = []
        self.view.set_image(array_to_qimage(self.img))
        self.view.set_marks([], [])
        self._say("Foto da.")
        self._marks_step()

    def _click(self, x, y):
        if self._at != 3 or not self.use_marks.isChecked() or self.img is None or len(self.clicks) >= 4:
            return
        q = drift.refine_point(self.img, x, y, radius=max(20, int(self.img.shape[1] / 100)))
        moved = np.hypot(q[0] - x, q[1] - y)
        self.clicks.append(q)
        self.view.set_marks(self.clicks, [str(i + 1) for i in range(len(self.clicks))], color="#30d050")
        self._say(f"Marke {len(self.clicks)} gesetzt" + (" (auf die Mitte des Aufklebers gerückt)." if moved > 1 else
                                                         " (keine runde Marke erkannt – genau in die Mitte klicken)."),
                  GOOD if moved > 1 else WARN)
        if len(self.clicks) == 4:
            try:
                self.new_marks = drift.make_marks(self.img, self.clicks, self.cam.orient())
                self._say("")
            except ValueError as e:
                self._undo_mark()
                self._say(str(e), BAD)
        self._marks_step()

    def _undo_mark(self):
        if self.clicks:
            self._cancel_picture()
            self.new_marks = self.test_result = None
            self.clicks.pop()
            self._say("")
            self.view.set_marks(self.clicks, [str(i + 1) for i in range(len(self.clicks))], color="#30d050")
            self._marks_step()

    def _test_marks(self):
        if not self.new_marks:
            self._say("Erst die 4 Marken anklicken.", WARN)
            return
        self._say("Prüffoto …", WARN)
        self._request_picture(self._tested)

    def _tested(self, img, err):
        if err is not None or img is None:
            self._say(f"Kein Foto: {err}", BAD)
            return
        cal = self.panel.calibration(self.orig)
        img = self._turn(img)
        res = drift.check(img, self.new_marks, cal.for_image(img.shape[1], img.shape[0]) if cal else None)
        self.test_result = res
        if res.pts:
            ok = [p for p in res.pts if p[0] == p[0]]
            self.view.set_image(array_to_qimage(img))
            self.view.set_marks(ok, ["✓"] * len(ok), color="#30d050")
        color = {"same": GOOD, "corrected": GOOD, "warn": WARN}.get(res.level, BAD)
        self._say({"same": "Alle Marken wiedergefunden, Kamera unverändert. Sehr gut."}.get(res.level, res.text), color)

    # ------------------------------------------------------------ step 4
    def _sum_step(self):
        if self.pose and self.pose_ok:
            self.step_lbl.setText(t("camheight.finish"))
        else:
            self.step_lbl.setText(t("camheight.finish_without_height"))
        lines = []
        if self.pose and self.pose_ok:
            lines.append(f"✓ Kamerahöhe {self.pose['height']:.0f} mm über dem Bett"
                         + {"manual": " (von Hand)", "lens+alignment+measured": " (mit Zollstock gemessen)"}.get(
                             self.pose.get("from"), " (berechnet)"))
        else:
            lines.append("✗ Kamerahöhe nicht übernommen (bleibt wie bisher: "
                         + (f"{self.orig.cam_height:.0f} mm)" if self.orig.cam_height > 0 else "unbekannt)"))
        b = self.offset.value()
        lines.append(f"✓ Auflage {b:g} mm" if b else "✓ Keine Auflage")
        if self.use_marks.isChecked() and self.new_marks:
            lines.append("✓ Feste Marken eingemessen" + (", werden bei jedem Foto geprüft"
                                                         if self.check_each.isChecked() else ", Prüfung aus"))
        else:
            lines.append("○ Keine festen Marken")
        self.sum_txt.setText("<br>".join(lines))
        self._say("")

    # ------------------------------------------------------------ result
    def apply(self):
        """Write the result into the real camera and the store (called by the panel after OK)."""
        c, st = self.orig, self.panel.store
        st.bed_offset = float(self.offset.value())
        self._apply_offset(c)
        if self.pose and self.pose_ok:
            if self.pose.get("from") == "manual":
                c.cam_height = float(self.pose["height"])
                c.nadir = None                  # an old computed point below the lens no longer fits (N3)
                c.pose = {"from": "manual", "height": c.cam_height}
            else:
                c.cam_height, c.nadir = float(self.pose["height"]), tuple(self.pose["nadir"])
                c.pose = {k: v for k, v in self.pose.items() if k not in ("R", "centre")}
        c.marks = self.new_marks if self.use_marks.isChecked() else None
        st.drift_check = bool(self.check_each.isChecked())

    def summary(self) -> str:
        c = self.orig
        h = f"Kamerahöhe {c.cam_height:.0f} mm" if c.cam_height > 0 else "Kamerahöhe unbekannt"
        b = self.panel.bed_offset()
        return (f"{h}, Auflage {b:g} mm" + (", feste Marken aktiv" if c.marks else "")
                + (". Das Overlay passt sich jetzt jeder Plattenstärke an." if c.cam_height > 0 else
                   ". Ohne Kamerahöhe passt sich das Overlay noch nicht an die Plattenstärke an."))
