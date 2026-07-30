"""Batch runner for 30 unique chart use cases and two-round review."""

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

from .chart30_cases import (
    DEFAULT_BASE_SNAPSHOT_PATH,
    DEFAULT_USECASES_PATH,
    build_retrieval_override,
    load_base_snapshot,
    load_usecases,
)
from .final_runner import run_final_pipeline
from .paths import OUTPUTS_DIR, portable_path
from .phase3_fact_packet import sha256_json


DEFAULT_OUTPUT_DIR = OUTPUTS_DIR / "chart30_unique_two_round"
CHART30_IMPLEMENTATION_VERSION = "1.1.0"


def _copy_if_changed(source: Path, destination: Path) -> None:
    """Refresh a packaged input without rewriting an identical file."""
    source = source.resolve()
    destination = destination.resolve()
    if source == destination:
        return
    if (
        destination.exists()
        and source.stat().st_size == destination.stat().st_size
        and source.read_bytes() == destination.read_bytes()
    ):
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.tmp")
    shutil.copy2(source, temporary)
    temporary.replace(destination)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _selected_subtype(case_dir: Path) -> str | None:
    step2 = _read_json(case_dir / "step2_story_spec.json")
    selection = (
        ((step2.get("retrieval") or {}).get("payload") or {}).get(
            "chart_selection"
        )
        or {}
    )
    selected = selection.get("selected_subtype") or {}
    return selected.get("subtype")


def _elected_category(case_dir: Path) -> str | None:
    step2 = _read_json(case_dir / "step2_story_spec.json")
    selection = (
        ((step2.get("retrieval") or {}).get("payload") or {}).get(
            "chart_selection"
        )
        or {}
    )
    selected = selection.get("selected_subtype") or {}
    if str(selected.get("subtype") or "").casefold() == "multi-panel":
        return "bonus"
    return (selection.get("elected_category") or {}).get("category_id")


def _layout_identity(case_dir: Path) -> dict[str, Any]:
    step5 = _read_json(case_dir / "step5_scaffold_binding.json")
    scaffold = step5.get("scaffold") or {}
    return {
        "framework_id": scaffold.get("framework_id"),
        "variant_label": scaffold.get("variant_label"),
        "document_id": scaffold.get("document_id"),
    }


def _review_summary(case_dir: Path) -> dict[str, Any]:
    path = case_dir / "phase5" / "review_manifest.json"
    if not path.exists():
        return {
            "status": "not_run",
            "selected_round": None,
            "rounds_executed": 0,
            "final_decision": None,
            "actual_calls": {},
        }
    payload = _read_json(path)
    final_decision = payload.get("final_decision") or {}
    return {
        "status": payload.get("status"),
        "selected_round": (payload.get("selection") or {}).get("round"),
        "rounds_executed": len(payload.get("rounds") or []),
        "final_decision": (
            final_decision.get("status")
            or final_decision.get("decision")
            or final_decision.get("overall_status")
        ),
        "actual_calls": (payload.get("cost_control") or {}).get(
            "actual_calls"
        )
        or {},
        "revision_round_limit": (payload.get("cost_control") or {}).get(
            "revision_round_limit"
        ),
    }


def _selected_artifact(case_dir: Path) -> Path:
    selected = case_dir / "phase5" / "selected" / "infographic.png"
    return selected if selected.exists() else case_dir / "phase4" / "infographic.png"


def _case_is_complete(
    case_dir: Path,
    case: dict[str, Any],
    *,
    immutable_input_sha256: str,
    review_mode: str,
    max_review_rounds: int,
) -> bool:
    result_path = case_dir / "case_result.json"
    if not result_path.exists():
        return False
    try:
        result = _read_json(result_path)
    except (OSError, json.JSONDecodeError):
        return False
    return (
        result.get("status") == "completed"
        and result.get("target_subtype") == case.get("target_subtype")
        and result.get("selected_subtype") == case.get("target_subtype")
        and result.get("implementation_version")
        == CHART30_IMPLEMENTATION_VERSION
        and result.get("usecase_sha256") == sha256_json(case)
        and result.get("immutable_input_sha256") == immutable_input_sha256
        and (result.get("execution") or {}).get("review_mode") == review_mode
        and (result.get("execution") or {}).get("max_review_rounds")
        == max_review_rounds
        and (case_dir / "final.png").exists()
    )


def _run_case(
    case: dict[str, Any],
    snapshot: dict[str, Any],
    output_dir: Path,
    *,
    review_mode: str,
    max_review_rounds: int,
    resume: bool,
) -> dict[str, Any]:
    case_id = str(case["case_id"])
    case_dir = output_dir / "cases" / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    retrieval_override = build_retrieval_override(case, snapshot)
    immutable_input_sha256 = sha256_json(retrieval_override)
    if resume and _case_is_complete(
        case_dir,
        case,
        immutable_input_sha256=immutable_input_sha256,
        review_mode=review_mode,
        max_review_rounds=max_review_rounds,
    ):
        return _read_json(case_dir / "case_result.json")

    _write_json(case_dir / "usecase.json", case)
    _write_json(case_dir / "retrieval_override.json", retrieval_override)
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
            layout_selection_mode="phase3_variant",
            aesthetic_policy="report",
            review_mode=review_mode,
            max_review_rounds=max_review_rounds,
        )
        selected_subtype = _selected_subtype(case_dir)
        elected_category = _elected_category(case_dir)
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
            "implementation_version": CHART30_IMPLEMENTATION_VERSION,
            "status": "completed",
            "requirement": case["requirement"],
            "data_profile": case["data_profile"],
            "target_subtype": case["target_subtype"],
            "selected_subtype": selected_subtype,
            "expected_category": case["expected_category"],
            "elected_category": elected_category,
            "layout": _layout_identity(case_dir),
            "pipeline_status": manifest.get("status"),
            "review": review,
            "duration_seconds": round(
                (datetime.now(timezone.utc) - started).total_seconds(),
                2,
            ),
            "usecase_sha256": sha256_json(case),
            "immutable_input_sha256": immutable_input_sha256,
            "execution": {
                "review_mode": review_mode,
                "max_review_rounds": max_review_rounds,
            },
            "artifacts": {
                "final_png": portable_path(case_dir / "final.png"),
                "initial_png": portable_path(case_dir / "initial.png"),
                "review_manifest": portable_path(
                    case_dir / "phase5" / "review_manifest.json"
                ),
                "step2": portable_path(case_dir / "step2_story_spec.json"),
                "step5": portable_path(case_dir / "step5_scaffold_binding.json"),
            },
        }
    except Exception as exc:
        result = {
            "case_id": case_id,
            "cohort": case["cohort"],
            "status": "failed",
            "requirement": case["requirement"],
            "data_profile": case["data_profile"],
            "target_subtype": case["target_subtype"],
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(),
            "duration_seconds": round(
                (datetime.now(timezone.utc) - started).total_seconds(),
                2,
            ),
        }
    _write_json(case_dir / "case_result.json", result)
    return result


def _gallery_html(results: list[dict[str, Any]]) -> str:
    cards = []
    for result in results:
        case_id = html.escape(str(result["case_id"]))
        requirement = html.escape(str(result.get("requirement") or ""))
        subtype = html.escape(str(result.get("target_subtype") or ""))
        status = html.escape(str(result.get("status") or ""))
        if result.get("status") == "completed":
            review = result.get("review") or {}
            review_text = html.escape(
                f"{review.get('status')} | selected round "
                f"{review.get('selected_round')} | "
                f"{review.get('rounds_executed')} rounds executed"
            )
            image = (
                f'<a href="cases/{case_id}/final.png">'
                f'<img src="cases/{case_id}/final.png" alt="{case_id} {subtype}"></a>'
            )
            links = (
                f'<a href="cases/{case_id}/initial.png">Initial</a>'
                f'<a href="cases/{case_id}/phase5/REVIEW_SUMMARY.md">Review</a>'
                f'<a href="cases/{case_id}/case_result.json">Result JSON</a>'
            )
        else:
            review_text = html.escape(str(result.get("error") or "Failed"))
            image = '<div class="failed">No final artifact</div>'
            links = f'<a href="cases/{case_id}/case_result.json">Failure JSON</a>'
        cards.append(
            f"""
            <article>
              <div class="meta"><span>{case_id}</span><span>{subtype}</span><span>{status}</span></div>
              <h2>{requirement}</h2>
              {image}
              <p>{review_text}</p>
              <nav>{links}</nav>
            </article>
            """
        )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>ClearVis 30 Unique Chart Cases</title>
  <style>
    :root {{ color-scheme: light; font-family: Arial, sans-serif; }}
    body {{ margin: 0; background: #eef1f2; color: #17212b; }}
    header {{ padding: 24px 4vw 18px; background: #fff; border-bottom: 1px solid #ccd4d8; }}
    h1 {{ margin: 0 0 8px; font-size: 28px; }}
    header p {{ margin: 0; color: #53616b; }}
    main {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(360px,1fr)); gap: 18px; padding: 22px 4vw 40px; }}
    article {{ background: #fff; border: 1px solid #ccd4d8; border-radius: 6px; overflow: hidden; }}
    article h2 {{ min-height: 48px; margin: 14px 16px 10px; font-size: 16px; line-height: 1.35; }}
    .meta {{ display: flex; justify-content: space-between; gap: 8px; padding: 9px 12px; background: #1f455d; color: #fff; font-size: 12px; }}
    img {{ display: block; width: 100%; height: 360px; object-fit: contain; background: #f7f8f5; border-block: 1px solid #d9dfe2; }}
    article p {{ margin: 10px 14px; color: #53616b; font-size: 13px; }}
    nav {{ display: flex; gap: 12px; padding: 0 14px 14px; }}
    a {{ color: #185f78; font-size: 13px; }}
    .failed {{ height: 180px; display: grid; place-items: center; color: #a12f2f; }}
  </style>
</head>
<body>
  <header>
    <h1>30 unique chart cases</h1>
    <p>20 standard subtypes plus 10 additional complex subtypes. Maximum two bounded review rounds.</p>
  </header>
  <main>{''.join(cards)}</main>
</body>
</html>
"""


def _results_markdown(results: list[dict[str, Any]]) -> str:
    lines = [
        "# ClearVis 30 Unique Chart Results",
        "",
        "Each row begins with a distinct use case and a distinct IGenBench chart subtype.",
        "The reviewer can execute at most two bounded revision rounds; approval may stop earlier.",
        "",
        "| Case | Cohort | Chart | Category | Review | Selected round |",
        "| --- | --- | --- | --- | --- | ---: |",
    ]
    for result in results:
        review = result.get("review") or {}
        lines.append(
            "| {case} | {cohort} | {chart} | {category} | {review} | {round} |".format(
                case=result["case_id"],
                cohort=result.get("cohort") or "",
                chart=result.get("target_subtype") or "",
                category=result.get("elected_category") or "",
                review=review.get("status") or result.get("status"),
                round=review.get("selected_round")
                if review.get("selected_round") is not None
                else "",
            )
        )
    return "\n".join(lines) + "\n"


def _usecases_markdown(results: list[dict[str, Any]]) -> str:
    lines = [
        "# Use Cases and Selected Charts",
        "",
        (
            "Each case starts from a standalone user requirement. The 30 target "
            "subtypes are non-repeated and are accepted only when the retrieved "
            "data-shape rules make that subtype eligible."
        ),
        "",
    ]
    for index, result in enumerate(results, start=1):
        lines.extend(
            [
                f"## {index}. {result['case_id']} - {result.get('target_subtype')}",
                "",
                str(result.get("requirement") or ""),
                "",
                (
                    f"Result: `{result.get('status')}`; category "
                    f"`{result.get('elected_category') or 'not available'}`; "
                    f"review `{(result.get('review') or {}).get('status') or 'not run'}`."
                ),
                "",
            ]
        )
    return "\n".join(lines)


def _readme(summary: dict[str, Any]) -> str:
    counts = summary["counts"]
    return f"""# ClearVis 30-Case Multi-Agent Evaluation

This package contains {counts['attempted']} non-repeated use cases:

- 20 standard chart subtypes;
- 10 additional complex chart subtypes;
- {counts['unique_target_subtypes']} unique target subtypes in total;
- a maximum of {summary['configuration']['max_review_rounds']} bounded revision rounds per case.

## Result

- Completed: {counts['completed']}
- Failed: {counts['failed']}
- Unique selected subtypes: {counts['unique_selected_subtypes']}
- Cases with a final PNG: {counts['final_png']}

Open `GALLERY.html` for the visual comparison. `USE_CASES.md` lists every
standalone question and its chart. `RESULTS.md` is the compact review table,
and `summary.json` contains machine-readable results.

## Data provenance

The experiment starts from `inputs/usecases.json`. Immutable values come from
`inputs/base_retrieval_snapshot.json`, a frozen copy of previously successful
ClearVis routed retrievals. Each case writes `retrieval_override.json` with
the exact deterministic filtering, aggregation, reference, or derived-view
provenance used for its chart. Once Step 2 compiles the fact packet, the
multi-agent system cannot change those records, labels, or values.

## Review loop

The limit is two revision rounds, not a requirement to revise twice. A case
that passes at round 0 stops immediately. A failing case may receive one
bounded mutable repair and re-review, then a second bounded repair and final
re-review. The immutable layer remains locked throughout.
"""


def run_batch(
    *,
    usecases_path: Path,
    snapshot_path: Path,
    output_dir: Path,
    review_mode: str,
    max_review_rounds: int,
    workers: int,
    resume: bool,
    case_ids: set[str] | None = None,
) -> dict[str, Any]:
    usecases = load_usecases(usecases_path)
    snapshot = load_base_snapshot(snapshot_path)
    cases = [
        case
        for case in usecases["cases"]
        if not case_ids or case["case_id"] in case_ids
    ]
    if not cases:
        raise ValueError("No chart30 cases matched the requested selection.")
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    inputs_dir = output_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    _copy_if_changed(usecases_path, inputs_dir / "usecases.json")
    _copy_if_changed(
        snapshot_path,
        inputs_dir / "base_retrieval_snapshot.json",
    )

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {
            executor.submit(
                _run_case,
                case,
                snapshot,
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
                f"{result['status']} {result.get('target_subtype')}"
            )
    order = {case["case_id"]: index for index, case in enumerate(cases)}
    results.sort(key=lambda item: order[item["case_id"]])
    completed = [result for result in results if result["status"] == "completed"]
    summary = {
        "evaluation_id": usecases["evaluation_id"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": (
            "complete" if len(completed) == len(results) else "complete_with_failures"
        ),
        "configuration": {
            "implementation_version": CHART30_IMPLEMENTATION_VERSION,
            "review_mode": review_mode,
            "max_review_rounds": max_review_rounds,
            "workers": workers,
            "resume": resume,
            "usecases_path": portable_path(usecases_path),
            "snapshot_path": portable_path(snapshot_path),
        },
        "counts": {
            "attempted": len(results),
            "completed": len(completed),
            "failed": len(results) - len(completed),
            "final_png": sum(
                1
                for result in completed
                if (output_dir / "cases" / result["case_id"] / "final.png").exists()
            ),
            "unique_target_subtypes": len(
                {result.get("target_subtype") for result in results}
            ),
            "unique_selected_subtypes": len(
                {result.get("selected_subtype") for result in completed}
            ),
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
    (output_dir / "USE_CASES.md").write_text(
        _usecases_markdown(results),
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
            "Run 30 unique chart use cases through the official ClearVis "
            "pipeline and at most two bounded multi-agent revision rounds."
        )
    )
    parser.add_argument(
        "--usecases",
        type=Path,
        default=DEFAULT_USECASES_PATH,
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_BASE_SNAPSHOT_PATH,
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
        snapshot_path=args.snapshot,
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
