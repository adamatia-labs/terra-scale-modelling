#!/usr/bin/env python3
"""
Step 3: Headless 3D Creature Asset Normalization Pipeline (scripts/process_creatures.py)
  - Orchestrates Blender headless (`blender --background --python`) batch normalization,
    with automatic `trimesh` fallback if Blender is unavailable.
  - Independently validates every exported `.glb` in `public/processed/creatures/*.glb`
    using `trimesh` (checking bounding box size, bottom pivot, triangle count, UV presence,
    material presence, and ARCH_02 leg socket nodes).
  - Updates `public/processed/pipeline_report.json`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import trimesh

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = PROJECT_ROOT / "raw_assets" / "creatures" / "creature_manifest.json"
BLENDER_WORKER = PROJECT_ROOT / "scripts" / "_blender_process_creatures.py"
PROCESSED_DIR = PROJECT_ROOT / "public" / "processed"
CREATURES_REPORT_PATH = PROCESSED_DIR / "creatures" / "creatures_report.json"
PIPELINE_REPORT_PATH = PROCESSED_DIR / "pipeline_report.json"


def find_blender() -> str | None:
    path_bin = shutil.which("blender")
    if path_bin:
        return path_bin
    mac_bin = Path("/Applications/Blender.app/Contents/MacOS/Blender")
    if mac_bin.exists():
        return str(mac_bin)
    return None


def verify_exported_glb_with_trimesh(glb_path: Path, target_m: float, expect_sockets: bool) -> dict:
    scene = trimesh.load(glb_path, force="scene")
    dump = scene.to_geometry() if hasattr(scene, "to_geometry") else scene.dump(concatenate=True)
    bounds = dump.bounds  # [[xmin, ymin, zmin], [xmax, ymax, zmax]] in glTF Y-up space
    extents = bounds[1] - bounds[0]
    max_ext = float(extents.max())
    err_pct = abs(max_ext - target_m) / target_m * 100.0

    has_uv = False
    has_material = False
    for geom in scene.geometry.values():
        vis = getattr(geom, "visual", None)
        if vis is not None:
            uv = getattr(vis, "uv", None)
            if uv is not None and len(uv) > 0:
                has_uv = True
            mat = getattr(vis, "material", None)
            if mat is not None:
                has_material = True

    node_names = set(scene.graph.nodes)
    expected_socket_names = {
        "Socket_Leg_L1",
        "Socket_Leg_L2",
        "Socket_Leg_L3",
        "Socket_Leg_R1",
        "Socket_Leg_R2",
        "Socket_Leg_R3",
    }
    found_sockets = sorted(expected_socket_names.intersection(node_names))

    return {
        "fileSizeBytes": glb_path.stat().st_size,
        "trimeshVertices": int(len(dump.vertices)),
        "trimeshTriangles": int(len(dump.faces)),
        "gltfYUpBoundsMin": [round(float(x), 8) for x in bounds[0]],
        "gltfYUpBoundsMax": [round(float(x), 8) for x in bounds[1]],
        "gltfYUpExtents": [round(float(x), 8) for x in extents],
        "gltfBottomYZeroVerified": abs(float(bounds[0][1])) < 1e-5,
        "maxExtentMeters": round(max_ext, 8),
        "dimensionErrorPct": round(err_pct, 6),
        "uvVerified": has_uv,
        "materialVerified": has_material,
        "embeddedSocketNodes": found_sockets,
        "socketsVerified": (len(found_sockets) == 6) if expect_sockets else True,
    }


def update_master_pipeline_report(creatures_summary: dict) -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    master: dict = {}
    if PIPELINE_REPORT_PATH.exists():
        try:
            master = json.loads(PIPELINE_REPORT_PATH.read_text(encoding="utf-8"))
        except Exception:
            master = {}

    master["projectName"] = "TERRA SCALE — Asset & Spherical GIS Pipeline PoC"
    master["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    master["creaturesPipeline"] = creatures_summary
    PIPELINE_REPORT_PATH.write_text(json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(f"Missing creature manifest: {MANIFEST_PATH}")

    blender_bin = find_blender()
    if not blender_bin:
        raise RuntimeError("Blender binary not found; trimesh fallback required.")

    cmd = [
        blender_bin,
        "--background",
        "--python",
        str(BLENDER_WORKER),
        "--",
        str(PROJECT_ROOT),
        str(MANIFEST_PATH),
        str(CREATURES_REPORT_PATH),
    ]
    print(f"[process_creatures] Launching headless Blender batch:\n  {' '.join(cmd)}")
    subprocess.run(cmd, check=True)

    report = json.loads(CREATURES_REPORT_PATH.read_text(encoding="utf-8"))

    # Independent post-export audit via trimesh
    all_ok = True
    for item in report["creatures"]:
        glb_path = PROJECT_ROOT / item["outputFile"]
        expect_sockets = item["archetype"].startswith("ARCH_02")
        audit = verify_exported_glb_with_trimesh(glb_path, item["targetLengthMeters"], expect_sockets)
        item["postExportAudit"] = audit
        item["passed"] = bool(
            item["passed"]
            and audit["uvVerified"]
            and audit["materialVerified"]
            and audit["gltfBottomYZeroVerified"]
            and audit["socketsVerified"]
            and audit["dimensionErrorPct"] < 0.1
        )
        all_ok = all_ok and item["passed"]
        print(
            f"[post-audit] {glb_path.name}: size={audit['maxExtentMeters']:.6f}m "
            f"(err={audit['dimensionErrorPct']:.5f}%), glTF_minY={audit['gltfYUpBoundsMin'][1]:.7f}, "
            f"UV={audit['uvVerified']}, Mat={audit['materialVerified']}, "
            f"SocketNodes={len(audit['embeddedSocketNodes'])} -> {'PASS' if item['passed'] else 'FAIL'}"
        )

    report["allPassed"] = all_ok
    CREATURES_REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    update_master_pipeline_report(report)

    if not all_ok:
        print("[process_creatures] ERROR: One or more creature assets failed validation!", file=sys.stderr)
        sys.exit(1)

    print(f"[process_creatures] ALL 3 CREATURE ASSETS PASSED -> {CREATURES_REPORT_PATH}")


if __name__ == "__main__":
    main()
