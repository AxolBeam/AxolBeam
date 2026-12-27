"""Stage 12 in the window: Nesting, Material Test, Focus / Interval / Kerf test,
Variable Text, Create Bar Code, Print and Cut (also with the head camera), Center
Finder, Rotary Setup, Add Tabs, User Tools and the Material Library."""
from __future__ import annotations
from .texts import t as _txl
from PySide6.QtCore import QEvent

import copy
import math
import os
import re
import subprocess
import tempfile

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QInputDialog, QLabel, QMessageBox, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from shiboken6 import isValid

from ..core import tools12 as T
from ..core.document import Document
from ..core.matlib import MaterialLibrary, default_path as lib_default_path
from ..grbl.driver import GrblError
from .align_ui import CenterFinderDialog, PrintCutDialog  # noqa: F401 - opened here, found here by tests and scripts
from .busy import run_long, running
from .canvas_tools import _Tool
from .code_ui import BarcodeDialog, VarTextWindow, core_text
from .nest_ui import PLATE_LAYER, NestDialog
from .pattern_ui import MaterialTestDialog, TestPatternsDialog
from .rotary_ui import RotaryDialog, TaperWarpDialog
from .small_tools_ui import UserToolsDialog
from .tool_window import cfg_path as _cfg_path, load_json as _load_json  # noqa: F401
from .tool_window import save_json as _save_json


def _no_prompts_env() -> bool:
    return bool(os.environ.get("LASERWERK_NO_PROMPTS"))


def _apply_xf(m, xf):
    from ..core.nest import compose
    return compose(m, xf)


# ====================================================================== Nesting
class NestingMixin:
    def nest_dialog(self, values: dict | None = None):
        """Ctrl+Shift+N. values: preset for tests (plate, spacing, rotations, seconds)."""
        def parts_of(shapes):                                   # the plate itself (T1) is not a part
            return [s for s in shapes if not s.params.get("locked") and s.layer != PLATE_LAYER]
        if running(self):                                       # the last one is still at it, its bar can be seen
            return None
        if self._start_open() or getattr(self, "_probe_start", False):      # nor under a start that measures or asks
            self.status_state_text(_txl("start.running"))
            return None
        marked = [s for s in self.canvas.selected_shapes() if s.layer != PLATE_LAYER]
        sel = parts_of(marked or self.doc.shapes)               # nothing marked: all objects
        if not sel:
            self._warn(_txl("nest.title"), _txl("nest.locked" if marked else "nest.select"))
            return None
        if values is None:
            dlg = NestDialog(self)
            if dlg.exec() != QDialog.Accepted:
                return None
            values = {"plate": dlg.plate_rect(), "spacing": dlg.spacing.value(), "margin": dlg.margin.value(),
                      "rotations": dlg.rot.currentData(), "seconds": dlg.secs.value(), "inner": dlg.inner.isChecked()}
        if values.get("plate") is None:
            self._warn(_txl("nest.title"), _txl("nest.plate.missing"))
            return None
        ids = [s.id for s in sel]
        res = self.nest_shapes(sel, **values)
        if res is None:                                         # cancelled: nothing has changed, the selection neither
            return None
        self.canvas.select_ids(ids)                             # the parts stay selected
        return res

    def _canvas_note(self, text: str) -> None:
        from .hint import show_hint
        c = self.canvas
        show_hint(c, text, c.mapToGlobal(QPoint(max(0, c.width() // 2 - 190), c.height() // 3)))

    def arranging_refuses(self) -> bool:
        ""
        if not running(self):
            return False
        self._canvas_note(_txl("nest.blocks"))
        self.status_state_text(_txl("nest.blocks"))
        return True

    def nest_parts(self, shapes, inner=True) -> list[list]:
        """What is moved as one: each group, each single shape, with everything that lies on it."""
        from ..core.nest import FINE, lies_inside, part_outline
        parts, seen = [], set()
        for s in shapes:
            if s.id in seen:
                continue
            g = s.groups[0] if s.groups else None
            members = [x for x in shapes if g and x.groups and x.groups[0] == g] if g else [s]
            for m in members:
                seen.add(m.id)
            parts.append(members)
        if inner:
            # each one goes with the smallest part it lies on: whatever the order of the shapes, the same result
            outl = [part_outline(p, FINE) for p in parts]
            box = [self.doc.bounds(p) for p in parts]
            size = [(b[2] - b[0]) * (b[3] - b[1]) if b else 0.0 for b in box]
            order = sorted((k for k, o in enumerate(outl) if o is not None), key=lambda k: size[k])
            on: dict[int, list] = {}                            # part -> every part it lies on, the smallest first
            for n, j in reversed(list(enumerate(order))):
                under = {i for i in order[n + 1:] if size[i] > size[j] + 1e-6 and lies_inside(outl[j], outl[i])}
                # a line drawn around an opening holds nothing: what lies in there is not on the part the line is on
                on[j] = [i for i in order[n + 1:] if i in under and under.issuperset(on[i])]
            for j in order:
                if on[j]:
                    parts[on[j][0]] = parts[on[j][0]] + parts[j]        # the smaller ones came before: they are in it already
                    parts[j] = []
            parts = [p for p in parts if p]
        return parts

    def nest_shapes(self, shapes, plate, spacing=2.0, margin=0.0, rotations=4, seconds=10, inner=True):
        """(placed, missing), or None if it was cancelled or the drawing changed meanwhile: then nothing has moved."""
        from ..core.nest import nest, part_outline
        shapes = [s for s in shapes if s.bounds() is not None]  # an empty text has no place and needs none
        by_id = {s.id: s for s in shapes}
        copies = copy.deepcopy(shapes)
        engraved = {s.id for s in shapes if self.doc.layer(s.layer).mode != "line"}

        def work(task):                                         # beside the window: on the copies only
            parts = self.nest_parts(copies, inner)
            task.step(None)
            outlines = [part_outline(p) for p in parts]
            for p, o in zip(parts, outlines):
                if o is not None and any(s.id in engraved for s in p):
                    o["holes"] = []                         # engraved: the inner loop is a drawing, not an opening
            idx = [k for k, o in enumerate(outlines) if o is not None]
            return parts, outlines, idx, nest([outlines[k] for k in idx], plate, spacing, margin, rotations, False,
                                              seconds, step=task.step)
        was = self.drawing_key()
        self.status_state_text(_txl("nest.busy"))
        got = run_long(self, "nest.busy", work)
        if got is None:
            if not isValid(self):                               # the program was closed
                return None
            self.status_state_text(_txl("nest.cancelled"))
            return None
        c = self.canvas
        there = {id(s) for s in self.doc.shapes}                # undo brings other objects with the same names back
        if self.drawing_key() != was or c._drag or c._start is not None or c._poly \
                or any(id(s) not in there or s != k for s, k in zip(shapes, copies)):
            self._canvas_note(_txl("nest.changed"))
            self.status_state_text(_txl("nest.changed"))
            return None
        parts, outlines, idx, (placed, out) = got
        parts = [[by_id[s.id] for s in p] for p in parts]
        moved = {s.id for p in parts for s in p}
        others = [x for x in (s.bounds() for s in self.doc.shapes if s.id not in moved) if x is not None]
        # first work out every place, then move all in one go: if anything fails, nothing has changed
        move = {k: placed[n] for n, k in enumerate(idx) if n in placed}
        missing = [idx[n] for n in out] + [k for k, o in enumerate(outlines) if o is None]
        # what does not fit goes to free room right of plate, bed and everything that stays: left where it was it could
        # lie under the arranged parts, and beside the bed nothing of it can be burnt by accident
        x, y = max([plate[2], self.doc.width] + [o[2] for o in others]) + 10.0, plate[1]
        for k in missing:
            b = self.doc.bounds(parts[k])
            move[k] = (1, 0, 0, 1, x - b[0], y - b[1])
            x += b[2] - b[0] + max(spacing, 2.0)
        new = [(s, _apply_xf(m, tuple(s.xform))) for k, m in move.items() for s in parts[k]]
        self.snapshot("Arrange All Objects")
        for s, xf in new:
            s.xform = xf
        self.canvas.rebuild()
        self.layers.refresh()
        placed_b = [self.doc.bounds(parts[idx[n]]) for n in placed]
        others = [x for x in (s.bounds() for s in self.doc.shapes if s.id not in moved and s.layer < PLATE_LAYER) if x]
        under = any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for a in others for b in placed_b)
        msg = _txl("nest.done", n=len(placed), all=len(parts))
        if missing:
            msg += " " + _txl("nest.left", n=len(missing))
        if under:
            msg += " " + _txl("nest.others")
        if missing or under:
            self._canvas_note(msg)
        self.status_state_text(msg)
        return placed, missing


# ====================================================================== tests
class TestsMixin:
    def material_test(self):
        MaterialTestDialog(self).exec()

    def test_patterns(self, page="focus"):
        TestPatternsDialog(self, page).exec()

    def run_test_doc(self, doc: Document, what: str, title: str):
        """Preview, frame, start or save a separate test document through the normal path."""
        doc.width, doc.height = self.doc.width, self.doc.height
        doc.thickness = self.doc.thickness
        if what == "insert":
            # only free layers (no shapes, never set up), never overwrite a layer in use
            # never set up first, then layers that exist but carry no shape (their values are
            # replaced; Undo brings them back)
            used = {sh.layer for sh in self.doc.shapes}
            fresh = [i for i in range(30) if i not in used and i not in self.doc.layers]
            idle = [i for i in range(30) if i not in used and i in self.doc.layers]
            free = fresh + idle
            needed = sorted({sh.layer for sh in doc.shapes})
            if len(needed) > len(free):
                self._warn(title, f"Das Muster braucht {len(needed)} eigene Ebenen. Von den 30 Ebenen tragen "
                                  f"{len([i for i in used if i < 30])} schon Formen, es bleiben {len(free)}. Weniger Felder wählen "
                                  "oder den Test direkt starten (dann braucht er keine Ebenen im Dokument).")
                return
            self.snapshot(title)           # one step: layers and shapes together
            remap = {}
            for old, idx in zip(needed, free):
                nl = copy.deepcopy(doc.layers[old])
                nl.index = idx
                self.doc.layers[idx] = nl
                remap[old] = idx
            shapes = []
            for sh in doc.shapes:
                s2 = copy.deepcopy(sh)
                s2.layer = remap[sh.layer]
                shapes.append(s2)
                self.doc.add(s2)
                self.canvas._add_item(s2)
            self.canvas.select_ids([sh.id for sh in shapes])
            self.layers.refresh()
            return
        if what == "frame":
            self._doc_override = doc
            try:
                # Frame shows what Start burns: a pattern that Start refuses is not framed either
                from ..core.gcode import OutOfBounds, generate
                opts = self._options()
                opts.ignore_out_of_bounds = False
                try:
                    generate(self._job_doc(), opts)
                except OutOfBounds as e:
                    self._warn(title, f"Das Muster liegt nicht ganz im Arbeitsbereich, kein Rahmen: {e}")
                    return
                except Exception:  # noqa: BLE001 - other problems are reported by frame() itself
                    pass
                self.frame(dark=getattr(doc, "placed", False))
            finally:
                self._doc_override = None
            return
        self._doc_override = doc
        try:
            if what == "preview":
                self.preview()
            elif what == "save":
                self.save_gcode()
            elif what == "start":
                self.start_job()
            elif what == "generate":
                return self._generate()
        finally:
            self._doc_override = None


# ====================================================================== variable text, bar codes
class TextCodesMixin:
    def var_text_window(self):
        w = getattr(self, "_vt_win", None)
        if w is None:
            w = self._vt_win = VarTextWindow(self)
        w.load_from(self.vartext)
        sel = [s for s in self.canvas.selected_shapes() if s.kind == "text" and s.params.get("variable")]
        if len(sel) == 1:
            w.load_text(sel[0])
        w.show()
        w.raise_()

    def render_vartext(self, params: dict, layer: int) -> str:
        dev = getattr(self, "device", None)
        return T.render_variable(params, self.vartext, self.doc, layer, laser_name=getattr(dev, "name", "") or "",
                                 lang=getattr(self, "language", "de"))

    def make_variable_text(self, fmt: str, mode: str = "laserwerk") -> int:
        """Selected texts become variable in this mode (expression fmt; empty = the text itself).
        mode 'normal' turns them back into plain text with the expression as text."""
        n = 0
        sel = [s for s in self.canvas.selected_shapes() if s.kind == "text" and not s.params.get("locked")]
        if sel:
            self.snapshot("Variable Text")
        for s in sel:
            set_var_mode(s, mode, fmt)
            n += 1
        self.refresh_vartext()
        self.canvas.refresh_shapes(sel)       # one selection change (A-01)
        return n

    def refresh_vartext(self):
        """Show the current value of every variable text on the canvas."""
        changed = False
        for s in self.doc.shapes:
            if s.kind == "text" and s.params.get("variable"):
                txt = self.render_vartext(s.params, s.layer)
                if txt != s.params.get("text"):
                    s.params["text"] = txt
                    changed = True
                    self.canvas.refresh_shape(s) if hasattr(self.canvas, "refresh_shape") else None
        return changed

    def _vartext_changed(self):
        w = getattr(self, "_vt_win", None)
        if w is not None:
            w.load_from(self.vartext)
        p = getattr(self, "vartext_panel", None)
        if p is not None:
            p.refresh()
        self.refresh_vartext()

    def advance_vartext(self, direction: int = 1):
        """Next (1) / Previous (-1) by Advance By, wrapping between Start and End."""
        self.vartext.advance(direction)
        self._vartext_changed()

    def reset_vartext(self):
        self.vartext.reset()
        self._vartext_changed()

    def bake_vartext(self, only_selected: bool = False) -> int:
        """Bake: the expressions become the plain text they give now (one undo step)."""
        pool = self.canvas.selected_shapes() if only_selected else self.doc.shapes
        todo = [s for s in pool if s.kind == "text" and s.params.get("variable")]
        if not todo:
            return 0
        self.snapshot("Bake Variable Text")
        for s in todo:
            s.params["text"] = self.render_vartext(s.params, s.layer)
            s.params["variable"] = False
            s.params.pop("format", None)
            s.params["var_mode"] = "normal"
            self.canvas.refresh_shape(s)
        return len(todo)

    def _has_vartext(self, doc=None) -> bool:
        doc = doc or self.doc
        return any(s.kind == "text" and s.params.get("variable") for s in doc.shapes)

    def _vartext_after_output(self):
        ""
        if self.vartext.auto_advance and self._has_vartext():
            self.advance_vartext(1)

    def _sync_vartext_to_doc(self):
        """The counter state goes into the project (.lwk) when it has variable texts."""
        self.doc.vartext = self.vartext.state() if self._has_vartext() else {}

    def _vartext_from_doc(self, d):
        st = getattr(d, "vartext", None)
        if st:
            self.vartext.load_state(st)
            self._vartext_changed()

    def barcode_dialog(self, kind=None, data=None, size=None, quiet=None):
        sel = [s for s in self.canvas.selected_shapes() if s.params.get("barcode")]
        edit = sel[0] if (kind is None and len(sel) == 1) else None
        if kind is None:
            b = edit.params["barcode"] if edit else {}
            dlg = BarcodeDialog(self, b.get("kind"), b.get("data"), b.get("size"), b.get("quiet"))
            if dlg.exec() != QDialog.Accepted:
                return None
            kind, data, size = dlg.kind.currentData(), dlg.data.text(), dlg.size.value()
        quiet = 2 if quiet is None else int(quiet)
        layer = edit.layer if edit else self.current_layer
        try:
            cx, cy = (self.doc.width / 2, self.doc.height / 2)
            if edit:
                bb = edit.bounds()
                cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
            s = T.barcode_shape(kind, data, size, cx, cy, layer, quiet=quiet)
        except Exception as e:      # wrong content for the code (EAN digits, Code 39 letters ...)
            self._warn(_txl("barcode.title"), core_text(str(e)))
            return None
        notes = s.params["barcode"].get("notes") or []
        if edit:
            self._replace("Bar Code ändern", [edit], [s])
        else:
            self.add_shapes([s])
        l = self.doc.layer(layer)
        if l.mode != "fill":
            notes = notes + [_txl("barcode.fill")]
        if notes:
            self.console.write(_txl("barcode.title") + ": " + " ".join(notes), "error")
            self.status_state.setText(notes[0])
        return s


def set_var_mode(s, mode: str, fmt: str | None = None):
    ""
    p = s.params
    if mode == "normal" or mode not in T.VAR_MODES:
        if p.get("variable"):
            p["text"] = p.get("format", p.get("text", ""))
        p["variable"] = False
        p["var_mode"] = "normal"
        p.pop("format", None)
        return
    expr = fmt if fmt else (p.get("format") if p.get("variable") else p.get("text", ""))
    p["variable"] = True
    p["var_mode"] = mode
    p["format"] = expr or ""


# ====================================================================== rotary
def rotary_scale(r: dict) -> float:
    """Factor for Y on the rotary: rotary axis units (mm per rotation or degrees on A) per mm
    on the object's surface."""
    return T.rotary_factor(r)


class AlignMixin:
    def print_cut_dialog(self):
        w = getattr(self, "_pc_win", None)
        try:
            if w is not None and w.isVisible():     # one window: two would set the same marks
                w.raise_()
                return
        except RuntimeError:
            pass
        w = self._pc_win = PrintCutDialog(self)
        w.setAttribute(Qt.WA_DeleteOnClose)
        w.show()

    def print_cut_current(self) -> bool:
        """Whether the marks belong to the drawing as it is now (noted with the first mark): a mark measured before
        an edit says nothing about the drawing after it."""
        return self.print_cut.get("drawing") == self.drawing_key()

    def print_cut_align(self, scale: bool = False):
        pc = self.print_cut
        if not all(pc.get(k) for k in ("doc_a", "doc_b", "real_a", "real_b")):
            raise ValueError("Es fehlen Marken: zwei im Dokument und zwei echte.")
        if not self.print_cut_current():            # the one place both windows go through
            raise ValueError(_txl("printcut.changed"))
        pc["xform"] = T.align_two_points(pc["doc_a"], pc["doc_b"], pc["real_a"], pc["real_b"], scale)
        pc.pop("unaligned", None)
        self.status_state_text("Print and Cut: Ausgabe ausgerichtet")
        for card in self._print_cut_cards():
            card.aligned()
        return pc["xform"]

    def alignment_gone(self, text: str) -> None:
        """Tells the camera card that an alignment it may have on show is no longer there."""
        for card in self._print_cut_cards():
            card.alignment_gone(text)

    def _print_cut_cards(self) -> list:
        from .ui14 import CameraPrintCutPanel
        return self.findChildren(CameraPrintCutPanel)

    def unaligned_note(self) -> str:
        """For the window before the start: a camera search took the alignment of this drawing back and none followed. Only
        where it would have counted: a job from absolute coordinates, no test pattern."""
        gone = self.print_cut.get("unaligned") and not self.print_cut.get("xform")
        return _txl("printcut.start.unaligned") if gone and getattr(self, "_doc_override", None) is None \
            and self.laser.start_from.currentData() == "absolute" else ""

    def search_blocks(self, d=None) -> str:
        """While the camera search drives or the head camera scans, nothing else starts on that connection: no move,
        no job, no photo, no beam. The one question for all of them, in the window and not in the driver; "" = free.
        STOP and laser-off never ask here."""
        if getattr(self, "_pc_searching", False) and (d is None or d is getattr(self, "_pc_drv", None)):
            return _txl("printcut.camera.blocks")
        panel = getattr(self, "camera_panel", None)
        if panel is not None and panel.scanning(d):
            return _txl("camera.scan.blocks")
        lens = getattr(self, "_headlens_drv", None)     # the row of the head-camera lens (head_lens_ui)
        if lens is not None and (d is None or d is lens):
            return _txl("headlens.blocks")
        return ""

    def _search_refuses(self, d) -> bool:
        """search_blocks() for a start: said in the status line only, a warning window would cover STOP."""
        if self.arranging_refuses():
            return True
        why = self.search_blocks(d)
        if why:
            self.console.write(why, "error")
            self.status_state.setText(why)
        return bool(why)

    def _head_work(self, d) -> bool:
        """Whether some work with this laser is on its way: an order, a camera work, a row of drives or frames. It may
        stand still for a moment between two steps, so "Idle" alone says nothing."""
        from .camera_panel import _Runner
        return (any(o[0] is d for o in list(self._bg_orders))
                or any(job["drv"] is d for r in list(_Runner.ALL) for job in list(r.jobs))
                or bool(getattr(self, "_frame_loop", False)) or bool(getattr(self, "_marks_searching", None))
                or bool(getattr(self, "_marks_thread", False)) or getattr(self, "_marks_checking", None) is not None
                or getattr(self, "_marks_phase", None) is not None or bool(getattr(self, "_firing", False))
                or bool(getattr(self, "_beam_open", False)) or bool(getattr(self, "_pulse_running", False)))

    def _search_waits(self, d) -> str:
        """Check again after the question. A timer may just have posted a macro to the window."""
        from PySide6.QtCore import QCoreApplication, QEvent
        if self.aux.busy():                     # never skip the posted macro and then return "free"
            return _txl("printcut.camera.rules")
        if getattr(d, "busy", False):
            return _txl("printcut.camera.job")
        QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall.value)
        if self.aux.busy():
            return _txl("printcut.camera.rules")
        if getattr(d, "busy", False):
            return _txl("printcut.camera.job")
        return _txl("printcut.camera.waits") if self._head_work(d) else ""

    def camera_print_cut(self, done) -> str:
        """Camera Print & Cut: the head camera looks at the expected place of each document mark and the cross found
        nearest the picture centre becomes the real mark. The drive runs beside the window (STOP stays usable):
        "" comes back once it has started, then done(message, ok). Otherwise the reason why nothing started.
        There is one search at a time, whichever window asked (panel, assistant)."""
        if getattr(self, "_pc_searching", False):
            return _txl("printcut.camera.running")
        d = self._drv()                             # what counts is the moment of the click, before any question:
        stops, link = getattr(d, "stop_count", 0), getattr(d, "reconnects", 0)     # a STOP after it ends the search
        pc, drawing = self.print_cut, self.drawing_key()
        if not (pc.get("doc_a") and pc.get("doc_b")):
            return _txl("printcut.camera.nodoc")
        if not self.print_cut_current():
            return _txl("printcut.changed")
        docs = tuple(pc["doc_a"]), tuple(pc["doc_b"])
        why = self.camera_panel.ask_head_orient()
        if why:
            return why
        c, cal = self.camera_panel._head()
        if not cal:
            return _txl("printcut.camera.nocal")
        c = copy.deepcopy(c)                        # its settings as they are now, like cal, to the last picture
        if not d:
            return _txl("printcut.camera.noconn")
        if getattr(d, "remote", False):



            return _txl("printcut.camera.usb_only")
        why = self._search_waits(d)
        if why:
            return why

        def drawn():
            """Still the drawing of the click: same file, page and state, same marks."""
            return self.drawing_key() == drawing and (pc.get("doc_a"), pc.get("doc_b")) == docs

        def same():
            """No STOP since the click, and still the same connection."""
            return (getattr(d, "stop_count", 0) == stops and self._drv() is d and getattr(d, "connected", True)
                    and getattr(d, "link_ok", True) and getattr(d, "reconnects", 0) == link)

        from .head_pad import position_problem
        why = position_problem(d)                   # the panel starts this without the arrows and their lock
        if not same():
            return _txl("printcut.camera.stopped")
        if not drawn():
            return _txl("printcut.camera.changed")
        if why:
            return why


        what = _txl("printcut.camera.what")
        if any(pc.get(k) for k in ("real_a", "real_b", "xform")):
            what += "\n" + _txl("printcut.camera.replaces")
        if not self._confirm_real(what, beam=False):
            return _txl("printcut.camera.cancelled")
        feed = self.jog_speed()
        if getattr(self, "_pc_searching", False) or self._drv() is not d:      # while the question stood open
            return _txl("printcut.camera.running" if getattr(self, "_pc_searching", False) else "printcut.camera.noconn")
        why = position_problem(d)
        if not same():
            return _txl("printcut.camera.stopped")
        if not drawn():
            return _txl("printcut.camera.changed")
        if why:
            return why
        why = self._search_waits(d)                      # begun while the question stood open
        if why:
            return why
        # places of an earlier search or by hand, and the alignment made of them: when this search fails, none counts
        aligned = [pc.pop(k, None) for k in ("real_a", "real_b", "xform")][2] is not None
        if aligned:
            pc["unaligned"] = True                  # said before the start, until it is aligned or reset again
            self.status_state_text(_txl("printcut.camera.unaligned"))
            self.alignment_gone(_txl("printcut.camera.unaligned"))
        last = []                                   # where the head stood at the last photo

        def valid():
            """No STOP, no other or lost connection, no job, the same drawing, position still confirmed: only then it
            drives, and only then the pictures count."""
            return same() and drawn() and (getattr(d, "homed", False) or getattr(d, "manual_zero", False)) and not getattr(d, "busy", False)

        def take(res):
            msg, found = res
            if same() and not drawn():
                return _txl("printcut.camera.changed"), False
            if found and not valid():
                msg, found = _txl("printcut.camera.stopped"), None
            if found and not self._stands_at(d.status, last[-1]):          # moved between the photo and now
                msg, found = _txl("printcut.camera.moved"), None
            if found:
                pc["real_a"], pc["real_b"] = found
            return msg, bool(found)

        def ended(res, err):
            self._pc_searching = False
            msg, ok = (str(err), False) if err else take(res)
            answer = f"{msg} {_txl('printcut.camera.unaligned')}" if aligned else msg, ok
            win.finish()
            done(*answer)

        from .camera_panel import _Runner
        if getattr(self, "_pc_runner", None) is None:
            self._pc_runner = _Runner(self)
        from .align_ui import CameraSearchDialog
        win = CameraSearchDialog(self)              # nothing else can be clicked meanwhile, STOP is in it
        self._pc_searching, self._pc_drv = True, d
        try:                                        # the work belongs to this click: nothing goes out after a STOP
            win.show()
            self._pc_runner.run(lambda: self._camera_print_cut_steps(d, docs, feed, c, cal, valid, last), ended)
        except BaseException:
            self._pc_searching = False
            win.finish()
            raise
        return ""

    @staticmethod
    def _stands_at(st, at) -> bool:
        """The head stands still, and at this place (machine mm)."""
        return (st.state or "").startswith("Idle") and st.mpos is not None \
            and all(abs(float(st.mpos[i]) - float(at[i])) <= 0.05 for i in (0, 1))

    def _camera_print_cut_steps(self, d, docs, feed, c, cal, valid, last):
        """(message, the two places found or None). Runs beside the window: touches no widget. valid() is asked
        before every drive and after every picture; a STOP or a new connection ends the search without a result, and so
        does a head that no longer stands where the search itself put it."""
        from .camera_panel import frame_from_feed, head_measure_picture
        from ..camera.detect import cross_candidates
        found = []
        try:
            st = d.query_status()                                   # asked now, not the last report
            still, z0 = (st.state or "").startswith("Idle"), st.mpos[2] if st.mpos is not None else None
        except GrblError as e:
            return str(e), None
        if not still:
            return _txl("printcut.camera.moving" if valid() else "printcut.camera.stopped"), None
        for n, (x, y) in enumerate(docs, 1):
            try:
                own = not last or self._stands_at(d.query_status(), last[-1])
            except GrblError as e:
                return str(e), None
            if not valid():
                return _txl("printcut.camera.stopped"), None
            if not own:                                 # somebody else drives: no order on top of it
                return _txl("printcut.camera.moved"), None
            hx, hy = x - cal.offset[0], y - cal.offset[1]
            if not (0 <= hx <= self.doc.width and 0 <= hy <= self.doc.height):
                return _txl("printcut.camera.outside", n=n), None
            at = self._to_machine((hx, hy))
            last.append(at)
            try:
                d.jog_to(*at, feed)
                there = self._stands_at(d.wait_idle(), at)
                if not valid():                         # stopped on the way: the picture would show another place
                    return _txl("printcut.camera.stopped"), None
                if there:


                    img = head_measure_picture(c, frame_from_feed(c.source, max(2, int(c.settings.get("warmup", 3)))))
                    st = d.query_status()
                    # still there after the picture, at the height of the first one (else the scale is another)
                    there = self._stands_at(st, at) and z0 is not None and abs(st.mpos[2] - z0) <= 0.05
            except GrblError as e:
                return (str(e) if valid() else _txl("printcut.camera.stopped")), None
            if not valid():                             # stopped while the picture was taken
                return _txl("printcut.camera.stopped"), None
            if not there:                               # pushed by hand, or driven by another program
                return _txl("printcut.camera.moved"), None
            cands = cross_candidates(img)
            if not cands:
                return _txl("printcut.camera.notfound", n=n), None
            h, w = img.shape[:2]
            best = min(cands, key=lambda q: (q[0] - w / 2) ** 2 + (q[1] - h / 2) ** 2)
            pos = self._to_ws((float(st.mpos[0]), float(st.mpos[1])))     # of this report: the next may have none
            wpt = cal.pixel_to_world(pos, (best[0], best[1]))
            found.append((float(wpt[0]), float(wpt[1])))
        return _txl("printcut.camera.found"), found

    def center_finder(self):
        w = getattr(self, "_cf_win", None)
        if w is None:
            w = self._cf_win = CenterFinderDialog(self)
        w.show()
        w.raise_()

    def rotary_setup(self):
        RotaryDialog(self).exec()

    def taper_warp(self, side=None, top_d=None, length=None, bottom_d=None) -> int:
        """Warp the selection (or everything) for a tapered object; one undo step."""
        if side is None:
            dlg = TaperWarpDialog(self)
            if dlg.exec() != QDialog.Accepted:
                return 0
            side, top_d, length, bottom_d = (dlg.side.currentData(), dlg.top_d.value(), dlg.length.value(),
                                             dlg.bot_d.value())
        self._taper_last = {"side": side, "top_d": top_d, "length": length, "bottom_d": bottom_d}
        pool = self.canvas.selected_shapes() or list(self.doc.shapes)
        try:
            pairs, notes = T.taper_warp_shapes(pool, top_d, bottom_d, length, side)
        except ValueError as e:
            self._warn("Taper Warp", str(e))
            return 0
        if not pairs:
            self.status_state.setText(_txl("taper.nothing"))
            return 0
        self._replace("Taper Warp", [o for o, _ in pairs], [n for _, n in pairs])
        if notes:
            self.console.write("Taper Warp: " + "; ".join(notes), "error")
            self.status_state.setText("Taper Warp: " + notes[0])
        return len(pairs)

    def _rotary_out(self, lines: list[str]) -> list[str]:
        """G-code as it goes to the machine: on a rotary at the A axis, Y words become A."""
        r = getattr(self, "rotary", {}) or {}
        if r.get("enabled") and r.get("axis") == "A":
            return T.rotary_a_lines(lines)
        return lines

    def _rotary_has_a(self, d) -> bool | None:
        """Does the controller have an A axis? True/False when it tells, None when unknown.
        Sources (public GRBL/grblHAL interface): the number of values in MPos/WPos of the status
        report (GRBL lists every axis it drives), [AXS:n:XYZA] from $I (grblHAL), $103 (A steps)."""
        st = getattr(d, "status", None)
        if st is not None and st.mpos is None and st.wpos is None and not getattr(d, "busy", False):
            try:
                st = d.query_status(0.5)
            except Exception:  # noqa: BLE001
                pass
        for v in ((st.mpos, st.wpos) if st is not None else ()):
            if v is not None:
                if len(v) >= 4:
                    return True
                break
        try:
            info = d.command("$I", timeout=2.0)
        except Exception:  # noqa: BLE001
            info = []
        for r in info or []:
            m = re.search(r"\[AXS:\d+:([A-Z]+)", getattr(r, "raw", "") or "")
            if m:
                return "A" in m.group(1)
        if st is not None and (st.mpos is not None or st.wpos is not None):
            return False                         # three values in the status report: X Y Z only
        try:
            sets = d.settings()
        except Exception:  # noqa: BLE001
            sets = {}
        if sets:
            return 103 in sets
        return None

    def _rotary_a_blocks(self, d, what: str) -> bool:
        """Rotary on A: refuse Start/Frame on a controller that reports no A axis (GRBL 1.1
        would answer every move with error:20 while laser lines still go through)."""
        r = getattr(self, "rotary", {}) or {}
        if not (r.get("enabled") and r.get("axis") == "A"):
            return False
        has = self._rotary_has_a(d)
        if has is False:
            self._warn(what, "Rotary auf Achse A: Die Steuerung meldet keine A-Achse (Statusbericht/$I). "
                             "Der Auftrag würde mit error:20 abbrechen. Rotary Setup auf Achse Y stellen "
                             "(Rotary am Y-Anschluss) oder eine Steuerung mit A-Achse verwenden.")
            return True
        if has is None:
            self.console.write(f"{what}: Ob die Steuerung eine A-Achse hat, ließ sich nicht feststellen; "
                               "beim ersten Fehler wird abgebrochen.", "error")
        return False

    def _job_doc(self) -> Document:
        """The document as it goes out: test document, variable text filled in,
        Print and Cut alignment and rotary scale applied (a copy, never the original)."""
        doc = getattr(self, "_doc_override", None) or self.doc
        # a pattern put in its place with the arrows lies on the bed, not on the aligned work piece
        xf = None if getattr(doc, "placed", False) else self.print_cut.get("xform")
        rs = rotary_scale(self.rotary)
        has_var = any(s.kind == "text" and s.params.get("variable") for s in doc.shapes)
        if not xf and abs(rs - 1.0) < 1e-12 and not has_var:
            return doc
        out = T.resolve_vartext(doc, self.vartext, laser_name=getattr(self.device, "name", "") or "",
                                lang=getattr(self, "language", "de")) if has_var else copy.deepcopy(doc)
        m = (1, 0, 0, 1, 0, 0)
        if xf:
            m = xf
        if abs(rs - 1.0) > 1e-12:
            m = _apply_xf((1, 0, 0, rs, 0, 0), m)
        if m != (1, 0, 0, 1, 0, 0):
            for s in out.shapes:
                s.xform = _apply_xf(m, tuple(s.xform))
        if abs(rs - 1.0) > 1e-12:
            out.layers = copy.deepcopy(out.layers)   # never change the layers of the open document
            # fill lines step across the scan direction: on the object the spacing must stay as set
            for l in out.layers.values():
                a = math.radians(getattr(l, "angle", 0.0))
                step_y = abs(math.cos(a))            # share of the step that goes along Y (rotary axis)
                l.interval = l.interval * math.hypot(step_y * rs, math.sin(a))
        return out


# ====================================================================== Add Tabs
class TabTool(_Tool):
    """Ctrl+Tab: click on an outline adds a tab (red dot); drag moves it along;
    double-click or Shift+click removes it."""

    def enter(self):
        self.status("Add Tabs: auf eine Kontur klicken = Brücke, ziehen = verschieben, "
                    "Doppelklick oder Shift+Klick = entfernen")
        self.drag = None
        self.c.viewport().update()

    def leave(self):
        self.c.viewport().update()

    def _local(self, s, x, y):
        a, b, c, d, e, f = s.xform
        det = a * d - b * c or 1e-12
        x, y = x - e, y - f
        return [(d * x - c * y) / det, (-b * x + a * y) / det]

    def _world(self, s, q):
        a, b, c, d, e, f = s.xform
        return a * q[0] + c * q[1] + e, b * q[0] + d * q[1] + f

    def _hit_tab(self, pt):
        r = self.tol()
        for s in self.win.doc.shapes:
            for k, q in enumerate(s.params.get("tabs") or []):
                x, y = self._world(s, q)
                if math.hypot(x - pt.x(), y - pt.y()) <= r:
                    return s, k
        return None

    def press(self, pt, mods, button):
        if button != Qt.LeftButton:
            return
        h = self._hit_tab(pt)
        if h is not None:
            s, k = h
            if self.locked(s):
                return
            if mods & Qt.ShiftModifier:
                self.win.snapshot("Remove Tab")
                del s.params["tabs"][k]
                self.c.viewport().update()
                return
            self.win.snapshot("Move Tab")
            self.drag = (s, k)
            return
        hs = self.hit_segment(pt)
        if hs is None:
            return
        s, i, j, d, t, q = hs
        if self.locked(s):
            return
        lay = self.win.doc.layer(s.layer)
        if lay.mode not in ("line",):
            self.status(f"Brücken gibt es nur auf Line-Ebenen (Ebene {s.layer} ist {lay.mode})")
            return
        self.win.snapshot("Add Tab")
        s.params.setdefault("tabs", []).append(self._local(s, q[0], q[1]))
        if not lay.tabs:
            lay.tabs = True
            # but only the hand-placed tabs: the other shapes of the layer get no automatic
            # bridges they never had; "Tab Generation" switches to automatic ones
            lay.tab_manual = True
            self.win.layers.refresh()
            self.status("Tabs für Ebene eingeschaltet, nur die von Hand gesetzten Brücken")
        self.c.viewport().update()

    def double(self, pt, mods):
        h = self._hit_tab(pt)
        if h is not None:
            s, k = h
            if self.locked(s):
                return
            self.win.snapshot("Remove Tab")
            tabs = s.params.get("tabs") or []
            if k < len(tabs):
                del tabs[k]
            self.c.viewport().update()

    def move(self, pt, mods, buttons):
        if self.drag is None or not (buttons & Qt.LeftButton):
            return
        s, k = self.drag
        hs = self.hit_segment(pt, [s])
        if hs is None:
            return
        q = hs[5]
        s.params["tabs"][k] = self._local(s, q[0], q[1])
        self.c.viewport().update()

    def release(self, pt, mods):
        self.drag = None

    def paint(self, p):
        p.save()
        p.resetTransform()
        p.setPen(QPen(QColor("#ffffff"), 1))
        p.setBrush(QColor("#e02020"))
        for s in self.win.doc.shapes:
            for q in s.params.get("tabs") or []:
                v = self.vp(*self._world(s, q))
                p.drawEllipse(QPointF(v), 4.5, 4.5)
        p.restore()


# ====================================================================== User tools
class UserToolsMixin:
    def manage_user_tools(self):
        UserToolsDialog(self).exec()

    def rebuild_user_tools_menu(self):
        m = getattr(self, "user_tools_menu", None)
        if m is None:
            return
        m.clear()
        m.addAction(self._act("Manage User Tools...", self.manage_user_tools))
        if self.user_tools:
            m.addSeparator()
        for t in self.user_tools:
            m.addAction(self._act(t["name"], lambda _=False, t=t: self.run_user_tool(t)))

    def run_user_tool(self, tool: dict, timeout: float = 300.0):
        tmp = tempfile.mkdtemp(prefix="lw_tool_")
        try:
            return self._run_user_tool(tool, timeout, tmp)
        finally:                   # the work folder never stays behind
            import shutil
            if os.path.basename(tmp).startswith("lw_tool_") and \
                    os.path.normcase(os.path.dirname(os.path.abspath(tmp))) == os.path.normcase(tempfile.gettempdir()):
                shutil.rmtree(tmp, ignore_errors=True)

    def _run_user_tool(self, tool: dict, timeout: float, tmp: str):
        from ..core.export import save_svg
        p_in = os.path.join(tmp, "auswahl.svg")
        p_out = os.path.join(tmp, "ergebnis.svg")
        sel = self.canvas.selected_shapes()
        d = Document(self.doc.width, self.doc.height)
        d.layers = copy.deepcopy(self.doc.layers)
        for s in sel:
            d.shapes.append(copy.deepcopy(s))
        try:
            save_svg(d, p_in)
        except Exception:
            open(p_in, "w").close()
        cmd = tool["command"]
        uses_out = "{out}" in cmd
        cmd = cmd.replace("{in}", f'"{p_in}"').replace("{out}", f'"{p_out}"')
        code, out_text = run_tool_process(cmd, tmp, timeout)
        if code is None:
            self._warn(tool["name"], f"Das Werkzeug hat länger als {timeout:g} s gebraucht und wurde beendet.")
            return None
        if code != 0:
            self._warn(tool["name"], f"Fehler (Code {code}):\n{out_text[-1500:]}")
            return None
        outs = [p_out] if uses_out else []
        if not uses_out:
            # one file per result: a generator that writes the same plate as SVG and DXF gives it once
            pref = (".svg", ".lwk", ".lbrn2", ".lbrn", ".dxf")
            best = {}
            for f in os.listdir(tmp):
                stem, ext = os.path.splitext(f)
                if f == "auswahl.svg" or ext.lower() not in pref:
                    continue
                if stem not in best or pref.index(ext.lower()) < pref.index(os.path.splitext(best[stem])[1].lower()):
                    best[stem] = f
            outs = [os.path.join(tmp, best[k]) for k in sorted(best)]
        outs = [p for p in outs if os.path.exists(p)]
        if not outs:
            self.status_state_text(f"{tool['name']}: fertig, keine Formen zurück")
            return []
        n0 = len(self.doc.shapes)
        for p in outs:
            self.import_path(p, ask_project=False)
        new = self.doc.shapes[n0:]
        if not new:
            if hasattr(self, "drop_noop_step"):          # no empty undo step for a run without result
                self.drop_noop_step()
            self.status_state_text(f"{tool['name']}: fertig, keine Formen zurück")
        else:
            self.status_state_text(f"{tool['name']}: fertig, {len(new)} Form(en) übernommen")
        return new


def run_tool_process(cmd: str, cwd: str, timeout: float):
    """Run a user tool; the window stays responsive. After `timeout` seconds the whole
    process tree is ended (not only the shell). Returns (exit code or None on timeout, output)."""
    import time as _time
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    log_path = os.path.join(cwd, "_ausgabe.txt")          # a file, so a chatty tool never blocks on a full pipe
    log = open(log_path, "w", encoding="utf-8", errors="replace")
    pr = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                          creationflags=flags, start_new_session=os.name != "nt")
    end = _time.monotonic() + timeout
    app = QApplication.instance()
    while pr.poll() is None:
        if _time.monotonic() > end:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pr.pid)], capture_output=True)
            else:
                import signal
                os.killpg(pr.pid, signal.SIGKILL)
            pr.wait(10)
            log.close()
            return None, ""
        if app is not None:
            app.processEvents()
        _time.sleep(0.05)
    log.close()
    with open(log_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    os.remove(log_path)
    return pr.returncode, text


# ====================================================================== Material Library
class _FlowBox(QWidget):
    """A row of buttons that wraps; it always asks for the height all its lines need, so no line is cut off."""

    def __init__(self):
        super().__init__()
        from .glas_cards import FlowLayout
        self.flow = FlowLayout(self)

    def add(self, w):
        self.flow.addWidget(w)

    def _fit(self):
        h = self.flow.heightForWidth(max(self.width(), 1)) + 2
        if h != self.minimumHeight():
            self.setFixedHeight(h)

    def event(self, ev):
        # a button got a longer text (language switch): the rows are counted again, else the last one is cut off
        if ev.type() == QEvent.LayoutRequest:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._refit)
        return super().event(ev)

    def _refit(self):
        try:
            self._fit()
        except RuntimeError:
            pass

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._fit()


class _TallPage(QWidget):
    ""

    def _fit(self):
        lay = self.layout()
        if lay is None:
            return
        h = lay.totalMinimumHeightForWidth(max(self.width(), 1))
        if h != self.minimumHeight():
            self.setMinimumHeight(h)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()

    def event(self, ev):
        if ev.type() == QEvent.LayoutRequest:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._refit)
        return super().event(ev)

    def _refit(self):
        try:
            self._fit()
        except RuntimeError:
            pass


class MaterialLibraryPanel(QWidget):
    def sizeHint(self):
        # The scroll area's minimum only includes its frame. Allow both rows
        # of actions to fit on first show, while still allowing narrow docks.
        from PySide6.QtCore import QSize
        return super().sizeHint().expandedTo(QSize(280, 240))

    def _header(self):
        from .texts import t
        self.tree.setHeaderLabels([t("library.col." + k) for k in ("material", "desc", "mode", "speed", "power", "passes")])
        self.tree.setProperty("tx_key", "library.col")

    def __init__(self, win):
        super().__init__()
        self.win = win
        from PySide6.QtWidgets import QFrame, QScrollArea
        from . import texts
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea()
        area.setFrameShape(QFrame.NoFrame)
        area.setWidgetResizable(True)
        inner = _TallPage()
        area.setWidget(inner)
        outer.addWidget(area)
        v = QVBoxLayout(inner)
        v.setContentsMargins(5, 4, 5, 4)
        self.title = QLabel()
        v.addWidget(self.title)
        box = _FlowBox()
        # what is rarely needed sits behind two menu buttons, else the card is all buttons and no list
        self.b_file = self._menu_button("file", (
            ("open", self.load), ("new", self.new), ("save", self.save), ("save_as", self.save_as),
            ("clb", self.import_clb), ("cut_table", self.add_cut_table)))
        box.add(self.b_file)
        self.b_reference = texts.bind(QPushButton(), "reference.library")
        self.b_reference.setAutoDefault(False)
        self.b_reference.clicked.connect(self._reference)
        box.add(self.b_reference)
        v.addWidget(box)
        self.tree = QTreeWidget()
        self._header()
        texts.on_change(self, self._header)
        self.tree.setMinimumHeight(60)
        from PySide6.QtWidgets import QSizePolicy
        self.tree.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)

        self.empty_hint = texts.bind(QLabel(), "library.empty")
        self.empty_hint.setMinimumWidth(192)            # else its narrowest, tallest form sets the height of the page
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setObjectName("soft")
        v.addWidget(self.empty_hint)
        v.addWidget(self.tree, 1)
        box = _FlowBox()
        from .texts import bind
        self.b_new, self.b_assign = (bind(bind(QPushButton(), f"library.b.{k}"), f"library.b.{k}.tip", "toolTip")
                                     for k in ("from_layer", "assign"))
        self.b_new.clicked.connect(lambda: self.create_from_layer())
        self.b_assign.clicked.connect(lambda: self.assign(False))
        self.b_entry = self._menu_button("entry", (
            ("link", lambda: self.assign(True)), ("unlink", self.unlink), ("update", self.update_entry),
            ("edit", self.edit_desc), ("duplicate", self.duplicate), ("delete", self.delete)))
        for b in (self.b_new, self.b_assign, self.b_entry):
            box.add(b)
        v.addWidget(box)
        self.tree.currentItemChanged.connect(lambda *_: self._enable())
        self.refresh()

    def _reference(self):
        from .model_reference_ui import ReferenceDialog
        ReferenceDialog(self.win, getattr(self.win.device, "model_id", ""), library=True).exec()

    def _menu_button(self, name, entries):
        from PySide6.QtWidgets import QMenu
        from . import texts
        b = texts.bind(QPushButton(), f"library.menu.{name}")
        menu = QMenu(b)
        b.acts = {}
        for key, fn in entries:
            a = b.acts[key] = texts.bind(menu.addAction(""), f"library.menu.{key}")
            a.triggered.connect(lambda _=False, f=fn: f())
        b.setMenu(menu)
        return b

    def _enable(self):
        on = self.selected() is not None
        self.b_assign.setEnabled(on)
        for key, a in self.b_entry.acts.items():
            a.setEnabled(on or key == "unlink")

    @property
    def lib(self) -> MaterialLibrary:
        return self.win.matlib

    def refresh(self):
        self.title.setText(os.path.basename(self.lib.path or _txl("doc.untitled")) + (" *" if self.lib.modified else ""))
        self.tree.clear()
        for m in self.lib.materials():
            top = QTreeWidgetItem([m])
            self.tree.addTopLevelItem(top)
            for e in self.lib.by_material(m):
                v = e.values
                it = QTreeWidgetItem([e.thick_text(), e.desc,
                                      str(v.get("mode", "")), f"{float(v.get('speed', 0)):g}",
                                      f"{float(v.get('max_power', 0)):g} %", str(v.get("passes", 1))])
                it.setData(0, Qt.UserRole, e.key)
                top.addChild(it)
            top.setExpanded(True)
        if hasattr(self, "empty_hint"):
            empty = self.tree.topLevelItemCount() == 0
            self.empty_hint.setVisible(empty)
            self.tree.setVisible(not empty)
            for i in range(self.tree.columnCount()):
                self.tree.resizeColumnToContents(i)
            self._enable()

    def selected(self):
        it = self.tree.currentItem()
        key = it.data(0, Qt.UserRole) if it else None
        return self.lib.find(key) if key else None

    def _ask_save(self) -> bool:
        if not self.lib.modified or os.environ.get("LASERWERK_NO_PROMPTS"):
            return True
        a = QMessageBox.question(self, "Material Library", "Die Bibliothek wurde geändert. Speichern?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if a == QMessageBox.Cancel:
            return False
        if a == QMessageBox.Save:
            self.save()
        return True

    def load(self, path=None):
        if not self._ask_save():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, _txl("filedlg.library"), "", "Bibliothek (*.lwlib *.clb)")
        if path:
            try:
                self.win.matlib = MaterialLibrary.load(path)
            except ValueError as e:
                self.win._warn("Material Library", str(e))
                return
            self.relink()
            self.refresh()

    def new(self):
        if self._ask_save():
            self.win.matlib = MaterialLibrary()
            self.refresh()

    def save(self):
        if not self.lib.path:
            return self.save_as()
        self.lib.save()
        self.refresh()

    def save_as(self, path=None):
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, _txl("filedlg.library"), "", "Bibliothek (*.lwlib)")
        if path:
            self.lib.save(path if path.lower().endswith(".lwlib") else path + ".lwlib")
            self.refresh()

    def import_clb(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, _txl("filedlg.library"), "", "LightBurn (*.clb)")
        if path:
            try:
                n = self.lib.import_clb(path)
            except ValueError as e:
                self.win._warn("Material Library", str(e))
                return 0
            skip = getattr(self.lib, "import_skipped", 0)
            self.win.status_state_text(f"{n} Einträge übernommen" + (f", {skip} schon vorhanden" if skip else ""))
            self.relink()
            self.refresh()
            return n

    def add_cut_table(self):
        """The cutting table by plate thickness (Material settings) as entries of this library."""
        rules = getattr(self.win, "rules", None)
        if rules is None:
            return 0
        n, same = self.lib.add_cut_table(rules)
        self.win.status_state_text(f"Schneidtabelle: {n} Einträge übernommen" + (f", {same} schon vorhanden" if same else ""))
        self.relink()
        self.refresh()
        return n

    def _layer(self):
        idx = self.win.layers.current_index()
        return self.win.doc.layer(self.win.current_layer if idx is None else idx)

    def create_from_layer(self, material=None, thickness=None, desc=None):
        l = self._layer()
        if material is None:
            mats = self.lib.materials() or ["Sperrholz"]
            material, ok = QInputDialog.getItem(self, "Create new from layer", "Material", mats, 0, True)
            if not ok:
                return None
            thickness, ok = QInputDialog.getDouble(self, "Create new from layer", "Stärke (mm, 0 = keine)",
                                                   self.win.doc.thickness or 3.0, 0, 100, 2)
            if not ok:
                return None
            desc, ok = QInputDialog.getText(self, "Create new from layer", _txl("library.description"), text=l.name or "")
            if not ok:
                return None
        e = self.lib.from_layer(l, material, thickness or None, desc)
        self.refresh()
        return e

    def assign(self, link: bool):
        e = self.selected()
        if e is None:
            return
        l = self._layer()
        self.win.snapshot("Assign Material")
        self.lib.assign(l, e, link)
        self.win.layers.refresh()

    def update_entry(self):
        """Selected entry takes the values of the current layer; linked layers follow."""
        e = self.selected()
        if e is None:
            return None
        from ..core.matlib import layer_values
        e.values = layer_values(self._layer())
        self.lib.modified = True
        self.relink()
        self.refresh()
        return e

    def edit_desc(self, text=None):
        e = self.selected()
        if e is None:
            return None
        if text is None:
            text, ok = QInputDialog.getText(self, "Edit Description", _txl("library.description"), text=e.desc)
            if not ok:
                return None
        old = e.key
        e.desc = text
        for l in self.win.doc.layers.values():        # the link follows the renamed entry
            if getattr(l, "material_link", "") == old:
                l.material_link = e.key
        self.lib.modified = True
        self.refresh()
        return e

    def duplicate(self):
        import copy as _copy
        e = self.selected()
        if e is None:
            return None
        n = _copy.deepcopy(e)
        n.desc = e.desc + " (Kopie)"
        self.lib.add(n)
        self.refresh()
        return n

    def relink(self) -> int:
        n = self.lib.refresh_links(self.win.doc.layers.values())
        if n:
            self.win.layers.refresh()
            self.win.status_state_text(f"{n} verknüpfte Ebene(n) aus der Bibliothek aktualisiert")
        return n

    def unlink(self):
        l = self._layer()
        if not getattr(l, "material_link", ""):
            return
        self.win.snapshot("Unlink Material")
        l.material_link = ""
        l.material_applied = None
        self.win.layers.refresh()

    def delete(self):
        from .confirm import ask_delete
        e = self.selected()
        if e is not None and ask_delete(self, " ".join(x for x in (e.material, e.thick_text(), e.desc) if x)):
            self.lib.remove(e)
            self.refresh()


class LibraryMixin:
    def _init_matlib(self):
        p = lib_default_path()
        try:
            self.matlib = MaterialLibrary.load(p) if os.path.exists(p) else MaterialLibrary(p)
        except Exception:
            self.matlib = MaterialLibrary(p)
        if self.matlib.path is None:
            self.matlib.path = p


# ====================================================================== all together
class Tools12Mixin(NestingMixin, TestsMixin, TextCodesMixin, AlignMixin, UserToolsMixin, LibraryMixin):
    def _init_tools12(self):
        self.vartext = T.VarText()
        self.print_cut = {}
        self.rotary = _load_json("rotary.json", {})
        self.user_tools = _load_json("user_tools.json", [])
        self._doc_override = None
        self._init_matlib()

    def _build_tools12(self, tm, lt, am=None):
        tm.addSeparator()
        if am is not None:
            am.addSeparator()
        (am or tm).addAction(self._act("Arrange All Objects...", self.nest_dialog, "Ctrl+Shift+N"))
        tm.addAction(self._act("Create Bar Code...", self.barcode_dialog))

        tm.addAction(self._act("Add Tabs", lambda: self.canvas.set_tool("tabs"), "Ctrl+Tab"))
        self.user_tools_menu = tm.addMenu("User Tools")
        self.rebuild_user_tools_menu()
        lt.addSeparator()
        lt.addAction(self._act("Material Test...", self.material_test))
        lt.addAction(self._act("Focus Test...", lambda: self.test_patterns("focus")))
        lt.addAction(self._act("Interval Test...", lambda: self.test_patterns("interval")))
        lt.addAction(self._act("Kerf-Test...", lambda: self.test_patterns("kerf")))
        lt.addSeparator()
        lt.addAction(self._act("Print and Cut...", self.print_cut_dialog))
        lt.addAction(self._act("Center Finder...", self.center_finder))
        lt.addAction(self._act("Rotary Setup...", self.rotary_setup, "Ctrl+Shift+R"))
        lt.addAction(self._act("Taper Warp...", self.taper_warp))

    def _finish_tools12(self):
        self.canvas.ext_tools["tabs"] = TabTool(self)
        self.matlib_panel = MaterialLibraryPanel(self)
        self._dock("Material Library", self.matlib_panel).hide()

    def _job_finished(self, job):
        cv = getattr(self, "canvas", None)
        if job.finished and cv is not None and getattr(cv, "marks_preview", None):
            cv.marks_preview = None
            cv.viewport().update()
        if job.finished:            # an aborted job does not count
            self._vartext_after_output()
