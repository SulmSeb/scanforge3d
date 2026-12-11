"""Startpunkt von ScanForge 3D."""
import multiprocessing
import os
import sys

# Programmordner in den Suchpfad (falls aus einem anderen Ordner gestartet)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scanforge3d.gui import run  # noqa: E402  (direkt importieren, damit PyInstaller das Paket sicher findet)


def selftest() -> int:
    """`ScanForge3D.exe --selftest`: prüft, ob alle Programmteile in der .exe stecken (für den Build)."""
    import importlib
    for mod in ("scanforge3d.gui", "scanforge3d.pipeline", "scanforge3d.sockel", "scanforge3d.sockel_wizard",
                "scanforge3d.export", "scanforge3d.silhouette", "scanforge3d.slicing", "scanforge3d.appsettings",
                "scanforge3d.viewer", "manifold3d", "trimesh", "cv2", "scipy.ndimage"):
        importlib.import_module(mod)
    from manifold3d import Manifold
    assert Manifold.cube((1, 1, 1)).volume() > 0.99
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    run()
