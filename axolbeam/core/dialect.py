"""G-code for the controller kinds of a device profile (stage 13.2 - 13.4).

The generator writes GRBL 1.1. This last step adapts it:
* grbl_m3: no M4 (laser mode without dynamic power) -> M3
* marlin: M3 only, S within the profile's S max (usually 255), no GRBL '$' lines
* smoothie: S as a fraction 0..1
* Custom GCode of the profile replaces laser on/off and air on/off."""
from __future__ import annotations

import re

FIRMWARES = {
    "grbl": "GRBL 1.1",
    "grblhal": "grblHAL",
    "fluidnc": "FluidNC",
    "grbl_m3": "GRBL-M3 (ohne M4)",
    "grbl_lpc": "GRBL-LPC",
    "marlin": "Marlin",
    "smoothie": "Smoothieware",
}
# kinds of the reference program Laserwerk does not drive (shown, not selectable)
LATER = ("Ruida", "K40 (Lihuiyu)", "Galvo (EZCAD)", "Trocen", "TopWisdom", "GCode Galvo", "Epilog", "xTool",
         "ACCELaser", "EZCad3")
GRBL_LIKE = ("grbl", "grblhal", "fluidnc", "grbl_m3", "grbl_lpc")
LIVE = GRBL_LIKE                 # these Laserwerk can drive directly; the others: file output
_S = re.compile(r"S(-?\d+(?:\.\d+)?)")


# lines whose S is laser power: moves, laser on/off and continuation lines of a move.
# Not G4 S (dwell seconds), M106 S (fan), comments.
_POWER_LINE = re.compile(r"^(?:(?:G0*[0123]|M0*[345])(?!\d)|[XYZAFS][-+.\d])")


def _scale_s(line: str, s_max: float) -> str:
    """S of the code part (not inside ( ) or after ;) as a fraction 0..1."""
    code, sep, comment = line.partition(";")
    parts = re.split(r"(\([^)]*\))", code)
    for i in range(0, len(parts), 2):
        parts[i] = _S.sub(lambda m: f"S{min(1.0, max(0.0, float(m.group(1)) / s_max)):.4f}".rstrip("0").rstrip(".")
                          if float(m.group(1)) else "S0", parts[i])
    return "".join(parts) + sep + comment


SMOOTHIE_SCALE = 1000.0      # Smoothieware: the generator works on 0..1000, adapt() turns it into 0..1


def s_max_for(dev) -> float:
    """The S scale the generator should use for this device (whole numbers are exact enough)."""
    if dev is not None and (getattr(dev, "firmware", "grbl") or "grbl") == "smoothie":
        return SMOOTHIE_SCALE
    return float(getattr(dev, "s_max", 1000.0) or 1000.0)


_G0 = re.compile(r"^G0(?!\d)")
_G123 = re.compile(r"^G[123](?!\d)")
_SV = re.compile(r"S(-?[\d.]+)")


def _with_word(t: str, word: str) -> str:
    """Append a word to a G-code line, before a trailing ; or ( comment."""
    k = min([i for i in (t.find(";"), t.find("(")) if i >= 0], default=len(t))
    return (t[:k].rstrip() + " " + word + (" " + t[k:] if k < len(t) else "")).rstrip()


def _marlin(lines: list[str], mode: str) -> list[str]:
    """Marlin laser output. GRBL switches the beam off on G0 by itself; Marlin only does in
    inline mode, so travel is made explicit:
    * inline: the first 'M3/M4 S..' becomes 'M3 I' (inline power, Marlin LASER_POWER_INLINE),
      every G0 gets S0, burns carry S on G1/G2/G3.
    * m3: before every travel 'M5', before a burn after a travel 'M3 S<power>', and a new
      'M3 S<power>' at every power change inside a stroke (tab power, grayscale): in this
      mode Marlin takes the power from M3 only, not from the S of a G1.
    The same switched form serves an own Laser-on code (see adapt)."""
    if mode == "inline" and not any(_G123.match(l.strip()) for l in lines):
        return lines            # no moves (fire button, single commands): M3 S.. stays as it is
    out, s_cur, on, inline_set = [], 0.0, False, False
    s_on = None            # m3: the power of the last M3 written while on
    noted = False
    s_inline = None        # inline: the power Marlin holds now (G0 S0 sets 0, a G1 without S keeps it)
    for l in lines:
        t = l.strip()
        if t.startswith(";") or not t:
            out.append(l)
            continue
        m = _SV.search(t)
        if re.match(r"^M[34](?!\d)", t):
            if m:
                s_cur = float(m.group(1))
            if mode == "inline":
                if not inline_set:
                    out.append("M3 I")
                    inline_set = True
                continue
            out.append(l)
            on = s_cur > 0
            s_on = s_cur if on else None
            continue
        if re.match(r"^M5(?!\d)", t):
            on = False
            out.append(l)
            continue
        if _G0.match(t):
            if mode == "inline":
                out.append(_SV.sub("S0", t) if m else _with_word(t, "S0"))
                s_inline = 0.0
            else:
                if on:
                    out.append("M5")
                    on = False
                out.append(_SV.sub("", t).rstrip())
            continue
        if _G123.match(t):
            if m:
                s_cur = float(m.group(1))
            if mode == "m3":
                if s_cur > 0 and not on:
                    out.append(f"M3 S{s_cur:g}")
                    on, s_on = True, s_cur
                elif s_cur > 0 and s_on != s_cur:
                    if not noted:
                        out.append("; Leistungswechsel in der Strecke: je Wechsel ein eigener Laser-an-Befehl "
                                   "(Marlin hält dabei kurz an; für Bilder und Brücken besser Inline)")
                        noted = True
                    out.append(f"M3 S{s_cur:g}")
                    s_on = s_cur
                elif s_cur <= 0 and on:
                    out.append("M5")
                    on = False
            elif mode == "inline":
                if not m and s_inline != s_cur:   # after a travel (S0) the burn must name its power again
                    out.append(_with_word(t, f"S{s_cur:g}"))
                    s_inline = s_cur
                    continue
                s_inline = s_cur
            out.append(l)
            continue
        out.append(l)
    return out


def adapt(lines: list[str], dev) -> list[str]:
    if dev is None:
        return lines
    fw = getattr(dev, "firmware", "grbl") or "grbl"
    s_max = s_max_for(dev)
    on, off = getattr(dev, "cmd_laser_on", ""), getattr(dev, "cmd_laser_off", "")
    a_on, a_off = getattr(dev, "cmd_air_on", ""), getattr(dev, "cmd_air_off", "")
    air = (getattr(dev, "air_command", "M7") or "M7").strip()
    on = on if (on or "").strip() else ""
    # An own Laser-on code is written wherever the laser switches on or changes power, for every
    # Marlin kind and wherever it carries {power}: then the output is switched per stroke (like
    # Marlin M3), the code comes before every burn and at every power change, the Laser-off code
    # before every travel. Without {power} on GRBL it only replaces the one 'M3/M4 S0' at the start.
    switched = bool(on) and (fw == "marlin" or "{power}" in on)
    if switched:
        lines = _marlin(lines, "m3")
    elif fw == "marlin":
        lines = _marlin(lines, getattr(dev, "marlin_power", "inline") or "inline")
    out = []

    def fmt_power(v: float) -> str:
        return f"{v / s_max:g}" if fw == "smoothie" else f"{v:g}"

    def next_power(i):
        """{power} in the own Laser-on code: S of the next burn (G1/G2/G3 with S > 0), as output."""
        for k in range(i + 1, len(lines)):
            u = lines[k].strip()
            mm = _SV.search(u.split(";")[0]) if _G123.match(u) else None
            if mm and float(mm.group(1)) > 0:
                v = float(mm.group(1))
                return f"{v / s_max:g}" if fw == "smoothie" else f"{v:g}"
            if re.match(r"^M5(?!\d)", u):
                break
        return "0"

    for i, l in enumerate(lines):
        t = l.strip()
        if fw in ("grbl_m3", "marlin", "smoothie") and t.startswith("M4"):
            l = "M3" + l.strip()[2:]
            t = l
        if fw == "marlin" and t.startswith("$"):
            out.append(f"; {t} entfällt (Marlin kennt keine $-Befehle)")
            continue
        if fw == "smoothie" and _POWER_LINE.match(t):
            l = _scale_s(l, s_max)
        if switched:
            mo = re.fullmatch(r"M[34](?: S(-?[\d.]+))?", t)
            if mo:
                v = float(mo.group(1) or 0)
                if v > 0:            # switch on / new power: the own code with this power
                    out.extend(x.replace("{power}", fmt_power(v)) for x in on.splitlines() if x.strip())
                continue             # 'M3 S0' at the start: the laser is switched on per stroke
        if on and re.fullmatch(r"M[34] S0", t):
            pw = next_power(i) if "{power}" in on else ""
            out.extend(x.replace("{power}", pw) for x in on.splitlines() if x.strip())
            continue
        if off and t in ("M5 S0", "M5"):
            out.extend(x for x in off.splitlines() if x.strip())
            continue
        if a_on and t == air:
            out.extend(x for x in a_on.splitlines() if x.strip())
            continue
        if a_off and t == "M9":
            out.extend(x for x in a_off.splitlines() if x.strip())
            continue
        out.append(l)
    return out
