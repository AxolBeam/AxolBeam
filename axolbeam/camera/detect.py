"""Image recognition for the cameras (OpenCV).

* find_crosses(): laser-burned crosses in a camera photo, automatically
  matched to the known target positions (no clicking in the wizard).
* find_plate(): the work piece (a light plate on the darker honeycomb) in the
  rectified bed picture, as four corners in bed mm.
"""
from __future__ import annotations

import numpy as np


def _gray(img):
    import cv2
    return cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img


def _cross_shape(m: np.ndarray, x: int, y: int, min_px: int, max_px: int):
    """(x, y, score) if the mask (box at x, y) looks like a "+" or "x", else None."""
    h, w = m.shape
    if not (min_px <= w <= max_px and min_px <= h <= max_px):
        return None
    if not 0.6 < w / h < 1.6:
        return None
    area = int(m.sum())
    fill = area / float(w * h)
    if not 0.08 < fill < 0.5:      # a cross covers a small part of its box
        return None
    ys, xs = np.nonzero(m)
    cx, cy = xs.mean(), ys.mean()
    # a cross has its pixels on two lines through the centre: few pixels far from both axes
    d = np.c_[xs - cx, ys - cy]
    evals = np.linalg.eigvalsh(np.cov(d.T))
    iso = evals[0] / max(evals[1], 1e-9)        # for "+" and "x" the two arms make the spread nearly isotropic
    best = 1e9
    for ang in np.linspace(0, np.pi / 2, 19):
        u = np.array([np.cos(ang), np.sin(ang)])
        v = np.array([-u[1], u[0]])
        best = min(best, np.minimum(np.abs(d @ u), np.abs(d @ v)).mean())
    thin = best / max(w, h)
    if thin > 0.08 or iso < 0.3:        # 0.3: a near mark of a tilted camera is stretched
        return None
    score = (1 - thin * 8) * iso * min(1.0, area / 60.0)
    return (float(x + cx), float(y + cy), float(score))


def cross_candidates(img: np.ndarray, min_px: int = 12, max_px: int = 400) -> list[tuple[float, float, float]]:
    """(x, y, score) of dark cross-shaped marks; best first."""
    import cv2
    g = _gray(img)
    g = cv2.GaussianBlur(g, (3, 3), 0)
    k = max(9, int(round(min(g.shape) / 120)) | 1)
    bh = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    # thresholds from the picture's own noise: an empty, noisy bed gives no candidates
    med = float(np.median(bh))
    mad = max(1.0, float(np.median(np.abs(bh.astype(np.float32) - med))) * 1.4826)
    otsu, _ = cv2.threshold(bh, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    t_low = max(min(float(otsu), med + 10 * mad), med + 6 * mad, 8.0)
    t_peak = max(med + 12 * mad, 20.0)
    bw = (bh > t_low).astype(np.uint8) * 255
    n, lab, stats, cent = cv2.connectedComponentsWithStats(bw, connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w < min_px or h < min_px:
            continue
        sub = bh[y:y + h, x:x + w]
        m = lab[y:y + h, x:x + w] == i
        peak = float(sub[m].max())
        if peak < t_peak:
            continue
        c = _cross_shape(m, x, y, min_px, max_px)
        if c is None:
            # the mark may touch a dark streak (wood grain): look again at the strong core only
            core = (sub > 0.5 * peak) & m
            nn, lab2, st2, _ = cv2.connectedComponentsWithStats(core.astype(np.uint8), connectivity=8)
            if nn > 1:
                j = 1 + int(np.argmax(st2[1:, cv2.CC_STAT_AREA]))
                x2, y2, w2, h2, _ = st2[j]
                c = _cross_shape(lab2[y2:y2 + h2, x2:x2 + w2] == j, x + x2, y + y2, min_px, max_px)
        if c is not None:
            out.append(c)
    out.sort(key=lambda t: -t[2])
    return out


# Orientation key: a short bar next to mark 1, this fraction of the way from mark 1
# towards the pattern centre along the pattern's X and Y. It sits off the diagonal on
# purpose: a key on the diagonal looks the same in a mirrored picture (the pattern is
# symmetric about that diagonal), off it a mirrored picture can be told from a turned one.
KEY_FRACTION = (0.15, 0.05)
# smallest share of the short picture side the pattern may cover (N-20: a 100 mm pattern in a whole bed)
MIN_PATTERN_FRACTION = 0.12


def key_position(targets_mm, corner: int = 0) -> np.ndarray:
    """Bed position of the orientation key next to the given corner mark (pattern not turned)."""
    t = np.asarray(targets_mm, float)
    c = (t.min(0) + t.max(0)) / 2
    return t[corner] + (c - t[corner]) * np.asarray(KEY_FRACTION, float)


def key_dash(targets_mm, feature_w: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """The dash burnt as orientation key (start, end in bed mm), across the line from mark 1 to the key."""
    t = np.asarray(targets_mm, float)
    k = key_position(t)
    d = k - t[0]
    d = d / max(1e-9, np.hypot(*d))
    n = np.array([-d[1], d[0]]) * feature_w * 0.35
    return (float(k[0] - n[0]), float(k[1] - n[1])), (float(k[0] + n[0]), float(k[1] + n[1]))


def key_strokes(targets_mm, feature_w: float, width_mm: float = 1.2, step_mm: float = 0.2):
    """The orientation key as a solid bar: parallel strokes side by side, so it is
    as dark as the crosses even when every stroke is a single thin laser line."""
    (ax, ay), (bx, by) = key_dash(targets_mm, feature_w)
    d = np.array([bx - ax, by - ay])
    d = d / max(1e-9, float(np.hypot(*d)))
    nrm = np.array([-d[1], d[0]])
    k = max(1, int(round(width_mm / step_mm)))
    out = []
    for i in range(k + 1):
        o = nrm * (i * step_mm - width_mm / 2)
        a, b = (ax + o[0], ay + o[1]), (bx + o[0], by + o[1])
        out.append((a, b) if i % 2 == 0 else (b, a))
    return out


def _lattice(targets: np.ndarray):
    """(i, j) lattice index of each target, centred: values -1, 0, +1 for a 3 x 3 layout."""
    xs = np.unique(np.round(targets[:, 0], 3))
    ys = np.unique(np.round(targets[:, 1], 3))
    if len(xs) > 3 or len(ys) > 3:            # marks moved by hand: each one keeps its nearest place in the grid
        lo, hi = targets.min(0), targets.max(0)
        g = np.round((targets - (lo + hi) / 2) / np.maximum((hi - lo) / 2, 1e-9))
        return g, True
    ix = np.array([int(np.argmin(np.abs(xs - x))) for x in targets[:, 0]])
    iy = np.array([int(np.argmin(np.abs(ys - y))) for y in targets[:, 1]])
    return np.c_[ix - (len(xs) - 1) / 2, iy - (len(ys) - 1) / 2], len(xs) == len(ys)


def _plausible(H: np.ndarray, size) -> bool:
    """A camera above the bed: the image->bed map keeps orientation and has mild perspective."""
    w, h = size
    corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], float)
    q = np.c_[corners, np.ones(4)] @ H.T
    if np.any(q[:, 2] <= 0):
        return False
    persp = abs(H[2, 0]) * w + abs(H[2, 1]) * h
    return persp < 0.6 * abs(H[2, 2]) + 0.6


def _linear_ok(L: np.ndarray, mm_per_px_range) -> bool:
    """Image->bed linear part of a camera looking down: no mirror (image y points down,
    bed y up, so the determinant is negative), no shear, similar scale in X and Y."""
    if np.linalg.det(L) >= 0:
        return False
    sv = np.linalg.svd(L, compute_uv=False)
    if sv[1] <= 0 or sv[0] / sv[1] > 1.3:
        return False
    lo, hi = mm_per_px_range
    return lo <= float(np.sqrt(sv[0] * sv[1])) <= hi


def _upright_angle(L: np.ndarray) -> float:
    """How far the image->bed map is turned from 'bed X along image X'."""
    v = L @ np.array([1.0, 0.0])            # where image +x goes in the bed
    return abs(float(np.degrees(np.arctan2(v[1], v[0]))))


def find_crosses(img: np.ndarray, targets_mm: np.ndarray, max_rms_mm: float = 3.0, min_found: int = 4,
                 info: dict | None = None):
    """Detected cross centres (pixels) in the order of targets_mm, or None.
    Marks that are not found are NaN; at least min_found must be there.

    Hypotheses come from three candidates and three marks (affine map); each is
    counted by how many marks then have a candidate nearby. A result must be a
    sensible camera map (no mirror, no shear, scale in range), the fit of all found
    marks must be within max_rms_mm, and it must be the only such answer: two
    different sets of candidates that fit equally well give None ('ambiguous').
    After the affine hypothesis the matching is redone through a homography of the
    found pairs, so a tilted camera (keystone) still finds all marks.
    If the orientation key next to mark 1 is in the photo, a camera turned by 90,
    180 or 270 degrees is recognised and the numbering follows it (info['rotation']);
    a mirrored picture gives None with info['mirrored'].
    On None, info['why'] says why (German, for the user) and info['reason'] is one of
    'few', 'nofit', 'ambiguous', 'uncertain', 'mirrored'."""
    from itertools import combinations, permutations
    from .calib import apply_h, fit_homography
    targets = np.asarray(targets_mm, float)
    n = len(targets)
    info = info if info is not None else {}
    cand = cross_candidates(img)[: n + 6]
    info["candidates"] = len(cand)
    if len(cand) < min_found:
        info["why"] = f"nur {len(cand)} kreuzförmige Marken im Bild"
        info["reason"] = "few"
        return None
    P = np.array([(x, y) for x, y, _ in cand])
    k = len(P)
    Hh, Ww = img.shape[:2]
    span = float(np.ptp(targets, axis=0).max())
    spacing = min(float(np.min(np.linalg.norm(targets[a] - targets[b])))
                  for a, b in combinations(range(n), 2))
    tol_loose = 0.2 * spacing                 # for counting (perspective, lens rest)
    # the pattern must fill a fair part of the picture (about an eighth of the short side), and cannot be larger than ~2x it
    mm_px = (span / (2.0 * max(Ww, Hh)), span / (MIN_PATTERN_FRACTION * min(Ww, Hh)))

    # target triples (ordered, not on one line) and candidate triples (sorted)
    def _cr(u, v):
        return float(u[0] * v[1] - u[1] * v[0])
    tt = [t for t in permutations(range(n), 3)
          if abs(_cr(targets[t[1]] - targets[t[0]], targets[t[2]] - targets[t[0]])) > 0.05 * spacing ** 2]
    cc = [c for c in combinations(range(k), 3)
          if abs(_cr(P[c[1]] - P[c[0]], P[c[2]] - P[c[0]])) > 4.0]
    if not tt or not cc:
        info["why"] = "zu wenige Marken"
        info["reason"] = "few"
        return None
    T3 = targets[np.array(tt)]                                     # (nt, 3, 2)
    C3 = np.c_[P[np.array(cc)].reshape(-1, 2), np.ones(len(cc) * 3)].reshape(len(cc), 3, 3)
    Cinv = np.linalg.inv(C3)                                       # (nc, 3, 3)
    Ph = np.c_[P, np.ones(k)]
    hyps = []                       # (count, cand set, target set)
    for a in range(0, len(cc), 64):
        A = np.einsum("cij,tjk->ctik", Cinv[a:a + 64], T3)          # (c, t, 3, 2) image->bed affine
        L = A[:, :, :2, :].transpose(0, 1, 3, 2)                     # (c, t, 2, 2)
        det = L[..., 0, 0] * L[..., 1, 1] - L[..., 0, 1] * L[..., 1, 0]
        ok = det < 0
        proj = np.einsum("pi,ctik->ctpk", Ph, A)                     # (c, t, k, 2)
        d = np.linalg.norm(proj[:, :, :, None, :] - targets[None, None, None, :, :], axis=-1)  # (c,t,k,n)
        near = d < tol_loose
        cnt = near.any(2).sum(-1)                                    # marks with a candidate near
        cnt = np.where(ok, cnt, 0)
        for ci, ti in zip(*np.nonzero(cnt >= min_found)):
            hyps.append((int(cnt[ci, ti]), a + ci, ti, d[ci, ti]))
    if not hyps:
        info["why"] = "keine Anordnung der Marken passt"
        info["reason"] = "nofit"
        return None

    def match(dmat, tol):
        """One-to-one matching mark -> nearest free candidate within tol: (cand idx, target idx)."""
        pairs, used = [], set()
        for j in np.argsort(dmat.min(0)):
            i = int(np.argmin(np.where([q in used for q in range(k)], np.inf, dmat[:, j])))
            if dmat[i, j] < tol and i not in used:
                pairs.append((i, int(j)))
                used.add(i)
        return pairs

    def refine(dmat):
        """Matching from an affine hypothesis, then homography rounds (a tilted camera
        makes a keystone the affine map cannot follow), then the checks and the error."""
        pairs = match(dmat, tol_loose)
        if len(pairs) < min_found:
            return None
        # homography rounds: map all candidates through the perspective fit of the
        # current pairs and match again; keep the new matching if it is not smaller
        for _ in range(3):
            if len(pairs) < 5:
                break
            ci = np.array([p[0] for p in pairs])
            ti = np.array([p[1] for p in pairs])
            Hr = fit_homography(P[ci], targets[ti])
            if not _plausible(Hr, (Ww, Hh)):
                break
            proj = apply_h(Hr, P)
            new = match(np.linalg.norm(proj[:, None, :] - targets[None, :, :], axis=-1), tol_loose)
            if len(new) < len(pairs) or set(new) == set(pairs):
                break
            pairs = new
        ci = np.array([p[0] for p in pairs])
        ti = np.array([p[1] for p in pairs])
        src, dst = P[ci], targets[ti]
        # affine first: a camera map is near affine; its error tells real marks from chance
        M = np.c_[src, np.ones(len(src))]
        Aff, *_ = np.linalg.lstsq(M, dst, rcond=None)
        aff_rms = float(np.sqrt(((M @ Aff - dst) ** 2).sum(1).mean()))
        if not _linear_ok(Aff[:2].T, mm_px):
            return None
        if len(pairs) >= 5:
            H = fit_homography(src, dst)
            if not _plausible(H, (Ww, Hh)):
                return None
            rms = float(np.sqrt(((apply_h(H, src) - dst) ** 2).sum(1).mean()))
        else:                       # four points always fit a homography: judge the affine fit
            H = np.vstack([Aff.T, [0.0, 0.0, 1.0]])     # 4 points (maybe 3 on a line): affine only
            rms = aff_rms
            if rms > max(max_rms_mm, 0.012 * span):      # keystone of a tilted camera
                return None
            return len(pairs), rms, frozenset(ci.tolist()), ci, ti, H, Aff
        # with 6 or more marks the homography itself has enough spare equations to tell
        # real marks from chance: allow the larger affine error of a strong keystone
        aff_lim = max(3 * max_rms_mm, (0.08 if len(pairs) >= 6 else 0.03) * span)
        if rms > max_rms_mm or aff_rms > aff_lim:
            return None
        return len(pairs), rms, frozenset(ci.tolist()), ci, ti, H, Aff

    hyps.sort(key=lambda h: -h[0])
    results = {}
    best_count = None
    seen = set()
    top = hyps[0][0]
    for cnt, ci, ti, dmat in hyps:
        # the homography round can add marks, so hypotheses one below the best count are refined too
        if cnt < top - 1 or (best_count is not None and cnt < best_count - 1):
            break
        sig = tuple(match(dmat, tol_loose))
        if sig in seen:
            continue
        seen.add(sig)
        r = refine(dmat)
        if r is None:
            continue
        if best_count is None or r[0] > best_count:
            best_count = r[0]
            results = {}
        if r[0] == best_count:
            key = r[2]
            ang = _upright_angle(r[6][:2].T)
            if key not in results or ang < results[key][0] - 1e-6 or (
                    abs(ang - results[key][0]) < 1e-6 and r[1] < results[key][1][1]):
                results[key] = (ang, r)
    if not results:
        info["why"] = "keine stimmige Anordnung (Spiegelung, Scherung oder Maßstab unplausibel)"
        info["reason"] = "nofit"
        return None
    if len(results) > 1:
        info["why"] = "mehrdeutig: verschiedene Passmarken passen gleich gut"
        info["reason"] = "ambiguous"
        return None
    _, (m, rms, _, ci, ti, H, _) = next(iter(results.values()))
    res = np.full((n, 2), np.nan)
    res[ti] = P[ci]
    info["found"] = int(m)
    info["rms_mm"] = rms
    info["missing"] = [int(i) + 1 for i in range(n) if i not in set(ti.tolist())]
    info["rotation"] = None
    rot = _orientation(img, targets, H, res, pairs=(P[ci], targets[ti]))
    info["key_seen"] = bool(rot is not None)
    info["legacy_key"] = bool(rot is not None and rot.get("legacy"))
    info["mirrored"] = bool(rot is not None and rot["mirrored"])
    if info["mirrored"]:
        info["rotation"] = None
        info["why"] = ("Bild gespiegelt? Die Kennmarke an Marke 1 liegt spiegelverkehrt "
                       "(Mirror der Kamera prüfen)")
        info["reason"] = "mirrored"
        return None
    if rot is None and m <= 4 < n:
        # N-13: four marks often fit shifted by a row or column just as well; without
        # the key to confirm the place, hand over to the manual mode instead of guessing
        info["why"] = "nur 4 Marken und keine Kennmarke gesehen: Lage nicht eindeutig"
        info["reason"] = "uncertain"
        return None
    if rot is not None:
        info["rotation"] = _turn_angle(rot["res"], targets)
        res = rot["res"]
    if not spread_out(targets[~np.isnan(res[:, 0])]):
        info["reason"] = "line"         # the crosses are right, but they do not hold a camera map
    return res


def _turn_angle(res: np.ndarray, targets: np.ndarray) -> int:
    """How the camera is turned (0, 90, 180, 270), from the final numbering: the
    direction of image +x in the bed, counted the way the wizard reports it."""
    ok = ~np.isnan(res[:, 0])
    M = np.c_[res[ok], np.ones(int(ok.sum()))]
    A, *_ = np.linalg.lstsq(M, targets[ok], rcond=None)
    v = A[0]                                    # bed direction of image +x
    ang = float(np.degrees(np.arctan2(v[1], v[0])))
    return int(-round(ang / 90.0) * 90) % 360


# Patterns burnt before the key was moved off the diagonal (N-18) carry it on the diagonal from
# mark 1 towards the pattern centre; the distance was never fixed, so a range is searched.
LEGACY_KEY_FRACTIONS = (0.06, 0.09, 0.12, 0.15, 0.19, 0.24)


def _orientation(img, targets, H, res, pairs=None):
    """Look for the orientation key in all places the symmetries of the pattern can put
    it (each corner, normal or mirrored). Returns None when no key stands out, else
    {'res': renumbered marks, 'mirrored': bool, 'legacy': bool}. With exactly four marks the
    map is only an affine guess; `pairs` (pixels, bed mm) lets a homography of the four be
    tried as well, because the key place is extrapolated from them (N-19). A key on the
    diagonal (old patterns) is accepted as a turn, with 'legacy' set: it cannot tell a
    mirrored picture from a turned one."""
    import cv2
    from .calib import apply_h, fit_homography
    lat, square = _lattice(targets)
    lo, hi = targets.min(0), targets.max(0)
    cen, half = (lo + hi) / 2, np.maximum((hi - lo) / 2, 1e-9)
    # symmetries of the lattice in normalised coordinates: 4 turns, each also mirrored
    G = []
    for k_rot in range(4):
        a = np.deg2rad(90 * k_rot)
        R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]).round()
        for F in (np.eye(2), np.diag([1.0, -1.0])):
            g = R @ F
            if not square and abs(g[0, 0]) < 0.5:     # a 90 degree turn needs a square lattice
                continue
            G.append(g)
    k0 = (key_position(targets) - cen) / half
    g_img = _gray(img)
    kk = max(9, int(round(min(g_img.shape) / 120)) | 1)
    bh = cv2.morphologyEx(g_img, cv2.MORPH_BLACKHAT,
                          cv2.getStructuringElement(cv2.MORPH_RECT, (kk, kk))).astype(float)
    med = float(np.median(bh))
    mad = max(1.0, float(np.median(np.abs(bh - med))) * 1.4826)
    span = np.ptp(targets, axis=0).max()
    r_mm = span * 0.012

    def score_at(Hinv, kp):
        px = apply_h(Hinv, kp[None])[0]
        rpx = max(3.0, np.hypot(*(apply_h(Hinv, (kp + [r_mm, 0])[None])[0] - px)))
        x0, x1 = int(max(0, px[0] - rpx)), int(min(g_img.shape[1], px[0] + rpx + 1))
        y0, y1 = int(max(0, px[1] - rpx)), int(min(g_img.shape[0], px[1] + rpx + 1))
        # the darkest part of the window (a quarter of it), less the picture's own background level
        w_ = bh[y0:y1, x0:x1].ravel() if x1 > x0 and y1 > y0 else np.zeros(1)
        q = np.sort(w_)[-max(1, len(w_) // 4):]
        return float(q.mean()) - med

    maps = [H]
    if pairs is not None and len(pairs[0]) == 4:
        Hq = fit_homography(np.asarray(pairs[0], float), np.asarray(pairs[1], float))
        if _plausible(Hq, (g_img.shape[1], g_img.shape[0])):
            maps.append(Hq)
    thr = max(4.0 * mad, 6.0)
    legacy_hit = None
    for Hm in maps:
        try:
            Hinv = np.linalg.inv(Hm)
        except np.linalg.LinAlgError:
            continue
        scores = [score_at(Hinv, cen + (g @ k0) * half) for g in G]
        order = np.argsort(scores)[::-1]
        top, second = scores[order[0]], scores[order[1]]
        if top >= thr and top >= 2.0 * max(second, mad):
            g = G[int(order[0])]
            mirrored = bool(np.linalg.det(g) < 0)
            if mirrored:
                return {"res": None, "mirrored": True, "legacy": False}
            return _renumber(res, targets, lat, g, False)
        # old key on the diagonal: a turn and its mirror image score the same, nothing else does
        d0 = (cen - targets[0]) / half
        ls = [max(score_at(Hinv, cen + (g @ ((targets[0] - cen) / half + d0 * f)) * half)
                  for f in LEGACY_KEY_FRACTIONS) for g in G]
        lo_ = np.argsort(ls)[::-1]
        a_, b_ = int(lo_[0]), int(lo_[1])
        third = ls[lo_[2]] if len(ls) > 2 else 0.0
        if (ls[a_] >= thr and ls[b_] >= 0.5 * ls[a_] and third <= 0.5 * ls[b_]
                and third < 0.5 * ls[a_] and np.linalg.det(G[a_]) * np.linalg.det(G[b_]) < 0):
            cand = G[a_] if np.linalg.det(G[a_]) > 0 else G[b_]
            if legacy_hit is None or ls[a_] > legacy_hit[0]:
                legacy_hit = (ls[a_], cand)
    if legacy_hit is not None:
        out = _renumber(res, targets, lat, legacy_hit[1], True)
        # the old key cannot tell a turn from a mirror image, but a pattern that is not square can:
        # with the right numbering the picture has the same scale along both bed axes
        ext = np.ptp(targets, axis=0)
        aspect = float(max(ext) / max(1e-9, min(ext)))
        persp = (abs(H[2, 0]) * g_img.shape[1] + abs(H[2, 1]) * g_img.shape[0]) / max(1e-9, abs(H[2, 2]))
        if aspect > 1.08 and persp < 0.15:        # a strong keystone hides the scale difference
            ok = ~np.isnan(out["res"][:, 0])
            M = np.c_[out["res"][ok], np.ones(int(ok.sum()))]
            A, *_ = np.linalg.lstsq(M, targets[ok], rcond=None)
            sv = np.linalg.svd(A[:2].T, compute_uv=False)
            if sv[0] / max(1e-9, sv[1]) > 1.0 + 0.5 * (aspect - 1.0):
                return {"res": None, "mirrored": True, "legacy": True}
        return out
    return None


def _renumber(res, targets, lat, g, legacy):
    """Result of _orientation for the turn g: the mark at nominal lattice place p is really mark g^-1 p."""
    if np.allclose(g, np.eye(2)):
        return {"res": res, "mirrored": False, "legacy": legacy}
    gi = np.linalg.inv(g)
    new = np.full_like(res, np.nan)
    for i in range(len(targets)):
        if np.isnan(res[i, 0]):
            continue
        j = int(np.argmin(np.abs(lat - gi @ lat[i]).sum(1)))
        new[j] = res[i]
    return {"res": new, "mirrored": False, "legacy": legacy}


def spread_out(marks_mm) -> bool:
    """Four marks that hold a camera map: no three of some four on one line, or the map is free to tip over."""
    from itertools import combinations
    p = np.asarray(marks_mm, float)
    big = float(np.ptp(p, axis=0).max()) if len(p) else 0.0

    def area(a, b, c):
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
    return big > 0 and any(min(area(*t) for t in combinations(q, 3)) > 0.05 * big * big for q in combinations(p, 4))


def find_plate(bed_img: np.ndarray, px_per_mm: float, bed_h_mm: float, min_area_mm2: float = 2500.0,
               info: dict | None = None, any_shape: bool = False):
    """Corners (4, 2) in bed mm of a light plate in a rectified bed picture (row 0 =
    back of the bed), or None when nothing stands out clearly: the plate must differ
    from its surroundings, be nearly rectangular and not run off the picture."""
    import cv2
    info = info if info is not None else {}
    g = cv2.GaussianBlur(_gray(bed_img), (0, 0), 3)
    H, W = g.shape
    _, bw = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    cs, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        info["why"] = "kein heller Bereich"
        return None
    c = max(cs, key=cv2.contourArea)
    area = cv2.contourArea(c)
    if area / (px_per_mm ** 2) < min_area_mm2:
        info["why"] = "zu klein"
        return None
    if area > 0.85 * W * H:
        info["why"] = "füllt fast das ganze Bild"
        return None
    rect = cv2.minAreaRect(c)
    rw, rh = rect[1]
    if rw * rh <= 0 or (not any_shape and area / (rw * rh) < 0.85):
        info["why"] = "nicht rechteckig"
        return None
    x, y, w, h = cv2.boundingRect(c)
    edge = 2
    touching = (x <= edge) + (y <= edge) + (x + w >= W - edge) + (y + h >= H - edge)
    if touching >= 3:            # a plate pushed into a corner touches two edges, a lit half three
        info["why"] = "läuft über den Bildrand"
        return None
    mask = np.zeros_like(g)
    # contrast is measured against the surroundings inside the picture
    cv2.drawContours(mask, [c], -1, 255, -1)
    ring = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, (31, 31))) & ~mask
    inner = cv2.erode(mask, cv2.getStructuringElement(cv2.MORPH_RECT, (31, 31)))
    if not ring.any() or not inner.any():
        info["why"] = "kein Rand messbar"
        return None
    gi, go = g[inner > 0].astype(float), g[ring > 0].astype(float)
    contrast = gi.mean() - go.mean()
    noise = max(gi.std(), go.std(), 1.0)
    if contrast < 20 or contrast < 3 * noise:
        info["why"] = f"zu wenig Kontrast ({contrast:.0f})"
        return None
    if any_shape and area / (rw * rh) < 0.85:      # not a rectangle: the outline itself, simplified to a polygon
        poly = cv2.approxPolyDP(c, 0.008 * cv2.arcLength(c, True), True).reshape(-1, 2).astype(float)
        if len(poly) >= 3:
            mm = np.c_[poly[:, 0] / px_per_mm, bed_h_mm - poly[:, 1] / px_per_mm]
            info["polygon"] = True
            return mm
    box = cv2.boxPoints(rect)
    mm = np.c_[box[:, 0] / px_per_mm, bed_h_mm - box[:, 1] / px_per_mm]
    # start at the front-left corner, counter-clockwise
    i0 = int(np.argmin(mm[:, 0] + mm[:, 1]))
    mm = np.roll(mm, -i0, axis=0)
    a, b = mm[1] - mm[0], mm[2] - mm[1]
    if a[0] * b[1] - a[1] * b[0] < 0:
        mm = np.vstack([mm[0], mm[1:][::-1]])
    return mm


def trace_contours(img: np.ndarray, threshold: int | None = None, min_len_px: float = 20.0,
                   tol_px: float = 0.7, dark: bool = True) -> list[np.ndarray]:
    """Outlines of the dark (or light) objects in a picture as pixel polylines
    (closed). threshold None = automatic (Otsu)."""
    import cv2
    g = cv2.GaussianBlur(_gray(img), (3, 3), 0)
    flag = cv2.THRESH_BINARY_INV if dark else cv2.THRESH_BINARY
    if threshold is None:
        _, bw = cv2.threshold(g, 0, 255, flag + cv2.THRESH_OTSU)
    else:
        _, bw = cv2.threshold(g, int(threshold), 255, flag)
    cs, _ = cv2.findContours(bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    out = []
    for c in cs:
        if cv2.arcLength(c, True) < min_len_px:
            continue
        a = cv2.approxPolyDP(c, tol_px, True).reshape(-1, 2).astype(float)
        if len(a) >= 3:
            # pixel centres: contour points sit on pixel centres of the boundary pixels
            out.append(a + 0.5)
    return out


def image_to_bed(poly_px: np.ndarray, px_per_mm: float, bed_h_mm: float, shift=(0.0, 0.0)) -> np.ndarray:
    """Rectified bed picture pixels (row 0 = back) -> bed mm."""
    p = np.asarray(poly_px, float)
    return np.c_[p[:, 0] / px_per_mm + shift[0], bed_h_mm - p[:, 1] / px_per_mm + shift[1]]


def looks_like_no_signal(img) -> bool:
    """True for the black 'NO SIGNAL' picture of a capture card without input (or a dead camera): almost every pixel
    is black. Such a frame must never become the overlay."""
    try:
        g = np.asarray(img)
        if g.ndim == 3:
            g = g[..., :3].max(axis=2)
        return bool((g < 24).mean() > 0.88)
    except Exception:  # noqa: BLE001
        return False
