"""Tests für Reiter „Nur Modell“ (Export) und die Helfer des Sockel-Assistenten.

Aufruf:  python -m tests.test_export
"""
import tempfile
from pathlib import Path

import numpy as np
import trimesh

from scanforge3d import export, sockel
from tests.test_sockel import make_crystal


def test_formats():
    c = make_crystal()
    tmp = Path(tempfile.mkdtemp())
    for orient in export.ORIENT:
        r = export.export_model(c, tmp / orient, "kristall", ["stl", "obj", "3mf", "step"], orient=orient,
                                log=lambda *_: None)
        for k, p in r.files.items():
            assert p.exists() and p.stat().st_size > 1000, f"{k} fehlt"
        m = trimesh.load(r.files["stl"])
        assert abs(m.bounds[0][2]) < 1e-6, "Modell liegt nicht auf z = 0"
        assert abs(m.volume - c.volume) / c.volume < 1e-3, "Volumen verändert"
        m3 = trimesh.load(r.files["3mf"], force="mesh")
        assert np.allclose(sorted(m3.extents), sorted(m.extents), atol=1e-3), "3MF-Maße falsch"
        # Längsachse senkrecht: höchste Ausdehnung in z, breites Ende unten
        if orient == "upright":
            assert np.argmax(m.extents) == 2
            low = m.vertices[m.vertices[:, 2] < 3]
            high = m.vertices[m.vertices[:, 2] > m.bounds[1][2] - 3]
            assert np.ptp(low[:, :2], axis=0).max() > np.ptp(high[:, :2], axis=0).max()
        if orient == "lying":
            assert np.argmax(m.extents) == 0
        txt = r.files["step"].read_text()
        assert txt.startswith("ISO-10303-21;") and txt.rstrip().endswith("END-ISO-10303-21;")
        assert "MANIFOLD_SOLID_BREP" in txt and "SI_UNIT(.MILLI.,.METRE.)" in txt
        assert txt.count("ADVANCED_FACE(") == len(m.faces)
        print(f"{orient}: {np.round(m.extents, 1)} mm, STEP {txt.count('ADVANCED_FACE(')} Flächen")
    _check_step_with_occ(r.files["step"], c.volume)


def _check_step_with_occ(path, volume):
    """Nur wenn OpenCascade (cadquery-ocp) installiert ist: STEP als gültigen Körper lesen."""
    try:
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.STEPControl import STEPControl_Reader
    except Exception:
        print("(OpenCascade nicht installiert – STEP-Lesetest übersprungen)")
        return
    rd = STEPControl_Reader()
    assert rd.ReadFile(str(path)) == IFSelect_RetDone
    rd.TransferRoots()
    sh = rd.OneShape()
    assert BRepCheck_Analyzer(sh).IsValid(), "STEP-Körper ungültig"
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(sh, p)
    assert abs(p.Mass() - volume) / volume < 1e-3, f"STEP-Volumen {p.Mass():.1f} ≠ {volume:.1f}"
    print(f"STEP mit OpenCascade gelesen: gültiger Körper, Volumen {p.Mass():.1f} mm³")


def test_hull_merge():
    """Zu kleiner Scan + Hülle des echten Kristalls → exportiertes Modell wächst (max. 1,5 mm)."""
    from scanforge3d.silhouette import VoxelHull
    truth = make_crystal()
    small = truth.copy()
    ctr = truth.bounds.mean(0)
    small.apply_translation(-ctr)
    small.apply_scale(0.95)
    small.apply_translation(ctr)
    pitch = 0.25
    lo = truth.bounds[0] - 2
    n = np.ceil((truth.extents + 4) / pitch).astype(int) + 1
    g = np.stack(np.meshgrid(*[lo[i] + np.arange(n[i]) * pitch for i in range(3)], indexing="ij"), -1)
    occ = truth.contains(g.reshape(-1, 3)).reshape(tuple(n))
    hull = VoxelHull(lo, pitch, occ)
    merged = export.merge_hull(small, hull, 1.5, log=lambda *_: None)
    assert merged.is_watertight
    print(f"Hülle ergänzt: Volumen klein {small.volume:.0f} → {merged.volume:.0f} mm³ (echt {truth.volume:.0f})")
    assert small.volume < merged.volume
    assert abs(merged.volume - truth.volume) / truth.volume < 0.06


def test_wizard_helpers():
    c = make_crystal()          # Achse x, Basis (breit) bei −x, Spitze bei +x
    props = sockel.side_proposals(c)
    assert 3 <= len(props) <= 4
    assert props[0][1][0] < -0.95, f"Breites Ende falsch erkannt: {props[0][1]}"
    # Klick auf die Basis-Fläche
    pt = np.array([c.bounds[0][0], 0.0, c.bounds.mean(0)[2]])
    d = sockel.pick_down(c, pt)
    assert d[0] < -0.9, f"Angeklickte Richtung falsch: {d}"
    s = sockel.SockelSettings(down=tuple(d))
    mo, T = sockel.oriented(c, s)
    assert abs(mo.bounds[0][2]) < 1e-9
    assert mo.extents[2] > 30, "Kristall steht nicht aufrecht"
    prof = sockel.depth_profile(mo, s)
    assert 3 <= prof.best_mm <= prof.height * 0.45
    assert prof.gap_at(prof.best_mm) <= prof.rim_gap_mm.max() + 1e-9
    r = sockel.make_sockel(c, sockel.SockelSettings(down=tuple(d), preview=True), log=lambda *_: None)
    assert r.sockel.is_watertight and len(r.passprobe.faces) == 0
    # Neigung wird übernommen
    mo2, T2 = sockel.oriented(c, sockel.SockelSettings(down=tuple(d), tilt_x_deg=20))
    v = T2[:3, :3] @ d
    ang = np.degrees(np.arccos(-v[2] / np.linalg.norm(v)))
    assert abs(ang - 20) < 1.0, f"Neigung {ang:.1f}° statt 20°"
    print(f"Assistent: {len(props)} Vorschläge, beste Tiefe {prof.best_mm:.1f} mm, Vorschau ok")


def main():
    test_formats()
    test_hull_merge()
    test_wizard_helpers()
    print("ALLE EXPORT-TESTS OK")


if __name__ == "__main__":
    main()
