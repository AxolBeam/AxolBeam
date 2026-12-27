"""Endoskop-Stream im Netz (Pi): Treiber endoskop.py, HTTP auf 0.0.0.0:8081 (/stream, /status)."""
import os
import sys
import threading
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import endoskop  # noqa: E402

threading.Thread(target=endoskop.cam.run, daemon=True).start()
port = int(os.environ.get("ENDOSKOP_PORT", "8081"))
print(f"Endoskop-Stream auf Port {port}", flush=True)
ThreadingHTTPServer(("0.0.0.0", port), endoskop.Handler).serve_forever()