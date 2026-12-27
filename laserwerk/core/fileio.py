"""Safe saving: write into a side file next to the target, then swap it in.
If anything fails while writing, the old file stays exactly as it was."""
from __future__ import annotations

import contextlib
import os
import tempfile


@contextlib.contextmanager
def atomic_path(path: str):
    """Yields a temporary path in the same folder; on success it replaces `path`."""
    folder = os.path.dirname(os.path.abspath(path)) or "."
    base = os.path.basename(path)
    fd, tmp = tempfile.mkstemp(prefix=f".{base}.", suffix=".tmp", dir=folder)
    os.close(fd)
    try:
        yield tmp
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def write_text(path: str, text: str) -> None:
    with atomic_path(path) as tmp:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())


def write_new(path: str, text: str) -> str:
    """Write a file that must never replace another one (backups): a taken name gets _1, _2 ... Returns the path,
    once the text has been read back from the disk."""
    stem, ext = os.path.splitext(path)
    n = 0
    while True:
        p = path if n == 0 else f"{stem}_{n}{ext}"
        try:
            f = open(p, "x", encoding="utf-8", newline="")
        except FileExistsError:
            n += 1
            continue
        with f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        with open(p, encoding="utf-8", newline="") as f:
            if f.read() != text:
                raise OSError(f"Die Sicherung {p} ist nicht vollständig.")
        return p
