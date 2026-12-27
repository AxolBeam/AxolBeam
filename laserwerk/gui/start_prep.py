""
from __future__ import annotations

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from . import glas_dialog
from . import start_library as SL, z_height
from .fit_screen import Roll, fit_on_screen
from .number_field import commit_typing
from .material_section import MaterialSection, job_thickness
from .texts import num, t


class _Dlg(glas_dialog.GlasBackground, QDialog):
    ""
    body = foot = said = None   # the questions; what was answered, only to read

    def fit(self) -> None:
        fit_on_screen(self)

    def second(self, panel) -> None:
        """The answers are fixed: from here on there is only the panel, with "Start" or "Abbrechen"."""
        self.body.hide()
        self.foot.hide()
        self.said.setVisible(bool(self.said.text()))
        self.layout().addWidget(panel)
        panel.show()
        self.fit()


def needed(win, from_move=None) -> dict:
    """Which of the three questions the start would ask now: {"thickness", "focus", "marks"} -> bool."""
    doc, mat = win.doc, win.laser.material
    fixed = mat.zmode.currentData() == "fixed"
    from .material_panel import THICKNESS
    plate = getattr(win, "_doc_override", None) or doc
    thick = (not getattr(doc, "_thickness_asked", False)
             or not THICKNESS[0] <= float(getattr(plate, "thickness", None) or 3.0) <= THICKNESS[1])
    focus = SL.focus_question_needed(win.device, mat.zauto.isChecked(), fixed, mat.probe.isChecked(), win.z_reference)
    rotary = False
    try:
        from .laser_ops import _rotary_on_a
        rotary = hasattr(win, "_rotary_out") and _rotary_on_a(getattr(win, "rotary", None))
    except Exception:  # noqa: BLE001
        pass
    marks = (from_move is None and not rotary and hasattr(win, "marks_wanted")
             and getattr(win, "_doc_override", None) is None             # a test pattern gets none
             and (getattr(win, "prefs", {}) or {}).get("marks_answer", "ask") not in ("yes", "no"))
    return {"thickness": bool(thick), "focus": bool(focus), "marks": bool(marks), "z": height_open(win)}


def height_open(win) -> bool:
    ""
    mat = win.laser.material
    always = mat.probe.isChecked() and mat.zmode.currentData() != "fixed"
    return not always and win._drv() is not None \
        and z_height.of(win).state(win.device) in (z_height.UNSURE, z_height.UNKNOWN)


def _chips(*texts: str):
    """Chips of which exactly one can be chosen; none is chosen at first."""
    row = QHBoxLayout()
    grp = QButtonGroup()
    out = []
    for text in texts:
        b = QPushButton(text)
        b.setObjectName("chip")
        b.setCheckable(True)
        b.setAutoDefault(False)
        grp.addButton(b)
        row.addWidget(b)
        out.append(b)
    row.addStretch(1)
    return row, grp, out


def ask(win, need: dict, one: bool = False, marks: bool = False):
    """The window. one: it stays open for the check and "Start" (win._start_held) unless the head drives in between;
    then the button says so. marks: they come without a question. Returns None (cancelled) or the answers, only for the sections that were shown: thickness, material,
    material_quiet; thick_probe (measure again although a valid measurement is there); focus (SL.FOCUS_YES /
    SL.FOCUS_PROBE); marks; z_word (True: the user says the head stands right now)."""
    from .glas_cards import DeviceCard, sheet
    doc = getattr(win, "_doc_override", None) or win.doc
    mat = win.laser.material
    fixed = mat.zmode.currentData() == "fixed"
    hand = bool(getattr(win.device, "no_z_axis", False))
    always = mat.probe.isChecked() and not fixed            # "probe before every start": holds, whatever is said here
    height = z_height.of(win)
    unsure = bool(need.get("z"))                            # the height does not count for sure any more
    probes_z = need.get("focus") or z_height.can_probe(win)
    dlg = _Dlg(win)
    dlg.setWindowTitle(t("start.prep.title"))
    dlg.setModal(True)
    dlg.setStyleSheet(sheet() + "QLabel { background: transparent; }")
    outer = v = QVBoxLayout(dlg)
    v.setContentsMargins(22, 14, 22, 16)
    v.setSpacing(8)
    top = QHBoxLayout()
    top.addWidget(glas_dialog.title_label(t("start.prep.title")), 1)
    b_info = glas_dialog.InfoButton()
    top.addWidget(b_info)
    v.addLayout(top)
    info = glas_dialog.body_label("")
    about_roll = Roll(info)
    about_roll.hide()
    v.addWidget(about_roll)
    body = QWidget()                            # the questions; the "i" shows its text in their place, never both
    v = QVBoxLayout(body)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(8)
    outer.addWidget(body := Roll(body))         # rolls on a small screen, STOP and the buttons below do not
    look = glas_dialog.body_label(t("scan.look.start"))         # said, not forbidden: shapes may lie there on purpose
    look.setStyleSheet(glas_dialog.notice_style("note"))
    look.setVisible(win.canvas.only_to_look())
    v.addWidget(look)
    gone = getattr(win, "unaligned_note", str)()
    loose = glas_dialog.body_label(gone)                        # an alignment to the marks was taken back
    loose.setStyleSheet(glas_dialog.notice_style("note"))
    loose.setVisible(bool(gone))
    v.addWidget(loose)
    about: list[str] = []
    # in the simulator no other question follows: the button says that it starts
    sim = ".sim" if win.bridge.spec and not win.bridge.is_real else ""
    ok = QPushButton(t("start.prep.check" if one else "start.prep.go" + sim))
    groups = []                                 # QButtonGroup lives only as long as somebody holds it

    def head(key: str):
        v.addSpacing(4)
        v.addWidget(glas_dialog.title_label(t(key), 11))

    fit = dlg.fit

    sect = quiet = kept = focus_ok = f_yes = f_probe = z_text = None
    z: dict = {}
    if need.get("thickness"):
        head("start.prep.material")
        choices = []
        if always:
            v.addWidget(glas_dialog.body_label(t("start.prep.z_always")))
        elif not fixed and win._reference_fits(job_thickness(doc)):
            choices = ([] if unsure else ["measured"]) + ["again", "typed"]
        elif need.get("focus") or unsure:
            choices = (["probe"] if probes_z else []) + ["typed"]
        if len(choices) > 1:
            names = {"measured": t("start.prep.z_measured"), "again": t("start.prep.z_again"),
                     "probe": t("start.prep.z_probe"), "typed": t("start.prep.z_typed")}
            row, grp, chips = _chips(*(names[k] for k in choices))
            groups.append(grp)
            z = dict(zip(choices, chips))
            if "measured" in z:
                z["measured"].setToolTip(t("start.prep.z_measured.tip", when=win.z_reference))
            # chosen by itself only where start_job asks for the place first ("Hier messen"); without the device
            # card there is no such question, and the probe goes down only after an explicit click, as before
            places = win.findChild(DeviceCard) is not None
            chips[0].setChecked(choices[0] != "probe" or places)
            v.addLayout(row)
            if places:
                about.append(t("start.prep.info_probe"))
        sect = MaterialSection(win)
        v.addWidget(sect)
        kept = glas_dialog.body_label(t("start.prep.z_again_note", value=num(doc.thickness)))
        kept.hide()
        v.addWidget(kept)
        about.append(t("start.prep.info_material"))
        if unsure:
            z_text = glas_dialog.body_label(height.question(win.device))
            v.addWidget(z_text)
        if hand or (choices and (mat.zauto.isChecked() or unsure)):
            focus_ok = QCheckBox(t("start.prep.focus_hand" if hand else "start.prep.focus_done"))
            v.addWidget(focus_ok)
            if hand:
                about.append(t("start.prep.info_hand"))
        quiet = QCheckBox(t("start.prep.material_quiet"))
        quiet.setChecked(sect.test and bool(getattr(win.doc, "_thickness_asked", False)))
        quiet.setVisible(not sect.test)
        v.addWidget(quiet)
    elif need.get("focus") or unsure:               # the material is not asked for any more: only the focus
        head("start.prep.focus")
        v.addWidget(glas_dialog.body_label(height.question(win.device) if unsure else t("start.prep.focus_text")))
        row, grp, (f_yes, f_probe) = _chips(t("start.prep.focus_yes"), t("start.prep.focus_probe"))
        f_yes.setVisible(not (unsure and height.why_not(win.device)))       # only measuring helps
        f_probe.setVisible(bool(need.get("focus") or probes_z))
        groups.append(grp)
        v.addLayout(row)
    m_yes = m_no = None
    if need.get("marks"):
        head("start.prep.marks")
        v.addWidget(glas_dialog.body_label(t("start.prep.marks_text")))
        row, grp, (m_yes, m_no) = _chips(t("start.prep.marks_yes"), t("start.prep.marks_no"))
        groups.append(grp)
        v.addLayout(row)
    about.append(t("start.prep.next" + (".one" if one else sim)))
    info.setText("\n\n".join(about))

    warn = glas_dialog.body_label("")              # a problem gets a line of its own, not a place in the list
    warn.setStyleSheet(glas_dialog.notice_style("note", 16))
    warn.hide()
    v.addWidget(warn)
    hint = glas_dialog.body_label("")
    v.addWidget(hint)

    def chosen() -> str:
        return next((k for k, b in z.items() if b.isChecked()), "" if z else "typed")

    def focus_open() -> bool:
        """Must the user say that the focus is right? Not with a measurement for this very plate."""
        if focus_ok is None:
            return False
        return hand or (chosen() == "typed" and (unsure or not win._reference_fits(sect.thickness())))

    def drives() -> str:
        """What the head does before the job, as the name of the button ("" = nothing): never "Start" for a drive."""
        probes = always or chosen() in ("again", "probe") or f_probe is not None and f_probe.isChecked()
        # "Hier messen" comes before the marks; without the device card there is no such question, the marks are first
        if probes and win.findChild(DeviceCard) is not None:
            return "start.prep.to_probe"
        if marks or m_yes is not None and m_yes.isChecked():
            return "start.prep.to_marks"
        return "start.prep.to_probe" if probes else ""

    ticked_for: list = [None]

    def given_for() -> tuple:
        """What the tick "the focus is right" was given for."""
        d = win._drv()
        pos = d.status.mpos if d is not None else None
        return (chosen(), sect.thickness(), win.z_reference, getattr(win, "z_reference_thick", None),
                round(float(pos[2]), 1) if unsure and pos and len(pos) > 2 else None)

    def refresh(*_a):
        if focus_ok is not None:
            focus_ok.setVisible(focus_open())
            if focus_ok.isChecked() and (not focus_open() or ticked_for[0] not in (None, given_for())):
                focus_ok.blockSignals(True)             # hidden, or another height: it has to be confirmed again
                focus_ok.setChecked(False)
                focus_ok.blockSignals(False)
            ticked_for[0] = given_for() if focus_ok.isChecked() else None
            if unsure:                              # moved away since, another plate: only measuring helps
                focus_ok.setEnabled(not height.why_not(win.device))
                z_text.setVisible(focus_open())
        again = chosen() == "again"             # start_job keeps material and values of the project then
        if sect is not None:
            sect.setVisible(not again)
            kept.setVisible(again)
        miss = ""
        if again:
            miss = t("start.prep.thickness") if sect.unfit_thickness() else ""
        elif sect is not None:
            miss = sect.missing()
        open_ = [miss] if miss else []
        if not chosen() or focus_open() and not focus_ok.isChecked():
            open_.append(t("start.prep.focus"))
        if f_yes is not None and not (f_yes.isChecked() or f_probe.isChecked()):
            open_.append(t("start.prep.focus"))
        if m_yes is not None and not (m_yes.isChecked() or m_no.isChecked()):
            open_.append(t("start.prep.marks"))
        ok.setEnabled(not open_)
        if one:
            ok.setText(t(drives() or "start.prep.check"))
        said = sect.warning() if sect is not None else ""
        warn.setText(said)
        warn.setVisible(bool(said))
        hint.setText(t("start.prep.open", what=", ".join(open_)) if open_ else "")
        hint.setVisible(bool(open_))
        QTimer.singleShot(0, dlg, fit)

    def z_changed(*_a):
        if sect is not None and z:
            sect.ask_thickness(z["typed"].isChecked())          # tells refresh() by itself
        refresh()
    if sect is not None:
        sect.on_change = refresh
        sect.spin.valueChanged.connect(refresh)
    for b in z.values():
        b.toggled.connect(z_changed)
    for b in (focus_ok, f_yes, f_probe, m_yes, m_no):
        if b is not None:
            b.toggled.connect(refresh)

    def show_info(on):
        about_roll.setVisible(on)
        body.setVisible(not on)
        QTimer.singleShot(0, dlg, fit)
    b_info.toggled.connect(show_info)
    z_changed()
    foot = QWidget()
    row = QHBoxLayout(foot)
    row.setContentsMargins(0, 0, 0, 0)
    stop = None
    if one:                                     # in the same corner as in the second half
        from .start_check import stop_button

        def halt():
            win.stop_job()
            dlg.reject()
        stop = stop_button(halt)
        row.addWidget(stop)
    row.addStretch(1)
    cancel = QPushButton(t("start.prep.cancel"))
    cancel.setObjectName("ghost")
    ok.setObjectName("chip")
    ok.setCheckable(True)
    ok.setChecked(True)
    for b in (ok, cancel):
        b.setAutoDefault(False)                 # Enter takes a typed number, nothing more
    cancel.clicked.connect(dlg.reject)
    loop = QEventLoop()
    held: list = []

    def answered():
        if not commit_typing() or not ok.isEnabled():   # no valid number, or the number just typed opens a question
            return
        if one and not drives():
            held.append(dlg)
            loop.quit()
        else:
            dlg.accept()
    ok.clicked.connect(answered)
    row.addWidget(cancel)
    row.addWidget(ok)
    outer.addWidget(foot)
    dlg.body, dlg.foot = body, foot
    dlg.said = glas_dialog.body_label("")
    dlg.said.hide()
    outer.insertWidget(1, dlg.said)
    dlg.setMinimumWidth(560)
    dlg.prep = {"ok": ok, "z": z, "focus_ok": focus_ok, "focus_yes": f_yes, "focus_probe": f_probe,
                "marks_yes": m_yes, "marks_no": m_no,
                "spin": sect.spin if sect else None, "combo": sect.combo if sect else None, "hint": hint, "warn": warn,
                "material": sect, "quiet": quiet, "info": b_info, "stop": stop}
    win._start_prep_dialog = dlg                         # tests and the screen check reach it here
    try:
        if one:
            dlg.finished.connect(loop.quit)
            dlg.show()
            loop.exec()
        else:
            dlg.exec()
        if not held and dlg.result() != QDialog.Accepted:
            return None
    finally:
        win._start_prep_dialog = None
    if held:                                            # nothing can be changed or pressed twice from here on
        if b_info.isChecked():
            b_info.setChecked(False)
        for w in (b_info, cancel, ok):
            w.hide()
        body.setEnabled(False)
        win._start_held = dlg
    res: dict = {}
    if sect is not None:
        res.update(sect.result())
        res["thick_probe"] = chosen() == "again"
        res["material_quiet"] = bool(quiet.isChecked())
        dlg.said.setText(t("start.prep.said", mm=num(res["thickness"]), material=res["material"]) if res["material"]
                         else t("start.prep.said.mm", mm=num(res["thickness"])))
        if chosen() == "probe":
            res["focus"] = SL.FOCUS_PROBE
        elif focus_open() and not hand and focus_ok.isChecked() and ticked_for[0] == given_for():
            # only a tick for this very height: a measurement that was lost or made while the window was open
            # confirms nothing, then start_job asks for the focus itself
            res["focus"], res["z_word"] = SL.FOCUS_YES, unsure
    if f_yes is not None:
        res["focus"] = SL.FOCUS_YES if f_yes.isChecked() else SL.FOCUS_PROBE
        res["z_word"] = unsure and f_yes.isChecked()
    if m_yes is not None:
        res["marks"] = bool(m_yes.isChecked())
    return res
