#!/usr/bin/env python
"""Validate and aggregate blinded reference-comparison judgments."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Aggregate a blinded comparison CSV with columns case_id, "
            "system_position (A/B), and winner (A/B/tie)."
        )
    )
    parser.add_argument("judgments_csv", type=Path)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "outputs"
        / "evaluation"
        / "referenced_judge",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    frame = pd.read_csv(args.judgments_csv, dtype=str).fillna("")
    required = {"case_id", "system_position", "winner"}
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise ValueError(f"Missing columns: {missing}")
    frame["system_position"] = frame["system_position"].str.upper()
    frame["winner"] = frame["winner"].str.lower()
    frame["winner"] = frame["winner"].replace({"a": "A", "b": "B"})
    invalid_position = frame[~frame["system_position"].isin(["A", "B"])]
    invalid_winner = frame[~frame["winner"].isin(["A", "B", "tie"])]
    if not invalid_position.empty or not invalid_winner.empty:
        raise ValueError(
            "system_position must be A/B and winner must be A/B/tie."
        )

    def outcome(row: pd.Series) -> str:
        if row["winner"] == "tie":
            return "tie"
        return (
            "system_win"
            if row["winner"] == row["system_position"]
            else "reference_win"
        )

    frame["outcome"] = frame.apply(outcome, axis=1)
    counts = frame["outcome"].value_counts()
    summary = {
        "schema": "riskscribe_referenced_judge_v1",
        "case_count": len(frame),
        "system_wins": int(counts.get("system_win", 0)),
        "reference_wins": int(counts.get("reference_win", 0)),
        "ties": int(counts.get("tie", 0)),
        "non_ties": int(counts.get("system_win", 0) + counts.get("reference_win", 0)),
        "system_position_a": int(frame["system_position"].eq("A").sum()),
        "system_position_b": int(frame["system_position"].eq("B").sum()),
    }
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output_dir / "judgments_normalized.csv", index=False)
    (output_dir / "referenced_judge_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
