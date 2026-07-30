"""Stage 04: rank LayoutBank frameworks."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def run_framework_stage(
    step2_payload: dict[str, Any],
    *,
    output_dir: Path,
    builder: Callable[..., dict[str, Any]],
) -> StageResult:
    def operation() -> StageResult:
        payload = builder(step2_payload=step2_payload)
        path = output_dir / "step3_framework_match.json"
        write_json(path, payload)
        selected = payload.get("selected_framework") or {}
        return StageResult(
            result_status=str(payload.get("status") or "unknown"),
            artifacts={"step3_framework_match": portable_path(path)},
            value=payload,
            details={
                "selected_framework": selected.get("framework_id"),
                "distance": selected.get("distance"),
            },
        )

    return execute_stage(
        output_dir,
        step_id="04",
        paper_reference="Phase 3 Step 3",
        name="Framework matching",
        description=(
            "Rank Level 1 LayoutBank frameworks using the documented "
            "equal-weight mixed-feature distance."
        ),
        inputs=["step2_story_spec.json"],
        operation=operation,
    )
