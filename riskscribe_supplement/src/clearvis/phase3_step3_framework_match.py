"""RiskScribe Phase 3 Step 3 Level 1 framework match.

Step 3 matches the mixed Step 2 target profile to LayoutBank Level 1 framework
profiles with true mixed-type Gower distance. The runtime matching profiles are
count/presence based on both sides; area-based features remain offline
LayoutBank discovery evidence only.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .phase3_step2_story_spec import (
        DEFAULT_LAYOUTBANK_FEATURES,
        LAYOUTBANK_TEXT_COUNT_FIELDS,
        LAYOUTBANK_VISUAL_COUNT_FIELDS,
        compute_layoutbank_stats,
        safe_float,
        write_json,
        z_score,
    )
    from .paths import LAYOUTBANK_DATA_DIR, portable_path
except ImportError:
    from phase3_step2_story_spec import (
        DEFAULT_LAYOUTBANK_FEATURES,
        LAYOUTBANK_TEXT_COUNT_FIELDS,
        LAYOUTBANK_VISUAL_COUNT_FIELDS,
        compute_layoutbank_stats,
        safe_float,
        write_json,
        z_score,
    )
    from paths import LAYOUTBANK_DATA_DIR, portable_path


DEFAULT_LAYOUTBANK_CATALOG = LAYOUTBANK_DATA_DIR / "layoutbank_catalog.csv"

CONTINUOUS_FEATURES = ["visual_to_text", "count_chart", "count_text"]
PRESENCE_FEATURES = ["has_map", "has_kpi", "has_footer"]


def now_utc() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_csv_dicts(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def row_sum(row: dict[str, Any], fields: list[str]) -> float:
    return sum(safe_float(row.get(field)) or 0.0 for field in fields)


def map_keyword_present(text: str) -> bool:
    return bool(re.search(r"\b(map|maps|mapping|mapped)\b", text.lower()))


def document_runtime_features(
    feature_row: dict[str, Any],
    catalog_row: dict[str, Any] | None,
) -> dict[str, Any]:
    visual_count = row_sum(feature_row, LAYOUTBANK_VISUAL_COUNT_FIELDS)
    text_count = row_sum(feature_row, LAYOUTBANK_TEXT_COUNT_FIELDS)
    count_chart = safe_float(feature_row.get("count_chart")) or 0.0
    count_number = safe_float(feature_row.get("count_number")) or 0.0
    count_footer = safe_float(feature_row.get("count_footer")) or 0.0
    count_footer_image = safe_float(feature_row.get("count_footer_image")) or 0.0
    name_text = ""
    if catalog_row:
        name_text = " ".join(
            str(catalog_row.get(field) or "")
            for field in ["document_id", "name", "asset_relative_path"]
        )
    return {
        "document_id": feature_row.get("document_id"),
        "continuous_raw": {
            "visual_to_text": visual_count / text_count if text_count else float(visual_count),
            "count_chart": count_chart,
            "count_text": text_count,
        },
        "presence": {
            "has_map": 1.0 if map_keyword_present(name_text) else 0.0,
            "has_kpi": 1.0 if count_number > 0 else 0.0,
            "has_footer": 1.0 if count_footer > 0 or count_footer_image > 0 else 0.0,
        },
        "presence_provenance": {
            "has_map": "explicit map/mapping keyword in LayoutBank document metadata",
            "has_kpi": "MinerU count_number > 0",
            "has_footer": "MinerU count_footer or count_footer_image > 0",
        },
    }


def corpus_runtime_stats(feature_rows: list[dict[str, Any]]) -> dict[str, Any]:
    values: dict[str, list[float]] = {feature: [] for feature in CONTINUOUS_FEATURES}
    for row in feature_rows:
        features = document_runtime_features(row, None)
        for feature in CONTINUOUS_FEATURES:
            values[feature].append(features["continuous_raw"][feature])

    stats = {"features": {}}
    for feature, feature_values in values.items():
        mean = statistics.fmean(feature_values)
        std = statistics.pstdev(feature_values)
        z_values = [z_score(value, mean, std) for value in feature_values]
        stats["features"][feature] = {
            "mean": mean,
            "std": std,
            "min": min(feature_values),
            "max": max(feature_values),
            "z_range": max(z_values) - min(z_values) if z_values else 0.0,
            "n": len(feature_values),
        }
    return stats


def validate_stats_alignment(
    step2_stats: dict[str, Any] | None,
    runtime_stats: dict[str, Any],
) -> dict[str, Any]:
    if not step2_stats:
        return {"status": "not_available"}
    notes = []
    for feature in CONTINUOUS_FEATURES:
        expected = runtime_stats["features"][feature]
        observed = step2_stats.get("features", {}).get(feature)
        if not observed:
            notes.append(f"{feature}: missing from Step 2 stats")
            continue
        for key in ["mean", "std"]:
            if abs(float(observed.get(key, 0.0)) - float(expected.get(key, 0.0))) > 1e-9:
                notes.append(f"{feature}.{key}: Step 2 differs from runtime count stats")
    return {"status": "aligned" if not notes else "review", "notes": notes}


def build_framework_profiles(
    catalog_rows: list[dict[str, Any]],
    feature_rows: list[dict[str, Any]],
    stats: dict[str, Any],
) -> list[dict[str, Any]]:
    catalog_by_doc = {row["document_id"]: row for row in catalog_rows}
    grouped: dict[str, list[dict[str, Any]]] = {}
    framework_meta: dict[str, dict[str, Any]] = {}
    for row in feature_rows:
        doc_id = row.get("document_id")
        catalog_row = catalog_by_doc.get(str(doc_id))
        if not catalog_row:
            continue
        framework_id = str(catalog_row.get("framework_id"))
        grouped.setdefault(framework_id, []).append(document_runtime_features(row, catalog_row))
        framework_meta.setdefault(
            framework_id,
            {
                "framework_id": framework_id,
                "framework_medoid_document_id": catalog_row.get("framework_medoid_document_id"),
                "framework_stability": catalog_row.get("framework_stability"),
                "framework_jaccard": safe_float(catalog_row.get("framework_jaccard")),
            },
        )

    profiles: list[dict[str, Any]] = []
    for framework_id, members in sorted(grouped.items(), key=lambda item: int(item[0])):
        continuous_raw: dict[str, float] = {}
        continuous_z: dict[str, float] = {}
        for feature in CONTINUOUS_FEATURES:
            mean_raw = statistics.fmean(
                member["continuous_raw"][feature] for member in members
            )
            continuous_raw[feature] = mean_raw
            feature_stats = stats["features"][feature]
            continuous_z[feature] = z_score(mean_raw, feature_stats["mean"], feature_stats["std"])
        presence_rates = {
            feature: statistics.fmean(member["presence"][feature] for member in members)
            for feature in PRESENCE_FEATURES
        }
        profile = {
            **framework_meta[framework_id],
            "member_count": len(members),
            "continuous_raw": continuous_raw,
            "continuous_z": continuous_z,
            "presence_rates": presence_rates,
            "presence_feature_sources": members[0]["presence_provenance"] if members else {},
        }
        profiles.append(profile)
    return profiles


def target_profile_for_matching(step2_payload: dict[str, Any], stats: dict[str, Any]) -> dict[str, Any]:
    profile = step2_payload.get("target_profile") or {}
    continuous = profile.get("continuous") or {}
    binary = profile.get("binary") or {}
    target_continuous_z: dict[str, float] = {}
    target_continuous_raw: dict[str, float] = {}
    for feature in CONTINUOUS_FEATURES:
        item = continuous.get(feature) or {}
        raw_value = safe_float(item.get("raw_value"))
        if raw_value is None:
            raw_value = safe_float(item.get("z"))
            if raw_value is None:
                raise ValueError(f"Step 2 target_profile is missing continuous feature {feature}")
            target_continuous_z[feature] = raw_value
            target_continuous_raw[feature] = raw_value
        else:
            feature_stats = stats["features"][feature]
            target_continuous_raw[feature] = raw_value
            target_continuous_z[feature] = z_score(raw_value, feature_stats["mean"], feature_stats["std"])

    target_presence: dict[str, float] = {}
    for feature in PRESENCE_FEATURES:
        value = safe_float(binary.get(feature))
        if value is None:
            raise ValueError(f"Step 2 target_profile is missing binary feature {feature}")
        target_presence[feature] = 1.0 if value >= 0.5 else 0.0
    return {
        "continuous_raw": target_continuous_raw,
        "continuous_z": target_continuous_z,
        "presence": target_presence,
    }


def bounded_distance(value: float) -> float:
    if math.isnan(value) or math.isinf(value):
        return 1.0
    return max(0.0, min(1.0, value))


def gower_distance(
    target: dict[str, Any],
    profile: dict[str, Any],
    stats: dict[str, Any],
) -> dict[str, Any]:
    per_feature: list[dict[str, Any]] = []
    for feature in CONTINUOUS_FEATURES:
        z_range = stats["features"][feature].get("z_range") or 0.0
        diff = abs(target["continuous_z"][feature] - profile["continuous_z"][feature])
        distance = 0.0 if z_range == 0 else bounded_distance(diff / z_range)
        per_feature.append(
            {
                "feature": feature,
                "type": "continuous",
                "target": target["continuous_z"][feature],
                "profile": profile["continuous_z"][feature],
                "range": z_range,
                "distance": distance,
            }
        )
    for feature in PRESENCE_FEATURES:
        distance = abs(target["presence"][feature] - profile["presence_rates"][feature])
        per_feature.append(
            {
                "feature": feature,
                "type": "presence",
                "target": target["presence"][feature],
                "profile": profile["presence_rates"][feature],
                "range": 1.0,
                "distance": bounded_distance(distance),
            }
        )
    gower = statistics.fmean(item["distance"] for item in per_feature)
    return {"distance": gower, "per_feature": per_feature}


def rank_frameworks(
    target: dict[str, Any],
    framework_profiles: list[dict[str, Any]],
    stats: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for profile in framework_profiles:
        distance = gower_distance(target, profile, stats)
        rows.append(
            {
                "framework_id": profile["framework_id"],
                "framework_medoid_document_id": profile.get("framework_medoid_document_id"),
                "framework_stability": profile.get("framework_stability"),
                "framework_jaccard": profile.get("framework_jaccard"),
                "member_count": profile["member_count"],
                "distance": distance["distance"],
                "per_feature": distance["per_feature"],
                "profile": {
                    "continuous_z": profile["continuous_z"],
                    "continuous_raw": profile["continuous_raw"],
                    "presence_rates": profile["presence_rates"],
                },
            }
        )
    rows.sort(key=lambda item: item["distance"])
    for index, row in enumerate(rows, start=1):
        row["rank"] = index
    return rows


def build_phase3_step3(
    *,
    step2_payload: dict[str, Any],
    layoutbank_catalog_path: Path = DEFAULT_LAYOUTBANK_CATALOG,
    layoutbank_feature_path: Path = DEFAULT_LAYOUTBANK_FEATURES,
) -> dict[str, Any]:
    input_status = step2_payload.get("status")
    if input_status != "story_spec_ready":
        return {
            "pipeline": "riskscribe_phase3_step3_level1_framework_match",
            "version": "0.1.0",
            "generated_at": now_utc(),
            "status": "skipped_degraded_input",
            "method": "mixed_gower_count_presence_equal_weights_v1",
            "input_status": input_status,
            "selected_framework": None,
            "framework_rankings": [],
            "target_profile_used": None,
            "corpus_count_presence_stats": None,
            "profile_stats_alignment": {"status": "not_run"},
            "feature_space": {
                "continuous": CONTINUOUS_FEATURES,
                "presence": PRESENCE_FEATURES,
                "presence_feature_sources": {
                    "has_map": "explicit map/mapping keyword in LayoutBank document metadata",
                    "has_kpi": "MinerU count_number > 0",
                    "has_footer": "MinerU count_footer or count_footer_image > 0",
                },
            },
            "notes": [
                "Step 3 is not run when Step 2 reports missing required warning elements.",
                "The document requires graceful degradation or a user prompt instead of selecting a layout from incomplete data.",
            ],
            "handoff": {
                "next": "Resolve Step 2 degradation, then rerun Phase 3 Step 3.",
            },
            "provenance": {
                "step2_status": input_status,
                "layoutbank_catalog": portable_path(layoutbank_catalog_path),
                "layoutbank_features": portable_path(layoutbank_feature_path),
            },
        }

    catalog_rows = read_csv_dicts(layoutbank_catalog_path)
    feature_rows = read_csv_dicts(layoutbank_feature_path)
    runtime_stats = corpus_runtime_stats(feature_rows)
    step2_stats = None
    try:
        # Compute with Step 2's public helper as a guard against accidental drift.
        step2_stats = compute_layoutbank_stats(layoutbank_feature_path)
    except Exception:
        step2_stats = None
    alignment = validate_stats_alignment(step2_stats, runtime_stats)
    target = target_profile_for_matching(step2_payload, runtime_stats)
    framework_profiles = build_framework_profiles(catalog_rows, feature_rows, runtime_stats)
    ranked = rank_frameworks(target, framework_profiles, runtime_stats)
    selected = ranked[0] if ranked else None
    return {
        "pipeline": "riskscribe_phase3_step3_level1_framework_match",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": "framework_matched",
        "method": "mixed_gower_count_presence_equal_weights_v1",
        "input_status": input_status,
        "selected_framework": selected,
        "framework_rankings": ranked,
        "target_profile_used": target,
        "corpus_count_presence_stats": runtime_stats,
        "profile_stats_alignment": alignment,
        "feature_space": {
            "continuous": CONTINUOUS_FEATURES,
            "presence": PRESENCE_FEATURES,
            "presence_feature_sources": {
                "has_map": "explicit map/mapping keyword in LayoutBank document metadata",
                "has_kpi": "MinerU count_number > 0",
                "has_footer": "MinerU count_footer or count_footer_image > 0",
            },
        },
        "notes": [
            "Gower uses equal feature weights.",
            "Continuous target raw proxy values are z-scored against LayoutBank count statistics at match time.",
            "Presence profile values are member rates in [0,1] and are compared to target 0/1 by absolute difference.",
            "Area-based composition features remain offline discovery/profile evidence only.",
        ],
        "handoff": {
            "next": "Phase 3 Step 4 Level 2 variant match inside selected_framework.framework_id",
        },
        "provenance": {
            "step2_status": step2_payload.get("status"),
            "layoutbank_catalog": portable_path(layoutbank_catalog_path),
            "layoutbank_features": portable_path(layoutbank_feature_path),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run RiskScribe Phase 3 Step 3 framework match.")
    parser.add_argument("--step2-json", required=True, help="Path to a Phase 3 Step 2 JSON artifact.")
    parser.add_argument("--layoutbank-catalog", default=str(DEFAULT_LAYOUTBANK_CATALOG))
    parser.add_argument("--layoutbank-features", default=str(DEFAULT_LAYOUTBANK_FEATURES))
    parser.add_argument("--output", help="Optional JSON output path.")
    parser.add_argument("--stdout", action="store_true", help="Print JSON to stdout.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    payload = build_phase3_step3(
        step2_payload=load_json(Path(args.step2_json)),
        layoutbank_catalog_path=Path(args.layoutbank_catalog),
        layoutbank_feature_path=Path(args.layoutbank_features),
    )
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.stdout or not args.output:
        print(text)
    if args.output:
        output_path = Path(args.output)
        write_json(output_path, payload)
        print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
