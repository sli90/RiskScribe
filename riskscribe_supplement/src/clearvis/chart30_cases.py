"""Reproducible immutable inputs for the 30-unique-chart evaluation."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
from typing import Any

from .paths import REPOSITORY_ROOT
from .phase3_fact_packet import sha256_json


EVALUATION_DIR = REPOSITORY_ROOT / "data" / "cases" / "chart30"
DEFAULT_USECASES_PATH = EVALUATION_DIR / "usecases.json"
DEFAULT_BASE_SNAPSHOT_PATH = EVALUATION_DIR / "base_retrieval_snapshot.json"


def load_usecases(path: Path = DEFAULT_USECASES_PATH) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases") or []
    if len(cases) != 30:
        raise ValueError(f"Expected 30 chart cases, found {len(cases)}.")
    subtypes = [str(case.get("target_subtype") or "") for case in cases]
    if len(set(subtypes)) != len(subtypes):
        raise ValueError("Every chart30 target_subtype must be unique.")
    return payload


def load_base_snapshot(
    path: Path = DEFAULT_BASE_SNAPSHOT_PATH,
) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload.get("targets"), dict):
        raise ValueError("The chart30 base snapshot has no targets object.")
    return payload


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _percentile_percentage(value: Any) -> float:
    numeric = _number(value)
    return numeric * 100.0 if -1.0 <= numeric <= 1.0 else numeric


def _base_rows(snapshot: dict[str, Any], target_id: str) -> list[dict[str, Any]]:
    return deepcopy(
        ((snapshot.get("targets") or {}).get(target_id) or {}).get("records")
        or []
    )


def _target_location_label(
    snapshot: dict[str, Any],
    target_id: str,
) -> str:
    target = (snapshot.get("targets") or {}).get(target_id) or {}
    county = (target.get("resolved_county") or {}).get("county")
    if not county:
        county = next(
            (
                row.get("county")
                for row in target.get("records") or []
                if isinstance(row, dict) and row.get("county")
            ),
            None,
        )
    return f"{county} County" if county else "Selected county"


def _derived_target(
    snapshot: dict[str, Any],
    target_id: str,
    records: list[dict[str, Any]],
    *,
    profile: str,
    operations: list[str],
) -> dict[str, Any]:
    target = deepcopy((snapshot.get("targets") or {}).get(target_id) or {})
    target["status"] = "ok"
    target["records"] = records
    target["summary"] = {
        "record_count": len(records),
        "evaluation_profile": profile,
    }
    target["derivation"] = {
        "method": "deterministic_view_over_frozen_retrieval_v1",
        "profile": profile,
        "operations": operations,
        "source_snapshot_id": snapshot.get("snapshot_id"),
        "source_records_sha256": sha256_json(_base_rows(snapshot, target_id)),
        "derived_records_sha256": sha256_json(records),
        "immutable_after_compilation": True,
    }
    return target


def _land_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return _base_rows(snapshot, "land_cover_distribution")


def _composition_few(snapshot: dict[str, Any]) -> dict[str, Any]:
    rows = _land_rows(snapshot)
    keep = {"Forest", "Wetland", "Developed", "Water"}
    output: list[dict[str, Any]] = []
    other_percent = 0.0
    other_amount = 0.0
    for row in rows:
        category = str(row.get("category") or "Unspecified")
        if category in keep:
            output.append(
                {
                    "category": category,
                    "raw_amount": _number(row.get("raw_amount")),
                    "percent_area": _number(row.get("percent_area")),
                }
            )
        else:
            other_percent += _number(row.get("percent_area"))
            other_amount += _number(row.get("raw_amount"))
    output.append(
        {
            "category": "Other cover",
            "raw_amount": other_amount,
            "percent_area": other_percent,
        }
    )
    return _derived_target(
        snapshot,
        "land_cover_distribution",
        output,
        profile="composition_few",
        operations=[
            "retain Forest, Wetland, Developed, and Water",
            "sum remaining immutable categories into Other cover",
        ],
    )


def _composition_binary(snapshot: dict[str, Any]) -> dict[str, Any]:
    rows = _land_rows(snapshot)
    forest = next(
        row for row in rows if str(row.get("category")) == "Forest"
    )
    forest_percent = _number(forest.get("percent_area"))
    forest_amount = _number(forest.get("raw_amount"))
    total_amount = sum(_number(row.get("raw_amount")) for row in rows)
    output = [
        {
            "category": "Forest",
            "raw_amount": forest_amount,
            "percent_area": forest_percent,
        },
        {
            "category": "All other cover",
            "raw_amount": total_amount - forest_amount,
            "percent_area": 100.0 - forest_percent,
        },
    ]
    return _derived_target(
        snapshot,
        "land_cover_distribution",
        output,
        profile="composition_binary",
        operations=[
            "retain immutable Forest value",
            "derive complement as 100 minus Forest share",
        ],
    )


def _composition_multi_series(snapshot: dict[str, Any]) -> dict[str, Any]:
    natural = {"Forest", "Wetland", "Water", "Shrub", "Grassland"}
    output = [
        {
            "group": (
                "Natural systems"
                if str(row.get("category")) in natural
                else "Human-modified"
            ),
            "category": str(row.get("category") or "Unspecified"),
            "percent_area": _number(row.get("percent_area")),
        }
        for row in _land_rows(snapshot)
    ]
    return _derived_target(
        snapshot,
        "land_cover_distribution",
        output,
        profile="composition_multi_series",
        operations=[
            "assign each immutable category to a documented cover group",
            "retain each category percentage unchanged",
        ],
    )


def _composition_many(snapshot: dict[str, Any]) -> dict[str, Any]:
    output = [
        {
            "category": str(row.get("category") or "Unspecified"),
            "raw_amount": _number(row.get("raw_amount")),
            "percent_area": _number(row.get("percent_area")),
        }
        for row in _land_rows(snapshot)
    ]
    return _derived_target(
        snapshot,
        "land_cover_distribution",
        output,
        profile="composition_many",
        operations=["retain all immutable land-cover rows and values"],
    )


def _flood_type_counts(snapshot: dict[str, Any]) -> dict[str, Any]:
    counts = Counter(
        str(row.get("event_type") or "Unspecified")
        for row in _base_rows(snapshot, "flood_history")
    )
    output = [
        {"event_type": category, "event_count": count}
        for category, count in counts.most_common(7)
    ]
    return _derived_target(
        snapshot,
        "flood_history",
        output,
        profile="flood_type_counts_few",
        operations=["count frozen event records by immutable event_type"],
    )


def _svi_many(snapshot: dict[str, Any]) -> dict[str, Any]:
    source = [
        row
        for row in _base_rows(
            snapshot,
            "social_vulnerability_historical",
        )
        if str(row.get("indicator") or "").strip()
    ]
    output = [
        {
            "indicator": str(row.get("indicator") or "Unspecified"),
            "percentile": _percentile_percentage(row.get("percentile")),
        }
        for row in sorted(
            source,
            key=lambda item: _number(item.get("percentile")),
            reverse=True,
        )[:12]
    ]
    return _derived_target(
        snapshot,
        "social_vulnerability_historical",
        output,
        profile="svi_many",
        operations=[
            "sort immutable indicator rows by percentile",
            "retain the first 12 rows for legibility",
            "convert 0-1 percentile proportions to 0-100 percentile units",
        ],
    )


def _svi_theme_profile(snapshot: dict[str, Any]) -> dict[str, Any]:
    source = _base_rows(snapshot, "social_vulnerability_historical")
    group_label = _target_location_label(
        snapshot,
        "social_vulnerability_historical",
    )
    theme_rows = [
        row
        for row in source
        if not str(row.get("indicator") or "").strip()
        and str(row.get("theme") or "").strip()
    ]
    if theme_rows:
        output = [
            {
                "category": str(row["theme"]),
                "group": group_label,
                "percentile": _percentile_percentage(
                    row.get("percentile")
                ),
            }
            for row in theme_rows
        ]
        operations = [
            "retain official theme-level rows with immutable percentiles",
            "convert 0-1 percentile proportions to 0-100 percentile units",
        ]
    else:
        groups: dict[str, list[float]] = defaultdict(list)
        for row in source:
            groups[str(row.get("theme") or "Unspecified")].append(
                _percentile_percentage(row.get("percentile"))
            )
        output = [
            {
                "category": theme,
                "group": group_label,
                "percentile": sum(values) / len(values),
            }
            for theme, values in groups.items()
            if values
        ]
        operations = [
            "compute arithmetic mean of immutable percentiles by theme",
            "convert 0-1 percentile proportions to 0-100 percentile units",
        ]
    return _derived_target(
        snapshot,
        "social_vulnerability_historical",
        output,
        profile="svi_theme_profile",
        operations=operations,
    )


def _season(month: int) -> str:
    if month in {12, 1, 2}:
        return "Winter"
    if month in {3, 4, 5}:
        return "Spring"
    if month in {6, 7, 8}:
        return "Summer"
    return "Fall"


def _precipitation_season_grouped(snapshot: dict[str, Any]) -> dict[str, Any]:
    totals: dict[tuple[str, str], float] = defaultdict(float)
    for row in _base_rows(snapshot, "precipitation_history"):
        group = str(row.get("series") or row.get("county") or "County")
        totals[(group, _season(int(row.get("month") or 1)))] += _number(
            row.get("precipitation_in")
        )
    order = {"Winter": 0, "Spring": 1, "Summer": 2, "Fall": 3}
    output = [
        {
            "series": group,
            "category": season,
            "precipitation_in": value,
        }
        for (group, season), value in sorted(
            totals.items(),
            key=lambda item: (order[item[0][1]], item[0][0]),
        )
    ]
    return _derived_target(
        snapshot,
        "precipitation_history",
        output,
        profile="precipitation_season_grouped",
        operations=[
            "map immutable month to meteorological season",
            "sum immutable precipitation values by county and season",
        ],
    )


def _precipitation_rows(
    snapshot: dict[str, Any],
    *,
    series_count: int,
    per_series: int = 12,
    preferred_series: str | None = None,
) -> list[dict[str, Any]]:
    source = _base_rows(snapshot, "precipitation_history")
    available_series = list(
        dict.fromkeys(
            str(row.get("series") or row.get("county") or "County")
            for row in source
        )
    )
    if preferred_series:
        preferred = preferred_series.casefold()
        available_series.sort(
            key=lambda series: (
                preferred not in series.casefold(),
                series.casefold(),
            )
        )
    series_names = available_series[:series_count]
    output: list[dict[str, Any]] = []
    for series in series_names:
        selected = [
            row
            for row in source
            if str(row.get("series") or row.get("county") or "County")
            == series
        ]
        selected.sort(key=lambda row: str(row.get("date") or ""))
        for row in selected[-per_series:]:
            output.append(
                {
                    "date": str(row.get("date")),
                    "series": series,
                    "precipitation_in": _number(row.get("precipitation_in")),
                }
            )
    return output


def _precipitation_series(
    snapshot: dict[str, Any],
    profile: str,
    series_count: int,
    *,
    preferred_series: str | None = None,
) -> dict[str, Any]:
    output = _precipitation_rows(
        snapshot,
        series_count=series_count,
        preferred_series=preferred_series,
    )
    return _derived_target(
        snapshot,
        "precipitation_history",
        output,
        profile=profile,
        operations=[
            f"retain latest 12 immutable observations for {series_count} series",
            *(
                [f"prioritize the requested {preferred_series} series"]
                if preferred_series
                else []
            ),
            "retain date, series label, and precipitation value",
        ],
    )


def _precipitation_two_group_distribution(
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    source = _precipitation_rows(
        snapshot,
        series_count=2,
        preferred_series="Mobile",
    )
    series_names = list(
        dict.fromkeys(str(row.get("series") or "County") for row in source)
    )
    by_date: dict[str, dict[str, float]] = defaultdict(dict)
    for row in source:
        by_date[str(row.get("date") or "")][
            str(row.get("series") or "County")
        ] = _number(row.get("precipitation_in"))
    output: list[dict[str, Any]] = []
    for date, values in sorted(by_date.items()):
        if not date or any(series not in values for series in series_names):
            continue
        average = sum(values[series] for series in series_names) / len(series_names)
        for series in series_names:
            output.append(
                {
                    "category": date[:7],
                    "series": series,
                    "precipitation_in": values[series],
                    "average": average,
                }
            )
    return _derived_target(
        snapshot,
        "precipitation_history",
        output,
        profile="precipitation_two_group_distribution",
        operations=[
            "retain the latest matched immutable months for both requested county series",
            "map each immutable date to a year-month category label",
            "retain each recorded precipitation value unchanged",
            "derive the paired monthly average as routing metadata",
        ],
    )


def _gauge_stage_single(snapshot: dict[str, Any]) -> dict[str, Any]:
    group_label = f"{_target_location_label(snapshot, 'river_gauge_history')} gauge"
    output = [
        {
            "date": str(row.get("date") or row.get("year")),
            "series": group_label,
            "stage_ft": _number(row.get("stage_ft")),
        }
        for row in _base_rows(snapshot, "river_gauge_history")
    ]
    return _derived_target(
        snapshot,
        "river_gauge_history",
        output,
        profile="gauge_stage_single_series",
        operations=["retain immutable date and stage_ft values"],
    )


def _temporal_part_to_whole(snapshot: dict[str, Any]) -> dict[str, Any]:
    source = _base_rows(snapshot, "flood_history")
    overall = Counter(
        str(row.get("event_type") or "Unspecified") for row in source
    )
    selected_types = [name for name, _count in overall.most_common(3)]
    grouped: dict[str, Counter[str]] = defaultdict(Counter)
    for row in source:
        event_type = str(row.get("event_type") or "Unspecified")
        if event_type not in selected_types:
            continue
        date = str(row.get("event_date") or "")
        year = date[:4] if len(date) >= 4 else "Unknown"
        grouped[year][event_type] += 1
    output: list[dict[str, Any]] = []
    for year, counts in sorted(grouped.items()):
        total = sum(counts.values()) or 1
        for event_type in selected_types:
            output.append(
                {
                    "date": year,
                    "series": event_type,
                    "percent": counts[event_type] / total * 100.0,
                }
            )
    return _derived_target(
        snapshot,
        "flood_history",
        output,
        profile="temporal_part_to_whole",
        operations=[
            "count immutable events by year and up to three available event types",
            "normalize retained event-type counts to 100 percent within each year",
        ],
    )


def _precipitation_rank_series(snapshot: dict[str, Any]) -> dict[str, Any]:
    source = _precipitation_rows(
        snapshot,
        series_count=2,
        per_series=10,
    )
    by_date: dict[str, dict[str, float]] = defaultdict(dict)
    for row in source:
        by_date[str(row["date"])][str(row["series"])] = _number(
            row["precipitation_in"]
        )
    output = list(source)
    for date, values in sorted(by_date.items()):
        if len(values) < 2:
            continue
        output.append(
            {
                "date": date,
                "series": "Two-county average",
                "precipitation_in": sum(values.values()) / len(values),
            }
        )
    return _derived_target(
        snapshot,
        "precipitation_history",
        output,
        profile="precipitation_rank_series",
        operations=[
            "retain latest 10 immutable observations for two county series",
            "derive arithmetic two-county average at matched dates",
        ],
    )


def _svi_reference(snapshot: dict[str, Any]) -> dict[str, Any]:
    source = [
        row
        for row in _base_rows(
            snapshot,
            "social_vulnerability_historical",
        )
        if str(row.get("indicator") or "").strip()
    ]
    source.sort(
        key=lambda row: _number(row.get("percentile")),
        reverse=True,
    )
    output = [
        {
            "indicator": str(row.get("indicator") or "Unspecified"),
            "percentile": _percentile_percentage(row.get("percentile")),
            "baseline": 50.0,
        }
        for row in source[:8]
    ]
    return _derived_target(
        snapshot,
        "social_vulnerability_historical",
        output,
        profile="svi_reference",
        operations=[
            "retain eight highest immutable indicator percentiles",
            "convert 0-1 percentile proportions to 0-100 percentile units",
            "attach documented evaluation reference value 50",
        ],
    )


def _land_cover_reference(snapshot: dict[str, Any]) -> dict[str, Any]:
    source = _land_rows(snapshot)
    equal_share = 100.0 / max(1, len(source))
    output: list[dict[str, Any]] = []
    for row in source:
        category = str(row.get("category") or "Unspecified")
        output.extend(
            [
                {
                    "category": category,
                    "group": "Observed share",
                    "value": _number(row.get("percent_area")),
                    "baseline": equal_share,
                },
                {
                    "category": category,
                    "group": "Equal-share reference",
                    "value": equal_share,
                    "baseline": equal_share,
                },
            ]
        )
    return _derived_target(
        snapshot,
        "land_cover_distribution",
        output,
        profile="land_cover_two_group_reference",
        operations=[
            "retain each immutable observed category percentage",
            "derive equal-share reference as 100 divided by category count",
        ],
    )


def _svi_two_state_reference(snapshot: dict[str, Any]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in _base_rows(snapshot, "social_vulnerability_historical"):
        if not str(row.get("indicator") or "").strip():
            continue
        groups[str(row.get("theme") or "Unspecified")].append(row)
    output: list[dict[str, Any]] = []
    for theme, rows in groups.items():
        values = [
            _percentile_percentage(row.get("percentile"))
            for row in rows
        ]
        average = sum(values) / len(values)
        maximum = max(values)
        output.extend(
            [
                {
                    "category": theme,
                    "group": "Theme average",
                    "value": average,
                    "baseline": 50.0,
                },
                {
                    "category": theme,
                    "group": "Highest indicator",
                    "value": maximum,
                    "baseline": 50.0,
                },
            ]
        )
    return _derived_target(
        snapshot,
        "social_vulnerability_historical",
        output,
        profile="svi_two_state_reference",
        operations=[
            "compute arithmetic theme mean from immutable percentiles",
            "select immutable maximum indicator percentile per theme",
            "convert 0-1 percentile proportions to 0-100 percentile units",
            "attach documented evaluation reference value 50",
        ],
    )


def _gauge_span_reference(snapshot: dict[str, Any]) -> dict[str, Any]:
    output: list[dict[str, Any]] = []
    for row in _base_rows(snapshot, "river_gauge_history"):
        category = (
            f"{row.get('gauge_id') or 'Gauge'} "
            f"{row.get('year') or str(row.get('date') or '')[:4]}"
        ).strip()
        output.extend(
            [
                {
                    "category": category,
                    "group": "Observed stage",
                    "value": _number(row.get("stage_ft")),
                    "baseline": 0.0,
                },
                {
                    "category": category,
                    "group": "Recorded maximum",
                    "value": _number(row.get("max_stage_ft")),
                    "baseline": 0.0,
                },
            ]
        )
    return _derived_target(
        snapshot,
        "river_gauge_history",
        output,
        profile="gauge_span_reference",
        operations=[
            "retain immutable stage_ft and max_stage_ft as two labeled endpoints",
            "attach zero as the display reference",
        ],
    )


def _gauge_two_quantitative(snapshot: dict[str, Any]) -> dict[str, Any]:
    output = [
        {
            "category": str(row.get("date") or row.get("year") or "Observation"),
            "stage_ft": _number(row.get("stage_ft")),
            "discharge_cfs": _number(row.get("discharge_cfs")),
            "max_stage_ft": _number(row.get("max_stage_ft")),
        }
        for row in _base_rows(snapshot, "river_gauge_history")
    ]
    return _derived_target(
        snapshot,
        "river_gauge_history",
        output,
        profile="gauge_two_quantitative",
        operations=[
            "retain immutable stage_ft and discharge_cfs",
            "bind immutable max_stage_ft to bubble size",
        ],
    )


def _flood_flow_matrix(snapshot: dict[str, Any]) -> dict[str, Any]:
    counts: Counter[tuple[str, str]] = Counter()
    for row in _base_rows(snapshot, "flood_history"):
        event_type = str(row.get("event_type") or "Unspecified event")
        event_year = str(row.get("event_date") or "")[:4] or "Unknown year"
        counts[(event_type, event_year)] += 1
    output = [
        {
            "event_type": event_type,
            "event_year": event_year,
            "year": (
                int(event_year)
                if event_year.isdigit()
                else event_year
            ),
            "event_count": count,
            "source": event_type,
            "target": event_year,
            "value": count,
        }
        for (event_type, event_year), count in sorted(
            counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]
    return _derived_target(
        snapshot,
        "flood_history",
        output,
        profile="flood_flow_matrix",
        operations=[
            "derive event year from immutable event_date",
            "count immutable event records by event_type and event_year pair",
            "copy event_year to the standard year alias without changing it",
            "add source-target-value aliases for the flow-shape contract",
        ],
    )


def _multi_source(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    targets = {
        "precipitation_history": _precipitation_series(
            snapshot,
            "multi_source_precipitation",
            1,
            preferred_series="Mobile",
        ),
        "land_cover_distribution": _composition_many(snapshot),
        "flood_history": _flood_type_counts(snapshot),
        "social_vulnerability_historical": _svi_theme_profile(snapshot),
    }
    for target in targets.values():
        target["derivation"]["profile"] = "multi_source"
    return targets


def build_profile_targets(
    snapshot: dict[str, Any],
    profile: str,
) -> dict[str, dict[str, Any]]:
    builders = {
        "composition_few": lambda: {
            "land_cover_distribution": _composition_few(snapshot)
        },
        "composition_binary": lambda: {
            "land_cover_distribution": _composition_binary(snapshot)
        },
        "composition_multi_series": lambda: {
            "land_cover_distribution": _composition_multi_series(snapshot)
        },
        "composition_many": lambda: {
            "land_cover_distribution": _composition_many(snapshot)
        },
        "flood_type_counts_few": lambda: {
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
        "precipitation_single_series": lambda: {
            "precipitation_history": _precipitation_series(
                snapshot,
                profile,
                1,
                preferred_series="Mobile",
            )
        },
        "gauge_stage_single_series": lambda: {
            "river_gauge_history": _gauge_stage_single(snapshot)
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
        "precipitation_rank_series": lambda: {
            "precipitation_history": _precipitation_rank_series(snapshot)
        },
        "svi_reference": lambda: {
            "social_vulnerability_historical": _svi_reference(snapshot)
        },
        "land_cover_two_group_reference": lambda: {
            "land_cover_distribution": _land_cover_reference(snapshot)
        },
        "precipitation_two_group_distribution": lambda: {
            "precipitation_history": _precipitation_two_group_distribution(snapshot)
        },
        "svi_two_state_reference": lambda: {
            "social_vulnerability_historical": _svi_two_state_reference(snapshot)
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
        "multi_source": lambda: _multi_source(snapshot),
    }
    if profile not in builders:
        raise KeyError(f"Unknown chart30 data profile: {profile}")
    return builders[profile]()


def build_retrieval_override(
    case: dict[str, Any],
    snapshot: dict[str, Any],
) -> dict[str, Any]:
    targets = build_profile_targets(snapshot, str(case["data_profile"]))
    expected = set(case.get("source_target_ids") or [])
    if set(targets) != expected:
        raise ValueError(
            f"{case.get('case_id')} profile target mismatch: "
            f"expected {sorted(expected)}, built {sorted(targets)}."
        )
    return {
        "pipeline": "clearvis_step1_intake_router",
        "version": "0.1.0-chart30-replay",
        "user_requirement": case["requirement"],
        "action_words": [],
        "time_context": {
            "bucket": "historical",
            "signals": ["evaluation_replay"],
        },
        "entities": {
            "locations": [
                {
                    "type": "county",
                    "name": "Mobile",
                    "state": "Alabama",
                    "state_abbr": "AL",
                }
            ]
        },
        "retrieval_plan": [
            {
                "target_id": target_id,
                "priority": index + 1,
                "reason": "Frozen routed-retrieval replay for chart30 evaluation.",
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
            "snapshot_id": snapshot.get("snapshot_id"),
            "snapshot_sha256": sha256_json(snapshot),
            "data_profile": case["data_profile"],
            "immutable_after_step2": True,
        },
    }
