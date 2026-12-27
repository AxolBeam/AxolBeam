"""Images in the window (stage 11): import by drag and drop or clipboard, Crop
Image, Apply / Remove Mask, Adjust Image (Alt+I), Trace Image (Alt+T),
Convert to Bitmap (Ctrl+Shift+B), Save Processed Bitmap, Image options."""
from __future__ import annotations
from .dialog_actions import DialogActions
from .number_field import ExactSpin
from .texts import bind, t as _tx
from .winfit import fit_resize

import base64
import json
import os

import numpy as np
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QMessageBox, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ..core import raster as R
from ..core.document import Shape
from ..core.imageio import image_shape, is_image

ADJ_KEYS = (("gamma", "Gamma", 0.1, 5.0, 1.0, 2), ("contrast", "Contrast", -100.0, 100.0, 0.0, 0),
            ("brightness", "Brightness", -100.0, 100.0, 0.0, 0), ("enh_radius", "adjust.sharpen_radius", 0.0, 50.0, 0.0, 1),
            ("enh_amount", "adjust.sharpen_amount", 0.0, 500.0, 0.0, 0), ("denoise", "adjust.denoise", 0.0, 10.0, 0.0, 0))


def to_qimage(a01: np.ndarray) -> QImage:
    u8 = np.ascontiguousarray(np.clip(a01 * 255 + 0.5, 0, 255).astype(np.uint8))
    h, w = u8.shape
    return QImage(u8.data, w, h, w, QImage.Format_Grayscale8).copy()


class ImageToolsMixin:
    def _build_image_menus(self, em, tm, am):
        A = self._act
        em.addSeparator()
        em.addAction(A("Convert to Bitmap...", self.convert_to_bitmap, "Ctrl+Shift+B"))
        im = em.addMenu("Image options")
        im.addAction(A("Replace Image...", self.replace_image))
        im.addAction(A("Save Processed Bitmap...", self.save_processed_bitmap))
        im.addAction(A("Crop Image", self.crop_image))
        im.addAction(A("Apply Mask to Image", self.apply_mask))
        im.addAction(A("Remove Mask from Image", self.remove_mask))
        tm.addSeparator()
        tm.addAction(A("Adjust Image...", self.adjust_image, "Alt+I"))
        tm.addAction(A("Trace Image...", self.trace_image, "Alt+T"))
        self.setAcceptDrops(True)

    # ------------------------------------------------------------ helpers
    def _bitmaps(self):
        return [s for s in self.ordered_selection() if s.kind == "bitmap"]

    def _image_layer(self):
        """A layer for new pictures: the current one when it is an Image layer, else a free one."""
        cur = getattr(self, "current_layer", 0)
        if self.doc.layer(cur).mode == "image":
            return cur
        used = {s.layer for s in self.doc.shapes}
        free = next((i for i in range(30) if i not in used), 0)
        l = self.doc.layer(free)
        l.mode, l.action = "image", "image"
        return free

    def add_image_bytes(self, raw: bytes, name="", at=None):
        x, y = at if at else (self.doc.width / 2, self.doc.height / 2)
        from ..core.imageio import _dpi
        s = image_shape(raw, self._image_layer(), x, y, _dpi(name, raw))
        s.params["file"] = name
        self.add_shapes([s])
        return s

    # ------------------------------------------------------------ drag and drop, clipboard
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls() or ev.mimeData().hasImage():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        md = ev.mimeData()
        if md.hasUrls():
            for u in md.urls():
                p = u.toLocalFile()
                if p:
                    self.import_path(p, ask_project=True)
            ev.acceptProposedAction()
        elif md.hasImage():
            self.paste_image(QImage(md.imageData()))
            ev.acceptProposedAction()

    def paste_image(self, img: QImage | None = None) -> bool:
        """Clipboard picture onto the work area (Paste, when the clipboard holds an image)."""
        from PySide6.QtWidgets import QApplication
        if img is None:
            cb = QApplication.clipboard()
            if not cb.mimeData().hasImage():
                return False
            img = cb.image()
        if img is None or img.isNull():
            return False
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        self.add_image_bytes(bytes(ba.data()), "Zwischenablage.png")
        return True

    # ------------------------------------------------------------ crop and mask (11.2)
    def _image_and_shape(self, label):
        sel = self.ordered_selection()
        bms = [s for s in sel if s.kind == "bitmap"]
        others = [s for s in sel if s.kind != "bitmap"]
        if len(bms) != 1 or len(others) != 1:
            from .tips import msg_label
            self.status_state.setText(f"{msg_label(label)}: ein Bild und eine geschlossene Form wählen")
            return None, None
        return bms[0], others[0]

    def crop_image(self):
        bm, cut = self._image_and_shape("Crop Image")
        if bm is None:
            return False
        from ..core.geom import boolean, world_subpaths
        outline = [sp for sp in world_subpaths(cut) if sp.get("closed")]
        res = R.crop_to(bm.params, bm.xform, cut.bounds())
        if res is None:
            self.status_state.setText("Bild zuschneiden: die Form liegt nicht auf dem Bild.")
            return False
        self.snapshot("Crop Image")
        bm.params, bm.xform = res[0], res[1]
        # not only the box: outside the outline nothing burns (and nothing shows)
        is_rect = cut.kind == "rect" and abs(cut.xform[1]) < 1e-9 and abs(cut.xform[2]) < 1e-9 \
            and not cut.params.get("cr") and not R.mask_world(bm.params, bm.xform)
        if outline and not is_rect:
            old = R.mask_world(bm.params, bm.xform)
            keep = boolean("intersect", outline, old) if old else outline
            bm.params["mask_local"] = R.mask_to_local(keep, bm.xform)
        self.doc.shapes[:] = [s for s in self.doc.shapes if s.id != cut.id]
        self.canvas.rebuild()
        self.canvas.select_ids([bm.id])
        return True

    def apply_mask(self):
        bm, m = self._image_and_shape("Apply Mask")
        if bm is None:
            return False
        from ..core.geom import world_subpaths
        subs = [sp for sp in world_subpaths(m) if sp.get("closed")]
        if not subs:
            self.status_state.setText("Maske anwenden: die Form muss geschlossen sein")
            return False
        self.snapshot("Apply Mask to Image")
        bm.params.pop("mask", None)
        bm.params["mask_local"] = R.mask_to_local(subs, bm.xform)
        bm.params["mask_layer"] = m.layer
        self.doc.shapes[:] = [s for s in self.doc.shapes if s.id != m.id]
        self.canvas.rebuild()
        self.canvas.select_ids([bm.id])
        self.status_state.setText("Maske angewandt (Remove Mask holt die Form zurück)")
        return True

    def remove_mask(self):
        bms = [s for s in self._bitmaps() if s.params.get("mask") or s.params.get("mask_local")]
        if not bms:
            self.status_state.setText("Maske entfernen: kein Bild mit Maske gewählt")
            return False
        self.snapshot("Remove Mask")
        new = []
        for bm in bms:
            subs = R.mask_world(bm.params, bm.xform)
            bm.params.pop("mask", None)
            bm.params.pop("mask_local", None)
            new.append(Shape("path", int(bm.params.pop("mask_layer", 0)), (1, 0, 0, 1, 0, 0), {"subpaths": subs}))
        for s in new:
            self.doc.add(s)
        self.canvas.rebuild()
        self.canvas.select_ids([s.id for s in new])
        return True

    # ------------------------------------------------------------ processed bitmap
    def processed(self, bm, layer=None):
        l = layer or self.doc.layer(bm.layer)
        g = R.burn_grid(bm, l.interval, "threshold" if l.pass_through else l.image_mode, 0.0, l.negative,
                        l.cells_per_inch, l.halftone_angle)
        return None if g is None else (1.0 - g.burn[::-1])     # white = no burn, top row first

    def save_processed_bitmap(self, path=None):
        bms = self._bitmaps()
        if not bms:
            self.status_state.setText("Bearbeitetes Bitmap speichern: ein Bild wählen")
            return None
        img = self.processed(bms[0])
        if img is None:
            return None
        if path is None:
            if self._no_prompts():
                return img
            path, _ = QFileDialog.getSaveFileName(self, _tx("filedlg.save_bitmap"), "", "PNG (*.png)")
            if not path:
                return None
        l = self.doc.layer(bms[0].layer)
        from ..core.imageio import png_with_dpi
        with open(path, "wb") as f:
            f.write(png_with_dpi(base64.b64decode(R.encode_png(img)), 25.4 / l.interval))
        self.status_state.setText(f"Gespeichert mit {25.4 / l.interval:.0f} DPI: {path}")
        return img

    def replace_image(self, path=None):
        bms = self._bitmaps()
        if len(bms) != 1:
            self.status_state.setText("Bild ersetzen: ein Bild wählen")
            return False
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, _tx("filedlg.replace_image"), "", "Bilder (*.png *.jpg *.jpeg *.bmp "
                                                  "*.gif *.tif *.tiff *.webp)")
            if not path:
                return False
        with open(path, "rb") as f:
            raw = f.read()
        new = image_shape(raw, bms[0].layer, 0, 0)
        self.snapshot("Replace Image")
        bms[0].params["data"] = new.params["data"]       # size and place stay
        bms[0].params["file"] = os.path.basename(path)
        self.canvas.refresh_shape(bms[0])
        return True

    # ------------------------------------------------------------ Adjust Image (11.5)
    def adjust_image(self, dlg=None):
        bms = self._bitmaps()
        if len(bms) != 1:
            self.status_state.setText("Bild anpassen: ein Bild wählen")
            return None
        dlg = dlg or AdjustImageDialog(self, bms[0])
        if self._no_prompts() or dlg.exec():
            dlg.apply()
        return dlg

    # ------------------------------------------------------------ Trace Image (11.9)
    def trace_image(self, dlg=None):
        bms = self._bitmaps()
        if len(bms) != 1:
            self.status_state.setText("Trace Image: ein Bild wählen")
            return None
        dlg = dlg or TraceDialog(self, bms[0])
        ok = self._no_prompts() or dlg.exec()
        self.canvas.set_preview(None)
        if ok:
            dlg.apply()
        return dlg

    # ------------------------------------------------------------ Convert to Bitmap (11.10)
    def convert_to_bitmap(self, dpi=None):
        sel = [s for s in self.canvas.selected_shapes() if s.kind != "bitmap"]
        if not sel:
            self.status_state.setText("In Bitmap umwandeln: Vektoren wählen")
            return None
        if dpi is None:
            if self._no_prompts():
                dpi = 254.0
            else:
                dpi, ok = QInputDialog.getDouble(self, "Convert to Bitmap", "Auflösung in Punkten pro Zoll (DPI):", 254.0, 25.0, 2540.0, 0)
                if not ok:
                    return None
        b = self.doc.bounds(sel)
        px = 25.4 / dpi
        W, H = max(1, int(round((b[2] - b[0]) / px))), max(1, int(round((b[3] - b[1]) / px)))
        img = QImage(W, H, QImage.Format_Grayscale8)
        img.fill(255)
        from PySide6.QtGui import QPainter, QPen, QTransform
        from .canvas import qtransform, shape_path
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setTransform(QTransform(1 / px, 0, 0, -1 / px, -b[0] / px, b[3] / px))
        for s in sel:
            path = qtransform(s.xform).map(shape_path(s))
            fill = self.doc.layer(s.layer).mode in ("fill", "offset") and all(
                sp.get("closed", True) for sp in (s.local_subpaths() or [{"closed": True}]))
            if fill:
                p.fillPath(path, Qt.black)
            else:
                pen = QPen(Qt.black, max(px, self.doc.layer(s.layer).interval))
                p.strokePath(path, pen)
        p.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        bm = image_shape(bytes(ba.data()), self._image_layer(), (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, dpi)
        bm.params["w"], bm.params["h"] = W * px, H * px
        self.add_shapes([bm])
        return bm


# =================================================================== dialogs
class AdjustImageDialog(QDialog):
    """Original and result side by side with one zoom; layer settings on the left,
    image settings on the right; Invert Display; presets."""

    def __init__(self, win, bm):
        super().__init__(win)
        self.setWindowTitle("Adjust Image")
        self.win, self.bm = win, bm
        self.layer = win.doc.layer(bm.layer)
        self.gray = R.decode(bm.params)
        page = QVBoxLayout(self)                 # the i button gets its own line on top
        v = QHBoxLayout()
        page.addLayout(v, 1)
        left = QGroupBox("Layer Settings")
        fl = QFormLayout(left)
        self.mode = QComboBox()
        for k in R.IMAGE_MODES:
            self.mode.addItem(__import__('laserwerk.gui.glas_widgets', fromlist=['_t'])._t(R.MODE_LABELS[k]), k)
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.layer.image_mode)))
        self.interval = ExactSpin()
        self.interval.setRange(0.01, 2.0)
        self.interval.setDecimals(4, fine=True)
        self.interval.setValue(self.layer.interval)
        self.negative = bind(bind(QCheckBox(), "adjust.negative"), "adjust.negative_tip", "toolTip")
        self.negative.setChecked(self.layer.negative)
        fl.addRow("Image Mode", self.mode)
        fl.addRow("Line Interval", self.interval)
        fl.addRow("", self.negative)
        v.addWidget(left)
        mid = QVBoxLayout()
        self.zoom = ExactSpin()
        self.zoom.setRange(0.01, 8.0)
        self.zoom.setValue(1.0)
        self._auto_fit = True
        self.zoom.valueChanged.connect(self._manual_zoom)
        self.zoom.setSuffix(" x")
        self.invert = bind(bind(QCheckBox(), "adjust.invert"), "adjust.invert_tip", "toolTip")
        top = QHBoxLayout()
        top.addWidget(QLabel("Zoom"))
        top.addWidget(self.zoom)
        top.addWidget(self.invert)
        top.addStretch(1)
        mid.addLayout(top)
        pics = QHBoxLayout()
        self.orig = QLabel()
        self.res = QLabel()
        self.sa, self.sb = QScrollArea(), QScrollArea()
        self.sa.setWidget(self.orig)
        self.sb.setWidget(self.res)
        for area in (self.sa, self.sb):
            area.setAlignment(Qt.AlignCenter)
        self.sb.horizontalScrollBar().valueChanged.connect(self.sa.horizontalScrollBar().setValue)
        self.sb.verticalScrollBar().valueChanged.connect(self.sa.verticalScrollBar().setValue)
        self.sa.horizontalScrollBar().valueChanged.connect(self.sb.horizontalScrollBar().setValue)
        self.sa.verticalScrollBar().valueChanged.connect(self.sb.verticalScrollBar().setValue)
        for key, area in (("adjust.before", self.sa), ("adjust.after", self.sb)):
            col = QVBoxLayout()
            col.addWidget(bind(QLabel(), key))
            col.addWidget(area, 1)
            pics.addLayout(col, 1)
        mid.addLayout(pics, 1)
        v.addLayout(mid, 1)
        right = QGroupBox("Image Settings")
        fr = QFormLayout(right)
        self.adj = {}
        for key, label, lo, hi, dflt, dec in ADJ_KEYS:
            w = ExactSpin()
            w.setRange(lo, hi)
            w.setDecimals(dec)
            w.setValue(float(bm.params.get(key, dflt)))
            fr.addRow(bind(QLabel(), label) if "." in label else label, w)
            self.adj[key] = w
            w.valueChanged.connect(self.update_preview)
        self.presets = QListWidget()
        self.presets.setMaximumHeight(160)
        fr.addRow("Presets", self.presets)
        pr = QHBoxLayout()
        for text, fn in (("Save", self.save_preset), ("Delete", self.delete_preset), ("Import", self.import_presets),
                         ("Export", self.export_presets)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fn: f())
            pr.addWidget(b)
        fr.addRow(pr)
        self.presets.itemDoubleClicked.connect(lambda it: self.load_preset(it.text()))
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        fr.addRow(bb)
        v.addWidget(right)
        for w in (self.mode,):
            w.currentIndexChanged.connect(self.update_preview)
        for w in (self.interval, self.zoom):
            w.valueChanged.connect(self.update_preview)
        for w in (self.negative, self.invert):
            w.toggled.connect(self.update_preview)
        self._refresh_presets()
        fit_resize(self, 1200, 640)
        self._update_preview_now()

    def _manual_zoom(self, *_):
        self._auto_fit = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._auto_fit:
            self.update_preview()

    def showEvent(self, event):
        super().showEvent(event)
        if self._auto_fit:
            self._update_preview_now()

    def _fit_zoom(self):
        from PySide6.QtCore import QSignalBlocker
        # Both views must fit, including after a change of line interval. Ignore
        # any scroll bars left from the previous rendering when sizing the image.
        z = 1.0
        for area in (self.sa, self.sb):
            size = area.maximumViewportSize()
            for key, pixels in (("w", size.width()), ("h", size.height())):
                z = min(z, (pixels - 2) * self.interval.value() / max(self.bm.params[key], 0.01))
        with QSignalBlocker(self.zoom):
            self.zoom.setValue(int(z * 100) / 100)
    # presets live next to the other settings
    def _preset_file(self):
        base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, "image_presets.json")

    def _load_all(self):
        try:
            with open(self._preset_file(), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_all(self, d):
        with open(self._preset_file(), "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)

    def _refresh_presets(self):
        self.presets.clear()
        self.presets.addItems(sorted(self._load_all()))

    def values(self):
        return {k: w.value() for k, w in self.adj.items()}

    def save_preset(self, name=None):
        if not name:
            name, ok = QInputDialog.getText(self, "Preset", "Name")
            if not ok or not name:
                return
        d = self._load_all()
        d[name] = self.values()
        self._save_all(d)
        self._refresh_presets()

    def delete_preset(self, name=None):
        it = self.presets.currentItem()
        name = name or (it.text() if it else None)
        d = self._load_all()
        from .confirm import ask_delete
        if name in d and ask_delete(self, name):
            del d[name]
            self._save_all(d)
            self._refresh_presets()

    def load_preset(self, name):
        vals = self._load_all().get(name)
        for k, v in (vals or {}).items():
            if k in self.adj:
                self.adj[k].setValue(float(v))

    def export_presets(self, path=None):
        path = path or QFileDialog.getSaveFileName(self, _tx("filedlg.export_presets"), "", "JSON (*.json)")[0]
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self._load_all(), f, indent=1)

    def import_presets(self, path=None):
        path = path or QFileDialog.getOpenFileName(self, _tx("filedlg.import_presets"), "", "JSON (*.json)")[0]
        if path:
            with open(path, encoding="utf-8") as f:
                d = self._load_all()
                d.update(json.load(f))
            self._save_all(d)
            self._refresh_presets()

    def result_image(self):
        tmp = Shape("bitmap", self.bm.layer, self.bm.xform, dict(self.bm.params, **self.values()))
        g = R.burn_grid(tmp, self.interval.value(), self.mode.currentData(), 0.0, self.negative.isChecked(),
                        self.layer.cells_per_inch, self.layer.halftone_angle, gray=self.gray)
        return None if g is None else 1.0 - g.burn[::-1]

    def update_preview(self, *_):
        """Wait until the input stops for a moment, then compute once (photos stay smooth)."""
        t = getattr(self, "_pv_timer", None)
        if t is None:
            from PySide6.QtCore import QTimer
            t = self._pv_timer = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(150)
            t.timeout.connect(self._update_preview_now)
        t.start()

    def _update_preview_now(self):
        if self.gray is None:
            return
        if self._auto_fit and self.isVisible():
            self._fit_zoom()
        z = self.zoom.value()
        o = self.gray
        res = self.result_image()
        if res is None:
            return
        if self.invert.isChecked():
            res = 1.0 - res
        h = int(self.bm.params["h"] / self.interval.value() * z)
        w = int(self.bm.params["w"] / self.interval.value() * z)
        self.orig.setPixmap(QPixmap.fromImage(to_qimage(o)).scaled(max(1, w), max(1, h), Qt.IgnoreAspectRatio,
                                                                   Qt.SmoothTransformation))
        self.res.setPixmap(QPixmap.fromImage(to_qimage(res)).scaled(max(1, w), max(1, h), Qt.IgnoreAspectRatio,
                                                                    Qt.FastTransformation))
        self.orig.adjustSize()
        self.res.adjustSize()

    def apply(self):
        self.win.snapshot("Adjust Image")
        self.bm.params.update(self.values())
        self.layer.image_mode = self.mode.currentData()
        self.layer.interval = self.interval.value()
        self.layer.negative = self.negative.isChecked()
        self.win.canvas.refresh_shape(self.bm)
        self.win.layers.refresh()


class TracePreview(QWidget):
    """Preview of Trace Image: the image (dimmed with Fade Image), the traced vectors in
    purple, their nodes with Show Points; a drag with the mouse sets the boundary (the part of
    the image that is traced). The wheel zooms at the pointer, the right or middle button moves the picture, a
    double click shows all of it again."""
    changed = None

    def __init__(self, dlg):
        super().__init__()
        self.dlg = dlg
        self.setMinimumSize(380, 280)
        self.setMouseTracking(False)
        self.fade = False
        self.points = False
        self.local: list[dict] = []
        self._drag = None
        self._pan = None
        self.zoom, self.shift = 1.0, (0.0, 0.0)       # shift: centre of the picture away from the centre, px
        self.setToolTip(_tx("trace.view_tip"))
        self._img = QImage()
        self._box = None
        self.set_image(dlg.gray)

    def set_image(self, gray):
        self._img = to_qimage(gray) if gray is not None else QImage()

    def _rect(self):
        """Where the image sits in the widget (keeps the aspect ratio of the bitmap)."""
        w, h = self.dlg.bm.params["w"], self.dlg.bm.params["h"]
        k = min(self.width() / max(w, 1e-9), self.height() / max(h, 1e-9))
        rw, rh = w * k * self.zoom, h * k * self.zoom
        return (self.width() - rw) / 2 + self.shift[0], (self.height() - rh) / 2 + self.shift[1], rw, rh

    def _hold(self):
        """The picture never leaves the view: it can be moved only as far as it is larger than the view."""
        _x, _y, rw, rh = self._rect()
        mx, my = max(0.0, (rw - self.width()) / 2), max(0.0, (rh - self.height()) / 2)
        self.shift = (min(max(self.shift[0], -mx), mx), min(max(self.shift[1], -my), my))
        self.update()

    def resizeEvent(self, _):
        self._hold()

    def wheelEvent(self, e):
        if self.dlg.gray is None or not e.angleDelta().y():
            return
        e.accept()
        pos = e.position()
        x0, y0, rw, rh = self._rect()
        fx, fy = (pos.x() - x0) / rw, (pos.y() - y0) / rh
        self.zoom = max(1.0, min(40.0, self.zoom * (1.25 if e.angleDelta().y() > 0 else 0.8)))
        x1, y1, rw, rh = self._rect()
        self.shift = (self.shift[0] + pos.x() - (x1 + fx * rw), self.shift[1] + pos.y() - (y1 + fy * rh))
        self._hold()

    def mouseDoubleClickEvent(self, e):
        self.zoom, self.shift, self._drag = 1.0, (0.0, 0.0), None
        self.update()

    def to_pixel(self, pt):
        x0, y0, rw, rh = self._rect()
        H, W = self.dlg.gray.shape
        return (min(max((pt.x() - x0) / rw, 0.0), 1.0) * W, min(max((pt.y() - y0) / rh, 0.0), 1.0) * H)

    def mousePressEvent(self, e):
        if e.button() in (Qt.RightButton, Qt.MiddleButton):
            self._pan = e.position()
        elif e.button() == Qt.LeftButton and self.dlg.gray is not None:
            self._drag = self.to_pixel(e.position())
            self._box = (*self._drag, *self._drag)
            self.update()

    def mouseMoveEvent(self, e):
        if self._pan is not None:
            d, self._pan = e.position() - self._pan, e.position()
            self.shift = (self.shift[0] + d.x(), self.shift[1] + d.y())
            self._hold()
        elif self._drag is not None:
            self._box = (*self._drag, *self.to_pixel(e.position()))
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() in (Qt.RightButton, Qt.MiddleButton):
            self._pan = None
        elif self._drag is not None and e.button() == Qt.LeftButton:
            b = self._box
            self._drag = None
            if b is not None and abs(b[2] - b[0]) >= 2 and abs(b[3] - b[1]) >= 2:
                self.dlg.set_region(b)
            else:
                self._box = self.dlg.region
                self.update()

    def paintEvent(self, _):
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(40, 40, 40))
        x0, y0, rw, rh = self._rect()
        if not self._img.isNull():
            p.setOpacity(0.3 if self.fade else 1.0)
            p.drawImage(QRectF(x0, y0, rw, rh), self._img)
            p.setOpacity(1.0)
        w, h = self.dlg.bm.params["w"], self.dlg.bm.params["h"]
        sx, sy = rw / max(w, 1e-9), rh / max(h, 1e-9)
        m = lambda x, y: QPointF(x0 + (x + w / 2) * sx, y0 + (h / 2 - y) * sy)
        from ..core.curves import to_curves
        pen = QPen(QColor(170, 60, 255))
        pen.setWidthF(1.4)
        p.setPen(pen)
        path = QPainterPath()
        nodes = []
        for sp in self.local:
            sp = to_curves(sp)
            path.moveTo(m(*sp["start"]))
            nodes.append(m(*sp["start"]))
            for g in sp["segs"]:
                if g[0] == "L":
                    path.lineTo(m(g[1], g[2]))
                    nodes.append(m(g[1], g[2]))
                else:
                    path.cubicTo(m(g[1], g[2]), m(g[3], g[4]), m(g[5], g[6]))
                    nodes.append(m(g[5], g[6]))
            if sp.get("closed"):
                path.closeSubpath()
        p.drawPath(path)
        if self.points:
            p.setPen(QPen(QColor(255, 255, 255)))
            p.setBrush(QColor(255, 160, 0))
            for n in nodes:
                p.drawRect(QRectF(n.x() - 2, n.y() - 2, 4, 4))
        box = self._box if self._drag is not None else self.dlg.region
        if box is not None:
            H, W = self.dlg.gray.shape
            ax, ay = x0 + box[0] / W * rw, y0 + box[1] / H * rh
            bx, by = x0 + box[2] / W * rw, y0 + box[3] / H * rh
            pen = QPen(QColor(255, 255, 0))
            pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(min(ax, bx), min(ay, by), abs(bx - ax), abs(by - ay)))
        p.end()


class TraceDialog(QDialog):
    """Trace Image: Cutoff, Threshold, Ignore Less Than, Smoothness, Optimize, Trace
    Transparency, Center Line Trace, Sketch Trace, Delete Image After Trace, Fade Image,
    Show Points, Clear Boundary (drag a boundary in the preview); live preview."""

    def __init__(self, win, bm):
        super().__init__(win)
        self.setWindowTitle("Trace Image")
        self.win, self.bm = win, bm
        self.gray = R.decode(bm.params)
        self.alpha = R.decode_alpha(bm.params)
        self.region = None            # (x0, y0, x1, y1) in image pixels, None = whole image
        f = QFormLayout(self)
        self.view = TracePreview(self)
        f.addRow(self.view)

        def sp(lo, hi, v, dec=0, step=1.0):
            w = ExactSpin()
            w.setRange(lo, hi)
            w.setDecimals(dec)
            w.setSingleStep(step)
            w.setValue(v)
            w.valueChanged.connect(self.update_preview)
            return w
        self.cutoff = sp(0, 255, 0)
        self.threshold = sp(0, 255, 128)
        self.ignore = sp(0, 1000, 2, 1)
        self.smooth = sp(0, 10, 1, 0)
        self.optimize = sp(0.01, 5, 0.2, 2, 0.05)
        self.transparency = QCheckBox("Trace Transparency")
        self.center_line = QCheckBox("Center Line Trace")
        self.sketch = QCheckBox("Sketch Trace")
        self.delete_after = QCheckBox("Delete Image After Trace")
        self.fade = QCheckBox("Fade Image")
        self.show_points = QCheckBox("Show Points")
        self.clear_boundary = QPushButton("Clear Boundary")
        self.clear_boundary.clicked.connect(lambda: self.set_region(None))
        for key, w in (("trace.from", self.cutoff), ("trace.to", self.threshold)):
            f.addRow(bind(bind(QLabel(), key), "trace.range_tip", "toolTip"), bind(w, "trace.range_tip", "toolTip"))
        f.addRow("Ignore Less Than (mm²)", self.ignore)
        f.addRow("Smoothness", self.smooth)
        f.addRow("Optimize", self.optimize)
        for w in (self.transparency, self.center_line, self.sketch, self.delete_after, self.fade, self.show_points):
            f.addRow("", w)
        f.addRow("", self.clear_boundary)
        self.transparency.setEnabled(self.alpha is not None)
        for w in (self.transparency, self.center_line, self.sketch):
            w.toggled.connect(self.update_preview)
        self.fade.toggled.connect(self._view_flags)
        self.show_points.toggled.connect(self._view_flags)
        self.info = QLabel()
        f.addRow(self.info)
        bb = DialogActions(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.update_preview()

    def _view_flags(self, *_):
        self.view.fade = self.fade.isChecked()
        self.view.points = self.show_points.isChecked()
        self.view.update()

    def set_region(self, box):
        """Boundary in image pixels (x0, y0, x1, y1) or None (Clear Boundary)."""
        self.region = None if box is None else tuple(float(v) for v in box)
        self.update_preview()

    def local_result(self):
        """Traced curves in the bitmap's own coordinates (mm, centre = 0)."""
        if self.gray is None:
            return []
        H, W = self.gray.shape
        w, h = self.bm.params["w"], self.bm.params["h"]
        px = w / W
        subs = R.trace(self.gray, px, self.threshold.value() / 255.0, self.cutoff.value() / 255.0,
                       self.ignore.value(), self.smooth.value(), self.optimize.value(), (-w / 2, -h / 2),
                       center_line=self.center_line.isChecked(), sketch=self.sketch.isChecked(),
                       alpha=self.alpha, transparency=self.transparency.isChecked(), region=self.region)
        from ..core.curves import transform
        ky = (h / H) / px          # non-square pixels: scale y
        return [transform(sp, (1, 0, 0, ky, 0, h / 2 * (ky - 1))) for sp in subs]

    def result(self):
        from ..core.curves import transform
        return [transform(sp, self.bm.xform) for sp in self.local_result()]

    def update_preview(self, *_):
        loc = self.local_result()
        self.view.local = loc
        self.view.update()
        from ..core.curves import transform
        res = [transform(sp, self.bm.xform) for sp in loc]
        self.win.canvas.set_preview(res, "#ff3333")
        from ..core.geom import counts
        c = counts(res) if res else {"points": 0}
        self.info.setText(f"{len(res)} Umrisse, {c['points']} Punkte")

    def apply(self):
        res = self.result()
        if not res:
            return
        cur = getattr(self.win, "current_layer", 0)
        if self.win.doc.layer(cur).mode == "image":
            used_img = {i for i, l in self.win.doc.layers.items() if l.mode == "image"}
            cur = next(i for i in range(30) if i not in used_img)
        s = Shape("path", cur, (1, 0, 0, 1, 0, 0), {"subpaths": res})
        self.win.snapshot("Trace Image")
        if self.delete_after.isChecked():
            self.win.doc.shapes[:] = [x for x in self.win.doc.shapes if x.id != self.bm.id]
        self.win.doc.add(s)
        self.win.canvas.rebuild()
        self.win.canvas.select_ids([s.id])
        self.win.layers.refresh()
