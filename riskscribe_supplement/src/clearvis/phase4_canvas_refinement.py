"""Conservative canvas shortening after bounded layout refinement."""

from __future__ import annotations

from copy import deepcopy
from typing import Any


MIN_REMOVABLE_HEIGHT_FRACTION = 0.12
MAX_HEIGHT_REDUCTION_FRACTION = 0.35
CONTENT_TO_FOOTER_GAP_FRACTION = 0.035
BOTTOM_MARGIN_FRACTION = 0.025


def _box_with_vertical_coordinates(
    box: dict[str, Any],
    *,
    y1: float,
    y2: float,
) -> dict[str, float]:
    x1 = float(box.get("x1") or 0.0)
    x2 = float(box.get("x2") or 0.0)
    return {
        "x1": round(x1, 6),
        "y1": round(y1, 6),
        "x2": round(x2, 6),
        "y2": round(y2, 6),
        "width": round(max(0.0, x2 - x1), 6),
        "height": round(max(0.0, y2 - y1), 6),
    }


def _minimum_orientation_ratio(canvas: dict[str, Any]) -> float:
    width = float(canvas.get("width") or 1.0)
    height = float(canvas.get("height") or 1.0)
    orientation = str(canvas.get("orientation") or "")
    if orientation == "portrait":
        return min(1.0, width * 1.05 / height)
    if orientation == "square":
        return min(1.0, width / 1.10 / height)
    return 1.0 - MAX_HEIGHT_REDUCTION_FRACTION


def compact_canvas_after_layout(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
    canvas: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Remove only a large unused tail while retaining width and content order."""

    output_layout = deepcopy(layout)
    output_canvas = deepcopy(canvas)
    boxes = output_layout.get("boxes") or {}
    block_types = {
        str(binding.get("binding_id") or ""): str(
            binding.get("block_type") or ""
        )
        for binding in step5_payload.get("content_bindings") or []
    }
    non_footer_ids = [
        binding_id
        for binding_id in boxes
        if block_types.get(binding_id) != "footer"
    ]
    footer_ids = [
        binding_id
        for binding_id in boxes
        if block_types.get(binding_id) == "footer"
    ]
    if not non_footer_ids:
        audit = {
            "status": "not_applied",
            "reason": "no_non_footer_content",
            "original_height": int(canvas.get("height") or 0),
        }
        output_layout["canvas_compaction"] = audit
        return output_layout, output_canvas, audit

    last_content_bottom = max(
        float((boxes[binding_id] or {}).get("y2") or 0.0)
        for binding_id in non_footer_ids
    )
    footer_top = min(
        (
            float((boxes[binding_id] or {}).get("y1") or 1.0)
            for binding_id in footer_ids
        ),
        default=1.0,
    )
    unused_tail = max(0.0, footer_top - last_content_bottom)
    removable = max(0.0, unused_tail - CONTENT_TO_FOOTER_GAP_FRACTION)
    if removable < MIN_REMOVABLE_HEIGHT_FRACTION:
        audit = {
            "status": "not_applied",
            "reason": "unused_tail_below_threshold",
            "unused_tail_fraction": round(unused_tail, 6),
            "removable_height_fraction": round(removable, 6),
            "minimum_required_fraction": MIN_REMOVABLE_HEIGHT_FRACTION,
            "original_height": int(canvas.get("height") or 0),
        }
        output_layout["canvas_compaction"] = audit
        return output_layout, output_canvas, audit

    footer_heights = [
        max(
            0.0,
            float((boxes[binding_id] or {}).get("y2") or 0.0)
            - float((boxes[binding_id] or {}).get("y1") or 0.0),
        )
        for binding_id in footer_ids
    ]
    footer_height = max(footer_heights, default=0.0)
    desired_footer_top = last_content_bottom + CONTENT_TO_FOOTER_GAP_FRACTION
    desired_height_ratio = (
        desired_footer_top + footer_height + BOTTOM_MARGIN_FRACTION
    )
    minimum_ratio = max(
        1.0 - MAX_HEIGHT_REDUCTION_FRACTION,
        _minimum_orientation_ratio(canvas),
    )
    height_ratio = min(1.0, max(minimum_ratio, desired_height_ratio))
    if 1.0 - height_ratio < MIN_REMOVABLE_HEIGHT_FRACTION:
        audit = {
            "status": "not_applied",
            "reason": "orientation_or_reduction_limit_prevents_useful_trim",
            "unused_tail_fraction": round(unused_tail, 6),
            "minimum_height_ratio": round(minimum_ratio, 6),
            "candidate_height_ratio": round(height_ratio, 6),
            "original_height": int(canvas.get("height") or 0),
        }
        output_layout["canvas_compaction"] = audit
        return output_layout, output_canvas, audit

    for binding_id, box in list(boxes.items()):
        if binding_id in footer_ids:
            index = footer_ids.index(binding_id)
            source_height = footer_heights[index]
            absolute_y1 = desired_footer_top
            absolute_y2 = desired_footer_top + source_height
        else:
            absolute_y1 = float((box or {}).get("y1") or 0.0)
            absolute_y2 = float((box or {}).get("y2") or 0.0)
        boxes[binding_id] = _box_with_vertical_coordinates(
            box,
            y1=absolute_y1 / height_ratio,
            y2=absolute_y2 / height_ratio,
        )

    generated_image_box = output_layout.get("generated_image_box")
    if isinstance(generated_image_box, dict):
        output_layout["generated_image_box"] = _box_with_vertical_coordinates(
            generated_image_box,
            y1=float(generated_image_box.get("y1") or 0.0) / height_ratio,
            y2=float(generated_image_box.get("y2") or 0.0) / height_ratio,
        )

    original_width = int(canvas.get("width") or 1)
    original_height = int(canvas.get("height") or 1)
    new_height = max(1, round(original_height * height_ratio))
    coordinates = deepcopy(canvas.get("design_coordinate_space") or {})
    scale_to_native = float(coordinates.get("scale_to_native") or 1.0)
    coordinates["height"] = new_height / scale_to_native
    output_canvas.update(
        {
            "height": new_height,
            "aspect_ratio": original_width / new_height,
            "orientation": (
                "landscape"
                if original_width / new_height > 1.05
                else "portrait"
                if new_height / original_width > 1.05
                else "square"
            ),
            "size_source": "layoutbank_width_with_content_tail_compaction",
            "design_coordinate_space": coordinates,
            "view_box": [0, 0, original_width, new_height],
            "source_native_canvas": {
                "width": original_width,
                "height": original_height,
                "size_source": canvas.get("size_source"),
            },
        }
    )
    audit = {
        "status": "applied",
        "method": "unused_tail_crop_width_preserving_v1",
        "original_width": original_width,
        "original_height": original_height,
        "final_width": original_width,
        "final_height": new_height,
        "height_ratio": round(height_ratio, 6),
        "height_reduction_fraction": round(1.0 - height_ratio, 6),
        "unused_tail_fraction": round(unused_tail, 6),
        "source_order_preserved": True,
        "source_width_preserved": True,
        "non_footer_absolute_geometry_preserved": True,
        "footer_moved_only_to_close_removed_tail": True,
    }
    output_layout["canvas_compaction"] = audit
    return output_layout, output_canvas, audit
