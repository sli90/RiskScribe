#!/usr/bin/env python
"""Aggregate deterministic layout and render validity gates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from _common import DEFAULT_RECORDS, case_directories, read_json


REQUIRED_CHECKS = [
    "no_text_truncation",
    "text_within_surface_safe_area",
    "visual_content_within_surface_safe_area",
    "layout_overlap_free",
    "layout_fit_preflight_passed",
    "typography_fit_preflight_passed",
    "chart_internal_fit_passed",
    "canvas_matches_selected_layout",
]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate deterministic render and layout validity gates."
    )
    parser.add_argument("--records-dir", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "outputs"
        / "evaluation"
        / "layout_validity",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    rows: list[dict[str, Any]] = []
    for case_dir in case_directories(args.records_dir.resolve()):
        render = read_json(case_dir / "render_manifest.json")
        checks = render.get("quality_checks", {})
        missing = [name for name in REQUIRED_CHECKS if name not in checks]
        failed = [name for name in REQUIRED_CHECKS if checks.get(name) is not True]
        rows.append(
            {
                "case_id": case_dir.name,
                "status": "pass" if not failed and not missing else "fail",
                "failed_checks": ";".join(failed),
                "missing_checks": ";".join(missing),
                **{name: checks.get(name) for name in REQUIRED_CHECKS},
            }
        )
    frame = pd.DataFrame(rows)
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output_dir / "layout_validity_by_case.csv", index=False)
    summary = {
        "schema": "riskscribe_layout_validity_v1",
        "case_count": len(frame),
        "passed": int(frame["status"].eq("pass").sum()),
        "failed": int(frame["status"].eq("fail").sum()),
        "required_checks": REQUIRED_CHECKS,
    }
    (output_dir / "layout_validity_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
