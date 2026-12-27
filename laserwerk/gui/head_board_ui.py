""
from __future__ import annotations

import contextlib
import math
import os
import shutil
import time

import numpy as np
from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPen

from ..camera import head_board as HB
from ..camera import orient as OR
from ..camera.head_board import BurntBoard
from . import burn_place, burnt_marks, z_height
from .camera_live import FrameView
from .first_drive import Consent
from .head_spot_ui import HeadHandDialog, HeadSpotDialog, best_mark
from .texts import num, t
from .wizard_base import GOOD
from .wizard_steps import BedMap

SETTLE_S = 1.0          # after the head reported that it stands: it stops shaking, and a slow camera catches up
LOOKS = 4               # photos from above before the user is asked whether the board was moved
TOLERANCE_MM = 0.05     # the head stands where it was sent, at the same height


class _End(Exception):
    """The row ends here: catalogue key and its values."""


class _Doubt(Exception):
    """The photos from above show the board beside its place: how far (mm)."""


def _key(cam) -> str:
    from .camera_panel import board_key
    return board_key(cam)


def usable_board(host, cam, overview):
    """The board of this run of the program, as `overview` saw it, or None. Another bed, zero corner or swapped axes
    since the burning: the marks are elsewhere now."""
    b = getattr(host, "burnt_board", None)
    if b is None or b.px is None or overview is None or cam is None or b.camera != _key(overview):
        return None
    return b if b.frame == host_frame(host) else None


def board_again(host, overviews) -> BurntBoard | None:
    """The board of an earlier run of the program, or of one whose first photo failed: the places it was burnt at were
    kept, and the alignment of the overview camera that was made on them says where each mark lay in its picture. Whether
    it still lies there the row checks with a photo before and after (BoardRow). None: not known, or the user had only
    given a word for it."""
    if burnt_marks.only_by_word():
        return None
    frame = host_frame(host)
    for cam in overviews:
        marks = burnt_marks.load(frame, _key(cam), None, frame[:2], profile=burnt_marks.owner(host), legacy=True)
        for a in reversed(cam.alignments if marks else []):
            try:
                if a.get("stale") or not OR.same(a["orient"], cam.orient()):
                    continue
                px = [next((tuple(map(float, r)) for r, b in zip(a["pts_raw"], a["pts_bed"], strict=True)
                            if math.dist(b, m) < 0.01), (math.nan, math.nan)) for m in marks]
                board = BurntBoard(marks, frame, _key(cam))
                if board.first(px, tuple(int(round(2 * c)) for c in a["C"])):
                    board.restored = True
                    return board
            except (KeyError, TypeError, ValueError):       # an alignment of an older version: without its points
                continue
    return None


def host_frame(host) -> tuple:
    """What turns a place on the bed into a place of the machine."""
    d = host.device
    return (float(host.doc.width), float(host.doc.height), float(d.width), float(d.height), d.origin, bool(d.swap_xy))


def by_cable(d) -> bool:
    """Only the serial line (or the simulator): over a network a drive may start late."""
    from ..transport import SerialTransport, SimTransport
    return (not getattr(d, "remote", False) and getattr(d, "over_pi", False) is not True
            and isinstance(getattr(d, "transport", None), (SerialTransport, SimTransport)))


RUN_UP_MM = 5.0         # so far before a cross the head stops, to come to it from the side it was burnt from


def burnt_from(marks, bed) -> list[tuple[float, float]]:
    """For every cross the side the head came from when it was burnt, (x, y) each -1 or +1 as seen from the cross. The job
    is made again as OverviewWizard.burn makes it: the same marks give the same order of the strokes."""
    from ..core.document import Document, Layer
    from ..core.gcode import GcodeOptions, generate
    from .camera_panel import OverviewWizard, marks_shapes
    ways = [(0, 0)] * len(marks)
    with contextlib.suppress(Exception):                    # not to be found out: then one side for all
        doc = Document(*bed)
        layer = doc.layers[0] = Layer(0)
        layer.mode, layer.action, layer.auto_values = "line", "score", False
        for s in marks_shapes(marks, 0):
            doc.add(s)
        ways = HB.arrivals(generate(doc, GcodeOptions()).lines, marks, OverviewWizard.MARK_MM)
    usual = [1 if sum(w[k] for w in ways) > 0 else -1 for k in (0, 1)]      # for the first one, before the first stroke
    return [tuple(-float(w[k] or usual[k]) for k in (0, 1)) for w in ways]


def plan(host, d, board, guess, overview, *, confirmed=False) -> tuple[list[int], list, list, tuple | None, list]:
    """(marks, head places on the bed, the same for the machine, place of the machine for the overview photo or None, for
    every mark the place of the machine from where the head comes to it or None).
    Every target is converted and checked here, before the first drive; else BoardError."""
    w, h = float(host.doc.width), float(host.doc.height)
    limits = [d._axis_limits(i) for i in (0, 1)]

    def reach(place) -> bool:
        return all(lo <= v <= hi for v, (lo, hi) in zip(host._to_machine(place), limits))
    ids = HB.choose(board.marks, guess, (w, h), reach=reach, confirmed=confirmed)
    park = None
    if overview.park:
        park = tuple(map(float, host.camera_panel.store.park_xy or (0.0, h)))
        if not (0.0 <= park[0] <= w and 0.0 <= park[1] <= h and reach(park)):
            raise HB.BoardError("reach")
        park = host._to_machine(park)
    places = [HB.head_place(board.marks[i], guess) for i in ids]
    sides, before = burnt_from(board.marks, (w, h)), []
    for i, p in zip(ids, places):
        # at the edge the way is shorter, on this axis or on both
        q = [min(max(p[k] + sides[i][k] * RUN_UP_MM, min(0.0, p[k])), max((w, h)[k], p[k])) for k in (0, 1)]
        q = next((c for c in (tuple(q), (q[0], p[1]), (p[0], q[1])) if math.dist(c, p) > 0.5 and reach(c)), None)
        before.append(None if q is None else host._to_machine(q))
    return ids, places, [host._to_machine(p) for p in places], park, before


class BoardPicture(BedMap):
    """Static overview. The selection advances only with the real camera run."""

    def __init__(self, parent=None):
        super().__init__(100.0, 100.0, parent)
        self.setCursor(Qt.ArrowCursor)
        self.setMinimumSize(260, 150)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)      # only to look at
        self.way: list[int] = []

    def show_board(self, board, ids) -> None:
        self.bed, self.marks, self.way = board.frame[:2], list(board.marks), list(ids)
        self.numbers = HB.numbers(self.marks)
        x, y = [m[0] for m in self.marks], [m[1] for m in self.marks]
        self.sample = (max(0.0, min(x) - 20), max(0.0, min(y) - 20), min(self.bed[0], max(x) + 20),
                       min(self.bed[1], max(y) + 20), "")
        self.live(None)

    def live(self, mark: int | None) -> None:
        """None: idle overview. -1: away from the marks."""
        self._live = mark is not None
        if self._live:
            if self.selected in self.way and self.selected != mark:
                self.done.add(self.selected)
            self.selected, self.head = mark, self.marks[mark] if mark >= 0 else None
        else:
            self.done, self.selected, self.head = set(), -1, None
        self.update()


class RowView(FrameView):
    ""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(200, 150)
        self.message = t("spot.wait")
        self.painter_hook = self._mark
        self._thumbnail = QTimer(self)
        self._thumbnail.setSingleShot(True)
        self._thumbnail.timeout.connect(self._forget)
        self._numbers = []
        self.hits = {}
        self._index = -1
        self._cam = self._feed = self._found = self._last = None
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._tick)

    def follow(self, cam) -> None:
        """cam: show this camera. None: let it go."""
        if cam is self._cam:
            return
        if self._feed is not None:
            self._clock.stop()
            self._feed.release()
        self._thumbnail.stop()
        self._forget()
        self._cam, self._feed, self._found, self._last, self.img = cam, None, None, None, None
        if cam is not None:
            from .camera_panel import feed
            self._feed = feed(cam.source).start()
            self._clock.start(100)
        self.update()

    def next(self, _mark: int = -1) -> None:
        """The head drives on: the live picture again."""
        self._index = _mark
        self._found = self._last = None
        self.update()

    def _forget(self):
        self.pip = None
        self.update()

    def found(self, img, at) -> None:
        """The picture that was measured stays until the head drives on, with the cross that was found or without."""
        from ..camera.capture import array_to_qimage
        if self._cam is not None:
            self.set_frame(array_to_qimage(img))
            self._found = (at,)
            if at is not None and 0 <= self._index < len(self._numbers):
                # Keep the last hit as a labelled inset. The live feed never waits for this timer.
                from PySide6.QtGui import QPainter
                from PySide6.QtCore import QRectF
                self.pip = self.img.copy()
                w, h = self.pip.width(), self.pip.height()
                with QPainter(self.pip) as painter:
                    self._mark(painter, w, h, 1)
                    band = QRectF(0, 0, w, h * .22)
                    painter.fillRect(band, QColor(9, 20, 35, 220))
                    font = painter.font()
                    font.setPixelSize(max(10, int(min(w / 9, h * .16))))
                    painter.setFont(font)
                    painter.setPen(QColor(GOOD))
                    painter.drawText(band, Qt.AlignCenter, t("pic.hit", i=self._numbers[self._index]))
                self.hits[self._index] = self.pip.scaled(480, 320, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self._thumbnail.start(1500)

    def overview(self):
        """One labelled image per measured cross. Replace the first warm-up image on the return visit."""
        from PySide6.QtGui import QImage, QPainter
        if not self.hits:
            return None
        cols = min(2, len(self.hits))
        grid = QImage(cols * 484, ((len(self.hits)+cols-1)//cols) * 324, QImage.Format_RGB32)
        grid.fill(QColor("#0e1626"))
        with QPainter(grid) as p:
            for i, img in enumerate(self.hits.values()):
                p.drawImage(i % cols * 484 + (484-img.width())//2,
                            i // cols * 324 + (324-img.height())//2, img)
        return grid

    def _tick(self) -> None:
        img = self._feed.frame if self._feed is not None and self._found is None else None
        if img is not None and img is not self._last:           # a slow camera: the same picture is not made again
            from ..camera.capture import array_to_qimage
            from .camera_panel import head_live_picture
            self._last = img
            self.set_frame(array_to_qimage(head_live_picture(self._cam, img)))

    def _mark(self, p, w: int, _h: int, _s: float) -> None:
        """In pixels of the picture."""
        if self.img is None or self._found is None or self._found[0] is None:
            return
        x, y = self._found[0]
        r = w / 9
        for width, color in ((r / 5, QColor(74, 222, 128, 70)), (r / 14, QColor(GOOD))):
            p.setPen(QPen(color, width))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x, y), r, r)
        for a, b in (((-r, 0), (-r / 3, 0)), ((r, 0), (r / 3, 0)), ((0, -r), (0, -r / 3)), ((0, r), (0, r / 3))):
            p.drawLine(QPointF(x + a[0], y + a[1]), QPointF(x + b[0], y + b[1]))


class _Record:
    """The pictures of one row and what was read in them, for looking it up later: kopfkamera_abfahren/<time> beside the
    settings, the last rows only. Trouble with the disk never disturbs the row."""
    KEEP = 5

    def __init__(self):
        from .ui14 import config_dir
        self.dir = os.path.join(config_dir(), "kopfkamera_abfahren", time.strftime("%Y-%m-%d_%H-%M-%S"))
        self.lines: list[str] = []

    def add(self, line: str) -> None:
        self.lines.append(line)
        self._try(lambda: self._text())

    def _text(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(self.dir, "protokoll.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")

    def picture(self, name: str, img) -> None:
        """The picture as the camera gave it (RGB)."""
        def write():
            import cv2
            os.makedirs(self.dir, exist_ok=True)
            a = np.asarray(img)
            ok, buf = cv2.imencode(".png", a[:, :, ::-1] if a.ndim == 3 else a, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            if ok:
                with open(os.path.join(self.dir, name + ".png"), "wb") as f:
                    f.write(buf.tobytes())
        self._try(write)

    def tidy(self) -> None:
        def old():
            root = os.path.dirname(self.dir)
            for d in sorted(x for x in os.listdir(root) if x[:2] == "20")[:-self.KEEP]:
                shutil.rmtree(os.path.join(root, d), ignore_errors=True)
        self._try(old)

    @staticmethod
    def _try(what) -> None:
        with contextlib.suppress(Exception):
            what()


class BoardRow(QObject):
    said = Signal(str)                  # one sentence for the page, from any thread
    at_mark = Signal(int)               # the mark the head drives to now, -1 = none
    found = Signal(object, object)      # the picture just measured and the pixel of the cross in it, or None
    looked = Signal(str)                # how the board lay in a photo from above, for the record
    ended = Signal(object, str)         # (result, "") or (None, why); result: (HeadCalibration, spread, picture, pixel)

    def __init__(self, host, window, cam, overview, board, look, guess, alive, parent=None, *, confirmed=False):
        """window: the assistant with the STOP. guess: where the camera sits beside the laser, roughly.
        alive(): the page is still the one that asked."""
        super().__init__(parent)
        self.host, self.window, self.cam, self.overview = host, window, cam, overview
        self.board, self.look, self.guess, self.alive = board, look, tuple(map(float, guess)), alive
        self.confirmed = confirmed
        self.doubt = None                       # how far (mm) the board seemed to lie off when the row ended
        self._run = None
        self._runner = None
        self._timer = QTimer(self)      # a STOP from elsewhere ends the row also during a slow photo
        self._timer.timeout.connect(self._watch)

    @property
    def running(self) -> bool:
        return self._run is not None

    # ------------------------------------------------------------------ start and end, in the window thread
    def start(self) -> str:
        """"" = it runs. Otherwise the sentence why nothing started."""
        from .camera_panel import _Runner, board_key
        from .head_pad import position_problem
        host = self.host
        d = host.drv_now()
        if self.running:
            return t("headlens.blocks")
        if d is None:
            return t("setup.hc.why.offline")
        if not by_cable(d):
            return t("headlens.direct")
        try:
            way = plan(host, d, self.board, self.guess, self.overview, confirmed=self.confirmed)
        except HB.BoardError as e:
            return t("board.why." + e.args[0])
        stops, link, cancelled = d.stop_count, getattr(d, "reconnects", 0), getattr(host, "_stop_n", 0)
        frame, cams = host_frame(host), (repr(self.cam.to_dict()), board_key(self.overview))

        def valid() -> bool:
            """No STOP since the click, same connection, no alarm, position known, nothing else on its way."""
            return (self.alive() and host.drv_now() is d and d.stop_count == stops
                    and getattr(host, "_stop_n", 0) == cancelled and getattr(d, "connected", True)
                    and getattr(d, "reconnects", 0) == link and getattr(d, "alarm", None) is None
                    and not d.busy and not getattr(d, "homing_active", False)
                    and not (d.status.state or "").startswith(("Alarm", "Door", "Hold", "Home"))
                    and (getattr(d, "homed", False) or getattr(d, "manual_zero", False))
                    and host_frame(host) == frame and getattr(host, "burnt_board", None) is self.board
                    and (repr(self.cam.to_dict()), board_key(self.overview)) == cams)

        def why_not() -> str:
            if not valid():
                return position_problem(d) or t("board.stopped")
            if not (d.status.state or "").startswith("Idle"):
                return t("headlens.run.wait")
            return host._search_waits(d) or host.search_blocks(d) or position_problem(d)
        why = why_not()
        if why:
            return why
        if not host._confirm_real(t("board.what"), beam=False):
            return t("board.stopped")
        why = why_not()
        if why:
            return why
        self._runner = _Runner(host)
        run = self._run = {"drv": d, "valid": valid, "stopped": False, "stops": stops}
        feed = host.jog_speed()

        def work():
            with d.order(stops):                # the count at the click, even if STOP overtook _Runner.run
                return self._steps(run, d, way, feed)
        try:
            self._runner.run(work, lambda res, err: self._ended(run, res, err), Consent(host, self.window))
        except Exception as e:  # noqa: BLE001 - no thread: nothing runs
            self._runner.jobs.clear()
            self._runner.active = 0
            self._run = None
            return t("board.failed", why=e)
        if self._run is run:                    # the one question for everything else on this laser (search_blocks)
            host._headlens_owner, host._headlens_drv = run, d
            self._timer.start(100)
        return ""

    def _watch(self) -> None:
        if self._run is not None and not self._run["valid"]():
            self.stop()

    def stop(self, why: str | None = None) -> None:
        """STOP, the window closes, another page: nothing drives on, nothing is measured."""
        run = self._run
        if run is None:
            return
        run["stopped"] = True
        self._release(run)
        self._runner.revoke()
        self.ended.emit(None, why or t("board.stopped"))

    def _release(self, run) -> None:
        self._run = None
        self._timer.stop()
        if getattr(self.host, "_headlens_owner", None) is run:
            self.host._headlens_owner = self.host._headlens_drv = None

    def _ended(self, run, res, err) -> None:
        if self._run is not run:                # stopped meanwhile: nothing of it is used
            return
        if not run["valid"]():
            self.stop()
            return
        if err is not None or isinstance(res, str):
            self.stop(t("board.failed", why=err) if err is not None else res)
            return
        self._release(run)
        self.ended.emit(res, "")

    # ------------------------------------------------------------------ the row, beside the window
    def _steps(self, run, d, way, feed):
        """The result, or the sentence why there is none."""
        from .camera_panel import (apply_image_settings, camera_move, frame_from_feed, geometry_only,
                                   head_measure_picture)
        from ..camera.detect import find_crosses
        board, rec = self.board, _Record()
        ids, places, targets, park, run_up = way
        nr = HB.numbers(board.marks)

        def note(text: str) -> None:
            rec.add(text)
            self.looked.emit(text)

        def ok() -> bool:
            return not run["stopped"] and run["valid"]()

        def standing(at, z):
            """A fresh report: the head stands at `at` (None: anywhere) and at the height z."""
            if not ok():
                raise _End("board.stopped")
            st = d.query_status()
            if not ok():
                raise _End("board.stopped")
            m = st.mpos
            if not (st.state or "").startswith("Idle") or m is None or len(m) < 3 or not all(map(math.isfinite, m)) \
                    or (z is not None and abs(m[2] - z) > TOLERANCE_MM) \
                    or (at is not None and any(abs(m[i] - at[i]) > TOLERANCE_MM for i in (0, 1))):
                raise _End("board.moved")
            return m

        last = None                             # where the row put the head: never drive on from elsewhere

        def go(at, settle=True):
            nonlocal last
            standing(last, z)
            with camera_move():
                if not ok():
                    raise _End("board.stopped")
                try:
                    d.jog_to(*at, feed)
                    d.wait_idle(60.0)
                except Exception:
                    if not run["stopped"] and d.connected and d.stop_count == run["stops"]:
                        d.jog_cancel()          # timeout or lost answer: a jog may still be running
                    raise
            last = at
            if settle:
                time.sleep(SETTLE_S)

        def photo(cam):
            m = standing(last, z)
            img = frame_from_feed(cam.source, max(2, int(cam.settings.get("warmup", 3))))
            standing(last if last is not None else m[:2], z)
            return img

        def lies_still(ref, size, name):
            """The overview camera: the board where it lay in the photo `ref`? Photos until one says yes; the crosses of
            that one. A shift can only be seen here: to the head camera it looks like another offset."""
            if park is not None:
                go(park)
            self.said.emit(t("board.look"))
            best = None
            for k in range(1, LOOKS + 1):
                raw = photo(self.overview)
                rec.picture(f"oben_{name.rsplit('.', 1)[-1]}_{k}", raw)
                img = apply_image_settings(raw, geometry_only(self.overview.settings))
                px = find_crosses(img, np.array(board.marks, float))
                if px is None or (img.shape[1], img.shape[0]) != tuple(size):
                    continue
                try:
                    far = HB.moved_mm(ref, px, board.marks)
                except HB.BoardError:           # too few crosses that both photos have
                    continue
                n = int(np.isfinite(np.asarray(px, float)).all(1).sum())
                note(t("board.log", mm=num(far, 2), ref=t(name), max=num(HB.MAX_SHIFT_MM, 1), n=n,
                       of=len(board.marks)))
                if far <= HB.MAX_SHIFT_MM:      # also with a coarse picture: a push goes into the offset unseen
                    return px
                best = far if best is None else min(best, far)
            if best is None:
                raise _End("board.unseen")
            raise _Doubt(best)
        try:
            z = standing(None, None)[2]
            before = lies_still(board.px, board.size, "board.log.burnt")
            seen, which, shown, size = [], [], None, None


            stops_at = list(zip(ids, places, targets, run_up))
            for n, (i, place, target, from_) in enumerate([*stops_at, stops_at[0]]):
                self.at_mark.emit(i)
                self.said.emit(t("board.mark", i=n, n=len(ids)) if n else t("board.warm"))
                if from_ is not None:
                    go(from_, settle=False)
                go(target)
                raw = photo(self.cam)
                rec.picture(f"kreuz_{nr[i]}" + ("" if n else "_anlauf"), raw)
                img = head_measure_picture(self.cam, raw)
                if size not in (None, (img.shape[1], img.shape[0])):    # one scale for all, or none
                    raise _End("board.why.size")
                size = (img.shape[1], img.shape[0])
                p = HB.find_mark(img, self.look)
                self.found.emit(img, p)
                at = {"i": nr[i], "hx": num(place[0], 2), "hy": num(place[1], 2)}
                if p is None:
                    note(t("board.log.miss", **at))
                else:
                    o = HB.each_offset([(board.marks[i], place, p)], self.look, size)[0]
                    m = board.marks[i]
                    note(t("board.log.mark", mx=num(m[0], 2), my=num(m[1], 2), px=num(p[0], 1), py=num(p[1], 1),
                           w=size[0], h=size[1], ox=num(o[0], 2), oy=num(o[1], 2), **at))
                if not n:
                    continue
                if p is not None:
                    which.append(nr[i])
                    seen.append((board.marks[i], place, p))
                    shown = (img, p)
                elif len(seen) + len(ids) - n < HB.MARKS_MIN:       # not enough any more: no use to drive on
                    raise _End("board.why.few")
            self.at_mark.emit(-1)
            cal, spread, left = HB.measure(seen, self.look, size)
            res = (cal, spread, *shown, None if left is None else (which[left], len(seen) - 1))
            # moved while the head drove? The same crosses, found by the camera itself in the photo right before
            lies_still(before, board.size, "board.log.before")
            return res
        except _Doubt as e:
            self.doubt = e.args[0]              # and nothing of this row is kept: the board may have lain elsewhere
            return t("board.doubt", mm=num(self.doubt, 1))
        except _End as e:
            return t(e.args[0])
        except HB.BoardError as e:
            why = t("board.why." + e.args[0], **({"mm": num(e.args[1], 2)} if len(e.args) > 1 else {}))
            note(why)
            return why
        except Exception as e:  # noqa: BLE001 - a refused line, no report, an alarm on the way, no picture
            return t("board.stopped") if not ok() else t("board.failed", why=e)
        finally:
            if rec.lines:
                self.looked.emit(t("board.log.files", path=rec.dir))
            rec.tidy()


class BoardPage:
    ""

    hc_way = None               # (board, scale and turn, rough offset or None, overview camera, marks to visit), or None
    hc_rough = None             # (head camera, frame, offset): shown by hand, for this window only
    _hc_own = False             # two crosses of its own, although there is a board
    _hc_board = False           # there is one
    hc_row = None
    hc_failed = False           # the last try gave no result: now a second way is offered
    hc_hand_left = False        # and the way by hand was closed again
    hc_loose = False            # the result fits only just
    hc_doubt = None             # (board, camera): the question "did you move the board?" stands open

    def _row_on(self) -> bool:
        return self.hc_row is not None and self.hc_row.running

    def _head_offset(self) -> tuple[float, float]:
        """How far the head camera looks beside the laser spot (bed mm, both axes of the bed): as measured last, else
        what the device profile says."""
        cal, p = self.head_calibration(), self.profile
        if cal is not None:
            return float(cal.offset[0]), float(cal.offset[1])
        if self.hc_rough is not None and self.hc_rough[:2] == (self._hc_cam_key(), host_frame(self.win)):
            return self.hc_rough[2]
        return float(p.head_camera_offset_x or 0.0), float(p.head_camera_offset_y or 0.0)

    def _offset_confirmed(self):
        return self.head_calibration() is not None or bool(
            self.hc_rough and self.hc_rough[:2] == (self._hc_cam_key(), host_frame(self.win)))

    def _board_way(self):
        cam, overviews = self.head_cam(), [c for c in self.cameras() if c.kind == "overview"]
        if self.win is None or cam is None:
            return None
        if getattr(self.win, "burnt_board", None) is None:
            self.win.burnt_board = board_again(self.win, overviews)
        ov = next((c for c in overviews if _key(c) == getattr(self.win.burnt_board, "camera", None)), None)
        board = usable_board(self.win, cam, ov) if ov is not None else None
        look = cam.turn_and_scale() if board is not None else None
        if look is None:
            if board is not None and not self.hc_result.text():
                self._hc_say(t("spot.nolens"))
            return None
        guess, d = self._head_offset(), self.driver()
        if guess == (0.0, 0.0) or not self._offset_confirmed():
            return (board, look, None, ov, [best_mark(board.marks, board.frame[:2])]) if d is None or by_cable(d) else None
        try:
            if d is None:
                return board, look, guess, ov, HB.choose(board.marks, guess, board.frame[:2], confirmed=True)
            return (board, look, guess, ov, plan(self.win, d, board, guess, ov, confirmed=True)[0]) if by_cable(d) else None
        except HB.BoardError:
            return None

    def _pick_way(self) -> None:
        way = self._board_way()
        self._hc_board = way is not None
        self.hc_way = None if self._hc_own else way

    def _show_way(self) -> None:
        way = self.hc_way
        text, info = (self._hc_texts[0], t("headcal.info")) if way is None else \
            (t("spot.intro" if way[2] is None else "board.intro"), t("board.info"))
        if self._hc_task() in ("home", "corner") and not self._row_on():
            text = t(f"headcal.{self._hc_task()}.text")
        elif self._hc_task() in ("z", "z_word") and not self._z_on:
            text = z_height.of(self.win).question(self.profile, spots=bool(self._spots()))
        elif self._hc_task() == "reuse":
            text = t("board.confirm")
        elif self.hc_draft is not None:
            text = t("headcal.accept.text")
        elif way is not None and way[0].moved and self.hc_draft is None:
            text = t("board.moved.now")
        elif self._hc_done() and not self._hc_review:
            text = t("headcal.done")
        self.hc_intro.setText(text)
        self.page_info["headcal"][0].setText(info)
        self.hc_steps.setVisible(way is None)
        if way is None:
            self.hc_board.hide()
            self.hc_see.hide()
            self.hc_meet.hide()
            return
        self._show_crosses(0)
        for w in (self.hc_pic, self.hc_values, self.hc_ask):
            w.hide()


    _hc_shown = _way_shown = None

    def _hc_task(self) -> str:
        """What the one main button of the page does now. The user is led: never two ways side by side."""
        step, n = int(self.results.get("headcal_step", 0)), len(self._spots())
        if self.hc_draft is not None:
            return "accept"
        if self.hc_way is not None and self.hc_way[0].moved and step != 3:
            return "new"
        if step == 3:
            return "again"
        if self.position_problem() and not self.checklist_needed():
            return "home" if self.homing() else "corner"
        if self.hc_way is not None:
            if getattr(self.hc_way[0], "restored", False):
                return "reuse"
            return "look" if self._doubting() else "show" if self.hc_way[2] is None else "drive"
        if step == 0:
            if self.results.get("headcal_locate"):
                return "here"
            z = self._z_task()                      # before every burning: does the height still count?
            return z or ("here" if n < 2 else "burn")
        if step == 1:
            return "photo" if self._by_hand() else "over"
        return "back" if self._by_hand() else "photo"           # no crosses found in the photo

    def _hc_words(self, task: str) -> str:
        return {"reuse": lambda: t("board.reuse"), "accept": lambda: t("headcal.photo.accept"), "home": lambda: t("headcal.home"),
                "corner": lambda: t("headcal.corner"), "new": lambda: t("board.new"), "show": lambda: t("spot.start"),
                "drive": lambda: t("board.again" if self.hc_failed or self._hc_done() else "board.start"),
                "look": lambda: t("board.doubt.no"),
                "z": lambda: t("z.measure"), "z_word": lambda: t("z.right"),
                "here": lambda: t("headcal.spot.here", n=len(self._spots()) + 1),
                "burn": lambda: t("headcal.both.burn"), "over": lambda: t("headcal.photo.over"),
                "photo": lambda: t("headcal.photo.take" if int(self.results.get("headcal_step", 0)) == 1
                                   else "headcal.photo.again"),
                "back": lambda: t("headcal.spot.drive"),
                "again": lambda: t("headcal.again" if self.hc_way is None else "board.again")}[task]()

    def headcal_run(self) -> None:
        ""
        if self.moving or self.burning():
            return
        task = self._hc_task()
        if task != self._hc_shown:
            self._enter_headcal()
            return
        if task == "reuse":
            self.hc_way[0].restored = False
            self._enter_headcal()
            return
        if task == "z_word" and self._focus_pending():
            self._choose_focus()
            return
        {"accept": self.headcal_accept, "home": self.home_now, "corner": self.confirm_manual_zero,
         "new": lambda: self._own_crosses(True), "show": self.find_spot, "drive": self.board_start,
         "look": self.board_start,
         "z": self.z_measure, "z_word": self.z_confirm, "here": self.spot_here, "burn": self.headcal_burn,
         "over": self.headcal_go, "photo": self.headcal_measure, "back": self.headcal_photo_again,
         "again": self._hc_again}[task]()

    def _hc_again(self) -> None:
        """Measured already, and once more: from the start."""
        self.results.pop("headcal_locate", None)
        self.results["headcal_step"], self.hc_shot = 0, None
        if self.hc_way is None:
            self.results["headcal_spots"] = []      # other spots, the old ones are burnt
            self._hc_own = False
        self._hc_say("")
        self._enter_headcal()

    def _small_way(self) -> str:
        """The second way, only where the first one did not work: "yes" (the board was moved), "hand", "new" or ""."""
        task = self._hc_task()
        if self._row_on() or self._hc_ask or task in ("accept", "again", "home", "corner"):
            return ""
        if task == "reuse":
            return "new"
        if task == "look":
            return "yes"
        if task == "z":
            return "z_same" if z_height.of(self.win).may_confirm(self.profile) else ""
        if task == "z_word":
            return ""
        if task == "new" or self.hc_failed:
            if self._hand_look() is not None and not self.hc_hand_left and not burn_place.over_pi(self.driver()):
                return "hand"
            return "new" if self.hc_way is not None and task != "new" else ""
        return ""

    def _show_small(self) -> None:
        way = self._way_shown = self._small_way()
        self.b_hc_other.setText({"yes": t("board.doubt.yes"), "hand": t("hand.start"), "new": t("board.new"),
                                 "z_same": t("z.same")}.get(way, ""))
        self.b_hc_other.setVisible(bool(way))

        self.b_hc_photo.setText(t("board.again"))
        self.b_hc_photo.setVisible(self.hc_draft is not None and self.hc_loose)

    def other_way(self) -> None:
        """The small button."""
        way = self._small_way()
        if self.moving or self.burning() or not way:
            return
        if way != self._way_shown:                  # as the main button: only what it says
            self._enter_headcal()
            return
        if way == "yes":                            # "Ja, ich habe es bewegt": only now it counts as moved
            self.hc_doubt[0].moved, self.hc_doubt = True, None
            self._hc_say(t("board.moved.now"), self.HC_WARN)
            self._enter_headcal()
        elif way == "z_same":
            self.z_confirm()
        elif way == "hand":
            self.hand_measure()
        else:
            self._own_crosses(True)

    def _own_crosses(self, on: bool) -> None:
        self._hc_own, self.hc_failed, self.hc_hand_left = on, False, False
        self._hc_say("")
        self._enter_headcal()

    def step_back(self) -> bool:
        """"Zurück" goes one step back inside this page first. False: there is none."""
        if self.hc_draft is not None:               # drop what was measured, nothing was saved
            self.hc_draft = self.hc_shot = None
            self.hc_marks, self.hc_loose = [], False
            self.results["headcal_step"] = 1 if self.hc_way is None and len(self._spots()) == 2 else 0
            self._hc_say("")
            self._enter_headcal()
            return True
        if self.spots_back():
            return True
        if self._hc_own and self._hc_board and int(self.results.get("headcal_step", 0)) == 0 and not self._hc_ask:
            self._own_crosses(False)
            return True
        return False

    # ------------------------------------------------------------------ by eye
    def _hand_look(self):
        """Scale and turn of the head picture, as the lens or an earlier measurement gave them. None: not known, then
        the way by hand gives no result that could be used."""
        cam = self.head_cam()
        if cam is None or getattr(self.win, "doc", None) is None:
            return None
        return getattr(cam, "turn_and_scale", lambda: None)() or self.head_calibration()

    def hand_measure(self) -> bool:
        """One cross first under the camera, then under the laser spot (head_spot_ui.HeadHandDialog)."""
        d, look = self.driver(), self._hand_look()
        if d is None or look is None or self.moving or self.burning() or self.checklist_needed() or burn_place.over_pi(d) \
                or not self._position_ready(d):
            return False
        key = self._hc_cam_key()
        dlg = HeadHandDialog(self.win, self.head_cam(), look)
        self._hc_say("")
        ok = self.run_inside(dlg) and dlg.cal is not None
        if self._closing or self.current_key() != "headcal":
            return False
        if not ok:
            self.hc_hand_left = True                # not this way either: the next one is offered
        elif key == self._hc_cam_key():
            from ..camera.capture import array_to_qimage
            w, h = dlg.cal.image_size
            self._draft(dlg.cal, key, (w, h), array_to_qimage(dlg.picture), (w / 2, h / 2), "✛")
            self._hc_say(t("hand.good", x=num(dlg.cal.offset[0], 1), y=num(dlg.cal.offset[1], 1)), self.HC_NOTE)
        self._enter_headcal()
        return bool(ok)

    def _draft(self, cal, key, size, image, mark, sign: str) -> None:
        """A result that is not saved before "Einmessung übernehmen", with the picture it comes from."""
        self.hc_draft, self.hc_shot_cam, self.hc_marks = cal, key, []
        self.hc_shot = (tuple(size), None, None, None)      # no crosses to click in this picture
        self.hc_doubt, self.hc_failed, self.hc_hand_left, self.hc_loose = None, False, False, False
        self.results["headcal_step"] = 2
        self.hc_view.set_image(image)
        self.hc_view.set_marks([mark], [sign], size=3.0)

    def _enter_board(self) -> None:
        on, draft = self._row_on(), self.hc_draft is not None
        done = int(self.results.get("headcal_step", 0)) == 3 and self.hc_shot is not None
        if not on:
            self._hc_button(self._hc_task())
        self._show_small()
        self.hc_view.setVisible(draft or done)
        self.hc_board.setVisible(not draft and not done)
        self.hc_see.follow(self.head_cam() if on else None)
        self.hc_see.setVisible(on)
        self.hc_meet.hide()
        if not on and not draft and not done:
            self.hc_board.show_board(self.hc_way[0], self.hc_way[4])
        self._hc_lock()
        self._next_label()

    def _hc_begun(self) -> bool:
        """Something of a measuring is there that is not taken over yet."""
        step = int(self.results.get("headcal_step", 0))
        return bool(self.hc_draft is not None or self._hc_ask or self.burning() or step in (1, 2) or step == 0 and self._spots())

    def _hc_done(self) -> bool:
        """The camera is measured in and nothing new has begun or failed: "Weiter" leads on."""
        return self.page_task_done("headcal") and not self._hc_open() and (
            self.hc_way is not None or int(self.results.get("headcal_step", 0)) == 3)

    def _hc_open(self) -> bool:
        """The page has something to say or to do before "Weiter" is the way on again."""
        return bool(self._hc_begun() or self._row_on() or self._doubting() or self.hc_failed)

    def _doubting(self) -> bool:
        """The question whether the board was moved still belongs to this board and this camera."""
        q = self.hc_doubt
        return q is not None and self.hc_way is not None and q[0] is self.hc_way[0] and q[1] == self._hc_cam_key()

    def find_spot(self) -> None:
        """One cross into the middle of the head picture by hand: then Laserwerk knows roughly where the camera sits."""
        d = self.driver()
        if d is None or self.moving or self.burning() or self.checklist_needed() or not self._position_ready(d):
            return
        board, look, _none, ov, _ids = self.hc_way
        key = (self._hc_cam_key(), host_frame(self.win))

        def check(offset) -> str:
            try:
                plan(self.win, d, board, offset, ov, confirmed=True)
                return ""
            except HB.BoardError as e:
                return t("board.why." + e.args[0])
        dlg = HeadSpotDialog(self.win, self.head_cam(), look, board.marks, check)
        self._hc_say("")
        if self.run_inside(dlg) and dlg.offset is not None and not self._closing:
            self.hc_rough = (*key, dlg.offset)
            self.hc_failed = False
            self._hc_say(t("spot.good"), self.HC_OK)
        else:
            self.hc_failed = True
        if not self._closing and self.current_key() == "headcal":
            self._enter_headcal()

    def board_start(self) -> bool:
        """The head camera drives over the marks; the result is a draft until "Einmessung übernehmen"."""
        d = self.driver()
        self.hc_draft = self.hc_shot = None
        self.results["headcal_step"] = 0
        self._enter_headcal()                       # the board may be another one since the page was opened
        if self.hc_way is None or d is None or self.moving or self.burning() or self.checklist_needed() \
                or not self._position_ready(d):
            return False
        board, look, guess, ov, _ids = self.hc_way
        if guess is None or getattr(board, "restored", False):
            return False
        key = self._hc_cam_key()
        self.hc_doubt = None
        self.hc_row = row = BoardRow(self.win, self, self.head_cam(), ov, board, look, guess,
                                     lambda: not self._closing and self.current_key() == "headcal", self,
                                     confirmed=self._offset_confirmed())
        row.looked.connect(self._board_note)
        row.said.connect(self._hc_say)
        row.at_mark.connect(self.hc_board.live)
        self.hc_see.hits.clear()
        self.hc_see._numbers = HB.numbers(board.marks)
        row.at_mark.connect(self.hc_see.next)
        row.found.connect(self.hc_see.found)
        row.ended.connect(lambda res, why: self._board_ended(row, key, res, why))
        self._hc_say("")
        why = row.start()
        if why:
            self.hc_failed = True
            self._hc_say(why, self.HC_WARN)
        self._update_nav_lock()
        self._enter_headcal()
        return not why

    def _board_note(self, text: str) -> None:
        self.log.append(text)
        if hasattr(self.win, "console"):
            self.win.console.write(text, "")

    def _board_ended(self, row, key, res, why: str) -> None:
        if row is not self.hc_row or self._closing:
            return
        if res is None:
            self.hc_failed = True
            if row.doubt is not None:
                self.hc_doubt = (row.board, key)
            self._hc_say(why, self.HC_WARN)
        else:
            from ..camera.capture import array_to_qimage
            cal, spread, img, p, left = res
            self._draft(cal, key, (img.shape[1], img.shape[0]), array_to_qimage(img), p, "✓")
            overview = self.hc_see.overview()
            if overview is not None:
                self.hc_view.set_image(overview)
                self.hc_view.set_marks([], [])
            mm = num(spread, 2)
            if spread > HB.MAX_SPREAD_MM:
                self.hc_loose = True
                self._hc_say(t("board.loose", mm=mm), self.HC_WARN)
            else:
                self._hc_say(t("board.good", mm=mm) if left is None else
                             t("board.good.left", mm=mm, i=left[0], n=left[1]), self.HC_OK)
        self._update_nav_lock()
        self._enter_headcal()
