"""The official image list (the one Raspberry Pi Imager reads). Nothing is pinned: models, image
names, addresses and checksums all come from the list of the day, so the menu still works years later.

Choice: for a model (device tag such as "pi3-64bit") the newest "Raspberry Pi OS Lite" with 64 bit,
else Lite 32 bit, else the Legacy Lite of the same width. Everything else (desktop, other systems)
is ignored: Laserwerk needs no screen on the Pi."""
from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field

OS_LIST_URL = "https://downloads.raspberrypi.com/os_list_imagingutility_v4.json"
USER_AGENT = "Laserwerk-PiSetup/1"


@dataclass
class Model:
    name: str                       # "Raspberry Pi 4"
    tags: list[str]                 # ["pi4-64bit", "pi4-32bit"]
    description: str = ""
    default: bool = False


@dataclass
class ImageInfo:
    name: str
    url: str
    extract_sha256: str
    extract_size: int
    download_size: int
    release_date: str
    init_format: str                # "cloudinit-rpi", "cloudinit" or "systemd"
    devices: list[str] = field(default_factory=list)
    download_sha256: str = ""

    @property
    def file_name(self) -> str:
        return self.url.rstrip("/").rsplit("/", 1)[-1]

    @property
    def cloud_init(self) -> bool:
        return self.init_format.startswith("cloudinit")


def fetch(url: str = OS_LIST_URL, timeout: float = 30.0, opener=None) -> dict:
    """The list as a dict. opener(url, timeout) -> bytes may replace the network (tests)."""
    if opener is not None:
        data = opener(url, timeout)
    else:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
    d = json.loads(data.decode("utf-8") if isinstance(data, bytes) else data)
    if not isinstance(d, dict) or not isinstance(d.get("os_list"), list):
        raise ValueError("Unerwartete Image-Liste (kein os_list)")
    return d


LIST_FILE = "os_list_imagingutility_v4.json"


def fetch_cached(folder: str, fetcher=None) -> tuple[dict, float | None]:
    """The list from the internet, kept as a copy in `folder` (next to the downloaded images). Offline the
    copy is used: returns (list, None) when fresh, (list, time of the copy) when it came from the copy.
    Raises the network error when there is no copy either."""
    path = os.path.join(folder, LIST_FILE)
    try:
        d = (fetcher or fetch)()
    except Exception:
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict) or not isinstance(d.get("os_list"), list):
                raise ValueError("bad copy")
            return d, os.path.getmtime(path)
        except (OSError, ValueError):
            pass
        raise
    try:
        os.makedirs(folder, exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, path)
    except OSError:
        pass
    return d, None


def models(os_list: dict) -> list[Model]:
    out = []
    for m in (os_list.get("imager") or {}).get("devices") or []:
        tags = [t for t in m.get("tags") or [] if isinstance(t, str)]
        if m.get("name") and tags:
            out.append(Model(m["name"], tags, m.get("description", ""), bool(m.get("default"))))
    return out


def _walk(items):
    for it in items or []:
        if not isinstance(it, dict):
            continue
        if it.get("subitems"):
            yield from _walk(it["subitems"])
        elif it.get("url"):
            yield it


def _info(it: dict) -> ImageInfo:
    return ImageInfo(name=it.get("name", ""), url=it["url"], extract_sha256=(it.get("extract_sha256") or "").lower(),
                     extract_size=int(it.get("extract_size") or 0),
                     download_size=int(it.get("image_download_size") or 0),
                     release_date=it.get("release_date", ""), init_format=it.get("init_format") or "systemd",
                     devices=list(it.get("devices") or []),
                     download_sha256=(it.get("image_download_sha256") or "").lower())


def _rank(name: str) -> int | None:
    """Lower is better; None = not a Raspberry Pi OS Lite."""
    n = name.lower()
    if "raspberry pi os" not in n or "lite" not in n:
        return None
    legacy = "legacy" in n
    bits64 = "64-bit" in n or "64 bit" in n
    return (2 if legacy else 0) + (0 if bits64 else 1)


def lite_images(os_list: dict) -> list[ImageInfo]:
    found = []
    for it in _walk(os_list.get("os_list")):
        r = _rank(it.get("name", ""))
        if r is not None and re.match(r"^https://", it.get("url", "")) and it.get("extract_sha256"):
            found.append((r, _info(it)))
    found.sort(key=lambda x: (x[0], x[1].release_date), reverse=False)
    return [i for _, i in found]


def choose(os_list: dict, model_tags: list[str] | str) -> ImageInfo:
    """The best Lite image for the model. model_tags: the model's tags or one tag."""
    tags = [model_tags] if isinstance(model_tags, str) else list(model_tags)
    cands = []
    for r, it in ((_rank(i.name), i) for i in lite_images(os_list)):
        if any(t in it.devices for t in tags):
            cands.append((r, it))
    if not cands:
        raise LookupError("Kein passendes Raspberry Pi OS Lite für dieses Modell in der Liste")
    best = min(r for r, _ in cands)
    same = [it for r, it in cands if r == best]
    same.sort(key=lambda i: i.release_date, reverse=True)
    return same[0]


def human_size(n: int) -> str:
    if n >= 1 << 30:
        return f"{n / (1 << 30):.1f} GB".replace(".", ",")
    return f"{n / (1 << 20):.0f} MB"
