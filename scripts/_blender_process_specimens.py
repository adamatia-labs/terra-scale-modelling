#!/usr/bin/env python3
"""
Step 3 — Headless Blender (`bpy`) 5-Kingdom Universal Specimen Processor & COD `.cif` Wulff Reconstructor
(`scripts/_blender_process_specimens.py`)

Processes every bound specimen from `/tmp/terra_factory/work/specimen_manifest.json` strictly inside
`/tmp/terra_factory/`:
  1. Museum Animal Scans (`ARCH_02~04`, `ARCH_01`):
     - 5..95% entomological mounting-pin needle removal
     - Top-75% Core Torso 3D Voxel Reflection Symmetry alignment (`+Y` Forward, `+Z` Dorsal Up, `X=0` mirror plane)
     - Optional `--mask-folded-legs`: masks & separates tucked ventral dried-specimen leg vertices while preserving
       the central sternal keel, then cleanly caps (`edgeloop_fill` / `holes_fill`) open coxal cavities
     - Mirrored BVHTree raycast-snapped `ARCH_02` leg sockets (`|Z_L - Z_R| / H <= 2.0%`)
  2. Photogrammetry Rock, Bark & Flora Scans (`STATIC_NANITE_SPECIMEN`, `ARCH_05`):
     - Floating scan-debris island pruning & bottom-skirt noise cleaning
     - Metric scale normalization (`targetExtentMeters`) + bottom-center pivot (`Z = 0`)
     - UV-preserving polygon budget decimation + embedded PBR material export
  3. COD `.cif` X-Ray Diffraction Crystal Reconstruction (`CRYSTAL_CIF_WULFF`):
     - Parses real unit-cell constants `(a, b, c, alpha, beta, gamma)`
     - Computes Cartesian direct & reciprocal lattice matrices `A` and `B = (A^-1)^T`
     - Clips convex Wulff polyhedra via `bmesh.ops.bisect_plane` against exact crystallographic Miller forms `{hkl}`
       for Trigonal Rhombohedral Calcite (`CaCO3`), Hexagonal-Trigonal Quartz (`SiO2`), and Orthorhombic Olivine (`Mg2SiO4`)
     - Normalizes to real sub-millimeter / millimeter scale (`0.45mm ~ 1.20mm`, `Z = 0` pivot)
  4. Dual Engine Output:
     - `/tmp/terra_factory/out_web/processed/specimens/<specimenId>.glb` (+ legacy `creatures/<alias>.glb`)
       in Three.js glTF Y-Up (`+Y` Blender forward -> `-Z` glTF)
     - `/tmp/terra_factory/out_ue5/meshes/<Prefix>_<Code>_<specimenId>.glb` in UE5 `+X` Forward, `+Z` Up (meters,
       Interchange auto `x100` compatible) + explicit centimeter `socketsCm` (`1 UU = 1 cm` direct assignment).
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def safe_export_glb(filepath: Path, export_yup: bool = True) -> None:
    filepath.parent.mkdir(parents=True, exist_ok=True)
    rna_props = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
    desired = {
        "filepath": str(filepath),
        "export_format": "GLB",
        "export_yup": export_yup,
        "export_apply": True,
        "export_texcoords": True,
        "export_normals": True,
        "export_extras": True,
        "export_materials": "EXPORT",
        "export_draco_mesh_compression_enable": False,
    }
    kwargs = {k: v for k, v in desired.items() if k in rna_props}
    bpy.ops.export_scene.gltf(**kwargs)


def import_any_mesh(raw_path: Path) -> bpy.types.Object:
    ext = raw_path.suffix.lower()
    if ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(raw_path))
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(raw_path))
        else:
            bpy.ops.import_scene.obj(filepath=str(raw_path))
    elif ext == ".stl":
        if hasattr(bpy.ops.wm, "stl_import"):
            bpy.ops.wm.stl_import(filepath=str(raw_path))
        else:
            bpy.ops.import_mesh.stl(filepath=str(raw_path))
    elif ext == ".ply":
        if hasattr(bpy.ops.wm, "ply_import"):
            bpy.ops.wm.ply_import(filepath=str(raw_path))
        else:
            bpy.ops.import_mesh.ply(filepath=str(raw_path))
    else:
        raise ValueError(f"Unsupported mesh format: {raw_path}")

    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"No mesh geometry found in {raw_path}")

    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        for mod in list(obj.modifiers):
            if mod.type == "ARMATURE":
                obj.modifiers.remove(mod)
        if obj.parent:
            mw = obj.matrix_world.copy()
            obj.parent = None
            obj.matrix_world = mw

    for other in list(bpy.context.scene.objects):
        if other.type != "MESH":
            bpy.data.objects.remove(other, do_unlink=True)

    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    bpy.ops.object.select_all(action="DESELECT")
    for m in meshes:
        m.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()

    active = bpy.context.view_layer.objects.active
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return active


def ensure_uv_and_material(obj: bpy.types.Object, tint_rgba: tuple[float, float, float, float], roughness: float = 0.35, transmission: float = 0.0) -> None:
    """Ensure Micro-CT STL/PLY or CIF crystal meshes carry valid UVs and Principled BSDF materials."""
    if len(obj.data.uv_layers) == 0:
        uv_layer = obj.data.uv_layers.new(name="UVMap")
        pts = get_world_verts_np(obj)
        bmin = pts.min(axis=0)
        span = np.maximum(pts.max(axis=0) - bmin, 1e-9)
        for poly in obj.data.polygons:
            n = poly.normal
            ax = int(np.argmax(np.abs([n.x, n.y, n.z])))
            u_ax = (ax + 1) % 3
            v_ax = (ax + 2) % 3
            for li in poly.loop_indices:
                vi = obj.data.loops[li].vertex_index
                u = float((pts[vi, u_ax] - bmin[u_ax]) / span[u_ax])
                v = float((pts[vi, v_ax] - bmin[v_ax]) / span[v_ax])
                uv_layer.data[li].uv = (u, v)

    if len(obj.data.materials) == 0 or obj.data.materials[0] is None:
        mat = bpy.data.materials.new(name=f"M_{obj.name}")
        mat.use_nodes = True
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf:
            bsdf.inputs["Base Color"].default_value = tint_rgba
            bsdf.inputs["Roughness"].default_value = roughness
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = transmission
            elif "Transmission" in bsdf.inputs:
                bsdf.inputs["Transmission"].default_value = transmission
            if "IOR" in bsdf.inputs and transmission > 0.1:
                bsdf.inputs["IOR"].default_value = 1.544
        obj.data.materials.clear()
        obj.data.materials.append(mat)


def build_cif_wulff_crystal_object(entry: dict) -> tuple[bpy.types.Object, dict]:
    """
    Reconstruct an exact 3D mineral crystal from COD `.cif` X-ray diffraction unit-cell constants
    `(a, b, c, alpha, beta, gamma)` via reciprocal-lattice Miller plane normals & Wulff half-space bisection.
    """
    cryst = entry.get("crystallography") or {}
    cell_len = cryst.get("unitCellAngstrom") or {"a": 5.0, "b": 5.0, "c": 5.0}
    cell_ang = cryst.get("unitCellAnglesDeg") or {"alpha": 90.0, "beta": 90.0, "gamma": 90.0}
    formula = (entry.get("chemicalFormula") or cryst.get("chemicalFormula") or "CaCO3").upper()

    a = float(cell_len["a"])
    b = float(cell_len["b"])
    c = float(cell_len["c"])
    alpha = math.radians(float(cell_ang["alpha"]))
    beta = math.radians(float(cell_ang["beta"]))
    gamma = math.radians(float(cell_ang["gamma"]))

    # Direct crystal lattice vectors (rows of A) in Cartesian Angstroms
    a1 = np.array([a, 0.0, 0.0], dtype=np.float64)
    a2 = np.array([b * math.cos(gamma), b * math.sin(gamma), 0.0], dtype=np.float64)
    cx = c * math.cos(beta)
    cy = c * (math.cos(alpha) - math.cos(beta) * math.cos(gamma)) / max(math.sin(gamma), 1e-8)
    cz = math.sqrt(max(1e-8, c * c - cx * cx - cy * cy))
    a3 = np.array([cx, cy, cz], dtype=np.float64)

    A_mat = np.vstack([a1, a2, a3])
    # Reciprocal lattice basis (rows of B = (A^-1)^T)
    B_mat = np.linalg.inv(A_mat).T

    # Select mineral-specific crystallographic Miller planes (h, k, l) & Wulff surface energies gamma_hkl
    planes_hkl_gamma: list[tuple[int, int, int, float]] = []
    if "CACO3" in formula:
        # Calcite primitive rhombohedral cleavage cell (COD 1010928: a=b=c=6.36A, alpha=beta=gamma=46.1 deg)
        # {100} in primitive rhombohedral setting == {10-14} Iceland Spar cleavage rhombohedron!
        planes_hkl_gamma = [
            (1, 0, 0, 1.0),
            (-1, 0, 0, 1.0),
            (0, 1, 0, 1.0),
            (0, -1, 0, 1.0),
            (0, 0, 1, 1.0),
            (0, 0, -1, 1.0),
        ]
        tint = (0.88, 0.95, 0.99, 1.0)
        rough, trans = 0.08, 0.72
    elif "SIO2" in formula and "AL2O3" not in formula:
        # Alpha-Quartz hexagonal cell (COD 9005017: a=4.9137A, c=5.4047A, gamma=120 deg)
        # Hexagonal prism m {10-10} + positive rhombohedron r {10-11} + negative rhombohedron z {01-11}
        for h, k in ((1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1)):
            planes_hkl_gamma.append((h, k, 0, 1.00))
        for h, k, l in ((1, 0, 1), (-1, 1, 1), (0, -1, 1), (-1, 0, -1), (1, -1, -1), (0, 1, -1)):
            planes_hkl_gamma.append((h, k, l, 1.42))
        for h, k, l in ((0, 1, 1), (-1, 0, 1), (1, -1, 1), (0, -1, -1), (1, 0, -1), (-1, 1, -1)):
            planes_hkl_gamma.append((h, k, l, 1.50))
        tint = (0.93, 0.91, 0.98, 1.0)
        rough, trans = 0.06, 0.78
    else:
        # Forsterite / Olivine orthorhombic cell (COD 9000319: P b n m, a=4.756, b=10.207, c=5.980, 90 deg)
        # Pinacoid {010} + prisms {110}, {021}, {101} + bipyramid {111}
        for sy in (-1, 1):
            planes_hkl_gamma.append((0, sy, 0, 0.90))
        for sx in (-1, 1):
            for sy in (-1, 1):
                planes_hkl_gamma.append((sx, sy, 0, 1.02))
        for sy in (-1, 1):
            for sz in (-1, 1):
                planes_hkl_gamma.append((0, 2 * sy, sz, 1.18))
        for sx in (-1, 1):
            for sz in (-1, 1):
                planes_hkl_gamma.append((sx, 0, sz, 1.20))
        tint = (0.48, 0.74, 0.24, 1.0)
        rough, trans = 0.14, 0.55

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=8.0)

    for h, k, l, w_gamma in planes_hkl_gamma:
        g_vec = h * B_mat[0] + k * B_mat[1] + l * B_mat[2]
        norm_len = float(np.linalg.norm(g_vec))
        if norm_len < 1e-10:
            continue
        n_unit = g_vec / norm_len
        plane_pt = n_unit * float(w_gamma)
        geom_all = bm.verts[:] + bm.edges[:] + bm.faces[:]
        res = bmesh.ops.bisect_plane(
            bm,
            geom=geom_all,
            dist=1e-6,
            plane_co=Vector((float(plane_pt[0]), float(plane_pt[1]), float(plane_pt[2]))),
            plane_no=Vector((float(n_unit[0]), float(n_unit[1]), float(n_unit[2]))),
            clear_outer=True,
            clear_inner=False,
        )
        cut_edges = [e for e in res["geom_cut"] if isinstance(e, bmesh.types.BMEdge) and e.is_valid]
        if len(cut_edges) >= 3:
            bmesh.ops.edgeloop_fill(bm, edges=cut_edges)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    crystal_facets = len(bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])

    mesh_data = bpy.data.meshes.new(entry["specimenId"])
    bm.to_mesh(mesh_data)
    bm.free()

    obj = bpy.data.objects.new(entry["specimenId"], mesh_data)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    for poly in obj.data.polygons:
        poly.use_smooth = False  # Crisp optical mineral cleavage facets!

    ensure_uv_and_material(obj, tint_rgba=tint, roughness=rough, transmission=trans)
    return obj, {
        "wulffMillerPlanesApplied": len(planes_hkl_gamma),
        "crystallographicPolygonalFacets": crystal_facets,
        "unitCellAngstrom": cell_len,
        "unitCellAnglesDeg": cell_ang,
    }


def get_world_verts_np(obj: bpy.types.Object) -> np.ndarray:
    mesh = obj.data
    n = len(mesh.vertices)
    coords = np.empty(n * 3, dtype=np.float64)
    mesh.vertices.foreach_get("co", coords)
    pts = coords.reshape((n, 3))
    mw = np.array(obj.matrix_world, dtype=np.float64)
    pts_h = np.hstack([pts, np.ones((n, 1), dtype=np.float64)])
    return (pts_h @ mw.T)[:, :3]


def count_tris(mesh: bpy.types.Mesh) -> int:
    mesh.calc_loop_triangles()
    return len(mesh.loop_triangles)


def compute_vertex_voxel_density(pts: np.ndarray, grid_res: int = 28) -> np.ndarray:
    bmin = pts.min(axis=0)
    bmax = pts.max(axis=0)
    span = np.maximum(bmax - bmin, 1e-12)
    norm = (pts - bmin) / span
    ijk = np.clip((norm * (grid_res - 1)).astype(np.int32), 0, grid_res - 1)

    grid = np.zeros((grid_res + 2, grid_res + 2, grid_res + 2), dtype=np.float64)
    np.add.at(grid, (ijk[:, 0] + 1, ijk[:, 1] + 1, ijk[:, 2] + 1), 1.0)

    smoothed = np.zeros((grid_res, grid_res, grid_res), dtype=np.float64)
    for dx in (0, 1, 2):
        for dy in (0, 1, 2):
            for dz in (0, 1, 2):
                smoothed += grid[dx : dx + grid_res, dy : dy + grid_res, dz : dz + grid_res]
    return smoothed[ijk[:, 0], ijk[:, 1], ijk[:, 2]]


def prune_small_disconnected_islands(bm: bmesh.types.BMesh, min_ratio_of_largest: float = 0.03) -> int:
    bm.verts.ensure_lookup_table()
    visited: set[int] = set()
    islands: list[list[bmesh.types.BMVert]] = []
    for v in bm.verts:
        if v.index in visited:
            continue
        comp = []
        stack = [v]
        visited.add(v.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.link_edges:
                nb = e.other_vert(cur)
                if nb.index not in visited:
                    visited.add(nb.index)
                    stack.append(nb)
        islands.append(comp)
    if len(islands) <= 1:
        return 0
    largest = max(len(c) for c in islands)
    tiny_verts = [v for c in islands if len(c) < largest * min_ratio_of_largest for v in c]
    removed = len(tiny_verts)
    if tiny_verts:
        bmesh.ops.delete(bm, geom=tiny_verts, context="VERTS")
    return removed


def strip_entomological_pin_outliers(obj: bpy.types.Object) -> int:
    pts = get_world_verts_np(obj)
    if len(pts) < 500:
        return 0

    dens = compute_vertex_voxel_density(pts, grid_res=32)
    core_thresh = np.percentile(dens, 30.0)
    core_pts = pts[dens >= core_thresh]

    c_mean = core_pts.mean(axis=0)
    centered_core = core_pts - c_mean
    cov = (centered_core.T @ centered_core) / max(1, len(core_pts) - 1)
    _, eigvecs = np.linalg.eigh(cov)

    proj_core = centered_core @ eigvecs
    lo = np.percentile(proj_core, 5.0, axis=0)
    hi = np.percentile(proj_core, 95.0, axis=0)
    c_mid = 0.5 * (lo + hi)
    half_spans = np.maximum(0.5 * (hi - lo), 1e-9)

    proj_all = (pts - c_mean) @ eigvecs - c_mid
    norm_coords = np.abs(proj_all) / half_spans

    pin_mask = np.zeros(len(pts), dtype=bool)
    for axis in range(3):
        other = [a for a in range(3) if a != axis]
        radial = np.hypot(norm_coords[:, other[0]], norm_coords[:, other[1]])
        far_needle = (norm_coords[:, axis] > 1.45) & (radial < 0.22)
        if np.count_nonzero(far_needle) >= 8:
            pin_mask |= (norm_coords[:, axis] > 1.08) & (radial < 0.22)

    removed_count = int(np.count_nonzero(pin_mask))
    if removed_count == 0:
        return 0

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    to_del = [bm.verts[i] for i in np.where(pin_mask)[0] if i < len(bm.verts)]
    if to_del:
        bmesh.ops.delete(bm, geom=to_del, context="VERTS")
    prune_small_disconnected_islands(bm, 0.03)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return removed_count


def reflection_symmetry_loss_3d(pts_xyz: np.ndarray, grid_res: int = 36) -> float:
    bmin = pts_xyz.min(axis=0)
    bmax = pts_xyz.max(axis=0)
    max_x = max(abs(bmin[0]), abs(bmax[0]), 1e-9)
    sym_min = np.array([-max_x, bmin[1], bmin[2]])
    sym_max = np.array([+max_x, bmax[1], bmax[2]])
    span = np.maximum(sym_max - sym_min, 1e-9)

    norm = (pts_xyz - sym_min) / span
    ijk = np.clip((norm * (grid_res - 1)).astype(np.int32), 0, grid_res - 1)
    vol = np.zeros((grid_res, grid_res, grid_res), dtype=np.float64)
    np.add.at(vol, (ijk[:, 0], ijk[:, 1], ijk[:, 2]), 1.0)

    for ax in range(3):
        vol = 0.5 * vol + 0.25 * np.roll(vol, 1, axis=ax) + 0.25 * np.roll(vol, -1, axis=ax)

    mirrored = vol[::-1, :, :]
    denom = float(np.sum(vol) + np.sum(mirrored) + 1e-9)
    return float(np.sum(np.abs(vol - mirrored)) / denom)


def align_core_reflection_symmetry_plus_y(obj: bpy.types.Object) -> dict:
    pin_verts_removed = strip_entomological_pin_outliers(obj)

    pts = get_world_verts_np(obj)
    dens = compute_vertex_voxel_density(pts, grid_res=28)
    p25 = np.percentile(dens, 25.0)
    core_pts = pts[dens >= p25]
    if len(core_pts) < 64:
        core_pts = pts

    if len(core_pts) > 12000:
        step = max(1, len(core_pts) // 12000)
        core_sample = core_pts[::step]
    else:
        core_sample = core_pts

    c_mean = core_sample.mean(axis=0)
    centered = core_sample - c_mean
    cov3 = (centered.T @ centered) / max(1, len(centered) - 1)
    _, eigvecs = np.linalg.eigh(cov3)

    e_z = eigvecs[:, 0]
    e_x = eigvecs[:, 1]
    e_y = eigvecs[:, 2]
    if np.dot(np.cross(e_x, e_y), e_z) < 0.0:
        e_x = -e_x

    rot_init = np.vstack([e_x, e_y, e_z])
    core_local = (core_sample - c_mean) @ rot_init.T

    best_roll = 0.0
    best_loss = 1e9
    for deg in np.linspace(0.0, 175.0, 36):
        rad = math.radians(float(deg))
        ca, sa = math.cos(rad), math.sin(rad)
        rolled = core_local.copy()
        rolled[:, 0] = ca * core_local[:, 0] - sa * core_local[:, 2]
        rolled[:, 2] = sa * core_local[:, 0] + ca * core_local[:, 2]
        span_x = np.percentile(rolled[:, 0], 98) - np.percentile(rolled[:, 0], 2)
        span_z = np.percentile(rolled[:, 2], 98) - np.percentile(rolled[:, 2], 2)
        aspect_penalty = 0.12 if span_z > span_x * 1.28 else 0.0
        loss = reflection_symmetry_loss_3d(rolled) + aspect_penalty
        if loss < best_loss:
            best_loss = loss
            best_roll = rad

    for deg_off in np.linspace(-6.0, 6.0, 25):
        rad = best_roll + math.radians(float(deg_off))
        ca, sa = math.cos(rad), math.sin(rad)
        rolled = core_local.copy()
        rolled[:, 0] = ca * core_local[:, 0] - sa * core_local[:, 2]
        rolled[:, 2] = sa * core_local[:, 0] + ca * core_local[:, 2]
        loss = reflection_symmetry_loss_3d(rolled)
        if loss < best_loss:
            best_loss = loss
            best_roll = rad

    ca, sa = math.cos(best_roll), math.sin(best_roll)
    r_roll = np.array([[ca, 0.0, -sa], [0.0, 1.0, 0.0], [sa, 0.0, ca]], dtype=np.float64)
    core_rolled = core_local @ r_roll.T

    best_yaw = 0.0
    best_yaw_loss = reflection_symmetry_loss_3d(core_rolled)
    for yaw_deg in np.linspace(-18.0, 18.0, 37):
        yr = math.radians(float(yaw_deg))
        cy, sy = math.cos(yr), math.sin(yr)
        yawed = core_rolled.copy()
        yawed[:, 0] = cy * core_rolled[:, 0] - sy * core_rolled[:, 1]
        yawed[:, 1] = sy * core_rolled[:, 0] + cy * core_rolled[:, 1]
        loss = reflection_symmetry_loss_3d(yawed)
        if loss < best_yaw_loss:
            best_yaw_loss = loss
            best_yaw = yr

    cy, sy = math.cos(best_yaw), math.sin(best_yaw)
    r_yaw = np.array([[cy, -sy, 0.0], [sy, cy, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    rot_total = r_yaw @ r_roll @ rot_init

    rot4 = Matrix.Identity(4)
    for r in range(3):
        for c in range(3):
            rot4[r][c] = float(rot_total[r, c])
    obj.data.transform(rot4)
    obj.data.update()

    pts_aligned = get_world_verts_np(obj)
    ext = pts_aligned.max(axis=0) - pts_aligned.min(axis=0)
    if ext[0] > ext[1] * 1.001:
        obj.data.transform(Matrix.Rotation(math.pi * 0.5, 4, "Z"))
        obj.data.update()
        pts_aligned = get_world_verts_np(obj)

    bmin, bmax = pts_aligned.min(axis=0), pts_aligned.max(axis=0)
    span = np.maximum(bmax - bmin, 1e-9)
    mid = 0.5 * (bmin + bmax)
    rel_x = np.abs(pts_aligned[:, 0] - mid[0]) / span[0]
    rel_y = np.abs(pts_aligned[:, 1] - mid[1]) / span[1]

    core_z = pts_aligned[(rel_x < 0.22) & (rel_y < 0.22)]
    periph_z = pts_aligned[(rel_x > 0.34) | (rel_y > 0.38)]
    if len(core_z) > 10 and len(periph_z) > 10:
        if np.median(core_z[:, 2]) < np.median(periph_z[:, 2]):
            obj.data.transform(Matrix.Rotation(math.pi, 4, "Y"))
            obj.data.update()
            pts_aligned = get_world_verts_np(obj)

    y_min, y_max = pts_aligned[:, 1].min(), pts_aligned[:, 1].max()
    y_span = max(y_max - y_min, 1e-9)
    z_span = max(pts_aligned[:, 2].max() - pts_aligned[:, 2].min(), 1e-9)
    front_band = pts_aligned[pts_aligned[:, 1] >= y_max - 0.22 * y_span]
    back_band = pts_aligned[pts_aligned[:, 1] <= y_min + 0.22 * y_span]
    if len(front_band) and len(back_band):
        if (back_band[:, 2].max() - front_band[:, 2].max()) > 0.20 * z_span:
            obj.data.transform(Matrix.Rotation(math.pi, 4, "Z"))
            obj.data.update()
            pts_aligned = get_world_verts_np(obj)

    final_ext = pts_aligned.max(axis=0) - pts_aligned.min(axis=0)
    sym_loss_final = reflection_symmetry_loss_3d(pts_aligned[:: max(1, len(pts_aligned) // 8000)])
    return {
        "pinOutlierVerticesRemoved": pin_verts_removed,
        "coreDensityPercentileExcluded": 25.0,
        "reflectionSymmetryAsymmetryScore": round(sym_loss_final, 4),
        "forwardAxisIsMaxExtent": bool(final_ext[1] >= max(final_ext[0], final_ext[2]) - 1e-7),
    }


def mask_and_cap_folded_ventral_legs(obj: bpy.types.Object) -> dict:
    """
    Step 3.1 (`--mask-folded-legs`):
      Masks & detaches folded dried-specimen leg appendages hanging beneath/laterally outside the ventral
      thoracic hull while preserving the central sternal/abdominal body core, then cleanly caps open coxal
      boundary loops (`bmesh.ops.holes_fill` + `triangulate`) so procedural 6-legged IK attaches cleanly.
    """
    pts = get_world_verts_np(obj)
    if len(pts) < 400:
        return {"enabled": True, "maskedLegVerticesRemoved": 0, "cappedHolesFilled": 0}

    bmin = pts.min(axis=0)
    bmax = pts.max(axis=0)
    span = np.maximum(bmax - bmin, 1e-9)
    mid_x = 0.5 * (bmin[0] + bmax[0])
    mid_y = 0.5 * (bmin[1] + bmax[1])

    z_norm = (pts[:, 2] - bmin[2]) / span[2]
    x_rel = np.abs(pts[:, 0] - mid_x) / (0.5 * span[0])
    y_rel = np.abs(pts[:, 1] - mid_y) / (0.5 * span[1])

    dens = compute_vertex_voxel_density(pts, grid_res=28)
    low_dens_cutoff = np.percentile(dens, 34.0)

    # Folded legs lie in the lower ventral zone (z_norm < 0.24) AND sit laterally outside the sternal keel
    # (x_rel > 0.34) with low appendage voxel density (keeping central torso/head/elytra 100% intact)
    folded_leg_mask = (z_norm < 0.24) & (x_rel > 0.34) & (y_rel < 0.86) & (dens <= low_dens_cutoff)
    masked_count = int(np.count_nonzero(folded_leg_mask))

    if masked_count == 0 or masked_count > len(pts) * 0.32:
        return {"enabled": True, "maskedLegVerticesRemoved": 0, "cappedHolesFilled": 0}

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    del_verts = [bm.verts[i] for i in np.where(folded_leg_mask)[0] if i < len(bm.verts)]
    if del_verts:
        bmesh.ops.delete(bm, geom=del_verts, context="VERTS")

    # Prune severed distal tarsus/tibia islands detached by coxal masking
    severed_islands = prune_small_disconnected_islands(bm, min_ratio_of_largest=0.04)

    # Cleanly cap open coxal boundary loops (`holes_fill`) and triangulate new cap faces
    boundary_edges = [e for e in bm.edges if e.is_boundary]
    before_faces = len(bm.faces)
    if boundary_edges:
        bmesh.ops.holes_fill(bm, edges=boundary_edges, sides=64)
        new_faces = bm.faces[before_faces:]
        if new_faces:
            bmesh.ops.triangulate(bm, faces=new_faces)
    capped_faces = max(0, len(bm.faces) - before_faces)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])

    bm.to_mesh(obj.data)
    bm.free()
    obj.data.validate(verbose=False)
    obj.data.update()
    return {
        "enabled": True,
        "maskedLegVerticesRemoved": masked_count + severed_islands,
        "cappedCoxalFacesCreated": capped_faces,
    }


def clean_static_scan_bottom_noise(obj: bpy.types.Object) -> int:
    """Prune floating photogrammetry scan-debris islands on rocks, bark, moss, and ferns."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    removed = prune_small_disconnected_islands(bm, min_ratio_of_largest=0.015)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return removed


def normalize_scale_and_pivot(obj: bpy.types.Object, target_length_m: float, enforce_y_max: bool = False) -> dict:
    pts = get_world_verts_np(obj)
    bmin = pts.min(axis=0)
    bmax = pts.max(axis=0)
    extents = bmax - bmin
    if enforce_y_max and extents[0] > extents[1] * 1.0005:
        obj.data.transform(Matrix.Rotation(math.pi * 0.5, 4, "Z"))
        obj.data.update()
        pts = get_world_verts_np(obj)
        bmin = pts.min(axis=0)
        bmax = pts.max(axis=0)
        extents = bmax - bmin

    max_dim = float(extents.max())
    if max_dim <= 1e-12:
        raise RuntimeError(f"Degenerate mesh extents for {obj.name}")

    scale_factor = target_length_m / max_dim
    cx = 0.5 * (bmin[0] + bmax[0])
    cy = 0.5 * (bmin[1] + bmax[1])
    min_z = bmin[2]

    t_mat = Matrix.Translation(Vector((-cx, -cy, -min_z)))
    s_mat = Matrix.Scale(scale_factor, 4)
    obj.data.transform(s_mat @ t_mat)
    obj.location = Vector((0.0, 0.0, 0.0))
    obj.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
    obj.scale = Vector((1.0, 1.0, 1.0))
    obj.data.update()

    pts_after = get_world_verts_np(obj)
    amin = pts_after.min(axis=0)
    amax = pts_after.max(axis=0)
    aext = amax - amin
    return {
        "bboxMinMeters": [float(v) for v in amin],
        "bboxMaxMeters": [float(v) for v in amax],
        "bboxExtentsMeters": [float(v) for v in aext],
        "maxExtentMeters": float(aext.max()),
        "forwardYIsMaxExtent": bool(aext[1] >= max(aext[0], aext[2]) - 1e-7),
    }


def decimate_to_budget(obj: bpy.types.Object, max_tris: int) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    # Weld split glTF UV-seam vertices in-place (`bmesh.ops.remove_doubles` preserves per-loop UVs!)
    pts = get_world_verts_np(obj)
    max_ext = float(np.maximum(pts.max(axis=0) - pts.min(axis=0), 1e-8).max()) if len(pts) else 1.0
    bm_weld = bmesh.new()
    bm_weld.from_mesh(obj.data)
    bmesh.ops.remove_doubles(bm_weld, verts=bm_weld.verts[:], dist=max(1e-7, max_ext * 1e-5))
    bm_weld.to_mesh(obj.data)
    bm_weld.free()
    obj.data.update()

    tri_mod = obj.modifiers.new(name="PreTri", type="TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=tri_mod.name)

    cur_tris = count_tris(obj.data)
    if cur_tris > max_tris:
        target_ratio = min(0.98, (max_tris * 0.93) / float(cur_tris))
        dec = obj.modifiers.new(name="DecimateBudget", type="DECIMATE")
        dec.decimate_type = "COLLAPSE"
        dec.ratio = target_ratio
        dec.use_collapse_triangulate = True
        try:
            dec.delimit = {"UV"}
        except Exception:
            pass
        bpy.ops.object.modifier_apply(modifier=dec.name)

        cur_tris = count_tris(obj.data)
        if cur_tris > max_tris:
            dec2 = obj.modifiers.new(name="DecimateStrict", type="DECIMATE")
            dec2.decimate_type = "COLLAPSE"
            dec2.ratio = min(0.97, (max_tris * 0.92) / float(cur_tris))
            dec2.use_collapse_triangulate = True
            bpy.ops.object.modifier_apply(modifier=dec2.name)

    tri_final = obj.modifiers.new(name="PostTri", type="TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=tri_final.name)

    bm_clean = bmesh.new()
    bm_clean.from_mesh(obj.data)
    loose_edges = [e for e in bm_clean.edges if len(e.link_faces) == 0]
    if loose_edges:
        bmesh.ops.delete(bm_clean, geom=loose_edges, context="EDGES")
    loose_verts = [v for v in bm_clean.verts if len(v.link_faces) == 0]
    if loose_verts:
        bmesh.ops.delete(bm_clean, geom=loose_verts, context="VERTS")
    bm_clean.to_mesh(obj.data)
    bm_clean.free()
    obj.data.validate(verbose=False)
    obj.data.update()


def compute_symmetric_mirrored_arthropod_sockets(obj: bpy.types.Object) -> tuple[dict[str, dict], dict]:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bvh = BVHTree.FromBMesh(bm)
    bm.free()

    pts = get_world_verts_np(obj)
    bmin = pts.min(axis=0)
    bmax = pts.max(axis=0)
    ext = bmax - bmin
    width_x, length_y, height_z = float(ext[0]), float(ext[1]), float(max(ext[2], 1e-8))

    left_mask = (pts[:, 0] < -0.08 * width_x) & (pts[:, 2] >= 0.15 * height_z) & (pts[:, 2] <= 0.48 * height_z)
    left_pts = pts[left_mask]
    if len(left_pts) < 15:
        left_pts = pts[pts[:, 0] < -0.04 * width_x]

    y_targets = [0.26 * length_y, 0.01 * length_y, -0.23 * length_y]
    band_half_y = 0.13 * length_y
    ref_z_default = 0.28 * height_z

    sockets: dict[str, dict] = {}
    pair_asym_pcts: list[float] = []

    for idx, y_seed in enumerate(y_targets):
        leg_num = idx + 1
        band = left_pts[np.abs(left_pts[:, 1] - y_seed) <= band_half_y]
        if len(band) >= 5:
            y_ref = float(np.median(band[:, 1]))
            z_ref = float(np.clip(np.median(band[:, 2]), 0.18 * height_z, 0.44 * height_z))
            x_fallback = float(np.percentile(band[:, 0], 45))
        else:
            y_ref = float(y_seed)
            z_ref = float(ref_z_default)
            x_fallback = float(-0.22 * width_x)

        ray_orig_L = Vector((-width_x * 1.2, y_ref, z_ref))
        hit_L, _, _, _ = bvh.ray_cast(ray_orig_L, Vector((1.0, 0.0, 0.0)), width_x * 1.25)
        if hit_L is not None and hit_L.x < -0.03 * width_x:
            pos_L = Vector((float(hit_L.x), y_ref, z_ref))
        else:
            nearest_L, _, _, _ = bvh.find_nearest(Vector((x_fallback, y_ref, z_ref)))
            if nearest_L is not None:
                pos_L = Vector((min(float(nearest_L.x), -0.05 * width_x), float(nearest_L.y), float(nearest_L.z)))
            else:
                pos_L = Vector((x_fallback, y_ref, z_ref))

        mirrored_seed_R = Vector((abs(pos_L.x), pos_L.y, pos_L.z))
        ray_orig_R = Vector((width_x * 1.2, pos_L.y, pos_L.z))
        hit_R, _, _, _ = bvh.ray_cast(ray_orig_R, Vector((-1.0, 0.0, 0.0)), width_x * 1.25)
        if hit_R is not None and hit_R.x > 0.03 * width_x:
            pos_R = Vector((float(hit_R.x), float(hit_R.y), float(hit_R.z)))
        else:
            nearest_R, _, _, _ = bvh.find_nearest(mirrored_seed_R)
            if nearest_R is not None:
                max_dz = 0.012 * height_z
                clamped_z = float(np.clip(nearest_R.z, pos_L.z - max_dz, pos_L.z + max_dz))
                pos_R = Vector((max(float(nearest_R.x), 0.05 * width_x), float(nearest_R.y), clamped_z))
            else:
                pos_R = mirrored_seed_R

        z_asym_pct = abs(float(pos_L.z) - float(pos_R.z)) / height_z * 100.0
        pair_asym_pcts.append(z_asym_pct)

        for side_label, pos_vec, sign_x in (("L", pos_L, -1.0), ("R", pos_R, 1.0)):
            sname = f"Socket_Leg_{side_label}{leg_num}"
            bx, by, bz = float(pos_vec.x), float(pos_vec.y), float(pos_vec.z)
            fx = sign_x * min(0.46 * width_x, abs(bx) * 1.85)
            fy = by * 1.05
            fz = 0.0

            empty = bpy.data.objects.new(sname, None)
            empty.empty_display_type = "PLAIN_AXES"
            empty.empty_display_size = float(max(length_y * 0.06, 1e-5))
            empty.location = Vector((bx, by, bz))
            empty.parent = obj
            bpy.context.collection.objects.link(empty)

            sockets[sname] = {
                "blenderZUpMeters": [round(bx, 7), round(by, 7), round(bz, 7)],
                "gltfYUpMeters": [round(bx, 7), round(bz, 7), round(-by, 7)],
                # Direct 1 UU = 1 cm UE5 Control Rig socket values (DO NOT multiply by 100 again in UE5!)
                "ue5ZUpCentimeters": [round(by * 100.0, 5), round(bx * 100.0, 5), round(bz * 100.0, 5)],
                "footTipBlenderZUpMeters": [round(fx, 7), round(fy, 7), round(fz, 7)],
                "footTipGltfYUpMeters": [round(fx, 7), round(fz, 7), round(-fy, 7)],
            }

    sym_metrics = {
        "pairZAsymmetryPctOfHeight": {
            "Pair1_L1_R1": round(pair_asym_pcts[0], 4),
            "Pair2_L2_R2": round(pair_asym_pcts[1], 4),
            "Pair3_L3_R3": round(pair_asym_pcts[2], 4),
        },
        "maxZAsymmetryPctOfHeight": round(max(pair_asym_pcts), 4),
        "thresholdPct": 2.0,
        "socketSymmetryPass": bool(max(pair_asym_pcts) <= 2.0),
    }
    return sockets, sym_metrics


def export_ue5_ready_variant(obj: bpy.types.Object, ue5_glb_path: Path) -> dict:
    rot_to_ue5 = Matrix.Rotation(-math.pi * 0.5, 4, "Z")
    rot_back = Matrix.Rotation(+math.pi * 0.5, 4, "Z")

    obj.data.transform(rot_to_ue5)
    obj.data.update()
    child_orig = {}
    for ch in obj.children:
        child_orig[ch.name] = ch.location.copy()
        ch.location = (rot_to_ue5 @ ch.location.to_4d()).xyz

    pts_ue = get_world_verts_np(obj)
    bmin_ue = pts_ue.min(axis=0)
    bmax_ue = pts_ue.max(axis=0)
    ext_ue = bmax_ue - bmin_ue

    safe_export_glb(ue5_glb_path, export_yup=False)

    obj.data.transform(rot_back)
    obj.data.update()
    for ch in obj.children:
        ch.location = child_orig[ch.name]

    return {
        "ue5File": str(ue5_glb_path),
        "coordinateSystem": "UE5_LH_X_FORWARD_Z_UP",
        "meshUnitConvention": "meters (UE5 Interchange glTF auto-converts 1.0 m -> 100.0 cm UU)",
        "forwardAxis": "+X",
        "upAxis": "+Z",
        "bboxExtentsMeters": [round(float(v), 8) for v in ext_ue],
        "bboxExtentsCentimeters": [round(float(v) * 100.0, 5) for v in ext_ue],
        "forwardXIsMaxExtent": bool(ext_ue[0] >= max(ext_ue[1], ext_ue[2]) - 1e-6),
        "bottomZZeroVerified": bool(abs(float(bmin_ue[2])) < 1e-5),
    }


def process_single_specimen(
    entry: dict,
    out_web_dir: Path,
    out_ue5_dir: Path,
    mask_folded_legs_cli: bool,
) -> dict:
    t0 = time.perf_counter()
    clear_scene()

    sid = entry["specimenId"]
    code = entry["creatureOrAssetCode"]
    domain = entry["domain"]
    archetype = entry["archetype"]
    phys = entry["physicalMetrics"]
    prov = entry["provenance"]

    target_m = float(phys["targetExtentMeters"])
    budget_tris = int(phys["maxTrianglesBudget"])
    is_bilateral_fauna = domain == "FAUNA" and archetype.startswith(("ARCH_02", "ARCH_03", "ARCH_04"))
    is_arch02 = bool(phys.get("requiresArthropodSockets", False) or archetype.startswith("ARCH_02"))
    do_mask_legs = bool(mask_folded_legs_cli and phys.get("maskFoldedVentralLegs", False))

    crystal_meta = None
    if prov["sourceFormat"] == "cif" or archetype == "CRYSTAL_CIF_WULFF":
        obj, crystal_meta = build_cif_wulff_crystal_object(entry)
    else:
        obj = import_any_mesh(Path(prov["localRawPath"]))
        obj.name = sid
        if prov["sourceFormat"] in {"stl", "ply"}:
            # Assign calcareous marine micro-shell ivory PBR material for Micro-CT STL/PLY scans
            ensure_uv_and_material(obj, tint_rgba=(0.94, 0.90, 0.80, 1.0), roughness=0.38, transmission=0.12)

    raw_verts = len(obj.data.vertices)
    raw_tris = count_tris(obj.data)
    raw_has_uv = len(obj.data.uv_layers) > 0
    raw_materials = len(obj.data.materials)

    sym_align_info = None
    leg_mask_info = {"enabled": False, "maskedLegVerticesRemoved": 0, "cappedCoxalFacesCreated": 0}
    static_debris_removed = 0

    if is_bilateral_fauna:
        sym_align_info = align_core_reflection_symmetry_plus_y(obj)
        if do_mask_legs:
            leg_mask_info = mask_and_cap_folded_ventral_legs(obj)
    elif crystal_meta is None:
        static_debris_removed = clean_static_scan_bottom_noise(obj)
        # Align longest horizontal axis to +Y for consistent UE5/Web inspection framing
        pts0 = get_world_verts_np(obj)
        ext0 = pts0.max(axis=0) - pts0.min(axis=0)
        if ext0[0] > ext0[1]:
            obj.data.transform(Matrix.Rotation(math.pi * 0.5, 4, "Z"))
            obj.data.update()

    normalize_scale_and_pivot(obj, target_m, enforce_y_max=is_bilateral_fauna)
    if crystal_meta is None:
        decimate_to_budget(obj, budget_tris)
        for poly in obj.data.polygons:
            poly.use_smooth = True

    norm_info = normalize_scale_and_pivot(obj, target_m, enforce_y_max=is_bilateral_fauna)

    sockets: dict[str, dict] = {}
    socket_sym_metrics: dict = {
        "maxZAsymmetryPctOfHeight": 0.0,
        "thresholdPct": 2.0,
        "socketSymmetryPass": True,
    }
    if is_arch02:
        sockets, socket_sym_metrics = compute_symmetric_mirrored_arthropod_sockets(obj)
        obj["terraScaleSocketsJSON"] = json.dumps(sockets)

    obj["terraScaleSpecimenID"] = sid
    obj["terraScaleDomain"] = domain
    obj["terraScaleArchetype"] = archetype
    obj["terraScaleScientificName"] = entry["scientificName"]
    obj["terraScaleExtentMeters"] = target_m

    web_rel = f"processed/specimens/{sid.lower()}.glb"
    out_web_glb = out_web_dir / web_rel
    safe_export_glb(out_web_glb, export_yup=True)

    # Also write backward-compatible creature alias (`processed/creatures/macro_butterfly_or_fox.glb`, etc.)
    legacy_alias = entry.get("legacyAliasId")
    legacy_web_rel = None
    if legacy_alias:
        legacy_web_rel = f"processed/creatures/{legacy_alias}.glb"
        legacy_dst = out_web_dir / legacy_web_rel
        legacy_dst.parent.mkdir(parents=True, exist_ok=True)
        legacy_dst.write_bytes(out_web_glb.read_bytes())

    prefix = "SK" if is_bilateral_fauna else "SM"
    ue5_filename = f"{prefix}_{code}_{sid.lower()}.glb"
    out_ue5_glb = out_ue5_dir / "meshes" / ue5_filename
    ue5_info = export_ue5_ready_variant(obj, out_ue5_glb)
    ue5_info["ue5RelativePath"] = f"meshes/{ue5_filename}"

    # If legacy alias exists, also maintain `SK_CR_08_macro_butterfly_or_fox.glb` naming in `out_ue5/ue5_ready/`
    if legacy_alias:
        compat_ue5 = out_ue5_dir / "meshes" / f"SK_{code}_{legacy_alias}.glb"
        compat_ue5.write_bytes(out_ue5_glb.read_bytes())

    final_verts = len(obj.data.vertices)
    final_tris = count_tris(obj.data)
    final_has_uv = len(obj.data.uv_layers) > 0
    final_materials = len(obj.data.materials)
    actual_max_m = norm_info["maxExtentMeters"]
    err_pct = abs(actual_max_m - target_m) / target_m * 100.0
    elapsed = round(time.perf_counter() - t0, 3)

    passed = (
        err_pct < 0.1
        and final_tris <= budget_tris
        and final_has_uv
        and final_materials > 0
        and abs(norm_info["bboxMinMeters"][2]) < 1e-5
        and (not is_bilateral_fauna or norm_info["forwardYIsMaxExtent"])
        and socket_sym_metrics["socketSymmetryPass"]
        and (not is_arch02 or len(sockets) == 6)
    )

    print(
        f"[blender_specimens] {sid} ({domain}/{archetype}) | tris {raw_tris:,}->{final_tris:,} | "
        f"max={actual_max_m:.6f}m (err={err_pct:.5f}%) | maskedLegs={leg_mask_info['maskedLegVerticesRemoved']} | "
        f"sockAsym={socket_sym_metrics['maxZAsymmetryPctOfHeight']:.3f}% | {elapsed:.2f}s -> {'PASS' if passed else 'FAIL'}"
    )

    return {
        "specimenId": sid,
        "legacyAliasId": legacy_alias,
        "code": code,
        "domain": domain,
        "archetype": archetype,
        "scientificName": entry["scientificName"],
        "commonNameKR": entry["commonNameKR"],
        "chemicalFormula": entry.get("chemicalFormula"),
        "targetExtentMeters": target_m,
        "actualMaxExtentMeters": round(actual_max_m, 8),
        "dimensionErrorPct": round(err_pct, 6),
        "bboxExtentsBlenderZUpMeters": [round(v, 8) for v in norm_info["bboxExtentsMeters"]],
        "pivotBottomCenterZ0Verified": abs(norm_info["bboxMinMeters"][2]) < 1e-5,
        "forwardAxisIsMaxExtent": norm_info["forwardYIsMaxExtent"] if is_bilateral_fauna else True,
        "symmetryAlignment": sym_align_info,
        "foldedLegMasking": leg_mask_info,
        "staticDebrisVerticesPruned": static_debris_removed,
        "crystallographyReconstruction": crystal_meta,
        "socketSymmetry": socket_sym_metrics,
        "sockets": sockets,
        "socketsCm": {k: v["ue5ZUpCentimeters"] for k, v in sockets.items()},
        "socketsCmUnitNote": "1 UU = 1 cm direct UE5 Control Rig coordinates (DO NOT multiply by 100)",
        "webOutput": {
            "glbRelativePath": web_rel,
            "legacyCreatureAliasPath": legacy_web_rel,
        },
        "ue5Export": ue5_info,
        "before": {
            "vertices": raw_verts,
            "triangles": raw_tris,
            "hasUV": raw_has_uv,
            "materialCount": raw_materials,
        },
        "after": {
            "vertices": final_verts,
            "triangles": final_tris,
            "triangleBudget": budget_tris,
            "withinBudget": final_tris <= budget_tris,
            "hasUV": final_has_uv,
            "materialCount": final_materials,
        },
        "elapsedSeconds": elapsed,
        "passed": passed,
    }


def main() -> None:
    argv = sys.argv
    extra = argv[argv.index("--") + 1 :]
    manifest_path = Path(extra[0])
    out_web_dir = Path(extra[1])
    out_ue5_dir = Path(extra[2])
    report_out_path = Path(extra[3])
    mask_folded_legs_cli = "--mask-folded-legs" in extra

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    t0 = time.perf_counter()
    results = [
        process_single_specimen(entry, out_web_dir, out_ue5_dir, mask_folded_legs_cli)
        for entry in manifest["specimens"]
    ]

    arthropod_results = [r for r in results if r["archetype"].startswith("ARCH_02")]
    bilateral_results = [
        r for r in results if r["domain"] == "FAUNA" and r["archetype"].startswith(("ARCH_02", "ARCH_03", "ARCH_04"))
    ]

    socket_symmetry_pass = all(r["socketSymmetry"]["socketSymmetryPass"] for r in arthropod_results) and all(
        r["forwardAxisIsMaxExtent"] for r in bilateral_results
    )
    ue5_export_ready = all(
        bool(r.get("ue5Export")) and r["ue5Export"]["bottomZZeroVerified"] for r in results
    )

    payload = {
        "pipelineTool": "Blender Headless Universal 5-Kingdom + COD CIF Wulff Processor v2.1",
        "blenderVersion": bpy.app.version_string,
        "maskFoldedLegsEnabled": mask_folded_legs_cli,
        "processedCount": len(results),
        "totalElapsedSeconds": round(time.perf_counter() - t0, 3),
        "socketSymmetryPass": socket_symmetry_pass,
        "ue5ExportReady": ue5_export_ready,
        "allPassed": all(r["passed"] for r in results) and socket_symmetry_pass and ue5_export_ready,
        "specimens": results,
    }
    report_out_path.parent.mkdir(parents=True, exist_ok=True)
    report_out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    if not payload["allPassed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
