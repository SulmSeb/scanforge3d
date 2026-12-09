"""3D-Vorschau (pyqtgraph/OpenGL) mit Fallback, falls OpenGL fehlt.

Zusätzlich für den Sockel-Assistenten: Anklicken des Modells (Strahl ins Bild),
Pfeile, Markierungen und eine verschiebbare Ebene (Einlasstiefe)."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QVector4D
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

try:
    import pyqtgraph as pg
    import pyqtgraph.opengl as gl
    GL_OK = True
except Exception:  # pragma: no cover
    GL_OK = False


if GL_OK:
    class _PickView(gl.GLViewWidget):
        """GLViewWidget, das einen kurzen Klick (ohne Ziehen) als Strahl meldet."""
        clicked_ray = Signal(object, object)

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._press = None

        def mousePressEvent(self, ev):
            self._press = ev.position()
            super().mousePressEvent(ev)

        def mouseReleaseEvent(self, ev):
            p0, self._press = self._press, None
            super().mouseReleaseEvent(ev)
            if p0 is None or ev.button() != Qt.LeftButton:
                return
            p = ev.position()
            if (p - p0).manhattanLength() > 4:
                return
            ray = self.ray_at(p.x(), p.y())
            if ray is not None:
                self.clicked_ray.emit(*ray)

        def ray_at(self, x: float, y: float):
            dpr = self.devicePixelRatioF()
            vp = self.getViewport()
            proj = self.projectionMatrix(vp, vp)
            m = proj * self.viewMatrix()
            inv, ok = m.inverted()
            if not ok:
                return None
            xd, yd = x * dpr, y * dpr
            nx = 2.0 * (xd - vp[0]) / vp[2] - 1.0
            ny = 1.0 - 2.0 * (yd - vp[1]) / vp[3]

            def unproj(z):
                v = inv.map(QVector4D(nx, ny, z, 1.0))
                return np.array([v.x(), v.y(), v.z()]) / v.w()

            a, b = unproj(-1.0), unproj(1.0)
            d = b - a
            return a, d / np.linalg.norm(d)


class MeshViewer(QWidget):
    picked = Signal(object, object)       # Strahl (Ursprung, Richtung) bei Klick ins Bild

    def __init__(self, parent=None, pickable: bool = False):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = None
        self.items = []
        self._size = 1.0
        if GL_OK:
            try:
                self.view = _PickView()
                self.view.setBackgroundColor((32, 34, 40))
                self.view.setCameraPosition(distance=200, elevation=25, azimuth=45)
                if pickable:
                    self.view.clicked_ray.connect(self.picked.emit)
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

    def show_meshes(self, parts, planes=(), arrows=(), points=(), keep_camera: bool = False, grid: bool = True):
        """parts: [(mesh, rgba)], planes: [(z, rgba)], arrows: [(start, vector, rgba)],
        points: [(xyz, rgba)]."""
        if not parts:
            return
        if not self.view:
            self.placeholder.setText("3D-Vorschau nicht verfügbar (OpenGL fehlt).\n"
                                     "Öffne die Dateien direkt im Slicer/CAD-Programm.")
            return
        for it in self.items:
            self.view.removeItem(it)
        self.items = []
        parts = [(m, c) for m, c in parts if m is not None and len(m.faces)]
        lo = np.min([m.bounds[0] for m, _ in parts], axis=0)
        hi = np.max([m.bounds[1] for m, _ in parts], axis=0)
        size = float(max(hi - lo)) or 1.0
        self._size = size
        c = (lo + hi) / 2
        if grid:
            g = gl.GLGridItem()
            step = 10 ** np.floor(np.log10(size / 2)) if size > 2 else 1
            g.setSize(size * 3, size * 3)
            g.setSpacing(step, step)
            g.setColor((90, 95, 105, 140))
            g.translate(c[0], c[1], lo[2])
            self._add(g)
        for m, color in parts:
            item = gl.GLMeshItem(vertexes=np.asarray(m.vertices, dtype=np.float32),
                                 faces=np.asarray(m.faces, dtype=np.int32), smooth=False,
                                 shader="shaded", color=color, drawEdges=False)
            if color[3] < 1.0:
                item.setGLOptions("translucent")
            self._add(item)
        for z, color in planes:
            s = size * 0.8
            v = np.array([[c[0] - s, c[1] - s, z], [c[0] + s, c[1] - s, z],
                          [c[0] + s, c[1] + s, z], [c[0] - s, c[1] + s, z]], np.float32)
            pl = gl.GLMeshItem(vertexes=v, faces=np.array([[0, 1, 2], [0, 2, 3]], np.int32),
                               color=color, smooth=False, shader=None, drawEdges=True,
                               edgeColor=(color[0], color[1], color[2], 1.0))
            pl.setGLOptions("translucent")
            self._add(pl)
        for start, vec, color in arrows:
            start, vec = np.asarray(start, float), np.asarray(vec, float)
            tip = start + vec
            L0 = np.linalg.norm(vec) or 1.0
            ln = gl.GLLinePlotItem(pos=np.array([start, tip - vec / L0 * L0 * 0.3], np.float32), color=color, width=4,
                                   antialias=True)
            self._add(ln)
            # Pfeilspitze als kleiner Kegel
            L = np.linalg.norm(vec) or 1.0
            md = gl.MeshData.cylinder(rows=1, cols=16, radius=[L * 0.12, 0.0], length=L * 0.3)
            cone = gl.GLMeshItem(meshdata=md, smooth=True, color=color, shader="shaded")
            d = vec / L
            ax = np.cross([0, 0, 1.0], d)
            ang = np.degrees(np.arccos(np.clip(d[2], -1, 1)))
            if np.linalg.norm(ax) > 1e-9:
                cone.rotate(ang, *ax)
            elif d[2] < 0:
                cone.rotate(180, 1, 0, 0)
            cone.translate(*(tip - d * L * 0.3))   # Basis des Kegels, Spitze zeigt auf tip
            self._add(cone)
        for xyz, color in points:
            sp = gl.GLScatterPlotItem(pos=np.array([xyz], np.float32), size=14, color=color, pxMode=True)
            sp.setGLOptions("translucent")
            self._add(sp)
        if not keep_camera:
            self.view.opts["center"] = pg.Vector(c[0], c[1], c[2])
            self.view.setCameraPosition(distance=size * 2.2, elevation=22, azimuth=40)
        self.placeholder.hide()
        self.view.show()

    def _add(self, it):
        self.view.addItem(it)
        self.items.append(it)
