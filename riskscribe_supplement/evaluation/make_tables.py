#!/usr/bin/env python
"""Regenerate compact paper-facing tables from frozen run records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from _common import (
    DEFAULT_RECORDS,
    case_directories,
    get_path,
    read_json,
    write_markdown_table,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate case-outcome and review-metric tables."
    )
    parser.add_argument("--records-dir", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "outputs"
        / "evaluation"
        / "tables",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    case_rows: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    for case_dir in case_directories(args.records_dir.resolve()):
        result = read_json(case_dir / "case_result.json")
        review = read_json(case_dir / "review_manifest.json")
        binding = read_json(case_dir / "step5_scaffold_binding.json")
        decision = get_path(review, "final_decision", "decision", default={})
        report = get_path(
            review,
            "final_decision",
            "validation_report",
            default={},
        )
        case_rows.append(
            {
                "case_id": case_dir.name,
                "chart_subtype": result.get("selected_subtype", ""),
                "framework_id": get_path(
                    result,
                    "layout",
                    "framework_id",
                    default="",
                ),
                "variant": get_path(
                    result,
                    "layout",
                    "variant_label",
                    default="",
                ),
                "tonal_mode": get_path(
                    result,
                    "tonal_agentic_evaluation",
                    "tonal_mode",
                    default="",
                ),
                "pipeline_status": result.get("status", ""),
                "review_status": decision.get("status", review.get("status", "")),
                "review_rounds": len(review.get("rounds", [])),
                "required_atoms": get_path(
                    binding,
                    "atom_integrity_audit",
                    "required_atom_count",
                    default=0,
                ),
                "all_atoms_bound": get_path(
                    binding,
                    "atom_integrity_audit",
                    "all_required_atoms_bound_once",
                    default=False,
                ),
            }
        )
        for metric in report.get("metrics", []):
            metric_rows.append(
                {
                    "case_id": case_dir.name,
                    "metric_id": metric.get("metric_id", ""),
                    "value": metric.get("value"),
                    "threshold": metric.get("threshold"),
                    "status": metric.get("status", ""),
                }
            )
    cases = pd.DataFrame(case_rows)
    metrics = pd.DataFrame(metric_rows)
    metric_summary = (
        metrics.groupby("metric_id", as_index=False)
        .agg(
            evaluated=("case_id", "count"),
            passed=("status", lambda values: int(values.eq("pass").sum())),
            failed=("status", lambda values: int(values.ne("pass").sum())),
            total_issues=("value", "sum"),
            threshold=("threshold", "first"),
        )
        .sort_values("metric_id")
    )
    outcome_summary = pd.DataFrame(
        [
            {
                "cases": len(cases),
                "pipeline_completed": int(
                    cases["pipeline_status"].eq("completed").sum()
                ),
                "review_approved": int(
                    cases["review_status"].eq("approved").sum()
                ),
                "review_withheld": int(
                    cases["review_status"].ne("approved").sum()
                ),
                "unique_charts": int(cases["chart_subtype"].nunique()),
                "unique_frameworks": int(cases["framework_id"].nunique()),
                "all_atoms_bound": int(cases["all_atoms_bound"].eq(True).sum()),
            }
        ]
    )
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    cases.to_csv(output_dir / "table_case_outcomes.csv", index=False)
    outcome_summary.to_csv(output_dir / "table_1_summary.csv", index=False)
    metric_summary.to_csv(output_dir / "table_2_review_metrics.csv", index=False)

    table_1_rows = outcome_summary.to_dict(orient="records")
    table_2_rows = metric_summary.to_dict(orient="records")
    markdown = "\n".join(
        [
            "# Regenerated Evaluation Tables",
            "",
            "## Table 1. End-to-End Outcomes",
            "",
            write_markdown_table(table_1_rows, list(outcome_summary.columns)),
            "",
            "## Table 2. Multi-Agent Review Metrics",
            "",
            write_markdown_table(table_2_rows, list(metric_summary.columns)),
            "",
            (
                "The acceptance threshold for every review metric is zero "
                "unresolved issues."
            ),
            "",
        ]
    )
    (output_dir / "TABLES.md").write_text(markdown, encoding="utf-8")
    print(
        json.dumps(
            {
                "output_dir": str(output_dir),
                "case_count": len(cases),
                "metric_record_count": len(metrics),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
