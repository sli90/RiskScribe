"""Content-aware LayoutBank ranking for ClearVis Phase 4 V3B.

Track A keeps the exact filename-matched test scaffold for benchmark
comparison. Track B ranks training-split scaffolds from content and layout
signatures, then applies the existing technical and aesthetic preflight gates.
No LLM is used for ranking.
"""

from __future__ import annotations

import argparse
import json
import math
from copy import deepcopy
from pathlib import Path
from typing import Any

from .paths import LAYOUTBANK_DATA_DIR, portable_path
from .phase3_content_atoms import (
    build_atom_content_signature,
    validate_content_atoms,
)
from .phase3_step2_story_spec import safe_float, write_json
from .phase3_step3_framework_match import read_csv_dicts
from .phase3_step45_visual_role_tagger import (
    DEFAULT_BLOCK_POSITIONS,
    DEFAULT_LEVEL2_ASSIGNMENTS,
    assign_required_roles_to_regions,
    group_regions_by_document,
    now_utc,
    required_roles_from_step2,
)
from .phase3_step5_scaffold_binding import (
    build_phase3_step5,
    flatten_story_blocks,
)
from .phase4_aesthetic_suitability import DEFAULT_TARGET_DISPLAY_WIDTH
from .phase4_canvas import DEFAULT_LAYOUT_CANVAS_CATALOG
from .phase4_contract import Phase4InputError
from .phase4_layout_preflight import audit_bound_layout, step45_for_candidate
from .phase4_atom_binding import build_atom_bound_step5


DEFAULT_LAYOUTBANK_CATALOG = LAYOUTBANK_DATA_DIR / "layoutbank_catalog.csv"

TEXT_REGION_TYPES = {
    "text",
    "paragraph_title",
    "doc_title",
    "figure_title",
    "aside_text",
    "number",
    "display_formula",
    "header",
}
TITLE_REGION_TYPES = {"doc_title", "paragraph_title", "header"}
IMAGE_REGION_TYPES = {"image", "chart", "table", "header_image", "footer_image"}
FOOTER_REGION_TYPES = {"footer", "vision_footnote", "footer_image"}
VISUAL_BLOCK_TYPES = {"chart", "secondary_chart", "mini_chart", "map", "kpi"}

COMPATIBILITY_FACTORS = (
    "text_capacity_balance",
    "action_region_fit",
    "image_prominence_fit",
    "hierarchy_depth_fit",
    "fragmentation_fit",
    "title_hero_fit",
    "expected_displayed_font_fit",
)


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return payload


def _clamp(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def _text_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _text_values(child)]
    if isinstance(value, (list, tuple)):
        return [item for child in value for item in _text_values(child)]
    return [str(value)]


def _block_text(block: dict[str, Any]) -> str:
    if "content" in block:
        values = _text_values(block.get("content"))
    elif "items" in block:
        values = _text_values(block.get("items"))
    else:
        values = _text_values(
            {
                key: block.get(key)
                for key in (
                    "label",
                    "chart_title",
                    "chart_subtitle",
                    "reason",
                    "series_labels",
                )
                if block.get(key) is not None
            }
        )
    return " ".join(item.strip() for item in values if item and item.strip())


def build_content_signature(step2_payload: dict[str, Any]) -> dict[str, Any]:
    """Reduce the locked story contract to layout-relevant measurements."""

    blocks = flatten_story_blocks(step2_payload)
    title_characters = 0
    deck_characters = 0
    callout_characters = 0
    action_count = 0
    action_total_characters = 0
    source_characters = 0
    has_statistics = False
    visual_block_count = 0
    required_block_count = 0
    role_names: set[str] = set()

    for item in blocks:
        block = item.get("block") or {}
        block_type = str(item.get("block_type") or "").lower()
        story_role = str(item.get("story_role") or "").lower()
        text = _block_text(block)
        length = len(text)
        if item.get("required"):
            required_block_count += 1
        if story_role:
            role_names.add(story_role)
        if block_type == "headline":
            title_characters += length
        elif block_type == "annotation":
            presentation = str(block.get("presentation") or "").lower()
            block_id = str(block.get("block_id") or "").lower()
            if "deck" in presentation or "deck" in block_id:
                deck_characters += length
            else:
                callout_characters += length
        elif block_type in {"checklist", "action_text"} or story_role == "action":
            items = block.get("items")
            action_count += len(items) if isinstance(items, list) else 1
            action_total_characters += length
        elif block_type == "footer" or story_role == "source":
            source_characters += length

        if block_type in VISUAL_BLOCK_TYPES:
            visual_block_count += 1
        if block_type in {
            "chart",
            "secondary_chart",
            "mini_chart",
            "kpi",
            "threshold_scale",
            "number",
        }:
            has_statistics = True

    total_text_characters = sum(
        (
            title_characters,
            deck_characters,
            callout_characters,
            action_total_characters,
            source_characters,
        )
    )
    target_profile = step2_payload.get("target_profile") or {}
    block_counts = target_profile.get("block_counts") or {}
    visual_count = int(safe_float(block_counts.get("visual_count")) or 0)
    visual_emphasis = str(
        (step2_payload.get("story_spec") or {}).get("visual_emphasis") or ""
    ).lower()
    requires_image = (
        visual_block_count > 0
        or visual_count > 0
        or visual_emphasis in {"figure", "image", "visual"}
    )
    hierarchy_levels = len(
        [
            value
            for value in (
                title_characters,
                deck_characters + callout_characters,
                action_total_characters,
                source_characters,
            )
            if value > 0
        ]
    )
    return {
        "schema": "clearvis_content_signature_v1",
        "title_characters": title_characters,
        "deck_characters": deck_characters,
        "callout_characters": callout_characters,
        "action_count": action_count,
        "action_total_characters": action_total_characters,
        "source_characters": source_characters,
        "total_text_characters": total_text_characters,
        "has_statistics": has_statistics,
        "requires_image": requires_image,
        "estimated_hierarchy_levels": hierarchy_levels,
        "story_block_count": len(blocks),
        "required_story_block_count": required_block_count,
        "visual_block_count": visual_block_count,
        "story_role_count": len(role_names),
    }


def _dominant_repeated_region_count(regions: list[dict[str, Any]]) -> int:
    candidates = [
        region
        for region in regions
        if str(region.get("layout_type") or "").lower() not in FOOTER_REGION_TYPES
        and float(region.get("area_fraction") or 0.0) >= 0.012
    ]
    largest_cluster = 0
    for anchor in candidates:
        anchor_box = anchor.get("bbox_norm") or {}
        anchor_width = max(1e-9, float(anchor_box.get("width") or 0.0))
        anchor_height = max(1e-9, float(anchor_box.get("height") or 0.0))
        cluster = 0
        for region in candidates:
            box = region.get("bbox_norm") or {}
            width = max(1e-9, float(box.get("width") or 0.0))
            height = max(1e-9, float(box.get("height") or 0.0))
            if (
                abs(width - anchor_width) / anchor_width <= 0.22
                and abs(height - anchor_height) / anchor_height <= 0.22
            ):
                cluster += 1
        largest_cluster = max(largest_cluster, cluster)
    return largest_cluster if largest_cluster >= 2 else 0


def _capacity_at_font(
    region: dict[str, Any],
    *,
    display_width: float,
    display_height: float,
    font_size: float,
) -> int:
    box = region.get("bbox_norm") or {}
    width = max(0.0, float(box.get("width") or 0.0) * display_width * 0.86)
    height = max(0.0, float(box.get("height") or 0.0) * display_height * 0.84)
    characters_per_line = int(width / max(1.0, font_size * 0.54))
    lines = int(height / max(1.0, font_size * 1.22))
    return max(0, characters_per_line * lines)


def build_layout_signature(
    document_id: str,
    regions: list[dict[str, Any]],
    canvas_row: dict[str, Any],
    *,
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
) -> dict[str, Any]:
    """Measure one extracted LayoutBank document without using its pixels."""

    pages = sorted({int(region.get("page_index") or 0) for region in regions})
    page_regions = [region for region in regions if int(region.get("page_index") or 0) == 0]
    native_width = max(1.0, float(canvas_row.get("width") or 1.0))
    native_height = max(1.0, float(canvas_row.get("height") or 1.0))
    aspect_ratio = native_width / native_height
    display_width = float(max(320, target_display_width))
    display_height = display_width / max(0.1, aspect_ratio)
    content_regions = [
        region
        for region in page_regions
        if str(region.get("layout_type") or "").lower() not in FOOTER_REGION_TYPES
    ]
    text_regions = [
        region
        for region in content_regions
        if str(region.get("layout_type") or "").lower() in TEXT_REGION_TYPES
    ]
    image_regions = [
        region
        for region in content_regions
        if str(region.get("layout_type") or "").lower() in IMAGE_REGION_TYPES
    ]
    title_regions = [
        region
        for region in text_regions
        if str(region.get("layout_type") or "").lower() in TITLE_REGION_TYPES
        or float((region.get("bbox_norm") or {}).get("y1") or 0.0) <= 0.18
    ]
    if not title_regions and text_regions:
        title_regions = sorted(
            text_regions,
            key=lambda region: (
                float((region.get("bbox_norm") or {}).get("y1") or 0.0),
                -float(region.get("area_fraction") or 0.0),
            ),
        )[:1]

    capacities = [
        _capacity_at_font(
            region,
            display_width=display_width,
            display_height=display_height,
            font_size=14.0,
        )
        for region in text_regions
    ]
    title_capacity = max(
        (
            _capacity_at_font(
                region,
                display_width=display_width,
                display_height=display_height,
                font_size=28.0,
            )
            for region in title_regions
        ),
        default=0,
    )
    largest_text_capacity = max(capacities, default=0)
    image_areas = [float(region.get("area_fraction") or 0.0) for region in image_regions]
    all_areas = [float(region.get("area_fraction") or 0.0) for region in content_regions]
    major_count = sum(area >= 0.08 for area in all_areas)
    area_bands = {
        "hero" if area >= 0.20 else "major" if area >= 0.08 else "support" if area >= 0.025 else "detail"
        for area in all_areas
        if area > 0
    }
    widest_title_box = max(
        title_regions,
        key=lambda region: float((region.get("bbox_norm") or {}).get("width") or 0.0),
        default=None,
    )
    widest_title_bbox = (widest_title_box or {}).get("bbox_norm") or {}
    return {
        "schema": "clearvis_layout_signature_v1",
        "document_id": document_id,
        "page_count": len(pages),
        "major_region_count": major_count,
        "repeated_region_count": _dominant_repeated_region_count(content_regions),
        "estimated_text_capacity": sum(capacities),
        "largest_text_region_capacity": largest_text_capacity,
        "title_capacity_characters_at_28px": title_capacity,
        "image_area_ratio": round(max(image_areas, default=0.0), 6),
        "total_image_area_ratio": round(min(1.0, sum(image_areas)), 6),
        "image_region_count": len(image_regions),
        "largest_region_ratio": round(max(all_areas, default=0.0), 6),
        "hierarchy_levels": len(area_bands),
        "region_fragmentation": round(min(1.0, len(content_regions) / 12.0), 6),
        "region_count": len(page_regions),
        "content_region_count": len(content_regions),
        "text_region_count": len(text_regions),
        "aspect_ratio": round(aspect_ratio, 6),
        "orientation": canvas_row.get("orientation"),
        "native_canvas_width": int(native_width),
        "native_canvas_height": int(native_height),
        "target_display_width": int(display_width),
        "final_display_scale": round(display_width / native_width, 8),
        "title_region_width_ratio": round(float(widest_title_bbox.get("width") or 0.0), 6),
        "title_region_height_ratio": round(float(widest_title_bbox.get("height") or 0.0), 6),
    }


def _balance_score(available: float, required: float) -> float:
    if available <= 0 or required <= 0:
        return 0.05 if required > 0 else 1.0
    ratio = available / required
    return _clamp(math.exp(-abs(math.log(ratio)) / 2.0), 0.05, 1.0)


def _preferred_aspect_ratio(content: dict[str, Any]) -> float:
    if int(content.get("action_count") or 0) >= 4:
        return 0.8
    if content.get("requires_image") and int(content.get("story_block_count") or 0) <= 5:
        return 1.25
    return 1.0


def score_content_layout_compatibility(
    content: dict[str, Any],
    layout: dict[str, Any],
) -> dict[str, Any]:
    """Score the seven document-specified factors with equal influence."""

    total_characters = max(1, int(content.get("total_text_characters") or 0))
    capacity = float(layout.get("estimated_text_capacity") or 0.0)
    capacity_score = _balance_score(capacity, total_characters)

    action_count = int(content.get("action_count") or 0)
    preferred_repeated = int(
        content.get("preferred_repeated_regions") or action_count
    )
    repeated_count = int(layout.get("repeated_region_count") or 0)
    if preferred_repeated <= 1:
        action_score = 1.0
    else:
        available_action_regions = max(1, repeated_count)
        ratio = min(preferred_repeated, available_action_regions) / max(
            preferred_repeated, available_action_regions
        )
        action_score = 0.60 + 0.40 * ratio

    image_area = float(layout.get("image_area_ratio") or 0.0)
    if content.get("requires_image"):
        if image_area >= 0.18:
            image_score = 1.0 if image_area <= 0.65 else 0.82
        elif image_area >= 0.08:
            image_score = 0.40 + 0.60 * ((image_area - 0.08) / 0.10)
        else:
            image_score = 0.10 + 0.30 * (image_area / 0.08)
    else:
        image_score = 1.0 if image_area <= 0.60 else 0.75

    content_hierarchy = int(content.get("estimated_hierarchy_levels") or 1)
    layout_hierarchy = int(layout.get("hierarchy_levels") or 1)
    hierarchy_score = 1.0 / (1.0 + abs(content_hierarchy - layout_hierarchy))

    content_fragmentation = min(
        1.0,
        float(content.get("story_block_count") or 0) / 10.0,
    )
    layout_fragmentation = float(layout.get("region_fragmentation") or 0.0)
    fragmentation_score = _clamp(
        1.0 - abs(content_fragmentation - layout_fragmentation),
        0.10,
        1.0,
    )

    title_characters = max(1, int(content.get("title_characters") or 0))
    title_capacity = float(layout.get("title_capacity_characters_at_28px") or 0.0)
    title_score = _clamp(title_capacity / title_characters, 0.05, 1.0)

    body_font_estimate = 14.0 * math.sqrt(max(0.0, capacity / total_characters))
    title_font_estimate = 28.0 * math.sqrt(
        max(0.0, title_capacity / title_characters)
    )
    if action_count > 0:
        action_characters = max(1, int(content.get("action_total_characters") or 0))
        action_characters_per_panel = max(
            1.0,
            action_characters / max(1, min(preferred_repeated, max(1, repeated_count))),
        )
        action_capacity = float(layout.get("largest_text_region_capacity") or 0.0)
        action_font_estimate = 14.0 * math.sqrt(
            max(0.0, action_capacity / action_characters_per_panel)
        )
    else:
        action_font_estimate = 14.0
    font_score = min(
        1.0,
        body_font_estimate / 14.0,
        title_font_estimate / 28.0,
        action_font_estimate / 14.0,
    )
    font_score = _clamp(font_score, 0.05, 1.0)

    factors = {
        "text_capacity_balance": round(capacity_score, 6),
        "action_region_fit": round(action_score, 6),
        "image_prominence_fit": round(image_score, 6),
        "hierarchy_depth_fit": round(hierarchy_score, 6),
        "fragmentation_fit": round(fragmentation_score, 6),
        "title_hero_fit": round(title_score, 6),
        "expected_displayed_font_fit": round(font_score, 6),
    }
    geometric_mean = math.prod(max(1e-9, factors[name]) for name in COMPATIBILITY_FACTORS) ** (
        1.0 / len(COMPATIBILITY_FACTORS)
    )
    preferred_aspect = _preferred_aspect_ratio(content)
    aspect_diagnostic = math.exp(
        -abs(math.log(max(0.1, float(layout.get("aspect_ratio") or 1.0)) / preferred_aspect))
    )
    return {
        "compatibility_score": round(geometric_mean, 6),
        "factor_scores": factors,
        "score_method": "unweighted_geometric_mean_of_seven_document_factors",
        "score_equation": "C = (product(f_i))^(1/7)",
        "score_interpretation": (
            "Deterministic content-layout fit in [0,1]; it is not model confidence."
        ),
        "diagnostics_not_in_score": {
            "preferred_aspect_ratio": preferred_aspect,
            "aspect_ratio_fit": round(aspect_diagnostic, 6),
            "estimated_body_font_px": round(body_font_estimate, 3),
            "estimated_title_font_px": round(title_font_estimate, 3),
            "estimated_action_font_px": round(action_font_estimate, 3),
        },
    }


def _canvas_rows(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for row in read_csv_dicts(path):
        document_id = str(row.get("document_id") or "")
        if document_id and int(safe_float(row.get("page_index")) or 0) == 0:
            rows[document_id] = row
    return rows


def _catalog_rows(path: Path) -> dict[str, dict[str, Any]]:
    return {
        str(row.get("document_id") or ""): row
        for row in read_csv_dicts(path)
        if row.get("document_id")
    }


def _candidate_from_resources(
    *,
    assignment_row: dict[str, Any],
    regions: list[dict[str, Any]],
    canvas_row: dict[str, Any],
    content_signature: dict[str, Any],
    required_roles: list[dict[str, Any]],
    target_display_width: int,
) -> dict[str, Any]:
    document_id = str(assignment_row.get("document_id") or "")
    assignment = assign_required_roles_to_regions(required_roles, regions)
    layout_signature = build_layout_signature(
        document_id,
        regions,
        canvas_row,
        target_display_width=target_display_width,
    )
    compatibility = score_content_layout_compatibility(
        content_signature,
        layout_signature,
    )
    return {
        "document_id": document_id,
        "split": assignment_row.get("split"),
        "framework_id": str(assignment_row.get("framework_id") or ""),
        "variant_id_within_framework": str(
            assignment_row.get("variant_id_within_framework") or ""
        ),
        "variant_label": assignment_row.get("variant_label"),
        "framework_variant": assignment_row.get("framework_variant"),
        "coverage_status": assignment["coverage_status"],
        "score": assignment["score"],
        "role_assignment_score": assignment["score"],
        "required_roles": assignment["required_roles"],
        "assigned_roles": assignment["assigned_roles"],
        "missing_roles": assignment["missing_roles"],
        "slot_bindings": assignment["slot_bindings"],
        "region_count": len(regions),
        "layout_signature": layout_signature,
        **compatibility,
    }


def _base_step45(candidate_scope: dict[str, Any]) -> dict[str, Any]:
    return {
        "pipeline": "clearvis_phase3_step45_visual_role_tagger",
        "version": "0.4.0-v3b",
        "generated_at": now_utc(),
        "status": "visual_roles_assigned",
        "candidate_scope": candidate_scope,
        "candidate_rankings": [],
        "selected_layout_candidate": None,
        "slot_bindings": [],
        "coverage_gate": {},
        "handoff": {
            "visual_role_bindings_locked": True,
            "selection_authority": "deterministic_content_layout_compatibility_v1",
        },
    }


def _compact_preflight(audit: dict[str, Any]) -> dict[str, Any]:
    return {
        key: deepcopy(audit.get(key))
        for key in (
            "status",
            "blocking_reasons",
            "layout_mode",
            "topology_preserved",
            "template_fidelity_mean_iou",
            "allocated_box_area_fraction_after",
            "largest_interior_vertical_gap",
            "largest_empty_interior_fraction",
            "non_footer_vertical_coverage",
            "typography_overflow_binding_ids",
            "missing_required_binding_ids",
            "aesthetic_policy",
            "aesthetic_suitability_status",
            "aesthetic_blocking_reasons",
        )
    }


def _audit_candidate_step5(
    step5_payload: dict[str, Any],
    *,
    content_signature: dict[str, Any],
    layout_policy: str,
    tolerance: float,
    canvas_catalog_path: Path,
    block_positions_path: Path,
    aesthetic_policy: str,
    target_display_width: int,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if step5_payload.get("status") != "scaffold_bound":
        return {
            "status": "fail",
            "blocking_reasons": [
                "Step 5 could not bind all required story blocks to the candidate."
            ],
            "aesthetic_suitability_status": "not_run",
            "aesthetic_blocking_reasons": [],
        }, None
    try:
        return audit_bound_layout(
            step5_payload,
            layout_policy=layout_policy,
            tolerance=tolerance,
            canvas_catalog_path=canvas_catalog_path,
            block_positions_path=block_positions_path,
            include_image_slot=bool(content_signature.get("requires_image")),
            preserve_source_image_slot=False,
            aesthetic_policy=aesthetic_policy,
            target_display_width=target_display_width,
        )
    except (Phase4InputError, ValueError) as exc:
        return {
            "status": "fail",
            "blocking_reasons": [f"Phase 4 preflight failed: {exc}"],
            "aesthetic_suitability_status": "not_run",
            "aesthetic_blocking_reasons": [],
        }, None


def _repair_is_required(
    audit: dict[str, Any],
    *,
    aesthetic_policy: str,
) -> bool:
    if audit.get("status") != "pass":
        return True
    return (
        aesthetic_policy != "off"
        and audit.get("aesthetic_suitability_status") == "fail"
    )


def rank_compatible_layouts(
    *,
    step2_payload: dict[str, Any],
    step4_payload: dict[str, Any],
    matched_document_id: str | None = None,
    matched_step5_payload: dict[str, Any] | None = None,
    matched_step45_payload: dict[str, Any] | None = None,
    atoms_payload: dict[str, Any] | None = None,
    apply_atom_repairs: bool = True,
    candidate_split: str = "train",
    top_k: int = 3,
    preflight_limit: int = 60,
    required_document_id: str | None = None,
    level2_assignments_path: Path = DEFAULT_LEVEL2_ASSIGNMENTS,
    block_positions_path: Path = DEFAULT_BLOCK_POSITIONS,
    canvas_catalog_path: Path = DEFAULT_LAYOUT_CANVAS_CATALOG,
    layoutbank_catalog_path: Path = DEFAULT_LAYOUTBANK_CATALOG,
    layout_policy: str = "tolerant",
    tolerance: float = 0.12,
    aesthetic_policy: str = "report",
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
) -> dict[str, Any]:
    """Rank Track B training layouts and preserve Track A as a benchmark."""

    if step2_payload.get("status") != "story_spec_ready":
        raise ValueError("Step 2 must be story_spec_ready for compatibility ranking.")
    if step4_payload.get("status") != "variant_matched":
        raise ValueError("Step 4 must be variant_matched for Step 5 binding.")
    if candidate_split != "train":
        raise ValueError(
            "Compatibility-selected generation is restricted to split='train' "
            "to prevent held-out LayoutBank leakage."
        )
    if top_k < 1 or preflight_limit < top_k:
        raise ValueError("top_k must be positive and preflight_limit must cover top_k.")

    if atoms_payload is not None:
        validate_content_atoms(atoms_payload)
        content_signature = build_atom_content_signature(
            atoms_payload,
            step2_payload=step2_payload,
        )
    else:
        content_signature = build_content_signature(step2_payload)
    required_roles = required_roles_from_step2(step2_payload)
    assignment_rows = read_csv_dicts(level2_assignments_path)
    assignment_by_document = {
        str(row.get("document_id") or ""): row
        for row in assignment_rows
        if row.get("document_id")
    }
    regions_by_document = group_regions_by_document(
        read_csv_dicts(block_positions_path)
    )
    canvas_by_document = _canvas_rows(canvas_catalog_path)
    catalog_by_document = _catalog_rows(layoutbank_catalog_path)

    ranked: list[dict[str, Any]] = []
    excluded_counts = {
        "wrong_split": 0,
        "missing_regions": 0,
        "missing_canvas": 0,
        "multi_page": 0,
    }
    for row in assignment_rows:
        document_id = str(row.get("document_id") or "")
        if str(row.get("split") or "") != candidate_split:
            excluded_counts["wrong_split"] += 1
            continue
        regions = regions_by_document.get(document_id) or []
        if not regions:
            excluded_counts["missing_regions"] += 1
            continue
        if document_id not in canvas_by_document:
            excluded_counts["missing_canvas"] += 1
            continue
        if len({int(region.get("page_index") or 0) for region in regions}) != 1:
            excluded_counts["multi_page"] += 1
            continue
        ranked.append(
            _candidate_from_resources(
                assignment_row=row,
                regions=regions,
                canvas_row=canvas_by_document[document_id],
                content_signature=content_signature,
                required_roles=required_roles,
                target_display_width=target_display_width,
            )
        )

    ranked.sort(
        key=lambda item: (
            item.get("coverage_status") in {"pass", "not_required"},
            float(item.get("compatibility_score") or 0.0),
            float((item.get("diagnostics_not_in_score") or {}).get("aspect_ratio_fit") or 0.0),
            str(item.get("document_id") or ""),
        ),
        reverse=True,
    )
    for rank, candidate in enumerate(ranked, start=1):
        candidate["rank"] = rank
        candidate["role_coverage_eligible"] = candidate.get("coverage_status") in {
            "pass",
            "not_required",
        }
        candidate["preflight_status"] = "not_run"
        candidate["selection_eligible"] = False
        candidate["technical_preflight_passed"] = False
        candidate["aesthetic_gate_passed"] = False
        candidate["final_acceptance_eligible"] = False
    if required_document_id and not any(
        candidate["document_id"] == required_document_id
        for candidate in ranked
    ):
        raise ValueError(
            f"Required layout {required_document_id!r} is not an eligible "
            f"{candidate_split!r}-split LayoutBank candidate."
        )

    base_step45 = _base_step45(
        {
            "selection_mode": "global_training_split_content_layout_compatibility",
            "candidate_split": candidate_split,
            "held_out_layouts_allowed": False,
        }
    )
    selected_payloads: list[dict[str, Any]] = []
    recommended_payload: dict[str, Any] | None = None
    audited_count = 0
    for candidate in ranked:
        is_required = candidate["document_id"] == required_document_id
        if audited_count >= preflight_limit and not is_required:
            continue
        if not candidate["role_coverage_eligible"]:
            continue
        audited_count += 1
        candidate_step45 = step45_for_candidate(
            base_step45,
            candidate,
            selection_mode="content_layout_compatibility_candidate",
        )
        if atoms_payload is not None:
            candidate_step5 = build_atom_bound_step5(
                step2_payload=step2_payload,
                step4_payload=step4_payload,
                step45_payload=candidate_step45,
                atoms_payload=atoms_payload,
                block_positions_path=block_positions_path,
                preloaded_regions=regions_by_document[candidate["document_id"]],
                apply_repairs=False,
            )
        else:
            candidate_step5 = build_phase3_step5(
                step2_payload=step2_payload,
                step4_payload=step4_payload,
                step45_payload=candidate_step45,
                block_positions_path=block_positions_path,
                preloaded_regions=regions_by_document[candidate["document_id"]],
            )
        audit, selected_layout = _audit_candidate_step5(
            candidate_step5,
            content_signature=content_signature,
            layout_policy=layout_policy,
            tolerance=tolerance,
            canvas_catalog_path=canvas_catalog_path,
            block_positions_path=block_positions_path,
            aesthetic_policy=aesthetic_policy,
            target_display_width=target_display_width,
        )
        if (
            atoms_payload is not None
            and apply_atom_repairs
            and _repair_is_required(audit, aesthetic_policy=aesthetic_policy)
        ):
            before_repair = _compact_preflight(audit)
            candidate_step5 = build_atom_bound_step5(
                step2_payload=step2_payload,
                step4_payload=step4_payload,
                step45_payload=candidate_step45,
                atoms_payload=atoms_payload,
                block_positions_path=block_positions_path,
                preloaded_regions=regions_by_document[candidate["document_id"]],
                apply_repairs=True,
            )
            audit, selected_layout = _audit_candidate_step5(
                candidate_step5,
                content_signature=content_signature,
                layout_policy=layout_policy,
                tolerance=tolerance,
                canvas_catalog_path=canvas_catalog_path,
                block_positions_path=block_positions_path,
                aesthetic_policy=aesthetic_policy,
                target_display_width=target_display_width,
            )
            repair = candidate_step5.setdefault("bounded_repair", {})
            repair["trigger"] = {
                "technical_status_before": before_repair.get("status"),
                "aesthetic_status_before": before_repair.get(
                    "aesthetic_suitability_status"
                ),
                "technical_blocking_reasons_before": before_repair.get(
                    "blocking_reasons"
                )
                or [],
                "aesthetic_blocking_reasons_before": before_repair.get(
                    "aesthetic_blocking_reasons"
                )
                or [],
            }
            repair["outcome"] = {
                "technical_status_after": audit.get("status"),
                "aesthetic_status_after": audit.get(
                    "aesthetic_suitability_status"
                ),
                "successful": audit.get("status") == "pass"
                and audit.get("aesthetic_suitability_status") in {
                    "pass",
                    "not_run",
                },
            }
        elif atoms_payload is not None and apply_atom_repairs:
            repair = candidate_step5.setdefault("bounded_repair", {})
            repair.update(
                {
                    "status": "not_needed",
                    "enabled": False,
                    "operations": [],
                    "operation_count": 0,
                    "immutable_content_changed": False,
                    "trigger": {
                        "technical_status_before": audit.get("status"),
                        "aesthetic_status_before": audit.get(
                            "aesthetic_suitability_status"
                        ),
                    },
                }
            )
        candidate["step5_status"] = candidate_step5.get("status")
        candidate["preflight_status"] = audit["status"]
        candidate["preflight"] = _compact_preflight(audit)
        candidate["technical_preflight_passed"] = audit["status"] == "pass"
        candidate["aesthetic_gate_passed"] = (
            audit.get("aesthetic_suitability_status") in {"pass", "not_run"}
        )
        candidate["selection_eligible"] = candidate["technical_preflight_passed"]
        candidate["final_acceptance_eligible"] = (
            candidate["technical_preflight_passed"]
            and candidate["aesthetic_gate_passed"]
        )
        if candidate["selection_eligible"]:
            candidate_payload = {
                "rank": candidate["rank"],
                "document_id": candidate["document_id"],
                "compatibility_score": candidate["compatibility_score"],
                "final_acceptance_eligible": candidate[
                    "final_acceptance_eligible"
                ],
                "step45_payload": candidate_step45,
                "step5_payload": candidate_step5,
                "layout_audit": selected_layout,
            }
            if len(selected_payloads) < top_k or is_required:
                selected_payloads.append(candidate_payload)
            if candidate["final_acceptance_eligible"] and recommended_payload is None:
                recommended_payload = candidate_payload

    if recommended_payload is None and selected_payloads:
        recommended_payload = selected_payloads[0]

    matched = None
    matched_document_id = matched_document_id or str(
        ((matched_step5_payload or {}).get("scaffold") or {}).get("document_id") or ""
    ) or None
    if matched_document_id:
        row = assignment_by_document.get(matched_document_id)
        regions = regions_by_document.get(matched_document_id) or []
        canvas_row = canvas_by_document.get(matched_document_id)
        if row and regions and canvas_row:
            matched = _candidate_from_resources(
                assignment_row=row,
                regions=regions,
                canvas_row=canvas_row,
                content_signature=content_signature,
                required_roles=required_roles,
                target_display_width=target_display_width,
            )
            matched["benchmark_role"] = "track_a_filename_matched_only"
            matched["eligible_for_track_b"] = matched.get("split") == candidate_split
            matched_atom_step5 = None
            if atoms_payload is not None and matched_step45_payload is not None:
                matched_atom_step5 = build_atom_bound_step5(
                    step2_payload=step2_payload,
                    step4_payload=step4_payload,
                    step45_payload=matched_step45_payload,
                    atoms_payload=atoms_payload,
                    block_positions_path=block_positions_path,
                    preloaded_regions=regions,
                    apply_repairs=False,
                )
            audit_step5 = matched_atom_step5 or (
                matched_step5_payload if atoms_payload is None else None
            )
            if audit_step5:
                matched_audit, _ = _audit_candidate_step5(
                    audit_step5,
                    content_signature=content_signature,
                    layout_policy=layout_policy,
                    tolerance=tolerance,
                    canvas_catalog_path=canvas_catalog_path,
                    block_positions_path=block_positions_path,
                    aesthetic_policy=aesthetic_policy,
                    target_display_width=target_display_width,
                )
                if (
                    atoms_payload is not None
                    and apply_atom_repairs
                    and matched_step45_payload is not None
                    and _repair_is_required(
                        matched_audit,
                        aesthetic_policy=aesthetic_policy,
                    )
                ):
                    matched_atom_step5 = build_atom_bound_step5(
                        step2_payload=step2_payload,
                        step4_payload=step4_payload,
                        step45_payload=matched_step45_payload,
                        atoms_payload=atoms_payload,
                        block_positions_path=block_positions_path,
                        preloaded_regions=regions,
                        apply_repairs=True,
                    )
                    matched_audit, _ = _audit_candidate_step5(
                        matched_atom_step5,
                        content_signature=content_signature,
                        layout_policy=layout_policy,
                        tolerance=tolerance,
                        canvas_catalog_path=canvas_catalog_path,
                        block_positions_path=block_positions_path,
                        aesthetic_policy=aesthetic_policy,
                        target_display_width=target_display_width,
                    )
                matched["preflight"] = _compact_preflight(matched_audit)
            elif atoms_payload is not None:
                matched["preflight"] = {
                    "status": "not_run",
                    "reason": "Atom-aware matched Step 4.5 payload was not supplied.",
                }
            matched["asset_relative_path"] = (
                catalog_by_document.get(matched_document_id) or {}
            ).get("asset_relative_path")
        else:
            matched = {
                "document_id": matched_document_id,
                "status": "resource_missing",
                "benchmark_role": "track_a_filename_matched_only",
            }

    compact_rankings = [
        {
            key: deepcopy(candidate.get(key))
            for key in (
                "rank",
                "document_id",
                "split",
                "framework_id",
                "variant_id_within_framework",
                "variant_label",
                "compatibility_score",
                "factor_scores",
                "diagnostics_not_in_score",
                "coverage_status",
                "role_assignment_score",
                "preflight_status",
                "selection_eligible",
                "technical_preflight_passed",
                "aesthetic_gate_passed",
                "final_acceptance_eligible",
                "preflight",
                "layout_signature",
            )
        }
        for candidate in ranked
    ]
    top_ranked = compact_rankings[:top_k]
    selected_summaries = [
        {
            "rank": item["rank"],
            "document_id": item["document_id"],
            "compatibility_score": item["compatibility_score"],
            "final_acceptance_eligible": item["final_acceptance_eligible"],
        }
        for item in selected_payloads
    ]
    recommended_summary = (
        {
            "rank": recommended_payload["rank"],
            "document_id": recommended_payload["document_id"],
            "compatibility_score": recommended_payload["compatibility_score"],
            "final_acceptance_eligible": recommended_payload[
                "final_acceptance_eligible"
            ],
            "selection_reason": (
                "first_hard_gate_passing_candidate"
                if recommended_payload["final_acceptance_eligible"]
                else "no_hard_gate_passing_candidate_within_preflight_limit"
            ),
        }
        if recommended_payload
        else None
    )
    return {
        "pipeline": "clearvis_phase4_content_layout_compatibility",
        "version": "0.2.0",
        "generated_at": now_utc(),
        "status": "layout_candidates_selected" if selected_payloads else "no_compatible_layout",
        "llm_used": False,
        "method": {
            "name": (
                "atom_content_layout_signature_geometric_mean_v1"
                if atoms_payload is not None
                else "content_layout_signature_geometric_mean_v1"
            ),
            "compatibility_factors": list(COMPATIBILITY_FACTORS),
            "factor_weights": "equal; no tuned per-factor weights",
            "equation": "C = (product(f_i))^(1/7)",
            "mandatory_gates": [
                "visual_role_coverage",
                "step5_required_binding_coverage",
                "phase4_geometry_preflight",
                "phase4_aesthetic_suitability_when_enforced",
            ],
            "score_interpretation": (
                "Compatibility is deterministic engineering fit, not LLM confidence."
            ),
        },
        "track_policy": {
            "track_a": "filename-matched benchmark; held-out test scaffold remains unchanged",
            "track_b": "content-layout selected generation; candidates restricted to training split",
            "candidate_split": candidate_split,
            "held_out_leakage_prevented": True,
        },
        "content_signature": content_signature,
        "content_mode": "immutable_atoms" if atoms_payload is not None else "fixed_blocks",
        "atoms_sha256": atoms_payload.get("atoms_sha256") if atoms_payload else None,
        "atom_repairs_applied": (
            apply_atom_repairs if atoms_payload is not None else None
        ),
        "required_visual_roles": required_roles,
        "candidate_count": len(ranked),
        "preflight_candidate_count": audited_count,
        "excluded_candidate_counts": excluded_counts,
        "top_ranked_candidates": top_ranked,
        "selected_candidates": selected_summaries,
        "recommended_candidate": recommended_summary,
        "operational_acceptance_status": (
            "accepted"
            if recommended_summary
            and recommended_summary.get("final_acceptance_eligible")
            else "rejected_no_hard_gate_pass"
            if recommended_summary
            else "no_technical_candidate"
        ),
        "final_acceptance_candidate_count": sum(
            bool(item.get("final_acceptance_eligible")) for item in compact_rankings
        ),
        "filename_matched_layout": matched,
        "candidate_rankings": compact_rankings,
        "selected_payloads": selected_payloads,
        "recommended_payload": recommended_payload,
        "configuration": {
            "top_k": top_k,
            "preflight_limit": preflight_limit,
            "required_document_id": required_document_id,
            "layout_policy": layout_policy,
            "tolerance": tolerance,
            "aesthetic_policy": aesthetic_policy,
            "target_display_width": target_display_width,
        },
        "provenance": {
            "level2_assignments": portable_path(level2_assignments_path),
            "block_positions": portable_path(block_positions_path),
            "canvas_catalog": portable_path(canvas_catalog_path),
            "layoutbank_catalog": portable_path(layoutbank_catalog_path),
        },
    }


def write_compatibility_outputs(
    result: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "content_layout_compatibility.json"
    report = deepcopy(result)
    selected_payloads = report.pop("selected_payloads", [])
    recommended_payload = report.pop("recommended_payload", None)
    candidate_outputs: list[dict[str, Any]] = []
    for index, item in enumerate(selected_payloads, start=1):
        candidate_dir = output_dir / "selected_candidates" / f"candidate_{index:02d}"
        candidate_dir.mkdir(parents=True, exist_ok=True)
        step45_path = candidate_dir / "step45_visual_roles.json"
        step5_path = candidate_dir / "step5_scaffold_binding.json"
        layout_path = candidate_dir / "layout_preflight.json"
        write_json(step45_path, item["step45_payload"])
        write_json(step5_path, item["step5_payload"])
        write_json(layout_path, item["layout_audit"])
        candidate_outputs.append(
            {
                "rank": item["rank"],
                "document_id": item["document_id"],
                "compatibility_score": item["compatibility_score"],
                "step45": portable_path(step45_path),
                "step5": portable_path(step5_path),
                "layout_preflight": portable_path(layout_path),
            }
        )
    recommended_output = None
    if recommended_payload:
        recommended_output = next(
            (
                item
                for item in candidate_outputs
                if item["rank"] == recommended_payload.get("rank")
                and item["document_id"] == recommended_payload.get("document_id")
            ),
            None,
        )
        if recommended_output is None:
            candidate_dir = output_dir / "recommended_candidate"
            candidate_dir.mkdir(parents=True, exist_ok=True)
            step45_path = candidate_dir / "step45_visual_roles.json"
            step5_path = candidate_dir / "step5_scaffold_binding.json"
            layout_path = candidate_dir / "layout_preflight.json"
            write_json(step45_path, recommended_payload["step45_payload"])
            write_json(step5_path, recommended_payload["step5_payload"])
            write_json(layout_path, recommended_payload["layout_audit"])
            recommended_output = {
                "rank": recommended_payload["rank"],
                "document_id": recommended_payload["document_id"],
                "compatibility_score": recommended_payload["compatibility_score"],
                "step45": portable_path(step45_path),
                "step5": portable_path(step5_path),
                "layout_preflight": portable_path(layout_path),
            }
    report["outputs"] = {
        "report": portable_path(report_path),
        "selected_candidates": candidate_outputs,
        "recommended_candidate": recommended_output,
    }
    write_json(report_path, report)
    return report["outputs"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step2-json", type=Path, required=True)
    parser.add_argument("--step4-json", type=Path, required=True)
    parser.add_argument("--matched-step5-json", type=Path)
    parser.add_argument("--matched-step45-json", type=Path)
    parser.add_argument("--atoms-json", type=Path)
    parser.add_argument(
        "--no-atom-repair",
        action="store_true",
        help="Allocate immutable atoms without bounded padding/geometry repair.",
    )
    parser.add_argument("--matched-document-id")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--preflight-limit", type=int, default=60)
    parser.add_argument(
        "--aesthetic-policy",
        choices=["off", "report", "enforce"],
        default="report",
    )
    parser.add_argument(
        "--target-display-width",
        type=int,
        default=DEFAULT_TARGET_DISPLAY_WIDTH,
    )
    parser.add_argument("--level2-assignments", type=Path, default=DEFAULT_LEVEL2_ASSIGNMENTS)
    parser.add_argument("--block-positions", type=Path, default=DEFAULT_BLOCK_POSITIONS)
    parser.add_argument("--canvas-catalog", type=Path, default=DEFAULT_LAYOUT_CANVAS_CATALOG)
    parser.add_argument("--layoutbank-catalog", type=Path, default=DEFAULT_LAYOUTBANK_CATALOG)
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    matched_step5 = load_json(args.matched_step5_json) if args.matched_step5_json else None
    matched_step45 = load_json(args.matched_step45_json) if args.matched_step45_json else None
    atoms = load_json(args.atoms_json) if args.atoms_json else None
    result = rank_compatible_layouts(
        step2_payload=load_json(args.step2_json),
        step4_payload=load_json(args.step4_json),
        matched_document_id=args.matched_document_id,
        matched_step5_payload=matched_step5,
        matched_step45_payload=matched_step45,
        atoms_payload=atoms,
        apply_atom_repairs=not args.no_atom_repair,
        top_k=args.top_k,
        preflight_limit=args.preflight_limit,
        level2_assignments_path=args.level2_assignments,
        block_positions_path=args.block_positions,
        canvas_catalog_path=args.canvas_catalog,
        layoutbank_catalog_path=args.layoutbank_catalog,
        aesthetic_policy=args.aesthetic_policy,
        target_display_width=args.target_display_width,
    )
    outputs = write_compatibility_outputs(result, args.output_dir)
    if args.stdout:
        summary = deepcopy(result)
        summary.pop("selected_payloads", None)
        summary["outputs"] = outputs
        print(json.dumps(summary, ensure_ascii=True, indent=2))
    else:
        print(f"Compatibility ranking: {result['status']}")
        for item in result.get("selected_candidates") or []:
            print(
                f"  {item['rank']}. {item['document_id']} "
                f"compatibility={item['compatibility_score']:.3f}"
            )
        print(f"Report {outputs['report']}")
    return 0 if result["status"] == "layout_candidates_selected" else 2


if __name__ == "__main__":
    raise SystemExit(main())
