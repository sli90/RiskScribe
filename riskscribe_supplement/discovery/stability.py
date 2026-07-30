#!/usr/bin/env python
"""Recompute selected-framework bootstrap ARI and Jaccard stability."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from layoutbank import consensus as framework_consensus  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run 80% subsampling stability for the selected framework bank."
    )
    parser.add_argument(
        "--distance-csv",
        type=Path,
        default=ROOT / "data" / "ltsim" / "type_aware_ltsim_distance_matrix.csv",
    )
    parser.add_argument(
        "--split-csv",
        type=Path,
        default=ROOT / "data" / "layoutbank" / "train_test_split.csv",
    )
    parser.add_argument(
        "--assignments-csv",
        type=Path,
        default=ROOT
        / "data"
        / "layoutbank"
        / "kmedoids_consensus_assignments_train.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs" / "discovery" / "stability",
    )
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument(
        "--finalizer",
        choices=("k_medoids", "agglomerative_average"),
        default="k_medoids",
    )
    parser.add_argument("--runs", type=int, default=100)
    parser.add_argument("--sample-fraction", type=float, default=0.8)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if not 0.0 < args.sample_fraction < 1.0:
        raise ValueError("--sample-fraction must be between zero and one.")
    distance_frame = pd.read_csv(args.distance_csv, index_col=0)
    distance_frame.index = distance_frame.index.astype(str)
    distance_frame.columns = distance_frame.columns.astype(str)
    split = pd.read_csv(args.split_csv, dtype=str)
    assignments = pd.read_csv(args.assignments_csv)

    train_docs = split.loc[split["split"].eq("train"), "document_id"].astype(str).tolist()
    missing = [
        document_id
        for document_id in train_docs
        if document_id not in distance_frame.index
    ]
    if missing:
        raise ValueError(f"Distance matrix is missing train documents: {missing[:5]}")

    label_column = f"{args.finalizer}_k{args.k}"
    if label_column not in assignments:
        raise ValueError(f"Missing assignment column: {label_column}")
    labels_by_doc = assignments.set_index(
        assignments["document_id"].astype(str)
    )[label_column]
    reference_labels = labels_by_doc.loc[train_docs].to_numpy(dtype=int)
    train_distance = distance_frame.loc[train_docs, train_docs].to_numpy(dtype=float)
    np.fill_diagonal(train_distance, 0.0)

    framework_consensus.BOOTSTRAP_RUNS = int(args.runs)
    framework_consensus.BOOTSTRAP_FRACTION = float(args.sample_fraction)
    summary, jaccard = framework_consensus.bootstrap_stability(
        train_distance,
        args.k,
        args.finalizer,
        reference_labels,
    )
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    jaccard.to_csv(output_dir / "framework_jaccard.csv", index=False)
    payload = {
        "schema": "riskscribe_framework_stability_v1",
        "k": args.k,
        "finalizer": args.finalizer,
        "bootstrap_runs": args.runs,
        "sample_fraction": args.sample_fraction,
        "random_seed": framework_consensus.RANDOM_SEED,
        "n_train": len(train_docs),
        **summary,
    }
    (output_dir / "stability_summary.json").write_text(
        json.dumps(payload, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
