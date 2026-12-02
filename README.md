# ScanForge 3D – Fotos rein, druckfertige STL raus (Version 1.1: Kristall-Sockel)

Windows-Programm, das aus Handyfotos (z. B. iPhone) eines Teils ein 3D-Modell erzeugt und es
direkt druckfertig macht: echte Millimeter, flache Unterseite, aufs Druckbett ausgerichtet.
Läuft ohne spezielle Grafikkarte auf jedem 64-Bit-Windows-PC (Windows 10/11).

## Was das Programm besonders macht

| Funktion | Nutzen |
|---|---|
| **Maßstabsbogen mit ArUco-Markern (A4 oder A3)** | Ausdrucken, Teil draufstellen, fotografieren – das Modell kommt automatisch in **echten mm** heraus. Das Format wird automatisch erkannt |
| **Automatische Druckbett-Ausrichtung** | Der Bogen definiert den Boden: Das Teil steht gerade, die Unterseite wird flach abgeschnitten und geschlossen |
| **Foto-Ampel** | Jedes Foto wird beim Hinzufügen auf Schärfe, Helligkeit und Auflösung geprüft. Verwackelte Fotos werden aussortiert |
| **iPhone-HEIC direkt** | Keine Umwandlung nötig, auch die Drehung wird korrekt übernommen |
| **3D-Vorschau** | Ergebnis drehen und zoomen, Maße und Volumen werden angezeigt |
| **Ohne Bogen nutzbar** | Tisch-Ebene wird automatisch erkannt und entfernt; Maßstab über „längste Kante in mm“ |
| **Drei Qualitätsstufen** | Schnell (Test), Standard, Hoch (mit Mesh-Feinschliff) |
| **Kristall-Sockel (neu)** | Aus dem Scan eines Kristalls / einer Mineralstufe entsteht automatisch ein druckfertiger Sockel mit Negativ-Abdruck zum Einkleben – plus eine *Passprobe*, die in wenigen Minuten druckt |
| **Silhouetten-Hülle (neu)** | Glänzende/durchscheinende Kristalle (Bergkristall, Rauchquarz, Fluorit) werden von der Photogrammetrie zu klein erfasst. Die Umrisse in den Fotos liefern eine Hülle, die nie kleiner ist als der Kristall |
| **Maßkorrektur (neu)** | Nachgemessene Kontrolllinie des Bogens und/oder Messschieber-Länge des Kristalls korrigieren den Maßstab exakt |

## Kristall-Sockel – warum der erste Sockel zu klein war und was jetzt anders ist

Analyse des ersten Versuchs (Rauchquarz, 93 Fotos, Ordner `Fuß_Mazel`):

1. **Die Auflageseite fehlte im Scan.** Der Kristall lag auf dem Bogen; die Unterseite und die
   Zone dicht am Papier sind auf keinem Foto zu sehen, dazu schnitt der Bodenschnitt 0,6 mm weg.
   Projiziert man den Scan zurück in die Fotos, liegt sein Umriss stellenweise 1–2 mm *innerhalb*
   des echten Kristalls. → Neu: **Silhouetten-Hülle** aus allen Fotos; beim ersten Kristall macht
   sie die Öffnung in einer Richtung um ca. 2,4 mm größer (17,9 → 20,3 mm inkl. Spiel).
2. **Kein Spiel.** Ein exaktes Negativ passt nie: FDM-Löcher fallen 0,1–0,3 mm zu klein aus,
   der Scan rauscht um ±0,25 mm, Kleber braucht Platz. → Neu: einstellbares **Spiel** (Standard
   0,6 mm pro Seite, 0,3 mm unten).
3. **Hinterschnitte.** Wird der Kristall nach unten breiter, bleibt er im exakten Abdruck oben
   hängen. → Neu: Der Hohlraum wird von unten nach oben aufsummiert, der Kristall lässt sich
   **immer senkrecht einsetzen** (im Test auf dem ganzen Einsetzweg kollisionsfrei geprüft).
4. **Maßstab.** Restfehler der Marker beim ersten Scan: 1,1 mm (Bogen leicht gewellt, Marker
   unscharf, weil das iPhone mit ~12 cm Abstand an seiner Naheinstellgrenze war). → Neu:
   Kontrolllinie eintragen, Kristall mit Messschieber messen, Warnung bei hohem Restfehler.

### Nach der ersten Passprobe (v1.2)

Die erste Passprobe passte, sah aber nicht schön aus: welliger Rand, einseitig 1,5–2 mm Spalt.
Deshalb:
- **Kristallflächen glätten** (Standard an): Jede Schicht wird als konvexes Vieleck geformt.
  Die Öffnung folgt den geraden Kristallflächen statt dem Scan-Rauschen.
- **Einlasstiefe mit kleinstem Randspalt**: Automatisch wird die Tiefe gewählt, an der der Kristall
  selbst am breitesten ist. So bleibt an der Oberkante kein Spalt durch eine breitere Basis.
- **Spiel 0,4 mm** statt 0,6 mm, Silhouetten-Hülle darf höchstens 1,5 mm zugeben (vorher 2 mm).
- **Passproben-Set**: drei Proben nebeneinander (Spiel −0,2 / ±0 / +0,2 mm, 1/2/3 Nasen am Fuß).
  Einmal drucken, die beste nehmen, deren Spiel einstellen.

### Ablauf

1. Links „Kontrolllinie gemessen“ eintragen, **Kristall-Modus** angehakt lassen.
2. Fotografieren (Tipps im Tab *Anleitung*): Abstand ≥ 15–20 cm; das Ende, das in den Sockel
   kommt, muss rundum sichtbar sein – am besten Kristall **kopfüber mit der Spitze in ein
   Knetkügelchen** stecken und im Sockel-Tab „Wie fotografiert – kopfüber“ wählen.
3. Nach dem Scan öffnet sich der Tab **Sockel**: Ausrichtung, Neigung, Einlasstiefe, Spiel,
   Form (Kontur, rund, oval, Sechseck, quadratisch), Rand, Boden, Podest, Fase, Kippsicherheit.
   Ein Klick auf *Sockel berechnen* dauert wenige Sekunden.
4. Erst `sockel_passprobe.stl` drucken (dünne Wand). Passt sie → `sockel.stl` drucken.
   Zu eng: Spiel +0,2 mm · zu locker: Spiel −0,2 mm.
5. Ältere Scans: *Kristall-STL laden…* – liegt eine `huelle.npz` daneben, wird sie mitbenutzt.

Ausgabedateien (im Projektordner `ergebnis`): `sockel.stl`, `sockel_passprobe.stl`,
`sockel_kristall_eingesetzt.stl` (Kristall in Einbaulage, zur Kontrolle im Slicer),
`huelle.npz` (Silhouetten-Hülle).

## Arbeitsablauf im Programm

1. Format wählen (**A4** für Teile bis ca. 9 cm, **A3** bis ca. 13 cm Grundfläche) → *Bogen als PDF speichern* → mit **100 % / tatsächliche Größe** drucken, die 100-mm-Kontrolllinie nachmessen. A3 ohne eigenen Drucker: im Copyshop drucken lassen.
2. Teil in die Mitte des Bogens stellen und 40–100 Fotos rundherum machen (Tab **Anleitung** im Programm).
3. Fotos ins Fenster ziehen → **3D-Modell erstellen**.
4. Ergebnis: `modell.stl` (und `modell.obj`) → *Im Slicer öffnen* oder *STL speichern unter…*

Rechenzeit auf einem normalen PC (Standard, ~60 Fotos): ca. 15–45 Minuten.

## Die Setup.exe erzeugen

Eine `.exe` kann nur auf Windows gebaut werden. Dafür gibt es zwei Wege:

### Weg A – automatisch über GitHub (nichts installieren)
1. Kostenloses GitHub-Konto anlegen, neues Repository erstellen, diesen Ordner hochladen
   (z. B. mit GitHub Desktop).
2. Im Repository auf **Actions** gehen. Der Build startet automatisch (ca. 10 Minuten).
3. Im fertigen Lauf unter **Artifacts** → `ScanForge3D_Setup` herunterladen → enthält die `ScanForge3D_Setup.exe`.

### Weg B – auf deinem PC
1. [Python 3.12](https://www.python.org/downloads/) installieren (Haken bei „Add python.exe to PATH“).
2. [Inno Setup 6](https://jrsoftware.org/isdl.php) installieren.
3. `build.bat` doppelklicken. Am Ende liegt die Datei in `Output\ScanForge3D_Setup.exe`.

Zum Ausprobieren ohne Installer: `pip install -r requirements.txt`, `python tools/download_tools.py`, `python main.py`.

> Falls `download_tools.py` ein Paket nicht findet (die Dateinamen auf GitHub ändern sich manchmal):
> COLMAP (`colmap-x64-windows-nocuda.zip`) von github.com/colmap/colmap/releases nach `tools/colmap/`
> und die Windows-Binaries von github.com/cdcseacave/openMVS/releases nach `tools/openmvs/` entpacken.

## Technik

```
Fotos ─► Prüfung/Vorbereitung ─► COLMAP: Merkmale, Zuordnung, Kamerapositionen (SfM)
      ─► Entzerren ─► ArUco-Marker triangulieren ─► Ähnlichkeitstransformation (Umeyama) → mm
      ─► OpenMVS: dichte Punktwolke, Oberflächennetz (optional Feinschliff)
      ─► trimesh: Bodenschnitt + Deckel, größtes Teil, Löcher schließen, Ausrichten ─► STL
```

| Datei | Inhalt |
|---|---|
| `app/gui.py` | Oberfläche (PySide6) |
| `app/pipeline.py` | Steuerung von COLMAP/OpenMVS, Fortschritt, Abbruch |
| `app/markers.py` | Maßstabsbogen erzeugen, Marker erkennen, triangulieren, ausrichten |
| `app/meshtools.py` | Nachbearbeitung für den 3D-Druck |
| `app/imageprep.py` | Foto-Ampel, HEIC, Verkleinern |
| `app/sockel.py` | Kristall-Sockel: Ausrichtung, Hinterschnitt-freier Hohlraum mit Spiel, Sockelformen, Kippsicherheit, Passprobe |
| `app/silhouette.py` | Silhouetten-Hülle aus den Fotos |
| `app/slicing.py` | Schichtweises Rastern von Meshes (Grundlage für den Sockel) |
| `app/sockel_tab.py` | Tab „Sockel“ in der Oberfläche |
| `app/colmap_io.py` | COLMAP-Modell einlesen |
| `tests/` | Synthetische Tests (Marker-Genauigkeit, Mesh, kompletter Ablauf mit Attrappen) |

Tests: `python -m tests.test_core`, `python -m tests.test_sockel` und (Linux/macOS) `python -m tests.test_pipeline`.

## Grenzen

- Genauigkeit typisch 0,3–1 mm. Für Passungen und Gewinde: Scan als Vorlage nehmen, Funktionsmaße in CAD nachkonstruieren.
- Glänzende, durchsichtige, schwarze oder strukturlose Teile vorher mattieren (Scanspray, Trockenshampoo).
- Die Standfläche selbst ist nicht sichtbar und wird flach angenommen.

## Lizenzen

COLMAP (BSD) und OpenMVS (AGPL-3.0) werden als eigenständige Programme mitgeliefert und aufgerufen.
Bei Weitergabe des Installers gelten deren Lizenzbedingungen (u. a. Hinweis auf den Quellcode von OpenMVS).
