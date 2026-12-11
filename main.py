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
    import trimesh
    from scanforge3d import sockel
    if not sockel.MANIFOLD_OK:
        print("manifold3d:", sockel.MANIFOLD_ERROR)
        return 2
    r = sockel.make_sockel(trimesh.creation.box(extents=(10, 8, 20)), sockel.SockelSettings(preview=True),
                           log=lambda *_: None)
    return 0 if r.sockel.is_watertight else 3


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    run()
