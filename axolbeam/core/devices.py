"""Devices (stage 13.1): several device profiles, one active, one default.

Each profile is a file in <config>/devices/. Besides the device settings it carries
the cameras, macros and saved positions of that machine ("bundle"): switching the
device stores the current ones into the old profile and brings back the new one's.
The active profile is also written to device.json, where the rest of Laserwerk reads it."""
from __future__ import annotations

import json
import os
import re
import time

from .device import DeviceProfile, default_path as active_path

BUNDLE_FILES = ("cameras.json", "macros.json", "positions.json", "rotary.json")


def config_dir() -> str:
    return os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")


def devices_dir() -> str:
    d = os.path.join(config_dir(), "devices")
    os.makedirs(d, exist_ok=True)
    return d


def _safe(name: str) -> str:
    return re.sub(r"[^\w\- äöüÄÖÜß.]", "_", name).strip() or "Gerät"


MAX_NAME = 64
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def check_name(name: str) -> str:
    """A device name must give a usable file name: not empty, at most MAX_NAME characters,
    not only dots ("..") and no reserved Windows name (CON, NUL, COM1 ...)."""
    n = (name or "").strip()
    if not n:
        raise ValueError("Der Gerätename ist leer.")
    if len(n) > MAX_NAME:
        raise ValueError(f"Der Gerätename ist zu lang ({len(n)} Zeichen, höchstens {MAX_NAME}).")
    if not n.strip(". "):
        raise ValueError(f"„{n}“ ist kein gültiger Gerätename.")
    if _safe(n).rstrip(". ").split(".")[0].lower() in _RESERVED:
        raise ValueError(f"„{n}“ ist unter Windows ein reservierter Name.")
    return n


def _index_path() -> str:
    return os.path.join(devices_dir(), "index.json")


def _index() -> dict:
    try:
        with open(_index_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_index(d: dict) -> None:
    with open(_index_path(), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def _path(name: str) -> str:
    return os.path.join(devices_dir(), _safe(name) + ".json")


def _read(name: str) -> dict:
    with open(_path(name), encoding="utf-8") as f:
        return json.load(f)


def _write(name: str, data: dict) -> None:
    with open(_path(name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def ensure() -> None:
    """First start: the existing device.json becomes the first profile."""
    if [n for n in os.listdir(devices_dir()) if n.endswith(".json") and n != "index.json"]:
        return
    p = DeviceProfile.load()
    _write(p.name, {"device": p.to_dict(), "bundle": _current_bundle()})
    _write_index({"default": p.name, "active": p.name})


def names() -> list[str]:
    ensure()
    out = []
    for n in sorted(os.listdir(devices_dir())):
        if n.endswith(".json") and n != "index.json":
            try:
                out.append(_read(n[:-5])["device"].get("name", n[:-5]))
            except (OSError, ValueError, KeyError):
                pass
    return out


def active() -> str | None:
    ensure()
    return _index().get("active")


def default() -> str | None:
    ensure()
    return _index().get("default")


def load(name: str) -> DeviceProfile:
    return DeviceProfile.from_dict(_read(name)["device"])


def save(p: DeviceProfile, bundle: dict | None = None) -> None:
    old = {}
    if os.path.exists(_path(p.name)):
        old = _read(p.name).get("bundle", {})
    _write(p.name, {"device": p.to_dict(), "bundle": bundle if bundle is not None else old})
    if _index().get("active") == p.name:
        p.save(active_path())


def create(p: DeviceProfile) -> DeviceProfile:
    p.name = check_name(p.name)
    from uuid import uuid4
    p.board_profile_id = uuid4().hex
    base, k = p.name, 2
    while os.path.exists(_path(p.name)):
        p.name = f"{base} ({k})"
        k += 1
    save(p, {})
    idx = _index()
    if not idx.get("default"):
        idx["default"] = p.name
        _write_index(idx)
    return p


def clash_note(requested: str, created: str) -> str:
    """Why a new device got another name than asked for (empty: it got the name). Names that
    differ only in characters a file name cannot hold ("A/B" and "A_B") share one file."""
    requested = (requested or "").strip()
    if not requested or requested == created:
        return ""
    other = ""
    for n in names():
        if n != created and _safe(n).lower() == _safe(requested).lower():
            other = n
            break
    if other and other != requested:
        return (f"„{requested}“ ergibt denselben Dateinamen wie das vorhandene Gerät „{other}“ "
                f"(Zeichen wie / \\ : * ? werden zu _). Das neue Gerät heißt „{created}“.")
    return f"Ein Gerät „{requested}“ gibt es schon. Das neue Gerät heißt „{created}“."


def remove(name: str) -> None:
    idx = _index()
    if idx.get("active") == name:
        raise ValueError("Das aktive Gerät kann nicht entfernt werden. Erst ein anderes wählen.")
    os.remove(_path(name))
    if idx.get("default") == name:
        idx["default"] = idx.get("active")
        _write_index(idx)


def duplicate(name: str) -> str:
    d = _read(name)
    p = DeviceProfile.from_dict(d["device"])
    # the active device: its current macros, cameras ... (the stored bundle is from the last switch)
    bundle = _current_bundle() if _index().get("active") == name else d.get("bundle", {})
    p.name = f"{name[:MAX_NAME - 6].rstrip()} Kopie"
    p = create(p)
    save(p, bundle)
    return p.name


def rename(old: str, new: str) -> None:
    new = check_name(new) if (new or "").strip() else ""
    same_file = _safe(new).lower() == _safe(old).lower()      # only upper/lower case changes
    if not new or new == old or (os.path.exists(_path(new)) and not same_file):
        raise ValueError("Diesen Namen gibt es schon oder er ist leer.")
    d = _read(old)
    d["device"]["name"] = new
    os.remove(_path(old))
    _write(new, d)
    idx = _index()
    for k in ("active", "default"):
        if idx.get(k) == old:
            idx[k] = new
    _write_index(idx)
    if idx.get("active") == new:
        DeviceProfile.from_dict(d["device"]).save(active_path())


def make_default(name: str) -> None:
    if name not in names():
        raise ValueError(f"Kein Gerät „{name}“")
    idx = _index()
    idx["default"] = name
    _write_index(idx)


def _current_bundle() -> dict:
    out = {}
    for f in BUNDLE_FILES:
        p = os.path.join(config_dir(), f)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                out[f] = fh.read()
    return out


def activate(name: str) -> DeviceProfile:
    """Switch the machine: current cameras/macros/positions go into the old profile,
    the new profile's come back; device.json becomes the new profile.
    Safe order: the new bundle is checked first, the running files are saved before
    anything is deleted (also when the old device is unknown), then written."""
    import time as _time
    idx = _index()
    old = idx.get("active")
    d = _read(name)
    bundle = d.get("bundle", {}) or {}
    if not isinstance(bundle, dict) or any(not isinstance(v, str) for v in bundle.values()):
        raise ValueError(f"Das Profil „{name}“ hat ein beschädigtes Bündel; nichts geändert.")
    prof = DeviceProfile.from_dict(d["device"])
    current = _current_bundle()
    if old and os.path.exists(_path(old)):
        od = _read(old)
        od["bundle"] = current
        od["device"] = DeviceProfile.load(active_path()).to_dict() | {"name": old}
        _write(old, od)
    elif current and old != name:
        # nobody owns the running files: keep them as a profile of their own instead of losing them
        keep = DeviceProfile.load(active_path()) if os.path.exists(active_path()) else DeviceProfile()
        keep.name = "Unbekannt " + _time.strftime("%Y-%m-%d %H-%M")
        keep = create(keep)
        save(keep, current)
    for f in BUNDLE_FILES:
        p = os.path.join(config_dir(), f)
        if f in bundle:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(bundle[f])
        elif os.path.exists(p) and old != name:
            os.remove(p)
    prof.save(active_path())
    idx = _index()
    idx["active"] = name
    _write_index(idx)
    return prof


def export(name: str, path: str) -> None:
    d = _read(name)
    if name == _index().get("active"):
        d["bundle"] = _current_bundle()
    d["format"] = "laserwerk-device"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def import_file(path: str, seen=None) -> str:
    """Import a device file. Checked first; an imported profile never brings an open
    interface or active rules for other devices along (switched off, the user turns them on).
    seen(profile) is called at the end: only this profile still knows what was replaced in it."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(f"Keine Gerätedatei: {e}") from None
    if not isinstance(d, dict):
        raise ValueError("Keine Gerätedatei (kein Objekt).")
    dev = d.get("device", d)
    bundle = d.get("bundle", {}) or {}
    if not isinstance(dev, dict) or not isinstance(bundle, dict) or \
            any(not isinstance(v, str) for v in bundle.values()):
        raise ValueError("Keine Gerätedatei (falscher Aufbau).")
    try:
        p = DeviceProfile.from_dict(dev)
    except Exception as e:     # noqa: BLE001
        raise ValueError(f"Keine Gerätedatei: {e}") from None
    ref = DeviceProfile()
    for k, v in vars(p).items():          # field types as in a fresh profile (no "abc" as width)
        r = getattr(ref, k, None)
        if r is None or v is None:
            continue
        if isinstance(r, bool):
            ok = isinstance(v, bool)
        elif isinstance(r, (int, float)):
            ok = isinstance(v, (int, float)) and not isinstance(v, bool)
        elif isinstance(r, (str, list, dict)):
            ok = isinstance(v, type(r))
        else:
            continue
        if not ok:
            raise ValueError(f"Keine Gerätedatei: Feld '{k}' hat den falschen Typ ({type(v).__name__}).")
    p.api_port_enabled = False
    for r in getattr(p, "aux_rules", []) or []:
        if isinstance(r, dict):
            r["enabled"] = False
        else:
            r.enabled = False
    p = create(p)
    save(p, {k: v for k, v in bundle.items() if k in BUNDLE_FILES})
    if seen is not None:
        seen(p)
    return p.name


# ---------------------------------------------------------------- Find My Laser
def guess_firmware(text: str) -> str:
    t = text.lower()
    if "grbl-m3" in t:
        return "grbl_m3"
    if "grbl-lpc" in t:
        return "grbl_lpc"
    if "fluidnc" in t:
        return "fluidnc"
    if "grblhal" in t or "[firmware:grblhal" in t:
        return "grblhal"
    if "marlin" in t:
        return "marlin"
    if "smoothie" in t:
        return "smoothie"
    if "grbl" in t or "[ver:" in t:

        m = re.search(r"grbl\s+v?(\d+)\.(\d+)([a-z]?)", t) or re.search(r"\[ver:(\d+)\.(\d+)([a-z]?)", t)
        if m:
            major, minor, letter = int(m.group(1)), int(m.group(2)), m.group(3)
            if (major, minor) < (1, 1) or ((major, minor) == (1, 1) and letter and letter < "f"):
                return "grbl_m3"
        return "grbl"
    return ""


# speeds of the serial link that laser controllers use, most common first (115200: GRBL standard;
# 230400: xTool D1/D1 Pro; 250000: Marlin; 921600 and 57600: some ESP32 and old boards)
PROBE_BAUDS = (115200, 230400, 250000, 921600, 57600, 38400)


def probe_bauds(transport_factory, port: str, bauds=None, first: int | None = None, wait: float = 2.5) -> dict | None:
    """probe() at several speeds: transport_factory(port, baud). The answer carries "baud". ``first`` (the
    speed of the current profile) is tried before the others."""
    order = [int(b) for b in (bauds or PROBE_BAUDS)]
    if first:
        order = [int(first)] + [b for b in order if b != int(first)]
    for n, baud in enumerate(order):
        r = probe(lambda p, b=baud: transport_factory(p, b), port, wait=wait if n == 0 else min(wait, 1.5))
        if r:
            r["baud"] = baud
            return r
    return None


_BUSY: set[str] = set()      # ports another program held at the last search


def why_refused(error) -> str:
    """Why a USB port could not be opened: "busy" (another program holds it), "rights" (Linux: the user may not use
    it), "gone" (no such port) or "" (something else). pyserial packs the reason of the system into its text, on
    Windows with the PermissionError in it, whose words follow the language of Windows."""
    text = str(error)
    if "could not open port" not in text and not isinstance(error, (PermissionError, FileNotFoundError)):
        return ""
    if "PermissionError(13" in text or "Access is denied" in text or "Errno 16" in text \
            or "exclusively lock" in text:
        return "busy"
    if isinstance(error, PermissionError) or "Errno 13" in text:
        return "rights"
    if isinstance(error, FileNotFoundError) or "FileNotFoundError(2" in text or "Errno 2]" in text:
        return "gone"
    return ""


def probe(transport_factory, port: str, wait: float = 2.5) -> dict | None:
    """Ask one port with $I, ? and M115 (read-only queries, nothing moves; M115 is the
    firmware report of Marlin and Smoothieware, GRBL answers it with an error). The caller
    asks the user before probing; transport_factory(port) gives an unopened transport."""
    got = []
    _BUSY.discard(port)
    try:
        t = transport_factory(port)
        t.open(lambda b: got.append(b))
    except Exception as e:  # noqa: BLE001
        if why_refused(e) == "busy":
            _BUSY.add(port)
        return None
    try:
        time.sleep(0.3)
        t.write(b"\r\n$I\r\n?")
        time.sleep(0.3)
        text = b"".join(got).decode("latin-1", "replace")
        if not ("Grbl" in text or "[VER" in text):
            t.write(b"M115\r\n")
        end = time.time() + wait
        while time.time() < end:
            text = b"".join(got).decode("latin-1", "replace")
            if ("ok" in text and ("[VER" in text or "Grbl" in text)) or "FIRMWARE_NAME" in text \
                    or "smoothie" in text.lower():
                break
            time.sleep(0.05)
        # GRBL family: also read the settings ($$, read-only) so the new profile starts with the
        # controller's own work area, speeds and S max
        settings = {}
        if guess_firmware(b"".join(got).decode("latin-1", "replace")) in GRBL_LIKE:
            mark = len(got)
            t.write(b"$$\r\n")
            end = time.time() + wait
            while time.time() < end:
                part = b"".join(got[mark:]).decode("latin-1", "replace")
                if "$" in part and "\nok" in part.replace("\r", ""):
                    break
                time.sleep(0.05)
            settings = parse_settings(b"".join(got[mark:]).decode("latin-1", "replace"))
    finally:
        try:
            t.close()
        except Exception:
            pass
    text = b"".join(got).decode("latin-1", "replace")
    fw = guess_firmware(text)
    if not fw:
        return None
    ver = next((l.strip() for l in text.splitlines() if "Grbl" in l or "[VER" in l or "FIRMWARE" in l), "")
    from .laser_models import suggestions
    found = {"port": port, "firmware": fw, "info": ver, "settings": settings}
    # The first line can be generic even when the subsequent build ID names a model.
    ids = [line for line in text.splitlines() if line.startswith(("[VER:", "FIRMWARE_NAME:", "Grbl"))]
    matches = suggestions(" ".join(ids))
    if matches:
        found["model_matches"] = matches
    return found


GRBL_LIKE = ("grbl", "grbl_m3", "grbl_lpc", "grblhal", "fluidnc")


def parse_settings(text: str) -> dict:
    """$N=value lines of a $$ answer as {N: float}; anything else is ignored."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"\s*\$(\d+)=([-+]?\d+(?:\.\d+)?)", line)
        if m:
            out[int(m.group(1))] = float(m.group(2))
    return out


def serial_ports() -> list[str]:
    try:
        from serial.tools import list_ports
        return [p.device for p in list_ports.comports()]
    except Exception:
        return []


def usb_serial_ports() -> list[str]:
    """Serial ports that sit on USB (they carry a vendor id); a built-in COM1 does not count."""
    try:
        from serial.tools import list_ports
        return [p.device for p in list_ports.comports() if getattr(p, "vid", None)]
    except Exception:
        return []


def none_found(plain_key: str) -> tuple[str, dict]:
    ""
    usb = usb_serial_ports()
    held = [p for p in usb if p in _BUSY]
    if held:
        return "connect.fail.busy", {"port": ", ".join(held)}
    return ("find.none.usb", {"port": ", ".join(usb)}) if usb else (plain_key, {})


def port_id(port: str) -> str:
    """What stays the same for one laser on a USB port: the serial number of its USB chip, else the socket
    ("" = unknown port, e.g. the simulator or the network)."""
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            if p.device == port:
                if p.serial_number:
                    return f"sn:{p.vid}:{p.pid}:{p.serial_number}"
                return f"loc:{p.location}" if p.location else ""
    except Exception:  # noqa: BLE001 - no pyserial / no access: no statement
        pass
    return ""
