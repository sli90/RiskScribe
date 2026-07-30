"""Independent post-render review and fact-locked Phase 4 revision."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

try:
    from .phase4_contract import (
        Phase4InputError,
        extract_data_context,
        immutable_registry,
        load_json,
        sha256_file,
        sha256_json,
    )
    from .phase4_decoration_llm import load_nearest_env
    from .phase4_renderer import render_phase4_from_files
except ImportError:
    from phase4_contract import (
        Phase4InputError,
        extract_data_context,
        immutable_registry,
        load_json,
        sha256_file,
        sha256_json,
    )
    from phase4_decoration_llm import load_nearest_env
    from phase4_renderer import render_phase4_from_files


DEFAULT_SEMANTIC_REVIEW_MODEL = "gpt-5.6-luna"
DEFAULT_VISUAL_REVIEW_MODEL = "gpt-5.6-sol"
DEFAULT_SYNTHESIS_MODEL = "gpt-5.6-terra"
SEMANTIC_PROMPT_VERSION = "phase5_semantic_reviewer_v1"
VISUAL_PROMPT_VERSION = "phase5_visual_reviewer_v2_capability_bound"
SYNTHESIS_PROMPT_VERSION = "phase5_revision_synthesis_v2_capability_bound"
SEVERITY_ORDER = {"info": 0, "minor": 1, "major": 2, "blocking": 3}
MUTABLE_TARGETS = {
    "layout",
    "palette",
    "typography",
    "chart_style",
    "decoration",
}
MUTABLE_CAPABILITIES = {
    "layout": (
        "Move or resize existing mutable regions within the selected scaffold, minimum "
        "sizes, collision rules, and bounded edge-shift limits."
    ),
    "palette": "Change validated page, surface, text, accent, grid, and chart colors.",
    "typography": (
        "Change font family, headline/body weight, and headline treatment only; there is "
        "no arbitrary chart-label, legend, axis, or footer font-size control."
    ),
    "chart_style": (
        "Change plot surface/frame, grid and axis emphasis, line weight, marker shape/scale, "
        "mark opacity, value-label emphasis, treemap spacing, bubble outline, or map marker."
    ),
    "decoration": (
        "Change panels, background pattern, edge primitives, and text-free thematic SVG art."
    ),
}


SemanticCategory = Literal[
    "data_accuracy",
    "narrative_accuracy",
    "temporal_scope",
    "location_scope",
    "chart_semantics",
    "chart_labels",
    "source_attribution",
    "guidance_relevance",
    "other_semantic",
]
VisualCategory = Literal[
    "hierarchy",
    "spacing",
    "whitespace",
    "legibility",
    "contrast",
    "chart_readability",
    "decoration",
    "template_fit",
    "other_visual",
]
Severity = Literal["info", "minor", "major", "blocking"]
MutableTarget = Literal[
    "layout",
    "palette",
    "typography",
    "chart_style",
    "decoration",
]


class Phase5ReviewError(RuntimeError):
    """Raised when review contracts or immutable locks fail."""


class SemanticFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: SemanticCategory
    severity: Severity
    evidence: str = Field(min_length=12, max_length=700)
    recommendation: str = Field(min_length=12, max_length=700)


class VisualFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: VisualCategory
    severity: Severity
    evidence: str = Field(min_length=12, max_length=700)
    recommendation: str = Field(min_length=12, max_length=700)


class SemanticAgentReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["pass", "issues_found"]
    summary: str = Field(min_length=12, max_length=700)
    findings: list[SemanticFinding] = Field(default_factory=list, max_length=12)


class VisualAgentReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["pass", "issues_found"]
    summary: str = Field(min_length=12, max_length=700)
    findings: list[VisualFinding] = Field(default_factory=list, max_length=12)


class RevisionInstruction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    finding_ids: list[str] = Field(min_length=1, max_length=12)
    target: MutableTarget
    instruction: str = Field(min_length=12, max_length=700)


class RevisionSynthesis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=12, max_length=700)
    mutable_revision_required: bool
    upstream_revision_required: bool
    mutable_finding_ids: list[str] = Field(default_factory=list, max_length=12)
    upstream_finding_ids: list[str] = Field(default_factory=list, max_length=12)
    instructions: list[RevisionInstruction] = Field(default_factory=list, max_length=12)


SEMANTIC_SYSTEM_PROMPT = """You are the independent semantic and data reviewer for a
public-risk infographic. Review only the supplied requirement, validated entities, compact
retrieval profile, fact packet, immutable content bindings, chart selection, visible text,
and renderer audit. You are blind to the visual review and must reach your own conclusion.

Check whether the output addresses every requested location, series, and time range; whether
headline, KPI, context, guidance, source, chart labels, and chart semantics are supported by
the available data; and whether a viewer could misread what values, points, lines, areas, or
time labels mean. Never infer an official threshold, normal range, severity, trend, or current
condition that is not explicitly supported. Do not review color, spacing, or aesthetics.

Every finding in this review is upstream because rendered wording, facts, chart subtype,
labels, field encodings, sources, and data are immutable during post-render revision. Describe
the exact evidence and the upstream correction needed. Report only concrete defects. Use
major when meaning or requested coverage is materially wrong, blocking when publication
would be unsafe, minor for a limited ambiguity, and info only for a non-defect observation.
Set verdict to pass only when findings is empty. Return only the requested structured review."""


VISUAL_SYSTEM_PROMPT = """You are the independent visual and layout reviewer for a
public-risk infographic. Inspect the attached rendered image at its native aspect ratio and
the compact render metadata. You are blind to the semantic review and must reach your own
conclusion.

Check hierarchy, use of the selected LayoutBank scaffold, excessive blank space, overlap,
clipping, text legibility, contrast, chart readability, alignment, decoration interference,
and whether the page feels intentionally composed rather than mechanically boxed. Findings
must be repairable using only bounded mutable composition, palette, typography, chart
presentation, or decoration. Never ask to add, remove, or rewrite text; alter a number,
source, chart subtype, label, legend meaning, field encoding, mark coordinate, selected
LayoutBank document, or native canvas. Semantic content defects belong to another reviewer.
The available mutable capabilities are included in the metadata; do not recommend a control
the renderer does not expose.

Describe visible evidence precisely and recommend a mutable presentation correction. Use
major when the infographic is materially hard to read or a key region is obscured, blocking
when it cannot be safely viewed, minor for a localized polish issue, and info only for a
non-defect observation. Set verdict to pass only when findings is empty. Return only the
requested structured review."""


SYNTHESIS_SYSTEM_PROMPT = """You are the revision coordinator. Reconcile two independent
reviews without changing their findings. Semantic findings are immutable and must be routed
upstream. Visual findings are eligible for post-render revision. Select every major or
blocking visual finding and optionally select worthwhile minor visual findings. Do not select
info observations.

For selected visual findings, produce concise mutable-only instructions targeting layout,
palette, typography, chart_style, or decoration, using only the supplied capability matrix.
An instruction may group related visual findings, but every selected finding ID must be
covered. Never request new or replacement
wording, values, labels, legends, sources, chart subtype, data encoding, marks, LayoutBank
document, or canvas. Include every semantic finding ID in upstream_finding_ids and no visual
finding there. Set the two required booleans exactly from the corresponding non-empty ID
lists. Return only the requested structured synthesis."""


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _openai_client() -> Any:
    env_path = load_nearest_env(Path(__file__).resolve().parent)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        location = str(env_path) if env_path else "the project root .env"
        raise Phase5ReviewError(f"OPENAI_API_KEY is not available from {location}.")
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise Phase5ReviewError(
            "The openai package is required for Phase 5 review."
        ) from exc
    return OpenAI(api_key=api_key)


def _usage_payload(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage", None)
    return {
        key: int(getattr(usage, key, 0) or 0) if usage else 0
        for key in ("input_tokens", "output_tokens", "total_tokens")
    }


def _normalize_review(
    parsed: SemanticAgentReview | VisualAgentReview,
    *,
    role: Literal["semantic", "visual"],
) -> dict[str, Any]:
    prefix = "SEM" if role == "semantic" else "VIS"
    findings = []
    for index, finding in enumerate(parsed.findings, start=1):
        findings.append(
            {
                "finding_id": f"{prefix}-{index:03d}",
                "scope": "upstream" if role == "semantic" else "mutable",
                **finding.model_dump(mode="json"),
            }
        )
    verdict = "issues_found" if findings else "pass"
    return {
        "verdict": verdict,
        "summary": parsed.summary,
        "findings": findings,
    }


def _run_review_agent(
    *,
    role: Literal["semantic", "visual"],
    context: dict[str, Any],
    model: str,
    image_path: Path | None = None,
    max_attempts: int = 3,
) -> dict[str, Any]:
    client = _openai_client()
    schema = SemanticAgentReview if role == "semantic" else VisualAgentReview
    system_prompt = (
        SEMANTIC_SYSTEM_PROMPT if role == "semantic" else VISUAL_SYSTEM_PROMPT
    )
    prompt_version = (
        SEMANTIC_PROMPT_VERSION if role == "semantic" else VISUAL_PROMPT_VERSION
    )
    user_content: str | list[dict[str, Any]]
    context_text = json.dumps(context, ensure_ascii=False)
    if image_path is None:
        user_content = context_text
    else:
        suffix = image_path.suffix.lower()
        mime = "image/jpeg" if suffix in {".jpg", ".jpeg"} else "image/png"
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        user_content = [
            {"type": "input_text", "text": context_text},
            {
                "type": "input_image",
                "image_url": f"data:{mime};base64,{encoded}",
                "detail": "high",
            },
        ]

    last_error: Exception | None = None
    started = perf_counter()
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.responses.parse(
                model=model,
                input=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
                text_format=schema,
                max_output_tokens=5000,
            )
            parsed = response.output_parsed
            if parsed is None:
                raise Phase5ReviewError("OpenAI returned no parsed review.")
            normalized = _normalize_review(parsed, role=role)
            return {
                "authority": "openai_independent_reviewer",
                "role": f"{role}_reviewer",
                "model": model,
                "prompt_version": prompt_version,
                "response_id": response.id,
                "attempt_count": attempt,
                "generation_elapsed_seconds": round(perf_counter() - started, 3),
                "usage": _usage_payload(response),
                "context_sha256": sha256_json(context),
                "image_sha256": sha256_file(image_path) if image_path else None,
                "independent_input": True,
                "review": normalized,
            }
        except (ValidationError, Phase5ReviewError) as exc:
            last_error = exc
        except Exception as exc:
            raise Phase5ReviewError(
                f"OpenAI {role} review failed: {type(exc).__name__}: {exc}"
            ) from exc
    raise Phase5ReviewError(
        f"OpenAI did not return a valid {role} review after {max_attempts} attempts: "
        f"{last_error}"
    )


def review_semantics(
    context: dict[str, Any],
    *,
    model: str = DEFAULT_SEMANTIC_REVIEW_MODEL,
    max_attempts: int = 3,
) -> dict[str, Any]:
    return _run_review_agent(
        role="semantic",
        context=context,
        model=model,
        max_attempts=max_attempts,
    )


def review_visuals(
    context: dict[str, Any],
    image_path: Path,
    *,
    model: str = DEFAULT_VISUAL_REVIEW_MODEL,
    max_attempts: int = 3,
) -> dict[str, Any]:
    return _run_review_agent(
        role="visual",
        context=context,
        image_path=image_path,
        model=model,
        max_attempts=max_attempts,
    )


def _review_findings(contract: dict[str, Any]) -> list[dict[str, Any]]:
    return list((contract.get("review") or {}).get("findings") or [])


def validate_revision_synthesis(
    proposal: RevisionSynthesis | dict[str, Any],
    semantic_review: dict[str, Any],
    visual_review: dict[str, Any],
) -> dict[str, Any]:
    try:
        parsed = (
            proposal
            if isinstance(proposal, RevisionSynthesis)
            else RevisionSynthesis.model_validate(proposal)
        )
    except ValidationError as exc:
        raise Phase5ReviewError(f"Invalid revision synthesis: {exc}") from exc

    semantic_findings = _review_findings(semantic_review)
    visual_findings = _review_findings(visual_review)
    semantic_ids = {item["finding_id"] for item in semantic_findings}
    visual_ids = {item["finding_id"] for item in visual_findings}
    upstream_ids = set(parsed.upstream_finding_ids)
    mutable_ids = set(parsed.mutable_finding_ids)
    if upstream_ids != semantic_ids:
        raise Phase5ReviewError(
            "Synthesis must route every semantic finding, and only semantic findings, upstream."
        )
    if not mutable_ids.issubset(visual_ids):
        raise Phase5ReviewError("Synthesis referenced an unknown mutable finding ID.")
    required_visual_ids = {
        item["finding_id"]
        for item in visual_findings
        if SEVERITY_ORDER[item["severity"]] >= SEVERITY_ORDER["major"]
    }
    info_visual_ids = {
        item["finding_id"]
        for item in visual_findings
        if item["severity"] == "info"
    }
    if not required_visual_ids.issubset(mutable_ids):
        raise Phase5ReviewError(
            "Synthesis omitted a major or blocking visual finding."
        )
    if mutable_ids & info_visual_ids:
        raise Phase5ReviewError("Informational observations cannot trigger revision.")
    if parsed.upstream_revision_required != bool(upstream_ids):
        raise Phase5ReviewError("upstream_revision_required does not match its ID list.")
    if parsed.mutable_revision_required != bool(mutable_ids):
        raise Phase5ReviewError("mutable_revision_required does not match its ID list.")

    instruction_ids: set[str] = set()
    for instruction in parsed.instructions:
        ids = set(instruction.finding_ids)
        if instruction.target not in MUTABLE_TARGETS:
            raise Phase5ReviewError("Synthesis used an immutable revision target.")
        if not ids or not ids.issubset(mutable_ids):
            raise Phase5ReviewError(
                "Each revision instruction must reference selected mutable findings only."
            )
        instruction_ids.update(ids)
    if instruction_ids != mutable_ids:
        raise Phase5ReviewError(
            "Every selected mutable finding must be covered by an instruction."
        )
    if not mutable_ids and parsed.instructions:
        raise Phase5ReviewError("A no-revision synthesis cannot contain instructions.")
    return parsed.model_dump(mode="json")


def synthesize_revision(
    semantic_review: dict[str, Any],
    visual_review: dict[str, Any],
    *,
    model: str = DEFAULT_SYNTHESIS_MODEL,
    max_attempts: int = 3,
) -> dict[str, Any]:
    client = _openai_client()
    payload: dict[str, Any] = {
        "semantic_review": semantic_review.get("review") or {},
        "visual_review": visual_review.get("review") or {},
        "immutable_policy": {
            "route_upstream": [
                "facts",
                "wording",
                "numbers",
                "labels",
                "sources",
                "chart_subtype",
                "data_encoding",
                "mark_coordinates",
                "layoutbank_document",
                "native_canvas",
            ],
            "mutable_targets": sorted(MUTABLE_TARGETS),
            "mutable_capabilities": MUTABLE_CAPABILITIES,
        },
    }
    last_error: Exception | None = None
    started = perf_counter()
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.responses.parse(
                model=model,
                input=[
                    {"role": "system", "content": SYNTHESIS_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                ],
                text_format=RevisionSynthesis,
                max_output_tokens=5000,
            )
            parsed = response.output_parsed
            if parsed is None:
                raise Phase5ReviewError("OpenAI returned no parsed synthesis.")
            decision = validate_revision_synthesis(
                parsed,
                semantic_review,
                visual_review,
            )
            return {
                "authority": "openai_revision_coordinator",
                "role": "revision_synthesis",
                "model": model,
                "prompt_version": SYNTHESIS_PROMPT_VERSION,
                "response_id": response.id,
                "attempt_count": attempt,
                "generation_elapsed_seconds": round(perf_counter() - started, 3),
                "usage": _usage_payload(response),
                "input_sha256": sha256_json(payload),
                "decision": decision,
            }
        except (ValidationError, Phase5ReviewError) as exc:
            last_error = exc
            payload["previous_validation_failure"] = str(exc)
            payload["repair_instruction"] = (
                "Return a complete corrected synthesis satisfying every deterministic rule."
            )
        except Exception as exc:
            raise Phase5ReviewError(
                f"OpenAI revision synthesis failed: {type(exc).__name__}: {exc}"
            ) from exc
    raise Phase5ReviewError(
        "OpenAI did not produce a valid revision synthesis after "
        f"{max_attempts} attempts: {last_error}"
    )


def _scalar_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def build_data_profile(step2_payload: dict[str, Any]) -> dict[str, Any]:
    """Summarize retrieved records without placing the raw record array in a prompt."""

    retrieval = step2_payload.get("retrieval") or {}
    pipeline_payload = retrieval.get("payload") or {}
    data_retrieval = pipeline_payload.get("data_retrieval") or {}
    profiles: dict[str, Any] = {}
    for target_id, target in sorted((data_retrieval.get("targets") or {}).items()):
        rows = target.get("records") or []
        fields = sorted(
            {
                str(key)
                for row in rows
                if isinstance(row, dict)
                for key in row
            }
        )
        field_profiles: dict[str, Any] = {}
        for field in fields:
            values = [
                row.get(field)
                for row in rows
                if isinstance(row, dict) and row.get(field) is not None
            ]
            unique: dict[str, Any] = {}
            for value in values:
                unique.setdefault(_scalar_key(value), value)
            profile: dict[str, Any] = {
                "non_null_count": len(values),
                "distinct_count": len(unique),
                "value_types": sorted({type(value).__name__ for value in values}),
            }
            numeric = [
                float(value)
                for value in values
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            ]
            if numeric:
                profile["numeric_range"] = {
                    "min": min(numeric),
                    "max": max(numeric),
                }
            unique_values = list(unique.values())
            if 0 < len(unique_values) <= 20 and all(
                isinstance(value, (str, int, float, bool))
                for value in unique_values
            ):
                profile["values"] = unique_values
            elif unique_values:
                profile["value_examples"] = unique_values[:3] + unique_values[-2:]
            if re.search(r"date|time|year|month|period", field, re.IGNORECASE):
                comparable = sorted(str(value) for value in values)
                if comparable:
                    profile["temporal_range"] = {
                        "min": comparable[0],
                        "max": comparable[-1],
                    }
            field_profiles[field] = profile
        profiles[str(target_id)] = {
            "status": target.get("status"),
            "record_count": len(rows),
            "fields": fields,
            "field_profiles": field_profiles,
            "source": target.get("source"),
            "summary": target.get("summary"),
            "semantic_quality": target.get("semantic_quality"),
        }
    return {
        "retrieval_status": data_retrieval.get("status"),
        "resolved_county": data_retrieval.get("resolved_county"),
        "resolved_counties": data_retrieval.get("resolved_counties") or [],
        "targets": profiles,
    }


def visible_svg_text(svg_path: Path) -> list[str]:
    root = ET.parse(svg_path).getroot()
    values = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "text":
            continue
        value = " ".join(" ".join(element.itertext()).split())
        if value:
            values.append(value)
    return values


def _visualization_semantics(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    allowed = {
        "binding_id",
        "renderer",
        "record_count",
        "threshold_count",
        "threshold_provenance",
        "encoding_semantics",
        "derived_display_values",
        "plotted_mark_count",
        "unique_coordinate_count",
        "event_type_counts",
    }
    return [
        {key: item.get(key) for key in sorted(allowed) if key in item}
        for item in manifest.get("visualization_audit") or []
    ]


def build_semantic_review_context(
    *,
    step1_payload: dict[str, Any] | None,
    step2_payload: dict[str, Any],
    step5_payload: dict[str, Any],
    render_manifest: dict[str, Any],
    svg_path: Path,
) -> dict[str, Any]:
    pipeline_payload = ((step2_payload.get("retrieval") or {}).get("payload") or {})
    fact_packet = step2_payload.get("fact_packet") or {}
    narrative = step2_payload.get("narrative_contract") or {}
    return {
        "review_stage": "initial_post_render",
        "raw_request": (
            (step1_payload or {}).get("raw_request")
            or step2_payload.get("raw_request")
            or pipeline_payload.get("user_requirement")
        ),
        "validated_request": (
            (step1_payload or {}).get("record")
            or step2_payload.get("step1_record")
        ),
        "phase2": {
            "time_context": pipeline_payload.get("time_context"),
            "entities": pipeline_payload.get("entities"),
            "data_shape_signature": (
                (pipeline_payload.get("data_shape_signature") or {}).get("compact")
            ),
            "chart_selection": pipeline_payload.get("chart_selection"),
        },
        "fact_packet": {
            "facts": fact_packet.get("facts") or [],
            "requested_time_context": fact_packet.get("requested_time_context"),
            "effective_time_context": fact_packet.get("effective_time_context"),
            "freshness_gate": fact_packet.get("freshness_gate"),
            "forbidden_claims": fact_packet.get("forbidden_claims") or [],
            "packet_sha256": fact_packet.get("packet_sha256"),
        },
        "verified_narrative": {
            "plan": narrative.get("plan"),
            "validation": narrative.get("validation"),
            "plan_sha256": narrative.get("plan_sha256"),
        },
        "immutable_bindings": [
            {
                key: binding.get(key)
                for key in (
                    "binding_id",
                    "story_role",
                    "block_type",
                    "content_payload",
                    "source",
                    "fact_ids",
                    "claim_tags",
                    "heading",
                    "guidance_mode",
                )
                if key in binding
            }
            for binding in step5_payload.get("content_bindings") or []
        ],
        "data_profile": build_data_profile(step2_payload),
        "rendered_output": {
            "visible_text": visible_svg_text(svg_path),
            "visualization_semantics": _visualization_semantics(render_manifest),
            "immutable_registry_sha256": (
                render_manifest.get("immutable") or {}
            ).get("registry_sha256"),
        },
    }


def build_visual_review_context(
    *,
    raw_request: str | None,
    render_manifest: dict[str, Any],
    decoration_plan: dict[str, Any],
    review_stage: str = "initial_post_render",
) -> dict[str, Any]:
    plan = decoration_plan.get("plan") or {}
    layout = render_manifest.get("layout_audit") or {}
    return {
        "review_stage": review_stage,
        "raw_request": raw_request,
        "selected_layout": {
            "document_id": layout.get("source_document_id"),
            "mode": layout.get("mode"),
            "boxes": layout.get("boxes"),
            "creative_layout_audit": layout.get("creative_layout_audit"),
        },
        "canvas": render_manifest.get("canvas"),
        "quality_checks": render_manifest.get("quality_checks"),
        "typography_audit": render_manifest.get("typography_audit"),
        "visualization_audit": _visualization_semantics(render_manifest),
        "mutable_plan_summary": {
            key: plan.get(key)
            for key in (
                "design_name",
                "rationale",
                "palette",
                "background",
                "panels",
                "typography",
                "composition",
                "chart_style",
                "layout_composition",
            )
            if key in plan
        },
        "immutable_policy": (
            "Review may request presentation changes only; content, data, encodings, "
            "selected LayoutBank document, and canvas are locked."
        ),
    }


def validate_initial_render(
    *,
    step2_payload: dict[str, Any],
    step5_payload: dict[str, Any],
    render_manifest: dict[str, Any],
    saved_registry: dict[str, Any],
) -> dict[str, Any]:
    expected_registry = immutable_registry(
        step5_payload,
        extract_data_context(step2_payload),
    )
    expected_hash = sha256_json(expected_registry)
    layout_document = (render_manifest.get("layout_audit") or {}).get(
        "source_document_id"
    )
    expected_document = (step5_payload.get("scaffold") or {}).get("document_id")
    checks = {
        "saved_registry_matches_current_inputs": saved_registry == expected_registry,
        "manifest_registry_hash_matches_current_inputs": (
            (render_manifest.get("immutable") or {}).get("registry_sha256")
            == expected_hash
        ),
        "selected_layout_document_matches_step5": layout_document == expected_document,
        "canvas_matches_selected_layout": (
            (render_manifest.get("canvas") or {}).get("document_id")
            == expected_document
        ),
        "phase4_render_completed": render_manifest.get("status")
        in {"rendered", "rendered_needs_review"},
    }
    status = "pass" if all(checks.values()) else "fail"
    result = {"status": status, "checks": checks, "registry_sha256": expected_hash}
    if status != "pass":
        failures = ", ".join(key for key, value in checks.items() if not value)
        raise Phase5ReviewError(f"Initial Phase 4 handoff failed validation: {failures}")
    return result


def validate_revision_locks(
    *,
    initial_manifest: dict[str, Any],
    revised_manifest: dict[str, Any],
    initial_registry: dict[str, Any],
    revised_registry: dict[str, Any],
) -> dict[str, Any]:
    initial_canvas = initial_manifest.get("canvas") or {}
    revised_canvas = revised_manifest.get("canvas") or {}
    initial_layout = initial_manifest.get("layout_audit") or {}
    revised_layout = revised_manifest.get("layout_audit") or {}
    initial_hash = sha256_json(initial_registry)
    revised_hash = sha256_json(revised_registry)
    initial_map_provider = str(
        (initial_manifest.get("map_provider_contract") or {}).get("provider")
        or "coordinate_inset"
    )
    revised_map_provider = str(
        (revised_manifest.get("map_provider_contract") or {}).get("provider")
        or "coordinate_inset"
    )
    checks = {
        "immutable_registry_document_unchanged": initial_registry == revised_registry,
        "immutable_registry_sha256_unchanged": initial_hash == revised_hash,
        "initial_manifest_registry_hash_valid": (
            (initial_manifest.get("immutable") or {}).get("registry_sha256")
            == initial_hash
        ),
        "revised_manifest_registry_hash_valid": (
            (revised_manifest.get("immutable") or {}).get("registry_sha256")
            == revised_hash
        ),
        "selected_layout_document_unchanged": (
            initial_layout.get("source_document_id")
            == revised_layout.get("source_document_id")
        ),
        "native_canvas_unchanged": all(
            initial_canvas.get(key) == revised_canvas.get(key)
            for key in ("document_id", "width", "height", "orientation", "aspect_ratio")
        ),
        "visualization_semantics_unchanged": (
            _visualization_semantics(initial_manifest)
            == _visualization_semantics(revised_manifest)
        ),
        "map_provider_unchanged": initial_map_provider == revised_map_provider,
        "revision_input_files_unchanged": all(
            item.get("unchanged") is True
            for item in (revised_manifest.get("input_file_integrity") or {}).values()
        ),
    }
    return {
        "status": "pass" if all(checks.values()) else "fail",
        "checks": checks,
        "initial_registry_sha256": initial_hash,
        "revised_registry_sha256": revised_hash,
    }


def _has_major_findings(review_contract: dict[str, Any]) -> bool:
    return any(
        SEVERITY_ORDER.get(str(item.get("severity")), 0)
        >= SEVERITY_ORDER["major"]
        for item in _review_findings(review_contract)
    )


def determine_final_status(
    *,
    decision: dict[str, Any],
    revised: bool,
    final_visual_review: dict[str, Any],
    lock_validation: dict[str, Any],
) -> str:
    if lock_validation.get("status") == "fail":
        return "rejected_immutable_change"
    upstream = bool(decision.get("upstream_revision_required"))
    unresolved_visual = _has_major_findings(final_visual_review)
    if revised:
        if unresolved_visual and upstream:
            return "revised_needs_review_upstream_required"
        if unresolved_visual:
            return "revision_incomplete"
        return "revised_upstream_required" if upstream else "revised_approved"
    if upstream:
        return "upstream_required"
    return "needs_revision" if unresolved_visual else "approved"


def render_png(svg_path: Path, png_path: Path) -> None:
    try:
        from cairosvg import svg2png
    except ImportError as exc:
        raise Phase5ReviewError("CairoSVG is required for visual review.") from exc
    png_path.parent.mkdir(parents=True, exist_ok=True)
    svg2png(url=str(svg_path), write_to=str(png_path))


def _review_summary_markdown(manifest: dict[str, Any]) -> str:
    decision = manifest["revision_decision"]["decision"]
    semantic = manifest["initial_reviews"]["semantic"]["review"]
    visual = manifest["initial_reviews"]["visual"]["review"]
    final_visual = manifest["final_visual_review"]["review"]
    lines = [
        "# Phase 5 Multi-Agent Review",
        "",
        f"- Status: **{manifest['status']}**",
        f"- Initial render: `{manifest['inputs']['initial_render_dir']}`",
        f"- Revised render created: **{'yes' if manifest['revision']['performed'] else 'no'}**",
        f"- Publication artifact: **{manifest['revision']['publication_artifact']}**",
        f"- Immutable lock: **{manifest['immutable_lock_validation']['status']}**",
        "",
        "## Decision",
        "",
        decision["summary"],
        "",
        "## Initial Findings",
        "",
        "| ID | Scope | Severity | Category | Evidence |",
        "| --- | --- | --- | --- | --- |",
    ]
    findings = list(semantic.get("findings") or []) + list(visual.get("findings") or [])
    if findings:
        for item in findings:
            evidence = str(item.get("evidence") or "").replace("|", "\\|")
            lines.append(
                f"| {item['finding_id']} | {item['scope']} | {item['severity']} | "
                f"{item['category']} | {evidence} |"
            )
    else:
        lines.append("| - | - | - | - | No findings. |")
    lines.extend(
        [
            "",
            "## Final Visual Review",
            "",
            final_visual.get("summary") or "No final visual review was required.",
            "",
            "Semantic findings are never repaired by Phase 5. They are routed to the "
            "responsible retrieval, narrative, chart-routing, or renderer step.",
            "",
        ]
    )
    return "\n".join(lines)


def run_phase5_revision(
    *,
    phase3_case_dir: Path,
    initial_render_dir: Path,
    output_dir: Path,
    semantic_model: str = DEFAULT_SEMANTIC_REVIEW_MODEL,
    visual_model: str = DEFAULT_VISUAL_REVIEW_MODEL,
    synthesis_model: str = DEFAULT_SYNTHESIS_MODEL,
    revision_model: str | None = None,
    max_attempts: int = 3,
) -> dict[str, Any]:
    phase3_case_dir = phase3_case_dir.resolve()
    initial_render_dir = initial_render_dir.resolve()
    output_dir = output_dir.resolve()
    step1_path = phase3_case_dir / "step1_entities.json"
    step2_path = phase3_case_dir / "step2_story_spec.json"
    step5_path = phase3_case_dir / "step5_scaffold_binding.json"
    initial_manifest_path = initial_render_dir / "render_manifest.json"
    initial_registry_path = initial_render_dir / "immutable_registry.json"
    initial_decoration_path = initial_render_dir / "llm_decoration_plan.json"
    initial_svg_path = initial_render_dir / "infographic.svg"
    initial_png_path = initial_render_dir / "infographic.png"
    required_paths = [
        step2_path,
        step5_path,
        initial_manifest_path,
        initial_registry_path,
        initial_decoration_path,
        initial_svg_path,
    ]
    missing = [str(path) for path in required_paths if not path.exists()]
    if missing:
        raise Phase5ReviewError("Missing Phase 5 inputs: " + ", ".join(missing))

    output_dir.mkdir(parents=True, exist_ok=True)
    step1 = load_json(step1_path) if step1_path.exists() else None
    step2 = load_json(step2_path)
    step5 = load_json(step5_path)
    initial_manifest = load_json(initial_manifest_path)
    initial_registry = load_json(initial_registry_path)
    initial_decoration = load_json(initial_decoration_path)
    initial_validation = validate_initial_render(
        step2_payload=step2,
        step5_payload=step5,
        render_manifest=initial_manifest,
        saved_registry=initial_registry,
    )

    review_png = initial_png_path
    if not review_png.exists():
        review_png = output_dir / "initial_infographic.png"
        render_png(initial_svg_path, review_png)
    semantic_context = build_semantic_review_context(
        step1_payload=step1,
        step2_payload=step2,
        step5_payload=step5,
        render_manifest=initial_manifest,
        svg_path=initial_svg_path,
    )
    raw_request = semantic_context.get("raw_request")
    visual_context = build_visual_review_context(
        raw_request=raw_request,
        render_manifest=initial_manifest,
        decoration_plan=initial_decoration,
    )
    write_json(output_dir / "semantic_review_context.json", semantic_context)
    write_json(output_dir / "visual_review_context.json", visual_context)

    semantic_review = review_semantics(
        semantic_context,
        model=semantic_model,
        max_attempts=max_attempts,
    )
    write_json(output_dir / "semantic_review.json", semantic_review)
    visual_review = review_visuals(
        visual_context,
        review_png,
        model=visual_model,
        max_attempts=max_attempts,
    )
    write_json(output_dir / "visual_review.json", visual_review)
    synthesis = synthesize_revision(
        semantic_review,
        visual_review,
        model=synthesis_model,
        max_attempts=max_attempts,
    )
    write_json(output_dir / "revision_decision.json", synthesis)
    decision = synthesis["decision"]

    revision_performed = bool(decision["mutable_revision_required"])
    revised_manifest: dict[str, Any] | None = None
    lock_validation: dict[str, Any] = {"status": "not_applicable", "checks": {}}
    final_visual_review = visual_review
    revised_dir = output_dir / "revised"
    if revision_performed:
        revision_guidance = {
            "source": "phase5_multi_agent_revision",
            "review_cycle": 1,
            "review_sha256": sha256_json(
                {
                    "semantic": semantic_review["review"],
                    "visual": visual_review["review"],
                    "decision": decision,
                }
            ),
            "instructions": decision["instructions"],
        }
        initial_mutable = initial_manifest.get("mutable") or {}
        initial_contract = initial_mutable.get("decoration_contract") or initial_decoration
        selected_revision_model = (
            revision_model
            or initial_contract.get("model")
            or DEFAULT_SEMANTIC_REVIEW_MODEL
        )
        generated_image_contract = (
            initial_mutable.get("generated_image_contract") or {}
        )
        initial_map_provider = str(
            (initial_manifest.get("map_provider_contract") or {}).get("provider")
            or "coordinate_inset"
        )
        layout_revision_requested = any(
            instruction.get("target") == "layout"
            for instruction in decision["instructions"]
        )
        revision_creative_layout = bool(
            initial_mutable.get("creative_layout") or layout_revision_requested
        )
        render_phase4_from_files(
            step5_path=step5_path,
            step2_path=step2_path,
            output_dir=revised_dir,
            layout_policy=str(initial_mutable.get("layout_policy") or "tolerant"),
            tolerance=float(initial_mutable.get("tolerance") or 0.12),
            decoration_model=selected_revision_model,
            image_model=str(generated_image_contract.get("model") or "gpt-image-2"),
            map_provider=initial_map_provider,
            creative_layout=revision_creative_layout,
            revision_guidance=revision_guidance,
            base_decoration_plan=initial_decoration.get("plan") or {},
        )
        revised_svg_path = revised_dir / "infographic.svg"
        revised_png_path = revised_dir / "infographic.png"
        render_png(revised_svg_path, revised_png_path)
        revised_manifest = load_json(revised_dir / "render_manifest.json")
        revised_registry = load_json(revised_dir / "immutable_registry.json")
        revised_decoration = load_json(revised_dir / "llm_decoration_plan.json")
        lock_validation = validate_revision_locks(
            initial_manifest=initial_manifest,
            revised_manifest=revised_manifest,
            initial_registry=initial_registry,
            revised_registry=revised_registry,
        )
        write_json(output_dir / "immutable_lock_validation.json", lock_validation)
        if lock_validation["status"] != "pass":
            failures = ", ".join(
                key
                for key, value in lock_validation["checks"].items()
                if not value
            )
            raise Phase5ReviewError(
                "Revised render violated immutable locks: " + failures
            )
        final_visual_context = build_visual_review_context(
            raw_request=raw_request,
            render_manifest=revised_manifest,
            decoration_plan=revised_decoration,
            review_stage="final_post_revision",
        )
        write_json(
            output_dir / "final_visual_review_context.json",
            final_visual_context,
        )
        final_visual_review = review_visuals(
            final_visual_context,
            revised_png_path,
            model=visual_model,
            max_attempts=max_attempts,
        )
        write_json(output_dir / "final_visual_review.json", final_visual_review)
    else:
        write_json(output_dir / "immutable_lock_validation.json", lock_validation)
        final_visual_review = {
            **visual_review,
            "role": "final_visual_review_reused_no_revision",
            "review": {
                **visual_review["review"],
                "summary": "No mutable revision was selected; the initial visual review is final.",
            },
        }
        write_json(output_dir / "final_visual_review.json", final_visual_review)

    status = determine_final_status(
        decision=decision,
        revised=revision_performed,
        final_visual_review=final_visual_review,
        lock_validation=lock_validation,
    )
    revision_accepted = bool(
        revision_performed
        and lock_validation.get("status") == "pass"
        and not _has_major_findings(final_visual_review)
    )
    publication_artifact = "revised" if revision_accepted else "initial"
    manifest = {
        "pipeline": "clearvis_phase5_multi_agent_revision",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": status,
        "inputs": {
            "phase3_case_dir": str(phase3_case_dir),
            "initial_render_dir": str(initial_render_dir),
            "step2_sha256": sha256_file(step2_path),
            "step5_sha256": sha256_file(step5_path),
            "initial_svg_sha256": sha256_file(initial_svg_path),
            "initial_png_sha256": sha256_file(review_png),
            "initial_validation": initial_validation,
        },
        "agent_topology": {
            "semantic_reviewer": semantic_model,
            "visual_reviewer": visual_model,
            "revision_coordinator": synthesis_model,
            "reviews_are_independent": True,
            "semantic_reviewer_received_image": False,
            "visual_reviewer_received_semantic_review": False,
            "coordinator_received_both_reviews": True,
        },
        "initial_reviews": {
            "semantic": semantic_review,
            "visual": visual_review,
        },
        "revision_decision": synthesis,
        "revision": {
            "performed": revision_performed,
            "accepted_for_publication": revision_accepted,
            "publication_artifact": publication_artifact,
            "publication_policy": (
                "Use the revised artifact only when immutable locks pass and final visual "
                "review contains no major or blocking findings."
            ),
            "output_dir": str(revised_dir) if revision_performed else None,
            "decoration_model": (
                ((revised_manifest or {}).get("mutable") or {})
                .get("decoration_contract", {})
                .get("model")
                if revised_manifest
                else None
            ),
            "creative_layout_enabled": (
                bool(
                    ((revised_manifest or {}).get("mutable") or {}).get(
                        "creative_layout"
                    )
                )
                if revised_manifest
                else False
            ),
            "semantic_content_re_reviewed": False,
            "semantic_re_review_reason": (
                "The immutable registry hash proves semantic content is identical; only the "
                "revised visual is reviewed again."
            ),
        },
        "immutable_lock_validation": lock_validation,
        "final_visual_review": final_visual_review,
        "outputs": {
            "semantic_review": "semantic_review.json",
            "visual_review": "visual_review.json",
            "revision_decision": "revision_decision.json",
            "immutable_lock_validation": "immutable_lock_validation.json",
            "final_visual_review": "final_visual_review.json",
            "summary": "REVIEW_SUMMARY.md",
            "revised_render": "revised" if revision_performed else None,
        },
    }
    write_json(output_dir / "review_manifest.json", manifest)
    (output_dir / "REVIEW_SUMMARY.md").write_text(
        _review_summary_markdown(manifest),
        encoding="utf-8",
    )
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run independent semantic and visual review, synthesize mutable-only "
            "corrections, revise Phase 4, and verify immutable locks."
        )
    )
    parser.add_argument("phase3_case_dir", type=Path)
    parser.add_argument("initial_render_dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--semantic-model", default=DEFAULT_SEMANTIC_REVIEW_MODEL)
    parser.add_argument("--visual-model", default=DEFAULT_VISUAL_REVIEW_MODEL)
    parser.add_argument("--synthesis-model", default=DEFAULT_SYNTHESIS_MODEL)
    parser.add_argument(
        "--revision-model",
        default=None,
        help="Defaults to the model recorded by the initial Phase 4 render.",
    )
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manifest = run_phase5_revision(
            phase3_case_dir=args.phase3_case_dir,
            initial_render_dir=args.initial_render_dir,
            output_dir=args.output_dir,
            semantic_model=args.semantic_model,
            visual_model=args.visual_model,
            synthesis_model=args.synthesis_model,
            revision_model=args.revision_model,
            max_attempts=args.max_attempts,
        )
    except (Phase4InputError, Phase5ReviewError, ValueError) as exc:
        raise SystemExit(f"Phase 5 review failed: {exc}") from exc
    if args.stdout:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        print(f"Phase 5 status: {manifest['status']}")
        print(f"Review manifest: {args.output_dir / 'review_manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
