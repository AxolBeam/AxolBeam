# Architektur

Starte mit einer kleinen Zeichnung im Simulator und lass echte Geräte getrennt. Das Programm kann auch echte Hardware ansteuern.

- **Zeichnung und Dateiformate** liegen in [Document](../../axolbeam/core/document.py) und [formats](../../axolbeam/core/formats.py). Leser liefern ein Dokument mit Maßen in Millimetern.
- **Oberfläche** und [Assistenten](../../axolbeam/gui/wizard_base.py) verwenden eine Hauptaktion pro Schritt. Ergänze beide Sprachen und halte STOPP erreichbar.
- **Kameras** prüfst du mit künstlichen Bildern. Ein erkannter Punkt erteilt keine Fahrerlaubnis.
- **Geräte** nutzen die vorhandenen Prüfungen in [Treiber](../../axolbeam/grbl/driver.py) und [Netzwerktreiber](../../axolbeam/remote/driver.py).

### Beispiel für einen Beitrag

Die Beispielzeile im [englischen Leitfaden](../../ARCHITECTURE.md) ergänzt die Liste FORMATS um eine weitere HPGL-Endung. Öffnen, Importieren und Zwischenablage kennen die Endung damit automatisch. Für den Export braucht ein Eintrag zusätzlich eine Schreibfunktion mit Dokument und Pfad sowie eine eindeutige Endung. Projektdateien, Pakete, Bilder und Kompatibilitätsimporte behalten ihre eigenen Wege.

Die Konverter gehören zum geprüften Programmcode. Es gibt keine isolierte Laufzeit für fremde Erweiterungen. Ein Konverter darf weder Befehle aus Dateien ausführen noch auf Geräte zugreifen. Prüfe gültige und fehlerhafte Beispieldaten.

### Änderungen mit Gerätebezug

Prüfe bei Hintergrundarbeit die Freigabe, dieselbe Verbindung und den STOPP-Zähler vor der Ausführung erneut. Verwirf veraltete Aufträge. Der vorhandene Abschaltweg muss verfügbar bleiben. Dateien, Modelle und Kamerabilder erteilen keine Erlaubnis für Fahrten, Strahl oder Firmwareänderungen. Prüfe Abbruch, Verbindungsverlust und Wiederanlauf im Simulator. Melde unerwartete Aktivierungen [vertraulich](../../SECURITY.md).

Simulation ersetzt keine Geräteabnahme.

[Zur deutschen Projektseite](../../README.de.md)
