# Windows

[Windows-Download](https://github.com/AxolBeam/AxolBeam/releases/tag/v0.1.0-beta.2) · Setup starten oder die portable ZIP entpacken und AxolBeam.exe öffnen. Bei der ersten Nutzung werden rund 275 MB Bibliotheken von PyPI geladen. Beide Pakete sind unsigniert.

### Wenn Windows warnt

Die Beta-Dateien sind nicht signiert. Windows zeigt deshalb eventuell **Der Computer wurde durch Windows geschützt** und einen unbekannten Herausgeber.

1. Prüfe, ob die Datei von der [Downloadseite von AxolBeam](https://github.com/AxolBeam/AxolBeam/releases/tag/v0.1.0-beta.2) stammt.
2. Öffne PowerShell im Download-Ordner und berechne die Prüfsumme. Setze den Namen deiner Datei ein.

~~~powershell
Get-FileHash .\AxolBeam-0.1.0-beta.2-Windows-x64-Setup.exe
~~~

3. Vergleiche das Ergebnis mit der Zeile dieser Datei in **SHA256.txt** auf der Downloadseite. Groß- und Kleinschreibung ist egal.
4. Stimmen beide überein und du möchtest fortfahren, wähle **Weitere Informationen → Trotzdem ausführen**. Weichen sie ab, lösche die Datei und [melde es uns](SUPPORT.md).

Lass deinen Virenschutz eingeschaltet. Frage an einem verwalteten PC die zuständige Administration.

### Aus dem Quellcode starten

Die [Kurzanleitung](../../GETTING_STARTED.md) zeigt den Start mit Python 3.13 unter Windows. Entpacke das ZIP vollständig. Öffne PowerShell im Ordner mit **pyproject.toml**. Lass die Maschine für das Beispiel getrennt. Beende vor einem Versionswechsel alle Aufträge und die App. Sichere deine Projekte und prüfe die übernommenen Einstellungen.

[Zur deutschen Projektseite](../../README.de.md)
