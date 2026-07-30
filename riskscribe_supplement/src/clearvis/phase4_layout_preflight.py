"""Deterministic layout compatibility selection before Phase 4 decoration.

The preflight binds the real Step 2 content to each Step 4.5 candidate, runs
the shared Phase 4 layout fitter, and keeps only candidates that pass the
geometry gate. No LLM call is made in this module.
"""

from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from .phase3_step2_story_spec import write_json
from .phase3_step45_visual_role_tagger import now_utc
from .phase3_step5_scaffold_binding import (
    DEFAULT_BLOCK_POSITIONS,
    build_phase3_step5,
)
from .phase4_canvas import DEFAULT_LAYOUT_CANVAS_CATALOG, resolve_layout_canvas
from .phase4_aesthetic_suitability import (
    DEFAULT_TARGET_DISPLAY_WIDTH,
    audit_aesthetic_suitability,
)
from .phase4_contract import Phase4InputError
from .phase4_image_generation import discover_mutable_image_slot
from .phase4_layout import build_layout
from .phase4_renderer import attach_typography_preflight, audit_typography_fit


PASSING_COVERAGE_STATUSES = {"pass", "not_required"}
SELECTED_CANDIDATE_FIELDS = (
    "document_id",
    "framework_id",
    "variant_id_within_framework",
    "variant_label",
    "framework_variant",
    "rank",
    "score",
    "coverage_status",
    "region_count",
)


def load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return payload


def step45_for_candidate(
    step45_payload: dict[str, Any],
    candidate: dict[str, Any],
    *,
    selection_mode: str,
) -> dict[str, Any]:
    """Return a candidate-specific Step 4.5 artifact without mutating input."""

    output = deepcopy(step45_payload)
    selected = {
        key: candidate.get(key)
        for key in SELECTED_CANDIDATE_FIELDS
        if key in candidate
    }
    selected["selection_mode"] = selection_mode
    output["status"] = "visual_roles_assigned"
    output["selected_layout_candidate"] = selected
    output["slot_bindings"] = deepcopy(candidate.get("slot_bindings") or [])
    output["coverage_gate"] = {
        "status": "pass",
        "required_roles": deepcopy(candidate.get("required_roles") or []),
        "assigned_roles": deepcopy(candidate.get("assigned_roles") or []),
        "missing_roles": [],
        "selected_score": candidate.get("score", 0.0),
    }
    candidate_scope = output.setdefault("candidate_scope", {})
    candidate_scope["selection_mode"] = selection_mode
    candidate_scope["requested_document_id"] = candidate.get("document_id")
    handoff = output.setdefault("handoff", {})
    handoff["visual_role_bindings_locked"] = True
    return output


def _candidate_pool(step45_payload: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = [
        item
        for item in step45_payload.get("candidate_rankings") or []
        if item.get("coverage_status") in PASSING_COVERAGE_STATUSES
    ]
    selected = step45_payload.get("selected_layout_candidate") or {}
    selected_document = selected.get("document_id")
    if selected_document and all(
        item.get("document_id") != selected_document for item in candidates
    ):
        candidates.append(
            {
                **selected,
                "required_roles": (step45_payload.get("coverage_gate") or {}).get(
                    "required_roles", []
                ),
                "assigned_roles": (step45_payload.get("coverage_gate") or {}).get(
                    "assigned_roles", []
                ),
                "missing_roles": [],
                "slot_bindings": step45_payload.get("slot_bindings") or [],
            }
        )
    return sorted(
        candidates,
        key=lambda item: (
            int(item.get("rank") or 10**9),
            str(item.get("document_id") or ""),
        ),
    )


def audit_bound_layout(
    step5_payload: dict[str, Any],
    *,
    layout_policy: str = "tolerant",
    tolerance: float = 0.12,
    canvas_catalog_path: Path = DEFAULT_LAYOUT_CANVAS_CATALOG,
    block_positions_path: Path = DEFAULT_BLOCK_POSITIONS,
    include_image_slot: bool = False,
    preserve_source_image_slot: bool = False,
    aesthetic_policy: str = "report",
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run the shared layout engine and return a compact pass/fail audit."""

    if aesthetic_policy not in {"off", "report", "enforce"}:
        raise ValueError("Aesthetic policy must be 'off', 'report', or 'enforce'.")

    canvas = resolve_layout_canvas(step5_payload, catalog_path=canvas_catalog_path)
    image_slot = None
    if include_image_slot:
        try:
            image_slot = discover_mutable_image_slot(
                step5_payload,
                canvas,
                catalog_path=block_positions_path,
            )
        except (OSError, ValueError):
            image_slot = None
    layout = build_layout(
        step5_payload,
        policy=layout_policy,
        tolerance=tolerance,
        image_slot=image_slot,
        preserve_source_image_slot=preserve_source_image_slot,
    )
    required_binding_ids = {
        str(binding.get("binding_id") or "")
        for binding in step5_payload.get("content_bindings") or []
        if binding.get("required")
    }
    missing_required_binding_ids = sorted(
        required_binding_ids - set(layout.get("boxes") or {})
    )
    if missing_required_binding_ids:
        gate = layout.setdefault("compatibility_gate", {})
        reasons = gate.setdefault("blocking_reasons", [])
        reasons.append(
            "required content bindings have no usable layout box: "
            + ", ".join(missing_required_binding_ids)
        )
        gate["status"] = "fail"
        layout["status"] = "review"
    typography_audit = audit_typography_fit(step5_payload, layout, canvas)
    attach_typography_preflight(layout, typography_audit)
    aesthetic_audit = None
    if aesthetic_policy != "off":
        aesthetic_audit = audit_aesthetic_suitability(
            step5_payload=step5_payload,
            layout=layout,
            canvas=canvas,
            typography_audit=typography_audit,
            target_display_width=target_display_width,
        )
        layout["aesthetic_suitability_audit"] = aesthetic_audit
        if aesthetic_policy == "enforce" and aesthetic_audit["status"] != "pass":
            gate = layout.setdefault("compatibility_gate", {})
            reasons = gate.setdefault("blocking_reasons", [])
            reasons.extend(
                f"aesthetic suitability: {reason}"
                for reason in aesthetic_audit.get("blocking_reasons") or []
                if f"aesthetic suitability: {reason}" not in reasons
            )
            gate["status"] = "fail"
            layout["status"] = "review"
    gate = layout.get("compatibility_gate") or {}
    adjustments = layout.get("adjustments") or []
    audit = {
        "status": "pass" if gate.get("status") == "pass" else "fail",
        "blocking_reasons": list(gate.get("blocking_reasons") or []),
        "layout_mode": layout.get("mode"),
        "topology_preserved": layout.get("topology_preserved"),
        "template_fidelity_mean_iou": layout.get("template_fidelity_mean_iou"),
        "allocated_box_area_fraction_after": layout.get(
            "allocated_box_area_fraction_after"
        ),
        "overlap_warnings": deepcopy(layout.get("overlap_warnings") or []),
        "largest_interior_vertical_gap": (
            layout.get("vertical_void_audit") or {}
        ).get("largest_interior_gap"),
        "largest_empty_interior_fraction": (
            layout.get("empty_region_audit") or {}
        ).get("largest_empty_fraction"),
        "non_footer_vertical_coverage": (
            layout.get("page_utilization_audit") or {}
        ).get("non_footer_vertical_coverage"),
        "out_of_tolerance_adjustment_count": sum(
            1 for item in adjustments if not item.get("within_tolerance", True)
        ),
        "typography_overflow_binding_ids": [
            str(item.get("binding_id"))
            for item in typography_audit
            if item.get("overflow")
        ],
        "missing_required_binding_ids": missing_required_binding_ids,
        "aesthetic_policy": aesthetic_policy,
        "aesthetic_suitability_status": (
            aesthetic_audit.get("status") if aesthetic_audit else "not_run"
        ),
        "aesthetic_blocking_reasons": (
            list(aesthetic_audit.get("blocking_reasons") or [])
            if aesthetic_audit
            else []
        ),
        "aesthetic_suitability_audit": aesthetic_audit,
        "thresholds": {
            "maximum_overlap_fraction": gate.get("maximum_overlap_fraction"),
            "maximum_interior_vertical_gap": gate.get(
                "maximum_interior_vertical_gap"
            ),
            "maximum_empty_interior_rectangle_fraction": gate.get(
                "maximum_empty_interior_rectangle_fraction"
            ),
            "minimum_non_footer_vertical_coverage": gate.get(
                "minimum_non_footer_vertical_coverage"
            ),
        },
    }
    return audit, layout


def select_compatible_layout(
    *,
    step2_payload: dict[str, Any],
    step4_payload: dict[str, Any],
    step45_payload: dict[str, Any],
    block_positions_path: Path = DEFAULT_BLOCK_POSITIONS,
    canvas_catalog_path: Path = DEFAULT_LAYOUT_CANVAS_CATALOG,
    preferred_document_id: str | None = None,
    excluded_document_ids: set[str] | None = None,
    auto_fallback: bool = True,
    layout_policy: str = "tolerant",
    tolerance: float = 0.12,
    include_image_slot: bool = False,
    preserve_source_image_slot: bool = False,
    aesthetic_policy: str = "report",
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
) -> dict[str, Any]:
    """Select the first Phase 3-ranked candidate that passes bound fit checks."""

    if step45_payload.get("status") != "visual_roles_assigned":
        raise ValueError("Step 4.5 must assign visual roles before layout preflight.")

    excluded = set(excluded_document_ids or set())
    selected_before = step45_payload.get("selected_layout_candidate") or {}
    preferred_document_id = preferred_document_id or selected_before.get("document_id")
    candidates = _candidate_pool(step45_payload)
    candidate_audits: list[dict[str, Any]] = []

    for candidate in candidates:
        document_id = str(candidate.get("document_id") or "")
        base = {
            "document_id": document_id,
            "rank": candidate.get("rank"),
            "role_assignment_score": candidate.get("score"),
            "coverage_status": candidate.get("coverage_status"),
            "preferred": document_id == preferred_document_id,
        }
        if document_id in excluded:
            candidate_audits.append(
                {
                    **base,
                    "preflight_status": "excluded",
                    "blocking_reasons": [
                        "Document was excluded by the caller, for example to keep experiment layouts distinct."
                    ],
                }
            )
            continue

        candidate_step45 = step45_for_candidate(
            step45_payload,
            candidate,
            selection_mode="phase4_preflight_candidate",
        )
        candidate_step5 = build_phase3_step5(
            step2_payload=step2_payload,
            step4_payload=step4_payload,
            step45_payload=candidate_step45,
            block_positions_path=block_positions_path,
        )
        if candidate_step5.get("status") != "scaffold_bound":
            audit = {
                "status": "fail",
                "blocking_reasons": [
                    "Step 5 could not bind every required story block to this document."
                ],
            }
        else:
            try:
                audit, _ = audit_bound_layout(
                    candidate_step5,
                    layout_policy=layout_policy,
                    tolerance=tolerance,
                    canvas_catalog_path=canvas_catalog_path,
                    block_positions_path=block_positions_path,
                    include_image_slot=include_image_slot,
                    preserve_source_image_slot=preserve_source_image_slot,
                    aesthetic_policy=aesthetic_policy,
                    target_display_width=target_display_width,
                )
            except (Phase4InputError, ValueError) as exc:
                audit = {
                    "status": "fail",
                    "blocking_reasons": [
                        f"Phase 4 preflight could not validate this candidate: {exc}"
                    ],
                }

        candidate_audits.append(
            {
                **base,
                "preflight_status": audit["status"],
                **{key: value for key, value in audit.items() if key != "status"},
            }
        )
    passing_ids = [
        item["document_id"]
        for item in candidate_audits
        if item.get("preflight_status") == "pass"
    ]
    selected_document_id: str | None = None
    selection_mode = "no_compatible_layout"
    if preferred_document_id in passing_ids:
        selected_document_id = preferred_document_id
        selection_mode = "preferred_candidate_kept"
    elif auto_fallback and passing_ids:
        selected_document_id = passing_ids[0]
        selection_mode = "automatic_same_variant_fallback"

    selected_step45: dict[str, Any] | None = None
    selected_step5: dict[str, Any] | None = None
    selected_layout: dict[str, Any] | None = None
    if selected_document_id:
        candidate = next(
            item for item in candidates if item.get("document_id") == selected_document_id
        )
        selected_step45 = step45_for_candidate(
            step45_payload,
            candidate,
            selection_mode=selection_mode,
        )
        selected_step5 = build_phase3_step5(
            step2_payload=step2_payload,
            step4_payload=step4_payload,
            step45_payload=selected_step45,
            block_positions_path=block_positions_path,
        )
        _, selected_layout = audit_bound_layout(
            selected_step5,
            layout_policy=layout_policy,
            tolerance=tolerance,
            canvas_catalog_path=canvas_catalog_path,
            block_positions_path=block_positions_path,
            include_image_slot=include_image_slot,
            preserve_source_image_slot=preserve_source_image_slot,
            aesthetic_policy=aesthetic_policy,
            target_display_width=target_display_width,
        )

    compatible_candidates = [
        item for item in candidate_audits if item.get("preflight_status") == "pass"
    ]
    rejected_candidates = [
        item for item in candidate_audits if item.get("preflight_status") == "fail"
    ]
    status = "layout_selected" if selected_document_id else "no_compatible_layout"
    return {
        "pipeline": "clearvis_phase4_layout_candidate_preflight",
        "version": "0.1.0",
        "generated_at": now_utc(),
        "status": status,
        "method": "deterministic_bound_region_fit_gate_v1",
        "llm_used": False,
        "aesthetic_policy": aesthetic_policy,
        "target_display_width": target_display_width,
        "preferred_document_id": preferred_document_id,
        "selection_mode": selection_mode,
        "selected_document_id": selected_document_id,
        "selected_layout_candidate": (
            (selected_step45 or {}).get("selected_layout_candidate")
        ),
        "candidate_count": len(candidate_audits),
        "compatible_candidate_count": len(compatible_candidates),
        "rejected_candidate_count": len(rejected_candidates),
        "compatible_candidates": compatible_candidates,
        "rejected_candidates": rejected_candidates,
        "candidate_audits": candidate_audits,
        "selected_layout_audit": selected_layout,
        "selected_step45_payload": selected_step45,
        "selected_step5_payload": selected_step5,
        "handoff": {
            "ready_for_decoration": status == "layout_selected",
            "next": (
                "Generate bounded LLM decoration for the selected compatible Step 5 scaffold."
                if status == "layout_selected"
                else "No candidate passed; report that this framework/variant needs another layout or adaptive reflow."
            ),
        },
    }


def write_preflight_outputs(result: dict[str, Any], output_dir: Path) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "phase4_layout_preflight.json"
    step45_path = output_dir / "step45_visual_roles_selected.json"
    step5_path = output_dir / "step5_scaffold_binding_selected.json"

    report = deepcopy(result)
    selected_step45 = report.pop("selected_step45_payload", None)
    selected_step5 = report.pop("selected_step5_payload", None)
    outputs = {"preflight": str(report_path).replace("\\", "/")}
    if selected_step45 and selected_step5:
        write_json(step45_path, selected_step45)
        write_json(step5_path, selected_step5)
        outputs.update(
            {
                "step45": str(step45_path).replace("\\", "/"),
                "step5": str(step5_path).replace("\\", "/"),
            }
        )
    report["outputs"] = outputs
    write_json(report_path, report)
    return outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step2-json", type=Path, required=True)
    parser.add_argument("--step4-json", type=Path, required=True)
    parser.add_argument("--step45-json", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--preferred-document-id")
    parser.add_argument("--no-fallback", action="store_true")
    parser.add_argument(
        "--layout-policy",
        choices=["strict", "tolerant", "adaptive"],
        default="tolerant",
    )
    parser.add_argument("--tolerance", type=float, default=0.12)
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
    parser.add_argument("--block-positions", type=Path, default=DEFAULT_BLOCK_POSITIONS)
    parser.add_argument(
        "--canvas-catalog",
        type=Path,
        default=DEFAULT_LAYOUT_CANVAS_CATALOG,
    )
    parser.add_argument("--stdout", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = select_compatible_layout(
        step2_payload=load_json(args.step2_json),
        step4_payload=load_json(args.step4_json),
        step45_payload=load_json(args.step45_json),
        block_positions_path=args.block_positions,
        canvas_catalog_path=args.canvas_catalog,
        preferred_document_id=args.preferred_document_id,
        auto_fallback=not args.no_fallback,
        layout_policy=args.layout_policy,
        tolerance=args.tolerance,
        aesthetic_policy=args.aesthetic_policy,
        target_display_width=args.target_display_width,
    )
    outputs = write_preflight_outputs(result, args.output_dir)
    if args.stdout:
        summary = {
            key: value
            for key, value in result.items()
            if key not in {"selected_step45_payload", "selected_step5_payload"}
        }
        summary["outputs"] = outputs
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            f"Preflight {result['status']}: "
            f"{result.get('selected_document_id') or 'no document'}"
        )
        print(f"Report {outputs['preflight']}")
    return 0 if result["status"] == "layout_selected" else 2


if __name__ == "__main__":
    raise SystemExit(main())
