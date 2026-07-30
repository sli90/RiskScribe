"""Fact-safe, typography-only LLM revision for validated Phase 4 drafts."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .phase4_contract import Phase4InputError, sha256_json
from .phase4_decoration_llm import (
    DecorationPlan,
    FontFamily,
    SUPPORTED_FONT_FAMILIES,
    load_nearest_env,
    validate_decoration_plan,
)
from .phase5_background_media_review import (
    DEFAULT_CLAUDE_VISUAL_MODEL,
    DEFAULT_GEMINI_SEMANTIC_MODEL,
    DEFAULT_OPENAI_REVISION_MODEL,
)


DEFAULT_TYPOGRAPHY_MODEL = DEFAULT_OPENAI_REVISION_MODEL
DEFAULT_TYPOGRAPHY_PROVIDER = "openai"
TYPOGRAPHY_PROVIDER_MODELS = {
    "openai": DEFAULT_OPENAI_REVISION_MODEL,
    "anthropic": DEFAULT_CLAUDE_VISUAL_MODEL,
    "google": DEFAULT_GEMINI_SEMANTIC_MODEL,
}
TYPOGRAPHY_PATCH_PROMPT_VERSION = "phase5_typography_only_v1"
TYPOGRAPHY_MUTABLE_FIELDS = frozenset(
    {
        "font_family",
        "headline_font_family",
        "body_font_family",
        "headline_weight",
        "body_weight",
    }
)


class TypographyOnlyPatch(BaseModel):
    """The complete authority granted to the typography revision model."""

    model_config = ConfigDict(extra="forbid")

    rationale: str = Field(min_length=20, max_length=220)
    headline_font_family: FontFamily
    body_font_family: FontFamily
    headline_weight: int = Field(ge=700, le=900)
    body_weight: int = Field(ge=400, le=600)


SYSTEM_PROMPT = """You are the typography art director for a fact-locked infographic.
Return only the TypographyOnlyPatch schema. You may choose an allowlisted headline family,
body family, and their weights. You have no authority over wording, facts, values, labels,
sources, chart data or encoding, colors, surfaces, illustrations, background, layout,
region order, region size, or canvas.

Choose typography from the user request, fact-safe topic and shape context, page orientation,
and anonymous region-density metrics. Make the result feel authored and editorial while
remaining easy to scan. Prefer a deliberate display/body contrast. Use utility families such
as Arial, Verdana, or Segoe UI only when density and readability justify them; do not default
to them by habit. The requested revision must visibly change at least one font family from
the current pair. Do not repeat a pair listed in forbidden_pairs. Do not choose randomly or
optimize for novelty alone. Weight changes should support hierarchy without becoming
decorative noise."""


def _openai_usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage", None)
    return {
        field: int(getattr(usage, field, 0) or 0) if usage else 0
        for field in ("input_tokens", "output_tokens", "total_tokens")
    }


def _anthropic_usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage", None)
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }


def _google_usage(response: Any) -> dict[str, int]:
    usage = getattr(response, "usage_metadata", None)
    return {
        "input_tokens": int(
            getattr(usage, "prompt_token_count", 0) or 0
        ),
        "output_tokens": int(
            getattr(usage, "candidates_token_count", 0) or 0
        ),
        "total_tokens": int(
            getattr(usage, "total_token_count", 0) or 0
        ),
    }


def _google_json_schema(model: type[BaseModel]) -> dict[str, Any]:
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


def _effective_typography(plan: dict[str, Any]) -> dict[str, Any]:
    typography = plan.get("typography") or {}
    fallback = str(typography.get("font_family") or "")
    return {
        "font_family": fallback,
        "headline_font_family": str(
            typography.get("headline_font_family") or fallback
        ),
        "body_font_family": str(
            typography.get("body_font_family") or fallback
        ),
        "headline_weight": int(typography.get("headline_weight") or 700),
        "body_weight": int(typography.get("body_weight") or 400),
    }


def _validated_base_plan(
    base_decoration_contract: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(base_decoration_contract, dict):
        raise Phase4InputError(
            "Typography revision requires a validated decoration contract."
        )
    plan = base_decoration_contract.get("plan")
    if not isinstance(plan, dict):
        raise Phase4InputError(
            "Typography revision requires a complete source decoration plan."
        )
    recorded_hash = str(base_decoration_contract.get("plan_sha256") or "")
    actual_hash = sha256_json(plan)
    if recorded_hash and recorded_hash != actual_hash:
        raise Phase4InputError(
            "The source decoration plan does not match its recorded hash."
        )
    if (
        (base_decoration_contract.get("validation") or {}).get("status")
        != "pass"
    ):
        raise Phase4InputError(
            "The source decoration contract did not pass Phase 4 validation."
        )
    DecorationPlan.model_validate(plan)
    return deepcopy(plan)


def build_typography_context(
    *,
    request: str,
    step5_payload: dict[str, Any],
    render_manifest: dict[str, Any],
    base_decoration_contract: dict[str, Any],
    prior_accepted_typography: list[dict[str, Any]] | None = None,
    maximum_pair_repetitions: int = 3,
) -> dict[str, Any]:
    """Build a content-free typography brief from the frozen draft."""

    plan = _validated_base_plan(base_decoration_contract)
    current = _effective_typography(plan)
    boxes = (render_manifest.get("layout_audit") or {}).get("boxes") or {}
    audits = {
        str(item.get("binding_id") or ""): item
        for item in render_manifest.get("typography_audit") or []
        if item.get("binding_id")
    }
    regions = []
    for binding in sorted(
        step5_payload.get("content_bindings") or [],
        key=lambda item: item.get("story_order_index", 0),
    ):
        binding_id = str(binding.get("binding_id") or "")
        box = boxes.get(binding_id) or {}
        audit = audits.get(binding_id) or {}
        if not binding_id or not box:
            continue
        width = max(0.0, float(box.get("x2") or 0) - float(box.get("x1") or 0))
        height = max(
            0.0,
            float(box.get("y2") or 0) - float(box.get("y1") or 0),
        )
        regions.append(
            {
                "binding_id": binding_id,
                "block_type": str(binding.get("block_type") or "text"),
                "story_role": str(binding.get("story_role") or ""),
                "normalized_width": round(width, 4),
                "normalized_height": round(height, 4),
                "rendered_line_count": int(audit.get("line_count") or 0),
                "rendered_font_size": float(audit.get("font_size") or 0),
                "overflow": bool(audit.get("overflow")),
            }
        )

    pair_counts: dict[tuple[str, str], int] = {}
    for item in prior_accepted_typography or []:
        pair = (
            str(item.get("headline_font_family") or ""),
            str(item.get("body_font_family") or ""),
        )
        if all(pair):
            pair_counts[pair] = pair_counts.get(pair, 0) + 1
    current_pair = (
        current["headline_font_family"],
        current["body_font_family"],
    )
    forbidden_pairs = [
        {
            "headline_font_family": headline,
            "body_font_family": body,
            "reason": (
                "current_pair"
                if (headline, body) == current_pair
                else "batch_repetition_limit"
            ),
        }
        for headline, body in sorted(
            {
                current_pair,
                *{
                    pair
                    for pair, count in pair_counts.items()
                    if count >= maximum_pair_repetitions
                },
            }
        )
    ]
    canvas = render_manifest.get("canvas") or {}
    width = int(canvas.get("width") or 0)
    height = int(canvas.get("height") or 0)
    fact_safe_brief = base_decoration_contract.get(
        "fact_safe_decoration_brief"
    )
    return {
        "task": "select_typography_only",
        "user_requirement": str(request).strip(),
        "fact_safe_decoration_brief": (
            fact_safe_brief if isinstance(fact_safe_brief, dict) else None
        ),
        "canvas": {
            "width": width,
            "height": height,
            "orientation": (
                "landscape" if width > height else "portrait" if height > width else "square"
            ),
        },
        "anonymous_regions": regions,
        "current_typography": current,
        "available_font_families": list(SUPPORTED_FONT_FAMILIES),
        "prior_accepted_pair_counts": [
            {
                "headline_font_family": pair[0],
                "body_font_family": pair[1],
                "count": count,
            }
            for pair, count in sorted(pair_counts.items())
        ],
        "forbidden_pairs": forbidden_pairs,
        "immutable_policy": {
            "content_payloads_received": False,
            "retrieved_records_received": False,
            "numeric_values_received": False,
            "text_change_authority": False,
            "data_change_authority": False,
            "layout_change_authority": False,
            "color_change_authority": False,
            "background_change_authority": False,
            "focal_media_change_authority": False,
        },
    }


def _patch_pair(patch: TypographyOnlyPatch) -> tuple[str, str]:
    return patch.headline_font_family, patch.body_font_family


def _validate_patch_choice(
    patch: TypographyOnlyPatch,
    context: dict[str, Any],
    *,
    maximum_pair_repetitions: int,
) -> None:
    current = context["current_typography"]
    current_pair = (
        current["headline_font_family"],
        current["body_font_family"],
    )
    proposed_pair = _patch_pair(patch)
    if proposed_pair == current_pair:
        raise Phase4InputError(
            "The typography patch repeated the current font pair."
        )
    pair_counts = {
        (
            str(item.get("headline_font_family") or ""),
            str(item.get("body_font_family") or ""),
        ): int(item.get("count") or 0)
        for item in context.get("prior_accepted_pair_counts") or []
    }
    if pair_counts.get(proposed_pair, 0) >= maximum_pair_repetitions:
        raise Phase4InputError(
            "The typography patch exceeded the batch font-pair repetition limit."
        )


def generate_typography_patch(
    *,
    request: str,
    step5_payload: dict[str, Any],
    render_manifest: dict[str, Any],
    base_decoration_contract: dict[str, Any],
    prior_accepted_typography: list[dict[str, Any]] | None = None,
    model: str | None = None,
    provider: str = DEFAULT_TYPOGRAPHY_PROVIDER,
    maximum_pair_repetitions: int = 3,
    max_attempts: int = 3,
    client: Any | None = None,
) -> dict[str, Any]:
    """Ask OpenAI for a narrow patch that cannot express other mutations."""

    if max_attempts < 1:
        raise Phase4InputError("Typography patch attempts must be at least 1.")
    context = build_typography_context(
        request=request,
        step5_payload=step5_payload,
        render_manifest=render_manifest,
        base_decoration_contract=base_decoration_contract,
        prior_accepted_typography=prior_accepted_typography,
        maximum_pair_repetitions=maximum_pair_repetitions,
    )
    selected_provider = str(provider).strip().lower()
    if selected_provider not in TYPOGRAPHY_PROVIDER_MODELS:
        raise Phase4InputError(
            "Typography provider must be openai, anthropic, or google."
        )
    selected_model = str(
        model or TYPOGRAPHY_PROVIDER_MODELS[selected_provider]
    ).strip()
    if not selected_model:
        raise Phase4InputError("The typography revision model cannot be empty.")

    if client is None:
        env_path = load_nearest_env(Path(__file__).resolve().parent)
        api_key_name = {
            "openai": "OPENAI_API_KEY",
            "anthropic": "CLAUDE_API_KEY",
            "google": "GEMINI_API_KEY",
        }[selected_provider]
        api_key = os.getenv(api_key_name)
        if not api_key:
            location = str(env_path) if env_path else "the project root .env"
            raise Phase4InputError(
                f"{api_key_name} is not available from {location}."
            )
        if selected_provider == "openai":
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise Phase4InputError(
                    "The openai package is required for typography revision."
                ) from exc
            client = OpenAI(api_key=api_key)
        elif selected_provider == "anthropic":
            try:
                from anthropic import Anthropic
            except ImportError as exc:
                raise Phase4InputError(
                    "The anthropic package is required for typography revision."
                ) from exc
            client = Anthropic(api_key=api_key)
        else:
            try:
                from google import genai
            except ImportError as exc:
                raise Phase4InputError(
                    "The google-genai package is required for typography revision."
                ) from exc
            client = genai.Client(api_key=api_key)
    started = perf_counter()
    feedback = None
    rejected_patch = None
    usage_totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    response_ids: list[str] = []
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        parsed: TypographyOnlyPatch | None = None
        prompt_payload: dict[str, Any] = {"typography_context": context}
        if feedback:
            prompt_payload["previous_validation_failure"] = feedback
            prompt_payload["rejected_patch"] = rejected_patch
            prompt_payload["instruction"] = (
                "Return a different valid pair that fixes the stated failure. "
                "Do not change or discuss any field outside the patch schema."
            )
        try:
            prompt_text = json.dumps(prompt_payload, ensure_ascii=False)
            if selected_provider == "openai":
                response = client.responses.parse(
                    model=selected_model,
                    input=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt_text},
                    ],
                    text_format=TypographyOnlyPatch,
                    max_output_tokens=700,
                )
                parsed = response.output_parsed
                response_usage = _openai_usage(response)
                raw_response_id = getattr(response, "id", None)
            elif selected_provider == "anthropic":
                response = client.messages.parse(
                    model=selected_model,
                    max_tokens=700,
                    system=SYSTEM_PROMPT,
                    messages=[
                        {
                            "role": "user",
                            "content": prompt_text,
                        }
                    ],
                    output_format=TypographyOnlyPatch,
                )
                parsed = response.parsed_output
                response_usage = _anthropic_usage(response)
                raw_response_id = getattr(response, "id", None)
            else:
                from google.genai import types

                response = client.models.generate_content(
                    model=selected_model,
                    contents=prompt_text,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        response_json_schema=_google_json_schema(
                            TypographyOnlyPatch
                        ),
                        thinking_config=types.ThinkingConfig(
                            thinking_level="HIGH",
                        ),
                        temperature=0.2,
                        max_output_tokens=700,
                    ),
                )
                parsed = TypographyOnlyPatch.model_validate_json(
                    response.text
                )
                response_usage = _google_usage(response)
                raw_response_id = getattr(response, "response_id", None)
            response_id = str(raw_response_id or "")
            if response_id:
                response_ids.append(response_id)
            for field, value in response_usage.items():
                usage_totals[field] += value
            if parsed is None:
                raise Phase4InputError("The provider returned no parsed typography patch.")
            _validate_patch_choice(
                parsed,
                context,
                maximum_pair_repetitions=maximum_pair_repetitions,
            )
            patch = parsed.model_dump(mode="json")
            return {
                "authority": (
                    f"{selected_provider}_llm_mutable_typography_only"
                ),
                "method": {
                    "openai": "responses_api_structured_output",
                    "anthropic": "messages_api_structured_output",
                    "google": "generate_content_json_schema",
                }[selected_provider],
                "provider": selected_provider,
                "model": selected_model,
                "prompt_version": TYPOGRAPHY_PATCH_PROMPT_VERSION,
                "context": context,
                "context_sha256": sha256_json(context),
                "response_id": response_id or None,
                "response_ids": response_ids,
                "attempt_count": attempt,
                "generation_elapsed_seconds": round(
                    perf_counter() - started,
                    3,
                ),
                "usage": usage_totals,
                "patch": patch,
                "patch_sha256": sha256_json(patch),
                "validation": {
                    "status": "pass",
                    "structured_output_validated": True,
                    "allowlisted_fonts_only": True,
                    "font_family_change_required": True,
                    "batch_pair_limit": maximum_pair_repetitions,
                },
                "retrieved_records_received": False,
                "content_payloads_received": False,
                "numeric_values_received": False,
                "immutable_content_change_authority": False,
                "layout_change_authority": False,
                "color_change_authority": False,
                "surface_change_authority": False,
                "background_change_authority": False,
                "focal_media_change_authority": False,
            }
        except (Phase4InputError, ValidationError) as exc:
            last_error = exc
            feedback = str(exc)
            rejected_patch = (
                parsed.model_dump(mode="json")
                if isinstance(parsed, TypographyOnlyPatch)
                else None
            )
        except Exception as exc:
            raise Phase4InputError(
                f"{selected_provider} typography revision failed: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

    raise Phase4InputError(
        f"{selected_provider} did not produce a valid typography-only patch after "
        f"{max_attempts} attempts: {last_error}"
    )


def apply_typography_patch(
    *,
    base_decoration_contract: dict[str, Any],
    patch_contract: dict[str, Any],
    canvas: dict[str, Any],
) -> dict[str, Any]:
    """Merge only allowlisted typography fields into a validated full plan."""

    base_plan = _validated_base_plan(base_decoration_contract)
    patch = TypographyOnlyPatch.model_validate(
        patch_contract.get("patch") or {}
    )
    if (patch_contract.get("validation") or {}).get("status") != "pass":
        raise Phase4InputError(
            "The typography patch contract did not pass validation."
        )
    if patch_contract.get("patch_sha256") and patch_contract[
        "patch_sha256"
    ] != sha256_json(patch.model_dump(mode="json")):
        raise Phase4InputError(
            "The typography patch does not match its recorded hash."
        )

    patched_plan = deepcopy(base_plan)
    before_typography = deepcopy(patched_plan.get("typography") or {})
    after_typography = deepcopy(before_typography)
    after_typography.update(
        {
            "font_family": patch.body_font_family,
            "headline_font_family": patch.headline_font_family,
            "body_font_family": patch.body_font_family,
            "headline_weight": patch.headline_weight,
            "body_weight": patch.body_weight,
        }
    )
    patched_plan["typography"] = after_typography

    base_without_typography = deepcopy(base_plan)
    patched_without_typography = deepcopy(patched_plan)
    base_without_typography.pop("typography", None)
    patched_without_typography.pop("typography", None)
    if sha256_json(base_without_typography) != sha256_json(
        patched_without_typography
    ):
        raise Phase4InputError(
            "Typography merge attempted to alter a non-typographic plan field."
        )
    changed_typography_keys = sorted(
        key
        for key in set(before_typography) | set(after_typography)
        if before_typography.get(key) != after_typography.get(key)
    )
    if not changed_typography_keys:
        raise Phase4InputError("Typography merge produced no visible change.")
    unauthorized = set(changed_typography_keys) - TYPOGRAPHY_MUTABLE_FIELDS
    if unauthorized:
        raise Phase4InputError(
            "Typography merge changed unauthorized fields: "
            + ", ".join(sorted(unauthorized))
        )
    if not {
        "headline_font_family",
        "body_font_family",
    }.intersection(changed_typography_keys):
        raise Phase4InputError(
            "Typography merge must change at least one font family."
        )

    layout_composition = deepcopy(patched_plan.get("layout_composition"))
    style_only_plan = deepcopy(patched_plan)
    style_only_plan["layout_composition"] = None
    _, style_validation = validate_decoration_plan(
        style_only_plan,
        canvas=canvas,
        creative_layout=False,
    )
    if layout_composition is not None:
        patched_plan["layout_composition"] = layout_composition

    base_plan_sha256 = sha256_json(base_plan)
    patched_plan_sha256 = sha256_json(patched_plan)
    output = deepcopy(base_decoration_contract)
    output["plan"] = patched_plan
    output["plan_sha256"] = patched_plan_sha256
    output["revision_requested"] = True
    output["revision_prompt_version"] = TYPOGRAPHY_PATCH_PROMPT_VERSION
    output["phase5_typography_patch"] = {
        **deepcopy(patch_contract),
        "base_plan_sha256": base_plan_sha256,
        "patched_plan_sha256": patched_plan_sha256,
        "before_typography": before_typography,
        "after_typography": after_typography,
        "changed_plan_paths": [
            f"typography.{key}" for key in changed_typography_keys
        ],
        "non_typography_plan_sha256_before": sha256_json(
            base_without_typography
        ),
        "non_typography_plan_sha256_after": sha256_json(
            patched_without_typography
        ),
        "immutable_content_changed": False,
        "layout_composition_changed": False,
        "palette_changed": False,
        "surface_style_changed": False,
        "chart_style_changed": False,
        "background_changed": False,
        "focal_media_changed": False,
    }
    output["validation"] = {
        **deepcopy(base_decoration_contract.get("validation") or {}),
        **style_validation,
        "status": "pass",
        "typography_only_patch": {
            "status": "pass",
            "base_contract_hash_validated": True,
            "patch_schema_validated": True,
            "non_typography_plan_unchanged": True,
            "layout_composition_inherited_from_validated_base": True,
            "changed_plan_paths": [
                f"typography.{key}" for key in changed_typography_keys
            ],
        },
    }
    return output
