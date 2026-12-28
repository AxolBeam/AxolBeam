""
from __future__ import annotations

GLOSSARY: list[dict] = []


def _g(key, group, aliases, de_name, en_name, de_short, en_short, de_detail, en_detail):
    GLOSSARY.append({
        "key": key, "group": group, "aliases": [a for a in aliases.split("|") if a],
        "de_name": de_name, "en_name": en_name, "de_short": de_short, "en_short": en_short,
        "de_detail": de_detail, "en_detail": en_detail,
    })


# ============================================================================ Datei
G = "Datei"
_g("new", G, "New", "Neu", "New", "Legt ein neues leeres Dokument an.", "Creates a new empty document.",
   "Wenn das aktuelle Dokument ungespeicherte Änderungen hat, fragt AxolBeam vorher, ob du speichern willst. "
   "Tastenkürzel Strg+N. Beispiel: Du hast ein Teil fertig geschnitten und willst das nächste zeichnen.",
   "If the current document has unsaved changes, AxolBeam asks first whether to save. Shortcut Ctrl+N. "
   "Example: you finished cutting one part and want to draw the next.")
_g("open", G, "Open|Open...", "Öffnen", "Open", "Öffnet ein Projekt oder eine Zeichnung.", "Opens a project or drawing.",
   "Unterstützt werden AxolBeam-Projekte (.axb, .lwk), .lbrn und .lbrn2, SVG, DXF, PDF/AI/EPS, HPGL, G-Code und Bilder. "
   "Das aktuelle Dokument wird ersetzt; vorher wird nach dem Speichern gefragt. Kürzel Strg+O.",
   "Supports AxolBeam projects (.axb, .lwk), .lbrn and .lbrn2, SVG, DXF, PDF/AI/EPS, HPGL, G-code and images. "
   "The current document is replaced; you are asked to save first. Shortcut Ctrl+O.")
_g("import", G, "Import|Import...", "Importieren", "Import", "Fügt Formen aus einer Datei in das Dokument ein.",
   "Inserts shapes from a file into the document.",
   "Anders als Öffnen bleibt dein Dokument erhalten, die Formen aus der Datei kommen dazu. Gut, um ein Logo oder "
   "eine Vorlage in ein bestehendes Projekt zu holen. Mit Strg+Z lässt es sich zurücknehmen (Kürzel Strg+I).",
   "Unlike Open, your document stays and the shapes from the file are added. Good for bringing a logo or template "
   "into an existing project. Undo with Ctrl+Z (shortcut Ctrl+I).")
_g("new_window", G, "New Window", "Neues Fenster", "New Window", "Öffnet ein zweites AxolBeam-Fenster.",
   "Opens a second AxolBeam window.", "Praktisch, um zwei Projekte nebeneinander zu vergleichen oder Formen zwischen "
   "ihnen zu kopieren. Jedes Fenster hat sein eigenes Dokument.",
   "Handy for comparing two projects side by side or copying shapes between them. Each window has its own document.")
_g("new_from_template", G, "New from Template|Save As Template...", "Vorlagen", "Templates",
   "Neues Dokument aus einer Vorlage oder aktuelles als Vorlage speichern.",
   "New document from a template, or save the current one as a template.",
   "Eine Vorlage ist ein Projekt mit festen Einstellungen (Ebenen, Material, Seitengröße), das du immer wieder "
   "als Startpunkt nutzt. Beispiel: Vorlage „3 mm Pappel“ mit passenden Schnittwerten.",
   "A template is a project with fixed settings (layers, material, page size) you reuse as a starting point. "
   "Example: a '3 mm poplar' template with matching cut values.")
_g("recent", G, "Recent Projects", "Zuletzt geöffnet", "Recent Projects", "Liste der zuletzt benutzten Projekte.",
   "List of recently used projects.", "Zeigt die letzten 10 Projekte zum schnellen Wiederöffnen.",
   "Shows the last 10 projects for quick reopening.")
_g("save", G, "Save|Save As...", "Speichern / Speichern unter", "Save / Save As",
   "Speichert das Projekt als .axb- oder .lwk-Datei.", "Saves the project as an .axb or .lwk file.",
   "Speichern (Strg+S) überschreibt die Datei; ohne Namen verhält es sich wie Speichern unter. "
   "Mit Auto-Speichern (Einstellungen) sichert AxolBeam zusätzlich in Abständen, damit nach einem Absturz nichts "
   "verloren geht.",
   "Save (Ctrl+S) overwrites the file; without a name it behaves like Save As. With auto-save (Settings) AxolBeam "
   "also saves periodically so nothing is lost after a crash.")
_g("export", G, "Export|Export...", "Exportieren", "Export", "Schreibt die Zeichnung als SVG, DXF oder andere Datei.",
   "Writes the drawing as SVG, DXF or another file.",
   "Zum Weitergeben an andere Programme oder an einen Dienstleister. SVG und DXF enthalten die Umrisse, Farben "
   "bleiben als Ebenen erhalten.",
   "For handing the drawing to other programs or a service. SVG and DXF contain the outlines; colors stay as layers.")
_g("save_gcode", G, "Save G-code|Save G-code...", "G-Code speichern", "Save G-code",
   "Rechnet den Auftrag in G-Code um und speichert ihn als Datei.",
   "Converts the job to G-code and saves it as a file.",
   "G-Code ist die Befehlssprache des Lasers (Zeilen wie G1 X10 Y10 S500). Du brauchst das, wenn du den Auftrag "
   "nicht direkt sendest, sondern z. B. über SD-Karte oder einen anderen Sender fährst.",
   "G-code is the laser's command language (lines like G1 X10 Y10 S500). You need it when you do not send the job "
   "directly but run it via SD card or another sender.")
_g("run_gcode", G, "Run GCode|Run GCode...", "G-Code ausführen", "Run G-code",
   "Schickt eine vorhandene G-Code-Datei an den Laser.", "Sends an existing G-code file to the laser.",
   "Die Datei wird nicht verändert und keine Ebenenwerte angewendet - der Laser macht genau das, was darin steht. "
   "Nur für Dateien, denen du vertraust, und erst nach Rahmen- und Nullpunkt-Prüfung.",
   "The file is not changed and no layer values are applied - the laser does exactly what is in it. "
   "Only for files you trust, and only after checking frame and origin.")
_g("save_ruida", G, "Save as Ruida file (untested)|Save as Ruida file (untested)...",
   "Als Ruida-Datei speichern", "Save as Ruida file",
   "Speichert den Auftrag als .rd-Datei für Ruida-Steuerungen (ungetestet, ohne Gerät).",
   "Saves the job as an .rd file for Ruida controllers (untested, no device).",
   "Die Datei wird nur gespeichert, nichts gesendet. Erst mit einem Probestück und niedriger Leistung ausprobieren, "
   "Laser beaufsichtigen. Das Schlüsselbyte hängt von der Steuerung ab (Standard 0x88).",
   "The file is only saved, nothing is sent. Try it on a test piece at low power first and watch the laser. "
   "The key byte depends on the controller (default 0x88).")
_g("print", G, "Print (Black Only)|Print (Keep Colors)", "Drucken", "Print",
   "Druckt die Zeichnung auf Papier (nur Schwarz oder mit Farben).",
   "Prints the drawing on paper (black only or with colors).",
   "Nützlich für eine Maßprobe auf Papier, bevor du Holz opferst: Papier auflegen und prüfen, ob alles passt.",
   "Useful as a size test on paper before you waste wood: lay the print on the workpiece and check the fit.")
_g("bundle", G, "Bundle|Export Bundle...|Import Bundle...|Restore Automatic Backup...|Automatische Sicherung zurückholen...|Sicherung|Alles sichern...|Sicherung zurückholen...", "Sicherung", "Bundle",
   "Ein Paket aus Einstellungen, Geräten und Materialwerten.", "A package of settings, devices and material values.",
   "Eine Sicherung enthält deine Konfiguration (Geräteprofile, Materialbibliothek, Makros), kein einzelnes Projekt. "
   "Sie enthält auch den Zugang zu deinem Raspberry, gib die Datei deshalb nicht weiter. "
   "Das Projekt-Paket (.lwpkg) dagegen packt ein Projekt samt Schriften und Bildern.",
   "A bundle holds your configuration (device profiles, material library, macros), not a single project. "
   "It also holds the access to your Raspberry, so do not pass the file on. "
   "The project package (.lwpkg) instead packs one project with fonts and images.")
_g("package", G, "Save Package...", "Projekt-Paket speichern", "Save Package",
   "Packt ein Projekt mit allem, was dazugehört, in eine Datei (.lwpkg).",
   "Packs a project with everything it needs into one file (.lwpkg).",
   "Zum Weitergeben oder Archivieren: Bilder und Pfade sind enthalten, Texte werden zu Pfaden gewandelt, damit auf "
   "einem anderen Rechner keine Schrift fehlt.",
   "For sharing or archiving: images and paths are included, text is converted to paths so no font is missing "
   "on another computer.")
_g("save_background", G, "Save Background Capture...", "Hintergrundbild speichern", "Save Background Capture",
   "Speichert das aktuelle Kamerabild unter der Arbeitsfläche als Bilddatei.",
   "Saves the current camera image under the workspace as an image file.",
   "Nur möglich, wenn ein Overlay (Kamerabild) vorhanden ist. Gut als Dokumentation, wie das Werkstück lag.",
   "Only possible when an overlay (camera image) exists. Good as a record of how the workpiece lay.")
_g("show_notes", G, "Show Notes", "Notizen anzeigen", "Show Notes", "Zeigt die Notizen zum Projekt.",
   "Shows the notes of the project.", "Hier kannst du Hinweise wie Material, Stärke oder Besonderheiten festhalten; "
   "sie werden mit dem Projekt gespeichert.", "Keep hints such as material, thickness or special points here; "
   "they are saved with the project.")
_g("exit", G, "Exit", "Beenden", "Exit", "Schließt AxolBeam.", "Closes AxolBeam.",
   "Bei ungespeicherten Änderungen fragt AxolBeam vorher.", "With unsaved changes AxolBeam asks first.")

# ============================================================================ Bearbeiten
G = "Bearbeiten"
_g("undo", G, "Undo|Redo|Undo History...", "Rückgängig / Wiederholen", "Undo / Redo",
   "Nimmt den letzten Schritt zurück oder stellt ihn wieder her.", "Reverts the last step or restores it.",
   "Strg+Z macht zurück, Strg+Y wiederholt. Der Verlauf (Undo History) zeigt alle Schritte und lässt dich bis zu einem "
   "beliebigen zurückspringen.",
   "Ctrl+Z reverts, Ctrl+Y redoes. The history (Undo History) lists all steps and lets you jump back to any of them.")
_g("clipboard", G, "Cut|Copy|Paste|Paste in Place|Duplicate", "Ausschneiden, Kopieren, Einfügen, Duplizieren",
   "Cut, Copy, Paste, Duplicate", "Die üblichen Zwischenablage-Befehle für Formen.",
   "The usual clipboard commands for shapes.",
   "„An Ort einfügen“ setzt die Kopie genau über das Original (gut für Maßhaltigkeit zwischen Seiten). „Duplizieren“ "
   "kopiert direkt ohne Zwischenablage. Mit anderen Programmen tauschst du SVG und Bilder aus.",
   "'Paste in Place' puts the copy exactly over the original. 'Duplicate' copies directly without the clipboard. "
   "With other programs you exchange SVG and images.")
_g("select_all", G, "Select All|Invert Selection", "Alles auswählen / Auswahl umkehren", "Select All / Invert",
   "Wählt alle Formen oder kehrt die Auswahl um.", "Selects all shapes or inverts the selection.",
   "Strg+A wählt alles. „Umkehren“ wählt genau die Formen, die vorher nicht gewählt waren - praktisch, um einen "
   "Rest auf eine andere Ebene zu legen.",
   "Ctrl+A selects everything. 'Invert' selects exactly the shapes that were not selected - handy for moving the "
   "rest to another layer.")
_g("delete", G, "Delete", "Löschen", "Delete", "Löscht die Auswahl.", "Deletes the selection.",
   "Taste Entf. Mit Strg+Z holst du die Formen zurück.", "Del key. Ctrl+Z brings the shapes back.")
_g("delete_duplicates", G, "Delete Duplicates", "Duplikate löschen", "Delete Duplicates",
   "Entfernt Formen, die genau übereinander liegen.", "Removes shapes lying exactly on top of each other.",
   "Doppelte Linien würden zweimal geschnitten: das Material verbrennt, die Zeit verdoppelt sich. Typisch bei Dateien, "
   "in denen zwei Teile eine gemeinsame Kante haben.",
   "Doubled lines would be cut twice: the material burns and time doubles. Typical for files where two parts share an edge.")
_g("select_special", G, "Select|Select Open Shapes|Select Open Shapes Set to Fill|Select All Shapes in Current Layer|"
   "Select Contained Shapes|Select Shapes Smaller Than Selected|Select Circles...|Flash Shapes in Current Layer",
   "Auswählen (Sonderfälle)", "Select (special)", "Untermenü: Formen nach Eigenschaft auswählen.",
   "Submenu: select shapes by property.",
   "„Offene Formen“ findet nicht geschlossene Linien - die lassen sich nicht als Fläche füllen. „Enthaltene Formen“ "
   "wählt alles, was innerhalb einer anderen Form liegt (z. B. Löcher). „Kreise“ findet runde Formen mit einem "
   "bestimmten Durchmesser, „Aktuelle Ebene blinken“ zeigt, was auf dieser Ebene liegt.",
   "'Open Shapes' finds unclosed lines - they cannot be filled as area. 'Contained Shapes' selects everything inside "
   "another shape (e.g. holes). 'Circles' finds round shapes of a given diameter, 'Flash' shows what is on the layer.")
_g("lock", G, "Lock Shapes|Unlock Shapes", "Formen sperren / entsperren", "Lock / Unlock Shapes",
   "Schützt Formen vor versehentlichem Verschieben.", "Protects shapes from being moved by accident.",
   "Gesperrte Formen werden weiter gelasert, lassen sich aber nicht greifen oder ändern.",
   "Locked shapes are still lasered but cannot be grabbed or edited.")
_g("snapping", G, "Snapping / Grid Settings...|Snap Objects|Snap Grid", "Einrasten und Raster", "Snapping and Grid",
   "Formen rasten an Ecken, Mitten, Kanten oder am Gitter ein.", "Shapes snap to corners, centers, edges or the grid.",
   "Mit dem Magnet-Symbol schaltest du das Einrasten ein oder aus; Abstand und Art stellst du im Dialog ein. "
   "Mit Strg beim Ziehen kannst du das Einrasten kurzzeitig umgehen.",
   "Toggle snapping with the magnet icon; spacing and kind are set in the dialog. Hold Ctrl while dragging to "
   "bypass it temporarily.")
_g("convert_bitmap", G, "Convert to Bitmap...", "In Bitmap umwandeln", "Convert to Bitmap",
   "Wandelt Linien in ein Rasterbild um.", "Converts vector lines into a raster image.",
   "Du wählst die Auflösung in DPI (Punkte pro Zoll; 254 DPI = 0,1 mm Punktabstand). Nötig, wenn du Linien wie "
   "ein Foto gravieren willst.",
   "You choose the resolution in DPI (dots per inch; 254 DPI = 0.1 mm dot spacing). Needed when you want to engrave "
   "lines like a photo.")
_g("image_options", G, "Image options|Replace Image...|Save Processed Bitmap...|Crop Image|Apply Mask to Image|"
   "Remove Mask from Image|Adjust Image...", "Bild-Optionen", "Image options",
   "Bild ersetzen, zuschneiden, maskieren, bearbeitet speichern.", "Replace, crop, mask or save a processed image.",
   "Bilder werden zum Gravieren vorbereitet (Helligkeit, Kontrast, Gamma, Schärfung). Eine Maske schneidet das Bild "
   "auf eine Form zu, ohne das Original zu verändern. „Bearbeitetes Bitmap speichern“ legt das Ergebnis als Datei ab.",
   "Images are prepared for engraving (brightness, contrast, gamma, sharpening). A mask crops the image to a shape "
   "without changing the original. 'Save Processed Bitmap' stores the result as a file.")
_g("path_ops", G, "Generate Path from Cut|Convert to Path|Close Path|Close Selected Paths With Tolerance...|"
   "Auto-Join Selected Shapes|Reverse Shape Direction|Optimize Selected Shapes...", "Pfad-Werkzeuge", "Path tools",
   "Pfade umwandeln, schließen, verbinden, umkehren, optimieren.", "Convert, close, join, reverse and optimize paths.",
   "Ein Pfad ist eine Linie aus Knoten. „Schließen“ verbindet Anfang und Ende (nötig zum Füllen). „Auto-Join“ fügt "
   "Linien zusammen, deren Enden nahe beieinander liegen (Toleranz in mm). „Richtung umkehren“ ändert, in welcher "
   "Reihenfolge der Laser den Pfad abfährt.",
   "A path is a line made of nodes. 'Close' joins start and end (needed for filling). 'Auto-Join' merges lines whose "
   "ends lie close together (tolerance in mm). 'Reverse' changes the order in which the laser follows the path.")

# ============================================================================ Werkzeuge der Schiene
G = "Werkzeuge der Schiene"
_g("tool_select", G, "Select|Nach dem Zeichnen zurück zum Auswahlwerkzeug|Return to Select tool after drawing", "Auswählen", "Select", "Formen anklicken, ziehen, Rahmen aufziehen.",
   "Click shapes, drag them, draw a selection frame.",
   "Klick wählt eine Form, Ziehen eines Rahmens wählt alles darin. Umschalt ergänzt die Auswahl, Strg nimmt eine Form "
   "heraus. Das Werkzeug, in dem du die meiste Zeit bist.",
   "A click selects a shape, dragging a frame selects everything inside. Shift adds to the selection, Ctrl removes. "
   "The tool you spend most time in.")
_g("tool_rect", G, "Rectangle", "Rechteck", "Rectangle", "Rechteck zeichnen: ziehen.", "Draw a rectangle: drag.",
   "Strg hält das Rechteck quadratisch, Umschalt zieht von der Mitte aus. Maße trägst du danach exakt in den "
   "Zahlenfeldern ein.", "Ctrl keeps it square, Shift draws from the center. Enter exact sizes afterwards in the "
   "numeric fields.")
_g("tool_ellipse", G, "Ellipse|Circle from 3 Points", "Ellipse und Kreis", "Ellipse and circle",
   "Ellipse oder Kreis zeichnen: ziehen.", "Draw an ellipse or circle: drag.",
   "Strg macht einen exakten Kreis, Umschalt zieht von der Mitte. „Kreis aus 3 Punkten“ legt einen Kreis durch "
   "drei angeklickte Punkte.", "Ctrl makes an exact circle, Shift draws from the center. 'Circle from 3 Points' "
   "puts a circle through three clicked points.")
_g("tool_lines", G, "Draw Lines", "Linien zeichnen", "Draw Lines", "Linien und Kurven zeichnen.", "Draw lines and curves.",
   "Klicken setzt einen Punkt, Ziehen macht eine Kurve (Bézier), Enter beendet, ein Klick auf den Startpunkt schließt "
   "die Form. Geschlossene Formen kannst du später füllen, offene nur als Linie schneiden.",
   "A click sets a point, dragging makes a curve (Bezier), Enter finishes, a click on the start point closes the shape. "
   "Closed shapes can be filled later, open ones only cut as a line.")
_g("tool_polygon", G, "Triangle|Pentagon|Polygon|Octagon|Star|Dual Radius Star", "Vieleck und Stern", "Polygon and star",
   "Dreieck, Fünfeck, Vieleck, Achteck, Stern zeichnen.", "Draw triangle, pentagon, polygon, octagon, star.",
   "Die Seitenzahl und bei Sternen die Zacken änderst du danach in den Formeigenschaften. Der Stern mit zwei Radien "
   "hat tiefere oder flachere Zacken.",
   "Change the number of sides (and star points) afterwards in the shape properties. The dual-radius star has "
   "deeper or shallower points.")
_g("tool_text", G, "Text|Edit Text|Text bearbeiten", "Text", "Text", "Text setzen: klicken und tippen.", "Place text: click and type.",
   "Schrift, Höhe und Abstände stellst du in der Leiste Textoptionen ein. Text lässt sich auch an einem Pfad entlang "
   "führen. Zum Schneiden wird Text in Linien umgerechnet (Schriftdatei wird nicht mehr gebraucht).",
   "Font, height and spacing are set in the text options bar. Text can also follow a path. For cutting, text is "
   "converted to lines (the font file is no longer needed).")
_g("tool_nodes", G, "Edit Nodes", "Knoten bearbeiten", "Edit Nodes", "Einzelne Punkte einer Form verschieben und ändern.",
   "Move and edit single points of a shape.",
   "Knoten ziehen, Doppelklick fügt einen ein, Entf löscht, I teilt eine Linie, B bricht sie auf. Damit formst du "
   "Ecken und Kurven nach.",
   "Drag nodes, double-click adds one, Del deletes, I splits a line, B breaks it. This is how you reshape corners and curves.")
_g("tool_position_laser", G, "Position Laser", "Laser positionieren", "Position Laser",
   "Ein Klick fährt den Laserkopf an diese Stelle.", "A click moves the laser head to that spot.",
   "Nur im verbundenen Zustand. Der Laser bleibt aus. Gut, um zu prüfen, ob die Position auf dem Material "
   "stimmt. Achtung: Der Kopf bewegt sich wirklich.",
   "Only when connected. The laser stays off. Good for checking the position on the material. Note: the head really moves.")
_g("tool_measure", G, "Measure", "Messen", "Measure", "Zwei Punkte anklicken: Abstand und Winkel erscheinen.",
   "Click two points: distance and angle appear.", "Das Ergebnis steht in der Statusleiste (Kürzel Alt+M). "
   "Praktisch zum Prüfen von Maßen, ohne etwas zu verändern.",
   "The result is shown in the status bar (shortcut Alt+M). Handy for checking dimensions without changing anything.")
_g("tool_trim", G, "Trim|Trim Shapes|Cut Shapes", "Zuschneiden / Trimmen", "Trim",
   "Ein Stück zwischen zwei Schnittpunkten anklicken, es verschwindet.",
   "Click a piece between two intersections, it disappears.",
   "Damit entfernst du überstehende Linien an Kreuzungen, ohne neu zu zeichnen. Kürzel Strg+K.",
   "Removes overhanging lines at intersections without redrawing. Shortcut Ctrl+K.")
_g("tool_tabs", G, "Add Tabs", "Haltestege (Tabs)", "Tabs / Bridges",
   "Lässt kleine Stege stehen, damit ein ausgeschnittenes Teil nicht herausfällt.",
   "Leaves small bridges so a cut-out part does not fall out.",
   "Ohne Stege fällt ein Teil nach dem Schnitt durchs Wabengitter oder verrutscht. Die Stege brichst du hinterher "
   "von Hand durch. Breite und Anzahl stellst du ein.",
   "Without bridges a part falls through the honeycomb or shifts after cutting. You break the bridges by hand "
   "afterwards. Width and count are adjustable.")
_g("tool_fillet", G, "Radius / Fillet", "Radius / Verrundung", "Radius / Fillet", "Rundet Ecken ab.", "Rounds corners.",
   "Ecke anklicken, den Radius gibst du in der Leiste an. Gerundete Ecken sind stabiler und schneiden sich schneller, "
   "weil der Laser nicht scharf abbremsen muss.",
   "Click a corner, set the radius in the bar. Rounded corners are stronger and cut faster because the laser does "
   "not have to brake sharply.")
_g("tool_move_to_selection", G, "Move Laser to Selection|Laser Position|Laser zur Auswahl fahren|Center|Upper Left|Upper Right|Lower Left|Lower Right|Top Center|Bottom Center|Left Center|Right Center",
   "Laser zur Auswahl fahren", "Move Laser to Selection", "Fährt den Kopf zu einem Punkt der gewählten Form.",
   "Moves the head to a point of the selected shape.", "Du wählst Mitte, Ecke oder Kantenmitte als Ziel. "
   "Gut, um den Laserpunkt auf dem Material mit der Zeichnung abzugleichen. Der Kopf bewegt sich wirklich, der "
   "Laser bleibt aus.", "You pick center, corner or edge middle as target. Good for matching the laser dot on "
   "the material with the drawing. The head really moves, the laser stays off.")
_g("modes", G, "Modes|Modes/Move|Modes/Size|Modes/Rotate|Modes/Shear|Move|Size|Rotate|Shear",
   "Modi (Verschieben, Größe, Drehen, Scheren)",
   "Modes (move, size, rotate, shear)", "Schalter, was beim Ziehen an der Auswahl erlaubt ist.",
   "Switches for what dragging the selection may do.",
   "Ist ein Modus aus, ist die Aktion gesperrt - praktisch, wenn du eine Form nicht versehentlich verdrehen willst. "
   "Scheren kippt die Form seitlich (Parallelogramm).",
   "When a mode is off, that action is locked - handy so you do not rotate a shape by accident. Shear tilts the "
   "shape sideways (parallelogram).")

# ============================================================================ Anordnen
G = "Anordnen"
_g("group", G, "Group|Ungroup|Auto-Group", "Gruppieren / Gruppierung aufheben", "Group / Ungroup",
   "Fasst Formen zusammen oder löst sie.", "Combines shapes or releases them.",
   "Eine Gruppe verhält sich wie eine einzige Form beim Verschieben und Skalieren. „Automatisch gruppieren“ "
   "bildet Gruppen aus Formen, die zusammengehören.",
   "A group behaves like one shape when moving and scaling. 'Auto-Group' builds groups from shapes that belong together.")
_g("flip_rotate", G, "Flip Horizontal|Flip Vertical|Rotate 90° clockwise|Rotate 90° counter-clockwise|Mirror Across Line|Zwei-Punkte: auch skalieren|Two-Point: auch skalieren|"
   "Move to Center of Page|Two-Point Rotate / Scale",
   "Spiegeln und Drehen", "Flip and rotate", "Spiegelt oder dreht die Auswahl.", "Mirrors or rotates the selection.",
   "Wichtig bei Teilen, die später von hinten gelasert werden. „An Linie spiegeln“ nutzt eine gezeichnete Linie als "
   "Spiegelachse. „Zwei-Punkte-Drehung“ dreht (und skaliert optional) so, dass zwei Punkte auf zwei Zielpunkte fallen.",
   "Important for parts lasered from the back later. 'Mirror Across Line' uses a drawn line as mirror axis. "
   "'Two-Point Rotate' rotates (and optionally scales) so two points land on two target points.")
_g("align", G, "Align|Align Left|Align Right|Align Top|Align Bottom|Align Centers|Align Horizontal Centers|"
   "Align Vertical Centers|Align X|Align Y",
   "Ausrichten", "Align", "Richtet mehrere Formen aneinander aus.", "Aligns several shapes to each other.",
   "Bezugsform ist die zuletzt gewählte Form. Es braucht mindestens zwei Formen; sonst passiert nichts. "
   "Beispiel: Alle Löcher oben bündig ausrichten.",
   "The reference shape is the one selected last. At least two shapes are needed; otherwise nothing happens. "
   "Example: align the tops of all holes.")
_g("distribute", G, "Distribute|Distribute Horizontal Centers|Distribute Vertical Centers|"
   "Distribute Horizontally (equal gaps)|Distribute Vertically (equal gaps)|Move Together",
   "Verteilen", "Distribute", "Verteilt Formen gleichmäßig.", "Distributes shapes evenly.",
   "Braucht mindestens drei Formen. „Gleiche Abstände“ macht die Lücken zwischen den Formen gleich, „Mitten“ die "
   "Abstände der Mittelpunkte.",
   "Needs at least three shapes. 'Equal gaps' makes the gaps between shapes equal, 'Centers' the spacing of center points.")
_g("same_size", G, "Make Same Width|Make Same Height", "Gleiche Breite / Höhe", "Make Same Width / Height",
   "Gleicht die Maße gewählter Formen an.", "Makes selected shapes the same width/height.",
   "Die Bezugsform ist die zuletzt gewählte.", "The reference shape is the one selected last.")
_g("move_to", G, "Move Selected Objects|Center of Page|Top Left|Top Right|Bottom Left|Bottom Right|Top Middle|"
   "Bottom Middle|Left Middle|Right Middle",
   "Auswahl verschieben nach …", "Move Selected Objects to …", "Setzt die Auswahl an eine Stelle der Seite.",
   "Places the selection at a position on the page.",
   "Zum Beispiel in die Seitenmitte oder in die linke obere Ecke. Der Bezug ist die Arbeitsfläche, nicht der Laser.",
   "For example to the page center or the top-left corner. The reference is the workspace, not the laser.")
_g("dock", G, "Dock|Dock Left|Dock Right|Dock Up|Dock Down|Dock Spacing...|Docking", "Andocken", "Dock",
   "Schiebt eine Form, bis sie an der nächsten anstößt.", "Slides a shape until it touches the next one.",
   "Spart Material: Teile rücken ohne Lücke zusammen. Mit „Abstand beim Andocken“ lässt du eine Fuge (z. B. Schnittfuge).",
   "Saves material: parts move together without a gap. 'Dock Spacing' leaves a gap (e.g. the kerf).")
_g("order", G, "Order|Push Forward|Push Backward|Push to Front|Push to Back|Arrange (long)", "Reihenfolge", "Order",
   "Legt fest, welche Form oben oder unten liegt.", "Sets which shape lies on top or below.",
   "Bei überlappenden Formen bestimmt das, was sichtbar ist. Für die Schneidreihenfolge gilt die „Schnittreihenfolge“ "
   "(Cut Order Priority) in den Formeigenschaften.",
   "With overlapping shapes it decides what is visible. The cutting order is set by 'Cut Order Priority' in the shape properties.")
_g("arrays", G, "Grid Array...|Circular Array...|Copy Along Path...", "Muster (Arrays)", "Arrays",
   "Vervielfältigt eine Form als Raster, Kreis oder entlang eines Pfads.", "Duplicates a shape as grid, circle or along a path.",
   "Beispiel: 20 Löcher im Raster 5 × 4 mit 10 mm Abstand. Das Kreismuster ordnet Kopien um einen Mittelpunkt, "
   "etwa für ein Zahnrad.",
   "Example: 20 holes in a 5 × 4 grid at 10 mm spacing. The circular array puts copies around a center, e.g. for a gear.")
_g("break_apart", G, "Break Apart", "Aufbrechen", "Break Apart", "Zerlegt eine Form in ihre Teile.",
   "Splits a shape into its parts.", "Eine Form mit Loch zum Beispiel wird zu zwei einzelnen Formen. Kürzel Alt+B.",
   "A shape with a hole becomes two separate shapes. Shortcut Alt+B.")
_g("nesting", G, "Arrange All Objects...", "Alle Objekte anordnen", "Arrange All Objects", "Ordnet viele Teile platzsparend auf der Platte an.",
   "Arranges many parts compactly on the sheet.",
   "AxolBeam probiert Drehungen und Positionen, damit möglichst wenig Material verschwendet wird. Du gibst "
   "Plattenmaß und Abstand zwischen den Teilen an.",
   "AxolBeam tries rotations and positions to waste as little material as possible. You give sheet size and spacing between parts.")

# ============================================================================ Werkzeuge
G = "Werkzeuge"
_g("weld", G, "Weld", "Verschweißen (Weld)", "Weld", "Verbindet überlappende Formen zu einer Umrisslinie.",
   "Merges overlapping shapes into one outline.", "Innenliegende Linien verschwinden, der Laser schneidet nur den "
   "Außenrand. Kürzel Strg+W.", "Inner lines disappear, the laser cuts only the outer edge. Shortcut Ctrl+W.")
_g("boolean", G, "Boolean|Boolean Assistant|Boolean-Assistent|Boolean Union|Boolean Subtract|Boolean Intersection|Boolean Assistant...", "Boolean-Operationen",
   "Boolean operations", "Vereinigen, Abziehen, Schnittmenge geschlossener Formen.",
   "Union, subtract, intersect closed shapes.",
   "Vereinigung: Alle werden eine Form. Differenz: Alle weiteren werden aus der zuerst gewählten ausgeschnitten. "
   "Schnittmenge: Es bleibt, was alle gemeinsam haben. Eine Gruppe zählt als eine Form. Der Assistent zeigt das Ergebnis vorher.",
   "Union: all become one shape. Subtract: all others are cut out of the one selected first. Intersect: what all "
   "share remains. A group counts as one shape. The assistant previews the result.")
_g("offset", G, "Offset Shapes...|Offset", "Versatz (Offset)", "Offset", "Versetzt einen Umriss nach außen oder innen.",
   "Moves an outline outward or inward.",
   "Beispiel: Du willst um ein Teil 3 mm Rand, oder die Kerf-Korrektur: Eine Nut soll 0,1 mm weiter werden. "
   "Positive Werte vergrößern, negative verkleinern. Kürzel Alt+O.",
   "Example: you want a 3 mm margin around a part, or kerf compensation: a slot should be 0.1 mm wider. "
   "Positive values enlarge, negative shrink. Shortcut Alt+O.")
_g("resize_slots", G, "Resize Slots in Selection...", "Schlitze in Auswahl anpassen", "Resize Slots in Selection",
   "Verändert die Breite aller Steckschlitze der Auswahl.", "Changes the width of all slots in the selection.",
   "Wenn dein Holz 2,9 statt 3 mm dick ist, passen Steckverbindungen nicht. Hier stellst du alle Schlitze in einem "
   "Schritt auf das gemessene Maß.",
   "If your wood is 2.9 instead of 3 mm, slot joints do not fit. Here you set all slots to the measured size in one step.")
_g("warp_deform", G, "Warp Selection|Deform Selection|Bend|Bulge|Distort|Taper Warp...", "Verformen", "Warp / Deform",
   "Biegt oder verzerrt die Auswahl.", "Bends or distorts the selection.",
   "Taper Warp passt eine Grafik an ein konisches Objekt an, z. B. einen Becher, der oben breiter ist als unten. "
   "Mit Strg+Z nimmst du es zurück.",
   "Taper Warp fits a graphic to a tapered object, such as a cup wider at the top. Undo with Ctrl+Z.")
_g("text_path", G, "Apply Path to Text|Remove Path from Text", "Text auf Pfad", "Text on path",
   "Lässt Text an einer Linie entlanglaufen.", "Makes text follow a line.", "Zeichne eine Kurve, wähle Text und Kurve "
   "und wende den Pfad an. „Pfad entfernen“ macht es rückgängig.",
   "Draw a curve, select text and curve, and apply the path. 'Remove Path' undoes it.")
_g("barcode", G, "Create Bar Code...", "Barcode / QR-Code erstellen", "Create Bar Code",
   "Erzeugt einen Strich- oder QR-Code als Form.", "Creates a bar code or QR code as a shape.",
   "Lasse rundherum mindestens 2 Module (QR: 4 Module) frei; ein Modul ist das kleinste Quadrat oder der schmalste "
   "Strich des Codes. Sonst lesen Scanner den Code nicht.",
   "Leave at least 2 modules (QR: 4 modules) clear around it; a module is the smallest square or thinnest bar of "
   "the code. Otherwise scanners cannot read it.")
_g("tangent_circle", G, "Generate Tangent Circle|Create rubber band outline", "Tangentenkreis / Gummiband-Umriss",
   "Tangent circle / rubber band outline", "Konstruktionswerkzeuge für Kreise und Hüllen.",
   "Construction tools for circles and hulls.",
   "Der Gummiband-Umriss legt eine Linie straff um eine Auswahl, wie ein Gummiband um Nägel - gut für einen "
   "Gesamtumriss oder zum Rahmen-Fahren.",
   "The rubber band outline draws a line tight around a selection, like a rubber band around nails - good for an "
   "overall outline or for framing.")
_g("user_tools", G, "User Tools|Manage User Tools...", "Eigene Werkzeuge", "User Tools", "Eigene Werkzeug-Verknüpfungen verwalten.",
   "Manage your own tool shortcuts.", "Hier legst du eigene Knöpfe für häufig gebrauchte Abläufe ab.",
   "Here you keep your own buttons for frequently used procedures.")
_g("trace_image", G, "Trace Image...|Trace Transparency", "Bild nachzeichnen", "Trace Image",
   "Wandelt ein Bild in Linien um.", "Converts an image into lines.",
   "Schwelle und Glättung bestimmen, wie viel Detail übernommen wird. Typisch für Logos oder Kamerabilder des "
   "Werkstücks, deren Umriss du schneiden willst.",
   "Threshold and smoothing decide how much detail is kept. Typical for logos or camera images of the workpiece "
   "whose outline you want to cut.")

# ============================================================================ Fenster und Ansicht
G = "Fenster und Ansicht"
_g("zoom", G, "Zoom to Page|Zoom to Selection|Zoom In|Zoom Out|Zoom", "Zoom", "Zoom", "Ansicht vergrößern, verkleinern, anpassen.",
   "Enlarge, reduce or fit the view.", "„Ganze Seite“ zeigt die ganze Arbeitsfläche, „Auf Auswahl“ rückt die gewählten "
   "Formen ins Bild. Mausrad zoomt ebenfalls.",
   "'Zoom to Page' shows the whole workspace, 'Zoom to Selection' frames the selected shapes. The mouse wheel zooms too.")
_g("preview", G, "Preview", "Vorschau", "Preview", "Zeigt den Weg des Lasers mit Zeitschätzung.",
   "Shows the laser path with a time estimate.", "Ein Schieberegler läuft den Auftrag ab: Schnellfahrten (ohne Laser) und "
   "Arbeitswege sind getrennt gefärbt. So siehst du Fehler, bevor Material verbrennt (Kürzel Alt+P).",
   "A slider plays the job: rapid moves (laser off) and working paths are colored differently. You spot mistakes "
   "before material burns (shortcut Alt+P).")
_g("view_style", G, "View Style|Wireframe / Coarse|Wireframe / Smooth|Filled / Coarse|Filled / Smooth|Toggle Wireframe / Filled",
   "Ansichtsstil", "View Style", "Zeichnet Formen nur als Linie oder gefüllt, grob oder glatt.",
   "Draws shapes as outline or filled, coarse or smooth.", "Grob zeichnet schneller bei sehr großen Dateien, glatt "
   "sieht schöner aus.", "Coarse draws faster for very large files, smooth looks nicer.")
_g("job_log", G, "Job Log...|Job Log", "Auftragsprotokoll", "Job Log", "Liste der zuletzt gestarteten Aufträge.",
   "List of recently started jobs.", "Zeigt, was wann geschickt wurde - hilfreich, wenn du einen Auftrag "
   "wiederholen oder nachvollziehen willst.", "Shows what was sent when - helpful for repeating or tracing a job.")
_g("side_panels", G, "Toggle Side Panels|Reset to Default Layout", "Seitenleisten / Standard-Layout",
   "Side panels / default layout", "Blendet die Seitenfelder aus oder stellt das Layout zurück.",
   "Hides side panels or restores the layout.", "F12 blendet alle Seitenfelder aus, damit die Zeichnung mehr Platz "
   "hat. „Standard-Layout“ räumt auf, wenn du Fenster verschoben hast.",
   "F12 hides all side panels so the drawing gets more room. 'Default Layout' tidies up after you moved windows.")
_g("reduce_effects", G, "Effekte reduzieren", "Effekte reduzieren", "Reduce effects", "Schaltet Glanz und Glas-Effekte ab.",
   "Turns off gloss and glass effects.", "Auf schwachen Rechnern oder bei Remote-Zugriff läuft AxolBeam damit flüssiger.",
   "On weak computers or remote access AxolBeam runs more smoothly with this.")
_g("mode_fx", G, "Modus-Effekte auf der Arbeitsfläche", "Modus-Effekte auf der Arbeitsfläche", "Mode effects on the work area",
   "Zeigt auf der Fläche, was die Ebene tut.", "Shows on the canvas what the layer does.",
   "Linie schneidet mit hellem Kern und laufendem Lichtpunkt (bei wenig Leistung nur dünn geritzt), Füllen zeigt ein feines Zeilenmuster. Aus = nur die Ebenenfarbe wie bisher.",
   "A line cuts with a bright core and a running spark (thin when the power is low, i.e. scoring), Fill shows a fine line pattern. Off = plain layer colour as before.")
_g("language", G, "Language|English|Deutsch", "Sprache", "Language", "Schaltet zwischen Deutsch und Englisch.",
   "Switches between German and English.", "Menü, Karten und Dialoge wechseln sofort. Fachwörter wie G-Code oder Kerf "
   "bleiben in beiden Sprachen gleich.", "Menus, cards and dialogs switch immediately. Technical terms like G-code or "
   "Kerf stay the same in both languages.")
_g("toolbars", G, "Main|Numeric Edits|Creation Tools|Text Options|Modifiers|Color Palette|Docking|Tool Options|Modes|"
   "Arrange|Haupt|Zahlenfelder|Zeichenwerkzeuge|Textoptionen|Modifikatoren|Farbpalette|Modi",
   "Werkzeugleisten", "Toolbars", "Die Leisten mit Werkzeugen, Zahlenfeldern, Farben und Textoptionen.",
   "The bars with tools, numeric fields, colors and text options.",
   "Zeichenwerkzeuge, Farbpalette und Zahlenfelder lassen sich im Menü Fenster ein- oder ausblenden. „Zahlenfelder“ zeigen Lage, Größe und Drehung der "
   "Auswahl; „Farbpalette“ legt die Auswahl auf eine Ebene; T1 und T2 sind Werkzeugebenen, die nie gelasert werden.",
   "Creation Tools, Color Palette and Numeric Edits can be shown or hidden in the Window menu. 'Numeric Edits' show position, size and rotation of the "
   "selection; 'Color Palette' puts the selection on a layer; T1 and T2 are tool layers that are never lasered.")
_g("art_library", G, "Art Library", "Formenbibliothek", "Art Library", "Eigene Sammlung wiederverwendbarer Formen.",
   "Your own collection of reusable shapes.", "Auswahl hinzufügen, per Doppelklick einfügen; .lbart-Dateien "
   "lassen sich importieren.", "Add a selection, insert it by double-click; .lbart files can be imported.")
_g("pages", G, "Pages", "Seiten", "Pages", "Mehrere Seiten in einem Projekt.", "Several pages in one project.",
   "Du kannst Seiten anlegen, kopieren, löschen und umbenennen. Praktisch, wenn ein Projekt aus mehreren Platten "
   "besteht (z. B. 3 A3-Platten).", "You can add, copy, delete and rename pages. Handy when a project consists of "
   "several sheets (e.g. 3 A3 sheets).")
_g("variable_text", G, "Variable Text|Serial Number|Date/Time|Merge|CSV|Cut Setting", "Variabler Text", "Variable Text",
   "Text, der sich bei jedem Auftrag ändert (Seriennummer, Datum, CSV).",
   "Text that changes with each job (serial number, date, CSV).",
   "Beispiel: 100 Schilder mit laufender Nummer 0001, 0002 ... oder Namen aus einer CSV-Tabelle. Zähler vor/zurück "
   "stellst du im Fenster ein.", "Example: 100 tags with running numbers 0001, 0002 ... or names from a CSV table. "
   "Step the counter forward/back in the window.")
_g("file_list", G, "File List|File List...|Dateiliste", "Dateiliste", "File List", "Dateien auf der Steuerung (SD-Karte).",
   "Files on the controller (SD card).", "Nur sinnvoll, wenn dein Laser eine SD-Karte hat und die Firmware sie anbietet.",
   "Only useful if your laser has an SD card and the firmware offers it.")
_g("settings", G, "Settings...|Settings", "Einstellungen", "Settings",
   "Programm-Einstellungen: Editor, Einheiten, Anzeige, Import/Export, Kamera.",
   "Program settings: editor, units, display, import/export, camera.", "Hier stellst du auch Raster und "
   "Auto-Speichern ein. Gerätewerte stehen dagegen in den Geräteeinstellungen.",
   "Here you also set grid and auto-save. Device values instead live in the device settings.")
_g("hotkeys", G, "Edit Hotkeys...", "Tastenkürzel bearbeiten", "Edit Hotkeys", "Ändert jedes Tastenkürzel.", "Changes any keyboard shortcut.",
   "Doppelte Belegungen werden angezeigt, damit nichts kollidiert.", "Duplicate assignments are shown so nothing collides.")

# ============================================================================ Karte Ebenen / Schnitteinstellungen
G = "Karte Ebenen"
_g("layers", G, "Cuts / Layers|Cuts|Layers|Ebenen|Schnitte / Ebenen", "Ebenen (Schnitte / Ebenen)", "Layers (Cuts / Layers)",
   "Jede Farbe ist eine Ebene mit eigenen Laserwerten.", "Each color is a layer with its own laser values.",
   "Eine Ebene bündelt Modus, Geschwindigkeit, Leistung und Durchgänge. Beispiel: Rot = Schneiden mit hoher "
   "Leistung, Blau = Gravieren mit wenig Leistung. Doppelklick öffnet die ausführlichen Einstellungen.",
   "A layer bundles mode, speed, power and passes. Example: red = cut with high power, blue = engrave with low power. "
   "Double-click opens the detailed settings.")
_g("mode", G, "Mode|Modus|Line|Fill|Offset Fill|Image|Schneiden|Linie (Gravur)|Linie (gravieren)|Fläche (gravieren)|Offset Fill (gravieren)|Bild",
   "Modus (Linie, Fläche, Offset Fill, Bild)", "Mode (Line, Fill, Offset Fill, Image)",
   "Legt fest, wie die Formen einer Ebene gelasert werden.", "Defines how the shapes of a layer are lasered.",
   "Linie: der Laser fährt nur den Umriss ab (Schneiden oder Linie gravieren). Fläche (Fill): die Form wird zeilenweise "
   "ausgefüllt, wie ein Druckerkopf. Offset Fill füllt in Ringen von außen nach innen. Bild: ein Foto wird in "
   "Graustufen graviert.",
   "Line: the laser follows only the outline (cut or engrave a line). Fill: the shape is filled line by line, like a printer "
   "head. Offset Fill fills in rings from outside to inside. Image: a photo is engraved in grayscale.")
_g("speed", G, "Speed|Geschwindigkeit|Geschwindigkeit (mm/min)|Adjust Speed", "Geschwindigkeit", "Speed",
   "Wie schnell der Kopf beim Lasern fährt (mm/min oder mm/s).", "How fast the head moves while lasering (mm/min or mm/s).",
   "Langsamer heißt: mehr Energie pro Millimeter, also tiefer und dunkler. Beispiel: 3 mm Pappel schneidest du "
   "langsamer als 3 mm Pappelsperrholz leicht gravierst. 60 mm/min = 1 mm/s.",
   "Slower means more energy per millimetre, so deeper and darker. Example: cutting 3 mm poplar is slower than lightly "
   "engraving it. 60 mm/min = 1 mm/s.")
_g("power", G, "Power|Power Max (%)|Power Min (%)|Leistung|Adjust Power|Leistungsskala", "Power Min / Power Max (Leistung)",
   "Power Min / Power Max", "Laserleistung in Prozent der Maximalleistung.", "Laser power in percent of maximum.",
   "Power Max ist die Leistung bei voller Fahrt; Power Min ist die Untergrenze, die der Laser in Kurven und beim "
   "Beschleunigen nicht unterschreitet (bei GRBL im dynamischen Modus M4 wird die Leistung mit der Geschwindigkeit "
   "skaliert). Zu viel Leistung verkohlt, zu wenig schneidet nicht durch.",
   "Power Max is the power at full speed; Power Min is the lower limit the laser does not go under in corners and while "
   "accelerating (with GRBL dynamic mode M4 power scales with speed). Too much power chars, too little does not cut through.")
_g("passes", G, "Passes|Durchgänge|Z step per pass", "Durchgänge (Passes)", "Passes",
   "Wie oft derselbe Weg gelasert wird.", "How often the same path is lasered.",
   "Dickes Holz schneidest du oft in zwei oder drei Durchgängen mit weniger Leistung - das brennt weniger. Mit "
   "„Z-Schritt je Durchgang“ fährt der Tisch oder Kopf bei jedem Durchgang ein Stück tiefer (nur mit Z-Achse).",
   "Thick wood is often cut in two or three passes with less power - it burns less. With 'Z step per pass' the table or "
   "head moves a bit deeper each pass (only with a Z axis).")
_g("line_interval", G, "Line Interval|Linienabstand (mm)|Interval|DPI", "Linienabstand (Line Interval)", "Line Interval",
   "Abstand der Gravurzeilen in Millimetern.", "Spacing of the engraving lines in millimetres.",
   "Kleiner Abstand = dichtere, dunklere Gravur, aber längere Dauer. 0,1 mm entspricht 254 DPI. Der Intervalltest "
   "zeigt, welcher Abstand bei deinem Material und Fokus noch sauber aussieht.",
   "Smaller spacing = denser, darker engraving but longer time. 0.1 mm equals 254 DPI. The interval test shows which "
   "spacing still looks clean for your material and focus.")
_g("bidirectional", G, "Bi-directional fill|Füllung in beide Richtungen|Scan-Offset-Kurve", "Beide Richtungen füllen", "Bi-directional fill",
   "Gravur in Hin- und Rückzeile statt immer in einer Richtung.", "Engraving on both forward and return lines.",
   "Spart etwa die halbe Zeit. Weil der Laser etwas nachläuft, sind Hin- und Rückzeilen leicht versetzt; das "
   "gleicht der Scan-Offset (Versatz je Tempo) aus, den der Einrichtungsassistent misst.",
   "Saves about half the time. Since the laser lags a bit, forward and return lines are slightly shifted; the scan "
   "offset (shift per speed) compensates, which the setup wizard measures.")
_g("from_thickness", G, "Werte aus Plattenstärke|Material|Stärke|Materialwerte|Materialwerte...|Material Test...",
   "Materialwerte aus Plattenstärke", "Material values from thickness",
   "Füllt Ebenenwerte aus der Materialbibliothek anhand der Stärke.", "Fills layer values from the material library by thickness.",
   "Du wählst Material und Stärke, AxolBeam setzt Geschwindigkeit, Leistung und Durchgänge. Die Werte stammen aus "
   "deiner eigenen Materialbibliothek (Materialtest) - Standardwerte gibt es nicht, weil jeder Laser anders ist.",
   "You pick material and thickness, AxolBeam sets speed, power and passes. The values come from your own material "
   "library (material test) - there are no defaults because every laser is different.")
_g("output", G, "Output|Ausgabe|Output (Ausgabe)", "Ausgabe an/aus", "Output on/off",
   "Schaltet eine Ebene vom Auftrag ab, ohne sie zu löschen.", "Excludes a layer from the job without deleting it.",
   "Praktisch, um nur das Gravieren oder nur das Schneiden zu fahren. Ebenen T1 und T2 werden nie gelasert.",
   "Handy to run only the engraving or only the cutting. Layers T1 and T2 are never lasered.")
_g("cut_settings", G, "Cut Setting|Cut Settings Editor|Cut Settings Editor...|Schnitteinstellungen", "Schnitteinstellungen", "Cut Settings Editor",
   "Alle Werte einer Ebene im Detail.", "All values of a layer in detail.",
   "Hier stehen Geschwindigkeit, Leistung, Durchgänge, Z-Schritt, Linienabstand, Überschnitt, Haltestege, Air Assist "
   "und mehr. Wenn du etwas nicht kennst, lass den Standard stehen; die Karte Ebenen zeigt die wichtigsten Werte.",
   "Speed, power, passes, Z step, line interval, overcut, tabs, air assist and more live here. If you are unsure, "
   "keep the default; the layer card shows the most important values.")
_g("overcut", G, "Overcut|Überschnitt", "Überschnitt (Overcut)", "Overcut", "Der Schnitt läuft ein Stück über den Startpunkt hinaus.",
   "The cut runs a bit beyond the start point.",
   "Verhindert, dass an der Stelle, wo ein Kreis anfängt und aufhört, ein kleiner Steg stehen bleibt. Typisch 0,2–1 mm.",
   "Prevents a tiny bridge at the spot where a circle starts and ends. Typically 0.2–1 mm.")
_g("kerf", G, "Kerf|Kerf-Test...|Schnittfuge|Schnittfugen-Test...", "Kerf (Schnittfuge)", "Kerf", "Die Breite des Materials, das der Laserstrahl wegbrennt.",
   "The width of material the laser beam burns away.",
   "Typisch 0,1–0,2 mm. Bei Steckverbindungen wichtig: Ein Zapfen, der exakt 3,00 mm breit gezeichnet ist, wird "
   "etwas schmaler, das Loch etwas breiter. Der Kerf-Test brennt eine Probe, an der du das tatsächliche Maß abliest "
   "(Passmaß).",
   "Typically 0.1–0.2 mm. Important for slot joints: a tab drawn exactly 3.00 mm wide ends up slightly narrower, the hole "
   "slightly wider. The kerf test burns a sample from which you read the actual size (fit allowance).")
_g("passmass", G, "Passmaß|Fit allowance|clear", "Passmaß", "Fit allowance", "Das Spiel zwischen Zapfen und Loch bei Steckverbindungen.",
   "The clearance between tab and hole in slot joints.",
   "Wird aus Kerf und Holzdicke bestimmt, am echten Holz geprüft und dann in der Zeichnung berücksichtigt. Zu eng: "
   "lässt sich nicht stecken; zu locker: wackelt.",
   "Determined from kerf and wood thickness, checked on real wood, then used in the drawing. Too tight: will not fit; "
   "too loose: wobbles.")
_g("air_assist", G, "Air Assist|Air-Assist", "Air Assist", "Air Assist", "Blasluft an der Düse, die Rauch und Flammen wegbläst.",
   "Blown air at the nozzle that blows away smoke and flames.",
   "Mit Air Assist wird der Schnitt sauberer und heller, die Flamme am Holz erstickt. AxolBeam schaltet es über "
   "M7/M8 (Luft ein) und M9 (aus). Beim Gravieren reicht oft weniger Luft als beim Schneiden.",
   "With air assist the cut is cleaner and lighter, the flame on the wood is suppressed. AxolBeam switches it via "
   "M7/M8 (air on) and M9 (off). Engraving often needs less air than cutting.")
_g("tabs_cut", G, "Tab Generation|Tab Size|Tabs Per Shape|Tab Pulse Width|Tabs / Bridges", "Stege (Tabs / Bridges) in den Schnitteinstellungen",
   "Tabs in cut settings", "Kleine ungeschnittene Stellen, die das Teil halten.", "Small uncut spots that hold the part.",
   "Anzahl pro Form und Breite stellst du ein; die Impulsbreite bestimmt, wie weit der Laser an der Stelle noch "
   "angeritzt wird. Die Stege brichst du später mit einem Messer durch.",
   "You set the number per shape and width; the pulse width decides how far the laser still scores there. "
   "You cut the bridges later with a knife.")
_g("scan_angle", G, "Cross-hatch|Angle|Scan Angle|Crosshatch", "Füllwinkel / Kreuzschraffur", "Fill angle / cross-hatch",
   "Richtung der Gravurzeilen.", "Direction of the engraving lines.",
   "Bei Holz sieht die Gravur gleichmäßiger aus, wenn die Zeilen quer zur Maserung laufen. Kreuzschraffur fährt "
   "zwei Richtungen übereinander für dunklere Flächen.",
   "On wood the engraving looks more even when lines run across the grain. Cross-hatch runs two directions over each other "
   "for darker areas.")
_g("image_settings", G, "Gamma|Brightness|Contrast|Enhance Radius|Enhance Amount|Enhance Denoise|Threshold|Exposure|Dither|Dithering|"
   "Helligkeit|Kontrast|Schärfung Radius|Schärfung Stärke|Schärfung Entrauschen|Belichtung", "Bild-Einstellungen",
   "Image settings", "Helligkeit, Kontrast, Gamma und Schärfung für Bildgravur.", "Brightness, contrast, gamma and sharpening for image engraving.",
   "Gamma hellt Mitteltöne auf oder dunkelt sie ab, ohne Schwarz und Weiß zu verschieben. Schärfung hebt Kanten "
   "hervor; Entrauschen glättet Körnung. Ein Probegravur auf Restholz spart Fehlversuche.",
   "Gamma lightens or darkens midtones without moving black and white. Sharpening emphasizes edges; denoise smooths grain. "
   "A trial engraving on scrap wood saves failed attempts.")

# ============================================================================ Karte Laser
G = "Karte Laser"
_g("laser_card", G, "Laser|Laserparameter|Laser Tools", "Karte Laser", "Laser card",
   "Verbinden, Rahmen, Start, Pause, Stop.", "Connect, frame, start, pause, stop.",
   "Hier läuft der Auftrag. Reihenfolge, die sich bewährt: Verbinden, Nullpunkt prüfen, Rahmen fahren, Vorschau, "
   "dann Start. Der rote Stop-Knopf hält den Kopf sofort an.",
   "This is where the job runs. A proven order: connect, check the origin, run the frame, preview, then start. "
   "The red Stop button halts the head at once.")
_g("connect", G, "Connect|Verbinden|Disconnected|Getrennt|Connected", "Verbinden", "Connect", "Baut die Verbindung zum Laser (USB-COM oder Pi) auf.",
   "Establishes the connection to the laser (USB COM or Pi).",
   "AxolBeam spricht mit der Steuerung (GRBL) über eine serielle Schnittstelle (COM-Port). Beim Verbinden werden "
   "Firmware und Einstellungen gelesen. Der Laser bewegt sich dabei nicht.",
   "AxolBeam talks to the controller (GRBL) via a serial port (COM port). On connect, firmware and settings are read. "
   "The laser does not move.")
_g("start_job", G, "Start|Pause|Stop|Resume", "Start / Pause / Stop", "Start / Pause / Stop",
   "Startet den Auftrag, hält ihn an oder bricht ihn ab.", "Starts the job, holds it or aborts it.",
   "Pause hält den Kopf an (der Laser geht aus) und lässt sich fortsetzen. Stop bricht ab; danach kannst du über "
   "„Unterbrochenen Auftrag fortsetzen“ an der Abbruchstelle weitermachen.",
   "Pause holds the head (laser goes off) and can be resumed. Stop aborts; afterwards you can continue at the point of "
   "interruption via 'Resume interrupted job'.")
_g("frame", G, "Frame|Rahmen|Rahmen (Rechteck)|Rahmen (Umriss)", "Rahmen (Frame)", "Frame", "Fährt den Umriss des Auftrags ab, der Laser bleibt dabei aus.",
   "Traces the outline of the job; the laser stays off.",
   "So siehst du vorher, ob die Arbeit aufs Material passt. Es gibt zwei Arten: Rechteck (Hüllrechteck) und Umriss "
   "(Gummiband-Umriss, enger). Der Kopf bewegt sich wirklich, der Laser bleibt aus. Ausnahme: Ist beim Gerät „Laser beim "
   "Rahmen an“ gewählt oder hältst du beim Klick Umschalt gedrückt, leuchtet er schwach mit, damit du den Rahmen auf dem "
   "Material siehst. Dann Schutzbrille tragen.",
   "This shows beforehand whether the work fits the material. Two kinds: rectangle (bounding box) and outline (rubber band, "
   "tighter). The head really moves, the laser stays off. Exception: with 'Laser On When Framing' set for the device, or "
   "with Shift held while clicking, it glows weakly so you see the frame on the material. Wear safety glasses then.")
_g("homing", G, "Home|Referenzfahrt|Referenz|Homing|Home sicher|Homefahrt", "Referenzfahrt (Homing)", "Homing",
   "Der Kopf fährt zu den Endschaltern und kennt danach seine absolute Position.",
   "The head travels to the limit switches and then knows its absolute position.",
   "Ohne Homing weiß die Steuerung nicht, wo der Kopf steht - nach jedem Einschalten ist die Position „0“, egal "
   "wo er gerade ist. Mit Homing ($H) stimmt der Maschinen-Nullpunkt (Bett-Ecke) und „Absolute Koordinaten“ sind "
   "verlässlich. Fahrt dauert einige Sekunden; Hände weg vom Gerät. „Home sicher“ hebt vorher Z an.",
   "Without homing the controller does not know where the head is - after every power-on position is '0' wherever it "
   "stands. With homing ($H) the machine origin (bed corner) is right and absolute coordinates are reliable. It takes a few "
   "seconds; keep hands away. 'Home safe' lifts Z first.")
_g("go_origin", G, "Zum Nullpunkt|Go to Origin|Nach Ende zum Nullpunkt fahren|Return to Origin", "Zum Nullpunkt fahren", "Go to origin",
   "Fährt den Kopf zum Nullpunkt des Auftrags oder der Maschine.", "Moves the head to the job or machine origin.",
   "Praktisch nach einem Auftrag, damit der Kopf nicht mitten im Werkstück stehen bleibt.",
   "Handy after a job so the head does not stay in the middle of the workpiece.")
_g("start_from", G, "Start From|Start von:|Absolute Coords|User Origin|Current Position|Absolute Koordinaten|Benutzer-Nullpunkt|Aktuelle Position",
   "Start von (Start From)", "Start From", "Bestimmt, woher der Auftrag seinen Nullpunkt nimmt.", "Defines where the job takes its origin from.",
   "Absolute Coords: die Zeichnung liegt genau da, wo sie auf der Platte gezeichnet ist (braucht Homing). "
   "User Origin: du setzt einen eigenen Nullpunkt auf dem Material. Current Position: der Kopf steht dort, wo "
   "das Werkstück beginnen soll - gut, wenn das Material an beliebiger Stelle liegt.",
   "Absolute Coords: the drawing sits exactly where it is drawn on the bed (needs homing). User Origin: you set your own "
   "origin on the material. Current Position: the head stands where the workpiece should begin - good when the material "
   "lies anywhere.")
_g("job_origin", G, "Job Origin|Auftragsnullpunkt|Nullpunkt der Auswahl nutzen|Use Selection Origin", "Auftragsnullpunkt (Job Origin)", "Job Origin",
   "Welcher Punkt der Arbeit am Kopf liegt: Ecke, Mitte oder Kantenmitte.", "Which point of the work sits at the head: corner, center or edge middle.",
   "Beispiel: Du stellst den Kopf auf die linke untere Ecke des Materials und wählst „unten links“ - dann beginnt "
   "die Zeichnung genau dort. Bei „Absolute Coords“ gilt der Punkt nicht.",
   "Example: you put the head on the lower-left corner of the material and choose 'bottom left' - the drawing then starts "
   "exactly there. With 'Absolute Coords' this point does not apply.")
_g("origin", G, "Nullpunkt|Nullpunkt setzen|Nullpunkt löschen|Set Origin|Clear Origin|Ab Maschinen-Nullpunkt verfahren|Machine Origin|Work Origin|Origin|Ursprung",
   "Nullpunkt (Origin)", "Origin", "Der Bezugspunkt, von dem aus alle Koordinaten gezählt werden.", "The reference point all coordinates are counted from.",
   "Der Maschinen-Nullpunkt liegt fest an einem Endschalter (meist Bett-Ecke). Der Arbeits-Nullpunkt (Work Origin / "
   "G54) ist deiner: Du setzt ihn auf eine Ecke des Materials. „Löschen“ geht zurück zum Maschinen-Nullpunkt.",
   "The machine origin is fixed at a limit switch (usually a bed corner). The work origin (G54) is yours: you set it on "
   "a corner of the material. 'Clear' goes back to the machine origin.")
_g("endpoint", G, "Endposition festlegen|Set End Position|Finish Position", "Endposition", "Finish position", "Wohin der Kopf nach dem Auftrag fährt.",
   "Where the head goes after the job.", "Zum Beispiel an die Vorderkante, damit du das Werkstück gut entnehmen kannst.",
   "For example the front edge so you can take out the workpiece easily.")
_g("last_position", G, "Show Last Position|Letzte Position zeigen|Set Start Point|Startpunkt setzen", "Letzte Position / Startpunkt", "Last position / start point",
   "Zeigt, wo der letzte Auftrag endete, oder setzt den Startpunkt.", "Shows where the last job ended, or sets the start point.",
   "Der Startpunkt entscheidet, bei welcher Ecke einer geschlossenen Form der Laser beginnt - bei Holz nimmst du "
   "eine unauffällige Ecke.", "The start point decides at which corner of a closed shape the laser begins - on wood "
   "pick an inconspicuous corner.")
_g("cut_selected", G, "Cut Selected Graphics|Nur Auswahl schneiden|Use Selection Origin", "Nur Auswahl schneiden", "Cut selected graphics only",
   "Lasert nur die gewählten Formen.", "Lasers only the selected shapes.", "Gut zum Nachschneiden einzelner Teile, "
   "ohne das ganze Projekt zu fahren.", "Good for re-cutting single parts without running the whole project.")
_g("optimization", G, "Optimization Settings...|Optimierungseinstellungen|Optimierungseinstellungen...|Schnittweg optimieren|Doppelte Linien entfernen|Order by Layer|Cut Inner Shapes First|Enable Optimization and output re-ordering|Optimize Selected Shapes...",
   "Optimierung", "Optimization", "Ordnet die Schnitte so, dass der Kopf wenig leer fährt und Innenteile zuerst fallen.",
   "Orders the cuts so the head travels little empty and inner parts go first.",
   "„Innere Formen zuerst“ ist wichtig: Schneidest du erst den Außenrand, kann sich das Teil bewegen, bevor das "
   "Loch drin ist. „Doppelte Linien entfernen“ verhindert Doppelschnitt.",
   "'Cut inner shapes first' matters: if you cut the outer edge first, the part can move before the hole inside is cut. "
   "'Remove duplicate lines' avoids double cutting.")
_g("power_limit", G, "Leistungsgrenze|Power Limit|S max|S max ($30)", "Leistungsgrenze (S max)", "Power limit (S max)", "Höchster Wert, den die Steuerung als 100 % ansieht.",
   "Highest value the controller treats as 100 %.", "In GRBL heißt die Einstellung $30. Üblich ist 1000; stimmt "
   "der Wert nicht mit der Steuerung überein, ist die Leistung falsch skaliert. Die Leistungsgrenze schützt zusätzlich "
   "den Laser, weil du keinen Wert darüber einstellen kannst.",
   "In GRBL the setting is $30. 1000 is common; if the value does not match the controller, power is scaled wrongly. "
   "The limit also protects the laser since you cannot set a value above it.")
_g("no_go_zones", G, "Sperrzonen|Sperrzonen …|No-go zones|No-go zones …", "Sperrzonen", "No-go zones",
   "Stellen auf dem Bett, durch die kein Auftrag fahren oder brennen darf.", "Places on the bed no job may move or burn through.",
   "Zeichne ein Rechteck über die Klemme, wähle Laserwerkzeuge › Sperrzonen und dort „Aus Auswahl“. Führt ein Auftrag, ein Rahmen "
   "oder ein Testmuster hindurch, startet er nicht. Auch die Pfeile und gezielte Fahrten halten davor an. Bei der Homefahrt und bei Befehlen in der Konsole gilt das nicht.",
   "Draw a rectangle over the clamp, choose Laser Tools › No-go zones and there “From selection”. A job, a frame or a test pattern "
   "that goes through it does not start. The arrows and moves to a target stop before it too. It does not apply during homing or to console commands.")
_g("device_profile", G, "Devices|Devices...|Geräte|Geräte...|Profil|Device Settings...|Geräteeinstellungen|Geräteeinstellungen...|Machine Settings...|Maschineneinstellungen|Maschineneinstellungen...",
   "Gerät / Profil", "Device / profile", "Das gespeicherte Profil deines Lasers: Größe, Firmware, Grenzen.", "The saved profile of your laser: size, firmware, limits.",
   "Ein Gerät ist eine Sammlung der Werte deines Lasers (z. B. „Mein Diodenlaser, 400 × 400 mm“). Mit mehreren Lasern wechselst "
   "du hier das Profil. Falsche Werte (Höchstgeschwindigkeit, Beschleunigung, Laser-Modus, Soft-Limits) können den "
   "Laser beschädigen - nur ändern, wenn du weißt, was sie tun.",
   "A device is a collection of your laser's values (e.g. 'My diode laser, 400 × 400 mm'). With several lasers you switch the profile "
   "here. Wrong values (maximum speed, acceleration, laser mode, soft limits) can damage the laser - change them only if "
   "you know what they do.")
_g("job_options", G, "Auftragsoptionen|Job Options", "Auftragsoptionen", "Job options", "Bündel von Zusatzoptionen für den Start.", "Bundle of extra options for starting.",
   "Dazu zählen Optimierung, Rückfahrt zum Nullpunkt und Entfernen doppelter Linien.", "Includes optimization, return to origin and removal of duplicate lines.")
_g("custom_gcode", G, "Custom GCode und Zusatzgeräte...|Eigener G-Code und Zusatzgeräte...|Eigener G-Code und Zusatzgeräte|Custom GCode|Macros|Makros", "Eigener G-Code, Zusatzgeräte und Makros",
   "Custom G-code, extra devices and macros", "Eigene Befehle vor/nach dem Auftrag und eigene Knöpfe.", "Your own commands before/after a job and your own buttons.",
   "Makros sind Knöpfe, die einzelne G-Code-Zeilen schicken, z. B. „Z anheben 20 mm“. Rechtsklick bearbeitet sie. "
   "Vorsicht: Ein Makro kann den Kopf bewegen oder den Laser einschalten.",
   "Macros are buttons that send single G-code lines, e.g. 'Raise Z 20 mm'. Right-click edits them. Caution: a macro can move "
   "the head or switch the laser on.")

# ============================================================================ Z-Achse / Fokus
G = "Z-Achse und Fokus"
_g("focus", G, "Focus|Fokus|Focus Z|Z-Fokus|Focus Test...|Fokustest...|Fokustest", "Fokus", "Focus", "Der Abstand, bei dem der Laserstrahl am schärfsten gebündelt ist.",
   "The distance at which the laser beam is focused sharpest.",
   "Im Fokus ist der Strahlfleck am kleinsten und schneidet am besten. Ein Fokustest brennt Linien in verschiedenen "
   "Höhen; die dünnste Linie zeigt den besten Abstand. Zu hoch oder zu tief: breite, schwache Linie.",
   "At focus the beam spot is smallest and cuts best. A focus test burns lines at different heights; the thinnest line "
   "shows the best distance. Too high or too low: a wide, weak line.")
_g("z_reference", G, "Z-Bezug|Z reference|Taststift (antasten)|Fester Z-Bezug (ohne Taststift)|Bett-Null hier setzen|Antasten|Probe|Referenz: keine gültige Messung|Vor jedem Start neu antasten|Z automatisch (Schneiden tiefer, je Durchgang tiefer)",
   "Z-Bezug und Antasten", "Z reference and probing", "Legt fest, wie AxolBeam die Höhe des Materials ermittelt.", "Defines how AxolBeam determines the material height.",
   "Mit Taststift (Antasten) fährt Z langsam nach unten, bis die Düse die Oberfläche berührt; so kennt AxolBeam die "
   "Materialhöhe und stellt den Fokus automatisch ein. „Bett-Null“ ist die Höhe der leeren Platte, aus der die "
   "Materialstärke berechnet wird. Ohne Taststift gilt ein fester Wert, den du selbst misst.",
   "With probe (probing), Z moves slowly down until the nozzle touches the surface; AxolBeam thus knows the material height "
   "and sets the focus automatically. 'Bed zero' is the height of the empty bed from which thickness is computed. "
   "Without a probe a fixed value applies that you measure yourself.")
_g("z_height", G, "Z-Höhe messen|Measure Z|Z-Höhe|Z Offset|Z-Versatz|Plattenstärke", "Z-Höhe messen", "Measure Z height", "Misst per Antasten die Oberfläche des Materials.",
   "Measures the surface of the material by probing.", "Der Kopf fährt nach unten und stoppt bei Kontakt. Aus Bett-Null "
   "und Messwert ergibt sich die Plattenstärke, aus der dann Fokus und Materialwerte folgen.",
   "The head moves down and stops on contact. From bed zero and the measured value the sheet thickness follows, which then "
   "gives focus and material values.")
_g("jog", G, "Move|Bewegen|Jog|Dauerfahrt|Continuous Jog|Abstand|Z-Abstand|Z-Geschwindigkeit|Z ↑|Z ↓|Go|Position holen|Zur Position  X|Gespeicherte Positionen",
   "Bewegen (Jog)", "Move (Jog)", "Fährt den Kopf von Hand in Schritten oder dauernd.", "Moves the head by hand in steps or continuously.",
   "Die Pfeile bewegen X und Y um den eingestellten Abstand, Z ↑/↓ die Höhe. Bei „Dauerfahrt“ fährt der Kopf, solange du "
   "drückst. Gespeicherte Positionen sind Lesezeichen wie „Foto-Position“. Der Kopf bewegt sich wirklich; Stop hält ihn an.",
   "The arrows move X and Y by the set distance, Z ↑/↓ the height. In 'Continuous Jog' the head moves while you press. "
   "Saved positions are bookmarks like 'photo position'. The head really moves; Stop halts it.")
_g("fire", G, "Fire|Feuer|Fire (low power)|Pilotlaser", "Feuer / Pilotlaser", "Fire / pilot laser", "Schaltet den Laser kurz mit sehr wenig Leistung ein, um die Stelle zu sehen.",
   "Briefly turns the laser on at very low power to see the spot.", "Bei Diodenlasern ist das ein dünner Punkt, der "
   "zeigt, wo geschnitten wird. Schutzbrille tragen und nichts Brennbares darunter legen: Auch niedrige Leistung "
   "kann Papier oder Holz markieren.", "On diode lasers this is a thin dot that shows where it will cut. "
   "Wear safety glasses and keep flammables away: even low power can mark paper or wood.")
_g("during_job", G, "Während des Auftrags|Geschwindigkeit anpassen|Leistung anpassen|Override|Overrides", "Während des Auftrags (Overrides)", "During the job (overrides)",
   "Passt Tempo und Leistung eines laufenden Auftrags in Prozent an.", "Adjusts speed and power of a running job in percent.",
   "Beispiel: Der Schnitt geht nicht ganz durch: Leistung auf 110 % stellen, ohne neu zu starten. Der Eingriff gilt nur "
   "für diesen Lauf.", "Example: the cut does not go through: set power to 110 % without restarting. The change applies "
   "to this run only.")
_g("console", G, "Console|Konsole", "Konsole", "Console", "Zeigt die Gespräche mit der Steuerung und nimmt eigene G-Code-Zeilen entgegen.",
   "Shows the conversation with the controller and accepts your own G-code lines.", "Der Verlauf zeigt gesendete Befehle und "
   "Antworten („ok“, „error:…“). Eigene Eingaben nur, wenn du weißt, was sie tun: Befehle werden sofort ausgeführt.",
   "The history shows sent commands and replies ('ok', 'error:…'). Enter your own lines only if you know what they do: "
   "commands run immediately.")
_g("grbl", G, "GRBL|grbl|$$|$H|$HZ|$30|$130", "GRBL", "GRBL", "Die weit verbreitete freie Steuerungs-Firmware für Laser und Fräsen.",
   "The widely used free controller firmware for lasers and mills.", "AxolBeam spricht GRBL: Befehle wie G1 X10 F1000 "
   "oder $$ (alle Einstellungen anzeigen). Werte wie $30 (S max), $130 (Maximalweg X) oder $22 (Homing) legen "
   "Verhalten und Grenzen deiner Steuerung fest.", "AxolBeam speaks GRBL: commands like G1 X10 F1000 or $$ (show all "
   "settings). Values like $30 (S max), $130 (max travel X) or $22 (homing) define the behavior and limits of your controller.")
_g("gcode", G, "G-code|G-Code|GCode|Custom GCode", "G-Code", "G-code", "Die Befehlssprache, mit der der Laser gesteuert wird.", "The command language that drives the laser.",
   "Jede Zeile ist ein Befehl: G0 = Eilgang (ohne Laser), G1 = Arbeitsfahrt, M3/M4 = Laser ein, M5 = aus, S = Leistung, F = Tempo. "
   "AxolBeam erzeugt ihn aus deiner Zeichnung; du musst ihn nicht lesen können.",
   "Each line is a command: G0 = rapid move (laser off), G1 = working move, M3/M4 = laser on, M5 = off, S = power, F = speed. "
   "AxolBeam generates it from your drawing; you do not need to read it.")
_g("rapid", G, "Rapid|Eilgang|G0", "Eilgang (Rapid)", "Rapid move", "Schnelle Fahrt ohne Laser zwischen zwei Arbeitswegen.", "Fast travel without laser between two working paths.",
   "In der Vorschau werden Eilgänge dünn gezeichnet. Ihre Länge zählt zur Gesamtzeit; die Optimierung versucht sie klein zu halten.",
   "In the preview rapids are drawn thin. Their length counts toward total time; optimization tries to keep them short.")
_g("soft_limits", G, "Soft limits|Soft-Limits|Soft-Limits aus|$20", "Soft-Limits", "Soft limits", "Software-Grenzen: Der Kopf fährt nie über den eingestellten Bereich hinaus.",
   "Software limits: the head never moves beyond the set area.", "Bei GRBL $20. Sie verhindern, dass der Kopf gegen den "
   "Rahmen knallt - setzen aber ein funktionierendes Homing voraus.", "In GRBL $20. They prevent the head from hitting "
   "the frame - but require working homing.")
_g("steps_per_mm", G, "Steps per mm|Schritte pro mm|$100|$101", "Schritte pro mm", "Steps per mm", "Wie viele Motorschritte einen Millimeter ergeben.", "How many motor steps make one millimetre.",
   "Stimmt der Wert nicht, sind alle Maße falsch: Ein Quadrat von 100 mm wird z. B. 98 mm. Der Einrichtungsassistent "
   "prüft das mit einer Messfahrt.", "If the value is wrong, all dimensions are off: a 100 mm square becomes e.g. 98 mm. "
   "The setup wizard checks it with a measuring move.")
_g("step_loss", G, "Step loss|Schrittverlust|Schritte verloren|Geschwindigkeit (Assistent)", "Schrittverlust", "Step loss", "Der Motor verliert bei zu hohem Tempo Schritte, das Muster verrutscht.",
   "The motor loses steps at too high a speed, the pattern shifts.", "Der Assistent prüft X und Y getrennt. Nach jeder Fahrt vergleicht er den Schaltpunkt "
   "mit der Referenz. Ohne vollständige Messung gibt es keine Empfehlung.",
   "The wizard tests X and Y separately, comparing each switch position with its reference. "
   "Incomplete measurements produce no recommendation.")
_g("limit_switch", G, "Limit switch|Endschalter|Hard Limits|$21", "Endschalter (Limit Switches)", "Limit switches", "Kleine Taster, die der Kopf beim Homing berührt.", "Small switches the head touches while homing.",
   "Sie legen die Ecke fest, in der der Maschinen-Nullpunkt liegt. Ohne Endschalter bleibt Homing ($22 = 0) aus und du "
   "stellst den Kopf von Hand in die Ecke.", "They define the corner where the machine origin is. Without limit switches "
   "homing ($22 = 0) is off and you place the head by hand in the corner.")

# ============================================================================ Kameras
G = "Kameras und Overlays"
_g("cameras", G, "Cameras / Overlays|Kameras / Overlays|Camera Settings...|Kameraeinstellungen|Manage Cameras...|Kameras verwalten|Kamera hinzufügen|Kamera importieren|Camera View|Kameraansicht|Camera Live View...|Kamera-Livebild|Camera Live View",
   "Kameras und Overlays", "Cameras and overlays", "Kamerabild unter der Arbeitsfläche; Kameras verwalten und einstellen.", "Camera image under the workspace; manage and adjust cameras.",
   "Es gibt eine Übersichtskamera (schaut auf das ganze Bett) und eine Kopfkamera (am Laserkopf, schaut von nahem). "
   "Beim AxolBeam-Pi kann das Livebild für ein Foto kurz pausieren. AxolBeam fragt die höchste verfügbare "
   "MJPEG-Auflösung für Fotos, Kalibrierung und Markensuche ab. Fehlt diese Funktion, nutzt es ein neues "
   "Streambild. Prüfe nach einem Wechsel der Auflösung die Ausrichtung.",
   "There is an overview camera (looks at the whole bed) and a head camera (on the laser head, close-up). Live video may pause "
   "while the AxolBeam Pi captures a still. Photos, calibration and mark detection request the highest available "
   "MJPEG resolution. A fresh stream frame is used when full resolution is unavailable. Check alignment after "
   "a resolution change.")
_g("overlay", G, "Overlay|Update Overlay|Overlay aktualisieren|Adjust Overlay|Overlay anpassen|Overlay-Breite|Overlay-Höhe|X-Versatz|Y-Versatz|Deckkraft|Live|Nachzeichnen|Overlay Übersichtskamera|Overlay Kopfkamera|Default Overlay Image",
   "Overlay", "Overlay", "Ein Kamerafoto, das hinter deiner Zeichnung liegt.", "A camera photo lying behind your drawing.",
   "Mit „Overlay aktualisieren“ nimmt AxolBeam ein neues Bild. Damit es maßstäblich passt, muss die Kamera kalibriert "
   "sein (Linse und Ausrichtung). Mit der Deckkraft stellst du ein, wie stark das Foto durchscheint.",
   "'Update Overlay' takes a new image. To fit to scale the camera must be calibrated (lens and alignment). Opacity sets how "
   "strongly the photo shows through.")
_g("lens_calibration", G, "Calibrate Lens...|Linse kalibrieren|Calibrate Camera...|Kamera kalibrieren|Lens|Linse|Mirror Camera View|Nicht kalibriert|Bild aufnehmen (kalibriert)|Capture Image (Calibrated)",
   "Linse kalibrieren", "Calibrate lens", "Rechnet die Verzerrung (Tonne/Kissen) der Kameralinse heraus.", "Computes out the distortion (barrel/pincushion) of the camera lens.",
   "Weitwinkelkameras verbiegen gerade Linien. Du fotografierst ein Schachbrettmuster aus verschiedenen Winkeln, "
   "AxolBeam rechnet die Verzerrung heraus. Danach stimmen Maße im Kamerabild.",
   "Wide-angle cameras bend straight lines. You photograph a checkerboard from different angles and AxolBeam computes "
   "the distortion out. Afterwards dimensions in the camera image are correct.")
_g("camera_alignment", G, "Align to Workspace|Ausrichten|Kamera ausrichten|Alignment|Workspace Alignment|Arbeitsbereich-Ausrichtung|Kamerahöhe & Lage…|Camera Height|Kamerahöhe|Feature Width|Pattern Width|Fill Features",
   "Kamera ausrichten / Kamerahöhe", "Camera alignment / camera height", "Bringt Kamerabild und Arbeitsfläche zur Deckung.", "Brings camera image and workspace into register.",
   "Das sind zwei Schritte. Ausrichten (nur Übersichtskamera, Linse muss kalibriert sein): Der Laser brennt vier "
   "Passmarken, die Kamera findet sie, danach liegt das Bild deckungsgleich auf der Arbeitsfläche. Kamerahöhe & Lage "
   "(braucht Linse und Ausrichtung): AxolBeam berechnet, wo die Kamera hängt (Höhe, Neigung); erst damit stimmt das "
   "Bild auch bei dickerem Material und auf dem Wabengitter. Ist die Kamera verrutscht, beides wiederholen.",
   "These are two steps. Alignment (overview camera only, the lens must be calibrated): the laser burns four "
   "registration marks, the camera finds them, and the image then lies exactly on the work area. Camera height & "
   "position (needs lens and alignment): AxolBeam computes where the camera hangs (height, tilt); only then is the "
   "image right for thicker material and on the honeycomb. If the camera was knocked, repeat both.")
_g("head_camera", G, "Kopfkamera|Head Camera|Head Camera Overlay|Overlay Kopfkamera|Einzeln|Ausgewählt|Arbeitsbereich|Überlappung|Aufnahme|Schnappschuss|Darstellung|Schwarzweiß|Foto an aktueller Position|Auswahl scannen|Arbeitsfläche scannen|Konturen übernehmen|Kamerahöhe anfahren|Scan selection|Scan workspace|Trace outlines|Move Z to camera height", "Kopfkamera", "Head camera",
   "Eine Kamera am Laserkopf, die von nahem Fotos macht.", "A camera on the laser head taking close-up photos.",
   "Sie fährt das Werkstück ab und setzt viele Fotos zu einem scharfen Gesamtbild zusammen (mit Überlappung, damit "
   "keine Lücken entstehen). Zieh einen eigenen Rahmen direkt auf der Arbeitsfläche auf. Unter Darstellung wechselst du zwischen Farbe und Schwarzweiß. Kamerahöhe anfahren bewegt die Z-Achse vor jedem Foto und anschließend zurück.", "It scans over the workpiece and "
   "stitches many photos into one sharp overall image (with overlap so there are no gaps). Used for precise positioning "
   "and fiducial marks. Drag a custom frame on the workspace. Use Display to switch between color and black and white. Move Z to camera height moves the Z axis before each photo and back afterwards.")
_g("camera_settings", G, "Exposure|Belichtung|Automatisch|White Balance|Weißabgleich|Spiegeln|Vorschau-Bilder/s|Preview Quality|Camera|Overlay-Qualität|Auto", "Kameraeinstellungen", "Camera settings",
   "Belichtung, Fokus, Weißabgleich, Helligkeit, Kontrast.", "Exposure, focus, white balance, brightness, contrast.",
   "„Automatisch“ lässt die Kamera selbst regeln - für gleichmäßige Fotos kann ein fester Wert besser sein. "
   "„Spiegeln“ und Drehen korrigieren eine falsch eingebaute Kamera.", "'Auto' lets the camera regulate itself - for "
   "uniform photos a fixed value can be better. Mirror and rotate fix a camera mounted the wrong way.")
_g("detect_material", G, "Detect material|Material erkennen", "Material erkennen", "Detect material", "Findet auf dem Kamerabild die Umrisse des Werkstücks.", "Finds the outlines of the workpiece in the camera image.",
   "Praktisch bei unregelmäßigen Reststücken: AxolBeam erkennt die Kante, du platzierst das Design darauf.",
   "Handy for irregular scraps: AxolBeam recognizes the edge, you place the design on it.")
_g("fiducials", G, "Passmarken|Print and Cut|Print and Cut...|Print and Cut (Assistent)...|Camera Print Cut|Camera Print & Cut|Kamera Print & Cut|Kamera Drucken und Schneiden|Kreuz|Marken|Set First Target Position|Align Output",
   "Passmarken (Print and Cut)", "Fiducials (Print and Cut)", "Zwei oder drei Passmarken, mit denen Laser und Werkstück zur Deckung gebracht werden.",
   "Two or three registration marks used to bring laser and workpiece into register.",
   "Beispiel: Du hast ein bedrucktes Blatt und willst genau den Aufdruck ausschneiden. Du setzt Marken im Dokument; die "
   "Kopfkamera findet dieselben Passmarken auf dem Blatt, und AxolBeam dreht und verschiebt den Auftrag so, dass er passt.",
   "Example: you have a printed sheet and want to cut exactly along the print. You place marks in the document; the head "
   "camera finds the same registration marks on the sheet, and AxolBeam rotates and shifts the job so it fits.")

# ============================================================================ Test- und Hilfswerkzeuge
G = "Test- und Hilfswerkzeuge"
_g("material_test", G, "Material Test|Materialtest|Material Test...|Materialtest...|Test|Test-Muster", "Materialtest", "Material test", "Brennt ein Raster aus Leistung × Geschwindigkeit als Probe.",
   "Burns a grid of power × speed as a sample.", "Du liest ab, welche Kombination am besten aussieht, und speicherst sie in der "
   "Materialbibliothek. Beispiel: 3 mm Pappel – das Feld, das gerade durchschneidet, ist dein Schnitt.", "You read off which "
   "combination looks best and save it to the material library. Example: 3 mm poplar - the square that just cuts through is your cut.")
_g("interval_test", G, "Interval Test|Interval Test...|Intervalltest|Intervalltest...", "Intervalltest", "Interval test", "Brennt Gravuren mit verschiedenen Linienabständen.", "Burns engravings with different line intervals.",
   "Zeigt, welcher Linienabstand bei deinem Fokus noch sauber füllt, ohne zu viel Zeit zu kosten.", "Shows which line interval still fills cleanly at your focus without costing too much time.")
_g("center_finder", G, "Center Finder|Center Finder...|Mittelpunktsucher|Mittelpunktsucher...", "Mittelpunktsucher", "Center finder", "Hilft, die Mitte eines runden oder viereckigen Werkstücks zu finden.", "Helps find the center of a round or square workpiece.",
   "Praktisch bei Gläsern, Untersetzern oder Deckeln, auf die du mittig gravieren willst.", "Handy for glasses, coasters or lids you want to engrave centered.")
_g("rotary", G, "Rotary Setup|Rotary Setup...|Rotary|Rotary-Einrichtung", "Rotary", "Rotary", "Drehachse für runde Teile (Tassen, Flaschen).", "Rotary axis for round items (mugs, bottles).",
   "Der Laser dreht statt der Y-Achse eine Rolle. Du gibst Durchmesser und Schritte pro Umdrehung an; ohne korrekte "
   "Werte wird das Bild verzerrt.", "The laser turns a roller instead of the Y axis. You enter diameter and steps per "
   "rotation; without correct values the image is distorted.")
_g("raspberry", G, "Raspberry Pi einrichten...|AxolBeam-Pi koppeln...|Pi|Raspberry|Pi koppeln|Raspberry Pi", "Raspberry Pi", "Raspberry Pi", "Ein kleiner Rechner am Laser, der Aufträge ausführt, auch wenn der PC ausgeht.",
   "A small computer at the laser that runs jobs even if the PC is off.", "Der Pi führt den Auftrag selbständig aus. Mit „Pi koppeln“ "
   "verbindest du AxolBeam mit ihm über Adresse und Code (steht am Pi). „Raspberry Pi einrichten“ führt dich durch Installation und erste "
   "Verbindung.", "The Pi runs the job on its own. 'Pair Pi' connects AxolBeam to it via address and code (shown on the Pi). "
   "'Set up Raspberry Pi' guides you through installation and first connection.")
_g("setup_wizard", G, "Einrichtungsassistent|Einrichtungsassistent...|Setup Wizard", "Einrichtungsassistent", "Setup wizard",
   "Führt durch die erste Einrichtung.", "Guides you through initial setup.",
   "Verbinden, Nullpunkt, Fläche und Tempo, Z-Achse, Kameras und Abschluss. Der Test prüft beide Achsen getrennt. "
   "Testmuster und Kameramarken können den Laser einschalten. Bleibe an der Maschine.",
   "Connect, origin, area and speed, Z axis, cameras and finish. The test checks each axis separately. "
   "Test patterns and camera marks can fire the laser. Stay at the machine.")
_g("resume_job", G, "Unterbrochenen Auftrag fortsetzen...|Resume|Auftrag fortsetzen|Resume Job", "Unterbrochenen Auftrag fortsetzen", "Resume interrupted job",
   "Setzt einen abgebrochenen Auftrag an der Abbruchstelle fort.", "Continues an aborted job at the point of interruption.",
   "AxolBeam merkt sich die letzte Zeile. Der Assistent fährt zur Referenz, prüft, ob das Material nicht bewegt wurde "
   "(Passmarken), und startet einige Zeilen davor neu (Überlappung), damit keine Lücke bleibt. Wurde das Material bewegt, "
   "braucht es mindestens zwei Passmarken; mit drei oder mehr prüft AxolBeam die neue Lage selbst.", "AxolBeam remembers the last "
   "line. The wizard goes to a reference, checks that the material was not moved (fiducials) and restarts a few lines before "
   "(overlap) so no gap remains. If the material was moved, at least two registration marks are needed; with three or "
   "more AxolBeam checks the new position itself.")
_g("simulator", G, "Simulator|Ohne Laser ausprobieren", "Simulator", "Simulator", "Ein eingebauter Test-Laser ohne Hardware.", "A built-in test laser without hardware.",
   "Damit probierst du Programm und Aufträge aus, ohne dass sich etwas bewegt oder brennt.", "Lets you try the program and jobs without anything moving or burning.")
_g("living_hinge", G, "Living Hinge|Biegeschnitt|Biegeschnitte", "Living Hinge (Biegeschnitt)", "Living hinge", "Muster aus Schlitzen, die dünnes Holz biegsam machen.", "A pattern of slits that makes thin wood flexible.",
   "Das Holz darf nur wenig gedehnt werden: Dehnung ≈ Winkel × Streifenbreite / Steglänge, Ziel unter 0,5 %. Jeder "
   "Schlitz wird als EINE Linie geschnitten, nicht als doppelte Kontur. Im Modell vorab rechnen.", "The wood may only be stretched slightly: "
   "strain ≈ angle × strip width / bridge length, aim below 0.5 %. Each slit is cut as ONE line, not a double contour. Calculate "
   "in the model beforehand.")
_g("nesting_sheet", G, "Platte|A3|A4|Sheet|Plattenformat", "Plattenformat", "Sheet format", "Die Größe der Holzplatte, auf der alle Teile Platz haben müssen.", "The size of the wood sheet all parts must fit on.",
   "Zum Beispiel A3 = 420 × 297 mm. AxolBeam-Seiten entsprechen Platten; „Alle Objekte anordnen“ legt die Teile darauf.", "For example A3 = 420 × 297 mm. AxolBeam pages correspond to sheets; nesting arranges parts on them.")
_g("honeycomb", G, "Wabengitter|Honeycomb|Waben", "Wabengitter", "Honeycomb bed", "Gitter unter dem Material, das Brandflecken und Rückstrahlung vermindert.", "A grid under the material that reduces burn marks and back reflection.",
   "Teile ohne Stege fallen durchs Gitter. Das Gitter hebt das Material an; bei der Kamera muss dies in der Kamerahöhe "
   "berücksichtigt werden.", "Parts without tabs fall through the grid. The grid lifts the material; for the camera this must be "
   "allowed for in camera height.")
_g("dpi", G, "DPI|dpi", "DPI", "DPI", "Auflösung: Punkte pro Zoll (25,4 mm).", "Resolution: dots per inch (25.4 mm).",
   "254 DPI = 10 Punkte je mm. Für Fotos auf Holz reichen oft 254–340 DPI; mehr verlängert nur die Dauer.", "254 DPI = 10 dots per mm. For photos on wood 254–340 DPI is often enough; more only lengthens the time.")
_g("bezier", G, "Bezier|Bézier|Curve Tolerance|Kurventoleranz|Tolerance", "Kurventoleranz", "Curve tolerance", "Wie genau Kurven beim Import in Linien umgerechnet werden.", "How exactly curves are converted into lines on import.",
   "Kleine Werte (0,01 mm) sind genauer, erzeugen aber viele Punkte. 0,05 mm ist für Laser meist fein genug.", "Small values (0.01 mm) are more exact but create many points. 0.05 mm is usually fine enough for lasers.")

# ============================================================================ Hilfe
G = "Hilfe"
_g("help_quick", G, "Quick Help and Notes|Schnellhilfe und Notizen|Online Documentation|Hilfe (Dokumentation)|F1|Help", "Hilfe und Schnellhilfe", "Help and quick help",
   "F1 über einem Knopf erklärt ihn; das Hilfe-Fenster durchsucht das Glossar.", "F1 over a button explains it; the help window searches the glossary.",
   "Mit der Maus über einen Knopf und F1 bekommst du einen Satz. Über Hilfe › Glossar suchst du jeden Begriff und liest "
   "die ausführliche Erklärung mit Beispiel.", "Hover over a button and press F1 for one sentence. Via Help › Glossary you search any term and read the "
   "detailed explanation with an example.")
_g("feedback", G, "Fehler melden|Report a bug", "Fehler melden", "Report a bug",
   "Prüfe die Kurzmeldung vor dem Teilen.", "Review your report before sharing.",
   "Dein Text und die angezeigten Versionsdaten stehen beim Öffnen in der Browseradresse. Erst auf GitHub veröffentlichen. Sicherheitsprobleme privat melden.",
   "Opening a draft includes the visible summary and text in the browser address. Submit on GitHub to publish. Report safety issues privately.")
_g("support_data", G, "Generate Support Data|Fehlerbericht erstellen", "Fehlerbericht", "Support data",
   "Erstellt einen lokalen Fehlerbericht.", "Creates a local diagnostic report.",
   "Prüfe die ZIP-Datei vor dem Weitergeben. Teile auf GitHub nur den relevanten, bereinigten Ausschnitt. "
   "AxolBeam lädt nichts automatisch hoch.",
   "Review the ZIP before sharing. Only post the relevant, redacted excerpt on GitHub. "
   "AxolBeam does not upload anything automatically.")
_g("about", G, "About AxolBeam|Über AxolBeam|Check for Updates|License Management|Updates and License|Updates", "Über AxolBeam", "About AxolBeam", "Zeigt Version, Python und Qt.", "Shows version, Python and Qt.",
   "Die Versionsnummer brauchst du bei Fehlermeldungen.", "You need the version number for bug reports.")
_g("glossary", G, "Glossary|Glossar|Funktionen und Begriffe", "Glossar (Funktionen und Begriffe)", "Glossary (functions and terms)", "Alle Funktionen und Fachbegriffe kurz erklärt, mit Suche.",
   "All functions and technical terms briefly explained, with search.", "Du findest es im Menü Hilfe. Einträge zeigen einen Satz und darunter eine ausführlichere Erklärung mit Beispiel.",
   "Find it in the Help menu. Entries show one sentence with a more detailed explanation and example below.")
G = "Karten und Fenster"
_g("shape_properties", G, "Shape Properties|Formeigenschaften|Gesperrt|Breite|Höhe|Eckenradius|Seiten|Punkte|Verhältnis|Maximale Breite|Stauchen|nur in der Breite stauchen|Leere Variablen ignorieren|Variabler Versatz|Cut Order Priority|Schnittreihenfolge",
   "Formeigenschaften", "Shape properties", "Werte der gewählten Form: Größe, Eckenradius, Seitenzahl, Text, Reihenfolge.",
   "Values of the selected shape: size, corner radius, sides, text, order.",
   "Bei mehreren Formen zeigt die Karte gemeinsame Werte. „Schnittreihenfolge“ (Cut Order Priority) bestimmt, welche Form "
   "zuerst gelasert wird - kleinere Zahl zuerst. „Stauchen“ drückt Text auf eine Maximalbreite zusammen.",
   "With several shapes the card shows shared values. 'Cut Order Priority' decides which shape is lasered first - lower number first. "
   "'Squash' compresses text to a maximum width.")
_g("material_library", G, "Material Library|Materialbibliothek|Schneidtabelle übernehmen|Neu aus Ebene erstellen|Ebene zuweisen|Verknüpfen|Verknüpfung lösen|.clb importieren|Beschreibung bearbeiten",
   "Materialbibliothek", "Material Library", "Gespeicherte Ebenenwerte je Material und Stärke.", "Saved layer values per material and thickness.",
   "Doppelklick übernimmt einen Eintrag in die Ebene. „Neu aus Ebene“ speichert die aktuellen Werte als neuen Eintrag, "
   "„Verknüpfen“ hält Ebene und Eintrag synchron. Materialbibliotheken (.clb) lassen sich importieren.",
   "Double-click applies an entry to the layer. 'New from Layer' saves the current values as a new entry, 'Link' keeps layer and entry in sync. "
   "Material libraries (.clb) can be imported.")
_g("cards", G, "Karten|Weitere Einstellungen|Alle Ebenen|Geräte (Karte)|Gerätesteuerung|Laserparameter|Karte Ebenen", "Karten", "Cards",
   "Rechts liegen die Karten Lasersteuerung, Ebenen, Kameras / Overlays und Konsole.",
   "On the right are the cards laser control, layers, cameras / overlays and console.",
   "Ein Klick auf den Kopf klappt eine Karte auf oder zu. Das X schließt sie, im Menü Fenster holst du sie zurück. Der Pfeil "
   "macht ein eigenes Fenster daraus, dessen X bringt sie wieder nach rechts. Die Lasersteuerung geht von selbst auf, wenn "
   "die Verbindung weg ist, die Homefahrt fehlt oder der Laser an ist. STOPP sitzt immer unten in der Fußleiste.",
   "A click on the header folds a card in or out. The cross closes it, the Window menu brings it back. The arrow makes a "
   "window of its own, whose cross puts the card back on the right. The laser control opens by itself when the connection is "
   "lost, homing is missing or the laser is on. STOP always sits in the bar at the bottom.")
_g("camera_overlay", G, "Overlay|Kamerabild|Foto", "Kamerabild unter der Arbeitsfläche", "Camera picture under the work area",
   "Foto vom Material als Hintergrund: so siehst du, wo dein Werkstück liegt.",
   "A photo of the material as background: you see where the workpiece lies.",
   "Das Foto liegt immer im Hintergrund, deine Zeichnung bleibt darüber sichtbar. Mit Deckkraft machst du es blasser, mit Leeren "
   "entfernst du es. Ohne Kamerasignal wird nichts eingebunden.",
   "The photo always stays in the background, your drawing stays visible above it. Opacity makes it paler, Clear removes it. "
   "Without a camera signal nothing is inserted.")
_g("control_dock", G, "Lasersteuerung|Laser Control|Nullpunkt|Referenz|Rahmen|Frame (Rectangle)|Frame (Outline)", "Lasersteuerung",
   "Laser control", "Immer sichtbar: Kopf von Hand fahren, Nullpunkt, Referenzfahrt und Rahmen.",
   "Always visible: move the head by hand, origin, reference run and frame.",
   "Oben rechts über den Karten. Die Pfeile fahren den Kopf in Schritten (Schrittweite unter den Pfeilen). Nullpunkt fährt zum Nullpunkt "
   "des Auftrags, Referenz startet die Referenzfahrt (Homing). Rahmen fährt den Umriss des Auftrags ab, der Laser bleibt aus (schwach an nur mit "
   "„Laser beim Rahmen an“ oder Umschalt+Klick); der Pfeil daneben bietet Rechteck, Umriss oder nur die Auswahl. Alles geht auch ohne Auftrag, ganz von Hand.",
   "Top right above the cards. The arrows move the head in steps (step size below the arrows). Origin drives to the job's zero point, "
   "Reference starts the reference run (homing). Frame traces the job outline with the laser off (weakly on only with 'Laser On When "
   "Framing' or Shift+click); the arrow next to it offers rectangle, outline or selection only. All of it works without a job, fully by hand.")
_g("layers_card", G, "Ebenen-Karte|Layers card", "Karte Ebenen", "Layers card",
   "Jede Farbe ist eine Ebene: hier stellst du Betriebsart, Leistung und Tempo ein.",
   "Each colour is a layer: set mode, power and speed here.",
   "Jede Zeile ist eine Ebene. Von links: Farbprobe, Name (zum Beispiel C01) mit der Betriebsart darunter, dann das Symbol der "
   "Betriebsart: ein Klick darauf öffnet die Auswahl Linie · Schneiden, Linie · Gravur, Fläche füllen, Versatzfüllung, Bild "
   "brennen. Der erste Regler ist die Leistung in Prozent, der zweite das Tempo mit seiner Einheit: ziehen, oder die Zahl "
   "anklicken und tippen. Die Wellen schalten die Luftunterstützung, der Laserkopf die Ausgabe (aus = Ebene wird nicht "
   "gelasert), das Auge die Anzeige auf der Arbeitsfläche. Ein Klick wählt nur die Zeile, Umschalt+Klick markiert zusätzlich "
   "alle Formen der Ebene. Der Pfeil rechts klappt alle Einstellungen auf, ein Doppelklick öffnet die Schnitteinstellungen "
   "(dort stehen auch die Durchgänge), ein Rechtsklick zeigt weitere Aktionen. Die Knöpfe darunter verschieben, kopieren, "
   "fügen ein und löschen die gewählte Ebene; „Alle Ebenen“ wirkt auf alle.",
   "Each row is a layer. From the left: colour sample, name (for example C01) with the mode below it, then the mode symbol: "
   "a click on it opens the choice Line · Cut, Line · Engrave, Surface fill, Offset fill, Burn image. The first slider is the "
   "power in percent, the second the speed with its unit: drag, or click the number and type. The waves switch Air Assist, the "
   "laser head the output (off = the layer is not lasered), the eye the display on the work area. A click selects the row "
   "only, Shift+click also selects all shapes of the layer. The arrow on the right unfolds all settings, a double-click opens "
   "the Cut Settings (the passes are there too), a right-click shows more actions. The buttons below move, copy, paste and "
   "delete the selected layer; 'All layers' acts on all of them.")
_g("numeric_bar", G, "Zahlenleiste|Positionsleiste|Numeric bar", "Leiste oben (Position und Größe)",
   "Top bar (position and size)",
   "Lage, Größe und Drehung der markierten Formen als Zahlen.",
   "Position, size and rotation of the selected shapes as numbers.",
   "X- und Y-Position geben an, wo der Bezugspunkt der Auswahl liegt. Welcher Punkt das ist (Mitte, Ecke, Kante), wählst du im "
   "kleinen Quadrat mit den neun Punkten. Breite und Höhe gibt es in mm und in Prozent; das Schloss hält das Seitenverhältnis "
   "fest. Drehen dreht um den Bezugspunkt, Ecke rundet die Ecken eines Rechtecks ab. Mit mm / in wechselst du die Einheit. "
   "In die Felder darfst du auch rechnen, z. B. 100/3. Ohne Auswahl sind die Felder grau.",
   "X and Y position tell where the reference point of the selection lies. Which point that is (centre, corner, edge) you "
   "choose in the small square with nine points. Width and height come in mm and in percent; the lock keeps the aspect "
   "ratio. Rotate turns about the reference point, Corner rounds the corners of a rectangle. mm / in switches the unit. "
   "You may type sums into the fields, e.g. 100/3. Without a selection the fields are grey.")
_g("palette_bar", G, "Farbleiste|Ebenen-Farben|Palette bar", "Farbleiste (Ebenen)", "Colour bar (layers)",
   "Ein Klick auf eine Farbe legt die markierten Formen auf diese Ebene.",
   "A click on a colour puts the selected shapes on that layer.",
   "Jede Farbe ist eine Ebene mit eigenen Laserwerten (Karte Ebenen). Hell sind die Farben, die im Dokument benutzt werden. "
   "Formen markieren, dann auf eine Farbe klicken: die Formen wechseln auf diese Ebene. T1 und T2 sind Werkzeugebenen für "
   "Hilfslinien: sie werden nie gelasert.",
   "Each colour is a layer with its own laser values (Layers card). Bright colours are used in the document. Select shapes, "
   "then click a colour: the shapes move to that layer. T1 and T2 are tool layers for guide lines: they are never lasered.")
_g("foot_bar", G, "Startleiste|Start bar", "Startleiste unten", "Start bar at the bottom",
   "Scannen, Pause, Stopp und Start des Auftrags.", "Scan, pause, stop and start of the job.",
   "Links stehen Zustand und Fortschritt des Auftrags. „Scannen“ legt ein Bild des Materials unter "
   "die Arbeitsfläche: Die Übersichtskamera macht ein Foto, die Kopfkamera fährt die Fläche ab. Bei mehreren Kameras wählst du aus. Start fragt vorher wie gewohnt nach Material und Rahmen. Pause und Weiter sind "
   "vorläufig gesperrt, Stopp bricht sofort ab. Die Knöpfe sind grau, solange nichts verbunden ist oder nichts läuft.",
   "On the left the state and progress of the job. 'Scan' puts a picture of the material under "
   "the work area: the overview camera takes one photo, the head camera travels over the area. With several cameras you choose. Start asks for material and frame as usual. Pause and resume are locked for now, Stop "
   "aborts at once. The buttons are grey while nothing is connected or nothing runs.")
_g("fit_view", G, "Einpassen|Fit|Fit work area to window", "Einpassen (Ansicht)", "Fit (view)",
   "Zoomt so, dass die ganze Arbeitsfläche ins Fenster passt.", "Zooms so the whole work area fits in the window.",
   "Das ändert nur die Ansicht, keine Formen. Hilfreich, wenn du dich in die Zeichnung hineingezoomt hast und wieder alles sehen willst. "
   "Daneben stehen Verkleinern und Vergrößern.",
   "This changes only the view, not any shapes. Handy after zooming far into the drawing when you want to see everything again. "
   "Zoom out and zoom in sit next to it.")
_g("text_bar", G, "Schrift-Leiste|Text Options|Text-Optionen|Verschweißt|Verzerren|Ausrichten X|Ausrichten Y", "Schrift-Leiste", "Text bar",
   "Schrift, Höhe, Abstände, Ausrichtung, Verschweißen und Verzerren für Texte.",
   "Font, height, spacing, alignment, weld and distort for texts.",
   "Die Leiste erscheint nur, wenn links das Text-Werkzeug (A) gewählt ist oder ein Text markiert ist. Ausrichten X/Y legt fest, welcher "
   "Punkt des Textes auf der angeklickten Stelle liegt. Verschweißt verschmilzt überlappende Buchstaben zu einer Umrisslinie, damit "
   "nichts doppelt geschnitten wird (wichtig bei Schreibschrift). Verzerren wirkt zusammen mit „Bend“: Dann werden die Buchstaben "
   "selbst mit gekrümmt, sonst stehen sie starr auf dem Bogen.",
   "The bar shows only when the Text tool (A) is selected on the left or a text is selected. Align X/Y sets which point of the text "
   "sits on the clicked position. Welded merges overlapping letters into one outline so nothing is cut twice (important for script "
   "fonts). Distort works together with 'Bend': the letters themselves are curved, otherwise they stand rigid on the arc.")
_g("mode_switches", G, "Verschieben|Größe|Drehen|Scheren|An Objekten einrasten|Am Raster einrasten|Effekte|Modus-Effekte|Mode switches",
   "Schalter unten (Modi, Einrasten, Effekte)", "Bottom switches (modes, snapping, effects)",
   "Kleine Symbol-Schalter: was sich an Formen ziehen lässt, Einrasten und Effekte.",
   "Small symbol switches: what can be dragged on shapes, snapping and effects.",
   "Verschieben, Größe, Drehen und Scheren legen fest, welche Griffe bei markierten Formen erscheinen. Die beiden Magnete lassen Formen "
   "an Objekten bzw. am Raster einrasten. Effekte zeigt auf der Arbeitsfläche, was jeder Ebenen-Modus tut (Funke beim Schneiden, "
   "Zeilen beim Gravieren). Auf einem schwachen Rechner Effekte ausschalten.",
   "Move, Size, Rotate and Shear decide which handles appear on selected shapes. The two magnets make shapes snap to objects or to "
   "the grid. Effects shows on the work area what each layer mode does (spark when cutting, lines when engraving). Switch Effects "
   "off on a slow computer.")
_g("photo_read", G, "Scannen|Scan|Kamerabild holen|Read photo", "Scannen", "Scan",
   "Die Übersichtskamera fotografiert das Material und legt das Bild unter die Arbeitsfläche; ohne sie fährt die Kopfkamera die Fläche ab.",
   "The overview camera photographs the material and puts the picture under the work area; without it the head camera travels over the area.",
   "So siehst du, wo das Werkstück liegt, und kannst die Formen genau darauf setzen. Es muss eine Übersichtskamera eingerichtet "
   "und am Arbeitsbereich ausgerichtet sein (Fenster > Kameras / Overlays). Läuft gerade ein Auftrag, ist der Knopf gesperrt.",
   "This shows where the workpiece lies so you can place shapes exactly on it. An overview camera must be set up and aligned to the "
   "work area (Window > Cameras / Overlays). While a job runs the button is locked.")
_g("scan_offset", G, "Scan Offset|Scan-Offset|Scan-Offset-Kurve|Scan Offset Curve", "Scan-Offset", "Scan offset", "Versatz der Rückzeilen beim Gravieren in beide Richtungen.",
   "Shift of return lines when engraving in both directions.", "Bei schneller Fahrt läuft der Laserpunkt etwas nach; Hin- und Rückzeile "
   "passen dann nicht genau. Die Kurve (Versatz je Tempo) wird mit einem Testmuster bestimmt und gleicht das aus.",
   "At high speed the laser spot lags slightly; forward and return lines then do not match exactly. The curve (shift per speed) is determined with a "
   "test pattern and compensates.")
_g("workspace", G, "Workspace|Arbeitsfläche|Arbeitsbereich|Bett|Bett-Null", "Arbeitsfläche", "Workspace", "Der Bereich, den der Laserkopf erreichen kann (z. B. 443 × 397 mm).",
   "The area the laser head can reach (e.g. 443 × 397 mm).", "Der Einrichtungsassistent tastet die Ränder ab. Zeichnungen außerhalb "
   "werden beim Start abgelehnt oder gemeldet.", "The setup wizard probes the edges. Drawings outside are rejected or reported at start.")


def _plain(s: str) -> str:
    return s.replace("&", "").strip()


def find(key: str) -> dict | None:
    """Eintrag zu key oder zu einem Alias / Namen (ohne Gross-/Kleinschreibung, ohne & und ...)."""
    k = _plain(key).rstrip(".").strip().lower()
    for e in GLOSSARY:
        if e["key"] == k:
            return e
    for e in GLOSSARY:
        names = [e["de_name"], e["en_name"]] + e["aliases"]
        for n in names:
            if _plain(n).rstrip(".").strip().lower() == k:
                return e
    return None


def search(query: str, lang: str = "de") -> list[dict]:
    """Einträge, deren Name/Kurztext/Detail/Aliase die Suchwörter enthalten (Namen zuerst)."""
    words = [w for w in _plain(query).lower().split() if w]
    if not words:
        return list(GLOSSARY)
    out = []
    for e in GLOSSARY:
        name = f"{e['de_name']} {e['en_name']} {' '.join(e['aliases'])}".lower()
        text = f"{e['de_short']} {e['en_short']} {e['de_detail']} {e['en_detail']}".lower()
        if all(w in name or w in text for w in words):
            q = " ".join(words)
            titles = [_plain(e["de_name"]).lower(), _plain(e["en_name"]).lower()]
            exact = q in titles or any(q == tt.split(" (")[0] for tt in titles)       # "Vorschau" = "Vorschau (Preview)"
            starts = any(tt.startswith(q) for tt in titles)
            in_title = all(any(w in tt for tt in titles) for w in words)
            rank = 0 if exact else 1 if starts else 2 if in_title else 3 if all(w in name for w in words) else 4
            out.append((rank, e))
    out.sort(key=lambda t: (t[0], t[1][f"{lang}_name"].lower()))
    return [e for _, e in out]


def alias_map() -> dict:
    """Alle Namen/Aliase (klein, ohne &) -> Eintrag; Grundlage fuer F1."""
    m: dict[str, dict] = {}
    for e in GLOSSARY:
        for n in [e["key"], e["de_name"], e["en_name"]] + e["aliases"]:
            m.setdefault(_plain(n).rstrip(".").strip().lower(), e)
    return m


def to_markdown() -> str:
    ""
    lines = ["# AxolBeam – Funktionen und Begriffe", "",
             "Erzeugt aus `axolbeam/gui/glossary.py` (`python -m axolbeam.gui.glossary`). Fachwörter wie G-Code, Kerf, "
             "Homing, Air Assist und Passmarken bleiben unübersetzt und werden im Text erklärt.", ""]
    groups: dict[str, list[dict]] = {}
    for e in GLOSSARY:
        groups.setdefault(e["group"], []).append(e)
    lines.append("## Inhalt")
    for g, es in groups.items():
        lines.append(f"- {g} ({len(es)})")
    lines.append("")
    for g, es in groups.items():
        lines.append(f"## {g}")
        lines.append("")
        for e in es:
            en = "" if e["en_name"] == e["de_name"] else f" ({e['en_name']})"
            lines.append(f"### {e['de_name']}{en}")
            lines.append(f"**Was macht es:** {e['de_short']}")
            lines.append("")
            lines.append(e["de_detail"])
            lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    import pathlib
    p = pathlib.Path(__file__).resolve().parents[2] / "docs" / "glossar.md"
    p.write_text(to_markdown(), encoding="utf-8")
    print(f"{len(GLOSSARY)} Einträge -> {p}")
