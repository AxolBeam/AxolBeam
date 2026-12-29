# AxolBeam 0.1.0.3 · Neuerungen

- Das Windows-Setup bietet eine Ordnerwahl und deutsche und englische Texte. Wähle einen neuen Ordner und sichere vor dem Wechsel deine Projekte und Profile.
- Die Einrichtung speichert die Fokusmethode und führt nach den Kameras direkt zur WLAN-Einrichtung. Den Gravur-Feinschliff findest du jetzt im Materialtest.
- Bei der Messung siehst du die Kopfkamera und kannst den erkannten Versatz korrigieren. Wiederhole ein einzelnes Feld bei Bedarf auf einer freien Stelle mit angepasster Leistung.
- Unterstützte Kameraregler erscheinen am Bild. Beim Wechsel zwischen USB und Raspberry Pi bleiben Zuordnung und Kalibrierung erhalten. Kontrolliere die Bilder beim Kameratausch.
- Neue Projekte verwenden `.axb`. Bisherige `.lwk`-Dateien bleiben lesbar und können weiterhin gespeichert werden.
- Die abschließende WLAN-Prüfung und der neue Gravurablauf am Gerät stehen noch aus.

# AxolBeam Beta 2 · Neuerungen

- Neue Profile starten auf Englisch. Deine gespeicherte Sprache bleibt erhalten.
- Englische Hilfe und Glossar zeigen englische Überschriften und Erklärungen. Deutsche Anleitungen liegen unter docs/de.
- Symbolpfad, Supportberichte, Exportnamen und Raspberry-Pi-Einrichtung wurden aktualisiert. Ältere Profile und Projektdateien bleiben lesbar.
- Öffne nur eine Version gleichzeitig. Beide Betas verwenden innerhalb derselben Windows-Variante dasselbe Profil. Sichere deine Projekte vor dem Wechsel.

# AxolBeam Beta 1 · Neuerungen

- Kopf und Schriftzug stehen über dem Menü. Die Anzeige unterscheidet zwischen Pi-Ausfall, getrennter Lasersteuerung und reinem Lesezugriff. Prüfe nach einem Verbindungsverlust den Nullpunkt erneut. Das vollständige Maskottchen begrüßt dich beim ersten Start, am Anfang und Ende der Einrichtung und unter „Über AxolBeam“. Die Lizenztexte findest du offline unter Hilfe → Updates und Lizenz.

- Kameras direkt unter dem Bild zuordnen. Eine kurze Animation zeigt die gewählte Aufgabe.
- Die aktuelle Marke am kleinen Beispiel erkennen und jede Stelle selbst bestimmen.
- Verbundenes WLAN übernehmen, wenn Windows den Namen bereitstellt. Manuell eingegebene Namen bleiben erhalten.
- Gesperrte Fortschrittsdateien beim Kartenschreiben erneut versuchen und das Ergebnis bei Bedarf separat melden. Der erneute Test mit echter SD-Karte steht aus.
- Übersetzungen beim Wechsel zwischen Deutsch und Englisch beibehalten.

![Beispiel für die WLAN-Erkennung unter Windows](../../images/wifi-de.png)

### Einzelbilder und Dateiaustausch

- Die Pi-Einrichtung zeigt die eingerichteten Kameras. Für die Kalibrierung und Markenerkennung werden hochauflösende Einzelbilder angefordert. Der Positionierpunkt ist auf fünf Sekunden eingestellt. Der Fokus-Testpunkt bleibt bei einer Sekunde.
- PDF und PDF-kompatible AI-Dateien werden mit pypdf verarbeitet. Prüfe Beschnitt und Text vor der Ausgabe.

### Community

Prüfe die Kurzmeldung vor dem Öffnen von GitHub. Suche bei Bedarf nach neuen Versionen. Kein automatischer Upload und keine automatische Installation. Die Pi-Einrichtung verwendet eine festgelegte Dateiliste.

[Zur deutschen Projektseite](../../README.de.md)
