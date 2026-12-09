"""Export des Kristall-Modells (Reiter „Nur Modell“): Ausrichtung, Silhouetten-Hülle,
STL / OBJ / 3MF / STEP – alles in echten Millimetern.

STEP wird ohne Zusatzbibliothek geschrieben: Jedes Dreieck wird zu einer ebenen Fläche
eines geschlossenen Volumenkörpers („facettierter Körper“). So lässt sich der Kristall in
jedem CAD-Programm (Fusion, FreeCAD, SolidWorks, Inventor, Onshape …) als Körper öffnen
und z. B. für eigene Sockel-Konstruktionen weiterverwenden.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import trimesh

FORMATS = {"stl": "STL", "obj": "OBJ", "3mf": "3MF", "step": "STEP"}
ORIENT = {
    "scan": "Wie gescannt (auf dem Bogen liegend)",
    "upright": "Längsachse senkrecht (breites Ende unten)",
    "lying": "Längsachse entlang X (liegend)",
}


# ----------------------------------------------------------------- Ausrichtung
def orient_model(mesh: trimesh.Trimesh, mode: str = "scan") -> tuple[trimesh.Trimesh, np.ndarray]:
    """Modell ausrichten: unten auf z = 0, Grundriss mittig. Rückgabe: Mesh und 4x4-Matrix."""
    from .sockel import _align_vec, side_proposals
    m = mesh.copy()
    T = np.eye(4)
    if mode in ("upright", "lying"):
        props = side_proposals(m)
        down = props[0][1]                        # breites Ende der Längsachse
        if mode == "upright":
            T = _align_vec(down, np.array([0, 0, -1.0]))
        else:
            T = _align_vec(down, np.array([-1.0, 0, 0]))
            # flachste stabile Lage: kleinste Höhe um die x-Achse suchen
            m2 = m.copy()
            m2.apply_transform(T)
            best, ang = None, 0.0
            for a in range(0, 180, 5):
                R = trimesh.transformations.rotation_matrix(np.radians(a), [1, 0, 0])
                h = np.ptp(trimesh.transform_points(m2.vertices[:: max(1, len(m2.vertices) // 5000)], R)[:, 2])
                if best is None or h < best:
                    best, ang = h, a
            T = trimesh.transformations.rotation_matrix(np.radians(ang), [1, 0, 0]) @ T
    m.apply_transform(T)
    lo, hi = m.bounds
    sh = trimesh.transformations.translation_matrix([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    m.apply_transform(sh)
    return m, sh @ T


# --------------------------------------------------------- Silhouetten-Hülle
def merge_hull(mesh: trimesh.Trimesh, hull, max_expand_mm: float = 1.5, pitch: float = 0.25,
               log=print) -> trimesh.Trimesh:
    """Mesh um die Silhouetten-Hülle ergänzen (höchstens max_expand_mm nach außen).

    Ergebnis ist ein neu vernetzter, geschlossener Körper (Auflösung ≈ pitch). Er ist dort
    größer als der Scan, wo die Fotos-Umrisse zeigen, dass der Scan zu klein ist."""
    from manifold3d import Manifold
    from scipy import ndimage

    from .slicing import Raster, grow, slice_mesh
    lo, hi = mesh.bounds
    pad = max_expand_mm + 3 * pitch
    lo, hi = lo - pad, hi + pad
    n = np.ceil((hi - lo) / pitch).astype(int) + 1
    if np.prod(n) > 25_000_000:
        pitch *= (np.prod(n) / 25_000_000) ** (1 / 3)
        n = np.ceil((hi - lo) / pitch).astype(int) + 1
    r = Raster(float(lo[0]), float(lo[1]), pitch, int(n[0]), int(n[1]))
    zs = lo[2] + (np.arange(n[2]) + 0.5) * pitch
    occ, _ = slice_mesh(mesh, zs, r)                       # [nz, ny, nx]
    xs, ys = r.centers()
    X, Y = np.meshgrid(xs, ys)
    lim = max_expand_mm / pitch
    added = 0
    for k, z in enumerate(zs):
        near = grow(occ[k], lim) if occ[k].any() else np.zeros_like(occ[k])
        idx = np.nonzero(near & ~occ[k])
        if len(idx[0]) == 0:
            continue
        P = np.column_stack([X[idx], Y[idx], np.full(len(idx[0]), z)])
        inside = hull.contains(P)
        occ[k][idx[0][inside], idx[1][inside]] = True
        added += int(inside.sum())
    log(f"Silhouetten-Hülle: {added * pitch ** 3 / 1000:.2f} cm³ ergänzt")
    occ = np.transpose(occ, (2, 1, 0))                     # -> [nx, ny, nz]
    inside_d = ndimage.distance_transform_edt(occ)
    outside_d = ndimage.distance_transform_edt(~occ)
    sdf = ((inside_d - outside_d) * pitch).astype(np.float32)
    sdf = ndimage.gaussian_filter(sdf, 0.7)
    nx, ny, nz = sdf.shape

    def f(x, y, z):
        fx, fy, fz = (x - lo[0]) / pitch - 0.5, (y - lo[1]) / pitch - 0.5, (z - lo[2]) / pitch - 0.5
        i, j, k = int(np.floor(fx)), int(np.floor(fy)), int(np.floor(fz))
        if i < 0 or j < 0 or k < 0 or i >= nx - 1 or j >= ny - 1 or k >= nz - 1:
            return -1.0
        a, b, c = fx - i, fy - j, fz - k
        s = sdf
        c00 = s[i, j, k] * (1 - a) + s[i + 1, j, k] * a
        c10 = s[i, j + 1, k] * (1 - a) + s[i + 1, j + 1, k] * a
        c01 = s[i, j, k + 1] * (1 - a) + s[i + 1, j, k + 1] * a
        c11 = s[i, j + 1, k + 1] * (1 - a) + s[i + 1, j + 1, k + 1] * a
        return float((c00 * (1 - b) + c10 * b) * (1 - c) + (c01 * (1 - b) + c11 * b) * c)

    man = Manifold.level_set(f, [float(v) for v in (*lo, *hi)], pitch)
    g = man.to_mesh()
    out = trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3].astype(float), np.asarray(g.tri_verts),
                          process=False)
    parts = out.split(only_watertight=False)
    if len(parts) > 1:
        out = max(parts, key=lambda p: abs(p.volume))
    # Unterseite wieder exakt auf z wie vorher (Glättung rundet die Auflage minimal)
    return out


# ----------------------------------------------------------------------- STEP
def write_step(mesh: trimesh.Trimesh, path: Path, name: str = "kristall", max_faces: int = 20000,
               log=print) -> int:
    """Mesh als STEP (AP214, facettierter Körper) schreiben. Rückgabe: Anzahl Flächen."""
    m = mesh.copy()
    if len(m.faces) > max_faces:
        try:
            m = m.simplify_quadric_decimation(face_count=max_faces)
            log(f"STEP: auf {len(m.faces):,} Dreiecke vereinfacht (CAD-Programme werden sonst träge)"
                .replace(",", "."))
        except Exception:
            pass
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())
    m.remove_unreferenced_vertices()
    V, F = np.asarray(m.vertices, float), np.asarray(m.faces)
    solid = bool(m.is_watertight)
    if solid and m.volume < 0:
        F = F[:, ::-1]
    N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)

    lines: list[str] = []
    nid = [0]

    def ent(txt: str) -> int:
        nid[0] += 1
        lines.append(f"#{nid[0]}={txt};")
        return nid[0]

    def f6(x):
        return f"{x:.6f}"

    ctx_app = ent("APPLICATION_CONTEXT('automotive design')")
    ent(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{ctx_app})")
    pctx = ent(f"PRODUCT_CONTEXT('',#{ctx_app},'mechanical')")
    prod = ent(f"PRODUCT('{name}','{name}','',(#{pctx}))")
    ent(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{prod}))")
    pdf = ent(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pdc = ent(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{ctx_app},'design')")
    pd = ent(f"PRODUCT_DEFINITION('design','',#{pdf},#{pdc})")
    pds = ent(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")
    u_len = ent("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    u_ang = ent("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    u_sol = ent("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = ent(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-04),#{u_len},'distance_accuracy_value',"
              "'confusion accuracy')")
    gctx = ent(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
               f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{u_len},#{u_ang},#{u_sol}))REPRESENTATION_CONTEXT('Context','3D'))")
    o = ent("CARTESIAN_POINT('',(0.,0.,0.))")
    dz = ent("DIRECTION('',(0.,0.,1.))")
    dx = ent("DIRECTION('',(1.,0.,0.))")
    origin_ax = ent(f"AXIS2_PLACEMENT_3D('',#{o},#{dz},#{dx})")

    pts = [ent(f"CARTESIAN_POINT('',({f6(p[0])},{f6(p[1])},{f6(p[2])}))") for p in V]
    vtx = [ent(f"VERTEX_POINT('',#{p})") for p in pts]
    edges: dict[tuple[int, int], int] = {}

    def edge(a: int, b: int) -> tuple[int, bool]:
        key = (a, b) if a < b else (b, a)
        if key not in edges:
            d = V[key[1]] - V[key[0]]
            ln = float(np.linalg.norm(d)) or 1e-9
            d = d / ln
            dr = ent(f"DIRECTION('',({f6(d[0])},{f6(d[1])},{f6(d[2])}))")
            vec = ent(f"VECTOR('',#{dr},{f6(ln)})")
            line = ent(f"LINE('',#{pts[key[0]]},#{vec})")
            edges[key] = ent(f"EDGE_CURVE('',#{vtx[key[0]]},#{vtx[key[1]]},#{line},.T.)")
        return edges[key], (a < b)

    faces = []
    for f, n in zip(F, N):
        oes = []
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            e, same = edge(int(a), int(b))
            oes.append(ent(f"ORIENTED_EDGE('',*,*,#{e},{'.T.' if same else '.F.'})"))
        loop = ent("EDGE_LOOP('',(" + ",".join(f"#{x}" for x in oes) + "))")
        bound = ent(f"FACE_OUTER_BOUND('',#{loop},.T.)")
        ref = V[f[1]] - V[f[0]]
        ref /= (np.linalg.norm(ref) or 1.0)
        nd = ent(f"DIRECTION('',({f6(n[0])},{f6(n[1])},{f6(n[2])}))")
        rd = ent(f"DIRECTION('',({f6(ref[0])},{f6(ref[1])},{f6(ref[2])}))")
        ax = ent(f"AXIS2_PLACEMENT_3D('',#{pts[f[0]]},#{nd},#{rd})")
        pl = ent(f"PLANE('',#{ax})")
        faces.append(ent(f"ADVANCED_FACE('',(#{bound}),#{pl},.T.)"))
    flist = ",".join(f"#{x}" for x in faces)
    if solid:
        shell = ent(f"CLOSED_SHELL('',({flist}))")
        body = ent(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")
        rep = ent(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{origin_ax},#{body}),#{gctx})")
    else:
        shell = ent(f"OPEN_SHELL('',({flist}))")
        body = ent(f"SHELL_BASED_SURFACE_MODEL('{name}',(#{shell}))")
        rep = ent(f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('',(#{origin_ax},#{body}),#{gctx})")
    ent(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")

    stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    head = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ScanForge 3D - Kristall-Scan'),'2;1');\n"
            f"FILE_NAME('{Path(path).name}','{stamp}',(''),(''),'ScanForge 3D','ScanForge 3D','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
    Path(path).write_text(head + "\n".join(lines) + "\nENDSEC;\nEND-ISO-10303-21;\n", encoding="ascii")
    if not solid:
        log("STEP: Modell ist nicht ganz geschlossen – als Flächenmodell gespeichert")
    return len(F)


# --------------------------------------------------------------------- Export
@dataclass
class ExportResult:
    files: dict[str, Path]
    size_mm: tuple[float, float, float]
    hull_used: bool


def export_model(mesh: trimesh.Trimesh, out_dir: Path, name: str, formats: list[str],
                 orient: str = "scan", hull=None, hull_max_expand_mm: float = 1.5,
                 log=print) -> ExportResult:
    """Kristall-Modell in den gewählten Formaten speichern (ohne Sockel)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    m = mesh
    used = False
    if hull is not None:
        m = merge_hull(mesh, hull, hull_max_expand_mm, log=log)
        used = True
    m, T = orient_model(m, orient)
    files = {}
    for fmt in formats:
        p = out_dir / f"{name}.{fmt}"
        if fmt == "step":
            write_step(m, p, name=name, log=log)
        else:
            m.export(p)
        files[fmt] = p
        log(f"Gespeichert: {p.name}")
    return ExportResult(files, tuple(float(v) for v in m.extents), used)
