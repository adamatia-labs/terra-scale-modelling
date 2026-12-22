#!/usr/bin/env python3
"""
Step 2.1: Prepare raw 3D creature scan test assets in raw_assets/creatures/
  1. Checks if user-provided .glb/.obj files already exist in raw_assets/creatures/.
  2. Downloads CC0 Khronos glTF-Sample-Assets Fox.glb for macro_butterfly_or_fox (0.60 m).
  3. Invokes Blender headless to synthesize high-density (>24k~32k tris) UV-mapped &
     PBR-textured raw scan-style test meshes at arbitrary non-normalized raw scan scales/offsets:
       - macro_butterfly_or_fox.glb : target 0.60 m  (ARCH_04, Hero budget <= 15,000 tris)
       - meso_ladybug.glb           : target 0.007 m (ARCH_02, Meso budget <= 6,000 tris)
       - micro_aphid.glb            : target 0.0018 m (ARCH_02, Micro budget <= 2,500 tris)
  4. Writes raw_assets/creatures/creature_manifest.json (Single Source of Truth).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_CREATURES_DIR = PROJECT_ROOT / "raw_assets" / "creatures"
BLENDER_HELPER = PROJECT_ROOT / "scripts" / "_blender_build_raw_creatures.py"

KHRONOS_FOX_URL = (
    "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/Fox/glTF-Binary/Fox.glb"
)


def find_blender() -> str | None:
    path_bin = shutil.which("blender")
    if path_bin:
        return path_bin
    mac_bin = Path("/Applications/Blender.app/Contents/MacOS/Blender")
    if mac_bin.exists():
        return str(mac_bin)
    return None


def main() -> None:
    RAW_CREATURES_DIR.mkdir(parents=True, exist_ok=True)
    cache_dir = RAW_CREATURES_DIR / "_downloads"
    cache_dir.mkdir(parents=True, exist_ok=True)

    target_files = [
        RAW_CREATURES_DIR / "macro_butterfly_or_fox.glb",
        RAW_CREATURES_DIR / "meso_ladybug.glb",
        RAW_CREATURES_DIR / "micro_aphid.glb",
    ]
    user_existing = [
        p for p in RAW_CREATURES_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".glb", ".obj"}
    ]
    if len(user_existing) >= 3 and all(p.exists() for p in target_files):
        print(f"[prepare_raw_creatures] Existing raw creature assets detected ({len(user_existing)} files); reusing.")
    else:
        fox_download = cache_dir / "Khronos_Fox_CC0.glb"
        if not fox_download.exists():
            print(f"[prepare_raw_creatures] Downloading CC0 Khronos Fox.glb -> {fox_download}")
            try:
                req = urllib.request.Request(KHRONOS_FOX_URL, headers={"User-Agent": "TerraScalePoC/1.0"})
                with urllib.request.urlopen(req, timeout=25) as resp:
                    fox_download.write_bytes(resp.read())
                print(f"[prepare_raw_creatures] Downloaded Fox.glb ({fox_download.stat().st_size:,} bytes)")
            except Exception as exc:
                print(f"[prepare_raw_creatures] Warning: Fox.glb download failed ({exc}); Blender will build fallback fox.")

        blender_bin = find_blender()
        if not blender_bin:
            raise RuntimeError("Blender not found; install Blender or run trimesh generator.")

        cmd = [
            blender_bin,
            "--background",
            "--python",
            str(BLENDER_HELPER),
            "--",
            str(RAW_CREATURES_DIR),
            str(fox_download) if fox_download.exists() else "",
        ]
        print(f"[prepare_raw_creatures] Running Blender raw scan generator: {' '.join(cmd)}")
        subprocess.run(cmd, check=True)

    manifest = {
        "schemaVersion": "1.0.0",
        "specReference": "docs/08_asset_data_pipeline_spec.md",
        "creatures": [
            {
                "id": "macro_butterfly_or_fox",
                "creatureID": "CR_16",
                "commonNameKR": "북극/붉은 여우 (Khronos CC0 Fox)",
                "scientificName": "Vulpes vulpes / lagopus",
                "archetype": "ARCH_04_QUADRUPED",
                "realLengthMeters": 0.60,
                "maxTrianglesBudget": 15000,
                "optimalScaleNotch": 1,
                "rawFile": "raw_assets/creatures/macro_butterfly_or_fox.glb",
                "outputFile": "public/processed/creatures/macro_butterfly_or_fox.glb",
                "sourceScan": {
                    "repository": "KhronosGroup/glTF-Sample-Assets (Fox.glb)",
                    "license": "CC0-1.0",
                },
                "modularRigConfig": {"legPairs": 2, "requiresArthropodSockets": False},
            },
            {
                "id": "meso_ladybug",
                "creatureID": "CR_04",
                "commonNameKR": "칠성무당벌레",
                "scientificName": "Coccinella septempunctata",
                "archetype": "ARCH_02_EXOSKELETON",
                "realLengthMeters": 0.007,
                "maxTrianglesBudget": 6000,
                "optimalScaleNotch": 4,
                "rawFile": "raw_assets/creatures/meso_ladybug.glb",
                "outputFile": "public/processed/creatures/meso_ladybug.glb",
                "sourceScan": {
                    "repository": "Procedural High-Density Photogrammetry Scan Sim (CC0)",
                    "license": "CC0-1.0",
                },
                "modularRigConfig": {
                    "legPairs": 3,
                    "hasWings": True,
                    "gaitPattern": "TRIPOD_STANDARD",
                    "requiresArthropodSockets": True,
                },
            },
            {
                "id": "micro_aphid",
                "creatureID": "CR_02",
                "commonNameKR": "줄기 진딧물",
                "scientificName": "Aphis rosae",
                "archetype": "ARCH_02_EXOSKELETON",
                "realLengthMeters": 0.0018,
                "maxTrianglesBudget": 2500,
                "optimalScaleNotch": 5,
                "rawFile": "raw_assets/creatures/micro_aphid.glb",
                "outputFile": "public/processed/creatures/micro_aphid.glb",
                "sourceScan": {
                    "repository": "Procedural High-Density EDOF Macro Scan Sim (CC0)",
                    "license": "CC0-1.0",
                },
                "modularRigConfig": {
                    "legPairs": 3,
                    "hasWings": False,
                    "gaitPattern": "TRIPOD_SLOW",
                    "requiresArthropodSockets": True,
                },
            },
        ],
    }
    manifest_path = RAW_CREATURES_DIR / "creature_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[prepare_raw_creatures] Wrote manifest -> {manifest_path}")


if __name__ == "__main__":
    main()
