#!/usr/bin/env python
"""Aggregate scaffold binding and immutable content-atom coverage."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from _common import DEFAULT_RECORDS, case_directories, read_json


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate required block and immutable atom coverage."
    )
    parser.add_argument("--records-dir", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "outputs"
        / "evaluation"
        / "element_coverage",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    rows: list[dict[str, Any]] = []
    for case_dir in case_directories(args.records_dir.resolve()):
        binding = read_json(case_dir / "step5_scaffold_binding.json")
        coverage = binding.get("coverage_audit", {})
        atom = binding.get("atom_integrity_audit", {})
        required_blocks = int(coverage.get("required_blocks", 0))
        bound_blocks = int(coverage.get("bound_required_blocks", 0))
        required_atoms = int(atom.get("required_atom_count", 0))
        bound_atoms = int(atom.get("bound_atom_count", 0))
        passed = (
            coverage.get("status") == "pass"
            and atom.get("status") == "pass"
            and atom.get("all_required_atoms_bound_once") is True
            and atom.get("immutable_content_changed") is False
        )
        rows.append(
            {
                "case_id": case_dir.name,
                "status": "pass" if passed else "fail",
                "required_blocks": required_blocks,
                "bound_required_blocks": bound_blocks,
                "block_coverage": (
                    bound_blocks / required_blocks if required_blocks else 1.0
                ),
                "required_atoms": required_atoms,
                "bound_atoms": bound_atoms,
                "atom_coverage": (
                    min(1.0, bound_atoms / required_atoms)
                    if required_atoms
                    else 1.0
                ),
                "additional_bound_atoms": max(0, bound_atoms - required_atoms),
                "all_required_atoms_bound_once": atom.get(
                    "all_required_atoms_bound_once"
                ),
                "immutable_content_changed": atom.get(
                    "immutable_content_changed"
                ),
            }
        )
    frame = pd.DataFrame(rows)
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output_dir / "element_coverage_by_case.csv", index=False)
    summary = {
        "schema": "riskscribe_element_coverage_v1",
        "case_count": len(frame),
        "passed": int(frame["status"].eq("pass").sum()),
        "failed": int(frame["status"].eq("fail").sum()),
        "mean_block_coverage": float(frame["block_coverage"].mean()),
        "mean_atom_coverage": float(frame["atom_coverage"].mean()),
    }
    (output_dir / "element_coverage_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
