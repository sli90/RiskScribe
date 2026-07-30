#!/usr/bin/env python
"""Consensus clustering utilities for the offline framework bank."""

from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering
from sklearn.metrics import adjusted_rand_score

from .ltsim_inputs import load_inputs
from .metrics import (
    BOOTSTRAP_FRACTION,
    BOOTSTRAP_RUNS,
    COVERAGE_CURVE_PERCENTILES,
    JACCARD_PROVISIONAL_THRESHOLD,
    JACCARD_STABLE_THRESHOLD,
    K_VALUES,
    RANDOM_SEED,
    TAU_PAIRWISE_PERCENTILE,
    best_jaccard_against_bootstrap_cluster,
    cluster_stats,
    coassociation,
    kmedoids_best,
    run_member_methods,
    train_test_split_indices,
)

warnings.filterwarnings("ignore", message="Graph is not fully connected.*")


OUT_DIR = Path("outputs") / "consensus_clustering"
TYPE_AWARE_DISTANCE_CSV = Path("data") / "processed" / "ltsim_matrices" / "type_aware_ltsim_distance_matrix.csv"
FINALIZERS = ["agglomerative_average", "k_medoids"]


def load_type_aware_distance(doc_ids: list[str]) -> np.ndarray:
    matrix = pd.read_csv(TYPE_AWARE_DISTANCE_CSV, index_col=0)
    missing = [doc_id for doc_id in doc_ids if doc_id not in matrix.index or doc_id not in matrix.columns]
    if missing:
        raise ValueError(f"Missing document ids in type-aware LTSim matrix, e.g. {missing[:5]}")
    distance = matrix.loc[doc_ids, doc_ids].to_numpy(dtype=float)
    np.fill_diagonal(distance, 0.0)
    return distance


def consensus_from_member_labels(
    labels_by_method: dict[str, np.ndarray],
    k: int,
    finalizer: str,
) -> tuple[np.ndarray, np.ndarray]:
    coassoc = coassociation(labels_by_method)
    consensus_distance = 1.0 - coassoc
    np.fill_diagonal(consensus_distance, 0.0)
    if finalizer == "agglomerative_average":
        labels = AgglomerativeClustering(
            n_clusters=k,
            metric="precomputed",
            linkage="average",
        ).fit_predict(consensus_distance)
    elif finalizer == "k_medoids":
        labels, _, _, _ = kmedoids_best(consensus_distance, k)
    else:
        raise ValueError(f"Unknown finalizer: {finalizer}")
    return labels.astype(int), coassoc


def run_consensus(
    train_distance: np.ndarray,
    k: int,
    finalizer: str,
    spectral_seed: int,
) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    labels_by_method = run_member_methods(train_distance, k, spectral_seed)
    labels, coassoc = consensus_from_member_labels(labels_by_method, k, finalizer)
    return labels, coassoc, labels_by_method


def extract_medoids_from_original_d(
    full_distance: np.ndarray,
    train_idx: np.ndarray,
    train_labels: np.ndarray,
) -> dict[int, int]:
    medoids: dict[int, int] = {}
    for cluster_id in sorted(np.unique(train_labels).astype(int)):
        member_train_positions = np.where(train_labels == cluster_id)[0]
        member_global_idx = train_idx[member_train_positions]
        sub = full_distance[np.ix_(member_global_idx, member_global_idx)]
        medoids[cluster_id] = int(member_global_idx[int(np.argmin(sub.sum(axis=1)))])
    return medoids


def nearest_distance_metrics(
    full_distance: np.ndarray,
    train_idx: np.ndarray,
    test_idx: np.ndarray,
    medoid_global_idx: list[int],
    tau: float,
) -> tuple[dict[str, float], np.ndarray]:
    train_nearest = full_distance[np.ix_(train_idx, medoid_global_idx)].min(axis=1)
    test_nearest = full_distance[np.ix_(test_idx, medoid_global_idx)].min(axis=1)
    return (
        {
            "train_avg_nearest_medoid_distance": float(np.mean(train_nearest)),
            "train_median_nearest_medoid_distance": float(np.median(train_nearest)),
            "train_p90_nearest_medoid_distance": float(np.percentile(train_nearest, 90)),
            "test_coverage_at_tau_percent": float(np.mean(test_nearest <= tau) * 100.0),
        },
        test_nearest,
    )


def coverage_curve(
    finalizer: str,
    k: int,
    test_nearest: np.ndarray,
    thresholds: dict[int, float],
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "consensus_finalizer": finalizer,
                "k": k,
                "tau_percentile": percentile,
                "tau": tau,
                "test_coverage_percent": float(np.mean(test_nearest <= tau) * 100.0),
            }
            for percentile, tau in thresholds.items()
        ]
    )


def bootstrap_stability(
    train_distance: np.ndarray,
    k: int,
    finalizer: str,
    reference_labels: np.ndarray,
) -> tuple[dict[str, Any], pd.DataFrame]:
    finalizer_offset = 0 if finalizer == "agglomerative_average" else 50_000
    rng = np.random.default_rng(RANDOM_SEED + 10_000 + finalizer_offset + k)
    n_train = train_distance.shape[0]
    sample_size = int(round(BOOTSTRAP_FRACTION * n_train))
    ari_scores: list[float] = []
    jaccard_by_cluster: dict[int, list[float]] = {int(label): [] for label in np.unique(reference_labels)}
    full_members_by_cluster = {
        int(label): set(int(idx) for idx in np.where(reference_labels == label)[0])
        for label in np.unique(reference_labels)
    }

    for run_id in range(BOOTSTRAP_RUNS):
        sample_positions = np.sort(rng.choice(n_train, size=sample_size, replace=False))
        sub_distance = train_distance[np.ix_(sample_positions, sample_positions)]
        boot_labels, _, _ = run_consensus(
            sub_distance,
            k,
            finalizer,
            spectral_seed=int(rng.integers(0, 1_000_000)),
        )
        ari_scores.append(float(adjusted_rand_score(reference_labels[sample_positions], boot_labels)))
        for cluster_id, full_members in full_members_by_cluster.items():
            score = best_jaccard_against_bootstrap_cluster(full_members, sample_positions, boot_labels)
            if not np.isnan(score):
                jaccard_by_cluster[cluster_id].append(score)
        if (run_id + 1) % 20 == 0 or run_id + 1 == BOOTSTRAP_RUNS:
            print(f"{finalizer} k={k}: bootstrap {run_id + 1}/{BOOTSTRAP_RUNS}", flush=True)

    rows = []
    stable_count = 0
    provisional_count = 0
    dropped_count = 0
    for cluster_id, scores in jaccard_by_cluster.items():
        arr = np.asarray(scores, dtype=float)
        mean = float(np.mean(arr)) if len(arr) else float("nan")
        if mean > JACCARD_STABLE_THRESHOLD:
            tag = "confident"
            stable_count += 1
        elif mean >= JACCARD_PROVISIONAL_THRESHOLD:
            tag = "provisional"
            provisional_count += 1
        else:
            tag = "drop_or_merge"
            dropped_count += 1
        rows.append(
            {
                "consensus_finalizer": finalizer,
                "k": k,
                "cluster_id": cluster_id,
                "mean_jaccard": mean,
                "stable_jaccard_gt_0p75": bool(mean > JACCARD_STABLE_THRESHOLD),
                "stability_tag": tag,
            }
        )
    ari_arr = np.asarray(ari_scores, dtype=float)
    return (
        {
            "bootstrap_mean_ari": float(np.mean(ari_arr)),
            "bootstrap_std_ari": float(np.std(ari_arr, ddof=1)),
            "stable_prototypes_jaccard_gt_0p75": stable_count,
            "provisional_prototypes_jaccard_0p60_to_0p75": provisional_count,
            "drop_or_merge_prototypes_jaccard_lt_0p60": dropped_count,
        },
        pd.DataFrame(rows),
    )


def select_best_by_finalizer(metrics: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for finalizer, group in metrics.groupby("consensus_finalizer"):
        best = group.sort_values(
            [
                "stable_prototypes_jaccard_gt_0p75",
                "bootstrap_mean_ari",
                "test_coverage_at_tau_percent",
                "train_avg_nearest_medoid_distance",
            ],
            ascending=[False, False, False, True],
        ).head(1)
        rows.append(best)
    return pd.concat(rows, ignore_index=True)


def select_overall_best(metrics: pd.DataFrame) -> pd.DataFrame:
    return metrics.sort_values(
        [
            "stable_prototypes_jaccard_gt_0p75",
            "bootstrap_mean_ari",
            "test_coverage_at_tau_percent",
            "train_avg_nearest_medoid_distance",
        ],
        ascending=[False, False, False, True],
    ).head(1)
