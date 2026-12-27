""
from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlparse


class GeraeteSperre(RuntimeError):
    """A test or a walk tried to reach a real camera, a serial port or another computer."""


_INSTALLED = False
_LOCAL = ("127.0.0.1", "localhost", "::1")


def _refuse(what: str):
    raise GeraeteSperre(f"Test: kein Zugriff auf echte Geräte ({what})")


def _is_local_url(url: str) -> bool:
    return (urlparse(url).hostname or "") in _LOCAL


def _is_plain_file(target) -> bool:
    """A path to a file (to read or to write), not a device, a camera index or a network address."""
    if not isinstance(target, (str, os.PathLike)):
        return False
    s = os.fspath(target)
    return "://" not in s and not s.startswith(("video=", "audio=", "dshow:", "/dev/"))


def install() -> None:
    """Switch the guard on for this process (calling it twice does nothing)."""
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    _guard_network()                              # first: nothing imported below can reach out either
    _guard_cameras()
    _guard_serial()


def installed() -> bool:
    return _INSTALLED


def _guard_cameras() -> None:
    from laserwerk.camera import live, win_endoscope

    win_endoscope.interfaces = lambda: ()
    win_endoscope.connected = lambda: 0
    win_endoscope._system = lambda name: _refuse("WinUSB")

    import tempfile
    temp = os.path.normcase(os.path.realpath(tempfile.gettempdir()))

    def made_by_a_test(folder) -> bool:           # a fake driver that a test wrote into the temp folder
        f = os.path.normcase(os.path.realpath(os.fspath(folder)))
        return f == temp or f.startswith(temp + os.sep)

    load = live.load_endoskop
    endo_camera = live._endoskop_camera

    def load_guarded(folder=live.DEFAULT_ENDOSKOP_DIR):
        if not made_by_a_test(folder):
            _refuse("Kopfkamera-Treiber")
        return load(folder)

    live.load_endoskop = load_guarded
    live.dshow_devices = lambda *a, **k: []

    sim = live.Feed._loop_sim
    mjpeg = live.Feed._loop_mjpeg
    av_loop = live.Feed._loop_av

    endo_loop = live.Feed._loop_endoskop

    def loop_endoskop(self, folder):              # the test picture instead of the real head camera
        if made_by_a_test(folder) or live._endoskop_camera is not endo_camera:
            endo_loop(self, folder)               # a test checks the loop itself with a fake camera
        else:
            sim(self, "640x480")

    def loop_av(self, source):                    # DirectShow, camera index, RTSP ...: only local files
        if _is_plain_file(source) and os.path.isfile(source):
            av_loop(self, source)
        else:
            sim(self, "640x480")

    def loop_mjpeg(self, url):                    # a camera of this computer (test server) is fine
        if _is_local_url(url):
            mjpeg(self, url)
        else:
            sim(self, "640x480")

    live.Feed._loop_endoskop = loop_endoskop
    live.Feed._loop_av = loop_av
    live.Feed._loop_mjpeg = loop_mjpeg

    from laserwerk.camera import capture

    grab = capture.grab

    def grab_guarded(source: str):
        if source.startswith("http") and not _is_local_url(source):
            _refuse(source)
        if source.startswith(("dshow:", "endoskop")):
            _refuse(source)
        return grab(source)

    capture.grab = grab_guarded
    capture.grab_dshow = lambda *a, **k: _refuse("DirectShow")

    try:
        import cv2
        real_capture = cv2.VideoCapture

        def video_capture(*args, **kwargs):
            if args and not _is_plain_file(args[0]):
                _refuse(f"cv2.VideoCapture({args[0]!r})")
            return real_capture(*args, **kwargs)

        cv2.VideoCapture = video_capture
    except ImportError:
        pass

    try:
        import av
        real_open = av.open

        def av_open(target, *args, **kwargs):
            if kwargs.get("format") in ("dshow", "v4l2", "avfoundation", "vfwcap") or not _is_plain_file(target):
                _refuse(f"av.open({target!r})")
            return real_open(target, *args, **kwargs)

        av.open = av_open
    except ImportError:
        pass

    try:
        from laserwerk.gui import camera_dialogs
        camera_dialogs.list_usb_cameras = lambda *a, **k: []
    except ImportError:                           # tests without Qt
        pass
    try:
        from PySide6.QtMultimedia import QMediaDevices
        QMediaDevices.videoInputs = staticmethod(lambda: [])
    except Exception:  # noqa: BLE001 - no QtMultimedia here
        pass


def _guard_serial() -> None:
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        return
    list_ports.comports = lambda *a, **k: []

    def open_refused(self):
        _refuse(f"serieller Anschluss {self.port}")

    serial.Serial.open = open_refused
    try:
        serial.serial_for_url = lambda url, *a, **k: _refuse(f"serieller Anschluss {url}")
    except AttributeError:
        pass


def _is_this_computer(host) -> bool:
    """A loopback address or localhost. An empty host and 0.0.0.0 are not: they do not say where it goes."""
    if isinstance(host, (bytes, bytearray)):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return host.lower().rstrip(".") == "localhost"


def _is_number(host) -> bool:
    """An address in digits: "looking it up" asks nobody."""
    try:
        ipaddress.ip_address(host.split("%")[0] if isinstance(host, str) else host.decode("ascii").split("%")[0])
        return True
    except (ValueError, AttributeError):
        return False


def _guard_network() -> None:
    import socket
    import urllib.request

    inet = (socket.AF_INET, socket.AF_INET6)

    def check(sock, address, how: str) -> None:
        if sock.family in inet and not (isinstance(address, tuple) and address and _is_this_computer(address[0])):
            _refuse(f"Netz, {how} {address!r}")

    def guard_connect(name: str) -> None:
        real = getattr(socket.socket, name)

        def connect(self, address):
            check(self, address, "Verbindung zu")
            return real(self, address)

        setattr(socket.socket, name, connect)

    guard_connect("connect")                      # also ssl, urllib, http.client, websocket and asyncio (selector)
    guard_connect("connect_ex")

    real_sendto = socket.socket.sendto

    def sendto(self, data, *rest):                # sendto(data, address) or sendto(data, flags, address)
        check(self, rest[-1] if rest else None, "UDP an")
        return real_sendto(self, data, *rest)

    socket.socket.sendto = sendto

    if hasattr(socket.socket, "sendmsg"):         # not on Windows
        real_sendmsg = socket.socket.sendmsg

        def sendmsg(self, buffers, ancdata=(), flags=0, address=None):
            if address is None:                   # a connected socket: connect() was checked
                return real_sendmsg(self, buffers, ancdata, flags)
            check(self, address, "UDP an")
            return real_sendmsg(self, buffers, ancdata, flags, address)

        socket.socket.sendmsg = sendmsg

    try:                                          # Windows: asyncio connects and sends past the socket methods
        from asyncio.windows_events import IocpProactor
    except ImportError:
        pass
    else:
        real_connect, real_send = IocpProactor.connect, IocpProactor.sendto

        def proactor_connect(self, conn, address):
            check(conn, address, "Verbindung zu")
            return real_connect(self, conn, address)

        def proactor_sendto(self, conn, buf, flags=0, addr=None):
            if addr is not None:
                check(conn, addr, "UDP an")
            return real_send(self, conn, buf, flags, addr)

        IocpProactor.connect, IocpProactor.sendto = proactor_connect, proactor_sendto

    def guard_lookup(name: str) -> None:          # a name alone already asks the network (DNS, mDNS)
        real = getattr(socket, name)
        own = socket.gethostname().lower()        # http.server asks for the name of this computer

        def lookup(host, *args, **kwargs):
            if not (host is None or _is_this_computer(host) or _is_number(host)
                    or (isinstance(host, str) and host.lower() == own)):
                _refuse(f"Netz, Name {host!r}")
            return real(host, *args, **kwargs)

        setattr(socket, name, lookup)

    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
        guard_lookup(name)

    for name in [n for n in os.environ if n.lower() in ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy")]:
        del os.environ[name]
    urllib.request.getproxies = lambda: {}        # Windows: the proxy of the registry
