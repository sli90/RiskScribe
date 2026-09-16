"""RiskScribe Phase 3 Step 5 scaffold/content binding.

Step 5 consumes the immutable Step 4 scaffold, the Step 4.5 visual-role
bindings, and the Step 2 story spec. It binds story blocks to existing
LayoutBank regions in story order without rerunning OCR, layout detection, or
semantic image detection.
"""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .paths import portable_path
    from .phase3_step2_story_spec import safe_float, write_json
    from .phase3_step3_framework_match import read_csv_dicts
    from .phase3_step45_visual_role_tagger import DEFAULT_BLOCK_POSITIONS, parse_region_row
except ImportError:
    from paths import portable_path
    from phase3_step2_story_spec import safe_float, write_json
    from phase3_step3_framework_match import read_csv_dicts
    from phase3_step45_visual_role_tagger import DEFAULT_BLOCK_POSITIONS, parse_region_row


TEXT_REGION_TYPES = {
    "text",
    "paragraph_title",
    "doc_title",
    "figure_title",
    "aside_text",
    "number",
    "vision_footnote",
    "footer",
}
FOOTER_REGION_TYPES = {"footer", "vision_footnote", "footer_image"}
VISUAL_BLOCK_TO_ROLE = {
    "chart": "chart",
    "secondary_chart": "chart",
    "mini_chart": "chart",
    "map": "map",
    "kpi": "kpi",
}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def region_key(region: dict[str, Any]) -> str:
    return (
        f"{region.get('document_id')}:{region.get('page_index')}:"
        f"{region.get('block_index')}:{region.get('layout_type')}"
    )


def binding_key(binding: dict[str, Any]) -> str:
    return (
        f"{binding.get('document_id')}:{binding.get('page_index')}:"
        f"{binding.get('block_index')}:{binding.get('layout_type')}"
    )


def compact_region(region: dict[str, Any], *, source: str, score: float | None = None) -> dict[str, Any]:
    return {
        "document_id": region.get("document_id"),
        "page_index": region.get("page_index"),
        "block_index": region.get("block_index"),
        "layout_type": region.get("layout_type"),
        "bbox_norm": region.get("bbox_norm"),
        "area_fraction": region.get("area_fraction"),
        "primary_cell": region.get("primary_cell"),
        "detector_score": region.get("detector_score"),
        "assignment_score": round(score, 6) if score is not None else None,
        "source": source,
    }


def selected_document_id(step45_payload: dict[str, Any]) -> str | None:
    selected = step45_payload.get("selected_layout_candidate") or {}
    document_id = selected.get("document_id")
    return str(document_id) if document_id else None


def selected_scaffold(
    step4_payload: dict[str, Any],
    step45_payload: dict[str, Any],
) -> dict[str, Any]:
    selected_candidate = step45_payload.get("selected_layout_candidate") or {}
    scaffold_key = (step45_payload.get("handoff") or {}).get("scaffold_key") or (
        (step4_payload.get("handoff") or {}).get("scaffold_key") or {}
    )
    selected_variant = step4_payload.get("selected_variant") or {}
    return {
        "framework_id": (
            selected_candidate.get("framework_id")
            or scaffold_key.get("framework_id")
            or selected_variant.get("framework_id")
        ),
        "variant_id_within_framework": (
            selected_candidate.get("variant_id_within_framework")
            or scaffold_key.get("variant_id_within_framework")
            or selected_variant.get("variant_id_within_framework")
        ),
        "variant_label": (
            selected_candidate.get("variant_label")
            or scaffold_key.get("variant_label")
            or selected_variant.get("variant_label")
        ),
        "framework_variant": (
            selected_candidate.get("framework_variant")
            or selected_variant.get("framework_variant")
        ),
        "document_id": selected_candidate.get("document_id"),
        "layout_candidate_score": selected_candidate.get("score"),
    }


def load_regions_for_document(block_positions_path: Path, document_id: str) -> list[dict[str, Any]]:
    regions = [
        parse_region_row(row)
        for row in read_csv_dicts(block_positions_path)
        if str(row.get("document_id") or "") == document_id
    ]
    regions.sort(key=lambda item: (item.get("page_index", 0), item["bbox_norm"]["y1"], item["bbox_norm"]["x1"]))
    return regions


def flatten_story_blocks(step2_payload: dict[str, Any]) -> list[dict[str, Any]]:
    story_spec = step2_payload.get("story_spec") or {}
    output: list[dict[str, Any]] = []
    order = 0
    for role in story_spec.get("roles") or []:
        optional_role = bool(role.get("optional"))
        for block_index, block in enumerate(role.get("blocks") or [], start=1):
            block_type = str(block.get("block_type") or "")
            output.append(
                {
                    "story_order_index": order,
                    "story_role": role.get("role"),
                    "story_role_id": role.get("role_id"),
                    "communicative_job": role.get("communicative_job"),
                    "optional": optional_role,
                    "required": not optional_role,
                    "block_index_in_role": block_index,
                    "block_id": block.get("block_id") or f"{role.get('role')}_{block_index}",
                    "block_type": block_type,
                    "block": block,
                }
            )
            order += 1
    return output


def content_payload(block: dict[str, Any]) -> Any:
    payload = {}
    for key in [
        "chart_subtype",
        "source_targets",
        "source_tables",
        "template_id",
        "template_label",
        "reason",
        "chart_title",
        "chart_subtitle",
        "comparison_mode",
        "series_labels",
        "mark_semantics",
        "focus_category",
        "panel_targets",
        "panel_count",
    ]:
        if key in block:
            payload[key] = block.get(key)
    block_type = str(block.get("block_type") or "")
    if block_type in {"chart", "secondary_chart", "mini_chart"} and payload:
        # Chart rendering needs the structured encoding contract.  Step 2 also
        # adds a human-readable ``content`` evidence summary; returning that
        # string first used to discard chart_subtype/source_targets and made
        # Phase 4 silently draw a line chart.
        if "content" in block:
            payload["evidence_summary"] = block.get("content")
        return payload
    if "content" in block:
        return block.get("content")
    if "items" in block:
        return block.get("items")
    return payload or None


def content_summary(block: dict[str, Any]) -> str:
    block_type = str(block.get("block_type") or "")
    payload = content_payload(block)
    if block_type == "kpi" and isinstance(payload, dict):
        label = str(payload.get("label") or "KPI")
        value = payload.get("value")
        unit = payload.get("unit")
        suffix = f"{value}" if value is not None else ""
        if unit:
            suffix = f"{suffix} {unit}".strip()
        return f"{label}: {suffix}".strip(": ")
    if block_type in {"chart", "secondary_chart", "mini_chart"}:
        subtype = block.get("chart_subtype") or "chart"
        targets = ", ".join(str(item) for item in block.get("source_targets") or [])
        return f"{subtype} from {targets}" if targets else str(subtype)
    if block_type == "map":
        targets = ", ".join(str(item) for item in block.get("source_targets") or [])
        return f"Map from {targets}" if targets else "Map"
    if block_type == "checklist":
        return "; ".join(str(item) for item in block.get("items") or [])
    if block_type == "threshold_scale" and isinstance(payload, dict):
        current = payload.get("current_value")
        unit = payload.get("unit") or ""
        threshold_count = len(payload.get("thresholds") or [])
        return f"Official threshold scale: {current} {unit}; {threshold_count} thresholds".strip()
    if isinstance(payload, str):
        return payload
    if payload is None:
        return block_type
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def truncate(value: str, limit: int = 220) -> str:
    value = value.replace("\n", " ").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def visual_role_for_block(block_type: str) -> str | None:
    return VISUAL_BLOCK_TO_ROLE.get(block_type.lower())


def text_type_score(block_type: str, story_role: str, layout_type: str) -> float:
    layout_type = layout_type.lower()
    block_type = block_type.lower()
    story_role = story_role.lower()
    if block_type == "headline" or story_role == "hook_situation":
        return {
            "doc_title": 1.0,
            "paragraph_title": 0.95,
            "text": 0.68,
            "number": 0.55,
            "figure_title": 0.50,
            "footer": 0.10,
        }.get(layout_type, 0.20)
    if block_type == "footer" or story_role == "source":
        return {
            "footer": 1.0,
            "vision_footnote": 0.92,
            "footer_image": 0.62,
            "text": 0.52,
            "paragraph_title": 0.30,
        }.get(layout_type, 0.12)
    if block_type in {"checklist", "action_text"} or story_role == "action":
        return {
            "text": 1.0,
            "aside_text": 0.92,
            "paragraph_title": 0.70,
            "figure_title": 0.62,
            "doc_title": 0.38,
            "footer": 0.20,
        }.get(layout_type, 0.18)
    return {
        "text": 0.92,
        "aside_text": 0.85,
        "paragraph_title": 0.72,
        "figure_title": 0.70,
        "doc_title": 0.45,
        "footer": 0.18,
    }.get(layout_type, 0.18)


def text_placement_score(block_type: str, story_role: str, region: dict[str, Any]) -> float:
    cy = safe_float((region.get("bbox_norm") or {}).get("cy")) or 0.0
    block_type = block_type.lower()
    story_role = story_role.lower()
    if block_type == "headline" or story_role == "hook_situation":
        if cy <= 0.25:
            return 1.0
        if cy <= 0.45:
            return 0.72
        return 0.30
    if block_type == "footer" or story_role == "source":
        if cy >= 0.82:
            return 1.0
        if cy >= 0.68:
            return 0.70
        return 0.22
    if block_type in {"checklist", "action_text"} or story_role == "action":
        if 0.35 <= cy <= 0.86:
            return 1.0
        if 0.20 <= cy <= 0.92:
            return 0.70
        return 0.42
    if 0.22 <= cy <= 0.88:
        return 0.88
    return 0.48


def text_region_score(story_block: dict[str, Any], region: dict[str, Any]) -> float:
    layout_type = str(region.get("layout_type") or "")
    block_type = str(story_block.get("block_type") or "")
    story_role = str(story_block.get("story_role") or "")
    type_score = text_type_score(block_type, story_role, layout_type)
    placement_score = text_placement_score(block_type, story_role, region)
    area = safe_float(region.get("area_fraction")) or 0.0
    area_score = max(0.0, min(1.0, area / 0.045))
    return max(0.0, min(1.0, 0.55 * type_score + 0.25 * placement_score + 0.20 * area_score))


def choose_text_region(
    story_block: dict[str, Any],
    regions: list[dict[str, Any]],
    used_region_keys: set[str],
) -> tuple[dict[str, Any] | None, float]:
    candidates = []
    for region in regions:
        key = region_key(region)
        if key in used_region_keys:
            continue
        layout_type = str(region.get("layout_type") or "").lower()
        if layout_type not in TEXT_REGION_TYPES and layout_type not in FOOTER_REGION_TYPES:
            continue
        score = text_region_score(story_block, region)
        candidates.append((score, safe_float(region.get("area_fraction")) or 0.0, region))
    if not candidates:
        return None, 0.0
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    score, _area, region = candidates[0]
    if score < 0.25:
        return None, score
    return region, score


def step45_bindings_by_role(step45_payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    output = {}
    for binding in step45_payload.get("slot_bindings") or []:
        role = str(binding.get("role") or "")
        if role and role not in output:
            output[role] = binding
    return output


def binding_content_entry(
    story_block: dict[str, Any],
    *,
    status: str,
    region: dict[str, Any] | None,
    region_source: str | None,
    assignment_reason: str,
    assignment_score: float | None = None,
) -> dict[str, Any]:
    block = story_block["block"]
    return {
        "binding_id": f"{story_block['story_order_index']:02d}_{story_block['block_id']}",
        "story_order_index": story_block["story_order_index"],
        "story_role": story_block.get("story_role"),
        "story_role_id": story_block.get("story_role_id"),
        "communicative_job": story_block.get("communicative_job"),
        "block_id": story_block.get("block_id"),
        "block_type": story_block.get("block_type"),
        "required": story_block.get("required"),
        "status": status,
        "content_summary": truncate(content_summary(block)),
        "content_payload": content_payload(block),
        "source": block.get("source") or block.get("source_targets") or block.get("source_tables"),
        "provenance_class": block.get("provenance_class"),
        "fact_ids": block.get("fact_ids") or [],
        "claim_tags": block.get("claim_tags") or [],
        "presentation": block.get("presentation"),
        "narrative_authority": block.get("narrative_authority"),
        "heading": block.get("heading"),
        "guidance_mode": block.get("guidance_mode"),
        "region": compact_region(region, source=region_source or "unbound", score=assignment_score) if region else None,
        "assignment_reason": assignment_reason,
    }


def skipped_payload(
    *,
    step2_payload: dict[str, Any],
    step4_payload: dict[str, Any],
    step45_payload: dict[str, Any],
    block_positions_path: Path,
    reason: str,
) -> dict[str, Any]:
    return {
        "pipeline": "riskscribe_phase3_step5_scaffold_content_binding",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": "skipped_degraded_input",
        "method": "story_order_scaffold_binding_v1",
        "input_status": {
            "step2": step2_payload.get("status"),
            "step4": step4_payload.get("status"),
            "step45": step45_payload.get("status"),
        },
        "fact_packet_sha256": (step2_payload.get("fact_packet") or {}).get("packet_sha256"),
        "narrative_plan_sha256": (step2_payload.get("narrative_contract") or {}).get("plan_sha256"),
        "narrative_authority": (step2_payload.get("narrative_contract") or {}).get("authority"),
        "skip_reason": reason,
        "scaffold": selected_scaffold(step4_payload, step45_payload),
        "content_bindings": [],
        "coverage_audit": {
            "status": "skipped",
            "required_blocks": 0,
            "bound_required_blocks": 0,
            "missing_required_blocks": [],
        },
        "handoff": {
            "next": "Resolve upstream degradation, then rerun Phase 3 Step 5.",
            "scaffold_binding_locked": False,
        },
        "provenance": {
            "layoutbank_block_positions": portable_path(block_positions_path),
        },
    }


def build_phase3_step5(
    *,
    step2_payload: dict[str, Any],
    step4_payload: dict[str, Any],
    step45_payload: dict[str, Any],
    block_positions_path: Path = DEFAULT_BLOCK_POSITIONS,
    preloaded_regions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if step2_payload.get("status") != "story_spec_ready":
        return skipped_payload(
            step2_payload=step2_payload,
            step4_payload=step4_payload,
            step45_payload=step45_payload,
            block_positions_path=block_positions_path,
            reason="Step 2 story spec is not ready.",
        )
    if step4_payload.get("status") != "variant_matched":
        return skipped_payload(
            step2_payload=step2_payload,
            step4_payload=step4_payload,
            step45_payload=step45_payload,
            block_positions_path=block_positions_path,
            reason="Step 4 did not select an immutable scaffold variant.",
        )
    if step45_payload.get("status") != "visual_roles_assigned":
        return skipped_payload(
            step2_payload=step2_payload,
            step4_payload=step4_payload,
            step45_payload=step45_payload,
            block_positions_path=block_positions_path,
            reason="Step 4.5 did not lock required visual role bindings.",
        )

    document_id = selected_document_id(step45_payload)
    if not document_id:
        return skipped_payload(
            step2_payload=step2_payload,
            step4_payload=step4_payload,
            step45_payload=step45_payload,
            block_positions_path=block_positions_path,
            reason="Step 4.5 did not provide a selected LayoutBank document.",
        )

    regions = (
        deepcopy(preloaded_regions)
        if preloaded_regions is not None
        else load_regions_for_document(block_positions_path, document_id)
    )
    regions = [
        region
        for region in regions
        if str(region.get("document_id") or "") == document_id
    ]
    regions.sort(
        key=lambda item: (
            item.get("page_index", 0),
            item["bbox_norm"]["y1"],
            item["bbox_norm"]["x1"],
        )
    )
    visual_bindings = step45_bindings_by_role(step45_payload)
    story_blocks = flatten_story_blocks(step2_payload)
    used_region_keys = {binding_key(binding) for binding in visual_bindings.values()}

    content_bindings: list[dict[str, Any]] = []
    missing_required: list[dict[str, Any]] = []
    optional_unbound: list[dict[str, Any]] = []

    for story_block in story_blocks:
        block_type = str(story_block.get("block_type") or "")
        visual_role = visual_role_for_block(block_type)
        if visual_role:
            locked = visual_bindings.get(visual_role)
            if locked:
                content_bindings.append(
                    binding_content_entry(
                        story_block,
                        status="bound",
                        region=locked,
                        region_source="phase3_step45_locked_visual_role",
                        assignment_reason=f"Bound to Step 4.5 locked {visual_role} slot.",
                        assignment_score=safe_float(locked.get("role_score")),
                    )
                )
            else:
                entry = binding_content_entry(
                    story_block,
                    status="missing_region",
                    region=None,
                    region_source=None,
                    assignment_reason=f"No Step 4.5 {visual_role} slot was available.",
                )
                content_bindings.append(entry)
                if story_block.get("required"):
                    missing_required.append(entry)
                else:
                    optional_unbound.append(entry)
            continue

        region, score = choose_text_region(story_block, regions, used_region_keys)
        if region:
            used_region_keys.add(region_key(region))
            content_bindings.append(
                binding_content_entry(
                    story_block,
                    status="bound",
                    region=region,
                    region_source="phase3_step5_story_order_text_region_assignment",
                    assignment_reason="Assigned to the best unused text-like LayoutBank region in story order.",
                    assignment_score=score,
                )
            )
        else:
            entry = binding_content_entry(
                story_block,
                status="missing_region",
                region=None,
                region_source=None,
                assignment_reason="No unused LayoutBank region was available for this story block.",
                assignment_score=score,
            )
            content_bindings.append(entry)
            if story_block.get("required"):
                missing_required.append(entry)
            else:
                optional_unbound.append(entry)

    required_count = sum(1 for item in content_bindings if item.get("required"))
    bound_required = sum(1 for item in content_bindings if item.get("required") and item.get("status") == "bound")
    status = "scaffold_bound" if not missing_required else "incomplete_binding_needs_review"

    return {
        "pipeline": "riskscribe_phase3_step5_scaffold_content_binding",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": status,
        "method": "story_order_scaffold_binding_v1",
        "input_status": {
            "step2": step2_payload.get("status"),
            "step4": step4_payload.get("status"),
            "step45": step45_payload.get("status"),
        },
        "fact_packet_sha256": (step2_payload.get("fact_packet") or {}).get("packet_sha256"),
        "narrative_plan_sha256": (step2_payload.get("narrative_contract") or {}).get("plan_sha256"),
        "narrative_authority": (step2_payload.get("narrative_contract") or {}).get("authority"),
        "scaffold": selected_scaffold(step4_payload, step45_payload),
        "story_order": (step2_payload.get("story_spec") or {}).get("reading_order") or [],
        "content_bindings": content_bindings,
        "coverage_audit": {
            "status": "pass" if not missing_required else "fail",
            "required_blocks": required_count,
            "bound_required_blocks": bound_required,
            "missing_required_blocks": [
                {
                    "binding_id": item.get("binding_id"),
                    "story_role": item.get("story_role"),
                    "block_id": item.get("block_id"),
                    "block_type": item.get("block_type"),
                    "reason": item.get("assignment_reason"),
                }
                for item in missing_required
            ],
            "optional_unbound_blocks": [
                {
                    "binding_id": item.get("binding_id"),
                    "story_role": item.get("story_role"),
                    "block_id": item.get("block_id"),
                    "block_type": item.get("block_type"),
                    "reason": item.get("assignment_reason"),
                }
                for item in optional_unbound
            ],
            "visual_role_bindings_locked": bool((step45_payload.get("handoff") or {}).get("visual_role_bindings_locked")),
        },
        "rendering_plan": {
            "mode": "layoutbank_scaffold_content_plan",
            "document_id": document_id,
            "normalized_coordinate_system": "LayoutBank/MinerU bbox_norm",
            "slot_count": len(content_bindings),
            "bound_slot_count": sum(1 for item in content_bindings if item.get("status") == "bound"),
            "rendering_note": (
                "This artifact binds content to scaffold regions. A renderer can use the normalized "
                "boxes to draw the final infographic preview without changing the selected scaffold."
            ),
        },
        "notes": [
            "Step 5 binds Step 2 story blocks in story order: Hook -> Evidence -> Context -> Action -> Source.",
            "Visual blocks use Step 4.5 locked chart/map/KPI regions.",
            "Text, checklist, and source blocks use unused LayoutBank text/footer regions.",
            "No OCR, layout detection, or semantic image detection is rerun in Step 5.",
        ],
        "handoff": {
            "next": "Render final infographic preview from the locked scaffold/content binding.",
            "scaffold_binding_locked": status == "scaffold_bound",
            "ready_for_renderer": status == "scaffold_bound",
        },
        "provenance": {
            "layoutbank_block_positions": portable_path(block_positions_path),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run RiskScribe Phase 3 Step 5 scaffold/content binding.")
    parser.add_argument("--step2-json", required=True, help="Path to Step 2 story spec JSON.")
    parser.add_argument("--step4-json", required=True, help="Path to Step 4 variant match JSON.")
    parser.add_argument("--step45-json", required=True, help="Path to Step 4.5 visual-role JSON.")
    parser.add_argument("--block-positions", default=str(DEFAULT_BLOCK_POSITIONS))
    parser.add_argument("--output", help="Optional JSON output path.")
    parser.add_argument("--stdout", action="store_true", help="Print JSON to stdout.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    payload = build_phase3_step5(
        step2_payload=load_json(Path(args.step2_json)),
        step4_payload=load_json(Path(args.step4_json)),
        step45_payload=load_json(Path(args.step45_json)),
        block_positions_path=Path(args.block_positions),
    )
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.stdout or not args.output:
        print(text)
    if args.output:
        output_path = Path(args.output)
        write_json(output_path, payload)
        print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
