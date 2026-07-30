"""Stage 10: publish the selected stable result contract."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..step_manifest import execute_stage


def run_publish_stage(
    request: str,
    *,
    output_dir: Path,
    status: str,
    publisher: Callable[..., dict[str, Any]],
) -> StageResult:
    def operation() -> StageResult:
        if not (output_dir / "phase4" / "infographic.svg").exists():
            return StageResult(
                result_status="render_missing",
                execution_status="skipped",
                details={"reason": "No render is available to publish"},
            )
        payload = publisher(
            output_dir,
            request=request,
            status=status,
        )
        result_dir = output_dir / "result"
        return StageResult(
            result_status=status,
            artifacts={
                "result_directory": portable_path(result_dir),
                "result_manifest": portable_path(
                    result_dir / "result_manifest.json"
                ),
                "infographic_svg": portable_path(
                    result_dir / "infographic.svg"
                ),
                "infographic_png": portable_path(
                    result_dir / "infographic.png"
                ),
            },
            value=payload,
        )

    return execute_stage(
        output_dir,
        step_id="10",
        paper_reference="Publication contract",
        name="Final result publication",
        description=(
            "Select the approved or latest valid artifact and copy it into "
            "the stable result contract with cryptographic hashes."
        ),
        inputs=["phase4/", "phase5/ when enabled"],
        operation=operation,
    )
