"""Download, unpack, check and write an image.

download()  into <config>/pi_images (kept for the next card; a half download is a .part file)
verify()    unpacks once without writing and compares the sha256 from the list (marker file .ok)
write()     unpacks onto the target and checks the sha256 again; a card is read back afterwards.
            The target is a disk (\\\\.\\PhysicalDriveN, needs admin rights: see flash.py) or a
            plain file - the tests write into a file, never onto a card."""
from __future__ import annotations

import gzip
import hashlib
import lzma
import os
import threading
import urllib.request

from .images import USER_AGENT, ImageInfo

CHUNK = 4 << 20                 # 4 MiB, a multiple of every sector size
SECTOR = 512


class Cancelled(Exception):
    pass


class ChecksumError(Exception):
    pass


def cache_dir() -> str:
    from axolbeam import profile_dir
    base = profile_dir()
    return os.path.join(base, "pi_images")


def _tick(progress, stage: str, done: int, total: int) -> None:
    if progress is not None:
        progress(stage, done, total)


def _check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled("abgebrochen")


def download(info: ImageInfo, folder: str | None = None, progress=None, cancel=None, opener=None) -> str:
    """The packed image in folder (loaded only once). opener(url) -> file-like (tests)."""
    folder = folder or cache_dir()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, info.file_name)
    if os.path.exists(path) and (not info.download_size or os.path.getsize(path) == info.download_size):
        return path
    part = path + ".part"
    if opener is not None:
        src = opener(info.url)
    else:
        src = urllib.request.urlopen(urllib.request.Request(info.url, headers={"User-Agent": USER_AGENT}),
                                     timeout=60)
    h = hashlib.sha256()
    done = 0
    try:
        with src, open(part, "wb") as out:
            while True:
                _check(cancel)
                b = src.read(1 << 20)
                if not b:
                    break
                out.write(b)
                h.update(b)
                done += len(b)
                _tick(progress, "download", done, info.download_size or done)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    if info.download_sha256 and h.hexdigest() != info.download_sha256:
        os.remove(part)
        raise ChecksumError("Download beschädigt (Prüfsumme passt nicht). Bitte noch einmal laden.")
    if info.download_size and done != info.download_size:
        os.remove(part)
        raise ChecksumError(f"Download unvollständig ({done} von {info.download_size} Bytes)")
    os.replace(part, path)
    return path


def open_unpacked(path: str):
    low = path.lower()
    if low.endswith(".xz"):
        return lzma.open(path, "rb")
    if low.endswith(".gz"):
        return gzip.open(path, "rb")
    return open(path, "rb")


def _marker(path: str) -> str:
    return path + ".ok"


def verify(path: str, info: ImageInfo, progress=None, cancel=None) -> None:
    """Unpack without writing and compare the checksum (once; afterwards a marker file says so)."""
    mk = _marker(path)
    try:
        with open(mk, encoding="utf-8") as f:
            if f.read().strip() == info.extract_sha256:
                return
    except OSError:
        pass
    h = hashlib.sha256()
    done = 0
    with open_unpacked(path) as src:
        while True:
            _check(cancel)
            b = src.read(CHUNK)
            if not b:
                break
            h.update(b)
            done += len(b)
            _tick(progress, "verify", done, info.extract_size or done)
    if info.extract_sha256 and h.hexdigest() != info.extract_sha256:
        raise ChecksumError("Image beschädigt (Prüfsumme passt nicht). Datei löschen und neu laden: " + path)
    with open(mk, "w", encoding="utf-8") as f:
        f.write(info.extract_sha256)


def write(path: str, target: str, info: ImageInfo, progress=None, cancel=None, device: bool = False,
          read_back: bool = True) -> int:
    """Unpack path onto target. device=True: a disk (sector-aligned writes, read back afterwards).
    Returns the number of image bytes written."""
    h = hashlib.sha256()
    done = 0
    mode = "r+b" if device else "wb"
    first = None
    with open_unpacked(path) as src, open(target, mode, buffering=0) as out:
        while True:
            _check(cancel)
            b = src.read(CHUNK)
            if not b:
                break
            h.update(b)
            n = len(b)
            if device and n % SECTOR:
                b = b + bytes(SECTOR - n % SECTOR)
            if device and first is None:
                # The card has been cleared. Keep the MBR unpublished until readback
                # finishes so Windows cannot add files to the FAT volume mid-check.
                first, b = b[:SECTOR], b[SECTOR:]
                out.seek(SECTOR)
            if b and out.write(b) != len(b):
                raise OSError("Incomplete image write")
            done += n
            _tick(progress, "write", done, info.extract_size or done)
        if info.extract_sha256 and h.hexdigest() != info.extract_sha256:
            raise ChecksumError("Beim Entpacken stimmte die Prüfsumme nicht. Die Karte ist unbrauchbar, bitte neu schreiben.")
        if device:
            if first is None:
                raise ChecksumError("Empty disk image")
            os.fsync(out.fileno())
            if read_back:
                _verify_body(out, first, done, h.hexdigest(), progress, cancel)
            _check(cancel)
            out.seek(0)
            if out.write(first) != len(first):
                raise OSError("Incomplete partition table write")
            os.fsync(out.fileno())
            if read_back:
                out.seek(0)
                if out.read(SECTOR) != first:
                    raise ChecksumError("Partition table readback failed")
                _tick(progress, "readback", done, done)
    return done


def _verify_body(f, first, size, sha256, progress, cancel):
    """Hash the original MBR plus every byte read back from the same open device.
    The MBR itself is compared byte for byte immediately after the final write."""
    h = hashlib.sha256(first[:size])
    left = size - min(size, len(first))
    f.seek(len(first))
    while left > 0:
        _check(cancel)
        want = min(CHUNK, left)
        rd = want + (-want) % SECTOR
        b = f.read(rd)
        if len(b) != rd:
            break
        h.update(b[:want])
        left -= want
        _tick(progress, "readback", size - left - len(first), size)
    if left or h.hexdigest() != sha256:
        raise ChecksumError("Die Karte liest nicht zurück, was geschrieben wurde (Karte defekt oder gefälscht?).")
