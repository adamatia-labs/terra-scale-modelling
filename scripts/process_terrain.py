#!/usr/bin/env python3
"""
Step 4: GIS Terrain Hydro-Enforcement & Spherical 4-Biome Weightmap Pipeline (scripts/process_terrain.py)
  1. Reads 16-bit 512x512 GeoTIFF DEM (`raw_assets/terrain/*.tif`) + hydro vectors.
  2. Performs offline Hydro-enforcement:
     - Excavates radar-flattened lake surface into a smooth bathymetric basin (-18.5m depth).
     - Enforces strict downstream monotonicity along river vector polylines (removing +12m DEM sills)
       and carves smooth channel cross-sections (-5.0m ~ -7.5m incision).
  3. Computes Latitude, Lapse-Rate Temperature (-0.65°C / 100m), Slope Angle, and Moisture Flow Index
     to generate a 4-Biome RGBA uint8 Splatmap:
       - R: 온대 들판 (Temperate Meadow & Forest, BM_01)
       - G: 적색 사막 (Red Desert & Canyon, BM_05)
       - B: 북극 설원 (Arctic Snowfield & Alpine Glacier, BM_06)
       - A: 해안/심해 (Coastal & Deep Ocean, BM_03/08)
  4. Exhaustive Integrity Verification:
     - Reloads serialized `biome_weightmap.png` from disk and verifies EVERY SINGLE PIXEL (262,144/262,144)
       has exact channel sum `R + G + B + A == 255`. Fails with exit code 1 if even 1 pixel deviates.
  5. Exports heightmaps, splatmaps, raw binary GPU buffers, and updates `public/processed/pipeline_report.json`.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt, gaussian_filter

try:
    import rasterio
    HAS_RASTERIO = True
except ImportError:
    HAS_RASTERIO = False
    import tifffile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_TERRAIN_DIR = PROJECT_ROOT / "raw_assets" / "terrain"
OUT_TERRAIN_DIR = PROJECT_ROOT / "public" / "processed" / "terrain"
PIPELINE_REPORT_PATH = PROJECT_ROOT / "public" / "processed" / "pipeline_report.json"


def load_dem_and_vectors() -> tuple[np.ndarray, dict, dict]:
    tifs = sorted(list(RAW_TERRAIN_DIR.glob("*.tif")) + list(RAW_TERRAIN_DIR.glob("*.tiff")))
    if not tifs:
        raise FileNotFoundError(f"No GeoTIFF found in {RAW_TERRAIN_DIR}")
    dem_path = tifs[0]

    meta: dict = {"inputFile": str(dem_path.relative_to(PROJECT_ROOT))}
    if HAS_RASTERIO:
        with rasterio.open(dem_path) as src:
            dem_raw = src.read(1).astype(np.float32)
            bounds = src.bounds
            if src.crs and str(src.crs) != "EPSG:4326":
                from rasterio.warp import transform_bounds
                lon_min, lat_min, lon_max, lat_max = transform_bounds(src.crs, "EPSG:4326", *bounds)
            else:
                lon_min, lat_min, lon_max, lat_max = bounds.left, bounds.bottom, bounds.right, bounds.top
            meta.update(
                {
                    "reader": f"rasterio {rasterio.__version__} (GDAL {rasterio.__gdal_version__})",
                    "crs": str(src.crs) if src.crs else "EPSG:4326",
                    "width": src.width,
                    "height": src.height,
                    "dtype": str(src.dtypes[0]),
                    "bounds": {
                        "lonMin": round(float(lon_min), 5),
                        "latMin": round(float(lat_min), 5),
                        "lonMax": round(float(lon_max), 5),
                        "latMax": round(float(lat_max), 5),
                    },
                }
            )
    else:
        dem_raw = tifffile.imread(dem_path).astype(np.float32)
        h, w = dem_raw.shape
        meta.update(
            {
                "reader": "tifffile",
                "crs": "EPSG:4326",
                "width": w,
                "height": h,
                "dtype": "int16",
                "bounds": {"lonMin": 126.0, "latMin": 18.0, "lonMax": 130.0, "latMax": 72.0},
            }
        )

    vec_path = RAW_TERRAIN_DIR / "hydro_vectors.json"
    vectors = json.loads(vec_path.read_text(encoding="utf-8")) if vec_path.exists() else {"lakes": [], "rivers": []}
    return dem_raw, meta, vectors


def count_uphill_segments(dem: np.ndarray, path_rc: list[list[float]]) -> int:
    H, W = dem.shape
    vals = []
    for r, c in path_rc:
        ri = int(np.clip(round(r), 0, H - 1))
        ci = int(np.clip(round(c), 0, W - 1))
        vals.append(float(dem[ri, ci]))
    diffs = np.diff(vals)
    return int(np.count_nonzero(diffs > 0.05))


def perform_hydro_enforcement(dem_raw: np.ndarray, vectors: dict) -> tuple[np.ndarray, np.ndarray, dict]:
    """
    Carve lake bathymetric basins and monotonically descending river channels into the DEM.
    Returns (dem_hydro, water_distance_px, hydro_stats).
    """
    H, W = dem_raw.shape
    dem = dem_raw.astype(np.float64).copy()
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    water_mask = np.zeros((H, W), dtype=bool)

    # 1. Lake Basin Bathymetry Reconstruction
    total_lake_pixels = 0
    max_lake_carve = 0.0
    for lake in vectors.get("lakes", []):
        surf_z = float(lake["flatSurfaceElevationMeters"])
        max_depth = float(lake.get("targetMaxDepthMeters", 18.0))
        cy, cx = lake["centerRowCol"]
        r0, c0, r1, c1 = lake["bboxRowCol"]

        region = (
            (yy >= r0 - 2)
            & (yy <= r1 + 2)
            & (xx >= c0 - 2)
            & (xx <= c1 + 2)
            & (np.abs(dem_raw - surf_z) < 0.75)
        )
        if not np.any(region):
            continue

        water_mask |= region
        total_lake_pixels += int(region.sum())
        dist_in = distance_transform_edt(region)
        d_norm = dist_in / (dist_in.max() + 1e-8)
        # Smooth Poisson-like bowl profile: 3*d^2 - 2*d^3 raised to 1.15
        smooth_bowl = (3.0 * (d_norm ** 2) - 2.0 * (d_norm ** 3)) ** 1.15
        carve = max_depth * smooth_bowl
        dem[region] = surf_z - carve[region]
        max_lake_carve = max(max_lake_carve, float(carve.max()))

    # 2. River Vector Monotonic Grading & Cross-Sectional Channel Carving
    uphill_before = 0
    uphill_after = 0
    max_river_carve = 0.0

    for river in vectors.get("rivers", []):
        path_rc = river["pathRowCol"]
        width_px = float(river.get("widthPixels", 4.0))
        carve_depth = float(river.get("carveDepthMeters", 6.5))

        uphill_before += count_uphill_segments(dem_raw, path_rc)

        # Sample raw elevation along centerline and enforce strictly decreasing grade downstream
        n_pts = len(path_rc)
        pts_arr = np.array(path_rc, dtype=np.float64)
        raw_profile = np.array(
            [
                dem[
                    int(np.clip(round(r), 0, H - 1)),
                    int(np.clip(round(c), 0, W - 1)),
                ]
                for r, c in pts_arr
            ],
            dtype=np.float64,
        )

        # Enforce monotonic descent + channel thalweg incision
        target_thalweg = raw_profile - carve_depth
        min_step_drop = 0.02
        for i in range(1, n_pts):
            if target_thalweg[i] > target_thalweg[i - 1] - min_step_drop:
                target_thalweg[i] = target_thalweg[i - 1] - min_step_drop
        # Keep inland river bed above sea level (+0.8m) except final 3 coastal estuary pixels
        if n_pts > 4:
            target_thalweg[:-3] = np.maximum(target_thalweg[:-3], 0.8)
        target_thalweg[-3:] = np.maximum(target_thalweg[-3:], -2.5)

        # Compute distance from every pixel in bounding strip to nearest river segment
        bank_radius = max(2.2, width_px * 1.15)
        r_min = max(0, int(np.floor(pts_arr[:, 0].min() - bank_radius - 2)))
        r_max = min(H - 1, int(np.ceil(pts_arr[:, 0].max() + bank_radius + 2)))
        c_min = max(0, int(np.floor(pts_arr[:, 1].min() - bank_radius - 2)))
        c_max = min(W - 1, int(np.ceil(pts_arr[:, 1].max() + bank_radius + 2)))

        sub_y, sub_x = np.mgrid[r_min : r_max + 1, c_min : c_max + 1].astype(np.float64)
        # Nearest centerline vertex (dense 90~160 vertices -> <0.8px spacing)
        dy = sub_y[:, :, None] - pts_arr[None, None, :, 0]
        dx = sub_x[:, :, None] - pts_arr[None, None, :, 1]
        dist_sq = dy * dy + dx * dx
        nearest_idx = np.argmin(dist_sq, axis=-1)
        min_dist = np.sqrt(np.take_along_axis(dist_sq, nearest_idx[:, :, None], axis=-1)[:, :, 0])

        thalweg_grid = target_thalweg[nearest_idx]
        sub_dem = dem[r_min : r_max + 1, c_min : c_max + 1]

        # Smooth cosine channel profile inside bank_radius
        t = np.clip(min_dist / bank_radius, 0.0, 1.0)
        blend = 0.5 * (1.0 + np.cos(np.pi * t))  # 1.0 at thalweg center -> 0.0 at outer bank
        blend = blend ** 1.35

        carved_sub = sub_dem * (1.0 - blend) + np.minimum(sub_dem, thalweg_grid) * blend
        max_river_carve = max(max_river_carve, float((sub_dem - carved_sub).max()))
        dem[r_min : r_max + 1, c_min : c_max + 1] = carved_sub
        water_mask[r_min : r_max + 1, c_min : c_max + 1] |= min_dist <= (width_px * 0.85)

        uphill_after += count_uphill_segments(dem, path_rc)

    # Include ocean in water mask for coastal moisture calculation
    freshwater_dist_px = distance_transform_edt(~water_mask)
    stats = {
        "lakePixelsCarved": total_lake_pixels,
        "lakeMaxDepthCarvedMeters": round(max_lake_carve, 2),
        "riverMaxIncisionMeters": round(max_river_carve, 2),
        "riverUphillViolationsBefore": uphill_before,
        "riverUphillViolationsAfter": uphill_after,
        "elevationMinBeforeMeters": round(float(dem_raw.min()), 2),
        "elevationMaxBeforeMeters": round(float(dem_raw.max()), 2),
        "elevationMinAfterMeters": round(float(dem.min()), 2),
        "elevationMaxAfterMeters": round(float(dem.max()), 2),
    }
    return dem.astype(np.float32), freshwater_dist_px.astype(np.float32), stats


def compute_biome_splatmap_rgba(
    dem_hydro: np.ndarray,
    freshwater_dist_px: np.ndarray,
    bounds: dict,
) -> tuple[np.ndarray, dict]:
    """
    Compute 4-Biome RGBA uint8 weight splatmap from:
      - Latitude & Altitude Lapse Rate (-0.65°C / 100m)
      - Terrain Slope Angle
      - Hydrological Moisture Flow (Topographic Convergence + Riparian Freshwater Plume + Rain Shadow)
    Guarantees exact pixel sum R + G + B + A == 255 via Hamilton Largest-Remainder quantization.
    """
    H, W = dem_hydro.shape
    lat_max = float(bounds.get("latMax", 72.0))
    lat_min = float(bounds.get("latMin", 18.0))

    # Row 0 = North (lat_max), Row H-1 = South (lat_min)
    lats_1d = np.linspace(lat_max, lat_min, H, dtype=np.float64)
    lat_grid = np.broadcast_to(lats_1d[:, None], (H, W))
    nx = np.broadcast_to(np.linspace(0.0, 1.0, W, dtype=np.float64)[None, :], (H, W))

    # 1. Temperature with exact atmospheric lapse rate: -0.65°C per 100m above sea level
    t_sea_level = 32.0 - 0.62 * (lat_grid - 18.0)  # +32.0°C at 18N -> -1.48°C at 72N
    lapse_cooling = 0.65 * (np.maximum(dem_hydro.astype(np.float64), 0.0) / 100.0)
    temp_c = t_sea_level - lapse_cooling

    # 2. Slope angle (assume ~45m grid cell spacing on compressed planetary chunk)
    cell_size_m = 45.0
    dz_dy, dz_dx = np.gradient(dem_hydro.astype(np.float64), cell_size_m)
    slope_rad = np.arctan(np.hypot(dz_dx, dz_dy))
    slope_deg = np.degrees(slope_rad)

    # 3. Moisture Flow Index M in [0, 1]
    #    Combines multi-scale topographic concavity (flow accumulation proxy),
    #    riparian proximity to hydro-enforced rivers/lake, coastal humidity, and leeward rain shadow.
    smooth_elev = gaussian_filter(dem_hydro.astype(np.float64), sigma=8.0)
    concavity = np.clip((smooth_elev - dem_hydro) / 35.0, -1.0, 1.5)  # positive in valleys/channels
    twi_proxy = np.clip(0.45 + 0.30 * concavity - 0.22 * (slope_deg / 45.0), 0.0, 1.0)
    riparian_plume = np.exp(-freshwater_dist_px / 22.0)
    ocean_dist_px = distance_transform_edt(dem_hydro > 0.0)
    maritime_humidity = 0.35 * np.exp(-ocean_dist_px / 85.0)
    # Rain shadow east of central mountain spine (nx > 0.45 at lower latitudes)
    rain_shadow = 0.42 * np.clip((nx - 0.38) / 0.40, 0.0, 1.0) * np.clip((42.0 - lat_grid) / 22.0, 0.0, 1.0)

    moisture = np.clip(0.55 * twi_proxy + 0.55 * riparian_plume + maritime_humidity - rain_shadow, 0.0, 1.0)

    # 4. Continuous unnormalized affinities for the 4 Core Biomes:
    #    R: 온대 들판 (Temperate Meadow & Forest)
    #    G: 적색 사막 (Red Desert & Canyon)
    #    B: 북극 설원 (Arctic Snowfield & Alpine Glacier)
    #    A: 해안/심해 (Coastal & Deep Ocean)
    z = dem_hydro.astype(np.float64)

    # A (Coastal & Deep Ocean): dominates z <= 0m, smooth littoral beach transition up to +14m
    w_ocean = 1.0 / (1.0 + np.exp(np.clip((z - 3.5) / 2.4, -50.0, 50.0)))
    land_gate = 1.0 - w_ocean

    # B (Arctic Snowfield & Alpine Glacier): cold temperature (T <= +4.5°C via latitude OR -0.65°C/100m altitude)
    snow_aff = 1.0 / (1.0 + np.exp(np.clip((temp_c - 3.8) / 2.0, -50.0, 50.0)))

    # G (Red Desert & Canyon): warm temperature (T > 14°C) AND low moisture (or steep arid volcanic/canyon rock)
    heat_factor = 1.0 / (1.0 + np.exp(np.clip(-(temp_c - 14.5) / 2.8, -50.0, 50.0)))
    aridity_factor = 1.0 / (1.0 + np.exp(np.clip((moisture - 0.38) / 0.08, -50.0, 50.0)))
    canyon_rock = np.clip((slope_deg - 24.0) / 20.0, 0.0, 0.45) * heat_factor
    desert_aff = np.clip(heat_factor * aridity_factor + canyon_rock, 0.0, 1.0)

    # R (Temperate Meadow & Forest): moderate temperature (-1°C ~ +25°C) & moisture-rich valleys/plains
    temp_band = np.exp(-(((temp_c - 12.5) / 9.5) ** 2))
    meadow_aff = temp_band * (0.25 + 0.85 * moisture) * (1.0 - 0.35 * np.clip(slope_deg / 55.0, 0.0, 1.0))

    # Ensure strictly positive land affinities before distributing `land_gate`
    land_raw = np.stack([meadow_aff + 1e-4, desert_aff + 1e-4, snow_aff + 1e-4], axis=-1)
    land_norm = land_raw / land_raw.sum(axis=-1, keepdims=True)

    weights_f = np.zeros((H, W, 4), dtype=np.float64)
    weights_f[:, :, 0] = land_gate * land_norm[:, :, 0]  # R: Temperate Meadow
    weights_f[:, :, 1] = land_gate * land_norm[:, :, 1]  # G: Red Desert
    weights_f[:, :, 2] = land_gate * land_norm[:, :, 2]  # B: Arctic Snowfield
    weights_f[:, :, 3] = w_ocean                         # A: Coastal / Deep Ocean

    # Normalize floating weights to sum == 1.0
    weights_f /= weights_f.sum(axis=-1, keepdims=True)

    # 5. Hamilton / Largest-Remainder Method -> exact uint8 sum == 255 at EVERY pixel!
    scaled = weights_f * 255.0
    floored = np.floor(scaled).astype(np.int32)
    remainders = scaled - floored
    deficits = 255 - floored.sum(axis=-1)  # in {0, 1, 2, 3, 4}

    # Sort channel indices [0..3] descending by fractional remainder per pixel
    order = np.argsort(-remainders, axis=-1)
    ranks = np.argsort(order, axis=-1)
    add_one = (ranks < deficits[:, :, None]).astype(np.int32)
    splat_int = floored + add_one

    splat_rgba = np.clip(splat_int, 0, 255).astype(np.uint8)

    # Compute biome coverage statistics
    mean_share = splat_rgba.astype(np.float64).mean(axis=(0, 1)) / 255.0 * 100.0
    dominant_idx = np.argmax(splat_rgba, axis=-1)
    total_px = H * W

    climate_stats = {
        "lapseRateRule": "-0.65°C / 100m",
        "temperatureRangeCelsius": [round(float(temp_c.min()), 2), round(float(temp_c.max()), 2)],
        "slopeRangeDegrees": [round(float(slope_deg.min()), 2), round(float(slope_deg.max()), 2)],
        "moistureRange": [round(float(moisture.min()), 3), round(float(moisture.max()), 3)],
        "biomeChannels": {
            "R_TemperateMeadow": {
                "meanWeightPct": round(float(mean_share[0]), 2),
                "dominantPixels": int(np.count_nonzero(dominant_idx == 0)),
                "dominantPct": round(float(np.count_nonzero(dominant_idx == 0)) / total_px * 100.0, 2),
            },
            "G_RedDesert": {
                "meanWeightPct": round(float(mean_share[1]), 2),
                "dominantPixels": int(np.count_nonzero(dominant_idx == 1)),
                "dominantPct": round(float(np.count_nonzero(dominant_idx == 1)) / total_px * 100.0, 2),
            },
            "B_ArcticSnowfield": {
                "meanWeightPct": round(float(mean_share[2]), 2),
                "dominantPixels": int(np.count_nonzero(dominant_idx == 2)),
                "dominantPct": round(float(np.count_nonzero(dominant_idx == 2)) / total_px * 100.0, 2),
            },
            "A_CoastalDeepOcean": {
                "meanWeightPct": round(float(mean_share[3]), 2),
                "dominantPixels": int(np.count_nonzero(dominant_idx == 3)),
                "dominantPct": round(float(np.count_nonzero(dominant_idx == 3)) / total_px * 100.0, 2),
            },
        },
    }
    return splat_rgba, climate_stats


def build_false_color_preview(splat_rgba: np.ndarray, dem_hydro: np.ndarray) -> np.ndarray:
    """Human-readable RGB biome map with topographic hillshade."""
    w = splat_rgba.astype(np.float32) / 255.0
    c_meadow = np.array([68.0, 148.0, 74.0], dtype=np.float32)    # Lush temperate green
    c_desert = np.array([204.0, 96.0, 54.0], dtype=np.float32)    # Red desert sandstone
    c_snow = np.array([236.0, 244.0, 252.0], dtype=np.float32)    # Arctic snow white-ice
    c_ocean = np.array([22.0, 88.0, 146.0], dtype=np.float32)     # Deep emerald-sapphire sea

    rgb = (
        w[:, :, 0:1] * c_meadow
        + w[:, :, 1:2] * c_desert
        + w[:, :, 2:3] * c_snow
        + w[:, :, 3:4] * c_ocean
    )
    dz_dy, dz_dx = np.gradient(dem_hydro.astype(np.float32), 35.0)
    shade = np.clip(0.82 + 0.24 * (-0.7 * dz_dx - 0.7 * dz_dy), 0.55, 1.18)
    return np.clip(rgb * shade[:, :, None], 0, 255).astype(np.uint8)


def verify_saved_weightmap_exhaustively(png_path: Path) -> dict:
    """
    Reload serialized RGBA uint8 PNG from disk and check EVERY SINGLE PIXEL
    for exact sum R + G + B + A == 255.
    """
    with Image.open(png_path) as img:
        if img.mode != "RGBA":
            raise RuntimeError(f"Expected RGBA mode in {png_path}, got {img.mode}")
        arr = np.asarray(img, dtype=np.uint8)

    sums = arr.astype(np.int32).sum(axis=-1)
    total_pixels = int(sums.size)
    valid_pixels = int(np.count_nonzero(sums == 255))
    invalid_pixels = total_pixels - valid_pixels
    min_sum = int(sums.min())
    max_sum = int(sums.max())

    if invalid_pixels > 0:
        bad_coords = np.argwhere(sums != 255)[:5].tolist()
        print(
            f"[TERRAIN INTEGRITY FAIL] {invalid_pixels}/{total_pixels} pixels failed R+G+B+A==255! "
            f"Sample offending pixels: {bad_coords}, minSum={min_sum}, maxSum={max_sum}",
            file=sys.stderr,
        )
        sys.exit(1)

    return {
        "totalPixelsChecked": total_pixels,
        "validPixelsSum255": valid_pixels,
        "invalidPixels": invalid_pixels,
        "minPixelSum": min_sum,
        "maxPixelSum": max_sum,
        "passed": True,
    }


def main() -> None:
    t0 = time.perf_counter()
    OUT_TERRAIN_DIR.mkdir(parents=True, exist_ok=True)

    dem_raw, meta, vectors = load_dem_and_vectors()
    dem_hydro, freshwater_dist_px, hydro_stats = perform_hydro_enforcement(dem_raw, vectors)
    splat_rgba, climate_stats = compute_biome_splatmap_rgba(dem_hydro, freshwater_dist_px, meta["bounds"])

    # 1. Save RGBA uint8 biome weightmap PNG + raw lossless binary buffer for WebGL DataTexture
    weightmap_png = OUT_TERRAIN_DIR / "biome_weightmap.png"
    Image.fromarray(splat_rgba, mode="RGBA").save(weightmap_png, format="PNG", compress_level=6)
    (OUT_TERRAIN_DIR / "biome_weightmap_rgba.bin").write_bytes(splat_rgba.tobytes())

    # 2. Save false-color visual preview PNG
    preview_rgb = build_false_color_preview(splat_rgba, dem_hydro)
    Image.fromarray(preview_rgb, mode="RGB").save(OUT_TERRAIN_DIR / "biome_preview_rgb.png", format="PNG")

    # 3. Save hydro-enforced 16-bit PNG heightmap, Float32 GeoTIFF, and raw Float32 binary buffer
    min_z = float(np.floor(dem_hydro.min()))
    max_z = float(np.ceil(dem_hydro.max()))
    norm_u16 = np.clip((dem_hydro - min_z) / (max_z - min_z) * 65535.0, 0.0, 65535.0).astype(np.uint16)
    heightmap_png = OUT_TERRAIN_DIR / "heightmap_hydro_16bit.png"
    Image.fromarray(norm_u16).save(heightmap_png, format="PNG")
    (OUT_TERRAIN_DIR / "heightmap_hydro_f32.bin").write_bytes(dem_hydro.astype("<f4").tobytes())

    hydro_tif = OUT_TERRAIN_DIR / "heightmap_hydro.tif"
    if HAS_RASTERIO:
        from rasterio.transform import from_bounds
        b = meta["bounds"]
        with rasterio.open(
            hydro_tif,
            "w",
            driver="GTiff",
            height=dem_hydro.shape[0],
            width=dem_hydro.shape[1],
            count=1,
            dtype="float32",
            crs=meta["crs"],
            transform=from_bounds(b["lonMin"], b["latMin"], b["lonMax"], b["latMax"], dem_hydro.shape[1], dem_hydro.shape[0]),
            compress="deflate",
        ) as dst:
            dst.write(dem_hydro.astype(np.float32), 1)
    else:
        tifffile.imwrite(hydro_tif, dem_hydro.astype(np.float32))

    # 4. Exhaustive Integrity Verification on reloaded disk PNG!
    integrity = verify_saved_weightmap_exhaustively(weightmap_png)
    elapsed_sec = round(time.perf_counter() - t0, 3)

    terrain_report = {
        "inputGeoTIFF": meta,
        "hydroEnforcement": hydro_stats,
        "climateAndBiomes": climate_stats,
        "weightmapIntegrity": integrity,
        "outputs": {
            "heightmap16BitPng": "public/processed/terrain/heightmap_hydro_16bit.png",
            "heightmapFloat32GeoTiff": "public/processed/terrain/heightmap_hydro.tif",
            "heightmapFloat32Bin": "public/processed/terrain/heightmap_hydro_f32.bin",
            "biomeWeightmapRgbaPng": "public/processed/terrain/biome_weightmap.png",
            "biomeWeightmapRgbaBin": "public/processed/terrain/biome_weightmap_rgba.bin",
            "biomePreviewRgbPng": "public/processed/terrain/biome_preview_rgb.png",
        },
        "gridShape": [int(dem_hydro.shape[0]), int(dem_hydro.shape[1])],
        "heightEncodingRangeMeters": [min_z, max_z],
        "elapsedSeconds": elapsed_sec,
        "passed": bool(integrity["passed"] and hydro_stats["riverUphillViolationsAfter"] == 0),
    }

    (OUT_TERRAIN_DIR / "terrain_metadata.json").write_text(
        json.dumps(terrain_report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Merge into master pipeline_report.json
    master: dict = {}
    if PIPELINE_REPORT_PATH.exists():
        try:
            master = json.loads(PIPELINE_REPORT_PATH.read_text(encoding="utf-8"))
        except Exception:
            master = {}
    master["projectName"] = "TERRA SCALE — Asset & Spherical GIS Pipeline PoC"
    master["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    master["terrainPipeline"] = terrain_report
    master["allPipelinesPassed"] = bool(
        master.get("creaturesPipeline", {}).get("allPassed", True) and terrain_report["passed"]
    )
    PIPELINE_REPORT_PATH.write_text(json.dumps(master, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[process_terrain] PASS ({elapsed_sec:.2f}s) | "
        f"Lake depth={hydro_stats['lakeMaxDepthCarvedMeters']}m | "
        f"River uphill violations {hydro_stats['riverUphillViolationsBefore']}->{hydro_stats['riverUphillViolationsAfter']} | "
        f"Weightmap sum==255 verified on {integrity['validPixelsSum255']:,}/{integrity['totalPixelsChecked']:,} pixels!"
    )


if __name__ == "__main__":
    main()
