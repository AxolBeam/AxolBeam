<img src="images/header.png" width="342" alt="AxolBeam">

# AxolBeam · 0.1.0 Beta 2

[English](README.md) · [Anleitung](docs/de/HILFE.md) · [F1-Hilfe](docs/de/HELP.md) · [Glossar](docs/de/GLOSSARY.md) · [Neuerungen](docs/de/CHANGELOG.md) · [Mitmachen](docs/de/CONTRIBUTING.md) · [Fehler melden](docs/de/SUPPORT.md)

[Raspberry Pi](docs/de/RASPBERRY.md) · [Vertraulich melden](docs/de/SECURITY.md) · [Bildrundgang (Englisch)](DEMO.md) · [Windows](docs/de/WINDOWS.md) · [Geräte](docs/de/DEVICES.md) · [Roadmap](docs/de/ROADMAP.md)

[Quellcode (ZIP)](https://github.com/rhiemo/AxolBeam/archive/refs/heads/main.zip) · [Diskussionen](https://github.com/rhiemo/AxolBeam/discussions) · [Problem melden](https://github.com/rhiemo/AxolBeam/issues/new/choose) · [Geräteberichte](https://github.com/rhiemo/AxolBeam/issues?q=label%3Adevice)

**[Windows 10/11 x64 · Setup, portable ZIP und Quellcode](https://github.com/rhiemo/AxolBeam/releases/tag/v0.1.0-beta.2)**. Beide Windows-Pakete enthalten Python und laden beim ersten Start einmalig rund 275 MB von PyPI.

**Deine erste Herausforderung** · Öffne die [Rosette aus zwei Ebenen](examples/Rosette.lwk) und zeig uns einen Screenshot aus dem Simulator. Welcher Schritt hat dich aufgehalten? Eine kurze Rückmeldung auf Deutsch oder Englisch reicht.

**Sieh vor dem Start, wo deine Zeichnung auf dem Werkstück liegt.** In AxolBeam zeichnest du, ordnest Ebenen an und richtest dein Projekt mit Kameras auf einer GRBL-Maschine aus. Zum Kennenlernen gibt es einen Simulator.

**Erster Start** · [Unter Windows starten](docs/de/GETTING_STARTED.md) und zunächst ohne angeschlossene Maschine im Simulator arbeiten. Diese Beta kann echte Geräte steuern. Die Hardwareabnahme ist noch offen.

![Eine Rosette aus zwei Ebenen im Simulator](images/studio-de.png)

### Hilfe beim Zeichnen

Halte die Maus über ein Bedienelement und drücke **F1**. Über **Hilfe → Glossar** kannst du 169 Begriffe auf Deutsch oder Englisch suchen. Der Eintrag **Karte Ebenen** zeigt beispielsweise, welches Symbol für Sichtbarkeit und welches für Ausgabe steht.

### Welche Kamera zeigt was?

Die Übersichtskamera sieht das Bett. Die Kopfkamera fährt mit und zeigt Details. Unter jedem Bild wählst du die Aufgabe aus. Eine kurze Animation erklärt die Auswahl. Ungenutzte Kameras bleiben aus. Neben USB-Kameras kannst du kompatible Netzwerkstreams einbinden.

Für einen eigenen Scanbereich ziehst du den Rahmen direkt über dem Übersichtsfoto auf der Arbeitsfläche auf. Mit Esc brichst du die Auswahl ab. Prüfe die geschätzte Dauer vor dem Start. Nach dem Scan wechselst du rechts unter **Overlay Kopfkamera → Darstellung** zwischen Farbe und Schwarzweiß. **Konturen übernehmen** legt Linien in der Zeichnung an. Ein gestrichelter Erkennungsrahmen ist nur eine Anzeige.

![Kameras anhand des Bildes zuordnen](images/cameras-de.png)

### Du bestimmst jede Marke selbst

Das kleine Beispiel zeigt die Reihenfolge. Auf der großen Fläche siehst du die Positionen, die du selbst bestätigt hast. Platzieren, Brennen, Fotografieren und Prüfen sind getrennte Schritte. Hier zeigt der Simulator fünf bestätigte Stellen.

![Marke sechs im Assistenten auswählen](images/marks-de.png)

### Vom Geräteprofil zum Entwurf

- Ausgelesene Werte der Steuerung mit dem Modell vergleichen und Unterschiede vor dem Speichern prüfen.
- Fokus von Hand oder mit unterstützter Motorsteuerung einstellen. Oberflächenfokus und Schnitttiefe bleiben getrennt.
- Eigene Projekte, SVG und unterstützte LBRN- und LBRN2-Dateien öffnen. Geometrie und Einstellungen nach dem Import prüfen.
- Die Vorschau und den Simulator vor dem Anschluss einer Maschine ausprobieren.
- Optional einen Raspberry Pi für die Netzwerkverbindung vorbereiten. Beim Schreiben der SD-Karte **wird der ausgewählte Datenträger gelöscht**. Das gehört nicht zum Simulatortest.

### Livebild zum Positionieren, Foto zum Messen

Am AxolBeam-Pi kann die Vorschau in Full HD laufen, während Einzelaufnahmen je nach Kamera 4K oder mehr erreichen. Für Fotos, Schachbrettaufnahmen und die Suche nach Kreuzen fragt AxolBeam das größte unterstützte MJPEG-Bild an. Das Livebild pausiert dabei kurz. Halte das Werkstück ruhig. Ist kein Einzelbild verfügbar, verwendet AxolBeam ein frisches Bild aus dem Stream.

Nach der Kopplung prüfst du die Bilder der eingerichteten Kameras. Bei zwei gleichen Geräten bestimmst du die Zuordnung selbst. Ein erkannter USB-Anschluss allein bestätigt noch keine Kommunikation mit der Steuerung.

Bei einer Unterbrechung zeigt AxolBeam an, ob der Pi unerreichbar ist, die Lasersteuerung fehlt oder nur Lesezugriff besteht. Die Wiederverbindung startet keinen Auftrag. Prüfe vor weiteren Fahrten den Nullpunkt und die Z-Referenz. Die neue Verbindungslogik ist bisher im Simulator geprüft.

![Vorschau der Kameraprüfung am Raspberry Pi](images/pi-de.png)

### Einstieg und Dateiformate

Die [Kurzanleitung](docs/de/GETTING_STARTED.md) führt zum ersten Entwurf. Der PDF-Import liest Vektorpfade und eingebettete Bilder. Wandle Text vor dem Import in Pfade um. Kontrolliere Beschnittmasken, Maße und Konturen in der Vorschau. Sieh dir auch die [Hinweise zu Drittanbietern](docs/de/THIRD_PARTY.md) und die [vertrauliche Meldung von Sicherheitsproblemen](docs/de/SECURITY.md) an.

### Unterbrochenen Auftrag prüfen

Im [bebilderten Beispiel](DEMO.md) hat sich das Brett verschoben. Die Übersichtskamera hilft, die schon vor dem Auftrag von Hand festgelegten Passmarken zu finden. Nach dem Start der Suche prüft die Kopfkamera die Position. Du kontrollierst die Ausrichtung und entscheidest selbst über das Fortsetzen. Die Simulation endet vor dem Start. [Beispiel ausprobieren](docs/de/GETTING_STARTED.md)

### Stand der Beta

Wir entwickeln derzeit unter Windows. Die Bilder zeigen simulierte Geräte mit Beispieldaten. Die abgebildeten Werte sind keine Empfehlungen für deine Maschine. Die Unterstützung hängt von Steuerung und Firmware ab. Laserpunkt, Verhalten bei Verbindungsabbruch und das Beschreiben der SD-Karte sind am Gerät noch zu prüfen. Lass die Maschine während des Betriebs nie unbeaufsichtigt.

Für den Einstieg freuen wir uns über reproduzierbare Fehler im Simulator, Übersetzungen und Verbesserungen der Bedienbarkeit. [So kannst du mitmachen](docs/de/CONTRIBUTING.md).

[Architektur und Beispiel für einen neuen Dateiimport](docs/de/ARCHITECTURE.md)

### Lizenz

Der Community-Code steht unter der [Mozilla Public License 2.0](LICENSE). Bei Weitergabe müssen die Empfänger Zugang zum Quellcode der MPL-Dateien einschließlich ihrer Änderungen erhalten. Für [Name und Gestaltung](docs/de/BRANDING.md) und [Drittanbieter](docs/de/THIRD_PARTY.md) gelten eigene Bedingungen. Beiträge folgen den [Beitragsregeln](docs/de/CONTRIBUTING.md).

> This Source Code Form is subject to the terms of the Mozilla Public
> License, v. 2.0. If a copy of the MPL was not distributed with this
> file, You can obtain one at https://mozilla.org/MPL/2.0/.
