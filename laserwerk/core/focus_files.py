"""Extract named macros only. No profile import, evaluation or device access."""
import json
from pathlib import Path
import re


def read_macros(path):
    path = Path(path)
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError
    text = raw.decode("utf-8-sig")
    out = []

    def add(name, code):
        if (isinstance(name, str) and isinstance(code, str) and code.strip()
                and len(code) <= 4096 and len(out) < 100):
            out.append((" ".join(name.split())[:100] or path.stem, code.strip().replace("\r\n", "\n").replace("\r", "\n")))

    ext = path.suffix.lower()
    if ext in (".txt", ".nc", ".gc", ".gcode"):
        add(path.stem, text)
    elif ext in (".lbdev", ".json", ".yaml", ".yml"):
        if ext in (".yaml", ".yml"):
            import yaml
            try:
                # Refuse aliases, custom tags and multi-document profiles.
                if any(isinstance(tok, (yaml.tokens.AliasToken, yaml.tokens.TagToken))
                       for tok in yaml.scan(text)):
                    raise ValueError
                data = yaml.safe_load(text)
            except yaml.YAMLError as exc:
                raise ValueError from exc
        else:
            data = json.loads(text)
        if isinstance(data, dict) and "DeviceList" in data:
            for dev in data["DeviceList"]:
                fields = dev.get("Settings", {})
                for key, code in fields.items():
                    if re.fullmatch(r"Macro[0-9]+_Content", key):
                        name = fields.get(key[:-7] + "Label", key)
                        add(f"{dev.get('DisplayName', '')} · {name}", code)
        elif isinstance(data, dict) and "machine" in data:
            for rec in data["machine"].get("macros", {}).values():
                code = rec.get("code")
                if isinstance(code, list) and rec.get("enabled", True) is True:
                    add(rec.get("name", ""), "\n".join(code))
        else:
            for rec in data if isinstance(data, list) else [data]:
                # Legacy Laserwerk collections have no purpose. The cycle is
                # always checked separately, regardless of type or label.
                if rec.get("purpose", "surface_focus") == "surface_focus":
                    add(rec.get("label", ""), rec.get("content"))
    if not out:
        raise ValueError
    return out


def compare_cuts(entries, lift):
    """Compare only complete, matching cycles from one device. For display only."""
    from decimal import Decimal
    from fractions import Fraction
    from .material import macro_extra

    def steps(code):
        return [" ".join(s.split()) for line in code.splitlines()
                if (s := line.partition(";")[0].strip().upper())]

    def parts(label):
        device, _, name = label.rpartition(" · ")
        return device, name.strip().casefold()

    surfaces = [(parts(label)[0], steps(code)) for label, code in entries
                if parts(label)[1] in ("engrave", "gravieren", "gravur")
                and macro_extra(code, lift) is not None]
    if len(surfaces) != 1:
        return [], None
    device, surface = surfaces[0]
    rows = []
    factors = set()
    complete = True
    for label, code in entries:
        group, name = parts(label)
        if group != device or not re.match(r"(cut|schnitt|schneiden)\b", name):
            continue
        thickness = re.fullmatch(r"(?:cut|schnitt|schneiden)\s+(\d{1,3}(?:[.,]\d{1,2})?)\s*mm", name)
        seq = steps(code)
        if len(surface) == 3:
            match = len(seq) == 3 and seq[:2] == surface[:2]
            index = 2
        else:
            match = len(seq) == 8 and seq[:6] == surface[:6] and seq[-1] == "G90"
            index = 6
        depth = re.fullmatch(r"(?:G91 +)?G0?1 +Z-([0-9]{1,3}(?:[.][0-9]{1,3})?)(?: +F[0-9]+)?", seq[index]) if match else None
        if not thickness or not depth:
            complete = False
            continue
        mm = Decimal(thickness[1].replace(",", "."))
        dz = Decimal(depth[1])
        if not 0 < dz <= mm:
            complete = False
            continue
        rows.append((float(mm), float(dz)))
        factors.add(Fraction(dz) / Fraction(mm))
    uniform = complete and len(factors) == 1 and len({mm for mm, _ in rows}) >= 2
    return sorted(set(rows)), float(factors.pop()) if uniform else None
