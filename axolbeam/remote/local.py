"""Test mode (LASERWERK_SIM_VIA_PI=1): 'Simulator' connects through a Laserwerk-Pi service that
runs in this process on 127.0.0.1 with the same simulator. So the window's tests run a second time
over the network path (plan R2.3) without a Pi."""
from __future__ import annotations

import os
import tempfile

from . import pairing
from .driver import RemoteDriver

_CERT = None


def _cert():
    global _CERT
    if _CERT is None:
        from ..pi.auth import ensure_cert
        _CERT = tempfile.TemporaryDirectory(prefix="lwpi_cert_")
        ensure_cert(_CERT.name)
    return os.path.join(_CERT.name, "cert.pem"), os.path.join(_CERT.name, "key.pem")


def wanted() -> bool:
    return bool(os.environ.get("LASERWERK_SIM_VIA_PI"))


def start_local_pi(sim, name: str = "AxolBeam-Test") -> RemoteDriver:
    from ..pi.client import PiClient
    from ..pi.service import PiService
    cert, key = _cert()
    tmp = tempfile.TemporaryDirectory(prefix="lwpi_local_")
    svc = PiService(tmp.name, host="127.0.0.1", port=0, sim=sim, cert=cert, key=key, discovery_port=None)
    svc._lw_tmp = tmp
    port = svc.start_background()
    c = PiClient("127.0.0.1", port)
    try:
        c.connect()
        cred = c.pair(svc.open_pairing(), name)
    finally:
        c.close()
    pairing.save_entry("127.0.0.1", port, cred, name="Test-Pi")
    drv = RemoteDriver("127.0.0.1", port, cred["client_id"], cred["token"], cred["fingerprint"], name=name)
    drv._local_service = svc
    log = os.environ.get("LASERWERK_SIM_VIA_PI_LOG")
    if log:                                   # test proof that the window really went over the Pi
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{port}\n")
    return drv
