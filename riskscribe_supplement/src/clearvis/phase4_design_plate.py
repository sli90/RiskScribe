"""Generate a guided, fact-neutral mutable design plate for Phase 4."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
from pathlib import Path
from time import perf_counter, sleep
from typing import Any

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter

try:
    from .phase4_background_generation import (
        protected_regions,
        scan_background_text,
    )
    from .phase4_decoration_llm import build_data_design_context, load_nearest_env
except ImportError:
    from phase4_background_generation import (
        protected_regions,
        scan_background_text,
    )
    from phase4_decoration_llm import build_data_design_context, load_nearest_env


DEFAULT_DESIGN_PLATE_MODEL = "gpt-image-2"
DESIGN_PLATE_PROMPT_VERSION = (
    "guided_mutable_design_plate_v5_renderer_fit_surfaces_tonal_modes"
)
DEFAULT_DESIGN_PLATE_PROFILE = "renderer_fit_surfaces"
INTEGRATED_EDITORIAL_DESIGN_PLATE_PROFILE = "integrated_editorial"
INTEGRATED_EDITORIAL_PROMPT_VERSION = (
    "guided_mutable_design_plate_integrated_editorial_v7_tonal_modes"
)
BACKGROUND_ONLY_DESIGN_PLATE_PROFILE = "illustrated_background_only"
BACKGROUND_ONLY_PROMPT_VERSION = (
    "guided_mutable_illustrated_background_only_v4_tonal_modes"
)
BACKGROUND_FOCAL_PATCH_PROMPT_VERSION = (
    "phase5_background_focal_patch_v1_local_masked_composite"
)
DESIGN_PLATE_PROFILES = {
    DEFAULT_DESIGN_PLATE_PROFILE,
    INTEGRATED_EDITORIAL_DESIGN_PLATE_PROFILE,
    BACKGROUND_ONLY_DESIGN_PLATE_PROFILE,
}

# These colors exist only in the anonymous construction guide. They are not
# renderer style presets and are explicitly removed by the image edit prompt.
GUIDE_ROLE_COLORS = {
    "headline": "#F6E5A7",
    "kpi": "#BFE3C3",
    "chart": "#BFDDF2",
    "map": "#BFDDF2",
    "secondary_chart": "#C9D8F3",
    "mini_chart": "#C9D8F3",
    "checklist": "#F2C5C0",
    "action_text": "#F2C5C0",
    "annotation": "#DDD1EE",
    "threshold_scale": "#DDD1EE",
    "image": "#B8E3DE",
    "footer": "#D9DDE1",
    "default": "#E8E2D7",
}


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _clean_prompt_text(value: Any, *, limit: int = 700) -> str:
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


def design_plate_prompt_version(profile: str) -> str:
    if profile == BACKGROUND_ONLY_DESIGN_PLATE_PROFILE:
        return BACKGROUND_ONLY_PROMPT_VERSION
    if profile == INTEGRATED_EDITORIAL_DESIGN_PLATE_PROFILE:
        return INTEGRATED_EDITORIAL_PROMPT_VERSION
    if profile == DEFAULT_DESIGN_PLATE_PROFILE:
        return DESIGN_PLATE_PROMPT_VERSION
    raise ValueError(
        "Design-plate profile must be one of: "
        + ", ".join(sorted(DESIGN_PLATE_PROFILES))
    )


def _topic(step2_payload: dict[str, Any] | None) -> str:
    step1 = (step2_payload or {}).get("step1_record") or {}
    topic = str(step1.get("topic") or "").strip()
    return re.sub(r"[_-]+", " ", topic).strip() or "public risk planning"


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
    category = shape.get("elected_chart_category") or {}
    category_label = _clean_prompt_text(category.get("label"), limit=80)
    if category_label:
        structures.append(f"{category_label.lower()} visual family")
    density = _clean_prompt_text(shape.get("record_density_band"), limit=40)
    if density:
        structures.append(f"{density} visual density")
    return ", ".join(structures) or "general evidence summary"


def _size_dimensions(size: str) -> tuple[int, int]:
    width, height = size.lower().split("x", 1)
    return int(width), int(height)


def choose_design_plate_size(canvas: dict[str, Any]) -> str:
    """Choose the closest valid GPT Image 2 size to the native layout canvas."""

    native_width = max(1, int(canvas.get("width") or 1))
    native_height = max(1, int(canvas.get("height") or 1))
    native_pixels = native_width * native_height
    minimum_pixels = 655_360
    maximum_pixels = 8_294_400
    target_pixels = min(max(native_pixels, minimum_pixels), maximum_pixels)
    scale = (target_pixels / native_pixels) ** 0.5
    if max(native_width, native_height) * scale > 3840:
        scale = 3840 / max(native_width, native_height)
    target_width = native_width * scale
    target_height = native_height * scale
    target_ratio = native_width / native_height
    center_width = max(16, round(target_width / 16) * 16)
    center_height = max(16, round(target_height / 16) * 16)
    candidates: list[tuple[float, int, int]] = []
    for width_step in range(-8, 9):
        width = center_width + width_step * 16
        if width < 16 or width > 3840:
            continue
        for height_step in range(-8, 9):
            height = center_height + height_step * 16
            if height < 16 or height > 3840:
                continue
            pixels = width * height
            ratio = max(width / height, height / width)
            if not minimum_pixels <= pixels <= maximum_pixels or ratio > 3:
                continue
            ratio_error = abs((width / height) / target_ratio - 1)
            size_error = abs(pixels / target_pixels - 1)
            candidates.append((ratio_error * 10 + size_error, width, height))
    if not candidates:
        return "1536x1024" if target_ratio >= 1 else "1024x1536"
    _, width, height = min(candidates)
    return f"{width}x{height}"


def guide_content_frame(
    canvas: dict[str, Any],
    size: str | None = None,
) -> dict[str, int]:
    """Return the exact source crop used by SVG xMidYMid slice rendering."""

    selected_size = size or choose_design_plate_size(canvas)
    image_width, image_height = _size_dimensions(selected_size)
    target_ratio = float(canvas.get("aspect_ratio") or 1.0)
    image_ratio = image_width / image_height
    if target_ratio > image_ratio:
        content_width = image_width
        content_height = max(1, round(image_width / target_ratio))
        x = 0
        y = round((image_height - content_height) / 2)
    else:
        content_height = image_height
        content_width = max(1, round(image_height * target_ratio))
        x = round((image_width - content_width) / 2)
        y = 0
    return {
        "x": x,
        "y": y,
        "width": content_width,
        "height": content_height,
        "source_width": image_width,
        "source_height": image_height,
    }


def _binding_regions(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
) -> list[dict[str, Any]]:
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
                "block_type": str(binding.get("block_type") or "default"),
                "story_role": str(binding.get("story_role") or "supporting"),
                "box": {
                    key: float(box[key]) for key in ("x1", "y1", "x2", "y2")
                },
            }
        )
    return regions


def _occupied_media_regions(
    occupied_media_slots: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Normalize fact-free media-slot geometry for guide and prompt conditioning."""

    regions = []
    for index, slot in enumerate(occupied_media_slots or []):
        box = (
            slot.get("box")
            or slot.get("render_bbox_norm")
            or slot.get("bbox_norm")
            or {}
        )
        if not all(key in box for key in ("x1", "y1", "x2", "y2")):
            raise ValueError("Occupied media slot is missing normalized geometry.")
        normalized_box = {
            key: float(box[key]) for key in ("x1", "y1", "x2", "y2")
        }
        if (
            normalized_box["x2"] <= normalized_box["x1"]
            or normalized_box["y2"] <= normalized_box["y1"]
        ):
            raise ValueError("Occupied media slot has non-positive dimensions.")
        regions.append(
            {
                "binding_id": str(
                    slot.get("binding_id")
                    or (
                        "__mutable_image_slot__"
                        if index == 0
                        else f"__mutable_image_slot_{index + 1}__"
                    )
                ),
                "block_type": str(slot.get("block_type") or "image"),
                "story_role": str(
                    slot.get("story_role") or "mutable_focal_image"
                ),
                "box": normalized_box,
            }
        )
    return regions


def _background_focal_patch_regions(
    background_focal_patches: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Normalize Phase 5-authorized, fact-free background opportunity geometry."""

    regions: list[dict[str, Any]] = []
    for index, repair in enumerate(background_focal_patches or []):
        raw_box = repair.get("box") or repair.get("bbox")
        try:
            if isinstance(raw_box, dict):
                normalized_box = {
                    key: float(raw_box[key])
                    for key in ("x1", "y1", "x2", "y2")
                }
            else:
                normalized_box = {
                    "x1": float(raw_box[0]),
                    "y1": float(raw_box[1]),
                    "x2": float(raw_box[2]),
                    "y2": float(raw_box[3]),
                }
        except (IndexError, KeyError, TypeError, ValueError):
            raise ValueError(
                "Background focal repair is missing normalized geometry."
            ) from None
        if (
            any(value < 0.0 or value > 1.0 for value in normalized_box.values())
            or normalized_box["x2"] <= normalized_box["x1"]
            or normalized_box["y2"] <= normalized_box["y1"]
        ):
            raise ValueError("Background focal repair has invalid normalized geometry.")
        regions.append(
            {
                "finding_id": str(
                    repair.get("finding_id")
                    or f"background_focal_repair_{index + 1}"
                ),
                "block_type": "background_focal_target",
                "story_role": "mutable_background_focal_opportunity",
                "box": normalized_box,
            }
        )
    if len(regions) > 1:
        raise ValueError(
            "Only one background focal illustration may be authorized per revision."
        )
    return regions


def _region_intersection_area(
    first: dict[str, float],
    second: dict[str, float],
) -> float:
    width = max(0.0, min(first["x2"], second["x2"]) - max(first["x1"], second["x1"]))
    height = max(0.0, min(first["y2"], second["y2"]) - max(first["y1"], second["y1"]))
    return width * height


def _validate_background_focal_patch_regions(
    background_regions: list[dict[str, Any]],
    protected: list[dict[str, Any]],
) -> None:
    for target in background_regions:
        overlaps = [
            str(region.get("binding_id") or "protected_region")
            for region in protected
            if _region_intersection_area(target["box"], region["box"]) > 1e-9
        ]
        if overlaps:
            raise ValueError(
                "Background focal patch overlaps protected content region(s): "
                + ", ".join(overlaps)
            )


def build_anonymous_layout_guide(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    *,
    occupied_media_slots: list[dict[str, Any]] | None = None,
) -> bytes:
    """Create a text-free role map aligned to the renderer's final crop."""

    size = choose_design_plate_size(canvas)
    frame = guide_content_frame(canvas, size)
    image = Image.new(
        "RGB",
        (frame["source_width"], frame["source_height"]),
        "#EEEAE1",
    )
    draw = ImageDraw.Draw(image)
    page_box = (
        frame["x"],
        frame["y"],
        frame["x"] + frame["width"] - 1,
        frame["y"] + frame["height"] - 1,
    )
    draw.rectangle(page_box, fill="#F7F4EC")

    regions = _binding_regions(step5_payload, layout) + _occupied_media_regions(
        occupied_media_slots
    )
    for region in regions:
        box = region["box"]
        x1 = frame["x"] + round(box["x1"] * frame["width"])
        y1 = frame["y"] + round(box["y1"] * frame["height"])
        x2 = frame["x"] + round(box["x2"] * frame["width"])
        y2 = frame["y"] + round(box["y2"] * frame["height"])
        inset = max(2, round(min(frame["width"], frame["height"]) * 0.003))
        x1, y1 = x1 + inset, y1 + inset
        x2, y2 = max(x1 + 2, x2 - inset), max(y1 + 2, y2 - inset)
        block_type = region["block_type"]
        fill = GUIDE_ROLE_COLORS.get(block_type, GUIDE_ROLE_COLORS["default"])
        region_height = max(1, y2 - y1)
        if block_type == "kpi":
            radius = max(4, region_height // 2)
        elif block_type in {
            "chart",
            "map",
            "secondary_chart",
            "mini_chart",
            "image",
        }:
            radius = max(6, min(30, region_height // 14))
        elif block_type in {"checklist", "action_text"}:
            radius = max(8, min(36, region_height // 9))
        else:
            radius = max(3, min(18, region_height // 16))
        draw.rounded_rectangle(
            (x1, y1, x2, y2),
            radius=radius,
            fill=fill,
            outline="#8B857A",
            width=max(2, round(frame["width"] * 0.002)),
        )

    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def content_fit_guide_layout(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Derive fact-free guide zones from exact renderer reading-surface geometry."""

    try:
        from .phase4_decoration_llm import renderer_style
        from .phase4_renderer import content_fit_reading_surface_box
    except ImportError:
        from phase4_decoration_llm import renderer_style
        from phase4_renderer import content_fit_reading_surface_box

    coordinates = canvas["design_coordinate_space"]
    width = float(coordinates["width"])
    height = float(coordinates["height"])
    try:
        style = renderer_style(decoration_contract)
    except (KeyError, TypeError, ValueError):
        palette = (decoration_contract.get("plan") or {}).get("palette") or {}
        style = {
            "paper": str(palette.get("paper") or "#F7F4EC"),
            "surface": str(palette.get("surface") or "#FFFDF7"),
            "plot": "#F2F2EE",
            "ink": str(palette.get("ink") or "#17212B"),
            "muted": str(palette.get("muted") or "#53616B"),
            "accent": str(palette.get("primary") or "#235F43"),
            "accent_2": str(palette.get("secondary") or "#287D83"),
            "accent_3": str(palette.get("highlight") or "#A83C24"),
            "line": str(palette.get("line") or "#87947C"),
            "grid": "#D6D8D2",
            "panel_style": "soft",
            "panel_silhouette": "soft",
            "panel_radius": 8.0,
            "panel_border_width": 0.0,
            "font_family": "Arial",
            "headline_font_family": "Georgia",
            "body_font_family": "Arial",
            "headline_weight": 700,
            "body_weight": 400,
            "visual_language": "editorial",
            "headline_scale": "editorial",
            "kpi_treatment": "open_number",
            "context_treatment": "open_callout",
            "action_treatment": "open_checks",
            "chart_treatment": "open_plot",
            "visual_rhythm": "asymmetric",
            "chart_style": {},
            "thematic_icons": {},
        }
    guide_layout = {**layout, "boxes": dict(layout.get("boxes") or {})}
    audits: list[dict[str, Any]] = []
    for binding in step5_payload.get("content_bindings") or []:
        binding_id = str(binding.get("binding_id") or "")
        source = (layout.get("boxes") or {}).get(binding_id)
        if not source:
            continue
        pixel = {
            "x": float(source["x1"]) * width,
            "y": float(source["y1"]) * height,
            "width": (float(source["x2"]) - float(source["x1"])) * width,
            "height": (float(source["y2"]) - float(source["y1"])) * height,
        }
        fitted, audit = content_fit_reading_surface_box(
            binding,
            pixel,
            style,
            canvas,
        )
        fitted_width = max(1.0, float(fitted["width"]))
        fitted_height = max(1.0, float(fitted["height"]))
        normalized = {
            **source,
            "x1": float(fitted["x"]) / width,
            "y1": float(fitted["y"]) / height,
            "x2": (float(fitted["x"]) + fitted_width) / width,
            "y2": (float(fitted["y"]) + fitted_height) / height,
            "width": fitted_width / width,
            "height": fitted_height / height,
            "aspect_ratio": fitted_width / fitted_height,
        }
        guide_layout["boxes"][binding_id] = normalized
        audits.append({"binding_id": binding_id, **audit})
    return guide_layout, audits


def _region_phrase(region: dict[str, Any]) -> str:
    box = region["box"]
    center_x = (box["x1"] + box["x2"]) / 2
    center_y = (box["y1"] + box["y2"]) / 2
    horizontal = "left" if center_x < 0.38 else "right" if center_x > 0.62 else "center"
    vertical = "upper" if center_y < 0.36 else "lower" if center_y > 0.68 else "middle"
    return f"{region['block_type']} field at {vertical}-{horizontal}"


def _design_plate_tonal_mode(
    decoration_contract: dict[str, Any],
) -> str:
    requested = str(
        (
            decoration_contract.get("aesthetic_batch_context") or {}
        ).get("tonal_mode")
        or ""
    ).strip().lower()
    aliases = {
        "dark_editorial": "dark",
        "dark_color_field": "mixed",
        "mid": "mixed",
    }
    requested = aliases.get(requested.replace("-", "_"), requested)
    if requested in {"light", "dark", "mixed"}:
        return requested
    palette = (decoration_contract.get("plan") or {}).get("palette") or {}
    luminances = []
    for role in ("paper", "surface", "plot"):
        color = str(palette.get(role) or "")
        try:
            luminances.append(_relative_luminance(ImageColor.getrgb(color)))
        except (TypeError, ValueError):
            continue
    if luminances and max(luminances) <= 0.18:
        return "dark"
    return "light"


def _tonal_material_language(mode: str) -> dict[str, str]:
    if mode == "dark":
        return {
            "field": "deep, quiet, low-detail material",
            "chart": "generous, deep, quiet",
            "environment": "coherent dark editorial atmosphere",
            "repair": "deep, low-detail, and contrast-compatible with light foreground text",
        }
    if mode == "mixed":
        return {
            "field": "deep colored, quiet, low-detail material with visible tonal separation",
            "chart": "generous, deep colored, quiet",
            "environment": "dark, colorful editorial atmosphere with restrained tonal variation",
            "repair": "deep colored, low-detail, and contrast-compatible with light foreground text",
        }
    return {
        "field": "soft, light, quiet, low-detail material",
        "chart": "generous, very light, quiet",
        "environment": "coherent light editorial atmosphere",
        "repair": "light, low-detail, and contrast-compatible with dark foreground text",
    }


def build_design_plate_prompt(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    decoration_contract: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    *,
    repair_instruction: str | None = None,
    profile: str = DEFAULT_DESIGN_PLATE_PROFILE,
    occupied_media_slots: list[dict[str, Any]] | None = None,
) -> str:
    """Build a semantic design brief without records or bound content payloads."""

    design_plate_prompt_version(profile)

    plan = decoration_contract.get("plan") or {}
    palette = plan.get("palette") or {}
    panels = plan.get("panels") or {}
    background = plan.get("background") or {}
    thematic = plan.get("thematic_background") or {}
    tonal_mode = _design_plate_tonal_mode(decoration_contract)
    tonal_language = _tonal_material_language(tonal_mode)
    media_regions = _occupied_media_regions(occupied_media_slots)
    regions = protected_regions(step5_payload, layout) + media_regions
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
    region_summary = "; ".join(_region_phrase(region) for region in regions)
    media_field_brief = (
        "Pale teal marks a separately generated focal-image field. It will be "
        "composited later above this background, so treat it as already occupied: "
        "do not create a second focal subject, inset image, frame, card, or panel "
        "inside it. Compose the surrounding material and edge rhythm around it. "
        if media_regions
        else ""
    )
    repair = f" {repair_instruction.strip()}" if repair_instruction else ""
    if profile == BACKGROUND_ONLY_DESIGN_PLATE_PROFILE:
        task_scope = (
            "This is a background-only illustration task. The renderer, not the image "
            "model, will add every reading surface and all exact foreground content. "
        )
        rationale = (
            "Use the full page for one continuous, subject-specific illustrated "
            "environment. Treat the guide's colored fields only as temporary exclusion "
            "zones for future content, not as visible objects in the design."
        )
        ownership_brief = (
            "The design plate owns only the page ground, domain illustration, ambient "
            "material, edge motifs, and visual flow. It does not own containers or "
            "foreground geometry. "
        )
        geometry_brief = (
            f"The guide contains exactly {len(regions)} temporary reserved zones. "
            "Erase their colors and outlines completely. Continue the surrounding "
            "background naturally through those zones, while keeping them free of focal "
            "objects, faces, dense texture, and strong contrast. Do not create any boxes, "
            "panels, cards, plaques, capsules, borders, frames, white rectangles, pale "
            "rectangles, translucent rectangles, or placeholder shapes anywhere. The "
            "deterministic renderer will add exact context-aware open, tinted, ruled, or "
            "outlined reading treatments afterward. Use unreserved space for recognizable, "
            "non-factual educational "
            "illustration derived from the request. Let the environment remain continuous "
            "behind all future content zones instead of cutting it into sections. "
            + media_field_brief
        )
        reserved_field_brief = (
            "Keep every reserved zone visually quiet enough to sit behind a later "
            "contextual translucent treatment in the requested tonal regime, but do not "
            "make the zone itself look like an isolated white or black rectangle, empty, "
            "outlined, framed, or panel-shaped. "
        )
    elif profile == INTEGRATED_EDITORIAL_DESIGN_PLATE_PROFILE:
        task_scope = "This is not a background-only task. "
        rationale = (
            "Compose only around the guide's actual colored reserved fields. Use all "
            "remaining space for subject-specific illustration, continuous material, "
            "or intentional open flow. Do not preserve or infer an image slot, chart "
            "slot, KPI slot, or panel that is absent from the guide."
        )
        ownership_brief = (
            "The design plate must integrate the page ground, domain illustration, "
            "panel skins, borders, separators, textures, and visual flow into one "
            "authored composition. Exact foreground typography and data visualization "
            "will be rendered later by deterministic code. "
        )
        geometry_brief = (
            f"The guide contains exactly {len(regions)} colored reserved fields. "
            "Give KPI fields a refined integrated plaque or capsule when their geometry "
            f"supports it. Give chart and map fields a {tonal_language['chart']} "
            "interior with an expressive but restrained outer silhouette. Give action "
            "fields a tactile editorial-paper surface. Keep footer fields quiet and "
            "unobstructed. Create panel skins only for the colored reserved fields in "
            "the guide. Do not invent any additional empty panel, frame, capsule, card, "
            "or placeholder in uncolored space. Use unreserved space for integrated "
            "illustration, material, or open visual flow instead of blank containers. "
            "Any uncolored area larger than one fifth of the page must visibly read as "
            "subject illustration or continuous atmosphere, never as an outlined pale "
            "empty panel. Place one clear, recognizable, non-factual educational "
            "illustration in the largest unreserved area; derive it from the request's "
            "topic and show generic objects, environment, or preparedness activity. Do "
            "not leave that focal area as abstract wash, edge motifs, or empty paper. "
            "Make that illustration and its continuous environment visually occupy most "
            "of the largest unreserved area instead of sitting at one edge. Do not place "
            "it inside an outline, framed vignette, pale blob, blank halo, or empty basin; "
            "let the environmental material flow directly behind and around the subject. "
        )
        reserved_field_brief = (
            "Keep the headline field as calm negative space. Prepare the KPI, chart or "
            f"map, and action fields as {tonal_language['field']} for the exact foreground. "
        )
    else:
        task_scope = "This is not a background-only task. "
        rationale = _clean_prompt_text(
            plan.get("rationale") or "clear domain-specific visual storytelling"
        )
        ownership_brief = (
            "The design plate must integrate the page ground, domain illustration, "
            "material, separators, textures, and visual flow into one authored "
            "composition. Exact panel silhouettes, foreground typography, and data "
            "visualization will be rendered later by deterministic code. "
        )
        geometry_brief = (
            "Do not draw hard frames, boxes, capsules, card edges, or panel outlines "
            "around the reserved fields; those exact boundaries belong to the renderer. "
            f"Continue {tonal_language['field']} through every reserved field so "
            "a renderer-owned surface can blend into it. Keep footer fields quiet and "
            "unobstructed. "
        )
        reserved_field_brief = (
            "Keep the headline field as calm negative space. Prepare the KPI, chart or "
            f"map, and action fields as {tonal_language['field']} for the exact foreground. "
        )
    return (
        "Edit the supplied anonymous construction guide into a complete, polished, "
        "full-page mutable design plate for a professional public-risk infographic. "
        + task_scope
        + ownership_brief
        + "The guide contains no user content. Its temporary colors encode roles only: pale "
        "yellow is headline space, pale green is a KPI field, pale blue is a chart or map "
        "field, pale red is an action field, pale violet is supporting explanation, and "
        "pale teal is a separate focal-image field, while pale gray is footer space. "
        + "Erase "
        "all construction colors and guide outlines in "
        "the finished artwork. Preserve every field's position, footprint, and reading "
        "order. Do not move, merge, split, cover, or remove a reserved field. Do not place "
        "illustration or dense texture inside or across a reserved field. Any margins "
        "outside the centered page frame are crop bleed. "
        f"User request semantics: {request or topic}. Topic: {topic}. "
        f"Location context: {location or 'not location-specific'}. "
        f"Non-factual visual organization: {_shape_phrase(step2_payload)}. "
        f"Art direction: {_clean_prompt_text(plan.get('design_name') or 'editorial evidence design')}. "
        f"Design rationale: {rationale}. "
        f"Motif concept: {_clean_prompt_text(thematic.get('concept') or 'derive a specific visual metaphor from the request')}. "
        f"Visual language: {(plan.get('composition') or {}).get('visual_language') or 'editorial'}; "
        f"atmosphere: {background.get('atmosphere') or 'layered'}; "
        f"material: {panels.get('material') or 'paper'}. "
        f"Final tonal mode: {tonal_mode}; maintain a {tonal_language['environment']} "
        "across the full page and every reserved field. "
        f"Final palette direction: {', '.join(palette_values) or 'restrained multi-family editorial colors'}. "
        f"Reserved field arrangement: {region_summary}. "
        + reserved_field_brief
        + geometry_brief
        + "Connect the surrounding "
        + "composition using the same motif family, line rhythm, material, and edge "
        "illustration so the later exact surfaces feel integrated rather than independent "
        "cards. Use illustration at page edges and in negative space; it may approach or "
        "wrap around reserved fields but must not occupy their interiors. Prefer elegant "
        "editorial illustration, printmaking, "
        "watercolor, collage, or another subject-appropriate authored language over generic "
        "corporate geometry. Keep all reserved interiors low-detail for later content. "
        "Do not include any words, letters, numbers, pseudo-text, logos, seals, watermarks, "
        "headings, captions, labels, checkboxes, charts, axes, legends, data marks, gauges, "
        "scales, maps, geographic boundaries, quantities, thresholds, rankings, or factual "
        "claims. Do not invent damage or depict a verified current event. Do not render a "
        "mockup, device, wall, desk, or external scene. Output only the flat, full-bleed "
        "design plate."
        + repair
    )


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    channels = []
    for channel in rgb:
        value = channel / 255.0
        channels.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def audit_design_plate_legibility(
    image_bytes: bytes,
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
) -> dict[str, Any]:
    """Require enough contrast coverage in every renderer-owned content field."""

    with Image.open(io.BytesIO(image_bytes)) as opened:
        image = opened.convert("RGB")
    if image.width < 256 or image.height < 256:
        return {
            "status": "skipped_too_small",
            "passed": True,
            "method": "wcag_region_coverage_with_footer_guard_v2",
            "regions": [],
        }

    plan = decoration_contract.get("plan") or {}
    palette = plan.get("palette") or {}
    ink = ImageColor.getrgb(str(palette.get("ink") or "#17212B"))
    muted = ImageColor.getrgb(str(palette.get("muted") or "#53616B"))
    foreground_luminances = [_relative_luminance(ink), _relative_luminance(muted)]
    size = f"{image.width}x{image.height}"
    frame = guide_content_frame(canvas, size)
    audits = []
    for region in _binding_regions(step5_payload, layout):
        box = region["box"]
        x1 = frame["x"] + round(box["x1"] * frame["width"])
        y1 = frame["y"] + round(box["y1"] * frame["height"])
        x2 = frame["x"] + round(box["x2"] * frame["width"])
        y2 = frame["y"] + round(box["y2"] * frame["height"])
        inset_x = max(1, round((x2 - x1) * 0.045))
        inset_y = max(1, round((y2 - y1) * 0.055))
        crop = image.crop(
            (
                min(x2 - 1, x1 + inset_x),
                min(y2 - 1, y1 + inset_y),
                max(x1 + 1, x2 - inset_x),
                max(y1 + 1, y2 - inset_y),
            )
        )
        crop.thumbnail((180, 180), Image.Resampling.LANCZOS)
        pixels = list(
            crop.get_flattened_data()
            if hasattr(crop, "get_flattened_data")
            else crop.getdata()
        )
        qualifying = 0
        for pixel in pixels:
            background_luminance = _relative_luminance(pixel)
            contrast = min(
                (max(background_luminance, foreground) + 0.05)
                / (min(background_luminance, foreground) + 0.05)
                for foreground in foreground_luminances
            )
            if contrast >= 4.5:
                qualifying += 1
        coverage = qualifying / max(1, len(pixels))
        block_type = region["block_type"]
        renderer_guarded = block_type == "footer"
        required = (
            0.72
            if block_type in {"chart", "map", "secondary_chart", "mini_chart"}
            else 0.0
            if renderer_guarded
            else 0.84
        )
        audits.append(
            {
                "binding_id": region["binding_id"],
                "block_type": block_type,
                "contrast_coverage": round(coverage, 4),
                "required_coverage": required,
                "passed": renderer_guarded or coverage >= required,
                "renderer_guarded": renderer_guarded,
            }
        )
    return {
        "status": "pass" if all(item["passed"] for item in audits) else "fail",
        "passed": all(item["passed"] for item in audits),
        "method": "wcag_region_coverage_with_footer_guard_v2",
        "minimum_contrast_ratio": 4.5,
        "regions": audits,
    }


def renderer_guarded_legibility_scan(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
) -> dict[str, Any]:
    """Record that contextual translucent SVG surfaces own foreground contrast."""

    regions = [
        {
            "binding_id": region["binding_id"],
            "block_type": region["block_type"],
            "passed": True,
            "renderer_guarded": True,
        }
        for region in _binding_regions(step5_payload, layout)
    ]
    return {
        "status": "renderer_guarded",
        "passed": True,
        "method": "content_fit_contextual_surface_guard_v2",
        "minimum_contrast_ratio": 4.5,
        "regions": regions,
    }


def _contrast_ratio(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    first_luminance = _relative_luminance(first)
    second_luminance = _relative_luminance(second)
    return (max(first_luminance, second_luminance) + 0.05) / (
        min(first_luminance, second_luminance) + 0.05
    )


def _legibility_glaze_color(
    decoration_contract: dict[str, Any],
) -> tuple[int, int, int]:
    palette = (decoration_contract.get("plan") or {}).get("palette") or {}
    foregrounds = [
        ImageColor.getrgb(str(palette.get("ink") or "#17212B")),
        ImageColor.getrgb(str(palette.get("muted") or "#53616B")),
    ]
    candidates = [
        ImageColor.getrgb(str(palette.get("surface") or "#FFFDF7")),
        (255, 253, 247),
        (250, 250, 248),
        (20, 24, 28),
    ]
    return max(
        candidates,
        key=lambda candidate: min(
            _contrast_ratio(candidate, foreground) for foreground in foregrounds
        ),
    )


def repair_design_plate_legibility(
    image_bytes: bytes,
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    failed_scan: dict[str, Any],
) -> dict[str, Any]:
    """Apply a feathered local glaze only inside low-contrast reserved fields."""

    failed_ids = {
        str(item.get("binding_id") or "")
        for item in failed_scan.get("regions") or []
        if item.get("passed") is False and not item.get("renderer_guarded")
    }
    if not failed_ids:
        return {
            "status": "not_required",
            "image_bytes": image_bytes,
            "legibility_scan": failed_scan,
            "binding_ids": [],
        }

    with Image.open(io.BytesIO(image_bytes)) as opened:
        original = opened.convert("RGB")
    size = f"{original.width}x{original.height}"
    frame = guide_content_frame(canvas, size)
    regions = {
        region["binding_id"]: region
        for region in _binding_regions(step5_payload, layout)
        if region["binding_id"] in failed_ids
    }
    glaze_color = _legibility_glaze_color(decoration_contract)

    for opacity in (0.42, 0.56, 0.7, 0.82, 0.92):
        repaired = original.copy()
        mask = Image.new("L", repaired.size, 0)
        draw = ImageDraw.Draw(mask)
        for binding_id in sorted(failed_ids):
            region = regions.get(binding_id)
            if not region:
                continue
            box = region["box"]
            x1 = frame["x"] + round(box["x1"] * frame["width"])
            y1 = frame["y"] + round(box["y1"] * frame["height"])
            x2 = frame["x"] + round(box["x2"] * frame["width"])
            y2 = frame["y"] + round(box["y2"] * frame["height"])
            radius = max(2, round(min(x2 - x1, y2 - y1) * 0.055))
            draw.rounded_rectangle((x1, y1, x2, y2), radius=radius, fill=255)
        feather_radius = max(1, round(min(frame["width"], frame["height"]) * 0.003))
        mask = mask.filter(ImageFilter.GaussianBlur(radius=feather_radius))
        mask = mask.point(lambda value: round(value * opacity))
        glaze = Image.new("RGB", repaired.size, glaze_color)
        repaired.paste(glaze, (0, 0), mask)
        output = io.BytesIO()
        repaired.save(output, format="PNG", optimize=True)
        repaired_bytes = output.getvalue()
        scan = audit_design_plate_legibility(
            repaired_bytes,
            step5_payload,
            layout,
            canvas,
            decoration_contract,
        )
        if scan.get("passed") is True:
            return {
                "status": "applied",
                "method": "feathered_local_contrast_glaze_v1",
                "image_bytes": repaired_bytes,
                "legibility_scan": scan,
                "binding_ids": sorted(failed_ids),
                "opacity": opacity,
                "color": "#{:02X}{:02X}{:02X}".format(*glaze_color),
                "source_image_sha256": _sha256_bytes(image_bytes),
            }

    return {
        "status": "failed",
        "method": "feathered_local_contrast_glaze_v1",
        "image_bytes": None,
        "legibility_scan": failed_scan,
        "binding_ids": sorted(failed_ids),
    }


def _usage_dict(response: Any) -> dict[str, Any] | None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        return usage.model_dump(mode="json")
    return {
        key: value for key, value in vars(usage).items() if not key.startswith("_")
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


def _base_contract(
    model: str,
    regions: list[dict[str, Any]],
    profile: str,
    *,
    content_region_count: int | None = None,
    occupied_media_regions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    prompt_version = design_plate_prompt_version(profile)
    integrated_editorial = (
        profile == INTEGRATED_EDITORIAL_DESIGN_PLATE_PROFILE
    )
    background_only = profile == BACKGROUND_ONLY_DESIGN_PLATE_PROFILE
    contract = {
        "authority": "openai_image_model_mutable_design_plate",
        "method": "images.edit",
        "model": model,
        "prompt_profile": profile,
        "prompt_version": prompt_version,
        "scope": "full_canvas_mutable_design_plate_below_exact_foreground",
        "retrieved_records_received": False,
        "content_payloads_received": False,
        "immutable_values_received": False,
        "raw_user_request_received": True,
        "chart_or_map_replacement_authority": False,
        "immutable_content_change_authority": False,
        "protected_regions": regions,
        "protected_region_count": len(regions),
        "content_region_count": (
            len(regions) if content_region_count is None else content_region_count
        ),
        "occupied_media_regions": occupied_media_regions or [],
        "occupied_media_region_count": len(occupied_media_regions or []),
        "render_layer": "below_all_verified_text_data_marks_legends_and_sources",
        "guide_contains_user_content": False,
        "guide_contains_immutable_values": False,
        "foreground_compiler": "deterministic_svg_renderer",
        "renderer_guarded_roles": sorted(
            {
                str(region.get("block_type") or "default")
                for region in regions
            }
        ),
        "fallback": "use_validated_text_model_svg_substrate",
    }
    if background_only:
        contract.update(
            {
                "protection_method": (
                    "anonymous_role_guide_plus_content_fit_contextual_surfaces_v2"
                ),
                "panel_boundary_authority": "deterministic_layout_renderer",
                "generated_panel_boundary_authority": False,
                "renderer_fit_surface_mode": (
                    "content_fit_contextual_surfaces_v2"
                ),
                "geometry_precision": "deterministic_renderer_owned",
                "image_model_panel_authority": False,
            }
        )
    elif integrated_editorial:
        contract.update(
            {
                "protection_method": (
                    "anonymous_final_layout_guide_plus_ocr_and_region_legibility_v1"
                ),
                "panel_boundary_authority": (
                    "openai_image_model_conditioned_on_final_layout_guide"
                ),
                "generated_panel_boundary_authority": True,
                "renderer_fit_surface_mode": "disabled_preserve_integrated_plate",
                "geometry_precision": "input_conditioned_not_pixel_exact",
            }
        )
    else:
        contract.update(
            {
                "protection_method": (
                    "anonymous_role_guide_plus_renderer_fit_surfaces_and_foreground_v2"
                ),
                "panel_boundary_authority": "deterministic_layout_renderer",
                "generated_panel_boundary_authority": False,
                "renderer_fit_surface_mode": "exact_renderer_surfaces_v2",
                "geometry_precision": "deterministic_renderer_owned",
            }
        )
    return contract


def _normalized_bbox_to_pixel_box(
    bbox: dict[str, float],
    *,
    canvas: dict[str, Any],
    image_size: tuple[int, int],
    source_contract: dict[str, Any],
) -> tuple[int, int, int, int]:
    width, height = image_size
    frame = source_contract.get("guide_content_frame") or guide_content_frame(
        canvas,
        f"{width}x{height}",
    )
    frame_x = int(frame.get("x") or 0)
    frame_y = int(frame.get("y") or 0)
    frame_width = int(frame.get("width") or width)
    frame_height = int(frame.get("height") or height)
    x1 = frame_x + round(bbox["x1"] * frame_width)
    y1 = frame_y + round(bbox["y1"] * frame_height)
    x2 = frame_x + round(bbox["x2"] * frame_width)
    y2 = frame_y + round(bbox["y2"] * frame_height)
    x1 = max(0, min(width - 1, x1))
    y1 = max(0, min(height - 1, y1))
    x2 = max(x1 + 1, min(width, x2))
    y2 = max(y1 + 1, min(height, y2))
    return x1, y1, x2, y2


def _background_focal_patch_masks(
    image_size: tuple[int, int],
    pixel_box: tuple[int, int, int, int],
) -> tuple[bytes, Image.Image]:
    width, height = image_size
    x1, y1, x2, y2 = pixel_box

    api_mask = Image.new("RGBA", image_size, (255, 255, 255, 255))
    ImageDraw.Draw(api_mask).rectangle(
        (x1, y1, x2 - 1, y2 - 1),
        fill=(255, 255, 255, 0),
    )
    mask_output = io.BytesIO()
    api_mask.save(mask_output, format="PNG", optimize=True)

    hard_mask = Image.new("L", image_size, 0)
    ImageDraw.Draw(hard_mask).rectangle(
        (x1, y1, x2 - 1, y2 - 1),
        fill=255,
    )
    feather = max(3, min(28, round(min(x2 - x1, y2 - y1) * 0.025)))
    blend_mask = hard_mask.filter(ImageFilter.GaussianBlur(radius=feather))
    # Keep the feather inside the authorized box so no outside pixel can change.
    blend_mask = ImageChops.multiply(blend_mask, hard_mask)
    return mask_output.getvalue(), blend_mask


def _outside_patch_changed_pixel_count(
    source: Image.Image,
    composite: Image.Image,
    pixel_box: tuple[int, int, int, int],
) -> int:
    hard_mask = Image.new("L", source.size, 0)
    x1, y1, x2, y2 = pixel_box
    ImageDraw.Draw(hard_mask).rectangle(
        (x1, y1, x2 - 1, y2 - 1),
        fill=255,
    )
    outside_mask = ImageChops.invert(hard_mask)
    channels = ImageChops.difference(source, composite).split()
    changed = channels[0]
    for channel in channels[1:]:
        changed = ImageChops.lighter(changed, channel)
    changed_outside = ImageChops.multiply(changed, outside_mask)
    histogram = changed_outside.histogram()
    return (source.size[0] * source.size[1]) - histogram[0]


def _background_focal_patch_prompt(
    step2_payload: dict[str, Any] | None,
    decoration_contract: dict[str, Any],
    instruction: str | None,
) -> str:
    plan = decoration_contract.get("plan") or {}
    palette = plan.get("palette") or {}
    thematic = plan.get("thematic_background") or {}
    request = _clean_prompt_text((step2_payload or {}).get("raw_request"))
    topic = _clean_prompt_text(_topic(step2_payload), limit=160)
    location = _clean_prompt_text(_location(step2_payload), limit=180)
    concept = _clean_prompt_text(
        thematic.get("concept") or plan.get("design_name"),
        limit=220,
    )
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
    repair = _clean_prompt_text(instruction, limit=400)
    return (
        "Edit only the transparent region in the supplied mask. Preserve the supplied "
        "mutable background plate everywhere else. Inside the editable region, add one "
        "recognizable, text-free, fact-neutral educational illustration that supports "
        "the topic and visual story. Integrate it into the existing page material, "
        "palette, lighting, texture, and edge rhythm; do not create a separate inset. "
        "Do not add any words, letters, numbers, pseudo-writing, chart marks, maps, "
        "legends, labels, logos, signage, boxes, cards, panels, plaques, frames, or "
        "vignettes. Do not imply a measurement, threshold, severity, event, trend, or "
        "official condition. Keep the illustration clear enough to read as a focal "
        "subject but quiet enough for foreground content placed elsewhere. "
        f"Topic: {topic}. "
        f"Location context: {location or 'not specified'}. "
        f"User intent: {request or topic}. "
        f"Existing visual concept: {concept or topic}. "
        f"Existing palette anchors: {', '.join(palette_values) or 'follow the image'}. "
        f"Reviewer direction: {repair or 'improve local visual storytelling'}."
    )


def generate_background_focal_patch(
    *,
    base_image_bytes: bytes,
    base_contract: dict[str, Any],
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    patch_operation: dict[str, Any],
    model: str = DEFAULT_DESIGN_PLATE_MODEL,
    client: Any | None = None,
    max_attempts: int = 1,
) -> dict[str, Any]:
    """Generate and deterministically composite one authorized local background patch."""

    selected_model = str(model or DEFAULT_DESIGN_PLATE_MODEL).strip()
    patch_regions = _background_focal_patch_regions([patch_operation])
    if len(patch_regions) != 1:
        raise ValueError("Exactly one background focal patch is required.")
    patch_region = patch_regions[0]
    protected = list(base_contract.get("protected_regions") or [])
    _validate_background_focal_patch_regions(patch_regions, protected)
    if base_contract.get("status") != "generated":
        raise ValueError("Background focal patch requires a generated source design plate.")
    if (
        base_contract.get("image_sha256")
        and base_contract["image_sha256"] != _sha256_bytes(base_image_bytes)
    ):
        raise ValueError(
            "Background focal patch source image does not match its contract hash."
        )
    if (
        base_contract.get("prompt_profile")
        != BACKGROUND_ONLY_DESIGN_PLATE_PROFILE
    ):
        raise ValueError(
            "Background focal patch requires an illustrated_background_only "
            "source design plate."
        )

    with Image.open(io.BytesIO(base_image_bytes)) as opened:
        source = opened.convert("RGBA")
    pixel_box = _normalized_bbox_to_pixel_box(
        patch_region["box"],
        canvas=canvas,
        image_size=source.size,
        source_contract=base_contract,
    )
    mask_bytes, blend_mask = _background_focal_patch_masks(
        source.size,
        pixel_box,
    )
    prompt = _background_focal_patch_prompt(
        step2_payload,
        decoration_contract,
        patch_operation.get("instruction"),
    )
    source_contract_sha256 = _sha256_text(
        json.dumps(
            base_contract,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    contract = {
        **base_contract,
        "authority": "openai_image_model_mutable_design_plate",
        "method": "images.edit_masked_then_deterministic_local_composite",
        "model": selected_model,
        "prompt_version": BACKGROUND_FOCAL_PATCH_PROMPT_VERSION,
        "scope": (
            base_contract.get("scope")
            or "full_canvas_mutable_design_plate_below_exact_foreground"
        ),
        "phase5_operation_scope": (
            "authorized_local_mutable_background_patch_below_exact_foreground"
        ),
        "status": "pending",
        "prompt": prompt,
        "prompt_sha256": _sha256_text(prompt),
        "retrieved_records_received": False,
        "content_payloads_received": False,
        "immutable_values_received": False,
        "chart_or_map_replacement_authority": False,
        "immutable_content_change_authority": False,
        "background_focal_patch": {
            "finding_id": patch_operation.get("finding_id"),
            "status": "pending",
            "authorized_bbox": [
                patch_region["box"][key]
                for key in ("x1", "y1", "x2", "y2")
            ],
            "authorized_pixel_bbox": list(pixel_box),
            "source_image_sha256": _sha256_bytes(base_image_bytes),
            "source_contract_sha256": source_contract_sha256,
            "mask_sha256": _sha256_bytes(mask_bytes),
            "outside_authorized_pixel_invariant_required": True,
        },
        "render_layer": "below_all_verified_text_data_marks_legends_and_sources",
        "fallback": "preserve_source_design_plate",
    }

    if client is None:
        load_nearest_env(Path(__file__).resolve().parent)
        api_key = os.getenv("OPENAI_API_KEY")
        if api_key:
            try:
                from openai import OpenAI
            except ImportError:
                client = None
            else:
                client = OpenAI(api_key=api_key, max_retries=2, timeout=240.0)

    if client is None:
        contract.update(
            {
                "status": "generated",
                "image_sha256": _sha256_bytes(base_image_bytes),
                "image_byte_count": len(base_image_bytes),
                "background_focal_patch": {
                    **contract["background_focal_patch"],
                    "status": "failed_preserved_source",
                    "reason": "openai_api_or_sdk_unavailable",
                    "outside_authorized_changed_pixel_count": 0,
                    "outside_authorized_pixel_invariant": True,
                },
            }
        )
        return {
            "contract": contract,
            "image_bytes": base_image_bytes,
            "guide_bytes": None,
            "patch_mask_bytes": mask_bytes,
            "patch_candidate_bytes": None,
        }

    started = perf_counter()
    last_error: Exception | None = None
    last_candidate_bytes: bytes | None = None
    attempts_made = 0
    for attempt in range(1, max(1, max_attempts) + 1):
        attempts_made = attempt
        try:
            image_file = io.BytesIO(base_image_bytes)
            image_file.name = "mutable_background_plate.png"
            mask_file = io.BytesIO(mask_bytes)
            mask_file.name = "authorized_background_focal_mask.png"
            edit_arguments = {
                "model": selected_model,
                "image": image_file,
                "mask": mask_file,
                "prompt": prompt,
                "size": f"{source.size[0]}x{source.size[1]}",
                "quality": "high",
                "output_format": "png",
                "background": "opaque",
                "n": 1,
            }
            if selected_model != "gpt-image-2":
                edit_arguments["input_fidelity"] = "high"
            response = client.images.edit(**edit_arguments)
            images = getattr(response, "data", None) or []
            encoded = getattr(images[0], "b64_json", None) if images else None
            if not encoded:
                raise ValueError("OpenAI returned no base64 focal patch payload.")
            candidate_bytes = base64.b64decode(encoded, validate=True)
            last_candidate_bytes = candidate_bytes
            with Image.open(io.BytesIO(candidate_bytes)) as opened:
                candidate = opened.convert("RGBA")
            if candidate.size != source.size:
                candidate = candidate.resize(source.size, Image.Resampling.LANCZOS)
            composite = Image.composite(candidate, source, blend_mask)
            changed_outside = _outside_patch_changed_pixel_count(
                source,
                composite,
                pixel_box,
            )
            if changed_outside != 0:
                raise ValueError(
                    "Local background composite changed pixels outside the "
                    "authorized patch."
                )
            output = io.BytesIO()
            composite.save(output, format="PNG", optimize=True)
            composite_bytes = output.getvalue()
            text_scan = scan_background_text(composite_bytes)
            legibility_scan = renderer_guarded_legibility_scan(
                step5_payload,
                layout,
            )
            if text_scan.get("passed") is not True:
                raise ValueError(
                    "Localized background patch introduced OCR-detectable text "
                    "or could not be verified."
                )
            if legibility_scan.get("passed") is not True:
                raise ValueError(
                    "Localized background patch failed renderer legibility checks."
                )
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
                    "actual_size": {
                        "width": source.size[0],
                        "height": source.size[1],
                    },
                    "mime_type": "image/png",
                    "image_sha256": _sha256_bytes(composite_bytes),
                    "image_byte_count": len(composite_bytes),
                    "usage": _usage_dict(response),
                    "text_safety_scan": text_scan,
                    "legibility_scan": legibility_scan,
                    "revised_prompt_sha256": (
                        _sha256_text(str(revised_prompt))
                        if revised_prompt
                        else None
                    ),
                    "background_focal_patch": {
                        **contract["background_focal_patch"],
                        "status": "applied",
                        "candidate_image_sha256": _sha256_bytes(
                            candidate_bytes
                        ),
                        "composite_image_sha256": _sha256_bytes(
                            composite_bytes
                        ),
                        "outside_authorized_changed_pixel_count": (
                            changed_outside
                        ),
                        "outside_authorized_pixel_invariant": True,
                    },
                }
            )
            return {
                "contract": contract,
                "image_bytes": composite_bytes,
                "guide_bytes": None,
                "patch_mask_bytes": mask_bytes,
                "patch_candidate_bytes": candidate_bytes,
            }
        except Exception as exc:
            last_error = exc
            if attempt < max(1, max_attempts) and _is_retryable_error(exc):
                sleep(float(attempt))
                continue
            break

    contract.update(
        {
            "status": "generated",
            "attempt_count": attempts_made,
            "generation_elapsed_seconds": round(perf_counter() - started, 3),
            "image_sha256": _sha256_bytes(base_image_bytes),
            "image_byte_count": len(base_image_bytes),
            "text_safety_scan": base_contract.get("text_safety_scan"),
            "legibility_scan": base_contract.get("legibility_scan"),
            "background_focal_patch": {
                **contract["background_focal_patch"],
                "status": "failed_preserved_source",
                "reason": "local_patch_generation_or_validation_failed",
                "error_type": type(last_error).__name__ if last_error else None,
                "error": str(last_error)[:500] if last_error else None,
                "outside_authorized_changed_pixel_count": 0,
                "outside_authorized_pixel_invariant": True,
            },
        }
    )
    return {
        "contract": contract,
        "image_bytes": base_image_bytes,
        "guide_bytes": None,
        "patch_mask_bytes": mask_bytes,
        "patch_candidate_bytes": last_candidate_bytes,
    }


def generate_design_plate(
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout: dict[str, Any],
    canvas: dict[str, Any],
    decoration_contract: dict[str, Any],
    *,
    model: str = DEFAULT_DESIGN_PLATE_MODEL,
    client: Any | None = None,
    max_attempts: int = 2,
    prompt_profile: str = DEFAULT_DESIGN_PLATE_PROFILE,
    occupied_media_slots: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate a guided page skin; failure preserves deterministic SVG rendering."""

    selected_model = str(model or DEFAULT_DESIGN_PLATE_MODEL).strip()
    design_plate_prompt_version(prompt_profile)
    plate_layout = layout
    guide_layout_audit: list[dict[str, Any]] = []
    if prompt_profile == BACKGROUND_ONLY_DESIGN_PLATE_PROFILE:
        plate_layout, guide_layout_audit = content_fit_guide_layout(
            step5_payload,
            layout,
            canvas,
            decoration_contract,
        )
    content_regions = protected_regions(step5_payload, plate_layout)
    media_regions = _occupied_media_regions(occupied_media_slots)
    regions = content_regions + media_regions
    contract = _base_contract(
        selected_model,
        regions,
        prompt_profile,
        content_region_count=len(content_regions),
        occupied_media_regions=media_regions,
    )
    size = choose_design_plate_size(canvas)
    guide_bytes = build_anonymous_layout_guide(
        step5_payload,
        plate_layout,
        canvas,
        occupied_media_slots=media_regions,
    )
    frame = guide_content_frame(canvas, size)
    prompt = build_design_plate_prompt(
        step5_payload,
        step2_payload,
        decoration_contract,
        plate_layout,
        canvas,
        profile=prompt_profile,
        occupied_media_slots=media_regions,
    )
    contract.update(
        {
            "status": "pending",
            "prompt": prompt,
            "prompt_sha256": _sha256_text(prompt),
            "requested_size": size,
            "quality": "high",
            "output_format": "png",
            "input_fidelity": (
                "model_default" if selected_model == "gpt-image-2" else "high"
            ),
            "fit_mode": "xMidYMid_slice_aligned_to_guide_content_frame",
            "guide_sha256": _sha256_bytes(guide_bytes),
            "guide_byte_count": len(guide_bytes),
            "guide_content_frame": frame,
            "guide_geometry_mode": (
                "content_fit_reading_surfaces_v1"
                if prompt_profile == BACKGROUND_ONLY_DESIGN_PLATE_PROFILE
                else "accepted_layout_boxes"
            ),
            "guide_layout_adjustments": guide_layout_audit,
            "accepted_layout_geometry_changed": False,
        }
    )

    if client is None:
        load_nearest_env(Path(__file__).resolve().parent)
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            contract.update(
                {"status": "failed_fallback", "reason": "openai_api_key_unavailable"}
            )
            return {"contract": contract, "image_bytes": None, "guide_bytes": guide_bytes}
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
            return {"contract": contract, "image_bytes": None, "guide_bytes": guide_bytes}
        client = OpenAI(api_key=api_key, max_retries=2, timeout=240.0)

    started = perf_counter()
    last_error: Exception | None = None
    last_text_scan: dict[str, Any] | None = None
    last_legibility_scan: dict[str, Any] | None = None
    last_image_bytes: bytes | None = None
    last_image_size: tuple[int, int] | None = None
    last_response_metadata: dict[str, Any] = {}
    attempts_made = 0
    for attempt in range(1, max(1, max_attempts) + 1):
        attempts_made = attempt
        repair_parts = []
        if last_text_scan and last_text_scan.get("passed") is not True:
            repair_parts.append(
                "A previous draft contained OCR-detectable text. Remove every glyph, "
                "letter-like mark, numeral, sign, label, and pseudo-writing."
            )
        if last_legibility_scan and last_legibility_scan.get("passed") is not True:
            failed_roles = sorted(
                {
                    str(item.get("block_type"))
                    for item in last_legibility_scan.get("regions") or []
                    if item.get("passed") is False
                }
            )
            tonal_mode = _design_plate_tonal_mode(decoration_contract)
            repair_language = _tonal_material_language(tonal_mode)["repair"]
            repair_parts.append(
                "The previous draft made reserved interiors incompatible with the "
                "foreground contrast policy or too detailed. Make these fields "
                f"{repair_language} and nearly texture-free: {', '.join(failed_roles)}."
            )
        attempt_prompt = build_design_plate_prompt(
            step5_payload,
            step2_payload,
            decoration_contract,
            plate_layout,
            canvas,
            repair_instruction=" ".join(repair_parts) or None,
            profile=prompt_profile,
            occupied_media_slots=media_regions,
        )
        try:
            guide_file = io.BytesIO(guide_bytes)
            guide_file.name = "anonymous_layout_guide.png"
            edit_arguments = {
                "model": selected_model,
                "image": guide_file,
                "prompt": attempt_prompt,
                "size": size,
                "quality": "high",
                "output_format": "png",
                "background": "opaque",
                "n": 1,
            }
            if selected_model != "gpt-image-2":
                edit_arguments["input_fidelity"] = "high"
            response = client.images.edit(
                **edit_arguments,
            )
            images = getattr(response, "data", None) or []
            encoded = getattr(images[0], "b64_json", None) if images else None
            if not encoded:
                raise ValueError("OpenAI returned no base64 design plate payload.")
            image_bytes = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(image_bytes)) as opened:
                width, height = opened.size
                opened.verify()
            revised_prompt = getattr(images[0], "revised_prompt", None)
            last_image_bytes = image_bytes
            last_image_size = (width, height)
            last_response_metadata = {
                "request_id": getattr(response, "_request_id", None),
                "created": getattr(response, "created", None),
                "usage": _usage_dict(response),
                "revised_prompt_sha256": (
                    _sha256_text(str(revised_prompt)) if revised_prompt else None
                ),
            }
            last_text_scan = scan_background_text(image_bytes)
            if prompt_profile == BACKGROUND_ONLY_DESIGN_PLATE_PROFILE:
                last_legibility_scan = renderer_guarded_legibility_scan(
                    step5_payload,
                    plate_layout,
                )
            else:
                last_legibility_scan = audit_design_plate_legibility(
                    image_bytes,
                    step5_payload,
                    plate_layout,
                    canvas,
                    decoration_contract,
                )
            if (
                last_text_scan.get("passed") is not True
                or last_legibility_scan.get("passed") is not True
            ):
                last_error = ValueError(
                    "Generated design plate did not pass deterministic safety checks."
                )
                if attempt < max(1, max_attempts):
                    continue
                break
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
                    "text_safety_scan": last_text_scan,
                    "legibility_scan": last_legibility_scan,
                    "guide_conditioning_applied": True,
                    "geometric_adherence_validation": (
                        "input-conditioned atmosphere; exact panel and foreground geometry "
                        "enforced by deterministic renderer fit surfaces"
                    ),
                    "revised_prompt_sha256": (
                        _sha256_text(str(revised_prompt)) if revised_prompt else None
                    ),
                }
            )
            return {
                "contract": contract,
                "image_bytes": image_bytes,
                "guide_bytes": guide_bytes,
            }
        except Exception as exc:
            last_error = exc
            if attempt < max(1, max_attempts) and _is_retryable_error(exc):
                sleep(float(attempt))
                continue
            break

    if (
        last_image_bytes
        and last_image_size
        and last_text_scan
        and last_text_scan.get("passed") is True
        and last_legibility_scan
        and last_legibility_scan.get("passed") is not True
    ):
        repair = repair_design_plate_legibility(
            last_image_bytes,
            step5_payload,
            layout,
            canvas,
            decoration_contract,
            last_legibility_scan,
        )
        repaired_bytes = repair.get("image_bytes")
        repaired_scan = repair.get("legibility_scan") or {}
        if repaired_bytes and repaired_scan.get("passed") is True:
            repair_contract = {
                key: value
                for key, value in repair.items()
                if key not in {"image_bytes", "legibility_scan"}
            }
            contract.update(
                {
                    "status": "generated",
                    "attempt_count": attempts_made,
                    "generation_elapsed_seconds": round(perf_counter() - started, 3),
                    **last_response_metadata,
                    "actual_size": {
                        "width": last_image_size[0],
                        "height": last_image_size[1],
                    },
                    "mime_type": "image/png",
                    "image_sha256": _sha256_bytes(repaired_bytes),
                    "image_byte_count": len(repaired_bytes),
                    "text_safety_scan": last_text_scan,
                    "legibility_scan_before_repair": last_legibility_scan,
                    "legibility_scan": repaired_scan,
                    "legibility_repair": repair_contract,
                    "guide_conditioning_applied": True,
                    "geometric_adherence_validation": (
                        "input-conditioned atmosphere; exact foreground geometry "
                        "enforced by deterministic renderer"
                    ),
                }
            )
            return {
                "contract": contract,
                "image_bytes": repaired_bytes,
                "guide_bytes": guide_bytes,
            }

    if last_text_scan and last_text_scan.get("passed") is not True:
        reason = "design_plate_text_detected_or_scan_unavailable"
    elif last_legibility_scan and last_legibility_scan.get("passed") is not True:
        reason = "design_plate_legibility_failed"
    else:
        reason = "openai_design_plate_generation_failed"
    contract.update(
        {
            "status": "failed_fallback",
            "reason": reason,
            "attempt_count": attempts_made,
            "generation_elapsed_seconds": round(perf_counter() - started, 3),
            "text_safety_scan": last_text_scan,
            "legibility_scan": last_legibility_scan,
            "error_type": type(last_error).__name__ if last_error else "UnknownError",
            "error": str(last_error)[:500] if last_error else "Unknown design plate generation error.",
        }
    )
    return {"contract": contract, "image_bytes": None, "guide_bytes": guide_bytes}
