"""Standalone ClearVis Step 1 intake and retrieval router.

This module stops before rendering. It turns a user requirement into action
words, a validated data-retrieval plan, the 10-field data-shape signature, and
the deterministic IGenBench chart category/subtype candidates that later
pipeline stages can use for chart/framework compatibility.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .data_retriever import retrieve_data_for_plan
except ImportError:
    from data_retriever import retrieve_data_for_plan

try:
    from .paths import DATA_CATALOG_PATH, OUTPUTS_DIR, PACKAGE_DIR, portable_path
except ImportError:
    from paths import DATA_CATALOG_PATH, OUTPUTS_DIR, PACKAGE_DIR, portable_path


CATALOG_PATH = DATA_CATALOG_PATH
DEFAULT_OUTPUT_DIR = OUTPUTS_DIR


SIGNATURE_FIELDS: list[dict[str, str]] = [
    {
        "field": "temporal",
        "question": "Is there a time / date / year axis?",
    },
    {
        "field": "part_to_whole",
        "question": "Do values represent shares of one total?",
    },
    {
        "field": "n_series",
        "question": "How many data series / groups are compared?",
    },
    {
        "field": "n_categories",
        "question": "Cardinality of the main categorical axis: few or many?",
    },
    {
        "field": "reference_cmp",
        "question": "Are values measured against a baseline / target / before-after comparison?",
    },
    {
        "field": "two_quantitative",
        "question": "Are there two numeric variables to relate?",
    },
    {
        "field": "flow",
        "question": "Is it a transfer source-to-target between nodes or stages?",
    },
    {
        "field": "hierarchical",
        "question": "Are categories nested inside categories?",
    },
    {
        "field": "spatial",
        "question": "Is it geographic?",
    },
    {
        "field": "single_value",
        "question": "Is it one headline number rather than a distribution?",
    },
]

SIGNATURE_FIELD_NAMES = tuple(item["field"] for item in SIGNATURE_FIELDS)
TEMPORAL_RECORD_FIELDS = {
    "date",
    "time",
    "timestamp",
    "year",
    "release_year",
    "month",
    "forecast_time",
    "observed_at",
    "observation_period",
    "event_date",
}
RETRIEVED_SHAPE_PRECEDENCE_POLICY = (
    "retrieved_instance_over_catalog_when_records_exist_v1"
)


IGENBENCH_CATEGORIES: list[dict[str, Any]] = [
    {
        "id": "composition",
        "number": 1,
        "label": "Composition",
        "signature_rule": "part_to_whole = yes",
        "subtypes": [
            {
                "name": "Pie Chart",
                "fit": "Few parts, simple shares of a single total.",
            },
            {
                "name": "Donut Chart",
                "fit": "Same as pie, with center space reserved for a total or label.",
            },
            {
                "name": "Semicircle Donut",
                "fit": "A single proportion or gauge-like read.",
            },
            {
                "name": "Stacked Bar",
                "fit": "Parts of a total in one or a few bars.",
            },
            {
                "name": "Treemap",
                "fit": "Many parts shown as nested or hierarchical rectangles.",
            },
            {
                "name": "Voronoi Treemap",
                "fit": "Many parts as organic or irregular area packing.",
            },
            {
                "name": "Waffle Chart",
                "fit": "A proportion shown as a grid of unit squares.",
            },
            {
                "name": "Proportional Area",
                "fit": "Relative magnitudes shown by scaled shapes or circles.",
            },
        ],
    },
    {
        "id": "categorical_comparison",
        "number": 2,
        "label": "Categorical Comparison",
        "signature_rule": "temporal = no; compare magnitudes",
        "subtypes": [
            {
                "name": "Vertical Bar",
                "fit": "Few categories, one value each, short labels.",
            },
            {
                "name": "Horizontal Bar",
                "fit": "Many categories or long labels, one value each.",
            },
            {
                "name": "Grouped Bar",
                "fit": "Several sub-series per category.",
            },
            {
                "name": "Lollipop Chart",
                "fit": "One value per category with a minimal-ink look.",
            },
            {
                "name": "Radar Chart",
                "fit": "One or few items rated across three or more quantitative axes.",
            },
            {
                "name": "Pictorial Chart",
                "fit": "Magnitudes encoded as repeated icons.",
            },
            {
                "name": "Dot Chart",
                "fit": "One value per category shown as position-encoded points.",
            },
        ],
    },
    {
        "id": "trend_evolution",
        "number": 3,
        "label": "Trend & Evolution",
        "signature_rule": "temporal = yes",
        "subtypes": [
            {
                "name": "Line Graph",
                "fit": "Continuous value over time, one or more series.",
            },
            {
                "name": "Stepped Line",
                "fit": "Value changes in discrete steps and holds between them.",
            },
            {
                "name": "Area Chart",
                "fit": "Single series over time emphasizing magnitude or accumulation.",
            },
            {
                "name": "Layered Area",
                "fit": "Several time series overlaid with translucent areas.",
            },
            {
                "name": "Stacked Area",
                "fit": "Several time series over time summing to a total.",
            },
            {
                "name": "Bump Chart",
                "fit": "Rank positions changing over time.",
            },
        ],
    },
    {
        "id": "deviation_gap",
        "number": 4,
        "label": "Deviation & Gap",
        "signature_rule": "reference_cmp = yes",
        "subtypes": [
            {
                "name": "Diverging Bar",
                "fit": "Values above or below a baseline.",
            },
            {
                "name": "Pyramid Chart",
                "fit": "Two opposing distributions by category.",
            },
            {
                "name": "Dumbbell Plot",
                "fit": "Two states or time-points per category.",
            },
            {
                "name": "Slope Chart",
                "fit": "Change between exactly two time points per item.",
            },
            {
                "name": "Span Chart",
                "fit": "Minimum and maximum range per category.",
            },
        ],
    },
    {
        "id": "correlation_flow",
        "number": 5,
        "label": "Correlation & Flow",
        "signature_rule": "two_quantitative = yes or flow = yes",
        "subtypes": [
            {
                "name": "Bubble Chart",
                "fit": "Two quantitative variables plus an optional size encoding.",
            },
            {
                "name": "Heatmap",
                "fit": "A value across two categorical dimensions, color-encoded.",
            },
            {
                "name": "Alluvial Diagram",
                "fit": "Flows or transfers between categories or stages.",
            },
        ],
    },
    {
        "id": "bonus",
        "number": 6,
        "label": "Bonus",
        "signature_rule": "several distinct datasets or relationships",
        "subtypes": [
            {
                "name": "Multi-panel",
                "fit": "Several distinct datasets or relationships combined in one infographic.",
            },
        ],
    },
]


SPATIAL_SLOT_RETRIEVAL_KINDS = {
    "terrain_context",
    "spatial_hazard_layer",
    "spatial_asset_inventory",
}


ACTION_RULES: list[tuple[str, str, str]] = [
    ("show", "task", r"\bshow\b|\bdisplay\b|\bvisuali[sz]e\b|\bmake\b|\bbuild\b|\bgenerate\b"),
    ("compare", "operation", r"\bcompare\b|\bversus\b|\bvs\b|\brank\b|\branking\b|\bagainst\b"),
    ("trend", "operation", r"\btrend\b|\bover time\b|\bchange\b|\bpattern\b|\btimeline\b"),
    ("forecast", "time", r"\bforecast\b|\bpredict(?:ion)?\b|\bexpected\b|\bprojected\b|\bnext\b|\bfuture\b|\btomorrow\b"),
    ("history", "time", r"\bhistory\b|\bhistorical\b|\bpast\b|\brecord\b|\bevents?\b"),
    ("current_status", "time", r"\bcurrent\b|\bnow\b|\btoday\b|\blatest\b|\breal[- ]?time\b"),
    ("distribution", "shape", r"\bdistribution\b|\bshare\b|\bpercent(?:age)?\b|\bcomposition\b|\bpart[- ]?to[- ]?whole\b"),
    ("map", "shape", r"\bmap\b|\bwhere\b|\blocation\b|\bspatial\b|\bgeographic\b|\bnear\b|\bnearby\b"),
    ("alert", "rhetoric", r"\balert\b|\bwarning\b|\burgent\b|\brisk\b|\bdanger\b|\bthreshold\b"),
    ("prepare", "audience_action", r"\bprepare\b|\bpreparedness\b|\baction\b|\bactions\b|\bresidents?\b|\bpublic\b"),
]


TIME_RULES: list[tuple[str, str]] = [
    ("forecast", r"\bforecast\b|\bpredict(?:ion)?\b|\bexpected\b|\bprojected\b|\bnext\b|\bfuture\b|\btomorrow\b"),
    ("current", r"\bcurrent\b|\bnow\b|\btoday\b|\blatest\b|\breal[- ]?time\b"),
    ("recent", r"\brecent\b|\blast\s+\d+\s+(?:hour|day|week|month|year)s?\b"),
    ("historical", r"\bhistory\b|\bhistorical\b|\bpast\b|\brecord\b|\bprevious\b"),
]


HAZARD_RULES: list[tuple[str, str]] = [
    ("flood", r"\bflood(?:ing)?\b|\binundation\b"),
    ("rainfall", r"\brain(?:fall)?\b|\bprecipitation\b"),
    ("river", r"\briver\b|\bgauge\b|\bstreamflow\b|\bdischarge\b|\bstage\b"),
]


AUDIENCE_RULES: list[tuple[str, str]] = [
    ("residents", r"\bresidents?\b|\bfamilies\b|\bhouseholds\b"),
    ("general_public", r"\bpublic\b|\bcommunity\b"),
    ("emergency_managers", r"\bemergency managers?\b|\bresponse\b|\bplanners?\b"),
    ("technical_experts", r"\bhydrologists?\b|\bengineers?\b|\bexperts?\b"),
]


@dataclass
class TargetScore:
    target: dict[str, Any]
    score: float
    trigger_words: list[str]
    reasons: list[str]


def load_env_file(start_dir: Path = PACKAGE_DIR) -> Path | None:
    """Load simple KEY=VALUE pairs from ClearVis or parent .env files."""

    candidates = [start_dir / ".env"]
    candidates.extend(parent / ".env" for parent in [start_dir, *start_dir.parents])
    for env_path in candidates:
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        return env_path
    return None


def load_catalog(path: Path = CATALOG_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


def unique_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        clean = value.strip()
        if clean and clean not in seen:
            seen.add(clean)
            output.append(clean)
    return output


def regex_matches(text: str, rules: list[tuple[str, str]]) -> list[str]:
    return [label for label, pattern in rules if re.search(pattern, text, flags=re.IGNORECASE)]


def extract_locations(prompt: str) -> list[dict[str, str]]:
    locations: list[dict[str, str]] = []
    coordinated_counties = re.compile(
        r"\b([A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)*)\s+"
        r"(?:and|&|versus|vs\.?)\s+"
        r"([A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)*)\s+Count(?:y|ies)"
        r"(?:\s*,?\s*(Alabama|Ala\.?|AL)\b)?",
    )
    for match in coordinated_counties.finditer(prompt):
        coordinated_names = [match.group(index).strip() for index in (1, 2)]
        if any(
            name.lower() in {"al", "ala", "alabama"}
            or re.search(r"\bCount(?:y|ies)\b", name, flags=re.IGNORECASE)
            for name in coordinated_names
        ):
            continue
        state = (match.group(3) or "Alabama").strip()
        for county_name in coordinated_names:
            locations.append(
                {
                    "raw": county_name,
                    "type": "county",
                    "name": county_name,
                    "state": state,
                }
            )
    county_pattern = re.compile(
        r"\b([A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*)*)\s+County(?:,\s*([A-Z]{2}|[A-Za-z]+))?",
    )
    for match in county_pattern.finditer(prompt):
        county = match.group(1).strip()
        state = (match.group(2) or "").strip()
        locations.append(
            {
                "raw": match.group(0),
                "type": "county",
                "name": county,
                "state": state or "unspecified",
            }
        )

    if not locations:
        mobile_match = re.search(r"\bMobile\b", prompt)
        if mobile_match:
            locations.append(
                {
                    "raw": "Mobile",
                    "type": "county",
                    "name": "Mobile",
                    "state": "Alabama",
                }
            )
    unique_locations: list[dict[str, str]] = []
    seen_locations: set[tuple[str, str]] = set()
    for location in locations:
        key = (
            normalize_text(location.get("name") or ""),
            normalize_text(location.get("state") or ""),
        )
        if key in seen_locations:
            continue
        seen_locations.add(key)
        unique_locations.append(location)
    return unique_locations


def extract_years(prompt: str) -> list[int]:
    years = []
    for match in re.finditer(r"\b(19\d{2}|20\d{2})\b", prompt):
        year = int(match.group(1))
        if 1900 <= year <= 2100:
            years.append(year)
    output: list[int] = []
    seen: set[int] = set()
    for year in years:
        if year not in seen:
            output.append(year)
            seen.add(year)
    return output


def extract_time_context(prompt: str) -> dict[str, Any]:
    normalized = normalize_text(prompt)
    buckets = regex_matches(normalized, TIME_RULES)
    years = extract_years(prompt)
    if years and "historical" not in buckets:
        buckets.append("historical")
    if len(buckets) > 1:
        bucket = "mixed"
    elif buckets:
        bucket = buckets[0]
    else:
        bucket = "unspecified"
    return {
        "bucket": bucket,
        "signals": unique_preserve_order(buckets),
        "years": years,
        "relative_window": extract_relative_time_window(normalized),
    }


def extract_relative_time_window(normalized_prompt: str) -> str | None:
    match = re.search(r"\blast\s+(\d+)\s+(hour|day|week|month|year)s?\b", normalized_prompt)
    if match:
        return f"last {match.group(1)} {match.group(2)}(s)"
    match = re.search(r"\bnext\s+(\d+)\s+(hour|day|week|month|year)s?\b", normalized_prompt)
    if match:
        return f"next {match.group(1)} {match.group(2)}(s)"
    return None


def extract_action_words(prompt: str) -> list[dict[str, Any]]:
    normalized = normalize_text(prompt)
    action_words = []
    for word, kind, pattern in ACTION_RULES:
        match = re.search(pattern, normalized, flags=re.IGNORECASE)
        if match:
            action_words.append(
                {
                    "word": word,
                    "kind": kind,
                    "evidence": match.group(0),
                    "source": "heuristic",
                    "confidence": 0.75,
                }
            )
    if not action_words:
        action_words.append(
            {
                "word": "show",
                "kind": "task",
                "evidence": "default visual request",
                "source": "heuristic_default",
                "confidence": 0.35,
            }
        )
    return action_words


def score_targets(
    prompt: str,
    catalog: dict[str, Any],
    time_context: dict[str, Any],
    max_targets: int,
) -> list[TargetScore]:
    normalized = normalize_text(prompt)
    time_signals = set(time_context.get("signals") or [])
    scores: list[TargetScore] = []

    for target in catalog["targets"]:
        score = 0.0
        trigger_words: list[str] = []
        matched_target_triggers: list[str] = []
        reasons: list[str] = []
        for trigger in target.get("action_triggers", []):
            pattern = rf"\b{re.escape(trigger.lower())}\b"
            if re.search(pattern, normalized):
                score += 2.0 if " " in trigger else 1.0
                trigger_words.append(trigger)
                matched_target_triggers.append(trigger)
        if trigger_words:
            reasons.append("matched user action/topic words")

        target_time = set(target.get("time_triggers") or [])
        overlap = sorted(time_signals.intersection(target_time))
        if overlap:
            score += 1.25
            trigger_words.extend(overlap)
            reasons.append("matched requested time scope")

        if "flood" in normalized and "flood" in " ".join(target.get("action_triggers", [])):
            score += 0.5
        if "map" in normalized and target.get("shape", {}).get("spatial"):
            score += 0.75
            reasons.append("map/spatial request matched spatial target")
        if "compare" in normalized and target.get("shape", {}).get("reference_cmp"):
            score += 0.5
            reasons.append("comparison request matched comparable target")

        if target.get("retrieval_kind") == "forecast" and not forecast_requested(
            normalized,
            time_signals,
            matched_target_triggers,
        ):
            continue
        if target.get("retrieval_kind") in {
            "historical_observation",
            "historical_event_record",
            "historical_sensor_series",
        } and not historical_context_requested(time_signals, target_time, matched_target_triggers):
            continue
        if target.get("retrieval_kind") == "current_sensor_status" and not current_status_requested(
            time_signals,
            matched_target_triggers,
        ):
            continue

        if score > 0 and matched_target_triggers:
            scores.append(
                TargetScore(
                    target=target,
                    score=round(score, 3),
                    trigger_words=unique_preserve_order(trigger_words),
                    reasons=unique_preserve_order(reasons),
                )
            )

    scores.sort(key=lambda item: (-item.score, item.target["id"]))
    if scores:
        return scores[:max_targets]

    fallback_ids = ["flood_history", "precipitation_history"]
    fallback = []
    by_id = {target["id"]: target for target in catalog["targets"]}
    for target_id in fallback_ids:
        fallback.append(
            TargetScore(
                target=by_id[target_id],
                score=0.1,
                trigger_words=["fallback"],
                reasons=["no explicit target matched; using flood-risk starter context"],
            )
        )
    return fallback[:max_targets]


def forecast_requested(
    normalized_prompt: str,
    time_signals: set[str],
    matched_target_triggers: list[str],
) -> bool:
    if "forecast" in time_signals:
        return True
    forecast_trigger_words = {
        "forecast",
        "prediction",
        "predict",
        "expected",
        "projected",
        "future",
        "next",
        "tomorrow",
    }
    if any(trigger in forecast_trigger_words for trigger in matched_target_triggers):
        return True
    return bool(
        re.search(
            r"\bforecast\b|\bpredict(?:ion)?\b|\bexpected\b|\bprojected\b|\bnext\b|\bfuture\b|\btomorrow\b",
            normalized_prompt,
        )
    )


def historical_context_requested(
    time_signals: set[str],
    target_time: set[str],
    matched_target_triggers: list[str],
) -> bool:
    if not time_signals:
        return True
    if time_signals.intersection(target_time):
        return True
    historical_words = {
        "history",
        "historical",
        "recent",
        "past",
        "record",
        "observed",
        "event",
        "events",
        "flood history",
        "historical flood",
        "past flood",
        "gauge history",
        "river history",
        "streamflow history",
        "discharge history",
        "stage history",
        "river level history",
    }
    return any(trigger in historical_words for trigger in matched_target_triggers)


def current_status_requested(
    time_signals: set[str],
    matched_target_triggers: list[str],
) -> bool:
    if not time_signals or time_signals.intersection({"current", "recent"}):
        return True
    status_words = {
        "current",
        "now",
        "today",
        "threshold",
        "alert",
        "gauge",
        "river gauge",
        "river level",
        "stage",
    }
    return any(trigger in status_words for trigger in matched_target_triggers)


def heuristic_intake(prompt: str, catalog: dict[str, Any], max_targets: int) -> dict[str, Any]:
    time_context = extract_time_context(prompt)
    scored = score_targets(prompt, catalog, time_context, max_targets)
    action_words = add_retrieval_action_words(extract_action_words(prompt), scored)
    hazards = regex_matches(prompt, HAZARD_RULES)
    audience = regex_matches(prompt, AUDIENCE_RULES) or ["general_public"]
    return {
        "method": "heuristic",
        "action_words": action_words,
        "time_context": time_context,
        "entities": {
            "locations": extract_locations(prompt),
            "hazards": unique_preserve_order(hazards),
            "audience": unique_preserve_order(audience),
        },
        "retrieval_targets": [
            {
                "id": item.target["id"],
                "priority": index,
                "score": item.score,
                "trigger_words": item.trigger_words,
                "reason": "; ".join(item.reasons),
            }
            for index, item in enumerate(scored, start=1)
        ],
    }


def add_retrieval_action_words(
    action_words: list[dict[str, Any]],
    scored_targets: list[TargetScore],
) -> list[dict[str, Any]]:
    output = list(action_words)
    existing = {str(item.get("word", "")).strip().lower() for item in output}
    for item in scored_targets:
        for trigger in item.trigger_words:
            normalized = trigger.strip().lower().replace(" ", "_").replace("-", "_")
            if not normalized or normalized in existing or normalized in {"recent", "historical", "current", "forecast"}:
                continue
            output.append(
                {
                    "word": normalized,
                    "kind": "retrieval_trigger",
                    "evidence": trigger,
                    "source": "heuristic_catalog",
                    "confidence": min(0.95, 0.55 + (item.score / 10)),
                }
            )
            existing.add(normalized)
    return output


def llm_system_prompt(catalog: dict[str, Any]) -> str:
    allowed_targets = [
        {
            "id": target["id"],
            "label": target["label"],
            "description": target["description"],
            "action_triggers": target["action_triggers"],
            "time_triggers": target["time_triggers"],
        }
        for target in catalog["targets"]
    ]
    return (
        "You are ClearVis Step 1. Convert a user infographic requirement into "
        "bounded action words and allowed retrieval targets. Do not invent data "
        "sources. Use only the allowed target ids. Return only JSON with this "
        "shape: {\"action_words\":[{\"word\":\"...\",\"kind\":\"task|operation|time|shape|topic|audience_action\","
        "\"evidence\":\"short quote\",\"confidence\":0.0}],\"time_context\":{\"bucket\":\"historical|recent|current|forecast|mixed|unspecified\","
        "\"signals\":[\"...\"],\"years\":[2024],\"relative_window\":null},"
        "\"entities\":{\"locations\":[{\"raw\":\"...\",\"type\":\"county|state|place\",\"name\":\"...\",\"state\":\"...\"}],"
        "\"hazards\":[\"...\"],\"audience\":[\"...\"]},"
        "\"retrieval_targets\":[{\"id\":\"allowed_id\",\"priority\":1,\"trigger_words\":[\"...\"],\"reason\":\"...\"}]}. "
        f"Allowed targets: {json.dumps(allowed_targets, ensure_ascii=False)}"
    )


def call_llm_intake(
    prompt: str,
    catalog: dict[str, Any],
    model: str | None,
) -> dict[str, Any]:
    load_env_file()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("openai package is not installed") from exc

    selected_model = model or os.getenv(
        "CLEARVIS_STEP1_OPENAI_MODEL",
        os.getenv("STYLE_OPENAI_MODEL", "gpt-4o-mini"),
    )
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model=selected_model,
        temperature=0.1,
        messages=[
            {"role": "system", "content": llm_system_prompt(catalog)},
            {"role": "user", "content": prompt},
        ],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content or "{}"
    payload = json.loads(content)
    payload["method"] = "llm"
    payload["model"] = selected_model
    return payload


def validate_llm_intake(
    payload: dict[str, Any],
    heuristic: dict[str, Any],
    catalog: dict[str, Any],
    max_targets: int,
) -> dict[str, Any]:
    allowed_ids = {target["id"] for target in catalog["targets"]}
    action_words = payload.get("action_words")
    if not isinstance(action_words, list) or not action_words:
        action_words = heuristic["action_words"]
    clean_actions = []
    for item in action_words:
        if not isinstance(item, dict):
            continue
        word = str(item.get("word", "")).strip().lower().replace(" ", "_")
        if not word:
            continue
        clean_actions.append(
            {
                "word": word[:48],
                "kind": str(item.get("kind") or "topic")[:32],
                "evidence": str(item.get("evidence") or "")[:120],
                "source": "llm" if payload.get("method") == "llm" else "heuristic",
                "confidence": clamp_float(item.get("confidence"), 0.0, 1.0, 0.6),
            }
        )
    if not clean_actions:
        clean_actions = heuristic["action_words"]

    llm_targets = payload.get("retrieval_targets")
    clean_targets = []
    if isinstance(llm_targets, list):
        seen = set()
        for item in llm_targets:
            if not isinstance(item, dict):
                continue
            target_id = str(item.get("id") or "").strip()
            if target_id not in allowed_ids or target_id in seen:
                continue
            seen.add(target_id)
            clean_targets.append(
                {
                    "id": target_id,
                    "priority": len(clean_targets) + 1,
                    "score": None,
                    "trigger_words": safe_string_list(item.get("trigger_words")),
                    "reason": str(item.get("reason") or "LLM selected allowed retrieval target")[:240],
                }
            )
            if len(clean_targets) >= max_targets:
                break
    if not clean_targets:
        clean_targets = heuristic["retrieval_targets"]
    clean_actions = add_retrieval_action_words_from_plan(clean_actions, clean_targets)

    entities = payload.get("entities") if isinstance(payload.get("entities"), dict) else {}
    time_context = payload.get("time_context") if isinstance(payload.get("time_context"), dict) else {}
    heuristic_locations = heuristic["entities"]["locations"]
    llm_locations = entities.get("locations") if isinstance(entities.get("locations"), list) else []
    if len(llm_locations) < len(heuristic_locations):
        llm_locations = heuristic_locations
    return {
        "method": payload.get("method", "llm"),
        "model": payload.get("model"),
        "action_words": clean_actions,
        "time_context": {
            "bucket": str(time_context.get("bucket") or heuristic["time_context"]["bucket"]),
            "signals": safe_string_list(time_context.get("signals")) or heuristic["time_context"]["signals"],
            "years": safe_int_list(time_context.get("years")) or heuristic["time_context"]["years"],
            "relative_window": time_context.get("relative_window") or heuristic["time_context"]["relative_window"],
        },
        "entities": {
            "locations": llm_locations,
            "hazards": safe_string_list(entities.get("hazards")) or heuristic["entities"]["hazards"],
            "audience": safe_string_list(entities.get("audience")) or heuristic["entities"]["audience"],
        },
        "retrieval_targets": clean_targets,
    }


def clamp_float(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def safe_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    output = []
    for item in value:
        text = str(item).strip()
        if text:
            output.append(text[:80])
    return unique_preserve_order(output)


def safe_int_list(value: Any) -> list[int]:
    if not isinstance(value, list):
        return []
    output = []
    for item in value:
        try:
            output.append(int(item))
        except (TypeError, ValueError):
            continue
    return output


def add_retrieval_action_words_from_plan(
    action_words: list[dict[str, Any]],
    retrieval_targets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    output = list(action_words)
    existing = {str(item.get("word", "")).strip().lower() for item in output}
    for target in retrieval_targets:
        triggers = target.get("trigger_words") or [target.get("id", "")]
        for trigger in triggers:
            normalized = str(trigger).strip().lower().replace(" ", "_").replace("-", "_")
            if not normalized or normalized in existing or normalized in {"recent", "historical", "current", "forecast"}:
                continue
            output.append(
                {
                    "word": normalized,
                    "kind": "retrieval_trigger",
                    "evidence": str(trigger)[:120],
                    "source": "validated_retrieval_plan",
                    "confidence": 0.7,
                }
            )
            existing.add(normalized)
    return output


def load_retrieved_data(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(loaded, dict):
        return loaded
    if isinstance(loaded, list):
        return {"unassigned_records": loaded}
    raise ValueError("--retrieved-data must be a JSON object or array")


def records_for_target(retrieved_data: dict[str, Any] | None, target_id: str) -> list[dict[str, Any]]:
    if not retrieved_data:
        return []
    candidate = retrieved_data.get(target_id)
    if candidate is None and len(retrieved_data) == 1:
        candidate = next(iter(retrieved_data.values()))
    if isinstance(candidate, list):
        return [row for row in candidate if isinstance(row, dict)]
    if isinstance(candidate, dict):
        records = candidate.get("records") or candidate.get("rows") or candidate.get("data")
        if isinstance(records, list):
            return [row for row in records if isinstance(row, dict)]
    return []


def infer_shape_from_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    if not records:
        return {}
    keys = set()
    for row in records:
        keys.update(str(key).lower() for key in row.keys())

    spatial_keys = {"latitude", "longitude", "lat", "lon", "geometry", "fips", "county", "state"}
    non_relationship_numeric_keys = {
        "year",
        "month",
        "date",
        "time",
        "timestamp",
        "observed_at",
        "observation_period",
        "event_date",
        "forecast_time",
        "latitude",
        "longitude",
        "lat",
        "lon",
        "fips",
        "fips_county_code",
        "county_fips",
        "state_fips",
        "release_year",
        "lead_time_hours",
        "baseline",
        "target",
        "threshold",
        "average",
        "low",
        "high",
        "minimum",
        "maximum",
        "min",
        "max",
    }
    non_category_keys = TEMPORAL_RECORD_FIELDS.union(
        {"latitude", "longitude", "lat", "lon", "geometry", "fips"}
    )
    numeric_fields = []
    categorical_fields = []
    for key in keys:
        values = [row.get(key) for row in records if key in row]
        numeric_count = 0
        text_count = 0
        for value in values:
            if isinstance(value, (int, float)):
                numeric_count += 1
            elif isinstance(value, str):
                try:
                    float(value)
                    numeric_count += 1
                except ValueError:
                    text_count += 1
        if numeric_count and numeric_count >= text_count:
            numeric_fields.append(key)
        elif text_count and key not in non_category_keys:
            categorical_fields.append(key)

    share_fields = [key for key in numeric_fields if key in {"share", "percent", "percentage", "percent_area", "pct"}]
    part_to_whole = false_if_empty(share_fields)
    if share_fields:
        field = share_fields[0]
        total = sum(float(row.get(field) or 0) for row in records if row.get(field) is not None)
        part_to_whole = 95 <= total <= 105 or 0.95 <= total <= 1.05
        if not part_to_whole:
            temporal_fields = [
                key
                for key in TEMPORAL_RECORD_FIELDS
                if key in keys
            ]
            for temporal_field in temporal_fields:
                grouped_totals: dict[str, float] = defaultdict(float)
                for row in records:
                    if row.get(temporal_field) in (None, ""):
                        continue
                    grouped_totals[str(row.get(temporal_field))] += float(
                        row.get(field) or 0
                    )
                if grouped_totals and all(
                    95 <= group_total <= 105
                    or 0.95 <= group_total <= 1.05
                    for group_total in grouped_totals.values()
                ):
                    part_to_whole = True
                    break

    relationship_numeric_fields = [
        field
        for field in numeric_fields
        if field not in non_relationship_numeric_keys
        and not field.endswith("_id")
        and not field.endswith("_code")
        and "fips" not in field
    ]
    temporal_distinct_counts = {
        field: len(
            {
                str(row.get(field)).strip()
                for row in records
                if row.get(field) not in (None, "")
            }
        )
        for field in sorted(keys.intersection(TEMPORAL_RECORD_FIELDS))
    }

    return {
        "temporal": any(
            count >= 2 for count in temporal_distinct_counts.values()
        ),
        "spatial": bool(keys.intersection(spatial_keys)),
        "two_quantitative": has_two_quantitative_relationship(relationship_numeric_fields),
        "single_value": len(records) == 1 and len(numeric_fields) <= 1,
        "part_to_whole": part_to_whole,
        "n_categories": infer_category_count(records, categorical_fields),
        "n_series": infer_series_count(records, categorical_fields),
        "reference_cmp": any(key in keys for key in {"baseline", "target", "threshold", "average", "flood_stage_ft", "rank"}),
        "hierarchical": any(key in keys for key in {"theme", "parent", "category_group", "asset_type"}),
        "flow": any(key in keys for key in {"source", "target", "from", "to"}),
        "record_count": len(records),
        "record_fields": sorted(keys),
        "numeric_fields": sorted(numeric_fields),
        "relationship_numeric_fields": sorted(relationship_numeric_fields),
        "categorical_fields": sorted(categorical_fields),
        "temporal_distinct_counts": temporal_distinct_counts,
    }


def has_two_quantitative_relationship(numeric_fields: list[str]) -> bool:
    field_set = set(numeric_fields)
    explicit_pairs = [
        {"stage_ft", "discharge_cfs"},
        {"risk_score", "distance_miles"},
        {"risk_score", "svi_overall_state_percentile"},
        {"elevation_ft", "slope"},
        {"flood_risk", "elevation"},
        {"population", "elevation"},
        {"depth_ft", "stage_ft"},
    ]
    if any(pair.issubset(field_set) for pair in explicit_pairs):
        return True
    generic_fields = [
        field
        for field in numeric_fields
        if not (
            field.endswith("percentile")
            or field.startswith("overall_")
            or field in {"percentile", "percent_area", "raw_amount"}
        )
    ]
    return len(generic_fields) >= 2


def false_if_empty(values: list[Any]) -> bool:
    return bool(values)


def infer_category_count(records: list[dict[str, Any]], categorical_fields: list[str]) -> str:
    if not records or not categorical_fields:
        return "unknown"
    best = 0
    for field in categorical_fields:
        values = {str(row.get(field)) for row in records if row.get(field) not in (None, "")}
        best = max(best, len(values))
    if best == 0:
        return "unknown"
    if best <= 7:
        return "few"
    return "many"


def infer_series_count(records: list[dict[str, Any]], categorical_fields: list[str]) -> int:
    likely_series = [
        field
        for field in categorical_fields
        if field in {"series", "group", "gauge_id", "scenario", "county"}
    ]
    if not records or not likely_series:
        return 1
    field = likely_series[0]
    return max(1, len({str(row.get(field)) for row in records if row.get(field) not in (None, "")}))


def resolved_target_shapes(
    selected_targets: list[dict[str, Any]],
    record_evidence: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    resolved = []
    for target in selected_targets:
        target_id = str(target["id"])
        catalog_shape = dict(target.get("shape") or {})
        observed_shape = record_evidence.get(target_id) or {}
        has_records = int(observed_shape.get("record_count") or 0) > 0
        shape = dict(catalog_shape)
        if has_records:
            for field in SIGNATURE_FIELD_NAMES:
                if field in observed_shape:
                    shape[field] = observed_shape[field]
        resolved.append(
            {
                "target_id": target_id,
                "shape": shape,
                "source": (
                    "retrieved_data" if has_records else "catalog"
                ),
                "record_count": int(
                    observed_shape.get("record_count") or 0
                ),
            }
        )
    return resolved


def aggregate_compact_signature(
    resolved_shapes: list[dict[str, Any]],
    intake: dict[str, Any],
) -> dict[str, Any]:
    shapes = [item["shape"] for item in resolved_shapes]

    def any_shape(field: str) -> bool:
        return any(bool(shape.get(field)) for shape in shapes)

    series_values = [shape.get("n_series", 1) for shape in shapes]
    location_count = county_location_count(intake)
    if location_count > 1:
        series_values.append(location_count)
    category_values = [shape.get("n_categories") for shape in shapes]
    if "many" in category_values:
        n_categories = "many"
    elif "few" in category_values:
        n_categories = "few"
    else:
        n_categories = "unknown"

    return {
        "temporal": any_shape("temporal"),
        "part_to_whole": any_shape("part_to_whole"),
        "n_series": (
            max(int(value or 1) for value in series_values)
            if series_values
            else 1
        ),
        "n_categories": n_categories,
        "reference_cmp": any_shape("reference_cmp"),
        "two_quantitative": any_shape("two_quantitative"),
        "flow": any_shape("flow"),
        "hierarchical": any_shape("hierarchical"),
        "spatial": any_shape("spatial"),
        "single_value": any_shape("single_value"),
    }


def field_resolution(
    field: str,
    selected_targets: list[dict[str, Any]],
    record_evidence: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    resolutions = []
    for target in selected_targets:
        target_id = str(target["id"])
        catalog_shape = target.get("shape") or {}
        observed_shape = record_evidence.get(target_id) or {}
        has_records = int(observed_shape.get("record_count") or 0) > 0
        observed_available = has_records and field in observed_shape
        resolutions.append(
            {
                "target_id": target_id,
                "selected_source": (
                    "retrieved_data"
                    if observed_available
                    else "catalog"
                ),
                "selected_value": (
                    observed_shape.get(field)
                    if observed_available
                    else catalog_shape.get(field)
                ),
                "catalog_value": catalog_shape.get(field),
                "retrieved_value": (
                    observed_shape.get(field)
                    if observed_available
                    else None
                ),
                "record_count": int(
                    observed_shape.get("record_count") or 0
                ),
            }
        )
    return resolutions


def build_data_shape_signature(
    intake: dict[str, Any],
    catalog: dict[str, Any],
    retrieved_data: dict[str, Any] | None,
) -> dict[str, Any]:
    by_id = {target["id"]: target for target in catalog["targets"]}
    selected = [by_id[item["id"]] for item in intake["retrieval_targets"] if item["id"] in by_id]
    record_evidence = {}
    for target in selected:
        records = records_for_target(retrieved_data, target["id"])
        inferred = infer_shape_from_records(records)
        if inferred:
            record_evidence[target["id"]] = inferred

    resolved_shapes = resolved_target_shapes(selected, record_evidence)
    answers = aggregate_compact_signature(resolved_shapes, intake)

    fields = []
    for item in SIGNATURE_FIELDS:
        field = item["field"]
        fields.append(
            {
                "field": field,
                "question": item["question"],
                "answer": answers[field],
                "provenance": field_provenance(field, selected, record_evidence, intake),
                "resolution": field_resolution(
                    field,
                    selected,
                    record_evidence,
                ),
            }
        )

    return {
        "method": "catalog_plus_optional_retrieved_data",
        "resolution_policy": RETRIEVED_SHAPE_PRECEDENCE_POLICY,
        "fields": fields,
        "compact": answers,
        "record_evidence": record_evidence,
    }


def county_location_count(intake: dict[str, Any]) -> int:
    names = []
    for location in (intake.get("entities") or {}).get("locations") or []:
        if isinstance(location, dict) and location.get("type") == "county":
            name = str(location.get("name") or location.get("raw") or "").strip().lower()
            if name and name not in names:
                names.append(name)
    return len(names)


def field_provenance(
    field: str,
    selected_targets: list[dict[str, Any]],
    record_evidence: dict[str, dict[str, Any]],
    intake: dict[str, Any],
) -> list[dict[str, Any]]:
    evidence = []
    if field == "n_series":
        location_count = county_location_count(intake)
        if location_count > 1:
            evidence.append(
                {
                    "source": "user_requirement",
                    "target_id": "county_locations",
                    "value": location_count,
                    "fields": [
                        str(location.get("name") or location.get("raw"))
                        for location in (intake.get("entities") or {}).get("locations") or []
                        if isinstance(location, dict) and location.get("type") == "county"
                    ],
                }
            )
    for target in selected_targets:
        shape = target.get("shape", {})
        if field in shape:
            evidence.append(
                {
                    "source": "catalog",
                    "target_id": target["id"],
                    "value": shape.get(field),
                    "fields": target.get("fields", []),
                }
            )
    for target_id, shape in record_evidence.items():
        if field in shape:
            evidence.append(
                {
                    "source": "retrieved_data",
                    "target_id": target_id,
                    "value": shape.get(field),
                    "record_count": shape.get("record_count"),
                    "record_fields": shape.get("record_fields", []),
                }
            )
    return evidence


def build_retrieval_plan(intake: dict[str, Any], catalog: dict[str, Any]) -> list[dict[str, Any]]:
    by_id = {target["id"]: target for target in catalog["targets"]}
    plan = []
    for item in intake["retrieval_targets"]:
        target = by_id.get(item["id"])
        if not target:
            continue
        plan.append(
            {
                "target_id": target["id"],
                "label": target["label"],
                "priority": item.get("priority"),
                "retrieval_kind": target["retrieval_kind"],
                "trigger_words": item.get("trigger_words", []),
                "reason": item.get("reason", ""),
                "expected_fields": target.get("fields", []),
                "time_scope": target.get("time_triggers", []),
                "provenance": {
                    "catalog_version_source": str(CATALOG_PATH.name),
                    "selection_source": intake.get("method"),
                },
            }
        )
    return plan


def category_by_id(category_id: str) -> dict[str, Any]:
    for category in IGENBENCH_CATEGORIES:
        if category["id"] == category_id:
            return category
    raise KeyError(f"Unknown IGenBench category: {category_id}")


def signature_field_matches(compact: dict[str, Any], fields: list[str]) -> list[dict[str, Any]]:
    return [{"field": field, "value": compact.get(field)} for field in fields if field in compact]


def add_category_candidate(
    candidates: list[dict[str, Any]],
    compact: dict[str, Any],
    *,
    category_id: str,
    score: int,
    reasons: list[str],
    matched_fields: list[str],
) -> None:
    category = category_by_id(category_id)
    candidates.append(
        {
            "category_id": category["id"],
            "category_number": category["number"],
            "label": category["label"],
            "signature_rule": category["signature_rule"],
            "score": score,
            "matched_signature_fields": signature_field_matches(compact, matched_fields),
            "reasons": reasons,
        }
    )


def safe_int(value: Any, default: int = 1) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def subtype_candidate(
    *,
    name: str,
    score: int,
    reason: str,
    category_id: str,
) -> dict[str, Any]:
    category = category_by_id(category_id)
    fit_lookup = {
        subtype["name"]: subtype["fit"]
        for subtype in category.get("subtypes", [])
    }
    return {
        "subtype": name,
        "score": score,
        "reason": reason,
        "catalog_fit": fit_lookup.get(name, ""),
    }


def sorted_subtype_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sorted_candidates = sorted(candidates, key=lambda item: item["score"], reverse=True)
    for index, candidate in enumerate(sorted_candidates, start=1):
        candidate["rank"] = index
    return sorted_candidates


def rank_igenbench_subtypes(
    category_id: str,
    compact: dict[str, Any],
    *,
    target_count: int,
) -> list[dict[str, Any]]:
    n_series = safe_int(compact.get("n_series"), default=1)
    n_categories = str(compact.get("n_categories") or "unknown")
    part_to_whole = bool(compact.get("part_to_whole"))
    temporal = bool(compact.get("temporal"))
    reference_cmp = bool(compact.get("reference_cmp"))
    two_quantitative = bool(compact.get("two_quantitative"))
    flow = bool(compact.get("flow"))
    hierarchical = bool(compact.get("hierarchical"))
    single_value = bool(compact.get("single_value"))
    spatial = bool(compact.get("spatial"))

    candidates: list[dict[str, Any]] = []

    if category_id == "composition":
        if n_series > 1:
            candidates.append(
                subtype_candidate(
                    name="Stacked Bar",
                    score=95,
                    reason="part_to_whole is true and multiple series/groups are present.",
                    category_id=category_id,
                )
            )
        if n_categories == "many" or hierarchical:
            candidates.extend(
                [
                    subtype_candidate(
                        name="Treemap",
                        score=92,
                        reason="part_to_whole is true with many or nested categories.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Voronoi Treemap",
                        score=82,
                        reason="same composition fit as treemap, but with an organic packing variant.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Proportional Area",
                        score=76,
                        reason="many category magnitudes can be encoded by scaled areas.",
                        category_id=category_id,
                    ),
                ]
            )
        else:
            candidates.extend(
                [
                    subtype_candidate(
                        name="Donut Chart",
                        score=90,
                        reason="part_to_whole is true with few categories.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Pie Chart",
                        score=84,
                        reason="simple shares of one total are present.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Semicircle Donut",
                        score=78 if single_value else 68,
                        reason="works when the composition can be read as one proportion.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Waffle Chart",
                        score=74,
                        reason="percent/share fields can be represented as unit squares.",
                        category_id=category_id,
                    ),
                ]
            )
        return sorted_subtype_candidates(candidates)

    if category_id == "categorical_comparison":
        if n_series > 1:
            candidates.append(
                subtype_candidate(
                    name="Grouped Bar",
                    score=95,
                    reason="multiple groups need side-by-side comparison by category.",
                    category_id=category_id,
                )
            )
        if n_categories == "many":
            candidates.extend(
                [
                    subtype_candidate(
                        name="Horizontal Bar",
                        score=92,
                        reason="many categories or long labels are easier to scan horizontally.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Lollipop Chart",
                        score=84,
                        reason="many categories can use a lighter one-value-per-category mark.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Dot Chart",
                        score=82,
                        reason="position-encoded points compare category magnitudes compactly.",
                        category_id=category_id,
                    ),
                ]
            )
        else:
            candidates.extend(
                [
                    subtype_candidate(
                        name="Vertical Bar",
                        score=90,
                        reason="few categories with one value each.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Dot Chart",
                        score=82,
                        reason="a compact alternative for one value per category.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Horizontal Bar",
                        score=76,
                        reason="also valid if labels are long or ranking is emphasized.",
                        category_id=category_id,
                    ),
                ]
            )
        candidates.extend(
            [
                subtype_candidate(
                    name="Radar Chart",
                    score=58 if two_quantitative else 35,
                    reason="only strong when one/few items have several quantitative axes.",
                    category_id=category_id,
                ),
                subtype_candidate(
                    name="Pictorial Chart",
                    score=52 if spatial else 40,
                    reason="optional icon-based magnitude encoding for public-facing summaries.",
                    category_id=category_id,
                ),
            ]
        )
        return sorted_subtype_candidates(candidates)

    if category_id == "trend_evolution":
        if part_to_whole and n_series > 1:
            candidates.append(
                subtype_candidate(
                    name="Stacked Area",
                    score=96,
                    reason="multiple time series sum to a total.",
                    category_id=category_id,
                )
            )
        if n_series > 1:
            candidates.extend(
                [
                    subtype_candidate(
                        name="Line Graph",
                        score=94,
                        reason="multiple temporal series can be compared with lines.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Layered Area",
                        score=86,
                        reason="several time series can be overlaid to emphasize magnitude.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Bump Chart",
                        score=64,
                        reason="only appropriate if the values are converted to ranks over time.",
                        category_id=category_id,
                    ),
                ]
            )
        else:
            candidates.extend(
                [
                    subtype_candidate(
                        name="Line Graph",
                        score=96,
                        reason="a temporal axis with one continuous value series is present.",
                        category_id=category_id,
                    ),
                    subtype_candidate(
                        name="Area Chart",
                        score=86,
                        reason="single time series can emphasize magnitude or accumulation.",
                        category_id=category_id,
                    ),
                ]
            )
        candidates.append(
            subtype_candidate(
                name="Stepped Line",
                score=76 if reference_cmp else 68,
                reason="use when observations are discrete readings or held states.",
                category_id=category_id,
            )
        )
        return sorted_subtype_candidates(candidates)

    if category_id == "deviation_gap":
        candidates.append(
            subtype_candidate(
                name="Diverging Bar",
                score=92,
                reason="reference_cmp is true, so values can be shown above/below a baseline.",
                category_id=category_id,
            )
        )
        if n_series == 2:
            candidates.append(
                subtype_candidate(
                    name="Dumbbell Plot",
                    score=88,
                    reason="two groups or states can be compared with endpoint gaps.",
                    category_id=category_id,
                )
            )
        if temporal or n_series == 2:
            candidates.append(
                subtype_candidate(
                    name="Slope Chart",
                    score=82,
                    reason=(
                        "valid for exactly two time points or states per item."
                        if n_series == 2
                        else "valid if the temporal data is reduced to two time points per item."
                    ),
                    category_id=category_id,
                )
            )
        candidates.extend(
            [
                subtype_candidate(
                    name="Span Chart",
                    score=76,
                    reason="appropriate if min/max or low/high bounds are derived.",
                    category_id=category_id,
                ),
                subtype_candidate(
                    name="Pyramid Chart",
                    score=40,
                    reason="requires two opposing distributions, which the signature does not prove.",
                    category_id=category_id,
                ),
            ]
        )
        return sorted_subtype_candidates(candidates)

    if category_id == "correlation_flow":
        if flow:
            candidates.append(
                subtype_candidate(
                    name="Alluvial Diagram",
                    score=98,
                    reason="flow is true, so source-to-target movement is the primary structure.",
                    category_id=category_id,
                )
            )
        if two_quantitative:
            candidates.append(
                subtype_candidate(
                    name="Bubble Chart",
                    score=92,
                    reason="two quantitative variables are available for relationship encoding.",
                    category_id=category_id,
                )
            )
        candidates.append(
            subtype_candidate(
                name="Heatmap",
                score=84 if n_categories == "many" or hierarchical else 64,
                reason="works if records can form two categorical dimensions plus one value.",
                category_id=category_id,
            )
        )
        return sorted_subtype_candidates(candidates)

    if category_id == "bonus":
        return sorted_subtype_candidates(
            [
                subtype_candidate(
                    name="Multi-panel",
                    score=98 if target_count > 1 else 70,
                    reason="multiple routed datasets can be shown as coordinated panels.",
                    category_id=category_id,
                )
            ]
        )

    return []


def selected_catalog_targets(intake: dict[str, Any], catalog: dict[str, Any]) -> list[dict[str, Any]]:
    by_id = {target["id"]: target for target in catalog["targets"]}
    return [
        by_id[item["id"]]
        for item in intake.get("retrieval_targets", [])
        if item.get("id") in by_id
    ]


def target_special_route(target: dict[str, Any], shape: dict[str, Any]) -> dict[str, Any] | None:
    if target.get("retrieval_kind") in SPATIAL_SLOT_RETRIEVAL_KINDS:
        return {
            "target_id": target["id"],
            "label": target.get("label"),
            "route": "map_slot",
            "short_circuit": True,
            "reason": (
                "spatial = yes: geographic layers, terrain, and asset inventories route "
                "to the map/geospatial pipeline before IGenBench chart selection."
            ),
        }
    if bool(shape.get("single_value")) and not bool(shape.get("part_to_whole")):
        return {
            "target_id": target["id"],
            "label": target.get("label"),
            "route": "kpi_slot",
            "short_circuit": True,
            "reason": (
                "single_value = yes: a single absolute value routes to a KPI/hero number "
                "or text block before chart selection."
            ),
        }
    return None


def build_special_routes(
    selected_targets: list[dict[str, Any]],
    record_evidence: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    routes = []
    for target in selected_targets:
        target_id = target["id"]
        catalog_shape = target.get("shape", {})
        inferred_shape = record_evidence.get(target_id, {})
        shape = dict(inferred_shape)
        shape.update(catalog_shape)
        shape["single_value"] = bool(
            catalog_shape.get("single_value") or inferred_shape.get("single_value")
        )
        shape["part_to_whole"] = bool(
            catalog_shape.get("part_to_whole") or inferred_shape.get("part_to_whole")
        )
        route = target_special_route(target, shape)
        if route:
            routes.append(route)
    return routes


def combine_compact_signature(
    selected_targets: list[dict[str, Any]],
    record_evidence: dict[str, dict[str, Any]],
    intake: dict[str, Any],
) -> dict[str, Any]:
    return aggregate_compact_signature(
        resolved_target_shapes(selected_targets, record_evidence),
        intake,
    )


def compact_for_chartable_targets(
    signature: dict[str, Any],
    intake: dict[str, Any],
    chartable_targets: list[dict[str, Any]],
) -> dict[str, Any]:
    if not chartable_targets:
        return {}
    chartable_ids = {target["id"] for target in chartable_targets}
    record_evidence = {
        target_id: evidence
        for target_id, evidence in (signature.get("record_evidence") or {}).items()
        if target_id in chartable_ids
    }
    return combine_compact_signature(
        chartable_targets,
        record_evidence,
        intake,
    )


def phase2_category_cascade(compact: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    cascade = [
        ("flow", "correlation_flow", "flow == yes"),
        ("two_quantitative", "correlation_flow", "two_quantitative == yes"),
        ("temporal", "trend_evolution", "temporal == yes"),
        ("reference_cmp", "deviation_gap", "reference_cmp == yes"),
        ("part_to_whole", "composition", "part_to_whole == yes"),
    ]
    trace = []
    for index, (field, category_id, condition) in enumerate(cascade, start=1):
        matched = bool(compact.get(field))
        trace.append(
            {
                "order": index,
                "condition": condition,
                "field": field,
                "value": compact.get(field),
                "matched": matched,
                "category_id": category_id if matched else None,
            }
        )
        if matched:
            return category_id, trace
    trace.append(
        {
            "order": len(cascade) + 1,
            "condition": "else",
            "field": "fallback",
            "value": True,
            "matched": True,
            "category_id": "categorical_comparison",
        }
    )
    return "categorical_comparison", trace


def phase2_category_candidate(category_id: str, compact: dict[str, Any], trace: list[dict[str, Any]]) -> dict[str, Any]:
    matched_step = next((item for item in trace if item.get("matched")), trace[-1])
    matched_field = matched_step.get("field")
    fields = []
    for field in [matched_field, "n_series", "n_categories", "part_to_whole", "temporal"]:
        if isinstance(field, str) and field in compact and field not in fields:
            fields.append(field)
    category = category_by_id(category_id)
    return {
        "category_id": category["id"],
        "category_number": category["number"],
        "label": category["label"],
        "signature_rule": category["signature_rule"],
        "score": 100,
        "matched_signature_fields": signature_field_matches(compact, fields),
        "reasons": [
            (
                f"Phase 2 fixed cascade selected this category at step "
                f"{matched_step.get('order')}: {matched_step.get('condition')}."
            )
        ],
    }


def build_assembly_recommendation(selected_targets: list[dict[str, Any]]) -> dict[str, Any] | None:
    if len(selected_targets) <= 1:
        return None
    category = category_by_id("bonus")
    subtype = category["subtypes"][0]
    return {
        "category_id": category["id"],
        "category_number": category["number"],
        "label": category["label"],
        "subtype": subtype["name"],
        "catalog_fit": subtype["fit"],
        "reason": (
            "Several distinct data targets were retrieved, so the compiler can assemble "
            "multiple slots or panels after each data component is routed."
        ),
    }


def framework_compatibility_placeholder() -> dict[str, Any]:
    return {
        "method": "deterministic_selection_time_filter",
        "status": "pending_discovered_framework_slot",
        "reason": (
            "Phase 2 keeps compatibility as a deterministic selection-time check, but this "
            "standalone Step 1 artifact does not yet receive the selected discovered framework "
            "slot/capacity. No multi-agent draft checker is used here."
        ),
    }


def select_chart_category_and_subtypes(
    signature: dict[str, Any],
    intake: dict[str, Any],
    catalog: dict[str, Any],
) -> dict[str, Any]:
    selected_targets = selected_catalog_targets(intake, catalog)
    record_evidence = signature.get("record_evidence") or {}
    special_routes = build_special_routes(selected_targets, record_evidence)
    special_target_ids = {route["target_id"] for route in special_routes}
    chartable_targets = [
        target for target in selected_targets if target["id"] not in special_target_ids
    ]
    chartable_compact = compact_for_chartable_targets(signature, intake, chartable_targets)
    assembly = build_assembly_recommendation(selected_targets)

    if not chartable_targets:
        return {
            "method": "phase2_special_routing_then_cascade_v1",
            "selection_status": "special_route_only",
            "special_routes": special_routes,
            "chartable_target_ids": [],
            "chart_shape_signature": {},
            "stage1_cascade_trace": [],
            "elected_category": None,
            "eligible_categories": [],
            "recommended_subtypes": [],
            "all_subtypes_in_elected_category": [],
            "category_reference_subtypes": [],
            "assembly_recommendation": assembly,
            "framework_compatibility": framework_compatibility_placeholder(),
            "selection_note": (
                "All selected data targets were short-circuited by Phase 2 special routing "
                "(map/KPI), so no IGenBench chart category was elected."
            ),
        }

    category_id, trace = phase2_category_cascade(chartable_compact)
    elected = phase2_category_candidate(category_id, chartable_compact, trace)
    recommended_subtypes = rank_igenbench_subtypes(
        elected["category_id"],
        chartable_compact,
        target_count=len(chartable_targets),
    )
    category = category_by_id(elected["category_id"])
    return {
        "method": "phase2_special_routing_then_cascade_v1",
        "selection_status": "chart_category_elected",
        "special_routes": special_routes,
        "chartable_target_ids": [target["id"] for target in chartable_targets],
        "chart_shape_signature": chartable_compact,
        "stage1_cascade_trace": trace,
        "elected_category": elected,
        "eligible_categories": [elected],
        "recommended_subtypes": recommended_subtypes,
        "all_subtypes_in_elected_category": category.get("subtypes", []),
        "category_reference_subtypes": category.get("subtypes", []),
        "assembly_recommendation": assembly,
        "framework_compatibility": framework_compatibility_placeholder(),
    }


def recommend_next_step(
    signature: dict[str, Any],
    intake: dict[str, Any],
    chart_selection: dict[str, Any],
) -> dict[str, Any]:
    compact = signature["compact"]
    candidates = []
    time_context = intake.get("time_context", {})
    time_bucket = time_context.get("bucket")
    time_signals = set(time_context.get("signals") or [])

    if compact["single_value"]:
        candidates.append("status_card_or_kpi")
    if compact["spatial"]:
        candidates.append("map_or_spatial_context")
    if compact["temporal"] and (time_bucket == "forecast" or "forecast" in time_signals):
        candidates.append("forecast_time_series")
    elif compact["temporal"]:
        candidates.append("historical_time_series")
    if compact["part_to_whole"]:
        candidates.append("part_to_whole_distribution")
    if compact["two_quantitative"]:
        candidates.append("scatter_or_bubble_relationship")
    if compact["reference_cmp"]:
        candidates.append("comparison_or_threshold_view")
    if compact["hierarchical"]:
        candidates.append("grouped_or_nested_category_view")
    if compact["flow"]:
        candidates.append("flow_or_stage_diagram")
    if not candidates:
        candidates.append("basic_ranked_or_summary_view")

    blockers = []
    if not intake.get("entities", {}).get("locations"):
        blockers.append("missing_location")
    if not intake.get("retrieval_targets"):
        blockers.append("no_retrieval_targets")

    return {
        "status": "ready_for_data_retrieval" if not blockers else "needs_clarification",
        "chart_data_candidates": unique_preserve_order(candidates),
        "elected_chart_category": chart_selection.get("elected_category"),
        "chart_subtype_candidates": chart_selection.get("recommended_subtypes", []),
        "blockers": blockers,
        "handoff_note": (
            "Use retrieval_plan first. After records are fetched, rerun Step 1 with --retrieved-data "
            "to refresh the signature from actual rows before choosing a chart/framework."
        ),
    }


def build_step_one(
    prompt: str,
    *,
    use_llm: bool,
    model: str | None = None,
    max_targets: int = 5,
    retrieved_data_path: str | None = None,
    retrieve_data: bool = False,
    retrieval_limit: int = 50,
    allow_llm_fallback: bool = True,
) -> dict[str, Any]:
    catalog = load_catalog()
    env_path = load_env_file()
    heuristic = heuristic_intake(prompt, catalog, max_targets=max_targets)
    llm_error = None
    if use_llm:
        try:
            llm_payload = call_llm_intake(prompt, catalog, model=model)
            intake = validate_llm_intake(llm_payload, heuristic, catalog, max_targets=max_targets)
        except Exception as exc:
            if not allow_llm_fallback:
                raise
            llm_error = str(exc)
            intake = heuristic
            intake["method"] = "heuristic_after_llm_error"
    else:
        intake = heuristic

    retrieval_plan = build_retrieval_plan(intake, catalog)
    retrieved_data = load_retrieved_data(retrieved_data_path)
    live_retrieval = None
    if retrieve_data:
        live_retrieval = retrieve_data_for_plan(
            retrieval_plan,
            intake["entities"],
            limit=retrieval_limit,
        )
        retrieved_data = live_retrieval.get("targets", {})
    signature = build_data_shape_signature(intake, catalog, retrieved_data)
    chart_selection = select_chart_category_and_subtypes(signature, intake, catalog)
    recommendation = recommend_next_step(signature, intake, chart_selection)
    if retrieve_data and live_retrieval:
        ok_targets = [
            target_id
            for target_id, payload in (live_retrieval.get("targets") or {}).items()
            if payload.get("status") == "ok"
        ]
        if ok_targets and recommendation["status"] == "ready_for_data_retrieval":
            recommendation["status"] = "ready_for_shape_or_chart_selection"
        recommendation["handoff_note"] = (
            "Records are available in data_retrieval.targets. The data_shape_signature has already "
            "been refreshed from those rows where records were returned."
        )

    return {
        "pipeline": "clearvis_step1_intake_router",
        "version": "0.1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "user_requirement": prompt,
        "llm": {
            "requested": use_llm,
            "used": intake.get("method") == "llm",
            "model": intake.get("model"),
            "error": llm_error,
            "fallback_allowed": allow_llm_fallback,
        },
        "action_words": intake["action_words"],
        "time_context": intake["time_context"],
        "entities": intake["entities"],
        "retrieval_plan": retrieval_plan,
        "data_retrieval": live_retrieval
        or {
            "status": "not_requested",
            "message": "Run with --retrieve-data to fetch records from Docker Postgres.",
            "targets": {},
        },
        "data_shape_signature": signature,
        "chart_selection": chart_selection,
        "next_step_recommendation": recommendation,
        "provenance": {
            "env_file_loaded": portable_path(env_path) if env_path else None,
            "catalog": portable_path(CATALOG_PATH),
            "catalog_version": catalog.get("version"),
            "intake_method": intake.get("method"),
            "retrieved_data_path": retrieved_data_path,
            "live_data_retrieval": retrieve_data,
        },
    }


def refresh_retrieved_shape_and_chart_selection(
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Refresh selector inputs after an existing retrieval payload is scoped."""

    catalog = load_catalog()
    target_ids = [
        str(item.get("target_id"))
        for item in payload.get("retrieval_plan") or []
        if isinstance(item, dict) and item.get("target_id")
    ]
    if not target_ids:
        target_ids = [
            str(target_id)
            for target_id in (
                (payload.get("data_retrieval") or {}).get("targets") or {}
            )
        ]
    intake = {
        "retrieval_targets": [{"id": target_id} for target_id in target_ids],
        "entities": payload.get("entities") or {},
        "time_context": payload.get("time_context") or {},
    }
    retrieved_targets = (
        (payload.get("data_retrieval") or {}).get("targets") or {}
    )
    signature = build_data_shape_signature(
        intake,
        catalog,
        retrieved_targets,
    )
    chart_selection = select_chart_category_and_subtypes(
        signature,
        intake,
        catalog,
    )
    recommendation = recommend_next_step(
        signature,
        intake,
        chart_selection,
    )
    if any(
        isinstance(target, dict) and target.get("status") == "ok"
        for target in retrieved_targets.values()
    ):
        recommendation["status"] = "ready_for_shape_or_chart_selection"
        recommendation["handoff_note"] = (
            "The data-shape signature and chart recommendations were "
            "refreshed from the retained retrieved rows."
        )
    payload["data_shape_signature"] = signature
    payload["chart_selection"] = chart_selection
    payload["next_step_recommendation"] = recommendation
    payload.setdefault("provenance", {})["post_scope_shape_refresh"] = {
        "applied": True,
        "policy": RETRIEVED_SHAPE_PRECEDENCE_POLICY,
        "target_ids": target_ids,
    }
    return payload


def default_output_path() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return DEFAULT_OUTPUT_DIR / f"step1_{stamp}.json"


def write_json(payload: dict[str, Any], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return output_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ClearVis Step 1 user requirement intake router.")
    parser.add_argument("prompt", help="Natural-language user requirement.")
    llm_group = parser.add_mutually_exclusive_group()
    llm_group.add_argument("--use-llm", action="store_true", help="Use OpenAI for bounded intake parsing.")
    llm_group.add_argument("--no-llm", action="store_true", help="Disable OpenAI and use deterministic heuristics.")
    parser.add_argument("--model", help="Optional OpenAI model for Step 1.")
    parser.add_argument("--max-targets", type=int, default=5, help="Maximum retrieval targets to return.")
    parser.add_argument("--retrieved-data", help="Optional JSON file with already retrieved sample rows.")
    parser.add_argument(
        "--retrieve-data",
        action="store_true",
        help="Fetch selected data targets from the active Docker Postgres service.",
    )
    parser.add_argument("--retrieval-limit", type=int, default=50, help="Maximum rows per live retrieval target.")
    parser.add_argument("--output", help="Output JSON path. Defaults to outputs/step1_TIMESTAMP.json.")
    parser.add_argument("--stdout", action="store_true", help="Print JSON instead of writing an output file.")
    parser.add_argument(
        "--strict-llm",
        action="store_true",
        help="Fail instead of falling back to heuristics if the LLM call fails.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    load_env_file()
    use_llm = args.use_llm or (not args.no_llm and bool(os.getenv("OPENAI_API_KEY")))
    payload = build_step_one(
        args.prompt,
        use_llm=use_llm,
        model=args.model,
        max_targets=max(1, args.max_targets),
        retrieved_data_path=args.retrieved_data,
        retrieve_data=args.retrieve_data,
        retrieval_limit=max(1, args.retrieval_limit),
        allow_llm_fallback=not args.strict_llm,
    )
    if args.stdout:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    output_path = Path(args.output) if args.output else default_output_path()
    written = write_json(payload, output_path)
    target_labels = ", ".join(item["label"] for item in payload["retrieval_plan"])
    print(f"Wrote {written}")
    print(f"Intake method: {payload['provenance']['intake_method']}")
    print(f"Retrieval targets: {target_labels}")
    print(f"Data retrieval: {payload['data_retrieval']['status']}")
    print(f"Next status: {payload['next_step_recommendation']['status']}")


if __name__ == "__main__":
    main()
