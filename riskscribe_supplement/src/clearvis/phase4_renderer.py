"""Phase 4 OpenAI-decorated, fact-locked SVG renderer."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import xml.etree.ElementTree as ET
from copy import deepcopy
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any

try:
    from .phase4_canvas import (
        DEFAULT_LAYOUT_CANVAS_CATALOG,
        resolve_layout_canvas,
    )
    from .phase4_design_plate import (
        DEFAULT_DESIGN_PLATE_PROFILE,
        DESIGN_PLATE_PROFILES,
        generate_background_focal_patch,
        generate_design_plate,
    )
    from .phase4_charts import (
        axis_presentation,
        chart_style_audit,
        chart_style_tokens,
        format_number,
        line_stroke_width,
        marker_scale,
        render_chart,
        render_map,
        value_label_presentation,
    )
    from .phase4_contract import (
        Phase4InputError,
        extract_data_context,
        immutable_registry,
        load_json,
        sha256_file,
        sha256_json,
        validate_data_context,
        validate_step5_payload,
    )
    from .phase4_capacity_binding import rebalance_final_layout_text_capacity
    from .phase4_canvas_refinement import compact_canvas_after_layout
    from .phase4_decoration_llm import (
        DEFAULT_DECORATION_MODEL,
        contrast_ratio,
        generate_llm_decoration,
        readable_text_color,
        renderer_style,
    )
    from .phase4_creative_layout import apply_creative_layout
    from .phase4_aesthetic_suitability import (
        DEFAULT_TARGET_DISPLAY_WIDTH,
        audit_aesthetic_suitability,
    )
    from .phase4_layout import build_layout
    from .phase4_image_generation import (
        DEFAULT_IMAGE_MODEL,
        DEFAULT_LAYOUT_REGION_CATALOG,
        discover_mutable_image_slot,
        generate_mutable_slot_image,
    )
    from .phase4_google_maps import (
        DEFAULT_MAP_PROVIDER,
        generate_google_map_assets,
    )
    from .phase4_svg_surfaces import (
        material_texture_svg,
        panel_surface_svg,
        surface_safe_box,
    )
    from .phase4_vector_scene import (
        generate_vector_scene,
        render_vector_scene_foreground_fragment,
        render_vector_scene_fragment,
        vector_scene_is_active,
    )
except ImportError:
    from phase4_canvas import (
        DEFAULT_LAYOUT_CANVAS_CATALOG,
        resolve_layout_canvas,
    )
    from phase4_design_plate import (
        DEFAULT_DESIGN_PLATE_PROFILE,
        DESIGN_PLATE_PROFILES,
        generate_background_focal_patch,
        generate_design_plate,
    )
    from phase4_charts import (
        axis_presentation,
        chart_style_audit,
        chart_style_tokens,
        format_number,
        line_stroke_width,
        marker_scale,
        render_chart,
        render_map,
        value_label_presentation,
    )
    from phase4_contract import (
        Phase4InputError,
        extract_data_context,
        immutable_registry,
        load_json,
        sha256_file,
        sha256_json,
        validate_data_context,
        validate_step5_payload,
    )
    from phase4_capacity_binding import rebalance_final_layout_text_capacity
    from phase4_canvas_refinement import compact_canvas_after_layout
    from phase4_decoration_llm import (
        DEFAULT_DECORATION_MODEL,
        contrast_ratio,
        generate_llm_decoration,
        readable_text_color,
        renderer_style,
    )
    from phase4_creative_layout import apply_creative_layout
    from phase4_aesthetic_suitability import (
        DEFAULT_TARGET_DISPLAY_WIDTH,
        audit_aesthetic_suitability,
    )
    from phase4_layout import build_layout
    from phase4_image_generation import (
        DEFAULT_IMAGE_MODEL,
        DEFAULT_LAYOUT_REGION_CATALOG,
        discover_mutable_image_slot,
        generate_mutable_slot_image,
    )
    from phase4_google_maps import (
        DEFAULT_MAP_PROVIDER,
        generate_google_map_assets,
    )
    from phase4_svg_surfaces import (
        material_texture_svg,
        panel_surface_svg,
        surface_safe_box,
    )
    from phase4_vector_scene import (
        generate_vector_scene,
        render_vector_scene_foreground_fragment,
        render_vector_scene_fragment,
        vector_scene_is_active,
    )

def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def pixel_box(box: dict[str, Any], canvas: dict[str, Any]) -> dict[str, float]:
    coordinates = canvas["design_coordinate_space"]
    width = float(coordinates["width"])
    height = float(coordinates["height"])
    x1 = float(box["x1"]) * width
    y1 = float(box["y1"]) * height
    x2 = float(box["x2"]) * width
    y2 = float(box["y2"]) * height
    return {
        "x": x1,
        "y": y1,
        "width": max(0.0, x2 - x1),
        "height": max(0.0, y2 - y1),
    }


def prepare_image_slot(
    source_slot: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
) -> dict[str, Any]:
    """Attach audited render geometry while retaining original LayoutBank provenance."""

    source_bbox = dict(source_slot.get("bbox_norm") or {})
    render_bbox = dict(layout.get("generated_image_box") or source_bbox)
    coordinates = canvas["design_coordinate_space"]
    pixel_width = float(render_bbox.get("width") or 0) * float(coordinates["width"])
    pixel_height = float(render_bbox.get("height") or 0) * float(coordinates["height"])
    result = {**source_slot}
    result["source_bbox_norm"] = source_bbox
    result["render_bbox_norm"] = render_bbox
    result["render_pixel_aspect_ratio"] = (
        pixel_width / pixel_height if pixel_height > 0 else 1.0
    )
    result["placement_method"] = (
        (layout.get("image_slot_layout") or {}).get("method")
        or "source_image_region_v1"
    )
    return result


def apply_integrated_plate_whitespace_policy(
    layout: dict[str, Any],
    design_plate_profile: str,
) -> None:
    """Allow intentional template whitespace only when the plate will author it."""

    if design_plate_profile not in {
        "integrated_editorial",
        "illustrated_background_only",
    }:
        return
    gate = layout.get("compatibility_gate") or {}
    original_reasons = list(gate.get("blocking_reasons") or [])
    if not original_reasons:
        layout["design_plate_whitespace_policy"] = {
            "status": "not_required",
            "original_gate_status": gate.get("status"),
            "waived_reasons": [],
            "remaining_blocking_reasons": [],
        }
        return
    whitespace_prefixes = (
        "largest interior vertical gap ",
        "largest empty interior rectangle occupies ",
        "non-footer content uses only ",
    )
    waived = [
        reason
        for reason in original_reasons
        if reason.startswith(whitespace_prefixes)
    ]
    remaining = [reason for reason in original_reasons if reason not in waived]
    layout["design_plate_whitespace_policy"] = {
        "status": "applied" if waived and not remaining else "blocked",
        "original_gate_status": gate.get("status"),
        "waived_reasons": waived,
        "remaining_blocking_reasons": remaining,
        "rationale": (
            "The full-page illustrated plate is responsible for composing atmosphere "
            "and material in otherwise empty template space. Overlap, bounds, and "
            "typography failures remain blocking."
        ),
        "immutable_content_changed": False,
    }
    if waived and not remaining:
        gate["status"] = "pass"
        gate["blocking_reasons"] = []
        gate["whitespace_accepted_by_design_plate_profile"] = True
        layout["compatibility_gate"] = gate
        layout["status"] = "pass"


def wrap_text(text: Any, max_chars: int) -> list[str]:
    words = str(text or "").replace("\n", " ").split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if len(candidate) <= max_chars:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def estimated_text_width(
    text: Any,
    font_size: float,
    *,
    safety_factor: float = 1.04,
) -> float:
    """Conservatively estimate rendered width across the allowlisted font set."""

    units = 0.0
    for character in str(text or ""):
        if character.isspace():
            units += 0.33
        elif character in "ilI|!.,:;'`":
            units += 0.31
        elif character in "MW@%&#QO":
            units += 0.86
        elif character.isupper():
            units += 0.67
        elif character.isdigit():
            units += 0.59
        else:
            units += 0.56
    return units * float(font_size) * safety_factor


def fit_single_line_size(
    text: Any,
    *,
    width: float,
    max_size: float,
    min_size: float,
) -> tuple[float, bool]:
    size = max_size
    while size >= min_size:
        if estimated_text_width(text, size) <= width + 1e-6:
            return size, False
        size -= 0.5
    return min_size, estimated_text_width(text, min_size) > width + 1e-6


def wrap_text_to_width(
    text: Any,
    width: float,
    font_size: float,
    *,
    width_safety_factor: float = 1.04,
) -> list[str]:
    words = str(text or "").replace("\n", " ").split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if (
            estimated_text_width(
                candidate,
                font_size,
                safety_factor=width_safety_factor,
            )
            <= width
        ):
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def fit_text(
    text: Any,
    *,
    width: float,
    height: float,
    max_size: float,
    min_size: float,
    line_height: float = 1.2,
    width_safety_factor: float = 1.04,
) -> tuple[list[str], float, bool]:
    size = max_size
    while size >= min_size:
        lines = wrap_text_to_width(
            text,
            width,
            size,
            width_safety_factor=width_safety_factor,
        )
        width_fits = all(
            estimated_text_width(
                line,
                size,
                safety_factor=width_safety_factor,
            )
            <= width + 1e-6
            for line in lines
        )
        if width_fits and len(lines) * size * line_height <= height:
            return lines, size, False
        size -= 0.5
    lines = wrap_text_to_width(
        text,
        width,
        min_size,
        width_safety_factor=width_safety_factor,
    )
    width_overflow = any(
        estimated_text_width(
            line,
            min_size,
            safety_factor=width_safety_factor,
        )
        > width + 1e-6
        for line in lines
    )
    height_overflow = len(lines) * min_size * line_height > height
    return lines, min_size, width_overflow or height_overflow


def fit_list_text(
    items: list[str],
    *,
    width: float,
    height: float,
    max_size: float,
    min_size: float,
    line_height: float,
    item_gap: float,
) -> tuple[list[list[str]], float, bool]:
    size = max_size
    while size >= min_size:
        wrapped = [wrap_text_to_width(item, width, size) for item in items]
        line_count = sum(len(lines) for lines in wrapped)
        used_height = line_count * size * line_height + max(0, len(items) - 1) * item_gap
        width_fits = all(
            estimated_text_width(line, size) <= width + 1e-6
            for lines in wrapped
            for line in lines
        )
        if width_fits and used_height <= height:
            return wrapped, size, False
        size -= 0.5
    wrapped = [wrap_text_to_width(item, width, min_size) for item in items]
    line_count = sum(len(lines) for lines in wrapped)
    used_height = line_count * min_size * line_height + max(0, len(items) - 1) * item_gap
    width_overflow = any(
        estimated_text_width(line, min_size) > width + 1e-6
        for lines in wrapped
        for line in lines
    )
    return wrapped, min_size, width_overflow or used_height > height


def text_lines_svg(
    lines: list[str],
    *,
    x: float,
    y: float,
    font_size: float,
    fill: str,
    weight: int,
    line_height: float = 1.2,
    anchor: str = "start",
    font_family: str = "Arial",
) -> str:
    tspans = []
    for index, line in enumerate(lines):
        dy = 0 if index == 0 else font_size * line_height
        tspans.append(
            f'<tspan x="{x:.2f}" dy="{dy:.2f}">{escape(line)}</tspan>'
        )
    return (
        f'<text x="{x:.2f}" y="{y:.2f}" font-family="{escape(font_family, quote=True)}" '
        f'font-size="{font_size:.2f}" font-weight="{weight}" fill="{fill}" '
        f'text-anchor="{anchor}">{"".join(tspans)}</text>'
    )


def panel_rect(box: dict[str, float], style: dict[str, Any], *, fill: str | None = None) -> str:
    outlined = style["panel_style"] in {"outlined", "tinted"}
    stroke = style["grid"] if outlined else "none"
    panel_fill = fill or (style["plot"] if style["panel_style"] == "tinted" else style["surface"])
    return (
        f'<rect data-authority="mutable-decoration" x="{box["x"]:.2f}" y="{box["y"]:.2f}" '
        f'width="{box["width"]:.2f}" height="{box["height"]:.2f}" rx="{style["panel_radius"]:.2f}" '
        f'fill="{panel_fill}" stroke="{stroke}" stroke-width="{style["panel_border_width"]:.2f}"/>'
    )


def render_region_surface(
    binding_id: str,
    box: dict[str, float],
    style: dict[str, Any],
    block_type: str = "",
) -> str:
    treatment = (style.get("region_treatments") or {}).get(binding_id) or {}
    surface = treatment.get("surface", "open")
    accent = palette_role_color(treatment.get("accent_role", "primary"), style)
    emphasis = treatment.get("emphasis", "supporting")
    weight = {"hero": 5.0, "primary": 3.5, "supporting": 2.0, "quiet": 1.25}.get(
        emphasis,
        2.0,
    )
    editorial = style.get("visual_language") == "editorial"
    if editorial and block_type in {"checklist", "action_text"} and style.get(
        "action_treatment"
    ) == "paper_notes":
        return panel_surface_svg(
            x=box["x"],
            y=box["y"],
            width=box["width"],
            height=box["height"],
            fill=style["surface"],
            stroke=style["line"],
            stroke_width=max(0.8, min(1.6, style["panel_border_width"] or 1.0)),
            style=style,
            label=f"{binding_id}:paper-notes",
            opacity=0.96,
        )
    if surface == "open":
        return ""
    if editorial:
        if block_type in {"chart", "secondary_chart", "mini_chart", "map"} and style.get(
            "chart_treatment"
        ) == "organic_frame":
            return ""
        if surface in {"tint", "outline"}:
            return panel_surface_svg(
                x=box["x"],
                y=box["y"],
                width=box["width"],
                height=box["height"],
                fill=style["plot"] if surface == "tint" else style["surface"],
                stroke=accent if surface == "outline" else style["line"],
                stroke_width=(
                    min(2.2, weight) if surface == "outline" else max(0.6, style["panel_border_width"])
                ),
                style=style,
                label=f"{binding_id}:{surface}",
                opacity=0.94 if surface == "tint" else 0.97,
            )
        rule_length = min(box["width"] * 0.22, max(44.0, box["height"] * 0.55))
        return (
            f'<line data-authority="mutable-decoration" '
            f'data-region-surface="editorial-rule" '
            f'data-binding-id="{escape(binding_id, quote=True)}" '
            f'x1="{box["x"]:.2f}" y1="{box["y"]:.2f}" '
            f'x2="{box["x"] + rule_length:.2f}" y2="{box["y"]:.2f}" '
            f'stroke="{accent}" stroke-width="{min(3.0, weight):.2f}"/>'
        )
    if surface == "tint":
        opacity = {"hero": 0.13, "primary": 0.1, "supporting": 0.07, "quiet": 0.045}.get(
            emphasis,
            0.07,
        )
        return (
            f'<rect data-authority="mutable-decoration" data-region-surface="tint" '
            f'data-binding-id="{escape(binding_id, quote=True)}" x="{box["x"]:.2f}" '
            f'y="{box["y"]:.2f}" width="{box["width"]:.2f}" '
            f'height="{box["height"]:.2f}" rx="{min(8.0, style["panel_radius"]):.2f}" '
            f'fill="{accent}" fill-opacity="{opacity:.3f}" stroke="none"/>'
        )
    if surface == "outline":
        return (
            f'<rect data-authority="mutable-decoration" data-region-surface="outline" '
            f'data-binding-id="{escape(binding_id, quote=True)}" x="{box["x"]:.2f}" '
            f'y="{box["y"]:.2f}" width="{box["width"]:.2f}" '
            f'height="{box["height"]:.2f}" rx="{min(8.0, style["panel_radius"]):.2f}" '
            f'fill="{style["surface"]}" fill-opacity="0.72" stroke="{accent}" '
            f'stroke-width="{weight:.2f}"/>'
        )
    if box["width"] >= box["height"]:
        return (
            f'<line data-authority="mutable-decoration" data-region-surface="accent_rule" '
            f'data-binding-id="{escape(binding_id, quote=True)}" x1="{box["x"]:.2f}" '
            f'y1="{box["y"]:.2f}" x2="{box["x"] + box["width"]:.2f}" '
            f'y2="{box["y"]:.2f}" stroke="{accent}" stroke-width="{weight:.2f}"/>'
        )
    return (
        f'<line data-authority="mutable-decoration" data-region-surface="accent_rule" '
        f'data-binding-id="{escape(binding_id, quote=True)}" x1="{box["x"]:.2f}" '
        f'y1="{box["y"]:.2f}" x2="{box["x"]:.2f}" '
        f'y2="{box["y"] + box["height"]:.2f}" stroke="{accent}" '
        f'stroke-width="{weight:.2f}"/>'
    )


def palette_role_color(role: str, style: dict[str, Any]) -> str:
    aliases = {"primary": "accent", "secondary": "accent_2", "highlight": "accent_3"}
    return style[aliases.get(role, role)]


def embedded_text_free_svg(
    svg: str,
    *,
    x: float,
    y: float,
    width: float,
    height: float,
    color: str,
    opacity: float,
    label: str,
) -> str:
    root = ET.fromstring(svg)
    view_box = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    for node in root.iter():
        node.tag = node.tag.split("}", 1)[-1]
    inner = "".join(ET.tostring(child, encoding="unicode") for child in root)
    return (
        f'<svg data-authority="mutable-decoration" data-generated-asset="{escape(label, quote=True)}" '
        f'x="{x:.2f}" y="{y:.2f}" width="{width:.2f}" height="{height:.2f}" '
        f'viewBox="{escape(str(view_box), quote=True)}" preserveAspectRatio="xMidYMid meet" '
        f'color="{color}" opacity="{opacity:.3f}" aria-hidden="true">{inner}</svg>'
    )


def render_anchored_icon(
    style: dict[str, Any],
    anchor: str,
    canvas: dict[str, Any],
    box: dict[str, float] | None = None,
) -> str:
    if style.get("_suppress_anchored_icons"):
        return ""
    icon = style["thematic_icons"].get(anchor)
    if not icon:
        return ""
    if anchor == "kpi_watermark" and box:
        size = min(130.0, box["width"] * 0.3, box["height"] * 0.68)
        x, y = box["x"] + box["width"] - size - 14, box["y"] + box["height"] - size - 12
    elif anchor == "actions_watermark" and box:
        size = min(180.0, box["width"] * 0.42, box["height"] * 0.28)
        x, y = box["x"] + box["width"] - size - 20, box["y"] + box["height"] - size - 20
    else:
        coordinates = canvas["design_coordinate_space"]
        canvas_width = float(coordinates["width"])
        canvas_height = float(coordinates["height"])
        editorial = style.get("visual_language") == "editorial"
        atmosphere = style.get("background_atmosphere", "quiet")
        atmosphere_scale = {"quiet": 1.0, "layered": 1.18, "expressive": 1.38}.get(
            atmosphere,
            1.0,
        )
        editorial_size = min(
            210.0,
            canvas_width * 0.13 * atmosphere_scale,
            canvas_height * 0.24 * atmosphere_scale,
        )
        placements = {
            "page_top_right": (
                canvas_width - editorial_size - 22.0,
                16.0,
                editorial_size,
            )
            if editorial
            else (canvas_width - 60.0, 24.0, 44.0),
            "page_left_rail": (18.0, canvas_height * 0.29, 42.0),
            "page_bottom_right": (canvas_width - 64.0, canvas_height - 88.0, 48.0),
        }
        if anchor not in placements:
            return ""
        x, y, size = placements[anchor]
    return embedded_text_free_svg(
        icon["svg"],
        x=x,
        y=y,
        width=size,
        height=size,
        color=palette_role_color(icon["color_role"], style),
        opacity=min(
            0.44,
            float(icon["opacity"])
            * {"quiet": 1.0, "layered": 1.22, "expressive": 1.55}.get(
                style.get("background_atmosphere", "quiet"),
                1.0,
            ),
        ),
        label=f"thematic-icon:{anchor}",
    )


def render_model_element(
    element: dict[str, Any],
    style: dict[str, Any],
    canvas: dict[str, Any],
) -> str:
    coordinates = canvas["design_coordinate_space"]
    canvas_width = float(coordinates["width"])
    canvas_height = float(coordinates["height"])
    x = float(element["x"]) * canvas_width
    y = float(element["y"]) * canvas_height
    width = float(element["width"]) * canvas_width
    height = float(element["height"]) * canvas_height
    color = palette_role_color(element["color_role"], style)
    opacity = float(element["opacity"])
    stroke_width = float(element["stroke_width"])
    repetitions = int(element["repetitions"])
    center_x, center_y = x + width / 2, y + height / 2
    transform = f' transform="rotate({float(element["rotation"]):.2f} {center_x:.2f} {center_y:.2f})"'
    primitive = element["primitive"]

    if primitive == "line":
        return f'<line x1="{x:.2f}" y1="{center_y:.2f}" x2="{x + width:.2f}" y2="{center_y:.2f}" stroke="{color}" stroke-width="{stroke_width:.2f}" stroke-opacity="{opacity:.3f}"{transform}/>'
    if primitive == "rectangle":
        return f'<rect x="{x:.2f}" y="{y:.2f}" width="{width:.2f}" height="{height:.2f}" rx="{min(48, style["panel_radius"]):.2f}" fill="{color}" fill-opacity="{opacity:.3f}"{transform}/>'
    if primitive == "circle":
        radius = min(width, height) / 2
        return f'<circle cx="{center_x:.2f}" cy="{center_y:.2f}" r="{radius:.2f}" fill="none" stroke="{color}" stroke-width="{stroke_width:.2f}" stroke-opacity="{opacity:.3f}"{transform}/>'
    if primitive == "stripe_cluster":
        gap = width / max(1, repetitions)
        stripes = [
            f'<line x1="{x + index * gap:.2f}" y1="{y:.2f}" x2="{x + index * gap:.2f}" y2="{y + height:.2f}" stroke="{color}" stroke-width="{stroke_width:.2f}" stroke-opacity="{opacity:.3f}"/>'
            for index in range(repetitions)
        ]
        return f'<g{transform}>{"".join(stripes)}</g>'

    columns = max(1, min(5, repetitions))
    rows = max(1, (repetitions + columns - 1) // columns)
    radius = max(1.5, min(width / max(4, columns * 3), height / max(4, rows * 3)))
    dots = []
    for index in range(repetitions):
        column, row = index % columns, index // columns
        cx = x + (column + 0.5) * width / columns
        cy = y + (row + 0.5) * height / rows
        dots.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}" fill="{color}" fill-opacity="{opacity:.3f}"/>')
    return f'<g{transform}>{"".join(dots)}</g>'


def design_plate_is_active(generated_design_plate: dict[str, Any]) -> bool:
    contract = generated_design_plate.get("contract") or {}
    return bool(
        contract.get("status") == "generated"
        and generated_design_plate.get("image_bytes")
        and contract.get("scope")
        == "full_canvas_mutable_design_plate_below_exact_foreground"
    )


def render_generated_design_plate(
    generated_design_plate: dict[str, Any],
    canvas: dict[str, Any],
) -> str:
    """Render the complete mutable page skin below the exact foreground."""

    contract = generated_design_plate.get("contract") or {}
    image_bytes = generated_design_plate.get("image_bytes")
    if contract.get("status") != "generated" or not image_bytes:
        return ""
    coordinates = canvas["design_coordinate_space"]
    canvas_width = float(coordinates["width"])
    canvas_height = float(coordinates["height"])
    image_hash = str(contract.get("image_sha256") or sha256_json(contract))
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return (
        '<g id="openai-generated-design-plate" '
        'data-authority="mutable-decoration" '
        'data-generated-asset="semantic-design-plate" '
        f'data-design-plate-sha256="{escape(image_hash, quote=True)}" '
        f'data-protected-region-count="{int(contract.get("protected_region_count") or 0)}" '
        'aria-hidden="true">'
        f'<image x="0" y="0" width="{canvas_width:.2f}" height="{canvas_height:.2f}" '
        'preserveAspectRatio="xMidYMid slice" '
        f'href="data:image/png;base64,{encoded}"/>'
        '</g>'
    )


def content_fit_reading_surface_box(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
    canvas: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any]]:
    """Size a reading surface to text while retaining its source placement envelope."""

    block_type = str(binding.get("block_type") or "")
    if block_type not in {"headline", "annotation", "checklist", "action_text"}:
        return dict(box), {
            "applied": False,
            "reason": "full_visual_region_required",
            "original_height": round(box["height"], 3),
            "surface_height": round(box["height"], 3),
        }

    if block_type == "headline":
        _, audit = render_headline(binding, box, style)
        line_height = float(audit.get("font_size") or 20.0) * 1.06
        vertical_padding = min(
            32.0,
            max(6.0, box["height"] * (0.045 if style.get("visual_language") == "editorial" else 0.08)),
        )
        measured_height = (
            int(audit.get("line_count") or 1) * line_height
            + vertical_padding * 2
            + max(8.0, line_height * 0.18)
        )
    elif block_type == "annotation":
        _, audit = render_annotation(binding, box, style)
        ratio = 1.18 if audit.get("presentation") == "editorial_caption" else 1.12
        line_height = float(audit.get("font_size") or 15.0) * ratio
        measured_height = (
            int(audit.get("line_count") or 1) * line_height
            + max(28.0, line_height * 0.9)
        )
    else:
        _, audit = render_checklist(binding, box, style, canvas)
        item_payload = binding.get("content_payload") or []
        item_count = len(item_payload) if isinstance(item_payload, list) else 1
        font_size = float(audit.get("font_size") or 11.0)
        measured_height = (
            int(audit.get("line_count") or item_count) * font_size * 1.22
            + max(0, item_count - 1) * max(5.0, font_size * 0.42)
            + (max(30.0, font_size * 1.55) if not binding.get("hide_role_heading") else 0.0)
            + max(26.0, font_size * 1.35)
        )

    minimum_height = min(box["height"], max(44.0, box["height"] * 0.18))
    target_height = min(
        box["height"],
        max(minimum_height, measured_height * 1.08),
    )
    if target_height >= box["height"] * 0.84:
        target_height = box["height"]
    surface_box = {**box, "height": target_height}
    return surface_box, {
        "applied": target_height < box["height"] - 0.5,
        "reason": "text_footprint" if target_height < box["height"] - 0.5 else "source_height_retained",
        "original_height": round(box["height"], 3),
        "surface_height": round(target_height, 3),
        "height_reduction_fraction": round(
            max(0.0, 1.0 - target_height / max(1.0, box["height"])),
            6,
        ),
        "anchor": "source_top_edge",
    }


LEGACY_CONTENT_FIT_SURFACE_MODE = "content_fit_translucent_surfaces_v1"
CONTEXTUAL_CONTENT_FIT_SURFACE_MODE = "content_fit_contextual_surfaces_v2"
CONTENT_FIT_SURFACE_MODES = {
    LEGACY_CONTENT_FIT_SURFACE_MODE,
    CONTEXTUAL_CONTENT_FIT_SURFACE_MODE,
}


def blend_hex_colors(base: str, accent: str, accent_ratio: float) -> str:
    """Blend two validated palette colors without changing either source token."""

    ratio = max(0.0, min(1.0, float(accent_ratio)))

    def channels(value: str) -> tuple[int, int, int]:
        normalized = str(value or "").strip().lstrip("#")
        if len(normalized) != 6:
            raise ValueError("Expected a six-digit hexadecimal color.")
        return tuple(int(normalized[index : index + 2], 16) for index in (0, 2, 4))

    try:
        base_channels = channels(base)
        accent_channels = channels(accent)
    except (TypeError, ValueError):
        return base
    mixed = tuple(
        round(base_channel * (1.0 - ratio) + accent_channel * ratio)
        for base_channel, accent_channel in zip(base_channels, accent_channels)
    )
    return "#" + "".join(f"{channel:02X}" for channel in mixed)


def contrast_safe_surface_tint(
    base: str,
    accent: str,
    accent_ratio: float,
    style: dict[str, Any],
) -> str:
    """Reduce a decorative tint until locked foreground roles remain readable."""

    foregrounds = (
        (style.get("display_text") or style.get("ink"), 4.5),
        (style.get("body_text") or style.get("ink"), 4.5),
        (style.get("ink"), 4.5),
        (style.get("muted"), 3.0),
    )
    for scale in (1.0, 0.75, 0.5, 0.25, 0.0):
        candidate = blend_hex_colors(base, accent, accent_ratio * scale)
        try:
            if all(
                not foreground
                or contrast_ratio(str(foreground), candidate) >= minimum
                for foreground, minimum in foregrounds
            ):
                return candidate
        except ValueError:
            break
    return base


def contextual_fit_surface_style(
    binding_id: str,
    block_type: str,
    style: dict[str, Any],
) -> dict[str, Any]:
    """Compile LLM surface intent into deterministic, contrast-safe SVG tokens."""

    treatment = (style.get("region_treatments") or {}).get(binding_id) or {}
    requested_surface = str(treatment.get("surface") or "open")
    if requested_surface not in {"open", "tint", "outline", "accent_rule"}:
        requested_surface = "open"
    effective_surface = requested_surface
    emphasis = str(treatment.get("emphasis") or "supporting")
    accent = palette_role_color(
        str(treatment.get("accent_role") or "primary"),
        style,
    )
    visual = block_type in {"chart", "secondary_chart", "mini_chart", "map"}

    if visual and requested_surface == "open":
        plot_surface = str((style.get("chart_style") or {}).get("plot_surface") or "open")
        if plot_surface == "tinted":
            effective_surface = "tint"
        elif plot_surface == "outlined":
            effective_surface = "outline"
    elif (
        block_type == "kpi"
        and style.get("kpi_treatment") == "accent_rail"
        and requested_surface == "open"
    ):
        effective_surface = "accent_rule"
    elif (
        block_type == "annotation"
        and style.get("context_treatment") in {"highlight_rule", "accent_rail"}
        and requested_surface == "open"
    ):
        effective_surface = "accent_rule"
    elif (
        block_type in {"checklist", "action_text"}
        and style.get("action_treatment") == "accent_rail"
        and requested_surface == "open"
    ):
        effective_surface = "accent_rule"
    elif (
        block_type in {"checklist", "action_text"}
        and style.get("action_treatment") == "paper_notes"
        and requested_surface == "open"
    ):
        effective_surface = "tint"

    base_fill = style["plot"] if visual else style["surface"]
    if block_type == "headline" and effective_surface in {"open", "accent_rule"}:
        base_fill = style["paper"]
    material = str(style.get("panel_material") or "clean")
    material_tint = 0.025 if material in {"paper", "wash"} else 0.0
    tint_ratio = {
        "open": 0.035,
        "accent_rule": 0.065,
        "tint": 0.14,
        "outline": 0.075,
    }[effective_surface] + material_tint
    fill = contrast_safe_surface_tint(base_fill, accent, tint_ratio, style)

    if effective_surface == "open":
        opacity = {
            "headline": 0.34,
            "kpi": 0.48,
            "annotation": 0.54,
            "checklist": 0.60,
            "action_text": 0.60,
            "footer": 0.82,
        }.get(block_type, 0.86 if visual else 0.56)
    elif effective_surface == "accent_rule":
        opacity = {
            "headline": 0.38,
            "kpi": 0.52,
            "annotation": 0.58,
            "checklist": 0.64,
            "action_text": 0.64,
        }.get(block_type, 0.87 if visual else 0.60)
    elif effective_surface == "tint":
        opacity = 0.89 if visual else 0.76
    else:
        opacity = 0.88 if visual else 0.72

    default_silhouette = str(style.get("panel_silhouette") or "rectilinear")
    if block_type == "kpi" and style.get("kpi_treatment") == "pill_statement":
        silhouette = "pill"
        opacity = max(opacity, 0.74)
    elif visual and style.get("chart_treatment") == "organic_frame":
        silhouette = "organic"
    elif effective_surface in {"tint", "outline"}:
        silhouette = default_silhouette
    else:
        silhouette = "soft"

    stroke = accent if effective_surface == "outline" else "none"
    stroke_width = (
        max(0.8, min(2.0, float(style.get("panel_border_width") or 1.0)))
        if effective_surface == "outline"
        else 0.0
    )
    rule_edge: str | None = None
    if effective_surface == "accent_rule":
        rule_edge = (
            "left"
            if block_type in {"kpi", "annotation", "checklist", "action_text"}
            else "top"
        )
    elif visual:
        frame_accent = str((style.get("chart_style") or {}).get("frame_accent") or "none")
        rule_edge = {"top_rule": "top", "side_rule": "left"}.get(frame_accent)

    return {
        "requested_surface": requested_surface,
        "effective_surface": effective_surface,
        "fill": fill,
        "opacity": opacity,
        "stroke": stroke,
        "stroke_width": stroke_width,
        "silhouette": silhouette,
        "force_depth": (
            None
            if effective_surface in {"tint", "outline"}
            and style.get("panel_depth") == "lifted"
            else "flat"
        ),
        "accent": accent,
        "rule_edge": rule_edge,
        "emphasis": emphasis,
    }


def render_contextual_surface_rule(
    binding_id: str,
    box: dict[str, float],
    tokens: dict[str, Any],
) -> str:
    edge = tokens.get("rule_edge")
    if edge not in {"top", "left"}:
        return ""
    emphasis = str(tokens.get("emphasis") or "supporting")
    stroke_width = {
        "hero": 4.0,
        "primary": 3.0,
        "supporting": 2.0,
        "quiet": 1.25,
    }.get(emphasis, 2.0)
    if edge == "left":
        inset = min(10.0, box["width"] * 0.025)
        x1 = x2 = box["x"] + inset
        y1 = box["y"] + min(10.0, box["height"] * 0.08)
        y2 = box["y"] + box["height"] - min(10.0, box["height"] * 0.08)
    else:
        inset = min(14.0, box["width"] * 0.035)
        x1 = box["x"] + inset
        x2 = x1 + min(box["width"] * 0.42, max(48.0, box["width"] * 0.24))
        y1 = y2 = box["y"] + min(9.0, box["height"] * 0.08)
    return (
        f'<line data-authority="mutable-decoration" '
        f'data-contextual-surface-rule="{escape(binding_id, quote=True)}" '
        f'data-rule-edge="{edge}" x1="{x1:.2f}" y1="{y1:.2f}" '
        f'x2="{x2:.2f}" y2="{y2:.2f}" '
        f'stroke="{tokens["accent"]}" stroke-width="{stroke_width:.2f}" '
        'stroke-linecap="round"/>'
    )


def render_design_plate_fit_surfaces(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    style: dict[str, Any],
    generated_design_plate: dict[str, Any],
) -> tuple[str, list[str]]:
    """Render exact content surfaces above an approximate generated plate.

    Image generation supplies the page atmosphere, but its panel geometry is not
    pixel-exact. These renderer-owned mutable surfaces make the selected layout
    authoritative without giving the image model access to factual content.
    """

    if not design_plate_is_active(generated_design_plate):
        return "", []
    contract = generated_design_plate.get("contract") or {}
    if contract.get("renderer_fit_surface_mode") == (
        "disabled_preserve_integrated_plate"
    ):
        return "", []
    fit_surface_mode = str(contract.get("renderer_fit_surface_mode") or "")
    content_fit_mode = fit_surface_mode in CONTENT_FIT_SURFACE_MODES
    legacy_content_fit_mode = fit_surface_mode == LEGACY_CONTENT_FIT_SURFACE_MODE
    contextual_content_fit_mode = (
        fit_surface_mode == CONTEXTUAL_CONTENT_FIT_SURFACE_MODE
    )

    parts = [
        '<g id="design-plate-fit-surfaces" data-authority="mutable-decoration" '
        'data-geometry-authority="deterministic-layout">'
    ]
    applied_binding_ids: list[str] = []
    visual_language = str(style.get("visual_language") or "structured")
    editorial = visual_language == "editorial"
    default_silhouette = str(style.get("panel_silhouette") or "rectilinear")

    for binding in sorted(
        step5_payload.get("content_bindings") or [],
        key=lambda item: item.get("story_order_index", 0),
    ):
        binding_id = str(binding.get("binding_id") or "")
        normalized_box = (layout.get("boxes") or {}).get(binding_id)
        if not normalized_box:
            continue
        box = pixel_box(normalized_box, canvas)
        block_type = str(binding.get("block_type") or "")

        if block_type == "footer" and not content_fit_mode:
            guard_padding = max(2.0, min(6.0, box["height"] * 0.18))
            parts.append(
                f'<rect data-design-plate-fit-surface="{escape(binding_id, quote=True)}" '
                f'data-design-plate-guard="footer" '
                f'x="{max(0.0, box["x"] - guard_padding):.2f}" '
                f'y="{max(0.0, box["y"] - guard_padding):.2f}" '
                f'width="{box["width"] + guard_padding * 2:.2f}" '
                f'height="{box["height"] + guard_padding * 2:.2f}" '
                f'rx="{guard_padding:.2f}" fill="{style["paper"]}" '
                'fill-opacity="0.94"/>'
            )
            applied_binding_ids.append(binding_id)
            continue

        surface_box = box
        surface_fit = {
            "applied": False,
            "original_height": round(box["height"], 3),
            "surface_height": round(box["height"], 3),
        }
        if content_fit_mode:
            surface_box, surface_fit = content_fit_reading_surface_box(
                binding,
                box,
                style,
                canvas,
            )

        if block_type == "kpi":
            silhouette = (
                "pill"
                if style.get("kpi_treatment") == "pill_statement"
                else "soft"
                if editorial
                else default_silhouette
            )
            fill = style["surface"]
            stroke = style["line"]
            stroke_width = max(
                0.8,
                min(1.4, float(style.get("panel_border_width") or 1.0)),
            )
            opacity = 0.94
        elif block_type in {"chart", "secondary_chart", "mini_chart", "map"}:
            silhouette = (
                "organic"
                if editorial and style.get("chart_treatment") == "organic_frame"
                else "soft"
                if editorial
                else default_silhouette
            )
            fill = style["surface"]
            stroke = style["line"]
            stroke_width = max(
                0.8,
                min(1.4, float(style.get("panel_border_width") or 1.0)),
            )
            opacity = 0.93
        elif block_type in {"checklist", "action_text"}:
            silhouette = default_silhouette if editorial else "soft"
            fill = style["surface"]
            stroke = style["line"] if editorial else "none"
            stroke_width = 0.8 if editorial else 0.0
            opacity = 0.92
        elif block_type == "headline":
            silhouette = "organic" if editorial else "soft"
            fill = style["surface"]
            stroke = "none"
            stroke_width = 0.0
            opacity = 0.91
        else:
            silhouette = "soft" if editorial else default_silhouette
            fill = style["surface"]
            stroke = "none"
            stroke_width = 0.0
            opacity = 0.90

        contextual_tokens: dict[str, Any] | None = None
        force_depth: str | None = "flat"
        if contextual_content_fit_mode:
            contextual_tokens = contextual_fit_surface_style(
                binding_id,
                block_type,
                style,
            )
            silhouette = str(contextual_tokens["silhouette"])
            fill = str(contextual_tokens["fill"])
            stroke = str(contextual_tokens["stroke"])
            stroke_width = float(contextual_tokens["stroke_width"])
            opacity = float(contextual_tokens["opacity"])
            force_depth = contextual_tokens.get("force_depth")
        elif legacy_content_fit_mode:
            silhouette = "soft"
            fill = style["surface"]
            stroke = "none"
            stroke_width = 0.0
            opacity = (
                0.88
                if block_type in {"chart", "secondary_chart", "mini_chart", "map"}
                else 0.84
                if block_type in {"checklist", "action_text", "kpi"}
                else 0.80
            )
        bleed_x = min(32.0, max(8.0, box["width"] * 0.045))
        bleed_y = (
            min(24.0, max(12.0, box["height"] * 0.35))
            if block_type == "kpi"
            else min(20.0, max(6.0, box["height"] * 0.065))
        )
        neutral_x = max(0.0, box["x"] - bleed_x)
        neutral_y = max(0.0, box["y"] - bleed_y)
        neutral_width = min(
            float(canvas["design_coordinate_space"]["width"]) - neutral_x,
            box["width"] + bleed_x * 2,
        )
        neutral_height = min(
            float(canvas["design_coordinate_space"]["height"]) - neutral_y,
            box["height"] + bleed_y * 2,
        )
        neutral_silhouette = (
            silhouette if silhouette in {"organic", "pill", "soft"} else "soft"
        )
        if not content_fit_mode:
            parts.append(
                f'<g data-design-plate-boundary-neutralizer="'
                f'{escape(binding_id, quote=True)}">'
            )
            parts.append(
                panel_surface_svg(
                    x=neutral_x,
                    y=neutral_y,
                    width=neutral_width,
                    height=neutral_height,
                    fill=style["paper"],
                    stroke="none",
                    stroke_width=0.0,
                    style=style,
                    label=f"{binding_id}:design-plate-neutralizer",
                    silhouette=neutral_silhouette,
                    opacity=0.96,
                    force_depth="flat",
                )
            )
            parts.append("</g>")

        contextual_metadata = (
            f'data-requested-surface="'
            f'{escape(str(contextual_tokens["requested_surface"]), quote=True)}" '
            f'data-effective-surface="'
            f'{escape(str(contextual_tokens["effective_surface"]), quote=True)}" '
            if contextual_tokens
            else ""
        )
        parts.append(
            f'<g data-design-plate-fit-surface="{escape(binding_id, quote=True)}" '
            f'data-block-type="{escape(block_type, quote=True)}" '
            f'data-fit-surface-mode="{escape(fit_surface_mode, quote=True)}" '
            f'{contextual_metadata}'
            f'data-content-fit="{str(bool(surface_fit.get("applied"))).lower()}" '
            f'data-source-height="{float(surface_fit.get("original_height") or box["height"]):.2f}" '
            f'data-surface-height="{float(surface_fit.get("surface_height") or surface_box["height"]):.2f}">'
        )
        parts.append(
            panel_surface_svg(
                x=surface_box["x"],
                y=surface_box["y"],
                width=surface_box["width"],
                height=surface_box["height"],
                fill=fill,
                stroke=stroke,
                stroke_width=stroke_width,
                style=style,
                label=f"{binding_id}:design-plate-fit",
                silhouette=silhouette,
                opacity=opacity,
                force_depth=force_depth,
            )
        )
        if contextual_tokens:
            parts.append(
                render_contextual_surface_rule(
                    binding_id,
                    surface_box,
                    contextual_tokens,
                )
            )
        parts.append("</g>")
        applied_binding_ids.append(binding_id)

    parts.append("</g>")
    return "".join(parts), applied_binding_ids


def render_decorations(
    style: dict[str, Any],
    canvas: dict[str, Any],
    generated_design_plate: dict[str, Any],
    generated_vector_scene: dict[str, Any],
    layout: dict[str, Any],
    *,
    layered_vector_scene: bool = False,
    integrated_editorial_scene: bool = False,
) -> str:
    coordinates = canvas["design_coordinate_space"]
    canvas_width = float(coordinates["width"])
    canvas_height = float(coordinates["height"])
    if vector_scene_is_active(generated_vector_scene):
        return render_vector_scene_fragment(
            generated_vector_scene,
            canvas,
            style,
            split_foreground_accents=layered_vector_scene,
            integrated_editorial_scene=integrated_editorial_scene,
        )
    parts = [
        '<g id="llm-generated-decorations" data-authority="mutable-decoration">',
        f'<rect width="{canvas_width:.6f}" height="{canvas_height:.6f}" fill="{style["paper"]}"/>',
        render_generated_design_plate(generated_design_plate, canvas),
    ]
    if design_plate_is_active(generated_design_plate):
        parts.append("</g>")
        return "".join(parts)
    parts.append(material_texture_svg(style, canvas_width, canvas_height))
    thematic_background = style["thematic_background"]
    atmosphere_multiplier = {
        "quiet": 1.0,
        "layered": 1.3,
        "expressive": 1.7,
    }.get(style.get("background_atmosphere", "quiet"), 1.0)
    parts.append(
        embedded_text_free_svg(
            thematic_background["svg"],
            x=0,
            y=0,
            width=canvas_width,
            height=canvas_height,
            color=palette_role_color(thematic_background["color_role"], style),
            opacity=min(
                0.28,
                float(thematic_background["opacity"]) * atmosphere_multiplier,
            ),
            label="thematic-background",
        )
    )
    pattern = style["background_pattern"]
    if style.get("visual_language") == "editorial":
        pattern = "none"
    density = int(style["background_density"])
    opacity = float(style["background_opacity"])
    if pattern == "linear_grid":
        for index in range(1, density + 1):
            x = index * canvas_width / (density + 1)
            y = index * canvas_height / (density + 1)
            parts.append(f'<line x1="{x:.2f}" y1="0" x2="{x:.2f}" y2="{canvas_height:.2f}" stroke="{style["grid"]}" stroke-opacity="{opacity:.3f}"/>')
            parts.append(f'<line x1="0" y1="{y:.2f}" x2="{canvas_width:.2f}" y2="{y:.2f}" stroke="{style["grid"]}" stroke-opacity="{opacity:.3f}"/>')
    elif pattern == "dot_grid":
        for row in range(1, density + 1):
            for column in range(1, density + 1):
                cx = column * canvas_width / (density + 1)
                cy = row * canvas_height / (density + 1)
                parts.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="1.8" fill="{style["grid"]}" fill-opacity="{opacity:.3f}"/>')
    elif pattern == "contour_lines":
        for index in range(density):
            inset = 20 + index * 18
            parts.append(f'<ellipse cx="{canvas_width * 0.88:.2f}" cy="{canvas_height * 0.08:.2f}" rx="{100 + inset:.2f}" ry="{55 + inset * 0.55:.2f}" fill="none" stroke="{style["grid"]}" stroke-opacity="{opacity:.3f}"/>')
    elif pattern == "diagonal_rules":
        spacing = canvas_width / density
        for index in range(-density, density * 2):
            offset = index * spacing
            parts.append(f'<line x1="{offset:.2f}" y1="0" x2="{offset + canvas_height:.2f}" y2="{canvas_height:.2f}" stroke="{style["grid"]}" stroke-opacity="{opacity:.3f}"/>')
    parts.extend(
        render_model_element(element, style, canvas)
        for element in style["decorative_elements"]
    )
    parts.append(render_anchored_icon(style, "page_top_right", canvas))
    parts.append("</g>")
    return "".join(parts)


def render_generated_slot_image(
    generated_image: dict[str, Any],
    canvas: dict[str, Any],
) -> str:
    """Clip OpenAI raster artwork to its original mutable LayoutBank image slot."""

    contract = generated_image.get("contract") or {}
    image_bytes = generated_image.get("image_bytes")
    slot = contract.get("slot") or {}
    bbox = slot.get("render_bbox_norm") or slot.get("bbox_norm") or {}
    if contract.get("status") != "generated" or not image_bytes or not bbox:
        return ""
    box = pixel_box(bbox, canvas)
    image_hash = str(contract.get("image_sha256") or "")
    clip_id = f"generated-layout-image-clip-{image_hash[:12]}"
    encoded = base64.b64encode(image_bytes).decode("ascii")
    radius = min(8.0, box["width"] * 0.01, box["height"] * 0.02)
    return (
        '<g id="generated-layout-image-layer" data-authority="mutable-decoration" '
        'aria-hidden="true">'
        f'<defs><clipPath id="{clip_id}"><rect x="{box["x"]:.2f}" '
        f'y="{box["y"]:.2f}" width="{box["width"]:.2f}" '
        f'height="{box["height"]:.2f}" rx="{radius:.2f}"/></clipPath></defs>'
        f'<image data-generated-asset="layoutbank-image-slot" x="{box["x"]:.2f}" '
        f'y="{box["y"]:.2f}" width="{box["width"]:.2f}" '
        f'height="{box["height"]:.2f}" preserveAspectRatio="xMidYMid slice" '
        f'clip-path="url(#{clip_id})" href="data:image/png;base64,{encoded}"/>'
        "</g>"
    )


def payload_text(binding: dict[str, Any]) -> str:
    payload = binding.get("content_payload")
    if isinstance(payload, str):
        return payload
    if payload is None:
        return str(binding.get("content_summary") or "")
    return str(binding.get("content_summary") or json.dumps(payload, ensure_ascii=False))


def render_headline(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    text = payload_text(binding)
    treatment = style.get("headline_scale", "editorial")
    scale_cap = {
        "poster": 108.0,
        "editorial": 92.0,
        "compact": 68.0,
        "masthead": 128.0,
    }.get(
        treatment,
        82.0,
    )
    horizontal_padding = min(34.0, max(12.0, box["width"] * 0.035))
    organic_editorial = (
        style.get("visual_language") == "editorial"
        and style.get("panel_silhouette") == "organic"
    )
    vertical_padding = min(
        32.0,
        max(6.0, box["height"] * (0.045 if organic_editorial else 0.08)),
    )
    text_width = max(20.0, box["width"] - horizontal_padding * 2)
    text_height_limit = max(20.0, box["height"] - vertical_padding * 2)
    headline_min_size = min(22.0, max(15.0, box["height"] * 0.10))
    headline_width_safety_factor = (
        1.23
        if "georgia" in str(style.get("headline_font_family") or "").casefold()
        and int(style.get("headline_weight") or 400) >= 600
        else 1.08
    )
    lines, font_size, overflow = fit_text(
        text,
        width=text_width,
        height=text_height_limit,
        max_size=min(
            scale_cap,
            max(30.0, box["height"] * (0.58 if organic_editorial else 0.48)),
        ),
        min_size=headline_min_size,
        line_height=1.06,
        width_safety_factor=headline_width_safety_factor,
    )
    preferred_line_count = None
    if organic_editorial and box["width"] >= box["height"] * 1.45 and len(lines) > 2:
        candidate_size = font_size - 0.5
        while candidate_size >= headline_min_size:
            max_chars = max(8, int(text_width / max(1.0, candidate_size * 0.56)))
            candidate_lines = wrap_text(text, max_chars)
            candidate_height = len(candidate_lines) * candidate_size * 1.06
            candidate_width_fits = all(
                estimated_text_width(
                    line,
                    candidate_size,
                    safety_factor=headline_width_safety_factor,
                )
                <= text_width + 1e-6
                for line in candidate_lines
            )
            if (
                len(candidate_lines) <= 2
                and candidate_height <= text_height_limit
                and candidate_width_fits
            ):
                lines = candidate_lines
                font_size = candidate_size
                overflow = False
                preferred_line_count = 2
                break
            candidate_size -= 0.5
    text_height = len(lines) * font_size * 1.06
    editorial = style.get("visual_language") == "editorial"
    y = (
        box["y"] + vertical_padding + font_size
        if editorial
        else box["y"]
        + max(vertical_padding, (box["height"] - text_height) / 2)
        + font_size
    )
    rule_width = min(5.0, max(2.0, box["height"] * 0.035))
    if organic_editorial:
        flourish_y = box["y"] + box["height"] - max(3.0, rule_width)
        flourish_start = box["x"] + horizontal_padding
        flourish_end = box["x"] + box["width"] - horizontal_padding
        flourish = (
            f'<path data-authority="mutable-decoration" '
            f'data-editorial-accent="organic-underline" '
            f'd="M {flourish_start:.2f} {flourish_y:.2f} '
            f'C {flourish_start + box["width"] * 0.22:.2f} {flourish_y - 18:.2f}, '
            f'{flourish_start + box["width"] * 0.54:.2f} {flourish_y + 14:.2f}, '
            f'{flourish_end:.2f} {flourish_y - 7:.2f}" fill="none" '
            f'stroke="{style["accent"]}" stroke-width="{rule_width:.2f}" '
            f'stroke-linecap="round"/>'
            f'<path data-authority="mutable-decoration" '
            f'd="M {flourish_end - 22:.2f} {flourish_y - 5:.2f} '
            f'C {flourish_end - 12:.2f} {flourish_y - 24:.2f}, '
            f'{flourish_end + 4:.2f} {flourish_y - 23:.2f}, '
            f'{flourish_end - 2:.2f} {flourish_y - 8:.2f} Z" '
            f'fill="{style["accent"]}" fill-opacity="0.82"/>'
        )
    else:
        flourish = (
            f'<line data-authority="mutable-decoration" data-editorial-accent="masthead" '
            f'x1="{box["x"] + horizontal_padding:.2f}" y1="{box["y"]:.2f}" '
            f'x2="{box["x"] + horizontal_padding + min(92.0, box["width"] * 0.18):.2f}" '
            f'y2="{box["y"]:.2f}" stroke="{style["accent_2"]}" stroke-width="{rule_width:.2f}"/>'
            if editorial
            else f'<line data-authority="mutable-decoration" x1="{box["x"]:.2f}" y1="{box["y"] + box["height"] - rule_width:.2f}" x2="{box["x"] + box["width"]:.2f}" y2="{box["y"] + box["height"] - rule_width:.2f}" stroke="{style["accent"]}" stroke-width="{rule_width:.2f}"/>'
        )
    parts = [
        f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" '
        f'data-authority="verified-narrative" data-narrative-authority="{escape(str(binding.get("narrative_authority") or "verified_narrative_plan"))}">',
        flourish,
        text_lines_svg(lines, x=box["x"] + horizontal_padding, y=y, font_size=font_size, fill=style.get("display_text", style["ink"]), weight=style["headline_weight"], line_height=1.06, font_family=style["headline_font_family"]),
        "</g>",
    ]
    return "".join(parts), {
        "binding_id": binding.get("binding_id"),
        "font_size": font_size,
        "line_count": len(lines),
        "overflow": overflow,
        "presentation": treatment,
        "headline_cap": scale_cap,
        "preferred_line_count": preferred_line_count,
    }


def render_kpi(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
    canvas: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    payload = binding.get("content_payload") or {}
    treatment = style.get("kpi_treatment", "open_number")
    label = str(payload.get("label") or binding.get("content_summary") or "Key value") if isinstance(payload, dict) else payload_text(binding)
    value = payload.get("value") if isinstance(payload, dict) else None
    unit = str(payload.get("unit") or "") if isinstance(payload, dict) else ""
    if not isinstance(payload, dict) or value is None:
        return (
            f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" '
            'data-authority="renderer-safety" '
            'data-kpi-status="omitted-unbound"></g>',
            {
                "binding_id": binding.get("binding_id"),
                "font_size": 0.0,
                "line_count": 0,
                "overflow": False,
                "presentation": "omitted_unbound_kpi",
                "immutable_value": None,
                "immutable_unit": None,
            },
        )
    value_text = format_number(value) if value is not None else ""
    display_unit = unit if unit.lower() not in {"record", "records"} else ""
    if display_unit:
        value_text = f"{value_text} {display_unit}".strip()
    if treatment in {"editorial_statement", "pill_statement"}:
        pill = treatment == "pill_statement"
        horizontal_inset = min(34.0, max(12.0, box["width"] * 0.045)) if pill else 8.0
        preferred_value_size = min(
            78.0 if pill else 72.0,
            max(34.0, box["height"] * 0.48),
        )
        available_width = max(20.0, box["width"] - horizontal_inset * 2)
        value_area_width = max(40.0, available_width * (0.50 if pill else 0.46))
        value_size, value_overflow = fit_single_line_size(
            value_text,
            width=value_area_width,
            max_size=preferred_value_size,
            min_size=18.0,
        )
        value_width = estimated_text_width(value_text, value_size)
        statement_gap = 42.0 if pill else 20.0
        label_width = max(
            20.0,
            available_width - value_width - statement_gap,
        )
        label_lines, label_size, label_overflow = fit_text(
            label,
            width=label_width,
            height=max(22.0, box["height"] * 0.72),
            max_size=min(26.0 if pill else 24.0, max(15.0, box["height"] * 0.22)),
            min_size=11.0,
            line_height=1.08,
        )
        if pill and len(label_lines) > 1:
            candidate_size = label_size - 0.5
            while candidate_size >= 11.0:
                max_chars = max(8, int(label_width / max(1.0, candidate_size * 0.56)))
                candidate_lines = wrap_text(label, max_chars)
                if (
                    len(candidate_lines) == 1
                    and estimated_text_width(candidate_lines[0], candidate_size)
                    <= label_width + 1e-6
                ):
                    label_lines = candidate_lines
                    label_size = candidate_size
                    label_overflow = False
                    break
                candidate_size -= 0.5
        baseline = box["y"] + box["height"] * 0.58
        label_x = box["x"] + horizontal_inset + value_width + statement_gap
        surface = (
            panel_surface_svg(
                x=box["x"],
                y=box["y"],
                width=box["width"],
                height=box["height"],
                fill=style["surface"],
                stroke=style["line"],
                stroke_width=max(0.8, min(1.6, style["panel_border_width"] or 1.0)),
                style=style,
                label=f"{binding.get('binding_id')}:kpi-pill",
                silhouette="pill",
                opacity=0.96,
            )
            if pill and not style.get("_suppress_kpi_surface")
            else ""
        )
        divider = (
            f'<line data-authority="mutable-decoration" x1="{label_x - 20:.2f}" '
            f'y1="{box["y"] + box["height"] * 0.23:.2f}" x2="{label_x - 20:.2f}" '
            f'y2="{box["y"] + box["height"] * 0.76:.2f}" stroke="{style["line"]}" '
            f'stroke-width="1.4"/>'
            if pill
            else ""
        )
        parts = [
            f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" '
            'data-authority="verified-narrative-with-immutable-value" '
            f'data-editorial-treatment="{"pill-statement" if pill else "statement"}">',
            surface,
            divider,
            f'<g data-authority="immutable-data" data-immutable-value="{escape(str(value))}" '
            f'data-immutable-unit="{escape(unit)}">',
            text_lines_svg(
                [value_text],
                x=box["x"] + horizontal_inset,
                y=baseline,
                font_size=value_size,
                fill=style["accent"],
                weight=style["headline_weight"],
                font_family=style["headline_font_family"],
            ),
            "</g>",
            '<g data-authority="verified-narrative">',
            text_lines_svg(
                label_lines,
                x=label_x,
                y=baseline - label_size * 0.1,
                font_size=label_size,
                fill=style["muted"],
                weight=style["body_weight"],
                line_height=1.08,
                font_family=style["body_font_family"],
            ),
            "</g>",
            "</g>",
        ]
        return "".join(parts), {
            "binding_id": binding.get("binding_id"),
            "font_size": value_size,
            "line_count": 1 + len(label_lines),
            "overflow": value_overflow or label_overflow or label_width < 40.0,
            "presentation": treatment,
            "immutable_value": value,
            "immutable_unit": unit or None,
            "display_unit": display_unit or None,
            "label_authority": binding.get("narrative_authority")
            or "verified_narrative_plan",
        }
    decoration: list[str] = []
    if treatment == "accent_rail":
        decoration.append(
            f'<line data-authority="mutable-decoration" x1="{box["x"] + 4:.2f}" '
            f'y1="{box["y"]:.2f}" x2="{box["x"] + 4:.2f}" '
            f'y2="{box["y"] + box["height"]:.2f}" stroke="{style["accent"]}" stroke-width="8"/>'
        )
    elif treatment == "split_label":
        decoration.append(
            f'<line data-authority="mutable-decoration" x1="{box["x"]:.2f}" '
            f'y1="{box["y"] + box["height"]:.2f}" x2="{box["x"] + box["width"]:.2f}" '
            f'y2="{box["y"] + box["height"]:.2f}" stroke="{style["accent"]}" stroke-width="3"/>'
        )
    value_color = style["accent"] if treatment in {"open_number", "split_label"} else style["ink"]
    shallow_wide = box["height"] < 100 and box["width"] > box["height"] * 4
    if shallow_wide:
        value_size = min(42.0, max(20.0, box["height"] * 0.52))
        value_width = max(90.0, len(value_text) * value_size * 0.64)
        label_width = max(80.0, box["width"] - value_width - 100.0)
        label_lines, label_size, label_overflow = fit_text(
            label,
            width=label_width,
            height=max(12.0, box["height"] - 12.0),
            max_size=min(18.0, box["height"] * 0.30),
            min_size=9.0,
            line_height=1.05,
        )
        baseline = box["y"] + box["height"] / 2 + value_size * 0.34
        parts = [
            f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" data-authority="verified-narrative-with-immutable-value">',
            *decoration,
            render_anchored_icon(style, "kpi_watermark", canvas, box),
            f'<g data-authority="immutable-data" data-immutable-value="{escape(str(value))}" data-immutable-unit="{escape(unit)}">',
            text_lines_svg([value_text], x=box["x"] + 22, y=baseline, font_size=value_size, fill=value_color, weight=style["headline_weight"], font_family=style["headline_font_family"]),
            "</g>",
            '<g data-authority="verified-narrative">',
            text_lines_svg(label_lines, x=box["x"] + 36 + value_width, y=baseline - value_size * 0.04, font_size=label_size, fill=style["muted"], weight=style["body_weight"], line_height=1.05, font_family=style["body_font_family"]),
            "</g>",
            "</g>",
        ]
        return "".join(parts), {
            "binding_id": binding.get("binding_id"),
            "font_size": value_size,
            "line_count": 1 + len(label_lines),
            "overflow": label_overflow,
            "presentation": f"{treatment}_shallow_slot",
            "immutable_value": value,
            "immutable_unit": unit or None,
            "display_unit": display_unit or None,
            "label_authority": binding.get("narrative_authority") or "verified_narrative_plan",
        }

    label_lines, label_size, label_overflow = fit_text(
        label,
        width=box["width"] - 42,
        height=max(24, box["height"] * 0.34),
        max_size=20,
        min_size=13,
        line_height=1.08,
    )
    value_size = max(28, min(58, box["height"] * 0.42, box["width"] / max(4, len(value_text) * 0.65)))
    parts = [
        f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" data-authority="verified-narrative-with-immutable-value">',
        *decoration,
        render_anchored_icon(style, "kpi_watermark", canvas, box),
        '<g data-authority="verified-narrative">',
        text_lines_svg(label_lines, x=box["x"] + 27, y=box["y"] + 28, font_size=label_size, fill=style["muted"], weight=style["body_weight"], line_height=1.08, font_family=style["body_font_family"]),
        "</g>",
        f'<g data-authority="immutable-data" data-immutable-value="{escape(str(value))}" data-immutable-unit="{escape(unit)}">',
        text_lines_svg([value_text], x=box["x"] + 27, y=box["y"] + box["height"] - 22, font_size=value_size, fill=value_color, weight=style["headline_weight"], font_family=style["headline_font_family"]),
        "</g>",
        "</g>",
    ]
    return "".join(parts), {
        "binding_id": binding.get("binding_id"),
        "font_size": value_size,
        "line_count": 1 + len(label_lines),
        "overflow": label_overflow,
        "presentation": treatment,
        "immutable_value": value,
        "immutable_unit": unit or None,
        "display_unit": display_unit or None,
        "label_authority": binding.get("narrative_authority") or "verified_narrative_plan",
    }


def render_checklist(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
    canvas: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    payload = binding.get("content_payload") or []
    treatment = style.get("action_treatment", "open_checks")
    items = [str(item) for item in payload] if isinstance(payload, list) else [payload_text(binding)]
    heading = str(binding.get("heading") or "Recommended actions")
    show_heading = not bool(binding.get("hide_role_heading"))
    padding_scale = 0.68 if binding.get("compact_padding") else 1.0
    if treatment == "paper_notes":
        compact_paper_notes = box["height"] < 220.0
        inset_x = min(54.0, max(24.0, box["width"] * (0.055 if compact_paper_notes else 0.075)))
        inset_top = (
            min(16.0, max(9.0, box["height"] * 0.065))
            if compact_paper_notes
            else min(42.0, max(18.0, box["height"] * 0.075))
        )
        inset_bottom = 8.0 if compact_paper_notes else min(38.0, max(16.0, box["height"] * 0.06))
        header_size = (
            min(18.0, max(14.0, box["height"] * 0.1))
            if compact_paper_notes
            else min(28.0, max(16.0, box["height"] * 0.105))
        )
        marker_column = min(42.0, max(28.0, box["width"] * 0.065))
        heading_gap = 14.0 if compact_paper_notes else 28.0
        item_gap = 5.0 if compact_paper_notes else 10.0
        inset_x *= padding_scale
        inset_top *= padding_scale
        inset_bottom *= padding_scale
        heading_gap *= padding_scale
        if not show_heading:
            header_size = 0.0
            heading_gap = 0.0
        content_top = inset_top + header_size + heading_gap
        available_height = max(20.0, box["height"] - content_top - inset_bottom)
        wrapped, font_size, overflow = fit_list_text(
            items,
            width=max(40.0, box["width"] - inset_x * 2 - marker_column),
            height=available_height,
            max_size=min(20.0, max(12.0, available_height / max(2.5, len(items) * 1.45))),
            min_size=9.0,
            line_height=1.18,
            item_gap=item_gap,
        )
        heading_y = box["y"] + inset_top + header_size
        cursor_y = box["y"] + content_top + font_size
        marker_size = min(16.0, max(9.0, font_size * 0.9))
        marker_ink = readable_text_color(style["accent"], style)
        parts = [
            f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" '
            'data-authority="immutable-content" data-editorial-treatment="paper-notes">',
        ]
        if show_heading:
            parts.extend([
                text_lines_svg(
                [heading],
                x=box["x"] + inset_x,
                y=heading_y,
                font_size=header_size,
                fill=style.get("display_text", style["ink"]),
                weight=style["headline_weight"],
                font_family=style["headline_font_family"],
                ),
                (
                f'<path data-authority="mutable-decoration" '
                f'd="M {box["x"] + inset_x:.2f} {heading_y + 12:.2f} '
                f'C {box["x"] + inset_x + 30:.2f} {heading_y + 7:.2f}, '
                f'{box["x"] + inset_x + 62:.2f} {heading_y + 17:.2f}, '
                f'{box["x"] + inset_x + 92:.2f} {heading_y + 10:.2f}" '
                f'fill="none" stroke="{style["accent"]}" stroke-width="2.2" '
                f'stroke-linecap="round"/>'
                ),
            ])
        for lines in wrapped:
            marker_x = box["x"] + inset_x
            marker_y = cursor_y - marker_size * 0.82
            parts.append(
                f'<rect data-authority="mutable-decoration" x="{marker_x:.2f}" '
                f'y="{marker_y:.2f}" width="{marker_size:.2f}" height="{marker_size:.2f}" '
                f'rx="{marker_size * 0.24:.2f}" fill="{style["accent"]}"/>'
            )
            parts.append(
                f'<path data-authority="mutable-decoration" '
                f'd="M {marker_x + marker_size * 0.23:.2f} {marker_y + marker_size * 0.54:.2f} '
                f'l {marker_size * 0.22:.2f} {marker_size * 0.22:.2f} '
                f'l {marker_size * 0.38:.2f} {-marker_size * 0.48:.2f}" fill="none" '
                f'stroke="{marker_ink}" stroke-width="{max(1.2, marker_size * 0.14):.2f}" '
                f'stroke-linecap="round"/>'
            )
            parts.append(
                text_lines_svg(
                    lines,
                    x=box["x"] + inset_x + marker_column,
                    y=cursor_y,
                    font_size=font_size,
                    fill=style.get("body_text", style["ink"]),
                    weight=style["body_weight"],
                    line_height=1.18,
                    font_family=style["body_font_family"],
                )
            )
            cursor_y += len(lines) * font_size * 1.18 + item_gap
        parts.append("</g>")
        return "".join(parts), {
            "binding_id": binding.get("binding_id"),
            "font_size": font_size,
            "line_count": sum(len(lines) for lines in wrapped),
            "overflow": overflow,
            "presentation": treatment,
        }
    if treatment == "editorial_notes":
        expansive = box["height"] >= 280.0 and box["width"] >= 360.0
        inset_x = (
            min(42.0, max(24.0, box["width"] * 0.045)) if expansive else 0.0
        )
        top_padding = (
            min(30.0, max(16.0, box["height"] * 0.05))
            if expansive
            else min(12.0, max(5.0, box["height"] * 0.05))
        )
        header_size = (
            min(30.0, max(20.0, box["height"] * 0.065))
            if expansive
            else min(16.0, max(10.0, box["height"] * 0.1))
        )
        top_padding *= padding_scale
        if not show_heading:
            header_size = 0.0
        heading_gap = 18.0 if show_heading else 0.0
        bottom_padding = 24.0 if expansive else 16.0
        available_height = max(
            20.0,
            box["height"]
            - header_size
            - top_padding
            - heading_gap
            - bottom_padding,
        )
        maximum_size = 42.0 if expansive else 17.0
        wrapped, font_size, overflow = fit_list_text(
            items,
            width=max(40.0, box["width"] - inset_x * 2 - 36.0),
            height=available_height,
            max_size=min(
                maximum_size,
                max(
                    11.0,
                    available_height
                    / max(2.0, len(items) * (1.1 if expansive else 1.25)),
                ),
            ),
            min_size=9.0,
            line_height=1.16,
            item_gap=12.0 if expansive else 7.0,
        )
        cursor_y = (
            box["y"] + top_padding + header_size + heading_gap + font_size
        )
        parts = [
            f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" '
            'data-authority="immutable-content" data-editorial-treatment="notes">',
        ]
        if show_heading:
            parts.append(text_lines_svg(
                [heading],
                x=box["x"] + inset_x,
                y=box["y"] + top_padding + header_size,
                font_size=header_size,
                fill=style["accent_2"],
                weight=style["headline_weight"],
                font_family=style["headline_font_family"],
            ))
        for lines in wrapped:
            marker_y = cursor_y - font_size * 0.35
            parts.append(
                f'<line data-authority="mutable-decoration" x1="{box["x"] + inset_x:.2f}" '
                f'y1="{marker_y:.2f}" x2="{box["x"] + inset_x + 13:.2f}" y2="{marker_y:.2f}" '
                f'stroke="{style["accent"]}" stroke-width="2"/>'
            )
            parts.append(
                text_lines_svg(
                    lines,
                    x=box["x"] + inset_x + 22,
                    y=cursor_y,
                    font_size=font_size,
                fill=style.get("body_text", style["muted"]),
                    weight=style["body_weight"],
                    line_height=1.16,
                    font_family=style["body_font_family"],
                )
            )
            cursor_y += len(lines) * font_size * 1.16 + (
                12.0 if expansive else 7.0
            )
        parts.append("</g>")
        return "".join(parts), {
            "binding_id": binding.get("binding_id"),
            "font_size": font_size,
            "line_count": sum(len(lines) for lines in wrapped),
            "overflow": overflow,
            "presentation": treatment,
        }
    compact = box["height"] < 150
    header_size = min(20.0, max(11.0, box["height"] * (0.15 if compact else 0.12)))
    top_padding = min(14.0, max(5.0, box["height"] * 0.06))
    header_gap = min(16.0, max(6.0, box["height"] * 0.06))
    top_padding *= padding_scale
    header_gap *= padding_scale
    if not show_heading:
        header_size = 0.0
        header_gap = 0.0
    content_top = top_padding + header_size + header_gap
    bottom_padding = min(14.0, max(5.0, box["height"] * 0.05))
    available_height = max(1.0, box["height"] - content_top - bottom_padding)
    marker_column = min(48.0, max(28.0, box["width"] * 0.075))
    content_width = max(40.0, box["width"] - marker_column - 22.0)
    item_gap = min(13.0, max(3.0, box["height"] * 0.035))
    wrapped, font_size, overflow = fit_list_text(
        items,
        width=content_width,
        height=available_height,
        max_size=min(22.0, max(11.0, available_height / max(2.5, len(items) * 1.4))),
        min_size=8.0 if compact else 10.0,
        line_height=1.16 if compact else 1.22,
        item_gap=item_gap,
    )
    total_lines = sum(len(lines) for lines in wrapped)
    line_height_ratio = 1.16 if compact else 1.22
    line_height = font_size * line_height_ratio
    parts = [
        f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" data-authority="immutable-content">',
        render_anchored_icon(style, "actions_watermark", canvas, box),
    ]
    if show_heading:
        parts.append(
            text_lines_svg([heading], x=box["x"] + 16, y=box["y"] + top_padding + header_size, font_size=header_size, fill=style.get("display_text", style["ink"]), weight=style["headline_weight"], font_family=style["headline_font_family"])
        )
    if treatment == "accent_rail":
        parts.append(
            f'<line data-authority="mutable-decoration" x1="{box["x"] + 3:.2f}" '
            f'y1="{box["y"]:.2f}" x2="{box["x"] + 3:.2f}" '
            f'y2="{box["y"] + box["height"]:.2f}" stroke="{style["accent_2"]}" stroke-width="6"/>'
        )
    cursor_y = box["y"] + content_top + font_size
    marker_size = min(13.0, max(7.0, font_size * 0.88))
    for item_index, lines in enumerate(wrapped, start=1):
        marker_x = box["x"] + 17
        marker_y = cursor_y - marker_size * 0.82
        marker_ink = readable_text_color(style["accent"], style)
        if treatment == "numbered_steps":
            radius = marker_size * 0.62
            center_x = marker_x + radius
            center_y = marker_y + radius
            parts.append(
                f'<circle data-authority="mutable-decoration" cx="{center_x:.2f}" cy="{center_y:.2f}" '
                f'r="{radius:.2f}" fill="{style["accent"]}"/>'
            )
            parts.append(
                text_lines_svg(
                    [str(item_index)],
                    x=center_x,
                    y=center_y + marker_size * 0.34,
                    font_size=max(7.0, marker_size * 0.82),
                    fill=marker_ink,
                    weight=style["headline_weight"],
                    anchor="middle",
                    font_family=style["body_font_family"],
                )
            )
        elif treatment == "accent_rail":
            parts.append(
                f'<circle data-authority="mutable-decoration" cx="{marker_x + marker_size / 2:.2f}" '
                f'cy="{marker_y + marker_size / 2:.2f}" r="{marker_size * 0.28:.2f}" fill="{style["accent_2"]}"/>'
            )
        else:
            parts.append(f'<rect data-authority="mutable-decoration" x="{marker_x:.2f}" y="{marker_y:.2f}" width="{marker_size:.2f}" height="{marker_size:.2f}" rx="2" fill="{style["accent"]}"/>')
            parts.append(f'<path data-authority="mutable-decoration" d="M {marker_x + marker_size * 0.24:.2f} {marker_y + marker_size * 0.54:.2f} l {marker_size * 0.22:.2f} {marker_size * 0.22:.2f} l {marker_size * 0.38:.2f} {-marker_size * 0.48:.2f}" fill="none" stroke="{marker_ink}" stroke-width="{max(1.2, marker_size * 0.14):.2f}" stroke-linecap="round"/>')
        parts.append(text_lines_svg(lines, x=box["x"] + marker_column, y=cursor_y, font_size=font_size, fill=style.get("body_text", style["ink"]), weight=style["body_weight"], line_height=line_height_ratio, font_family=style["body_font_family"]))
        cursor_y += len(lines) * line_height + item_gap
    parts.append("</g>")
    return "".join(parts), {
        "binding_id": binding.get("binding_id"),
        "font_size": font_size,
        "line_count": total_lines,
        "overflow": overflow,
        "presentation": treatment,
    }


def deduplicate_default_action_headings(
    bindings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Show each repeated action heading only once per infographic."""

    output = deepcopy(bindings)
    seen_headings: set[str] = set()
    for binding in sorted(
        output,
        key=lambda item: item.get("story_order_index", 0),
    ):
        if str(binding.get("block_type") or "") not in {
            "checklist",
            "action_text",
        }:
            continue
        heading = str(binding.get("heading") or "Recommended actions").strip()
        if binding.get("hide_role_heading"):
            continue
        normalized_heading = heading.casefold()
        if normalized_heading in seen_headings:
            binding["hide_role_heading"] = True
            binding["heading_deduplication"] = (
                "renderer_repeated_heading_hidden_after_first_action_region"
            )
        else:
            seen_headings.add(normalized_heading)
    return output


def render_annotation(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    text = payload_text(binding)
    treatment = style.get("context_treatment", "open_callout")
    if treatment == "editorial_caption":
        left_padding = 18.0
        lines, size, overflow = fit_text(
            text,
            width=box["width"] - left_padding - 12,
            height=box["height"] - 20,
            max_size=25,
            min_size=13,
            line_height=1.18,
        )
        parts = [
            f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" '
            'data-authority="immutable-content" data-editorial-treatment="caption">',
            f'<line data-authority="mutable-decoration" x1="{box["x"]:.2f}" '
            f'y1="{box["y"] + 2:.2f}" x2="{box["x"]:.2f}" '
            f'y2="{box["y"] + min(box["height"], 76.0):.2f}" '
            f'stroke="{style["accent_3"]}" stroke-width="4"/>',
            text_lines_svg(
                lines,
                x=box["x"] + left_padding,
                y=box["y"] + 9 + size,
                font_size=size,
                fill=style.get("body_text", style["ink"]),
                weight=style["body_weight"],
                line_height=1.18,
                font_family=style["body_font_family"],
            ),
            "</g>",
        ]
        return "".join(parts), {
            "binding_id": binding.get("binding_id"),
            "font_size": size,
            "line_count": len(lines),
            "overflow": overflow,
            "presentation": treatment,
        }
    left_padding = 31.0 if treatment == "accent_rail" else 22.0
    lines, size, overflow = fit_text(text, width=box["width"] - left_padding - 18, height=box["height"] - 24, max_size=30, min_size=15, line_height=1.12)
    parts = [
        f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" data-authority="immutable-content">',
        text_lines_svg(lines, x=box["x"] + left_padding, y=box["y"] + 12 + size, font_size=size, fill=style.get("body_text", style["ink"]), weight=style["headline_weight"], line_height=1.12, font_family=style["body_font_family"]),
        "</g>",
    ]
    if treatment == "accent_rail":
        parts.insert(
            1,
            f'<line data-authority="mutable-decoration" x1="{box["x"] + 5:.2f}" y1="{box["y"]:.2f}" '
            f'x2="{box["x"] + 5:.2f}" y2="{box["y"] + box["height"]:.2f}" stroke="{style["accent_3"]}" stroke-width="9"/>',
        )
    elif treatment == "highlight_rule":
        parts.insert(
            1,
            f'<line data-authority="mutable-decoration" x1="{box["x"]:.2f}" y1="{box["y"]:.2f}" '
            f'x2="{box["x"] + box["width"]:.2f}" y2="{box["y"]:.2f}" stroke="{style["accent_3"]}" stroke-width="4"/>',
        )
    else:
        parts.insert(
            1,
            f'<circle data-authority="mutable-decoration" cx="{box["x"] + 6:.2f}" cy="{box["y"] + 18:.2f}" r="6" fill="{style["accent_3"]}"/>',
        )
    return "".join(parts), {
        "binding_id": binding.get("binding_id"),
        "font_size": size,
        "line_count": len(lines),
        "overflow": overflow,
        "presentation": treatment,
    }


def render_threshold_scale(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    payload = binding.get("content_payload") or {}
    if not isinstance(payload, dict) or payload.get("official") is not True:
        raise Phase4InputError("A threshold scale requires official immutable threshold data.")
    try:
        current = float(payload.get("current_value"))
    except (TypeError, ValueError) as exc:
        raise Phase4InputError("A threshold scale requires an immutable current value.") from exc
    thresholds = []
    for item in payload.get("thresholds") or []:
        if not isinstance(item, dict) or item.get("provenance") != "noaa_nwps_official":
            continue
        try:
            value = float(item.get("value"))
        except (TypeError, ValueError):
            continue
        thresholds.append({**item, "value": value})
    if not thresholds:
        raise Phase4InputError("A threshold scale cannot render estimated or missing thresholds.")

    unit = str(payload.get("unit") or "ft")
    values = [current, *[item["value"] for item in thresholds]]
    scale_min = min(0.0, min(values))
    scale_max = max(values)
    span = max(1.0, scale_max - scale_min)
    scale_max += span * 0.08
    left = box["x"] + max(24.0, box["width"] * 0.055)
    right = box["x"] + box["width"] - max(24.0, box["width"] * 0.055)
    axis_y = box["y"] + box["height"] * 0.53

    def x_position(value: float) -> float:
        return left + ((value - scale_min) / max(1e-9, scale_max - scale_min)) * (right - left)

    tokens = chart_style_tokens(style)
    axis_color, axis_weight, axis_width = axis_presentation(style)
    label_scale, value_label_weight = value_label_presentation(style)
    title_size = min(20.0, max(12.0, box["height"] * 0.12))
    label_size = min(14.0, max(9.0, box["height"] * 0.075)) * label_scale
    parts = [
        f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" data-authority="immutable-content" data-chart="official-threshold-scale">',
        text_lines_svg(
            ["Official flood thresholds"],
            x=box["x"] + 4,
            y=box["y"] + title_size,
            font_size=title_size,
            fill=style.get("display_text", style["ink"]),
            weight=style["headline_weight"],
            font_family=style["font_family"],
        ),
        f'<line data-chart-style="threshold-{tokens["line_weight"]}" '
        f'x1="{left:.2f}" y1="{axis_y:.2f}" x2="{right:.2f}" y2="{axis_y:.2f}" '
        f'stroke="{style["line"]}" stroke-opacity="{float(tokens["mark_opacity"]):.2f}" '
        f'stroke-width="{max(2.0, line_stroke_width(style)):.2f}" stroke-linecap="round"/>',
    ]
    for index, threshold in enumerate(sorted(thresholds, key=lambda item: item["value"])):
        x = x_position(threshold["value"])
        color = style["chart_colors"][(index + 1) % len(style["chart_colors"])]
        parts.append(
            f'<line x1="{x:.2f}" y1="{axis_y - 13:.2f}" x2="{x:.2f}" y2="{axis_y + 13:.2f}" '
            f'stroke="{color}" stroke-opacity="{float(tokens["mark_opacity"]):.2f}" '
            f'stroke-width="{max(2.0, line_stroke_width(style)):.2f}"/>'
        )
        category = str(threshold.get("category") or "threshold").title()
        label = f"{category} {format_number(threshold['value'])} {unit}"
        label_y = axis_y - 19 if index % 2 == 0 else axis_y + 31
        parts.append(
            text_lines_svg(
                [label],
                x=x,
                y=label_y,
                font_size=label_size,
                fill=axis_color,
                weight=axis_weight,
                anchor="middle",
                font_family=style["font_family"],
            )
        )

    current_x = x_position(current)
    current_color = style["accent_3"]
    marker = max(7.0, label_size * 0.72) * marker_scale(style)
    parts.append(
        f'<path d="M {current_x:.2f} {axis_y - marker - 4:.2f} '
        f'l {-marker:.2f} {-marker:.2f} h {marker * 2:.2f} z" fill="{current_color}" '
        f'fill-opacity="{float(tokens["mark_opacity"]):.2f}"/>'
    )
    current_label = f"{payload.get('current_label') or 'Observed'} {format_number(current)} {unit}"
    parts.append(
        text_lines_svg(
            [current_label],
            x=current_x,
            y=axis_y - marker * 2 - 8,
            font_size=label_size,
            fill=current_color,
            weight=value_label_weight,
            anchor="middle",
            font_family=style["font_family"],
        )
    )

    caption = str(payload.get("caption") or "").strip()
    overflow = False
    caption_lines: list[str] = []
    caption_size = label_size
    if caption:
        caption_top = axis_y + 42
        caption_lines, caption_size, overflow = fit_text(
            caption,
            width=max(20.0, box["width"] - 20),
            height=max(12.0, box["y"] + box["height"] - caption_top),
            max_size=min(18.0, label_size + 3),
            min_size=9.0,
            line_height=1.1,
        )
        parts.append(
            text_lines_svg(
                caption_lines,
                x=box["x"] + 4,
                y=caption_top + caption_size,
                font_size=caption_size,
                fill=style.get("body_text", style["ink"]),
                weight=style["body_weight"],
                line_height=1.1,
                font_family=style["font_family"],
            )
        )
    parts.append("</g>")
    return "".join(parts), {
        "binding_id": binding.get("binding_id"),
        "font_size": max(title_size, label_size, caption_size),
        "line_count": 2 + len(thresholds) + len(caption_lines),
        "overflow": overflow,
        "presentation": "official_threshold_scale",
        "renderer": "official_threshold_scale",
        "record_count": 1,
        "threshold_count": len(thresholds),
        "threshold_provenance": "noaa_nwps_official",
        "style_tokens": chart_style_audit(style),
        "encoding_semantics": {
            "title": "Official flood thresholds",
            "mark": "The triangle marks the retrieved current value; vertical ticks mark official NOAA NWPS thresholds.",
            "x": {"field": "stage", "label": f"River stage ({unit})"},
            "threshold_color": {
                "field": "category",
                "label": "Official threshold category",
            },
            "record_scope": "1 current value plus official thresholds",
        },
        "derived_display_values": {
            "scale_min": scale_min,
            "scale_max": scale_max,
        },
    }


def render_footer(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    text = payload_text(binding)
    lines, size, overflow = fit_text(
        text,
        width=max(20.0, box["width"] - 8.0),
        height=max(6.0, box["height"] - 2.0),
        max_size=min(16.0, max(9.0, box["height"] * 0.72)),
        min_size=7.0,
        line_height=1.0,
    )
    parts = [
        f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" data-authority="immutable-content">',
        f'<line data-authority="mutable-decoration" x1="{box["x"]:.2f}" y1="{box["y"]:.2f}" x2="{box["x"] + box["width"]:.2f}" y2="{box["y"]:.2f}" stroke="{style["grid"]}" stroke-width="1.5"/>',
        text_lines_svg(lines, x=box["x"] + 2, y=box["y"] + min(box["height"] - 1, size + 2), font_size=size, fill=style["muted"], weight=style["body_weight"], line_height=1.0, font_family=style["font_family"]),
        "</g>",
    ]
    return "".join(parts), {"binding_id": binding.get("binding_id"), "font_size": size, "line_count": len(lines), "overflow": overflow}


def render_generic_text(
    binding: dict[str, Any],
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    text = payload_text(binding)
    lines, size, overflow = fit_text(text, width=box["width"] - 36, height=box["height"] - 36, max_size=24, min_size=14)
    parts = [
        f'<g data-binding-id="{escape(str(binding.get("binding_id")))}" data-authority="immutable-content">',
        text_lines_svg(lines, x=box["x"] + 18, y=box["y"] + 20 + size, font_size=size, fill=style.get("body_text", style["ink"]), weight=style["body_weight"], font_family=style["font_family"]),
        "</g>",
    ]
    return "".join(parts), {"binding_id": binding.get("binding_id"), "font_size": size, "line_count": len(lines), "overflow": overflow}


def binding_surface_safe_box(
    binding_id: str,
    block_type: str,
    box: dict[str, float],
    style: dict[str, Any],
) -> tuple[dict[str, float], dict[str, Any] | None]:
    """Resolve the usable inner rectangle for any visible region surface."""

    visual_language = str(style.get("visual_language") or "structured")
    silhouette: str | None = None
    role = "text"
    treatment = ""
    if block_type == "kpi" and style.get("kpi_treatment") == "pill_statement":
        silhouette = "pill"
        treatment = "pill_statement"
    elif block_type in {"chart", "secondary_chart", "mini_chart", "map"} and style.get(
        "chart_treatment"
    ) == "organic_frame":
        silhouette = "organic"
        role = "map" if block_type == "map" else "chart"
        treatment = "organic_frame"
    elif (
        visual_language == "editorial"
        and block_type in {"checklist", "action_text"}
        and style.get("action_treatment") == "paper_notes"
    ):
        silhouette = str(style.get("panel_silhouette") or "rectilinear")
        treatment = "paper_notes"
    else:
        region = (style.get("region_treatments") or {}).get(binding_id) or {}
        if region.get("surface") in {"tint", "outline"}:
            silhouette = (
                str(style.get("panel_silhouette") or "rectilinear")
                if visual_language == "editorial"
                else "rectilinear"
            )
            treatment = str(region.get("surface"))

    if silhouette is None:
        return box, None
    inner, audit = surface_safe_box(
        box,
        silhouette=silhouette,
        corner_radius=float(style.get("panel_radius") or 0.0),
        stroke_width=float(style.get("panel_border_width") or 0.0),
        role=role,
    )
    audit.update(
        {
            "binding_id": binding_id,
            "treatment": treatment,
            "applied": True,
        }
    )
    return inner, audit


def attach_surface_safe_area_audit(
    audit: dict[str, Any],
    surface_audit: dict[str, Any] | None,
) -> dict[str, Any]:
    audit["surface_safe_area_applied"] = surface_audit is not None
    audit["within_surface_safe_area"] = (
        not bool(audit.get("overflow"))
        and audit.get("internal_fit_passed", True) is not False
    )
    if surface_audit is not None:
        audit["surface_safe_area"] = surface_audit
    return audit


def audit_typography_fit(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    style: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Run exact text fitting, including styled panel inner contours when known."""

    neutral_style = {
        "paper": "#ffffff",
        "surface": "#ffffff",
        "plot": "#f2f2f2",
        "ink": "#111111",
        "muted": "#444444",
        "accent": "#006b75",
        "accent_2": "#9b5b16",
        "accent_3": "#a33b2b",
        "line": "#555555",
        "grid": "#cccccc",
        "panel_style": "outlined",
        "panel_radius": 0.0,
        "panel_border_width": 1.0,
        "font_family": "Arial",
        "headline_font_family": "Arial",
        "body_font_family": "Arial",
        "headline_weight": 700,
        "body_weight": 400,
        "visual_language": "structured",
        "headline_scale": "editorial",
        "kpi_treatment": "open_number",
        "context_treatment": "open_callout",
        "action_treatment": "open_checks",
        "chart_treatment": "open_plot",
        "visual_rhythm": "asymmetric",
        "chart_style": {},
        "thematic_icons": {},
    }
    render_style = style or neutral_style
    audits: list[dict[str, Any]] = []
    for binding in sorted(
        step5_payload.get("content_bindings") or [],
        key=lambda item: item.get("story_order_index", 0),
    ):
        binding_id = str(binding.get("binding_id"))
        normalized_box = (layout.get("boxes") or {}).get(binding_id)
        if not normalized_box:
            continue
        outer_box = pixel_box(normalized_box, canvas)
        block_type = str(binding.get("block_type") or "")
        box, surface_audit = binding_surface_safe_box(
            binding_id,
            block_type,
            outer_box,
            render_style,
        )
        if block_type == "headline":
            _, audit = render_headline(binding, box, render_style)
        elif block_type == "kpi":
            audit_style = dict(render_style)
            audit_style["_suppress_kpi_surface"] = True
            _, audit = render_kpi(binding, box, audit_style, canvas)
        elif block_type in {"checklist", "action_text"}:
            _, audit = render_checklist(binding, box, render_style, canvas)
        elif block_type == "annotation":
            _, audit = render_annotation(binding, box, render_style)
        elif block_type == "threshold_scale":
            _, audit = render_threshold_scale(binding, box, render_style)
        elif block_type == "footer":
            _, audit = render_footer(binding, box, render_style)
        elif block_type in {"chart", "secondary_chart", "mini_chart", "map"}:
            continue
        else:
            _, audit = render_generic_text(binding, box, render_style)
        audits.append(attach_surface_safe_area_audit(audit, surface_audit))
    return audits


def attach_typography_preflight(
    layout: dict[str, Any],
    typography_audit: list[dict[str, Any]],
) -> dict[str, Any]:
    """Add typography blockers to the shared deterministic compatibility gate."""

    overflow_ids = [
        str(item.get("binding_id"))
        for item in typography_audit
        if item.get("overflow")
    ]
    layout["typography_preflight"] = {
        "status": "pass" if not overflow_ids else "fail",
        "overflow_binding_ids": overflow_ids,
        "binding_audits": typography_audit,
        "method": "renderer_exact_text_fit_with_surface_safe_areas_v2",
    }
    gate = layout.setdefault(
        "compatibility_gate",
        {"status": "pass", "blocking_reasons": []},
    )
    reasons = gate.setdefault("blocking_reasons", [])
    typography_reason_prefix = (
        "immutable text cannot fit at the minimum readable size in binding(s): "
    )
    reasons[:] = [
        reason
        for reason in reasons
        if not str(reason).startswith(typography_reason_prefix)
    ]
    if overflow_ids:
        reason = typography_reason_prefix + ", ".join(overflow_ids)
        if reason not in reasons:
            reasons.append(reason)
    gate["status"] = "fail" if reasons else "pass"
    layout["status"] = "review" if reasons else "pass"
    return layout


def apply_bounded_typography_style_repair(
    decoration_contract: dict[str, Any],
    step5_payload: dict[str, Any],
    typography_audit: list[dict[str, Any]],
) -> dict[str, Any]:
    """Use a validated lower-overhead treatment when rich checklist styling overflows."""

    overflow_ids = {
        str(item.get("binding_id") or "")
        for item in typography_audit
        if item.get("overflow")
    }
    bindings = {
        str(binding.get("binding_id") or ""): binding
        for binding in step5_payload.get("content_bindings") or []
    }
    eligible_ids = sorted(
        binding_id
        for binding_id in overflow_ids
        if str((bindings.get(binding_id) or {}).get("block_type") or "")
        in {"checklist", "action_text"}
    )
    plan = decoration_contract.get("plan") or {}
    composition = plan.get("composition") or {}
    before_treatment = str(composition.get("action_treatment") or "")
    if not eligible_ids or before_treatment == "open_checks":
        return {
            "status": "not_applicable",
            "method": "action_treatment_capacity_fallback_v1",
            "overflow_binding_ids": sorted(overflow_ids),
            "eligible_binding_ids": eligible_ids,
            "immutable_content_changed": False,
        }

    before_plan_sha256 = str(
        decoration_contract.get("plan_sha256") or sha256_json(plan)
    )
    composition["action_treatment"] = "open_checks"
    plan["composition"] = composition
    decoration_contract["plan"] = plan
    after_plan_sha256 = sha256_json(plan)
    decoration_contract["plan_sha256"] = after_plan_sha256
    repair = {
        "status": "applied",
        "method": "action_treatment_capacity_fallback_v1",
        "authority": "deterministic_mutable_style_repair",
        "overflow_binding_ids": sorted(overflow_ids),
        "eligible_binding_ids": eligible_ids,
        "before_action_treatment": before_treatment,
        "after_action_treatment": "open_checks",
        "before_plan_sha256": before_plan_sha256,
        "after_plan_sha256": after_plan_sha256,
        "immutable_content_changed": False,
        "layout_geometry_changed": False,
    }
    decoration_contract["bounded_typography_style_repair"] = repair
    validation = decoration_contract.setdefault("validation", {})
    validation["bounded_typography_style_repair_applied"] = True
    validation["bounded_typography_style_repair_preserved_immutable_content"] = True
    return repair


def build_svg(
    step5_payload: dict[str, Any],
    data_context: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    style: dict[str, Any],
    immutable_sha256: str,
    decoration_sha256: str,
    generated_vector_scene: dict[str, Any],
    generated_design_plate: dict[str, Any],
    generated_image: dict[str, Any],
    generated_maps: dict[str, Any],
    *,
    layered_vector_scene: bool = False,
    integrated_editorial_scene: bool = False,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    native_width = int(canvas["width"])
    native_height = int(canvas["height"])
    scale_to_native = float(canvas["design_coordinate_space"]["scale_to_native"])
    generated_image_contract = generated_image.get("contract") or {}
    image_sha256 = str(generated_image_contract.get("image_sha256") or "")
    generated_design_plate_contract = generated_design_plate.get("contract") or {}
    design_plate_sha256 = str(
        generated_design_plate_contract.get("image_sha256") or ""
    )
    design_plate_active = design_plate_is_active(generated_design_plate)
    vector_scene_active = vector_scene_is_active(generated_vector_scene)
    safe_foreground_active = vector_scene_active and layered_vector_scene
    vector_scene_contract = generated_vector_scene.get("contract") or {}
    vector_scene_sha256 = str(vector_scene_contract.get("plan_sha256") or "")
    generated_slot_image_active = (
        generated_image_contract.get("status") == "generated"
        and bool(generated_image.get("image_bytes"))
    )
    decoration_authority = (
        "openai_llm_image_model_integrated_editorial_scene_and_exact_renderer"
        if generated_slot_image_active
        and safe_foreground_active
        and integrated_editorial_scene
        else "openai_llm_image_model_three_plane_vector_scene_and_exact_renderer"
        if generated_slot_image_active and safe_foreground_active
        else "openai_llm_image_model_vector_scene_and_exact_renderer"
        if generated_slot_image_active and vector_scene_active
        else "openai_llm_integrated_editorial_scene_and_exact_renderer"
        if safe_foreground_active and integrated_editorial_scene
        else "openai_llm_three_plane_vector_scene_and_exact_renderer"
        if safe_foreground_active
        else "openai_llm_vector_scene_and_exact_renderer"
        if vector_scene_active
        else "openai_llm_and_image_model"
    )
    fit_surfaces, _fit_surface_binding_ids = render_design_plate_fit_surfaces(
        step5_payload,
        layout,
        canvas,
        style,
        generated_design_plate,
    )
    map_provider_contract = generated_maps.get("contract") or {}
    map_contract_sha256 = sha256_json(map_provider_contract)
    map_assets = generated_maps.get("assets") or {}
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{native_width}" height="{native_height}" viewBox="0 0 {native_width} {native_height}" role="img" aria-label="ClearVis risk infographic">',
        f'<metadata>{{"immutable_registry_sha256":"{immutable_sha256}","llm_decoration_sha256":"{decoration_sha256}","generated_vector_scene_sha256":"{vector_scene_sha256}","generated_design_plate_sha256":"{design_plate_sha256}","generated_image_sha256":"{image_sha256}","map_provider_contract_sha256":"{map_contract_sha256}","decoration_authority":"{decoration_authority}","layout_mode":"{escape(layout["mode"])}"}}</metadata>',
        f'<g id="layout-native-design-space" transform="scale({scale_to_native:.12g})">',
        render_decorations(
            style,
            canvas,
            generated_design_plate,
            generated_vector_scene,
            layout,
            layered_vector_scene=safe_foreground_active,
            integrated_editorial_scene=integrated_editorial_scene,
        ),
        render_generated_slot_image(generated_image, canvas),
        fit_surfaces,
        '<g id="renderer-owned-content" data-authority="immutable-data-and-renderer-owned-marks">',
    ]
    typography_audit: list[dict[str, Any]] = []
    visual_audit: list[dict[str, Any]] = []
    foreground_exclusions: list[dict[str, Any]] = []
    protected_content_fragments: list[str] = []
    generated_image_slot = generated_image_contract.get("slot") or {}
    generated_image_bbox = (
        generated_image_slot.get("render_bbox_norm")
        or generated_image_slot.get("bbox_norm")
        or {}
    )
    if (
        safe_foreground_active
        and generated_image_contract.get("status") == "generated"
        and generated_image_bbox
    ):
        image_box = pixel_box(generated_image_bbox, canvas)
        foreground_exclusions.append(
            {
                "binding_id": "__mutable_image_slot__",
                "block_type": "generated_image",
                **image_box,
            }
        )
    render_bindings = deduplicate_default_action_headings(
        step5_payload.get("content_bindings") or []
    )
    for binding in sorted(
        render_bindings,
        key=lambda item: item.get("story_order_index", 0),
    ):
        binding_id = str(binding.get("binding_id"))
        normalized_box = (layout.get("boxes") or {}).get(binding_id)
        if not normalized_box:
            continue
        outer_box = pixel_box(normalized_box, canvas)
        block_type = str(binding.get("block_type") or "")
        box, surface_audit = binding_surface_safe_box(
            binding_id,
            block_type,
            outer_box,
            style,
        )
        if safe_foreground_active:
            foreground_exclusions.append(
                {
                    "binding_id": binding_id,
                    "block_type": block_type,
                    "x": box["x"],
                    "y": box["y"],
                    "width": box["width"],
                    "height": box["height"],
                }
            )
        content_style = style
        if design_plate_active or vector_scene_active:
            content_style = dict(style)
            content_style["_suppress_kpi_surface"] = True
            content_style["_suppress_chart_container"] = True
            content_style["_suppress_anchored_icons"] = True
        map_asset = map_assets.get(binding_id) if block_type == "map" else None
        generated_google_map = bool(
            map_asset
            and (map_asset.get("contract") or {}).get("status") == "generated"
            and map_asset.get("image_bytes")
        )
        special_surface = str((surface_audit or {}).get("treatment") or "")
        if vector_scene_active and block_type == "footer":
            guard_padding = max(2.0, min(6.0, outer_box["height"] * 0.18))
            parts.append(
                f'<rect data-authority="mutable-decoration" '
                f'data-vector-scene-guard="footer" '
                f'x="{max(0.0, outer_box["x"] - guard_padding):.2f}" '
                f'y="{max(0.0, outer_box["y"] - guard_padding):.2f}" '
                f'width="{outer_box["width"] + guard_padding * 2:.2f}" '
                f'height="{outer_box["height"] + guard_padding * 2:.2f}" '
                f'rx="{guard_padding:.2f}" fill="{style["paper"]}" '
                'fill-opacity="0.94"/>'
            )
        if design_plate_active or vector_scene_active:
            pass
        elif special_surface == "pill_statement":
            parts.append(
                panel_surface_svg(
                    x=outer_box["x"],
                    y=outer_box["y"],
                    width=outer_box["width"],
                    height=outer_box["height"],
                    fill=style["surface"],
                    stroke=style["line"],
                    stroke_width=max(
                        0.8,
                        min(1.6, style.get("panel_border_width") or 1.0),
                    ),
                    style=style,
                    label=f"{binding_id}:kpi-pill",
                    silhouette="pill",
                    opacity=0.96,
                )
            )
            content_style = dict(style)
            content_style["_suppress_kpi_surface"] = True
        elif special_surface == "organic_frame":
            parts.append(
                panel_surface_svg(
                    x=outer_box["x"],
                    y=outer_box["y"],
                    width=outer_box["width"],
                    height=outer_box["height"],
                    fill=style["surface"],
                    stroke=style["line"],
                    stroke_width=max(
                        0.8,
                        min(1.6, style.get("panel_border_width") or 1.0),
                    ),
                    style=style,
                    label=f"{binding_id}:chart-organic-frame",
                    silhouette="organic",
                    opacity=0.97,
                )
            )
            content_style = dict(style)
            content_style["_suppress_chart_container"] = True
            content_style["_content_box_is_surface_safe"] = True
        elif not generated_google_map:
            parts.append(
                render_region_surface(binding_id, outer_box, style, block_type)
            )
        if block_type == "headline":
            fragment, audit = render_headline(binding, box, content_style)
            typography_audit.append(
                attach_surface_safe_area_audit(audit, surface_audit)
            )
        elif block_type == "kpi":
            fragment, audit = render_kpi(binding, box, content_style, canvas)
            typography_audit.append(
                attach_surface_safe_area_audit(audit, surface_audit)
            )
        elif block_type in {"chart", "secondary_chart", "mini_chart"}:
            fragment, audit = render_chart(binding, data_context, box, content_style)
            visual_audit.append(
                attach_surface_safe_area_audit(
                    {"binding_id": binding_id, **audit},
                    surface_audit,
                )
            )
        elif block_type == "map":
            fragment, audit = render_map(
                binding,
                data_context,
                box,
                content_style,
                map_asset,
            )
            visual_audit.append(
                attach_surface_safe_area_audit(
                    {"binding_id": binding_id, **audit},
                    surface_audit,
                )
            )
        elif block_type in {"checklist", "action_text"}:
            fragment, audit = render_checklist(binding, box, content_style, canvas)
            typography_audit.append(
                attach_surface_safe_area_audit(audit, surface_audit)
            )
        elif block_type == "annotation":
            fragment, audit = render_annotation(binding, box, content_style)
            typography_audit.append(
                attach_surface_safe_area_audit(audit, surface_audit)
            )
        elif block_type == "threshold_scale":
            fragment, audit = render_threshold_scale(binding, box, content_style)
            typography_audit.append(
                attach_surface_safe_area_audit(audit, surface_audit)
            )
            visual_audit.append(
                {
                    key: value
                    for key, value in audit.items()
                    if key
                    in {
                        "binding_id",
                        "renderer",
                        "record_count",
                        "threshold_count",
                        "threshold_provenance",
                        "encoding_semantics",
                        "style_tokens",
                        "derived_display_values",
                    }
                }
            )
        elif block_type == "footer":
            fragment, audit = render_footer(binding, box, content_style)
            typography_audit.append(
                attach_surface_safe_area_audit(audit, surface_audit)
            )
        else:
            fragment, audit = render_generic_text(binding, box, content_style)
            typography_audit.append(
                attach_surface_safe_area_audit(audit, surface_audit)
            )
        parts.append(fragment)
        protected_content_fragments.append(fragment)
    parts.append("</g>")
    if safe_foreground_active:
        parts.append(
            render_vector_scene_foreground_fragment(
                generated_vector_scene,
                canvas,
                style,
                foreground_exclusions,
                "".join(protected_content_fragments),
            )
        )
    parts.extend(["</g>", "</svg>"])
    return "".join(parts), typography_audit, visual_audit


def _phase5_background_focal_patches(
    revision_guidance: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Extract only coordinator-authorized Phase 5 local background patches."""

    if not revision_guidance:
        return []
    if revision_guidance.get("source") != "phase5_background_media_review":
        return []
    if revision_guidance.get("official_profile") != "illustrated_background_only":
        return []
    operations = list(revision_guidance.get("repair_operations") or [])
    patches: list[dict[str, Any]] = []
    for operation in operations:
        if (
            operation.get("operation") != "background_focal_patch"
            or operation.get("layer") != "background_plate"
        ):
            continue
        authorization = operation.get("background_focal_authorization") or {}
        bbox = operation.get("bbox")
        if (
            authorization.get("status") != "pass"
            or authorization.get("policy_version")
            != "phase5_background_focal_patch_authorization_v2"
            or authorization.get("authorized_bbox") != bbox
        ):
            raise Phase4InputError(
                "Phase 5 background focal patch is missing a matching "
                "deterministic authorization."
            )
        patches.append(
            {
                "finding_id": operation.get("finding_id"),
                "bbox": bbox,
                "instruction": operation.get("instruction"),
            }
        )
    if len(patches) > 1:
        raise Phase4InputError(
            "Only one local background focal patch is allowed per revision."
        )
    if patches and any(
        operation.get("operation") == "background_plate_revision"
        for operation in operations
    ):
        raise Phase4InputError(
            "Global background regeneration and a local background focal patch "
            "cannot execute in the same revision."
        )
    return patches


def _phase5_repair_operations(
    revision_guidance: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    if not revision_guidance:
        return []
    if revision_guidance.get("source") != "phase5_background_media_review":
        return []
    if revision_guidance.get("official_profile") != "illustrated_background_only":
        return []
    return [
        item
        for item in revision_guidance.get("repair_operations") or []
        if isinstance(item, dict)
    ]


def _decoration_only_revision_guidance(
    revision_guidance: dict[str, Any] | None,
    background_focal_patches: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Remove image-tool-only findings from a mixed decoration revision."""

    if not revision_guidance or not background_focal_patches:
        return revision_guidance
    focal_ids = {
        str(item.get("finding_id"))
        for item in background_focal_patches
        if item.get("finding_id")
    }
    instructions = []
    for instruction in revision_guidance.get("instructions") or []:
        finding_ids = {
            str(item)
            for item in instruction.get("finding_ids") or []
        }
        if finding_ids and finding_ids.issubset(focal_ids):
            continue
        instructions.append(instruction)
    if not instructions:
        return None
    instruction_text = " ".join(
        str(item.get("instruction") or "")
        for item in instructions
    ).strip()
    return {
        **revision_guidance,
        "feedback": (
            "Apply only the listed non-image mutable styling operations. "
            "The authorized local focal image is handled by a separate image "
            "tool; preserve the surrounding background and immutable content. "
            + instruction_text
        )[:2000],
        "instructions": instructions,
        "repair_operations": [
            item
            for item in revision_guidance.get("repair_operations") or []
            if str(item.get("finding_id") or "") not in focal_ids
        ],
    }


def _reuse_decoration_contract_for_local_patch(
    base_decoration_contract: dict[str, Any] | None,
    base_decoration_plan: dict[str, Any] | None,
) -> dict[str, Any]:
    if not isinstance(base_decoration_contract, dict):
        raise Phase4InputError(
            "A local background focal patch must reuse the exact source "
            "decoration contract."
        )
    plan = base_decoration_contract.get("plan")
    if not isinstance(plan, dict):
        raise Phase4InputError(
            "The source decoration contract has no validated mutable plan."
        )
    if (
        base_decoration_contract.get("plan_sha256")
        and base_decoration_contract["plan_sha256"] != sha256_json(plan)
    ):
        raise Phase4InputError(
            "The source decoration plan does not match its recorded hash."
        )
    if base_decoration_plan is not None and sha256_json(
        base_decoration_plan
    ) != sha256_json(plan):
        raise Phase4InputError(
            "The supplied source decoration plan and contract do not match."
        )
    if (
        (base_decoration_contract.get("validation") or {}).get("status")
        != "pass"
    ):
        raise Phase4InputError(
            "The source decoration contract did not pass Phase 4 validation."
        )
    reused = deepcopy(base_decoration_contract)
    reused["phase5_local_patch_reuse"] = {
        "status": "reused_without_regeneration",
        "source_plan_sha256": sha256_json(plan),
        "mutable_style_changed": False,
        "layout_composition_changed": False,
    }
    reused["revision_requested"] = True
    return reused


def _reuse_decoration_contract_for_recompile(
    base_decoration_contract: dict[str, Any] | None,
    base_decoration_plan: dict[str, Any] | None,
) -> dict[str, Any]:
    """Reuse one validated LLM plan while recompiling renderer-owned presentation."""

    reused = _reuse_decoration_contract_for_local_patch(
        base_decoration_contract,
        base_decoration_plan,
    )
    reused.pop("phase5_local_patch_reuse", None)
    reused["validated_mutable_plan_reuse"] = {
        "status": "reused_without_llm_regeneration",
        "source_plan_sha256": sha256_json(reused["plan"]),
        "mutable_plan_changed": False,
        "reason": "renderer_contract_recompile",
    }
    reused["revision_requested"] = bool(
        reused.get("phase5_typography_patch")
    )
    return reused


def _reuse_design_plate_without_regeneration(
    *,
    base_image_bytes: bytes,
    base_contract: dict[str, Any],
    upgrade_contextual_surfaces: bool = False,
) -> dict[str, Any]:
    expected_sha256 = str(base_contract.get("image_sha256") or "")
    actual_sha256 = hashlib.sha256(base_image_bytes).hexdigest()
    if expected_sha256 and expected_sha256 != actual_sha256:
        raise Phase4InputError(
            "The source design plate does not match its contract hash."
        )
    contract = deepcopy(base_contract)
    contract["phase5_background_reuse"] = {
        "status": "reused_without_regeneration",
        "source_image_sha256": actual_sha256,
        "mutable_background_changed": False,
    }
    if (
        upgrade_contextual_surfaces
        and contract.get("prompt_profile") == "illustrated_background_only"
        and contract.get("renderer_fit_surface_mode")
        == LEGACY_CONTENT_FIT_SURFACE_MODE
    ):
        contract["renderer_contract_upgrade"] = {
            "status": "upgraded_for_recompile",
            "source_renderer_fit_surface_mode": LEGACY_CONTENT_FIT_SURFACE_MODE,
            "target_renderer_fit_surface_mode": (
                CONTEXTUAL_CONTENT_FIT_SURFACE_MODE
            ),
            "background_image_changed": False,
        }
        contract["protection_method"] = (
            "anonymous_role_guide_plus_content_fit_contextual_surfaces_v2"
        )
        contract["renderer_fit_surface_mode"] = (
            CONTEXTUAL_CONTENT_FIT_SURFACE_MODE
        )
    contract["image_sha256"] = actual_sha256
    return {
        "contract": contract,
        "image_bytes": base_image_bytes,
        "guide_bytes": None,
    }


def render_phase4(
    *,
    step5_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None,
    layout_policy: str = "tolerant",
    tolerance: float = 0.12,
    canvas_catalog_path: Path = DEFAULT_LAYOUT_CANVAS_CATALOG,
    decoration_model: str = DEFAULT_DECORATION_MODEL,
    image_model: str = DEFAULT_IMAGE_MODEL,
    map_provider: str = DEFAULT_MAP_PROVIDER,
    layout_region_catalog_path: Path = DEFAULT_LAYOUT_REGION_CATALOG,
    creative_layout: bool = False,
    structural_reference_layout: bool = False,
    controlled_layout: bool = False,
    vector_scene: bool = False,
    layered_vector_scene: bool = False,
    integrated_editorial_scene: bool = False,
    vector_scene_max_attempts: int = 5,
    compact_prompts: bool = False,
    preserve_source_image_slot: bool = False,
    revision_guidance: dict[str, Any] | None = None,
    base_decoration_plan: dict[str, Any] | None = None,
    aesthetic_batch_context: dict[str, Any] | None = None,
    aesthetic_policy: str = "report",
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
    design_plate_profile: str = DEFAULT_DESIGN_PLATE_PROFILE,
    design_plate_max_attempts: int = 2,
    design_plate_capacity_rebalance: bool = False,
    compact_canvas: bool = False,
    base_design_plate_bytes: bytes | None = None,
    base_design_plate_contract: dict[str, Any] | None = None,
    base_decoration_contract: dict[str, Any] | None = None,
    base_generated_image_bytes: bytes | None = None,
    base_generated_image_contract: dict[str, Any] | None = None,
    reuse_validated_mutable_assets: bool = False,
    locked_layout_composition: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if structural_reference_layout and not creative_layout:
        raise Phase4InputError(
            "Structural-reference layout requires creative_layout=True."
        )
    if controlled_layout and not creative_layout:
        raise Phase4InputError(
            "Controlled layout requires creative_layout=True."
        )
    if controlled_layout and structural_reference_layout:
        raise Phase4InputError(
            "Controlled layout and structural-reference layout are mutually exclusive."
        )
    if compact_canvas and not controlled_layout:
        raise Phase4InputError(
            "Canvas compaction requires controlled_layout=True."
        )
    if vector_scene and not creative_layout:
        raise Phase4InputError(
            "Vector-scene mode requires creative_layout=True."
        )
    if layered_vector_scene and not vector_scene:
        raise Phase4InputError(
            "Layered vector-scene mode requires vector_scene=True."
        )
    if integrated_editorial_scene and not layered_vector_scene:
        raise Phase4InputError(
            "Integrated editorial scene mode requires layered_vector_scene=True."
        )
    if vector_scene_max_attempts < 1:
        raise Phase4InputError("Vector-scene attempts must be at least 1.")
    if design_plate_max_attempts < 1:
        raise Phase4InputError("Design-plate attempts must be at least 1.")
    if aesthetic_policy not in {"off", "report", "enforce"}:
        raise Phase4InputError(
            "Aesthetic policy must be 'off', 'report', or 'enforce'."
        )
    if design_plate_profile not in DESIGN_PLATE_PROFILES:
        raise Phase4InputError(
            "Design-plate profile must be one of: "
            + ", ".join(sorted(DESIGN_PLATE_PROFILES))
        )
    if reuse_validated_mutable_assets and revision_guidance is not None:
        raise Phase4InputError(
            "Validated mutable-asset recompilation cannot also request an LLM revision."
        )
    if locked_layout_composition is not None and not creative_layout:
        raise Phase4InputError(
            "A locked layout composition requires creative_layout=True."
        )
    if reuse_validated_mutable_assets and vector_scene:
        raise Phase4InputError(
            "Validated mutable-asset recompilation currently supports design-plate "
            "renders, not generated vector scenes."
        )
    if reuse_validated_mutable_assets and not isinstance(
        base_decoration_contract,
        dict,
    ):
        raise Phase4InputError(
            "Validated mutable-asset recompilation requires the source decoration contract."
        )
    if reuse_validated_mutable_assets and (
        not base_design_plate_bytes
        or not isinstance(base_design_plate_contract, dict)
    ):
        raise Phase4InputError(
            "Validated mutable-asset recompilation requires the exact source design "
            "plate and its contract."
        )
    if reuse_validated_mutable_assets and not isinstance(
        base_generated_image_contract,
        dict,
    ):
        raise Phase4InputError(
            "Validated mutable-asset recompilation requires the source generated-image "
            "contract, including a not-required contract when no focal image exists."
        )
    background_focal_patches = _phase5_background_focal_patches(
        revision_guidance
    )
    phase5_repair_operations = _phase5_repair_operations(
        revision_guidance
    )
    background_plate_revision_requested = any(
        item.get("operation") == "background_plate_revision"
        for item in phase5_repair_operations
    )
    focal_media_revision_requested = any(
        item.get("operation") == "focal_media_revision"
        for item in phase5_repair_operations
    )
    decoration_revision_guidance = _decoration_only_revision_guidance(
        revision_guidance,
        background_focal_patches,
    )
    if (
        background_focal_patches
        and design_plate_profile != "illustrated_background_only"
    ):
        raise Phase4InputError(
            "Phase 5 background focal patch requires the "
            "illustrated_background_only design-plate profile."
        )
    if background_focal_patches and (
        not base_design_plate_bytes or not base_design_plate_contract
    ):
        raise Phase4InputError(
            "Phase 5 background focal patch requires the exact source mutable "
            "design plate and its contract."
        )
    if (
        design_plate_capacity_rebalance
        and design_plate_profile != "integrated_editorial"
    ):
        raise Phase4InputError(
            "Design-plate capacity rebalance requires the integrated_editorial profile."
        )
    validate_step5_payload(step5_payload)
    data_context = extract_data_context(step2_payload)
    validate_data_context(step5_payload, data_context)
    registry = immutable_registry(step5_payload, data_context)
    registry_sha256 = sha256_json(registry)
    narrative_contract = data_context.get("narrative_contract") or {}
    narrative_validation = narrative_contract.get("validation") or {}
    canvas = resolve_layout_canvas(step5_payload, catalog_path=canvas_catalog_path)
    try:
        source_image_slot = discover_mutable_image_slot(
            step5_payload,
            canvas,
            catalog_path=layout_region_catalog_path,
        )
    except (OSError, ValueError):
        source_image_slot = None
    layout = build_layout(
        step5_payload,
        policy=layout_policy,
        tolerance=tolerance,
        image_slot=source_image_slot,
        preserve_source_image_slot=preserve_source_image_slot,
    )
    if design_plate_capacity_rebalance:
        rebalance_final_layout_text_capacity(step5_payload, layout)
    apply_integrated_plate_whitespace_policy(layout, design_plate_profile)
    typography_preflight = audit_typography_fit(step5_payload, layout, canvas)
    attach_typography_preflight(layout, typography_preflight)
    compatibility_gate = layout.get("compatibility_gate") or {}
    if compatibility_gate.get("status") != "pass":
        reasons = "; ".join(compatibility_gate.get("blocking_reasons") or [])
        raise Phase4InputError(
            "Selected layout failed deterministic Phase 4 fit preflight before "
            f"LLM decoration: {reasons or 'unknown geometry failure'}. Run the "
            "layout candidate preflight and use a passing same-variant candidate."
        )
    if background_focal_patches and decoration_revision_guidance is None:
        decoration_contract = _reuse_decoration_contract_for_local_patch(
            base_decoration_contract,
            base_decoration_plan,
        )
    elif reuse_validated_mutable_assets:
        decoration_contract = _reuse_decoration_contract_for_recompile(
            base_decoration_contract,
            base_decoration_plan,
        )
    else:
        decoration_contract = generate_llm_decoration(
            step5_payload,
            step2_payload,
            layout,
            canvas,
            model=decoration_model,
            creative_layout=creative_layout,
            structural_reference_layout=structural_reference_layout,
            controlled_layout=controlled_layout,
            revision_guidance=decoration_revision_guidance,
            base_decoration_plan=base_decoration_plan,
            compact_prompts=compact_prompts,
            aesthetic_batch_context=aesthetic_batch_context,
            locked_layout_composition=locked_layout_composition,
        )
    style = renderer_style(decoration_contract)
    creative_layout_fallback: dict[str, Any] | None = None
    if creative_layout:
        base_layout = layout
        layout_composition = (decoration_contract.get("plan") or {}).get(
            "layout_composition"
        )
        proposed_layout = apply_creative_layout(
            step5_payload,
            layout,
            layout_composition,
            canvas=canvas,
            allow_structural_reference=structural_reference_layout,
            controlled_layout=controlled_layout,
        )
        proposed_typography_preflight = audit_typography_fit(
            step5_payload,
            proposed_layout,
            canvas,
            style,
        )
        attach_typography_preflight(
            proposed_layout,
            proposed_typography_preflight,
        )
        proposed_gate = proposed_layout.get("compatibility_gate") or {}
        if proposed_gate.get("status") == "pass":
            layout = proposed_layout
            typography_preflight = proposed_typography_preflight
            compatibility_gate = proposed_gate
        else:
            base_typography_preflight = audit_typography_fit(
                step5_payload,
                base_layout,
                canvas,
                style,
            )
            attach_typography_preflight(
                base_layout,
                base_typography_preflight,
            )
            base_compatibility_gate = base_layout.get("compatibility_gate") or {}
            if base_compatibility_gate.get("status") != "pass":
                repair = apply_bounded_typography_style_repair(
                    decoration_contract,
                    step5_payload,
                    proposed_typography_preflight + base_typography_preflight,
                )
                if repair.get("status") == "applied":
                    style = renderer_style(decoration_contract)
                    proposed_typography_preflight = audit_typography_fit(
                        step5_payload,
                        proposed_layout,
                        canvas,
                        style,
                    )
                    attach_typography_preflight(
                        proposed_layout,
                        proposed_typography_preflight,
                    )
                    proposed_gate = (
                        proposed_layout.get("compatibility_gate") or {}
                    )
                    base_typography_preflight = audit_typography_fit(
                        step5_payload,
                        base_layout,
                        canvas,
                        style,
                    )
                    attach_typography_preflight(
                        base_layout,
                        base_typography_preflight,
                    )
                    base_compatibility_gate = (
                        base_layout.get("compatibility_gate") or {}
                    )

            if proposed_gate.get("status") == "pass":
                layout = proposed_layout
                typography_preflight = proposed_typography_preflight
                compatibility_gate = proposed_gate
            elif base_compatibility_gate.get("status") != "pass":
                base_reasons = "; ".join(
                    base_compatibility_gate.get("blocking_reasons") or []
                )
                raise Phase4InputError(
                    "Both the proposed composition and the source layout failed the "
                    "style-aware inner-surface typography check after bounded mutable "
                    "style repair: "
                    f"{base_reasons or 'unknown typography failure'}."
                )
            else:
                blocking_reasons = proposed_gate.get("blocking_reasons") or []
                creative_layout_fallback = {
                    "status": "applied",
                    "reason": "creative_layout_failed_surface_safe_typography_preflight",
                    "blocking_reasons": list(blocking_reasons),
                    "rejected_layout_mode": proposed_layout.get("mode"),
                    "fallback_layout_mode": base_layout.get("mode"),
                    "immutable_content_preserved": True,
                }
                rejected_audit = proposed_layout.get("creative_layout_audit") or {}
                layout = base_layout
                typography_preflight = base_typography_preflight
                compatibility_gate = base_compatibility_gate
                layout["creative_layout_audit"] = {
                    **rejected_audit,
                    "status": "rejected_final_typography",
                    "applied": False,
                    "blocking_reasons": list(blocking_reasons),
                }
                layout["creative_layout_fallback"] = creative_layout_fallback
    else:
        typography_preflight = audit_typography_fit(
            step5_payload,
            layout,
            canvas,
            style,
        )
        attach_typography_preflight(layout, typography_preflight)
        compatibility_gate = layout.get("compatibility_gate") or {}
        if compatibility_gate.get("status") != "pass":
            repair = apply_bounded_typography_style_repair(
                decoration_contract,
                step5_payload,
                typography_preflight,
            )
            if repair.get("status") == "applied":
                style = renderer_style(decoration_contract)
                typography_preflight = audit_typography_fit(
                    step5_payload,
                    layout,
                    canvas,
                    style,
                )
                attach_typography_preflight(layout, typography_preflight)
                compatibility_gate = layout.get("compatibility_gate") or {}
        if compatibility_gate.get("status") != "pass":
            reasons = "; ".join(
                compatibility_gate.get("blocking_reasons") or []
            )
            raise Phase4InputError(
                "The LLM style failed deterministic inner-surface typography "
                f"validation: {reasons or 'unknown typography failure'}. Regenerate "
                "a decoration plan with less restrictive surfaces."
            )
    if compact_canvas:
        layout, canvas, canvas_compaction = compact_canvas_after_layout(
            step5_payload,
            layout,
            canvas,
        )
        typography_preflight = audit_typography_fit(
            step5_payload,
            layout,
            canvas,
            style,
        )
        attach_typography_preflight(layout, typography_preflight)
        compatibility_gate = layout.get("compatibility_gate") or {}
        if compatibility_gate.get("status") != "pass":
            reasons = "; ".join(
                compatibility_gate.get("blocking_reasons") or []
            )
            raise Phase4InputError(
                "The compacted canvas failed deterministic typography validation: "
                f"{reasons or 'unknown typography failure'}."
            )
    else:
        canvas_compaction = {
            "status": "not_requested",
            "reason": "compact_canvas_disabled",
        }
    generated_vector_scene = {
        "contract": {
            "authority": "openai_llm_mutable_vector_scene",
            "method": "responses_api_structured_output",
            "model": decoration_model,
            "status": "not_requested",
            "reason": "vector_scene_mode_disabled",
            "retrieved_records_received": False,
            "content_payloads_received": False,
            "immutable_values_received": False,
            "chart_or_map_replacement_authority": False,
            "immutable_content_change_authority": False,
            "safe_foreground_accents": False,
        },
        "plan": None,
        "preview_svg": None,
    }
    image_slot_layout_applied = (
        (layout.get("image_slot_layout") or {}).get("status") == "applied"
    )
    if source_image_slot and preserve_source_image_slot and not image_slot_layout_applied:
        reason = (layout.get("image_slot_layout") or {}).get("reason")
        raise Phase4InputError(
            "The required LayoutBank image region could not be preserved: "
            f"{reason or 'unknown layout conflict'}."
        )
    prepared_image_slot = (
        prepare_image_slot(source_image_slot, layout, canvas)
        if source_image_slot and image_slot_layout_applied
        else None
    )
    if prepared_image_slot:
        prepared_image_slot["required_by_layout"] = bool(
            preserve_source_image_slot
        )
    if (
        (revision_guidance is not None or reuse_validated_mutable_assets)
        and base_generated_image_contract is not None
        and not focal_media_revision_requested
    ):
        generated_image_contract = deepcopy(base_generated_image_contract)
        if (
            generated_image_contract.get("status") == "generated"
            and not base_generated_image_bytes
        ):
            raise Phase4InputError(
                "The source draft uses generated focal media, but its exact "
                "image artifact is unavailable for bounded-revision reuse."
            )
        expected_image_sha256 = generated_image_contract.get("image_sha256")
        if (
            expected_image_sha256
            and base_generated_image_bytes
            and expected_image_sha256
            != hashlib.sha256(base_generated_image_bytes).hexdigest()
        ):
            raise Phase4InputError(
                "The source generated focal image does not match its contract hash."
            )
        generated_image_contract["phase5_revision_reuse"] = {
            "status": "reused_without_regeneration",
            "mutable_focal_media_changed": False,
        }
        generated_image = {
            "contract": generated_image_contract,
            "image_bytes": base_generated_image_bytes,
        }
    else:
        generated_image = generate_mutable_slot_image(
            step5_payload,
            step2_payload,
            canvas,
            decoration_contract,
            model=image_model,
            catalog_path=layout_region_catalog_path,
            slot=prepared_image_slot,
            discover_if_missing=False,
        )
    generated_image_contract = generated_image["contract"]
    generated_image_contract["required_by_layout"] = bool(
        source_image_slot and preserve_source_image_slot
    )
    if prepared_image_slot and generated_image_contract.get("status") == "generated":
        generated_image_contract["slot"] = prepared_image_slot
    if (
        source_image_slot
        and preserve_source_image_slot
        and generated_image_contract.get("status") != "generated"
    ):
        raise Phase4InputError(
            "The required LayoutBank image region was preserved, but its mutable "
            "focal image could not be generated: "
            f"{generated_image_contract.get('reason') or 'unknown image-generation failure'}."
        )
    if (
        source_image_slot
        and not preserve_source_image_slot
        and generated_image_contract.get("status") != "generated"
        and (layout.get("image_slot_layout") or {}).get("status") == "applied"
    ):
        fallback_layout = build_layout(
            step5_payload,
            policy=layout_policy,
            tolerance=tolerance,
        )
        fallback_typography = audit_typography_fit(
            step5_payload,
            fallback_layout,
            canvas,
            style,
        )
        attach_typography_preflight(fallback_layout, fallback_typography)
        fallback_gate = fallback_layout.get("compatibility_gate") or {}
        if fallback_gate.get("status") != "pass":
            reasons = "; ".join(fallback_gate.get("blocking_reasons") or [])
            raise Phase4InputError(
                "Generated image was unavailable and the non-image layout fallback failed: "
                f"{reasons or 'unknown geometry failure'}."
            )
        layout = fallback_layout
        typography_preflight = fallback_typography
        compatibility_gate = fallback_gate
        generated_image_contract["layout_fallback_applied"] = True
        generated_image_contract["layout_fallback_mode"] = layout.get("mode")

    occupied_design_plate_media_slots = (
        [prepared_image_slot]
        if prepared_image_slot
        and generated_image_contract.get("status") == "generated"
        else []
    )

    if vector_scene:
        generated_design_plate = {
            "contract": {
                "authority": "openai_image_model_mutable_design_plate",
                "method": "images.edit",
                "model": image_model,
                "status": "not_requested",
                "reason": "text_model_vector_scene_selected",
                "retrieved_records_received": False,
                "content_payloads_received": False,
                "immutable_values_received": False,
                "chart_or_map_replacement_authority": False,
                "immutable_content_change_authority": False,
                "fallback": "use_validated_text_model_svg_substrate",
            },
            "image_bytes": None,
            "guide_bytes": None,
        }
        generated_design_plate_contract = generated_design_plate["contract"]
        generated_vector_scene = generate_vector_scene(
            step5_payload,
            step2_payload,
            layout,
            canvas,
            decoration_contract,
            model=decoration_model,
            safe_foreground_accents=layered_vector_scene,
            selective_surfaces=integrated_editorial_scene,
            compact_prompts=compact_prompts,
            max_attempts=vector_scene_max_attempts,
        )
    elif background_focal_patches:
        generated_design_plate = generate_background_focal_patch(
            base_image_bytes=base_design_plate_bytes,
            base_contract=base_design_plate_contract,
            step5_payload=step5_payload,
            step2_payload=step2_payload,
            layout=layout,
            canvas=canvas,
            decoration_contract=decoration_contract,
            patch_operation=background_focal_patches[0],
            model=image_model,
            max_attempts=design_plate_max_attempts,
        )
        generated_design_plate_contract = generated_design_plate["contract"]
    elif (
        (revision_guidance is not None or reuse_validated_mutable_assets)
        and base_design_plate_bytes
        and base_design_plate_contract
        and not background_plate_revision_requested
    ):
        generated_design_plate = _reuse_design_plate_without_regeneration(
            base_image_bytes=base_design_plate_bytes,
            base_contract=base_design_plate_contract,
            upgrade_contextual_surfaces=reuse_validated_mutable_assets,
        )
        generated_design_plate_contract = generated_design_plate["contract"]
    else:
        generated_design_plate = generate_design_plate(
            step5_payload,
            step2_payload,
            layout,
            canvas,
            decoration_contract,
            model=image_model,
            prompt_profile=design_plate_profile,
            max_attempts=design_plate_max_attempts,
            occupied_media_slots=occupied_design_plate_media_slots,
        )
        generated_design_plate_contract = generated_design_plate["contract"]
    generated_vector_scene_contract = generated_vector_scene["contract"]
    generated_maps = generate_google_map_assets(
        step5_payload=step5_payload,
        data_context=data_context,
        layout=layout,
        canvas=canvas,
        decoration_contract=decoration_contract,
        provider=map_provider,
    )
    map_provider_contract = generated_maps["contract"]
    svg, typography_audit, visual_audit = build_svg(
        step5_payload,
        data_context,
        layout,
        canvas,
        style,
        registry_sha256,
        decoration_contract["plan_sha256"],
        generated_vector_scene,
        generated_design_plate,
        generated_image,
        generated_maps,
        layered_vector_scene=layered_vector_scene,
        integrated_editorial_scene=integrated_editorial_scene,
    )
    aesthetic_suitability_audit = None
    if aesthetic_policy != "off":
        aesthetic_suitability_audit = audit_aesthetic_suitability(
            step5_payload=step5_payload,
            layout=layout,
            canvas=canvas,
            typography_audit=typography_audit,
            generated_vector_scene_contract=generated_vector_scene_contract,
            target_display_width=target_display_width,
        )
        layout["aesthetic_suitability_audit"] = aesthetic_suitability_audit
    overflows = [item for item in typography_audit if item.get("overflow")]
    status = "rendered" if not overflows and layout.get("status") == "pass" else "rendered_needs_review"
    if (
        aesthetic_policy == "enforce"
        and aesthetic_suitability_audit
        and aesthetic_suitability_audit.get("status") != "pass"
    ):
        status = "rendered_rejected_aesthetic"
    generated_image_slot = generated_image_contract.get("slot") or {}
    generated_image_bbox = (
        generated_image_slot.get("render_bbox_norm")
        or generated_image_slot.get("bbox_norm")
        or {}
    )
    design_plate_media_region_count = len(occupied_design_plate_media_slots)
    protected_geometry_count = len(layout.get("boxes") or {})
    if generated_image_contract.get("status") == "generated" and generated_image_bbox:
        protected_geometry_count += 1
    return {
        "svg": svg,
        "immutable_registry": registry,
        "manifest": {
            "pipeline": "clearvis_phase4_fact_locked_svg_renderer",
            "version": "0.23.0",
            "generated_at": now_utc(),
            "status": status,
            "canvas": {
                **canvas,
                "format": "SVG",
                "view_box": [0, 0, canvas["width"], canvas["height"]],
            },
            "immutable": {
                "registry_sha256": registry_sha256,
                "binding_count": len(registry.get("content_bindings") or []),
                "data_target_count": len(registry.get("data_targets") or {}),
                "authority": (
                    "Retrieved records and factual values are renderer-owned and immutable. "
                    "Verified narrative copy is authored upstream and frozen at the Step 5 handoff."
                ),
            },
            "verified_narrative": {
                "authority": narrative_contract.get("authority"),
                "model": narrative_contract.get("model"),
                "plan_sha256": narrative_contract.get("plan_sha256"),
                "validation_status": narrative_validation.get("status"),
                "numeric_grounding": narrative_validation.get("numeric_grounding_scan"),
                "raw_records_received": narrative_contract.get("raw_records_received"),
                "copy_frozen_after_verification": True,
            },
            "content_atoms": {
                "mode": (
                    "immutable_atoms"
                    if step5_payload.get("content_atoms")
                    else "fixed_blocks"
                ),
                "contract": step5_payload.get("content_atoms"),
                "integrity_audit": step5_payload.get("atom_integrity_audit"),
                "allocation": step5_payload.get("atom_allocation"),
                "bounded_repair": step5_payload.get("bounded_repair"),
            },
            "mutable": {
                "decoration_contract": decoration_contract,
                "generated_vector_scene_contract": generated_vector_scene_contract,
                "generated_design_plate_contract": generated_design_plate_contract,
                "generated_image_contract": generated_image_contract,
                "layout_policy": layout_policy,
                "tolerance": tolerance,
                "creative_layout": creative_layout,
                "structural_reference_layout": structural_reference_layout,
                "controlled_layout": controlled_layout,
                "vector_scene": vector_scene,
                "layered_vector_scene": layered_vector_scene,
                "integrated_editorial_scene": integrated_editorial_scene,
                "design_plate_profile": design_plate_profile,
                "design_plate_max_attempts": design_plate_max_attempts,
                "design_plate_capacity_rebalance": (
                    design_plate_capacity_rebalance
                ),
                "compact_canvas": compact_canvas,
                "vector_scene_max_attempts": vector_scene_max_attempts,
                "prompt_profile": "compact" if compact_prompts else "full",
                "preserve_source_image_slot": preserve_source_image_slot,
                "phase5_revision_requested": revision_guidance is not None,
                "phase5_background_focal_patch_requested": bool(
                    background_focal_patches
                ),
                "phase5_background_plate_revision_requested": (
                    background_plate_revision_requested
                ),
                "phase5_background_plate_reused": bool(
                    generated_design_plate_contract.get(
                        "phase5_background_reuse"
                    )
                ),
                "phase5_focal_media_revision_requested": (
                    focal_media_revision_requested
                ),
                "aesthetic_batch_context": aesthetic_batch_context,
                "aesthetic_policy": aesthetic_policy,
                "target_display_width": target_display_width,
                "multi_agent_review": "not_run",
                "authority": (
                    "OpenAI proposes mutable composition, chart presentation, decoration, and optional "
                    "image-slot artwork; deterministic code validates geometry and compiles "
                    "all immutable content."
                    if creative_layout
                    else "OpenAI generates bounded chart presentation, decoration, and optional image-slot artwork only; "
                    "deterministic code validates placement and compiles it."
                ),
            },
            "layout_audit": layout,
            "canvas_compaction_audit": canvas_compaction,
            "aesthetic_suitability_audit": aesthetic_suitability_audit,
            "map_provider_contract": map_provider_contract,
            "typography_audit": typography_audit,
            "visualization_audit": visual_audit,
            "quality_checks": {
                "required_bindings_present": True,
                "atom_integrity_preserved": (
                    not step5_payload.get("content_atoms")
                    or (
                        step5_payload.get("atom_integrity_audit") or {}
                    ).get("status")
                    == "pass"
                ),
                "bounded_repair_preserved_immutable_content": (
                    not step5_payload.get("bounded_repair")
                    or (
                        step5_payload.get("bounded_repair") or {}
                    ).get("immutable_content_changed")
                    is False
                ),
                "atom_allocation_preserved_immutable_content": (
                    not step5_payload.get("atom_allocation")
                    or (
                        step5_payload.get("atom_allocation") or {}
                    ).get("immutable_content_changed")
                    is False
                ),
                "immutable_registry_hashed": True,
                "llm_decoration_generated": decoration_contract.get("authority") == "openai_llm",
                "llm_decoration_validated": (decoration_contract.get("validation") or {}).get("status") == "pass",
                "llm_decoration_fact_safe_semantics_only": (
                    decoration_contract.get("fact_safe_decoration_brief_received")
                    is True
                    and decoration_contract.get("numeric_measurements_received")
                    is False
                    and decoration_contract.get("row_order_received") is False
                    and decoration_contract.get("rankings_or_dominance_received")
                    is False
                    and decoration_contract.get("status_values_received") is False
                ),
                "narrative_plan_verified": narrative_validation.get("status") == "pass",
                "narrative_numeric_grounding_verified": (
                    narrative_validation.get("numeric_grounding_scan") == "pass"
                ),
                "narrative_raw_records_withheld": (
                    narrative_contract.get("raw_records_received") is False
                ),
                "llm_chart_style_generated": bool(
                    (decoration_contract.get("plan") or {}).get("chart_style")
                ),
                "llm_chart_style_validated": bool(
                    (decoration_contract.get("validation") or {}).get(
                        "chart_style_validated"
                    )
                ),
                "llm_chart_style_is_presentation_only": (
                    decoration_contract.get("chart_style_change_authority")
                    == "bounded_presentation_tokens"
                    and decoration_contract.get("chart_data_change_authority") is False
                    and decoration_contract.get("chart_encoding_change_authority") is False
                ),
                "llm_chart_style_tokens_applied": all(
                    item.get("style_tokens")
                    == (decoration_contract.get("plan") or {}).get("chart_style")
                    for item in visual_audit
                ),
                "llm_editorial_surface_generated": bool(
                    (decoration_contract.get("plan") or {}).get("panels")
                ),
                "llm_editorial_surface_tokens_applied": (
                    style.get("panel_silhouette")
                    == ((decoration_contract.get("plan") or {}).get("panels") or {}).get(
                        "silhouette", "rectilinear"
                    )
                    and style.get("panel_material")
                    == ((decoration_contract.get("plan") or {}).get("panels") or {}).get(
                        "material", "clean"
                    )
                    and style.get("panel_depth")
                    == ((decoration_contract.get("plan") or {}).get("panels") or {}).get(
                        "depth", "flat"
                    )
                ),
                "llm_layout_composition_generated": (
                    not creative_layout
                    or bool((decoration_contract.get("plan") or {}).get("layout_composition"))
                ),
                "llm_layout_composition_validated": (
                    not creative_layout
                    or bool(
                        (decoration_contract.get("validation") or {}).get(
                            "creative_layout_validated"
                        )
                    )
                    and creative_layout_fallback is None
                ),
                "llm_layout_composition_applied": (
                    not creative_layout or creative_layout_fallback is None
                ),
                "creative_layout_safe_fallback_applied": (
                    creative_layout_fallback is not None
                ),
                "creative_layout_fallback_preserved_content": (
                    creative_layout_fallback is None
                    or (
                        creative_layout_fallback.get("immutable_content_preserved")
                        is True
                        and compatibility_gate.get("status") == "pass"
                    )
                ),
                "controlled_layout_topology_preserved": (
                    not controlled_layout
                    or (
                        layout.get("topology_preserved") is True
                        and layout.get("global_reflow_applied") is False
                        and (layout.get("creative_layout_audit") or {}).get(
                            "controlled_layout_mode"
                        )
                        is True
                        and (layout.get("creative_layout_audit") or {}).get(
                            "source_spatial_relationships_preserved"
                        )
                        is True
                    )
                ),
                "controlled_layout_bounded_adaptation": (
                    not controlled_layout
                    or (
                        float(
                            (layout.get("creative_layout_audit") or {}).get(
                                "maximum_observed_edge_shift"
                            )
                            or 0.0
                        )
                        <= float(
                            (layout.get("creative_layout_audit") or {}).get(
                                "maximum_allowed_edge_shift"
                            )
                            or 0.0
                        )
                        and float(
                            (layout.get("creative_layout_audit") or {}).get(
                                "maximum_observed_center_shift"
                            )
                            or 0.0
                        )
                        <= float(
                            (layout.get("creative_layout_audit") or {}).get(
                                "maximum_allowed_center_shift"
                            )
                            or 0.0
                        )
                        and float(
                            (layout.get("creative_layout_audit") or {}).get(
                                "maximum_observed_dimension_change"
                            )
                            or 0.0
                        )
                        <= float(
                            (layout.get("creative_layout_audit") or {}).get(
                                "maximum_allowed_dimension_change"
                            )
                            or 0.0
                        )
                        and (layout.get("creative_layout_audit") or {}).get(
                            "geometry_frozen_after_validation"
                        )
                        is True
                    )
                ),
                "generated_vector_scene_status": generated_vector_scene_contract.get(
                    "status"
                ),
                "generated_vector_scene_records_withheld": (
                    generated_vector_scene_contract.get(
                        "retrieved_records_received"
                    )
                    is False
                    and generated_vector_scene_contract.get(
                        "content_payloads_received"
                    )
                    is False
                    and generated_vector_scene_contract.get(
                        "immutable_values_received"
                    )
                    is False
                ),
                "generated_vector_scene_fact_safe_semantics_only": (
                    generated_vector_scene_contract.get("status") != "generated"
                    or (
                        generated_vector_scene_contract.get(
                            "fact_safe_decoration_brief_received"
                        )
                        is True
                        and generated_vector_scene_contract.get(
                            "numeric_measurements_received"
                        )
                        is False
                        and generated_vector_scene_contract.get(
                            "row_order_received"
                        )
                        is False
                        and generated_vector_scene_contract.get(
                            "rankings_or_dominance_received"
                        )
                        is False
                        and generated_vector_scene_contract.get(
                            "status_values_received"
                        )
                        is False
                    )
                ),
                "decoration_and_vector_scene_semantic_briefs_match": (
                    generated_vector_scene_contract.get("status") != "generated"
                    or (
                        decoration_contract.get(
                            "fact_safe_decoration_brief_sha256"
                        )
                        == generated_vector_scene_contract.get(
                            "fact_safe_decoration_brief_sha256"
                        )
                        and bool(
                            decoration_contract.get(
                                "fact_safe_decoration_brief_sha256"
                            )
                        )
                    )
                ),
                "generated_vector_scene_text_free": (
                    generated_vector_scene_contract.get("status") != "generated"
                    or (
                        generated_vector_scene_contract.get("validation") or {}
                    ).get("text_free_svg")
                    is True
                ),
                "generated_vector_scene_surface_coverage_passed": (
                    generated_vector_scene_contract.get("status") != "generated"
                    or (
                        (
                            generated_vector_scene_contract.get("validation")
                            or {}
                        ).get("surface_coverage")
                        or {}
                    ).get("passed")
                    is True
                ),
                "generated_vector_scene_selective_surface_policy_passed": (
                    not integrated_editorial_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or (
                        generated_vector_scene_contract.get("selective_surfaces")
                        is True
                        and (
                            (
                                generated_vector_scene_contract.get("validation")
                                or {}
                            ).get("surface_coverage")
                            or {}
                        ).get("selective_surfaces")
                        is True
                        and (
                            (
                                (
                                    generated_vector_scene_contract.get(
                                        "validation"
                                    )
                                    or {}
                                ).get("surface_coverage")
                                or {}
                            ).get("required_region_count", 0)
                            >= 1
                        )
                        and (
                            (
                                (
                                    generated_vector_scene_contract.get(
                                        "validation"
                                    )
                                    or {}
                                ).get("surface_coverage")
                                or {}
                            ).get("open_region_count", 0)
                            >= 1
                        )
                    )
                ),
                "integrated_editorial_scene_renderer_applied": (
                    not integrated_editorial_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or 'data-integrated-editorial-scene="true"' in svg
                ),
                "generated_vector_scene_legibility_passed": (
                    generated_vector_scene_contract.get("status") != "generated"
                    or (
                        (
                            generated_vector_scene_contract.get("validation")
                            or {}
                        ).get("legibility")
                        or {}
                    ).get("passed")
                    is True
                ),
                "generated_vector_scene_below_exact_foreground": (
                    generated_vector_scene_contract.get("status") != "generated"
                    or generated_vector_scene_contract.get("render_layer")
                    in {
                        "below_all_verified_text_data_marks_legends_and_sources",
                        "split_background_and_masked_safe_foreground",
                    }
                ),
                "generated_vector_scene_safe_foreground_requested": (
                    not layered_vector_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or generated_vector_scene_contract.get(
                        "safe_foreground_accents"
                    )
                    is True
                ),
                "generated_vector_scene_foreground_accent_layer_present": (
                    not layered_vector_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or (
                        generated_vector_scene_contract.get("validation") or {}
                    ).get("foreground_accent_layer_count", 0)
                    >= 1
                ),
                "generated_vector_scene_foreground_illustration_present": (
                    not integrated_editorial_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or (
                        generated_vector_scene_contract.get("validation") or {}
                    ).get("foreground_illustration_layer_count", 0)
                    >= 1
                ),
                "generated_vector_scene_foreground_aesthetic_passed": (
                    not integrated_editorial_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or (
                        (
                            generated_vector_scene_contract.get("validation")
                            or {}
                        ).get("foreground_aesthetic")
                        or {}
                    ).get("passed")
                    is True
                ),
                "generated_vector_scene_foreground_clip_applied": (
                    not layered_vector_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or (
                        'id="openai-vector-scene-safe-foreground"' in svg
                        and 'data-mask-authority="clearvis-renderer"' in svg
                        and 'clip-path="url(#clearvis-safe-foreground-exclusion-clip)"'
                        in svg
                    )
                ),
                "generated_vector_scene_foreground_protected_geometry_complete": (
                    not layered_vector_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or (
                        'data-content-mask-source="renderer-compiled-protected-geometry"'
                        in svg
                        and 'data-mask-method="inverse-nonzero-protected-geometry-clip"'
                        in svg
                        and f'data-protected-binding-count="{protected_geometry_count}"'
                        in svg
                    )
                ),
                "three_layer_composition_applied": (
                    not layered_vector_scene
                    or generated_vector_scene_contract.get("status") != "generated"
                    or (
                        generated_vector_scene_contract.get(
                            "three_layer_composition"
                        )
                        is True
                        and 'id="openai-vector-scene"' in svg
                        and 'id="renderer-owned-content"' in svg
                        and 'id="openai-vector-scene-safe-foreground"' in svg
                        and svg.index('id="openai-vector-scene"')
                        < svg.index('id="renderer-owned-content"')
                        < svg.index('id="openai-vector-scene-safe-foreground"')
                    )
                ),
                "structural_reference_reflow_applied": (
                    not structural_reference_layout
                    or (
                        (layout.get("creative_layout_audit") or {}).get(
                            "structural_reference_mode"
                        )
                        is True
                        and (layout.get("creative_layout_audit") or {}).get(
                            "source_edge_distance_enforced"
                        )
                        is False
                    )
                ),
                "generated_design_plate_status": generated_design_plate_contract.get(
                    "status"
                ),
                "background_focal_patch_status": (
                    generated_design_plate_contract.get(
                        "background_focal_patch"
                    )
                    or {}
                ).get("status"),
                "background_focal_patch_outside_pixel_invariant": (
                    not background_focal_patches
                    or (
                        generated_design_plate_contract.get(
                            "background_focal_patch"
                        )
                        or {}
                    ).get("outside_authorized_pixel_invariant")
                    is True
                ),
                "generated_design_plate_is_mutable": (
                    generated_design_plate_contract.get("status") != "generated"
                    or generated_design_plate_contract.get("authority")
                    == "openai_image_model_mutable_design_plate"
                ),
                "generated_design_plate_records_withheld": (
                    generated_design_plate_contract.get("retrieved_records_received")
                    is False
                    and generated_design_plate_contract.get("content_payloads_received")
                    is False
                    and generated_design_plate_contract.get("immutable_values_received")
                    is False
                ),
                "generated_design_plate_below_exact_foreground": (
                    generated_design_plate_contract.get("status") != "generated"
                    or generated_design_plate_contract.get("render_layer")
                    == "below_all_verified_text_data_marks_legends_and_sources"
                ),
                "generated_design_plate_guide_is_fact_free": (
                    generated_design_plate_contract.get("status") != "generated"
                    or (
                        generated_design_plate_contract.get("protected_region_count", 0)
                        == len(layout.get("boxes") or {})
                        + design_plate_media_region_count
                        and generated_design_plate_contract.get(
                            "content_region_count",
                            len(layout.get("boxes") or {}),
                        )
                        == len(layout.get("boxes") or {})
                        and generated_design_plate_contract.get(
                            "occupied_media_region_count",
                            0,
                        )
                        == design_plate_media_region_count
                        and generated_design_plate_contract.get(
                            "guide_contains_user_content"
                        )
                        is False
                        and generated_design_plate_contract.get(
                            "guide_contains_immutable_values"
                        )
                        is False
                        and generated_design_plate_contract.get("protection_method")
                        in {
                            "anonymous_role_guide_plus_renderer_foreground_overlay_v1",
                            (
                                "anonymous_role_guide_plus_renderer_fit_surfaces_"
                                "and_foreground_v2"
                            ),
                            (
                                "anonymous_role_guide_plus_content_fit_"
                                "translucent_surfaces_v1"
                            ),
                            (
                                "anonymous_role_guide_plus_content_fit_"
                                "contextual_surfaces_v2"
                            ),
                        }
                    )
                ),
                "generated_design_plate_panel_geometry_renderer_owned": (
                    generated_design_plate_contract.get("status") != "generated"
                    or (
                        design_plate_is_active(generated_design_plate)
                        and all(
                            f'data-design-plate-fit-surface="{binding_id}"' in svg
                            for binding_id in (layout.get("boxes") or {})
                        )
                        and (
                            generated_design_plate_contract.get(
                                "renderer_fit_surface_mode"
                            )
                            in CONTENT_FIT_SURFACE_MODES
                            or all(
                                (
                                    f'data-design-plate-boundary-neutralizer="'
                                    f'{binding_id}"'
                                )
                                in svg
                                for binding_id in (layout.get("boxes") or {})
                                if next(
                                    (
                                        str(binding.get("block_type") or "")
                                        for binding in step5_payload.get(
                                            "content_bindings"
                                        )
                                        or []
                                        if str(binding.get("binding_id") or "")
                                        == binding_id
                                    ),
                                    "",
                                )
                                != "footer"
                            )
                        )
                    )
                ),
                "generated_design_plate_no_detected_text": (
                    generated_design_plate_contract.get("status") != "generated"
                    or (
                        generated_design_plate_contract.get("text_safety_scan") or {}
                    ).get("passed")
                    is True
                ),
                "generated_design_plate_legibility_passed": (
                    generated_design_plate_contract.get("status") != "generated"
                    or (
                        generated_design_plate_contract.get("legibility_scan") or {}
                    ).get("passed")
                    is True
                ),
                "generated_design_plate_fallback_preserves_svg_art": (
                    generated_design_plate_contract.get("status") != "failed_fallback"
                    or generated_design_plate_contract.get("fallback")
                    == "use_validated_text_model_svg_substrate"
                ),
                "generated_design_plate_replaces_generic_surface_stack": (
                    generated_design_plate_contract.get("status") != "generated"
                    or design_plate_is_active(generated_design_plate)
                ),
                "generated_design_plate_exact_fit_surfaces_applied": (
                    generated_design_plate_contract.get("status") != "generated"
                    or (
                        design_plate_is_active(generated_design_plate)
                        and all(
                            f'data-design-plate-fit-surface="{binding_id}"' in svg
                            for binding_id in (layout.get("boxes") or {})
                        )
                    )
                ),
                "generated_design_plate_boundary_neutralizers_applied": (
                    generated_design_plate_contract.get("status") != "generated"
                    or generated_design_plate_contract.get(
                        "renderer_fit_surface_mode"
                    )
                    in CONTENT_FIT_SURFACE_MODES
                    or all(
                        (
                            f'data-design-plate-boundary-neutralizer="'
                            f'{binding_id}"'
                        )
                        in svg
                        for binding_id in (layout.get("boxes") or {})
                        if next(
                            (
                                str(binding.get("block_type") or "")
                                for binding in step5_payload.get("content_bindings")
                                or []
                                if str(binding.get("binding_id") or "")
                                == binding_id
                            ),
                            "",
                        )
                        != "footer"
                    )
                ),
                "multi_agent_review_applied": False,
                "generated_image_status": generated_image_contract.get("status"),
                "required_layoutbank_image_slot_fulfilled": (
                    not generated_image_contract.get("required_by_layout")
                    or (
                        generated_image_contract.get("status") == "generated"
                        and bool(generated_image_contract.get("slot"))
                        and (layout.get("image_slot_layout") or {}).get("status")
                        == "applied"
                    )
                ),
                "generated_image_is_mutable": generated_image_contract.get("status") != "generated" or generated_image_contract.get("authority") == "openai_image_model_mutable_decoration",
                "generated_image_uses_unbound_layoutbank_slot": generated_image_contract.get("status") != "generated" or bool(generated_image_contract.get("slot")),
                "generated_image_does_not_replace_chart_or_map": not generated_image_contract.get("chart_or_map_replacement_authority"),
                "generated_image_is_dedicated_panel": generated_image_contract.get("status") != "generated" or (layout.get("image_slot_layout") or {}).get("image_is_dedicated_panel") is True,
                "generated_image_has_no_text_overlay": generated_image_contract.get("status") != "generated" or (layout.get("image_slot_layout") or {}).get("text_overlay_allowed") is False,
                "generated_image_fallback_preserves_renderer": generated_image_contract.get("status") != "failed_fallback" or generated_image_contract.get("fallback") == "render_without_generated_raster",
                "map_provider_status": map_provider_contract.get("status"),
                "map_coordinates_from_retrieval": (
                    map_provider_contract.get("coordinates_authority")
                    == "immutable_retrieved_records"
                ),
                "map_api_key_not_persisted": all(
                    contract.get("api_key_in_artifact") is False
                    for contract in (map_provider_contract.get("contracts") or {}).values()
                ),
                "map_attribution_preserved": all(
                    contract.get("status") != "generated"
                    or (
                        contract.get("attribution_rendered_by_provider") is True
                        and contract.get("image_crop_allowed") is False
                    )
                    for contract in (map_provider_contract.get("contracts") or {}).values()
                ),
                "map_fallback_available": (
                    map_provider_contract.get("status")
                    not in {"failed_fallback", "partial_fallback", "disabled_fallback"}
                    or any(
                        item.get("renderer") == "spatial_inset"
                        for item in visual_audit
                    )
                ),
                "hand_authored_style_presets": False,
                "bounded_typography_style_repair_preserved_immutable_content": (
                    not decoration_contract.get("bounded_typography_style_repair")
                    or (
                        decoration_contract["bounded_typography_style_repair"].get(
                            "status"
                        )
                        == "applied"
                        and decoration_contract[
                            "bounded_typography_style_repair"
                        ].get("immutable_content_changed")
                        is False
                        and decoration_contract[
                            "bounded_typography_style_repair"
                        ].get("layout_geometry_changed")
                        is False
                    )
                ),
                "no_text_truncation": not overflows,
                "text_within_surface_safe_area": all(
                    item.get("within_surface_safe_area", True) is True
                    for item in typography_audit
                ),
                "visual_content_within_surface_safe_area": all(
                    item.get("within_surface_safe_area", True) is True
                    for item in visual_audit
                ),
                "layout_overlap_free": not layout.get("overlap_warnings"),
                "layout_fit_preflight_passed": compatibility_gate.get("status") == "pass",
                "aesthetic_suitability_measured": (
                    aesthetic_suitability_audit is not None
                ),
                "aesthetic_suitability_passed": (
                    aesthetic_suitability_audit is not None
                    and aesthetic_suitability_audit.get("status") == "pass"
                ),
                "aesthetic_suitability_enforced": aesthetic_policy == "enforce",
                "typography_fit_preflight_passed": not any(
                    item.get("overflow") for item in typography_preflight
                ),
                "chart_records_from_retrieval": all(item.get("record_count", 0) > 0 for item in visual_audit),
                "chart_internal_fit_passed": all(
                    item.get("internal_fit_passed", True) is True
                    for item in visual_audit
                ),
                "visual_encodings_explained": all(
                    bool((item.get("encoding_semantics") or {}).get("title"))
                    and bool((item.get("encoding_semantics") or {}).get("mark"))
                    for item in visual_audit
                ),
                "native_layout_canvas_applied": canvas.get("size_source") == "layoutbank_native_canvas_catalog",
                "canvas_matches_selected_layout": canvas.get("document_id") == layout.get("source_document_id"),
            },
        },
        "decoration_contract": decoration_contract,
        "generated_vector_scene_contract": generated_vector_scene_contract,
        "generated_vector_scene_plan": generated_vector_scene.get("plan"),
        "generated_vector_scene_preview_svg": generated_vector_scene.get(
            "preview_svg"
        ),
        "generated_design_plate_contract": generated_design_plate_contract,
        "generated_design_plate_bytes": generated_design_plate.get("image_bytes"),
        "generated_design_plate_guide_bytes": generated_design_plate.get("guide_bytes"),
        "background_focal_patch_mask_bytes": generated_design_plate.get(
            "patch_mask_bytes"
        ),
        "background_focal_patch_candidate_bytes": generated_design_plate.get(
            "patch_candidate_bytes"
        ),
        "generated_image_contract": generated_image_contract,
        "generated_image_bytes": generated_image.get("image_bytes"),
        "map_provider_contract": map_provider_contract,
        "map_assets": generated_maps.get("assets") or {},
        "aesthetic_suitability_audit": aesthetic_suitability_audit,
    }


def discover_step2(step5_path: Path) -> Path | None:
    candidate = step5_path.with_name("step2_story_spec.json")
    return candidate if candidate.exists() else None


def portable_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(Path.cwd().resolve())).replace("\\", "/")
    except ValueError:
        return resolved.name


def safe_artifact_component(value: str) -> str:
    cleaned = "".join(
        character if character.isalnum() or character in {"-", "_"} else "_"
        for character in value
    )
    return cleaned.strip("_") or "map"


def render_phase4_from_files(
    *,
    step5_path: Path,
    output_dir: Path,
    step2_path: Path | None = None,
    layout_policy: str = "tolerant",
    tolerance: float = 0.12,
    canvas_catalog_path: Path = DEFAULT_LAYOUT_CANVAS_CATALOG,
    decoration_model: str = DEFAULT_DECORATION_MODEL,
    image_model: str = DEFAULT_IMAGE_MODEL,
    map_provider: str = DEFAULT_MAP_PROVIDER,
    layout_region_catalog_path: Path = DEFAULT_LAYOUT_REGION_CATALOG,
    creative_layout: bool = False,
    structural_reference_layout: bool = False,
    controlled_layout: bool = False,
    vector_scene: bool = False,
    layered_vector_scene: bool = False,
    integrated_editorial_scene: bool = False,
    vector_scene_max_attempts: int = 5,
    compact_prompts: bool = False,
    preserve_source_image_slot: bool = False,
    revision_guidance: dict[str, Any] | None = None,
    base_decoration_plan: dict[str, Any] | None = None,
    aesthetic_batch_context: dict[str, Any] | None = None,
    aesthetic_policy: str = "report",
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
    design_plate_profile: str = DEFAULT_DESIGN_PLATE_PROFILE,
    design_plate_max_attempts: int = 2,
    design_plate_capacity_rebalance: bool = False,
    compact_canvas: bool = False,
    base_design_plate_path: Path | None = None,
    base_design_plate_contract_path: Path | None = None,
    base_decoration_contract: dict[str, Any] | None = None,
    base_generated_image_path: Path | None = None,
    base_generated_image_contract_path: Path | None = None,
    reuse_validated_mutable_assets: bool = False,
    locked_layout_composition: dict[str, Any] | None = None,
) -> dict[str, Any]:
    step5_path = step5_path.resolve()
    step2_path = (step2_path or discover_step2(step5_path))
    step2_path = step2_path.resolve() if step2_path else None
    input_paths = {"step5": step5_path}
    if step2_path:
        input_paths["step2"] = step2_path
    base_design_plate_bytes = None
    base_design_plate_contract = None
    base_generated_image_bytes = None
    base_generated_image_contract = None
    if base_design_plate_path:
        base_design_plate_path = base_design_plate_path.resolve()
        base_design_plate_contract_path = (
            base_design_plate_contract_path
            or base_design_plate_path.with_name(
                "generated_design_plate_contract.json"
            )
        ).resolve()
        if not base_design_plate_path.exists():
            raise Phase4InputError(
                f"Base design plate does not exist: {base_design_plate_path}"
            )
        if not base_design_plate_contract_path.exists():
            raise Phase4InputError(
                "Base design-plate contract does not exist: "
                f"{base_design_plate_contract_path}"
            )
        input_paths["base_design_plate"] = base_design_plate_path
        input_paths["base_design_plate_contract"] = (
            base_design_plate_contract_path
        )
        base_design_plate_bytes = base_design_plate_path.read_bytes()
        base_design_plate_contract = load_json(
            base_design_plate_contract_path
        )
    if base_generated_image_contract_path:
        base_generated_image_contract_path = (
            base_generated_image_contract_path.resolve()
        )
        if not base_generated_image_contract_path.exists():
            raise Phase4InputError(
                "Base generated-image contract does not exist: "
                f"{base_generated_image_contract_path}"
            )
        input_paths["base_generated_image_contract"] = (
            base_generated_image_contract_path
        )
        base_generated_image_contract = load_json(
            base_generated_image_contract_path
        )
    if base_generated_image_path:
        base_generated_image_path = base_generated_image_path.resolve()
        if not base_generated_image_path.exists():
            raise Phase4InputError(
                "Base generated image does not exist: "
                f"{base_generated_image_path}"
            )
        input_paths["base_generated_image"] = base_generated_image_path
        base_generated_image_bytes = base_generated_image_path.read_bytes()
    before_hashes = {role: sha256_file(path) for role, path in input_paths.items()}
    step5_payload = load_json(step5_path)
    step2_payload = load_json(step2_path) if step2_path else None
    result = render_phase4(
        step5_payload=step5_payload,
        step2_payload=step2_payload,
        layout_policy=layout_policy,
        tolerance=tolerance,
        canvas_catalog_path=canvas_catalog_path,
        decoration_model=decoration_model,
        image_model=image_model,
        map_provider=map_provider,
        layout_region_catalog_path=layout_region_catalog_path,
        creative_layout=creative_layout,
        structural_reference_layout=structural_reference_layout,
        controlled_layout=controlled_layout,
        vector_scene=vector_scene,
        layered_vector_scene=layered_vector_scene,
        integrated_editorial_scene=integrated_editorial_scene,
        vector_scene_max_attempts=vector_scene_max_attempts,
        compact_prompts=compact_prompts,
        preserve_source_image_slot=preserve_source_image_slot,
        revision_guidance=revision_guidance,
        base_decoration_plan=base_decoration_plan,
        aesthetic_batch_context=aesthetic_batch_context,
        aesthetic_policy=aesthetic_policy,
        target_display_width=target_display_width,
        design_plate_profile=design_plate_profile,
        design_plate_max_attempts=design_plate_max_attempts,
        design_plate_capacity_rebalance=design_plate_capacity_rebalance,
        compact_canvas=compact_canvas,
        base_design_plate_bytes=base_design_plate_bytes,
        base_design_plate_contract=base_design_plate_contract,
        base_decoration_contract=base_decoration_contract,
        base_generated_image_bytes=base_generated_image_bytes,
        base_generated_image_contract=base_generated_image_contract,
        reuse_validated_mutable_assets=reuse_validated_mutable_assets,
        locked_layout_composition=locked_layout_composition,
    )
    after_hashes = {role: sha256_file(path) for role, path in input_paths.items()}
    integrity = {
        role: {
            "path": portable_path(input_paths[role]),
            "sha256_before": before_hashes[role],
            "sha256_after": after_hashes[role],
            "unchanged": before_hashes[role] == after_hashes[role],
        }
        for role in before_hashes
    }
    if not all(item["unchanged"] for item in integrity.values()):
        raise RuntimeError("An immutable input file changed during rendering.")

    output_dir.mkdir(parents=True, exist_ok=True)
    svg_path = output_dir / "infographic.svg"
    registry_path = output_dir / "immutable_registry.json"
    decoration_path = output_dir / "llm_decoration_plan.json"
    vector_scene_contract_path = output_dir / "generated_vector_scene_contract.json"
    vector_scene_plan_path = output_dir / "generated_vector_scene_plan.json"
    vector_scene_preview_path = output_dir / "generated_vector_scene.svg"
    generated_design_plate_contract_path = (
        output_dir / "generated_design_plate_contract.json"
    )
    generated_design_plate_path = output_dir / "generated_design_plate.png"
    generated_design_plate_guide_path = output_dir / "design_plate_guide.png"
    background_focal_patch_mask_path = (
        output_dir / "background_focal_patch_mask.png"
    )
    background_focal_patch_candidate_path = (
        output_dir / "background_focal_patch_candidate.png"
    )
    generated_image_contract_path = output_dir / "generated_image_contract.json"
    generated_image_path = output_dir / "generated_layout_image.png"
    map_provider_contract_path = output_dir / "map_provider_contract.json"
    aesthetic_audit_path = output_dir / "aesthetic_suitability_audit.json"
    manifest_path = output_dir / "render_manifest.json"
    svg_path.write_text(result["svg"], encoding="utf-8")
    registry_path.write_text(
        json.dumps(result["immutable_registry"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    decoration_path.write_text(
        json.dumps(result["decoration_contract"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    vector_scene_contract_path.write_text(
        json.dumps(
            result["generated_vector_scene_contract"],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if result.get("generated_vector_scene_plan"):
        vector_scene_plan_path.write_text(
            json.dumps(
                result["generated_vector_scene_plan"],
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    elif vector_scene_plan_path.exists():
        vector_scene_plan_path.unlink()
    if result.get("generated_vector_scene_preview_svg"):
        vector_scene_preview_path.write_text(
            result["generated_vector_scene_preview_svg"],
            encoding="utf-8",
        )
    elif vector_scene_preview_path.exists():
        vector_scene_preview_path.unlink()
    generated_design_plate_contract_path.write_text(
        json.dumps(
            result["generated_design_plate_contract"],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    generated_image_contract_path.write_text(
        json.dumps(result["generated_image_contract"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    map_provider_contract_path.write_text(
        json.dumps(result["map_provider_contract"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if result.get("aesthetic_suitability_audit"):
        aesthetic_audit_path.write_text(
            json.dumps(
                result["aesthetic_suitability_audit"],
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    elif aesthetic_audit_path.exists():
        aesthetic_audit_path.unlink()
    if result.get("generated_image_bytes"):
        generated_image_path.write_bytes(result["generated_image_bytes"])
    elif generated_image_path.exists():
        generated_image_path.unlink()
    if result.get("generated_design_plate_bytes"):
        generated_design_plate_path.write_bytes(result["generated_design_plate_bytes"])
    elif generated_design_plate_path.exists():
        generated_design_plate_path.unlink()
    if result.get("generated_design_plate_guide_bytes"):
        generated_design_plate_guide_path.write_bytes(
            result["generated_design_plate_guide_bytes"]
        )
    elif generated_design_plate_guide_path.exists():
        generated_design_plate_guide_path.unlink()
    if result.get("background_focal_patch_mask_bytes"):
        background_focal_patch_mask_path.write_bytes(
            result["background_focal_patch_mask_bytes"]
        )
    elif background_focal_patch_mask_path.exists():
        background_focal_patch_mask_path.unlink()
    if result.get("background_focal_patch_candidate_bytes"):
        background_focal_patch_candidate_path.write_bytes(
            result["background_focal_patch_candidate_bytes"]
        )
    elif background_focal_patch_candidate_path.exists():
        background_focal_patch_candidate_path.unlink()
    for legacy_background_path in (
        output_dir / "generated_background_contract.json",
        output_dir / "generated_background_art.png",
    ):
        legacy_background_path.unlink(missing_ok=True)
    for stale_map_path in output_dir.glob("google_map_*.png"):
        stale_map_path.unlink()
    map_output_paths: dict[str, Path] = {}
    for binding_id, map_asset in sorted((result.get("map_assets") or {}).items()):
        image_bytes = map_asset.get("image_bytes")
        if not image_bytes:
            continue
        map_path = output_dir / f"google_map_{safe_artifact_component(binding_id)}.png"
        map_path.write_bytes(image_bytes)
        map_output_paths[binding_id] = map_path
    manifest = result["manifest"]
    manifest["input_file_integrity"] = integrity
    manifest["outputs"] = {
        "svg": portable_path(svg_path),
        "immutable_registry": portable_path(registry_path),
        "llm_decoration_plan": portable_path(decoration_path),
        "generated_vector_scene_contract": portable_path(
            vector_scene_contract_path
        ),
        "generated_design_plate_contract": portable_path(
            generated_design_plate_contract_path
        ),
        "generated_image_contract": portable_path(generated_image_contract_path),
        "map_provider_contract": portable_path(map_provider_contract_path),
        "manifest": portable_path(manifest_path),
    }
    if result.get("aesthetic_suitability_audit"):
        manifest["outputs"]["aesthetic_suitability_audit"] = portable_path(
            aesthetic_audit_path
        )
    if result.get("generated_vector_scene_plan"):
        manifest["outputs"]["generated_vector_scene_plan"] = portable_path(
            vector_scene_plan_path
        )
    if result.get("generated_vector_scene_preview_svg"):
        manifest["outputs"]["generated_vector_scene"] = portable_path(
            vector_scene_preview_path
        )
    if result.get("generated_image_bytes"):
        manifest["outputs"]["generated_layout_image"] = portable_path(generated_image_path)
    if result.get("generated_design_plate_bytes"):
        manifest["outputs"]["generated_design_plate"] = portable_path(
            generated_design_plate_path
        )
    if result.get("generated_design_plate_guide_bytes"):
        manifest["outputs"]["design_plate_guide"] = portable_path(
            generated_design_plate_guide_path
        )
    if result.get("background_focal_patch_mask_bytes"):
        manifest["outputs"]["background_focal_patch_mask"] = portable_path(
            background_focal_patch_mask_path
        )
    if result.get("background_focal_patch_candidate_bytes"):
        manifest["outputs"]["background_focal_patch_candidate"] = portable_path(
            background_focal_patch_candidate_path
        )
    if map_output_paths:
        manifest["outputs"]["map_images"] = {
            binding_id: portable_path(path)
            for binding_id, path in sorted(map_output_paths.items())
        }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render a fact-locked SVG infographic from a ClearVis Phase 3 Step 5 JSON handoff."
    )
    parser.add_argument("step5_json", type=Path)
    parser.add_argument("--step2-json", type=Path, default=None, help="Immutable retrieval snapshot; auto-discovered beside Step 5 when omitted.")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--layout-policy", choices=["strict", "tolerant", "adaptive"], default="tolerant")
    parser.add_argument("--tolerance", type=float, default=0.12)
    parser.add_argument(
        "--aesthetic-policy",
        choices=["off", "report", "enforce"],
        default="report",
        help=(
            "Measure region-level suitability, or enforce it as an acceptance "
            "gate after rendering."
        ),
    )
    parser.add_argument(
        "--target-display-width",
        type=int,
        default=DEFAULT_TARGET_DISPLAY_WIDTH,
        help="Review/delivery width used to calculate effective displayed fonts.",
    )
    parser.add_argument(
        "--decoration-model",
        default=DEFAULT_DECORATION_MODEL,
        help="OpenAI model used only for the structured decoration plan.",
    )
    parser.add_argument(
        "--compact-prompts",
        action="store_true",
        help=(
            "Use the experimental compact layout, style, and vector-scene prompt "
            "profile while keeping schemas and validators unchanged."
        ),
    )
    parser.add_argument(
        "--map-provider",
        choices=[DEFAULT_MAP_PROVIDER, "coordinate_inset"],
        default=DEFAULT_MAP_PROVIDER,
        help=(
            "Use an attributed Google Maps Static basemap when GOOGLE_API is "
            "available, or force the deterministic coordinate inset."
        ),
    )
    parser.add_argument(
        "--design-plate-profile",
        choices=sorted(DESIGN_PLATE_PROFILES),
        default=DEFAULT_DESIGN_PLATE_PROFILE,
        help=(
            "Choose renderer-owned exact panel surfaces or the earlier integrated "
            "editorial image-model treatment."
        ),
    )
    parser.add_argument(
        "--design-plate-max-attempts",
        type=int,
        default=2,
        help="Maximum image-generation attempts after OCR and legibility checks.",
    )
    parser.add_argument(
        "--design-plate-capacity-rebalance",
        action="store_true",
        help=(
            "Assign final text boxes by immutable payload demand and box capacity; "
            "available only with --design-plate-profile integrated_editorial."
        ),
    )
    parser.add_argument(
        "--creative-layout",
        action="store_true",
        help=(
            "Allow OpenAI to propose bounded mutable region geometry; facts, chart "
            "records, labels, and source text remain compiler-owned."
        ),
    )
    parser.add_argument(
        "--controlled-layout",
        action="store_true",
        help=(
            "Allow bounded LLM width/height adaptation while preserving the "
            "selected LayoutBank lanes and reading order. Implies --creative-layout."
        ),
    )
    parser.add_argument(
        "--compact-canvas",
        action="store_true",
        help=(
            "Shorten only a large unused tail after controlled refinement while "
            "preserving source width, content order, and non-footer geometry."
        ),
    )
    parser.add_argument(
        "--vector-scene",
        action="store_true",
        help=(
            "Use the selected LayoutBank page as a structural reference, generate "
            "a validated full-canvas text-free SVG scene, and compile immutable "
            "content above it. Implies --creative-layout."
        ),
    )
    parser.add_argument(
        "--layered-vector-scene",
        action="store_true",
        help=(
            "Use three SVG planes: generated background, exact ClearVis content, "
            "and renderer-masked foreground accents. Implies --vector-scene and "
            "--creative-layout."
        ),
    )
    parser.add_argument(
        "--integrated-editorial-scene",
        action="store_true",
        help=(
            "Use controlled LayoutBank adaptation, selective organic content surfaces, "
            "LLM-selected renderer material effects, and protected foreground accents. "
            "Implies --controlled-layout, --layered-vector-scene, --vector-scene, and "
            "--creative-layout."
        ),
    )
    parser.add_argument(
        "--canvas-catalog",
        type=Path,
        default=DEFAULT_LAYOUT_CANVAS_CATALOG,
        help="Packaged LayoutBank native page-size catalog.",
    )
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    use_layered_scene = (
        args.layered_vector_scene or args.integrated_editorial_scene
    )
    use_vector_scene = args.vector_scene or use_layered_scene
    use_controlled_layout = args.controlled_layout or args.integrated_editorial_scene
    use_structural_reference = use_vector_scene and not use_controlled_layout
    try:
        manifest = render_phase4_from_files(
            step5_path=args.step5_json,
            step2_path=args.step2_json,
            output_dir=args.output_dir,
            layout_policy=args.layout_policy,
            tolerance=args.tolerance,
            canvas_catalog_path=args.canvas_catalog,
            decoration_model=args.decoration_model,
            map_provider=args.map_provider,
            creative_layout=(
                args.creative_layout or use_vector_scene or use_controlled_layout
            ),
            structural_reference_layout=use_structural_reference,
            controlled_layout=use_controlled_layout,
            vector_scene=use_vector_scene,
            layered_vector_scene=use_layered_scene,
            integrated_editorial_scene=args.integrated_editorial_scene,
            compact_prompts=args.compact_prompts,
            aesthetic_policy=args.aesthetic_policy,
            target_display_width=args.target_display_width,
            design_plate_profile=args.design_plate_profile,
            design_plate_max_attempts=args.design_plate_max_attempts,
            design_plate_capacity_rebalance=(
                args.design_plate_capacity_rebalance
            ),
            compact_canvas=args.compact_canvas,
        )
    except (Phase4InputError, ValueError) as exc:
        raise SystemExit(f"Phase 4 render failed: {exc}") from exc
    if args.stdout:
        # ASCII escaping keeps structured CLI output portable on Windows code pages.
        print(json.dumps(manifest, ensure_ascii=True, indent=2))
    else:
        print(f"Rendered {manifest['outputs']['svg']}")
        print(f"Manifest {manifest['outputs']['manifest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
