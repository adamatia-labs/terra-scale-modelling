#!/usr/bin/env python3
"""
Stateless Remote Cloud Watch Inbox Connector (scripts/cloud_inbox_connector.py)
  - Replaces local `watch_fab/` directories with zero-local ephemeral streaming ingestion into
    `/tmp/terra_factory/raw_inbox/cloud_watch/`.
  - Supports two remote commercial scan providers via environment secrets:
      1) Google Drive Folder (`GDRIVE_SERVICE_ACCOUNT_JSON`, `GDRIVE_INBOX_FOLDER_ID`)
      2) S3-Compatible / Cloudflare R2 Bucket (`S3_ENDPOINT_URL`, `S3_BUCKET`,
         `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, optional `S3_REGION`, `S3_PREFIX`)
  - Uses pure stdlib + system `openssl` (AWS SigV4 & Google RS256 JWT) so zero extra heavy SDKs
    are required in ephemeral CI containers.
  - Gracefully passes with `SKIPPED_NO_SECRETS` when secrets are unset so public open-science
    connectors run standalone without manual setup.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ALLOWED_ARCHIVE_AND_MESH_EXTS = {".zip", ".glb", ".gltf", ".fbx", ".obj", ".ply", ".stl", ".exr", ".png"}
STREAM_CHUNK_BYTES = 1024 * 1024  # 1 MiB streaming chunks


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _mint_gdrive_access_token(sa_info: dict) -> str:
    """Mint a short-lived Google OAuth2 Drive read-only access token via system openssl RS256."""
    now = int(time.time())
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8"))
    claim = _b64url(
        json.dumps(
            {
                "iss": sa_info["client_email"],
                "scope": "https://www.googleapis.com/auth/drive.readonly",
                "aud": sa_info.get("token_uri", "https://oauth2.googleapis.com/token"),
                "iat": now,
                "exp": now + 3600,
            }
        ).encode("utf-8")
    )
    signing_input = f"{header}.{claim}".encode("ascii")

    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=True) as kf:
        kf.write(sa_info["private_key"])
        kf.flush()
        sig = subprocess.check_output(
            ["openssl", "dgst", "-sha256", "-sign", kf.name],
            input=signing_input,
        )
    assertion = f"{header}.{claim}.{_b64url(sig)}"

    body = urllib.parse.urlencode(
        {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        sa_info.get("token_uri", "https://oauth2.googleapis.com/token"),
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload["access_token"]


def _stream_to_file_sha256(req: urllib.request.Request, dest: Path) -> tuple[str, int]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    total = 0
    with urllib.request.urlopen(req, timeout=90) as resp, dest.open("wb") as out:
        while True:
            chunk = resp.read(STREAM_CHUNK_BYTES)
            if not chunk:
                break
            out.write(chunk)
            h.update(chunk)
            total += len(chunk)
    return h.hexdigest(), total


def _unpack_fab_zip_if_needed(downloaded_path: Path, extract_dir: Path) -> dict:
    """Extract Megascans/Fab zip bundle in ephemeral directory and locate primary mesh & 16-bit _H map."""
    if downloaded_path.suffix.lower() != ".zip":
        return {
            "primaryFile": str(downloaded_path),
            "heightMap16Bit": None,
            "extractedFiles": [downloaded_path.name],
        }

    extract_dir.mkdir(parents=True, exist_ok=True)
    extracted_names: list[str] = []
    primary_mesh: Path | None = None
    height_map: Path | None = None

    with zipfile.ZipFile(downloaded_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            safe_name = Path(member.filename).name
            if not safe_name or safe_name.startswith("."):
                continue
            target = extract_dir / safe_name
            with zf.open(member) as src, target.open("wb") as dst:
                while True:
                    buf = src.read(STREAM_CHUNK_BYTES)
                    if not buf:
                        break
                    dst.write(buf)
            extracted_names.append(safe_name)
            ext = target.suffix.lower()
            stem_low = target.stem.lower()
            if ext in {".glb", ".gltf", ".fbx", ".obj"} and primary_mesh is None:
                primary_mesh = target
            if ext in {".exr", ".png", ".tif", ".tiff"} and (
                stem_low.endswith("_h") or "disp" in stem_low or "height" in stem_low
            ):
                height_map = target

    # Remove compressed archive immediately after streaming extraction to keep /tmp footprint minimal
    downloaded_path.unlink(missing_ok=True)
    return {
        "primaryFile": str(primary_mesh or (extract_dir / extracted_names[0] if extracted_names else downloaded_path)),
        "heightMap16Bit": str(height_map) if height_map else None,
        "extractedFiles": extracted_names,
    }


def poll_google_drive_inbox(inbox_dir: Path, known_hashes: set[str]) -> list[dict]:
    raw_sa = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
    folder_id = os.environ.get("GDRIVE_INBOX_FOLDER_ID", "").strip()
    if not raw_sa or not folder_id:
        return []

    sa_info = json.loads(Path(raw_sa).read_text(encoding="utf-8")) if Path(raw_sa).exists() else json.loads(raw_sa)
    token = _mint_gdrive_access_token(sa_info)

    q = f"'{folder_id}' in parents and trashed = false"
    params = urllib.parse.urlencode(
        {
            "q": q,
            "pageSize": 50,
            "fields": "files(id,name,mimeType,size,sha256Checksum,md5Checksum)",
        }
    )
    list_req = urllib.request.Request(
        f"https://www.googleapis.com/drive/v3/files?{params}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(list_req, timeout=30) as resp:
        files = json.loads(resp.read().decode("utf-8")).get("files", [])

    ingested: list[dict] = []
    for f in files:
        name = f.get("name", "")
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED_ARCHIVE_AND_MESH_EXTS:
            continue
        remote_sha = (f.get("sha256Checksum") or "").lower()
        if remote_sha and remote_sha in known_hashes:
            continue

        file_id = f["id"]
        dl_dest = inbox_dir / "gdrive" / name
        dl_req = urllib.request.Request(
            f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(file_id)}?alt=media",
            headers={"Authorization": f"Bearer {token}"},
        )
        sha256_hex, nbytes = _stream_to_file_sha256(dl_req, dl_dest)
        if sha256_hex in known_hashes:
            dl_dest.unlink(missing_ok=True)
            continue

        unpacked = _unpack_fab_zip_if_needed(dl_dest, inbox_dir / "gdrive" / Path(name).stem)
        ingested.append(
            {
                "id": f"fab_gdrive_{Path(name).stem.lower()}",
                "provider": "cloud_inbox_gdrive",
                "remoteObjectId": file_id,
                "title": Path(name).stem,
                "license": "FAB_COMMERCIAL_CLOUD",
                "attribution": "Epic Games Fab / Quixel Megascans Commercial License (Cloud Watch Inbox)",
                "sourceUrl": f"gdrive://{folder_id}/{name}",
                "sha256": sha256_hex,
                "bytesDownloaded": nbytes,
                **unpacked,
            }
        )
    return ingested


def _aws_sigv4_headers(
    method: str,
    endpoint_url: str,
    canonical_uri: str,
    query_params: dict[str, str],
    access_key: str,
    secret_key: str,
    region: str = "auto",
) -> tuple[str, dict[str, str]]:
    parsed = urllib.parse.urlsplit(endpoint_url)
    host = parsed.netloc
    now = dt.datetime.now(dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")

    sorted_q = sorted((k, str(v)) for k, v in query_params.items())
    canonical_querystring = "&".join(
        f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}" for k, v in sorted_q
    )
    payload_hash = hashlib.sha256(b"").hexdigest()
    canonical_headers = f"host:{host}\nx-amz-content-sha256:{payload_hash}\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        [method, canonical_uri, canonical_querystring, canonical_headers, signed_headers, payload_hash]
    )

    credential_scope = f"{datestamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    def _sign(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), datestamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, "s3")
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    auth_header = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    full_url = f"{parsed.scheme}://{host}{canonical_uri}"
    if canonical_querystring:
        full_url += f"?{canonical_querystring}"
    return full_url, {
        "Host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
        "Authorization": auth_header,
    }


def poll_s3_r2_inbox(inbox_dir: Path, known_hashes: set[str]) -> list[dict]:
    endpoint = os.environ.get("S3_ENDPOINT_URL", "").strip().rstrip("/")
    bucket = os.environ.get("S3_BUCKET", "").strip()
    access_key = os.environ.get("AWS_ACCESS_KEY_ID", "").strip()
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip()
    region = os.environ.get("S3_REGION", "auto").strip() or "auto"
    prefix = os.environ.get("S3_PREFIX", "").strip()

    if not (endpoint and bucket and access_key and secret_key):
        return []

    list_uri = f"/{urllib.parse.quote(bucket)}"
    q_params = {"list-type": "2", "max-keys": "50"}
    if prefix:
        q_params["prefix"] = prefix
    list_url, headers = _aws_sigv4_headers("GET", endpoint, list_uri, q_params, access_key, secret_key, region)
    req = urllib.request.Request(list_url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        xml_bytes = resp.read()

    root = ET.fromstring(xml_bytes)
    ingested: list[dict] = []
    for elem in root.iter():
        if not elem.tag.endswith("Contents"):
            continue
        key_text = ""
        for child in elem:
            if child.tag.endswith("Key") and child.text:
                key_text = child.text
        if not key_text or key_text.endswith("/"):
            continue
        ext = Path(key_text).suffix.lower()
        if ext not in ALLOWED_ARCHIVE_AND_MESH_EXTS:
            continue

        encoded_key = "/".join(urllib.parse.quote(part, safe="-_.~") for part in key_text.split("/"))
        obj_uri = f"/{urllib.parse.quote(bucket)}/{encoded_key}"
        obj_url, obj_headers = _aws_sigv4_headers("GET", endpoint, obj_uri, {}, access_key, secret_key, region)
        dl_dest = inbox_dir / "s3_r2" / Path(key_text).name
        sha256_hex, nbytes = _stream_to_file_sha256(urllib.request.Request(obj_url, headers=obj_headers), dl_dest)
        if sha256_hex in known_hashes:
            dl_dest.unlink(missing_ok=True)
            continue

        unpacked = _unpack_fab_zip_if_needed(dl_dest, inbox_dir / "s3_r2" / Path(key_text).stem)
        ingested.append(
            {
                "id": f"fab_s3_{Path(key_text).stem.lower()}",
                "provider": "cloud_inbox_s3_r2",
                "remoteObjectId": key_text,
                "title": Path(key_text).stem,
                "license": "FAB_COMMERCIAL_CLOUD",
                "attribution": "Epic Games Fab / Quixel Megascans Commercial License (S3/R2 Watch Inbox)",
                "sourceUrl": f"s3://{bucket}/{key_text}",
                "sha256": sha256_hex,
                "bytesDownloaded": nbytes,
                **unpacked,
            }
        )
    return ingested


def ingest_cloud_watch_inbox(raw_inbox_root: Path, known_hashes: set[str]) -> dict:
    """
    Entry point invoked by `scripts/harvest_sources.py`.
    Checks configured cloud storage secrets and streams new Fab/Megascans packages into
    `/tmp/terra_factory/raw_inbox/cloud_watch/`.
    """
    cloud_dir = raw_inbox_root / "cloud_watch"
    providers_configured: list[str] = []

    has_gdrive = bool(
        os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
        and os.environ.get("GDRIVE_INBOX_FOLDER_ID", "").strip()
    )
    has_s3 = bool(
        os.environ.get("S3_ENDPOINT_URL", "").strip()
        and os.environ.get("S3_BUCKET", "").strip()
        and os.environ.get("AWS_ACCESS_KEY_ID", "").strip()
        and os.environ.get("AWS_SECRET_ACCESS_KEY", "").strip()
    )

    if has_gdrive:
        providers_configured.append("google_drive_service_account")
    if has_s3:
        providers_configured.append("s3_r2_compatible_bucket")

    if not providers_configured:
        return {
            "status": "SKIPPED_NO_SECRETS",
            "message": "No GDRIVE_* or S3_* cloud watch secrets configured; proceeding with public scientific/scan APIs.",
            "providersConfigured": [],
            "ingestedCount": 0,
            "ingestedItems": [],
            "errors": [],
            "passed": True,
        }

    ingested_all: list[dict] = []
    errors: list[str] = []

    if has_gdrive:
        try:
            ingested_all.extend(poll_google_drive_inbox(cloud_dir, known_hashes))
        except Exception as exc:
            errors.append(f"GDrive inbox error: {exc}")

    if has_s3:
        try:
            ingested_all.extend(poll_s3_r2_inbox(cloud_dir, known_hashes))
        except Exception as exc:
            errors.append(f"S3/R2 inbox error: {exc}")

    return {
        "status": "ACTIVE" if not errors else "PARTIAL_ERROR",
        "providersConfigured": providers_configured,
        "ingestedCount": len(ingested_all),
        "ingestedItems": ingested_all,
        "errors": errors,
        "passed": len(errors) == 0,
    }


if __name__ == "__main__":
    tmp_root = Path(os.environ.get("TERRA_FACTORY_TMP", "/tmp/terra_factory")) / "raw_inbox"
    res = ingest_cloud_watch_inbox(tmp_root, set())
    print(json.dumps(res, indent=2, ensure_ascii=False))
