"""RiskScribe Phase 3 Step 1 entity parser.

Phase 3 Step 1 converts a raw user request into a validated
{topic, location, request_type, communication_intent} record. An LLM may
propose extracted fields, but every accepted field is checked against
controlled vocabularies, explicit request evidence, or the PostGIS county
gazetteer before the output is marked validated.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:
    from .data_retriever import connect_postgres, load_env_file, resolve_county
except ImportError:
    from data_retriever import connect_postgres, load_env_file, resolve_county

try:
    from .phase3_communication_intent import (
        extract_communication_intent,
        llm_intent_schema_instruction,
        validate_communication_intent,
    )
except ImportError:
    from phase3_communication_intent import (
        extract_communication_intent,
        llm_intent_schema_instruction,
        validate_communication_intent,
    )

try:
    from .paths import DATA_CATALOG_PATH, OUTPUTS_DIR, portable_path
except ImportError:
    from paths import DATA_CATALOG_PATH, OUTPUTS_DIR, portable_path


DEFAULT_OUTPUT_DIR = OUTPUTS_DIR
DEFAULT_DATA_CATALOG = DATA_CATALOG_PATH


STATE_ABBREVIATIONS = {
    "al": "AL",
    "ala": "AL",
    "alabama": "AL",
}


LOCATION_LEADING_COMMAND_WORDS = {
    "build",
    "chart",
    "compare",
    "create",
    "display",
    "give",
    "map",
    "me",
    "plot",
    "prepare",
    "present",
    "produce",
    "rank",
    "report",
    "show",
    "summarize",
}


TOPIC_VOCAB: dict[str, dict[str, Any]] = {
    "rainfall": {
        "label": "Rainfall",
        "aliases": [
            "rainfall",
            "rain",
            "precipitation",
            "precip",
            "heavy rainfall",
            "heavy rain",
            "storm rainfall",
            "expected precipitation",
        ],
    },
    "flooding": {
        "label": "Flooding",
        "aliases": [
            "flood",
            "floods",
            "flooding",
            "flood risk",
            "flood warning",
            "flash flood",
            "past floods",
            "flood history",
        ],
    },
    "land_cover": {
        "label": "Land Cover",
        "aliases": [
            "land cover",
            "land use",
            "land cover distribution",
            "land use share",
        ],
    },
    "river_stage": {
        "label": "River Stage",
        "aliases": [
            "river stage",
            "river gauge",
            "gauge status",
            "river level",
            "streamflow",
            "discharge",
            "stage",
        ],
    },
    "inundation": {
        "label": "Inundation",
        "aliases": [
            "inundation",
            "flood extent",
            "flood map",
            "flooded area",
            "depth",
        ],
    },
    "storm": {
        "label": "Storm",
        "aliases": [
            "storm",
            "severe weather",
            "thunderstorm",
            "tropical storm",
            "hurricane",
        ],
    },
    "social_vulnerability": {
        "label": "Social Vulnerability",
        "aliases": [
            "social vulnerability",
            "svi",
            "vulnerability indicator",
            "vulnerability indicators",
            "vulnerability measures",
            "vulnerability context",
        ],
    },
    "critical_infrastructure": {
        "label": "Critical Infrastructure",
        "aliases": [
            "critical infrastructure",
            "critical assets",
            "infrastructure assets",
            "infrastructure inventory",
            "facility inventory",
            "hospitals",
            "schools",
            "shelters",
            "utilities",
        ],
    },
}


REQUEST_TYPE_TEMPLATES: dict[str, dict[str, Any]] = {
    "warning": {
        "label": "Public Warning",
        "priority": 100,
        "aliases": [
            "warning",
            "warn",
            "alert",
            "public warning",
            "emergency warning",
            "protective action",
        ],
    },
    "risk_brief": {
        "label": "Risk Brief",
        "priority": 80,
        "aliases": [
            "brief",
            "risk brief",
            "public brief",
            "infographic",
            "show",
            "create",
            "display",
            "plot",
            "chart",
            "report",
            "present",
            "prepare",
            "build",
            "produce",
            "give me",
            "which",
            "how",
            "rank",
            "combine",
            "what does",
            "summarize",
            "summary",
            "overview",
            "distribution",
            "share",
            "percent of total area",
        ],
    },
    "status_update": {
        "label": "Status Update",
        "priority": 95,
        "aliases": [
            "current",
            "now",
            "today",
            "latest",
            "most recent",
            "newest",
            "status",
            "reading",
            "readings",
        ],
    },
    "forecast": {
        "label": "Forecast",
        "priority": 94,
        "aliases": [
            "forecast",
            "tomorrow",
            "expected",
            "prediction",
            "next",
            "future",
        ],
    },
    "history_report": {
        "label": "History Report",
        "priority": 90,
        "aliases": [
            "history",
            "historical",
            "past",
            "last year",
            "past year",
            "past 12 months",
            "over time",
            "trend",
            "trends",
        ],
    },
    "comparison": {
        "label": "Comparison",
        "priority": 85,
        "aliases": [
            "compare",
            "comparison",
            "versus",
            " vs ",
            "between",
        ],
    },
    "map_context": {
        "label": "Map Context",
        "priority": 83,
        "aliases": [
            "map",
            "spatial",
            "where",
            "nearby",
            "location context",
        ],
    },
}


CONTENT_POLICY = {
    "A": {
        "label": "Factual / numeric",
        "content": "values, thresholds, dates, place facts",
        "policy": "Database or KG only; never LLM-generated.",
    },
    "B": {
        "label": "Curated knowledge",
        "content": "impact pathways, threshold meanings",
        "policy": "Knowledge graph only.",
    },
    "C": {
        "label": "Generic guidance",
        "content": "protective actions",
        "policy": (
            "Prefer pre-approved template library; LLM only as flagged, non-numeric, "
            "non-place-specific fallback with deterministic blocklist checks."
        ),
    },
}


GazetteerLookup = Callable[[dict[str, Any]], dict[str, Any] | None]


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[_\-]+", " ", text)
    text = re.sub(r"[^a-z0-9\s]+", " ", text)
    return re.sub(r"\s+", " ", text)


def state_abbreviation(value: Any) -> str:
    clean = normalize_text(value)
    if not clean or clean == "unspecified":
        return "AL"
    return STATE_ABBREVIATIONS.get(clean, str(value).strip().upper())


def unique_dicts(items: list[dict[str, Any]], key_fields: tuple[str, ...]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, ...]] = set()
    output: list[dict[str, Any]] = []
    for item in items:
        key = tuple(normalize_text(item.get(field)) for field in key_fields)
        if key in seen:
            continue
        seen.add(key)
        output.append(item)
    return output


def extract_location_candidates(text: str, *, source: str = "keyword") -> list[dict[str, Any]]:
    locations: list[dict[str, Any]] = []
    county_list_pattern = re.compile(
        r"\b("
        r"(?:[A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)?\s*,\s*){2,}"
        r"(?:and\s+|&\s+)?"
        r"[A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)?"
        r")\s+Counties"
        r"(?:\s*,?\s*(Alabama|Ala\.?|AL)\b)?",
    )
    for match in county_list_pattern.finditer(text or ""):
        state = state_abbreviation(match.group(2) or "AL")
        county_names = []
        for value in re.split(
            r"\s*,\s*|\s+(?:and|&)\s+",
            match.group(1),
        ):
            county_name = re.sub(
                r"^(?:and|&)\s+",
                "",
                value.strip(),
                flags=re.IGNORECASE,
            )
            if county_name:
                county_names.append(county_name)
        for county_name in county_names:
            locations.append(
                {
                    "raw": county_name,
                    "type": "county",
                    "name": county_name,
                    "state": state,
                    "source": source,
                }
            )
    coordinated_counties = re.compile(
        r"\b([A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)*)\s+"
        r"(?:and|&|versus|vs\.?)\s+"
        r"([A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)*)\s+Count(?:y|ies)"
        r"(?:\s*,?\s*(Alabama|Ala\.?|AL)\b)?",
    )
    for match in coordinated_counties.finditer(text or ""):
        coordinated_names = [match.group(index).strip() for index in (1, 2)]
        if any(
            normalize_text(name) in STATE_ABBREVIATIONS
            or re.search(r"\bCount(?:y|ies)\b", name, flags=re.IGNORECASE)
            for name in coordinated_names
        ):
            continue
        state = state_abbreviation(match.group(3) or "AL")
        for county_name in coordinated_names:
            county_tokens = county_name.split()
            while (
                len(county_tokens) > 1
                and normalize_text(county_tokens[0]) in LOCATION_LEADING_COMMAND_WORDS
            ):
                county_tokens.pop(0)
            locations.append(
                {
                    "raw": county_name,
                    "type": "county",
                    "name": " ".join(county_tokens),
                    "state": state,
                    "source": source,
                }
            )
    county_pattern = re.compile(
        r"\b([A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)*)\s+County"
        r"(?:\s*,?\s*(Alabama|Ala\.?|AL)\b)?",
    )
    for match in county_pattern.finditer(text or ""):
        county_tokens = match.group(1).strip().split()
        while (
            len(county_tokens) > 1
            and normalize_text(county_tokens[0]) in LOCATION_LEADING_COMMAND_WORDS
        ):
            county_tokens.pop(0)
        county_name = " ".join(county_tokens)
        state = state_abbreviation(match.group(2) or "AL")
        locations.append(
            {
                "raw": match.group(0),
                "type": "county",
                "name": county_name,
                "state": state,
                "source": source,
            }
        )

    if not locations and re.search(r"\bMobile\b", text or "", flags=re.IGNORECASE):
        locations.append(
            {
                "raw": "Mobile",
                "type": "county",
                "name": "Mobile",
                "state": "AL",
                "source": source,
                "note": "Matched Mobile as an Alabama county shorthand.",
            }
        )
    return unique_dicts(locations, ("name", "state"))


def parse_llm_location(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, dict):
        raw = value.get("raw") or value.get("name") or value.get("county") or value.get("location")
        state = value.get("state") or value.get("state_abbr") or "AL"
        name = value.get("name") or value.get("county")
        if name:
            clean_name = str(name).replace(" County", "").strip()
            return [
                {
                    "raw": raw or name,
                    "type": "county",
                    "name": clean_name,
                    "state": state_abbreviation(state),
                    "source": "llm",
                }
            ]
        return extract_location_candidates(str(raw or ""), source="llm")
    if isinstance(value, list):
        output: list[dict[str, Any]] = []
        for item in value:
            output.extend(parse_llm_location(item))
        return unique_dicts(output, ("name", "state"))
    return extract_location_candidates(str(value), source="llm")


def alias_match(value: Any, aliases: list[str]) -> str | None:
    text = f" {normalize_text(value)} "
    for alias in sorted(aliases, key=len, reverse=True):
        alias_text = f" {normalize_text(alias)} "
        if alias_text in text:
            return alias
    return None


GENERIC_DATA_TARGET_TRIGGERS = {
    "distribution",
    "share",
    "percent",
    "current",
    "historical",
    "recent",
    "history",
    "trend",
    "status",
}


def load_data_catalog_targets(catalog_path: Path = DEFAULT_DATA_CATALOG) -> list[dict[str, Any]]:
    if not catalog_path.exists():
        return []
    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    return [target for target in payload.get("targets") or [] if isinstance(target, dict)]


def extract_requested_data_targets(raw_request: str) -> list[dict[str, Any]]:
    requested: list[dict[str, Any]] = []
    normalized_request = normalize_text(raw_request)
    for target in load_data_catalog_targets():
        if target.get("retrieval_kind") == "forecast" and not re.search(
            r"\b(?:forecast|predict|prediction|expected|projected|future|next|tomorrow)\b",
            normalized_request,
        ):
            continue
        triggers = [str(trigger) for trigger in target.get("action_triggers") or []]
        matched = [trigger for trigger in triggers if alias_match(raw_request, [trigger])]
        if not matched:
            continue
        specific = [
            trigger
            for trigger in matched
            if normalize_text(trigger) not in GENERIC_DATA_TARGET_TRIGGERS
        ]
        if not specific:
            continue
        requested.append(
            {
                "target_id": target.get("id"),
                "label": target.get("label"),
                "matched_triggers": matched,
                "source": "clearvis_data_catalog",
            }
        )
    return requested


def validate_topic(value: Any, raw_request: str) -> dict[str, Any] | None:
    candidates = [value, raw_request]
    for candidate in candidates:
        clean = normalize_text(candidate)
        if clean in TOPIC_VOCAB:
            return {
                "value": clean,
                "label": TOPIC_VOCAB[clean]["label"],
                "matched_alias": clean,
            }
        for topic, spec in TOPIC_VOCAB.items():
            matched_alias = alias_match(candidate, spec["aliases"])
            if matched_alias:
                return {
                    "value": topic,
                    "label": spec["label"],
                    "matched_alias": matched_alias,
                }
    return None


def validate_request_type(value: Any, raw_request: str) -> dict[str, Any] | None:
    scored: list[dict[str, Any]] = []
    normalized_request = normalize_text(raw_request)
    status_update_supported = not normalized_request or bool(
        re.search(
            r"\b(?:current|currently|now|today|latest|most recent|newest|"
            r"status update|river status|gauge status|flood status)\b|"
            r"\bstatus (?:of|for) (?:the )?(?:river|gauge|flood|storm)\b",
            normalized_request,
        )
    )
    candidates = [value, raw_request]
    for candidate in candidates:
        clean = normalize_text(candidate)
        if clean in REQUEST_TYPE_TEMPLATES:
            spec = REQUEST_TYPE_TEMPLATES[clean]
            if clean != "status_update" or status_update_supported:
                scored.append(
                    {
                        "value": clean,
                        "label": spec["label"],
                        "matched_alias": clean,
                        "score": spec["priority"] + 10,
                    }
                )
        for request_type, spec in REQUEST_TYPE_TEMPLATES.items():
            matched_alias = alias_match(candidate, spec["aliases"])
            if matched_alias:
                if request_type == "status_update" and not status_update_supported:
                    continue
                scored.append(
                    {
                        "value": request_type,
                        "label": spec["label"],
                        "matched_alias": matched_alias,
                        "score": spec["priority"],
                    }
                )
    if not scored:
        return None
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[0]


def deterministic_extract(raw_request: str) -> dict[str, Any]:
    topic = validate_topic(None, raw_request)
    request_type = validate_request_type(None, raw_request)
    return {
        "topic": topic["value"] if topic else None,
        "location": extract_location_candidates(raw_request, source="keyword"),
        "request_type": request_type["value"] if request_type else None,
        "requested_data_targets": extract_requested_data_targets(raw_request),
        "communication_intent": extract_communication_intent(raw_request),
        "method": "keyword",
    }


def phase3_llm_system_prompt() -> str:
    return (
        "You are a constrained extractor for RiskScribe Phase 3 Step 1. "
        "Extract only fields explicitly supported by the user text. Return only JSON with "
        "this shape: {\"topic\":\"raw hazard phrase or null\","
        "\"location\":\"raw county/place phrase or null\","
        "\"request_type\":\"raw request/template phrase or null\","
        + llm_intent_schema_instruction()
        + "}. "
        "Communication intent controls later emphasis; it is not factual evidence. "
        "Include only values explicitly supported by the request. "
        "Do not select charts, data targets, layout frameworks, or guidance text."
    )


def call_llm_extractor(raw_request: str, model: str | None) -> dict[str, Any]:
    load_env_file()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("openai package is not installed") from exc

    selected_model = model or os.getenv(
        "CLEARVIS_PHASE3_STEP1_MODEL",
        os.getenv("CLEARVIS_STEP1_OPENAI_MODEL", os.getenv("STYLE_OPENAI_MODEL", "gpt-4o-mini")),
    )
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model=selected_model,
        temperature=0,
        messages=[
            {"role": "system", "content": phase3_llm_system_prompt()},
            {"role": "user", "content": raw_request},
        ],
        response_format={"type": "json_object"},
    )
    payload = json.loads(response.choices[0].message.content or "{}")
    payload["method"] = "llm"
    payload["model"] = selected_model
    return payload


def canonical_location(candidate: dict[str, Any], resolved: dict[str, Any] | None) -> dict[str, Any]:
    if resolved:
        return {
            "raw": candidate.get("raw"),
            "type": "county",
            "name": resolved.get("county") or candidate.get("name"),
            "state": resolved.get("state") or candidate.get("state"),
            "state_abbr": resolved.get("state_abbr") or candidate.get("state"),
            "fips_county_code": resolved.get("fips_county_code"),
            "area_sqmi": resolved.get("area_sqmi"),
            "centroid_latitude": resolved.get("centroid_latitude"),
            "centroid_longitude": resolved.get("centroid_longitude"),
        }
    return {
        "raw": candidate.get("raw"),
        "type": "county",
        "name": candidate.get("name"),
        "state_abbr": candidate.get("state"),
    }


def validate_locations(
    candidates: list[dict[str, Any]],
    *,
    gazetteer_lookup: GazetteerLookup | None,
    require_gazetteer: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accepted: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    for candidate in unique_dicts(candidates, ("name", "state")):
        resolved = gazetteer_lookup(candidate) if gazetteer_lookup else None
        ok = bool(resolved) or not require_gazetteer
        attempts.append(
            {
                "candidate": candidate,
                "status": "validated" if ok else "not_in_gazetteer",
                "gazetteer": "flai.tclcounties" if require_gazetteer else "not_required",
                "resolved": canonical_location(candidate, resolved) if ok else None,
            }
        )
        if ok:
            accepted.append(canonical_location(candidate, resolved))
    return accepted, attempts


def default_gazetteer_lookup() -> tuple[GazetteerLookup, Any]:
    conn = connect_postgres()

    def lookup(candidate: dict[str, Any]) -> dict[str, Any] | None:
        return resolve_county(conn, {"locations": [candidate]})

    return lookup, conn


def validation_summary(
    *,
    field: str,
    status: str,
    source: str | None,
    value: Any,
    evidence: Any,
    controlled_vocabulary: str | None = None,
) -> dict[str, Any]:
    payload = {
        "field": field,
        "status": status,
        "source": source,
        "value": value,
        "evidence": evidence,
    }
    if controlled_vocabulary:
        payload["controlled_vocabulary"] = controlled_vocabulary
    return payload


def build_phase3_step1(
    raw_request: str,
    *,
    use_llm: bool,
    model: str | None = None,
    require_gazetteer: bool = True,
    allow_llm_fallback: bool = True,
    gazetteer_lookup: GazetteerLookup | None = None,
    llm_payload_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not raw_request or not raw_request.strip():
        raise ValueError("raw_request is required")

    env_path = load_env_file()
    fallback = deterministic_extract(raw_request)
    llm_payload: dict[str, Any] | None = None
    llm_error = None
    if use_llm:
        try:
            llm_payload = llm_payload_override or call_llm_extractor(raw_request, model=model)
        except Exception as exc:
            if not allow_llm_fallback:
                raise
            llm_error = str(exc)

    conn = None
    if require_gazetteer and gazetteer_lookup is None:
        lookup, conn = default_gazetteer_lookup()
        gazetteer_lookup = lookup

    try:
        topic_sources = []
        if llm_payload:
            topic_sources.append(("llm", llm_payload.get("topic")))
        topic_sources.append(("keyword", fallback.get("topic")))
        topic_validation = None
        for source, candidate in topic_sources:
            topic_validation = validate_topic(candidate, raw_request if source == "keyword" else "")
            if topic_validation:
                topic_validation["source"] = source
                break

        request_sources = []
        if llm_payload:
            request_sources.append(("llm", llm_payload.get("request_type")))
        request_sources.append(("keyword", fallback.get("request_type")))
        request_validation = None
        for source, candidate in request_sources:
            request_validation = validate_request_type(candidate, raw_request)
            if request_validation:
                request_validation["source"] = source
                break

        location_candidates: list[dict[str, Any]] = []
        if llm_payload:
            location_candidates.extend(parse_llm_location(llm_payload.get("location")))
        location_candidates.extend(fallback.get("location") or [])
        locations, location_attempts = validate_locations(
            location_candidates,
            gazetteer_lookup=gazetteer_lookup,
            require_gazetteer=require_gazetteer,
        )
    finally:
        if conn is not None:
            with closing(conn):
                pass

    communication_intent = validate_communication_intent(
        (llm_payload or {}).get("communication_intent"),
        raw_request,
    )
    record = {
        "topic": topic_validation["value"] if topic_validation else None,
        "location": locations[0] if locations else None,
        "request_type": request_validation["value"] if request_validation else None,
        "communication_intent": communication_intent,
    }
    if len(locations) > 1:
        record["additional_locations"] = locations[1:]

    blockers = []
    if not record["topic"]:
        blockers.append("missing_or_invalid_topic")
    if not record["location"]:
        blockers.append("missing_or_unvalidated_location")
    if not record["request_type"]:
        blockers.append("missing_or_invalid_request_type")

    status = "validated" if not blockers else "needs_clarification"
    return {
        "pipeline": "riskscribe_phase3_step1_entity_parser",
        "version": "0.2.0",
        "generated_at": now_utc(),
        "raw_request": raw_request,
        "status": status,
        "record": record,
        "blockers": blockers,
        "llm": {
            "requested": use_llm,
            "used": bool(llm_payload and llm_payload.get("method") == "llm"),
            "model": (llm_payload or {}).get("model"),
            "error": llm_error,
            "role": "extractor_only",
            "fallback_allowed": allow_llm_fallback,
        },
        "candidates": {
            "llm": {
                "topic": (llm_payload or {}).get("topic"),
                "location": (llm_payload or {}).get("location"),
                "request_type": (llm_payload or {}).get("request_type"),
                "communication_intent": (llm_payload or {}).get(
                    "communication_intent"
                ),
            }
            if llm_payload
            else None,
            "keyword": fallback,
        },
        "supporting_data_targets": fallback.get("requested_data_targets") or [],
        "validation": {
            "topic": validation_summary(
                field="topic",
                status="validated" if topic_validation else "failed",
                source=(topic_validation or {}).get("source"),
                value=record["topic"],
                evidence=(topic_validation or {}).get("matched_alias"),
                controlled_vocabulary="phase3_topic_context_v1",
            ),
            "location": validation_summary(
                field="location",
                status="validated" if locations else "failed",
                source=(location_candidates[0] or {}).get("source") if location_candidates else None,
                value=record["location"],
                evidence=location_attempts,
                controlled_vocabulary="postgis_gazetteer_flai_tclcounties"
                if require_gazetteer
                else "regex_county_pattern",
            ),
            "request_type": validation_summary(
                field="request_type",
                status="validated" if request_validation else "failed",
                source=(request_validation or {}).get("source"),
                value=record["request_type"],
                evidence=(request_validation or {}).get("matched_alias"),
                controlled_vocabulary="phase3_request_type_template_v1",
            ),
            "communication_intent": validation_summary(
                field="communication_intent",
                status="validated",
                source=communication_intent.get("method"),
                value={
                    key: communication_intent.get(key) or []
                    for key in (
                        "audiences",
                        "communication_goals",
                        "analytical_focus",
                        "guidance_topics",
                        "svi_themes",
                        "presentation",
                    )
                },
                evidence=communication_intent.get("evidence") or [],
                controlled_vocabulary="riskscribe_communication_intent_v1",
            ),
        },
        "content_policy": CONTENT_POLICY,
        "next_step": {
            "ready_for_phase3_step2": status == "validated",
            "handoff_note": (
                "Pass the validated record plus retrieved Class A/B/C content into Phase 3 Step 2 "
                "to assemble the story-spec target profile."
            ),
        },
        "determinism_note": (
            "LLM extraction is constrained and schema-validated, but not claimed deterministic. "
            "Downstream selection is deterministic given this validated record."
        ),
        "provenance": {
            "env_file_loaded": portable_path(env_path) if env_path else None,
            "location_validation": "PostGIS flai.tclcounties"
            if require_gazetteer
            else "regex only; gazetteer validation disabled",
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run RiskScribe Phase 3 Step 1 entity parsing.")
    parser.add_argument("request", help="Raw user request string.")
    llm_group = parser.add_mutually_exclusive_group()
    llm_group.add_argument("--use-llm", action="store_true", help="Use OpenAI as extractor.")
    llm_group.add_argument("--no-llm", action="store_true", help="Use deterministic keyword extraction only.")
    parser.add_argument("--model", help="Optional OpenAI model for extraction.")
    parser.add_argument(
        "--no-gazetteer",
        action="store_true",
        help="Skip PostGIS gazetteer validation for offline smoke tests.",
    )
    parser.add_argument(
        "--fail-on-llm-error",
        action="store_true",
        help="Fail instead of falling back to keyword extraction if the LLM call fails.",
    )
    parser.add_argument("--output", help="Optional JSON output path.")
    parser.add_argument("--stdout", action="store_true", help="Print JSON to stdout.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    load_env_file()
    use_llm = args.use_llm or (not args.no_llm and bool(os.getenv("OPENAI_API_KEY")))
    payload = build_phase3_step1(
        args.request,
        use_llm=use_llm,
        model=args.model,
        require_gazetteer=not args.no_gazetteer,
        allow_llm_fallback=not args.fail_on_llm_error,
    )
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.stdout or not args.output:
        print(text)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
