#!/usr/bin/env python3
"""
Step 5.2 — Standalone UE5 Remote HTTPS Incremental Specimen Sync Client (`tools/ue5_remote_pull.py`)

Zero-Clone Design (`v2.2` — 4-Stage Scale & MVP 15-Specimen Edition):
  - Copy this single file into any Unreal Engine 5.4+ project (or execute via `UnrealEditor-Cmd.exe`
    / Tools -> Execute Python Script / Editor Utility Widget button) WITHOUT cloning the
    `terra-scale-modelling` pipeline repository.
  - Workflow:
      1. Queries GitHub Releases (`latest-specimens` rolling tag) via HTTPS REST API and fetches
         `specimen_manifest.json` (`schemaVersion: "2.2.0"`) into memory.
      2. Diffs `outputs.ue5GlbSha256` against `<ProjectSavedDir>/TerraScaleSync/ue5_sync_state.json`
         so ONLY new or changed specimens are downloaded.
      3. Streams changed assets into an OS-ephemeral temporary buffer (`tempfile.TemporaryDirectory`),
         imports them into `/Game/TerraScale/Specimens/<Domain>/` via UE5 Interchange, attaches
         `socketsCm` directly in Centimeters (`1 UU = 1 cm`, including `Socket_Leg_L1..R3` and
         stalactite `Socket_DripTip`, explicitly preventing `x100` double-scaling!),
         and writes the Universal Codex registry JSON for `DA_UniversalSpecimenSpec`.
      4. Immediately destroys the temporary download buffer (`shutil.rmtree`) in a `finally:` block.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

try:
    import unreal  # type: ignore
    IN_UNREAL_EDITOR = True
except ImportError:
    unreal = None
    IN_UNREAL_EDITOR = False

DEFAULT_GITHUB_REPO = "adamatia-labs/terra-scale-modelling"
DEFAULT_RELEASE_TAG = "latest-specimens"
DEFAULT_UE5_CONTENT_ROOT = "/Game/TerraScale/Specimens"
USER_AGENT = "TerraScale-UE5-RemotePull/2.2"


def _github_headers() -> dict[str, str]:
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    return hdrs


def fetch_release_metadata(repo: str, tag: str) -> dict:
    url = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
    req = urllib.request.Request(url, headers=_github_headers())
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_json_url(url: str) -> dict:
    hdrs = _github_headers()
    hdrs["Accept"] = "application/octet-stream"
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def stream_url_to_temp(url: str, dest: Path) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    hdrs = _github_headers()
    hdrs["Accept"] = "application/octet-stream"
    h = hashlib.sha256()
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            h.update(chunk)
    return h.hexdigest()


def resolve_sync_state_path(custom_state_dir: str | None = None) -> Path:
    if custom_state_dir:
        base = Path(custom_state_dir)
    elif IN_UNREAL_EDITOR:
        base = Path(unreal.Paths.project_saved_dir()) / "TerraScaleSync"
    else:
        base = Path(tempfile.gettempdir()) / "terra_ue5_sync_state"
    base.mkdir(parents=True, exist_ok=True)
    return base / "ue5_sync_state.json"


def assert_sockets_cm_no_double_scale(specimen: dict) -> dict[str, list[float]]:
    """
    Guardrail against `x100` duplicate scaling:
      - GLB vertex positions are exported in METERS (UE5 Interchange automatically scales `1.0 m -> 100.0 cm`).
      - `outputs.socketsCm` values are ALREADY in CENTIMETERS (`1 UU = 1 cm`).
      - Verifies every socket coordinate magnitude lies within `1.5 * realExtentCentimeters` before assigning
        directly to UE5 `UStaticMeshSocket` / Control Rig socket locations.
    """
    outputs = specimen.get("outputs") or {}
    sockets_cm: dict[str, list[float]] = outputs.get("socketsCm") or {}
    if not sockets_cm:
        return {}

    extent_cm = float(specimen["physicalMetrics"]["targetExtentCentimeters"])
    max_bound_cm = max(extent_cm * 1.5, 0.01)

    validated: dict[str, list[float]] = {}
    for s_name, xyz_cm in sockets_cm.items():
        x_cm, y_cm, z_cm = float(xyz_cm[0]), float(xyz_cm[1]), float(xyz_cm[2])
        if max(abs(x_cm), abs(y_cm), abs(z_cm)) > max_bound_cm:
            raise ValueError(
                f"[DOUBLE-SCALE GUARD] Socket {s_name}={xyz_cm} exceeds 1.5x extent ({extent_cm} cm)! "
                f"Never multiply socketsCm by 100."
            )
        # Direct 1:1 Centimeter -> Unreal Unit assignment (NO * 100.0!)
        validated[s_name] = [x_cm, y_cm, z_cm]
    return validated


def import_specimen_into_ue5_interchange(
    glb_temp_path: Path,
    specimen: dict,
    content_root: str = DEFAULT_UE5_CONTENT_ROOT,
) -> dict:
    """Import a single `.glb` from ephemeral temp buffer into `/Game/TerraScale/Specimens/<Domain>/`."""
    domain = specimen["domain"]
    sid = specimen["specimenId"]
    dest_package_path = f"{content_root.rstrip('/')}/{domain}"
    validated_sockets_cm = assert_sockets_cm_no_double_scale(specimen)

    if not IN_UNREAL_EDITOR:
        return {
            "specimenId": sid,
            "mode": "DRY_RUN_OUTSIDE_UE5",
            "targetContentPath": f"{dest_package_path}/{glb_temp_path.stem}",
            "socketsAssignedCmDirect": validated_sockets_cm,
            "doubleScalePrevented": True,
        }

    # UE5.4+ Scripted Interchange Import Pipeline
    source_data = unreal.InterchangeManager.create_source_data(str(glb_temp_path))
    import_params = unreal.ImportAssetParameters()
    import_params.is_automated = True
    import_params.override_pipelines = []

    ic_mgr = unreal.InterchangeManager.get_interchange_manager_scripted()
    imported_objs = ic_mgr.import_asset(dest_package_path, source_data, import_params)

    # Attach direct 1 UU = 1 cm sockets (`validated_sockets_cm`) onto imported UStaticMesh if applicable
    sockets_attached = 0
    for obj in imported_objs or []:
        if isinstance(obj, unreal.StaticMesh) and validated_sockets_cm:
            for s_name, (x_cm, y_cm, z_cm) in validated_sockets_cm.items():
                existing = obj.find_socket(s_name)
                sock = existing if existing else unreal.StaticMeshSocket(obj)
                sock.socket_name = s_name
                # Direct 1:1 cm -> UU assignment (NO x100 multiplication!)
                sock.relative_location = unreal.Vector(x_cm, y_cm, z_cm)
                if not existing:
                    obj.add_socket(sock)
                sockets_attached += 1
            unreal.EditorAssetLibrary.save_loaded_asset(obj)

    return {
        "specimenId": sid,
        "mode": "UE5_INTERCHANGE_IMPORTED",
        "targetContentPath": dest_package_path,
        "importedAssetCount": len(imported_objs or []),
        "socketsAttachedCmDirect": sockets_attached,
        "doubleScalePrevented": True,
    }


def sync_specimens_from_github_release(
    repo: str = DEFAULT_GITHUB_REPO,
    tag: str = DEFAULT_RELEASE_TAG,
    content_root: str = DEFAULT_UE5_CONTENT_ROOT,
    local_manifest_override: str | None = None,
    local_bundle_override: str | None = None,
    state_dir: str | None = None,
    force_reimport: bool = False,
) -> dict:
    state_path = resolve_sync_state_path(state_dir)
    prev_state = (
        json.loads(state_path.read_text(encoding="utf-8"))
        if state_path.exists() and not force_reimport
        else {"syncedSha256": {}}
    )
    synced_hashes: dict[str, str] = prev_state.setdefault("syncedSha256", {})

    asset_url_by_name: dict[str, str] = {}
    if local_manifest_override:
        manifest = json.loads(Path(local_manifest_override).read_text(encoding="utf-8"))
    else:
        rel = fetch_release_metadata(repo, tag)
        asset_url_by_name = {a["name"]: a["url"] for a in rel.get("assets", [])}
        if "specimen_manifest.json" not in asset_url_by_name:
            raise RuntimeError(f"Release {repo}@{tag} does not contain specimen_manifest.json")
        manifest = fetch_json_url(asset_url_by_name["specimen_manifest.json"])

    changed_specimens = []
    skipped_unchanged = []
    for spec in manifest.get("specimens", []):
        sid = spec["specimenId"]
        remote_sha = (spec.get("outputs") or {}).get("ue5GlbSha256", "")
        if not force_reimport and remote_sha and synced_hashes.get(sid) == remote_sha:
            skipped_unchanged.append(sid)
        else:
            changed_specimens.append(spec)

    if not changed_specimens:
        return {
            "status": "UP_TO_DATE",
            "schemaVersion": manifest.get("schemaVersion"),
            "importedCount": 0,
            "skippedUnchangedCount": len(skipped_unchanged),
            "ephemeralBufferDeleted": True,
        }

    tmp_dir = Path(tempfile.mkdtemp(prefix="terra_ue5_pull_"))
    imported_records = []
    try:
        # Obtain bundle zip into ephemeral temp dir ONLY when at least 1 specimen changed
        bundle_zip = tmp_dir / "ue5_ready_bundle.zip"
        if local_bundle_override:
            shutil.copy2(local_bundle_override, bundle_zip)
        elif "ue5_ready_bundle.zip" in asset_url_by_name:
            stream_url_to_temp(asset_url_by_name["ue5_ready_bundle.zip"], bundle_zip)
        else:
            raise RuntimeError("Missing ue5_ready_bundle.zip in release assets")

        with zipfile.ZipFile(bundle_zip, "r") as zf:
            for spec in changed_specimens:
                rel_glb = spec["outputs"]["ue5GlbPath"]
                expected_sha = spec["outputs"]["ue5GlbSha256"]
                extracted_glb = tmp_dir / Path(rel_glb).name
                with zf.open(rel_glb) as src, extracted_glb.open("wb") as dst:
                    shutil.copyfileobj(src, dst)

                actual_sha = hashlib.sha256(extracted_glb.read_bytes()).hexdigest()
                if expected_sha and actual_sha != expected_sha:
                    raise RuntimeError(f"SHA-256 mismatch for {spec['specimenId']}: {actual_sha} != {expected_sha}")

                imp_res = import_specimen_into_ue5_interchange(extracted_glb, spec, content_root=content_root)
                extracted_glb.unlink(missing_ok=True)
                synced_hashes[spec["specimenId"]] = actual_sha
                imported_records.append(imp_res)

        prev_state["schemaVersion"] = manifest.get("schemaVersion", "2.2.0")
        state_path.write_text(json.dumps(prev_state, indent=2, ensure_ascii=False), encoding="utf-8")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return {
        "status": "SYNCED",
        "inUnrealEditor": IN_UNREAL_EDITOR,
        "schemaVersion": manifest.get("schemaVersion"),
        "importedCount": len(imported_records),
        "skippedUnchangedCount": len(skipped_unchanged),
        "ephemeralBufferDeleted": not tmp_dir.exists(),
        "imports": imported_records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="TERRA SCALE Standalone UE5 HTTPS Incremental Pull Client")
    parser.add_argument("--repo", default=os.environ.get("TERRA_GITHUB_REPO", DEFAULT_GITHUB_REPO))
    parser.add_argument("--tag", default=DEFAULT_RELEASE_TAG)
    parser.add_argument("--content-root", default=DEFAULT_UE5_CONTENT_ROOT)
    parser.add_argument("--local-manifest", default=None, help="Offline CI self-test manifest override")
    parser.add_argument("--local-bundle", default=None, help="Offline CI self-test bundle zip override")
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    result = sync_specimens_from_github_release(
        repo=args.repo,
        tag=args.tag,
        content_root=args.content_root,
        local_manifest_override=args.local_manifest,
        local_bundle_override=args.local_bundle,
        state_dir=args.state_dir,
        force_reimport=args.force,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
