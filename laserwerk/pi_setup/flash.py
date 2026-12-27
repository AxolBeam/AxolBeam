"""Writing a real card (Windows). Writing to a whole disk needs administrator rights, so the window
starts this module once elevated ("Windows asks: Do you want to allow ...?"):

    python -m laserwerk.pi_setup.flash <job.json>

job.json (written by the window): disk (number, size, serial, name as the user confirmed it), image
path, image info, boot files. The helper
  1. checks again that the disk is still that card and still a removable card (never a system disk),
  2. empties the partition table (Clear-Disk, else diskpart clean),
  3. unpacks the image onto the disk, checks the sha256 and reads the card back,
  4. mounts the boot partition and writes the boot files (customize.apply).
Progress and errors go to <job>.status.json; the window polls it. A file <job>.cancel stops it."""
from __future__ import annotations

import ctypes
import json
import os
import string
import subprocess
import sys
import threading
import time
import traceback

from . import customize, disks, writer
from .images import ImageInfo


class Status:
    def __init__(self, path: str):
        self.path = path
        self.d = {"stage": "start", "done": 0, "total": 0, "error": "", "finished": False, "boot": "", "log": []}
        self._last = 0.0

    def set(self, force: bool = False, **kw) -> None:
        self.d.update(kw)
        now = time.monotonic()
        if force or now - self._last > 0.3:
            self._last = now
            # The GUI can hold the destination open briefly on Windows. Losing
            # one progress update must never abort writing or verifying the card.
            final = self.d["finished"]
            if not self._publish(self.path, 8 if final else 3) and final:
                # Each job owns a fresh directory. Publish its result separately
                # if the last progress file is still locked.
                self._publish(self.path + ".result", 8)

    def _publish(self, path: str, attempts: int) -> bool:
        tmp = path + ".tmp"
        for attempt in range(attempts):
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.d, f, ensure_ascii=False)
                os.replace(tmp, path)
                return True
            except PermissionError:
                if attempt + 1 < attempts:
                    time.sleep(0.025)
            except OSError:
                break
        return False

    def log(self, line: str) -> None:
        self.d["log"].append(line)
        self.set(force=True)


def read_status(path: str) -> dict:
    result = _read_file(path + ".result")
    if result.get("finished"):
        return result
    return _read_file(path)


def _read_file(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _ps(script: str, timeout: float = 120) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=timeout, creationflags=flags)


def _clear(number: int, st: Status) -> None:
    r = _ps(f"Clear-Disk -Number {number} -RemoveData -RemoveOEM -Confirm:$false")
    if r.returncode == 0:
        return
    st.log("Clear-Disk ging nicht, nehme diskpart: " + (r.stderr or r.stdout).strip()[:200])
    script = os.path.join(os.path.dirname(st.path), "diskpart.txt")
    with open(script, "w", encoding="ascii") as f:
        f.write(f"select disk {number}\nclean\nexit\n")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(["diskpart", "/s", script], capture_output=True, text=True, timeout=120,
                       creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError("Karte ließ sich nicht leeren: " + (r.stdout or r.stderr).strip()[-300:])


def _boot_letter(number: int, st: Status) -> str:
    """Drive letter of partition 1 (FAT, "bootfs") after writing; assigns one if Windows did not."""
    for attempt in range(20):
        _ps("Update-HostStorageCache", timeout=60)
        r = _ps(f"(Get-Partition -DiskNumber {number} -PartitionNumber 1 -ErrorAction SilentlyContinue).DriveLetter")
        letter = (r.stdout or "").strip()[:1]
        if letter and letter in string.ascii_letters and os.path.exists(f"{letter}:\\cmdline.txt"):
            return letter.upper()
        if attempt in (3, 8):
            _ps(f"Get-Partition -DiskNumber {number} -PartitionNumber 1 | Add-PartitionAccessPath -AssignDriveLetter")
        time.sleep(1.5)
    raise RuntimeError("Die Startpartition der Karte erscheint nicht als Laufwerk. Karte einmal ab- und "
                       "anstecken und den Schritt wiederholen.")


def job_opener(path, flags):
    if os.name != "nt" or flags & os.O_CREAT:
        return os.open(path, flags | getattr(os, "O_TEMPORARY", 0), 0o600)
    # Share delete with the writer without asking the elevated reader to delete a file.
    import ctypes
    import msvcrt
    from ctypes import wintypes as wt
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
    create.restype = wt.HANDLE
    handle = create(path, 0x80000000, 7, None, 3, 0x80, None)
    if handle == wt.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)


def run(job_path: str) -> int:
    with open(job_path, encoding="utf-8", opener=job_opener) as f:
        job = json.load(f)
    st = Status(job_path[:-5] + ".status.json" if job_path.endswith(".json") else job_path + ".status.json")
    cancel = threading.Event()
    cancel_file = job_path + ".cancel"

    def watch():
        while not cancel.is_set():
            if os.path.exists(cancel_file):
                cancel.set()
            time.sleep(0.3)
    threading.Thread(target=watch, daemon=True).start()
    try:
        want = disks.Disk(**job["disk"])
        now = next((d for d in disks.all_disks() if d.number == want.number), None)
        if now is None or not disks.same_disk(now, want) or not disks.is_card(now):
            raise RuntimeError("Die gewählte Karte ist nicht mehr dieselbe (abgezogen oder getauscht). "
                               "Nichts geschrieben.")
        info = ImageInfo(**job["info"])
        st.set(force=True, stage="clear")
        _clear(want.number, st)
        time.sleep(1.0)

        def prog(stage, done, total):
            st.set(stage=stage, done=done, total=total)
        writer.write(job["image"], want.path, info, progress=prog, cancel=cancel, device=True)
        st.set(force=True, stage="boot")
        letter = _boot_letter(want.number, st)
        customize.apply(f"{letter}:\\", job["files"])
        st.set(force=True, stage="done", boot=letter, finished=True)
        return 0
    except writer.Cancelled:
        st.set(force=True, error="Abgebrochen. Die Karte ist jetzt leer und muss neu beschrieben werden.",
               finished=True)
        return 2
    except Exception as e:  # noqa: BLE001
        st.log(traceback.format_exc()[-1500:])
        st.set(force=True, error=str(e) or e.__class__.__name__, finished=True)
        return 1


def launch_elevated(job_path: str) -> bool:
    """Start this module with admin rights (one Windows question). False if the user said no."""
    if sys.platform != "win32":
        raise RuntimeError("Karten schreiben geht nur unter Windows")
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        alt = exe[:-11] + "python.exe"
        exe = alt if os.path.exists(alt) else exe
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    params = f'-m laserwerk.pi_setup.flash "{job_path}"'
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, root, 0)
    return rc > 32


if __name__ == "__main__":
    sys.exit(run(sys.argv[1]))
