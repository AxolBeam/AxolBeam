""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QObject, QLibraryInfo, QTranslator
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDockWidget, QGroupBox, QLabel, QMenu,
                               QTabBar, QToolBar, QWidget)

# English -> Deutsch (without "..." and without a trailing shortcut in brackets)
DE2 = {

    "Frame (rectangle)": "Rahmen (Rechteck)", "Frame (outline)": "Rahmen (Umriss)",
    "Selection only": "Nur Auswahl", "Convert to Path": "In Pfad wandeln",
    "(No templates)": "(Keine Vorlagen)", "(No recent projects)": "(Keine letzten Projekte)",
    "Exclusive (A oder B)": "Nur A oder B (ohne Schnittmenge)",
    "2. Position Laser": "2. Laser positionieren",
    "Material preview": "Materialvorschau",
    "Path only": "Nur Kontur",
    "Wood": "Holz", "Leather": "Leder", "Slate": "Schiefer",
    "Coated metal": "Beschichtetes Metall", "Cardboard": "Karton",
    "Illustration only. Actual results vary.": "Beispielansicht. Das Ergebnis kann abweichen.",
    "Show remaining path": "Restweg anzeigen",
    "Absolute Coords": "Absolute Koordinaten", "Add": "Hinzufügen", "Add Camera": "Kamera hinzufügen",
    "Add New": "Neu hinzufügen", "Add Tabs": "Haltestege hinzufügen", "Adjust Image": "Bild anpassen",
    "Adjust Overlay": "Overlay anpassen", "Adjust Power": "Leistung anpassen", "Adjust Speed": "Geschwindigkeit anpassen",
    "Advanced": "Erweitert", "Align Bottom": "Unten ausrichten", "Align Centers": "Mittelpunkte ausrichten",
    "Align Horizontal Centers": "Horizontal zentrieren", "Align Left": "Links ausrichten",
    "Align Right": "Rechts ausrichten", "Align Top": "Oben ausrichten", "Align Vertical Centers": "Vertikal zentrieren",
    "Align X": "X ausrichten", "Align Y": "Y ausrichten", "Apply Mask to Image": "Maske auf Bild anwenden",
    "Apply Path to Text": "Pfad auf Text anwenden", "Arrange": "Anordnen", "Assign to Layer": "Ebene zuweisen",
    "Auto": "Automatisch", "Auto-Group": "Automatisch gruppieren", "Auto-Join Selected Shapes": "Ausgewählte Formen automatisch verbinden",
    "Baseline": "Grundlinie", "Bend": "Biegen", "Bi-directional fill": "Füllung in beide Richtungen",
    "Boolean Assistant": "Boolean-Assistent", "Boolean Intersection": "Schnittmenge",
    "Boolean Subtract": "Differenz", "Boolean Union": "Vereinigung", "Bottom": "Unten",
    "Bottom Center": "Unten Mitte", "Bottom Left": "Unten links", "Bottom Middle": "Unten Mitte",
    "Bottom Right": "Unten rechts", "Break Apart": "Auftrennen", "Brightness": "Helligkeit", "Bulge": "Wölben",
    "Calibrate Camera": "Kamera kalibrieren", "Calibrate Lens": "Linse kalibrieren", "Camera Live View": "Kamera-Livebild",
    "Camera Print  Cut": "Kamera Drucken und Schneiden", "Camera Settings": "Kameraeinstellungen", "Camera View": "Kameraansicht",
    "Capture Image (Calibrated)": "Bild aufnehmen (kalibriert)", "Center": "Mitte", "Center Finder": "Mittelpunktsucher",
    "Center of Page": "Seitenmitte", "Check for Updates": "Nach Updates suchen", "Circle from 3 Points": "Kreis aus 3 Punkten",
    "Circular Array": "Kreisförmiges Muster", "Clear": "Leeren", "Clear Origin": "Nullpunkt löschen",
    "Close Selected Paths With Tolerance": "Ausgewählte Pfade mit Toleranz schließen", "Connect": "Verbinden",
    "Continuous Jog": "Dauerfahrt", "Contrast": "Kontrast", "Convert to Bitmap": "In Bitmap umwandeln",
    "Copy": "Kopieren", "Copy Along Path": "Entlang Pfad kopieren", "Corner": "Ecke", "Corner Radius": "Eckenradius",
    "Create Bar Code": "Barcode erstellen", "Create new from layer": "Neu aus Ebene erstellen",
    "Create rubber band outline": "Gummiband-Umriss erstellen", "Crop Image": "Bild zuschneiden",
    "Current Position": "Aktuelle Position", "Cut": "Ausschneiden", "Cut Order Priority": "Schnittreihenfolge",
    "Cut Selected Graphics": "Nur Auswahl schneiden", "Cut Setting": "Schnitteinstellung", "Cut Shapes": "Formen schneiden",
    "Date/Time": "Datum/Uhrzeit", "Deform Selection": "Auswahl verformen", "Delete": "Löschen",
    "Delete Duplicates": "Duplikate löschen", "Detect material": "Material erkennen", "Device Settings": "Geräteeinstellungen",
    "Devices": "Geräte", "Disconnected": "Getrennt", "Distance": "Abstand", "Distort": "Verzerren",
    "Distribute Horizontal Centers": "Horizontale Mitten verteilen", "Distribute Horizontally (equal gaps)": "Horizontal verteilen (gleiche Abstände)",
    "Distribute Vertical Centers": "Vertikale Mitten verteilen", "Distribute Vertically (equal gaps)": "Vertikal verteilen (gleiche Abstände)",
    "Dock": "Andocken", "Dock Down": "Unten andocken", "Dock Left": "Links andocken", "Dock Right": "Rechts andocken",
    "Dock Spacing": "Abstand beim Andocken", "Dock Up": "Oben andocken", "Draw": "Zeichnen", "Draw Lines": "Linien zeichnen",
    "Dual Radius Star": "Stern mit zwei Radien", "Edit": "Bearbeiten", "Edit Description": "Beschreibung bearbeiten",
    "Edit Hotkeys": "Tastenkürzel bearbeiten", "Ellipse": "Ellipse", "Engrave": "Gravieren", "Enhance Amount": "Schärfung Stärke",
    "Enhance Denoise": "Schärfung Entrauschen", "Enhance Radius": "Schärfung Radius", "Export": "Exportieren",
    "Export Bundle": "Paket exportieren", "Exposure": "Belichtung",
    "File": "Datei", "Filled / Coarse": "Gefüllt / Grob", "Filled / Smooth": "Gefüllt / Glatt", "Fire": "Feuer",
    "Flash Shapes in Current Layer": "Formen der aktuellen Ebene blinken lassen", "Flip Horizontal": "Horizontal spiegeln",
    "Flip Vertical": "Vertikal spiegeln", "Focus": "Fokus", "Focus Test": "Fokustest", "Focus Z": "Z-Fokus", "Font": "Schrift",
    "Frame": "Rahmen", "Gamma": "Gamma", "Generate Path from Cut": "Pfad aus Schnitt erzeugen",
    "Generate Support Data": "Fehlerbericht erstellen", "Generate Tangent Circle": "Tangentenkreis erzeugen",
    "Get Position": "Position holen", "Go to Origin": "Zum Nullpunkt", "Grid Array": "Rastermuster", "Group": "Gruppieren",
    "HSpace": "Abstand horizontal", "Head Camera Overlay": "Overlay Kopfkamera", "Height": "Höhe", "Help": "Hilfe", "Home": "Referenzfahrt",
    "Ignore Empty Vars": "Leere Variablen ignorieren", "Image options": "Bildoptionen", "Import": "Importieren",
    "Import .clb": ".clb importieren", "Import .lbart": ".lbart importieren", "Import Bundle": "Paket importieren",
    "Import Camera": "Kamera importieren",
    "Interval (mm)": "Linienabstand (mm)", "Interval Test": "Linienabstand-Test",
    "Invert Selection": "Auswahl umkehren", "Job Log": "Auftragsprotokoll", "Job Options": "Auftragsoptionen",
    "Job Origin": "Auftragsnullpunkt", "Language": "Sprache", "Laser Position": "Laserposition", "Laser Tools": "Laserwerkzeuge",
    "Layer Color": "Ebenenfarbe", "Left": "Links", "Left Center": "Links Mitte", "Left Middle": "Links Mitte",
    "License Management": "Lizenzverwaltung", "Link": "Verknüpfen", "Live": "Live", "Load": "Laden", "Locked": "Gesperrt",
    "Lower Left": "Unten links", "Lower Right": "Unten rechts", "Machine Settings": "Maschineneinstellungen",
    "Make Same Height": "Gleiche Höhe", "Make Same Width": "Gleiche Breite", "Manage Cameras": "Kameras verwalten",
    "Manage User Tools": "Eigene Werkzeuge verwalten", "Material": "Material", "Material Test": "Materialtest",
    "Max Width": "Maximale Breite", "Merge/CSV": "Serienbrief/CSV", "Middle": "Mitte", "Mirror": "Spiegeln",
    "Mirror Across Line": "An Linie spiegeln", "Mode": "Modus", "Modes:": "Modi:", "Move From Machine Zero": "Ab Maschinen-Nullpunkt verfahren",
    "Move Laser to Selection": "Laser zur Auswahl fahren", "Move Selected Objects": "Ausgewählte Objekte verschieben",
    "Move Together": "Gemeinsam verschieben", "Move to Center of Page": "In die Seitenmitte verschieben",
    "Move to Position  X": "Zur Position  X", "Arrange All Objects": "Alle Objekte anordnen", "New": "Neu", "Next": "Weiter", "Normal": "Normal",
    "Offset": "Versatz", "Offset Shapes": "Formen versetzen", "Opacity": "Deckkraft", "Open": "Öffnen",
    "Optimization Settings": "Optimierungseinstellungen", "Optimize Cut Path": "Schnittweg optimieren",
    "Optimize Selected Shapes": "Ausgewählte Formen optimieren", "Output": "Ausgabe", "Overhead Camera Overlay": "Overlay Übersichtskamera",
    "Overlay Height": "Overlay-Höhe", "Overlay Width": "Overlay-Breite", "Pan": "Verschieben", "Pass Count": "Durchgänge",
    "Paste": "Einfügen", "Pentagon": "Fünfeck", "Points": "Punkte", "Polygon": "Vieleck", "Position Laser": "Laser positionieren",
    "Power": "Leistung", "Power Scale": "Leistungsskala", "Power limit": "Leistungsgrenze", "Preview": "Vorschau",
    "Preview FPS": "Vorschau-Bilder/s", "Previous": "Zurück", "Print and Cut": "Drucken und Schneiden",
    "Push Backward": "Eine Ebene nach hinten", "Push Forward": "Eine Ebene nach vorn", "Push to Back": "Ganz nach hinten",
    "Push to Front": "Ganz nach vorn", "Radius": "Radius", "Radius / Fillet": "Radius / Verrundung", "Ratio": "Verhältnis",
    "Ready": "Bereit", "Record job": "Auftrag aufzeichnen", "Rectangle": "Rechteck", "Redo": "Wiederholen", "Refresh": "Aktualisieren",
    "Remove Mask from Image": "Maske vom Bild entfernen", "Remove Path from Text": "Pfad vom Text lösen",
    "Remove overlapping lines": "Doppelte Linien entfernen", "Replace Image": "Bild ersetzen", "Reset": "Zurücksetzen",
    "Resize Slots in Selection": "Schlitze in Auswahl anpassen", "Return to origin when finished": "Nach Ende zum Nullpunkt fahren",
    "Reverse Shape Direction": "Richtung der Form umkehren", "Right": "Rechts", "Right Center": "Rechts Mitte",
    "Right Middle": "Rechts Mitte", "Rotary Setup": "Drehachse einrichten", "Rotate": "Drehen", "Run G-code": "G-Code ausführen",
    "Run GCode": "G-Code ausführen", "Save": "Speichern", "Save As": "Speichern unter", "Save As Template": "Als Vorlage speichern",
    "Save Background Capture": "Hintergrundbild speichern", "Save G-code": "G-Code speichern", "Save Package": "Paket speichern",
    "Save Processed Bitmap": "Bearbeitetes Bitmap speichern", "Saved Positions": "Gespeicherte Positionen", "Select": "Auswählen",
    "Select All Shapes in Current Layer": "Alle Formen der aktuellen Ebene auswählen", "Select Circles": "Kreise auswählen",
    "Select Contained Shapes": "Enthaltene Formen auswählen", "Select Open Shapes": "Offene Formen auswählen",
    "Select Open Shapes Set to Fill": "Offene Formen mit Füllung auswählen", "Select Shapes Smaller Than Selected": "Kleinere Formen auswählen",
    "Selected": "Ausgewählt", "Serial Number": "Seriennummer", "Set Finish Position": "Endposition festlegen",
    "Set Origin": "Nullpunkt setzen", "Set Start Point": "Startpunkt setzen", "Settings": "Einstellungen", "Shear": "Scheren",
    "Show Last Position": "Letzte Position zeigen", "Sides": "Seiten", "Single": "Einzeln", "Size": "Größe", "Snap Grid": "Am Raster einrasten",
    "Snap Objects": "An Objekten einrasten", "Snapping / Grid Settings": "Einrast- und Rastereinstellungen", "Snapshot": "Schnappschuss",
    "Sort by Name": "Nach Name sortieren", "Speed": "Geschwindigkeit", "Speed (mm/m)": "Geschwindigkeit (mm/min)", "Squeeze": "Stauchen",
    "Star": "Stern", "Start": "Start", "Start From:": "Start von:", "Stop": "Stopp", "Tabs": "Haltestege", "Taper Warp": "Konisch verzerren",
    "Text": "Text", "Toggle Wireframe / Filled": "Drahtmodell / Gefüllt umschalten", "Tool Options": "Werkzeugoptionen", "Tools": "Werkzeuge",
    "Top": "Oben", "Top Center": "Oben Mitte", "Top Left": "Oben links", "Top Middle": "Oben Mitte", "Top Right": "Oben rechts",
    "Trace": "Nachzeichnen", "Trace Image": "Bild nachzeichnen", "Triangle": "Dreieck", "Trim": "Zuschneiden",
    "Two-Point": "Zwei Punkte", "Two-Point Rotate / Scale": "Zwei Punkte drehen / skalieren", "Uncalibrated": "Nicht kalibriert",
    "Undo": "Rückgängig", "Undo History": "Rückgängig-Verlauf", "Ungroup": "Gruppierung aufheben", "Unlink": "Verknüpfung lösen",
    "Update": "Aktualisieren", "Update Overlay": "Overlay aktualisieren", "Upper Case": "Großbuchstaben", "Upper Left": "Oben links",
    "Upper Right": "Oben rechts", "Use Selection Origin": "Nullpunkt der Auswahl nutzen", "User Origin": "Benutzer-Nullpunkt",
    "User Tools": "Eigene Werkzeuge", "VSpace": "Abstand vertikal", "Variable Offset": "Variabler Versatz", "View Style": "Ansichtsstil",
    "Warp Selection": "Auswahl krümmen", "Weld": "Verschweißen", "Welded": "Verschweißt",
    "White Balance": "Weißabgleich", "Width": "Breite", "Window": "Fenster", "Wireframe / Coarse": "Drahtmodell / Grob",
    "Wireframe / Smooth": "Drahtmodell / Glatt", "Workspace": "Arbeitsbereich", "X Shift": "X-Versatz", "XPos": "X-Position",
    "Y Shift": "Y-Versatz", "YPos": "Y-Position", "Z-Distance": "Z-Abstand", "Z-Speed": "Z-Geschwindigkeit",
    "Z lift 20mm": "Z anheben 20 mm", "Zoom Out": "Verkleinern", "Zoom to Page": "Ganze Seite", "Zoom to Selection": "Auswahl zeigen",
    "Cuts / Layers": "Schnitte / Ebenen", "Cameras / Overlays": "Kameras / Overlays", "Color Palette": "Farbpalette",
    "Creation Tools": "Zeichenwerkzeuge", "Art Library": "Grafikbibliothek", "Console": "Konsole", "Docking": "Andocken",
    "Boolean": "Boolean", "Align": "Ausrichten", "Distribute": "Verteilen", "Page 1": "Seite 1", "File List": "Dateiliste",
    "Exit": "Beenden", "Quick Help and Notes": "Kurzhilfe und Notizen", "Online Documentation": "Online-Dokumentation",
    "About AxolBeam": "Über AxolBeam", "Kerf-Test": "Schnittfugen-Test",
    "AxolBeam-Pi koppeln": "AxolBeam-Pi koppeln", "Duplicate": "Duplizieren", "Edit Nodes": "Knoten bearbeiten", "X Columns": "Spalten (X)", "Y Rows": "Zeilen (Y)",
    "X Column Shift": "Spaltenversatz (X)", "Y Row Shift": "Zeilenversatz (Y)", "Seed": "Zufalls-Startwert", "Outward": "Nach außen", "Inward": "Nach innen", "Both": "Beides",
    "Round": "Rund", "Bevel": "Abgeschrägt", "Metric": "Metrisch", "Imperial": "Zoll (imperial)", "Ignore Less Than (mm²)": "Kleiner ignorieren als (mm²)",
    "Measure": "Messen", "Cut 2mm": "Schnitt 2 mm", "Cut 3mm": "Schnitt 3 mm", "Cut 5mm": "Schnitt 5 mm",
    "Connecting…": "Verbinde…", "Bundle": "Paket", "Camera Print  Cut": "Kamera Drucken und Schneiden",
}

DE2.update({
    "Actual Distance": "Tatsächlicher Abstand", "Add Lead-In": "Anfahrweg hinzufügen", "Add Lead-Out": "Abfahrweg hinzufügen",
    "Additional Options": "Weitere Optionen", "Adjust depth": "Tiefe anpassen", "Adjust tab height": "Steghöhe anpassen",
    "Adjust width": "Breite anpassen", "Air Assist": "Luftunterstützung", "Align Output": "Ausgabe ausrichten", "Angle": "Winkel",
    "Arc": "Bogen", "Axis": "Achse", "Back": "Zurück", "Bake": "Festschreiben", "Baud Rate": "Baudrate", "Browse": "Durchsuchen",
    "Buffered": "Gepuffert", "Calculate": "Berechnen", "Calibrate Axis": "Achse kalibrieren", "Camera Name": "Kameraname",
    "Camera height above bed": "Kamerahöhe über dem Bett", "Cancel": "Abbrechen", "Choose Best Direction": "Beste Richtung wählen",
    "Choose Best Starting Point": "Besten Startpunkt wählen", "Choose Corners, if Possible": "Wenn möglich Ecken wählen",
    "Chuck": "Spannfutter", "Clone": "Klonen", "Close": "Schließen", "Compare with File": "Mit Datei vergleichen",
    "Constant Power Mode": "Konstante Leistung", "Control Units": "Steuerungseinheiten", "Corner Accuracy": "Eckengenauigkeit",
    "Corner Style": "Eckenform", "Count": "Anzahl", "Create Manually": "Von Hand erstellen", "Cross-Hatch": "Kreuzschraffur",
    "Cut Acceleration X": "Schnittbeschleunigung X", "Cut Acceleration Y": "Schnittbeschleunigung Y",
    "Cut Inner Shapes First": "Innenformen zuerst schneiden", "Cut Speed Scale": "Schnittgeschwindigkeit skalieren",
    "Cut Through": "Durchschneiden", "Cut in Direction Order": "In Richtungsreihenfolge schneiden", "Cutoff": "Grenzwert",
    "Default Overlay Image": "Standard-Overlaybild", "Define Usable Region": "Nutzbaren Bereich festlegen",
    "Delete Image After Trace": "Bild nach dem Nachzeichnen löschen", "Delete original objects": "Originalobjekte löschen",
    "Device Cameras": "Gerätekameras", "Device Name": "Gerätename", "Device Units": "Geräteeinheiten", "Direction": "Richtung",
    "Discard": "Verwerfen", "Disconnect": "Trennen", "Enable Border": "Rand aktivieren",
    "Enable Optimization and output re-ordering": "Optimierung und Neuordnung der Ausgabe aktivieren",
    "Enable Rotary": "Drehachse aktivieren", "Enable Text": "Text aktivieren", "End G-code": "End-G-Code", "End Pause Time": "Pause am Ende",
    "Engrave Acceleration X": "Graviebeschleunigung X", "Engrave Acceleration Y": "Graviebeschleunigung Y", "Even Spacing": "Gleichmäßiger Abstand",
    "Fade Image": "Bild abblenden", "Feature Width": "Strukturbreite", "Fill": "Füllen", "Fill / Image": "Füllen / Bild",
    "Fill Features": "Strukturen füllen", "Finish": "Fertig", "Fit arcs (curves)": "Bögen anpassen (Kurven)",
    "Fit lines and curves": "Linien und Kurven anpassen", "Fixed Port Number": "Feste Portnummer", "Flood Fill": "Flächenfüllung",
    "Focus height": "Fokushöhe", "Global Speed Scale": "Globale Geschwindigkeitsskala", "Grid / Array": "Raster / Muster",
    "Group Results": "Ergebnisse gruppieren", "Hide Backlash": "Umkehrspiel verbergen", "Image Mode": "Bildmodus",
    "Image Settings": "Bildeinstellungen", "Interpolate Alignment Height": "Ausrichtungshöhe interpolieren", "Invert": "Invertieren",
    "Invert Display": "Anzeige invertieren", "Job Checklist": "Auftrags-Checkliste", "Kerf Offset": "Schnittfugen-Versatz",
    "Layer Settings": "Ebeneneinstellungen", "Lead In/Out style": "Stil Anfahr-/Abfahrweg", "Length": "Länge", "Lens Calibration": "Linsenkalibrierung",
    "Limit Max Tabs": "Maximale Stegzahl begrenzen", "Line": "Linie", "Line Interval": "Linienabstand", "Load from Backup": "Aus Sicherung laden",
    "Load from File": "Aus Datei laden", "Macro": "Makro", "Make Default": "Als Standard setzen", "Make Active": "Dieses Gerät verwenden", "Make Default for All": "Für alle als Standard setzen",
    "Max": "Max", "Max Power": "Maximale Leistung", "Maximum Speed X": "Höchstgeschwindigkeit X", "Maximum Speed Y": "Höchstgeschwindigkeit Y",
    "Min": "Min", "Min Power": "Minimale Leistung", "Minimum Corner Speed": "Mindestgeschwindigkeit in Ecken",
    "Mirror Alternate Columns": "Jede zweite Spalte spiegeln", "Mirror Alternate Rows": "Jede zweite Zeile spiegeln",
    "Mirror Camera View": "Kamerabild spiegeln", "Name": "Name", "Negative Image": "Negativbild", "Network URL": "Netzwerk-URL",
    "New size": "Neue Größe", "Notes": "Notizen", "Nr Warm-up Frames": "Anzahl Aufwärmbilder", "Number of Passes": "Anzahl Durchgänge",
    "Offset Distance": "Versatzabstand", "Old size": "Alte Größe", "Optimize": "Optimieren", "Optimize Shapes": "Formen optimieren",
    "Optimize results": "Ergebnisse optimieren", "Order by Group": "Nach Gruppe ordnen", "Order by Layer": "Nach Ebene ordnen",
    "Order by Priority": "Nach Priorität ordnen", "Origin": "Nullpunkt", "Outer shapes only": "Nur Außenformen",
    "Output Sub-Layer": "Unterebene ausgeben", "Overcut": "Überschnitt", "Pass-Through": "Durchlauf", "Pattern Height": "Musterhöhe",
    "Pattern Width": "Musterbreite", "Perforation Mode": "Perforationsmodus", "Playback Speed": "Wiedergabegeschwindigkeit",
    "Port": "Port", "Presets": "Voreinstellungen", "Preview Quality": "Vorschauqualität", "Ramp Outer Edge": "Außenkante auslaufen lassen",
    "Random Orientation": "Zufällige Ausrichtung", "Rapid Speed": "Eilgang", "Read": "Lesen", "Read From Controller": "Von Steuerung lesen",
    "Reduce Direction Changes": "Richtungswechsel verringern", "Reduce Travel Moves": "Leerfahrten verringern", "Remove": "Entfernen",
    "Remove Overlapping Lines": "Doppelte Linien entfernen", "Requested Distance": "Gewünschter Abstand", "Reset to Default": "Auf Standard zurücksetzen",
    "Reset to Defaults": "Auf Standard zurücksetzen", "Reverse Direction": "Richtung umkehren", "Revert to Manual Alignment": "Zur manuellen Ausrichtung zurück",
    "Roller": "Walze", "S-value Max": "S-Wert Max", "STOP": "STOPP", "Save Image": "Bild speichern", "Save to File": "In Datei speichern",
    "Scale": "Skalieren", "Select Results": "Ergebnisse auswählen", "Select resulting objects": "Entstandene Objekte auswählen",
    "Set as Defaults": "Als Standard festlegen", "Shade according to power": "Nach Leistung schattieren", "Shift by half": "Um die Hälfte versetzen",
    "Show Legend": "Legende zeigen", "Show Points": "Punkte zeigen", "Show traversal moves": "Leerfahrten zeigen", "Skip": "Überspringen",
    "Skip Inner Shapes": "Innenformen überspringen", "Smooth": "Glätten", "Smoothness": "Glätte", "Source": "Quelle", "Stream": "Stream",
    "Stream server": "Stream-Server", "Sub-Layer Name": "Name der Unterebene", "Synchronous": "Synchron", "Tab Cut Power": "Leistung an den Stegen",
    "Tab Generation": "Stegerzeugung", "Tab Pulse Width": "Impulsbreite der Stege", "Tab Size": "Stegbreite", "Tabs / Bridges": "Stege / Brücken",
    "Tabs Per Shape": "Stege pro Form", "Target Buffer": "Zielpuffer", "Test": "Test", "Threshold": "Schwelle", "Tolerance": "Toleranz",
    "Trace Transparency": "Transparenz beim Nachzeichnen", "Transfer mode": "Übertragungsmodus", "Validate": "Prüfen",
    "Workspace Alignment": "Arbeitsbereich-Ausrichtung", "Write": "Schreiben", "Z Offset": "Z-Versatz", "Z step per pass": "Z-Schritt je Durchgang",
    "Zoom": "Zoom", "These are optional, and can be re-ordered.": "Diese sind optional und können umsortiert werden.",
    "Direction Order": "Richtungsreihenfolge", "Network (MJPEG/HTTP, Einzelbild-URL, RTSP)": "Netzwerk (MJPEG/HTTP, Einzelbild-URL, RTSP)",
    "Choose Best Direction ": "Beste Richtung wählen",
})

DE2.update({      # Glas-Assistenten (glas_dialog.py, glas_scenes.py, resume_wizard.py)
    "Resume job": "Auftrag fortsetzen", "Later": "Später", "More information": "Mehr Informationen",
    "Open all settings": "Alle Einstellungen öffnen",
    "Job interrupted": "Auftrag unterbrochen",
    "\u201c{name}\u201d stopped at {pct} %. Shall it carry on from there?":
        "\u201e{name}\u201c wurde bei {pct} % unterbrochen. Soll er dort weiterlaufen?",
    "AxolBeam saved a checkpoint of this job, so what is already burnt stays on the board. Resuming starts a "
    "little before the break (overlap), so no gap is left. If you do not want to carry on, you can discard the job "
    "in the expert view.":
        "AxolBeam hat einen Prüfpunkt dieses Auftrags gespeichert, das schon Gebrannte bleibt also auf dem Brett. "
        "Das Fortsetzen beginnt etwas vor der Unterbrechung (Überlapp), damit keine Lücke bleibt. Willst du nicht "
        "weitermachen, kannst du den Auftrag in der Expertenansicht verwerfen.",
    "Get the machine ready": "Maschine bereit machen",
    "Home the machine and measure the height first. Then it can carry on.":
        "Fahr zuerst die Homefahrt und miss die Höhe. Danach kann es weitergehen.",
    "Homing is the reference run to the corner switches: it tells AxolBeam where the head is. The Z height "
    "measurement finds the surface of your material, so the focus is right. The beam stays off for both.":
        "Homing ist die Referenzfahrt zu den Endschaltern in der Ecke: So weiß AxolBeam, wo der Kopf steht. Die "
        "Z-Höhenmessung findet die Oberfläche deines Materials, damit der Fokus stimmt. Der Strahl bleibt bei "
        "beidem aus.",
    "Did the board move?": "Liegt das Material unverändert?",
    "Tell me whether the wood was moved since the break. You may also shift or re-place it now.":
        "Sag mir, ob das Holz seit der Unterbrechung bewegt wurde. Du darfst es jetzt auch verschieben oder neu "
        "auflegen.",
    "If nothing moved, the job simply continues at the same place. If you moved the board, the three burnt "
    "registration marks let AxolBeam find the new position and turn the rest of the G-code to "
    "match. This only works if the job had registration marks.":
        "Wenn sich nichts bewegt hat, läuft der Auftrag einfach an derselben Stelle weiter. Hast du das Brett "
        "bewegt, findet AxolBeam über die drei gebrannten Passmarken die neue Lage und dreht den Rest "
        "des G-Codes passend. Das geht nur, wenn der Auftrag Passmarken hatte.",
    "Circle the three registration marks": "Die drei Passmarken einkreisen",
    "Draw a frame around the burnt rectangle with the three registration marks, about as big as the blue one. AxolBeam "
    "finds the exact spots itself.":
        "Zieh einen Rahmen um das gebrannte Rechteck mit den drei Passmarken, etwa so groß wie das blaue. Die "
        "genauen Stellen findet AxolBeam selbst.",
    "The picture comes from the overview camera, straightened to the work area. Mouse wheel zooms, right mouse "
    "button drags the picture, left mouse button draws the frame. The contrast slider helps when the burn is "
    "faint on pale wood.":
        "Das Bild kommt von der Übersichtskamera, entzerrt auf die Arbeitsfläche. Das Mausrad zoomt, die rechte "
        "Maustaste verschiebt das Bild, die linke Maustaste zieht den Rahmen. Der Kontrastregler hilft, wenn der "
        "Brand auf hellem Holz schwach ist.",
    "Finding the registration marks": "Passmarken finden",
    "The head drives to the registration marks and the camera finds them by itself. The beam stays off.":
        "Der Kopf fährt zu den Passmarken und die Kamera findet sie selbst. Der Strahl bleibt aus.",
    "For each registration mark the head camera takes a close picture and measures its centre to a fraction of a "
    "millimetre. From the three centres AxolBeam calculates how far the board was shifted and turned.":
        "Für jede Passmarke macht die Kopfkamera ein Nahbild und misst die Mitte auf Bruchteile eines Millimeters. "
        "Aus den drei Mitten rechnet AxolBeam aus, wie weit das Brett verschoben und gedreht wurde.",
    "Ready to continue": "Bereit zum Fortsetzen",
    "Position found. The job continues a little before the break so nothing is missing.":
        "Lage erkannt. Der Auftrag läuft etwas vor der Unterbrechung weiter, damit nichts fehlt.",
    "The rest of the G-code is moved and turned onto the new position of the board. Kerf (the width the beam "
    "burns away) and the overlap are taken into account. The list above the buttons shows what is still "
    "blocking; Continue works when it is empty.":
        "Der Rest des G-Codes wird auf die neue Lage des Bretts verschoben und gedreht. Kerf (die Breite, die der "
        "Strahl wegbrennt) und der Überlapp werden berücksichtigt. Die Liste über den Knöpfen zeigt, was noch "
        "fehlt; Fortsetzen geht, wenn sie leer ist.",
    "Aim at the registration marks by hand": "Passmarken von Hand anfahren",
    "Move the head with the arrows onto the middle of a registration mark and tap the matching button.":
        "Fahr den Kopf mit den Pfeilen auf die Mitte einer Passmarke und tippe auf den passenden Knopf.",
    "The pilot laser (a very weak beam) shows the spot for 5 seconds. Use the small steps for the last tenth of "
    "a millimetre. Do this for all three registration marks.":
        "Der Pilotlaser (ein sehr schwacher Strahl) zeigt die Stelle 5 Sekunden lang. Nimm die kleinen Schritte für "
        "das letzte Zehntel Millimeter. Mach das für alle drei Passmarken.",
})

# Mehrere Wörter, die nur in Kombination vorkommen (längste zuerst ersetzen)
_SUFFIX = re.compile(r"^(?P<base>.*?)(?P<dots>\.\.\.)?(?P<key>\s*\([^()]*\))?$")


def de(text: str) -> str:
    """Deutsche Fassung eines englischen Beschriftungstexts (unverändert, wenn unbekannt)."""
    if not text:
        return text
    from . import texts
    if texts.owns(text, "de"):                 # already a finished German text of the catalogue
        return text
    amp = text.replace("&", "")
    if amp in DE2:
        return DE2[amp]
    m = _SUFFIX.match(amp)
    if not m:
        return text
    base = (m.group("base") or "").strip()
    if base in DE2:
        return DE2[base] + (m.group("dots") or "") + (m.group("key") or "")
    return text


def _set(w, prop: str, getter: str, setter: str, code: str):
    # Showing a window must not restore a cached label over a catalogue binding.
    if w.property("tx_bound_" + setter[3].lower() + setter[4:]) or (
            prop == "text" and w.objectName() == "cardhead"):
        return
    key = "en_" + prop
    en = w.property(key)
    if en is None:
        en = getattr(w, getter)()
        if not en:
            return
        w.setProperty(key, en)
    new = de(en) if code == "de" else en
    if getattr(w, getter)() != new:
        getattr(w, setter)(new)


def translate_widgets(root: QWidget, code: str) -> None:
    """Beschriftungen, Tooltips, Gruppen, Tabs und Listeneinträge aller Widgets unter `root`."""
    for w in root.findChildren(QWidget):
        try:
            if isinstance(w, (QAbstractButton, QLabel)):
                if isinstance(w, QLabel) and (w.property("no_i18n") or w.textFormat() == 3):
                    pass
                else:
                    _set(w, "text", "text", "setText", code)
            elif isinstance(w, QGroupBox):
                _set(w, "title", "title", "setTitle", code)
            elif isinstance(w, QTabBar):
                for i in range(w.count()):
                    key = f"en_tab{i}"
                    en = w.property(key)
                    if en is None:
                        en = w.tabText(i)
                        w.setProperty(key, en)
                    w.setTabText(i, de(en) if code == "de" else en)
            _set(w, "tip", "toolTip", "setToolTip", code)
        except Exception:  # noqa: BLE001 - never break the window because of a label
            continue
    for a in root.findChildren(QAction):
        try:
            _set(a, "tip", "toolTip", "setToolTip", code)
            if not a.menu() and a.property("en") is None:
                _set(a, "text", "text", "setText", code)
        except Exception:  # noqa: BLE001
            continue


LANGUAGE = "de"      # set by MainWindow.set_language; the dialog filter follows it


class DialogTranslator(QObject):
    """Application filter: translates every dialog (and message box) when it is shown."""

    def eventFilter(self, obj, ev):  # noqa: N802 - Qt API
        if ev.type() == QEvent.Show and LANGUAGE == "de" and isinstance(obj, QWidget) and obj.isWindow():
            if obj.property("lw_no_i18n"):         # e.g. the glass tooltip: its text changes all the time and is
                return False                       # translated already; storing its first text brought old tips back
            try:
                t = obj.windowTitle()
                if t and obj.property("en_title") is None:
                    obj.setProperty("en_title", t)
                    obj.setWindowTitle(de(t))
                translate_widgets(obj, "de")
            except Exception:  # noqa: BLE001
                pass
        return False


def install(app) -> None:
    """German Qt standard buttons (OK, Cancel, Yes ...) and the dialog filter."""
    if getattr(app, "_lw_i18n", None) is not None:
        return
    tr = QTranslator(app)
    path = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
    if tr.load("qtbase_de", path):
        app.installTranslator(tr)
    f = DialogTranslator(app)
    app.installEventFilter(f)
    app._lw_i18n = (tr, f)
try:  # weitere deutsche Texte (Menues, Karten, Dialoge)
    from . import i18n_de_extra  # noqa: F401
except ImportError:
    pass
try:  # englische Fassung der deutschen Dialoge und Assistenten (Sprache "en")
    from . import i18n_en_dialogs  # noqa: F401
except ImportError:
    pass
