"""Stage 02: retrieve data and classify its chart-compatible shape."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...paths import portable_path
from ..contracts import StageResult
from ..io import write_json
from ..step_manifest import execute_stage


def run_retrieval_stage(
    request: str,
    step1_payload: dict[str, Any],
    *,
    output_dir: Path,
    builder: Callable[..., dict[str, Any]],
    retrieve_data: bool,
    retrieval_limit: int,
    retrieval_override: dict[str, Any] | None,
    chart_subtype_choice: str | None,
) -> StageResult:
    def operation() -> StageResult:
        prepared = builder(
            raw_request=request,
            step1_payload=step1_payload,
            retrieve_data=retrieve_data,
            retrieval_limit=retrieval_limit,
            retrieval_override=retrieval_override,
            chart_subtype_choice=chart_subtype_choice,
        )
        payload = prepared["retrieval_payload"]
        path = output_dir / "phase2_intake_retrieval.json"
        write_json(path, payload)
        selection = payload.get("chart_selection") or {}
        selected = selection.get("selected_subtype") or next(
            iter(selection.get("recommended_subtypes") or []),
            {},
        )
        elected = selection.get("elected_category") or {}
        return StageResult(
            result_status=str(payload.get("status") or "retrieval_complete"),
            artifacts={"phase2_intake_retrieval": portable_path(path)},
            value=prepared,
            details={
                "retrieval_requested": retrieve_data,
                "selected_chart_subtype": selected.get("subtype"),
                "elected_category": (
                    elected.get("label") or elected.get("category_id")
                ),
            },
        )

    return execute_stage(
        output_dir,
        step_id="02",
        paper_reference="Phase 2 intake and data-shape routing",
        name="Retrieval and chart eligibility",
        description=(
            "Reduce the requirement to retrieval actions, query the routed "
            "data source, compute the 10-field shape signature, and retain "
            "only eligible chart subtypes."
        ),
        inputs=["job_input.requirement", "step1_entities.json"],
        operation=operation,
    )
