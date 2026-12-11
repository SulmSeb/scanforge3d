"""Reiter „Sockel-Assistent“: geführter Ablauf in 6 Schritten mit 3D-Vorschau.

1. Einsetzseite wählen (im Modell anklicken oder Vorschlag)
2. Neigung und Drehung (Schieberegler, Live-Vorschau in Einbaulage)
3. Einlasstiefe als verschiebbare Ebene (Start = kleinster Randspalt)
4. Sockelform und Maße, Kippsicherheit live
5. Spiel und Passproben-Set
6. Zusammenfassung → Sockel berechnen → Export
"""
from __future__ import annotations

import traceback
from dataclasses import asdict
from pathlib import Path

import numpy as np
import trimesh
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QRadioButton, QScrollArea, QSlider, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import sockel as sk
from .appsettings import open_default, open_in_cad
from .silhouette import VoxelHull
from .viewer import MeshViewer

STEPS = ["Einsetzseite", "Neigung & Drehung", "Einlasstiefe", "Form & Maße", "Spiel & Passprobe",
         "Berechnen & Export"]
C_CRYSTAL = (0.42, 0.50, 0.66, 1.0)     # Stahlblau – kräftig genug vor hellem Hintergrund
C_CRYSTAL_T = (0.30, 0.40, 0.60, 0.55)
C_SOCKEL = (0.93, 0.50, 0.15, 1.0)
C_ARROW = (0.05, 0.62, 0.25, 1.0)
C_PLANE = (0.93, 0.50, 0.15, 0.35)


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
    done = Signal(object, int)
    failed = Signal(str, int)


class _Job(QRunnable):
    """Rechnet fn() im Hintergrund; gen = Generationszähler gegen veraltete Ergebnisse."""

    def __init__(self, fn, gen: int):
        super().__init__()
        self.fn, self.gen, self.sig = fn, gen, _Sig()

    def run(self):
        try:
            self.sig.done.emit(self.fn(), self.gen)
        except Exception as e:
            traceback.print_exc()
            self.sig.failed.emit(str(e), self.gen)


def _hint(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setStyleSheet("color:#a0a6af;")
    return lb


class Slider(QWidget):
    """Schieberegler mit Zahlenwert (Dezimalwerte über Faktor)."""
    changed = Signal(float)

    def __init__(self, lo, hi, val, step=1.0, suffix="°"):
        super().__init__()
        self.k = 1.0 / step
        self.suffix = suffix
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.s = QSlider(Qt.Horizontal)
        self.s.setRange(int(round(lo * self.k)), int(round(hi * self.k)))
        self.s.setValue(int(round(val * self.k)))
        self.lbl = QLabel()
        self.lbl.setMinimumWidth(64)
        self.lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        h.addWidget(self.s, 1)
        h.addWidget(self.lbl)
        self.s.valueChanged.connect(self._ch)
        self._ch(self.s.value())

    def _ch(self, v):
        dec = 0 if self.k <= 1 else 1
        self.lbl.setText(f"{v / self.k:.{dec}f}{self.suffix}")
        self.changed.emit(v / self.k)

    def value(self) -> float:
        return self.s.value() / self.k

    def setValue(self, v: float):
        self.s.setValue(int(round(v * self.k)))

    def setRange(self, lo, hi):
        self.s.setRange(int(round(lo * self.k)), int(round(hi * self.k)))


class SockelWizard(QWidget):
    def __init__(self, log=print, parent=None):
        super().__init__(parent)
        self.log = log
        self.mesh: trimesh.Trimesh | None = None       # Kristall (Modellkoordinaten)
        self.mesh_lo: trimesh.Trimesh | None = None    # vereinfacht für die Vorschau
        self.hull = None
        self.out_dir: Path | None = None
        self.source = ""
        self.props: list[tuple[str, np.ndarray]] = []
        self.down: np.ndarray | None = None
        self.click_pt: np.ndarray | None = None
        self.click_down: np.ndarray | None = None
        self.prof: sk.DepthProfile | None = None
        self._prof_key = None
        self.preview_res = None
        self.res: sk.SockelResult | None = None
        self.files: dict | None = None
        self._gen = 0
        self._busy_full = False
        self.pool = QThreadPool.globalInstance()
        self.timer = QTimer(self, singleShot=True, interval=350, timeout=self._run_preview)
        self._build()
        self._set_enabled(False)

    # =========================================================== Aufbau
    def _build(self):
        V = QVBoxLayout(self)
        top = QHBoxLayout()
        self.title = QLabel("")
        self.title.setStyleSheet("font-size:17px; font-weight:bold; color:#f0883e;")
        top.addWidget(self.title, 1)
        b_load = QPushButton("Kristall-STL laden…")
        b_load.setToolTip("Einen gespeicherten Scan laden (z. B. modell.stl). Liegt eine huelle.npz "
                          "daneben, wird die Silhouetten-Hülle mitbenutzt.")
        b_load.clicked.connect(self._load)
        top.addWidget(b_load)
        V.addLayout(top)
        self.steps_lbl = QLabel("")
        self.steps_lbl.setTextFormat(Qt.RichText)
        V.addWidget(self.steps_lbl)
        self.src_lbl = QLabel("Noch kein Kristall – erst im Reiter „Nur Modell“ scannen oder eine STL laden.")
        self.src_lbl.setStyleSheet("color:#8a8f98")
        V.addWidget(self.src_lbl)

        split = QSplitter(Qt.Horizontal)
        self.stack = QStackedWidget()
        for build in (self._page1, self._page2, self._page3, self._page4, self._page5, self._page6):
            w = QWidget()
            L = QVBoxLayout(w)
            build(L)
            L.addStretch(1)
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            sc.setWidget(w)
            sc.setMinimumWidth(400)
            self.stack.addWidget(sc)
        split.addWidget(self.stack)
        right = QWidget()
        R = QVBoxLayout(right)
        R.setContentsMargins(0, 0, 0, 0)
        self.viewer = MeshViewer(pickable=True)
        self.viewer.picked.connect(self._on_pick)
        R.addWidget(self.viewer, 1)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setStyleSheet("font-size:13px; padding:6px;")
        R.addWidget(self.info)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([430, 650])
        V.addWidget(split, 1)

        nav = QHBoxLayout()
        self.b_back = QPushButton("◀  Zurück")
        self.b_back.clicked.connect(lambda: self.goto(self.stack.currentIndex() - 1))
        self.b_next = QPushButton("Weiter  ▶")
        self.b_next.setObjectName("primary")
        self.b_next.clicked.connect(lambda: self.goto(self.stack.currentIndex() + 1))
        nav.addWidget(self.b_back)
        nav.addStretch(1)
        nav.addWidget(self.b_next)
        V.addLayout(nav)
        self.goto(0)

    # ---------- Schritt 1
    def _page1(self, L):
        L.addWidget(_hint("Welche Seite des Kristalls soll im Sockel stecken? Meist ist das die "
                          "<b>Bruchfläche</b> (das breite, unregelmäßige Ende)."))
        L.addWidget(_hint("➊ <b>Im 3D-Modell rechts auf die Stelle klicken</b> (kurz klicken – ziehen dreht "
                          "die Ansicht) <b>oder</b> ➋ einen Vorschlag wählen. Der grüne Pfeil zeigt die "
                          "Richtung, die im Sockel nach unten zeigt."))
        self.grp_side = QButtonGroup(self)
        self.side_box = QVBoxLayout()
        L.addLayout(self.side_box)
        self.rb_click = QRadioButton("Angeklickte Stelle (noch nichts angeklickt)")
        self.rb_click.setEnabled(False)
        self.grp_side.addButton(self.rb_click, 99)
        L.addWidget(self.rb_click)
        self.grp_side.idToggled.connect(self._side_changed)

    # ---------- Schritt 2
    def _page2(self, L):
        L.addWidget(_hint("Wie soll der Kristall auf dem Sockel stehen? Leicht geneigt wirkt oft natürlicher. "
                          "Die Vorschau zeigt den Kristall in Einbaulage (Raster = Oberkante Tisch)."))
        G = QGridLayout()
        self.sl_tx = Slider(-45, 45, 0)
        self.sl_ty = Slider(-45, 45, 0)
        self.sl_rz = Slider(-180, 180, 0, step=5)
        for i, (t, w) in enumerate([("Neigung vor/zurück", self.sl_tx), ("Neigung seitlich", self.sl_ty),
                                    ("Drehung (Schauseite)", self.sl_rz)]):
            G.addWidget(QLabel(t), i, 0)
            G.addWidget(w, i, 1)
            w.changed.connect(self._pose_changed)
        L.addLayout(G)
        b = QPushButton("Zurücksetzen")
        b.clicked.connect(lambda: [w.setValue(0) for w in (self.sl_tx, self.sl_ty, self.sl_rz)])
        L.addWidget(b)

    # ---------- Schritt 3
    def _page3(self, L):
        L.addWidget(_hint("Wie tief steckt der Kristall im Sockel? Die orange Ebene ist die <b>Oberkante des "
                          "Sockels</b>. Startwert ist die Tiefe mit dem <b>kleinsten Randspalt</b>: Wird der "
                          "Kristall nach unten breiter, muss die Öffnung so groß sein wie die breiteste Stelle "
                          "darunter – oben bleibt dann ein Spalt."))
        self.sl_depth = Slider(1, 30, 6, step=0.1, suffix=" mm")
        self.sl_depth.changed.connect(self._depth_changed)
        L.addWidget(QLabel("Einlasstiefe (ab tiefstem Punkt):"))
        L.addWidget(self.sl_depth)
        self.depth_info = QLabel("")
        self.depth_info.setWordWrap(True)
        L.addWidget(self.depth_info)
        b = QPushButton("Auf kleinsten Randspalt setzen")
        b.clicked.connect(lambda: self.prof and self.sl_depth.setValue(self.prof.best_mm))
        L.addWidget(b)

    # ---------- Schritt 4
    def _page4(self, L):
        L.addWidget(_hint("Form und Maße des Sockels. Die Vorschau rechnet nach jeder Änderung neu (grob); "
                          "die Kippsicherheit wird live angezeigt."))
        G = QGridLayout()
        self.shape = QComboBox()
        for k, v in sk.SHAPES.items():
            self.shape.addItem(v, k)
        self.wall = spin(1.5, 60, 5.0, 0.5, 1, tip="Randbreite um die Öffnung")
        self.floor = spin(0.8, 20, 3.0, 0.5, 1, tip="Bodenstärke unter dem Kristall")
        self.plinth = spin(0, 80, 0, 1, 1, tip="Sockel zusätzlich erhöhen")
        self.chamfer = spin(0, 10, 1.2, 0.2, 1, tip="Abgeschrägte Oberkante")
        self.tip = spin(0, 40, 12, 1, 0, "°", tip="Der Rand wird automatisch verbreitert, bis der Kristall "
                                                    "erst ab diesem Neigungswinkel kippen würde")
        for i, (lbl, w) in enumerate([("Form:", self.shape), ("Rand:", self.wall), ("Boden:", self.floor),
                                      ("Podest:", self.plinth), ("Fase:", self.chamfer),
                                      ("Kippsicher bis:", self.tip)]):
            G.addWidget(QLabel(lbl), i, 0)
            G.addWidget(w, i, 1)
        L.addLayout(G)
        self.tip_info = QLabel("")
        self.tip_info.setWordWrap(True)
        self.tip_info.setStyleSheet("font-size:14px; padding-top:6px;")
        L.addWidget(self.tip_info)
        self.shape.currentIndexChanged.connect(self._params_changed)
        for w in (self.wall, self.floor, self.plinth, self.chamfer, self.tip):
            w.valueChanged.connect(self._params_changed)

    # ---------- Schritt 5
    def _page5(self, L):
        L.addWidget(_hint("<b>Spiel</b> = Luft rundum für Kleber und Drucktoleranz (FDM 0,3–0,6 mm, Resin "
                          "0,2 mm). Mit dem <b>Passproben-Set</b> (3 dünne Proben, Spiel −0,2/±0/+0,2 mm, "
                          "1/2/3 Nasen am Fuß) findest du das richtige Spiel mit einem Druck."))
        G = QGridLayout()
        self.clear = spin(0.0, 3.0, 0.4, 0.1, 2, tip="Luft pro Seite für Kleber + Drucktoleranz")
        self.gap = spin(0.0, 2.0, 0.3, 0.1, 2, tip="Luft unter dem Kristall")
        self.true_len = spin(0, 300, 0, 0.1, 1, special="nicht gemessen",
                             tip="Längste Länge des Kristalls mit dem Messschieber – korrigiert den Maßstab")
        self.len_hint = QLabel("")
        self.len_hint.setStyleSheet("color:#8a8f98")
        for i, (lbl, w) in enumerate([("Spiel seitlich:", self.clear), ("Spiel unten:", self.gap),
                                      ("Gemessene Länge:", self.true_len)]):
            G.addWidget(QLabel(lbl), i, 0)
            G.addWidget(w, i, 1)
        G.addWidget(self.len_hint, 3, 0, 1, 2)
        L.addLayout(G)
        self.use_hull = QCheckBox("Silhouetten-Hülle aus den Fotos verwenden")
        self.use_hull.setChecked(True)
        self.use_hull.setToolTip("Gleicht aus, dass glänzende/durchscheinende Kristalle etwas zu klein "
                                 "gescannt werden")
        self.smooth = QCheckBox("Kristallflächen glätten (gerade Kanten, gleichmäßiger Spalt)")
        self.smooth.setChecked(True)
        self.smooth.setToolTip("Für Stufen mit einspringenden Formen ausschalten")
        L.addWidget(self.use_hull)
        L.addWidget(self.smooth)
        for w in (self.clear, self.gap, self.true_len):
            w.valueChanged.connect(self._params_changed)
        self.use_hull.toggled.connect(self._params_changed)
        self.smooth.toggled.connect(self._params_changed)
        self.true_len.valueChanged.connect(self._geom_changed)
        self.smooth.toggled.connect(self._geom_changed)
        self.b_set = QPushButton("Passproben-Set speichern…")
        self.b_set.clicked.connect(self._save_set)
        L.addWidget(self.b_set)
        self.open_info = QLabel("")
        self.open_info.setWordWrap(True)
        L.addWidget(self.open_info)

    # ---------- Schritt 6
    def _page6(self, L):
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.RichText)
        L.addWidget(self.summary)
        self.b_make = QPushButton("Sockel berechnen")
        self.b_make.setObjectName("primary")
        self.b_make.clicked.connect(self._compute_full)
        L.addWidget(self.b_make)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        L.addWidget(line)
        self.b_save = QPushButton("Sockel speichern unter… (STL / 3MF)")
        self.b_save.clicked.connect(lambda: self._save("sockel"))
        self.b_probe = QPushButton("Passprobe speichern unter…")
        self.b_probe.clicked.connect(lambda: self._save("passprobe"))
        self.b_cad = QPushButton("Sockel im CAD-Programm öffnen")
        self.b_cad.clicked.connect(lambda: self.files and open_in_cad(self.files["sockel"], self))
        self.b_dir = QPushButton("Ordner öffnen")
        self.b_dir.clicked.connect(lambda: self.files and open_default(self.files["sockel"].parent))
        for b in (self.b_save, self.b_probe, self.b_cad, self.b_dir):
            b.setEnabled(False)
            L.addWidget(b)

    # =========================================================== Daten
    def set_crystal(self, mesh: trimesh.Trimesh, hull=None, out_dir: Path | None = None, source: str = ""):
        self.mesh = mesh
        self.mesh_lo = mesh
        if len(mesh.faces) > 40000:
            try:
                self.mesh_lo = mesh.simplify_quadric_decimation(face_count=40000)
            except Exception:
                pass
        self.hull, self.out_dir, self.source = hull, out_dir, source
        self.res, self.files, self.preview_res, self.prof, self._prof_key = None, None, None, None, None
        self.click_pt = self.click_down = None
        self.rb_click.setEnabled(False)
        self.rb_click.setText("Angeklickte Stelle (noch nichts angeklickt)")
        e = mesh.extents
        self.src_lbl.setText(f"Kristall: {source} · {e[0]:.1f} × {e[1]:.1f} × {e[2]:.1f} mm"
                             + (" · mit Silhouetten-Hülle" if hull is not None else ""))
        self.len_hint.setText(f"Längste Länge laut Scan: {max(e):.1f} mm")
        self.use_hull.setEnabled(hull is not None)
        # Vorschläge
        for b in list(self.grp_side.buttons()):
            if b is not self.rb_click:
                self.grp_side.removeButton(b)
                b.deleteLater()
        self.props = sk.side_proposals(mesh)
        for i, (lbl, _) in enumerate(self.props):
            rb = QRadioButton(lbl)
            self.grp_side.addButton(rb, i)
            self.side_box.addWidget(rb)
        self._set_enabled(True)
        self.grp_side.button(0).setChecked(True)
        self.goto(0)

    def _set_enabled(self, on: bool):
        self.stack.setEnabled(on)
        self.b_next.setEnabled(on)

    def settings(self, preview: bool = False) -> sk.SockelSettings:
        return sk.SockelSettings(
            down=tuple(float(v) for v in self.down) if self.down is not None else None,
            tilt_x_deg=self.sl_tx.value(), tilt_y_deg=self.sl_ty.value(), rot_z_deg=self.sl_rz.value(),
            depth_mm=self.sl_depth.value(), clearance_mm=self.clear.value(), floor_gap_mm=self.gap.value(),
            wall_mm=self.wall.value(), floor_mm=self.floor.value(), plinth_mm=self.plinth.value(),
            chamfer_mm=self.chamfer.value(), shape=self.shape.currentData(), min_tip_deg=self.tip.value(),
            use_hull=self.use_hull.isChecked(), smooth=self.smooth.isChecked(),
            true_length_mm=self.true_len.value() or None, preview=preview)

    # =========================================================== Navigation
    def goto(self, i: int):
        i = max(0, min(len(STEPS) - 1, i))
        if i >= 2 and self.mesh is not None:
            self._ensure_profile()
        self.stack.setCurrentIndex(i)
        self.title.setText(f"Schritt {i + 1} von {len(STEPS)} · {STEPS[i]}")
        dots = []
        for k, name in enumerate(STEPS):
            col = "#f0883e" if k == i else ("#3fb950" if k < i else "#6e7681")
            dots.append(f"<span style='color:{col}'>{'●' if k <= i else '○'} {k + 1}. {name}</span>")
        self.steps_lbl.setText(" &nbsp; ".join(dots))
        self.b_back.setEnabled(i > 0)
        self.b_next.setVisible(i < len(STEPS) - 1)
        if i == len(STEPS) - 1:
            self._update_summary()
        self._refresh_view(new_camera=True)

    # =========================================================== Schritt 1
    def _on_pick(self, origin, direction):
        if self.mesh is None or self.stack.currentIndex() != 0:
            return
        try:
            loc, _, _ = self.mesh_lo.ray.intersects_location([origin], [direction], multiple_hits=True)
        except Exception:
            return
        if len(loc) == 0:
            return
        pt = loc[np.argmin(np.linalg.norm(loc - origin, axis=1))]
        self.click_pt = pt
        self.click_down = sk.pick_down(self.mesh_lo, pt)
        self.rb_click.setEnabled(True)
        self.rb_click.setText("Angeklickte Stelle ✔")
        if self.rb_click.isChecked():
            self._side_changed(99, True)
        else:
            self.rb_click.setChecked(True)

    def _side_changed(self, bid, checked):
        if not checked or self.mesh is None:
            return
        if bid == 99:
            self.down = self.click_down
        elif 0 <= bid < len(self.props):
            self.down = self.props[bid][1]
        self._geom_changed()
        self._refresh_view(new_camera=False)

    # =========================================================== Änderungen
    def _geom_changed(self, *_):
        """Lage/Maßstab geändert → Tiefenprofil neu, Vorschau veraltet."""
        self._prof_key = None
        self.preview_res = None
        self.res = None

    def _pose_changed(self, *_):
        self._geom_changed()
        if self.stack.currentIndex() == 1:
            self._refresh_view(new_camera=False)

    def _depth_changed(self, v):
        if self.prof is not None:
            g = self.prof.gap_at(v)
            gb = self.prof.gap_at(self.prof.best_mm)
            col = "#3fb950" if g <= gb + 0.15 else ("#d29922" if g < gb + 0.6 else "#f85149")
            self.depth_info.setText(
                f"<span style='color:{col}'>Zusätzlicher Randspalt durch Hinterschnitt: ca. {g:.2f} mm</span>"
                f"<br>Kleinster Randspalt bei {self.prof.best_mm:.1f} mm ({gb:.2f} mm). "
                f"Kristallhöhe {self.prof.height:.1f} mm.")
        self.preview_res = None
        self.res = None
        if self.stack.currentIndex() == 2:
            self._refresh_view(new_camera=False)

    def _params_changed(self, *_):
        self.res = None
        if self.stack.currentIndex() in (3, 4):
            self.timer.start()

    def _ensure_profile(self):
        key = (tuple(self.down) if self.down is not None else None, self.sl_tx.value(), self.sl_ty.value(),
               self.sl_rz.value(), self.true_len.value(), self.smooth.isChecked())
        if self._prof_key == key and self.prof is not None:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            s = self.settings()
            mo, _ = sk.oriented(self.mesh, s)
            self.prof = sk.depth_profile(mo, s)
            self.sl_depth.setRange(1.0, max(2.0, min(self.prof.height - 0.5, 40.0)))
            self.sl_depth.blockSignals(True)
            self.sl_depth.setValue(self.prof.best_mm)
            self.sl_depth.blockSignals(False)
            self._prof_key = key
            self._depth_changed(self.sl_depth.value())
        finally:
            QApplication.restoreOverrideCursor()

    # =========================================================== Vorschau
    def _refresh_view(self, new_camera: bool):
        if self.mesh is None:
            return
        i = self.stack.currentIndex()
        if i == 0:
            m = self.mesh_lo
            c = m.bounds.mean(0)
            L = float(max(m.extents)) * 0.75
            arrows = [(c, self.down * L, C_ARROW)] if self.down is not None else []
            pts = [(self.click_pt, (0.85, 0.1, 0.1, 1.0))] if self.click_pt is not None else []
            self.viewer.show_meshes([(m, C_CRYSTAL)], arrows=arrows, points=pts, keep_camera=not new_camera,
                                    grid=False)
            self.info.setText("Grüner Pfeil = Richtung, die im Sockel nach unten zeigt. "
                              "Kurz klicken = Stelle wählen · ziehen = drehen · Mausrad = zoomen")
        elif i in (1, 2):
            mo, _ = sk.oriented(self.mesh_lo, self.settings())
            planes = [(self.sl_depth.value(), C_PLANE)] if i == 2 else []
            self.viewer.show_meshes([(mo, C_CRYSTAL)], planes=planes, keep_camera=not new_camera)
            e = mo.extents
            self.info.setText(f"Einbaulage: {e[0]:.1f} × {e[1]:.1f} mm Grundriss, {e[2]:.1f} mm hoch"
                              + (f" · Oberkante Sockel bei {self.sl_depth.value():.1f} mm" if i == 2 else ""))
        elif i in (3, 4):
            if self.preview_res is None:
                self.timer.start(0)
                mo, _ = sk.oriented(self.mesh_lo, self.settings())
                self.viewer.show_meshes([(mo, C_CRYSTAL)], keep_camera=not new_camera)
                self.info.setText("Vorschau wird berechnet …")
            else:
                self._show_result(self.preview_res, keep_camera=not new_camera)
        else:
            r = self.res or self.preview_res
            if r is not None:
                self._show_result(r, keep_camera=not new_camera)

    def _run_preview(self):
        if self.mesh is None or self.stack.currentIndex() not in (3, 4):
            return
        self._gen += 1
        s = self.settings(preview=True)
        mesh, hull = self.mesh, self.hull
        job = _Job(lambda: sk.make_sockel(mesh, s, hull=hull, log=lambda *_: None), self._gen)
        job.sig.done.connect(self._preview_done, Qt.QueuedConnection)
        job.sig.failed.connect(self._preview_failed, Qt.QueuedConnection)
        self.pool.start(job)

    def _preview_done(self, res, gen):
        if gen != self._gen:
            return
        self.preview_res = res
        if self.stack.currentIndex() in (3, 4):
            self._show_result(res, keep_camera=True)

    def _preview_failed(self, msg, gen):
        if gen == self._gen:
            self.info.setText(f"<span style='color:#f85149'>Vorschau fehlgeschlagen: {msg}</span>")

    def _show_result(self, res: sk.SockelResult, keep_camera: bool):
        self.viewer.show_meshes([(res.sockel, C_SOCKEL), (res.kristall, C_CRYSTAL_T)], keep_camera=keep_camera)
        ok = res.tip_angle_deg >= self.tip.value() - 0.5
        col = "#3fb950" if ok else "#d29922"
        tip = f"<span style='color:{col}'>Kippt erst ab <b>{res.tip_angle_deg:.0f}°</b> Neigung</span>"
        self.tip_info.setText(tip)
        self.open_info.setText(f"Öffnung oben: {res.opening_mm[0]:.1f} × {res.opening_mm[1]:.1f} mm"
                               + (f" · Hülle +{res.hull_added_mm:.2f} mm" if res.hull_used else ""))
        notes = "".join(f"<br><span style='color:#d29922'>Hinweis: {n}</span>" for n in res.notes)
        kind = "Vorschau (grob)" if res is self.preview_res and res is not self.res else "Sockel"
        self.info.setText(f"<b>{kind}:</b> {res.size_mm[0]:.1f} × {res.size_mm[1]:.1f} × {res.size_mm[2]:.1f} mm"
                          f" · Öffnung {res.opening_mm[0]:.1f} × {res.opening_mm[1]:.1f} mm"
                          f" · Einlasstiefe {res.depth_mm:.1f} mm<br>{tip}{notes}")

    # =========================================================== Schritt 6
    def _update_summary(self):
        if self.mesh is None:
            return
        s = self.settings()
        side = ("angeklickte Stelle" if self.grp_side.checkedId() == 99 else
                self.props[self.grp_side.checkedId()][0] if self.props else "–")
        rows = [
            ("Einsetzseite", side),
            ("Neigung / Drehung", f"{s.tilt_x_deg:.0f}° vor/zurück, {s.tilt_y_deg:.0f}° seitlich, "
                                  f"{s.rot_z_deg:.0f}° gedreht"),
            ("Einlasstiefe", f"{s.depth_mm:.1f} mm"),
            ("Form", f"{sk.SHAPES[s.shape]}, Rand {s.wall_mm:.1f} mm, Boden {s.floor_mm:.1f} mm, "
                     f"Podest {s.plinth_mm:.0f} mm, Fase {s.chamfer_mm:.1f} mm"),
            ("Kippsicherheit", f"mindestens {s.min_tip_deg:.0f}°"),
            ("Spiel", f"{s.clearance_mm:.2f} mm seitlich, {s.floor_gap_mm:.2f} mm unten"),
            ("Maßkorrektur", f"{s.true_length_mm:.1f} mm gemessen" if s.true_length_mm else "keine"),
            ("Silhouetten-Hülle", "ja" if (s.use_hull and self.hull is not None) else "nein"),
            ("Flächen glätten", "ja" if s.smooth else "nein"),
        ]
        html = "<table cellspacing=4>" + "".join(
            f"<tr><td style='color:#8a8f98'>{a}</td><td>{b}</td></tr>" for a, b in rows) + "</table>"
        if self.res is not None:
            html += "<p style='color:#3fb950'>Sockel ist berechnet und gespeichert.</p>"
        self.summary.setText(html)

    def _compute_full(self):
        if self.mesh is None or self._busy_full:
            return
        self._busy_full = True
        self.b_make.setEnabled(False)
        self.b_make.setText("Wird berechnet … (einige Sekunden)")
        self._gen += 1
        s = self.settings()
        mesh, hull = self.mesh, self.hull
        self.log("Sockel-Assistent: " + ", ".join(f"{k}={v}" for k, v in asdict(s).items()
                                                    if k not in ("preview", "px_mm", "layer_mm")))
        job = _Job(lambda: sk.make_sockel(mesh, s, hull=hull, log=self.log_safe), self._gen)
        job.sig.done.connect(self._full_done, Qt.QueuedConnection)
        job.sig.failed.connect(self._full_failed, Qt.QueuedConnection)
        self.pool.start(job)

    def log_safe(self, msg):
        # Hintergrund-Thread: nur Konsole/Datei – das Protokollfenster wird am Ende befüllt
        print(msg)

    def _full_done(self, res, gen):
        self._busy_full = False
        self.b_make.setEnabled(True)
        self.b_make.setText("Sockel neu berechnen")
        self.res = res
        out = self.out_dir or (Path.home() / "ScanForge_Sockel")
        try:
            self.files = sk.export(res, out)
            self.log(f"Sockel gespeichert in {out}")
        except Exception as e:
            self.files = None
            QMessageBox.warning(self, "Sockel", f"Speichern fehlgeschlagen: {e}")
        for b in (self.b_save, self.b_probe, self.b_cad, self.b_dir):
            b.setEnabled(self.files is not None or b in (self.b_save, self.b_probe))
        self._update_summary()
        if self.stack.currentIndex() == len(STEPS) - 1:
            self._show_result(res, keep_camera=True)

    def _full_failed(self, msg, gen):
        self._busy_full = False
        self.b_make.setEnabled(True)
        self.b_make.setText("Sockel berechnen")
        QMessageBox.warning(self, "Sockel", f"Sockel konnte nicht erzeugt werden:\n{msg}")

    # =========================================================== Dateien
    def _load(self):
        f, _ = QFileDialog.getOpenFileName(self, "Kristall-Scan laden", "", "3D-Modelle (*.stl *.obj *.ply *.3mf)")
        if not f:
            return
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
        self.set_crystal(m, hull, p.parent / f"{p.stem}_sockel", source=p.name)

    def _save(self, key):
        if not self.res:
            return
        name = "sockel" if key == "sockel" else "sockel_passprobe"
        f, flt = QFileDialog.getSaveFileName(self, "Speichern", str((self.out_dir or Path.home()) / f"{name}.stl"),
                                             "STL (*.stl);;3MF (*.3mf)")
        if not f:
            return
        m = self.res.sockel if key == "sockel" else self.res.passprobe
        if "3MF" in flt and not f.lower().endswith(".3mf"):
            f += ".3mf"
        m.export(f)

    def _save_set(self):
        if self.mesh is None:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Passproben-Set speichern",
                                           str((self.out_dir or Path.home()) / "passproben_set.stl"),
                                           "STL (*.stl);;3MF (*.3mf)")
        if not f:
            return
        self.b_set.setEnabled(False)
        self.b_set.setText("Wird berechnet …")
        s = self.settings()
        mesh, hull = self.mesh, self.hull
        self._gen += 1

        def work():
            m, vals = sk.make_probe_set(mesh, s, hull=hull, log=lambda *_: None)
            m.export(f)
            return vals
        job = _Job(work, self._gen)
        job.sig.done.connect(self._set_done, Qt.QueuedConnection)
        job.sig.failed.connect(self._set_failed, Qt.QueuedConnection)
        self.pool.start(job)

    def _set_done(self, vals, gen):
        self.b_set.setEnabled(True)
        self.b_set.setText("Passproben-Set speichern…")
        QMessageBox.information(self, "Passproben-Set",
                                "Gespeichert. Von links nach rechts: Spiel "
                                + " / ".join(f"{v:.1f}" for v in vals)
                                + " mm (1 / 2 / 3 Nasen am Fuß).\nDie Probe wählen, in der der Kristall satt, "
                                "aber ohne Kraft sitzt, und dieses Spiel einstellen.")

    def _set_failed(self, msg, gen):
        self.b_set.setEnabled(True)
        self.b_set.setText("Passproben-Set speichern…")
        QMessageBox.warning(self, "Passproben-Set", msg)
