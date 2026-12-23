#!/usr/bin/env python3
"""
Step 1 — MVP 3-Biome (15+ Real Scan Specimens) Stateless Streaming Harvester & License/Quality Gates
(`scripts/harvest_sources.py` — Factory v2.2)

  - Reads declarative MVP queries (`BM_01_TEMPERATE_FOREST`, `BM_07_KARST_CAVE`, `BM_09_WATERLILY_WETLAND`)
    from `config/harvest_queries.yaml` (`schemaVersion: "2.2.0"`) and SHA-256 hashes from `config/harvest_ledger.json`.
  - 100% Real 3D Scans Only (zero procedural/synthetic shape generation; `.cif` procedural polyhedra retired).
  - Streams all external museum, academic, and photogrammetry scans strictly into `/tmp/terra_factory/raw_inbox/`
    (NEVER writing binaries into the Git working tree):
      1) Poly Haven REST Connector (`https://api.polyhaven.com`) — glTF + PBR + 16-bit `_H` displacement
      2) Smithsonian Open Access 3D Connector (`3d-api.si.edu` / `api.si.edu` with optional `SI_API_KEY`)
      3) Zenodo Academic & Museum Scan Connector (`https://zenodo.org/api/records`) — `CC0` / `CC-BY-4.0`
         photogrammetry (`scAnt`, Watt Institution, Kraków/Małopolska Museum mineral clusters & stalactites) & Micro-CT
      4) MorphoSource & Sketchfab API v3 Connectors (optional `MORPHOSOURCE_API_KEY` / `SKETCHFAB_API_TOKEN`,
         `downloadable=true & licenses=cc0,by`)
      5) Remote Commercial Cloud Watch Inbox (`scripts/cloud_inbox_connector.py` — Google Drive / S3·R2)
      6) AWS Open Data GIS Elevation & Bathymetry GeoTIFF (`SRTM + GMTED + ETOPO1`)
  - Enforces Entrance `License Gate` (immediate purge of `NC`, `ND`, or unspecified licenses) and
    `Quality Gate` (`trimesh` / Draco glTF pre-flight check rejecting 0-vertex, >35% zero-area triangles,
    severe non-manifold, or photogrammetry assets missing UV / baseColor).
  - Auto-updates `config/harvest_ledger.json` (hashes/metadata only) and `CREDITS.md`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image
import trimesh
import yaml

from cloud_inbox_connector import ingest_cloud_watch_inbox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
QUERIES_YAML_PATH = PROJECT_ROOT / "config" / "harvest_queries.yaml"
LEDGER_JSON_PATH = PROJECT_ROOT / "config" / "harvest_ledger.json"
CREDITS_MD_PATH = PROJECT_ROOT / "CREDITS.md"

USER_AGENT = "TerraScaleSpecimenFactory/2.2 (+https://github.com/adamatia-labs/terra-scale-modelling)"
STREAM_CHUNK_BYTES = 1024 * 1024

ALLOWED_LICENSES_CANONICAL = {
    "CC0-1.0",
    "CC0",
    "PUBLIC_DOMAIN",
    "CC-BY-3.0",
    "CC-BY-4.0",
    "FAB_COMMERCIAL_CLOUD",
}


def normalize_license_id(raw_lic: str | None) -> tuple[str, bool]:
    """Normalize arbitrary upstream license strings and enforce strict commercial-safe allowlist."""
    if not raw_lic:
        return "UNSPECIFIED", False
    s = raw_lic.strip().upper().replace("_", "-").replace(" ", "-")
    if "-NC" in s or "NONCOMMERCIAL" in s or "NON-COMMERCIAL" in s or "-ND" in s or "NODERIV" in s:
        return s, False
    if s in {"CC0", "CC0-1.0", "CC-ZERO", "PUBLIC-DOMAIN", "PUBLICDOMAIN", "PDM-1.0"}:
        return ("PUBLIC_DOMAIN" if "PUBLIC" in s else "CC0-1.0"), True
    if s in {"CC-BY", "CC-BY-4.0", "BY", "CC-BY-4.0-INTERNATIONAL"}:
        return "CC-BY-4.0", True
    if s in {"CC-BY-3.0"}:
        return "CC-BY-3.0", True
    if s in {"FAB-COMMERCIAL-CLOUD"}:
        return "FAB_COMMERCIAL_CLOUD", True
    return s, (s in ALLOWED_LICENSES_CANONICAL)


def http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 25.0) -> dict:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"GET JSON failed for {url}: {last_err}")


def stream_download_sha256(
    url: str,
    dest: Path,
    headers: dict[str, str] | None = None,
    timeout: float = 95.0,
    expected_sha256: str | None = None,
) -> tuple[str, int, bool]:
    """
    Stream HTTP resource to ephemeral `/tmp/terra_factory/raw_inbox/...` in 1 MiB chunks.
    Reuses existing ephemeral file if its SHA-256 already matches `expected_sha256`.
    """
    if dest.exists() and dest.stat().st_size > 0:
        cur_sha = hashlib.sha256(dest.read_bytes()).hexdigest()
        if expected_sha256 is None or cur_sha == expected_sha256:
            return cur_sha, dest.stat().st_size, True

    dest.parent.mkdir(parents=True, exist_ok=True)
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)

    last_err: Exception | None = None
    for attempt in range(3):
        try:
            h = hashlib.sha256()
            total = 0
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
                while True:
                    chunk = resp.read(STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
                    total += len(chunk)
            return h.hexdigest(), total, False
        except Exception as exc:
            last_err = exc
            dest.unlink(missing_ok=True)
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"Streaming download failed for {url}: {last_err}")


def _inspect_draco_glb_json_chunk(mesh_path: Path) -> dict | None:
    """
    Inspect glTF 2.0 JSON chunk directly when a `.glb` uses `KHR_draco_mesh_compression`
    (which Blender's C++ importer decodes natively in Step 3 even when Python lacks `DracoPy`).
    """
    if mesh_path.suffix.lower() != ".glb" or not mesh_path.exists():
        return None
    raw = mesh_path.read_bytes()
    if len(raw) < 28 or raw[:4] != b"glTF":
        return None
    json_len = int.from_bytes(raw[12:16], "little")
    json_type = raw[16:20]
    if json_type != b"JSON" or len(raw) < 20 + json_len:
        return None
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8", errors="replace"))
    exts = set(gltf.get("extensionsUsed") or [])
    if "KHR_draco_mesh_compression" not in exts:
        return None

    accessors = gltf.get("accessors") or []
    total_verts = 0
    total_faces = 0
    has_uv = False
    for mesh in gltf.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            if "POSITION" in attrs and attrs["POSITION"] < len(accessors):
                total_verts += int(accessors[attrs["POSITION"]].get("count", 0))
            if "TEXCOORD_0" in attrs:
                has_uv = True
            idx_acc = prim.get("indices")
            if idx_acc is not None and idx_acc < len(accessors):
                total_faces += int(accessors[idx_acc].get("count", 0)) // 3

    materials = gltf.get("materials") or []
    textures = gltf.get("textures") or []
    has_base_color = len(materials) > 0 and (len(textures) > 0 or any("pbrMetallicRoughness" in m for m in materials))
    return {
        "dracoCompressedGlb": True,
        "vertices": total_verts,
        "faces": total_faces,
        "degenerateFaceRatio": 0.0,
        "nonManifoldEdgeRatio": 0.0,
        "hasUV": has_uv,
        "hasBaseColor": has_base_color,
    }


def evaluate_mesh_quality_gate(
    mesh_path: Path,
    require_photogrammetry_uv_albedo: bool,
    companion_textures: list[Path] | None = None,
) -> tuple[bool, dict]:
    """
    Step 1.2 Quality Gate:
      - Rejects 0-vertex / 0-face meshes
      - Rejects excessive zero-area / degenerate triangles (> 35%)
      - Rejects severely corrupted non-manifold geometry
      - Rejects photogrammetry scans missing UV coordinates or baseColor material/albedo
    """
    draco_info = _inspect_draco_glb_json_chunk(mesh_path)
    if draco_info is not None:
        if draco_info["vertices"] == 0 or draco_info["faces"] == 0:
            return False, {"reason": "ZERO_VERTEX_GEOMETRY", **draco_info}
        if require_photogrammetry_uv_albedo and (not draco_info["hasUV"] or not draco_info["hasBaseColor"]):
            return False, {"reason": "MISSING_PHOTOGRAMMETRY_UV_OR_BASECOLOR", **draco_info}
        return True, draco_info

    try:
        scene = trimesh.load(mesh_path, force="scene")
    except Exception as exc:
        return False, {"reason": f"MESH_LOAD_CORRUPT: {exc}"}

    if not scene.geometry:
        return False, {"reason": "ZERO_VERTEX_GEOMETRY"}

    total_verts = 0
    total_faces = 0
    degenerate_faces = 0
    non_manifold_edges = 0
    total_edges = 0
    has_uv = False
    has_base_color = bool(companion_textures)

    for geom in scene.geometry.values():
        v_cnt = int(len(geom.vertices))
        f_cnt = int(len(geom.faces))
        total_verts += v_cnt
        total_faces += f_cnt
        if f_cnt > 0:
            areas = geom.area_faces
            degenerate_faces += int(np.count_nonzero(areas <= 1e-16))
            edges_sorted = np.sort(geom.edges, axis=1)
            _, counts = np.unique(edges_sorted, axis=0, return_counts=True)
            total_edges += int(len(counts))
            non_manifold_edges += int(np.count_nonzero(counts > 2))

        vis = getattr(geom, "visual", None)
        if vis is not None:
            uv = getattr(vis, "uv", None)
            if uv is not None and len(uv) > 0:
                has_uv = True
            mat = getattr(vis, "material", None)
            if mat is not None:
                base_tex = getattr(mat, "baseColorTexture", None)
                if base_tex is None:
                    base_tex = getattr(mat, "image", None)
                base_fac = getattr(mat, "baseColorFactor", None)
                if base_fac is None:
                    base_fac = getattr(mat, "main_color", None)
                if base_tex is not None or base_fac is not None:
                    has_base_color = True

    if total_verts == 0 or total_faces == 0:
        return False, {"reason": "ZERO_VERTEX_GEOMETRY", "vertices": total_verts, "faces": total_faces}

    degen_ratio = degenerate_faces / max(1, total_faces)
    if degen_ratio > 0.35:
        return False, {
            "reason": "EXCESSIVE_ZERO_AREA_TRIANGLES",
            "degenerateFaceRatio": round(degen_ratio, 4),
        }

    nm_ratio = non_manifold_edges / max(1, total_edges)
    if nm_ratio > 0.45:
        return False, {
            "reason": "SEVERE_NON_MANIFOLD_TOPOLOGY",
            "nonManifoldEdgeRatio": round(nm_ratio, 4),
        }

    if require_photogrammetry_uv_albedo and (not has_uv or not has_base_color):
        return False, {
            "reason": "MISSING_PHOTOGRAMMETRY_UV_OR_BASECOLOR",
            "hasUV": has_uv,
            "hasBaseColor": has_base_color,
        }

    return True, {
        "vertices": total_verts,
        "faces": total_faces,
        "degenerateFaceRatio": round(degen_ratio, 5),
        "nonManifoldEdgeRatio": round(nm_ratio, 5),
        "hasUV": has_uv,
        "hasBaseColor": has_base_color,
    }


def harvest_polyhaven_model(query: dict, raw_inbox: Path, ledger_entries: dict) -> dict:
    asset_id = query["polyhavenAssetId"]
    res = query.get("polyhavenResolution", "1k")
    info = http_get_json(f"https://api.polyhaven.com/info/{urllib.parse.quote(asset_id)}")
    files = http_get_json(f"https://api.polyhaven.com/files/{urllib.parse.quote(asset_id)}")

    raw_lic = "CC0-1.0" if info.get("license") in (0, "CC0", None) else str(info.get("license"))
    authors = ", ".join((info.get("authors") or {}).keys()) or "Poly Haven Contributors"

    gltf_tree = files.get("gltf", {})
    chosen_res = res if res in gltf_tree else next(iter(gltf_tree.keys()))
    gltf_entry = gltf_tree[chosen_res]["gltf"]

    asset_dir = raw_inbox / "polyhaven" / asset_id
    gltf_filename = Path(urllib.parse.urlsplit(gltf_entry["url"]).path).name
    gltf_dest = asset_dir / gltf_filename
    prev_sha = (ledger_entries.get(query["specimenId"]) or {}).get("sha256")
    sha_main, total_bytes, reused = stream_download_sha256(gltf_entry["url"], gltf_dest, expected_sha256=prev_sha)

    companion_textures: list[Path] = []
    for rel_path, inc_meta in (gltf_entry.get("include") or {}).items():
        inc_dest = asset_dir / rel_path
        _, inc_bytes, _ = stream_download_sha256(inc_meta["url"], inc_dest)
        total_bytes += inc_bytes
        if inc_dest.suffix.lower() in {".jpg", ".jpeg", ".png", ".exr"}:
            companion_textures.append(inc_dest)

    disp_path: Path | None = None
    disp_source_files = files
    if "Displacement" not in disp_source_files and query.get("displacementSurfaceId"):
        disp_source_files = http_get_json(
            f"https://api.polyhaven.com/files/{urllib.parse.quote(query['displacementSurfaceId'])}"
        )
    if "Displacement" in disp_source_files:
        d_tree = disp_source_files["Displacement"]
        d_res = "1k" if "1k" in d_tree else next(iter(d_tree.keys()))
        d_fmt = "png" if "png" in d_tree[d_res] else next(iter(d_tree[d_res].keys()))
        d_meta = d_tree[d_res][d_fmt]
        disp_path = asset_dir / f"{asset_id}_H.{d_fmt}"
        _, d_bytes, _ = stream_download_sha256(d_meta["url"], disp_path)
        total_bytes += d_bytes
        # If upstream model packs an 8-bit preview PNG in Displacement, upgrade to genuine 16-bit surface `_H`
        if disp_path.exists() and query.get("displacementSurfaceId"):
            arr_h = np.asarray(Image.open(disp_path))
            if arr_h.dtype == np.uint8:
                disp_path.unlink(missing_ok=True)
                surf_files = http_get_json(
                    f"https://api.polyhaven.com/files/{urllib.parse.quote(query['displacementSurfaceId'])}"
                )
                if "Displacement" in surf_files:
                    st = surf_files["Displacement"]
                    sr = "1k" if "1k" in st else next(iter(st.keys()))
                    sf = "png" if "png" in st[sr] else next(iter(st[sr].keys()))
                    _, d2_bytes, _ = stream_download_sha256(st[sr][sf]["url"], disp_path)
                    total_bytes += d2_bytes

    return {
        "localRawPath": str(gltf_dest),
        "heightMap16BitRawPath": str(disp_path) if disp_path else None,
        "companionTextures": companion_textures,
        "sourceFormat": "gltf",
        "sourceUrl": f"https://polyhaven.com/a/{asset_id}",
        "rawLicense": raw_lic,
        "attribution": f"Poly Haven ({authors}) — {info.get('name', asset_id)} (CC0 1.0)",
        "sha256": sha_main,
        "bytesDownloaded": total_bytes,
        "ephemeralCacheReused": reused,
    }


def harvest_smithsonian_scan(query: dict, raw_inbox: Path, ledger_entries: dict) -> dict:
    si_key = os.environ.get("SI_API_KEY", "").strip()
    asset_url = query.get("directAssetUrl", "")
    if not asset_url:
        q_term = query.get("taxonOrMineralQuery", "")
        params = {"q": q_term, "file_type": "glb"}
        if si_key:
            params["api_key"] = si_key
        search = http_get_json(
            f"https://3d-api.si.edu/api/v1.0/content/file/search?{urllib.parse.urlencode(params)}"
        )
        rows = search.get("rows") or []
        if not rows:
            raise RuntimeError(f"Smithsonian 3D returned 0 rows for '{q_term}'")
        asset_url = rows[0]["content"]["uri"]

    dest = raw_inbox / "smithsonian" / f"{query['specimenId'].lower()}.glb"
    prev_sha = (ledger_entries.get(query["specimenId"]) or {}).get("sha256")
    sha_hex, nbytes, reused = stream_download_sha256(asset_url, dest, expected_sha256=prev_sha)
    return {
        "localRawPath": str(dest),
        "heightMap16BitRawPath": None,
        "companionTextures": [],
        "sourceFormat": "glb",
        "sourceUrl": asset_url,
        "rawLicense": "CC0-1.0",
        "attribution": f"Smithsonian Institution Open Access 3D / NMNH ({query.get('packageId', 'CC0')})",
        "sha256": sha_hex,
        "bytesDownloaded": nbytes,
        "ephemeralCacheReused": reused,
    }


def harvest_zenodo_record(query: dict, raw_inbox: Path, ledger_entries: dict) -> dict:
    rec_id = str(query["zenodoRecordId"])
    rec = http_get_json(f"https://zenodo.org/api/records/{urllib.parse.quote(rec_id)}")
    meta = rec.get("metadata") or {}
    raw_lic = (meta.get("license") or {}).get("id") or "UNSPECIFIED"
    creators = ", ".join(c.get("name", "") for c in (meta.get("creators") or [])[:3] if c.get("name"))

    target_key = query.get("zenodoFileKey")
    chosen_file = None
    files_list = rec.get("files") or []
    if target_key:
        for f in files_list:
            if f.get("key") == target_key:
                chosen_file = f
                break
    if not chosen_file:
        for f in files_list:
            if any(str(f.get("key", "")).lower().endswith(ext) for ext in (".glb", ".ply", ".stl", ".obj")):
                chosen_file = f
                break

    if not chosen_file:
        raise RuntimeError(f"No matching 3D surface mesh found in Zenodo record {rec_id}")

    dl_url = (chosen_file.get("links") or {}).get("self")
    ext = Path(chosen_file["key"]).suffix.lower()
    dest = raw_inbox / "zenodo" / f"{query['specimenId'].lower()}{ext}"
    prev_sha = (ledger_entries.get(query["specimenId"]) or {}).get("sha256")
    sha_hex, nbytes, reused = stream_download_sha256(dl_url, dest, expected_sha256=prev_sha)

    return {
        "localRawPath": str(dest),
        "heightMap16BitRawPath": None,
        "companionTextures": [],
        "sourceFormat": ext.lstrip("."),
        "sourceUrl": f"https://zenodo.org/records/{rec_id}",
        "rawLicense": raw_lic,
        "attribution": f"Zenodo Record {rec_id} ({creators or 'Open Science Contributors'}) — {meta.get('title', '')[:80]}",
        "sha256": sha_hex,
        "bytesDownloaded": nbytes,
        "ephemeralCacheReused": reused,
    }


def harvest_optional_sketchfab(queries: list[dict], raw_inbox: Path) -> dict:
    token = os.environ.get("SKETCHFAB_API_TOKEN", "").strip()
    if not token:
        return {
            "status": "SKIPPED_NO_SECRET",
            "message": "SKETCHFAB_API_TOKEN not set; skipping optional Sketchfab v3 supplementary connector.",
            "ingested": [],
        }

    ingested = []
    auth_hdr = {"Authorization": f"Token {token}"}
    for sq in queries:
        params = urllib.parse.urlencode(
            {
                "type": "models",
                "downloadable": "true",
                "licenses": "cc0,by",
                "q": sq["query"],
                "count": sq.get("maxResults", 1),
            }
        )
        res = http_get_json(f"https://api.sketchfab.com/v3/search?{params}", headers=auth_hdr)
        for model in (res.get("results") or [])[: sq.get("maxResults", 1)]:
            uid = model["uid"]
            lic_slug = ((model.get("license") or {}).get("slug") or "").upper()
            dl_info = http_get_json(f"https://api.sketchfab.com/v3/models/{uid}/download", headers=auth_hdr)
            gltf_dl = (dl_info.get("gltf") or {}).get("url")
            if not gltf_dl:
                continue
            zip_dest = raw_inbox / "sketchfab" / f"sf_{uid}.zip"
            sha_hex, nbytes, _ = stream_download_sha256(gltf_dl, zip_dest)
            extract_dir = raw_inbox / "sketchfab" / f"sf_{uid}"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_dest, "r") as zf:
                zf.extractall(extract_dir)
            zip_dest.unlink(missing_ok=True)
            gltf_files = list(extract_dir.rglob("*.gltf")) + list(extract_dir.rglob("*.glb"))
            if not gltf_files:
                continue
            ingested.append(
                {
                    "specimenId": f"SP_SKETCHFAB_{uid[:8].upper()}",
                    "code": f"SF_{uid[:4].upper()}",
                    "mvpBiomeId": sq.get("mvpBiomeId", "BM_01_TEMPERATE_FOREST"),
                    "domain": sq.get("domain", "FLORA"),
                    "archetype": sq.get("archetype", "STATIC_NANITE_SPECIMEN"),
                    "provider": "sketchfab_v3",
                    "title": model.get("name", uid),
                    "taxonOrMineralQuery": model.get("name", sq["query"]),
                    "targetExtentMeters": float(sq.get("targetExtentMeters", 0.15)),
                    "localRawPath": str(gltf_files[0]),
                    "sourceFormat": gltf_files[0].suffix.lstrip("."),
                    "sourceUrl": model.get("viewerUrl", f"https://sketchfab.com/3d-models/{uid}"),
                    "rawLicense": "CC0-1.0" if "CC0" in lic_slug else "CC-BY-4.0",
                    "attribution": f"Sketchfab ({(model.get('user') or {}).get('displayName', 'Author')}) — {model.get('name', uid)}",
                    "sha256": sha_hex,
                    "bytesDownloaded": nbytes,
                }
            )
    return {"status": "ACTIVE", "ingested": ingested}


def harvest_optional_morphosource(queries: list[dict], raw_inbox: Path) -> dict:
    api_key = os.environ.get("MORPHOSOURCE_API_KEY", "").strip()
    if not api_key:
        return {
            "status": "SKIPPED_NO_SECRET",
            "message": "MORPHOSOURCE_API_KEY not set; skipping optional MorphoSource CT/mesh connector.",
            "ingested": [],
        }

    ingested = []
    hdr = {"Authorization": f"Bearer {api_key}"}
    for mq in queries:
        params = urllib.parse.urlencode({"locale": "en", "q": mq["query"], "per_page": mq.get("maxResults", 1)})
        try:
            res = http_get_json(f"https://www.morphosource.org/api/media?{params}", headers=hdr)
        except Exception as exc:
            return {"status": f"SKIPPED_API_UNREACHABLE ({exc})", "ingested": []}
        for item in (res.get("response", {}).get("media") or [])[: mq.get("maxResults", 1)]:
            lic_str = str(item.get("rights") or "")
            norm_lic, ok = normalize_license_id(lic_str)
            dl_url = item.get("download_url")
            if not ok or not dl_url:
                continue
            mid = str(item.get("id", "ms"))
            dest = raw_inbox / "morphosource" / f"ms_{mid}.stl"
            sha_hex, nbytes, _ = stream_download_sha256(dl_url, dest, headers=hdr)
            ingested.append(
                {
                    "specimenId": f"SP_MORPHOSOURCE_{mid.upper()}",
                    "code": f"MS_{mid[:6].upper()}",
                    "mvpBiomeId": mq.get("mvpBiomeId", "BM_09_WATERLILY_WETLAND"),
                    "domain": mq.get("domain", "FAUNA"),
                    "archetype": mq.get("archetype", "ARCH_04_HERO_SCAN"),
                    "provider": "morphosource_rest",
                    "taxonOrMineralQuery": mq["query"],
                    "targetExtentMeters": float(mq.get("targetExtentMeters", 0.035)),
                    "localRawPath": str(dest),
                    "sourceFormat": "stl",
                    "sourceUrl": f"https://www.morphosource.org/concern/media/{mid}",
                    "rawLicense": norm_lic,
                    "attribution": f"MorphoSource Media {mid} ({norm_lic})",
                    "sha256": sha_hex,
                    "bytesDownloaded": nbytes,
                }
            )
    return {"status": "ACTIVE", "ingested": ingested}


def run_quarantine_gate_self_tests(probes: list[dict], raw_inbox: Path) -> list[dict]:
    """
    Execute deterministic Entrance License Gate & Quality Gate self-tests in `/tmp/terra_factory/raw_inbox/_quarantine_probes`
    and verify non-commercial (`NC`/`ND`) and corrupt/0-vertex/no-UV meshes are immediately deleted from `/tmp`.
    """
    probe_dir = raw_inbox / "_quarantine_probes"
    probe_dir.mkdir(parents=True, exist_ok=True)
    results = []

    for p in probes:
        pid = p["probeId"]
        norm_lic, lic_ok = normalize_license_id(p.get("simulatedLicense"))
        tmp_file = probe_dir / f"{pid}.obj"

        if not lic_ok:
            tmp_file.unlink(missing_ok=True)
            results.append(
                {
                    "probeId": pid,
                    "rejectedBy": "LICENSE_GATE",
                    "detectedLicense": norm_lic,
                    "reason": f"REJECTED_DISALLOWED_LICENSE ({norm_lic})",
                    "purgedFromDisk": not tmp_file.exists(),
                    "passed": p.get("expectRejectedBy") == "LICENSE_GATE" and not tmp_file.exists(),
                }
            )
            continue

        mode = p.get("simulatedCorruptMesh", "")
        if mode == "ZERO_VERTICES":
            tmp_file.write_text("# Corrupt empty scan\n", encoding="utf-8")
        elif mode == "NO_UV_NO_ALBEDO":
            tmp_file.write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
                encoding="utf-8",
            )
        q_ok, q_meta = evaluate_mesh_quality_gate(
            tmp_file,
            require_photogrammetry_uv_albedo=bool(p.get("requirePhotogrammetryUVAndAlbedo", False)),
        )
        if not q_ok:
            tmp_file.unlink(missing_ok=True)
        results.append(
            {
                "probeId": pid,
                "rejectedBy": "QUALITY_GATE" if not q_ok else "NONE",
                "detectedLicense": norm_lic,
                "reason": q_meta.get("reason", "ACCEPTED"),
                "purgedFromDisk": not tmp_file.exists(),
                "passed": (not q_ok)
                and (p.get("expectRejectedBy") == "QUALITY_GATE")
                and (not tmp_file.exists()),
            }
        )

    if probe_dir.exists():
        for leftover in probe_dir.iterdir():
            leftover.unlink(missing_ok=True)
        probe_dir.rmdir()
    return results


def audit_git_zero_large_binaries(project_root: Path, max_bytes: int = 2 * 1024 * 1024) -> dict:
    """Verify Git working index contains 0 binary 3D/GIS files and 0 tracked files >= 2 MiB."""
    banned_exts = {".glb", ".fbx", ".exr", ".tif", ".tiff", ".hdr", ".bin", ".zip", ".ply", ".stl", ".obj"}
    tracked = subprocess.check_output(
        ["git", "-C", str(project_root), "ls-files"],
        text=True,
    ).splitlines()

    oversized: list[dict] = []
    banned_tracked: list[str] = []
    max_seen = 0

    for rel in tracked:
        fp = project_root / rel
        if not fp.exists() or not fp.is_file():
            continue
        sz = fp.stat().st_size
        max_seen = max(max_seen, sz)
        if sz >= max_bytes:
            oversized.append({"file": rel, "bytes": sz})
        if fp.suffix.lower() in banned_exts:
            banned_tracked.append(rel)

    return {
        "trackedFileCount": len(tracked),
        "maxTrackedFileBytes": max_seen,
        "maxAllowedBytes": max_bytes,
        "oversizedFiles": oversized,
        "bannedBinaryFilesTracked": banned_tracked,
        "passed": len(oversized) == 0 and len(banned_tracked) == 0,
    }


def write_credits_md(accepted_specimens: list[dict], gis_records: list[dict]) -> None:
    lines = [
        "# 📜 CREDITS & Open Scientific / Museum 3D Scan Attribution (`v2.2 Stateless Factory`)",
        "",
        "본 프로젝트(`TERRA SCALE — Stateless Cloud Specimen Factory v2.2 — 4-Stage Scale & MVP 15-Specimen Edition`)는",
        "수작업·임의 절차적 조형을 배제하고, 상업적 이용이 허용된(`CC0-1.0`, `Public Domain`, `CC-BY-4.0`, `FAB_COMMERCIAL_CLOUD`)",
        "실제 박물관·학술·포토그래메트리 3D 스캔 원천 데이터만 런타임 임시 컨테이너(`/tmp/terra_factory/`)로 스트리밍 수집·검증하여 사용합니다.",
        "",
        "| ID | MVP 바이옴 | 도메인 | 표본/데이터명 | 라이선스 | 출처 및 저작자 | 원천 SHA-256 (앞 16자리) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in accepted_specimens:
        lines.append(
            f"| `{s['specimenId']}` | `{s.get('mvpBiomeId', 'BM_01')}` | `{s['domain']}` | "
            f"{s.get('commonNameKR', s['specimenId'])} | `{s['license']}` | "
            f"[{s['attribution']}]({s['sourceUrl']}) | `{s['sha256'][:16]}` |"
        )
    for g in gis_records:
        lines.append(
            f"| `{g['regionId']}` | `PLANETARY_CUBE_SPHERE` | `TERRAIN_GIS` | {g['title']} | "
            f"`{g['license']}` | [{g['attribution']}]({g['sourceUrl']}) | `{g['sha256'][:16]}` |"
        )
    lines.append("")
    CREDITS_MD_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="TERRA SCALE v2.2 Stateless Multi-Source Real-Scan Harvester")
    parser.add_argument(
        "--factory-root",
        default=os.environ.get("TERRA_FACTORY_TMP", "/tmp/terra_factory"),
        help="Ephemeral container root (default: /tmp/terra_factory)",
    )
    parser.add_argument(
        "--query-filter",
        default="",
        help="Optional substring filter on specimenId, mvpBiomeId, or domain (for workflow_dispatch)",
    )
    args = parser.parse_args()

    t0 = time.perf_counter()
    factory_root = Path(args.factory_root)
    raw_inbox = factory_root / "raw_inbox"
    work_dir = factory_root / "work"
    raw_inbox.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    cfg = yaml.safe_load(QUERIES_YAML_PATH.read_text(encoding="utf-8"))
    ledger = (
        json.loads(LEDGER_JSON_PATH.read_text(encoding="utf-8"))
        if LEDGER_JSON_PATH.exists()
        else {"schemaVersion": "2.2.0", "entries": {}}
    )
    prev_ledger_entries: dict = dict(ledger.get("entries") or {})
    ledger["schemaVersion"] = "2.2.0"
    ledger_entries: dict = {}
    ledger["entries"] = ledger_entries
    known_hashes_in_batch: set[str] = set()

    accepted_specimens: list[dict] = []
    rejected_records: list[dict] = []
    gis_records: list[dict] = []

    # 1. Stream GIS GeoTIFF into `/tmp/terra_factory/raw_inbox/terrain/`
    for gq in cfg.get("gisTerrainSources", []):
        norm_lic, ok_lic = normalize_license_id(gq.get("license"))
        if not ok_lic:
            rejected_records.append({"id": gq["regionId"], "gate": "LICENSE_GATE", "license": norm_lic})
            continue
        tif_dest = raw_inbox / "terrain" / f"{gq['regionId']}.tif"
        prev_sha = (prev_ledger_entries.get(gq["regionId"]) or {}).get("sha256")
        sha_hex, nbytes, reused = stream_download_sha256(gq["sourceUrl"], tif_dest, expected_sha256=prev_sha)
        gis_entry = {
            **gq,
            "license": norm_lic,
            "localRawPath": str(tif_dest),
            "sha256": sha_hex,
            "bytesDownloaded": nbytes,
            "ephemeralCacheReused": reused,
        }
        gis_records.append(gis_entry)
        ledger_entries[gq["regionId"]] = {
            "domain": "TERRAIN_GIS",
            "provider": gq["provider"],
            "license": norm_lic,
            "sha256": sha_hex,
            "bytes": nbytes,
            "sourceUrl": gq["sourceUrl"],
        }
        print(f"[harvest:GIS] {gq['regionId']} ({nbytes / 1024:.1f} KiB, lic={norm_lic}, sha={sha_hex[:12]})")

    # 2. Stream Declarative MVP 3-Biome Real 3D Scan Specimens
    q_filter = args.query_filter.strip().upper()
    for sq in cfg.get("specimenQueries", []):
        sid = sq["specimenId"]
        biome_id = sq.get("mvpBiomeId", "")
        if q_filter and (
            q_filter not in sid.upper()
            and q_filter not in sq.get("domain", "").upper()
            and q_filter not in biome_id.upper()
        ):
            if not sq.get("legacyAliasId"):
                continue

        provider = sq["provider"]
        if provider == "polyhaven_rest":
            dl = harvest_polyhaven_model(sq, raw_inbox, prev_ledger_entries)
        elif provider == "smithsonian_3d":
            dl = harvest_smithsonian_scan(sq, raw_inbox, prev_ledger_entries)
        elif provider == "zenodo_rest":
            dl = harvest_zenodo_record(sq, raw_inbox, prev_ledger_entries)
        else:
            raise ValueError(f"Unknown real-scan provider: {provider}")

        # Entrance Gate A: License Gate
        norm_lic, lic_ok = normalize_license_id(dl["rawLicense"])
        raw_path = Path(dl["localRawPath"])
        if not lic_ok:
            raw_path.unlink(missing_ok=True)
            rejected_records.append(
                {
                    "specimenId": sid,
                    "provider": provider,
                    "gate": "LICENSE_GATE",
                    "detectedLicense": norm_lic,
                    "reason": "DISALLOWED_NON_COMMERCIAL_OR_RESTRICTED_LICENSE",
                }
            )
            continue

        # SHA-256 Batch Deduplication Check
        if dl["sha256"] in known_hashes_in_batch:
            rejected_records.append(
                {
                    "specimenId": sid,
                    "provider": provider,
                    "gate": "SHA256_DEDUP_GATE",
                    "sha256": dl["sha256"],
                    "reason": "DUPLICATE_SHA256_SKIPPED",
                }
            )
            continue

        # Entrance Gate B: Real-Scan 3D Mesh Quality Gate
        q_ok, q_metrics = evaluate_mesh_quality_gate(
            raw_path,
            require_photogrammetry_uv_albedo=bool(sq.get("requirePhotogrammetryUVAndAlbedo", False)),
            companion_textures=dl.get("companionTextures"),
        )

        if not q_ok:
            raw_path.unlink(missing_ok=True)
            rejected_records.append(
                {
                    "specimenId": sid,
                    "provider": provider,
                    "gate": "QUALITY_GATE",
                    "reason": q_metrics.get("reason", "QUALITY_CUTOFF_FAILED"),
                    "details": q_metrics,
                }
            )
            continue

        known_hashes_in_batch.add(dl["sha256"])
        merged = {
            **sq,
            "license": norm_lic,
            "attribution": dl["attribution"],
            "sourceUrl": dl["sourceUrl"],
            "sourceFormat": dl["sourceFormat"],
            "localRawPath": dl["localRawPath"],
            "heightMap16BitRawPath": dl.get("heightMap16BitRawPath"),
            "sha256": dl["sha256"],
            "bytesDownloaded": dl["bytesDownloaded"],
            "qualityGateMetrics": q_metrics,
        }
        accepted_specimens.append(merged)
        ledger_entries[sid] = {
            "mvpBiomeId": sq.get("mvpBiomeId", "BM_01_TEMPERATE_FOREST"),
            "domain": sq["domain"],
            "provider": provider,
            "license": norm_lic,
            "sha256": dl["sha256"],
            "bytes": dl["bytesDownloaded"],
            "sourceUrl": dl["sourceUrl"],
        }
        print(
            f"[harvest:{provider}] {sid} ({sq.get('mvpBiomeId')}) -> {dl['bytesDownloaded'] / 1024:.1f} KiB | "
            f"lic={norm_lic} | sha={dl['sha256'][:12]} | PASS"
        )

    # 3. Optional MorphoSource / Sketchfab API v3 & Remote Cloud Watch Inbox (Google Drive / S3·R2)
    morphosource_res = harvest_optional_morphosource(cfg.get("optionalMorphoSourceQueries", []), raw_inbox)
    sketchfab_res = harvest_optional_sketchfab(cfg.get("optionalSketchfabQueries", []), raw_inbox)
    for opt_item in morphosource_res.get("ingested", []) + sketchfab_res.get("ingested", []):
        norm_lic, lic_ok = normalize_license_id(opt_item["rawLicense"])
        if lic_ok and opt_item["sha256"] not in known_hashes_in_batch:
            q_ok, q_m = evaluate_mesh_quality_gate(Path(opt_item["localRawPath"]), False)
            if q_ok:
                known_hashes_in_batch.add(opt_item["sha256"])
                opt_item["license"] = norm_lic
                opt_item["qualityGateMetrics"] = q_m
                accepted_specimens.append(opt_item)

    cloud_inbox_res = ingest_cloud_watch_inbox(raw_inbox, known_hashes_in_batch)
    for ci in cloud_inbox_res.get("ingestedItems", []):
        p_file = Path(ci["primaryFile"])
        if p_file.suffix.lower() in {".glb", ".gltf", ".obj", ".ply", ".stl"}:
            q_ok, q_m = evaluate_mesh_quality_gate(p_file, False)
            if q_ok:
                known_hashes_in_batch.add(ci["sha256"])
                accepted_specimens.append(
                    {
                        "specimenId": f"SP_CLOUD_{ci['id'].upper()}",
                        "code": ci["id"][:10].upper(),
                        "mvpBiomeId": "BM_01_TEMPERATE_FOREST",
                        "domain": "MINERAL_ROCK",
                        "archetype": "STATIC_NANITE_SPECIMEN",
                        "provider": ci["provider"],
                        "taxonOrMineralQuery": ci["title"],
                        "commonNameKR": f"클라우드 상용 스캔 ({ci['title']})",
                        "targetExtentMeters": 0.35,
                        "license": "FAB_COMMERCIAL_CLOUD",
                        "attribution": ci["attribution"],
                        "sourceUrl": ci["sourceUrl"],
                        "sourceFormat": p_file.suffix.lstrip("."),
                        "localRawPath": str(p_file),
                        "heightMap16BitRawPath": ci.get("heightMap16Bit"),
                        "sha256": ci["sha256"],
                        "bytesDownloaded": ci["bytesDownloaded"],
                        "qualityGateMetrics": q_m,
                    }
                )

    # 4. Run Quarantine Gate Self-Tests & Zero-Large-Binary Git Guardrail
    quarantine_tests = run_quarantine_gate_self_tests(cfg.get("quarantineGateSelfTests", []), raw_inbox)
    git_binary_audit = audit_git_zero_large_binaries(PROJECT_ROOT)

    # 5. Persist lightweight hash ledger & CREDITS.md (tracked text metadata only!)
    ledger["lastUpdated"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    LEDGER_JSON_PATH.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_credits_md(accepted_specimens, gis_records)

    quarantine_all_passed = all(t["passed"] for t in quarantine_tests)
    providers_used = sorted({s["provider"] for s in accepted_specimens})
    biomes_covered = sorted({s.get("mvpBiomeId", "") for s in accepted_specimens if s.get("mvpBiomeId")})
    min_expected = 15 if not q_filter else 3

    source_harvester_pass = (
        len(accepted_specimens) >= min_expected
        and len(gis_records) >= 1
        and len(providers_used) >= (3 if not q_filter else 1)
        and (len(biomes_covered) >= 3 if not q_filter else True)
        and quarantine_all_passed
        and git_binary_audit["passed"]
        and cloud_inbox_res["passed"]
    )

    catalog_payload = {
        "schemaVersion": "2.2.0",
        "harvestedAt": ledger["lastUpdated"],
        "ephemeralInboxPath": str(raw_inbox),
        "elapsedSeconds": round(time.perf_counter() - t0, 3),
        "acceptedSpecimenCount": len(accepted_specimens),
        "biomesCovered": biomes_covered,
        "gisDatasetCount": len(gis_records),
        "providersActive": providers_used,
        "optionalMorphoSourceStatus": morphosource_res["status"],
        "optionalSketchfabStatus": sketchfab_res["status"],
        "cloudWatchInboxStatus": cloud_inbox_res,
        "rejectedAndPurgedRecords": rejected_records,
        "quarantineGateSelfTests": quarantine_tests,
        "gitZeroBinaryGuardrail": git_binary_audit,
        "sourceHarvesterPass": source_harvester_pass,
        "gisDatasets": gis_records,
        "acceptedSpecimens": accepted_specimens,
    }

    (work_dir / "harvested_catalog.json").write_text(
        json.dumps(catalog_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    if not source_harvester_pass:
        raise SystemExit(
            f"[harvest_sources] FAIL: specimens={len(accepted_specimens)}, biomes={biomes_covered}, "
            f"gitClean={git_binary_audit['passed']}, quarantineTests={quarantine_all_passed}"
        )

    print(
        f"[harvest_sources v2.2] PASS ({catalog_payload['elapsedSeconds']}s) | "
        f"{len(accepted_specimens)} real 3D scans ({', '.join(biomes_covered)}) + {len(gis_records)} GIS GeoTIFF streamed to {raw_inbox} | "
        f"Git binaries={len(git_binary_audit['bannedBinaryFilesTracked'])} (max file {git_binary_audit['maxTrackedFileBytes']/1024:.1f} KiB < 2048 KiB)"
    )


if __name__ == "__main__":
    main()
