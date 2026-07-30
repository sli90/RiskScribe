"""Generate a fact-neutral OpenAI raster substrate behind Phase 4 content."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from time import perf_counter, sleep
from typing import Any

try:
    from .phase4_decoration_llm import build_data_design_context, load_nearest_env
except ImportError:
    from phase4_decoration_llm import build_data_design_context, load_nearest_env


DEFAULT_BACKGROUND_MODEL = "gpt-image-2"
BACKGROUND_PROMPT_VERSION = "semantic_background_art_v1"


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _png_dimensions(image_bytes: bytes) -> tuple[int, int]:
    if len(image_bytes) < 24 or image_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("OpenAI background response was not a valid PNG.")
    return struct.unpack(">II", image_bytes[16:24])


def _usage_dict(response: Any) -> dict[str, Any] | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        return usage.model_dump(mode="json")
    return {
        key: value
        for key, value in vars(usage).items()
        if not key.startswith("_")
    }


def _is_retryable_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code == 429 or (isinstance(status_code, int) and status_code >= 500):
        return True
    return type(exc).__name__ in {
        "APIConnectionError",
        "APITimeoutError",
        "InternalServerError",
        "RateLimitError",
    }


def _topic(step2_payload: dict[str, Any] | None) -> str:
    step1 = (step2_payload or {}).get("step1_record") or {}
    topic = str(step1.get("topic") or "").strip()
    return re.sub(r"[_-]+", " ", topic).strip() or "public risk planning"


def _clean_prompt_text(value: Any, *, limit: int = 700) -> str:
    """Remove malformed Unicode and numeric literals that can seed image text."""

    ascii_text = "".join(
        character if ord(character) < 128 else " "
        for character in str(value or "")
    )
    without_literals = re.sub(
        r"(?<![A-Za-z])\d[\d.,:/-]*(?![A-Za-z])",
        "specified",
        ascii_text,
    )
    return re.sub(r"\s+", " ", without_literals).strip()[:limit]


def _location(step2_payload: dict[str, Any] | None) -> str | None:
    location = ((step2_payload or {}).get("step1_record") or {}).get(
        "location"
    ) or {}
    if isinstance(location, str):
        return location.strip() or None
    raw = str(location.get("raw") or "").strip()
    if raw:
        return raw
    parts = [
        str(location.get("name") or "").strip(),
        str(location.get("state") or location.get("state_abbr") or "").strip(),
    ]
    label = ", ".join(part for part in parts if part)
    return label or None


def protected_regions(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
) -> list[dict[str, Any]]:
    """Expose only role and geometry for regions that background art must avoid."""

    boxes = layout.get("boxes") or {}
    regions = []
    for binding in step5_payload.get("content_bindings") or []:
        binding_id = str(binding.get("binding_id") or "")
        box = boxes.get(binding_id)
        if not box:
            continue
        regions.append(
            {
                "binding_id": binding_id,
                "block_type": str(binding.get("block_type") or "content"),
                "story_role": str(binding.get("story_role") or "supporting"),
                "box": {
                    key: round(float(box[key]), 4)
                    for key in ("x1", "y1", "x2", "y2")
                },
            }
        )
    return regions


def choose_background_size(canvas: dict[str, Any]) -> str:
    ratio = float(canvas.get("aspect_ratio") or 1.0)
    if ratio >= 1.2:
        return "1536x1024"
    if ratio <= 0.83:
        return "1024x1536"
    return "1024x1024"


def _region_phrase(region: dict[str, Any]) -> str:
    box = region["box"]
    center_x = (box["x1"] + box["x2"]) / 2
    center_y = (box["y1"] + box["y2"]) / 2
    horizontal = "left" if center_x < 0.38 else "right" if center_x > 0.62 else "center"
    vertical = "upper" if center_y < 0.36 else "lower" if center_y > 0.68 else "middle"
    width = box["x2"] - box["x1"]
    height = box["y2"] - box["y1"]
    proportion = "wide" if width > height * 1.7 else "tall" if height > width * 1.7 else "balanced"
    return f"{region['block_type']} in the {vertical}-{horizontal} ({proportion} region)"


def _shape_phrase(step2_payload: dict[str, Any] | None) -> str:
    shape = build_data_design_context(step2_payload or {})
    signature = shape.get("ten_field_signature") or {}
    structures = []
    for field, label in (
        ("temporal", "temporal progression"),
        ("part_to_whole", "part-to-whole composition"),
        ("reference_cmp", "reference comparison"),
        ("two_quantitative", "quantitative relationship"),
        ("flow", "flow or transfer"),
        ("hierarchical", "nested hierarchy"),
        ("spatial", "spatial distribution"),
        ("single_value", "single-value emphasis"),
    ):
        if signature.get(field) is True:
            structures.append(label)
    series = signature.get("n_series")
    if isinstance(series, (int, float)):
        structures.append("multiple series" if series > 1 else "single series")
    categories = signature.get("n_categories")
    if categories:
        structures.append(f"{_clean_prompt_text(categories, limit=40)} category density")
    category = shape.get("elected_chart_category") or {}
    category_label = _clean_prompt_text(category.get("label"), limit=80)
    if category_label:
        structures.append(f"{category_label.lower()} chart family")
    density = _clean_prompt_text(shape.get("record_density_band"), limit=40)
    if density:
        structures.append(f"{density} visual density")
    return ", ".join(structures) or "general evidence summary"


def build_background_prompt(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    decoration_contract: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    *,
    repair_instruction: str | None = None,
) -> str:
    """Build a semantic art brief without retrieved rows or bound content payloads."""

    plan = decoration_contract.get("plan") or {}
    palette = plan.get("palette") or {}
    panels = plan.get("panels") or {}
    background = plan.get("background") or {}
    thematic = plan.get("thematic_background") or {}
    regions = protected_regions(step5_payload, layout)
    request = _clean_prompt_text((step2_payload or {}).get("raw_request"))
    topic = _clean_prompt_text(_topic(step2_payload), limit=160)
    location = _clean_prompt_text(_location(step2_payload), limit=180)
    palette_values = [
        str(palette.get(name) or "")
        for name in (
            "paper",
            "surface",
            "primary",
            "secondary",
            "highlight",
            "line",
        )
        if palette.get(name)
    ]
    protected_summary = "; ".join(_region_phrase(region) for region in regions)
    shape_phrase = _shape_phrase(step2_payload)
    repair = f" {repair_instruction.strip()}" if repair_instruction else ""
    return (
        "Create a complete, polished, full-page decorative background substrate for a "
        "professional public-risk infographic. It must look authored and layered rather "
        "than like a sparse collection of generic SVG curves. The foreground content, "
        "typography, panels, maps, and charts will be added later by deterministic code. "
        f"User request: {request or topic}. Topic: {topic}. "
        f"Location context: {location or 'not location-specific'}. "
        f"Non-factual data organization: {shape_phrase}. "
        f"Art direction: {_clean_prompt_text(plan.get('design_name') or 'editorial evidence design')}. "
        f"Design rationale: {_clean_prompt_text(plan.get('rationale') or 'clear domain-specific atmosphere')}. "
        f"Motif concept: {_clean_prompt_text(thematic.get('concept') or 'derive a specific visual metaphor from the request')}. "
        f"Visual language: {(plan.get('composition') or {}).get('visual_language') or 'editorial'}; "
        f"atmosphere: {background.get('atmosphere') or 'layered'}; "
        f"material: {panels.get('material') or 'paper'}. "
        f"Palette direction: {', '.join(palette_values) or 'restrained multi-family editorial colors'}. "
        f"Canvas orientation: {_clean_prompt_text(canvas.get('orientation') or 'balanced')}. "
        "Build at least three coordinated visual layers: a tactile but quiet material ground, "
        "one principal domain-specific illustration family at selected outer edges or corners, "
        "and secondary low-contrast linework, wash, or texture that echoes that family. Use "
        "asymmetry, scale variation, and connected forms so the page feels composed. Do not "
        "default to botanical, water, contour, route, or hazard motifs unless the request "
        "semantics genuinely support them. Keep the result light enough for dark foreground "
        "type and avoid a dark, photographic, or cinematic background. "
        "The following protected foreground regions will contain content. Keep their interiors "
        "quiet, pale, low-detail, and high-contrast; concentrate recognizable artwork in the "
        f"remaining edge space. Do not draw boxes around them: {protected_summary}. "
        "Do not add panels, cards, frames, UI, headings, captions, icons with labels, logos, "
        "seals, or watermarks. Do not include any words, letters, numbers, pseudo-text, maps, "
        "geographic boundaries, charts, axes, legends, gauges, scales, diagrams, data marks, "
        "quantities, thresholds, rankings, or claims. Do not depict a verified current event "
        "or invent damage. This image is mutable atmosphere only and must not communicate data."
        + repair
    )


def scan_background_text(image_bytes: bytes) -> dict[str, Any]:
    """Reject credible OCR text while filtering decorative-stroke false positives."""

    width, height = _png_dimensions(image_bytes)
    if width < 256 or height < 256:
        return {
            "status": "skipped_too_small",
            "passed": True,
            "detected_tokens": [],
            "method": "tesseract_dual_psm_consensus_v3",
        }
    executable = shutil.which("tesseract")
    if not executable:
        return {
            "status": "unavailable",
            "passed": None,
            "detected_tokens": [],
            "method": "tesseract_dual_psm_consensus_v3",
        }
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            handle.write(image_bytes)
            temp_path = Path(handle.name)
        observations: dict[str, dict[str, Any]] = {}
        errors = []
        for psm in (11, 6):
            completed = subprocess.run(
                [executable, str(temp_path), "stdout", "--psm", str(psm), "tsv"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                check=False,
            )
            if completed.returncode != 0:
                errors.append(completed.stderr.strip()[:200])
                continue
            for row in csv.DictReader(io.StringIO(completed.stdout), delimiter="\t"):
                token = str(row.get("text") or "").strip()
                try:
                    confidence = float(row.get("conf") or -1)
                except (TypeError, ValueError):
                    confidence = -1
                normalized = "".join(
                    character.lower()
                    for character in token
                    if character.isalnum()
                )
                if confidence < 70 or not normalized:
                    continue
                observation = observations.setdefault(
                    normalized,
                    {
                        "text": token[:80],
                        "max_confidence": confidence,
                        "psm_modes": set(),
                    },
                )
                observation["max_confidence"] = max(
                    float(observation["max_confidence"]),
                    confidence,
                )
                observation["psm_modes"].add(psm)
        if not observations and len(errors) == 2:
            return {
                "status": "error",
                "passed": None,
                "detected_tokens": [],
                "method": "tesseract_dual_psm_consensus_v3",
                "error": "; ".join(errors)[:300],
            }
        detected = []
        for normalized, observation in observations.items():
            confidence = float(observation["max_confidence"])
            mode_count = len(observation["psm_modes"])
            contains_digit = any(character.isdigit() for character in normalized) and (
                len(normalized) >= 2 or confidence >= 90 or mode_count >= 2
            )
            long_word = len(normalized) >= 5 and confidence >= 78
            very_confident_word = len(normalized) >= 3 and confidence >= 88
            consensus_word = len(normalized) >= 3 and mode_count >= 2
            exceptional_short_token = len(normalized) == 2 and confidence >= 97
            if (
                contains_digit
                or long_word
                or very_confident_word
                or consensus_word
                or exceptional_short_token
            ):
                detected.append(
                    {
                        "text": observation["text"],
                        "confidence": round(confidence, 2),
                        "psm_modes": sorted(observation["psm_modes"]),
                    }
                )
        return {
            "status": "fail" if detected else "pass",
            "passed": not detected,
            "detected_tokens": detected[:20],
            "method": "tesseract_dual_psm_consensus_v3",
            "candidate_token_count": len(observations),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "status": "error",
            "passed": None,
            "detected_tokens": [],
            "method": "tesseract_dual_psm_consensus_v3",
            "error": str(exc)[:300],
        }
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _base_contract(
    model: str,
    regions: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "authority": "openai_image_model_mutable_background",
        "method": "images.generate",
        "model": model,
        "prompt_version": BACKGROUND_PROMPT_VERSION,
        "scope": "full_canvas_atmosphere_behind_content",
        "retrieved_records_received": False,
        "content_payloads_received": False,
        "immutable_values_received": False,
        "raw_user_request_received": True,
        "chart_or_map_replacement_authority": False,
        "immutable_content_change_authority": False,
        "protected_regions": regions,
        "protected_region_count": len(regions),
        "protection_method": "renderer_owned_blurred_exclusion_mask_v1",
        "render_layer": "behind_all_content_and_visualizations",
        "fallback": "use_validated_text_model_svg_substrate",
    }


def generate_background_art(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    model: str = DEFAULT_BACKGROUND_MODEL,
    client: Any | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Generate one optional page substrate; any failure preserves SVG decoration."""

    selected_model = str(model or DEFAULT_BACKGROUND_MODEL).strip()
    regions = protected_regions(step5_payload, layout)
    contract = _base_contract(selected_model, regions)
    size = choose_background_size(canvas)
    prompt = build_background_prompt(
        step5_payload,
        step2_payload,
        decoration_contract,
        layout,
        canvas,
    )
    contract.update(
        {
            "status": "pending",
            "prompt": prompt,
            "prompt_sha256": _sha256_text(prompt),
            "requested_size": size,
            "quality": "medium",
            "output_format": "png",
            "fit_mode": "full_canvas_xMidYMid_slice_with_protected_region_mask",
        }
    )

    if client is None:
        load_nearest_env(Path(__file__).resolve().parent)
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            contract.update(
                {"status": "failed_fallback", "reason": "openai_api_key_unavailable"}
            )
            return {"contract": contract, "image_bytes": None}
        try:
            from openai import OpenAI
        except ImportError as exc:
            contract.update(
                {
                    "status": "failed_fallback",
                    "reason": "openai_sdk_unavailable",
                    "error_type": type(exc).__name__,
                }
            )
            return {"contract": contract, "image_bytes": None}
        client = OpenAI(api_key=api_key, max_retries=2, timeout=180.0)

    started = perf_counter()
    last_error: Exception | None = None
    last_scan: dict[str, Any] | None = None
    attempts_made = 0
    for attempt in range(1, max(1, max_attempts) + 1):
        attempts_made = attempt
        attempt_prompt = prompt
        if attempt > 1 and last_scan and last_scan.get("status") == "fail":
            attempt_prompt = build_background_prompt(
                step5_payload,
                step2_payload,
                decoration_contract,
                layout,
                canvas,
                repair_instruction=(
                    "A previous draft contained OCR-detectable text. Remove every glyph, "
                    "letter-like mark, numeral, sign, label, and pseudo-writing."
                ),
            )
        try:
            response = client.images.generate(
                model=selected_model,
                prompt=attempt_prompt,
                size=size,
                quality="medium",
                output_format="png",
                background="opaque",
                moderation="auto",
                n=1,
            )
            images = getattr(response, "data", None) or []
            encoded = getattr(images[0], "b64_json", None) if images else None
            if not encoded:
                raise ValueError("OpenAI returned no base64 background payload.")
            image_bytes = base64.b64decode(encoded, validate=True)
            width, height = _png_dimensions(image_bytes)
            last_scan = scan_background_text(image_bytes)
            if last_scan.get("passed") is not True:
                last_error = ValueError(
                    "Generated background did not pass the required OCR safety scan."
                )
                if (
                    last_scan.get("status") == "fail"
                    and attempt < max(1, max_attempts)
                ):
                    continue
                break
            revised_prompt = getattr(images[0], "revised_prompt", None)
            contract.update(
                {
                    "status": "generated",
                    "attempt_count": attempt,
                    "generation_elapsed_seconds": round(
                        perf_counter() - started,
                        3,
                    ),
                    "request_id": getattr(response, "_request_id", None),
                    "created": getattr(response, "created", None),
                    "actual_size": {"width": width, "height": height},
                    "mime_type": "image/png",
                    "image_sha256": _sha256_bytes(image_bytes),
                    "image_byte_count": len(image_bytes),
                    "usage": _usage_dict(response),
                    "text_safety_scan": last_scan,
                    "revised_prompt_sha256": (
                        _sha256_text(str(revised_prompt)) if revised_prompt else None
                    ),
                }
            )
            return {"contract": contract, "image_bytes": image_bytes}
        except Exception as exc:
            last_error = exc
            if attempt < max(1, max_attempts) and _is_retryable_error(exc):
                sleep(float(attempt))
                continue
            break

    contract.update(
        {
            "status": "failed_fallback",
            "reason": (
                "background_text_detected"
                if last_scan and last_scan.get("passed") is False
                and last_scan.get("status") == "fail"
                else "background_text_scan_unavailable"
                if last_scan and last_scan.get("passed") is not True
                else "openai_background_generation_failed"
            ),
            "attempt_count": attempts_made,
            "generation_elapsed_seconds": round(perf_counter() - started, 3),
            "text_safety_scan": last_scan,
            "error_type": type(last_error).__name__ if last_error else "UnknownError",
            "error": (
                str(last_error)[:500]
                if last_error
                else "Unknown background generation error."
            ),
        }
    )
    return {"contract": contract, "image_bytes": None}
