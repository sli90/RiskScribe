"""Stage 06: assign required visual roles to existing layout regions."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def run_visual_roles_stage(
    step4_payload: dict[str, Any],
    step2_payload: dict[str, Any],
    *,
    output_dir: Path,
    builder: Callable[..., dict[str, Any]],
) -> StageResult:
    def operation() -> StageResult:
        payload = builder(
            step4_payload=step4_payload,
            step2_payload=step2_payload,
        )
        path = output_dir / "step45_visual_roles.json"
        write_json(path, payload)
        required = payload.get("required_visual_roles") or []
        return StageResult(
            result_status=str(payload.get("status") or "unknown"),
            artifacts={"step45_visual_roles": portable_path(path)},
            value=payload,
            details={
                "required_roles": [
                    item.get("role")
                    for item in required
                    if isinstance(item, dict) and item.get("role")
                ]
            },
        )

    return execute_stage(
        output_dir,
        step_id="06",
        paper_reference="Phase 3 Step 4.5",
        name="Visual-role assignment",
        description=(
            "Assign chart, map, KPI, text, and source roles to compatible "
            "regions already present in the selected layout."
        ),
        inputs=["step2_story_spec.json", "step4_variant_match.json"],
        operation=operation,
    )
