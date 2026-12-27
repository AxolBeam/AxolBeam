"""Short German descriptions of GRBL 1.1 error and alarm codes (own wording,
after the public GRBL 1.1 code tables)."""

ERRORS = {
    1: "G-Code-Wort ohne Buchstabe",
    2: "Zahlenwert fehlt oder ist ungültig",
    3: "$-Befehl unbekannt oder nicht unterstützt",
    4: "Negativer Wert, wo ein positiver nötig ist",
    5: "Referenzfahrt (Homing) ist nicht aktiviert",
    6: "Schrittimpuls kürzer als 3 µs",
    7: "Einstellungen im EEPROM ungültig, Standardwerte geladen",
    8: "$-Befehl nur im Ruhezustand (Idle) erlaubt",
    9: "G-Code gesperrt: Alarm oder Tür offen",
    10: "Soft-Limits brauchen aktiviertes Homing",
    11: "Zeile zu lang",
    12: "Schrittrate zu hoch",
    13: "Sicherheitstür offen",
    14: "Startblock-Zeile zu lang",
    15: "Jog-Ziel außerhalb des Arbeitsbereichs",
    16: "Jog-Befehl ungültig (kein = oder verbotener G-Code)",
    17: "Lasermodus braucht PWM-Ausgang",
    20: "Nicht unterstützter G-Code",
    21: "Mehrere G-Codes derselben Gruppe in einem Satz",
    22: "Vorschub nicht gesetzt",
    23: "Wert muss ganzzahlig sein",
    24: "Mehrere Befehle brauchen Achsenwörter",
    25: "G-Code-Wort doppelt im Satz",
    26: "Achsenwörter fehlen",
    27: "Zeilennummer ungültig",
    28: "Pflichtwert fehlt",
    29: "G59.x-Arbeitskoordinaten nicht unterstützt",
    30: "G53 nur mit G0 oder G1",
    31: "Achsenwörter ohne Verwendung",
    32: "G2/G3 braucht Achsen in der Ebene",
    33: "Bewegungsziel ungültig",
    34: "Bogen-Radius ungültig",
    35: "G2/G3 braucht Mittelpunkt (I/J/K)",
    36: "Nicht verwendete Wörter im Satz",
    37: "G43.1 nur entlang der Werkzeugachse",
    38: "Werkzeugnummer zu groß",
}

ALARMS = {
    1: "Hard-Limit ausgelöst: Endschalter berührt, Position verloren",
    2: "Soft-Limit: Ziel außerhalb des Arbeitsbereichs",
    3: "Reset während Bewegung: Position möglicherweise verloren",
    4: "Taster nicht im erwarteten Anfangszustand",
    5: "Taster nicht ausgelöst",
    6: "Homing durch Reset abgebrochen",
    7: "Homing: Tür während Fahrt geöffnet",
    8: "Homing: Endschalter beim Freifahren nicht freigegeben",
    9: "Homing: Endschalter nicht gefunden",
    10: "Homing: Endschalter beim zweiten Anfahren nicht gefunden",
}


def describe_error(code: int | None) -> str:
    return ERRORS.get(code or -1, "Unbekannter Fehler")


def describe_alarm(code: int | None) -> str:
    return ALARMS.get(code or -1, "Unbekannter Alarm")
