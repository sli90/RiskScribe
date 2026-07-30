"""Stage 01: validate requirement entities."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def run_entities_stage(
    request: str,
    *,
    output_dir: Path,
    builder: Callable[..., dict[str, Any]],
    use_llm: bool,
    model: str | None,
    require_gazetteer: bool,
) -> StageResult:
    def operation() -> StageResult:
        payload = builder(
            request,
            use_llm=use_llm,
            model=model,
            require_gazetteer=require_gazetteer,
        )
        path = output_dir / "step1_entities.json"
        write_json(path, payload)
        return StageResult(
            result_status=str(payload.get("status") or "unknown"),
            artifacts={"step1_entities": portable_path(path)},
            value=payload,
        )

    return execute_stage(
        output_dir,
        step_id="01",
        paper_reference="Phase 3 Step 1",
        name="Requirement entity validation",
        description=(
            "Validate the topic, location, request type, and available "
            "gazetteer identity extracted from the user requirement."
        ),
        inputs=["job_input.requirement"],
        operation=operation,
    )
