"""Stage 07: select a compatible layout and bind locked content."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def run_scaffold_stage(
    step2_payload: dict[str, Any],
    step4_payload: dict[str, Any],
    step45_payload: dict[str, Any],
    atoms_payload: dict[str, Any] | None,
    *,
    output_dir: Path,
    layout_selection_mode: str,
    layout_document_choice: str | None,
    layout_candidate_limit: int,
    aesthetic_policy: str,
    target_display_width: int,
    layout_policy: str,
    tolerance: float,
    apply_atom_repairs: bool,
    ranker: Callable[..., dict[str, Any]],
    compatibility_writer: Callable[..., dict[str, str]],
    preflight_selector: Callable[..., dict[str, Any]],
) -> StageResult:
    def operation() -> StageResult:
        artifacts: dict[str, str] = {}
        compatibility = None
        preflight = None
        step5 = None

        if (
            layout_selection_mode in {"content_compatible", "atom_compatible"}
            and step2_payload.get("status") == "story_spec_ready"
            and step4_payload.get("status") == "variant_matched"
        ):
            matched_document_id = (
                step45_payload.get("selected_layout_candidate") or {}
            ).get("document_id")
            compatibility = ranker(
                step2_payload=step2_payload,
                step4_payload=step4_payload,
                matched_document_id=matched_document_id,
                matched_step45_payload=step45_payload,
                atoms_payload=atoms_payload,
                apply_atom_repairs=apply_atom_repairs,
                top_k=max(3, layout_candidate_limit),
                preflight_limit=max(40, layout_candidate_limit * 4),
                required_document_id=layout_document_choice,
                aesthetic_policy=aesthetic_policy,
                target_display_width=target_display_width,
                layout_policy=layout_policy,
                tolerance=tolerance,
            )
            outputs = compatibility_writer(
                compatibility,
                output_dir / "layout_compatibility",
            )
            artifacts["layout_compatibility"] = outputs["report"]
            selected_payloads = compatibility.get("selected_payloads") or []
            if layout_document_choice:
                selected = next(
                    (
                        item
                        for item in selected_payloads
                        if item.get("document_id") == layout_document_choice
                    ),
                    None,
                )
                if selected is None:
                    raise ValueError(
                        f"Chosen layout {layout_document_choice!r} was not "
                        f"among the {len(selected_payloads)} "
                        "preflight-passing options."
                    )
                if not selected.get("final_acceptance_eligible"):
                    raise ValueError(
                        f"Chosen layout {layout_document_choice!r} did not "
                        "pass the technical and aesthetic acceptance gates."
                    )
                choice_path = output_dir / "layout_option_choice.json"
                write_json(
                    choice_path,
                    {
                        "status": "selected",
                        "selection_role": (
                            "evaluation_or_user_option_choice"
                        ),
                        "document_id": selected["document_id"],
                        "rank": selected["rank"],
                        "compatibility_score": selected[
                            "compatibility_score"
                        ],
                        "final_acceptance_eligible": selected[
                            "final_acceptance_eligible"
                        ],
                        "candidate_limit": layout_candidate_limit,
                        "ranking_unchanged": True,
                    },
                )
                artifacts["layout_option_choice"] = portable_path(choice_path)
            else:
                selected = compatibility.get("recommended_payload") or (
                    selected_payloads[0] if selected_payloads else None
                )
            if selected:
                step5 = selected["step5_payload"]
                selected_step45_path = (
                    output_dir / "step45_content_compatible.json"
                )
                write_json(selected_step45_path, selected["step45_payload"])
                artifacts["step45_selected"] = portable_path(
                    selected_step45_path
                )
            preflight = compatibility
        elif step45_payload.get("status") == "visual_roles_assigned":
            preflight = preflight_selector(
                step2_payload=step2_payload,
                step4_payload=step4_payload,
                step45_payload=step45_payload,
                layout_policy=layout_policy,
                tolerance=tolerance,
                aesthetic_policy=aesthetic_policy,
                target_display_width=target_display_width,
            )
            preflight_path = output_dir / "phase4_layout_preflight.json"
            write_json(preflight_path, preflight)
            artifacts["layout_preflight"] = portable_path(preflight_path)
            step5 = preflight.get("selected_step5_payload")

        if step5:
            step5_path = output_dir / "step5_scaffold_binding.json"
            write_json(step5_path, step5)
            artifacts["step5_scaffold_binding"] = portable_path(step5_path)

        return StageResult(
            result_status=(
                str(step5.get("status"))
                if step5
                else "skipped_degraded_input"
            ),
            artifacts=artifacts,
            value={
                "step5": step5,
                "preflight": preflight,
                "compatibility": compatibility,
            },
            details={
                "layout_selection_mode": layout_selection_mode,
                "selected_document_id": (
                    (step5 or {}).get("scaffold") or {}
                ).get("document_id"),
            },
            execution_status="completed" if step5 else "skipped",
        )

    return execute_stage(
        output_dir,
        step_id="07",
        paper_reference="Phase 3 Step 5",
        name="Scaffold selection and binding",
        description=(
            "Run layout compatibility gates and bind immutable story content "
            "to the selected LayoutBank scaffold."
        ),
        inputs=[
            "step2_story_spec.json",
            "step4_variant_match.json",
            "step45_visual_roles.json",
        ],
        operation=operation,
    )
