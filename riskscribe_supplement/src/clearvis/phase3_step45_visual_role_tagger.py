"""RiskScribe Phase 3 Step 4.5 visual-role tagger.

Step 4.5 assigns required semantic visual roles to existing LayoutBank block
regions after Step 4 selects a framework/variant. It does not rerun OCR or
layout detection; it only scores already-extracted region types and boxes.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .phase3_step2_story_spec import safe_float, write_json
    from .phase3_step3_framework_match import read_csv_dicts
    from .paths import LAYOUTBANK_DATA_DIR, portable_path
except ImportError:
    from phase3_step2_story_spec import safe_float, write_json
    from phase3_step3_framework_match import read_csv_dicts
    from paths import LAYOUTBANK_DATA_DIR, portable_path


DEFAULT_LEVEL2_ASSIGNMENTS = LAYOUTBANK_DATA_DIR / "level2_assignments.csv"
DEFAULT_BLOCK_POSITIONS = LAYOUTBANK_DATA_DIR / "mineru_layout_block_positions_410.csv"

ROLE_ORDER = ["chart", "map", "kpi"]
CHART_BLOCK_TYPES = {"chart", "secondary_chart", "mini_chart"}
SUPPORTED_VISUAL_ROLES = set(ROLE_ORDER)

IMAGE_LIKE_TYPES = {"image", "chart", "table", "header_image", "footer_image"}
TEXT_LIKE_TYPES = {
    "text",
    "paragraph_title",
    "doc_title",
    "figure_title",
    "aside_text",
    "number",
    "display_formula",
}
FOOTER_TYPES = {"footer", "footer_image", "vision_footnote"}

MIN_ROLE_SCORE = {
    "chart": 0.40,
    "map": 0.38,
    "kpi": 0.40,
}


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def canonicalize_role_requirements(
    role_requirements: list[str | dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Return unique supported roles in stable pipeline order."""

    by_role: dict[str, dict[str, Any]] = {}
    for item in role_requirements or []:
        if isinstance(item, str):
            role = item
            source = "provided"
            reason = "Role was provided by caller."
        else:
            role = str(item.get("role") or "")
            source = str(item.get("source") or "provided")
            reason = str(item.get("reason") or "Role was provided by caller.")
        role = role.lower().strip()
        if role not in SUPPORTED_VISUAL_ROLES:
            continue
        current = by_role.setdefault(
            role,
            {
                "role": role,
                "sources": [],
                "reasons": [],
            },
        )
        if source and source not in current["sources"]:
            current["sources"].append(source)
        if reason and reason not in current["reasons"]:
            current["reasons"].append(reason)
    return [by_role[role] for role in ROLE_ORDER if role in by_role]


def required_roles_from_step2(step2_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive required visual roles from the Step 2 story spec and profile."""

    requirements: list[dict[str, Any]] = []
    story_spec = step2_payload.get("story_spec") or {}
    for role_group in story_spec.get("roles") or []:
        for block in role_group.get("blocks") or []:
            block_type = str(block.get("block_type") or "").lower()
            block_status = str(block.get("status") or "")
            role_name = None
            if block_type in CHART_BLOCK_TYPES:
                role_name = "chart"
            elif block_type == "map":
                role_name = "map"
            elif block_type == "kpi" and block_status != "missing":
                role_name = "kpi"
            if role_name:
                requirements.append(
                    {
                        "role": role_name,
                        "source": "phase3_step2_story_spec",
                        "reason": (
                            f"Story role {role_group.get('role')} includes "
                            f"block_type={block_type}."
                        ),
                    }
                )

    target_profile = step2_payload.get("target_profile") or {}
    block_counts = target_profile.get("block_counts") or {}
    binary = target_profile.get("binary") or {}
    if (safe_float(block_counts.get("count_chart")) or 0.0) > 0:
        requirements.append(
            {
                "role": "chart",
                "source": "phase3_step2_target_profile",
                "reason": "target_profile.block_counts.count_chart > 0.",
            }
        )
    if int(safe_float(binary.get("has_map")) or 0) == 1:
        requirements.append(
            {
                "role": "map",
                "source": "phase3_step2_target_profile",
                "reason": "target_profile.binary.has_map == 1.",
            }
        )
    if int(safe_float(binary.get("has_kpi")) or 0) == 1:
        requirements.append(
            {
                "role": "kpi",
                "source": "phase3_step2_target_profile",
                "reason": "target_profile.binary.has_kpi == 1.",
            }
        )
    return canonicalize_role_requirements(requirements)


def required_roles_from_step1_case(case_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive smoke-test visual roles from saved Step 1/Phase 2 case output.

    These artifacts predate Phase 3 Step 2, so this function uses the Phase 2
    chart-selection fields already present in the case JSON. Spatial compact
    fields alone do not force a map slot; the case must explicitly route to a
    map slot or ask for a map.
    """

    requirements: list[dict[str, Any]] = []
    chart_selection = case_payload.get("chart_selection") or {}
    compact = (case_payload.get("data_shape_signature") or {}).get("compact") or {}
    special_routes = chart_selection.get("special_routes") or []
    route_names = {str(route.get("route") or "") for route in special_routes}
    request_text = str(case_payload.get("user_requirement") or "").lower()

    if (
        chart_selection.get("selection_status") == "chart_category_elected"
        or chart_selection.get("elected_category")
        or chart_selection.get("recommended_subtypes")
    ):
        requirements.append(
            {
                "role": "chart",
                "source": "phase2_chart_selection",
                "reason": "chart_selection selected an IGenBench chart category.",
            }
        )

    if "map_slot" in route_names or " map" in request_text or request_text.startswith("map "):
        requirements.append(
            {
                "role": "map",
                "source": "phase2_special_route",
                "reason": "chart_selection special route or user request requires a map slot.",
            }
        )

    if "kpi_slot" in route_names or compact.get("single_value") is True:
        requirements.append(
            {
                "role": "kpi",
                "source": "phase2_special_route",
                "reason": "single-value data was routed to a KPI/hero-number slot.",
            }
        )

    return canonicalize_role_requirements(requirements)


def parse_region_row(row: dict[str, Any]) -> dict[str, Any]:
    x1 = safe_float(row.get("x1_norm")) or 0.0
    y1 = safe_float(row.get("y1_norm")) or 0.0
    x2 = safe_float(row.get("x2_norm")) or 0.0
    y2 = safe_float(row.get("y2_norm")) or 0.0
    width = max(0.0, x2 - x1)
    height = max(0.0, y2 - y1)
    aspect_ratio = width / height if height else 0.0
    return {
        "document_id": str(row.get("document_id") or ""),
        "page_index": int(safe_float(row.get("page_index")) or 0),
        "block_index": int(safe_float(row.get("block_index")) or 0),
        "layout_type": str(row.get("type") or ""),
        "detector_score": safe_float(row.get("score")),
        "bbox_norm": {
            "x1": x1,
            "y1": y1,
            "x2": x2,
            "y2": y2,
            "cx": safe_float(row.get("cx_norm")) or ((x1 + x2) / 2.0),
            "cy": safe_float(row.get("cy_norm")) or ((y1 + y2) / 2.0),
            "width": width,
            "height": height,
            "aspect_ratio": aspect_ratio,
        },
        "area_fraction": safe_float(row.get("area_fraction")) or 0.0,
        "primary_cell": row.get("primary_cell"),
        "coverage_cells": row.get("coverage_cells"),
    }


def region_key(region: dict[str, Any]) -> str:
    return (
        f"{region['document_id']}:{region['page_index']}:"
        f"{region['block_index']}:{region['layout_type']}"
    )


def type_score_for_role(role: str, layout_type: str) -> float:
    layout_type = layout_type.lower()
    if role == "chart":
        return {
            "chart": 1.00,
            "table": 0.88,
            "image": 0.78,
            "header_image": 0.58,
            "footer_image": 0.20,
        }.get(layout_type, 0.10 if layout_type in TEXT_LIKE_TYPES else 0.05)
    if role == "map":
        return {
            "image": 0.88,
            "chart": 0.66,
            "header_image": 0.56,
            "table": 0.28,
            "footer_image": 0.20,
        }.get(layout_type, 0.06)
    if role == "kpi":
        return {
            "number": 1.00,
            "doc_title": 0.76,
            "paragraph_title": 0.72,
            "text": 0.68,
            "image": 0.52,
            "chart": 0.44,
            "table": 0.24,
        }.get(layout_type, 0.12)
    raise ValueError(f"Unsupported role: {role}")


def area_score_for_role(role: str, region: dict[str, Any]) -> float:
    area = max(0.0, region.get("area_fraction") or 0.0)
    if role in {"chart", "map"}:
        return max(0.0, min(1.0, area / 0.10))
    if role == "kpi":
        if area <= 0.0:
            return 0.0
        if area <= 0.18:
            return max(0.0, min(1.0, area / 0.035))
        return max(0.20, 1.0 - ((area - 0.18) / 0.45))
    return 0.0


def placement_score_for_role(role: str, region: dict[str, Any]) -> float:
    layout_type = region["layout_type"].lower()
    cy = region["bbox_norm"]["cy"]
    if layout_type in FOOTER_TYPES or cy >= 0.88:
        return 0.10
    if role in {"chart", "map"}:
        return 1.0 if cy <= 0.82 else 0.50
    if role == "kpi":
        if cy <= 0.40:
            return 1.0
        if cy <= 0.72:
            return 0.82
        return 0.45
    return 0.0


def role_region_score(role: str, region: dict[str, Any]) -> dict[str, Any]:
    layout_type = region["layout_type"].lower()
    type_score = type_score_for_role(role, layout_type)
    area_score = area_score_for_role(role, region)
    placement_score = placement_score_for_role(role, region)
    if role in {"chart", "map"}:
        score = 0.58 * type_score + 0.27 * area_score + 0.15 * placement_score
    else:
        score = 0.54 * type_score + 0.21 * area_score + 0.25 * placement_score
    score = max(0.0, min(1.0, score))
    reason = role_assignment_reason(role, region, type_score, area_score, placement_score)
    return {
        "score": score,
        "role": role,
        "region": region,
        "reason": reason,
        "score_components": {
            "type": type_score,
            "area": area_score,
            "placement": placement_score,
        },
    }


def role_assignment_reason(
    role: str,
    region: dict[str, Any],
    type_score: float,
    area_score: float,
    placement_score: float,
) -> str:
    layout_type = region["layout_type"].lower()
    if role == "chart" and layout_type == "image":
        return (
            "Generic image block used as a chart-capable visual slot because "
            "LayoutBank does not semantically split every visual image."
        )
    if role == "map" and layout_type == "image":
        return (
            "Generic image block used as a map-capable visual slot; no OCR or "
            "new layout detection was run."
        )
    if role == "kpi" and layout_type == "number":
        return "Existing number block is the strongest KPI/hero-number slot."
    if role == "kpi" and layout_type in TEXT_LIKE_TYPES:
        return "Prominent existing text-like block used as a KPI/hero-number slot."
    return (
        f"Existing {layout_type} block scored {type_score:.2f} type, "
        f"{area_score:.2f} area, {placement_score:.2f} placement for {role}."
    )


def binding_from_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    region = candidate["region"]
    return {
        "role": candidate["role"],
        "document_id": region["document_id"],
        "page_index": region["page_index"],
        "block_index": region["block_index"],
        "layout_type": region["layout_type"],
        "role_score": round(candidate["score"], 6),
        "detector_score": region["detector_score"],
        "bbox_norm": region["bbox_norm"],
        "area_fraction": region["area_fraction"],
        "primary_cell": region["primary_cell"],
        "assignment_reason": candidate["reason"],
        "score_components": candidate["score_components"],
    }


def assign_required_roles_to_regions(
    required_roles: list[str | dict[str, Any]],
    regions: list[dict[str, Any]],
    *,
    max_candidates_per_role: int = 12,
) -> dict[str, Any]:
    role_requirements = canonicalize_role_requirements(required_roles)
    role_names = [item["role"] for item in role_requirements]
    if not role_names:
        return {
            "coverage_status": "not_required",
            "score": 1.0,
            "required_roles": [],
            "assigned_roles": [],
            "missing_roles": [],
            "slot_bindings": [],
            "role_requirements": [],
        }

    candidates_by_role: dict[str, list[dict[str, Any]]] = {}
    for role in role_names:
        threshold = MIN_ROLE_SCORE[role]
        candidates = []
        for region in regions:
            candidate = role_region_score(role, region)
            if candidate["score"] >= threshold:
                candidates.append(candidate)
        candidates.sort(
            key=lambda item: (
                item["score"],
                item["region"]["area_fraction"],
                -item["region"]["bbox_norm"]["cy"],
            ),
            reverse=True,
        )
        candidates_by_role[role] = candidates[:max_candidates_per_role]

    missing_roles = [role for role in role_names if not candidates_by_role[role]]
    if missing_roles:
        return {
            "coverage_status": "fail",
            "score": 0.0,
            "required_roles": role_names,
            "assigned_roles": [],
            "missing_roles": missing_roles,
            "slot_bindings": [],
            "role_requirements": role_requirements,
        }

    best: dict[str, Any] | None = None

    def visit(index: int, used_keys: set[str], chosen: list[dict[str, Any]]) -> None:
        nonlocal best
        if index == len(role_names):
            scores = [item["score"] for item in chosen]
            mean_score = statistics.fmean(scores) if scores else 0.0
            area_total = sum(item["region"]["area_fraction"] for item in chosen)
            candidate = {
                "score": mean_score,
                "area_total": area_total,
                "chosen": list(chosen),
            }
            if best is None or (candidate["score"], candidate["area_total"]) > (
                best["score"],
                best["area_total"],
            ):
                best = candidate
            return
        role = role_names[index]
        for candidate in candidates_by_role[role]:
            key = region_key(candidate["region"])
            if key in used_keys:
                continue
            used_keys.add(key)
            chosen.append(candidate)
            visit(index + 1, used_keys, chosen)
            chosen.pop()
            used_keys.remove(key)

    visit(0, set(), [])
    if best is None:
        return {
            "coverage_status": "fail",
            "score": 0.0,
            "required_roles": role_names,
            "assigned_roles": [],
            "missing_roles": role_names,
            "slot_bindings": [],
            "role_requirements": role_requirements,
        }

    bindings = [binding_from_candidate(candidate) for candidate in best["chosen"]]
    return {
        "coverage_status": "pass",
        "score": round(best["score"], 6),
        "required_roles": role_names,
        "assigned_roles": [binding["role"] for binding in bindings],
        "missing_roles": [],
        "slot_bindings": bindings,
        "role_requirements": role_requirements,
    }


def group_regions_by_document(region_rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in region_rows:
        region = parse_region_row(row)
        if not region["document_id"]:
            continue
        grouped.setdefault(region["document_id"], []).append(region)
    return grouped


def selected_variant_ids(step4_payload: dict[str, Any]) -> tuple[str | None, str | None]:
    selected_variant = step4_payload.get("selected_variant") or {}
    selected_framework = step4_payload.get("selected_framework") or {}
    scaffold_key = (step4_payload.get("handoff") or {}).get("scaffold_key") or {}
    framework_id = (
        selected_variant.get("framework_id")
        or selected_framework.get("framework_id")
        or scaffold_key.get("framework_id")
    )
    variant_id = (
        selected_variant.get("variant_id_within_framework")
        or scaffold_key.get("variant_id_within_framework")
    )
    return (
        str(framework_id) if framework_id is not None and framework_id != "" else None,
        str(variant_id) if variant_id is not None and variant_id != "" else None,
    )


def candidate_documents_from_step4(
    step4_payload: dict[str, Any],
    assignment_rows: list[dict[str, Any]],
) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, Any]]:
    framework_id, variant_id = selected_variant_ids(step4_payload)
    if framework_id is None or variant_id is None:
        raise ValueError("Step 4 payload is missing selected framework/variant identifiers")

    docs: list[str] = []
    meta_by_doc: dict[str, dict[str, Any]] = {}
    for row in assignment_rows:
        if (
            str(row.get("framework_id")) == framework_id
            and str(row.get("variant_id_within_framework")) == variant_id
        ):
            doc_id = str(row.get("document_id") or "")
            if not doc_id:
                continue
            docs.append(doc_id)
            meta_by_doc[doc_id] = {
                "framework_id": str(row.get("framework_id")),
                "variant_id_within_framework": str(row.get("variant_id_within_framework")),
                "variant_label": row.get("variant_label"),
                "framework_variant": row.get("framework_variant"),
            }
    scope = {
        "mode": "selected_framework_variant",
        "framework_id": framework_id,
        "variant_id_within_framework": variant_id,
        "candidate_document_count": len(docs),
    }
    return docs, meta_by_doc, scope


def all_candidate_documents(
    assignment_rows: list[dict[str, Any]],
) -> tuple[list[str], dict[str, dict[str, Any]], dict[str, Any]]:
    docs: list[str] = []
    meta_by_doc: dict[str, dict[str, Any]] = {}
    for row in assignment_rows:
        doc_id = str(row.get("document_id") or "")
        if not doc_id:
            continue
        docs.append(doc_id)
        meta_by_doc[doc_id] = {
            "framework_id": str(row.get("framework_id")),
            "variant_id_within_framework": str(row.get("variant_id_within_framework")),
            "variant_label": row.get("variant_label"),
            "framework_variant": row.get("framework_variant"),
        }
    return docs, meta_by_doc, {
        "mode": "global_layoutbank_smoke_test",
        "candidate_document_count": len(docs),
    }


def rank_layout_candidates(
    required_roles: list[str | dict[str, Any]],
    candidate_document_ids: list[str],
    regions_by_document: dict[str, list[dict[str, Any]]],
    meta_by_document: dict[str, dict[str, Any]] | None = None,
    *,
    ranking_limit: int | None = None,
) -> list[dict[str, Any]]:
    meta_by_document = meta_by_document or {}
    ranked: list[dict[str, Any]] = []
    for doc_id in candidate_document_ids:
        regions = regions_by_document.get(doc_id) or []
        if not regions:
            continue
        assignment = assign_required_roles_to_regions(required_roles, regions)
        ranked.append(
            {
                "document_id": doc_id,
                **meta_by_document.get(doc_id, {}),
                "coverage_status": assignment["coverage_status"],
                "score": assignment["score"],
                "required_roles": assignment["required_roles"],
                "assigned_roles": assignment["assigned_roles"],
                "missing_roles": assignment["missing_roles"],
                "slot_bindings": assignment["slot_bindings"],
                "region_count": len(regions),
            }
        )

    ranked.sort(
        key=lambda item: (
            1 if item["coverage_status"] in {"pass", "not_required"} else 0,
            item["score"],
            item["region_count"],
        ),
        reverse=True,
    )
    for index, item in enumerate(ranked, start=1):
        item["rank"] = index
    return ranked[:ranking_limit] if ranking_limit else ranked


def select_layout_candidate(
    rankings: list[dict[str, Any]],
    requested_document_id: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Select the top passing candidate or validate an explicit user choice."""

    passing_statuses = {"pass", "not_required"}
    if requested_document_id:
        selected = next(
            (
                item
                for item in rankings
                if item.get("document_id") == requested_document_id
            ),
            None,
        )
        if selected is None:
            raise ValueError(
                "Requested layout document is not in the selected framework/variant: "
                f"{requested_document_id}"
            )
        if selected.get("coverage_status") not in passing_statuses:
            missing = ", ".join(selected.get("missing_roles") or []) or "unknown"
            raise ValueError(
                f"Requested layout document {requested_document_id} does not cover "
                f"the required visual roles: {missing}"
            )
        return selected, "explicit_document_id"

    selected = next(
        (item for item in rankings if item.get("coverage_status") in passing_statuses),
        None,
    )
    return selected, "top_ranked_compatible"


def skipped_payload(
    step4_payload: dict[str, Any],
    *,
    level2_assignments_path: Path,
    block_positions_path: Path,
) -> dict[str, Any]:
    return {
        "pipeline": "riskscribe_phase3_step45_visual_role_tagger",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": "skipped_degraded_input",
        "method": "layout_region_assignment_no_ocr_v1",
        "input_status": step4_payload.get("status"),
        "required_visual_roles": [],
        "candidate_scope": None,
        "selected_layout_candidate": None,
        "coverage_gate": {
            "status": "skipped",
            "required_roles": [],
            "assigned_roles": [],
            "missing_roles": [],
        },
        "slot_bindings": [],
        "candidate_rankings": [],
        "notes": [
            "Step 4.5 is not run unless Step 4 has selected a valid Level 2 variant.",
            "The degraded-input guard prevents Step 5 from binding a scaffold to incomplete upstream output.",
        ],
        "handoff": {
            "next": "Resolve upstream degradation, then rerun Phase 3 Step 3, Step 4, and Step 4.5.",
            "visual_role_bindings_locked": False,
        },
        "provenance": {
            "level2_assignments": portable_path(level2_assignments_path),
            "layoutbank_block_positions": portable_path(block_positions_path),
        },
    }


def build_phase3_step45(
    *,
    step4_payload: dict[str, Any],
    step2_payload: dict[str, Any] | None = None,
    required_roles: list[str | dict[str, Any]] | None = None,
    allow_global_candidates: bool = False,
    level2_assignments_path: Path = DEFAULT_LEVEL2_ASSIGNMENTS,
    block_positions_path: Path = DEFAULT_BLOCK_POSITIONS,
    ranking_limit: int = 15,
    selected_document_id: str | None = None,
) -> dict[str, Any]:
    step4_status = step4_payload.get("status")
    if step4_status not in {None, "variant_matched"} and not allow_global_candidates:
        return skipped_payload(
            step4_payload,
            level2_assignments_path=level2_assignments_path,
            block_positions_path=block_positions_path,
        )

    if required_roles is None:
        required_roles = required_roles_from_step2(step2_payload or {})
    role_requirements = canonicalize_role_requirements(required_roles)
    role_names = [item["role"] for item in role_requirements]

    assignment_rows = read_csv_dicts(level2_assignments_path)
    region_rows = read_csv_dicts(block_positions_path)
    regions_by_document = group_regions_by_document(region_rows)

    if allow_global_candidates and step4_status != "variant_matched":
        candidate_docs, meta_by_doc, candidate_scope = all_candidate_documents(assignment_rows)
    else:
        candidate_docs, meta_by_doc, candidate_scope = candidate_documents_from_step4(
            step4_payload,
            assignment_rows,
        )

    all_rankings = rank_layout_candidates(
        role_requirements,
        candidate_docs,
        regions_by_document,
        meta_by_doc,
        ranking_limit=None,
    )
    selected, selection_mode = select_layout_candidate(
        all_rankings,
        requested_document_id=selected_document_id,
    )
    rankings = all_rankings[:ranking_limit] if ranking_limit else all_rankings
    if selected is not None and all(
        item.get("document_id") != selected.get("document_id") for item in rankings
    ):
        rankings.append(selected)
    candidate_scope["selection_mode"] = selection_mode
    candidate_scope["requested_document_id"] = selected_document_id
    status = "visual_roles_assigned" if selected else "no_valid_visual_role_assignment"
    gate_status = "pass" if selected else "fail"
    slot_bindings = selected["slot_bindings"] if selected else []
    selected_candidate = None
    if selected:
        selected_candidate = {
            key: selected.get(key)
            for key in [
                "document_id",
                "framework_id",
                "variant_id_within_framework",
                "variant_label",
                "framework_variant",
                "rank",
                "score",
                "coverage_status",
                "region_count",
            ]
            if key in selected
        }
        selected_candidate["selection_mode"] = selection_mode

    return {
        "pipeline": "riskscribe_phase3_step45_visual_role_tagger",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": status,
        "method": "layout_region_assignment_no_ocr_v1",
        "input_status": step4_status,
        "required_visual_roles": role_requirements,
        "candidate_scope": candidate_scope,
        "selected_layout_candidate": selected_candidate,
        "coverage_gate": {
            "status": gate_status,
            "required_roles": role_names,
            "assigned_roles": selected["assigned_roles"] if selected else [],
            "missing_roles": [] if selected else role_names,
            "selected_score": selected["score"] if selected else 0.0,
        },
        "slot_bindings": slot_bindings,
        "candidate_rankings": rankings,
        "feature_space": {
            "roles": ROLE_ORDER,
            "region_sources": [
                "LayoutBank/MinerU block type",
                "LayoutBank/MinerU normalized bounding box",
                "LayoutBank/MinerU area fraction",
                "LayoutBank/MinerU primary grid cell",
            ],
            "no_ocr_or_layout_rerun": True,
        },
        "notes": [
            "Step 4.5 reuses existing LayoutBank block regions and bounding boxes.",
            "It does not rerun OCR, visual detection, or layout detection.",
            "Generic image regions may satisfy chart/map slots when LayoutBank only labels the visual as image.",
            "The coverage gate must pass before Step 5 can bind content to the scaffold.",
        ],
        "handoff": {
            "next": (
                "Phase 3 Step 5 scaffold binding and content generation"
                if selected
                else "Try the next Step 4 candidate or report no valid scaffold for required visual roles."
            ),
            "visual_role_bindings_locked": bool(selected),
            "scaffold_key": (step4_payload.get("handoff") or {}).get("scaffold_key"),
        },
        "provenance": {
            "level2_assignments": portable_path(level2_assignments_path),
            "layoutbank_block_positions": portable_path(block_positions_path),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run RiskScribe Phase 3 Step 4.5 visual-role tagging.")
    parser.add_argument("--step2-json", help="Path to a Phase 3 Step 2 JSON artifact.")
    parser.add_argument("--step4-json", required=True, help="Path to a Phase 3 Step 4 JSON artifact.")
    parser.add_argument("--level2-assignments", default=str(DEFAULT_LEVEL2_ASSIGNMENTS))
    parser.add_argument("--block-positions", default=str(DEFAULT_BLOCK_POSITIONS))
    parser.add_argument(
        "--layout-document-id",
        help="Optional passing LayoutBank document from the selected framework/variant.",
    )
    parser.add_argument("--output", help="Optional JSON output path.")
    parser.add_argument("--stdout", action="store_true", help="Print JSON to stdout.")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    step2_payload = load_json(Path(args.step2_json)) if args.step2_json else None
    payload = build_phase3_step45(
        step2_payload=step2_payload,
        step4_payload=load_json(Path(args.step4_json)),
        level2_assignments_path=Path(args.level2_assignments),
        block_positions_path=Path(args.block_positions),
        selected_document_id=args.layout_document_id,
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
