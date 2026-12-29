"""Picture settings of a camera at the AxolBeam Pi (exposure, gain, focus, white balance) over the camera helper of
the Pi (install/pi/files/cam/snapshot_full.py, port 8090). The Pi keeps the values; AxolBeam only shows and sends
them. No Qt here."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

PORT = 8090
KEYS = ("exposure", "usb_brightness", "usb_contrast", "gain", "focus", "white_balance")


class NotOffered(Exception):
    """The helper is too old, or this camera has no such settings."""


class NotPaired(Exception):
    """This PC is not paired with that Pi: it may look, not change."""


def address(source: str) -> tuple[str, int] | None:
    """(host, stream port) of a stream of the Pi: http://<pi>:8080/stream"""
    m = re.match(r"http://([^/:@]+):(\d+)/stream/?$", str(source or ""))
    return (m.group(1), int(m.group(2))) if m else None


def camera_number(source: str) -> int | None:
    """The number of the camera behind a stream, as install/pi/cameras.sh gives them out: 8080 is camera 1, then 8082
    is camera 2, 8083 camera 3 ... (8081 belongs to the endoscope, which has no number). None: no such stream."""
    a = address(source)
    if a is None or a[1] < 8080 or a[1] == 8081:
        return None
    return 1 if a[1] == 8080 else a[1] - 8080


def read(source: str, timeout: float = 5.0) -> dict:
    """{key: {"min", "max", "step", "default", "value", "can_auto", "auto"}}"""
    a = address(source)
    if a is None:
        raise NotOffered("")
    try:
        with urllib.request.urlopen(f"http://{a[0]}:{PORT}/controls?port={a[1]}", timeout=timeout) as r:
            return _known(json.loads(r.read())["controls"])
    except urllib.error.HTTPError as e:
        if e.code in (404, 501):
            raise NotOffered("") from None
        try:
            why = json.loads(e.read()).get("error") or str(e)
        except Exception:  # noqa: BLE001
            why = str(e)
        raise RuntimeError(why) from None


def _known(got: dict) -> dict:
    return {k: v for k, v in got.items() if k in KEYS}


def camera_id(info):
    return next((v["camera_id"] for v in info.values() if v.get("camera_id")), None)


def transfer(source, settings, *, from_usb):
    """Apply preferences to a visually confirmed stream. Return verified Pi units and skipped keys."""
    if camera_number(source) is None:
        return {}, []
    saved = settings.get("pi_controls") or {}
    try:
        info = read(source)
    except NotOffered:
        info = {}
    identity = camera_id(info)
    # USB preferences are imported once, when the operator confirms the move
    # from DirectShow. Later the stream URL alone is no proof of identity.
    changed = not from_usb and saved.get("_camera_id") != identity
    automatic = settings.get("usb_auto") or []
    requested = {}
    for key in KEYS:
        if changed:
            continue
        if not from_usb and key in saved:
            requested[key] = saved[key]
        elif (from_usb or not identity) and (settings.get(key) is not None or key in automatic):
            value = settings.get(key)
            # DirectShow uses log2(seconds), V4L2 exposure_absolute uses 100 microseconds.
            if key == "exposure" and value is not None:
                value = round(10000 * 2.0 ** value)
            requested[key] = value
    wish = {}
    for key, spec in info.items():
        if key not in requested:
            if spec.get("fresh") and spec["can_auto"]:
                wish[key] = None
            continue
        value = requested[key]
        if value is None:
            if spec["can_auto"]:
                wish[key] = None
        elif spec["min"] <= value <= spec["max"]:
            step = max(1, spec["step"])
            aligned = spec["min"] + round((value - spec["min"]) / step) * step
            if aligned <= spec["max"]:
                wish[key] = aligned
    verified = {"_camera_id": identity} if identity else {}
    if wish:
        write(source, wish)
        actual = read(source)
        if camera_id(actual) != identity:
            raise RuntimeError("Camera changed during transfer")
        for key, value in wish.items():
            spec = actual.get(key)
            if spec and (None if spec["auto"] else spec["value"]) == value:
                verified[key] = value
    missed = (requested.keys() | wish.keys()) - verified.keys()
    if changed and saved:
        missed.add("camera_id")
    return verified, sorted(missed)


def write(source: str, wish: dict, timeout: float = 20.0) -> dict:
    """Sends {key: whole number, or None = automatic}; the answer is what the camera has now. Only a paired PC may
    change something: the wish goes to the job server of the Pi, with the login of the pairing."""
    from ..pi import DEFAULT_PORT
    from ..pi.client import PiClient, PiError
    from ..remote import pairing
    a = address(source)
    if a is None:
        raise NotOffered("")
    e = pairing.get(a[0], DEFAULT_PORT)
    if e is None:
        raise NotPaired("")
    c = PiClient(a[0], int(e.get("port", DEFAULT_PORT)), fingerprint=e["fingerprint"], timeout=8.0, keepalive=False)
    try:
        c.connect()
        c.login(e["client_id"], e["token"], e.get("name") or "AxolBeam-PC")
        return _known(c.request("camera_set", timeout=timeout, port=a[1], controls=wish)["controls"])
    except PiError as ex:
        if "Unbekannte Anfrage" in str(ex):
            raise NotOffered("") from None
        raise RuntimeError(str(ex)) from None
    except (OSError, TimeoutError) as ex:
        raise RuntimeError(str(ex) or type(ex).__name__) from None
    finally:
        c.close()
