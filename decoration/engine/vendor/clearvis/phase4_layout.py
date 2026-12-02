"""Bounded template fitting and audited adaptive reflow for Phase 4."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


PAGE_MARGIN = 0.035
ELASTIC_VERTICAL_GAP = 0.014
ELASTIC_HORIZONTAL_GAP = 0.008
MAX_CONTENT_OVERLAP_FRACTION = 0.08
MAX_INTERIOR_VERTICAL_GAP = 0.20
MAX_EMPTY_INTERIOR_RECT_FRACTION = 0.28
MIN_NON_FOOTER_VERTICAL_COVERAGE = 0.45
MUTABLE_IMAGE_SLOT_ID = "__mutable_image_slot__"
ELASTIC_ROLE_WEIGHTS = {
    "chart": 4.8,
    "secondary_chart": 4.0,
    "mini_chart": 3.2,
    "map": 4.2,
    "headline": 3.4,
    "checklist": 2.4,
    "action_text": 2.4,
    "annotation": 1.8,
    "threshold_scale": 2.2,
    "kpi": 1.6,
}


@dataclass(frozen=True)
class Box:
    x1: float
    y1: float
    x2: float
    y2: float

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "Box":
        return cls(
            float(value.get("x1", 0)),
            float(value.get("y1", 0)),
            float(value.get("x2", 0)),
            float(value.get("y2", 0)),
        ).clamp(0.0)

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2

    @property
    def area(self) -> float:
        return self.width * self.height

    def clamp(self, margin: float = 0.0) -> "Box":
        x1 = min(max(float(self.x1), margin), 1 - margin)
        y1 = min(max(float(self.y1), margin), 1 - margin)
        x2 = min(max(float(self.x2), x1), 1 - margin)
        y2 = min(max(float(self.y2), y1), 1 - margin)
        return Box(x1, y1, x2, y2)

    def expanded(self, min_width: float, min_height: float) -> "Box":
        width = max(self.width, min_width)
        height = max(self.height, min_height)
        x1 = self.cx - width / 2
        x2 = self.cx + width / 2
        y1 = self.cy - height / 2
        y2 = self.cy + height / 2
        if x1 < PAGE_MARGIN:
            x2 += PAGE_MARGIN - x1
            x1 = PAGE_MARGIN
        if x2 > 1 - PAGE_MARGIN:
            x1 -= x2 - (1 - PAGE_MARGIN)
            x2 = 1 - PAGE_MARGIN
        if y1 < PAGE_MARGIN:
            y2 += PAGE_MARGIN - y1
            y1 = PAGE_MARGIN
        if y2 > 1 - PAGE_MARGIN:
            y1 -= y2 - (1 - PAGE_MARGIN)
            y2 = 1 - PAGE_MARGIN
        return Box(x1, y1, x2, y2).clamp(PAGE_MARGIN)

    def intersection_area(self, other: "Box") -> float:
        width = max(0.0, min(self.x2, other.x2) - max(self.x1, other.x1))
        height = max(0.0, min(self.y2, other.y2) - max(self.y1, other.y1))
        return width * height

    def iou(self, other: "Box") -> float:
        intersection = self.intersection_area(other)
        union = self.area + other.area - intersection
        return intersection / union if union > 0 else 0.0

    def edge_shift(self, other: "Box") -> float:
        return max(
            abs(self.x1 - other.x1),
            abs(self.y1 - other.y1),
            abs(self.x2 - other.x2),
            abs(self.y2 - other.y2),
        )

    def as_dict(self) -> dict[str, float]:
        return {
            "x1": round(self.x1, 6),
            "y1": round(self.y1, 6),
            "x2": round(self.x2, 6),
            "y2": round(self.y2, 6),
            "width": round(self.width, 6),
            "height": round(self.height, 6),
        }


MINIMUM_BOX_SIZE = {
    "headline": (0.32, 0.075),
    "kpi": (0.28, 0.085),
    "chart": (0.38, 0.28),
    "secondary_chart": (0.32, 0.22),
    "mini_chart": (0.24, 0.17),
    "map": (0.24, 0.24),
    "annotation": (0.38, 0.065),
    "threshold_scale": (0.38, 0.12),
    "action_text": (0.30, 0.11),
    "checklist": (0.30, 0.12),
    "footer": (0.18, 0.022),
}


def original_boxes(step5_payload: dict[str, Any]) -> dict[str, Box]:
    output = {}
    for binding in step5_payload.get("content_bindings") or []:
        region = binding.get("region") or {}
        bbox = region.get("bbox_norm") or {}
        if bbox:
            output[str(binding.get("binding_id"))] = Box.from_mapping(bbox)
    return output


def expanded_template_boxes(
    step5_payload: dict[str, Any],
    boxes: dict[str, Box],
) -> dict[str, Box]:
    output = dict(boxes)
    for binding in step5_payload.get("content_bindings") or []:
        binding_id = str(binding.get("binding_id"))
        if binding_id not in output:
            continue
        minimum = MINIMUM_BOX_SIZE.get(str(binding.get("block_type")), (0.22, 0.055))
        output[binding_id] = output[binding_id].expanded(*minimum)
    return output


def _payload_text_length(binding: dict[str, Any]) -> int:
    payload = binding.get("content_payload")
    if isinstance(payload, list):
        return sum(len(str(item)) for item in payload)
    if isinstance(payload, dict):
        return len(str(binding.get("content_summary") or ""))
    return len(str(payload or binding.get("content_summary") or ""))


def content_minimum(binding: dict[str, Any]) -> tuple[float, float]:
    block_type = str(binding.get("block_type") or "")
    width, height = MINIMUM_BOX_SIZE.get(block_type, (0.22, 0.055))
    if block_type == "footer":
        width = min(0.88, max(width, 0.04 + 0.006 * _payload_text_length(binding)))
    elif block_type in {"checklist", "action_text"}:
        payload = binding.get("content_payload")
        item_count = len(payload) if isinstance(payload, list) else 1
        height = min(0.19, max(height, 0.035 + 0.04 * item_count))
    elif block_type in {"annotation", "threshold_scale"}:
        height = min(0.12, max(height, 0.045 + 0.00055 * _payload_text_length(binding)))
    return width, height


_content_minimum = content_minimum


def _anchored_expand(box: Box, min_width: float, min_height: float) -> Box:
    """Expand locally while preserving the source region's page-side anchor."""

    width = max(box.width, min_width)
    height = max(box.height, min_height)
    if box.cx < 0.42:
        x1 = max(PAGE_MARGIN, box.x1)
        x2 = min(1 - PAGE_MARGIN, x1 + width)
        x1 = x2 - width
    elif box.cx > 0.58:
        x2 = min(1 - PAGE_MARGIN, box.x2)
        x1 = max(PAGE_MARGIN, x2 - width)
        x2 = x1 + width
    else:
        x1 = box.cx - width / 2
        x2 = box.cx + width / 2
        if x1 < PAGE_MARGIN:
            x2 += PAGE_MARGIN - x1
            x1 = PAGE_MARGIN
        if x2 > 1 - PAGE_MARGIN:
            x1 -= x2 - (1 - PAGE_MARGIN)
            x2 = 1 - PAGE_MARGIN

    if box.cy < 0.18:
        y1 = max(PAGE_MARGIN, box.y1)
        y2 = min(1 - PAGE_MARGIN, y1 + height)
        y1 = y2 - height
    elif box.cy > 0.82:
        bottom_margin = 0.015
        y2 = min(1 - bottom_margin, box.y2)
        y1 = max(PAGE_MARGIN, y2 - height)
        y2 = y1 + height
    else:
        y1 = box.cy - height / 2
        y2 = box.cy + height / 2
        if y1 < PAGE_MARGIN:
            y2 += PAGE_MARGIN - y1
            y1 = PAGE_MARGIN
        if y2 > 1 - PAGE_MARGIN:
            y1 -= y2 - (1 - PAGE_MARGIN)
            y2 = 1 - PAGE_MARGIN
    return Box(x1, y1, x2, y2).clamp(0.0)


def _horizontal_overlap(left: Box, right: Box) -> float:
    overlap = max(0.0, min(left.x2, right.x2) - max(left.x1, right.x1))
    return overlap / max(1e-9, min(left.width, right.width))


def fit_template_boxes(
    step5_payload: dict[str, Any],
    original: dict[str, Box],
) -> dict[str, Box]:
    """Fit content locally without replacing the selected LayoutBank topology."""

    bindings = step5_payload.get("content_bindings") or []
    by_id = {str(item.get("binding_id")): item for item in bindings}
    output = {
        binding_id: _anchored_expand(box, *_content_minimum(by_id[binding_id]))
        for binding_id, box in original.items()
        if binding_id in by_id
    }

    footer_ids = [
        str(item.get("binding_id")) for item in bindings
        if item.get("block_type") == "footer" and str(item.get("binding_id")) in output
    ]
    stack_ids = [
        str(item.get("binding_id")) for item in bindings
        if item.get("block_type") in {"annotation", "checklist", "action_text"}
        and str(item.get("binding_id")) in output
    ]
    if not stack_ids:
        return output

    gap = 0.006
    footer_top = min((output[item].y1 for item in footer_ids), default=1 - PAGE_MARGIN) - gap
    first_stack_original_y = min(original[item].cy for item in stack_ids)
    blockers = [
        box for binding_id, box in output.items()
        if binding_id not in stack_ids
        and binding_id not in footer_ids
        and original.get(binding_id, box).cy < first_stack_original_y
        and any(_horizontal_overlap(box, output[stack_id]) > 0.20 for stack_id in stack_ids)
    ]
    available_top = max((box.y2 for box in blockers), default=PAGE_MARGIN) + gap
    available_height = max(0.0, footer_top - available_top)
    desired_heights = [output[item].height for item in stack_ids]
    desired_total = sum(desired_heights) + gap * max(0, len(stack_ids) - 1)
    if desired_total > available_height and desired_heights:
        content_space = max(0.0, available_height - gap * max(0, len(stack_ids) - 1))
        minimums = [0.06 if by_id[item].get("block_type") == "annotation" else 0.10 for item in stack_ids]
        minimum_total = sum(minimums)
        if content_space >= minimum_total:
            excess = max(0.0, content_space - minimum_total)
            desired_excess = sum(
                max(0.0, desired - minimum)
                for desired, minimum in zip(desired_heights, minimums)
            )
            desired_heights = [
                minimum + (
                    excess * max(0.0, desired - minimum) / desired_excess
                    if desired_excess > 0 else 0.0
                )
                for desired, minimum in zip(desired_heights, minimums)
            ]
        else:
            scale = content_space / max(1e-9, minimum_total)
            desired_heights = [minimum * scale for minimum in minimums]

    stack_height = sum(desired_heights) + gap * max(0, len(stack_ids) - 1)
    cursor = max(available_top, footer_top - stack_height)
    for binding_id, height in zip(stack_ids, desired_heights):
        current = output[binding_id]
        output[binding_id] = Box(current.x1, cursor, current.x2, cursor + height)
        cursor += height + gap
    return output


def _elastic_stack(
    binding_ids: list[str],
    *,
    top: float,
    bottom: float,
    fitted: dict[str, Box],
    original: dict[str, Box],
    by_id: dict[str, dict[str, Any]],
) -> tuple[dict[str, Box], dict[str, Any]]:
    """Fill one source-derived column while preserving its vertical order."""

    ordered = sorted(binding_ids, key=lambda item: (original[item].cy, original[item].cx))
    gap_total = ELASTIC_VERTICAL_GAP * max(0, len(ordered) - 1)
    available_height = max(0.0, bottom - top - gap_total)
    minimums = [_content_minimum(by_id[item])[1] for item in ordered]
    minimum_total = sum(minimums)
    if minimum_total > available_height and minimum_total > 0:
        scale = available_height / minimum_total
        heights = [value * scale for value in minimums]
    else:
        extra = max(0.0, available_height - minimum_total)
        weights = [
            ELASTIC_ROLE_WEIGHTS.get(str(by_id[item].get("block_type") or ""), 1.0)
            for item in ordered
        ]
        weight_total = sum(weights) or 1.0
        heights = [
            minimum + extra * weight / weight_total
            for minimum, weight in zip(minimums, weights)
        ]

    lane_x1 = min(fitted[item].x1 for item in ordered)
    lane_x2 = max(fitted[item].x2 for item in ordered)
    output: dict[str, Box] = {}
    cursor = top
    for binding_id, height in zip(ordered, heights):
        output[binding_id] = Box(lane_x1, cursor, lane_x2, cursor + height)
        cursor += height + ELASTIC_VERTICAL_GAP

    return output, {
        "binding_ids": ordered,
        "x1": round(lane_x1, 6),
        "x2": round(lane_x2, 6),
        "top": round(top, 6),
        "bottom": round(bottom, 6),
        "filled_height": round(max(0.0, bottom - top), 6),
    }


def elastic_template_boxes(
    step5_payload: dict[str, Any],
    original: dict[str, Box],
    fitted: dict[str, Box],
    *,
    tolerance: float,
) -> tuple[dict[str, Box], dict[str, Any]]:
    """Expand bound regions inside lanes inferred from the selected template."""

    bindings = step5_payload.get("content_bindings") or []
    by_id = {
        str(item.get("binding_id")): item
        for item in bindings
        if str(item.get("binding_id")) in fitted
    }
    footer_ids = [
        binding_id
        for binding_id, binding in by_id.items()
        if binding.get("block_type") == "footer"
    ]
    top_band_ids = [
        binding_id
        for binding_id, binding in by_id.items()
        if binding.get("block_type") == "kpi"
        and original[binding_id].cy < 0.24
        and fitted[binding_id].width >= 0.45
    ]
    core_ids = [
        binding_id
        for binding_id in by_id
        if binding_id not in footer_ids and binding_id not in top_band_ids
    ]

    def not_applied(reason: str) -> tuple[dict[str, Box], dict[str, Any]]:
        return dict(fitted), {
            "applied": False,
            "strategy": "local_template_fit",
            "reason": reason,
            "lane_assignments": {},
            "lanes": {},
            "topology_checks": {
                "lane_membership_preserved": True,
                "vertical_order_preserved": True,
                "native_canvas_preserved": True,
            },
        }

    if any(original[item].width >= 0.72 for item in core_ids):
        return not_applied("a spanning core region prevents a two-column elastic fill")

    left_ids = [item for item in core_ids if original[item].cx < 0.5]
    right_ids = [item for item in core_ids if original[item].cx >= 0.5]
    if not left_ids or not right_ids:
        return not_applied("the selected template does not expose two populated side lanes")

    elastic_fitted = dict(fitted)
    left_x1 = min(fitted[item].x1 for item in left_ids)
    left_x2 = max(fitted[item].x2 for item in left_ids)
    right_x1 = min(fitted[item].x1 for item in right_ids)
    right_x2 = max(fitted[item].x2 for item in right_ids)
    gutter_repair = {
        "applied": False,
        "maximum_edge_shift": 0.0,
        "tolerance": tolerance,
        "gap": ELASTIC_HORIZONTAL_GAP,
    }
    if left_x2 + ELASTIC_HORIZONTAL_GAP > right_x1:
        left_minimum = max(_content_minimum(by_id[item])[0] for item in left_ids)
        right_minimum = max(_content_minimum(by_id[item])[0] for item in right_ids)
        minimum_left_x2 = left_x1 + left_minimum
        maximum_left_x2 = right_x2 - right_minimum - ELASTIC_HORIZONTAL_GAP
        if minimum_left_x2 > maximum_left_x2:
            return not_applied(
                "source lanes cannot provide minimum content widths and a safe gutter"
            )

        repaired_left_x2 = min(max(left_x2, minimum_left_x2), maximum_left_x2)
        repaired_right_x1 = repaired_left_x2 + ELASTIC_HORIZONTAL_GAP
        maximum_edge_shift = max(
            abs(repaired_left_x2 - left_x2),
            abs(repaired_right_x1 - right_x1),
        )
        if maximum_edge_shift > tolerance:
            return not_applied(
                "source lane gutter requires a repair beyond the layout tolerance"
            )

        for binding_id in left_ids:
            box = fitted[binding_id]
            elastic_fitted[binding_id] = Box(left_x1, box.y1, repaired_left_x2, box.y2)
        for binding_id in right_ids:
            box = fitted[binding_id]
            elastic_fitted[binding_id] = Box(repaired_right_x1, box.y1, right_x2, box.y2)
        gutter_repair = {
            "applied": True,
            "original_left_x2": round(left_x2, 6),
            "original_right_x1": round(right_x1, 6),
            "repaired_left_x2": round(repaired_left_x2, 6),
            "repaired_right_x1": round(repaired_right_x1, 6),
            "maximum_edge_shift": round(maximum_edge_shift, 6),
            "tolerance": tolerance,
            "gap": ELASTIC_HORIZONTAL_GAP,
        }

    top = (
        max(fitted[item].y2 for item in top_band_ids) + ELASTIC_VERTICAL_GAP
        if top_band_ids
        else PAGE_MARGIN
    )
    bottom = (
        min(fitted[item].y1 for item in footer_ids) - ELASTIC_VERTICAL_GAP
        if footer_ids
        else 1 - PAGE_MARGIN
    )
    if bottom - top < 0.28:
        return not_applied("the selected template has insufficient vertical content space")

    output = dict(fitted)
    left_boxes, left_audit = _elastic_stack(
        left_ids,
        top=top,
        bottom=bottom,
        fitted=elastic_fitted,
        original=original,
        by_id=by_id,
    )
    right_boxes, right_audit = _elastic_stack(
        right_ids,
        top=top,
        bottom=bottom,
        fitted=elastic_fitted,
        original=original,
        by_id=by_id,
    )
    output.update(left_boxes)
    output.update(right_boxes)

    lane_assignments = {
        **{item: "left" for item in left_ids},
        **{item: "right" for item in right_ids},
        **{item: "top_band" for item in top_band_ids},
        **{item: "footer" for item in footer_ids},
    }
    return output, {
        "applied": True,
        "strategy": "topology_preserving_elastic_fill",
        "reason": "bound regions expanded inside source-derived columns and bands",
        "content_envelope": {
            "top": round(top, 6),
            "bottom": round(bottom, 6),
            "height": round(bottom - top, 6),
        },
        "lane_assignments": lane_assignments,
        "lanes": {"left": left_audit, "right": right_audit},
        "gutter_repair": gutter_repair,
        "topology_checks": {
            "lane_membership_preserved": True,
            "vertical_order_preserved": True,
            "safe_horizontal_gutter": True,
            "native_canvas_preserved": True,
        },
    }


def binding_by_type(step5_payload: dict[str, Any], block_type: str) -> list[dict[str, Any]]:
    return [
        item
        for item in step5_payload.get("content_bindings") or []
        if item.get("block_type") == block_type
    ]


def _stack_bindings(
    bindings: list[dict[str, Any]],
    *,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    gap: float = ELASTIC_VERTICAL_GAP,
) -> dict[str, Box]:
    if not bindings:
        return {}
    ordered = sorted(bindings, key=lambda item: item.get("story_order_index", 0))
    usable = max(0.0, y2 - y1 - gap * max(0, len(ordered) - 1))
    minimums = [_content_minimum(binding)[1] for binding in ordered]
    weights = [
        ELASTIC_ROLE_WEIGHTS.get(str(binding.get("block_type") or ""), 1.0)
        for binding in ordered
    ]
    minimum_total = sum(minimums)
    if usable >= minimum_total:
        remaining = usable - minimum_total
        weight_total = sum(weights) or 1.0
        heights = [
            minimum + remaining * weight / weight_total
            for minimum, weight in zip(minimums, weights)
        ]
    else:
        weight_total = sum(weights) or 1.0
        heights = [usable * weight / weight_total for weight in weights]

    output: dict[str, Box] = {}
    cursor = y1
    for binding, height in zip(ordered, heights):
        binding_id = str(binding.get("binding_id"))
        output[binding_id] = Box(x1, cursor, x2, min(y2, cursor + height))
        cursor += height + gap
    return output


def image_aware_template_boxes(
    step5_payload: dict[str, Any],
    original: dict[str, Box],
    current: dict[str, Box],
    image_slot: dict[str, Any],
    *,
    preserve_source_image_slot: bool = False,
) -> tuple[dict[str, Box], Box, dict[str, Any]] | None:
    """Reserve a real visual panel and arrange story content around it."""

    bindings = [
        item
        for item in step5_payload.get("content_bindings") or []
        if str(item.get("binding_id")) in original
    ]
    has_bound_visual = any(
        str(item.get("block_type") or "")
        in {"chart", "secondary_chart", "mini_chart", "map"}
        for item in bindings
    )

    source_bbox = image_slot.get("bbox_norm") or {}
    if not source_bbox:
        return None
    source_image = Box.from_mapping(source_bbox)
    if source_image.area <= 0:
        return None

    anchored_overlaps = []
    if preserve_source_image_slot:
        for binding in bindings:
            binding_id = str(binding.get("binding_id"))
            content_box = current.get(binding_id)
            if content_box is None or content_box.area <= 0:
                continue
            intersection = source_image.intersection_area(content_box)
            overlap_fraction = intersection / min(source_image.area, content_box.area)
            if overlap_fraction > MAX_CONTENT_OVERLAP_FRACTION:
                anchored_overlaps.append(binding_id)
    anchored_audit_boxes = dict(current)
    anchored_audit_boxes[MUTABLE_IMAGE_SLOT_ID] = source_image
    anchored_geometry_passes = preserve_source_image_slot and (
        not overlap_warnings(anchored_audit_boxes)
        and vertical_void_audit(step5_payload, anchored_audit_boxes)["status"] == "pass"
        and empty_region_audit(step5_payload, anchored_audit_boxes)["status"] == "pass"
        and page_utilization_audit(step5_payload, anchored_audit_boxes)["status"] == "pass"
    )
    if preserve_source_image_slot and not anchored_overlaps and anchored_geometry_passes:
        narrative_centers = [
            current[str(binding.get("binding_id"))].cx
            for binding in bindings
            if str(binding.get("block_type") or "") not in {"headline", "kpi", "footer"}
            and str(binding.get("binding_id")) in current
        ]
        narrative_center = (
            sum(narrative_centers) / len(narrative_centers)
            if narrative_centers
            else 0.5
        )
        return dict(current), source_image, {
            "status": "applied",
            "method": "source_image_region_preserved_v1",
            "source_image_box": source_image.as_dict(),
            "render_image_box": source_image.as_dict(),
            "narrative_side": (
                "right" if narrative_center >= source_image.cx else "left"
            ),
            "source_slot_geometry_preserved": True,
            "image_is_dedicated_panel": True,
            "text_overlay_allowed": False,
        }

    # The companion-layout fallback was designed for one focal image plus text.
    # A chart or map may coexist with an image only when the original, non-overlapping
    # LayoutBank geometry can be preserved exactly.
    if has_bound_visual:
        return None

    top_bindings = [
        item for item in bindings
        if str(item.get("block_type") or "") in {"headline", "kpi"}
    ]
    footer_bindings = [
        item for item in bindings if str(item.get("block_type") or "") == "footer"
    ]
    narrative_bindings = [
        item for item in bindings
        if str(item.get("block_type") or "") not in {"headline", "kpi", "footer"}
    ]

    left = PAGE_MARGIN
    right = 1 - PAGE_MARGIN
    footer_top = min(
        (
            current[str(item.get("binding_id"))].y1
            for item in footer_bindings
            if str(item.get("binding_id")) in current
        ),
        default=0.935,
    )
    main_top = max(source_image.y1, 0.265)
    main_bottom = min(footer_top - 0.025, max(source_image.y2, 0.88))
    if main_bottom - main_top < 0.34:
        main_top = max(0.24, main_bottom - 0.46)
    if main_bottom <= main_top:
        return None

    output: dict[str, Box] = {}
    if top_bindings:
        output.update(
            _stack_bindings(
                top_bindings,
                x1=max(PAGE_MARGIN, min(left, source_image.x1)),
                y1=PAGE_MARGIN,
                x2=min(1 - PAGE_MARGIN, max(right, source_image.x2)),
                y2=main_top - 0.02,
            )
        )

    if narrative_bindings:
        gap = 0.02
        available_width = right - left - gap
        narrative_min_width = max(
            _content_minimum(binding)[0] for binding in narrative_bindings
        )
        narrative_width = min(
            available_width * 0.48,
            max(narrative_min_width, available_width * 0.40),
        )
        image_width = available_width - narrative_width
        narrative_center = sum(
            original[str(binding.get("binding_id"))].cx
            for binding in narrative_bindings
        ) / len(narrative_bindings)
        narrative_on_right = narrative_center >= 0.5
        if narrative_on_right:
            image_box = Box(left, main_top, left + image_width, main_bottom)
            narrative_x1 = image_box.x2 + gap
            narrative_x2 = right
        else:
            narrative_x1 = left
            narrative_x2 = left + narrative_width
            image_box = Box(narrative_x2 + gap, main_top, right, main_bottom)
        output.update(
            _stack_bindings(
                narrative_bindings,
                x1=narrative_x1,
                y1=main_top,
                x2=narrative_x2,
                y2=main_bottom,
            )
        )
    else:
        image_box = Box(left, main_top, right, main_bottom)

    for binding in footer_bindings:
        binding_id = str(binding.get("binding_id"))
        output[binding_id] = current.get(binding_id, original[binding_id])
    for binding in bindings:
        binding_id = str(binding.get("binding_id"))
        if binding_id not in output:
            output[binding_id] = current.get(binding_id, original[binding_id])

    return output, image_box, {
        "status": "applied",
        "method": "source_image_region_companion_layout_v1",
        "source_image_box": source_image.as_dict(),
        "render_image_box": image_box.as_dict(),
        "narrative_side": "right" if narrative_bindings and narrative_center >= 0.5 else "left" if narrative_bindings else "none",
        "source_slot_geometry_preserved": False,
        "image_is_dedicated_panel": True,
        "text_overlay_allowed": False,
    }


def needs_semantic_reflow(
    step5_payload: dict[str, Any],
    original: dict[str, Box],
    expanded: dict[str, Box],
    tolerance: float,
) -> list[str]:
    reasons: list[str] = []
    headlines = binding_by_type(step5_payload, "headline")
    if headlines:
        box = original.get(str(headlines[0].get("binding_id")))
        if box and box.y1 > 0.22:
            reasons.append("headline region appears after the opening band")
    for binding in step5_payload.get("content_bindings") or []:
        binding_id = str(binding.get("binding_id"))
        before = original.get(binding_id)
        after = expanded.get(binding_id)
        if before and after and before.edge_shift(after) > tolerance:
            reasons.append(f"{binding_id} cannot meet minimum content size within tolerance")
    checklist = binding_by_type(step5_payload, "checklist")
    if checklist:
        box = original.get(str(checklist[0].get("binding_id")))
        items = checklist[0].get("content_payload") or []
        if box and isinstance(items, list) and box.height < 0.045 * max(2, len(items)):
            reasons.append("checklist region is too shallow for complete untruncated content")
    footer = binding_by_type(step5_payload, "footer")
    if footer:
        box = original.get(str(footer[0].get("binding_id")))
        if box and box.width < 0.55:
            reasons.append("source region is too narrow for the immutable provenance line")
    return list(dict.fromkeys(reasons))


def semantic_reflow_boxes(
    step5_payload: dict[str, Any],
    original: dict[str, Box],
) -> dict[str, Box]:
    bindings = step5_payload.get("content_bindings") or []
    output: dict[str, Box] = {}
    has_chart = any(item.get("block_type") in {"chart", "secondary_chart", "mini_chart"} for item in bindings)
    has_map = any(item.get("block_type") == "map" for item in bindings)
    has_annotation = any(
        item.get("block_type") in {"annotation", "threshold_scale"}
        for item in bindings
    )

    chart_binding = next(
        (item for item in bindings if item.get("block_type") in {"chart", "secondary_chart", "mini_chart"}),
        None,
    )
    chart_original = original.get(str(chart_binding.get("binding_id"))) if chart_binding else None
    chart_on_right = chart_original is None or chart_original.cx >= 0.5

    left_main = Box(0.055, 0.315, 0.445, 0.715)
    right_main = Box(0.485, 0.295, 0.945, 0.725)
    left_main_tall = Box(0.055, 0.295, 0.515, 0.88)
    right_main_tall = Box(0.485, 0.295, 0.945, 0.88)
    if has_chart and not has_map:
        chart_box = right_main_tall if chart_on_right else left_main_tall
        companion_box = left_main_tall if chart_on_right else right_main_tall
    else:
        chart_box = right_main if chart_on_right else left_main
        companion_box = left_main if chart_on_right else right_main

    for binding in bindings:
        binding_id = str(binding.get("binding_id"))
        block_type = str(binding.get("block_type") or "")
        if block_type == "headline":
            output[binding_id] = Box(0.055, 0.045, 0.945, 0.145)
        elif block_type == "kpi":
            if has_chart or has_map:
                output[binding_id] = Box(0.055, 0.175, 0.445, 0.315)
            else:
                output[binding_id] = Box(0.055, 0.175, 0.945, 0.33)
        elif block_type in {"chart", "secondary_chart", "mini_chart"}:
            output[binding_id] = chart_box
        elif block_type == "map":
            output[binding_id] = companion_box
        elif block_type in {"annotation", "threshold_scale"}:
            if has_chart or has_map:
                output[binding_id] = Box(0.055, 0.735, 0.945, 0.81)
            else:
                output[binding_id] = Box(0.055, 0.39, 0.945, 0.545)
        elif block_type in {"checklist", "action_text"}:
            if has_chart and not has_map:
                output[binding_id] = Box(0.055, 0.39, 0.445, 0.88)
            elif has_chart or has_map:
                output[binding_id] = Box(0.055, 0.765, 0.945, 0.90)
            elif has_annotation:
                output[binding_id] = Box(0.055, 0.61, 0.945, 0.88)
            else:
                output[binding_id] = Box(0.055, 0.42, 0.945, 0.88)
        elif block_type == "footer":
            output[binding_id] = Box(0.055, 0.935, 0.945, 0.975)
        else:
            output[binding_id] = original.get(binding_id, Box(0.055, 0.42, 0.445, 0.58)).expanded(0.28, 0.08)
    return output


def overlap_warnings(
    boxes: dict[str, Box],
    *,
    max_fraction: float = MAX_CONTENT_OVERLAP_FRACTION,
) -> list[dict[str, Any]]:
    warnings = []
    items = list(boxes.items())
    for index, (left_id, left) in enumerate(items):
        for right_id, right in items[index + 1 :]:
            intersection = left.intersection_area(right)
            smaller = min(left.area, right.area)
            if smaller > 0 and intersection / smaller > max_fraction:
                warnings.append(
                    {
                        "left": left_id,
                        "right": right_id,
                        "overlap_fraction_of_smaller": round(intersection / smaller, 6),
                    }
                )
    return warnings


def vertical_void_audit(
    step5_payload: dict[str, Any],
    boxes: dict[str, Box],
    *,
    max_gap: float = MAX_INTERIOR_VERTICAL_GAP,
) -> dict[str, Any]:
    """Detect a full-width empty band between non-footer content regions."""

    block_type_by_id = {
        str(item.get("binding_id")): str(item.get("block_type") or "")
        for item in step5_payload.get("content_bindings") or []
    }
    intervals = sorted(
        (box.y1, box.y2)
        for binding_id, box in boxes.items()
        if block_type_by_id.get(binding_id) != "footer" and box.height > 0
    )
    merged: list[list[float]] = []
    for start, end in intervals:
        if not merged or start > merged[-1][1]:
            merged.append([start, end])
        else:
            merged[-1][1] = max(merged[-1][1], end)

    gaps = [
        {
            "y1": round(merged[index][1], 6),
            "y2": round(merged[index + 1][0], 6),
            "height": round(merged[index + 1][0] - merged[index][1], 6),
        }
        for index in range(len(merged) - 1)
        if merged[index + 1][0] > merged[index][1]
    ]
    largest_gap = max((item["height"] for item in gaps), default=0.0)
    return {
        "status": "pass" if largest_gap <= max_gap else "fail",
        "maximum_allowed_gap": max_gap,
        "largest_interior_gap": round(largest_gap, 6),
        "interior_gaps": gaps,
        "footer_excluded": True,
        "interpretation": (
            "A gap is measured only when no non-footer content region occupies "
            "that vertical band anywhere across the page."
        ),
    }


def empty_region_audit(
    step5_payload: dict[str, Any],
    boxes: dict[str, Box],
    *,
    max_fraction: float = MAX_EMPTY_INTERIOR_RECT_FRACTION,
) -> dict[str, Any]:
    """Find the largest empty rectangle inside the non-footer content envelope."""

    block_type_by_id = {
        str(item.get("binding_id")): str(item.get("block_type") or "")
        for item in step5_payload.get("content_bindings") or []
    }
    occupied = [
        box
        for binding_id, box in boxes.items()
        if block_type_by_id.get(binding_id) != "footer" and box.area > 0
    ]
    if not occupied:
        return {
            "status": "fail",
            "maximum_allowed_fraction": max_fraction,
            "largest_empty_fraction": 1.0,
            "largest_empty_rectangle": None,
            "content_envelope": None,
            "footer_excluded": True,
        }

    envelope = Box(
        PAGE_MARGIN,
        min(box.y1 for box in occupied),
        1 - PAGE_MARGIN,
        max(box.y2 for box in occupied),
    )
    clipped = [
        Box(
            max(envelope.x1, box.x1),
            max(envelope.y1, box.y1),
            min(envelope.x2, box.x2),
            min(envelope.y2, box.y2),
        )
        for box in occupied
        if box.intersection_area(envelope) > 0
    ]
    x_edges = sorted(
        {
            envelope.x1,
            envelope.x2,
            *(value for box in clipped for value in (box.x1, box.x2)),
        }
    )
    y_edges = sorted(
        {
            envelope.y1,
            envelope.y2,
            *(value for box in clipped for value in (box.y1, box.y2)),
        }
    )

    largest = Box(envelope.x1, envelope.y1, envelope.x1, envelope.y1)
    for x_index, x1 in enumerate(x_edges):
        for x2 in x_edges[x_index + 1 :]:
            for y_index, y1 in enumerate(y_edges):
                for y2 in y_edges[y_index + 1 :]:
                    candidate = Box(x1, y1, x2, y2)
                    if candidate.area <= largest.area:
                        continue
                    if all(candidate.intersection_area(box) <= 1e-12 for box in clipped):
                        largest = candidate

    fraction = largest.area / envelope.area if envelope.area > 0 else 1.0
    return {
        "status": "pass" if fraction <= max_fraction else "fail",
        "maximum_allowed_fraction": max_fraction,
        "largest_empty_fraction": round(fraction, 6),
        "largest_empty_rectangle": largest.as_dict(),
        "content_envelope": envelope.as_dict(),
        "footer_excluded": True,
        "interpretation": (
            "The largest axis-aligned region containing no non-footer binding is "
            "measured relative to the occupied content envelope."
        ),
    }


def page_utilization_audit(
    step5_payload: dict[str, Any],
    boxes: dict[str, Box],
    *,
    min_vertical_coverage: float = MIN_NON_FOOTER_VERTICAL_COVERAGE,
) -> dict[str, Any]:
    """Reject templates that strand most story content in a shallow page band."""

    block_type_by_id = {
        str(item.get("binding_id")): str(item.get("block_type") or "")
        for item in step5_payload.get("content_bindings") or []
    }
    occupied = [
        box
        for binding_id, box in boxes.items()
        if block_type_by_id.get(binding_id) != "footer" and box.area > 0
    ]
    usable_height = 1 - (2 * PAGE_MARGIN)
    if not occupied or usable_height <= 0:
        coverage = 0.0
        envelope = None
    else:
        top = min(box.y1 for box in occupied)
        bottom = max(box.y2 for box in occupied)
        coverage = max(0.0, bottom - top) / usable_height
        envelope = {
            "top": round(top, 6),
            "bottom": round(bottom, 6),
            "height": round(max(0.0, bottom - top), 6),
        }

    return {
        "status": "pass" if coverage >= min_vertical_coverage else "fail",
        "minimum_required_vertical_coverage": min_vertical_coverage,
        "non_footer_vertical_coverage": round(coverage, 6),
        "non_footer_content_envelope": envelope,
        "footer_excluded": True,
        "interpretation": (
            "Coverage is the non-footer content span divided by the usable page "
            "height. It prevents a large footer or decorative source region from "
            "masking an otherwise mostly unused native canvas."
        ),
    }


def build_layout(
    step5_payload: dict[str, Any],
    *,
    policy: str = "tolerant",
    tolerance: float = 0.12,
    image_slot: dict[str, Any] | None = None,
    preserve_source_image_slot: bool = False,
) -> dict[str, Any]:
    if policy not in {"strict", "tolerant", "adaptive"}:
        raise ValueError("Layout policy must be 'strict', 'tolerant', or 'adaptive'.")
    tolerance = max(0.0, min(float(tolerance), 0.25))
    original = original_boxes(step5_payload)
    fitted = fit_template_boxes(step5_payload, original)
    elastic, elastic_audit = elastic_template_boxes(
        step5_payload,
        original,
        fitted,
        tolerance=tolerance,
    )

    image_box: Box | None = None
    image_slot_audit: dict[str, Any] = {
        "status": "not_applied",
        "reason": "no eligible mutable image slot",
    }
    if policy == "strict":
        final = original
        mode = "template_preserved"
        reasons: list[str] = []
    elif policy == "adaptive":
        final = semantic_reflow_boxes(step5_payload, original)
        mode = "adaptive_reflow"
        reasons = ["adaptive layout policy requested"]
    else:
        final = elastic
        if elastic_audit["applied"]:
            mode = "template_elastic"
            reasons = [
                "topology-preserving elastic fill applied within template-derived lanes"
            ]
        else:
            mode = "template_fitted"
            reasons = [
                "local content fit applied while preserving selected LayoutBank topology"
            ]

    if image_slot:
        if policy == "strict":
            image_box = Box.from_mapping(image_slot.get("bbox_norm") or {})
            image_slot_audit = {
                "status": "applied",
                "method": "strict_source_image_region_v1",
                "source_image_box": image_box.as_dict(),
                "render_image_box": image_box.as_dict(),
                "image_is_dedicated_panel": True,
                "text_overlay_allowed": False,
            }
        else:
            image_layout = image_aware_template_boxes(
                step5_payload,
                original,
                final,
                image_slot,
                preserve_source_image_slot=preserve_source_image_slot,
            )
            if image_layout is not None:
                final, image_box, image_slot_audit = image_layout
                mode = (
                    "adaptive_image_slot_reflow"
                    if policy == "adaptive"
                    else "template_image_slot"
                )
                reasons = [
                    "eligible source image region reserved as a dedicated mutable visual panel"
                ]
                elastic_audit = {
                    **elastic_audit,
                    "superseded_by_image_slot_layout": True,
                }
            else:
                image_slot_audit = {
                    "status": "not_applied",
                    "reason": (
                        "source image region could not be reserved without colliding "
                        "with renderer-owned content"
                    ),
                }

    adjustments = []
    fidelity_values = []
    for binding_id, after in final.items():
        before = original.get(binding_id)
        if before is None:
            continue
        fidelity_values.append(before.iou(after))
        shift = before.edge_shift(after)
        if shift > 1e-6:
            adjustments.append(
                {
                    "binding_id": binding_id,
                    "original_box": before.as_dict(),
                    "render_box": after.as_dict(),
                    "max_normalized_edge_shift": round(shift, 6),
                    "within_tolerance": shift <= tolerance,
                    "authority": "mutable_layout_only",
                }
            )

    audited_boxes = dict(final)
    if image_box is not None:
        audited_boxes[MUTABLE_IMAGE_SLOT_ID] = image_box
    overlaps = overlap_warnings(audited_boxes)
    void_audit = vertical_void_audit(step5_payload, audited_boxes)
    empty_audit = empty_region_audit(step5_payload, audited_boxes)
    utilization_audit = page_utilization_audit(step5_payload, audited_boxes)
    blocking_reasons = []
    if overlaps:
        blocking_reasons.append(
            f"{len(overlaps)} content-region overlap(s) exceed the allowed fraction"
        )
    if void_audit["status"] != "pass":
        blocking_reasons.append(
            "largest interior vertical gap "
            f"{void_audit['largest_interior_gap']:.3f} exceeds "
            f"{void_audit['maximum_allowed_gap']:.3f}"
        )
    if empty_audit["status"] != "pass":
        blocking_reasons.append(
            "largest empty interior rectangle occupies "
            f"{empty_audit['largest_empty_fraction']:.3f} of the content envelope, "
            f"exceeding {empty_audit['maximum_allowed_fraction']:.3f}"
        )
    if utilization_audit["status"] != "pass":
        blocking_reasons.append(
            "non-footer content uses only "
            f"{utilization_audit['non_footer_vertical_coverage']:.3f} of the "
            "usable page height, below "
            f"{utilization_audit['minimum_required_vertical_coverage']:.3f}"
        )
    original_area = sum(box.area for box in original.values())
    final_area = sum(box.area for box in final.values())
    return {
        "policy": policy,
        "mode": mode,
        "source_document_id": (step5_payload.get("scaffold") or {}).get("document_id"),
        "topology_preserved": mode not in {"adaptive_reflow", "adaptive_image_slot_reflow"},
        "global_reflow_applied": mode in {"adaptive_reflow", "adaptive_image_slot_reflow"},
        "tolerance": tolerance,
        "template_fidelity_mean_iou": round(
            sum(fidelity_values) / len(fidelity_values), 6
        ) if fidelity_values else 0.0,
        "allocated_box_area_fraction_before": round(original_area, 6),
        "allocated_box_area_fraction_after": round(final_area, 6),
        "allocated_area_expansion_factor": round(
            final_area / original_area, 6
        ) if original_area else 0.0,
        "elastic_fill": elastic_audit,
        "image_slot_layout": image_slot_audit,
        "generated_image_box": image_box.as_dict() if image_box is not None else None,
        "reflow_reasons": reasons,
        "boxes": {binding_id: box.as_dict() for binding_id, box in final.items()},
        "adjustments": adjustments,
        "overlap_warnings": overlaps,
        "vertical_void_audit": void_audit,
        "empty_region_audit": empty_audit,
        "page_utilization_audit": utilization_audit,
        "compatibility_gate": {
            "status": "pass" if not blocking_reasons else "fail",
            "blocking_reasons": blocking_reasons,
            "maximum_overlap_fraction": MAX_CONTENT_OVERLAP_FRACTION,
            "maximum_interior_vertical_gap": MAX_INTERIOR_VERTICAL_GAP,
            "maximum_empty_interior_rectangle_fraction": (
                MAX_EMPTY_INTERIOR_RECT_FRACTION
            ),
            "minimum_non_footer_vertical_coverage": (
                MIN_NON_FOOTER_VERTICAL_COVERAGE
            ),
        },
        "status": "pass" if not blocking_reasons else "review",
    }
