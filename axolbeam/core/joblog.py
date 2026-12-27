"""Job log: one line per job in ~/.laserwerk/jobs.csv (plan 9.13)."""
from __future__ import annotations

import csv
import os

FIELDS = ["start", "end", "file", "seconds", "estimated", "cut_mm", "result", "device"]


def path() -> str:
    base = os.environ.get("LASERWERK_CONFIG") or os.path.join(os.path.expanduser("~"), ".laserwerk")
    return os.path.join(base, "jobs.csv")


def append(row: dict) -> None:
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    new = not os.path.exists(p)
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, delimiter=";")
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in FIELDS})


def read() -> list[dict]:
    p = path()
    if not os.path.exists(p):
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter=";"))
