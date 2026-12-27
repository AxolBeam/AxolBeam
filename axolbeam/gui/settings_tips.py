"""Kurzinfos (Tooltips) und Seiten-Hinweise für den Einstellungen-Dialog (Fehlerliste Nr. 29).

Feldschlüssel (PREFS) -> (englisches Original, deutsche Fassung). Die deutschen Fassungen kommen über `tips.tip`
in die Übersetzungstabelle, die englischen sind die Originale."""
from __future__ import annotations

SETTINGS_TIPS: dict[str, tuple[str, str]] = {
    "autosave_min": ("Saves your work in the background every n minutes, so little is lost after a crash. 0 = off.",
                     "Sichert deine Arbeit alle n Minuten im Hintergrund, damit nach einem Absturz wenig verloren geht. 0 = aus."),
    "cut_selected_default": ("Start value of the job option 'Cut Selected Graphics': only the selected shapes are sent to the laser.",
                             "Vorgabe der Auftragsoption „Nur Auswahl schneiden“: Nur die markierten Formen gehen zum Laser."),
    "use_sel_origin_default": ("Start value of the job option 'Use Selection Origin': the job starts at the selection instead of the page.",
                              "Vorgabe der Auftragsoption „Auswahl als Nullpunkt“: Der Auftrag beginnt an der Auswahl statt an der Seite."),
    "ignore_oob": ("Shapes outside the work area are left out of the job instead of stopping it.",
                   "Formen außerhalb der Arbeitsfläche werden weggelassen, statt den Auftrag zu stoppen."),
    "start_no_focus": ("The Start button does not take keyboard focus, so Space or Enter cannot start a job by accident.",
                       "Der Start-Knopf nimmt keinen Tastaturfokus, damit Leertaste oder Enter nicht versehentlich einen Auftrag starten."),
    "invert_wheel": ("Reverses the direction of the mouse wheel when zooming.",
                     "Kehrt die Richtung des Mausrads beim Zoomen um."),
    "save_job_log": ("Writes a short log of every job (time, name, result) to a file.",
                     "Schreibt zu jedem Auftrag ein kurzes Protokoll (Zeit, Name, Ergebnis) in eine Datei."),
    "marks_answer": ("What to do with registration marks at the start of a job: ask each time, always laser them, or never.",
                     "Was beim Start mit den Passmarken passieren soll: jedes Mal fragen, immer lasern oder nie."),
    "return_to_select": ("After drawing a shape the Select tool is active again.",
                         "Nach dem Zeichnen einer Form ist wieder das Auswahlwerkzeug aktiv."),
    "system_clipboard": ("Copy and paste use the clipboard of Windows, so shapes can go to other programs.",
                         "Kopieren und Einfügen nutzen die Zwischenablage von Windows, damit Formen auch in andere Programme gehen."),
    "click_px": ("How close to a line (in screen pixels) you must click to hit it.",
                 "Wie nah (in Bildschirmpunkten) du an eine Linie klicken musst, um sie zu treffen."),
    "grid_contrast": ("How strongly the grid lines are drawn, in percent.",
                      "Wie kräftig die Gitterlinien gezeichnet werden, in Prozent."),
    "grid_snap": ("Distance in millimetres between the points that shapes snap to when 'Snap to Grid' is on.",
                  "Abstand in Millimetern zwischen den Punkten, an denen Formen einrasten, wenn „Am Raster einrasten“ an ist."),
    "snap_px": ("How close (in screen pixels) the mouse must be to a corner or edge before it snaps to it.",
                "Wie nah (in Bildschirmpunkten) die Maus an einer Ecke oder Kante sein muss, damit sie einrastet."),
    "nudge_step": ("Distance in millimetres a shape moves with one arrow key press. Ctrl: a fifth, Shift: four times.",
                   "Strecke in Millimetern, um die sich eine Form pro Pfeiltaste bewegt. Strg: ein Fünftel, Umschalt: das Vierfache."),
    "snap_objects": ("Shapes snap to corners, centres and edges of other shapes.",
                     "Formen rasten an Ecken, Mitten und Kanten anderer Formen ein."),
    "snap_grid": ("Shapes snap to the grid points.", "Formen rasten an den Rasterpunkten ein."),
    "grid_spacing": ("Distance of the visible grid lines in millimetres.",
                     "Abstand der sichtbaren Gitterlinien in Millimetern."),
    "cursor_size": ("Not available yet.", "Noch nicht verfügbar."),
    "curve_quality": ("How finely curves are drawn on screen, in millimetres. Smaller = smoother but slower.",
                      "Wie fein Kurven am Bildschirm gezeichnet werden, in Millimetern. Kleiner = glatter, aber langsamer."),
    "antialias": ("Smooths the edges of lines on screen. Has no effect on the laser.",
                  "Glättet die Kanten der Linien am Bildschirm. Wirkt sich nicht auf den Laser aus."),
    "font_size": ("Size of the text in menus and dialogs, in points. Applies after a restart.",
                  "Größe der Schrift in Menüs und Dialogen, in Punkten. Gilt nach einem Neustart."),
    "icon_size": ("Size of the symbols in the toolbars, in pixels.",
                  "Größe der Symbole in den Werkzeugleisten, in Pixeln."),
    "center_cross": ("Draws a small cross in the middle of the work area.",
                     "Zeichnet ein kleines Kreuz in die Mitte der Arbeitsfläche."),
    "line_cursor": ("The mouse cursor gets long lines across the whole window, which helps with exact placing.",
                    "Der Mauszeiger bekommt lange Linien über das ganze Fenster, das hilft beim genauen Platzieren."),
    "palette_labels": ("Shows the layer number on the colour buttons.",
                       "Zeigt die Ebenennummer auf den Farbknöpfen."),
    "group_imported": ("Everything from one imported file becomes one group.",
                       "Alles aus einer importierten Datei wird zu einer Gruppe."),
    "select_imported": ("After an import the new shapes are selected, ready to move.",
                        "Nach einem Import sind die neuen Formen ausgewählt und bereit zum Verschieben."),
    "center_imported": ("Imported shapes are placed in the middle of the work area.",
                        "Importierte Formen werden in die Mitte der Arbeitsfläche gesetzt."),
    "import_tool_layers": ("Allows importing shapes onto the tool layers (T1, T2), which are not cut.",
                           "Erlaubt, Formen auf die Werkzeug-Ebenen (T1, T2) zu importieren, die nicht geschnitten werden."),
    "dxf_units": ("Unit used for DXF files that do not say it themselves.",
                  "Einheit für DXF-Dateien, die sie nicht selbst angeben."),
    "dxf_close_tol": ("Gaps smaller than this (in millimetres) are closed when a DXF is imported, so outlines become closed shapes.",
                      "Lücken, die kleiner sind (in Millimetern), werden beim DXF-Import geschlossen, damit aus Umrissen geschlossene Formen werden."),
    "dxf_export_arcs": ("On: circles and arcs go into the DXF as real arcs. Off: they are written as many short straight lines (works in every program).",
                        "An: Kreise und Bögen kommen als echte Bögen ins DXF. Aus: Sie werden als viele kurze Geraden geschrieben (läuft in jedem Programm)."),
    "svg_dpi": ("Resolution assumed for SVG files without a size: 96 DPI (Inkscape, browsers) or 72 DPI (older Illustrator files).",
                "Auflösung für SVG-Dateien ohne Maßangabe: 96 DPI (Inkscape, Browser) oder 72 DPI (ältere Illustrator-Dateien)."),
    "curve_tol": ("How closely curves are followed when they become laser moves, in millimetres. Smaller = more exact, larger file.",
                  "Wie genau Kurven beim Erzeugen der Laserwege nachgefahren werden, in Millimetern. Kleiner = genauer, aber größere Datei."),
}

# Ein Satz je Seite (Reiter): Überschrift der Gruppe
PAGE_HINTS: dict[str, tuple[str, str]] = {
    "Editor": ("Behavior of the editor and of starting jobs.", "Verhalten des Editors und beim Starten von Aufträgen."),
    "Units and Grids": ("Grid and snapping: how shapes are placed exactly.",
                        "Raster und Einrasten: wie Formen genau platziert werden."),
    "Display": ("Looks of the program and of the work area.", "Aussehen des Programms und der Arbeitsfläche."),
    "Import / Export": ("How files are read and written (DXF, SVG).", "Wie Dateien gelesen und geschrieben werden (DXF, SVG)."),
}


def apply_settings_tips(dlg) -> None:
    """Tooltips an Felder und ihre Beschriftungen; wird vom SettingsDialog aufgerufen."""
    from PySide6.QtWidgets import QCheckBox, QFormLayout
    from .tips import tip
    for key, (en, de) in SETTINGS_TIPS.items():
        w = dlg.w.get(key)
        if w is None or w.toolTip():
            continue
        tip(w, en, de)
        form = getattr(dlg, "_forms", {}).get(key)
        if form is not None and not isinstance(w, QCheckBox):
            lab = form.labelForField(w)
            if lab is not None:
                tip(lab, en, de)
