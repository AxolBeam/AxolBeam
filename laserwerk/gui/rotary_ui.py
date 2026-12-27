"""Rotary axis and artwork for tapered objects."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel

from ..grbl.firmware import GrblError
from .machine_pics import SIDE_H, head_side
from .code_ui import core_text
from .head_pad import position_problem
from .texts import bind, t
from .tool_window import Picture, ToolDialog, save_json, spin

GLASS = QColor(150, 200, 235, 60)


class RotaryPicture(Picture):
    """The object from its end, turning under the head: on two rollers or held in a chuck."""

    PERIOD = 6.0
    REST = 0.12
    kind, object_d, roller_d = "roller", 70.0, 20.0

    def draw(self, p, r, pal):
        turn = self.phase * 360.0
        big = min(r.height() * 0.30, r.width() * 0.16)
        small = max(6.0, min(big, big * self.roller_d / max(1.0, self.object_d)))
        c = QPointF(r.center().x(), r.center().y() + (0 if self.kind == "roller" else 6))
        # the head stands still above the highest point, the beam meets the object there
        top = QPointF(c.x(), c.y() - big)
        high = max(12.0, top.y() - r.top() - 22)
        head_side(p, c.x(), r.top() + high, min(1.0, high / SIDE_H))
        p.setPen(QPen(QColor("#5aa9ff"), 2.5))
        p.drawLine(QPointF(c.x(), r.top() + high), top)
        if self.kind == "roller":
            half = (big + small) * 0.72
            dy = math.sqrt(max(1.0, (big + small) ** 2 - half ** 2))
            for sx in (-1, 1):
                self._wheel(p, QPointF(c.x() + sx * half, c.y() + dy), small, -turn * big / small, pal["soft"], pal)
        else:
            for k in range(3):                  # the three jaws turn with the object
                p.save()
                p.translate(c)
                p.rotate(turn + 60 + 120 * k)
                p.setPen(QPen(pal["edge"], 1.5))
                p.setBrush(pal["ground"])
                p.drawRect(QRectF(-7, big, 14, 15))
                p.restore()
        self._wheel(p, c, big, turn, pal["accent"], pal, GLASS)
        # what is engraved so far travels with the surface
        p.setPen(QPen(pal["warn"], 4))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(c.x() - big, c.y() - big, 2 * big, 2 * big), 90 * 16, int(-turn * 16))
        p.setPen(QPen(pal["ok"], 2))
        a = QRectF(c.x() - big - 15, c.y() - big - 15, 2 * big + 30, 2 * big + 30)
        p.drawArc(a, 20 * 16, 45 * 16)
        e = QPointF(a.center().x() + a.width() / 2 * math.cos(math.radians(20)),
                    a.center().y() - a.width() / 2 * math.sin(math.radians(20)))
        p.setBrush(pal["ok"])
        p.drawPolygon(QPolygonF([e + QPointF(-6, -4), e + QPointF(5, -5), e + QPointF(1, 6)]))

    @staticmethod
    def _wheel(p, c, rad, deg, col, pal, fill=None):
        p.setPen(QPen(col, 2))
        p.setBrush(fill or pal["ground"])
        p.drawEllipse(c, rad, rad)
        a = math.radians(deg - 90)
        d = QPointF(math.cos(a), math.sin(a))
        p.drawLine(c, c + d * rad * 0.8)


class RotaryDialog(ToolDialog):
    def __init__(self, win):
        super().__init__(win, "rotary")
        r = win.rotary
        self.pic = RotaryPicture(120)  # keep space for the result above the controls
        self.body.addWidget(self.pic, 1)
        f = self.f = self.form()
        self.on = QCheckBox()
        bind(self.on, "rotary.on")
        self.on.setChecked(r.get("enabled", False))
        f.row("", self.on)
        self.kind = QComboBox()
        self.kind.addItem(t("rotary.kind.roller"), "roller")
        self.kind.addItem(t("rotary.kind.chuck"), "chuck")
        self.kind.setCurrentIndex(0 if r.get("kind", "roller") == "roller" else 1)
        f.row("rotary.kind", self.kind)
        self.obj = spin(1, 1000, r.get("object_diameter", 70.0), 2, " mm")
        self.roller = spin(1, 500, r.get("roller_diameter", 20.0), 2, " mm")
        self.mm_rot = spin(0.1, 10000, r.get("mm_per_rotation", 100.0), 3, " mm")
        f.row("rotary.object", self.obj)
        f.row("rotary.roller", self.roller)
        f.row("rotary.per_turn", self.mm_rot, "rotary.per_turn.tip")
        self.circ = QLabel()
        self.circ.setWordWrap(True)
        self.body.addWidget(self.circ)
        row = QHBoxLayout()
        self.b_test = self.button("rotary.test", self._test, "rotary.test.tip")
        row.addWidget(self.b_test)
        from .camera_panel import stop_button
        self.b_stop = stop_button(win)              # the one STOP of the assistants, with all it takes back
        bind(self.b_stop, "pad.stop")
        bind(self.b_stop, "pad.stop.tip", "toolTip")
        self.keep_stop(self.b_stop)
        row.addStretch(1)
        self.body.addLayout(row)
        m = self.more()
        g = self.g = self.form(m.body)
        self.axis = QComboBox()
        self.axis.addItems(["Y", "A"])
        self.axis.setCurrentText(r.get("axis", "Y"))
        self.a_units = QComboBox()
        self.a_units.addItem(t("rotary.a.mm"), "mm")
        self.a_units.addItem(t("rotary.a.deg"), "deg")
        self.a_units.setCurrentIndex(max(0, self.a_units.findData(r.get("a_units", "mm"))))
        g.row("rotary.axis", self.axis, "rotary.axis.tip")
        g.row("rotary.a", self.a_units, "rotary.a.tip")
        self.footer(primary=("tool.apply", self._ok))
        for sig in (self.axis.currentTextChanged, self.kind.currentIndexChanged, self.a_units.currentIndexChanged,
                    self.obj.valueChanged, self.roller.valueChanged):
            sig.connect(self._upd)
        self._run = None                            # the ticket of a running test
        self._err = ""
        self._t = QTimer(self)
        self._t.timeout.connect(self._watch)
        self._t.start(200)
        self._upd()
        self._watch()

    def _upd(self, *_):
        roller = self.kind.currentData() == "roller"
        on_a = self.axis.currentText() == "A"
        self.f.show_row(self.roller, roller)
        self.f.show_row(self.mm_rot, not (on_a and self.a_units.currentData() == "deg"))
        self.g.show_row(self.a_units, on_a)
        self.circ.setText(t("rotary.circumference", mm=f"{math.pi * self.obj.value():.1f}".replace(".", t("number.point"))))
        self.pic.kind, self.pic.object_d, self.pic.roller_d = self.kind.currentData(), self.obj.value(), self.roller.value()
        self.pic.update()

    def values(self):
        return {"enabled": self.on.isChecked(), "kind": self.kind.currentData(), "axis": self.axis.currentText(),
                "a_units": self.a_units.currentData(),
                "mm_per_rotation": self.mm_rot.value(), "roller_diameter": self.roller.value(),
                "object_diameter": self.obj.value()}

    # ---------------------------------------------------------------- one turn
    FEED = 1000.0

    def turn_target(self, d) -> tuple[float, float] | None:
        """(where Y stands, where it goes) for one full turn inside the work area, or None: the turn goes to the
        side that has room. The start must lie on the bed as well: from outside even the way back leads out."""
        top, pos, way = d.travel, d.status.mpos, self.mm_rot.value()
        if top is None or pos is None:
            return None
        if not all(-0.01 <= float(pos[i]) <= top[i] + 0.01 for i in (0, 1)):
            return None
        y = min(max(float(pos[1]), 0.0), top[1])
        for to in (y + way, y - way):
            if 0 <= to <= top[1]:
                return y, to
        return None

    def _test(self):
        d = self.win._drv()
        if not d:
            self.say(t("rotary.test.offline"))
            return
        if d.busy or self._run is not None:
            return
        stops = getattr(d, "stop_count", 0)         # of the click: a STOP during the questions below counts too
        if self.axis.currentText() == "A":          # no checked way to drive this axis yet: not at all
            self.say(t("rotary.test.a_locked"), "warn")
            return
        why = position_problem(d)
        if why:
            self.say(why, "warn")
            return
        way = self.turn_target(d)
        if way is None:
            self.say(t("rotary.test.room", mm=f"{self.mm_rot.value():g}".replace(".", t("number.point"))), "warn")
            return
        if not self.win._confirm_real(t("rotary.test.what"), beam=False):
            return
        if getattr(d, "stop_count", 0) != stops or self.win._drv() is not d:
            self.say(t("pad.stopped"), "warn")
            return
        self._err = ""

        def turn(drv):
            try:                                    # the checked drive of every move: zero run, bed, lock, STOP
                # once more right before it goes out: the question may have stood open for minutes
                why, st = position_problem(drv), drv.query_status()
                if why:
                    raise GrblError(why)
                if not (st.state or "").startswith("Idle") or st.mpos is None or abs(float(st.mpos[1]) - way[0]) > 0.05 \
                        or not -0.01 <= float(st.mpos[0]) <= drv.travel[0] + 0.01:
                    raise GrblError(t("rotary.test.moved"))
                for y in (way[1], way[0]):
                    drv.jog_to(y=y, feed=self.FEED)
                    drv.wait_idle(120.0 + 2 * 60.0 * abs(way[1] - way[0]) / self.FEED)
            except Exception as e:                  # noqa: BLE001 - e.g. error:20 on a controller without an A axis
                self._err = str(e)
                raise
        # beside the window and through the one gate of every move: STOP stays usable and holds the way back too
        self._run = self.win.move_order(turn, t("rotary.test.run"))
        self.say(t("rotary.test.run"), "soft")
        self._watch()

    def _watch(self):
        d, run = self.win._drv(), self._run
        idle = bool(d) and not d.busy and (d.status.state or "").startswith("Idle")
        self.b_test.setEnabled(run is None and (idle or not d))
        if run is None:
            return
        if d is None or run.get("drv") is not d:
            self._run = None
            self.say(t("rotary.test.offline"))
        elif getattr(d, "stop_count", 0) != run.get("stops", 0):
            self._stopping(d, run)
        elif run["done"] and not run["ok"]:
            self._run = None
            self.say(t("rotary.test.refused", error=core_text(self._err)), "bad")
        elif run["done"] and idle and (run["seq"] is None or getattr(d, "_status_seq", 0) >= run["seq"] + 2):
            self._run = None
            self.say(t("rotary.test.done"), "ok")

    def _stopping(self, d, run):
        """STOP was given: "stopped" is said only once the controller itself reports, freshly, that it stands."""
        seq, now = getattr(d, "_status_seq", 0), time.monotonic()
        if "halt" not in run:
            run["halt"], run["halt_at"] = seq, now
        state = (d.status.state or "").split(":")[0]
        if run["done"] and seq >= run["halt"] + 2 and state in ("Idle", "Alarm", "Sleep"):
            self._run = None
            self.say(t("pad.stopped.home") if state == "Alarm" or not getattr(d, "homed", True) else t("pad.stopped"))
        elif now - run["halt_at"] > 5:
            self.say(t("rotary.test.unsure"), "bad")
        else:
            self.say(t("rotary.test.stopping"), "warn")

    def done(self, r):
        if self._run is not None:                   # nobody leaves a turning axis behind a closed window
            self.b_stop.click()
        self._t.stop()
        super().done(r)

    def _ok(self):
        new = self.values()
        old = getattr(self.win, "rotary", {}) or {}
        if old != new and (new.get("enabled") or old.get("enabled")):
            why = t("guide.rotary")
            self.win._ref_tag = None
            self.win.invalidate_reference(why)
            self.win.invalidate_bed(why)
            self.win.laser.material.zauto.setChecked(False)
            self.win.laser.material.probe.setChecked(False)
            self.win.status_state_text(why)
        self.win.rotary = new
        save_json("rotary.json", new)
        self.accept()


class TaperPicture(Picture):
    """Left the object with its measures, right what happens to a straight pattern."""

    side, top_d, bottom_d, length = "left", 90.0, 70.0, 150.0

    def draw(self, p, r, pal):
        # one half: drawn with the top end on the left, then turned to the chosen side
        turn = {"left": 0, "right": 180, "top": 90}[self.side]
        gap = 36.0
        w = (r.width() - gap) / 2
        for k, x in enumerate((r.left(), r.left() + w + gap)):
            box = QRectF(x, r.top(), w, r.height())
            along, across = (box.width(), box.height()) if turn != 90 else (box.height(), box.width())
            p.save()
            p.translate(box.center())
            p.rotate(turn)
            (self._object if k == 0 else self._pattern)(p, along * 0.80, across * 0.74, pal)
            p.restore()
        mid = QPointF(r.left() + w + gap / 2, r.center().y())
        p.setPen(QPen(pal["accent"], 2))
        p.drawLine(mid - QPointF(11, 0), mid + QPointF(11, 0))
        p.drawLine(mid + QPointF(11, 0), mid + QPointF(5, -5))
        p.drawLine(mid + QPointF(11, 0), mid + QPointF(5, 5))

    def _object(self, p, along, across, pal):
        k = min(along / self.length, across / max(self.top_d, self.bottom_d))
        hl, a, b = self.length * k / 2, self.top_d * k / 2, self.bottom_d * k / 2
        path = QPainterPath(QPointF(-hl, -a))
        path.lineTo(hl, -b)
        path.lineTo(hl, b)
        path.lineTo(-hl, a)
        path.closeSubpath()
        p.setPen(QPen(pal["edge"], 2))
        p.setBrush(GLASS)
        p.drawPath(path)
        p.setPen(QPen(pal["warn"], 4))              # the opening: "top end" of the fields
        p.drawLine(QPointF(-hl, -a), QPointF(-hl, a))

    def _pattern(self, p, along, across, pal):
        dmax = max(self.top_d, self.bottom_d)
        n, m = 6, 4
        kmax = dmax / min(self.top_d, self.bottom_d)
        h = across / kmax

        def at(i, j):
            u, v = i / n, j / m - 0.5
            d = self.top_d + (self.bottom_d - self.top_d) * u
            return QPointF((u - 0.5) * along, v * h * dmax / d)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(pal["text"], 1.3))
        for i in range(n + 1):
            p.drawPolyline(QPolygonF([at(i, j) for j in range(m + 1)]))
        for j in range(m + 1):
            p.drawPolyline(QPolygonF([at(i, j) for i in range(n + 1)]))
        p.setPen(QPen(pal["warn"], 4))
        p.drawLine(at(0, 0), at(0, m))


class TaperWarpDialog(ToolDialog):
    """Artwork for a tapered object on the rotary; Apply warps, Cancel leaves everything as it is."""

    def __init__(self, win):
        super().__init__(win, "taper")
        tw = getattr(win, "_taper_last", {})
        self.pic = TaperPicture(180)
        self.body.addWidget(self.pic, 1)
        self.side = QComboBox()
        for k in ("left", "right", "top"):
            self.side.addItem(t("taper.side." + k), k)
        self.side.setCurrentIndex(max(0, self.side.findData(tw.get("side", "left"))))
        self.top_d = spin(1, 1000, tw.get("top_d", 90.0), 2, " mm")
        self.length = spin(1, 2000, tw.get("length", 150.0), 2, " mm")
        self.bot_d = spin(1, 1000, tw.get("bottom_d", 70.0), 2, " mm")
        f = self.form()
        for key, w in (("taper.top", self.top_d), ("taper.bottom", self.bot_d), ("taper.length", self.length),
                       ("taper.side", self.side)):
            f.row(key, w)
        self.footer(primary=("taper.go", self.accept))
        for sig in (self.side.currentIndexChanged, self.top_d.valueChanged, self.length.valueChanged,
                    self.bot_d.valueChanged):
            sig.connect(self._upd)
        self._upd()

    def _upd(self, *_):
        q = self.pic
        q.side, q.top_d, q.bottom_d, q.length = (self.side.currentData(), self.top_d.value(), self.bot_d.value(),
                                                 self.length.value())
        q.update()
        n = len(self.win.canvas.selected_shapes())
        self.say(t("taper.selection", n=n) if n else t("taper.all"), "soft")


__all__ = ["RotaryDialog", "TaperWarpDialog"]
