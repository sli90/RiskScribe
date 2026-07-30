"""Deterministic Phase 4 aesthetic suitability measurements and gates."""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any


DEFAULT_TARGET_DISPLAY_WIDTH = 960
MAJOR_REGION_AREA_FRACTION = 0.08
MAJOR_UNUSED_AREA_FRACTION = 0.16
SEVERE_UNUSED_AREA_FRACTION = 0.30
MAX_TITLE_TO_ACTION_FONT_RATIO = 3.0
HARD_TITLE_TO_CRITICAL_FONT_RATIO = 4.5
SEVERE_DENSITY_RATIO = 0.35

ROLE_MINIMUM_EFFECTIVE_FONT_SIZE = {
    "title": 28.0,
    "primary_message": 16.0,
    "supporting_text": 14.0,
    "actions": 14.0,
    "source": 8.0,
}

ROLE_MINIMUM_DENSITY = {
    "hero": 0.35,
    "title": 0.05,
    "primary_message": 0.14,
    "supporting_text": 0.08,
    "actions": 0.12,
    "image": 0.65,
    "source": 0.0,
    "decorative": 0.0,
    "unused": 0.0,
}

BLOCKING_DENSITY_ROLES = {"hero", "primary_message", "actions", "image"}
VISUAL_BLOCK_TYPES = {"chart", "secondary_chart", "mini_chart", "map"}

FONT_CALIBRATION_PROFILE = {
    "profile": "v3c_provisional_delivery_scale_v1",
    "status": "provisional_pending_per_region_human_labels",
    "critical": {
        "hard_minimum_px": 12.0,
        "recommended_minimum_px": 14.0,
    },
    "important_supporting": {
        "hard_minimum_px": None,
        "recommended_minimum_px": 11.5,
    },
    "tertiary": {
        "hard_minimum_px": 6.5,
        "recommended_minimum_px": 8.0,
    },
}


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _bbox_area(bbox: dict[str, Any]) -> float:
    width = max(
        0.0,
        _as_float(bbox.get("width"), _as_float(bbox.get("x2")) - _as_float(bbox.get("x1"))),
    )
    height = max(
        0.0,
        _as_float(bbox.get("height"), _as_float(bbox.get("y2")) - _as_float(bbox.get("y1"))),
    )
    return width * height


def _flatten_text(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _flatten_text(child)]
    if isinstance(value, (list, tuple)):
        return [item for child in value for item in _flatten_text(child)]
    return [str(value)]


def _binding_text(binding: dict[str, Any]) -> str:
    values = _flatten_text(binding.get("content_payload"))
    if not values:
        values = _flatten_text(binding.get("content_summary"))
    return " ".join(item.strip() for item in values if item and item.strip())


def _binding_item_count(binding: dict[str, Any]) -> int:
    payload = binding.get("content_payload")
    return len(payload) if isinstance(payload, list) else 1


def classify_region_role(
    binding: dict[str, Any],
    *,
    annotation_index: int = 0,
) -> tuple[str, str]:
    """Return semantic region role and hierarchy role for one locked binding."""

    block_type = str(binding.get("block_type") or "").lower()
    story_role = str(binding.get("story_role") or "").lower()
    block_id = str(binding.get("block_id") or "").lower()
    if block_type == "headline":
        return "title", "hero"
    if block_type in VISUAL_BLOCK_TYPES:
        return "hero", "hero"
    if block_type == "kpi" or block_type == "threshold_scale":
        return "primary_message", "hero"
    if block_type in {"checklist", "action_text"} or story_role == "action":
        return "actions", "primary"
    if block_type == "footer" or story_role == "source":
        return "source", "tertiary"
    if block_type == "annotation":
        primary_signal = (
            annotation_index == 0
            or "deck" in block_id
            or "warning" in block_id
            or "primary" in block_id
        )
        return (
            ("primary_message", "primary")
            if primary_signal
            else ("supporting_text", "secondary")
        )
    return "supporting_text", "secondary"


def classify_text_importance(binding: dict[str, Any]) -> str:
    """Classify legibility severity without changing semantic content."""

    explicit = str(binding.get("atom_importance") or "").lower()
    if explicit in {"critical", "important_supporting", "tertiary"}:
        return explicit
    block_type = str(binding.get("block_type") or "").lower()
    story_role = str(binding.get("story_role") or "").lower()
    atom_role = str(binding.get("atom_role") or "").upper()
    if block_type in {"kpi", "threshold_scale"} or atom_role in {
        "PRIMARY_WARNING",
        "STATISTIC",
    }:
        return "critical"
    if block_type in {"checklist", "action_text"} or story_role == "action":
        return "critical" if binding.get("required", True) else "important_supporting"
    if block_type == "footer" or story_role == "source":
        return "tertiary"
    return "important_supporting"


def _estimated_text_footprint(
    binding: dict[str, Any],
    typography: dict[str, Any],
    box_width: float,
    box_height: float,
) -> float:
    font_size = max(1.0, _as_float(typography.get("font_size"), 12.0))
    line_count = max(1, int(_as_float(typography.get("line_count"), 1.0)))
    text = _binding_text(binding)
    character_count = max(1, len(text))
    average_line_characters = max(1.0, character_count / line_count)
    estimated_width = min(
        box_width * 0.94,
        max(font_size * 2.0, average_line_characters * font_size * 0.54),
    )
    line_height_ratio = 1.18
    estimated_height = min(
        box_height,
        line_count * font_size * line_height_ratio,
    )
    block_type = str(binding.get("block_type") or "").lower()
    if block_type in {"checklist", "action_text"}:
        item_count = _binding_item_count(binding)
        heading_height = max(12.0, min(26.0, font_size * 1.25))
        marker_area = item_count * (font_size * 0.82) ** 2
        return min(
            box_width * box_height,
            estimated_width * min(box_height, estimated_height + heading_height)
            + marker_area,
        )
    if block_type == "kpi":
        return min(box_width * box_height, estimated_width * estimated_height * 1.35)
    return min(box_width * box_height, estimated_width * estimated_height)


def _foreground_diagnostics(contract: dict[str, Any] | None) -> dict[str, Any]:
    contract = contract or {}
    validation = contract.get("validation") or {}
    rejection_log = deepcopy(contract.get("rejection_log") or [])
    status = str(contract.get("status") or "not_requested")
    foreground_count = int(validation.get("foreground_accent_layer_count") or 0) + int(
        validation.get("foreground_illustration_layer_count") or 0
    )
    retained = status == "generated" and foreground_count > 0
    latest_reason = rejection_log[-1].get("reason") if rejection_log else None
    if latest_reason is None and status == "failed_fallback":
        latest_reason = contract.get("error") or contract.get("reason")
    return {
        "foreground_retained": retained,
        "foreground_status": status,
        "foreground_layer_count": foreground_count,
        "foreground_attempt_count": int(contract.get("attempt_count") or 0),
        "foreground_repair_applied": int(contract.get("attempt_count") or 0) > 1,
        "foreground_rejection_reason": latest_reason,
        "foreground_rejection_log": rejection_log,
    }


def audit_aesthetic_suitability(
    *,
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
    typography_audit: list[dict[str, Any]],
    generated_vector_scene_contract: dict[str, Any] | None = None,
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
    manual_rating: str | None = None,
) -> dict[str, Any]:
    """Measure semantic density and displayed legibility without image judgment."""

    target_display_width = max(320, int(target_display_width))
    native_width = max(1.0, _as_float(canvas.get("width"), 1.0))
    native_height = max(1.0, _as_float(canvas.get("height"), 1.0))
    coordinates = canvas.get("design_coordinate_space") or {}
    design_width = max(1.0, _as_float(coordinates.get("width"), 1200.0))
    design_height = max(1.0, _as_float(coordinates.get("height"), 1200.0))
    scale_to_native = max(1e-9, _as_float(coordinates.get("scale_to_native"), native_width / design_width))
    final_display_scale = target_display_width / native_width
    design_to_display_scale = final_display_scale * scale_to_native
    typography_by_id = {
        str(item.get("binding_id")): item for item in typography_audit
    }
    bindings = sorted(
        step5_payload.get("content_bindings") or [],
        key=lambda item: int(item.get("story_order_index") or 0),
    )
    annotation_index = 0
    regions: list[dict[str, Any]] = []
    blocking_reasons: list[str] = []
    warning_reasons: list[str] = []
    effective_font_sizes: dict[str, float | None] = {}
    regional_density: dict[str, float] = {}
    text_footprint_area = 0.0
    image_area_ratio = 0.0
    role_fonts: dict[str, list[float]] = {}

    for binding in bindings:
        binding_id = str(binding.get("binding_id") or "")
        bbox = (layout.get("boxes") or {}).get(binding_id)
        if not bbox:
            continue
        block_type = str(binding.get("block_type") or "").lower()
        role, hierarchy_role = classify_region_role(
            binding,
            annotation_index=annotation_index,
        )
        importance = classify_text_importance(binding)
        if block_type == "annotation":
            annotation_index += 1
        normalized_area = _bbox_area(bbox)
        box_width = max(1.0, _as_float(bbox.get("width")) * design_width)
        box_height = max(1.0, _as_float(bbox.get("height")) * design_height)
        box_area = box_width * box_height
        typography = typography_by_id.get(binding_id) or {}
        font_size_declared = (
            _as_float(typography.get("font_size")) if typography else None
        )
        element_transform_scale = max(
            1e-9,
            _as_float(typography.get("element_transform_scale"), 1.0),
        )
        local_group_transform_scale = max(
            1e-9,
            _as_float(typography.get("local_group_transform_scale"), 1.0),
        )
        native_font_size = (
            font_size_declared
            * element_transform_scale
            * local_group_transform_scale
            * scale_to_native
            if font_size_declared is not None
            else None
        )
        effective_font_size = (
            native_font_size * final_display_scale
            if native_font_size is not None
            else None
        )
        recommended_font = max(
            ROLE_MINIMUM_EFFECTIVE_FONT_SIZE.get(role, 0.0),
            float(
                FONT_CALIBRATION_PROFILE[importance]["recommended_minimum_px"]
                or 0.0
            ),
        )
        hard_minimum_font = FONT_CALIBRATION_PROFILE[importance][
            "hard_minimum_px"
        ]
        font_hard_failed = (
            hard_minimum_font is not None
            and effective_font_size is not None
            and effective_font_size + 1e-9 < float(hard_minimum_font)
        )
        font_warning = (
            effective_font_size is not None
            and effective_font_size + 1e-9 < recommended_font
        )
        if block_type in VISUAL_BLOCK_TYPES:
            meaningful_area = box_area * 0.90
        else:
            meaningful_area = _estimated_text_footprint(
                binding,
                typography,
                box_width,
                box_height,
            )
            text_footprint_area += meaningful_area
        density = min(1.0, meaningful_area / box_area) if box_area else 0.0
        minimum_density = ROLE_MINIMUM_DENSITY[role]
        major_region = normalized_area >= MAJOR_REGION_AREA_FRACTION
        density_gate_applies = role in BLOCKING_DENSITY_ROLES and major_region
        density_warning = density_gate_applies and density + 1e-9 < minimum_density
        density_hard_failed = (
            density_gate_applies
            and bool(binding.get("required", True))
            and density + 1e-9 < minimum_density * SEVERE_DENSITY_RATIO
        )
        density_passed = not density_hard_failed
        failures: list[str] = []
        region_warnings: list[str] = []
        if font_hard_failed:
            failures.append("effective_font_too_small")
            blocking_reasons.append(
                f"{binding_id} ({role}, {importance}) effective font "
                f"{effective_font_size:.2f}px is below the hard minimum "
                f"{float(hard_minimum_font):.2f}px at {target_display_width}px display width"
            )
        elif font_warning:
            region_warnings.append("effective_font_below_recommended")
            warning_reasons.append(
                f"{binding_id} ({role}, {importance}) effective font "
                f"{effective_font_size:.2f}px is below the provisional recommended "
                f"size {recommended_font:.2f}px"
            )
        if density_hard_failed:
            failures.append("major_region_underfilled")
            blocking_reasons.append(
                f"{binding_id} ({role}) density {density:.3f} is severely below "
                f"{minimum_density:.3f} for a required major semantic region"
            )
        elif density_warning:
            region_warnings.append("major_region_density_below_recommended")
            warning_reasons.append(
                f"{binding_id} ({role}) density {density:.3f} is below the "
                f"recommended {minimum_density:.3f}"
            )
        if effective_font_size is not None:
            role_fonts.setdefault(role, []).append(effective_font_size)
        effective_font_sizes[binding_id] = (
            round(effective_font_size, 3)
            if effective_font_size is not None
            else None
        )
        regional_density[binding_id] = round(density, 6)
        regions.append(
            {
                "binding_id": binding_id,
                "block_type": block_type,
                "region_role": role,
                "hierarchy_role": hierarchy_role,
                "importance": importance,
                "bbox_norm": deepcopy(bbox),
                "area_fraction": round(normalized_area, 6),
                "major_region": major_region,
                "font_size_declared_units": (
                    round(font_size_declared, 3)
                    if font_size_declared is not None
                    else None
                ),
                "font_size_design_units": (
                    round(font_size_declared, 3)
                    if font_size_declared is not None
                    else None
                ),
                "element_transform_scale": round(element_transform_scale, 8),
                "local_group_transform_scale": round(
                    local_group_transform_scale,
                    8,
                ),
                "root_to_native_scale": round(scale_to_native, 8),
                "font_size_native_px": (
                    round(native_font_size, 3)
                    if native_font_size is not None
                    else None
                ),
                "effective_font_size_px": effective_font_sizes[binding_id],
                "hard_minimum_effective_font_size_px": hard_minimum_font,
                "recommended_effective_font_size_px": recommended_font,
                "minimum_effective_font_size_px": recommended_font,
                "effective_font_gate_passed": not font_hard_failed,
                "effective_font_warning": font_warning,
                "estimated_meaningful_area_design": round(meaningful_area, 3),
                "usable_region_area_design": round(box_area, 3),
                "regional_density": round(density, 6),
                "minimum_regional_density": minimum_density,
                "density_gate_applies": density_gate_applies,
                "regional_density_gate_passed": density_passed,
                "status": (
                    "fail"
                    if failures
                    else "warning"
                    if region_warnings
                    else "pass"
                ),
                "failures": failures,
                "warnings": region_warnings,
            }
        )

    generated_image_box = layout.get("generated_image_box") or {}
    if generated_image_box:
        image_area_ratio = _bbox_area(generated_image_box)
        regions.append(
            {
                "binding_id": "__mutable_image_slot__",
                "block_type": "image",
                "region_role": "image",
                "hierarchy_role": "hero",
                "importance": "important_supporting",
                "bbox_norm": deepcopy(generated_image_box),
                "area_fraction": round(image_area_ratio, 6),
                "major_region": image_area_ratio >= MAJOR_REGION_AREA_FRACTION,
                "font_size_design_units": None,
                "font_size_native_px": None,
                "effective_font_size_px": None,
                "minimum_effective_font_size_px": None,
                "effective_font_gate_passed": True,
                "estimated_meaningful_area_design": round(
                    image_area_ratio * design_width * design_height,
                    3,
                ),
                "usable_region_area_design": round(
                    image_area_ratio * design_width * design_height,
                    3,
                ),
                "regional_density": 1.0,
                "minimum_regional_density": ROLE_MINIMUM_DENSITY["image"],
                "density_gate_applies": image_area_ratio >= MAJOR_REGION_AREA_FRACTION,
                "regional_density_gate_passed": True,
                "status": "pass",
                "failures": [],
            }
        )

    empty_audit = layout.get("empty_region_audit") or {}
    empty_box = empty_audit.get("largest_empty_rectangle") or {}
    empty_area = _bbox_area(empty_box)
    if empty_box:
        regions.append(
            {
                "binding_id": "__largest_unused_region__",
                "block_type": "unused",
                "region_role": "unused",
                "hierarchy_role": "none",
                "importance": "tertiary",
                "bbox_norm": deepcopy(empty_box),
                "area_fraction": round(empty_area, 6),
                "major_region": empty_area >= MAJOR_UNUSED_AREA_FRACTION,
                "regional_density": 0.0,
                "minimum_regional_density": 0.0,
                "density_gate_applies": False,
                "regional_density_gate_passed": True,
                "status": "diagnostic",
                "failures": [],
            }
        )
        if empty_area >= SEVERE_UNUSED_AREA_FRACTION:
            blocking_reasons.append(
                f"largest unused interior region occupies {empty_area:.3f} of the canvas, "
                f"exceeding the severe threshold {SEVERE_UNUSED_AREA_FRACTION:.3f}"
            )
        elif empty_area >= MAJOR_UNUSED_AREA_FRACTION:
            warning_reasons.append(
                f"largest unused interior region occupies {empty_area:.3f} of the canvas, "
                f"exceeding the recommended {MAJOR_UNUSED_AREA_FRACTION:.3f}"
            )

    title_font = max(role_fonts.get("title") or [0.0])
    action_font = min(role_fonts.get("actions") or [0.0])
    title_to_action_ratio = (
        title_font / action_font if title_font > 0 and action_font > 0 else None
    )
    hierarchy_warning = (
        title_to_action_ratio is not None
        and title_to_action_ratio > MAX_TITLE_TO_ACTION_FONT_RATIO
    )
    hierarchy_hard_failed = (
        title_to_action_ratio is not None
        and title_to_action_ratio > HARD_TITLE_TO_CRITICAL_FONT_RATIO
    )
    hierarchy_passed = not hierarchy_hard_failed
    if hierarchy_hard_failed:
        blocking_reasons.append(
            f"title-to-critical-action effective font ratio {title_to_action_ratio:.3f} "
            f"exceeds the hard maximum {HARD_TITLE_TO_CRITICAL_FONT_RATIO:.3f}"
        )
    elif hierarchy_warning:
        warning_reasons.append(
            f"title-to-action effective font ratio {title_to_action_ratio:.3f} exceeds "
            f"the recommended {MAX_TITLE_TO_ACTION_FONT_RATIO:.3f}"
        )
    hierarchy_recommended_passed = (
        title_to_action_ratio is None
        or title_to_action_ratio <= MAX_TITLE_TO_ACTION_FONT_RATIO
    )

    foreground = _foreground_diagnostics(generated_vector_scene_contract)
    unique_reasons = list(dict.fromkeys(blocking_reasons))
    unique_warnings = list(dict.fromkeys(warning_reasons))
    canvas_area = design_width * design_height
    return {
        "schema": "clearvis_phase4_aesthetic_suitability_v2",
        "method": "importance_aware_semantic_density_and_transform_legibility_v2",
        "status": "pass" if not unique_reasons else "fail",
        "layout_id": (
            (step5_payload.get("scaffold") or {}).get("document_id")
            or canvas.get("document_id")
        ),
        "canvas_width": int(native_width),
        "canvas_height": int(native_height),
        "target_display_width": target_display_width,
        "final_display_scale": round(final_display_scale, 8),
        "design_to_display_scale": round(design_to_display_scale, 8),
        "effective_font_equation": (
            "F_effective = F_declared * S_element * S_local_groups * "
            "S_root_to_native * (W_delivery / W_canvas)"
        ),
        "regions": regions,
        "effective_font_sizes": effective_font_sizes,
        "regional_density": regional_density,
        "image_area_ratio": round(image_area_ratio, 6),
        "text_area_ratio": round(text_footprint_area / canvas_area, 6),
        **foreground,
        "hierarchy": {
            "title_effective_font_size_px": round(title_font, 3) if title_font else None,
            "action_effective_font_size_px": round(action_font, 3) if action_font else None,
            "title_to_action_font_ratio": (
                round(title_to_action_ratio, 6)
                if title_to_action_ratio is not None
                else None
            ),
            "maximum_title_to_action_font_ratio": MAX_TITLE_TO_ACTION_FONT_RATIO,
            "hard_maximum_title_to_critical_font_ratio": (
                HARD_TITLE_TO_CRITICAL_FONT_RATIO
            ),
            "passed": hierarchy_passed,
            "recommended_passed": hierarchy_recommended_passed,
            "warning": hierarchy_warning,
        },
        "thresholds": {
            "minimum_effective_font_size_px": deepcopy(
                ROLE_MINIMUM_EFFECTIVE_FONT_SIZE
            ),
            "minimum_regional_density": deepcopy(ROLE_MINIMUM_DENSITY),
            "major_region_area_fraction": MAJOR_REGION_AREA_FRACTION,
            "major_unused_area_fraction": MAJOR_UNUSED_AREA_FRACTION,
            "severe_unused_area_fraction": SEVERE_UNUSED_AREA_FRACTION,
            "severe_density_ratio": SEVERE_DENSITY_RATIO,
        },
        "font_calibration_profile": deepcopy(FONT_CALIBRATION_PROFILE),
        "acceptance_policy": {
            "technical_validity": "handled_by_phase4_compatibility_gate",
            "critical_legibility": "hard_failure",
            "important_supporting_legibility": "warning",
            "tertiary_legibility": "hard_only_below_unreadable_minimum",
            "regional_density": "warning_unless_severely_underfilled_required_region",
            "hierarchy": "warning_unless_critical_content_is_visually_tertiary",
        },
        "blocking_reasons": unique_reasons,
        "hard_failures": unique_reasons,
        "warnings": unique_warnings,
        "manual_rating": manual_rating,
        "scope_note": (
            "This deterministic gate measures displayed text scale, semantic-region "
            "occupancy, and hierarchy. It does not replace human visual judgment."
        ),
    }
