"""Deterministically match immutable text payloads to LayoutBank region capacity."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .phase4_contract import sha256_json


TEXT_CAPACITY_TYPES = {"annotation", "checklist", "action_text"}


def _text_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float, bool)):
        return [str(value)]
    if isinstance(value, list):
        output = []
        for item in value:
            output.extend(_text_values(item))
        return output
    if isinstance(value, dict):
        output = []
        for item in value.values():
            output.extend(_text_values(item))
        return output
    return [str(value)]


def immutable_content_signature(step5_payload: dict[str, Any]) -> str:
    rows = [
        {
            "binding_id": binding.get("binding_id"),
            "story_order_index": binding.get("story_order_index"),
            "block_type": binding.get("block_type"),
            "story_role": binding.get("story_role"),
            "content_payload": binding.get("content_payload"),
            "fact_ids": binding.get("fact_ids"),
            "claim_tags": binding.get("claim_tags"),
            "source": binding.get("source"),
        }
        for binding in step5_payload.get("content_bindings") or []
    ]
    return sha256_json(rows)


def _demand(binding: dict[str, Any]) -> float:
    values = _text_values(binding.get("content_payload"))
    character_count = sum(len(value.strip()) for value in values)
    item_count = len(values)
    block_type = str(binding.get("block_type") or "")
    list_bonus = item_count * 34.0 if block_type in {"checklist", "action_text"} else 0.0
    return character_count + list_bonus + max(0, item_count - 1) * 12.0


def _capacity(region: dict[str, Any]) -> float:
    box = region.get("bbox_norm") or {}
    width = max(0.0, float(box.get("width") or 0.0))
    height = max(0.0, float(box.get("height") or 0.0))
    area = max(0.0, float(region.get("area_fraction") or width * height))
    # Very short strips have less usable text capacity than their area suggests.
    height_factor = min(1.0, height / 0.12) if height > 0 else 0.0
    return area * (0.55 + 0.45 * height_factor)


def rebalance_text_region_capacity(
    step5_payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Permute text regions by capacity while preserving every immutable payload."""

    output = deepcopy(step5_payload)
    bindings = output.get("content_bindings") or []
    candidates = [
        binding
        for binding in bindings
        if str(binding.get("block_type") or "") in TEXT_CAPACITY_TYPES
        and isinstance(binding.get("region"), dict)
        and (binding.get("region") or {}).get("bbox_norm")
    ]
    before_signature = immutable_content_signature(step5_payload)
    if len(candidates) < 2:
        return output, {
            "status": "not_required",
            "method": "text_demand_to_region_capacity_descending_v1",
            "candidate_count": len(candidates),
            "changed_binding_count": 0,
            "immutable_content_signature_before": before_signature,
            "immutable_content_signature_after": before_signature,
            "immutable_content_preserved": True,
            "assignments": [],
        }

    regions = [deepcopy(binding["region"]) for binding in candidates]
    ranked_bindings = sorted(
        candidates,
        key=lambda binding: (
            -_demand(binding),
            int(binding.get("story_order_index") or 0),
        ),
    )
    ranked_regions = sorted(
        regions,
        key=lambda region: (
            -_capacity(region),
            float((region.get("bbox_norm") or {}).get("y1") or 0.0),
            float((region.get("bbox_norm") or {}).get("x1") or 0.0),
        ),
    )
    original_regions = {
        str(binding.get("binding_id") or ""): deepcopy(binding.get("region") or {})
        for binding in candidates
    }
    assignments = []
    for binding, region in zip(ranked_bindings, ranked_regions):
        binding_id = str(binding.get("binding_id") or "")
        before = original_regions[binding_id]
        binding["region"] = region
        binding["assignment_reason"] = (
            "Assigned by immutable text demand to extracted text-region capacity; "
            "content payload and story order are unchanged."
        )
        assignments.append(
            {
                "binding_id": binding_id,
                "block_type": binding.get("block_type"),
                "text_demand": round(_demand(binding), 3),
                "before_block_index": before.get("block_index"),
                "after_block_index": region.get("block_index"),
                "region_capacity": round(_capacity(region), 6),
                "changed": before.get("block_index") != region.get("block_index"),
            }
        )

    after_signature = immutable_content_signature(output)
    if before_signature != after_signature:
        raise RuntimeError("Capacity rebalance changed immutable content.")
    audit = {
        "status": "applied",
        "method": "text_demand_to_region_capacity_descending_v1",
        "candidate_count": len(candidates),
        "changed_binding_count": sum(item["changed"] for item in assignments),
        "immutable_content_signature_before": before_signature,
        "immutable_content_signature_after": after_signature,
        "immutable_content_preserved": True,
        "assignments": assignments,
    }
    output["capacity_rebalance"] = audit
    return output, audit


def rebalance_final_layout_text_capacity(
    step5_payload: dict[str, Any],
    layout: dict[str, Any],
) -> dict[str, Any]:
    """Assign the renderer's final text boxes by payload demand and box capacity."""

    bindings = [
        binding
        for binding in step5_payload.get("content_bindings") or []
        if str(binding.get("block_type") or "") in TEXT_CAPACITY_TYPES
        and str(binding.get("binding_id") or "") in (layout.get("boxes") or {})
    ]
    if len(bindings) < 2:
        return {
            "status": "not_required",
            "method": "final_text_demand_to_render_box_capacity_descending_v1",
            "candidate_count": len(bindings),
            "changed_binding_count": 0,
            "immutable_content_signature": immutable_content_signature(step5_payload),
            "immutable_content_preserved": True,
            "assignments": [],
        }

    boxes = layout.get("boxes") or {}
    original_boxes = {
        str(binding.get("binding_id") or ""): deepcopy(
            boxes[str(binding.get("binding_id") or "")]
        )
        for binding in bindings
    }

    def box_capacity(box: dict[str, Any]) -> float:
        width = max(0.0, float(box.get("width") or 0.0))
        height = max(0.0, float(box.get("height") or 0.0))
        return width * height * (0.55 + 0.45 * min(1.0, height / 0.12))

    ranked_bindings = sorted(
        bindings,
        key=lambda binding: (
            -_demand(binding),
            int(binding.get("story_order_index") or 0),
        ),
    )
    ranked_boxes = sorted(
        original_boxes.items(),
        key=lambda item: (
            -box_capacity(item[1]),
            float(item[1].get("y1") or 0.0),
            float(item[1].get("x1") or 0.0),
        ),
    )
    assignments = []
    for binding, (source_binding_id, box) in zip(ranked_bindings, ranked_boxes):
        binding_id = str(binding.get("binding_id") or "")
        boxes[binding_id] = deepcopy(box)
        assignments.append(
            {
                "binding_id": binding_id,
                "block_type": binding.get("block_type"),
                "text_demand": round(_demand(binding), 3),
                "before_box_owner": binding_id,
                "after_box_owner": source_binding_id,
                "box_capacity": round(box_capacity(box), 6),
                "changed": binding_id != source_binding_id,
            }
        )
    audit = {
        "status": "applied",
        "method": "final_text_demand_to_render_box_capacity_descending_v1",
        "candidate_count": len(bindings),
        "changed_binding_count": sum(item["changed"] for item in assignments),
        "immutable_content_signature": immutable_content_signature(step5_payload),
        "immutable_content_preserved": True,
        "box_set_preserved": sorted(original_boxes.values(), key=str)
        == sorted((boxes[binding_id] for binding_id in original_boxes), key=str),
        "assignments": assignments,
    }
    layout["capacity_rebalance"] = audit
    return audit
