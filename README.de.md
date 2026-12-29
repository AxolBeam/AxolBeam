<img src="images/header.png" width="320" alt="AxolBeam">

# Sieh vorher, wo deine Zeichnung landet

Zeichne ein Motiv, richte es am Kamerabild deines Werkstücks aus und schicke es per USB oder WLAN an deinen GRBL-Laser. AxolBeam ist eine kostenlose, quelloffene Windows-App für Lasercutter und Gravierer.

**[AxolBeam 0.1.0.3 für Windows 10/11 herunterladen](https://github.com/AxolBeam/AxolBeam/releases/tag/v0.1.0-beta.3)** &nbsp; · &nbsp; [Ohne Laser ausprobieren](docs/de/GETTING_STARTED.md) &nbsp; · &nbsp; [Bildrundgang (Englisch)](DEMO.md) &nbsp; · &nbsp; [English](README.md)

**AxolBeam-Setup-x64.exe** legt einen Startmenüeintrag an. Für **AxolBeam-Portable-x64.zip** entpackst du den ganzen Ordner. Beide x64-Versionen sind unsigniert und laden beim ersten Start rund 275 MB nach. [Windows-Hilfe](docs/de/WINDOWS.md)

[![Die Beispielblume mit den beiden Ebenen Petals und Filigree](images/studio-de.png)](docs/de/GETTING_STARTED.md)

> [!WARNING]
> **Das ist eine Beta, und sie kann echte Geräte steuern.** Die Abnahme an echten Maschinen ist noch offen, vor allem bei Verbindungsabbrüchen und beim Fortsetzen von Aufträgen. Die Bilder auf dieser Seite zeigen simulierte Geräte. Trage eine Schutzbrille, die zu deinem Laser passt, sauge den Rauch ab und lass einen laufenden Laser nie allein. Lies die [Sicherheitshinweise](docs/de/SAFETY.md), bevor du eine Maschine anschließt.

## Was du damit machen kannst

| | |
| --- | --- |
| **Zeichnen** | Formen, Text, Knotenpunkte, Vereinigen und Abziehen, Raster, Bilder nachzeichnen, QR- und Strichcodes. Viele Teile auf einer Platte anordnen. |
| **Dateien mitbringen** | SVG, DXF, Vektor-PDF, kompatible AI-Dateien und LightBurn-Projekte (.lbrn, .lbrn2) öffnen. Prüfe nach dem Import die Maße. |
| **Mit Kamera ausrichten** | Die Übersichtskamera zeigt das ganze Bett. Die Kopfkamera zeigt Details und kann einen Bereich scannen, den du aufziehst. Beide sind optional. |
| **Verbinden, wie es passt** | USB, eine netzwerkfähige GRBL-Steuerung oder ein Raspberry Pi neben dem Laser. |
| **Aufträge fortsetzen** | Nach einer Unterbrechung die Passmarken wiederfinden und die Ausrichtung prüfen, bevor du entscheidest. |
| **Schritt für Schritt einrichten** | Ein Assistent führt durch Verbindung, Nullpunkt, Arbeitsfläche, Tempo, Fokus und Kameras. |
| **Nebenbei lernen** | Drücke **F1** über einem Bedienelement oder suche im Glossar in 169 Begriffen, auf Deutsch und Englisch. |

## Den Laser per Raspberry Pi ins WLAN bringen

Dein PC muss nicht neben der Maschine stehen. Ein Raspberry Pi wird per USB mit Laser und Kameras verbunden, und AxolBeam spricht über dein Heimnetz mit ihm.

| Karte in der App vorbereiten | Beide Kameras prüfen |
| --- | --- |
| ![Einrichtung des Raspberry Pi mit Name und WLAN](images/wifi-de.png) | ![Verbindungsprüfung am Raspberry Pi mit Übersichts- und Kopfkamera](images/pi-de.png) |

- **Einrichtung in AxolBeam.** Die App lädt das aktuelle Raspberry Pi OS Lite, schreibt die SD-Karte und koppelt den Pi mit deinem PC. Dabei **wird der ausgewählte Datenträger gelöscht**.
- **Der Auftrag läuft auf dem Pi.** Er wird vor dem Start vollständig übertragen und soll weiterlaufen, wenn das WLAN zum PC abbricht.
- **Klare Anzeige.** AxolBeam zeigt, ob der Pi nicht erreichbar ist oder die Lasersteuerung fehlt. Eine Wiederverbindung startet nie einen Auftrag.

Die WLAN-Verbindung über den Raspberry Pi funktioniert an einem echten Laser. Das Verhalten bei einem Verbindungsabbruch ist bisher nur im Simulator geprüft. [Anleitung zum Raspberry Pi](docs/de/RASPBERRY.md)

## Was, wenn das Brett mitten im Auftrag verrutscht?

Vor dem Auftrag setzt und bestätigst du Passmarken. Nach einer Unterbrechung kann AxolBeam ihre neue Lage mit der gespeicherten vergleichen. In dieser Simulation wurde das Brett verschoben und gedreht. Die beiden Bilder zeigen die englische Oberfläche.

| Die drei Marken suchen | Die Ausrichtung prüfen |
| --- | --- |
| [![Gelber Suchrahmen um die Kreuze auf dem verschobenen Brett](images/frame-en.png)](images/frame-en.png) | [![Drei erkannte Kreuze und die Zeichnung in Pink darüber](images/review-en.png)](images/review-en.png) |

**Du entscheidest, ob es weitergeht.** Ein Teil des Weges kann doppelt gefahren werden, ein nahtloses Ergebnis ist nicht garantiert. [Alle Schritte ansehen (Englisch)](DEMO.md)

## Läuft es mit meinem Laser?

AxolBeam ist für GRBL-Steuerungen gemacht. Der Assistent vergleicht die Werte deiner Steuerung mit Modellangaben und zeigt dir die Unterschiede. Ein Modell in dieser Liste ist eine Vorlage, kein getestetes Gerät. [Geräteberichte ansehen](https://github.com/AxolBeam/AxolBeam/issues?q=label%3Adevice) oder [einen eigenen schreiben](docs/de/DEVICES.md).

## Mach mit

AxolBeam ist jung, und deine ersten fünf Minuten damit helfen uns am meisten. Programmieren musst du dafür nicht. Du kannst auf Deutsch oder Englisch schreiben.

| Du möchtest … | Hier entlang |
| --- | --- |
| etwas fragen oder dein Werk zeigen | [Diskussionen](https://github.com/AxolBeam/AxolBeam/discussions) |
| berichten, wie dein Laser läuft | [Gerätebericht](docs/de/DEVICES.md) |
| ein Problem melden oder eine Idee vorschlagen | [Neue Meldung](https://github.com/AxolBeam/AxolBeam/issues/new/choose) |
| Übersetzung, Anleitung oder Code verbessern | [Mitmachen](docs/de/CONTRIBUTING.md) |
| unerwartetes Verhalten der Maschine melden | [Vertraulich melden](docs/de/SECURITY.md) |

[Willkommen · Erzähl uns von deiner ersten Zeichnung](https://github.com/AxolBeam/AxolBeam/discussions/5)

Seit dem Umzug schlägt die Update-Suche in Beta 1 und 2 fehl. [Neue Versionen direkt auf GitHub prüfen](https://github.com/AxolBeam/AxolBeam/releases).

Mit **Watch → Custom → Releases** oben auf dieser Seite erfährst du von neuen Versionen.

## Mehr

[Anleitung](docs/de/HILFE.md) · [F1-Hilfe](docs/de/HELP.md) · [Glossar](docs/de/GLOSSARY.md) · [Windows](docs/de/WINDOWS.md) · [Neuerungen](docs/de/CHANGELOG.md) · [So funktionieren die Versionen](docs/de/VERSIONING.md) · [Ausblick](docs/de/ROADMAP.md) · [Drittanbieter](docs/de/THIRD_PARTY.md) · [Quellcode (ZIP)](https://github.com/AxolBeam/AxolBeam/archive/refs/heads/main.zip)

Der Code steht unter der [Mozilla Public License 2.0](LICENSE). Für Name und Logo gelten eigene [Regeln](docs/de/BRANDING.md). AxolBeam ist ein unabhängiges Projekt und steht in keiner Verbindung zu LightBurn Software oder einem Laserhersteller. Produktnamen gehören ihren Inhabern.
