"""Bounded LLM narrative planning with deterministic fact verification."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .phase3_fact_packet import sha256_json, validate_fact_packet


DEFAULT_NARRATIVE_MODEL = "gpt-5.4-mini"
NARRATIVE_PROMPT_VERSION = "fact_cited_narrative_v17_public_editorial"


class NarrativeBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["headline", "kpi_label", "context"]
    text: str = Field(min_length=2, max_length=190)
    fact_ids: Annotated[list[str], Field(min_length=1, max_length=8)]
    claim_tags: Annotated[list[str], Field(min_length=1, max_length=8)]
    treatment: Literal["display", "inline", "callout", "caption"]


class NarrativePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    angle: str = Field(min_length=8, max_length=140)
    headline: NarrativeBlock
    kpi_label: NarrativeBlock | None
    context_blocks: Annotated[list[NarrativeBlock], Field(max_length=2)]
    omitted_fact_ids: Annotated[list[str], Field(max_length=80)]


SYSTEM_PROMPT = """You are the single narrative planner for a public-risk infographic.
Write concise, finished public-facing copy using only the supplied FactPacket
facts. The FactPacket is complete for this task: do not infer missing conditions,
trends, causes, severity, safety, normality, or urgency.

Write for the audience described by communication_intent, not for the people who
built the pipeline. Use natural subject-matter language and make each rendered
block useful on its own. Never expose process or metadata language in headline,
KPI, or context copy, including requested, retrieved, supplied, records, rows,
database, data points, available data, data target, indicator field, user
requirement, or FactPacket. Do not introduce a context sentence with phrases such
as "the request asks" or "the data shows." Convert mechanical fact labels into
reader-facing statements while preserving their exact factual meaning.

Give the rendered roles distinct editorial jobs. The headline states the main
supported story. The KPI label explains what the locked hero value represents.
Each context block contributes a different supported comparison, pattern, scope,
or implication requested by the communication intent. Do not repeat the same
observation across those roles. When a cited fact contains a list of themes,
categories, places, periods, or indicators, turn the list into compact prose
rather than copying its internal label or colon-delimited display string.

Every block must cite the exact fact_ids that support it and list only claim_tags
provided by those cited facts. Numbers, metric meanings, dates, locations, gauge
names, categories, statuses, and thresholds are immutable. Copy numeric values
exactly and preserve the supplied unit semantics. A percentile rank encoded with
a percent-style source unit must be written as a percentile rank without a percent
sign so it cannot be mistaken for a population share.
Never turn a requested time scope into an observed fact. In particular, do not
say current, today, now, real-time, or live unless a cited fact explicitly has
the current_observation claim tag. Never describe a threshold as official unless
the cited fact has official_threshold. Never say above or below a threshold
unless a cited fact has threshold_relation.

The supplied communication_intent is a controlled summary of what the user
wants emphasized. Use it to choose wording and priorities, but never cite it as
evidence or turn it into a factual claim. Context facts listed in
context_policy.required_context_fact_ids have priority and must be cited.
When two required context fact IDs are supplied, return two context blocks and
cite one required fact in each block. Do not omit a required fact to make the
narrative shorter.
When a required fact contains several requested themes or indicators, preserve
every named item and value across the context blocks. If the request has an
explicit year, include that year in the headline. Express a whole-number
percentile as an ordinal rank, such as 100th percentile. Express a decimal rank
as "percentile rank 86.36" rather than "86.36% percentile." Never present a
percentile as a population share or as a value that "tops" a percentage.
In a list, introduce the metric once and use parallel reader-facing syntax, such
as "percentile ranks were VALUE for LABEL." Never write a bare construction such
as "86.36 percentile."
Interpret every metric only from its supplied label, value, unit, and claim tags.
Do not translate a percentile rank into a percentage of people, a measured amount
into a risk level, or a category share into a causal explanation.

The headline should be short enough to render as large display type: normally
3 to 9 words and never more than 96 characters. Prefer a meaningful subject and
location over procedural phrases such as status update, create an infographic,
or retrieved data. Treat an explicit year as time context using natural in/for
phrasing; never make the year the object of leads, tops, outpaces, or exceeds.
Lead with the most relevant supported observation or relationship;
do not merely name the topic with generic words such as comparison, overview, history,
record, or evidence when the FactPacket supports a more specific statement. When a
comparison is present, cite comparison.series_summary in the headline and express its
selected intent: use range language for variability, wetter-period language for
wetter_periods, and rise/fall language for change_timing. When two variability ranges are
unequal, identify which named series has the wider range; do not stop at a generic statement
that the ranges differ. Never attach wider, larger, greater, or exceeds range language
to the wrong named series, even when the request asks only for a side-by-side comparison.
Answer the requested
communication intent rather than merely naming the topic. When request.location contains
multiple locations, preserve
every location in the headline; never collapse a comparison to one place. When
comparison.series_summary is supplied, cite it in a context block and state the
comparison using only its deterministic values and its selected intent. For
change_timing, describe rises and falls; for wetter_periods, describe wetter
matched periods; for variability, describe ranges. Do not substitute another
available comparison metric. Keep comparison context focused on that metric; for
variability, omit period totals unless the request explicitly asks for accumulation.
Prefer one concise context sentence over a dense inventory of every available number. When
infrastructure.category_availability is supplied, cite it in a context block
and clearly distinguish absent requested categories from categories actually
present in the retrieved snapshot. When multi_source.summary is supplied,
signal the integrated evidence in the headline and cite that summary in a
context block; do not reduce the brief to only its hero dataset. Keep that
multi-source context to one complete sentence of at most 170 characters, end
it with punctuation, and format decimal percentages to at most two places.
Never return a clipped phrase. The KPI label identifies the
immutable hero value but does
not repeat the value. Write the KPI label as a short human-facing story phrase,
not pipeline language: never use retrieved, records, rows, database, data points,
available data, count, or number of. Describe what the number means in the
domain, such as critical assets mapped, flood events documented, or observed
river stage. If hero.value is a difference in period precipitation totals, use
total/period and difference/gap language, never spread, range, or variability.
If hero.value is a difference in monthly precipitation range, use range, spread,
or variability language and do not call it a total. If hero.value is an
indicator percentile, explicitly call it a percentile; never rewrite it as an
absolute share, percentage, proportion, or rate. If its fact label names the
indicator or theme after a colon, preserve that subject in the KPI label. Prefer
two to six words.
When using mapped, cite the request.type fact as well as the facts
for the subject and value. Context may
explain observation time, historical scope, gauge identity, category/status
evidence, or an official threshold relation. It must add a new factual
observation; never create a context block that only restates the request topic,
location, request type, or hero value. If no narratable official
threshold or threshold relation is supplied, do not mention thresholds or their
availability. A river-stage plan must cite gauge.threshold_relation in a context
block when that fact is supplied. For a single gauge observation, combine gauge
identity and observation time when needed so useful context fits within the two
context blocks. "Critical Infrastructure" and "critical assets" are factual
domain labels when supported by the topic fact; they do not assert severity.
Omit context that adds no meaning. Do
not author or rewrite protective guidance; that remains locked to the approved
guidance source. When context_policy.context_blocks_must_be_empty is true,
return exactly an empty context_blocks list. Return only the structured
NarrativePlan. omitted_fact_ids must contain only narratable facts that are not
cited by any returned block. Never put a cited fact_id in omitted_fact_ids."""


class NarrativeVerificationError(ValueError):
    """Raised when narrative text is not deterministically grounded."""


def _load_nearest_env(start_dir: Path) -> Path | None:
    for directory in [start_dir, *start_dir.parents]:
        env_path = directory / ".env"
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


def _normalized_number(value: str) -> str:
    try:
        numeric = float(value.replace(",", ""))
    except ValueError:
        return value.lstrip("+")
    if abs(numeric) < 1e-12:
        numeric = 0.0
    return f"{numeric:.12g}"


def _text_numbers(text: str) -> list[str]:
    return re.findall(r"(?<![A-Za-z])[-+]?\d[\d,]*(?:\.\d+)?", text)


def _narrative_blocks(plan: NarrativePlan) -> list[NarrativeBlock]:
    blocks = [plan.headline]
    if plan.kpi_label is not None:
        blocks.append(plan.kpi_label)
    blocks.extend(plan.context_blocks)
    return blocks


def _required_context_fact_ids(
    packet: dict[str, Any],
    available_fact_ids: set[str],
) -> list[str]:
    required = [
        fact_id
        for fact_id in (
            "comparison.series_summary",
            "multi_source.summary",
            "infrastructure.category_availability",
            "gauge.threshold_relation",
        )
        if fact_id in available_fact_ids
    ]
    for fact_id in packet.get("intent_required_context_fact_ids") or []:
        fact_id = str(fact_id)
        if fact_id in available_fact_ids and fact_id not in required:
            required.append(fact_id)
    kg_context_fact_ids = [
        str(fact_id)
        for fact_id in packet.get("kg_narratable_fact_ids") or []
        if str(fact_id) in available_fact_ids
    ]
    if len(required) < 2 and kg_context_fact_ids:
        required.append(kg_context_fact_ids[0])
    return required[:2]


def narrative_prompt_context(packet: dict[str, Any]) -> dict[str, Any]:
    validate_fact_packet(packet)
    facts = []
    for fact in packet.get("facts") or []:
        if not fact.get("narratable"):
            continue
        facts.append(
            {
                "fact_id": fact.get("fact_id"),
                "kind": fact.get("kind"),
                "label": fact.get("label"),
                "value": fact.get("value"),
                "unit": fact.get("unit"),
                "display": fact.get("display"),
                "claim_tags": fact.get("claim_tags") or [],
                "source_ref": fact.get("source_ref"),
                "derived_from": fact.get("derived_from") or [],
            }
        )
    context_evidence_fact_ids = [
        str(fact["fact_id"])
        for fact in facts
        if str(fact["fact_id"])
        not in {"request.topic", "request.location", "request.type", "hero.value"}
    ]
    required_context_fact_ids = _required_context_fact_ids(
        packet,
        {str(fact["fact_id"]) for fact in facts},
    )
    communication_intent = packet.get("communication_intent") or {}
    return {
        "fact_packet_sha256": packet["packet_sha256"],
        "facts": facts,
        "allowed_claim_tags": packet.get("allowed_claim_tags") or [],
        "forbidden_claims": packet.get("forbidden_claims") or [],
        "freshness_gate": packet.get("freshness_gate") or {},
        "constraints": packet.get("narrative_policy") or {},
        "communication_intent": {
            key: list(communication_intent.get(key) or [])
            for key in (
                "audiences",
                "communication_goals",
                "analytical_focus",
                "guidance_topics",
                "svi_themes",
                "presentation",
            )
        },
        "context_policy": {
            "context_evidence_fact_ids": context_evidence_fact_ids,
            "required_context_fact_ids": required_context_fact_ids,
            "context_blocks_must_be_empty": not context_evidence_fact_ids,
            "instruction": (
                "Cite every required_context_fact_id in context. If there are two, "
                "return two context blocks and cite one required fact in each. After "
                "that, leave any remaining context slot empty unless it cites other "
                "context evidence. Never create context from only request metadata "
                "or hero.value."
            ),
        },
    }


def validate_narrative_plan(
    payload: dict[str, Any] | NarrativePlan,
    packet: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Reject uncited or altered claims; never repair model-authored text."""

    validate_fact_packet(packet)
    plan = payload if isinstance(payload, NarrativePlan) else NarrativePlan.model_validate(payload)
    facts = {
        str(fact.get("fact_id")): fact
        for fact in packet.get("facts") or []
        if fact.get("fact_id")
    }
    failures: list[str] = []
    cited_ids: set[str] = set()
    context_cited_ids: set[str] = set()
    blocks = _narrative_blocks(plan)

    if plan.headline.role != "headline":
        failures.append("headline.role_must_be_headline")
    if len(plan.headline.text) > 96:
        failures.append("headline.exceeds_96_characters")
    if plan.kpi_label is not None and plan.kpi_label.role != "kpi_label":
        failures.append("kpi_label.role_must_be_kpi_label")
    if any(block.role != "context" for block in plan.context_blocks):
        failures.append("context_blocks.role_must_be_context")

    hero_exists = "hero.value" in facts
    if hero_exists and plan.kpi_label is None:
        failures.append("kpi_label_required_when_hero_fact_exists")
    if plan.kpi_label is not None and "hero.value" not in plan.kpi_label.fact_ids:
        failures.append("kpi_label_must_cite_hero.value")
    if plan.kpi_label is not None and hero_exists:
        hero_numbers = {
            _normalized_number(str(token))
            for token in (
                facts["hero.value"].get("value_numeric_tokens")
                or facts["hero.value"].get("numeric_tokens")
                or []
            )
        }
        repeated_numbers = {
            _normalized_number(token)
            for token in _text_numbers(plan.kpi_label.text)
            if _normalized_number(token) in hero_numbers
        }
        if repeated_numbers:
            failures.append(
                "kpi_label_must_not_repeat_hero_value:"
                + ",".join(sorted(repeated_numbers))
            )
        pipeline_terms = re.findall(
            r"\b(retrieved|records?|rows?|database|data\s+points?|available\s+data)\b",
            plan.kpi_label.text.lower(),
        )
        if pipeline_terms:
            failures.append(
                "kpi_label_uses_pipeline_language:"
                + ",".join(dict.fromkeys(pipeline_terms))
            )
        generic_tally_terms = re.findall(
            r"\b(counts?|number\s+of)\b",
            plan.kpi_label.text.lower(),
        )
        if generic_tally_terms:
            failures.append(
                "kpi_label_uses_generic_tally_language:"
                + ",".join(dict.fromkeys(generic_tally_terms))
            )
        if re.search(r"\bmapped\b", plan.kpi_label.text.lower()):
            if "request.type" not in plan.kpi_label.fact_ids:
                failures.append("kpi_label_mapped_claim_must_cite_request.type")
        hero_label = str(facts["hero.value"].get("label") or "").lower()
        kpi_text = plan.kpi_label.text.lower()
        if "difference in period precipitation totals" in hero_label:
            if not re.search(r"\b(total|period)\b", kpi_text) or not re.search(
                r"\b(difference|gap)\b",
                kpi_text,
            ):
                failures.append(
                    "kpi_label_must_describe_period_total_difference"
                )
            if re.search(r"\b(spread|range|variability)\b", kpi_text):
                failures.append(
                    "kpi_label_uses_range_language_for_total_difference"
                )
        elif "difference in monthly precipitation range" in hero_label:
            if not re.search(r"\b(range|spread|variability)\b", kpi_text):
                failures.append(
                    "kpi_label_must_describe_precipitation_range_difference"
                )
            if re.search(r"\btotals?\b", kpi_text):
                failures.append(
                    "kpi_label_uses_total_language_for_range_difference"
                )
        elif "percentile" in hero_label:
            if not re.search(r"\bpercentile\b", kpi_text):
                failures.append("kpi_label_must_describe_indicator_percentile")
            if re.search(r"\b(share|percentage|proportion|rate)\b", kpi_text):
                failures.append("kpi_label_recasts_percentile_as_absolute_measure")
            source_label = str(facts["hero.value"].get("label") or "")
            hero_subject = (
                source_label.rsplit(":", 1)[1].strip()
                if ":" in source_label
                else ""
            )
            if hero_subject and hero_subject.casefold() not in kpi_text.casefold():
                failures.append(
                    "kpi_label_missing_percentile_subject:" + hero_subject
                )
            if re.search(
                r"\bpercentile\s+(?:leads?|tops?|outpaces?|exceeds?)\s+"
                r"(?:19|20)\d{2}\b",
                plan.headline.text.lower(),
            ):
                failures.append("headline_uses_year_as_comparison_object")

    forbidden_claims = [
        str(item).lower() for item in packet.get("forbidden_claims") or [] if item
    ]
    observation_period_display = str(
        (facts.get("observation.period") or {}).get("display") or ""
    ).lower()
    for index, block in enumerate(blocks):
        block_name = f"{block.role}[{index}]"
        process_terms = re.findall(
            r"\b(requested|retrieved|supplied|database|rows?|available\s+data|"
            r"data\s+points?|data\s+targets?|indicator\s+fields?|"
            r"user\s+requirements?|factpacket)\b",
            block.text.lower(),
        )
        if process_terms:
            failures.append(
                f"{block_name}.public_copy_uses_pipeline_language:"
                + ",".join(dict.fromkeys(process_terms))
            )
        if block.role == "context" and set(block.fact_ids).issubset(
            {"request.topic", "request.location", "request.type", "hero.value"}
        ):
            failures.append(f"{block_name}.request_metadata_is_not_story_context")
        cited_facts = []
        for fact_id in block.fact_ids:
            fact = facts.get(fact_id)
            if not fact:
                failures.append(f"{block_name}.unknown_fact_id:{fact_id}")
                continue
            if not fact.get("narratable"):
                failures.append(f"{block_name}.non_narratable_fact:{fact_id}")
                continue
            cited_facts.append(fact)
            cited_ids.add(fact_id)
            if block.role == "context":
                context_cited_ids.add(fact_id)

        supported_tags = {
            str(tag)
            for fact in cited_facts
            for tag in fact.get("claim_tags") or []
        }
        unsupported_tags = [tag for tag in block.claim_tags if tag not in supported_tags]
        if unsupported_tags:
            failures.append(
                f"{block_name}.unsupported_claim_tags:{','.join(unsupported_tags)}"
            )

        allowed_numbers = {
            _normalized_number(str(token))
            for fact in cited_facts
            for token in fact.get("numeric_tokens") or []
        }
        for token in _text_numbers(block.text):
            if _normalized_number(token) not in allowed_numbers:
                failures.append(f"{block_name}.ungrounded_number:{token}")

        lowered = block.text.lower()
        if (
            re.search(r"\bannual\b", observation_period_display)
            and re.search(r"\b(monthly|month-to-month)\b", lowered)
        ):
            failures.append(
                f"{block_name}.monthly_claim_for_annual_observations"
            )
        hero_label = str((facts.get("hero.value") or {}).get("label") or "").lower()
        if "hero.value" in block.fact_ids and "percentile" in hero_label:
            absolute_measure_terms = re.findall(
                r"\b(share|percentage|proportion|rate)\b",
                lowered,
            )
            if absolute_measure_terms:
                failures.append(
                    f"{block_name}.recasts_percentile_as_absolute_measure:"
                    + ",".join(dict.fromkeys(absolute_measure_terms))
                )
            cited_hero_numbers = {
                _normalized_number(token)
                for token in _text_numbers(block.text)
                if _normalized_number(token)
                in {
                    _normalized_number(str(value))
                    for value in (
                        facts["hero.value"].get("value_numeric_tokens")
                        or facts["hero.value"].get("numeric_tokens")
                        or []
                    )
                }
            }
            if cited_hero_numbers and "percentile" not in lowered:
                failures.append(
                    f"{block_name}.numeric_percentile_missing_metric_name"
                )
            if block.role in {"headline", "kpi_label"} and "%" in block.text:
                failures.append(
                    f"{block_name}.percentile_must_not_use_percent_symbol"
                )
            if re.search(r"\btops?\s+\d", lowered):
                failures.append(
                    f"{block_name}.percentile_cannot_top_numeric_ceiling"
                )
        svi_percentile_fact_ids = {
            "svi.requested_theme_percentiles",
            "svi.requested_theme_highlights",
        }
        if svi_percentile_fact_ids.intersection(block.fact_ids):
            if "%" in block.text:
                failures.append(
                    f"{block_name}.percentile_rank_must_not_use_percent_symbol"
                )
            if re.search(r"\b(percentage|share|proportion|rate)\b", lowered):
                failures.append(
                    f"{block_name}.percentile_rank_recast_as_absolute_measure"
                )
            if re.search(
                r"\b\d+(?:\.\d+)?\s+percentile\b",
                block.text,
                flags=re.IGNORECASE,
            ):
                failures.append(
                    f"{block_name}.percentile_rank_uses_bare_numeric_percentile"
                )
        for phrase in forbidden_claims:
            scan_text = lowered
            if phrase == "critical" and "request.topic" in block.fact_ids:
                topic_value = str(facts["request.topic"].get("value") or "")
                if topic_value == "critical_infrastructure":
                    scan_text = re.sub(
                        r"\bcritical(?:\s+|-)infrastructure\b|\bcritical\s+assets?\b",
                        "",
                        scan_text,
                    )
            if re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", scan_text):
                failures.append(f"{block_name}.forbidden_claim:{phrase}")
        if re.search(r"\b(rising|falling|increasing|decreasing|trend)\b", lowered):
            if "trend" not in supported_tags:
                failures.append(f"{block_name}.trend_without_fact")
        if (
            "category_share" in supported_tags
            and re.search(
                r"\b(lead|leads|leading|largest|highest|dominant|top)\b",
                lowered,
            )
        ):
            failures.append(f"{block_name}.rank_claim_without_rank_fact")
        if re.search(r"\b(above|below|at)\b.{0,35}\b(flood stage|threshold)\b", lowered):
            if "threshold_relation" not in supported_tags:
                failures.append(f"{block_name}.threshold_relation_without_fact")
        if re.search(r"\bofficial\b.{0,35}\b(flood stage|threshold)\b", lowered):
            if "official_threshold" not in supported_tags:
                failures.append(f"{block_name}.official_threshold_without_fact")

    unknown_omitted = [fact_id for fact_id in plan.omitted_fact_ids if fact_id not in facts]
    if unknown_omitted:
        failures.append("unknown_omitted_fact_ids:" + ",".join(unknown_omitted))
    duplicate_use = cited_ids.intersection(plan.omitted_fact_ids)
    if duplicate_use:
        failures.append("facts_both_cited_and_omitted:" + ",".join(sorted(duplicate_use)))
    required_interpretation_fact = (
        "gauge.threshold_relation" if "gauge.threshold_relation" in facts else None
    )
    if (
        required_interpretation_fact
        and required_interpretation_fact not in context_cited_ids
    ):
        failures.append(
            "river_stage_context_must_cite:" + required_interpretation_fact
        )

    location_value = (facts.get("request.location") or {}).get("value")
    if isinstance(location_value, list) and len(location_value) > 1:
        requested_names = [
            re.sub(
                r"\s+County\b",
                "",
                str(item.get("name") or item.get("raw") or ""),
                flags=re.IGNORECASE,
            ).strip()
            for item in location_value
            if isinstance(item, dict)
        ]
        missing_names = [
            name
            for name in requested_names
            if name and name.lower() not in plan.headline.text.lower()
        ]
        if missing_names:
            failures.append(
                "headline_missing_requested_locations:" + ",".join(missing_names)
            )

    if (
        "comparison.series_summary" in facts
        and "comparison.series_summary" not in context_cited_ids
    ):
        failures.append(
            "comparison_context_must_cite:comparison.series_summary"
        )
    comparison_fact = facts.get("comparison.series_summary") or {}
    comparison_intent = str((comparison_fact.get("value") or {}).get("intent") or "")
    comparison_context_text = " ".join(
        block.text.lower()
        for block in plan.context_blocks
        if "comparison.series_summary" in block.fact_ids
    )
    if comparison_intent == "change_timing":
        if not re.search(r"\b(rise|rose|increase)\b", comparison_context_text):
            failures.append("comparison_context_missing_change_timing_rise")
        if not re.search(r"\b(fall|fell|decrease)\b", comparison_context_text):
            failures.append("comparison_context_missing_change_timing_fall")
        if re.search(r"\b(totals?|wetter|matched periods?)\b", comparison_context_text):
            failures.append("comparison_context_uses_wrong_metric_for_change_timing")
    elif comparison_intent == "wetter_periods":
        if "wetter" not in comparison_context_text or "matched" not in comparison_context_text:
            failures.append("comparison_context_missing_wetter_periods_intent")
        if re.search(r"\blarger total\b", comparison_context_text):
            failures.append("comparison_context_uses_wrong_metric_for_wetter_periods")
    elif comparison_intent == "variability":
        if "range" not in comparison_context_text:
            failures.append("comparison_context_missing_variability_range")
        if re.search(r"\btotals?\b", comparison_context_text):
            failures.append("comparison_context_uses_total_for_variability")

    if comparison_intent:
        headline_text = plan.headline.text.lower()
        series_statistics = comparison_fact.get("value", {}).get(
            "series_statistics"
        ) or []
        ranges = [
            (
                str(row.get("series") or ""),
                float(row.get("range") or 0),
            )
            for row in series_statistics
            if isinstance(row, dict) and row.get("series")
        ]
        if "comparison.series_summary" not in plan.headline.fact_ids:
            failures.append(
                "comparison_headline_must_cite:comparison.series_summary"
            )
        range_comparative = re.search(
            r"\b(wider|greater|larger|exceeds?|exceeded)\b",
            headline_text,
        )
        if (
            len(ranges) >= 2
            and ranges[0][1] != ranges[1][1]
            and range_comparative
            and re.search(r"\b(range|spread|variability)\b", headline_text)
        ):
            expected_name = max(ranges[:2], key=lambda item: item[1])[0]
            prefix = headline_text[: range_comparative.start()]
            preceding_names = [
                (name, prefix.rfind(name.lower()))
                for name, _value in ranges[:2]
                if prefix.rfind(name.lower()) >= 0
            ]
            claimed_name = (
                max(preceding_names, key=lambda item: item[1])[0]
                if preceding_names
                else None
            )
            if claimed_name and claimed_name.lower() != expected_name.lower():
                failures.append(
                    "comparison_headline_wrong_variability_direction:"
                    f"{claimed_name}->{expected_name}"
                )
        if comparison_intent == "variability" and "range" not in headline_text:
            failures.append("comparison_headline_missing_variability_range")
        elif comparison_intent == "variability":
            if len(ranges) >= 2 and ranges[0][1] != ranges[1][1]:
                wider_name = max(ranges[:2], key=lambda item: item[1])[0]
                if wider_name.lower() not in headline_text or not re.search(
                    r"\b(wider|greater|larger|exceeds?|exceeded)\b",
                    headline_text,
                ):
                    failures.append(
                        "comparison_headline_missing_variability_direction"
                    )
        elif comparison_intent == "wetter_periods" and "wetter" not in headline_text:
            failures.append("comparison_headline_missing_wetter_periods_intent")
        elif comparison_intent == "change_timing" and not re.search(
            r"\b(rise|rose|fall|fell|change)", headline_text
        ):
            failures.append("comparison_headline_missing_change_timing_intent")
    if (
        "infrastructure.category_availability" in facts
        and "infrastructure.category_availability" not in context_cited_ids
    ):
        failures.append(
            "infrastructure_context_must_cite:infrastructure.category_availability"
        )
    if (
        "multi_source.summary" in facts
        and "multi_source.summary" not in context_cited_ids
    ):
        failures.append("multi_source_context_must_cite:multi_source.summary")
    for required_fact_id in _required_context_fact_ids(
        packet,
        set(facts),
    ):
        if required_fact_id not in context_cited_ids:
            failures.append(
                "required_context_must_cite:" + required_fact_id
            )
    explicit_years = [
        str(year)
        for year in (packet.get("requested_time_context") or {}).get("years") or []
    ]
    if explicit_years and "observation.period" in facts:
        cited_text = " ".join(block.text for block in blocks)
        if "observation.period" not in cited_ids:
            failures.append("explicit_year_scope_must_cite:observation.period")
        for year in explicit_years:
            if year not in cited_text:
                failures.append("explicit_year_scope_missing_year:" + year)

    def normalized_story_text(value: str) -> str:
        return re.sub(
            r"\s+",
            " ",
            value.casefold().replace("&", " and "),
        ).strip()

    context_text_by_fact = {
        fact_id: " ".join(
            block.text
            for block in plan.context_blocks
            if fact_id in block.fact_ids
        )
        for fact_id in (
            "svi.requested_theme_percentiles",
            "svi.requested_theme_highlights",
        )
        if fact_id in facts
    }
    for fact_id, context_text in context_text_by_fact.items():
        normalized_context = normalized_story_text(context_text)
        context_numbers = {
            _normalized_number(token) for token in _text_numbers(context_text)
        }
        for item in facts[fact_id].get("value") or []:
            if not isinstance(item, dict):
                continue
            label_fields = (
                ("theme",)
                if fact_id == "svi.requested_theme_percentiles"
                else ("indicator",)
            )
            for label_field in label_fields:
                label = str(item.get(label_field) or "")
                if label and normalized_story_text(label) not in normalized_context:
                    failures.append(f"{fact_id}.missing_item:{label}")
            percentile = item.get("percentile")
            if percentile is not None and _normalized_number(
                str(percentile)
            ) not in context_numbers:
                failures.append(
                    f"{fact_id}.missing_percentile:{percentile}"
                )
    if "multi_source.summary" in facts:
        multi_source_context = " ".join(
            block.text.strip()
            for block in plan.context_blocks
            if "multi_source.summary" in block.fact_ids
        ).strip()
        if len(multi_source_context) > 170:
            failures.append("multi_source_context_exceeds_170_characters")
        if multi_source_context and not re.search(r"[.!?]$", multi_source_context):
            failures.append("multi_source_context_must_end_with_punctuation")
        if re.search(
            r"\b(?:and|or|with|at|of|largest land-use|largest land-cover)\s*[.!?]?$",
            multi_source_context,
            flags=re.IGNORECASE,
        ):
            failures.append("multi_source_context_ends_with_incomplete_phrase")
        if any(
            len(decimal) > 2
            for decimal in re.findall(
                r"\d+\.(\d+)%",
                multi_source_context,
            )
        ):
            failures.append("multi_source_percentage_exceeds_two_decimals")

    if failures:
        raise NarrativeVerificationError(
            "NarrativePlan failed deterministic verification: " + "; ".join(failures)
        )
    normalized = plan.model_dump(mode="json")
    return normalized, {
        "status": "pass",
        "method": "fact_id_claim_tag_numeric_token_verifier_v1",
        "fact_packet_sha256": packet["packet_sha256"],
        "block_count": len(blocks),
        "cited_fact_ids": sorted(cited_ids),
        "forbidden_claim_scan": "pass",
        "numeric_grounding_scan": "pass",
        "validator_action": "accept_or_reject_only",
    }


def _compact_number(value: Any) -> str:
    numeric = float(value)
    return f"{numeric:.2f}".rstrip("0").rstrip(".")


def _human_join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    if len(items) == 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def _baseline_context_text(fact_id: str, fact: dict[str, Any]) -> str:
    values = [item for item in fact.get("value") or [] if isinstance(item, dict)]
    if fact_id == "svi.requested_theme_percentiles" and values:
        items = [
            f"{item['theme']} {_compact_number(item['percentile'])}"
            for item in values
            if item.get("theme") and item.get("percentile") is not None
        ]
        return "SVI theme percentile ranks are " + _human_join(items) + "."
    if fact_id == "svi.requested_theme_highlights" and values:
        items = [
            f"{item['indicator']} {_compact_number(item['percentile'])}"
            for item in values
            if item.get("indicator") and item.get("percentile") is not None
        ]
        return (
            "The highest indicator percentile ranks by theme are "
            + _human_join(items)
            + "."
        )
    return str(fact["display"])


def _baseline_plan(packet: dict[str, Any]) -> NarrativePlan:
    facts = {
        str(fact.get("fact_id")): fact
        for fact in packet.get("facts") or []
        if fact.get("fact_id")
    }
    topic = facts["request.topic"]
    location = facts["request.location"]
    historical = facts.get("observation.period")
    location_value = location.get("value")
    requested_names = [
        re.sub(
            r"\s+County\b",
            "",
            str(item.get("name") or item.get("raw") or ""),
            flags=re.IGNORECASE,
        ).strip()
        for item in location_value
        if isinstance(item, dict)
    ] if isinstance(location_value, list) else []
    if len(requested_names) > 1:
        headline_text = f"{' vs '.join(requested_names)} {topic['display']}"
    else:
        headline_text = f"{topic['display']} | {location['display']}"
    headline_tags = ["topic", "location"]
    headline_ids = ["request.topic", "request.location"]
    if historical:
        if len(requested_names) > 1:
            headline_text = f"{' vs '.join(requested_names)} {topic['display']} Record"
        else:
            headline_text = f"{topic['display']} Record | {location['display']}"
        headline_tags.append("historical_scope")
        headline_ids.append("observation.period")
    period_year_match = re.search(
        r"\b((?:19|20)\d{2})\b",
        str((historical or {}).get("display") or ""),
    )
    period_year = period_year_match.group(1) if period_year_match else None
    if facts.get("rainfall.multi_year_trend") and period_year:
        headline_text = f"{location['display']} Rainfall in {period_year}"
        headline_tags = ["topic", "location", "historical_scope"]
        headline_ids = [
            "request.topic",
            "request.location",
            "observation.period",
        ]
    if facts.get("svi.requested_theme_percentiles") and period_year:
        headline_text = f"{location['display']}: {period_year} SVI Profile"
        headline_tags = ["topic", "location", "historical_scope"]
        headline_ids = [
            "request.topic",
            "request.location",
            "observation.period",
        ]
    multi_source = facts.get("multi_source.summary")
    if multi_source:
        headline_text = f"Multi-Source Risk Evidence | {location['display']}"
        headline_tags = ["location", "multi_source_summary", "retrieval_scope"]
        headline_ids = ["request.location", "multi_source.summary"]
    comparison = facts.get("comparison.series_summary")
    if comparison and not multi_source:
        comparison_value = comparison.get("value") or {}
        comparison_intent = str(comparison_value.get("intent") or "")
        left_name = requested_names[0] if requested_names else "First series"
        right_name = requested_names[1] if len(requested_names) > 1 else "Second series"
        if comparison_intent == "variability":
            statistics_rows = comparison_value.get("series_statistics") or []
            ranges = [
                (
                    str(row.get("series") or ""),
                    float(row.get("range") or 0),
                )
                for row in statistics_rows
                if isinstance(row, dict) and row.get("series")
            ]
            if len(ranges) >= 2 and ranges[0][1] != ranges[1][1]:
                higher, lower = sorted(ranges[:2], key=lambda item: item[1], reverse=True)
                headline_text = f"{higher[0]}'s Rainfall Range Exceeds {lower[0]}'s"
            else:
                headline_text = f"{left_name} and {right_name} Rainfall Ranges Match"
        elif comparison_intent == "wetter_periods":
            left_count = int(comparison_value.get("left_higher_period_count") or 0)
            right_count = int(comparison_value.get("right_higher_period_count") or 0)
            left_name = str(comparison_value.get("left_series") or left_name)
            right_name = str(comparison_value.get("right_series") or right_name)
            if left_count == right_count:
                headline_text = f"{left_name} and {right_name} Split Wetter Months"
            else:
                wetter_name = left_name if left_count > right_count else right_name
                other_name = right_name if left_count > right_count else left_name
                headline_text = f"{wetter_name} Was Wetter More Often Than {other_name}"
        elif comparison_intent == "change_timing":
            headline_text = f"{left_name} and {right_name} Rainfall Rises and Falls"
        else:
            headline_text = f"{left_name} and {right_name} Rainfall Compared"
        if len(requested_names) > 2:
            joined_names = (
                ", ".join(requested_names[:-1])
                + f", and {requested_names[-1]}"
            )
            headline_text = f"{joined_names}: {topic['display']} Compared"
        headline_tags = list(comparison.get("claim_tags") or ["comparison"])
        headline_tags.extend(["topic", "location"])
        headline_tags = list(dict.fromkeys(headline_tags))
        headline_ids = [
            "request.topic",
            "request.location",
            "comparison.series_summary",
        ]
    if len(headline_text) > 96:
        if comparison:
            intent_label = {
                "variability": "Rainfall Range",
                "wetter_periods": "Wetter Months",
                "change_timing": "Rainfall Change",
            }.get(comparison_intent, "Rainfall Compared")
            headline_text = f"{left_name} vs {right_name}: {intent_label}"
        else:
            headline_text = f"{location['display']}: {topic['display']}"

    hero = facts.get("hero.value")
    kpi = None
    if hero:
        kpi_text = str(hero.get("label") or "Key value")
        kpi_text = re.sub(
            r"\b(retrieved|records?|rows?|database|data\s+points?|available\s+data)\b",
            "",
            kpi_text,
            flags=re.IGNORECASE,
        )
        kpi_text = re.sub(r"\s+", " ", kpi_text).strip(" :-") or "Key value"
        kpi_fact_ids = ["hero.value"]
        if str(hero.get("unit") or "").lower() == "records":
            topic_value = str(topic.get("value") or "")
            topic_display = str(topic.get("display") or "Observed items")
            request_type = str((facts.get("request.type") or {}).get("value") or "")
            kpi_fact_ids.append("request.topic")
            is_map = "map" in request_type
            if is_map and "request.type" in facts:
                kpi_fact_ids.append("request.type")
            if topic_value == "critical_infrastructure":
                kpi_text = "Critical assets mapped" if is_map else "Critical assets documented"
            elif is_map:
                kpi_text = f"{topic_display} locations mapped"
            else:
                kpi_text = f"{topic_display} documented"
        kpi = NarrativeBlock(
            role="kpi_label",
            text=kpi_text,
            fact_ids=kpi_fact_ids,
            claim_tags=list(hero.get("claim_tags") or ["observation_value"]),
            treatment="inline",
        )

    context: list[NarrativeBlock] = []
    if comparison:
        context.append(
            NarrativeBlock(
                role="context",
                text=str(comparison["display"]),
                fact_ids=["comparison.series_summary"],
                claim_tags=list(
                    comparison.get("claim_tags")
                    or ["comparison", "series_summary"]
                ),
                treatment="callout",
            )
        )
    if multi_source and len(context) < 2:
        context.append(
            NarrativeBlock(
                role="context",
                text=str(multi_source["display"]),
                fact_ids=["multi_source.summary"],
                claim_tags=list(
                    multi_source.get("claim_tags")
                    or ["multi_source_summary", "retrieval_scope"]
                ),
                treatment="callout",
            )
        )
    category_availability = facts.get("infrastructure.category_availability")
    if category_availability and len(context) < 2:
        context.append(
            NarrativeBlock(
                role="context",
                text=str(category_availability["display"]),
                fact_ids=["infrastructure.category_availability"],
                claim_tags=list(
                    category_availability.get("claim_tags")
                    or ["category_availability", "retrieval_scope"]
                ),
                treatment="callout",
            )
        )
    relation = facts.get("gauge.threshold_relation")
    if relation and len(context) < 2:
        context.append(
            NarrativeBlock(
                role="context",
                text=str(relation["display"]),
                fact_ids=["gauge.threshold_relation", "hero.value", "gauge.threshold.minor"],
                claim_tags=["observation_value", "official_threshold", "threshold_relation"],
                treatment="callout",
            )
        )
    existing_context_fact_ids = {
        fact_id
        for block in context
        for fact_id in block.fact_ids
    }
    for fact_id in _required_context_fact_ids(packet, set(facts)):
        if len(context) >= 2 or fact_id in existing_context_fact_ids:
            continue
        intent_fact = facts.get(fact_id)
        if not intent_fact:
            continue
        context.append(
            NarrativeBlock(
                role="context",
                text=_baseline_context_text(fact_id, intent_fact),
                fact_ids=[fact_id],
                claim_tags=list(intent_fact.get("claim_tags") or []),
                treatment="callout",
            )
        )
        existing_context_fact_ids.add(fact_id)
    if not relation and len(context) < 2:
        time_fact = facts.get("observation.time") or historical
        gauge = facts.get("gauge.identity")
        if time_fact and gauge:
            context.append(
                NarrativeBlock(
                    role="context",
                    text=f"{time_fact['display']} at {gauge['display']}.",
                    fact_ids=[time_fact["fact_id"], "gauge.identity"],
                    claim_tags=list(
                        dict.fromkeys(
                            list(time_fact.get("claim_tags") or []) + ["gauge_identity"]
                        )
                    ),
                    treatment="caption",
                )
            )
        elif time_fact and len(context) < 2:
            context.append(
                NarrativeBlock(
                    role="context",
                    text=str(time_fact["display"]),
                    fact_ids=[time_fact["fact_id"]],
                    claim_tags=list(time_fact.get("claim_tags") or ["freshness"]),
                    treatment="caption",
                )
            )
    used = set(headline_ids)
    if kpi:
        used.update(kpi.fact_ids)
    for block in context:
        used.update(block.fact_ids)
    omitted = [
        fact_id
        for fact_id, fact in facts.items()
        if fact.get("narratable") and fact_id not in used
    ]
    return NarrativePlan(
        angle="Answer the requested comparison or status using only verified facts and observation context.",
        headline=NarrativeBlock(
            role="headline",
            text=headline_text,
            fact_ids=headline_ids,
            claim_tags=headline_tags,
            treatment="display",
        ),
        kpi_label=kpi,
        context_blocks=context,
        omitted_fact_ids=omitted,
    )


def baseline_narrative_contract(packet: dict[str, Any]) -> dict[str, Any]:
    plan, validation = validate_narrative_plan(_baseline_plan(packet), packet)
    return {
        "authority": "deterministic_fact_safe_baseline",
        "method": "fact_packet_baseline_composer_v2_requirement_alignment",
        "model": None,
        "prompt_version": None,
        "fact_packet_sha256": packet["packet_sha256"],
        "plan": plan,
        "plan_sha256": sha256_json(plan),
        "validation": validation,
        "raw_records_received": False,
        "protective_guidance_change_authority": False,
    }


def generate_llm_narrative(
    packet: dict[str, Any],
    *,
    model: str = DEFAULT_NARRATIVE_MODEL,
    max_attempts: int = 6,
) -> dict[str, Any]:
    """Generate one bounded NarrativePlan and deterministically accept or reject it."""

    context = narrative_prompt_context(packet)
    env_path = _load_nearest_env(Path(__file__).resolve().parent)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        location = str(env_path) if env_path else "the project root .env"
        raise NarrativeVerificationError(f"OPENAI_API_KEY is not available from {location}.")
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise NarrativeVerificationError("The openai package is required for narrative planning.") from exc

    selected_model = str(model or "").strip()
    if not selected_model:
        raise NarrativeVerificationError("The narrative model cannot be empty.")
    client = OpenAI(api_key=api_key)
    feedback: str | None = None
    rejected_plan: dict[str, Any] | None = None
    last_error: Exception | None = None
    started = perf_counter()
    usage_totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}

    for attempt in range(1, max_attempts + 1):
        prompt: dict[str, Any] = {"fact_context": context}
        if feedback:
            prompt.update(
                {
                    "previous_validation_failure": feedback,
                    "rejected_plan": rejected_plan,
                    "instruction": (
                        "Return a complete repaired plan. Remove unsupported wording, copy every "
                        "number exactly from cited facts, cite only existing narratable fact_ids, "
                        "ensure every claim_tag is supported by those cited facts, and remove every "
                        "cited fact_id from omitted_fact_ids. Cite every fact ID listed in "
                        "fact_context.context_policy.required_context_fact_ids in context. Remove "
                        "all process-language terms named by validation. Write percentile ranks "
                        "without a percent sign and retain the named subject in KPI labels."
                    ),
                }
            )
        parsed: NarrativePlan | None = None
        try:
            response = client.responses.parse(
                model=selected_model,
                input=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                ],
                text_format=NarrativePlan,
                max_output_tokens=3000,
            )
            usage = getattr(response, "usage", None)
            for field in usage_totals:
                usage_totals[field] += int(getattr(usage, field, 0) or 0) if usage else 0
            parsed = response.output_parsed
            if parsed is None:
                raise NarrativeVerificationError("OpenAI returned no parsed NarrativePlan.")
            plan, validation = validate_narrative_plan(parsed, packet)
            return {
                "authority": "openai_llm",
                "method": "responses_api_structured_output_single_planner",
                "model": selected_model,
                "prompt_version": NARRATIVE_PROMPT_VERSION,
                "response_id": response.id,
                "attempt_count": attempt,
                "generation_elapsed_seconds": round(perf_counter() - started, 3),
                "usage": usage_totals,
                "fact_packet_sha256": packet["packet_sha256"],
                "prompt_context_sha256": sha256_json(context),
                "plan": plan,
                "plan_sha256": sha256_json(plan),
                "validation": validation,
                "raw_records_received": False,
                "protective_guidance_change_authority": False,
                "multi_agent_checker_used": False,
            }
        except (NarrativeVerificationError, ValidationError) as exc:
            last_error = exc
            feedback = str(exc)
            rejected_plan = parsed.model_dump(mode="json") if parsed is not None else None
        except Exception as exc:
            raise NarrativeVerificationError(
                f"OpenAI narrative generation failed: {type(exc).__name__}: {exc}"
            ) from exc

    raise NarrativeVerificationError(
        f"OpenAI did not produce a verified NarrativePlan after {max_attempts} attempts: {last_error}"
    )
