"""Camera list with sources, lens calibration and workspace alignments,
kept in ~/.axolbeam/cameras.json; single cameras export to .lwcam files.

Roles
  overview  fixed above the bed ("Overhead"); one of them is the main camera
  head      moves with the laser head (endoscope)
  other     live picture only (side camera, any further device)

A camera has one lens calibration (camera/lens.py, independent of where the
camera hangs) and any number of workspace alignments, each made at one
material height. For a given plate thickness the matching alignment is used,
or two are interpolated, or a single one is corrected via the camera height.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from urllib.parse import urlsplit
from dataclasses import asdict, dataclass, field, fields

import numpy as np

from . import orient as OR
from .calib import HeadCalibration, OverviewCalibration

def config_dir() -> str:
    """Read at every use: a test (or a second program) that sets AXOLBEAM_CONFIG after this
    module was imported must never write into the user's real ~/.axolbeam."""
    from axolbeam import profile_dir
    return profile_dir()


CONFIG_DIR = config_dir()      # kept for old imports; use config_dir()
USER_OVERVIEW_CALIB = os.environ.get("AXOLBEAM_TEST_CALIB", "")
ROLES = {"overview": "Overhead", "head": "Head", "other": "Other"}


def lens_tag(lens: dict | None, orient: dict | None = None) -> tuple[str, dict | None]:
    """Fingerprint of the lens an alignment was fitted with, and the lens itself in compact form
    (no corner lists). "LAM" = the alignment's own one-parameter lens term (no chessboard lens).
    The fingerprint does not depend on Rotate/Mirror: it is taken on the untouched picture."""
    if not lens:
        return "LAM", None
    L = {k: lens[k] for k in ("model", "size", "K", "D") if k in lens}
    L["orient"] = OR.orient_of(lens.get("orient", orient))
    try:
        raw = OR.lens_to(L, {"rotate": 0, "mirror": False})
    except ValueError:
        raw = L
    key = json.dumps([raw.get("model"), list(raw["size"]), np.round(np.array(raw["K"], float), 3).tolist(),
                      np.round(np.array(raw.get("D", []), float), 7).tolist()])
    return "L" + hashlib.sha1(key.encode()).hexdigest()[:10], L


STALE_MM = 1.5     # an alignment that cannot be fitted to the current lens better than this: realign
LEGACY_WARN_MM = 0.8   # old alignment of unknown lens with a fit rest above this: recommend realigning


def default_settings() -> dict:
    return {"mirror": False, "rotate": 0, "brightness": 0, "contrast": 0,
            "warmup": 3, "preview_fps": 10, "exposure": None, "focus": None, "white_balance": None}


HEAD_CENTRE = (0.2, 0.2, 0.8, 0.8)   # head camera without lens data: the middle 60 % on each side


def _lens_key(lens: dict | None):
    """What makes two lenses the same for the pictures (model, size, camera matrix, distortion, and the turn of the
    pictures it was made on: the same numbers on pictures turned another way are another correction)."""
    if not lens:
        return None
    return (lens.get("model"), tuple(lens.get("size") or ()), repr(lens.get("K")), repr(lens.get("D")),
            repr(lens.get("orient")))


def _unknown_orient(alignments) -> list:
    """Head measuring-ins that do not say how the picture was turned then: marked, so that they are asked about."""
    return [{**a, "orient_unknown": "ask"} if "mm_per_px" in a and "orient" not in a and "orient_unknown" not in a
            else a for a in alignments]


@dataclass
class CameraConfig:
    name: str
    kind: str                     # "overview", "head" or "other"
    source: str                   # dshow:<name>[@WxH], endoskop, http://..., rtsp://..., file:<path>
    calib: dict | None = None     # legacy single alignment (Phase 3); migrated into `alignments`
    adjust: tuple = (0.0, 0.0)    # Adjust Overlay: X / Y shift in mm
    park: bool = True             # overview: move the head out of the picture first
    main: bool = False            # the main overview camera (preview always through it)
    include: bool = True          # "eye": part of the combined overlay
    lens: dict | None = None      # lens calibration (lens.py)
    alignments: list = field(default_factory=list)
    cam_height: float = 0.0       # lens above the bed (mm), 0 = unknown
    nadir: tuple | None = None    # bed point below the lens (from two alignments)
    interpolate: bool = True      # Interpolate Alignment Height
    overlay_size: tuple = (0.0, 0.0)   # Overlay Width / Height in mm, 0 = work area
    settings: dict = field(default_factory=default_settings)
    usable: tuple | None = None   # head camera: usable region (x0, y0, x1, y1) as image fractions
    focus_height: float | None = None  # head camera: Z for a sharp picture
    pose: dict | None = None      # camera position computed from lens + alignment (pose.py)
    marks: dict | None = None     # fixed frame marks for the slip check (drift.py)

    def tile_region(self) -> tuple | None:
        ""
        drawn = None if self.usable is None else tuple(self.usable)
        if self.kind == "head" and not self.lens:
            return drawn or HEAD_CENTRE
        if self.kind == "head" and self.lens.get("measured"):
            try:                                    # small board: beyond where it was seen the lens is guessed
                seen = tuple((self.lens_now() or self.lens)["measured"])
            except (ValueError, KeyError):
                seen = tuple(self.lens["measured"])
            if drawn is None:
                return seen
            both = (max(drawn[0], seen[0]), max(drawn[1], seen[1]), min(drawn[2], seen[2]), min(drawn[3], seen[3]))
            area = max(0.0, both[2] - both[0]) * max(0.0, both[3] - both[1])
            # a small region drawn on purpose counts; one that lies mostly outside was drawn for something else
            return both if area >= 0.5 * (drawn[2] - drawn[0]) * (drawn[3] - drawn[1]) else seen
        return drawn

    def __post_init__(self):
        self.adjust = tuple(self.adjust)
        self.overlay_size = tuple(self.overlay_size)
        if self.nadir is not None:
            self.nadir = tuple(self.nadir)
        if self.usable is not None:
            self.usable = tuple(self.usable)
        st = default_settings()
        st.update(self.settings or {})
        self.settings = st
        if self.calib:                       # migrate the Phase-3 single calibration
            c = dict(self.calib)
            if c.get("lens") and not self.lens:
                self.lens = c.get("lens")
            c.pop("lens", None)
            if self.kind == "overview" and "C" in c:
                if c.get("cam_height") and not self.cam_height:
                    self.cam_height = float(c["cam_height"])
                c.pop("cam_height", None)
                self.alignments.append({**c, "height": 0.0, "name": "Übernommen", "date": ""})
            elif self.kind == "head" and "mm_per_px" in c:
                self.alignments.append({**c, "height": 0.0, "name": "Übernommen", "date": ""})
            self.calib = None
        # lens and alignments remember the Rotate/Mirror they were made with (N-15); older ones
        # were made with the settings stored beside them
        here = OR.orient_of(self.settings)
        if self.lens and "orient" not in self.lens:
            self.lens = {**self.lens, "orient": here}
        for a in self.alignments:
            if (self.kind == "overview" and "C" in a) or (self.kind == "head" and "mm_per_px" in a):
                a.setdefault("orient", dict(here))
        # every alignment remembers the lens it was fitted with (H1). Older files do not say:
        # a lens term of its own (LAM) means it was made without the chessboard lens (calib.json
        # of the old overview tool, "Übernommen"); otherwise it was used with the current lens.
        if self.kind == "overview":
            cur_id, cur_l = lens_tag(self.lens, here)
            for a in self.alignments:
                if "C" in a and "lens_id" not in a:
                    if abs(float(a.get("LAM", 0.0) or 0.0)) > 0 or not self.lens:
                        a["lens_id"], a["lens_used"] = "LAM", None
                    else:
                        a["lens_id"], a["lens_used"] = cur_id, cur_l
                        # no fingerprint and no points: it may have been made with an earlier lens
                        # (N-M6). Its own fit rest is the only trace left: above STALE_MM it is
                        # treated as made with another lens, above LEGACY_WARN_MM a new alignment
                        # is recommended.
                        rest = a.get("rms_mm")
                        if rest is not None and float(rest) > LEGACY_WARN_MM:
                            a["rebased"] = {"from": "unbekannt", "how": "Prüfung", "rest_mm": round(float(rest), 3),
                                            "date": time.strftime("%Y-%m-%d %H:%M")}
                            a["stale"] = float(rest) > STALE_MM
            self.rebase_alignments()

    # ---------------------------------------------------------------- state
    def is_calibrated(self) -> bool:
        return bool(self.lens)

    def is_aligned(self) -> bool:
        return bool(self.alignments)

    def orient(self) -> dict:
        return OR.orient_of(self.settings)

    def set_role(self, kind: str) -> None:
        """Another role. An alignment fits only its role: it is put aside and comes back with the role, so
        a wrong click loses no calibration."""
        if kind == self.kind:
            return
        kept = self.settings.setdefault("role_alignments", {})
        if self.alignments:
            # a head measuring-in holds only for the lens it was made with: it is kept together with that lens
            kept[self.kind] = ({"alignments": self.alignments, "lens": repr(_lens_key(self.lens))}
                               if self.kind == "head" else self.alignments)
        self.kind = kind
        back = kept.pop(kind, [])
        if kind == "head":


            same = isinstance(back, dict) and back.get("lens") == repr(_lens_key(self.lens))
            back = list(back.get("alignments") or []) if same else []
        self.alignments = back if kind != "head" else _unknown_orient(back)
        if kind != "overview":
            self.main = False
        self.rebase_alignments()

    def set_lens(self, lens: dict | None, settings: dict | None = None, bed=None) -> list[str]:
        """Store a lens made on pictures turned with `settings` (default: the camera's own).
        Alignments made with another lens are fitted to the new one (rebase_alignments); returns
        the notes about that. `bed`: (width, height) in mm, for alignments without stored points."""
        old = self.lens
        self.lens = None if not lens else {**lens, "orient": OR.orient_of(settings or self.settings)}
        return self.lens_changed(old) + self.rebase_alignments(bed)

    def lens_changed(self, old: dict | None) -> list[str]:
        ""
        if _lens_key(old) == _lens_key(self.lens):
            return []
        self.settings.get("role_alignments", {}).pop("head", None)     # a head measuring-in put aside is void too
        if self.kind == "head" and self.alignments:
            self.alignments = []
            return ["Neue Linse der Kopfkamera: bitte die Kopfkamera neu einmessen."]
        return []

    # ------------------------------------------------- lens of the alignments
    def rebase_alignments(self, bed=None) -> list[str]:
        """Fit every overview alignment that was made with another lens to the current one (H1).
        With the clicked points stored the fit is the same as a new alignment from those clicks;
        older alignments are converted through their own mapping (bed grid -> raw pixel with the
        old lens -> fitted with the new lens). An alignment that does not fit the new lens
        (rest > STALE_MM) is marked "stale": the camera position is not computed from it, the
        user is asked to realign. Returns German notes for the changed alignments."""
        if self.kind != "overview":
            return []
        here = self.orient()
        cur_id, cur_l = lens_tag(self.lens, here)
        notes = []
        for a in self.alignments:
            if "C" not in a or a.get("lens_id", cur_id) == cur_id:
                continue
            old_id = a.get("lens_id")
            try:
                how, rest, vals = self._refit(a, bed)
                stale = rest > STALE_MM
                a["rebased"] = {"from": old_id, "how": how, "rest_mm": round(rest, 3),
                                "date": time.strftime("%Y-%m-%d %H:%M")}
            except Exception as e:  # noqa: BLE001 - lens for another picture size etc.
                stale, vals = True, None
                a["rebased"] = {"from": old_id, "how": "fehlgeschlagen", "error": str(e),
                                "date": time.strftime("%Y-%m-%d %H:%M")}
            a["stale"] = bool(stale)
            if not stale:
                a.update(vals)
                a["lens_id"], a["lens_used"] = cur_id, cur_l
            # a stale alignment keeps its own lens (lens_used / LAM): the overlay stays as it was
            # before the new lens, but no camera position is computed from it
            notes.append(self._align_note(a))
        return notes

    def _refit(self, a: dict, bed) -> tuple[str, float]:
        o = OR.orient_of(a.get("orient") or self.orient())
        old = OverviewCalibration.from_dict(a)
        old.lens = OR.lens_to(a["lens_used"], o) if a.get("lens_used") else None
        w, h = int(round(2 * old.C[0])), int(round(2 * old.C[1]))
        new_lens = OR.lens_to(self.lens, o) if self.lens else None
        if new_lens:
            from .lens import scaled
            scaled(new_lens, w, h)                          # other aspect ratio: ValueError
        if a.get("pts_raw") and a.get("pts_bed") and len(a["pts_raw"]) >= 4:
            raw, bedp = np.asarray(a["pts_raw"], float), np.asarray(a["pts_bed"], float)
            how = "Klickpunkte"
        else:
            box = a.get("bed_box") or ([0.0, 0.0, float(bed[0]), float(bed[1])] if bed else None)
            if box:
                xs, ys = np.meshgrid(np.linspace(box[0], box[2], 13), np.linspace(box[1], box[3], 13))
                bedp = np.c_[xs.ravel(), ys.ravel()]
                raw = old.bed_to_raw(bedp, 0.0)
            else:                                           # bed unknown: middle of the picture
                xs, ys = np.meshgrid(np.linspace(0.25 * w, 0.75 * w, 13), np.linspace(0.2 * h, 0.8 * h, 13))
                raw = np.c_[xs.ravel(), ys.ravel()]
                bedp = old.raw_to_bed(raw)
            ok = np.isfinite(raw).all(1) & np.isfinite(bedp).all(1) & (raw[:, 0] >= 0) & (raw[:, 1] >= 0) \
                & (raw[:, 0] < w) & (raw[:, 1] < h)
            raw, bedp = raw[ok], bedp[ok]
            if len(raw) < 6:
                raise ValueError("Ausrichtung liegt nicht im Bild")
            how = "umgerechnet"
        new = OverviewCalibration.fit(raw, bedp, (w, h), lens=new_lens)
        err = np.hypot(*(new.raw_to_bed(raw) - bedp).T)
        d = new.to_dict()
        vals = {"H": d["H"], "H_bed_to_img": d["H_bed_to_img"], "LAM": d["LAM"]}
        if how == "Klickpunkte":
            vals["rms_mm"] = new.rms_mm
            return how, float(new.rms_mm), vals
        return how, float(err.max()), vals

    def lens_for(self, a: dict, lens_now: dict | None = None) -> dict | None:
        """The lens to use with alignment `a` (already turned to the current orientation): the
        current lens, or for a stale alignment the one it was made with (None = its LAM term)."""
        if a.get("stale"):
            return OR.lens_to(a["lens_used"], self.orient()) if a.get("lens_used") else None
        return self.lens_now() if lens_now is None else lens_now

    @staticmethod
    def _align_note(a: dict) -> str:
        r = a.get("rebased") or {}
        name = a.get("name", "")
        if a.get("source_size") and not a.get("stale"):
            sz = a["source_size"]
            return (f"Ausrichtung „{name}“ wurde auf einem Bild mit {sz[0]} × {sz[1]} gemacht, die Kamera liefert "
                    "jetzt ein anderes Format (anderer Bildausschnitt, einige mm Abweichung möglich): bitte neu ausrichten.")
        if a.get("stale") and r.get("how") == "Prüfung":
            return (f"Ausrichtung „{name}“ ist älter, wohl mit einer früheren Linse gemacht, und passt nur auf "
                    f"{r.get('rest_mm', 0):.1f} mm. Die Kamerahöhe lässt sich daraus nicht berechnen: bitte neu "
                    "ausrichten.")
        if a.get("stale"):
            why = r.get("error") or (f"Abweichung bis {r.get('rest_mm', 0):.1f} mm" if r else "")
            return (f"Ausrichtung „{name}“ wurde mit einer anderen Linse gemacht und passt nicht zur jetzigen"
                    + (f" ({why})" if why else "") + ". Sie gilt vorerst wie bisher, die Kamerahöhe lässt sich "
                    "daraus aber nicht berechnen: bitte neu ausrichten.")
        if r.get("how") == "Prüfung":
            return (f"Ausrichtung „{name}“ ist älter (Linse unbekannt) und passt nur auf {r.get('rest_mm', 0):.1f} mm – "
                    "zur Sicherheit neu ausrichten.")
        if r.get("how") == "Klickpunkte":
            return f"Ausrichtung „{name}“ aus ihren Klickpunkten mit der neuen Linse neu gerechnet."
        if r:
            return (f"Ausrichtung „{name}“ (andere Linse) auf die neue Linse umgerechnet, Rest "
                    f"{r.get('rest_mm', 0):.1f} mm.")
        return ""

    def mark_other_size(self, w: int, h: int) -> None:
        """Alignments made on a picture of another size than the source now delivers (N-21: an older
        720p source moved to 4K): the scaled result differs by a few mm, so they are flagged
        ('source_size' = size they were made with) and the user is asked to realign."""
        for a in self.alignments:
            if "C" in a and (abs(2 * float(a["C"][0]) - w) > 2 or abs(2 * float(a["C"][1]) - h) > 2):
                a["source_size"] = [int(round(2 * float(a["C"][0]))), int(round(2 * float(a["C"][1])))]

    def stale_alignments(self) -> list[dict]:
        return [a for a in self.alignments if "C" in a and a.get("stale")]

    def alignment_note(self) -> str:
        """Empty, or what happened to alignments made with another lens (stale ones first)."""
        al = sorted((a for a in self.alignments if "C" in a and (a.get("stale") or a.get("rebased") or a.get("source_size"))),
                    key=lambda a: not a.get("stale"))
        return " ".join(t for t in (self._align_note(a) for a in al) if t)

    def lens_now(self) -> dict | None:
        """The lens for pictures taken with the current Rotate/Mirror (converted if needed)."""
        return OR.lens_to(self.lens, self.orient())

    def orientation_note(self) -> str:
        """Empty, or a sentence saying that lens / alignments were made with another Rotate/Mirror."""
        here = self.orient()
        parts = []
        if self.lens and not OR.same(self.lens.get("orient"), here):
            parts.append(f"Linse ({OR.describe(self.lens.get('orient'))})")
        if self.kind == "overview" and any("orient" in a and not OR.same(a["orient"], here)
                                           for a in self.alignments):
            parts.append("Ausrichtung")
        if self.marks and not OR.same(self.marks.get("orient"), here):
            parts.append("feste Marken (neu einmessen)")
        if not parts:
            return ""
        return (f"{' und '.join(parts)} bei anderer Drehung/Spiegelung gemacht, jetzt {OR.describe(here)}: "
                "AxolBeam rechnet Linse und Ausrichtung um.")

    @staticmethod
    def plane_z(a: dict) -> float:
        """Height of an alignment's surface above the bare bed: material + support (honeycomb)."""
        return float(a.get("height", 0.0)) + float(a.get("bed_offset", 0.0))

    def add_alignment(self, cal, height: float, name: str = "", bed_offset: float = 0.0, bed=None) -> None:
        """Store an alignment for one material height; the same height replaces the old one.
        `bed_offset`: how far the support (honeycomb) lay above the bare bed at the time."""
        d = cal.to_dict() if hasattr(cal, "to_dict") else dict(cal)
        used = d.pop("lens", None)
        d.pop("cam_height", None)
        d.update({"height": float(height), "name": name or f"{height:g} mm",
                  "date": time.strftime("%Y-%m-%d %H:%M")})
        d["orient"] = self.orient()
        if self.kind == "overview":
            d["bed_offset"] = float(bed_offset)
            if "C" in d:
                d["lens_id"], d["lens_used"] = lens_tag(used, self.orient())
                pts = getattr(cal, "points", None)
                if pts and len(pts[0]) >= 4:
                    d["pts_raw"], d["pts_bed"] = [list(map(float, p)) for p in pts[0]], \
                        [list(map(float, p)) for p in pts[1]]
                    b = np.asarray(pts[1], float)
                    d["bed_box"] = [float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 0].max()),
                                    float(b[:, 1].max())]
                d.pop("stale", None)
                d.pop("rebased", None)
        z = self.plane_z(d)
        self.alignments = [a for a in self.alignments if abs(self.plane_z(a) - z) > 1e-6]
        self.alignments.append(d)
        self.alignments.sort(key=self.plane_z)
        if self.kind == "overview":
            self.rebase_alignments(bed)     # e.g. a calib.json of the old tool while a lens exists

    # -------------------------------------------------------- calibrations
    def overview(self, thickness: float = 0.0, bed_offset: float = 0.0, *, preview_stale: bool = False) -> OverviewCalibration | None:
        """Mapping for a plate of `thickness` mm lying on a support `bed_offset` mm above the
        bare bed (honeycomb): matching alignment, interpolation between two, or one corrected
        through the camera height. Lens and alignments follow the current Rotate/Mirror."""
        if self.kind != "overview" or not self.alignments:
            return None
        here = self.orient()
        lens = self.lens_now()
        # Old overlays are available only to a caller explicitly previewing them.
        al = sorted((OR.alignment_to(a, here) for a in self.alignments
                     if preview_stale or not a.get("stale")), key=self.plane_z)
        if not al:
            return None
        hs = [self.plane_z(a) for a in al]
        thickness = float(thickness) + float(bed_offset)
        pick = next(((a, h) for a, h in zip(al, hs) if abs(h - thickness) < 1e-6), None)
        if pick is None and self.interpolate and len(al) >= 2 and hs[0] <= thickness <= hs[-1] \
                and not any(a.get("stale") for a in al):
            i = max(j for j in range(len(hs)) if hs[j] <= thickness)
            a0, a1 = al[i], al[min(i + 1, len(al) - 1)]
            h0, h1 = hs[i], hs[min(i + 1, len(al) - 1)]
            t = 0 if h1 == h0 else (thickness - h0) / (h1 - h0)
            c0, c1 = OverviewCalibration.from_dict(a0), OverviewCalibration.from_dict(a1)
            H0 = np.array(c0.H) / c0.H[2][2]
            H1 = np.array(c1.H) / c1.H[2][2]
            return OverviewCalibration(c0.C, c0.LAM * (1 - t) + c1.LAM * t, (H0 * (1 - t) + H1 * t).tolist(),
                                       c0.rms_mm, lens, 0.0)
        if pick is None:   # nearest alignment, corrected by the camera height
            j = int(np.argmin([abs(h - thickness) for h in hs]))
            pick = (al[j], hs[j])
        a, h = pick
        c = OverviewCalibration.from_dict(a)
        c.lens = self.lens_for(a, lens)
        c.cam_height = (self.cam_height - h) if self.cam_height > h else 0.0
        c.nadir_xy = self.nadir
        c.surface = thickness - h
        return c

    def head_look(self) -> HeadCalibration | None:
        """Only for a scan to look at, while the head is not measured in: scale and turn out of its lens, offset 0.
        Never stored and never in head(), so nothing that aligns can use it."""
        return None if self.head() is not None else self.turn_and_scale()

    def turn_and_scale(self) -> HeadCalibration | None:
        """Scale and turn of the straightened head picture out of the lens measuring, offset 0. Never to be stored."""
        if self.kind != "head" or not self.lens or not OR.same(self.lens.get("orient"), self.orient()):
            return None
        from .head_lens import look_calibration
        return look_calibration(self.lens)

    def head_turned(self) -> bool:
        """The head was measured in with another Rotate/Mirror, or nobody knows with which: its scale, turn and offset
        do not hold for the pictures of now. The measuring-in is kept, turned back it holds again."""
        a = self.alignments[-1] if self.kind == "head" and self.alignments else None
        return bool(a) and (bool(a.get("orient_unknown"))
                            or "orient" in a and not OR.same(a["orient"], self.orient()))

    def head_orient_open(self) -> bool:
        """The measuring-in was stored before AxolBeam noted how the picture was turned, and nobody was asked yet."""
        return self.kind == "head" and bool(self.alignments) and self.alignments[-1].get("orient_unknown") == "ask"

    def answer_head_orient(self, as_now: bool) -> None:
        """The answer of the user: measured in with the picture turned as now, or not (then: measure in again)."""
        for a in self.alignments if self.kind == "head" else []:
            if a.get("orient_unknown"):
                if as_now:
                    a.pop("orient_unknown")
                    a["orient"] = self.orient()
                else:
                    a["orient_unknown"] = "no"

    def head(self) -> HeadCalibration | None:
        if self.kind != "head" or not self.alignments or self.head_turned():
            return None
        return HeadCalibration.from_dict(self.alignments[-1])

    # ------------------------------------------------------------------ io
    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("calib", None)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "CameraConfig":
        known = {f.name for f in fields(cls)}
        d = {k: v for k, v in d.items() if k in known}
        if d.get("kind") == "head":
            d["alignments"] = _unknown_orient(d.get("alignments") or [])
            if d.get("calib"):
                d["calib"] = _unknown_orient([d["calib"]])[0]
        return cls(**d)

    def export(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"axolbeam_camera": 1, "camera": self.to_dict()}, f, indent=1)

    @classmethod
    def import_file(cls, path: str) -> "CameraConfig":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if "camera" not in d:
            raise ValueError("Keine AxolBeam-Kameradatei")
        return cls.from_dict(d["camera"])


@dataclass
class CameraStore:
    cameras: list[CameraConfig] = field(default_factory=list)
    path: str = ""
    stream_on: bool = False
    stream_port: int = 8090
    stream_lan: bool = False
    park_xy: tuple | None = None          # photo position; None = X0 / Y max
    return_head: bool = False
    update_on_connect: bool = False
    overlay_bw: bool = False              # Default Overlay Image: black and white
    record_interval: float = 5.0
    preview_ppm: float = 2.0              # Preview Quality: pixels per mm of the rectified overlay
    bed_offset: float = 0.0               # support (honeycomb) above the bare bed, mm
    drift_check: bool = True              # check the fixed frame marks on every overview photo

    OPTIONS = ("stream_on", "stream_port", "stream_lan", "park_xy", "return_head", "update_on_connect",
               "overlay_bw", "record_interval", "preview_ppm", "bed_offset", "drift_check")

    @classmethod
    def load(cls, path: str | None = None) -> "CameraStore":
        st = cls(path=path or os.path.join(config_dir(), "cameras.json"))
        if os.path.exists(st.path):
            with open(st.path, encoding="utf-8") as f:
                data = json.load(f)
            for d in data.get("cameras", []):
                c = CameraConfig.from_dict(d)
                if c.source == "dshow:4K AutoFocus Webcam":          # older default without a size
                    c.source += "@3840x2160"
                    c.mark_other_size(3840, 2160)
                if c.name == "Übersicht (4K)":
                    c.name = "Übersichtskamera"
                st.cameras.append(c)
            for k in cls.OPTIONS:
                if k in data:
                    setattr(st, k, tuple(data[k]) if k == "park_xy" and data[k] else data[k])
        else:
            st.cameras = default_cameras()
            st.save()
        st.ensure_main()
        return st

    def ensure_main(self) -> None:
        ov = [c for c in self.cameras if c.kind == "overview"]
        mains = [c for c in ov if c.main]
        for c in self.cameras:
            if c.kind != "overview":
                c.main = False
        if ov and len(mains) != 1:
            for c in ov:
                c.main = False
            (mains[0] if mains else ov[0]).main = True

    def main(self) -> CameraConfig | None:
        self.ensure_main()
        return next((c for c in self.cameras if c.kind == "overview" and c.main), None)

    def select_connection(self, spec: str) -> bool:
        """Switch only confirmed USB/Pi pairs in this device profile."""
        remote = spec.startswith("lwpi://")
        if not remote and not re.fullmatch(r"COM\d+|/dev/(ttyUSB|ttyACM)\d+", spec, re.I):
            return False
        host = urlsplit(spec).hostname if remote else None
        changes = []
        targets = set()
        for cam in self.cameras:
            usb = cam.settings.get("usb_source", "")
            pi = cam.settings.get("pi_stream", "")
            target = cam.source
            if (usb.startswith(("dshow:", "endoskop")) and pi.startswith("http://")
                    and cam.source in (usb, pi) and cam.kind in ("overview", "head")):
                if remote and urlsplit(pi).hostname != host:
                    return False
                target = pi if remote else usb
            key = target.split("@", 1)[0] if target.startswith("dshow:") else target
            if key in targets:
                return False
            targets.add(key)
            if target != cam.source:
                changes.append((cam, cam.source, target))
        if not changes:
            return False
        for cam, _, target in changes:
            cam.source = target
        try:
            self.save()
        except Exception:
            for cam, old, _ in changes:
                cam.source = old
            raise
        return True

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        data = {"cameras": [c.to_dict() for c in self.cameras]}
        data.update({k: getattr(self, k) for k in self.OPTIONS})
        # A failed write during a connection change must not truncate calibration data.
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(self.path),
                                          prefix=".cameras-", delete=False)
        try:
            with tmp:
                json.dump(data, tmp, indent=1)
            os.replace(tmp.name, self.path)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


def default_cameras() -> list[CameraConfig]:
    """A missing device bundle must never import another laser's calibration."""
    return []


def estimate_camera_height(cal_a: OverviewCalibration, h_a: float, cal_b: OverviewCalibration, h_b: float,
                           image_size, n: int = 9):
    """Camera height above the bed and the nadir point from two alignments made
    at different material heights. A pixel shows surface point X_a (height h_a)
    and X_b (height h_b) on the same ray: (X_a - N)(H - h_b) = (X_b - N)(H - h_a),
    linear in H and N. Returns (H, (nx, ny))."""
    w, h = image_size
    xs, ys = np.meshgrid(np.linspace(0.1 * w, 0.9 * w, n), np.linspace(0.1 * h, 0.9 * h, n))
    px = np.c_[xs.ravel(), ys.ravel()]
    A, b = [], []
    Xa, Xb = cal_a.raw_to_bed(px), cal_b.raw_to_bed(px)
    dh = h_b - h_a
    for (xa, ya), (xb, yb) in zip(Xa, Xb):
        A.append([xa - xb, dh, 0]); b.append(xa * h_b - xb * h_a)
        A.append([ya - yb, 0, dh]); b.append(ya * h_b - yb * h_a)
    sol, *_ = np.linalg.lstsq(np.array(A), np.array(b), rcond=None)
    return float(sol[0]), (float(sol[1]), float(sol[2]))
