"""Client for the Laserwerk-Pi (LWP/1), synchronous on the outside.

The connection runs in its own asyncio loop thread (one TLS stream, never touched from two
threads). Used by the tests now and by the RemoteDriver on the PC later (stage R2).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import ssl
import threading
import time
import zlib
from typing import Callable

from . import DEFAULT_PORT, PROTO
from .auth import Spake2, confirm_mac, login_mac, pair_token
from .frames import MAX_BIN, T_BIN, encode_bin, encode_json, read_frame, split_lines


class PiError(Exception):
    def __init__(self, text: str, data: dict | None = None):
        super().__init__(text)
        self.data = data or {}


class PiClient:
    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT, fingerprint: str | None = None,
                 timeout: float = 10.0, keepalive: bool = True, auto_keepalive: bool = True):
        # keepalive: this client sends signs of life, so the Pi's dead man stops its jog and Fire.
        # The Pi refuses jog and Fire from a client without. auto_keepalive: sent from here every
        # 200 ms; RemoteDriver sends them itself (tied to the window's heartbeat).
        self.keepalive = keepalive
        self.auto_keepalive = auto_keepalive
        self._keep_task = None
        self._bin: list[bytes] = []
        self.host, self.port, self.timeout = host, port, timeout
        self.fingerprint = fingerprint          # hex sha256 of the Pi's certificate (pinned after pairing)
        self.peer_fingerprint = ""
        self.welcome: dict = {}
        self.events: list[dict] = []
        self.listeners: list[Callable[[dict], None]] = []
        self.closed = threading.Event()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True, name="lwp-client")
        self._thread.start()
        self._reader = self._writer = None
        self._nonce = b""
        self._next = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._ev_cond = threading.Condition()
        self._read_task = None

    # ------------------------------------------------------------ plumbing
    def _run(self, coro, timeout: float | None = None):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout or self.timeout)

    async def _open(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE        # self-signed: the fingerprint is checked instead
        self._reader, self._writer = await asyncio.open_connection(self.host, self.port, ssl=ctx)
        der = self._writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        self.peer_fingerprint = hashlib.sha256(der).hexdigest()
        if self.fingerprint and self.fingerprint.lower() != self.peer_fingerprint:
            self._writer.close()
            raise PiError("Zertifikat des Pi passt nicht zur Kopplung (anderer Rechner oder Angriff)")
        kind, msg = await read_frame(self._reader)
        if kind == T_BIN or msg.get("type") != "challenge":
            raise PiError("Unerwartete Begrüßung vom Pi")
        if int(msg.get("proto", 0)) != PROTO:
            raise PiError(f"Protokollversion {msg.get('proto')} statt {PROTO}")
        self._nonce = bytes.fromhex(msg["nonce"])

    async def _first(self) -> dict:
        kind, msg = await read_frame(self._reader)
        return msg

    def connect(self) -> None:
        self._run(self._open())

    def _send_now(self, obj: dict) -> None:
        self._writer.write(encode_json(obj))

    def _after_login(self, welcome: dict) -> None:
        self.welcome = welcome
        self._read_task = asyncio.run_coroutine_threadsafe(self._read_loop(), self._loop)
        if self.keepalive and self.auto_keepalive:
            self._keep_task = asyncio.run_coroutine_threadsafe(self._keep_loop(), self._loop)

    async def _keep_loop(self):
        while not self.closed.is_set():
            await asyncio.sleep(0.2)
            if self._writer is None or self._writer.is_closing():
                return
            self._send_quiet({"type": "keepalive"})

    def pair(self, code: str, name: str = "PC") -> dict:
        """Pair with the 6-digit code. Returns client_id, token (hex) and fingerprint to keep."""
        fp = bytes.fromhex(self.peer_fingerprint)
        sp = Spake2("pc", str(code).strip())
        out = {}

        async def go():
            self._send_now({"type": "pair", "proto": PROTO, "name": name, "X": sp.msg, "keepalive": self.keepalive})
            msg = await self._first()
            if msg.get("type") != "pair_step":
                raise PiError(msg.get("reason", "Kopplung abgelehnt"), msg)
            try:
                key = sp.finish(str(msg.get("Y", "")), self._nonce, fp)
            except ValueError as e:
                raise PiError(str(e)) from None
            ok = hmac.compare_digest(str(msg.get("confirm", "")), confirm_mac(key, "pi"))
            # a wrong confirmation: wrong code or another computer in between. The Pi still gets
            # an answer (that does not fit), so it counts the try and names the reason.
            self._send_now({"type": "pair_confirm", "confirm": confirm_mac(key, "pc") if ok else "0"})
            msg = await self._first()
            if msg.get("type") != "paired":
                raise PiError(msg.get("reason", "Kopplung abgelehnt"), msg)
            if not ok:
                raise PiError("Kopplung abgelehnt: Bestätigung des Pi passt nicht")
            out["token"] = pair_token(key)
            welcome = await self._first()
            return msg, welcome
        paired, welcome = self._run(go())
        self.fingerprint = self.peer_fingerprint
        self._after_login(welcome)
        return {"client_id": paired["client_id"], "token": out["token"].hex(), "fingerprint": self.peer_fingerprint}

    def login(self, client_id: str, token: str | bytes, name: str = "PC") -> dict:
        tok = bytes.fromhex(token) if isinstance(token, str) else token

        async def go():
            self._send_now({"type": "hello", "proto": PROTO, "name": name, "client_id": client_id,
                            "keepalive": self.keepalive,
                            "mac": login_mac(tok, self._nonce, bytes.fromhex(self.peer_fingerprint))})
            msg = await self._first()
            if msg.get("type") != "welcome":
                raise PiError(msg.get("reason", "Anmeldung abgelehnt"), msg)
            return msg
        welcome = self._run(go())
        self._after_login(welcome)
        return welcome

    async def _read_loop(self):
        try:
            while True:
                kind, msg = await read_frame(self._reader)
                if kind == T_BIN:
                    self._bin.append(msg)
                    continue
                if msg.get("type") == "result" and msg.get("re") in self._waiting:
                    fut = self._waiting.pop(msg["re"])
                    if not fut.done():
                        fut.set_result(msg)
                    continue
                msg["_t"] = time.monotonic()
                with self._ev_cond:
                    self.events.append(msg)
                    self._ev_cond.notify_all()
                for fn in list(self.listeners):
                    try:
                        fn(msg)
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001
            pass
        finally:
            self.closed.set()               # first: who is told that a request failed asks at once why
            for fut in self._waiting.values():
                if not fut.done():
                    fut.set_exception(PiError("Verbindung zum Pi getrennt"))
            self._waiting.clear()
            with self._ev_cond:
                self._ev_cond.notify_all()

    # ------------------------------------------------------------ requests
    def request(self, type_: str, timeout: float | None = None, check: bool = True, **params) -> dict:
        return self.call(type_, params, timeout, check)

    def call(self, type_: str, params: dict, timeout: float | None = None, check: bool = True,
             gate=None) -> dict:
        """Request with its parameters as a dict (a parameter may be called 'timeout'). gate: called in the sending
        thread right before the write; when it raises, nothing goes out. A STOP counted before that keeps the
        request back, and one counted later is sent after it: all requests leave through this one thread."""
        async def go():
            if gate is not None:
                gate()
            self._next += 1
            rid = self._next
            fut = self._loop.create_future()
            self._waiting[rid] = fut
            self._send_now(dict(params, type=type_, id=rid))
            return await fut
        if self.closed.is_set():
            raise PiError("Verbindung zum Pi getrennt")
        try:
            res = self._run(go(), timeout)
        except RuntimeError:
            raise PiError("Verbindung zum Pi getrennt") from None
        if check and not res.get("ok"):
            raise PiError(res.get("error", "Fehler"), res)
        return res

    def notify(self, type_: str, **params) -> None:
        """A message without an answer (keepalive). Never blocks."""
        if self.closed.is_set() or self._loop.is_closed():
            return
        try:
            self._loop.call_soon_threadsafe(self._send_quiet, dict(params, type=type_))
        except RuntimeError:
            pass

    def _send_quiet(self, obj: dict) -> None:
        try:
            if self._writer is not None and not self._writer.is_closing():
                self._send_now(obj)
        except Exception:  # noqa: BLE001
            pass

    def fetch_job(self, job_id: str, timeout: float = 60.0) -> tuple[list[str], dict]:
        """The G-code of a stored job (checked against its sha256) and the answer (meta, state)."""
        async def clear():
            self._bin = []
        self._run(clear())
        r = self.request("job_fetch", timeout=timeout, job_id=job_id)
        data = zlib.decompress(b"".join(self._bin))
        self._bin = []
        if hashlib.sha256(data).hexdigest() != r["sha256"]:
            raise PiError("Auftrag kam beschädigt an (sha256)")
        return split_lines(data.decode("utf-8", "replace")), r

    def send_raw(self, data: bytes) -> None:
        """Bytes as they are (tests: broken frames)."""
        async def go():
            self._writer.write(data)
            await self._writer.drain()
        self._run(go())

    def send_binary(self, data: bytes) -> None:
        async def go():
            self._writer.write(encode_bin(data))
            await self._writer.drain()
        self._run(go())

    def upload_job(self, lines, name: str = "Auftrag", meta: dict | None = None, compression: str = "zlib",
                   sha256: str | None = None, commit: bool = True, timeout: float = 60.0) -> dict:
        """Upload, then job_commit. Returns the commit result (raises PiError when refused)."""
        content = ("\n".join(lines) + "\n").encode("utf-8")
        digest = sha256 or hashlib.sha256(content).hexdigest()
        body = zlib.compress(content, 6) if compression == "zlib" else content
        r = self.request("job_begin", name=name, lines=len(lines), size=len(content), sha256=digest,
                         compression=compression, meta=meta or {})
        for i in range(0, len(body), MAX_BIN):
            self.send_binary(body[i:i + MAX_BIN])
        if not commit:
            return r
        return self.request("job_commit", timeout=timeout)

    # ------------------------------------------------------------ events
    def wait_event(self, pred: Callable[[dict], bool], timeout: float = 10.0, start: int = 0) -> dict | None:
        end = time.monotonic() + timeout
        with self._ev_cond:
            while True:
                for e in self.events[start:]:
                    if pred(e):
                        return e
                left = end - time.monotonic()
                if left <= 0 or self.closed.is_set():
                    return None
                self._ev_cond.wait(min(left, 0.2))

    def close(self) -> None:
        if self._loop.is_closed():
            return

        async def go():
            if self._keep_task is not None:
                self._keep_task.cancel()
            if self._writer is not None:
                self._writer.close()
                try:
                    await asyncio.wait_for(self._writer.wait_closed(), 1)
                except Exception:  # noqa: BLE001
                    pass
        try:
            self._run(go(), 3)
        except Exception:  # noqa: BLE001
            pass
        if self._read_task is not None:
            try:
                self._read_task.result(2)
            except Exception:  # noqa: BLE001
                pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(2)
        try:
            self._loop.close()
        except Exception:  # noqa: BLE001
            pass
