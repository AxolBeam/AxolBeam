""
from __future__ import annotations

import os
import threading

_lock = threading.Lock()
_before: tuple | None = None     # ready(): (the owner before,) when a mark was there already
_owner: object = None       # the job the mark belongs to; None: a danger, which only the user takes away


def path() -> str:
    base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
    return os.path.join(base, "beam_unknown")


def _write(what: str) -> None:
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    with open(path(), "w", encoding="utf-8") as f:
        f.write(what)
        f.flush()
        os.fsync(f.fileno())


def put(job: bool, owner: object = None) -> None:
    """Raises OSError when it cannot be written."""
    global _owner
    with _lock:
        _owner = owner                      # first: from here on the job before cannot take it away
        _write("job" if job else "beam")


def ready(owner: object, wanted, job: bool = True) -> None:
    """The slow part ahead of a start: the mark is written while the start is still being checked, hand_on() then gives
    it to the job without touching the disk. wanted(): asked under the lock, False when the start is off again. A mark
    that is there already stays (it is also the one of a job whose end nobody has proved). job: False for a dot or Fire.
    Raises OSError."""
    global _owner, _before
    with _lock:
        if not wanted():
            return
        there = os.path.exists(path())
        old = _owner
        if not there:
            _write("job" if job else "beam")
        _owner, _before = owner, (old,) if there else None


def release(owner: object) -> None:
    """The start did not come: as before ready()."""
    global _owner, _before
    with _lock:
        if owner is None or owner is not _owner:
            return
        if _before is not None:
            _owner = _before[0]
        else:
            try:
                os.remove(path())
            except OSError:
                pass                            # stays: the next start of the program asks, that is the safe side
            _owner = None
        _before = None


def hand_on(owner: object, job: object) -> bool:
    """From the checked start to its job, without a look at the disk. False: there is no mark of this start."""
    global _owner, _before
    with _lock:
        if owner is None or owner is not _owner:
            return False
        _owner, _before = job, None
        return True


def get() -> str:
    """"job" (a job was cut off), "beam" or "" (no danger open). A mark that cannot be read is one all the same."""
    # A concurrent reader would keep the file open on Windows. The confirmed
    # off must be able to remove its own mark once that reader is done.
    with _lock:
        if not os.path.exists(path()):
            return ""
        try:
            with open(path(), encoding="utf-8") as f:
                return "job" if f.read().strip() == "job" else "beam"
        except (OSError, UnicodeDecodeError):
            return "beam"


def clear(owner: object = None) -> None:
    """owner: that job is over and takes only its own mark away. Without: the user has looked."""
    global _owner
    with _lock:
        if owner is not None and owner is not _owner:
            return
        try:
            os.remove(path())
        except FileNotFoundError:
            pass
        _owner = None
