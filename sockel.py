"""Passender Sockel für Kristalle und Mineralstufen.

Aus dem Scan eines Kristalls wird ein druckfertiger Sockel mit Negativ-Abdruck
erzeugt, in den der Kristall eingesetzt und eingeklebt wird.

Worauf es ankommt (und was beim ersten Versuch schiefging – „ein paar mm zu klein“):

1. **Spiel (Klebespalt)**: Ein exaktes Negativ passt nie. FDM-Drucker drucken Löcher
   0,1–0,3 mm zu klein, der Scan rauscht um ±0,2–0,3 mm. Deshalb wird die Kontur um
   ein einstellbares Spiel vergrößert (Standard 0,6 mm pro Seite).
2. **Hinterschnitte**: Wird der Kristall nach unten hin breiter, kann er nicht in ein
   exaktes Negativ hineingleiten – er bleibt oben hängen. Der Hohlraum wird deshalb
   von unten nach oben „aufsummiert“: Jede Schicht enthält alle Schichten darunter.
   So lässt sich der Kristall immer senkrecht einsetzen.
3. **Silhouetten-Hülle** (optional, aus den Fotos): Bei glänzenden, durchscheinenden
   Kristallen (Rauchquarz, Bergkristall) liegt die rekonstruierte Oberfläche gern etwas
   *innerhalb* des echten Kristalls. Die Umrisse in den Fotos sind dagegen zuverlässig.
   Die daraus berechnete Hülle ist nie kleiner als der Kristall und wird mit dem Mesh
   vereinigt.
4. **Maßkontrolle**: Mit einem Messschieber gemessene Länge des Kristalls korrigiert
   den Maßstab exakt (Fehldruck des Bogens, gewellter Bogen …).
5. **Standsicherheit**: Der Sockel wird so groß gemacht, dass der Kristall erst ab
   einem einstellbaren Neigungswinkel kippen würde.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import trimesh
from shapely.geometry import MultiPoint, Point, Polygon
from shapely import affinity

from .slicing import Raster, grow, slice_mesh

MANIFOLD_ERROR = ""
try:
    from manifold3d import CrossSection, JoinType, Manifold, OpType
    MANIFOLD_OK = True
except Exception as _e:  # pragma: no cover
    MANIFOLD_OK = False
    MANIFOLD_ERROR = f"{_e.__class__.__name__}: {_e}"

try:   # manifold3d 2.x/3.x
    from manifold3d import FillRule as _FillRule
except Exception:   # manifold3d 4.x: Füllregel als eigene Fabrikmethode CrossSection.even_odd
    _FillRule = None


def _even_odd(rings) -> "CrossSection":
    """CrossSection nach Gerade-Ungerade-Regel – läuft mit manifold3d 3.x und 4.x."""
    rings = [np.ascontiguousarray(p, dtype=np.float64) for p in rings]
    if _FillRule is not None:
        return CrossSection(rings, _FillRule.EvenOdd)
    return CrossSection.even_odd(rings)

SHAPES = {
    "kontur": "Kontur (folgt dem Kristall)",
    "rund": "Rund",
    "oval": "Oval",
    "sechseck": "Sechseck",
    "quadrat": "Quadratisch",
}
ORIENTATIONS = {
    "auto": "Automatisch – Spitze nach oben (Einzelkristall)",
    "auto_flip": "Automatisch – umgedreht",
    "scan": "Wie fotografiert (Stufe / Gruppe)",
    "scan_flip": "Wie fotografiert – kopfüber (Spitze steckte in Knete)",
}


@dataclass
class SockelSettings:
    orientation: str = "auto"
    tilt_x_deg: float = 0.0          # Neigung nach vorn/hinten
    tilt_y_deg: float = 0.0          # Neigung nach links/rechts
    rot_z_deg: float = 0.0           # Drehung um die Hochachse
    depth_mm: float | None = None    # Einlasstiefe ab tiefstem Punkt; None = automatisch
    clearance_mm: float = 0.4        # Spiel pro Seite (Klebespalt + Drucktoleranz)
    floor_gap_mm: float = 0.3        # Spiel unter dem Kristall
    wall_mm: float = 5.0             # Rand um die Öffnung
    floor_mm: float = 3.0            # Bodenstärke unter dem Hohlraum
    plinth_mm: float = 0.0           # zusätzliche Podesthöhe
    chamfer_mm: float = 1.2          # Fase an der Oberkante
    shape: str = "kontur"
    min_tip_deg: float = 12.0        # Kipp-Sicherheit
    layer_mm: float = 0.2            # Schichthöhe des Hohlraums
    px_mm: float = 0.1               # Rasterauflösung
    use_hull: bool = True            # Silhouetten-Hülle verwenden, falls vorhanden
    hull_max_expand_mm: float = 1.5  # Hülle darf das Mesh höchstens so weit vergrößern
    smooth: bool = True              # Kristallflächen glätten: jede Schicht als konvexes Vieleck
    true_length_mm: float | None = None   # mit Messschieber gemessene längste Länge
    # Einsetzseite: Richtung (im Modell), die im Sockel nach UNTEN zeigt. Gesetzt vom
    # Sockel-Assistenten (angeklickt oder aus den Vorschlägen). Hat Vorrang vor `orientation`.
    down: tuple | None = None
    preview: bool = False            # schnelle, gröbere Berechnung für die Live-Vorschau


@dataclass
class SockelResult:
    sockel: trimesh.Trimesh
    kristall: trimesh.Trimesh         # Kristall in Einbaulage (zur Kontrolle)
    passprobe: trimesh.Trimesh        # dünnwandiger Schnelltest der Passung
    depth_mm: float
    size_mm: tuple[float, float, float]
    opening_mm: tuple[float, float]   # Öffnung (Breite × Tiefe) an der Oberkante
    tip_angle_deg: float
    scale_factor: float
    hull_used: bool
    hull_added_mm: float              # wie weit die Hülle das Mesh im Mittel vergrößert hat
    fallback_layers: int
    notes: list[str] = field(default_factory=list)


# ----------------------------------------------------------------- Ausrichtung
def _rot(axis, deg):
    return trimesh.transformations.rotation_matrix(np.radians(deg), axis)


def _align_vec(a, b):
    """Rotation (4x4), die Einheitsvektor a auf b dreht."""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(a @ b)
    if np.linalg.norm(v) < 1e-9:
        if c > 0:
            return np.eye(4)
        perp = np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0])
        return trimesh.transformations.rotation_matrix(np.pi, perp)
    return trimesh.transformations.rotation_matrix(np.arccos(np.clip(c, -1, 1)), v)


def _surface_points(m: trimesh.Trimesh, n: int = 30000) -> np.ndarray:
    try:
        pts, _ = trimesh.sample.sample_surface(m, n, seed=0)
    except TypeError:
        pts, _ = trimesh.sample.sample_surface(m, n)
    return np.asarray(pts)


def orientation_matrix(m: trimesh.Trimesh, s: SockelSettings) -> np.ndarray:
    """4x4-Matrix: Modell -> Einbaulage (ohne Verschiebung)."""
    T = np.eye(4)
    if s.down is not None:
        T = _align_vec(np.asarray(s.down, float), np.array([0, 0, -1.0]))
    elif s.orientation in ("auto", "auto_flip"):
        pts = _surface_points(m)
        c = pts.mean(0)
        w, V = np.linalg.eigh(np.cov((pts - c).T))
        axis = V[:, -1]                                   # längste Achse = c-Achse
        t = (pts - c) @ axis
        L = t.max() - t.min()

        def end_area(sel):
            q = pts[sel] - c
            q = q - np.outer(q @ axis, axis)
            if len(q) < 5:
                return 0.0
            b1 = V[:, 0]
            b2 = V[:, 1]
            try:
                return MultiPoint(np.column_stack([q @ b1, q @ b2])).convex_hull.area
            except Exception:
                return 0.0

        a_lo = end_area(t < t.min() + 0.15 * L)
        a_hi = end_area(t > t.max() - 0.15 * L)
        # Spitze = schmaleres Ende -> soll nach oben zeigen
        up = axis if a_hi < a_lo else -axis
        if s.orientation == "auto_flip":
            up = -up
        T = _align_vec(up, np.array([0, 0, 1.0]))
    elif s.orientation == "scan_flip":
        T = _rot([1, 0, 0], 180.0)
    # Grundriss längs zur x-Achse drehen (spart Platz, sieht ordentlich aus)
    pts = trimesh.transform_points(m.vertices[:: max(1, len(m.vertices) // 20000)], T)
    low = pts[pts[:, 2] < pts[:, 2].min() + 0.3 * np.ptp(pts[:, 2])]
    if len(low) > 10:
        xy = low[:, :2] - low[:, :2].mean(0)
        w, V = np.linalg.eigh(np.cov(xy.T))
        a = np.arctan2(V[1, -1], V[0, -1])
        T = _rot([0, 0, 1], -np.degrees(a)) @ T
    T = _rot([0, 0, 1], s.rot_z_deg) @ T
    T = _rot([1, 0, 0], s.tilt_x_deg) @ _rot([0, 1, 0], s.tilt_y_deg) @ T
    return T


def auto_depth(zs: np.ndarray, areas: np.ndarray, height: float) -> float:
    """Einlasstiefe: Der Kristall soll mit seinem vollen Querschnitt etwas eintauchen.
    Bei schräg abgebrochener Basis entsprechend tiefer."""
    lower = zs < 0.45 * height
    if not lower.any() or areas[lower].max() <= 0:
        return float(np.clip(0.2 * height, 4.0, 15.0))
    amax = areas[lower].max()
    z_full = float(zs[lower][np.argmax(areas[lower] >= 0.7 * amax)])
    d = z_full + 0.12 * height
    return float(np.clip(d, 4.0, max(4.0, min(0.4 * height, 25.0))))


def _convex(mask: np.ndarray) -> np.ndarray:
    """Schicht durch ihr konvexes Vieleck ersetzen: Kristallflächen werden gerade,
    Rauschen und kleine Scanlöcher verschwinden (Kristalle sind im Querschnitt konvex)."""
    if not mask.any():
        return mask
    pts = cv2.findNonZero(mask.astype(np.uint8))
    out = np.zeros(mask.shape, np.uint8)
    cv2.fillConvexPoly(out, cv2.convexHull(pts), 1)
    return out.astype(bool) | mask


def _best_rim_depth(m, depth0: float, height: float, r: Raster, s: "SockelSettings", log) -> float:
    """Einlasstiefe so wählen, dass der Spalt an der Oberkante klein bleibt.

    Wird der Kristall nach unten breiter, muss die Öffnung so groß sein wie die breiteste
    Stelle darunter – an der Oberkante entsteht dann ein sichtbarer Spalt. Gesucht wird
    (im Bereich ±40 % um die Starttiefe) die Höhe, an der der Kristall selbst am breitesten
    ist und der Spalt deshalb am kleinsten."""
    lo, hi = max(4.0, 0.75 * depth0), min(height * 0.45, 1.4 * depth0 + 2.0)
    if hi <= lo + 0.5:
        return depth0
    zs = np.arange(0.25, hi + 0.25, 0.25)
    rr = Raster(r.x0, r.y0, 0.2, int(r.nx * r.px / 0.2) + 1, int(r.ny * r.px / 0.2) + 1)
    mk, _ = slice_mesh(m, zs, rr)
    if s.smooth:
        mk = np.array([_convex(k) for k in mk])
    cum = np.logical_or.accumulate(mk, axis=0)
    a_cum = cum.reshape(len(zs), -1).sum(1)
    a = mk.reshape(len(zs), -1).sum(1)
    excess = (a_cum - a) / np.maximum(1, a)          # relativer Spalt an der Oberkante
    cand = (zs >= lo) & (zs <= hi)
    if not cand.any():
        return depth0
    # leichte Vorliebe für die Starttiefe, damit es bei gleichem Spalt nicht springt
    score = excess + 0.004 * np.abs(zs - depth0)
    best = float(zs[cand][np.argmin(score[cand])])
    e0 = float(excess[np.argmin(np.abs(zs - depth0))])
    e1 = float(excess[cand][np.argmin(score[cand])])
    if e1 < e0 - 0.01:
        log(f"Einlasstiefe {depth0:.1f} → {best:.1f} mm angepasst (kleinerer Spalt an der Oberkante)")
        return best
    return depth0


# ------------------------------------------------------- Helfer für den Assistenten
def _unit(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v) or 1.0)


def _angle(a, b) -> float:
    return float(np.degrees(np.arccos(np.clip(_unit(a) @ _unit(b), -1, 1))))


def side_proposals(m: trimesh.Trimesh) -> list[tuple[str, np.ndarray]]:
    """3–4 Vorschläge für die Einsetzseite (Richtung, die nach unten zeigt).

    Längsachse (breites und schmales Ende), größte ebene Fläche (oft die Bruchfläche)
    und die Unterseite beim Fotografieren. Doppelte Richtungen (< 25°) entfallen."""
    pts = _surface_points(m, 20000)
    c = pts.mean(0)
    w, V = np.linalg.eigh(np.cov((pts - c).T))
    axis = V[:, -1]
    t = (pts - c) @ axis
    L = t.max() - t.min()

    def end_area(sel):
        q = pts[sel] - c
        if len(q) < 5:
            return 0.0
        return MultiPoint(np.column_stack([q @ V[:, 0], q @ V[:, 1]])).convex_hull.area

    a_lo = end_area(t < t.min() + 0.15 * L)
    a_hi = end_area(t > t.max() - 0.15 * L)
    wide = -axis if a_lo >= a_hi else axis           # breites Ende (Richtung vom Zentrum weg)
    cand = [("Breites Ende der Längsachse (meist die Bruchfläche)", wide),
            ("Schmales Ende der Längsachse", -wide)]
    # größte ebene Fläche: Flächennormalen (flächengewichtet) um Kandidatenrichtungen sammeln
    n = m.face_normals
    a = m.area_faces
    k = 600
    i = np.arange(k) + 0.5
    phi = np.arccos(1 - 2 * i / k)
    th = np.pi * (1 + 5 ** 0.5) * i
    dirs = np.column_stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)])
    score = ((n @ dirs.T) > np.cos(np.radians(12))).T.astype(float) @ a
    order = np.argsort(-score)
    for j in order[:40]:
        d = dirs[j]
        if all(_angle(d, v) > 30 for _, v in cand):
            sel = (n @ d) > np.cos(np.radians(12))
            d = _unit((n[sel] * a[sel, None]).sum(0))
            cand.append((f"Größte ebene Fläche (ca. {score[j]:.0f} mm²)", d))
            break
    cand.append(("Unterseite beim Fotografieren", np.array([0, 0, -1.0])))
    out = []
    for lbl, v in cand:
        if all(_angle(v, u) > 25 for _, u in out):
            out.append((lbl, _unit(v)))
    return out[:4]


def pick_down(m: trimesh.Trimesh, point, radius: float | None = None) -> np.ndarray:
    """Angeklickter Punkt → Einsetzrichtung: gemittelte Außennormale in der Umgebung."""
    point = np.asarray(point, float)
    radius = radius or max(2.0, 0.08 * float(max(m.extents)))
    ctr = m.triangles_center
    sel = np.linalg.norm(ctr - point, axis=1) < radius
    if sel.sum() < 3:
        sel = np.argsort(np.linalg.norm(ctr - point, axis=1))[:20]
    v = (m.face_normals[sel] * m.area_faces[sel, None]).sum(0)
    if np.linalg.norm(v) < 1e-9:
        v = point - m.centroid
    return _unit(v)


def oriented(crystal: trimesh.Trimesh, s: "SockelSettings") -> tuple[trimesh.Trimesh, np.ndarray]:
    """Kristall in Einbaulage (tiefster Punkt auf z = 0) und die Gesamtmatrix dazu."""
    m = crystal.copy()
    k = 1.0
    if s.true_length_mm:
        k = s.true_length_mm / float(max(m.extents))
    T = orientation_matrix(m, s) @ np.diag([k, k, k, 1.0])
    m.apply_transform(T)
    sh = trimesh.transformations.translation_matrix([0, 0, -m.bounds[0][2]])
    m.apply_transform(sh)
    return m, sh @ T


@dataclass
class DepthProfile:
    zs: np.ndarray             # Höhe ab tiefstem Punkt (mm)
    rim_gap_mm: np.ndarray     # zusätzlicher mittlerer Randspalt durch Hinterschnitt (mm)
    best_mm: float             # Einlasstiefe mit kleinstem Randspalt (im sinnvollen Bereich)
    auto_mm: float             # Starttiefe nach Kristallgröße
    height: float

    def gap_at(self, z: float) -> float:
        return float(np.interp(z, self.zs, self.rim_gap_mm))


def depth_profile(m_or: trimesh.Trimesh, s: "SockelSettings") -> DepthProfile:
    """Für den Schieberegler „Einlasstiefe“: Randspalt in Abhängigkeit von der Tiefe.
    m_or: Kristall in Einbaulage (aus `oriented`)."""
    height = float(m_or.extents[2])
    r = Raster.around(m_or.bounds[0][:2], m_or.bounds[1][:2], 0.2, margin=1.0)
    zs = np.arange(0.25, min(height * 0.6, 40.0), 0.25)
    mk, _ = slice_mesh(m_or, zs, r)
    if s.smooth:
        mk = np.array([_convex(k) for k in mk])
    areas = mk.reshape(len(zs), -1).sum(1) * 0.04
    cum = np.logical_or.accumulate(mk, axis=0)
    a_cum = cum.reshape(len(zs), -1).sum(1) * 0.04
    peri = np.array([sum(cv2.arcLength(c, True) for c in
                         cv2.findContours(k.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0])
                     for k in mk]) * 0.2
    gap = (a_cum - areas) / np.maximum(peri, 1e-6)
    auto = float(min(auto_depth(zs, areas, height), height - 0.5))
    best = _best_rim_depth(m_or, auto, height, Raster.around(m_or.bounds[0][:2], m_or.bounds[1][:2],
                                                             0.1, margin=1.0), s, lambda *_: None)
    return DepthProfile(zs, gap, float(best), auto, height)


# ------------------------------------------------------------------ Geometrie
def _poly_mm(mask: np.ndarray, r: Raster) -> Polygon:
    cs = r.contours_mm(mask)
    pts = np.vstack(cs) if cs else np.zeros((0, 2))
    return MultiPoint(pts).convex_hull


def _body_outline(open_poly: Polygon, s: SockelSettings, wall: float) -> Polygon:
    base = open_poly.buffer(wall, join_style=1)
    if s.shape == "kontur":
        return base.simplify(0.05)
    c = base.centroid
    if s.shape == "rund":
        (cx, cy), rad = cv2.minEnclosingCircle(np.asarray(base.exterior.coords, np.float32))
        return Point(cx, cy).buffer(rad, quad_segs=48)
    if s.shape == "oval":
        pts = np.asarray(base.exterior.coords)
        ctr = pts.mean(0)
        w, V = np.linalg.eigh(np.cov((pts - ctr).T))
        q = (pts - ctr) @ V
        a, b = np.abs(q).max(0) * 1.0
        # Ellipse vergrößern, bis alle Punkte drin sind
        k = np.sqrt(((q[:, 0] / a) ** 2 + (q[:, 1] / b) ** 2).max())
        e = affinity.scale(Point(0, 0).buffer(1.0, quad_segs=48), a * k, b * k)
        ang = np.degrees(np.arctan2(V[1, 0], V[0, 0]))
        return affinity.translate(affinity.rotate(e, ang, origin=(0, 0)), *ctr)
    n = 6 if s.shape == "sechseck" else 4
    pts = np.asarray(base.exterior.coords) - [c.x, c.y]
    ang = np.arange(n) * 2 * np.pi / n + (np.pi / n if n == 4 else 0)
    normals = np.column_stack([np.cos(ang + np.pi / n), np.sin(ang + np.pi / n)])
    d = (pts @ normals.T).max(0)
    rad = d.max() / np.cos(np.pi / n)
    reg = Polygon(np.column_stack([np.cos(ang), np.sin(ang)]) * rad)
    rr = min(2.0, rad * 0.15)
    reg = reg.buffer(-rr, join_style=2).buffer(rr, quad_segs=8)
    return affinity.translate(reg, c.x, c.y)


def _cs(polys) -> "CrossSection":
    if isinstance(polys, Polygon):
        rings = [np.asarray(polys.exterior.coords)[:-1]] + [np.asarray(i.coords)[:-1] for i in polys.interiors]
    else:
        rings = polys
    return _even_odd(rings)


def _body(outline: Polygon, height: float, chamfer: float) -> "Manifold":
    ch = min(chamfer, height * 0.4, 0.25 * min(outline.bounds[2] - outline.bounds[0],
                                               outline.bounds[3] - outline.bounds[1]))
    lower = Manifold.extrude(_cs(outline), height - ch if ch > 0.05 else height)
    if ch <= 0.05:
        return lower
    inner = outline.buffer(-ch, join_style=1)
    if inner.is_empty:
        return Manifold.extrude(_cs(outline), height)
    if inner.geom_type != "Polygon":
        inner = max(inner.geoms, key=lambda g: g.area)
    top = Manifold.extrude(_cs(inner), 0.01).translate((0, 0, height - 0.01))
    if outline.equals(outline.convex_hull.buffer(0)) or outline.convex_hull.area - outline.area < 1e-3 * outline.area:
        cap = Manifold.batch_hull([Manifold.extrude(_cs(outline), 0.01).translate((0, 0, height - ch - 0.01)), top])
    else:
        # nicht konvex: Fase in Stufen annähern
        cap = Manifold()
        steps = 6
        for i in range(steps):
            o = outline.buffer(-ch * (i + 1) / steps, join_style=1)
            if o.is_empty:
                break
            if o.geom_type != "Polygon":
                o = max(o.geoms, key=lambda g: g.area)
            cap = cap + Manifold.extrude(_cs(o), ch / steps + 0.001).translate(
                (0, 0, height - ch + ch * i / steps))
    return lower + cap


def _bands(masks: list[np.ndarray], z_lo: list[float], z_top: float, r: Raster) -> "Manifold":
    """Hohlraum aus Schichtmasken, die nach oben hin wachsen (verschachtelt).

    Jede (neue) Schicht wird als Prisma von ihrer Unterkante bis ganz nach oben
    extrudiert; die Vereinigung ergibt die Stufenform. Gleiche Nachbarschichten werden
    zusammengefasst."""
    parts = []
    prev = None
    rank = 0
    for k, mk in enumerate(masks):
        if prev is not None and np.array_equal(mk, prev):
            continue
        prev = mk
        if not mk.any():
            continue
        cs = r.contours_mm(mk)
        if cs:
            # Jede höhere Schicht minimal (3 µm) größer: so fallen keine Wände exakt
            # zusammen und das Netz bleibt sauber geschlossen (keine „Kanten-Kneifstellen“).
            sec = _cs(cs)
            if rank:
                sec = sec.offset(0.003 * rank, JoinType.Miter, 2.0)
            rank += 1
            parts.append(Manifold.extrude(sec, z_top - z_lo[k]).translate((0, 0, z_lo[k])))
    if not parts:
        return Manifold()
    return Manifold.batch_boolean(parts, OpType.Add)


def to_trimesh(m: "Manifold") -> trimesh.Trimesh:
    # process=False: Manifold liefert bereits ein geschlossenes, konsistentes Netz.
    # trimesh würde sonst hauchdünne Dreiecke entfernen und dadurch Löcher erzeugen.
    try:
        m = m.simplify(0.0005)
    except Exception:
        pass
    g = m.to_mesh()
    return trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3].astype(np.float64),
                           np.asarray(g.tri_verts), process=False)


# ------------------------------------------------------------------ Hauptfunktion
def make_sockel(crystal: trimesh.Trimesh, s: SockelSettings, hull=None, log=print) -> SockelResult:
    """crystal: Kristall-Mesh in mm (z. B. modell.stl). hull: optionale Silhouetten-Hülle
    (Objekt mit .contains(points) im selben Koordinatensystem wie crystal)."""
    if not MANIFOLD_OK:
        raise RuntimeError(f"Geometrie-Paket manifold3d lässt sich nicht laden ({MANIFOLD_ERROR})")
    notes = []
    if s.preview:
        from dataclasses import replace as _rep
        s = _rep(s, px_mm=max(s.px_mm, 0.2), layer_mm=max(s.layer_mm, 0.4))
    m = crystal.copy()
    scale = 1.0
    if s.true_length_mm:
        scan_len = float(max(m.extents))
        scale = s.true_length_mm / scan_len
        if abs(scale - 1) > 0.15:
            raise ValueError(f"Gemessene Länge {s.true_length_mm:.1f} mm passt nicht zum Scan "
                             f"({scan_len:.1f} mm). Längste Kante des Kristalls messen.")
        m.apply_scale(scale)
        log(f"Maßkorrektur: Scan {scan_len:.1f} mm → gemessen {s.true_length_mm:.1f} mm "
            f"(Faktor {scale:.4f})")
    T = orientation_matrix(m, s)
    if scale != 1.0:
        T = T @ np.diag([scale, scale, scale, 1.0])
    m = crystal.copy()
    m.apply_transform(T)
    lo = m.bounds[0]
    shift = np.array([0, 0, -lo[2]])
    m.apply_translation(shift)
    height = float(m.extents[2])

    # Grobe Schichten über den ganzen Kristall (Schwerpunkt, Auto-Tiefe)
    r = Raster.around(m.bounds[0][:2], m.bounds[1][:2], s.px_mm,
                      margin=s.clearance_mm + s.hull_max_expand_mm + 1.0)
    zc = np.arange(0.25, height, 0.5)
    coarse, _ = slice_mesh(m, zc, Raster(r.x0, r.y0, 0.25, int(r.nx * r.px / 0.25) + 1,
                                         int(r.ny * r.px / 0.25) + 1))
    areas = coarse.reshape(len(zc), -1).sum(1) * 0.25 ** 2
    xs_c = r.x0 + (np.arange(coarse.shape[2]) + 0.5) * 0.25
    ys_c = r.y0 + (np.arange(coarse.shape[1]) + 0.5) * 0.25
    vol = areas.sum() * 0.5
    if vol <= 0:
        raise RuntimeError("Kristall-Mesh ist leer oder nicht geschlossen.")
    cog = np.array([
        (coarse.sum(1) * xs_c).sum() * 0.25 ** 2 * 0.5 / vol,
        (coarse.sum(2) * ys_c).sum() * 0.25 ** 2 * 0.5 / vol,
        (areas * zc).sum() * 0.5 / vol])

    depth = s.depth_mm if s.depth_mm else auto_depth(zc, areas, height)
    depth = float(min(depth, height - 0.5))
    if not s.depth_mm:
        depth = _best_rim_depth(m, depth, height, r, s, log)
    log(f"Kristall in Einbaulage: {m.extents[0]:.1f} × {m.extents[1]:.1f} × {height:.1f} mm, "
        f"Einlasstiefe {depth:.1f} mm")

    # Feine Schichten im Einlassbereich. Geschnitten wird jeweils an der OBERKANTE einer
    # Schicht (plus eine Schicht ganz unten): zusammen mit dem Aufsummieren nach oben ist so
    # alles, was unterhalb einer Höhe liegt, sicher im Hohlraum enthalten.
    zs = np.concatenate([[0.02], np.arange(s.layer_mm, depth + s.layer_mm * 0.5, s.layer_mm)])
    masks, fb = slice_mesh(m, zs, r)
    if fb:
        log(f"{fb} Schichten über die konvexe Hülle geschlossen (Scan dort offen)")

    hull_used, added = False, 0.0
    if s.smooth:
        masks = np.array([_convex(mk) for mk in masks])
    if hull is not None and s.use_hull:
        Tinv = np.linalg.inv(trimesh.transformations.translation_matrix(shift) @ T)
        xs, ys = r.centers()
        X, Y = np.meshgrid(xs, ys)
        lim = s.hull_max_expand_mm / s.px_mm
        before = masks.sum()
        peri = 0.0
        for k in range(len(zs)):
            for c in r.contours_mm(masks[k]):
                peri += float(np.linalg.norm(np.diff(np.vstack([c, c[:1]]), axis=0), axis=1).sum())
        for k, z in enumerate(zs):
            near = grow(masks[k], lim) if masks[k].any() else np.zeros_like(masks[k])
            idx = np.nonzero(near)
            if len(idx[0]) == 0:
                continue
            P = np.column_stack([X[idx], Y[idx], np.full(len(idx[0]), z)])
            inside = hull.contains(trimesh.transform_points(P, Tinv))
            masks[k][idx[0][inside], idx[1][inside]] = True
        if masks.sum() > before:
            hull_used = True
            # mittlere Vergrößerung ≈ Flächenzuwachs / Umfang
            added = float((masks.sum() - before) * s.px_mm ** 2 / max(peri, 1e-6))
            log(f"Silhouetten-Hülle berücksichtigt (Hohlraum dadurch im Mittel ca. {added:.2f} mm größer)")

    if s.smooth and hull_used:
        masks = np.array([_convex(mk) for mk in masks])
    # Hinterschnitte entfernen: jede Schicht enthält alle darunter liegenden
    cav = np.logical_or.accumulate(masks, axis=0)
    # +1 Pixel: Umrisse laufen durch Pixelmitten und werden leicht vereinfacht
    cav = np.array([grow(c, s.clearance_mm / s.px_mm + 1.0) for c in cav])

    base_z = s.floor_mm + s.plinth_mm                     # Kristall-Unterkante liegt hier
    H = s.floor_mm + s.plinth_mm + depth                  # Oberkante Sockel
    open_poly = _poly_mm(cav[-1], r)

    # Standsicherheit: Rand vergrößern, bis der Kristall erst ab min_tip_deg kippt
    wall = s.wall_mm
    for _ in range(60):
        outline = _body_outline(open_poly, s, wall)
        d_edge = outline.exterior.distance(Point(cog[0], cog[1]))
        if not outline.contains(Point(cog[0], cog[1])):
            d_edge = -d_edge
        h_cog = cog[2] + base_z
        tip = float(np.degrees(np.arctan2(d_edge, h_cog)))
        if tip >= s.min_tip_deg or s.min_tip_deg <= 0:
            break
        wall += 1.0
    if wall > s.wall_mm:
        notes.append(f"Rand für Standsicherheit auf {wall:.0f} mm vergrößert")

    body = _body(outline, H, s.chamfer_mm)
    # Schicht k reicht von (Oberkante Schicht k−1) bis (Oberkante k), um das Bodenspiel abgesenkt
    z_lo = [base_z - s.floor_gap_mm] + [base_z - s.floor_gap_mm + z for z in zs[:-1]]
    cavity = _bands(list(cav), z_lo, H + 1.0, r)          # +1 mm: sauber durch die Oberkante
    sock = to_trimesh(body - cavity)

    # Passprobe: 1,2 mm Wand um den Hohlraum, 0,8 mm Boden – druckt in wenigen Minuten
    if s.preview:
        probe = trimesh.Trimesh()
    else:
        wall_px = 1.2 / s.px_mm
        outer = [grow(c, wall_px) for c in cav]
        shell_out = _bands(outer, z_lo, H, r) + Manifold.extrude(_cs(r.contours_mm(outer[0])), 0.8).translate(
            (0, 0, z_lo[0] - 0.8))
        probe = to_trimesh(shell_out - cavity)
        probe.apply_translation([0, 0, -probe.bounds[0][2]])

    kr = m.copy()
    kr.apply_translation([0, 0, base_z])
    bx = sock.bounds
    ow = open_poly.bounds
    res = SockelResult(sock, kr, probe, depth, tuple(float(v) for v in sock.extents),
                       (ow[2] - ow[0], ow[3] - ow[1]), tip, scale, hull_used, added, fb, notes)
    log(f"Sockel: {res.size_mm[0]:.1f} × {res.size_mm[1]:.1f} × {res.size_mm[2]:.1f} mm, "
        f"Öffnung {res.opening_mm[0]:.1f} × {res.opening_mm[1]:.1f} mm, kippt erst ab {tip:.0f}°")
    del bx
    return res


def make_probe_set(crystal: trimesh.Trimesh, s: SockelSettings, hull=None, step_mm: float = 0.2,
                   log=print) -> tuple[trimesh.Trimesh, list[float]]:
    """Drei Passproben nebeneinander mit Spiel (Spiel − step, Spiel, Spiel + step).

    Einmal drucken, Kristall in alle drei stecken, die schönste nehmen. Zur Unterscheidung
    tragen die Proben 1, 2 bzw. 3 kleine Nasen am Fuß (1 = enger, 3 = weiter)."""
    from dataclasses import replace
    vals = [max(0.0, s.clearance_mm - step_mm), s.clearance_mm, s.clearance_mm + step_mm]
    parts, x = [], 0.0
    for i, c in enumerate(vals):
        r = make_sockel(crystal, replace(s, clearance_mm=c), hull=hull, log=lambda *_: None)
        p = r.passprobe.copy()
        lo, hi = p.bounds
        p.apply_translation([x - lo[0], -(lo[1] + hi[1]) / 2, -lo[2]])
        w = hi[0] - lo[0]
        for k in range(i + 1):   # Nasen an der Vorderseite
            tab = trimesh.creation.box(extents=[1.6, 2.0, 1.0])
            tab.apply_translation([x + w / 2 - (i * 1.4) + k * 2.8, -(hi[1] - lo[1]) / 2 - 0.6, 0.5])
            p = trimesh.util.concatenate([p, tab])
        parts.append(p)
        x += w + 4.0
    out = trimesh.util.concatenate(parts)
    log("Passproben-Set: Spiel " + " / ".join(f"{v:.1f}" for v in vals) + " mm (1 / 2 / 3 Nasen)")
    return out, vals


def export(res: SockelResult, out_dir: Path, name: str = "sockel") -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "sockel": out_dir / f"{name}.stl",
        "passprobe": out_dir / f"{name}_passprobe.stl",
        "kristall": out_dir / f"{name}_kristall_eingesetzt.stl",
    }
    res.sockel.export(files["sockel"])
    res.passprobe.export(files["passprobe"])
    res.kristall.export(files["kristall"])
    return files
