""
from __future__ import annotations

import re

from PySide6.QtWidgets import QComboBox, QLineEdit, QTableWidget, QWidget

from . import i18n_de

EXTRA = {
    # --- Menues und Leisten
    "Rotate 90° clockwise": "90° im Uhrzeigersinn drehen", "Rotate 90° counter-clockwise": "90° gegen den Uhrzeigersinn drehen",
    "Two-Point: auch skalieren": "Zwei-Punkte: auch skalieren", "Octagon": "Achteck", "Move": "Verschieben",
    "Bold": "Fett", "Italic": "Kursiv", "Tool Options": "Werkzeugoptionen",
    "Print and Cut (Assistent)": "Drucken und Schneiden (Assistent)", "Print and Cut": "Drucken und Schneiden",
    "Camera Print & Cut": "Kamera Drucken und Schneiden", "Kamera Print & Cut": "Kamera Drucken und Schneiden",
    "License Management": "Lizenzverwaltung", "Check for Updates": "Nach Updates suchen",
    "Save Background Capture": "Hintergrundbild speichern", "Undo History": "Verlauf",
    "Glossary": "Glossar (Funktionen und Begriffe)",
    "Absolute Coords": "Absolute Koordinaten", "User Origin": "Benutzer-Nullpunkt", "Current Position": "Aktuelle Position",
    # --- Dialogtitel und Dateidialoge
    "Open": "Öffnen", "Import": "Importieren", "Export": "Exportieren", "Save As": "Speichern unter",
    "Save G-code": "G-Code speichern", "Run GCode": "G-Code ausführen", "Save Package": "Projekt-Paket speichern",
    "Save As Template": "Als Vorlage speichern",
    "Device Cameras": "Gerätekameras", "File List": "Dateiliste", "Job Log": "Auftragsprotokoll",
    "Machine Settings": "Maschineneinstellungen", "Material Test": "Materialtest",
    "Optimization Settings": "Optimierungseinstellungen", "Rotary Setup": "Rotary-Einrichtung",
    "Boolean Assistant": "Boolean-Assistent", "Offset Shapes": "Versatz", "Create Bar Code": "Barcode erstellen",
    "Manage User Tools": "Eigene Werkzeuge verwalten", "Edit Camera": "Kamera bearbeiten",
    "Device Settings": "Geräteeinstellungen", "Cut Settings Editor": "Schnitteinstellungen",
    "Align to Workspace": "Am Arbeitsbereich ausrichten", "Calibrate Lens": "Linse kalibrieren",
    "Center Finder": "Mittelpunktsucher", "Auto-Join": "Automatisch verbinden", "Close Paths": "Pfade schließen",
    "Dock": "Andocken", "Convert to Bitmap": "In Bitmap umwandeln", "Find My Laser": "Laser suchen",
    "Material Library": "Materialbibliothek", "Art Library": "Formenbibliothek",
    "Art Library laden": "Formenbibliothek laden", "Art Library speichern": "Formenbibliothek speichern",
    "Edit Camera: ": "Kamera bearbeiten: ", "Align to Workspace: ": "Am Arbeitsbereich ausrichten: ",
    "Align to Workspace...": "Am Arbeitsbereich ausrichten...", "Calibrate Lens: ": "Linse kalibrieren: ",
    "Background": "Hintergrund", "Preset": "Voreinstellung", "Rename": "Umbenennen", "Distance:": "Abstand:",
    "Export Presets": "Voreinstellungen exportieren", "Import Presets": "Voreinstellungen importieren",
    "Export Scanning Offsets": "Scan-Offsets exportieren", "Import Scanning Offsets": "Scan-Offsets importieren",
    "Import calib.json": "calib.json importieren",
    # --- Seiten, Stege, Material
    "Add Page": "Seite hinzufügen", "Delete Page": "Seite löschen", "Rename Page": "Seite umbenennen", "Page": "Seite",
    "Add Tab": "Haltesteg hinzufügen", "Move Tab": "Haltesteg verschieben", "Remove Tab": "Haltesteg entfernen",
    "Assign Material": "Material zuweisen", "Unlink Material": "Material lösen", "Edit Material Setting": "Materialeinstellung bearbeiten",
    "Edit Border Setting": "Randeinstellung bearbeiten", "Edit Text Setting": "Texteinstellung bearbeiten",
    # --- Ebenen (Panel)
    "Layer": "Ebene", "Show": "Zeigen", "Layer Order": "Ebenenreihenfolge", "Disable all layers": "Alle Ebenen ausschalten",
    "Enable all layers": "Alle Ebenen einschalten", "Show all": "Alle zeigen", "Hide all": "Alle ausblenden",
    "Air on for all": "Luft für alle ein", "Air off for all": "Luft für alle aus", "Invert output": "Ausgabe umkehren",
    "Sort Cuts Last": "Schnitte zuletzt ausführen", "Output only this layer": "Nur diese Ebene ausgeben",
    "Show only this layer": "Nur diese Ebene zeigen", "Select all shapes in layer": "Alle Formen der Ebene wählen",
    "Flash shapes in layer": "Formen der Ebene blinken lassen", "Paste Layer Settings": "Ebenenwerte einfügen",
    "Cut Settings": "Schnitteinstellungen", "Image": "Bild", "Interval": "Intervall", "Name": "Name",
    "Dot Width Correction": "Punktbreiten-Korrektur", "Fill All Shapes at Once": "Alle Formen auf einmal füllen",
    "Fill Groups Together": "Gruppen zusammen füllen", "Fill Shapes Individually": "Formen einzeln füllen",
    "Start Pause Time": "Pause beim Start", "Power %": "Leistung %", "Speed mm/min": "Tempo mm/min",
    "Power Max": "Power Max", "Power Min": "Power Min", "Colors": "Farben", "Shape": "Form", "Camera": "Kamera",
    # --- Einstellungen
    "Units and Grids": "Einheiten und Raster", "Display": "Anzeige", "Import / Export": "Import / Export", "Snap to Grid": "Am Raster einrasten",
    "Snap to Objects": "An Objekten einrasten", "Use System Clipboard": "System-Zwischenablage nutzen",
    "Click Selection Tolerance (px)": "Klick-Toleranz bei Auswahl (px)", "Grid Contrast (%)": "Gitterkontrast (%)",
    "Grid Snap Distance": "Einrastabstand Gitter", "Grid Snap Distance (mm)": "Einrastabstand Gitter (mm)",
    "Object Snap Distance (px)": "Einrastabstand Objekte (px)", "Visual Grid Spacing": "Sichtbarer Gitterabstand",
    "Visual Grid Spacing (mm)": "Sichtbarer Gitterabstand (mm)", "Show Palette Button Labels": "Beschriftung der Palettenknöpfe zeigen",
    "Show full screen line cursor": "Fadenkreuz über das ganze Fenster zeigen",
    "Show work area center cross": "Mittelkreuz der Arbeitsfläche zeigen",
    "Switch to Select mode after drawing": "Nach dem Zeichnen zum Auswahlwerkzeug wechseln",
    "Cut Selected Graphics als Vorgabe": "Nur Auswahl schneiden als Vorgabe", "Use Selection Origin als Vorgabe": "Nullpunkt der Auswahl als Vorgabe",
    "Save Job Log": "Auftragsprotokoll speichern", "Font Size (pt)": "Schriftgröße (pt)",
    "Toolbar Icon Size (px)": "Symbolgröße der Leisten (px)", "Curve Quality (Anzeige, mm)": "Kurvenqualität (Anzeige, mm)",
    "Curve Tolerance (mm)": "Kurventoleranz (mm)", "DXF Auto-close tolerance (mm)": "DXF: Toleranz zum automatischen Schließen (mm)",
    "Group Imported Shapes": "Importierte Formen gruppieren", "Select Imported Shapes": "Importierte Formen auswählen",
    "Center Imported Shapes": "Importierte Formen zentrieren", "Allow Importing to Tool Layers": "Import auf Werkzeugebenen erlauben",
    "Enabled Mode(s): ": "Aktive Modi: ", "Default Overlay Image": "Standard-Overlay-Bild", "Preview Quality": "Vorschauqualität",
    # --- Geraete- und Maschineneinstellungen
    "Additional Settings": "Weitere Einstellungen", "Basic Settings": "Grundeinstellungen", "Dimensions / Units": "Maße / Einheiten",
    "Device": "Gerät", "Unit": "Einheit", "Arc tolerance": "Bogentoleranz", "Auto-Home on Startup": "Referenzfahrt beim Start",
    "Check for workpiece offsets on Connect": "Beim Verbinden auf Werkstück-Versätze prüfen",
    "Emit S Value With Every G1 Command": "S-Wert bei jedem G1-Befehl senden",
    "Enable 'Out of Bounds' Warning": "Warnung „Außerhalb des Bereichs“ einschalten", "Enable DTR signal": "DTR-Signal einschalten",
    "Enable G-code Clustering": "G-Code-Bündelung einschalten", "Enable Job Checklist": "Auftrags-Checkliste einschalten",
    "Enable Laser Fire Button": "Feuer-Knopf einschalten", "Enable Permanent API Access Port": "Dauerhaften API-Zugang einschalten",
    "Enable Permanent API Access Port (nur dieser Rechner)": "Dauerhaften API-Zugang einschalten (nur dieser Rechner)",
    "Enable Z Axis": "Z-Achse einschalten", "Enable pointer offset": "Zeiger-Versatz einschalten",
    "Fetch Settings on Connect": "Einstellungen beim Verbinden abrufen", "Frame Continuously": "Rahmen dauerhaft fahren",
    "From Bottom": "Von unten", "From Left": "Von links", "From Right": "Von rechts", "From Top": "Von oben",
    "Hard limits enable": "Hard-Limits einschalten", "Homing cycle enable": "Referenzfahrt (Homing) einschalten",
    "Homing direction invert": "Richtung der Referenzfahrt umkehren",
    "Homing switch pull-off distance": "Abstand zum Abrücken vom Endschalter",
    "Ignore out-of-bounds shapes": "Formen außerhalb des Bereichs ignorieren", "Initial Offset (mm)": "Anfangsversatz (mm)",
    "Invert limit pins": "Endschalter-Pins umkehren", "Invert probe pin": "Taster-Pin umkehren",
    "Invert step enable pin": "Schritt-Freigabe-Pin umkehren", "Laser On When Framing": "Laser beim Rahmen an",
    "Laser-mode enable": "Laser-Modus einschalten", "Line Shift (mm)": "Zeilenversatz (mm)",
    "Link Control and Design Units": "Einheiten von Steuerung und Zeichnung koppeln",
    "Maximum spindle speed (S max)": "Höchste Spindeldrehzahl (S max)", "Minimum spindle speed": "Niedrigste Spindeldrehzahl",
    "Optimize Z Moves": "Z-Bewegungen optimieren", "Override Buffer Size": "Puffergröße überschreiben",
    "Query regularly for laser position": "Laserposition regelmäßig abfragen", "Return to Finish Position": "Zur Endposition zurückfahren",
    "Reverse Z Direction": "Z-Richtung umkehren", "Save GCode": "G-Code speichern",
    "Save/Load Rotary Settings with Project Files": "Rotary-Einstellungen mit der Projektdatei speichern/laden",
    "Scanning Offset Adjust": "Scan-Offset-Anpassung", "Soft limits enable": "Soft-Limits einschalten",
    "Start G-code": "Start-G-Code", "Step direction invert": "Schrittrichtung umkehren", "Step idle delay": "Verzögerung im Leerlauf",
    "Step pulse invert": "Schrittimpuls umkehren", "Step pulse time": "Schrittimpulsdauer",
    "Swap X/Y Output to Laser": "X/Y-Ausgabe an den Laser vertauschen", "Use G0 Moves for Overscan": "G0-Fahrten für Überlauf nutzen",
    "X-axis acceleration": "X-Achse Beschleunigung", "Y-axis acceleration": "Y-Achse Beschleunigung", "Z-axis acceleration": "Z-Achse Beschleunigung",
    "X-axis maximum rate": "X-Achse Höchstgeschwindigkeit", "Y-axis maximum rate": "Y-Achse Höchstgeschwindigkeit",
    "Z-axis maximum rate": "Z-Achse Höchstgeschwindigkeit", "X-axis maximum travel": "X-Achse Höchstweg",
    "Y-axis maximum travel": "Y-Achse Höchstweg", "Z-axis maximum travel": "Z-Achse Höchstweg",
    "Maximum Speed X": "Höchstgeschwindigkeit X", "Maximum Speed Y": "Höchstgeschwindigkeit Y",
    # --- Kameras
    "Automatic (8 Marken, AxolBeam findet sie)": "Automatisch (8 Marken, AxolBeam findet sie)",
    "Manual (4 nummerierte Passmarken anklicken)": "Von Hand (4 nummerierte Passmarken anklicken)",
    "Create New Lens Calibration (Schachbrett, dauert ein paar Minuten)": "Neue Linsenkalibrierung erstellen (Schachbrett, dauert ein paar Minuten)",
    "Load From File (.lwcam einer gleichen Kamera)": "Aus Datei laden (.lwcam einer gleichen Kamera)",
    "Precalibrated Camera (keine Korrektur)": "Vorkalibrierte Kamera (keine Korrektur)",
    "Keine (Precalibrated / unkorrigiert)": "Keine (vorkalibriert / unkorrigiert)",
    "Update on connect (Foto nach Verbinden und Homing)": "Beim Verbinden aktualisieren (Foto nach Verbinden und Homing)",
    "Network Camera / HTTP Camera": "Netzwerkkamera / HTTP-Kamera", "Network Camera / RTSP": "Netzwerkkamera / RTSP",
    "USB Camera": "USB-Kamera", "Black and White": "Schwarzweiß", "Full Color": "Farbe",
    "Mirror Camera View": "Kameraansicht spiegeln", "Start here": "Hier starten",
    # --- Formen und Werkzeuge
    "Union (A + B)": "Vereinigung (A + B)", "Intersection (A und B)": "Schnittmenge (A und B)", "Boolean XOR": "Boolean XOR (Ausschluss)",
    "Rubber band": "Gummiband", "Rubber band outline": "Gummiband-Umriss", "Reverse": "Umkehren", "Resize Slots": "Schlitze anpassen",
    "Remove Mask": "Maske entfernen", "Apply Mask": "Maske anwenden", "Flip": "Spiegeln", "Resize": "Größe ändern",
    "Deform": "Verformen", "Warp": "Verzerren", "Wireframe": "Drahtgitter", "Current": "Aktuell",
    "Height %": "Höhe %", "Width %": "Breite %", "Spacing": "Abstand", "X Spacing": "Abstand X", "Y Spacing": "Abstand Y",
    "Total Height": "Gesamthöhe", "Total Width": "Gesamtbreite", "X Center": "Mitte X", "Y Center": "Mitte Y",
    "Object Diameter": "Objektdurchmesser", "Object Top": "Objekt oben", "Top Diameter": "Durchmesser oben",
    "Bottom Diameter": "Durchmesser unten", "Set First Target Position": "Erste Zielposition setzen",
    "Set Second Target Position": "Zweite Zielposition setzen", "Align Output": "Ausgabe ausrichten",
    "Auto-Advance (nach fertigem Auftrag und Save GCode)": "Automatisch weiterzählen (nach fertigem Auftrag und G-Code speichern)",
    "Offset Distance": "Versatz-Abstand", "Select resulting objects": "Ergebnisobjekte auswählen",
    "Font": "Schrift", "Save to File": "In Datei speichern", "Scale": "Skalierung",
}
for _k, _v in EXTRA.items():
    i18n_de.DE2.setdefault(_k, _v)       # eigene Eintraege ueberschreiben nichts, was schon uebersetzt ist

# Deutsche Originaltexte (Menues, Karten, Docks) -> Englisch, damit bei Sprache Englisch nichts Deutsches stehen bleibt
EN_OF = {
    "Zwei-Punkte: auch skalieren": "Two-Point: also scale", "Einrichtungsassistent": "Setup Wizard",
    "Custom GCode und Zusatzgeräte": "Custom GCode and Extra Devices", "Raspberry Pi einrichten": "Set up Raspberry Pi",
    "AxolBeam-Pi koppeln": "Pair AxolBeam Pi", "Unterbrochenen Auftrag fortsetzen": "Resume Interrupted Job",
    "Farbe der Ebene: die Formen wandern mit ihren Einstellungen auf diese Farbe": "Layer colour: the shapes move to this colour with their settings",
    "Entzerrtes Bild fortlaufend unter die Arbeitsfläche legen": "Keep the straightened image continuously under the work area",
    "X/Y oben unter einem Namen speichern": "Save X/Y above under a name",
    "Bezugspunkt: Auf welche Stelle der Form sich X und Y beziehen.": "Anchor point: the spot of the shape that X and Y refer to.",
    "Kein Bild-in-Bild": "No picture-in-picture", "unten rechts": "bottom right", "unten links": "bottom left",
    "oben rechts": "top right", "oben links": "top left",
    "Linsenkorrektur anwenden. Übersichtskamera: Draufsicht der Arbeitsfläche.": "Apply lens correction. Overview camera: top view of the work area.",
    "Laserposition anzeigen (Fadenkreuz)": "Show laser position (crosshair)",
    "Zeichnet ein rotes Fadenkreuz (je eine Linie quer und senkrecht über das ganze Bild) auf die Stelle, an der der Laser gerade arbeitet. Kopfkamera mit Kalibrierung: Laserpunkt = Bildmitte abzüglich Kamera-Versatz. Übersichtskamera (entzerrt): aktuelle Kopfposition der Maschine. Sonst: Bildmitte.":
        "Draws a red crosshair (one line across and one down the whole image) at the spot where the laser is working. Head camera with calibration: laser point = image centre minus camera offset. Overview camera (straightened): current head position of the machine. Otherwise: image centre.",
    "Kamera hinzufügen": "Add camera",
    "0 = normales Video; > 0 = Zeitraffer, ein Bild alle n Sekunden": "0 = normal video; > 0 = time-lapse, one picture every n seconds",
    "Rahmen (Rechteck)": "Frame (rectangle)", "Rahmen (Umriss)": "Frame (outline)", "Nur Auswahl": "Selection only",
    "Effekte reduzieren": "Reduce Effects", "Nur eine offen": "Only one open", "Anordnung zurücksetzen": "Reset layout", "Effekte": "Effects", "Modus-Effekte auf der Arbeitsfläche": "Mode Effects on Work Area", "Nach dem Zeichnen zurück zum Auswahlwerkzeug": "Return to Select tool after drawing",
    "Vergrößern": "Zoom In", "Fußleiste": "Footer", "Einpassen": "Fit", "Rahmen": "Frame", "Karten": "Cards",
    "Schneidtabelle übernehmen": "Apply cut table", "Hinzufügen": "Add", "Einfügen": "Insert", "Löschen": "Delete",
    "Laden": "Load", "Speichern": "Save", "Fenster öffnen": "Open window", "Marken mit Kamera finden und ausrichten":
    "Find marks with the camera and align", "Zwei Marken im Dokument setzen, dann findet die Kopfkamera die Passmarken auf dem Werkstück.":
    "Place two marks in the document, then the head camera finds the registration marks on the workpiece.",
    "Werte aus Plattenstärke": "Values from plate thickness", "Materialwerte": "Material values",
    "Bett-Null hier setzen": "Set bed zero here", "Vor jedem Start neu antasten": "Probe again before every start",
    "▾  GERÄTESTEUERUNG": "▾  DEVICE CONTROL", "GERÄTESTEUERUNG": "DEVICE CONTROL", "Kopf vorher auf die Foto-Position fahren": "Move head to the photo position first",
    "Kamerahöhe & Lage": "Camera height & pose", "Foto-Position": "Photo position", "nur in der Breite stauchen": "Squash width only",
    "Stärke": "Thickness", "Referenz: keine gültige Messung": "Reference: no valid measurement", "Überlappung": "Overlap",
    "Übersicht (4K) ★": "Overview (4K) ★", "Keine Auswahl": "No selection", "Während des Auftrags": "During the job",
    "Aufnahme": "Capture", "Fläche (gravieren)": "Fill (engrave)", "Bild": "Image", "Linie (gravieren)": "Line (engrave)", "Linie (Gravur)": "Line (engrave)",
    "Offset Fill (gravieren)": "Offset Fill (engrave)", "Schneiden": "Cut", "Material erkennen": "Detect material",
}
EN_OF.update({
    "Nullpunkt": "Origin", "Referenz": "Home", "Weiter": "Resume", "Stopp": "Stop", "STOPP": "STOP",
    "Rahmen (Rechteck)": "Frame (Rectangle)", "Rahmen (Umriss)": "Frame (Outline)", "Nur Auswahl": "Selection only",
    "BEFEHLSLEISTE": "COMMAND BAR", "Keine Kamera eingerichtet": "No camera set up", "kein Bild": "no picture",
    "PAUSE": "PAUSED", "LÄUFT": "RUNNING", "Rest": "Left", "Lauf-Modus beim Start": "Run mode on start",
    "Verkleinern": "Zoom Out",
})
_EN_RE = [(re.compile(r"^(\d+) Formen gewählt \(gemeinsame Werte\)$"), r"\1 shapes selected (common values)")]


def en_of(text: str) -> str:
    """Englische Fassung eines deutschen Originaltexts (unveraendert, wenn unbekannt)."""
    if not text:
        return text
    plain = text.replace("&", "")
    for variant in (plain, plain.rstrip(".").rstrip("…").strip()):
        if variant in EN_OF:
            return EN_OF[variant] + plain[len(variant):]
    for rx, rep in _EN_RE:
        if rx.match(plain):
            return rx.sub(rep, plain)
    return text


EN_OF.update({
    "Lasersteuerung": "Laser Control", "Kamerabild holen": "Read photo", "LASERSTEUERUNG": "LASER CONTROL",
    "Keine Übersichtskamera eingerichtet: Fenster > Kameras / Overlays": "No overview camera set up: Window > Cameras / Overlays",
})


_orig_de = i18n_de.de
_SEP = re.compile(r"^(?P<head>[^:–]+?)(?P<sep>\s*[:–]\s+|:)(?P<rest>.+)$")


def de(text: str) -> str:
    r = _orig_de(text)
    if r != text or not text:
        return r
    m = _SEP.match(text)
    if m:
        h = m.group("head").strip()
        hr = _orig_de(h)
        if hr != h:
            return hr + m.group("sep") + m.group("rest")
    return text


i18n_de.de = de

# --- Auswahllisten (mit Daten) und Platzhalter mituebersetzen
_orig_tw = i18n_de.translate_widgets


def _english_pass(root: QWidget) -> None:
    """Bei Englisch: deutsche Originaltexte (Karten, Docks) durch ihre englische Fassung ersetzen."""
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QGroupBox, QLabel
    for w in root.findChildren(QWidget):
        try:
            if isinstance(w, (QAbstractButton, QLabel)) and not (isinstance(w, QLabel) and w.textFormat() == 3):
                t = w.text()
                n = en_of(t)
                if n != t:
                    w.setText(n)
            elif isinstance(w, QGroupBox):
                n = en_of(w.title())
                if n != w.title():
                    w.setTitle(n)
            elif isinstance(w, QComboBox):
                for i in range(w.count()):
                    n = en_of(w.itemText(i))
                    if n != w.itemText(i) and w.itemData(i) is not None:
                        w.setItemText(i, n)
            elif isinstance(w, QAbstractSpinBox) and w.specialValueText():
                n = en_of(w.specialValueText())
                if n != w.specialValueText():
                    w.setProperty("de_special", w.specialValueText())
                    w.setSpecialValueText(n)
        except Exception:  # noqa: BLE001
            continue


def translate_widgets(root: QWidget, code: str) -> None:
    _orig_tw(root, code)
    if code == "en":
        _english_pass(root)
    for w in root.findChildren(QWidget):
        try:
            if code == "de" and w.property("de_special"):
                w.setSpecialValueText(w.property("de_special"))
                w.setProperty("de_special", None)
            if isinstance(w, QComboBox):
                for i in range(w.count()):
                    if w.itemData(i) is None:       # ohne Daten kann der Code den Text vergleichen: nicht anfassen
                        continue
                    key = f"en_item{i}"
                    en = w.property(key)
                    if en is None:
                        en = w.itemText(i)
                        w.setProperty(key, en)
                    new = de(en) if code == "de" else en
                    if w.itemText(i) != new:
                        w.setItemText(i, new)
            elif isinstance(w, QLineEdit) and w.placeholderText():
                en = w.property("en_ph")
                if en is None:
                    en = w.placeholderText()
                    w.setProperty("en_ph", en)
                new = de(en) if code == "de" else en
                if w.placeholderText() != new:
                    w.setPlaceholderText(new)
            elif isinstance(w, QTableWidget):
                for i in range(w.columnCount()):
                    it = w.horizontalHeaderItem(i)
                    if it is None or not it.text():
                        continue
                    key = f"en_col{i}"
                    en = w.property(key)
                    if en is None:
                        en = it.text()
                        w.setProperty(key, en)
                    new = de(en) if code == "de" else en
                    if it.text() != new:
                        it.setText(new)
        except Exception:  # noqa: BLE001 - nie wegen einer Beschriftung das Fenster stoeren
            continue


i18n_de.translate_widgets = translate_widgets


# ============================================================================ Nachtrag Funktionstest Glas-Oberfläche
# Deutsch: englische Originale, die in den Dialogen/Karten noch ohne Übersetzung standen
i18n_de.DE2.update({
    "Auto-save Interval (Minuten, 0 = aus)": "Automatisch speichern alle (Minuten, 0 = aus)",
    "Shape Move Increments (mm, Pfeiltaste; Strg /5, Umschalt x4)":
        "Schrittweite beim Verschieben (mm, Pfeiltaste; Strg /5, Umschalt x4)",
    "Enable $J Jogging": "$J-Jogging einschalten", "Automatic": "Automatisch",
    "Line (engrave)": "Linie (Gravur)", "Fill (engrave)": "Fläche (gravieren)",
    "Offset Fill (engrave)": "Offset Fill (gravieren)", "Reference: no valid measurement": "Referenz: keine gültige Messung",
    "Lines per Inch / DPI = 25,4 / Line Interval": "Linien pro Zoll / DPI = 25,4 / Linienabstand",
    "Everything of the Laser panel: Start, Frame, G-code, Start From, Job Origin, connection, Job Options and Material.":
        "Alles aus dem Laser-Bereich: Start, Rahmen, G-Code, Start von, Auftragsnullpunkt, Verbindung, Auftragsoptionen "
        "und Material.",
    "Everything of the Move panel: saved positions, Go to position, Z steps, speeds, Continuous Jog, Set Origin, "
    "Fire and the job adjustments.":
        "Alles aus dem Bewegen-Bereich: gespeicherte Positionen, Position anfahren, Z-Schritte, Tempo, "
        "Continuous Jog, Set Origin, Fire und die Auftragsanpassungen.",
})

# Englisch: deutsche Originale (Tooltips der Karten, Materialfeld, Assistenten) -> englische Fassung
EN_OF.update({
    "Ebene nach oben (früher ausgeben)": "Move layer up (output earlier)",
    "Ebene nach unten (später ausgeben)": "Move layer down (output later)",
    "Kopierte Werte auf diese Ebene übertragen": "Paste the copied values onto this layer",
    "Ebene samt Formen löschen (Shift: ohne Rückfrage)": "Delete the layer with its shapes (Shift: no confirmation)",
    "Doppelklick: Cut Settings Editor (Kerf, Brücken, Overcut ...)\nShift+Klick: alle Formen der Ebene wählen; "
    "Ziehen: Reihenfolge":
        "Double-click: Cut Settings Editor (Kerf, tabs, overcut ...)\nShift+click: select all shapes of the layer; "
        "drag: order",
    "Was die Ebene tut. Daraus folgen Fokus/Z und Linie oder Fläche:\nSchneiden: Fokus ins Material, je Durchgang "
    "tiefer\nLinie / Fläche: Fokus auf der Oberfläche":
        "What the layer does. Focus/Z and line or fill follow from it:\nCut: focus into the material, deeper with "
        "each pass\nLine / Fill: focus on the surface",
    "Speed, Power und Durchgänge aus der Schneidtabelle für die eingetragene Stärke":
        "Speed, power and passes from the cut table for the entered thickness",
    "Geräteeinstellungen (Rechtsklick: Ports neu lesen)": "Device settings (right-click: re-read ports)",
    "Gerät (Profil) wählen: Arbeitsfläche, Ursprung, Kameras und Makros wechseln mit":
        "Choose the device (profile): work area, origin, cameras and macros change with it",
    "Sicherheitsgrenze: keine Ebene lasert stärker als dieser Wert":
        "Safety limit: no layer burns stronger than this value",
    "Plattenstärke, mit dem Messschieber gemessen": "Plate thickness, measured with calipers",
    "Schneidtabelle je Plattenstärke, Startwerte fürs Gravieren, Taststift":
        "Cut table per plate thickness, start values for engraving, probe",
    "Fester Z-Bezug: Bett-Höhe einmal von Hand setzen;\nFokus = Bett + Plattenstärke. Ungültig nach Homing, Alarm "
    "oder Abbruch.":
        "Fixed Z reference: set the bed height by hand once;\nfocus = bed + plate thickness. Invalid after homing, "
        "alarm or abort.",
    "Referenzmessung wie dein Engrave-Makro: Taststift auf die Platte ($HZ),\nX/Y homen, Fokus auf die Oberfläche. "
    "Alle Z-Werte gehen von hier aus.":
        "Reference measurement like your engrave macro: probe onto the plate ($HZ),\nhome X/Y, focus onto the "
        "surface. All Z values start from here.",
    "Aus: es gilt die letzte Messung. Ohne gültige Messung fragt Start nach.":
        "Off: the last measurement applies. Without a valid measurement Start asks.",
    "Referenz: keine Messung": "Reference: no measurement",
    "Aktuelle Kopfposition in X/Y übernehmen": "Take the current head position as X/Y",
    "Fahren, solange der Knopf gedrückt ist ($J=, Abbruch beim Loslassen)":
        "Move while the button is held ($J=, cancels on release)",
    "Laser an, solange gedrückt (nur wenn im Gerät erlaubt; über 5 % gesperrt)":
        "Laser on while held (only if allowed in the device; blocked above 5 %)",
})
_EN_RE.append((re.compile(r"^Ebene (C\d+): Auswahl auf diese Ebene legen$"), r"Layer \1: move the selection onto this layer"))
_EN_RE.append((re.compile(r"^Plattenstärke (\d+(?:[.,]\d+)?) mm$"), r"Plate thickness \1 mm"))

_prev_tw = i18n_de.translate_widgets


def translate_widgets(root: QWidget, code: str) -> None:  # noqa: F811 - bewusst: um Tooltips erweitert
    """Wie zuvor; bei Englisch zusätzlich deutsche Tooltips (Karten) auf ihre englische Fassung bringen."""
    _prev_tw(root, code)
    if code != "en":
        return
    for w in root.findChildren(QWidget):
        try:
            tt = w.toolTip()
            if tt:
                n = en_of(tt)
                if n != tt:
                    w.setToolTip(n)
        except Exception:  # noqa: BLE001
            continue


i18n_de.translate_widgets = translate_widgets



i18n_de.DE2.update({
    "Frame (Rectangle)":
        "Rahmen (Rechteck)",
    "Frame (Outline)":
        "Rahmen (Umriss)",
    "Updates and License":
        "Updates und Lizenz",
    "Toolbars":
        "Werkzeugleisten",
    # <<FL-DE-END>>
})

for _i in range(0, 100):
    EN_OF[f"Ebene C{_i:02d}: Auswahl auf diese Ebene legen"] = f"Layer C{_i:02d}: move the selection onto this layer"

EN_OF.update({
    "Kamera hinzufügen …": "Add camera …", "Übersicht (4K)": "Overview (4K)",
    "Variable Text: der Text ist ein Ausdruck (Serial Number 0ddd, Date/Time dd.MM.yyyy,\nMerge/CSV %0 %1, Cut Setting p s). Zähler und CSV: Fenster > Variabler Text":
        "Variable Text: the text is an expression (Serial Number 0ddd, Date/Time dd.MM.yyyy,\nMerge/CSV %0 %1, Cut Setting p s). Counter and CSV: Window > Variable Text",
})

EN_OF.update({
    "Materialwerte beim Start": "Material values at start",
    "Welche Werte sollen für den Auftrag gelten?": "Which values should apply to the job?",
    "Ebene": "Layer", "Eingestellt": "Set", "Bibliothek": "Library", "Aktion": "Action",
    "kein Eintrag": "no entry",
    "Eingestellte Werte behalten": "Keep the set values",
    "Werte aus der Bibliothek nehmen": "Take the values from the library",
    "Eingestellte Werte als neuen Bibliothekseintrag speichern": "Save the set values as a new library entry",
    "Nicht mehr fragen": "Do not ask again",
    "Fokus": "Focus",
    "Ist der Fokus schon auf das Material eingestellt?": "Is the focus already set to the material?",
    "Ja, Fokus passt": "Yes, focus is right",
    "Jetzt messen (Antasten)": "Measure now (probe)",
    "Abbrechen": "Cancel",
    "Bibliothek nicht gespeichert: ": "Library not saved: ",
})

# --- Einrichtungsassistent: Verbindungsart und Kopfkamera einmessen
EN_OF.update({
    "Verbindungsart": "Connection type", "Kopfkamera einmessen": "Calibrate head camera",
    "Wie soll der Laser verbunden werden?": "How should the laser be connected?",
    "Per USB direkt am PC": "Connect directly via USB",
    "Per WLAN über einen Raspberry Pi": "Connect via Wi-Fi using a Raspberry Pi",
    "WLAN geht später mit einem Raspberry Pi (Laser-Werkzeuge, Raspberry Pi einrichten).":
        "You can set up Wi-Fi later under Laser Tools → Set up Raspberry Pi.",
    "WLAN über Raspberry Pi": "Wi-Fi via Raspberry Pi",
    "Empfohlen: Raspberry Pi 4 oder 5, SD-Karte ab 16 GB, Netzteil, USB-Kabel zum Laser, optional USB-Kameras; WLAN-Zugangsdaten bereithalten. Der Pi lässt sich auch später zulegen: du kannst jetzt per USB einrichten und den Pi nachrüsten.":
        "Recommended: Raspberry Pi 4 or 5, SD card from 16 GB, power supply, USB cable to the laser, optionally USB cameras; have your Wi-Fi credentials ready. You can get the Pi later: set up by USB now and add the Pi afterwards.",
    "Raspberry Pi einrichten …": "Set up Raspberry Pi …", "Pi koppeln …": "Pair Pi …",
    "Schreibt die SD-Karte und richtet den Pi als AxolBeam-Pi ein.": "Writes the SD card and sets up the Pi as a AxolBeam Pi.",
    "Sucht den eingerichteten Pi im Netzwerk und koppelt ihn mit dem 6-stelligen Code.":
        "Finds the set-up Pi in the network and pairs it with the 6-digit code.",
    "Die Kopfkamera wird einmal eingemessen: Der Laser brennt zwei kleine Kreuze in ein Probestück, die Kamera fotografiert sie, und AxolBeam berechnet daraus den Versatz zum Laserpunkt. Optional, geht auch später.":
        "The head camera is calibrated once: the laser burns two small crosses into a test piece, the camera photographs them and AxolBeam calculates the offset to the laser spot. Optional, can be done later.",
    "Ablauf: 1. Probestück einlegen und die Kreuze brennen (nur nach deiner Bestätigung, mit kleiner Leistung). 2. Den Kopf über die Kreuze fahren. 3. Foto aufnehmen: die Kreuze werden automatisch erkannt, der Versatz berechnet und gespeichert. Erst wenn der Kopf nach dem Foto sicher über den Kreuzen steht, ist der Versatz brauchbar.":
        "Steps: 1. Insert a test piece and burn the crosses (only after your confirmation, at low power). 2. Move the head over the crosses. 3. Take the photo: the crosses are found automatically, the offset is calculated and saved.",
    "Kreuz A  X": "Cross A  X", "Kreuz A  Y": "Cross A  Y",
    "Kreuz B rechts von A im Abstand": "Cross B right of A at a distance of",
    "1. Kreuze brennen …": "1. Burn crosses …", "2. Kopf über die Kreuze fahren": "2. Move head over the crosses",
    "Fährt den Kopf (ohne Laser) so, dass die Mitte zwischen A und B in der Bildmitte liegt.":
        "Moves the head (laser off) so that the middle between A and B is in the image centre.",
    "3. Foto aufnehmen und Kreuze erkennen": "3. Take photo and find crosses",
    "Kreuze brennen": "Burn crosses",
    "Der Laser brennt zwei kleine Kreuze in ein Probestück. Probestück einlegen, Schutzbrille, Haube zu.":
        "The laser burns two small crosses into a test piece. Insert the test piece, wear safety glasses, close the lid.",
    "Kein Kamerabild erhalten.": "No camera image received.",
    "Die Kreuze wurden im Foto nicht gefunden. Kopf näher über die Kreuze fahren, für gleichmäßiges Licht sorgen und noch einmal versuchen.":
        "The crosses were not found in the photo. Move the head closer over the crosses, make sure the light is even and try again.",
    "Brennen ist hier nicht möglich (kein Hauptfenster).": "Burning is not possible here (no main window).",
})

# --- Einlinienschriften (SHX / Hershey)
EN_OF.update({
    "SHX-Schrift laden …": "Load SHX font …",
    "Lädt eine AutoCAD-Einlinienschrift (.shx) und legt sie im Benutzerordner (~/.laserwerk/fonts/) ab. Sie erscheint danach in der Schriftliste mit \"(Einlinie)\".":
        "Loads an AutoCAD single-line font (.shx) and stores it in the user folder (~/.laserwerk/fonts/). It then appears in the font list marked \"(Einlinie)\" (single line).",
    "SHX-Schrift laden": "Load SHX font",
    "AutoCAD-Schriften (*.shx)": "AutoCAD fonts (*.shx)",
    "Die Schrift konnte nicht geladen werden: ": "The font could not be loaded: ",
    "Text in Einlinienschrift wird als offene Pfade (Mittellinie) gespeichert, nicht mehr als Text":
        "Text in a single-line font is saved as open paths (centre line), no longer as text",
})

# ============================================================================ Paket A: Rampe, Flood Fill, Trace
i18n_de.DE2.update({
    "Ramp Length": "Ramp Length (Auslauf)",
    "Center Line Trace": "Mittellinie nachzeichnen",
    "Sketch Trace": "Skizze nachzeichnen",
    "Clear Boundary": "Begrenzung löschen",
    "Ramp Length: the laser power slopes from Min Power at the edge to full power this far "
    "inside (hole edges; with Ramp Outer Edge also the outer edges).":
        "Ramp Length: Die Laserleistung steigt von Min Power am Rand bis zur vollen Leistung in diesem "
        "Abstand nach innen (Kanten von Löchern; mit Ramp Outer Edge auch die Außenkanten).",
    "Flood Fill: the fill follows neighbouring rows so the head crosses less blank space.":
        "Flood Fill: Die Füllung folgt benachbarten Zeilen, damit der Kopf weniger über leere Fläche fährt.",
})

# ============================================================================ Paket B: Schrift-Favoriten, Rechts-nach-links
i18n_de.DE2.update({
    "Add to favorites": "Zu Favoriten hinzufügen",
    "Remove from favorites": "Aus Favoriten entfernen",
    "Open Font Manager...": "Schriften verwalten...",
    "Font Manager": "Schriften verwalten",
    "Search fonts": "Schriften suchen",
    "Favorite": "Favorit",
    "Show font": "Schrift einblenden",
    "Hide font": "Schrift ausblenden",
    "Favorites": "Favoriten",
    "Recent": "Zuletzt benutzt",
    "Active": "Aktiv",
    "Inactive": "Inaktiv",
    "True Type": "TrueType",
})

# ============================================================================ Paket D: Ruida-Dateiausgabe
i18n_de.DE2.update({
    "Save as Ruida file (untested)...": "Als Ruida-Datei speichern (ungetestet) ...",
})

# ============================================================================ Paket C: Geräteeinheiten, Control Units
i18n_de.DE2.update({
    "Speed (mm/min)": "Tempo (mm/min)",
    "Speed (inch/s)": "Tempo (Zoll/s)",
    "Speed (inch/min)": "Tempo (Zoll/min)",
})


EN_OF.update({
    "Schärfe einstellen": "Set focus",
    "Ist der Laser schon auf die Höhe deines Materials scharf gestellt?": "Is the laser already focused at the height of your material?",
    "Der Abstand zwischen Linse und Material entscheidet, wie fein und tief der Strahl schneidet. „Jetzt messen“ lässt den Kopf in Z-Richtung (auf und ab) kurz die Oberfläche antasten.":
        "The distance between lens and material decides how fine and deep the beam cuts. “Measure now” lets the head probe the surface briefly in Z (up and down).",
    "Ja, passt schon": "Yes, it is fine",
    "Jetzt messen": "Measure now",
    "Drei kleine Passmarken ins Material brennen? So kannst du nach einem Abbruch das Werkstück genau wieder hinlegen und weitermachen.":
        "Burn three small marks into the material? After an abort you can put the workpiece back exactly and continue.",
    "Die Passmarken sind 6 mm neben den Teilen und brennen schwach (8 % Leistung). Dort muss noch Material sein.":
        "The marks sit 6 mm beside the parts and burn weakly (8 % power). There must still be material there.",
    "Antwort merken (zurücksetzen: Einstellungen > Editor)": "Remember answer (reset: Settings > Editor)",
    "Laserpunkt (halten)": "Laser point (hold)",
    "Laserpunkt": "Laser point",
    "Der Laser strahlt mit %s %%, solange du den Knopf gedrückt hältst. Schutzbrille aufsetzen, Haube schließen, nichts Brennbares unter dem Kopf. Jetzt freigeben?":
        "The laser shines at %s %% as long as you hold the button. Put on safety glasses, close the lid, nothing flammable under the head. Enable now?",
    "Zurücksetzen": "Reset",
})
EN_OF.update({" % der Maximalleistung": " % of max power"})
i18n_de.DE2.update({"Scan Angle": "Scanwinkel", "Angle Increment": "Winkelschritt", "Halftone Angle": "Rasterwinkel"})
i18n_de.DE2.update({
    "Lines per Inch": "Linien pro Zoll", "Cells per Inch": "Zellen pro Zoll", "Overscanning": "Überfahren (Overscan)",
    "Fast Whitespace Scan": "Schneller Leerstellen-Scan", "CNC Machine": "CNC-Maschine",
    "Machine Coordinates": "Maschinenkoordinaten", "Relative Z Moves Only": "Z nur relativ fahren",
})
EN_OF.update({"Alle zu": "Fold all"})
EN_OF.update({
    "Allgemein": "Common", "Versatzfüllung": "Offset Fill", "Versatzfüllung (gravieren)": "Offset Fill (engrave)",
    "Schwellwert": "Threshold", "Geordnet": "Ordered", "Zeitungsraster": "Newsprint", "Halbton": "Halftone",
    "Skizze": "Sketch", "Graustufen": "Grayscale",
})
EN_OF.update({"Füllen": "Fill"})
EN_OF.update({"Referenzfahrt ($H)": "Homing ($H)"})
i18n_de.DE2.update({"Custom GCode und Zusatzgeräte...": "Eigener G-Code und Zusatzgeräte...",
                    "Custom GCode und Zusatzgeräte": "Eigener G-Code und Zusatzgeräte"})
EN_OF.update({"MATERIAL": "MATERIAL"})
EN_OF.update({
    "Werkstück erkennen und andeuten": "Detect workpiece and outline it",
    "Ansicht auf das Werkstück begrenzen": "Limit the view to the workpiece",
    "Nach jedem Foto sucht AxolBeam das Werkstück und zeichnet es leicht als gestrichelten Umriss auf die Arbeitsfläche. Es ist nur eine Hilfe und wird nie gelasert.":
        "After every photo AxolBeam looks for the workpiece and draws it lightly as a dashed outline on the work area. It is only an aid and is never burnt.",
    "Zeigt und scrollt nur den Bereich um das erkannte Werkstück statt der ganzen Arbeitsfläche. Ohne erkanntes Werkstück bleibt die ganze Fläche.":
        "Shows and scrolls only the area around the detected workpiece instead of the whole work area. Without a detected workpiece the whole area stays.",
})


def _pair(d):
    """English key -> German text (DE2) and German text -> English (EN_OF), in one go."""
    for en, de in d.items():
        i18n_de.DE2[en] = de
        EN_OF.setdefault(de, en)


_pair({
    "Not connected": "Nicht verbunden", "Homed": "Homefahrt erledigt", "Not homed": "Homefahrt fehlt",
    "Z set": "Z gemessen", "Z not set": "Z nicht gemessen",
    "Homed: the head found the limit switches, so the work area position is known (button Reference). Z set: the "
    "material height was measured, so focus is right (button Measure Z height).":
        "Homefahrt erledigt: der Kopf hat die Endschalter gefunden, die Position auf der Arbeitsfläche ist bekannt "
        "(Knopf Referenz). Z gemessen: die Materialhöhe wurde gemessen, der Fokus stimmt (Knopf Z-Höhe messen).",
    "Hold to fire": "Fire (halten)", "Laser fire": "Laser-Fire",
    "Power of Fire in percent of the maximum. Standard 0.5 %.":
        "Leistung von Fire in Prozent des Maximums. Standard 0,5 %.",
    "Click selects the layer and its drawings. The arrow at the right unfolds the settings. Double click opens the "
    "Cut Settings Editor. Shift+click selects all shapes of the layer. Right click: more actions.":
        "Klick wählt die Ebene und ihre Zeichnungen aus. Der Pfeil rechts klappt die Einstellungen auf. Doppelklick "
        "öffnet den Schnitt-Einstellungs-Editor. Umschalt+Klick wählt alle Formen der Ebene. Rechtsklick: mehr.",
    "Unfold or fold the settings of this layer.": "Einstellungen dieser Ebene auf- oder zuklappen.",
    "Passes: how often the layer is traced.": "Durchgänge: wie oft die Ebene abgefahren wird.",
    "Air Assist for this layer.": "Air Assist für diese Ebene.",
    "Double click to type the value.": "Doppelklick: Wert eintippen.",
    "(off)": "(aus)", "outward": "nach außen", "inward": "nach innen",
    "Value": "Wert",
})


_pair({"Enable the laser button?": "Lasertaste freigeben?",
       "Schutzbrille tragen. Der Laser strahlt mit %s %%, solange du den Knopf hältst.":
       "Schutzbrille tragen. Der Laser strahlt mit %s %%, solange du den Knopf hältst."})
_pair({"Fire 5 s": "Laser 5 s", "Off (%d s)": "Aus (%d s)",
       "Wear safety goggles. The next click starts the laser at %s %% for 5 seconds. Click again to stop early.":
       "Schutzbrille tragen. Der nächste Klick schaltet den Laser mit %s %% für 5 Sekunden ein. "
       "Erneut klicken zum Ausschalten."})
_pair({"Scan": "Scannen",
       "No overview camera. The head camera travels over the whole work area and puts the pictures together. "
       "The laser head moves. Scan now?":
       "Keine Übersichtskamera. Die Kopfkamera fährt den ganzen Arbeitsbereich ab und setzt die Bilder zusammen. "
       "Der Laser bewegt sich dabei. Jetzt scannen?",
       "Head camera not aligned yet: Window > Cameras / Overlays":
       "Kopfkamera noch nicht ausgerichtet: Fenster > Kameras / Overlays",
       "Second camera small": "Zweite Kamera klein", "Straightened": "Entzerrt", "Design": "Entwurf",
       "Time-lapse": "Zeitraffer", "Add camera …": "Kamera hinzufügen …"})
_pair({"Z reference": "Z-Referenz", "Measure here": "Hier messen",
       "Move the head over the spot where it should measure.":
       "Fahre den Kopf über die Stelle, an der gemessen werden soll.",
       "Move with the arrows of the laser control. Then \"Measure here\": the probe touches the material surface.":
       "Mit den Pfeilen der Lasersteuerung fahren. Dann „Hier messen“: der Taststift tastet die Materialoberfläche an.",
       "Z reference: AxolBeam asks you to move the head over the spot to measure, then the Z probe touches the "
       "material surface there, so the focus height is known.":
       "Z-Referenz: AxolBeam bittet dich, den Kopf über die Messstelle zu fahren. Dann tastet der Taststift dort die "
       "Materialoberfläche an, damit die Fokushöhe stimmt.",
       "Z / FOCUS": "Z / FOKUS", "Plate thickness": "Materialstärke", "Library": "Bibliothek",
       "Own values": "Eigene Werte", "Z offset": "Z-Versatz", "Z step per pass": "Z-Schritt je Durchgang",
       "cutting": "Schneiden", "engraving, no allowance": "Gravur, ohne Zuschlag",
       "Z automatic is off: the head stays at its height.": "Z automatisch ist aus: der Kopf bleibt auf seiner Höhe.",
       "Focus below the surface per pass (%s): %s": "Fokus unter der Oberfläche je Durchgang (%s): %s",
       "How deep the laser focuses for this layer. Cutting: from the plate thickness after the Z reference, a little "
       "deeper with every pass. Engraving: on the measured surface.":
       "Wie tief der Laser bei dieser Ebene fokussiert. Schneiden: aus der Materialstärke nach der Z-Referenz, mit "
       "jedem Durchgang etwas tiefer. Gravur: auf der gemessenen Oberfläche.",
       "Thickness of the plate, for the whole job. Type it in, or pick a material from the library on the right. If "
       "it is missing, AxolBeam asks at the start.":
       "Stärke der Platte, für den ganzen Auftrag. Eintippen oder rechts ein Material aus der Bibliothek wählen. Fehlt "
       "sie, fragt AxolBeam beim Start.",
       "Material from the Material Library: its values are offered at the start. \"Own values\": you type the "
       "thickness yourself.":
       "Material aus der Materialbibliothek: seine Werte werden beim Start angeboten. „Eigene Werte“: du tippst die "
       "Stärke selbst ein.",
       "Opens the Material Library (cutting table per plate thickness).":
       "Öffnet die Materialbibliothek (Schneidtabelle je Plattenstärke).",
       "Z offset: positive = this layer focuses deeper into the material, negative = higher. Comes on top of the "
       "automatic depth.":
       "Z-Versatz: positiv = diese Ebene fokussiert tiefer ins Material, negativ = höher. Kommt zur automatischen "
       "Tiefe dazu.",
       "Every further pass goes this much deeper (positive) or higher (negative).":
       "Jeder weitere Durchgang geht so viel tiefer (positiv) oder höher (negativ).",
       "Focus depth below the measured surface for every pass, as the job will run it.":
       "Fokustiefe unter der gemessenen Oberfläche für jeden Durchgang, so wie der Auftrag läuft."})
_pair({"Write the SD card and set up the Pi as AxolBeam-Pi (service, cameras, pairing)":
       "SD-Karte schreiben und den Pi als AxolBeam-Pi einrichten (Dienst, Kameras, Kopplung)"})
_pair({"Layers": "Ebenen"})
_pair({"Run mode on start": "Lauf-Modus beim Start"})
