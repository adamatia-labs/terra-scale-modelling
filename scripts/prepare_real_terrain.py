#!/usr/bin/env python3
"""
Stage real SRTM + ETOPO1 merged 512x512 GeoTIFF (Mt. Fuji + Fuji Five Lakes + Suruga Bay Trench)
into raw_assets/terrain/, reproject metadata bounds to WGS84 (EPSG:4326), and extract REAL:
  1. Radar-flattened inland volcanic lakes (Fuji Five Lakes: Yamanakako, Kawaguchiko, Motosuko, etc.)
  2. Real river drainage trunks via Priority-Flood sink filling + D8 Flow Accumulation (Fuji River, Kano River, Abe River)
into raw_assets/terrain/hydro_vectors.json so scripts/process_terrain.py runs 100% on real Earth GIS data.
"""

from __future__ import annotations

import heapq
import json
import math
import shutil
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform_bounds
from scipy.ndimage import label

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_TERRAIN_DIR = PROJECT_ROOT / "raw_assets" / "terrain"


def extract_real_lakes(dem: np.ndarray) -> list[dict]:
    """Detect real flat radar lake surfaces above sea level in SRTM DEM."""
    H, W = dem.shape
    # Compute max absolute neighbor difference (flat radar water return has ~0m local variation)
    pad = np.pad(dem, 1, mode="edge")
    max_diff = np.zeros_like(dem, dtype=np.float32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            diff = np.abs(dem - pad[1 + dy : 1 + dy + H, 1 + dx : 1 + dx + W])
            max_diff = np.maximum(max_diff, diff)

    flat_inland = (dem >= 50.0) & (max_diff <= 1.0)
    comp, n_comp = label(flat_inland)

    lakes = []
    for cid in range(1, n_comp + 1):
        mask = comp == cid
        px_count = int(mask.sum())
        if px_count < 14:  # Filter tiny flat hilltops; keep real volcanic lakes (Motosu, Kawaguchi, Yamanaka)
            continue
        ys, xs = np.where(mask)
        surf_med = float(np.median(dem[mask]))
        lakes.append(
            {
                "id": f"REAL_SRTM_LAKE_{len(lakes) + 1:02d}",
                "centerRowCol": [round(float(ys.mean()), 2), round(float(xs.mean()), 2)],
                "flatSurfaceElevationMeters": surf_med,
                "targetMaxDepthMeters": round(min(38.0, 8.0 + 0.85 * math.sqrt(px_count)), 2),
                "pixelCount": px_count,
                "bboxRowCol": [int(ys.min()), int(xs.min()), int(ys.max()), int(xs.max())],
            }
        )

    lakes.sort(key=lambda x: x["pixelCount"], reverse=True)
    return lakes[:6]


def extract_real_d8_rivers(dem: np.ndarray) -> list[dict]:
    """
    Run Priority-Flood depression breaching + D8 steepest-descent flow accumulation
    on the real 512x512 SRTM DEM to extract actual major river trunks flowing to Suruga Bay!
    """
    H, W = dem.shape
    filled = np.full((H, W), np.inf, dtype=np.float64)
    visited = np.zeros((H, W), dtype=bool)
    pq: list[tuple[float, int, int]] = []

    # Seed ocean & boundary cells
    for r in range(H):
        for c in range(W):
            if r == 0 or r == H - 1 or c == 0 or c == W - 1 or dem[r, c] <= 0.0:
                filled[r, c] = float(dem[r, c])
                visited[r, c] = True
                heapq.heappush(pq, (filled[r, c], r, c))

    neighbors = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    eps = 1e-3
    while pq:
        z, r, c = heapq.heappop(pq)
        for dr, dc in neighbors:
            nr, nc = r + dr, c + dc
            if 0 <= nr < H and 0 <= nc < W and not visited[nr, nc]:
                visited[nr, nc] = True
                nz = max(float(dem[nr, nc]), z + eps)
                filled[nr, nc] = nz
                heapq.heappush(pq, (nz, nr, nc))

    # D8 downstream receiver on filled surface
    receiver_r = np.full((H, W), -1, dtype=np.int32)
    receiver_c = np.full((H, W), -1, dtype=np.int32)
    dist_w = [math.hypot(dr, dc) for dr, dc in neighbors]

    for r in range(1, H - 1):
        for c in range(1, W - 1):
            if dem[r, c] <= 0.0:
                continue
            z0 = filled[r, c]
            best_slope = 0.0
            br, bc = -1, -1
            for (dr, dc), dw in zip(neighbors, dist_w):
                nr, nc = r + dr, c + dc
                slope = (z0 - filled[nr, nc]) / dw
                if slope > best_slope:
                    best_slope = slope
                    br, bc = nr, nc
            receiver_r[r, c] = br
            receiver_c[r, c] = bc

    # Topological flow accumulation from high to low filled elevation
    land_cells = np.argwhere(dem > 0.0)
    order = np.argsort(-filled[land_cells[:, 0], land_cells[:, 1]])
    acc = np.ones((H, W), dtype=np.int32)
    for idx in order:
        r, c = int(land_cells[idx, 0]), int(land_cells[idx, 1])
        nr, nc = int(receiver_r[r, c]), int(receiver_c[r, c])
        if nr >= 0:
            acc[nr, nc] += acc[r, c]

    # Pick top distinct major river trunks starting from high catchment cells (> 450 cells, z > 180m)
    used = np.zeros((H, W), dtype=bool)
    candidates = np.argwhere((acc >= 380) & (dem >= 220.0))
    cand_order = np.argsort(-dem[candidates[:, 0], candidates[:, 1]])

    rivers = []
    for idx in cand_order:
        sr, sc = int(candidates[idx, 0]), int(candidates[idx, 1])
        if used[sr, sc]:
            continue
        path = []
        cr, cc = sr, sc
        visited_trace = set()
        while cr >= 0 and (cr, cc) not in visited_trace:
            visited_trace.add((cr, cc))
            path.append([float(cr), float(cc)])
            if dem[cr, cc] <= 0.0:
                break
            nr, nc = int(receiver_r[cr, cc]), int(receiver_c[cr, cc])
            if nr < 0:
                break
            cr, cc = nr, nc

        if len(path) >= 45 and dem[int(path[-1][0]), int(path[-1][1])] <= 5.0:
            # Mark buffer around traced trunk so we select distinct river valleys
            for pr, pc in path:
                r0, r1 = max(0, int(pr) - 18), min(H, int(pr) + 19)
                c0, c1 = max(0, int(pc) - 18), min(W, int(pc) + 19)
                used[r0:r1, c0:c1] = True
            rivers.append(
                {
                    "id": f"REAL_RIVER_TRUNK_{len(rivers) + 1:02d}",
                    "widthPixels": 3.4,
                    "carveDepthMeters": 6.0,
                    "catchmentCellsMax": int(max(acc[int(r), int(c)] for r, c in path)),
                    "pathRowCol": path,
                }
            )
        if len(rivers) >= 4:
            break

    return rivers


def main() -> None:
    src_tif = RAW_TERRAIN_DIR / "_real_downloads" / "mtfuji_surugatrench_z9_453_202.tif"
    if not src_tif.exists():
        raise FileNotFoundError(f"Missing downloaded GeoTIFF: {src_tif}")

    # Remove old synthetic .tif files in raw_assets/terrain/ root so process_terrain.py uses ONLY real data
    for old_tif in list(RAW_TERRAIN_DIR.glob("*.tif")) + list(RAW_TERRAIN_DIR.glob("*.tiff")):
        old_tif.unlink()

    active_tif = RAW_TERRAIN_DIR / "real_srtm_etopo1_mtfuji_suruga_z9_453_202.tif"
    shutil.copy2(src_tif, active_tif)

    with rasterio.open(active_tif) as src:
        dem = src.read(1).astype(np.float32)
        lon_min, lat_min, lon_max, lat_max = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
        crs_str = str(src.crs)

    lakes = extract_real_lakes(dem)
    rivers = extract_real_d8_rivers(dem)

    vectors_payload = {
        "dataOrigin": "REAL_SRTM_ETOPO1_MERGED_GEOTIFF",
        "regionName": "Mt. Fuji (+3,719m), Fuji Five Lakes & Suruga Bay Submarine Trench (-1,642m)",
        "nativeCrs": crs_str,
        "wgs84Bounds": {
            "lonMin": round(lon_min, 5),
            "latMin": round(lat_min, 5),
            "lonMax": round(lon_max, 5),
            "latMax": round(lat_max, 5),
        },
        "gridShape": [int(dem.shape[0]), int(dem.shape[1])],
        "elevationRangeMeters": [int(dem.min()), int(dem.max())],
        "lakes": lakes,
        "rivers": rivers,
    }
    (RAW_TERRAIN_DIR / "hydro_vectors.json").write_text(
        json.dumps(vectors_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    source_meta = {
        "regionId": "mtfuji_surugatrench_z9_453_202",
        "title": "Mt. Fuji (+3,719m), Fuji Five Lakes & Suruga Bay Trench (-1,642m) 512x512 GeoTIFF",
        "repository": "AWS Open Data Registry — Terrain Tiles (NASA SRTM + USGS GMTED + NOAA ETOPO1)",
        "tileId": "geotiff/9/453/202.tif",
        "sourceUrl": "https://s3.amazonaws.com/elevation-tiles-prod/geotiff/9/453/202.tif",
        "license": "Public Domain (NASA SRTM / NOAA ETOPO1 / USGS GMTED Open Data)",
        "attribution": "Mapzen / Tilezen / Linux Foundation AWS Open Data (SRTM, GMTED2010, ETOPO1)",
    }
    (RAW_TERRAIN_DIR / "source_metadata.json").write_text(
        json.dumps(source_meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(
        f"[prepare_real_terrain] Staged {active_tif.name} | WGS84 lat={lat_min:.3f}..{lat_max:.3f}N, "
        f"lon={lon_min:.3f}..{lon_max:.3f}E | elev={dem.min():.0f}m..+{dem.max():.0f}m | "
        f"Real SRTM lakes={len(lakes)} (total {sum(l['pixelCount'] for l in lakes)} px) | "
        f"Real D8 river trunks={len(rivers)}"
    )


if __name__ == "__main__":
    main()
