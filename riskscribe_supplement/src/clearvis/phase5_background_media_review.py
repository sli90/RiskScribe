"""Background-media-aware multi-agent review for fact-locked Phase 4 renders."""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
from pathlib import Path
from time import perf_counter
from typing import Any, Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, ValidationError

try:
    from .phase4_contract import Phase4InputError, load_json, sha256_file, sha256_json
    from .phase4_decoration_llm import load_nearest_env
    from .phase4_renderer import render_phase4_from_files
    from .phase5_multi_agent_revision import (
        Phase5ReviewError,
        build_semantic_review_context,
        build_visual_review_context,
        now_utc,
        render_png,
        validate_initial_render,
        validate_revision_locks,
        write_json,
    )
except ImportError:
    from phase4_contract import Phase4InputError, load_json, sha256_file, sha256_json
    from phase4_decoration_llm import load_nearest_env
    from phase4_renderer import render_phase4_from_files
    from phase5_multi_agent_revision import (
        Phase5ReviewError,
        build_semantic_review_context,
        build_visual_review_context,
        now_utc,
        render_png,
        validate_initial_render,
        validate_revision_locks,
        write_json,
    )


OFFICIAL_DESIGN_PLATE_PROFILE = "illustrated_background_only"
DEFAULT_GEMINI_SEMANTIC_MODEL = "gemini-3.1-pro-preview"
DEFAULT_CLAUDE_VISUAL_MODEL = "claude-fable-5"
DEFAULT_OPENAI_REVISION_MODEL = "gpt-5.6-sol"
DEFAULT_MAX_REVIEW_ATTEMPTS = 1
DEFAULT_REVIEW_LONG_EDGE = 1800
SEMANTIC_PROMPT_VERSION = "phase5_gemini_semantic_v2_fact_locked"
VISUAL_PROMPT_VERSION = (
    "phase5_claude_visual_v9_concise_safe_focal_and_text_color_direction"
)
COORDINATOR_VERSION = (
    "phase5_deterministic_coordinator_v8_safe_focal_routing"
)
SIMPLE_METRIC_POLICY_VERSION = (
    "phase5_simple_metric_policy_v6_safe_focal_and_text_aesthetic_promotion"
)
BACKGROUND_FOCAL_POLICY_VERSION = "phase5_background_focal_patch_authorization_v2"
TEXT_AESTHETIC_POLICY_VERSION = "phase5_text_aesthetic_review_v2_color_roles"
BACKGROUND_FOCAL_MIN_AREA = 0.06
BACKGROUND_FOCAL_MAX_AREA = 0.45
BACKGROUND_FOCAL_MIN_DIMENSION = 0.18
BACKGROUND_FOCAL_PROTECTED_GUTTER = 0.002
SEVERITY_ORDER = {"info": 0, "minor": 1, "major": 2, "blocking": 3}
READABILITY_CATEGORIES = {
    "legibility",
    "contrast",
    "overlap_or_clipping",
    "chart_readability",
    "map_readability",
}
LAYOUT_EFFICIENCY_CATEGORIES = {
    "layout_balance",
    "whitespace",
    "hierarchy",
}
AESTHETIC_INTEGRATION_CATEGORIES = {
    "background_integration",
    "theme_relevance",
    "color_harmony",
    "focal_media_fit",
    "generated_media_artifact",
    "text_aesthetics",
}
PROMOTED_MINOR_VISUAL_CATEGORIES = {"text_aesthetics"}
PROMOTED_MINOR_VISUAL_ACTIONS = {"background_focal_patch"}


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
    "legibility",
    "contrast",
    "overlap_or_clipping",
    "layout_balance",
    "whitespace",
    "hierarchy",
    "chart_readability",
    "map_readability",
    "background_integration",
    "theme_relevance",
    "color_harmony",
    "focal_media_fit",
    "generated_media_artifact",
    "text_aesthetics",
]
Severity = Literal["info", "minor", "major", "blocking"]
VisualLayer = Literal[
    "background_plate",
    "focal_media",
    "reading_surface",
    "layout",
    "typography",
    "chart_style",
    "upstream",
    "none",
]
RepairAction = Literal[
    "report_only",
    "reading_surface_patch",
    "palette_token_patch",
    "typography_token_patch",
    "chart_style_token_patch",
    "bounded_layout_revision",
    "background_plate_revision",
    "background_focal_patch",
    "focal_media_revision",
    "canvas_compaction_required",
]


class SemanticFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: SemanticCategory
    severity: Severity
    evidence: str = Field(min_length=12, max_length=700)
    recommendation: str = Field(min_length=12, max_length=700)


class SemanticReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["pass", "issues_found"]
    summary: str = Field(min_length=12, max_length=700)
    findings: list[SemanticFinding] = Field(default_factory=list, max_length=12)


class VisualFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: VisualCategory
    severity: Severity
    evidence: str = Field(min_length=12, max_length=350)
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    layer_target: VisualLayer
    recommended_action: RepairAction
    layer_or_region_id: str | None = Field(default=None, max_length=160)
    instruction: str = Field(min_length=12, max_length=1200)


class VisualReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["pass", "issues_found"]
    summary: str = Field(min_length=12, max_length=500)
    findings: list[VisualFinding] = Field(default_factory=list, max_length=6)


SEMANTIC_SYSTEM_PROMPT = """You are the independent semantic and data reviewer for a
public-risk infographic. Review only the supplied user requirement, validated entities,
time and location scope, compact retrieval profile, fact packet, verified narrative,
immutable content bindings, chart selection, visible SVG text, and renderer audit.

Check whether every requested location, series, comparison, and time range is represented;
whether visible claims and guidance are supported; whether chart labels and encodings explain
the retrieved records; and whether sources are adequate. Never infer an official threshold,
normal range, severity, trend, or current condition unless the supplied evidence supports it.
Do not review aesthetics. Every finding must be routed upstream because facts, wording,
numbers, labels, sources, chart subtype, and encodings are immutable after Phase 4.

Report only concrete defects. Use major when meaning or requested coverage is materially
wrong, blocking when publication would be unsafe, minor for a limited ambiguity, and info
only for a non-defect observation. A pass verdict requires an empty finding list."""


VISUAL_SYSTEM_PROMPT = """You are the independent visual reviewer for a fact-locked
public-risk infographic. Inspect the complete image at its preserved aspect ratio and use the
supplied deterministic evidence. Review visual quality only. You do not receive the semantic
review and cannot change text, numbers, labels, sources, chart subtype, data encodings, chart
marks, selected LayoutBank document, region order, topology, or immutable SVG content.

The official composition has four controlled layers: a mutable background plate, an optional
mutable focal image in an eligible non-chart/non-map slot, deterministic reading surfaces,
and immutable renderer-owned content including text, charts, maps, legends, and sources.
There is no generated foreground vector scene.

Check clipping, overlap, legibility, hierarchy, alignment, chart or map readability,
background integration, thematic relevance, color harmony, focal-media fit, and generated
media artifacts. Examine blank space carefully. Distinguish intentional negative space from
a canvas that is visibly too large for its content. When the canvas should be shorter, use
canvas_compaction_required; do not recommend filling it with invented content or decoration.
When only existing regions should move or resize slightly while preserving order and
topology, use bounded_layout_revision.

Always perform a separate text-aesthetic pass even when every word is legible. The goal is
a human-designed editorial infographic rather than an engineering diagram or dashboard.
Judge the display/body font pairing, weight hierarchy, text color relationships, rhythm,
and the material and silhouette of reading surfaces. Concrete warning signs include a
generic default-looking font system, nearly identical hierarchy at every level, repetitive
opaque rectangles, rigid outlines around every text block, or text surfaces that feel
detached from the page's visual language. Do not require a serif face, a specific palette,
or decorative panels: choose what fits this infographic. Explicitly inspect whether all
important text roles collapse into the same neutral foreground tone. When a restrained,
theme-colored display role would materially improve hierarchy and remains readable, request
it; body copy may remain contrast-compatible and quiet. Respect the mutable tonal mode in
the supplied decoration context. Do not ask a coherent dark or mixed design to become light;
request a tonal change only when contrast, harmony, or integration actually fails. Do not
request multicolored words, color factual
values by implication, or force chromatic text when a deliberate monochrome system works.

Use category text_aesthetics for these findings. Split different corrections into separate
findings so the coordinator can grant only the needed authority:
- typography_token_patch on typography for font pairing, weights, text hierarchy, and
  agent-selected display/body color roles;
- palette_token_patch on reading_surface for text/surface color relationships;
- reading_surface_patch on reading_surface for panel material, silhouette, framing, or
  replacing unnecessary detached opaque boxes with validated open, tinted, paper, or wash
  treatments.
Never request rewriting, shortening, paraphrasing, or moving factual text to solve an
aesthetic issue. A minor text_aesthetics finding is appropriate when a bounded styling pass
would materially reduce the engineering look; major is reserved for a dominant,
page-level presentation defect. The review summary must explicitly state whether the
text-aesthetic pass succeeded or requires repair.

Choose between two distinct background operations:
- Use background_plate_revision only for a global defect that requires redesigning the
  complete mutable background plate, such as a page-wide theme, palette, integration, or
  generated-media artifact problem. Give it a null bbox.
- Use background_focal_patch only when one large, genuinely unreserved area would benefit
  from one recognizable topic-relevant illustration and the canvas should not be shortened.
  Its bbox must cover only that local opportunity area. Request one text-free, fact-neutral
  illustration that improves hierarchy or visual storytelling; never use it merely to fill
  space. Classify a useful but nonessential opportunity as minor rather than suppressing it:
  the coordinator will promote it only after deterministic zero-overlap authorization.

Never propose background_plate_revision and background_focal_patch in the same review.
Do not request standalone focal media unless an eligible focal-media slot already exists.
A focal patch is only a proposal: the deterministic coordinator will reject it unless the
complete box is safely separated from every protected content region. The renderer will
then preserve the existing background outside the authorized box.

Use normalized full-image coordinates [x1,y1,x2,y2] for a localized finding and null for a
global finding. Select only an enumerated repair action that matches the stated layer. Use
report_only when no supported automatic operation is safe. Report evidence, not an
authoritative publication decision. Return at most six findings, prioritize blocking and
major defects plus actionable text-aesthetic or safe focal-image opportunities, and combine
duplicate observations that require the same operation in the same region. Keep the summary
under 400 characters, each evidence statement under 300 characters, and each repair
instruction under 400 characters. A pass verdict requires an empty finding list."""


ACTION_TARGETS = {
    "reading_surface_patch": "decoration",
    "palette_token_patch": "palette",
    "typography_token_patch": "typography",
    "chart_style_token_patch": "chart_style",
    "bounded_layout_revision": "layout",
    "background_plate_revision": "decoration",
    "background_focal_patch": "decoration",
    "focal_media_revision": "decoration",
}
ACTION_LAYERS = {
    "reading_surface_patch": {"reading_surface"},
    "palette_token_patch": {"background_plate", "reading_surface", "chart_style"},
    "typography_token_patch": {"typography"},
    "chart_style_token_patch": {"chart_style"},
    "bounded_layout_revision": {"layout"},
    "background_plate_revision": {"background_plate"},
    "background_focal_patch": {"background_plate"},
    "focal_media_revision": {"focal_media"},
    "canvas_compaction_required": {"layout"},
    "report_only": {
        "background_plate",
        "focal_media",
        "reading_surface",
        "layout",
        "typography",
        "chart_style",
        "upstream",
        "none",
    },
}


def _load_project_env() -> Path | None:
    return load_nearest_env(Path(__file__).resolve().parent)


def _require_api_key(name: str) -> str:
    env_path = _load_project_env()
    value = os.getenv(name)
    if not value:
        location = str(env_path) if env_path else "the project root .env"
        raise Phase5ReviewError(f"{name} is not available from {location}.")
    return value


def _normalize_semantic_review(parsed: SemanticReview) -> dict[str, Any]:
    findings = [
        {
            "finding_id": f"SEM-{index:03d}",
            "scope": "upstream",
            **finding.model_dump(mode="json"),
        }
        for index, finding in enumerate(parsed.findings, start=1)
    ]
    return {
        "verdict": "issues_found" if findings else "pass",
        "summary": parsed.summary,
        "findings": findings,
    }


def _valid_bbox(value: list[float] | None) -> bool:
    if value is None:
        return True
    return (
        len(value) == 4
        and all(0.0 <= coordinate <= 1.0 for coordinate in value)
        and value[0] < value[2]
        and value[1] < value[3]
    )


def _bbox_area(bbox: list[float]) -> float:
    return max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[3] - bbox[1])


def _bbox_intersection_area(first: list[float], second: list[float]) -> float:
    width = max(0.0, min(first[2], second[2]) - max(first[0], second[0]))
    height = max(0.0, min(first[3], second[3]) - max(first[1], second[1]))
    return width * height


def _expanded_bbox(bbox: list[float], gutter: float) -> list[float]:
    return [
        max(0.0, bbox[0] - gutter),
        max(0.0, bbox[1] - gutter),
        min(1.0, bbox[2] + gutter),
        min(1.0, bbox[3] + gutter),
    ]


def _protected_background_regions(
    render_manifest: dict[str, Any],
) -> tuple[list[dict[str, Any]], int]:
    plate = (
        (render_manifest.get("mutable") or {}).get(
            "generated_design_plate_contract"
        )
        or {}
    )
    expected_count = int(plate.get("protected_region_count") or 0)
    regions: list[dict[str, Any]] = []
    for index, region in enumerate(plate.get("protected_regions") or []):
        box = (
            region.get("box")
            or region.get("render_bbox_norm")
            or region.get("bbox_norm")
            or {}
        )
        try:
            bbox = [
                float(box["x1"]),
                float(box["y1"]),
                float(box["x2"]),
                float(box["y2"]),
            ]
        except (KeyError, TypeError, ValueError):
            continue
        if not _valid_bbox(bbox):
            continue
        regions.append(
            {
                "binding_id": str(
                    region.get("binding_id") or f"protected_region_{index + 1}"
                ),
                "block_type": str(region.get("block_type") or "unknown"),
                "bbox": bbox,
            }
        )
    return regions, expected_count


def _background_focal_policy(
    render_manifest: dict[str, Any],
) -> dict[str, Any]:
    protected_regions, expected_count = _protected_background_regions(
        render_manifest
    )
    complete_contract = (
        expected_count > 0 and len(protected_regions) == expected_count
    )
    return {
        "policy_version": BACKGROUND_FOCAL_POLICY_VERSION,
        "status": "ready" if complete_contract else "unavailable",
        "geometry_basis": (
            "generated_design_plate_contract.protected_regions "
            "after content-fit reading-surface adjustment"
        ),
        "thresholds": {
            "minimum_area_fraction": BACKGROUND_FOCAL_MIN_AREA,
            "maximum_area_fraction": BACKGROUND_FOCAL_MAX_AREA,
            "minimum_width_fraction": BACKGROUND_FOCAL_MIN_DIMENSION,
            "minimum_height_fraction": BACKGROUND_FOCAL_MIN_DIMENSION,
            "protected_region_gutter_fraction": (
                BACKGROUND_FOCAL_PROTECTED_GUTTER
            ),
            "maximum_protected_overlap_area": 0.0,
        },
        "protected_region_count": len(protected_regions),
        "contract_protected_region_count": expected_count,
        "protected_regions": protected_regions,
        "execution_scope": (
            "one fact-neutral background illustration inside the authorized box; "
            "no text, data marks, chart, map, panel, or immutable-content changes"
        ),
    }


def _authorize_background_focal_patch(
    finding: dict[str, Any],
    deterministic_checks: dict[str, Any],
) -> dict[str, Any]:
    policy = (
        (deterministic_checks.get("diagnostics") or {}).get(
            "background_focal_patch_policy"
        )
        or {}
    )
    raw_bbox = finding.get("bbox")
    reasons: list[str] = []
    bbox: list[float] | None = None
    if policy.get("status") != "ready":
        reasons.append("protected_region_contract_unavailable")
    if raw_bbox is None or not _valid_bbox(raw_bbox):
        reasons.append("valid_localized_bbox_required")
    else:
        bbox = [float(value) for value in raw_bbox]

    width = bbox[2] - bbox[0] if bbox else 0.0
    height = bbox[3] - bbox[1] if bbox else 0.0
    area = _bbox_area(bbox) if bbox else 0.0
    if bbox:
        if width < BACKGROUND_FOCAL_MIN_DIMENSION:
            reasons.append("bbox_width_below_minimum")
        if height < BACKGROUND_FOCAL_MIN_DIMENSION:
            reasons.append("bbox_height_below_minimum")
        if area < BACKGROUND_FOCAL_MIN_AREA:
            reasons.append("bbox_area_below_minimum")
        if area > BACKGROUND_FOCAL_MAX_AREA:
            reasons.append("bbox_area_above_maximum")

    overlaps: list[dict[str, Any]] = []
    if bbox:
        for region in policy.get("protected_regions") or []:
            protected_bbox = region.get("bbox")
            if not _valid_bbox(protected_bbox) or protected_bbox is None:
                reasons.append("invalid_protected_region_geometry")
                continue
            guarded_bbox = _expanded_bbox(
                [float(value) for value in protected_bbox],
                BACKGROUND_FOCAL_PROTECTED_GUTTER,
            )
            overlap_area = _bbox_intersection_area(bbox, guarded_bbox)
            if overlap_area > 1e-9:
                overlaps.append(
                    {
                        "binding_id": region.get("binding_id"),
                        "block_type": region.get("block_type"),
                        "intersection_area": round(overlap_area, 8),
                    }
                )
        if overlaps:
            reasons.append("bbox_overlaps_protected_region")

    return {
        "finding_id": finding.get("finding_id"),
        "policy_version": BACKGROUND_FOCAL_POLICY_VERSION,
        "status": "pass" if not reasons else "fail",
        "authorized_bbox": bbox if not reasons else None,
        "bbox_width": round(width, 6),
        "bbox_height": round(height, 6),
        "bbox_area": round(area, 6),
        "protected_overlaps": overlaps,
        "failure_reasons": sorted(set(reasons)),
        "immutable_content_change_authority": False,
        "chart_or_map_replacement_authority": False,
    }


def _normalize_visual_review(parsed: VisualReview) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    for index, finding in enumerate(parsed.findings, start=1):
        payload = finding.model_dump(mode="json")
        if not _valid_bbox(payload.get("bbox")):
            raise Phase5ReviewError(
                f"Visual finding {index} has an invalid normalized bounding box."
            )
        action = str(payload["recommended_action"])
        layer = str(payload["layer_target"])
        if layer not in ACTION_LAYERS[action]:
            raise Phase5ReviewError(
                f"Visual finding {index} routes {action} to incompatible layer {layer}."
            )
        if action == "background_plate_revision" and payload.get("bbox") is not None:
            raise Phase5ReviewError(
                f"Visual finding {index} uses global background regeneration "
                "with a localized bounding box."
            )
        if action == "background_focal_patch" and payload.get("bbox") is None:
            raise Phase5ReviewError(
                f"Visual finding {index} requests a local background focal "
                "patch without a bounding box."
            )
        findings.append(
            {
                "finding_id": f"VIS-{index:03d}",
                "scope": "visual",
                **payload,
            }
        )
    background_actions = {
        str(item["recommended_action"])
        for item in findings
        if item["recommended_action"]
        in {"background_plate_revision", "background_focal_patch"}
    }
    if len(background_actions) > 1:
        raise Phase5ReviewError(
            "Visual review proposed both global background regeneration and a "
            "localized background focal patch. The visual agent must choose one."
        )
    return {
        "verdict": "issues_found" if findings else "pass",
        "summary": parsed.summary,
        "findings": findings,
    }


def _cached_review(
    path: Path,
    *,
    role: Literal["semantic", "visual"],
    model: str,
    prompt_version: str,
    context: dict[str, Any],
    image_path: Path | None = None,
) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        contract = load_json(path)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if contract.get("role") != f"{role}_reviewer":
        return None
    if contract.get("model") != model:
        return None
    if contract.get("prompt_version") != prompt_version:
        return None
    if contract.get("context_sha256") != sha256_json(context):
        return None
    if image_path is not None and contract.get("image_sha256") != sha256_file(
        image_path
    ):
        return None
    review = contract.get("review") or {}
    if review.get("verdict") not in {"pass", "issues_found"}:
        return None
    return {**contract, "cache_reused": True}


def _gemini_usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage_metadata", None)
    return {
        "input_tokens": int(getattr(usage, "prompt_token_count", 0) or 0),
        "output_tokens": int(getattr(usage, "candidates_token_count", 0) or 0),
        "total_tokens": int(getattr(usage, "total_token_count", 0) or 0),
    }


def _gemini_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Remove Pydantic-only strictness unsupported by generateContent schemas."""

    def sanitize(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: sanitize(nested)
                for key, nested in value.items()
                if key != "additionalProperties"
            }
        if isinstance(value, list):
            return [sanitize(item) for item in value]
        return value

    return sanitize(model.model_json_schema())


def review_semantics_with_gemini(
    context: dict[str, Any],
    *,
    model: str = DEFAULT_GEMINI_SEMANTIC_MODEL,
    max_attempts: int = DEFAULT_MAX_REVIEW_ATTEMPTS,
) -> dict[str, Any]:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise Phase5ReviewError(
            "The google-genai package is required for the semantic reviewer."
        ) from exc

    client = genai.Client(api_key=_require_api_key("GEMINI_API_KEY"))
    context_text = json.dumps(context, ensure_ascii=False)
    last_error: Exception | None = None
    started = perf_counter()
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.models.generate_content(
                model=model,
                contents=context_text,
                config=types.GenerateContentConfig(
                    system_instruction=SEMANTIC_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_json_schema=_gemini_json_schema(SemanticReview),
                    thinking_config=types.ThinkingConfig(
                        thinking_level="HIGH",
                    ),
                    temperature=0.1,
                    max_output_tokens=4096,
                ),
            )
            parsed = SemanticReview.model_validate_json(response.text)
            return {
                "authority": "google_gemini_independent_reviewer",
                "role": "semantic_reviewer",
                "provider": "google",
                "model": model,
                "prompt_version": SEMANTIC_PROMPT_VERSION,
                "response_id": getattr(response, "response_id", None),
                "attempt_count": attempt,
                "generation_elapsed_seconds": round(perf_counter() - started, 3),
                "usage": _gemini_usage(response),
                "context_sha256": sha256_json(context),
                "independent_input": True,
                "received_image": False,
                "review": _normalize_semantic_review(parsed),
            }
        except Exception as exc:
            last_error = exc
    raise Phase5ReviewError(
        f"Gemini semantic review failed after {max_attempts} attempts: "
        f"{type(last_error).__name__}: {last_error}"
    )


def _claude_usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage", None)
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }


def review_visuals_with_claude(
    context: dict[str, Any],
    image_path: Path,
    *,
    model: str = DEFAULT_CLAUDE_VISUAL_MODEL,
    max_attempts: int = DEFAULT_MAX_REVIEW_ATTEMPTS,
) -> dict[str, Any]:
    try:
        from anthropic import Anthropic
    except ImportError as exc:
        raise Phase5ReviewError(
            "The anthropic package is required for the visual reviewer. "
            "Install the project reviewer dependencies."
        ) from exc

    client = Anthropic(api_key=_require_api_key("CLAUDE_API_KEY"))
    encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    content = [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": encoded,
            },
        },
        {
            "type": "text",
            "text": json.dumps(context, ensure_ascii=False),
        },
    ]
    last_error: Exception | None = None
    started = perf_counter()
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.messages.parse(
                model=model,
                max_tokens=8192,
                system=VISUAL_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": content}],
                output_format=VisualReview,
            )
            parsed = response.parsed_output
            if parsed is None:
                raise Phase5ReviewError("Claude returned no parsed visual review.")
            return {
                "authority": "anthropic_claude_independent_reviewer",
                "role": "visual_reviewer",
                "provider": "anthropic",
                "model": model,
                "prompt_version": VISUAL_PROMPT_VERSION,
                "response_id": getattr(response, "id", None),
                "attempt_count": attempt,
                "generation_elapsed_seconds": round(perf_counter() - started, 3),
                "usage": _claude_usage(response),
                "context_sha256": sha256_json(context),
                "image_sha256": sha256_file(image_path),
                "independent_input": True,
                "received_semantic_review": False,
                "review": _normalize_visual_review(parsed),
            }
        except Exception as exc:
            last_error = exc
    raise Phase5ReviewError(
        f"Claude visual review failed after {max_attempts} attempts: "
        f"{type(last_error).__name__}: {last_error}"
    )


def prepare_review_image(
    source_png: Path,
    output_png: Path,
    *,
    longest_edge: int = DEFAULT_REVIEW_LONG_EDGE,
) -> dict[str, Any]:
    output_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source_png) as opened:
        source = opened.convert("RGB")
        original_size = source.size
        review = source.copy()
        if max(review.size) > longest_edge:
            review.thumbnail((longest_edge, longest_edge), Image.Resampling.LANCZOS)
        review.save(output_png, format="PNG", optimize=True)
        review_size = review.size
    return {
        "source_path": str(source_png),
        "review_path": str(output_png),
        "source_size": list(original_size),
        "review_size": list(review_size),
        "source_aspect_ratio": round(original_size[0] / original_size[1], 8),
        "review_aspect_ratio": round(review_size[0] / review_size[1], 8),
        "aspect_ratio_preserved": (
            abs(
                original_size[0] / original_size[1]
                - review_size[0] / review_size[1]
            )
            <= 0.002
        ),
        "longest_edge_limit": longest_edge,
        "stretched": False,
        "sha256": sha256_file(output_png),
    }


def _contract_status(contract: dict[str, Any]) -> str:
    return str(contract.get("status") or "missing")


def build_layer_inventory(
    render_manifest: dict[str, Any],
    render_dir: Path,
) -> dict[str, Any]:
    mutable = render_manifest.get("mutable") or {}
    plate = mutable.get("generated_design_plate_contract") or {}
    focal = mutable.get("generated_image_contract") or {}
    vector = mutable.get("generated_vector_scene_contract") or {}
    visualization = render_manifest.get("visualization_audit") or []
    chart_or_map_bindings = [
        str(item.get("binding_id"))
        for item in visualization
        if item.get("binding_id")
    ]
    return {
        "profile": mutable.get("design_plate_profile"),
        "background_plate": {
            "ownership": "mutable_image_model",
            "status": _contract_status(plate),
            "path": (
                "generated_design_plate.png"
                if (render_dir / "generated_design_plate.png").exists()
                else None
            ),
            "render_layer": plate.get("render_layer"),
            "protected_region_count": plate.get("protected_region_count"),
            "retrieved_records_received": plate.get("retrieved_records_received"),
            "content_payloads_received": plate.get("content_payloads_received"),
            "immutable_values_received": plate.get("immutable_values_received"),
        },
        "focal_media": {
            "ownership": "mutable_image_model",
            "status": _contract_status(focal),
            "path": (
                "generated_layout_image.png"
                if (render_dir / "generated_layout_image.png").exists()
                else None
            ),
            "slot": focal.get("slot"),
            "chart_or_map_replacement_authority": focal.get(
                "chart_or_map_replacement_authority"
            ),
            "immutable_content_change_authority": focal.get(
                "immutable_content_change_authority"
            ),
        },
        "reading_surfaces": {
            "ownership": "deterministic_svg_renderer",
            "mutable_scope": "bounded contrast and surface tokens",
            "mode": plate.get("renderer_fit_surface_mode"),
        },
        "immutable_content": {
            "ownership": "deterministic_svg_renderer",
            "registry_sha256": (
                render_manifest.get("immutable") or {}
            ).get("registry_sha256"),
            "chart_or_map_binding_ids": chart_or_map_bindings,
        },
        "foreground_vector_scene": {
            "allowed": False,
            "status": _contract_status(vector),
            "requested": bool(mutable.get("vector_scene")),
        },
    }


def _gate(
    gate_id: str,
    passed: bool,
    evidence: Any,
    *,
    severity: Literal["hard", "diagnostic"] = "hard",
) -> dict[str, Any]:
    return {
        "gate_id": gate_id,
        "severity": severity,
        "passed": bool(passed),
        "evidence": evidence,
    }


def run_deterministic_checks(
    *,
    step2_payload: dict[str, Any],
    step5_payload: dict[str, Any],
    render_manifest: dict[str, Any],
    immutable_registry: dict[str, Any],
    render_dir: Path,
    png_path: Path,
) -> dict[str, Any]:
    initial_validation = validate_initial_render(
        step2_payload=step2_payload,
        step5_payload=step5_payload,
        render_manifest=render_manifest,
        saved_registry=immutable_registry,
    )
    mutable = render_manifest.get("mutable") or {}
    quality = render_manifest.get("quality_checks") or {}
    layout = render_manifest.get("layout_audit") or {}
    plate = mutable.get("generated_design_plate_contract") or {}
    focal = mutable.get("generated_image_contract") or {}
    vector = mutable.get("generated_vector_scene_contract") or {}
    canvas = render_manifest.get("canvas") or {}
    layer_inventory = build_layer_inventory(render_manifest, render_dir)

    with Image.open(png_path) as image:
        image_size = image.size
    expected_ratio = float(canvas.get("aspect_ratio") or 0.0)
    actual_ratio = image_size[0] / image_size[1]
    png_ratio_passed = expected_ratio > 0 and abs(actual_ratio - expected_ratio) <= 0.003

    hard_gates = [
        _gate("phase4_handoff", initial_validation["status"] == "pass", initial_validation),
        _gate(
            "official_background_only_profile",
            mutable.get("design_plate_profile") == OFFICIAL_DESIGN_PLATE_PROFILE,
            mutable.get("design_plate_profile"),
        ),
        _gate(
            "no_foreground_vector_scene",
            not bool(mutable.get("vector_scene"))
            and not bool(mutable.get("layered_vector_scene"))
            and not bool(mutable.get("integrated_editorial_scene"))
            and _contract_status(vector) == "not_requested",
            {
                "vector_scene": mutable.get("vector_scene"),
                "layered_vector_scene": mutable.get("layered_vector_scene"),
                "integrated_editorial_scene": mutable.get(
                    "integrated_editorial_scene"
                ),
                "contract_status": _contract_status(vector),
            },
        ),
        _gate(
            "background_fact_isolation",
            plate.get("retrieved_records_received") is False
            and plate.get("content_payloads_received") is False
            and plate.get("immutable_values_received") is False,
            {
                key: plate.get(key)
                for key in (
                    "retrieved_records_received",
                    "content_payloads_received",
                    "immutable_values_received",
                )
            },
        ),
        _gate(
            "background_below_immutable_content",
            quality.get("generated_design_plate_below_exact_foreground") is True,
            plate.get("render_layer"),
        ),
        _gate(
            "background_contains_no_detected_text",
            quality.get("generated_design_plate_no_detected_text") is True,
            plate.get("text_safety_scan"),
        ),
        _gate(
            "renderer_owns_reading_surfaces",
            quality.get("generated_design_plate_panel_geometry_renderer_owned")
            is True
            and quality.get("generated_design_plate_exact_fit_surfaces_applied")
            is True,
            {
                "panel_geometry_renderer_owned": quality.get(
                    "generated_design_plate_panel_geometry_renderer_owned"
                ),
                "exact_fit_surfaces_applied": quality.get(
                    "generated_design_plate_exact_fit_surfaces_applied"
                ),
            },
        ),
        _gate(
            "immutable_content_fit",
            quality.get("no_text_truncation") is True
            and quality.get("text_within_surface_safe_area") is True
            and quality.get("visual_content_within_surface_safe_area") is True,
            {
                key: quality.get(key)
                for key in (
                    "no_text_truncation",
                    "text_within_surface_safe_area",
                    "visual_content_within_surface_safe_area",
                )
            },
        ),
        _gate(
            "layout_overlap_free",
            quality.get("layout_overlap_free") is True
            and quality.get("layout_fit_preflight_passed") is True,
            {
                "layout_overlap_free": quality.get("layout_overlap_free"),
                "layout_fit_preflight_passed": quality.get(
                    "layout_fit_preflight_passed"
                ),
            },
        ),
        _gate(
            "chart_and_map_regions_preserved",
            quality.get("required_bindings_present") is True
            and quality.get("chart_internal_fit_passed") is True
            and quality.get("visual_encodings_explained") is True,
            {
                key: quality.get(key)
                for key in (
                    "required_bindings_present",
                    "chart_internal_fit_passed",
                    "visual_encodings_explained",
                )
            },
        ),
        _gate(
            "focal_media_ownership",
            quality.get("required_layoutbank_image_slot_fulfilled") is True
            and quality.get("generated_image_does_not_replace_chart_or_map") is True
            and focal.get("chart_or_map_replacement_authority") is False
            and focal.get("immutable_content_change_authority") is False,
            {
                "status": _contract_status(focal),
                "slot": focal.get("slot"),
                "required_slot_fulfilled": quality.get(
                    "required_layoutbank_image_slot_fulfilled"
                ),
                "does_not_replace_chart_or_map": quality.get(
                    "generated_image_does_not_replace_chart_or_map"
                ),
            },
        ),
        _gate(
            "native_aspect_ratio_preserved",
            png_ratio_passed,
            {
                "canvas_aspect_ratio": expected_ratio,
                "png_aspect_ratio": round(actual_ratio, 8),
                "png_size": list(image_size),
            },
        ),
    ]

    vertical_void = layout.get("vertical_void_audit") or {}
    empty_region = layout.get("empty_region_audit") or {}
    utilization = layout.get("page_utilization_audit") or {}
    compaction = (
        render_manifest.get("canvas_compaction_audit")
        or layout.get("canvas_compaction")
        or {}
    )
    unused_tail = float(compaction.get("unused_tail_fraction") or 0.0)
    removable = float(compaction.get("removable_height_fraction") or 0.0)
    minimum_tail = float(compaction.get("minimum_required_fraction") or 0.12)
    whitespace_candidate = any(
        (
            vertical_void.get("status") == "fail",
            empty_region.get("status") == "fail",
            utilization.get("status") == "fail",
            unused_tail >= minimum_tail,
            removable > 0.0,
        )
    )
    canvas_width = float(canvas.get("width") or image_size[0])
    canvas_height = float(canvas.get("height") or image_size[1])
    canvas_height_to_width = (
        canvas_height / canvas_width if canvas_width > 0 else 0.0
    )
    binding_types = {
        str(binding.get("binding_id")): str(binding.get("block_type") or "")
        for binding in step5_payload.get("content_bindings") or []
        if binding.get("binding_id")
    }
    underfilled_text_regions = [
        {
            "binding_id": item.get("binding_id"),
            "block_type": binding_types.get(str(item.get("binding_id"))),
            "height_reduction_fraction": item.get("height_reduction_fraction"),
            "original_height": item.get("original_height"),
            "content_fit_height": item.get("surface_height"),
        }
        for item in plate.get("guide_layout_adjustments") or []
        if item.get("applied") is True
        and float(item.get("height_reduction_fraction") or 0.0) >= 0.5
    ]
    visual_region_stretch_candidates: list[dict[str, Any]] = []
    for binding_id, box in (layout.get("boxes") or {}).items():
        block_type = binding_types.get(str(binding_id))
        if block_type not in {"map", "chart"}:
            continue
        normalized_width = float(box.get("width") or 0.0)
        normalized_height = float(box.get("height") or 0.0)
        physical_width = normalized_width * canvas_width
        physical_height = normalized_height * canvas_height
        physical_aspect = (
            physical_width / physical_height if physical_height > 0 else 0.0
        )
        is_stretch_candidate = (
            block_type == "map"
            and normalized_height >= 0.5
            and physical_aspect < 0.35
        )
        if is_stretch_candidate:
            visual_region_stretch_candidates.append(
                {
                    "binding_id": binding_id,
                    "block_type": block_type,
                    "normalized_height": round(normalized_height, 6),
                    "physical_aspect_ratio": round(physical_aspect, 6),
                    "reason": "extremely_tall_map_region",
                }
            )
    expansion_factor = float(
        layout.get("allocated_area_expansion_factor") or 1.0
    )
    extreme_portrait = canvas_height_to_width >= 2.0
    content_stretch_candidate = (
        expansion_factor >= 2.2
        and bool(underfilled_text_regions or visual_region_stretch_candidates)
    )
    content_stretch_risk = (
        "high"
        if content_stretch_candidate
        and extreme_portrait
        and visual_region_stretch_candidates
        else "moderate"
        if content_stretch_candidate
        else "none"
    )
    diagnostics = {
        "background_plate_status": _contract_status(plate),
        "focal_media_status": _contract_status(focal),
        "vertical_void_audit": vertical_void,
        "empty_region_audit": empty_region,
        "page_utilization_audit": utilization,
        "canvas_compaction_audit": compaction,
        "background_focal_patch_policy": _background_focal_policy(
            render_manifest
        ),
        "whitespace_candidate_for_visual_review": whitespace_candidate,
        "whitespace_interpretation": (
            "This is a diagnostic signal only. The visual reviewer must distinguish "
            "intentional negative space from a content-canvas mismatch."
        ),
        "content_stretch_audit": {
            "status": "review_candidate" if content_stretch_candidate else "pass",
            "risk": content_stretch_risk,
            "canvas_height_to_width_ratio": round(canvas_height_to_width, 6),
            "extreme_portrait": extreme_portrait,
            "allocated_area_expansion_factor": round(expansion_factor, 6),
            "underfilled_text_regions": underfilled_text_regions,
            "visual_region_stretch_candidates": visual_region_stretch_candidates,
            "thresholds": {
                "allocated_area_expansion_factor": 2.2,
                "text_height_reduction_fraction": 0.5,
                "extreme_portrait_height_to_width": 2.0,
                "tall_map_max_physical_aspect_ratio": 0.35,
            },
            "interpretation": (
                "Occupied layout boxes can still contain sparse or vertically "
                "stretched content. This diagnostic asks the visual reviewer whether "
                "bounded rebalancing is enough or a content-aware Phase 4 canvas "
                "shortening pass is required. It is not an automatic publication gate."
            ),
        },
    }
    failed = [item["gate_id"] for item in hard_gates if not item["passed"]]
    return {
        "schema": "clearvis_phase5_deterministic_checks_v2",
        "status": "pass" if not failed else "fail",
        "hard_gates": hard_gates,
        "failed_hard_gate_ids": failed,
        "diagnostics": diagnostics,
        "layer_inventory": layer_inventory,
    }


def build_background_aware_visual_context(
    *,
    render_manifest: dict[str, Any],
    decoration_plan: dict[str, Any],
    deterministic_checks: dict[str, Any],
    review_image: dict[str, Any],
    review_stage: str,
) -> dict[str, Any]:
    context = build_visual_review_context(
        raw_request=None,
        render_manifest=render_manifest,
        decoration_plan=decoration_plan,
        review_stage=review_stage,
    )
    decoration_contract = (
        (render_manifest.get("mutable") or {}).get("decoration_contract") or {}
    )
    fact_safe = decoration_contract.get("fact_safe_decoration_brief") or {}
    context["fact_free_request_context"] = {
        "request_semantics": fact_safe.get("request_semantics"),
        "data_targets": fact_safe.get("data_targets"),
        "multi_target": fact_safe.get("multi_target"),
    }
    context["official_layer_inventory"] = deterministic_checks["layer_inventory"]
    context["deterministic_evidence"] = {
        "status": deterministic_checks["status"],
        "diagnostics": deterministic_checks["diagnostics"],
    }
    context["review_image"] = review_image
    context["allowed_actions"] = sorted(ACTION_LAYERS)
    context["canvas_policy"] = (
        "The current canvas is locked inside this review round. A confirmed oversized "
        "canvas must be routed as canvas_compaction_required to a controlled Phase 4 "
        "rerender; the reviewer must not crop it or add filler. A background focal "
        "illustration is appropriate only when the canvas itself should remain and the "
        "illustration materially improves hierarchy or topic storytelling."
    )
    context["layout_policy"] = (
        "Region order and topology are locked. Existing mutable regions may only move or "
        "resize within the controlled-layout bounds."
    )
    context["background_focal_tool_policy"] = (
        (deterministic_checks.get("diagnostics") or {}).get(
            "background_focal_patch_policy"
        )
        or {}
    )
    context["background_focal_tool_policy"][
        "safe_minor_agent_proposals_are_promoted"
    ] = True
    context["background_focal_tool_policy"][
        "promotion_requires_deterministic_authorization"
    ] = True
    context["text_aesthetic_policy"] = {
        "policy_version": TEXT_AESTHETIC_POLICY_VERSION,
        "goal": (
            "Make text presentation feel intentionally art-directed and "
            "integrated rather than like an engineering diagram."
        ),
        "assess": [
            "display_and_body_font_pairing",
            "weight_and_scale_hierarchy",
            "agent_selected_display_and_body_color_roles",
            "text_and_surface_color_relationship",
            "reading_surface_material_and_silhouette",
            "repetitive_opaque_white_box_usage",
        ],
        "allowed_actions": [
            "typography_token_patch",
            "palette_token_patch",
            "reading_surface_patch",
        ],
        "immutable_copy": True,
        "minor_actionable_findings_are_promoted": True,
        "text_color_policy": (
            "The reviewer may request restrained chromatic display or body "
            "palette roles when they improve hierarchy and retain validated "
            "contrast. Monochrome remains valid when intentional."
        ),
    }
    return context


def _finding_ids(
    findings: list[dict[str, Any]],
    *,
    categories: set[str] | None = None,
    minimum_severity: str,
) -> list[str]:
    threshold = SEVERITY_ORDER[minimum_severity]
    return [
        str(item["finding_id"])
        for item in findings
        if SEVERITY_ORDER.get(str(item.get("severity") or "info"), 0) >= threshold
        and (
            categories is None
            or str(item.get("category") or "") in categories
        )
    ]


def _count_metric(
    *,
    metric_id: str,
    label: str,
    evidence_ids: list[str],
    route: str,
    definition: str,
) -> dict[str, Any]:
    value = len(evidence_ids)
    return {
        "metric_id": metric_id,
        "label": label,
        "definition": definition,
        "value": value,
        "unit": "issues",
        "operator": "<=",
        "threshold": 0,
        "status": "pass" if value == 0 else "fail",
        "evidence_ids": evidence_ids,
        "route_on_fail": route,
    }


def _visual_metric_ids(
    findings: list[dict[str, Any]],
    *,
    categories: set[str],
    include_actionable_minor: bool,
    promoted_minor_categories: set[str] | None = None,
    promoted_minor_finding_ids: set[str] | None = None,
) -> list[str]:
    promoted_minor_categories = promoted_minor_categories or set()
    promoted_minor_finding_ids = promoted_minor_finding_ids or set()
    selected: list[str] = []
    for item in findings:
        category = str(item.get("category") or "")
        if category not in categories:
            continue
        severity = str(item.get("severity") or "info")
        if SEVERITY_ORDER.get(severity, 0) >= SEVERITY_ORDER["major"]:
            selected.append(str(item["finding_id"]))
            continue
        promote_minor = (
            include_actionable_minor
            or category in promoted_minor_categories
            or str(item.get("finding_id") or "") in promoted_minor_finding_ids
        )
        if not promote_minor or severity != "minor":
            continue
        action = str(item.get("recommended_action") or "report_only")
        layer = str(item.get("layer_target") or "none")
        actionable = action == "canvas_compaction_required" or (
            action in ACTION_TARGETS
            and layer in ACTION_LAYERS.get(action, set())
        )
        if actionable:
            selected.append(str(item["finding_id"]))
    return selected


def _authorized_minor_focal_finding_ids(
    findings: list[dict[str, Any]],
    deterministic_checks: dict[str, Any],
) -> set[str]:
    """Identify the one agent-proposed minor focal patch safe to execute."""

    selected: set[str] = set()
    for finding in findings:
        if (
            str(finding.get("severity") or "") != "minor"
            or str(finding.get("recommended_action") or "")
            not in PROMOTED_MINOR_VISUAL_ACTIONS
        ):
            continue
        authorization = _authorize_background_focal_patch(
            finding,
            deterministic_checks,
        )
        if authorization["status"] != "pass":
            continue
        selected.add(str(finding["finding_id"]))
        break
    return selected


def build_simple_validation_report(
    *,
    semantic_review: dict[str, Any],
    visual_review: dict[str, Any],
    deterministic_checks: dict[str, Any],
    include_minor_visual_failures: bool = False,
    promote_text_aesthetic_repairs: bool = True,
) -> dict[str, Any]:
    """Build the compact, threshold-based scorecard used for acceptance."""

    semantic_findings = list(
        (semantic_review.get("review") or {}).get("findings") or []
    )
    visual_findings = list((visual_review.get("review") or {}).get("findings") or [])
    promoted_minor_focal_ids = _authorized_minor_focal_finding_ids(
        visual_findings,
        deterministic_checks,
    )
    failed_hard_gates = [
        str(item) for item in deterministic_checks.get("failed_hard_gate_ids") or []
    ]
    semantic_issue_ids = _finding_ids(
        semantic_findings,
        minimum_severity="minor",
    )
    visual_severity_floor = (
        "actionable_minor"
        if include_minor_visual_failures
        else "major_plus_actionable_text_aesthetic_and_safe_focal_minor"
        if promote_text_aesthetic_repairs
        else "major_plus_safe_focal_minor"
    )
    readability_ids = _visual_metric_ids(
        visual_findings,
        categories=READABILITY_CATEGORIES,
        include_actionable_minor=include_minor_visual_failures,
        promoted_minor_finding_ids=promoted_minor_focal_ids,
    )
    layout_ids = _visual_metric_ids(
        visual_findings,
        categories=LAYOUT_EFFICIENCY_CATEGORIES,
        include_actionable_minor=include_minor_visual_failures,
        promoted_minor_finding_ids=promoted_minor_focal_ids,
    )
    aesthetic_ids = _visual_metric_ids(
        visual_findings,
        categories=AESTHETIC_INTEGRATION_CATEGORIES,
        include_actionable_minor=include_minor_visual_failures,
        promoted_minor_categories=(
            PROMOTED_MINOR_VISUAL_CATEGORIES
            if promote_text_aesthetic_repairs
            else set()
        ),
        promoted_minor_finding_ids=promoted_minor_focal_ids,
    )

    stretch = (
        (deterministic_checks.get("diagnostics") or {}).get(
            "content_stretch_audit"
        )
        or {}
    )
    if stretch.get("risk") == "high":
        layout_ids.append("DET-CONTENT-STRETCH")

    metrics = [
        _count_metric(
            metric_id="immutable_safety",
            label="Immutable and render safety",
            evidence_ids=failed_hard_gates,
            route="reject_handoff",
            definition=(
                "Failed deterministic ownership, clipping, overlap, aspect-ratio, "
                "or immutable-content gates."
            ),
        ),
        _count_metric(
            metric_id="semantic_accuracy",
            label="Semantic accuracy",
            evidence_ids=semantic_issue_ids,
            route="upstream_regeneration",
            definition=(
                "Gemini semantic findings at minor severity or above. Every "
                "reported semantic defect must be resolved."
            ),
        ),
        _count_metric(
            metric_id="visual_readability",
            label="Visual readability",
            evidence_ids=readability_ids,
            route="bounded_mutable_repair_or_human",
            definition=(
                "Claude legibility, contrast, overlap, chart-readability, or "
                "map-readability findings at the configured visual severity floor."
            ),
        ),
        _count_metric(
            metric_id="layout_efficiency",
            label="Layout efficiency",
            evidence_ids=layout_ids,
            route="bounded_layout_repair_or_phase4_shortening",
            definition=(
                "Claude layout, whitespace, or hierarchy findings at the "
                "configured visual severity floor, plus deterministic high "
                "content-stretch risk."
            ),
        ),
        _count_metric(
            metric_id="aesthetic_integration",
            label="Aesthetic integration",
            evidence_ids=aesthetic_ids,
            route="bounded_mutable_repair_or_human",
            definition=(
                "Claude background, theme, color, focal-media, or generated-media "
                "findings at the configured visual severity floor. Actionable "
                "minor text-aesthetic findings are included when the dedicated "
                "text-aesthetic policy is enabled; agent-proposed minor focal "
                "patches are included only after deterministic authorization."
            ),
        ),
    ]
    failed_metric_ids = [
        item["metric_id"] for item in metrics if item["status"] == "fail"
    ]
    warning_signals: list[dict[str, Any]] = []
    if stretch.get("risk") == "moderate":
        warning_signals.append(
            {
                "signal_id": "DET-CONTENT-STRETCH",
                "category": "layout_efficiency",
                "value": "moderate",
                "effect": "reported_only",
            }
        )
    return {
        "schema": "clearvis_phase5_simple_validation_report_v1",
        "policy_version": SIMPLE_METRIC_POLICY_VERSION,
        "status": "pass" if not failed_metric_ids else "fail",
        "acceptance_rule": (
            "Pass only when all five issue-count metrics are less than or equal "
            "to zero. "
            + (
                "This run explicitly promotes safely actionable minor visual "
                "findings to failures. Report-only minor observations remain "
                "warnings. "
                if include_minor_visual_failures
                else (
                    "Actionable minor text-aesthetic findings are promoted to "
                    "bounded styling failures, and safe agent-proposed minor focal "
                    "patches are promoted after deterministic authorization; other "
                    "minor visual findings remain recommendations. "
                    if promote_text_aesthetic_repairs
                    else "Safe agent-proposed minor focal patches are promoted "
                    "after deterministic authorization; other minor visual "
                    "findings are recommendations and do not fail the draft. "
                )
            )
            + "Semantic defects remain zero-tolerance."
        ),
        "visual_severity_floor": visual_severity_floor,
        "promoted_minor_focal_finding_ids": sorted(
            promoted_minor_focal_ids
        ),
        "metrics": metrics,
        "failed_metric_ids": failed_metric_ids,
        "warning_signals": warning_signals,
    }


def build_repair_prompt(
    *,
    validation_report: dict[str, Any],
    decision: dict[str, Any],
    semantic_review: dict[str, Any],
    visual_review: dict[str, Any],
) -> dict[str, Any]:
    """Create the bounded prompt artifact consumed by the appropriate fixer."""

    failed_metrics = [
        item
        for item in validation_report.get("metrics") or []
        if item.get("status") == "fail"
    ]
    if not failed_metrics:
        return {
            "schema": "clearvis_phase5_repair_prompt_v1",
            "status": "not_required",
            "target": None,
            "automatic_execution_allowed": False,
            "bounded_mutable_execution_allowed": False,
            "failed_metric_ids": [],
            "prompt": None,
        }

    if decision.get("hard_gate_failure_ids"):
        status = "blocked_invalid_handoff"
        target = "phase4_handoff_owner"
    elif decision.get("human_review_required"):
        status = "blocked_human_review"
        target = "human_reviewer"
    elif decision.get("upstream_revision_required"):
        status = "ready_for_upstream_regeneration"
        target = "clearvis_upstream_pipeline"
    elif decision.get("phase4_compaction_required"):
        status = "ready_for_phase4_layout_shortening"
        target = "phase4_layout_pipeline"
    elif decision.get("mutable_revision_required"):
        status = "ready_for_mutable_revision"
        target = "openai_phase4_mutable_fixer"
    else:
        status = "blocked_no_safe_route"
        target = "human_reviewer"

    metric_lines = [
        (
            f"- {item['metric_id']}: {item['value']} issue(s), threshold "
            f"{item['operator']} {item['threshold']}; evidence "
            f"{', '.join(item['evidence_ids']) or 'none'}."
        )
        for item in failed_metrics
    ]
    semantic_by_id = {
        str(item["finding_id"]): item
        for item in (semantic_review.get("review") or {}).get("findings") or []
    }
    visual_by_id = {
        str(item["finding_id"]): item
        for item in (visual_review.get("review") or {}).get("findings") or []
    }
    issue_lines: list[str] = []
    for finding_id in decision.get("upstream_finding_ids") or []:
        finding = semantic_by_id.get(str(finding_id)) or {}
        issue_lines.append(
            f"- {finding_id}: {finding.get('recommendation') or finding.get('evidence')}"
        )
    for instruction in decision.get("instructions") or []:
        issue_lines.append(
            f"- {', '.join(instruction['finding_ids'])}: "
            f"{instruction['instruction']}"
        )
    for finding_id in decision.get("canvas_compaction_finding_ids") or []:
        finding = visual_by_id.get(str(finding_id)) or {}
        instruction = finding.get("instruction") or (
            "Shorten and rebalance the existing Phase 4 regions without changing "
            "their order, topology, content, or media ownership."
        )
        issue_lines.append(f"- {finding_id}: {instruction}")

    route_instruction = {
        "phase4_handoff_owner": (
            "Repair the invalid Phase 4 handoff before any model review or visual "
            "revision is attempted."
        ),
        "human_reviewer": (
            "Do not modify the artifact automatically. Resolve the unsupported "
            "finding and rerun validation."
        ),
        "clearvis_upstream_pipeline": (
            "Return to the responsible retrieval, narrative, chart-routing, or "
            "binding step. Regenerate from verified records and do not invent data."
        ),
        "phase4_layout_pipeline": (
            "Run a controlled content-aware Phase 4 shortening pass. Preserve the "
            "LayoutBank document, region order, topology, immutable content, and "
            "chart/map ownership."
        ),
        "openai_phase4_mutable_fixer": (
            "Revise only the allowlisted mutable presentation targets. Keep all "
            "text, values, labels, sources, chart subtype, data encodings, mark "
            "coordinates, LayoutBank identity, region order, and canvas unchanged."
        ),
    }[target]
    prompt = "\n".join(
        [
            "You are repairing a validated ClearVis infographic draft.",
            route_instruction,
            "",
            "Failed metrics:",
            *metric_lines,
            "",
            "Required corrections:",
            *(issue_lines or ["- Use the failed metric evidence to correct the draft."]),
            "",
            "Return a complete candidate for deterministic revalidation.",
        ]
    )
    feedback = " ".join(
        [
            f"Failed metrics: {', '.join(item['metric_id'] for item in failed_metrics)}.",
            route_instruction,
            " ".join(issue_lines),
        ]
    )[:2000]
    return {
        "schema": "clearvis_phase5_repair_prompt_v1",
        "status": status,
        "target": target,
        "automatic_execution_allowed": (
            status == "ready_for_mutable_revision"
        ),
        "bounded_mutable_execution_allowed": bool(
            decision.get("mutable_revision_required")
            and not decision.get("hard_gate_failure_ids")
            and not decision.get("human_review_required")
            and not decision.get("phase4_compaction_required")
        ),
        "failed_metric_ids": [
            item["metric_id"] for item in failed_metrics
        ],
        "feedback": feedback,
        "prompt": prompt,
    }


def _bounded_mutable_feedback(
    coordinated_decision: dict[str, Any],
) -> str:
    decision = coordinated_decision.get("decision") or {}
    operations = decision.get("repair_operations") or []
    operation_lines = [
        (
            f"{item.get('finding_id')}: {item.get('operation')} on "
            f"{item.get('layer')}; {item.get('instruction')}"
        )
        for item in operations
    ]
    return " ".join(
        [
            "Apply only the deterministic-authorized mutable visual operations.",
            "Semantic findings are recorded separately and are not instructions "
            "for this mutable draft.",
            "Do not change immutable text, values, chart or map semantics, data "
            "encodings, labels, sources, layout identity, or canvas.",
            " ".join(operation_lines),
        ]
    )[:2000]


def _presentation_metrics_pass(
    validation_report: dict[str, Any],
) -> bool:
    return all(
        metric.get("status") == "pass"
        for metric in validation_report.get("metrics") or []
        if metric.get("metric_id") != "semantic_accuracy"
    )


def coordinate_reviews(
    *,
    semantic_review: dict[str, Any],
    visual_review: dict[str, Any],
    deterministic_checks: dict[str, Any],
    include_minor_repairs: bool = False,
    promote_text_aesthetic_repairs: bool = True,
) -> dict[str, Any]:
    semantic_findings = list(
        (semantic_review.get("review") or {}).get("findings") or []
    )
    visual_findings = list((visual_review.get("review") or {}).get("findings") or [])
    validation_report = build_simple_validation_report(
        semantic_review=semantic_review,
        visual_review=visual_review,
        deterministic_checks=deterministic_checks,
        include_minor_visual_failures=include_minor_repairs,
        promote_text_aesthetic_repairs=promote_text_aesthetic_repairs,
    )
    upstream_ids = _finding_ids(
        semantic_findings,
        minimum_severity="minor",
    )
    deferred_semantic_info_ids = [
        str(item["finding_id"])
        for item in semantic_findings
        if str(item.get("severity") or "info") == "info"
    ]
    mutable_ids: list[str] = []
    human_ids: list[str] = []
    deferred_minor_ids: list[str] = []
    promoted_text_aesthetic_ids: list[str] = []
    promoted_safe_focal_ids: list[str] = []
    compaction_ids: list[str] = []
    instructions: list[dict[str, Any]] = []
    repair_operations: list[dict[str, Any]] = []
    background_focal_authorizations: list[dict[str, Any]] = []

    for finding in visual_findings:
        finding_id = str(finding["finding_id"])
        severity = str(finding["severity"])
        action = str(finding["recommended_action"])
        layer = str(finding["layer_target"])
        category = str(finding.get("category") or "")
        promoted_text_aesthetic_minor = bool(
            promote_text_aesthetic_repairs
            and severity == "minor"
            and category in PROMOTED_MINOR_VISUAL_CATEGORIES
        )
        promoted_safe_focal_minor = bool(
            severity == "minor"
            and action in PROMOTED_MINOR_VISUAL_ACTIONS
            and finding_id
            in set(
                validation_report.get(
                    "promoted_minor_focal_finding_ids"
                )
                or []
            )
        )
        is_selected_severity = (
            SEVERITY_ORDER[severity] >= SEVERITY_ORDER["major"]
            or (include_minor_repairs and severity == "minor")
            or promoted_text_aesthetic_minor
            or promoted_safe_focal_minor
        )
        if not is_selected_severity:
            if severity == "minor":
                deferred_minor_ids.append(finding_id)
            continue
        if severity == "minor" and (
            action == "report_only" or layer in {"upstream", "none"}
        ):
            deferred_minor_ids.append(finding_id)
            continue
        if action == "canvas_compaction_required":
            compaction_ids.append(finding_id)
            continue
        if action == "report_only" or layer in {"upstream", "none"}:
            human_ids.append(finding_id)
            continue
        authorized_bbox = finding.get("bbox")
        background_focal_authorization = None
        if action == "background_focal_patch":
            authorization = _authorize_background_focal_patch(
                finding,
                deterministic_checks,
            )
            if authorization["status"] == "pass" and any(
                item.get("status") == "pass"
                for item in background_focal_authorizations
            ):
                authorization = {
                    **authorization,
                    "status": "fail",
                    "authorized_bbox": None,
                    "failure_reasons": [
                        *authorization["failure_reasons"],
                        "one_background_focal_patch_per_round",
                    ],
                }
            background_focal_authorizations.append(authorization)
            if authorization["status"] != "pass":
                if severity == "minor":
                    deferred_minor_ids.append(finding_id)
                else:
                    human_ids.append(finding_id)
                continue
            authorized_bbox = authorization["authorized_bbox"]
            background_focal_authorization = authorization
        target = ACTION_TARGETS.get(action)
        if target is None or layer not in ACTION_LAYERS[action]:
            human_ids.append(finding_id)
            continue
        mutable_ids.append(finding_id)
        if promoted_text_aesthetic_minor:
            promoted_text_aesthetic_ids.append(finding_id)
        if promoted_safe_focal_minor:
            promoted_safe_focal_ids.append(finding_id)
        instructions.append(
            {
                "finding_ids": [finding_id],
                "target": target,
                "instruction": finding["instruction"],
            }
        )
        repair_operation = {
            "finding_id": finding_id,
            "operation": action,
            "layer": layer,
            "layer_or_region_id": finding.get("layer_or_region_id"),
            "bbox": authorized_bbox,
            "phase4_target": target,
            "instruction": finding["instruction"],
        }
        if background_focal_authorization:
            repair_operation["background_focal_authorization"] = (
                background_focal_authorization
            )
        repair_operations.append(repair_operation)

    hard_gate_failures = list(deterministic_checks.get("failed_hard_gate_ids") or [])
    stretch_audit = (
        (deterministic_checks.get("diagnostics") or {}).get(
            "content_stretch_audit"
        )
        or {}
    )
    if (
        stretch_audit.get("risk") == "high"
        and "DET-CONTENT-STRETCH" not in compaction_ids
    ):
        compaction_ids.append("DET-CONTENT-STRETCH")
    if hard_gate_failures:
        status = "invalid_phase4_handoff"
    elif human_ids:
        status = "needs_human"
    elif upstream_ids:
        status = "upstream_required"
    elif compaction_ids:
        status = "phase4_compaction_required"
    elif mutable_ids:
        status = "mutable_revision_recommended"
    else:
        status = "approved"

    decision = {
        "summary": (
            f"The five-metric scorecard is {validation_report['status']}. "
            f"Deterministic routing selected {len(mutable_ids)} mutable repair(s), "
            f"{len(compaction_ids)} canvas-compaction request(s), "
            f"{len(upstream_ids)} upstream issue(s), and "
            f"{len(human_ids)} human-only issue(s)."
        ),
        "status": status,
        "mutable_revision_required": bool(mutable_ids),
        "upstream_revision_required": bool(upstream_ids),
        "phase4_compaction_required": bool(compaction_ids),
        "human_review_required": bool(human_ids),
        "hard_gate_failure_ids": hard_gate_failures,
        "mutable_finding_ids": mutable_ids,
        "upstream_finding_ids": upstream_ids,
        "canvas_compaction_finding_ids": compaction_ids,
        "human_finding_ids": human_ids,
        "deferred_minor_finding_ids": deferred_minor_ids,
        "promoted_text_aesthetic_finding_ids": (
            promoted_text_aesthetic_ids
        ),
        "promoted_safe_focal_finding_ids": promoted_safe_focal_ids,
        "deferred_semantic_info_finding_ids": deferred_semantic_info_ids,
        "background_focal_authorizations": background_focal_authorizations,
        "bounded_mutable_revision_allowed_with_upstream_findings": bool(
            mutable_ids and upstream_ids
        ),
        "upstream_findings_block_final_approval": bool(upstream_ids),
        "failed_metric_ids": validation_report["failed_metric_ids"],
        "instructions": instructions,
        "repair_operations": repair_operations,
        "phase4_action_requests": [
            {
                "action": (
                    "content_aware_canvas_shortening_required"
                    if finding_id == "DET-CONTENT-STRETCH"
                    else "canvas_compaction_required"
                ),
                "finding_id": finding_id,
                "policy": (
                    "Rerun controlled Phase 4 layout shortening while preserving the "
                    "selected LayoutBank document, region order, topology, immutable "
                    "content, and chart/map ownership."
                ),
            }
            for finding_id in compaction_ids
        ],
    }
    repair_prompt = build_repair_prompt(
        validation_report=validation_report,
        decision=decision,
        semantic_review=semantic_review,
        visual_review=visual_review,
    )
    return {
        "authority": "deterministic_policy",
        "role": "review_coordinator",
        "version": COORDINATOR_VERSION,
        "model": None,
        "llm_call_used": False,
        "input_sha256": sha256_json(
            {
                "semantic_review": semantic_review.get("review"),
                "visual_review": visual_review.get("review"),
                "deterministic_status": deterministic_checks.get("status"),
            }
        ),
        "decision": decision,
        "validation_report": validation_report,
        "repair_prompt": repair_prompt,
    }


def write_findings_overlay(
    image_path: Path,
    visual_review: dict[str, Any],
    output_path: Path,
) -> None:
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
    draw = ImageDraw.Draw(image)
    colors = {
        "info": "#2563EB",
        "minor": "#D97706",
        "major": "#DC2626",
        "blocking": "#7F1D1D",
    }
    width, height = image.size
    for finding in (visual_review.get("review") or {}).get("findings") or []:
        bbox = finding.get("bbox")
        if not _valid_bbox(bbox) or bbox is None:
            continue
        color = colors[str(finding.get("severity") or "info")]
        xy = (
            round(bbox[0] * width),
            round(bbox[1] * height),
            round(bbox[2] * width),
            round(bbox[3] * height),
        )
        line_width = max(2, round(max(width, height) / 500))
        draw.rectangle(xy, outline=color, width=line_width)
        label = f"{finding['finding_id']} {finding['severity']}"
        label_box = draw.textbbox((xy[0], xy[1]), label)
        label_height = label_box[3] - label_box[1] + 8
        label_y = max(0, xy[1] - label_height)
        draw.rectangle(
            (xy[0], label_y, xy[0] + label_box[2] - label_box[0] + 8, xy[1]),
            fill=color,
        )
        draw.text((xy[0] + 4, label_y + 3), label, fill="white")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG", optimize=True)


def _copy_round_source(
    source_dir: Path,
    round_dir: Path,
) -> tuple[Path, Path]:
    round_dir.mkdir(parents=True, exist_ok=True)
    source_svg = source_dir / "infographic.svg"
    source_png = source_dir / "infographic.png"
    target_svg = round_dir / "infographic.svg"
    target_png = round_dir / "infographic.png"
    shutil.copy2(source_svg, target_svg)
    if source_png.exists():
        shutil.copy2(source_png, target_png)
    else:
        render_png(target_svg, target_png)
    for name in (
        "render_manifest.json",
        "immutable_registry.json",
        "llm_decoration_plan.json",
        "generated_design_plate_contract.json",
        "generated_design_plate.png",
        "design_plate_guide.png",
        "background_focal_patch_mask.png",
        "background_focal_patch_candidate.png",
        "generated_image_contract.json",
        "generated_layout_image.png",
        "map_provider_contract.json",
    ):
        source = source_dir / name
        if source.exists():
            shutil.copy2(source, round_dir / name)
    return target_svg, target_png


def _revision_renderer_kwargs(
    *,
    initial_manifest: dict[str, Any],
    revision_model: str | None,
    max_design_plate_attempts: int,
) -> dict[str, Any]:
    mutable = initial_manifest.get("mutable") or {}
    focal = mutable.get("generated_image_contract") or {}
    map_contract = initial_manifest.get("map_provider_contract") or {}
    return {
        "layout_policy": str(mutable.get("layout_policy") or "tolerant"),
        "tolerance": float(mutable.get("tolerance") or 0.12),
        "decoration_model": str(revision_model or DEFAULT_OPENAI_REVISION_MODEL),
        "image_model": str(focal.get("model") or "gpt-image-2"),
        "map_provider": str(map_contract.get("provider") or "coordinate_inset"),
        "creative_layout": bool(mutable.get("creative_layout")),
        "structural_reference_layout": bool(
            mutable.get("structural_reference_layout")
        ),
        "controlled_layout": bool(mutable.get("controlled_layout")),
        "vector_scene": False,
        "layered_vector_scene": False,
        "integrated_editorial_scene": False,
        "compact_prompts": mutable.get("prompt_profile") == "compact",
        "preserve_source_image_slot": bool(
            mutable.get("preserve_source_image_slot")
        ),
        "aesthetic_batch_context": mutable.get("aesthetic_batch_context"),
        "aesthetic_policy": str(mutable.get("aesthetic_policy") or "report"),
        "target_display_width": int(mutable.get("target_display_width") or 960),
        "design_plate_profile": OFFICIAL_DESIGN_PLATE_PROFILE,
        "design_plate_max_attempts": max_design_plate_attempts,
        "design_plate_capacity_rebalance": bool(
            mutable.get("design_plate_capacity_rebalance")
        ),
        "compact_canvas": bool(mutable.get("compact_canvas")),
    }


def _revision_media_source_kwargs(
    current_render_dir: Path,
    revision_guidance: dict[str, Any],
) -> dict[str, Path]:
    operations = list(revision_guidance.get("repair_operations") or [])
    global_background_revision = any(
        operation.get("operation") == "background_plate_revision"
        for operation in operations
    )
    local_background_patch = any(
        operation.get("operation") == "background_focal_patch"
        for operation in operations
    )
    plate_path = current_render_dir / "generated_design_plate.png"
    contract_path = (
        current_render_dir / "generated_design_plate_contract.json"
    )
    generated_image_contract_path = (
        current_render_dir / "generated_image_contract.json"
    )
    required_paths = [generated_image_contract_path]
    if not global_background_revision or local_background_patch:
        required_paths.extend([plate_path, contract_path])
    missing = [str(path) for path in required_paths if not path.exists()]
    if missing:
        raise Phase5ReviewError(
            "A bounded revision must preserve unaffected mutable media, but "
            "an exact source artifact is missing: "
            + ", ".join(missing)
        )
    source_kwargs = {
        "base_generated_image_contract_path": (
            generated_image_contract_path
        ),
    }
    if not global_background_revision or local_background_patch:
        source_kwargs.update(
            {
                "base_design_plate_path": plate_path,
                "base_design_plate_contract_path": contract_path,
            }
        )
    generated_image_contract = load_json(generated_image_contract_path)
    if generated_image_contract.get("status") == "generated":
        generated_image_path = (
            current_render_dir / "generated_layout_image.png"
        )
        if not generated_image_path.exists():
            raise Phase5ReviewError(
                "The source draft has generated focal media, but its exact image "
                f"artifact is missing: {generated_image_path}"
            )
        source_kwargs["base_generated_image_path"] = generated_image_path
    return source_kwargs


def _local_background_patch_source_kwargs(
    current_render_dir: Path,
    revision_guidance: dict[str, Any],
) -> dict[str, Path]:
    """Backward-compatible name for revision media carry-forward."""

    return _revision_media_source_kwargs(
        current_render_dir,
        revision_guidance,
    )


def _copy_selected_artifact(source_dir: Path, output_dir: Path, round_index: int) -> None:
    selected = output_dir / "selected"
    selected.mkdir(parents=True, exist_ok=True)
    for name in (
        "infographic.svg",
        "infographic.png",
        "render_manifest.json",
        "immutable_registry.json",
        "llm_decoration_plan.json",
        "generated_design_plate_contract.json",
        "generated_design_plate.png",
        "background_focal_patch_mask.png",
        "background_focal_patch_candidate.png",
        "generated_image_contract.json",
        "generated_layout_image.png",
    ):
        source = source_dir / name
        if source.exists():
            shutil.copy2(source, selected / name)
    write_json(
        selected / "selection.json",
        {
            "selected_round": round_index,
            "source_directory": str(source_dir),
            "selected_at": now_utc(),
        },
    )


def _validation_report_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Simple Multi-Agent Validation Report",
        "",
        f"- Status: **{report['status']}**",
        f"- Policy: `{report['policy_version']}`",
        "",
        "| Metric | Value | Threshold | Status | Evidence |",
        "| --- | ---: | ---: | --- | --- |",
    ]
    for metric in report.get("metrics") or []:
        evidence = ", ".join(metric.get("evidence_ids") or []) or "-"
        lines.append(
            f"| {metric['label']} | {metric['value']} | "
            f"`{metric['operator']} {metric['threshold']}` | "
            f"**{metric['status']}** | {evidence} |"
        )
    lines.extend(
        [
            "",
            "## Decision Rule",
            "",
            report["acceptance_rule"],
            "",
        ]
    )
    warnings = report.get("warning_signals") or []
    if warnings:
        lines.extend(
            [
                "## Warnings",
                "",
                *[
                    f"- `{item['signal_id']}`: {item['category']} is "
                    f"`{item['value']}` ({item['effect']})."
                    for item in warnings
                ],
                "",
            ]
        )
    return "\n".join(lines)


def _repair_prompt_markdown(repair_prompt: dict[str, Any]) -> str:
    lines = [
        "# Repair Prompt",
        "",
        f"- Status: **{repair_prompt['status']}**",
        f"- Target: `{repair_prompt.get('target') or 'none'}`",
        "- Primary-route automatic execution allowed: "
        f"**{'yes' if repair_prompt.get('automatic_execution_allowed') else 'no'}**",
        "- Independent bounded mutable draft allowed: "
        f"**{'yes' if repair_prompt.get('bounded_mutable_execution_allowed') else 'no'}**",
        "",
    ]
    if repair_prompt.get("prompt"):
        lines.extend(["## Prompt", "", str(repair_prompt["prompt"]), ""])
    else:
        lines.extend(["No repair prompt is required because all metrics passed.", ""])
    return "\n".join(lines)


def _write_decision_artifacts(
    round_dir: Path,
    coordinated_decision: dict[str, Any],
) -> None:
    write_json(round_dir / "decision.json", coordinated_decision)
    validation_report = coordinated_decision["validation_report"]
    repair_prompt = coordinated_decision["repair_prompt"]
    write_json(round_dir / "validation_report.json", validation_report)
    write_json(round_dir / "repair_prompt.json", repair_prompt)
    (round_dir / "VALIDATION_REPORT.md").write_text(
        _validation_report_markdown(validation_report),
        encoding="utf-8",
    )
    (round_dir / "REPAIR_PROMPT.md").write_text(
        _repair_prompt_markdown(repair_prompt),
        encoding="utf-8",
    )


def _summary_markdown(manifest: dict[str, Any]) -> str:
    lines = [
        "# Phase 5 Background-Media-Aware Review",
        "",
        f"- Status: **{manifest['status']}**",
        f"- Mode: `{manifest['mode']}`",
        f"- Selected round: **{manifest['selection']['round']}**",
        f"- Gemini semantic calls: **{manifest['cost_control']['actual_calls']['gemini']}**",
        f"- Claude visual calls: **{manifest['cost_control']['actual_calls']['claude']}**",
        f"- Reviewer cache hits: **{sum(bool(value) for value in manifest['cost_control']['review_cache_hits'].values())}**",
        f"- OpenAI revision authorized: **{'yes' if manifest['cost_control']['openai_revision_authorized'] else 'no'}**",
        f"- OpenAI revision rounds: **{manifest['cost_control']['actual_calls']['openai_revision_rounds']}**",
        "",
        "## Decision",
        "",
        manifest["final_decision"]["decision"]["summary"],
        "",
        "## Metric Status",
        "",
        "| Metric | Value | Threshold | Status |",
        "| --- | ---: | ---: | --- |",
        *[
            f"| {item['label']} | {item['value']} | "
            f"`{item['operator']} {item['threshold']}` | "
            f"**{item['status']}** |"
            for item in manifest["final_decision"]["validation_report"]["metrics"]
        ],
        "",
        "## Initial Findings",
        "",
        "| ID | Reviewer | Severity | Category | Route | Evidence |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    semantic = (
        (manifest.get("rounds") or [{}])[0].get("semantic_review") or {}
    ).get("review") or {}
    visual = (
        (manifest.get("rounds") or [{}])[0].get("visual_review") or {}
    ).get("review") or {}
    findings = [
        ("Gemini semantic", item, "upstream")
        for item in semantic.get("findings") or []
    ] + [
        (
            "Claude visual",
            item,
            str(item.get("recommended_action") or "report_only"),
        )
        for item in visual.get("findings") or []
    ]
    if not findings:
        lines.append("| - | - | - | - | - | No findings. |")
    for reviewer, item, route in findings:
        evidence = str(item.get("evidence") or "").replace("|", "\\|")
        lines.append(
            f"| {item['finding_id']} | {reviewer} | {item['severity']} | "
            f"{item['category']} | {route} | {evidence} |"
        )
    decision = manifest["final_decision"]["decision"]
    rounds = manifest.get("rounds") or []
    initial_decision = (
        ((rounds[0].get("decision") or {}).get("decision") or {})
        if rounds
        else decision
    )
    focal_authorizations = [
        {
            "round": review_round.get("round"),
            **authorization,
        }
        for review_round in rounds
        for authorization in (
            ((review_round.get("decision") or {}).get("decision") or {}).get(
                "background_focal_authorizations"
            )
            or []
        )
    ]
    if focal_authorizations:
        lines.extend(
            [
                "",
                "## Background Focal Authorization",
                "",
                "| Round | Finding | Status | Authorized box | Area | Protected overlap |",
                "| ---: | --- | --- | --- | ---: | ---: |",
            ]
        )
        for authorization in focal_authorizations:
            bbox = authorization.get("authorized_bbox")
            bbox_label = (
                ", ".join(f"{float(value):.4f}" for value in bbox)
                if bbox
                else "-"
            )
            lines.append(
                f"| {authorization.get('round')} | "
                f"{authorization.get('finding_id') or '-'} | "
                f"**{authorization.get('status') or 'unknown'}** | "
                f"`[{bbox_label}]` | "
                f"{float(authorization.get('bbox_area') or 0.0):.4f} | "
                f"{len(authorization.get('protected_overlaps') or [])} |"
            )
        lines.extend(
            [
                "",
                "Bounded mutable draft allowed while upstream findings remain: "
                f"**{'yes' if initial_decision.get('bounded_mutable_revision_allowed_with_upstream_findings') else 'no'}**",
                "",
                "Upstream findings block final approval: "
                f"**{'yes' if initial_decision.get('upstream_findings_block_final_approval') else 'no'}**",
            ]
        )
    patch_audits = [
        {
            "round": review_round.get("round"),
            **audit,
        }
        for review_round in rounds
        if isinstance(
            audit := review_round.get("background_focal_patch_audit"),
            dict,
        )
    ]
    if patch_audits:
        lines.extend(
            [
                "",
                "## Local Patch Isolation",
                "",
                "| Round | Status | Pixel box | Changed outside box | Invariant |",
                "| ---: | --- | --- | ---: | --- |",
            ]
        )
        for audit in patch_audits:
            pixel_box = ", ".join(
                str(int(value))
                for value in audit.get("authorized_pixel_bbox") or []
            )
            lines.append(
                f"| {audit.get('round')} | "
                f"**{audit.get('status') or 'unknown'}** | "
                f"`[{pixel_box}]` | "
                f"{int(audit.get('outside_authorized_changed_pixel_count') or 0)} | "
                f"**{'pass' if audit.get('outside_authorized_pixel_invariant') is True else 'fail'}** |"
            )
    if len(rounds) > 1:
        final_round = rounds[-1]
        final_visual = (final_round.get("visual_review") or {}).get("review") or {}
        final_findings = final_visual.get("findings") or []
        lock_validation = final_round.get("immutable_lock_validation") or {}
        lines.extend(
            [
                "",
                "## Final Review",
                "",
                f"- Visual verdict: **{final_visual.get('verdict') or 'unknown'}**",
                f"- Remaining visual findings: **{len(final_findings)}**",
                f"- Immutable lock validation: "
                f"**{lock_validation.get('status') or 'not_run'}**",
                "",
                str(final_visual.get("summary") or "No final visual summary."),
            ]
        )
    lines.extend(
        [
            "",
            "## Layer Policy",
            "",
            "The background plate and eligible focal media are mutable. Reading surfaces "
            "have bounded presentation authority. Renderer-owned text, facts, charts, maps, "
            "labels, legends, sources, the selected LayoutBank document, region order, and "
            "topology remain immutable.",
            "",
            "The visual agent chooses either full background-plate regeneration or one "
            "authorized local focal patch. The local action reuses the current style and "
            "preserves all design-plate pixels outside its box.",
            "",
            "A canvas-compaction finding is a request for a controlled Phase 4 rerender. "
            "It is never implemented by cropping the reviewed artifact or adding filler.",
            "",
        ]
    )
    return "\n".join(lines)


def run_background_media_review(
    *,
    phase3_case_dir: Path,
    initial_render_dir: Path,
    output_dir: Path,
    mode: Literal["checks-only", "review-only", "review-and-revise"] = "review-only",
    semantic_model: str = DEFAULT_GEMINI_SEMANTIC_MODEL,
    visual_model: str = DEFAULT_CLAUDE_VISUAL_MODEL,
    revision_model: str | None = None,
    max_attempts: int = DEFAULT_MAX_REVIEW_ATTEMPTS,
    max_rounds: int = 2,
    max_design_plate_attempts: int = 1,
    include_minor_repairs: bool = False,
    promote_text_aesthetic_repairs: bool = True,
    review_long_edge: int = DEFAULT_REVIEW_LONG_EDGE,
    reuse_reviews: bool = True,
) -> dict[str, Any]:
    if max_attempts not in {1, 2}:
        raise Phase5ReviewError("Review attempts must be 1 or 2.")
    if max_rounds not in {1, 2}:
        raise Phase5ReviewError("Revision rounds must be 1 or 2.")
    if max_design_plate_attempts not in {1, 2}:
        raise Phase5ReviewError("Design-plate attempts must be 1 or 2.")
    if review_long_edge < 800:
        raise Phase5ReviewError("Review longest edge must be at least 800 pixels.")

    phase3_case_dir = phase3_case_dir.resolve()
    initial_render_dir = initial_render_dir.resolve()
    output_dir = output_dir.resolve()
    step1_path = phase3_case_dir / "step1_entities.json"
    step2_path = phase3_case_dir / "step2_story_spec.json"
    step5_path = phase3_case_dir / "step5_scaffold_binding.json"
    required_paths = [
        step2_path,
        step5_path,
        initial_render_dir / "infographic.svg",
        initial_render_dir / "render_manifest.json",
        initial_render_dir / "immutable_registry.json",
        initial_render_dir / "llm_decoration_plan.json",
    ]
    missing = [str(path) for path in required_paths if not path.exists()]
    if missing:
        raise Phase5ReviewError("Missing Phase 5 inputs: " + ", ".join(missing))

    output_dir.mkdir(parents=True, exist_ok=True)
    step1 = load_json(step1_path) if step1_path.exists() else None
    step2 = load_json(step2_path)
    step5 = load_json(step5_path)
    initial_manifest = load_json(initial_render_dir / "render_manifest.json")
    initial_registry = load_json(initial_render_dir / "immutable_registry.json")
    initial_decoration = load_json(initial_render_dir / "llm_decoration_plan.json")
    input_lock = {
        "schema": "clearvis_phase5_input_lock_v2",
        "created_at": now_utc(),
        "step2": {"path": str(step2_path), "sha256": sha256_file(step2_path)},
        "step5": {"path": str(step5_path), "sha256": sha256_file(step5_path)},
        "initial_render": {
            "path": str(initial_render_dir),
            "svg_sha256": sha256_file(initial_render_dir / "infographic.svg"),
            "manifest_sha256": sha256_file(
                initial_render_dir / "render_manifest.json"
            ),
            "registry_sha256": sha256_file(
                initial_render_dir / "immutable_registry.json"
            ),
        },
    }
    initial_plate = initial_render_dir / "generated_design_plate.png"
    initial_plate_contract = (
        initial_render_dir / "generated_design_plate_contract.json"
    )
    if initial_plate.exists() and initial_plate_contract.exists():
        input_lock["initial_render"]["design_plate_sha256"] = sha256_file(
            initial_plate
        )
        input_lock["initial_render"][
            "design_plate_contract_sha256"
        ] = sha256_file(initial_plate_contract)
    write_json(output_dir / "input_lock.json", input_lock)

    round_zero = output_dir / "round_0"
    _, round_zero_png = _copy_round_source(initial_render_dir, round_zero)
    checks_zero = run_deterministic_checks(
        step2_payload=step2,
        step5_payload=step5,
        render_manifest=initial_manifest,
        immutable_registry=initial_registry,
        render_dir=round_zero,
        png_path=round_zero_png,
    )
    write_json(round_zero / "deterministic_checks.json", checks_zero)
    review_image_zero = prepare_review_image(
        round_zero_png,
        round_zero / "review_overview.png",
        longest_edge=review_long_edge,
    )
    write_json(round_zero / "review_image.json", review_image_zero)

    calls = {"gemini": 0, "claude": 0, "openai_revision_rounds": 0}
    cache_hits = {"gemini": False, "claude": False}
    rounds: list[dict[str, Any]] = []
    repair_failures: list[dict[str, Any]] = []
    if checks_zero["status"] != "pass":
        empty_semantic = {
            "role": "semantic_reviewer",
            "status": "not_run_invalid_handoff",
            "review": {"verdict": "not_run", "summary": "", "findings": []},
        }
        empty_visual = {
            "role": "visual_reviewer",
            "status": "not_run_invalid_handoff",
            "review": {"verdict": "not_run", "summary": "", "findings": []},
        }
        decision = coordinate_reviews(
            semantic_review=empty_semantic,
            visual_review=empty_visual,
            deterministic_checks=checks_zero,
            promote_text_aesthetic_repairs=promote_text_aesthetic_repairs,
        )
        _write_decision_artifacts(round_zero, decision)
        rounds.append(
            {
                "round": 0,
                "directory": str(round_zero),
                "deterministic_checks": checks_zero,
                "semantic_review": empty_semantic,
                "visual_review": empty_visual,
                "decision": decision,
            }
        )
        selected_round = 0
        selected_dir = round_zero
        final_decision = decision
        status = "invalid_phase4_handoff"
    elif mode == "checks-only":
        empty_semantic = {
            "role": "semantic_reviewer",
            "status": "not_run_checks_only",
            "review": {"verdict": "not_run", "summary": "", "findings": []},
        }
        empty_visual = {
            "role": "visual_reviewer",
            "status": "not_run_checks_only",
            "review": {"verdict": "not_run", "summary": "", "findings": []},
        }
        decision = coordinate_reviews(
            semantic_review=empty_semantic,
            visual_review=empty_visual,
            deterministic_checks=checks_zero,
            promote_text_aesthetic_repairs=promote_text_aesthetic_repairs,
        )
        decision["decision"]["status"] = "checks_passed"
        _write_decision_artifacts(round_zero, decision)
        rounds.append(
            {
                "round": 0,
                "directory": str(round_zero),
                "deterministic_checks": checks_zero,
                "semantic_review": empty_semantic,
                "visual_review": empty_visual,
                "decision": decision,
            }
        )
        selected_round = 0
        selected_dir = round_zero
        final_decision = decision
        status = "checks_passed"
    else:
        semantic_context = build_semantic_review_context(
            step1_payload=step1,
            step2_payload=step2,
            step5_payload=step5,
            render_manifest=initial_manifest,
            svg_path=round_zero / "infographic.svg",
        )
        visual_context = build_background_aware_visual_context(
            render_manifest=initial_manifest,
            decoration_plan=initial_decoration,
            deterministic_checks=checks_zero,
            review_image=review_image_zero,
            review_stage="initial_post_render",
        )
        write_json(round_zero / "semantic_review_context.json", semantic_context)
        write_json(round_zero / "visual_review_context.json", visual_context)
        semantic_review = (
            _cached_review(
                round_zero / "semantic_review.json",
                role="semantic",
                model=semantic_model,
                prompt_version=SEMANTIC_PROMPT_VERSION,
                context=semantic_context,
            )
            if reuse_reviews
            else None
        )
        if semantic_review is None:
            semantic_review = review_semantics_with_gemini(
                semantic_context,
                model=semantic_model,
                max_attempts=max_attempts,
            )
            calls["gemini"] += 1
        else:
            cache_hits["gemini"] = True
        write_json(round_zero / "semantic_review.json", semantic_review)
        visual_review = (
            _cached_review(
                round_zero / "visual_review.json",
                role="visual",
                model=visual_model,
                prompt_version=VISUAL_PROMPT_VERSION,
                context=visual_context,
                image_path=round_zero / "review_overview.png",
            )
            if reuse_reviews
            else None
        )
        if visual_review is None:
            visual_review = review_visuals_with_claude(
                visual_context,
                round_zero / "review_overview.png",
                model=visual_model,
                max_attempts=max_attempts,
            )
            calls["claude"] += 1
        else:
            cache_hits["claude"] = True
        write_json(round_zero / "visual_review.json", visual_review)
        write_findings_overlay(
            round_zero / "review_overview.png",
            visual_review,
            round_zero / "visual_findings_overlay.png",
        )
        decision = coordinate_reviews(
            semantic_review=semantic_review,
            visual_review=visual_review,
            deterministic_checks=checks_zero,
            include_minor_repairs=include_minor_repairs,
            promote_text_aesthetic_repairs=promote_text_aesthetic_repairs,
        )
        _write_decision_artifacts(round_zero, decision)
        rounds.append(
            {
                "round": 0,
                "directory": str(round_zero),
                "deterministic_checks": checks_zero,
                "semantic_review": semantic_review,
                "visual_review": visual_review,
                "decision": decision,
            }
        )
        selected_round = 0
        selected_dir = round_zero
        final_decision = decision
        status = decision["decision"]["status"]

        can_revise = (
            mode == "review-and-revise"
            and decision["decision"]["mutable_revision_required"]
            and not decision["decision"]["phase4_compaction_required"]
            and not decision["decision"]["human_review_required"]
            and decision["repair_prompt"][
                "bounded_mutable_execution_allowed"
            ]
        )
        current_decoration = initial_decoration
        current_decision = decision
        current_render_dir = initial_render_dir
        for round_index in range(1, max_rounds + 1):
            if not can_revise:
                break
            revision_dir = output_dir / f"round_{round_index}"
            revision_guidance = {
                "source": "phase5_background_media_review",
                "review_cycle": round_index,
                "official_profile": OFFICIAL_DESIGN_PLATE_PROFILE,
                "review_sha256": sha256_json(
                    {
                        "semantic": semantic_review["review"],
                        "visual": rounds[-1]["visual_review"]["review"],
                        "decision": current_decision["decision"],
                    }
                ),
                "feedback": _bounded_mutable_feedback(current_decision),
                "instructions": current_decision["decision"]["instructions"],
                "repair_operations": current_decision["decision"][
                    "repair_operations"
                ],
            }
            try:
                local_source_kwargs = _revision_media_source_kwargs(
                    current_render_dir,
                    revision_guidance,
                )
            except Phase5ReviewError as exc:
                revision_dir.mkdir(parents=True, exist_ok=True)
                repair_failure = {
                    "round": round_index,
                    "stage": "revision_media_source",
                    "status": "skipped_preserved_source",
                    "reason": str(exc),
                    "exception_type": type(exc).__name__,
                    "immutable_source_preserved": True,
                    "global_background_regeneration_allowed": False,
                }
                write_json(
                    revision_dir / "revision_skip.json",
                    repair_failure,
                )
                repair_failures.append(repair_failure)
                status = "revision_incomplete"
                can_revise = False
                break
            try:
                render_phase4_from_files(
                    step5_path=step5_path,
                    step2_path=step2_path,
                    output_dir=revision_dir,
                    revision_guidance=revision_guidance,
                    base_decoration_plan=current_decoration.get("plan") or {},
                    base_decoration_contract=current_decoration,
                    **local_source_kwargs,
                    **_revision_renderer_kwargs(
                        initial_manifest=initial_manifest,
                        revision_model=revision_model,
                        max_design_plate_attempts=max_design_plate_attempts,
                    ),
                )
            except (Phase4InputError, ValueError) as exc:
                revision_dir.mkdir(parents=True, exist_ok=True)
                repair_failure = {
                    "round": round_index,
                    "stage": "bounded_phase4_rerender",
                    "status": "skipped_preserved_source",
                    "reason": str(exc),
                    "exception_type": type(exc).__name__,
                    "immutable_source_preserved": True,
                    "global_background_regeneration_allowed": False,
                }
                write_json(revision_dir / "revision_skip.json", repair_failure)
                repair_failures.append(repair_failure)
                status = "revision_incomplete"
                can_revise = False
                break
            calls["openai_revision_rounds"] += 1
            current_render_dir = revision_dir
            revision_png = revision_dir / "infographic.png"
            if not revision_png.exists():
                render_png(revision_dir / "infographic.svg", revision_png)
            revised_manifest = load_json(revision_dir / "render_manifest.json")
            revised_registry = load_json(revision_dir / "immutable_registry.json")
            current_decoration = load_json(revision_dir / "llm_decoration_plan.json")
            lock_validation = validate_revision_locks(
                initial_manifest=initial_manifest,
                revised_manifest=revised_manifest,
                initial_registry=initial_registry,
                revised_registry=revised_registry,
            )
            write_json(revision_dir / "immutable_lock_validation.json", lock_validation)
            revised_checks = run_deterministic_checks(
                step2_payload=step2,
                step5_payload=step5,
                render_manifest=revised_manifest,
                immutable_registry=revised_registry,
                render_dir=revision_dir,
                png_path=revision_png,
            )
            write_json(revision_dir / "deterministic_checks.json", revised_checks)
            revised_review_image = prepare_review_image(
                revision_png,
                revision_dir / "review_overview.png",
                longest_edge=review_long_edge,
            )
            write_json(revision_dir / "review_image.json", revised_review_image)
            revised_visual_context = build_background_aware_visual_context(
                render_manifest=revised_manifest,
                decoration_plan=current_decoration,
                deterministic_checks=revised_checks,
                review_image=revised_review_image,
                review_stage=f"post_revision_round_{round_index}",
            )
            write_json(
                revision_dir / "visual_review_context.json",
                revised_visual_context,
            )
            revised_visual_review = review_visuals_with_claude(
                revised_visual_context,
                revision_dir / "review_overview.png",
                model=visual_model,
                max_attempts=max_attempts,
            )
            calls["claude"] += 1
            write_json(revision_dir / "visual_review.json", revised_visual_review)
            write_findings_overlay(
                revision_dir / "review_overview.png",
                revised_visual_review,
                revision_dir / "visual_findings_overlay.png",
            )
            revised_decision = coordinate_reviews(
                semantic_review=semantic_review,
                visual_review=revised_visual_review,
                deterministic_checks=revised_checks,
                include_minor_repairs=include_minor_repairs,
                promote_text_aesthetic_repairs=promote_text_aesthetic_repairs,
            )
            _write_decision_artifacts(revision_dir, revised_decision)
            rounds.append(
                {
                    "round": round_index,
                    "directory": str(revision_dir),
                    "deterministic_checks": revised_checks,
                    "semantic_review": {
                        **semantic_review,
                        "role": "semantic_review_reused_immutable_content",
                    },
                    "visual_review": revised_visual_review,
                    "decision": revised_decision,
                    "immutable_lock_validation": lock_validation,
                    "background_focal_patch_audit": (
                        (
                            (
                                revised_manifest.get("mutable") or {}
                            ).get("generated_design_plate_contract")
                            or {}
                        ).get("background_focal_patch")
                    ),
                }
            )
            candidate_accepted = (
                lock_validation["status"] == "pass"
                and revised_checks["status"] == "pass"
                and _presentation_metrics_pass(
                    revised_decision["validation_report"]
                )
            )
            if candidate_accepted:
                selected_round = round_index
                selected_dir = revision_dir
                final_decision = revised_decision
                status = (
                    "revised_upstream_required"
                    if revised_decision["decision"]["upstream_revision_required"]
                    else "revised_approved"
                )
                break
            current_decision = revised_decision
            final_decision = revised_decision
            status = "revision_incomplete"
            can_revise = (
                round_index < max_rounds
                and revised_decision["decision"]["mutable_revision_required"]
                and not revised_decision["decision"][
                    "phase4_compaction_required"
                ]
                and not revised_decision["decision"]["human_review_required"]
                and revised_decision["repair_prompt"][
                    "bounded_mutable_execution_allowed"
                ]
                and lock_validation["status"] == "pass"
            )

    _copy_selected_artifact(selected_dir, output_dir, selected_round)
    manifest = {
        "pipeline": "clearvis_phase5_background_media_aware_review",
        "version": "0.7.0",
        "generated_at": now_utc(),
        "mode": mode,
        "status": status,
        "official_phase4_profile": OFFICIAL_DESIGN_PLATE_PROFILE,
        "inputs": {
            "phase3_case_dir": str(phase3_case_dir),
            "initial_render_dir": str(initial_render_dir),
            "input_lock": "input_lock.json",
        },
        "agent_topology": {
            "deterministic_checker": "local_hard_gates_and_diagnostics",
            "semantic_reviewer": {
                "provider": "google",
                "model": semantic_model,
                "receives_image": False,
            },
            "visual_reviewer": {
                "provider": "anthropic",
                "model": visual_model,
                "receives_semantic_review": False,
                "image_policy": "native_aspect_ratio_long_edge_limited",
            },
            "coordinator": {
                "authority": "deterministic_policy",
                "model": None,
                "metric_policy": SIMPLE_METRIC_POLICY_VERSION,
            },
            "openai": {
                "role": "bounded_phase4_mutable_fixer_only",
                "used_for_review": False,
            },
        },
        "cost_control": {
            "default_mode": "review-only",
            "review_attempt_limit": max_attempts,
            "revision_round_limit": max_rounds,
            "design_plate_attempt_limit_per_revision": max_design_plate_attempts,
            "text_aesthetic_policy_version": TEXT_AESTHETIC_POLICY_VERSION,
            "actionable_minor_text_aesthetics_promoted": (
                promote_text_aesthetic_repairs
            ),
            "agent_proposed_safe_minor_focal_patches_promoted": True,
            "openai_revision_authorized": mode == "review-and-revise",
            "actual_calls": calls,
            "review_cache_enabled": reuse_reviews,
            "review_cache_hits": cache_hits,
            "policy": (
                "Gemini and Claude provide independent evidence. The coordinator is "
                "deterministic. OpenAI is called only after explicit review-and-revise "
                "authorization and only for an allowlisted mutable Phase 4 rerender. "
                "Semantic findings block approval but do not block an independently "
                "validated mutable draft."
            ),
        },
        "rounds": rounds,
        "repair_failures": repair_failures,
        "final_decision": final_decision,
        "selection": {
            "round": selected_round,
            "directory": "selected",
            "source_directory": str(selected_dir),
            "initial_artifact_preserved": True,
        },
        "outputs": {
            "input_lock": "input_lock.json",
            "summary": "REVIEW_SUMMARY.md",
            "validation_report": "VALIDATION_REPORT.md",
            "validation_report_json": "validation_report.json",
            "repair_prompt": "REPAIR_PROMPT.md",
            "repair_prompt_json": "repair_prompt.json",
            "selected": "selected",
        },
    }
    write_json(output_dir / "review_manifest.json", manifest)
    write_json(
        output_dir / "validation_report.json",
        final_decision["validation_report"],
    )
    write_json(
        output_dir / "repair_prompt.json",
        final_decision["repair_prompt"],
    )
    (output_dir / "VALIDATION_REPORT.md").write_text(
        _validation_report_markdown(final_decision["validation_report"]),
        encoding="utf-8",
    )
    (output_dir / "REPAIR_PROMPT.md").write_text(
        _repair_prompt_markdown(final_decision["repair_prompt"]),
        encoding="utf-8",
    )
    (output_dir / "REVIEW_SUMMARY.md").write_text(
        _summary_markdown(manifest),
        encoding="utf-8",
    )
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Review an official background-media-aware Phase 4 infographic with "
            "deterministic gates, Gemini semantic review, Claude visual review, and "
            "an optional OpenAI-powered bounded revision."
        )
    )
    parser.add_argument("phase3_case_dir", type=Path)
    parser.add_argument("initial_render_dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--mode",
        choices=("checks-only", "review-only", "review-and-revise"),
        default="review-only",
    )
    parser.add_argument(
        "--semantic-model",
        default=DEFAULT_GEMINI_SEMANTIC_MODEL,
    )
    parser.add_argument(
        "--visual-model",
        default=DEFAULT_CLAUDE_VISUAL_MODEL,
    )
    parser.add_argument(
        "--revision-model",
        default=DEFAULT_OPENAI_REVISION_MODEL,
        help="OpenAI model used for an authorized bounded mutable revision.",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        choices=(1, 2),
        default=DEFAULT_MAX_REVIEW_ATTEMPTS,
    )
    parser.add_argument("--max-rounds", type=int, choices=(1, 2), default=2)
    parser.add_argument(
        "--max-design-plate-attempts",
        type=int,
        choices=(1, 2),
        default=1,
    )
    parser.add_argument("--include-minor-repairs", action="store_true")
    parser.add_argument(
        "--defer-minor-text-aesthetics",
        action="store_true",
        help=(
            "Report minor text-aesthetic findings without routing them to "
            "the bounded OpenAI fixer."
        ),
    )
    parser.add_argument(
        "--review-long-edge",
        type=int,
        default=DEFAULT_REVIEW_LONG_EDGE,
    )
    parser.add_argument(
        "--no-review-cache",
        action="store_true",
        help="Ignore matching saved reviewer contracts and call the providers again.",
    )
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manifest = run_background_media_review(
            phase3_case_dir=args.phase3_case_dir,
            initial_render_dir=args.initial_render_dir,
            output_dir=args.output_dir,
            mode=args.mode,
            semantic_model=args.semantic_model,
            visual_model=args.visual_model,
            revision_model=args.revision_model,
            max_attempts=args.max_attempts,
            max_rounds=args.max_rounds,
            max_design_plate_attempts=args.max_design_plate_attempts,
            include_minor_repairs=args.include_minor_repairs,
            promote_text_aesthetic_repairs=(
                not args.defer_minor_text_aesthetics
            ),
            review_long_edge=args.review_long_edge,
            reuse_reviews=not args.no_review_cache,
        )
    except (Phase4InputError, Phase5ReviewError, ValidationError, ValueError) as exc:
        raise SystemExit(f"Phase 5 review failed: {exc}") from exc
    if args.stdout:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        print(f"Phase 5 status: {manifest['status']}")
        print(f"Review manifest: {args.output_dir / 'review_manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
