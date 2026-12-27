"""The Laserwerk-Pi service (plan 2.2 - 2.6, 4.1): asyncio for the network, the unchanged
GrblDriver with its own threads for GRBL. The bridge is loop.call_soon_threadsafe.

Session flow: TLS -> server sends 'challenge' (nonce) -> client answers with 'hello'
(login with token) or 'pair' (6-digit code) -> 'welcome'. Before that nothing else is
answered. Requests carry 'id', answers 'type': 'result', 're': id, 'ok'.

Stop, pause and resume go past every queue: they write the realtime bytes straight to the
controller, from every logged-in client (also one that only watches).

Guards (plan 4.2, 4.3): dead man for jogs and Fire of a client that sends keepalives (500 ms),
optional feed hold when the operator is gone for N s, send stall (5 s) -> feed hold, laser silent
for 3 s -> job aborted and the port is opened again every 2 s (never resumed), systemd watchdog
over NOTIFY_SOCKET, discovery answer on UDP 7421.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import dataclasses
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import socket
import ssl
import sys
import threading
import time
import zlib
from collections import deque

from . import DEFAULT_PORT, PROTO, SERVICE_VERSION
from .auth import (ClientStore, PairingWindow, Spake2, confirm_mac, ensure_cert, fingerprint_file,  # noqa: F401
                   login_mac, pair_token)
from .frames import MAX_BIN, T_BIN, FrameError, encode_bin, encode_json, read_frame, split_lines  # noqa: F401
from .store import RUNNING, JobStore, StoreError
from ..core.jobcheck import CheckLimits, check_job
from ..grbl.driver import GrblDriver, GrblError, NoAnswer
from ..grbl.firmware import same_settings
from ..grbl.off_watch import may_burn
from ..grbl.protocol import Kind, Response, clean_gcode_line
from ..transport import open_transport

# realtime bytes a client may send (plan 2.3): ? ! ~ Ctrl-X, jog cancel, overrides
RT_ALLOWED = {0x3F, 0x21, 0x7E, 0x18, 0x85} | set(range(0x90, 0x9E))
RT_FOR_VIEWERS = {0x3F, 0x21, 0x18, 0x85}     # status, hold, stop, jog cancel (go on: operator only)
RT_STOPS = {0x21, 0x18, 0x85}
PAGE_BYTES = 40000     # replies stay well below the 64 KB frame limit
MAX_META = 4096        # free metadata of a job (bytes as JSON)
CONSOLE_LINES = 5000
TICK = 0.25            # status and progress at most 4 per second
IDLE_STATUS = 0.5      # also when nothing changes: 2 status per second (the PC sees the link)
RESERVE_SECONDS = 60   # operator role stays reserved for the same client after a drop
JOB_ACTIVE = ("lädt", "geprüft", "läuft", "pausiert", "stoppt")
DEADMAN = 0.5          # s without a sign of life from the operator: jog cancel / laser off
LASER_SILENT = 3.0     # s without a status report from GRBL: connection to the laser lost
STALL = 5.0            # s without a sent line while lines are open and the buffer is free
RECONNECT_EVERY = 2.0  # s between tries to open the laser port again
DISCOVERY_PORT = 7421
_MS = re.compile(r"([MS])([-+]?\d*\.?\d+)")


def _fire_after(t: str, fire: dict) -> dict:
    """Beam state after the cleaned console line t: M3/M4 with S > 0 is on."""
    f = {"mode": fire["mode"], "s": fire["s"]}
    for w, v in _MS.findall(t):
        if w == "M":
            m = int(float(v))
            if m in (3, 4, 5):
                f["mode"] = m
        else:
            f["s"] = float(v)
    f["on"] = f["mode"] in (3, 4) and f["s"] > 0
    return f

# requests that need the operator role
CONTROL = {"send", "command", "settings", "home", "unlock", "jog", "jog_to", "wait_idle",
           "write_settings", "set_override", "job_begin", "job_commit", "job_start", "job_delete",
           "set_options", "job_resolve", "resume"}
# requests a watching client may send
VIEW = {"warning_seen", "take_control", "release_control", "stop", "pause", "realtime", "jog_cancel",
        "query_status", "keepalive", "resync", "jobs_list", "ping", "sent_log", "job_fetch", "camera_set"}
# run one after the other in the session's queue (blocking driver calls)
QUEUED = {"send", "command", "settings", "home", "unlock", "jog", "jog_to", "wait_idle", "write_settings",
          "job_start"}
# of these, what moves the head, switches the beam or writes to the controller: not carried out when a STOP came after its arrival
ORDERS = {"send", "command", "home", "jog", "jog_to", "job_start", "write_settings"}
NOT_HALTED = "Der Laser hat das Abschalten nicht bestätigt. Bitte den Not-Aus am Laser drücken."
ENDING = "AxolBeam-Pi wird gerade beendet."
STOPPED = "Vorher gestoppt, nicht ausgeführt."
STOPPED_JOB = "Der Auftrag wurde gestoppt und läuft nicht wieder an. Bitte neu starten."
RESET_ANSWER = 2.0     # s for the controller's answer to the reset of a STOP, then the reset goes out again


def _beam_off(line: str) -> bool:
    """A line that can only switch the beam off (M5, S0): it may also go out after a STOP."""
    words = re.sub(r"\s+", "", clean_gcode_line(line)).upper()
    return re.fullmatch(r"(M0?5(S0+(\.0*)?)?|S0+(\.0*)?(M0?5)?)", words) is not None


def _zones(raw) -> list:
    """No-go zones as a PC sends them: [name, x0, y0, x1, y1, may pass]. Anything else refuses the order."""
    if not raw:
        return []
    out = [[str(z[0]), *(float(v) for v in z[1:5]), bool(z[5])] for z in raw]
    if not all(math.isfinite(v) for z in out for v in z[1:5]):
        raise ValueError("Sperrzonen unlesbar, nicht gefahren")
    return out


CAMERA_PORT = 8090      # camera helper of the Pi (install/pi/files/cam/snapshot_full.py)


def _camera_set(port: int, wish: dict) -> dict:
    import urllib.error
    import urllib.request
    req = urllib.request.Request(f"http://127.0.0.1:{CAMERA_PORT}/controls?port={port}", data=json.dumps(wish).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return {"controls": json.loads(r.read())["controls"]}
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read())["error"]
        except Exception:  # noqa: BLE001
            why = str(e)
        raise ValueError(why) from None
    except OSError as e:
        raise ValueError(f"Kameradienst am Raspberry antwortet nicht: {e}") from None


def _status_dict(st) -> dict:
    return dataclasses.asdict(st) if st is not None else {}


def response_dict(r: Response) -> dict:
    return {"kind": r.kind.value, "raw": r.raw, "code": r.code, "text": r.text,
            "lines": [x.raw for x in getattr(r, "lines", []) or []]}


def job_dict(job) -> dict:
    d = dataclasses.asdict(job)
    d["errors"] = [list(e) for e in job.errors]
    return d


class Session:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.name = ""
        self.client_id = ""
        self.authed = False
        self.queue: asyncio.Queue = asyncio.Queue()
        self.upload = None
        self.upload_meta: dict = {}
        self.closed = False
        self.last_seen = time.monotonic()
        self.keepalive = False          # the client sends keepalives: dead man applies to its jogs and Fire

    def send(self, obj: dict) -> None:
        if self.closed:
            return
        try:
            try:
                data = encode_json(obj)
            except FrameError:
                if obj.get("type") != "result":
                    return                        # an event that big is dropped, the session stays
                data = encode_json({"type": "result", "re": obj.get("re"), "ok": False,
                                    "error": "Antwort zu groß (über 64 KB), bitte seitenweise abfragen"})
            self.writer.write(data)
            # a client that does not read any more must not fill the Pi's memory
            if self.writer.transport.get_write_buffer_size() > 8 * 1024 * 1024:
                self.close()
        except Exception:  # noqa: BLE001
            self.close()

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            try:
                self.writer.close()
            except Exception:  # noqa: BLE001
                pass


class PiService:
    def __init__(self, data_dir: str, serial: str = "sim", host: str = "0.0.0.0", port: int = DEFAULT_PORT,
                 sim_scale: float = 1.0, travel: tuple[float, float] | None = None, allow_m3: bool = False,
                 cert: str | None = None, key: str | None = None, clients_file: str | None = None,
                 keep_jobs: int = 20, poll_hz: float = 5.0, sim=None, baud: int = 115200,
                 discovery_port: int | None = None, pause_on_loss: float = 0.0, notify_socket: str | None = None):
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.serial, self.host, self.port = serial, host, port
        self.sim_scale, self.sim, self.baud = sim_scale, sim, baud
        self.travel_cfg = travel
        self.allow_m3 = allow_m3
        self.poll_hz = poll_hz
        if cert and key:
            self.certfile, self.keyfile = cert, key
        else:
            self.certfile, self.keyfile = ensure_cert(os.path.join(self.data_dir, "tls"))
        self.fingerprint = fingerprint_file(self.certfile)
        self.clients = ClientStore(clients_file or os.path.join(self.data_dir, "clients.json"))
        self.pairing = PairingWindow(os.path.join(self.data_dir, "pairing.json"))
        self.store = JobStore(self.data_dir, keep=keep_jobs)
        self.removed_uploads = self.store.cleanup_incomplete()
        self.interrupted = self.store.mark_interrupted()
        self.driver: GrblDriver | None = None
        self.travel: tuple[float, float] = travel or (443.0, 397.0)
        self.s_max = 1000.0
        self.sessions: set[Session] = set()
        self.controller: Session | None = None
        self.reserved: tuple[str, float] | None = None       # (client id, until monotonic)
        self.console: deque = deque(maxlen=CONSOLE_LINES)
        self.line_seq = 0
        # new at every start: a PC that stays connected across a service restart sees the change
        # (console numbers start again at 1, the machine must be homed again)
        self.instance = secrets.token_hex(8)
        self.job: dict | None = None                         # current job: id, state, meta
        self.job_result = None
        # every STOP counts here (also without a laser): a job uploaded or checked before it never starts
        self._stops = 0
        self._job_lock = threading.Lock()                    # job state: STOP (loop) against start (worker)
        self._progress_dirty = False
        self._progress_snap = None
        self._status_dirty = False
        self._last_status_sent = 0.0
        self._wco = (0.0, 0.0, 0.0)
        self.loop: asyncio.AbstractEventLoop | None = None
        self._server = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stopped: asyncio.Event | None = None
        self.start_error: BaseException | None = None
        self.discovery_port = discovery_port
        self.pause_on_loss = float(pause_on_loss)
        self.notify_socket = notify_socket if notify_socket is not None else os.environ.get("NOTIFY_SOCKET")
        self._operator_seen = time.monotonic()
        self._fire = {"mode": 5, "s": 0.0, "on": False}
        self._jog_armed_at: float | None = None
        self._stall = (-1, time.monotonic(), False)
        self._laser_seen = (-1, time.monotonic())
        self._lost = False
        self._driver_gen = 0
        self.paused_by_loss = False
        self.guard_log: list[tuple[float, str]] = []     # what the guards did (also in the console)
        self._tasks: list = []

    # ================================================================ state
    @property
    def state(self) -> str:
        if self.driver is None or not self.driver.connected:
            return "getrennt"
        if self.job is not None:
            return self.job["state"]
        return "bereit"

    @property
    def laser_ok(self) -> bool:
        """The USB link to the laser works (status reports come in)."""
        return self.driver is not None and self.driver.connected and not self._lost

    def interrupted_info(self) -> list[dict]:
        out = []
        for jid in list(self.interrupted):
            try:
                meta = self.store.meta(jid)
            except (OSError, ValueError, StoreError):
                continue
            st = self.store.read_state(jid)
            if st.get("state") != "unterbrochen":
                continue
            out.append({"id": jid, "name": meta.get("name", ""), "lines_acked": int(st.get("lines_acked", 0) or 0),
                        "lines_total": int(st.get("lines_total", 0) or meta.get("lines", 0) or 0),
                        "started": st.get("started"), "interrupted": st.get("interrupted")})
        return out

    def job_info(self) -> dict | None:
        if self.job is None:
            return None
        out = {"id": self.job["id"], "state": self.job["state"], "name": self.job.get("meta", {}).get("name", ""),
               "started": self.job.get("started")}
        if "t0" in self.job:                 # seconds since the start (the Pi's clock: PC clocks may differ)
            out["elapsed"] = round((self.job.get("t1") or time.monotonic()) - self.job["t0"], 1)
        if self.job_result is not None:
            out["result"] = job_dict(self.job_result)
        return out

    # ================================================================ driver
    def _connect_driver(self) -> None:
        sim = self.sim
        if self.serial == "sim" and sim is None:
            from ..grbl.sim import GrblSim
            sim = GrblSim(time_scale=self.sim_scale, homing_seconds=4.0)
            self.sim = sim
        drv = GrblDriver(open_transport(self.serial, sim=sim, baud=self.baud), poll_hz=self.poll_hz)
        drv.start_guard = self._start_guard
        drv.on(self._on_response)
        # never reset the controller when opening (a job may still run in it): no Ctrl-X if silent
        try:
            drv.connect(reset_if_silent=False)
        except BaseException:
            try:
                drv.disconnect()
            except Exception:  # noqa: BLE001
                pass
            raise
        self._driver_gen += 1
        self._laser_seen = (-1, time.monotonic())
        self.driver = drv
        st = None
        for _try in range(3):             # one lost answer must not hide that the controller still moves
            try:
                st = drv.query_status(1.0)
                break
            except GrblError:
                pass
        if st is None or st.state in ("Run", "Hold", "Jog", "Home"):
            # the controller still moves from before (service restarted), or nobody can say: laser off has priority
            drv.abort(wait=True)
            if not drv._reset_done.wait(RESET_ANSWER) and self.loop is not None:
                self.loop.call_soon_threadsafe(self.note, NOT_HALTED)
        if st is not None and st.state not in ("Run", "Hold", "Jog", "Home"):
            try:
                s = drv.settings()
                self.s_max = float(s.get(30, self.s_max))
                self.laser_mode = str(s.get(32, "1")).strip() not in ("0", "0.0")
                if self.travel_cfg is None and 130 in s and 131 in s:
                    self.travel = (float(s[130]), float(s[131]))
            except (GrblError, ValueError):
                pass
        drv.travel = self.travel

    def _on_response(self, r: Response) -> None:          # driver thread
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._response_in_loop, r)
        except RuntimeError:
            pass

    def _response_in_loop(self, r: Response) -> None:
        if r.kind == Kind.STATUS:
            if r.status is not None and r.status.wco is not None:
                self._wco = tuple(r.status.wco)
            self._status_dirty = True
            return
        self.line_seq += 1
        t = time.time()
        self.console.append((self.line_seq, r.raw, t))
        self.broadcast({"type": "line", "seq": self.line_seq, "raw": r.raw, "t": t})

    def _on_progress(self, job) -> None:                   # driver thread
        self._progress_dirty = True

    def note(self, text: str) -> None:
        """A message of the service in the console of every client ([MSG:...] like GRBL's own)."""
        self.guard_log.append((time.monotonic(), text))
        self.line_seq += 1
        raw = f"[MSG:{text}]"
        t = time.time()
        self.console.append((self.line_seq, raw, t))
        self.broadcast({"type": "line", "seq": self.line_seq, "raw": raw, "t": t})

    # ================================================================ guards (loop)
    async def _guard(self) -> None:
        while True:
            await asyncio.sleep(0.05)
            try:
                self._guard_once()
            except Exception as e:  # noqa: BLE001 - a guard error must not end the guards
                self.guard_log.append((time.monotonic(), f"Guard-Fehler: {e}"))

    def _guard_once(self) -> None:
        now = time.monotonic()
        drv = self.driver
        if drv is None or not drv.connected or self._lost:
            return
        if drv.reports.swallowed() > LASER_SILENT and not getattr(drv, "_homing_quiet", False):
            self._laser_lost()                  # opens the port anew: only that brings reports again
            return
        seq = drv._last_rx                      # anything it says: a single lost report is not a lost laser
        if seq != self._laser_seen[0] or getattr(drv, "_homing_quiet", False):
            # GRBL is silent while it homes ($H until its ok): not a lost laser (up to _homing_limit)
            self._laser_seen = (seq, now)
        elif now - self._laser_seen[1] > LASER_SILENT:
            self._laser_lost()
            return
        quiet = now - self._operator_seen
        if self._jog_armed_at is not None:
            jogging = drv.status.state == "Jog" or now - self._jog_armed_at < 0.5
            if not jogging:
                self._jog_armed_at = None
            elif quiet > DEADMAN:
                self._jog_armed_at = None
                drv.jog_cancel()
                self.note("Totmann: kein Lebenszeichen vom PC, Jog abgebrochen")
        if self._fire["on"] and quiet > DEADMAN and not drv.busy:
            self._fire["on"] = False
            self._fire["mode"], self._fire["s"] = 5, 0.0
            self.loop.run_in_executor(_POOL, self._laser_off)
            self.note("Totmann: kein Lebenszeichen vom PC, Laser aus (M5 S0)")
        job = self.job
        if job is None or job["state"] != "läuft":
            return
        op = self.controller
        watched = (op is not None and op.keepalive) or (
            op is None and self.reserved is not None and getattr(self, "_reserved_ka", False))
        if self.pause_on_loss > 0 and watched and quiet > self.pause_on_loss:
            drv.pause()
            job["state"] = "pausiert"
            self.paused_by_loss = True
            self.note(f"Verbindung zum Bediener seit {self.pause_on_loss:g} s weg: Auftrag pausiert (Feed Hold). "
                      "Weiter nur nach Wiederverbindung und ausdrücklichem Weiter.")
            self.broadcast({"type": "job_state", "job": self.job_info()})
            return
        res = self.job_result
        if res is None or not drv.busy:
            return
        if res.lines_sent != self._stall[0]:
            self._stall = (res.lines_sent, now, False)
        elif (not self._stall[2] and res.lines_sent < res.lines_total and now - self._stall[1] > STALL
              and drv.status.state in ("Run", "Idle") and not drv._pending):
            self._stall = (res.lines_sent, now, True)
            drv.pause()
            job["state"] = "pausiert"
            self.note(f"Sendestau: seit {STALL:g} s keine Zeile gesendet (Zeile {res.lines_sent} von "
                      f"{res.lines_total}). Feed Hold gesetzt.")
            self.broadcast({"type": "job_state", "job": self.job_info()})

    def _laser_off(self) -> None:
        """Dead man for Fire. A console move may still run with the beam on (G1 ... F100 after M3):
        a normal M5 line would only act after it. Moving: jog cancel, feed hold, reset (the reset ends
        M3/M4 at once and empties the buffer); standing still: M5 S0 right away."""
        d = self._drv()
        try:
            if d.status.state in ("Run", "Jog", "Hold") or d._pending:
                d.jog_cancel()
                d._abort_now()                   # feed hold, 0.3 s, Ctrl-X
                self.guard_log.append((time.monotonic(), "Totmann Fire: Feed Hold und Reset (Bewegung lief)"))
                return
            d.send("M5 S0", timeout=5)
        except Exception as e:  # noqa: BLE001
            self.guard_log.append((time.monotonic(), f"Laser aus nicht gesendet: {e}"))

    def _track_fire(self, line: str) -> None:
        """Fire: a line that switches the beam on outside a job arms the dead man."""
        t = clean_gcode_line(line)
        if not t or t.startswith("$"):
            return
        self._fire.update(_fire_after(t, self._fire))

    def _would_fire(self, line: str) -> bool:
        t = clean_gcode_line(line)
        return bool(t) and not t.startswith("$") and _fire_after(t, self._fire)["on"]

    def _laser_lost(self) -> None:
        self._lost = True
        self._stops += 1                     # a job checked before the loss does not start after it
        self._status_dirty = True            # laser_ok False goes out with the next tick
        drv = self.driver
        job = self.job
        if job is not None and job["state"] in ("läuft", "pausiert", "stoppt"):
            if self.job_result is not None:
                self.job_result.aborted = True
            job["state"] = "abgebrochen"
            job.setdefault("t1", time.monotonic())
            self._save_state(force=True)
            self.broadcast({"type": "job_state", "job": self.job_info()})
        self.note(f"Verbindung zum Laser verloren (seit {LASER_SILENT:g} s kein Statusbericht). "
                  "Auftrag abgebrochen, der Port wird neu geöffnet, nichts wird fortgesetzt.")

        def close():
            for cmd in (b"!", b"\x18"):  # stop the beam if the port still takes bytes
                try:
                    drv.realtime(cmd)
                except Exception:  # noqa: BLE001
                    pass
            try:
                drv._job_stop.set()
                drv.disconnect()
            except Exception:  # noqa: BLE001
                pass
        fut = self.loop.run_in_executor(_POOL, close)
        self._tasks.append(asyncio.ensure_future(self._reconnect(fut)))

    async def _reconnect(self, closing=None) -> None:
        if closing is not None:
            await closing
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(RECONNECT_EVERY)
            try:
                await loop.run_in_executor(_POOL, self._connect_driver)
            except Exception:  # noqa: BLE001
                continue
            self._lost = False
            self._status_dirty = True
            self.note("Laser wieder verbunden. Kein Auftrag wird von selbst fortgesetzt.")
            return

    async def _sd_watchdog(self) -> None:
        sd_notify("READY=1", self.notify_socket)
        while True:
            await asyncio.sleep(1.0)
            sd_notify("WATCHDOG=1", self.notify_socket)

    # ================================================================ broadcast / ticker
    def broadcast(self, obj: dict) -> None:
        for s in list(self.sessions):
            s.send(obj)

    async def _ticker(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            now = time.monotonic()
            drv = self.driver
            if drv is not None and (self._status_dirty or now - self._last_status_sent >= IDLE_STATUS):
                self._status_dirty = False
                self._last_status_sent = now
                self.broadcast({"type": "status", "state": self.state, "status": _status_dict(drv.status),
                                "alarm": drv.alarm, "laser_ok": self.laser_ok, "usb_generation": self._driver_gen})
            job = self.job
            if job is not None and job["state"] in ("läuft", "pausiert", "stoppt"):
                done = drv is None or not drv.busy
                if done:
                    self._finish_job()
                else:
                    res = self.job_result
                    snap = None if res is None else (res.lines_sent, res.lines_acked, len(res.errors), res.alarm)
                    if self._progress_dirty or snap != self._progress_snap:
                        self._progress_dirty = False
                        self._progress_snap = snap
                        self._send_progress()
                        self._state_unsaved = True
                    if getattr(self, "_state_unsaved", False) and self._save_state(force=False):
                        self._state_unsaved = False     # the last progress reaches the disk (at most 2 s late)

    def _send_progress(self) -> None:
        if self.job is None or self.job_result is None:
            return
        info = self.job_info() or {}
        self.broadcast({"type": "progress", "job_id": self.job["id"], "state": self.job["state"],
                        "result": job_dict(self.job_result), "elapsed": info.get("elapsed")})

    def _save_state(self, force: bool) -> bool:
        if self.job is None:
            return False
        st = {"state": self.job["state"], "started": self.job.get("started")}
        if self.job_result is not None:
            st.update(job_dict(self.job_result))
        try:
            return self.store.write_state(self.job["id"], st, force=force)
        except (OSError, StoreError):
            return False

    def _finish_job(self) -> None:
        res = self.job_result
        self.job["state"] = "fertig" if (res is not None and res.finished) else "abgebrochen"
        self.job.setdefault("t1", time.monotonic())
        self.paused_by_loss = False
        self._progress_dirty = False
        self._send_progress()
        self._save_state(force=True)
        self.broadcast({"type": "job_state", "job": self.job_info()})

    # ================================================================ sessions
    async def _handle(self, reader, writer) -> None:
        sess = Session(reader, writer)
        nonce = os.urandom(16)
        try:
            sess.send({"type": "challenge", "proto": PROTO, "service": SERVICE_VERSION, "nonce": nonce.hex()})
            kind, msg = await asyncio.wait_for(read_frame(reader), 30)
            if kind == T_BIN or not await self._authenticate(sess, msg, nonce, reader):
                return
            self.sessions.add(sess)
            if self.reserved and self.reserved[0] == sess.client_id and time.monotonic() < self.reserved[1] \
                    and self.controller is None:
                self.controller = sess                 # short drop: the role comes back
                self.reserved = None
                self._operator_seen = time.monotonic()
            sess.send(self._welcome(sess))
            worker = asyncio.ensure_future(self._worker(sess))
            try:
                while not sess.closed:
                    kind, msg = await read_frame(reader)
                    sess.last_seen = time.monotonic()
                    if sess is self.controller:
                        self._operator_seen = sess.last_seen
                    if kind == T_BIN:
                        await self._binary(sess, msg)
                    else:
                        await self._dispatch(sess, msg)
            finally:
                worker.cancel()
        except FrameError as e:
            sess.send({"type": "error", "reason": str(e)})
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ssl.SSLError, OSError):
            pass
        finally:
            self._drop(sess)
            sess.close()

    def _drop(self, sess: Session) -> None:
        self.sessions.discard(sess)
        if sess.upload is not None:
            jid = sess.upload.job_id
            self.store.drop(sess.upload)
            sess.upload = None
            if self.job is not None and self.job["state"] == "lädt" and self.job["id"] == jid:
                self.job = None
        if self.controller is sess:
            self.controller = None
            self.reserved = (sess.client_id, time.monotonic() + RESERVE_SECONDS)
            self._reserved_ka = sess.keepalive

    async def _authenticate(self, sess: Session, msg: dict, nonce: bytes, reader=None) -> bool:
        t = msg.get("type")
        if t == "hello":
            name = self.clients.verify(str(msg.get("client_id", "")), nonce, msg.get("mac"), self.fingerprint)
            if name is None:
                sess.send({"type": "denied", "reason": "Anmeldung abgelehnt: unbekannter Client oder falsches Token"})
                return False
            sess.name, sess.client_id = str(msg.get("name") or name), str(msg["client_id"])
            sess.keepalive = bool(msg.get("keepalive"))
        elif t == "pair":
            # SPAKE2 (auth.py): pair {X} -> pair_step {Y, confirm_pi} -> pair_confirm {confirm_pc} -> paired
            code, reason = self.pairing.begin()        # counts as a wrong try until confirmed
            if reason is not None:
                sess.send({"type": "denied", "reason": reason})
                return False
            loop = asyncio.get_running_loop()
            try:
                sp = await loop.run_in_executor(_POOL, Spake2, "pi", code)
                key = await loop.run_in_executor(_POOL, sp.finish, str(msg.get("X", "")), nonce, self.fingerprint)
            except ValueError as e:
                sess.send({"type": "denied", "reason": str(e)})
                return False
            sess.send({"type": "pair_step", "Y": sp.msg, "confirm": confirm_mac(key, "pi")})
            kind, msg2 = await asyncio.wait_for(read_frame(reader), 30)
            if kind == T_BIN or msg2.get("type") != "pair_confirm" or not hmac.compare_digest(
                    str(msg2.get("confirm", "")), confirm_mac(key, "pc")):
                sess.send({"type": "denied", "reason": self.pairing.failed_reason()})
                return False
            self.pairing.close()                       # success uses the code up
            name = str(msg.get("name") or "PC")[:64]
            cid, _token = self.clients.add(name, pair_token(key))
            sess.name, sess.client_id = name, cid
            sess.keepalive = bool(msg.get("keepalive"))
            sess.send({"type": "paired", "client_id": cid})
        else:
            sess.send({"type": "denied", "reason": "Nicht angemeldet"})
            return False
        sess.authed = True
        return True

    _warning = ""           # goes to every client that logs in until somebody confirms it (warning_seen)

    def _rq_warning_seen(self, sess, msg):
        if self._warning and str(msg.get("text", "")) == self._warning:
            self._warning = ""
            self.store.drop_note()
        return {}

    def _welcome(self, sess: Session) -> dict:
        drv = self.driver
        return {"type": "welcome", "proto": PROTO, "service": SERVICE_VERSION,
                "grbl": drv.version if drv else "", "state": self.state, "job": self.job_info(),
                "travel": list(self.travel), "s_max": self.s_max, "allow_m3": self.allow_m3,
                "usb_generation": self._driver_gen,
                "same_operator": bool(self.controller and self.controller.client_id == sess.client_id),
                "line_seq": self.line_seq, "instance": self.instance, "laser_ok": self.laser_ok, "operator": self.controller is sess,
                "interrupted": self.interrupted_info(), "name": sess.name, "simulated": self.serial == "sim",
                "pause_on_loss": self.pause_on_loss, "paused_by_loss": self.paused_by_loss,
                **({"warning": self._warning} if self._warning else {})}

    # ================================================================ requests
    def _reply(self, sess: Session, rid, ok: bool = True, **data) -> None:
        sess.send(dict({"type": "result", "re": rid, "ok": ok}, **data))

    async def _dispatch(self, sess: Session, msg: dict) -> None:
        t, rid = msg["type"], msg.get("id")
        if t not in CONTROL and t not in VIEW:
            self._reply(sess, rid, False, error=f"Unbekannte Anfrage {t!r}")
            return
        if t in CONTROL and self.controller is not sess:
            self._reply(sess, rid, False, error="Nur lesen: erst die Bedienung übernehmen (take_control)"
                        if self.controller is None else f"Nur lesen: {self.controller.name} bedient den Laser")
            return
        if t == "keepalive":
            if sess is self.controller:
                self._operator_seen = time.monotonic()
            if rid is not None:
                self._reply(sess, rid, True)
            return
        if not sess.keepalive and (t in ("jog", "jog_to") or (
                t in ("send", "command") and not self._job_busy() and self._would_fire(str(msg.get("line", ""))))):
            # the dead man must be able to stop it: only for clients that send keepalives
            self._reply(sess, rid, False, error="Jog und Laser an (Fire) nur mit Totmann: dieser Client sendet "
                                                "keine Lebenszeichen (keepalive)")
            return
        if sess.keepalive and t in ("jog", "jog_to"):
            self._jog_armed_at = time.monotonic()
        if sess.keepalive and t in ("send", "command") and not self._job_busy():
            self._track_fire(str(msg.get("line", "")))
        else:
            msg.pop("own", None)                 # without the dead man the watch of the driver holds for it
        if t in QUEUED and self._ending:
            self._reply(sess, rid, False, error=ENDING)
            return
        if t in QUEUED:
            # the order counts from its arrival: a STOP after it also reaches it while it waits in the queue
            d = self.driver
            sess.queue.put_nowait((msg, d, d.stop_count if d is not None else 0))
            return
        try:
            data = getattr(self, "_rq_" + t)(sess, msg)
        except (GrblError, StoreError, ValueError, TypeError, KeyError) as e:
            self._reply(sess, rid, False, error=str(e), **_extra(e))
            return
        if asyncio.iscoroutine(data):
            # waits (status query, check of a big job) run beside the reader: a Stop behind them
            # in the same session is still read and done at once
            asyncio.ensure_future(self._finish_async(sess, rid, data))
            return
        self._reply(sess, rid, True, **(data or {}))

    async def _finish_async(self, sess: Session, rid, coro) -> None:
        try:
            data = await coro
            self._reply(sess, rid, True, **(data or {}))
        except (GrblError, StoreError, ValueError, TypeError, KeyError) as e:
            self._reply(sess, rid, False, error=str(e), **_extra(e))
        except Exception as e:  # noqa: BLE001
            self._reply(sess, rid, False, error=f"{type(e).__name__}: {e}")

    async def _worker(self, sess: Session) -> None:
        loop = asyncio.get_running_loop()
        while True:
            msg, drv, stops = await sess.queue.get()
            rid = msg.get("id")
            try:
                data = await loop.run_in_executor(_POOL, self._ordered, sess, msg, drv, stops)
                self._reply(sess, rid, True, **(data or {}))
            except (GrblError, StoreError, ValueError, TypeError, KeyError) as e:
                self._reply(sess, rid, False, error=str(e), **_extra(e))
            except Exception as e:  # noqa: BLE001
                self._reply(sess, rid, False, error=f"{type(e).__name__}: {e}")

    def _drv(self) -> GrblDriver:
        if self.driver is None or not self.driver.connected:
            raise GrblError("Kein Laser verbunden")
        return self.driver

    def _ordered(self, sess, msg: dict, drv, stops: int) -> dict:
        """Carry out a queued request (executor thread). What moves or burns goes through the driver's one gate
        with the stop count of its arrival: after a STOP nothing of it is sent any more, up to the last line."""
        t = msg["type"]
        d = self._drv()
        if t not in ORDERS:
            return self._blocking(msg)
        if t in ("send", "command") and _beam_off(str(msg.get("line", ""))):
            with d.past_stop():
                return self._blocking(msg)
        if self._lost or sess.closed or self.controller is not sess:
            raise GrblError("Laser getrennt oder Bedienrecht verloren.")
        if d is not drv or d.stop_count != stops:
            raise GrblError(STOPPED)
        with d.order(stops):
            return self._job_start(msg, sess) if t == "job_start" else self._blocking(msg)

    def _blocking(self, msg: dict) -> dict:
        """Driver calls that wait (executor thread)."""
        t = msg["type"]
        d = self._drv()
        if t == "send":
            line = str(msg["line"])
            own = {"guard": lambda: True} if msg.get("own") and may_burn(clean_gcode_line(line)) else {}
            r = response_dict(d.send(line, float(msg.get("timeout", 10.0)), **own))
            return {"response": r, "stamp": d.reports.now()}   # reports up to here say nothing about after the line
        if t == "command":
            r = [x.raw for x in d.command(str(msg["line"]), float(msg.get("timeout", 10.0)))]
            return {"lines": r, "stamp": d.reports.now()}
        if t == "settings":
            return {"settings": {str(k): v for k, v in d.settings().items()}}
        if t == "home":
            d.home()                            # its driver knows the time; an older PC still sends one
            return {"stamp": d.reports.now()}
        if t == "unlock":
            d.unlock()
            return {}
        if t in ("jog", "jog_to"):
            zones = _zones(msg.get("zones"))
            d.no_go = lambda: zones              # of this order; an older PC sends none
        if t == "jog":
            d.jog(float(msg.get("x", 0)), float(msg.get("y", 0)), float(msg.get("z", 0)),
                  float(msg.get("feed", 3000)))
            return {}
        if t == "jog_to":
            d.jog_to(None if msg.get("x") is None else float(msg["x"]),
                     None if msg.get("y") is None else float(msg["y"]), float(msg.get("feed", 3000)))
            return {}
        if t == "wait_idle":
            return {"status": _status_dict(d.wait_idle(float(msg.get("timeout", 300.0))))}
        if t == "write_settings":
            # only the changes a user agreed to at the PC, and only while the controller holds the values shown there
            if msg.get("confirmed") is not True or not msg.get("before"):
                raise GrblError("Einstellungen werden nur nach ausdrücklicher Zustimmung geschrieben "
                                "(AxolBeam am PC ist älter als am Pi).")
            plan = d.plan_firmware({int(k): str(v) for k, v in dict(msg["values"]).items()})
            if not same_settings(plan.before, {int(k): str(v) for k, v in dict(msg["before"]).items()}):
                raise GrblError("Die Werte in der Steuerung sind inzwischen andere. Nichts geschrieben, "
                                "bitte neu auslesen.")
            plan.approve()
            return {"written": d.write_firmware(plan)}
        raise ValueError(f"Unbekannte Anfrage {t!r}")

    # ---------------------------------------------------------------- immediate requests
    def _rq_ping(self, sess, msg):
        return {"state": self.state}

    async def _rq_camera_set(self, sess, msg):
        """Picture settings of a camera at this Pi: the camera helper takes them only from here, behind the login."""
        port, wish = int(msg["port"]), msg.get("controls")
        if not isinstance(wish, dict) or len(wish) > 8 or not 0 < port < 65536:
            raise ValueError("keine Kamera-Einstellungen")
        return await asyncio.get_running_loop().run_in_executor(_POOL, _camera_set, port, wish)

    def _rq_keepalive(self, sess, msg):
        return {}

    def _rq_take_control(self, sess, msg):
        if self.controller is sess:
            return {"operator": True}
        old = self.controller
        if old is not None:
            # Only replace an abandoned keepalive connection of the same authenticated client.
            if not (old.keepalive and old.client_id and old.client_id == sess.client_id
                    and time.monotonic() - old.last_seen > 6 and not self._job_busy()):
                raise ValueError(f"{old.name} bedient den Laser schon")
            old.close()
        if self.reserved and time.monotonic() < self.reserved[1] and self.reserved[0] != sess.client_id:
            raise ValueError("Die Bedienung ist nach einem Verbindungsabbruch noch für den letzten Bediener "
                             f"reserviert ({int(self.reserved[1] - time.monotonic())} s)")
        self.controller = sess
        self.reserved = None
        self._operator_seen = time.monotonic()
        return {"operator": True}

    def _rq_release_control(self, sess, msg):
        if self.controller is sess:
            self.controller = None
        return {"operator": False}

    _ending = False

    def _rq_stop(self, sess, msg):
        """The laser first, then the books. Without a laser the STOP still counts: a job on its way does not start.
        The answer {} says that the STOP is accepted; that the machine stands follows as the event stop_done.
        tag: a word of the sender for this STOP. It comes back with stop_done, so nobody takes another one for theirs.
        only: a STOP that comes late, for the job with this number. It stops everything except another job that runs."""
        job = self.job
        if msg.get("only") and job is not None and job["id"] != str(msg["only"]) and job["state"] in RUNNING:
            return {"other": True}
        self._stops += 1
        d = self.driver
        connected = d is not None and d.connected
        if connected:
            n = d.abort(wait=False)      # hold, 0.3 s, Ctrl-X (in its own thread)
            self._tasks.append(asyncio.ensure_future(self._confirm_stop(d, n, str(msg.get("tag") or "")[:64])))
        self._mark_stopped()
        if not connected:
            raise GrblError("Kein Laser verbunden")
        return {}

    def _mark_stopped(self) -> None:
        with self._job_lock:
            job = self.job
            if job is None:
                return
            if job["state"] in ("läuft", "pausiert"):
                job["state"] = "stoppt"
            elif job["state"] in ("lädt", "geprüft"):
                job["state"] = "abgebrochen"
            else:
                return
        self._save_state(force=True)     # a restart of the service must know that it was stopped
        self.broadcast({"type": "job_state", "job": self.job_info()})

    async def _confirm_stop(self, d, n: int, tag: str = "") -> None:
        """The controller answers a reset with its welcome line. No answer: once more, then say so. n: the number of
        THIS STOP at the driver, so the answer to an earlier one confirms nothing here."""
        loop = asyncio.get_running_loop()
        ok = await loop.run_in_executor(_POOL, d._stop_answered, n, RESET_ANSWER)
        if ok or d is not self.driver:       # another connection since: nothing said about the laser of now
            self.broadcast({"type": "stop_done", "ok": bool(ok) and d is self.driver, "tag": tag})
            return

        def again():
            try:
                if not d._stop_answered(n):
                    d.realtime(b"\x18")
            except Exception:  # noqa: BLE001 - the answer below decides
                pass
            return d._stop_answered(n, RESET_ANSWER)
        ok = await loop.run_in_executor(_POOL, again)
        self.broadcast({"type": "stop_done", "ok": bool(ok) and d is self.driver, "tag": tag})
        if not ok and d is self.driver:
            self.note("STOPP von der Steuerung nicht bestätigt. Bitte den Not-Aus am Laser drücken.")

    def _rq_pause(self, sess, msg):
        self._drv().pause()
        if self.job is not None and self.job["state"] == "läuft":
            self.job["state"] = "pausiert"
            self.broadcast({"type": "job_state", "job": self.job_info()})
        return {}

    def _rq_resume(self, sess, msg):
        d = self._drv()
        if self.job is not None and self.job["state"] == "stoppt":
            raise ValueError(STOPPED_JOB)
        d.resume()                       # refused by the driver while the reset of a STOP is on its way
        self.paused_by_loss = False
        self._stall = (-1, time.monotonic(), False)
        if self.job is not None and self.job["state"] == "pausiert":
            self.job["state"] = "läuft"
            self.broadcast({"type": "job_state", "job": self.job_info()})
        return {}

    def _rq_jog_cancel(self, sess, msg):
        self._drv().jog_cancel()
        self._jog_armed_at = None
        return {}

    def _rq_set_options(self, sess, msg):
        if "pause_on_loss" in msg:
            v = float(msg["pause_on_loss"] or 0)
            if v < 0 or v > 3600:
                raise ValueError("pause_on_loss: 0 (aus) bis 3600 s")
            self.pause_on_loss = v
        return {"pause_on_loss": self.pause_on_loss, "allow_m3": self.allow_m3}

    def _rq_sent_log(self, sess, msg):
        d = self._drv()
        since = max(0, int(msg.get("since", 0)))
        log = d.sent_log
        total = len(log)
        out, size = [], 0
        for line in log[since:since + 5000]:
            size += len(line) + 4
            if size > 48000:
                break
            out.append(line)
        return {"lines": out, "since": since, "total": total, "gen": self._driver_gen}

    async def _rq_job_fetch(self, sess, msg):
        """The stored G-code as zlib pieces in B frames, then the answer (resume after a restart)."""
        jid = str(msg["job_id"])
        data, meta = await asyncio.get_running_loop().run_in_executor(_POOL, self._job_bytes, jid)
        comp = zlib.compress(data, 6)
        for i in range(0, len(comp), MAX_BIN):
            sess.writer.write(encode_bin(comp[i:i + MAX_BIN]))
        return {"job_id": jid, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "compressed": len(comp), "meta": meta, "state": self.store.read_state(jid)}

    def _job_bytes(self, jid):
        meta = self.store.meta(jid)
        lines = self.store.read_lines(jid)            # checks sha256
        return ("\n".join(lines) + "\n").encode("utf-8"), meta

    def _rq_job_resolve(self, sess, msg):
        jid = str(msg["job_id"])
        how = str(msg.get("how", "verworfen"))
        if how not in ("fortgesetzt", "verworfen"):
            raise ValueError("how: fortgesetzt oder verworfen")
        st = self.store.read_state(jid)
        if st.get("state") != "unterbrochen" and jid not in self.interrupted:
            raise ValueError(f"Auftrag {jid} ist nicht unterbrochen (Zustand {st.get('state', '?')!r})")
        if self.job is not None and self.job["id"] == jid and self.job["state"] in ("läuft", "pausiert", "stoppt"):
            raise ValueError("Der Auftrag läuft gerade")
        st["state"] = how
        self.store.write_state(jid, st, force=True)
        if jid in self.interrupted:
            self.interrupted.remove(jid)
        return {"job_id": jid, "state": how}

    def _rq_realtime(self, sess, msg):
        data = bytes(int(b) for b in msg.get("bytes", []))
        if not data:
            raise ValueError("Keine Echtzeitbytes")
        if any(b in data for b in RT_STOPS):    # a stop in it always arrives, whatever else is in it and whoever sends it
            may = RT_ALLOWED if self.controller is sess else RT_FOR_VIEWERS
            data = bytes(b for b in data if b in may and b != 0x7E)
        bad = [b for b in data if b not in RT_ALLOWED]
        if bad:
            raise ValueError("Echtzeitbefehl nicht erlaubt: " + ", ".join(f"0x{b:02X}" for b in bad))
        if self.controller is not sess and any(b not in RT_FOR_VIEWERS for b in data):
            raise ValueError("Nur lesen: Overrides nur für den Bediener")
        if 0x18 in data:
            return self._rq_stop(sess, msg)   # a reset always goes the stop way (job state stays right)
        if 0x7E in data:
            self._rq_resume(sess, msg)        # go on: only one way, and never after a STOP
            data = bytes(b for b in data if b != 0x7E)
        if data:
            self._drv().realtime(data)
        return {}

    def _rq_set_override(self, sess, msg):
        self._drv().set_override(str(msg["kind"]), int(msg["percent"]))
        return {}

    async def _rq_query_status(self, sess, msg):
        d = self._drv()
        st = await asyncio.get_running_loop().run_in_executor(_POOL, d.query_status, float(msg.get("timeout", 1.0)))
        return {"status": _status_dict(st)}

    def _rq_resync(self, sess, msg):
        """Missed console lines after 'since', in pages of at most ~40 KB ('more': ask again)."""
        since = int(msg.get("since", 0))
        lines, size, more = [], 0, False
        for s_, r, t in self.console:
            if s_ <= since:
                continue
            size += len(json.dumps(r)) + 44          # as sent: control bytes take 6 characters each
            if size > PAGE_BYTES:
                more = True
                break
            lines.append({"seq": s_, "raw": r, "t": t})
        first = self.console[0][0] if self.console else self.line_seq + 1
        return {"lines": lines, "more": more, "complete": since + 1 >= first or not self.console,
                "line_seq": self.line_seq, "state": self.state, "job": self.job_info()}

    def _rq_jobs_list(self, sess, msg):
        """Stored jobs, short (no free metadata), in pages: start = index of the first."""
        start = max(0, int(msg.get("start", 0)))
        allm = self.store.list()
        out, size = [], 0
        for m in allm[start:]:
            e = {k: m.get(k) for k in ("id", "name", "lines", "size", "created", "client")}
            e["name"] = str(e.get("name") or "")[:200]
            e["state"] = self.store.read_state(m["id"]).get("state", "")
            size += len(json.dumps(e, ensure_ascii=False)) + 4
            if size > PAGE_BYTES:
                break
            out.append(e)
        return {"jobs": out, "start": start, "total": len(allm), "more": start + len(out) < len(allm)}

    def _rq_job_delete(self, sess, msg):
        jid = str(msg["job_id"])
        if self.job is not None and self.job["id"] == jid and self.job["state"] in JOB_ACTIVE:
            raise ValueError("Der aktuelle Auftrag kann jetzt nicht gelöscht werden")
        self.store.delete(jid)
        return {}

    # ---------------------------------------------------------------- jobs
    def _job_busy(self) -> bool:
        return (self.driver is not None and self.driver.busy) or \
            (self.job is not None and self.job["state"] in ("läuft", "pausiert", "stoppt"))

    def _rq_job_begin(self, sess, msg):
        if self._job_busy():
            raise ValueError("Es läuft schon ein Auftrag")
        if sess.upload is not None:
            self.store.drop(sess.upload)
            sess.upload = None
        meta = dict(msg.get("meta") or {})
        if len(json.dumps(meta, ensure_ascii=False)) > MAX_META:
            raise ValueError(f"Metadaten zu groß (höchstens {MAX_META} Bytes)")
        up = self.store.new_upload(int(msg["size"]), str(msg["sha256"]), str(msg.get("compression", "zlib")))
        sess.upload = up
        up.stops = self._stops
        sess.upload_meta = {"name": str(msg.get("name", ""))[:200], "lines": int(msg.get("lines", 0)),
                            "compression": str(msg.get("compression", "zlib")),
                            "meta": meta, "client": sess.name}
        self.job = {"id": up.job_id, "state": "lädt", "meta": sess.upload_meta}
        self.job_result = None
        return {"job_id": up.job_id}

    async def _binary(self, sess: Session, data: bytes) -> None:
        """Unpacking runs in a thread: a zip bomb must not hold up Stop of the other clients."""
        up = sess.upload
        if up is None:
            sess.send({"type": "error", "reason": "Binärrahmen ohne laufenden Upload"})
            return
        await asyncio.get_running_loop().run_in_executor(_POOL, up.write, data)

    def limits_for(self, meta: dict) -> CheckLimits:
        m = dict(meta or {})
        s_limit = m.get("s_limit")
        return CheckLimits(travel=self.travel, s_max=self.s_max,
                           s_limit=None if s_limit is None else float(s_limit),
                           allow_m3=self.allow_m3, rotary=bool(m.get("rotary", False)),
                           z_min=None if m.get("z_min") is None else float(m["z_min"]),
                           z_max=None if m.get("z_max") is None else float(m["z_max"]),
                           zones=[[str(z[0])[:60], *(float(v) for v in z[1:5]), bool(z[5])]
                                  for z in (m.get("zones") or [])])

    def _refresh_settings(self, d, strict: bool) -> None:
        """$30 (S for full power) and $32 (laser mode) fresh from the controller: the console or Machine
        Settings may have changed them since connecting. strict (job start): unreadable -> refused."""
        if d.busy:
            if strict:
                raise ValueError("Es läuft schon ein Auftrag")
            return
        try:
            s = d.settings()
            s_max = float(s[30]) if 30 in s else self.s_max
        except (GrblError, ValueError) as e:
            if strict:
                raise ValueError(f"Einstellungen $30/$32 nicht lesbar, Auftrag nicht gestartet: {e}") from None
            return
        self.s_max = s_max
        if 32 in s:
            self.laser_mode = str(s[32]).strip() not in ("0", "0.0")
        if self.travel_cfg is None and 130 in s and 131 in s:
            try:
                self.travel = (float(s[130]), float(s[131]))
                d.travel = self.travel
            except ValueError:
                pass

    def _check_now(self, lines, meta, refresh: bool = True):
        d = self._drv()
        if refresh:
            self._refresh_settings(d, strict=False)
        st = d.query_status(1.0)
        limits = self.limits_for(meta)
        if limits.zones and not refresh:                  # the last check before the start: from a standing head only
            end = time.monotonic() + 1.0
            while st.state != "Idle":
                if time.monotonic() > end:
                    raise ValueError("Der Kopf fährt noch. Starte den Auftrag, sobald er steht.")
                time.sleep(0.05)
                st = d.query_status(1.0)
        wco = tuple(st.wco) if st.wco is not None else self._wco
        mpos = st.mpos
        if mpos is None and st.wpos is not None:          # $10=0: GRBL reports WPos, MPos = WPos + WCO
            mpos = tuple(st.wpos[i] + (wco[i] if i < len(wco) else 0.0) for i in range(len(st.wpos)))
        if mpos is None:
            raise ValueError("Steuerung meldet keine Position (Status ohne MPos/WPos): Bereich nicht prüfbar")
        return check_job(lines, limits, start=mpos, wco=wco)

    async def _rq_job_commit(self, sess, msg):
        up = sess.upload
        if up is None:
            raise ValueError("Kein Upload offen (job_begin fehlt)")
        sess.upload = None
        meta = sess.upload_meta
        loop = asyncio.get_running_loop()

        def work():
            try:
                up.finish()
                with open(up.part, "rb") as f:
                    lines = split_lines(f.read().decode("utf-8", "replace"))
                res = self._check_now(lines, meta.get("meta"))
            except BaseException:
                self.store.drop(up)
                raise
            if not res.ok:
                self.store.drop(up)
                return None, res
            if up.stops != self._stops:
                self.store.drop(up)
                raise GrblError(STOPPED_JOB)
            return self.store.commit(up, dict(meta, check=res.to_dict())), res

        try:
            stored, res = await loop.run_in_executor(_POOL, work)
        except BaseException:
            if self.job is not None and self.job["id"] == up.job_id and self.job["state"] == "lädt":
                self.job = None
            raise
        if stored is None:
            if self.job is not None and self.job["id"] == up.job_id:
                self.job = None
            raise _Refused(res)
        # stops from the upload, not from now: a STOP in between still keeps it from starting
        self.job = {"id": up.job_id, "state": "geprüft", "meta": meta, "stops": up.stops}
        if up.stops != self._stops:
            self._mark_stopped()
            raise GrblError(STOPPED_JOB)
        self.broadcast({"type": "job_state", "job": self.job_info()})
        return {"job_id": up.job_id, "state": "geprüft", "check": res.to_dict()}

    def _start_guard(self) -> None:
        """The driver asks this as the last thing before it takes a job over."""
        job, sess = self._starting
        if job is None or job is not self.job or job["state"] != "geprüft" or job["stops"] != self._stops:
            raise GrblError(STOPPED_JOB)
        if sess.closed or sess not in self.sessions:
            # nobody would know that it runs: the PC takes the start as failed when its link breaks
            raise GrblError("Verbindung zum Bediener beim Start verloren, Auftrag nicht gestartet.")

    _starting: tuple = (None, None)

    def _job_start(self, msg, sess) -> dict:
        d = self._drv()
        if self._lost:
            raise GrblError("Kein Laser verbunden")
        job = self.job
        jid = str(msg.get("job_id") or (job or {}).get("id", ""))
        if job is not None and job["id"] == jid and job.get("stops", self._stops) != self._stops:
            raise GrblError(STOPPED_JOB)
        if job is None or job["id"] != jid or job["state"] != "geprüft":
            raise ValueError("Kein geprüfter Auftrag mit dieser Nummer (erst hochladen und prüfen)")
        self._refresh_settings(d, strict=True)
        if not getattr(self, "laser_mode", True):
            raise ValueError("Lasermodus ist aus ($32=0): M4 brennt dann auch im Stillstand. "
                             "Erst $32=1 setzen (Machine Settings).")
        lines = self.store.read_lines(jid)                 # checks sha256 again
        res = self._check_now(lines, job["meta"].get("meta"), refresh=False)   # the head may have moved
        if not res.ok:
            raise _Refused(res)
        self._starting = (job, sess)
        try:
            result = d.start_job(lines, on_progress=self._on_progress, synchronous=bool(msg.get("synchronous")))
        finally:
            self._starting = (None, None)
        self._stall = (-1, time.monotonic(), False)
        self._fire["on"] = False
        job["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
        job["t0"] = time.monotonic()
        with self._job_lock:             # a STOP right after the start came first: never back to "läuft"
            self.job_result = result
            job["state"] = "stoppt" if job["stops"] != self._stops or result.aborted else "läuft"
        self._save_state(force=True)
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self.broadcast, {"type": "job_state", "job": self.job_info()})
        return {"job_id": jid, "state": job["state"], "lines_total": result.lines_total}

    # ================================================================ start / stop
    async def start(self) -> int:
        self.loop = asyncio.get_running_loop()
        self._stopped = asyncio.Event()
        try:
            await self.loop.run_in_executor(_POOL, self._connect_driver)
        except Exception as e:  # noqa: BLE001 - no laser yet: the service runs and keeps trying
            if self.serial == "sim":
                raise
            self.guard_log.append((time.monotonic(), f"Laser nicht erreichbar: {e}"))
            self._tasks.append(asyncio.ensure_future(self._reconnect()))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(self.certfile, self.keyfile)
        self._server = await asyncio.start_server(self._handle_safe, self.host, self.port, ssl=ctx)
        self.port = self._server.sockets[0].getsockname()[1]
        self._warning = self.store.read_note()  # the service before could not switch the laser off
        self._tick_task = asyncio.ensure_future(self._ticker())
        self._tasks.append(asyncio.ensure_future(self._guard()))
        if self.notify_socket:
            self._tasks.append(asyncio.ensure_future(self._sd_watchdog()))
        if self.discovery_port is not None:
            try:
                tr, _ = await self.loop.create_datagram_endpoint(lambda: _Discovery(self),
                                                                 local_addr=(self.host, self.discovery_port))
                self._discovery = tr
                self.discovery_port = tr.get_extra_info("sockname")[1]
            except OSError as e:
                self.guard_log.append((time.monotonic(), f"Suche (UDP {self.discovery_port}) aus: {e}"))
                self.discovery_port = None
        return self.port

    async def _handle_safe(self, reader, writer):
        try:
            await self._handle(reader, writer)
        except Exception:  # noqa: BLE001 - one bad session never ends the service
            try:
                writer.close()
            except Exception:  # noqa: BLE001
                pass

    async def run(self) -> None:
        await self.start()
        await self._stopped.wait()
        await self._shutdown()

    async def _shutdown(self) -> None:
        self._stops += 1                        # nothing that is on its way through the checks starts any more
        self._ending = True
        if self.driver is not None:             # the laser first, while the clients can still be told
            if not await self.loop.run_in_executor(_POOL, self._halt):
                self.note(NOT_HALTED)
                print(NOT_HALTED, file=sys.stderr, flush=True)
                self.store.leave_note(NOT_HALTED)      # also for who connects after the restart
        self._tick_task.cancel()
        for t in self._tasks:
            t.cancel()
        if getattr(self, "_discovery", None) is not None:
            self._discovery.close()
        for s in list(self.sessions):
            if s.upload is not None:            # an upload ends with the service (file closed, folder gone)
                self.store.drop(s.upload)
                s.upload = None
            s.close()
        self._server.close()
        if self.driver is not None:
            await self.loop.run_in_executor(_POOL, self._close_driver)
        try:
            await asyncio.wait_for(self._server.wait_closed(), 2)
        except Exception:  # noqa: BLE001
            pass

    def _halt(self) -> bool:
        """The service ends: the machine is stopped first, always. Only closing the port would leave the lines in the
        controller's buffer running, with the beam and without anybody who could stop them. `busy` says nothing about
        that: it is false as soon as the thread of a stopped job has ended, 0.3 s before the reset goes out, and
        for a jog or a laser dot. True only when the controller has answered the reset."""
        d = self.driver
        if not d.connected:                     # nothing can be sent: harmless only when nothing was running
            return not self._lost and (self.job is None or self.job["state"] not in RUNNING)
        for send in (lambda: d.abort(wait=True), lambda: d.realtime(b"\x18")):     # hold, 0.3 s, Ctrl-X; then once more
            try:
                send()
            except Exception as e:  # noqa: BLE001 - the answer decides, not the write
                self.guard_log.append((time.monotonic(), f"STOPP am Dienstende: {e}"))
            if d._reset_done.wait(RESET_ANSWER):
                return True
        return False

    def _close_driver(self) -> None:
        self.driver.disconnect()

    # ---- for tests and the command line: the service in a background thread
    def start_background(self, timeout: float = 20.0) -> int:
        def run():
            try:
                asyncio.run(self.run_with_ready())
            except BaseException as e:  # noqa: BLE001
                self.start_error = e
                self._ready.set()
        self._thread = threading.Thread(target=run, daemon=True, name="laserwerk-pi")
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError("AxolBeam-Pi startet nicht")
        if self.start_error:
            raise self.start_error
        return self.port

    async def run_with_ready(self) -> None:
        await self.start()
        self._ready.set()
        await self._stopped.wait()
        await self._shutdown()

    def stop(self, timeout: float = 10.0) -> None:
        if self.loop is not None and self._stopped is not None and not self.loop.is_closed():
            try:
                self.loop.call_soon_threadsafe(self._stopped.set)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(timeout)

    def open_pairing(self, minutes: float = 10) -> str:
        return self.pairing.open(minutes)


class _Refused(ValueError):
    """The job check refused the job: the reply carries the check result."""

    def __init__(self, res):
        self.check = res
        super().__init__("Auftrag abgewiesen:\n" + "\n".join(res.messages()))


def _extra(e) -> dict:
    if isinstance(e, NoAnswer):
        return {"no_answer": True}          # the line went out: for the PC it is still under way
    return {"check": e.check.to_dict()} if isinstance(e, _Refused) else {}


class _DaemonExecutor(concurrent.futures.Executor):
    """One daemon thread per call. The standard pool is joined at interpreter exit, and a call that
    waits on the laser (wait_idle up to 300 s) would then keep the process alive."""

    def submit(self, fn, /, *args, **kwargs):
        fut: concurrent.futures.Future = concurrent.futures.Future()

        def run():
            if not fut.set_running_or_notify_cancel():
                return
            try:
                fut.set_result(fn(*args, **kwargs))
            except BaseException as e:  # noqa: BLE001
                fut.set_exception(e)
        threading.Thread(target=run, daemon=True, name="laserwerk-pi-call").start()
        return fut


_POOL = _DaemonExecutor()


class _Discovery(asyncio.DatagramProtocol):
    """Answers b"LWPI?" with name, port and certificate fingerprint (PC: Devices > Suchen)."""

    def __init__(self, svc: PiService):
        self.svc = svc

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data.strip() != b"LWPI?":
            return
        info = {"service": "laserwerk-pi", "name": socket.gethostname(), "port": self.svc.port,
                "proto": PROTO, "fingerprint": self.svc.fingerprint.hex(), "state": self.svc.state}
        self.transport.sendto(json.dumps(info).encode(), addr)


def sd_notify(message: str, address: str | None) -> bool:
    """systemd notify (Type=notify, WatchdogSec): a datagram to NOTIFY_SOCKET. A path or @abstract
    name on Linux; 'udp:127.0.0.1:PORT' only for the tests on Windows (no AF_UNIX datagrams there)."""
    if not address:
        return False
    try:
        if address.startswith("udp:"):
            host, _, port = address[4:].rpartition(":")
            if host not in ("127.0.0.1", "localhost"):
                return False
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.sendto(message.encode(), (host, int(port)))
            return True
        family = getattr(socket, "AF_UNIX", None)
        if family is None:
            return False
        addr = "\0" + address[1:] if address.startswith("@") else address
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.sendto(message.encode(), addr)
        return True
    except OSError:
        return False
