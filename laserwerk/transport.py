"""Byte transports between the driver and a GRBL device.

* SimTransport  - in-process GRBL simulator (no hardware, for tests)
* TcpTransport  - GRBL over network (also reaches the simulator's TCP mode)
* SerialTransport - COM port via pyserial (only imported when used)

All transports deliver received bytes to a callback from their own thread.
"""
from __future__ import annotations

import socket
import threading
from typing import Callable

OnBytes = Callable[[bytes], None]


class Transport:
    # called once from the reader thread when the link ends without close() (USB pulled, socket
    # closed by the other side); the driver sets it when it watches the link
    on_lost: Callable[[str], None] | None = None

    def _lost(self, why: str) -> None:
        fn = self.on_lost
        if fn is not None:
            try:
                fn(why)
            except Exception:  # noqa: BLE001
                pass

    def open(self, on_bytes: OnBytes) -> None:
        raise NotImplementedError

    def write(self, data: bytes) -> None:
        raise NotImplementedError

    def write_checked(self, data: bytes, still) -> bool:
        """Write only if still() is true at the moment the bytes really go out. A transport that waits for its own
        write lock asks AFTER it has it (SerialTransport). False: nothing was written."""
        if not still():
            return False
        self.write(data)
        return True

    def close(self) -> None:
        raise NotImplementedError

    def reset_controller(self) -> None:
        """Hardware reset if the transport supports it (ESP32: RTS pulse)."""


class SimTransport(Transport):
    def __init__(self, sim):
        self.sim = sim

    def open(self, on_bytes: OnBytes) -> None:
        self.sim.start()
        self.sim.attach(on_bytes)

    def write(self, data: bytes) -> None:
        self.sim.receive(data)

    def close(self) -> None:
        self.sim.attach(lambda b: None)
        self.sim.stop()


class TcpTransport(Transport):
    def __init__(self, host: str, port: int = 23, timeout: float = 3.0):
        self.host, self.port, self.timeout = host, port, timeout
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def open(self, on_bytes: OnBytes) -> None:
        self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self._sock.settimeout(0.2)
        self._stop.clear()

        def run():
            while not self._stop.is_set():
                try:
                    data = self._sock.recv(4096)
                except socket.timeout:
                    continue
                except OSError as e:
                    if not self._stop.is_set():
                        self._lost(f"Netzverbindung zur Steuerung getrennt ({e})")
                    break
                if not data:
                    if not self._stop.is_set():
                        self._lost("Netzverbindung zur Steuerung von der Gegenseite beendet")
                    break
                on_bytes(data)

        self._thread = threading.Thread(target=run, daemon=True, name="tcp-reader")
        self._thread.start()

    def write(self, data: bytes) -> None:
        self._sock.sendall(data)

    def close(self) -> None:
        self._stop.set()
        if self._sock:
            self._sock.close()
        if self._thread:
            self._thread.join(timeout=1)


class SerialTransport(Transport):
    ""

    def __init__(self, port: str, baud: int = 115200, dtr: bool = False, rts: bool = False):
        self.port, self.baud, self.dtr, self.rts = port, baud, dtr, rts
        self._ser = None
        self._wlock = threading.Lock()     # pyserial/Windows: two threads writing at once can stall a write
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def open(self, on_bytes: OnBytes) -> None:
        try:
            import serial  # pyserial
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Für den COM-Port wird das Paket pyserial gebraucht.") from e
        ser = serial.Serial()
        ser.port, ser.baudrate, ser.timeout = self.port, self.baud, 0.1
        ser.write_timeout = 3.0        # never block the program forever on a stalled USB-serial bridge
        ser.dtr, ser.rts = self.dtr, self.rts
        ser.open()
        self._ser = ser
        self._stop.clear()

        def run():
            while not self._stop.is_set():
                try:
                    data = ser.read(ser.in_waiting or 1)
                except Exception as e:  # noqa: BLE001 - USB pulled, controller reset with port loss
                    if not self._stop.is_set():
                        self._lost(f"USB-Verbindung verloren ({e})")
                    break
                if data:
                    on_bytes(data)

        self._thread = threading.Thread(target=run, daemon=True, name="serial-reader")
        self._thread.start()

    def write(self, data: bytes) -> None:
        with self._wlock:
            self._ser.write(data)

    def write_checked(self, data: bytes, still) -> bool:


        while not self._wlock.acquire(timeout=0.1):
            if not still():                 # also while it waits: a laser-off has a time and then becomes a reset
                return False
        try:
            if not still():
                return False
            self._ser.write(data)
            return True
        finally:
            self._wlock.release()

    def reset_controller(self) -> None:
        import time
        self._ser.rts = True
        time.sleep(0.2)
        self._ser.rts = False

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        if self._ser:
            try:
                self._ser.dtr = True
                self._ser.rts = True
            finally:
                self._ser.close()


class WebSocketTransport(Transport):
    """FluidNC and others over WebSocket (ws://host:81): text and binary frames
    both carry the controller's output; commands go out as text, realtime bytes from 0x80 on
    as a binary frame."""

    def __init__(self, url: str, timeout: float = 3.0):
        self.url, self.timeout = url, timeout
        self._ws = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def open(self, on_bytes: OnBytes) -> None:
        try:
            import websocket  # websocket-client
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Für WebSocket wird das Paket websocket-client gebraucht.") from e
        self._ws = websocket.create_connection(self.url, timeout=self.timeout)
        self._ws.settimeout(0.2)
        self._stop.clear()

        def run():
            while not self._stop.is_set():
                try:
                    data = self._ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                except Exception:
                    break
                if not data:
                    continue
                on_bytes(data.encode("utf-8", "replace") if isinstance(data, str) else bytes(data))

        self._thread = threading.Thread(target=run, daemon=True, name="ws-reader")
        self._thread.start()

    def write(self, data: bytes) -> None:
        if any(b >= 0x80 for b in data):
            # realtime bytes 0x80..0xFF (jog cancel 0x85, overrides 0x90..0x9D): as a text frame
            # they would go out as two UTF-8 bytes; a binary frame keeps the single byte
            self._ws.send_binary(bytes(data))
        else:
            self._ws.send(data.decode("ascii"))

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass


def open_transport(spec: str, sim=None, baud: int = 115200, dtr: bool = False) -> Transport:
    """'sim', 'tcp://host:port', 'ws://host:port/path' or 'COM7'."""
    if spec.startswith(("ws://", "wss://")):
        return WebSocketTransport(spec)
    if spec == "sim":
        from .grbl.sim import GrblSim
        return SimTransport(sim or GrblSim())
    if spec.startswith("tcp://"):
        host, _, port = spec[6:].partition(":")
        return TcpTransport(host, int(port or 23))
    return SerialTransport(spec, baud=int(baud), dtr=bool(dtr))
