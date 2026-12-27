"""Tooltips fuer die Schnitteinstellungen (Glossar, wo es einen Eintrag gibt; sonst eigene Kurztexte)."""
from __future__ import annotations

from .tips import gtip, tip

# Attribut -> (Glossar-Schluessel oder None, englisches Original, deutsche Fassung)
CUT_TIPS = {
    "name": (None, "Name of this layer, shown in the layer list.", "Name dieser Ebene, wie er in der Ebenenliste steht."),
    "output": ("output", "", ""),
    "sub_name": (None, "Name of this sub-layer.", "Name dieser Unterebene."),
    "sub_output": (None, "Switches this sub-layer off for the job without deleting it.", "Schaltet diese Unterebene für den Auftrag ab, ohne sie zu löschen."),
    "b_clone": (None, "Copies the current sub-layer with all its values.", "Kopiert die aktuelle Unterebene mit allen Werten."),
    "mode": ("mode", "", ""),
    "auto_values": ("from_thickness", "", ""),
    "speed": ("speed", "", ""),
    "power": ("power", "", ""),
    "constant": (None, "Constant power: the laser keeps the same power while braking in corners.", "Konstante Leistung: Der Laser behält die Leistung auch beim Bremsen in Ecken."),
    "air": ("air_assist", "", ""),
    "passes": ("passes", "", ""),
    "perforation": (None, "Cuts in dashes with gaps (perforation) instead of one continuous line.", "Schneidet gestrichelt mit Lücken (Perforation) statt in einer durchgehenden Linie."),
    "perf_cut": (None, "Length of each cut dash in millimetres.", "Länge jedes geschnittenen Strichs in Millimetern."),
    "perf_skip": (None, "Length of each gap in millimetres.", "Länge jeder Lücke in Millimetern."),
    "g_tabs": ("tabs_cut", "", ""),
    "tab_auto": (None, "Automatic: tabs spread along the outline. Manual: only the tabs you set yourself with Tools > Add Tabs.", "Automatisch: Stege verteilt entlang der Kontur. Von Hand: nur die Stege, die du selbst mit dem Werkzeug Brücken setzt."),
    "tab_size": (None, "Width of each tab (the uncut bridge) in millimetres.", "Breite jedes Stegs (der ungeschnittenen Brücke) in Millimetern."),
    "tab_count": (None, "Number of tabs per shape. 0 means only tabs you added by hand.", "Anzahl der Stege pro Form. 0 bedeutet: nur von Hand gesetzte Stege."),
    "tab_spacing": (None, "Distance between tabs; overrides the number per shape. Off: the number per shape counts.", "Abstand zwischen den Stegen; ersetzt die Anzahl pro Form. Aus: Es gilt die Anzahl pro Form."),
    "tab_max": (None, "Upper limit of tabs per shape.", "Obergrenze der Stege pro Form."),
    "tab_power": (None, "Laser power at the tabs; 0 % leaves them completely uncut.", "Laserleistung an den Stegen; 0 % lässt sie ganz ungeschnitten."),
    "tab_skip": (None, "No tabs on inner shapes (holes).", "Keine Stege an Innenformen (Löchern)."),
    "start_pause": (None, "The laser waits this long at the start of a line before it moves (milliseconds).", "Der Laser wartet am Anfang einer Linie so lange, bevor er fährt (Millisekunden)."),
    "start_through": (None, "Pause at the start with full power so the first spot is cut through.", "Pause am Anfang mit voller Leistung, damit die erste Stelle durchgeschnitten wird."),
    "end_pause": (None, "The laser waits this long at the end of a line (milliseconds).", "Der Laser wartet am Ende einer Linie so lange (Millisekunden)."),
    "end_through": (None, "Pause at the end with full power so the last spot is cut through.", "Pause am Ende mit voller Leistung, damit die letzte Stelle durchgeschnitten wird."),
    "pause_power": (None, "Laser power during these pauses in percent.", "Laserleistung während dieser Pausen in Prozent."),
    "overcut": ("overcut", "", ""),
    "lead_in": (None, "Adds a run-in before the cut so the start mark lies outside the part.", "Fügt vor dem Schnitt einen Anlauf hinzu, damit die Startmarke außerhalb des Teils liegt."),
    "lead_out": (None, "Adds a run-out after the cut so the end mark lies outside the part.", "Fügt nach dem Schnitt einen Auslauf hinzu, damit die Endmarke außerhalb des Teils liegt."),
    "lead_style": (None, "Shape of the run-in and run-out: straight line or arc.", "Form von Anlauf und Auslauf: gerade Linie oder Bogen."),
    "lead_angle": (None, "Angle of the run-in to the cut line in degrees.", "Winkel des Anlaufs zur Schnittlinie in Grad."),
    "lead_length": (None, "Length of the run-in and run-out in millimetres.", "Länge von Anlauf und Auslauf in Millimetern."),
    "g_fill": (None, "Values for engraving filled areas and images.", "Werte für das Gravieren von Flächen und Bildern."),
    "interval": ("line_interval", "", ""),
    "overscan": (None, "Extra run beyond the edges of a fill line, in percent of the speed, so the head is up to speed inside the shape.", "Zusätzlicher Auslauf über den Rand einer Gravurzeile, in Prozent der Geschwindigkeit, damit der Kopf in der Form schon schnell ist."),
    "bidir": ("bidirectional", "", ""),
    "crosshatch": (None, "Engraves a second time at 90 degrees for a cross pattern.", "Graviert ein zweites Mal im 90-Grad-Winkel für ein Kreuzmuster."),
    "f_passes": ("passes", "", ""),
    "scan_angle": ("scan_angle", "", ""),
    "angle_inc": (None, "Turns the scan angle by this much on every further pass.", "Dreht den Gravurwinkel bei jedem weiteren Durchgang um diesen Wert."),
    "fill_group": (None, "Whether shapes are filled all at once, group by group or one by one.", "Ob die Formen alle zusammen, gruppenweise oder einzeln gefüllt werden."),
    "image_mode": (None, "How an image is turned into laser dots (e.g. threshold, dither, grayscale).", "Wie ein Bild in Laserpunkte umgewandelt wird (z. B. Schwelle, Raster, Graustufen)."),
    "negative": (None, "Swaps light and dark of the image.", "Vertauscht hell und dunkel im Bild."),
    "pass_through": (None, "Uses the image as it is, without further processing.", "Nimmt das Bild so, wie es ist, ohne weitere Bearbeitung."),
    "dot_width": (None, "Correction for the width of a laser dot in millimetres.", "Korrektur für die Breite eines Laserpunkts in Millimetern."),
    "cells": (None, "Cells per inch of the halftone screen.", "Zellen pro Zoll des Halbton-Rasters."),
    "ht_angle": (None, "Angle of the halftone screen in degrees.", "Winkel des Halbton-Rasters in Grad."),
    "fz_offset": (None, "Moves the focus by this much in Z for this layer (positive = deeper into the material).", "Verschiebt den Fokus für diese Ebene in Z (positiv = tiefer ins Material)."),
    "fz_step": (None, "Each further pass goes this much deeper.", "Jeder weitere Durchgang fährt so viel tiefer."),
    "b_reset": (None, "Puts all values of this layer back to the defaults.", "Setzt alle Werte dieser Ebene auf die Standardwerte zurück."),
    "b_default": (None, "OK then saves these values as the default for this layer colour.", "Mit OK werden diese Werte der Standard für diese Ebenenfarbe."),
    "b_default_all": (None, "OK then saves these values as the default for all layers.", "Mit OK werden diese Werte der Standard für alle Ebenen."),
    "b_add": (None, "Adds a sub-layer: a second pass with its own values on the same shapes.", "Fügt eine Unterebene hinzu: ein zweiter Durchgang mit eigenen Werten auf denselben Formen."),
    "b_del": (None, "Removes the current sub-layer.", "Entfernt die aktuelle Unterebene."),
    "passes_z": (None, "", ""),
    "z_offset": (None, "", ""),
    "z_step": (None, "", ""),
    "kerf": (None, "", ""),
}


def apply_cut_tips(dlg) -> None:
    for attr, (key, en, de) in CUT_TIPS.items():
        w = getattr(dlg, attr, None)
        if w is None or w.toolTip():
            continue
        if key and gtip(w, key):
            continue
        if en:
            tip(w, en, de)
    # Beschriftungen im Formular tragen denselben Tooltip wie ihr Feld
    from PySide6.QtWidgets import QFormLayout, QLabel
    for fl in dlg.findChildren(QFormLayout):
        for i in range(fl.rowCount()):
            lab, fld = fl.itemAt(i, QFormLayout.LabelRole), fl.itemAt(i, QFormLayout.FieldRole)
            if lab is not None and fld is not None and isinstance(lab.widget(), QLabel) and fld.widget() is not None:
                t = fld.widget().toolTip()
                if t:
                    lab.widget().setToolTip(t)
                    lab.widget().setProperty("en_tip", fld.widget().property("en_tip") or t)
