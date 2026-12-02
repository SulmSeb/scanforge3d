"""3D-Vorschau des Ergebnisses (pyqtgraph/OpenGL) mit Fallback, falls OpenGL fehlt."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

try:
    import pyqtgraph as pg
    import pyqtgraph.opengl as gl
    GL_OK = True
except Exception:  # pragma: no cover
    GL_OK = False


class MeshViewer(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = None
        self.items = []
        if GL_OK:
            try:
                self.view = gl.GLViewWidget()
                self.view.setBackgroundColor((32, 34, 40))
                self.view.setCameraPosition(distance=200, elevation=25, azimuth=45)
                lay.addWidget(self.view)
            except Exception:
                self.view = None
        self.placeholder = QLabel("Hier erscheint dein 3D-Modell.\nZiehen = drehen · Mausrad = zoomen")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setStyleSheet("color:#8a8f98; font-size:14px;")
        lay.addWidget(self.placeholder)
        if self.view:
            self.view.hide()

    def show_mesh(self, mesh):
        self.show_meshes([(mesh, (0.95, 0.55, 0.2, 1.0))])

    def show_meshes(self, parts):
        """Mehrere Meshes zeigen: [(mesh, (r, g, b, a)), …] – z. B. Sockel + Kristall."""
        if not parts:
            return
        if not self.view:
            self.placeholder.setText("3D-Vorschau nicht verfügbar (OpenGL fehlt).\n"
                                     "Öffne die STL-Datei direkt im Slicer.")
            return
        for it in self.items:
            self.view.removeItem(it)
        self.items = []
        lo = np.min([m.bounds[0] for m, _ in parts], axis=0)
        hi = np.max([m.bounds[1] for m, _ in parts], axis=0)
        size = float(max(hi - lo)) or 1.0
        # Druckbett-Raster
        grid = gl.GLGridItem()
        step = 10 ** np.floor(np.log10(size / 2)) if size > 2 else 1
        grid.setSize(size * 3, size * 3)
        grid.setSpacing(step, step)
        grid.setColor((90, 95, 105, 140))
        self.view.addItem(grid)
        self.items.append(grid)
        for m, color in parts:
            item = gl.GLMeshItem(vertexes=np.asarray(m.vertices, dtype=np.float32),
                                 faces=np.asarray(m.faces, dtype=np.int32), smooth=False,
                                 shader="shaded", color=color, drawEdges=False)
            if color[3] < 1.0:
                item.setGLOptions("translucent")
            self.view.addItem(item)
            self.items.append(item)
        c = (lo + hi) / 2
        self.view.opts["center"] = pg.Vector(c[0], c[1], c[2])
        self.view.setCameraPosition(distance=size * 2.2, elevation=28, azimuth=40)
        self.placeholder.hide()
        self.view.show()
