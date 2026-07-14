#!/usr/bin/env python
"""Run three-method consensus clustering on the type-aware LTSim matrix."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


SRC_DIR = Path(__file__).resolve().parents[2] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from layoutbank import consensus as consensus_pipeline  # noqa: E402

PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Phase 1 consensus clustering.")
    parser.add_argument(
        "--distance-csv",
        default=str(PACKAGE_ROOT / "data" / "processed" / "ltsim_matrices" / "type_aware_ltsim_distance_matrix.csv"),
    )
    parser.add_argument(
        "--output-dir",
        default=str(PACKAGE_ROOT / "outputs" / "consensus_clustering"),
    )
    parser.add_argument("--finalizer", choices=["k_medoids", "agglomerative_average"], default="k_medoids")
    parser.add_argument("--k-values", nargs="+", type=int, default=[4, 5, 6, 7])
    parser.add_argument("--save-coassociation", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    consensus_pipeline.TYPE_AWARE_DISTANCE_CSV = Path(args.distance_csv)
    consensus_pipeline.load_inputs.__globals__["DOC_CSV"] = (
        PACKAGE_ROOT / "data" / "processed" / "mineru_features" / "mineru_layout_document_features_410.csv"
    )
    consensus_pipeline.load_inputs.__globals__["BLOCK_CSV"] = (
        PACKAGE_ROOT / "data" / "processed" / "mineru_features" / "mineru_layout_block_positions_410.csv"
    )
    _, _, doc_ids = consensus_pipeline.load_inputs()
    full_distance = consensus_pipeline.load_type_aware_distance(doc_ids)
    n_docs = len(doc_ids)

    train_idx, test_idx = consensus_pipeline.train_test_split_indices(n_docs)
    train_distance = full_distance[np.ix_(train_idx, train_idx)]
    nonzero = full_distance[np.triu_indices_from(full_distance, k=1)]
    nonzero = nonzero[nonzero > 0]
    tau = float(np.percentile(nonzero, consensus_pipeline.TAU_PAIRWISE_PERCENTILE))
    coverage_thresholds = {
        percentile: float(np.percentile(nonzero, percentile))
        for percentile in consensus_pipeline.COVERAGE_CURVE_PERCENTILES
    }

    pd.DataFrame(
        {
            "document_id": doc_ids,
            "split": ["train" if idx in set(train_idx) else "test" for idx in range(n_docs)],
        }
    ).to_csv(output_dir / "train_test_split.csv", index=False)

    metric_rows: list[dict[str, Any]] = []
    medoid_rows: list[dict[str, Any]] = []
    coverage_frames: list[pd.DataFrame] = []
    jaccard_frames: list[pd.DataFrame] = []
    assignments = pd.DataFrame({"document_id": np.array(doc_ids)[train_idx]})
    member_assignments = pd.DataFrame({"document_id": np.array(doc_ids)[train_idx]})

    for k in args.k_values:
        labels_by_method = consensus_pipeline.run_member_methods(
            train_distance,
            k,
            consensus_pipeline.RANDOM_SEED + k,
        )
        for method_name, labels in labels_by_method.items():
            member_assignments[f"{method_name}_k{k}"] = labels.astype(int)

        labels, coassoc = consensus_pipeline.consensus_from_member_labels(
            labels_by_method,
            k,
            args.finalizer,
        )
        assignments[f"{args.finalizer}_k{k}"] = labels.astype(int)

        if args.save_coassociation:
            pd.DataFrame(
                coassoc,
                index=np.array(doc_ids)[train_idx],
                columns=np.array(doc_ids)[train_idx],
            ).to_csv(output_dir / f"coassociation_k{k}.csv")

        medoids_global = consensus_pipeline.extract_medoids_from_original_d(
            full_distance,
            train_idx,
            labels,
        )
        medoid_indices = [medoids_global[cluster_id] for cluster_id in sorted(medoids_global)]
        distance_metrics, test_nearest = consensus_pipeline.nearest_distance_metrics(
            full_distance,
            train_idx,
            test_idx,
            medoid_indices,
            tau,
        )
        coverage_frames.append(
            consensus_pipeline.coverage_curve(args.finalizer, k, test_nearest, coverage_thresholds)
        )
        stability_metrics, jaccard_df = consensus_pipeline.bootstrap_stability(
            train_distance,
            k,
            args.finalizer,
            labels,
        )
        jaccard_frames.append(jaccard_df)

        cluster_counts = pd.Series(labels).value_counts().sort_index()
        for row in jaccard_df.itertuples(index=False):
            cluster_id = int(row.cluster_id)
            medoid_idx = medoids_global[cluster_id]
            medoid_rows.append(
                {
                    "consensus_finalizer": args.finalizer,
                    "k": k,
                    "cluster_id": cluster_id,
                    "medoid_index": medoid_idx,
                    "medoid_document_id": doc_ids[medoid_idx],
                    "cluster_size_train": int(cluster_counts.loc[cluster_id]),
                    "mean_jaccard": float(row.mean_jaccard),
                    "stability_tag": row.stability_tag,
                }
            )

        metric_rows.append(
            {
                "consensus_finalizer": args.finalizer,
                "k": k,
                "n_docs": n_docs,
                "n_train": len(train_idx),
                "n_test": len(test_idx),
                **distance_metrics,
                **stability_metrics,
                **consensus_pipeline.cluster_stats(labels),
            }
        )

    pd.DataFrame(metric_rows).to_csv(output_dir / "consensus_metrics.csv", index=False)
    pd.DataFrame(medoid_rows).to_csv(output_dir / "consensus_medoids.csv", index=False)
    pd.concat(jaccard_frames, ignore_index=True).to_csv(output_dir / "consensus_jaccard.csv", index=False)
    assignments.to_csv(output_dir / "consensus_assignments_train.csv", index=False)
    member_assignments.to_csv(output_dir / "member_method_assignments_train.csv", index=False)
    pd.concat(coverage_frames, ignore_index=True).to_csv(output_dir / "test_coverage_curve.csv", index=False)

    print(f"Wrote consensus clustering outputs to {output_dir}")


if __name__ == "__main__":
    main()
