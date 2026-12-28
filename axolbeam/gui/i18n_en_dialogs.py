"""Englische Fassung der deutschen Dialog- und Assistententexte (Sprache "en").

Die Dialoge (Einrichtungsassistent, Fortsetzen-Assistent, Kamera-Assistenten, Geräte, Regeln ...) sind im Quelltext
deutsch geschrieben. Bei Sprache Englisch ersetzt dieses Modul die deutschen Texte, ohne dass die Quelltexte
umgeschrieben werden:

  * `EN_DIALOGS`: deutscher Text -> englischer Text (ganze Beschriftungen, Sätze und Satzteile). Zahlen im Text
    dürfen sich ändern ("63 mm" statt "30 mm"): sie werden maskiert und wieder eingesetzt.
  * `INVERSE_DE2`: die Umkehrung von `i18n_de.DE2` (deutscher Text -> englisches Original).
  * `_RULES`: Muster für Texte mit Namen und Zahlen ("Auftrag „X“ wurde bei 68 % unterbrochen ...").
  * Teilsätze: Texte, die der Quelltext aus mehreren Stücken zusammensetzt (f-Strings), werden Stück für Stück ersetzt.

Eingehängt wird das Ganze an drei Stellen: `i18n_de_extra.en_of` (wird von den Karten und Docks benutzt), dem
Dialogfilter `DialogTranslator` (übersetzt beim Anzeigen jedes Dialogs) und - nur bei Sprache Englisch - an
`setText`/`setTitle`/`setToolTip`/`setWindowTitle`, damit auch Texte, die erst zur Laufzeit gesetzt werden
(Statuszeilen, Ergebnisse), englisch erscheinen. Bei Deutsch bleibt alles unverändert.
Fachwörter (G-code, Kerf, Homing, Air Assist, Jog, Overlay ...) bleiben stehen; Eigennamen (Gerät, Kamera, Datei) auch.
"""
from __future__ import annotations

import re
from functools import lru_cache

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (QTreeWidget, QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QTabBar,
                               QTableWidget, QWidget)

from . import i18n_de, i18n_de_extra

EN_DIALOGS: dict[str, str] = {}

# ---------------------------------------------------------------------------------------- Cut Settings / Geräteeinstellungen
EN_DIALOGS.update({
    "Tempo des Kopfes in mm pro Minute (60 mm/min = 1 mm/s). Die Obergrenze ist die Höchstgeschwindigkeit des Geräts "
    "($110/$111).":
        "Speed of the head in mm per minute (60 mm/min = 1 mm/s). The upper limit is the top speed of the device "
        "($110/$111).",
    "Speed, Power und Durchgänge aus der Schneidtabelle für die eingetragene Stärke (standardmäßig aus: du gibst die "
    "Werte selbst ein)":
        "Speed, power and passes from the cut table for the entered thickness (off by default: you enter the values "
        "yourself)",
})
EN_DIALOGS.update({
    "Tipp: Halte die Maus über ein Feld, dann siehst du eine kurze Erklärung.":
        "Tip: hold the mouse over a field to see a short explanation.",
    "Unterebene hinzufügen": "Add sub-layer",
    "Schneiden: Fokus ins Material, je Durchgang tiefer. Linie/Fläche: Fokus auf der Oberfläche.":
        "Cut: focus into the material, deeper with each pass. Line/Fill: focus on the surface.",
    "Fläche (gravieren)": "Fill (engrave)", "Linie (gravieren)": "Line (engrave)", "Linie (Gravur)": "Line (engrave)",
    "Offset Fill (gravieren)": "Offset Fill (engrave)",
    "Bei GRBL im Lasermodus (M4) regelt die Firmware die Leistung selbst; Min Power wirkt nur bei Graustufen":
        "With GRBL in laser mode (M4) the firmware controls the power itself; Min Power only has an effect on grayscale",
    "Positiv: Kopf für diese Ebene tiefer (Fokus ins Material)":
        "Positive: head lower for this layer (focus into the material)",
    "Breite der Schnittfuge. Außenkonturen wachsen, Löcher schrumpfen um die halbe Fuge.":
        "Width of the kerf. Outer contours grow, holes shrink by half the kerf.",
    "Noch ohne Wirkung (nicht umgesetzt)": "No effect yet (not implemented)",
    "Noch ohne Wirkung (Rotary gehört zum Gerät, nicht zum Projekt)":
        "No effect yet (the rotary belongs to the device, not to the project)",
    "Noch ohne Wirkung (AxolBeam fährt immer mit $J, sicher abbrechbar)":
        "No effect yet (AxolBeam always moves with $J, which can be cancelled safely)",
    "Noch ohne Wirkung (AxolBeam fragt die Position immer über den Status ab)":
        "No effect yet (AxolBeam always reads the position from the status report)",
    "Nur für Marlin. Beide Formen sind nur am Simulator geprüft, nicht an einem echten Marlin.":
        "Marlin only. Both forms were only tested on the simulator, not on a real Marlin.",
    "Inline (M3 I, Leistung an G1) - ungeprüft": "Inline (M3 I, power on G1) - untested",
    "M3 S / M5 je Strecke - ungeprüft": "M3 S / M5 per segment - untested",
    "Noch ohne Wirkung (AxolBeam zählt Zeichen gegen den 128-Byte-Puffer von GRBL)":
        "No effect yet (AxolBeam counts characters against GRBL's 128-byte buffer)",
    "Start G-code steht am Anfang jeder Ausgabe, End G-code am Ende. Z wird bei diesem Gerät nur relativ gefahren.":
        "Start G-code is placed at the beginning of every output, End G-code at the end. On this device Z only moves "
        "relative.",
    "Füllt die Werte aus $110, $111, $120, $121 und $11 (nur für die Zeitschätzung)":
        "Fills in the values from $110, $111, $120, $121 and $11 (only for the time estimate)",
    "AxolBeam-Pi: bei Verbindungsverlust pausieren nach 10 s":
        "AxolBeam Pi: pause after 10 s if the connection is lost",
    "Ohne Haken läuft ein Auftrag am Pi weiter, wenn das WLAN wegbricht. Mit Haken setzt der Pi nach 10 s ohne "
    "Lebenszeichen vom PC Feed Hold; weiter nur nach Wiederverbindung mit Weiter. Bei M4 ist der Laser im Hold aus; "
    "ein langes Hold kann eine sichtbare Stelle hinterlassen.":
        "Unchecked, a job on the Pi keeps running if the Wi-Fi drops. Checked, the Pi sets Feed Hold after 10 s "
        "without a sign of life from the PC; it continues only after reconnecting with Resume. With M4 the laser is "
        "off during the hold; a long hold can leave a visible mark.",
})

# ---------------------------------------------------------------------------------------- Einrichtungsassistent
EN_DIALOGS.update({
    "Einrichtungsassistent": "Setup Wizard", "Zurück": "Back", "Weiter": "Next", "Schließen": "Close",
    "Überspringen": "Skip", "Übernehmen": "Apply", "Verbinden": "Connect", "Gelesene Werte": "Values read",
    "Nullpunkt": "Origin", "Arbeitsfläche": "Work area", "Geschwindigkeit": "Speed",
    "Ergebnis übernehmen": "Apply result", "Z-Achse": "Z axis", "Kameras / Offsets": "Cameras / offsets",
    "Scan-Offset-Kurve": "Scan offset curve", "Arbeitsfläche Breite": "Work area width",
    "Arbeitsfläche Höhe": "Work area height", "Höchstgeschwindigkeit X": "Maximum speed X",
    "Höchstgeschwindigkeit Y": "Maximum speed Y", "Höchstgeschwindigkeit": "Maximum speed",
    "übersprungen": "skipped", "erledigt": "done", "offen": "open", "aus": "off", "an": "on", "Nein": "No", "Ja": "Yes",
    "Langsam nach außen, Stopp kurz vor dem Rand.": "Slowly outwards, stopping just before the edge.",
    "Hält den Kopf sofort an (Jog abbrechen; während der Homefahrt: Halt und Reset).":
        "Stops the head immediately (cancels the jog; during homing: hold and reset).",
    "Willkommen! Wir richten deinen Laser in ein paar kurzen Schritten ein. Der Laserstrahl bleibt dabei aus, und der "
    "rote STOP hält den Kopf jederzeit an.":
        "Welcome! We will set up your laser in a few short steps. The laser beam stays off, and the red STOP stops "
        "the head at any time.",
    "Der Assistent liest die Werte der Steuerung, erklärt den Nullpunkt und prüft langsam, wie groß die Arbeitsfläche "
    "wirklich ist und wie schnell der Kopf sicher fahren kann. Der Kopf fährt nur, wenn du auf „Fahren“ klickst. Jede "
    "Seite lässt sich überspringen; der Stand wird gespeichert.":
        "The wizard reads the controller's values, explains the origin and slowly checks how large the work area "
        "really is and how fast the head can safely move. The head only moves when you click “Move”. Every page can "
        "be skipped; your progress is saved.",
    "Fragt die USB-Anschlüsse nach einer Steuerung. Dabei bewegt sich nichts.":
        "Asks the USB ports for a controller. Nothing moves.",
    "Simulator (zum Ausprobieren)": "Simulator (to try it out)",
    "Liest die Einstellungen der Steuerung ($$). Nur lesen, nichts bewegt sich.":
        "Reads the controller's settings ($$). Read only, nothing moves.",
    "Verbunden mit: Simulator (Grbl 1.1f). 34 Werte gelesen – weiter mit „Weiter“.":
        "Connected to: Simulator (Grbl 1.1f). 34 values read – continue with “Next”.",
    "Das hat die Steuerung gemeldet. Rote Hinweise bitte vor dem ersten Auftrag beheben.":
        "This is what the controller reported. Please fix red notes before the first job.",
    "Jeder Wert hat darunter eine kurze Erklärung. Mit „Alle Rohwerte“ siehst du die komplette Liste ($$) der "
    "Steuerung.":
        "Each value has a short explanation below it. “All raw values” shows the complete list ($$) of the "
        "controller.",
    "Arbeitsfläche: 443 × 397 mm": "Work area: 443 × 397 mm",
    "Die Steuerung meldet 443 × 397 mm Verfahrweg ($130/$131). Der Flächentest prüft, ob der Kopf das wirklich "
    "schafft.":
        "The controller reports 443 × 397 mm of travel ($130/$131). The area test checks whether the head really "
        "reaches that far.",
    "Laser-Modus an ($32=1): der Laser brennt nur, während sich der Kopf bewegt.":
        "Laser mode on ($32=1): the laser only fires while the head is moving.",
    "Laser-Modus aus ($32=0): Der Laser kann im Stillstand brennen.":
        "Laser mode off ($32=0): the laser can fire while standing still.",
    "Höchstgeschwindigkeit: 6000 mm/min": "Maximum speed: 6000 mm/min",
    "X bis 6000, Y bis 6000 mm/min ($110/$111). Ob das ohne Schrittverlust geht, zeigt der Geschwindigkeitstest.":
        "X up to 6000, Y up to 6000 mm/min ($110/$111). The speed test shows whether this works without losing steps.",
    "X 1000, Y 1000 mm/s² ($120/$121): so schnell kommt der Kopf auf Tempo. Zu hoch kann Schritte kosten, zu "
    "niedrig macht Gravuren langsam.":
        "X 1000, Y 1000 mm/s² ($120/$121): how quickly the head gets up to speed. Too high can lose steps, too low "
        "makes engravings slow.",
    "Die Homefahrt ist eingeschaltet ($22=1): der Kopf kann seine Endschalter suchen und weiß dann genau, wo er steht.":
        "Homing is on ($22=1): the head can search for its limit switches and then knows exactly where it is.",
    "Die Homefahrt ist ausgeschaltet ($22=0): die Steuerung weiß nach dem Einschalten nicht, wo der Kopf steht.":
        "Homing is off ($22=0): after power-on the controller does not know where the head is.",
    "Die Steuerung meldet 63 mm Z-Verfahrweg ($132). Das heißt noch nicht, dass es einen Z-Motor gibt: Standard-GRBL "
    "meldet das auch ohne. Die Seite „Z-Achse“ fragt nach.":
        "The controller reports 63 mm of Z travel ($132). That does not mean there is a Z motor: standard GRBL "
        "reports this even without one. The “Z axis” page will ask.",
    "Die Steuerung meldet 63 mm Z-Verfahrweg ($132). Das heißt noch nicht, dass es einen Z-Motor gibt: Standard-GRBL "
    "meldet diesen Wert auch ohne. Bitte selbst nachsehen.":
        "The controller reports 63 mm of Z travel ($132). That does not mean there is a Z motor: standard GRBL "
        "reports this value even without one. Please check yourself.",
    "Wo ist der Nullpunkt? Der Kopf fährt bei der Homefahrt in eine Ecke; das Bild rechts zeigt, wo der Nullpunkt "
    "(weißer Kreis „0“) der Maschine liegt.":
        "Where is the origin? During homing the head moves into a corner; the picture on the right shows where the "
        "machine origin (white circle “0”) is.",
    "Wo landet ein Auftrag? (Laser-Feld → „Start From“)": "Where does a job end up? (Laser field → “Start From”)",
    "Haus = Ecke der Homefahrt · weißer Kreis „0“ = Nullpunkt mit +X (rot) und +Y (grün) – grau gestrichelt, solange "
    "er nur aus dem Geräteprofil stammt, kräftig nach dem Ecken-Test · roter Punkt = Kopf · blaue Pfeile = gefahrene "
    "Richtungen":
        "House = homing corner · white circle “0” = origin with +X (red) and +Y (green) – dashed gray while it only "
        "comes from the device profile, solid after the corner test · red dot = head · blue arrows = directions moved",
    "Kennst du die Ecke, in die der Kopf bei der Homefahrt fährt? Dann klicke sie im Bild an. Sonst lass ihn fahren "
    "und schau zu.":
        "Do you know the corner the head moves to when homing? Then click it in the picture. Otherwise let it move "
        "and watch.",
    "Homefahrt fahren und Ecke erkennen": "Run homing and detect the corner", "Weiß ich nicht": "I don't know",
    "Kopf steht in der Nullpunkt-Ecke – bestätigen": "Head is in the origin corner – confirm",
    "Ohne Homefahrt: Maschine aus, Kopf von Hand in die Nullpunkt-Ecke schieben, wieder einschalten, dann hier "
    "bestätigen. Erst danach fährt der Assistent.":
        "Without homing: switch the machine off, push the head by hand into the origin corner, switch it on again, "
        "then confirm here. Only then does the wizard move the head.",
    "Laut Einstellungen ($23) fährt der Kopf wohl nach vorne links. Stimmt das? Sonst andere Ecke anklicken.":
        "According to the settings ($23) the head probably moves to the front left. Is that right? Otherwise click "
        "another corner.",
    "Schritt 2: Ecken- und Richtungstest": "Step 2: Corner and direction test",
    "Ich habe den Hinweis gelesen – Nullpunkt trotzdem übernehmen":
        "I have read the note – apply the origin anyway",
    "Der Kopf fährt langsam zum Nullpunkt der Maschine (X 0 / Y 0), dann ein Stück in +X und ein Stück in +Y. Du "
    "sagst nach jeder Fahrt, was du gesehen hast.":
        "The head slowly moves to the machine origin (X 0 / Y 0), then a little in +X and a little in +Y. After each "
        "move you tell the wizard what you saw.",
    "Fahrt 1 von 3: Kopf an den Nullpunkt": "Move 1 of 3: head to the origin",
    "Fahrt 2 von 3: ein Stück in +X": "Move 2 of 3: a little in +X",
    "Fahrt 3 von 3: ein Stück in +Y": "Move 3 of 3: a little in +Y",
    "Klicke auf „Fahren“ und schau auf den Kopf.": "Click “Move” and watch the head.",
    "Klicke wieder auf „Fahren“, wenn alles frei ist.": "Click “Move” again when everything is clear.",
    "Nach jeder Fahrt: ruhig gefahren? Klackt oder stößt er an, antworte „Nein“.":
        "After each move: did it run smoothly? If it clicks or hits something, answer “No”.",
    "Der Kopf fährt langsam von innen an die Ränder heran – nie in den Endschalter. Klackt, rattert oder stößt er "
    "an, antworte „Nein“: Dann wird diese Seite vorsichtig enger getestet.":
        "The head slowly approaches the edges from the inside – never into the limit switch. If it clicks, rattles or "
        "hits something, answer “No”: that side is then tested more carefully, closer in.",
    "Tempo der Erkundungsfahrten (höchstens 1500 mm/min).": "Speed of the exploration moves (at most 1500 mm/min).",
    "Gemeldet: 443 × 397 mm ($130/$131). Der Test bleibt 2 mm vom Rand weg und fährt mit 1000 mm/min.":
        "Reported: 443 × 397 mm ($130/$131). The test stays 2 mm away from the edge and moves at 1000 mm/min.",
    "Flächentest beginnen": "Start area test", "Flächentest neu beginnen": "Restart area test",
    "Der Kopf fährt schnell hin und her und zurück zur Marke. Steht er danach daneben, ist das Tempo zu hoch.":
        "The head moves quickly back and forth and returns to the mark. If it ends up next to it, the speed is too "
        "high.",
    "Schnell hin und her – und zurück zur Marke": "Quickly back and forth – and back to the mark",
    "Klebe dazu ein Stück Klebeband unter den Kopf und mache einen Strich. Die Beschleunigung wird hier nicht "
    "getestet – dafür müsste der Assistent Werte in die Firmware schreiben. Sie bleibt wie gelesen ($120/$121).":
        "To do this, stick a piece of tape under the head and make a mark. Acceleration is not tested here – that "
        "would require the wizard to write values into the firmware. It stays as read ($120/$121).",
    "Mit Kopfkamera prüfen (statt selbst hinsehen)": "Check with head camera (instead of looking yourself)",
    "Hake ab, was AxolBeam in dein Geräteprofil übernehmen soll.":
        "Check what AxolBeam should apply to your device profile.",
    "Das ändert nichts an der Steuerung, es werden keine Firmware-Werte geschrieben.":
        "This does not change the controller; no firmware values are written.",
    "Ins Geräteprofil übernehmen": "Apply to device profile",
    "Für Fortgeschrittene: auch in die Steuerung schreiben": "For advanced users: also write to the controller",
    "Normalerweise nicht nötig. Nur wenn die Steuerung selbst die getesteten Werte kennen soll ($110/$111, "
    "$130/$131). Vorher wird eine Sicherung aller Werte als Datei gespeichert, und du siehst die Liste alt → neu.":
        "Normally not necessary. Only if the controller itself should know the tested values ($110/$111, "
        "$130/$131). Before that, a backup of all values is saved to a file, and you see the list old → new.",
    "In die Steuerung schreiben …": "Write to controller …", "In die Steuerung schreiben": "Write to controller",
    "Nichts zu übernehmen: Das Profil hat schon diese Werte.":
        "Nothing to apply: the profile already has these values.",
    "Nichts ausgewählt.": "Nothing selected.",
    "Hat dein Gerät eine motorische Z-Achse?": "Does your device have a motorized Z axis?",
    "Fährt ein Motor den Kopf (oder das Bett) hoch und runter?":
        "Does a motor move the head (or the bed) up and down?",
    "Gemeint ist ein Motor – nicht das Verstellen von Hand.": "This means a motor – not adjusting by hand.",
    "Nein, keine Z-Achse": "No, no Z axis",
    "Deine Steuerung meldet keine Z-Achse ($132 fehlt oder ist 0). Diese Seite wird übersprungen. Hast du doch eine "
    "motorische Z-Achse, klicke unten auf „Ja“.":
        "Your controller reports no Z axis ($132 is missing or 0). This page will be skipped. If you do have a "
        "motorized Z axis, click “Yes” below.",
    "Kleine Schritte testen: „Hoch“ heißt weg vom Material.": "Test small steps: “Up” means away from the material.",
    "Achtung: Bei manchen Steuerungen (z. B. TS2) setzt $HZ (nur Z homen) alle Achsen auf 0. Z deshalb nicht einzeln "
    "homen, sondern immer die ganze Homefahrt ($H).":
        "Caution: on some controllers (e.g. TS2) $HZ (home Z only) sets all axes to 0. So do not home Z on its own; "
        "always run the full homing ($H).",
    "Z-Einstellungen ins Profil übernehmen": "Apply Z settings to the profile",
    "Weiter mit den vorhandenen Werkzeugen": "Continue with the existing tools",
    "Plattenstärke eintragen": "Enter plate thickness",
    "Trage die Plattenstärke im Laser-Feld ein (Feld „Plattenstärke“, mit dem Messschieber gemessen).":
        "Enter the plate thickness in the Laser panel (field “Plate thickness”, measured with calipers).",
    "Ist der Kopf eben ": "Did the head move ", "runter (zum Material)": "down (towards the material)",
    "Gut, die Z-Richtung stimmt.": "Good, the Z direction is correct.",
    "Dann ist die Z-Richtung umgekehrt: „Z-Richtung umkehren“ ist jetzt angehakt. Mit „Übernehmen“ wird das "
    "gespeichert.":
        "Then the Z direction is reversed: “Reverse Z direction” is now checked. “Apply” saves it.",
    "Antwort: Nein, keine Z-Achse – die Z-Schritte entfallen.": "Answer: No, no Z axis – the Z steps are skipped.",
    "Ohne Kamera: Versatz von Hand": "Without a camera: offset by hand",
    "Keine Kamera eingerichtet: Versatz Kamera ↔ Laserpunkt von Hand eintragen.":
        "No camera set up: enter the camera ↔ laser spot offset by hand.",
    "Trage ein, wie weit die Bildmitte einer Kopfkamera vom Laserpunkt entfernt ist. Messen: einen Punkt brennen, "
    "dann den Abstand mit dem Lineal messen. Rechts und hinten = plus.":
        "Enter how far the image center of a head camera is from the laser spot. To measure: burn a dot, then "
        "measure the distance with a ruler. Right and back = plus.",
    "Gerät hat einen Zeiger mit Versatz zum Laserpunkt": "Device has a pointer offset from the laser spot",
    "Versätze übernehmen": "Apply offsets",
    "Die vorhandenen Assistenten richten deine Kameras ein. Am besten in dieser Reihenfolge: Linse, dann "
    "Ausrichtung, dann Kamerahöhe.":
        "The existing wizards set up your cameras. Best in this order: lens, then alignment, then camera height.",
    "Kamerahöhe & Lage": "Camera height & pose", "Übersichtskamera": "Overview camera",
    "Kamera hinzufügen …": "Add camera …",
    "Gleicht den Versatz der Rückzeilen beim Gravieren aus. Optional, geht auch später.":
        "Compensates the offset of the return lines when engraving. Optional, can be done later.",
    "Beim Gravieren fährt der Kopf hin und zurück. Bei hohem Tempo liegen die Rückzeilen oft etwas versetzt – Kanten "
    "werden dann ausgefranst. Ablauf: 1. Testmuster brennen (hier brennt der Laser – über den normalen Start mit "
    "allen Schutzprüfungen). 2. Je Feld messen, wie weit die Rückzeilen rechts (+) oder links (−) von den Hinzeilen "
    "liegen. 3. Kurve übernehmen.":
        "When engraving, the head moves back and forth. At high speed the return lines are often slightly shifted – "
        "edges then look ragged. Procedure: 1. Burn the test pattern (the laser fires here – via the normal Start "
        "with all safety checks). 2. For each field, measure how far the return lines are to the right (+) or left "
        "(−) of the forward lines. 3. Apply the curve.",
    "Unterste Zeile im Bild läuft nach rechts (Standard)": "Bottom line in the picture runs to the right (default)",
    "Unterste Zeile im Bild läuft nach links": "Bottom line in the picture runs to the left",
    "Nur für die Messung mit der Kopfkamera: welche Zeilen die Hinzeilen sind.":
        "Only for measuring with the head camera: which lines are the forward lines.",
    "Versatz Rückzeile (mm)": "Return line offset (mm)",
    "Der rote STOP-Knopf oben bricht den Testbrand sofort ab (wie Stop im Hauptfenster, Laser aus). Schließen des "
    "Assistenten bricht ihn ebenfalls ab.":
        "The red STOP button at the top aborts the test burn immediately (like Stop in the main window, laser off). "
        "Closing the wizard also aborts it.",
    "Testbrand läuft – der rote STOP-Knopf bricht ihn sofort ab (Laser aus).":
        "Test burn running – the red STOP button aborts it immediately (laser off).",
    "Testbrand abgebrochen (STOP). Der Laser ist aus.": "Test burn aborted (STOP). The laser is off.",
    "Hinfahren und messen": "Move there and measure", "Nur mit eingemessener Kopfkamera.":
        "Only with a calibrated head camera.",
    "Die Kopfkamera ist nicht eingemessen.": "The head camera is not calibrated.",
    "Kein Bild von der Kopfkamera.": "No image from the head camera.",
    "Kurve ins Geräteprofil übernehmen": "Apply curve to device profile",
    "Alle Versätze sind 0: nichts zu korrigieren, die Kurve bleibt aus.":
        "All offsets are 0: nothing to correct, the curve stays off.",
    "Geschafft! Das ist erledigt.": "Setup summary",
    "Übersprungene Seiten kannst du jederzeit über Laser Tools → Einrichtungsassistent nachholen.":
        "You can catch up on skipped pages at any time via Laser Tools → Setup Wizard.",
    "Hinweis: Die Testergebnisse wurden noch nicht ins Profil übernommen (Seite „Ergebnis übernehmen“).":
        "Note: the test results have not been applied to the profile yet (page “Apply result”).",
    "Vor der ersten Fahrt": "Before the first move", "Bitte prüfen und abhaken:": "Please check and tick off:",
    "Alles geprüft – weiter": "All checked – continue",
    "Bestätigt: Der Kopf stand beim Einschalten in der Nullpunkt-Ecke. Nach einem STOP mit Reset, einem Alarm oder "
    "neuem Verbinden fragt der Assistent noch einmal.":
        "Confirmed: the head was in the origin corner at power-on. After a STOP with reset, an alarm or reconnecting, "
        "the wizard asks again.",
    "In welche Ecke ist der Kopf bei der Homefahrt gefahren?": "Which corner did the head move to when homing?",
    "Homefahrt läuft … (STOP hält sie an)": "Homing in progress … (STOP halts it)",
    "Ohne Angabe zur Homefahrt. Der Ecken-Test funktioniert trotzdem.":
        "No information about homing. The corner test still works.",
    "Kopf in die Nullpunkt-Ecke": "Head to the origin corner",
    "Dein Gerät hat keine Homefahrt ($22=0). Es nimmt beim Einschalten an, dass der Kopf auf dem Nullpunkt steht. "
    "Deshalb vor der ersten Fahrt: Maschine ausschalten, den Kopf von Hand in die Nullpunkt-Ecke schieben (weißt du "
    "sie nicht: meist vorne links), wieder einschalten und dann „Kopf steht in der Nullpunkt-Ecke – bestätigen“ "
    "klicken. Weißt du, in welche Ecke die Maschine gehört, gib sie zusätzlich an – sonst „Weiß ich nicht“.":
        "Your device has no homing ($22=0). At power-on it assumes the head is at the origin. So before the first "
        "move: switch the machine off, push the head by hand into the origin corner (if you do not know it: usually "
        "front left), switch it on again and then click “Head is in the origin corner – confirm”. If you know which "
        "corner the machine belongs in, also select it – otherwise “I don't know”.",
    "Noch nicht bestätigt: Der Assistent fährt erst danach.": "Not confirmed yet: the wizard only moves afterwards.",
    "Noch nicht verbunden. Laser einschalten, per USB anstecken und auf „Laser suchen“ klicken. Zum Ausprobieren gibt "
    "es den Simulator.":
        "Not connected yet. Switch the laser on, plug it in via USB and click “Find laser”. There is the simulator "
        "for trying things out.",
    "Noch nicht verbunden. Laser einschalten, per USB anstecken und auf „Laser suchen“ klicken.":
        "Not connected yet. Switch the laser on, plug it in via USB and click “Find laser”.",
    " Zum Ausprobieren gibt es den Simulator.": " There is the simulator for trying things out.",
    "Kein Laser gefunden. Ist er eingeschaltet und per USB verbunden?":
        "No laser found. Is it switched on and connected via USB?",
    "Erst mit dem Laser verbinden.": "Connect to the laser first.",
    "Noch keine Werte gelesen (Seite „Verbinden“).": "No values read yet (page “Connect”).",
    "Noch keine Werte gelesen.": "No values read yet.",
    "\nAuf der Seite „Nullpunkt“ kannst du die Homefahrt fahren.":
        "\nOn the “Origin” page you can run homing.",
    "Der gespeicherte Stand stammt von einer anderen Steuerung (Firmware bzw. Schritte pro mm passen nicht). Der "
    "Assistent beginnt deshalb neu.":
        "The saved progress comes from a different controller (firmware or steps per mm do not match). The wizard "
        "therefore starts over.",
    "Werte konnten nicht gelesen werden: ": "Values could not be read: ", "Werte nicht lesbar: ": "Values not readable: ",
    "Schritt nicht gefahren (Sicherheitsprüfung):\n": "Step not moved (safety check):\n",
    "Fahrt nicht möglich: ": "Move not possible: ",
    "Die Verbindung zur Steuerung ist während der Fahrt abgebrochen. Die Fahrt gilt als abgebrochen; bitte neu "
    "verbinden und die Position prüfen (Homefahrt).":
        "The connection to the controller was lost during the move. The move counts as aborted; please reconnect and "
        "check the position (homing).",
    "Die Verbindung zur Steuerung ist abgebrochen.": "The connection to the controller was lost.",
    "Die Verbindung zur Steuerung ist abgebrochen: ": "The connection to the controller was lost: ",
    "Homefahrt nicht fertig: ": "Homing not finished: ",
    ". Die Fahrt ist abgebrochen, die Position ist nicht mehr sicher. Bitte zuerst die Homefahrt (Seite „Nullpunkt“) "
    "bzw. den Kopf von Hand in die Nullpunkt-Ecke schieben, dann den Schritt neu fahren.":
        ". The move was aborted and the position is no longer safe. Please run homing first (page “Origin”) or push "
        "the head by hand into the origin corner, then repeat the step.",
    " s nicht mehr (kein Statusbericht). Der Assistent hat STOP gesendet. Bitte Kabel und Steuerung prüfen, neu "
    "verbinden und die Position prüfen.":
        " s (no status report). The wizard sent STOP. Please check the cable and the controller, reconnect and check "
        "the position.",
    "Die Fahrt dauert ungewöhnlich lange (über ": "The move is taking unusually long (over ",
    " s). Der Assistent hat STOP gesendet. Bitte die Maschine prüfen.":
        " s). The wizard sent STOP. Please check the machine.",
    " (Auftrag abgebrochen)": " (job aborted)", " (Halt und Reset)": " (hold and reset)",
    "Gestoppt (Halt und Reset): Die Position ist nicht mehr sicher, bitte erst die Homefahrt.":
        "Stopped (hold and reset): the position is no longer safe, please run homing first.",
    "Gestoppt. Wenn die Position unsicher ist: erst Homing, dann den Schritt neu fahren.":
        "Stopped. If the position is uncertain: run homing first, then repeat the step.",
    "Bitte auf „": "Please click “", "“ klicken. Der Kopf fährt erst dann.": "”. The head only moves then.",
    "“ klicken, wenn alles frei ist. Der Kopf fährt erst dann.": "” when everything is clear. The head only moves then.",
    "Weiter zum nächsten Schritt.": "Continue to the next step.", "Ja, genau auf der Marke": "Yes, exactly on the mark",
    "auf der Marke": "on the mark",
    "Kein Ecken-Test möglich: ": "No corner test possible: ", " Klicke die Ecke im Bild an.":
        " Click the corner in the picture.", " Klicke auf die passende Richtung.": " Click the matching direction.",
    "\n\nDer Nullpunkt wird NICHT übernommen. Bitte „Test neu beginnen“.":
        "\n\nThe origin will NOT be applied. Please “Restart test”.",
    "Homefahrt fährt nach ": "Homing goes to ",
    ". Das passt zu $23 und zum Nullpunkt aus dem Ecken-Test.": ". This matches $23 and the origin from the corner test.",
    ". Ecke und Richtungen passen zusammen. Er wird auf der Seite „Ergebnis übernehmen“ ins Profil geschrieben.":
        ". Corner and directions match. It will be written to the profile on the “Apply result” page.",
    ".\n\nVorläufiger Hinweis (der Ecken-Test in Schritt 2 prüft das gleich genauer): ":
        ".\n\nPreliminary note (the corner test in step 2 checks this more precisely): ",
    "Laut Einstellungen ($23) fährt der Kopf wohl nach ": "According to the settings ($23) the head probably moves to ",
    ". Stimmt das? Sonst andere Ecke anklicken.": ". Is that right? Otherwise click another corner.",
    "Flächentest nicht möglich: ": "Area test not possible: ",
    "Geschwindigkeitstest nicht möglich: ": "Speed test not possible: ",
    "Nutzbare Fläche: ": "Usable area: ", " mm vom Rand weg und fährt mit ": " mm away from the edge and moves at ",
    "Profil nicht gespeichert: ": "Profile not saved: ",
    "Diese Werte werden in die Steuerung geschrieben:\n\n": "These values will be written to the controller:\n\n",
    "\n\nVorher wird eine Sicherung aller Werte gespeichert in:\n":
        "\n\nBefore that, a backup of all values is saved to:\n",
    " (geprüft)": " (checked)", " – NICHT bestätigt, bitte prüfen": " – NOT confirmed, please check",
    " mm Z-Verfahrweg ($132). Das heißt noch nicht, dass es einen Z-Motor gibt: Standard-GRBL meldet diesen Wert "
    "auch ohne. Bitte selbst nachsehen.":
        " mm of Z travel ($132). That does not mean there is a Z motor: standard GRBL reports this value even "
        "without one. Please check yourself.",
    " mm (im Geräteprofil gespeichert; Startwert beim Einmessen einer Kopfkamera).":
        " mm (saved in the device profile; start value when calibrating a head camera).",
    "Über Feld ": "Over field ", "Kurve mit ": "Curve with ",
    " Punkten übernommen, Scan-Offset eingeschaltet.": " points applied, scan offset switched on.",
    " Wert(e) ins Geräteprofil „": " value(s) to the device profile “", "Übernommen: ": "Applied: ",
    "Geräteprofil „": "Device profile “", "Du warst zuletzt auf der Seite „": "You were last on the page “",
    "“. Zum Weitermachen bitte erst verbinden: Der Stand wird mit dem Gerät verglichen.":
        "”. To continue, please connect first: the saved progress is compared with the device.",
    "Der gespeicherte Stand gehört zum Gerät „": "The saved progress belongs to the device “",
    "“, nicht zu „": "”, not to “",
    "“. Der Assistent beginnt deshalb neu (die alten Ergebnisse werden nicht übernommen).":
        "”. The wizard therefore starts over (the old results are not applied).",
    " Werte gelesen – weiter mit „Weiter“.": " values read – continue with “Next”.",
    "Verbunden mit: ": "Connected to: ", " von 3: ": " of 3: ",
    "Homefahrt: Ecke": "Homing: corner",
    "hinten rechts": "back right", "hinten links": "back left", "vorne rechts": "front right",
    "vorne links": "front left",
})
# ---------------------------------------------------------------------------------------- Fortsetzen (Dialog und Assistent)
EN_DIALOGS.update({
    "Unterbrochenen Auftrag fortsetzen": "Resume Interrupted Job",
    "Z-Höhe messen": "Measure Z height", "Z-Höhe messen …": "Measure Z height …",
    "Das Material liegt unverändert (nicht bewegt, nicht neu aufgelegt)":
        "The material is unchanged (not moved, not repositioned)",
    "Fortsetzen später: Laser > Unterbrochenen Auftrag fortsetzen …": "Resume later: Laser > Resume Interrupted Job …",
    "Später": "Later", "Fortsetzen": "Resume", "Verwerfen": "Discard",
    "Auftrag „Probe“ wurde bei 68 % unterbrochen (Zeile 30, Verbindung verloren: USB). Fortsetzen?":
        "Job “Probe” was interrupted at 68 % (line 30, connection lost: USB). Resume?",
    "Verbindung verloren": "connection lost", "Verbindung verloren: ": "connection lost: ",
    "Die Passmarken liegen spiegelverkehrt: Werkstück umgedreht? So nicht fortsetzen.":
        "The registration marks are mirrored: was the workpiece flipped? Do not resume like this.",
    "Dieser Auftrag hat keine Passmarken.": "This job has no registration marks.",
    "Passmarken ins Material lasern, damit du bei einem Abbruch das Werkstück wieder hinlegen kannst?":
        "Laser registration marks into the material so you can put the workpiece back after an abort?",
    "Drei kleine Passmarken mit 8 % Leistung, 6 mm neben den Teilen. Das Material muss dort noch reichen.":
        "Three small registration marks at 8 % power, 6 mm beside the parts. The material must be large enough there.",
    "Antwort merken (zurücksetzen: Einstellungen > Editor)": "Remember answer (reset: Settings > Editor)",
    "Passmarken mit der Kamera suchen": "Find registration marks with the camera",
    "Rest des Auftrags mit dieser Verschiebung/Drehung lasern": "Laser the rest of the job with this shift/rotation",
    "Unterbrochenen Auftrag verwerfen? Er kann danach nicht mehr fortgesetzt werden.":
        "Discard the interrupted job? It cannot be resumed afterwards.",
    "Es läuft ein Auftrag.": "A job is running.",
    "Der Auftrag lief über den AxolBeam-Pi: mit dem Pi verbinden.":
        "The job ran via the AxolBeam Pi: connect to the Pi.",
    "Steuerung ist im Alarm: Homing.": "The controller is in alarm: run homing.",
    "Erst eine neue Referenzmessung nach der Unterbrechung (Z-Höhe messen), wie beim Start.":
        "First a new reference measurement after the interruption (Measure Z height), as at the start.",
    "Kein unterbrochener Auftrag.": "No interrupted job.",
    "Kein unterbrochener Auftrag (oder er läuft noch am Pi).": "No interrupted job (or it is still running on the Pi).",
    "Unterbrochener Auftrag „": "Interrupted job “",
    "Die Passmarken passen nicht zusammen (Restfehler ": "The registration marks do not match (residual error ",
    " mm). Genauer anfahren oder anklicken.": " mm). Move more precisely or click them.",
    "  Passmarken von Hand zeigen (Kopf auf die Passmarke fahren oder im Kamerabild klicken).":
        " Point out the registration marks by hand (move the head onto the mark or click in the camera image).",
    "Die Kopfkamera ist nicht ausgerichtet (Versatz zum Laser fehlt).":
        "The head camera is not aligned (offset to the laser is missing).",
    " übernommen (": " applied (", " von 3).": " of 3).",
    "Werkstück bewegt? Passmarken wiederfinden:": "Workpiece moved? Find the registration marks again:",
    " Nur Verwerfen möglich.": " Only discarding is possible.",
    "Der Prüfpunkt ist ": "The checkpoint is ", " Tage alt: nicht mehr fortsetzen, verwerfen.":
        " days old: do not resume, discard.",
    "Anderes Gerät: der Auftrag lief auf „": "Different device: the job ran on “", "“, gewählt ist „": "”, selected is “",
    "Erst Homing ($H): nach der Unterbrechung ist die Position nicht sicher.":
        "Run homing first ($H): after the interruption the position is not safe.",
    "Ohne Prüfpunkt ist der Z-Bezug unbekannt: Z automatisch einschalten und neu messen.":
        "Without a checkpoint the Z reference is unknown: switch Z automation on and measure again.",
    "Plattenstärke war ": "Plate thickness was ",
    "Bett-Null ist ungültig: Kopf auf das Bett fokussieren und „Bett-Null hier setzen“.":
        "Bed zero is invalid: focus the head on the bed and use “Set bed zero here”.",
    "Der Werkstück-Nullpunkt (G54) hat sich geändert: Auftrag passt nicht mehr.":
        "The work origin (G54) has changed: the job no longer fits.",
    "Kein Prüfpunkt auf diesem PC: Startposition wie beim Start herstellen.":
        "No checkpoint on this PC: restore the start position as at the start.",
    "Kopf steht auf Passmarke ": "Head is on registration mark ",
    "Prüfpunkt für Fortsetzen nicht geschrieben: ": "Checkpoint for resuming not written: ",
    "läuft": "running", "lädt": "loading", "geprüft": "checked",
    "Gerät: ": "Device: ", " über AxolBeam-Pi": " via AxolBeam Pi", ", Platte ": ", plate ",
    "“ lief über den AxolBeam-Pi; nach dem Verbinden mit dem Pi wird gezeigt, wie er ausgegangen ist.":
        "” ran via the AxolBeam Pi; after connecting to the Pi you will see how it ended.",
    "Z ohne Automatik: Fokus von Hand wie beim Start einstellen.": "Z without automation: set the focus by hand as at "
        "the start.",
    "“: zurückstellen oder verwerfen.": "”: put it back or discard it.",
    "Werkstück-Nullpunkt (G54) noch nicht gemeldet, nicht geprüft.": "Work origin (G54) not reported yet, not checked.",
    " mm zu groß.": " mm too large.",
    "Bestätigen, dass das Material nicht bewegt wurde": "Confirm that the material was not moved",
    "Verschobener Auftrag passt nicht: ": "The shifted job does not fit: ",
    "“ ab Zeile ": "” from line ",
    " Zeilen vor der Unterbrechung, diese Stelle wird doppelt gelasert)":
        " lines before the interruption, this area is lasered twice)",
    "Fortsetzen ab Zeile ": "Resuming from line ",
    "\nDer Auftrag läuft ohne Passmarken.": "\nThe job runs without registration marks.",
    "Unterbrochener Auftrag am Pi nicht lesbar: ": "Interrupted job on the Pi not readable: ",
    ", oder die Passmarken wiederfinden.": ", or find the registration marks again.",
    "; seine Koordinaten stimmen erst nach dem Homing wieder.":
        "; its coordinates are only correct again after homing.",
    "Am Pi nicht verworfen: ": "Not discarded on the Pi: ",
    "Passmarken: Kopf fährt zu Passmarke ": "Registration marks: head moves to mark ",
    " gefunden bei X": " found at X", " im Kamerabild nicht gefunden.": " not found in the camera image.",
    "Der Nutzer-Nullpunkt wurde geändert: erst wieder auf den alten Punkt setzen (":
        "The user origin was changed: first set it back to the old point (",
    "Der Auftrag lief ab der damaligen Kopfposition": "The job ran from the head position at that time",
    "Erst die Maschine bereit machen: Homefahrt und Höhe messen. Danach geht es weiter.":
        "First get the machine ready: homing and height measurement. Then continue.",
    "Holz liegt unverändert": "Wood is unchanged", "Ich habe das Holz bewegt": "I moved the wood",
    "Hat sich das Holz seit der Unterbrechung bewegt? Du darfst es jetzt auch selbst verschieben oder neu auflegen.":
        "Has the wood moved since the interruption? You may also move it or reposition it yourself now.",
    "Nur möglich, wenn der Auftrag Passmarken hatte.": "Only possible if the job had registration marks.",
    "Automatische Kontrastverstärkung des Kamerabilds (0 = aus)": "Automatic contrast enhancement of the camera "
        "image (0 = off)",
    "Passmarken lieber von Hand mit dem Pilotlaser anfahren": "Move to the registration marks by hand with the pilot laser instead",
    "Such das gebrannte Rechteck mit den drei Passmarken drumherum und zieh einen Rahmen um das Ganze (etwa so groß wie "
    "das blaue Rechteck). Das genaue Finden übernimmt AxolBeam.":
        "Find the burned rectangle with the three registration marks around it and drag a frame around the whole thing "
        "(about the size of the blue rectangle). AxolBeam does the exact finding.",
    "Der Kopf fährt zu den Passmarken und die Kamera findet sie selbst. Der Strahl bleibt dabei aus.":
        "The head moves to the registration marks and the camera finds them itself. The beam stays off.",
    "Alles bereit. Das Fortsetzen beginnt etwas vor der Unterbrechung, damit nichts fehlt.":
        "All ready. Resuming starts a little before the interruption so nothing is missing.",
    "1 · Unterbrochener Auftrag": "1 · Interrupted job",
    "Der Kopf fährt zu den Passmarken …": "The head moves to the registration marks …",
    "Kamerabild wird geholt …": "Fetching the camera image …",
    "so groß liegt die Gruppe (Rahmen so groß ziehen)": "this is how large the group is (drag the frame this size)",
    "Fahr den Kopf mit den Pfeilen auf die Mitte der Passmarke (der Pilotlaser zeigt die Stelle) und tippe dann auf "
    "den passenden Knopf. ":
        "Move the head with the arrows onto the center of the registration mark (the pilot laser shows the spot) and then tap the "
        "matching button. ",
    "Bitte oben wählen, ob das Material bewegt wurde.": "Please choose above whether the material was moved.",
    "Bitte oben wählen, ob das Holz bewegt wurde.": "Please choose above whether the wood was moved.",
    "✓ Höhe": "✓ Height", "○ Höhe": "○ Height",
    "Pilotlaser\n(leuchtet 5 Sekunden)": "Pilot laser\n(on for 5 s)",
    "Pilotlaser (leuchtet 5 Sekunden)": "Pilot laser (on for 5 s)",
    "so viele Zeilen vor der Unterbrechung neu beginnen": "restart this many lines before the interruption",
    "Der Pilotlaser (ein sehr schwacher Strahl) zeigt die Stelle 5 Sekunden lang. Nimm die kleinen Schritte für das "
    "letzte Zehntel Millimeter. Mach das für alle drei Passmarken.":
        "The pilot laser (a very weak beam) shows the spot for 5 seconds. Use the small steps for the last tenth of "
        "a millimeter. Do this for all three registration marks.",
    "Aufnahme": "Capture", "Spiegelverkehrt": "Mirrored",
})

# ---------------------------------------------------------------------------------------- Kamera-Dialoge und -Assistenten
EN_DIALOGS.update({
    "Overhead (fest über dem Bett)": "Overhead (fixed above the bed)", "Head (fährt mit dem Kopf)":
        "Head (moves with the head)", "Sonstige (nur Live-Bild)": "Other (live image only)",
    "Auflösung / Bildrate": "Resolution / frame rate",
    "Precalibrated Camera (keine Korrektur)": "Precalibrated Camera (no correction)",
    "dshow:<Name>[@1920x1080], endoskop, http://…, rtsp://…, file:<Bild oder Ordner>":
        "dshow:<name>[@1920x1080], endoscope, http://…, rtsp://…, file:<image or folder>",
    "Hauptkamera (Vorschau läuft immer über sie)": "Main camera (the preview always runs through it)",
    "Mit Linsenkalibrierung genügt eine Ausrichtung; ausführlich mit Prüfung im Assistenten „Kamerahöhe & Lage“ "
    "(Rechtsklick auf die Kamera)":
        "With lens calibration one alignment is enough; detailed with checks in the “Camera height & pose” wizard "
        "(right-click the camera)",
    "Im Hausnetz freigeben (sonst nur dieser Rechner)": "Share on the home network (otherwise this PC only)",
    "Dann kann jedes Gerät im Heimnetz die Kameras sehen. Nur in einem vertrauten Netz einschalten.":
        "Then every device on the home network can see the cameras. Only switch on in a trusted network.",
    "Kopf nach dem Foto zurückfahren": "Return head after the photo",
    "Foto nach Verbinden und Homefahrt aktualisieren": "Update photo after connecting and homing",
    "Erst ein Gerät wählen oder eine Adresse eingeben.": "First choose a device or enter an address.",
    "  ⚠ passt nicht zur Linse – neu ausrichten": "  ⚠ does not match the lens – align again",
    "  ⚠ anderes Bildformat als die Kamera jetzt – neu ausrichten":
        "  ⚠ different image format than the camera now – align again",
    "Kamerahöhe": "Camera height",
    "Dazu braucht es zwei Ausrichtungen bei verschiedenen Materialhöhen (z. B. auf der Wabe und auf einer "
    "20-mm-Platte).":
        "This needs two alignments at different material heights (e.g. on the honeycomb and on a 20 mm plate).",
    " mm). Ausrichtungen prüfen.": " mm). Check the alignments.",
    "Für RTSP fehlt das Paket „av“.": "The package “av” is missing for RTSP.",
    "Linse unsicher: Höhe mit dem Zollstock messen (Assistent „Kamerahöhe & Lage“).":
        "Lens uncertain: measure the height with a folding rule (wizard “Camera height & pose”).",
    "Die vorhandenen Assistenten richten deine Kameras ein.": "The existing wizards set up your cameras.",
    "Hinweis: Die Linse dieser Kamera ist noch nicht kalibriert. Es geht trotzdem (einfaches Linsenmodell), genauer "
    "wird es mit „Calibrate Lens“ vorher.":
        "Note: the lens of this camera is not calibrated yet. It still works (simple lens model), but it gets more "
        "accurate if you run “Calibrate Lens” first.",
    "Materialhöhe": "Material height",
    "Höhe der Oberfläche, auf die das Muster gebrannt wird (Materialstärke)":
        "Height of the surface the pattern is burned on (material thickness)",
    "Two Zones: linke Hälfte": "Two Zones: left half", "Two Zones: rechte Hälfte": "Two Zones: right half",
    "Two Zones: vordere Hälfte": "Two Zones: front half", "Two Zones: hintere Hälfte": "Two Zones: back half",
    "Two Zones: bei zwei Overview cameras bekommt jede ihre Bett-Hälfte; das Overlay setzt beide zusammen.":
        "Two Zones: with two overview cameras each gets its half of the bed; the overlay joins both.",
    "Two Zones: bei zwei Übersichtskameras bekommt jede ihre Bett-Hälfte; das Overlay setzt beide zusammen.":
        "Two Zones: with two overview cameras each gets its half of the bed; the overlay joins both.",
    "Muster einstellen und brennen (Material danach nicht bewegen), dann Foto.":
        "Set up and burn the pattern (do not move the material afterwards), then take the photo.",
    "Diese Marke ist nicht zu sehen: überspringen (mindestens 4 müssen gesetzt sein)":
        "This mark is not visible: skip it (at least 4 must be set)",
    "Letzten Punkt zurücknehmen": "Undo the last point", "Passmarke B liegt rechts von A im Abstand":
        "Registration mark B is to the right of A at a distance of",
    "Focus height: so weit fährt Z für ein scharfes Bild relativ hoch (+) oder runter (−). Nur mit eingeschalteter "
    "Z-Achse und gültiger Referenzmessung, 0 = aus.":
        "Focus height: how far Z moves up (+) or down (−) relative to get a sharp image. Only with Z axis switched "
        "on and a valid reference measurement, 0 = off.",
    "Fährt den Kopf zur Mitte zwischen A und B (ohne Laser).": "Moves the head to the middle between A and B "
        "(without laser).",
    "Rechteck über den scharfen Bildteil ziehen; nur er wird beim Zusammensetzen benutzt":
        "Drag a rectangle over the sharp part of the image; only it is used when stitching",
    "Passmarken lasern, Position Laser, Foto. A und B werden gesucht; sonst A, dann B anklicken.":
        "Laser the registration marks, position the laser, photo. A and B are searched for; otherwise click A, then B.",
    "Zeigt im Foto, wo A und B nach der Ausrichtung liegen müssten":
        "Shows in the photo where A and B should be after the alignment",
    "Kopfkamera ausrichten: Kopf": "Align head camera: Head",
    "Aufnahme 1 von 13: Brett flach an eine NEUE Stelle schieben – blaue Flächen = schon aufgenommen. Ecken und "
    "Ränder der Fläche nicht vergessen. Kurz still liegen lassen, dann zählt es hoch.":
        "Capture 1 of 13: slide the board flat to a NEW position – blue areas = already captured. Do not forget the "
        "corners and edges of the area. Hold it still for a moment, then the counter goes up.",
    "1. Muster speichern und mit 100 % drucken (nicht „an Seite anpassen“), auf etwas Ebenes kleben, oder auf einem "
    "Tablet zeigen.  2. Unter die Kamera halten, das grün markierte Feld füllen: Mitte, Ränder, Ecken, auch schräg.  "
    "3. „Capture“ wenn das Brett grün umrandet ist, oder Auto Capture einschalten.  Ab 5 Bildern weiter, 9 und mehr "
    "sind besser.":
        "1. Save the pattern and print it at 100 % (not “fit to page”), glue it onto something flat, or show it on a "
        "tablet.  2. Hold it under the camera and fill the green marked field: center, edges, corners, also tilted.  "
        "3. “Capture” when the board has a green outline, or switch on Auto Capture.  Continue from 5 images, 9 or "
        "more are better.",
    "Nimmt selbst ein Bild, wenn das Brett ruhig an einer neuen Stelle oder neu gekippt liegt":
        "Takes an image by itself when the board is still at a new position or newly tilted",
    "Schritt 1 von 5: Zuerst „Am Arbeitsbereich ausrichten“ (einmalig).":
        "Step 1 of 5: First “Align to work area” (once).",
    "Ohne Ausrichtung geht es nicht weiter.": "Without alignment you cannot continue.",
    "✗ Linse nicht kalibriert – ohne sie muss die Kamerahöhe von Hand gemessen werden. Besser: „Linse "
    "kalibrieren“.":
        "✗ Lens not calibrated – without it the camera height has to be measured by hand. Better: “Calibrate Lens”.",
    "✗ Noch keine Ausrichtung: einmal Passmarken brennen und ausrichten (danach nie wieder für andere "
    "Plattenstärken).":
        "✗ No alignment yet: burn registration marks and align once (afterwards never again for other plate thicknesses).",
    "„Linse kalibrieren…“ und „Ausrichten…“ speichern sofort in der Kamera – „Abbrechen“ hier nimmt das nicht "
    "zurück.":
        "“Calibrate Lens…” and “Align…” save to the camera immediately – “Cancel” here does not undo that.",
    "Kamerahöhe & Lage: Übersicht": "Camera height & pose: Overview",
    "Liegt das Material auf einer Auflage (Wabengitter, Messerleisten, Unterlage)? Dann hier ihre Höhe über dem "
    "nackten Bett eintragen (Messschieber), sonst 0.":
        "Does the material lie on a support (honeycomb, knife bars, underlay)? Then enter its height above the bare "
        "bed here (calipers), otherwise 0.",
    "Auflage über dem Bett": "Support above the bed", "Aus der Z-Position übernehmen": "Take from the Z position",
    "Nur mit „Fester Z-Bezug“: vorher „Bett-Null hier setzen“ auf dem nackten Bett, dann Auflage einlegen und den "
    "Fokus von Hand auf ihre Oberfläche stellen":
        "Only with “Fixed Z reference”: first “Set bed zero here” on the bare bed, then insert the support and set "
        "the focus by hand onto its surface",
    "direkt auf dem Bett (ohne diese Auflage)": "directly on the bed (without this support)",
    "auf dieser Auflage": "on this support", "Kamerahöhe von Hand": "Camera height by hand",
    "Nur ohne Linsenkalibrierung: Abstand Objektiv – nacktes Bett, mit dem Zollstock":
        "Only without lens calibration: distance lens – bare bed, with the folding rule",
    "Gegencheck: mit Zollstock gemessen": "Cross-check: measured with a folding rule",
    "Zur Kontrolle: Abstand Objektiv – nacktes Bett mit dem Zollstock, auf 2–3 cm genügt. Weicht die Rechnung um "
    "mehr als 10 % ab, sagt AxolBeam Bescheid.":
        "As a check: distance lens – bare bed with the folding rule, 2–3 cm accuracy is enough. If the calculation "
        "deviates by more than 10 %, AxolBeam lets you know.",
    "Feste Marken benutzen (empfohlen, wenn die Kamera verrutschen kann)":
        "Use fixed marks (recommended if the camera can shift)",
    "Letzte Marke zurück": "Undo last mark", "Prüfen (neues Foto)": "Check (new photo)",
    "Bei jedem Foto prüfen und ausgleichen": "Check and compensate with every photo",
    "Calculate (Linse + Ausrichtung, oder zwei Ausrichtungen)": "Calculate (lens + alignment, or two alignments)",
    "Berechnen (Linse + Ausrichtung, oder zwei Ausrichtungen)": "Calculate (lens + alignment, or two alignments)",
    "Hauptkamera": "Main camera",
})
# ---------------------------------------------------------------------------------------- Kamerahöhe & Lage
EN_DIALOGS.update({
    "nicht gemessen": "not measured",
    "Schritt 2 von 5: Höhe der Auflage (z. B. Wabengitter) eintragen – 0, wenn das Material direkt auf dem Bett "
    "liegt. Dann „Weiter“.":
        "Step 2 of 5: enter the height of the support (e.g. honeycomb) – 0 if the material lies directly on the bed. "
        "Then “Next”.",
    "Schritt 3 von 5: AxolBeam berechnet, wo die Kamera hängt. Ergebnis prüfen, dann „Weiter“.":
        "Step 3 of 5: AxolBeam calculates where the camera hangs. Check the result, then “Next”.",
    "Foto über die Hauptkamera …": "Photo via the main camera …", "Prüffoto …": "Check photo …",
    "Schritt 5 von 5: Fertig. „Fertig“ speichert. Danach im Laser-Feld einfach die Plattenstärke eintragen – das "
    "Kamerabild passt sich selbst an.":
        "Step 5 of 5: Done. “Done” saves. Afterwards just enter the plate thickness in the Laser panel – the camera "
        "image adapts by itself.",
    ". Das Overlay passt sich jetzt jeder Plattenstärke an.": ". The overlay now adapts to every plate thickness.",
    "Schritt 1 von 5: Die Ausrichtung gehört zu einer anderen Linse. Bitte „Neu ausrichten…“ – sonst lässt sich die "
    "Kamerahöhe nicht berechnen.":
        "Step 1 of 5: the alignment belongs to a different lens. Please “Align again…” – otherwise the camera "
        "height cannot be calculated.",
    "Ausrichtung passt nicht zur Linse.": "The alignment does not match the lens.",
    "Keine Auflage: das Material liegt auf dem Bett.": "No support: the material lies on the bed.",
    "Dafür „Fester Z-Bezug“ wählen, auf dem nackten Bett „Bett-Null hier setzen“, dann den Fokus auf die Auflage "
    "stellen.":
        "For this choose “Fixed Z reference”, use “Set bed zero here” on the bare bed, then set the focus onto the "
        "support.",
    " mm (Unterschied der Z-Position).": " mm (difference of the Z position).",
    " mm: AxolBeam rechnet jede Plattenstärke auf diese Höhe obendrauf.":
        " mm: AxolBeam adds every plate thickness on top of this height.",
    "Ohne Linsenkalibrierung lässt sich die Höhe nicht berechnen. Abstand vom Objektiv bis zum nackten Bett messen "
    "und unten eintragen (auf 1 cm genügt).":
        "Without lens calibration the height cannot be calculated. Measure the distance from the lens to the bare "
        "bed and enter it below (1 cm accuracy is enough).",
    "AxolBeam nimmt die <b>gemessene Höhe ": "AxolBeam uses the <b>measured height ",
    " mm</b> (berechnet wären ": " mm</b> (calculated would be ",
    " mm – die Rechnung ist hier nicht verlässlich).<br>": " mm – the calculation is not reliable here).<br>",
    "Die Kamera hängt <b>": "The camera hangs <b>", " mm</b> über dem nackten Bett.<br>": " mm</b> above the bare bed.<br>",
    ".<br><br>Beispiel: Eine 6-mm-Platte erschiene ohne Korrektur in der äußersten Ecke ":
        ".<br><br>Example: without correction a 6 mm plate would appear in the outermost corner ",
    " mm verschoben – das rechnet AxolBeam jetzt für jede Stärke heraus.":
        " mm shifted – AxolBeam now corrects this for every thickness.",
    "Schritt 3 von 5: Die Linse ist unsicher, die berechnete Höhe darum auch. Bitte den Abstand Objektiv – nacktes "
    "Bett mit dem Zollstock messen und unten bei „Gegencheck“ eintragen. Ohne Messung wird die Höhe nicht "
    "übernommen.":
        "Step 3 of 5: the lens is uncertain, so the calculated height is too. Please measure the distance lens – "
        "bare bed with a folding rule and enter it below at “Cross-check”. Without a measurement the height is not "
        "applied.",
    "Schritt 4 von 5 (freiwillig): Feste Marken. Ohne sie „Weiter“ drücken.":
        "Step 4 of 5 (optional): fixed marks. Press “Next” to skip them.",
    "Ohne feste Marken merkt AxolBeam nicht, wenn die Kamera verrutscht.":
        "Without fixed marks AxolBeam does not notice when the camera shifts.",
    "Erst die 4 Marken anklicken.": "First click the 4 marks.",
    "Lage nicht berechenbar. Linse oder Ausrichtung neu machen.": "Pose cannot be calculated. Redo the lens or alignment.",
    "Höhe unsicher (berechnet ": "Height uncertain (calculated ",
    " mm) – mit dem Zollstock messen und eintragen.": " mm) – measure with the folding rule and enter it.",
    "Schritt 3 von 5: AxolBeam übernimmt die gemessene Höhe. Besser später die Linse neu kalibrieren (Brett deutlich "
    "schräg). „Weiter“ drücken.":
        "Step 3 of 5: AxolBeam uses the measured height. Better recalibrate the lens later (board clearly tilted). "
        "Press “Next”.",
    "Marken sind schon eingemessen. Neu einmessen: Foto machen. Prüfen: „Prüfen“.":
        "Marks are already measured. To measure again: take a photo. To check: “Check”.",
    " (auf die Mitte des Aufklebers gerückt).": " (moved to the center of the sticker).",
    " (keine runde Marke erkannt – genau in die Mitte klicken).":
        " (no round mark detected – click exactly in the center).",
    "Schritt 1 von 5: Die Linse ist unsicher – besser neu kalibrieren. Sonst die Kamerahöhe in Schritt 3 mit dem "
    "Zollstock gegenprüfen. „Weiter“ geht.":
        "Step 1 of 5: the lens is uncertain – better recalibrate. Otherwise cross-check the camera height in step 3 "
        "with a folding rule. “Next” works.",
    "Schritt 1 von 5: Alles Nötige ist da. „Weiter“ drücken.": "Step 1 of 5: everything needed is there. Press “Next”.",
    " mm von Hand. Der Punkt unter der Kamera wird in der Bildmitte angenommen.":
        " mm by hand. The point under the camera is assumed to be in the image center.",
    "Linse und Ausrichtung passen zusammen auf ": "Lens and alignment match at ",
    "Gemessene Höhe ": "Measured height ",
    "Ergebnis unplausibel – wird nicht übernommen. Linse oder Ausrichtung neu machen.":
        "Result implausible – not applied. Redo the lens or alignment.",
    "Alle Marken wiedergefunden, Kamera unverändert. Sehr gut.": "All marks found again, camera unchanged. Very good.",
    " mm über dem Bett": " mm above the bed", ", werden bei jedem Foto geprüft": ", checked with every photo",
    ", Prüfung aus": ", check off", "Prüfung": "Check",
    "Linse und Ausrichtung vorhanden.": "Lens and alignment available.",
    "Ausrichtung vorhanden, Linse fehlt: Höhe später von Hand eintragen.":
        "Alignment available, lens missing: enter the height by hand later.",
    "Gut: die Lage ist plausibel.": "Good: the pose is plausible.",
    "Lage übernommen, aber Hinweise beachten.": "Pose applied, but note the hints.",
    "</b> mm.<br>Neigung der Kamera: ": "</b> mm.<br>Tilt of the camera: ", "Mit dem Zollstock gemessen: ":
        "Measured with the folding rule: ", " (von Hand)": " (by hand)", " (mit Zollstock gemessen)":
        " (measured with folding rule)",
})

# ---------------------------------------------------------------------------------------- Linsenkalibrierung
EN_DIALOGS.update({
    "die linke": "the left", "die rechte": "the right", "die hintere": "the back", "die vordere": "the front",
    "schräg: linke Kante 8–10 cm anheben (Buch oder Karton darunter)":
        "tilted: lift the left edge 8–10 cm (put a book or cardboard under it)",
    "schräg: rechte Kante 8–10 cm anheben": "tilted: lift the right edge 8–10 cm",
    "schräg: hintere Kante (oben im Bild) 8–10 cm anheben": "tilted: lift the back edge (top of the image) 8–10 cm",
    "schräg: vordere Kante (unten im Bild) 8–10 cm anheben": "tilted: lift the front edge (bottom of the image) "
        "8–10 cm",
    "Kurz still liegen lassen, dann zählt es hoch.": "Hold it still for a moment, then the counter goes up.",
    "Dann „Aufnehmen“ drücken.": "Then press “Capture”.",
    ": jetzt deutlich SCHRÄG – ": ": now clearly TILTED – ",
    " Kante 8–10 cm anheben (Buch oder Karton darunter, mindestens ": " lift the edge 8–10 cm (book or cardboard "
        "under it, at least ",
    " – noch schräge Aufnahmen nötig": " – tilted captures still needed",
    "AxolBeam rechnet die Linse – bitte kurz warten (einige Sekunden) …":
        "AxolBeam is calculating the lens – please wait a moment (a few seconds) …",
    " Aufnahmen da – AxolBeam rechnet jetzt selbst, bitte kurz warten …":
        " captures available – AxolBeam is calculating now, please wait a moment …",
    ": Brett flach an eine NEUE Stelle schieben – blaue Flächen = schon aufgenommen. Ecken und Ränder der Fläche "
    "nicht vergessen. ":
        ": slide the board flat to a NEW position – blue areas = already captured. Do not forget the corners and "
        "edges of the area. ",
    "Brett wirkt sehr klein (weiter weg als das Bett?)": "Board looks very small (further away than the bed?)",
    "Brett nicht erkannt: alle Kästchen müssen im Bild sein, nicht verdeckt, keine Spiegelung, gleichmäßiges "
    "Licht.":
        "Board not detected: all squares must be in the image, not covered, no reflections, even lighting.",
    "Alle Aufnahmen da – AxolBeam rechnet jetzt, bitte kurz warten …":
        "All captures available – AxolBeam is calculating now, please wait a moment …",
    "Gespeichert. Mit 100 % drucken, Kästchen nachmessen: 25 mm.":
        "Saved. Print at 100 %, measure the squares to check: 25 mm.",
    "Fertig gerechnet – das Bild ist jetzt entzerrt. Prüfen: Sind die Kanten vom schwarzen Rahmen gerade? Dann "
    "„Fertig“ drücken.":
        "Calculation finished – the image is now undistorted. Check: are the edges of the black frame straight? Then "
        "press “Done”.",
    "Das Ergebnis ist noch nicht gut genug. Bitte weitere Aufnahmen machen: Brett deutlich schräg (Kante 8–10 cm "
    "hoch), an verschiedenen Stellen des schwarzen Rahmens. AxolBeam rechnet danach selbst neu.":
        "The result is not good enough yet. Please take more captures: board clearly tilted (edge 8–10 cm up), at "
        "different positions of the black frame. AxolBeam then recalculates by itself.",
    "Das Ergebnis ist nicht gut genug. Trotzdem übernehmen?\n\nBesser: „Nein“ und noch ein paar Aufnahmen an den "
    "Rändern und schräg machen.":
        "The result is not good enough. Apply it anyway?\n\nBetter: “No” and take a few more captures at the edges "
        "and tilted.",
    "Linsenkalibrierung. Ich sage dir jede Position an und nehme selbst auf, wenn das Brett still liegt. ":
        "Lens calibration. I tell you each position and capture by myself when the board is still. ",
    "Alle Aufnahmen sind fertig. Bitte am Bildschirm auf Berechnen drücken.":
        "All captures are done. Please press Calculate on the screen.",
    "Brett erkannt – „Aufnehmen“ drücken.": "Board detected – press “Capture”.",
    "schräg": "tilted", "Noch schräger: das Brett ist erst etwa ": "Tilt more: the board is only tilted about ",
    "° gekippt, nötig sind mindestens ": "° so far, at least ",
    "°. Die Kante höher anheben – oder „Aufnehmen“ drücken.": "° are needed. Lift the edge higher – or press "
        "“Capture”.",
    "Drehung/Spiegelung geändert: die ": "Rotation/mirroring changed: the ",
    "Alle Bilder brauchen dieselbe Auflösung.": "All images need the same resolution.",
    ". Behalten geht, oder „Letztes verwerfen“ und neu legen.</span>":
        ". You may keep it, or “Discard last” and place it again.</span>",
    "Passt schlecht zu den anderen Aufnahmen – unscharf, verwackelt oder Brett gewölbt?":
        "Fits poorly with the other captures – blurred, shaky or board bent?",
    " passt schlecht zu den anderen (": " fits poorly with the others (",
    " Pixel) – unscharf oder verwackelt? „Letztes verwerfen“ und neu aufnehmen.</span>":
        " pixels) – blurred or shaky? “Discard last” and capture again.</span>",
    " Bild(er) mit anderer Auflösung übersprungen": " image(s) with a different resolution skipped",
    ". Brett flach an eine neue Stelle schieben.": ". Slide the board flat to a new position.",
    ". Jetzt schräg: ": ". Now tilted: ", " – oder „Aufnehmen“ drücken.": " – or press “Capture”.",
    "nur etwa ": "only about ", "° schräg (mindestens ": "° tilted (at least ",
    "° nötig, Kante höher anheben)": "° needed, lift the edge higher)", " ist gut": " is good",
    " oder anders kippen": " or tilt differently", "Übersicht: ": "Overview: ", "Kopf: ": "Head: ",
    "Entzerren nicht möglich: ": "Undistorting not possible: ",
    "Linsenkalibrierung": "Lens calibration",
    "Letztes verwerfen": "Discard last", "Aufnehmen": "Capture",
})
# ---------------------------------------------------------------------------------------- Kamera-Panel (Übersicht/Kopf)
EN_DIALOGS.update({
    "Marken nicht gefunden.": "Marks not found.", "Foto über die Hauptkamera ...": "Photo via the main camera ...",
    " von ": " of ",
    "Altes Muster erkannt (Kennmarke auf der Diagonale): eine Spiegelung lässt sich damit "
    "nicht sicher prüfen, Nummern bitte kontrollieren. Besser: Muster neu brennen. ":
        "Old pattern detected (ID mark on the diagonal): mirroring cannot be checked reliably "
        "with it, please verify the numbers. Better: burn the pattern again. ",
    "Das Foto ist offenbar gespiegelt: die Kennmarke an Marke 1 liegt spiegelverkehrt. In den Kamera-Einstellungen "
    "„Mirror“ umschalten und neu fotografieren.":
        "The photo appears to be mirrored: the ID mark at mark 1 is mirrored. Toggle “Mirror” in the camera settings "
        "and take the photo again.",
    "Nur 4 Marken gefunden und die Kennmarke an Marke 1 nicht gesehen: die Lage ist nicht eindeutig. Mehr Marken ins "
    "Bild bringen oder von Hand anklicken.":
        "Only 4 marks found and the ID mark at mark 1 was not seen: the pose is ambiguous. Bring more marks into the "
        "image or click them by hand.",
    "Marken nicht eindeutig: verschiedene Passmarken passen gleich gut (z. B. ein altes Muster daneben). Auf frischer "
    "Fläche neu brennen oder von Hand anklicken.":
        "Marks ambiguous: several registration marks fit equally well (e.g. an old pattern next to it). Burn again on a fresh "
        "area or click them by hand.",
    "Linse aus Kalibrierung": "Lens from calibration",
    "Blau: Soll-Muster. Liegt es auf den gebrannten Marken? Dann „Finish“, sonst neu (Foto oder Klicks).":
        "Blue: target pattern. Does it lie on the burned marks? Then “Finish”, otherwise redo (photo or clicks).",
    "Foto wird aufgenommen ...": "Taking photo ...", "Klicke Passmarke A (links), dann Passmarke B (rechts).":
        "Click mark A (left), then mark B (right).",
    "Blau: Soll-Lage von A und B. Liegen die Passmarken darauf? Dann „Finish“, sonst Doppelklick auf die richtige Stelle "
    "schiebt die nächste Marke dorthin, oder Discard.":
        "Blue: target position of A and B. Do the registration marks lie on it? Then “Finish”, otherwise double-click the "
        "correct spot to move the next mark there, or Discard.",
    "Overlay von dieser Kamera aktualisieren": "Update the overlay from this camera",
    "In das Gesamt-Overlay einbeziehen": "Include in the combined overlay",
    "Findet die Platte im Overlay und legt ihren Umriss auf die Werkzeugebene T1":
        "Finds the plate in the overlay and puts its outline on tool layer T1",
    "Assistent: Kamerahöhe aus Linse und Ausrichtung berechnen (dann stimmt das Bild für jede Plattenstärke), "
    "Wabengitter-Höhe, feste Marken gegen Verrutschen":
        "Wizard: calculate the camera height from lens and alignment (then the image is correct for every plate "
        "thickness), honeycomb height, fixed marks against shifting",
    "Bild an der aktuellen Kopfposition lagerichtig unterlegen": "Place the image under the design at the current "
        "head position, correctly positioned",
    "Fährt den Bereich der Auswahl ab (Laser aus) und setzt die Bilder zusammen":
        "Moves over the area of the selection (laser off) and stitches the images together",
    "Fährt den ganzen Arbeitsbereich ab und setzt die Bilder zusammen":
        "Moves over the whole work area and stitches the images together",
    "Vor der Aufnahme auf die Fokushöhe der Kamera fahren (nur mit Z-Achse und gültiger Messung)":
        "Move to the camera focus height before capturing (only with Z axis and a valid measurement)",
    "Zeitraffer vom Start bis zum Ende des Auftrags": "Time-lapse from the start to the end of the job",
    "Kamerabild als Bild-Objekt eingefügt.": "Camera image inserted as an image object.",
    "Dunkle Gegenstände auf hellem Grund": "Dark objects on a light background",
    " Marken auf Ebene ": " marks on layer ",
    " eingefügt. Selbst lasern (wenig Leistung, nur gravieren), Material nicht bewegen, dann Foto.":
        " inserted. Laser them yourself (low power, engrave only), do not move the material, then take the photo.",
    " (nicht gefunden: ": " (not found: ", "Die Kamera ist um ": "The camera is rotated by ",
    "Kennmarke an Marke 1 nicht gesehen: Lage nicht geprüft, Nummern bitte selbst prüfen. ":
        "ID mark at mark 1 not seen: pose not checked, please verify the numbers yourself. ",
    "Dann „Validate“ und „Finish“.": "Then “Validate” and “Finish”.",
    " kreuzförmige Marken im Foto erkannt, mindestens 4 nötig. Licht, Schärfe und Brennleistung prüfen.":
        " cross-shaped marks detected in the photo, at least 4 needed. Check light, focus and burn power.",
    "Ist das ganze Muster im Bild? Ein kleines Muster (unter etwa 12 % der kurzen Bildseite) wird nicht gefunden: "
    "größer brennen oder die Kamera näher stellen.":
        "Is the whole pattern in the image? A small pattern (below about 12 % of the short image side) is not "
        "found: burn it larger or move the camera closer.",
    "Marken nicht gefunden: ": "Marks not found: ",
    "Alle Marken gesetzt. „Validate“ zeigt die Abweichung, dann „Finish“.":
        "All marks set. “Validate” shows the deviation, then “Finish”.",
    " mm, größte ": " mm, largest ", "A und B gefunden (A = links). Falls falsch: Foto neu und anklicken.":
        "A and B found (A = left). If wrong: take the photo again and click them.",
    "Fertig. Optional „Define Usable Region“, dann „Finish“.": "Done. Optionally “Define Usable Region”, then “Finish”.",
    "Erst A und B setzen.": "Set A and B first.", "Overlay neu gerechnet für ": "Overlay recalculated for ",
    "Auftrag läuft oder Alarm: Foto ohne Fahrt": "Job running or alarm: photo without moving",
    "Kalibrierung übernommen.": "Calibration applied.",
    " Jetzt noch am Arbeitsbereich ausrichten (Align).": " Now align to the work area (Align).",
    "Der Assistent ist für die Übersichtskamera.": "The wizard is for the overview camera.",
    "Erst ausrichten (Ausricht-Anzeige der Kopfkamera).": "Align first (alignment display of the head camera).",
    "Keine Kopfposition: erst mit dem Laser verbinden.": "No head position: connect to the laser first.",
    "Focus Z übersprungen: Z-Achse aus oder keine gültige Referenzmessung. Z bleibt unberührt.":
        "Focus Z skipped: Z axis off or no valid reference measurement. Z stays untouched.",
    "Braucht eine ausgerichtete Kopfkamera und eine Verbindung.": "Needs an aligned head camera and a connection.",
    " mm erkannt, Umriss auf T1 (wird nie gelasert).": " mm detected, outline on T1 (never lasered).",
    "Zeitraffer läuft: ": "Time-lapse running: ", "Linse nicht angewandt (": "Lens not applied (",
    " „Revert to Manual Alignment“: Marken von Hand anklicken, ohne neu zu brennen.":
        " “Revert to Manual Alignment”: click the marks by hand without burning again.",
    "Mindestens 4 Marken nötig (besser alle).": "At least 4 marks needed (better all).",
    "°, Bildmitte zum Laserpunkt X ": "°, image center to laser spot X ",
    "Diese Kamera bietet den Regler über AxolBeam nicht an": "This camera does not offer the control through AxolBeam",
    "nicht verbunden (Live öffnen)": "not connected (open Live)",
    "passt nicht zur Linse – neu ausrichten": "does not match the lens – align again",
    "Feste Marken übernommen.": "Fixed marks applied.", "Kopf fährt ": "Head moves over ",
    "). Es wurde keine Form angelegt.":
        "). No shape was created.",
    "Kein Bild von ": "No image from ", " gefundenen Passmarken ergeben kein stimmiges Muster (":
        " registration marks found do not form a consistent pattern (",
    "“ ist noch nicht am Arbeitsbereich ausgerichtet. Jetzt ausrichten?": "” is not aligned to the work area yet. "
        "Align now?",
    "Stream läuft: http://": "Stream running: http://", "nicht alle gefunden": "not all found",
    "Weißabgleich in Kelvin": "White balance in Kelvin", "Stream nicht möglich: ": "Stream not possible: ",
    "Kamerahöhe nicht übernommen: die Linse ist unsicher – im Assistenten „Kamerahöhe & Lage“ mit dem Zollstock "
    "gemessene Höhe eintragen.":
        "Camera height not applied: the lens is uncertain – enter the height measured with a folding rule in the "
        "“Camera height & pose” wizard.",
    "Lageprüfung fehlgeschlagen: ": "Pose check failed: ", "Bild bei X ": "Image at X ",
})

# ---------------------------------------------------------------------------------------- Raspberry-Pi-Assistent
EN_DIALOGS.update({
    "Lade das Image": "Downloading the image", "Prüfe das Image": "Verifying the image",
    "Leere die Karte": "Erasing the card", "Schreibe die Karte": "Writing the card",
    "Lese die Karte zur Kontrolle": "Reading the card back to verify", "Bereite den Start vor": "Preparing the start",
    "Wir machen aus einer leeren SD-Karte einen fertigen AxolBeam-Pi. Du brauchst die Karte im PC und den Namen "
    "und das Passwort deines WLANs.":
        "We turn an empty SD card into a ready-to-use AxolBeam Pi. You need the card in the PC and the name and "
        "password of your Wi-Fi.",
    "AxolBeam holt die aktuelle Liste von Raspberry Pi (downloads.raspberrypi.com) und nimmt das neueste "
    "„Raspberry Pi OS Lite“ für dein Modell, ohne Bildschirmoberfläche. Das Image wird einmal geladen (etwa 0,5 GB) "
    "und für weitere Karten aufbewahrt. Danach schreibt AxolBeam die Karte, legt Name, WLAN und einen SSH-Schlüssel "
    "dieses PCs darauf und richtet nach dem ersten Start den AxolBeam-Dienst und die Kamera-Streams ein. Am Ende "
    "ist der PC gekoppelt.":
        "AxolBeam fetches the current list from Raspberry Pi (downloads.raspberrypi.com) and takes the newest "
        "“Raspberry Pi OS Lite” for your model, without a desktop. The image is downloaded once (about 0.5 GB) and "
        "kept for further cards. Then AxolBeam writes the card, puts the name, Wi-Fi and an SSH key of this PC on "
        "it and, after the first start, sets up the AxolBeam service and the camera streams. At the end the PC is "
        "paired.",
    "Lade die Liste von Raspberry Pi …": "Loading the list from Raspberry Pi …",
    "Wähle die SD-Karte. Alles, was darauf ist, wird gelöscht.": "Choose the SD card. Everything on it will be erased.",
    "Angezeigt werden nur Wechseldatenträger (USB-Kartenleser, SD-Steckplatz) zwischen 1 und 512 GB. Die "
    "Festplatte, von der Windows startet, erscheint hier nie. Kurz vor dem Schreiben prüft AxolBeam noch einmal, "
    "ob es noch dieselbe Karte ist.":
        "Only removable drives (USB card reader, SD slot) between 1 and 512 GB are shown. The disk Windows boots "
        "from never appears here. Just before writing, AxolBeam checks once more that it is still the same card.",
    "Ja, alles auf dieser Karte darf gelöscht werden": "Yes, everything on this card may be erased",
    "Name des Pi und dein WLAN. Das Passwort tippst du selbst ein, es landet nur auf der Karte.":
        "Name of the Pi and your Wi-Fi. You type the password yourself; it only ends up on the card.",
    "Anmelden kann sich der PC am Pi mit einem eigenen Schlüssel, der in deinem AxolBeam-Ordner liegt; ein "
    "Passwort für den Benutzer ist nicht nötig. Wer sich auch von Hand am Pi anmelden will, trägt unten eines ein. "
    "Hängt der Pi am Netzwerkkabel, kann das WLAN leer bleiben.":
        "The PC can log in to the Pi with its own key, which is stored in your AxolBeam folder; a password for the "
        "user is not needed. If you also want to log in to the Pi by hand, enter one below. If the Pi is connected "
        "by network cable, the Wi-Fi can stay empty.",
    "leer lassen = nur mit Schlüssel": "leave empty = key only",
    "Jetzt wird die Karte geschrieben. Windows fragt einmal nach Adminrechten, bitte mit Ja bestätigen.":
        "The card is being written now. Windows asks once for administrator rights, please confirm with Yes.",
    "Ablauf: Image laden (nur beim ersten Mal), Prüfsumme kontrollieren, Karte leeren, schreiben, zur Kontrolle "
    "zurücklesen und die Einstellungen auf die Startpartition legen. Auf einem USB-2-Kartenleser dauert das etwa 5 "
    "bis 10 Minuten.":
        "Procedure: download the image (first time only), check the checksum, erase the card, write it, read it back "
        "to verify and put the settings on the boot partition. On a USB 2 card reader this takes about 5 to 10 "
        "minutes.",
    "Steck die Karte in den Pi, steck den Laser per USB an den Pi und schalte ihn ein. Dann klick auf „Pi "
    "einrichten“.":
        "Put the card into the Pi, connect the laser to the Pi via USB and switch it on. Then click “Set up Pi”.",
    "Beim ersten Start richtet sich der Pi selbst ein und startet einmal neu (2 bis 5 Minuten). AxolBeam wartet, "
    "bis er im Netz ist, installiert den AxolBeam-Dienst und für jede USB-Kamera einen Stream (Übersicht Port 8080, "
    "Kopfkamera Port 8081) und koppelt diesen PC. Der Laser fährt dabei nicht und der Laserstrahl bleibt aus.":
        "On the first start the Pi sets itself up and restarts once (2 to 5 minutes). AxolBeam waits until it is on "
        "the network, installs the AxolBeam service and a stream for each USB camera (overview port 8080, head camera "
        "port 8081) and pairs this PC. The laser does not move and the laser beam stays off.",
    "Erst muss die Liste geladen sein.": "The list must be loaded first.",
    "Karte wählen und das Löschen bestätigen.": "Choose the card and confirm the erasing.",
    "Die Karte ist noch nicht geschrieben.": "The card has not been written yet.",
    "Der Pi ist noch nicht eingerichtet.": "The Pi has not been set up yet.",
    "Warte auf die Freigabe von Windows (Adminrechte) …": "Waiting for Windows approval (administrator rights) …",
    "Karte fertig geschrieben und geprüft.": "Card written and verified.",
    "Du kannst die Karte jetzt herausnehmen.": "You can now remove the card.",
    "In AxolBeam ist die Verbindung „Netzwerk (AxolBeam-Pi)“ eingestellt.":
        "The connection “Network (AxolBeam Pi)” is set in AxolBeam.",
    "Keine SD-Karte gefunden. Karte in den Kartenleser stecken und „Neu suchen“.":
        "No SD card found. Put the card into the card reader and click “Search again”.",
    "Schreiben ging nicht: ": "Writing failed: ", "Fertig! Der Pi heißt ": "Done! The Pi is called ",
    ") und ist mit diesem PC gekoppelt.": ") and is paired with this PC.",
    "Liste nicht erreichbar: ": "List not reachable: ", ". Internet prüfen, dann „Liste neu laden“.":
        ". Check the internet, then “Reload list”.",
    "AxolBeam-Pi eingerichtet und gekoppelt: ": "AxolBeam Pi set up and paired: ",
    "Die Karte wird gerade geschrieben. Abbrechen und schließen?": "The card is being written. Cancel and close?",
    "Laufwerke lesen ging nicht: ": "Reading the drives failed: ",
    "“ wird komplett gelöscht und neu beschrieben. Weiter?": "” will be erased completely and rewritten. Continue?",
    "Windows hat die Adminrechte nicht bekommen. Nochmal auf „Karte schreiben“ und mit Ja bestätigen.":
        "Windows did not get the administrator rights. Click “Write card” again and confirm with Yes.",
    "axolbeam-pi.local oder 192.168.1.60": "axolbeam-pi.local or 192.168.1.60",
    "Nicht mit einem AxolBeam-Pi verbunden.": "Not connected to a AxolBeam Pi.",
    "Erst Homing ($H): nach dem Neustart ist die Position nicht sicher.":
        "Run homing first ($H): after the restart the position is not safe.",
    "Erst eine gültige Referenzmessung (Material antasten).": "First a valid reference measurement (probe the "
        "material).",
    "Adresse und den 6-stelligen Code vom Pi eingeben.": "Enter the address and the 6-digit code from the Pi.",
    "Am Pi läuft ein Auftrag; der Fortschritt wird wieder angezeigt.":
        "A job is running on the Pi; the progress is shown again.",
    "Übertrage … ": "Transferring … ", "Übertrage zum Pi … ": "Transferring to the Pi … ",
    "Auftrag läuft am Pi weiter. Trotzdem trennen?": "The job keeps running on the Pi. Disconnect anyway?",
    "Kein unterbrochener Auftrag am Pi.": "No interrupted job on the Pi.",
    "Kein AxolBeam-Pi gefunden. Adresse von Hand eingeben.": "No AxolBeam Pi found. Enter the address by hand.",
    "Port ist keine Zahl.": "Port is not a number.", "Verbindung zum Pi wieder da.": "Connection to the Pi is back.",
    "“ bei Zeile ": "” at line ", "Gekoppelt mit ": "Paired with ",
})
# ---------------------------------------------------------------------------------------- Geräte, Makros, Regeln, Bearbeiten
EN_DIALOGS.update({
    "Gerät importieren": "Import device", "AxolBeam-Gerät (*.lwdev *.json)": "AxolBeam device (*.lwdev *.json)",
    "Gerät exportieren": "Export device", "AxolBeam-Gerät (*.lwdev)": "AxolBeam device (*.lwdev)",
    "Zusatzgeräte": "Extra Devices", "Custom GCode und Zusatzgeräte": "Custom GCode and Extra Devices",
    "Enable Permanent API Access Port (nur dieser Rechner)": "Enable Permanent API Access Port (this PC only)",
    "ERR Zeitüberschreitung": "ERR timeout",
    "Diese Steuerung kann keine Dateien von der Karte starten.": "This controller cannot start files from the card.",
    "Ein Auftrag läuft.": "A job is running.", "Steuerung im Alarm, nicht gestartet.":
        "Controller in alarm, not started.",
    "Rotary A: nicht gestartet.": "Rotary A: not started.", " läuft auf der Steuerung.": " is running on the controller.",
    "Arbeitsfläche, S max, Geschwindigkeiten und Beschleunigungen wurden aus der Steuerung gelesen ($$). Bitte "
    "prüfen.":
        "Work area, S max, speeds and accelerations were read from the controller ($$). Please check.",
    "statt M3 S0 / M4 S0; {power} = Leistung der Ebene (S)": "instead of M3 S0 / M4 S0; {power} = power of the layer (S)",
    "Laser aus": "Laser off", "Air aus": "Air off", "Absaugung mit Nachlauf": "Exhaust with run-on",
    "Adressen nur im eigenen Netz (z. B. Home Assistant Webhook). Ein neuer Start bricht noch laufende Nachläufe "
    "ab.":
        "Addresses on your own network only (e.g. Home Assistant webhook). A new start cancels run-ons that are "
        "still active.",
    "Befehle: PING, STATUS, LOAD <Datei>, START (nur nach Bestätigung im Programm)":
        "Commands: PING, STATUS, LOAD <file>, START (only after confirmation in the program)",
    "Neuen Laser Schritt für Schritt einrichten: Werte lesen, Nullpunkt, Fläche, Tempo":
        "Set up a new laser step by step: read values, origin, area, speed",
    "SD-Karte schreiben und den Pi als AxolBeam-Pi einrichten (Dienst, Kameras, Kopplung)":
        "Write the SD card and set up the Pi as a AxolBeam Pi (service, cameras, pairing)",
    "Diese Steuerung hat keine Dateiliste (nur FluidNC und grblHAL mit SD-Karte).":
        "This controller has no file list (only FluidNC and grblHAL with an SD card).",
    "nicht verbunden": "not connected",
    "ein Auftrag läuft, G-Code geht erst danach (für Pause eine Adresse nehmen)":
        "a job is running, the G-code goes out afterwards (use an address for pause)",
    "Zusatzgerät: Makro ": "Extra device: macro ", " nicht gefunden": " not found",
    "ERR nur Dateien auf einem lokalen Laufwerk (C:\\...)": "ERR only files on a local drive (C:\\...)",
    "ERR Datei nicht gefunden": "ERR file not found", "ERR eine Rückfrage ist schon offen":
        "ERR a confirmation is already pending",
    "ERR nicht verbunden": "ERR not connected", "ERR ein Auftrag läuft": "ERR a job is running",
    "ERR nicht gestartet (siehe AxolBeam)": "ERR not started (see AxolBeam)",
    " (später)": " (later)", "Gerät anlegen": "Create device",
    "Neues Gerät angelegt. Jetzt Schritt für Schritt einrichten (Werte lesen, Nullpunkt, Arbeitsfläche, Tempo)?":
        "New device created. Set it up step by step now (read values, origin, work area, speed)?",
    "Willkommen bei AxolBeam! Es ist noch kein Laser eingerichtet. Soll der Einrichtungsassistent dich Schritt für "
    "Schritt begleiten?":
        "Welcome to AxolBeam! No laser has been set up yet. Should the setup wizard guide you step by step?",
    "Ein Auftrag läuft. Das Gerät lässt sich erst danach wechseln.": "A job is running. The device can only be "
        "changed afterwards.",
    " auf der Steuerung starten": " start on the controller", "ERR abgelehnt (ungespeicherte Änderungen)":
        "ERR rejected (unsaved changes)",
    "Gerät „": "Device “", "“ mit seinen Kameras, Makros und Positionen entfernen?":
        "” with its cameras, macros and positions: remove?",
    "Standardgerät nicht geladen: ": "Default device not loaded: ", "AxolBeam fragt die Anschlüsse ":
        "AxolBeam queries the ports ", "Schnittstelle offen auf 127.0.0.1:": "Interface open on 127.0.0.1:",
    "Ein anderes Programm möchte den Auftrag starten. Erlauben?": "Another program wants to start the job. Allow?",
    "Die Verbindung zum aktuellen Gerät wird getrennt und „": "The connection to the current device will be closed and “",
    "Name nicht geändert: ": "Name not changed: ",
    "nicht umgesetzt": "not implemented", "Zoll nur in Zahlenleiste und Linealen": "Inches only in the numeric bar "
        "and rulers",
    "Rotary gehört zum Gerät, nicht zum Projekt": "The rotary belongs to the device, not to the project",
    "AxolBeam fährt immer mit $J, sicher abbrechbar": "AxolBeam always moves with $J, which can be cancelled safely",
    "AxolBeam fragt die Position immer über den Status ab": "AxolBeam always reads the position from the status "
        "report",
    "AxolBeam zählt Zeichen gegen den 128-Byte-Puffer von GRBL": "AxolBeam counts characters against GRBL's "
        "128-byte buffer",
    "Ein Punkt je Zeile; vor jedem Start abzuhaken.": "One item per line; to be ticked off before every start.",
    " Werte übernommen.": " values applied.", "Während eines Auftrags werden keine $-Befehle gesendet.":
        "No $ commands are sent during a job.",
    "Nichts geändert.": "Nothing changed.", "Geladen. Markierte Werte weichen von der Steuerung ab; Write schreibt "
        "sie.": "Loaded. Marked values differ from the controller; Write writes them.",
    "Noch keine Sicherung vorhanden.": "No backup available yet.",
    " Schritte/mm vorgeschlagen; mit Write übernehmen.": " steps/mm suggested; apply with Write.",
    "Geschätzt (s)": "Estimated (s)", "Diese Werte in die Steuerung schreiben?\n\n":
        "Write these values to the controller?\n\n",
    "Schneiden je Plattenstärke. Es gilt die nächste Zeile ≥ der eingetragenen Stärke.\n„Getestet“ ankreuzen, wenn "
    "die Werte am Holz bestätigt sind.":
        "Cutting per plate thickness. The next row ≥ the entered thickness applies.\nTick “Tested” when the values "
        "have been confirmed on wood.",
    "Stärke mm": "Thickness mm", "Getestet": "Tested", "Zeile hinzufügen": "Add row", "Zeile löschen": "Delete row",
    "Fläche gravieren": "Engrave fill",
    "Startwerte, wenn eine Ebene auf Linie oder Fläche umgestellt wird.\nGravieren läuft immer mit Fokus auf der "
    "Oberfläche.":
        "Start values when a layer is switched to line or fill.\nEngraving always runs with the focus on the "
        "surface.",
    "Ablauf wie deine Makros: $HZ (Stift berührt die Platte), hoch um „Anheben“,\nX/Y homen, runter um "
    "„Fokus-Versatz“ = Fokus auf der Oberfläche.":
        "Sequence like your macros: $HZ (pen touches the plate), up by “Lift”,\nhome X/Y, down by “Focus offset” = "
        "focus on the surface.",
    "Sicherheitsabstand Stift": "Pen safety distance", "Fokus beim Schneiden (Anteil der Stärke)":
        "Focus when cutting (share of the thickness)", "Höchstens so tief": "At most this deep",
    " mm unter der Oberfläche, sonst setzt der Stift auf": " mm below the surface, otherwise the pen touches down",
    "Kopf vorher so stellen, dass der Fokus auf dem leeren Bett liegt": "First set the head so that the focus is on "
        "the empty bed",
    "  (geschätzt)": "  (estimated)", "Plattenstärke ": "Plate thickness ", "Plattenstärke": "Plate thickness",
    "0 (nur Hand-Brücken)": "0 (manual tabs only)", "aus (Stege pro Form gilt)": "off (Tabs Per Shape applies)",
    "keine Grenze": "no limit",
    "Wird gespeichert, wirkt in AxolBeam aber noch nicht auf den G-Code":
        "Is saved, but does not affect the G-code in AxolBeam yet",
    "Ramp Length (noch ohne Wirkung)": "Ramp Length (no effect yet)", " mm Plattenstärke": " mm plate thickness",
    "Mitte der Auswahl": "Center of the selection", "Mitte der zuletzt gewählten Form": "Center of the last selected "
        "shape",
    "0 = Abstand wie jetzt; sonst wird der Mittelpunkt so gelegt, dass der Radius stimmt":
        "0 = distance as now; otherwise the center is placed so that the radius matches",
    "Genaue Größe": "Exact size", "von": "of", " Stück, gesamt ": " pieces, total ",
    "Der zuletzt gewählte Pfad ist die Bahn, die übrigen Formen werden kopiert.":
        "The last selected path is the track; the other shapes are copied along it.",
    "Schickt deinen eigenen Befehl an den Laser.": "Sends your own command to the laser.",
    "G-Code, eine Zeile pro Befehl. Am Ende auf G90 zurückstellen.": "G-code, one line per command. Switch back to "
        "G90 at the end.",
    "fährt alle Achsen in die Referenz": "moves all axes to the reference", "hebt die Sperre nach einem Alarm auf":
        "clears the lock after an alarm", "fährt zur gespeicherten Heimposition": "moves to the saved home position",
    "schaltet den Laser ein": "switches the laser on", "schaltet den Laser aus": "switches the laser off",
    "schaltet die Luftunterstützung ein": "switches the air assist on",
    "schaltet die Luftunterstützung aus": "switches the air assist off",
    "fährt die ": "moves the ", "-Achse in die Referenz": " axis to the reference", ", dann ": ", then ",
    "\n\nRechtsklick: bearbeiten oder löschen (dort steht auch der G-Code).":
        "\n\nRight-click: edit or delete (the G-code is shown there too).",
    "fährt ": "moves ", " auf Position ": " to position ", "fährt Z um ": "moves Z by ",
})

# ---------------------------------------------------------------------------------------- Werkzeuge (Barcode, Rotary, Packen ...)
EN_DIALOGS.update({
    "Beide Marken mit der Kamera gefunden.": "Both marks found with the camera.", "Eigene Größe": "Custom size",
    "Ausgewählte Form auf T1 (Platte)": "Selected shape on T1 (plate)", "Platte": "Plate",
    "Platte links (X)": "Plate left (X)", "Platte unten (Y)": "Plate bottom (Y)",
    " Teilen auf der Platte": " parts on the plate", "Größe und Lage": "Size and position",
    "Die Z-Achse ist im Gerät aus (Device Settings: Enable Z axis). Ohne Z werden alle Linien gleich gebrannt, der "
    "Test zeigt dann nichts.":
        "The Z axis is off in the device (Device Settings: Enable Z axis). Without Z all lines burn the same, so the "
        "test shows nothing.",
    "Auto-Advance (nach fertigem Auftrag und Save GCode)": "Auto-Advance (after a finished job and Save GCode)",
    "Ersetzt die Ausdrücke durch die aktuelle Ausgabe (Shift: nur ausgewählte Texte)":
        "Replaces the expressions with the current output (Shift: selected texts only)",
    "Ausgewählten Text variabel machen": "Make the selected text variable",
    "Rund um den Code mindestens 2 Module (QR: 4) frei lassen, sonst liest ihn\nnicht jedes Gerät. Für einen "
    "lesbaren Code eine Fill-Ebene nehmen.":
        "Leave at least 2 modules (QR: 4) free around the code, otherwise not every device can read it.\nFor a "
        "readable code use a fill layer.",
    "Marken mit Kopfkamera suchen": "Find marks with the head camera", "Kopf zur Mitte fahren": "Move head to the center",
    "Y: der Rotary hängt am Y-Anschluss. A: eigener Anschluss; die Y-Bewegungen des Auftrags gehen als A hinaus, "
    "der Kopf bleibt auf seinem Y":
        "Y: the rotary is connected to the Y port. A: its own port; the job's Y moves are sent out as A, the head "
        "stays at its Y",
    "Wie die Steuerung die A-Achse rechnet: Schritte je mm (dann zählt mm per Rotation) oder Schritte je Grad":
        "How the controller counts the A axis: steps per mm (then mm per rotation applies) or steps per degree",
    "Konische Objekte: Object Diameter = größter Durchmesser, dann Tools > Taper Warp.":
        "Conical objects: Object Diameter = largest diameter, then Tools > Taper Warp.",
    "Test (eine Umdrehung)": "Test (one revolution)",
    "Wirkt auf die Auswahl (ohne Auswahl auf alles). Die Grafik beginnt am oberen Ende des\nObjekts. Rotary: Object "
    "Diameter = größter Durchmesser. Undo nimmt es zurück.":
        "Acts on the selection (on everything without a selection). The graphic starts at the top end of the\n"
        "object. Rotary: Object Diameter = largest diameter. Undo reverts it.",
    "Erst die zwei Marken im Dokument setzen.": "Set the two marks in the document first.",
    "Die Kopfkamera ist nicht ausgerichtet.": "The head camera is not aligned.",
    "Add Tabs: auf eine Kontur klicken = Brücke, ziehen = verschieben, Doppelklick oder Shift+Klick = entfernen":
        "Add Tabs: click a contour = tab, drag = move, double-click or Shift+click = remove",
    "Die Bibliothek wurde geändert. Speichern?": "The library was changed. Save?", "keine": "none",
    "Erst die Teile markieren, die gepackt werden sollen.": "First select the parts that are to be packed.",
    "Es gibt keine Form auf der Werkzeugebene T1, die als Platte dienen kann.":
        "There is no shape on tool layer T1 that can serve as a plate.",
    " passen nicht und bleiben, wo sie sind": " do not fit and stay where they are", "Z von": "Z from",
    "Nur mit Z-Achse und gültiger Referenzmessung. Die dünnste Linie ist der Fokus.\nVorzeichen: + = Kopf näher am "
    "Material (Fokus tiefer), − = Kopf höher.\nMit Taster wird die Tiefe begrenzt; ein Bereich darüber hinaus wird "
    "abgelehnt.":
        "Only with a Z axis and a valid reference measurement. The thinnest line is the focus.\nSign: + = head "
        "closer to the material (focus lower), − = head higher.\nWith a probe the depth is limited; a range beyond "
        "that is rejected.",
    "Kamm mit Schlitzen um die Plattenstärke: der Schlitz, in den die Platte\nstramm passt, ergibt das Passmaß.":
        "Comb with slots around the plate thickness: the slot the plate\nfits into snugly gives the fit size.",
    "keine CSV-Datei": "not a CSV file", "Erst einen Text markieren.": "Select a text first.",
    "Bar Code ändern": "Change bar code", "Ausgabe nicht ausgerichtet": "Output not aligned",
    "Erst die Marke im Dokument markieren.": "First select the mark in the document.",
    "Keine Kopfposition: erst verbinden und den Kopf auf die Marke fahren.":
        "No head position: connect first and move the head onto the mark.",
    "Den Kopf auf drei Punkte am Rand des Kreises fahren und je übernehmen.":
        "Move the head to three points on the edge of the circle and apply each.",
    "Rotary-Achse eine Umdrehung drehen": "Turn the rotary axis one revolution",
    "Es fehlen Marken: zwei im Dokument und zwei echte.": "Marks are missing: two in the document and two real ones.",
    "Rotary auf Achse A: Die Steuerung meldet keine A-Achse (Statusbericht/$I). Der Auftrag würde mit error:20 "
    "abbrechen. Rotary Setup auf Achse Y stellen (Rotary am Y-Anschluss) oder eine Steuerung mit A-Achse "
    "verwenden.":
        "Rotary on axis A: the controller reports no A axis (status report/$I). The job would abort with error:20. "
        "Set Rotary Setup to axis Y (rotary on the Y port) or use a controller with an A axis.",
    "Tabs für Ebene eingeschaltet, nur die von Hand gesetzten Brücken (automatische Anzahl 0)":
        "Tabs enabled for the layer, only the manually placed tabs (automatic count 0)",
    "{in}: Datei mit der Auswahl (SVG) · {out}: Datei, die das Werkzeug schreibt (SVG, DXF oder .lbrn2)\nDas "
    "Ergebnis kommt als neue Formen ins Dokument.":
        "{in}: file with the selection (SVG) · {out}: file the tool writes (SVG, DXF or .lbrn2)\nThe result is "
        "inserted into the document as new shapes.",
    "Material / Stärke": "Material / thickness", "Stärke (mm, 0 = keine)": "Thickness (mm, 0 = none)",
    "Ein Teil der Linien läge tiefer, als der Taster erlaubt; sie würden alle gleich tief gebrannt und falsch "
    "beschriftet. Bereich „Z bis“ verkleinern.\n":
        "Some of the lines would be deeper than the probe allows; they would all burn equally deep and be labeled "
        "wrongly. Reduce the range “Z to”.\n",
    "Die Z-Achse ist im Gerät aus (Device Settings: Enable Z axis).": "The Z axis is off in the device (Device "
        "Settings: Enable Z axis).",
    "Erst eine gültige Referenzmessung (Antasten) machen.": "First make a valid reference measurement (probing).",
    " Die Steuerung kennt diese Achse vermutlich nicht (GRBL ohne A-Achse: Rotary über Y).":
        " The controller probably does not know this axis (GRBL without an A axis: rotary via Y).",
    ": Ob die Steuerung eine A-Achse hat, ließ sich nicht feststellen; beim ersten Fehler wird abgebrochen.":
        ": Whether the controller has an A axis could not be determined; the job aborts at the first error.",
    "Brücken gibt es nur auf Line-Ebenen (Ebene ": "Tabs exist only on Line layers (layer ", " ist ": " is ",
    "Das Werkzeug hat länger als ": "The tool took longer than ", " s gebraucht und wurde beendet.":
        " s and was terminated.",
    ": fertig, keine Formen zurück": ": done, no shapes returned", " Form(en) übernommen": " shape(s) applied",
    " Einträge übernommen": " entries applied", " verknüpfte Ebene(n) aus der Bibliothek aktualisiert":
        " linked layer(s) updated from the library",
    "“ löschen?": "” delete?", "Presets nicht lesbar: ": "Presets not readable: ", " eigene Ebenen. Von den 30 Ebenen tragen ":
        " own layers. Of the 30 layers, ",
    ". Weniger Felder wählen oder den Test direkt starten (dann braucht er keine Ebenen im Dokument).":
        ". Choose fewer fields or start the test directly (then it needs no layers in the document).",
    "Daraus lässt sich kein ": "No ", " ist keine Fill-Ebene: der Code wird nur als Umriss gebrannt. Für einen "
        "lesbaren Code eine Fill-Ebene nehmen.":
        " is not a Fill layer: the code is only burned as an outline. For a readable code use a Fill layer.",
    "Das Muster liegt nicht ganz im Arbeitsbereich, kein Rahmen: ": "The pattern is not entirely inside the work "
        "area, no frame: ",
})

# ---------------------------------------------------------------------------------------- Hauptfenster, Einstellungen, Hilfe
EN_DIALOGS.update({
    "Cursor-Größe: später": "Cursor size: later",
    "Ohne Wirkung: Kurven werden als echte Bézierkurven gezeichnet, in jeder Zoomstufe scharf. Für den Auftrag "
    "gilt Curve Tolerance (Import / Export).":
        "No effect: curves are drawn as true Bézier curves, sharp at every zoom level. For the job, Curve "
        "Tolerance (Import / Export) applies.",
    "Später: importierte Formen landen immer auf den Ebenen der Datei, Werkzeugebenen (T1, T2) nur aus .axb, .lwk und "
    ".lbrn2.":
        "Later: imported shapes always land on the file's layers, tool layers (T1, T2) only from .axb, .lwk and .lbrn2.",
    "An Ort einfügen": "Paste in Place", "Alles auswählen": "Select All", "Zuletzt geöffnet": "Recent Files",
    "Drucken (nur Schwarz)": "Print (black only)", "Drucken (mit Farben)": "Print (with colors)",
    "Seitenleisten ein/aus": "Sidebars on/off", "Schnellhilfe und Notizen": "Quick help and notes",
    "Neu aus Vorlage": "New from template", "Pfad schließen": "Close path",
    "Rechteck zeichnen: ziehen. Strg hält quadratisch, Umschalt zieht von der Mitte.":
        "Draw rectangle: drag. Ctrl keeps it square, Shift draws from the center.",
    "Ellipse zeichnen: ziehen. Strg hält rund, Umschalt zieht von der Mitte.":
        "Draw ellipse: drag. Ctrl keeps it round, Shift draws from the center.",
    "Linien zeichnen: klicken setzt Punkte, ziehen macht Kurven, Enter beendet, Klick auf den Start schließt.":
        "Draw lines: click places points, dragging makes curves, Enter finishes, clicking the start closes.",
    "Knoten bearbeiten: Knoten ziehen, Doppelklick fügt ein, Entf löscht, I teilt, B bricht.":
        "Edit nodes: drag nodes, double-click inserts, Del deletes, I splits, B breaks.",
    "Laser positionieren: Klick fährt den Kopf an diese Stelle (nur verbunden).":
        "Position laser: click moves the head to this spot (connected only).",
    "Vorschau: zeigt den Weg des Lasers mit Zeitschätzung, Schieberegler läuft den Auftrag ab.":
        "Preview: shows the laser path with a time estimate, the slider plays back the job.",
    "Start: schickt den Auftrag zum Laser. Vorher Messung und Rahmen prüfen.":
        "Start: sends the job to the laser. Check the measurement and frame first.",
    "Frame: fährt den Rahmen der Auswahl oder des Auftrags ab, Laser aus.":
        "Frame: traces the outline of the selection or the job, laser off.",
    "Schnitte / Ebenen: jede Farbe ist eine Ebene mit Modus (Line, Fill, Offset Fill, Image) und Werten. "
    "Doppelklick öffnet die Einstellungen.":
        "Cuts / Layers: each color is a layer with a mode (Line, Fill, Offset Fill, Image) and values. Double-click "
        "opens the settings.",
    "Move: Kopf verfahren, Positionen speichern, Z relativ.": "Move: jog the head, save positions, relative Z.",
    "Konsole: Befehle direkt an die Steuerung, Antworten der Steuerung.":
        "Console: commands straight to the controller, responses from the controller.",
    "Nächste Kamera": "Next camera", "Kamera-Einstellungen öffnen...": "Open camera settings...",
    "Beim Öffnen anzeigen": "Show on startup", "\n\nEigene Lasersoftware für GRBL-Steuerungen.\nPython ":
        "\n\nOwn laser software for GRBL controllers.\nPython ",
    "Die Maus über ein Element halten und F1 drücken zeigt Hilfe dazu.": "Hold the mouse over an element and press "
        "F1 to see help for it.",
    "Automatische Sicherung wiederhergestellt - bitte speichern": "Automatic backup restored - please save",
    "Kürzel": "Shortcut", "Alle auf Vorgabe": "Reset all",
    "Standard-Overlaybild, Vorschauqualität, Zeitraffer, Stream-Server und Parkposition stehen in den "
    "Kamera-Einstellungen.":
        "Default overlay image, preview quality, time lapse, stream server and park position are in "
        "the camera settings.",
    "Updates kommen über GitHub (git pull)": "Updates come via GitHub (git pull)",
    "Name der Vorlage": "Template name",
    " ist eine Projektdatei.\n\nÖffnen ersetzt das ganze Dokument": " is a project file.\n\nOpening replaces the "
        "whole document",
    ", vorher wird nach dem Speichern gefragt. Importieren fügt nur die Formen in die aktuelle Seite ein "
    "(rückgängig mit Strg+Z).":
        ", you are asked about saving first. Importing only inserts the shapes into the current page (undo with "
        "Ctrl+Z).",
    "Die letzte Seite kann nicht gelöscht werden": "The last page cannot be deleted",
    "Diese Einstellungen verändern jeden Auftrag": "These settings change every job",
    "Halte die Maus über einen Knopf, ein Feld oder einen Menüpunkt und drücke F1: Dann siehst du hier eine kurze "
    "Erklärung. Alles andere findest du unter Hilfe > Glossar. Darunter stehen auch die Notizen zu diesem "
    "Projekt.":
        "Hold the mouse over a button, a field or a menu item and press F1: you then see a short explanation here. "
        "Everything else is under Help > Glossary. The notes for this project are below it.",
    "Notizen zum Projekt": "Project notes",
    "Auto-save Interval (Minuten, 0 = aus)": "Auto-save Interval (minutes, 0 = off)",
    "Cursor-Größe (später)": "Cursor size (later)", "Cursor-Größe (later)": "Cursor size (later)",
    "DXF Export: Bögen (aus = Linien)": "DXF Export: arcs (off = lines)",
    "SVG ohne Maßangabe": "SVG without unit", " ist keine lesbare Art Library:\n": " is not a readable Art Library:\n",
    "Einstellungen, Geräte, Makros, Kameras und Bibliotheken werden ersetzt. Der jetzige Stand wird vorher "
    "gesichert. Fortfahren?":
        "Settings, devices, macros, cameras and libraries will be replaced. The current state is backed up first. "
        "Continue?",
    "Einstellungen, Geräte, Makros, Kameras und Bibliotheken werden durch diese Sicherung ersetzt. Der jetzige Stand "
    "wird vorher gesichert. Fortfahren?":
        "Settings, devices, macros, cameras and libraries will be replaced by this backup. The current state is "
        "backed up first. Continue?",
    "Automatische Sicherung": "Automatic backup", "Automatische Sicherung zurückholen": "Restore automatic backup",
    "Es gibt noch keine automatische Sicherung.": "There is no automatic backup yet.",
    "festes Kürzel ": "fixed shortcut ", "festes Kürzel": "fixed shortcut", "Menü ": "Menu ",
    " (bekommt dann einen anderen Buchstaben)": " (then gets a different letter)",
    "Es gibt doppelt belegte Kürzel. Trotzdem übernehmen?": "Some shortcuts are assigned twice. Apply anyway?",
    "(keine Vorlagen)": "(no templates)", "Im beobachteten Ordner ist ": "In the watched folder, ",
    " neu.\n\nÖffnen?": " is new.\n\nOpen?",
    "AxolBeam wurde nicht normal beendet. Die automatische Sicherung vom ":
        "AxolBeam did not exit normally. The automatic backup from ",
    "Zurücksetzen (Zeile)": "Reset (row)",
    "Hotkeys": "Hotkeys", "Notizen": "Notes", "Einstellungen": "Settings",
    "Reset (Zeile)": "Reset (row)", "Höhe": "Height", "Größe": "Size",
})
# ---------------------------------------------------------------------------------------- Statuszeilen und Meldungen (Zeichenwerkzeuge, Laser)
EN_DIALOGS.update({
    "Trim: auf das Stück klicken, das weg soll (Ctrl: nicht verbinden, Shift: Kopie behalten)":
        "Trim: click the piece to remove (Ctrl: do not join, Shift: keep a copy)",
    "Trim: Stück entfernt": "Trim: piece removed",
    "Text: Klick setzt die Einfügemarke, dann tippen; Enter neue Zeile, Esc fertig":
        "Text: click sets the cursor, then type; Enter new line, Esc done",
    "Rechteck, Ellipse und Text erst in Pfade wandeln: Doppelklick darauf (oder Ctrl+Shift+C)":
        "Convert rectangle, ellipse and text to paths first: double-click them (or Ctrl+Shift+C)",
    "Knoten bearbeiten: Knoten ziehen; Tasten beim Überfahren D I M C S B L A T E":
        "Edit Nodes: drag nodes; keys while hovering D I M C S B L A T E",
    "Erst in Pfad wandeln (Doppelklick) bzw. Gruppe auflösen": "Convert to path first (double-click) or ungroup",
    "In Pfad gewandelt: Knoten können jetzt bearbeitet werden": "Converted to path: nodes can be edited now",
    "Gruppe: erst Ungroup (Ctrl+U), dann Knoten bearbeiten": "Group: Ungroup first (Ctrl+U), then edit nodes",
    "Knoten löschen": "Delete node", "Knoten einfügen": "Insert node",
    "Trim: Gruppe erst auflösen (Ungroup, Ctrl+U)": "Trim: ungroup first (Ungroup, Ctrl+U)",
    "Radius: keine Ecke in der Nähe": "Radius: no corner nearby",
    "Radius: zu groß für diese Ecke oder keine Ecke zwischen zwei Linien":
        "Radius: too large for this corner or no corner between two lines",
    "Tangentenkreis: genau drei Kreise wählen": "Tangent circle: select exactly three circles",
    " Lösungen, Klick auf eine (Shift: mehrere)": " solutions, click one (Shift: several)",
    "Verzerren / Verformen: gesperrte Formen in der Auswahl, erst entsperren":
        "Warp / Deform: locked shapes in the selection, unlock first",
    "Verzerren / Verformen: erst Formen wählen": "Warp / Deform: select shapes first",
    "; Doppelklick setzt einen Anfasser zurück, Esc beendet": "; double-click resets a handle, Esc finishes",
    "Das ist ein Objekt (Rechteck, Ellipse oder Text): Doppelklick wandelt es in einen bearbeitbaren Pfad":
        "This is an object (rectangle, ellipse or text): double-click converts it into an editable path",
    " Knoten gewählt": " nodes selected", "Stück löschen": "Delete piece", "Verlängern": "Extend", "Kürzen": "Trim",
    "E: nur an einem offenen Ende": "E: only at an open end",
    "E: kein Pfad in Verlängerung gefunden": "E: no path found in the extension",
    " Formen gewählt": " shapes selected", " Formen wählen": " select shapes",
    "Copy Along Path: Formen und zuletzt den Pfad wählen": "Copy Along Path: select the shapes and finally the path",
    "Mirror Across Line: Formen und zuletzt die Spiegellinie wählen":
        "Mirror Across Line: select the shapes and finally the mirror line",
    " (Bezug: zuletzt gewählte Form)": " (reference: last selected shape)",
    "Zwei-Punkte: zwei Punkte an der Form, dann zwei Zielpunkte": "Two-Point: two points on the shape, then two "
        "target points",
    "Maske angewandt (Remove Mask holt die Form zurück)": "Mask applied (Remove Mask restores the shape)",
    "Bild zuschneiden: die Form liegt nicht auf dem Bild": "Crop image: the shape does not lie on the image",
    "Maske anwenden: die Form muss geschlossen sein": "Apply mask: the shape must be closed",
    "Remove Mask: kein Bild mit Maske gewählt": "Remove Mask: no image with a mask selected",
    "Bearbeitetes Bitmap speichern: ein Bild wählen": "Save processed bitmap: select an image",
    "Gespeichert mit ": "Saved with ", "Bild ersetzen: ein Bild wählen": "Replace image: select an image",
    "Bild anpassen: ein Bild wählen": "Adjust image: select an image",
    "Trace Image: ein Bild wählen": "Trace Image: select an image",
    "In Bitmap umwandeln: Vektoren wählen": "Convert to bitmap: select vectors",
    ": ein Bild und eine geschlossene Form wählen": ": select an image and a closed shape",
    "Auftrag mit ": "Job with ", "Auftrag abgebrochen, Z steht evtl. tiefer": "Job aborted, Z may be lower",
    "Die Kopfposition ist unbekannt. Erst verbinden.": "The head position is unknown. Connect first.",
    "Print and Cut braucht Start From: Absolute Coords (die Ausrichtung gilt für die Maschinenkoordinaten).":
        "Print and Cut needs Start From: Absolute Coords (the alignment applies to machine coordinates).",
    "Nichts auszugeben: keine sichtbare Ebene mit Output enthält Formen.":
        "Nothing to output: no visible layer with Output contains shapes.",
    "Rahmen nur um die Formen im Arbeitsbereich: ": "Frame only around the shapes inside the work area: ",
    " Form(en) liegen außerhalb und werden nicht ausgegeben": " shape(s) lie outside and are not output",
    "Z von Hand bewegt": "Z moved by hand", "Pfad aus Schnitt erzeugen: ": "Create path from cut: ",
    "Nicht verbunden oder Z unbekannt.": "Not connected or Z unknown.",
    "Außerhalb des Arbeitsbereichs": "Outside the work area", ". Erst Home oder $X (Entsperren).":
        ". Run Home or $X (Unlock) first.",
    "G-Code gespeichert, geschätzt ": "G-code saved, estimated ",
    "Bett-Null ist nicht gesetzt oder ungültig (nach Homing, Alarm oder Abbruch). Kopf auf das Bett fokussieren und "
    "„Bett-Null hier setzen“.":
        "Bed zero is not set or invalid (after homing, alarm or abort). Focus the head on the bed and use “Set bed "
        "zero here”.",
    "Es gibt noch keine gültige Referenzmessung der Plattenoberfläche.\nOhne Messung weiß AxolBeam nicht, wo der "
    "Fokus steht.\n\nJetzt antasten und danach starten?":
        "There is no valid reference measurement of the plate surface yet.\nWithout a measurement AxolBeam does not "
        "know where the focus is.\n\nProbe now and start afterwards?",
    "Fire ist im Gerät ausgeschaltet (Enable Laser Fire Button).": "Fire is switched off in the device (Enable Laser "
        "Fire Button).",
    "Bett-Null ungültig (": "Bed zero invalid (", "). Vor dem Lasern neu setzen.": "). Set it again before lasering.",
    "noch ~": "about ", "Auftrag nicht fertig, Z steht evtl. tiefer": "Job not finished, Z may be lower",
    "Auftrag nicht fertig": "Job not finished",
    ": Verknüpfung mit der Materialbibliothek gelöst, es gelten deine Werte.":
        ": link to the material library removed, your values apply.",
    "\n\nAbbrechen oder nur die Formen im Arbeitsbereich ": "\n\nCancel or only the shapes inside the work area ",
    ": offene Formen auf einer Fill-Ebene werden nicht gefüllt": ": open shapes on a Fill layer are not filled",
    " % über der Grenze ": " % above the limit ", "Rahmen mit eingeschaltetem Laser (": "Frame with the laser on (",
    "Fire ist über ": "Fire is above ", "Von Hand geänderte Ebene(n) ": "Layer(s) changed by hand ",
    "Laser feuern mit ": "Fire laser with ", " %, solange der Knopf gedrückt ist": " % while the button is held",
    " (Steuerung kennt die A-Achse nicht: Rotary Setup auf Y stellen)":
        " (controller does not know the A axis: set Rotary Setup to Y)",
    "Änderung": "Change", "Kamerabild der ausgewählten Kamera unter die Arbeitsfläche legen":
        "Place the camera image of the selected camera under the work area",
    "Das Dokument wurde geändert. Änderungen speichern?": "The document has been changed. Save changes?",
    " (nur die aktuelle Seite, die anderen Seiten sind nicht enthalten)":
        " (current page only, the other pages are not included)",
    "Gruppe aufgelöst": "Group dissolved", "Verbindung zum Laser verloren": "Connection to the laser lost",
    "Live-Bild der Kameras, umschaltbar": "Live image of the cameras, switchable",
    " doppelte Formen gelöscht": " duplicate shapes deleted",
    "Das ist eine Projektdatei. Öffnen (ersetzt das Dokument) oder nur die Formen importieren?":
        "This is a project file. Open it (replaces the document) or only import the shapes?",
    " steuert AxolBeam nicht direkt. G-Code dafür speichern (File > Save G-code) und an der Steuerung starten.":
        " is not controlled directly by AxolBeam. Save G-code for it (File > Save G-code) and start it on the "
        "controller.",
    "Verbindung zum Laser verloren: ": "Connection to the laser lost: ",
    ". Nach dem Wiederverbinden kann der Auftrag fortgesetzt werden (Homing und Referenz nötig).":
        ". After reconnecting the job can be resumed (homing and reference required).",
    "Referenzmessung: Taststift fährt auf die Platte, dann X/Y homen": "Reference measurement: the probe pin moves "
        "onto the plate, then home X/Y",
    "Konsolenbefehl mit Z oder Homing": "Console command with Z or homing",
    "Nicht alles aus der Datei wurde übernommen:\n\n": "Not everything from the file was imported:\n\n",
    "Neue Formen kommen auf Ebene C": "New shapes go onto layer C",
    "Neue Formen kommen auf Ebene T": "New shapes go onto layer T", " gesperrte Formen bleiben auf ihrer Ebene (Unlock)":
        " locked shapes stay on their layer (Unlock)",
    " ist schon belegt; erst deren Formen umlegen": " is already in use; move its shapes first",
    " gesperrte Formen werden nicht gelöscht (Unlock)": " locked shapes are not deleted (Unlock)",
    "Verbinde mit ": "Connecting to ", "Referenzmessung ungültig (": "Reference measurement invalid (",
    "). Vor dem Lasern neu antasten.": "). Probe again before lasering.",
    "Datei konnte nicht gelesen werden:\n": "File could not be read:\n",
    "Speichern fehlgeschlagen, die alte Datei ist unverändert:\n": "Saving failed, the old file is unchanged:\n",
    "Seitenverhältnis sperren": "Lock aspect ratio", "Höhe in %": "Height in %",
    "Bezugspunkt für Position, Größe und Drehen": "Reference point for position, size and rotation",
    "Einheit aller Längenfelder (gespeichert wird immer in mm)": "Unit of all length fields (always saved in mm)",
    "muss größer 0 sein": "must be greater than 0",
    "Rechteck um die Ausgabe abfahren (Shift+Klick: mit Laser)": "Trace a rectangle around the output (Shift+click: "
        "with laser)",
    "Gummiband-Umriss der Ausgabe abfahren (Shift+Klick: mit Laser)": "Trace a rubber-band outline of the output "
        "(Shift+click: with laser)",
    "Gemeinsame Kanten benachbarter Teile nur einmal schneiden": "Cut shared edges of neighboring parts only once",
    "Befehl eingeben, z. B. $$ oder G0 X10": "Enter a command, e.g. $$ or G0 X10",
    "Werte der Ebene kopieren": "Copy layer values", "Ebene C": "Layer C", ": Auswahl auf diese Ebene legen": ": move the selection onto this layer",
    ": wird nie gelasert (Hilfslinien, Notizen)": ": is never lasered (guide lines, notes)",
    "Ebene löschen": "Delete layer", "  (Gerät)": "  (device)", " mit ": " with ", " Formen löschen?": " shapes: delete?",
    "Text folgt dem Pfad (lösen: Remove Path from Text oder Pfad löschen)": "Text follows the path (release: Remove "
        "Path from Text or delete the path)",
    " Stelle(n) laufen vergrößerte Schlitze ineinander oder in den Rand (neues Maß zu groß?)":
        " place(s) where enlarged slots run into each other or into the edge (new size too large?)",
    "Text Options: gesperrte Texte bleiben unverändert (Unlock)": "Text Options: locked texts stay unchanged (Unlock)",
    "In Pfad wandeln: Auswahl ist schon Pfad": "Convert to path: the selection is already a path",
    " Stücke -> ": " pieces -> ", "Versatz: kein Ergebnis (Abstand zu groß)": "Offset: no result (distance too large)",
    "Boolean: nur geschlossene Formen": "Boolean: closed shapes only", "Boolean: das Ergebnis ist leer":
        "Boolean: the result is empty",
    "Verschweißen: nur geschlossene Formen": "Weld: closed shapes only",
    "Boolean Assistant: genau zwei Formen wählen": "Boolean Assistant: select exactly two shapes",
    "Formen schneiden: die zuletzt gewählte Form muss geschlossen sein":
        "Cut shapes: the last selected shape must be closed",
    " Teile (innen und außen je eine Gruppe)": " parts (one group each for inside and outside)",
    "Pfad auf Text anwenden: einen Text und einen Pfad wählen": "Apply Path to Text: select a text and a path",
    "Pfad auf Text anwenden: der Text ist gesperrt (Unlock)": "Apply Path to Text: the text is locked (Unlock)",
    "Pfad vom Text entfernen: einen Text auf einem Pfad wählen": "Remove Path from Text: select a text on a path",
    " Text(e) vom Pfad gelöst": " text(s) released from the path", "Kein Ergebnis: der Abstand ist zu groß":
        "No result: the distance is too large",
    "A = zuerst gewählte Form, B = zweite": "A = first selected shape, B = second", "Intersection (A und B)":
        "Intersection (A and B)", "Exclusive (A oder B)": "Exclusive (A or B)", " wählen": " select",
    "Close Path: nichts zu schließen": "Close Path: nothing to close",
    "Boolean: genau zwei Formen wählen (Weld für mehr)": "Boolean: select exactly two shapes (Weld for more)",
    "Schlitze anpassen: keine passenden Schlitze gefunden": "Adjust slots: no matching slots found",
    " Schlitze/Zapfen geändert": " slots/tabs changed", " Schlitze/Zapfen mit „Apply“ geändert":
        " slots/tabs changed with “Apply”",
    "Variable Text: der Text ist ein Ausdruck (Serial Number 0ddd, Date/Time dd.MM.yyyy,\nMerge/CSV %0 %1, Cut "
    "Setting p s). Zähler und CSV: Window > Variable Text":
        "Variable Text: the text is an expression (Serial Number 0ddd, Date/Time dd.MM.yyyy,\nMerge/CSV %0 %1, Cut "
        "Setting p s). Counter and CSV: Window > Variable Text",
    "Versatz: Startversatz des Textes entlang des Pfads (nur Text auf Pfad)":
        "Offset: start offset of the text along the path (text on path only)",
    "Bogenradius: Text um einen Kreis biegen (0 = gerade); Distort verzerrt die Buchstaben mit":
        "Arc radius: bend the text around a circle (0 = straight); Distort warps the letters too",
    "Ratio: Innenradius / Außenradius der Zacken": "Ratio: inner radius / outer radius of the points",
    "Bulge: Kanten nach außen (+) oder innen (−) wölben, 0 = gerade": "Bulge: curve edges outwards (+) or inwards (−), "
        "0 = straight",
    "Variable Text: wird zu Current addiert (Seriennummer bzw. CSV-Zeile)": "Variable Text: is added to Current "
        "(serial number or CSV row)",
    " Formen gewählt (gemeinsame Werte)": " shapes selected (common values)",
    "Auftrag ab der Stelle des Schiebers starten": "Start the job from the slider position", "Kopf": "Head",
    "  (rückgängig gemacht)": "  (undone)", "Brücken setzen: auf die Kontur klicken": "Place tabs: click the contour",
    "Verbindung zum Laser wählen": "Choose the connection to the laser", "Raspberry Pi über WLAN": "Raspberry Pi over Wi-Fi",
    "Suche läuft …": "Searching …", "Kein Pi gefunden · Suche läuft …": "No Pi found · searching …",
    "Kein Pi gefunden": "No Pi found", "Kein USB-Gerät gefunden": "No USB device found",
    "Glossar - Funktionen und Begriffe": "Glossary - functions and terms", " Einträge": " entries",
    "Rahmen": "Frame", "Laserparameter": "Laser parameters", "Gerätesteuerung": "Device control",
})
EN_DIALOGS.update({
    "d Dezimal, h/H Hex; Anzahl = Breite, führende 0 füllt mit Nullen (0ddd → 001).\nNur ein Block je Text, Text in "
    "'einfachen Anführungszeichen' bleibt wörtlich.":
        "d decimal, h/H hex; count = width, a leading 0 pads with zeros (0ddd → 001).\nOnly one block per text, text "
        "in 'single quotes' stays literal.",
    "dd.MM.yyyy HH:mm:ss · d/dd/ddd/dddd Tag · M/MM/MMM/MMMM Monat · yy/yyyy Jahr\nh/hh (12 h mit AP), H/HH, m/mm, "
    "s/ss, z/zzz, AP/ap, t Zeitzone, w Woche · 'Text' wörtlich":
        "dd.MM.yyyy HH:mm:ss · d/dd/ddd/dddd day · M/MM/MMM/MMMM month · yy/yyyy year\nh/hh (12 h with AP), H/HH, "
        "m/mm, s/ss, z/zzz, AP/ap, t time zone, w week · 'Text' literal",
    "%0 erste Spalte, %1 zweite … der Zeile Current (Zeile 0 = erste Zeile der Datei,\nbei „Kopfzeile“ die erste "
    "Zeile danach)":
        "%0 first column, %1 second … of the row Current (row 0 = first row of the file,\nwith “header row” the "
        "first row after it)",
    "C<n> Ebene n · s/S Tempo · p/P Max Power · m/M Min Power · n Durchgänge · d DPI\ni/I Interval · L Lasername · "
    "z/Z Z-Versatz · q/Q, k/K · 'Text' wörtlich":
        "C<n> layer n · s/S speed · p/P Max Power · m/M Min Power · n passes · d DPI\ni/I Interval · L laser name · "
        "z/Z Z offset · q/Q, k/K · 'Text' literal",
    "http://192.168.1.20:8080/stream  oder  rtsp://…": "http://192.168.1.20:8080/stream  or  rtsp://…",
    "Noch keine Ebenen. Zeichne eine Form.": "No layers yet. Draw a shape.",
})
# <<MORE>>

# ======================================================================================== Engine
_NUM = re.compile(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d|\d+(?:[.,]\d+)?")
_MASKED: dict[str, str] = {}
_FRAGMENTS: list[tuple[str, str]] = []
_INVERSE: dict[str, str] = {}
_INDEXED_FOR = -1


def _mask(text: str):
    nums: list[str] = []

    def rep(m):
        nums.append(m.group(0))
        return "{}"
    return _NUM.sub(rep, text), nums


def _template(key: str, val: str) -> str | None:
    """Wert mit den Zahlen des Schlüssels als {0}, {1} ... (None, wenn der Schlüssel keine Zahlen hat)."""
    _, nums = _mask(key)
    if not nums or "{" in val or "}" in val:
        return None
    used: dict[str, int] = {}

    def rep(m):
        s = m.group(0)
        idx = [i for i, n in enumerate(nums) if n == s]
        if not idx:
            return s
        k = used.get(s, 0)
        used[s] = k + 1
        return "{%d}" % idx[min(k, len(idx) - 1)]
    return _NUM.sub(rep, val)


def _build() -> None:
    """Indizes neu bauen (nur wenn sich die Wörterbücher geändert haben)."""
    global _INDEXED_FOR
    sig = len(EN_DIALOGS) + len(i18n_de.DE2) + len(i18n_de_extra.EN_OF)
    if sig == _INDEXED_FOR:
        return
    _INDEXED_FOR = sig
    _MASKED.clear()
    _FRAGMENTS.clear()
    _INVERSE.clear()
    for k, v in EN_DIALOGS.items():
        mk, nums = _mask(k)
        if nums:
            t = _template(k, v)
            if t is not None:
                _MASKED.setdefault(mk, t)
        # Standalone form labels must not alter compound words such as Benutzer-Nullpunkt.
        if len(k) >= 8 and k not in ("Benutzer", "Steuerung", "Einschalten"):
            _FRAGMENTS.append((k, v))
    for k, v in i18n_de_extra.EN_OF.items():
        if len(k) >= 8 and k not in EN_DIALOGS:
            _FRAGMENTS.append((k, v))
    _FRAGMENTS.sort(key=lambda kv: -len(kv[0]))
    keys = set(i18n_de.DE2)
    for en, de in i18n_de.DE2.items():
        if de != en and de not in keys and de not in _INVERSE:
            _INVERSE[de] = en
    EN_CACHE.cache_clear() if "EN_CACHE" in globals() else None


_QUOTE_RX = re.compile(r"„([^“„]*)“")


def _inverse(plain: str) -> str | None:
    if plain in _INVERSE:
        return _INVERSE[plain]
    m = i18n_de._SUFFIX.match(plain)
    if m:
        base = (m.group("base") or "").strip()
        if base in _INVERSE:
            return _INVERSE[base] + (m.group("dots") or "") + (m.group("key") or "")
    return None


def _lookup(plain: str) -> str | None:
    """Ganzer Text bekannt (genau, mit Zahlen maskiert, EN_OF, Umkehrung von DE2)."""
    if plain in EN_DIALOGS:
        return EN_DIALOGS[plain]
    if plain in i18n_de_extra.EN_OF:
        return i18n_de_extra.EN_OF[plain]
    mk, nums = _mask(plain)
    if nums and mk in _MASKED:
        try:
            return _MASKED[mk].format(*nums)
        except (IndexError, KeyError, ValueError):
            pass
    return _inverse(plain)


_RULES: list[tuple[re.Pattern, object]] = []


def _rule(rx: str, rep) -> None:
    _RULES.append((re.compile(rx, re.S), rep))


def _tr(s: str) -> str:
    return en_of(s)


def _translate(plain: str, depth: int = 0) -> str:
    r = _lookup(plain)
    if r is not None:
        return r
    if depth < 4:
        for rx, rep in _RULES:
            m = rx.match(plain)
            if m:
                r = rep(m) if callable(rep) else m.expand(rep)
                if r is not None:
                    return r
        if "<" in plain and ">" in plain:                       # HTML: nur die Textstücke zwischen den Tags
            parts = re.split(r"(<[^>]*>)", plain)
            out = [p if p.startswith("<") else (_translate(p, depth + 1) if p.strip() else p) for p in parts]
            res = "".join(out)
            if res != plain:
                return res
        if "\n" in plain:                                        # mehrzeilig: Zeile für Zeile
            out = [_translate(p, depth + 1) if p.strip() else p for p in plain.split("\n")]
            res = "\n".join(out)
            if res != plain:
                return res
        if " · " in plain:
            res = " · ".join(_translate(p, depth + 1) if p.strip() else p for p in plain.split(" · "))
            if res != plain:
                return res
        # Satzweise: "Satz eins. Satz zwei." (nur wenn mehrere ganze Sätze bekannt sind)
        parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„“\"(])", plain)
        if len(parts) > 1:
            res = " ".join(_translate(p, depth + 1) for p in parts)
            if res != plain:
                return res
        # Satzzeichen am Ende ("Text:" / "Text …") ablösen
        m = re.match(r"^(.*?)(\s*(?:\.\.\.|…|:))$", plain, re.S)
        if m and m.group(1):
            r = _lookup(m.group(1))
            if r is not None:
                return r + m.group(2)
    # Teilsätze aus zusammengesetzten Texten ersetzen (längste zuerst)
    res = plain
    for k, v in _FRAGMENTS:
        if k in res:
            res = res.replace(k, v)
    return res


@lru_cache(maxsize=8192)
def EN_CACHE(text: str) -> str:
    plain = text
    out = _translate(plain)
    if out == plain and "&" in plain:                          # Tastenkürzel-"&" ("&Weiter"), aber nicht "Kamerahöhe & Lage"
        plain = text.replace("&", "")
        out = _translate(plain)
    return _QUOTE_RX.sub(r"“\1”", out) if out != plain else text


def en_of(text: str) -> str:
    """Englische Fassung eines deutschen Originaltexts (unverändert, wenn nichts Deutsches erkannt wird)."""
    if not text or not isinstance(text, str):
        return text
    from . import texts
    if texts.owns(text, "en"):                 # already a finished English text of the catalogue
        return text
    _build()
    return EN_CACHE(text)


# ======================================================================================== Muster mit Namen und Zahlen
_STATE = {"offen": "open", "übersprungen": "skipped", "erledigt": "done", "fertig": "done", "geprüft": "checked",
          "ok": "ok", "aus": "off", "an": "on"}

_rule(r"^Auftrag „(.+)“ wurde bei (\d+) % unterbrochen \(Zeile (\d+), (.*)\)\. Fortsetzen\?$",
      lambda m: f"Job “{m.group(1)}” was interrupted at {m.group(2)} % (line {m.group(3)}, {_tr(m.group(4))}). Resume?")
_rule(r"^Der Auftrag „(.+?)“ wurde bei (\d+) % unterbrochen\. Soll er an der Stelle weiterlaufen\?$",
      r"The job “\1” was interrupted at \2 %. Should it continue from that point?")
_rule(r"^Gerät: (.+)$", r"Device: \1")
_rule(r"^Z: ohne Automatik, Platte (.+) mm$", r"Z: no automation, plate \1 mm")
_rule(r"^Z: (.+), Platte (.+) mm$", lambda m: f"Z: {_tr(m.group(1))}, plate {m.group(2)} mm")
_rule(r"^Gestartet (.+), letzter Stand (.+)$", r"Started \1, last update \2")
_rule(r"^Verbunden mit: (.+?) \((.+)\)\. (\d+) Werte gelesen – weiter mit „Weiter“\.$",
      r"Connected to: \1 (\2). \3 values read – continue with “Next”.")
_rule(r"^Verbunden mit: (.+)$", r"Connected to: \1")
_rule(r"^([·–]) (.+): (offen|übersprungen|erledigt|fertig|geprüft)$",
      lambda m: f"{m.group(1)} {_tr(m.group(2))}: {_STATE[m.group(3)]}")
def _lower_title(t: str) -> str:
    """Kleingeschriebene Seitenüberschrift ("z-achse", "ergebnis übernehmen") auf die Schreibweise der Wörterbücher bringen."""
    for cand in (t, t[:1].upper() + t[1:], "-".join(p[:1].upper() + p[1:] for p in t.split("-")),
                 " ".join(p[:1].upper() + p[1:] for p in t.split(" "))):
        n = _lookup(cand)
        if n is not None:
            return n
    return _tr(t[:1].upper() + t[1:])


_rule(r"^(\d+)/(\d+) · (.+)$", lambda m: f"{m.group(1)}/{m.group(2)} · {_lower_title(m.group(3))}")
_rule(r"^Geräteprofil „(.+?)“: (\d+) × (\d+) mm, Nullpunkt (.+?), Tempo X (\d+) / Y (\d+) mm/min, Z (.+?), "
      r"Scan-Offset (.+)\.$",
      lambda m: (f"Device profile “{m.group(1)}”: {m.group(2)} × {m.group(3)} mm, origin {_tr(m.group(4))}, "
                 f"speed X {m.group(5)} / Y {m.group(6)} mm/min, Z {_tr(m.group(7))}, scan offset {_tr(m.group(8))}."))
_rule(r"^Der gespeicherte Stand gehört zum Gerät „(.+?)“, nicht zu „(.+?)“\. Der Assistent beginnt deshalb neu "
      r"\(die alten Ergebnisse werden nicht übernommen\)\.$",
      r"The saved progress belongs to the device “\1”, not to “\2”. The wizard therefore starts over "
      r"(the old results are not applied).")
_rule(r"^Kein Bild\. (.*) Dann noch einmal „Bild prüfen“\. (.*)$",
      lambda m: "No picture. Check the cable or network, close other programs using the camera, then “Check "
                "picture” again. Wrong camera: “Choose another camera …”. If nothing helps: “Next” – the camera "
                "stays open and can be set up later.")
_rule(r"^Tempo: X (\S+) / Y (\S+) mm/min \(so getestet\)$", r"Speed: X \1 / Y \2 mm/min (as tested)")
_rule(r"^Arbeitsfläche: (\S+) × (\S+) mm( \(kleiner als gemeldet\))?$",
      lambda m: f"Work area: {m.group(1)} × {m.group(2)} mm" + (" (smaller than reported)" if m.group(3) else ""))
_rule(r"^   ([XY])-Achse bei „(.*)“: (\S+) mm verschoben$", lambda m: f"   {m.group(1)} axis at “{_tr(m.group(2))}”: shifted {m.group(3)} mm")
_rule(r"^Du warst zuletzt auf der Seite „(.+?)“\. Zum Weitermachen bitte erst verbinden: Der Stand wird mit dem "
      r"Gerät verglichen\.$",
      lambda m: (f"You were last on the page “{_tr(m.group(1))}”. To continue, please connect first: the saved "
                 f"progress is compared with the device."))
_rule(r"^Homefahrt fährt nach (.+?)\.(.*)$", lambda m: f"Homing goes to {_tr(m.group(1))}.{_tr(m.group(2))}")
_rule(r"^Kurve mit (\d+) Punkten übernommen, Scan-Offset eingeschaltet\.$",
      r"Curve with \1 points applied, scan offset switched on.")
_rule(r"^Übernommen: (\d+) Wert\(e\) ins Geräteprofil „(.+?)“\.?(.*)$",
      lambda m: f"Applied: {m.group(1)} value(s) to the device profile “{m.group(2)}”.{_tr(m.group(3))}")
_rule(r"^Aufnahme (\d+) von (\d+): (.*)$", lambda m: f"Capture {m.group(1)} of {m.group(2)}: {_tr(m.group(3))}")
_rule(r"^Fahrt (\d+) von (\d+): (.*)$", lambda m: f"Move {m.group(1)} of {m.group(2)}: {_tr(m.group(3))}")
_rule(r"^Schritt (\d+) von (\d+): (.*)$", lambda m: f"Step {m.group(1)} of {m.group(2)}: {_tr(m.group(3))}")
_rule(r"^Schritt (\d+): (.*)$", lambda m: f"Step {m.group(1)}: {_tr(m.group(2))}")
_rule(r"^(.+?) \(später\)$", lambda m: f"{_tr(m.group(1))} (later)")
_rule(r"^(\d+) Werte gelesen$", r"\1 values read")
_rule(r"^Kamera „(.+?)“(.*)$", lambda m: f"Camera “{m.group(1)}”{_tr(m.group(2))}")
def _dash(m):
    a, b = _lookup(m.group(1)), _lookup(m.group(2))
    if a is None and b is None:
        return None
    return f"{a or m.group(1)} – {b or m.group(2)}"


_rule(r"^(.+?) – (.+)$", _dash)



EN_DIALOGS.update({
    "Noch keine Werte gelesen. Verbinde zuerst den Laser (Seite „Verbinden“).":
        "No values read yet. Connect the laser first (page “Connect”).",
    "Zurück zu Verbinden":
        "Back to Connect",
    "Damit AxolBeam das Kamerabild genau auf die Arbeitsfläche legen kann, werden die Kameras einmal eingerichtet. Ohne Kamera trägst du nur den Versatz von Hand ein.":
        "So AxolBeam can lay the camera picture exactly onto the work area, the cameras are set up once. Without a camera you only enter the offset by hand.",
    "Die Übersichtskamera schaut von oben auf die ganze Arbeitsfläche, die Kopfkamera sitzt am Laserkopf. Je Kamera gibt es drei kurze Assistenten: Linse (entzerrt das Bild), Ausrichten (passt das Bild mit Passmarken auf die Arbeitsfläche) und Kamerahöhe. Der Laserstrahl bleibt dabei aus.":
        "The overview camera looks down at the whole work area, the head camera sits on the laser head. Each camera has three short assistants: lens (straightens the picture), alignment (fits the picture to the work area using registration marks) and camera height. The laser beam stays off.",
    "Eigener G-Code und Zusatzgeräte":
        "Custom G-code and Extra Devices",
    "Auflösung in Punkten pro Zoll (DPI):":
        "Resolution in dots per inch (DPI):",
    "Es gibt nichts fortzusetzen (oder der Auftrag läuft noch am Pi).":
        "There is nothing to resume (or the job is still running on the Pi).",
    "Homefahrt: Der Kopf fährt an die Endschalter und lernt, wo der Nullpunkt ist.":
        "Home run: the head drives to the end switches and learns where zero is.",
    "Keine Kamera eingerichtet. Klicke auf „Kamera hinzufügen …“ und wähle deine Kamera aus der Liste.":
        "No camera set up. Click “Add camera …” and pick your camera from the list.",
    "Hinweis: Beim Schreiben der Karte fragt Windows einmal nach Administratorrechten. Bitte dann mit Ja bestätigen.":
        "Note: when the card is written, Windows asks once for administrator rights. Please answer Yes.",
    "Noch nicht fertig. Hier steht die Zusammenfassung, sobald der Pi eingerichtet ist: Name, Adresse und wie du ihn verbindest.":
        "Not finished yet. The summary appears here once the Pi is set up: name, address and how to connect to it.",
    "Koppeln verbindet diesen PC einmalig mit deinem AxolBeam-Pi. Der Code ist die Zahl aus 6 Ziffern, die der Pi anzeigt: Auf dem Pi (Bildschirm oder SSH) den Befehl „python -m axolbeam.pi pair“ eingeben, dann steht der Code dort, zum Beispiel 482913. Die Adresse findet „Suchen“ selbst, zum Beispiel axolbeam-pi.local.":
        "Pairing connects this PC once with your AxolBeam Pi. The code is the 6-digit number the Pi shows: on the Pi (screen or SSH) enter the command “python -m axolbeam.pi pair”, the code then appears there, for example 482913. “Search” finds the address by itself, for example axolbeam-pi.local.",
    "Code vom Pi":
        "Code from the Pi",
    "Protokoll eingeschaltet. Es wird hier geschrieben: ":
        "Log switched on. It is written here: ",
    "Pfad aus Schnitt erzeugen: Es gibt nichts auszugeben (keine Form auf einer Ebene mit Ausgabe).":
        "Generate Path from Cut: nothing to output (no shape on a layer with output).",
    "Maske entfernen: kein Bild mit Maske gewählt":
        "Remove Mask: no image with a mask selected",
    "Bild zuschneiden: die Form liegt nicht auf dem Bild.":
        "Crop Image: the shape does not lie on the image.",
    ": ein Bild und eine geschlossene Form wählen":
        ": select one image and one closed shape",
    "Test-Muster: Fokustest":
        "Test patterns: focus test",
    "Test-Muster: Intervalltest":
        "Test patterns: interval test",
    "Test-Muster: Schnittfugentest":
        "Test patterns: kerf test",
    "Rund um den Code mindestens 2 Module (QR: 4) frei lassen (ein Modul ist das kleinste Quadrat oder der schmalste Strich des Codes), sonst liest ihn\nnicht jedes Gerät. Für einen lesbaren Code eine Fill-Ebene nehmen.":
        "Leave at least 2 modules (QR: 4) free around the code (a module is the smallest square or the narrowest bar of the code), otherwise not every device can read it.\nFor a readable code use a fill layer.",
    "1. Setze im Dokument zwei Passmarken (kleine Formen, zum Beispiel Kreuze) und wähle sie nacheinander aus: „Auswahl = Passmarke 1“, „Auswahl = Passmarke 2“.\n2. Fahre den Kopf auf die echte Passmarke 1 am Werkstück, klicke „Set First Target Position“, dann dasselbe mit Passmarke 2. Oder lass die Kopfkamera sie suchen.\n3. „Align Output“ dreht und verschiebt die Ausgabe, bis sie zum Werkstück passt (auf Wunsch auch skaliert).":
        "1. Place two registration marks in the document (small shapes, for example crosses) and select them one after the other: “Selection = registration mark 1”, “Selection = registration mark 2”.\n2. Move the head onto the real registration mark 1 on the workpiece, click “Set First Target Position”, then do the same with registration mark 2. Or let the head camera find them.\n3. “Align Output” rotates and shifts the output until it fits the workpiece (scaled too if you like).",
    "Passmarke 1 im Dokument":
        "Registration mark 1 in the document",
    "Passmarke 2 im Dokument":
        "Registration mark 2 in the document",
    "Passmarke 1 am Werkstück":
        "Registration mark 1 on the workpiece",
    "Passmarke 2 am Werkstück":
        "Registration mark 2 on the workpiece",
    "Auswahl = Passmarke ":
        "Selection = registration mark ",
    "Passmarken mit Kopfkamera suchen":
        "Find registration marks with the head camera",
    "Erst die Passmarke im Dokument markieren.":
        "First select the registration mark in the document.",
    "Keine Kopfposition: erst verbinden und den Kopf auf die Passmarke fahren.":
        "No head position: connect first and move the head onto the registration mark.",
    "Dokument":
        "Document",
    "Werkstück":
        "Workpiece",
    "Ein Gerät ist das Profil für einen Laser: Größe der Arbeitsfläche, Verbindung und die Werte deiner Steuerung. Mit „Laser suchen“ legt AxolBeam es selbst an.":
        "A device is the profile of a laser: size of the work area, connection and the values of your controller. With “Find my laser” AxolBeam creates it by itself.",
    "Höhe berechnen":
        "Calculate height",
    "Keine (Bild unkorrigiert)":
        "None (picture uncorrected)",
    "Rechnet die Höhe der Kamera über dem Bett aus: aus Linse und einer Ausrichtung, oder aus zwei Ausrichtungen. Ausführlich mit Prüfung im Assistenten „Kamerahöhe & Lage“ (Rechtsklick auf die Kamera).":
        "Calculates the height of the camera above the bed: from the lens and one alignment, or from two alignments. In detail and with a check in the assistant “Camera height & pose” (right-click the camera).",
    "Simulator (zum Testen ohne Laser)":
        "Simulator (for testing without a laser)",
    "Nur zum Üben: nichts brennt, nichts fährt": "Only to practise: nothing burns, nothing moves",
    # <<FL-END>>
})


# ======================================================================================== Einhängen
def _is_en() -> bool:
    return getattr(i18n_de, "LANGUAGE", "de") == "en"


_HOOKED = False
_BUSY = False


def _wrap(cls, name: str, kind: str) -> None:
    orig = getattr(cls, name)
    if getattr(orig, "_lw_wrapped", False):
        return

    def wrapper(self, *args, **kw):
        global _BUSY
        if args and isinstance(args[0], str) and args[0] and not _BUSY and _is_en():
            new = en_of(args[0])
            if new != args[0]:
                _BUSY = True
                try:
                    try:
                        self.setProperty("de_orig_" + kind, args[0])
                    except Exception:  # noqa: BLE001
                        pass
                finally:
                    _BUSY = False
                args = (new,) + args[1:]
        return orig(self, *args, **kw)
    wrapper._lw_wrapped = True
    wrapper.__name__ = name
    setattr(cls, name, wrapper)


def _hook_setters() -> None:
    """Texte, die erst zur Laufzeit gesetzt werden (Statuszeilen, Ergebnisse), bei Englisch mitübersetzen."""
    global _HOOKED
    if _HOOKED:
        return
    _HOOKED = True
    for cls, name, kind in ((QLabel, "setText", "text"), (QAbstractButton, "setText", "text"),
                            (QGroupBox, "setTitle", "title"), (QWidget, "setToolTip", "tip"),
                            (QWidget, "setWindowTitle", "wtitle")):
        try:
            _wrap(cls, name, kind)
        except Exception:  # noqa: BLE001 - Übersetzung darf nie den Start verhindern
            pass


def _restore_german(root: QWidget) -> None:
    """Zurück auf Deutsch: zur Laufzeit übersetzte Texte wieder auf den deutschen Originaltext setzen."""
    for w in [root] + root.findChildren(QWidget):
        try:
            for kind, setter, getter, en_prop in (("text", "setText", "text", "en_text"),
                                                  ("title", "setTitle", "title", "en_title"),
                                                  ("tip", "setToolTip", "toolTip", "en_tip"),
                                                  ("wtitle", "setWindowTitle", "windowTitle", "en_title")):
                orig = w.property("de_orig_" + kind)
                if orig is not None and hasattr(w, setter):
                    w.setProperty("de_orig_" + kind, None)
                    if w.property(en_prop) is not None:        # der gemerkte "Originaltext" ist jetzt der deutsche
                        w.setProperty(en_prop, orig)
                    if getattr(w, getter)() != orig:
                        getattr(w, setter)(orig)
            de_text = w.property("de_text")          # German source given by the widget itself
            if de_text and isinstance(w, QAbstractButton) and w.text() != de_text:
                w.setText(de_text)
        except Exception:  # noqa: BLE001
            continue


def _translator_for(code: str) -> None:
    """Qt-Standardknöpfe (OK, Zurück, Schließen ...) folgen der Sprache."""
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        pack = getattr(app, "_lw_i18n", None) if app is not None else None
        if not pack:
            return
        tr = pack[0]
        on = bool(getattr(app, "_lw_qt_de_on", True))
        if code == "en" and on:
            app.removeTranslator(tr)
            app._lw_qt_de_on = False
        elif code == "de" and not on:
            app.installTranslator(tr)
            app._lw_qt_de_on = True
    except Exception:  # noqa: BLE001
        pass


def _set_text(w, setter: str, old: str) -> None:
    new = en_of(old)
    if new != old:
        getattr(w, setter)(new)


def _english_one(w: QWidget) -> None:
    """Ein einzelnes Widget auf Englisch bringen (Text, Auswahlliste, Reiter, Platzhalter, Tooltip)."""
    if isinstance(w, (QAbstractButton, QLabel)) and not (isinstance(w, QLabel) and w.textFormat() == 3):
        t = w.text()
        if t:
            _set_text(w, "setText", t)
    elif isinstance(w, QGroupBox):
        _set_text(w, "setTitle", w.title())
    elif isinstance(w, QComboBox):
        for i in range(w.count()):
            t = w.itemText(i)
            n = en_of(t)
            if n != t:
                w.setItemText(i, n)
    elif isinstance(w, QTabBar):
        for i in range(w.count()):
            t = w.tabText(i)
            n = en_of(t)
            if n != t:
                w.setTabText(i, n)
    elif isinstance(w, QListWidget):
        for i in range(w.count()):
            it = w.item(i)
            n = en_of(it.text())
            if n != it.text():
                it.setText(n)
    elif isinstance(w, QTreeWidget):
        h = w.headerItem()
        for i in range(h.columnCount() if h is not None else 0):
            n = en_of(h.text(i))
            if n != h.text(i):
                h.setText(i, n)
    elif isinstance(w, QTableWidget):
        for i in range(w.columnCount()):
            it = w.horizontalHeaderItem(i)
            if it is not None and it.text():
                n = en_of(it.text())
                if n != it.text():
                    it.setText(n)
    if isinstance(w, QLineEdit) and w.placeholderText():
        n = en_of(w.placeholderText())
        if n != w.placeholderText():
            w.setPlaceholderText(n)
    tt = w.toolTip()
    if tt:
        n = en_of(tt)
        if n != tt:
            w.setToolTip(n)
    if w.isWindow():
        t = w.windowTitle()
        if t:
            n = en_of(t)
            if n != t:
                w.setWindowTitle(n)


def _english_deep(root: QWidget) -> None:
    """Bei Englisch: alles Deutsche in einem Fenster ersetzen, auch Auswahllisten ohne Daten, Listen, Reiter,
    Platzhalter und Tabellenköpfe."""
    for w in [root] + root.findChildren(QWidget):
        try:
            _english_one(w)
        except Exception:  # noqa: BLE001
            continue


_prev_translate_widgets = i18n_de.translate_widgets


def translate_widgets(root: QWidget, code: str) -> None:
    _translator_for(code)
    if code == "de":
        _restore_german(root)
    _prev_translate_widgets(root, code)
    if code == "en":
        _english_deep(root)
    else:                                            # buttons that name their German text themselves
        for w in [root] + root.findChildren(QAbstractButton):
            de_text = w.property("de_text")
            if de_text and isinstance(w, QAbstractButton) and w.text() != de_text:
                w.setText(de_text)


def _relayout(win: QWidget) -> None:
    """Nach dem Übersetzen: Layout neu rechnen und das Fenster nur vergrößern, wenn der Text mehr Platz braucht."""
    lay = win.layout()
    if lay is None:
        return
    lay.invalidate()
    lay.activate()
    need = lay.totalMinimumSize()
    w, h = max(win.width(), need.width()), max(win.height(), need.height())
    if (w, h) != (win.width(), win.height()) and not win.isMaximized():
        win.resize(w, h)


def _event_filter(self, obj, ev):  # noqa: N802 - Qt API
    if ev.type() == QEvent.Show and isinstance(obj, QWidget):
        if obj.property("lw_no_i18n") or (obj.window() is not obj and obj.window().property("lw_no_i18n")):
            return False
        lang = i18n_de.LANGUAGE
        try:
            if obj.isWindow():
                if lang == "de":
                    t = obj.windowTitle()
                    if t and obj.property("en_title") is None:
                        obj.setProperty("en_title", t)
                        obj.setWindowTitle(i18n_de.de(t))
                    i18n_de.translate_widgets(obj, "de")
                elif lang == "en":
                    i18n_de.translate_widgets(obj, "en")
                    _relayout(obj)
            elif lang == "en":              # Seiten, die ein Assistent erst später aufbaut
                _english_one(obj)
        except Exception:  # noqa: BLE001
            pass
    return False


_rule(r"^Kopfkamera ausrichten: (.+)$", r"Align head camera: \1")
_rule(r"^In der Steuerung ist der Werkstück-Nullpunkt verschoben \(G54 um X (\S+), Y (\S+) mm gegenüber dem "
      r"Geräteprofil\)\. So fährt und brennt AxolBeam nicht(?:, weil die Bettgrenzen nicht mehr stimmen)?\. "
      r"Abhilfe: Einrichtungsassistent, Seite Nullpunkt\.$",
      r"The work origin in the controller is shifted (G54 by X \1, Y \2 mm against the device profile). AxolBeam "
      r"does not move or burn like this, because the bed limits are no longer right. Remedy: setup assistant, page "
      r"Origin.")
_rule(r"^Die Steuerung hat ihren Werkstück-Nullpunkt \(G54\) noch nicht gemeldet\. Nicht gefahren\. Bitte kurz warten "
      r"oder neu verbinden\.$",
      r"The controller has not reported its work origin (G54) yet. Not moved. Please wait a moment or reconnect.")
_rule(r"^Position nicht bestätigt\. Bitte zuerst eine Homefahrt durchführen\.$",
      "Position unconfirmed. Home the machine first.")
_rule(r"^Die Steuerung antwortet nicht\. Es startet kein Auftrag\. Prüfe Strom und Verbindung und starte dann noch einmal\.$",
      "The controller does not answer. No job starts. Check power and connection, then start again.")
_rule(r"^Homefahrt-Einstellung unbekannt\. Bitte die Steuerung prüfen\.$",
      "Homing setting unknown. Check the controller.")
_rule(r"^Verbindung zum Pi unterbrochen – Auftrag läuft am Pi weiter \(Zeile (\d+), Stand (.+?)\)\. Stop nur am Gerät \(Taste am Pi oder Not-Aus\)\.$",
      r"Lost connection to the Pi. The job continues on the Pi (line \1 as of \2). Stop it at the machine using the Pi button or emergency stop.")
_rule(r"^Verbindung zum Pi unterbrochen \(seit (.+?)\)\. AxolBeam verbindet neu …$",
      r"Lost connection to the Pi at \1. AxolBeam is reconnecting …")


def _install() -> None:
    i18n_de_extra.en_of = en_of
    i18n_de.en_of = en_of
    i18n_de.translate_widgets = translate_widgets
    i18n_de.DialogTranslator.eventFilter = _event_filter
    _hook_setters()
    _build()




EN_DIALOGS.update({
    "Drei kleine Passmarken ins Material brennen? So kannst du nach einem Abbruch das Werkstück genau wieder "
    "hinlegen und weitermachen.\n\nDie Kreuze liegen 6 mm neben den Teilen. Dort muss noch Material sein.":
        "Burn three small registration marks into the material? Then after an abort you can put the workpiece back "
        "exactly and carry on.\n\nThe crosses lie 6 mm beside the parts. There must still be material there.",
    "Eigene Werte": "Own values",
    "Selbst festlegen (Marke 1, 2, 3 anklicken)": "Set them myself (click mark 1, 2, 3)",
    "Automatisch neben den Teilen": "Automatically beside the parts",
    "Lage der Marken": "Place of the marks", "Anzahl": "Count", "Werte übernehmen von": "Take values from",
    "Leistung": "Power", "Tempo": "Speed",
    "Nach dem Brennen mit der Kamera kontrollieren, ob die Kreuze zu sehen sind":
        "After burning, check with the camera that the crosses can be seen",
    "Erst werden nur die Passmarken gebrannt. Dann schaut die Kopfkamera (sonst die Übersichtskamera) nach. Sind sie "
    "nicht zu erkennen, kannst du sie kräftiger nachbrennen.":
        "First only the registration marks are burnt. Then the head camera (else the overview camera) looks at them. "
        "If they cannot be seen, you can burn them again more strongly.",
    "Die Kamera erkennt die Passmarken nicht sicher.": "The camera does not see the registration marks clearly.",
    "Kräftiger nachbrennen": "Burn again stronger",
    "Erkennbar, ich richte später selbst aus": "Visible, I align it myself later",
    "Kräftiger nachbrennen (anderthalbfache Leistung), oder weitermachen, wenn du sie selbst siehst und später mit dem "
    "Laserpunkt ausrichten willst.":
        "Burn again stronger (one and a half times the power), or carry on if you see them yourself and want to "
        "align with the laser dot later.",
    "Passmarken nicht fertig gebrannt: der Auftrag startet nicht.":
        "Registration marks not finished: the job does not start.",
    "Passmarken: die Kamera kontrolliert die Kreuze …": "Registration marks: the camera checks the crosses …",
    "Passmarken erkannt. Der Auftrag startet.": "Registration marks found. The job starts.",
    "Keine ausgerichtete Kamera.": "No aligned camera.",
    "Nein: du klickst die Stellen neu an.": "No: you click the places again.",
})
_rule(r"^Passmarke (\d+) von (\d+): Klicke auf die Stelle im Material \(Esc bricht ab\)$",
      r"Registration mark \1 of \2: click the spot in the material (Esc cancels)")
_rule(r"^Ebene (\S+): (.+) mm/min$", r"Layer \1: \2 mm/min")
_rule(r"^Material (.+): (.+) mm/min$", r"Material \1: \2 mm/min")
_rule(r"^Im Projekt sind (\d+) Passmarken gespeichert\. Dieselben Stellen wieder nehmen\?(.*)$",
      lambda m: f"{m.group(1)} registration marks are saved in the project. Use the same places again?"
                + m.group(2).replace("Nein: du klickst die Stellen neu an.", "No: you click the places again."))
_rule(r"^Erst nur die (\d+) Passmarken brennen, dann mit der Kamera kontrollieren(.*)$",
      r"First burn only the \1 registration marks, then check them with the camera\2")
_rule(r"^Passmarken kräftiger nachbrennen \((.+) %\)$", r"Burn the registration marks again stronger (\1 %)")


EN_DIALOGS.update({
    "Steuerung meldet Alarm. Erst Home oder $X (Entsperren).":
        "The controller reports an alarm. Run Home or $X (Unlock) first.",
    "Verbindung fehlgeschlagen": "Connection failed",
    "Verbindung": "Connection", "Ausrichtung": "Alignment", "fehlt": "missing",
    "Formen auf einer Bild-Ebene werden wie „Fläche füllen“ gelasert":
        "shapes on an image layer are lasered like \"Fill\"",
    "offene Linien auf einer Bild-Ebene werden nicht ausgegeben": "open lines on an image layer are not output",
})
_rule(r"^(Verbindung|Linsenkalibrierung|Ausrichtung): (.*)$",
      lambda m: {"Verbindung": "Connection", "Linsenkalibrierung": "Lens calibration", "Ausrichtung": "Alignment"}[
          m.group(1)] + ": " + ("missing" if m.group(2) == "fehlt" else en_of(m.group(2))))
_rule(r"^AxolBeam-Pi (\S+) ist nicht gekoppelt\. (.*)$",
      lambda m: f"AxolBeam-Pi {m.group(1)} is not paired. Devices > Pair AxolBeam Pi … and enter the code from the Pi.")
_rule(r"^(\S+) ist nicht gekoppelt\. (.*)$",
      lambda m: f"{m.group(1)} is not paired. Devices > Pair AxolBeam Pi … and enter the code from the Pi.")


EN_DIALOGS.update({
    "X axis (Spalten)": "X axis (columns)", "Y axis (Zeilen)": "Y axis (rows)",
    "Durchgänge": "Passes", "Leistung": "Power", "Material / Stärke": "Material / Thickness", "Tempo": "Speed",
    "Manual (4 nummerierte Passmarken anklicken)": "Manual (click the 4 numbered registration marks)",
    "Muster speichern (PNG)...": "Save pattern (PNG)...",
    "Passmarken ins Dokument": "Registration marks into the document",
    "Schritt": "Step", "Time-lapse: Abstand": "Time-lapse: interval", "Zeitraffer: Abstand": "Time-lapse: interval",
    "Letztes Bild verwerfen": "Discard the last image",
    "Startversatz des Textes entlang des Pfads": "Start offset of the text along the path",
    "Tempo des Kopfes in der Einheit der Geräteeinstellungen (Control Units; intern mm/min, 60 mm/min = 1 mm/s). "
    "Die Obergrenze ist die Maximum speed des Geräts ($110/$111).":
        "Speed of the head in the unit of the device settings (Control Units; internally mm/min, 60 mm/min = 1 mm/s). "
        "The upper limit is the device's maximum speed ($110/$111).",
    "Vorschau des Auftrags (Alt+P)": "Preview the job (Alt+P)",
    "Kamera": "Camera",
})
_rule(r'^z\. B\. (python .*) \(\{in\} = Auswahl als SVG\)$', lambda m: f"e.g. {m.group(1)} ({{in}} = selection as SVG)")
_rule(r"^Aktuell: (\S+) +\(Start (\S+), Ende (\S+), Schritt (\S+)\)$",
      lambda m: f"Current: {m.group(1)}  (start {m.group(2)}, end {m.group(3)}, step {m.group(4)})")
_rule(r"^Linse kalibrieren: (.*)$", lambda m: f"Calibrate Lens: {m.group(1)}")
_rule(r"^Settings: Kamera$", lambda m: "Settings: Camera")


_rule(r"^Seit (\S+) s kam keine Rückmeldung vom Laser\. Zur Sicherheit wurde die Fahrt gestoppt\. (.*) und die "
      r"Position prüfen\.$",
      lambda m: f"No reply from the laser for {m.group(1)} s. The move was stopped for safety. " + (
          "Please check that the Raspberry Pi is running and on the Wi-Fi, then reconnect"
          if "Raspberry" in m.group(2) else "Please check the USB cable and the controller, then reconnect")
      + " and check the position.")




EN_DIALOGS.update({
    # main points and sub-steps
    "Verbindungsart": "Connection type", "Laser verbinden": "Connect laser", "Werte auslesen": "Read values",
    "Fläche & Tempo": "Area & speed", "Kameras einrichten": "Set up cameras", "Kameras": "Cameras",
    "Kopfkamera einmessen": "Calibrate head camera", "Gravur-Feinschliff": "Engraving fine-tuning",
    "Abschluss": "Finish", "Zusammenfassung": "Summary", "Ergebnis": "Result", "Verbinden": "Connect",
    "Z-Achse": "Z axis", "Nullpunkt": "Origin",
    # inline checklist, home bar
    "Vor der ersten Fahrt bitte prüfen und abhaken:": "Before the first move, please check and tick:",
    "✓ Sicherheits-Check erledigt": "✓ Safety check done",
    "Checkliste noch nicht abgehakt": "Checklist not ticked yet",
    "Homefahrt jetzt": "Home now",
    "Der Kopf fährt in die Ecke mit den Endschaltern und weiß danach, wo er steht. Der Laser bleibt aus.":
        "The head drives into the corner with the end switches and then knows where it is. The laser stays off.",
    "Der Laser weiß noch nicht, wo der Kopf steht. Bitte zuerst die Homefahrt.":
        "The laser does not know yet where the head is. Please home first.",
    "Kopf steht in der Nullpunkt-Ecke – bestätigen": "Head is in the origin corner – confirm",
    "Bitte den Kopf von Hand in die Nullpunkt-Ecke schieben (Maschine dabei aus), dann bestätigen.":
        "Please push the head into the origin corner by hand (machine off), then confirm.",
    "Bitte den Kopf von Hand in die Nullpunkt-Ecke schieben.": "Please push the head into the origin corner by hand.",
    "Bitte Maschine ausschalten, den Kopf von Hand an den Nullpunkt schieben, wieder einschalten und dann bestätigen.":
        "Please switch the machine off, push the head to the origin by hand, switch it on again and then confirm.",
    "Bitte zuerst die Homefahrt: Knopf „Homefahrt“ auf dieser Seite. Seit dem Verbinden bzw. seit "
    "dem letzten Reset oder Alarm weiß die Maschine nicht sicher, wo der Kopf steht – auch nicht nach „Entsperren“ ($X).":
        "Please home first: button “Home” on this page. Since connecting, or since the last reset or alarm, the "
        "machine does not know for sure where the head is – not even after “Unlock” ($X).",
    "Homefahrt – der Kopf sucht seine Position neu.": "Homing – the head finds its position again.",
    # speed slider
    "Tempo am Anfang": "Starting speed",
    "langsam – gut zum Testen": "slow – good for testing", "mittel": "medium",
    "sehr schnell – nur wenn nötig": "very fast – only if needed",
    # area & speed page
    "AxolBeam findet jetzt selbst heraus, wie groß die Arbeitsfläche ist und wie schnell der Kopf sicher fahren kann.":
        "AxolBeam now finds out by itself how big the work area is and how fast the head can move safely.",
    "Der Kopf fährt zuerst langsam von innen an die Ränder heran, nie in die Endschalter (2 mm Abstand). Danach fährt "
    "er hin und her, Stufe für Stufe schneller bis zur Höchstgeschwindigkeit der Steuerung. Nach jeder Stufe fährt er "
    "zu einem festen Punkt zurück; mit Kopfkamera prüft AxolBeam dort selbst, ob Schritte verloren gingen. Wenn ja, "
    "fährt er die Homefahrt und testet enger bzw. langsamer noch einmal. Der Laser bleibt die ganze Zeit aus.":
        "First the head slowly moves from the inside towards the edges, never into the end switches (2 mm distance). "
        "Then it moves back and forth, stage by stage faster up to the maximum speed of the controller. After each "
        "stage it returns to a fixed point; with a head camera AxolBeam checks there by itself whether steps were "
        "lost. If so, it homes and tests again narrower or slower. The laser stays off the whole time.",
    "Test starten": "Start test", "Test läuft": "Test running", "Test fertig.": "Test finished.",
    "Test noch einmal starten": "Start the test again", "Test beenden": "End test",
    "Test beendet. Es wurde nichts übernommen.": "Test ended. Nothing was taken over.",
    "Hand an den Not-Aus, Fahrten beobachten.": "Hand on the emergency stop, watch the moves.",
    "Lief alles ruhig? War etwas auffällig?": "Did everything run smoothly? Did you notice anything?",
    "Ja, alles ruhig": "Yes, all smooth", "Nein, war auffällig": "No, something was odd",
    "Vorsichtig weiter testen": "Carry on testing carefully", "Ohne Kamera weiter": "Carry on without camera",
    "Erledigt – weiter": "Done – continue",
    "Erst die Homefahrt (Knopf „Homefahrt jetzt“ oben).": "Home first (button “Home now” above).",
    "Erst den Kopf in die Nullpunkt-Ecke schieben und bestätigen (oben).":
        "First push the head into the origin corner and confirm (above).",
    "Erst die Punkte der Checkliste oben abhaken.": "First tick the points of the checklist above.",
    "Erst den Laser verbinden (Schritt „Laser verbinden“).": "Connect the laser first (step “Connect laser”).",
    "Arbeitsfläche: langsam an die Ränder.": "Work area: slowly towards the edges.",
    "Gestoppt.": "Stopped.",
    "Mit „Vorsichtig weiter testen“ fährt AxolBeam die Homefahrt und testet an dieser Stelle enger bzw. langsamer weiter.":
        "With “Carry on testing carefully” AxolBeam homes and tests on narrower or slower from this point.",
    "Schritte verloren – AxolBeam fährt die Homefahrt und testet vorsichtiger weiter.":
        "Steps lost – AxolBeam homes and carries on testing more carefully.",
    "Kein brauchbares Bild von der Kopfkamera. Ohne Kamera-Prüfung weitermachen? Dann bitte selbst genau hinschauen.":
        "No usable picture from the head camera. Carry on without the camera check? Then please watch closely yourself.",
    "Automatischer Test gestartet": "Automatic test started",
    "Zum Bezugspunkt": "To the reference point", "nicht bereit": "not ready",
    "(kleiner als gemeldet)": "(smaller than reported)", "(vorsichtig)": "(careful)",
    "Für Fortgeschrittene: auch in die Steuerung schreiben": "For experts: also write into the controller",
    "Normalerweise nicht nötig. Vorher siehst du die Liste alt → neu und bestätigst sie; eine Sicherung aller Werte "
    "wird gespeichert.":
        "Normally not needed. First you see the list old → new and confirm it; a backup of all values is saved.",
    "In die Steuerung schreiben …": "Write into the controller …",
    "✓ Nichts zu ändern: Das Geräteprofil hat schon diese Werte.":
        "✓ Nothing to change: the device profile already has these values.",
    "Jetzt ins Geräteprofil übernehmen": "Take over into the device profile now",
    "Eilgang": "Rapid speed", "Beschleunigung X": "Acceleration X", "Beschleunigung Y": "Acceleration Y",
    "Beschleunigung X (Gravur)": "Acceleration X (engraving)", "Beschleunigung Y (Gravur)": "Acceleration Y (engraving)",
    "Arbeitsfläche Breite": "Work area width", "Arbeitsfläche Höhe": "Work area height",
    "Höchstgeschwindigkeit X": "Maximum speed X", "Höchstgeschwindigkeit Y": "Maximum speed Y",
    "Nullpunkt (Ecke)": "Origin (corner)", "Z-Achse eingeschaltet": "Z axis switched on",
    # values page
    "Werte lesen": "Read values",
    "AxolBeam liest die Einstellungen der Steuerung. Dabei bewegt sich nichts.":
        "AxolBeam reads the settings of the controller. Nothing moves.",
    "„Wichtige Werte“ zeigt die Werte, die für die Einrichtung zählen, mit einer kurzen Erklärung. „Alle Rohwerte“ "
    "zeigt die komplette Liste ($$) der Steuerung.":
        "“Important values” shows the values that matter for the setup, with a short explanation. “All raw values” "
        "shows the complete list ($$) of the controller.",
    "Wichtige Werte zeigen": "Show important values", "Alle Rohwerte zeigen": "Show all raw values",
    "Wert": "Value", "Gelesen": "Read", "Bedeutung": "Meaning", "Name": "Name",
    "Noch keine Werte gelesen. Verbinde zuerst den Laser (Schritt „Laser verbinden“).":
        "No values read yet. Connect the laser first (step “Connect laser”).",
    "Willkommen! Wir richten deinen Laser in ein paar kurzen Schritten ein. Der Laserstrahl bleibt dabei aus, und der "
    "rote STOP hält den Kopf jederzeit an.":
        "Welcome! We set up your laser in a few short steps. The laser beam stays off, and the red STOP halts the "
        "head at any time.",
    "Mehr Infos ein-/ausblenden": "Show/hide more info",
    # origin page
    "Wo ist der Nullpunkt? Bei der Homefahrt fährt der Kopf in eine Ecke. Klicke im Bild die passende Ecke an.":
        "Where is the origin? When homing, the head drives into a corner. Click the matching corner in the picture.",
    "Mehr zum Nullpunkt und zu „Start From“": "More about the origin and “Start From”",
    "Im Bild: Haus = Ecke der Homefahrt, weißer Kreis „0“ = Nullpunkt mit +X und +Y (gestrichelt, solange er nur aus "
    "dem Geräteprofil stammt), roter Punkt = Kopf, Pfeile = gefahrene Richtungen.":
        "In the picture: house = homing corner, white circle “0” = origin with +X and +Y (dashed while it only comes "
        "from the device profile), red dot = head, arrows = directions moved.",
    "Ecke ohne Fahrt angeben": "Give the corner without moving", "Test neu beginnen": "Start the test again",
    "↑ nach hinten": "↑ to the back", "← nach links": "← to the left", "nach rechts →": "to the right →",
    "↓ nach vorne": "↓ to the front",
    "Der Kopf fährt langsam zum Nullpunkt der Maschine (X 0 / Y 0), dann ein Stück in +X und ein Stück in +Y. Du "
    "sagst nach jeder Fahrt, was du gesehen hast.":
        "The head moves slowly to the machine origin (X 0 / Y 0), then a bit in +X and a bit in +Y. After each move "
        "you say what you saw.",
    "vorne": "front", "hinten": "back", "links": "left", "rechts": "right", "laut Profil": "per profile",
    "vorne (hier stehst du)": "front (you stand here)", "Homefahrt": "Homing",
    # Z page
    "Ja, motorische Z-Achse": "Yes, motorized Z axis",
    # cameras, guided
    "Wir richten deine Kameras nacheinander ein: erst auswählen, dann je Kamera verbinden, Bild prüfen und einmessen.":
        "We set up your cameras one after the other: first choose, then for each camera connect, check the picture "
        "and calibrate.",
    "Die Übersichtskamera hängt fest über dem Bett und zeigt die ganze Fläche. Die Kopfkamera sitzt am Laserkopf und "
    "fährt mit. Ohne Kamera trägst du nur den Versatz von Hand ein. Der Laserstrahl bleibt bei allen Schritten aus.":
        "The overview camera hangs fixed above the bed and shows the whole area. The head camera sits on the laser "
        "head and moves with it. Without a camera you only enter the offset by hand. The laser beam stays off in all "
        "steps.",
    "Welche Kameras hast du?": "Which cameras do you have?",
    "Übersichtskamera (fest über dem Bett)": "Overview camera (fixed above the bed)",
    "Kopfkamera (fährt mit dem Kopf)": "Head camera (moves with the head)",
    "Keine Kamera": "No camera", "Kameras wählen": "Choose cameras", "Versatz von Hand": "Offset by hand",
    "Zeiger (freiwillig)": "Pointer (optional)",
    "‹ Vorheriger Kamera-Schritt": "‹ Previous camera step", "Nächster Kamera-Schritt ›": "Next camera step ›",
    "Kamera anstecken, dann „Bild prüfen“. Siehst du das Bett scharf und ganz?":
        "Plug in the camera, then “Check picture”. Do you see the bed sharp and complete?",
    "Bild prüfen": "Check picture",
    "Kein Bild. Ist die Kamera angesteckt und in den Kamera-Einstellungen richtig gewählt?":
        "No picture. Is the camera plugged in and chosen correctly in the camera settings?",
    "✓ Bild da. Ist es scharf und siehst du das Bett? Dann weiter.":
        "✓ Picture there. Is it sharp and do you see the bed? Then continue.",
    "Der Reihe nach: erst die Linse, dann ausrichten, dann die Höhe.":
        "In order: first the lens, then align, then the height.",
    "Der Reihe nach: erst die Linse, dann einmessen. Beim Einmessen brennt der Laser zwei kleine Passmarken.":
        "In order: first the lens, then calibrate. While calibrating the laser burns two small registration marks.",
    "1. Linse kalibrieren": "1. Calibrate lens", "2. Ausrichten": "2. Align", "2. Kopfkamera einmessen":
        "2. Calibrate head camera", "3. Kamerahöhe & Lage": "3. Camera height & pose",
    "Übersichtskamera": "Overview camera", "Kopfkamera": "Head camera",
    "Keine Kamera eingerichtet: Versatz Kamera ↔ Laserpunkt von Hand eintragen.":
        "No camera set up: enter the offset camera ↔ laser dot by hand.",
    "Kamera ↔ Laserpunkt X": "Camera ↔ laser dot X", "Kamera ↔ Laserpunkt Y": "Camera ↔ laser dot Y",
    "Stimmt das? Dann klicke diese Ecke im Bild an, sonst die richtige.":
        "Is that right? Then click this corner in the picture, otherwise the right one.",
    "Laser-Modus": "Laser mode", "Beschleunigung": "Acceleration", "an": "on", "aus": "off",
    "S max ($30) ist ungültig.": "S max ($30) is invalid.",
    "Kamera-Messung": "Camera measurement",
})
_rule(r"^Volle Laserleistung entspricht S(\S+) \(\$30\)\. AxolBeam rechnet Prozent damit um\.$",
      r"Full laser power equals S\1 ($30). AxolBeam converts percent with it.")
_rule(r"^(\d+)/(\d+) · (.+)$", lambda m: f"{m.group(1)}/{m.group(2)} · {_tr(m.group(3))}")
_rule(r"^Kamera-Schritt (\d+) von (\d+): (.*)$", lambda m: f"Camera step {m.group(1)} of {m.group(2)}: {_tr(m.group(3))}")
_rule(r"^✓ Werte ausgelesen \((\d+) Werte\)\.$", r"✓ Values read (\1 values).")
_rule(r"^Arbeitsfläche: (\S+) × (\S+) mm( \(kleiner als gemeldet\))?$",
      lambda m: f"Work area: {m.group(1)} × {m.group(2)} mm" + (" (smaller than reported)" if m.group(3) else ""))
_rule(r"^Sicheres Tempo: X (\S+) / Y (\S+) mm/min$", r"Safe speed: X \1 / Y \2 mm/min")
_rule(r"^([XY]): sicher bis (\S+) mm/min, Vorschlag (\S+) mm/min \((\S+) % Reserve\)\.$",
      r"\1: safe up to \2 mm/min, proposal \3 mm/min (\4 % reserve).")
_rule(r"^Tempo-Stufe: (\S+) mm/min, ([XY])-Achse\.$", r"Speed stage: \1 mm/min, \2 axis.")
_rule(r"^Zurück zum Prüfpunkt \(([XY])-Achse\)\.$", r"Back to the check point (\1 axis).")
_rule(r"^([XY])-Achse verliert schon bei (\S+) mm/min Schritte: bitte Riemen, Mechanik und \$100/\$101 prüfen\.$",
      r"\1 axis already loses steps at \2 mm/min: please check belts, mechanics and $100/$101.")
_rule(r"^([XY])-Achse: Tempotest nicht möglich \((.*)\)\.$", lambda m: f"{m.group(1)} axis: speed test not possible ({_tr(m.group(2))}).")
_rule(r"^Höchstgeschwindigkeit (\S+) mm/min ist ungültig$", r"Maximum speed \1 mm/min is invalid")
_rule(r"^Test nicht möglich: (.*)$", lambda m: f"Test not possible: {_tr(m.group(1))}")
_rule(r"^Test angehalten: (.*)$", lambda m: f"Test paused: {_tr(m.group(1))}")
_rule(r"^Kopfkamera: Versatz (\S+) / (\S+) mm$", r"Head camera: shift \1 / \2 mm")
_rule(r"^Mit diesem Tempo tastet sich der Kopf an die Ränder heran \(höchstens (\S+) mm/min\)\. Langsam ist sicher\.$",
      r"At this speed the head feels its way to the edges (at most \1 mm/min). Slow is safe.")
_rule(r"^Noch keine (Übersichtskamera|Kopfkamera) eingerichtet\. Steck sie an und füge sie hinzu\.$",
      lambda m: f"No {_tr(m.group(1)).lower()} set up yet. Plug it in and add it.")
_rule(r"^(Übersichtskamera|Kopfkamera) hinzufügen$", lambda m: f"Add {_tr(m.group(1)).lower()}")
_rule(r"^(.+): verbinden und Bild prüfen$", lambda m: f"{_tr(m.group(1))}: connect and check the picture")
_rule(r"^(.+): einmessen$", lambda m: f"{_tr(m.group(1))}: calibrate")
_rule(r"^(.+) \((Übersichtskamera|Kopfkamera|Kamera)\)$", lambda m: f"{m.group(1)} ({_tr(m.group(2)).lower()})")
_rule(r"^Nullpunkt: (.+)\. Ecke und Richtungen passen zusammen\. Er wird mit den Testergebnissen ins Geräteprofil "
      r"übernommen\.$",
      lambda m: f"Origin: {_tr(m.group(1))}. Corner and directions fit together. It is taken into the device profile "
                f"with the test results.")
_rule(r"^Noch nicht im Geräteprofil: (.+)$",
      lambda m: "Not yet in the device profile: " + ", ".join(_tr(x.strip()) for x in m.group(1).rstrip(".").split(","))
                + ("." if m.group(1).endswith(".") else ""))
_rule(r"^✓ Ins Geräteprofil „(.+?)“ übernommen:$", r"✓ Taken into the device profile “\1”:")
_rule(r"^(.+): (\S+ ?(?:mm|mm/min|mm/s²)?) → (\S+ ?(?:mm|mm/min|mm/s²)?)$",
      lambda m: (f"{_lookup(m.group(1))}: {m.group(2)} → {m.group(3)}" if _lookup(m.group(1)) else None))
_rule(r"^([✓·]) (.+): (offen|übersprungen|erledigt|fertig|geprüft)$",
      lambda m: f"{m.group(1)} {_tr(m.group(2))}: {_STATE[m.group(3)]}")
_rule(r"^Ja, (vorne|hinten) (links|rechts)$",
      lambda m: f"Yes, {_tr(m.group(1))} {_tr(m.group(2))}")



EN_DIALOGS.update({
    "Passwort zeigen / verbergen": "Show / hide password",
    "WLANs in der Nähe – eins auswählen trägt den Namen ein.": "Wi-Fi networks nearby – picking one fills in the name.",
    "nur nötig, wenn oben ein WLAN steht": "only needed if a Wi-Fi is entered above",
    "WLANs in der Nähe …": "Wi-Fi networks nearby …", "Kein WLAN gefunden": "No Wi-Fi found",
    "Die Windows-Frage nach Adminrechten wurde abgelehnt oder geschlossen. Die Karte ist unverändert. Zum Schreiben "
    "nochmal auf „Karte schreiben“ und die Frage mit Ja beantworten.":
        "The Windows question for admin rights was declined or closed. The card is unchanged. To write it, click "
        "“Write card” again and answer the question with Yes.",
    "Warte auf die Freigabe von Windows (Adminrechte). Bitte die Windows-Frage mit Ja beantworten – sie blinkt evtl. "
    "unten in der Taskleiste.":
        "Waiting for Windows to allow it (admin rights). Please answer the Windows question with Yes – it may be "
        "blinking in the taskbar.",
    "Freigabe erteilt. Der Schreib-Helfer startet …": "Allowed. The writing helper is starting …",
    "Der Schreib-Helfer meldet sich noch nicht. Läuft er? Sonst „Abbrechen“ und nochmal „Karte schreiben“.":
        "The writing helper has not reported yet. Is it running? Otherwise “Cancel” and “Write card” again.",
    "Das Image ist schon geladen – Schreiben geht auch ohne Internet.":
        "The image is already downloaded – writing works without internet too.",
    "Das Image ist aber noch nicht geladen. Dafür braucht es einmal Internet.":
        "But the image is not downloaded yet. That needs internet once.",
})
_rule(r"^Kein Internet: AxolBeam nimmt die gespeicherte Liste vom (\S+)\.(.*)$",
      lambda m: f"No internet: AxolBeam uses the saved list from {m.group(1)}." + (" " + _tr(m.group(2).strip())
                                                                                     if m.group(2).strip() else ""))
_rule(r"^Die Karte hat nur (.+)\. Das kann knapp werden – empfohlen sind 16 GB oder mehr\.$",
      r"The card has only \1. That may be tight – 16 GB or more is recommended.")
_rule(r"^Im Netz gibt es schon einen „(.+?)“ \((.*?)\)\. Gib dem neuen Pi einen anderen Namen, z\. B\. (\S+)\.$",
      r"There is already a “\1” on the network (\2). Give the new Pi another name, e.g. \3.")

_rule(r"^Laut Einstellungen \(\$23\) fährt der Kopf wohl nach (.+?)\. Stimmt das\? Dann klicke diese Ecke im Bild an, "
      r"sonst die richtige\.$",
      lambda m: f"According to the settings ($23) the head probably moves to {_tr(m.group(1))}. Is that right? Then "
                f"click this corner in the picture, otherwise the right one.")

_rule(r"^(.*?)(Übersichtskamera|Kopfkamera|Übersicht|Kopf)?(\)?(?: \d+)?): Bild prüfen$",
      lambda m: f"{m.group(1)}{_tr(m.group(2) or '')}{m.group(3)}: check picture")
_rule(r"^(.+): Einrichten$", lambda m: f"{m.group(1)}: set up")



EN_DIALOGS.update({
    "Homefahrt": "Home",
    "Wo ist der Nullpunkt? Drücke „Homefahrt“: Der Kopf fährt in seine Ecke. Dann klicke diese Ecke im Bild an.":
        "Where is the origin? Press “Home”: the head moves into its corner. Then click this corner in the picture.",
    "Im Bild: Haus = Ecke der Homefahrt, weißer Kreis „0“ = Nullpunkt mit +X und +Y (gestrichelt, solange er nur aus "
    "dem Geräteprofil stammt).":
        "In the picture: house = homing corner, white circle “0” = origin with +X and +Y (dashed while it only comes "
        "from the device profile).",
    "Drücke „Homefahrt“. Der Kopf fährt in die Ecke mit den Endschaltern. Der Laser bleibt aus.":
        "Press “Home”. The head moves into the corner with the end switches. The laser stays off.",
    "Dein Gerät hat keine Homefahrt: Maschine ausschalten, den Kopf von Hand in die Nullpunkt-Ecke schieben, wieder "
    "einschalten, dann bestätigen.":
        "Your machine has no homing: switch it off, push the head into the origin corner by hand, switch it on "
        "again, then confirm.",
    "Homefahrt läuft … (STOP hält sie an)": "Homing … (STOP stops it)",
    "Homefahrt abgebrochen.": "Homing stopped.",
    "In welcher Ecke steht der Kopf jetzt? Klicke sie im Bild an.":
        "Which corner is the head in now? Click it in the picture.",
    "Ecke neu bestimmen": "Set the corner again",
    "Ablauf: Homefahrt, dann tastet sich der Kopf langsam an die Endschalter und merkt sich, wo sie auslösen. Danach "
    "fährt er langsam alle Ecken ab (bis 1 mm vor den gemeldeten Rand), dann in drei Stufen schneller: langsam, "
    "mittel, schnell bis zur Höchstgeschwindigkeit der Steuerung. Nach jeder Runde misst er am Endschalter, ob "
    "Schritte verloren gingen; wenn ja, testet er enger bzw. langsamer. Der Laser bleibt die ganze Zeit aus. Am Ende "
    "kommt nur eine Frage.":
        "How it works: homing, then the head slowly feels for the end switches and remembers where they trip. Then "
        "it slowly drives to all corners (up to 1 mm before the reported edge), then faster in three stages: slow, "
        "medium, fast up to the controller's maximum speed. After each round it measures at the end switch whether "
        "steps were lost; if so, it tests narrower or slower. The laser stays off the whole time. At the end there "
        "is just one question.",
    "Der Test läuft ganz allein: Homefahrt, Messung am Endschalter, erst langsam in alle Ecken, dann Stufe für Stufe "
    "schneller. Das Klicken am Endschalter und kurze Alarme gehören dazu. Hand an den Not-Aus; stößt der Kopf an, "
    "drücke STOP.":
        "The test runs all by itself: homing, measuring at the end switch, first slowly into all corners, then "
        "faster stage by stage. The clicking at the end switch and short alarms are part of it. Hand on the "
        "emergency stop; if the head bumps, press STOP.",
    "Zum Messpunkt am Endschalter": "To the measuring point at the end switch",
    "Homefahrt nach der Messung": "Homing after the measurement",
    "Homefahrt nach STOP": "Homing after STOP",
    "Arbeitsfläche langsam (alle Ecken)": "Work area slowly (all corners)",
    "Schrittverluste: am Endschalter gemessen.": "Lost steps: measured at the end switch.",
    "Schrittverluste: nicht gemessen – nur dein Eindruck zählt.": "Lost steps: not measured – only your impression counts.",
    "Alarm am Endschalter: Schritte verloren. AxolBeam fährt die Homefahrt und testet enger bzw. langsamer weiter.":
        "Alarm at the end switch: steps lost. AxolBeam homes and carries on testing narrower or slower.",
    "Messung am Endschalter abgebrochen (STOP).": "Measurement at the end switch stopped (STOP).",
    "Ab hier ohne Messung: bitte selbst auf Anstoßen, Rattern und Knacken achten.":
        "From here on without measuring: please watch for bumping, rattling and cracking yourself.",
    "Stimmt die Ecke, ist alles gut.": "If the corner is right, all is well.",
    "Gespeichert.": "Saved.",
    "Kopf von Hand zurück": "Head back by hand",
})
_rule(r"^Messung: der Kopf tastet sich langsam an den ([XY])-Endschalter \(das Klicken und der Alarm gehören dazu\)\.$",
      r"Measuring: the head slowly feels for the \1 end switch (the clicking and the alarm are part of it).")
_rule(r"^([XY])-Endschalter langsam antasten \(Messung\)$", r"Slowly approach the \1 limit switch (measurement)")
_rule(r"^Tempo (langsam|mittel|schnell|Stufe \d+): X (\S+) / Y (\S+) mm/min$",
      lambda m: f"Speed {_SPEED_EN.get(m.group(1), m.group(1).replace('Stufe', 'stage'))}: X {m.group(2)} / "
                f"Y {m.group(3)} mm/min")
_rule(r"^Nachprüfung ([XY]): (\S+) mm/min$", r"Re-check \1: \2 mm/min")
_rule(r"^([XY]) bis (\S+) mm$", r"\1 up to \2 mm")
_rule(r"^Nullpunkt: (.+?)\. Gespeichert\.$", lambda m: f"Origin: {_tr(m.group(1))}. Saved.")
_rule(r"^Hinweis: Laut \$23 wäre eher (.+?) zu erwarten\. Stimmt die Ecke, ist alles gut\.$",
      lambda m: f"Note: according to $23, {_tr(m.group(1))} would be expected. If the corner is right, all is well.")
_rule(r"^Schrittverluste mit dem Endschalter gemessen \(Bezug X (\S+) / Y (\S+) mm, Grenze (\S+) mm\)\.$",
      r"Lost steps measured with the end switch (reference X \1 / Y \2 mm, limit \3 mm).")
_rule(r"^Bei (\S+) mm/min hat die ([XY])-Achse Schritte verloren\.$", r"At \1 mm/min the \2 axis lost steps.")
_rule(r"^([XY]): sauber bis (\S+) mm, Schritte verloren ab (\S+) mm\. Nutzbar: (\S+) mm \((\S+) mm Reserve\)\.$",
      r"\1: clean up to \2 mm, steps lost from \3 mm. Usable: \4 mm (\5 mm reserve).")
_rule(r"^Die ([XY])-Achse verliert schon bis (\S+) mm Schritte\. Bitte Mechanik, Riemen und \$100/\$101 \(Schritte pro "
      r"mm\) prüfen\. Nichts übernommen\.$",
      r"The \1 axis already loses steps up to \2 mm. Please check mechanics, belts and $100/$101 (steps per mm). "
      r"Nothing taken over.")
_rule(r"^Endschalter ([XY]) nicht gefunden \(bis ([XY])-(\S+) mm kein Alarm und kein Signal; Hard Limits \$21 aus\?\)\.(.*)$",
      lambda m: f"End switch {m.group(1)} not found (no alarm and no signal down to {m.group(2)}-{m.group(3)} mm; "
                f"hard limits $21 off?)." + (" " + _tr(m.group(4).strip()) if m.group(4).strip() else ""))
_rule(r"^Endschalter ([XY]) löst bei (\S+) mm aus – unplausibel \(erwartet etwa -1 bis -(\S+)\)\.(.*)$",
      lambda m: f"End switch {m.group(1)} trips at {m.group(2)} mm – implausible (expected about -1 to "
                f"-{m.group(3)})." + (" " + _tr(m.group(4).strip()) if m.group(4).strip() else ""))
_rule(r"^(.+): Endschalter ([XY]) nicht erreicht – Schritte verloren\.$",
      lambda m: f"{_tr(m.group(1))}: end switch {m.group(2)} not reached – steps lost.")
_rule(r"^Endschalter ([XY]) (ausgelöst bei|meldet Pn bei) (\S+)$", r"End switch \1 tripped at \3")
_rule(r"^Endschalter ([XY]) nicht ausgelöst$", r"End switch \1 did not trip")
_rule(r"^Messfahrt zum Endschalter nicht möglich \((.*)\)\.( Soft-Limits \(\$20\) aus\?)?(.*)$",
      lambda m: f"Measuring move to the end switch not possible ({m.group(1)})." +
                (" Soft limits ($20) off?" if m.group(2) else "") + (" " + _tr(m.group(3).strip()) if m.group(3).strip() else ""))
_rule(r"^Messfahrt nicht möglich: (.*)$", lambda m: f"Measuring move not possible: {m.group(1)}")
_rule(r"^Die Steuerung meldet (ALARM:\d+) \((.*)\)\.$", lambda m: f"The controller reports {m.group(1)} ({_tr(m.group(2))}).")

_SPEED_EN = {"langsam": "slow", "mittel": "medium", "schnell": "fast"}

EN_DIALOGS.update({
    "AxolBeam prüft den Verfahrweg und die Geschwindigkeit jeder Achse.":
        "AxolBeam checks the travel and speed of each axis.",
    "Nach der Homefahrt misst AxolBeam die Schaltpunkte. X und Y fahren getrennt, zuerst langsam, "
    "dann in Stufen. Nach jeder Fahrt wird dieselbe Achse geprüft. Ohne vollständige Messung "
    "gibt es keine Empfehlung. Der Laser bleibt aus.":
        "After homing, AxolBeam measures both limit switches. Each axis moves separately, slowly at first, "
        "then faster in stages. Each run is checked before homing again. A recommendation requires a "
        "complete measurement. The beam stays off.",
    "Der Test läuft ganz allein. Bleib an der Maschine und halte den Not-Aus bereit. "
    "Bei ungewöhnlichen Geräuschen sofort stoppen.":
        "The test runs automatically. Stay at the machine with the emergency stop within reach. "
        "Stop immediately if you hear unusual noises.",
    "Für die automatische Messung ist eine Homefahrt erforderlich.": "Automatic measurement requires homing.",
    "Messung unvollständig. Keine Übernahme.": "Incomplete measurement. No values applied.",
    "Arbeitsfläche langsam (beide Achsen)": "Slow travel check (both axes)",
    "Schrittverluste: nicht gemessen. Keine Empfehlung.": "Lost steps were not measured. No recommendation.",
    "Maschinenposition fehlt. Bitte Verbindung und Homefahrt prüfen.": "Position unknown. Check connection and homing.",
    "Maschinenposition fehlt oder die Maschine ist nicht bereit.": "Position unknown or machine not ready.",
    "Der letzte STOPP ist vom Pi noch nicht bestätigt.": "The Pi has not confirmed the last STOP yet.",
    "Stillstand nicht bestätigt. Bitte Maschine prüfen.": "Stop not confirmed. Check the machine.",
    "Unerwartetes Schaltersignal. Bitte Maschine prüfen.": "Unexpected switch signal. Check the machine.",
    "Keine bestätigten Messwerte. Bitte Maschine prüfen.": "No verified measurements. Check the machine.",
    "Bitte die Verfahrgrenzen prüfen.": "Check the travel limits.",
    "Position nicht bestätigt. Vor dem Auftrag ist eine Homefahrt erforderlich.":
        "Position unverified. Home the machine before starting a job.",
    "SVG: Maskierte oder beschnittene Objekte wurden ausgelassen. Bitte vor dem Import in Pfade umwandeln.":
        "SVG: Masked or clipped objects were skipped. Convert them to paths before importing.",
    "SVG enthält CSS-Sichtbarkeitsregeln. Bitte sichtbare Konturen als Pfade exportieren.":
        "SVG contains CSS visibility rules. Export visible outlines as paths.",
    "Direktsteuerung vorgesehen. Der Assistent benötigt positive Maschinenkoordinaten. "
    "Modell und Firmware vor der ersten Fahrt prüfen.":
        "Direct control available. Setup requires positive machine coordinates. "
        "Check the model and firmware before moving.",
    "Nur Dateiausgabe. Dieses Profil unterstützt keine direkte Maschinensteuerung.":
        "File output only. This profile does not support direct machine control.",
    "linke Hälfte": "Left half", "rechte Hälfte": "Right half", "vordere Hälfte": "Front half", "hintere Hälfte": "Back half",
    "Bei zwei Übersichtskameras bekommt jede ihre Bett-Hälfte; das Overlay setzt beide zusammen.":
        "Each overview camera covers half of the bed. The overlay combines both views.",
    "Passmarken brennen, Laser positionieren und Foto aufnehmen. Falls die Erkennung fehlschlägt, erst A und dann B anklicken.":
        "Burn the marks, position the laser and take a photo. If detection fails, click A and then B.",
    "Per USB hängt der Laser mit einem Kabel direkt am PC. Per WLAN hängt am Laser ein kleiner "
    "Zusatzrechner (Raspberry Pi), und der PC spricht über das Netzwerk mit ihm. Der Pi lässt sich "
    "auch später nachrüsten.":
        "USB connects the laser directly to your PC. For Wi-Fi, connect the laser to a Raspberry Pi on your "
        "network. You can add the Pi later.",
    "Maschinen-Nullpunkt: Hier ist für die Steuerung X 0 / Y 0. Meist ist das die Ecke, "
    "in die der Kopf bei der Homefahrt fährt.":
        "Machine origin: X 0 / Y 0 on the controller. This is usually the corner the head moves to when homing.",
    "Nullpunkt im AxolBeam-Bild: Die Bildecke, die zu X 0 / Y 0 der Maschine passt "
    "(Geräteeinstellung „Origin“). Stimmt sie nicht, erscheint die Arbeit gespiegelt.":
        "Workspace origin: the corner that matches X 0 / Y 0 on the machine. Selecting the wrong corner "
        "in Device Settings can mirror your design.",
    "Der Reihe nach: erst die Linse, dann ausrichten, dann die Höhe.":
        "Calibrate the lens, align the camera, then set the height.",
    "Der Reihe nach: erst die Linse, dann einmessen. Beim Einmessen brennt der Laser zwei kleine Passmarken.":
        "Calibrate the lens first. During camera alignment the laser burns two small registration marks.",
    "Kamera anstecken, dann „Bild prüfen“. Siehst du das Bett scharf und ganz?":
        "Connect the camera and select “Check image”. Is the entire bed visible and in focus?",
    "Name deines WLANs": "Wi-Fi network name",
    "WLANs in der Nähe …": "Nearby Wi-Fi networks …", "Kein WLAN gefunden": "No Wi-Fi networks found",
    "Ohne Linsenkorrektur weiter (Precalibrated)": "Continue without lens correction (precalibrated)",
    "Mausrad: zoomen · rechte Maustaste ziehen: verschieben · linke Maustaste ziehen: Rahmen":
        "Scroll to zoom · Right-drag to pan · Left-drag to draw a frame",
    "Steuerung": "Controller", "Weitermachen": "Continue",
    "Die Steuerung meldet keinen Z-Verfahrweg ($132).": "The controller reports no Z travel ($132).",
    "Leistung Testmuster": "Test pattern power", "Testmuster ansehen": "Preview test pattern",
    "Testmuster brennen …": "Burn test pattern …",
    "Karte": "SD card", "2. Karte": "2. SD card", "Einschalten": "Power on", "5. Einschalten": "5. Power on",
    "Liste neu laden": "Refresh list", "Neu suchen": "Scan again", "Modell": "Model",
    "Benutzer": "Username", "Name des Pi": "Pi hostname", "Land": "Country",
    "Passwort (freiwillig)": "Password (optional)", "WLAN": "Wi-Fi", "WLAN-Passwort": "Wi-Fi password",
    "WLAN-Passwort: 8 bis 63 Zeichen": "Wi-Fi password: 8 to 63 characters",
    "Karte schreiben": "Write SD card", "Pi einrichten": "Set up Pi",
    "Standard (normales Objektiv)": "Standard lens", "Fisheye (sehr weit)": "Fisheye lens",
    "Vorschau entzerrt": "Corrected preview", "Bilder laden...": "Load images…",
    "Automatisch aufnehmen": "Auto capture", "Neu berechnen": "Recalculate",
    "Foto laden…": "Load photo…", "Foto laden...": "Load photo…", "Foto (Hauptkamera)": "Main camera photo",
    "Ganzes Bett": "Full bed", "Bereich": "Area", "Marke fehlt": "Missing mark",
    "Marken suchen": "Find marks", "Start (brennen)": "Start burn",
    "Automatic (8 Marken, AxolBeam findet sie)": "Automatic (detect 8 marks)",
    "Die vorhandenen Ausrichtungen (gebrannte Passmarken) lagen:": "Where were the original registration marks burned?",
    "3. Foto aufnehmen": "3. Take a photo", "Kopfposition beim Foto  X / Y": "Head position in photo  X / Y",
    "Passmarke A  X / Y": "Registration mark A  X / Y",
    "Seriell / USB": "Serial / USB", "Netzwerk (TCP/Telnet)": "Network (TCP/Telnet)",
    "Netzwerk (AxolBeam-Pi)": "Network (AxolBeam Pi)", "Adresse / Port": "Address / port",
    "Homefahrt beim Verbinden": "Home on connection", "GRBL-M3 (ohne M4)": "GRBL-M3 (no M4)",
    "Suchen / Koppeln …": "Find / pair …",
    "Arbeitsfläche, S max, Geschwindigkeiten und Beschleunigungen wurden aus der Steuerung gelesen ($$). Bitte prüfen.":
        "Check the work area, maximum power (S), speeds and acceleration read from the controller ($$).",
    "Zielposition nicht bestätigt. Bitte Maschine prüfen.": "Target position unconfirmed. Check the machine.",
    "Schaltersignal bereits vor der Messfahrt aktiv. Bitte Maschine prüfen.":
        "Switch already active before measurement. Check the machine.",
    "SVG: Maskierte oder beschnittene Objekte wurden ausgelassen. Bitte vor dem Import in Pfade umwandeln.":
        "SVG: Masked or clipped objects were skipped. Convert them to paths before importing.",
    "SVG enthält CSS-Sichtbarkeitsregeln. Bitte sichtbare Konturen als Pfade exportieren.":
        "SVG contains CSS visibility rules. Export visible outlines as paths.",
    "Messwert": "Measured", "Schema": "Diagram", "Soll": "Target", "Geprüft": "Verified",
    "Unbestätigt": "Unverified", "Keine Messung": "No measurement",
})


EN_DIALOGS.update({
    "Linse kalibrieren …": "Calibrate lens …", "Ausrichten …": "Align …",
    "Kamerahöhe und Lage …": "Camera height and position …", "Linse kalibrieren": "Calibrate lens",
    "Ausrichten": "Align", "Kamerahöhe": "Camera height", "Übersicht": "Overview", "Kopf": "Head",
    "Die Linse wird einmal vermessen, damit gerade Linien im Bild gerade sind. Du hältst dafür ein "
    "Schachbrettmuster in verschiedenen Lagen vor die Kamera. Nichts bewegt sich.":
        "The lens is measured once so that straight lines look straight in the picture. Hold a chessboard "
        "pattern in front of the camera in different positions. Nothing moves.",
    "AxolBeam lernt, welcher Bildpunkt zu welcher Stelle auf dem Bett gehört. Dafür wird ein Muster auf ein "
    "Probestück gebrannt und fotografiert.":
        "AxolBeam learns which picture point belongs to which spot on the bed. A pattern is burned into a test "
        "piece and photographed.",
    "AxolBeam bestimmt, wie hoch die Kamera über dem Bett hängt. Damit stimmt das Bild auch bei dickem Material.":
        "AxolBeam finds out how high the camera hangs above the bed, so the picture also fits thick material.",
    "✓ Schon erledigt. Weiter mit „Weiter“, oder noch einmal machen.":
        "✓ Already done. Go on with “Next”, or do it again.",
    "Noch nicht gemacht.": "Not done yet.",
    "Erst ein Bild prüfen (Schritt davor), sonst kann nichts eingemessen werden.":
        "Check a picture first (the step before), otherwise nothing can be measured.",
    "Richtung prüfen: AxolBeam fährt Z 1 mm in Richtung Material und fragt dich, ob es stimmt. Danach fährt Z "
    "wieder zurück und die Einstellung wird gespeichert.":
        "Check the direction: AxolBeam moves Z 1 mm towards the material and asks you whether that is right. Then Z "
        "moves back and the setting is saved.",
    "Z-Richtung testen (1 mm zum Material)": "Test Z direction (1 mm towards the material)",
    "Ja, näher gekommen": "Yes, closer", "Nein, weiter weg": "No, further away",
    "Optional, geht auch später": "Optional, can be done later",
    "✓ Die Z-Richtung stimmt und ist gespeichert.": "✓ The Z direction is right and saved.",
    "✓ Die Z-Richtung war verkehrt herum. AxolBeam dreht sie um, das ist gespeichert.":
        "✓ The Z direction was the wrong way round. AxolBeam reverses it, that is saved.",
    "Ist der Abstand zwischen Kopf und Material eben kleiner geworden? (Egal ob der Kopf oder das Bett fährt.)":
        "Did the distance between head and material just get smaller? (No matter whether the head or the bed moves.)",
    "Ist der Abstand zwischen Kopf und Material eben größer geworden? (Egal ob der Kopf oder das Bett fährt.)":
        "Did the distance between head and material just get larger? (No matter whether the head or the bed moves.)",
    "Zusammenfassung deiner Einrichtung.": "Summary of your setup.",
    "1. „Testmuster brennen“.  2. Je Zeile „Hinfahren und messen“ (Kopfkamera) oder den Versatz "
    "von Hand eintragen.  3. „Weiter“ – die Werte werden selbst übernommen.":
        "1. “Burn test pattern”.  2. For each row “Move there and measure” (head camera) or enter the offset by "
        "hand.  3. “Next” – the values are taken over by themselves.",
    "Mehr Einstellungen": "More settings", "Von vorn beginnen": "Start over",
    "✓ Keine Schrittverluste – fertig.": "✓ No lost steps – done.",
    "Andere Kamera wählen …": "Choose another camera …",
    "✓ Bild da. Siehst du das ganze Bett und ist es scharf? Dann weiter. Unscharf: Objektiv "
    "drehen (falls möglich) und neu prüfen. Falsche Kamera: „Andere Kamera wählen …“.":
        "✓ Picture there. Do you see the whole bed and is it sharp? Then next. Blurred: turn the lens (if possible) "
        "and check again. Wrong camera: “Choose another camera …”.",
    "✗ Schrittverluste gefunden:": "✗ Lost steps found:",
    "⚠ Schrittverluste nicht gemessen. Keine Empfehlung.": "⚠ Lost steps not measured. No recommendation.",
    "Geprüft (nach jedem Lauf am Endschalter nachgemessen):": "Checked (measured at the end switch after every run):",
    "Geschafft! Alles ist eingerichtet.": "Done! Everything is set up.",
})
_rule(r"^Du warst zuletzt auf der Seite „(.*)“\. „Weiter“ macht dort weiter\.$",
      lambda m: f"You were last on the page “{_tr(m.group(1))}”. “Next” continues there.")
_rule(r"^Erst „(.*)“ erledigen \(mit „Zurück“\), dann geht dieser Schritt\.$",
      lambda m: f"First do “{_tr(m.group(1))}” (with “Back”), then this step works.")
_rule(r"^Noch nicht fertig: (.*)\. Mit „Zurück“ oder links in der Liste nachholen, oder später über "
      r"Laser-Werkzeuge → Einrichtungsassistent\.(\s*)$",
      lambda m: f"Not finished yet: {m.group(1)}. Catch up with “Back” or in the list on the left, or later via "
                f"Laser Tools → Setup Wizard.{m.group(2)}")
_rule(r"^(Übersicht|Kopf): (Bild prüfen|Linse kalibrieren|Ausrichten|Kamerahöhe)$",
      lambda m: f"{_tr(m.group(1))}: {_tr(m.group(2))}")

EN_DIALOGS.update({
    "Fahrt abgebrochen. Bitte noch einmal „Hinfahren“.": "Move stopped. Please click “Move there” again.",
    "Über die Kreuze fahren": "Move over the crosses",
    "✗ Nicht gespeichert: Das Geräteprofil ließ sich nicht schreiben. Bitte noch einmal versuchen.":
        "✗ Not saved: the device profile could not be written. Please try again.",
    "Brennen ist gesperrt: Die Leistungsgrenze für Testbrände im Geräteprofil steht auf 0 %.":
        "Burning is locked: the power limit for test burns in the device profile is 0 %.",
    "⚠ Die Steuerung hat keine Werte geliefert. Fläche, Tempo und Homefahrt sind deshalb unbekannt; automatische "
    "Fahrten bleiben gesperrt.":
        "⚠ The controller returned no values. Work area, speed and homing are therefore unknown; automatic "
        "moves stay locked.",
})


def _texts(pairs: dict) -> None:
    """Whole texts and, where both sides have the same number of sentences, each sentence as well (pages put
    texts together from single sentences)."""
    EN_DIALOGS.update(pairs)
    for de, en in pairs.items():
        a, b = (re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„“])", t) for t in (de, en))
        if len(a) == len(b) > 1:
            for x, y in zip(a, b):
                EN_DIALOGS.setdefault(x, y)



_texts({
    "Du brauchst: Raspberry Pi 4 oder 5 mit Netzteil, eine SD-Karte ab 16 GB und dein WLAN-Passwort. "
    "Laser und Kameras steckst du danach an den Pi um.":
        "You need: a Raspberry Pi 4 or 5 with power supply, an SD card of 16 GB or more and your "
        "Wi-Fi password. Afterwards you plug the laser and the cameras into the Pi.",
    "Die Größe der Arbeitsfläche ist nicht bekannt. Trage sie zuerst auf der Seite „Laser verbinden“ "
    "ein.":
        "The size of the work area is not known. Enter it first on the page “Connect the laser”.",
    "nicht nötig":
        "not needed",
    "Ein Motor bewegt den Laserkopf hoch und runter":
        "A motor moves the laser head up and down",
    "Ein Motor bewegt den Tisch hoch und runter":
        "A motor moves the table up and down",
    "Von Hand (Abstandsklotz, Drehknopf, Kopf verschieben)":
        "By hand (spacer block, knob, moving the head)",
    "Das weiß ich nicht":
        "I do not know",
    "Dein Laser läuft jetzt per USB. Möchtest du ihn auch kabellos benutzen?":
        "Your laser now runs by USB. Would you like to use it wirelessly as well?",
    "Dafür hängt am Laser ein kleiner Zusatzrechner (Raspberry Pi), und der PC spricht über das WLAN "
    "mit ihm. Alles, was du gerade eingerichtet hast, bleibt gültig.":
        "A small extra computer (Raspberry Pi) sits at the laser and the PC talks to it over Wi-Fi. "
        "Everything you have just set up stays valid.",
    "Nein, per USB reicht mir":
        "No, USB is enough for me",
    "Ja, über einen Raspberry Pi":
        "Yes, with a Raspberry Pi",
    "1. Raspberry Pi einrichten …":
        "1. Set up the Raspberry Pi …",
    "2. Pi koppeln …":
        "2. Pair the Pi …",
    "Willkommen! Wir richten deinen Laser in ein paar kurzen Schritten ein.":
        "Welcome! We set up your laser in a few short steps.",
    "AxolBeam liest, was die Steuerung über sich weiß, und fragt nur, was fehlt. Der Kopf fährt "
    "nur, wenn du auf einen Fahr-Knopf klickst; der rote STOP hält ihn jederzeit an. Dein Stand wird "
    "gespeichert, du kannst das Fenster jederzeit schließen.":
        "AxolBeam reads what the controller knows about itself and asks only for what is missing. "
        "The head moves only when you click a move button; the red STOP halts it at any time. Your "
        "progress is saved, you can close the window whenever you like.",
    "Von vorn beginnen":
        "Start over",
    "Neues Gerät anlegen":
        "Create a new device",
    "Laser suchen":
        "Find the laser",
    "Wie groß ist die Arbeitsfläche?":
        "How large is the work area?",
    "Deine Steuerung meldet keine Größe. Miss mit dem Zollstock, wie weit der Kopf nach rechts und "
    "nach hinten fahren kann.":
        "Your controller reports no size. Measure with a ruler how far the head can move to the "
        "right and to the back.",
    "Breite":
        "Width",
    "Tiefe":
        "Depth",
    "bitte eintragen":
        "please enter",
    "Alle gelesenen Werte":
        "All values read",
    "Wo ist der Nullpunkt? Drücke „Homefahrt“ und klicke danach im Bild die Ecke an, in die der Kopf "
    "gefahren ist.":
        "Where is the zero point? Press “Homing” and then click the corner in the picture where the "
        "head went.",
    "Bei der Homefahrt sucht der Kopf seine Endschalter und weiß danach genau, wo er steht. Im Bild: "
    "Haus = Ecke der Homefahrt, weißer Kreis „0“ = Nullpunkt mit +X und +Y (gestrichelt, solange er "
    "nur aus dem Geräteprofil stammt).":
        "During homing the head looks for its end switches and then knows exactly where it is. In "
        "the picture: house = homing corner, white circle “0” = zero point with +X and +Y (dashed "
        "while it only comes from the device profile).",
    "Ja, der Kopf steht dort":
        "Yes, the head is there",
    "Nein, andere Ecke anklicken":
        "No, click another corner",
    "Ecke neu bestimmen":
        "Pick the corner again",
    "Wie stellst du bei deinem Laser den Fokus ein, also den Abstand zwischen Laserkopf und Material?":
        "How do you set the focus of your laser, that is the distance between laser head and "
        "material?",
    "Nur mit dem richtigen Abstand wird der Laserpunkt klein und die Linie fein. Manche Laser haben "
    "dafür einen Motor. Viele Steuerungen melden eine Höhenachse, auch wenn gar kein Motor da ist; "
    "deshalb fragt AxolBeam dich.":
        "Only at the right distance is the laser spot small and the line fine. Some lasers have a "
        "motor for this. Many controllers report a height axis even when there is no motor at all; "
        "that is why AxolBeam asks you.",
    "AxolBeam prüft jetzt die Richtung: Der Motor fährt 1 mm auf das Material zu. Du sagst, ob das "
    "stimmt, dann fährt er wieder zurück.":
        "AxolBeam now checks the direction: the motor moves 1 mm towards the material. You say "
        "whether that is right, then it moves back.",
    "Diese Achse darf nicht einzeln ihre Ausgangsposition suchen: Bei manchen Steuerungen setzt das "
    "alle Achsen auf 0. AxolBeam macht deshalb immer die ganze Homefahrt.":
        "This axis must not be homed on its own: on some controllers that sets all axes to 0. "
        "AxolBeam therefore always homes the whole machine.",
    "Richtung prüfen":
        "Check the direction",
    "Ja, näher gekommen":
        "Yes, it came closer",
    "Nein, weiter weg":
        "No, further away",
    "Jetzt lernt AxolBeam, wie weit die Kopfkamera vom Laserpunkt entfernt ist. Lege ein kleines "
    "Probestück in die Mitte des Betts und stelle den Fokus ein.":
        "Now AxolBeam learns how far the head camera is from the laser spot. Put a small sample "
        "piece in the middle of the bed and set the focus.",
    "AxolBeam brennt zwei kleine Kreuze, fährt die Kamera darüber, macht ein Foto und rechnet den "
    "Abstand aus. Vor dem Brennen fragt es noch einmal nach.":
        "AxolBeam burns two small crosses, moves the camera over them, takes a photo and works out "
        "the distance. It asks once more before burning.",
    "Kreuze brennen":
        "Burn crosses",
    "Darüberfahren":
        "Move over them",
    "Foto":
        "Photo",
    "Kreuze brennen und einmessen":
        "Burn crosses and measure",
    "Darüberfahren und Foto machen":
        "Move over them and take the photo",
    "Foto noch einmal machen":
        "Take the photo again",
    "Noch einmal einmessen":
        "Measure again",
    "Die Kreuze werden gebrannt … 7 %":
        "The crosses are being burnt … 7 %",
    "✓ Diese Kamera ist schon eingemessen. Du kannst es jederzeit noch einmal machen.":
        "✓ This camera is already measured in. You can do it again at any time.",
    "Es wurde nichts gebrannt.":
        "Nothing was burnt.",
    "Das Brennen wurde abgebrochen. Nimm eine frische Stelle und versuche es noch einmal.":
        "The burn was stopped. Use a fresh spot and try again.",
    "Der Kopf fährt über die Kreuze.":
        "The head moves over the crosses.",
    "Die Fahrt wurde gestoppt.":
        "The move was stopped.",
    "Die Kopfkamera liefert kein Bild. Prüfe das Kabel und mache das Foto noch einmal.":
        "The head camera gives no picture. Check the cable and take the photo again.",
    "Die Position des Kopfes ist nicht bekannt. Mache zuerst eine Homefahrt.":
        "The position of the head is not known. Home the machine first.",
    "AxolBeam findet die Kreuze im Foto nicht. Sind sie dunkel genug und gut beleuchtet? Dann mache "
    "das Foto noch einmal.":
        "AxolBeam does not find the crosses in the photo. Are they dark enough and well lit? Then "
        "take the photo again.",
    "✓ Fertig: Die Kopfkamera ist eingemessen.":
        "✓ Done: the head camera is measured in.",
    "Beim Gravieren fährt der Kopf hin und zurück. Bei hohem Tempo liegen die Rückzeilen oft etwas "
    "daneben, und Kanten fransen aus. AxolBeam kann das ausgleichen. Dieser Schritt ist freiwillig.":
        "When engraving, the head moves to and fro. At high speed the return lines often lie "
        "slightly off and edges look frayed. AxolBeam can correct that. This step is optional.",
    "AxolBeam brennt ein kleines Testmuster mit einem Feld je Tempo. In jedem Feld wird gemessen, "
    "wie weit die Rückzeilen neben den Hinzeilen liegen. Daraus entsteht eine Korrektur für jedes "
    "Tempo.":
        "AxolBeam burns a small test pattern with one field per speed. In every field it measures "
        "how far the return lines lie off the forward lines. This gives a correction for every speed.",
    "In deinem Gerät ist schon eine Korrektur eingeschaltet.":
        "A correction is already switched on in your device.",
    "Korrektur ausschalten":
        "Switch the correction off",
    "Testmuster brennen":
        "Burn the test pattern",
    "Neues Testmuster brennen":
        "Burn a new test pattern",
    "Messen":
        "Measure",
    "Leistung":
        "Power",
    "So stark, dass auf deinem Probestück deutliche Linien entstehen.":
        "Strong enough to leave clear lines on your sample piece.",
    "Schau dir jedes Feld mit einer Lupe an: Wie weit liegen die Rückzeilen neben den Hinzeilen? "
    "Nach rechts ist plus, nach links ist minus. Was du nicht messen kannst, lässt du leer.":
        "Look at every field with a magnifier: how far do the return lines lie off the forward "
        "lines? To the right is plus, to the left is minus. Leave empty what you cannot measure.",
    "Das Testmuster wird gebrannt … 7 %":
        "The test pattern is being burnt … 7 %",
    "Feld 7 von 7 wird gemessen …":
        "Measuring field 7 of 7 …",
    "Noch einmal messen":
        "Measure again",
    "✓ Das Testmuster ist fertig.":
        "✓ The test pattern is finished.",
    "Der Testbrand wurde abgebrochen. Der Laser ist aus.":
        "The test burn was stopped. The laser is off.",
    "Miss zuerst die Kopfkamera ein.":
        "Measure in the head camera first.",
    "Die Messung wurde gestoppt.":
        "The measurement was stopped.",
    "7 von 7 Feldern gemessen.":
        "7 of 7 fields measured.",
    "Sind die Linien deutlich zu sehen? Brenne sonst mit mehr Leistung.":
        "Are the lines clearly visible? If not, burn with more power.",
    "✓ Die Rückzeilen liegen genau. Eine Korrektur ist nicht nötig.":
        "✓ The return lines are exact. No correction is needed.",
    "✓ Die Korrektur ist gespeichert und eingeschaltet.":
        "✓ The correction is saved and switched on.",
    "Die Korrektur ist ausgeschaltet.":
        "The correction is switched off.",
    "nicht gemessen":
        "not measured",
    "Tempo 7":
        "Speed 7",
    "Höchsttempo":
        "Top speed",
    "Steuerung":
        "Controller",
    "Arbeitsfläche":
        "Work area",
    "ja":
        "yes",
    "nein":
        "no",
    "unbekannt":
        "unknown",
    "von der Steuerung gemeldet":
        "reported by the controller",
    "von dir eingetragen":
        "entered by you",
    "Es ist derselbe Laser":
        "It is the same laser",
    "Die alten Ergebnisse werden nicht benutzt. Lege für den neuen Laser ein eigenes Gerät an, sonst "
    "werden die Werte des alten überschrieben.":
        "The old results are not used. Create a device of its own for the new laser, otherwise the "
        "values of the old one are overwritten.",
    "Der Laser steckt jetzt an einem anderen USB-Anschluss. Ist es derselbe, macht „Weiter“ dort "
    "weiter. Ist es ein anderer, klicke auf „Von vorn beginnen“.":
        "The laser is now plugged into another USB port. If it is the same one, “Next” continues "
        "there. If it is another one, click “Start over”.",
    "Verbinde zuerst deinen Laser, dann geht es dort weiter.":
        "Connect your laser first, then it continues there.",
    "Welcher ist es?":
        "Which one is it?",
    "Diese Steuerung kann AxolBeam nicht direkt bedienen. Du kannst Aufträge zeichnen und als "
    "G-Code-Datei speichern. Dieser Assistent geht nur mit Lasern, die GRBL sprechen.":
        "AxolBeam cannot drive this controller directly. You can draw jobs and save them as a "
        "G-code file. This wizard only works with lasers that speak GRBL.",
    "Stecke den Laser mit dem USB-Kabel an den PC und schalte ihn ein. Dann klicke auf „Laser "
    "suchen“.":
        "Plug the laser into the PC with the USB cable and switch it on. Then click “Find the laser”.",
    "✓ Der Simulator ist verbunden.":
        "✓ The simulator is connected.",
    "✓ Dein Laser ist verbunden.":
        "✓ Your laser is connected.",
    "⚠ Verbunden, aber die Steuerung hat keine Werte geliefert. Fläche, Tempo und Homefahrt sind "
    "deshalb unbekannt; AxolBeam fährt dann nicht von allein.":
        "⚠ Connected, but the controller returned no values. Area, speed and homing are therefore "
        "unknown; AxolBeam will not move by itself then.",
    "Ob dein Laser eine Homefahrt kann, ist nicht bekannt. Schiebe den Kopf bei ausgeschalteter "
    "Maschine von Hand in die Nullpunkt-Ecke, schalte ein und bestätige.":
        "It is not known whether your laser can home. With the machine switched off, push the head "
        "by hand into the zero corner, switch it on and confirm.",
    "Der Kopf fährt gleich in seine Ecke. Der Laser bleibt aus.":
        "The head will move into its corner. The laser stays off.",
    "Die Steuerung meldet keine eindeutige Position; der Nullpunkt wurde in der Ecke der Homefahrt "
    "angenommen.":
        "The controller reports no clear position; the zero point was assumed in the homing corner.",
    "Steht der Kopf wirklich dort?":
        "Is the head really there?",
    "Die Steuerung hat keine Werte geliefert. Ohne sie fährt AxolBeam nicht von allein. „Weiter“ "
    "geht trotzdem.":
        "The controller returned no values. Without them AxolBeam does not move by itself. “Next” "
        "still works.",
    "Dein Laser hat keine Homefahrt. Ohne Endschalter lassen sich Schrittverluste nicht messen, "
    "deshalb entfällt dieser Schritt.":
        "Your laser cannot home. Without end switches lost steps cannot be measured, so this step is "
        "dropped.",
    "Die Größe der Arbeitsfläche fehlt noch. Trage sie auf der Seite „Laser verbinden“ ein.":
        "The size of the work area is still missing. Enter it on the page “Connect the laser”.",
    "Die Steuerung meldet kein Höchsttempo. Ohne diesen Wert kann AxolBeam das Tempo nicht prüfen.":
        "The controller reports no top speed. Without it AxolBeam cannot test the speed.",
    "Gut. Stelle den Fokus vor jedem Auftrag von Hand ein, am einfachsten mit dem Abstandsklotz, der "
    "bei deinem Laser dabei war. AxolBeam fährt die Höhe dann nie von allein.":
        "Good. Set the focus by hand before every job, most easily with the spacer block that came "
        "with your laser. AxolBeam then never moves the height by itself.",
    "Schau kurz nach: Gibt es am Bedienfeld oder in der App Tasten für „Z“ oder „Fokus“, und bewegt "
    "sich dann der Kopf oder der Tisch? Dann ist es ein Motor. Musst du eine Schraube lösen oder "
    "drehen, ist es „Von Hand“. Du kannst es auch später beantworten.":
        "Have a quick look: are there buttons for “Z” or “Focus” on the panel or in the app, and "
        "does the head or the table move then? Then it is a motor. If you have to loosen or turn a "
        "screw, it is “By hand”. You can also answer this later.",
    "Ist der Abstand zwischen Laserkopf und Material eben kleiner geworden?":
        "Did the distance between laser head and material just get smaller?",
    "✓ Die Richtung stimmt und ist gespeichert.":
        "✓ The direction is right and saved.",
    "✓ Die Richtung war verkehrt herum. AxolBeam dreht sie um, das ist gespeichert.":
        "✓ The direction was the wrong way round. AxolBeam turns it round, that is saved.",
    "Der Motor fährt jetzt wieder zurück.":
        "The motor now moves back.",
    "Achtung: Die Rückfahrt wurde gestoppt, die Höhe steht noch 1 mm anders als vorher.":
        "Attention: the way back was stopped, the height is still 1 mm different from before.",
    "Gestoppt.":
        "Stopped.",
    "Kameras zuordnen":
        "Assign the cameras",
    "Welche Kamera ist welche?":
        "Which camera is which?",
    "Bestätige zuerst das Bild der Kamera (ein Schritt zurück).":
        "Confirm the picture of the camera first (one step back).",
    "✓ Erledigt. Du kannst es jederzeit noch einmal machen.":
        "✓ Done. You can do it again at any time.",
    "freiwillig, nicht gemacht":
        "optional, not done",
    "Fast fertig. Ein paar Punkte sind noch offen:":
        "Almost done. A few points are still open:",
    "Geschafft! Dein Laser ist eingerichtet.":
        "Done! Your laser is set up.",
    "Mit „Zurück“ oder links in der Liste holst du sie nach. „Fertig“ speichert, was du schon hast; "
    "den Rest machst du später über Laser-Werkzeuge → Einrichtungsassistent.":
        "Catch up on them with “Back” or in the list on the left. “Finish” saves what you already "
        "have; you do the rest later via Laser Tools → Setup Wizard.",
    "„Fertig“ speichert alles in deinem Gerät.":
        "“Finish” saves everything in your device.",
    "Fokus":
        "Focus",
    "Kabellos arbeiten":
        "Work wirelessly",
    "Laser verbinden":
        "Connect the laser",
    "Homefahrt":
        "Homing",
    "Werte aus der Materialbibliothek":
        "Values from the material library",
    "Selbst eintragen":
        "Enter myself",
    "So weit fährt der Kopf je Klick":
        "How far the head moves per click",
    "nach hinten":
        "to the back",
    "nach links":
        "to the left",
    "nach rechts":
        "to the right",
    "nach vorne":
        "to the front",
    "Übersicht":
        "Overview",
    "Kopf":
        "Head",
    "Aus":
        "Off",
    "Verbinde …":
        "Connecting …",
    "Kein Bild":
        "No picture",
    "Neu suchen":
        "Search again",
    "Netzwerk-Kamera …":
        "Network camera …",
    "Hinzufügen":
        "Add",
    "Adresse der Kamera (steht in ihrer Anleitung oder App):":
        "Address of the camera (see its manual or app):",
    "Die Adresse muss mit http://, https:// oder rtsp:// beginnen.":
        "The address must start with http://, https:// or rtsp://.",
    "Klicke unter jedem Bild an, was diese Kamera zeigt. „Übersicht“ hängt fest über dem Bett, "
    "„Kopf“ fährt mit dem Laserkopf mit. Tipp: Halte die Hand vor eine Kamera, dann siehst du, "
    "welches Bild zu ihr gehört.":
        "Click below every picture what this camera shows. “Overview” is fixed above the bed, “Head” "
        "moves with the laser head. Tip: hold something in front of a camera, then you see which "
        "picture belongs to it.",
    "Keine Kamera gefunden. Hast du eine, stecke sie an und klicke auf „Neu suchen“. Ohne Kamera "
    "geht es einfach weiter.":
        "No camera found. If you have one, plug it in and click “Search again”. Without a camera it "
        "simply goes on.",
    "Ja, passt":
        "Yes, good",
    "Ja, jetzt passt es":
        "Yes, now it is good",
    "Unscharf":
        "Blurred",
    "Falsche Kamera":
        "Wrong camera",
    "Einen Moment, das Bild kommt gleich …":
        "One moment, the picture is coming …",
    "Drehe vorsichtig am Objektiv, bis das Bild scharf ist; du siehst es hier sofort. Hat die Kamera "
    "keinen Ring, ändere den Abstand oder wische die Linse sauber.":
        "Carefully turn the lens until the picture is sharp; you see it here at once. If the camera "
        "has no ring, change the distance or wipe the lens clean.",
    "✓ Das Bild ist gut.":
        "✓ The picture is good.",
    "Siehst du die Stelle unter dem Laserkopf, und ist das Bild scharf?":
        "Do you see the spot below the laser head, and is the picture sharp?",
    "Siehst du das ganze Bett, und ist das Bild scharf?":
        "Do you see the whole bed, and is the picture sharp?",
    "Kein Bild. AxolBeam versucht es weiter.":
        "No picture. AxolBeam keeps trying.",
    "•  Ist die Kamera (oder der Raspberry Pi) eingeschaltet und im selben WLAN?":
        "•  Is the camera (or the Raspberry Pi) switched on and in the same Wi-Fi?",
    "•  Stimmt die Adresse?":
        "•  Is the address right?",
    "•  Steckt das USB-Kabel fest? Probiere einen anderen USB-Anschluss.":
        "•  Is the USB cable plugged in firmly? Try another USB port.",
    "Klappt es nicht, geht es mit „Weiter“ ohne diese Kamera weiter.":
        "If it does not work, “Next” goes on without this camera.",
    "Probestück":
        "Sample piece",
    "Marken brennen":
        "Burn the marks",
    "Prüfen":
        "Check",
    "Marke hierher setzen":
        "Put the mark here",
    "Setzt die gewählte Marke an die Stelle, über der der Laserpunkt gerade steht.":
        "Puts the selected mark where the laser spot is right now.",
    "Der Kopf fährt in seine Ecke und weiß danach, wo er steht. Der Laser bleibt aus.":
        "The head moves into its corner and then knows where it is. The laser stays off.",
    "Foto machen":
        "Take the photo",
    "Neues Foto machen":
        "Take a new photo",
    "Marken von Hand anklicken":
        "Click the marks myself",
    "Marke fehlt":
        "Mark is missing",
    "Diese Marke ist nicht zu sehen: überspringen (mindestens 4 müssen gesetzt sein)":
        "This mark cannot be seen: skip it (at least 4 must be set)",
    "Letzten Punkt zurück":
        "Undo the last point",
    "Die Marken werden gebrannt … 7 %":
        "The marks are being burnt … 7 %",
    "Die Marken werden noch gebrannt.":
        "The marks are still being burnt.",
    "Brenne zuerst die Marken.":
        "Burn the marks first.",
    "Mache zuerst das Foto; AxolBeam muss die Marken darin gefunden haben.":
        "Take the photo first; AxolBeam must have found the marks in it.",
    "Lege ein flaches Probestück aus Pappe oder Sperrholz aufs Bett, mindestens 7 × 7 mm groß.":
        "Put a flat sample piece of cardboard or plywood on the bed, at least 7 × 7 mm in size.",
    "Es sollte 7 mm dick sein, so wie es im Laser-Feld bei „Plattenstärke“ steht.":
        "It should be 7 mm thick, as entered in the Laser panel under “Thickness”.",
    "Stelle den Fokus darauf ein.":
        "Set the focus on it.",
    "Danach darf es nicht mehr verrutschen.":
        "After that it must not slip any more.",
    "AxolBeam brennt 7 kleine Marken.":
        "AxolBeam burns 7 small marks.",
    "Klicke eine Marke im Bild an, dann fährt der Kopf ohne Laserstrahl dorthin.":
        "Click a mark in the picture and the head moves there without the laser beam.",
    "Passt eine Stelle nicht, fahre mit den Pfeilen weiter und setze die Marke neu.":
        "If a place does not suit you, move on with the arrows and put the mark there.",
    "Liegen die blauen Kreuze auf den gebrannten Marken? Dann ist die Kamera ausgerichtet.":
        "Do the blue crosses lie on the burnt marks? Then the camera is aligned.",
    "✓ Die Marken sind gebrannt.":
        "✓ The marks are burnt.",
    "Verbinde zuerst den Laser und mache eine Homefahrt.":
        "Connect the laser first and home it.",
    "Hier ist schon eine Marke in der Nähe. Wähle eine Stelle mit mehr Abstand.":
        "There is already a mark close by. Choose a place further away.",
    "Marke 7 sitzt jetzt hier.":
        "Mark 7 is here now.",
    "Das Brennen wurde abgebrochen. Nimm ein neues Probestück und brenne noch einmal.":
        "The burn was stopped. Take a new sample piece and burn again.",
    "Foto wird gemacht …":
        "Taking the photo …",
    "Mache noch ein Foto, oder klicke die Marken selbst an. Neu brennen musst du nicht.":
        "Take another photo, or click the marks yourself. You do not have to burn again.",
    "7 von 7 Marken gefunden.":
        "7 of 7 marks found.",
    "Dann „Weiter“.":
        "Then “Next”.",
    "Alle Marken gesetzt. Weiter zum Prüfen.":
        "All marks set. Go on to the check.",
    "✓ Genau genug: größte Abweichung 7 mm.":
        "✓ Accurate enough: largest deviation 7 mm.",
    "⚠ Ungenau: größte Abweichung 7 mm.":
        "⚠ Not accurate: largest deviation 7 mm.",
    "Ist das Probestück verrutscht? Dann brenne auf einem neuen Stück.":
        "Did the sample piece slip? Then burn on a new one.",
    "Passt es nicht, gehe zurück und mache ein neues Foto.":
        "If they do not match, go back and take a new photo.",
    "Schachbrett drucken …":
        "Print the chessboard …",
    "Aufnahmen":
        "Pictures",
    "Drucke das Schachbrett auf A4 und klebe es auf etwas Ebenes. Lege es unter die Kamera und folge "
    "der Ansage oben. AxolBeam nimmt selbst auf, sobald das Brett ruhig liegt.":
        "Print the chessboard on A4 and glue it to something flat. Put it below the camera and "
        "follow the instructions above. AxolBeam takes the pictures by itself as soon as the board "
        "lies still.",
    "Miss ein Kästchen nach: Es muss 25 mm breit sein.":
        "Measure one square: it must be 25 mm wide.",
    "Kamera hinzufügen":
        "Add camera",
    "Kamera hinzugefügt. Als Nächstes: Linse kalibrieren, dann ausrichten.":
        "Camera added. Next: calibrate the lens, then align.",
    "Übersichtskamera":
        "Overview camera",
    "Kopfkamera":
        "Head camera",
    "Steuerung ist im Alarm. Mache zuerst eine Homefahrt.":
        "The controller is in alarm. Home the machine first.",
    "Die Homefahrt ist ausgeschaltet.":
        "Homing is switched off.",
    "Ohne Homefahrt kennt die Maschine ihre Position nach dem Einschalten nicht. Vor dem Test den "
    "Kopf von Hand an den Nullpunkt schieben.":
        "Without homing the machine does not know its position after switching on. Push the head to "
        "the zero point by hand before the test.",
    "Laser-Modus aus: Der Laser kann im Stillstand weiterbrennen und an Ecken Löcher brennen. "
    "Schalte den Laser-Modus in der Steuerung ein. AxolBeam startet so keinen Auftrag.":
        "Laser mode off: the laser can go on burning while standing still and burn holes at corners. "
        "Switch the laser mode on in the controller. AxolBeam starts no job like this.",
    "Die volle Laserleistung ist in der Steuerung nicht eingestellt. Der Laser würde nie Leistung "
    "bekommen. Der Wert wird nicht übernommen.":
        "The full laser power is not set in the controller. The laser would never get any power. The "
        "value is not taken over.",
})
_rule(r"^Laut Steuerung fährt der Kopf nach (.+?), angeklickt wurde (.+?)\.(.*)$",
      lambda m: f"According to the controller the head moves to the {_tr(m.group(1))}, but you clicked {_tr(m.group(2))}."
                + (" " + _tr(m.group(3).strip()) if m.group(3).strip() else ""))
_rule(r"^✓ Nullpunkt: (.+?)\. Gespeichert\.(?: Die Homefahrt endet (.+?), dein Laser zählt von der anderen Seite\.)?(.*)$",
      lambda m: f"✓ Zero point: {_tr(m.group(1))}. Saved."
                + (f" Homing ends {_tr(m.group(2))}, your laser counts from the other side." if m.group(2) else "")
                + ("\n\n" + _tr(m.group(3).strip()) if m.group(3).strip() else ""))
_rule(r"^Das ist ein anderer Laser als beim letzten Mal unter „(.*?)“\. (.*)$",
      lambda m: f"This is not the laser that was used last time as “{m.group(1)}”. {_tr(m.group(2))}")
_rule(r"^Du warst zuletzt auf der Seite „(.*?)“\. (.*)$",
      lambda m: f"You were last on the page “{_tr(m.group(1))}”. {_tr(m.group(2))}")
_rule(r"^Gefunden: (.*?)\. (Diese Steuerung.*)$", lambda m: f"Found: {m.group(1)}. {_tr(m.group(2))}")
_rule(r"^Mache zuerst „(.*?)“ \(mit „Zurück“\), dann geht dieser Schritt\.$",
      lambda m: f"First do “{_tr(m.group(1))}” (with “Back”), then this step works.")
_rule(r"^✓ Gespeichert in „(.*)“\.$", r"✓ Saved in “\1”.")
_rule(r"^(Übersichtskamera|Kopfkamera)( \d+)?: (Bild prüfen|Linse kalibrieren|Ausrichten|Kamerahöhe)$",
      lambda m: f"{_tr(m.group(1))}{m.group(2) or ''}: {_tr(m.group(3))}")
_rule(r"^Kamera ausrichten: (.*)$", lambda m: f"Align camera: {_tr(m.group(1))}")
_rule(r"^(.+) ist in der Steuerung ungültig und wird nicht übernommen\. Bitte den Wert in der Steuerung prüfen\.$",
      lambda m: f"{_tr(m.group(1))} is invalid in the controller and is not taken over. Please check the value there.")
_rule(r"^Kein stimmiges Muster \((.*)\)\. $", lambda m: f"No consistent pattern ({_tr(m.group(1))}). ")

# stops, lens pictures
_texts({
    "Bitte prüfen, ob der Raspberry Pi läuft und im WLAN ist, dann neu verbinden":
        "Please check that the Raspberry Pi is running and in the Wi-Fi, then connect again",
    "Bitte USB-Kabel und Steuerung prüfen, dann neu verbinden":
        "Please check the USB cable and the controller, then connect again",
    "Fahrt abgebrochen":
        "Move stopped",
    "Die Fahrt ist abgebrochen, die Position ist nicht mehr sicher. Bitte zuerst die Homefahrt "
    "(Seite „Nullpunkt“) bzw. den Kopf von Hand in die Nullpunkt-Ecke schieben, dann den Schritt neu "
    "fahren.":
        "The move was stopped, the position is no longer certain. Home the machine first (page “Zero "
        "point”) or push the head into the zero corner by hand, then repeat the step.",
    "Die Fahrt dauert ungewöhnlich lange (über 7 s). Der Assistent hat STOP gesendet. Bitte die "
    "Maschine prüfen.":
        "The move takes unusually long (over 7 s). The wizard has sent STOP. Please check the "
        "machine.",
    "Auf der Seite „Nullpunkt“ kannst du die Homefahrt fahren.":
        "On the page “Zero point” you can home the machine.",
    "Bitte zuerst Homefahrt":
        "Please home first",
    "Bild spiegeln":
        "Mirror picture",
    "Mindestens 5 Aufnahmen nötig (besser alle).":
        "At least 5 pictures are needed (better all).",
    "Brett flach an eine NEUE Stelle schieben – blaue Flächen = schon aufgenommen.":
        "slide the board flat to a NEW place – blue areas = already taken.",
    "Ecken und Ränder der Fläche nicht vergessen.":
        "Do not forget the corners and edges of the area.",
    "Kurz still liegen lassen, dann zählt es hoch.":
        "Leave it still for a moment, then it counts up.",
    "Behalten geht, oder „Letztes verwerfen“ und neu legen.":
        "You can keep it, or “Discard last” and place it again.",
    "Die Kante höher anheben – oder „Aufnehmen“ drücken.":
        "Lift the edge higher – or press “Capture”.",
    "die linke":
        "the left",
    "die rechte":
        "the right",
    "die hintere":
        "the back",
    "die vordere":
        "the front",
})
_rule(r"^Die Steuerung meldet (.+?)\. (Die Fahrt ist abgebrochen.*)$",
      lambda m: f"The controller reports {m.group(1)}. {_tr(m.group(2))}")
_rule(r"^Aufnahme (\d+) von (\d+): (?!jetzt)(.*)$", lambda m: f"Picture {m.group(1)} of {m.group(2)}: {_tr(m.group(3))}")
_rule(r"^Aufnahme (\d+) von (\d+): jetzt deutlich SCHRÄG – (.+?) Kante 8–10 cm anheben \(Buch oder Karton darunter, "
      r"mindestens (\d+)°\)\. (.*)$",
      lambda m: f"Picture {m.group(1)} of {m.group(2)}: now clearly TILTED – lift {_tr(m.group(3))} edge 8–10 cm (book or box "
                f"below it, at least {m.group(4)}°). {_tr(m.group(5))}")
_rule(r"^(\d+) von (\d+) Aufnahmen(?:\. (.*))?$",
      lambda m: f"{m.group(1)} of {m.group(2)} pictures" + (f". {_tr(m.group(3))}" if m.group(3) else ""))
_rule(r"^Noch schräger: das Brett ist erst etwa (\d+)° gekippt, nötig sind mindestens (\d+)°\. (.*)$",
      lambda m: f"Tilt it more: the board is tilted only about {m.group(1)}°, at least {m.group(2)}° are needed. {_tr(m.group(3))}")
_rule(r"^Gerät nicht angelegt: (.*)$", r"Device not created: \1")
_rule(r"^Kein Foto: (.*)$", lambda m: f"No photo: {_tr(m.group(1))}")
_rule(r"^(.+) \((Übersichtskamera|Kopfkamera)\): (Bild prüfen|Linse kalibrieren|Ausrichten|Kamerahöhe)$",
      lambda m: f"{m.group(1)} ({_tr(m.group(2))}): {_tr(m.group(3))}")
_texts({
    "War etwas auffällig, zum Beispiel ein Rattern oder Anstoßen? Dann teste vorsichtiger. Sonst einfach „Weiter“, das "
    "Ergebnis wird gespeichert.":
        "Did you notice anything, for example rattling or bumping? Then test more carefully. Otherwise simply “Next”, the "
        "result is saved.",
    "Vorsichtiger testen": "Test more carefully",
})


_texts({
    "Werte noch einmal lesen": "Read the values again",
    "Bitte die Kamerahöhe eintragen.": "Please enter the camera height.",
    "Höhe 7 mm von Hand.": "Height 7 mm by hand.",
    "bitte eintragen": "please enter",
    "Bitte zuerst antworten, dann fährt der Motor wieder zurück: Ist der Abstand zwischen Laserkopf und Material eben "
    "kleiner geworden?":
        "Please answer first, then the motor moves back: did the distance between laser head and material just get "
        "smaller?",
    "Achtung: Die Rückfahrt wurde gestoppt, die Höhe steht noch bis zu 1 mm anders als vorher.":
        "Careful: the move back was stopped, the height is still up to 1 mm different from before.",
    "Achtung: Die Rückfahrt war nicht möglich, die Höhe steht noch 1 mm anders als vorher.":
        "Careful: the move back was not possible, the height is still 1 mm different from before.",
    "Die Höhe kann bis zu 1 mm anders stehen als vorher. Prüfe den Abstand zum Material.":
        "The height may be up to 1 mm different from before. Check the distance to the material.",
    "Kein Problem, es wurde nichts gespeichert. Miss den Abstand mit einem Lineal und prüfe noch einmal.":
        "No problem, nothing was saved. Measure the distance with a ruler and check once more.",
    "Die Steuerung meldet kein Höchsttempo. Ohne diesen Wert brennt AxolBeam kein Testmuster.":
        "The controller reports no top speed. Without this value AxolBeam burns no test pattern.",
    "Die Steuerung meldet nicht, ob dein Laser eine Homefahrt kann. Ohne diese Angabe misst AxolBeam nicht von "
    "allein. „Weiter“ geht trotzdem.":
        "The controller does not report whether your laser can home. Without that AxolBeam does not measure by "
        "itself. “Next” still works.",
    "✗ Nicht gespeichert: Die Einmessung ließ sich nicht schreiben. Mache das Foto noch einmal.":
        "✗ Not saved: the measurement could not be written. Take the photo once more.",
    "Der Laser steckt an einem anderen USB-Anschluss als bei der Einrichtung. Ist es derselbe Laser? Für einen "
    "zweiten, baugleichen Laser lege ein eigenes Gerät an.":
        "The laser is plugged into another USB socket than during setup. Is it the same laser? For a second laser of "
        "the same model create a device of its own.",
    "Kopf steht in der Nullpunkt-Ecke …": "Head is in the zero corner …",
    "Dein Laser meldet keine Homefahrt. Schiebe den Kopf von Hand in die Nullpunkt-Ecke und bestätige das.":
        "Your laser reports no homing. Push the head into the zero corner by hand and confirm it.",
    "Sind die Linien deutlich zu sehen? Brenne sonst mit mehr Leistung oder miss von Hand.":
        "Are the lines clearly visible? If not, burn with more power or measure by hand.",
})
_rule(r"^Die Rückfahrt war nicht möglich, die Höhe steht noch 1 mm anders als vorher: (.*)$",
      r"The move back was not possible, the height is still 1 mm different from before: \1")


_texts({
    "Dein Laser läuft schon kabellos über den Raspberry Pi. Hier ist nichts mehr zu tun.":
        "Your laser already runs wirelessly over the Raspberry Pi. There is nothing left to do here.",
    "AxolBeam prüft jetzt die Richtung: Der Laserkopf fährt 1 mm auf das Material zu. Du sagst, ob das stimmt, dann "
    "fährt er wieder zurück.":
        "AxolBeam now checks the direction: the laser head moves 1 mm towards the material. You say whether that is "
        "right, then it moves back.",
    "AxolBeam prüft jetzt die Richtung: Der Tisch fährt 1 mm auf den Laserkopf zu. Du sagst, ob das stimmt, dann "
    "fährt er wieder zurück.":
        "AxolBeam now checks the direction: the table moves 1 mm towards the laser head. You say whether that is "
        "right, then it moves back.",
    "Hält den Kopf sofort an. Ein laufender Brennauftrag wird abgebrochen, der Laser geht aus.":
        "Stops the head at once. A running burn job is aborted, the laser goes off.",
    "Schritt 5 von 5: Die Kamerahöhe fehlt noch. „Fertig“ speichert nur Auflage und Marken. An die Plattenstärke "
    "passt sich das Kamerabild erst an, wenn die Höhe bekannt ist: mit „Zurück“ zu Schritt 1 und dort neu ausrichten.":
        "Step 5 of 5: the camera height is still missing. “Finish” saves only the support and the marks. The camera "
        "picture follows the thickness only once the height is known: go “Back” to step 1 and align again there.",
    "Übersichtskamera (fest über dem Bett)": "Overview camera (fixed above the bed)",
    "Kopfkamera (fährt mit dem Kopf)": "Head camera (moves with the head)",
    "Linse": "Lens", "Noch einmal prüfen": "Check again",
    "Die Steuerung meldet nicht, ob sie eine Homefahrt kann. Solange das offen ist, fährt und brennt AxolBeam hier "
    "nicht. Prüfe die Verbindung und drücke „Noch einmal prüfen“. Hilft das nicht, öffne den Einrichtungsassistenten: "
    "Dort werden die Werte der Steuerung neu gelesen.":
        "The controller does not report whether it can home. As long as that is open, AxolBeam neither moves nor "
        "burns here. Check the connection and press “Check again”. If that does not help, open the setup assistant: "
        "it reads the controller's values again.",
    "Deine Steuerung meldet ein Höchsttempo unter 1 mm/min. So kann AxolBeam die Kreuze nicht brennen.":
        "Your controller reports a top speed below 1 mm/min. AxolBeam cannot burn the crosses like that.",
    ". Ohne Kamerahöhe passt sich das Overlay noch nicht an die Plattenstärke an.":
        ". Without the camera height the overlay does not follow the plate thickness yet.",
    "Wo ist der Nullpunkt? Schiebe den Kopf von Hand in seine Ecke, bestätige das unten und klicke danach im Bild "
    "die Ecke an, in der er steht.":
        "Where is the zero point? Push the head into its corner by hand, confirm that below and then click the "
        "corner it stands in in the picture.",
    "USB-Kamera": "USB camera", "Kopfkamera (USB)": "Head camera (USB)",
    "Netzwerkkamera (HTTP)": "Network camera (HTTP)", "Netzwerkkamera (RTSP)": "Network camera (RTSP)",
})
_rule(r"^Der Nullpunkt ist bekannt: (.+?)\. Mit „Ecke neu bestimmen“ legst du ihn neu fest\.$",
      lambda m: f"The zero point is known: {_tr(m.group(1))}. With “Determine corner again” you set it anew.")
_rule(r"^Unterschied: (.*)\.$",
      lambda m: "Difference: " + m.group(1).replace("Schritte je mm", "steps per mm").replace("vorher", "before")
      .replace("jetzt", "now").replace("Kennung der Steuerung", "controller identification") + ".")
_rule(r"^Kamerahöhe (unbekannt|[\d.,]+ mm), Auflage ([\d.,]+) mm(, feste Marken aktiv)?\. (Das|Ohne) .*\.$",
      lambda m: ("Camera height " + ("unknown" if m.group(1) == "unbekannt" else m.group(1)) + f", support {m.group(2)} mm"
                 + (", fixed marks active" if m.group(3) else "")
                 + (". The overlay now adapts to every plate thickness." if m.group(4) == "Das" else
                    ". Without the camera height the overlay does not follow the plate thickness yet.")))
_rule(r"^✓ Erledigt\. Noch einmal geht es erst so: (.+)$",
      lambda m: "✓ Done. To do it again, first: " + _tr(m.group(1)))
_rule(r"^Achtung: Die importierten Formen liegen auf der Bild-Ebene (.+)\. Dort werden sie als gefüllte Fläche "
      r"gebrannt\. Für Umrisse eine andere Farbe wählen oder den Modus auf Linie stellen\.$",
      lambda m: "Careful: the imported shapes are on the image layer " + m.group(1) + ". There they are burnt as a "
                "solid area. For outlines pick another colour or set the mode to Line.")
_texts({"Vorgabe": "default"})

_install()
