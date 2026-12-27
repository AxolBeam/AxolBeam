"""Lens (fisheye) calibration with a printed chessboard, via OpenCV.

Workflow (LensWizard): print the chessboard, hold it in 10-15 positions and
angles under the camera, Laserwerk finds the inner corners in each photo and
fits the lens model. Two models:

* "standard": pinhole + radial/tangential (k1 k2 p1 p2 k3), good up to ~100°
* "fisheye": equidistant model (k1..k4) for very wide lenses

The result is a dict stored with the camera (JSON friendly):
    {"model", "size": [w, h], "K": 3x3, "D": [...], "rms_px": float, "views": n}

Point mapping is all that the overlay needs: undistort_points() takes raw
pixels to ideal (distortion-free) pixels with the same camera matrix,
distort_points() goes back. The homography to the bed is fitted on ideal pixels.
"""
from __future__ import annotations

import numpy as np

PATTERN = (9, 6)          # inner corners of the printed board (10 x 7 squares)
SQUARE_MM = 25.0


def _cv():
    import cv2
    return cv2


def find_corners(img: np.ndarray, pattern=PATTERN, fast: bool = False):
    """Inner chessboard corners (N, 2) in pixels, or None.
    fast=True is for live previews: the fallback search gives up quickly when no board is in
    the picture (without it an empty bed can take several seconds per frame)."""
    cv2 = _cv()
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
    ok, corners = cv2.findChessboardCornersSB(gray, pattern, flags=cv2.CALIB_CB_NORMALIZE_IMAGE)
    if not ok:
        flags = cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE
        if fast:
            flags |= cv2.CALIB_CB_FAST_CHECK
        ok, corners = cv2.findChessboardCorners(gray, pattern, flags=flags)
        if not ok:
            return None
        corners = cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1),
                                   (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.01))
    return corners.reshape(-1, 2).astype(np.float64)


def board_points(pattern=PATTERN, square=SQUARE_MM) -> np.ndarray:
    gx, gy = np.meshgrid(np.arange(pattern[0]), np.arange(pattern[1]))
    return np.c_[gx.ravel() * square, gy.ravel() * square, np.zeros(gx.size)].astype(np.float64)


def calibrate(corner_sets: list[np.ndarray], image_size, model: str = "standard",
              pattern=PATTERN, square=SQUARE_MM) -> dict:
    """Fit the lens from >= 5 views. Returns the lens dict (see module doc)."""
    cv2 = _cv()
    if len(corner_sets) < 5:
        raise ValueError("Mindestens 5 Bilder mit erkanntem Schachbrett nötig")
    w, h = int(image_size[0]), int(image_size[1])
    obj = board_points(pattern, square)
    if model == "fisheye":
        objs = [obj.reshape(-1, 1, 3) for _ in corner_sets]
        imgs = [c.reshape(-1, 1, 2) for c in corner_sets]
        K, D = np.eye(3), np.zeros((4, 1))
        flags = cv2.fisheye.CALIB_RECOMPUTE_EXTRINSIC | cv2.fisheye.CALIB_FIX_SKEW
        rms, K, D, _, _ = cv2.fisheye.calibrate(objs, imgs, (w, h), K, D, flags=flags,
                                                criteria=(cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-7))
        out = {"model": model, "size": [w, h], "K": np.asarray(K).tolist(), "D": np.asarray(D).ravel().tolist(),
               "rms_px": float(rms), "sane": bool(_sane(K, np.ravel(D), w, h))}
    else:
        objs = [obj.astype(np.float32) for _ in corner_sets]
        imgs = [c.astype(np.float32) for c in corner_sets]
        out = _calibrate_standard(cv2, objs, imgs, w, h)
    out["views"] = len(corner_sets)
    out.setdefault("distinct", distinct_views(corner_sets, w))
    # the raw corners are kept so the lens can be computed again (other model, better rules)
    # without taking the pictures again
    out["corners"] = [np.round(np.asarray(c, float), 2).tolist() for c in corner_sets]
    return out


def _sane(K, D, w, h) -> bool:
    """A believable lens: centre near the picture centre, square pixels, finite distortion."""
    K = np.asarray(K, float)
    fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    return (np.all(np.isfinite(K)) and np.all(np.isfinite(D)) and fx > 0.2 * w and fy > 0
            and abs(fx / fy - 1) < 0.05 and abs(cx - w / 2) < 0.12 * w and abs(cy - h / 2) < 0.12 * h)


def _fit_variant(cv2, objs, imgs, w, h, flags, guess, crit):
    K0 = None if flags == 0 else guess.copy()
    return cv2.calibrateCameraExtended(objs, imgs, (w, h), K0, None, flags=flags, criteria=crit)


def _leave_one_out(cv2, objs, imgs, w, h, flags, guess, crit):
    """Cross validation: fit without view i, then place view i with the board alone (solvePnP)
    and measure how far its corners are predicted (pixels). Returns (rms over all views, focal
    lengths of the folds). The rms of the fit itself always prefers more parameters; this error
    only drops when the extra parameters really describe the lens (CV error, H3)."""
    errs, fs = [], []
    for i in range(len(imgs)):
        tr = [j for j in range(len(imgs)) if j != i]
        K0 = None if flags == 0 else guess.copy()
        try:
            _r, K, D, _rv, _tv = cv2.calibrateCamera([objs[j] for j in tr], [imgs[j] for j in tr], (w, h), K0, None,
                                                     flags=flags, criteria=crit)
            ok, rv, tv = cv2.solvePnP(objs[i], imgs[i], K, D)
            ok, rv, tv = cv2.solvePnP(objs[i], imgs[i], K, D, rv, tv, True)
            p, _ = cv2.projectPoints(objs[i], rv, tv, K, D)
            e = float(np.sqrt(((p.reshape(-1, 2) - imgs[i].reshape(-1, 2)) ** 2).sum(1).mean()))
        except cv2.error:
            return float("inf"), []
        errs.append(e if np.isfinite(e) else 1e9)
        fs.append(float(K[1, 1]))
    return float(np.sqrt(np.mean(np.square(errs)))), fs


def distinct_views(corner_sets, w: float) -> int:
    """How many clearly different board positions there are (moved by more than 3 % of the picture
    width or turned / tilted so that the outline changed by more than 5 %). Identical views give a
    tiny rms but say nothing about the focal length (N-16, M1)."""
    feats = []
    for c in corner_sets:
        c = np.asarray(c, float).reshape(-1, 2)
        feats.append(c)
    groups: list[np.ndarray] = []
    for c in feats:
        new = True
        for g in groups:
            size = max(1e-9, float(np.ptp(g, 0).max()))
            if np.hypot(*(c.mean(0) - g.mean(0))) < 0.03 * w and np.abs((c - c.mean(0)) - (g - g.mean(0))).max() \
                    < 0.05 * size:
                new = False
                break
        if new:
            groups.append(c)
    return len(groups)


def _calibrate_standard(cv2, objs, imgs, w, h) -> dict:
    """Standard (Brown) model in three variants: free, centre fixed (square pixels, no tangential
    terms), centre fixed with k1/k2 only. Boards that only cover the middle of the picture (an
    overview camera above a small bed) can leave the free fit undetermined (centre far from the
    middle, non-square pixels); _sane() throws such results out. Among the believable variants
    the one that predicts left-out views best wins (leave-one-view-out cross validation); a more
    constrained one is kept when it predicts practically as well (within 3 %)."""
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 200, 1e-9)
    guess = np.array([[0.8 * w, 0, w / 2], [0, 0.8 * w, h / 2], [0, 0, 1]], float)
    G = cv2.CALIB_USE_INTRINSIC_GUESS
    tries = [
        ("frei", 0),
        ("Mitte fest", G | cv2.CALIB_FIX_PRINCIPAL_POINT | cv2.CALIB_FIX_ASPECT_RATIO | cv2.CALIB_ZERO_TANGENT_DIST),
        ("Mitte fest, k1-k2", G | cv2.CALIB_FIX_PRINCIPAL_POINT | cv2.CALIB_FIX_ASPECT_RATIO
         | cv2.CALIB_ZERO_TANGENT_DIST | cv2.CALIB_FIX_K3),
    ]
    cands = []
    for name, flags in tries:
        try:
            rms, K, D, _, _, std_in, _, _ = _fit_variant(cv2, objs, imgs, w, h, flags, guess, crit)
        except cv2.error:
            continue
        sane = _sane(K, np.ravel(D), w, h)
        std = np.asarray(std_in, float).ravel()
        # with CALIB_FIX_ASPECT_RATIO OpenCV reports the focal uncertainty at fy (index 1), fx is 0
        f_std = float(np.nan_to_num(std[:2], nan=0.0).max()) if std.size >= 2 else 0.0
        cand = {"model": "standard", "size": [w, h], "K": np.asarray(K).tolist(),
                "D": np.asarray(D).ravel().tolist(), "rms_px": float(rms), "fit": name, "sane": bool(sane),
                "_flags": flags}
        if np.isfinite(f_std) and f_std > 0:
            cand["f_std"] = f_std
        cands.append(cand)
    if not cands:
        raise ValueError("Linse ließ sich nicht berechnen")
    good = [c for c in cands if c["sane"]]
    if not good:
        out = cands[-1]
        out.pop("_flags", None)
        return out
    cv = {}
    if len(imgs) >= 5:
        for c in good:
            e, fs = _leave_one_out(cv2, objs, imgs, w, h, c["_flags"], guess, crit)
            c["cv_px"] = e
            cv[c["fit"]] = round(e, 4) if np.isfinite(e) else None
            if len(fs) >= 3:
                n = len(fs)
                fs = np.asarray(fs)
                jack = float(np.sqrt((n - 1) / n * ((fs - fs.mean()) ** 2).sum()))
                # spread of the focal length over the folds: large when one or two views carry it
                # alone (M1); the larger of both uncertainties counts
                c["f_std"] = max(float(c.get("f_std", 0.0)), jack)
        best = min(c.get("cv_px", float("inf")) for c in good)
        pick = good[0]
        for c in good:                         # most constrained variant that is practically as good
            if c.get("cv_px", float("inf")) <= 1.03 * best + 1e-6:
                pick = c
    else:
        pick = good[-1]
    out = {k: v for k, v in pick.items() if k != "_flags"}
    if cv:
        out["cv"] = cv
    out["distinct"] = distinct_views([np.asarray(i, float).reshape(-1, 2) for i in imgs], w)
    return out


def pose_features(corners, K, D=None, pattern=PATTERN, square=SQUARE_MM) -> dict:
    """Where and how a board lies, for the guided capture (H2): centre and size in pixels, tilt
    against the picture plane in degrees and as a 2-D vector (degrees, direction of the tilt),
    turn in the picture plane. The tilt needs the camera matrix; a rough one is enough (the
    angle scales with the assumed focal length). With the distortion D (an interim fit) the corners
    are straightened first: a strong barrel makes a flat board look tilted."""
    cv2 = _cv()
    c = np.asarray(corners, float).reshape(-1, 2)
    obj = board_points(pattern, square)[:, :2]
    out = {"c": c.mean(0), "size": float(np.ptp(c, 0).max()), "tilt": 0.0, "tvec": np.zeros(2), "roll": 0.0}
    try:
        if D is not None and np.any(np.asarray(D, float) != 0):
            Kf = np.asarray(K, float)
            c = cv2.undistortPoints(c.reshape(-1, 1, 2), Kf, np.asarray(D, float), P=Kf).reshape(-1, 2)
        H, _ = cv2.findHomography(obj, c, 0)
        M = np.linalg.inv(np.asarray(K, float)) @ H
        r1, r2 = M[:, 0] / np.linalg.norm(M[:, 0]), M[:, 1] / np.linalg.norm(M[:, 1])
        n = np.cross(r1, r2)
        n /= max(1e-12, np.linalg.norm(n))
        if n[2] > 0:
            n = -n
        tilt = float(np.degrees(np.arccos(min(1.0, abs(n[2])))))
        d = np.hypot(n[0], n[1])
        out["tilt"] = tilt
        out["tvec"] = tilt * (n[:2] / d if d > 1e-12 else np.zeros(2))
        out["roll"] = float(np.degrees(np.arctan2(r1[1], r1[0])))
    except Exception:  # noqa: BLE001 - degenerate corners: no tilt
        pass
    return out


def quick_check(corner_sets, image_size, pattern=PATTERN, square=SQUARE_MM) -> dict:
    """Fast interim lens fit while pictures are taken (M4): one fit, no cross validation.
    Returns rms, the error of every single picture (like a score per picture), K and the relative
    focal uncertainty."""
    cv2 = _cv()
    w, h = int(image_size[0]), int(image_size[1])
    obj = board_points(pattern, square).astype(np.float32)
    objs = [obj for _ in corner_sets]
    imgs = [np.asarray(c, np.float32).reshape(-1, 1, 2) for c in corner_sets]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-8)
    guess = np.array([[0.8 * w, 0, w / 2], [0, 0.8 * w, h / 2], [0, 0, 1]], float)
    G = cv2.CALIB_USE_INTRINSIC_GUESS
    res = None
    for flags in (0, G | cv2.CALIB_FIX_PRINCIPAL_POINT | cv2.CALIB_FIX_ASPECT_RATIO | cv2.CALIB_ZERO_TANGENT_DIST
                  | cv2.CALIB_FIX_K3):
        rms, K, D, _rv, _tv, std_in, _se, per_view = _fit_variant(cv2, objs, imgs, w, h, flags, guess, crit)
        res = (rms, K, D, std_in, per_view)
        if _sane(K, np.ravel(D), w, h):
            break
    rms, K, D, std_in, per_view = res
    std = np.asarray(std_in, float).ravel()
    f_std = float(np.nan_to_num(std[:2], nan=0.0).max()) if std.size >= 2 else 0.0
    return {"rms_px": float(rms), "per_view": np.asarray(per_view, float).ravel().tolist(),
            "K": np.asarray(K).tolist(), "D": np.asarray(D).ravel().tolist(),
            "f_rel": f_std / max(1e-9, float(K[0, 0])), "distinct": distinct_views(corner_sets, w)}


def lens_grade(lens: dict) -> tuple[str, str]:
    """("good" | "warn" | "bad", German sentence). good: green; warn: usable, orange hint;
    bad: do not use without more pictures."""
    e = lens.get("rms_px", 0.0)
    cvp = lens.get("cv_px")
    err = f"Restfehler {e:.2f} Pixel" + (f", Vorhersage {cvp:.2f} Pixel" if cvp is not None else "")
    if lens.get("sane") is False:
        return "bad", (f"{err}, aber die Rechnung ist unglaubwürdig (Bildmitte oder Pixelform passen nicht). "
                       "Mehr Lagen nehmen, auch an den Rändern und schräg.")
    n_dist = lens.get("distinct")
    if n_dist is not None and n_dist < 5:
        return "bad", (f"{err}, aber nur {n_dist} verschiedene Lagen – das Brett lag fast immer gleich. "
                       "An andere Stellen schieben und schräg legen.")
    f = max(1e-9, float(np.array(lens["K"])[0][0]))
    rel = lens.get("f_std", 0.0) / f


    try:
        k = max(1.0, float(lens["size"][0]) / 1920.0)
    except Exception:  # noqa: BLE001
        k = 1.0
    worst = max(e, cvp or 0.0) / k
    if worst >= 1.0:
        return "bad", f"{err} (mäßig, mehr Bilder nehmen)"
    if rel > 0.10:
        return "bad", (f"{err}, aber Brennweite unsicher (±{100 * rel:.0f} %): zu wenig verschiedene Lagen. "
                       "Mehr deutlich schräge Aufnahmen (Kante 8–10 cm anheben) an verschiedenen Stellen.")
    if rel > 0.03:
        return "warn", (f"{err} – fürs Kamerabild gut, Brennweite aber nur auf ±{100 * rel:.0f} % sicher. "
                        "Die Kamerahöhe daraus mit dem Zollstock gegenprüfen (Assistent „Kamerahöhe & Lage“) "
                        "oder noch 2–4 schräge Aufnahmen machen.")
    q = "sehr gut" if worst < 0.5 else "gut"
    return "good", f"{err} ({q})"


def lens_quality(lens: dict) -> tuple[str, bool]:
    """Words for the result and whether it is trustworthy (rms alone is not enough)."""
    g, text = lens_grade(lens)
    return text, g != "bad"


def scaled(lens: dict, width: int, height: int) -> dict:
    """The same lens for another resolution of the same sensor (same aspect).
    Another aspect ratio (e.g. a lens made before Rotate 90° was set, or a 4:3 mode of a 16:9
    camera) cannot be scaled: ValueError with a German message instead of a silently wrong
    picture."""
    w0, h0 = lens["size"][0], lens["size"][1]
    if abs(width * h0 - height * w0) > 0.01 * w0 * height:
        raise ValueError(f"Linse wurde für {w0}×{h0} kalibriert, das Bild hat {width}×{height} "
                         "(anderes Seitenverhältnis). Rotate/Mirror oder Auflösung geändert? "
                         "Linse neu kalibrieren.")
    s = width / w0
    if abs(s - 1) < 1e-9:
        return lens
    K = np.array(lens["K"], float)
    K[:2] *= s
    return {**lens, "size": [width, height], "K": K.tolist()}


def undistort_points(lens: dict, raw) -> np.ndarray:
    cv2 = _cv()
    K, D = np.array(lens["K"], float), np.array(lens["D"], float)
    p = np.asarray(raw, np.float64).reshape(-1, 1, 2)
    if lens["model"] == "fisheye":
        crit = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-10)
        out = cv2.fisheye.undistortPoints(p, K, D.reshape(4, 1), P=K, criteria=crit)
    else:
        crit = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-10)
        out = cv2.undistortPoints(p, K, D, R=None, P=K, criteria=crit)
    return out.reshape(np.shape(raw))


def distort_points(lens: dict, ideal) -> np.ndarray:
    cv2 = _cv()
    K, D = np.array(lens["K"], float), np.array(lens["D"], float)
    p = np.asarray(ideal, np.float64).reshape(-1, 2)
    # ideal pixel -> normalised camera coordinates
    xn = (p[:, 0] - K[0, 2]) / K[0, 0]
    yn = (p[:, 1] - K[1, 2]) / K[1, 1]
    if lens["model"] == "fisheye":
        out = cv2.fisheye.distortPoints(np.c_[xn, yn].reshape(-1, 1, 2), K, D.reshape(4, 1))
    else:
        pts3 = np.c_[xn, yn, np.ones_like(xn)].reshape(-1, 1, 3)
        out, _ = cv2.projectPoints(pts3, np.zeros(3), np.zeros(3), K, D)
    return out.reshape(np.shape(ideal))


def undistort_image(lens: dict, img: np.ndarray) -> np.ndarray:
    """Straightened picture (same size and camera matrix)."""
    cv2 = _cv()
    h, w = img.shape[:2]
    L = scaled(lens, w, h)
    K, D = np.array(L["K"], float), np.array(L["D"], float)
    if L["model"] == "fisheye":
        m1, m2 = cv2.fisheye.initUndistortRectifyMap(K, D.reshape(4, 1), np.eye(3), K, (w, h), cv2.CV_32FC1)
    else:
        m1, m2 = cv2.initUndistortRectifyMap(K, D, None, K, (w, h), cv2.CV_32FC1)
    return cv2.remap(img, m1, m2, cv2.INTER_LINEAR)


def chessboard_image(pattern=PATTERN, square_mm=SQUARE_MM, dpi: int = 300) -> np.ndarray:
    """Printable board (A4 landscape fits 10 x 7 squares of 25 mm), white margin
    of one square. Grey uint8 image; print at 100 % (no "fit to page")."""
    nx, ny = pattern[0] + 1, pattern[1] + 1
    px = square_mm / 25.4 * dpi
    W, H = int(round((nx + 2) * px)), int(round((ny + 2) * px))
    img = np.full((H, W), 255, np.uint8)
    for j in range(ny):
        for i in range(nx):
            if (i + j) % 2 == 0:
                x0, y0 = int(round((i + 1) * px)), int(round((j + 1) * px))
                img[y0:int(round((j + 2) * px)), x0:int(round((i + 2) * px))] = 0
    return img
