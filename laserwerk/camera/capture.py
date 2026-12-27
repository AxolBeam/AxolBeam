"""Getting frames from cameras.

* "dshow:<name>"  Windows camera via PyAV/DirectShow (as the user's overview tool does)
* "http://..."    MJPEG stream (the endoscope head camera service)

Frames are returned as JPEG bytes (http) or RGB numpy arrays (dshow);
decode_jpeg() turns bytes into an array via Qt.
"""
from __future__ import annotations

import time
import urllib.request

import numpy as np


def grab_mjpeg(url: str, timeout: float = 5.0, skip: int = 1) -> bytes:
    """Read one complete JPEG from a multipart MJPEG stream (skips `skip` frames
    first, so the picture is fresh)."""
    with urllib.request.urlopen(url, timeout=timeout) as r:
        buf = b""
        found = 0
        t0 = time.time()
        while time.time() - t0 < timeout:
            chunk = r.read(16384)
            if not chunk:
                break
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
                jpg = buf[a:b + 2]
                buf = buf[b + 2:]
                if found >= skip:
                    return jpg
                found += 1
    raise RuntimeError(f"Kein Bild von {url}")


def grab_dshow(name: str, size: str | None = "3840x2160", settle: float = 3.0, tries: int = 3) -> np.ndarray:
    import av
    last = None
    for _ in range(tries):
        try:
            from .live import open_dshow
            nm, _, sz = name.partition("@")          # "dshow:<name>@1920x1080" picks a size
            c = open_dshow(nm, sz or size or "")
            t0, img = time.time(), None
            for f in c.decode(c.streams.video[0]):
                if time.time() - t0 > settle:  # let autofocus and exposure settle
                    img = f.to_ndarray(format="rgb24")
                    break
            c.close()
            if img is not None:
                return img
        except Exception as e:  # camera briefly busy
            last = e
            time.sleep(1.5)
    raise RuntimeError(f"Kamera '{name}' nicht erreichbar: {last}")


def decode_jpeg(data: bytes) -> np.ndarray:
    from PySide6.QtGui import QImage
    img = QImage.fromData(data, "JPG").convertToFormat(QImage.Format_RGB888)
    if img.isNull():
        raise RuntimeError("JPEG nicht lesbar")
    return qimage_to_array(img)


def qimage_to_array(img) -> np.ndarray:
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    a = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)
    return a[:, :w * 3].reshape(h, w, 3).copy()


def array_to_qimage(a: np.ndarray):
    from PySide6.QtGui import QImage
    a = np.ascontiguousarray(a)
    h, w = a.shape[:2]
    return QImage(a.data, w, h, w * 3, QImage.Format_RGB888).copy()


def array_to_qimage_alpha(rgb: np.ndarray, alpha: np.ndarray):
    """RGB picture with its own transparency (uint8 0..255), for soft seams between scan pictures."""
    from PySide6.QtGui import QImage
    a = np.ascontiguousarray(np.dstack([rgb, alpha]).astype(np.uint8))
    h, w = a.shape[:2]
    return QImage(a.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def grab(source: str) -> np.ndarray:
    if source.startswith("http"):
        return decode_jpeg(grab_mjpeg(source))
    if source.startswith("dshow:"):
        return grab_dshow(source[6:])
    if source.startswith("file:"):
        from PySide6.QtGui import QImage
        return qimage_to_array(QImage(source[5:]))
    raise ValueError(f"Unbekannte Kameraquelle: {source}")
