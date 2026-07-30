#!/usr/bin/env python
"""Evaluate held-out assignment coverage against selected framework medoids."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Assign held-out documents to Level-1 medoids and compute coverage."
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
        "--medoids-csv",
        type=Path,
        default=ROOT / "data" / "layoutbank" / "kmedoids_consensus_medoids.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs" / "discovery" / "coverage",
    )
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--finalizer", default="k_medoids")
    parser.add_argument("--tau-percentile", type=float, default=25)
    parser.add_argument(
        "--curve-percentiles",
        nargs="+",
        type=float,
        default=[10, 15, 20, 25, 30, 35, 40],
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    distance = pd.read_csv(args.distance_csv, index_col=0)
    distance.index = distance.index.astype(str)
    distance.columns = distance.columns.astype(str)
    split = pd.read_csv(args.split_csv, dtype=str)
    medoids = pd.read_csv(args.medoids_csv)
    selected = medoids[
        medoids["k"].eq(args.k)
        & medoids["consensus_finalizer"].astype(str).eq(args.finalizer)
    ].sort_values("cluster_id")
    if selected.empty:
        raise ValueError("No medoids match the requested finalizer and k.")

    train_docs = split.loc[split["split"].eq("train"), "document_id"].astype(str).tolist()
    test_docs = split.loc[split["split"].eq("test"), "document_id"].astype(str).tolist()
    medoid_docs = selected["medoid_document_id"].astype(str).tolist()
    missing = [
        document_id
        for document_id in [*train_docs, *test_docs, *medoid_docs]
        if document_id not in distance.index
    ]
    if missing:
        raise ValueError(f"Distance matrix is missing documents: {missing[:5]}")

    values = distance.to_numpy(dtype=float)
    pairwise = values[np.triu_indices_from(values, k=1)]
    positive = pairwise[pairwise > 0]
    if not len(positive):
        raise ValueError("The distance matrix has no positive pairwise distances.")
    tau = float(np.percentile(positive, args.tau_percentile))
    test_to_medoids = distance.loc[test_docs, medoid_docs].astype(float)
    nearest_document = test_to_medoids.idxmin(axis=1)
    nearest_distance = test_to_medoids.min(axis=1)
    cluster_by_medoid = dict(
        zip(
            selected["medoid_document_id"].astype(str),
            selected["cluster_id"].astype(int),
        )
    )
    held_out = pd.DataFrame(
        {
            "document_id": test_docs,
            "nearest_medoid_document_id": nearest_document.to_numpy(),
            "assigned_framework_id": [
                cluster_by_medoid[value] for value in nearest_document
            ],
            "nearest_medoid_distance": nearest_distance.to_numpy(dtype=float),
        }
    )
    held_out["tau"] = tau
    held_out["covered_at_tau"] = held_out["nearest_medoid_distance"].le(tau)

    curve_rows = []
    for percentile in args.curve_percentiles:
        threshold = float(np.percentile(positive, percentile))
        curve_rows.append(
            {
                "tau_percentile": percentile,
                "tau": threshold,
                "test_coverage_percent": float(
                    nearest_distance.le(threshold).mean() * 100.0
                ),
            }
        )
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    held_out.to_csv(output_dir / "held_out_assignments.csv", index=False)
    pd.DataFrame(curve_rows).to_csv(
        output_dir / "test_coverage_curve.csv",
        index=False,
    )
    summary = {
        "schema": "riskscribe_held_out_coverage_v1",
        "finalizer": args.finalizer,
        "k": args.k,
        "n_train": len(train_docs),
        "n_test": len(test_docs),
        "tau_pairwise_percentile": args.tau_percentile,
        "tau": tau,
        "test_coverage_percent": float(
            held_out["covered_at_tau"].mean() * 100.0
        ),
        "test_mean_nearest_medoid_distance": float(nearest_distance.mean()),
        "test_median_nearest_medoid_distance": float(nearest_distance.median()),
    }
    (output_dir / "coverage_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
