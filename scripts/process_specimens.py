#!/usr/bin/env python3
"""
Step 3 Orchestrator — Universal 5-Kingdom Specimen Preprocessor & Dual Bundle Packager
(`scripts/process_specimens.py`)

  1. Validates genuine 16-bit Displacement (`_H`) heightmap channels on photogrammetry rock/bark/flora
     specimens (verifying `uint16` / `int32` 16-bit depth & non-flat dynamic range, rejecting 8-bit AO swaps).
  2. Launches headless Blender (`scripts/_blender_process_specimens.py --mask-folded-legs`) inside
     `/tmp/terra_factory/` to process all 12+ specimens across `FAUNA`, `FLORA`, `FUNGI_MICROBE`, and `MINERAL_ROCK`.
  3. Audits every exported `.glb` in both `/tmp/terra_factory/out_web/` and `/tmp/terra_factory/out_ue5/`
     with `trimesh`.
  4. Updates `specimen_manifest.json` (`v2.1.0`) with processed web & UE5 paths, SHA-256 digests, and
     explicit centimeter `socketsCm` (`1 UU = 1 cm`), generates backward-compatible `creatures_report.json`
     and `ue5_creature_manifest.json`, and packages `/tmp/terra_factory/out_ue5/ue5_ready_bundle.zip`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image
import trimesh

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BLENDER_WORKER = PROJECT_ROOT / "scripts" / "_blender_process_specimens.py"


def find_blender() -> str:
    env_bin = os.environ.get("BLENDER_BIN", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin
    path_bin = shutil.which("blender")
    if path_bin:
        return path_bin
    mac_bin = Path("/Applications/Blender.app/Contents/MacOS/Blender")
    if mac_bin.exists():
        return str(mac_bin)
    raise RuntimeError("Headless Blender executable not found on PATH.")


def verify_and_stage_16bit_heightmaps(manifest: dict, out_ue5_dir: Path) -> dict[str, dict]:
    """Verify photogrammetry `_H` displacement maps are genuine 16-bit relief channels (never 8-bit AO)."""
    tex_dir = out_ue5_dir / "textures"
    tex_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict] = {}

    for spec in manifest.get("specimens", []):
        sid = spec["specimenId"]
        code = spec["creatureOrAssetCode"]
        h_raw = (spec.get("provenance") or {}).get("heightMap16BitRawPath")
        if not h_raw or not Path(h_raw).exists():
            continue

        img = Image.open(h_raw)
        arr = np.asarray(img)
        is_16bit_or_float = arr.dtype in (np.uint16, np.int32, np.float16, np.float32) or img.mode in ("I;16", "I", "F")
        dyn_range = float(np.percentile(arr, 99) - np.percentile(arr, 1))

        # Normalize & stage UE5 Nanite displacement 16-bit PNG (`T_<Code>_H_16bit.png`)
        if arr.dtype == np.uint16:
            u16 = arr
        else:
            af = arr.astype(np.float32)
            lo, hi = float(af.min()), float(max(af.max(), af.min() + 1e-6))
            u16 = np.clip((af - lo) / (hi - lo) * 65535.0, 0.0, 65535.0).astype(np.uint16)

        out_h = tex_dir / f"T_{code}_H_16bit.png"
        Image.fromarray(u16).save(out_h, format="PNG")

        results[sid] = {
            "sourceMode": img.mode,
            "sourceDtype": str(arr.dtype),
            "resolution": [int(img.width), int(img.height)],
            "dynamicRangeP99MinusP01": round(dyn_range, 3),
            "isGenuine16BitOrFloatDisplacement": bool(is_16bit_or_float and dyn_range > 100.0),
            "ue5HeightTexturePath": f"textures/{out_h.name}",
        }
    return results


def audit_glb_trimesh(glb_path: Path, target_m: float, up_axis: int, check_fwd_axis: int | None) -> dict:
    scene = trimesh.load(glb_path, force="scene")
    dump = scene.to_geometry() if hasattr(scene, "to_geometry") else scene.dump(concatenate=True)
    bounds = dump.bounds
    extents = bounds[1] - bounds[0]
    max_ext = float(extents.max())
    err_pct = abs(max_ext - target_m) / target_m * 100.0
    sha256_hex = hashlib.sha256(glb_path.read_bytes()).hexdigest()

    has_uv = any(
        getattr(getattr(g, "visual", None), "uv", None) is not None
        and len(getattr(g.visual, "uv", [])) > 0
        for g in scene.geometry.values()
    )
    node_names = set(scene.graph.nodes)
    fwd_ok = True if check_fwd_axis is None else bool(float(extents[check_fwd_axis]) >= max_ext - 1e-5)

    return {
        "fileSizeBytes": glb_path.stat().st_size,
        "sha256": sha256_hex,
        "vertices": int(len(dump.vertices)),
        "triangles": int(len(dump.faces)),
        "extents": [round(float(x), 8) for x in extents],
        "bottomZeroVerified": abs(float(bounds[0][up_axis])) < 1e-4,
        "forwardAxisIsMaxExtent": fwd_ok,
        "dimensionErrorPct": round(err_pct, 6),
        "uvVerified": has_uv,
        "hasDripTipSocket": "Socket_DripTip" in node_names,
    }


def package_ue5_ready_bundle_zip(out_ue5_dir: Path) -> dict:
    zip_path = out_ue5_dir / "ue5_ready_bundle.zip"
    zip_path.unlink(missing_ok=True)
    file_count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fp in sorted(out_ue5_dir.rglob("*")):
            if not fp.is_file() or fp == zip_path:
                continue
            rel = fp.relative_to(out_ue5_dir).as_posix()
            zf.write(fp, arcname=rel)
            file_count += 1
    return {
        "bundleZipPath": str(zip_path),
        "bundleSizeBytes": zip_path.stat().st_size,
        "bundledFileCount": file_count,
        "sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="TERRA SCALE v2.1 5-Kingdom Specimen Processor")
    parser.add_argument(
        "--factory-root",
        default=os.environ.get("TERRA_FACTORY_TMP", "/tmp/terra_factory"),
        help="Ephemeral factory root directory",
    )
    parser.add_argument(
        "--mask-folded-legs",
        action="store_true",
        default=True,
        help="Mask & cleanly cap tucked ventral dried legs on museum arthropod scans (default: enabled)",
    )
    args = parser.parse_args()

    factory_root = Path(args.factory_root)
    work_dir = factory_root / "work"
    out_web_dir = factory_root / "out_web"
    out_ue5_dir = factory_root / "out_ue5"
    manifest_path = work_dir / "specimen_manifest.json"
    blender_report_path = work_dir / "specimens_blender_report.json"

    if not manifest_path.exists():
        raise FileNotFoundError(f"Run scripts/bind_specimen_metadata.py first: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    heightmap_audits = verify_and_stage_16bit_heightmaps(manifest, out_ue5_dir)

    blender_bin = find_blender()
    cmd = [
        blender_bin,
        "--background",
        "--python-exit-code",
        "1",
        "--python",
        str(BLENDER_WORKER),
        "--",
        str(manifest_path),
        str(out_web_dir),
        str(out_ue5_dir),
        str(blender_report_path),
    ]
    if args.mask_folded_legs:
        cmd.append("--mask-folded-legs")

    print(f"[process_specimens] Launching headless Blender 5-Kingdom batch ({len(manifest['specimens'])} specimens)...")
    subprocess.run(cmd, check=True)

    b_report = json.loads(blender_report_path.read_text(encoding="utf-8"))
    by_id = {r["specimenId"]: r for r in b_report["specimens"]}

    all_audit_ok = True
    legacy_creatures_list = []
    ue5_da_rows = []

    for spec in manifest["specimens"]:
        sid = spec["specimenId"]
        res = by_id[sid]
        target_m = float(spec["physicalMetrics"]["targetExtentMeters"])
        is_bilateral = spec["domain"] == "FAUNA" and spec["archetype"].startswith(("ARCH_02", "ARCH_03", "ARCH_04"))

        web_glb = out_web_dir / res["webOutput"]["glbRelativePath"]
        ue5_glb = out_ue5_dir / res["ue5Export"]["ue5RelativePath"]

        audit_web = audit_glb_trimesh(web_glb, target_m, up_axis=1, check_fwd_axis=2 if is_bilateral else None)
        audit_ue5 = audit_glb_trimesh(ue5_glb, target_m, up_axis=2, check_fwd_axis=0 if is_bilateral else None)

        res["webOutput"]["postExportAudit"] = audit_web
        res["ue5Export"]["postExportAudit"] = audit_ue5
        if sid in heightmap_audits:
            res["heightMap16BitAudit"] = heightmap_audits[sid]
            all_audit_ok = all_audit_ok and heightmap_audits[sid]["isGenuine16BitOrFloatDisplacement"]

        item_ok = (
            res["passed"]
            and audit_web["bottomZeroVerified"]
            and audit_web["uvVerified"]
            and audit_web["dimensionErrorPct"] < 0.1
            and audit_ue5["bottomZeroVerified"]
            and audit_ue5["forwardAxisIsMaxExtent"]
            and audit_ue5["dimensionErrorPct"] < 0.1
            and (not spec["physicalMetrics"].get("tagStalactiteDripTip") or (audit_web["hasDripTipSocket"] and audit_ue5["hasDripTipSocket"]))
        )
        res["passed"] = item_ok
        all_audit_ok = all_audit_ok and item_ok

        # Enrich `specimen_manifest.json` (`v2.1.0`) directly with dual output paths, SHA-256 & socketsCm
        spec["outputs"] = {
            "webGlbPath": f"./{res['webOutput']['glbRelativePath']}",
            "webGlbSha256": audit_web["sha256"],
            "webTriangles": audit_web["triangles"],
            "ue5GlbPath": res["ue5Export"]["ue5RelativePath"],
            "ue5GlbSha256": audit_ue5["sha256"],
            "ue5GlbBytes": audit_ue5["fileSizeBytes"],
            "ue5MeshUnit": "meters (Interchange auto x100 -> cm)",
            "ue5HeightMap16BitPath": (heightmap_audits.get(sid) or {}).get("ue5HeightTexturePath"),
            "socketsCm": res["socketsCm"],
            "socketsCmUnit": "centimeters (1 UU = 1 cm direct assignment; DO NOT multiply by 100)",
        }

        ue5_da_rows.append(
            {
                "rowName": spec["creatureOrAssetCode"],
                "specimenId": sid,
                "domain": spec["domain"],
                "commonNameKR": spec["commonNameKR"],
                "scientificName": spec["scientificName"],
                "chemicalFormula": spec.get("chemicalFormula"),
                "archetype": spec["archetype"],
                "optimalNotchMin": spec["opticalFocus"]["optimalNotchMin"],
                "optimalNotchMax": spec["opticalFocus"]["optimalNotchMax"],
                "recommendedOpticalZoom": spec["opticalFocus"].get("recommendedOpticalZoom", 1.0),
                "focusPriorityTier": spec["opticalFocus"]["focusPriorityTier"],
                "silenceAfterDiscovery": spec["opticalFocus"]["silenceAfterDiscovery"],
                "unlocksHousingMaterial": spec["gameplayBinding"]["unlocksHousingMaterial"],
                "meshPath": res["ue5Export"]["ue5RelativePath"],
                "meshSha256": audit_ue5["sha256"],
                "coordinateConvention": "UE5_LH_X_FORWARD_Z_UP",
                "meshUnitSystem": "meters (Interchange x100 -> cm)",
                "realExtentMeters": target_m,
                "realExtentCentimeters": round(target_m * 100.0, 5),
                "triangleCountLOD0": audit_ue5["triangles"],
                "socketsCm": res["socketsCm"],
                "socketsUnitSystem": "centimeters (1 UU = 1 cm direct assignment)",
            }
        )

        if res.get("legacyAliasId"):
            legacy_creatures_list.append(
                {
                    "id": res["legacyAliasId"],
                    "creatureID": res["code"],
                    "specimenId": sid,
                    "commonNameKR": res["commonNameKR"],
                    "scientificName": res["scientificName"],
                    "archetype": res["archetype"],
                    "targetLengthMeters": target_m,
                    "actualMaxExtentMeters": res["actualMaxExtentMeters"],
                    "dimensionErrorPct": res["dimensionErrorPct"],
                    "forwardAxisIsMaxExtent": res["forwardAxisIsMaxExtent"],
                    "foldedLegMasking": res["foldedLegMasking"],
                    "socketSymmetry": res["socketSymmetry"],
                    "sockets": res["sockets"],
                    "before": res["before"],
                    "after": res["after"],
                    "postExportAudit": audit_web,
                    "passed": res["passed"],
                }
            )

    b_report["allPassed"] = all_audit_ok and b_report["socketSymmetryPass"] and b_report["ue5ExportReady"]
    b_report["heightMap16BitVerifiedCount"] = len(heightmap_audits)

    # Save updated v2.1.0 `specimen_manifest.json` across work, out_web, and out_ue5
    for dst in (
        work_dir / "specimen_manifest.json",
        out_web_dir / "processed" / "specimen_manifest.json",
        out_ue5_dir / "specimen_manifest.json",
    ):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Save UE5 `DA_CreatureSpec` / `DA_SpecimenSpec` manifest
    ue5_manifest = {
        "schemaVersion": "2.2.0",
        "dataAssetTarget": "DA_UniversalSpecimenSpec",
        "engineVersion": "Unreal Engine 5.4+",
        "coordinateSystem": "+X Forward, +Y Right, +Z Up",
        "meshUnitRule": "GLB vertex positions are in METERS (UE5 Interchange converts 1m -> 100cm automatically).",
        "socketUnitRule": "socketsCm values are ALREADY in CENTIMETERS (1 UU = 1 cm). Assign directly without x100.",
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "rows": ue5_da_rows,
    }
    for ue5_m_dst in (
        out_ue5_dir / "ue5_creature_manifest.json",
        out_web_dir / "processed" / "ue5_ready" / "ue5_creature_manifest.json",
    ):
        ue5_m_dst.parent.mkdir(parents=True, exist_ok=True)
        ue5_m_dst.write_text(json.dumps(ue5_manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Save backward-compatible `creatures_report.json` & merge into `pipeline_report.json`
    creatures_compat = {
        "pipelineTool": b_report["pipelineTool"],
        "blenderVersion": b_report["blenderVersion"],
        "maskFoldedLegsEnabled": b_report["maskFoldedLegsEnabled"],
        "socketSymmetryPass": b_report["socketSymmetryPass"],
        "ue5ExportReady": b_report["ue5ExportReady"],
        "allPassed": b_report["allPassed"],
        "universalSpecimenCount": len(b_report["specimens"]),
        "heightMap16BitVerifiedCount": len(heightmap_audits),
        "creatures": legacy_creatures_list,
        "allSpecimens": b_report["specimens"],
    }
    c_rep_dst = out_web_dir / "processed" / "creatures" / "creatures_report.json"
    c_rep_dst.parent.mkdir(parents=True, exist_ok=True)
    c_rep_dst.write_text(json.dumps(creatures_compat, indent=2, ensure_ascii=False), encoding="utf-8")

    bundle_info = package_ue5_ready_bundle_zip(out_ue5_dir)
    creatures_compat["ue5BundleZip"] = bundle_info

    pipe_rep_path = out_web_dir / "processed" / "pipeline_report.json"
    master: dict = {}
    if pipe_rep_path.exists():
        try:
            master = json.loads(pipe_rep_path.read_text(encoding="utf-8"))
        except Exception:
            master = {}
    master["creaturesPipeline"] = creatures_compat
    master["specimensPipeline"] = b_report
    master["ue5ReleaseBundle"] = bundle_info
    pipe_rep_path.parent.mkdir(parents=True, exist_ok=True)
    pipe_rep_path.write_text(json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8")

    if not b_report["allPassed"]:
        print("[process_specimens] ERROR: 5-Kingdom specimen processing failed!", file=sys.stderr)
        sys.exit(1)

    print(
        f"[process_specimens] ALL {len(b_report['specimens'])} SPECIMENS PASSED | "
        f"16-bit _H verified={len(heightmap_audits)} | "
        f"UE5 bundle={bundle_info['bundleSizeBytes'] / (1024 * 1024):.2f} MiB ({bundle_info['bundledFileCount']} files)"
    )


if __name__ == "__main__":
    main()
