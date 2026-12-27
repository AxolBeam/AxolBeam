"""Image import (stage 11.1): PNG, JPG, BMP, GIF, TIF, WEBP as an embedded bitmap
shape on an Image layer. Size from the file's DPI (96 DPI when it has none)."""
from __future__ import annotations

import base64
import os

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp")


def is_image(path: str) -> bool:
    return path.lower().endswith(IMAGE_EXT)


def _dpi(path: str, raw: bytes) -> float:
    """Resolution stored in the file (PNG pHYs, JPEG JFIF, BMP header); 96 without."""
    import struct
    d = None
    try:
        if raw.startswith(b"\x89PNG"):
            i = 8
            while i + 8 <= len(raw):
                n, typ = struct.unpack(">I4s", raw[i:i + 8])
                if typ == b"pHYs" and n >= 9:
                    px, py, unit = struct.unpack(">IIB", raw[i + 8:i + 17])
                    if unit == 1:
                        d = px * 0.0254
                    break
                if typ in (b"IDAT", b"IEND"):
                    break
                i += 12 + n
        elif raw.startswith(b"\xff\xd8") and raw[6:11] == b"JFIF\x00":
            unit, dx = raw[13], struct.unpack(">H", raw[14:16])[0]
            d = dx if unit == 1 else dx * 2.54 if unit == 2 else None
        elif raw.startswith(b"BM") and len(raw) >= 42:
            ppm = struct.unpack("<i", raw[38:42])[0]
            d = ppm * 0.0254 if ppm > 0 else None
    except Exception:
        d = None
    if not d:                      # TIF, EXIF-JPEG and others: ask Pillow when it is there
        try:
            import io
            from PIL import Image
            with Image.open(io.BytesIO(raw)) as im:
                v = im.info.get("dpi")
                if v:
                    d = float(v[0])
        except Exception:
            d = None
    return d if d and 30 <= d <= 5000 else 96.0


def png_with_dpi(png: bytes, dpi: float) -> bytes:
    """PNG bytes with a pHYs chunk (pixels per metre), so other programs know the size."""
    import struct
    import zlib
    if not png.startswith(b"\x89PNG") or dpi <= 0:
        return png
    ppm = int(round(dpi / 0.0254))
    body = b"pHYs" + struct.pack(">IIB", ppm, ppm, 1)
    chunk = struct.pack(">I", 9) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    i = 8 + 12 + struct.unpack(">I", png[8:12])[0]          # after IHDR
    return png[:i] + chunk + png[i:]


def image_shape(raw: bytes, layer: int, x: float, y: float, dpi: float | None = None):
    """Bitmap shape from file bytes, centred at (x, y). Formats Qt may not show
    (TIF, WEBP, GIF) are stored as PNG."""
    import cv2
    import numpy as np
    from .document import Shape
    arr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    if arr is None:
        raise ValueError("Bild nicht lesbar")
    h_px, w_px = arr.shape[:2]
    head = raw[:12]
    if not (head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8") or head.startswith(b"BM")):
        if arr.dtype != np.uint8:
            arr = (arr / 257).astype(np.uint8)
        ok, buf = cv2.imencode(".png", arr)
        raw = buf.tobytes()
    d = dpi or 96.0
    w, h = w_px * 25.4 / d, h_px * 25.4 / d
    return Shape("bitmap", layer, (1, 0, 0, 1, x, y), {"w": w, "h": h, "data": base64.b64encode(raw).decode("ascii"),
                                                       "file": "", "px_w": w_px, "px_h": h_px})


def load_image(path: str):
    from .document import Document, Layer
    with open(path, "rb") as f:
        raw = f.read()
    doc = Document()
    s = image_shape(raw, 0, doc.width / 2, doc.height / 2, _dpi(path, raw))
    s.params["file"] = os.path.basename(path)
    doc.layers[0] = Layer(0, mode="image", action="image", speed=6000.0, max_power=20.0, interval=0.1)
    doc.add(s)
    return doc
