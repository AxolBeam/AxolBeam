# Contributing to AxolBeam

English and German reports are welcome. Beiträge auf Deutsch sind willkommen.

### License and sign-off · Lizenz und Bestätigung

Code contributions use the [MPL 2.0](LICENSE). Read the [Developer Certificate of Origin 1.1](DCO.txt) before contributing. Sign off each contribution commit with `git commit -s` only if you can make that certification. The sign-off records your name and email publicly and may remain available indefinitely. It does not transfer copyright. Maintainers check each contribution before merging. Document separate permissions for third-party content.

Für Codebeiträge gilt die [MPL 2.0](LICENSE). Lies vor deinem ersten Beitrag das [DCO 1.1](DCO.txt). Bestätige bei jedem Beitragscommit mit `git commit -s`, dass du den Beitrag nach diesen Bedingungen einreichen darfst. Name und E-Mail-Adresse im Eintrag `Signed-off-by` sind öffentlich und können dauerhaft gespeichert bleiben. Die Bestätigung überträgt kein Urheberrecht. Das Projektteam prüft die Bestätigungen vor der Übernahme. Weise Rechte an Fremdmaterial getrennt nach.

Please follow the [community guidelines](CODE_OF_CONDUCT.md) in every discussion and review.

### Start small

1. Pick a reproducible issue. For changes to device behaviour, describe the proposed behaviour and failure cases first.
2. Fork the public repository and create a branch for one change. Keep unrelated formatting out of the diff.
3. Reproduce the issue with a simulated device and synthetic files. Add a regression test that fails before your fix.
4. Keep German and English strings together. Check the visible label, tooltip and help text in both languages. Include screenshots for visual changes.
5. Open a pull request. Describe what you saw, what changed, the exact tests run and what you could not verify.

### Review

A maintainer reviews every change before merging. Changes to movement, beam control, storage or firmware need explicit review of cancellation, failure and recovery. A successful simulation does not establish hardware compatibility. Never require real hardware or credentials for a pull request check.

Only submit work you can share under the project license. Document the origin of new assets and dependencies. Keep local settings, customer drawings, logs, camera feeds and generated machine files out of commits.

### Kleine Änderungen auf Deutsch

Beschreibe im Issue kurz, was du erwartet hast und wie sich der Fehler im Simulator zeigen lässt. Ändere pro Pull Request nur einen zusammenhängenden Punkt. Lege bei Oberflächenänderungen Bilder beider Sprachen bei und nenne die geprüften Schritte. Verwende erfundene Beispieldaten.

[Architecture · Architektur und Beispiel](ARCHITECTURE.md)
