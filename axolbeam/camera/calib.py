""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field

import numpy as np


# ---------------------------------------------------------------- helpers
def fit_homography(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """DLT: H maps src (N,2) to dst (N,2). Needs N >= 4."""
    src = np.asarray(src, float)
    dst = np.asarray(dst, float)
    # normalise for numerical stability
    def norm(p):
        c = p.mean(0)
        s = math.sqrt(2) / max(1e-9, np.sqrt(((p - c) ** 2).sum(1)).mean())
        T = np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1]])
        return (np.c_[p, np.ones(len(p))] @ T.T)[:, :2], T
    ps, Ts = norm(src)
    pd, Td = norm(dst)
    A = []
    for (x, y), (u, v) in zip(ps, pd):
        A.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        A.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, vt = np.linalg.svd(np.array(A))
    Hn = vt[-1].reshape(3, 3)
    H = np.linalg.inv(Td) @ Hn @ Ts
    return H / H[2, 2]


def apply_h(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    p = np.c_[np.asarray(pts, float), np.ones(len(pts))] @ np.asarray(H).T
    return p[:, :2] / p[:, 2:]


@dataclass
class OverviewCalibration:
    C: tuple[float, float] = (1920.0, 1080.0)
    LAM: float = 0.0
    H: list = field(default_factory=lambda: np.eye(3).tolist())   # bed mm -> undistorted px
    rms_mm: float | None = None
    lens: dict | None = None      # chessboard lens model (lens.py); replaces LAM when present
    cam_height: float = 0.0       # lens above the alignment plane in mm; > 0 enables height correction
    surface: float = 0.0          # work surface above the alignment plane (plate thickness difference)
    nadir_xy: tuple | None = None  # point below the lens; None = image centre

    def _lens(self):
        from .lens import scaled
        return scaled(self.lens, int(round(2 * self.C[0])), int(round(2 * self.C[1])))

    # ------------------------------------------------------------ mapping
    def undistort(self, raw: np.ndarray) -> np.ndarray:
        if self.lens:
            from .lens import undistort_points
            return undistort_points(self._lens(), np.asarray(raw, float))
        d = np.asarray(raw, float) - np.asarray(self.C)
        r2 = (d ** 2).sum(-1, keepdims=True)
        return np.asarray(self.C) + d / (1 + self.LAM * r2)

    def distort(self, und: np.ndarray, iters: int = 30) -> np.ndarray:
        """Inverse of undistort (fixed-point iteration, as in the user's tool)."""
        if self.lens:
            from .lens import distort_points
            return distort_points(self._lens(), np.asarray(und, float))
        C = np.asarray(self.C)
        pu = np.asarray(und, float)
        pd = pu.copy()
        for _ in range(iters):
            d = pd - C
            r2 = (d ** 2).sum(-1, keepdims=True)
            pd = pd + (pu - (C + d / (1 + self.LAM * r2)))
        return pd

    def nadir(self) -> np.ndarray:
        """Bed point straight below the lens (measured, or approximated by the image centre)."""
        if self.nadir_xy is not None:
            return np.asarray(self.nadir_xy, float)
        return self.raw_to_bed(np.array([self.C], float))[0]

    def lift(self, bed_xy: np.ndarray, surface: float) -> np.ndarray:
        """Where a point at `surface` mm above the bed appears, expressed as the bed
        point with the same image position (central projection from the lens)."""
        if abs(surface) < 1e-9 or self.cam_height <= 0 or self.cam_height <= surface:
            return np.asarray(bed_xy, float)
        n = self.nadir()
        return n + (np.asarray(bed_xy, float) - n) * (self.cam_height / (self.cam_height - surface))

    def bed_to_raw(self, bed_xy: np.ndarray, surface: float | None = None) -> np.ndarray:
        s = self.surface if surface is None else surface
        return self.distort(apply_h(np.array(self.H), self.lift(bed_xy, s)))

    def raw_to_surface(self, raw: np.ndarray, surface: float | None = None) -> np.ndarray:
        """Inverse of bed_to_raw with height correction: raw pixel -> point on the work surface."""
        s = self.surface if surface is None else surface
        p = self.raw_to_bed(raw)
        if abs(s) < 1e-9 or self.cam_height <= 0 or self.cam_height <= s:
            return p
        n = self.nadir()
        return n + (p - n) * ((self.cam_height - s) / self.cam_height)

    def raw_to_bed(self, raw: np.ndarray) -> np.ndarray:
        return apply_h(np.linalg.inv(np.array(self.H)), self.undistort(raw))

    def for_image(self, width: int, height: int) -> "OverviewCalibration":
        """The same calibration for a photo taken at another resolution
        (e.g. a 1920x1080 preview of a 3840x2160 calibration). Exact: all pixel
        coordinates scale by s, the lens term by 1/s^2."""
        s = width / (2.0 * self.C[0])
        if abs(s - 1) < 1e-9:
            return self
        S = np.diag([s, s, 1.0])
        return OverviewCalibration((self.C[0] * s, self.C[1] * s), self.LAM / (s * s),
                                   (S @ np.array(self.H)).tolist(), self.rms_mm, self.lens, self.cam_height,
                                   self.surface, self.nadir_xy)

    # --------------------------------------------------------- rectifying
    def remap_grid(self, width_mm: float, height_mm: float, px_per_mm: float,
                   surface: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Raw-image sample coordinates for every output pixel (row 0 = back of the bed)."""
        w, h = int(round(width_mm * px_per_mm)), int(round(height_mm * px_per_mm))
        xs = (np.arange(w) + 0.5) / px_per_mm
        ys = height_mm - (np.arange(h) + 0.5) / px_per_mm
        X, Y = np.meshgrid(xs, ys)
        raw = self.bed_to_raw(np.stack([X, Y], -1).reshape(-1, 2), surface).reshape(h, w, 2)
        return raw[..., 0], raw[..., 1]

    # ----------------------------------------------------------- fitting
    @classmethod
    def fit(cls, raw_px, bed_mm, image_size, lam_range=(-4e-8, 4e-8), steps=81,
            lens: dict | None = None) -> "OverviewCalibration":
        """raw_px: clicked cross centres in the raw photo; bed_mm: their true positions.
        Needs >= 4 points; >= 6 well spread points also determine the lens term."""
        raw_px = np.asarray(raw_px, float)
        bed_mm = np.asarray(bed_mm, float)
        C = (image_size[0] / 2.0, image_size[1] / 2.0)
        if lens:   # lens known from the chessboard: only the plane is left to fit
            c = cls(C, 0.0, lens=lens)
            c.H = fit_homography(bed_mm, c.undistort(raw_px)).tolist()
            err = c.raw_to_bed(raw_px) - bed_mm
            c.rms_mm = float(np.sqrt((err ** 2).sum(1).mean()))
            c.points = (raw_px.tolist(), bed_mm.tolist())
            return c
        best = None
        lams = [0.0] if len(raw_px) < 6 else np.linspace(*lam_range, steps)

        def score(lam):
            c = cls(C, float(lam))
            und = c.undistort(raw_px)
            H = fit_homography(bed_mm, und)
            c.H = H.tolist()
            err = c.raw_to_bed(raw_px) - bed_mm
            return float(np.sqrt((err ** 2).sum(1).mean())), c

        for lam in lams:
            e, c = score(lam)
            if best is None or e < best[0]:
                best = (e, c)
        if len(lams) > 1:  # refine around the best value
            step = (lam_range[1] - lam_range[0]) / (steps - 1)
            for lam in np.linspace(best[1].LAM - step, best[1].LAM + step, 41):
                e, c = score(lam)
                if e < best[0]:
                    best = (e, c)
        best[1].rms_mm = best[0]
        # the clicked points stay with the alignment (not a dataclass field): with them a later
        # lens calibration can fit the alignment again exactly (store.CameraConfig.rebase_alignments)
        best[1].points = (raw_px.tolist(), bed_mm.tolist())
        return best[1]

    # ---------------------------------------------------------------- io
    def to_dict(self) -> dict:
        # "H" in the user's overview tool maps image -> bed; keep that meaning
        # for compatibility and store our direction under its own key.
        return {"C": list(self.C), "LAM": self.LAM, "H": np.linalg.inv(np.array(self.H)).tolist(),
                "H_bed_to_img": [list(r) for r in np.array(self.H).tolist()], "rms_mm": self.rms_mm,
                "lens": self.lens, "cam_height": self.cam_height}

    @classmethod
    def from_dict(cls, d: dict) -> "OverviewCalibration":
        H = d.get("H_bed_to_img") or np.linalg.inv(np.array(d["H"])).tolist()
        return cls(tuple(d["C"]), float(d["LAM"]), H, d.get("rms_mm"), d.get("lens"), float(d.get("cam_height", 0.0)))

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f)

    @classmethod
    def load(cls, path: str) -> "OverviewCalibration":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


def rectify(img: np.ndarray, grid: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """Bilinear sampling of img (h, w, c uint8) at the grid from remap_grid()."""
    x, y = grid
    try:
        import cv2
        return cv2.remap(img, x.astype(np.float32), y.astype(np.float32), cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    except ImportError:
        pass
    h, w = img.shape[:2]
    x0 = np.clip(np.floor(x).astype(np.int32), 0, w - 2)
    y0 = np.clip(np.floor(y).astype(np.int32), 0, h - 2)
    fx = np.clip(x - x0, 0, 1)[..., None]
    fy = np.clip(y - y0, 0, 1)[..., None]
    a = img.astype(np.float32)
    o = (a[y0, x0] * (1 - fx) * (1 - fy) + a[y0, x0 + 1] * fx * (1 - fy)
         + a[y0 + 1, x0] * (1 - fx) * fy + a[y0 + 1, x0 + 1] * fx * fy)
    outside = (x < 0) | (y < 0) | (x > w - 1) | (y > h - 1)
    o[outside] = 0
    return o.clip(0, 255).astype(np.uint8)


# ------------------------------------------------------------ head camera
@dataclass
class HeadCalibration:
    mm_per_px: float = 0.05
    rot_deg: float = 0.0
    offset: tuple[float, float] = (0.0, 0.0)   # image centre relative to the laser spot, mm
    image_size: tuple[int, int] = (640, 480)

    def pixel_to_world(self, head_xy, px) -> np.ndarray:
        px = np.asarray(px, float)
        c = np.array(self.image_size, float) / 2
        d = (px - c) * np.array([1.0, -1.0]) * self.mm_per_px   # image y runs down
        r = math.radians(self.rot_deg)
        R = np.array([[math.cos(r), -math.sin(r)], [math.sin(r), math.cos(r)]])
        return np.asarray(head_xy, float) + np.asarray(self.offset) + d @ R.T

    def footprint_mm(self) -> tuple[float, float]:
        return self.image_size[0] * self.mm_per_px, self.image_size[1] * self.mm_per_px

    @classmethod
    def fit_two_points(cls, head_xy, px_a, px_b, world_a, world_b, image_size) -> "HeadCalibration":
        """One photo at head position head_xy shows two crosses with known world positions."""
        c = np.array(image_size, float) / 2
        da = (np.asarray(px_a, float) - c) * np.array([1.0, -1.0])
        db = (np.asarray(px_b, float) - c) * np.array([1.0, -1.0])
        vp = db - da
        vw = np.asarray(world_b, float) - np.asarray(world_a, float)
        scale = np.linalg.norm(vw) / max(1e-9, np.linalg.norm(vp))
        rot = math.atan2(vw[1], vw[0]) - math.atan2(vp[1], vp[0])
        R = np.array([[math.cos(rot), -math.sin(rot)], [math.sin(rot), math.cos(rot)]])
        offset = np.asarray(world_a, float) - np.asarray(head_xy, float) - (da * scale) @ R.T
        return cls(float(scale), math.degrees(rot), (float(offset[0]), float(offset[1])),
                   (int(image_size[0]), int(image_size[1])))

    def qt_transform_params(self, head_xy) -> tuple:
        """(m11, m12, m21, m22, dx, dy) mapping image pixels to bed mm (Qt row-vector form)."""
        r = math.radians(self.rot_deg)
        c, s_ = math.cos(r), math.sin(r)
        k = self.mm_per_px
        cx, cy = self.image_size[0] / 2, self.image_size[1] / 2
        tx = head_xy[0] + self.offset[0]
        ty = head_xy[1] + self.offset[1]
        m11, m21, dx = k * c, k * s_, tx - k * (c * cx + s_ * cy)
        m12, m22, dy = k * s_, -k * c, ty - k * (s_ * cx - c * cy)
        return m11, m12, m21, m22, dx, dy

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "HeadCalibration":
        return cls(d["mm_per_px"], d["rot_deg"], tuple(d["offset"]), tuple(d["image_size"]))

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f)

    @classmethod
    def load(cls, path: str) -> "HeadCalibration":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


def _bed_grid(h: int, w: int, m, step: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Bed mm of the pixels (centres of step x step blocks) of a picture laid with m (qt_transform_params)."""
    x, y = (np.arange(0, n, step, dtype=np.float32) + step / 2 for n in (w, h))
    return (m[0] * x[None, :] + m[2] * y[:, None] + m[4]), (m[1] * x[None, :] + m[3] * y[:, None] + m[5])


def _depth(bx, by, m, h: int, w: int) -> np.ndarray:
    """How far (mm) the bed points lie inside a picture h x w laid with m; negative outside."""
    k = math.hypot(m[0], m[1])
    dx, dy = bx - m[4], by - m[5]
    u, v = (m[0] * dx + m[1] * dy) / k, (m[2] * dx + m[3] * dy) / k        # along its sides, mm
    return np.minimum(np.minimum(u, w * k - u), np.minimum(v, h * k - v))


def _smooth(d, ramp: float) -> np.ndarray:
    q = np.clip(d / ramp, 0, 1)
    return q * q * (3 - 2 * q)


def seam_alpha(h: int, w: int, m, below, ramp_mm: float) -> np.ndarray:
    ""
    out = np.full((h, w), 255, np.uint8)
    if ramp_mm <= 0 or not below:
        return out
    k = math.hypot(m[0], m[1])
    step = max(1, max(h, w) // 480)
    bx, by = _bed_grid(h, w, m, step)
    mid, reach = (float(bx.mean()), float(by.mean())), k * math.hypot(w, h) / 2
    under = None
    for mb, hb, wb in below:
        kb = math.hypot(mb[0], mb[1])
        cx, cy = mb[0] * wb / 2 + mb[2] * hb / 2 + mb[4], mb[1] * wb / 2 + mb[3] * hb / 2 + mb[5]
        if math.hypot(cx - mid[0], cy - mid[1]) < reach + kb * math.hypot(wb, hb) / 2:
            d = _depth(bx, by, mb, hb, wb)
            under = d if under is None else np.maximum(under, d)
    if under is None:
        return out
    # a block or a pixel at the rim of the picture below counts as not covered: never see-through there
    a = 1 - (1 - _smooth(_depth(bx, by, m, h, w), ramp_mm)) * _smooth(under - (step + 1) * k, ramp_mm)
    a = np.round(a * 255).astype(np.uint8)
    return a if step == 1 else np.repeat(np.repeat(a, step, 0), step, 1)[:h, :w]


def _scan_axis(a, b, foot, overlap, limit, shift) -> tuple[float, float, float]:
    """(first place, last place, number of pictures) of the head along one axis. The outer pictures lie with their
    edge on the edge of the area, or as far out as the head can go; math.inf pictures: there is no end to them."""
    first, last = a + foot / 2, b - foot / 2
    if last < first:                                    # one picture covers it: in the middle
        first = last = (a + b) / 2
    first, last = (min(max(q - shift, 0.0), limit) for q in (first, last))
    step = foot * (1 - overlap)
    q = (last - first) / step if step > 0 else math.inf
    return first, last, 1 + max(0, math.ceil(q - 1e-9)) if math.isfinite(q) else math.inf


def scan_grid(x0, y0, x1, y1, footprint, overlap=0.15, limits=(1e9, 1e9), shift=(0.0, 0.0)) -> tuple[float, float]:
    """Pictures across and up that scan_positions() takes for the rectangle (math.inf: there is no end to them)."""
    return (_scan_axis(x0, x1, footprint[0], overlap, limits[0], shift[0])[2],
            _scan_axis(y0, y1, footprint[1], overlap, limits[1], shift[1])[2])


def scan_positions(x0, y0, x1, y1, footprint, overlap=0.15, limits=(443.0, 397.0), shift=(0.0, 0.0)):
    """Head positions (laser spot coordinates, 0..limits) whose pictures cover the rectangle; serpentine order.
    shift: the middle of the picture beside the laser spot. First and last row and column are fixed, the others lie
    evenly between them, never further apart than the overlap allows."""
    ax = _scan_axis(x0, x1, footprint[0], overlap, limits[0], shift[0])
    ay = _scan_axis(y0, y1, footprint[1], overlap, limits[1], shift[1])
    xs, ys = ([float(q) for q in np.linspace(*a)] for a in (ax, ay))
    return [(x, y) for j, y in enumerate(ys) for x in (xs if j % 2 == 0 else xs[::-1])]


class _Seen:
    """Where the pictures lie on the bed: size mm, turned by rot degrees, their middle `shift` beside the laser spot.
    Reckoned with the turned pictures themselves, not with an upright rectangle inside them."""

    def __init__(self, size, rot, limits, shift):
        r = math.radians(rot)
        self.half, self.c, self.s = (size[0] / 2, size[1] / 2), math.cos(r), math.sin(r)
        self.limits, self.shift = limits, shift
        # half extent of the turned picture along x and y of the bed
        self.reach = (self.half[0] * abs(self.c) + self.half[1] * abs(self.s),
                      self.half[0] * abs(self.s) + self.half[1] * abs(self.c))

    def covers(self, place, x, y, tol=1e-6) -> np.ndarray:
        dx, dy = x - place[0] - self.shift[0], y - place[1] - self.shift[1]
        return ((np.abs(dx * self.c + dy * self.s) <= self.half[0] + tol)
                & (np.abs(dy * self.c - dx * self.s) <= self.half[1] + tol))

    def reachable(self, x, y, tol=1e-7) -> np.ndarray:
        """Is there any place of the head, up to the edge of its way, whose picture shows the point? The turned
        rectangle of these places and the way of the head meet unless one of their four axes parts them."""
        hx, hy = self.limits[0] / 2, self.limits[1] / 2
        dx, dy = x - self.shift[0] - hx, y - self.shift[1] - hy        # from the middle of the way
        c, s = abs(self.c), abs(self.s)
        return ((np.abs(dx) <= hx + self.reach[0] + tol) & (np.abs(dy) <= hy + self.reach[1] + tol)
                & (np.abs(dx * self.c + dy * self.s) <= self.half[0] + hx * c + hy * s + tol)
                & (np.abs(dy * self.c - dx * self.s) <= self.half[1] + hx * s + hy * c + tol))

    def places(self, x, y) -> list:
        """Places that show the point: the corners of what is left of the turned rectangle inside the way of the head."""
        a, b = self.half
        poly = [(x - self.shift[0] + u * self.c - v * self.s, y - self.shift[1] + u * self.s + v * self.c)
                for u, v in ((-a, -b), (a, -b), (a, b), (-a, b))]
        for axis, sign, edge in ((0, 1, 0.0), (0, -1, self.limits[0]), (1, 1, 0.0), (1, -1, self.limits[1])):
            out = []
            for p, q in zip(poly, poly[1:] + poly[:1]):
                dp, dq = sign * (p[axis] - edge), sign * (q[axis] - edge)
                if dp >= -1e-7:
                    out.append(p)
                if (dp >= -1e-7) != (dq >= -1e-7):
                    k = dp / (dp - dq)
                    out.append((p[0] + k * (q[0] - p[0]), p[1] + k * (q[1] - p[1])))
            poly = out
            if not poly:
                return []
        poly.append((sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)))
        return [(min(max(px, 0.0), self.limits[0]), min(max(py, 0.0), self.limits[1])) for px, py in poly]


def _raster(x0, y0, x1, y1, step, most) -> tuple[np.ndarray, np.ndarray]:
    """Points of a rectangle up to its very edge, at most `step` apart, but not many more than `most`."""
    w, h = max(0.0, x1 - x0), max(0.0, y1 - y0)
    step = max(step, math.sqrt(w * h / most), max(w, h) / most * 4)
    gx, gy = np.meshgrid(np.linspace(x0, x1, 2 + int(w / step)), np.linspace(y0, y1, 2 + int(h / step)))
    return gx.ravel(), gy.ravel()


_STEP = 0.1              # mm between the points the edges of an area are looked at
_SURE = 0.075            # so deep a point lies in a picture that everything up to the next point is covered too


def scan_cover(rect, size, rot, overlap=0.15, limits=(443.0, 397.0), shift=(0.0, 0.0), foot=None):
    ""
    x0, y0, x1, y1 = rect
    seen = _Seen(size, rot, limits, shift)
    sure = _Seen((size[0] - 2 * _SURE, size[1] - 2 * _SURE), rot, limits, shift)
    rim = min(1.0, min(size) / 10)
    well = _Seen((size[0] - 2 * rim, size[1] - 2 * rim), rot, limits, shift)
    places = scan_positions(*rect, foot, overlap, limits, shift)
    # inside, the grid leaves no gap; one begins where the outer pictures end. There it is looked at finely.
    lo = [min(p[k] for p in places) + shift[k] - foot[k] / 2 for k in (0, 1)]
    hi = [max(p[k] for p in places) + shift[k] + foot[k] / 2 for k in (0, 1)]
    parts = [_raster(*rect, 0.25, 40000)]
    for strip in ((x0, y0, min(lo[0], x1), y1), (max(hi[0], x0), y0, x1, y1),
                  (x0, y0, x1, min(lo[1], y1)), (x0, max(hi[1], y0), x1, y1)):
        if strip[2] - strip[0] > 1e-6 and strip[3] - strip[1] > 1e-6:
            parts.append(_raster(*strip, _STEP, 80000))
    x, y = (np.concatenate(q) for q in zip(*parts))
    order = np.argsort(y, kind="stable")                            # so that a picture finds its points quickly
    x, y = x[order], y[order]
    inner = np.ones(len(x), bool)
    for q, a, b, end0, end1 in ((x, lo[0], hi[0], x0, x1), (y, lo[1], hi[1], y0, y1)):
        inner &= (q >= (a + _SURE if a > end0 + 1e-6 else -math.inf)) & (q <= (b - _SURE if b < end1 - 1e-6 else math.inf))

    def still_open(by, where, over):
        out = where.copy()
        for p in over:
            a, b = np.searchsorted(y, (p[1] + shift[1] - seen.reach[1] - 1e-5, p[1] + shift[1] + seen.reach[1] + 1e-5))
            near = a + np.flatnonzero(out[a:b] & (np.abs(x[a:b] - p[0] - shift[0]) <= seen.reach[0] + 1e-5))
            out[near[by.covers(p, x[near], y[near])]] = False
        return out

    bare = still_open(seen, np.ones(len(x), bool), places)          # nothing shows them so far
    can, easy = seen.reachable(x, y), well.reachable(x, y)
    last = np.zeros(len(x), bool)                                   # the saw-tooth rim before what cannot be reached
    at = np.flatnonzero(can & ~easy)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        qx, qy = x[at] + dx * 2 * rim, y[at] + dy * 2 * rim
        last[at] |= (qx >= x0) & (qx <= x1) & (qy >= y0) & (qy <= y1) & ~seen.reachable(qx, qy)
    more = []

    def add(by, todo, most):
        """Places for the points `todo`, each one that shows most of them; at most `most`."""
        n = 0
        while len(todo) and n < most:
            i = todo[np.lexsort((y[todo], x[todo]))[0]]             # from one end on, not from the middle of a strip
            best = max(((by.covers(p, x[todo], y[todo], 1e-5), p) for p in by.places(x[i], y[i])),
                       key=lambda q: q[0].sum(), default=None)
            if best is None or not best[0].any():
                todo = todo[todo != i]
                continue
            more.append((float(best[1][0]), float(best[1][1])))
            todo, n = todo[~best[0]], n + 1

    add(sure, np.flatnonzero(still_open(sure, easy & (bare | ~inner), places)), math.inf)
    bare = still_open(seen, bare, more)
    add(seen, np.flatnonzero(bare & can & ~easy & ~last), max(12, len(places) // 4))
    bare = still_open(seen, bare, more)
    for p in more:                                                  # each one where it costs the least way
        if p in places:
            continue
        a = np.array(places)
        d = np.hypot(*(a - p).T)
        cost = np.append(d[:-1] + d[1:] - np.hypot(*(a[1:] - a[:-1]).T), d[-1])
        places.insert(int(cost.argmin()) + 1, p)
    return places, bool(bare.any())


def target_crosses(width=443.0, height=397.0, margin=40.0, nx=3, ny=3):
    """Positions of the calibration crosses to burn (well spread, inside the bed)."""
    xs = np.linspace(margin, width - margin, nx)
    ys = np.linspace(margin, height - margin, ny)
    return [(float(x), float(y)) for y in ys for x in xs]


ZONES = {"full": "Ganzes Bett", "left": "Two Zones: linke Hälfte", "right": "Two Zones: rechte Hälfte",
         "front": "Two Zones: vordere Hälfte", "back": "Two Zones: hintere Hälfte"}


def zone_rect(zone: str, doc_w: float, doc_h: float) -> tuple[float, float, float, float]:
    """(x0, y0, w, h) of the bed part a camera is aligned to."""
    return {"left": (0.0, 0.0, doc_w / 2, doc_h), "right": (doc_w / 2, 0.0, doc_w / 2, doc_h),
            "front": (0.0, 0.0, doc_w, doc_h / 2), "back": (0.0, doc_h / 2, doc_w, doc_h / 2)}.get(
        zone, (0.0, 0.0, doc_w, doc_h))


def alignment_targets(mode: str, doc_w: float, doc_h: float, pattern_w: float | None = None,
                      pattern_h: float | None = None, zone: str = "full"):
    ""
    zx, zy, zw, zh = zone_rect(zone, doc_w, doc_h)
    pw = min(pattern_w, zw * 0.9) if pattern_w else zw * 0.8
    ph = min(pattern_h, zh * 0.9) if pattern_h else zh * 0.8
    x0, y0 = zx + (zw - pw) / 2, zy + (zh - ph) / 2
    x1, y1 = x0 + pw, y0 + ph
    if mode == "manual":
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    return [(x0, y0), (xm, y0), (x1, y0), (x1, ym), (x1, y1), (xm, y1), (x0, y1), (x0, ym)]
