"""Live camera feeds, the built-in stream server and recording.

A Feed runs one background thread per camera source and always holds the
newest frame (RGB numpy array) plus a counter, so any number of viewers (live
window, overlay, stream server, recorder) can share one camera.

Sources
  dshow:<name>        Windows camera (PyAV / DirectShow); "dshow:<name>@1920x1080" picks a size
  http(s)://...       MJPEG stream
  rtsp://...          network camera (PyAV)
  endoskop            built-in Windows USB MJPEG head camera reader
  endoskop:<dir>      explicitly configured legacy camera module
  file:<path>         a still picture, or a folder: its pictures in turn (tests, offline work)
  sim:<w>x<h>         generated test picture with a moving mark (tests)
"""
from __future__ import annotations

import importlib.util
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

DEFAULT_ENDOSKOP_DIR = os.path.join(os.path.expanduser("~"), "Endoskop")


def _decode_jpeg(data: bytes) -> np.ndarray:
    try:
        import cv2
        a = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if a is not None:
            return a[:, :, ::-1].copy()
    except ImportError:
        pass
    from .capture import decode_jpeg
    return decode_jpeg(data)


def encode_jpeg(img: np.ndarray, quality: int = 80) -> bytes:
    try:
        import cv2
        ok, buf = cv2.imencode(".jpg", img[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, quality])
        if ok:
            return buf.tobytes()
    except ImportError:
        pass
    from PySide6.QtCore import QBuffer, QIODevice
    from .capture import array_to_qimage
    b = QBuffer()
    b.open(QIODevice.WriteOnly)
    array_to_qimage(img).save(b, "JPG", quality)
    return bytes(b.data())


# ---------------------------------------------------------------- camera controls
# Exposure, focus and white balance of a USB (DirectShow) camera. None = automatic.
# A dshow camera with any manual value is read through OpenCV, which can set them;
# otherwise through FFmpeg as before.
CONTROL_RANGES = {"exposure": (-13, 0, -6), "focus": (0, 255, 0), "white_balance": (2800, 6500, 4500)}
_controls: dict[str, dict] = {}
_controls_ver: dict[str, int] = {}


def set_controls(source: str, values: dict) -> None:
    """Manual values (or None for Auto) for exposure / focus / white_balance of a source."""
    _controls[source] = {k: values.get(k) for k in CONTROL_RANGES}
    _controls_ver[source] = _controls_ver.get(source, 0) + 1


def controls(source: str) -> dict:
    return dict(_controls.get(source, {}))


def controls_supported(source: str) -> bool:
    """Only USB cameras (DirectShow) let Laserwerk set exposure, focus and white balance."""
    return source.startswith("dshow:")


def _dshow_slot(name):
    import re
    match = re.fullmatch(r"(.+) \[USB ([1-9][0-9]*)\]", name)
    return (match[1], int(match[2])-1) if match else (name, 0)


def open_dshow(name: str, size: str = ""):
    ""
    import av
    tries = [{"vcodec": "mjpeg", "video_size": size}, {"vcodec": "mjpeg"}, {}] if size else [{"vcodec": "mjpeg"}, {}]
    last = None
    name, slot = _dshow_slot(name)
    for extra in tries:
        if slot:
            extra = dict(extra, video_device_number=str(slot))
        try:
            return av.open(f"video={name}", format="dshow", options={"rtbufsize": "200M", **extra})
        except Exception as e:  # noqa: BLE001 - next, more forgiving try
            last = e
    raise RuntimeError(f"Kamera '{name}' lässt sich nicht öffnen: {last}")


def dshow_devices() -> list[str]:
    """Names of the DirectShow video devices in enumeration order (= OpenCV index)."""
    import av
    import av.logging
    old = av.logging.get_level()
    av.logging.set_level(av.logging.INFO)
    names = []
    try:
        with av.logging.Capture() as logs:
            try:
                av.open("dummy", format="dshow", options={"list_devices": "true"})
            except Exception:
                pass
        for _, _, text in logs:
            t = text.strip()
            if t.startswith('"') and "(video)" in t:
                names.append(t.split('"')[1])
    finally:
        av.logging.set_level(old)
    return names


def apply_controls(cap, values: dict) -> None:
    """Set the OpenCV (DirectShow) capture properties; None = automatic."""
    import cv2
    e, f, wb = values.get("exposure"), values.get("focus"), values.get("white_balance")
    if e is None:
        cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.75)     # DirectShow: 0.75 = auto, 0.25 = manual
    else:
        cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)
        cap.set(cv2.CAP_PROP_EXPOSURE, float(e))
    if f is None:
        cap.set(cv2.CAP_PROP_AUTOFOCUS, 1)
    else:
        cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)
        cap.set(cv2.CAP_PROP_FOCUS, float(f))
    if wb is None:
        cap.set(cv2.CAP_PROP_AUTO_WB, 1)
    else:
        cap.set(cv2.CAP_PROP_AUTO_WB, 0)
        cap.set(cv2.CAP_PROP_WB_TEMPERATURE, float(wb))



_ENDO_CAMS: dict = {}
_ENDO_LOCK = threading.Lock()


def _endoskop_camera(folder: str):
    """One endoskop.Camera (with its USB thread) per folder for the whole program: every new
    one would start another USB thread that never ends and blocks the device ("Access denied")."""
    key = os.path.normcase(os.path.abspath(folder))
    with _ENDO_LOCK:
        cam = _ENDO_CAMS.get(key)
        if cam is None:
            mod = load_endoskop(folder)
            cam = mod.Camera()
            threading.Thread(target=cam.run, name="endoskop usb", daemon=True).start()
            _ENDO_CAMS[key] = cam
        return cam

class Feed:
    """Continuous frames from one source (thread-safe, shared)."""
    RETRY = 5.0       # seconds between reconnect attempts
    TIMEOUT = 5.0     # network read limit

    def __init__(self, source: str):
        self.source = source
        self.frame: np.ndarray | None = None
        self.jpeg: bytes | None = None      # raw JPEG when the source delivers one (MJPEG, endoscope)
        self.count = 0
        self.fps = 0.0
        self.status = "startet ..."
        self.error: str | None = None
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._users = 0
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ control
    def start(self) -> "Feed":
        self._users += 1
        self._stop.clear()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name=f"feed {self.source}", daemon=True)
            self._thread.start()
        return self

    def release(self) -> None:
        self._users = max(0, self._users - 1)
        if self._users == 0:
            self._stop.set()

    def stop(self) -> None:
        self._users = 0
        self._stop.set()

    def wait_frame(self, after: int = -1, timeout: float = 5.0):
        """Block until a frame newer than `after` exists; returns (count, frame) or (count, None)."""
        end = time.time() + timeout
        with self._cond:
            while (self.frame is None or self.count <= after) and not self._stop.is_set():
                left = end - time.time()
                if left <= 0:
                    break
                self._cond.wait(left)
            # a stopped camera: the last picture stays for the display, but it is no answer to "a newer one"
            return self.count, (self.frame if self.count > after else None)

    def _publish(self, img: np.ndarray | None, jpeg: bytes | None = None) -> None:
        if img is None and jpeg is not None:
            img = _decode_jpeg(jpeg)
        now = time.time()
        with self._cond:
            self.frame, self.jpeg = img, jpeg
            self.count += 1
            if not hasattr(self, "_t0"):
                self._t0, self._n0 = now, 0
            self._n0 += 1
            if now - self._t0 >= 1.0:
                self.fps = self._n0 / (now - self._t0)
                self._t0, self._n0 = now, 0
            self.status = f"live, {self.fps:.1f} Bilder/s"
            self.error = None
            self._cond.notify_all()

    # -------------------------------------------------------------- loops
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                s = self.source
                if s.startswith("sim:"):
                    self._loop_sim(s[4:])
                elif s.startswith("file:"):
                    self._loop_file(s[5:])
                elif s.startswith(("http://", "https://")):
                    self._loop_mjpeg(s)
                elif s.startswith("endoskop"):
                    self._loop_endoskop(s.split(":", 1)[1] if ":" in s else DEFAULT_ENDOSKOP_DIR)
                else:
                    self._loop_av(s)
            except Exception as e:   # camera gone, busy, unplugged: retry every RETRY s
                self.error = str(e)
                self.status = f"Fehler: {e}"
                with self._cond:
                    self._cond.notify_all()
                self._stop.wait(self.RETRY)

    def _loop_sim(self, spec: str) -> None:
        w, h = (int(v) for v in (spec or "640x480").split("x"))
        k = 0
        while not self._stop.is_set():
            img = np.full((h, w, 3), 180, np.uint8)
            x = int((k * 7) % (w - 20))
            img[h // 2 - 10:h // 2 + 10, x:x + 20] = (200, 30, 30)
            self._publish(img)
            k += 1
            self._stop.wait(0.05)

    def _loop_file(self, path: str) -> None:
        from PySide6.QtGui import QImage
        from .capture import qimage_to_array
        if os.path.isdir(path):
            files = sorted(os.path.join(path, f) for f in os.listdir(path)
                           if f.lower().endswith((".png", ".jpg", ".jpeg", ".bmp")))
            if not files:
                raise RuntimeError(f"Keine Bilder in {path}")
            i = 0
            while not self._stop.is_set():
                self._publish(qimage_to_array(QImage(files[i % len(files)])))
                i += 1
                self._stop.wait(0.5)
            return
        q = QImage(path)
        if q.isNull():
            raise RuntimeError(f"Bild nicht lesbar: {path}")
        img = qimage_to_array(q)
        while not self._stop.is_set():
            self._publish(img)
            self._stop.wait(0.2)

    def _loop_mjpeg(self, url: str) -> None:
        import urllib.request
        with urllib.request.urlopen(url, timeout=self.TIMEOUT) as r:
            ctype = r.headers.get("Content-Type", "")
            if ctype.startswith("image/"):           # single picture per request
                self._publish(None, r.read())
                while not self._stop.is_set():
                    self._stop.wait(0.2)
                    with urllib.request.urlopen(url, timeout=self.TIMEOUT) as r2:
                        self._publish(None, r2.read())
                return
            buf = b""
            while not self._stop.is_set():
                chunk = r.read(16384)
                if not chunk:
                    raise RuntimeError("Stream beendet")
                buf += chunk
                while True:
                    a = buf.find(b"\xff\xd8")
                    if a < 0:
                        buf = buf[-1:]
                        break
                    b = buf.find(b"\xff\xd9", a + 2)
                    if b < 0:
                        buf = buf[a:]
                        break
                    self._publish(None, buf[a:b + 2])
                    buf = buf[b + 2:]

    def _loop_cv(self, source: str) -> None:
        """DirectShow camera through OpenCV, so exposure / focus / white balance can be set."""
        import cv2
        name, _, size = source[6:].partition("@")
        devs = dshow_devices()
        name, slot = _dshow_slot(name)
        indices = [i for i, item in enumerate(devs) if item == name]
        if slot >= len(indices):
            raise RuntimeError(f"Kamera „{name}“ nicht gefunden")
        cap = cv2.VideoCapture(indices[slot], cv2.CAP_DSHOW)
        if not cap.isOpened():
            raise RuntimeError(f"Kamera „{name}“ lässt sich nicht öffnen")
        try:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            if size:
                w, _, h = size.partition("x")
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(w))
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(h))
            ver = -1
            while not self._stop.is_set():
                if _controls_ver.get(source, 0) != ver:
                    ver = _controls_ver.get(source, 0)
                    apply_controls(cap, controls(source))
                    if not any(v is not None for v in controls(source).values()):
                        return          # all automatic again: back to the FFmpeg path
                ok, frame = cap.read()
                if not ok:
                    raise RuntimeError("Kamera liefert kein Bild")
                self._publish(np.ascontiguousarray(frame[:, :, ::-1]))
        finally:
            cap.release()

    def _loop_av(self, source: str) -> None:
        import av
        if source.startswith("dshow:") and any(v is not None for v in controls(source).values()):
            return self._loop_cv(source)
        if source.startswith("dshow:"):
            name, _, size = source[6:].partition("@")
            c = open_dshow(name, size)
        else:
            c = av.open(source, options={"rtsp_transport": "tcp"} if source.startswith("rtsp") else {})
        try:
            ver = _controls_ver.get(source, 0)
            for f in c.decode(c.streams.video[0]):
                if self._stop.is_set():
                    break
                if _controls_ver.get(source, 0) != ver and any(v is not None for v in controls(source).values()):
                    break               # manual exposure/focus/WB wanted: reopen through OpenCV
                self._publish(f.to_ndarray(format="rgb24"))
        finally:
            c.close()

    def _loop_endoskop(self, folder: str) -> None:
        from . import win_endoscope
        if self.source == "endoskop" and win_endoscope.WINDOWS:
            try:
                win_endoscope.capture(self._stop, lambda jpg: self._publish(None, jpg))
            finally:
                # A disconnected camera must not supply a previous workpiece as the current image.
                with self._cond:
                    self.jpeg = self.frame = None
                    self._cond.notify_all()
            return
        cam = _endoskop_camera(folder)
        with cam.lock:                      # the shared camera keeps its last picture: it is no new one for this feed
            last = cam.frame_no
        while not self._stop.is_set():
            with cam.lock:
                if cam.frame_no == last:
                    cam.lock.wait(1.0)
                no, jpg = cam.frame_no, cam.frame
            self.status = cam.status
            if jpg is not None and no != last:
                last = no
                self._publish(None, jpg)
        # endoskop.Camera has no stop: one shared instance per folder runs until the program ends,
        # so later feeds and photos reuse it instead of fighting over the USB device


_endoskop_mods: dict = {}


def load_endoskop(folder: str = DEFAULT_ENDOSKOP_DIR):
    """Import the user's endoskop.py driver module from its folder (with its lib/).
    One module per folder (N-22): a second folder gets its own driver, not the first one's."""
    key = os.path.normcase(os.path.abspath(folder))
    mod = _endoskop_mods.get(key)
    if mod is None:
        path = os.path.join(folder, "endoskop.py")
        if not os.path.exists(path):
            raise RuntimeError(f"Treiber der Kopfkamera nicht gefunden: {path}")
        import sys
        lib = os.path.join(folder, "lib")
        if os.path.isdir(lib) and lib not in sys.path:
            sys.path.insert(0, lib)
        spec = importlib.util.spec_from_file_location("laserwerk_endoskop_%d" % len(_endoskop_mods), path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _endoskop_mods[key] = mod
    return mod


# ------------------------------------------------------------ feed registry
_feeds: dict[str, Feed] = {}


def feed(source: str) -> Feed:
    """The shared feed for a source (not started; call .start())."""
    f = _feeds.get(source)
    if f is None:
        f = _feeds[source] = Feed(source)
    return f


def stop_all(wait: float = 2.0) -> None:
    """Stop every capture thread and wait for them (also at program end, so no
    thread is still decoding while Python and Qt shut down)."""
    feeds = list(_feeds.values())
    for f in feeds:
        f.stop()
    end = time.time() + wait
    for f in feeds:
        t = f._thread
        if t is not None and t.is_alive():
            t.join(max(0.0, end - time.time()))


import atexit  # noqa: E402
atexit.register(stop_all)


# -------------------------------------------------------------- stream server
class StreamServer:
    """Serves every camera as MJPEG.

      /                               page listing all cameras
      /cam/<Name>/stream              MJPEG stream (straightened when a lens is known)
      /cam/<Name>/snapshot.jpg        single picture
      ...?raw=1                       without lens correction
      /cam/<n>.mjpg, /cam/<n>.jpg     the same by number

    Binds to 127.0.0.1 (this computer only) unless lan=True (home network)."""

    def __init__(self, cameras: list, host: str = "127.0.0.1", port: int = 8090, lan: bool | None = None):
        # cameras: [(name, source)] or [(name, source, process)] where process(img) straightens a frame
        self.cameras = [tuple(c) + (None,) * (3 - len(c)) for c in cameras]
        if lan is not None:
            host = "0.0.0.0" if lan else "127.0.0.1"
        self.host, self.port = host, port
        self.httpd: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        return f"http://{'127.0.0.1' if self.host in ('0.0.0.0', '') else self.host}:{self.port}/"

    def _find(self, path: str):
        from urllib.parse import unquote, urlsplit, parse_qs
        u = urlsplit(path)
        raw = parse_qs(u.query).get("raw", ["0"])[0] in ("1", "true", "yes")
        parts = [unquote(x) for x in u.path.split("/") if x]
        if len(parts) >= 2 and parts[0] == "cam":
            if len(parts) == 2:                          # /cam/<n>.mjpg or /cam/<n>.jpg
                stem, _, ext = parts[1].rpartition(".")
                try:
                    cam = self.cameras[int(stem)]
                except (ValueError, IndexError):
                    return None
                return cam, ("snapshot" if ext == "jpg" else "stream"), raw
            name, what = parts[1], parts[2]
            for cam in self.cameras:
                if cam[0] == name:
                    return cam, ("snapshot" if what.startswith("snapshot") else "stream"), raw
        return None

    def start(self) -> None:
        srv = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.split("?")[0] in ("/", "/index.html"):
                    from urllib.parse import quote
                    from html import escape
                    rows = "".join(
                        f'<h2>{escape(c[0])}</h2><img src="/cam/{quote(c[0])}/stream" style="max-width:100%">'
                        f'<p><a href="/cam/{quote(c[0])}/snapshot.jpg">Einzelbild</a> · '
                        f'<a href="/cam/{quote(c[0])}/stream?raw=1">roh</a></p>' for c in srv.cameras)
                    body = (f"<!doctype html><meta charset=utf-8><title>AxolBeam Kameras</title>"
                            f"<body style='background:#222;color:#ddd;font-family:sans-serif'>{rows}</body>").encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                hit = srv._find(self.path)
                if hit is None:
                    self.send_error(404)
                    return
                (name, source, process), what, raw = hit
                f = feed(source).start()

                def frame_bytes(img):
                    if process is not None and not raw:
                        try:
                            return encode_jpeg(process(img))
                        except Exception:
                            pass
                    return f.jpeg if f.jpeg is not None else encode_jpeg(img)
                try:
                    if what == "snapshot":
                        _, img = f.wait_frame(-1, 5)
                        if img is None:
                            self.send_error(503)
                            return
                        data = frame_bytes(img)
                        self.send_response(200)
                        self.send_header("Content-Type", "image/jpeg")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                    self.end_headers()
                    last = -1
                    while srv.httpd is not None:
                        last, img = f.wait_frame(last, 5)
                        if img is None:
                            continue
                        data = frame_bytes(img)
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n")
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    f.release()

        self.httpd = ThreadingHTTPServer((self.host, self.port), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, name="stream server", daemon=True).start()

    def stop(self) -> None:
        h, self.httpd = self.httpd, None
        if h:
            h.shutdown()
            h.server_close()


# ------------------------------------------------------------------- recording
class Recorder:
    """Writes a feed to an MP4 file. interval = 0: every frame (normal video);
    interval > 0: one frame every `interval` seconds, played at 25 fps (time lapse)."""

    def __init__(self, source: str, path: str, interval: float = 0.0, fps: int = 25):
        self.source, self.path, self.interval, self.fps = source, path, interval, fps
        self.frames = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: str | None = None

    def start(self) -> "Recorder":
        self._thread = threading.Thread(target=self._run, name="recorder", daemon=True)
        self._thread.start()
        return self

    def stop(self, wait: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(wait)

    def _run(self) -> None:
        import av
        f = feed(self.source).start()
        out = stream = None
        try:
            last, t_last = -1, 0.0
            while not self._stop.is_set():
                last, img = f.wait_frame(last, 2)
                if img is None:
                    continue
                now = time.time()
                if self.interval and now - t_last < self.interval:
                    continue
                t_last = now
                if out is None:
                    h, w = img.shape[:2]
                    out = av.open(self.path, "w")
                    stream = out.add_stream("mpeg4", rate=self.fps)
                    codec = stream.codec_context
                    width, height = w - w % 2, h - h % 2
                    codec.width, codec.height = width, height
                    codec.pix_fmt = "yuv420p"
                    codec.bit_rate = 4_000_000
                frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(img[:height, :width]),
                                                   format="rgb24")
                for p in stream.encode(frame):
                    out.mux(p)
                self.frames += 1
        except Exception as e:
            self.error = str(e)
        finally:
            if out is not None:
                for p in stream.encode():
                    out.mux(p)
                out.close()
            f.release()
