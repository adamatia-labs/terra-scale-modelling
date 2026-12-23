#!/usr/bin/env python3
"""
Step 2 — Universal Taxonomic, Geological & 4-Stage Scale Notch Binder (`scripts/bind_specimen_metadata.py`)
Stateless Cloud Specimen Factory v2.2 (4-Stage Scale & MVP 15-Specimen Edition)

  - Consumes `/tmp/terra_factory/work/harvested_catalog.json` emitted by `scripts/harvest_sources.py`.
  - Queries live public scientific registries:
      1) GBIF Species Match API (`https://api.gbif.org/v1/species/match`) for `FAUNA`, `FLORA`, `FUNGI`
      2) Wikidata Entity Search & Claims API (`https://www.wikidata.org/w/api.php`) for multilingual names,
         QIDs, geological mineral classifications, and housing material unlock keys (`unlocksHousingMaterial`)
  - Maps every specimen (`targetExtentMeters`: `0.004m ~ 15.0m`) onto the unified 4-Stage Ground Scale System:
      - `Notch 1`: `1.70 m` (`S = 1.0000`, Human macro explorer)
      - `Notch 2`: `0.18 m` (`S = 0.1059`, `18 cm` Butterfly / Fern / Waterlily flower)
      - `Notch 3`: `0.035 m` (`S = 0.0206`, `3.5 cm` Tree frog / Bioluminescent mushroom / Mineral crystal cluster)
      - `Notch 4`: `0.007 m` (`S = 0.0041`, `7.0 mm` Carpenter ant / Ladybug / Haircap moss / 6mm Water droplet
        + `1.0x ~ 2.5x` RMB optical zoom)
  - Emits `specimen_manifest.json` (`schemaVersion: "2.2.0"`).
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "TerraScaleSpecimenFactory/2.2 (+https://github.com/adamatia-labs/terra-scale-modelling)"

# Unified v2.2 4-Stage Ground Scale System (`0.2mm` microbial regime retired; +15km Globe separated to `M` orbit mode)
NOTCH_4STAGE_METERS: dict[int, float] = {
    1: 1.700,   # Notch 1: 1.70 m  (S = 1.0000)
    2: 0.180,   # Notch 2: 18.0 cm (S = 0.1059)
    3: 0.035,   # Notch 3: 3.50 cm (S = 0.0206)
    4: 0.007,   # Notch 4: 7.00 mm (S = 0.0041 + 1.0x~2.5x optical zoom)
}

NOTCH_SCALE_FACTORS: dict[int, float] = {
    1: 1.0000,
    2: 0.1059,
    3: 0.0206,
    4: 0.0041,
}

KINGDOM_TO_DOMAIN = {
    "animalia": "FAUNA",
    "metazoa": "FAUNA",
    "plantae": "FLORA",
    "viridiplantae": "FLORA",
    "fungi": "FUNGI",
}


def _http_get_json(url: str, timeout: float = 15.0) -> dict:
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if attempt == 2:
                return {}
            time.sleep(0.5 * (attempt + 1))
    return {}


def query_gbif_species(taxon_query: str) -> dict:
    params = urllib.parse.urlencode({"name": taxon_query, "verbose": "false"})
    data = _http_get_json(f"https://api.gbif.org/v1/species/match?{params}")
    if not data or data.get("matchType") == "NONE":
        return {}
    kingdom = str(data.get("kingdom") or "")
    return {
        "gbifUsageKey": data.get("usageKey"),
        "scientificName": data.get("canonicalName") or data.get("scientificName") or taxon_query,
        "scientificNameAuthorship": data.get("scientificName") or taxon_query,
        "matchType": data.get("matchType"),
        "rank": data.get("rank"),
        "kingdom": kingdom,
        "phylum": data.get("phylum"),
        "class": data.get("class"),
        "order": data.get("order"),
        "family": data.get("family"),
        "genus": data.get("genus"),
        "inferredDomain": KINGDOM_TO_DOMAIN.get(kingdom.lower()),
    }


def query_wikidata_entity(search_term: str) -> dict:
    params = urllib.parse.urlencode(
        {
            "action": "wbsearchentities",
            "search": search_term,
            "language": "en",
            "format": "json",
            "limit": 1,
        }
    )
    res = _http_get_json(f"https://www.wikidata.org/w/api.php?{params}")
    hits = res.get("search") or []
    if not hits:
        return {}
    qid = hits[0].get("id")
    if not qid:
        return {}

    ent_params = urllib.parse.urlencode(
        {
            "action": "wbgetentities",
            "ids": qid,
            "props": "labels|descriptions",
            "languages": "ko|en",
            "format": "json",
        }
    )
    ent_res = _http_get_json(f"https://www.wikidata.org/w/api.php?{ent_params}")
    entity = (ent_res.get("entities") or {}).get(qid) or {}
    labels = entity.get("labels") or {}
    descs = entity.get("descriptions") or {}
    return {
        "wikidataQid": qid,
        "wikidataUri": f"https://www.wikidata.org/entity/{qid}",
        "labelKO": (labels.get("ko") or {}).get("value"),
        "labelEN": (labels.get("en") or {}).get("value") or hits[0].get("label"),
        "descriptionKO": (descs.get("ko") or {}).get("value"),
        "descriptionEN": (descs.get("en") or {}).get("value") or hits[0].get("description"),
    }


def compute_4stage_optical_notch_band(
    target_extent_m: float,
    domain: str,
    archetype: str,
) -> dict:
    """
    Invert real specimen size `target_extent_m` (`0.004m ~ 15.0m`) onto the 4-stage ground scale ladder
    (`Notch 1: 1.70m`, `Notch 2: 0.18m`, `Notch 3: 0.035m`, `Notch 4: 0.007m`) and calculate
    `recommendedOpticalZoom` (`1.0 ~ 2.5`), `focusPriorityTier` (`1..4`), and `silenceAfterDiscovery`.
    """
    valid_notches: list[int] = []
    for notch, eye_m in sorted(NOTCH_4STAGE_METERS.items()):
        ratio = target_extent_m / eye_m
        if 0.085 <= ratio <= 6.60:
            valid_notches.append(notch)

    if target_extent_m >= 1.50 and 1 not in valid_notches:
        valid_notches.insert(0, 1)
    if target_extent_m <= 0.012 and 4 not in valid_notches:
        valid_notches.append(4)

    if not valid_notches:
        nearest = min(NOTCH_4STAGE_METERS.keys(), key=lambda n: abs(NOTCH_4STAGE_METERS[n] * 0.45 - target_extent_m))
        valid_notches = [nearest]

    valid_notches = sorted({n for n in valid_notches if 1 <= n <= 4})
    n_min = min(valid_notches)
    n_max = max(valid_notches)
    optimal_primary = min(
        valid_notches,
        key=lambda n: abs((target_extent_m / NOTCH_4STAGE_METERS[n]) - 0.55),
    )

    # Calculate recommended RMB telephoto optical zoom (`1.0x ~ 2.5x`)
    finest_eye_m = NOTCH_4STAGE_METERS[n_max]
    subtense_at_finest = target_extent_m / finest_eye_m
    if n_max == 4:
        rec_zoom = round(min(2.5, max(1.35, 1.35 / max(subtense_at_finest, 0.35))), 2)
    elif n_max == 3:
        rec_zoom = 1.60 if domain in {"FUNGI", "MINERAL_ROCK"} else 1.30
    elif n_max == 2:
        rec_zoom = 1.25
    else:
        rec_zoom = 1.00

    # 4-Tier Optical Focus Priority & Post-Discovery Silence Rules
    if domain == "FAUNA" and archetype.startswith(("ARCH_02", "ARCH_03", "ARCH_04")):
        priority_tier = 1  # Tier 1: Dynamic mobile fauna (highest snap priority in 2.5° cone)
        silence_after_discovery = False
    elif domain == "FUNGI" or archetype.startswith(("ARCH_01", "MINERAL_CLUSTER", "SPELEOTHEM_")):
        priority_tier = 2  # Tier 2: Bioluminescent fungi, cave stalactites/mineral clusters, special organisms
        silence_after_discovery = bool(domain in {"FLORA", "MINERAL_ROCK", "FUNGI"})
    else:
        priority_tier = 3  # Tier 3: Unrecorded static flora, bark & rock formations -> Tier 4 complete silence once logged
        silence_after_discovery = True

    if domain in {"FLORA", "MINERAL_ROCK"}:
        silence_after_discovery = True

    has_micro_glint = bool(target_extent_m <= 0.045 or domain == "MINERAL_ROCK" or domain == "FUNGI")

    return {
        "optimalScaleNotch": optimal_primary,
        "optimalNotchMin": n_min,
        "optimalNotchMax": n_max,
        "optimalScaleFactorRange": [NOTCH_SCALE_FACTORS[n_max], NOTCH_SCALE_FACTORS[n_min]],
        "recommendedOpticalZoom": rec_zoom,
        "focusPriorityTier": priority_tier,
        "silenceAfterDiscovery": silence_after_discovery,
        "hasMicroGlintHint": has_micro_glint,
        "requiredDwellSeconds": 1.0,
    }


def bind_all_specimens(work_dir: Path, out_web_dir: Path, out_ue5_dir: Path) -> dict:
    catalog_path = work_dir / "harvested_catalog.json"
    if not catalog_path.exists():
        raise FileNotFoundError(f"Missing harvested catalog: {catalog_path}")

    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    raw_items = catalog.get("acceptedSpecimens", [])

    cache_path = work_dir / "registry_lookup_cache.json"
    reg_cache: dict = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"gbif": {}, "wd": {}}

    bound_specimens: list[dict] = []
    gbif_resolved_count = 0
    wikidata_resolved_count = 0

    for item in raw_items:
        domain_hint = item.get("domain", "FAUNA")
        archetype = item.get("archetype", "STATIC_NANITE_SPECIMEN")
        taxon_query = item.get("taxonOrMineralQuery") or item.get("title") or item["specimenId"]
        wikidata_query = item.get("wikidataQuery") or taxon_query
        target_m = float(item["targetExtentMeters"])

        gbif_info: dict = {}
        if domain_hint in {"FAUNA", "FLORA", "FUNGI"}:
            if taxon_query in reg_cache["gbif"] and reg_cache["gbif"][taxon_query]:
                gbif_info = reg_cache["gbif"][taxon_query]
            else:
                gbif_info = query_gbif_species(taxon_query)
                if gbif_info:
                    reg_cache["gbif"][taxon_query] = gbif_info
            if gbif_info.get("gbifUsageKey"):
                gbif_resolved_count += 1

        if wikidata_query in reg_cache["wd"] and reg_cache["wd"][wikidata_query]:
            wd_info = reg_cache["wd"][wikidata_query]
        else:
            wd_info = query_wikidata_entity(wikidata_query)
            if wd_info:
                reg_cache["wd"][wikidata_query] = wd_info
        if wd_info.get("wikidataQid"):
            wikidata_resolved_count += 1

        resolved_domain = domain_hint if domain_hint in {"FAUNA", "FLORA", "FUNGI", "MINERAL_ROCK"} else (
            gbif_info.get("inferredDomain") or "FAUNA"
        )
        # Keep explicit FUNGI / FLORA / FAUNA domain when GBIF matches a higher homonym rank
        if gbif_info.get("inferredDomain") in {"FAUNA", "FLORA", "FUNGI"} and domain_hint == gbif_info.get("inferredDomain"):
            resolved_domain = gbif_info["inferredDomain"]

        scientific_or_geological = (
            gbif_info.get("scientificName")
            if (gbif_info.get("rank") in {"SPECIES", "GENUS", "FAMILY", "ORDER"} and resolved_domain != "MINERAL_ROCK")
            else None
        ) or item.get("scientificNameFallback") or taxon_query

        common_kr = item.get("commonNameKR") or wd_info.get("labelKO") or wd_info.get("labelEN") or scientific_or_geological
        common_en = item.get("commonNameEN") or wd_info.get("labelEN") or scientific_or_geological

        optical = compute_4stage_optical_notch_band(target_m, resolved_domain, archetype)

        specimen_entry = {
            "specimenId": item["specimenId"],
            "legacyAliasId": item.get("legacyAliasId"),
            "creatureOrAssetCode": item.get("code", item["specimenId"]),
            "mvpBiomeId": item.get("mvpBiomeId", "BM_01_TEMPERATE_FOREST"),
            "domain": resolved_domain,
            "archetype": archetype,
            "scientificName": scientific_or_geological,
            "scientificNameAuthorship": gbif_info.get("scientificNameAuthorship"),
            "commonNameKR": common_kr,
            "commonNameEN": common_en,
            "chemicalFormula": item.get("chemicalFormula"),
            "geologicalSetting": item.get("geologicalSetting"),
            "taxonomy": {
                "gbifUsageKey": gbif_info.get("gbifUsageKey"),
                "matchType": gbif_info.get("matchType"),
                "kingdom": gbif_info.get("kingdom"),
                "phylum": gbif_info.get("phylum"),
                "class": gbif_info.get("class"),
                "order": gbif_info.get("order"),
                "family": gbif_info.get("family"),
                "wikidataQid": wd_info.get("wikidataQid"),
                "wikidataUri": wd_info.get("wikidataUri"),
                "descriptionEN": wd_info.get("descriptionEN"),
            },
            "physicalMetrics": {
                "targetExtentMeters": target_m,
                "targetExtentCentimeters": round(target_m * 100.0, 6),
                "targetExtentMillimeters": round(target_m * 1000.0, 4),
                "maxTrianglesBudget": int(item.get("maxTrianglesBudget", 7500)),
                "maskFoldedVentralLegs": bool(item.get("maskFoldedVentralLegs", False)),
                "requiresArthropodSockets": bool(item.get("requiresArthropodSockets", False)),
                "tagStalactiteDripTip": bool(item.get("tagStalactiteDripTip", False)),
            },
            "opticalFocus": optical,
            "gameplayBinding": {
                "unlocksHousingMaterial": item.get("unlocksHousingMaterial"),
                "mvpBiomeId": item.get("mvpBiomeId", "BM_01_TEMPERATE_FOREST"),
                "stagePlacementLocalMeters": item.get("stagePlacementLocalMeters", [0.0, 0.0, 0.0]),
                "stageYawRad": float(item.get("stageYawRad", 0.0)),
            },
            "provenance": {
                "provider": item["provider"],
                "sourceUrl": item["sourceUrl"],
                "license": item["license"],
                "attribution": item["attribution"],
                "rawSha256": item["sha256"],
                "localRawPath": item["localRawPath"],
                "heightMap16BitRawPath": item.get("heightMap16BitRawPath"),
                "sourceFormat": item["sourceFormat"],
            },
        }
        bound_specimens.append(specimen_entry)
        print(
            f"[bind_v2.2] {specimen_entry['specimenId']} ({specimen_entry['mvpBiomeId']} | {resolved_domain}) -> "
            f"'{scientific_or_geological}' | Notch [{optical['optimalNotchMin']}..{optical['optimalNotchMax']}] "
            f"zoom={optical['recommendedOpticalZoom']}x Tier={optical['focusPriorityTier']} silence={optical['silenceAfterDiscovery']}"
        )

    cache_path.write_text(json.dumps(reg_cache, indent=2, ensure_ascii=False), encoding="utf-8")

    biomes_present = {s["mvpBiomeId"] for s in bound_specimens}
    domains_present = {s["domain"] for s in bound_specimens}

    all_bound_ok = (
        len(bound_specimens) >= 15
        and {"BM_01_TEMPERATE_FOREST", "BM_07_KARST_CAVE", "BM_09_WATERLILY_WETLAND"}.issubset(biomes_present)
        and {"FAUNA", "FLORA", "FUNGI", "MINERAL_ROCK"}.issubset(domains_present)
        and all(
            bool(s["scientificName"])
            and 1 <= s["opticalFocus"]["optimalNotchMin"] <= s["opticalFocus"]["optimalNotchMax"] <= 4
            and 1.0 <= s["opticalFocus"]["recommendedOpticalZoom"] <= 2.5
            and (s["domain"] != "MINERAL_ROCK" or bool(s["chemicalFormula"] and s["gameplayBinding"]["unlocksHousingMaterial"]))
            for s in bound_specimens
        )
    )

    manifest = {
        "schemaVersion": "2.2.0",
        "scaleArchitecture": {
            "groundNotches": {
                "Notch_1": {"eyeMeters": 1.700, "scaleFactor": 1.0000, "role": "Human macro explorer"},
                "Notch_2": {"eyeMeters": 0.180, "scaleFactor": 0.1059, "role": "Butterfly / Fern / Waterlily"},
                "Notch_3": {"eyeMeters": 0.035, "scaleFactor": 0.0206, "role": "Tree frog / Glowing mushroom / Mineral cluster"},
                "Notch_4": {"eyeMeters": 0.007, "scaleFactor": 0.0041, "role": "Ant / Ladybug / Moss / 6mm Droplet + 1.0x~2.5x Optical Zoom"},
            },
            "opticalZoomRange": [1.0, 2.5],
            "orbitalMapCameraMode": "STRATOSPHERIC_GLOBE_M_KEY_PLUS_15KM (separated from character scale notches)",
        },
        "factoryName": "TERRA SCALE Stateless Cloud Specimen Factory v2.2 (MVP 15-Specimen Edition)",
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "specimenCount": len(bound_specimens),
        "biomeBreakdown": {
            b: sum(1 for s in bound_specimens if s["mvpBiomeId"] == b)
            for b in ("BM_01_TEMPERATE_FOREST", "BM_07_KARST_CAVE", "BM_09_WATERLILY_WETLAND")
        },
        "domainBreakdown": {
            dom: sum(1 for s in bound_specimens if s["domain"] == dom)
            for dom in ("FAUNA", "FLORA", "FUNGI", "MINERAL_ROCK")
        },
        "registryResolutionStats": {
            "gbifResolvedCount": gbif_resolved_count,
            "wikidataResolvedCount": wikidata_resolved_count,
            "universalSpecimenBindingPass": all_bound_ok,
        },
        "specimens": bound_specimens,
    }

    for dst in (
        work_dir / "specimen_manifest.json",
        out_web_dir / "processed" / "specimen_manifest.json",
        out_ue5_dir / "specimen_manifest.json",
    ):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="TERRA SCALE v2.2 4-Stage Scale & MVP 15-Specimen Binder")
    parser.add_argument(
        "--factory-root",
        default=os.environ.get("TERRA_FACTORY_TMP", "/tmp/terra_factory"),
    )
    args = parser.parse_args()
    root = Path(args.factory_root)
    manifest = bind_all_specimens(root / "work", root / "out_web", root / "out_ue5")
    if not manifest["registryResolutionStats"]["universalSpecimenBindingPass"]:
        raise SystemExit("ERROR: universalSpecimenBindingPass (v2.2.0) failed!")
    print(
        f"[bind_specimen_metadata] PASS: Bound {manifest['specimenCount']} real scanned specimens -> "
        f"schemaVersion {manifest['schemaVersion']} (Notch 1..4)"
    )


if __name__ == "__main__":
    main()
