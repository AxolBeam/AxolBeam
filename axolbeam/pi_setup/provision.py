"""After the first start of a freshly written card: find the Pi, install the AxolBeam service and the
camera streams over SSH (the key the card got), and pair this PC. Everything the window shows comes
through log(line).

Only files listed for distribution are sent to the Pi."""
from __future__ import annotations

import io
import os
import re
import socket
import subprocess
import tarfile
import time

from ..pi import DEFAULT_PORT

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REMOTE_DIR = "axolbeam-pi-setup"
CODE_RE = re.compile(r"(?:Pairing code|Kopplungscode):\s*(\d{6})")
CAM_RE = re.compile(r"^(?:CAMERA|KAMERA) (\d+) (.+)$", re.M)


PI_ASSETS = (
    "axolbeam/camera/endoscope_protocol.py",
    "install/pi/files/cam/head_camera.py",
    "install/pi/cameras.sh",
    "install/pi/files/99-axolbeam-laser.rules",
    "install/pi/files/cam/99-axolbeam-endoskop.rules",
    "install/pi/files/cam/endoskop_server.py",
    "install/pi/files/cam/axolbeam-cam.sudoers",
    "install/pi/files/cam/axolbeam-cam@.service",
    "install/pi/files/cam/axolbeam-endoskop.service",
    "install/pi/files/cam/axolbeam-snapshot.service",
    "install/pi/files/cam/libusb_package.py",
    "install/pi/files/cam/snapshot_full.py",
    "install/pi/files/axolbeam-pi",
    "install/pi/files/axolbeam-pi.env",
    "install/pi/files/axolbeam-pi.service",
    "install/pi/files/axolbeam-watchdog.conf",
    "install/pi/files/axolbeam-wifi-powersave.conf",
    "install/pi/install.sh",
    "install/pi/release_files.txt",
    "install/pi/uninstall.sh",
    "install/pi/update.sh",
)


def bundle_files(root: str = ROOT) -> list[str]:
    here = os.path.join(root, "install", "pi")
    with open(os.path.join(here, "release_files.txt"), encoding="utf-8") as f:
        files = [x.strip() for x in f if x.strip() and not x.strip().startswith("#")]
    if any(not re.fullmatch(r"axolbeam/(?:\w+/)*\w+\.py", name) for name in files):
        raise ValueError("Invalid service manifest")
    files.extend(PI_ASSETS)
    files.append("docs/RASPBERRY_PI.md")
    return files


def build_bundle(out_path: str, root: str = ROOT, endoskop: str | None = None) -> int:
    """tar.gz with Unix line ends for install/pi (bash needs LF). Returns the number of files."""
    files = bundle_files(root)
    with tarfile.open(out_path, "w:gz") as tar:
        def add(arc: str, data: bytes, mode: int = 0o644):
            ti = tarfile.TarInfo(arc)
            ti.size = len(data)
            ti.mode = mode
            ti.mtime = int(time.time())
            tar.addfile(ti, io.BytesIO(data))
        for rel in files:
            with open(os.path.join(root, rel), "rb") as f:
                data = f.read()
            if rel.startswith("install/pi/") and not rel.endswith(".ps1"):
                data = data.replace(b"\r\n", b"\n")
            add(rel, data, 0o755 if rel.endswith(".sh") else 0o644)
        if endoskop:
            with open(endoskop, "rb") as f:
                add("install/pi/files/cam/endoskop.py", f.read().replace(b"\r\n", b"\n"))
    return len(files) + (1 if endoskop else 0)


class Ssh:
    """ssh/scp of Windows (OpenSSH client) with the setup key and an own known_hosts file."""

    def __init__(self, host: str, user: str, key: str, known_hosts: str, runner=None):
        self.host, self.user, self.key, self.known = host, user, key, known_hosts
        self.runner = runner or self._run
        self.strict = False

    def _opts(self) -> list[str]:
        return ["-i", self.key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                "-o", "StrictHostKeyChecking=yes" if self.strict else "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={self.known}",
                "-o", "IdentitiesOnly=yes"]

    @staticmethod
    def _run(cmd: list[str], timeout: float) -> tuple[int, str]:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=flags,
                           stdin=subprocess.DEVNULL)
        out = (r.stdout or b"") + (r.stderr or b"")
        return r.returncode, out.decode("utf-8", "replace")

    def run(self, command: str, timeout: float = 600) -> tuple[int, str]:
        return self.runner(["ssh", *self._opts(), f"{self.user}@{self.host}", command], timeout)

    def put(self, local: str, remote: str, timeout: float = 300) -> tuple[int, str]:
        return self.runner(["scp", "-q", *self._opts(), local, f"{self.user}@{self.host}:{remote}"], timeout)


def forget_host(known_hosts: str, host: str) -> None:
    """A new card has a new host key: drop the old one of the same name."""
    try:
        with open(known_hosts, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return
    keep = [ln for ln in lines if ln.split(" ", 1)[0] not in (host, f"[{host}]:22")]
    with open(known_hosts, "w", encoding="utf-8") as f:
        f.writelines(keep)


def wait_for_pi(host: str, timeout: float = 900, log=None, stop=None, connect=None) -> str:
    """Address of the Pi once its SSH port answers (first start: 2-5 minutes, it reboots once)."""
    connect = connect or _port_open
    end = time.monotonic() + timeout
    said = 0.0
    while time.monotonic() < end:
        if stop is not None and stop.is_set():
            raise RuntimeError("abgebrochen")
        ip = connect(host)
        if ip:
            return ip
        if log is not None and time.monotonic() - said > 30:
            said = time.monotonic()
            log(f"Warte auf {host} …")
        time.sleep(3)
    raise TimeoutError(f"{host} meldet sich nicht. Läuft der Pi (grüne LED flackert)? Stimmen WLAN-Name "
                       "und -Passwort? Sonst im Router nach der Adresse sehen.")


def _port_open(host: str) -> str:
    try:
        infos = socket.getaddrinfo(host, 22, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return ""
    for *_x, addr in infos:
        try:
            with socket.create_connection(addr, timeout=3):
                return addr[0]
        except OSError:
            continue
    return ""


def parse_cameras(text: str, ip: str) -> list[dict]:
    return [{"port": int(p), "name": n.strip(), "url": f"http://{ip}:{p}/stream"} for p, n in CAM_RE.findall(text)]


def provision(host: str, user: str, key: str, known_hosts: str, log=print, stop=None, runner=None,
              connect=None, pair_fn=None, pc_name: str | None = None, endoskop: str | None = None,
              tmp_dir: str | None = None, wait_timeout: float = 900, setup_cameras: bool = True) -> dict:
    """The whole after-boot part. Returns {"ip", "host", "spec", "cameras": [...], "code"}."""
    ip = wait_for_pi(host, wait_timeout, log, stop, connect)
    log(f"Pi gefunden: {host} ({ip})")
    forget_host(known_hosts, host)
    ssh = Ssh(host, user, key, known_hosts, runner)
    for attempt in range(20):                      # sshd may come up before the key is in place
        rc, out = ssh.run("true", 30)
        if rc == 0:
            break
        time.sleep(6)
    else:
        raise RuntimeError("Anmelden am Pi geht nicht (SSH-Schlüssel abgelehnt): " + out.strip()[-200:])
    log("Angemeldet. Warte, bis der Pi mit dem ersten Start fertig ist …")
    ssh.run("sudo cloud-init status --wait >/dev/null 2>&1 || true", 1200)
    tmp_dir = tmp_dir or os.path.join(os.environ.get("TEMP", "."), "axolbeam-pi-setup")
    os.makedirs(tmp_dir, exist_ok=True)
    bundle = os.path.join(tmp_dir, "axolbeam-pi.tar.gz")
    endo = endoskop
    n = build_bundle(bundle, endoskop=endo or None)
    log(f"Übertrage AxolBeam ({n} Dateien) …")
    rc, out = ssh.put(bundle, "axolbeam-pi.tar.gz")
    if rc:
        raise RuntimeError("Kopieren zum Pi ging nicht: " + out.strip()[-300:])
    rc, out = ssh.run(f"set -e; rm -rf ~/{REMOTE_DIR}; mkdir ~/{REMOTE_DIR}; "
                      f"tar -xzf ~/axolbeam-pi.tar.gz -C ~/{REMOTE_DIR}", 120)
    if rc:
        raise RuntimeError("Entpacken auf dem Pi ging nicht: " + out.strip()[-300:])
    log("Installiere den AxolBeam-Dienst (Pakete laden, 2–5 Minuten) …")
    rc, out = ssh.run(f"sudo bash ~/{REMOTE_DIR}/install/pi/install.sh --yes 2>&1", 1800)
    if rc:
        raise RuntimeError("Installation auf dem Pi ging schief:\n" + out.strip()[-800:])
    m = CODE_RE.search(out)
    log("AxolBeam-Dienst läuft.")
    cams = []
    if setup_cameras:
        log("Richte die Kamera-Streams ein …")
        rc, cam_out = ssh.run(f"sudo bash ~/{REMOTE_DIR}/install/pi/cameras.sh 2>&1", 900)
        cams = parse_cameras(cam_out, ip) if rc == 0 else []
        if rc:
            log("Kameras: " + cam_out.strip()[-300:])
        for c in cams:
            log(f"Kamera {c['name']}: {c['url']}")
    if not m:
        rc, out = ssh.run("sudo axolbeam-pi pair 2>&1", 60)
        m = CODE_RE.search(out)
    if not m:
        raise RuntimeError("Kein Kopplungscode vom Pi bekommen: " + out.strip()[-300:])
    code = m.group(1)
    log("Kopple diesen PC mit dem Pi …")
    if pair_fn is None:
        from ..remote import pairing
        pair_fn = pairing.pair
    name = pc_name or os.environ.get("COMPUTERNAME", "AxolBeam-PC")
    pair_fn(host, DEFAULT_PORT, code, name)
    from ..remote.pairing import spec_of
    log("Gekoppelt.")
    return {"ip": ip, "host": host, "spec": spec_of(host, DEFAULT_PORT), "cameras": cams, "code": code}


def watch_controller(host, stop, report):
    """Observe the paired service only. Never open a serial port or request control."""
    from ..pi.client import PiClient, PiError
    from ..remote import pairing

    previous = None

    def publish(state):
        nonlocal previous
        if state != previous and not stop.is_set():
            previous = state
            report(state)

    while not stop.is_set():
        client = None
        try:
            entry = pairing.get(host, DEFAULT_PORT)
            if not entry or not entry.get("fingerprint"):
                publish("offline")
                return
            client = PiClient(host, DEFAULT_PORT, fingerprint=entry["fingerprint"], timeout=4, keepalive=False)
            client.connect()
            welcome = client.login(entry["client_id"], entry["token"], entry.get("name") or "AxolBeam-PC")
            if welcome.get("simulated") is not False:
                publish("unverified")
                return
            # A welcome can predate a cable change. Require a live status and
            # expire it if the service stops sending its twice-a-second updates.
            while not stop.is_set() and not client.closed.is_set():
                status = client.wait_event(lambda e: e.get("type") == "status", timeout=2.5)
                if client.closed.is_set():
                    break
                if status is None:
                    publish("waiting")
                    break
                fresh = time.monotonic() - status["_t"] < 2.5
                publish("online" if fresh and status.get("laser_ok") is True else "waiting")
                # Discard only consumed events, preserving newer disconnects.
                del client.events[:client.events.index(status) + 1]
            if client.closed.is_set():
                publish("offline")
        except (OSError, ValueError, KeyError, RuntimeError, PiError):
            publish("offline")
        finally:
            if client is not None:
                client.close()
        stop.wait(2)


def setup_camera_streams(host, user, key_dir, runner=None):
    """Configure camera streams independently of the laser connection."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host) or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", user):
        raise ValueError("Invalid host or user")
    ssh = Ssh(host, user, os.path.join(key_dir, "id_ed25519"), os.path.join(key_dir, "known_hosts"), runner)
    ssh.strict = True
    rc, out = ssh.run(f"sudo -n bash ~/{REMOTE_DIR}/install/pi/cameras.sh 2>&1", 900)
    return parse_cameras(out, host), bool(rc)
