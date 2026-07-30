#!/usr/bin/env python
"""Aggregate required story-element completeness audits."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from _common import DEFAULT_RECORDS, case_directories, read_json


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate the frozen story completeness audit per case."
    )
    parser.add_argument("--records-dir", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "outputs"
        / "evaluation"
        / "story_completeness",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    rows: list[dict[str, Any]] = []
    for case_dir in case_directories(args.records_dir.resolve()):
        story = read_json(case_dir / "step2_story_spec.json")
        audit = story.get("completeness_audit", {})
        checks = audit.get("checks", [])
        missing = audit.get("missing", [])
        rows.append(
            {
                "case_id": case_dir.name,
                "status": audit.get("status", "missing"),
                "method": audit.get("method", ""),
                "required_element_count": len(checks),
                "present_element_count": sum(
                    item.get("status") == "present" for item in checks
                ),
                "missing_elements": ";".join(str(value) for value in missing),
            }
        )
    frame = pd.DataFrame(rows)
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output_dir / "story_completeness_by_case.csv", index=False)
    summary = {
        "schema": "riskscribe_story_completeness_v1",
        "case_count": len(frame),
        "passed": int(frame["status"].eq("pass").sum()),
        "failed": int(frame["status"].ne("pass").sum()),
        "total_missing_elements": int(
            frame["missing_elements"].astype(bool).sum()
        ),
    }
    (output_dir / "story_completeness_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
