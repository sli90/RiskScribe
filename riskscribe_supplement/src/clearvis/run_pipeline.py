"""Single-request ClearVis runner from user requirement through Phase 4."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import OUTPUTS_DIR, portable_path
from .phase3_content_atoms import build_content_atoms
from .phase3_narrative_llm import DEFAULT_NARRATIVE_MODEL
from .phase3_step1_entities import build_phase3_step1
from .phase3_step2_story_spec import build_phase3_step2
from .phase3_step3_framework_match import build_phase3_step3
from .phase3_step4_variant_match import build_phase3_step4
from .phase3_step45_visual_role_tagger import build_phase3_step45
from .phase4_decoration_llm import DEFAULT_DECORATION_MODEL
from .phase4_image_generation import DEFAULT_IMAGE_MODEL
from .phase4_google_maps import DEFAULT_MAP_PROVIDER
from .phase4_aesthetic_suitability import DEFAULT_TARGET_DISPLAY_WIDTH
from .phase4_layout_compatibility import (
    rank_compatible_layouts,
    write_compatibility_outputs,
)
from .phase4_layout_preflight import select_compatible_layout
from .phase4_renderer import render_phase4_from_files


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _default_output_dir() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return OUTPUTS_DIR / f"pipeline_{stamp}"


def run_pipeline(
    request: str,
    *,
    output_dir: Path,
    use_llm_step1: bool = False,
    step1_model: str | None = None,
    require_gazetteer: bool = True,
    use_llm_narrative: bool = True,
    narrative_model: str = DEFAULT_NARRATIVE_MODEL,
    allow_narrative_fallback: bool = True,
    retrieve_data: bool = True,
    retrieval_limit: int = 50,
    retrieval_override: dict[str, Any] | None = None,
    chart_subtype_choice: str | None = None,
    render: bool = True,
    decoration_model: str = DEFAULT_DECORATION_MODEL,
    image_model: str = DEFAULT_IMAGE_MODEL,
    map_provider: str = DEFAULT_MAP_PROVIDER,
    layout_policy: str = "tolerant",
    tolerance: float = 0.12,
    creative_layout: bool = False,
    integrated_editorial_scene: bool = False,
    layout_selection_mode: str = "phase3_variant",
    layout_document_choice: str | None = None,
    layout_candidate_limit: int = 3,
    aesthetic_policy: str = "report",
    target_display_width: int = DEFAULT_TARGET_DISPLAY_WIDTH,
    apply_atom_repairs: bool = True,
) -> dict[str, Any]:
    """Run one request and persist every contract, including degraded output."""

    if layout_selection_mode not in {
        "phase3_variant",
        "content_compatible",
        "atom_compatible",
    }:
        raise ValueError(
            "layout_selection_mode must be 'phase3_variant', "
            "'content_compatible', or 'atom_compatible'."
        )
    if layout_document_choice and layout_selection_mode not in {
        "content_compatible",
        "atom_compatible",
    }:
        raise ValueError(
            "layout_document_choice requires content_compatible or "
            "atom_compatible layout selection."
        )
    if layout_candidate_limit < 1:
        raise ValueError("layout_candidate_limit must be positive.")

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, str] = {}

    step1 = build_phase3_step1(
        request,
        use_llm=use_llm_step1,
        model=step1_model,
        require_gazetteer=require_gazetteer,
    )
    step1_path = output_dir / "step1_entities.json"
    _write_json(step1_path, step1)
    artifacts["step1"] = portable_path(step1_path)

    step2 = build_phase3_step2(
        step1_payload=step1,
        use_llm_narrative=use_llm_narrative,
        narrative_model=narrative_model,
        allow_narrative_fallback=allow_narrative_fallback,
        retrieve_data=retrieve_data,
        retrieval_limit=retrieval_limit,
        retrieval_override=retrieval_override,
        chart_subtype_choice=chart_subtype_choice,
    )
    step2_path = output_dir / "step2_story_spec.json"
    _write_json(step2_path, step2)
    artifacts["step2"] = portable_path(step2_path)
    phase2_payload = (step2.get("retrieval") or {}).get("payload")
    if isinstance(phase2_payload, dict):
        phase2_path = output_dir / "phase2_intake_retrieval.json"
        _write_json(phase2_path, phase2_payload)
        artifacts["phase2_intake_retrieval"] = portable_path(phase2_path)

    atoms = None
    if layout_selection_mode == "atom_compatible":
        atoms = build_content_atoms(step2)
        atoms_path = output_dir / "step2_content_atoms.json"
        _write_json(atoms_path, atoms)
        artifacts["content_atoms"] = portable_path(atoms_path)

    step3 = build_phase3_step3(step2_payload=step2)
    step3_path = output_dir / "step3_framework_match.json"
    _write_json(step3_path, step3)
    artifacts["step3"] = portable_path(step3_path)

    step4 = build_phase3_step4(step3_payload=step3)
    step4_path = output_dir / "step4_variant_match.json"
    _write_json(step4_path, step4)
    artifacts["step4"] = portable_path(step4_path)

    step45 = build_phase3_step45(step4_payload=step4, step2_payload=step2)
    step45_path = output_dir / "step45_visual_roles.json"
    _write_json(step45_path, step45)
    artifacts["step45"] = portable_path(step45_path)

    preflight = None
    compatibility = None
    step5 = None
    if (
        layout_selection_mode in {"content_compatible", "atom_compatible"}
        and step2.get("status") == "story_spec_ready"
        and step4.get("status") == "variant_matched"
    ):
        matched_document_id = (
            (step45.get("selected_layout_candidate") or {}).get("document_id")
        )
        compatibility = rank_compatible_layouts(
            step2_payload=step2,
            step4_payload=step4,
            matched_document_id=matched_document_id,
            matched_step45_payload=step45,
            atoms_payload=atoms,
            apply_atom_repairs=apply_atom_repairs,
            top_k=max(3, layout_candidate_limit),
            preflight_limit=max(40, layout_candidate_limit * 4),
            required_document_id=layout_document_choice,
            aesthetic_policy=aesthetic_policy,
            target_display_width=target_display_width,
            layout_policy=layout_policy,
            tolerance=tolerance,
        )
        compatibility_outputs = write_compatibility_outputs(
            compatibility,
            output_dir / "layout_compatibility",
        )
        artifacts["layout_compatibility"] = compatibility_outputs["report"]
        selected_payloads = compatibility.get("selected_payloads") or []
        selected = None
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
                    f"Chosen layout {layout_document_choice!r} was not among "
                    f"the {len(selected_payloads)} preflight-passing options."
                )
            if not selected.get("final_acceptance_eligible"):
                raise ValueError(
                    f"Chosen layout {layout_document_choice!r} did not pass "
                    "the technical and aesthetic acceptance gates."
                )
            choice_path = output_dir / "layout_option_choice.json"
            _write_json(
                choice_path,
                {
                    "status": "selected",
                    "selection_role": "evaluation_or_user_option_choice",
                    "document_id": selected["document_id"],
                    "rank": selected["rank"],
                    "compatibility_score": selected["compatibility_score"],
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
            selected_step45_path = output_dir / "step45_content_compatible.json"
            _write_json(selected_step45_path, selected["step45_payload"])
            artifacts["step45_selected"] = portable_path(selected_step45_path)
        preflight = compatibility
    elif step45.get("status") == "visual_roles_assigned":
        preflight = select_compatible_layout(
            step2_payload=step2,
            step4_payload=step4,
            step45_payload=step45,
            layout_policy=layout_policy,
            tolerance=tolerance,
            aesthetic_policy=aesthetic_policy,
            target_display_width=target_display_width,
        )
        preflight_path = output_dir / "phase4_layout_preflight.json"
        _write_json(preflight_path, preflight)
        artifacts["layout_preflight"] = portable_path(preflight_path)
        step5 = preflight.get("selected_step5_payload")

    phase4_manifest = None
    if step5:
        step5_path = output_dir / "step5_scaffold_binding.json"
        _write_json(step5_path, step5)
        artifacts["step5"] = portable_path(step5_path)
        if render:
            phase4_dir = output_dir / "phase4"
            phase4_manifest = render_phase4_from_files(
                step5_path=step5_path,
                step2_path=step2_path,
                output_dir=phase4_dir,
                layout_policy=layout_policy,
                tolerance=tolerance,
                decoration_model=decoration_model,
                image_model=image_model,
                map_provider=map_provider,
                creative_layout=(
                    creative_layout or integrated_editorial_scene
                ),
                controlled_layout=integrated_editorial_scene,
                vector_scene=integrated_editorial_scene,
                layered_vector_scene=integrated_editorial_scene,
                integrated_editorial_scene=integrated_editorial_scene,
                aesthetic_policy=aesthetic_policy,
                target_display_width=target_display_width,
            )
            svg_path = phase4_dir / "infographic.svg"
            png_path = phase4_dir / "infographic.png"
            try:
                import cairosvg

                cairosvg.svg2png(url=str(svg_path), write_to=str(png_path))
                phase4_manifest["outputs"]["png"] = portable_path(png_path)
                _write_json(phase4_dir / "render_manifest.json", phase4_manifest)
            except ImportError:
                phase4_manifest.setdefault("warnings", []).append(
                    "CairoSVG is not installed; SVG was generated but PNG conversion was skipped."
                )
            artifacts["phase4"] = portable_path(phase4_dir)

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
        "phase4": phase4_manifest.get("status") if phase4_manifest else "not_run",
    }
    final_status = (
        "rendered"
        if phase4_manifest and phase4_manifest.get("status") == "rendered"
        else "phase3_ready"
        if step5 and step5.get("status") == "scaffold_bound"
        else "degraded"
    )
    run_manifest = {
        "pipeline": "clearvis_end_to_end_single_request",
        "version": "0.5.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": final_status,
        "request": request,
        "statuses": statuses,
        "fact_packet_sha256": (step2.get("fact_packet") or {}).get("packet_sha256"),
        "narrative": {
            "authority": (step2.get("narrative_contract") or {}).get("authority"),
            "model": (step2.get("narrative_contract") or {}).get("model"),
            "validation": (
                (step2.get("narrative_contract") or {}).get("validation") or {}
            ).get("status"),
            "multi_agent_checker_used": False,
        },
        "phase4_mode": (
            "integrated_editorial_scene"
            if integrated_editorial_scene
            else "standard"
        ),
        "layout_selection_mode": layout_selection_mode,
        "layout_document_choice": layout_document_choice,
        "layout_candidate_limit": layout_candidate_limit,
        "chart_subtype_choice": chart_subtype_choice,
        "aesthetic_policy": aesthetic_policy,
        "target_display_width": target_display_width,
        "atom_repairs_applied": (
            bool(((step5 or {}).get("bounded_repair") or {}).get("enabled"))
            if layout_selection_mode == "atom_compatible"
            else None
        ),
        "atom_repair": (
            {
                "policy_enabled": apply_atom_repairs,
                "status": ((step5 or {}).get("bounded_repair") or {}).get(
                    "status"
                ),
                "operation_count": int(
                    ((step5 or {}).get("bounded_repair") or {}).get(
                        "operation_count"
                    )
                    or 0
                ),
                "immutable_content_changed": (
                    ((step5 or {}).get("bounded_repair") or {}).get(
                        "immutable_content_changed"
                    )
                ),
            }
            if layout_selection_mode == "atom_compatible"
            else None
        ),
        "artifacts": artifacts,
    }
    _write_json(output_dir / "pipeline_run.json", run_manifest)
    return run_manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run one ClearVis request through retrieval, Phase 3, and Phase 4."
    )
    parser.add_argument("request")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--use-llm-step1", action="store_true")
    parser.add_argument("--step1-model", default=None)
    parser.add_argument("--no-gazetteer", action="store_true")
    parser.add_argument("--no-llm-narrative", action="store_true")
    parser.add_argument("--narrative-model", default=DEFAULT_NARRATIVE_MODEL)
    parser.add_argument("--strict-narrative", action="store_true")
    parser.add_argument("--no-retrieve-data", action="store_true")
    parser.add_argument("--retrieval-limit", type=int, default=50)
    parser.add_argument(
        "--chart-subtype",
        default=None,
        help="Choose one subtype from the selector's eligible recommendations.",
    )
    parser.add_argument("--no-render", action="store_true")
    parser.add_argument("--decoration-model", default=DEFAULT_DECORATION_MODEL)
    parser.add_argument("--image-model", default=DEFAULT_IMAGE_MODEL)
    parser.add_argument(
        "--map-provider",
        choices=[DEFAULT_MAP_PROVIDER, "coordinate_inset"],
        default=DEFAULT_MAP_PROVIDER,
    )
    parser.add_argument(
        "--layout-policy",
        choices=["strict", "tolerant", "adaptive"],
        default="tolerant",
    )
    parser.add_argument("--tolerance", type=float, default=0.12)
    parser.add_argument(
        "--layout-selection-mode",
        choices=["phase3_variant", "content_compatible", "atom_compatible"],
        default="phase3_variant",
        help=(
            "Keep Phase 3 framework/variant candidates (Track A behavior), or "
            "rank global training-split layouts from fixed blocks or immutable "
            "V3C content atoms."
        ),
    )
    parser.add_argument(
        "--layout-document",
        default=None,
        help=(
            "Choose a specific preflight-passing LayoutBank document from "
            "content-compatible or atom-compatible candidates."
        ),
    )
    parser.add_argument(
        "--layout-candidate-limit",
        type=int,
        default=3,
        help="Number of preflight-passing layout options to retain.",
    )
    parser.add_argument(
        "--no-atom-repair",
        action="store_true",
        help="Run the atom-compatible ablation without bounded region repair.",
    )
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
    parser.add_argument("--creative-layout", action="store_true")
    parser.add_argument(
        "--integrated-editorial-scene",
        action="store_true",
        help=(
            "Render a selective-surface editorial SVG scene with protected "
            "foreground accents; implies creative structural-reference layout."
        ),
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    manifest = run_pipeline(
        args.request,
        output_dir=args.output_dir or _default_output_dir(),
        use_llm_step1=args.use_llm_step1,
        step1_model=args.step1_model,
        require_gazetteer=not args.no_gazetteer,
        use_llm_narrative=not args.no_llm_narrative,
        narrative_model=args.narrative_model,
        allow_narrative_fallback=not args.strict_narrative,
        retrieve_data=not args.no_retrieve_data,
        retrieval_limit=max(1, args.retrieval_limit),
        chart_subtype_choice=args.chart_subtype,
        render=not args.no_render,
        decoration_model=args.decoration_model,
        image_model=args.image_model,
        map_provider=args.map_provider,
        layout_policy=args.layout_policy,
        tolerance=args.tolerance,
        creative_layout=args.creative_layout,
        integrated_editorial_scene=args.integrated_editorial_scene,
        layout_selection_mode=args.layout_selection_mode,
        layout_document_choice=args.layout_document,
        layout_candidate_limit=max(1, args.layout_candidate_limit),
        aesthetic_policy=args.aesthetic_policy,
        target_display_width=args.target_display_width,
        apply_atom_repairs=not args.no_atom_repair,
    )
    print(json.dumps(manifest, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
