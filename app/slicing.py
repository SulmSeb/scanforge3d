"""Schichtweise Rasterung von Meshes (wie ein Slicer) – Grundlage für den Sockel.

Ein Mesh wird in waagrechte Schichten geschnitten; jede Schicht wird als
Pixelmaske (Standard 0,1 mm/Pixel) gefüllt. Das ist robust gegenüber kleinen
Löchern im Scan und macht Spiel/Zugaben und „Hinterschnitt entfernen“ zu
einfachen Bildoperationen.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
import trimesh


@dataclass
class Raster:
    """Pixelraster in der xy-Ebene: Pixel (i, j) hat den Mittelpunkt (x0 + (j+.5)·px, y0 + (i+.5)·px)."""
    x0: float
    y0: float
    px: float
    nx: int
    ny: int

    @classmethod
    def around(cls, lo_xy, hi_xy, px: float, margin: float) -> "Raster":
        lo = np.asarray(lo_xy, float) - margin
        hi = np.asarray(hi_xy, float) + margin
        n = np.ceil((hi - lo) / px).astype(int) + 1
        return cls(float(lo[0]), float(lo[1]), float(px), int(n[0]), int(n[1]))

    def to_px(self, xy: np.ndarray) -> np.ndarray:
        return (np.asarray(xy)[..., :2] - [self.x0, self.y0]) / self.px - 0.5

    def centers(self) -> tuple[np.ndarray, np.ndarray]:
        xs = self.x0 + (np.arange(self.nx) + 0.5) * self.px
        ys = self.y0 + (np.arange(self.ny) + 0.5) * self.px
        return xs, ys

    def contours_mm(self, mask: np.ndarray, simplify_px: float = 0.6) -> list[np.ndarray]:
        """Umrisse einer Maske als Polygone in mm (für Extrusion)."""
        m = mask.astype(np.uint8)
        # Schließen mit 3×3: verhindert diagonale Pixel-Berührungen (nicht-mannigfaltige Kanten)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        cs, _ = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        out = []
        for c in cs:
            if len(c) < 3:
                continue
            c = cv2.approxPolyDP(c, simplify_px, True).reshape(-1, 2).astype(float)
            if len(c) < 3:
                continue
            # Pixelkanten statt Pixelmitten: Kontur liegt auf Pixelmitten -> ok (± px/2)
            out.append(np.column_stack([self.x0 + (c[:, 0] + 0.5) * self.px,
                                        self.y0 + (c[:, 1] + 0.5) * self.px]))
        return out


def disk(r_px: float) -> np.ndarray:
    r = max(0, int(np.ceil(r_px)))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    return (xx ** 2 + yy ** 2 <= r_px ** 2 + 1e-9).astype(np.uint8)


def grow(mask: np.ndarray, r_px: float) -> np.ndarray:
    """Maske um r Pixel (kreisförmig) vergrößern – exakt über Distanztransformation."""
    if r_px <= 0:
        return mask.copy()
    inv = (~mask).astype(np.uint8)
    d = cv2.distanceTransform(inv, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    return d <= r_px


def shrink(mask: np.ndarray, r_px: float) -> np.ndarray:
    if r_px <= 0:
        return mask.copy()
    d = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    return d > r_px


def slice_mesh(mesh: trimesh.Trimesh, zs: np.ndarray, r: Raster, close_mm: float = 0.25,
               convex_fallback: bool = True) -> tuple[np.ndarray, int]:
    """Mesh in Schichten auf Höhe zs schneiden und jede Schicht füllen.

    Kleine Löcher im Scan (bis ca. 2·close_mm) werden überbrückt. Ist eine Schicht
    offen (Füllung „läuft aus“), wird ihre konvexe Hülle verwendet – bei Kristallen
    praktisch immer zutreffend. Rückgabe: Masken (len(zs), ny, nx) und Anzahl der
    Schichten, für die die konvexe Hülle einspringen musste."""
    masks = np.zeros((len(zs), r.ny, r.nx), bool)
    close_px = max(1.0, close_mm / r.px)
    pad = int(np.ceil(close_px)) + 2
    fallbacks = 0
    for k, z in enumerate(zs):
        try:
            segs = trimesh.intersections.mesh_plane(mesh, [0, 0, 1.0], [0, 0, float(z)])
        except Exception:
            segs = np.zeros((0, 2, 3))
        if len(segs) == 0:
            continue
        p = r.to_px(segs.reshape(-1, 3)) + pad
        img = np.zeros((r.ny + 2 * pad, r.nx + 2 * pad), np.uint8)
        lines = np.round(p * 16).astype(np.int32).reshape(-1, 2, 2)
        cv2.polylines(img, list(lines), False, 255, 1, cv2.LINE_8, shift=4)
        img = (grow(img > 0, close_px)).astype(np.uint8) * 255
        flood = img.copy()
        ff = np.zeros((flood.shape[0] + 2, flood.shape[1] + 2), np.uint8)
        cv2.floodFill(flood, ff, (0, 0), 128)
        inside = flood != 128                      # Linien + eingeschlossene Fläche
        filled = shrink(inside, close_px)          # Linienstärke wieder abziehen
        if convex_fallback:
            hull = cv2.convexHull(np.round(p).astype(np.int32))
            himg = np.zeros_like(img)
            cv2.fillConvexPoly(himg, hull, 255)
            if filled.sum() < 0.5 * (himg > 0).sum():
                filled = himg > 0
                fallbacks += 1
        masks[k] = filled[pad:pad + r.ny, pad:pad + r.nx]
    return masks, fallbacks
