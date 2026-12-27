"""Job store on the Pi (plan 2.6).

jobs/<id>/job.gcode, meta.json, state.json. Every file is written as name.tmp + fsync +
rename, so a power cut leaves either the old or the new file. An upload runs into
upload.part; a folder with upload.part or without meta.json is an unfinished upload and is
removed at the next start. Only the newest `keep` jobs stay.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time
import zlib

from .frames import split_lines

_ID = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
MAX_JOB_BYTES = 512 * 1024 * 1024     # decompressed G-code
BOMB_RATIO = 500                      # real G-code packs 5-50:1; zlib at most ~1000:1
BOMB_FLOOR = 16 * 1024 * 1024         # small jobs may pack better (one line repeated)
MAX_STORE_BYTES = 2 * 1024 ** 3       # all jobs together (plan 2.6: 20 jobs or 2 GB)
STATE_EVERY = 2.0                     # seconds between state.json writes (SD card wear)
RUNNING = ("läuft", "pausiert", "stoppt")


def atomic_write(path: str, data: bytes, mode: int | None = None) -> None:
    """Write via a temporary file and rename. mode (e.g. 0o600) is set before the data goes in."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    if mode is not None:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), mode)
        os.close(fd)
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _sync_dir(folder)


def _sync_dir(folder: str) -> None:
    if os.name != "posix":
        return
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class StoreError(Exception):
    pass


class Upload:
    """One running upload: compressed pieces in, G-code into upload.part, sha256 on the fly."""

    def __init__(self, folder: str, job_id: str, size: int, sha256: str, compression: str):
        self.folder, self.job_id = folder, job_id
        self.size, self.sha256 = int(size), str(sha256).lower()
        self.part = os.path.join(folder, "upload.part")
        self._f = open(self.part, "wb")
        self._hash = hashlib.sha256()
        self._z = zlib.decompressobj() if compression == "zlib" else None
        self.received = 0           # bytes of G-code
        self.compressed = 0         # bytes that came over the line
        self.error: str | None = None
        self._lock = threading.Lock()   # write runs in a worker thread, discard in the event loop
        self._closed = False

    def _put(self, data: bytes) -> None:
        if self._closed:
            raise StoreError("Upload abgebrochen")
        self.received += len(data)
        if self.received > min(MAX_JOB_BYTES, self.size):
            raise StoreError("Mehr Daten als angekündigt")
        if self._z is not None and self.received > BOMB_FLOOR and self.received > BOMB_RATIO * self.compressed:
            raise StoreError(f"Daten lassen sich mehr als {BOMB_RATIO}:1 entpacken (Zip-Bombe?), Upload verworfen")
        self._hash.update(data)
        self._f.write(data)

    def write(self, chunk: bytes) -> None:
        if self.error:
            return
        self.compressed += len(chunk)
        try:
            if self._z is not None:
                # max_length keeps a zip bomb from filling the memory; the lock is taken per
                # megabyte, so a discard never waits long
                with self._lock:
                    self._put(self._z.decompress(chunk, 1 << 20))
                while self._z.unconsumed_tail:
                    with self._lock:
                        self._put(self._z.decompress(self._z.unconsumed_tail, 1 << 20))
            else:
                with self._lock:
                    self._put(chunk)
        except (StoreError, zlib.error) as e:
            self.error = str(e)

    def finish(self) -> None:
        """Close the file and check size and sha256 (raises StoreError)."""
        try:
            if self._z is not None and not self.error:
                try:
                    self._put(self._z.flush())
                except (StoreError, zlib.error) as e:
                    self.error = str(e)
            # Rejected uploads are discarded by the caller. Only persist validated data.
            if self.error:
                raise StoreError(f"Upload fehlerhaft: {self.error}")
            if self.received != self.size:
                raise StoreError(f"Upload unvollständig: {self.received} von {self.size} Bytes")
            if self._hash.hexdigest() != self.sha256:
                raise StoreError("Prüfsumme falsch (sha256): der Auftrag ist beschädigt angekommen")
            self._f.flush()
            os.fsync(self._f.fileno())
        finally:
            self._f.close()

    def discard(self) -> None:
        with self._lock:
            self._closed = True
            try:
                self._f.close()
            except OSError:
                pass


class JobStore:
    def __init__(self, root: str, keep: int = 20):
        self.root = os.path.join(root, "jobs")
        self.keep = keep
        os.makedirs(self.root, exist_ok=True)
        self._state_written: dict[str, float] = {}

    def _dir(self, job_id: str) -> str:
        if not _ID.match(str(job_id)):
            raise StoreError(f"Ungültige Auftragsnummer {job_id!r}")
        return os.path.join(self.root, job_id)

    # ------------------------------------------------------------ a warning that outlives the service
    def leave_note(self, text: str) -> None:
        try:
            atomic_write(self.root + ".warnung", text.encode("utf-8"))
        except OSError:
            pass

    def read_note(self) -> str:
        try:
            with open(self.root + ".warnung", encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def drop_note(self) -> None:
        """Only after somebody has confirmed it."""
        try:
            os.remove(self.root + ".warnung")
        except OSError:
            pass

    # ------------------------------------------------------------ start of the service
    def cleanup_incomplete(self) -> list[str]:
        gone = []
        for name in os.listdir(self.root):
            d = os.path.join(self.root, name)
            if not os.path.isdir(d) or not _ID.match(name):
                continue
            if os.path.exists(os.path.join(d, "upload.part")) or not os.path.exists(os.path.join(d, "meta.json")):
                shutil.rmtree(d, ignore_errors=True)
                gone.append(name)
        return gone

    def mark_interrupted(self) -> list[str]:
        """A job that was running when the service ended is 'unterbrochen'; never resumed by itself."""
        out = []
        for meta in self.list():
            st = self.read_state(meta["id"])
            if st.get("state") == "stoppt":          # stopped by hand just before: over, not "interrupted"
                self.write_state(meta["id"], dict(st, state="abgebrochen"), force=True)
            elif st.get("state") in RUNNING:
                st["state"] = "unterbrochen"
                st["interrupted"] = time.strftime("%Y-%m-%d %H:%M:%S")
                self.write_state(meta["id"], st, force=True)
                out.append(meta["id"])
        return out

    # ------------------------------------------------------------ upload
    def new_upload(self, size: int, sha256: str, compression: str = "zlib") -> Upload:
        if compression not in ("zlib", "none"):
            raise StoreError(f"Unbekannte Kompression {compression!r}")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(sha256)):
            raise StoreError("sha256 fehlt oder ist ungültig")
        if not (0 < int(size) <= MAX_JOB_BYTES):
            raise StoreError(f"Ungültige Größe {size}")
        used = self.used_bytes()
        if used + int(size) > MAX_STORE_BYTES:
            self.prune(keep_bytes=MAX_STORE_BYTES - int(size))
            if self.used_bytes() + int(size) > MAX_STORE_BYTES:
                raise StoreError("Auftragsspeicher voll (2 GB). Alte Aufträge löschen.")
        job_id = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        d = self._dir(job_id)
        os.makedirs(d)
        return Upload(d, job_id, size, sha256, compression)

    def commit(self, up: Upload, meta: dict) -> dict:
        """Upload checked: upload.part becomes job.gcode, meta.json and state.json are written."""
        d = up.folder
        os.replace(up.part, os.path.join(d, "job.gcode"))
        meta = dict(meta, id=up.job_id, sha256=up.sha256, size=up.size,
                    created=meta.get("created") or time.strftime("%Y-%m-%d %H:%M:%S"), created_ts=time.time())
        atomic_write(os.path.join(d, "meta.json"), json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))
        self.write_state(up.job_id, {"state": "geprüft"}, force=True)
        self.prune()
        return meta

    def drop(self, up: Upload) -> None:
        up.discard()
        shutil.rmtree(up.folder, ignore_errors=True)

    # ------------------------------------------------------------ jobs
    def read_lines(self, job_id: str) -> list[str]:
        """The job's G-code, checked against sha256 again (a damaged SD card shows up here)."""
        d = self._dir(job_id)
        meta = self.meta(job_id)
        with open(os.path.join(d, "job.gcode"), "rb") as f:
            data = f.read()
        if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
            raise StoreError("Auftragsdatei auf der Speicherkarte beschädigt (sha256 stimmt nicht)")
        return split_lines(data.decode("utf-8", "replace"))

    def meta(self, job_id: str) -> dict:
        with open(os.path.join(self._dir(job_id), "meta.json"), encoding="utf-8") as f:
            return json.load(f)

    def read_state(self, job_id: str) -> dict:
        try:
            with open(os.path.join(self._dir(job_id), "state.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def write_state(self, job_id: str, state: dict, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and now - self._state_written.get(job_id, -1e9) < STATE_EVERY:
            return False
        self._state_written[job_id] = now
        d = self._dir(job_id)
        if not os.path.isdir(d):
            return False
        atomic_write(os.path.join(d, "state.json"), json.dumps(state, ensure_ascii=False).encode("utf-8"))
        return True

    def list(self) -> list[dict]:
        out = []
        for name in os.listdir(self.root):
            if not _ID.match(name):
                continue
            try:
                out.append(self.meta(name))
            except (OSError, ValueError):
                continue
        out.sort(key=lambda m: (m.get("created_ts", 0), m.get("id", "")))
        return out

    def delete(self, job_id: str) -> None:
        shutil.rmtree(self._dir(job_id), ignore_errors=True)
        self._state_written.pop(job_id, None)

    def used_bytes(self) -> int:
        total = 0
        for name in os.listdir(self.root):
            d = os.path.join(self.root, name)
            if not os.path.isdir(d):
                continue
            for f in os.listdir(d):
                try:
                    total += os.path.getsize(os.path.join(d, f))
                except OSError:
                    pass
        return total

    def prune(self, protect: tuple = (), keep_bytes: int | None = None) -> list[str]:
        """Keep the last `keep` jobs; with keep_bytes also delete the oldest until the rest fits."""
        metas = self.list()
        gone = []
        for m in metas[:max(0, len(metas) - self.keep)]:
            if m["id"] in protect or self.read_state(m["id"]).get("state") in RUNNING:
                continue
            self.delete(m["id"])
            gone.append(m["id"])
        if keep_bytes is not None:
            for m in self.list():
                if self.used_bytes() <= keep_bytes:
                    break
                if m["id"] in protect or self.read_state(m["id"]).get("state") in RUNNING:
                    continue
                self.delete(m["id"])
                gone.append(m["id"])
        return gone
