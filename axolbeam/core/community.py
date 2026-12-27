"""Only allow listed diagnostics and project-owned destinations."""
import platform
import re
from urllib.parse import urlencode

from .. import __version__
from .laser_models import MODELS


def diagnostics(model_id, language, qt, transport, firmware=""):
    model = MODELS.get(model_id)
    fw = firmware if re.fullmatch(r"(?i)(?:grbl(?:hal|_m3|_lpc)?|fluidnc|marlin|smoothie(?:ware)?)(?: [0-9.]{1,8}[a-z]?)?", firmware) else "—"
    os_name = platform.system()
    release = platform.release().split("-")[0]
    return (f"AxolBeam {__version__} · {os_name} {release} · {language}\n"
            f"Python {platform.python_version()} · Qt {qt}\n"
            f"{transport} · {model.name if model else '—'} · Firmware {fw}")


def version_key(tag):
    m = re.fullmatch(r"v?(\d{1,5})\.(\d{1,5})\.(\d{1,5})(?:(?:-beta\.|b)(\d{1,5}))?", tag)
    if m:
        return (*map(int, m.groups()[:3]), int(m[4]) if m[4] else 100000)


def newer(releases):
    if not isinstance(releases, list):
        raise ValueError()
    found = {}
    for item in releases:
        if not isinstance(item, dict) or item.get("draft") is not False:
            continue
        tag = item.get("tag_name")
        if isinstance(tag, str) and tag.startswith("v") and (k := version_key(tag)):
            found[k] = tag
    if not found:
        raise ValueError()
    return found[max(found)] if max(found) > version_key(__version__) else ""


def issue_url(base, report):
    return base + "/issues/new?" + urlencode({"title": "[Beta] ", "body": report})
