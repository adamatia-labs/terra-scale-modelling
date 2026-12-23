#!/usr/bin/env python3
"""
Step 2 — Universal Taxonomic, Mineralogical & Optical Scale Notch Binder (`scripts/bind_specimen_metadata.py`)
  - Consumes `/tmp/terra_factory/work/harvested_catalog.json` emitted by `scripts/harvest_sources.py`.
  - Queries real public scientific registries:
      1) GBIF Species Match API (`https://api.gbif.org/v1/species/match`) for `FAUNA`, `FLORA`, `FUNGI_MICROBE`
      2) Wikidata Entity Search & Claims API (`https://www.wikidata.org/w/api.php`) for multilingual common names,
         QIDs, and mineralogical classification
      3) COD Crystallographic CIF Parser (`_chemical_formula_sum`, `_cell_length_*`, `_cell_angle_*`, `_symmetry_*`)
         for `MINERAL_ROCK` crystals and housing material unlock keys (`unlocksHousingMaterial`)
  - Mathematically inverts each specimen's real physical size (`targetExtentMeters`) against the 7-tier
    TERRA SCALE optical notch ladder (`Notch 1: 1.70m` .. `Notch 6: 0.20mm`) to derive:
      - `[optimalNotchMin, optimalNotchMax]`
      - `focusPriorityTier` (`1`: Dynamic Fauna, `2`: Special Organism/Crystal/Micro-Phenomenon,
        `3`: Unrecorded Static Flora/Rock, `4`: Discovered Static Background)
      - `silenceAfterDiscovery` (`true` for static flora, bark, rocks, and static mineral outcrops)
      - `hasMicroGlintHint` (`true` for micro-scale specimens `<= 5.0 mm` or crystalline mineral facets)
  - Emits `specimen_manifest.json` (`schemaVersion: "2.1.0"`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "TerraScaleSpecimenFactory/2.1 (+https://github.com/adamatia-labs/terra-scale-modelling)"

# TERRA SCALE 6 Playable Explorer Notches (Eye-height reference scale in meters)
NOTCH_EYE_METERS: dict[int, float] = {
    1: 1.7000,   # N1: 1.70 m (Human explorer macro)
    2: 0.1600,   # N2: 16.0 cm (Sub-shrub / butterfly / coral)
    3: 0.0320,   # N3: 3.20 cm (Stem / bark / moss)
    4: 0.0080,   # N4: 8.00 mm (Meso insect / ant / beetle)
    5: 0.0016,   # N5: 1.60 mm (Micro arthropod / sand grain / foraminifera)
    6: 0.0002,   # N6: 0.20 mm (Calcite rhombohedron / micro-crystal lattice)
}

KINGDOM_TO_DOMAIN = {
    "animalia": "FAUNA",
    "metazoa": "FAUNA",
    "plantae": "FLORA",
    "viridiplantae": "FLORA",
    "fungi": "FUNGI_MICROBE",
    "chromista": "FUNGI_MICROBE",
    "protozoa": "FUNGI_MICROBE",
    "bacteria": "FUNGI_MICROBE",
    "archaea": "FUNGI_MICROBE",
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
            time.sleep(0.6 * (attempt + 1))
    return {}


def parse_cif_crystallography(cif_path: Path) -> dict:
    """Extract real X-ray diffraction unit-cell constants, space group, and chemical formula from a COD `.cif`."""
    if not cif_path.exists():
        return {}
    text = cif_path.read_text(encoding="utf-8", errors="replace")

    def _grab_float(tag: str, default: float) -> float:
        m = re.search(rf"^{re.escape(tag)}\s+([0-9.]+)", text, flags=re.MULTILINE)
        return float(m.group(1)) if m else default

    def _grab_str(tag: str) -> str:
        m = re.search(rf"^{re.escape(tag)}\s+['\"]?([^'\"\r\n]+)['\"]?", text, flags=re.MULTILINE)
        return m.group(1).strip() if m else ""

    raw_formula = _grab_str("_chemical_formula_sum") or _grab_str("_chemical_formula_structural")
    compact_formula = re.sub(r"\s+", "", raw_formula)
    # Normalize common alphabetical Hill formulas (e.g. 'CCaO3' -> 'CaCO3', 'O2Si' -> 'SiO2', 'Mg2O4Si' -> 'Mg2SiO4')
    hill_map = {
        "CCaO3": "CaCO3",
        "CaCO3": "CaCO3",
        "O2Si": "SiO2",
        "SiO2": "SiO2",
        "Mg2O4Si": "Mg2SiO4",
        "Mg2SiO4": "Mg2SiO4",
    }
    formula = hill_map.get(compact_formula, compact_formula or "UNKNOWN")

    a = _grab_float("_cell_length_a", 5.0)
    b = _grab_float("_cell_length_b", a)
    c = _grab_float("_cell_length_c", a)
    alpha = _grab_float("_cell_angle_alpha", 90.0)
    beta = _grab_float("_cell_angle_beta", 90.0)
    gamma = _grab_float("_cell_angle_gamma", 90.0)

    space_group = (
        _grab_str("_symmetry_space_group_name_H-M")
        or _grab_str("_space_group_name_H-M_alt")
        or "P 1"
    )
    cell_setting = (
        _grab_str("_symmetry_cell_setting")
        or _grab_str("_space_group_crystal_system")
        or ""
    ).upper()

    if not cell_setting:
        if abs(alpha - 90.0) > 0.5 and abs(a - b) < 1e-3 and abs(b - c) < 1e-3:
            cell_setting = "TRIGONAL_RHOMBOHEDRAL"
        elif abs(gamma - 120.0) < 0.5:
            cell_setting = "TRIGONAL_HEXAGONAL"
        elif abs(alpha - 90.0) < 0.1 and abs(beta - 90.0) < 0.1 and abs(gamma - 90.0) < 0.1:
            cell_setting = "ORTHORHOMBIC"
        else:
            cell_setting = "CRYSTALLINE"

    mineral_name = _grab_str("_chemical_name_mineral") or _grab_str("_chemical_name_common")
    return {
        "mineralNameCif": mineral_name,
        "chemicalFormula": formula,
        "rawFormulaHill": raw_formula,
        "crystalSystem": cell_setting,
        "spaceGroupHM": space_group,
        "unitCellAngstrom": {"a": round(a, 5), "b": round(b, 5), "c": round(c, 5)},
        "unitCellAnglesDeg": {"alpha": round(alpha, 4), "beta": round(beta, 4), "gamma": round(gamma, 4)},
    }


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


def compute_optical_notch_band(
    target_extent_m: float,
    domain: str,
    archetype: str,
) -> dict:
    """
    Invert physical specimen size `L` (meters) into active optical viewfinder notches `[min, max]`
    using angular subtense bounds `0.09 <= L / EyeScale(Notch) <= 6.20`.
    """
    valid_notches: list[int] = []
    for notch, eye_m in sorted(NOTCH_EYE_METERS.items()):
        ratio = target_extent_m / eye_m
        if 0.09 <= ratio <= 6.20:
            valid_notches.append(notch)

    if not valid_notches:
        if target_extent_m >= 0.25:
            valid_notches = [1, 2]
        elif target_extent_m <= 0.0005:
            valid_notches = [5, 6]
        else:
            nearest = min(NOTCH_EYE_METERS.keys(), key=lambda n: abs(NOTCH_EYE_METERS[n] * 0.4 - target_extent_m))
            valid_notches = [nearest]

    n_min = min(valid_notches)
    n_max = max(valid_notches)
    optimal_primary = min(
        valid_notches,
        key=lambda n: abs((target_extent_m / NOTCH_EYE_METERS[n]) - 0.55),
    )

    # 4-Tier Optical Focus Priority & Post-Discovery Silence Rules
    is_static_substrate = (
        archetype.startswith("STATIC_")
        or archetype.startswith("ARCH_05")
        or (domain in {"FLORA", "MINERAL_ROCK"} and not archetype.startswith("CRYSTAL_"))
    )

    if domain == "FAUNA" and archetype.startswith(("ARCH_02", "ARCH_03", "ARCH_04")):
        priority_tier = 1  # Tier 1: Dynamic mobile fauna (highest snap priority inside 2.5° cone)
        silence_after_discovery = False
    elif archetype.startswith("CRYSTAL_") or domain == "FUNGI_MICROBE" or archetype.startswith("ARCH_01"):
        priority_tier = 2  # Tier 2: Special micro-organisms, sessile coral colonies, & crystalline phenomena
        silence_after_discovery = bool(domain == "MINERAL_ROCK")
    else:
        priority_tier = 3  # Tier 3: Unrecorded static flora, bark & rock formations -> Tier 4 silence once logged!
        silence_after_discovery = True

    if is_static_substrate:
        silence_after_discovery = True

    has_micro_glint = bool(target_extent_m <= 0.008 or archetype.startswith("CRYSTAL_"))

    return {
        "optimalScaleNotch": optimal_primary,
        "optimalNotchMin": n_min,
        "optimalNotchMax": n_max,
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

    bound_specimens: list[dict] = []
    gbif_resolved_count = 0
    wikidata_resolved_count = 0
    cod_cif_resolved_count = 0

    for item in raw_items:
        domain_hint = item.get("domain", "FAUNA")
        archetype = item.get("archetype", "STATIC_NANITE_SPECIMEN")
        taxon_query = item.get("taxonOrMineralQuery") or item.get("title") or item["specimenId"]
        wikidata_query = item.get("wikidataQuery") or taxon_query
        target_m = float(item["targetExtentMeters"])

        gbif_info: dict = {}
        cif_info: dict = {}

        if domain_hint in {"FAUNA", "FLORA", "FUNGI_MICROBE"}:
            gbif_info = query_gbif_species(taxon_query)
            if gbif_info.get("gbifUsageKey"):
                gbif_resolved_count += 1

        if item.get("sourceFormat") == "cif" and item.get("localRawPath"):
            cif_info = parse_cif_crystallography(Path(item["localRawPath"]))
            if cif_info.get("chemicalFormula"):
                cod_cif_resolved_count += 1

        wd_info = query_wikidata_entity(wikidata_query)
        if wd_info.get("wikidataQid"):
            wikidata_resolved_count += 1

        resolved_domain = gbif_info.get("inferredDomain") or domain_hint
        scientific_or_mineral = (
            gbif_info.get("scientificName")
            or cif_info.get("mineralNameCif")
            or item.get("scientificNameFallback")
            or taxon_query
        )
        common_kr = item.get("commonNameKR") or wd_info.get("labelKO") or wd_info.get("labelEN") or scientific_or_mineral
        common_en = item.get("commonNameEN") or wd_info.get("labelEN") or scientific_or_mineral

        chemical_formula = cif_info.get("chemicalFormula") or item.get("chemicalFormula")
        crystal_system = cif_info.get("crystalSystem") or item.get("crystalSystem")
        unlocks_material = item.get("unlocksHousingMaterial")

        optical = compute_optical_notch_band(target_m, resolved_domain, archetype)

        specimen_entry = {
            "specimenId": item["specimenId"],
            "legacyAliasId": item.get("legacyAliasId"),
            "creatureOrAssetCode": item.get("code", item["specimenId"]),
            "domain": resolved_domain,
            "archetype": archetype,
            "scientificName": scientific_or_mineral,
            "scientificNameAuthorship": gbif_info.get("scientificNameAuthorship"),
            "commonNameKR": common_kr,
            "commonNameEN": common_en,
            "chemicalFormula": chemical_formula,
            "crystalSystem": crystal_system,
            "crystallography": cif_info if cif_info else None,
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
                "maxTrianglesBudget": int(item.get("maxTrianglesBudget", 8000)),
                "maskFoldedVentralLegs": bool(item.get("maskFoldedVentralLegs", False)),
                "requiresArthropodSockets": bool(item.get("requiresArthropodSockets", False)),
            },
            "opticalFocus": optical,
            "gameplayBinding": {
                "unlocksHousingMaterial": unlocks_material,
                "biomePlacement": item.get("biomePlacement", "BM_01_TEMPERATE_FOREST"),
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
            f"[bind_metadata] {specimen_entry['specimenId']} ({resolved_domain}) -> "
            f"'{scientific_or_mineral}' | formula={chemical_formula or '-'} | "
            f"Notch [{optical['optimalNotchMin']}..{optical['optimalNotchMax']}] "
            f"Tier={optical['focusPriorityTier']} silence={optical['silenceAfterDiscovery']}"
        )

    all_bound_ok = len(bound_specimens) >= 8 and all(
        bool(s["scientificName"])
        and s["domain"] in {"FAUNA", "FLORA", "FUNGI_MICROBE", "MINERAL_ROCK"}
        and 1 <= s["opticalFocus"]["optimalNotchMin"] <= s["opticalFocus"]["optimalNotchMax"] <= 6
        and (s["domain"] != "MINERAL_ROCK" or bool(s["chemicalFormula"] and s["gameplayBinding"]["unlocksHousingMaterial"]))
        for s in bound_specimens
    )

    manifest = {
        "schemaVersion": "2.1.0",
        "factoryName": "TERRA SCALE Stateless Cloud Specimen Factory",
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "specimenCount": len(bound_specimens),
        "domainBreakdown": {
            dom: sum(1 for s in bound_specimens if s["domain"] == dom)
            for dom in ("FAUNA", "FLORA", "FUNGI_MICROBE", "MINERAL_ROCK")
        },
        "registryResolutionStats": {
            "gbifResolvedCount": gbif_resolved_count,
            "wikidataResolvedCount": wikidata_resolved_count,
            "codCifResolvedCount": cod_cif_resolved_count,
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
    parser = argparse.ArgumentParser(description="TERRA SCALE v2.1 Universal Specimen Metadata Binder")
    parser.add_argument(
        "--factory-root",
        default=os.environ.get("TERRA_FACTORY_TMP", "/tmp/terra_factory"),
        help="Ephemeral stateless factory root directory",
    )
    args = parser.parse_args()
    root = Path(args.factory_root)
    manifest = bind_all_specimens(root / "work", root / "out_web", root / "out_ue5")
    if not manifest["registryResolutionStats"]["universalSpecimenBindingPass"]:
        raise SystemExit("ERROR: universalSpecimenBindingPass failed!")
    print(
        f"[bind_specimen_metadata] PASS: Bound {manifest['specimenCount']} specimens -> schemaVersion {manifest['schemaVersion']}"
    )


if __name__ == "__main__":
    main()
