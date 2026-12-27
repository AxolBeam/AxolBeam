"""Work area view: grid, shapes coloured by layer, drawing tools.
Scene units are mm, Y up (the view is flipped), origin front-left."""
from __future__ import annotations

import base64
import math

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (QFrame, QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QPushButton, QWidget)

from ..core.document import Document, Shape
from .texts import num
from . import theme


def qtransform(xf) -> QTransform:
    a, b, c, d, e, f = xf
    return QTransform(a, b, c, d, e, f)


def shape_path(shape: Shape, coarse: bool = False) -> QPainterPath:
    """Painter path in the shape's own coordinates: real Bézier curves (sharp at any
    zoom); View Style Coarse draws polylines with a rough tolerance instead."""
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    subs = None if coarse else shape.local_subpaths()
    if subs is None and shape.kind == "text" and not coarse:
        from ..core.textpath import shape_params, text_subpaths
        p = shape.params
        subs = text_subpaths(p.get("text", ""), p.get("font", "Arial"), p.get("height", 5.0), shape_params(p))
    if subs is not None:
        from ..core.curves import to_curves
        for sp in subs:
            if "segs" not in sp and not sp.get("pts"):
                continue
            sp = to_curves(sp)
            path.moveTo(*sp["start"])
            for sg in sp["segs"]:
                if sg[0] == "L":
                    path.lineTo(sg[1], sg[2])
                else:
                    path.cubicTo(sg[1], sg[2], sg[3], sg[4], sg[5], sg[6])
            if sp.get("closed"):
                path.closeSubpath()
        return path
    for pts, closed in shape.local_polylines(0.4 if coarse else 0.05):
        if not pts:
            continue
        path.moveTo(*pts[0])
        for p in pts[1:]:
            path.lineTo(*p)
        if closed:
            path.closeSubpath()
    return path


def _glas_fx() -> bool:
    from . import glass
    return glass.MODE_FX


def _fx_power(layer) -> float:
    """Power value for the glass effect: only the cut action looks like a cut (a line engraving never does,
    whatever its power is)."""
    return 100.0 if getattr(layer, "action", "") == "cut" else 0.0


class ShapeItem(QGraphicsPathItem):
    on_photo = False  # a camera picture lies under the shapes: draw true colours, a bit bolder
    phase = 0.0       # glass look: running spark along cut lines (advanced by the canvas timer)
    fx_mode = None    # glass look: (layer mode, max power %) set when the item is built

    def __init__(self, shape: Shape, color: str, filled: bool = False, coarse: bool = False):
        super().__init__()
        self.shape_ref = shape
        self.filled = filled
        self.setPath(shape_path(shape, coarse))
        self.setTransform(qtransform(shape.xform))
        self.set_color(color)
        self.setFlags(QGraphicsItem.ItemIsSelectable)

    def set_color(self, color: str):
        c = QColor(color)
        pen = QPen(c, 2 if ShapeItem.on_photo else 0)  # cosmetic
        pen.setCosmetic(True)
        self.setPen(pen)
        if getattr(self, "filled", False):
            f = QColor(c)
            f.setAlpha(150)
            self.setBrush(QBrush(f))
        else:
            self.setBrush(Qt.NoBrush)

    _UNDER: dict = {}

    def _underline(self):
        ""
        if ShapeItem.on_photo:
            return None
        c = self.pen().color()
        key = c.rgb()
        if key not in ShapeItem._UNDER:
            from .glas_cards import _lum, accent
            a, b = _lum(c), _lum(QColor(theme.BED_GLAS))
            ratio = (max(a, b) + 0.05) / (min(a, b) + 0.05)
            if ratio >= 3.0:
                ShapeItem._UNDER[key] = None
            elif key == QColor("#000000").rgb():
                ShapeItem._UNDER[key] = QColor(0xd4, 0xdf, 0xeb, 166)
            else:
                u = accent(c)
                u.setAlpha(204)
                ShapeItem._UNDER[key] = u
        return ShapeItem._UNDER[key]

    def paint(self, painter, option, widget=None):
        under = self._underline()
        if under is not None and not self.filled:
            up = QPen(under, 3.6 if self.isSelected() else 3.2)
            up.setCosmetic(True)
            painter.setPen(up)
            painter.drawPath(self.path())
        if self.isSelected():
            pen = QPen(self.pen())

            pen.setStyle(Qt.DashDotDotLine if self.shape_ref.groups else Qt.DashLine)
            pen.setWidthF(1.5)
            painter.setPen(pen)
            painter.drawPath(self.path())
        elif self.fx_mode and _glas_fx() and self.fx_mode[0] == "line" and self.fx_mode[1] >= 25:
            from . import glass
            pen = QPen(self.pen())
            path = self.path()
            # cut: dark burnt edge, bright line, a spark runs along it (a line below 25 % is just a line)
            if under is None:                    # (a dark colour has its light line already)
                edge = QPen(QColor(20, 10, 4, 150), 5)
                edge.setCosmetic(True)
                painter.setPen(edge)
                painter.drawPath(path)
            pen.setWidthF(1.6)
            painter.setPen(pen)
            painter.drawPath(path)
            if not glass.REDUCE_EFFECTS and getattr(self, "fx_live", False):
                if ShapeItem.on_photo:               # bright picture below: dark ring under the white spark
                    ring = QPen(QColor(0, 0, 0, 210), 4.6, Qt.CustomDashLine)
                    ring.setCosmetic(True)
                    ring.setDashPattern([1.2, 13.2])
                    ring.setDashOffset(-ShapeItem.phase * 2.6 / 4.6 - 0.1)
                    painter.setPen(ring)
                    painter.drawPath(path)
                sp = QPen(QColor(255, 255, 255, 235), 2.6, Qt.CustomDashLine)
                sp.setCosmetic(True)
                sp.setDashPattern([2, 24])
                sp.setDashOffset(-ShapeItem.phase)
                painter.setPen(sp)
                painter.drawPath(path)
        else:
            if ShapeItem.on_photo and not self.filled:
                # on a camera picture (often bright) the layer colour needs a dark edge to stay readable
                dark_line = self.pen().color().lightness() < 90      # black layer on a dark picture: light edge instead
                halo = QPen(QColor(255, 255, 255, 200) if dark_line else QColor(0, 0, 0, 150), 4.2)
                halo.setCosmetic(True)
                painter.setPen(halo)
                painter.drawPath(self.path())
            super().paint(painter, option, widget)
            if (self.fx_mode and self.fx_mode[0] in ("fill", "offset", "image") and getattr(self, "fx_live", False)
                    and _glas_fx()):
                self._paint_fill_fx(painter)
            if (self.fx_mode and self.fx_mode[0] == "line" and getattr(self, "fx_live", False) and _glas_fx()):
                from . import glass
                if not glass.REDUCE_EFFECTS:      # engraved line: a soft glow runs along it once (no burnt edge)
                    sp = QPen(QColor(255, 200, 120, 200), 2.0, Qt.CustomDashLine)
                    sp.setCosmetic(True)
                    sp.setDashPattern([3, 23])
                    sp.setDashOffset(-ShapeItem.phase)
                    painter.setPen(sp)
                    painter.drawPath(self.path())

    def _paint_fill_fx(self, painter):
        """Surface fill: a bright head line sweeps down and leaves hatching behind it. Offset fill: bright rings run
        inwards from the edge. Both only inside the shape and only while the effect plays."""
        from . import glass
        if glass.REDUCE_EFFECTS:
            return
        path = self.path()
        br = path.boundingRect()
        if br.isEmpty():
            return
        t = ShapeItem.phase / 26.0                       # 0..1, runs through about once a second
        base = QColor(self.pen().color())
        if base.lightness() < 90:
            base = QColor(255, 190, 110)             # a black layer would vanish: warm light hatching instead
        painter.save()
        painter.setClipPath(path)
        if self.fx_mode[0] == "image":
            # burn image: a dot raster appears line by line behind a scanning head (works with any shape)
            y = br.top() + t * br.height()
            n = 14
            dp = QPen(QColor(base.red(), base.green(), base.blue(), 230), 3.2)
            dp.setCosmetic(True)
            dp.setCapStyle(Qt.RoundCap)
            painter.setPen(dp)
            for j in range(n + 1):
                yy = br.top() + br.height() * j / n
                if yy > y:
                    break
                for i in range(n * 2 + 1):
                    painter.drawPoint(QPointF(br.left() + br.width() * i / (n * 2), yy))
            head = QPen(QColor(255, 214, 140, 250), 3.0)
            head.setCosmetic(True)
            painter.setPen(head)
            painter.drawLine(QPointF(br.left(), y), QPointF(br.right(), y))
        elif self.fx_mode[0] == "fill":
            y = br.top() + t * br.height()
            n = 16
            hp = QPen(QColor(base.red(), base.green(), base.blue(), 190), 1.2)
            hp.setCosmetic(True)
            painter.setPen(hp)
            for i in range(n + 1):
                yy = br.top() + br.height() * i / n
                if yy <= y:
                    painter.drawLine(QPointF(br.left(), yy), QPointF(br.right(), yy))
            head = QPen(QColor(255, 214, 140, 250), 3.0)
            head.setCosmetic(True)
            painter.setPen(head)
            painter.drawLine(QPointF(br.left(), y), QPointF(br.right(), y))
        else:
            for j in range(4):
                fr = (t + j / 4.0) % 1.0
                wd = 4.0 + fr * 70.0
                pen = QPen(QColor(255, 214, 140, int(150 * (1.0 - fr))), wd)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.drawPath(path)
        painter.restore()

    def shape(self):
        # make thin outlines easy to click
        from PySide6.QtGui import QPainterPathStroker
        s = QPainterPathStroker()
        scale = self.transform().m11() or 1
        view_scale = 1.0
        if self.scene() and self.scene().views():
            view_scale = abs(self.scene().views()[0].transform().m11()) or 1.0
        s.setWidth(2.0 / view_scale / (abs(scale) or 1))  # thin; the click tolerance is applied by the view
        return s.createStroke(self.path())


class BitmapItem(QGraphicsPixmapItem):
    def __init__(self, shape: Shape, opacity=0.6):
        super().__init__()
        self.shape_ref = shape
        img = QImage()
        data = shape.params.get("data")
        if data:
            img.loadFromData(base64.b64decode(data))
        elif shape.params.get("file"):
            img.load(shape.params["file"])
        pm = QPixmap.fromImage(img)
        self.setPixmap(pm)
        w, h = shape.params["w"], shape.params["h"]
        sx = w / max(1, pm.width())
        sy = h / max(1, pm.height())
        # pixmap y runs down; local shape coords are centred with y up
        local = QTransform(sx, 0, 0, -sy, -w / 2, h / 2)
        self.setTransform(local * qtransform(shape.xform))
        self.setOpacity(opacity)
        self.setZValue(-1)
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        # a masked or outline-cropped image shows only what burns
        self._clip = None
        ml = shape.params.get("mask_local")
        if ml:
            from ..core.curves import flatten
            path = QPainterPath()
            path.setFillRule(Qt.OddEvenFill)
            for sp in ml:
                pts, _ = flatten(sp, 0.05)
                if len(pts) < 3:
                    continue
                q = [QPointF((x + w / 2) / sx, (h / 2 - y) / sy) for x, y in pts]
                path.moveTo(q[0])
                for p in q[1:]:
                    path.lineTo(p)
                path.closeSubpath()
            self._clip = path

    def paint(self, painter, option, widget=None):
        if self._clip is not None:
            painter.save()
            painter.setClipPath(self._clip)
            super().paint(painter, option, widget)
            painter.restore()
        else:
            super().paint(painter, option, widget)
        if _glas_fx():
            # glass look: the picture is burnt as a dot raster, shown as a fine dot pattern over it;
            # while the effect plays (fx_k 0..1) a glowing scan line runs down and leaves the raster behind it
            k = getattr(self, "fx_k", None)
            br = self.boundingRect()
            pm = QPixmap(4, 4)
            pm.fill(Qt.transparent)
            pp = QPainter(pm)
            pp.setRenderHint(QPainter.Antialiasing)
            pp.setPen(Qt.NoPen)
            pp.setBrush(QColor(20, 10, 4, 120))
            pp.drawEllipse(QRectF(0.7, 0.7, 2.6, 2.6))
            pp.end()
            painter.save()
            if self._clip is not None:
                painter.setClipPath(self._clip)
            done = br if k is None else QRectF(br.left(), br.top(), br.width(), br.height() * k)
            painter.fillRect(done, QBrush(pm))
            if k is not None:
                y = br.top() + br.height() * k
                line = QPen(QColor(79, 209, 255, 230), 2.4)
                line.setCosmetic(True)
                painter.setPen(line)
                painter.drawLine(QPointF(br.left(), y), QPointF(br.right(), y))
            painter.restore()


class Canvas(QGraphicsView):
    cursorMoved = Signal(float, float)
    shapeCreated = Signal(object)
    shapesMoved = Signal()
    tilesCleared = Signal()            # the head camera pictures were taken away
    moveStarting = Signal()            # just before a mouse move is written into the shapes
    nudgeRequested = Signal(float, float)
    positionClicked = Signal(float, float)
    startPointClicked = Signal(float, float)
    selectionChanged = Signal()
    viewChanged = Signal()             # zoom or scroll (rulers)
    transformRequested = Signal(str, object)   # handle drag finished: kind, matrix
    rotateRequested = Signal(float)    # degrees, positive = counter-clockwise
    measured = Signal(str)
    guidesChanged = Signal()
    guidesAboutToChange = Signal()          # undo step before a guide is added, moved or removed
    toolFinished = Signal()            # back to the selection tool after drawing
    twoPointDone = Signal(object)      # four points of Two-Point Rotate / Scale
    pathExtended = Signal(object, int, bool, object)   # shape, subpath, at end, new subpath (scene)
    cornerRequested = Signal(float)    # corner radius handle of a rectangle

    def __init__(self, doc: Document, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setMouseTracking(True)
        self.setBackgroundBrush(QColor("#4a4a4a"))
        self.tool = "select"
        self._draft = None
        self._start = None
        self._poly: list[QPointF] = []
        self._pan = None
        self.items_by_id: dict[str, QGraphicsItem] = {}
        self.laser_pos: QGraphicsPathItem | None = None
        self.overlay: QGraphicsPixmapItem | None = None
        self.camera_tiles: list[QGraphicsPixmapItem] = []
        self.tiles_cleared = 0          # how often they were cleared: a running scan looks at it
        self._tiles_bar: QFrame | None = None
        self._tiles_box = QRectF()
        self.tiles_caption = ""         # one sentence below the head pictures (why a scan is black and white)
        self.tiles_note = ""            # said across the head pictures (a scan only to look at)
        self._expanding = False
        self._band_start = None
        self._move_started = False
        self.nudge_step = 5.0          # mm per arrow key (Ctrl /5, Shift x4, Ctrl+Shift /50)
        self._init_tools()
        self.lastMeasure = None
        self.setDragMode(QGraphicsView.NoDrag)
        self.setFocusPolicy(Qt.StrongFocus)
        self.scene().selectionChanged.connect(self._expand_groups)
        self._marked: frozenset | None = None      # marked_ids(), until something else is marked
        self.scene().selectionChanged.connect(self._marked_away)
        self.scene().selectionChanged.connect(self.selectionChanged)
        self.rebuild()
        self.scale(1, -1)
        self._fit_scale = None                  # scale of the last fit, None once the user has touched the view
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.actionTriggered.connect(self._touched)

    # ----------------------------------------------------------- content
    def rebuild(self):
        self._index = None
        sc = self.scene()
        # quiet scene while the items go (A-01): removing a selected item emits selectionChanged,
        # and every handler runs over the whole selection again, quadratic for thousands of shapes
        had_sel = bool(sc.selectedItems())
        was = sc.blockSignals(True)
        try:
            for it in list(self.items_by_id.values()):
                sc.removeItem(it)
        finally:
            sc.blockSignals(was)
        self.items_by_id.clear()
        w, h = self.doc.width, self.doc.height
        # only the work area plus a margin (about 12 %): the view no longer scrolls away into nothing
        m = max(w, h) * 0.12
        sc.setSceneRect(QRectF(-m, -m, w + 2 * m, h + 2 * m))
        from ..core.textpath import sync_text_paths
        sync_text_paths(self.doc.shapes)          # texts follow their paths (or go straight without)
        for s in self.doc.shapes:
            self._add_item(s)
        try:                                       # shapes lying outside the bed stay reachable
            ib = sc.itemsBoundingRect()
            if not ib.isNull():
                sc.setSceneRect(sc.sceneRect().united(ib.adjusted(-m, -m, m, m)))
        except Exception:  # noqa: BLE001
            pass
        if getattr(self, "_wp_limit", False):
            self._apply_wp_limit()
        self._update_fills()
        if had_sel:
            sc.selectionChanged.emit()

    def _schedule_fills(self):
        if not getattr(self, "_fills_pending", False):
            self._fills_pending = True
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, self._update_fills)

    def _update_fills(self):
        """View Style Filled: one fill per Fill layer, even-odd over all its closed
        shapes (a ring made of two circles shows its hole, as the laser burns it)."""
        self._fills_pending = False
        sc = self.scene()
        for it in getattr(self, "_fill_items", {}).values():
            if it.scene() is sc:
                sc.removeItem(it)
        self._fill_items = {}
        if not getattr(self, "view_filled", True):
            return
        by_layer = {}
        for s in self.doc.shapes:
            if s.kind == "bitmap":
                continue
            layer = self.doc.layer(s.layer)
            if layer.mode not in ("fill", "offset") + (("image",) if _glas_fx() else ()) or layer.is_tool or not layer.show:
                continue
            by_layer.setdefault(s.layer, []).append(s)
        for idx, shapes in by_layer.items():
            path = QPainterPath()
            path.setFillRule(Qt.OddEvenFill)
            for sh in shapes:
                sub = QPainterPath()
                for poly in shape_path(sh, getattr(self, "view_coarse", False)).toSubpathPolygons():
                    if len(poly) > 2 and poly.isClosed():
                        sub.addPolygon(poly)
                path.addPath(qtransform(sh.xform).map(sub))
            c = QColor(self.doc.layer(idx).color)
            c.setAlpha(150)
            it = QGraphicsPathItem(path)
            it.setPen(Qt.NoPen)
            if _glas_fx():
                # glass look: a fine line pattern shows "this surface is engraved"
                c.setAlpha(255)
                pm = QPixmap(4, 3)
                pm.fill(Qt.transparent)
                pp = QPainter(pm)
                pp.fillRect(0, 0, 4, 1, c)
                pp.end()
                it.setBrush(QBrush(pm))
                if self.doc.layer(idx).mode == "image":
                    # image mode: the area is burnt as a dot raster (photo look)
                    pm = QPixmap(5, 5)
                    pm.fill(Qt.transparent)
                    pp = QPainter(pm)
                    pp.setRenderHint(QPainter.Antialiasing)
                    pp.setPen(Qt.NoPen)
                    pp.setBrush(c)
                    pp.drawEllipse(QRectF(1.1, 1.1, 2.8, 2.8))
                    pp.end()
                    it.setBrush(QBrush(pm))
                base = QColor(c)
                base.setAlpha(70)
                under = QGraphicsPathItem(path, it)
                under.setPen(Qt.NoPen)
                under.setBrush(QBrush(base))
            else:
                it.setBrush(QBrush(c))
            if _glas_fx() and self.doc.layer(idx).mode == "offset":
                # offset fill: the shape is burnt as ever smaller outlines (like tree rings)
                it.setBrush(Qt.NoBrush)
                rc = path.boundingRect().center()
                ring = QColor(c)
                ring.setAlpha(230)
                for k in range(1, 9):
                    f = 1.0 - k * 0.1
                    if f <= 0.05:
                        break
                    tr = QTransform().translate(rc.x(), rc.y()).scale(f, f).translate(-rc.x(), -rc.y())
                    rp = QGraphicsPathItem(tr.map(path), it)
                    rpen = QPen(ring, 0)
                    rpen.setCosmetic(True)
                    rp.setPen(rpen)
                    rp.setBrush(Qt.NoBrush)
            it.setZValue(-1)
            it.setAcceptedMouseButtons(Qt.NoButton)
            sc.addItem(it)
            self._fill_items[idx] = it

    FX_SECONDS = 2.4      # one short run when the mode of a layer changes, then the pattern stands still (saves power)

    def fx_play(self, layer_idx=None):
        """Let the effect of a layer (or of all layers) run once, ca. 1.8 s: spark, scan, fade-in."""
        import time
        from . import glass
        if not _glas_fx() or glass.REDUCE_EFFECTS:
            return
        anim = getattr(self, "_fx_anim", None)
        if anim is None:
            anim = self._fx_anim = {}
        idxs = [layer_idx] if layer_idx is not None else sorted({s.layer for s in self.doc.shapes})
        for i in idxs:
            anim[i] = time.monotonic()
        self._start_fx_timer()

    def _start_fx_timer(self):
        if getattr(self, "_fx_timer", None) is not None:
            return
        from PySide6.QtCore import QTimer
        t = QTimer(self)
        t.setInterval(50)

        def tick():
            import time
            from . import glass
            anim = getattr(self, "_fx_anim", {})
            now = time.monotonic()
            if not _glas_fx() or glass.REDUCE_EFFECTS or not anim:
                for it in self.items_by_id.values():
                    if isinstance(it, ShapeItem):
                        it.fx_live = False
                    elif isinstance(it, BitmapItem) and getattr(it, "fx_k", None) is not None:
                        it.fx_k = None
                        it.update()
                self._fx_stop()
                return
            ShapeItem.phase = (ShapeItem.phase + 1.5) % 26.0
            for idx, t0 in list(anim.items()):
                k = (now - t0) / self.FX_SECONDS
                done = k >= 1.0
                fi = getattr(self, "_fill_items", {}).get(idx)
                if fi is not None:
                    fi.setOpacity(1.0 if done else max(0.05, k))
                for it in self.items_by_id.values():
                    if isinstance(it, ShapeItem) and it.shape_ref.layer == idx:
                        it.fx_live = not done
                    elif isinstance(it, BitmapItem) and it.shape_ref.layer == idx:
                        it.fx_k = None if done else k
                        it.update()
                if done:
                    del anim[idx]
            self.viewport().update()
        t.timeout.connect(tick)
        t.start()
        self._fx_timer = t

    def _fx_stop(self):
        t = getattr(self, "_fx_timer", None)
        if t is not None:
            t.stop()
            t.deleteLater()
        self._fx_timer = None

    def _add_item(self, s: Shape):
        layer = self.doc.layer(s.layer)
        if s.kind == "bitmap":
            it = BitmapItem(s)
        else:
            # the fill itself is drawn per layer (even-odd across all its shapes), see _update_fills
            it = ShapeItem(s, layer.color, filled=False, coarse=getattr(self, "view_coarse", False))
        if _glas_fx():
            it.fx_mode = (layer.mode, _fx_power(layer)) if isinstance(it, ShapeItem) else layer.mode
        it.setVisible(layer.show)
        self.scene().addItem(it)
        self.items_by_id[s.id] = it
        self._schedule_fills()
        return it

    def refresh_shape(self, s: Shape, _linked: bool = True):
        self._index = None
        if _linked:
            # a text on a path follows the path: refresh the texts linked to s (or s itself)
            from ..core.textpath import sync_text_paths
            for t in sync_text_paths(self.doc.shapes, {s.id}):
                if t is not s and t.id in self.items_by_id:
                    self.refresh_shape(t, _linked=False)
        old = self.items_by_id.pop(s.id, None)
        sel = old.isSelected() if old else False
        if old:
            self.scene().removeItem(old)
        it = self._add_item(s)
        it.setSelected(sel)
        self._schedule_fills()

    def refresh_shapes(self, shapes) -> None:
        """refresh_shape for many shapes at once (N-05b). Each refresh drops and re-selects the item,
        which would run every selection handler once per shape (quadratic); here the scene is
        quiet while the items are rebuilt and the selection changes once at the end."""
        shapes = list(shapes)
        if len(shapes) < 3:
            for s in shapes:
                self.refresh_shape(s)
            return
        sc = self.scene()
        before = [s.id for s in self.selected_shapes()]
        # texts on paths follow once for all shapes (a per-shape sync is quadratic, A-01)
        from ..core.textpath import sync_text_paths
        ids = {s.id for s in shapes}
        linked = [t for t in sync_text_paths(self.doc.shapes, ids) if t.id not in ids and t.id in self.items_by_id]
        was = sc.blockSignals(True)
        try:
            for s in shapes + linked:
                self.refresh_shape(s, _linked=False)
        finally:
            sc.blockSignals(was)
        if [s.id for s in self.selected_shapes()] != before:
            sc.selectionChanged.emit()

    def refresh_colors(self):
        changed = set()
        for it in self.items_by_id.values():
            layer = self.doc.layer(it.shape_ref.layer)
            if isinstance(it, ShapeItem):
                it.set_color(layer.color)
                old = it.fx_mode
                it.fx_mode = ((layer.mode, _fx_power(layer)) if _glas_fx() else None)
                if it.fx_mode and (old is None or old[0] != it.fx_mode[0] or (it.fx_mode[0] == "line" and (old[1] >= 25) != (it.fx_mode[1] >= 25))):
                    changed.add(it.shape_ref.layer)
            elif isinstance(it, BitmapItem):
                old = getattr(it, "fx_mode", None)
                it.fx_mode = layer.mode if _glas_fx() else None
                if it.fx_mode and old != it.fx_mode:
                    changed.add(it.shape_ref.layer)
            it.setVisible(layer.show)
        self._update_fills()
        for i in changed:
            self.fx_play(i)
        self.viewport().update()

    def _expand_groups(self):
        ""
        if self._expanding:
            return
        groups = {it.shape_ref.groups[0] for it in self.scene().selectedItems()
                  if hasattr(it, "shape_ref") and it.shape_ref.groups}
        if not groups:
            return
        band = None
        if self._band_start is not None and not self.rubberBandRect().isNull() \
                and self.rubberBandSelectionMode() == Qt.ContainsItemShape:
            band = self.mapToScene(self.rubberBandRect()).boundingRect()
        self._expanding = True
        sc = self.scene()
        was = sc.blockSignals(True)       # one selection change for the whole group (A-01)
        try:
            members: dict[str, list] = {}
            for it in self.items_by_id.values():
                if it.shape_ref.groups and it.shape_ref.groups[0] in groups:
                    members.setdefault(it.shape_ref.groups[0], []).append(it)
            for g, its in members.items():
                take = True if band is None else all(band.contains(i.sceneBoundingRect()) for i in its)
                for it in its:
                    if it.isSelected() != take:
                        it.setSelected(take)
        finally:
            sc.blockSignals(was)
            self._expanding = False

    @staticmethod
    def outermost_group(shape: Shape) -> str | None:
        """The outermost group of a shape (for fill and order options), None if ungrouped."""
        return shape.groups[0] if shape.groups else None

    def selected_shapes(self) -> list[Shape]:
        return [it.shape_ref for it in self.scene().selectedItems() if hasattr(it, "shape_ref")]

    def _marked_away(self):
        self._marked = None

    def marked_ids(self) -> frozenset:
        """The ids of all marked shapes, gone through once per selection: a start asks for them again and again."""
        if self._marked is None:
            self._marked = frozenset(s.id for s in self.selected_shapes())
        return self._marked

    def select_ids(self, ids):
        # one selectionChanged for the whole set (N-05b): every setSelected would run all
        # selection handlers again, which is quadratic for hundreds of shapes
        sc = self.scene()
        ids = list(ids)
        if len(ids) < 3:
            sc.clearSelection()
            for i in ids:
                if i in self.items_by_id:
                    self.items_by_id[i].setSelected(True)
            return
        before = {id(it) for it in sc.selectedItems()}
        was = sc.blockSignals(True)
        try:
            sc.clearSelection()
            for i in ids:
                if i in self.items_by_id:
                    self.items_by_id[i].setSelected(True)
        finally:
            sc.blockSignals(was)
        if {id(it) for it in sc.selectedItems()} != before:
            sc.selectionChanged.emit()

    def fit(self):
        """The whole bed in view. The scale leaves room for both scroll bars, there or not: taken from the room that is
        left just now, a bar that goes makes the bed larger, that brings the bar back, and so on without end."""
        m = 10
        r = QRectF(-m, -m, self.doc.width + 2 * m, self.doc.height + 2 * m)
        room = self.maximumViewportSize()
        w = max(room.width() - self.verticalScrollBar().sizeHint().width() - 4, 1)
        h = max(room.height() - self.horizontalScrollBar().sizeHint().height() - 4, 1)
        k = min(w / r.width(), h / r.height())
        self.setTransform(QTransform.fromScale(k, -k))
        self.centerOn(r.center())
        self._fit_scale = self.transform().m11()

    def fit_again(self):
        """Fit after a change of the window's layout, but only until the user has zoomed, moved or clicked here. After
        that the view must not move by itself, least of all under a mouse button that is held down."""
        if self._fit_scale == self.transform().m11():
            self.fit()

    def _touched(self, *_):
        self._fit_scale = None

    # ------------------------------------------------ workpiece seen by the camera
    def set_workpiece(self, pts):
        """Lightly drawn frame around the workpiece the overhead camera found (doc mm, list of (x, y)), or None.
        Only a drawing aid: it belongs to no layer and is never output."""
        old = getattr(self, "_wp_item", None)
        if old is not None:
            try:
                self.scene().removeItem(old)
            except RuntimeError:
                pass
        self._wp_item = None
        self._wp_pts = [tuple(map(float, p)) for p in pts] if pts is not None and len(pts) >= 3 else None
        if self._wp_pts:
            from PySide6.QtGui import QPolygonF
            pen = QPen(QColor(159, 226, 255, 215), 1.6, Qt.DashLine)
            pen.setCosmetic(True)
            it = self.scene().addPolygon(QPolygonF([QPointF(x, y) for x, y in self._wp_pts]), pen,
                                         QBrush(QColor(159, 226, 255, 26)))
            it.setZValue(-4)
            it.setAcceptedMouseButtons(Qt.NoButton)
            self._wp_item = it
        self._apply_wp_limit()

    def limit_to_workpiece(self, on: bool):
        """Restrict the view to the workpiece (plus a margin) while one is known; off = the whole work area."""
        self._wp_limit = bool(on)
        self._apply_wp_limit(fit=True)

    def _apply_wp_limit(self, fit: bool = False):
        pts = getattr(self, "_wp_pts", None)
        sc = self.scene()
        if getattr(self, "_wp_limit", False) and pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            m = max(max(xs) - min(xs), max(ys) - min(ys)) * 0.15 + 10
            r = QRectF(min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m)
            sc.setSceneRect(r)
            if fit:
                self.fitInView(r, Qt.KeepAspectRatio)
        elif fit:
            w, h = self.doc.width, self.doc.height
            m = max(w, h) * 0.12
            sc.setSceneRect(QRectF(-m, -m, w + 2 * m, h + 2 * m))
            self.fit()

    def set_laser_position(self, x: float, y: float):
        if self.laser_pos is None:
            path = QPainterPath()
            path.addEllipse(QPointF(0, 0), 2.5, 2.5)
            path.moveTo(-5, 0); path.lineTo(5, 0)
            path.moveTo(0, -5); path.lineTo(0, 5)
            self.laser_pos = self.scene().addPath(path)
            self.laser_pos.setZValue(100)
            self._laser_look()
        self.laser_pos.setPos(x, y)
        self.laser_pos.setVisible(True)

    def hide_laser_position(self):
        if self.laser_pos is not None:
            self.laser_pos.setVisible(False)

    HEAD_OFF, HEAD_ON = "#00ff66", "#ff2d4a"     # head marker: beam off / beam really on
    beam_on = False
    big_marker = False                         # while a job runs: the head is easy to see from a distance

    def set_beam(self, on: bool):
        """The marker of the head turns red and filled as long as the beam is really on."""
        if bool(on) != self.beam_on:
            self.beam_on = bool(on)
            self._laser_look()

    def set_big_marker(self, on: bool):
        if bool(on) != self.big_marker:
            self.big_marker = bool(on)
            self._laser_look()

    def _laser_look(self):
        it = self.laser_pos
        if it is None:
            return
        c = QColor(self.HEAD_ON if self.beam_on else self.HEAD_OFF)
        pen = QPen(c, 2 if self.big_marker or self.beam_on else 0)
        pen.setCosmetic(True)
        it.setPen(pen)
        fill = QColor(c)
        fill.setAlpha(150)
        it.setBrush(QBrush(fill) if self.beam_on else QBrush(Qt.NoBrush))
        it.setScale(2.6 if self.big_marker else 1.6 if self.beam_on else 1.0)

    def set_origin_markers(self, job_xy=None, machine_xy=(0.0, 0.0)):
        """Green square = job origin, red square = machine origin."""
        for name in ("_job_mark", "_mach_mark"):
            it = getattr(self, name, None)
            if it is not None:
                self.scene().removeItem(it)
                setattr(self, name, None)
        for name, xy, color in (("_mach_mark", machine_xy, "#ff3030"), ("_job_mark", job_xy, "#20d020")):
            if xy is None:
                continue
            it = self.scene().addRect(QRectF(-2.5, -2.5, 5, 5), QPen(QColor(color), 0), QColor(color))
            it.setZValue(99)
            it.setPos(*xy)
            setattr(self, name, it)

    def show_last_position(self, x: float, y: float):
        self.set_laser_position(x, y)
        self.centerOn(x, y)

    def set_start_arrows(self, arrows):
        """Arrows (x, y, dx, dy) that show start point and direction of shapes."""
        for it in getattr(self, "_arrows", []):
            self.scene().removeItem(it)
        self._arrows = []
        pen = QPen(QColor("#ffcc00"), 0)
        for x, y, dx, dy in arrows:
            L = (dx * dx + dy * dy) ** 0.5 or 1.0
            ux, uy = dx / L * 6, dy / L * 6
            path = QPainterPath()
            path.moveTo(x, y)
            path.lineTo(x + ux, y + uy)
            path.moveTo(x + ux, y + uy)
            path.lineTo(x + ux * 0.6 - uy * 0.3, y + uy * 0.6 + ux * 0.3)
            path.moveTo(x + ux, y + uy)
            path.lineTo(x + ux * 0.6 + uy * 0.3, y + uy * 0.6 - ux * 0.3)
            path.addEllipse(QPointF(x, y), 1.2, 1.2)
            it = self.scene().addPath(path, pen)
            it.setZValue(98)
            self._arrows.append(it)

    def set_overlay(self, image: QImage | None, opacity: float = 0.85, offset=(0.0, 0.0)):
        """Camera picture under the shapes, already rectified to the bed
        (whole image = whole work area), shifted by offset mm (Adjust Overlay)."""
        if self.overlay:
            self.scene().removeItem(self.overlay)
            self.overlay = None
        if image is None or image.isNull():
            self._photo_changed()
            self.viewport().update()
            return
        pm = QPixmap.fromImage(image)
        it = QGraphicsPixmapItem(pm)
        it.setTransformationMode(Qt.SmoothTransformation)
        sx = self.doc.width / pm.width()
        sy = self.doc.height / pm.height()
        it.setTransform(QTransform(sx, 0, 0, -sy, offset[0], self.doc.height + offset[1]))
        it.setZValue(-5)
        it.setOpacity(opacity)
        self.scene().addItem(it)
        self.overlay = it
        self._photo_changed()

    def _photo_changed(self):
        on = self.overlay is not None or bool(self.camera_tiles)
        if on != ShapeItem.on_photo:
            ShapeItem.on_photo = on
            self.refresh_colors()

    def set_overlay_offset(self, dx: float, dy: float):
        if self.overlay:
            t = self.overlay.transform()
            self.overlay.setTransform(QTransform(t.m11(), 0, 0, t.m22(), dx, self.doc.height + dy))

    def set_overlay_opacity(self, v: float):
        if self.overlay:
            self.overlay.setOpacity(v)
        for t in self.camera_tiles:
            t.setOpacity(v)

    def add_camera_tile(self, image: QImage, m: tuple, opacity: float = 0.9):
        """Head-camera picture placed with m = (m11, m12, m21, m22, dx, dy): pixel -> bed mm."""
        it = QGraphicsPixmapItem(QPixmap.fromImage(image))
        it.setTransformationMode(Qt.SmoothTransformation)
        it.setTransform(QTransform(m[0], m[1], m[2], m[3], m[4], m[5]))
        it.setZValue(-4)
        it.setOpacity(opacity)
        self.scene().addItem(it)
        self.camera_tiles.append(it)
        self._photo_changed()
        self.viewport().update()

    def change_camera_tile(self, item, image: QImage | QPixmap):
        """Another picture in the same place; nothing when the tile was cleared meanwhile."""
        if item.scene() is not None:
            item.setPixmap(image if isinstance(image, QPixmap) else QPixmap.fromImage(image))

    def set_tiles_caption(self, text: str, button: str = "", pressed=None) -> None:
        """One sentence and a button right below the head pictures."""
        self.tiles_caption = text if self.camera_tiles else ""
        if self._tiles_bar is not None:
            self._tiles_bar.hide()
            self._tiles_bar.deleteLater()
            self._tiles_bar = None
        self._tiles_box = QRectF()                      # once here, not for thousands of pictures with every repaint
        for i in self.camera_tiles if text or button else ():
            self._tiles_box = self._tiles_box.united(i.sceneBoundingRect())
        if self.camera_tiles and (text or button):
            bar = self._tiles_bar = QFrame(self.viewport())
            bar.setObjectName("tilesBar")
            bar.setStyleSheet("#tilesBar { background: rgba(20, 24, 32, 225); } #tilesBar QLabel { color: #e8eef5; "
                              "background: transparent; font-size: 14px; }")
            bar.setCursor(Qt.ArrowCursor)
            lay = QHBoxLayout(bar)
            lay.setContentsMargins(10, 6, 10, 6)
            lay.setSpacing(12)
            if text:
                lab = QLabel(text)
                lab.setWordWrap(True)
                lay.addWidget(lab, 1)
            if button:
                b = QPushButton(button)
                b.setObjectName("tilesShow")
                b.setFocusPolicy(Qt.NoFocus)            # keys go on belonging to the drawing
                b.clicked.connect(lambda _c=False: pressed())
                lay.addWidget(b)
            self._place_tiles_bar()
        self.viewport().update()

    def _place_tiles_bar(self) -> None:
        """Right below the head pictures; kept inside the view when their lower edge is out of sight."""
        bar = self._tiles_bar
        if bar is None:
            return
        box, view = QRectF(self.mapFromScene(self._tiles_box).boundingRect()), QRectF(self.viewport().rect())
        if not (self.camera_tiles and self.camera_tiles[0].isVisible()) or not box.intersects(view):
            bar.hide()
            return
        w = int(min(max(box.width(), 420.0), view.width() - 40, bar.sizeHint().width() if not self.tiles_caption else 760))
        h = max(bar.heightForWidth(w), bar.minimumSizeHint().height()) if bar.hasHeightForWidth() else bar.sizeHint().height()
        x = max(20.0, min(box.left(), view.right() - 20 - w))
        y = max(8.0, min(box.bottom() + 12, view.bottom() - 16 - h))
        want = QRect(int(x), int(y), w, int(h))
        if bar.geometry() != want:
            bar.setGeometry(want)
        if bar.isHidden():
            bar.show()

    def only_to_look(self) -> bool:
        """Head pictures are shown whose place is not known: nothing may be aimed at in them."""
        return bool(self.tiles_note) and any(i.isVisible() for i in self.camera_tiles)

    def _paint_tiles_note(self, p: QPainter):
        """One sentence at the top of the view, always in sight as long as such pictures are shown."""
        w = self.viewport().width()
        f = p.font()
        f.setPixelSize(16)
        f.setBold(True)
        p.save()
        p.setFont(f)
        flags = Qt.AlignCenter | Qt.TextWordWrap
        r = p.boundingRect(QRectF(w * 0.1, 12, w * 0.8, 200), flags, self.tiles_note)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(20, 24, 32, 225))
        p.drawRect(r.adjusted(-14, -8, 14, 8))
        p.setPen(QColor("#ffb347"))
        p.drawText(r, flags, self.tiles_note)
        p.restore()

    def clear_camera_tiles(self):
        for t in self.camera_tiles:
            self.scene().removeItem(t)
        self.camera_tiles.clear()
        self.tiles_cleared += 1
        self.tiles_note = ""
        self.set_tiles_caption("")
        self.tilesCleared.emit()
        self._photo_changed()
        self.viewport().update()

    # ------------------------------------------------------------ set-up
    def _init_tools(self):
        """State of the editing tools (stage 7)."""
        self.modes = {"move": True, "size": True, "rotate": True, "shear": True}
        self.snap_objects = True
        self.snap_grid = True
        self.grid_spacing = 10.0          # mm, visual grid
        self.grid_contrast = 50           # % (Settings > Units and Grids)
        self.show_center_cross = False
        self.line_cursor = False          # full screen line cursor
        self.setBackgroundBrush(QColor(theme.C["canvas_out"]))
        self.invert_wheel = False
        self._mouse_scene = None
        self.grid_snap = 1.0              # mm
        self.snap_px = 10                 # object snap distance in pixels
        self.click_px = 5                 # click tolerance in pixels
        self.return_to_select = False
        self.unit_mm = 1.0                # 25.4 when the program shows inches
        self._drag = None                 # running handle / move / band / guide / measure drag
        self._snap_mark = None            # (x, y, kind, helpers) shown while dragging
        self._measure = None              # ((x0, y0), (x1, y1), text)
        self._space = False
        self._circle_pts: list[tuple] = []
        self._index = None
        self._flash = None
        self.ext_tools = {}               # tool name -> controller (stage 8: nodes, trim, fillet, text ...)
        self.preview_paths = []           # [(QPainterPath in scene mm, colour)] e.g. live offset preview
        self.view_filled = True           # View Style: fill layers drawn filled
        self.view_coarse = False          # View Style: coarse edges (faster)

    def _ext(self):
        et = getattr(self, "ext_tools", None)
        return et.get(self.tool) if et else None

    def set_preview(self, subpaths, color="#33ddff"):
        """Show world subpaths as a dashed preview (no shapes yet)."""
        from ..core.curves import to_curves
        self.preview_paths = []
        if subpaths:
            path = QPainterPath()
            for sp in subpaths:
                sp = to_curves(sp)
                path.moveTo(*sp["start"])
                for g in sp["segs"]:
                    path.lineTo(g[1], g[2]) if g[0] == "L" else path.cubicTo(*g[1:7])
                if sp.get("closed"):
                    path.closeSubpath()
            self.preview_paths = [(path, color)]
        self.viewport().update()

    # ----------------------------------------------------------- helpers
    def px(self) -> float:
        """mm per screen pixel at the current zoom."""
        return 1.0 / (abs(self.transform().m11()) or 1.0)

    def _snap_index(self, exclude_ids=()):
        from .snapping import SnapIndex
        ex = set(exclude_ids)
        shapes = [s for s in self.doc.shapes if s.id not in ex and self.doc.layer(s.layer).show]
        return SnapIndex(shapes, getattr(self.doc, "guides", []))

    def snap_point(self, x, y, mods=None, index=None, exclude_ids=()):
        """Snap a scene point. Ctrl inverts snapping, Alt snaps from further away
        and aligns with object points (helper lines)."""
        mods = mods if mods is not None else Qt.NoModifier
        inv = bool(mods & Qt.ControlModifier)          # Ctrl turns snapping off when on, on when off
        alt = bool(mods & Qt.AltModifier)
        idx = index or self._snap_index(exclude_ids)
        r = self.snap_px * self.px() * (3 if alt else 1)
        objs = self.snap_objects != inv
        grid = self.snap_grid != inv
        (sx, sy), kind, helpers = idx.snap((x, y), r, objects=objs,
                                          grid=self.grid_snap if grid else 0.0, align=objs and alt)
        return sx, sy, kind, helpers

    def selection_box(self):
        sel = self.selected_shapes()
        return self.doc.bounds(sel) if sel else None

    def _locked(self, shapes) -> bool:
        return any(s.params.get("locked") for s in shapes)

    def handle_positions(self):
        """Handles of the selection frame in view pixels: (kind, key, QPointF)."""
        b = self.selection_box()
        if not b or self._locked(self.selected_shapes()):
            return []
        p0 = self.mapFromScene(QPointF(b[0], b[1]))
        p1 = self.mapFromScene(QPointF(b[2], b[3]))
        x0, x1 = min(p0.x(), p1.x()), max(p0.x(), p1.x())
        y0, y1 = min(p0.y(), p1.y()), max(p0.y(), p1.y())       # view y runs down: y0 is the top
        xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
        out = []
        if self.modes["size"]:
            for key, (hx, hy) in {"tl": (x0, y0), "t": (xm, y0), "tr": (x1, y0), "r": (x1, ym), "br": (x1, y1),
                                  "b": (xm, y1), "bl": (x0, y1), "l": (x0, ym)}.items():
                out.append(("size", key, QPointF(hx, hy)))
        if self.modes["rotate"]:
            o = 14
            for key, (hx, hy) in {"tl": (x0 - o, y0 - o), "tr": (x1 + o, y0 - o), "br": (x1 + o, y1 + o),
                                  "bl": (x0 - o, y1 + o)}.items():
                out.append(("rotate", key, QPointF(hx, hy)))
        if self.modes["shear"]:
            o, d = 10, 22
            for key, (hx, hy) in {"t": (x0 + d, y0 - o), "b": (x1 - d, y1 + o), "l": (x0 - o, y1 - d),
                                  "r": (x1 + o, y0 + d)}.items():
                out.append(("shear", key, QPointF(hx, hy)))
        if self.modes["move"]:
            out.append(("move", "c", QPointF(xm, ym)))
        sel = self.selected_shapes()
        if self.modes["size"] and len(sel) == 1 and sel[0].kind == "rect":
            r = sel[0]
            w, h = r.params["w"], r.params["h"]
            lx = -w / 2 + min(abs(r.params.get("cr", 0.0)), w / 2, h / 2)
            a, b_, c, d, e, f = r.xform
            sx, sy = a * lx + c * h / 2 + e, b_ * lx + d * h / 2 + f
            q = self.mapFromScene(QPointF(sx, sy))
            out.append(("corner", "cr", QPointF(q.x(), q.y() + 9)))
        return out

    def _hit_handle(self, vp: QPointF):
        for kind, key, p in self.handle_positions():
            if abs(p.x() - vp.x()) <= 6 and abs(p.y() - vp.y()) <= 6:
                return kind, key
        return None

    def shape_at(self, scene_pt: QPointF):
        """Topmost visible shape within the click tolerance."""
        r = self.click_px * self.px()
        rect = QRectF(scene_pt.x() - r, scene_pt.y() - r, 2 * r, 2 * r)
        for it in self.scene().items(rect, Qt.IntersectsItemShape, Qt.DescendingOrder):
            if hasattr(it, "shape_ref") and it.isVisible():
                return it
        return None

    def _guide_at(self, scene_pt: QPointF):
        r = self.click_px * self.px()
        for i, (kind, v) in enumerate(getattr(self.doc, "guides", [])):
            if abs((scene_pt.y() if kind == "h" else scene_pt.x()) - v) <= r:
                return i
        return None

    # ---------------------------------------------------- selection logic
    def _members(self, items):
        """Items plus every member of their outermost groups."""
        groups = {it.shape_ref.groups[0] for it in items if it.shape_ref.groups}
        out = list(items)
        if groups:
            for it in self.items_by_id.values():
                if it.shape_ref.groups and it.shape_ref.groups[0] in groups and it not in out:
                    out.append(it)
        return out

    def apply_selection(self, items, op: str = "replace"):
        """op: replace, add (Shift), toggle (Ctrl), remove (Ctrl+Shift)."""
        self._expanding = True
        try:
            if op == "replace":
                self.scene().clearSelection()
            for it in items:
                if op in ("replace", "add"):
                    it.setSelected(True)
                elif op == "remove":
                    it.setSelected(False)
                else:
                    it.setSelected(not it.isSelected())
        finally:
            self._expanding = False
        self.selectionChanged.emit()
        self.viewport().update()

    @staticmethod
    def _op(mods) -> str:
        ctrl, shift = bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier)
        if ctrl and shift:
            return "remove"
        if ctrl:
            return "toggle"
        if shift:
            return "add"
        return "replace"

    def band_select(self, r: QRectF, enclosed: bool, op: str = "replace"):
        """Right-drawn frame (enclosed) or left-drawn (crossing), groups as one."""
        mode = Qt.ContainsItemShape if enclosed else Qt.IntersectsItemShape
        hits = [it for it in self.scene().items(r, mode) if hasattr(it, "shape_ref") and it.isVisible()]
        if enclosed:
            hits = [it for it in hits if r.contains(it.sceneBoundingRect())]
            ok = []
            for it in hits:
                if it.shape_ref.groups:
                    g = it.shape_ref.groups[0]
                    mem = [m for m in self.items_by_id.values() if m.shape_ref.groups and m.shape_ref.groups[0] == g]
                    if not all(m in hits for m in mem):
                        continue
                ok.append(it)
            hits = ok
        else:
            hits = self._members(hits)
        self.apply_selection(hits, op)

    def cycle_selection(self, backwards: bool = False):
        shapes = [s for s in self.doc.shapes if s.id in self.items_by_id and self.items_by_id[s.id].isVisible()]
        if not shapes:
            return
        sel = self.selected_shapes()
        if sel:
            i = shapes.index(sel[-1]) if sel[-1] in shapes else -1
            i = (i - 1) % len(shapes) if backwards else (i + 1) % len(shapes)
        else:
            i = len(shapes) - 1 if backwards else 0
        self.apply_selection([self.items_by_id[shapes[i].id]])

    def flash(self, shapes):
        """Flash Shapes in Current Layer: blink them a few times."""
        from PySide6.QtCore import QTimer
        items = [self.items_by_id[s.id] for s in shapes if s.id in self.items_by_id]
        state = {"n": 0}

        def tick():
            state["n"] += 1
            for it in items:
                it.setVisible(state["n"] % 2 == 0)
            if state["n"] >= 6:
                for it in items:
                    it.setVisible(self.doc.layer(it.shape_ref.layer).show)
                t.stop()
        t = QTimer(self)
        t.timeout.connect(tick)
        t.start(150)
        self._flash = t

    # -------------------------------------------------------- background
    def drawBackground(self, p: QPainter, rect: QRectF):
        super().drawBackground(p, rect)
        w, h = self.doc.width, self.doc.height
        p.fillRect(QRectF(0, 0, w, h), QColor(theme.BED_GLAS))
        k = getattr(self, "grid_contrast", 50) / 50.0

        def gc(base):
            # grid colour: contrast 0 = page colour, 50 = default, 100 = twice as strong
            v = int(max(0, min(255, 0x48 + (base - 0x20) * k)))
            return QColor(v, v, v)
        sp = max(0.01, self.grid_spacing)
        step_px = sp / self.px()
        # finer tenths once the grid opens up, coarser when it would be a blur
        sub = sp / 10 if step_px >= 80 else None
        while step_px < 6:
            sp *= 5
            step_px = sp / self.px()
        if sub:
            pen = QPen(gc(0x27), 0)
            p.setPen(pen)
            self._grid_lines(p, rect, sub, w, h)
        p.setPen(QPen(gc(0x2e), 0))
        self._grid_lines(p, rect, sp, w, h)
        p.setPen(QPen(gc(0x3c), 0))
        self._grid_lines(p, rect, sp * 5, w, h)
        if self.overlay is not None or self.camera_tiles:
            # the photo lies on top of this background, so the grid is drawn again on top (lighter)
            pass

    @staticmethod
    def _grid_lines(p, rect, step, w, h):
        x0 = max(0.0, math.floor(rect.left() / step) * step)
        x1 = min(w, rect.right())
        x = x0
        while x <= x1 + 1e-9:
            p.drawLine(QPointF(x, 0), QPointF(x, h))
            x += step
        y0 = max(0.0, math.floor(rect.top() / step) * step)
        y1 = min(h, rect.bottom())
        y = y0
        while y <= y1 + 1e-9:
            p.drawLine(QPointF(0, y), QPointF(w, y))
            y += step

    def drawForeground(self, p: QPainter, rect: QRectF):
        p.setPen(QPen(QColor("#7a7a7a"), 0))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(0, 0, self.doc.width, self.doc.height))
        if (self.overlay is not None or self.camera_tiles) and self.grid_spacing > 0:
            p.setPen(QPen(QColor(255, 255, 255, 40), 0))
            self._grid_lines(p, rect, max(self.grid_spacing, 10) * 5, self.doc.width, self.doc.height)
        if getattr(self, "show_center_cross", False):
            p.setPen(QPen(QColor("#888888"), 0, Qt.DashDotLine))
            cx, cy = self.doc.width / 2, self.doc.height / 2
            p.drawLine(QPointF(cx, 0), QPointF(cx, self.doc.height))
            p.drawLine(QPointF(0, cy), QPointF(self.doc.width, cy))
        ms = getattr(self, "_mouse_scene", None)
        if getattr(self, "line_cursor", False) and ms is not None:
            p.setPen(QPen(QColor(255, 255, 255, 90), 0))
            p.drawLine(QPointF(rect.left(), ms.y()), QPointF(rect.right(), ms.y()))
            p.drawLine(QPointF(ms.x(), rect.top()), QPointF(ms.x(), rect.bottom()))
        if self._tiles_bar is not None:                 # moved, zoomed, hidden: not while painting
            QTimer.singleShot(0, self, self._place_tiles_bar)
        for z in (getattr(self, "no_go", None) or list)():       # no-go zones: red and hatched
            if z.get("on", True):
                r = QRectF(z["x"], z["y"], z["w"], z["h"])
                p.fillRect(r, QColor(255, 60, 70, 40))
                hatch = QBrush(QColor(255, 60, 70, 150), Qt.BDiagPattern)
                hatch.setTransform(p.worldTransform().inverted()[0])
                p.setPen(QPen(QColor(255, 60, 70), 0))
                p.setBrush(hatch)
                p.drawRect(r)
                p.setBrush(Qt.NoBrush)
        mp = getattr(self, "marks_preview", None)
        if mp:                                    # registration marks of the job: crosses with number (preview)
            p.setPen(QPen(QColor("#4fd1ff"), 0))
            r = 4.0
            for i, (mx, my) in enumerate(mp, 1):
                p.drawLine(QPointF(mx - r, my), QPointF(mx + r, my))
                p.drawLine(QPointF(mx, my - r), QPointF(mx, my + r))
                p.drawEllipse(QPointF(mx, my), r * 0.55, r * 0.55)
        gpen = QPen(QColor("#33c3ff"), 0)
        gpen.setStyle(Qt.DashLine)
        p.setPen(gpen)
        for kind, v in getattr(self.doc, "guides", []):
            if kind == "h":
                p.drawLine(QPointF(rect.left(), v), QPointF(rect.right(), v))
            else:
                p.drawLine(QPointF(v, rect.top()), QPointF(v, rect.bottom()))
        # from here on: screen pixels
        p.save()
        p.resetTransform()
        if self.only_to_look():
            self._paint_tiles_note(p)
        if mp:
            p.setPen(QPen(QColor("#4fd1ff"), 1))
            for i, (mx, my) in enumerate(mp, 1):
                q = self.mapFromScene(QPointF(mx, my))
                p.drawText(q.x() + 9, q.y() - 7, f"Passmarke {i}")
        if self.tool == "select" and (self._drag is None or self._drag["kind"] in ("band",)):
            b = self.selection_box()
            if b:
                q0 = self.mapFromScene(QPointF(b[0], b[1]))
                q1 = self.mapFromScene(QPointF(b[2], b[3]))
                p.setPen(QPen(QColor("#9ad0ff"), 1, Qt.DotLine))
                p.drawRect(QRectF(q0, q1).normalized())
                for kind, key, hp in self.handle_positions():
                    p.setPen(QPen(QColor("#ffffff"), 1))
                    p.setBrush(QColor({"size": "#2a7fff", "rotate": "#ffaa00", "shear": "#bb66ff",
                                       "move": "#20c060", "corner": "#ff5050"}[kind]))
                    if kind == "size":
                        p.drawRect(QRectF(hp.x() - 4, hp.y() - 4, 8, 8))
                    elif kind in ("rotate", "corner"):
                        p.drawEllipse(hp, 4.5 if kind == "rotate" else 3.5, 4.5 if kind == "rotate" else 3.5)
                    elif kind == "shear":
                        p.drawPolygon([QPointF(hp.x(), hp.y() - 5), QPointF(hp.x() + 5, hp.y()),
                                       QPointF(hp.x(), hp.y() + 5), QPointF(hp.x() - 5, hp.y())])
                    else:
                        p.drawLine(QPointF(hp.x() - 6, hp.y()), QPointF(hp.x() + 6, hp.y()))
                        p.drawLine(QPointF(hp.x(), hp.y() - 6), QPointF(hp.x(), hp.y() + 6))
                p.setBrush(Qt.NoBrush)
        if self._drag and self._drag["kind"] == "band":
            a, c = self._drag["v0"], self._drag["v1"]
            enclosed = c.x() >= a.x()
            col = QColor("#ff4040") if enclosed else QColor("#30d030")
            p.setPen(QPen(col, 1, Qt.DashLine))
            fill = QColor(col)
            fill.setAlpha(30)
            p.setBrush(fill)
            p.drawRect(QRectF(a, c).normalized())
            p.setBrush(Qt.NoBrush)
        if self._snap_mark:
            x, y, kind, helpers = self._snap_mark
            hpen = QPen(QColor("#ff66cc"), 1, Qt.DashLine)
            for (ax, ay), (bx, by) in helpers:
                p.setPen(hpen)
                p.drawLine(self.mapFromScene(QPointF(ax, ay)), self.mapFromScene(QPointF(bx, by)))
            if kind:
                from .snapping import KIND_LABELS
                q = self.mapFromScene(QPointF(x, y))
                p.setPen(QPen(QColor("#ff66cc"), 1.5))
                p.drawRect(QRectF(q.x() - 4, q.y() - 4, 8, 8))
                p.drawText(QPointF(q.x() + 8, q.y() - 6), KIND_LABELS.get(kind, kind))
        if self._measure:
            (ax, ay), (bx, by), text = self._measure
            qa, qb = self.mapFromScene(QPointF(ax, ay)), self.mapFromScene(QPointF(bx, by))
            p.setPen(QPen(QColor("#ffee55"), 1.5))
            p.drawLine(qa, qb)
            p.drawText(QPointF(qb.x() + 10, qb.y() + 14), text)
        p.restore()
        for path, col in self.preview_paths:
            pen = QPen(QColor(col), 1.5, Qt.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        ext = self._ext()
        if ext is not None and hasattr(ext, "paint"):
            ext.paint(p)

    # --------------------------------------------------------- navigation
    def wheelEvent(self, ev):
        """Zoom with the point under the mouse staying put, whatever tool is active."""
        up = ev.angleDelta().y() > 0
        if self.invert_wheel:
            up = not up
        f = 1.2 if up else 1 / 1.2
        pos = ev.position().toPoint()
        before = self.mapToScene(pos)
        old = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.scale(f, f)
        after = self.mapFromScene(before)
        d = after - pos
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + d.y())
        self.setTransformationAnchor(old)
        self.viewChanged.emit()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.viewChanged.emit()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.fit_again()
        self.viewChanged.emit()

    def zoom(self, f: float):
        self.scale(f, f)
        self.viewChanged.emit()

    def set_tool(self, tool: str):
        old = self._ext() if hasattr(self, "ext_tools") else None
        if old is not None and hasattr(old, "leave") and tool != self.tool:
            old.leave()
        if tool != self.tool and hasattr(self.window(), "clear_tool_hint"):
            self.window().clear_tool_hint()
        self.tool = tool
        self.preview_paths = []
        new = self._ext()
        if new is not None and hasattr(new, "enter"):
            new.enter()
        self.setDragMode(QGraphicsView.NoDrag)
        self.viewport().setCursor(Qt.ArrowCursor if tool == "select" else Qt.OpenHandCursor if tool == "pan"
                                  else Qt.CrossCursor)
        self._cancel_draft()
        self._measure = None
        self._circle_pts = []
        self.viewport().update()

    def _cancel_draft(self):
        if self._draft is not None:
            self.scene().removeItem(self._draft)
        self._draft = None
        self._start = None
        self._poly = []
        self._hout = {}
        self._smooth = set()
        self._line_press = None
        self._extend = None

    def cancel_drag(self):
        """Esc while dragging: put everything back, no undo step."""
        d = self._drag
        if not d:
            return False
        if d["kind"] in ("size", "rotate", "shear", "move"):
            for it, t in d["orig"].items():
                it.setTransform(t)
        if d["kind"] == "corner" and d["shape"].id in self.items_by_id:
            self.items_by_id[d["shape"].id].setPath(shape_path(d["shape"]))
        if d["kind"] == "guide" and d.get("orig") is not None:
            self.doc.guides[d["index"]] = d["orig"]
        elif d["kind"] == "guide" and d.get("new"):
            del self.doc.guides[d["index"]]
        self._drag = None
        self._snap_mark = None
        self.viewport().update()
        return True

    DRAW_TOOLS = ("rect", "ellipse", "triangle", "pentagon", "polygon", "octagon", "star", "dualstar")

    # -------------------------------------------------------------- mouse
    def mousePressEvent(self, ev):
        self._touched()
        vp = ev.position()
        pt = self.mapToScene(vp.toPoint())
        mods = ev.modifiers()
        if ev.button() == Qt.MiddleButton or (ev.button() == Qt.LeftButton and (self._space or self.tool == "pan")):
            self._pan = vp
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        ext = self._ext()
        if ext is not None and ev.button() in (Qt.LeftButton, Qt.RightButton):
            ext.press(pt, mods, ev.button())
            return
        if self.tool == "position" and ev.button() == Qt.LeftButton:
            self.positionClicked.emit(pt.x(), pt.y())
            return
        if self.tool == "startpoint" and ev.button() == Qt.LeftButton:
            self.startPointClicked.emit(pt.x(), pt.y())
            return
        if self.tool == "measure" and ev.button() == Qt.LeftButton:
            sx, sy, kind, h = self.snap_point(pt.x(), pt.y(), mods)
            self._drag = {"kind": "measure", "p0": (sx, sy), "v0": vp, "moved": False}
            return
        if self.tool == "circle3" and ev.button() == Qt.LeftButton:
            sx, sy, *_ = self.snap_point(pt.x(), pt.y(), mods)
            self._circle_pts.append((sx, sy))
            if len(self._circle_pts) == 3:
                from ..core.edit import circle_from_3_points
                res = circle_from_3_points(*self._circle_pts)
                self._circle_pts = []
                if res:
                    (cx, cy), r = res
                    self.shapeCreated.emit(Shape("ellipse", 0, (1, 0, 0, 1, cx, cy), {"rx": r, "ry": r}))
                    self._after_draw()
            return
        if self.tool == "twopoint" and ev.button() == Qt.LeftButton:
            sx, sy, *_ = self.snap_point(pt.x(), pt.y(), mods)
            self._circle_pts.append((sx, sy))
            if len(self._circle_pts) == 4:
                pts, self._circle_pts = self._circle_pts, []
                self.twoPointDone.emit(pts)
            self.measured.emit(f"Zwei-Punkte: Punkt {len(self._circle_pts) + 1} von 4 klicken"
                               if self._circle_pts else "")
            return
        if self.tool in self.DRAW_TOOLS and ev.button() == Qt.LeftButton:
            sx, sy, *_ = self.snap_point(pt.x(), pt.y(), mods)
            self._start = QPointF(sx, sy)
            pen = QPen(QColor("#ffffff"), 0)
            pen.setStyle(Qt.DashLine)
            self._draft = self.scene().addPath(QPainterPath(), pen)
            return
        if self.tool == "line":
            if ev.button() == Qt.RightButton:
                self._finish_line()
                return
            sx, sy, kind, _ = self.snap_point(pt.x(), pt.y(), mods)
            if self._poly and mods & Qt.ShiftModifier:
                sx, sy = self._constrained(sx, sy)
            if len(self._poly) >= 2 and math.hypot(sx - self._poly[0].x(), sy - self._poly[0].y()) \
                    < max(1e-6, self.snap_px * self.px()):
                self._poly.append(QPointF(self._poly[0]))       # click on the start closes
                self._finish_line()
                return
            if not self._poly:
                self._extend = self._open_end_at(sx, sy)
                if self._extend:
                    sx, sy = self._extend[2]
            self._poly.append(QPointF(sx, sy))
            self._line_press = (len(self._poly) - 1, vp)
            self._update_line_draft(QPointF(sx, sy))
            return
        if ev.button() == Qt.RightButton:       # Qt would clear the selection: the context menu decides on it
            return
        if self.tool != "select" or ev.button() != Qt.LeftButton:
            super().mousePressEvent(ev)
            return
        self.setFocus()
        h = self._hit_handle(vp)
        if h and h[0] == "corner":
            r = self.selected_shapes()[0]
            self._drag = {"kind": "corner", "shape": r, "value": r.params.get("cr", 0.0)}
            return
        if h:
            self._start_transform(h[0], h[1], pt, mods)
            return
        it = self.shape_at(pt)
        if it is not None:
            op = self._op(mods)
            group = self._members([it])
            if op != "replace" or not it.isSelected():
                self.apply_selection(group, op)
            if it.isSelected() and op in ("replace", "add") and self.modes.get("move", True):
                self._start_transform("move", "c", pt, mods)        # switch "Verschieben" off = no dragging
            return
        gi = self._guide_at(pt)
        if gi is not None:
            self.guidesAboutToChange.emit()
            from .snapping import SnapIndex
            others = [g for k, g in enumerate(self.doc.guides) if k != gi]
            shapes = [s for s in self.doc.shapes if self.doc.layer(s.layer).show]
            self._drag = {"kind": "guide", "index": gi, "orig": tuple(self.doc.guides[gi]),
                          "snap": SnapIndex(shapes, others)}     # never snap to itself
            return
        self._drag = {"kind": "band", "v0": vp, "v1": vp, "op": self._op(mods)}

    def _start_transform(self, kind, key, pt, mods):
        sel = self.selected_shapes()
        if not sel or self._locked(sel):
            if sel:
                self.measured.emit("Gesperrt: Formen lassen sich wählen, aber nicht verändern (Unlock)")
            return
        b = self.doc.bounds(sel)
        items = [self.items_by_id[s.id] for s in sel if s.id in self.items_by_id]
        idx = self._snap_index({s.id for s in sel})
        grab = (pt.x(), pt.y())
        if kind == "move":                  # grab the nearest own point, so that point snaps
            from .snapping import SnapIndex
            own = SnapIndex(sel)
            r = self.snap_px * self.px()
            g, k, _ = own.snap(grab, r, objects=True)
            if k:
                grab = g
        self._drag = {"kind": kind, "key": key, "p0": grab, "box": b, "orig": {it: it.transform() for it in items},
                      "index": idx, "m": None, "v0": None}

    def _transform_matrix(self, d, x, y, mods):
        from ..core.edit import mat_about, rotation
        b = d["box"]
        kind, key = d["kind"], d["key"]
        gx, gy = d["p0"]
        if kind == "move":
            dx, dy = x - gx, y - gy
            if mods & Qt.ShiftModifier:
                from .snapping import constrain_45
                dx, dy = constrain_45(dx, dy)
            tx, ty, k, helpers = self.snap_point(gx + dx, gy + dy, mods, d["index"])
            if mods & Qt.ShiftModifier:
                tx, ty, k, helpers = gx + dx, gy + dy, None, []
            self._snap_mark = (tx, ty, k, helpers)
            return (1, 0, 0, 1, tx - gx, ty - gy)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if kind == "rotate":
            a0 = math.atan2(gy - cy, gx - cx)
            a1 = math.atan2(y - cy, x - cx)
            deg = math.degrees(a1 - a0)
            if mods & Qt.ShiftModifier:
                deg = round(deg / 15) * 15
            elif mods & Qt.ControlModifier:
                deg = round(deg / 5) * 5
            self._snap_mark = (x, y, None, [])
            self.measured.emit(f"Drehen: {num(-deg)}°")
            return rotation(deg, cx, cy)
        sx_, sy_, k, helpers = self.snap_point(x, y, mods & ~Qt.ControlModifier, d["index"])
        self._snap_mark = (sx_, sy_, k, helpers)
        x, y = sx_, sy_
        if kind == "shear":
            if key in ("t", "b"):
                ay = b[1] if key == "t" else b[3]
                hy = b[3] if key == "t" else b[1]
                kx = (x - gx) / (hy - ay) if abs(hy - ay) > 1e-9 else 0.0
                return mat_about(cx, ay, 1, 0, kx, 1)
            ax = b[2] if key == "l" else b[0]
            hx = b[0] if key == "l" else b[2]
            ky = (y - gy) / (hx - ax) if abs(hx - ax) > 1e-9 else 0.0
            return mat_about(ax, cy, 1, ky, 0, 1)
        # size: the opposite handle stays (Ctrl: the centre)
        fx = {"l": 0, "r": 1}.get(key[-1] if key not in ("t", "b") else "", None)
        fy = {"t": 1, "b": 0}.get(key[0] if key not in ("l", "r") else "", None)
        if mods & Qt.ControlModifier:
            ax_, ay_ = cx, cy
        else:
            ax_ = b[2] - (b[2] - b[0]) * fx if fx is not None else cx
            ay_ = b[3] - (b[3] - b[1]) * fy if fy is not None else cy
        hx = b[0] + (b[2] - b[0]) * fx if fx is not None else cx
        hy = b[1] + (b[3] - b[1]) * fy if fy is not None else cy
        sx = (x - ax_) / (hx - ax_) if fx is not None and abs(hx - ax_) > 1e-9 else 1.0
        sy = (y - ay_) / (hy - ay_) if fy is not None and abs(hy - ay_) > 1e-9 else 1.0
        if fx is not None and fy is not None and not (mods & Qt.ShiftModifier):
            k = sx if abs(sx) >= abs(sy) else sy
            sx = sy = k
        if abs(sx) < 1e-6:
            sx = 1e-6
        if abs(sy) < 1e-6:
            sy = 1e-6
        self.measured.emit(f"Größe: {num(abs(sx) * (b[2] - b[0]))} × {num(abs(sy) * (b[3] - b[1]))} mm")
        return mat_about(ax_, ay_, sx, 0, 0, sy)

    def _len(self, mm: float) -> str:
        """A length in the unit of the work area: two decimals, three in inches."""
        return num(mm / self.unit_mm, 2 if self.unit_mm == 1.0 else 3)

    def mouseMoveEvent(self, ev):
        vp = ev.position()
        pt = self.mapToScene(vp.toPoint())
        mods = ev.modifiers()
        self.cursorMoved.emit(pt.x(), pt.y())
        self._mouse_scene = pt
        if self.line_cursor:
            self.viewport().update()
        if self._pan is not None:
            d = vp - self._pan
            self._pan = vp
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))
            return
        ext = self._ext()
        if ext is not None:
            ext.move(pt, mods, ev.buttons())
            return
        d = self._drag
        if d:
            if d["kind"] == "band":
                d["v1"] = vp
                self.viewport().update()
                return
            if d["kind"] == "guide":
                kind, _ = self.doc.guides[d["index"]]
                sx, sy, *_ = self.snap_point(pt.x(), pt.y(), mods, index=d.get("snap"))
                self.doc.guides[d["index"]] = (kind, sy if kind == "h" else sx)
                self.viewport().update()
                return
            if d["kind"] == "corner":
                r = d["shape"]
                a, b_, c, dd, e, f = r.xform
                det = a * dd - b_ * c or 1.0
                lx = (dd * (pt.x() - e) - c * (pt.y() - f)) / det
                w, h = r.params["w"], r.params["h"]
                d["value"] = max(0.0, min(lx + w / 2, w / 2, h / 2))
                it = self.items_by_id.get(r.id)
                if it is not None:
                    import copy
                    tmp = copy.deepcopy(r)
                    tmp.params["cr"] = d["value"]
                    it.setPath(shape_path(tmp))
                self.measured.emit(f"Eckenradius {self._len(d['value'])}")
                return
            if d["kind"] == "measure":
                sx, sy, k, helpers = self.snap_point(pt.x(), pt.y(), mods)
                from ..core.edit import measure_points
                m = measure_points(d["p0"], (sx, sy))
                u = self.unit_mm
                text = (f"Länge {self._len(m['length'])}  dx {self._len(m['dx'])}  dy {self._len(m['dy'])}  "
                        f"Winkel {num(m['angle'])}°")
                self._measure = (d["p0"], (sx, sy), text)
                self._snap_mark = (sx, sy, k, helpers)
                d["moved"] = True
                self.measured.emit(text)
                self.viewport().update()
                return
            m = self._transform_matrix(d, pt.x(), pt.y(), mods)
            d["m"] = m
            qm = qtransform(m)
            for it, t in d["orig"].items():
                it.setTransform(t * qm)
            self.viewport().update()
            return
        if self._start is not None and self._draft is not None:
            sx, sy, k, helpers = self.snap_point(pt.x(), pt.y(), mods & ~(Qt.ControlModifier | Qt.ShiftModifier))
            self._snap_mark = (sx, sy, k, helpers)
            s = self._draw_shape(self._start, QPointF(sx, sy), mods)
            if s is not None:
                path = shape_path(s)
                self._draft.setPath(qtransform(s.xform).map(path))
            self.viewport().update()
            return
        if self.tool == "line" and self._poly:
            if self._line_press is not None and ev.buttons() & Qt.LeftButton:
                i, v0 = self._line_press
                if (vp - v0).manhattanLength() > 3:          # click and drag: curve handle of this node
                    self._hout[i] = (pt.x(), pt.y())
                    self._update_line_draft(None)
                    return
            sx, sy, k, helpers = self.snap_point(pt.x(), pt.y(), mods)
            if mods & Qt.ShiftModifier:
                sx, sy = self._constrained(pt.x(), pt.y())
                k, helpers = None, []
            self._snap_mark = (sx, sy, k, helpers)
            last = self._poly[-1]
            dx, dy = sx - last.x(), sy - last.y()
            self.measured.emit(f"dx {self._len(dx)}  dy {self._len(dy)}  len {self._len(math.hypot(dx, dy))}  "
                               f"Winkel {num(math.degrees(math.atan2(dy, dx)))}°")
            self._update_line_draft(QPointF(sx, sy))
            self.viewport().update()
            return
        if self.tool in self.DRAW_TOOLS + ("line", "measure", "circle3", "twopoint"):
            if self._index is None:
                self._index = self._snap_index()
            sx, sy, k, helpers = self.snap_point(pt.x(), pt.y(), mods, self._index)
            self._snap_mark = (sx, sy, k, helpers) if k not in (None, "grid") else None
            self.viewport().update()
            return
        if self.tool == "select":
            h = self._hit_handle(vp)
            cur = {"size": Qt.SizeFDiagCursor, "rotate": Qt.CrossCursor, "shear": Qt.SizeHorCursor,
                   "move": Qt.SizeAllCursor}.get(h[0]) if h else (
                Qt.SplitVCursor if self._guide_at(pt) is not None and self.doc.guides[self._guide_at(pt)][0] == "h"
                else Qt.SplitHCursor if self._guide_at(pt) is not None else Qt.ArrowCursor)
            if self._space:
                cur = Qt.OpenHandCursor
            self.viewport().setCursor(cur)
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MiddleButton or (self._pan is not None and ev.button() == Qt.LeftButton):
            self._pan = None
            self.viewport().setCursor(Qt.OpenHandCursor if self._space or self.tool == "pan" else
                                      Qt.ArrowCursor if self.tool == "select" else Qt.CrossCursor)
            return
        ext = self._ext()
        if ext is not None:
            ext.release(self.mapToScene(ev.position().toPoint()), ev.modifiers())
            return
        d = self._drag
        if d:
            self._drag = None
            self._snap_mark = None
            if d["kind"] == "band":
                a, c = d["v0"], d["v1"]
                if abs(c.x() - a.x()) < 3 and abs(c.y() - a.y()) < 3:
                    if d["op"] == "replace":
                        self.apply_selection([])
                else:
                    r = QRectF(self.mapToScene(a.toPoint()), self.mapToScene(c.toPoint())).normalized()
                    self.band_select(r, c.x() >= a.x(), d["op"])
            elif d["kind"] == "corner":
                it = self.items_by_id.get(d["shape"].id)
                if it is not None:
                    it.setPath(shape_path(d["shape"]))
                self.cornerRequested.emit(d["value"])
            elif d["kind"] == "guide":
                if not self.viewport().rect().contains(ev.position().toPoint()):
                    del self.doc.guides[d["index"]]        # dragged back onto the ruler
                self.guidesChanged.emit()
            elif d["kind"] == "measure":
                if not d["moved"]:
                    it = self.shape_at(self.mapToScene(ev.position().toPoint()))
                    if it is not None:
                        from ..core.edit import measure_shape
                        m = measure_shape(it.shape_ref)
                        u = self.unit_mm
                        unit = "in" if u != 1.0 else "mm"
                        text = (f"Umfang {self._len(m['length'])} {unit}, "
                                + (f"Fläche {num(m['area'] / u / u, 2 if u == 1.0 else 3)} {unit}², " if m["area"] is not None else "")
                                + f"{m['nodes']} Knoten, " + ("geschlossen" if m["closed"] else "offen"))
                        self._measure = None
                        self.measured.emit(text)
                        self.lastMeasure = m
            elif d.get("m") is not None:
                for it, t in d["orig"].items():
                    it.setTransform(t)
                m = d["m"]
                if m != (1, 0, 0, 1, 0, 0) and m != (1, 0, 0, 1, 0.0, 0.0):
                    self.transformRequested.emit(d["kind"], m)
            self.viewport().update()
            return
        if self.tool == "line":
            self._line_press = None
        if self._start is not None:
            pt = self.mapToScene(ev.position().toPoint())
            sx, sy, *_ = self.snap_point(pt.x(), pt.y(), ev.modifiers() & ~(Qt.ControlModifier | Qt.ShiftModifier))
            s = self._draw_shape(self._start, QPointF(sx, sy), ev.modifiers())
            self._cancel_draft()
            self._snap_mark = None
            if s is not None:
                self.shapeCreated.emit(s)
                self._after_draw()
            return
        super().mouseReleaseEvent(ev)

    def _after_draw(self):
        self._index = None
        if self.return_to_select:
            self.toolFinished.emit()

    def _draw_shape(self, a: QPointF, c: QPointF, mods):
        """Shape of a drawing tool from the drag a -> c. Shift: regular, Ctrl: from the centre."""
        from ..core import edit
        dx, dy = c.x() - a.x(), c.y() - a.y()
        if mods & Qt.ShiftModifier:
            m = max(abs(dx), abs(dy))
            dx, dy = math.copysign(m, dx or 1), math.copysign(m, dy or 1)
        if mods & Qt.ControlModifier:
            cx, cy, w, h = a.x(), a.y(), 2 * abs(dx), 2 * abs(dy)
        else:
            cx, cy, w, h = a.x() + dx / 2, a.y() + dy / 2, abs(dx), abs(dy)
        if w < 0.2 or h < 0.2:
            return None
        xf = (1.0, 0.0, 0.0, 1.0, cx, cy)
        if self.tool == "rect":
            return Shape("rect", 0, xf, {"w": w, "h": h, "cr": 0})
        if self.tool == "ellipse":
            return Shape("ellipse", 0, xf, {"rx": w / 2, "ry": h / 2})
        sides = {"triangle": 3, "pentagon": 5, "polygon": 6, "octagon": 8}.get(self.tool)
        if sides:
            s = edit.polygon_shape(0, 0, 0, 1.0, sides)
        elif self.tool == "star":
            s = edit.star_shape(0, 0, 0, 1.0, 0.382, 5)
        else:
            s = edit.star_shape(0, 0, 0, 1.0, 0.7, 8)
        b = s.bounds()
        kx, ky = w / (b[2] - b[0]), h / (b[3] - b[1])
        if mods & Qt.ShiftModifier:          # regular: same scale both ways, fits the square
            kx = ky = min(kx, ky)
        s.scale_about(kx, ky, 0, 0)
        b = s.bounds()
        s.translate(cx - (b[0] + b[2]) / 2, cy - (b[1] + b[3]) / 2)
        return s

    def mouseDoubleClickEvent(self, ev):
        ext = self._ext()
        if ext is not None and hasattr(ext, "double"):
            ext.double(self.mapToScene(ev.position().toPoint()), ev.modifiers())
            return
        if self.tool == "line":
            self._finish_line()
            return
        super().mouseDoubleClickEvent(ev)

    # --------------------------------------------------------------- keys
    def focusNextPrevChild(self, nxt):
        return False            # Tab cycles through the shapes instead of leaving the view

    def event(self, ev):
        # while a tool takes the keyboard (typing text, node keys), menu shortcuts such as
        # P (center), "." (rotate) or D must not fire
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.ShortcutOverride:
            ext = self._ext()
            if ext is not None and hasattr(ext, "takes_key") and ext.takes_key(ev):
                ev.accept()
                return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        key, mods = ev.key(), ev.modifiers()
        ext = self._ext()
        if ext is not None and ext.key(ev):
            return
        if self.tool == "line" and self._poly and key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
            self._finish_line()                      # Enter, Esc or right click end the line
            return
        if self.tool == "line" and self._poly and key == Qt.Key_S:
            i = len(self._poly) - 1                  # S: smooth node
            self._smooth.symmetric_difference_update({i})
            self._update_line_draft(None)
            return
        if key == Qt.Key_Escape:
            if self.cancel_drag():
                return
            self._cancel_draft()
            self._circle_pts = []
            self._measure = None
            self.apply_selection([])
            return
        if key == Qt.Key_Space and not ev.isAutoRepeat():
            self._space = True
            self.viewport().setCursor(Qt.OpenHandCursor)
            return
        if key in (Qt.Key_Tab, Qt.Key_Backtab):
            self.cycle_selection(key == Qt.Key_Backtab or bool(mods & Qt.ShiftModifier))
            return
        if key in (Qt.Key_Plus, Qt.Key_Equal) and not (mods & Qt.ControlModifier):
            self.zoom(1.25)
            return
        if key == Qt.Key_Minus and not (mods & Qt.ControlModifier):
            self.zoom(0.8)
            return
        arrows = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, 1), Qt.Key_Down: (0, -1)}
        if key in arrows and self.selected_shapes():
            ctrl, shift = bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier)
            # Settings > Shape Move Increments is the plain step; Ctrl finer, Shift coarser
            # (default 5 mm: 5 / 1 / 20 / 0.1 mm as in the reference)
            base = float(self.nudge_step) if self.nudge_step and self.nudge_step > 0 else 5.0
            k = base / 50 if (ctrl and shift) else base / 5 if ctrl else base * 4 if shift else base
            dx, dy = arrows[key]
            self.nudgeRequested.emit(dx * k, dy * k)
            return
        rot = {Qt.Key_Period: -1, Qt.Key_Comma: 1, Qt.Key_Colon: -1, Qt.Key_Semicolon: 1,
               Qt.Key_Greater: -1, Qt.Key_Less: 1}
        if key in rot and self.selected_shapes():
            ctrl = bool(mods & Qt.ControlModifier)
            shift = bool(mods & Qt.ShiftModifier) or key in (Qt.Key_Colon, Qt.Key_Semicolon, Qt.Key_Greater, Qt.Key_Less)
            deg = 1.5 if (ctrl and shift) else 15 if ctrl else 45 if shift else 90
            self.rotateRequested.emit(rot[key] * deg)
            return
        super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key_Space and not ev.isAutoRepeat():
            self._space = False
            self._pan = None
            self.viewport().setCursor(Qt.ArrowCursor if self.tool == "select" else Qt.CrossCursor)
            return
        super().keyReleaseEvent(ev)

    # --------------------------------------------------------- line tool
    def _constrained(self, x, y):
        from .snapping import constrain_45
        last = self._poly[-1]
        dx, dy = constrain_45(x - last.x(), y - last.y())
        return last.x() + dx, last.y() + dy

    def _open_end_at(self, x, y):
        """An end node of an open path under the first click: the new line continues it."""
        r = max(1e-6, self.snap_px * self.px())
        for s in reversed(self.doc.shapes):
            if s.kind != "path" or s.params.get("locked"):
                continue
            for k, (pts, closed) in enumerate(s.polylines(0.05)):
                if closed or len(pts) < 2:
                    continue
                for at_end, p in ((True, pts[-1]), (False, pts[0])):
                    if math.hypot(p[0] - x, p[1] - y) <= r:
                        return (s, k, p, at_end)
        return None

    def line_segments(self, cur=None):
        """Nodes and curve handles of the line being drawn -> subpath in scene coordinates."""
        nodes = [(p.x(), p.y()) for p in self._poly]
        if cur is not None:
            nodes.append((cur.x(), cur.y()))
        hout = dict(self._hout)
        for i in self._smooth:
            if 0 < i < len(nodes) - 1:
                a, b = nodes[i - 1], nodes[i + 1]
                hout[i] = (nodes[i][0] + (b[0] - a[0]) / 6, nodes[i][1] + (b[1] - a[1]) / 6)
        segs = []
        for i in range(1, len(nodes)):
            a, b = nodes[i - 1], nodes[i]
            h0 = hout.get(i - 1)
            h1 = hout.get(i)
            if h0 is None and h1 is None:
                segs.append(["L", b[0], b[1]])
            else:
                c0 = h0 if h0 is not None else a
                c1 = (2 * b[0] - h1[0], 2 * b[1] - h1[1]) if h1 is not None else b
                segs.append(["C", c0[0], c0[1], c1[0], c1[1], b[0], b[1]])
        return {"start": list(nodes[0]), "segs": segs, "closed": False} if nodes else None

    def _update_line_draft(self, cur):
        if not self._poly:
            return
        sp = self.line_segments(cur)
        path = QPainterPath(QPointF(*sp["start"]))
        for sg in sp["segs"]:
            if sg[0] == "L":
                path.lineTo(sg[1], sg[2])
            else:
                path.cubicTo(sg[1], sg[2], sg[3], sg[4], sg[5], sg[6])
        for i, h in self._hout.items():                  # show the handles
            if i < len(self._poly):
                n = self._poly[i]
                path.moveTo(n)
                path.lineTo(h[0], h[1])
        if self._draft is None:
            pen = QPen(QColor("#ffffff"), 0)
            pen.setStyle(Qt.DashLine)
            self._draft = self.scene().addPath(path, pen)
        else:
            self._draft.setPath(path)

    def _finish_line(self):
        sp = self.line_segments() if self._poly else None
        ext = self._extend
        self._cancel_draft()
        self._snap_mark = None
        if not sp or not sp["segs"]:
            return
        end = sp["segs"][-1][-2:]
        if len(sp["segs"]) >= 2 and math.dist(sp["start"], end) < 1e-6:
            sp["closed"] = True
        if ext:
            self.pathExtended.emit(ext[0], ext[1], ext[3], sp)
        else:
            self.shapeCreated.emit(Shape("path", 0, params={"subpaths": [sp]}))
        self._after_draw()


class Ruler(QWidget):
    """Ruler beside the work area in the current unit; drag out of it to make a guide."""

    def __init__(self, canvas: Canvas, horizontal: bool, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.horizontal = horizontal
        # the vertical ruler is a little wider so its numbers stand upright (easier to read)
        self.setFixedHeight(20) if horizontal else self.setFixedWidth(30)
        canvas.viewChanged.connect(self.update)
        self._new = None

    def paintEvent(self, ev):
        from PySide6.QtGui import QFont
        from . import theme
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.C["ruler"]))
        p.setPen(QColor(theme.C["border"]))
        if self.horizontal:          # the ruler sits below the work area
            p.drawLine(0, 0, self.width(), 0)
        else:
            p.drawLine(self.width() - 1, 0, self.width() - 1, self.height())
        p.setPen(QColor(theme.C["ruler_text"]))
        f = QFont()
        f.setPointSizeF(7)
        p.setFont(f)
        c = self.canvas
        u = c.unit_mm
        mm_per_px = c.px()
        step_u = 1.0
        for s in (0.1, 0.5, 1, 5, 10, 25, 50, 100, 250, 500, 1000):
            if s * u / mm_per_px >= 60:
                step_u = s
                break
        from PySide6.QtCore import QPoint
        o = self.mapToGlobal(QPoint(0, 0)) - c.viewport().mapToGlobal(QPoint(0, 0))   # ruler -> viewport
        length = self.width() if self.horizontal else self.height()
        if self.horizontal:
            s0 = c.mapToScene(o.x(), 0).x()
            s1 = c.mapToScene(length + o.x(), 0).x()
        else:
            s0 = c.mapToScene(0, o.y() + length).y()
            s1 = c.mapToScene(0, o.y()).y()
        lo, hi = min(s0, s1) / u, max(s0, s1) / u
        v = math.floor(lo / step_u) * step_u
        while v <= hi:
            for k in range(10):
                vv = v + k * step_u / 10
                q = c.mapFromScene(QPointF(vv * u, 0) if self.horizontal else QPointF(0, vv * u))
                pos = (q.x() - o.x()) if self.horizontal else (q.y() - o.y())
                tick = 10 if k == 0 else 5 if k == 5 else 3
                if self.horizontal:
                    p.drawLine(int(pos), 0, int(pos), tick)
                    if k == 0:
                        p.drawText(int(pos) + 2, self.height() - 3, f"{vv:g}")
                else:
                    p.drawLine(self.width(), int(pos), self.width() - tick, int(pos))
                    if k == 0:
                        p.drawText(QRectF(1, int(pos) + 1, self.width() - 4, 12),
                                   int(Qt.AlignRight | Qt.AlignTop), f"{vv:g}")
            v += step_u
        p.end()

    def _scene(self, ev):
        g = self.mapToGlobal(ev.position().toPoint())
        return self.canvas.mapToScene(self.canvas.viewport().mapFromGlobal(g))

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        kind = "h" if self.horizontal else "v"
        pt = self._scene(ev)
        if not hasattr(self.canvas.doc, "guides"):
            self.canvas.doc.guides = []
        self.canvas.guidesAboutToChange.emit()
        self.canvas.doc.guides.append((kind, pt.y() if kind == "h" else pt.x()))
        self._new = len(self.canvas.doc.guides) - 1

    def mouseMoveEvent(self, ev):
        if self._new is None:
            return
        kind, _ = self.canvas.doc.guides[self._new]
        pt = self._scene(ev)
        self.canvas.doc.guides[self._new] = (kind, pt.y() if kind == "h" else pt.x())
        self.canvas.viewport().update()

    def mouseReleaseEvent(self, ev):
        if self._new is None:
            return
        g = self.mapToGlobal(ev.position().toPoint())
        inside = self.canvas.viewport().rect().contains(self.canvas.viewport().mapFromGlobal(g))
        if not inside:
            del self.canvas.doc.guides[self._new]
        self._new = None
        self.canvas.viewport().update()
        self.canvas.guidesChanged.emit()


class CanvasArea(QWidget):
    """Work area with rulers on the left and below."""

    def __init__(self, canvas: Canvas, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setSpacing(0)
        self.corner = QWidget()
        self.corner.setFixedSize(30, 20)
        self.hruler = Ruler(canvas, True)
        self.vruler = Ruler(canvas, False)
        # rulers left and below the work area, as in the familiar layout
        g.addWidget(self.vruler, 0, 0)
        g.addWidget(canvas, 0, 1)
        g.addWidget(self.corner, 1, 0)
        g.addWidget(self.hruler, 1, 1)
        self.corner.setStyleSheet(f"background:{theme.C['ruler']}")
        self.canvas = canvas
