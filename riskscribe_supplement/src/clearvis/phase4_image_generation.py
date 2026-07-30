"""Generate mutable raster artwork for unused LayoutBank image regions."""

from __future__ import annotations

import base64
import csv
import hashlib
import os
import re
import struct
from functools import lru_cache
from pathlib import Path
from time import perf_counter, sleep
from typing import Any

try:
    from .phase4_canvas import LAYOUTBANK_DATA_DIR
    from .phase4_decoration_llm import load_nearest_env
except ImportError:
    from phase4_canvas import LAYOUTBANK_DATA_DIR
    from phase4_decoration_llm import load_nearest_env


DEFAULT_IMAGE_MODEL = "gpt-image-2"
DEFAULT_LAYOUT_REGION_CATALOG = (
    LAYOUTBANK_DATA_DIR / "mineru_layout_block_positions_410.csv"
)
IMAGE_PROMPT_VERSION = "layoutbank_mutable_image_slot_v3_required_media"
MIN_IMAGE_SLOT_AREA = 0.08


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _normalized_index(value: Any) -> str:
    try:
        return str(int(float(value)))
    except (TypeError, ValueError):
        return str(value or "").strip()


def _region_key(
    document_id: str,
    page_index: Any,
    block_index: Any,
    layout_type: Any,
) -> tuple[str, str, str, str]:
    return (
        document_id,
        _normalized_index(page_index),
        _normalized_index(block_index),
        str(layout_type or "").strip().lower(),
    )


@lru_cache(maxsize=8)
def _load_region_rows(catalog_path: str) -> tuple[dict[str, str], ...]:
    path = Path(catalog_path)
    if not path.exists():
        raise FileNotFoundError(f"LayoutBank region catalog not found: {path}")
    with path.open("r", encoding="utf-8", newline="") as handle:
        return tuple(csv.DictReader(handle))


def discover_mutable_image_slot(
    step5_payload: dict[str, Any],
    canvas: dict[str, Any],
    *,
    catalog_path: Path = DEFAULT_LAYOUT_REGION_CATALOG,
    minimum_area: float = MIN_IMAGE_SLOT_AREA,
) -> dict[str, Any] | None:
    """Return the largest unbound, non-footer image region on the selected page."""

    document_id = str(canvas.get("document_id") or "")
    page_index = int(canvas.get("page_index") or 0)
    used_keys: set[tuple[str, str, str, str]] = set()
    for binding in step5_payload.get("content_bindings") or []:
        region = binding.get("region") or {}
        used_keys.add(
            _region_key(
                str(region.get("document_id") or document_id),
                region.get("page_index", page_index),
                region.get("block_index"),
                region.get("layout_type"),
            )
        )

    candidates: list[dict[str, Any]] = []
    for row in _load_region_rows(str(catalog_path.resolve())):
        if str(row.get("document_id") or "") != document_id:
            continue
        if int(row.get("page_index") or 0) != page_index:
            continue
        layout_type = str(row.get("type") or "").strip().lower()
        if layout_type != "image":
            continue
        key = _region_key(
            document_id,
            row.get("page_index"),
            row.get("block_index"),
            layout_type,
        )
        if key in used_keys:
            continue
        bbox = {
            "x1": float(row["x1_norm"]),
            "y1": float(row["y1_norm"]),
            "x2": float(row["x2_norm"]),
            "y2": float(row["y2_norm"]),
        }
        area = float(row.get("area_fraction") or 0.0)
        if area < minimum_area:
            continue
        width = max(0.0, bbox["x2"] - bbox["x1"])
        height = max(0.0, bbox["y2"] - bbox["y1"])
        if width <= 0 or height <= 0:
            continue
        candidates.append(
            {
                "document_id": document_id,
                "page_index": page_index,
                "block_index": int(float(row.get("block_index") or 0)),
                "layout_type": layout_type,
                "bbox_norm": {
                    **bbox,
                    "width": width,
                    "height": height,
                    "aspect_ratio": width / height,
                },
                "area_fraction": area,
                "selection_method": "largest_unbound_layoutbank_image_region_v2",
                "catalog": Path(catalog_path).name,
            }
        )
    if not candidates:
        return None
    return max(candidates, key=lambda item: item["area_fraction"])


def _location_label(step2_payload: dict[str, Any] | None) -> str | None:
    step1 = (step2_payload or {}).get("step1_record") or {}
    location = step1.get("location") or {}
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


def _topic_label(step2_payload: dict[str, Any] | None) -> str:
    payload = step2_payload or {}
    step1 = payload.get("step1_record") or {}
    topic = str(step1.get("topic") or "").strip()
    if not topic:
        retrieval_payload = ((payload.get("retrieval") or {}).get("payload") or {})
        hazards = ((retrieval_payload.get("entities") or {}).get("hazards") or [])
        topic = str(hazards[0]).strip() if hazards else "public risk preparedness"
    return re.sub(r"[_-]+", " ", topic).strip()


def build_image_prompt(
    step2_payload: dict[str, Any] | None,
    decoration_contract: dict[str, Any],
    slot: dict[str, Any],
) -> str:
    """Build a design-only prompt that excludes retrieved rows and content payloads."""

    plan = decoration_contract.get("plan") or {}
    palette = plan.get("palette") or {}
    location = _location_label(step2_payload)
    topic = _topic_label(step2_payload)
    subject = f"{topic} in {location}" if location else topic
    palette_values = [
        str(palette.get(name) or "")
        for name in ("paper", "primary", "secondary", "highlight", "line")
        if palette.get(name)
    ]
    palette_direction = ", ".join(palette_values) or "a restrained multi-family palette"
    aspect_ratio = _slot_render_aspect_ratio(slot)
    orientation = "wide landscape" if aspect_ratio > 1.2 else "portrait" if aspect_ratio < 0.83 else "square"
    design_name = str(plan.get("design_name") or "editorial public-risk design")
    rationale = str(plan.get("rationale") or "clear, restrained, factual-neutral art direction")
    thematic = str(((plan.get("thematic_background") or {}).get("concept")) or "")
    return (
        "Create one polished, factual-neutral editorial illustration for the mutable image "
        "field of a public-risk infographic. "
        f"Subject context: {subject}. Visual direction: {design_name}. {rationale} "
        f"Related motif direction: {thematic or 'use a topic-specific environmental motif'}. "
        f"Use this palette direction: {palette_direction}. Compose for a {orientation} image "
        f"panel with target aspect ratio {aspect_ratio:.3f}; make it full bleed and crop-safe. "
        "This is a standalone visual panel with no text over it. Fill the frame with visible, "
        "topic-relevant subject matter and environmental detail. Do not leave a large blank, "
        "white, foggy, or low-detail center intended as negative space for typography. "
        "Use a clearly stylized editorial illustration, not a documentary photograph or a "
        "depiction of verified current conditions. Use balanced, neutral environmental conditions; "
        "do not imply an active storm, flood, disaster, damage, or emergency response. Do not "
        "include gauges, measuring boards, rulers, instrument faces, scales, tick marks, sensor "
        "readouts, or measurement devices. Do not include any words, letters, numbers, captions, "
        "labels, logos, seals, "
        "watermarks, maps, geographic boundaries, charts, diagrams, "
        "data encodings, quantities, rankings, thresholds, or claims about current conditions. "
        "Do not invent factual events or show specific damage. The image is atmospheric mutable "
        "decoration only and must not communicate data."
    )


def choose_generation_size(slot: dict[str, Any]) -> str:
    """Choose the closest supported GPT Image canvas; SVG clipping performs final fitting."""

    ratio = _slot_render_aspect_ratio(slot)
    if ratio >= 1.2:
        return "1536x1024"
    if ratio <= 0.83:
        return "1024x1536"
    return "1024x1024"


def _slot_render_aspect_ratio(slot: dict[str, Any]) -> float:
    explicit = slot.get("render_pixel_aspect_ratio")
    if explicit:
        return float(explicit)
    render_bbox = slot.get("render_bbox_norm") or slot.get("bbox_norm") or {}
    return float(render_bbox.get("aspect_ratio") or 1.0)


def _png_dimensions(image_bytes: bytes) -> tuple[int, int]:
    if len(image_bytes) < 24 or image_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("OpenAI image response was not a valid PNG.")
    return struct.unpack(">II", image_bytes[16:24])


def _usage_dict(response: Any) -> dict[str, Any] | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        return usage.model_dump(mode="json")
    return {key: value for key, value in vars(usage).items() if not key.startswith("_")}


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


def _base_contract(model: str, slot: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "authority": "openai_image_model_mutable_decoration",
        "method": "images.generate",
        "model": model,
        "prompt_version": IMAGE_PROMPT_VERSION,
        "slot": slot,
        "retrieved_records_received": False,
        "content_payloads_received": False,
        "chart_or_map_replacement_authority": False,
        "immutable_content_change_authority": False,
        "fallback": "render_without_generated_raster",
    }


def generate_mutable_slot_image(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    model: str = DEFAULT_IMAGE_MODEL,
    catalog_path: Path = DEFAULT_LAYOUT_REGION_CATALOG,
    slot: dict[str, Any] | None = None,
    discover_if_missing: bool = True,
    client: Any | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Generate one raster for an eligible slot; failures preserve the old renderer path."""

    selected_model = str(model or DEFAULT_IMAGE_MODEL).strip()
    try:
        selected_slot = slot
        if selected_slot is None and discover_if_missing:
            selected_slot = discover_mutable_image_slot(
                step5_payload,
                canvas,
                catalog_path=catalog_path,
            )
    except Exception as exc:
        contract = _base_contract(selected_model, None)
        contract.update(
            {
                "status": "failed_fallback",
                "reason": "layout_region_catalog_unavailable",
                "error_type": type(exc).__name__,
                "error": str(exc)[:500],
            }
        )
        return {"contract": contract, "image_bytes": None}

    if selected_slot is None:
        contract = _base_contract(selected_model, None)
        contract.update(
            {
                "status": "not_required",
                "reason": "no_large_unbound_layoutbank_image_region",
                "minimum_area_fraction": MIN_IMAGE_SLOT_AREA,
            }
        )
        return {"contract": contract, "image_bytes": None}

    prompt = build_image_prompt(step2_payload, decoration_contract, selected_slot)
    size = choose_generation_size(selected_slot)
    contract = _base_contract(selected_model, selected_slot)
    contract.update(
        {
            "status": "pending",
            "prompt": prompt,
            "prompt_sha256": _sha256_text(prompt),
            "requested_size": size,
            "quality": "medium",
            "output_format": "png",
            "fit_mode": "clip_to_layoutbank_region_with_xMidYMid_slice",
        }
    )

    if client is None:
        load_nearest_env(Path(__file__).resolve().parent)
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            contract.update(
                {
                    "status": "failed_fallback",
                    "reason": "openai_api_key_unavailable",
                }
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
    attempts_made = 0
    for attempt in range(1, max(1, max_attempts) + 1):
        attempts_made = attempt
        try:
            response = client.images.generate(
                model=selected_model,
                prompt=prompt,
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
                raise ValueError("OpenAI returned no base64 image payload.")
            image_bytes = base64.b64decode(encoded, validate=True)
            width, height = _png_dimensions(image_bytes)
            revised_prompt = getattr(images[0], "revised_prompt", None)
            contract.update(
                {
                    "status": "generated",
                    "attempt_count": attempt,
                    "generation_elapsed_seconds": round(perf_counter() - started, 3),
                    "request_id": getattr(response, "_request_id", None),
                    "created": getattr(response, "created", None),
                    "actual_size": {"width": width, "height": height},
                    "mime_type": "image/png",
                    "image_sha256": _sha256_bytes(image_bytes),
                    "image_byte_count": len(image_bytes),
                    "usage": _usage_dict(response),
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
            "reason": "openai_image_generation_failed",
            "attempt_count": attempts_made,
            "generation_elapsed_seconds": round(perf_counter() - started, 3),
            "error_type": type(last_error).__name__ if last_error else "UnknownError",
            "error": str(last_error)[:500] if last_error else "Unknown image generation error.",
        }
    )
    return {"contract": contract, "image_bytes": None}
