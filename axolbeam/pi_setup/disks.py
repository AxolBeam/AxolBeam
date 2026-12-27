"""Removable cards the PC sees. Only USB / SD / MMC disks that are neither the boot nor the system disk,
and between 1 GB and 512 GB, are ever offered: a hard disk cannot be picked by mistake."""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field

MIN_SIZE = 1 << 30
MAX_SIZE = 512 << 30
CARD_BUSES = {"usb", "sd", "mmc"}

_PS_LIST = (
    "$ErrorActionPreference='SilentlyContinue';"
    "Get-Disk | ForEach-Object { $d=$_; [pscustomobject]@{"
    "Number=$d.Number; FriendlyName=$d.FriendlyName; SerialNumber=$d.SerialNumber; Size=[int64]$d.Size;"
    "BusType=[string]$d.BusType; IsBoot=[bool]$d.IsBoot; IsSystem=[bool]$d.IsSystem; IsOffline=[bool]$d.IsOffline;"
    "Letters=@(Get-Partition -DiskNumber $d.Number | Where-Object DriveLetter | ForEach-Object {[string]$_.DriveLetter})"
    "} } | ConvertTo-Json -Depth 3 -Compress")


@dataclass
class Disk:
    number: int
    name: str
    size: int
    bus: str
    serial: str = ""
    letters: list[str] = field(default_factory=list)
    is_boot: bool = False
    is_system: bool = False

    @property
    def path(self) -> str:
        return rf"\\.\PhysicalDrive{self.number}"

    def label(self) -> str:
        from .images import human_size
        lw = ", ".join(f"{x}:" for x in self.letters)
        return f"{self.name or 'Wechseldatenträger'} – {human_size(self.size)}" + (f" ({lw})" if lw else "")


def is_card(d: Disk) -> bool:
    return (not d.is_boot and not d.is_system and d.bus.lower() in CARD_BUSES
            and MIN_SIZE <= d.size <= MAX_SIZE)


def parse_windows(text: str) -> list[Disk]:
    text = (text or "").strip()
    if not text:
        return []
    raw = json.loads(text)
    if isinstance(raw, dict):
        raw = [raw]
    out = []
    for r in raw:
        letters = r.get("Letters") or []
        if isinstance(letters, str):
            letters = [letters]
        out.append(Disk(number=int(r.get("Number")), name=(r.get("FriendlyName") or "").strip(),
                        size=int(r.get("Size") or 0), bus=str(r.get("BusType") or ""),
                        serial=(r.get("SerialNumber") or "").strip(), letters=[str(x) for x in letters if x],
                        is_boot=bool(r.get("IsBoot")), is_system=bool(r.get("IsSystem"))))
    return out


def all_disks(runner=None) -> list[Disk]:
    """Every disk (also the system disk) - for the safety check. runner(cmd) -> stdout (tests)."""
    if runner is None:
        if sys.platform != "win32":
            return []
        runner = _run_ps
    return parse_windows(runner(_PS_LIST))


def cards(runner=None) -> list[Disk]:
    return [d for d in all_disks(runner) if is_card(d)]


def same_disk(a: Disk, b: Disk) -> bool:
    """Still the card the user confirmed? (number, size and serial number unchanged)"""
    return a.number == b.number and a.size == b.size and a.serial == b.serial and a.name == b.name


def _run_ps(script: str) -> str:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, text=True, timeout=60, creationflags=flags)
    return r.stdout
