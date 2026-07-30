"""Stage 09: deterministic and independent multi-agent review."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..step_manifest import execute_stage


def run_review_stage(
    *,
    output_dir: Path,
    review_mode: str,
    semantic_model: str,
    visual_model: str,
    revision_model: str,
    max_review_rounds: int,
    reviewer: Callable[..., dict[str, Any]],
) -> StageResult:
    phase4_dir = output_dir / "phase4"

    def operation() -> StageResult:
        if review_mode == "none":
            return StageResult(
                result_status="disabled",
                execution_status="skipped",
                details={"review_mode": review_mode},
            )
        if not (phase4_dir / "infographic.svg").exists():
            return StageResult(
                result_status="render_missing",
                execution_status="skipped",
                details={"reason": "Phase 4 artifact is absent"},
            )
        phase5_dir = output_dir / "phase5"
        payload = reviewer(
            phase3_case_dir=output_dir,
            initial_render_dir=phase4_dir,
            output_dir=phase5_dir,
            mode=review_mode,
            semantic_model=semantic_model,
            visual_model=visual_model,
            revision_model=revision_model,
            max_attempts=1,
            max_rounds=max_review_rounds,
            max_design_plate_attempts=1,
            include_minor_repairs=False,
            promote_text_aesthetic_repairs=True,
            reuse_reviews=True,
        )
        return StageResult(
            result_status=str(payload.get("status") or "unknown"),
            artifacts={"phase5_directory": portable_path(phase5_dir)},
            value=payload,
            details={
                "review_mode": review_mode,
                "max_review_rounds": max_review_rounds,
                "semantic_model": semantic_model,
                "visual_model": visual_model,
                "revision_model": revision_model,
                "text_aesthetic_repairs": True,
            },
        )

    return execute_stage(
        output_dir,
        step_id="09",
        paper_reference="Phase 5",
        name="Multi-agent review and bounded revision",
        description=(
            "Run deterministic gates, Gemini semantic review, Claude visual "
            "review, and at most two authorized OpenAI mutable repair rounds."
        ),
        inputs=[
            "phase4/infographic.svg",
            "phase4/infographic.png",
            "phase4/immutable_registry.json",
            "step2_story_spec.json",
        ],
        operation=operation,
    )
