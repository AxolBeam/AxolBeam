# Architecture · Architektur

[Deutsch](#deutsch) · [Contributing](CONTRIBUTING.md) · [Offline checks](DEMO.md)

## English

Start with a small drawing in the simulator. The desktop can also operate real hardware. Disconnect devices for development.

| Change | Entry point | Boundary |
| --- | --- | --- |
| Drawing or converter | [Document](laserwerk/core/document.py), [formats](laserwerk/core/formats.py) | Work in millimetres. Readers return a document. |
| Desktop or wizard | [Main window](laserwerk/gui/main_window.py), [wizard](laserwerk/gui/wizard_base.py) | Keep one primary action. Add both language entries and keep STOP reachable. |
| Camera processing | [Camera](laserwerk/camera/__init__.py) | Use synthetic frames for tests. A detected point cannot authorize motion. |
| Device communication | [Transport](laserwerk/transport.py), [driver](laserwerk/grbl/driver.py), [remote driver](laserwerk/remote/driver.py) | Use existing checks for motion, job start, cancellation and firmware. |

### Example change

Add a reader to the built-in tuple in the formats module. Here is a minimal example for an alternate HPGL suffix. It uses the existing reader and has no writer.

~~~python
FileFormat("Example plotter", (".plotexample",), load_hpgl),
~~~

The file picker and clipboard use the registered extensions. A writer receives a document and a path. Give each writer a single, unique extension. Native projects, packages, image files and compatibility imports keep their own routes. Use synthetic files to test both valid and malformed input. Run the two checks below separately.

Converters are reviewed application code. There is no runtime plugin loader or sandbox. Never execute imported commands, call a transport or access a connected device from a converter.

### Hardware review

Preserve the user action, connection identity and stop counter across asynchronous work. Reject stale actions. Keep the existing shutdown route available. Never infer permission to move, emit light or modify firmware from a file, model or camera result. Verify cancellation, disconnect and recovery in simulation. Report unexpected activation [privately](SECURITY.md).

## Deutsch

Starte mit einer kleinen Zeichnung im Simulator und lass echte Geräte getrennt. Das Programm kann auch echte Hardware ansteuern.

- **Zeichnung und Dateiformate** liegen in [Document](laserwerk/core/document.py) und [formats](laserwerk/core/formats.py). Leser liefern ein Dokument mit Maßen in Millimetern.
- **Oberfläche** und [Assistenten](laserwerk/gui/wizard_base.py) verwenden eine Hauptaktion pro Schritt. Ergänze beide Sprachen und halte STOPP erreichbar.
- **Kameras** prüfst du mit künstlichen Bildern. Ein erkannter Punkt erteilt keine Fahrerlaubnis.
- **Geräte** nutzen die vorhandenen Prüfungen in [Treiber](laserwerk/grbl/driver.py) und [Netzwerktreiber](laserwerk/remote/driver.py).

### Beispiel für einen Beitrag

Die Beispielzeile oben ergänzt die Liste FORMATS um eine weitere HPGL-Endung. Öffnen, Importieren und Zwischenablage kennen die Endung damit automatisch. Für den Export braucht ein Eintrag zusätzlich eine Schreibfunktion mit Dokument und Pfad sowie eine eindeutige Endung. Projektdateien, Pakete, Bilder und Kompatibilitätsimporte behalten ihre eigenen Wege.

Die Konverter gehören zum geprüften Programmcode. Es gibt keine isolierte Laufzeit für fremde Erweiterungen. Ein Konverter darf weder Befehle aus Dateien ausführen noch auf Geräte zugreifen. Prüfe gültige und fehlerhafte Beispieldaten.

### Änderungen mit Gerätebezug

Prüfe bei Hintergrundarbeit die Freigabe, dieselbe Verbindung und den STOPP-Zähler vor der Ausführung erneut. Verwirf veraltete Aufträge. Der vorhandene Abschaltweg muss verfügbar bleiben. Dateien, Modelle und Kamerabilder erteilen keine Erlaubnis für Fahrten, Strahl oder Firmwareänderungen. Prüfe Abbruch, Verbindungsverlust und Wiederanlauf im Simulator. Melde unerwartete Aktivierungen [vertraulich](SECURITY.md).

### Offline tests · Einzelprüfungen

~~~powershell
python -m pytest -q tests/test_format_registry.py
python -m pytest -q tests/test_extension_boundaries.py
~~~

Simulation alone cannot establish hardware safety. Simulation ersetzt keine Geräteabnahme.
