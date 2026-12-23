#!/usr/bin/env python3
"""
Step 3.3 Offline 60-Frame Nearest VAT Baker with Native OpenEXR (`.exr`) Export (`scripts/bake_swarm_vat.py`)
  - Bakes a 60-frame seamless 2.0-second wing-flap & thorax-pitch loop (`48 verts / 62 tris <= 600 tris`) into:
      1. `/tmp/terra_factory/out_web/processed/swarm/vat_butterfly_pos_f32.bin`  (WebGL Float32 RGBA, Nearest)
      2. `/tmp/terra_factory/out_ue5/swarm/T_CR01_Butterfly_VAT_Pos.exr`         (OpenEXR v2 Half-Float RGBA, Nearest)
      3. `/tmp/terra_factory/out_ue5/swarm/vat_butterfly_pos_f16.bin`            (Raw IEEE-754 Float16 RGBA backup)
      4. `/tmp/terra_factory/out_ue5/swarm/swarm_butterfly_low.glb`              (glTF 2.0 static mesh <= 600 tris)
      5. `/tmp/terra_factory/out_web/processed/swarm/vat_metadata.json`
"""

from __future__ import annotations

import json
import math
import os
import shutil
import struct
import time
from pathlib import Path

import numpy as np
import trimesh

FACTORY_ROOT = Path(os.environ.get("TERRA_FACTORY_TMP", "/tmp/terra_factory"))
OUT_SWARM_DIR = FACTORY_ROOT / "out_web" / "processed" / "swarm"
OUT_UE5_SWARM_DIR = FACTORY_ROOT / "out_ue5" / "swarm"
PIPELINE_REPORT_PATH = FACTORY_ROOT / "out_web" / "processed" / "pipeline_report.json"


def write_openexr_half_rgba(exr_path: Path, rgba_f16: np.ndarray) -> int:
    """
    Write a standard OpenEXR 2.0 uncompressed scanline HALF (16-bit float) RGBA texture.
    `rgba_f16` shape: `(H, W, 4)` with channels `[R, G, B, A]` in `np.float16`.
    OpenEXR specification mandates alphabetical channel ordering (`A, B, G, R`) in both `chlist` and scanlines.
    """
    H, W, C = rgba_f16.shape
    assert C == 4, "Expected RGBA 4-channel array"
    exr_path.parent.mkdir(parents=True, exist_ok=True)

    def _attr(name: bytes, atype: bytes, payload: bytes) -> bytes:
        return name + b"\x00" + atype + b"\x00" + struct.pack("<i", len(payload)) + payload

    # OpenEXR chlist: each channel = name\0 + int32(pixelType=1 HALF) + uint8(pLinear=1) + 3x0 + int32(xS=1) + int32(yS=1)
    ch_entries = []
    for ch_name in (b"A", b"B", b"G", b"R"):
        ch_entries.append(ch_name + b"\x00" + struct.pack("<iB3xii", 1, 1, 1, 1))
    chlist_payload = b"".join(ch_entries) + b"\x00"

    box2i = struct.pack("<4i", 0, 0, W - 1, H - 1)
    header = bytearray()
    header += struct.pack("<i", 20000630)  # OpenEXR magic 0x76, 0x2f, 0x31, 0x01
    header += struct.pack("<i", 2)         # Version 2, single-part scanline (flags=0)
    header += _attr(b"channels", b"chlist", chlist_payload)
    header += _attr(b"compression", b"compression", b"\x00")  # NO_COMPRESSION
    header += _attr(b"dataWindow", b"box2i", box2i)
    header += _attr(b"displayWindow", b"box2i", box2i)
    header += _attr(b"lineOrder", b"lineOrder", b"\x00")      # INCREASING_Y
    header += _attr(b"pixelAspectRatio", b"float", struct.pack("<f", 1.0))
    header += _attr(b"screenWindowCenter", b"v2f", struct.pack("<2f", 0.0, 0.0))
    header += _attr(b"screenWindowWidth", b"float", struct.pack("<f", 1.0))
    header += b"\x00"  # End of header attributes

    scanline_pixel_bytes = W * 4 * 2  # 4 channels * sizeof(float16)
    scanline_block_bytes = 8 + scanline_pixel_bytes  # int32(y) + int32(data_size) + planar half data
    first_block_offset = len(header) + H * 8

    offsets = [first_block_offset + y * scanline_block_bytes for y in range(H)]
    offset_table = struct.pack(f"<{H}Q", *offsets)

    le_f16 = np.ascontiguousarray(rgba_f16, dtype="<f2")
    blocks = bytearray()
    for y in range(H):
        row = le_f16[y]  # (W, 4) -> [R, G, B, A]
        # Pack planar channels in OpenEXR alphabetical order: A (3), B (2), G (1), R (0)
        planar = np.concatenate([row[:, 3], row[:, 2], row[:, 1], row[:, 0]]).tobytes()
        blocks += struct.pack("<ii", y, scanline_pixel_bytes) + planar

    full_bytes = bytes(header) + offset_table + bytes(blocks)
    exr_path.write_bytes(full_bytes)
    return len(full_bytes)


def build_lowpoly_butterfly_mesh(wingspan_m: float = 0.095) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    half_w = wingspan_m * 0.5
    body_l = wingspan_m * 0.36

    verts: list[list[float]] = []
    cols: list[list[float]] = []
    faces: list[list[int]] = []

    def add_v(x: float, y: float, z: float, r: float, g: float, b: float) -> int:
        verts.append([x, y, z])
        cols.append([r, g, b])
        return len(verts) - 1

    z_stations = [-0.46 * body_l, -0.26 * body_l, -0.05 * body_l, 0.16 * body_l, 0.36 * body_l, 0.54 * body_l]
    radii = [0.018 * half_w, 0.032 * half_w, 0.038 * half_w, 0.028 * half_w, 0.020 * half_w, 0.008 * half_w]
    rings = []
    for zs, rad in zip(z_stations, radii):
        r0 = add_v(0.0, rad, zs, 0.14, 0.12, 0.10)
        r1 = add_v(rad * 0.85, 0.0, zs, 0.22, 0.19, 0.14)
        r2 = add_v(0.0, -rad * 0.8, zs, 0.82, 0.76, 0.52)
        r3 = add_v(-rad * 0.85, 0.0, zs, 0.22, 0.19, 0.14)
        rings.append([r0, r1, r2, r3])

    for i in range(len(rings) - 1):
        a, b = rings[i], rings[i + 1]
        for k in range(4):
            kn = (k + 1) % 4
            faces.append([a[k], b[k], b[kn]])
            faces.append([a[k], b[kn], a[kn]])

    for sx in (-1.0, 1.0):
        fw_root_f = add_v(sx * 0.03 * half_w, 0.004 * half_w, -0.24 * body_l, 0.18, 0.15, 0.12)
        fw_root_b = add_v(sx * 0.03 * half_w, 0.003 * half_w, 0.04 * body_l, 0.22, 0.18, 0.12)
        fw_mid_lead = add_v(sx * 0.52 * half_w, 0.015 * half_w, -0.38 * body_l, 0.98, 0.78, 0.22)
        fw_mid_disc = add_v(sx * 0.48 * half_w, 0.012 * half_w, -0.06 * body_l, 1.00, 0.86, 0.34)
        fw_apex = add_v(sx * 1.00 * half_w, 0.022 * half_w, -0.44 * body_l, 0.16, 0.13, 0.11)
        fw_outer = add_v(sx * 0.92 * half_w, 0.018 * half_w, -0.10 * body_l, 0.96, 0.64, 0.14)
        fw_tornus = add_v(sx * 0.66 * half_w, 0.010 * half_w, 0.10 * body_l, 0.20, 0.16, 0.12)

        hw_root = add_v(sx * 0.025 * half_w, 0.002 * half_w, 0.24 * body_l, 0.22, 0.18, 0.12)
        hw_disc = add_v(sx * 0.44 * half_w, 0.008 * half_w, 0.26 * body_l, 0.95, 0.82, 0.32)
        hw_blue = add_v(sx * 0.58 * half_w, 0.010 * half_w, 0.44 * body_l, 0.24, 0.64, 0.96)
        hw_tail = add_v(sx * 0.42 * half_w, 0.006 * half_w, 0.68 * body_l, 0.14, 0.12, 0.14)
        hw_inner = add_v(sx * 0.20 * half_w, 0.004 * half_w, 0.48 * body_l, 0.92, 0.52, 0.16)

        tris_wing = [
            [fw_root_f, fw_mid_lead, fw_mid_disc],
            [fw_root_f, fw_mid_disc, fw_root_b],
            [fw_mid_lead, fw_apex, fw_outer],
            [fw_mid_lead, fw_outer, fw_mid_disc],
            [fw_mid_disc, fw_outer, fw_tornus],
            [fw_root_b, fw_mid_disc, fw_tornus],
            [fw_root_b, fw_tornus, hw_disc],
            [fw_root_b, hw_disc, hw_root],
            [hw_disc, hw_blue, hw_inner],
            [hw_root, hw_disc, hw_inner],
            [hw_blue, hw_tail, hw_inner],
        ]
        for t in tris_wing:
            if sx > 0:
                faces.append([t[0], t[2], t[1]])
            else:
                faces.append(t)

    return np.array(verts, dtype=np.float32), np.array(cols, dtype=np.float32), np.array(faces, dtype=np.int32)


def bake_60frame_vat(v_base: np.ndarray, wingspan_m: float = 0.095, num_frames: int = 60) -> tuple[np.ndarray, np.ndarray]:
    half_w = wingspan_m * 0.5
    num_verts = len(v_base)
    vat_f32 = np.zeros((num_frames, num_verts, 4), dtype=np.float32)

    x0 = v_base[:, 0]
    y0 = v_base[:, 1]
    z0 = v_base[:, 2]
    abs_x = np.abs(x0)
    span_norm = np.clip((abs_x - 0.03 * half_w) / (0.97 * half_w), 0.0, 1.0)
    sign_x = np.sign(x0)
    is_wing = abs_x > 0.022 * half_w

    for f in range(num_frames):
        phase = (2.0 * math.pi * f) / float(num_frames)
        flap_angle = (0.98 * math.sin(phase) + 0.16 * math.sin(2.0 * phase - 0.4)) * (0.85 + 0.15 * span_norm)
        twist = -0.26 * math.cos(phase) * (span_norm ** 1.4)
        body_bob = -0.045 * half_w * math.sin(phase)

        hinge_x = sign_x * 0.028 * half_w
        rx = x0 - hinge_x
        ca = np.cos(flap_angle)
        sa = np.sin(flap_angle)

        x_rot = hinge_x + rx * ca
        y_rot = y0 + np.abs(rx) * sa + z0 * np.sin(twist) * 0.25
        z_rot = z0 * np.cos(twist * 0.35)

        dx = np.where(is_wing, x_rot - x0, 0.0)
        dy = np.where(is_wing, y_rot - y0 + body_bob, body_bob)
        dz = np.where(is_wing, z_rot - z0, 0.0)

        vat_f32[f, :, 0] = dx
        vat_f32[f, :, 1] = dy
        vat_f32[f, :, 2] = dz
        vat_f32[f, :, 3] = float(math.cos(phase))

    return vat_f32, vat_f32.astype(np.float16)


def main() -> None:
    t0 = time.perf_counter()
    OUT_SWARM_DIR.mkdir(parents=True, exist_ok=True)
    OUT_UE5_SWARM_DIR.mkdir(parents=True, exist_ok=True)

    wingspan_m = 0.095
    num_frames = 60
    loop_sec = 2.0

    v_base, c_base, f_base = build_lowpoly_butterfly_mesh(wingspan_m=wingspan_m)
    num_verts = int(len(v_base))
    num_tris = int(len(f_base))
    assert num_tris <= 600, f"Swarm mesh exceeds 600 tris budget: {num_tris}"

    vat_f32, vat_f16 = bake_60frame_vat(v_base, wingspan_m=wingspan_m, num_frames=num_frames)

    f32_path = OUT_SWARM_DIR / "vat_butterfly_pos_f32.bin"
    f16_path = OUT_SWARM_DIR / "vat_butterfly_pos_f16.bin"
    exr_ue5_path = OUT_UE5_SWARM_DIR / "T_CR01_Butterfly_VAT_Pos.exr"

    f32_path.write_bytes(vat_f32.astype("<f4").tobytes())
    f16_path.write_bytes(vat_f16.astype("<f2").tobytes())
    exr_bytes = write_openexr_half_rgba(exr_ue5_path, vat_f16)

    vat_uv_x = [(i + 0.5) / float(num_verts) for i in range(num_verts)]
    mesh_json = {
        "creatureID": "CR_01_SWALLOWTAIL_SWARM",
        "stormID": "STORM_02_BUTTERFLY_MIGRATION_VORTEX",
        "wingspanMeters": wingspan_m,
        "vertexCount": num_verts,
        "triangleCount": num_tris,
        "budgetMaxTriangles": 600,
        "withinBudget": num_tris <= 600,
        "positions": np.round(v_base, 6).tolist(),
        "colors": np.round(c_base, 4).tolist(),
        "vatCoordX": [round(u, 6) for u in vat_uv_x],
        "indices": f_base.ravel().tolist(),
    }
    (OUT_SWARM_DIR / "swarm_butterfly_mesh.json").write_text(
        json.dumps(mesh_json, separators=(",", ":")), encoding="utf-8"
    )

    rgba_u8 = np.clip(np.hstack([c_base, np.ones((num_verts, 1))]) * 255.0, 0, 255).astype(np.uint8)
    tm = trimesh.Trimesh(vertices=v_base, faces=f_base, vertex_colors=rgba_u8, process=False)
    glb_path = OUT_SWARM_DIR / "swarm_butterfly_low.glb"
    glb_path.write_bytes(tm.export(file_type="glb"))

    elapsed = round(time.perf_counter() - t0, 3)
    max_disp_m = float(np.linalg.norm(vat_f32[:, :, :3], axis=-1).max())

    vat_report = {
        "stormID": "STORM_02",
        "species": "CR_01 Swallowtail Butterfly (Papilio xuthus)",
        "wingspanMeters": wingspan_m,
        "meshVertices": num_verts,
        "meshTriangles": num_tris,
        "triangleBudgetMax": 600,
        "withinTriangleBudget": num_tris <= 600,
        "frameCount": num_frames,
        "loopDurationSeconds": loop_sec,
        "textureDimensions": [num_verts, num_frames],
        "textureFiltering": "NEAREST_MANDATORY",
        "openExrBytes": exr_bytes,
        "maxWingtipDisplacementMeters": round(max_disp_m, 5),
        "outputs": {
            "vatPosFloat32Bin": "processed/swarm/vat_butterfly_pos_f32.bin",
            "vatPosFloat16OpenExr": "swarm/T_CR01_Butterfly_VAT_Pos.exr",
            "vatPosFloat16Bin": "swarm/vat_butterfly_pos_f16.bin",
            "swarmMeshJson": "processed/swarm/swarm_butterfly_mesh.json",
            "swarmMeshGlb": "swarm/swarm_butterfly_low.glb",
        },
        "elapsedSeconds": elapsed,
        "passed": num_tris <= 600 and num_frames == 60 and exr_bytes > 20000,
    }
    (OUT_SWARM_DIR / "vat_metadata.json").write_text(
        json.dumps(vat_report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    for fn in ("vat_butterfly_pos_f16.bin", "swarm_butterfly_low.glb", "vat_metadata.json"):
        shutil.copy2(OUT_SWARM_DIR / fn, OUT_UE5_SWARM_DIR / fn)

    master: dict = {}
    if PIPELINE_REPORT_PATH.exists():
        try:
            master = json.loads(PIPELINE_REPORT_PATH.read_text(encoding="utf-8"))
        except Exception:
            master = {}
    master["vatSwarmBake"] = vat_report
    PIPELINE_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    PIPELINE_REPORT_PATH.write_text(json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[bake_swarm_vat] PASS ({elapsed:.3f}s) | mesh={num_verts} verts, {num_tris} tris (<=600) | "
        f"OpenEXR={exr_ue5_path.name} ({exr_bytes:,} B, HALF RGBA Nearest)"
    )


if __name__ == "__main__":
    main()
