"""Match live Pi feeds to the cameras the operator already configured."""
import copy
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QVBoxLayout, QWidget

from .camera_assign import LiveView
from .texts import t


def configured(panel):
    store = getattr(panel, "store", None)
    return [c for c in getattr(store, "cameras", ())
            if c.kind in ("overview", "head") and c.source.startswith(
                ("dshow:", "endoskop", "http://", "https://", "rtsp://", "rtsps://"))]


def is_usb(cam):
    from ..camera.still import available
    return (cam.source.startswith(("dshow:", "endoskop")) or available(cam.source)
            or cam.settings.get("pi_stream") == cam.source)


def suggestion(cam, streams):
    """No assumptions about port order. Even a name match needs visual confirmation."""
    if not is_usb(cam):
        return cam.source
    saved = cam.settings.get("pi_controls", {}).get("_camera_id")
    if saved:
        matches = [s["url"] for s in streams if s.get("camera_id") == saved]
        return matches[0] if len(matches) == 1 else ""
    if cam.settings.get("usb_source") == "endoskop":
        matches = [s["url"] for s in streams if s["port"] == 8081]
        return matches[0] if len(matches) == 1 else ""
    if cam.source.startswith("http:"):
        # A reinstalled Pi can enumerate identical cameras differently.
        return ""
    name = re.sub(r"@\d+x\d+$", "", cam.source.removeprefix("dshow:")).casefold()
    matches = [s["url"] for s in streams if
               (cam.source == "endoskop" and s["port"] == 8081) or
               (cam.source.startswith("dshow:") and s["port"] != 8081 and
                re.sub(r" \(\d+x\d+\)$", "", s["name"]).casefold() == name)]
    return matches[0] if len(matches) == 1 else ""


class CameraCheck(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.rows = []

    def clear(self):
        for _, _, live, _ in self.rows:
            live.stop()
        self.rows.clear()
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            w.hide()
            w.deleteLater()

    def populate(self, cameras, streams):
        self.clear()
        self.identities = {s["url"]: s.get("camera_id") for s in streams}
        for i, cam in enumerate(cameras):
            box = QWidget()
            layout = QVBoxLayout(box)
            title = QLabel(t("camera.role." + cam.kind))
            title.setTextFormat(Qt.PlainText)
            if sum(c.kind == cam.kind for c in cameras) > 1:
                title.setText(title.text() + " · " + cam.name)
            layout.addWidget(title)
            choices = QComboBox()
            if is_usb(cam):
                choices.addItem(t("pi.check.select" if streams else "pi.check.missing"), "")
                for stream in streams:
                    choices.addItem(f'{stream["name"]} · {stream["port"]}', stream["url"])
                choices.setCurrentIndex(max(0, choices.findData(suggestion(cam, streams))))
                layout.addWidget(choices)
            else:
                choices.setParent(box)
                choices.hide()
                choices.addItem(t("pi.check.network"), cam.source)
            live = LiveView()
            live.setMaximumHeight(155)
            layout.addWidget(live)
            state = QLabel()
            state.setWordWrap(True)
            layout.addWidget(state)
            row = (cam, choices, live, state)
            self.rows.append(row)
            choices.currentIndexChanged.connect(lambda _, r=row: self.select(r))
            live.pictured.connect(lambda _, r=row: self.status(r))
            self.grid.addWidget(box, i // 2, i % 2)
            self.select(row)

    def select(self, row):
        _, choices, live, _ = row
        live.has_picture = False
        live.set_source(choices.currentData() or "")
        live.setVisible(bool(live.source))
        self.status(row)

    def status(self, row):
        cam, _, live, state = row
        if not live.source:
            state.setText(t("pi.check.choose"))
        elif not self.compatible(cam, live.source):
            state.setText(t("pi.check.mismatch"))
        elif live.has_picture and live.view.img is not None:
            img = live.view.img
            size = [img.width(), img.height()]
            from ..camera.still import available
            changed = None if available(live.source) else (cam.lens or {}).get("size")
            state.setText(t("pi.check.size" if changed and list(changed) != size else "pi.check.image",
                            w=size[0], h=size[1]))
        else:
            state.setText(t("pi.check.wait"))
        self.changed.emit()

    def compatible(self, cam, source):
        if not is_usb(cam) or not (cam.lens or cam.alignments):
            return True
        usb = cam.settings.get("usb_source", cam.source)
        head_driver = source.rstrip("/").endswith(":8081/stream")
        if usb.startswith(("endoskop", "dshow:")) and usb.startswith("endoskop") != head_driver:
            return False
        expected = cam.settings.get("pi_controls", {}).get("_camera_id")
        actual = self.identities.get(source)
        return not expected or expected == actual

    def ready(self):
        urls = [live.source for _, _, live, _ in self.rows]
        return bool(urls) and len(set(urls)) == len(urls) and all(
            live.source and live.has_picture and live.view.img is not None and self.compatible(cam, live.source)
            for cam, _, live, _ in self.rows)

    def transfers(self):
        from ..camera.pi_controls import camera_number
        return [(cam.name, live.source, copy.deepcopy(cam.settings), cam.source.startswith("dshow:"))
                for cam, _, live, _ in self.rows
                if is_usb(cam) and camera_number(live.source) is not None]

    def apply(self, panel, verified=None):
        if not self.ready() or [id(c) for c in configured(panel)] != [id(r[0]) for r in self.rows]:
            return False
        changes = [(cam, live) for cam, _, live, _ in self.rows if is_usb(cam)]
        for cam, live in changes:
            previous_id = cam.settings.get("pi_controls", {}).get("_camera_id")
            current_id = (verified or {}).get(live.source, {}).get("_camera_id")
            if previous_id and previous_id != current_id and (cam.lens or cam.alignments):
                return False  # Never silently reuse a calibrated role on replacement hardware.
        if changes:
            previous = [(cam, cam.source, copy.deepcopy(cam.alignments), cam.settings.copy()) for cam, _ in changes]
            try:
                for cam, live in changes:
                    if cam.source.startswith(("dshow:", "endoskop")):
                        cam.settings["usb_source"] = cam.source
                    cam.source = live.source
                    cam.settings["pi_stream"] = live.source
                    if verified and live.source in verified:
                        cam.settings["pi_controls"] = verified[live.source]
                    from ..camera.still import available
                    if not available(live.source):
                        cam.mark_other_size(live.view.img.width(), live.view.img.height())
                panel.store.save()
            except Exception:
                for cam, source, alignments, settings in previous:
                    cam.source, cam.alignments, cam.settings = source, alignments, settings
                raise
            panel.refresh_sources()
        # The stream must be assigned and verified before enabling hardware controls.
        from .usb_controls import PictureControls
        for cam, choices, live, _ in self.rows:
            choices.setEnabled(False)
            if not hasattr(live, "picture_controls"):
                live.picture_controls = PictureControls(live.parentWidget().layout(), live, cam, panel)
        return True


def transfer_all(jobs):
    """Worker thread. Never access a Qt widget or mutate a camera profile here."""
    from ..camera.pi_controls import transfer
    verified, failed = {}, []
    for name, source, settings, from_usb in jobs:
        try:
            values, missed = transfer(source, settings, from_usb=from_usb)
            if values:
                old = settings.get("pi_controls") or {}
                if from_usb or values.get("_camera_id") != old.get("_camera_id"):
                    old = {}
                verified[source] = {**old, **values}
            if missed:
                failed.append(name)
        except Exception:
            failed.append(name)
    return verified, failed
