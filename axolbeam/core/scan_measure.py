"""Read the 20 x 10 mm, 0.5 mm pitch bidirectional test field at the centre of a head image."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class FieldReading:
    shift: float   # return minus forward, in mm
    lines: tuple   # measured endpoints in the original image, front to back


def _edge(profile, threshold, reverse=False):
    a = profile[::-1] if reverse else profile
    hits = np.flatnonzero(a >= threshold)
    if not len(hits) or hits[0] == 0:
        return None
    i = hits[0]
    x = i - 1 + (threshold - a[i - 1]) / (a[i] - a[i - 1])
    return len(a) - 1 - x if reverse else x


def measure_field(image, mm_per_px, angle):
    """Reject incomplete rows, inconsistent edges and low contrast. Never infer missing speeds."""
    if not 0 < mm_per_px < .14 or not math.isfinite(angle) or abs(angle) > 15:
        return None
    a = np.asarray(image, dtype=float)
    if a.ndim == 3:
        a = a[..., :3].mean(axis=2)
    if a.ndim != 2 or not np.isfinite(a).all():
        return None
    h, w = a.shape
    pitch = .5 / mm_per_px
    if w < 26 * pitch or h < 15 * pitch:
        return None
    # Deskew the rows without hiding the camera's actual field of view.
    x = np.arange(w)
    slope = (x - w / 2) * math.tan(math.radians(angle))
    y = np.clip(np.arange(h)[:, None] + slope, 0, h - 1)
    lo = y.astype(int)
    a = a[lo, x] * (1 - (y - lo)) + a[np.minimum(lo + 1, h - 1), x] * (y - lo)
    trace = a[:, 2*w//5:3*w//5].mean(axis=1)
    peaks = np.flatnonzero((trace[1:-1] < trace[:-2]) & (trace[1:-1] <= trace[2:])) + 1
    span = round(.5 * pitch)
    peaks = peaks[(peaks >= span) & (peaks < h-span)]
    peaks = peaks[((trace[peaks-span] + trace[peaks+span]) / 2 - trace[peaks]) >= 6]
    # The pitch on the workpiece can differ from calibration at bed height.
    groups = []
    for start in range(len(peaks) - 19):
        group = peaks[start:start + 20]
        step = float((group[-1] - group[0]) / 19)
        if not .68 * pitch <= step <= 1.45 * pitch:
            continue
        if max(abs(np.diff(group) - step)) > .32 * step:
            continue
        if abs(group.mean() - h / 2) > 3 * step:
            continue
        if group[0] < step or group[-1] >= h - step:
            continue
        if start and group[0] - peaks[start - 1] < 1.35 * step:
            continue
        if start + 20 < len(peaks) and peaks[start + 20] - group[-1] < 1.35 * step:
            continue
        groups.append((group, step))
    if len(groups) != 1:
        return None
    group, step = groups[0]
    half = round(.5 * step)
    radius = int(step * .13)
    lines = []
    ends = []
    for row in group[::-1]:
        def stripe(i):
            return a[i-radius:i+radius+1].mean(axis=0)
        contrast = (stripe(row-half) + stripe(row+half)) / 2 - stripe(row)
        level = np.median(contrast[2*w//5:3*w//5])
        if level < 9:
            return None
        smooth = np.convolve(contrast, np.ones(3)/3, mode="same")
        left, right = _edge(smooth, level/2), _edge(smooth, level/2, True)
        if left is None or right is None or left < 2 or right > w-3:
            return None
        if abs((right - left) / step - 40) > 5:
            return None
        ends.append((left, right))
        lines.append(tuple((float(u), float(row + slope[round(u)])) for u in (left, right)))
    edges = np.asarray(ends)
    scale = 20 / np.median(edges[:, 1] - edges[:, 0])
    pairs = (edges[1::2] - edges[::2]) * scale
    delta = np.median(pairs, axis=0)
    if abs(delta[0] - delta[1]) > .12 or np.median(abs(pairs - delta)) > .08:
        return None
    shift = float(np.median(pairs.mean(axis=1)))
    if abs(shift) > 3:
        return None
    return FieldReading(round(shift, 3), tuple(lines))
