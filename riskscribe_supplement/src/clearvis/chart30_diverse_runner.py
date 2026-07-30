"""Run 30 diverse eligible charts on 30 compatible LayoutBank documents."""

from __future__ import annotations

import argparse
import html
import json
import shutil
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .chart30_diverse_cases import (
    DEFAULT_LAYOUT_PLAN_PATH,
    DEFAULT_SOURCE_BANK_PATH,
    DEFAULT_USECASES_PATH,
    build_retrieval_override,
    load_layout_plan,
    load_source_bank,
    load_usecases,
)
from .chart30_runner import (
    _copy_if_changed,
    _elected_category,
    _layout_identity,
    _read_json,
    _review_summary,
    _selected_artifact,
    _selected_subtype,
    _write_json,
)
from .final_runner import run_final_pipeline
from .paths import OUTPUTS_DIR, portable_path
from .phase3_fact_packet import sha256_json


DEFAULT_OUTPUT_DIR = OUTPUTS_DIR / "chart30_diverse_two_round_package"
DIVERSE_RUNNER_VERSION = "1.0.0"


def _selection_rank_label(evidence: dict[str, Any], *, empty: str) -> str:
    if evidence.get("option_basis") == "assembly_recommendation":
        return "assembly"
    rank = evidence.get("selected_rank")
    return str(rank) if rank not in (None, "") else empty


def _selection_top_label(evidence: dict[str, Any], *, empty: str) -> str:
    top = str(evidence.get("independent_top_1") or "")
    if not top:
        return empty
    if evidence.get("option_basis") == "assembly_recommendation":
        return f"{top} (component chart)"
    return top


def _layout_by_case(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(item["case_id"]): item
        for item in plan.get("assignments") or []
    }


def _case_is_complete(
    case_dir: Path,
    *,
    case: dict[str, Any],
    layout: dict[str, Any],
    immutable_input_sha256: str,
    review_mode: str,
    max_review_rounds: int,
    aesthetic_batch_context_sha256: str | None = None,
) -> bool:
    result_path = case_dir / "case_result.json"
    if not result_path.exists() or not (case_dir / "final.png").exists():
        return False
    try:
        result = _read_json(result_path)
    except (OSError, json.JSONDecodeError):
        return False
    return (
        result.get("status") == "completed"
        and result.get("implementation_version") == DIVERSE_RUNNER_VERSION
        and result.get("target_subtype") == case.get("target_subtype")
        and result.get("selected_subtype") == case.get("target_subtype")
        and (result.get("layout") or {}).get("document_id")
        == layout.get("document_id")
        and result.get("usecase_sha256") == sha256_json(case)
        and result.get("layout_assignment_sha256") == sha256_json(layout)
        and result.get("immutable_input_sha256") == immutable_input_sha256
        and (result.get("execution") or {}).get("review_mode") == review_mode
        and (result.get("execution") or {}).get("max_review_rounds")
        == max_review_rounds
        and (result.get("execution") or {}).get(
            "aesthetic_batch_context_sha256"
        )
        == aesthetic_batch_context_sha256
    )


def _run_case(
    case: dict[str, Any],
    bank: dict[str, Any],
    layout: dict[str, Any],
    output_dir: Path,
    *,
    review_mode: str,
    max_review_rounds: int,
    resume: bool,
    aesthetic_batch_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    case_id = str(case["case_id"])
    case_dir = output_dir / "cases" / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    retrieval_override = build_retrieval_override(case, bank)
    immutable_input_sha256 = sha256_json(retrieval_override)
    aesthetic_batch_context_sha256 = (
        sha256_json(aesthetic_batch_context)
        if aesthetic_batch_context
        else None
    )
    if resume and _case_is_complete(
        case_dir,
        case=case,
        layout=layout,
        immutable_input_sha256=immutable_input_sha256,
        review_mode=review_mode,
        max_review_rounds=max_review_rounds,
        aesthetic_batch_context_sha256=aesthetic_batch_context_sha256,
    ):
        return _read_json(case_dir / "case_result.json")

    _write_json(case_dir / "usecase.json", case)
    _write_json(case_dir / "retrieval_override.json", retrieval_override)
    _write_json(case_dir / "layout_assignment.json", layout)
    started = datetime.now(timezone.utc)
    try:
        manifest = run_final_pipeline(
            str(case["requirement"]),
            output_dir=case_dir,
            use_llm_step1=False,
            require_gazetteer=False,
            use_llm_narrative=True,
            allow_narrative_fallback=True,
            retrieve_data=False,
            retrieval_override=retrieval_override,
            chart_subtype_choice=str(case["target_subtype"]),
            layout_selection_mode="atom_compatible",
            layout_document_choice=str(layout["document_id"]),
            layout_candidate_limit=12,
            aesthetic_policy="report",
            review_mode=review_mode,
            max_review_rounds=max_review_rounds,
            aesthetic_batch_context=aesthetic_batch_context,
        )
        selected_subtype = _selected_subtype(case_dir)
        elected_category = _elected_category(case_dir)
        selected_layout = _layout_identity(case_dir)
        if selected_subtype != case["target_subtype"]:
            raise RuntimeError(
                f"Selected subtype {selected_subtype!r} does not match "
                f"target {case['target_subtype']!r}."
            )
        if elected_category != case["expected_category"]:
            raise RuntimeError(
                f"Elected category {elected_category!r} does not match "
                f"expected {case['expected_category']!r}."
            )
        if selected_layout.get("document_id") != layout["document_id"]:
            raise RuntimeError(
                f"Selected layout {selected_layout.get('document_id')!r} "
                f"does not match assigned layout {layout['document_id']!r}."
            )

        source_artifact = _selected_artifact(case_dir)
        if not source_artifact.exists():
            raise FileNotFoundError(
                f"No selected infographic PNG was produced for {case_id}."
            )
        shutil.copy2(source_artifact, case_dir / "final.png")
        phase4_png = case_dir / "phase4" / "infographic.png"
        if phase4_png.exists():
            shutil.copy2(phase4_png, case_dir / "initial.png")
        review = _review_summary(case_dir)
        result = {
            "case_id": case_id,
            "cohort": case["cohort"],
            "implementation_version": DIVERSE_RUNNER_VERSION,
            "status": "completed",
            "requirement": case["requirement"],
            "topic": case["topic"],
            "locations": case["locations"],
            "data_profile": case["data_profile"],
            "source_target_ids": case["source_target_ids"],
            "target_subtype": case["target_subtype"],
            "selected_subtype": selected_subtype,
            "chart_option_role": (
                "evaluation_selected_from_deterministically_eligible_subtypes"
            ),
            "expected_category": case["expected_category"],
            "elected_category": elected_category,
            "layout": selected_layout,
            "layout_assignment": {
                "document_id": layout["document_id"],
                "compatibility_rank": layout["compatibility_rank"],
                "compatibility_score": layout["compatibility_score"],
                "framework_variant": layout["framework_variant"],
                "canvas": layout["canvas"],
                "chart_slot": layout["chart_slot"],
                "final_acceptance_eligible": layout[
                    "final_acceptance_eligible"
                ],
            },
            "pipeline_status": manifest.get("status"),
            "review": review,
            "duration_seconds": round(
                (datetime.now(timezone.utc) - started).total_seconds(),
                2,
            ),
            "usecase_sha256": sha256_json(case),
            "layout_assignment_sha256": sha256_json(layout),
            "immutable_input_sha256": immutable_input_sha256,
            "execution": {
                "review_mode": review_mode,
                "max_review_rounds": max_review_rounds,
                "layout_selection_mode": "atom_compatible",
                "layout_candidate_limit": 12,
                "aesthetic_batch_context_sha256": (
                    aesthetic_batch_context_sha256
                ),
                "tonal_mode": (
                    (aesthetic_batch_context or {}).get("tonal_mode")
                    or "auto"
                ),
            },
            "artifacts": {
                "final_png": portable_path(case_dir / "final.png"),
                "initial_png": portable_path(case_dir / "initial.png"),
                "review_manifest": portable_path(
                    case_dir / "phase5" / "review_manifest.json"
                ),
                "step2": portable_path(case_dir / "step2_story_spec.json"),
                "step5": portable_path(case_dir / "step5_scaffold_binding.json"),
                "layout_choice": portable_path(
                    case_dir / "layout_option_choice.json"
                ),
            },
        }
    except Exception as exc:
        result = {
            "case_id": case_id,
            "cohort": case["cohort"],
            "status": "failed",
            "requirement": case["requirement"],
            "topic": case["topic"],
            "locations": case["locations"],
            "data_profile": case["data_profile"],
            "target_subtype": case["target_subtype"],
            "assigned_layout": layout["document_id"],
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
            "duration_seconds": round(
                (datetime.now(timezone.utc) - started).total_seconds(),
                2,
            ),
        }
    _write_json(case_dir / "case_result.json", result)
    return result


def _selection_evidence(case_dir: Path) -> dict[str, Any]:
    step2_path = case_dir / "step2_story_spec.json"
    if not step2_path.exists():
        return {}
    try:
        step2 = _read_json(step2_path)
    except (OSError, json.JSONDecodeError):
        return {}
    selection = (
        ((step2.get("retrieval") or {}).get("payload") or {}).get(
            "chart_selection"
        )
        or {}
    )
    recommended = selection.get("recommended_subtypes") or []
    selected = selection.get("selected_subtype") or {}
    eligible_subtypes = [
        str(item.get("subtype"))
        for item in recommended
        if item.get("subtype")
    ]
    selected_subtype = str(selected.get("subtype") or "")
    assembly = selection.get("assembly_recommendation") or {}
    assembly_subtype = str(assembly.get("subtype") or "")
    selected_from_assembly = bool(
        selected_subtype
        and selected_subtype == assembly_subtype
    )
    if selected_from_assembly and selected_subtype not in eligible_subtypes:
        eligible_subtypes.append(selected_subtype)
    return {
        "eligible": (
            selected_subtype in eligible_subtypes
            or selected_from_assembly
        ),
        "eligible_subtypes": eligible_subtypes,
        "eligible_option_count": len(eligible_subtypes),
        "independent_top_1": (
            str(recommended[0].get("subtype"))
            if recommended and recommended[0].get("subtype")
            else None
        ),
        "selected_rank": selected.get("rank"),
        "selection_source": selected.get("selection_source"),
        "option_basis": (
            "assembly_recommendation"
            if selected_from_assembly
            else "ranked_eligible_subtype"
        ),
        "elected_category": (
            selected.get("category_id")
            if selected_from_assembly
            else (selection.get("elected_category") or {}).get("category_id")
        ),
    }


def _gallery_html(results: list[dict[str, Any]]) -> str:
    cards = []
    for result in results:
        case_id = html.escape(str(result["case_id"]))
        requirement = html.escape(str(result.get("requirement") or ""))
        subtype = html.escape(str(result.get("target_subtype") or ""))
        topic = html.escape(str(result.get("topic") or ""))
        locations = html.escape(", ".join(result.get("locations") or []))
        layout = html.escape(
            str(
                ((result.get("layout_assignment") or {}).get("document_id"))
                or result.get("assigned_layout")
                or ""
            )
        )
        status = html.escape(str(result.get("status") or ""))
        if result.get("status") == "completed":
            review = result.get("review") or {}
            evidence = result.get("selection_evidence") or {}
            review_text = html.escape(
                f"{review.get('status')} | selected round "
                f"{review.get('selected_round')} | "
                f"{review.get('rounds_executed')} rounds"
            )
            selection_text = html.escape(
                "Eligible option: {eligible} | selected rank: {rank} | "
                "independent top-1: {top}".format(
                    eligible="yes" if evidence.get("eligible") else "no",
                    rank=_selection_rank_label(evidence, empty="n/a"),
                    top=_selection_top_label(evidence, empty="n/a"),
                )
            )
            image = (
                f'<a href="cases/{case_id}/final.png">'
                f'<img src="cases/{case_id}/final.png" '
                f'alt="{case_id} {subtype}"></a>'
            )
            links = (
                f'<a href="cases/{case_id}/initial.png">Initial</a>'
                f'<a href="cases/{case_id}/phase5/REVIEW_SUMMARY.md">Review</a>'
                f'<a href="cases/{case_id}/case_result.json">Result JSON</a>'
            )
        else:
            review_text = html.escape(str(result.get("error") or "Failed"))
            selection_text = "Eligibility evidence unavailable"
            image = '<div class="failed">No final artifact</div>'
            links = (
                f'<a href="cases/{case_id}/case_result.json">Failure JSON</a>'
            )
        cards.append(
            f"""
            <article>
              <div class="meta"><span>{case_id}</span><span>{subtype}</span><span>{status}</span></div>
              <h2>{requirement}</h2>
              <p class="context">{topic} | {locations}</p>
              {image}
              <p>{review_text}</p>
              <p>{selection_text}</p>
              <p class="layout">Layout: {layout}</p>
              <nav>{links}</nav>
            </article>
            """
        )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>ClearVis Diverse Chart and Layout Evaluation</title>
  <style>
    :root {{ color-scheme: light; font-family: Arial, sans-serif; }}
    body {{ margin: 0; background: #edf0f1; color: #17212b; }}
    header {{ padding: 24px 4vw 18px; background: #fff; border-bottom: 1px solid #cbd3d7; }}
    h1 {{ margin: 0 0 8px; font-size: 27px; }}
    header p {{ margin: 0; color: #53616b; }}
    main {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(390px,1fr)); gap: 18px; padding: 22px 4vw 40px; }}
    article {{ background: #fff; border: 1px solid #cbd3d7; border-radius: 6px; overflow: hidden; }}
    article h2 {{ min-height: 44px; margin: 14px 16px 7px; font-size: 16px; line-height: 1.35; }}
    .meta {{ display: flex; justify-content: space-between; gap: 8px; padding: 9px 12px; background: #19485b; color: #fff; font-size: 12px; }}
    .context {{ margin: 0 16px 11px; color: #53616b; font-size: 12px; }}
    img {{ display: block; width: 100%; height: 430px; object-fit: contain; background: #f6f7f3; border-block: 1px solid #d9dfe2; }}
    article p {{ margin: 10px 14px; color: #53616b; font-size: 13px; }}
    .layout {{ overflow-wrap: anywhere; }}
    nav {{ display: flex; gap: 12px; padding: 0 14px 14px; }}
    a {{ color: #185f78; font-size: 13px; }}
    .failed {{ height: 200px; display: grid; place-items: center; color: #9b2d2d; }}
  </style>
</head>
<body>
  <header>
    <h1>30 diverse chart and layout cases</h1>
    <p>Distinct topics, counties, eligible chart subtypes, and compatible LayoutBank documents.</p>
  </header>
  <main>{''.join(cards)}</main>
</body>
</html>
"""


def _results_markdown(results: list[dict[str, Any]]) -> str:
    lines = [
        "# Diverse 30-Case Results",
        "",
        (
            "| Case | Topic | Counties | Chart | Eligible | Chart rank | "
            "Independent top-1 | Layout | Review |"
        ),
        "| --- | --- | --- | --- | --- | ---: | --- | --- | --- |",
    ]
    for result in results:
        assignment = result.get("layout_assignment") or {}
        review = result.get("review") or {}
        evidence = result.get("selection_evidence") or {}
        lines.append(
            "| {case} | {topic} | {locations} | {chart} | {eligible} | "
            "{chart_rank} | {top} | {layout} | {review} |".format(
                case=result["case_id"],
                topic=result.get("topic") or "",
                locations=", ".join(result.get("locations") or []),
                chart=result.get("target_subtype") or "",
                eligible="yes" if evidence.get("eligible") else "no",
                chart_rank=_selection_rank_label(evidence, empty=""),
                top=_selection_top_label(evidence, empty=""),
                layout=(
                    assignment.get("document_id")
                    or result.get("assigned_layout")
                    or ""
                ),
                review=review.get("status") or result.get("status"),
            )
        )
    return "\n".join(lines) + "\n"


def _requirements_markdown(results: list[dict[str, Any]]) -> str:
    lines = [
        "# Requirements and Results",
        "",
        (
            "The target chart in each case is one option from the deterministic "
            "eligible subtype list. It is selected here to guarantee 30-chart "
            "coverage; it is not presented as an independently selected top-1. "
            "Multi-panel uses the explicit Phase 2 assembly recommendation."
        ),
        "",
    ]
    for index, result in enumerate(results, start=1):
        assignment = result.get("layout_assignment") or {}
        evidence = result.get("selection_evidence") or {}
        lines.extend(
            [
                f"## {index}. {result['case_id']} - {result.get('target_subtype')}",
                "",
                str(result.get("requirement") or ""),
                "",
                (
                    f"Topic: `{result.get('topic')}`. Counties: "
                    f"`{', '.join(result.get('locations') or [])}`. "
                    f"Layout: `{assignment.get('document_id') or result.get('assigned_layout')}`. "
                    f"Result: `{result.get('status')}`."
                ),
                (
                    "Chart eligibility: `{eligible}`. Eligibility basis: `{basis}`. "
                    "Controlled selected rank: `{rank}`. Independent top-1: "
                    "`{top}`. Eligible options: `{options}`."
                ).format(
                    eligible="yes" if evidence.get("eligible") else "no",
                    basis=evidence.get("option_basis") or "unavailable",
                    rank=_selection_rank_label(evidence, empty="n/a"),
                    top=_selection_top_label(evidence, empty="n/a"),
                    options=", ".join(
                        evidence.get("eligible_subtypes") or []
                    )
                    or "unavailable",
                ),
                "",
            ]
        )
    return "\n".join(lines)


def _readme(summary: dict[str, Any]) -> str:
    counts = summary["counts"]
    coverage = summary["coverage"]
    return f"""# ClearVis Diverse 30-Case Evaluation

This package corrects the earlier controlled chart run that reused the same
Mobile/Baldwin topic structure and the same layout.

## Coverage

- Cases: {counts['attempted']}
- Completed: {counts['completed']}
- Failed: {counts['failed']}
- Unique selected chart subtypes: {counts['unique_selected_subtypes']}
- Unique selected layouts: {counts['unique_selected_layouts']}
- Topic families: {coverage['topic_count']}
- Alabama counties: {coverage['location_count']}
- Framework/variant combinations: {coverage['framework_variant_count']}
- Maximum review rounds: {summary['configuration']['max_review_rounds']}

Open `GALLERY.html` for the visual results. `REQUIREMENTS.md` shows every
question with its chart eligibility evidence and layout. `RESULTS.md` is the
compact table, and `METHOD.md` explains the controlled evaluation design.

## What "selected chart" means

For this controlled evaluation, each target subtype first had to appear in the
deterministic eligible subtype list for the retrieved data shape. One eligible
option was then selected to guarantee 30 non-repeated chart renderers. It is not
claimed to be the selector's independent top-1 recommendation. `Multi-panel`
uses the parallel Phase 2 assembly recommendation for several retrieved targets
and therefore has no numeric subtype rank.

## Layout policy

Every assigned scaffold is a training-split LayoutBank document that passed the
existing atom-compatible technical and aesthetic preflight. The no-repeat layout
rule is an evaluation control. Production may reuse a layout when it is the
strongest compatible result.

## Immutable data

`inputs/source_data_bank.json` is a frozen read-only export from the active
ClearVis data services. Every case records its county filters, deterministic
aggregations, source targets, record hashes, and final immutable-input hash.
The narrative, decoration, and review stages cannot modify those records,
labels, or statistical values.
"""


def run_batch(
    *,
    usecases_path: Path,
    source_bank_path: Path,
    layout_plan_path: Path,
    output_dir: Path,
    review_mode: str,
    max_review_rounds: int,
    workers: int,
    resume: bool,
    case_ids: set[str] | None = None,
) -> dict[str, Any]:
    usecases = load_usecases(usecases_path)
    bank = load_source_bank(source_bank_path)
    plan = load_layout_plan(layout_plan_path)
    layouts = _layout_by_case(plan)
    cases = [
        case
        for case in usecases["cases"]
        if not case_ids or case["case_id"] in case_ids
    ]
    if not cases:
        raise ValueError("No diverse chart cases matched the selection.")
    missing_layouts = [
        case["case_id"] for case in cases if case["case_id"] not in layouts
    ]
    if missing_layouts:
        raise ValueError(f"Missing layout assignments: {missing_layouts}")

    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs_dir = output_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    _copy_if_changed(usecases_path, inputs_dir / "usecases.json")
    _copy_if_changed(source_bank_path, inputs_dir / "source_data_bank.json")
    _copy_if_changed(layout_plan_path, inputs_dir / "layout_plan.json")

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {
            executor.submit(
                _run_case,
                case,
                bank,
                layouts[case["case_id"]],
                output_dir,
                review_mode=review_mode,
                max_review_rounds=max_review_rounds,
                resume=resume,
            ): case["case_id"]
            for case in cases
        }
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            print(
                f"[{len(results)}/{len(cases)}] {result['case_id']} "
                f"{result['status']} {result.get('target_subtype')}",
                flush=True,
            )
    order = {case["case_id"]: index for index, case in enumerate(cases)}
    results.sort(key=lambda item: order[item["case_id"]])
    for result in results:
        case_result_path = (
            output_dir
            / "cases"
            / str(result["case_id"])
            / "case_result.json"
        )
        evidence = _selection_evidence(case_result_path.parent)
        if evidence:
            result["selection_evidence"] = evidence
            _write_json(case_result_path, result)
    completed = [item for item in results if item["status"] == "completed"]
    summary = {
        "evaluation_id": usecases["evaluation_id"],
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "status": (
            "complete" if len(completed) == len(results)
            else "complete_with_failures"
        ),
        "configuration": {
            "implementation_version": DIVERSE_RUNNER_VERSION,
            "review_mode": review_mode,
            "max_review_rounds": max_review_rounds,
            "workers": workers,
            "resume": resume,
            "chart_policy": (
                "evaluation_selected_from_deterministically_eligible_subtypes"
            ),
            "layout_policy": (
                "unique_assignment_from_atom_compatible_preflight_passes"
            ),
        },
        "counts": {
            "attempted": len(results),
            "completed": len(completed),
            "failed": len(results) - len(completed),
            "final_png": sum(
                (output_dir / "cases" / item["case_id"] / "final.png").exists()
                for item in completed
            ),
            "unique_target_subtypes": len(
                {item.get("target_subtype") for item in results}
            ),
            "unique_selected_subtypes": len(
                {item.get("selected_subtype") for item in completed}
            ),
            "unique_selected_layouts": len(
                {
                    (item.get("layout") or {}).get("document_id")
                    for item in completed
                }
            ),
        },
        "coverage": plan["coverage"],
        "input_hashes": {
            "usecases_sha256": sha256_json(usecases),
            "source_bank_sha256": bank.get("snapshot_sha256"),
            "layout_plan_sha256": sha256_json(plan),
        },
        "results": results,
    }
    _write_json(output_dir / "summary.json", summary)
    (output_dir / "GALLERY.html").write_text(
        _gallery_html(results),
        encoding="utf-8",
    )
    (output_dir / "RESULTS.md").write_text(
        _results_markdown(results),
        encoding="utf-8",
    )
    (output_dir / "REQUIREMENTS.md").write_text(
        _requirements_markdown(results),
        encoding="utf-8",
    )
    (output_dir / "README.md").write_text(
        _readme(summary),
        encoding="utf-8",
    )
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run 30 diverse eligible charts on 30 unique compatible "
            "LayoutBank documents with at most two review rounds."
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
    parser.add_argument(
        "--review-mode",
        choices=("checks-only", "review-only", "review-and-revise"),
        default="review-and-revise",
    )
    parser.add_argument(
        "--max-review-rounds",
        type=int,
        choices=(1, 2),
        default=2,
    )
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--cases",
        nargs="*",
        default=None,
        help="Optional case IDs such as req_001 req_027.",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    summary = run_batch(
        usecases_path=args.usecases,
        source_bank_path=args.source_bank,
        layout_plan_path=args.layout_plan,
        output_dir=args.output_dir,
        review_mode=args.review_mode,
        max_review_rounds=args.max_review_rounds,
        workers=max(1, args.workers),
        resume=args.resume,
        case_ids=set(args.cases or []) or None,
    )
    print(json.dumps(summary["counts"], indent=2))


if __name__ == "__main__":
    main()
