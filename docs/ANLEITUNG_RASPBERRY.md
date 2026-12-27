# Raspberry Pi · Beta

New setups use `axolbeam-pi.local` by default. Existing paired devices keep their network address.

Neue Einrichtungen verwenden standardmäßig `axolbeam-pi.local`. Bereits gekoppelte Geräte behalten ihre Netzwerkadresse.

Use the setup wizard from the source checkout. Check the target drive carefully. **Writing the image erases the selected drive.** Allow several minutes for the first boot. After pairing, connect only the intended USB devices. Choose Check connection and confirm the configured cameras by comparing their live pictures. A listed serial device does not establish that the controller responds. The setup check does not move the machine.

Starte den Assistenten aus dem Quellordner. Prüfe das Ziellaufwerk. **Beim Schreiben wird der gewählte Datenträger gelöscht.** Der erste Start dauert meist zwei bis fünf Minuten. Schließe nach der Kopplung die gewünschten USB-Geräte an. Wähle „Verbindung prüfen“ und vergleiche die Livebilder vor der Bestätigung. Ein erkannter serieller Anschluss bestätigt noch keine Antwort der Steuerung. Diese Prüfung löst keine Fahrt aus.

Use a trusted local network. Do not expose the camera streams to the internet. Use the same USB sockets for identical devices and verify the pictures after reconnecting them.

Nutze ein vertrauenswürdiges lokales Netz. Gib die Kamerastreams nicht ins Internet frei. Verwende für baugleiche Kameras dieselben USB-Anschlüsse und kontrolliere nach dem Umstecken die Zuordnung.
