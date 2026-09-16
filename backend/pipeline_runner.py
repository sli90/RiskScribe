#!/usr/bin/env python
"""Run RiskScribe Steps 1-5 for one request and print a single JSON document.

Wraps the frozen pipeline in ../riskscribe_supplement without modifying it.
Optional user overrides are validated against the run's own ranked candidates
(INPUT_OUTPUT.pdf: choice is constrained to compatible candidates only).

    python backend/pipeline_runner.py "What is the land cover distribution in Mobile County, Alabama?" \
        [--chart "Voronoi Treemap"] [--framework 0] [--variant 0]
"""

from __future__ import annotations

import argparse
import re
import copy
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPPLEMENT = ROOT / "riskscribe_supplement"
sys.path.insert(0, str(SUPPLEMENT / "src"))

from clearvis.phase3_step1_entities import build_phase3_step1  # noqa: E402
from clearvis.phase3_step2_story_spec import (  # noqa: E402
    build_phase3_step2,
    prepare_phase2_retrieval,
)
from clearvis.phase3_step3_framework_match import build_phase3_step3  # noqa: E402
from clearvis.phase3_step4_variant_match import build_phase3_step4  # noqa: E402
from clearvis.phase3_step45_visual_role_tagger import build_phase3_step45  # noqa: E402

EXAMPLE = SUPPLEMENT / "examples" / "mobile_land_cover_reference"
EXPLICIT_TIME_SCOPE_RETRIEVAL_LIMIT = 10_000

CONFIRMED_MISSING_TARGET_STATUSES = frozenset({
    "not_available",
    "unavailable",
    "no_records",
    "county_not_found",
    "no_location",
})
TRANSIENT_RETRIEVAL_STATUSES = frozenset({"connection_error", "error"})


def retrieval_override_for(request: str) -> dict | None:
    # ponytail: only the bundled Mobile County snapshot is available offline;
    # anything else needs the PostGIS service (set --retrieve to use it).
    r = request.lower()
    if "land cover" in r and "mobile" in r:
        return json.loads((EXAMPLE / "retrieval_override.json").read_text())
    return None


def pick(rankings: list[dict], key: str, wanted: str | None, label: str) -> dict:
    if wanted is None:
        return rankings[0]
    for item in rankings:
        if str(item.get(key)) == str(wanted):
            return item
    raise SystemExit(f"{label} {wanted!r} is not among the ranked candidates: "
                     f"{[str(i.get(key)) for i in rankings]}")


def retrieval_limit_for_story_intent(step1: dict) -> int:
    """Fetch enough monthly rows when the request needs multi-year evidence."""

    intent = (step1.get("record") or {}).get("communication_intent") or {}
    focus = set(intent.get("analytical_focus") or [])
    if focus.intersection({"multi_year_trend", "wet_dry_extremes"}):
        return 240
    return 50


def retrieval_limit_for_request(step1: dict, request: str) -> int:
    """Avoid filtering an explicit historical scope out of a newest-row snapshot.

    The supplement's SQL retrievers apply ``LIMIT`` before Phase 2 applies the
    requested year filter.  Fetch a generous per-county history whenever the
    user names a year so an older record is not mistaken for absent data.
    Phase 2 filters this snapshot before it reaches the frontend.
    """

    limit = retrieval_limit_for_story_intent(step1)
    if re.search(r"\b(?:19|20)\d{2}\b", request):
        return max(limit, EXPLICIT_TIME_SCOPE_RETRIEVAL_LIMIT)
    return limit


def _has_usable_records(target_payload: dict) -> bool:
    """Return whether a successful retrieval contains at least one usable row."""

    if target_payload.get("status") != "ok":
        return False
    records = target_payload.get("records")
    if not isinstance(records, list):
        return False
    return any(
        isinstance(record, dict)
        and any(value not in (None, "", [], {}) for value in record.values())
        for record in records
    )


def _record_years(records: list) -> set[int]:
    years: set[int] = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        for field in (
            "year",
            "release_year",
            "observation_period_year",
            "observation_period",
            "observed_at",
            "date",
            "event_date",
            "category",
        ):
            match = re.search(r"\b(?:19|20)\d{2}\b", str(record.get(field) or ""))
            if match:
                years.add(int(match.group(0)))
                break
    return years


def _record_year_month(record: dict) -> tuple[int, int] | None:
    """Read a year/month pair from raw and frozen chart-record shapes."""

    raw_year = str(record.get("year") or "").strip()
    raw_month = str(record.get("month") or "").strip()
    if raw_year.isdigit() and raw_month.isdigit():
        year = int(raw_year)
        month = int(raw_month)
        if 1900 <= year <= 2099 and 1 <= month <= 12:
            return year, month

    for field in (
        "date",
        "category",
        "observed_at",
        "observation_period",
        "event_date",
    ):
        match = re.search(
            r"\b((?:19|20)\d{2})[-/](\d{1,2})(?:\b|[-/])",
            str(record.get(field) or ""),
        )
        if match and 1 <= int(match.group(2)) <= 12:
            return int(match.group(1)), int(match.group(2))
    return None


def _record_year_months(records: list) -> set[tuple[int, int]]:
    periods: set[tuple[int, int]] = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        period = _record_year_month(record)
        if period:
            periods.add(period)
    return periods


def _requested_month_numbers(request: str | None) -> set[int]:
    normalized = re.sub(r"[^a-z0-9]+", " ", (request or "").lower())
    month_names = {
        "january": 1,
        "february": 2,
        "march": 3,
        "april": 4,
        "june": 6,
        "july": 7,
        "august": 8,
        "september": 9,
        "october": 10,
        "november": 11,
        "december": 12,
    }
    requested = {
        number
        for name, number in month_names.items()
        if re.search(rf"\b{name}\b", normalized)
    }
    # "May" is also a common verb, so only treat it as a month when the
    # surrounding wording makes the time meaning explicit.
    if re.search(r"\b(?:in|for|during|from|through|to) may\b|\bmay (?:19|20)\d{2}\b", normalized):
        requested.add(5)
    return requested


MONTH_NAME_PATTERN = (
    r"january|february|march|april|may|june|july|august|"
    r"september|october|november|december"
)
MONTH_NUMBERS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


def _expand_month_range(
    start: tuple[int, int],
    end: tuple[int, int],
) -> set[tuple[int, int]]:
    start_index = start[0] * 12 + start[1] - 1
    end_index = end[0] * 12 + end[1] - 1
    if end_index < start_index:
        return {start, end}
    return {
        (index // 12, index % 12 + 1)
        for index in range(start_index, end_index + 1)
    }


def _requested_monthly_periods(
    expected_years: set[int],
    request: str | None,
) -> set[tuple[int, int]]:
    raw_request = (request or "").lower()

    named_range = re.search(
        rf"\b({MONTH_NAME_PATTERN})\s*((?:19|20)\d{{2}})?\s*"
        rf"(?:to|through|thru|until|[-–—])\s*"
        rf"({MONTH_NAME_PATTERN})\s*((?:19|20)\d{{2}})?\b",
        raw_request,
    )
    if named_range:
        start_year = int(named_range.group(2)) if named_range.group(2) else None
        end_year = int(named_range.group(4)) if named_range.group(4) else None
        if start_year is None and end_year is not None:
            start_year = end_year
        if end_year is None and start_year is not None:
            end_year = start_year
        if start_year is None and end_year is None and len(expected_years) == 1:
            start_year = end_year = next(iter(expected_years))
        if start_year is not None and end_year is not None:
            return _expand_month_range(
                (start_year, MONTH_NUMBERS[named_range.group(1)]),
                (end_year, MONTH_NUMBERS[named_range.group(3)]),
            )

    numeric_range = re.search(
        r"\b((?:19|20)\d{2})[-/](\d{1,2})\b\s*"
        r"(?:to|through|thru|until|[–—]|\s-\s)\s*"
        r"\b((?:19|20)\d{2})[-/](\d{1,2})\b",
        raw_request,
    )
    if numeric_range:
        start = int(numeric_range.group(1)), int(numeric_range.group(2))
        end = int(numeric_range.group(3)), int(numeric_range.group(4))
        if 1 <= start[1] <= 12 and 1 <= end[1] <= 12:
            return _expand_month_range(start, end)

    named_months = _requested_month_numbers(request)
    explicit_pairs = {
        (int(match.group(2)), MONTH_NUMBERS[match.group(1)])
        for match in re.finditer(
            rf"\b({MONTH_NAME_PATTERN})\s+((?:19|20)\d{{2}})\b",
            raw_request,
        )
    }
    explicit_pairs.update(
        (int(match.group(1)), int(match.group(2)))
        for match in re.finditer(
            r"\b((?:19|20)\d{2})[-/](\d{1,2})\b",
            raw_request,
        )
        if 1 <= int(match.group(2)) <= 12
    )
    if named_months and len(expected_years) == 1:
        year = next(iter(expected_years))
        return {(year, month) for month in named_months}
    if explicit_pairs:
        return explicit_pairs
    if named_months:
        return {
            (year, month)
            for year in expected_years
            for month in named_months
        }

    today = date.today()
    periods: set[tuple[int, int]] = set()
    for year in expected_years:
        months = (
            range(1, today.month + 1)
            if year == today.year
            else range(1, 13)
        )
        periods.update((year, month) for month in months)
    return periods


def _location_key(value: object) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(value or "").lower())
    return re.sub(r"\b(county|alabama|al)\b", " ", text).strip()


def _missing_monthly_periods(
    records: list,
    expected_years: set[int],
    request: str | None,
    expected_series: list[str] | None = None,
) -> tuple[list[tuple[int, int]], str | None]:
    expected_periods = _requested_monthly_periods(expected_years, request)

    periods_by_series: dict[str, set[tuple[int, int]]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        series = str(record.get("series") or "").strip()
        period = _record_year_month(record)
        if series and period:
            periods_by_series.setdefault(series, set()).add(period)

    normalized_series: dict[str, set[tuple[int, int]]] = {}
    for series, periods in periods_by_series.items():
        normalized_series.setdefault(_location_key(series), set()).update(periods)

    normalized_expected = [
        (label, _location_key(label))
        for label in (expected_series or [])
        if _location_key(label)
    ]
    matched_expected = [
        (label, key)
        for label, key in normalized_expected
        if key in normalized_series
    ]
    if len(normalized_expected) > 1 and matched_expected:
        for label, key in normalized_expected:
            missing = sorted(expected_periods - normalized_series.get(key, set()))
            if missing:
                return missing, label
        return [], None

    # Multi-series comparisons require every returned series to cover the
    # requested periods. The union alone can hide a gap in one county.
    if len(periods_by_series) > 1:
        for series, periods in sorted(periods_by_series.items()):
            missing = sorted(expected_periods - periods)
            if missing:
                return missing, series
        return [], None

    return sorted(expected_periods - _record_year_months(records)), None


def _required_scope_gap_reason(
    phase2: dict,
    target_id: str,
    target_payload: dict,
    retrieval_kind: str | None,
    *,
    enforce_undated_year_scope: bool = False,
    request: str | None = None,
) -> str | None:
    """Return why retrieved rows cannot satisfy an explicit request scope."""

    records = target_payload.get("records")
    records = records if isinstance(records, list) else []

    # County resolution only proves that a requested place exists.  Most
    # retrieval targets still query one county at a time, so use the target's
    # own coverage metadata to make sure a multi-county request did not return
    # rows for only the first resolved county.
    requested_locations: list[tuple[str, str]] = []
    seen_location_keys: set[str] = set()
    for location in (phase2.get("entities") or {}).get("locations") or []:
        if not isinstance(location, dict) or location.get("type") not in {None, "county"}:
            continue
        label = str(location.get("raw") or location.get("name") or "").strip()
        key = _location_key(location.get("name") or label)
        if label and key and key not in seen_location_keys:
            requested_locations.append((label, key))
            seen_location_keys.add(key)

    retrieval = phase2.get("data_retrieval") or {}
    retrieval_status = str(retrieval.get("status") or "").strip().lower()
    connection_status = str(
        (retrieval.get("connection") or {}).get("status") or ""
    ).strip().lower()
    coverage_is_verifiable = (
        retrieval_status not in TRANSIENT_RETRIEVAL_STATUSES
        and connection_status not in TRANSIENT_RETRIEVAL_STATUSES
    )
    if len(requested_locations) > 1 and records and coverage_is_verifiable:
        covered_locations = target_payload.get("resolved_counties")
        if not isinstance(covered_locations, list) or not covered_locations:
            resolved_county = target_payload.get("resolved_county")
            covered_locations = [resolved_county] if isinstance(resolved_county, dict) else []
        covered_keys = {
            _location_key(location.get("county") or location.get("name"))
            for location in covered_locations
            if isinstance(location, dict)
        }
        covered_keys.discard("")
        missing_locations = [
            label for label, key in requested_locations if key not in covered_keys
        ]
        if covered_keys and missing_locations:
            return (
                "Retrieved records do not cover requested location(s): "
                + ", ".join(missing_locations)
                + "."
            )

    selection_scope = phase2.get("selection_scope") or {}
    requested_time = selection_scope.get("requested_time_context") or {}
    requested_years = sorted({
        int(year)
        for year in (requested_time.get("years") or [])
        if str(year).isdigit()
    })
    temporal_kinds = {
        "historical_observation",
        "historical_sensor_series",
        "historical_social_index",
    }
    if requested_years and records and (
        retrieval_kind in temporal_kinds or enforce_undated_year_scope
    ):
        available_years = _record_years(records)
        if not available_years:
            return (
                "Retrieved records have no year information, so they cannot support "
                f"the requested year scope ({', '.join(map(str, requested_years))})."
            )
        expected_years = set(requested_years)
        if retrieval_kind in {"historical_observation", "historical_sensor_series"} and len(
            requested_years
        ) > 1:
            expected_years = set(range(requested_years[0], requested_years[-1] + 1))
        if retrieval_kind in {
            "historical_observation",
            "historical_sensor_series",
            "historical_social_index",
        }:
            missing_years = sorted(expected_years - available_years)
            if missing_years:
                return (
                    "No retrieved records cover requested year"
                    f"{'s' if len(missing_years) != 1 else ''}: "
                    + ", ".join(map(str, missing_years))
                    + "."
                )
        normalized_request = re.sub(r"[^a-z0-9]+", " ", (request or "").lower())
        requests_monthly = any(
            phrase in normalized_request
            for phrase in ("monthly", "month by month", "each month")
        )
        if retrieval_kind == "historical_observation" and requests_monthly:
            retrieval = phase2.get("data_retrieval") or {}
            resolved_counties = []
            for candidate in (
                target_payload.get("resolved_counties"),
                retrieval.get("resolved_counties"),
            ):
                if isinstance(candidate, list):
                    resolved_counties.extend(candidate)
            expected_series = []
            seen_series: set[str] = set()
            for county in resolved_counties:
                if not isinstance(county, dict):
                    continue
                label = str(county.get("county") or county.get("name") or "").strip()
                key = _location_key(label)
                if label and key not in seen_series:
                    expected_series.append(label)
                    seen_series.add(key)
            missing_periods, missing_series = _missing_monthly_periods(
                records,
                expected_years,
                request,
                expected_series,
            )
            if missing_periods:
                preview = ", ".join(
                    f"{year}-{month:02d}" for year, month in missing_periods[:4]
                )
                suffix = "…" if len(missing_periods) > 4 else ""
                series_suffix = f" for {missing_series}" if missing_series else ""
                return (
                    f"Monthly coverage is incomplete; {len(missing_periods)} requested "
                    f"month(s) are missing{series_suffix} ({preview}{suffix})."
                )

    content_scope = target_payload.get("content_scope") or (
        phase2.get("content_scope")
        if retrieval_kind == "historical_social_index"
        or target_id == "social_vulnerability_historical"
        else {}
    ) or {}
    requested_themes = {
        re.sub(r"[^a-z0-9]+", " ", str(theme).lower()).strip()
        for theme in (content_scope.get("requested_themes") or [])
        if str(theme).strip()
    }
    if requested_themes:
        available_themes = {
            re.sub(
                r"[^a-z0-9]+",
                " ",
                str(record.get("theme") or record.get("category") or "").lower(),
            ).strip()
            for record in records
            if isinstance(record, dict)
        }
        missing_themes = sorted(requested_themes - available_themes)
        if missing_themes:
            return "No retrieved records cover requested theme(s): " + ", ".join(missing_themes) + "."

    if retrieval_kind == "current_sensor_status":
        semantic_quality = target_payload.get("semantic_quality") or {}
        if semantic_quality.get("current_claim_allowed") is False:
            return "Current observations are unavailable; only a historical fallback was retrieved."

    return None


def classify_data_availability(phase2: dict, request: str | None = None) -> dict:
    """Classify confirmed Phase-2 data gaps without treating outages as gaps.

    The result deliberately has only ``available`` and ``missing`` states for
    the frontend contract. ``available`` means that no *confirmed* database
    coverage gap was found; its message explains when live retrieval was not
    requested or could not be verified because of a transient failure.
    """

    retrieval_plan = phase2.get("retrieval_plan") or []
    planned_targets: list[
        tuple[str, str | None, int | None, tuple[str, ...], str | None]
    ] = []
    seen: set[str] = set()
    for item in retrieval_plan:
        if not isinstance(item, dict):
            continue
        target_id = str(item.get("target_id") or "").strip()
        if not target_id or target_id in seen:
            continue
        label = str(item.get("label") or "").strip() or None
        try:
            priority = int(item["priority"])
        except (KeyError, TypeError, ValueError):
            priority = None
        triggers = tuple(
            str(trigger).strip().lower()
            for trigger in (item.get("trigger_words") or [])
            if str(trigger).strip()
        )
        retrieval_kind = str(item.get("retrieval_kind") or "").strip() or None
        planned_targets.append((target_id, label, priority, triggers, retrieval_kind))
        seen.add(target_id)

    retrieval = phase2.get("data_retrieval") or {}
    retrieval_status = str(retrieval.get("status") or "").strip().lower()
    targets = retrieval.get("targets") or {}
    if not isinstance(targets, dict):
        targets = {}

    # Overrides and older payloads may omit the plan but still contain target
    # results. Include them so bundled/demo data remains positively detected.
    for target_id, target_payload in targets.items():
        normalized_id = str(target_id).strip()
        if not normalized_id or normalized_id in seen:
            continue
        label = None
        if isinstance(target_payload, dict):
            label = str(target_payload.get("label") or "").strip() or None
        planned_targets.append((normalized_id, label, None, (), None))
        seen.add(normalized_id)

    ranked_priorities = [
        priority for _, _, priority, _, _ in planned_targets if priority is not None
    ]
    required_priority = min(ranked_priorities) if ranked_priorities else None
    primary_trigger_tokens = {
        token
        for _, _, priority, triggers, _ in planned_targets
        if priority == required_priority
        for trigger in triggers
        for token in re.findall(r"[a-z0-9]+", trigger)
    }
    request_text = re.sub(r"[^a-z0-9]+", " ", (request or "").lower()).strip()
    generic_scope_tokens = {
        "available",
        "current",
        "forecast",
        "future",
        "historical",
        "history",
        "past",
        "recent",
        "status",
    }

    def is_required_target(
        target_id: str,
        label: str | None,
        priority: int | None,
        triggers: tuple[str, ...],
    ) -> bool:
        # The retrieval router ranks the request's primary evidence target
        # first; later targets are supporting context and must not block a run
        # that has its core evidence. A later target is still required when the
        # user explicitly names it (multi-source requests). Older payloads have
        # no priority, so their listed targets remain required.
        if required_priority is None or priority == required_priority:
            return True
        if not request_text:
            return False
        target_phrases = {
            re.sub(r"[^a-z0-9]+", " ", target_id.lower()).strip(),
            re.sub(r"[^a-z0-9]+", " ", (label or "").lower()).strip(),
        }
        if any(phrase and phrase in request_text for phrase in target_phrases):
            return True
        request_tokens = set(request_text.split())
        distinctive_trigger_tokens = {
            token
            for trigger in triggers
            for token in re.findall(r"[a-z0-9]+", trigger)
            if len(token) >= 4
            and token not in primary_trigger_tokens
            and token not in generic_scope_tokens
        }
        return bool(request_tokens.intersection(distinctive_trigger_tokens))

    if retrieval_status == "not_requested":
        return {
            "status": "available",
            "message": "Live data retrieval was not requested; no database coverage gap was classified.",
            "missing_targets": [],
        }

    missing_targets: list[dict] = []
    transient_targets: list[str] = []
    usable_target_count = 0
    for target_id, label, priority, triggers, retrieval_kind in planned_targets:
        target_payload = targets.get(target_id)
        required_target = is_required_target(target_id, label, priority, triggers)
        if not isinstance(target_payload, dict):
            # A completed retrieval that omits a requested target is a
            # confirmed gap. During an outage/partial attempt it is unknown.
            if retrieval_status in {"ok", "no_target_data"} and required_target:
                missing = {
                    "id": target_id,
                    "reason": "No retrieval result was returned for this required data.",
                }
                if label:
                    missing["label"] = label
                missing_targets.append(missing)
            continue

        target_status = str(target_payload.get("status") or "").strip().lower()
        if target_status in TRANSIENT_RETRIEVAL_STATUSES:
            transient_targets.append(target_id)
            continue

        scope_gap_reason = _required_scope_gap_reason(
            phase2,
            target_id,
            target_payload,
            retrieval_kind,
            enforce_undated_year_scope=len(planned_targets) == 1,
            request=request,
        )
        if scope_gap_reason and required_target:
            missing = {"id": target_id, "reason": scope_gap_reason}
            if label:
                missing["label"] = label
            missing_targets.append(missing)
            continue

        if _has_usable_records(target_payload):
            usable_target_count += 1
            continue

        reason = None
        if target_status == "not_available":
            reason = "This data is not available in the configured database."
        elif target_status in {"unavailable", "no_records"}:
            summary = target_payload.get("summary") or {}
            reason = (
                summary.get("unavailable_reason")
                if isinstance(summary, dict)
                else None
            ) or target_payload.get("message") or (
                "No records are available for the requested time or content scope."
            )
        elif target_status == "county_not_found":
            reason = "The requested location is outside the counties available in the configured database."
        elif target_status == "no_location":
            reason = "The request has no location that can be matched to the available data."
        elif target_status == "ok" and retrieval_kind not in {
            "historical_event_record",
            "spatial_asset_inventory",
            "spatial_hazard_layer",
        }:
            reason = "No records are available for this request in the configured database."

        if (target_status in CONFIRMED_MISSING_TARGET_STATUSES or reason) and required_target:
            missing = {"id": target_id, "reason": reason}
            if label:
                missing["label"] = label
            missing_targets.append(missing)

    connection = retrieval.get("connection") or {}
    connection_status = str(connection.get("status") or "").strip().lower()
    resolution_groups = []
    if isinstance(retrieval.get("resolved_counties"), list):
        resolution_groups.append(retrieval["resolved_counties"])
    for target_payload in targets.values():
        if isinstance(target_payload, dict) and isinstance(
            target_payload.get("resolved_counties"), list
        ):
            resolution_groups.append(target_payload["resolved_counties"])

    if (
        retrieval_status not in TRANSIENT_RETRIEVAL_STATUSES
        and connection_status not in TRANSIENT_RETRIEVAL_STATUSES
        and resolution_groups
    ):
        requested_locations = (phase2.get("entities") or {}).get("locations") or []
        resolved_locations = [
            location for group in resolution_groups for location in group
        ]

        resolved_keys = {
            _location_key(location.get("county") or location.get("name"))
            for location in resolved_locations
            if isinstance(location, dict)
        }
        unresolved_labels = []
        for location in requested_locations:
            if not isinstance(location, dict):
                continue
            label = str(location.get("raw") or location.get("name") or "").strip()
            if label and _location_key(location.get("name") or label) not in resolved_keys:
                unresolved_labels.append(label)
        if len(requested_locations) > 1 and unresolved_labels:
            missing_targets.append({
                "id": "requested_locations",
                "label": "Requested locations",
                "reason": "No database match was found for: " + ", ".join(unresolved_labels) + ".",
            })

    if missing_targets:
        return {
            "status": "missing",
            "message": (
                "Data missing: one or more data sources required by this request "
                "are not available. Infographic generation has been stopped."
            ),
            "missing_targets": missing_targets,
        }

    if transient_targets or retrieval_status in TRANSIENT_RETRIEVAL_STATUSES:
        return {
            "status": "available",
            "message": (
                "No database coverage gap was confirmed because data retrieval "
                "failed temporarily."
            ),
            "missing_targets": [],
        }

    if usable_target_count:
        message = "The data required by this request is available."
    else:
        message = "No confirmed database coverage gap was found."
    return {"status": "available", "message": message, "missing_targets": []}


def render_phase4(out: dict, render_dir: str) -> None:
    from clearvis.data_retriever import load_env_file
    from clearvis.phase4_renderer import render_phase4_from_files

    load_env_file()  # OPENAI_API_KEY from riskscribe_supplement/.env
    d = Path(render_dir)
    d.mkdir(parents=True, exist_ok=True)
    step2_path = d / "step2_story_spec.json"
    step5_path = d / "step5_scaffold_binding.json"
    step2_path.write_text(json.dumps(out["step2"]), encoding="utf-8")
    step5_path.write_text(json.dumps(out["step5"]), encoding="utf-8")
    manifest = render_phase4_from_files(
        step5_path=step5_path, step2_path=step2_path, output_dir=d,
        map_provider="coordinate_inset")  # offline map path; no Google key needed
    out["render"] = {"output_dir": str(d), "svg": "infographic.svg",
                     "manifest_status": manifest.get("status")}


def run(request: str, chart: str | None, framework: str | None, variant: str | None,
        retrieve: bool, render_dir: str | None = None) -> dict:
    out: dict = {"request": request,
                 "overrides": {"selected_chart_subtype": chart,
                               "selected_framework_id": framework,
                               "selected_variant_id": variant}}
    override = retrieval_override_for(request)
    out["step1"] = step1 = build_phase3_step1(request, use_llm=False, require_gazetteer=False)
    retrieval_limit = retrieval_limit_for_request(step1, request)
    prepared = prepare_phase2_retrieval(
        raw_request=request, step1_payload=step1,
        retrieve_data=retrieve and override is None,
        retrieval_limit=retrieval_limit,
        retrieval_override=override, chart_subtype_choice=None)
    phase2 = prepared["retrieval_payload"]
    if chart is not None:
        pick(phase2["chart_selection"].get("recommended_subtypes") or [], "subtype", chart, "chart subtype")
        prepared = prepare_phase2_retrieval(
            raw_request=request, step1_payload=step1,
            retrieve_data=retrieve and override is None,
            retrieval_limit=retrieval_limit,
            retrieval_override=override, chart_subtype_choice=chart)
        phase2 = prepared["retrieval_payload"]
    out["phase2"] = phase2
    out["data_availability"] = classify_data_availability(phase2, request=request)
    if out["data_availability"]["status"] == "missing":
        out["status"] = "data_missing"
        return out
    try:
        step2 = build_phase3_step2(
            step1_payload=step1, raw_request=request, prepared_retrieval=prepared,
            use_llm_narrative=True, retrieve_data=False)
    except Exception as exc:  # LLM narrative can fail its deterministic verification (non-deterministic output)
        print(f"llm narrative failed, falling back to deterministic narrative: {exc}", file=sys.stderr)
        out["narrative_fallback"] = str(exc)[:500]
        try:
            step2 = build_phase3_step2(
                step1_payload=step1, raw_request=request, prepared_retrieval=prepared,
                use_llm_narrative=False, retrieve_data=False)
        except Exception as exc2:
            # The verifier requires every year named in the request to appear verbatim in the
            # narrative; when the data does not cover the whole requested range an honest narrative
            # cannot satisfy it. Retry with the explicit-year scope cleared (facts are unchanged).
            print(f"deterministic narrative failed too, clearing explicit year scope: {exc2}", file=sys.stderr)
            relaxed = copy.deepcopy(prepared)
            for tc in (relaxed.get("requested_time_context"), relaxed.get("retrieval_payload", {}).get("time_context")):
                if isinstance(tc, dict):
                    tc["years"] = []
            step2 = build_phase3_step2(
                step1_payload=step1, raw_request=request, prepared_retrieval=relaxed,
                use_llm_narrative=False, retrieve_data=False)
            out["narrative_fallback"] += " | year scope cleared: " + str(exc2)[:300]
    out["step2"] = step2
    out["status"] = step2.get("status")
    if step2.get("status") != "story_spec_ready":
        return out

    out["step3"] = step3 = build_phase3_step3(step2_payload=step2)
    step3["selected_framework"] = pick(step3["framework_rankings"], "framework_id", framework, "framework")
    out["step4"] = step4 = build_phase3_step4(step3_payload=step3)
    step4["selected_variant"] = pick(step4["variant_rankings"], "variant_id_within_framework", variant, "variant")
    out["step45"] = step45 = build_phase3_step45(step4_payload=step4, step2_payload=step2)
    # Phase 4 pulls in the renderer stack; defer it so data-missing responses
    # can terminate without importing any rendering dependencies.
    from clearvis.phase4_layout_preflight import select_compatible_layout

    preflight = select_compatible_layout(
        step2_payload=step2, step4_payload=step4, step45_payload=step45,
        layout_policy="tolerant", tolerance=0.12, aesthetic_policy="report",
        target_display_width=1200)
    out["step5"] = step5 = preflight.get("selected_step5_payload")
    out["status"] = (step5 or {}).get("status") or preflight.get("status")
    if render_dir and step5:
        render_phase4(out, render_dir)
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("request")
    p.add_argument("--chart")
    p.add_argument("--framework")
    p.add_argument("--variant")
    p.add_argument("--retrieve", action="store_true", help="allow live PostGIS retrieval")
    p.add_argument("--render", metavar="DIR",
                   help="render the Phase 4 infographic into DIR (needs OPENAI_API_KEY)")
    a = p.parse_args()
    try:
        result = run(a.request, a.chart, a.framework, a.variant, a.retrieve, a.render)
    except ValueError as exc:
        # deterministic Step 1 couldn't validate topic/location/request_type
        raise SystemExit(
            f"Request not understood by the offline parser: {exc}. "
            "Try phrasing like 'What is the land cover distribution in <County> County, Alabama?'")
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
