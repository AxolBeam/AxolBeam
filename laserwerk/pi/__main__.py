""
from __future__ import annotations

import argparse
import asyncio
import os
import signal
import sys

from . import DEFAULT_PORT, SERVICE_VERSION


def _default_data() -> str:
    return "/var/lib/laserwerk-pi" if os.name == "posix" else os.path.join(os.getcwd(), "laserwerk-pi-data")


def _travel(text: str) -> tuple[float, float]:
    a, _, b = text.lower().partition("x")
    return float(a), float(b)


def cmd_pair(argv) -> int:
    from .auth import PairingWindow
    ap = argparse.ArgumentParser(prog="python -m laserwerk.pi pair")
    ap.add_argument("--data", default=_default_data())
    ap.add_argument("--minutes", type=float, default=10)
    a = ap.parse_args(argv)
    code = PairingWindow(os.path.join(a.data, "pairing.json")).open(a.minutes)
    print(f"Kopplungscode: {code}  (gilt {a.minutes:g} Minuten, nach 3 Fehlversuchen verbraucht)", flush=True)
    return 0


def cmd_clients(argv) -> int:
    from .auth import ClientStore
    ap = argparse.ArgumentParser(prog="python -m laserwerk.pi clients")
    ap.add_argument("--data", default=_default_data())
    ap.add_argument("--clients", default=None)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--list", action="store_true")
    g.add_argument("--remove", metavar="NAME")
    g.add_argument("--clear", action="store_true")
    a = ap.parse_args(argv)
    store = ClientStore(a.clients or os.path.join(a.data, "clients.json"))
    if a.remove:
        print(f"{store.remove(a.remove)} Zugang/Zugänge entfernt")
    elif a.clear:
        store.clear()
        print("Alle Zugänge entfernt")
    else:
        for c in store.list():
            print(f"{c['id']}  {c['name']}  {c['created']}")
    return 0


def cmd_serve(argv) -> int:
    from .service import PiService
    ap = argparse.ArgumentParser(prog="python -m laserwerk.pi", description="AxolBeam-Pi Jobserver")
    ap.add_argument("--serial", default="sim", help="sim, tcp://host:port oder Port (/dev/laserwerk-grbl, COM7)")
    ap.add_argument("--data", default=_default_data())
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--cert")
    ap.add_argument("--key")
    ap.add_argument("--clients")
    ap.add_argument("--travel", type=_travel, help="Arbeitsbereich, z. B. 443x397 (sonst $130/$131)")
    ap.add_argument("--allow-m3", action="store_true", help="M3 mit S > 0 in Aufträgen erlauben")
    ap.add_argument("--keep", type=int, default=20, help="so viele Aufträge aufbewahren")
    ap.add_argument("--sim-scale", type=float, default=1.0, help="Simulator schneller als Echtzeit")
    ap.add_argument("--pair", action="store_true", help="beim Start ein Kopplungsfenster öffnen")
    ap.add_argument("--discovery-port", type=int, default=7421, help="UDP-Port für die Suche (-1 = aus)")
    ap.add_argument("--pause-on-loss", type=float, default=0.0,
                    help="Auftrag pausieren, wenn der Bediener so viele Sekunden weg ist (0 = aus)")
    a = ap.parse_args(argv)
    svc = PiService(a.data, serial=a.serial, host=a.host, port=a.port, sim_scale=a.sim_scale, travel=a.travel,
                    allow_m3=a.allow_m3, cert=a.cert, key=a.key, clients_file=a.clients, keep_jobs=a.keep,
                    baud=a.baud, discovery_port=None if a.discovery_port < 0 else a.discovery_port,
                    pause_on_loss=a.pause_on_loss)

    async def main():
        port = await svc.start()
        print(f"AxolBeam-Pi {SERVICE_VERSION} bereit auf Port {port} (Laser: {a.serial}, "
              f"GRBL {(svc.driver.version if svc.driver else None) or 'nicht verbunden'}, Bereich {svc.travel[0]:g} x {svc.travel[1]:g} mm)", flush=True)
        if svc.removed_uploads:
            print(f"Unvollständige Uploads gelöscht: {', '.join(svc.removed_uploads)}", flush=True)
        if svc.interrupted:
            print(f"Unterbrochene Aufträge: {', '.join(svc.interrupted)} (werden nicht von selbst fortgesetzt)",
                  flush=True)
        if a.pair:
            print(f"Kopplungscode: {svc.open_pairing()}", flush=True)
        loop = asyncio.get_running_loop()
        for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None)):
            if sig is not None:
                try:
                    loop.add_signal_handler(sig, svc._stopped.set)
                except (NotImplementedError, RuntimeError):
                    pass             # Windows: Ctrl-C ends asyncio.run with KeyboardInterrupt
        await svc._stopped.wait()
        await svc._shutdown()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "pair":
        return cmd_pair(argv[1:])
    if argv and argv[0] == "clients":
        return cmd_clients(argv[1:])
    if argv and argv[0] == "serve":
        argv = argv[1:]
    return cmd_serve(argv)


if __name__ == "__main__":
    sys.exit(main())
