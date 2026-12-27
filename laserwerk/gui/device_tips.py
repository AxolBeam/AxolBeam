"""Warnhinweis und Tooltips fuer Geraete- und Maschineneinstellungen (Glossar, sonst eigene Kurztexte)."""
from __future__ import annotations

from PySide6.QtWidgets import QLabel

from .tips import gtip, tip

WARN_EN = "These values protect your laser. Only change them if you know what they do. Remember the default."
WARN_DE = "Diese Werte schützen deinen Laser. Nur ändern, wenn du weißt, was sie tun. Standard merken."


def warn_label() -> QLabel:
    """Sichtbarer Warnhinweis oben im Dialog (Text wird mit dem Dialog uebersetzt)."""
    from . import i18n_de
    i18n_de.DE2.setdefault(WARN_EN, WARN_DE)
    lab = QLabel(WARN_EN)
    lab.setWordWrap(True)
    lab.setObjectName("safetyWarning")
    lab.setStyleSheet("background: #4a3a10; color: #ffd9a0; border: 1px solid #b08020; "
                      "border-radius: 4px; padding: 5px 8px;")
    return lab


# Feldname in DeviceSettingsDialog.w -> (Glossar-Schluessel | None, englisches Original, deutsche Fassung)
DEVICE_TIPS = {
    "width": (None, "Width of the work area in millimetres (X travel of the head).", "Breite der Arbeitsfläche in Millimetern (Verfahrweg des Kopfes in X)."),
    "height": (None, "Depth of the work area in millimetres (Y travel of the head).", "Tiefe der Arbeitsfläche in Millimetern (Verfahrweg des Kopfes in Y)."),
    "enable_z": (None, "Switch on if your laser has a motor-driven Z axis (bed or head height).", "Einschalten, wenn dein Laser eine motorische Z-Achse hat (Bett- oder Kopfhöhe)."),
    "reverse_z": (None, "Turns the direction of the Z axis around. Wrong setting: the head drives into the material.", "Dreht die Richtung der Z-Achse um. Falsch eingestellt fährt der Kopf ins Material."),
    "relative_z_only": (None, "Z moves are always relative, never to an absolute height.", "Z-Fahrten sind immer relativ, nie auf eine absolute Höhe."),
    "optimize_z": (None, "Saves Z moves when the height does not change.", "Spart Z-Fahrten, wenn sich die Höhe nicht ändert."),
    "job_checklist": (None, "Shows a checklist (e.g. air on, lid closed) before every start.", "Zeigt vor jedem Start eine Checkliste (z. B. Luft an, Deckel zu)."),
    "frame_continuously": (None, "Frames the job again and again until you stop it.", "Fährt den Rahmen immer wieder ab, bis du abbrichst."),
    "swap_xy": (None, "Swaps the X and Y output to the laser, for machines mounted turned by 90 degrees.", "Vertauscht X und Y in der Ausgabe, für um 90 Grad gedreht eingebaute Maschinen."),
    "scan_offset_enabled": ("scan_offset", "", ""),
    "auto_home": ("homing", "Drives the homing run automatically after connecting.", "Fährt nach dem Verbinden automatisch die Referenzfahrt."),
    "fast_whitespace": (None, "Empty stretches in an engraving are crossed fast instead of line by line.", "Leere Strecken in einer Gravur werden schnell überfahren statt Zeile für Zeile."),
    "fast_whitespace_speed": (None, "Speed over empty stretches in millimetres per minute.", "Geschwindigkeit über leere Strecken in Millimetern pro Minute."),
    "fire_button": (None, "Shows the Fire button in the Move panel. The laser burns while it is held.", "Zeigt den Fire-Knopf im Bewegen-Panel. Der Laser brennt, solange er gedrückt ist."),
    "dtr": (None, "Sets the DTR signal on the USB line. Needed by some controllers, others reset because of it.", "Setzt das DTR-Signal auf der USB-Leitung. Manche Steuerungen brauchen es, andere starten dadurch neu."),
    "laser_on_framing": (None, "The laser is on with weak power while framing, so you see the frame on the material.", "Der Laser ist beim Rahmenfahren mit schwacher Leistung an, damit du den Rahmen auf dem Material siehst."),
    "framing_power": (None, "Power while framing in percent. Keep it so low that nothing burns.", "Leistung beim Rahmenfahren in Prozent. Halte sie so niedrig, dass nichts brennt."),
    "out_of_bounds_warning": (None, "Warns before the start when the job lies outside the work area.", "Warnt vor dem Start, wenn der Auftrag außerhalb der Arbeitsfläche liegt."),
    "return_to_finish": ("endpoint", "", ""),
    "finish_x": (None, "X position of the finish point in millimetres.", "X-Position des Endpunkts in Millimetern."),
    "finish_y": (None, "Y position of the finish point in millimetres.", "Y-Position des Endpunkts in Millimetern."),
    "air_command": ("air_assist", "", ""),
    "s_max": ("power_limit", "", ""),
    "baud": (None, "Speed of the USB connection. GRBL controllers usually use 115200.", "Geschwindigkeit der USB-Verbindung. GRBL-Steuerungen nutzen meist 115200."),
    "transfer_mode": (None, "Buffered: the G-code is sent ahead for smooth movement. Synchronous: line by line, slower but safer.", "Gepuffert: Der G-Code wird vorausgeschickt, die Fahrt läuft glatt. Synchron: Zeile für Zeile, langsamer, aber sicherer."),
    "g0_overscan": (None, "Uses fast G0 moves for the run-out of engraving lines.", "Nutzt schnelle G0-Fahrten für den Auslauf der Gravurzeilen."),
    "emit_s_every_g1": (None, "Writes the power value (S) into every G1 line. Needed by some controllers.", "Schreibt den Leistungswert (S) in jede G1-Zeile. Manche Steuerungen brauchen das."),
    "fetch_settings_on_connect": (None, "Reads the controller's settings right after connecting.", "Liest die Einstellungen der Steuerung direkt nach dem Verbinden."),
    "max_speed_x": (None, "Fastest speed of the X axis in millimetres per minute. Used for time estimates; a wrong value does not change the motor limit.", "Höchste Geschwindigkeit der X-Achse in Millimetern pro Minute. Für die Zeitschätzung; ein falscher Wert ändert die Grenze des Motors nicht."),
    "max_speed_y": (None, "Fastest speed of the Y axis in millimetres per minute. Used for time estimates.", "Höchste Geschwindigkeit der Y-Achse in Millimetern pro Minute. Für die Zeitschätzung."),
    "cut_accel_x": (None, "How fast the X axis speeds up when cutting, in mm/s². Too high: lost steps and crooked cuts.", "Wie schnell die X-Achse beim Schneiden beschleunigt, in mm/s². Zu hoch: Schrittverlust und schiefe Schnitte."),
    "cut_accel_y": (None, "How fast the Y axis speeds up when cutting, in mm/s². Too high: lost steps and crooked cuts.", "Wie schnell die Y-Achse beim Schneiden beschleunigt, in mm/s². Zu hoch: Schrittverlust und schiefe Schnitte."),
    "engrave_accel_x": (None, "Acceleration of the X axis when engraving, in mm/s².", "Beschleunigung der X-Achse beim Gravieren, in mm/s²."),
    "engrave_accel_y": (None, "Acceleration of the Y axis when engraving, in mm/s².", "Beschleunigung der Y-Achse beim Gravieren, in mm/s²."),
    "rapid_speed": ("rapid", "", ""),
    "corner_accuracy": (None, "How exactly corners are followed in millimetres. Smaller: slower in corners.", "Wie genau Ecken gefahren werden, in Millimetern. Kleiner: langsamer in Ecken."),
    "min_corner_speed": (None, "Slowest speed in sharp corners in millimetres per minute.", "Langsamste Geschwindigkeit in scharfen Ecken in Millimetern pro Minute."),
    "cut_speed_scale": (None, "Scales all cut speeds in percent (100 = as set in the layers).", "Skaliert alle Schneidgeschwindigkeiten in Prozent (100 = wie in den Ebenen eingestellt)."),
    "global_speed_scale": (None, "Scales all speeds in percent. Use it to slow the whole machine down.", "Skaliert alle Geschwindigkeiten in Prozent. Damit bremst du die ganze Maschine."),
    "api_port_enabled": (None, "Opens a fixed network port so other programs can talk to AxolBeam.", "Öffnet einen festen Netzwerkanschluss, über den andere Programme mit AxolBeam sprechen können."),
    "api_port": (None, "Port number of the access port (1024 to 65535).", "Nummer des Anschlusses (1024 bis 65535)."),
    "speed_units": (None, "Unit of every speed field (mm/s, mm/min, inch/s, inch/min). Stored speeds stay the same, only the display changes.", "Einheit aller Tempofelder (mm/s, mm/min, inch/s, inch/min). Gespeicherte Tempi bleiben gleich, nur die Anzeige ändert sich."),
    "link_units": (None, "Control Units and the design unit (mm / in) switch together.", "Control Units und Maßeinheit der Zeichnung (mm / in) schalten gemeinsam."),
}

# Attribute des Dialogs (keine Eintraege in .w)
DEVICE_ATTR_TIPS = {
    "name": (None, "Name of this device profile.", "Name dieses Geräteprofils."),
    "cb_metric": (None, "Whether the device expects metric or imperial numbers: Imperial sends G20 and coordinates and feed in inches.", "Ob das Gerät metrische oder imperiale Zahlen erwartet: Imperial schickt G20 und Koordinaten und Vorschub in Zoll."),
    "start_code": (None, "G-code that is put at the start of every job (e.g. $32=1 for laser mode).", "G-Code, der am Anfang jedes Auftrags steht (z. B. $32=1 für den Lasermodus)."),
    "end_code": (None, "G-code that is put at the end of every job (e.g. M5 for laser off).", "G-Code, der am Ende jedes Auftrags steht (z. B. M5 für Laser aus)."),
}


def apply_device_tips(dlg) -> None:
    for key, (gk, en, de) in DEVICE_TIPS.items():
        w = dlg.w.get(key)
        if w is None or w.toolTip():
            continue
        if gk and gtip(w, gk):
            continue
        if en:
            tip(w, en, de)
    for attr, (gk, en, de) in DEVICE_ATTR_TIPS.items():
        w = getattr(dlg, attr, None)
        if w is not None and not w.toolTip():
            tip(w, en, de)
    for key, rb in getattr(dlg, "origin_btns", {}).items():
        if not rb.toolTip():
            tip(rb, "The point of the work area where X and Y are zero, seen from the front.",
                "Der Punkt der Arbeitsfläche, an dem X und Y null sind, von vorn gesehen.")
    # Beschriftungen tragen den Tooltip ihres Feldes
    from PySide6.QtWidgets import QFormLayout
    for fl in dlg.findChildren(QFormLayout):
        for i in range(fl.rowCount()):
            lab, fld = fl.itemAt(i, QFormLayout.LabelRole), fl.itemAt(i, QFormLayout.FieldRole)
            if lab is not None and fld is not None and isinstance(lab.widget(), QLabel) and fld.widget() is not None:
                t = fld.widget().toolTip()
                if t:
                    lab.widget().setToolTip(t)
                    lab.widget().setProperty("en_tip", fld.widget().property("en_tip") or t)
