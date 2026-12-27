"""Pairing data of the PC (plan 2.4): <config>/pi.json with host, port, certificate fingerprint,
client id and token per Laserwerk-Pi. <config> is LASERWERK_CONFIG or ~/.laserwerk.
Discovery: UDP "LWPI?" to port 7421, the Pi answers with name, port and fingerprint."""
from __future__ import annotations

import json
import os
import socket
import time

from ..pi import DEFAULT_PORT

DISCOVERY_PORT = 7421


def config_dir() -> str:
    return os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")


def pi_file() -> str:
    return os.path.join(config_dir(), "pi.json")


def parse_spec(spec: str) -> tuple[str, int]:
    """'lwpi://host:port' or 'host[:port]' -> (host, port)."""
    s = spec[7:] if spec.startswith("lwpi://") else spec
    s = s.strip().rstrip("/")
    if s.startswith("["):                       # [IPv6]:port
        host, _, rest = s[1:].partition("]")
        return host, int(rest.lstrip(":") or DEFAULT_PORT)
    host, _, port = s.partition(":")
    if not host:
        raise ValueError("Keine Adresse des AxolBeam-Pi angegeben")
    return host, int(port or DEFAULT_PORT)


def spec_of(host: str, port: int) -> str:
    return f"lwpi://{host}:{int(port)}"


def load_all() -> dict:
    try:
        with open(pi_file(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _remote_fingerprint(host: str, port: int, timeout: float = 2.0) -> str | None:
    """SHA-256 of the TLS certificate the Pi shows at host:port (no login, nothing is sent)."""
    import hashlib
    import socket
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, int(port)), timeout=timeout) as raw:
        with ctx.wrap_socket(raw, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
    return hashlib.sha256(der).hexdigest() if der else None


def _addrs(host: str) -> set[str]:
    import socket
    try:
        return {ai[4][0].split("%")[0] for ai in socket.getaddrinfo(host, None)}
    except OSError:
        return set()


def get_by_fingerprint(fp: str) -> dict | None:
    """The pairing of the Pi with this certificate fingerprint: the Pi's own unique id, the same after a restart
    or a new IP address."""
    if not fp:
        return None
    for v in load_all().values():
        if isinstance(v, dict) and v.get("fingerprint") == fp:
            return v
    return None


def get(host: str, port: int) -> dict | None:
    """The pairing for host:port. The same Pi may be reached by name (laserwerk-pi.local) or by its address
    (as returned by discovery): then the entry of the same port whose name resolves to the same
    address counts too."""
    d = load_all()
    e = d.get(f"{host}:{int(port)}")
    if e or not d:
        return e
    try:                                         # who answers there? its certificate names the Pi uniquely
        fp = _remote_fingerprint(host, port)
    except Exception:  # noqa: BLE001
        fp = None
    if fp:
        return get_by_fingerprint(fp)
    same_port = [v for v in d.values() if isinstance(v, dict) and int(v.get("port", 0)) == int(port)]
    if not same_port:
        return None
    want = _addrs(host) | {host}
    for v in same_port:
        h = str(v.get("host", ""))
        if h.lower().removesuffix(".local") == host.lower().removesuffix(".local") or (_addrs(h) & want):
            return v
    return None


def save_entry(host: str, port: int, cred: dict, name: str = "") -> dict:
    d = load_all()
    entry = {"host": host, "port": int(port), "fingerprint": cred["fingerprint"], "client_id": cred["client_id"],
             "token": cred["token"], "name": name or cred.get("name", ""),
             "paired": time.strftime("%Y-%m-%d %H:%M:%S")}
    d[f"{host}:{int(port)}"] = entry
    os.makedirs(config_dir(), exist_ok=True)
    tmp = pi_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, pi_file())
    try:
        os.chmod(pi_file(), 0o600)
    except OSError:
        pass
    return entry


def remove(host: str, port: int) -> bool:
    d = load_all()
    if d.pop(f"{host}:{int(port)}", None) is None:
        return False
    with open(pi_file(), "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    return True


def pair(host: str, port: int, code: str, name: str = "AxolBeam-PC", timeout: float = 10.0) -> dict:
    """Pair with the 6-digit code shown by the Pi; the result is kept in pi.json."""
    from ..pi.client import PiClient
    c = PiClient(host, port, timeout=timeout)
    try:
        c.connect()
        cred = c.pair(str(code).strip(), name)
    finally:
        c.close()
    return save_entry(host, port, cred, name=c.welcome.get("name", "") if c.welcome else "")


def display_name(name: str) -> str:
    """Brand the two default names only. Never use this label for addressing or pairing."""
    if name.lower().rstrip(".").removesuffix(".local") in ("laserwerk-pi", "axolbeam-pi"):
        return "AxolBeam-Pi"
    return name


def discover(timeout: float = 1.0, targets: list[tuple[str, int]] | None = None) -> list[dict]:
    """Ask for Laserwerk-Pis. Default: broadcast in the home network; tests give 127.0.0.1."""
    targets = targets or [("255.255.255.255", DISCOVERY_PORT), ("axolbeam-pi.local", DISCOVERY_PORT),
                          ("laserwerk-pi.local", DISCOVERY_PORT)]
    found: dict[str, dict] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.2)
        for t in targets:
            try:
                s.sendto(b"LWPI?", t)
            except OSError:
                continue
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, addr = s.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                info = json.loads(data.decode())
            except ValueError:
                continue
            if info.get("service") != "laserwerk-pi":
                continue
            info["host"] = addr[0]
            found[f"{addr[0]}:{info.get('port')}"] = info
    return list(found.values())
