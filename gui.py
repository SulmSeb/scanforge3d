"""Hauptfenster von ScanForge 3D."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThread, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSplitter, QTabWidget, QTextBrowser,
                               QVBoxLayout, QWidget)

from . import imageprep, markers
from .pipeline import PRESETS, Cancelled, Pipeline, PipelineError, Settings
from . import export as mexport
from .appsettings import SettingsDialog, open_in_cad, store
from .sockel_wizard import SockelWizard, _Job
from .viewer import MeshViewer

APP_NAME = "ScanForge 3D"
VERSION = "1.2.3"
STATUS_COLORS = {"ok": "#3fb950", "warn": "#d29922", "bad": "#f85149", "pending": "#6e7681"}

STYLE = """
QWidget { background:#1c1e23; color:#e6e6e6; font-size:13px; }
QGroupBox { border:1px solid #30343c; border-radius:8px; margin-top:14px; padding:10px; }
QGroupBox::title { subcontrol-origin: margin; left:10px; color:#f0883e; font-weight:bold; }
QPushButton { background:#2d3139; border:1px solid #3d424b; border-radius:6px; padding:7px 12px; }
QPushButton:hover { background:#383d46; }
QPushButton:disabled { color:#666; }
QPushButton#primary { background:#e8772e; border:none; color:white; font-weight:bold; font-size:15px; padding:11px; }
QPushButton#primary:hover { background:#f08a45; }
QPushButton#primary:disabled { background:#5a3a24; color:#aaa; }
QListWidget, QPlainTextEdit, QTextBrowser { background:#15171b; border:1px solid #30343c; border-radius:6px; }
QProgressBar { border:1px solid #30343c; border-radius:6px; text-align:center; height:20px; background:#15171b; }
QProgressBar::chunk { background:#e8772e; border-radius:5px; }
QComboBox, QDoubleSpinBox, QLineEdit { background:#2d3139; border:1px solid #3d424b; border-radius:5px; padding:4px; }
QTabWidget::pane { border:none; }
QRadioButton::indicator { width:14px; height:14px; border-radius:8px; border:2px solid #6e7681; background:#15171b; }
QRadioButton::indicator:checked { border:2px solid #f0883e; background:qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 #f0883e, stop:0.55 #f0883e, stop:0.6 #15171b); }
QRadioButton::indicator:disabled { border-color:#3d424b; }
QScrollBar:vertical { background:#1b1d22; width:12px; margin:0; border:none; }
QScrollBar::handle:vertical { background:#3d424b; border-radius:5px; min-height:30px; margin:2px; }
QScrollBar::handle:vertical:hover { background:#4d535d; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:none; }
QTabBar::tab { background:#23262c; padding:8px 16px; border-top-left-radius:6px; border-top-right-radius:6px; }
QTabBar::tab:selected { background:#2d3139; color:#f0883e; }
"""

GUIDE = """
<h2>So gelingt der Scan</h2>
<ol>
<li><b>Maßstabsbogen drucken</b> (Knopf links) – mit <i>100 % / tatsächliche Größe</i>.
<b>A4</b> für Teile bis ca. 9 cm, <b>A3</b> für Teile bis ca. 13 cm Grundfläche (ohne A3-Drucker:
PDF im Copyshop drucken lassen – nicht aus zwei A4-Blättern zusammenkleben, das wird ungenau).
Größere Teile dürfen über die Stellfläche ragen, solange rundherum Marker sichtbar bleiben.
Die Kontrolllinie mit dem Lineal prüfen: genau 100 mm.</li>
<li>Bogen flach auf einen Tisch legen und das Teil in die Mitte stellen. Die Marker dürfen nicht verdeckt sein.</li>
<li><b>Licht:</b> hell und gleichmäßig, am besten Tageslicht ohne direkte Sonne. Keine harten Schatten, kein Blitz.</li>
<li><b>Fotos:</b> 40–100 Stück. Zwei bis drei Runden um das Teil (flach, schräg von oben, steil von oben).
Zwischen zwei Fotos nur ca. 10° weitergehen – jedes Foto sollte sich zu ~70 % mit dem vorherigen überdecken.</li>
<li>Das Teil soll das Bild gut ausfüllen, aber ein paar Marker sollten immer mit drauf sein.</li>
<li>Nicht zoomen, die Hauptkamera (1×) verwenden, scharf stellen (aufs Teil tippen).</li>
</ol>
<h3>Problematische Oberflächen</h3>
<p>Glänzend, durchsichtig, tiefschwarz oder völlig einfarbig glatt funktioniert schlecht.
Abhilfe: Scanspray (verfliegt von selbst) oder dünn Trockenshampoo/Puder auftragen.</p>
<h3>Genauigkeit</h3>
<p>Typisch 0,3–1 mm. Für Passungen, Lagersitze oder Gewinde das Modell als Vorlage nehmen und
die Funktionsmaße in CAD (z. B. FreeCAD, Fusion) mit dem Messschieber nachkonstruieren.</p>
<h3>Rückseite / Unterseite</h3>
<p>Die Standfläche wird automatisch flach abgeschnitten – ideal fürs Druckbett.</p>

<h2>Kristalle &amp; Mineralien</h2>
<p>Nach dem Scan gibt es zwei Wege:</p>
<ul>
<li><b>① Nur Modell:</b> Kristall ausgerichtet in echten mm als STL, OBJ, 3MF oder STEP exportieren –
z. B. um ihn im eigenen CAD-Programm weiterzubearbeiten („Im CAD-Programm öffnen“; welches Programm,
legst du beim ersten Klick bzw. unter „Einstellungen…“ fest).</li>
<li><b>② Sockel-Assistent:</b> In sechs Schritten zum passenden Sockel mit Negativ-Abdruck:
Einsetzseite anklicken, Neigung, Einlasstiefe, Form, Spiel, Berechnen.</li>
</ul>
<ol>
<li><b>Bogen prüfen:</b> Die 100-mm-Kontrolllinie nachmessen und den Wert links bei
„Kontrolllinie gemessen“ eintragen. Schon „An Seite anpassen“ im Druckdialog macht den Bogen
3–6 % kleiner – das allein sind bei einem 4-cm-Kristall bis zu 2 mm.</li>
<li><b>Lage beim Fotografieren:</b> Das Ende, das später im Sockel steckt (meist die
Bruchfläche), muss <i>rundum frei sichtbar</i> sein. Am besten den Kristall <b>kopfüber mit der
Spitze in ein kleines Knetkügelchen</b> stecken – dann ist die Basis oben und vollständig
sichtbar. Im Sockel-Assistenten klickst du dann einfach diese Seite an. Liegend geht auch, dann
ist die Auflageseite aber nur über die Silhouetten-Hülle erfasst.</li>
<li><b>Abstand:</b> mindestens 15–20 cm. Näher dran stellt das iPhone nicht mehr scharf (die
Marker werden unscharf → Maßstab ungenauer). Lieber etwas mehr Rand im Bild lassen.</li>
<li><b>Viele flache Fotos</b> von schräg unten-seitlich (Kamera knapp über Tischhöhe) – nur so
sieht man den Bereich, in dem der Kristall den Bogen berührt.</li>
<li><b>Glanz und Durchsicht:</b> Bergkristall, Rauchquarz und Fluorit sind schwierig. Das
Programm berechnet deshalb zusätzlich eine <b>Silhouetten-Hülle</b> aus den Umrissen in den
Fotos – die ist nie kleiner als der echte Kristall. Ein weißer, gleichmäßig beleuchteter Bogen
ohne harte Schatten hilft sehr. Wer darf: dünn Scanspray.</li>
<li><b>Messschieber:</b> Die längste Länge des Kristalls messen und im Sockel-Assistenten (Schritt 5) eintragen –
damit stimmt der Maßstab auf ±0,1 mm.</li>
<li><b>Passproben-Set zuerst drucken</b> (Schritt 5): drei dünne Proben mit Spiel −0,2 / ±0 / +0,2 mm
(1/2/3 Nasen am Fuß). Die Probe nehmen, in der der Kristall satt sitzt, und dieses Spiel einstellen.</li>
</ol>
<p><b>Spiel (Richtwerte):</b> FDM 0,3–0,6 mm, Resin 0,2–0,3 mm. Kleber: Zweikomponenten- oder
Sekundenkleber-Gel; für wieder lösbare Montage Museumswachs/Knete statt Kleber.</p>
"""


def dot_icon(color: str) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(1, 1, 12, 12)
    p.end()
    return QIcon(pm)


def workspace_root() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    return base / "ScanForge3D" / "projekte"


def open_path(p: Path):
    if sys.platform.startswith("win"):
        os.startfile(str(p))  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


# ---------------- Hintergrund-Aufgaben ----------------
class CheckSignals(QObject):
    done = Signal(object)


class CheckTask(QRunnable):
    def __init__(self, path: Path):
        super().__init__()
        self.path, self.signals = path, CheckSignals()

    def run(self):
        self.signals.done.emit(imageprep.check_image(self.path))


class Worker(QObject):
    log = Signal(str)
    stage = Signal(str)
    progress = Signal(float)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, checks, workspace, settings):
        super().__init__()
        self.pipe = Pipeline(checks, workspace, settings, log=self.log.emit,
                             on_stage=lambda k, n: self.stage.emit(n),
                             on_progress=self.progress.emit)

    def run(self):
        try:
            self.finished.emit(self.pipe.run())
        except Cancelled:
            self.failed.emit("Abgebrochen.")
        except PipelineError as e:
            self.failed.emit(str(e))
        except Exception as e:  # unerwartet
            import traceback
            self.log.emit(traceback.format_exc())
            self.failed.emit(f"Unerwarteter Fehler: {e}")


# ---------------- Hauptfenster ----------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} – Fotos zu 3D-Druck")
        self.resize(1320, 820)
        self.setAcceptDrops(True)
        self.checks: dict[str, imageprep.ImageCheck] = {}
        self.items: dict[str, QListWidgetItem] = {}
        self.pool = QThreadPool.globalInstance()
        self._thread: QThread | None = None
        self.worker: Worker | None = None
        self.result = None
        self.t_start = 0.0
        self.timer = QTimer(self, interval=1000, timeout=self._tick)
        self._build()

    # ----- Aufbau -----
    def _build(self):
        self.main_tabs = QTabWidget()
        self.main_tabs.setStyleSheet("QTabBar::tab { font-size:15px; padding:10px 26px; }")
        self.setCentralWidget(self.main_tabs)
        root = QWidget()
        outer = QHBoxLayout(root)
        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split)

        # links: Fotos + Einstellungen
        left = QWidget()
        L = QVBoxLayout(left)
        title = QLabel(f"<span style='font-size:22px;font-weight:bold;color:#f0883e'>{APP_NAME}</span>"
                       f"<br><span style='color:#8a8f98'>Kristalle scannen · Modell exportieren · passenden Sockel bauen</span>")
        L.addWidget(title)

        g_img = QGroupBox("1 · Fotos")
        gi = QVBoxLayout(g_img)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(96, 72))
        self.list.setGridSize(QSize(112, 100))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        self.list.setMinimumHeight(150)
        self.drop_hint = QLabel("Fotos oder Ordner hierher ziehen\n(JPG, PNG, iPhone-HEIC)")
        self.drop_hint.setAlignment(Qt.AlignCenter)
        self.drop_hint.setStyleSheet("color:#6e7681; border:2px dashed #3d424b; border-radius:8px; padding:30px;")
        gi.addWidget(self.drop_hint)
        gi.addWidget(self.list)
        self.list.hide()
        row = QHBoxLayout()
        b_add = QPushButton("Fotos hinzufügen…")
        b_add.clicked.connect(self._add_files)
        b_dir = QPushButton("Ordner…")
        b_dir.clicked.connect(self._add_dir)
        b_rm = QPushButton("Auswahl entfernen")
        b_rm.clicked.connect(self._remove_selected)
        b_clr = QPushButton("Alle leeren")
        b_clr.clicked.connect(self._clear)
        for b in (b_add, b_dir, b_rm, b_clr):
            row.addWidget(b)
        gi.addLayout(row)
        self.summary = QLabel("Noch keine Fotos.")
        self.summary.setStyleSheet("color:#8a8f98")
        gi.addWidget(self.summary)
        L.addWidget(g_img, 1)

        g_set = QGroupBox("2 · Einstellungen")
        gs = QGridLayout(g_set)
        gs.addWidget(QLabel("Qualität:"), 0, 0)
        self.preset = QComboBox()
        self.preset.addItems(list(PRESETS))
        self.preset.setCurrentText("Standard")
        self.preset.setToolTip("Schnell: Test · Standard: empfohlen · Hoch: feinere Details, dauert deutlich länger")
        gs.addWidget(self.preset, 0, 1)
        self.use_sheet = QCheckBox("Maßstabsbogen verwenden (echte mm, automatische Ausrichtung)")
        self.use_sheet.setChecked(True)
        self.use_sheet.toggled.connect(self._sheet_toggled)
        gs.addWidget(self.use_sheet, 1, 0, 1, 2)
        self.sheet_fmt = QComboBox()
        self.sheet_fmt.addItems(["A4 – Teile bis ca. 9 cm", "A3 – Teile bis ca. 13 cm"])
        self.sheet_fmt.setToolTip("Welcher Bogen beim Fotografieren benutzt wurde, erkennt das Programm "
                                  "automatisch – diese Auswahl gilt nur fürs Drucken.")
        gs.addWidget(self.sheet_fmt, 2, 0)
        b_sheet = QPushButton("Bogen als PDF speichern…")
        b_sheet.clicked.connect(self._save_sheet)
        gs.addWidget(b_sheet, 2, 1)
        self.lbl_len = QLabel("Ohne Bogen – längste Kante (mm):")
        gs.addWidget(self.lbl_len, 3, 0)
        self.longest = QDoubleSpinBox()
        self.longest.setRange(0, 2000)
        self.longest.setDecimals(1)
        self.longest.setSpecialValueText("unbekannt")
        self.longest.setToolTip("Mit dem Messschieber die längste Abmessung messen. 0 = ohne Maßstab")
        gs.addWidget(self.longest, 3, 1)
        gs.addWidget(QLabel("Bodenschnitt (mm):"), 4, 0)
        self.cut = QDoubleSpinBox()
        self.cut.setRange(0.0, 10.0)
        self.cut.setSingleStep(0.1)
        self.cut.setValue(0.6)
        self.cut.setToolTip("So viel wird unten abgeschnitten, um Papier/Tisch sauber zu entfernen")
        gs.addWidget(self.cut, 4, 1)
        gs.addWidget(QLabel("Kontrolllinie gemessen:"), 5, 0)
        self.ctrl_line = QDoubleSpinBox()
        self.ctrl_line.setRange(90.0, 110.0)
        self.ctrl_line.setDecimals(1)
        self.ctrl_line.setSingleStep(0.1)
        self.ctrl_line.setValue(100.0)
        self.ctrl_line.setSuffix(" mm")
        self.ctrl_line.setToolTip("Die 100-mm-Linie auf dem ausgedruckten Bogen mit Lineal/Messschieber "
                                  "nachmessen. Weicht sie ab (z. B. 97,0 mm), wird der Maßstab korrigiert.")
        gs.addWidget(self.ctrl_line, 5, 1)
        self.hull_cb = QCheckBox("Silhouetten-Hülle aus den Fotos berechnen (empfohlen für Kristalle)")
        self.hull_cb.setChecked(True)
        self.hull_cb.setToolTip("Glänzende/durchscheinende Kristalle werden von der Photogrammetrie etwas zu "
                                "klein erfasst. Die Umrisse in den Fotos liefern eine Hülle, die nie kleiner ist "
                                "als der Kristall – nutzbar beim Export und im Sockel-Assistenten.")
        gs.addWidget(self.hull_cb, 6, 0, 1, 2)
        L.addWidget(g_set)
        self._sheet_toggled(True)

        g_run = QGroupBox("3 · Erstellen")
        gr = QVBoxLayout(g_run)
        self.btn_start = QPushButton("3D-Modell erstellen")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel = QPushButton("Abbrechen")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_cancel.setEnabled(False)
        self.stage_lbl = QLabel("Bereit.")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFormat("%p %")
        gr.addWidget(self.btn_start)
        gr.addWidget(self.stage_lbl)
        prow = QHBoxLayout()
        prow.addWidget(self.bar, 1)
        prow.addWidget(self.btn_cancel)
        gr.addLayout(prow)
        # Linke Spalte: Fotos + Einstellungen scrollbar, „Erstellen“ immer sichtbar unten.
        # (Auf niedrigen Bildschirmen bzw. mit Windows-Skalierung 125–150 % passt sonst nicht alles in
        # die Höhe, und Qt quetscht die Felder übereinander.)
        left_scroll = QScrollArea()
        left_scroll.setWidget(left)
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_col = QWidget()
        LC = QVBoxLayout(left_col)
        LC.setContentsMargins(0, 0, 0, 0)
        LC.addWidget(left_scroll, 1)
        LC.addWidget(g_run)
        left_col.setMinimumWidth(left.sizeHint().width() + left_scroll.verticalScrollBar().sizeHint().width() + 8)
        split.addWidget(left_col)

        # rechts: Tabs
        tabs = QTabWidget()
        prev = QWidget()
        P = QVBoxLayout(prev)
        self.viewer = MeshViewer()
        P.addWidget(self.viewer, 1)
        self.info = QLabel("")
        self.info.setStyleSheet("font-size:14px; padding:6px;")
        self.info.setWordWrap(True)
        P.addWidget(self.info)
        P.addWidget(self._build_export())
        tabs.addTab(prev, "3D-Vorschau && Export")
        guide = QTextBrowser()
        guide.setHtml(GUIDE)
        tabs.addTab(guide, "Anleitung")
        self.logbox = QPlainTextEdit()
        self.logbox.setReadOnly(True)
        self.logbox.setFont(QFont("Consolas", 9))
        self.logbox.setMaximumBlockCount(5000)
        tabs.addTab(self.logbox, "Protokoll")
        self.tabs = tabs
        split.addWidget(tabs)
        split.setSizes([480, 840])
        self.main_tabs.addTab(root, "① Nur Modell")
        self.wizard = SockelWizard(log=self._log)
        self.main_tabs.addTab(self.wizard, "② Sockel-Assistent")

    def _build_export(self) -> QWidget:
        g = QGroupBox("Modell exportieren (ohne Sockel) – echte mm")
        G = QGridLayout(g)
        G.addWidget(QLabel("Name:"), 0, 0)
        self.exp_name = QLineEdit("kristall")
        G.addWidget(self.exp_name, 0, 1)
        G.addWidget(QLabel("Ausrichtung:"), 0, 2)
        self.exp_orient = QComboBox()
        for k, v in mexport.ORIENT.items():
            self.exp_orient.addItem(v, k)
        G.addWidget(self.exp_orient, 0, 3)
        fr = QHBoxLayout()
        self.exp_fmt = {}
        for k, lbl, on, tip in [("stl", "STL", True, "Für Slicer und fast alle Programme"),
                                ("obj", "OBJ", False, "Für 3D-/Render-Programme"),
                                ("3mf", "3MF", True, "Moderner Slicer-Standard, kompakt, mit Einheit mm"),
                                ("step", "STEP", True, "Für CAD: öffnet als Volumenkörper (facettiert, "
                                                        "max. 20.000 Flächen)")]:
            cb = QCheckBox(lbl)
            cb.setChecked(on)
            cb.setToolTip(tip)
            self.exp_fmt[k] = cb
            fr.addWidget(cb)
        fr.addStretch(1)
        G.addWidget(QLabel("Formate:"), 1, 0)
        G.addLayout(fr, 1, 1, 1, 3)
        self.exp_hull = QCheckBox("Mit Silhouetten-Hülle ergänzen (max. 1,5 mm, Modell wird neu vernetzt)")
        self.exp_hull.setToolTip("Ergänzt Stellen, an denen der Scan laut den Foto-Umrissen zu klein ist "
                                 "(typisch bei glänzenden Kristallen und der Auflageseite).")
        self.exp_hull.setEnabled(False)
        G.addWidget(self.exp_hull, 2, 0, 1, 4)
        row = QHBoxLayout()
        self.btn_export = QPushButton("Exportieren…")
        self.btn_export.clicked.connect(lambda: self._export(ask=True))
        self.btn_cad = QPushButton("Im CAD-Programm öffnen")
        self.btn_cad.clicked.connect(self._open_cad)
        self.btn_folder = QPushButton("Ordner öffnen")
        self.btn_folder.clicked.connect(self._open_folder)
        b_set = QPushButton("Einstellungen…")
        b_set.clicked.connect(lambda: SettingsDialog(self).exec())
        for b in (self.btn_export, self.btn_cad, self.btn_folder):
            b.setEnabled(False)
            row.addWidget(b)
        row.addWidget(b_set)
        G.addLayout(row, 3, 0, 1, 4)
        row2 = QHBoxLayout()
        b_load = QPushButton("Modell laden…")
        b_load.setToolTip("Einen früheren Scan (modell.stl) laden – eine huelle.npz daneben wird mitbenutzt")
        b_load.clicked.connect(self._load_model)
        self.btn_to_wizard = QPushButton("Weiter zum Sockel-Assistenten  ▶")
        self.btn_to_wizard.setEnabled(False)
        self.btn_to_wizard.clicked.connect(lambda: self.main_tabs.setCurrentWidget(self.wizard))
        row2.addWidget(b_load)
        row2.addStretch(1)
        row2.addWidget(self.btn_to_wizard)
        G.addLayout(row2, 4, 0, 1, 4)
        self.model_mesh = None
        self.model_hull = None
        self.model_dir: Path | None = None
        self.export_files: dict = {}
        self._exp_busy = False
        return g

    # ----- Modell / Export -----
    def set_model(self, mesh, hull, folder: Path, source: str, info: str = ""):
        self.model_mesh, self.model_hull, self.model_dir = mesh, hull, folder
        self.export_files = {}
        self.viewer.show_mesh(mesh)
        e = mesh.extents
        self.info.setText(info or f"<b>{source}</b> · {e[0]:.1f} × {e[1]:.1f} × {e[2]:.1f} mm"
                          + (" · Silhouetten-Hülle vorhanden" if hull is not None else ""))
        self.exp_hull.setEnabled(hull is not None)
        self.exp_hull.setChecked(False)
        self.btn_export.setEnabled(True)
        self.btn_cad.setEnabled(True)
        self.btn_folder.setEnabled(True)
        self.btn_to_wizard.setEnabled(True)
        self.wizard.set_crystal(mesh, hull, folder / "sockel", source=source)

    def _load_model(self):
        f, _ = QFileDialog.getOpenFileName(self, "Modell laden", "", "3D-Modelle (*.stl *.obj *.ply *.3mf)")
        if not f:
            return
        import trimesh
        from .silhouette import VoxelHull
        try:
            m = trimesh.load(f, force="mesh")
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Datei konnte nicht gelesen werden: {e}")
            return
        p = Path(f)
        hull = None
        if (p.parent / "huelle.npz").exists():
            try:
                hull = VoxelHull.load(p.parent / "huelle.npz")
            except Exception:
                hull = None
        self.set_model(m, hull, p.parent, p.name)

    def _formats(self) -> list[str]:
        return [k for k, cb in self.exp_fmt.items() if cb.isChecked()]

    def _export(self, ask: bool, then=None):
        if self.model_mesh is None or self._exp_busy:
            return
        fmts = self._formats()
        if not fmts:
            QMessageBox.information(self, APP_NAME, "Bitte mindestens ein Format wählen.")
            return
        out = Path(str(store().value("export/dir", "") or (self.model_dir / "export")))
        if ask:
            d = QFileDialog.getExistingDirectory(self, "Ordner für den Export wählen", str(out))
            if not d:
                return
            out = Path(d)
            store().setValue("export/dir", d)
        name = self.exp_name.text().strip() or "kristall"
        hull = self.model_hull if (self.exp_hull.isChecked() and self.exp_hull.isEnabled()) else None
        orient = self.exp_orient.currentData()
        mesh = self.model_mesh
        self._exp_busy = True
        self.btn_export.setEnabled(False)
        self.btn_export.setText("Exportiere …")
        msgs = []
        self._exp_ctx = (out, msgs, then)
        job = _Job(lambda: mexport.export_model(mesh, out, name, fmts, orient=orient, hull=hull,
                                                log=msgs.append), 0)
        # gebundene Methoden: Qt stellt die Ergebnisse sicher im Hauptthread zu
        job.sig.done.connect(self._export_done, Qt.QueuedConnection)
        job.sig.failed.connect(self._export_failed, Qt.QueuedConnection)
        self.pool.start(job)

    def _export_done(self, res, _g):
        out, msgs, then = self._exp_ctx
        self._exp_busy = False
        self.btn_export.setEnabled(True)
        self.btn_export.setText("Exportieren…")
        for m in msgs:
            self._log(m)
        self.export_files = res.files
        sz = res.size_mm
        self.info.setText(f"<b>Exportiert</b> nach {out}: " + ", ".join(p.name for p in res.files.values())
                          + f"<br>{sz[0]:.1f} × {sz[1]:.1f} × {sz[2]:.1f} mm"
                          + (" · mit Silhouetten-Hülle" if res.hull_used else ""))
        if then:
            then()

    def _export_failed(self, msg, _g):
        self._exp_busy = False
        self.btn_export.setEnabled(True)
        self.btn_export.setText("Exportieren…")
        QMessageBox.warning(self, APP_NAME, f"Export fehlgeschlagen:\n{msg}")

    def _cad_file(self):
        for k in ("step", "3mf", "stl", "obj"):
            if k in self.export_files and self.export_files[k].exists():
                return self.export_files[k]
        return None

    def _open_cad(self):
        f = self._cad_file()
        if f:
            open_in_cad(f, self)
        else:   # noch nicht exportiert: mit den aktuellen Einstellungen in den Projektordner
            self._export(ask=False, then=lambda: self._cad_file() and open_in_cad(self._cad_file(), self))

    def _open_folder(self):
        f = self._cad_file()
        open_path(f.parent if f else (self.model_dir or Path.home()))

    # ----- Fotos -----
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self._add_paths([u.toLocalFile() for u in e.mimeData().urls()])

    def _add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Fotos wählen", "",
                                                "Bilder (*.jpg *.jpeg *.png *.heic *.heif *.tif *.tiff)")
        self._add_paths(files)

    def _add_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Ordner mit Fotos wählen")
        if d:
            self._add_paths([d])

    def _add_paths(self, paths):
        new = [p for p in imageprep.collect_images(paths) if str(p) not in self.checks]
        for p in new:
            key = str(p)
            self.checks[key] = imageprep.ImageCheck(p, status="pending")
            it = QListWidgetItem(dot_icon(STATUS_COLORS["pending"]), p.name[:16])
            it.setData(Qt.UserRole, key)
            it.setToolTip("wird geprüft…")
            self.list.addItem(it)
            self.items[key] = it
            task = CheckTask(p)
            task.signals.done.connect(self._on_checked)
            self.pool.start(task)
        if self.checks:
            self.drop_hint.hide()
            self.list.show()
        self._update_summary()

    def _on_checked(self, c: imageprep.ImageCheck):
        key = str(c.path)
        if key not in self.checks:
            return
        self.checks[key] = c
        it = self.items[key]
        try:
            img = imageprep.load_rgb(c.path, 200)
            from PIL.ImageQt import ImageQt
            pm = QPixmap.fromImage(ImageQt(img))
            canvas = QPixmap(96, 72)
            canvas.fill(Qt.transparent)
            p = QPainter(canvas)
            sc = pm.scaled(96, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap((96 - sc.width()) // 2, (72 - sc.height()) // 2, sc)
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor(STATUS_COLORS[c.status]))
            p.setPen(QColor("#15171b"))
            p.drawEllipse(78, 54, 15, 15)
            p.end()
            it.setIcon(QIcon(canvas))
        except Exception:
            it.setIcon(dot_icon(STATUS_COLORS[c.status]))
        txt = {"ok": "gut", "warn": "nutzbar", "bad": "wird aussortiert"}[c.status]
        it.setToolTip(f"{c.path.name}\n{c.width}×{c.height}px · Schärfe {c.sharpness:.0f}\n{txt}"
                      + (": " + ", ".join(c.reasons) if c.reasons else ""))
        self._update_summary()

    def _remove_selected(self):
        for it in self.list.selectedItems():
            key = it.data(Qt.UserRole)
            self.checks.pop(key, None)
            self.items.pop(key, None)
            self.list.takeItem(self.list.row(it))
        self._update_summary()

    def _clear(self):
        self.checks.clear()
        self.items.clear()
        self.list.clear()
        self.list.hide()
        self.drop_hint.show()
        self._update_summary()

    def _update_summary(self):
        cs = list(self.checks.values())
        if not cs:
            self.summary.setText("Noch keine Fotos.")
            return
        n = {k: sum(c.status == k for c in cs) for k in STATUS_COLORS}
        tip = ""
        usable = n["ok"] + n["warn"]
        if n["pending"] == 0:
            if usable < 20:
                tip = " – Tipp: mindestens 40 Fotos für ein gutes Ergebnis"
            elif usable > 250:
                tip = " – viele Fotos: die Berechnung dauert lange"
        self.summary.setText(
            f"<span style='color:{STATUS_COLORS['ok']}'>● {n['ok']} gut</span> &nbsp; "
            f"<span style='color:{STATUS_COLORS['warn']}'>● {n['warn']} nutzbar</span> &nbsp; "
            f"<span style='color:{STATUS_COLORS['bad']}'>● {n['bad']} aussortiert</span>"
            + (f" &nbsp; ⏳ {n['pending']} in Prüfung" if n["pending"] else "") + tip)

    # ----- Einstellungen -----
    def _sheet_toggled(self, on):
        self.longest.setEnabled(not on)
        self.lbl_len.setEnabled(not on)

    def _save_sheet(self):
        fmt = self.sheet_fmt.currentText()[:2]
        f, _ = QFileDialog.getSaveFileName(self, f"Maßstabsbogen {fmt} speichern",
                                           str(Path.home() / f"ScanForge_Massstabsbogen_{fmt}.pdf"), "PDF (*.pdf)")
        if f:
            markers.make_sheet(Path(f), fmt=fmt)
            open_path(Path(f))

    # ----- Ablauf -----
    def _start(self):
        cs = list(self.checks.values())
        if any(c.status == "pending" for c in cs):
            QMessageBox.information(self, APP_NAME, "Die Fotos werden noch geprüft – einen Moment bitte.")
            return
        usable = [c for c in cs if c.usable]
        if len(usable) < 8:
            QMessageBox.warning(self, APP_NAME, "Bitte mindestens 8 brauchbare Fotos hinzufügen (empfohlen: 40+).")
            return
        ws = workspace_root() / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        ws.mkdir(parents=True, exist_ok=True)
        s = Settings(preset=self.preset.currentText(), use_sheet=self.use_sheet.isChecked(),
                     cut_mm=self.cut.value(),
                     target_longest_mm=self.longest.value() or None,
                     control_line_mm=self.ctrl_line.value(),
                     hull=self.hull_cb.isChecked())
        self.logbox.clear()
        self._log(f"{APP_NAME} {VERSION} – Projekt: {ws}")
        self._thread = QThread()
        self.worker = Worker(usable, ws, s)
        self.worker.moveToThread(self._thread)
        self._thread.started.connect(self.worker.run)
        q = Qt.QueuedConnection  # Oberfläche nur aus dem Hauptthread ändern
        self.worker.log.connect(self._log, q)
        self.worker.stage.connect(self._on_stage, q)
        self.worker.progress.connect(self._on_progress, q)
        self.worker.finished.connect(self._done, q)
        self.worker.failed.connect(self._failed, q)
        for sig in (self.worker.finished, self.worker.failed):
            sig.connect(self._thread.quit)
        self.btn_start.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.bar.setValue(0)
        self.t_start = time.time()
        self.timer.start()
        self._thread.start()

    def _on_stage(self, name: str):
        self.stage_lbl.setText(f"<b>{name}</b> …")

    def _on_progress(self, frac: float):
        self.bar.setValue(int(frac * 1000))

    def _tick(self):
        el = int(time.time() - self.t_start)
        frac = self.bar.value() / 1000
        eta = ""
        if frac > 0.08:
            rest = int(el / frac - el)
            eta = f" · noch ca. {rest // 60} min" if rest > 60 else " · gleich fertig"
        self.bar.setFormat(f"%p %  ·  {el // 60}:{el % 60:02d}{eta}")

    def _cancel(self):
        if self.worker:
            self.worker.pipe.cancel()
            self.stage_lbl.setText("Wird abgebrochen …")

    def _log(self, s: str):
        self.logbox.appendPlainText(s)

    def _finish_ui(self):
        self.timer.stop()
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)

    def _done(self, res):
        self._finish_ui()
        self.result = res
        self.bar.setValue(1000)
        self.stage_lbl.setText("<b style='color:#3fb950'>Fertig!</b>")
        import trimesh
        r = res.report
        unit = "mm" if r.scaled else "(ohne Maßstab)"
        vol = f" · Volumen {r.volume_cm3:.1f} cm³" if r.volume_cm3 else ""
        warn = "" if r.watertight else ("<br><span style='color:#d29922'>Hinweis: Das Modell ist nicht ganz "
                                        "geschlossen – die meisten Slicer reparieren das automatisch.</span>")
        info = (f"<b>Größe:</b> {r.size_mm[0]:.1f} × {r.size_mm[1]:.1f} × {r.size_mm[2]:.1f} {unit}"
                f"{vol} · {r.faces:,} Dreiecke · Maßstab: {res.scale_source}".replace(",", ".") + warn
                + "<br>Jetzt exportieren oder im Reiter <b>② Sockel-Assistent</b> einen Sockel bauen.")
        hull = None
        if res.hull_path:
            from .silhouette import VoxelHull
            try:
                hull = VoxelHull.load(res.hull_path)
            except Exception:
                hull = None
        self.set_model(trimesh.load(res.stl, force="mesh"), hull, res.stl.parent,
                       res.stl.parent.parent.name, info=info)
        self.tabs.setCurrentIndex(0)

    def _failed(self, msg):
        self._finish_ui()
        self.stage_lbl.setText("<b style='color:#f85149'>Nicht erfolgreich</b>")
        self._log("FEHLER: " + msg)
        if msg != "Abgebrochen.":
            QMessageBox.warning(self, APP_NAME, msg + "\n\nDetails im Tab „Protokoll“. Tipps im Tab „Anleitung“.")

    def closeEvent(self, e):
        if self.worker and self.btn_cancel.isEnabled():
            if QMessageBox.question(self, APP_NAME, "Berechnung läuft noch. Wirklich beenden?") != QMessageBox.Yes:
                e.ignore()
                return
            self.worker.pipe.cancel()
            self._thread.quit()
            self._thread.wait(3000)
        e.accept()


def log_dir() -> Path:
    d = workspace_root().parent / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def install_crash_logging():
    """Fehler, die sonst lautlos zum Absturz führen, in eine Datei schreiben."""
    import faulthandler
    import traceback
    d = log_dir()
    log_file = open(d / "scanforge.log", "a", encoding="utf-8", buffering=1)
    log_file.write(f"\n===== Start {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
    # Fensterprogramm (exe) hat keine Konsole: stdout/stderr sind None
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file
    faulthandler.enable(log_file)  # auch harte Abstürze protokollieren

    def hook(etype, value, tb):
        txt = "".join(traceback.format_exception(etype, value, tb))
        log_file.write(txt)
        try:
            QMessageBox.critical(None, APP_NAME, f"Unerwarteter Fehler:\n{value}\n\n"
                                 f"Details: {d / 'scanforge.log'}")
        except Exception:
            pass
    sys.excepthook = hook
    threading_hook = getattr(__import__("threading"), "excepthook", None)
    if threading_hook:
        __import__("threading").excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


def run():
    install_crash_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(STYLE)
    icon = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent)) / "assets" / "icon.ico"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())
