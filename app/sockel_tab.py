"""Tab „Sockel“: passenden Sockel für einen gescannten Kristall einstellen und erzeugen."""
from __future__ import annotations

import shutil
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QScrollArea, QSplitter, QVBoxLayout, QWidget)
from PySide6.QtCore import Qt

from . import sockel as sk
from .silhouette import VoxelHull
from .viewer import MeshViewer

HELP = (
    "<b>So passt der Kristall:</b> <i>Spiel</i> = Luft rundum für Kleber und Drucktoleranz "
    "(0,3–0,6 mm bei FDM, 0,2 mm bei Resin). Erst die <i>Passprobe</i> drucken (dünne Wand, "
    "wenige Minuten) – sitzt sie gut, den Sockel drucken. Ist sie zu eng/zu weit, Spiel um "
    "0,2 mm ändern. Für die genaueste Größe die längste Länge des Kristalls mit dem "
    "Messschieber messen und unten eintragen."
)


def spin(lo, hi, val, step=0.1, dec=1, suffix=" mm", special=None, tip=""):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    if special:
        s.setSpecialValueText(special)
    if tip:
        s.setToolTip(tip)
    return s


class _Sig(QObject):
    done = Signal(object)
    failed = Signal(str)
    log = Signal(str)


class _Job(QRunnable):
    def __init__(self, mesh, settings, hull):
        super().__init__()
        self.mesh, self.s, self.hull, self.sig = mesh, settings, hull, _Sig()

    def run(self):
        try:
            self.sig.done.emit(sk.make_sockel(self.mesh, self.s, hull=self.hull, log=self.sig.log.emit))
        except Exception as e:
            self.sig.log.emit(traceback.format_exc())
            self.sig.failed.emit(str(e))


class SockelTab(QWidget):
    def __init__(self, log=print, parent=None):
        super().__init__(parent)
        self.log = log
        self.mesh = None
        self.hull = None
        self.out_dir: Path | None = None
        self.res: sk.SockelResult | None = None
        self.files: dict | None = None
        self._busy = False
        self._build()

    # ------------------------------------------------------------ Aufbau
    def _build(self):
        outer = QHBoxLayout(self)
        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split)

        form = QWidget()
        F = QVBoxLayout(form)
        row = QHBoxLayout()
        b_load = QPushButton("Kristall-STL laden…")
        b_load.setToolTip("Einen früheren Scan (modell.stl) laden. Liegt daneben eine huelle.npz, "
                          "wird die Silhouetten-Hülle mitbenutzt.")
        b_load.clicked.connect(self._load)
        row.addWidget(b_load)
        F.addLayout(row)
        self.src_lbl = QLabel("Noch kein Kristall – erst scannen oder eine STL laden.")
        self.src_lbl.setWordWrap(True)
        self.src_lbl.setStyleSheet("color:#8a8f98")
        F.addWidget(self.src_lbl)

        g1 = QGroupBox("Lage des Kristalls")
        G = QGridLayout(g1)
        self.orient = QComboBox()
        for k, v in sk.ORIENTATIONS.items():
            self.orient.addItem(v, k)
        G.addWidget(QLabel("Ausrichtung:"), 0, 0)
        G.addWidget(self.orient, 0, 1)
        self.tilt_x = spin(-45, 45, 0, 1, 0, "°", tip="Kristall nach vorn/hinten neigen")
        self.tilt_y = spin(-45, 45, 0, 1, 0, "°", tip="Kristall nach links/rechts neigen")
        self.rot_z = spin(-180, 180, 0, 5, 0, "°", tip="Kristall auf dem Sockel drehen (Schauseite nach vorn)")
        G.addWidget(QLabel("Neigung vor/zurück:"), 1, 0)
        G.addWidget(self.tilt_x, 1, 1)
        G.addWidget(QLabel("Neigung seitlich:"), 2, 0)
        G.addWidget(self.tilt_y, 2, 1)
        G.addWidget(QLabel("Drehung:"), 3, 0)
        G.addWidget(self.rot_z, 3, 1)
        F.addWidget(g1)

        g2 = QGroupBox("Passung")
        G = QGridLayout(g2)
        self.depth = spin(0, 60, 0, 0.5, 1, special="automatisch",
                          tip="Wie tief der Kristall im Sockel steckt (ab seinem tiefsten Punkt)")
        self.clear = spin(0.0, 3.0, 0.4, 0.1, 2, tip="Luft pro Seite für Kleber + Drucktoleranz")
        self.gap = spin(0.0, 2.0, 0.3, 0.1, 2, tip="Luft unter dem Kristall")
        self.true_len = spin(0, 300, 0, 0.1, 1, special="nicht gemessen",
                             tip="Längste Länge des Kristalls mit dem Messschieber gemessen – "
                                 "korrigiert den Maßstab exakt")
        self.use_hull = QCheckBox("Silhouetten-Hülle aus den Fotos verwenden (empfohlen)")
        self.use_hull.setChecked(True)
        self.use_hull.setToolTip("Gleicht aus, dass der Scan bei glänzenden/durchscheinenden Kristallen "
                                 "etwas zu klein ausfällt")
        G.addWidget(QLabel("Einlasstiefe:"), 0, 0)
        G.addWidget(self.depth, 0, 1)
        G.addWidget(QLabel("Spiel seitlich:"), 1, 0)
        G.addWidget(self.clear, 1, 1)
        G.addWidget(QLabel("Spiel unten:"), 2, 0)
        G.addWidget(self.gap, 2, 1)
        G.addWidget(QLabel("Gemessene Länge:"), 3, 0)
        G.addWidget(self.true_len, 3, 1)
        self.len_hint = QLabel("")
        self.len_hint.setStyleSheet("color:#8a8f98")
        G.addWidget(self.len_hint, 4, 0, 1, 2)
        G.addWidget(self.use_hull, 5, 0, 1, 2)
        self.smooth = QCheckBox("Kristallflächen glätten (gerade Kanten, gleichmäßiger Spalt)")
        self.smooth.setChecked(True)
        self.smooth.setToolTip("Jede Schicht wird als konvexes Vieleck geformt – die Öffnung folgt den "
                               "geraden Kristallflächen statt dem Scan-Rauschen. Für Stufen mit "
                               "einspringenden Formen ausschalten.")
        G.addWidget(self.smooth, 6, 0, 1, 2)
        F.addWidget(g2)

        g3 = QGroupBox("Sockelform")
        G = QGridLayout(g3)
        self.shape = QComboBox()
        for k, v in sk.SHAPES.items():
            self.shape.addItem(v, k)
        self.wall = spin(1.5, 60, 5.0, 0.5, 1, tip="Randbreite um die Öffnung")
        self.floor = spin(0.8, 20, 3.0, 0.5, 1, tip="Bodenstärke unter dem Kristall")
        self.plinth = spin(0, 80, 0, 1, 1, tip="Sockel zusätzlich erhöhen")
        self.chamfer = spin(0, 10, 1.2, 0.2, 1, tip="Abgeschrägte Oberkante")
        self.tip = spin(0, 40, 12, 1, 0, "°", tip="Der Sockel wird so breit, dass der Kristall erst ab "
                                                   "diesem Neigungswinkel umkippen würde")
        for i, (lbl, w) in enumerate([("Form:", self.shape), ("Rand:", self.wall), ("Boden:", self.floor),
                                      ("Podest:", self.plinth), ("Fase:", self.chamfer),
                                      ("Kippsicher bis:", self.tip)]):
            G.addWidget(QLabel(lbl), i, 0)
            G.addWidget(w, i, 1)
        F.addWidget(g3)

        self.btn_make = QPushButton("Sockel berechnen")
        self.btn_make.setObjectName("primary")
        self.btn_make.clicked.connect(self.compute)
        self.btn_make.setEnabled(False)
        F.addWidget(self.btn_make)
        tip = QLabel(HELP)
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#a0a6af; font-size:12px;")
        F.addWidget(tip)
        F.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(form)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(form.sizeHint().width() + 24)
        split.addWidget(scroll)

        right = QWidget()
        R = QVBoxLayout(right)
        self.viewer = MeshViewer()
        R.addWidget(self.viewer, 1)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setStyleSheet("font-size:13px; padding:6px;")
        R.addWidget(self.info)
        r2 = QHBoxLayout()
        self.b_save = QPushButton("Sockel speichern unter…")
        self.b_save.clicked.connect(lambda: self._save("sockel"))
        self.b_probe = QPushButton("Passprobe speichern…")
        self.b_probe.clicked.connect(lambda: self._save("passprobe"))
        self.b_set = QPushButton("Passproben-Set (3 Spiele)…")
        self.b_set.setToolTip("Drei dünne Passproben nebeneinander: Spiel −0,2 / ±0 / +0,2 mm "
                              "(1/2/3 Nasen am Fuß). Einmal drucken, die schönste Passung wählen "
                              "und deren Spiel einstellen.")
        self.b_set.clicked.connect(self._save_set)
        self.b_dir = QPushButton("Ordner öffnen")
        self.b_dir.clicked.connect(self._open_dir)
        for b in (self.b_save, self.b_probe, self.b_set, self.b_dir):
            b.setEnabled(False)
            r2.addWidget(b)
        R.addLayout(r2)
        split.addWidget(right)
        split.setSizes([form.sizeHint().width() + 24, 560])
        split.setStretchFactor(1, 1)

    # ------------------------------------------------------------ Daten
    def set_crystal(self, mesh, hull=None, out_dir: Path | None = None, result=None, source=""):
        self.mesh, self.hull, self.out_dir = mesh, hull, out_dir
        L = max(mesh.extents)
        self.len_hint.setText(f"Längste Länge laut Scan: {L:.1f} mm")
        self.src_lbl.setText(f"Kristall: {source} · {mesh.extents[0]:.1f} × {mesh.extents[1]:.1f} × "
                             f"{mesh.extents[2]:.1f} mm" + (" · mit Silhouetten-Hülle" if hull else ""))
        self.use_hull.setEnabled(hull is not None)
        self.btn_make.setEnabled(True)
        if result is not None:
            self._show(result, sk.export(result, out_dir) if out_dir else None)

    def settings(self) -> sk.SockelSettings:
        return sk.SockelSettings(
            orientation=self.orient.currentData(), tilt_x_deg=self.tilt_x.value(),
            tilt_y_deg=self.tilt_y.value(), rot_z_deg=self.rot_z.value(),
            depth_mm=self.depth.value() or None, clearance_mm=self.clear.value(),
            floor_gap_mm=self.gap.value(), wall_mm=self.wall.value(), floor_mm=self.floor.value(),
            plinth_mm=self.plinth.value(), chamfer_mm=self.chamfer.value(),
            shape=self.shape.currentData(), min_tip_deg=self.tip.value(),
            use_hull=self.use_hull.isChecked(), smooth=self.smooth.isChecked(),
            true_length_mm=self.true_len.value() or None)

    def _load(self):
        f, _ = QFileDialog.getOpenFileName(self, "Kristall-Scan laden", "", "3D-Modelle (*.stl *.obj *.ply)")
        if not f:
            return
        import trimesh
        try:
            m = trimesh.load(f, force="mesh")
        except Exception as e:
            QMessageBox.warning(self, "Sockel", f"Datei konnte nicht gelesen werden: {e}")
            return
        p = Path(f)
        hull = None
        hp = p.parent / "huelle.npz"
        if hp.exists():
            try:
                hull = VoxelHull.load(hp)
            except Exception:
                hull = None
        out = p.parent / f"{p.stem}_sockel"
        self.set_crystal(m, hull, out, source=p.name)
        self.compute()

    # ------------------------------------------------------------ Berechnen
    def compute(self):
        if self.mesh is None or self._busy:
            return
        self._busy = True
        self.btn_make.setEnabled(False)
        self.btn_make.setText("Wird berechnet …")
        job = _Job(self.mesh, self.settings(), self.hull)
        job.sig.log.connect(self.log, Qt.QueuedConnection)
        job.sig.done.connect(self._done, Qt.QueuedConnection)
        job.sig.failed.connect(self._failed, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def _reset_btn(self):
        self._busy = False
        self.btn_make.setEnabled(True)
        self.btn_make.setText("Sockel berechnen")

    def _done(self, res):
        self._reset_btn()
        files = sk.export(res, self.out_dir) if self.out_dir else None
        self._show(res, files)

    def _failed(self, msg):
        self._reset_btn()
        QMessageBox.warning(self, "Sockel", f"Sockel konnte nicht erzeugt werden:\n{msg}")

    def _show(self, res: sk.SockelResult, files):
        self.res, self.files = res, files
        self.viewer.show_meshes([(res.sockel, (0.95, 0.55, 0.2, 1.0)),
                                 (res.kristall, (0.55, 0.6, 0.7, 0.55))])
        tip_col = "#3fb950" if res.tip_angle_deg >= 10 else "#d29922"
        hull = (f" · Hülle aus Fotos: +{res.hull_added_mm:.2f} mm" if res.hull_used else "")
        scale = (f" · Maßkorrektur ×{res.scale_factor:.3f}" if abs(res.scale_factor - 1) > 1e-6 else "")
        notes = "".join(f"<br><span style='color:#d29922'>Hinweis: {n}</span>" for n in res.notes)
        self.info.setText(
            f"<b>Sockel:</b> {res.size_mm[0]:.1f} × {res.size_mm[1]:.1f} × {res.size_mm[2]:.1f} mm · "
            f"<b>Öffnung:</b> {res.opening_mm[0]:.1f} × {res.opening_mm[1]:.1f} mm · "
            f"Einlasstiefe {res.depth_mm:.1f} mm<br>"
            f"<span style='color:{tip_col}'>Kippt erst ab {res.tip_angle_deg:.0f}° Neigung</span>"
            f"{hull}{scale}{notes}"
            + (f"<br>Gespeichert: {files['sockel'].name}, {files['passprobe'].name}" if files else ""))
        for b in (self.b_save, self.b_probe, self.b_set, self.b_dir):
            b.setEnabled(True)
        self.b_dir.setEnabled(bool(files))

    def _save(self, key):
        if not self.res:
            return
        name = "sockel.stl" if key == "sockel" else "sockel_passprobe.stl"
        f, _ = QFileDialog.getSaveFileName(self, "Speichern", str(Path.home() / name), "STL (*.stl)")
        if not f:
            return
        if self.files and key in self.files:
            shutil.copy(self.files[key], f)
        else:
            (self.res.sockel if key == "sockel" else self.res.passprobe).export(f)

    def _save_set(self):
        if self.mesh is None:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Passproben-Set speichern",
                                           str((self.out_dir or Path.home()) / "passproben_set.stl"), "STL (*.stl)")
        if not f:
            return
        try:
            m, vals = sk.make_probe_set(self.mesh, self.settings(), hull=self.hull, log=self.log)
            m.export(f)
            QMessageBox.information(self, "Passproben-Set",
                                    "Gespeichert. Von links nach rechts: Spiel "
                                    + " / ".join(f"{v:.1f}" for v in vals)
                                    + " mm (1 / 2 / 3 Nasen am Fuß).\nDie Probe wählen, in der der Kristall "
                                    "satt, aber ohne Kraft sitzt, und dieses Spiel einstellen.")
        except Exception as e:
            QMessageBox.warning(self, "Passproben-Set", str(e))

    def _open_dir(self):
        if self.files:
            from .gui import open_path
            open_path(self.files["sockel"].parent)
