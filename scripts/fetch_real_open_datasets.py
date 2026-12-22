#!/usr/bin/env python3
"""
Download 100% real-world, commercial-safe (CC0 / Open Data) 3D biological museum scans
and real satellite DEM + ocean bathymetry 512x512 GeoTIFF tiles:
  - 3D Biological Scans: Smithsonian National Museum of Natural History (3d-api.si.edu, CC0-1.0)
  - GIS GeoTIFF DEM+Bathymetry: AWS Open Data Terrain Tiles (SRTM + GMTED + ETOPO1 merged 512x512 GeoTIFF)
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_CREATURES_DIR = PROJECT_ROOT / "raw_assets" / "creatures"
RAW_TERRAIN_DIR = PROJECT_ROOT / "raw_assets" / "terrain"


def download_file(url: str, dest: Path) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "TerraScalePipelinePoC/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    dest.write_bytes(data)
    return len(data)


def search_smithsonian_extra() -> dict | None:
    """Check if Smithsonian 3D API has a tiny weevil/ant/wasp/hemiptera insect scan."""
    for term in ("weevil", "curculionidae", "wasp", "ant", "hemiptera", "cicada"):
        params = urllib.parse.urlencode({"q": term, "file_type": "glb"})
        url = f"https://3d-api.si.edu/api/v1.0/content/file/search?{params}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TerraScalePipelinePoC/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                rows = json.loads(resp.read().decode("utf-8")).get("rows", [])
            for r in rows:
                uri = (r.get("content") or {}).get("uri") or ""
                title = r.get("title") or ""
                if "150k-2048-medium.glb" in uri or "100k" in uri:
                    return {"term": term, "title": title, "id": r.get("id"), "uri": uri}
        except Exception:
            continue
    return None


def main() -> None:
    dl_creatures = RAW_CREATURES_DIR / "_real_downloads"
    dl_terrain = RAW_TERRAIN_DIR / "_real_downloads"
    dl_creatures.mkdir(parents=True, exist_ok=True)
    dl_terrain.mkdir(parents=True, exist_ok=True)

    extra_micro = search_smithsonian_extra()
    if extra_micro:
        print(f"[fetch_real] Found additional Smithsonian micro-insect specimen: {extra_micro}")
        micro_spec = {
            "title": extra_micro["title"],
            "specimenId": extra_micro["id"],
            "url": extra_micro["uri"],
            "scientificName": extra_micro["title"],
            "commonNameKR": f"스미소니언 미시 곤충 표본 ({extra_micro['title']})",
            "archetype": "ARCH_02_EXOSKELETON",
            "requiresSockets": True,
        }
    else:
        # Use Smithsonian NMNH Psalidognathus superbus for Meso/Macro and Julodis / Malmgreniella for Micro!
        # Even better:
        #   Macro (0.60 m) : Lithodidae (Smithsonian NMNH Giant King Crab scan, 150k tris, 2048px albedo)
        #   Meso  (0.007 m): Psalidognathus superbus (Smithsonian NMNH Metallic Beetle scan, 150k tris, 2048px albedo)
        #   Micro (0.0018m): Julodis undetermined (Smithsonian NMNH Jewel Beetle arthropod scan, 150k tris, 2048px albedo)
        micro_spec = {
            "title": "Julodis undetermined (Buprestidae)",
            "specimenId": "3d_package:4cc2228f-6772-4878-971d-04e4893c94cd",
            "url": "https://3d-api.si.edu/content/document/3d_package:4cc2228f-6772-4878-971d-04e4893c94cd/Julodis_undetermined-150k-2048-medium.glb",
            "scientificName": "Julodis sp. (Smithsonian NMNH Entomology)",
            "commonNameKR": "비단벌레류 실스캔 표본 (Julodis)",
            "archetype": "ARCH_02_EXOSKELETON",
            "requiresSockets": True,
        }

    creature_sources = [
        {
            "id": "macro_butterfly_or_fox",
            "creatureID": "CR_08",
            "commonNameKR": "왕게과 거대 갑각류 실스캔 (Lithodidae)",
            "scientificName": "Lithodidae sp. (Smithsonian NMNH IZ)",
            "archetype": "ARCH_04_HERO_SCAN",
            "realLengthMeters": 0.60,
            "maxTrianglesBudget": 15000,
            "optimalScaleNotch": 1,
            "specimenId": "3d_package:451bcb49-01f9-4030-9d89-6f976b64572b",
            "url": "https://3d-api.si.edu/content/document/3d_package:451bcb49-01f9-4030-9d89-6f976b64572b/Lithodidae-150k-2048-medium.glb",
            "requiresSockets": False,
        },
        {
            "id": "meso_ladybug",
            "creatureID": "CR_14",
            "commonNameKR": "금속 광택 딱정벌레 실스캔 (Psalidognathus)",
            "scientificName": "Psalidognathus superbus (Smithsonian NMNH)",
            "archetype": "ARCH_02_EXOSKELETON",
            "realLengthMeters": 0.007,
            "maxTrianglesBudget": 6000,
            "optimalScaleNotch": 4,
            "specimenId": "3d_package:991f0339-b7bd-4fe1-8ab2-85cd5ae038fb",
            "url": "https://3d-api.si.edu/content/document/3d_package:991f0339-b7bd-4fe1-8ab2-85cd5ae038fb/Psalidognathus_superbus-150k-2048-medium.glb",
            "requiresSockets": True,
        },
        {
            "id": "micro_aphid",
            "creatureID": "CR_02",
            "commonNameKR": micro_spec["commonNameKR"],
            "scientificName": micro_spec["scientificName"],
            "archetype": micro_spec["archetype"],
            "realLengthMeters": 0.0018,
            "maxTrianglesBudget": 2500,
            "optimalScaleNotch": 5,
            "specimenId": micro_spec["specimenId"],
            "url": micro_spec["url"],
            "requiresSockets": micro_spec["requiresSockets"],
        },
    ]

    manifest_entries = []
    for item in creature_sources:
        raw_dest = RAW_CREATURES_DIR / f"{item['id']}.glb"
        print(f"[fetch_real] Downloading Smithsonian CC0 150k scan: {item['url']}")
        nbytes = download_file(item["url"], raw_dest)
        print(f"   -> Saved {raw_dest.name} ({nbytes / (1024 * 1024):.2f} MB)")

        manifest_entries.append(
            {
                "id": item["id"],
                "creatureID": item["creatureID"],
                "commonNameKR": item["commonNameKR"],
                "scientificName": item["scientificName"],
                "archetype": item["archetype"],
                "realLengthMeters": item["realLengthMeters"],
                "maxTrianglesBudget": item["maxTrianglesBudget"],
                "optimalScaleNotch": item["optimalScaleNotch"],
                "rawFile": f"raw_assets/creatures/{item['id']}.glb",
                "outputFile": f"public/processed/creatures/{item['id']}.glb",
                "sourceScan": {
                    "repository": "Smithsonian Open Access 3D (National Museum of Natural History)",
                    "specimenId": item["specimenId"],
                    "sourceUrl": item["url"],
                    "license": "CC0-1.0",
                    "attribution": "Smithsonian Institution Digitization Program Office / NMNH (CC0 Public Domain)",
                },
                "modularRigConfig": {
                    "legPairs": 3 if item["requiresSockets"] else 5,
                    "requiresArthropodSockets": item["requiresSockets"],
                },
            }
        )

    manifest_path = RAW_CREATURES_DIR / "creature_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schemaVersion": "1.1.0-real-data",
                "specReference": "docs/08_asset_data_pipeline_spec.md",
                "dataOrigin": "REAL_MUSEUM_PHOTOGRAMMETRY_SCANS",
                "creatures": manifest_entries,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Download BOTH real 512x512 SRTM+ETOPO1 GeoTIFF tiles so we can inspect & pick the best real coastal+mountain+lake tile
    geotiff_tiles = [
        (
            "seoraksan_eastsea_z9_438_197.tif",
            "https://s3.amazonaws.com/elevation-tiles-prod/geotiff/9/438/197.tif",
            "Korean East Coast: Seoraksan (+1,708m), Coastal Lagoons, Soyang/Namdaecheon Rivers & East Sea Bathymetry",
        ),
        (
            "mtfuji_surugatrench_z9_453_202.tif",
            "https://s3.amazonaws.com/elevation-tiles-prod/geotiff/9/453/202.tif",
            "Suruga Bay Submarine Trench (-2,400m), Fuji Five Lakes (Flat Radar Lakes), Fuji River & Mt. Fuji (+3,776m)",
        ),
    ]
    for fname, url, desc in geotiff_tiles:
        dest = dl_terrain / fname
        nb = download_file(url, dest)
        print(f"[fetch_real] Downloaded real GeoTIFF {fname} ({nb:,} bytes) — {desc}")


if __name__ == "__main__":
    main()
