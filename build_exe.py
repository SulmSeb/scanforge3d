"""Baut dist/ScanForge3D mit PyInstaller – mit Prüfung vorher und nachher.

Aufruf (im Projektordner):  python tools/build_exe.py

Vorher:  Lässt sich das Programmpaket `scanforge3d` aus DIESEM Ordner importieren?
         (Fängt z. B. ein gleichnamiges, fremdes Paket in der Python-Umgebung ab.)
Bauen:   Jedes Modul wird PyInstaller ausdrücklich genannt (--hidden-import).
Nachher: Steckt jedes Modul wirklich in der fertigen ScanForge3D.exe?
         Fehlt etwas, bricht der Build mit einer klaren Meldung ab – ohne die .exe zu starten.
"""
from __future__ import annotations

import importlib
import os
import pkgutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = "scanforge3d"
NAME = "ScanForge3D"


def fail(msg: str):
    print("\n" + "=" * 70 + f"\nBUILD-FEHLER: {msg}\n" + "=" * 70)
    sys.exit(1)


def modules() -> list[str]:
    pkg_dir = ROOT / PKG
    if not (pkg_dir / "__init__.py").exists():
        fail(f"{pkg_dir / '__init__.py'} fehlt. Bitte den kompletten Ordner '{PKG}' (inkl. __init__.py) "
             "aus dem ZIP kopieren bzw. hochladen.")
    return [PKG] + [f"{PKG}.{m.name}" for m in pkgutil.iter_modules([str(pkg_dir)])]


def precheck(mods: list[str]):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT))
    for m in mods:
        try:
            mod = importlib.import_module(m)
        except Exception as e:
            fail(f"Modul '{m}' lässt sich nicht importieren: {e.__class__.__name__}: {e}\n"
                 "Fehlt ein Paket? -> pip install -r requirements.txt")
        if m == PKG:
            where = Path(mod.__file__).resolve().parent
            if where != (ROOT / PKG).resolve():
                fail(f"'{PKG}' wird aus {where} geladen statt aus {ROOT / PKG}.")
    # Funktionsprobe: einen kleinen Sockel rechnen (fängt z. B. geänderte manifold3d-Versionen ab)
    try:
        import trimesh
        from scanforge3d import sockel
        if not sockel.MANIFOLD_OK:
            fail(f"manifold3d lässt sich nicht laden: {sockel.MANIFOLD_ERROR}")
        r = sockel.make_sockel(trimesh.creation.box(extents=(10, 8, 20)), sockel.SockelSettings(preview=True),
                               log=lambda *_: None)
        assert r.sockel.is_watertight
    except SystemExit:
        raise
    except Exception as e:
        fail(f"Sockel-Probeberechnung fehlgeschlagen: {e.__class__.__name__}: {e}")
    import manifold3d
    print(f"Vorab-Prüfung ok: {len(mods)} Module von {ROOT / PKG}, Sockel-Probe ok "
          f"(manifold3d {getattr(manifold3d, '__version__', '')})")


def build(mods: list[str]):
    import PyInstaller.__main__
    sep = ";" if os.name == "nt" else ":"
    args = [str(ROOT / "main.py"), "--noconfirm", "--clean", "--windowed", "--name", NAME,
            "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT),
            "--paths", str(ROOT),
            "--add-data", f"{ROOT / 'assets'}{sep}assets",
            "--collect-submodules", "pyqtgraph", "--collect-data", "trimesh", "--collect-all", "manifold3d",
            "--collect-submodules", PKG]
    icon = ROOT / "assets" / "icon.ico"
    if icon.exists():
        args += ["--icon", str(icon)]
    for m in mods:
        args += ["--hidden-import", m]
    if os.name != "nt":
        args += ["--exclude-module", "pkg_resources"]   # nur Linux-Testbuilds
    PyInstaller.__main__.run(args)


def postcheck(mods: list[str]):
    from PyInstaller.archive.readers import CArchiveReader
    exe = ROOT / "dist" / NAME / (NAME + (".exe" if os.name == "nt" else ""))
    if not exe.exists():
        fail(f"{exe} wurde nicht erzeugt.")
    pyz = CArchiveReader(str(exe)).open_embedded_archive("PYZ.pyz")
    have = set(pyz.toc)
    missing = [m for m in mods + ["trimesh", "PySide6", "pyqtgraph"] if m not in have]
    # Binär-Module liegen als Dateien neben der .exe
    files = [p.name.lower() for p in exe.parent.rglob("*")]
    for b in ("manifold3d", "cv2"):
        if not any(f.startswith(b) for f in files):
            missing.append(b)
    if missing:
        fail("Diese Module fehlen in der fertigen .exe: " + ", ".join(missing))
    print(f"Nach-Prüfung ok: alle {len(mods)} Programm-Module stecken in {exe.name}")


def main():
    mods = modules()
    precheck(mods)
    if "--check-only" in sys.argv:
        return
    build(mods)
    postcheck(mods)


if __name__ == "__main__":
    main()
