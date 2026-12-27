"""Where the overview camera hangs, from the lens calibration and one workspace alignment.

The lens calibration knows the camera matrix K (focal length, principal point); an alignment
knows the homography H from a plane of known height (the burned pattern) to ideal pixels. With
K known, H fixes the full camera pose (solvePnP on points of that plane): rotation R and
position. From the position follow the two numbers the height correction needs:

* camera height above the bare bed (mm) = alignment plane height + height above that plane
* nadir: the bed point straight below the lens (X/Y in mm)

Both are exact for any tilt: a point on a surface s mm above the bed is seen on the ray through
the lens, i.e. where the bed point N + (P - N) * H / (H - s) would be (OverviewCalibration.lift).
So once the pose is known, any plate thickness and any honeycomb height are just a different s.
"""
from __future__ import annotations

import math
import time

import numpy as np


def _grid_pixels(w: float, h: float, n: int = 9) -> np.ndarray:
    xs, ys = np.meshgrid(np.linspace(0.1 * w, 0.9 * w, n), np.linspace(0.1 * h, 0.9 * h, n))
    return np.c_[xs.ravel(), ys.ravel()]


def camera_pose(cal, plane_z: float = 0.0) -> dict:
    """Pose of the camera from one alignment `cal` (OverviewCalibration with a chessboard lens,
    already for the current Rotate/Mirror). `plane_z`: height of the aligned surface above the
    bare bed. Returns {"height", "nadir", "tilt_deg", "rms_px", "plane_z", "R", "centre"}.
    Raises ValueError with a German reason."""
    import cv2
    if not cal.lens:
        raise ValueError("Ohne Linsenkalibrierung ist die Brennweite unbekannt: die Kamerahöhe lässt sich "
                         "aus einer Ausrichtung nicht berechnen.")
    L = cal._lens()
    K = np.array(L["K"], float)
    w, h = 2 * cal.C[0], 2 * cal.C[1]
    raw = _grid_pixels(w, h)
    bed = cal.raw_to_bed(raw)                    # points of the aligned plane (mm)
    ideal = cal.undistort(raw)                   # where a distortion-free camera sees them
    obj = np.c_[bed, np.zeros(len(bed))].astype(np.float64)
    img = ideal.astype(np.float64)
    ok, rvec, tvec = cv2.solvePnP(obj, img, K, None, flags=cv2.SOLVEPNP_IPPE)
    if not ok:
        raise ValueError("Lage nicht berechenbar (Ausrichtung passt nicht zur Linse)")
    ok, rvec, tvec = cv2.solvePnP(obj, img, K, None, rvec, tvec, True, cv2.SOLVEPNP_ITERATIVE)
    R, _ = cv2.Rodrigues(rvec)
    centre = (-R.T @ tvec).ravel()               # camera centre in bed coordinates (Z up)
    proj, _ = cv2.projectPoints(obj, rvec, tvec, K, None)
    rms = float(np.sqrt(((proj.reshape(-1, 2) - img) ** 2).sum(1).mean()))
    if centre[2] <= 0:
        raise ValueError("Kamera läge unter dem Bett – ist das Bild gespiegelt? „Mirror“ prüfen.")
    axis = R.T @ np.array([0.0, 0.0, 1.0])       # viewing direction in bed coordinates
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, -axis[2]))))
    return {"height": float(plane_z + centre[2]), "nadir": [float(centre[0]), float(centre[1])],
            "tilt_deg": float(tilt), "rms_px": rms, "plane_z": float(plane_z),
            "R": R.tolist(), "centre": [float(c) for c in centre]}


def pose_from_camera(cam) -> dict:
    """Pose from every overview alignment of `cam` (CameraConfig) that the lens can be used with.
    Several alignments are averaged; their spread tells how well they agree."""
    from . import orient as OR
    from .calib import OverviewCalibration
    # computed on the untouched camera picture: a mirrored picture is no physical camera
    raw = {"rotate": 0, "mirror": False}
    lens = OR.lens_to(cam.lens, raw) if cam.lens and "orient" in cam.lens else cam.lens
    if not lens:
        raise ValueError("Linse nicht kalibriert")
    poses = []
    errors = []
    al_rms = []
    for a in cam.alignments:
        if "C" not in a:
            continue
        if a.get("stale"):            # made with another lens and not convertible (H1)
            err = (a.get("rebased") or {}).get("error")
            errors.append(f"Die Ausrichtung „{a.get('name', '')}“ passt nicht zur aktuellen Linse"
                          + (f": {err}" if err else " – bitte neu ausrichten, dann lässt sich die Kamerahöhe "
                             "berechnen."))
            continue
        if a.get("rms_mm") is not None:
            al_rms.append(float(a["rms_mm"]))
        c = OverviewCalibration.from_dict(OR.alignment_to(a, raw if "orient" in a else cam.orient()))
        c.lens = lens
        try:
            poses.append(camera_pose(c, cam.plane_z(a)))
        except ValueError as e:
            errors.append(str(e))
    if not poses:
        raise ValueError(errors[0] if errors else "Keine Ausrichtung vorhanden")
    hs = np.array([p["height"] for p in poses])
    ns = np.array([p["nadir"] for p in poses])
    out = dict(poses[0])
    out.update({"height": float(hs.mean()), "nadir": ns.mean(0).tolist(),
                "tilt_deg": float(np.mean([p["tilt_deg"] for p in poses])),
                "rms_px": float(max(p["rms_px"] for p in poses)), "n": len(poses),
                "spread_mm": float(hs.max() - hs.min()) if len(poses) > 1 else 0.0,
                "date": time.strftime("%Y-%m-%d %H:%M"), "from": "lens+alignment"})
    if al_rms:
        out["align_rms_mm"] = float(max(al_rms))
    return out


ALIGN_WARN_MM = 0.8      # alignment rest above this: hint
ALIGN_BAD_MM = 2.0       # above this the alignment (or the lens) is not usable for the pose
MEASURED_TOL = 0.10      # computed height vs. folding rule


def judge(pose: dict, bed_w: float, bed_h: float, lens: dict | None = None,
          measured: float | None = None) -> tuple[bool, list[str]]:
    """Plausibility of a computed pose, as short German sentences. ok=False means: do not use.
    `lens`: the lens dict (its quality is part of the verdict, M2); `measured`: camera height
    measured by hand (folding rule) as a cross check (M3)."""
    notes, ok = [], True
    H = pose["height"]
    ar = pose.get("align_rms_mm")
    if ar is not None and ar > ALIGN_BAD_MM:
        ok = False
        notes.append(f"Die Ausrichtung passt nur auf {ar:.1f} mm – Linse und Ausrichtung passen nicht zusammen. "
                     "Linse prüfen, dann neu ausrichten.")
    elif ar is not None and ar > ALIGN_WARN_MM:
        notes.append(f"Die Ausrichtung passt nur auf {ar:.1f} mm (gut wäre unter {ALIGN_WARN_MM:g} mm): Passmarken "
                     "genauer anklicken oder Linse neu kalibrieren.")
    if lens:
        from .lens import lens_grade
        g, text = lens_grade(lens)
        if g == "bad":
            notes.append(f"Linse unsicher ({text}) – die Höhe kann deutlich falsch sein. Mit dem Zollstock "
                         "gegenprüfen oder die Linse mit schrägen Aufnahmen neu kalibrieren.")
        elif g == "warn":
            notes.append("Brennweite der Linse nicht ganz sicher – die Höhe am besten mit dem Zollstock gegenprüfen.")
    if measured and measured > 0:
        dev = (H - measured) / measured
        if abs(dev) > MEASURED_TOL:
            notes.append(f"Gemessen {measured:.0f} mm, berechnet {H:.0f} mm ({100 * dev:+.0f} %): mehr als "
                         f"{100 * MEASURED_TOL:.0f} % daneben. Meist ist die Brennweite der Linse falsch – Linse "
                         "neu kalibrieren, dabei das Brett deutlich schräg legen (Kante 8–10 cm hoch).")
    if not 80 <= H <= 3000:
        ok = False
        notes.append(f"Höhe {H:.0f} mm ist unplausibel – Linse oder Ausrichtung passen nicht zusammen.")
    if pose.get("rms_px", 0) > 3.0:
        ok = False
        notes.append(f"Linse und Ausrichtung widersprechen sich ({pose['rms_px']:.1f} Pixel). Linse bei "
                     "derselben Auflösung und Drehung kalibriert? Sonst neu ausrichten.")
    elif pose.get("rms_px", 0) > 1.0:
        notes.append(f"Linse und Ausrichtung passen nur mäßig zusammen ({pose['rms_px']:.1f} Pixel).")
    if pose.get("tilt_deg", 0) > 25:
        notes.append(f"Kamera stark geneigt ({pose['tilt_deg']:.0f}°) – geht, Ränder werden aber unschärfer.")
    nx, ny = pose["nadir"]
    if not (-0.5 * bed_w <= nx <= 1.5 * bed_w and -0.5 * bed_h <= ny <= 1.5 * bed_h):
        notes.append("Der Punkt unter der Kamera liegt weit neben dem Bett – Ausrichtung prüfen.")
    if pose.get("spread_mm", 0) > max(5.0, 0.02 * H):
        notes.append(f"Die Ausrichtungen ergeben verschiedene Höhen (Unterschied {pose['spread_mm']:.0f} mm): "
                     "Materialhöhen der Ausrichtungen prüfen.")
    return ok, notes


def edge_shift(pose_or_height, nadir, surface: float, bed_w: float, bed_h: float) -> float:
    """How far (mm) a point at the farthest bed corner would appear off without the height
    correction, for a surface `surface` mm above the aligned plane (for the user's feedback)."""
    H = pose_or_height["height"] if isinstance(pose_or_height, dict) else float(pose_or_height)
    if H <= surface or H <= 0:
        return 0.0
    nx, ny = nadir
    r = max(math.hypot(x - nx, y - ny) for x in (0, bed_w) for y in (0, bed_h))
    return r * surface / (H - surface)


def decide(pose: dict, bed_w: float, bed_h: float, lens: dict | None = None,
           measured: float | None = None) -> tuple[bool, list[str], dict, str]:
    """What may be saved (N-H5). Returns (ok, notes, pose to save, verdict):
    * "computed": the computed height is used (good lens, folding rule agrees or not given);
    * "measured": the folding-rule height is used (lens unsure, or the computed height is more
      than MEASURED_TOL off the measurement); the point below the lens still comes from the pose;
    * "need_measure": lens unsure and nothing measured - nothing is saved until a measurement
      is entered;
    * "bad": not plausible, nothing is saved."""
    ok, notes = judge(pose, bed_w, bed_h, lens=lens, measured=measured)
    if not ok:
        return False, notes, pose, "bad"
    unsure = False
    if lens:
        from .lens import lens_grade
        unsure = lens_grade(lens)[0] == "bad"
    m = float(measured) if measured and measured > 0 else 0.0
    off = m > 0 and abs(pose["height"] - m) / m > MEASURED_TOL
    if unsure and not m:
        return False, notes, pose, "need_measure"
    if m and (unsure or off):
        use = dict(pose)
        use.update({"height": m, "computed_height": float(pose["height"]), "from": "lens+alignment+measured",
                    "measured_mm": m})
        return True, notes, use, "measured"
    use = dict(pose)
    if m:
        use["measured_mm"] = m
    return True, notes, use, "computed"
