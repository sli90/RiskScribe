"""Validated LLM-proposed composition changes over a LayoutBank scaffold."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .phase4_contract import Phase4InputError
from .phase4_layout import (
    MAX_CONTENT_OVERLAP_FRACTION,
    Box,
    content_minimum,
    empty_region_audit,
    overlap_warnings,
    page_utilization_audit,
    vertical_void_audit,
)


CREATIVE_PAGE_MARGIN = 0.025
CREATIVE_MAX_EDGE_SHIFT = {
    "controlled": 0.125,
    "elastic": 0.24,
    "reinterpretive": 0.36,
    "editorial_reflow": 0.58,
    "structural_reference": 1.0,
}
CONTROLLED_MAX_CENTER_SHIFT = 0.05
CONTROLLED_MAX_DIMENSION_CHANGE = 0.15
CONTROLLED_TOPOLOGY_OVERLAP_FRACTION = 0.20
CONTROLLED_MIN_GUTTER = 0.008
CREATIVE_MAX_OVERLAP_FRACTION = min(MAX_CONTENT_OVERLAP_FRACTION, 0.02)
CREATIVE_MINIMUM_EPSILON = 0.004
CREATIVE_MAX_INTERIOR_VERTICAL_GAP = 0.10
CREATIVE_MAX_EMPTY_REGION_FRACTION = 0.22


def _binding_map(step5_payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(binding.get("binding_id")): binding
        for binding in step5_payload.get("content_bindings") or []
        if binding.get("binding_id")
    }


def _box_from_region(region: dict[str, Any]) -> Box:
    return Box(
        float(region.get("x1", 0)),
        float(region.get("y1", 0)),
        float(region.get("x2", 0)),
        float(region.get("y2", 0)),
    )


def creative_minimum(
    binding: dict[str, Any],
    base_box: Box,
) -> tuple[float, float]:
    """Keep an accepted fitted box as the floor before exact typography recheck."""

    preferred_width, preferred_height = content_minimum(binding)
    return (
        min(preferred_width, base_box.width),
        min(preferred_height, base_box.height),
    )


def _overlap_fraction(first: Box, second: Box, *, axis: str) -> float:
    if axis == "x":
        overlap = max(0.0, min(first.x2, second.x2) - max(first.x1, second.x1))
        denominator = min(first.width, second.width)
    else:
        overlap = max(0.0, min(first.y2, second.y2) - max(first.y1, second.y1))
        denominator = min(first.height, second.height)
    return overlap / denominator if denominator > 0 else 0.0


def _controlled_topology_audit(
    base_boxes: dict[str, Box],
    candidate_boxes: dict[str, Box],
) -> dict[str, Any]:
    """Preserve meaningful source left/right and top/bottom relationships."""

    relationships: list[dict[str, Any]] = []
    failures: list[str] = []
    binding_ids = sorted(base_boxes)

    def check_relation(
        first_id: str,
        second_id: str,
        relation: str,
        base_gap: float,
    ) -> None:
        required_gap = min(CONTROLLED_MIN_GUTTER, max(0.0, base_gap))
        first = candidate_boxes[first_id]
        second = candidate_boxes[second_id]
        actual_gap = (
            second.x1 - first.x2
            if relation == "left_of"
            else second.y1 - first.y2
        )
        passed = actual_gap + 1e-9 >= required_gap
        relationships.append(
            {
                "first": first_id,
                "relation": relation,
                "second": second_id,
                "base_gap": round(base_gap, 6),
                "required_gap": round(required_gap, 6),
                "render_gap": round(actual_gap, 6),
                "passed": passed,
            }
        )
        if not passed:
            failures.append(
                f"{first_id} must remain {relation} {second_id} "
                f"with gap >= {required_gap:.3f}"
            )

    for index, first_id in enumerate(binding_ids):
        for second_id in binding_ids[index + 1 :]:
            first = base_boxes[first_id]
            second = base_boxes[second_id]
            vertical_overlap = _overlap_fraction(first, second, axis="y")
            horizontal_overlap = _overlap_fraction(first, second, axis="x")

            if vertical_overlap >= CONTROLLED_TOPOLOGY_OVERLAP_FRACTION:
                if first.x2 <= second.x1:
                    check_relation(
                        first_id,
                        second_id,
                        "left_of",
                        second.x1 - first.x2,
                    )
                elif second.x2 <= first.x1:
                    check_relation(
                        second_id,
                        first_id,
                        "left_of",
                        first.x1 - second.x2,
                    )

            if horizontal_overlap >= CONTROLLED_TOPOLOGY_OVERLAP_FRACTION:
                if first.y2 <= second.y1:
                    check_relation(
                        first_id,
                        second_id,
                        "above",
                        second.y1 - first.y2,
                    )
                elif second.y2 <= first.y1:
                    check_relation(
                        second_id,
                        first_id,
                        "above",
                        first.y1 - second.y2,
                    )

    return {
        "status": "pass" if not failures else "fail",
        "relationship_count": len(relationships),
        "relationships": relationships,
        "failures": failures,
        "minimum_orthogonal_overlap_fraction": (
            CONTROLLED_TOPOLOGY_OVERLAP_FRACTION
        ),
        "maximum_center_shift": CONTROLLED_MAX_CENTER_SHIFT,
        "maximum_dimension_change": CONTROLLED_MAX_DIMENSION_CHANGE,
    }


def apply_creative_layout(
    step5_payload: dict[str, Any],
    base_layout: dict[str, Any],
    composition: dict[str, Any],
    *,
    canvas: dict[str, Any] | None = None,
    allow_structural_reference: bool = False,
    controlled_layout: bool = False,
) -> dict[str, Any]:
    """Apply an accepted proposal without allowing factual or chart mutations."""

    if not isinstance(composition, dict):
        raise Phase4InputError("creative_layout_missing")
    regions = composition.get("regions") or []
    if not isinstance(regions, list):
        raise Phase4InputError("creative_layout_regions_must_be_a_list")

    bindings = _binding_map(step5_payload)
    mutable_ids = {
        binding_id
        for binding_id, binding in bindings.items()
        if binding.get("block_type") != "footer"
    }
    proposed_ids = [
        str(region.get("binding_id") or "")
        for region in regions
        if isinstance(region, dict)
    ]
    duplicate_ids = sorted(
        {binding_id for binding_id in proposed_ids if proposed_ids.count(binding_id) > 1}
    )
    missing_ids = sorted(mutable_ids - set(proposed_ids))
    unknown_ids = sorted(set(proposed_ids) - mutable_ids)
    failures: list[str] = []
    if duplicate_ids:
        failures.append("duplicate bindings: " + ", ".join(duplicate_ids))
    if missing_ids:
        failures.append("missing bindings: " + ", ".join(missing_ids))
    if unknown_ids:
        failures.append("unknown or locked bindings: " + ", ".join(unknown_ids))

    base_boxes = {
        binding_id: Box.from_mapping(value)
        for binding_id, value in (base_layout.get("boxes") or {}).items()
        if binding_id in bindings
    }
    missing_base_ids = sorted(mutable_ids - set(base_boxes))
    if missing_base_ids:
        failures.append(
            "base layout is missing required binding boxes: "
            + ", ".join(missing_base_ids)
        )

    relationship = str(composition.get("template_relationship") or "")
    maximum_edge_shift = CREATIVE_MAX_EDGE_SHIFT.get(relationship)
    if maximum_edge_shift is None:
        failures.append(
            "template_relationship must be controlled, elastic, reinterpretive, "
            "editorial_reflow, or structural_reference"
        )
        maximum_edge_shift = CREATIVE_MAX_EDGE_SHIFT["elastic"]
    if relationship == "structural_reference" and not allow_structural_reference:
        failures.append(
            "structural_reference requires explicit structural-reference mode"
        )
    if controlled_layout and relationship != "controlled":
        failures.append(
            "controlled layout mode requires template_relationship=controlled"
        )
    if relationship == "controlled" and not controlled_layout:
        failures.append("controlled relationship requires explicit controlled mode")

    candidate_boxes = dict(base_boxes)
    region_treatments: dict[str, dict[str, Any]] = {}
    adjustments = []
    changed_count = 0
    for index, region in enumerate(regions):
        if not isinstance(region, dict):
            failures.append(f"region[{index}] is not an object")
            continue
        binding_id = str(region.get("binding_id") or "")
        if binding_id not in mutable_ids or binding_id not in base_boxes:
            continue
        box = _box_from_region(region)
        if box.x2 <= box.x1 or box.y2 <= box.y1:
            failures.append(f"{binding_id} has non-positive dimensions")
            continue
        if (
            box.x1 < CREATIVE_PAGE_MARGIN
            or box.y1 < CREATIVE_PAGE_MARGIN
            or box.x2 > 1 - CREATIVE_PAGE_MARGIN
            or box.y2 > 1 - CREATIVE_PAGE_MARGIN
        ):
            failures.append(f"{binding_id} crosses the creative-layout page margin")
        minimum_width, minimum_height = creative_minimum(
            bindings[binding_id],
            base_boxes[binding_id],
        )
        if (
            box.width + CREATIVE_MINIMUM_EPSILON < minimum_width
            or box.height + CREATIVE_MINIMUM_EPSILON < minimum_height
        ):
            failures.append(
                f"{binding_id} size {box.width:.3f}x{box.height:.3f} is smaller "
                f"than its minimum {minimum_width:.3f}x{minimum_height:.3f}"
            )
        edge_shift = base_boxes[binding_id].edge_shift(box)
        center_shift = max(
            abs(base_boxes[binding_id].cx - box.cx),
            abs(base_boxes[binding_id].cy - box.cy),
        )
        width_change = abs(base_boxes[binding_id].width - box.width)
        height_change = abs(base_boxes[binding_id].height - box.height)
        dimension_change = max(width_change, height_change)
        if (
            relationship != "structural_reference"
            and edge_shift > maximum_edge_shift + 1e-9
        ):
            failures.append(
                f"{binding_id} edge shift {edge_shift:.3f} exceeds "
                f"{maximum_edge_shift:.3f} for {relationship} composition"
            )
        if relationship == "controlled":
            if center_shift > CONTROLLED_MAX_CENTER_SHIFT + 1e-9:
                failures.append(
                    f"{binding_id} center shift {center_shift:.3f} exceeds "
                    f"{CONTROLLED_MAX_CENTER_SHIFT:.3f} in controlled mode"
                )
            if dimension_change > CONTROLLED_MAX_DIMENSION_CHANGE + 1e-9:
                failures.append(
                    f"{binding_id} dimension change {dimension_change:.3f} exceeds "
                    f"{CONTROLLED_MAX_DIMENSION_CHANGE:.3f} in controlled mode"
                )
        if edge_shift >= 0.02:
            changed_count += 1
        candidate_boxes[binding_id] = box
        region_treatments[binding_id] = {
            "surface": str(region.get("surface") or "open"),
            "accent_role": str(region.get("accent_role") or "primary"),
            "emphasis": str(region.get("emphasis") or "supporting"),
        }
        adjustments.append(
            {
                "binding_id": binding_id,
                "base_box": base_boxes[binding_id].as_dict(),
                "render_box": box.as_dict(),
                "edge_shift": round(edge_shift, 6),
                "center_shift": round(center_shift, 6),
                "width_change": round(width_change, 6),
                "height_change": round(height_change, 6),
                "dimension_change": round(dimension_change, 6),
                "authority": (
                    "openai_structural_reference_geometry"
                    if relationship == "structural_reference"
                    else "openai_bounded_topology_preserving_geometry"
                    if relationship == "controlled"
                    else "openai_bounded_mutable_geometry"
                ),
            }
        )

    # A controlled proposal may intentionally keep an already valid fitted
    # scaffold unchanged. Every topology, collision, void, utilization, and
    # typography check still runs; only the arbitrary movement requirement is
    # waived for this no-op case.
    required_changes = 0 if relationship == "controlled" else min(1, len(mutable_ids))
    controlled_noop = relationship == "controlled" and changed_count == 0
    controlled_noop_uses_base_gate = bool(
        controlled_noop
        and (base_layout.get("compatibility_gate") or {}).get("status") == "pass"
    )
    if changed_count < required_changes:
        failures.append(
            f"only {changed_count} region(s) changed meaningfully; required {required_changes}"
        )

    framed_count = sum(
        treatment["surface"] in {"tint", "outline"}
        for treatment in region_treatments.values()
    )
    maximum_framed = max(2, len(mutable_ids) // 2)
    if framed_count > maximum_framed:
        failures.append(
            f"{framed_count} framed regions exceed the anti-dashboard limit {maximum_framed}"
        )

    topology_audit = _controlled_topology_audit(base_boxes, candidate_boxes)
    if relationship == "controlled" and topology_audit["status"] != "pass":
        failures.append(
            "controlled source topology changed: "
            + "; ".join(topology_audit["failures"])
        )

    content_overlaps = overlap_warnings(
        candidate_boxes,
        max_fraction=CREATIVE_MAX_OVERLAP_FRACTION,
    )
    if content_overlaps:
        overlap_details = ", ".join(
            f'{item["left"]}<->{item["right"]} '
            f'({item["overlap_fraction_of_smaller"]:.3f})'
            for item in content_overlaps
        )
        failures.append(
            f"{len(content_overlaps)} content overlap(s) exceed "
            f"{CREATIVE_MAX_OVERLAP_FRACTION:.2f}: {overlap_details}"
        )

    reserved_image_box = base_layout.get("generated_image_box")
    image_collisions = []
    if isinstance(reserved_image_box, dict):
        image_box = Box.from_mapping(reserved_image_box)
        for binding_id in mutable_ids:
            box = candidate_boxes.get(binding_id)
            if not box or box.area <= 0:
                continue
            intersection = box.intersection_area(image_box)
            if intersection / box.area > 0.01:
                image_collisions.append(binding_id)
        if image_collisions:
            failures.append(
                "content overlaps reserved image region: " + ", ".join(sorted(image_collisions))
            )

    fidelity_values = [
        base_boxes[binding_id].iou(candidate_boxes[binding_id])
        for binding_id in mutable_ids
        if binding_id in candidate_boxes
    ]
    mean_iou = sum(fidelity_values) / len(fidelity_values) if fidelity_values else 0.0
    if relationship != "structural_reference" and mean_iou < 0.12:
        failures.append(
            f"mean LayoutBank-anchor IoU {mean_iou:.3f} is below 0.120"
        )

    audit_boxes = dict(candidate_boxes)
    if isinstance(reserved_image_box, dict):
        audit_boxes["__generated_image_region__"] = Box.from_mapping(
            reserved_image_box
        )

    canvas_height = float((canvas or {}).get("height") or 0)
    maximum_vertical_gap = min(
        CREATIVE_MAX_INTERIOR_VERTICAL_GAP,
        150.0 / canvas_height if canvas_height > 0 else CREATIVE_MAX_INTERIOR_VERTICAL_GAP,
    )
    void_audit = vertical_void_audit(
        step5_payload,
        audit_boxes,
        max_gap=maximum_vertical_gap,
    )
    empty_audit = empty_region_audit(
        step5_payload,
        audit_boxes,
        max_fraction=CREATIVE_MAX_EMPTY_REGION_FRACTION,
    )
    utilization_audit = page_utilization_audit(step5_payload, audit_boxes)
    decorative_whitespace_allowed = bool(
        relationship == "controlled"
        and (base_layout.get("design_plate_whitespace_policy") or {}).get(
            "status"
        )
        == "applied"
    )
    if controlled_noop_uses_base_gate:
        # No geometry changed, so preserve the exact whitespace/utilization
        # audits that already passed before the model was called. The stricter
        # creative thresholds continue to apply whenever any edge moves.
        void_audit = deepcopy(base_layout.get("vertical_void_audit") or void_audit)
        empty_audit = deepcopy(base_layout.get("empty_region_audit") or empty_audit)
        utilization_audit = deepcopy(
            base_layout.get("page_utilization_audit") or utilization_audit
        )
    if void_audit.get("status") != "pass" and not decorative_whitespace_allowed:
        largest_gap = max(
            void_audit.get("interior_gaps") or [],
            key=lambda item: float(item.get("height") or 0),
            default={},
        )
        gap_top = float(largest_gap.get("y1") or 0)
        gap_bottom = float(largest_gap.get("y2") or 0)
        upper_ids = sorted(
            binding_id
            for binding_id, box in candidate_boxes.items()
            if bindings.get(binding_id, {}).get("block_type") != "footer"
            and abs(box.y2 - gap_top) <= 1e-5
        )
        lower_ids = sorted(
            binding_id
            for binding_id, box in candidate_boxes.items()
            if bindings.get(binding_id, {}).get("block_type") != "footer"
            and abs(box.y1 - gap_bottom) <= 1e-5
        )
        failures.append(
            "vertical void audit failed: gap "
            f'{largest_gap.get("y1")}..{largest_gap.get("y2")} has height '
            f'{largest_gap.get("height")}, maximum '
            f'{void_audit.get("maximum_allowed_gap")}; upper bindings '
            f'{upper_ids}, lower bindings {lower_ids}; set a lower y1 <= '
            f'{gap_top + maximum_vertical_gap:.3f} or an upper '
            f'y2 >= {gap_bottom - maximum_vertical_gap:.3f}'
        )
    if empty_audit.get("status") != "pass" and not decorative_whitespace_allowed:
        rectangle = empty_audit.get("largest_empty_rectangle") or {}
        failures.append(
            "empty region audit failed: rectangle "
            f'{rectangle.get("x1")}..{rectangle.get("x2")} x '
            f'{rectangle.get("y1")}..{rectangle.get("y2")} occupies '
            f'{empty_audit.get("largest_empty_fraction")}, maximum '
            f'{empty_audit.get("maximum_allowed_fraction")}'
        )
    if (
        utilization_audit.get("status") != "pass"
        and not decorative_whitespace_allowed
    ):
        failures.append(
            "page utilization audit failed: vertical coverage "
            f'{utilization_audit.get("non_footer_vertical_coverage")}, minimum '
            f'{utilization_audit.get("minimum_required_vertical_coverage")}'
        )

    if failures:
        raise Phase4InputError("creative_layout_invalid: " + "; ".join(failures))

    output = deepcopy(base_layout)
    output["mode"] = f'{base_layout.get("mode", "template")}_llm_composed'
    output["status"] = "pass"
    output["boxes"] = {
        binding_id: candidate_boxes[binding_id].as_dict()
        for binding_id in bindings
        if binding_id in candidate_boxes
    }
    output["topology_preserved"] = relationship in {"controlled", "elastic"}
    output["global_reflow_applied"] = relationship in {
        "reinterpretive",
        "editorial_reflow",
        "structural_reference",
    }
    output["template_fidelity_mean_iou"] = round(mean_iou, 6)
    output["adjustments"] = adjustments
    output["overlap_warnings"] = content_overlaps
    output["vertical_void_audit"] = void_audit
    output["empty_region_audit"] = empty_audit
    output["page_utilization_audit"] = utilization_audit
    output["compatibility_gate"] = {
        "status": "pass",
        "blocking_reasons": [],
        "maximum_overlap_fraction": CREATIVE_MAX_OVERLAP_FRACTION,
        "maximum_interior_vertical_gap": void_audit["maximum_allowed_gap"],
        "maximum_empty_interior_rectangle_fraction": empty_audit[
            "maximum_allowed_fraction"
        ],
        "minimum_non_footer_vertical_coverage": utilization_audit[
            "minimum_required_vertical_coverage"
        ],
    }
    output["creative_layout_audit"] = {
        "status": "pass",
        "strategy": composition.get("strategy"),
        "template_relationship": relationship,
        "hierarchy_rationale": composition.get("hierarchy_rationale"),
        "changed_region_count": changed_count,
        "controlled_noop_accepted": controlled_noop,
        "controlled_noop_uses_base_compatibility_gate": (
            controlled_noop_uses_base_gate
        ),
        "mutable_region_count": len(mutable_ids),
        "mean_iou_with_base_layout": round(mean_iou, 6),
        "maximum_allowed_edge_shift": maximum_edge_shift,
        "maximum_observed_edge_shift": max(
            (item["edge_shift"] for item in adjustments),
            default=0.0,
        ),
        "maximum_allowed_center_shift": CONTROLLED_MAX_CENTER_SHIFT,
        "maximum_observed_center_shift": max(
            (item["center_shift"] for item in adjustments),
            default=0.0,
        ),
        "maximum_allowed_dimension_change": CONTROLLED_MAX_DIMENSION_CHANGE,
        "maximum_observed_dimension_change": max(
            (item["dimension_change"] for item in adjustments),
            default=0.0,
        ),
        "source_edge_distance_enforced": relationship != "structural_reference",
        "structural_reference_mode": relationship == "structural_reference",
        "controlled_layout_mode": relationship == "controlled",
        "source_spatial_relationships_preserved": (
            topology_audit["status"] == "pass"
        ),
        "topology_audit": topology_audit,
        "geometry_frozen_after_validation": True,
        "decorative_whitespace_delegated_to_design_plate": (
            decorative_whitespace_allowed
        ),
        "reserved_image_region_protected": not image_collisions,
        "locked_binding_ids": sorted(set(bindings) - mutable_ids),
        "region_treatments": region_treatments,
        "source_layout_mode": base_layout.get("mode"),
        "source_layout_document_id": base_layout.get("source_document_id"),
    }
    return output
