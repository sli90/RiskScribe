"""Stage 03: lock facts and build the verified story specification."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def run_story_stage(
    step1_payload: dict[str, Any],
    prepared_retrieval: dict[str, Any],
    *,
    output_dir: Path,
    builder: Callable[..., dict[str, Any]],
    atom_builder: Callable[[dict[str, Any]], dict[str, Any]],
    use_llm_narrative: bool,
    narrative_model: str,
    allow_narrative_fallback: bool,
    layout_selection_mode: str,
) -> StageResult:
    def operation() -> StageResult:
        payload = builder(
            step1_payload=step1_payload,
            use_llm_narrative=use_llm_narrative,
            narrative_model=narrative_model,
            allow_narrative_fallback=allow_narrative_fallback,
            prepared_retrieval=prepared_retrieval,
        )
        story_path = output_dir / "step2_story_spec.json"
        write_json(story_path, payload)
        artifacts = {"step2_story_spec": portable_path(story_path)}
        atoms = None
        if layout_selection_mode == "atom_compatible":
            atoms = atom_builder(payload)
            atoms_path = output_dir / "step2_content_atoms.json"
            write_json(atoms_path, atoms)
            artifacts["step2_content_atoms"] = portable_path(atoms_path)
        return StageResult(
            result_status=str(payload.get("status") or "unknown"),
            artifacts=artifacts,
            value={"step2": payload, "atoms": atoms},
            details={
                "fact_packet_sha256": (
                    payload.get("fact_packet") or {}
                ).get("packet_sha256"),
                "narrative_authority": (
                    payload.get("narrative_contract") or {}
                ).get("authority"),
            },
        )

    return execute_stage(
        output_dir,
        step_id="03",
        paper_reference="Phase 3 Step 2",
        name="Fact lock and story specification",
        description=(
            "Build the immutable FactPacket, validate LLM narrative wording "
            "against cited facts, audit completeness, and compile the target "
            "layout profile."
        ),
        inputs=["step1_entities.json", "phase2_intake_retrieval.json"],
        operation=operation,
    )
