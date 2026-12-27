""
from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations

import numpy as np

from .calib import HeadCalibration

MARK_MM = 10.0          # the crosses of the overview alignment
MARKS = 4               # one is enough to calculate, the others show whether the board still lies as burnt
MARKS_MIN = 3
MAX_SPREAD_MM = 0.3     # a mark farther off the mean: the board was turned, or something else was found
LOOSE_SPREAD_MM = 0.6   # up to here the user may decide, with the number in front of him
MAX_SHIFT_MM = 0.5      # the board as a whole, seen by the overview camera between two photos
MAX_COARSE_MM = 1.0     # the same with a coarse picture of a large bed, never more
STIFF_MM = 0.25         # a cross farther than this beside the common move of the others is not where it was found
HAND_SHIFT_MM = 2.0     # the same for marks clicked by hand: a click is less exact
MIN_SCORE = 0.6         # a whole cross gives about 0.85, one cut off by the edge up to 0.43 (and 5 mm off)


@dataclass
class BurntBoard:
    """The board on the bed since it was burnt, in the running program only: after a restart nobody knows whether it
    still lies there. px: the crosses in the photo right after the burning, NaN = not found, None = no such photo."""
    marks: list
    frame: tuple                        # bed, zero corner and axes at the burning (head_board_ui.host_frame)
    camera: str = ""                    # camera_key: which camera took the photos and how they are turned
    px: list | None = None
    size: tuple | None = None           # of that photo
    suspect: bool = False               # the last photo compared showed it at another place
    moved: bool = False                 # and the one after it as well
    far: float = 0.0                    # how far, in the last photo compared
    restored: bool = False  # require confirmation before reusing a board across sessions

    def first(self, px, size) -> bool:
        """The photo right after the burning, the only one later ones are compared with. False: too few crosses."""
        px = [tuple(map(float, p)) for p in px]
        if np.isfinite(px).all(1).sum() < 4:
            return False
        self.px, self.size = px, tuple(size)
        return True

    def compare(self, px, size) -> float | None:
        """A later photo: how far the board moved since the first one (mm), None = nothing to compare with. One photo is
        only a suspicion, a second one in a row confirms it; one that shows the board in its place clears both."""
        if self.px is None or tuple(size) != tuple(self.size):
            return None
        try:
            far = moved_mm(self.px, px, self.marks)
        except BoardError:
            return None
        off = not far <= shift_limit(self.px, self.marks)
        self.moved, self.suspect, self.far = off and self.suspect, off, far
        return far

    def trust(self) -> None:
        """The user says that the board lies as burnt. The first photo no longer counts; the head camera, which needs
        more than a word, then burns crosses of its own (usable_board)."""
        self.px, self.suspect, self.moved, self.far = None, False, False, 0.0

    def off_by_hand(self, px, size) -> tuple[int, float]:
        """Marks clicked by hand, against the first photo: (index of the mark farthest off, mm). It is not remembered: a slip
        of the mouse looks the same and can be put right. BoardError: "shape" another picture format, "compare" fewer than
        four marks in common; then nothing is known."""
        if self.px is None:
            return 0, 0.0                       # no first photo, nothing to hold against
        k = np.divide(self.size, size)          # another resolution of the same picture
        if abs(k[0] - k[1]) > 0.01 * k[0]:
            raise BoardError("shape")
        far = shifts_mm(self.px, np.asarray(px, float) * k, self.marks)
        i = int(np.nanargmax(far))
        return i, float(far[i])


class BoardError(ValueError):
    """The text is the reason as a word: "far", "reach", "few", "spread", "compare", "shape"."""


BY_ROWS = [0, 1, 2, 4, 7, 6, 5, 3]


def numbers(marks) -> list[int]:
    """The number shown at each mark. Marks of an older Laserwerk are stored row by row: they get their numbers once
    around the bed as well. Their order in the list stays, measured places and the key stroke belong to it."""
    out = list(range(1, len(marks) + 1))
    if len(marks) == len(BY_ROWS):
        mid = [sum(m[k] for m in marks) / len(marks) for k in (0, 1)]
        way = [math.atan2(m[1] - mid[1], m[0] - mid[0]) for m in marks]
        if sorted(range(len(marks)), key=lambda i: (way[i] - way[0]) % math.tau) == BY_ROWS:
            for n, i in enumerate(BY_ROWS):
                out[i] = n + 1
    return out


def paired_offset(a, b):
    # Two independent readings. Never average away an error on one axis.
    if not all(math.isfinite(x) and math.isfinite(y) and abs(x-y) <= MAX_COARSE_MM
               for x, y in zip(a, b, strict=True)):
        raise BoardError("spread")
    return tuple((x+y)/2 for x, y in zip(a, b))


def start_ok(offset, marks) -> bool:
    """May this rough offset choose the mark? In an even pattern every cross looks alike: half a gap off, and the next
    one is measured instead without anybody noticing."""
    gap = min((math.dist(a, b) for a, b in combinations(marks, 2)), default=0.0)
    return all(math.isfinite(v) for v in offset) and math.hypot(*offset) < gap / 2


def arrivals(lines, marks, size: float) -> list[tuple[int, int]]:
    """From which side the head came when it burnt each cross, read in the lines of that job: (x, y) with +1 = it was
    moving towards higher numbers, 0 = never moved on this axis before. Every belt and spindle has some play, so the head
    stops at another place when it comes from the other side. Seen again from the same side, the play drops out.
    The upright stroke says where the cross is in x, the level one where it is in y."""
    import re
    at, last, out = [None, None], [0, 0], [[0, 0] for _ in marks]
    for line in lines:
        m = re.match(r"G0?([01])(?![0-9])", str(line).replace(" ", ""))
        if not m:
            continue
        to = [None, None]
        for k, axis in enumerate("XY"):
            v = re.search(axis + r"(-?[0-9.]+)", str(line).replace(" ", ""))
            to[k] = at[k] if v is None else float(v[1])
        if m[1] == "1" and None not in at:
            for n, c in enumerate(marks):
                for k in (0, 1):                    # the stroke runs along the other axis, through the middle
                    o = 1 - k
                    if abs(at[k] - c[k]) < 0.01 and abs(to[k] - c[k]) < 0.01 \
                            and abs(abs(at[o] - c[o]) - size / 2) < 0.01 and abs(at[o] + to[o] - 2 * c[o]) < 0.02:
                        out[n][k] = last[k]
        for k in (0, 1):
            if to[k] is not None and at[k] is not None and abs(to[k] - at[k]) > 1e-6:
                last[k] = 1 if to[k] > at[k] else -1
            at[k] = to[k] if to[k] is not None else at[k]
    return [tuple(v) for v in out]


def head_place(mark, offset) -> tuple[float, float]:
    """Where the head must stand to have the mark in the middle of its picture."""
    return float(mark[0] - offset[0]), float(mark[1] - offset[1])


def mistakable(marks, ids) -> bool:
    """Every cross looks alike. If the rough offset is wrong by just the way to other marks, the camera sees those
    instead, all with the same error and no spread. Can that happen at enough of these marks to give a result?"""
    m = np.asarray(marks, float)
    near = 2 * LOOSE_SPREAD_MM + 0.4          # two wrong crosses this alike would still pass as one offset
    for i in ids:
        for j in range(len(m)):
            if j != i:
                seen = np.linalg.norm(m[None, :] - (m[list(ids)] + m[j] - m[i])[:, None], axis=2).min(1) <= near
                if seen.sum() >= MARKS_MIN:
                    return True
    return False


def choose(marks, offset, bed, count: int = MARKS, reach=None, *, confirmed=False) -> list[int]:
    """Numbers of the marks to drive to: not to be mistaken for others (this needs marks at opposite edges, in X and
    in Y), far apart, all head places on the bed and, with reach(place), reachable for the machine. The first mark only
    when it does not work without it, the key stroke lies beside it. Checked for all before the first drive."""
    w, h = bed
    if not all(map(math.isfinite, offset)) or (not confirmed and not start_ok(offset, marks)):
        raise BoardError("far")
    there = [i for i, m in enumerate(marks)
             if 0.0 <= head_place(m, offset)[0] <= w and 0.0 <= head_place(m, offset)[1] <= h
             and (reach is None or reach(head_place(m, offset)))]

    def apart(c):
        d = [math.dist(marks[a], marks[b]) for a, b in combinations(c, 2)]
        return min(d), sum(d)
    for of in ([i for i in there if i != 0], there):
        for n in range(min(count, len(of)), MARKS_MIN - 1, -1):
            sure = [c for c in combinations(of, n) if not mistakable(marks, c)]
            if sure:
                nr = numbers(marks)                 # driven to once around, not to and fro
                return sorted(max(sure, key=apart), key=lambda i: nr[i])
    raise BoardError("reach")


def find_mark(img, look: HeadCalibration, size_mm: float = MARK_MM):
    """The burnt cross nearest to the middle of a head picture (straightened, as head_measure_picture gives it): its
    pixel, or None. The search knows only upright crosses, so the picture is turned to the axes of the bed first."""
    import cv2
    from ..core.regmarks import find_cross_in_head_image
    img = np.asarray(img)
    h, w = img.shape[:2]
    look = scaled(look, (w, h))
    a = math.radians(look.rot_deg)
    c, s = math.cos(a), math.sin(a)
    W, H = int(math.ceil(abs(c) * w + abs(s) * h)), int(math.ceil(abs(s) * w + abs(c) * h))
    # turned pixel -> pixel of the picture; both count from their middle, y runs down
    back = np.array([[c, -s], [s, c]])
    mid, turned_mid = np.array([w, h]) / 2, np.array([W, H]) / 2
    M = np.c_[back, (mid - 0.5) - back @ (turned_mid - 0.5)]     # OpenCV counts from the middle of a pixel
    fill = [float(v) for v in np.atleast_1d(np.median(img.reshape(h * w, -1), axis=0))]
    turned = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=fill)
    r = find_cross_in_head_image(turned, look.mm_per_px, size=size_mm, max_off_mm=max(w, h) * look.mm_per_px)
    if r is None or r[2] < MIN_SCORE:
        return None
    x, y = back @ (np.array(r[:2]) - turned_mid) + mid
    arm = size_mm / 2 / look.mm_per_px          # a cross cut off by the edge has no sure middle
    if not (arm <= x <= w - arm and arm <= y <= h - arm):
        return None
    return float(x), float(y)


def scaled(look: HeadCalibration, size) -> HeadCalibration:
    """The same camera in another picture size of the same shape."""
    if tuple(look.image_size) == tuple(size):
        return look
    k = look.image_size[0] / size[0]
    if abs(k - look.image_size[1] / size[1]) > 0.01 * k:
        raise BoardError("compare")
    return HeadCalibration(look.mm_per_px * k, look.rot_deg, look.offset, (int(size[0]), int(size[1])))


def each_offset(seen, look: HeadCalibration, size) -> np.ndarray:
    """What every single mark says about the way from the laser spot to the middle of the picture (mm)."""
    zero = scaled(look, size)
    zero = HeadCalibration(zero.mm_per_px, zero.rot_deg, (0.0, 0.0), zero.image_size)
    return np.array([np.asarray(m, float) - zero.pixel_to_world(at, px) for m, at, px in seen])


def measure(seen, look: HeadCalibration, size) -> tuple[HeadCalibration, float, int | None]:
    """seen: (burnt place, head place at the photo, pixel of the cross) per mark. The measuring-in, the largest
    distance (mm) of one mark from it, and which of `seen` was left out because the others agree without it (None:
    all count). Above MAX_SPREAD_MM the user has to decide; BoardError "spread" (with the mm) when it is too far
    apart for that. A board that was only pushed gives the same error at every mark: that cannot
    be seen here, only by the overview camera (shift_mm)."""
    if len(seen) < MARKS_MIN:
        raise BoardError("few")
    zero = scaled(look, size)
    each = each_offset(seen, look, size)
    if not np.isfinite(each).all():
        raise BoardError("few")

    def of(e):
        return float(np.linalg.norm(e - e.mean(0), axis=1).max())
    spread, left = of(each), None
    if spread > MAX_SPREAD_MM and len(each) > MARKS_MIN:        # one of them seen wrong?
        less, i = min((of(np.delete(each, i, 0)), i) for i in range(len(each)))
        if less <= MAX_SPREAD_MM:
            each, spread, left = np.delete(each, i, 0), less, i
    if spread > LOOSE_SPREAD_MM:
        raise BoardError("spread", spread)
    mean = each.mean(0)
    return HeadCalibration(zero.mm_per_px, zero.rot_deg, (float(mean[0]), float(mean[1])), zero.image_size), spread, left


def shift_mm(before, now, marks) -> float:
    """How far the farthest cross moved between two photos, in mm: see shifts_mm()."""
    return float(np.nanmax(shifts_mm(before, now, marks)))


def moved_mm(before, now, marks) -> float:
    ""
    a, b, m = (np.asarray(v, float).reshape(-1, 2) for v in (before, now, marks))
    if not len(a) == len(b) == len(m):
        raise BoardError("compare")
    ok = np.isfinite(a).all(1) & np.isfinite(b).all(1)
    n = int(ok.sum())
    if n < 4:
        raise BoardError("compare")
    a, b, m = a[ok], b[ok], m[ok]
    # the way on the bed that belongs to a way in the picture, nearly the same everywhere: d(mm) = A * d(px)
    A = np.linalg.lstsq(a - a.mean(0), m - m.mean(0), rcond=None)[0]
    way = (b - a) @ A

    def stiff(of):
        """(worst cross beside it, farthest move of any mark) for one push and one turn of these crosses."""
        of = list(of)
        mid, push = m[of].mean(0), way[of].mean(0)
        arm = m - mid
        side = np.c_[-arm[:, 1], arm[:, 0]]
        turn = (side[of] * (way[of] - push)).sum() / (arm[of] ** 2).sum()
        all_ = push + turn * side
        return float(np.linalg.norm(way[of] - all_[of], axis=1).max()), float(np.linalg.norm(all_, axis=1).max())
    for out in range(max(0, min(2, n - 5)) + 1):        # five that agree must stay
        off, far = min(stiff(c) for c in combinations(range(n), n - out))
        if off <= STIFF_MM:
            break
    return far


def shift_limit(px, marks) -> float:
    """From how many mm on the board counts as moved. A cross is found to a part of a pixel, so on a large bed with a
    coarse camera half a millimetre is within the noise: there it is one pixel, up to MAX_COARSE_MM."""
    a, m = np.asarray(px, float).reshape(-1, 2), np.asarray(marks, float).reshape(-1, 2)
    ok = np.isfinite(a).all(1)
    if ok.sum() < 2:
        return MAX_SHIFT_MM
    wide = np.linalg.norm(a[ok] - a[ok].mean(0), axis=1).sum()
    pixel = np.linalg.norm(m[ok] - m[ok].mean(0), axis=1).sum() / wide if wide > 0 else 0.0
    return float(min(MAX_COARSE_MM, max(MAX_SHIFT_MM, pixel)))


def lie_now(marks, found) -> list[tuple]:
    """Where all burnt marks lie on the bed when some of them were found again. found: place in bed mm or None, may be shorter than
    marks. A found one lies where it was found, the others follow the one push and turn of the stiff board."""
    m = np.asarray(marks, float) @ (1, 1j)
    ids = [i for i, p in enumerate(found) if p is not None]
    if not ids:
        return [tuple(map(float, p)) for p in marks]
    f = np.array([complex(*found[i]) for i in ids])
    a, b = m[ids] - m[ids].mean(), f - f.mean()
    k = (b * a.conj()).sum()
    turn = k / abs(k) if abs(k) > 1e-6 else 1.0
    now = (m - m[ids].mean()) * turn + f.mean()
    now[ids] = f
    return [(float(z.real), float(z.imag)) for z in now]


def shifts_mm(before, now, marks) -> np.ndarray:
    """Two photos of the overview camera, the pixels of the same crosses (NaN = not found): how far each one moved, in
    mm, NaN when it is missing in one of them. Needs no alignment; the scale of the picture at each mark comes from the marks around it."""
    a, b, m = (np.asarray(v, float).reshape(-1, 2) for v in (before, now, marks))
    if not len(a) == len(b) == len(m):
        raise BoardError("compare")
    ok = np.isfinite(a).all(1) & np.isfinite(b).all(1)
    if ok.sum() < 4:
        raise BoardError("compare")
    a, b, m = a[ok], b[ok], m[ok]
    far = np.full(len(ok), np.nan)
    for i, k in enumerate(np.nonzero(ok)[0]):
        px, mm = np.linalg.norm(a - a[i], axis=1), np.linalg.norm(m - m[i], axis=1)
        others = px > 0
        if not others.any():
            raise BoardError("compare")
        far[k] = np.linalg.norm(b[i] - a[i]) * np.max(mm[others] / px[others])
    return far
