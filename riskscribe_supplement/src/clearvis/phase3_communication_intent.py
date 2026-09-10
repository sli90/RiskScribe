"""Bounded communication-intent extraction for the five-role story profile.

The raw request remains the source of truth. This module maps only explicit
phrases to controlled values so intent can guide story emphasis without
becoming factual evidence.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


INTENT_PATTERNS: dict[str, dict[str, tuple[str, ...]]] = {
    "audiences": {
        "general_public": (
            r"\bpublic(?:[- ]facing|[- ]friendly)?\b",
            r"\bcommunity\b",
        ),
        "residents": (r"\bresidents?\b",),
        "emergency_planners": (
            r"\bemergency (?:management|managers?|planners?)\b",
            r"\blocal emergency planners?\b",
        ),
    },
    "communication_goals": {
        "public_awareness": (
            r"\bpublic awareness\b",
            r"\bemergency management awareness\b",
            r"\bpublic[- ]facing\b",
        ),
        "emergency_planning": (
            r"\bemergency (?:management|managers?|planners?)\b",
            r"\blocal emergency planners?\b",
        ),
        "community_understanding": (
            r"\bbetter understand\b",
            r"\bunderstand (?:the|their) community\b",
            r"\bsocial and economic landscape\b",
        ),
        "actionable_safety": (
            r"\bactionable safety (?:guidance|guidelines)\b",
            r"\bprecautions? to take\b",
            r"\bsafety (?:guidance|guidelines|precautions?)\b",
        ),
    },
    "analytical_focus": {
        "monthly_totals": (
            r"\bmonthly rainfall totals?\b",
            r"\bmonthly precipitation totals?\b",
        ),
        "multi_year_trend": (
            r"\bmulti[- ]year trends?\b",
            r"\blong[- ]term trends?\b",
        ),
        "wet_dry_extremes": (
            r"\bunusually wet or dry months?\b",
            r"\bwet and dry months?\b",
            r"\bwettest\b",
            r"\bdriest\b",
        ),
        "theme_summary": (
            r"\b(?:svi|social vulnerability index) indicators?\b",
            r"\bthemes?\b",
        ),
        "key_insights": (
            r"\bkey insights?\b",
            r"\bhighlight(?:ing)?\b",
        ),
    },
    "guidance_topics": {
        "extreme_wet_conditions": (
            r"\bextreme wet and dry conditions?\b",
            r"\bextreme wet conditions?\b",
            r"\bwet conditions?\b",
            r"\bflood(?:ing)? precautions?\b",
        ),
        "extreme_dry_conditions": (
            r"\bextreme wet and dry conditions?\b",
            r"\bextreme dry conditions?\b",
            r"\bdry conditions?\b",
            r"\bdrought precautions?\b",
        ),
    },
    "presentation": {
        "public_friendly": (
            r"\bpublic[- ]friendly\b",
            r"\bpublic[- ]facing\b",
        ),
        "clear": (r"\bclear\b",),
    },
}


SVI_THEME_PATTERNS: dict[str, tuple[str, ...]] = {
    "Socioeconomic Status": (r"\bsocioeconomic status\b",),
    "Household Characteristics": (r"\bhousehold characteristics\b",),
    "Housing Type & Transportation": (
        r"\bhousing type\s*(?:&|and)\s*transportation\b",
    ),
    "Racial & Ethnic Minority Status": (
        r"\bracial\s*(?:&|and)\s*ethnic minority status\b",
    ),
}


def _first_match(text: str, patterns: tuple[str, ...]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return match.group(0)
    return None


def extract_communication_intent(raw_request: str) -> dict[str, Any]:
    """Map explicit request language to a controlled, auditable intent record."""

    intent: dict[str, Any] = {
        "schema": "riskscribe_communication_intent_v1",
        "audiences": [],
        "communication_goals": [],
        "analytical_focus": [],
        "guidance_topics": [],
        "svi_themes": [],
        "presentation": [],
        "evidence": [],
        "unmapped_text_retained_in_raw_request": True,
    }
    for field, vocabulary in INTENT_PATTERNS.items():
        for value, patterns in vocabulary.items():
            evidence = _first_match(raw_request, patterns)
            if not evidence:
                continue
            intent[field].append(value)
            intent["evidence"].append(
                {"field": field, "value": value, "text": evidence}
            )
    for theme, patterns in SVI_THEME_PATTERNS.items():
        evidence = _first_match(raw_request, patterns)
        if not evidence:
            continue
        intent["svi_themes"].append(theme)
        intent["evidence"].append(
            {"field": "svi_themes", "value": theme, "text": evidence}
        )
    return intent


def _allowed_values() -> dict[str, set[str]]:
    allowed = {
        field: set(vocabulary)
        for field, vocabulary in INTENT_PATTERNS.items()
    }
    allowed["svi_themes"] = set(SVI_THEME_PATTERNS)
    return allowed


def validate_communication_intent(
    candidate: Any,
    raw_request: str,
) -> dict[str, Any]:
    """Accept LLM labels only when the original request supports them."""

    validated = extract_communication_intent(raw_request)
    if not isinstance(candidate, dict):
        validated["method"] = "deterministic"
        return validated

    allowed = _allowed_values()
    deterministic_values = {
        field: set(validated.get(field) or [])
        for field in allowed
    }
    accepted_llm_values: dict[str, list[str]] = {}
    rejected_llm_values: dict[str, list[str]] = {}
    for field, field_allowed in allowed.items():
        raw_values = candidate.get(field)
        if not isinstance(raw_values, list):
            continue
        for raw_value in raw_values:
            value = str(raw_value or "").strip()
            if value in field_allowed and value in deterministic_values[field]:
                accepted_llm_values.setdefault(field, []).append(value)
            elif value:
                rejected_llm_values.setdefault(field, []).append(value)

    validated["method"] = "llm_proposal_deterministically_validated"
    validated["llm_validation"] = {
        "accepted": deepcopy(accepted_llm_values),
        "rejected": deepcopy(rejected_llm_values),
        "policy": "controlled_value_and_explicit_source_phrase_required",
    }
    return validated


def llm_intent_schema_instruction() -> str:
    """Return the compact schema fragment embedded in the Step 1 prompt."""

    allowed = {
        field: sorted(values)
        for field, values in _allowed_values().items()
    }
    return (
        '"communication_intent":{"audiences":[],"communication_goals":[],'
        '"analytical_focus":[],"guidance_topics":[],"svi_themes":[],'
        '"presentation":[]} where every value comes from these controlled '
        f"vocabularies: {allowed}"
    )
