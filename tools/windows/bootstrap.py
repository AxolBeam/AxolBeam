"""Load pinned optional libraries in an isolated Windows runtime."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
LOCK = (HERE / "windows-lock.json").read_bytes()
KEY = hashlib.sha256(LOCK).hexdigest()
CACHE = Path(os.environ["LOCALAPPDATA"]) / "AxolBeam" / "Libraries" / KEY


def fetch(item, path):
    if not item["url"].startswith("https://files.pythonhosted.org/"):
        raise ValueError("Unexpected package source")
    digest = hashlib.sha256()
    with urllib.request.urlopen(item["url"], timeout=90) as response, path.open("wb") as target:
        while chunk := response.read(1024 * 512):
            if target.tell() + len(chunk) > item["size"]:
                raise ValueError("Unexpected file size")
            digest.update(chunk)
            target.write(chunk)
    if path.stat().st_size != item["size"] or digest.hexdigest() != item["sha256"]:
        raise ValueError("Package checksum mismatch")


def prepare(cache=CACHE):
    if (cache / ".ready").is_file():
        return
    cache.parent.mkdir(parents=True, exist_ok=True)
    wheels = json.loads(LOCK)
    with tempfile.TemporaryDirectory(dir=cache.parent) as temp:
        dest = Path(temp) / "packages"
        archive = Path(temp) / "package.whl"
        for index, item in enumerate(wheels, 1):
            print(f"{index}/{len(wheels)}  {item['url'].split('/')[-1].split('-')[0]}", flush=True)
            fetch(item, archive)
            with zipfile.ZipFile(archive) as wheel:
                for entry in wheel.infolist():
                    name = entry.filename
                    if name.startswith("/") or ".." in name.split("/") or ":" in name or "\\" in name:
                        raise ValueError("Unexpected package path")
                    if not name.split("/")[0].endswith(".data"):
                        wheel.extract(entry, dest)
        (dest / ".ready").write_text(KEY, encoding="ascii")
        try:
            dest.rename(cache)
        except OSError:
            if not (cache / ".ready").is_file():
                raise


if __name__ == "__main__":
    mode = sys.argv.pop(1)
    if mode == "check":
        sys.exit(0 if (CACHE / ".ready").is_file() else 1)
    if mode == "prepare":
        prepare()
    else:
        sys.path.append(str(CACHE))
        if mode == "test":
            runpy.run_path(str(HERE / "smoke.py"), run_name="__main__")
        elif mode == "app":
            from axolbeam.gui.app import main
            sys.exit(main())
