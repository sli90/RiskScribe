"""Canonical production orchestrator built from separated pipeline stages."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..paths import portable_path
from ..phase3_content_atoms import build_content_atoms
from ..phase3_fact_packet import sha256_json
from ..phase3_step1_entities import build_phase3_step1
from ..phase3_step2_story_spec import (
    build_phase3_step2,
    prepare_phase2_retrieval,
)
from ..phase3_step3_framework_match import build_phase3_step3
from ..phase3_step4_variant_match import build_phase3_step4
from ..phase3_step45_visual_role_tagger import build_phase3_step45
from ..phase4_aesthetic_suitability import DEFAULT_TARGET_DISPLAY_WIDTH
from ..phase4_layout_compatibility import (
    rank_compatible_layouts,
    write_compatibility_outputs,
)
from ..phase4_layout_preflight import select_compatible_layout
from ..phase4_renderer import render_phase4_from_files
from ..phase5_background_media_review import run_background_media_review
from ..phase5_multi_agent_revision import render_png
from ..result_publisher import publish_final_result
from .io import write_json
from .stages import (
    run_entities_stage,
    run_framework_stage,
    run_publish_stage,
    run_render_stage,
    run_retrieval_stage,
    run_review_stage,
    run_scaffold_stage,
    run_story_stage,
    run_variant_stage,
    run_visual_roles_stage,
)
from .step_manifest import (
    STEP_MANIFEST_NAME,
    finalize_step_manifest,
    initialize_step_manifest,
)


MODULAR_PIPELINE_VERSION = "1.2.0"
VALID_LAYOUT_SELECTION_MODES = {
    "phase3_variant",
    "content_compatible",
    "atom_compatible",
}


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_configuration(
    *,
    layout_selection_mode: str,
    layout_document_choice: str | None,
    layout_candidate_limit: int,
    max_review_rounds: int,
) -> None:
    if layout_selection_mode not in VALID_LAYOUT_SELECTION_MODES:
        raise ValueError(
            "layout_selection_mode must be 'phase3_variant', "
            "'content_compatible', or 'atom_compatible'."
        )
    if (
        layout_document_choice
        and layout_selection_mode
        not in {"content_compatible", "atom_compatible"}
    ):
        raise ValueError(
            "layout_document_choice requires content_compatible or "
            "atom_compatible layout selection."
        )
    if layout_candidate_limit < 1:
        raise ValueError("layout_candidate_limit must be positive.")
    if max_review_rounds not in {1, 2}:
        raise ValueError("max_review_rounds must be 1 or 2.")


def _selection_manifest(
    *,
    request: str,
    output_dir: Path,
    step1: dict[str, Any],
    step2: dict[str, Any],
    step3: dict[str, Any],
    step4: dict[str, Any],
    step45: dict[str, Any],
    step5: dict[str, Any] | None,
    atoms: dict[str, Any] | None,
    preflight: dict[str, Any] | None,
    compatibility: dict[str, Any] | None,
    artifacts: dict[str, str],
    layout_selection_mode: str,
    layout_document_choice: str | None,
    layout_candidate_limit: int,
    chart_subtype_choice: str | None,
    aesthetic_policy: str,
    apply_atom_repairs: bool,
) -> dict[str, Any]:
    statuses = {
        "step1": step1.get("status"),
        "step2": step2.get("status"),
        "step3": step3.get("status"),
        "step4": step4.get("status"),
        "step45": step45.get("status"),
        "preflight": preflight.get("status") if preflight else "not_run",
        "layout_compatibility": (
            compatibility.get("status") if compatibility else "not_run"
        ),
        "layout_acceptance": (
            compatibility.get("operational_acceptance_status")
            if compatibility
            else "not_run"
        ),
        "content_atoms": atoms.get("status") if atoms else "not_run",
        "step5": step5.get("status") if step5 else "not_run",
        "phase4": "not_run",
    }
    status = (
        "phase3_ready"
        if step5 and step5.get("status") == "scaffold_bound"
        else "degraded"
    )
    manifest = {
        "pipeline": "clearvis_modular_selection",
        "version": MODULAR_PIPELINE_VERSION,
        "generated_at": _now_utc(),
        "status": status,
        "request": request,
        "statuses": statuses,
        "fact_packet_sha256": (
            step2.get("fact_packet") or {}
        ).get("packet_sha256"),
        "narrative": {
            "authority": (
                step2.get("narrative_contract") or {}
            ).get("authority"),
            "model": (
                step2.get("narrative_contract") or {}
            ).get("model"),
            "validation": (
                (step2.get("narrative_contract") or {}).get("validation") or {}
            ).get("status"),
            "multi_agent_checker_used": False,
        },
        "layout_selection_mode": layout_selection_mode,
        "layout_document_choice": layout_document_choice,
        "layout_candidate_limit": layout_candidate_limit,
        "chart_subtype_choice": chart_subtype_choice,
        "aesthetic_policy": aesthetic_policy,
        "target_display_width": DEFAULT_TARGET_DISPLAY_WIDTH,
        "atom_repairs_applied": (
            bool(((step5 or {}).get("bounded_repair") or {}).get("enabled"))
            if layout_selection_mode == "atom_compatible"
            else None
        ),
        "atom_repair": (
            {
                "policy_enabled": apply_atom_repairs,
                "status": (
                    (step5 or {}).get("bounded_repair") or {}
                ).get("status"),
                "operation_count": int(
                    (
                        (step5 or {}).get("bounded_repair") or {}
                    ).get("operation_count")
                    or 0
                ),
                "immutable_content_changed": (
                    (step5 or {}).get("bounded_repair") or {}
                ).get("immutable_content_changed"),
            }
            if layout_selection_mode == "atom_compatible"
            else None
        ),
        "artifacts": {
            **artifacts,
            "step_execution_manifest": portable_path(
                output_dir / STEP_MANIFEST_NAME
            ),
        },
    }
    write_json(output_dir / "pipeline_run.json", manifest)
    return manifest


def run_modular_pipeline(
    request: str,
    *,
    output_dir: Path,
    use_llm_step1: bool = False,
    step1_model: str | None = None,
    require_gazetteer: bool = True,
    use_llm_narrative: bool = True,
    narrative_model: str,
    allow_narrative_fallback: bool = False,
    retrieve_data: bool = True,
    retrieval_limit: int = 50,
    retrieval_override: dict[str, Any] | None = None,
    chart_subtype_choice: str | None = None,
    layout_selection_mode: str = "phase3_variant",
    layout_document_choice: str | None = None,
    layout_candidate_limit: int = 3,
    aesthetic_policy: str = "report",
    decoration_model: str,
    image_model: str,
    map_provider: str,
    review_mode: str = "review-and-revise",
    semantic_model: str,
    visual_model: str,
    revision_model: str,
    max_review_rounds: int = 2,
    apply_atom_repairs: bool = True,
    aesthetic_batch_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run all production stages while preserving each intermediate contract."""

    _validate_configuration(
        layout_selection_mode=layout_selection_mode,
        layout_document_choice=layout_document_choice,
        layout_candidate_limit=layout_candidate_limit,
        max_review_rounds=max_review_rounds,
    )
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    initialize_step_manifest(output_dir, request=request)
    artifacts: dict[str, str] = {}

    entities_result = run_entities_stage(
        request,
        output_dir=output_dir,
        builder=build_phase3_step1,
        use_llm=use_llm_step1,
        model=step1_model,
        require_gazetteer=require_gazetteer,
    )
    artifacts.update(entities_result.artifacts)
    step1 = entities_result.value

    retrieval_result = run_retrieval_stage(
        request,
        step1,
        output_dir=output_dir,
        builder=prepare_phase2_retrieval,
        retrieve_data=retrieve_data,
        retrieval_limit=max(1, retrieval_limit),
        retrieval_override=retrieval_override,
        chart_subtype_choice=chart_subtype_choice,
    )
    artifacts.update(retrieval_result.artifacts)
    prepared_retrieval = retrieval_result.value

    story_result = run_story_stage(
        step1,
        prepared_retrieval,
        output_dir=output_dir,
        builder=build_phase3_step2,
        atom_builder=build_content_atoms,
        use_llm_narrative=use_llm_narrative,
        narrative_model=narrative_model,
        allow_narrative_fallback=allow_narrative_fallback,
        layout_selection_mode=layout_selection_mode,
    )
    artifacts.update(story_result.artifacts)
    step2 = story_result.value["step2"]
    atoms = story_result.value["atoms"]

    framework_result = run_framework_stage(
        step2,
        output_dir=output_dir,
        builder=build_phase3_step3,
    )
    artifacts.update(framework_result.artifacts)
    step3 = framework_result.value

    variant_result = run_variant_stage(
        step3,
        output_dir=output_dir,
        builder=build_phase3_step4,
    )
    artifacts.update(variant_result.artifacts)
    step4 = variant_result.value

    roles_result = run_visual_roles_stage(
        step4,
        step2,
        output_dir=output_dir,
        builder=build_phase3_step45,
    )
    artifacts.update(roles_result.artifacts)
    step45 = roles_result.value

    scaffold_result = run_scaffold_stage(
        step2,
        step4,
        step45,
        atoms,
        output_dir=output_dir,
        layout_selection_mode=layout_selection_mode,
        layout_document_choice=layout_document_choice,
        layout_candidate_limit=layout_candidate_limit,
        aesthetic_policy=aesthetic_policy,
        target_display_width=DEFAULT_TARGET_DISPLAY_WIDTH,
        layout_policy="tolerant",
        tolerance=0.12,
        apply_atom_repairs=apply_atom_repairs,
        ranker=rank_compatible_layouts,
        compatibility_writer=write_compatibility_outputs,
        preflight_selector=select_compatible_layout,
    )
    artifacts.update(scaffold_result.artifacts)
    scaffold_state = scaffold_result.value
    step5 = scaffold_state["step5"]
    preflight = scaffold_state["preflight"]
    compatibility = scaffold_state["compatibility"]

    selection = _selection_manifest(
        request=request,
        output_dir=output_dir,
        step1=step1,
        step2=step2,
        step3=step3,
        step4=step4,
        step45=step45,
        step5=step5,
        atoms=atoms,
        preflight=preflight,
        compatibility=compatibility,
        artifacts=artifacts,
        layout_selection_mode=layout_selection_mode,
        layout_document_choice=layout_document_choice,
        layout_candidate_limit=layout_candidate_limit,
        chart_subtype_choice=chart_subtype_choice,
        aesthetic_policy=aesthetic_policy,
        apply_atom_repairs=apply_atom_repairs,
    )

    render_result = run_render_stage(
        output_dir=output_dir,
        decoration_model=decoration_model,
        image_model=image_model,
        map_provider=map_provider,
        aesthetic_policy=aesthetic_policy,
        aesthetic_batch_context=aesthetic_batch_context,
        renderer=render_phase4_from_files,
        png_renderer=render_png,
    )
    phase4 = render_result.value

    review_result = run_review_stage(
        output_dir=output_dir,
        review_mode=review_mode,
        semantic_model=semantic_model,
        visual_model=visual_model,
        revision_model=revision_model,
        max_review_rounds=max_review_rounds,
        reviewer=run_background_media_review,
    )
    phase5 = review_result.value
    status = (
        str(phase5.get("status"))
        if phase5
        else str((phase4 or {}).get("status") or "selection_incomplete")
    )

    publish_result = run_publish_stage(
        request,
        output_dir=output_dir,
        status=status,
        publisher=publish_final_result,
    )
    published_result = publish_result.value
    preserve_source_image_slot = (
        render_result.details.get("preserve_source_image_slot")
        if phase4
        else None
    )

    result = {
        "pipeline": "clearvis_modular_pipeline",
        "version": MODULAR_PIPELINE_VERSION,
        "generated_at": _now_utc(),
        "status": status,
        "request": request,
        "configuration": {
            "phase4_profile": (
                render_result.details.get("design_plate_profile")
                if phase4
                else None
            ),
            "layout_selection_mode": layout_selection_mode,
            "layout_document_choice": layout_document_choice,
            "layout_candidate_limit": layout_candidate_limit,
            "decoration_model": decoration_model,
            "image_model": image_model,
            "map_provider": map_provider,
            "review_mode": review_mode,
            "semantic_model": semantic_model,
            "visual_model": visual_model,
            "revision_model": revision_model,
            "max_review_rounds": max_review_rounds,
            "tonal_mode": (
                (aesthetic_batch_context or {}).get("tonal_mode")
                or "auto"
            ),
            "aesthetic_batch_context_sha256": (
                sha256_json(aesthetic_batch_context)
                if aesthetic_batch_context
                else None
            ),
            "chart_subtype_choice": chart_subtype_choice,
            "preserve_source_image_slot": preserve_source_image_slot,
        },
        "selection": selection,
        "phase4": phase4,
        "phase5": phase5,
        "artifacts": {
            "step_execution_manifest": portable_path(
                output_dir / STEP_MANIFEST_NAME
            ),
            "selection_manifest": portable_path(
                output_dir / "pipeline_run.json"
            ),
            "phase4": (
                portable_path(output_dir / "phase4") if phase4 else None
            ),
            "phase5": (
                portable_path(output_dir / "phase5") if phase5 else None
            ),
            "result": (
                portable_path(output_dir / "result")
                if published_result
                else None
            ),
        },
        "published_result": published_result,
    }
    write_json(output_dir / "final_pipeline_run.json", result)
    finalize_step_manifest(output_dir, final_status=status)
    return result
