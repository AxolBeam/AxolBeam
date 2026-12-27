"""Tooltips fuer das Bewegen- und das Laser-Panel (englisches Original + deutsche Uebersetzung, du-Form).
Ein Tooltip erklaert kurz, was der Knopf macht - besonders bei allem, was den Kopf bewegt."""
from __future__ import annotations

from .tips import gtip, tip

_DIAG = {
    "up-left": ("up and to the left", "nach links oben"), "up-right": ("up and to the right", "nach rechts oben"),
    "down-left": ("down and to the left", "nach links unten"), "down-right": ("down and to the right", "nach rechts unten"),
    "up": ("up (away from you)", "nach oben (weg von dir)"), "down": ("down (towards you)", "nach unten (zu dir)"),
    "left": ("to the left", "nach links"), "right": ("to the right", "nach rechts"),
}


def _t(w, en, de, glossary_key=None):
    if w is None:
        return
    if w.toolTip():
        return                          # vorhandene Tooltips bleiben
    if glossary_key and gtip(w, glossary_key):
        return
    tip(w, en, de)


def apply_move_tips(p) -> None:
    for name, (en, de) in _DIAG.items():
        b = p.jog_buttons.get(name)
        _t(b, f"Moves the head {en} by the distance set below.", f"Fährt den Kopf {de}, so weit wie bei „Distance“ eingestellt.")
    _t(p.b_zup, "Moves the head up (Z) by the Z distance.", "Fährt den Kopf in Z nach oben, so weit wie bei „Z-Distance“ eingestellt.")
    _t(p.b_zdown, "Moves the head down (Z) by the Z distance. Watch the material below.",
       "Fährt den Kopf in Z nach unten, so weit wie bei „Z-Distance“ eingestellt. Achte aufs Material darunter.")
    _t(p.b_go, "Moves the head to the X/Y position entered on the left.", "Fährt den Kopf zur links eingegebenen X/Y-Position.")
    _t(p.b_go_saved, "Moves the head to the saved position chosen in the list.", "Fährt den Kopf zur gespeicherten Position, die in der Liste gewählt ist.")
    _t(p.b_del_pos, "Deletes the saved position chosen in the list.", "Löscht die in der Liste gewählte gespeicherte Position.")
    _t(p.b_sort_pos, "Sorts the saved positions alphabetically.", "Sortiert die gespeicherten Positionen nach dem Alphabet.")
    _t(p.b_home_jog, "Homing: the head drives to the machine zero point.", "Referenzfahrt: Der Kopf fährt zum Maschinen-Nullpunkt.", "homing")
    _t(p.gx, "X position in millimetres, measured from the machine zero.", "X-Position in Millimetern, vom Maschinen-Nullpunkt aus gemessen.")
    _t(p.gy, "Y position in millimetres, measured from the machine zero.", "Y-Position in Millimetern, vom Maschinen-Nullpunkt aus gemessen.")
    _t(p.dist, "How far one click on an arrow moves the head (X/Y).", "So weit fährt der Kopf bei einem Klick auf einen Pfeil (X/Y).")
    _t(p.speed, "Speed of the X/Y moves in millimetres per minute. Start slowly.", "Geschwindigkeit der X/Y-Fahrten in Millimetern pro Minute. Fang langsam an.")
    _t(p.zdist, "How far one click on Z up/down moves the head.", "So weit fährt der Kopf bei einem Klick auf Z hoch/runter.")
    _t(p.zspeed, "Speed of the Z moves in millimetres per minute.", "Geschwindigkeit der Z-Fahrten in Millimetern pro Minute.")
    _t(p.from_zero, "On: moves are measured from the machine zero. Off: from the head's current position.",
       "An: Fahrten werden vom Maschinen-Nullpunkt aus gemessen. Aus: von der aktuellen Kopfposition.")
    _t(p.b_set_origin, "Makes the current head position the zero point of your jobs.", "Macht die aktuelle Kopfposition zum Nullpunkt für deine Aufträge.", "set_origin")
    _t(p.b_clear_origin, "Removes your zero point; jobs use the machine zero again.", "Entfernt deinen Nullpunkt; Aufträge nutzen wieder den Maschinen-Nullpunkt.")
    _t(p.b_finish, "Remembers the current head position as the place the head returns to after a job.",
       "Merkt sich die aktuelle Kopfposition als Ziel, zu dem der Kopf nach einem Auftrag fährt.", "endpoint")
    _t(p.fire_power, "Power of the Fire button in percent. Keep it low.", "Leistung des Fire-Knopfs in Prozent. Halte sie niedrig.")
    _t(p.adj_speed, "Changes the speed of the running job live (100 % = as planned).", "Ändert die Geschwindigkeit des laufenden Auftrags sofort (100 % = wie geplant).")
    _t(p.adj_power, "Changes the laser power of the running job live (100 % = as planned).", "Ändert die Laserleistung des laufenden Auftrags sofort (100 % = wie geplant).")
    _t(p.b_reset_speed, "Back to 100 % speed.", "Zurück auf 100 % Geschwindigkeit.")
    _t(p.b_reset_power, "Back to 100 % power.", "Zurück auf 100 % Leistung.")
    _t(p.b_getp, "Takes the current head position into the X/Y fields.", "Übernimmt die aktuelle Kopfposition in die X/Y-Felder.")
    _t(p.saved, "Saved positions, e.g. the photo position for the camera.", "Gespeicherte Positionen, z. B. die Foto-Position für die Kamera.")
    _t(p.b_add_pos, "Saves the X/Y position entered above under a name.", "Speichert die oben eingegebene X/Y-Position unter einem Namen.")


def apply_laser_tips(p) -> None:
    _t(p.state, "Shows whether the laser is connected, ready or busy.", "Zeigt, ob der Laser verbunden, bereit oder beschäftigt ist.")
    _t(p.bar, "Progress of the running job.", "Fortschritt des laufenden Auftrags.")
    _t(p.btn_save, "Saves the job as a G-code file without running it.", "Speichert den Auftrag als G-Code-Datei, ohne ihn zu starten.", "save_gcode")
    _t(p.btn_run, "Sends a G-code file to the laser and runs it.", "Schickt eine G-Code-Datei an den Laser und führt sie aus.", "run_gcode")
    _t(p.btn_home, "Homing: the head drives to the machine zero point and measures the bed.", "Referenzfahrt: Der Kopf fährt zum Maschinen-Nullpunkt.", "homing")
    _t(p.btn_origin, "Moves the head to the job's zero point.", "Fährt den Kopf zum Nullpunkt des Auftrags.", "go_origin")
    _t(p.start_from, "Where the job's zero point comes from: the bed (absolute), your own zero point or the current head position.",
       "Woher der Nullpunkt des Auftrags kommt: vom Bett (absolut), dein eigener Nullpunkt oder die aktuelle Kopfposition.", "start_from")
    for (fx, fy), rb in p.origin_btns.items():
        h = {0.0: ("left", "links"), 0.5: ("centre", "Mitte"), 1.0: ("right", "rechts")}[fx]
        v = {0.0: ("bottom", "unten"), 0.5: ("middle", "Mitte"), 1.0: ("top", "oben")}[fy]
        _t(rb, f"The job is placed with its {v[0]} {h[0]} point at the zero point.",
           f"Der Auftrag wird mit seinem Punkt {v[1]} / {h[1]} an den Nullpunkt gelegt.")
    _t(p.only_selected, "Only the selected shapes are cut; everything else stays out of the job.", "Nur die ausgewählten Formen werden geschnitten; alles andere bleibt draußen.", "cut_selected")
    _t(p.sel_origin, "The zero point is taken from the selection instead of the whole drawing.", "Der Nullpunkt kommt von der Auswahl statt von der ganzen Zeichnung.", "job_origin")
    _t(p.btn_last, "Shows where the head stopped last (e.g. after Stop).", "Zeigt, wo der Kopf zuletzt stand (z. B. nach Stop).", "last_position")
    _t(p.btn_opt, "Settings for the order and path of the cuts.", "Einstellungen für Reihenfolge und Weg der Schnitte.", "optimization")
    _t(p.port, "The connection to the laser (USB port or network address).", "Die Verbindung zum Laser (USB-Anschluss oder Netzwerkadresse).")
    _t(p.btn_conn, "Connects to the laser, or disconnects again.", "Verbindet mit dem Laser oder trennt die Verbindung wieder.", "connect")
    _t(p.optimize, "Sorts the cuts so the head travels less.", "Sortiert die Schnitte so, dass der Kopf weniger Weg fährt.")
    _t(p.return_origin, "After the job the head drives back to the zero point.", "Nach dem Auftrag fährt der Kopf zurück zum Nullpunkt.")
