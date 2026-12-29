"""Endoskop-Stream im Netz (Pi): Treiber endoskop.py, HTTP auf 0.0.0.0:8081 (/stream, /status)."""
import os
import signal
import sys
import threading
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import endoskop  # noqa: E402

port = int(os.environ.get("ENDOSKOP_PORT", "8081"))
print(f"Endoskop-Stream auf Port {port}", flush=True)
reader = threading.Thread(target=endoskop.cam.run, daemon=True)
stop = getattr(endoskop.cam, "stop", None)
with ThreadingHTTPServer(("0.0.0.0", port), endoskop.Handler) as server:
    server.timeout = 1
    if isinstance(stop, threading.Event):
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    reader.start()
    try:
        while reader.is_alive():
            server.handle_request()
        if not isinstance(stop, threading.Event) or not stop.is_set():
            raise SystemExit("Head camera reader stopped")
    finally:
        if isinstance(stop, threading.Event):
            stop.set()
            reader.join(4)
