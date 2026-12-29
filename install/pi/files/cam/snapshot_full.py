"""Camera helper of the Pi: a still picture in full resolution, and the picture settings of a camera.

1. One still picture in full resolution (e.g. 4K), while the stream runs in 1080p.

    GET http://<pi>:8090/snapshot4k          camera 1 (the overview camera)
    GET http://<pi>:8090/snapshot4k?cam=2    another camera

The stream (laserwerk-cam@N) is stopped for the moment, the camera switched to its largest MJPEG mode,
the picture settings of the stream (CTRLS of /etc/laserwerk-pi/cam-N.env) applied, a few frames
skipped (exposure settles), one frame taken, and the stream started again (about 3-5 s).

2. Exposure, gain, focus and white balance of the camera behind a stream port, for the sliders in AxolBeam.

    GET  http://<pi>:8090/controls?port=8080      what the camera offers and its values now
    POST http://127.0.0.1:8090/controls?port=8080 JSON {"exposure": 400, "gain": null}; null = automatic

Changing is only accepted from the Pi itself: AxolBeam asks the job server (laserwerk-pi, login with the pairing),
and that passes the wish on. Nobody else in the network can change the camera.

Only these four settings, only whole numbers, only inside the range the camera reports. They work at once in the
running stream and are kept in /var/lib/laserwerk-cam/cam-N.env (read by the stream service after its own settings),
so they also hold after a restart.

Runs as the user laserwerk, not as root. The only thing it may do as root is to stop and start the stream services
(laserwerk-cam.sudoers). Installed by install/pi/cameras.sh."""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ETC = "/etc/laserwerk-pi"
PORT = int(os.environ.get("SNAPSHOT_PORT", "8090"))
KEEP = os.environ.get("SNAPSHOT_KEEP", "/var/lib/laserwerk-cam")
LOCK = threading.Lock()
WAITING = threading.BoundedSemaphore(2)     # one picture at work, one waiting: more are refused
STREAM_REST = 2.0                           # seconds the stream runs at least between two pictures
_last_picture = -STREAM_REST


def camera_id(dev: str) -> str:
    """Distinguish a replacement camera on a reused /dev/v4l/by-path link."""
    try:
        result = subprocess.run(["udevadm", "info", "-q", "property", "-n", dev],
                                capture_output=True, text=True, timeout=4, check=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if not fields.get("ID_VENDOR_ID") or not fields.get("ID_MODEL_ID"):
        return ""
    identity = [fields.get(k, "") for k in ("ID_VENDOR_ID", "ID_MODEL_ID", "ID_SERIAL_SHORT",
                                            "ID_V4L_PRODUCT", "ID_USB_INTERFACE_NUM")]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def env_of(cam: int) -> dict:
    d = {}
    with open(os.path.join(ETC, f"cam-{cam}.env"), encoding="utf-8") as f:
        for line in f:
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                d[k] = v
    expected = d.get("CAMERA_ID")
    if not expected:
        d["CTRLS"] = ""
        return d
    if camera_id(d["DEVICE"]) != expected:
        raise LookupError("Camera changed. Check the camera assignment again.")
    try:                                     # set in AxolBeam, for exactly this camera
        with open(os.path.join(KEEP, f"cam-{cam}.env"), encoding="utf-8") as f:
            kept = f.read().splitlines()
        if f"# DEVICE={d.get('DEVICE')}" in kept and f"# CAMERA_ID={expected}" in kept:
            d["CTRLS"] = next((x[6:] for x in kept if x.startswith("CTRLS=")), d.get("CTRLS", ""))
    except OSError:
        pass
    return d


def largest_mjpeg(dev: str) -> tuple[int, int]:
    out = subprocess.run(["v4l2-ctl", "-d", dev, "--list-formats-ext"], capture_output=True, text=True).stdout
    fmt, best = None, (0, 0)
    for line in out.splitlines():
        m = re.search(r"'(\w+)'", line)
        if m and "[" in line:
            fmt = m.group(1)
            continue
        m = re.search(r"Size: Discrete (\d+)x(\d+)", line)
        if m and fmt == "MJPG":
            s = (int(m.group(1)), int(m.group(2)))
            if s[0] * s[1] > best[0] * best[1]:
                best = s
    return best


# ---------------------------------------------------------------- picture settings
# name for AxolBeam -> (V4L2 value, V4L2 switch, switch value automatic, switch value by hand); each with the
# names of newer and older kernels
SETTINGS = {
    "usb_brightness": (("brightness",), (), None, None),
    "usb_contrast": (("contrast",), (), None, None),
    "exposure": (("exposure_time_absolute", "exposure_absolute"), ("auto_exposure", "exposure_auto"), 3, 1),
    "gain": (("gain",), (), None, None),
    "focus": (("focus_absolute",), ("focus_automatic_continuous", "focus_auto"), 1, 0),
    "white_balance": (("white_balance_temperature",),
                      ("white_balance_automatic", "white_balance_temperature_auto"), 1, 0),
}


def parse_ctrls(text: str) -> dict:
    """v4l2-ctl --list-ctrls -> {name: {"min", "max", "step", "default", "value"}}"""
    out = {}
    for line in text.splitlines():
        m = re.match(r"\s*(\w+)\s+0x[0-9a-f]+\s+\(\w+\)\s*:\s*(.*)", line)
        if m and not any(flag in line for flag in ("read-only", "disabled")):
            out[m.group(1)] = {k: int(v) for k, v in re.findall(r"(\w+)=(-?\d+)", m.group(2))}
    return out


def _first(have: dict, names) -> str | None:
    return next((n for n in names if n in have), None)


def offered(have: dict) -> dict:
    """What AxolBeam may set on this camera, with range, value and whether it is automatic now."""
    out = {}
    for key, (values, switches, _auto, hand) in SETTINGS.items():
        name, sw = _first(have, values), _first(have, switches)
        if name is None or "min" not in have[name] or "max" not in have[name]:
            continue
        c = have[name]
        out[key] = {"min": c["min"], "max": c["max"], "step": max(1, c.get("step", 1)),
                    "default": c.get("default", c["min"]), "value": c.get("value", c["min"]),
                    "can_auto": sw is not None, "auto": sw is not None and have[sw].get("value") != hand}
    return out


def to_ctrls(have: dict, wish: dict) -> dict:
    """The V4L2 settings for a wish of AxolBeam; ValueError for anything that is not one of ours."""
    out, can = {}, offered(have)
    if not isinstance(wish, dict):
        raise ValueError("No settings supplied")
    for key, v in wish.items():
        if key not in can:
            raise ValueError(f"Setting unavailable for this camera: {str(key)[:40]}")
        values, switches, auto, hand = SETTINGS[key]
        name, sw = _first(have, values), _first(have, switches)
        if v is None:
            if sw is not None:
                out[sw] = auto
            else:
                out[name] = can[key]["default"]
            continue
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"{key}: expected an integer")
        if sw is not None:
            out[sw] = hand                    # first the switch: the value is locked while it is automatic
        c = can[key]
        v = c["min"] + round((v - c["min"]) / c["step"]) * c["step"]
        out[name] = max(c["min"], min(c["max"], v))
    return out


def merged(old: str, new: dict) -> str:
    """CTRLS with the new values; the order stays (switches before their values), others are kept."""
    d = {}
    for part in old.split(","):
        k, sep, v = part.partition("=")
        if sep:
            d[k.strip()] = v.strip()
    for k in new:
        d.pop(k, None)
    d.update({k: str(v) for k, v in new.items()})
    for values, switches, auto, _hand in SETTINGS.values():        # automatic: the old value by hand goes
        if any(k in d and str(auto) == d[k] for k in switches):
            for k in values:
                d.pop(k, None)
    return ",".join(f"{k}={v}" for k, v in d.items())


def cam_of_port(port: int) -> int:
    for path in sorted(glob.glob(os.path.join(ETC, "cam-*.env"))):
        m = re.search(r"cam-(\d+)\.env$", path)
        if m:
            with open(path, encoding="utf-8") as f:
                if any(line.strip() == f"PORT={port}" for line in f):
                    return int(m.group(1))
    raise LookupError("No adjustable camera on this port")


def read_ctrls(dev: str) -> dict:
    r = subprocess.run(["v4l2-ctl", "-d", dev, "--list-ctrls"], capture_output=True, text=True, timeout=10)
    return parse_ctrls(r.stdout)


def save_ctrls(cam: int, dev: str, identity: str, ctrls: str) -> None:
    path = os.path.join(KEEP, f"cam-{cam}.env")
    tmp = path + ".neu"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(f"# DEVICE={dev}\n# CAMERA_ID={identity}\nCTRLS={ctrls}\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def change(cam: int, wish: dict) -> dict:
    with LOCK:                               # not in the middle of a full picture
        e = env_of(cam)
        new = to_ctrls(read_ctrls(e["DEVICE"]), wish)
        if new:
            subprocess.run(["v4l2-ctl", "-d", e["DEVICE"], "-c", ",".join(f"{k}={v}" for k, v in new.items())],
                           check=True, capture_output=True, timeout=10)
            if e.get("CAMERA_ID"):
                save_ctrls(cam, e["DEVICE"], e["CAMERA_ID"], merged(e.get("CTRLS", ""), new))
        return offered(read_ctrls(e["DEVICE"]))


def stream(what: str, cam: int) -> None:
    cmd = ["/usr/bin/systemctl", what, f"laserwerk-cam@{int(cam)}.service"]
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        cmd = ["sudo", "-n", *cmd]
    subprocess.run(cmd, check=False, timeout=30)


class Busy(Exception):
    pass


def picture(cam: int) -> bytes:
    """grab(), but not endlessly one after the other: whoever asks again and again must not switch the stream off."""
    global _last_picture
    if not WAITING.acquire(blocking=False):
        raise Busy("Es wird gerade ein Bild aufgenommen")
    try:
        with LOCK:
            time.sleep(max(0.0, _last_picture + STREAM_REST - time.monotonic()))
            try:
                return grab(cam)
            finally:
                _last_picture = time.monotonic()
    finally:
        WAITING.release()


def grab(cam: int) -> bytes:
    e = env_of(cam)
    dev = e["DEVICE"]
    w, h = largest_mjpeg(dev)
    if not w:
        raise RuntimeError("Camera does not support MJPEG")
    stream("stop", cam)
    try:
        if e.get("CTRLS"):
            subprocess.run(["v4l2-ctl", "-d", dev, "-c", e["CTRLS"]], check=False)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "f.jpg")
            subprocess.run(["v4l2-ctl", "-d", dev, f"--set-fmt-video=width={w},height={h},pixelformat=MJPG",
                            "--stream-mmap", "--stream-skip=6", "--stream-count=1", f"--stream-to={path}"],
                           check=True, capture_output=True, timeout=30)
            with open(path, "rb") as f:
                data = f.read()
    finally:
        stream("start", cam)
    i = data.find(b"\xff\xd8")
    j = data.rfind(b"\xff\xd9")
    if i < 0 or j < 0:
        raise RuntimeError("Camera returned no JPEG")
    return data[i:j + 2]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _controls(self, u, wish=None) -> None:
        try:
            cam = cam_of_port(int(parse_qs(u.query).get("port", ["8080"])[0]))
            if wish is None:
                with LOCK:
                    env = env_of(cam)
                    out = offered(read_ctrls(env["DEVICE"]))
                    saved = {part.partition("=")[0].strip() for part in env.get("CTRLS", "").split(",")}
                    for key, info in out.items():
                        names, switches, _, _ = SETTINGS[key]
                        info["fresh"] = saved.isdisjoint(names + switches)
            else:
                out = change(cam, wish)
            identity = env.get("CAMERA_ID") if wish is None else env_of(cam).get("CAMERA_ID")
            for info in out.values():
                info["camera_id"] = identity
            self._json(200, {"controls": out})
        except LookupError as ex:
            self._json(404, {"error": str(ex)})
        except ValueError as ex:
            self._json(400, {"error": str(ex)})
        except Exception as ex:  # noqa: BLE001
            self._json(500, {"error": str(ex)})

    def do_POST(self):
        u = urlparse(self.path)
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self._json(403, {"error": "Use AxolBeam with a paired Raspberry Pi to change settings"})
            return
        size = int(self.headers.get("Content-Length") or 0)
        # JSON only: a web page of somebody else cannot send that here without asking first
        if u.path != "/controls" or not 0 < size <= 2000 \
                or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            self.send_error(400)
            return
        try:
            wish = json.loads(self.rfile.read(size))
        except ValueError:
            self.send_error(400)
            return
        self._controls(u, wish)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/controls":
            self._controls(u)
            return
        if u.path not in ("/snapshot4k", "/snapshot_full"):
            self.send_error(404)
            return
        try:
            cam = int(parse_qs(u.query).get("cam", ["1"])[0])
            jpg = picture(cam)
        except Exception as ex:  # noqa: BLE001
            msg = str(ex).encode("utf-8")
            self.send_response(503 if isinstance(ex, Busy) else 500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(jpg)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(jpg)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--identify"]:
        print(camera_id(sys.argv[2]))
        sys.exit(0)
    if sys.argv[1:2] == ["--restore"]:
        time.sleep(2)
        settings = env_of(int(sys.argv[2]))
        if settings.get("CTRLS"):
            subprocess.run(["v4l2-ctl", "-d", settings["DEVICE"], "-c", settings["CTRLS"]], check=True)
        sys.exit(0)
    print(f"Full-resolution snapshot on port {PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
