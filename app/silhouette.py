"""Silhouetten-Hülle („Visual Hull“) aus den Fotos.

Warum: Bei glänzenden oder durchscheinenden Kristallen (Bergkristall, Rauchquarz,
Fluorit …) findet die Photogrammetrie Merkmale, die *im* oder *hinter* dem Kristall
liegen (Einschlüsse, durchscheinender Hintergrund). Die rekonstruierte Oberfläche
liegt dann leicht innerhalb des echten Kristalls – der Sockel wird zu klein.

Der Umriss des Kristalls vor dem weißen Maßstabsbogen ist dagegen in jedem Foto
eindeutig. Ein Punkt im Raum, der in irgendeinem Foto neben dem Kristall auf das
Papier fällt, kann nicht zum Kristall gehören. Was übrig bleibt, ist eine Hülle,
die den Kristall sicher umschließt (bei konvexen Formen wie Kristallen sehr eng).

Ablauf pro Foto:
  1. Das vorhandene Mesh in das Foto projizieren → ungefährer Umriss
  2. In einem schmalen Band um diesen Umriss Pixel als „Kristall“ oder „Papier“
     einordnen (Farbabstand zum Papier in der Umgebung) → genauer Umriss
  3. Voxel, die außerhalb des Umrisses landen, bekommen einen „Fehlschuss“
Ein Voxel gehört zur Hülle, wenn er höchstens `tol_views` Fehlschüsse hat
(robust gegen einzelne falsch eingeordnete Fotos).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import trimesh


@dataclass
class VoxelHull:
    origin: np.ndarray      # Mittelpunkt von Voxel (0,0,0) in mm
    pitch: float
    occ: np.ndarray         # bool [nx, ny, nz]

    def contains(self, pts: np.ndarray) -> np.ndarray:
        idx = np.round((np.asarray(pts) - self.origin) / self.pitch).astype(int)
        ok = np.all((idx >= 0) & (idx < self.occ.shape), axis=1)
        out = np.zeros(len(idx), bool)
        i = idx[ok]
        out[ok] = self.occ[i[:, 0], i[:, 1], i[:, 2]]
        return out

    def transformed(self, T: np.ndarray) -> "TransformedHull":
        return TransformedHull(self, np.linalg.inv(T))

    def save(self, path: Path):
        np.savez_compressed(path, origin=self.origin, pitch=self.pitch, occ=np.packbits(self.occ),
                            shape=np.array(self.occ.shape))

    @classmethod
    def load(cls, path: Path) -> "VoxelHull":
        d = np.load(path)
        shape = tuple(int(v) for v in d["shape"])
        occ = np.unpackbits(d["occ"])[: int(np.prod(shape))].reshape(shape).astype(bool)
        return cls(d["origin"], float(d["pitch"]), occ)

    def volume_mm3(self) -> float:
        return float(self.occ.sum()) * self.pitch ** 3


@dataclass
class TransformedHull:
    """Hülle, deren Koordinaten nachträglich transformiert wurden (z. B. Maßkorrektur)."""
    base: VoxelHull
    T_inv: np.ndarray

    def contains(self, pts):
        return self.base.contains(trimesh.transform_points(np.asarray(pts), self.T_inv))


def _project(P: np.ndarray, X: np.ndarray):
    x = X @ P[:, :3].T + P[:, 3]
    z = x[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        uv = x[:, :2] / z[:, None]
    return uv, z


def _silhouette(img_bgr: np.ndarray, prior: np.ndarray, band_px: int) -> np.ndarray | None:
    """Genauer Umriss: im Band um den projizierten Mesh-Umriss Pixel einordnen."""
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * band_px + 1, 2 * band_px + 1))
    outer = cv2.dilate(prior, k)
    inner = cv2.erode(prior, k)
    ring = cv2.dilate(outer, k) & ~outer           # Papier rund um den Kristall
    band = outer & ~inner
    if ring.sum() < 200 or band.sum() < 50:
        return None
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    paper = lab[ring > 0]
    med = np.median(paper, 0)
    # Papier ist hell und farblos. Schatten machen es dunkler (L), aber kaum farbig.
    # L wird deshalb halb gewichtet, damit weiche Schatten nicht als Kristall zählen.
    w = np.array([0.5, 1.0, 1.0], np.float32)
    dist_paper = np.sqrt((((paper - med) * w) ** 2).sum(1))
    thr = max(10.0, 4.0 * float(np.median(dist_paper)) + 4.0)
    d = np.sqrt((((lab - med) * w) ** 2).sum(2))
    obj = (d > thr).astype(np.uint8) * 255
    sil = inner.copy()
    sil[(band > 0) & (obj > 0)] = 255
    sil = cv2.morphologyEx(sil, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    # Löcher schließen (helle Reflexe / durchscheinende Stellen im Kristall)
    ff = sil.copy()
    mask = np.zeros((ff.shape[0] + 2, ff.shape[1] + 2), np.uint8)
    cv2.floodFill(ff, mask, (0, 0), 128)
    sil[ff != 128] = 255
    return sil > 0


def compute_hull(image_dir: Path, cams, views, T_model_to_out: np.ndarray, mesh_out: trimesh.Trimesh,
                 pitch: float = 0.25, band_mm: float = 2.5, tol_views: int = 2,
                 margin_mm: float = 2.0, floor_z: float | None = None, log=print,
                 progress=None) -> VoxelHull | None:
    """Silhouetten-Hülle im Koordinatensystem des fertigen Modells (mm) berechnen.

    floor_z: Höhe der Bogen-Ebene im Ausgabe-Koordinatensystem. Die Hülle reicht bis
    dorthin hinunter (der Bodenschnitt des Meshes schneidet sonst die Auflage des
    Kristalls weg)."""
    lo, hi = mesh_out.bounds
    lo = lo - [margin_mm, margin_mm, 0.0]
    if floor_z is not None:
        lo[2] = min(lo[2], floor_z + pitch / 2)
    hi = hi + margin_mm
    shape = np.ceil((hi - lo) / pitch).astype(int) + 1
    if np.prod(shape) > 60_000_000:
        pitch *= (np.prod(shape) / 60_000_000) ** (1 / 3)
        shape = np.ceil((hi - lo) / pitch).astype(int) + 1
    gx, gy, gz = (lo[i] + np.arange(shape[i]) * pitch for i in range(3))
    X, Y, Z = np.meshgrid(gx, gy, gz, indexing="ij")
    V_out = np.column_stack([X.ravel(), Y.ravel(), Z.ravel()])
    Tinv = np.linalg.inv(T_model_to_out)
    V_mod = trimesh.transform_points(V_out, Tinv)
    miss = np.zeros(len(V_mod), np.uint16)
    seen = np.zeros(len(V_mod), np.uint16)

    simple = mesh_out
    if len(simple.faces) > 30000:
        try:
            simple = simple.simplify_quadric_decimation(face_count=30000)
        except Exception:
            pass
    tri_mod = trimesh.transform_points(simple.vertices, Tinv)[simple.faces]
    s_out2mod = float(np.cbrt(abs(np.linalg.det(Tinv[:3, :3]))))   # mm -> Modelleinheiten

    used = 0
    names = list(views)
    for n, name in enumerate(names):
        if progress:
            progress(n / len(names))
        v = views[name]
        p = image_dir / name
        if not p.exists():
            continue
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        h, w = img.shape[:2]
        cam = cams[v.camera_id]
        K = cam.K()
        P = K @ np.hstack([v.R, v.t[:, None]])
        uv_t, z_t = _project(P, tri_mod.reshape(-1, 3))
        if np.any(z_t <= 0):
            continue
        prior = np.zeros((h, w), np.uint8)
        polys = np.round(uv_t.reshape(-1, 3, 2) * 4).astype(np.int32)
        cv2.fillPoly(prior, list(polys), 255, cv2.LINE_8, shift=2)
        if prior.sum() == 0 or prior[0].any() or prior[-1].any() or prior[:, 0].any() or prior[:, -1].any():
            continue  # Kristall nicht vollständig im Bild -> Umriss unzuverlässig
        depth = float(np.median(z_t))
        f = float(K[0, 0])
        band_px = int(np.clip(band_mm * s_out2mod * f / depth, 4, 80))
        sil = _silhouette(img, prior, band_px)
        if sil is None:
            continue
        uv, z = _project(P, V_mod)
        ui = np.round(uv[:, 0]).astype(int)
        vi = np.round(uv[:, 1]).astype(int)
        inside = (z > 0) & (ui >= 0) & (ui < w) & (vi >= 0) & (vi < h)
        fg = np.zeros(len(V_mod), bool)
        fg[inside] = sil[vi[inside], ui[inside]]
        seen += inside
        miss += inside & ~fg
        used += 1
    if progress:
        progress(1.0)
    if used < 6:
        log(f"Silhouetten-Hülle: nur {used} brauchbare Fotos – übersprungen")
        return None
    occ = (miss <= tol_views) & (seen >= max(3, used // 4))
    hull = VoxelHull(lo.astype(float), float(pitch), occ.reshape(tuple(shape)))
    log(f"Silhouetten-Hülle aus {used} Fotos berechnet ({hull.volume_mm3() / 1000:.2f} cm³)")
    return hull
