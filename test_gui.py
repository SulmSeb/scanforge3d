"""Oberflächen-Test ohne Bildschirm: beide Reiter einmal komplett durchklicken.

Aufruf:  python -m tests.test_gui
"""
import os
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QThreadPool  # noqa: E402
from PySide6.QtGui import QVector4D  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from tests.test_sockel import make_crystal  # noqa: E402

QMessageBox.warning = staticmethod(lambda *a, **k: print("WARNUNG:", a[2] if len(a) > 2 else a))
QMessageBox.information = staticmethod(lambda *a, **k: None)


def pump(app, seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        QThreadPool.globalInstance().waitForDone(20)


def wait(app, cond, timeout=120):
    end = time.time() + timeout
    while time.time() < end and not cond():
        pump(app, 0.1)
    assert cond(), "Zeitüberschreitung"


def test_pick_math(app):
    """Klick ins Bild → Strahl trifft den Punkt, der an dieser Stelle zu sehen ist."""
    from scanforge3d import viewer
    if not viewer.GL_OK:
        print("(OpenGL fehlt – Klick-Test übersprungen)")
        return
    v = viewer._PickView()
    v.resize(800, 600)
    v.setCameraPosition(distance=120, elevation=30, azimuth=50)
    v.show()
    pump(app, 0.1)
    vp = v.getViewport()
    m = v.projectionMatrix(vp, vp) * v.viewMatrix()
    X = np.array([7.0, -3.0, 5.0])
    p = m.map(QVector4D(*X, 1.0))
    nx, ny = p.x() / p.w(), p.y() / p.w()
    dpr = v.devicePixelRatioF()
    px = ((nx + 1) / 2 * vp[2] + vp[0]) / dpr
    py = ((1 - ny) / 2 * vp[3] + vp[1]) / dpr
    o, d = v.ray_at(px, py)
    dist = np.linalg.norm(np.cross(X - o, d))
    assert dist < 0.05, f"Strahl verfehlt den Punkt um {dist:.3f} mm"
    print(f"Klick-Strahl ok (Abstand {dist:.4f} mm)")


def main():
    app = QApplication.instance() or QApplication([])
    from scanforge3d import gui
    app.setStyleSheet(gui.STYLE)
    test_pick_math(app)
    w = gui.MainWindow()
    w.show()
    c = make_crystal()
    tmp = Path(tempfile.mkdtemp())
    w.set_model(c, None, tmp, "test.stl")
    pump(app)
    # Reiter 1: Export ohne Dialog
    w._export(ask=False)
    wait(app, lambda: not w._exp_busy)
    assert {"stl", "3mf", "step"} <= set(w.export_files), w.export_files
    assert w._cad_file().suffix == ".step"
    print("Reiter 1: exportiert", sorted(p.name for p in w.export_files.values()))
    # Reiter 2: Assistent
    z = w.wizard
    w.main_tabs.setCurrentWidget(z)
    assert len(z.props) >= 3
    # Klick auf die Basis (−x): Strahl von links
    ctr = c.bounds.mean(0)
    z._on_pick(ctr + np.array([-200.0, 0, 0]), np.array([1.0, 0, 0]))
    assert z.grp_side.checkedId() == 99 and z.down[0] < -0.9
    z.goto(1)
    z.sl_tx.setValue(8)
    z.goto(2)
    pump(app)
    assert z.prof is not None and abs(z.sl_depth.value() - z.prof.best_mm) < 0.11
    z.sl_depth.setValue(z.prof.best_mm + 1.0)
    z.goto(3)
    wait(app, lambda: z.preview_res is not None)
    assert "Kippt erst ab" in z.tip_info.text()
    z.shape.setCurrentIndex(list(z.shape.itemData(i) for i in range(z.shape.count())).index("rund"))
    wait(app, lambda: z.preview_res is not None)
    z.goto(4)
    z.clear.setValue(0.5)
    wait(app, lambda: z.preview_res is not None)
    z.goto(5)
    z._compute_full()
    wait(app, lambda: not z._busy_full)
    assert z.res is not None and z.res.sockel.is_watertight
    assert z.files and z.files["sockel"].exists()
    assert abs(z.res.depth_mm - (z.prof.best_mm + 1.0)) < 0.11
    print(f"Reiter 2: Sockel {np.round(z.res.size_mm, 1)} mm, Tiefe {z.res.depth_mm:.1f} mm, "
          f"kippt ab {z.res.tip_angle_deg:.0f}°")
    w.close()
    print("GUI-TEST OK")


if __name__ == "__main__":
    main()
