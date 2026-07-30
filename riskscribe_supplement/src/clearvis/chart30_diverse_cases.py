"""Diverse immutable inputs for the 30-chart, 30-layout evaluation."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable

from .chart30_cases import (
    _base_rows,
    _composition_few,
    _composition_many,
    _derived_target,
    _flood_flow_matrix,
    _flood_type_counts,
    _gauge_span_reference,
    _gauge_stage_single,
    _gauge_two_quantitative,
    _number,
    _percentile_percentage,
    _precipitation_season_grouped,
    _precipitation_series,
    _precipitation_two_group_distribution,
    _season,
    _svi_many,
    _svi_reference,
    _svi_theme_profile,
    _temporal_part_to_whole,
)
from .paths import REPOSITORY_ROOT
from .phase3_fact_packet import sha256_json


EVALUATION_DIR = REPOSITORY_ROOT / "data" / "cases" / "chart30_diverse"
DEFAULT_USECASES_PATH = EVALUATION_DIR / "usecases.json"
DEFAULT_SOURCE_BANK_PATH = EVALUATION_DIR / "source_data_bank.json"
DEFAULT_LAYOUT_PLAN_PATH = EVALUATION_DIR / "layout_plan.json"


def load_usecases(path: Path = DEFAULT_USECASES_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases") or []
    if len(cases) != 30:
        raise ValueError(f"Expected 30 diverse chart cases, found {len(cases)}.")
    subtypes = [str(case.get("target_subtype") or "") for case in cases]
    if len(set(subtypes)) != 30:
        raise ValueError("Every diverse target_subtype must be unique.")
    topics = {str(case.get("topic") or "") for case in cases}
    if len(topics) < 6:
        raise ValueError("The diverse evaluation must cover at least six topics.")
    locations = {
        str(location)
        for case in cases
        for location in case.get("locations") or []
    }
    if len(locations) < 20:
        raise ValueError(
            "The diverse evaluation must cover at least twenty locations."
        )
    return payload


def load_source_bank(
    path: Path = DEFAULT_SOURCE_BANK_PATH,
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    targets = payload.get("targets")
    if not isinstance(targets, dict):
        raise ValueError("The diverse source bank has no targets object.")
    if int((payload.get("coverage") or {}).get("county_count") or 0) != 67:
        raise ValueError("The diverse source bank must contain 67 Alabama counties.")
    return payload


def load_layout_plan(
    path: Path = DEFAULT_LAYOUT_PLAN_PATH,
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    assignments = payload.get("assignments") or []
    if len(assignments) != 30:
        raise ValueError("The diverse layout plan must contain 30 assignments.")
    documents = [str(item.get("document_id") or "") for item in assignments]
    if len(set(documents)) != 30:
        raise ValueError("Every diverse layout assignment must be unique.")
    return payload


def _case_counties(case: dict[str, Any]) -> list[str]:
    return [
        str(value).strip()
        for value in case.get("locations") or []
        if str(value).strip()
    ]


def _local_snapshot(
    bank: dict[str, Any],
    case: dict[str, Any],
) -> dict[str, Any]:
    counties = _case_counties(case)
    county_keys = {county.casefold() for county in counties}
    county_rows = [
        deepcopy(row)
        for row in bank.get("counties") or []
        if str(row.get("county") or "").casefold() in county_keys
    ]
    by_name = {
        str(row.get("county") or "").casefold(): row for row in county_rows
    }
    missing = [
        county for county in counties if county.casefold() not in by_name
    ]
    if missing:
        raise KeyError(
            f"{case.get('case_id')} source-bank counties not found: {missing}"
        )

    targets: dict[str, dict[str, Any]] = {}
    for target_id in case.get("source_target_ids") or []:
        source = deepcopy((bank.get("targets") or {}).get(target_id) or {})
        if not source:
            raise KeyError(
                f"{case.get('case_id')} source target not found: {target_id}"
            )
        records = [
            deepcopy(row)
            for row in source.get("records") or []
            if str(row.get("county") or "").casefold() in county_keys
        ]
        if not records:
            raise ValueError(
                f"{case.get('case_id')} has no {target_id} records for "
                f"{', '.join(counties)}."
            )
        source["records"] = records
        source["summary"] = {
            "record_count": len(records),
            "source_bank_record_sha256": sha256_json(records),
        }
        source["resolved_county"] = deepcopy(county_rows[0])
        source["resolved_counties"] = deepcopy(county_rows)
        targets[target_id] = source

    return {
        "snapshot_id": (
            f"{bank.get('snapshot_id')}:{case.get('case_id')}:"
            f"{'-'.join(counties)}"
        ),
        "provenance": {
            "source_bank_id": bank.get("snapshot_id"),
            "source_bank_sha256": bank.get("snapshot_sha256"),
            "county_filter": counties,
            "immutable_base": True,
        },
        "resolved_county": deepcopy(county_rows[0]),
        "resolved_counties": deepcopy(county_rows),
        "targets": targets,
    }


def _land_binary_category(
    snapshot: dict[str, Any],
    *,
    category: str,
) -> dict[str, Any]:
    rows = _base_rows(snapshot, "land_cover_distribution")
    selected = next(
        (
            row
            for row in rows
            if str(row.get("category") or "").casefold()
            == category.casefold()
        ),
        None,
    )
    if not selected:
        raise ValueError(f"Land-cover category {category!r} was not retrieved.")
    percent = _number(selected.get("percent_area"))
    amount = _number(selected.get("raw_amount"))
    total_amount = sum(_number(row.get("raw_amount")) for row in rows)
    records = [
        {
            "category": category,
            "raw_amount": amount,
            "percent_area": percent,
        },
        {
            "category": "All other cover",
            "raw_amount": max(0.0, total_amount - amount),
            "percent_area": max(0.0, 100.0 - percent),
        },
    ]
    return _derived_target(
        snapshot,
        "land_cover_distribution",
        records,
        profile="land_binary_category",
        operations=[
            f"retain immutable {category} area and percentage",
            f"derive the complement as 100 minus {category} share",
        ],
    )


def _flood_composition(snapshot: dict[str, Any]) -> dict[str, Any]:
    counts = Counter(
        str(row.get("event_type") or "Unspecified")
        for row in _base_rows(snapshot, "flood_history")
    )
    total = sum(counts.values()) or 1
    records = [
        {
            "event_type": event_type,
            "raw_amount": count,
            "percent": count / total * 100.0,
        }
        for event_type, count in counts.most_common(7)
    ]
    return _derived_target(
        snapshot,
        "flood_history",
        records,
        profile="flood_composition_few",
        operations=[
            "count immutable flood-event records by event_type",
            "divide each event-type count by the retrieved county total",
        ],
    )


def _season_totals(
    snapshot: dict[str, Any],
) -> dict[tuple[str, str], float]:
    totals: dict[tuple[str, str], float] = defaultdict(float)
    for row in _base_rows(snapshot, "precipitation_history"):
        county = str(row.get("county") or row.get("series") or "County")
        season = _season(int(row.get("month") or 1))
        totals[(county, season)] += _number(row.get("precipitation_in"))
    return totals


def _precipitation_season_share_grouped(
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    totals = _season_totals(snapshot)
    grand_total = sum(totals.values()) or 1.0
    season_order = {"Winter": 0, "Spring": 1, "Summer": 2, "Fall": 3}
    records = [
        {
            "group": county,
            "category": season,
            "percent": value / grand_total * 100.0,
            "raw_amount": value,
        }
        for (county, season), value in sorted(
            totals.items(),
            key=lambda item: (
                item[0][0],
                season_order[item[0][1]],
            ),
        )
    ]
    return _derived_target(
        snapshot,
        "precipitation_history",
        records,
        profile="precipitation_season_share_grouped",
        operations=[
            "map each immutable month to a meteorological season",
            "sum precipitation by county and season",
            "divide each county-season total by the combined retrieved total",
        ],
    )


def _precipitation_season_composition(
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    totals = _season_totals(snapshot)
    grand_total = sum(totals.values()) or 1.0
    order = {"Winter": 0, "Spring": 1, "Summer": 2, "Fall": 3}
    records = [
        {
            "category": season,
            "raw_amount": value,
            "percent": value / grand_total * 100.0,
        }
        for (_county, season), value in sorted(
            totals.items(),
            key=lambda item: order[item[0][1]],
        )
    ]
    return _derived_target(
        snapshot,
        "precipitation_history",
        records,
        profile="precipitation_season_composition",
        operations=[
            "map each immutable month to a meteorological season",
            "sum precipitation by season",
            "divide each seasonal total by the retrieved county total",
        ],
    )


def _precipitation_county_totals(
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    source = _base_rows(snapshot, "precipitation_history")
    latest_year = max(int(row.get("year") or 0) for row in source)
    totals: dict[str, float] = defaultdict(float)
    for row in source:
        if int(row.get("year") or 0) != latest_year:
            continue
        totals[str(row.get("county") or row.get("series") or "County")] += (
            _number(row.get("precipitation_in"))
        )
    records = [
        {
            "category": county,
            "year": latest_year,
            "precipitation_in": value,
        }
        for county, value in sorted(totals.items())
    ]
    return _derived_target(
        snapshot,
        "precipitation_history",
        records,
        profile="precipitation_county_totals",
        operations=[
            f"retain immutable precipitation records from {latest_year}",
            "sum monthly precipitation by county",
        ],
    )


def _flood_yearly_counts(snapshot: dict[str, Any]) -> dict[str, Any]:
    counts = Counter(
        str(row.get("event_date") or "")[:4] or "Unknown"
        for row in _base_rows(snapshot, "flood_history")
    )
    records = [
        {
            "date": year,
            "series": "Recorded flood events",
            "event_count": count,
        }
        for year, count in sorted(counts.items())
    ]
    return _derived_target(
        snapshot,
        "flood_history",
        records,
        profile="flood_yearly_counts",
        operations=[
            "derive event year from immutable event_date",
            "count immutable flood-event records by year",
        ],
    )


def _precipitation_rank_three_counties(
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    totals: dict[tuple[int, str], float] = defaultdict(float)
    for row in _base_rows(snapshot, "precipitation_history"):
        year = int(row.get("year") or 0)
        county = str(row.get("county") or row.get("series") or "County")
        totals[(year, county)] += _number(row.get("precipitation_in"))
    records = [
        {
            "date": str(year),
            "year": year,
            "series": county,
            "precipitation_in": value,
        }
        for (year, county), value in sorted(totals.items())
    ]
    return _derived_target(
        snapshot,
        "precipitation_history",
        records,
        profile="precipitation_rank_three_counties",
        operations=[
            "sum immutable monthly precipitation by county and year",
            "retain three real county series; chart rendering derives rank only",
        ],
    )


def _theme_rows_by_county(
    snapshot: dict[str, Any],
) -> dict[str, dict[str, float]]:
    source = _base_rows(snapshot, "social_vulnerability_historical")
    result: dict[str, dict[str, float]] = defaultdict(dict)
    for row in source:
        county = str(row.get("county") or "County")
        theme = str(row.get("theme") or "Unspecified")
        if str(row.get("indicator") or "").strip():
            continue
        result[county][theme] = _percentile_percentage(
            row.get("percentile")
        )
    if result:
        return result

    grouped: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in source:
        grouped[
            (
                str(row.get("county") or "County"),
                str(row.get("theme") or "Unspecified"),
            )
        ].append(_percentile_percentage(row.get("percentile")))
    for (county, theme), values in grouped.items():
        if values:
            result[county][theme] = sum(values) / len(values)
    return result


def _svi_two_county_theme(snapshot: dict[str, Any]) -> dict[str, Any]:
    grouped = _theme_rows_by_county(snapshot)
    records = [
        {
            "category": theme,
            "group": county,
            "value": value,
            "baseline": 50.0,
        }
        for county, themes in sorted(grouped.items())
        for theme, value in sorted(themes.items())
    ]
    return _derived_target(
        snapshot,
        "social_vulnerability_historical",
        records,
        profile="svi_two_county_theme",
        operations=[
            "retain official theme-level percentile for each requested county",
            "convert 0-1 percentile proportions to 0-100 units",
            "attach 50th percentile as routing reference metadata",
        ],
    )


def _land_two_county_reference(snapshot: dict[str, Any]) -> dict[str, Any]:
    records = [
        {
            "category": str(row.get("category") or "Unspecified"),
            "group": str(row.get("county") or "County"),
            "value": _number(row.get("percent_area")),
            "baseline": 0.0,
        }
        for row in _base_rows(snapshot, "land_cover_distribution")
    ]
    return _derived_target(
        snapshot,
        "land_cover_distribution",
        records,
        profile="land_two_county_reference",
        operations=[
            "retain immutable land-cover percentage by county and category",
            "attach zero only as routing reference metadata",
        ],
    )


def _bounded_infrastructure(
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    records = sorted(
        _base_rows(snapshot, "critical_infrastructure"),
        key=lambda row: (
            str(row.get("asset_type") or ""),
            str(row.get("name") or ""),
        ),
    )[:50]
    return _derived_target(
        snapshot,
        "critical_infrastructure",
        records,
        profile="multi_source_with_infrastructure",
        operations=[
            "sort immutable assets by asset_type and name",
            "retain the first 50 records for map legibility",
        ],
    )


def _multi_source_with_infrastructure(
    snapshot: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    targets = {
        "precipitation_history": _precipitation_series(
            snapshot,
            "multi_source_with_infrastructure",
            1,
        ),
        "land_cover_distribution": _composition_many(snapshot),
        "flood_history": _flood_type_counts(snapshot),
        "social_vulnerability_historical": _svi_theme_profile(snapshot),
        "critical_infrastructure": _bounded_infrastructure(snapshot),
    }
    for target in targets.values():
        (target.get("derivation") or {})["profile"] = (
            "multi_source_with_infrastructure"
        )
    return targets


def build_profile_targets(
    bank: dict[str, Any],
    case: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    snapshot = _local_snapshot(bank, case)
    profile = str(case["data_profile"])
    options = case.get("profile_options") or {}
    builders: dict[str, Callable[[], dict[str, dict[str, Any]]]] = {
        "land_composition_few": lambda: {
            "land_cover_distribution": _composition_few(snapshot)
        },
        "flood_composition_few": lambda: {
            "flood_history": _flood_composition(snapshot)
        },
        "land_binary_category": lambda: {
            "land_cover_distribution": _land_binary_category(
                snapshot,
                category=str(options.get("focus_category") or "Forest"),
            )
        },
        "precipitation_season_share_grouped": lambda: {
            "precipitation_history": _precipitation_season_share_grouped(
                snapshot
            )
        },
        "land_composition_many": lambda: {
            "land_cover_distribution": _composition_many(snapshot)
        },
        "precipitation_season_composition": lambda: {
            "precipitation_history": _precipitation_season_composition(
                snapshot
            )
        },
        "flood_type_counts": lambda: {
            "flood_history": _flood_type_counts(snapshot)
        },
        "svi_many": lambda: {
            "social_vulnerability_historical": _svi_many(snapshot)
        },
        "precipitation_season_grouped": lambda: {
            "precipitation_history": _precipitation_season_grouped(snapshot)
        },
        "svi_theme_profile": lambda: {
            "social_vulnerability_historical": _svi_theme_profile(snapshot)
        },
        "precipitation_county_totals": lambda: {
            "precipitation_history": _precipitation_county_totals(snapshot)
        },
        "precipitation_single_series": lambda: {
            "precipitation_history": _precipitation_series(
                snapshot,
                profile,
                1,
            )
        },
        "gauge_stage_single_series": lambda: {
            "river_gauge_history": _gauge_stage_single(snapshot)
        },
        "flood_yearly_counts": lambda: {
            "flood_history": _flood_yearly_counts(snapshot)
        },
        "precipitation_two_series": lambda: {
            "precipitation_history": _precipitation_series(
                snapshot,
                profile,
                2,
            )
        },
        "temporal_part_to_whole": lambda: {
            "flood_history": _temporal_part_to_whole(snapshot)
        },
        "precipitation_rank_three_counties": lambda: {
            "precipitation_history": _precipitation_rank_three_counties(
                snapshot
            )
        },
        "svi_reference": lambda: {
            "social_vulnerability_historical": _svi_reference(snapshot)
        },
        "precipitation_two_group_distribution": lambda: {
            "precipitation_history": _precipitation_two_group_distribution(
                snapshot
            )
        },
        "svi_two_county_theme": lambda: {
            "social_vulnerability_historical": _svi_two_county_theme(snapshot)
        },
        "land_two_county_reference": lambda: {
            "land_cover_distribution": _land_two_county_reference(snapshot)
        },
        "gauge_span_reference": lambda: {
            "river_gauge_history": _gauge_span_reference(snapshot)
        },
        "gauge_two_quantitative": lambda: {
            "river_gauge_history": _gauge_two_quantitative(snapshot)
        },
        "flood_flow_matrix": lambda: {
            "flood_history": _flood_flow_matrix(snapshot)
        },
        "multi_source_with_infrastructure": lambda: (
            _multi_source_with_infrastructure(snapshot)
        ),
    }
    if profile not in builders:
        raise KeyError(f"Unknown chart30 diverse profile: {profile}")
    targets = builders[profile]()
    expected = set(case.get("source_target_ids") or [])
    if set(targets) != expected:
        raise ValueError(
            f"{case.get('case_id')} profile target mismatch: "
            f"expected {sorted(expected)}, built {sorted(targets)}."
        )
    return targets


def build_retrieval_override(
    case: dict[str, Any],
    bank: dict[str, Any],
) -> dict[str, Any]:
    targets = build_profile_targets(bank, case)
    locations = [
        {
            "type": "county",
            "name": county,
            "state": "Alabama",
            "state_abbr": "AL",
        }
        for county in _case_counties(case)
    ]
    return {
        "pipeline": "clearvis_step1_intake_router",
        "version": "0.2.0-chart30-diverse-replay",
        "user_requirement": case["requirement"],
        "action_words": [str(case.get("topic") or "risk context")],
        "time_context": {
            "bucket": "historical",
            "signals": ["frozen_live_retrieval_evaluation"],
        },
        "entities": {"locations": locations},
        "retrieval_plan": [
            {
                "target_id": target_id,
                "priority": index + 1,
                "reason": (
                    "Frozen county-diverse retrieval selected by the "
                    "requirement and deterministic data profile."
                ),
            }
            for index, target_id in enumerate(targets)
        ],
        "data_retrieval": {
            "status": "ok",
            "targets": targets,
        },
        "provenance": {
            "live_data_retrieval": False,
            "replay": True,
            "source_bank_id": bank.get("snapshot_id"),
            "source_bank_sha256": bank.get("snapshot_sha256"),
            "data_profile": case["data_profile"],
            "locations": _case_counties(case),
            "chart_option_policy": (
                "evaluation_selected_from_deterministically_eligible_subtypes"
            ),
            "immutable_after_step2": True,
        },
    }
