"""RiskScribe Phase 3 Step 2 story-spec target profile.

Step 2 consumes the validated Phase 3 Step 1 record plus retrieved content,
binds a fixed public-risk story role table, audits required warning elements,
and compiles a mixed target profile for downstream LayoutBank matching.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from .phase3_fact_packet import build_fact_packet, sha256_json
    from .phase3_narrative_llm import (
        DEFAULT_NARRATIVE_MODEL,
        baseline_narrative_contract,
        generate_llm_narrative,
    )
    from .phase3_step1_entities import build_phase3_step1
    from .paths import LAYOUTBANK_DATA_DIR, OUTPUTS_DIR, portable_path
    from .step1_pipeline import (
        build_step_one,
        load_env_file,
        refresh_retrieved_shape_and_chart_selection,
    )
except ImportError:
    from phase3_fact_packet import build_fact_packet, sha256_json
    from phase3_narrative_llm import (
        DEFAULT_NARRATIVE_MODEL,
        baseline_narrative_contract,
        generate_llm_narrative,
    )
    from phase3_step1_entities import build_phase3_step1
    from paths import LAYOUTBANK_DATA_DIR, OUTPUTS_DIR, portable_path
    from step1_pipeline import (
        build_step_one,
        load_env_file,
        refresh_retrieved_shape_and_chart_selection,
    )


DEFAULT_OUTPUT_DIR = OUTPUTS_DIR
DEFAULT_LAYOUTBANK_FEATURES = LAYOUTBANK_DATA_DIR / "mineru_layout_document_features_410.csv"


APPROVED_GUIDANCE_TEMPLATES: dict[str, dict[str, Any]] = {
    "TPL-RAIN-01": {
        "topics": ["rainfall"],
        "request_types": ["comparison"],
        "label": "Historical rainfall comparison interpretation set",
        "heading": "About this comparison",
        "guidance_mode": "interpretive",
        "messages": [
            "Monthly observations are aligned by date across the two counties.",
            "Color and the shaded band distinguish the two recorded series.",
            "The selected period is historical and does not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-09": {
        "topics": ["rainfall"],
        "request_types": ["comparison"],
        "label": "Historical layered rainfall comparison interpretation set",
        "heading": "About this comparison",
        "guidance_mode": "interpretive",
        "messages": [
            "Monthly observations are aligned by date across the two counties.",
            "Color identifies each county; overlapping translucent areas compare recorded magnitudes from the same zero baseline.",
            "The selected period is historical and does not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-03": {
        "topics": ["rainfall"],
        "request_types": ["comparison"],
        "label": "Historical seasonal rainfall comparison interpretation set",
        "heading": "About this comparison",
        "guidance_mode": "interpretive",
        "messages": [
            "Seasonal totals aggregate the available monthly observations into Winter, Spring, Summer, and Fall.",
            "Adjacent bars compare the two counties within each season.",
            "Historical seasonal totals do not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-04": {
        "topics": ["rainfall"],
        "request_types": ["comparison"],
        "label": "Historical rainfall rank comparison interpretation set",
        "heading": "About this comparison",
        "guidance_mode": "interpretive",
        "messages": [
            "Rank #1 identifies the retrieved series with the highest recorded precipitation at each recorded period.",
            "Follow the colored lines to compare all retrieved series; rank encodes ordering rather than precipitation magnitude.",
            "The selected period is historical and does not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-05": {
        "topics": ["rainfall"],
        "request_types": ["comparison"],
        "label": "Historical rainfall opposing-distribution interpretation set",
        "heading": "About this comparison",
        "guidance_mode": "interpretive",
        "messages": [
            "Each row is one matched month; opposing bars compare the two retrieved county series.",
            "Bar length encodes recorded precipitation in inches, and visible labels preserve the exact values.",
            "The selected period is historical and does not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-02": {
        "topics": ["rainfall"],
        "request_types": ["history_report", "overview", "risk_brief"],
        "label": "Historical rainfall interpretation set",
        "heading": "About this record",
        "guidance_mode": "interpretive",
        "messages": [
            "Each value is paired with its recorded date and precipitation unit.",
            "The selected period is historical and does not represent a current forecast.",
            "Change is interpreted within observations from the same source.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-10": {
        "topics": ["rainfall"],
        "label": "Public wet- and dry-condition safety guidance set",
        "heading": "Wet and dry weather safety",
        "guidance_mode": "protective",
        "messages": [
            "During flooding, move to higher ground and never walk, swim, or drive through floodwater.",
            "During drought, conserve water and follow local water-use restrictions.",
            "Follow local emergency alerts, evacuation instructions, and fire-safety directions.",
        ],
        "source": "approved_template_library",
        "source_labels": ["FEMA Ready.gov", "NOAA/NWS"],
        "source_urls": [
            "https://www.ready.gov/floods",
            "https://www.weather.gov/wrn/drought-sm",
        ],
        "provenance_class": "C",
    },
    "TPL-RAIN-06": {
        "topics": ["rainfall"],
        "label": "Historical county rainfall totals interpretation set",
        "heading": "About this comparison",
        "guidance_mode": "interpretive",
        "messages": [
            "Each point represents one county's recorded precipitation total for the selected year.",
            "Position on the common axis supports comparison across all listed counties.",
            "The selected period is historical and does not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-07": {
        "topics": ["rainfall"],
        "label": "Historical seasonal rainfall composition interpretation set",
        "heading": "About this composition",
        "guidance_mode": "interpretive",
        "messages": [
            "Winter, Spring, Summer, and Fall partition the retrieved precipitation total.",
            "Each unit or segment encodes a season's share of that total.",
            "The selected period is historical and does not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RAIN-08": {
        "topics": ["rainfall"],
        "label": "Historical county-season rainfall composition interpretation set",
        "heading": "About this composition",
        "guidance_mode": "interpretive",
        "messages": [
            "Each bar represents one county and is divided into seasonal segments.",
            "Segment length encodes that county-season share of the combined retrieved total.",
            "The selected period is historical and does not represent a current forecast.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-MULTI-01": {
        "topics": [
            "rainfall",
            "flooding",
            "land_cover",
            "social_vulnerability",
        ],
        "request_types": ["multi_source"],
        "label": "Multi-source risk evidence interpretation set",
        "heading": "About the evidence",
        "guidance_mode": "interpretive",
        "messages": [
            "Each panel retains its own label, unit, and source period.",
            "Rainfall, flood events, vulnerability, and land cover provide complementary context.",
            "Co-occurrence across these datasets does not establish causation.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-FLD-03": {
        "topics": ["rainfall", "flooding", "inundation"],
        "label": "Turn Around Don't Drown guidance set",
        "messages": [
            "Move to higher ground if flooding begins.",
            "Never drive through floodwater.",
            "Follow local emergency alerts and evacuation instructions.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RIV-01": {
        "topics": ["river_stage"],
        "label": "River gauge caution guidance set",
        "heading": "Recommended actions",
        "guidance_mode": "protective",
        "messages": [
            "Avoid flooded roads and low-water crossings.",
            "Stay away from fast-moving water near riverbanks.",
            "Follow local emergency alerts and evacuation instructions.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-RIV-02": {
        "topics": ["river_stage"],
        "label": "River gauge interpretation guidance set",
        "heading": "About this reading",
        "guidance_mode": "interpretive",
        "messages": [
            "The reported time or period defines the context for later updates.",
            "Change is interpreted against later readings from the same gauge.",
            "Local alerts remain the authority when river conditions or weather change.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-STM-01": {
        "topics": ["storm"],
        "label": "Severe weather protective guidance set",
        "messages": [
            "Move indoors when severe weather approaches.",
            "Keep alerts enabled from local emergency officials.",
            "Avoid travel until conditions improve.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-LC-01": {
        "topics": ["land_cover"],
        "label": "Land cover context guidance set",
        "heading": "Planning context",
        "guidance_mode": "interpretive",
        "messages": [
            "Land-cover shares provide context for local risk planning.",
            "Developed, wetland, forest, and water categories describe different parts of the landscape.",
            "Static land-cover context does not replace current hazard or exposure information.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-LC-02": {
        "topics": ["land_cover"],
        "label": "Focused land cover share guidance set",
        "heading": "Planning context",
        "guidance_mode": "interpretive",
        "messages": [
            "The highlighted category is shown as a share of the selected land-cover total.",
            "The remaining arc groups all other available land-cover categories.",
            "Static land-cover context does not replace current hazard or exposure information.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-SVI-01": {
        "topics": ["social_vulnerability"],
        "label": "Social vulnerability interpretation guidance set",
        "heading": "Interpretation note",
        "guidance_mode": "interpretive",
        "messages": [
            "SVI percentiles provide comparative context, not predictions of individual outcomes.",
            "Theme and indicator values describe complementary dimensions of vulnerability.",
            "The historical release does not replace current local information.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
    "TPL-SVI-02": {
        "topics": ["social_vulnerability"],
        "label": "CDC/ATSDR SVI emergency-planning use set",
        "heading": "Planning uses",
        "guidance_mode": "planning",
        "messages": [
            "Use SVI to identify communities that may need added support before, during, and after emergencies.",
            "Use household and transportation indicators when planning evacuation support.",
            "Use socioeconomic indicators when estimating outreach, shelter, and supply needs.",
        ],
        "source": "approved_template_library",
        "source_labels": ["CDC/ATSDR SVI"],
        "source_urls": [
            "https://www.atsdr.cdc.gov/place-health/php/svi/index.html",
        ],
        "provenance_class": "C",
    },
    "TPL-INF-01": {
        "topics": ["critical_infrastructure"],
        "label": "Critical infrastructure inventory interpretation guidance set",
        "heading": "Inventory context",
        "guidance_mode": "interpretive",
        "messages": [
            "The map identifies retrieved asset locations and categories.",
            "Facility status and operating details require confirmation from responsible agencies.",
            "Asset locations do not replace current hazard and access information.",
        ],
        "source": "approved_template_library",
        "provenance_class": "C",
    },
}


VISUAL_BLOCK_TYPES = {
    "chart",
    "map",
    "secondary_chart",
    "mini_chart",
    "annotation",
    "threshold_scale",
}
TEXT_BLOCK_TYPES = {"headline", "action_text", "checklist"}
CHART_BLOCK_TYPES = {"chart", "secondary_chart", "mini_chart"}
LAYOUTBANK_VISUAL_COUNT_FIELDS = ["count_image", "count_chart", "count_table"]
LAYOUTBANK_TEXT_COUNT_FIELDS = [
    "count_text",
    "count_paragraph_title",
    "count_doc_title",
    "count_figure_title",
    "count_aside_text",
    "count_vision_footnote",
]


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        number = float(value)
        if math.isnan(number) or math.isinf(number):
            return None
        return number
    except (TypeError, ValueError):
        return None


def z_score(value: float, mean: float, std: float) -> float:
    if std == 0:
        return 0.0
    return (value - mean) / std


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def step1_record_from_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], str]:
    record = payload.get("record") or {}
    raw_request = payload.get("raw_request") or payload.get("user_requirement")
    if not raw_request:
        raise ValueError("Step 1 payload must include raw_request")
    if not all(record.get(key) for key in ["topic", "location", "request_type"]):
        raise ValueError("Step 1 payload must include validated topic, location, and request_type")
    return record, raw_request


def extract_time_context(
    raw_request: str,
    *,
    today: date | None = None,
    topic: str | None = None,
) -> dict[str, Any]:
    today = today or datetime.now().date()
    text = re.sub(r"[-\u2010-\u2015]", " ", raw_request.lower())
    years = [int(value) for value in re.findall(r"\b(?:19|20)\d{2}\b", text)]
    if years:
        start_year = min(years)
        end_year = max(years)
        label = str(start_year) if start_year == end_year else f"{start_year}-{end_year}"
        return {
            "status": "present",
            "bucket": "historical",
            "label": f"historical record ({label})",
            "date": None,
            "years": sorted(set(years)),
            "source": "explicit_year",
        }
    if "tomorrow" in text:
        target = today + timedelta(days=1)
        return {
            "status": "present",
            "bucket": "forecast",
            "label": f"tomorrow ({target.isoformat()})",
            "date": target.isoformat(),
            "source": "keyword",
        }
    if "today" in text or "current" in text or "now" in text or "latest" in text:
        return {
            "status": "present",
            "bucket": "current",
            "label": f"today ({today.isoformat()})",
            "date": today.isoformat(),
            "source": "keyword",
        }
    if any(
        phrase in text
        for phrase in ("last year", "past 12 months", "past year", "last 12 months")
    ):
        return {
            "status": "present",
            "bucket": "recent",
            "label": "latest 12 available months",
            "date": None,
            "window_months": 12,
            "source": "keyword",
        }
    if "recent" in text:
        return {
            "status": "present",
            "bucket": "recent",
            "label": "recent period",
            "date": None,
            "source": "keyword",
        }
    if (
        "historical" in text
        or "history" in text
        or "past" in text
        or "over time" in text
        or "recorded" in text
        or "observed" in text
        or "stored" in text
        or "seasonal" in text
        or "timeline" in text
        or "time series" in text
        or "rose and fell" in text
        or "documented" in text
        or "release" in text
    ):
        return {
            "status": "present",
            "bucket": "historical",
            "label": "historical period",
            "date": None,
            "source": "keyword",
        }
    if (
        "land cover" in text
        or "land use" in text
        or topic == "land_cover"
    ):
        return {
            "status": "present",
            "bucket": "static_baseline",
            "label": "available land-cover baseline",
            "date": None,
            "source": "keyword",
        }
    if (
        "social vulnerability" in text
        or re.search(r"\bsvi\b", text)
        or topic == "social_vulnerability"
    ):
        return {
            "status": "present",
            "bucket": "historical_release",
            "label": "available historical SVI release",
            "date": None,
            "source": "topic_scope",
        }
    if (
        "critical infrastructure" in text
        or "critical assets" in text
        or "infrastructure assets" in text
        or "facility inventory" in text
        or topic == "critical_infrastructure"
    ):
        return {
            "status": "present",
            "bucket": "static_baseline",
            "label": "available infrastructure inventory",
            "date": None,
            "source": "topic_scope",
        }
    if "retrieved" in text or "available" in text:
        return {
            "status": "present",
            "bucket": "available_record",
            "label": "available retrieved record",
            "date": None,
            "source": "request_scope",
        }
    return {
        "status": "missing",
        "bucket": "unspecified",
        "label": None,
        "date": None,
        "source": None,
    }


def run_existing_retrieval(
    raw_request: str,
    *,
    retrieve_data: bool,
    retrieval_limit: int,
) -> dict[str, Any]:
    return build_step_one(
        raw_request,
        use_llm=False,
        retrieve_data=retrieve_data,
        retrieval_limit=retrieval_limit,
        allow_llm_fallback=True,
    )


def prepare_phase2_retrieval(
    *,
    raw_request: str,
    step1_payload: dict[str, Any],
    retrieve_data: bool = True,
    retrieval_limit: int = 50,
    retrieval_override: dict[str, Any] | None = None,
    chart_subtype_choice: str | None = None,
) -> dict[str, Any]:
    """Prepare the exact retrieval payload consumed by Phase 3 Step 2.

    This function makes Phase 2 independently executable without changing the
    retrieval, time-scope, 10-field classification, or subtype-selection
    algorithms previously embedded in ``build_phase3_step2``.
    """

    step1_record, request_from_step1 = step1_record_from_payload(step1_payload)
    effective_request = raw_request or request_from_step1
    requested_time_context = extract_time_context(
        effective_request,
        topic=step1_record.get("topic"),
    )
    source_retrieval_payload = (
        deepcopy(retrieval_override)
        if retrieval_override is not None
        else run_existing_retrieval(
            effective_request,
            retrieve_data=retrieve_data,
            retrieval_limit=retrieval_limit,
        )
    )
    retrieval_payload = apply_requested_time_scope(
        source_retrieval_payload,
        requested_time_context,
    )
    retrieval_payload = apply_requested_content_scope(
        retrieval_payload,
        step1_record,
    )
    intent_evidence = build_intent_evidence(
        source_retrieval_payload,
        retrieval_payload,
        step1_record,
        requested_time_context,
    )
    if intent_evidence:
        retrieval_payload["intent_evidence"] = intent_evidence
    retrieval_payload = refresh_retrieved_shape_and_chart_selection(
        retrieval_payload
    )
    retrieval_payload = apply_chart_subtype_choice(
        retrieval_payload,
        chart_subtype_choice,
    )
    return {
        "raw_request": effective_request,
        "retrieve_data": retrieve_data,
        "retrieval_limit": retrieval_limit,
        "chart_subtype_choice": chart_subtype_choice,
        "requested_time_context": requested_time_context,
        "source_retrieval_payload": source_retrieval_payload,
        "retrieval_payload": retrieval_payload,
        "override_used": retrieval_override is not None,
    }


def retrieval_targets(payload: dict[str, Any]) -> dict[str, Any]:
    return (payload.get("data_retrieval") or {}).get("targets") or {}


def _record_calendar_key(row: dict[str, Any]) -> tuple[int, int, int] | None:
    for field in ("observed_at", "date", "event_date"):
        raw_value = str(row.get(field) or "").strip()
        if not raw_value:
            continue
        try:
            parsed = datetime.fromisoformat(raw_value.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = datetime.fromisoformat(raw_value[:10])
            except ValueError:
                continue
        return parsed.year, parsed.month, parsed.day
    for field in (
        "year",
        "release_year",
        "observation_period_year",
        "observation_period",
    ):
        raw_value = str(row.get(field) or "").strip()
        if re.fullmatch(r"(?:19|20)\d{2}", raw_value):
            return int(raw_value), 1, 1
    return None


def _calendar_key_text(key: tuple[int, int, int] | None) -> str | None:
    if key is None:
        return None
    year, month, day = key
    return date(year, month, day).isoformat()


def apply_requested_time_scope(
    retrieval_payload: dict[str, Any],
    requested_time_context: dict[str, Any],
) -> dict[str, Any]:
    """Select requested rows without altering any retained source record."""

    scoped = deepcopy(retrieval_payload)
    original_sha256 = sha256_json(retrieval_payload)
    years = sorted(
        {
            int(value)
            for value in requested_time_context.get("years") or []
            if str(value).isdigit()
        }
    )
    window_months = int(requested_time_context.get("window_months") or 0)
    policy = (
        "explicit_year_range"
        if years
        else "latest_available_months"
        if window_months > 0
        else "no_row_filter"
    )
    target_audits: dict[str, dict[str, Any]] = {}
    for target_id, target in retrieval_targets(scoped).items():
        if not isinstance(target, dict):
            continue
        records = target.get("records") or []
        if not isinstance(records, list) or not records:
            continue
        keyed_records = [
            (row, _record_calendar_key(row))
            for row in records
            if isinstance(row, dict)
        ]
        available_keys = [key for _row, key in keyed_records if key is not None]
        selected_records = list(records)
        applied = False
        reason = "The request does not define a deterministic row-level time window."

        if years and available_keys:
            start_year, end_year = min(years), max(years)
            selected_records = [
                row
                for row, key in keyed_records
                if key is not None and start_year <= key[0] <= end_year
            ]
            applied = True
            reason = f"Selected records from {start_year} through {end_year}."
        elif window_months > 0 and available_keys:
            available_months = sorted({(key[0], key[1]) for key in available_keys})
            selected_months = set(available_months[-window_months:])
            selected_records = [
                row
                for row, key in keyed_records
                if key is not None and (key[0], key[1]) in selected_months
            ]
            applied = True
            reason = (
                f"Selected the latest {min(window_months, len(available_months))} "
                "available calendar months in the retrieved snapshot."
            )

        selected_keys = [
            key
            for row, key in keyed_records
            if key is not None and row in selected_records
        ]
        target_audit = {
            "policy": policy,
            "applied": applied,
            "reason": reason,
            "original_record_count": len(records),
            "selected_record_count": len(selected_records),
            "original_period": {
                "start": _calendar_key_text(min(available_keys)) if available_keys else None,
                "end": _calendar_key_text(max(available_keys)) if available_keys else None,
            },
            "selected_period": {
                "start": _calendar_key_text(min(selected_keys)) if selected_keys else None,
                "end": _calendar_key_text(max(selected_keys)) if selected_keys else None,
            },
            "retained_records_are_unmodified": True,
        }
        target["records"] = selected_records
        target["selection_scope"] = target_audit
        summary = target.setdefault("summary", {})
        if isinstance(summary, dict):
            summary["record_count"] = len(selected_records)
        if applied and records and not selected_records:
            target["status"] = "unavailable"
            if isinstance(summary, dict):
                summary["unavailable_reason"] = (
                    "No retrieved records match the requested time scope."
                )
        target_audits[str(target_id)] = target_audit

    scoped["selection_scope"] = {
        "method": "deterministic_requested_time_selection_v1",
        "policy": policy,
        "requested_time_context": deepcopy(requested_time_context),
        "source_payload_sha256": original_sha256,
        "records_are_filtered_not_rewritten": True,
        "targets": target_audits,
    }
    return scoped


def _normalized_theme(value: Any) -> str:
    text = str(value or "").casefold().replace("&", " and ")
    return re.sub(r"\s+", " ", text).strip()


def _intent_values(record: dict[str, Any], field: str) -> list[str]:
    intent = record.get("communication_intent") or {}
    values = intent.get(field) if isinstance(intent, dict) else []
    return [str(value) for value in values or [] if str(value).strip()]


def apply_requested_content_scope(
    retrieval_payload: dict[str, Any],
    step1_record: dict[str, Any],
) -> dict[str, Any]:
    """Filter records only when the request names a supported content scope."""

    requested_themes = _intent_values(step1_record, "svi_themes")
    if not requested_themes:
        return retrieval_payload

    scoped = deepcopy(retrieval_payload)
    target = retrieval_targets(scoped).get("social_vulnerability_historical")
    if not isinstance(target, dict):
        return scoped
    records = [row for row in target.get("records") or [] if isinstance(row, dict)]
    requested_keys = {_normalized_theme(theme) for theme in requested_themes}
    selected = [
        row
        for row in records
        if _normalized_theme(row.get("theme") or row.get("category"))
        in requested_keys
    ]
    audit = {
        "method": "explicit_svi_theme_filter_v1",
        "requested_themes": requested_themes,
        "original_record_count": len(records),
        "selected_record_count": len(selected),
        "retained_records_are_unmodified": True,
    }
    target["records"] = selected
    target["content_scope"] = deepcopy(audit)
    summary = target.setdefault("summary", {})
    if isinstance(summary, dict):
        summary["record_count"] = len(selected)
    if records and not selected:
        target["status"] = "unavailable"
        if isinstance(summary, dict):
            summary["unavailable_reason"] = (
                "No retrieved SVI records match the explicitly requested themes."
            )
    scoped["content_scope"] = audit
    return scoped


def _requested_location_keys(step1_record: dict[str, Any]) -> set[str]:
    locations = [
        step1_record.get("location"),
        *(step1_record.get("additional_locations") or []),
    ]
    return {
        str(location.get("name") or "").casefold()
        for location in locations
        if isinstance(location, dict) and location.get("name")
    }


def _rows_for_requested_locations(
    rows: list[dict[str, Any]],
    step1_record: dict[str, Any],
) -> list[dict[str, Any]]:
    requested = _requested_location_keys(step1_record)
    if not requested:
        return rows
    selected = [
        row
        for row in rows
        if str(row.get("county") or row.get("series") or "").casefold()
        in requested
    ]
    return selected or rows


def _least_squares_slope(points: list[tuple[int, float]]) -> float | None:
    if len(points) < 2:
        return None
    mean_x = statistics.fmean(year for year, _value in points)
    mean_y = statistics.fmean(value for _year, value in points)
    denominator = sum((year - mean_x) ** 2 for year, _value in points)
    if denominator <= 0:
        return None
    return sum(
        (year - mean_x) * (value - mean_y)
        for year, value in points
    ) / denominator


def _rainfall_intent_evidence(
    source_payload: dict[str, Any],
    scoped_payload: dict[str, Any],
    step1_record: dict[str, Any],
    requested_time_context: dict[str, Any],
) -> list[dict[str, Any]]:
    focus = set(_intent_values(step1_record, "analytical_focus"))
    if not focus.intersection({"multi_year_trend", "wet_dry_extremes"}):
        return []

    source_target = retrieval_targets(source_payload).get("precipitation_history") or {}
    scoped_target = retrieval_targets(scoped_payload).get("precipitation_history") or {}
    source_rows = _rows_for_requested_locations(
        [row for row in source_target.get("records") or [] if isinstance(row, dict)],
        step1_record,
    )
    scoped_rows = _rows_for_requested_locations(
        [row for row in scoped_target.get("records") or [] if isinstance(row, dict)],
        step1_record,
    )
    series = {
        str(row.get("series") or row.get("county") or "").casefold()
        for row in source_rows
        if str(row.get("series") or row.get("county") or "").strip()
    }
    if not source_rows or len(series) > 1:
        return []

    requested_years = [
        int(year)
        for year in requested_time_context.get("years") or []
        if str(year).isdigit()
    ]
    scoped_years = sorted(
        {
            key[0]
            for row in scoped_rows
            if (key := _record_calendar_key(row)) is not None
        }
    )
    target_year = requested_years[0] if len(requested_years) == 1 else None
    if target_year is None and len(scoped_years) == 1:
        target_year = scoped_years[0]

    monthly_totals: dict[tuple[int, int], float] = {}
    for row in source_rows:
        key = _record_calendar_key(row)
        value = safe_float(row.get("precipitation_in"))
        if key is None or value is None:
            continue
        year, month, _day = key
        monthly_totals[(year, month)] = monthly_totals.get((year, month), 0.0) + value

    months_by_year: dict[int, set[int]] = {}
    for year, month in monthly_totals:
        months_by_year.setdefault(year, set()).add(month)
    complete_years = {
        year for year, months in months_by_year.items() if len(months) == 12
    }
    annual_totals = {
        year: sum(
            value
            for (record_year, _month), value in monthly_totals.items()
            if record_year == year
        )
        for year in complete_years
    }

    items: list[dict[str, Any]] = []
    if "multi_year_trend" in focus and len(annual_totals) >= 2:
        points = sorted(annual_totals.items())
        slope = _least_squares_slope(points)
        if slope is not None:
            rounded_totals = [
                {"year": year, "total_in": round(total, 2)}
                for year, total in points
            ]
            direction = "upward" if slope > 0 else "downward" if slope < 0 else "flat"
            article = "an" if direction == "upward" else "a"
            minimum = min(total for _year, total in points)
            maximum = max(total for _year, total in points)
            display = (
                f"Annual rainfall totals from {points[0][0]} to {points[-1][0]} had "
                f"{article} {direction} least-squares slope of {abs(slope):.2f} in/year "
                f"(range {minimum:.2f}-{maximum:.2f} in)."
            )
            items.append(
                {
                    "fact_id": "rainfall.multi_year_trend",
                    "kind": "derived_multi_year_trend",
                    "label": "Multi-year annual rainfall trend",
                    "value": {
                        "annual_totals": rounded_totals,
                        "least_squares_slope_in_per_year": round(slope, 2),
                        "direction": direction,
                    },
                    "unit": "in/year",
                    "display": display,
                    "source_ref": "precipitation_history",
                    "claim_tags": [
                        "historical_comparison",
                        "multi_year_trend",
                        "trend",
                    ],
                    "derived_from": ["source.precipitation_history"],
                }
            )

    if "wet_dry_extremes" in focus and target_year is not None:
        departures: list[dict[str, Any]] = []
        baseline_years = sorted(year for year in annual_totals if year != target_year)
        for month in range(1, 13):
            target_value = monthly_totals.get((target_year, month))
            baseline_values = [
                monthly_totals[(year, month)]
                for year in baseline_years
                if (year, month) in monthly_totals
            ]
            if target_value is None or not baseline_values:
                continue
            baseline_mean = statistics.fmean(baseline_values)
            departures.append(
                {
                    "month": month,
                    "month_name": datetime(2000, month, 1).strftime("%B"),
                    "target_total_in": round(target_value, 2),
                    "comparison_mean_in": round(baseline_mean, 2),
                    "departure_in": round(target_value - baseline_mean, 2),
                }
            )
        if departures:
            high = max(departures, key=lambda item: item["departure_in"])
            low = min(departures, key=lambda item: item["departure_in"])
            high_value = {
                **high,
                "absolute_departure_in": round(abs(high["departure_in"]), 2),
            }
            low_value = {
                **low,
                "absolute_departure_in": round(abs(low["departure_in"]), 2),
            }
            display = (
                f"Largest {target_year} same-month departures from the other "
                f"available years: {high['month_name']} {high['departure_in']:+.2f} in; "
                f"{low['month_name']} {low['departure_in']:+.2f} in."
            )
            items.append(
                {
                    "fact_id": "rainfall.wet_dry_departures",
                    "kind": "derived_same_month_departures",
                    "label": "Largest wet and dry monthly departures",
                    "value": {
                        "target_year": target_year,
                        "comparison_years": baseline_years,
                        "largest_positive_departure": high_value,
                        "largest_negative_departure": low_value,
                        "classification": "descriptive_departure_not_official_anomaly",
                    },
                    "unit": "in",
                    "display": display,
                    "source_ref": "precipitation_history",
                    "claim_tags": [
                        "historical_comparison",
                        "wet_dry_departure",
                    ],
                    "derived_from": ["source.precipitation_history"],
                }
            )
    return items


def _percentile_percent(value: Any) -> float | None:
    numeric = safe_float(value)
    if numeric is None:
        return None
    return round(numeric * 100.0 if 0.0 <= numeric <= 1.0 else numeric, 2)


def _svi_intent_evidence(
    scoped_payload: dict[str, Any],
    step1_record: dict[str, Any],
) -> list[dict[str, Any]]:
    requested_themes = _intent_values(step1_record, "svi_themes")
    if not requested_themes:
        return []
    target = retrieval_targets(scoped_payload).get("social_vulnerability_historical") or {}
    rows = [row for row in target.get("records") or [] if isinstance(row, dict)]
    theme_summaries: list[dict[str, Any]] = []
    indicator_highlights: list[dict[str, Any]] = []
    for requested_theme in requested_themes:
        theme_rows = [
            row
            for row in rows
            if _normalized_theme(row.get("theme") or row.get("category"))
            == _normalized_theme(requested_theme)
        ]
        theme_row = next(
            (row for row in theme_rows if not str(row.get("indicator") or "").strip()),
            None,
        )
        theme_percentile = _percentile_percent((theme_row or {}).get("percentile"))
        if theme_percentile is not None:
            theme_summaries.append(
                {"theme": requested_theme, "percentile": theme_percentile}
            )
        ranked_indicators = [
            (_percentile_percent(row.get("percentile")), row)
            for row in theme_rows
            if str(row.get("indicator") or "").strip()
        ]
        ranked_indicators = [
            (value, row)
            for value, row in ranked_indicators
            if value is not None
        ]
        if ranked_indicators:
            value, row = max(ranked_indicators, key=lambda item: item[0])
            indicator_highlights.append(
                {
                    "theme": requested_theme,
                    "indicator": str(row.get("indicator")),
                    "percentile": value,
                }
            )

    items: list[dict[str, Any]] = []
    if theme_summaries:
        display = "Requested theme percentiles: " + "; ".join(
            f"{item['theme']} {item['percentile']:.2f}%"
            for item in theme_summaries
        ) + "."
        items.append(
            {
                "fact_id": "svi.requested_theme_percentiles",
                "kind": "requested_svi_theme_summary",
                "label": "Requested SVI theme percentiles",
                "value": theme_summaries,
                "unit": "%",
                "display": display,
                "source_ref": "social_vulnerability_historical",
                "claim_tags": ["svi_theme_percentile", "requested_scope"],
                "derived_from": ["source.social_vulnerability_historical"],
            }
        )
    if indicator_highlights:
        display = "Highest indicator percentile in each requested theme: " + "; ".join(
            f"{item['indicator']} {item['percentile']:.2f}%"
            for item in indicator_highlights
        ) + "."
        items.append(
            {
                "fact_id": "svi.requested_theme_highlights",
                "kind": "requested_svi_indicator_highlights",
                "label": "Highest indicator in each requested SVI theme",
                "value": indicator_highlights,
                "unit": "%",
                "display": display,
                "source_ref": "social_vulnerability_historical",
                "claim_tags": ["indicator_percentile", "requested_scope"],
                "derived_from": ["source.social_vulnerability_historical"],
            }
        )
    return items


def build_intent_evidence(
    source_payload: dict[str, Any],
    scoped_payload: dict[str, Any],
    step1_record: dict[str, Any],
    requested_time_context: dict[str, Any],
) -> dict[str, Any] | None:
    """Derive narratable Class A facts required by explicit user intent."""

    items = [
        *_rainfall_intent_evidence(
            source_payload,
            scoped_payload,
            step1_record,
            requested_time_context,
        ),
        *_svi_intent_evidence(scoped_payload, step1_record),
    ]
    if not items:
        return None
    source_hashes = {
        target_id: sha256_json((target or {}).get("records") or [])
        for target_id, target in retrieval_targets(source_payload).items()
        if isinstance(target, dict) and target.get("status") == "ok"
    }
    unsigned = {
        "schema": "riskscribe_intent_evidence_v1",
        "items": items,
        "required_context_fact_ids": [item["fact_id"] for item in items[:2]],
        "source_record_hashes": source_hashes,
        "policy": {
            "raw_values_rewritten": False,
            "derivations_are_deterministic": True,
            "communication_intent_is_not_factual_evidence": True,
        },
    }
    return {**unsigned, "evidence_sha256": sha256_json(unsigned)}


def ok_target_items(payload: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [
        (target_id, target_payload)
        for target_id, target_payload in retrieval_targets(payload).items()
        if target_payload.get("status") == "ok"
    ]


def table_sources(payload: dict[str, Any]) -> list[str]:
    sources: list[str] = []
    for _target_id, target_payload in ok_target_items(payload):
        source = target_payload.get("source") or {}
        table = str(source.get("table") or "").strip()
        agency = str(source.get("agency") or "").strip()
        system = str(source.get("system") or "").strip()
        label = table or " ".join(item for item in (agency, system) if item)
        if label and label not in sources:
            sources.append(label)
    return sources


def public_retrieval_sources(payload: dict[str, Any]) -> list[str]:
    """Return user-facing source labels without exposing storage identifiers."""

    sources: list[str] = []
    for _target_id, target_payload in ok_target_items(payload):
        source = target_payload.get("source") or {}
        explicit_label = str(
            source.get("display_name")
            or source.get("dataset_name")
            or source.get("dataset")
            or ""
        ).strip()
        agency = str(source.get("agency") or "").strip()
        system = str(source.get("system") or "").strip()
        label = explicit_label or " ".join(
            item for item in (agency, system) if item
        )
        if label and label.casefold() not in {
            item.casefold() for item in sources
        }:
            sources.append(label)
    return sources


def first_record(target_payload: dict[str, Any]) -> dict[str, Any] | None:
    records = target_payload.get("records") or []
    return records[0] if records else None


def precipitation_total(records: list[dict[str, Any]], field: str) -> float | None:
    values = [safe_float(row.get(field)) for row in records]
    clean = [value for value in values if value is not None]
    if not clean:
        return None
    return sum(clean)


def precipitation_series_statistics(
    records: list[dict[str, Any]],
    record: dict[str, Any],
) -> list[dict[str, Any]]:
    grouped: dict[str, list[float]] = {}
    for row in records:
        series = str(row.get("series") or row.get("county") or "").strip()
        value = safe_float(row.get("precipitation_in"))
        if not series or value is None:
            continue
        grouped.setdefault(series, []).append(value)
    requested_order = [
        str(location.get("name") or "").strip()
        for location in [record.get("location"), *(record.get("additional_locations") or [])]
        if isinstance(location, dict) and location.get("name")
    ]
    ordered_names = [name for name in requested_order if name in grouped]
    ordered_names.extend(name for name in grouped if name not in ordered_names)
    return [
        {
            "series": name,
            "record_count": len(grouped[name]),
            "total": round(sum(grouped[name]), 2),
            "minimum": round(min(grouped[name]), 2),
            "maximum": round(max(grouped[name]), 2),
            "range": round(max(grouped[name]) - min(grouped[name]), 2),
        }
        for name in ordered_names
    ]


def precipitation_comparison_analysis(
    records: list[dict[str, Any]],
    series_statistics: list[dict[str, Any]],
) -> dict[str, Any]:
    if len(series_statistics) < 2:
        return {}
    left_name = str(series_statistics[0]["series"])
    right_name = str(series_statistics[1]["series"])
    values_by_series: dict[str, dict[str, float]] = {
        left_name: {},
        right_name: {},
    }
    for row in records:
        series = str(row.get("series") or row.get("county") or "").strip()
        observed_date = str(
            row.get("date")
            or row.get("observed_at")
            or row.get("category")
            or ""
        ).strip()
        value = safe_float(row.get("precipitation_in"))
        if series in values_by_series and observed_date and value is not None:
            values_by_series[series][observed_date] = value
    matched_dates = sorted(
        set(values_by_series[left_name]).intersection(values_by_series[right_name])
    )
    gaps = [
        (
            observed_date,
            values_by_series[left_name][observed_date]
            - values_by_series[right_name][observed_date],
        )
        for observed_date in matched_dates
    ]
    left_higher = sum(1 for _date, gap in gaps if gap > 1e-9)
    right_higher = sum(1 for _date, gap in gaps if gap < -1e-9)
    tied = len(gaps) - left_higher - right_higher
    largest_gap = max(gaps, key=lambda item: abs(item[1])) if gaps else None

    changes: dict[str, dict[str, Any]] = {}
    for series_name in (left_name, right_name):
        observations = sorted(values_by_series[series_name].items())
        deltas = [
            {
                "from_date": previous[0],
                "to_date": current[0],
                "change": round(current[1] - previous[1], 2),
            }
            for previous, current in zip(observations, observations[1:])
        ]
        largest_rise = max(deltas, key=lambda item: item["change"], default=None)
        largest_fall = min(deltas, key=lambda item: item["change"], default=None)
        changes[series_name] = {
            "largest_rise": largest_rise if largest_rise and largest_rise["change"] > 0 else None,
            "largest_fall": largest_fall if largest_fall and largest_fall["change"] < 0 else None,
        }

    return {
        "left_series": left_name,
        "right_series": right_name,
        "matched_period_count": len(matched_dates),
        "left_higher_period_count": left_higher,
        "right_higher_period_count": right_higher,
        "tied_period_count": tied,
        "largest_gap": (
            {
                "date": largest_gap[0],
                "difference_in": round(abs(largest_gap[1]), 2),
                "higher_series": left_name if largest_gap[1] > 0 else right_name,
            }
            if largest_gap
            else None
        ),
        "month_to_month_changes": changes,
    }


def precipitation_comparison_intent(raw_request: str) -> str:
    if re.search(r"\b(wetter|higher\s+(?:rainfall|precipitation|totals?)?\s*than)\b", raw_request, re.IGNORECASE):
        return "wetter_periods"
    if re.search(r"\b(rose|rise|rises|fell|fall|falls)\b", raw_request, re.IGNORECASE):
        return "change_timing"
    if re.search(
        r"\b(variation|variability|vary|varied|patterns?\s+differ)\b",
        raw_request,
        re.IGNORECASE,
    ):
        return "variability"
    return "series_comparison"


def precipitation_comparison_display(
    intent: str,
    series_statistics: list[dict[str, Any]],
    analysis: dict[str, Any],
    *,
    period_label: str = "monthly",
) -> str:
    left, right = series_statistics[:2]
    if intent == "wetter_periods":
        largest = analysis.get("largest_gap") or {}
        largest_text = (
            f" Largest gap: {largest.get('difference_in'):g} in on {largest.get('date')}, "
            f"with {largest.get('higher_series')} higher."
            if largest
            else ""
        )
        return (
            f"{left['series']} was wetter in {analysis.get('left_higher_period_count', 0)} "
            f"of {analysis.get('matched_period_count', 0)} matched months; "
            f"{right['series']} in {analysis.get('right_higher_period_count', 0)}; "
            f"ties {analysis.get('tied_period_count', 0)}.{largest_text}"
        )
    if intent == "change_timing":
        summaries: list[str] = []
        for item in (left, right):
            changes = (analysis.get("month_to_month_changes") or {}).get(item["series"]) or {}
            rise = changes.get("largest_rise") or {}
            fall = changes.get("largest_fall") or {}
            summaries.append(
                f"{item['series']}: largest rise {rise.get('change', 0):g} in ending "
                f"{rise.get('to_date', 'unavailable')}; largest fall "
                f"{abs(fall.get('change', 0)):g} in ending {fall.get('to_date', 'unavailable')}"
            )
        return "; ".join(summaries) + "."
    return (
        "{series}: {total:g} in total; {period_label} range {minimum:g} to "
        "{maximum:g} in; {other_series}: {other_total:g} in total; "
        "{period_label} range {other_minimum:g} to {other_maximum:g} in."
    ).format(
        **left,
        period_label=period_label,
        other_series=right["series"],
        other_total=right["total"],
        other_minimum=right["minimum"],
        other_maximum=right["maximum"],
    )


def requested_land_cover_focus(
    raw_request: str,
    records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    request = str(raw_request or "").casefold().replace("\u2019", "'")
    for row in records:
        category = str(row.get("category") or "").strip()
        if not category:
            continue
        name = re.escape(category.casefold())
        patterns = (
            rf"\b{name}'s\s+share\b",
            rf"\b{name}\s+share\b",
            rf"\bshare\s+of\s+(?:the\s+)?{name}\b",
        )
        if any(re.search(pattern, request) for pattern in patterns):
            return row
    return None


def select_hero_value(
    record: dict[str, Any],
    retrieval_payload: dict[str, Any],
    raw_request: str = "",
) -> dict[str, Any]:
    targets = retrieval_targets(retrieval_payload)
    topic = record.get("topic")
    target_order = [
        "precipitation_prediction",
        "river_gauge_status",
        "precipitation_history",
        "flood_history",
        "river_gauge_history",
        "land_cover_distribution",
        "social_vulnerability_historical",
        "critical_infrastructure",
    ]
    if topic == "river_stage":
        target_order = ["river_gauge_status", "river_gauge_history", "flood_history"]
    if topic == "flooding":
        target_order = ["flood_history", "river_gauge_status", "precipitation_history"]

    for target_id in target_order:
        target_payload = targets.get(target_id)
        if not target_payload or target_payload.get("status") != "ok":
            continue
        records = target_payload.get("records") or []
        first = first_record(target_payload) or {}
        if target_id == "precipitation_prediction":
            total = precipitation_total(records, "predicted_precipitation_in")
            if total is not None:
                return {
                    "status": "bound",
                    "label": "Predicted precipitation",
                    "value": round(total, 2),
                    "unit": "in",
                    "source_target": target_id,
                    "provenance_class": "A",
                }
        if target_id == "precipitation_history":
            profile = str(
                (target_payload.get("summary") or {}).get(
                    "evaluation_profile"
                )
                or ""
            )
            if (
                profile
                in {
                    "precipitation_season_composition",
                    "precipitation_season_share_grouped",
                }
                and records
                and all(
                    safe_float(row.get("raw_amount")) is not None
                    for row in records
                )
            ):
                total = sum(
                    safe_float(row.get("raw_amount")) or 0.0
                    for row in records
                )
                return {
                    "status": "bound",
                    "label": "Recorded precipitation represented",
                    "value": round(total, 2),
                    "unit": "in",
                    "source_target": target_id,
                    "provenance_class": "A",
                    "record_count": len(records),
                }
            if profile.startswith("precipitation_rank_"):
                by_date: dict[str, list[dict[str, Any]]] = {}
                for row in records:
                    date = str(row.get("date") or "")
                    by_date.setdefault(date, []).append(row)
                leader_sequence = [
                    str(
                        max(
                            by_date[date],
                            key=lambda row: safe_float(
                                row.get("precipitation_in")
                            )
                            or 0.0,
                        ).get("series")
                        or "Unspecified series"
                    )
                    for date in sorted(by_date)
                    if by_date[date]
                ]
                leader_changes = sum(
                    left != right
                    for left, right in zip(
                        leader_sequence,
                        leader_sequence[1:],
                    )
                )
                recorded_dates = {
                    str(row.get("date") or "").strip()
                    for row in records
                    if str(row.get("date") or "").strip()
                }
                period_label = (
                    "Annual"
                    if recorded_dates
                    and all(
                        re.fullmatch(r"\d{4}", date)
                        for date in recorded_dates
                    )
                    else "Monthly"
                )
                return {
                    "status": "bound",
                    "label": f"{period_label} precipitation leader changes",
                    "value": leader_changes,
                    "unit": "change" if leader_changes == 1 else "changes",
                    "source_target": target_id,
                    "provenance_class": "A",
                    "record_count": len(records),
                    "leader_sequence": leader_sequence,
                }
            if profile == "precipitation_county_totals" and records:
                county_totals = [
                    (
                        str(
                            row.get("category")
                            or row.get("county")
                            or row.get("series")
                            or "Unspecified county"
                        ),
                        safe_float(row.get("precipitation_in")),
                    )
                    for row in records
                ]
                county_totals = [
                    (county, value)
                    for county, value in county_totals
                    if value is not None
                ]
                if county_totals:
                    highest_county, highest_total = max(
                        county_totals,
                        key=lambda item: item[1],
                    )
                    return {
                        "status": "bound",
                        "label": (
                            "Highest recorded county precipitation total: "
                            f"{highest_county}"
                        ),
                        "value": round(highest_total, 2),
                        "unit": "in",
                        "source_target": target_id,
                        "provenance_class": "A",
                        "record_count": len(records),
                        "focus_county": highest_county,
                        "comparison_scope": "retrieved_county_totals",
                    }
            series_stats = precipitation_series_statistics(records, record)
            if len(series_stats) >= 2:
                left, right = series_stats[:2]
                intent = precipitation_comparison_intent(raw_request)
                analysis = precipitation_comparison_analysis(records, series_stats)
                metric = "range_difference" if intent == "variability" else "total_difference"
                metric_field = "range" if intent == "variability" else "total"
                difference: float | int = round(
                    abs(left[metric_field] - right[metric_field]),
                    2,
                )
                label = (
                    "Difference in monthly precipitation range"
                    if intent == "variability"
                    else "Difference in period precipitation totals"
                )
                unit = "in"
                if intent == "wetter_periods":
                    metric = "left_higher_period_count"
                    difference = int(analysis.get("left_higher_period_count") or 0)
                    label = f"Months {left['series']} recorded more precipitation"
                    unit = "months"
                elif intent == "change_timing":
                    all_changes = [
                        {
                            **change,
                            "series": series_name,
                        }
                        for series_name, change_set in (
                            analysis.get("month_to_month_changes") or {}
                        ).items()
                        for change in (
                            change_set.get("largest_rise"),
                            change_set.get("largest_fall"),
                        )
                        if change
                    ]
                    largest_change = max(
                        all_changes,
                        key=lambda item: abs(item["change"]),
                        default=None,
                    )
                    metric = "largest_month_to_month_change"
                    difference = round(abs((largest_change or {}).get("change", 0.0)), 2)
                    label = "Largest month-to-month precipitation change"
                    unit = "in"
                higher = (
                    left["series"]
                    if left[metric_field] > right[metric_field]
                    else right["series"]
                    if right[metric_field] > left[metric_field]
                    else None
                )
                return {
                    "status": "bound",
                    "label": label,
                    "value": difference,
                    "unit": unit,
                    "source_target": target_id,
                    "provenance_class": "A",
                    "record_count": len(records),
                    "comparison_metric": metric,
                    "comparison_intent": intent,
                    "higher_series": higher,
                    "series_statistics": series_stats,
                    "comparison_analysis": analysis,
                    "comparison_summary_display": precipitation_comparison_display(
                        intent,
                        series_stats,
                        analysis,
                        period_label=(
                            "seasonal total"
                            if (
                                "seasonal" in raw_request.casefold()
                                or str(
                                    (target_payload.get("summary") or {}).get(
                                        "evaluation_profile"
                                    )
                                    or ""
                                )
                                == "precipitation_season_grouped"
                            )
                            else "monthly"
                        ),
                    ),
                }
            total = precipitation_total(records, "precipitation_in")
            if total is not None:
                return {
                    "status": "bound",
                    "label": "Precipitation total over selected period",
                    "value": round(total, 2),
                    "unit": "in",
                    "source_target": target_id,
                    "provenance_class": "A",
                    "record_count": len(records),
                }
        if target_id == "river_gauge_status":
            stage = safe_float(first.get("stage_ft"))
            if stage is not None:
                current_allowed = bool(first.get("current_claim_allowed"))
                timestamp_precision = str(first.get("timestamp_precision") or "unknown")
                source = target_payload.get("source") or {}
                legacy_annual_row = (
                    source.get("table") == "flai.tblrivergauge"
                    and source.get("query_role") == "nearest_latest_gauge_status"
                )
                if current_allowed:
                    label = "Current river stage"
                elif timestamp_precision == "year" or legacy_annual_row:
                    label = "Stored annual river stage"
                else:
                    label = "Latest available river stage"
                status = (
                    first.get("flood_category") or first.get("status")
                    if first.get("threshold_provenance") == "noaa_nwps_official"
                    else None
                )
                return {
                    "status": "bound",
                    "label": label,
                    "value": round(stage, 2),
                    "unit": "ft",
                    "status_text": status,
                    "freshness_status": first.get("freshness_status"),
                    "current_claim_allowed": current_allowed,
                    "observed_at": first.get("observed_at"),
                    "observation_period": first.get("observation_period"),
                    "source_target": target_id,
                    "provenance_class": "A",
                }
        if target_id == "flood_history":
            profile = str(
                (target_payload.get("summary") or {}).get(
                    "evaluation_profile"
                )
                or ""
            )
            if profile == "temporal_part_to_whole":
                yearly_counts = (
                    (target_payload.get("views") or {}).get("yearly_counts")
                    or []
                )
                event_total = sum(
                    safe_float(row.get("event_count")) or 0.0
                    for row in yearly_counts
                )
                if event_total > 0:
                    return {
                        "status": "bound",
                        "label": "Recorded flood events represented",
                        "value": int(event_total),
                        "unit": "events",
                        "source_target": target_id,
                        "provenance_class": "A",
                    }
            if (
                profile.startswith("flood_composition")
                and records
                and all(
                    safe_float(row.get("raw_amount")) is not None
                    for row in records
                )
            ):
                event_total = sum(
                    safe_float(row.get("raw_amount")) or 0.0
                    for row in records
                )
                return {
                    "status": "bound",
                    "label": "Recorded flood events",
                    "value": (
                        int(event_total)
                        if float(event_total).is_integer()
                        else round(event_total, 2)
                    ),
                    "unit": "events",
                    "source_target": target_id,
                    "provenance_class": "A",
                }
            count_field = next(
                (
                    field
                    for field in ("event_count", "count")
                    if records
                    and all(safe_float(row.get(field)) is not None for row in records)
                ),
                None,
            )
            if (
                count_field is None
                and profile == "flood_flow_matrix"
                and records
                and all(
                    safe_float(row.get("value")) is not None
                    for row in records
                )
            ):
                count_field = "value"
            if count_field:
                event_total = sum(
                    safe_float(row.get(count_field)) or 0.0
                    for row in records
                )
                return {
                    "status": "bound",
                    "label": "Recorded flood events",
                    "value": (
                        int(event_total)
                        if float(event_total).is_integer()
                        else round(event_total, 2)
                    ),
                    "unit": "events",
                    "source_target": target_id,
                    "provenance_class": "A",
                }
            return {
                "status": "bound",
                "label": "Retrieved flood event records",
                "value": len(records),
                "unit": "records",
                "source_target": target_id,
                "provenance_class": "A",
            }
        if target_id == "river_gauge_history":
            profile = str(
                (target_payload.get("summary") or {}).get(
                    "evaluation_profile"
                )
                or ""
            )
            if profile == "gauge_span_reference":
                maxima = [
                    (
                        safe_float(row.get("value")),
                        str(row.get("category") or "Gauge observation"),
                    )
                    for row in records
                    if str(row.get("group") or "") == "Recorded maximum"
                ]
                maxima = [
                    (value, category)
                    for value, category in maxima
                    if value is not None
                ]
                if maxima:
                    value, category = max(maxima, key=lambda item: item[0])
                    return {
                        "status": "bound",
                        "label": f"Highest recorded maximum stage: {category}",
                        "value": round(value, 2),
                        "unit": "ft",
                        "source_target": target_id,
                        "provenance_class": "A",
                    }
            latest = records[-1] if records else first
            stage = safe_float(latest.get("stage_ft"))
            discharge = safe_float(latest.get("discharge_cfs"))
            if stage is not None or discharge is not None:
                return {
                    "status": "bound",
                    "label": "Latest stored river gauge history row",
                    "value": round(stage, 2) if stage is not None else round(discharge, 2),
                    "unit": "ft" if stage is not None else "cfs",
                    "secondary_value": round(discharge, 2) if discharge is not None else None,
                    "secondary_unit": "cfs" if discharge is not None else None,
                    "source_target": target_id,
                    "provenance_class": "A",
                }
        if target_id == "land_cover_distribution":
            profile = str(
                (target_payload.get("summary") or {}).get(
                    "evaluation_profile"
                )
                or ""
            )
            if profile == "land_two_county_reference":
                ranked = [
                    (
                        safe_float(row.get("value")),
                        str(row.get("category") or "Unspecified"),
                        str(row.get("group") or "Unspecified county"),
                    )
                    for row in records
                ]
                ranked = [
                    (value, category, group)
                    for value, category, group in ranked
                    if value is not None
                ]
                if ranked:
                    value, category, group = max(
                        ranked,
                        key=lambda item: item[0],
                    )
                    return {
                        "status": "bound",
                        "label": f"{category} share in {group} County",
                        "value": round(value, 2),
                        "unit": "%",
                        "source_target": target_id,
                        "provenance_class": "A",
                        "focus_category": category,
                        "focus_group": group,
                    }
            if profile == "land_cover_two_group_reference":
                observed = [
                    row
                    for row in records
                    if str(row.get("group") or "") == "Observed share"
                ]
                if observed:
                    top = max(
                        observed,
                        key=lambda row: safe_float(row.get("value")) or 0.0,
                    )
                    value = safe_float(top.get("value"))
                    category = str(top.get("category") or "Unspecified")
                    return {
                        "status": "bound",
                        "label": f"Largest observed land-cover share: {category}",
                        "value": round(value, 2) if value is not None else None,
                        "unit": "%",
                        "source_target": target_id,
                        "provenance_class": "A",
                    }
            sorted_records = sorted(
                records,
                key=lambda row: safe_float(row.get("percent_area")) or 0.0,
                reverse=True,
            )
            if sorted_records:
                requested_focus = requested_land_cover_focus(
                    raw_request,
                    records,
                )
                top = requested_focus or sorted_records[0]
                value = safe_float(top.get("percent_area"))
                category = str(top.get("category") or "Unspecified")
                return {
                    "status": "bound",
                    "label": (
                        f"{category} share"
                        if requested_focus
                        else f"Largest land cover: {category}"
                    ),
                    "value": round(value, 2) if value is not None else None,
                    "unit": "%",
                    "source_target": target_id,
                    "provenance_class": "A",
                    "focus_category": category if requested_focus else None,
                }
        if target_id == "social_vulnerability_historical":
            profile = str(
                (target_payload.get("summary") or {}).get(
                    "evaluation_profile"
                )
                or ""
            )
            if profile == "svi_two_county_theme":
                values_by_category: dict[str, list[tuple[str, float]]] = {}
                for row in records:
                    category = str(row.get("category") or "").strip()
                    group = str(row.get("group") or "").strip()
                    value = safe_float(row.get("value"))
                    if category and group and value is not None:
                        values_by_category.setdefault(category, []).append(
                            (group, value)
                        )
                gaps = [
                    (
                        category,
                        abs(values[0][1] - values[1][1]),
                        [values[0][0], values[1][0]],
                    )
                    for category, values in values_by_category.items()
                    if len(values) >= 2
                ]
                if gaps:
                    category, gap, groups = max(
                        gaps,
                        key=lambda item: item[1],
                    )
                    return {
                        "status": "bound",
                        "label": f"Largest county percentile gap: {category}",
                        "value": round(gap, 2),
                        "unit": "percentage points",
                        "source_target": target_id,
                        "provenance_class": "A",
                        "focus_category": category,
                        "comparison_groups": groups,
                    }
            if profile == "svi_two_state_reference":
                maxima = [
                    row
                    for row in records
                    if str(row.get("group") or "") == "Highest indicator"
                    and safe_float(row.get("value")) is not None
                ]
                if maxima:
                    top = max(
                        maxima,
                        key=lambda row: safe_float(row.get("value")) or 0.0,
                    )
                    return {
                        "status": "bound",
                        "label": (
                            "Highest indicator percentile: "
                            f"{top.get('category') or 'Unspecified theme'}"
                        ),
                        "value": round(
                            safe_float(top.get("value")) or 0.0,
                            2,
                        ),
                        "unit": "%",
                        "source_target": target_id,
                        "provenance_class": "A",
                    }
            ranked = [
                (
                    safe_float(row.get("percentile")),
                    row,
                    next(
                        (
                            field
                            for field in ("indicator", "theme", "category")
                            if str(row.get(field) or "").strip()
                        ),
                        None,
                    ),
                )
                for row in records
            ]
            ranked = [
                (value, row, label_field)
                for value, row, label_field in ranked
                if value is not None and label_field is not None
            ]
            if ranked:
                value, top, label_field = max(ranked, key=lambda item: item[0])
                display_value = value * 100.0 if 0.0 <= value <= 1.0 else value
                label_name = str(top.get(label_field) or "Unspecified")
                label_kind = (
                    "indicator"
                    if label_field == "indicator"
                    else "theme"
                )
                return {
                    "status": "bound",
                    "label": (
                        f"Highest retrieved {label_kind} percentile: "
                        f"{label_name}"
                    ),
                    "value": round(display_value, 2),
                    "unit": "%",
                    "source_target": target_id,
                    "provenance_class": "A",
                    "release_year": top.get("release_year"),
                }
        if target_id == "critical_infrastructure" and records:
            return {
                "status": "bound",
                "label": "Retrieved infrastructure records",
                "value": len(records),
                "unit": "records",
                "source_target": target_id,
                "provenance_class": "A",
            }
    return {
        "status": "degraded",
        "reason": "No Class A target returned a usable hero value.",
        "provenance_class": "A",
    }


def chart_subtype_from_phase2(retrieval_payload: dict[str, Any]) -> dict[str, Any] | None:
    selection = retrieval_payload.get("chart_selection") or {}
    selected = selection.get("selected_subtype")
    if isinstance(selected, dict) and selected.get("subtype"):
        return selected
    for item in selection.get("recommended_subtypes") or []:
        if item.get("subtype"):
            return item
    return None


def apply_chart_subtype_choice(
    retrieval_payload: dict[str, Any],
    chart_subtype_choice: str | None,
) -> dict[str, Any]:
    """Apply a validated user/UI choice without changing the elected category."""

    if not chart_subtype_choice:
        return retrieval_payload
    requested = str(chart_subtype_choice).strip()
    selection = retrieval_payload.get("chart_selection") or {}
    candidates = [
        item
        for item in selection.get("recommended_subtypes") or []
        if isinstance(item, dict) and item.get("subtype")
    ]
    assembly = selection.get("assembly_recommendation")
    if isinstance(assembly, dict) and assembly.get("subtype"):
        candidates.append(assembly)
    match = next(
        (
            item
            for item in candidates
            if str(item.get("subtype")).strip().casefold() == requested.casefold()
        ),
        None,
    )
    if match is None:
        available = ", ".join(
            str(item.get("subtype"))
            for item in candidates
            if item.get("subtype")
        )
        raise ValueError(
            f"Chart subtype {requested!r} is not eligible for the retrieved "
            f"data shape. Eligible choices: {available or 'none'}."
        )
    selected = deepcopy(match)
    selected["selection_source"] = "validated_user_or_evaluation_choice"
    selected["elected_category_unchanged"] = True
    selection["selected_subtype"] = selected
    retrieval_payload["chart_selection"] = selection
    return retrieval_payload


def has_spatial_records(
    retrieval_payload: dict[str, Any],
    *,
    excluded_target_ids: set[str] | None = None,
) -> bool:
    spatial_keys = {"latitude", "longitude", "lat", "lon", "geometry", "centroid_latitude", "centroid_longitude"}
    excluded = excluded_target_ids or set()
    for target_id, target_payload in ok_target_items(retrieval_payload):
        if target_id in excluded:
            continue
        for row in target_payload.get("records") or []:
            if any(key in row and row.get(key) not in {None, ""} for key in spatial_keys):
                return True
    routes = (retrieval_payload.get("chart_selection") or {}).get("special_routes") or []
    return any(route.get("route") == "map_slot" for route in routes)


def _requested_location_names(step1_record: dict[str, Any] | None) -> list[str]:
    step1_record = step1_record or {}
    names: list[str] = []
    for location in [
        step1_record.get("location"),
        *(step1_record.get("additional_locations") or []),
    ]:
        if not isinstance(location, dict):
            continue
        name = re.sub(
            r"\s+County\b",
            "",
            str(location.get("name") or location.get("raw") or ""),
            flags=re.IGNORECASE,
        ).strip()
        if name and name not in names:
            names.append(name)
    return names


def build_evidence_blocks(
    retrieval_payload: dict[str, Any],
    step1_record: dict[str, Any] | None = None,
    raw_request: str = "",
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    chart_selection = retrieval_payload.get("chart_selection") or {}
    subtype = chart_subtype_from_phase2(retrieval_payload)
    ok_targets = [target_id for target_id, _payload in ok_target_items(retrieval_payload)]
    chartable_ids = (retrieval_payload.get("chart_selection") or {}).get("chartable_target_ids") or []
    routes = (retrieval_payload.get("chart_selection") or {}).get("special_routes") or []
    short_circuited_targets = {
        str(route.get("target_id"))
        for route in routes
        if isinstance(route, dict) and route.get("short_circuit")
    }
    eligible_targets = chartable_ids or [
        target_id for target_id in ok_targets if target_id not in short_circuited_targets
    ]
    if subtype and eligible_targets:
        assembly = chart_selection.get("assembly_recommendation") or {}
        multi_panel = (
            str(assembly.get("subtype") or "").lower() == "multi-panel"
            and len(eligible_targets) > 1
        )
        chart_block = {
            "block_id": "evidence_chart",
            "block_type": "chart",
            "chart_subtype": "Multi-panel" if multi_panel else subtype.get("subtype"),
            "source_targets": eligible_targets,
            "provenance_class": "A",
            "status": "bound",
            "reason": (
                "Phase 2 requested a multi-panel assembly for several distinct data targets."
                if multi_panel
                else "Phase 2 chart subtype from the retrieved data shape."
            ),
        }
        if multi_panel:
            chart_block.update(
                {
                    "chart_title": "Multi-source risk evidence",
                    "chart_subtitle": (
                        "Each panel uses one requested retrieved dataset and its own labeled encoding."
                    ),
                    "panel_targets": eligible_targets,
                    "panel_count": len(eligible_targets),
                }
            )
        precipitation = retrieval_targets(retrieval_payload).get(
            "precipitation_history"
        ) or {}
        series_names = list(
            dict.fromkeys(
                str(row.get("series") or row.get("county") or "").strip()
                for row in precipitation.get("records") or []
                if str(row.get("series") or row.get("county") or "").strip()
            )
        )
        requested_names = _requested_location_names(step1_record)
        ordered_names = [name for name in requested_names if name in series_names]
        ordered_names.extend(name for name in series_names if name not in ordered_names)
        if "precipitation_history" in eligible_targets and len(ordered_names) == 2:
            comparison_intent = precipitation_comparison_intent(raw_request)
            seasonal_grouped = (
                str(chart_block.get("chart_subtype") or "").casefold()
                == "grouped bar"
                or str(
                    (precipitation.get("summary") or {}).get(
                        "evaluation_profile"
                    )
                    or ""
                )
                == "precipitation_season_grouped"
            )
            pyramid_comparison = (
                str(chart_block.get("chart_subtype") or "").casefold()
                == "pyramid chart"
            )
            layered_comparison = (
                str(chart_block.get("chart_subtype") or "").casefold()
                == "layered area"
            )
            if pyramid_comparison:
                subtitle = (
                    "Opposing bars = monthly precipitation (in) by county."
                )
                mark_semantics = (
                    "Each opposing bar is one county-month precipitation observation; "
                    "bar length encodes the recorded value."
                )
                comparison_intent = "opposing_distributions"
            elif seasonal_grouped:
                subtitle = (
                    "Seasonal precipitation totals (in); adjacent bars compare "
                    "counties within each season."
                )
                mark_semantics = (
                    "Each bar is one county-season precipitation total; grouped "
                    "bars compare the two counties."
                )
            elif layered_comparison:
                subtitle = (
                    "Monthly precipitation (in); translucent county areas overlap "
                    "from a shared zero baseline."
                )
                mark_semantics = (
                    "Each filled area encodes one county's monthly precipitation "
                    "magnitude; color identifies the county."
                )
            else:
                subtitle = (
                    "Monthly recorded precipitation (in); color identifies county "
                    "and the shaded band shows the difference."
                )
                mark_semantics = (
                    "Each point is one county-month precipitation observation; "
                    "lines connect months within each county."
                )
                if comparison_intent == "wetter_periods":
                    subtitle = (
                        "Monthly recorded precipitation (in); the higher line identifies "
                        "the wetter county at each matched date."
                    )
                elif comparison_intent == "change_timing":
                    subtitle = (
                        "Monthly recorded precipitation (in); line slopes show when each "
                        "county rose or fell from the prior month."
                    )
                    mark_semantics = (
                        "Each point is one county-month observation; slope direction encodes "
                        "increase or decrease from the preceding month."
                    )
            chart_block.update(
                {
                    "chart_title": (
                        f"{ordered_names[0]} vs {ordered_names[1]} precipitation"
                    ),
                    "chart_subtitle": subtitle,
                    "comparison_mode": comparison_intent,
                    "series_labels": ordered_names,
                    "mark_semantics": mark_semantics,
                }
            )
        land_cover = retrieval_targets(retrieval_payload).get(
            "land_cover_distribution"
        ) or {}
        land_profile = str(
            (land_cover.get("summary") or {}).get("evaluation_profile")
            or ""
        )
        requested_focus = requested_land_cover_focus(
            raw_request,
            land_cover.get("records") or [],
        )
        if (
            "land_cover_distribution" in eligible_targets
            and requested_focus
        ):
            chart_block["focus_category"] = requested_focus.get("category")
        if (
            "land_cover_distribution" in eligible_targets
            and land_profile == "land_two_county_reference"
            and str(chart_block.get("chart_subtype") or "") == "Slope Chart"
        ):
            land_groups = list(
                dict.fromkeys(
                    str(row.get("group") or "").strip()
                    for row in land_cover.get("records") or []
                    if str(row.get("group") or "").strip()
                )
            )
            if len(land_groups) >= 2:
                chart_block.update(
                    {
                        "chart_subtitle": (
                            f"{land_groups[0]} vs {land_groups[1]} County "
                            "land-cover shares (%)."
                        ),
                        "mark_semantics": (
                            "Each slope connects the two county shares for "
                            "one land-cover category."
                        ),
                        "series_labels": land_groups[:2],
                    }
                )
        social_vulnerability = retrieval_targets(retrieval_payload).get(
            "social_vulnerability_historical"
        ) or {}
        svi_profile = str(
            (social_vulnerability.get("summary") or {}).get(
                "evaluation_profile"
            )
            or ""
        )
        chart_subtype = str(chart_block.get("chart_subtype") or "")
        if (
            "social_vulnerability_historical" in eligible_targets
            and svi_profile == "svi_two_county_theme"
            and chart_subtype == "Dumbbell Plot"
        ):
            svi_groups = list(
                dict.fromkeys(
                    str(row.get("group") or "").strip()
                    for row in social_vulnerability.get("records") or []
                    if str(row.get("group") or "").strip()
                )
            )
            group_label = (
                f"{svi_groups[0]} vs {svi_groups[1]} County"
                if len(svi_groups) >= 2
                else "Two-county"
            )
            chart_block.update(
                {
                    "chart_subtitle": (
                        f"{group_label} social-vulnerability theme percentiles."
                    ),
                    "mark_semantics": (
                        "Each connected pair shows the two county percentiles "
                        "for one vulnerability theme."
                    ),
                    "series_labels": svi_groups[:2],
                }
            )
        if (
            "social_vulnerability_historical" in eligible_targets
            and svi_profile == "svi_two_state_reference"
            and chart_subtype in {"Dumbbell Plot", "Slope Chart"}
        ):
            if chart_subtype == "Dumbbell Plot":
                chart_block.update(
                    {
                        "chart_subtitle": (
                            "Gap between theme-average and highest-indicator percentiles."
                        ),
                        "mark_semantics": (
                            "Two labeled endpoints show the theme average and highest "
                            "indicator percentile for each vulnerability theme."
                        ),
                    }
                )
            else:
                chart_block.update(
                    {
                        "chart_subtitle": (
                            "Direction from theme-average to highest-indicator percentile."
                        ),
                        "mark_semantics": (
                            "Each slope connects a theme average to that theme's highest "
                            "indicator percentile."
                        ),
                    }
                )
        river_history = retrieval_targets(retrieval_payload).get(
            "river_gauge_history"
        ) or {}
        river_profile = str(
            (river_history.get("summary") or {}).get("evaluation_profile")
            or ""
        )
        if (
            "river_gauge_history" in eligible_targets
            and river_profile == "gauge_span_reference"
            and chart_subtype == "Span Chart"
        ):
            chart_block.update(
                {
                    "chart_subtitle": (
                        "Observed stage and recorded maximum (ft) for each gauge-year."
                    ),
                    "mark_semantics": (
                        "Each horizontal span connects the stored observed stage to "
                        "the corresponding recorded maximum."
                    ),
                }
            )
        blocks.append(chart_block)
    elif subtype and not short_circuited_targets:
        blocks.append(
            {
                "block_id": "evidence_chart",
                "block_type": "chart",
                "chart_subtype": subtype.get("subtype"),
                "source_targets": chartable_ids,
                "provenance_class": "A",
                "status": "degraded",
                "reason": "Phase 2 selected a chart subtype, but no Class A records were returned.",
            }
        )
    if has_spatial_records(
        retrieval_payload,
        excluded_target_ids=short_circuited_targets,
    ):
        blocks.append(
            {
                "block_id": "evidence_map",
                "block_type": "map",
                "source_targets": ok_targets,
                "provenance_class": "A",
                "status": "bound",
                "reason": "Spatial records or map-slot routing are available.",
            }
        )
    return blocks


def build_context_blocks(retrieval_payload: dict[str, Any]) -> list[dict[str, Any]]:
    targets = retrieval_targets(retrieval_payload)
    blocks: list[dict[str, Any]] = []
    gauge = targets.get("river_gauge_status")
    if gauge and gauge.get("status") == "ok":
        first = first_record(gauge) or {}
        stage = safe_float(first.get("stage_ft"))
        official_thresholds = [
            item
            for item in first.get("official_thresholds") or []
            if isinstance(item, dict)
            and safe_float(item.get("value")) is not None
            and item.get("provenance") == "noaa_nwps_official"
        ]
        minor = next(
            (
                safe_float(item.get("value"))
                for item in official_thresholds
                if item.get("category") == "minor"
            ),
            None,
        )
        if stage is not None and official_thresholds:
            relation = None
            if minor is not None:
                difference = round(abs(stage - minor), 2)
                direction = "at" if difference < 0.005 else "below" if stage < minor else "above"
                relation = {
                    "difference_ft": difference,
                    "direction": direction,
                    "minor_flood_stage_ft": minor,
                }
            blocks.append(
                {
                    "block_id": "context_official_threshold_scale",
                    "block_type": "threshold_scale",
                    "content": {
                        "current_value": round(stage, 3),
                        "current_label": "Observed stage",
                        "unit": "ft",
                        "thresholds": official_thresholds,
                        "relation": relation,
                        "caption": None,
                        "official": True,
                    },
                    "source_targets": ["river_gauge_status"],
                    "provenance_class": "A",
                    "status": "bound",
                    "presentation": "threshold_scale",
                }
            )
    return blocks


def select_guidance_template(
    topic: str | None,
    *,
    guidance_mode: str | None = None,
    request_type: str | None = None,
) -> dict[str, Any] | None:
    for template_id, template in APPROVED_GUIDANCE_TEMPLATES.items():
        request_types = template.get("request_types") or []
        if topic in template["topics"] and (
            guidance_mode is None or template.get("guidance_mode") == guidance_mode
        ) and (not request_types or request_type in request_types):
            payload = dict(template)
            payload["template_id"] = template_id
            return payload
    return None


def river_guidance_mode(retrieval_payload: dict[str, Any]) -> tuple[str, str]:
    target = retrieval_targets(retrieval_payload).get("river_gauge_status") or {}
    record = next(
        (item for item in target.get("records") or [] if isinstance(item, dict)),
        {},
    )
    category = str(record.get("flood_category") or "").strip().lower()
    active_categories = {
        "action",
        "near_flood_stage",
        "minor",
        "minor_flooding",
        "moderate",
        "moderate_flooding",
        "major",
        "major_flooding",
        "record",
        "record_flooding",
    }
    if record.get("current_claim_allowed") and category in active_categories:
        return "protective", f"Official current flood category is {category}."
    if not record:
        return "interpretive", "No usable river-gauge observation was retrieved."
    if not record.get("current_claim_allowed"):
        return "interpretive", "The gauge record cannot support a current-condition claim."
    if not record.get("official_thresholds_available") and not category:
        return "interpretive", "No official threshold or flood category was retrieved."
    return "interpretive", "The retrieved record does not indicate an active flood category."


def build_action_blocks(
    record: dict[str, Any],
    retrieval_payload: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    kg_lookup = {
        "status": "empty",
        "source": "knowledge_graph",
        "provenance_class": "B",
        "reason": "No curated KG guidance node is configured for this standalone Step 2 run.",
    }
    guidance_mode = None
    template: dict[str, Any] | None = None
    selection_reason = "Topic-based approved template selection."
    if record.get("topic") == "river_stage":
        guidance_mode, selection_reason = river_guidance_mode(retrieval_payload)
    chart_selection = retrieval_payload.get("chart_selection") or {}
    assembly = chart_selection.get("assembly_recommendation") or {}
    intent = record.get("communication_intent") or {}
    guidance_topics = set(intent.get("guidance_topics") or [])
    communication_goals = set(intent.get("communication_goals") or [])
    explicit_template_id = None
    if record.get("topic") == "rainfall" and guidance_topics.intersection(
        {"extreme_wet_conditions", "extreme_dry_conditions"}
    ):
        explicit_template_id = "TPL-RAIN-10"
        selection_reason = (
            "The user explicitly requested wet- and dry-condition safety guidance."
        )
    elif record.get("topic") == "social_vulnerability" and (
        "emergency_planning" in communication_goals
        or "community_understanding" in communication_goals
    ):
        explicit_template_id = "TPL-SVI-02"
        selection_reason = (
            "The user explicitly requested emergency-planning and community-use context."
        )
    precipitation = retrieval_targets(retrieval_payload).get("precipitation_history") or {}
    precipitation_series = {
        str(
            row.get("series")
            or row.get("county")
            or row.get("group")
            or ""
        ).strip()
        for row in precipitation.get("records") or []
        if str(
            row.get("series")
            or row.get("county")
            or row.get("group")
            or ""
        ).strip()
    }
    if explicit_template_id:
        template = dict(APPROVED_GUIDANCE_TEMPLATES[explicit_template_id])
        template["template_id"] = explicit_template_id
    elif str(assembly.get("subtype") or "").lower() == "multi-panel":
        template = dict(APPROVED_GUIDANCE_TEMPLATES["TPL-MULTI-01"])
        template["template_id"] = "TPL-MULTI-01"
        selection_reason = "Phase 2 multi-panel assembly recommendation."
    elif record.get("topic") == "rainfall":
        precipitation_profile = str(
            (precipitation.get("summary") or {}).get("evaluation_profile")
            or ""
        )
        selected_subtype = str(
            (chart_subtype_from_phase2(retrieval_payload) or {}).get("subtype")
            or ""
        )
        if selected_subtype == "Bump Chart":
            template_id = "TPL-RAIN-04"
        elif selected_subtype == "Pyramid Chart":
            template_id = "TPL-RAIN-05"
        elif selected_subtype == "Layered Area":
            template_id = "TPL-RAIN-09"
        elif precipitation_profile == "precipitation_season_grouped":
            template_id = "TPL-RAIN-03"
        elif precipitation_profile == "precipitation_season_share_grouped":
            template_id = "TPL-RAIN-08"
        elif precipitation_profile == "precipitation_season_composition":
            template_id = "TPL-RAIN-07"
        elif precipitation_profile == "precipitation_county_totals":
            template_id = "TPL-RAIN-06"
        elif len(precipitation_series) > 1:
            template_id = "TPL-RAIN-01"
        else:
            template = select_guidance_template(
                record.get("topic"),
                guidance_mode=guidance_mode,
                request_type=record.get("request_type"),
            )
            template_id = str((template or {}).get("template_id") or "")
            if not template:
                template_id = "TPL-RAIN-02"
        if template:
            template = dict(template)
        else:
            template = dict(APPROVED_GUIDANCE_TEMPLATES[template_id])
        template["template_id"] = template_id
        if template_id == "TPL-RAIN-04":
            selection_reason = (
                "Phase 2 selected a bump chart over multiple precipitation series."
            )
        elif template_id == "TPL-RAIN-05":
            selection_reason = (
                "Phase 2 selected a pyramid chart over two matched precipitation distributions."
            )
        elif template_id == "TPL-RAIN-09":
            selection_reason = (
                "Phase 2 selected overlapping areas for two aligned precipitation series."
            )
        elif template_id == "TPL-RAIN-03":
            selection_reason = (
                "Retrieved precipitation contains seasonal comparison series."
            )
        elif template_id in {"TPL-RAIN-07", "TPL-RAIN-08"}:
            selection_reason = (
                "Retrieved precipitation is a historical seasonal composition."
            )
        elif template_id == "TPL-RAIN-06":
            selection_reason = (
                "Retrieved precipitation contains county totals for one "
                "selected historical year."
            )
        else:
            selection_reason = (
                "Retrieved precipitation uses a historical interpretation template."
            )
    elif record.get("topic") == "land_cover":
        land_rows = (
            retrieval_targets(retrieval_payload)
            .get("land_cover_distribution", {})
            .get("records")
            or []
        )
        land_categories = {
            str(row.get("category") or "").casefold()
            for row in land_rows
            if isinstance(row, dict)
        }
        if "all other cover" in land_categories:
            template = dict(APPROVED_GUIDANCE_TEMPLATES["TPL-LC-02"])
            template["template_id"] = "TPL-LC-02"
            selection_reason = (
                "Retrieved land-cover view is a focused category plus its "
                "aggregated complement."
            )
        else:
            template = select_guidance_template(
                record.get("topic"),
                guidance_mode=guidance_mode,
                request_type=record.get("request_type"),
            )
    else:
        template = select_guidance_template(
            record.get("topic"),
            guidance_mode=guidance_mode,
            request_type=record.get("request_type"),
        )
    if not template:
        return [], {"kg": kg_lookup, "fallback": {"status": "missing_template"}}
    return [
        {
            "block_id": "action_guidance",
            "block_type": "checklist",
            "items": template["messages"],
            "heading": template.get("heading") or "Recommended actions",
            "guidance_mode": template.get("guidance_mode") or "general",
            "source": template["source"],
            "source_labels": template.get("source_labels") or [],
            "source_urls": template.get("source_urls") or [],
            "template_id": template["template_id"],
            "template_label": template["label"],
            "provenance_class": template["provenance_class"],
            "status": "bound",
        }
    ], {
        "kg": kg_lookup,
        "fallback": {
            "status": "used",
            "template_id": template["template_id"],
            "guidance_mode": template.get("guidance_mode") or "general",
            "selection_reason": selection_reason,
        },
    }


def source_footer_block(
    retrieval_payload: dict[str, Any],
    action_blocks: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    table_source_labels = table_sources(retrieval_payload)
    public_data_source_labels = public_retrieval_sources(retrieval_payload)
    guidance_source_labels = list(
        dict.fromkeys(
            str(label)
            for block in action_blocks or []
            for label in block.get("source_labels") or []
            if str(label).strip()
        )
    )
    sources = [*public_data_source_labels, *guidance_source_labels]
    used_snapshot_fallback = not sources and bool(table_source_labels)
    if used_snapshot_fallback:
        sources = ["RiskScribe data snapshot"]
    if not sources:
        return None
    return {
        "block_id": "source_footer",
        "block_type": "footer",
        "content": "Sources: " + ", ".join(sources),
        "source_tables": table_source_labels,
        "data_sources": public_data_source_labels,
        "guidance_sources": guidance_source_labels,
        "display_source_fallback": used_snapshot_fallback,
        "provenance_class": "+".join(
            source_class
            for source_class, present in (
                ("A", bool(table_source_labels)),
                ("C", bool(guidance_source_labels)),
            )
            if present
        ),
        "status": "bound",
    }


def format_location(location: dict[str, Any] | None) -> str:
    if not location:
        return "unknown location"
    name = location.get("name") or location.get("raw") or "unknown"
    state = location.get("state_abbr") or location.get("state")
    return f"{name} County, {state}" if state else f"{name} County"


def topic_label(topic: str | None) -> str:
    return {
        "rainfall": "Rainfall",
        "flooding": "Flooding",
        "land_cover": "Land Cover",
        "river_stage": "River Stage",
        "inundation": "Inundation",
        "storm": "Storm",
        "social_vulnerability": "Social Vulnerability",
        "critical_infrastructure": "Critical Infrastructure",
    }.get(topic or "", str(topic or "Hazard").replace("_", " ").title())


def bind_evidence_summaries(
    evidence_blocks: list[dict[str, Any]],
    fact_packet: dict[str, Any],
) -> None:
    """Add concise Class A coverage details to each bound chart block."""

    facts = {
        str(fact.get("fact_id")): fact
        for fact in fact_packet.get("facts") or []
        if isinstance(fact, dict) and fact.get("fact_id")
    }
    period_fact = facts.get("observation.time") or facts.get("observation.period")
    hero_fact = facts.get("hero.value")

    for block in evidence_blocks:
        if block.get("block_type") != "chart" or block.get("status") != "bound":
            continue
        target_ids = [str(item) for item in block.get("source_targets") or []]
        fact_ids: list[str] = []
        count_displays: list[str] = []
        for target_id in target_ids:
            fact_id = f"records.{target_id}.count"
            fact = facts.get(fact_id)
            if not fact:
                continue
            count_displays.append(str(fact.get("display") or "").strip())
            fact_ids.append(fact_id)

        chart_name = str(block.get("chart_subtype") or "Chart")
        coverage_parts = [item for item in count_displays if item]
        if (
            period_fact
            and str(period_fact.get("source_ref") or "") in target_ids
            and period_fact.get("display")
        ):
            coverage_parts.append(
                f"observation coverage: {period_fact['display']}"
            )
            fact_ids.append(str(period_fact["fact_id"]))

        sentences: list[str] = []
        if coverage_parts:
            sentences.append(f"{chart_name} based on " + "; ".join(coverage_parts) + ".")
        else:
            sentences.append(f"{chart_name} over the retrieved Class A records.")
        if (
            hero_fact
            and str(hero_fact.get("source_ref") or "") in target_ids
            and hero_fact.get("display")
        ):
            label = str(hero_fact.get("label") or "Key value").strip()
            value = hero_fact.get("value")
            unit = str(hero_fact.get("unit") or "").strip()
            if isinstance(value, (int, float, str)):
                separator = ", " if ":" in label else ": "
                unit_suffix = unit if unit == "%" else f" {unit}" if unit else ""
                hero_display = f"{label}{separator}{value}{unit_suffix}"
            else:
                hero_display = str(hero_fact["display"]).rstrip(".")
            sentences.append(hero_display + ".")
            fact_ids.append(str(hero_fact["fact_id"]))

        block["content"] = " ".join(sentences)
        block["fact_ids"] = list(dict.fromkeys(fact_ids))
        block["evidence_summary_policy"] = "fact_packet_class_a_only_v1"


def build_story_spec(
    step1_record: dict[str, Any],
    raw_request: str,
    retrieval_payload: dict[str, Any],
    *,
    hero_override: dict[str, Any] | None = None,
    fact_packet: dict[str, Any] | None = None,
    narrative_contract: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    requested_time_context = extract_time_context(
        raw_request,
        topic=step1_record.get("topic"),
    )
    hero = hero_override or select_hero_value(
        step1_record,
        retrieval_payload,
        raw_request,
    )
    fact_packet = fact_packet or build_fact_packet(
        step1_record,
        raw_request,
        retrieval_payload,
        hero,
        requested_time_context,
    )
    narrative_contract = narrative_contract or baseline_narrative_contract(fact_packet)
    if narrative_contract.get("fact_packet_sha256") != fact_packet.get("packet_sha256"):
        raise ValueError("NarrativePlan does not match the supplied FactPacket.")
    narrative_plan = narrative_contract.get("plan") or {}
    headline_plan = narrative_plan.get("headline") or {}
    kpi_plan = narrative_plan.get("kpi_label") or {}
    time_context = fact_packet.get("effective_time_context") or requested_time_context

    hook_blocks = [
        {
            "block_id": "hook_headline",
            "block_type": "headline",
            "content": headline_plan.get("text") or topic_label(step1_record.get("topic")),
            "source": "verified_narrative_plan",
            "provenance_class": "A",
            "status": "bound",
            "fact_ids": headline_plan.get("fact_ids") or [],
            "claim_tags": headline_plan.get("claim_tags") or [],
            "presentation": headline_plan.get("treatment") or "display",
            "narrative_authority": narrative_contract.get("authority"),
        }
    ]
    if hero.get("status") == "bound":
        bound_hero = dict(hero)
        if kpi_plan.get("text"):
            bound_hero["label"] = kpi_plan["text"]
        bound_hero["fact_ids"] = kpi_plan.get("fact_ids") or ["hero.value"]
        hook_blocks.append(
            {
                "block_id": "hook_kpi",
                "block_type": "kpi",
                "content": bound_hero,
                "source": hero.get("source_target"),
                "provenance_class": "A",
                "status": "bound",
                "fact_ids": kpi_plan.get("fact_ids") or ["hero.value"],
                "claim_tags": kpi_plan.get("claim_tags") or ["observation_value"],
                "presentation": kpi_plan.get("treatment") or "inline",
                "narrative_authority": narrative_contract.get("authority"),
            }
        )
    else:
        hook_blocks.append(
            {
                "block_id": "hook_kpi",
                "block_type": "kpi",
                "content": hero,
                "provenance_class": "A",
                "status": "degraded",
            }
        )

    evidence_blocks = build_evidence_blocks(
        retrieval_payload,
        step1_record,
        raw_request,
    )
    bind_evidence_summaries(evidence_blocks, fact_packet)
    context_blocks = build_context_blocks(retrieval_payload)
    narrative_context = narrative_plan.get("context_blocks") or []
    used_narrative_context: set[int] = set()
    for block in context_blocks:
        if block.get("block_type") != "threshold_scale":
            continue
        threshold_index = next(
            (
                index
                for index, item in enumerate(narrative_context)
                if "threshold_relation" in (item.get("claim_tags") or [])
            ),
            None,
        )
        if threshold_index is not None:
            item = narrative_context[threshold_index]
            block["content"]["caption"] = item.get("text")
            block["fact_ids"] = item.get("fact_ids") or []
            block["claim_tags"] = item.get("claim_tags") or []
            block["narrative_authority"] = narrative_contract.get("authority")
            used_narrative_context.add(threshold_index)
    for index, item in enumerate(narrative_context):
        if index in used_narrative_context:
            continue
        context_blocks.append(
            {
                "block_id": f"context_narrative_{index + 1}",
                "block_type": "annotation",
                "content": item.get("text"),
                "source": "verified_narrative_plan",
                "provenance_class": "A",
                "status": "bound",
                "fact_ids": item.get("fact_ids") or [],
                "claim_tags": item.get("claim_tags") or [],
                "presentation": item.get("treatment") or "callout",
                "narrative_authority": narrative_contract.get("authority"),
            }
        )
    action_blocks, guidance_trace = build_action_blocks(step1_record, retrieval_payload)
    footer = source_footer_block(retrieval_payload, action_blocks)
    source_blocks = [footer] if footer else []

    roles = [
        {
            "role_id": 1,
            "role": "hook_situation",
            "communicative_job": "what, where, when",
            "filled_by": "hazard + location + time + hero value",
            "blocks": hook_blocks,
            "status": "bound" if hero.get("status") == "bound" else "degraded",
        },
        {
            "role_id": 2,
            "role": "evidence",
            "communicative_job": "why believe it / how much",
            "filled_by": "retrieved Class A data plus Phase 2 chart subtype; map if spatial",
            "blocks": evidence_blocks,
            "status": "bound" if evidence_blocks and any(b.get("status") == "bound" for b in evidence_blocks) else "degraded",
        },
        {
            "role_id": 3,
            "role": "context",
            "communicative_job": "how unusual is this",
            "filled_by": "verified narrative context and official reference comparison when available",
            "blocks": context_blocks,
            "status": "bound" if context_blocks else "not_available",
            "optional": True,
        },
        {
            "role_id": 4,
            "role": "action",
            "communicative_job": "what to do",
            "filled_by": "KG guidance or approved Class C template",
            "blocks": action_blocks,
            "status": "bound" if action_blocks else "degraded",
        },
        {
            "role_id": 5,
            "role": "source",
            "communicative_job": "who says so",
            "filled_by": "agency/source attribution",
            "blocks": source_blocks,
            "status": "bound" if source_blocks else "degraded",
        },
    ]
    story_spec = {
        "reading_order": [role["role"] for role in roles],
        "roles": roles,
        "communication_intent": deepcopy(
            step1_record.get("communication_intent") or {}
        ),
        "intent_coverage": {
            "context_fact_ids": list(
                fact_packet.get("intent_required_context_fact_ids") or []
            ),
            "guidance_template_id": (
                (action_blocks[0] if action_blocks else {}).get("template_id")
            ),
            "policy": (
                "Intent selects emphasis and approved guidance; only locked facts "
                "supply data claims."
            ),
        },
        "time_context": time_context,
        "requested_time_context": requested_time_context,
        "guidance_trace": guidance_trace,
        "fact_packet_sha256": fact_packet.get("packet_sha256"),
        "narrative_plan_sha256": narrative_contract.get("plan_sha256"),
        "narrative_authority": narrative_contract.get("authority"),
    }
    return story_spec, hero


def flatten_blocks(story_spec: dict[str, Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for role in story_spec.get("roles") or []:
        for block in role.get("blocks") or []:
            item = dict(block)
            item["role"] = role.get("role")
            blocks.append(item)
    return blocks


def compute_layoutbank_stats(feature_path: Path = DEFAULT_LAYOUTBANK_FEATURES) -> dict[str, Any]:
    if not feature_path.exists():
        raise FileNotFoundError(f"LayoutBank feature file not found: {feature_path}")
    with feature_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    stats: dict[str, Any] = {"source": portable_path(feature_path), "n": len(rows), "features": {}}

    def values_for(field: str) -> list[float]:
        output = []
        for row in rows:
            value = safe_float(row.get(field))
            if value is not None:
                output.append(value)
        return output

    def row_sum(row: dict[str, Any], fields: list[str]) -> float:
        return sum(safe_float(row.get(field)) or 0.0 for field in fields)

    visual_to_text_values = []
    count_text_values = []
    for row in rows:
        visual = row_sum(row, LAYOUTBANK_VISUAL_COUNT_FIELDS)
        text = row_sum(row, LAYOUTBANK_TEXT_COUNT_FIELDS)
        visual_to_text_values.append(visual / text if text else float(visual))
        count_text_values.append(text)

    raw_features = {
        "visual_to_text": visual_to_text_values,
        "count_chart": values_for("count_chart"),
        "count_text": count_text_values,
    }
    for feature, values in raw_features.items():
        if not values:
            raise ValueError(f"No values available for LayoutBank feature {feature}")
        mean = statistics.fmean(values)
        std = statistics.pstdev(values)
        z_values = [z_score(value, mean, std) for value in values]
        stats["features"][feature] = {
            "mean": mean,
            "std": std,
            "min": min(values),
            "max": max(values),
            "z_range": max(z_values) - min(z_values) if z_values else 0.0,
            "n": len(values),
            "source_note": (
                "count-based visual/text ratio derived from MinerU visual/text block counts"
                if feature == "visual_to_text"
                else "MinerU document-level count field"
                if feature == "count_chart"
                else "count-based text family block total from MinerU text-like block types"
            ),
        }
    return stats


def compile_target_profile(story_spec: dict[str, Any], layoutbank_stats: dict[str, Any]) -> dict[str, Any]:
    blocks = flatten_blocks(story_spec)
    visual_count = sum(1 for block in blocks if block.get("block_type") in VISUAL_BLOCK_TYPES)
    text_count = sum(1 for block in blocks if block.get("block_type") in TEXT_BLOCK_TYPES)
    count_chart = sum(1 for block in blocks if block.get("block_type") in CHART_BLOCK_TYPES)
    has_map = 1 if any(block.get("block_type") == "map" for block in blocks) else 0
    has_kpi = 1 if any(block.get("block_type") == "kpi" and block.get("status") == "bound" for block in blocks) else 0
    has_footer = 1 if any(block.get("block_type") == "footer" and block.get("status") == "bound" for block in blocks) else 0
    visual_to_text_proxy = visual_count / text_count if text_count else float(visual_count)

    raw_continuous = {
        "visual_to_text": visual_to_text_proxy,
        "count_chart": float(count_chart),
        "count_text": float(text_count),
    }
    continuous_z: dict[str, Any] = {}
    for feature, value in raw_continuous.items():
        feature_stats = layoutbank_stats["features"][feature]
        continuous_z[feature] = {
            "raw_value": value,
            "z": z_score(value, feature_stats["mean"], feature_stats["std"]),
            "corpus_mean": feature_stats["mean"],
            "corpus_std": feature_stats["std"],
            "corpus_n": feature_stats["n"],
        }

    return {
        "method": "phase3_count_proxy_mixed_profile_v1",
        "block_counts": {
            "visual_count": visual_count,
            "text_count": text_count,
            "count_chart": count_chart,
            "kpi_count": 1 if has_kpi else 0,
            "footer_count": 1 if has_footer else 0,
        },
        "continuous": continuous_z,
        "binary": {
            "has_map": has_map,
            "has_kpi": has_kpi,
            "has_footer": has_footer,
        },
        "feature_handling_note": (
            "Continuous values are count-based target proxies z-scored against LayoutBank corpus "
            "statistics. Binary flags remain native 0/1 and must be compared by the Gower binary branch."
        ),
        "approximation_note": (
            "The target has no rendered pixel areas yet, so runtime matching uses count/presence "
            "features on both the target and LayoutBank profile sides. Area-derived composition "
            "features remain offline discovery/profile evidence only."
        ),
        "layoutbank_stats_source": layoutbank_stats["source"],
    }


def completeness_audit(
    step1_record: dict[str, Any],
    story_spec: dict[str, Any],
    target_profile: dict[str, Any],
) -> dict[str, Any]:
    time_context = story_spec.get("time_context") or {}
    action_role = next((role for role in story_spec["roles"] if role["role"] == "action"), {})
    checks = {
        "source": bool(target_profile["binary"]["has_footer"]),
        "hazard": bool(step1_record.get("topic")),
        "location": bool(step1_record.get("location")),
        "time": time_context.get("status") == "present",
        "protective_guidance": bool(action_role.get("blocks")),
    }
    details = [
        {
            "element": key,
            "status": "present" if value else "missing",
        }
        for key, value in checks.items()
    ]
    missing = [key for key, value in checks.items() if not value]
    return {
        "method": "mileti_sorensen_required_warning_elements_v1",
        "status": "pass" if not missing else "fail",
        "checks": details,
        "missing": missing,
        "action": "ready" if not missing else "graceful_degradation_or_user_prompt",
    }


def build_phase3_step2(
    *,
    step1_payload: dict[str, Any] | None = None,
    raw_request: str | None = None,
    use_llm_step1: bool = False,
    use_llm_narrative: bool = True,
    narrative_model: str = DEFAULT_NARRATIVE_MODEL,
    allow_narrative_fallback: bool = True,
    retrieve_data: bool = True,
    retrieval_limit: int = 50,
    retrieval_override: dict[str, Any] | None = None,
    prepared_retrieval: dict[str, Any] | None = None,
    chart_subtype_choice: str | None = None,
    layoutbank_feature_path: Path = DEFAULT_LAYOUTBANK_FEATURES,
) -> dict[str, Any]:
    load_env_file()
    step1_source = "provided_json" if step1_payload else "computed"
    if step1_payload:
        step1_record, raw_request_from_step1 = step1_record_from_payload(step1_payload)
        raw_request = raw_request or raw_request_from_step1
    elif raw_request:
        step1_payload = build_phase3_step1(raw_request, use_llm=use_llm_step1)
        step1_record, raw_request = step1_record_from_payload(step1_payload)
    else:
        raise ValueError("Either step1_payload or raw_request is required")

    if prepared_retrieval is not None:
        required_prepared_fields = {
            "requested_time_context",
            "source_retrieval_payload",
            "retrieval_payload",
            "override_used",
        }
        missing_prepared_fields = sorted(
            required_prepared_fields - set(prepared_retrieval)
        )
        if missing_prepared_fields:
            raise ValueError(
                "prepared_retrieval is missing fields: "
                + ", ".join(missing_prepared_fields)
            )
        requested_time_context = deepcopy(
            prepared_retrieval["requested_time_context"]
        )
        source_retrieval_payload = deepcopy(
            prepared_retrieval["source_retrieval_payload"]
        )
        retrieval_payload = deepcopy(
            prepared_retrieval["retrieval_payload"]
        )
        retrieval_override_used = bool(prepared_retrieval["override_used"])
        retrieve_data = bool(
            prepared_retrieval.get("retrieve_data", retrieve_data)
        )
    else:
        prepared_retrieval = prepare_phase2_retrieval(
            raw_request=raw_request,
            step1_payload=step1_payload,
            retrieve_data=retrieve_data,
            retrieval_limit=retrieval_limit,
            retrieval_override=retrieval_override,
            chart_subtype_choice=chart_subtype_choice,
        )
        requested_time_context = prepared_retrieval[
            "requested_time_context"
        ]
        source_retrieval_payload = prepared_retrieval[
            "source_retrieval_payload"
        ]
        retrieval_payload = prepared_retrieval["retrieval_payload"]
        retrieval_override_used = bool(prepared_retrieval["override_used"])
    hero = select_hero_value(step1_record, retrieval_payload, raw_request)
    fact_packet = build_fact_packet(
        step1_record,
        raw_request,
        retrieval_payload,
        hero,
        requested_time_context,
    )
    narrative_fallback_reason = None
    if use_llm_narrative:
        try:
            narrative_contract = generate_llm_narrative(
                fact_packet,
                model=narrative_model,
            )
        except Exception as exc:
            if not allow_narrative_fallback:
                raise
            narrative_contract = baseline_narrative_contract(fact_packet)
            narrative_fallback_reason = f"{type(exc).__name__}: {exc}"
            narrative_contract["fallback_reason"] = narrative_fallback_reason
            narrative_contract["llm_requested"] = True
    else:
        narrative_contract = baseline_narrative_contract(fact_packet)
        narrative_contract["llm_requested"] = False
    story_spec, hero = build_story_spec(
        step1_record,
        raw_request,
        retrieval_payload,
        hero_override=hero,
        fact_packet=fact_packet,
        narrative_contract=narrative_contract,
    )
    layoutbank_stats = compute_layoutbank_stats(layoutbank_feature_path)
    target_profile = compile_target_profile(story_spec, layoutbank_stats)
    audit = completeness_audit(step1_record, story_spec, target_profile)
    status = "story_spec_ready" if audit["status"] == "pass" else "degraded_needs_review"

    return {
        "pipeline": "riskscribe_phase3_step2_story_spec_target_profile",
        "version": "0.2.0",
        "generated_at": now_utc(),
        "status": status,
        "raw_request": raw_request,
        "step1_record": step1_record,
        "retrieval": {
            "method": "clearvis_routed_retrieval_authoritative_first",
            "requested": retrieve_data,
            "override_used": retrieval_override_used,
            "source_payload_sha256": sha256_json(source_retrieval_payload),
            "selection_scope": deepcopy(retrieval_payload.get("selection_scope") or {}),
            "content_scope": deepcopy(retrieval_payload.get("content_scope") or {}),
            "payload": retrieval_payload,
            "class_policy": {
                "A": (
                    "Class A factual/numeric content comes from routed retrieval. Current river "
                    "status requires a timestamped authoritative observation; the local annual "
                    "table is labeled historical and cannot supply current or threshold claims."
                ),
                "B": "Class B curated knowledge is KG-only; this standalone run records empty KG if no node exists.",
                "C": "Class C guidance uses approved templates when KG guidance is empty.",
            },
        },
        "fact_packet": fact_packet,
        "narrative_contract": narrative_contract,
        "story_spec": story_spec,
        "completeness_audit": audit,
        "target_profile": target_profile,
        "handoff": {
            "next": "Phase 3 Step 3 framework match",
            "fact_packet_locked": True,
            "narrative_plan_verified": (
                (narrative_contract.get("validation") or {}).get("status") == "pass"
            ),
            "multi_agent_checker_used": False,
            "distance_note": (
                "Use Gower: standardized continuous subset plus native 0/1 binary subset. "
                "Do not z-score has_map, has_kpi, or has_footer."
            ),
        },
        "provenance": {
            "phase3_step1": step1_source,
            "layoutbank_feature_file": portable_path(layoutbank_feature_path),
            "hero_value": hero,
            "narrative_authority": narrative_contract.get("authority"),
            "narrative_model": narrative_contract.get("model"),
            "narrative_fallback_reason": narrative_fallback_reason,
            "chart_subtype_choice": chart_subtype_choice,
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build RiskScribe Phase 3 Step 2 story spec and target profile.")
    parser.add_argument("request", nargs="?", help="Raw request. Omit when --step1-json is provided.")
    parser.add_argument("--step1-json", help="Path to a Phase 3 Step 1 JSON artifact.")
    parser.add_argument("--use-llm-step1", action="store_true", help="Use LLM extractor if computing Step 1 inline.")
    parser.add_argument(
        "--no-llm-narrative",
        action="store_true",
        help="Use the verified deterministic narrative baseline instead of the single LLM planner.",
    )
    parser.add_argument("--narrative-model", default=DEFAULT_NARRATIVE_MODEL)
    parser.add_argument(
        "--strict-narrative",
        action="store_true",
        help="Fail instead of using the fact-safe baseline when LLM narrative generation fails.",
    )
    parser.add_argument("--no-retrieve-data", action="store_true", help="Skip live ClearVis DB retrieval.")
    parser.add_argument("--retrieval-limit", type=int, default=50)
    parser.add_argument(
        "--chart-subtype",
        default=None,
        help="Choose one subtype from the selector's eligible recommendations.",
    )
    parser.add_argument("--layoutbank-features", default=str(DEFAULT_LAYOUTBANK_FEATURES))
    parser.add_argument("--output", help="Optional JSON output path.")
    parser.add_argument("--stdout", action="store_true", help="Print JSON to stdout.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    step1_payload = load_json(Path(args.step1_json)) if args.step1_json else None
    payload = build_phase3_step2(
        step1_payload=step1_payload,
        raw_request=args.request,
        use_llm_step1=args.use_llm_step1,
        use_llm_narrative=not args.no_llm_narrative,
        narrative_model=args.narrative_model,
        allow_narrative_fallback=not args.strict_narrative,
        retrieve_data=not args.no_retrieve_data,
        retrieval_limit=max(1, args.retrieval_limit),
        chart_subtype_choice=args.chart_subtype,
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
