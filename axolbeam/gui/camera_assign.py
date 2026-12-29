""
from __future__ import annotations

from ipaddress import IPv4Interface
import os
from queue import Empty, SimpleQueue
from threading import Event, Thread

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ..camera.discovery import Result, discover
from ..camera.live import feed
from ..camera.store import CameraConfig
from .camera_live import FrameView
from .texts import bind, t as tr

ROLE_NAMES = {"overview": "Übersichtskamera", "head": "Kopfkamera"}
MAX_PIXELS = {"overview": 3840 * 2160, "head": 1920 * 1080}     # more only slows the picture down


def base_source(source: str) -> str:
    """The device of a source without the chosen resolution."""
    return source.split("@", 1)[0] if source.startswith("dshow:") else source


def best_source(source: str, sizes: list[str], kind: str) -> str:
    """USB source with the largest resolution that makes sense for the role (none reported: the camera's own)."""
    if not source.startswith("dshow:"):
        return source
    fit = []
    for s in sizes:
        w, _, h = s.partition("x")
        if w.isdigit() and h.isdigit() and int(w) * int(h) <= MAX_PIXELS.get(kind, 1920 * 1080):
            fit.append((int(w) * int(h), s))
    return f"{base_source(source)}@{max(fit)[1]}" if fit else base_source(source)


def free_name(kind: str, cams: list) -> str:
    base, k = ROLE_NAMES.get(kind, "Kamera"), 2
    name, used = base, {c.name for c in cams}
    while name in used:
        name, k = f"{base} {k}", k + 1
    return name


class LiveView(QWidget):
    """One live picture. Runs only while it is on the screen, so no camera stays busy behind a closed page."""

    pictured = Signal(bool)            # a picture arrives (True) / none for WAIT_S seconds (False)
    WAIT_S = 6.0

    def __init__(self, source: str = "", parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.view = FrameView()
        self.view.setMinimumSize(200, 120)
        self.view.message = "Verbinde …"
        v.addWidget(self.view)
        self.source = source
        self.has_picture = False
        self.error = ""
        self._feed = None
        self._last = -1
        self._quiet = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self.tick)

    def set_source(self, source: str) -> None:
        if source == self.source and self._feed is not None:
            return
        self.stop()
        self.source = source
        self.view.img = None
        self.view.message = "Verbinde …"
        if self.isVisible():
            self.start()
        self.view.update()

    def start(self) -> None:
        if self._feed is None and self.source:
            self._feed = feed(self.source).start()
            self._last = self._feed.count          # a frame left over from earlier is no live picture
            self._quiet = 0.0
            self.has_picture = False
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        if self._feed is not None:
            self._feed.release()
            self._feed = None

    def tick(self) -> None:
        f = self._feed
        if f is None:
            return
        self.error = f.error or ""
        if f.frame is not None and f.count != self._last:
            from ..camera.capture import array_to_qimage
            self._last = f.count
            self._quiet = 0.0
            self.view.set_frame(array_to_qimage(f.frame))
            if not self.has_picture:
                self.has_picture = True
                self.pictured.emit(True)
            return
        self._quiet += self._timer.interval() / 1000
        if self._quiet >= self.WAIT_S:
            self._quiet = 0.0
            self.has_picture = False
            self.view.img = None                   # never leave a frozen picture that looks live
            self.view.message = "Kein Bild"
            self.view.update()
            self.pictured.emit(False)

    def showEvent(self, e):
        super().showEvent(e)
        self.start()

    def hideEvent(self, e):
        self.stop()
        super().hideEvent(e)


class CameraTile(QFrame):
    """Live picture and role selection. The illustration never opens a device."""

    chosen = Signal(str)
    ROLES = (("overview", "Übersicht"), ("head", "Kopf"), ("", "Aus"))

    def __init__(self, source: str, role: str, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.live = LiveView(source)
        from .head_lens_anim import CardAnim
        pictures = QGridLayout()
        pictures.setContentsMargins(0, 0, 0, 0)
        pictures.addWidget(self.live, 0, 0)
        self.example = CardAnim(mode="roles")
        self.example.hide()
        pictures.addWidget(self.example, 0, 0)
        v.addLayout(pictures, 1)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        for key, text in self.ROLES:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, k=key: self.chosen.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            row.addWidget(b, 1)
        v.addLayout(row)
        self.set_role(role)

    def set_role(self, role: str) -> None:
        self.buttons[role if role in self.buttons else ""].setChecked(True)
        if self.example.role != role:
            self.example.hide()

    def hideEvent(self, event):
        self.example.hide()
        super().hideEvent(event)


def find_streams(stop):
    """Use only connected IPv4 links, without enumerating the addresses in a subnet."""
    if os.environ.get("AXOLBEAM_NO_PROMPTS"):
        return Result()
    from PySide6.QtNetwork import QNetworkInterface
    flags = QNetworkInterface.InterfaceFlag
    links = []
    for adapter in QNetworkInterface.allInterfaces():
        state = adapter.flags()
        if not (state & flags.IsRunning and state & flags.CanMulticast) or state & flags.IsLoopBack:
            continue
        for entry in adapter.addressEntries():
            ip = entry.ip().toString()
            if entry.ip().toIPv4Address() and 0 < entry.prefixLength() < 32:
                link = IPv4Interface(f"{ip}/{entry.prefixLength()}")
                if link.ip.is_private and not link.ip.is_loopback:
                    links.append((ip, link.network))
    return discover(links, stop)


def _search_worker(finder, stop, replies):
    # Do not keep a window alive or call Qt widgets from the worker.
    try:
        replies.put(finder(stop))
    except Exception:  # an unavailable network must not interrupt USB setup
        replies.put(Result(incomplete=True))


class CameraAssign(QWidget):
    """All cameras as live tiles. cams: the list to change; finder() -> [(source, [sizes])] of USB cameras."""

    changed = Signal()

    def __init__(self, cams: list, finder=None, parent=None, *, network=None):
        super().__init__(parent)
        self.cams = cams
        self.finder = finder or (lambda: [])
        self.network = network
        self._stop = None
        self._resume_search = False
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._receive_streams)
        self._streams = {}
        self._manual = []
        self._endoscope_notice = ""
        self.found: list[tuple[str, list[str]]] = []
        self.tiles: dict[str, CameraTile] = {}          # by device, see base_source()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        from .glas_dialog import NoticeLabel
        self.text = NoticeLabel(kind="attention")
        self.text.setWordWrap(True)
        self.discovery_note = NoticeLabel(kind="note")
        self.discovery_note.hide()
        v.addWidget(self.discovery_note)
        self.grid_box = QWidget()
        self.grid = QGridLayout(self.grid_box)
        self.grid.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.grid_box, 1)
        v.addWidget(self.text)
        row = QHBoxLayout()
        self.b_search = QPushButton("Neu suchen")
        self.b_search.clicked.connect(self.search)
        self.b_net = QPushButton()
        bind(self.b_net, "camera.discovery.manual")
        self.b_net.setCheckable(True)
        row.addWidget(self.b_search)
        row.addWidget(self.b_net)
        row.addStretch(1)
        v.addLayout(row)
        self.net_box = QWidget()
        nv = QVBoxLayout(self.net_box)
        nv.setContentsMargins(0, 0, 0, 0)
        nl = QLabel("Adresse der Kamera (steht in ihrer Anleitung oder App):")
        nl.setWordWrap(True)
        nv.addWidget(nl)
        nr = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("http://… / rtsp://…")
        self.b_add = QPushButton("Hinzufügen")
        self.b_add.clicked.connect(self.add_network)
        self.url.returnPressed.connect(self.add_network)
        nr.addWidget(self.url, 1)
        nr.addWidget(self.b_add)
        nv.addLayout(nr)
        self.net_note = QLabel("")
        self.net_note.setWordWrap(True)
        nv.addWidget(self.net_note)
        self.net_box.setVisible(False)
        self.b_net.toggled.connect(self.net_box.setVisible)
        v.addWidget(self.net_box)
        self._empty_space = QWidget()
        v.addWidget(self._empty_space, 1)
        for b in (self.b_search, self.b_net, self.b_add):
            b.setAutoDefault(False)

    # ------------------------------------------------------------ list of devices
    def endoscope_notice(self, key: str):
        self._endoscope_notice = tr(key)

    def search(self) -> None:
        """USB results appear immediately. Network discovery can finish independently."""
        self._endoscope_notice = ""
        self._start_network()
        try:
            usb = list(self.finder())
        except Exception:  # noqa: BLE001 - no camera system: the known cameras stay
            usb = []
        # DirectShow addresses cameras of the same model by their occurrence in the device list.
        seen = {}
        for i, (src, sizes) in enumerate(usb):
            rank = seen.get(src, 0)
            seen[src] = rank + 1
            if rank and src.startswith("dshow:"):
                usb[i] = (src + f" [USB {rank+1}]", sizes)
        self.found = usb + [(url, []) for url in self._manual]
        self.fill()

    def _start_network(self):
        self._resume_search = False
        self.cancel_search()
        self._streams.clear()
        if self.network is not None:
            self._stop = Event()
            self._replies = SimpleQueue()
            self.b_search.setEnabled(False)
            self._poll.start(60)
            Thread(target=_search_worker, args=(self.network, self._stop, self._replies), daemon=True).start()

    def cancel_search(self):
        if self._stop is not None:
            self._stop.set()
            self._stop = None
            self._poll.stop()
        self.b_search.setEnabled(True)
        self.discovery_note.hide()

    def hideEvent(self, event):
        if self._stop is not None:
            self._resume_search = True
            self.cancel_search()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._resume_search:
            self._start_network()
            self.fill()

    def _receive_streams(self):
        if self._stop is None:
            return
        try:
            result = self._replies.get_nowait()
        except Empty:
            return
        self.cancel_search()
        self._streams = result.streams
        self.found.extend((url, []) for url in self._streams if url not in self._manual)
        self.fill()
        if result.locked or result.incomplete:
            self.discovery_note.setText(tr("camera.discovery.login" if result.locked else "camera.discovery.partial"))
            self.discovery_note.show()

    def camera_of(self, source: str) -> CameraConfig | None:
        key = base_source(source)
        direct = next((c for c in self.cams if base_source(c.source) == key), None)
        if direct is not None:
            return direct
        linked = [c for c in self.cams if c.source in (c.settings.get("usb_source"), c.settings.get("pi_stream"))
                  and key in (base_source(c.settings.get("usb_source", "")), c.settings.get("pi_stream"))]
        return linked[0] if len(linked) == 1 else None

    def fill(self) -> None:
        from .texts import t as text

        def device_name(source):
            if source.startswith("dshow:"):
                return base_source(source)[6:]
            if source in self._streams:
                return text("camera.discovery.title", name=self._streams[source])
            return text("camera.endoscope.name" if source.startswith("endoskop") else "guide.network")

        rows = [(c.source, device_name(c.source), c.kind if c.kind in ROLE_NAMES else "") for c in self.cams]
        rows.extend((src, device_name(src), "") for src, _sizes in self.found if self.camera_of(src) is None)
        # Roles are saved in click order. Keep known previews in place when results arrive or refresh.
        old = self.tiles
        positions = {key: i for i, key in enumerate(old)}
        rows.sort(key=lambda row: positions.get(base_source(row[0]), len(positions)))
        self.tiles = {}
        while self.grid.count():
            self.grid.takeAt(0)
        endoscope_found = any(src == "endoskop" for src, _ in self.found)
        for n, (src, title, role) in enumerate(rows):
            offline = src == "endoskop" and not endoscope_found
            source = "" if offline else src
            key = base_source(src)
            tile = old.pop(key, None)
            if tile is None or tile.live.source != source:
                if tile is not None:
                    tile.hide()
                    tile.deleteLater()
                tile = CameraTile(source, role)
                tile.chosen.connect(lambda r, s=src: self._choose_role(s, r))
            tile.setAccessibleName(text("camera.role.number", n=n+1))
            tile.live.setToolTip(title)
            tile.set_role(role)
            if offline:
                tile.live.view.message = self._endoscope_notice or text("camera.endoscope.offline")
            self.grid.addWidget(tile, n // 2, n % 2)
            self.tiles[key] = tile
        for tile in old.values():
            tile.hide()
            tile.deleteLater()
        self.grid_box.setVisible(bool(rows))
        self._empty_space.setVisible(not rows)
        searching = self._stop is not None
        if searching and rows:
            self.discovery_note.setText(text("camera.discovery.search"))
            self.discovery_note.show()
        key = "setup.cam.choose" if rows else ("camera.discovery.search" if searching else "setup.cam.empty")
        hint = text(key)
        if self._endoscope_notice:
            hint = self._endoscope_notice + ("\n" + hint if rows or searching else "")
        self.text.setText(hint)

    # ------------------------------------------------------------ changes
    def _choose_role(self, source, role):
        for tile in self.tiles.values():
            tile.example.hide()
        self.assign(source, role)
        tile = self.tiles.get(base_source(source))
        if tile is not None and role in ROLE_NAMES and tile.isVisible():
            tile.example.show_role(role)

    def assign(self, source: str, role: str) -> None:
        """Give the camera of this source a role ("" = not used). Only one camera can sit on the head."""
        cam = self.camera_of(source)
        if role == "head":
            for c in self.cams:
                if c is not cam and c.kind == "head":
                    c.set_role("other")
        if cam is None:
            if not role:
                return
            sizes = next((s for src, s in self.found if base_source(src) == base_source(source)), [])
            self.cams.append(CameraConfig(free_name(role, self.cams), role, best_source(source, sizes, role)))
        else:
            cam.set_role(role or "other")
        for key, t in self.tiles.items():
            c = self.camera_of(key)
            t.set_role(c.kind if c is not None and c.kind in ROLE_NAMES else "")
            if c is not None and t.live.source:
                t.live.set_source(c.source)
        self.changed.emit()

    def add_network(self) -> bool:
        url = self.url.text().strip()
        if not url.lower().startswith(("http://", "https://", "rtsp://")):
            self.net_note.setText("Die Adresse muss mit http://, https:// oder rtsp:// beginnen.")
            return False
        self.net_note.setText("")
        if self.camera_of(url) is None and url not in self._manual:
            self._manual.append(url)
        if self.camera_of(url) is None and all(src != url for src, _s in self.found):
            self.found.append((url, []))
        self.url.clear()
        self.b_net.setChecked(False)
        self.fill()
        return True


class CameraCheck(QWidget):
    """Live picture of one camera and the question whether it is good (review F14: a picture that arrives is
    not yet a good picture). answered: "ok", "blur", "cropped" or "wrong" (another camera)."""

    answered = Signal(str)

    def __init__(self, cam: CameraConfig, parent=None, *, save=None):
        super().__init__(parent)
        self.cam = cam
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.live = LiveView(cam.source)
        self.live.view.setMinimumSize(320, 220)
        self.live.pictured.connect(lambda _on: self.refresh())
        preview = QHBoxLayout()
        preview.addWidget(self.live, 1)
        from .camera_pi import PiSliders
        from .usb_controls import CameraControls
        factory = PiSliders if PiSliders.fits(cam.source) else CameraControls
        if save is not None and (cam.source.startswith("dshow:") or factory is PiSliders):
            self.controls = factory(cam, save)
            self.controls.setFixedWidth(224)
            preview.addWidget(self.controls, 0, Qt.AlignVCenter)
            self.live.pictured.connect(lambda ready: self.controls.refresh() if ready else self.controls.hide())
        v.addLayout(preview, 1)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        v.addWidget(self.text)
        row = QHBoxLayout()
        self.b_ok = QPushButton("Ja, passt")
        self.b_blur = QPushButton("Unscharf")
        self.b_wrong = QPushButton("Falsche Kamera")
        self.b_ok.clicked.connect(lambda: self.answer("ok"))
        self.b_blur.clicked.connect(lambda: self.answer("blur"))
        self.b_wrong.clicked.connect(lambda: self.answer("wrong"))
        # a picture that arrives can still be black (cap on, dark room, wrong source): give that an answer too
        from .texts import bind
        self.b_black = QPushButton()
        bind(self.b_black, "camera.check.black")
        self.b_black.clicked.connect(self._black)
        self.b_cropped = QPushButton()
        bind(self.b_cropped, "camera.check.cropped")
        self.b_cropped.clicked.connect(lambda: self.answer("cropped"))
        for b in (self.b_ok, self.b_blur, self.b_black, self.b_cropped, self.b_wrong):
            b.setAutoDefault(False)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.state = "ask"                 # ask, blur, ok
        self.waited = False                # no picture for some seconds
        self.live.pictured.connect(self._pictured)
        self.refresh()

    def _pictured(self, on: bool) -> None:
        self.waited = not on
        self.refresh()

    def _black(self) -> None:
        self.state = "black"
        self.refresh()
        self.answered.emit("blur")         # not confirmed: the steps after it stay locked, like with a blurred one

    def set_confirmed(self, on: bool) -> None:
        self.state = "ok" if on else "ask"
        self.refresh()

    def answer(self, what: str) -> None:
        if what == "cropped" and self.cam.kind != "overview":
            return
        if what in ("ok", "blur", "cropped"):
            if not self.live.has_picture:
                return
            self.state = what
        self.refresh()
        self.answered.emit(what)

    def refresh(self) -> None:
        pic = self.live.has_picture
        for b in (self.b_ok, self.b_blur, self.b_black):
            if b is not self.b_ok or not getattr(self, "external_ok", False):
                b.setVisible(pic)
        self.b_cropped.setVisible(pic and self.cam.kind == "overview")
        self.b_ok.setEnabled(pic)
        self.b_ok.setText("Ja, jetzt passt es" if self.state in ("blur", "black", "cropped") else "Ja, passt")
        if not pic and not self.waited:
            text = "Einen Moment, das Bild kommt gleich …"
        elif not pic:
            text = self.no_picture_help()
        elif self.state == "cropped":
            from .texts import t
            text = t("camera.check.cropped_help")
        elif self.state == "blur":
            text = ("Drehe vorsichtig am Objektiv, bis das Bild scharf ist; du siehst es hier sofort. Hat die Kamera keinen "
                    "Ring, ändere den Abstand oder wische die Linse sauber.")
        elif self.state == "black":
            from .texts import t
            text = t("camera.check.black_help")
        elif self.state == "ok":
            text = "✓ Das Bild ist gut."
        elif self.cam.kind == "head":
            from .texts import t
            text = t("camera.check.head.ask")
        else:
            text = "Siehst du das ganze Bett, und ist das Bild scharf?"
        from .glas_dialog import notice_style
        self.text.setStyleSheet(notice_style("attention") if pic and self.state == "cropped" else "")
        self.text.setText(text)

    def no_picture_help(self) -> str:
        """What to try when no picture comes; AxolBeam keeps trying meanwhile."""
        from .texts import t
        if self.cam.source.startswith(("http", "rtsp")):
            tips = ("Ist die Kamera (oder der Raspberry Pi) eingeschaltet und im selben WLAN?",
                    "Stimmt die Adresse?")
        else:
            tips = ("Steckt das USB-Kabel fest? Probiere einen anderen USB-Anschluss.",
                    t("camera.busy.other"))
        return ("Kein Bild. AxolBeam versucht es weiter.\n\n" + "\n".join(f"•  {t}" for t in tips)
                + "\n\nKlappt es nicht, geht es mit „Weiter“ ohne diese Kamera weiter.")


__all__ = ["CameraAssign", "CameraCheck", "CameraTile", "LiveView", "base_source", "best_source"]
