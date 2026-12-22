#!/usr/bin/env python3
"""
Step 2.2: Generate a realistic 16-bit 512x512 GeoTIFF DEM (-200m ~ +1500m)
modeling GEBCO bathymetry + continental topography, including:
  - A radar-flattened highland lake surface (+320m)
  - River vector polylines with realistic raw satellite DEM sill artifacts
  - Multi-latitude coverage (18N ~ 72N) for 4-biome climate/hydrology testing
"""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter

try:
    import rasterio
    from rasterio.transform import from_bounds
    HAS_RASTERIO = True
except ImportError:
    HAS_RASTERIO = False
    import tifffile


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_TERRAIN_DIR = PROJECT_ROOT / "raw_assets" / "terrain"


def fbm_noise(shape: tuple[int, int], rng: np.random.Generator, octaves: int = 6, ridge: bool = False) -> np.ndarray:
    """Multi-octave smooth fractal Brownian motion / ridged multifractal noise."""
    h, w = shape
    acc = np.zeros((h, w), dtype=np.float64)
    amp = 1.0
    total_amp = 0.0
    sigmas = [64.0, 32.0, 16.0, 8.0, 4.0, 2.0, 1.1][:octaves]
    for sigma in sigmas:
        raw = rng.standard_normal((h, w))
        layer = gaussian_filter(raw, sigma=sigma, mode="reflect")
        layer = (layer - layer.mean()) / (layer.std() + 1e-8)
        if ridge:
            layer = 1.0 - np.abs(layer)
            layer = layer ** 2
        acc += amp * layer
        total_amp += amp
        amp *= 0.52
    acc /= total_amp
    acc_min, acc_max = acc.min(), acc.max()
    return (acc - acc_min) / (acc_max - acc_min + 1e-12)


def generate_sample_dem(force: bool = False) -> dict:
    RAW_TERRAIN_DIR.mkdir(parents=True, exist_ok=True)
    existing_tifs = sorted(list(RAW_TERRAIN_DIR.glob("*.tif")) + list(RAW_TERRAIN_DIR.glob("*.tiff")))
    out_tif = RAW_TERRAIN_DIR / "sample_gebco_dem_512.tif"
    out_vectors = RAW_TERRAIN_DIR / "hydro_vectors.json"

    if existing_tifs and not force and out_vectors.exists():
        print(f"[generate_sample_dem] Found existing GeoTIFF: {existing_tifs[0]}")
        return {"dem_path": str(existing_tifs[0]), "vectors_path": str(out_vectors), "generated": False}

    H, W = 512, 512
    rng = np.random.default_rng(20260420)  # worldMasterSeed from 02_technical_tdd.md

    # Normalized coordinates: row 0 = North (72N), row H-1 = South (18N)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    ny = yy / (H - 1.0)  # 0 (North, 72N) -> 1 (South, 18N)
    nx = xx / (W - 1.0)  # 0 (West coast/ocean) -> 1 (East inland mountains/basin)

    base_fbm = fbm_noise((H, W), rng, octaves=6, ridge=False)
    ridge_fbm = fbm_noise((H, W), rng, octaves=6, ridge=True)
    detail_fbm = fbm_noise((H, W), rng, octaves=5, ridge=False)

    # Continental shelf & coastline along the West/Southwest (nx < ~0.26 + coastline wobble)
    coast_edge = 0.24 + 0.08 * np.sin(ny * np.pi * 2.3) + 0.06 * (base_fbm - 0.5)
    land_dist = nx - coast_edge  # negative = ocean, positive = land

    elev = np.zeros((H, W), dtype=np.float64)

    # 1. Ocean & Emerald Blue-Hole trench (-200m ~ 0m)
    ocean_mask = land_dist < 0.0
    ocean_depth = np.clip(-land_dist / 0.26, 0.0, 1.0)
    bathy = -25.0 - 135.0 * (ocean_depth ** 1.25) - 35.0 * detail_fbm
    # Blue-hole trench depression in western ocean
    bh_dist = np.hypot((nx - 0.10) / 0.06, (ny - 0.62) / 0.07)
    blue_hole = -75.0 * np.exp(-(bh_dist ** 2))
    elev[ocean_mask] = bathy[ocean_mask] + blue_hole[ocean_mask]

    # 2. Landmass (0m ~ +1500m)
    land_factor = np.clip(land_dist / 0.55, 0.0, 1.3) ** 0.78
    # Central-east mountain spine running N-S around nx ~ 0.66
    spine_dist = np.abs(nx - (0.66 + 0.07 * np.sin(ny * np.pi * 1.8)))
    mountain_spine = np.exp(-((spine_dist / 0.18) ** 2)) * (680.0 + 820.0 * ridge_fbm)

    # Northern Arctic plateau & fjord ridges (ny < 0.30)
    arctic_uplift = np.clip((0.32 - ny) / 0.32, 0.0, 1.0) * (240.0 + 380.0 * ridge_fbm)

    # Southern Rain-Shadow Red Desert plateau & canyon east of spine (ny > 0.62, nx > 0.45)
    desert_mask_weight = np.clip((ny - 0.58) / 0.35, 0.0, 1.0) * np.clip((nx - 0.42) / 0.35, 0.0, 1.0)
    canyon_cut = -110.0 * np.exp(-(((ny - (0.78 + 0.04 * np.sin(nx * 14.0))) / 0.035) ** 2)) * desert_mask_weight
    desert_dunes = desert_mask_weight * (160.0 + 130.0 * np.sin(nx * 38.0 + base_fbm * 4.0) * 0.35 + 150.0 * base_fbm)

    land_elev = (
        18.0
        + 360.0 * land_factor * base_fbm
        + mountain_spine * np.clip(land_dist / 0.12, 0.0, 1.0)
        + arctic_uplift * np.clip(land_dist / 0.10, 0.0, 1.0)
        + desert_dunes
        + canyon_cut
        + 45.0 * (detail_fbm - 0.5)
    )
    # Smooth coastal beach transition near land_dist == 0
    shore_blend = np.clip(land_dist / 0.045, 0.0, 1.0)
    land_elev = land_elev * shore_blend + (4.0 * shore_blend) * (1.0 - shore_blend)
    elev[~ocean_mask] = np.maximum(1.0, land_elev[~ocean_mask])

    # 3. Construct Highland/Temperate Lake Basin & flatten surface (simulating satellite radar DEM)
    lake_cy, lake_cx = 236.0, 248.0  # Mid-latitude temperate belt (~46N)
    angles = np.arctan2(yy - lake_cy, xx - lake_cx)
    radial_wobble = 1.0 + 0.22 * np.sin(3.0 * angles + 0.6) + 0.14 * np.cos(5.0 * angles - 0.4)
    lake_norm_r = np.hypot((yy - lake_cy) / 28.0, (xx - lake_cx) / 34.0) / radial_wobble
    lake_mask = lake_norm_r <= 1.0

    # Ensure surrounding valley bowl naturally cradles the lake at +320m
    lake_surface_elev = 320.0
    bowl_influence = np.exp(-((np.maximum(lake_norm_r - 0.85, 0.0) / 0.75) ** 2))
    rim_target = lake_surface_elev + 18.0 + 65.0 * np.clip(lake_norm_r - 1.0, 0.0, 1.5)
    elev = elev * (1.0 - 0.72 * bowl_influence) + rim_target * (0.72 * bowl_influence)
    # Flatten the lake interior to exact flat radar water elevation (+320m)
    elev[lake_mask] = lake_surface_elev

    # 4. Define River Vector Polylines (Upper Alpine Feed -> Lake -> Lower Valley Meander -> Ocean)
    # Upper tributary: from mountain spine (row=188, col=345) -> lake eastern shore (row=232, col=276)
    t_upper = np.linspace(0.0, 1.0, 90)
    upper_rows = 188.0 + (232.0 - 188.0) * t_upper + 9.0 * np.sin(t_upper * np.pi * 2.0)
    upper_cols = 346.0 + (276.0 - 346.0) * t_upper + 6.0 * np.cos(t_upper * np.pi * 1.5)

    # Main outlet river: from lake western outlet (row=240, col=214) -> coastal estuary (row=268, col=112)
    t_lower = np.linspace(0.0, 1.0, 160)
    lower_rows = 240.0 + (268.0 - 240.0) * t_lower + 18.0 * np.sin(t_lower * np.pi * 2.5)
    lower_cols = 214.0 + (108.0 - 214.0) * t_lower

    # Secondary northern snowmelt stream: (row=110, col=315) -> (row=135, col=122)
    t_north = np.linspace(0.0, 1.0, 150)
    north_rows = 110.0 + (136.0 - 110.0) * t_north + 12.0 * np.sin(t_north * np.pi * 3.0)
    north_cols = 315.0 + (116.0 - 315.0) * t_north

    # Inject realistic raw satellite DEM sill/canopy errors (+7m ~ +14m bumps across river path)
    # so Step 4 hydro-enforcement visibly & measurably removes upstream blockages!
    for bump_t in (0.28, 0.56, 0.78):
        idx = int(bump_t * (len(t_lower) - 1))
        by, bx = lower_rows[idx], lower_cols[idx]
        sill = 12.0 * np.exp(-(((yy - by) ** 2 + (xx - bx) ** 2) / (2.0 * 5.5 ** 2)))
        elev += sill

    # Re-enforce exact flat lake surface & scale exact bounds [-200, +1500]
    elev[lake_mask] = lake_surface_elev
    # Normalize negative ocean branch to [-200, -1] and max peak to +1500 while preserving lake ~320m
    neg_mask = elev < 0.0
    if np.any(neg_mask):
        min_neg = elev[neg_mask].min()
        elev[neg_mask] = (elev[neg_mask] / min_neg) * (-200.0)

    pos_mask = (~neg_mask) & (~lake_mask)
    max_pos = elev[pos_mask].max()
    # Scale highs above lake_surface_elev so peak hits exactly +1500m
    high_mask = pos_mask & (elev > lake_surface_elev)
    elev[high_mask] = lake_surface_elev + (
        (elev[high_mask] - lake_surface_elev) / (max_pos - lake_surface_elev)
    ) * (1500.0 - lake_surface_elev)

    elev_int16 = np.clip(np.rint(elev), -200, 1500).astype(np.int16)
    # Guarantee exact extremes -200 and +1500 exist in the 16-bit raster
    min_idx = np.unravel_index(np.argmin(elev), elev.shape)
    max_idx = np.unravel_index(np.argmax(elev), elev.shape)
    elev_int16[min_idx] = np.int16(-200)
    elev_int16[max_idx] = np.int16(1500)
    elev_int16[lake_mask] = np.int16(int(lake_surface_elev))

    # Geographic bounds: lon [126.0, 130.0], lat [18.0, 72.0]
    lon_min, lon_max = 126.0, 130.0
    lat_min, lat_max = 18.0, 72.0

    if HAS_RASTERIO:
        transform = from_bounds(lon_min, lat_min, lon_max, lat_max, W, H)
        with rasterio.open(
            out_tif,
            "w",
            driver="GTiff",
            height=H,
            width=W,
            count=1,
            dtype="int16",
            crs="EPSG:4326",
            transform=transform,
            nodata=-32768,
            compress="deflate",
        ) as dst:
            dst.write(elev_int16, 1)
            dst.update_tags(
                SOURCE="TERRA_SCALE_POC_SYNTHETIC_GEBCO_SRTM",
                VERTICAL_UNIT="meters",
                MIN_ELEV_M="-200",
                MAX_ELEV_M="1500",
                LAKE_SURFACE_ELEV_M=str(int(lake_surface_elev)),
            )
        writer_used = f"rasterio {rasterio.__version__} (GDAL {rasterio.__gdal_version__})"
    else:
        tifffile.imwrite(out_tif, elev_int16)
        writer_used = "tifffile"

    # Extract lake boundary polygon & mask indices for hydro-enforcement vector input
    lake_dist_inside = distance_transform_edt(lake_mask)
    lake_outline_pts = np.argwhere((lake_dist_inside > 0) & (lake_dist_inside <= 1.5))

    vectors_payload = {
        "crs": "EPSG:4326",
        "gridShape": [H, W],
        "bounds": {"lonMin": lon_min, "lonMax": lon_max, "latMin": lat_min, "latMax": lat_max},
        "elevationRangeMeters": [int(elev_int16.min()), int(elev_int16.max())],
        "writerUsed": writer_used,
        "lakes": [
            {
                "id": "LAKE_TEMPERATE_BASIN_01",
                "centerRowCol": [lake_cy, lake_cx],
                "flatSurfaceElevationMeters": float(lake_surface_elev),
                "targetMaxDepthMeters": 18.5,
                "pixelCount": int(lake_mask.sum()),
                "outlineRowColSample": lake_outline_pts[::4].tolist(),
                "bboxRowCol": [
                    int(np.where(lake_mask)[0].min()),
                    int(np.where(lake_mask)[1].min()),
                    int(np.where(lake_mask)[0].max()),
                    int(np.where(lake_mask)[1].max()),
                ],
            }
        ],
        "rivers": [
            {
                "id": "RIVER_ALPINE_INFLOW",
                "widthPixels": 3.2,
                "carveDepthMeters": 5.5,
                "pathRowCol": [[round(float(r), 2), round(float(c), 2)] for r, c in zip(upper_rows, upper_cols)],
            },
            {
                "id": "RIVER_MAIN_VALLEY_OUTLET",
                "widthPixels": 4.8,
                "carveDepthMeters": 7.5,
                "pathRowCol": [[round(float(r), 2), round(float(c), 2)] for r, c in zip(lower_rows, lower_cols)],
            },
            {
                "id": "RIVER_ARCTIC_MELTWATER",
                "widthPixels": 3.6,
                "carveDepthMeters": 5.0,
                "pathRowCol": [[round(float(r), 2), round(float(c), 2)] for r, c in zip(north_rows, north_cols)],
            },
        ],
    }
    out_vectors.write_text(json.dumps(vectors_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[generate_sample_dem] Wrote {out_tif} ({W}x{H} int16, "
        f"range={elev_int16.min()}m..+{elev_int16.max()}m, lake_px={int(lake_mask.sum())}) via {writer_used}"
    )
    return {"dem_path": str(out_tif), "vectors_path": str(out_vectors), "generated": True}


if __name__ == "__main__":
    generate_sample_dem(force=True)
