"""Interface for other programs (stage 13.6): a text line protocol on TCP, only on
this computer (127.0.0.1), off by default.

    PING                -> OK PONG
    STATUS              -> OK <state> <file>
    LOAD <path>         -> OK / ERR <reason>       (opens or imports a file)
    START               -> OK started / ERR ...     (only after the user confirms in Laserwerk)

The handler runs the commands in the window's thread and answers."""
from __future__ import annotations

import re
import socketserver
import threading

# a browser can send a request to 127.0.0.1 from any web page: anything that looks like HTTP
# (request line or header) ends the connection before a single line is acted on
_HTTP = re.compile(r"^(GET|POST|PUT|DELETE|HEAD|OPTIONS|PATCH|CONNECT|TRACE)\s+\S+\s+HTTP/|^[A-Za-z-]+:\s", re.I)


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        for raw in self.rfile:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            if _HTTP.match(line):
                return
            cmd, _, arg = line.partition(" ")
            try:
                ans = self.server.dispatch(cmd.upper(), arg.strip())
            except Exception as e:      # never let a client stop the server
                ans = f"ERR {e}"
            self.wfile.write((ans + "\n").encode("utf-8"))
            self.wfile.flush()


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class ApiServer:
    def __init__(self, port: int, dispatch):
        """dispatch(cmd, arg) -> answer line; called from the server thread."""
        self.port = port
        self._srv = _Server(("127.0.0.1", port), _Handler)
        self._srv.dispatch = dispatch
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True, name="api")

    @property
    def address(self):
        return self._srv.server_address

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._srv.shutdown()
        self._srv.server_close()
