"""Manufacturer information for display only. Never apply it to motion settings."""
import re
from dataclasses import dataclass, replace

from .model_references import REFERENCES


@dataclass(frozen=True)
class Model:
    name: str
    area: str
    focus: str
    source: str
    axis: str = ""
    method: str = ""


MODELS = {
    "olm3-10": Model("Ortur Laser Master 3 · LU2-10A", "400 × 400", "unknown",
                  "https://ortur.net/pages/support-olm3"),
    "olm3-20": Model("Ortur Laser Master 3 · LU3-20A", "400 × 380", "unknown",
                  "https://ortur.net/pages/support-olm3"),
    "olm3-40": Model("Ortur Laser Master 3 · LU3-40A", "400 × 380", "unknown",
                  "https://ortur.net/pages/support-olm3"),
    "vision20": Model("WeCreat Vision 20 W", "420 × 290", "auto",
                  "https://wecreat.com/products/wecreat-vision"),
    "p2s": Model("xTool P2S", "600 × 305", "sensor",
                  "https://support.xtool.com/article/1144"),
    "mk2": Model("Roly LaserMATIC Mk2 10 W", "", "gauge",
                  "https://rolyautomation.com/products/replacement-focus-gauge-for-original-lasermatic10", "manual", "spacer"),
    "ts2-10": Model("TwoTrees TS2 10 W", "", "probe",
                  "https://eu.twotrees3d.com/pages/faqs", "head", "probe"),
    "ts2-20": Model("TwoTrees TS2 20 W", "", "probe",
                  "https://eu.twotrees3d.com/pages/faqs", "head", "probe"),
    "s30": Model("SCULPFUN S30 Pro 10 W", "380 × 385", "gauge",
                  "https://www.sculpfun.com/products/sculpfun-s30-pro-laser-engraving-machine-10w", "manual", "spacer"),
    "d1": Model("xTool D1 Pro", "", "lever",
                  "https://support.xtool.com/article/849", "manual", "spacer"),
    "s1": Model("xTool S1", "", "pin",
                  "https://support.xtool.com/article/1670"),
    "falcon": Model("Creality Falcon2 40 W", "", "gauge",
                  "https://www.crealityfalcon.com/products/falcon2-40w-laser-engraver-and-cutter-for-sale?variant=50302352064809", "manual", "spacer"),
    "swift": Model("AtomStack Swift", "", "gauge",
                  "https://wiki.atomstack.com/en/swift/usage", "manual", "spacer"),
    "kraft": Model("AtomStack Kraft", "", "auto",
                  "https://wiki.atomstack.com/en/Kraft/usage"),
}


def _merge_references():
    # Keep existing device IDs, recognition rules and focus choices. An optical
    # distance, gauge or manufacturer's Z offset is never a probe correction.
    for key, entry in REFERENCES.items():
        area = " × ".join(f"{n:g}" for n in entry.get("area", ()))
        if key in MODELS:
            if area:
                MODELS[key] = replace(MODELS[key], area=area)
        else:
            MODELS[key] = Model(entry["name"], area, entry.get("focus", "unknown"), entry["source"])


_merge_references()


def suggestions(identity: str) -> list[str]:
    """Only explicit model IDs in discovery data, never dimensions or a user name."""
    text = re.sub(r"[^a-z0-9]+", " ", identity.lower()).strip()
    def has(pattern):
        return re.search(r"\b(?:" + pattern + r")\b", text)

    if has(r"ts ?2"):
        watts = re.findall(r"\b([0-9]+) ?w\b", text)
        return [k for k in ("ts2-10", "ts2-20") if not watts or k[4:] in watts]
    if has(r"olm ?3|laser ?master ?3") and not has("le|lite|pro"):
        return [k for k in ("olm3-10", "olm3-20", "olm3-40")
                if not has(r"lu[0-9]+ ?[0-9]+a") or has("lu" + ("2" if k == "olm3-10" else "3") + " ?" + k[-2:] + "a")]
    patterns = {
        "vision20": "we ?creat vision 20 ?w", "p2s": "x ?tool p2s",
        "mk2": "lasermatic mk ?2 10 ?w", "s30": "s30 pro 10 ?w",
        "d1": "x ?tool d1 pro", "s1": "x ?tool s1", "falcon": "falcon ?2 40 ?w",
        "swift": "atom ?stack swift", "kraft": "atom ?stack kraft",
    }
    return [key for key, pattern in patterns.items() if has(pattern)]
