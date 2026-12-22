#!/usr/bin/env python3
"""
Query real open scientific repositories for TERRA SCALE real-data pipeline integration:
  1. Smithsonian Open Access 3D API (https://3d-api.si.edu/api/v1.0/content/file/search) — CC0 museum 3D scans (.glb)
  2. Khronos glTF-Sample-Assets biological scans (MosquitoInAmber.glb, etc.)
  3. AWS Open Data Real SRTM + ETOPO1 Bathymetry 512x512 GeoTIFF tiles (Seoraksan/East Sea & Mt. Fuji/Suruga Trench)
"""

from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def latlon_to_tile(lat_deg: float, lon_deg: float, zoom: int) -> tuple[int, int]:
    lat_rad = math.radians(lat_deg)
    n = 2 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return xtile, ytile


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "TerraScalePipelinePoC/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_smithsonian_glb(query: str, max_rows: int = 8) -> list[dict]:
    params = urllib.parse.urlencode({"q": query, "file_type": "glb"})
    url = f"https://3d-api.si.edu/api/v1.0/content/file/search?{params}"
    data = fetch_json(url)
    rows = data.get("rows", [])
    hits = []
    for r in rows[:max_rows]:
        title = r.get("title", "")
        content = r.get("content", {})
        uri = content.get("uri") or r.get("uri") or ""
        usage = r.get("usage", {}) or content.get("usage", {})
        qual = content.get("file_quality") or r.get("file_quality") or ""
        size = content.get("size") or ""
        hits.append(
            {
                "query": query,
                "id": r.get("id"),
                "title": title,
                "quality": qual,
                "uri": uri,
                "size": size,
                "rawKeys": list(r.keys()),
                "contentSample": content,
            }
        )
    return hits


def main() -> None:
    queries = ["beetle", "insect", "bee", "crab", "butterfly", "frog", "coral", "fox", "turtle", "shell"]
    all_hits = {}
    for q in queries:
        try:
            hits = search_smithsonian_glb(q, max_rows=5)
            all_hits[q] = hits
            print(f"[Smithsonian '{q}'] {len(hits)} hits")
            for h in hits[:3]:
                print(f"   - {h['title']} | quality={h['quality']} | uri={h['uri']}")
        except Exception as exc:
            print(f"[Smithsonian '{q}'] ERROR: {exc}")

    # Test real GeoTIFF tiles at z=9 (512x512 merged SRTM + ETOPO1 bathymetry)
    regions = [
        ("Seoraksan_EastSea_KR", 38.12, 128.58, 9),
        ("MtFuji_SurugaTrench_JP", 35.22, 138.68, 9),
    ]
    tile_results = []
    for name, lat, lon, z in regions:
        x, y = latlon_to_tile(lat, lon, z)
        url = f"https://s3.amazonaws.com/elevation-tiles-prod/geotiff/{z}/{x}/{y}.tif"
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "TerraScalePipelinePoC/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                clen = resp.headers.get("Content-Length")
                ctype = resp.headers.get("Content-Type")
                print(f"[GeoTIFF {name}] z={z}/{x}/{y} -> HTTP {resp.status}, type={ctype}, bytes={clen}, url={url}")
                tile_results.append({"name": name, "z": z, "x": x, "y": y, "url": url, "bytes": clen})
        except Exception as exc:
            print(f"[GeoTIFF {name}] ERROR: {exc}")

    out_debug = PROJECT_ROOT / "raw_assets" / "_discovery_results.json"
    out_debug.write_text(json.dumps({"smithsonian": all_hits, "geotiff": tile_results}, indent=2, ensure_ascii=False))
    print(f"Saved discovery dump -> {out_debug}")


if __name__ == "__main__":
    main()
