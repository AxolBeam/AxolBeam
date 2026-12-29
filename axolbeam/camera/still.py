"""Full-resolution Pi stills. Only a configured Pi may interrupt its own live stream."""
from collections import defaultdict
from threading import Lock
from urllib.parse import urlsplit
import urllib.request
from http.client import HTTPException

from .pi_controls import PORT, address, camera_number

_locks = defaultdict(Lock)
_hosts = set()
_LIMIT = 32 * 1024 * 1024


def register_host(spec):
    if spec.startswith("lwpi://"):
        host = urlsplit(spec).hostname
        if host:
            _hosts.add(host)


def register_device(device):
    if getattr(device, "connection", "") in ("axolbeam_pi", "laserwerk_pi"):
        host = urlsplit(getattr(device, "address", "")).hostname
        if host:
            _hosts.add(host)


def available(source):
    at = address(source)
    return bool(at and at[0].lower() in _hosts and camera_number(source) is not None)


def full_frame(source):
    if not available(source):
        return None
    from .live import _decode_jpeg
    host = address(source)[0]
    number = camera_number(source)
    url = f"http://{host}:{PORT}/snapshot4k?cam={number}"
    # A request stops and restarts the stream. Never race two users of one camera.
    with _locks[(host, number)]:
        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                data = response.read(_LIMIT + 1)
            if len(data) > _LIMIT or not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
                return None
            try:
                return _decode_jpeg(data)
            except Exception:
                return None  # The regular stream is still available if the JPEG decoder fails.
        except (OSError, ValueError, HTTPException):
            return None
