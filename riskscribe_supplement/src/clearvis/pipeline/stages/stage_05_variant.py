"""Stage 05: rank variants inside the selected framework."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def run_variant_stage(
    step3_payload: dict[str, Any],
    *,
    output_dir: Path,
    builder: Callable[..., dict[str, Any]],
) -> StageResult:
    def operation() -> StageResult:
        payload = builder(step3_payload=step3_payload)
        path = output_dir / "step4_variant_match.json"
        write_json(path, payload)
        selected = payload.get("selected_variant") or {}
        return StageResult(
            result_status=str(payload.get("status") or "unknown"),
            artifacts={"step4_variant_match": portable_path(path)},
            value=payload,
            details={
                "selected_variant": selected.get("variant_id"),
                "distance": selected.get("distance"),
            },
        )

    return execute_stage(
        output_dir,
        step_id="05",
        paper_reference="Phase 3 Step 4",
        name="Variant matching",
        description=(
            "Rank Level 2 variants within the selected framework using the "
            "documented composition-profile distance."
        ),
        inputs=["step3_framework_match.json"],
        operation=operation,
    )
