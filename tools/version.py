"""Reject mismatched versions or builds with no public destination."""
from pathlib import Path
import re
import tomllib

root = Path(__file__).resolve().parents[1]
v = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
if not re.fullmatch(r"\d+\.\d+\.\d+b\d+", v) or f'__version__ = "{v}"' not in (root/"laserwerk/__init__.py").read_text(encoding="utf-8"):
    raise SystemExit("Check beta version")
if 'COMMUNITY_URL = ""' in (root/"laserwerk/gui/ui14.py").read_text(encoding="utf-8"):
    raise SystemExit("No public project configured")
print("v"+v.replace("b","-beta."))
