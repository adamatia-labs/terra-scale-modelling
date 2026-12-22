#!/usr/bin/env python3
"""
Phase 1 Upgraded Headless 3D Creature Normalization Pipeline (scripts/process_creatures.py)
  - Supports `--target threejs | ue5 | both` (default: `both`).
  - Validates reflection symmetry alignment (`forwardAxisIsMaxExtent`), mirrored socket Z-height
    symmetry (`|Z_L - Z_R| / H <= 2.0%`), UV/material preservation, and UE5 `+X Forward, +Z Up`
    dual export (`public/processed/ue5_ready/`).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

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


def verify_exported_glb_with_trimesh(
    glb_path: Path, target_m: float, expect_sockets: bool, expected_forward_axis: int, expected_up_axis: int
) -> dict:
    scene = trimesh.load(glb_path, force="scene")
    dump = scene.to_geometry() if hasattr(scene, "to_geometry") else scene.dump(concatenate=True)
    bounds = dump.bounds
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
        "boundsMin": [round(float(x), 8) for x in bounds[0]],
        "boundsMax": [round(float(x), 8) for x in bounds[1]],
        "extents": [round(float(x), 8) for x in extents],
        "bottomZeroVerified": abs(float(bounds[0][expected_up_axis])) < 1e-5,
        "forwardAxisIsMaxExtent": bool(float(extents[expected_forward_axis]) >= max_ext - 1e-6),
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

    master["projectName"] = "TERRA SCALE — Pre-UE5 Pipeline & Simulation Sandbox Gate"
    master["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    master["creaturesPipeline"] = creatures_summary
    gates = master.setdefault("verificationGates", {})
    gates["socketSymmetryPass"] = bool(creatures_summary.get("socketSymmetryPass", False))
    gates["ue5ExportReady"] = bool(creatures_summary.get("ue5ExportReady", False))
    PIPELINE_REPORT_PATH.write_text(json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="TERRA SCALE Headless Creature Normalization Pipeline")
    parser.add_argument(
        "--target",
        choices=["threejs", "ue5", "both"],
        default="both",
        help="Target engine coordinate convention (threejs=+Y/Y-Up glTF, ue5=+X/Z-Up UE5, both=simultaneous)",
    )
    args = parser.parse_args()

    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(f"Missing creature manifest: {MANIFEST_PATH}")

    blender_bin = find_blender()
    if not blender_bin:
        raise RuntimeError("Blender binary not found.")

    cmd = [
        blender_bin,
        "--background",
        "--python",
        str(BLENDER_WORKER),
        "--",
        str(PROJECT_ROOT),
        str(MANIFEST_PATH),
        str(CREATURES_REPORT_PATH),
        args.target,
    ]
    print(f"[process_creatures] Launching headless Blender batch (--target {args.target}):")
    subprocess.run(cmd, check=True)

    report = json.loads(CREATURES_REPORT_PATH.read_text(encoding="utf-8"))

    all_ok = True
    for item in report["creatures"]:
        expect_sockets = item["archetype"].startswith("ARCH_02")

        if args.target in {"threejs", "both"}:
            # In glTF Y-Up space: Up = Y (axis 1), Forward = Z (axis 2, since Blender +Y -> glTF -Z)
            glb_three = PROJECT_ROOT / item["outputFile"]
            audit_three = verify_exported_glb_with_trimesh(
                glb_three, item["targetLengthMeters"], expect_sockets, expected_forward_axis=2, expected_up_axis=1
            )
            # Keep backward-compatible field names for HUD / existing parsers
            audit_three["gltfYUpBoundsMin"] = audit_three["boundsMin"]
            audit_three["gltfYUpBoundsMax"] = audit_three["boundsMax"]
            audit_three["gltfYUpExtents"] = audit_three["extents"]
            audit_three["gltfBottomYZeroVerified"] = audit_three["bottomZeroVerified"]
            item["postExportAudit"] = audit_three
            all_ok = all_ok and (
                audit_three["uvVerified"]
                and audit_three["materialVerified"]
                and audit_three["bottomZeroVerified"]
                and audit_three["forwardAxisIsMaxExtent"]
                and audit_three["socketsVerified"]
                and audit_three["dimensionErrorPct"] < 0.1
            )

        if args.target in {"ue5", "both"} and item.get("ue5Export"):
            # In UE5 Z-Up space (`export_yup=False`): Forward = X (axis 0), Up = Z (axis 2)
            glb_ue5 = PROJECT_ROOT / item["ue5Export"]["ue5File"]
            audit_ue5 = verify_exported_glb_with_trimesh(
                glb_ue5, item["targetLengthMeters"], expect_sockets, expected_forward_axis=0, expected_up_axis=2
            )
            item["ue5Export"]["postExportAudit"] = audit_ue5
            all_ok = all_ok and (
                audit_ue5["bottomZeroVerified"]
                and audit_ue5["forwardAxisIsMaxExtent"]
                and audit_ue5["socketsVerified"]
                and audit_ue5["dimensionErrorPct"] < 0.1
            )

        item["passed"] = bool(item["passed"] and all_ok)
        print(
            f"[post-audit] {item['id']}: fwdMax={item['forwardAxisIsMaxExtent']}, "
            f"sockSymMax={item['socketSymmetry']['maxZAsymmetryPctOfHeight']:.3f}% (<=2.0%), "
            f"ue5Ready={bool(item.get('ue5Export'))} -> {'PASS' if item['passed'] else 'FAIL'}"
        )

    report["allPassed"] = all_ok and report["socketSymmetryPass"]
    if args.target == "threejs" and (PROCESSED_DIR / "ue5_ready" / "ue5_creature_manifest.json").exists():
        report["ue5ExportReady"] = True

    CREATURES_REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    update_master_pipeline_report(report)

    if not report["allPassed"]:
        print("[process_creatures] ERROR: Phase 1 creature validation failed!", file=sys.stderr)
        sys.exit(1)

    print(
        f"[process_creatures] ALL CREATURES PASSED (--target {args.target}) | "
        f"socketSymmetryPass={report['socketSymmetryPass']} | ue5ExportReady={report['ue5ExportReady']}"
    )


if __name__ == "__main__":
    main()
