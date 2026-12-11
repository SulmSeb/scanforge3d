"""Tests für den Kristall-Sockel und die Silhouetten-Hülle (synthetisch, ohne echte Fotos).

Aufruf:  python -m tests.test_sockel   (im Projektordner)

Geprüft wird:
  * der Sockel ist geschlossen (druckbar)
  * der Kristall passt hinein – auch beim senkrechten Einsetzen (Hinterschnitt!)
  * rundum bleibt mindestens das eingestellte Spiel
  * Ausrichtung: Spitze zeigt nach oben
  * Maßkorrektur per Messschieber
  * Silhouetten-Hülle stellt einen zu klein rekonstruierten Kristall richtig
"""
import tempfile
from pathlib import Path

import cv2
import numpy as np
import trimesh
from manifold3d import Manifold, Mesh

from scanforge3d import colmap_io, silhouette, sockel


def hexagon(r, x):
    a = np.arange(6) * np.pi / 3
    return np.column_stack([np.full(6, x), r * np.cos(a), r * np.sin(a)])


def make_crystal() -> trimesh.Trimesh:
    """Liegender Rauchquarz-ähnlicher Kristall (Achse = x): Spitze bei +x, Basis bei −x.
    Die Basis ist unten breiter (Hinterschnitt beim Einsetzen)."""
    base = trimesh.convex.convex_hull(np.vstack([hexagon(10.0, -17.5), hexagon(10.0, -14.5),
                                                 hexagon(9.0, -12.0)]))
    body = trimesh.convex.convex_hull(np.vstack([hexagon(9.0, -12.0), hexagon(9.0, 9.0),
                                                 [[17.5, 0, 0]]]))
    m = to_tm(to_mf(base) + to_mf(body))
    m.apply_translation([0, 0, -m.bounds[0][2]])
    return m


def to_mf(m: trimesh.Trimesh) -> Manifold:
    return Manifold(Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                         tri_verts=np.asarray(m.faces, np.uint32)))


def to_tm(m: Manifold) -> trimesh.Trimesh:
    g = m.to_mesh()
    return trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3], np.asarray(g.tri_verts))


def check_socket(crystal, s: sockel.SockelSettings, label: str):
    res = sockel.make_sockel(crystal, s, log=lambda *_: None)
    S, K = res.sockel, res.kristall
    assert S.is_watertight, f"{label}: Sockel nicht geschlossen"
    # nach STL-Export immer noch geschlossen?
    tmp = Path(tempfile.mkdtemp()) / "s.stl"
    S.export(tmp)
    S2 = trimesh.load(tmp, process=False)
    S2.merge_vertices()
    assert S2.is_watertight, f"{label}: Sockel nach STL-Export nicht geschlossen"
    mS, mK = to_mf(S), to_mf(K)
    # Kristall in Endlage und auf dem ganzen Einsetzweg (von oben) kollisionsfrei
    worst = 0.0
    for dz in np.arange(0, res.depth_mm + 2.0, 0.5):
        v = (mS ^ mK.translate((0, 0, dz))).volume()
        worst = max(worst, v)
    assert worst < 0.5, f"{label}: Kristall kollidiert beim Einsetzen ({worst:.2f} mm³)"
    # Spiel: Kristallpunkte im Sockelbereich haben mindestens ~Spiel Abstand zum Sockel
    pts, _ = trimesh.sample.sample_surface(K, 40000)
    pts = pts[pts[:, 2] < S.bounds[1][2] - 0.3]
    d = np.abs(trimesh.proximity.signed_distance(S, pts))
    side = pts[pts[:, 2] > pts[:, 2].min() + 1.0]
    d_side = np.abs(trimesh.proximity.signed_distance(S, side))
    print(f"{label}: Sockel {np.round(res.size_mm, 1)} mm, Tiefe {res.depth_mm:.1f}, "
          f"min. Abstand seitlich {d_side.min():.2f} mm (Soll {s.clearance_mm}), unten/gesamt {d.min():.2f}, "
          f"kippt ab {res.tip_angle_deg:.0f}°")
    assert d_side.min() > s.clearance_mm - 0.2, f"{label}: Spiel zu klein"
    assert d_side.min() < s.clearance_mm + 0.5, f"{label}: Spiel viel zu groß"
    return res


def test_socket():
    c = make_crystal()
    res = check_socket(c, sockel.SockelSettings(), "Standard")
    K = res.kristall
    # Spitze oben: oberste 3 mm sind schmal
    top = K.vertices[K.vertices[:, 2] > K.bounds[1][2] - 3]
    assert np.ptp(top[:, 0]) < 8 and np.ptp(top[:, 1]) < 8, "Spitze zeigt nicht nach oben"
    for shp in ("rund", "oval", "sechseck", "quadrat"):
        check_socket(c, sockel.SockelSettings(shape=shp, clearance_mm=0.4, tilt_x_deg=8), shp)
    # Maßkorrektur: Kristall in Wahrheit 3 % größer
    L = float(max(c.extents))
    r2 = sockel.make_sockel(c, sockel.SockelSettings(true_length_mm=L * 1.03), log=lambda *_: None)
    assert abs(r2.scale_factor - 1.03) < 1e-9, "Maßkorrektur falsch"
    assert abs(r2.kristall.volume / c.volume - 1.03 ** 3) < 1e-3, "Kristall nicht korrekt skaliert"
    assert r2.opening_mm[0] > res.opening_mm[0] + 0.3
    assert r2.passprobe.is_watertight


def look_at(C, target, up=np.array([0, 0, 1.0])):
    z = target - C
    z /= np.linalg.norm(z)
    x = np.cross(z, up)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.vstack([x, y, z])
    return R, -R @ C


def test_hull():
    """Ein zu klein rekonstruierter Kristall (−6 %) wird über die Fotos-Umrisse korrigiert."""
    truth = make_crystal()
    tmp = Path(tempfile.mkdtemp())
    W, H, f = 1600, 1200, 1500.0
    cams = {1: colmap_io.Camera(1, "PINHOLE", W, H, np.array([f, f, W / 2, H / 2]))}
    views = {}
    target = truth.bounds.mean(0)
    rng = np.random.default_rng(0)
    i = 0
    for elev in (20, 40, 65):
        for az in np.arange(0, 360, 30) + elev:
            e, a = np.radians(elev), np.radians(az)
            C = target + 180 * np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
            R, t = look_at(C, target)
            P = cams[1].K() @ np.hstack([R, t[:, None]])
            img = np.full((H, W, 3), 235, np.uint8)
            img += rng.integers(0, 8, img.shape, dtype=np.uint8)       # Papierstruktur
            x = truth.vertices @ P[:, :3].T + P[:, 3]
            uv = x[:, :2] / x[:, 2:]
            tri = np.round(uv[truth.faces] * 4).astype(np.int32)
            cv2.fillPoly(img, list(tri), (40, 55, 70), cv2.LINE_8, shift=2)   # brauner Kristall
            name = f"img_{i:04d}.jpg"
            cv2.imwrite(str(tmp / name), img)
            views[name] = colmap_io.View(i, name, 1, R, t)
            i += 1
    # Rekonstruktion 6 % zu klein (wie bei durchscheinenden Kristallen)
    small = truth.copy()
    c = truth.bounds.mean(0)
    small.apply_translation(-c)
    small.apply_scale(0.94)
    small.apply_translation(c)
    hull = silhouette.compute_hull(tmp, cams, views, np.eye(4), small, pitch=0.2, floor_z=0.0,
                                   log=lambda *_: None)
    assert hull is not None
    pts, _ = trimesh.sample.sample_surface(truth, 20000)
    inside = hull.contains(pts).mean()
    # Wie weit ragt die Hülle über den echten Kristall hinaus?
    idx = np.argwhere(hull.occ)
    hp = hull.origin + idx * hull.pitch
    d = trimesh.proximity.signed_distance(truth, hp[:: max(1, len(hp) // 20000)])
    out = -d[d < 0]
    print(f"Hülle: {inside * 100:.1f} % der echten Oberfläche umschlossen, "
          f"Überstand 95%-Wert {np.percentile(out, 95) if len(out) else 0:.2f} mm")
    assert inside > 0.97, "Hülle schließt den Kristall nicht ein"
    assert len(out) == 0 or np.percentile(out, 95) < 1.0, "Hülle viel zu groß"
    # Sockel mit Hülle: Öffnung so groß wie beim echten Kristall
    s = sockel.SockelSettings()
    r_true = sockel.make_sockel(truth, s, log=lambda *_: None)
    r_small = sockel.make_sockel(small, s, log=lambda *_: None)
    r_hull = sockel.make_sockel(small, s, hull=hull, log=lambda *_: None)
    print("Öffnung echt / zu kleiner Scan / mit Hülle:", np.round(r_true.opening_mm, 2),
          np.round(r_small.opening_mm, 2), np.round(r_hull.opening_mm, 2))
    assert min(r_hull.opening_mm) >= min(r_true.opening_mm) - 0.3
    assert max(r_hull.opening_mm) >= max(r_true.opening_mm) - 0.3
    # gespeicherte Hülle wieder laden
    hull.save(tmp / "h.npz")
    h2 = silhouette.VoxelHull.load(tmp / "h.npz")
    assert np.array_equal(h2.occ, hull.occ)


def main():
    test_socket()
    test_hull()
    print("ALLE SOCKEL-TESTS OK")


if __name__ == "__main__":
    main()
