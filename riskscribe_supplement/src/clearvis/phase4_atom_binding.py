"""Atom-aware LayoutBank binding and bounded geometry repair for V3C."""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from .paths import portable_path
from .phase3_content_atoms import (
    build_atom_content_signature,
    load_json,
    validate_content_atoms,
)
from .phase3_step2_story_spec import safe_float, write_json
from .phase3_step45_visual_role_tagger import DEFAULT_BLOCK_POSITIONS
from .phase3_step5_scaffold_binding import (
    compact_region,
    load_regions_for_document,
    now_utc,
    selected_scaffold,
    step45_bindings_by_role,
    truncate,
)
from .phase4_contract import sha256_json


IMAGE_LIKE_REGION_TYPES = {"image", "chart", "table", "header_image", "footer_image"}
TITLE_REGION_TYPES = {"doc_title", "paragraph_title", "header"}
FOOTER_REGION_TYPES = {"footer", "vision_footnote", "footer_image"}
VISUAL_ATOM_ROLES = {"DATA_VISUAL", "MAP", "STATISTIC"}


def _region_key(region: dict[str, Any]) -> str:
    return (
        f"{region.get('document_id')}:{region.get('page_index')}:"
        f"{region.get('block_index')}:{region.get('layout_type')}"
    )


def _bbox_area(region: dict[str, Any]) -> float:
    box = region.get("bbox_norm") or {}
    return max(0.0, float(box.get("width") or 0.0)) * max(
        0.0, float(box.get("height") or 0.0)
    )


def _x_overlap(left: dict[str, Any], right: dict[str, Any]) -> float:
    a = left.get("bbox_norm") or {}
    b = right.get("bbox_norm") or {}
    intersection = max(
        0.0,
        min(float(a.get("x2") or 0.0), float(b.get("x2") or 0.0))
        - max(float(a.get("x1") or 0.0), float(b.get("x1") or 0.0)),
    )
    smaller = min(
        max(1e-9, float(a.get("width") or 0.0)),
        max(1e-9, float(b.get("width") or 0.0)),
    )
    return intersection / smaller


def _with_bbox(region: dict[str, Any], box: dict[str, float]) -> dict[str, Any]:
    output = deepcopy(region)
    width = max(0.0, box["x2"] - box["x1"])
    height = max(0.0, box["y2"] - box["y1"])
    output["bbox_norm"] = {
        "x1": round(box["x1"], 6),
        "y1": round(box["y1"], 6),
        "x2": round(box["x2"], 6),
        "y2": round(box["y2"], 6),
        "cx": round((box["x1"] + box["x2"]) / 2.0, 6),
        "cy": round((box["y1"] + box["y2"]) / 2.0, 6),
        "width": round(width, 6),
        "height": round(height, 6),
        "aspect_ratio": round(width / height, 6) if height else 0.0,
    }
    output["area_fraction"] = round(width * height, 6)
    return output


def _split_region(region: dict[str, Any], split_index: int) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    box = region.get("bbox_norm") or {}
    x1 = float(box.get("x1") or 0.0)
    y1 = float(box.get("y1") or 0.0)
    x2 = float(box.get("x2") or 0.0)
    y2 = float(box.get("y2") or 0.0)
    width = x2 - x1
    height = y2 - y1
    gap = 0.012
    split_axis = None
    children: list[dict[str, float]] = []
    if width >= 0.64 and (width - gap) / 2.0 >= 0.30:
        midpoint = (x1 + x2) / 2.0
        children = [
            {"x1": x1, "y1": y1, "x2": midpoint - gap / 2.0, "y2": y2},
            {"x1": midpoint + gap / 2.0, "y1": y1, "x2": x2, "y2": y2},
        ]
        split_axis = "vertical"
    elif height >= 0.25 and (height - gap) / 2.0 >= 0.11:
        midpoint = (y1 + y2) / 2.0
        children = [
            {"x1": x1, "y1": y1, "x2": x2, "y2": midpoint - gap / 2.0},
            {"x1": x1, "y1": midpoint + gap / 2.0, "x2": x2, "y2": y2},
        ]
        split_axis = "horizontal"
    if not children:
        return [region], None

    output: list[dict[str, Any]] = []
    source_key = _region_key(region)
    for child_index, child_box in enumerate(children, start=1):
        child = _with_bbox(region, child_box)
        child["layout_type"] = "text"
        child["block_index"] = f"{region.get('block_index')}.v{split_index}.{child_index}"
        child["virtual_region"] = True
        child["virtual_region_source"] = source_key
        child["virtual_region_method"] = "bounded_source_region_subdivision_v1"
        output.append(child)
    return output, {
        "operation": "split_repeated_content_region",
        "source_region": source_key,
        "axis": split_axis,
        "gap": gap,
        "child_regions": [_region_key(child) for child in output],
        "content_changed": False,
    }


def _ensure_region_count(
    regions: list[dict[str, Any]],
    required_count: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    output = deepcopy(regions)
    operations: list[dict[str, Any]] = []
    split_index = 0
    while len(output) < required_count:
        split_index += 1
        candidates = sorted(output, key=_bbox_area, reverse=True)
        applied = False
        for candidate in candidates:
            children, operation = _split_region(candidate, split_index)
            if operation is None:
                continue
            output.remove(candidate)
            output.extend(children)
            operations.append(operation)
            applied = True
            break
        if not applied:
            break
    return output, operations


def _role_region_score(atom: dict[str, Any], region: dict[str, Any]) -> float:
    role = str(atom.get("role") or "")
    box = region.get("bbox_norm") or {}
    area = _bbox_area(region)
    cy = float(box.get("cy") or 0.0)
    region_type = str(region.get("layout_type") or "").lower()
    type_score = 0.82 if region_type in {"text", "aside_text", "paragraph_title"} else 0.68
    if role == "ACTION":
        target_area = 0.075
        placement = 0.82 if cy >= 0.38 else 0.60
    elif role == "PRIMARY_WARNING":
        target_area = 0.13
        placement = 0.90 if 0.18 <= cy <= 0.62 else 0.62
    elif role in {"THESIS", "KEY_FACT"}:
        target_area = 0.09
        placement = 0.90 if cy <= 0.62 else 0.68
    else:
        target_area = 0.075
        placement = 0.82
    area_score = max(0.15, 1.0 - min(1.0, abs(area - target_area) / max(target_area, 0.02)))
    return 0.42 * type_score + 0.36 * area_score + 0.22 * placement


def _select_title_region(regions: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not regions:
        return None
    return max(
        regions,
        key=lambda region: (
            1
            if str(region.get("layout_type") or "").lower() in TITLE_REGION_TYPES
            else 0,
            1.0 - float((region.get("bbox_norm") or {}).get("y1") or 0.0),
            float((region.get("bbox_norm") or {}).get("width") or 0.0),
        ),
    )


def _select_source_region(regions: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not regions:
        return None
    return max(
        regions,
        key=lambda region: (
            1
            if str(region.get("layout_type") or "").lower() in FOOTER_REGION_TYPES
            else 0,
            float((region.get("bbox_norm") or {}).get("y2") or 0.0),
            -float(region.get("area_fraction") or 0.0),
        ),
    )


def _select_image_reservation(
    regions: list[dict[str, Any]],
    *,
    image_requirement: str,
) -> dict[str, Any] | None:
    if image_requirement != "dominant":
        return None
    candidates = [
        region
        for region in regions
        if str(region.get("layout_type") or "").lower() in IMAGE_LIKE_REGION_TYPES
        and _bbox_area(region) >= 0.08
    ]
    return max(candidates, key=_bbox_area, default=None)


def _allocate_ordered_atoms(
    atoms: list[dict[str, Any]],
    regions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    ordered_atoms = sorted(atoms, key=lambda atom: int(atom.get("reading_order") or 0))
    ordered_regions = sorted(
        regions,
        key=lambda region: (
            float((region.get("bbox_norm") or {}).get("y1") or 0.0),
            float((region.get("bbox_norm") or {}).get("x1") or 0.0),
        ),
    )
    assignments: list[dict[str, Any]] = []
    start = 0
    for atom_index, atom in enumerate(ordered_atoms):
        remaining_atoms = len(ordered_atoms) - atom_index - 1
        last_candidate_index = len(ordered_regions) - remaining_atoms - 1
        if start > last_candidate_index:
            break
        candidate_indexes = range(start, last_candidate_index + 1)
        selected_index = max(
            candidate_indexes,
            key=lambda index: _role_region_score(atom, ordered_regions[index]),
        )
        region = ordered_regions[selected_index]
        assignments.append(
            {
                "atom": atom,
                "region": region,
                "assignment_score": round(_role_region_score(atom, region), 6),
                "assignment_method": "monotonic_role_aware_region_assignment_v1",
            }
        )
        start = selected_index + 1
    return assignments


def _usable_middle_region(region: dict[str, Any]) -> bool:
    box = region.get("bbox_norm") or {}
    return (
        float(box.get("width") or 0.0) >= 0.24
        and float(box.get("height") or 0.0) >= 0.07
        and _bbox_area(region) >= 0.018
        and str(region.get("layout_type") or "").lower()
        not in FOOTER_REGION_TYPES
    )


def _group_action_atoms(
    actions: list[dict[str, Any]],
    panel_count: int,
) -> list[dict[str, Any]]:
    if not actions:
        return []
    panel_count = max(1, min(panel_count, len(actions)))
    groups: list[list[dict[str, Any]]] = [[] for _ in range(panel_count)]
    for index, atom in enumerate(actions):
        groups[min(panel_count - 1, index * panel_count // len(actions))].append(atom)
    output: list[dict[str, Any]] = []
    for panel_index, members in enumerate(groups, start=1):
        representative = deepcopy(members[0])
        representative["atom_id"] = f"action_panel_{panel_index:02d}"
        representative["text"] = None
        representative["immutable_payload"] = [
            str(member.get("text") or "") for member in members
        ]
        representative["member_atoms"] = deepcopy(members)
        representative["member_atom_ids"] = [
            str(member.get("atom_id") or "") for member in members
        ]
        representative["member_payload_sha256"] = {
            str(member.get("atom_id") or ""): member.get(
                "immutable_payload_sha256"
            )
            for member in members
        }
        representative["reading_order"] = min(
            int(member.get("reading_order") or 0) for member in members
        )
        representative["required"] = any(bool(member.get("required")) for member in members)
        output.append(representative)
    return output


def _visual_role_for_atom(atom: dict[str, Any]) -> str | None:
    source_type = str(atom.get("source_block_type") or "")
    if source_type in {"chart", "secondary_chart", "mini_chart"}:
        return "chart"
    if source_type == "map":
        return "map"
    if source_type == "kpi":
        return "kpi"
    return None


def _compact_atom_region(
    region: dict[str, Any],
    *,
    score: float,
    source: str,
) -> dict[str, Any]:
    compact = compact_region(region, source=source, score=score)
    for key in (
        "virtual_region",
        "virtual_region_source",
        "virtual_region_method",
    ):
        if key in region:
            compact[key] = region[key]
    return compact


def _atom_payload(atom: dict[str, Any]) -> Any:
    if atom.get("role") == "ACTION":
        members = atom.get("member_atoms") or []
        if members:
            return [str(member.get("text") or "") for member in members]
        return [str(atom.get("text") or "")]
    if atom.get("text") is not None:
        return atom.get("text")
    return deepcopy(atom.get("immutable_payload"))


def _binding_from_assignment(
    assignment: dict[str, Any],
    *,
    compact_padding: bool = False,
    hide_role_heading: bool = False,
) -> dict[str, Any]:
    atom = assignment["atom"]
    region = assignment.get("region")
    payload = _atom_payload(atom)
    member_atoms = atom.get("member_atoms") or [atom]
    atom_ids = [str(member.get("atom_id") or "") for member in member_atoms]
    atom_hashes = {
        str(member.get("atom_id") or ""): member.get("immutable_payload_sha256")
        for member in member_atoms
    }
    text = atom.get("text")
    return {
        "binding_id": f"{int(atom.get('reading_order') or 0):02d}_{atom.get('atom_id')}",
        "story_order_index": int(atom.get("reading_order") or 0),
        "story_role": atom.get("source_story_role"),
        "story_role_id": atom.get("source_story_role_id"),
        "communicative_job": atom.get("source_communicative_job"),
        "block_id": atom.get("atom_id"),
        "block_type": atom.get("display_block_type"),
        "required": bool(atom.get("required")),
        "status": "bound" if region else "missing_region",
        "content_summary": truncate(str(text) if text is not None else json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        "content_payload": payload,
        "source": deepcopy(atom.get("source")),
        "provenance_class": atom.get("provenance_class"),
        "fact_ids": deepcopy(atom.get("fact_ids") or []),
        "claim_tags": deepcopy(atom.get("claim_tags") or []),
        "presentation": atom.get("presentation"),
        "narrative_authority": atom.get("narrative_authority"),
        "guidance_mode": atom.get("guidance_mode"),
        "heading": atom.get("heading"),
        "region": (
            _compact_atom_region(
                region,
                score=float(assignment.get("assignment_score") or 0.0),
                source=str(assignment.get("assignment_method") or "atom_assignment"),
            )
            if region
            else None
        ),
        "assignment_reason": assignment.get("assignment_method"),
        "atom_id": atom.get("atom_id"),
        "atom_ids": atom_ids,
        "atom_role": atom.get("role"),
        "atom_importance": atom.get("importance"),
        "atom_immutable_payload_sha256": atom.get("immutable_payload_sha256"),
        "atom_immutable_payload_sha256_by_id": atom_hashes,
        "atom_source_block_snapshot_sha256": atom.get("source_block_snapshot_sha256"),
        "compact_padding": compact_padding,
        "hide_role_heading": hide_role_heading,
    }


def _repair_assignments(
    assignments: list[dict[str, Any]],
    *,
    enabled: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, dict[str, bool]]]:
    output = deepcopy(assignments)
    operations: list[dict[str, Any]] = []
    flags: dict[str, dict[str, bool]] = {}
    if not enabled:
        return (
            output,
            {
                "status": "not_requested",
                "enabled": False,
                "operations": [],
                "immutable_content_changed": False,
            },
            {},
        )

    for assignment in output:
        atom = assignment["atom"]
        atom_id = str(atom.get("atom_id") or "")
        flags[atom_id] = {
            "compact_padding": atom.get("importance") == "critical",
            "hide_role_heading": atom.get("role") == "ACTION",
        }
        if flags[atom_id]["compact_padding"]:
            operations.append(
                {
                    "operation": "reduce_padding",
                    "atom_id": atom_id,
                    "content_changed": False,
                }
            )
        if flags[atom_id]["hide_role_heading"]:
            operations.append(
                {
                    "operation": "hide_redundant_role_heading",
                    "atom_id": atom_id,
                    "hidden_text": "Recommended actions",
                    "hidden_text_authority": "renderer_generic_label_not_immutable_content",
                    "content_changed": False,
                }
            )

    for assignment in output:
        atom = assignment["atom"]
        if atom.get("importance") != "critical" or not assignment.get("region"):
            continue
        box = (assignment["region"] or {}).get("bbox_norm") or {}
        before = deepcopy(box)
        top_limit = 0.025
        bottom_limit = 0.975
        for other in output:
            if other is assignment or not other.get("region"):
                continue
            if _x_overlap(assignment["region"], other["region"]) < 0.20:
                continue
            other_box = (other["region"] or {}).get("bbox_norm") or {}
            if float(other_box.get("y2") or 0.0) <= float(box.get("y1") or 0.0):
                top_limit = max(top_limit, float(other_box.get("y2") or 0.0) + 0.008)
            if float(other_box.get("y1") or 1.0) >= float(box.get("y2") or 0.0):
                bottom_limit = min(bottom_limit, float(other_box.get("y1") or 1.0) - 0.008)
        new_y1 = max(top_limit, float(box.get("y1") or 0.0) - 0.018)
        new_y2 = min(bottom_limit, float(box.get("y2") or 0.0) + 0.018)
        if new_y1 < float(box.get("y1") or 0.0) or new_y2 > float(box.get("y2") or 0.0):
            assignment["region"] = _with_bbox(
                assignment["region"],
                {
                    "x1": float(box.get("x1") or 0.0),
                    "y1": new_y1,
                    "x2": float(box.get("x2") or 0.0),
                    "y2": new_y2,
                },
            )
            operations.append(
                {
                    "operation": "expand_critical_region_into_adjacent_gap",
                    "atom_id": atom.get("atom_id"),
                    "before_bbox": before,
                    "after_bbox": deepcopy(assignment["region"].get("bbox_norm")),
                    "maximum_edge_change": 0.018,
                    "content_changed": False,
                }
            )

    source_assignment = next(
        (item for item in output if item["atom"].get("role") == "SOURCE"),
        None,
    )
    if source_assignment:
        box = (source_assignment["region"] or {}).get("bbox_norm") or {}
        if float(box.get("height") or 0.0) > 0.055:
            before = deepcopy(box)
            y2 = float(box.get("y2") or 0.0)
            source_assignment["region"] = _with_bbox(
                source_assignment["region"],
                {
                    "x1": float(box.get("x1") or 0.0),
                    "y1": y2 - 0.045,
                    "x2": float(box.get("x2") or 0.0),
                    "y2": y2,
                },
            )
            operations.append(
                {
                    "operation": "contract_tertiary_source_region",
                    "atom_id": source_assignment["atom"].get("atom_id"),
                    "before_bbox": before,
                    "after_bbox": deepcopy(
                        source_assignment["region"].get("bbox_norm")
                    ),
                    "content_changed": False,
                }
            )

    title_assignment = next(
        (item for item in output if item["atom"].get("role") == "TITLE"),
        None,
    )
    if title_assignment:
        box = (title_assignment["region"] or {}).get("bbox_norm") or {}
        height = float(box.get("height") or 0.0)
        if height > 0.15:
            before = deepcopy(box)
            y1 = float(box.get("y1") or 0.0)
            title_assignment["region"] = _with_bbox(
                title_assignment["region"],
                {
                    "x1": float(box.get("x1") or 0.0),
                    "y1": y1,
                    "x2": float(box.get("x2") or 0.0),
                    "y2": y1 + 0.14,
                },
            )
            operations.append(
                {
                    "operation": "reduce_title_dominance",
                    "atom_id": title_assignment["atom"].get("atom_id"),
                    "before_bbox": before,
                    "after_bbox": deepcopy(
                        title_assignment["region"].get("bbox_norm")
                    ),
                    "content_changed": False,
                }
            )

    return output, {
        "status": "applied",
        "enabled": True,
        "sequence": [
            "reduce_padding",
            "hide_redundant_role_heading",
            "expand_critical_region_into_adjacent_gap",
            "contract_tertiary_source_region",
            "reduce_title_dominance",
        ],
        "operations": operations,
        "operation_count": len(operations),
        "immutable_content_changed": False,
    }, flags


def build_atom_bound_step5(
    *,
    step2_payload: dict[str, Any],
    step4_payload: dict[str, Any],
    step45_payload: dict[str, Any],
    atoms_payload: dict[str, Any],
    block_positions_path: Path = DEFAULT_BLOCK_POSITIONS,
    preloaded_regions: list[dict[str, Any]] | None = None,
    apply_repairs: bool = True,
) -> dict[str, Any]:
    validate_content_atoms(atoms_payload)
    selected = step45_payload.get("selected_layout_candidate") or {}
    document_id = str(selected.get("document_id") or "")
    if not document_id:
        raise ValueError("Step 4.5 must identify a candidate document for atom binding.")
    regions = (
        deepcopy(preloaded_regions)
        if preloaded_regions is not None
        else load_regions_for_document(block_positions_path, document_id)
    )
    regions = [
        region
        for region in regions
        if str(region.get("document_id") or "") == document_id
        and int(region.get("page_index") or 0) == 0
    ]
    if not regions:
        raise ValueError(f"No LayoutBank regions found for {document_id}.")

    atoms = deepcopy(atoms_payload.get("atoms") or [])
    visual_bindings = step45_bindings_by_role(step45_payload)
    used_keys: set[str] = set()
    assignments: list[dict[str, Any]] = []
    missing_atoms: list[dict[str, Any]] = []

    for atom in atoms:
        visual_role = _visual_role_for_atom(atom)
        if not visual_role:
            continue
        region = visual_bindings.get(visual_role)
        if region and _region_key(region) not in used_keys:
            used_keys.add(_region_key(region))
            assignments.append(
                {
                    "atom": atom,
                    "region": region,
                    "assignment_score": safe_float(region.get("role_score")) or 1.0,
                    "assignment_method": f"phase3_step45_locked_{visual_role}_role",
                }
            )
        else:
            candidates = [
                region
                for region in regions
                if _region_key(region) not in used_keys
                and str(region.get("layout_type") or "").lower()
                in IMAGE_LIKE_REGION_TYPES
            ]
            region = max(candidates, key=_bbox_area, default=None)
            if region:
                used_keys.add(_region_key(region))
                assignments.append(
                    {
                        "atom": atom,
                        "region": region,
                        "assignment_score": 0.72,
                        "assignment_method": "atom_visual_fallback_image_like_region",
                    }
                )
            else:
                missing_atoms.append(atom)

    available = [region for region in regions if _region_key(region) not in used_keys]
    signature = build_atom_content_signature(
        atoms_payload,
        step2_payload=step2_payload,
    )
    image_reservation = _select_image_reservation(
        available,
        image_requirement=str(signature.get("image_requirement") or "none"),
    )
    if image_reservation:
        available = [
            region for region in available if _region_key(region) != _region_key(image_reservation)
        ]

    text_atoms = [atom for atom in atoms if _visual_role_for_atom(atom) is None]
    title_atom = next((atom for atom in text_atoms if atom.get("role") == "TITLE"), None)
    source_atoms = [atom for atom in text_atoms if atom.get("role") == "SOURCE"]
    middle_atoms = [
        atom
        for atom in text_atoms
        if atom is not title_atom and atom.get("role") != "SOURCE"
    ]

    title_region = _select_title_region(available) if title_atom else None
    if title_region:
        available.remove(title_region)
        assignments.append(
            {
                "atom": title_atom,
                "region": title_region,
                "assignment_score": 1.0,
                "assignment_method": "atom_title_top_region_assignment",
            }
        )
    elif title_atom:
        missing_atoms.append(title_atom)

    source_regions: list[dict[str, Any]] = []
    for source_atom in reversed(source_atoms):
        source_region = _select_source_region(available)
        if source_region:
            available.remove(source_region)
            source_regions.append(source_region)
            assignments.append(
                {
                    "atom": source_atom,
                    "region": source_region,
                    "assignment_score": 1.0,
                    "assignment_method": "atom_source_footer_region_assignment",
                }
            )
        elif source_atom.get("required"):
            missing_atoms.append(source_atom)

    usable_available = [region for region in available if _usable_middle_region(region)]
    discarded_region_count = len(available) - len(usable_available)
    supporting_atoms = [
        atom for atom in middle_atoms if atom.get("role") != "ACTION"
    ]
    action_atoms = [atom for atom in middle_atoms if atom.get("role") == "ACTION"]
    minimum_panel_count = len(supporting_atoms) + (1 if action_atoms else 0)
    usable_available, split_operations = _ensure_region_count(
        usable_available,
        minimum_panel_count,
    )
    available_action_panels = max(0, len(usable_available) - len(supporting_atoms))
    grouped_actions = _group_action_atoms(
        action_atoms,
        min(len(action_atoms), available_action_panels),
    ) if action_atoms and available_action_panels > 0 else []
    allocatable_atoms = sorted(
        supporting_atoms + grouped_actions,
        key=lambda atom: int(atom.get("reading_order") or 0),
    )
    middle_assignments = _allocate_ordered_atoms(
        allocatable_atoms,
        usable_available,
    )
    assignments.extend(middle_assignments)
    assigned_middle_ids = {
        str(member.get("atom_id") or "")
        for item in middle_assignments
        for member in (item["atom"].get("member_atoms") or [item["atom"]])
    }
    missing_atoms.extend(
        atom
        for atom in middle_atoms
        if str(atom.get("atom_id")) not in assigned_middle_ids and atom.get("required")
    )

    repaired_assignments, repair_result, repair_flags = _repair_assignments(
        assignments,
        enabled=apply_repairs,
    )
    allocation_operations = list(split_operations)
    if grouped_actions:
        allocation_operations.append(
            {
                "operation": "distribute_repeated_atoms",
                "atom_count": len(action_atoms),
                "panel_count": len(grouped_actions),
                "groups": [
                    list(group.get("member_atom_ids") or [])
                    for group in grouped_actions
                ],
                "content_changed": False,
            },
        )
    atom_allocation = {
        "status": "complete",
        "method": "monotonic_role_aware_region_assignment_v1",
        "operations": allocation_operations,
        "operation_count": len(allocation_operations),
        "virtual_region_split_count": len(split_operations),
        "discarded_too_small_region_count": discarded_region_count,
        "action_atom_count": len(action_atoms),
        "action_panel_count": len(grouped_actions),
        "immutable_content_changed": False,
    }
    repaired_assignments.sort(
        key=lambda item: int(item["atom"].get("reading_order") or 0)
    )
    content_bindings = []
    for assignment in repaired_assignments:
        atom_id = str(assignment["atom"].get("atom_id") or "")
        flags = repair_flags.get(atom_id, {}) if apply_repairs else {}
        content_bindings.append(
            _binding_from_assignment(
                assignment,
                compact_padding=bool(flags.get("compact_padding")),
                hide_role_heading=bool(flags.get("hide_role_heading")),
            )
        )

    required_ids = {
        str(atom.get("atom_id")) for atom in atoms if atom.get("required")
    }
    bound_ids = {
        str(atom_id)
        for binding in content_bindings
        for atom_id in binding.get("atom_ids") or [binding.get("atom_id")]
    }
    missing_required_ids = sorted(required_ids - bound_ids)
    atom_hashes_before = {
        str(atom.get("atom_id")): atom.get("immutable_payload_sha256")
        for atom in atoms
    }
    atom_hashes_after = {
        str(atom_id): atom_hash
        for binding in content_bindings
        for atom_id, atom_hash in (
            binding.get("atom_immutable_payload_sha256_by_id") or {}
        ).items()
    }
    integrity_passed = all(
        atom_hashes_after.get(atom_id) == atom_hash
        for atom_id, atom_hash in atom_hashes_before.items()
        if atom_id in bound_ids
    ) and not missing_required_ids
    status = (
        "scaffold_bound"
        if not missing_required_ids and integrity_passed
        else "incomplete_binding_needs_review"
    )
    return {
        "pipeline": "clearvis_phase4_v3c_atom_scaffold_binding",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": status,
        "method": "immutable_atom_monotonic_allocation_with_bounded_repair_v1",
        "input_status": {
            "step2": step2_payload.get("status"),
            "step4": step4_payload.get("status"),
            "step45": step45_payload.get("status"),
            "atoms": atoms_payload.get("status"),
        },
        "fact_packet_sha256": (step2_payload.get("fact_packet") or {}).get(
            "packet_sha256"
        ),
        "narrative_plan_sha256": (
            step2_payload.get("narrative_contract") or {}
        ).get("plan_sha256"),
        "narrative_authority": (
            step2_payload.get("narrative_contract") or {}
        ).get("authority"),
        "scaffold": selected_scaffold(step4_payload, step45_payload),
        "story_order": [atom.get("atom_id") for atom in atoms],
        "content_atoms": {
            "atoms_sha256": atoms_payload.get("atoms_sha256"),
            "atom_count": len(atoms),
            "signature": signature,
        },
        "content_bindings": content_bindings,
        "coverage_audit": {
            "status": "pass" if not missing_required_ids else "fail",
            "required_blocks": len(required_ids),
            "bound_required_blocks": len(required_ids) - len(missing_required_ids),
            "missing_required_blocks": missing_required_ids,
            "optional_unbound_blocks": [
                atom.get("atom_id")
                for atom in atoms
                if not atom.get("required") and str(atom.get("atom_id")) not in bound_ids
            ],
            "visual_role_bindings_locked": True,
        },
        "atom_integrity_audit": {
            "status": "pass" if integrity_passed else "fail",
            "source_atoms_sha256": atoms_payload.get("atoms_sha256"),
            "required_atom_count": len(required_ids),
            "bound_atom_count": len(bound_ids),
            "all_required_atoms_bound_once": not missing_required_ids
            and len(bound_ids) == sum(
                len(binding.get("atom_ids") or [binding.get("atom_id")])
                for binding in content_bindings
            ),
            "immutable_payload_hashes_preserved": integrity_passed,
            "immutable_content_changed": False,
        },
        "atom_allocation": atom_allocation,
        "bounded_repair": repair_result,
        "reserved_mutable_image_region": (
            compact_region(
                image_reservation,
                source="atom_allocator_dominant_image_reservation",
            )
            if image_reservation
            else None
        ),
        "rendering_plan": {
            "mode": "layoutbank_atom_scaffold_content_plan",
            "document_id": document_id,
            "normalized_coordinate_system": "LayoutBank/MinerU bbox_norm",
            "slot_count": len(content_bindings),
            "bound_slot_count": len(content_bindings),
            "atom_aware": True,
            "bounded_repair_applied": apply_repairs,
        },
        "handoff": {
            "next": "Render the immutable atom-aware scaffold.",
            "scaffold_binding_locked": status == "scaffold_bound",
            "ready_for_renderer": status == "scaffold_bound",
        },
        "provenance": {
            "layoutbank_block_positions": portable_path(block_positions_path),
            "atom_extraction_method": atoms_payload.get("method"),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step2-json", type=Path, required=True)
    parser.add_argument("--step4-json", type=Path, required=True)
    parser.add_argument("--step45-json", type=Path, required=True)
    parser.add_argument("--atoms-json", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--no-repair", action="store_true")
    parser.add_argument("--block-positions", type=Path, default=DEFAULT_BLOCK_POSITIONS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload = build_atom_bound_step5(
        step2_payload=load_json(args.step2_json),
        step4_payload=load_json(args.step4_json),
        step45_payload=load_json(args.step45_json),
        atoms_payload=load_json(args.atoms_json),
        block_positions_path=args.block_positions,
        apply_repairs=not args.no_repair,
    )
    write_json(args.output_json, payload)
    print(
        f"Atom binding: {payload['status']} "
        f"({len(payload.get('content_bindings') or [])} bindings)"
    )
    print(f"Output {args.output_json}")
    return 0 if payload.get("status") == "scaffold_bound" else 2


if __name__ == "__main__":
    raise SystemExit(main())
