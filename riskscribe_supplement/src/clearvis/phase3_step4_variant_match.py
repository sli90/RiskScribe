"""RiskScribe Phase 3 Step 4 Level 2 variant match.

Step 4 stays inside the Level 1 framework selected by Step 3 and chooses the
nearest Level 2 composition variant. Variants were discovered offline with
area-based composition features, but runtime matching uses count/presence
composition proxies because the target has not been rendered yet.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .phase3_step2_story_spec import (
        DEFAULT_LAYOUTBANK_FEATURES,
        LAYOUTBANK_TEXT_COUNT_FIELDS,
        LAYOUTBANK_VISUAL_COUNT_FIELDS,
        safe_float,
        write_json,
        z_score,
    )
    from .phase3_step3_framework_match import read_csv_dicts, row_sum
    from .paths import LAYOUTBANK_DATA_DIR, portable_path
except ImportError:
    from phase3_step2_story_spec import (
        DEFAULT_LAYOUTBANK_FEATURES,
        LAYOUTBANK_TEXT_COUNT_FIELDS,
        LAYOUTBANK_VISUAL_COUNT_FIELDS,
        safe_float,
        write_json,
        z_score,
    )
    from phase3_step3_framework_match import read_csv_dicts, row_sum
    from paths import LAYOUTBANK_DATA_DIR, portable_path


DEFAULT_LEVEL2_ASSIGNMENTS = LAYOUTBANK_DATA_DIR / "level2_assignments.csv"
DEFAULT_LEVEL2_VARIANT_NAMES = LAYOUTBANK_DATA_DIR / "level2_variant_names.csv"

COMPOSITION_CONTINUOUS_FEATURES = ["visual_to_text", "count_chart"]
COMPOSITION_PRESENCE_FEATURES = ["has_visual_block"]


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def bounded_distance(value: float) -> float:
    if math.isnan(value) or math.isinf(value):
        return 1.0
    return max(0.0, min(1.0, value))


def document_composition_features(feature_row: dict[str, Any]) -> dict[str, Any]:
    visual_count = row_sum(feature_row, LAYOUTBANK_VISUAL_COUNT_FIELDS)
    text_count = row_sum(feature_row, LAYOUTBANK_TEXT_COUNT_FIELDS)
    count_chart = safe_float(feature_row.get("count_chart")) or 0.0
    return {
        "document_id": str(feature_row.get("document_id") or ""),
        "continuous_raw": {
            "visual_to_text": visual_count / text_count if text_count else float(visual_count),
            "count_chart": count_chart,
        },
        "presence": {
            "has_visual_block": 1.0 if visual_count > 0 else 0.0,
        },
    }


def composition_corpus_stats(feature_rows: list[dict[str, Any]]) -> dict[str, Any]:
    values: dict[str, list[float]] = {
        feature: [] for feature in COMPOSITION_CONTINUOUS_FEATURES
    }
    for row in feature_rows:
        features = document_composition_features(row)
        for feature in COMPOSITION_CONTINUOUS_FEATURES:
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


def selected_framework_id(step3_payload: dict[str, Any]) -> str:
    selected = step3_payload.get("selected_framework") or {}
    framework_id = selected.get("framework_id")
    if framework_id is None or framework_id == "":
        raise ValueError("Step 3 payload is missing selected_framework.framework_id")
    return str(framework_id)


def variant_name_lookup(variant_name_rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for row in variant_name_rows:
        framework_id = str(row.get("framework_id"))
        variant_id = str(row.get("variant_id_within_framework"))
        lookup[(framework_id, variant_id)] = row
    return lookup


def build_variant_profiles(
    assignment_rows: list[dict[str, Any]],
    variant_name_rows: list[dict[str, Any]],
    feature_rows: list[dict[str, Any]],
    stats: dict[str, Any],
    framework_id: str,
) -> list[dict[str, Any]]:
    features_by_doc = {
        str(row.get("document_id")): document_composition_features(row)
        for row in feature_rows
    }
    names = variant_name_lookup(variant_name_rows)
    grouped: dict[str, list[dict[str, Any]]] = {}
    meta_by_variant: dict[str, dict[str, Any]] = {}

    for row in assignment_rows:
        if str(row.get("framework_id")) != str(framework_id):
            continue
        doc_id = str(row.get("document_id"))
        features = features_by_doc.get(doc_id)
        if not features:
            continue
        variant_id = str(row.get("variant_id_within_framework"))
        grouped.setdefault(variant_id, []).append(features)
        name_row = names.get((str(framework_id), variant_id), {})
        meta_by_variant.setdefault(
            variant_id,
            {
                "framework_id": str(framework_id),
                "variant_id_within_framework": variant_id,
                "variant_label": name_row.get("variant_label") or row.get("variant_label"),
                "framework_variant": name_row.get("framework_variant") or row.get("framework_variant"),
                "selected_variant_k": safe_float(row.get("selected_variant_k")),
                "member_count": int(safe_float(name_row.get("n")) or len(grouped[variant_id])),
            },
        )

    profiles: list[dict[str, Any]] = []
    for variant_id, members in sorted(grouped.items(), key=lambda item: int(item[0])):
        continuous_raw: dict[str, float] = {}
        continuous_z: dict[str, float] = {}
        for feature in COMPOSITION_CONTINUOUS_FEATURES:
            mean_raw = statistics.fmean(
                member["continuous_raw"][feature] for member in members
            )
            continuous_raw[feature] = mean_raw
            feature_stats = stats["features"][feature]
            continuous_z[feature] = z_score(mean_raw, feature_stats["mean"], feature_stats["std"])
        presence_rates = {
            feature: statistics.fmean(member["presence"][feature] for member in members)
            for feature in COMPOSITION_PRESENCE_FEATURES
        }
        profiles.append(
            {
                **meta_by_variant[variant_id],
                "matched_member_count": len(members),
                "continuous_raw": continuous_raw,
                "continuous_z": continuous_z,
                "presence_rates": presence_rates,
            }
        )
    return profiles


def target_composition_profile(step3_payload: dict[str, Any], stats: dict[str, Any]) -> dict[str, Any]:
    profile = step3_payload.get("target_profile_used") or {}
    continuous_raw = profile.get("continuous_raw") or {}
    target_raw: dict[str, float] = {}
    target_z: dict[str, float] = {}
    for feature in COMPOSITION_CONTINUOUS_FEATURES:
        raw_value = safe_float(continuous_raw.get(feature))
        if raw_value is None:
            continuous_z = profile.get("continuous_z") or {}
            z_value = safe_float(continuous_z.get(feature))
            if z_value is None:
                raise ValueError(f"Step 3 target_profile_used is missing {feature}")
            target_raw[feature] = z_value
            target_z[feature] = z_value
        else:
            feature_stats = stats["features"][feature]
            target_raw[feature] = raw_value
            target_z[feature] = z_score(raw_value, feature_stats["mean"], feature_stats["std"])

    has_visual_block = 1.0 if (
        target_raw.get("visual_to_text", 0.0) > 0
        or target_raw.get("count_chart", 0.0) > 0
    ) else 0.0
    return {
        "continuous_raw": target_raw,
        "continuous_z": target_z,
        "presence": {"has_visual_block": has_visual_block},
    }


def composition_gower_distance(
    target: dict[str, Any],
    profile: dict[str, Any],
    stats: dict[str, Any],
) -> dict[str, Any]:
    per_feature: list[dict[str, Any]] = []
    for feature in COMPOSITION_CONTINUOUS_FEATURES:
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
    for feature in COMPOSITION_PRESENCE_FEATURES:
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
    return {
        "distance": statistics.fmean(item["distance"] for item in per_feature),
        "per_feature": per_feature,
    }


def rank_variants(
    target: dict[str, Any],
    variant_profiles: list[dict[str, Any]],
    stats: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for profile in variant_profiles:
        distance = composition_gower_distance(target, profile, stats)
        rows.append(
            {
                "framework_id": profile["framework_id"],
                "variant_id_within_framework": profile["variant_id_within_framework"],
                "variant_label": profile.get("variant_label"),
                "framework_variant": profile.get("framework_variant"),
                "selected_variant_k": profile.get("selected_variant_k"),
                "member_count": profile.get("member_count"),
                "matched_member_count": profile.get("matched_member_count"),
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


def build_phase3_step4(
    *,
    step3_payload: dict[str, Any],
    level2_assignments_path: Path = DEFAULT_LEVEL2_ASSIGNMENTS,
    level2_variant_names_path: Path = DEFAULT_LEVEL2_VARIANT_NAMES,
    layoutbank_feature_path: Path = DEFAULT_LAYOUTBANK_FEATURES,
) -> dict[str, Any]:
    step3_status = step3_payload.get("status")
    selected_framework = step3_payload.get("selected_framework") or {}
    if step3_status not in {None, "framework_matched"} or not selected_framework.get("framework_id"):
        return {
            "pipeline": "riskscribe_phase3_step4_level2_variant_match",
            "version": "0.1.0",
            "generated_at": now_utc(),
            "status": "skipped_degraded_input",
            "method": "mixed_gower_count_presence_composition_equal_weights_v1",
            "input_status": step3_payload.get("input_status"),
            "selected_framework": None,
            "selected_variant": None,
            "variant_rankings": [],
            "target_composition_profile_used": None,
            "corpus_count_presence_stats": None,
            "feature_space": {
                "continuous": COMPOSITION_CONTINUOUS_FEATURES,
                "presence": COMPOSITION_PRESENCE_FEATURES,
                "presence_feature_sources": {
                    "has_visual_block": "MinerU count_image + count_chart + count_table > 0",
                },
            },
            "notes": [
                "Step 4 is not run unless Step 3 has selected a valid Level 1 framework.",
                "The document keeps degraded story specs on the graceful-degradation path instead of producing a final scaffold.",
            ],
            "handoff": {
                "next": "Resolve upstream degradation, then rerun Phase 3 Step 3 and Step 4.",
                "scaffold_key": None,
            },
            "provenance": {
                "level2_assignments": portable_path(level2_assignments_path),
                "level2_variant_names": portable_path(level2_variant_names_path),
                "layoutbank_features": portable_path(layoutbank_feature_path),
            },
        }

    framework_id = selected_framework_id(step3_payload)
    assignment_rows = read_csv_dicts(level2_assignments_path)
    variant_name_rows = read_csv_dicts(level2_variant_names_path)
    feature_rows = read_csv_dicts(layoutbank_feature_path)
    stats = composition_corpus_stats(feature_rows)
    target = target_composition_profile(step3_payload, stats)
    variant_profiles = build_variant_profiles(
        assignment_rows,
        variant_name_rows,
        feature_rows,
        stats,
        framework_id,
    )
    if not variant_profiles:
        raise ValueError(f"No Level 2 variants found for framework {framework_id}")
    ranked = rank_variants(target, variant_profiles, stats)
    selected = ranked[0]
    return {
        "pipeline": "riskscribe_phase3_step4_level2_variant_match",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": "variant_matched",
        "method": "mixed_gower_count_presence_composition_equal_weights_v1",
        "input_status": step3_payload.get("input_status"),
        "selected_framework": {
            "framework_id": framework_id,
            "step3_distance": (step3_payload.get("selected_framework") or {}).get("distance"),
            "step3_rank": (step3_payload.get("selected_framework") or {}).get("rank"),
        },
        "selected_variant": selected,
        "variant_rankings": ranked,
        "target_composition_profile_used": target,
        "corpus_count_presence_stats": stats,
        "feature_space": {
            "continuous": COMPOSITION_CONTINUOUS_FEATURES,
            "presence": COMPOSITION_PRESENCE_FEATURES,
            "presence_feature_sources": {
                "has_visual_block": "MinerU count_image + count_chart + count_table > 0",
            },
        },
        "notes": [
            "Step 4 is constrained to the Step 3 selected framework.",
            "Level 2 variants were discovered offline with area-based composition features.",
            "Runtime matching uses count/presence composition proxies because the target has no rendered areas yet.",
            "Gower uses equal feature weights.",
        ],
        "handoff": {
            "next": "Use selected framework + selected variant as the immutable layout scaffold for slot filling.",
            "scaffold_key": {
                "framework_id": framework_id,
                "variant_id_within_framework": selected["variant_id_within_framework"],
                "variant_label": selected["variant_label"],
            },
        },
        "provenance": {
            "level2_assignments": portable_path(level2_assignments_path),
            "level2_variant_names": portable_path(level2_variant_names_path),
            "layoutbank_features": portable_path(layoutbank_feature_path),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run RiskScribe Phase 3 Step 4 variant match.")
    parser.add_argument("--step3-json", required=True, help="Path to a Phase 3 Step 3 JSON artifact.")
    parser.add_argument("--level2-assignments", default=str(DEFAULT_LEVEL2_ASSIGNMENTS))
    parser.add_argument("--level2-variant-names", default=str(DEFAULT_LEVEL2_VARIANT_NAMES))
    parser.add_argument("--layoutbank-features", default=str(DEFAULT_LAYOUTBANK_FEATURES))
    parser.add_argument("--output", help="Optional JSON output path.")
    parser.add_argument("--stdout", action="store_true", help="Print JSON to stdout.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    payload = build_phase3_step4(
        step3_payload=load_json(Path(args.step3_json)),
        level2_assignments_path=Path(args.level2_assignments),
        level2_variant_names_path=Path(args.level2_variant_names),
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
