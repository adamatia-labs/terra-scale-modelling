#!/usr/bin/env python3
"""
Blender headless worker invoked by scripts/process_creatures.py.
Performs automated batch preprocessing on each creature defined in creature_manifest.json:
  1. Aligns principal horizontal axis to +Y (forward) with dorsal Up along +Z.
  2. Normalizes maximum bounding-box extent to exact target realLengthMeters.
  3. Moves origin/pivot to bounding-box bottom-center (X=0, Y=0, Z=0) and freezes transforms.
  4. Decimates triangle count to <= maxTrianglesBudget while preserving UVs & PBR materials,
     followed by post-decimation exact metric re-snap so dimensional error is ~0.000%.
  5. For ARCH_02_EXOSKELETON creatures, auto-computes 6 standard leg joint sockets
     (Socket_Leg_L1~L3, Socket_Leg_R1~R3), embeds Empty nodes in .glb + glTF extras,
     and records full metrics JSON.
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


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def safe_export_glb(filepath: Path) -> None:
    filepath.parent.mkdir(parents=True, exist_ok=True)
    rna_props = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
    desired = {
        "filepath": str(filepath),
        "export_format": "GLB",
        "export_yup": True,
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


def align_forward_plus_y(obj: bpy.types.Object) -> float:
    """
    Full 3D PCA + Anatomical Dorsal/Ventral Orientation Solver for real 3D museum scans:
      1. Computes 3D covariance eigenvectors of vertex coordinates:
         - Minor variance axis (smallest thickness) -> Z (dorso-ventral vertical axis)
         - Major variance axis (longest body/span extent) -> Y (longitudinal forward axis)
         - Middle variance axis -> X (right-handed lateral axis)
      2. Disambiguates Dorsal (+Z Up) vs Ventral (-Z legs/feet):
         Central carapace dome has higher Z than peripheral leg tips / skews away from spindly feet.
      3. Disambiguates Anterior (+Y Forward) vs Posterior (-Y).
    """
    pts = get_world_verts_np(obj)
    centroid = pts.mean(axis=0, keepdims=True)
    centered = pts - centroid
    cov3 = (centered.T @ centered) / max(1, len(centered) - 1)
    eigvals, eigvecs = np.linalg.eigh(cov3)  # ascending eigenvalues: [minor(Z), mid(X), major(Y)]

    e_z = eigvecs[:, 0]  # Smallest thickness -> vertical Z
    e_x = eigvecs[:, 1]  # Intermediate width -> lateral X
    e_y = eigvecs[:, 2]  # Largest length     -> forward Y

    # Ensure right-handed orthonormal basis (X x Y = Z)
    if np.dot(np.cross(e_x, e_y), e_z) < 0.0:
        e_x = -e_x

    # Rotation matrix mapping [e_x, e_y, e_z] -> world [X, Y, Z]
    rot3 = np.vstack([e_x, e_y, e_z])  # rows are new X, Y, Z axes
    rot4 = Matrix.Identity(4)
    for r in range(3):
        for c in range(3):
            rot4[r][c] = float(rot3[r, c])

    obj.data.transform(rot4)
    obj.data.update()

    # Check Dorsal (+Z) vs Upside-Down (-Z):
    # Central torso/carapace dome (|x| < 22% W, |y| < 22% L) sits dorsally higher than outer peripheral leg tips
    pts_z = get_world_verts_np(obj)
    bmin, bmax = pts_z.min(axis=0), pts_z.max(axis=0)
    span = np.maximum(bmax - bmin, 1e-9)
    mid = 0.5 * (bmin + bmax)
    rel_x = np.abs(pts_z[:, 0] - mid[0]) / span[0]
    rel_y = np.abs(pts_z[:, 1] - mid[1]) / span[1]

    core_pts = pts_z[(rel_x < 0.22) & (rel_y < 0.22)]
    periph_pts = pts_z[(rel_x > 0.34) | (rel_y > 0.38)]
    if len(core_pts) > 10 and len(periph_pts) > 10:
        if np.median(core_pts[:, 2]) < np.median(periph_pts[:, 2]):
            # Upside-down -> roll 180 deg around Y so dorsal carapace faces +Z and legs touch Z=0
            obj.data.transform(Matrix.Rotation(math.pi, 4, "Y"))
            obj.data.update()

    # Disambiguate +Y vs -Y head direction
    pts2 = get_world_verts_np(obj)
    y_min, y_max = pts2[:, 1].min(), pts2[:, 1].max()
    y_span = max(y_max - y_min, 1e-9)
    z_span = max(pts2[:, 2].max() - pts2[:, 2].min(), 1e-9)

    front_band = pts2[pts2[:, 1] >= y_max - 0.22 * y_span]
    back_band = pts2[pts2[:, 1] <= y_min + 0.22 * y_span]
    front_max_z = front_band[:, 2].max() if len(front_band) else 0.0
    back_max_z = back_band[:, 2].max() if len(back_band) else 0.0

    flip_180 = False
    if abs(front_max_z - back_max_z) > 0.20 * z_span and back_max_z > front_max_z:
        flip_180 = True

    if flip_180:
        obj.data.transform(Matrix.Rotation(math.pi, 4, "Z"))
        obj.data.update()

    return float(math.degrees(math.acos(np.clip((np.trace(rot3) - 1.0) * 0.5, -1.0, 1.0))))


def normalize_scale_and_pivot(obj: bpy.types.Object, target_length_m: float) -> dict:
    """
    Scale mesh uniformly so max(dx, dy, dz) == target_length_m,
    and translate vertices so bottom-center is at (0, 0, 0) [Z_min = 0].
    """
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

    # Translate to bottom-center (0, 0, 0), then uniform scale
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
    }


def decimate_to_budget(obj: bpy.types.Object, max_tris: int) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    # First ensure triangulated baseline
    tri_mod = obj.modifiers.new(name="PreTri", type="TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=tri_mod.name)

    cur_tris = count_tris(obj.data)
    if cur_tris <= max_tris:
        return

    # Pass 1: UV-delimited collapse to protect UV seams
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

    # Pass 2: Guarantee strict <= max_tris compliance if UV delimit left slightly more tris
    cur_tris = count_tris(obj.data)
    if cur_tris > max_tris:
        dec2 = obj.modifiers.new(name="DecimateStrict", type="DECIMATE")
        dec2.decimate_type = "COLLAPSE"
        dec2.ratio = min(0.97, (max_tris * 0.95) / float(cur_tris))
        dec2.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=dec2.name)

    tri_final = obj.modifiers.new(name="PostTri", type="TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=tri_final.name)

    # Purge any loose/unreferenced photogrammetry vertices or edges left behind by Decimate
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
    obj.data.update()


def compute_arthropod_leg_sockets(obj: bpy.types.Object) -> dict[str, dict]:
    """
    Auto-compute 6 standard arthropod coxa/leg sockets (Socket_Leg_L1~L3, Socket_Leg_R1~R3)
    in normalized Blender Z-up (+Y forward, -X left, +X right) metric coordinates,
    AND report corresponding glTF Y-up coordinates for Three.js inspection.
    """
    pts = get_world_verts_np(obj)
    bmin = pts.min(axis=0)
    bmax = pts.max(axis=0)
    ext = bmax - bmin
    width_x, length_y, height_z = ext[0], ext[1], ext[2]

    sockets: dict[str, dict] = {}
    # Facing +Y with +Z up => Left side is X < 0, Right side is X > 0
    for side_label, sign_x in (("L", -1.0), ("R", 1.0)):
        # Select lateral ventral vertices belonging to legs & thoracic coxa junctions
        side_mask = (pts[:, 0] * sign_x > 0.10 * width_x) & (pts[:, 2] <= 0.46 * height_z)
        side_pts = pts[side_mask]
        if len(side_pts) < 12:
            side_pts = pts[pts[:, 0] * sign_x > 0.05 * width_x]

        # Seed 3 anteroposterior leg clusters (1 = Foreleg +Y, 2 = Midleg ~0, 3 = Hindleg -Y)
        y_vals = side_pts[:, 1]
        y_hi, y_lo = np.percentile(y_vals, 92), np.percentile(y_vals, 8)
        centers = np.array([y_hi, 0.5 * (y_hi + y_lo), y_lo], dtype=np.float64)

        for _ in range(12):
            dists = np.abs(y_vals[:, None] - centers[None, :])
            labels = np.argmin(dists, axis=1)
            for k in range(3):
                if np.any(labels == k):
                    centers[k] = y_vals[labels == k].mean()
            centers = np.sort(centers)[::-1]  # Keep strictly ordered front (+Y) -> back (-Y)

        dists = np.abs(y_vals[:, None] - centers[None, :])
        labels = np.argmin(dists, axis=1)

        for leg_idx in range(3):
            cluster = side_pts[labels == leg_idx]
            if len(cluster) == 0:
                # Analytic fallback if sparse
                frac = [0.24, 0.02, -0.22][leg_idx]
                coxa = np.array([sign_x * 0.18 * width_x, frac * length_y, 0.22 * height_z])
                foot = np.array([sign_x * 0.42 * width_x, frac * length_y, 0.0])
            else:
                # Proximal coxa root joint = inner 30% of |X| within upper-ventral band
                abs_x = np.abs(cluster[:, 0])
                x_thresh = np.percentile(abs_x, 35)
                proximal = cluster[abs_x <= max(x_thresh, abs_x.min() + 1e-7)]
                coxa = proximal.mean(axis=0)
                # Distal tarsus ground contact = lowest Z vertices
                z_thresh = np.percentile(cluster[:, 2], 15)
                distal = cluster[cluster[:, 2] <= max(z_thresh, cluster[:, 2].min() + 1e-7)]
                foot = distal.mean(axis=0)

            socket_name = f"Socket_Leg_{side_label}{leg_idx + 1}"
            bx, by, bz = float(coxa[0]), float(coxa[1]), float(coxa[2])
            fx, fy, fz = float(foot[0]), float(foot[1]), float(max(0.0, foot[2]))

            # Create actual Empty socket node inside Blender scene so glTF export embeds it!
            empty = bpy.data.objects.new(socket_name, None)
            empty.empty_display_type = "PLAIN_AXES"
            empty.empty_display_size = float(max(length_y * 0.06, 1e-5))
            empty.location = Vector((bx, by, bz))
            empty.parent = obj
            bpy.context.collection.objects.link(empty)

            # Note: Blender glTF exporter (export_yup=True) transforms (x, y, z)_blender -> (x, z, -y)_gltf
            sockets[socket_name] = {
                "blenderZUpMeters": [round(bx, 7), round(by, 7), round(bz, 7)],
                "gltfYUpMeters": [round(bx, 7), round(bz, 7), round(-by, 7)],
                "footTipBlenderZUpMeters": [round(fx, 7), round(fy, 7), round(fz, 7)],
            }

    return sockets


def process_single_creature(project_root: Path, entry: dict) -> dict:
    t0 = time.perf_counter()
    clear_scene()

    raw_path = project_root / entry["rawFile"]
    out_path = project_root / entry["outputFile"]
    target_m = float(entry["realLengthMeters"])
    budget_tris = int(entry["maxTrianglesBudget"])

    obj = import_any_mesh(raw_path)
    obj.name = entry["id"]

    # Record BEFORE stats
    raw_verts = len(obj.data.vertices)
    raw_tris = count_tris(obj.data)
    raw_pts = get_world_verts_np(obj)
    raw_extents = (raw_pts.max(axis=0) - raw_pts.min(axis=0)).tolist()
    raw_max_extent = float(max(raw_extents))
    raw_has_uv = len(obj.data.uv_layers) > 0
    raw_materials = len(obj.data.materials)

    # 1. Align forward axis to +Y (dorsal Up = +Z)
    yaw_applied_deg = align_forward_plus_y(obj)

    # 2. Initial metric scale normalization & bottom-center Z=0 pivot
    normalize_scale_and_pivot(obj, target_m)

    # 3. Decimate to target triangle budget while preserving UVs and materials
    decimate_to_budget(obj, budget_tris)

    # 4. Post-decimation exact metric re-normalization & Z=0 bottom-center snap
    norm_info = normalize_scale_and_pivot(obj, target_m)

    # Smooth normals
    for poly in obj.data.polygons:
        poly.use_smooth = True

    # 5. Arthropod ARCH_02 standard leg socket auto-calculation
    sockets: dict[str, dict] = {}
    if entry.get("archetype", "").startswith("ARCH_02") or entry.get("modularRigConfig", {}).get(
        "requiresArthropodSockets", False
    ):
        sockets = compute_arthropod_leg_sockets(obj)
        obj["terraScaleArchetype"] = entry["archetype"]
        obj["terraScaleSocketsJSON"] = json.dumps(sockets)

    obj["terraScaleCreatureID"] = entry["creatureID"]
    obj["terraScaleRealLengthMeters"] = target_m

    # Record AFTER stats
    final_verts = len(obj.data.vertices)
    final_tris = count_tris(obj.data)
    final_has_uv = len(obj.data.uv_layers) > 0
    final_materials = len(obj.data.materials)
    actual_max_m = norm_info["maxExtentMeters"]
    error_pct = abs(actual_max_m - target_m) / target_m * 100.0
    tri_reduction_pct = (1.0 - (final_tris / max(1, raw_tris))) * 100.0
    vert_reduction_pct = (1.0 - (final_verts / max(1, raw_verts))) * 100.0

    safe_export_glb(out_path)
    elapsed_sec = time.perf_counter() - t0

    result = {
        "id": entry["id"],
        "creatureID": entry["creatureID"],
        "commonNameKR": entry["commonNameKR"],
        "scientificName": entry["scientificName"],
        "archetype": entry["archetype"],
        "optimalScaleNotch": entry["optimalScaleNotch"],
        "inputFile": entry["rawFile"],
        "outputFile": entry["outputFile"],
        "targetLengthMeters": target_m,
        "actualMaxExtentMeters": round(actual_max_m, 8),
        "dimensionErrorPct": round(error_pct, 6),
        "bboxMinBlenderZUpMeters": [round(v, 8) for v in norm_info["bboxMinMeters"]],
        "bboxMaxBlenderZUpMeters": [round(v, 8) for v in norm_info["bboxMaxMeters"]],
        "bboxExtentsBlenderZUpMeters": [round(v, 8) for v in norm_info["bboxExtentsMeters"]],
        "pivotBottomCenterZ0Verified": abs(norm_info["bboxMinMeters"][2]) < 1e-6,
        "forwardAxis": "+Y",
        "yawAlignmentAppliedDeg": round(yaw_applied_deg, 3),
        "before": {
            "vertices": raw_verts,
            "triangles": raw_tris,
            "maxExtentRawUnits": round(raw_max_extent, 5),
            "hasUV": raw_has_uv,
            "materialCount": raw_materials,
        },
        "after": {
            "vertices": final_verts,
            "triangles": final_tris,
            "triangleBudget": budget_tris,
            "withinBudget": final_tris <= budget_tris,
            "vertexReductionPct": round(vert_reduction_pct, 2),
            "triangleReductionPct": round(tri_reduction_pct, 2),
            "hasUV": final_has_uv,
            "materialCount": final_materials,
        },
        "sockets": sockets,
        "elapsedSeconds": round(elapsed_sec, 3),
        "passed": (
            error_pct < 0.1
            and final_tris <= budget_tris
            and final_has_uv
            and final_materials > 0
            and abs(norm_info["bboxMinMeters"][2]) < 1e-5
            and (not entry["archetype"].startswith("ARCH_02") or len(sockets) == 6)
        ),
    }
    print(
        f"[process_creatures] {entry['id']}: "
        f"verts {raw_verts:,}->{final_verts:,} | tris {raw_tris:,}->{final_tris:,} (-{tri_reduction_pct:.1f}%) | "
        f"size {actual_max_m:.6f}m (err {error_pct:.5f}%) | UV={final_has_uv} | sockets={len(sockets)} | {elapsed_sec:.2f}s"
    )
    return result


def main() -> None:
    argv = sys.argv
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    project_root = Path(extra[0])
    manifest_path = Path(extra[1])
    report_out = Path(extra[2])

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    t_total = time.perf_counter()
    results = [process_single_creature(project_root, entry) for entry in manifest["creatures"]]

    summary = {
        "pipeline": "Blender Headless (bpy)",
        "blenderVersion": bpy.app.version_string,
        "totalElapsedSeconds": round(time.perf_counter() - t_total, 3),
        "allPassed": all(r["passed"] for r in results),
        "creatures": results,
    }
    report_out.parent.mkdir(parents=True, exist_ok=True)
    report_out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
