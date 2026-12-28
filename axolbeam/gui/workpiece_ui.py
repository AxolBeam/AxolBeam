"""Start the current drawing using an existing set of registration marks."""
from __future__ import annotations

import os
import time

from PySide6.QtWidgets import QMessageBox

from ..core.units import device_inch
from . import start_check as SC
from .texts import t


class WorkpieceMixin:
    _aligned_job = None

    def _has_saved_marks(self):
        return getattr(self, "_doc_override", None) is None and bool(self.doc.regmarks or self.doc.workpiece)

    def _clear_mark_alignment(self):
        self._aligned_job = None
        wiz = getattr(self, "_resume_wiz", None)
        if wiz is not None and wiz.isVisible() and wiz.cand.get("aligned"):
            wiz.close()

    def _ask_alignment(self):
        """Yes aligns, No uses the ordinary job position, Cancel never starts a job."""
        if os.environ.get("AXOLBEAM_NO_PROMPTS"):
            return None
        box = QMessageBox(QMessageBox.Question, t("alignment.title"), t("alignment.question"),
                          QMessageBox.NoButton, self)
        detail = t("alignment.explain")
        selected = self.laser.only_selected.isChecked()
        layers = {s.layer for s in self.canvas.selected_shapes()} if selected else None
        hidden = [l.label for l in self.doc.used_layers() if not l.show and l.output and not l.is_tool
                  and (layers is None or l.index in layers)]
        if hidden:
            detail += "\n\n" + t("alignment.hidden", layers=", ".join(hidden))
        box.setInformativeText(detail)
        yes = box.addButton(t("alignment.yes"), QMessageBox.YesRole)
        no = box.addButton(t("alignment.no"), QMessageBox.NoRole)
        cancel = box.addButton(t("common.cancel"), QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        answer = box.clickedButton()
        box.deleteLater()
        if answer is yes:
            return True
        if answer is no:
            return False
        return None

    def _alignment_current(self, candidate):
        return (candidate is self._aligned_job and candidate["basis"] == SC.made_of(self)
                and candidate["spec"] == self.bridge.spec and candidate["driver"] is self._drv()
                and not (self.rotary or {}).get("enabled") and not self.print_cut.get("xform")
                and candidate["nominal"] == self.doc.regmarks)

    def _align_job(self, d):
        """Use normal layer output, current settings and Only Selected. Fix only the placement."""
        title = t("alignment.title")
        if self._search_refuses(d) or self._alarm_blocks("Start") or self._beam_blocks("Start"):
            return
        if self.resume_candidate() is not None:
            self._warn(title, t("alignment.interrupted"))
            return
        if getattr(self, "_probe_start", False):
            self.status_state.setText(t("start.probing"))
            return
        if self.device.focus_setup.get("method") == "pending":
            self._warn(title, t("guide.review_needed"))
            return
        if (device_inch(self.device) or (self.rotary or {}).get("enabled")
                or self.print_cut.get("xform") or not self._has_saved_marks()):
            self._warn(title, t("alignment.unsupported"))
            return
        self._drop_foreign_reference()
        result = self._generate(what=title, align_marks=True)
        if result is None:
            return
        basis = SC.made_of(self)
        if result.own_codes or result.skipped:
            self._warn(title, t("alignment.unsupported"))
            return
        problems = self.job_problems(result)
        if problems:
            self._warn(title, "\n".join(problems))
            return
        if not self._hints_ok(result.warnings + self.job_warnings()) or not self._checklist_ok():
            return
        if basis != SC.made_of(self) or d is not self._drv() or d.busy:
            self._warn(title, t("alignment.changed"))
            return
        marks = [self._to_machine(p) for p in self.doc.regmarks]
        info = self._ckpt_info(d, result, marks, os.path.basename(self.path or t("doc.untitled")))
        info.update(aligned=True, gcode=tuple(result.lines), t=time.time(), lines_acked=0,
                    lines_total=len(result.lines), basis=basis, driver=d, nominal=list(self.doc.regmarks))
        self._aligned_job = info
        self.resume_marks_reset()
        return self.resume_offer(info)
