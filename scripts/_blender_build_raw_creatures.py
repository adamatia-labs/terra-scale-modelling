#!/usr/bin/env python3
"""
Blender headless helper invoked by scripts/prepare_raw_creatures.py.
Builds 3 high-density (>24k~32k tris), UV-mapped, PBR-textured raw creature scan .glb assets
with intentionally non-normalized raw scan scales/offsets/orientations:
  1. macro_butterfly_or_fox.glb (from Khronos CC0 Fox.glb + Catmull-Clark Subdiv -> ~27k tris)
  2. meso_ladybug.glb           (7-spotted ladybug CR_04 -> ~30k tris, UV + 7-spot albedo PNG)
  3. micro_aphid.glb            (emerald stem aphid CR_02 -> ~24k tris, UV + emerald albedo PNG)
"""

import math
import sys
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
        "export_materials": "EXPORT",
    }
    kwargs = {k: v for k, v in desired.items() if k in rna_props}
    bpy.ops.export_scene.gltf(**kwargs)


def make_packed_image(name: str, rgba_uint8: np.ndarray) -> bpy.types.Image:
    h, w, _ = rgba_uint8.shape
    img = bpy.data.images.new(name=name, width=w, height=h, alpha=True)
    # Blender image pixels are bottom-to-top float RGBA [0..1]
    flipped = np.flipud(rgba_uint8).astype(np.float32) / 255.0
    img.pixels.foreach_set(flipped.ravel())
    img.pack()
    return img


def make_textured_material(name: str, img: bpy.types.Image, roughness: float = 0.25, metallic: float = 0.0) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out_node = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img

    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = roughness
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = metallic

    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out_node.inputs["Surface"])
    return mat


def add_capsule_limb(
    bm: bmesh.types.BMesh,
    uv_layer,
    points: list[Vector],
    radii: list[float],
    uv_box: tuple[float, float, float, float],
    ring_segments: int = 20,
    sub_steps: int = 5,
) -> None:
    """Create a smooth multi-jointed tubular arthropod limb/antenna along polyline points."""
    # Interpolate dense centerline + radius
    dense_pts: list[Vector] = []
    dense_rad: list[float] = []
    for i in range(len(points) - 1):
        p0, p1 = points[i], points[i + 1]
        r0, r1 = radii[i], radii[i + 1]
        steps = sub_steps if i < len(points) - 2 else sub_steps + 1
        for s in range(steps):
            if i < len(points) - 2 and s == steps - 1:
                continue
            t = s / float(steps - 1 if i == len(points) - 2 else steps)
            # Slight joint constriction near segment boundaries
            joint_pinch = 1.0 - 0.14 * math.exp(-((t - 0.0) ** 2) / 0.015)
            dense_pts.append(p0.lerp(p1, t))
            dense_rad.append((r0 * (1.0 - t) + r1 * t) * joint_pinch)

    u0, v0, u1, v1 = uv_box
    rings: list[list[bmesh.types.BMVert]] = []
    n_rings = len(dense_pts)

    for idx, (pt, rad) in enumerate(zip(dense_pts, dense_rad)):
        if idx == 0:
            tangent = (dense_pts[1] - dense_pts[0]).normalized()
        elif idx == n_rings - 1:
            tangent = (dense_pts[-1] - dense_pts[-2]).normalized()
        else:
            tangent = (dense_pts[idx + 1] - dense_pts[idx - 1]).normalized()

        ref = Vector((0.0, 0.0, 1.0)) if abs(tangent.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        side = tangent.cross(ref).normalized()
        up = side.cross(tangent).normalized()

        ring: list[bmesh.types.BMVert] = []
        for k in range(ring_segments):
            ang = (2.0 * math.pi * k) / ring_segments
            pos = pt + (side * math.cos(ang) + up * math.sin(ang)) * rad
            ring.append(bm.verts.new(pos))
        rings.append(ring)

    for i in range(n_rings - 1):
        va = v0 + (v1 - v0) * (i / max(1, n_rings - 1))
        vb = v0 + (v1 - v0) * ((i + 1) / max(1, n_rings - 1))
        for k in range(ring_segments):
            kn = (k + 1) % ring_segments
            ua = u0 + (u1 - u0) * (k / ring_segments)
            ub = u0 + (u1 - u0) * ((k + 1) / ring_segments)
            try:
                f = bm.faces.new((rings[i][k], rings[i][kn], rings[i + 1][kn], rings[i + 1][k]))
                uvs = [(ua, va), (ub, va), (ub, vb), (ua, vb)]
                for loop, uv in zip(f.loops, uvs):
                    loop[uv_layer].uv = uv
            except ValueError:
                pass

    # Cap start and tip
    for end_idx, reverse in ((0, True), (-1, False)):
        center_v = bm.verts.new(dense_pts[end_idx])
        ring = rings[end_idx]
        uc, vc = 0.5 * (u0 + u1), (v0 if end_idx == 0 else v1)
        for k in range(ring_segments):
            kn = (k + 1) % ring_segments
            verts = (center_v, ring[kn], ring[k]) if reverse else (center_v, ring[k], ring[kn])
            try:
                f = bm.faces.new(verts)
                for loop in f.loops:
                    loop[uv_layer].uv = (uc, vc)
            except ValueError:
                pass


def add_ellipsoid_part(
    bm: bmesh.types.BMesh,
    uv_layer,
    center: Vector,
    radii: Vector,
    uv_box: tuple[float, float, float, float],
    u_segs: int = 72,
    v_segs: int = 48,
    deform_fn=None,
) -> None:
    """Create a high-density UV-mapped ellipsoid with optional organic deformation."""
    u0, v0, u1, v1 = uv_box
    grid: list[list[bmesh.types.BMVert]] = []

    for iv in range(1, v_segs):
        phi = math.pi * (iv / float(v_segs))  # (0, pi)
        sin_p, cos_p = math.sin(phi), math.cos(phi)
        row: list[bmesh.types.BMVert] = []
        for iu in range(u_segs):
            theta = 2.0 * math.pi * (iu / float(u_segs))
            lx = sin_p * math.cos(theta) * radii.x
            ly = sin_p * math.sin(theta) * radii.y
            lz = cos_p * radii.z
            pos = Vector((center.x + lx, center.y + ly, center.z + lz))
            if deform_fn is not None:
                pos = deform_fn(pos, theta, phi)
            row.append(bm.verts.new(pos))
        grid.append(row)

    top_pos = Vector((center.x, center.y, center.z + radii.z))
    bot_pos = Vector((center.x, center.y, center.z - radii.z))
    if deform_fn is not None:
        top_pos = deform_fn(top_pos, 0.0, 0.0)
        bot_pos = deform_fn(bot_pos, 0.0, math.pi)
    top_v = bm.verts.new(top_pos)
    bot_v = bm.verts.new(bot_pos)

    def planar_uv(p: Vector) -> tuple[float, float]:
        nx = np.clip((p.x - center.x) / (2.0 * max(radii.x, 1e-5)) + 0.5, 0.0, 1.0)
        ny = np.clip((p.y - center.y) / (2.0 * max(radii.y, 1e-5)) + 0.5, 0.0, 1.0)
        return (float(u0 + (u1 - u0) * nx), float(v0 + (v1 - v0) * ny))

    # Top pole fan
    for iu in range(u_segs):
        iun = (iu + 1) % u_segs
        f = bm.faces.new((top_v, grid[0][iu], grid[0][iun]))
        for loop in f.loops:
            loop[uv_layer].uv = planar_uv(loop.vert.co)

    # Quad bands
    for iv in range(len(grid) - 1):
        for iu in range(u_segs):
            iun = (iu + 1) % u_segs
            f = bm.faces.new((grid[iv][iu], grid[iv + 1][iu], grid[iv + 1][iun], grid[iv][iun]))
            for loop in f.loops:
                loop[uv_layer].uv = planar_uv(loop.vert.co)

    # Bottom pole fan
    for iu in range(u_segs):
        iun = (iu + 1) % u_segs
        f = bm.faces.new((bot_v, grid[-1][iun], grid[-1][iu]))
        for loop in f.loops:
            loop[uv_layer].uv = planar_uv(loop.vert.co)


def build_macro_fox(out_path: Path, downloaded_fox: Path | None) -> None:
    """Import Khronos CC0 Fox.glb and subdivide to ~27.5k tris raw scan mesh."""
    clear_scene()
    imported_ok = False
    if downloaded_fox and downloaded_fox.exists():
        try:
            bpy.ops.import_scene.gltf(filepath=str(downloaded_fox))
            imported_ok = True
        except Exception as exc:
            print(f"[blender_raw] Fox import warning: {exc}")

    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if imported_ok and meshes:
        # Apply modifiers/armature rest pose and remove armatures so it represents a raw 3D scan
        bpy.ops.object.select_all(action="DESELECT")
        for obj in meshes:
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            for mod in list(obj.modifiers):
                if mod.type == "ARMATURE":
                    obj.modifiers.remove(mod)
            if obj.parent:
                mat_world = obj.matrix_world.copy()
                obj.parent = None
                obj.matrix_world = mat_world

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

        fox = bpy.context.view_layer.objects.active
        fox.name = "RawScan_Fox"

        # Weld split flat-shaded triangle vertices first so Catmull-Clark produces a watertight solid body
        bm_weld = bmesh.new()
        bm_weld.from_mesh(fox.data)
        bmesh.ops.remove_doubles(bm_weld, verts=bm_weld.verts[:], dist=1e-3)
        bm_weld.to_mesh(fox.data)
        bm_weld.free()
        for poly in fox.data.polygons:
            poly.use_smooth = True

        # Subdivide 3 levels (Catmull-Clark) -> ~55,000 triangles to simulate high-density raw scan
        sub = fox.modifiers.new(name="ScanHighDensity", type="SUBSURF")
        sub.levels = 3
        sub.render_levels = 3
        if hasattr(sub, "uv_smooth"):
            sub.uv_smooth = "PRESERVE_BOUNDARIES"
        bpy.ops.object.modifier_apply(modifier=sub.name)

        # Ensure triangulated count is > 20,000 and add arbitrary raw-scan offset/yaw rotation
        fox.location = Vector((14.5, -9.2, 6.8))
        fox.rotation_euler = Euler((0.0, 0.0, 0.64), "XYZ")
    else:
        # Procedural fallback high-density fox if offline
        bm = bmesh.new()
        uv_layer = bm.loops.layers.uv.verify()
        add_ellipsoid_part(bm, uv_layer, Vector((0, 0, 0.28)), Vector((0.12, 0.30, 0.13)), (0.05, 0.05, 0.48, 0.95), 96, 64)
        add_ellipsoid_part(bm, uv_layer, Vector((0, 0.34, 0.38)), Vector((0.09, 0.12, 0.09)), (0.05, 0.05, 0.48, 0.95), 64, 42)
        add_ellipsoid_part(bm, uv_layer, Vector((0, -0.42, 0.26)), Vector((0.08, 0.22, 0.08)), (0.52, 0.52, 0.95, 0.95), 64, 42)
        mesh = bpy.data.meshes.new("RawScan_Fox")
        bm.to_mesh(mesh)
        bm.free()
        fox = bpy.data.objects.new("RawScan_Fox", mesh)
        bpy.context.collection.objects.link(fox)
        tex = np.full((256, 256, 4), [225, 118, 42, 255], dtype=np.uint8)
        tex[:, 128:] = [245, 238, 225, 255]
        fox.data.materials.append(make_textured_material("Mat_Fox_Raw", make_packed_image("Tex_Fox", tex), 0.65))
        fox.scale = Vector((95.0, 95.0, 95.0))
        fox.location = Vector((14.5, -9.2, 6.8))

    safe_export_glb(out_path)
    print(f"[blender_raw] Exported {out_path.name} ({len(fox.data.polygons) * 2}+ tris approx)")


def build_meso_ladybug(out_path: Path) -> None:
    """Build ~30,000-tri anatomical 7-spotted ladybug (Coccinella septempunctata) raw scan."""
    clear_scene()
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.verify()

    # 1. Procedural 512x512 PBR Albedo Texture:
    #    Left half [u: 0.04..0.48, v: 0.04..0.96]: Scarlet-red elytra with 7 black spots & central seam
    #    Top-right [u: 0.52..0.96, v: 0.52..0.96]: Black pronotum with 2 white corner patches
    #    Bottom-right [u: 0.52..0.96, v: 0.04..0.48]: Dark chitin legs/head/underside
    H, W = 512, 512
    tex = np.zeros((H, W, 4), dtype=np.uint8)
    tex[:, :] = [24, 24, 28, 255]  # Default dark chitin

    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    uu = xx / (W - 1.0)
    vv = yy / (H - 1.0)  # row 0 = top (v=0 -> flipped on pack, let's map directly in v=[0..1])

    # Note: make_packed_image flips vertically so row 0 is v=1.0, row H-1 is v=0.0.
    # Let's define uv_v in standard [0..1] bottom-to-top!
    uv_u = xx / (W - 1.0)
    uv_v = 1.0 - (yy / (H - 1.0))

    elytra_mask = uv_u < 0.50
    # Rich crimson-red carapace with subtle radial shading
    cx_e, cy_e = 0.26, 0.50
    rad_shade = np.clip(1.0 - 0.25 * np.hypot((uv_u - cx_e) / 0.22, (uv_v - cy_e) / 0.44), 0.72, 1.0)
    tex[elytra_mask, 0] = (224 * rad_shade[elytra_mask]).astype(np.uint8)
    tex[elytra_mask, 1] = (28 * rad_shade[elytra_mask]).astype(np.uint8)
    tex[elytra_mask, 2] = (22 * rad_shade[elytra_mask]).astype(np.uint8)

    # Median suture line along u = 0.26
    seam_mask = elytra_mask & (np.abs(uv_u - cx_e) < 0.007)
    tex[seam_mask, :3] = [20, 16, 18]

    # 7 Classic Black Spots (Coccinella septempunctata): 1 scutellar + 3 pairs
    spots = [
        (0.26, 0.80, 0.042, 0.052),  # Central anterior scutellar spot
        (0.15, 0.66, 0.038, 0.048),
        (0.37, 0.66, 0.038, 0.048),
        (0.13, 0.46, 0.042, 0.052),
        (0.39, 0.46, 0.042, 0.052),
        (0.17, 0.24, 0.036, 0.045),
        (0.35, 0.24, 0.036, 0.045),
    ]
    for su, sv, ru, rv in spots:
        sm = elytra_mask & ((((uv_u - su) / ru) ** 2 + ((uv_v - sv) / rv) ** 2) <= 1.0)
        tex[sm, :3] = [18, 18, 22]

    # Pronotum white anterolateral markings in top-right quadrant
    for wu in (0.59, 0.89):
        wm = (uv_u >= 0.50) & (uv_v >= 0.50) & ((((uv_u - wu) / 0.055) ** 2 + ((uv_v - 0.82) / 0.075) ** 2) <= 1.0)
        tex[wm, :3] = [242, 238, 224]

    # 2. High-density geometry in normalized local coordinates (Length along +Y ~ 1.08, Width ~ 0.76, Height ~ 0.44)
    def deform_elytra(pos: Vector, theta: float, phi: float) -> Vector:
        p = pos.copy()
        # Flatten ventral belly below z = 0.09
        if p.z < 0.09:
            p.z = 0.09 - 0.025 * (0.09 - p.z)
        else:
            # Subtle elytra seam indentation along x = 0
            seam = math.exp(-((p.x / 0.025) ** 2))
            p.z -= 0.012 * seam
        # Slight rear taper toward -Y
        if p.y < 0.0:
            p.x *= 1.0 - 0.14 * ((-p.y / 0.46) ** 2)
        return p

    # Elytra dome (~13,500 tris)
    add_ellipsoid_part(
        bm,
        uv_layer,
        center=Vector((0.0, -0.06, 0.11)),
        radii=Vector((0.36, 0.45, 0.31)),
        uv_box=(0.04, 0.06, 0.48, 0.94),
        u_segs=96,
        v_segs=68,
        deform_fn=deform_elytra,
    )

    # Pronotum shield (~4,500 tris)
    def deform_pronotum(pos: Vector, theta: float, phi: float) -> Vector:
        p = pos.copy()
        if p.z < 0.085:
            p.z = 0.085
        return p

    add_ellipsoid_part(
        bm,
        uv_layer,
        center=Vector((0.0, 0.35, 0.11)),
        radii=Vector((0.24, 0.14, 0.18)),
        uv_box=(0.54, 0.54, 0.94, 0.94),
        u_segs=56,
        v_segs=38,
        deform_fn=deform_pronotum,
    )

    # Head + 2 compound eyes (~3,000 tris)
    add_ellipsoid_part(
        bm,
        uv_layer,
        center=Vector((0.0, 0.48, 0.11)),
        radii=Vector((0.12, 0.085, 0.095)),
        uv_box=(0.55, 0.08, 0.92, 0.45),
        u_segs=40,
        v_segs=28,
    )
    for sx in (-1.0, 1.0):
        add_ellipsoid_part(
            bm,
            uv_layer,
            center=Vector((sx * 0.095, 0.52, 0.13)),
            radii=Vector((0.032, 0.035, 0.032)),
            uv_box=(0.58, 0.76, 0.63, 0.86),
            u_segs=24,
            v_segs=16,
        )

    # 2 Segmented clubbed antennae
    for sx in (-1.0, 1.0):
        ant_pts = [
            Vector((sx * 0.065, 0.54, 0.12)),
            Vector((sx * 0.12, 0.60, 0.13)),
            Vector((sx * 0.17, 0.65, 0.11)),
            Vector((sx * 0.20, 0.68, 0.09)),
        ]
        add_capsule_limb(bm, uv_layer, ant_pts, [0.014, 0.012, 0.013, 0.020], (0.55, 0.08, 0.92, 0.45), 16, 4)

    # 6 Segmented Arthropod Legs (L1, L2, L3 on -X; R1, R2, R3 on +X) touching ground z = 0.0
    leg_specs = [
        # (y_root, y_knee, y_foot, x_root, x_knee, x_foot)
        (0.26, 0.34, 0.38, 0.14, 0.32, 0.36),   # Pair 1 (Forelegs)
        (0.04, 0.03, 0.01, 0.16, 0.38, 0.41),   # Pair 2 (Midlegs)
        (-0.20, -0.27, -0.34, 0.15, 0.35, 0.38),  # Pair 3 (Hindlegs)
    ]
    for sx in (-1.0, 1.0):
        for yr, yk, yf, xr, xk, xf in leg_specs:
            pts = [
                Vector((sx * xr, yr, 0.095)),   # Coxa/Trochanter socket
                Vector((sx * xk, yk, 0.115)),   # Femur-Tibia knee
                Vector((sx * (xk + 0.02), (yk + yf) * 0.5, 0.045)),  # Tibia
                Vector((sx * xf, yf, 0.008)),   # Tarsus claw on ground
            ]
            add_capsule_limb(bm, uv_layer, pts, [0.028, 0.024, 0.017, 0.011], (0.55, 0.08, 0.92, 0.45), 22, 6)

    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    mesh = bpy.data.meshes.new("RawScan_MesoLadybug")
    bm.to_mesh(mesh)
    bm.free()

    for poly in mesh.polygons:
        poly.use_smooth = True

    obj = bpy.data.objects.new("RawScan_MesoLadybug", mesh)
    bpy.context.collection.objects.link(obj)

    img = make_packed_image("T_CR04_Ladybug_Albedo", tex)
    mat = make_textured_material("MM_Bio_IridescentChitin_Ladybug", img, roughness=0.16, metallic=0.04)
    obj.data.materials.append(mat)

    # Apply intentionally unnormalized raw scan scale (~36.2 units), offset, and yaw rotation
    obj.scale = Vector((36.2, 36.2, 36.2))
    obj.rotation_euler = Euler((0.0, 0.0, 0.92), "XYZ")
    obj.location = Vector((-18.4, 12.7, 4.3))

    safe_export_glb(out_path)
    print(f"[blender_raw] Exported {out_path.name} ({len(mesh.polygons):,} tris)")


def build_micro_aphid(out_path: Path) -> None:
    """Build ~24,000-tri anatomical emerald stem aphid (Aphis rosae, CR_02) raw scan."""
    clear_scene()
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.verify()

    # 1. Procedural 512x512 Emerald Translucent-Look Bio Albedo Texture
    H, W = 512, 512
    tex = np.zeros((H, W, 4), dtype=np.uint8)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    uv_u = xx / (W - 1.0)
    uv_v = 1.0 - (yy / (H - 1.0))

    # Left half: Luminous emerald-jade & lime-chartreuse pear abdomen gradient (SSS internal sap glow feel)
    glow = np.clip(1.0 - 0.55 * np.hypot((uv_u - 0.25) / 0.22, (uv_v - 0.48) / 0.42), 0.25, 1.0)
    stripes = 0.94 + 0.06 * np.sin(uv_v * math.pi * 14.0)
    body_mask = uv_u < 0.52
    tex[body_mask, 0] = np.clip((68 + 92 * glow[body_mask]) * stripes[body_mask], 0, 255).astype(np.uint8)
    tex[body_mask, 1] = np.clip((165 + 72 * glow[body_mask]) * stripes[body_mask], 0, 255).astype(np.uint8)
    tex[body_mask, 2] = np.clip((58 + 54 * glow[body_mask]) * stripes[body_mask], 0, 255).astype(np.uint8)
    tex[:, :, 3] = 255

    # Top-right: Pale amber-olive legs, antennae & cornicles
    limb_mask = (uv_u >= 0.52) & (uv_v >= 0.45)
    limb_grad = np.clip((uv_v - 0.45) / 0.55, 0.0, 1.0)
    tex[limb_mask, 0] = (145 - 65 * limb_grad[limb_mask]).astype(np.uint8)
    tex[limb_mask, 1] = (182 - 88 * limb_grad[limb_mask]).astype(np.uint8)
    tex[limb_mask, 2] = (78 - 42 * limb_grad[limb_mask]).astype(np.uint8)

    # Bottom-right: Deep ruby-burgundy compound eyes & dark cornicle tips
    eye_mask = (uv_u >= 0.52) & (uv_v < 0.45)
    tex[eye_mask, :3] = [108, 22, 28]

    # 2. High-density geometry (Length along +Y ~ 1.18, Width ~ 0.68, Height ~ 0.48)
    # Pear-shaped plump abdomen tapering posteriorly + slight segmentation ripples
    def deform_abdomen(pos: Vector, theta: float, phi: float) -> Vector:
        p = pos.copy()
        # Pear shape: wider posteriorly (-Y), narrower anteriorly (+Y)
        pear = 1.0 + 0.18 * math.sin((p.y + 0.05) * 3.2)
        p.x *= pear
        # Gentle tergite segmentation ripples
        seg = 1.0 + 0.018 * math.sin(p.y * 32.0)
        p.x *= seg
        p.z *= seg
        if p.z < 0.11:
            p.z = 0.11 + 0.35 * (p.z - 0.11)
        return p

    add_ellipsoid_part(
        bm,
        uv_layer,
        center=Vector((0.0, -0.10, 0.22)),
        radii=Vector((0.22, 0.34, 0.20)),
        uv_box=(0.04, 0.06, 0.48, 0.94),
        u_segs=84,
        v_segs=56,
        deform_fn=deform_abdomen,
    )

    # Thorax + Head
    add_ellipsoid_part(
        bm,
        uv_layer,
        center=Vector((0.0, 0.26, 0.20)),
        radii=Vector((0.14, 0.13, 0.13)),
        uv_box=(0.10, 0.55, 0.44, 0.90),
        u_segs=48,
        v_segs=32,
    )
    add_ellipsoid_part(
        bm,
        uv_layer,
        center=Vector((0.0, 0.40, 0.19)),
        radii=Vector((0.095, 0.085, 0.085)),
        uv_box=(0.12, 0.65, 0.42, 0.92),
        u_segs=36,
        v_segs=24,
    )

    # Ruby compound eyes
    for sx in (-1.0, 1.0):
        add_ellipsoid_part(
            bm,
            uv_layer,
            center=Vector((sx * 0.082, 0.43, 0.21)),
            radii=Vector((0.026, 0.028, 0.026)),
            uv_box=(0.60, 0.10, 0.90, 0.38),
            u_segs=20,
            v_segs=14,
        )

    # Ventral piercing proboscis / stylet (구침) pointing down into stem
    stylet_pts = [
        Vector((0.0, 0.41, 0.14)),
        Vector((0.0, 0.39, 0.06)),
        Vector((0.0, 0.37, 0.005)),
    ]
    add_capsule_limb(bm, uv_layer, stylet_pts, [0.016, 0.010, 0.005], (0.56, 0.50, 0.92, 0.95), 14, 4)

    # Pair of signature dorsal posterior Cornicles (뿔관) + cauda tail tip
    for sx in (-1.0, 1.0):
        corn_pts = [
            Vector((sx * 0.11, -0.32, 0.29)),
            Vector((sx * 0.14, -0.43, 0.36)),
            Vector((sx * 0.155, -0.50, 0.40)),
        ]
        add_capsule_limb(bm, uv_layer, corn_pts, [0.022, 0.016, 0.012], (0.56, 0.50, 0.94, 0.98), 18, 4)

    cauda_pts = [Vector((0.0, -0.41, 0.21)), Vector((0.0, -0.51, 0.22))]
    add_capsule_limb(bm, uv_layer, cauda_pts, [0.032, 0.010], (0.15, 0.15, 0.38, 0.45), 16, 4)

    # Pair of sweeping antennae (longer & finer, forward-arching)
    for sx in (-1.0, 1.0):
        ant_pts = [
            Vector((sx * 0.05, 0.46, 0.22)),
            Vector((sx * 0.11, 0.56, 0.30)),
            Vector((sx * 0.16, 0.62, 0.34)),
            Vector((sx * 0.20, 0.52, 0.36)),
        ]
        add_capsule_limb(bm, uv_layer, ant_pts, [0.012, 0.009, 0.007, 0.005], (0.56, 0.50, 0.94, 0.95), 14, 5)

    # 6 Slender Arthropod Legs (L1..L3, R1..R3) touching z = 0.0
    aphid_legs = [
        (0.30, 0.38, 0.44, 0.09, 0.24, 0.29),    # Pair 1
        (0.14, 0.12, 0.10, 0.11, 0.30, 0.34),    # Pair 2
        (-0.04, -0.16, -0.28, 0.12, 0.29, 0.33),  # Pair 3
    ]
    for sx in (-1.0, 1.0):
        for yr, yk, yf, xr, xk, xf in aphid_legs:
            pts = [
                Vector((sx * xr, yr, 0.14)),
                Vector((sx * xk, yk, 0.22)),
                Vector((sx * (xk + 0.02), (yk + yf) * 0.5, 0.08)),
                Vector((sx * xf, yf, 0.005)),
            ]
            add_capsule_limb(bm, uv_layer, pts, [0.018, 0.014, 0.010, 0.006], (0.56, 0.48, 0.94, 0.92), 18, 5)

    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    mesh = bpy.data.meshes.new("RawScan_MicroAphid")
    bm.to_mesh(mesh)
    bm.free()

    for poly in mesh.polygons:
        poly.use_smooth = True

    obj = bpy.data.objects.new("RawScan_MicroAphid", mesh)
    bpy.context.collection.objects.link(obj)

    img = make_packed_image("T_CR02_Aphid_Albedo", tex)
    mat = make_textured_material("MM_Bio_TranslucentSSS_Aphid", img, roughness=0.26, metallic=0.0)
    obj.data.materials.append(mat)

    # Apply intentionally unnormalized raw scan scale (~19.4 units), offset, and yaw rotation
    obj.scale = Vector((19.4, 19.4, 19.4))
    obj.rotation_euler = Euler((0.0, 0.0, -0.78), "XYZ")
    obj.location = Vector((8.9, -14.2, 3.7))

    safe_export_glb(out_path)
    print(f"[blender_raw] Exported {out_path.name} ({len(mesh.polygons):,} tris)")


def main() -> None:
    argv = sys.argv
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    out_dir = Path(extra[0])
    fox_dl = Path(extra[1]) if len(extra) > 1 and extra[1] else None

    build_macro_fox(out_dir / "macro_butterfly_or_fox.glb", fox_dl)
    build_meso_ladybug(out_dir / "meso_ladybug.glb")
    build_micro_aphid(out_dir / "micro_aphid.glb")


if __name__ == "__main__":
    main()
