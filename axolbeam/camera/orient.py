"""Rotate / Mirror of a camera picture and what it means for the lens and the alignments.

The software settings "mirror" and "rotate" (camera_panel.apply_image_settings) turn the raw
camera picture before anything else: first a left-right mirror, then a clockwise rotation in
90 degree steps. A lens calibration and every workspace alignment are made on that turned
picture, so each of them remembers the orientation it was made in ("orient":
{"rotate": r, "mirror": m}). When the user later changes Rotate or Mirror, the stored lens
and alignments are converted exactly instead of silently going wrong (N-15):

* a turned / mirrored pixel grid is an affine map u' = A u + b with A a signed permutation;
* pinhole lens: fx/fy swap with the axes, the principal point maps like a pixel, the radial
  terms stay, the tangential pair (p2, p1) turns like a vector (t(x) = 2 (p.x) x + r^2 p);
* fisheye lens (radial only): unchanged apart from K;
* alignment homography bed -> ideal pixel: H' = T H.
"""
from __future__ import annotations

import numpy as np


def orient_of(settings: dict | None) -> dict:
    st = settings or {}
    return {"rotate": int(st.get("rotate", 0) or 0) % 360, "mirror": bool(st.get("mirror", False))}


def same(a: dict | None, b: dict | None) -> bool:
    a, b = orient_of(a), orient_of(b)
    return a["rotate"] == b["rotate"] and a["mirror"] == b["mirror"]


def raw_size(size, orient: dict) -> tuple[int, int]:
    """Size of the untouched camera picture for a picture of `size` taken with `orient`."""
    w, h = int(size[0]), int(size[1])
    return (h, w) if orient_of(orient)["rotate"] % 180 == 90 else (w, h)


def orient_matrix(orient: dict, raw_w: int, raw_h: int) -> tuple[np.ndarray, tuple[int, int]]:
    """3x3 map raw pixel -> pixel of the turned picture, and the turned size.
    Same order as apply_image_settings: mirror (img[:, ::-1]) then np.rot90(k=-r/90)."""
    o = orient_of(orient)
    M = np.eye(3)
    w, h = raw_w, raw_h
    if o["mirror"]:
        M = np.array([[-1.0, 0, w - 1], [0, 1, 0], [0, 0, 1]]) @ M
    for _ in range(o["rotate"] // 90):        # one clockwise quarter turn: (u, v) -> (h-1-v, u)
        M = np.array([[0.0, -1, h - 1], [1, 0, 0], [0, 0, 1]]) @ M
        w, h = h, w
    return M, (w, h)


def between(o_from: dict, o_to: dict, size_from) -> tuple[np.ndarray, tuple[int, int]]:
    """Map from pixels of a picture taken with o_from (size size_from) to the same pixels in a
    picture taken with o_to; also returns the size of the o_to picture."""
    rw, rh = raw_size(size_from, o_from)
    M0, _ = orient_matrix(o_from, rw, rh)
    M1, size_to = orient_matrix(o_to, rw, rh)
    return M1 @ np.linalg.inv(M0), size_to


def lens_to(lens: dict | None, o_to: dict) -> dict | None:
    """The lens for pictures taken with orientation o_to. A lens without "orient" is returned
    unchanged (its orientation is unknown). Raises ValueError if it cannot be converted."""
    if not lens:
        return lens
    o_from = lens.get("orient")
    if o_from is None or same(o_from, o_to):
        return lens
    T, size_to = between(o_from, o_to, lens["size"])
    A, b = T[:2, :2], T[:2, 2]
    K = np.array(lens["K"], float)
    F = np.diag([K[0, 0], K[1, 1]])
    F2 = np.abs(A) @ F @ np.abs(A).T          # signed permutation: focal lengths follow the axes
    c2 = A @ K[:2, 2] + b
    K2 = np.array([[F2[0, 0], 0.0, c2[0]], [0.0, F2[1, 1], c2[1]], [0.0, 0.0, 1.0]])
    D = [float(x) for x in lens.get("D", [])]
    if lens.get("model") != "fisheye" and len(D) >= 4:
        if len(D) > 5 and any(abs(x) > 1e-12 for x in D[5:]):
            raise ValueError("Linsenmodell mit Zusatztermen lässt sich nicht drehen – Linse neu kalibrieren")
        p = A @ np.array([D[3], D[2]])          # (p2, p1) turns like a vector
        D = D[:5]
        D[2], D[3] = float(p[1]), float(p[0])
    out = {**lens, "size": [int(size_to[0]), int(size_to[1])], "K": K2.tolist(), "D": D,
           "orient": orient_of(o_to)}
    if lens.get("measured"):                    # head lens: where the board was seen (picture fractions)
        w0, h0 = lens["size"]
        x0, y0, x1, y1 = lens["measured"]
        pts = np.array([[x0 * w0, y0 * h0, 1.0], [x1 * w0, y1 * h0, 1.0]]) @ T.T
        xs, ys = sorted(pts[:, 0] / size_to[0]), sorted(pts[:, 1] / size_to[1])
        out["measured"] = [float(xs[0]), float(ys[0]), float(xs[1]), float(ys[1])]
    return out


def alignment_to(al: dict, o_to: dict) -> dict:
    """An overview alignment (store dict with C, H_bed_to_img) for pictures taken with o_to."""
    o_from = al.get("orient")
    if o_from is None or same(o_from, o_to) or "C" not in al:
        return al
    size = (int(round(2 * al["C"][0])), int(round(2 * al["C"][1])))
    T, size_to = between(o_from, o_to, size)
    Hb = al.get("H_bed_to_img") or np.linalg.inv(np.array(al["H"], float)).tolist()
    H2 = T @ np.array(Hb, float)
    H2 = H2 / H2[2, 2]
    out = {**al, "C": [size_to[0] / 2.0, size_to[1] / 2.0], "H_bed_to_img": H2.tolist(),
           "H": np.linalg.inv(H2).tolist(), "orient": orient_of(o_to)}
    if al.get("pts_raw"):                       # clicked points turn like every pixel
        P = np.c_[np.asarray(al["pts_raw"], float), np.ones(len(al["pts_raw"]))] @ T.T
        out["pts_raw"] = P[:, :2].tolist()
    return out


def describe(o: dict | None) -> str:
    o = orient_of(o)
    return f"Rotate {o['rotate']}°" + (", Mirror" if o["mirror"] else "")
