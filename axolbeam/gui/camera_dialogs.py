"""Camera dialogs: Manage Cameras ("Device Cameras"), Add Camera assistant,
Edit Camera, camera settings."""
from __future__ import annotations
from .dialog_actions import DialogActions
from .number_field import ExactSpin
from .camera_state import show_waiting
from .winfit import fit_resize

import copy
import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from ..camera.calib import OverviewCalibration
from ..camera import win_endoscope
from ..camera.live import feed
from ..camera.store import HEAD_CENTRE, ROLES, CameraConfig, CameraStore, estimate_camera_height
from .camera_live import FrameView
from .glas_dialog import GlasBackground, InfoButton, info_box
from .texts import bind, t as tx

ROLE_NAME = {"overview": "Übersichtskamera", "head": "Kopfkamera", "other": "Sonstige"}
KIND_NAME = {"USB Camera": "USB-Kamera", "USB Endoskop": "Kopfkamera (USB)",
             "Network Camera / HTTP Camera": "Netzwerkkamera (HTTP)", "Network Camera / RTSP": "Netzwerkkamera (RTSP)"}
ROLE_TEXT = {"overview": "Übersichtskamera (fest über dem Bett)", "head": "Kopfkamera (fährt mit dem Kopf)",
             "other": "Sonstige (nur Live-Bild)"}


def source_kind(src: str) -> str:
    if src.startswith("dshow:"):
        return "USB Camera"
    if src.startswith("endoskop"):
        return "USB Endoskop"
    if src.startswith(("http://", "https://")):
        return "Network Camera / HTTP Camera"
    if src.startswith("rtsp://"):
        return "Network Camera / RTSP"
    if src.startswith("file:"):
        return "Datei"
    return "Quelle"


def _endoscope_present() -> bool:
    """Detection never opens a video stream or executes a camera module on Windows."""
    try:
        if win_endoscope.WINDOWS:
            return win_endoscope.present()
        from ..camera.live import load_endoskop
        return load_endoskop().Camera().find() is not None
    except Exception:  # no USB backend; keep the regular cameras
        return False


def _endoscope_notice() -> str:
    if win_endoscope.WINDOWS:
        count = win_endoscope.connected()
        if count > 1:
            return "camera.endoscope.multiple"
        if count == 1 and not _endoscope_present():
            return "camera.endoscope.winusb"
    return ""


def list_usb_cameras(timeout: float = 2.5, *, on_notice=None) -> list[tuple[str, list[str]]]:
    """[(source, [resolutions])] of attached cameras; never blocks longer than `timeout`."""
    out = []
    try:
        from PySide6.QtMultimedia import QMediaDevices
        for d in QMediaDevices.videoInputs():
            res = sorted({f"{f.resolution().width()}x{f.resolution().height()}" for f in d.videoFormats()},
                         key=lambda r: -int(r.split("x")[0]) * int(r.split("x")[1]))
            out.append(("dshow:" + d.description(), res))
    except Exception:
        pass
    try:
        notice = _endoscope_notice()
    except OSError:
        notice = ""
    if notice and on_notice:
        on_notice(notice)
    if not notice and _endoscope_present():
        out.append(("endoskop", []))
    return out


class LivePreview(QWidget):
    """Small live picture of one source with a status line."""

    def __init__(self, source: str | None = None):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.view = FrameView()
        self.view.setMinimumSize(320, 200)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        v.addWidget(self.view, 1)
        v.addWidget(self.info)
        self.feed = None
        self.last = -1
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        if source:
            self.set_source(source)

    def set_source(self, source: str | None):
        if self.feed:
            self.feed.release()
            self.feed = None
        self.view.img = None
        self.view.update()
        self.info.setText("")
        self.view.message = tx("camera.connecting") if source else ""
        if source:
            self.feed = feed(source).start()
            self.last = -1
            self.timer.start(100)
        else:
            self.timer.stop()

    def _tick(self):
        f = self.feed
        if not f:
            return
        if f.frame is not None and getattr(f, "error", None):     # an old picture with a failing camera: say so
            self.info.setText(tx("camera.stale"))
            self.info.setToolTip(str(f.status))
            return
        if f.frame is None or f.count == self.last:
            if f.frame is None:              # one sentence, in the picture area only (not twice)
                show_waiting(self.info, f)
                if self.view.message != self.info.text():
                    self.view.message = self.info.text()
                    self.view.setToolTip(self.info.toolTip())
                    self.view.update()
                self.info.setText("")
            return
        self.view.message = ""
        self.view.setToolTip("")
        self.last = f.count
        from ..camera.capture import array_to_qimage
        img = f.frame
        self.view.set_frame(array_to_qimage(img))
        self.info.setText(f"{img.shape[1]} × {img.shape[0]} Pixel, {f.fps:.1f} Bilder/s")

    def stop(self):
        self.timer.stop()
        if self.feed:
            self.feed.release()
            self.feed = None


# --------------------------------------------------------------- add camera
class AddCameraDialog(GlasBackground, QDialog):
    """All cameras live side by side, a click gives each its role (same view as in the setup wizard). Works on
    a copy: .cams is the new list after "Fertig", .added are the cameras that were not there before."""

    def __init__(self, cams: list, parent=None, finder=None):
        super().__init__(parent)
        from .camera_assign import CameraAssign, find_streams
        from .winfit import wizard_body
        self.setWindowTitle("Kamera hinzufügen")
        self.cams = copy.deepcopy(cams)
        self._known = len(self.cams)
        v = QVBoxLayout(self)
        body = wizard_body(v)
        def find_usb():
            return list_usb_cameras(on_notice=self.assign.endoscope_notice)

        self.assign = CameraAssign(self.cams, finder or find_usb, network=find_streams if finder is None else None)
        body.addWidget(self.assign)
        body.addStretch(1)
        row = QHBoxLayout()
        b_cancel = QPushButton("Abbrechen")
        b_cancel.clicked.connect(self.reject)
        b_done = QPushButton("Fertig")
        b_done.setDefault(True)
        b_done.setObjectName("primary")
        b_done.setStyleSheet("min-height: 18px;")
        b_done.clicked.connect(self.accept)
        row.addStretch(1)
        row.addWidget(b_cancel)
        row.addWidget(b_done)
        v.addLayout(row)
        fit_resize(self, 760, 620)
        self.assign.search()

    @property
    def added(self) -> list:
        return self.cams[self._known:]


# -------------------------------------------------------------- edit camera
class RegionDialog(GlasBackground, QDialog):
    """Head camera: drag a rectangle over the sharp part of a photo. .region = image fractions."""
    MIN_PART = 0.05                 # smaller is a slip of the mouse, not a picture area

    def __init__(self, img, region=None, parent=None):
        super().__init__(parent)
        from ..camera.capture import array_to_qimage
        from .camera_panel import ClickView
        bind(self, "camedit.region.title", "windowTitle")
        self.region = region
        self.size_px = (img.shape[1], img.shape[0])
        v = QVBoxLayout(self)
        self.say = QLabel()
        self.say.setWordWrap(True)
        bind(self.say, "camedit.region.how")
        v.addWidget(self.say)
        self.view = ClickView()
        self.view.setMinimumSize(420, 260)
        self.view.region_mode = True
        self.view.set_image(array_to_qimage(img))
        self.view.regionChanged.connect(self.dragged)
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        b_no = QPushButton()
        bind(b_no, "common.cancel")
        b_no.clicked.connect(self.reject)
        self.b_use = QPushButton()
        bind(self.b_use, "camedit.region.use")
        self.b_use.setDefault(True)
        self.b_use.setObjectName("primary")
        self.b_use.setStyleSheet("min-height: 18px;")
        self.b_use.setEnabled(False)
        self.b_use.clicked.connect(self.accept)
        row.addWidget(b_no)
        row.addStretch(1)
        row.addWidget(self.b_use)
        v.addLayout(row)
        fit_resize(self, 820, 640)
        if region:
            self._outline()

    def _outline(self):
        w, h = self.size_px
        x0, y0, x1, y1 = self.region
        self.view.draw_polylines([[(x0 * w, y0 * h), (x1 * w, y0 * h), (x1 * w, y1 * h), (x0 * w, y1 * h),
                                   (x0 * w, y0 * h)]])

    def dragged(self, x0, y0, x1, y1):
        w, h = self.size_px
        r = (max(0.0, x0 / w), max(0.0, y0 / h), min(1.0, x1 / w), min(1.0, y1 / h))
        ok = r[2] - r[0] >= self.MIN_PART and r[3] - r[1] >= self.MIN_PART
        bind(self.say, "camedit.region.how" if ok else "camedit.region.small")
        self.b_use.setEnabled(ok)
        if ok:
            self.region = r


class EditCameraDialog(QDialog):
    """Edit Camera: name, role, source, lens calibration and workspace alignments."""

    def __init__(self, cam: CameraConfig, panel=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Edit Camera: {cam.name}")
        self.orig = cam
        self.cam = copy.deepcopy(cam)
        self.panel = panel
        self.action = None   # "lens" / "align" when the user wants a wizard after closing
        v = QHBoxLayout(self)
        left = QVBoxLayout()
        f = QFormLayout()
        self.name = QLineEdit(cam.name)
        self.role = QComboBox()
        for k, t in ROLE_TEXT.items():
            self.role.addItem(t, k)
        self.role.setCurrentIndex(list(ROLE_TEXT).index(cam.kind) if cam.kind in ROLE_TEXT else 0)
        self.source = QLineEdit(cam.source)
        self.source.setToolTip("dshow:<Name>[@1920x1080], endoskop, http://…, rtsp://…, file:<Bild oder Ordner>")
        self.warm = QSpinBox(); self.warm.setRange(0, 30); self.warm.setValue(int(cam.settings.get("warmup", 3)))
        self.main = QCheckBox("Hauptkamera (Vorschau läuft immer über sie)")
        self.main.setChecked(cam.main)
        f.addRow("Camera Name", self.name)
        f.addRow("Rolle", self.role)
        f.addRow("Source", self.source)
        f.addRow("", self.main)
        f.addRow("Nr Warm-up Frames", self.warm)
        left.addLayout(f)

        g = QGroupBox("Lens Calibration")
        gl = QVBoxLayout(g)
        self.lens_info = QLabel()
        gl.addWidget(self.lens_info)
        row = QHBoxLayout()
        for text, fn in (("Calibrate Lens...", self._calibrate), ("Import...", self._import_lens),
                         ("Remove", self._remove_lens)):
            b = QPushButton(text); b.clicked.connect(lambda _=False, f=fn: f()); row.addWidget(b)
            if fn == self._import_align:
                from .tips import tip
                tip(b, "Loads an alignment that was saved before as a calib.json file (for example from another PC).",
                    "Lädt eine Ausrichtung, die vorher als calib.json-Datei gespeichert wurde (zum Beispiel von einem anderen PC).")
        gl.addLayout(row)
        left.addWidget(g)

        g = QGroupBox("Workspace Alignment")
        gl = QVBoxLayout(g)
        self.al_list = QListWidget()
        self.al_list.setMaximumHeight(110)
        gl.addWidget(self.al_list)
        row = QHBoxLayout()
        for text, fn in (("Align to Workspace...", self._align), ("Import calib.json...", self._import_align),
                         ("Remove", self._remove_align)):
            b = QPushButton(text); b.clicked.connect(lambda _=False, f=fn: f()); row.addWidget(b)
        gl.addLayout(row)
        hf = QFormLayout()
        self.cam_h = ExactSpin(); self.cam_h.setRange(0, 3000); self.cam_h.setDecimals(1)
        self.cam_h.setSuffix(" mm"); self.cam_h.setSpecialValueText("unbekannt"); self.cam_h.setValue(cam.cam_height)
        b_h = QPushButton("Höhe berechnen")
        b_h.setToolTip("Rechnet die Höhe der Kamera über dem Bett aus: aus Linse und einer Ausrichtung, oder aus zwei "
                       "Ausrichtungen. Ausführlich mit Prüfung im Assistenten „Kamerahöhe & Lage“ (Rechtsklick "
                       "auf die Kamera).")
        b_h.clicked.connect(self._estimate_height)
        self.interp = QCheckBox("Interpolate Alignment Height")
        self.interp.setChecked(cam.interpolate)
        hf.addRow("Camera height above bed", self.cam_h)
        hf.addRow("", b_h)
        hf.addRow("", self.interp)
        gl.addLayout(hf)
        left.addWidget(g)
        left.addWidget(self._head_group(cam))
        self.role.currentIndexChanged.connect(lambda _i: self._show_head())
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b_exp = bb.addButton("Export...", QDialogButtonBox.ActionRole)
        b_exp.clicked.connect(self._export)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        left.addWidget(bb)
        v.addLayout(left)
        self.preview = LivePreview(cam.source)
        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        from .usb_controls import PictureControls
        self.picture_controls = PictureControls(
            right, self.preview, lambda: self.cam if self.source.text().strip() == self.cam.source else None,
            panel, save=lambda: None)  # Changes to this copy are committed with the dialog.
        right.addWidget(self.head_info)
        v.addLayout(right, 1)
        self.source.editingFinished.connect(lambda: self.preview.set_source(self.source.text().strip()))
        self.source.editingFinished.connect(self.picture_controls.refresh)
        fit_resize(self, 1000, 600)
        self._refresh()

    def _head_group(self, cam) -> QGroupBox:
        """Only for the head camera: Z height for a sharp picture and the part of the picture that is used."""
        self.head_box = g = QGroupBox()
        bind(g, "camedit.head.title", "title")
        gl = QVBoxLayout(g)
        f = QFormLayout()
        self.focus_h = ExactSpin()
        self.focus_h.setRange(-50, 50)
        self.focus_h.setDecimals(2)
        self.focus_h.setSuffix(" mm")
        self.focus_h.setValue(float(cam.focus_height or 0.0))
        lab = QLabel()
        bind(lab, "camedit.focus")
        row = QHBoxLayout()
        row.addWidget(self.focus_h, 1)
        self.b_head_info = InfoButton()
        row.addWidget(self.b_head_info)
        f.addRow(lab, row)
        self.region_text = QLabel()
        lab = QLabel()
        bind(lab, "camedit.region")
        f.addRow(lab, self.region_text)
        gl.addLayout(f)
        row = QHBoxLayout()
        self.b_region = QPushButton()
        bind(self.b_region, "camedit.region.set")
        self.b_region.clicked.connect(self.pick_region)
        self.b_whole = QPushButton()
        bind(self.b_whole, "camedit.region.reset")
        self.b_whole.clicked.connect(lambda: self._set_region(None))
        row.addWidget(self.b_region)
        row.addWidget(self.b_whole)
        gl.addLayout(row)
        self.head_info = info_box()
        bind(self.head_info, "camedit.head.info")
        self.head_info.hide()                           # stands under the live picture: there is room for it
        self.b_head_info.toggled.connect(self.head_info.setVisible)
        self._set_region(cam.usable)
        self._show_head()
        return g

    def _show_head(self):
        on = self.role.currentData() == "head"
        if hasattr(self, "region_text"):
            self._set_region(self.cam.usable)
        self.head_box.setVisible(on)
        if not on:
            self.b_head_info.setChecked(False)

    def _set_region(self, region):
        self.cam.usable = tuple(region) if region else None


        role = getattr(self, "role", None)
        head = (role.currentData() if role is not None else self.cam.kind) == "head"
        centre = HEAD_CENTRE if head and not self.cam.lens else None
        if region:
            bind(self.region_text, "camedit.region.part", w=round(100 * (region[2] - region[0])),
                 h=round(100 * (region[3] - region[1])))
        elif centre:
            bind(self.region_text, "camedit.region.centre", w=round(100 * (centre[2] - centre[0])),
                 h=round(100 * (centre[3] - centre[1])))
        else:
            bind(self.region_text, "camedit.region.all")
        bind(self.b_whole, "camedit.region.reset.centre" if centre else "camedit.region.reset")
        self.b_whole.setEnabled(bool(region))

    def pick_region(self):
        f = self.preview.feed
        img = f.frame if f is not None else None
        if img is None:
            QMessageBox.information(self, tx("camedit.region.title"), tx("camedit.region.nopic"))
            return
        from .camera_panel import straighten             # the area counts in the straightened photo, like the tiles
        dlg = RegionDialog(straighten(self.cam, img), self.cam.usable, self)
        if dlg.exec() and dlg.region:
            self._set_region(dlg.region)

    def _refresh(self):
        L = self.cam.lens
        if L:
            self.lens_info.setText(f"{'Fisheye' if L['model'] == 'fisheye' else 'Standard'}, "
                                   f"{L['size'][0]} × {L['size'][1]}, Restfehler {L['rms_px']:.2f} px, "
                                   f"{L.get('views', '?')} Bilder")
        else:
            self.lens_info.setText("Keine (Bild unkorrigiert)")
        self.al_list.clear()
        for a in self.cam.alignments:
            res = ""
            if "C" in a:
                res = f", {int(a['C'][0] * 2)} × {int(a['C'][1] * 2)}"
            elif "image_size" in a:
                res = f", {a['image_size'][0]} × {a['image_size'][1]}"
            err = f", ±{a['rms_mm']:.2f} mm" if a.get("rms_mm") is not None else ""
            warn = "  ⚠ passt nicht zur Linse – neu ausrichten" if a.get("stale") else ""
            if a.get("source_size") and not warn:
                warn = "  ⚠ anderes Bildformat als die Kamera jetzt – neu ausrichten"
            it = QListWidgetItem(f"{a.get('name', '')}  ·  Material {a.get('height', 0):g} mm{res}{err}  "
                                 f"{a.get('date', '')}{warn}")
            self.al_list.addItem(it)

    def _calibrate(self):
        self._apply_fields()
        self.action = "lens"
        self._ok()

    def _align(self):
        self._apply_fields()
        self.action = "align"
        self._ok()

    def _import_lens(self):
        p, _ = QFileDialog.getOpenFileName(self, "Linse laden", "", "AxolBeam-Kamera (*.lwcam)")
        if p:
            try:
                old, self.cam.lens = self.cam.lens, CameraConfig.import_file(p).lens
                notes = self.cam.lens_changed(old) + self.cam.rebase_alignments(self._bed())   # (H1)
                if notes:
                    QMessageBox.information(self, "Linse", "\n".join(notes))
            except Exception as e:
                QMessageBox.warning(self, "Linse", str(e))
            self._refresh()

    def _remove_lens(self):
        old, self.cam.lens = self.cam.lens, None
        notes = self.cam.lens_changed(old) + self.cam.rebase_alignments(self._bed())
        if notes:
            QMessageBox.information(self, "Linse", "\n".join(notes))
        self._refresh()

    def _bed(self):
        if self.panel is not None:
            return (self.panel.host.doc.width, self.panel.host.doc.height)
        return None

    def _import_align(self):
        p, _ = QFileDialog.getOpenFileName(self, "calib.json", "", "Kalibrierung (*.json)")
        if not p:
            return
        try:
            self.cam.add_alignment(OverviewCalibration.load(p), 0.0, os.path.basename(p), bed=self._bed())
        except Exception as e:
            QMessageBox.warning(self, "Import", f"Nicht lesbar: {e}")
        self._refresh()

    def _remove_align(self):
        i = self.al_list.currentRow()
        if 0 <= i < len(self.cam.alignments):
            del self.cam.alignments[i]
            self._refresh()

    def _estimate_height(self):
        from ..camera import orient as OR
        from ..camera.pose import decide, pose_from_camera
        if self.cam.lens:
            try:
                p = pose_from_camera(self.cam)
                bw, bh = self._bed() or (443.0, 397.0)
                ok, notes, use, verdict = decide(p, bw, bh, lens=self.cam.lens,
                                                 measured=(self.cam.pose or {}).get("measured_mm"))
                if ok:
                    self.cam.cam_height, self.cam.nadir = use["height"], tuple(use["nadir"])
                    self.cam.pose = {k: v for k, v in use.items() if k not in ("R", "centre")}
                    self.cam_h.setValue(use["height"])
                    return
                if verdict == "need_measure":
                    notes = ["Linse unsicher: Höhe mit dem Zollstock messen (Assistent „Kamerahöhe & Lage“)."] + notes
                QMessageBox.warning(self, "Kamerahöhe", " ".join(notes))
                return
            except ValueError:
                pass
        al = [OR.alignment_to(a, self.cam.orient()) for a in self.cam.alignments if "C" in a]
        if len(al) < 2:
            QMessageBox.information(self, "Kamerahöhe", "Dazu braucht es zwei Ausrichtungen bei verschiedenen "
                                    "Materialhöhen (z. B. auf der Wabe und auf einer 20-mm-Platte).")
            return
        a, b = al[0], al[-1]
        ca, cb = OverviewCalibration.from_dict(a), OverviewCalibration.from_dict(b)
        try:
            ca.lens = cb.lens = self.cam.lens_now()
        except ValueError:
            ca.lens = cb.lens = None
        H, n = estimate_camera_height(ca, CameraConfig.plane_z(a), cb, CameraConfig.plane_z(b),
                                      (2 * ca.C[0], 2 * ca.C[1]))
        if not (50 < H < 3000):
            QMessageBox.warning(self, "Kamerahöhe", f"Unplausibles Ergebnis ({H:.0f} mm). Ausrichtungen prüfen.")
            return
        self.cam.cam_height, self.cam.nadir = H, n
        self.cam.pose = {"from": "two alignments", "height": H, "nadir": list(n)}
        self.cam_h.setValue(H)

    def _apply_fields(self):
        c = self.cam
        c.name = self.name.text().strip() or c.name
        new_kind = self.role.currentData()
        c.set_role(new_kind)
        source = self.source.text().strip() or c.source
        if source != c.source and source not in (c.settings.get("usb_source"), c.settings.get("pi_stream")):
            for key in ("usb_source", "pi_stream", "pi_controls"):
                c.settings.pop(key, None)
        c.source = source
        c.main = self.main.isChecked() and c.kind == "overview"
        c.settings["warmup"] = self.warm.value()
        if abs(c.cam_height - self.cam_h.value()) > 0.05:      # typed by hand
            c.pose = {"from": "manual", "height": self.cam_h.value()}
        c.cam_height = self.cam_h.value()
        c.interpolate = self.interp.isChecked()
        if c.kind == "head":
            c.focus_height = float(self.focus_h.value()) or None

    def _export(self):
        self._apply_fields()
        p, _ = QFileDialog.getSaveFileName(self, "Kamera exportieren", f"{self.cam.name}.lwcam",
                                           "AxolBeam-Kamera (*.lwcam)")
        if p:
            self.cam.export(p)

    def _ok(self):
        self._apply_fields()
        self.orig.__dict__.update(copy.deepcopy(self.cam.__dict__))
        self.accept()

    def done(self, r):
        self.preview.stop()
        super().done(r)


# ------------------------------------------------------------ manage cameras
class ManageCamerasDialog(QDialog):
    """Device Cameras: list with Add New, Import, Edit, Remove, OK, Cancel.
    Works on a copy; Cancel discards everything."""

    def __init__(self, store: CameraStore, panel=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Device Cameras")
        self.store = store
        self.panel = panel
        self.cams = copy.deepcopy(store.cameras)
        self.pending: list = []        # (camera, "lens"/"align") to run after OK
        v = QVBoxLayout(self)
        self.list = QListWidget()
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_add = QPushButton("Add New...")
        self.b_imp = QPushButton("Import...")
        self.b_edit = QPushButton("Edit...")
        self.b_rem = QPushButton("Remove")
        for b, fn in ((self.b_add, self.add), (self.b_imp, self.import_cam), (self.b_edit, self.edit),
                      (self.b_rem, self.remove)):
            b.clicked.connect(lambda _=False, f=fn: f())
            row.addWidget(b)
        v.addLayout(row)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.list.currentRowChanged.connect(self._sel)
        self.list.itemDoubleClicked.connect(lambda *_: self.edit())
        fit_resize(self, 560, 380)
        self.refill()

    def refill(self, keep: int = -1):
        self.list.clear()
        for c in self.cams:
            star = "  ★" if c.main else ""
            from .setup_wizard_parts import tr
            kind = source_kind(c.source)
            self.list.addItem(f"{c.name}{star}  –  {tr(ROLE_NAME.get(c.kind, c.kind))} – {tr(KIND_NAME.get(kind, kind))}")
        if 0 <= keep < len(self.cams):
            self.list.setCurrentRow(keep)
        self._sel()

    def _sel(self, *_):
        on = 0 <= self.list.currentRow() < len(self.cams)
        self.b_edit.setEnabled(on)
        self.b_rem.setEnabled(on)

    def add(self):
        dlg = AddCameraDialog(self.cams, self)
        if dlg.exec():
            at = {id(c): k for k, c in enumerate(self.cams)}           # the dialog worked on copies
            self.pending = [(dlg.cams[at[id(c)]], what) for c, what in self.pending]
            self.cams = dlg.cams
            self.refill(len(self.cams) - 1)

    def import_cam(self):
        p, _ = QFileDialog.getOpenFileName(self, "Kamera importieren", "", "AxolBeam-Kamera (*.lwcam)")
        if p:
            try:
                self.cams.append(CameraConfig.import_file(p))
            except Exception as e:
                QMessageBox.warning(self, "Import", str(e))
                return
            self.refill(len(self.cams) - 1)

    def edit(self):
        i = self.list.currentRow()
        if not (0 <= i < len(self.cams)):
            return
        dlg = EditCameraDialog(self.cams[i], self.panel, self)
        if dlg.exec():
            if dlg.action:
                self.pending.append((self.cams[i], dlg.action))
            if self.cams[i].main:
                for j, c in enumerate(self.cams):
                    if j != i:
                        c.main = False
            self.refill(i)

    def remove(self):
        i = self.list.currentRow()
        if 0 <= i < len(self.cams):
            del self.cams[i]
            self.refill(max(0, i - 1))

    def _ok(self):
        self.store.cameras = self.cams
        self.store.ensure_main()
        self.store.save()
        self.accept()


# ----------------------------------------------------------- camera settings
class CameraSettingsDialog(QDialog):
    """Programmeinstellungen, Reiter Camera."""

    def __init__(self, store: CameraStore, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Einstellungen: Kamera")
        self.store = store
        f = QFormLayout(self)
        self.bw = QComboBox(); self.bw.addItem("Full Color", "color"); self.bw.addItem("Black and White", "bw")
        self.bw.setCurrentIndex(1 if store.overlay_bw else 0)
        self.quality = QComboBox()
        for t, v in (("Niedrig (1 Pixel/mm)", 1.0), ("Mittel (2 Pixel/mm)", 2.0), ("Hoch (4 Pixel/mm)", 4.0)):
            self.quality.addItem(t, v)
        q = getattr(store, "preview_ppm", 2.0)
        self.quality.setCurrentIndex({1.0: 0, 2.0: 1, 4.0: 2}.get(q, 1))
        self.stream = QCheckBox("Stream server")
        self.stream.setChecked(store.stream_on)
        self.port = QSpinBox(); self.port.setRange(1024, 65535); self.port.setValue(store.stream_port)
        self.lan = QCheckBox("Im Hausnetz freigeben (sonst nur dieser Rechner)")
        self.lan.setToolTip("Dann kann jedes Gerät im Heimnetz die Kameras sehen. Nur in einem vertrauten Netz einschalten.")
        self.lan.setChecked(store.stream_lan)
        self.px = ExactSpin(); self.py = ExactSpin()
        for sb in (self.px, self.py):
            sb.setRange(-1, 2000); sb.setDecimals(1); sb.setSuffix(" mm"); sb.setSpecialValueText("Vorgabe")
        self.px.setValue(store.park_xy[0] if store.park_xy else -1)
        self.py.setValue(store.park_xy[1] if store.park_xy else -1)
        self.ret = QCheckBox("Kopf nach dem Foto zurückfahren")
        self.ret.setChecked(store.return_head)
        self.upd = QCheckBox("Foto nach Verbinden und Homefahrt aktualisieren")
        self.upd.setChecked(store.update_on_connect)
        self.rec = ExactSpin(); self.rec.setRange(0.5, 600); self.rec.setValue(store.record_interval)
        self.rec.setSuffix(" s")
        f.addRow("Default Overlay Image", self.bw)
        f.addRow("Preview Quality", self.quality)
        f.addRow(self.stream)
        f.addRow("Port", self.port)
        f.addRow(self.lan)
        f.addRow("Foto-Position X (Vorgabe X0)", self.px)
        f.addRow("Foto-Position Y (Vorgabe ganz hinten)", self.py)
        f.addRow(self.ret)
        f.addRow(self.upd)
        f.addRow("Zeitraffer: Abstand", self.rec)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _ok(self):
        s = self.store
        s.overlay_bw = self.bw.currentIndex() == 1
        s.preview_ppm = self.quality.currentData()
        s.stream_on = self.stream.isChecked()
        s.stream_port = self.port.value()
        s.stream_lan = self.lan.isChecked()
        s.park_xy = (self.px.value(), self.py.value()) if self.px.value() >= 0 and self.py.value() >= 0 else None
        s.return_head = self.ret.isChecked()
        s.update_on_connect = self.upd.isChecked()
        s.record_interval = self.rec.value()
        s.save()
        self.accept()
