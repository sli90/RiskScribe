"""Deterministic compatible-layout planning for the diverse 30-case evaluation."""

from __future__ import annotations

import csv
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .chart30_diverse_cases import (
    DEFAULT_LAYOUT_PLAN_PATH,
    build_retrieval_override,
    load_source_bank,
    load_usecases,
)
from .paths import LAYOUTBANK_DATA_DIR
from .phase3_content_atoms import build_content_atoms
from .phase3_fact_packet import sha256_json
from .phase3_step1_entities import build_phase3_step1
from .phase3_step2_story_spec import build_phase3_step2
from .phase3_step3_framework_match import build_phase3_step3
from .phase3_step4_variant_match import build_phase3_step4
from .phase3_step45_visual_role_tagger import build_phase3_step45
from .phase4_layout_compatibility import rank_compatible_layouts


LAYOUT_PLAN_VERSION = "1.0.0"
DEFAULT_CANDIDATE_LIMIT = 50
DEFAULT_PREFLIGHT_LIMIT = 220
DEFAULT_CANVAS_PATH = (
    LAYOUTBANK_DATA_DIR / "layout_canvas_sizes.csv"
)
VISUAL_BLOCK_TYPES = {"chart", "secondary_chart", "mini_chart", "map"}


def _read_canvas_catalog(path: Path = DEFAULT_CANVAS_PATH) -> dict[str, dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return {
        str(row["document_id"]): {
            "width": float(row["width"]),
            "height": float(row["height"]),
            "aspect_ratio": float(row["aspect_ratio"]),
            "orientation": str(row["orientation"]),
        }
        for row in rows
        if row.get("document_id") and int(row.get("page_index") or 0) == 0
    }


def _chart_slot_diagnostic(
    step5_payload: dict[str, Any],
    *,
    canvas: dict[str, Any],
    preference: str,
) -> dict[str, Any]:
    visual_bindings = [
        binding
        for binding in step5_payload.get("content_bindings") or []
        if str(binding.get("block_type") or "").lower() in VISUAL_BLOCK_TYPES
        and binding.get("status") == "bound"
        and isinstance((binding.get("region") or {}).get("bbox_norm"), dict)
    ]
    regions = []
    canvas_aspect = max(0.01, float(canvas.get("aspect_ratio") or 1.0))
    for binding in visual_bindings:
        bbox = (binding.get("region") or {}).get("bbox_norm") or {}
        width = max(0.0, float(bbox.get("width") or 0.0))
        height = max(0.0, float(bbox.get("height") or 0.0))
        area = width * height
        physical_aspect = (
            width * canvas_aspect / height if height > 0 else 0.0
        )
        regions.append(
            {
                "block_id": binding.get("block_id"),
                "block_type": binding.get("block_type"),
                "area_fraction": round(area, 6),
                "physical_aspect_ratio": round(physical_aspect, 6),
            }
        )
    regions.sort(key=lambda item: item["area_fraction"], reverse=True)
    primary_aspect = (
        float(regions[0]["physical_aspect_ratio"]) if regions else 0.0
    )
    target_aspect = {
        "square": 1.0,
        "wide": 1.6,
        "multi": 1.4,
    }.get(preference, 1.4)
    distance = (
        abs(math.log(max(0.01, primary_aspect) / target_aspect))
        if primary_aspect > 0
        else float("inf")
    )
    if preference == "square":
        preferred_band = 0.70 <= primary_aspect <= 1.45
    elif preference == "wide":
        preferred_band = primary_aspect >= 1.15
    elif preference == "multi":
        preferred_band = len(regions) >= 2
    else:
        preferred_band = bool(regions)
    return {
        "preference": preference,
        "preferred_band_passed": preferred_band,
        "target_aspect_ratio": target_aspect,
        "primary_slot_aspect_ratio": round(primary_aspect, 6),
        "log_aspect_distance": (
            round(distance, 6) if math.isfinite(distance) else None
        ),
        "visual_slot_count": len(regions),
        "visual_slots": regions,
    }


def _build_case_options(
    case: dict[str, Any],
    bank: dict[str, Any],
    *,
    canvas_catalog: dict[str, dict[str, Any]],
    candidate_limit: int,
    preflight_limit: int,
) -> dict[str, Any]:
    retrieval_override = build_retrieval_override(case, bank)
    step1 = build_phase3_step1(
        str(case["requirement"]),
        use_llm=False,
        require_gazetteer=False,
    )
    step2 = build_phase3_step2(
        step1_payload=step1,
        use_llm_narrative=False,
        retrieve_data=False,
        retrieval_override=retrieval_override,
        chart_subtype_choice=str(case["target_subtype"]),
    )
    chart_selection = (
        ((step2.get("retrieval") or {}).get("payload") or {}).get(
            "chart_selection"
        )
        or {}
    )
    selected_subtype = (
        chart_selection.get("selected_subtype") or {}
    ).get("subtype")
    if selected_subtype != case["target_subtype"]:
        raise RuntimeError(
            f"{case['case_id']} selected {selected_subtype!r}; expected "
            f"{case['target_subtype']!r}."
        )

    atoms = build_content_atoms(step2)
    step3 = build_phase3_step3(step2_payload=step2)
    step4 = build_phase3_step4(step3_payload=step3)
    step45 = build_phase3_step45(step4_payload=step4, step2_payload=step2)
    compatibility = rank_compatible_layouts(
        step2_payload=step2,
        step4_payload=step4,
        matched_document_id=(
            (step45.get("selected_layout_candidate") or {}).get(
                "document_id"
            )
        ),
        matched_step45_payload=step45,
        atoms_payload=atoms,
        apply_atom_repairs=True,
        top_k=candidate_limit,
        preflight_limit=preflight_limit,
        aesthetic_policy="report",
        layout_policy="tolerant",
        tolerance=0.12,
    )

    options = []
    preference = str(case.get("chart_slot_preference") or "wide")
    for item in compatibility.get("selected_payloads") or []:
        if not item.get("final_acceptance_eligible"):
            continue
        step5 = item.get("step5_payload") or {}
        scaffold = step5.get("scaffold") or {}
        document_id = str(item.get("document_id") or "")
        canvas = canvas_catalog.get(document_id)
        if not document_id or not canvas:
            continue
        options.append(
            {
                "document_id": document_id,
                "compatibility_rank": int(item.get("rank") or 0),
                "compatibility_score": float(
                    item.get("compatibility_score") or 0.0
                ),
                "framework_id": str(scaffold.get("framework_id") or ""),
                "variant_id_within_framework": str(
                    scaffold.get("variant_id_within_framework") or ""
                ),
                "variant_label": str(scaffold.get("variant_label") or ""),
                "framework_variant": str(
                    scaffold.get("framework_variant") or ""
                ),
                "canvas": canvas,
                "chart_slot": _chart_slot_diagnostic(
                    step5,
                    canvas=canvas,
                    preference=preference,
                ),
                "technical_preflight_status": (
                    (item.get("layout_audit") or {}).get("status") or "pass"
                ),
                "final_acceptance_eligible": True,
            }
        )
    if not options:
        raise RuntimeError(
            f"{case['case_id']} has no final-acceptance-eligible layouts."
        )
    options.sort(
        key=lambda item: (
            not item["chart_slot"]["preferred_band_passed"],
            item["compatibility_rank"],
            (
                item["chart_slot"]["log_aspect_distance"]
                if item["chart_slot"]["log_aspect_distance"] is not None
                else float("inf")
            ),
            item["document_id"],
        )
    )
    elected_category = (
        (chart_selection.get("elected_category") or {}).get("category_id")
    )
    if str(case["target_subtype"]).casefold() == "multi-panel":
        elected_category = "bonus"
    return {
        "case_id": case["case_id"],
        "requirement": case["requirement"],
        "topic": case["topic"],
        "locations": list(case.get("locations") or []),
        "target_subtype": case["target_subtype"],
        "elected_category": elected_category,
        "chart_option_role": (
            "evaluation_selected_from_deterministically_eligible_subtypes"
        ),
        "retrieval_override_sha256": sha256_json(retrieval_override),
        "eligible_layout_count": len(options),
        "preferred_geometry_layout_count": sum(
            bool(item["chart_slot"]["preferred_band_passed"])
            for item in options
        ),
        "options": options,
    }


def _assign_unique_layouts(
    cases_with_options: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cases_by_id = {
        str(item["case_id"]): item for item in cases_with_options
    }
    document_owner: dict[str, str] = {}
    selected_by_case: dict[str, dict[str, Any]] = {}
    geometry_ordered = sorted(
        cases_with_options,
        key=lambda item: (
            item["preferred_geometry_layout_count"],
            item["eligible_layout_count"],
            item["case_id"],
        ),
    )

    def assign_preferred(
        case_id: str,
        seen_documents: set[str],
        seen_cases: set[str],
    ) -> bool:
        if case_id in seen_cases:
            return False
        seen_cases.add(case_id)
        preferred = [
            option
            for option in cases_by_id[case_id]["options"]
            if option["chart_slot"]["preferred_band_passed"]
        ]
        preferred.sort(
            key=lambda option: (
                option["compatibility_rank"],
                (
                    option["chart_slot"]["log_aspect_distance"]
                    if option["chart_slot"]["log_aspect_distance"] is not None
                    else float("inf")
                ),
                option["document_id"],
            )
        )
        for option in preferred:
            document_id = option["document_id"]
            if document_id in seen_documents:
                continue
            seen_documents.add(document_id)
            owner = document_owner.get(document_id)
            if owner is None or assign_preferred(
                owner,
                seen_documents,
                seen_cases,
            ):
                document_owner[document_id] = case_id
                selected_by_case[case_id] = option
                return True
        return False

    for case in geometry_ordered:
        assign_preferred(str(case["case_id"]), set(), set())

    used_documents = set(document_owner)
    for case in geometry_ordered:
        case_id = str(case["case_id"])
        if case_id in selected_by_case:
            continue
        available = [
            option
            for option in case["options"]
            if option["document_id"] not in used_documents
        ]
        if not available:
            raise RuntimeError(
                f"No unique compatible layout remains for {case['case_id']}."
            )
        selected = min(
            available,
            key=lambda option: (
                option["compatibility_rank"],
                (
                    option["chart_slot"]["log_aspect_distance"]
                    if option["chart_slot"]["log_aspect_distance"] is not None
                    else float("inf")
                ),
                option["document_id"],
            ),
        )
        used_documents.add(selected["document_id"])
        document_owner[selected["document_id"]] = case_id
        selected_by_case[case_id] = selected

    assignments: dict[str, dict[str, Any]] = {}
    for case_id, case in cases_by_id.items():
        selected = selected_by_case[case_id]
        assignments[case["case_id"]] = {
            key: value for key, value in case.items() if key != "options"
        } | {
            "document_id": selected["document_id"],
            "compatibility_rank": selected["compatibility_rank"],
            "compatibility_score": selected["compatibility_score"],
            "framework_id": selected["framework_id"],
            "variant_id_within_framework": selected[
                "variant_id_within_framework"
            ],
            "variant_label": selected["variant_label"],
            "framework_variant": selected["framework_variant"],
            "canvas": selected["canvas"],
            "chart_slot": selected["chart_slot"],
            "technical_preflight_status": selected[
                "technical_preflight_status"
            ],
            "final_acceptance_eligible": True,
            "assignment_policy": (
                "maximum_cardinality_preferred_geometry_matching_then_"
                "best_original_rank_for_unmatched_cases"
            ),
        }
    return [
        assignments[case["case_id"]]
        for case in sorted(cases_with_options, key=lambda item: item["case_id"])
    ]


def build_layout_plan(
    *,
    usecases: dict[str, Any],
    bank: dict[str, Any],
    candidate_limit: int = DEFAULT_CANDIDATE_LIMIT,
    preflight_limit: int = DEFAULT_PREFLIGHT_LIMIT,
) -> dict[str, Any]:
    if candidate_limit < 30:
        raise ValueError(
            "candidate_limit must be at least 30 for a 30-layout assignment."
        )
    if preflight_limit < candidate_limit:
        raise ValueError("preflight_limit must cover candidate_limit.")
    canvas_catalog = _read_canvas_catalog()
    cases_with_options = []
    for index, case in enumerate(usecases["cases"], start=1):
        print(
            f"[layout preflight {index}/30] {case['case_id']} "
            f"{case['target_subtype']}",
            flush=True,
        )
        cases_with_options.append(
            _build_case_options(
                case,
                bank,
                canvas_catalog=canvas_catalog,
                candidate_limit=candidate_limit,
                preflight_limit=preflight_limit,
            )
        )
    assignments = _assign_unique_layouts(cases_with_options)
    framework_variants = Counter(
        item["framework_variant"] for item in assignments
    )
    orientations = Counter(item["canvas"]["orientation"] for item in assignments)
    preferred_geometry_count = sum(
        bool(item["chart_slot"]["preferred_band_passed"])
        for item in assignments
    )
    return {
        "schema": "clearvis_chart30_diverse_layout_plan_v1",
        "version": LAYOUT_PLAN_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "evaluation_id": usecases["evaluation_id"],
        "input_hashes": {
            "usecases_sha256": sha256_json(usecases),
            "source_bank_sha256": bank.get("snapshot_sha256"),
        },
        "method": {
            "ranking": (
                "Existing deterministic ClearVis atom-compatible LayoutBank "
                "ranking; its compatibility score and hard gates are unchanged."
            ),
            "hard_constraints": [
                "training-split LayoutBank document",
                "technical preflight pass",
                "aesthetic preflight pass",
                "target chart eligible for the retrieved data shape",
                "one unique document_id per evaluation case",
            ],
            "assignment_order": [
                (
                    "maximize the number of one-to-one assignments whose chart "
                    "slot is in the declared square, wide, or multi band"
                ),
                "order alternatives by the original compatibility rank",
                "fill any unmatched case with its best unused passing layout",
            ],
            "production_note": (
                "Unique chart and layout constraints are controlled evaluation "
                "conditions. Production may reuse the strongest eligible option."
            ),
            "candidate_limit": candidate_limit,
            "preflight_limit": preflight_limit,
            "llm_used": False,
        },
        "coverage": {
            "assignment_count": len(assignments),
            "unique_document_count": len(
                {item["document_id"] for item in assignments}
            ),
            "unique_chart_count": len(
                {item["target_subtype"] for item in assignments}
            ),
            "topic_count": len({item["topic"] for item in assignments}),
            "location_count": len(
                {
                    location
                    for item in assignments
                    for location in item["locations"]
                }
            ),
            "framework_variant_count": len(framework_variants),
            "framework_variant_distribution": dict(
                sorted(framework_variants.items())
            ),
            "orientation_distribution": dict(sorted(orientations.items())),
            "preferred_chart_geometry_count": preferred_geometry_count,
        },
        "assignments": assignments,
    }


def write_layout_plan(
    plan: dict[str, Any],
    path: Path = DEFAULT_LAYOUT_PLAN_PATH,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build_layout_plan_markdown(plan: dict[str, Any]) -> str:
    coverage = plan["coverage"]
    lines = [
        "# Diverse Chart and Layout Preflight",
        "",
        "This is a controlled evaluation plan, not a replacement for the "
        "production top-ranked selector.",
        "",
        "## Coverage",
        "",
        f"- Cases: {coverage['assignment_count']}",
        f"- Unique chart subtypes: {coverage['unique_chart_count']}",
        f"- Unique LayoutBank documents: {coverage['unique_document_count']}",
        f"- Topics: {coverage['topic_count']}",
        f"- Alabama counties: {coverage['location_count']}",
        f"- Framework/variant combinations: {coverage['framework_variant_count']}",
        (
            "- Preferred chart-slot geometry passed: "
            f"{coverage['preferred_chart_geometry_count']}/"
            f"{coverage['assignment_count']}"
        ),
        "",
        "## Assignments",
        "",
        "| Case | Topic | Location | Chart | Layout | Variant | Canvas | Rank |",
        "| --- | --- | --- | --- | --- | --- | --- | ---: |",
    ]
    for item in plan["assignments"]:
        lines.append(
            "| {case} | {topic} | {location} | {chart} | {layout} | "
            "{variant} | {canvas} | {rank} |".format(
                case=item["case_id"],
                topic=item["topic"],
                location=", ".join(item["locations"]),
                chart=item["target_subtype"],
                layout=item["document_id"],
                variant=item["framework_variant"],
                canvas=item["canvas"]["orientation"],
                rank=item["compatibility_rank"],
            )
        )
    lines.extend(
        [
            "",
            "Every listed chart was selected from the deterministic eligible "
            "subtype list for that case. Every listed layout passed technical "
            "and aesthetic preflight before the no-repeat assignment.",
            "",
        ]
    )
    return "\n".join(lines)


def generate_default_layout_plan() -> dict[str, Any]:
    usecases = load_usecases()
    bank = load_source_bank()
    plan = build_layout_plan(usecases=usecases, bank=bank)
    write_layout_plan(plan)
    DEFAULT_LAYOUT_PLAN_PATH.with_suffix(".md").write_text(
        build_layout_plan_markdown(plan),
        encoding="utf-8",
    )
    return plan
