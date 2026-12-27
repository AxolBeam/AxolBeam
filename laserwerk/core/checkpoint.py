"""Checkpoint of the running job, for "continue after an abort" (like a 3D printer).

While a job runs (direct over USB or over the Laserwerk-Pi) Laserwerk keeps
<config>/resume.json up to date: which job (its G-code beside it in resume_job.gcode, with
sha256), how far GRBL has acknowledged it, why it stopped, and what a resume needs to be the
same as at the start: device, Z reference and plate thickness, Start From / origin, the
registration marks. Written atomically (temporary file, then replace), at most once a second
while the job runs and at once when it ends. A finished job removes the checkpoint.

A checkpoint still in state "läuft" when Laserwerk starts means Laserwerk was killed (crash,
power); the acknowledged count is then at most a second old. No Qt here (also used by tests).
"""
from __future__ import annotations

import atexit
import hashlib
import json
import math
import os
import threading
import time
import uuid

FILE = "resume.json"
GCODE = "resume_job.gcode"
NEW = GCODE + ".new"            # of a start that is still being checked, see Prepared
EVERY = 1.0                     # seconds between writes while the job runs
WARN_AGE = 24 * 3600.0          # older: a note in the window
MAX_AGE = 7 * 24 * 3600.0       # older: not resumed any more (only Verwerfen)
RUNNING = "läuft"
BROKEN = "unterbrochen"


def _dir(cfg: str | None = None) -> str:
    if cfg:
        return cfg
    from ..camera.store import config_dir
    return config_dir()


def _atomic(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def reason_of(job) -> str:
    """Why a job (JobResult or the RemoteDriver's copy) did not finish, in words."""
    if getattr(job, "lost", ""):
        return f"Verbindung verloren: {job.lost}"
    if getattr(job, "restarted", False):
        return "Steuerung neu gestartet"
    if getattr(job, "alarm", None) is not None:
        return f"Alarm {job.alarm}"
    errs = getattr(job, "errors", None) or []
    if errs:
        e = errs[0]
        return f"Fehler: {e[1] if isinstance(e, (list, tuple)) and len(e) > 1 else e}"
    return "abgebrochen (Stop)"


class Checkpoint:
    """One job's checkpoint. info: name, device, z, origin, layers, marks ... (JSON values).
    lines: the job as it goes to the driver; prefix: how many of its first lines are not part
    of the job proper (the Z approach of the fixed bed reference): they are not resumed."""

    def __init__(self, info: dict, lines: list[str], prefix: int = 0, cfg: str | None = None, hold: bool = False):
        """hold: only prepared. The checkpoint before stays in force until the first line of the job has gone out:
        that progress() does the rest in the thread of the job."""
        from ..grbl.protocol import clean_gcode_line
        self.dir = _dir(cfg)
        self._lock = threading.Lock()
        self._last = 0.0
        self.closed = False
        body = list(lines[prefix:])
        text = "\n".join(body) + "\n"
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.held = hold
        _atomic(os.path.join(self.dir, NEW if hold else GCODE), text.encode("utf-8"))
        self.data = dict(info)
        self.data.update({
            "id": self.data.get("id") or uuid.uuid4().hex[:12],
            "state": RUNNING, "reason": "",
            "started": time.strftime("%Y-%m-%d %H:%M:%S"), "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "gcode_file": GCODE, "sha256": sha, "lines": len(body),
            # the driver counts only lines that are not empty after cleaning
            "prefix": sum(1 for x in lines[:prefix] if clean_gcode_line(x)),
            "lines_total": sum(1 for x in body if clean_gcode_line(x)),
            "lines_acked": 0,
        })
        if not hold:
            self._write()
            atexit.register(self.flush)

    def _take_over(self) -> None:
        """The prepared one is the checkpoint from now on."""
        self.held = False
        self.data["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
        os.replace(os.path.join(self.dir, NEW), os.path.join(self.dir, GCODE))
        self._write()
        atexit.register(self.flush)

    def _drop_held(self) -> None:
        self.closed = True
        try:
            os.remove(os.path.join(self.dir, NEW))
        except OSError:
            pass

    # ------------------------------------------------------------ updates
    def _write(self) -> None:
        self.data["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.data["t"] = time.time()
        _atomic(os.path.join(self.dir, FILE), json.dumps(self.data, ensure_ascii=False, indent=1, default=str).encode("utf-8"))
        self._last = time.monotonic()

    def set(self, **kw) -> None:
        with self._lock:
            if self.closed:
                return
            self.data.update(kw)
            self._write()

    def progress(self, job) -> None:
        """From the driver's on_progress (job thread): acked lines, at most once a second; the
        end of the job at once (finished: the checkpoint goes, else it stays as "unterbrochen")."""
        with self._lock:
            if self.closed:
                return
            ended = (getattr(job, "aborted", False) or getattr(job, "alarm", None) is not None
                     or bool(getattr(job, "errors", None)) or getattr(job, "finished", False))
            if self.held:
                if getattr(job, "lines_sent", None) == 0:       # nothing of it went out: what was there before counts on
                    if ended:
                        self._drop_held()
                    return
                self._take_over()
            acked = int(getattr(job, "lines_acked", 0) or 0)
            self.data["lines_acked"] = max(0, acked - int(self.data.get("prefix", 0)))
            if getattr(job, "finished", False):
                self._close_files()
                return
            if ended:
                self.data["state"] = BROKEN
                self.data["reason"] = reason_of(job)
                self._write()
                self.closed = True
                return
            if time.monotonic() - self._last >= EVERY:
                self._write()

    def flush(self) -> None:
        """Write what is known now (at exit, before the window closes)."""
        with self._lock:
            if not self.closed and not self.held:
                try:
                    self._write()
                except OSError:
                    pass

    def _close_files(self) -> None:
        self.closed = True
        discard(self.dir, only_id=self.data["id"])


_new = threading.Lock()


class Prepared:
    """The checkpoint of a start that is still being asked for. make() may take its time in any thread; drop(): the
    start did not come, a make() still under way writes nothing over the files of a later one."""

    def __init__(self, info: dict, lines: list[str], prefix: int = 0):
        self.args = info, lines, prefix
        self.ck: Checkpoint | None = None
        self.error: OSError | None = None
        self.gone = False

    def make(self, hold: bool = True) -> None:
        with _new:
            if self.gone or self.ck is not None or self.error is not None:
                return
            try:
                self.ck = Checkpoint(*self.args, hold=hold)
            except OSError as e:
                self.error = e

    def drop(self) -> None:
        self.gone = True


# ---------------------------------------------------------------- reading
def load(cfg: str | None = None) -> dict | None:
    """The open checkpoint with its G-code (key "gcode") or None. A checkpoint whose G-code is
    missing or does not match its sha256 is not offered (None)."""
    d = _dir(cfg)
    try:
        with open(os.path.join(d, FILE), encoding="utf-8") as f:
            c = json.load(f)
        with open(os.path.join(d, c.get("gcode_file") or GCODE), "rb") as f:
            raw = f.read()
    except (OSError, ValueError):
        return None
    if hashlib.sha256(raw).hexdigest() != c.get("sha256"):
        return None
    if not isinstance(c, dict):
        return None
    c["gcode"] = raw.decode("utf-8").splitlines()
    c["invalid"] = validate(c)
    if c.get("state") == RUNNING:
        c["crashed"] = True                  # nobody closed it: Laserwerk was killed
        if not c.get("reason"):
            c["reason"] = "AxolBeam wurde unerwartet beendet"
    return c


def validate(c: dict) -> str:
    """'' or why the checkpoint cannot be trusted. Missing fields must never switch checks off."""
    try:
        c["lines_acked"] = int(c.get("lines_acked"))
        c["lines_total"] = int(c.get("lines_total"))
        c["prefix"] = int(c.get("prefix") or 0)
        c["t"] = float(c.get("t") or 0.0)
    except (TypeError, ValueError):
        for k in ("lines_acked", "lines_total", "prefix", "t"):
            if not isinstance(c.get(k), (int, float)):
                c[k] = 0
        return "Prüfpunkt beschädigt (Zeilenzahlen)."
    if not 0 <= c["lines_acked"] <= c["lines_total"]:
        return "Prüfpunkt beschädigt (Zeilenstand außerhalb des Auftrags)."
    if not isinstance(c.get("device"), str) or not c["device"]:
        return "Prüfpunkt ohne Gerät."
    z, o = c.get("z"), c.get("origin")
    if not isinstance(z, dict) or z.get("mode") not in ("probe", "fixed", "off"):
        return "Prüfpunkt ohne gültigen Z-Bezug."
    try:
        float(z.get("thickness"))
    except (TypeError, ValueError):
        return "Prüfpunkt ohne Plattenstärke."
    if not isinstance(o, dict) or o.get("start_from") not in ("absolute", "user", "current"):
        return "Prüfpunkt ohne gültigen Nullpunkt (Start From)."
    m = c.get("marks")
    if m is not None and not (isinstance(m, list) and m and all(
            isinstance(p, list) and len(p) == 2 and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in p) for p in m)):
        return "Prüfpunkt mit ungültigen Passmarken."
    return ""


def update(fields: dict, cfg: str | None = None) -> None:
    d = _dir(cfg)
    p = os.path.join(d, FILE)
    try:
        with open(p, encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return
    c.update(fields)
    _atomic(p, json.dumps(c, ensure_ascii=False, indent=1, default=str).encode("utf-8"))


def discard(cfg: str | None = None, only_id: str | None = None) -> None:
    d = _dir(cfg)
    p = os.path.join(d, FILE)
    if only_id is not None:
        try:
            with open(p, encoding="utf-8") as f:
                if json.load(f).get("id") != only_id:
                    return               # a newer job's checkpoint: keep it
        except (OSError, ValueError):
            pass
    for name in (FILE, GCODE):
        try:
            os.remove(os.path.join(d, name))
        except OSError:
            pass


def where(lines: list[str], acked: int) -> tuple[str, int]:
    """(layer comment of the line where the job stopped, raw index of that line)."""
    from ..grbl.protocol import clean_gcode_line
    layer, k = "", 0
    for i, raw in enumerate(lines):
        s = raw.strip()
        if s.startswith(";") and not s.startswith(("; Laserwerk", "; Axol Beam", "; AxolBeam", "; Device", "; Bounds", "; Start From", "; 20")):
            layer = s.lstrip("; ").strip()
        if clean_gcode_line(raw):
            if k >= acked:
                return layer, i
            k += 1
    return layer, len(lines)
