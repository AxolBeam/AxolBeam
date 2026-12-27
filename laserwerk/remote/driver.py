"""RemoteDriver: the GrblDriver interface for a Laserwerk-Pi (plan 2.5, 2.8, 4.2).

The window uses it exactly like the GrblDriver. Differences on the inside:
* start_job uploads the whole job (zlib), the Pi checks and streams it; the result is a JobResult
  that the Pi's progress messages keep up to date.
* wait_idle, home, jog_to run on the Pi (one request, one answer).
* the link is watched: 3 s without a message or a broken TCP link -> link down (the job goes on at
  the Pi), reconnect at once, then every 2 s, after 30 s every 5 s, without end. After the reconnect
  missed console lines come back without gap or double (numbers), and the job's end state.
* keepalive every 200 ms: the Pi's dead man stops a jog or Fire 500 ms after the last one.
"""
from __future__ import annotations

import contextlib
import dataclasses
from collections import deque
import hashlib
import math
import re
import threading
import time
import uuid
import zlib
from typing import Callable, Iterable

from ..grbl.driver import HOMING_MAX, START_WAIT, DriveWatch, GrblError, JobResult, MoveRefused, NoAnswer, switch_run
from ..grbl.driver import is_answered_by_the_controller, is_homing, is_motion_line
from ..grbl.firmware import FirmwareGate, refuse_firmware, refuse_outgoing
from ..grbl.protocol import Kind, Response, Status, clean_gcode_line, parse_line
from ..grbl.power_wait import PowerWait
from ..grbl.reports import After, stands
from ..pi.client import PiClient, PiError
from ..pi.frames import MAX_BIN
from . import pairing

LINK_TIMEOUT = 3.0
KEEPALIVE = 0.2
UI_STALE = 1.0          # s: the window's heartbeat is older -> no more keepalives (dead man acts)
NO_LINK = "Pi nicht erreichbar – Stop am Gerät (Taste am Pi oder Not-Aus am Laser)"
OPEN_STOP = "Der letzte STOPP ist vom Pi noch nicht bestätigt."
_LEFT_STOPS: dict[tuple, dict] = {}     # (host, port): a STOP that was still open when the PC let go of the Pi
_STATUS_FIELDS = {f.name for f in dataclasses.fields(Status)}
RUNNING = ("läuft", "pausiert", "stoppt")
_STATE_WORDS = {"läuft": "läuft", "pausiert": "pausiert", "stoppt": "wird gestoppt", "fertig": "fertig",
                "abgebrochen": "abgebrochen", "unterbrochen": "unterbrochen", "geprüft": "geprüft, nicht gestartet",
                "lädt": "wird übertragen", "fortgesetzt": "fortgesetzt", "verworfen": "verworfen"}
_NEWS = (Kind.MESSAGE, Kind.ALARM, Kind.ERROR)


def _clock(t: float | None) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t)) if t else "--:--:--"


def _duration(s: float | None) -> str:
    if s is None or s < 0:
        return "?"
    s = int(round(s))
    h, m = divmod(s // 60, 60)
    return f"{h}:{m:02d}:{s % 60:02d}" if h else f"{m}:{s % 60:02d}"


def _status(d: dict | None) -> Status:
    d = {k: v for k, v in (d or {}).items() if k in _STATUS_FIELDS}
    for k in ("mpos", "wpos", "wco", "overrides", "stamp"):
        if d.get(k) is not None:
            d[k] = tuple(d[k])
    return Status(**d)


def _stamp(answer: dict) -> tuple | None:
    at = answer.get("stamp")
    return tuple(at) if at else None        # an old service sends none


class _Line:
    """A line with a drive, for DriveWatch."""

    at: tuple | None = None     # the stamp of the Pi when it had the answer (grbl/reports.py)
    no_answer = False


def _wait_for(line: str, timeout: float) -> float:
    """How long the PC waits for the Pi's answer: longer than the Pi waits for the controller."""
    return (HOMING_MAX if is_homing(line) else timeout) + 10


class RemoteDriver(DriveWatch, PowerWait, FirmwareGate):
    remote = True
    rx_limit = 127
    _client: PiClient | None = None

    def __init__(self, host: str, port: int, client_id: str, token: str, fingerprint: str | None = None,
                 name: str = "AxolBeam-PC", timeout: float = 15.0):
        self.host, self.port = host, int(port)
        self.client_id, self.token, self.fingerprint = client_id, token, fingerprint
        self.name, self.timeout = name, timeout
        self.status = Status()
        self._status_seq = 0      # number of status reports received (setup wizard watchdog, like GrblDriver)
        self.version = ""
        self.alarm: int | None = None
        self.connected = False            # wanted by the user (stays True while the link is down)
        self.link_ok = False
        self._stop_sending = threading.Lock()
        self._told_lock = threading.Lock()
        self.travel: tuple[float, float] | None = None
        self.s_max = 1000.0
        self.allow_m3 = False
        self.simulated = False
        self.welcome: dict = {}
        self.listeners: list[Callable[[Response], None]] = []
        self.on_link: list[Callable[[bool], None]] = []
        self.on_upload: Callable[[int], None] | None = None
        self.limits_provider: Callable[[], object] | None = None
        self.pause_on_loss = 0.0
        self.homed = False                # homed since connect (resume needs it)
        self.instance = ""                # the Pi service's start id (welcome): changes when it restarts
        # what the window shows about the Pi (also while the link is down: the last known state)
        self.pi_job: dict | None = None   # id, name, state, lines_total, lines_acked, elapsed, started
        self._pi_job_at = 0.0             # monotonic time when pi_job["elapsed"] was right
        self.operator = False
        self._usb_generation = None
        self.laser_drops = 0              # how often the Pi lost the laser (its own USB link)
        self.laser_ok: bool | None = None # the Pi's USB link to the laser
        self.info_at: float | None = None # wall time of the last news from the Pi
        self.pi_log: deque = deque(maxlen=200)   # (Pi time, raw) of messages, alarms, errors
        self.connect_notes: list[str] = []       # for the console after connect (job, recent messages)
        # the window calls ui_alive() every 100 ms; when that stops (window hangs), no keepalives go
        # out, so the Pi's dead man stops jog and Fire. None: no window (scripts, tests).
        self.ui_heartbeat_at: float | None = None
        self.pi_state = ""
        self.last_event = 0.0
        self.down_since: float | None = None
        self.reconnects = 0
        self._client: PiClient | None = None
        self._lock = threading.RLock()
        self._last_seq = 0
        self.seqs: deque[int] = deque(maxlen=20000)   # console numbers shown (test: no gap, no double)
        self._resyncing = False
        self._held: list[dict] = []
        self._job: JobResult | None = None
        self._job_id: str | None = None
        self._job_done = threading.Event()
        self._job_done.set()
        self._busy = False
        self._on_progress = None
        self._sent: list[str] = []
        self._sent_gen = None
        self._wco = (0.0, 0.0, 0.0)
        self.last_wco = None              # the last WCO really reported by the controller
        self._stop = threading.Event()
        self._sup: threading.Thread | None = None
        self._homed_axes: set[str] = set()
        self._local_service = None        # test mode: a Pi service in this process (stopped on disconnect)

    @classmethod
    def from_spec(cls, spec: str, name: str = "AxolBeam-PC") -> "RemoteDriver":
        host, port = pairing.parse_spec(spec)
        e = pairing.get(host, port)
        if not e:
            raise GrblError(f"AxolBeam-Pi {host}:{port} ist nicht gekoppelt. "
                            "Devices > AxolBeam-Pi koppeln … und den Code vom Pi eingeben.")
        return cls(host, port, e["client_id"], e["token"], e.get("fingerprint"), name=name)

    # ------------------------------------------------------------ events
    def on(self, fn: Callable[[Response], None]) -> None:
        self.listeners.append(fn)

    def _emit(self, r: Response) -> None:
        for fn in list(self.listeners):
            try:
                fn(r)
            except Exception:  # noqa: BLE001
                pass

    def _say(self, text: str) -> None:
        self._emit(parse_line(f"[MSG:{text}]"))

    def ui_alive(self) -> None:
        """Heartbeat of the window (QTimer, 100 ms): keepalives only flow while it beats."""
        self.ui_heartbeat_at = time.monotonic()

    def _link_changed(self, ok: bool) -> None:
        for fn in list(self.on_link):
            try:
                fn(ok)
            except Exception:  # noqa: BLE001
                pass

    def _event(self, msg: dict) -> None:            # client thread
        self.last_event = time.monotonic()
        self.info_at = time.time()
        with self._lock:
            if self._resyncing and msg.get("type") in ("line", "job_state", "progress"):
                self._held.append(msg)
                return
        self._handle_event(msg)

    def _handle_event(self, msg: dict) -> None:
        t = msg.get("type")
        if t == "line":
            seq = int(msg.get("seq", 0))
            with self._lock:
                if seq <= self._last_seq:
                    return
                self._last_seq = seq
                self.seqs.append(seq)
            r = parse_line(msg["raw"])
            r.time = msg.get("t")                       # type: ignore[attr-defined]  (the Pi's clock)
            if r.kind in _NEWS:
                self.pi_log.append((msg.get("t"), msg["raw"]))
            if r.kind == Kind.ALARM:
                self.alarm = r.code
                self.homed = False
                self.manual_zero = False
                self._homed_axes.clear()        # an alarm loses the position of all axes
            self._emit(r)
        elif t == "status":
            st = _status(msg.get("status"))
            self._seen(st)             # like GrblDriver: watchers tell a fresh report from an old one
            self._power_seen(st)
            if self._wish_due() is not None:
                threading.Thread(target=self._power_go, daemon=True, name="pi-power").start()     # waits for an answer
            if st.wco is not None:
                self._wco = tuple(st.wco)
                self.last_wco = tuple(st.wco)      # observed work offset (setup wizard frame check)
            elif "WCO" in st.broken:
                self.last_wco = None   # it may have changed: asked for again before a move
            self.alarm = msg.get("alarm")
            if st.state.startswith("Alarm"):
                self.homed = False
                self.manual_zero = False
                self._homed_axes.clear()
            self.pi_state = msg.get("state", "")
            self._usb_status(msg)
            self._emit(Response(Kind.STATUS, "", status=st))
        elif t == "progress":
            self._note_job({"id": msg.get("job_id"), "state": msg.get("state"), "result": msg.get("result"),
                            "elapsed": msg.get("elapsed")})
            if msg.get("job_id") == self._job_id:
                self._update_job(msg.get("result") or {})
        elif t == "stop_done":
            # only for the STOP that was made up for (that one was reported as open), known by its tag: the event goes
            # to everybody, also for the STOP of another client. A service without tags confirms nothing here.
            with self._told_lock:
                mine = bool(self._told_stop) and msg.get("tag") == self._told_stop
                if mine:
                    self._told_stop = ""
            if mine and msg.get("ok"):
                self._say("STOPP bestätigt: Die Steuerung am Pi hat angehalten.")
        elif t == "job_state":
            self._note_job(msg.get("job") or {})
            self._job_state(msg.get("job") or {})

    # ------------------------------------------------------------ what the window shows
    def _note_job(self, info: dict) -> None:
        """Keep the last known job at the Pi (job_info, progress or an interrupted entry)."""
        if not info or not info.get("id"):
            return
        old = self.pi_job if self.pi_job and self.pi_job.get("id") == info["id"] else {}
        j = dict(old, id=info["id"])
        for k in ("name", "state", "started"):
            if info.get(k) is not None:
                j[k] = info[k]
        res = info.get("result") or {}
        for k in ("lines_total", "lines_acked", "alarm", "errors"):
            if res.get(k) is not None:
                j[k] = res[k]
        for k in ("lines_total", "lines_acked"):         # interrupted entries carry them directly
            if info.get(k) is not None:
                j[k] = info[k]
        if info.get("elapsed") is not None:
            j["elapsed"] = float(info["elapsed"])
            self._pi_job_at = time.monotonic()
        self.pi_job = j

    def _job_from_welcome(self, w: dict) -> None:
        if w.get("job"):
            self._note_job(w["job"])
        elif w.get("interrupted"):
            self._note_job(dict(w["interrupted"][-1], state="unterbrochen"))

    def pi_summary(self) -> tuple[str, bool]:
        """One line for the window: link, laser, job, progress, times. stale = link down (the last
        known state, with the time it is from)."""
        stale = not self.link_ok
        parts = ["Pi verbunden" if self.link_ok else "Pi nicht verbunden"]
        parts.append({True: "Laser OK", False: "Laser am Pi getrennt"}.get(self.laser_ok, "Laser ?"))
        j = self.pi_job
        if j:
            parts.append(f"„{j.get('name') or j['id']}“ {_STATE_WORDS.get(j.get('state', ''), j.get('state', '?'))}")
            total, acked = int(j.get("lines_total") or 0), int(j.get("lines_acked") or 0)
            if total:
                parts.append(f"{100.0 * acked / total:.0f} % ({acked} / {total} Zeilen)")
            el = j.get("elapsed")
            if el is not None:
                if j.get("state") in RUNNING:
                    # link down: up to the last news from the Pi (the value shown before, frozen)
                    upto = time.monotonic() if self.link_ok else max(self._pi_job_at, self.last_event)
                    el += max(0.0, upto - self._pi_job_at)
                parts.append(f"{_duration(el)} vergangen")
                if j.get("state") in RUNNING and 0 < acked < total:
                    parts.append(f"ca. {_duration(el * (total - acked) / acked)} übrig")
        else:
            parts.append("kein Auftrag")
        text = " · ".join(parts)
        if stale:
            text = f"Stand von {_clock(self.info_at)}: {text}"
        return text, stale

    def _job_words(self, j: dict | None) -> str:
        if not j:
            return ""
        total, acked = int(j.get("lines_total") or 0), int(j.get("lines_acked") or 0)
        where = f", Zeile {acked} von {total}" if total else ""
        return f"„{j.get('name') or j.get('id')}“ {_STATE_WORDS.get(j.get('state', ''), j.get('state', '?'))}{where}"

    @staticmethod
    def _news_line(t, raw) -> str:
        return f"[{_clock(t)}] Pi: {raw}"

    def _adopt(self, info: dict) -> None:
        res = info.get("result") or {}
        job = JobResult(lines_total=int(res.get("lines_total", 0)))
        self._job, self._job_id, self._on_progress = job, info.get("id"), None
        self._busy = True
        self._job_done.clear()
        self._update_job(res)

    def adopt_progress(self, on_progress) -> None:
        """The window's progress callback for an adopted job."""
        if self._busy and self._on_progress is None:
            self._on_progress = on_progress

    def _update_job(self, res: dict) -> None:
        job = self._job
        if job is None:
            return
        for k in ("lines_sent", "lines_acked", "alarm", "aborted", "seconds", "finished", "restarted"):
            if k in res:
                setattr(job, k, res[k])
        if "errors" in res:
            job.errors = [tuple(e) for e in res["errors"]]
        if self._on_progress:
            self._on_progress(job)

    def _job_state(self, info: dict) -> None:
        if not info or info.get("id") != self._job_id or self._job is None:
            return
        if info.get("result"):
            res = dict(info["result"])
            res.pop("lines_total", None)
            if info.get("state") in ("fertig", "abgebrochen"):
                cb, self._on_progress = self._on_progress, None
                self._update_job(res)
                self._on_progress = cb
            else:
                self._update_job(res)
        if info.get("state") in ("fertig", "abgebrochen"):
            self._finish_job()

    def _finish_job(self) -> None:
        job, cb = self._job, self._on_progress
        if self._busy:
            self._busy = False
            self._job_done.set()
            if cb and job is not None:
                cb(job)

    # ------------------------------------------------------------ connection
    def _open(self) -> dict:
        c = PiClient(self.host, self.port, fingerprint=self.fingerprint, timeout=self.timeout, keepalive=True,
                     auto_keepalive=False)          # sent by _supervise, tied to the window's heartbeat
        try:
            c.connect()
            c.listeners.append(self._event)
            with self._lock:
                self._resyncing = True
                self._held = []
            w = c.login(self.client_id, self.token, self.name)
        except BaseException:
            c.close()
            with self._lock:
                self._resyncing = False
            raise
        self._client = c
        return w

    def _apply_welcome(self, w: dict) -> None:
        self.welcome = w
        self.version = w.get("grbl", "")
        self.travel = tuple(w.get("travel") or (443.0, 397.0))
        self.s_max = float(w.get("s_max", 1000.0))
        self.allow_m3 = bool(w.get("allow_m3", False))
        self.simulated = bool(w.get("simulated", False))
        self.pi_state = w.get("state", "")
        self._usb_status(w)
        self.info_at = time.time()
        self.pi_warning = str(w.get("warning") or "")
        if self.pi_warning:
            self._say(self.pi_warning)
        self._job_from_welcome(w)

    def connect(self, timeout: float = 5.0, reset_if_silent: bool = True) -> str:
        try:
            w = self._open()
        except PiError as e:
            raise GrblError(f"AxolBeam-Pi: {e}") from None
        except OSError as e:
            raise GrblError(f"AxolBeam-Pi {self.host}:{self.port} nicht erreichbar: {e}") from None
        self._apply_welcome(w)
        self.instance = str(w.get("instance") or "")
        with self._lock:
            self._last_seq = int(w.get("line_seq", 0))
            held, self._held, self._resyncing = self._held, [], False
        for m in held:
            self._handle_event(m)
        if not w.get("operator"):
            try:
                self._client.request("take_control")
            except PiError as e:
                self._client.close()
                raise GrblError(f"AxolBeam-Pi: {e}") from None
        self.operator = True
        if self.pause_on_loss:
            self._client.request("set_options", pause_on_loss=self.pause_on_loss)
        job = w.get("job") or {}
        if job.get("state") in ("läuft", "pausiert", "stoppt"):
            self._adopt(job)                 # a job that runs at the Pi (connected again after Trennen)
        if w.get("state") == "getrennt":
            self._say("Der Pi hat gerade keine Verbindung zum Laser.")
        self.connect_notes = self._connect_notes()
        left = _LEFT_STOPS.pop((self.host, self.port), None)
        if left is not None and self._stop_open is None:
            self._stop_open, self._stop_again = left, 0.0
            self._open_stop()
        self.connected = True
        self.link_ok = True
        self.last_event = time.monotonic()
        self._stop.clear()
        self._sup = threading.Thread(target=self._supervise, daemon=True, name="lwpi-link")
        self._sup.start()
        return self.version

    pi_warning = ""     # what the user has to know and confirm (warning_seen); the Pi repeats it until then

    def warning_seen(self) -> None:
        text, self.pi_warning = self.pi_warning, ""
        self._req("warning_seen", 5, text=text)

    def _connect_notes(self) -> list[str]:
        """After connecting (Laserwerk restarted): the job at the Pi and its messages since its start."""
        j = self.pi_job
        if not j:
            return []
        out = [f"Am Pi: Auftrag {self._job_words(j)}"
               + (f" (gestartet {j['started']})" if j.get("started") else "") + "."]
        since = None
        if j.get("started"):
            try:
                since = time.mktime(time.strptime(j["started"], "%Y-%m-%d %H:%M:%S"))
            except (ValueError, OverflowError):
                since = None
        if since is None:
            return out
        try:
            r = self._client.request("resync", since=max(0, int(self.welcome.get("line_seq", 0)) - 2000))
            lines = list(r.get("lines", []))
        except Exception:  # noqa: BLE001
            return out
        news = [(x.get("t"), x["raw"]) for x in lines
                if (x.get("t") or 0) >= since - 1 and parse_line(x["raw"]).kind in _NEWS]
        if news:
            out.append(f"Meldungen am Pi seit dem Start des Auftrags ({len(news)}):")
            out += [self._news_line(t, raw) for t, raw in news[-20:]]
        return out

    def disconnect(self) -> None:
        """Ends the link. A job at the Pi goes on (disconnect is not stop)."""
        self.connected = False
        self._stop.set()
        if self._sup is not None and self._sup is not threading.current_thread():
            self._sup.join(3)
        self._open_stop()                 # the last chance of an open STOP on this connection
        rec, self._stop_open = self._stop_open, None
        if rec is not None and rec["id"]:
            _LEFT_STOPS[(self.host, self.port)] = {**rec, "job": None}
        c, self._client = self._client, None
        if c is not None:
            try:
                c.request("release_control", timeout=2)
            except Exception:  # noqa: BLE001
                pass
            c.close()
        self.link_ok = False
        self._job_done.set()
        svc, self._local_service = self._local_service, None
        if svc is not None:
            svc.stop()
            cleanup = getattr(svc, "_lw_tmp", None)
            if cleanup is not None:
                cleanup.cleanup()

    def _supervise(self) -> None:
        next_try = 0.0
        last_keep = 0.0
        while not self._stop.wait(0.05):
            now = time.monotonic()
            c = self._client
            if self.link_ok:
                if c is None or c.closed.is_set() or now - self.last_event > LINK_TIMEOUT:
                    self._link_lost()
                    next_try = time.monotonic()
                    continue
                ui = self.ui_heartbeat_at
                if now - last_keep >= KEEPALIVE and (ui is None or now - ui < UI_STALE):
                    last_keep = now
                    c.notify("keepalive")
                if self._stop_open is not None and now >= self._stop_again:
                    self._open_stop()
                if not self.operator and getattr(self, "_retry_at", 0) <= now < getattr(self, "_retry_until", 0):
                    self._retry_at = now + 1
                    try:
                        self.operator = bool(c.request("take_control", timeout=0.4).get("operator"))
                    except (TimeoutError, PiError, OSError):
                        pass
                continue
            if now < next_try:
                continue
            try:
                if self._reconnect():
                    continue
            except Exception as e:  # noqa: BLE001 - this thread must live: it makes up for an open STOP
                self._say(f"Wiederverbinden gescheitert: {e}")
                with self._lock:
                    self._resyncing = False
                c, self._client = self._client, None
                if c is not None:
                    c.close()
            down = now - (self.down_since or now)
            next_try = time.monotonic() + (2.0 if down < 30 else 5.0)

    def _link_lost(self) -> None:
        self.link_ok = False
        self.operator = False
        # A USB reset can go unnoticed during the network outage on older Pi services.
        self.laser_ok = False
        self.down_since = time.monotonic()
        c, self._client = self._client, None
        if c is not None:
            threading.Thread(target=c.close, daemon=True).start()
        self._link_changed(False)

    def _reconnect(self) -> bool:
        before = dict(self.pi_job) if self.pi_job else None
        lost_at = self.info_at
        try:
            w = self._open()
        except Exception:  # noqa: BLE001
            return False
        try:
            self._apply_welcome(w)
            inst = str(w.get("instance") or "")
            if inst and self.instance and inst != self.instance:
                # the service restarted: its console numbers start again at 1, and the machine may
                # have been reset or moved by hand -> homing again before any resume
                with self._lock:
                    self._last_seq = 0
                    self.seqs.clear()
                self.homed = False
                self._homed_axes.clear()
                self._say("AxolBeam-Pi wurde neu gestartet: vor dem Fortsetzen neu homen.")
            self.instance = inst or self.instance
            r = self._client.request("resync", since=self._last_seq)
            got = list(r.get("lines", []))
            while r.get("more") and got:              # pages of ~40 KB
                r2 = self._client.request("resync", since=got[-1]["seq"])
                got += r2.get("lines", [])
                r = dict(r2, complete=r.get("complete", True))
            r = dict(r, lines=got)
        except Exception:  # noqa: BLE001
            with self._lock:
                self._resyncing = False
            if self._client is not None:
                self._client.close()
            self._client = None
            return False
        with self._lock:
            if not r.get("complete", True):
                self._say("Einige Konsolenzeilen aus der Unterbrechung sind am Pi schon verworfen.")
            pending = [dict(x, type="line") for x in r.get("lines", [])]
        for m in pending:
            self._handle_event(m)
        job = r.get("job")
        if job:
            self._note_job(job)
        self._late_stop(job)
        self._say_outage(before, lost_at, pending)
        if self._busy:
            if job and job.get("id") == self._job_id and job.get("state") not in ("lädt", "geprüft"):
                self._job_state(job)
            else:                        # the Pi has another job or none: ours did not finish
                if self._job is not None:
                    self._job.aborted = True
                self._finish_job()
        # what came in meanwhile, up to the last one: the STOP above takes its time, and the end of the job that came
        # during it was dropped - the window then showed a running job for ever
        while True:
            with self._lock:
                held, self._held = self._held, []
                if not held:
                    self._resyncing = False
                    break
            for m in held:
                self._handle_event(m)
        self.operator = bool(w.get("operator"))
        if not self.operator:
            try:
                self.operator = bool(self._client.request("take_control").get("operator"))
            except PiError as e:
                self._say(f"Bedienung nicht zurückbekommen: {e}")
                self._retry_until = time.monotonic() + (12 if w.get("same_operator", True) else 0)
                self._retry_at = time.monotonic() + 1
        if self.pause_on_loss:
            try:
                self._client.request("set_options", pause_on_loss=self.pause_on_loss)
            except PiError:
                pass
        self.reconnects += 1
        self.link_ok = True
        self.down_since = None
        self.last_event = time.monotonic()
        self._link_changed(True)
        return True

    def _say_outage(self, before: dict | None, lost_at: float | None, lines: list[dict]) -> None:
        """A short note what happened while the PC was away: job end, alarms, messages."""
        parts = []
        now_j = self.pi_job
        if now_j and (before is None or before.get("id") != now_j.get("id") or before.get("state") != now_j.get("state")
                      or now_j.get("state") in RUNNING):
            parts.append("Auftrag " + self._job_words(now_j))
        news = [x for x in lines if parse_line(x["raw"]).kind in _NEWS]
        alarms = [x["raw"] for x in news if parse_line(x["raw"]).kind == Kind.ALARM]
        if alarms:
            parts.append("Alarm: " + ", ".join(alarms[:3]))
        if news:
            parts.append(f"{len(news)} Meldung(en) vom Pi, mit Uhrzeit oben in der Konsole")
        if not parts:
            parts.append("nichts Neues am Pi")
        self._say(f"Während der Unterbrechung ({_clock(lost_at)} bis {_clock(time.time())}): " + "; ".join(parts))

    # ------------------------------------------------------------ requests
    def _req(self, type_: str, rto: float | None = None, **params) -> dict:
        """One request; rto = how long to wait for the answer."""
        c = self._client
        if not self.link_ok or c is None:
            raise GrblError("Verbindung zum Pi unterbrochen")
        since = getattr(self._tl, "stops", None)        # of the asking thread; the gate runs in the thread that sends

        drops = self.laser_drops

        def gate():
            if type_ in ("jog", "jog_to", "home", "job_begin", "job_start", "write_settings", "unlock"):
                if self.connection_issue() or drops != self.laser_drops or c is not self._client:
                    raise GrblError("Keine bestätigte Verbindung mit Bedienrecht zum Laser.")
            if type_ in ("jog", "jog_to", "home", "send", "command", "job_begin", "job_start", "write_settings") \
                    and since is not None and since != self.stop_count:
                raise GrblError("Vorher gestoppt, nicht gesendet.")     # the one gate, as in GrblDriver
            if type_ in ("jog", "jog_to", "home", "job_begin", "job_start", "write_settings") \
                    and self._stop_open is not None:
                raise GrblError(OPEN_STOP)  # the STOP that is still to come would cut it off, or come too late for it
        gate()
        if type_ in ("jog", "jog_to", "home", "job_begin", "job_start") \
                or type_ in ("send", "command") and is_motion_line(params.get("line", "")):
            self.drive_count += 1
        try:
            return c.call(type_, params, rto, gate=gate)
        except PiError as e:
            if c.closed.is_set():
                raise NoAnswer("Verbindung zum Pi unterbrochen") from None
            raise (NoAnswer if e.data.get("no_answer") else GrblError)(str(e)) from None
        except TimeoutError:
            raise NoAnswer(f"Keine Antwort vom Pi auf {type_}") from None

    @staticmethod
    def _response(d: dict) -> Response:
        r = Response(Kind(d["kind"]), d["raw"], code=d.get("code"), text=d.get("text", ""))
        r.lines = [parse_line(x) for x in d.get("lines", [])]  # type: ignore[attr-defined]
        if r.kind == Kind.STATUS:
            r.status = parse_line(d["raw"]).status
        return r

    line_guard = None       # like GrblDriver: asked for every line that is nobody's own
    s_max_of = None

    def refuse_lines(self, lines) -> None:
        """As in GrblDriver: the firmware question of send(), for all lines before the first."""
        refuse_outgoing(lines)

    def send(self, line: str, timeout: float = 10.0, guard=None) -> Response:
        from ..grbl.driver import REVOKED
        refuse_outgoing([line])                 # here too: the service on the Pi may be older than this lock
        if guard is not None:
            if not guard():                     # as near to the request as the PC side can ask
                raise GrblError(f"{REVOKED}: {str(line)[:40]}")
        elif self.line_guard is not None:
            self.line_guard(line)
        if guard is None and is_motion_line(line):
            self._move_allowed()                # also for lines sent directly (macro, console)
        with self._driving(line) as sent:
            # own: a dot or Fire (it brings a guard), watched by the hand that holds it and not as a standing beam
            own = {"own": True} if guard is not None else {}
            a = self._req("send", _wait_for(line, timeout), line=line, timeout=timeout, **own)
            r, sent.at = self._response(a["response"]), _stamp(a)
        self._note_home(line, r)
        return r

    def command(self, line: str, timeout: float = 10.0) -> list[Response]:
        refuse_firmware(line)
        if self.line_guard is not None:
            self.line_guard(line)
        if is_motion_line(line):
            self._move_allowed()
        with self._driving(line) as sent:
            a = self._req("command", _wait_for(line, timeout), line=line, timeout=timeout)
            out, sent.at = [parse_line(x) for x in a["lines"]], _stamp(a)
        self._note_home(line, Response(Kind.OK, "ok"))
        return out

    @contextlib.contextmanager
    def _driving(self, line: str):
        """Around the request with one line: see DriveWatch. Without an answer nobody knows what became of the line:
        it counts until a later one is answered, the controller answers in order: by the controller itself, the ok to a
        "?" from the console comes from the service."""
        me, given_up = _Line(), [x for x in self._drives if x.no_answer]
        self._drove(line, me)
        try:
            yield me
        except NoAnswer:
            me.no_answer = True
            with self._drive_lock:              # a zero run too, in one step: the STOP stays hard, the buttons come back
                if any(x is me for x in self._homings):
                    self._homings = tuple(x for x in self._homings if x is not me)
                    self._drives, self._drive = (*self._drives, me), After(stands, 2)
            raise
        except GrblError:                       # refused, or not even asked
            self._drive_answered(me, self.status.stamp)
            raise
        for x in (me, *given_up) if is_answered_by_the_controller(line) else (me,):
            self._drive_answered(x, me.at)

    def _note_home(self, line: str, r: Response) -> None:
        t = line.strip().upper()
        if re.match(r"^(G\+?(10|92|5[4-9])|\$RST)", t.replace(" ", "")):
            self.last_wco = None                # as in GrblDriver: the work zero may be another now
        if r.kind != Kind.OK or not t.startswith("$H"):
            return
        self._zero_confirmed("" if t == "$H" else t[2:])

    def _usb_status(self, packet):
        generation = packet.get("usb_generation")
        if generation is not None:
            if self._usb_generation is not None and generation != self._usb_generation:
                self.laser_ok = False
            self._usb_generation = generation
        if "laser_ok" in packet:
            self.laser_ok = packet["laser_ok"] is True

    def connection_issue(self):
        if not self.link_ok:
            return "pi.link_down"
        if self.laser_ok is not True:
            return "pi.usb_down"
        if not self.operator:
            return "pi.view_only"
        return ""

    _laser_ok: bool | None = None

    @property
    def laser_ok(self) -> bool | None:
        return self._laser_ok

    @laser_ok.setter
    def laser_ok(self, ok: bool | None) -> None:
        if ok is False and self._laser_ok is not False:
            self.homed = False
            self.manual_zero = False
            self._homed_axes.clear()
            self.stop_count += 1              # invalidate orders and scans queued before losing the reference
            self.laser_drops += 1               # back a moment later it is still another connection
        self._laser_ok = ok

    # every loss of the zero point counts (alarm, STOP, broken link): see _zero_confirmed
    _homed = False
    _unhomed = 0

    @property
    def homed(self) -> bool:
        return self._homed

    @homed.setter
    def homed(self, on: bool) -> None:
        self._homed = bool(on)
        if not on:
            self._unhomed += 1

    def _zero_confirmed(self, axis: str = "", stops: int | None = None) -> None:
        """After a zero run (axis: only this one). A report of the Pi from before it may still arrive and says "Alarm":
        it must not take the new zero point away, a real new alarm must. So the controller is asked now, and the zero
        point counts when nothing took it away since the question; otherwise it is asked again."""
        stops = self.stop_count if stops is None else stops
        for _try in range(5):
            before = self._unhomed
            if self._fresh_status().state.startswith("Alarm"):
                break
            if axis:
                self._homed_axes.add(axis)
            if not axis or {"X", "Y"} <= self._homed_axes:
                self.homed = True
            if self.stop_count != stops:        # a STOP restarts the controller: that zero point is gone for good
                self.homed = False
                self._homed_axes.clear()
                raise GrblError("Gestoppt. Bitte noch einmal Home.")
            if self._unhomed == before:
                return
        self.homed = False
        self._homed_axes.clear()
        raise GrblError("Die Steuerung meldet nach der Homefahrt einen Alarm. Bitte noch einmal Home.")

    def settings(self, timeout: float = 20.0) -> dict[int, str]:
        return {int(k): v for k, v in self._req("settings", timeout)["settings"].items()}

    def unlock(self) -> None:
        self._req("unlock", 20)
        self.alarm = None
        self._fresh_status()

    def home(self) -> None:
        """The driver on the Pi knows the time its machine needs, and keeps the watch."""
        self._move_allowed()
        stops = self.stop_count
        with self._driving("$H") as sent:
            sent.at = _stamp(self._req("home", _wait_for("$H", 0.0)))
        self._zero_confirmed(stops=stops)

    def _fresh_status(self) -> Status:
        """After $X / $H the status must not show the old alarm (GRBL's own answer follows at once). Without a new
        report the position is unknown: said, not passed over."""
        for _try in range(3):
            try:
                st = self.query_status(1.0)
                if st.mpos is not None:
                    return st
            except GrblError:
                if not self.link_ok:
                    break
        self.homed = False
        self._homed_axes.clear()
        raise GrblError("Der Pi meldet keinen neuen Status vom Laser. Die Kopfposition ist unbekannt. "
                        "Bitte neu verbinden und eine Homefahrt machen.")

    def _require_xy_reference(self, settings=None, *, timeout: float = 20.0) -> None:
        ""
        if self.homed:
            return
        if settings is None:
            settings = self.settings(timeout=timeout)
        try:
            homing = float(settings[22])
        except (KeyError, TypeError, ValueError):
            homing = None
        if homing == 1:
            raise GrblError("Position nicht bestätigt. Bitte zuerst eine Homefahrt durchführen.")
        if homing != 0:
            raise GrblError("Homefahrt-Einstellung unbekannt. Bitte die Steuerung prüfen.")

    def _require_bed_frame(self, ask: bool = True, wait: float | None = None) -> None:
        """As in GrblDriver: nothing drives in X/Y unless the work zero the controller reported is the one of the
        profile. The service on the Pi has its own guard; until that is checked against a shifted zero, the PC
        side locks instead of driving (also when the zero was never reported). wait: seconds for all questions."""
        seen = self.last_wco
        end = None if wait is None else time.monotonic() + wait
        for _try in range(6 if ask else 0):         # ask=False: only what is known, no question
            if seen is not None or (end is not None and time.monotonic() > end):
                break
            try:
                if end is None:
                    self.query_status(1.0)
                else:
                    self.query_status(max(0.05, end - time.monotonic()), spare=0.3)
            except Exception:  # noqa: BLE001
                break
            seen = self.last_wco
        if seen is None or len(seen) < 2:
            raise MoveRefused("Die Steuerung hat ihren Werkstück-Nullpunkt (G54) noch nicht gemeldet. "
                              "Nicht gefahren. Bitte kurz warten oder neu verbinden.")
        sx, sy = self.bed_shift()
        if sx or sy or not all(math.isfinite(float(v)) for v in seen[:2]):
            raise MoveRefused(f"In der Steuerung ist der Werkstück-Nullpunkt verschoben (G54 um X {sx:g}, Y {sy:g} mm "
                              "gegenüber dem Geräteprofil). So fährt und brennt AxolBeam nicht. "
                              "Abhilfe: Einrichtungsassistent, Seite Nullpunkt.")

    def jog(self, x: float = 0, y: float = 0, z: float = 0, feed: float = 3000) -> None:
        self._move_allowed()
        # Recheck at dispatch, including delayed jogs after loss of reference.
        if z and not (self.homed or getattr(self, "manual_zero", False)):
            up = -z if getattr(self, "z_reversed", False) else z
            if not up > 0:
                raise MoveRefused("Position nicht bestätigt. Bitte zuerst eine Homefahrt durchführen.")
        if x or y:
            self._require_xy_reference()
            self._require_bed_frame()
        self._jog_req("jog", x=x, y=y, z=z, feed=feed, zones=self._no_go_list() if x or y else [])

    def jog_to(self, x: float | None = None, y: float | None = None, feed: float = 3000) -> None:
        self._move_allowed()
        if x is not None or y is not None:
            self._require_xy_reference()
            self._require_bed_frame()
        if self.travel is not None:
            for name, v, top in (("X", x, self.travel[0]), ("Y", y, self.travel[1])):
                if v is not None and not (-0.01 <= v <= top + 0.01):
                    raise GrblError(f"Ziel {name} {v:.2f} liegt außerhalb des Arbeitsbereichs (0 bis {top:g} mm), "
                                    "nicht gefahren")
        self._jog_req("jog_to", x=x, y=y, feed=feed, zones=self._no_go_list())

    def bed_shift(self) -> tuple[float, float]:
        """As in GrblDriver; here the Pi itself guards its bed, the PC only reports what it saw."""
        seen, own = self.last_wco, (getattr(self, "work_offset", None) or (0.0, 0.0))
        if seen is None or len(seen) < 2:
            return 0.0, 0.0
        return tuple(round(float(seen[i]) - float(own[i]), 4) if abs(float(seen[i]) - float(own[i])) >= 0.0005
                     else 0.0 for i in (0, 1))

    # A STOP is open from the moment it is pressed until the Pi has confirmed it. It does not depend on what this side
    # believes about the job: after a broken link that can be wrong ("geprüft" may be about to run), and `busy` ends
    # here before the Pi has answered. Nothing else closes it, not even the end of the connection (_LEFT_STOPS).
    over_pi = True                          # its reports come from the Pi, which may repeat an old one
    _stop_open: dict | None = None          # {"id": number of the job at the Pi or None, "job": JobResult or None, "tag"}
    _told_stop = ""                         # tag of the late STOP the user was told about: now waiting for stop_done
    _stop_again = 0.0                       # when _supervise sends an open STOP again
    _stop_sending = threading.Lock()        # one sender of a STOP at a time; every driver gets its own
    _told_lock = threading.Lock()           # _stop_open and _told_stop change together; held for a moment only

    def _note_stop(self, wait: float = 0.0) -> dict:
        """A new open STOP. wait: the caller sends it itself, _supervise only comes in after that time."""
        rec = {"id": self._job_id, "job": self._job if self._busy else None, "tag": uuid.uuid4().hex}
        self._stop_again = time.monotonic() + wait
        with self._told_lock:
            self._stop_open = rec
            if self._told_stop:             # the user waits for "bestätigt": from now on it means this newer STOP
                self._told_stop = rec["tag"]
        return rec

    def _send_stop(self, rec: dict, send: Callable[[], dict | None]) -> str:
        """Sends an open STOP. Returns "accepted" (the Pi stops now; that the machine stands comes later as the event
        stop_done), "other" (another job runs there, nothing was stopped) or "" (somebody else has just sent it).
        Raises when the Pi does not answer."""
        with self._stop_sending:
            if self._stop_open is not rec:
                return ""
            try:
                other = (send() or {}).get("other")
            except BaseException:
                self._stop_again = time.monotonic() + (1.0 if self.link_ok else 0.0)
                raise
            if self._stop_open is rec:
                self._stop_open = None
        job = rec["job"]
        if job is not None:
            job.aborted = True
        if other:                           # the Pi is busy with another job: ours is over there
            if job is not None and job is self._job:
                self._finish_job()
            return "other"
        self.homed = False                  # the Pi stops with a soft reset, like GrblDriver: home again first
        self._homed_axes.clear()
        self.manual_zero = False
        return "accepted"

    def _open_stop(self, timeout: float = 2.0) -> None:
        """Makes up for an open STOP: in _reconnect before anything else, then from _supervise until the Pi confirms
        it. It carries the number of its job, so it never hits another one."""
        rec, c = self._stop_open, self._client
        if rec is None or c is None:
            return
        with self._told_lock:
            if self._stop_open is not rec:  # a newer STOP came meanwhile: its tag stays, _supervise sends that one
                return
            self._told_stop = rec["tag"]    # before it goes out: stop_done can overtake the answer
        try:
            how = self._send_stop(rec, lambda: c.request("stop", timeout=timeout, tag=rec["tag"],
                                                         **({"only": rec["id"]} if rec["id"] else {})))
        except Exception:  # noqa: BLE001 - it stays open
            return
        if how == "accepted":
            self._say("STOPP nachgeholt: Der Pi hat ihn angenommen und hält jetzt an.")
        elif how == "":                     # a newer one took its place: this one confirms nothing any more
            self._untold(rec)
        elif how == "other":
            self._untold(rec)
            self._say("STOPP nicht ausgeführt: Am Pi läuft jetzt ein anderer Auftrag, der weiterläuft. "
                      "Zum Anhalten bitte noch einmal STOPP drücken.")

    def _untold(self, rec: dict) -> None:
        with self._told_lock:
            if self._told_stop == rec["tag"]:
                self._told_stop = ""

    def _late_stop(self, job: dict | None) -> None:
        """After a reconnect, before anything else. A start whose answer got lost counts as failed here, so that job
        must not start any more: a STOP for it is opened as well."""
        if self._stop_open is None and job and self._busy and job.get("id") == self._job_id \
                and job.get("state") == "geprüft":
            self._note_stop()
        self._open_stop(5)

    stop_count = 0      # as in GrblDriver: an order given before a stop does not go out after it
    hard_stops = 0      # as in GrblDriver
    drive_count = 0     # as in GrblDriver
    start_guard = None
    on_job = None           # not asked: the Pi goes on with a job by itself
    lines_guard = None
    move_guard = None
    no_go = None        # as in GrblDriver; the Pi looks at them, it knows where the head really stands

    def _no_go_list(self) -> list:
        return list(self.no_go() or []) if self.no_go is not None else []

    def _move_allowed(self) -> None:
        g = self.move_guard
        if g is not None:
            g()
    _tl = threading.local()

    def order(self, stops: int | None = None):
        import contextlib

        @contextlib.contextmanager
        def block():
            prev = getattr(self._tl, "stops", None)
            self._tl.stops = self.stop_count if stops is None else stops
            try:
                yield self
            finally:
                self._tl.stops = prev
        return block()

    def past_stop(self):
        import contextlib

        @contextlib.contextmanager
        def block():
            prev = getattr(self._tl, "stops", None)
            self._tl.stops = None
            try:
                yield self
            finally:
                self._tl.stops = prev
        return block()

    def _order_stopped(self) -> bool:
        since = getattr(self._tl, "stops", None)
        return since is not None and since != self.stop_count

    def _jog_req(self, type_: str, **params) -> None:
        """Every jog goes out here; a STOP that overtook it on its way is sent once more (as GrblDriver._jog_line)."""
        stops = self.stop_count
        self._req(type_, 20, **params)
        if self.stop_count != stops:
            self._jog_cancel()

    def jog_to_switch(self, axis: str, to: float, feed: float) -> None:
        """As in GrblDriver, with the same limits (switch_run)."""
        self._move_allowed()
        stops = self.stop_count
        if self._stop_open is not None:
            raise GrblError(OPEN_STOP)
        line = switch_run(self, axis, to, feed)
        if self.stop_count != stops:
            raise GrblError("Vorher gestoppt, nicht gefahren.")
        self.command(line, timeout=10.0)        # with the guards of every line, asked again after the questions above
        if self.stop_count != stops:            # a STOP that overtook it: once more, as in _jog_req
            self._jog_cancel()

    def restart(self, settle: float = 1.5, timeout: float = 6.0) -> None:
        """As in GrblDriver. The restart of the controller is not counted on this side: whatever is counted while
        we wait is a STOP."""
        if self.busy:
            raise GrblError("Ein Auftrag läuft gerade.")
        self._move_allowed()
        if self._order_stopped():
            raise GrblError("Vorher gestoppt.")
        if self._stop_open is not None:
            raise GrblError(OPEN_STOP)
        self.homed = False
        self._homed_axes.clear()
        self.manual_zero = False
        self._req("realtime", 5, bytes=[0x18])
        time.sleep(max(0.0, settle) + 0.4)       # the Pi holds first and resets 0.3 s later
        try:
            self.query_status(2.0)
        except GrblError:
            pass

    def jog_cancel(self) -> None:
        self.stop_count += 1
        self.hard_stops += 1
        self._jog_cancel()

    def jog_release(self) -> None:
        ""
        self.stop_count += 1
        self.hard_stops += 1
        self._jog_cancel()

    def _jog_cancel(self) -> None:
        self._req("jog_cancel", 5)

    def wait_idle(self, timeout: float = 300.0) -> Status:
        st = _status(self._req("wait_idle", timeout + 10, timeout=timeout)["status"])
        self._seen(st)
        if st.wco is not None:
            self.last_wco = tuple(st.wco)
        elif "WCO" in st.broken:
            self.last_wco = None              # it may have changed: asked for again before a move
        if st.state != "Alarm":
            self.alarm = None
        return st

    def query_status(self, timeout: float = 1.0, spare: float = 5.0) -> Status:
        """spare: seconds more for the way to the Pi and back."""
        st = _status(self._req("query_status", timeout + spare, timeout=timeout)["status"])
        self._seen(st)
        if st.wco is not None:
            self.last_wco = tuple(st.wco)
        elif "WCO" in st.broken:
            self.last_wco = None              # it may have changed: asked for again before a move
        if st.state != "Alarm":
            self.alarm = None
        return st

    def realtime(self, cmd: bytes) -> None:
        from ..grbl.protocol import RT_FEED_HOLD, RT_JOG_CANCEL, RT_SOFT_RESET
        if RT_SOFT_RESET in cmd or RT_FEED_HOLD in cmd or RT_JOG_CANCEL in cmd:
            self.stop_count += 1              # as in GrblDriver
            self.hard_stops += 1
        if RT_SOFT_RESET in cmd:
            if self._job is not None and self._busy:
                self._job.stop_wanted = True  # also a job that is still on its way to the Pi
            self.homed = False
            self._homed_axes.clear()
            self.manual_zero = False
            rec = self._note_stop(6.0)        # as in abort(): made up for when the Pi does not confirm it
            self._send_stop(rec, lambda: self._req("realtime", 5, bytes=list(cmd), tag=rec["tag"]))
            return
        self._req("realtime", 5, bytes=list(cmd))

    def set_override(self, kind: str, percent: int) -> None:
        """The driver on the Pi looks at the state itself; kept back here as well, for a Pi with an older version."""
        if kind == "feed":
            self._req("set_override", 5, kind=kind, percent=int(percent))
        else:
            self._wish_power(int(percent))

    _power_error = GrblError

    def _power_go(self) -> None:
        w = self._wish_due()
        if w is None:
            return
        self._wish_done(w)                      # once: the driver on the Pi keeps it from here on
        try:
            self._req("set_override", 5, kind="power", percent=w[0])
        except Exception as e:  # noqa: BLE001 - told, never raised into a thread
            self._say(str(e))

    def fire(self, s_value: float, on: bool = True) -> None:
        if on:
            self.send(f"M3 S{int(round(s_value))}")
            self.send("G1 F1000")
        else:
            self.send("M5 S0")

    def _send_plan(self, plan) -> None:
        """The Pi writes the approved changes, but only if its controller still holds the values shown."""
        if plan.kind != "settings":
            raise GrblError("Der Nullpunkt der Steuerung lässt sich nur ändern, wenn der Laser per USB am PC hängt.")
        self._req("write_settings", 30 + 10 * len(plan.changes), confirmed=True,
                  values={str(k): new for k, _old, new in plan.changes},
                  before={str(k): v for k, v in plan.before.items()})

    def start_file(self, line: str):
        raise GrblError("Eine Datei der Speicherkarte startet nur, wenn der Laser per USB am PC hängt.")

    def pause(self) -> None:
        self._req("pause", 5)

    def resume(self) -> None:
        self._req("resume", 5)

    def reported_after_reset(self) -> None:
        """Like GrblDriver, but always "not proven": the Pi repeats old reports."""
        return None

    def abort(self, wait: bool = True) -> None:
        self.stop_count += 1
        self.hard_stops += 1
        j = self._job
        if j is not None:
            j.stop_wanted = True        # the wish is kept also without a link: nothing of this job starts later
        job = self._job
        rec = self._note_stop(6.0)        # until the Pi confirms it (_open_stop)
        if not self.link_ok:              # without the network the PC cannot stop: say where to stop
            self._say(NO_LINK)
            self._stop_again = 0.0
            if self._busy:
                self._say("Der STOPP wird nachgeholt, sobald die Verbindung wieder da ist.")
            return
        if job is not None and self._busy:
            job.aborted = True            # before the request: an upload on its way must not end in a start
        try:
            self._send_stop(rec, lambda: self._req("stop", 5, tag=rec["tag"]))
        except GrblError as e:
            self._say(f"{NO_LINK} ({e})")
            return
        job = self._job
        if job is not None and self._busy:
            job.aborted = True
        if wait:
            self._job_done.wait(8)

    @property
    def sent_log(self) -> list[str]:
        """What the Pi's driver sent to GRBL (fetched as far as new)."""
        if not self.link_ok:
            return self._sent
        try:
            while True:
                r = self._req("sent_log", 10, since=len(self._sent) if self._sent_gen is not None else 0)
                if r["gen"] != self._sent_gen:
                    self._sent, self._sent_gen = [], r["gen"]
                    if r["since"] != 0:
                        continue
                self._sent.extend(r["lines"])
                if not r["lines"] or len(self._sent) >= r["total"]:
                    break
        except GrblError:
            pass
        return self._sent

    # ------------------------------------------------------------ jobs
    @property
    def busy(self) -> bool:
        return self._busy

    def check_job(self, lines: list[str]) -> list[str]:
        """The Pi's check on the PC (same module, same limits): messages, empty = fine."""
        from ..core.jobcheck import CheckLimits, check_job
        lim = self.limits_provider() if self.limits_provider else None
        if lim is None:
            lim = CheckLimits(travel=self.travel or (443.0, 397.0), s_max=self.s_max)
        lim.allow_m3 = self.allow_m3
        res = check_job(lines, lim, start=self.status.mpos, wco=self._wco)
        self.last_check = res
        return res.messages()

    def _meta(self) -> dict:
        lim = self.limits_provider() if self.limits_provider else None
        if lim is None:
            return {}
        return {"s_limit": lim.s_limit, "rotary": bool(lim.rotary), "z_min": lim.z_min,
                "zones": [list(z) for z in lim.zones]}

    def start_job(self, lines: Iterable[str], on_progress: Callable[[JobResult], None] | None = None,
                  stop_on_error: bool = True, synchronous: bool = False) -> JobResult:
        if not self.link_ok:
            raise GrblError("Verbindung zum Pi unterbrochen")
        stops = getattr(self._tl, "stops", None)
        stops = self.stop_count if stops is None else stops
        if self._stop_open is not None:
            raise GrblError(OPEN_STOP)
        self._require_xy_reference(timeout=START_WAIT + 0.3)  # the window also waits for this first question
        self._require_bed_frame(wait=START_WAIT)
        lines = [str(x).rstrip("\r\n") for x in lines]
        refuse_firmware(lines)
        if self.lines_guard is not None:
            self.lines_guard(lines)
        if self._busy:
            raise GrblError("Es läuft schon ein Auftrag.")
        if self.stop_count != stops:         # STOP came while the checks asked the Pi
            raise GrblError("Vorher gestoppt. Der Auftrag wurde nicht gestartet.")
        if self.alarm is not None or self.status.state == "Alarm":
            raise GrblError("Steuerung ist im Alarm. Mache zuerst eine Homefahrt.")
        self._require_bed_frame(ask=False)      # the zones asked for a report: another work zero came with that
        if self.start_guard is not None:
            self.start_guard()                  # last: the checks before take their time, a dot may have come on
        raw = lines
        job = JobResult(lines_total=sum(1 for x in raw if clean_gcode_line(x)))
        self._job, self._job_id, self._on_progress = job, None, on_progress
        self._busy = True
        self._job_done.clear()
        # asked AFTER the take-over: a STOP during the checks has counted before (seen here), one from now on finds
        # the job (abort). Asked before it, a STOP in between would reach neither of the two.
        if self.stop_count != stops:
            job.aborted = True
            self._on_progress = None            # it never began: the message is the error, not an end of the job
            self._finish_job()
            raise GrblError("Vorher gestoppt. Der Auftrag wurde nicht gestartet.")
        if self.start_guard is not None:        # and once more now that everybody sees this side busy: a dot either
            try:                                # finds the job (its line stays back) or is found here
                self.start_guard()
            except BaseException:
                job.aborted = True
                self._on_progress = None
                self._finish_job()
                raise

        def go():
            with self.order(stops):             # the upload belongs to the click: no line of it follows a later STOP
                self._upload_and_start(raw, job, synchronous)
        threading.Thread(target=go, daemon=True, name="lwpi-upload").start()
        return job

    def upload(self, raw: list[str], name: str = "Auftrag", job=None) -> str:
        """Upload, check at the Pi (job_commit). Returns the job id; raises GrblError when refused."""
        content = ("\n".join(raw) + "\n").encode("utf-8")
        body = zlib.compress(content, 6)
        c = self._client
        r = self._req("job_begin", 20, name=name, lines=len(raw), size=len(content),
                      sha256=hashlib.sha256(content).hexdigest(), compression="zlib", meta=self._meta())
        pieces = max(1, (len(body) + MAX_BIN - 1) // MAX_BIN)
        for k, i in enumerate(range(0, len(body), MAX_BIN)):
            if not self.link_ok or c is None:
                raise GrblError("Verbindung zum Pi unterbrochen")
            if job is not None and (job.aborted or getattr(job, "stop_wanted", False)):
                raise GrblError("vorher gestoppt")
            c.send_binary(body[i:i + MAX_BIN])
            if self.on_upload:
                self.on_upload(int(100 * (k + 1) / pieces))
        self._req("job_commit", 120)
        return r["job_id"]

    def _upload_and_start(self, raw: list[str], job: JobResult, synchronous: bool) -> None:
        try:
            jid = self.upload(raw, job=job)
            self._job_id = jid
        except GrblError as e:
            self._say(f"Auftrag nicht gestartet: {e}")
            job.aborted = True
            self._finish_job()
            return
        if job.aborted or getattr(job, "stop_wanted", False) or self._order_stopped() or self._job is not job:

            self._say("Auftrag nicht gestartet: vorher gestoppt.")
            job.aborted = True                  # also when only the count told: a repeated frame ends on it
            self._finish_job()
            return
        c = self._client
        try:
            r = self._req("job_start", 60, job_id=jid, synchronous=synchronous)
            job.lines_total = int(r.get("lines_total", job.lines_total))
            if job.aborted or getattr(job, "stop_wanted", False) or self._order_stopped():
                # STOP arrived in the moment between the check and the start: stop what was just started
                job.aborted = True
                try:
                    self._send_stop(self._note_stop(6.0), lambda: self._req("stop", 5))
                except GrblError:
                    self._say(NO_LINK)
        except GrblError as e:
            if not self.link_ok or c is None or c.closed.is_set() or c is not self._client:
                # the link broke around the start (c is that link, a new one may be there already): whether the job
                # runs is known after the reconnect
                self._say("Verbindung zum Pi während des Starts unterbrochen; der Stand kommt nach der Wiederverbindung.")
                return
            if isinstance(e, NoAnswer):
                # the start may still be waiting at the Pi: what the PC calls "not started" must not start later
                try:
                    self._send_stop(self._note_stop(6.0), lambda: self._req("stop", 5))
                except GrblError:
                    self._say(NO_LINK)           # _supervise sends it until the Pi confirms it
                    return
            self._say(f"Auftrag nicht gestartet: {e}")
            job.aborted = True
            self._finish_job()

    def wait_job(self, timeout: float | None = None) -> JobResult | None:
        self._job_done.wait(timeout)
        return self._job

    # ------------------------------------------------------------ resume (plan 2.7)
    def interrupted(self) -> list[dict]:
        return list(self.welcome.get("interrupted") or [])

    def fetch_job(self, job_id: str) -> tuple[list[str], dict]:
        if not self.link_ok or self._client is None:
            raise GrblError("Verbindung zum Pi unterbrochen")
        try:
            return self._client.fetch_job(job_id)
        except PiError as e:
            raise GrblError(str(e)) from None

    def resolve_job(self, job_id: str, how: str) -> None:
        self._req("job_resolve", 10, job_id=job_id, how=how)
        self.welcome["interrupted"] = [j for j in self.interrupted() if j.get("id") != job_id]

    def link_text(self) -> str:
        """Text of the red bar."""
        if self.link_ok:
            return ""
        since = time.strftime("%H:%M:%S", time.localtime(time.time() - (time.monotonic() - self.last_event)))
        if self._busy and self._job is not None:
            return (f"Verbindung zum Pi unterbrochen – Auftrag läuft am Pi weiter (Zeile {self._job.lines_acked}, "
                    f"Stand {since}). Stop nur am Gerät (Taste am Pi oder Not-Aus).")
        return f"Verbindung zum Pi unterbrochen (seit {since}). AxolBeam verbindet neu …"
