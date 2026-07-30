"""Run all 30 diverse chart cases with dark/mixed styling and Phase 5 review."""

from __future__ import annotations

import argparse
import colorsys
import html
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from clearvis.chart30_diverse_cases import (
    DEFAULT_LAYOUT_PLAN_PATH,
    DEFAULT_SOURCE_BANK_PATH,
    DEFAULT_USECASES_PATH,
    load_layout_plan,
    load_source_bank,
    load_usecases,
)
from clearvis.chart30_diverse_runner import (
    _layout_by_case,
    _run_case,
    _selection_evidence,
)
from clearvis.chart30_runner import _copy_if_changed, _read_json, _write_json
from clearvis.paths import OUTPUTS_DIR
from clearvis.phase3_fact_packet import sha256_json


DEFAULT_OUTPUT_DIR = OUTPUTS_DIR / "chart30_dark_mixed_agentic_v1"
EXPERIMENT_ID = "clearvis_chart30_dark_mixed_agentic_v1"
EXPERIMENT_VERSION = "1.0.0"


def _tonal_mode(index: int) -> str:
    return "dark" if index % 2 == 1 else "mixed"


def _aesthetic_context(
    case: dict[str, Any],
    *,
    index: int,
) -> dict[str, Any]:
    mode = _tonal_mode(index)
    return {
        "experiment_id": EXPERIMENT_ID,
        "case_id": str(case["case_id"]),
        "tonal_mode": mode,
        "tonal_variant_slot": ((index - 1) // 2) + 1,
        "evaluation_constraint": (
            "Run the complete ClearVis pipeline with a coherent dark-ground "
            "editorial treatment. Preserve all immutable facts and allow only "
            "bounded presentation revisions during Phase 5."
        ),
        "diversity_objective": (
            "Choose a topic- and data-shape-specific multi-family palette. "
            "Do not default to blue-teal when the request semantics support a "
            "different family."
        ),
        "diversity_policy": {
            "minimum_primary_hue_distance_degrees": 0,
            "avoid_complete_style_signature_repetition": True,
        },
        "prior_accepted_styles": [],
    }


def _selected_directory(case_dir: Path) -> Path | None:
    selected = case_dir / "phase5" / "selected"
    if selected.exists():
        return selected
    phase4 = case_dir / "phase4"
    return phase4 if phase4.exists() else None


def _relative_hue(color: str | None) -> float | None:
    value = str(color or "")
    if len(value) != 7 or not value.startswith("#"):
        return None
    try:
        red, green, blue = (
            int(value[index:index + 2], 16) / 255
            for index in (1, 3, 5)
        )
    except ValueError:
        return None
    hue, saturation, _brightness = colorsys.rgb_to_hsv(red, green, blue)
    return round(hue * 360, 2) if saturation >= 0.12 else None


def _review_evidence(case_dir: Path) -> dict[str, Any]:
    manifest_path = case_dir / "phase5" / "review_manifest.json"
    if not manifest_path.exists():
        return {
            "status": "missing",
            "rounds_executed": 0,
            "selected_round": None,
            "calls": {},
            "text_aesthetic_findings": 0,
            "repair_operations": [],
        }
    manifest = _read_json(manifest_path)
    cost = manifest.get("cost_control") or {}
    calls = cost.get("actual_calls") or {}
    selection = manifest.get("selection") or {}
    rounds = manifest.get("rounds") or []
    text_findings = []
    for item in rounds:
        visual = ((item.get("visual_review") or {}).get("review") or {})
        for finding in visual.get("findings") or []:
            if finding.get("category") == "text_aesthetics":
                text_findings.append(finding)
    final_bundle = manifest.get("final_decision") or {}
    final_decision = final_bundle.get("decision") or {}
    repair_prompt = final_bundle.get("repair_prompt") or {}
    return {
        "status": manifest.get("status"),
        "rounds_executed": len(rounds),
        "selected_round": selection.get("round"),
        "calls": calls,
        "text_aesthetic_findings": len(text_findings),
        "text_aesthetic_finding_ids": [
            item.get("finding_id") for item in text_findings
        ],
        "repair_operations": final_decision.get("repair_operations") or [],
        "failed_metric_ids": final_decision.get("failed_metric_ids") or [],
        "repair_feedback": repair_prompt.get("feedback"),
        "mutable_revision_required": final_decision.get(
            "mutable_revision_required"
        ),
    }


def _case_evaluation(
    result: dict[str, Any],
    *,
    case_dir: Path,
    expected_mode: str,
) -> dict[str, Any]:
    selected = _selected_directory(case_dir)
    if selected is None:
        return {
            "status": "fail",
            "reason": "selected_render_missing",
            "expected_tonal_mode": expected_mode,
        }
    decoration_path = selected / "llm_decoration_plan.json"
    registry_path = selected / "immutable_registry.json"
    render_manifest_path = selected / "render_manifest.json"
    if not all(
        path.exists()
        for path in (decoration_path, registry_path, render_manifest_path)
    ):
        return {
            "status": "fail",
            "reason": "selected_contracts_incomplete",
            "expected_tonal_mode": expected_mode,
        }

    decoration = _read_json(decoration_path)
    palette = (decoration.get("plan") or {}).get("palette") or {}
    validation = decoration.get("validation") or {}
    tonal = validation.get("tonal_palette") or {}
    context = decoration.get("aesthetic_batch_context") or {}
    render_manifest = _read_json(render_manifest_path)
    quality = render_manifest.get("quality_checks") or {}
    phase4_registry_path = case_dir / "phase4" / "immutable_registry.json"
    phase4_registry = (
        _read_json(phase4_registry_path)
        if phase4_registry_path.exists()
        else None
    )
    selected_registry = _read_json(registry_path)
    immutable_equal = bool(
        phase4_registry is not None
        and sha256_json(phase4_registry) == sha256_json(selected_registry)
    )
    review = _review_evidence(case_dir)
    review_approved = review.get("status") in {
        "approved",
        "revised_approved",
    }
    requested_mode_preserved = (
        context.get("tonal_mode") == expected_mode
        and tonal.get("requested_mode") == expected_mode
    )
    quality_pass = all(
        quality.get(name) is True
        for name in (
            "atom_integrity_preserved",
            "no_text_truncation",
            "text_within_surface_safe_area",
            "layout_overlap_free",
            "chart_internal_fit_passed",
            "visual_encodings_explained",
        )
    )
    passed = bool(
        result.get("status") == "completed"
        and tonal.get("passed") is True
        and requested_mode_preserved
        and immutable_equal
        and quality_pass
        and review_approved
        and review.get("rounds_executed", 0) >= 1
        and int((review.get("calls") or {}).get("gemini") or 0) >= 1
        and int((review.get("calls") or {}).get("claude") or 0) >= 1
    )
    return {
        "status": "pass" if passed else "fail",
        "expected_tonal_mode": expected_mode,
        "requested_mode_preserved": requested_mode_preserved,
        "tonal_audit": tonal,
        "palette": palette,
        "primary_hue_degrees": _relative_hue(palette.get("primary")),
        "immutable_registry_equal_phase4_to_selected": immutable_equal,
        "quality_pass": quality_pass,
        "quality_checks": {
            name: quality.get(name)
            for name in (
                "atom_integrity_preserved",
                "no_text_truncation",
                "text_within_surface_safe_area",
                "layout_overlap_free",
                "chart_internal_fit_passed",
                "visual_encodings_explained",
                "aesthetic_suitability_passed",
            )
        },
        "review": review,
        "review_approved": review_approved,
        "selected_artifact_source": selected.name,
    }


def _swatches(palette: dict[str, Any]) -> str:
    items = []
    for role in (
        "paper",
        "surface",
        "plot",
        "ink",
        "primary",
        "secondary",
        "highlight",
    ):
        color = str(palette.get(role) or "")
        if not color:
            continue
        items.append(
            '<span class="swatch">'
            f'<i style="background:{html.escape(color)}"></i>'
            f"{html.escape(role)} {html.escape(color)}</span>"
        )
    return "".join(items)


def _gallery(results: list[dict[str, Any]]) -> str:
    cards = []
    for result in results:
        case_id = html.escape(str(result["case_id"]))
        evaluation = result.get("tonal_agentic_evaluation") or {}
        review = evaluation.get("review") or {}
        mode = html.escape(
            str(evaluation.get("expected_tonal_mode") or "")
        )
        requirement = html.escape(str(result.get("requirement") or ""))
        chart = html.escape(str(result.get("target_subtype") or ""))
        layout = html.escape(
            str(
                ((result.get("layout_assignment") or {}).get("document_id"))
                or result.get("assigned_layout")
                or ""
            )
        )
        if result.get("status") == "completed":
            images = f"""
              <figure>
                <figcaption>Initial Phase 4</figcaption>
                <a href="cases/{case_id}/initial.png"><img
                  src="cases/{case_id}/initial.png" alt="{case_id} initial"></a>
              </figure>
              <figure>
                <figcaption>Agent-selected final</figcaption>
                <a href="cases/{case_id}/final.png"><img
                  src="cases/{case_id}/final.png" alt="{case_id} final"></a>
              </figure>
            """
        else:
            images = '<div class="failed">Generation failed; see result JSON.</div>'
        calls = review.get("calls") or {}
        cards.append(
            f"""
            <article>
              <header>
                <div class="tags"><span>{case_id}</span><span>{chart}</span>
                <span>{mode}</span><span>{html.escape(str(evaluation.get('status') or 'fail'))}</span></div>
                <h2>{requirement}</h2>
                <p>Layout: {layout}</p>
              </header>
              <div class="images">{images}</div>
              <div class="details">
                <p>Review: {html.escape(str(review.get('status') or 'missing'))};
                selected round {html.escape(str(review.get('selected_round')))};
                Gemini {int(calls.get('gemini') or 0)}, Claude {int(calls.get('claude') or 0)},
                OpenAI repair rounds {int(calls.get('openai_revision_rounds') or 0)}.</p>
                {
                    (
                        '<p><strong>Review hold:</strong> '
                        + html.escape(str(review.get('repair_feedback')))
                        + '</p>'
                    )
                    if review.get('repair_feedback')
                    and evaluation.get('status') != 'pass'
                    else ''
                }
                <div class="palette">{_swatches(evaluation.get('palette') or {})}</div>
                <nav><a href="cases/{case_id}/phase5/REVIEW_SUMMARY.md">Review report</a>
                <a href="cases/{case_id}/case_result.json">Result JSON</a></nav>
              </div>
            </article>
            """
        )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>ClearVis 30-Case Dark/Mixed Agentic Evaluation</title>
  <style>
    :root {{ color-scheme: dark; font-family: "Segoe UI", Arial, sans-serif; }}
    body {{ margin: 0; background: #11171b; color: #edf2f1; }}
    body>header {{ padding: 28px 4vw 20px; border-bottom: 1px solid #34444a; }}
    h1 {{ margin: 0 0 8px; font-size: 28px; }}
    body>header p, article header p, .details p {{ color: #afc1c2; }}
    main {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(620px,1fr));
      gap: 22px; padding: 24px 3vw 48px; }}
    article {{ border: 1px solid #3d5057; background: #182126; }}
    article header {{ padding: 14px 16px 10px; }}
    article h2 {{ margin: 9px 0 4px; min-height: 46px; font-size: 17px; }}
    .tags {{ display: flex; flex-wrap: wrap; gap: 7px; }}
    .tags span {{ padding: 3px 7px; background: #25414a; color: #d9eeec; font-size: 11px; }}
    .images {{ display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 1px; background: #405158; }}
    figure {{ margin: 0; min-width: 0; background: #202b30; }}
    figcaption {{ padding: 7px 10px; color: #c4d4d3; font-size: 12px; }}
    img {{ display: block; width: 100%; height: 400px; object-fit: contain; background: #101619; }}
    .details {{ padding: 10px 15px 15px; }}
    .palette {{ display: flex; flex-wrap: wrap; gap: 7px 11px; }}
    .swatch {{ color: #afc1c2; font-size: 10px; }}
    .swatch i {{ display: inline-block; width: 12px; height: 12px; margin-right: 4px;
      border: 1px solid #71858b; vertical-align: -2px; }}
    nav {{ display: flex; gap: 15px; margin-top: 11px; }}
    a {{ color: #78d4c9; }}
    .failed {{ min-height: 260px; display: grid; place-items: center; color: #ffada5; }}
    @media (max-width: 720px) {{
      main {{ grid-template-columns: 1fr; padding-inline: 12px; }}
      .images {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>30 dark/mixed chart cases with agentic review</h1>
    <p>Complete pipeline, unique eligible chart subtypes and layouts, immutable data,
    Gemini semantic review, Claude visual review, and at most two bounded repair rounds.</p>
  </header>
  <main>{''.join(cards)}</main>
</body>
</html>
"""


def _results_markdown(results: list[dict[str, Any]]) -> str:
    lines = [
        "# Dark/Mixed Agentic Results",
        "",
        (
            "| Case | Chart | Mode | Pipeline | Tonal | Review | Selected "
            "round | Repairs | Immutable |"
        ),
        "| --- | --- | --- | --- | --- | --- | ---: | ---: | --- |",
    ]
    for result in results:
        evaluation = result.get("tonal_agentic_evaluation") or {}
        review = evaluation.get("review") or {}
        calls = review.get("calls") or {}
        lines.append(
            "| {case} | {chart} | {mode} | {pipeline} | {tonal} | "
            "{review} | {round} | {repairs} | {immutable} |".format(
                case=result["case_id"],
                chart=result.get("target_subtype") or "",
                mode=evaluation.get("expected_tonal_mode") or "",
                pipeline=result.get("status") or "",
                tonal=(
                    (evaluation.get("tonal_audit") or {}).get("status")
                    or "fail"
                ),
                review=review.get("status") or "missing",
                round=review.get("selected_round"),
                repairs=int(calls.get("openai_revision_rounds") or 0),
                immutable=(
                    "pass"
                    if evaluation.get(
                        "immutable_registry_equal_phase4_to_selected"
                    )
                    else "fail"
                ),
            )
        )
    held = [
        result
        for result in results
        if (result.get("tonal_agentic_evaluation") or {}).get("status")
        != "pass"
    ]
    if held:
        lines.extend(
            [
                "",
                "## Review Holds",
                "",
                (
                    "These drafts were generated and retained, but were not "
                    "approved for final handoff."
                ),
                "",
            ]
        )
        for result in held:
            evaluation = result.get("tonal_agentic_evaluation") or {}
            review = evaluation.get("review") or {}
            feedback = str(
                review.get("repair_feedback")
                or "See the per-case Phase 5 review report."
            ).replace("\n", " ")
            lines.append(
                f"- **{result['case_id']} ({review.get('status')})**: "
                f"{feedback}"
            )
    return "\n".join(lines) + "\n"


def _assignments_markdown(
    cases: list[dict[str, Any]],
    layouts: dict[str, dict[str, Any]],
) -> str:
    lines = [
        "# Tonal Assignments",
        "",
        (
            "Assignments alternate by frozen usecase order. They are evaluation "
            "constraints, not factual encodings and not hand-authored palettes."
        ),
        "",
        "| Case | Chart | Topic | Mode | Layout |",
        "| --- | --- | --- | --- | --- |",
    ]
    for index, case in enumerate(cases, start=1):
        assignment = layouts[str(case["case_id"])]
        lines.append(
            "| {case} | {chart} | {topic} | {mode} | {layout} |".format(
                case=case["case_id"],
                chart=case["target_subtype"],
                topic=case["topic"],
                mode=_tonal_mode(index),
                layout=assignment["document_id"],
            )
        )
    return "\n".join(lines) + "\n"


def _readme(summary: dict[str, Any]) -> str:
    counts = summary["counts"]
    calls = summary["api_calls"]
    return f"""# ClearVis 30-Case Dark/Mixed Agentic Evaluation

This package reruns all 30 frozen diverse-chart usecases through the complete
ClearVis pipeline. Odd-numbered cases use `dark`; even-numbered cases use
`mixed`. Exact palettes remain LLM-generated from each request and data shape.

## Configuration

- Complete Phase 1-5 pipeline
- 30 unique eligible chart subtypes
- 30 assigned compatible LayoutBank documents
- 15 dark and 15 mixed mutable styles
- Gemini semantic reviewer
- Claude visual and text-aesthetic reviewer
- OpenAI bounded repair model
- `max_review_rounds=2`

## Results

- Attempted: {counts['attempted']}
- Pipeline completed: {counts['pipeline_completed']}
- Tonal-mode audit passed: {counts['tonal_audit_passed']}
- Immutable registry preserved: {counts['immutable_preserved']}
- Core deterministic render gates passed: {counts['quality_checks_passed']}
- Agent review approved: {counts['review_approved']}
- Agent review withheld: {counts['review_withheld']}
- Upstream semantic regeneration required: {counts['upstream_required']}
- Revision limit reached: {counts['revision_incomplete']}
- Cases with an OpenAI repair round: {counts['cases_revised']}
- Overall evaluation passed: {counts['evaluation_passed']}
- Gemini calls: {calls['gemini']}
- Claude calls: {calls['claude']}
- OpenAI repair rounds: {calls['openai_revision_rounds']}

Open `GALLERY.html` for initial-versus-agent-selected comparisons. See
`RESULTS.md` for the compact table and `TONAL_ASSIGNMENTS.md` for the controlled
mode/layout assignment.

## Reproduce

```powershell
.\\.venv\\Scripts\\python.exe scripts\\evaluation\\run_chart30_tonal_agentic.py --workers 2 --resume
```
"""


def run_batch(
    *,
    usecases_path: Path,
    source_bank_path: Path,
    layout_plan_path: Path,
    output_dir: Path,
    workers: int,
    resume: bool,
    case_ids: set[str] | None = None,
) -> dict[str, Any]:
    usecases = load_usecases(usecases_path)
    bank = load_source_bank(source_bank_path)
    plan = load_layout_plan(layout_plan_path)
    layouts = _layout_by_case(plan)
    all_cases = list(usecases["cases"])
    order = {
        str(case["case_id"]): index
        for index, case in enumerate(all_cases, start=1)
    }
    cases = [
        case
        for case in all_cases
        if not case_ids or str(case["case_id"]) in case_ids
    ]
    if not cases:
        raise ValueError("No chart cases matched the requested case IDs.")
    missing = [
        str(case["case_id"])
        for case in cases
        if str(case["case_id"]) not in layouts
    ]
    if missing:
        raise ValueError(f"Missing layout assignments: {missing}")

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs = output_dir / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    _copy_if_changed(usecases_path, inputs / "usecases.json")
    _copy_if_changed(source_bank_path, inputs / "source_data_bank.json")
    _copy_if_changed(layout_plan_path, inputs / "layout_plan.json")
    (output_dir / "TONAL_ASSIGNMENTS.md").write_text(
        _assignments_markdown(all_cases, layouts),
        encoding="utf-8",
    )

    results = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {}
        for case in cases:
            case_id = str(case["case_id"])
            index = order[case_id]
            context = _aesthetic_context(case, index=index)
            future = executor.submit(
                _run_case,
                case,
                bank,
                layouts[case_id],
                output_dir,
                review_mode="review-and-revise",
                max_review_rounds=2,
                resume=resume,
                aesthetic_batch_context=context,
            )
            futures[future] = case_id
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            print(
                f"[{len(results)}/{len(cases)}] {result['case_id']} "
                f"{result['status']} {result.get('target_subtype')}",
                flush=True,
            )

    results.sort(key=lambda item: order[str(item["case_id"])])
    for result in results:
        case_id = str(result["case_id"])
        case_dir = output_dir / "cases" / case_id
        evidence = _selection_evidence(case_dir)
        if evidence:
            result["selection_evidence"] = evidence
        evaluation = _case_evaluation(
            result,
            case_dir=case_dir,
            expected_mode=_tonal_mode(order[case_id]),
        )
        result["tonal_agentic_evaluation"] = evaluation
        _write_json(case_dir / "case_result.json", result)

    pipeline_completed = [
        result for result in results if result.get("status") == "completed"
    ]
    passed = [
        result
        for result in results
        if (result.get("tonal_agentic_evaluation") or {}).get("status")
        == "pass"
    ]
    api_calls = {
        provider: sum(
            int(
                (
                    (
                        (result.get("tonal_agentic_evaluation") or {}).get(
                            "review"
                        )
                        or {}
                    ).get("calls")
                    or {}
                ).get(provider)
                or 0
            )
            for result in results
        )
        for provider in ("gemini", "claude", "openai_revision_rounds")
    }
    review_approved = sum(
        (
            (
                (result.get("tonal_agentic_evaluation") or {}).get("review")
                or {}
            ).get("status")
            in {"approved", "revised_approved"}
        )
        for result in results
    )
    primary_hues = [
        (result.get("tonal_agentic_evaluation") or {}).get(
            "primary_hue_degrees"
        )
        for result in results
    ]
    primary_hues = [value for value in primary_hues if value is not None]
    summary = {
        "experiment_id": EXPERIMENT_ID,
        "experiment_version": EXPERIMENT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "status": (
            "complete"
            if len(passed) == len(results)
            else "complete_with_failures"
        ),
        "configuration": {
            "workers": workers,
            "resume": resume,
            "review_mode": "review-and-revise",
            "max_review_rounds": 2,
            "tonal_assignment": "odd_dark_even_mixed",
            "pipeline_scope": "complete_phase1_through_phase5",
            "text_aesthetic_review": True,
        },
        "counts": {
            "attempted": len(results),
            "pipeline_completed": len(pipeline_completed),
            "tonal_audit_passed": sum(
                (
                    (
                        result.get("tonal_agentic_evaluation") or {}
                    ).get("tonal_audit")
                    or {}
                ).get("passed")
                is True
                for result in results
            ),
            "immutable_preserved": sum(
                (
                    result.get("tonal_agentic_evaluation") or {}
                ).get("immutable_registry_equal_phase4_to_selected")
                is True
                for result in results
            ),
            "quality_checks_passed": sum(
                (
                    result.get("tonal_agentic_evaluation") or {}
                ).get("quality_pass")
                is True
                for result in results
            ),
            "evaluation_passed": len(passed),
            "review_approved": review_approved,
            "review_withheld": len(results) - review_approved,
            "upstream_required": sum(
                (
                    (
                        result.get("tonal_agentic_evaluation") or {}
                    ).get("review")
                    or {}
                ).get("status")
                in {"upstream_required", "revised_upstream_required"}
                for result in results
            ),
            "revision_incomplete": sum(
                (
                    (
                        result.get("tonal_agentic_evaluation") or {}
                    ).get("review")
                    or {}
                ).get("status")
                == "revision_incomplete"
                for result in results
            ),
            "cases_revised": sum(
                int(
                    (
                        (
                            (
                                result.get("tonal_agentic_evaluation") or {}
                            ).get("review")
                            or {}
                        ).get("calls")
                        or {}
                    ).get("openai_revision_rounds")
                    or 0
                )
                > 0
                for result in results
            ),
            "dark": sum(
                (
                    result.get("tonal_agentic_evaluation") or {}
                ).get("expected_tonal_mode")
                == "dark"
                for result in results
            ),
            "mixed": sum(
                (
                    result.get("tonal_agentic_evaluation") or {}
                ).get("expected_tonal_mode")
                == "mixed"
                for result in results
            ),
            "failed": len(results) - len(passed),
            "unique_primary_hues_rounded_15_degrees": len(
                {round(value / 15) * 15 for value in primary_hues}
            ),
        },
        "api_calls": api_calls,
        "input_hashes": {
            "usecases_sha256": sha256_json(usecases),
            "source_bank_sha256": bank.get("snapshot_sha256"),
            "layout_plan_sha256": sha256_json(plan),
        },
        "results": results,
    }
    _write_json(output_dir / "summary.json", summary)
    (output_dir / "GALLERY.html").write_text(
        _gallery(results),
        encoding="utf-8",
    )
    (output_dir / "RESULTS.md").write_text(
        _results_markdown(results),
        encoding="utf-8",
    )
    (output_dir / "README.md").write_text(
        _readme(summary),
        encoding="utf-8",
    )
    failures = [
        result
        for result in results
        if (result.get("tonal_agentic_evaluation") or {}).get("status")
        != "pass"
    ]
    _write_json(
        output_dir / "failures.json",
        {"count": len(failures), "results": failures},
    )
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run all 30 diverse chart cases through the complete pipeline "
            "with alternating dark/mixed styling and two-round agent review."
        )
    )
    parser.add_argument("--usecases", type=Path, default=DEFAULT_USECASES_PATH)
    parser.add_argument(
        "--source-bank",
        type=Path,
        default=DEFAULT_SOURCE_BANK_PATH,
    )
    parser.add_argument(
        "--layout-plan",
        type=Path,
        default=DEFAULT_LAYOUT_PLAN_PATH,
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--cases",
        nargs="*",
        default=None,
        help="Optional smoke-test case IDs such as req_001 req_028.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    summary = run_batch(
        usecases_path=args.usecases.resolve(),
        source_bank_path=args.source_bank.resolve(),
        layout_plan_path=args.layout_plan.resolve(),
        output_dir=args.output_dir.resolve(),
        workers=max(1, args.workers),
        resume=args.resume,
        case_ids=set(args.cases or []) or None,
    )
    print(json.dumps(summary["counts"], indent=2))


if __name__ == "__main__":
    main()
