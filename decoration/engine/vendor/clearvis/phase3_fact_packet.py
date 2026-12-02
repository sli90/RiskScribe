"""Immutable, provenance-aware facts for Phase 3 narrative planning."""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any


CURRENT_WORDS = ["current", "currently", "today", "now", "real-time", "live"]
INTERPRETIVE_RISK_WORDS = [
    "safe",
    "normal",
    "critical",
    "dangerous",
    "emergency",
    "alarming",
]


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def sha256_json(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _number(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _targets(retrieval_payload: dict[str, Any]) -> dict[str, Any]:
    return (retrieval_payload.get("data_retrieval") or {}).get("targets") or {}


def _first_record(target: dict[str, Any] | None) -> dict[str, Any]:
    records = (target or {}).get("records") or []
    return records[0] if records and isinstance(records[0], dict) else {}


def _source_label(source: dict[str, Any]) -> str:
    system = str(source.get("system") or "").strip()
    agency = str(source.get("agency") or "").strip()
    table = str(source.get("table") or "").strip()
    if system and agency:
        return f"{agency} {system}"
    return system or agency or table or "retrieved source"


def _format_timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("Observed %b %d, %Y at %H:%M UTC")


def _numeric_tokens(value: Any) -> list[str]:
    tokens: set[str] = set()

    def visit(item: Any) -> None:
        if isinstance(item, bool) or item is None:
            return
        if isinstance(item, (int, float)):
            numeric = float(item)
            tokens.add(str(item))
            tokens.add(f"{numeric:g}")
            tokens.add(f"{numeric:.1f}".rstrip("0").rstrip("."))
            tokens.add(f"{numeric:.2f}".rstrip("0").rstrip("."))
            tokens.add(f"{numeric:.3f}".rstrip("0").rstrip("."))
            return
        if isinstance(item, str):
            tokens.update(re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", item))
            return
        if isinstance(item, dict):
            for nested in item.values():
                visit(nested)
            return
        if isinstance(item, list):
            for nested in item:
                visit(nested)

    visit(value)
    return sorted(token for token in tokens if token)


def _fact(
    fact_id: str,
    *,
    kind: str,
    label: str,
    value: Any,
    display: str,
    source_ref: str,
    claim_tags: list[str],
    unit: str | None = None,
    provenance_class: str = "A",
    narratable: bool = True,
    derived_from: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "fact_id": fact_id,
        "kind": kind,
        "label": label,
        "value": deepcopy(value),
        "unit": unit,
        "display": display,
        "source_ref": source_ref,
        "provenance_class": provenance_class,
        "claim_tags": list(dict.fromkeys(claim_tags)),
        "narratable": narratable,
        "derived_from": list(derived_from or []),
        "value_numeric_tokens": _numeric_tokens(value),
        "numeric_tokens": _numeric_tokens({"value": value, "display": display}),
    }


def _location_text(location: dict[str, Any] | None) -> str:
    location = location or {}
    name = str(location.get("name") or location.get("raw") or "Unknown location")
    name = re.sub(r"\s+County\b", "", name, flags=re.IGNORECASE).strip()
    state = str(location.get("state_abbr") or location.get("state") or "").strip()
    return f"{name} County, {state}" if state else f"{name} County"


def _request_locations(step1_record: dict[str, Any]) -> list[dict[str, Any]]:
    locations = [
        step1_record.get("location"),
        *(step1_record.get("additional_locations") or []),
    ]
    return [location for location in locations if isinstance(location, dict)]


def _locations_text(locations: list[dict[str, Any]]) -> str:
    if not locations:
        return "Unknown location"
    if len(locations) == 1:
        return _location_text(locations[0])
    names = [
        re.sub(
            r"\s+County\b",
            "",
            str(location.get("name") or location.get("raw") or "Unknown"),
            flags=re.IGNORECASE,
        ).strip()
        for location in locations
    ]
    states = {
        str(location.get("state_abbr") or location.get("state") or "").strip()
        for location in locations
        if location.get("state_abbr") or location.get("state")
    }
    joined_names = ", ".join(names[:-1]) + f" and {names[-1]}"
    state = next(iter(states)) if len(states) == 1 else ""
    return f"{joined_names} Counties, {state}" if state else f"{joined_names} Counties"


def _target_observation_period(target: dict[str, Any]) -> dict[str, Any] | None:
    dates: list[datetime] = []
    years: list[int] = []
    for row in target.get("records") or []:
        if not isinstance(row, dict):
            continue
        parsed_date = None
        for field in ("observed_at", "date", "event_date"):
            raw_value = str(row.get(field) or "").strip()
            if not raw_value:
                continue
            try:
                parsed_date = datetime.fromisoformat(raw_value.replace("Z", "+00:00"))
            except ValueError:
                try:
                    parsed_date = datetime.fromisoformat(raw_value[:10])
                except ValueError:
                    parsed_date = None
            if parsed_date is not None:
                dates.append(parsed_date)
                years.append(parsed_date.year)
                break
        if parsed_date is not None:
            continue
        for field in (
            "observation_period",
            "observation_period_year",
            "release_year",
            "year",
        ):
            text = str(row.get(field) or "").strip()
            if re.fullmatch(r"(?:19|20)\d{2}", text):
                years.append(int(text))
                break
    if dates:
        start, end = min(dates), max(dates)
        if start.date() == end.date():
            display = start.strftime("%b %d, %Y")
            value: Any = start.date().isoformat()
        else:
            month_precision = all(item.day == 1 for item in dates)
            date_format = "%b %Y" if month_precision else "%b %d, %Y"
            display = f"{start.strftime(date_format)} to {end.strftime(date_format)}"
            value = {
                "start": start.date().isoformat(),
                "end": end.date().isoformat(),
            }
        return {"value": value, "display": display}
    if years:
        start_year, end_year = min(years), max(years)
        if start_year == end_year:
            return {"value": str(start_year), "display": f"Annual record for {start_year}"}
        return {
            "value": {"start_year": start_year, "end_year": end_year},
            "display": f"Annual records from {start_year} to {end_year}",
        }
    return None


def _topic_text(topic: Any) -> str:
    return str(topic or "hazard").replace("_", " ").title()


INFRASTRUCTURE_CATEGORY_TERMS = {
    "hospital": ("hospital", "hospitals"),
    "school": ("school", "schools"),
    "shelter": ("shelter", "shelters"),
    "road": ("road", "roads"),
    "transportation": ("transportation", "transit"),
    "utility": ("utility", "utilities"),
}


def _requested_infrastructure_categories(raw_request: str) -> list[str]:
    lowered = raw_request.lower()
    return [
        category
        for category, terms in INFRASTRUCTURE_CATEGORY_TERMS.items()
        if any(re.search(rf"\b{re.escape(term)}\b", lowered) for term in terms)
    ]


def _available_infrastructure_categories(records: list[dict[str, Any]]) -> list[str]:
    return sorted(
        {
            str(
                row.get("asset_type")
                or row.get("facility_type")
                or row.get("type")
                or ""
            ).strip()
            for row in records
            if str(
                row.get("asset_type")
                or row.get("facility_type")
                or row.get("type")
                or ""
            ).strip()
        }
    )


def _infrastructure_category_is_available(
    requested: str,
    available: list[str],
) -> bool:
    normalized = " ".join(available).lower()
    aliases = {
        "hospital": ("hospital",),
        "school": ("school",),
        "shelter": ("shelter",),
        "road": ("road", "highway"),
        "transportation": ("transport", "transit"),
        "utility": ("utility", "utilities"),
    }
    return any(alias in normalized for alias in aliases[requested])


def _multi_source_summary(retrieval_payload: dict[str, Any]) -> dict[str, Any] | None:
    targets = _targets(retrieval_payload)
    target_ids = [
        target_id
        for target_id in (
            "precipitation_history",
            "flood_history",
            "social_vulnerability_historical",
            "land_cover_distribution",
        )
        if (targets.get(target_id) or {}).get("status") == "ok"
        and (targets.get(target_id) or {}).get("records")
    ]
    if len(target_ids) < 3:
        return None

    values: dict[str, Any] = {}
    display_parts: list[str] = []
    precipitation = (targets.get("precipitation_history") or {}).get("records") or []
    precipitation_values = [
        _number(row.get("precipitation_in")) for row in precipitation
    ]
    precipitation_values = [value for value in precipitation_values if value is not None]
    if precipitation_values:
        total = round(sum(precipitation_values), 2)
        values["precipitation_total_in"] = total
        display_parts.append(f"{total:g} in precipitation")

    flood_rows = (targets.get("flood_history") or {}).get("records") or []
    if flood_rows:
        event_counts = [
            _number(row.get("event_count"))
            for row in flood_rows
        ]
        if event_counts and all(value is not None for value in event_counts):
            event_total = int(sum(value or 0.0 for value in event_counts))
            category_count = len(
                {
                    str(row.get("event_type") or "Unspecified")
                    for row in flood_rows
                }
            )
            values["flood_event_total"] = event_total
            values["flood_event_category_count"] = category_count
            display_parts.append(
                f"{event_total} flood events across {category_count} types"
            )
        else:
            values["flood_event_records"] = len(flood_rows)
            display_parts.append(f"{len(flood_rows)} flood-event records")

    svi_rows = (targets.get("social_vulnerability_historical") or {}).get("records") or []
    ranked_svi = [
        (_number(row.get("percentile")), row)
        for row in svi_rows
        if (
            row.get("indicator")
            or row.get("theme")
            or row.get("category")
        )
        and _number(row.get("percentile")) is not None
    ]
    if ranked_svi:
        percentile, row = max(ranked_svi, key=lambda item: item[0] or 0.0)
        percentile = round(percentile or 0.0, 2)
        svi_label = (
            row.get("indicator")
            or row.get("theme")
            or row.get("category")
        )
        values["highest_svi_dimension"] = {
            "label": svi_label,
            "percentile": percentile,
        }
        display_parts.append(
            f"top SVI: {svi_label} ({percentile:g}%)"
        )

    land_rows = (targets.get("land_cover_distribution") or {}).get("records") or []
    ranked_land = [
        (_number(row.get("percent_area")), row)
        for row in land_rows
        if row.get("category") and _number(row.get("percent_area")) is not None
    ]
    if ranked_land:
        percent_area, row = max(ranked_land, key=lambda item: item[0] or 0.0)
        values["largest_land_cover"] = {
            "category": row.get("category"),
            "percent_area": percent_area,
        }
        display_parts.append(
            f"largest land cover: {row.get('category')} ({percent_area:g}%)"
        )

    if not display_parts:
        return None
    return {
        "target_ids": target_ids,
        "value": values,
        "display": "; ".join(display_parts) + ".",
    }


def resolve_effective_time_context(
    requested: dict[str, Any],
    hero: dict[str, Any],
    retrieval_payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Reconcile requested time language with the retrieved observation precision."""

    target_id = str(hero.get("source_target") or "")
    target = _targets(retrieval_payload).get(target_id) or {}
    record = _first_record(target)
    period_info = _target_observation_period(target)
    source = target.get("source") or {}
    semantic = target.get("semantic_quality") or {}
    freshness = (target.get("summary") or {}).get("freshness") or {}
    freshness_status = (
        record.get("freshness_status")
        or freshness.get("status")
        or ("historical" if record.get("timestamp_precision") == "year" else "unknown")
    )
    current_allowed = bool(
        record.get("current_claim_allowed")
        or semantic.get("current_claim_allowed")
        or freshness.get("current_claim_allowed")
    )
    observed_at = str(record.get("observed_at") or "").strip() or None
    period = (period_info or {}).get("value")
    period_display = (period_info or {}).get("display")
    legacy_annual_row = (
        source.get("table") == "flai.tblrivergauge"
        and source.get("query_role") == "nearest_latest_gauge_status"
        and observed_at is not None
    )
    if legacy_annual_row:
        period = observed_at[:4]
        period_display = f"Annual record for {period}"
        observed_at = None
        freshness_status = "historical"
        current_allowed = False
    requested_current = requested.get("bucket") == "current"

    effective = deepcopy(requested)
    effective.update(
        {
            "requested_bucket": requested.get("bucket"),
            "freshness_status": freshness_status,
            "current_claim_allowed": current_allowed,
            "downgraded": False,
        }
    )
    if requested_current and current_allowed and observed_at:
        effective.update(
            {
                "bucket": "current_observation",
                "label": _format_timestamp(observed_at),
                "date": observed_at,
                "source": "retrieval_freshness_gate",
            }
        )
    elif requested_current and period is not None:
        effective.update(
            {
                "bucket": "historical_fallback",
                "label": f"latest stored record ({period_display or period})",
                "date": None,
                "source": "retrieval_freshness_gate",
                "downgraded": True,
                "downgrade_reason": (
                    "The retrieved source has annual precision and cannot support a current claim."
                ),
            }
        )
    elif requested_current and observed_at:
        effective.update(
            {
                "bucket": "latest_available_observation",
                "label": _format_timestamp(observed_at).replace("Observed", "Latest available"),
                "date": observed_at,
                "source": "retrieval_freshness_gate",
                "downgraded": True,
                "downgrade_reason": "The timestamped observation did not pass the freshness gate.",
            }
        )
    elif requested_current:
        effective.update(
            {
                "bucket": "current_unavailable",
                "label": "current observation unavailable",
                "date": None,
                "source": "retrieval_freshness_gate",
                "downgraded": True,
                "downgrade_reason": "No timestamped observation was retrieved.",
            }
        )

    return effective, {
        "requested_current": requested_current,
        "status": freshness_status,
        "current_claim_allowed": current_allowed,
        "observed_at": observed_at,
        "observation_period": str(period) if period is not None else None,
        "observation_period_value": deepcopy(period),
        "observation_period_display": period_display,
        "target_id": target_id or None,
        "downgraded": bool(effective.get("downgraded")),
        "reason": effective.get("downgrade_reason") or freshness.get("reason"),
    }


def build_fact_packet(
    step1_record: dict[str, Any],
    raw_request: str,
    retrieval_payload: dict[str, Any],
    hero: dict[str, Any],
    requested_time_context: dict[str, Any],
) -> dict[str, Any]:
    """Compile narrative-safe facts and hashes without changing retrieved rows."""

    effective_time, freshness_gate = resolve_effective_time_context(
        requested_time_context,
        hero,
        retrieval_payload,
    )
    facts: list[dict[str, Any]] = []
    locations = _request_locations(step1_record)
    location = _locations_text(locations)
    topic = _topic_text(step1_record.get("topic"))
    facts.append(
        _fact(
            "request.topic",
            kind="topic",
            label="Topic",
            value=step1_record.get("topic"),
            display=topic,
            source_ref="phase3_step1_record",
            claim_tags=["topic"],
        )
    )
    facts.append(
        _fact(
            "request.location",
            kind="location",
            label="Location",
            value=deepcopy(locations if len(locations) > 1 else step1_record.get("location")),
            display=location,
            source_ref="phase3_step1_record",
            claim_tags=["location"],
        )
    )
    facts.append(
        _fact(
            "request.type",
            kind="request_type",
            label="Requested communication",
            value=step1_record.get("request_type"),
            display=str(step1_record.get("request_type") or "information").replace("_", " "),
            source_ref="phase3_step1_record",
            claim_tags=["request_scope"],
        )
    )
    facts.append(
        _fact(
            "request.requested_time",
            kind="requested_time",
            label="Requested time scope",
            value=requested_time_context.get("bucket"),
            display=str(requested_time_context.get("label") or "time unspecified"),
            source_ref="user_requirement",
            claim_tags=["request_scope"],
            narratable=False,
        )
    )
    communication_intent = deepcopy(
        step1_record.get("communication_intent") or {}
    )
    facts.append(
        _fact(
            "request.communication_intent",
            kind="communication_intent",
            label="Requested audience and editorial emphasis",
            value=communication_intent,
            display="Controlled communication intent retained from the user request.",
            source_ref="user_requirement",
            claim_tags=["request_scope"],
            narratable=False,
        )
    )

    if freshness_gate.get("current_claim_allowed") and freshness_gate.get("observed_at"):
        observed_at = str(freshness_gate["observed_at"])
        facts.append(
            _fact(
                "observation.time",
                kind="observation_time",
                label="Observation time",
                value=observed_at,
                display=_format_timestamp(observed_at),
                source_ref=str(freshness_gate.get("target_id") or "retrieval"),
                claim_tags=["observation_time", "freshness", "current_observation"],
            )
        )
    elif freshness_gate.get("observation_period"):
        period = deepcopy(
            freshness_gate.get("observation_period_value")
            or freshness_gate["observation_period"]
        )
        period_display = str(
            freshness_gate.get("observation_period_display")
            or f"Annual record for {freshness_gate['observation_period']}"
        )
        facts.append(
            _fact(
                "observation.period",
                kind="observation_period",
                label="Observation period",
                value=period,
                display=period_display,
                source_ref=str(freshness_gate.get("target_id") or "retrieval"),
                claim_tags=["historical_scope", "freshness"],
            )
        )
    elif freshness_gate.get("observed_at"):
        observed_at = str(freshness_gate["observed_at"])
        facts.append(
            _fact(
                "observation.time",
                kind="observation_time",
                label="Latest available observation time",
                value=observed_at,
                display=_format_timestamp(observed_at).replace("Observed", "Latest available"),
                source_ref=str(freshness_gate.get("target_id") or "retrieval"),
                claim_tags=["observation_time", "freshness", "latest_available"],
            )
        )

    hero_target_id = str(hero.get("source_target") or "")
    hero_target = _targets(retrieval_payload).get(hero_target_id) or {}
    hero_record = _first_record(hero_target)
    if hero.get("status") == "bound" and hero.get("value") is not None:
        label = str(hero.get("label") or "Key value")
        unit = str(hero.get("unit") or "").strip() or None
        value = hero.get("value")
        display = f"{label}: {value}{' ' + unit if unit else ''}"
        hero_tags = ["observation_value"]
        if hero.get("comparison_metric"):
            hero_tags.append("comparison")
        if hero.get("comparison_intent") in {"variability", "change_timing"}:
            hero_tags.append("variability")
        if hero_target_id == "land_cover_distribution":
            hero_tags.append(
                "category_share"
                if hero.get("focus_category")
                else "top_category"
            )
        if unit == "records":
            hero_tags.append("record_count")
        facts.append(
            _fact(
                "hero.value",
                kind="hero_value",
                label=label,
                value=value,
                unit=unit,
                display=display,
                source_ref=hero_target_id or "retrieval",
                claim_tags=hero_tags,
            )
        )
        series_statistics = hero.get("series_statistics") or []
        if len(series_statistics) >= 2:
            intent = str(hero.get("comparison_intent") or "series_comparison")
            comparison_analysis = deepcopy(hero.get("comparison_analysis") or {})
            if intent == "change_timing":
                comparison_value: dict[str, Any] = {
                    "intent": intent,
                    "month_to_month_changes": comparison_analysis.get(
                        "month_to_month_changes"
                    ) or {},
                }
            elif intent == "wetter_periods":
                comparison_value = {"intent": intent}
                comparison_value.update(
                    {
                        key: comparison_analysis.get(key)
                        for key in (
                        "left_series",
                        "right_series",
                        "matched_period_count",
                        "left_higher_period_count",
                        "right_higher_period_count",
                        "tied_period_count",
                        "largest_gap",
                    )
                    }
                )
            else:
                comparison_value = {
                    "intent": intent,
                    "series_statistics": deepcopy(series_statistics),
                }
            comparison_tags = ["comparison", "series_summary", intent]
            if intent in {"variability", "change_timing"}:
                comparison_tags.append("variability")
            comparison_display = str(
                hero.get("comparison_summary_display") or ""
            )
            if intent == "variability":
                comparison_display = "; ".join(
                    (
                        f"{row.get('series')} monthly range: "
                        f"{row.get('minimum')} to {row.get('maximum')} in "
                        f"({row.get('range')} in span)"
                    )
                    for row in series_statistics
                    if isinstance(row, dict) and row.get("series")
                ) + "."
            facts.append(
                _fact(
                    "comparison.series_summary",
                    kind="series_comparison_summary",
                    label="County precipitation comparison",
                    value=comparison_value,
                    unit="in",
                    display=comparison_display,
                    source_ref=hero_target_id,
                    claim_tags=comparison_tags,
                    derived_from=["source.precipitation_history"],
                )
            )

    intent_evidence = retrieval_payload.get("intent_evidence") or {}
    if intent_evidence:
        signed = {
            key: value
            for key, value in intent_evidence.items()
            if key != "evidence_sha256"
        }
        if sha256_json(signed) != intent_evidence.get("evidence_sha256"):
            raise ValueError("Intent-evidence hash mismatch.")
        for item in intent_evidence.get("items") or []:
            if not isinstance(item, dict) or not item.get("fact_id"):
                continue
            facts.append(
                _fact(
                    str(item["fact_id"]),
                    kind=str(item.get("kind") or "derived_intent_evidence"),
                    label=str(item.get("label") or "Requested evidence"),
                    value=deepcopy(item.get("value")),
                    unit=str(item.get("unit") or "").strip() or None,
                    display=str(item.get("display") or ""),
                    source_ref=str(item.get("source_ref") or "retrieval"),
                    claim_tags=[
                        str(tag) for tag in item.get("claim_tags") or []
                    ],
                    derived_from=[
                        str(fact_id)
                        for fact_id in item.get("derived_from") or []
                    ],
                )
            )

    infrastructure_target = _targets(retrieval_payload).get("critical_infrastructure") or {}
    multi_source = _multi_source_summary(retrieval_payload)
    if multi_source:
        facts.append(
            _fact(
                "multi_source.summary",
                kind="multi_source_summary",
                label="Multi-source risk evidence",
                value=deepcopy(multi_source["value"]),
                display=str(multi_source["display"]),
                source_ref="multi_source_retrieval",
                claim_tags=["multi_source_summary", "retrieval_scope"],
                derived_from=[
                    f"source.{target_id}" for target_id in multi_source["target_ids"]
                ],
            )
        )
    requested_categories = _requested_infrastructure_categories(raw_request)
    if infrastructure_target.get("status") == "ok" and requested_categories:
        available_categories = _available_infrastructure_categories(
            infrastructure_target.get("records") or []
        )
        unavailable_categories = [
            category
            for category in requested_categories
            if not _infrastructure_category_is_available(
                category,
                available_categories,
            )
        ]
        if unavailable_categories:
            facts.append(
                _fact(
                    "infrastructure.category_availability",
                    kind="category_availability",
                    label="Requested infrastructure category availability",
                    value={
                        "requested": requested_categories,
                        "available": available_categories,
                        "unavailable": unavailable_categories,
                    },
                    display=(
                        "Requested categories not present in this retrieved snapshot: "
                        + ", ".join(unavailable_categories)
                        + ". Categories present: "
                        + (", ".join(available_categories) or "none")
                        + "."
                    ),
                    source_ref="critical_infrastructure",
                    claim_tags=["category_availability", "retrieval_scope"],
                    derived_from=["source.critical_infrastructure"],
                )
            )

    gauge_name = hero_record.get("gauge_name") or hero_record.get("gauge_id")
    if gauge_name:
        facts.append(
            _fact(
                "gauge.identity",
                kind="gauge_identity",
                label="Gauge",
                value={
                    "gauge_id": hero_record.get("gauge_id"),
                    "gauge_name": hero_record.get("gauge_name"),
                },
                display=str(gauge_name),
                source_ref=hero_target_id,
                claim_tags=["gauge_identity"],
            )
        )

    official_category = hero_record.get("flood_category") or (
        hero_record.get("status")
        if hero_record.get("threshold_provenance") == "noaa_nwps_official"
        else None
    )
    if official_category:
        facts.append(
            _fact(
                "gauge.official_status",
                kind="official_status",
                label="Official observed flood category",
                value=official_category,
                display=str(official_category).replace("_", " "),
                source_ref=hero_target_id,
                claim_tags=["official_status"],
            )
        )

    threshold_fact_ids: list[str] = []
    for threshold in hero_record.get("official_thresholds") or []:
        if not isinstance(threshold, dict):
            continue
        category = str(threshold.get("category") or "").strip().lower()
        value = _number(threshold.get("value"))
        unit = str(threshold.get("unit") or "ft")
        if not category or value is None:
            continue
        fact_id = f"gauge.threshold.{category}"
        threshold_fact_ids.append(fact_id)
        facts.append(
            _fact(
                fact_id,
                kind="official_threshold",
                label=f"Official {category} flood threshold",
                value=value,
                unit=unit,
                display=f"Official {category} flood threshold: {value:g} {unit}",
                source_ref=str(threshold.get("source_url") or hero_target_id),
                claim_tags=["official_threshold"],
            )
        )

    if hero_target_id == "river_gauge_status" and not threshold_fact_ids:
        facts.append(
            _fact(
                "gauge.threshold_availability",
                kind="threshold_availability",
                label="Official threshold availability",
                value=False,
                display=(
                    "No official flood threshold is available in the retrieved source "
                    "for this gauge."
                ),
                source_ref=hero_target_id,
                claim_tags=["threshold_availability"],
                narratable=False,
            )
        )

    stage = _number(hero_record.get("stage_ft"))
    minor = next(
        (
            _number(item.get("value"))
            for item in hero_record.get("official_thresholds") or []
            if isinstance(item, dict) and item.get("category") == "minor"
        ),
        None,
    )
    if stage is not None and minor is not None:
        difference = round(abs(stage - minor), 3)
        relation = "at" if difference < 0.005 else "below" if stage < minor else "above"
        if relation == "at":
            display = f"The stage is at the official minor flood stage of {minor:g} ft."
        else:
            display = (
                f"The stage is {difference:g} ft {relation} the official minor "
                f"flood stage of {minor:g} ft."
            )
        facts.append(
            _fact(
                "gauge.threshold_relation",
                kind="derived_threshold_relation",
                label="Stage relative to official minor flood threshold",
                value={
                    "stage_ft": stage,
                    "minor_flood_stage_ft": minor,
                    "difference_ft": difference,
                    "relation": relation,
                },
                unit="ft",
                display=display,
                source_ref="deterministic_derivation",
                claim_tags=["observation_value", "official_threshold", "threshold_relation"],
                derived_from=["hero.value", "gauge.threshold.minor"],
            )
        )

    source_fact_ids: list[str] = []
    data_target_hashes: dict[str, str] = {}
    for target_id, target in sorted(_targets(retrieval_payload).items()):
        if not isinstance(target, dict) or target.get("status") != "ok":
            continue
        locked_target = {
            "status": target.get("status"),
            "target_id": target.get("target_id") or target_id,
            "records": target.get("records") or [],
            "source": target.get("source") or {},
            "semantic_quality": target.get("semantic_quality") or {},
        }
        data_target_hashes[target_id] = sha256_json(locked_target)
        source = target.get("source") or {}
        fact_id = f"source.{target_id}"
        source_fact_ids.append(fact_id)
        facts.append(
            _fact(
                fact_id,
                kind="source",
                label=f"Source for {target_id}",
                value=deepcopy(source),
                display=_source_label(source),
                source_ref=target_id,
                claim_tags=["source"],
                narratable=False,
            )
        )
        record_count = len(target.get("records") or [])
        facts.append(
            _fact(
                f"records.{target_id}.count",
                kind="record_count",
                label=f"Retrieved {target_id} record count",
                value=record_count,
                unit="records",
                display=f"{record_count} retrieved records",
                source_ref=target_id,
                claim_tags=["record_count"],
                narratable=False,
            )
        )

    allowed_claim_tags = sorted(
        {
            tag
            for fact in facts
            if fact.get("narratable")
            for tag in fact.get("claim_tags") or []
        }
    )
    forbidden_claims = list(INTERPRETIVE_RISK_WORDS)
    if not freshness_gate.get("current_claim_allowed"):
        forbidden_claims.extend(CURRENT_WORDS)
    packet_without_hash = {
        "schema": "clearvis_fact_packet_v1",
        "raw_request_sha256": hashlib.sha256(raw_request.encode("utf-8")).hexdigest(),
        "facts": facts,
        "data_target_hashes": data_target_hashes,
        "communication_intent": communication_intent,
        "intent_evidence_sha256": intent_evidence.get("evidence_sha256"),
        "intent_required_context_fact_ids": list(
            intent_evidence.get("required_context_fact_ids") or []
        ),
        "freshness_gate": freshness_gate,
        "requested_time_context": deepcopy(requested_time_context),
        "effective_time_context": effective_time,
        "allowed_claim_tags": allowed_claim_tags,
        "forbidden_claims": sorted(set(forbidden_claims)),
        "narrative_policy": {
            "raw_records_visible_to_llm": False,
            "only_narratable_facts_visible_to_llm": True,
            "numbers_units_dates_locations_are_immutable": True,
            "official_threshold_claims_require_official_threshold_facts": True,
            "guidance_is_not_authored_by_narrative_llm": True,
            "communication_intent_controls_emphasis_not_facts": True,
            "intent_derived_facts_require_locked_source_records": True,
        },
    }
    return {
        **packet_without_hash,
        "packet_sha256": sha256_json(packet_without_hash),
    }


def validate_fact_packet(packet: dict[str, Any]) -> None:
    expected = str(packet.get("packet_sha256") or "")
    unsigned = {key: value for key, value in packet.items() if key != "packet_sha256"}
    actual = sha256_json(unsigned)
    if not expected or expected != actual:
        raise ValueError("FactPacket hash mismatch.")
    facts = packet.get("facts") or []
    fact_ids = [str(fact.get("fact_id") or "") for fact in facts]
    if not fact_ids or any(not fact_id for fact_id in fact_ids):
        raise ValueError("FactPacket contains a fact without an identifier.")
    if len(fact_ids) != len(set(fact_ids)):
        raise ValueError("FactPacket fact identifiers must be unique.")
