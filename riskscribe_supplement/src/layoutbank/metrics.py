#!/usr/bin/env python
"""Evaluation metrics and clustering utilities for Phase 1."""

from __future__ import annotations

import argparse
import math
import os
import warnings
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, SpectralClustering
from sklearn.metrics import adjusted_rand_score

from . import clustering_methods as md_benchmark
from . import features as feature_run
from .ltsim_inputs import load_inputs

warnings.filterwarnings("ignore", message="Graph is not fully connected.*")


REPRESENTATION_CONFIGS = {
    "layout_only": {
        "label": "layout-only LTSim",
        "out_dir": Path("feature_type_matrix_results") / "riskscribe_layoutbank_protocol_level1_6_24",
        "distance_csv": (
            Path("feature_type_matrix_results")
            / "full_410_ltsim_level_one"
            / "layout_only_ltsim_distance_matrix.csv"
        ),
        "representation_note": "layout-only LTSim distance matrix.",
        "block_label_note": "all blocks are treated as `layout_block`, so only geometry drives LTSim.",
    },
    "type_aware": {
        "label": "type-aware LTSim",
        "out_dir": Path("feature_type_matrix_results") / "riskscribe_layoutbank_protocol_level1_typeaware_6_24",
        "distance_csv": (
            Path("feature_type_matrix_results")
            / "full_410_ltsim_level_one"
            / "type_aware_ltsim_distance_matrix.csv"
        ),
        "representation_note": "type-aware LTSim distance matrix.",
        "block_label_note": "blocks keep MinerU labels, so both geometry and block category drive LTSim.",
    },
}
OUT_DIR = REPRESENTATION_CONFIGS["layout_only"]["out_dir"]
CACHED_DISTANCE_CSV = REPRESENTATION_CONFIGS["layout_only"]["distance_csv"]
REPRESENTATION_LABEL = REPRESENTATION_CONFIGS["layout_only"]["label"]
REPRESENTATION_NOTE = REPRESENTATION_CONFIGS["layout_only"]["representation_note"]
BLOCK_LABEL_NOTE = REPRESENTATION_CONFIGS["layout_only"]["block_label_note"]

RANDOM_SEED = 24
TRAIN_FRACTION = 0.80
K_VALUES = [4, 5, 6, 7]
KMEDOIDS_SEEDS = [0, 13, 29, 47, 71, 101]
SPECTRAL_N_INIT = 50
BOOTSTRAP_RUNS = 100
BOOTSTRAP_FRACTION = 0.80
TAU_PAIRWISE_PERCENTILE = 25
COVERAGE_CURVE_PERCENTILES = [10, 15, 20, 25, 30, 35, 40]
JACCARD_STABLE_THRESHOLD = 0.75
JACCARD_PROVISIONAL_THRESHOLD = 0.60
PROFILE_TOP_N = 15


def load_distance(doc_ids: list[str]) -> np.ndarray:
    if not CACHED_DISTANCE_CSV.exists():
        raise FileNotFoundError(f"Missing cached LTSim matrix: {CACHED_DISTANCE_CSV}")
    matrix = pd.read_csv(CACHED_DISTANCE_CSV, index_col=0)
    missing = [doc_id for doc_id in doc_ids if doc_id not in matrix.index or doc_id not in matrix.columns]
    if missing:
        raise ValueError(f"Cached LTSim matrix is missing document ids, e.g. {missing[:5]}")
    distance = matrix.loc[doc_ids, doc_ids].to_numpy(dtype=float)
    np.fill_diagonal(distance, 0.0)
    return distance


def train_test_split_indices(n: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(RANDOM_SEED)
    shuffled = rng.permutation(n)
    train_size = int(round(TRAIN_FRACTION * n))
    train_idx = np.sort(shuffled[:train_size])
    test_idx = np.sort(shuffled[train_size:])
    return train_idx, test_idx


def kmedoids_best(distance: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray, float, int]:
    best_labels: np.ndarray | None = None
    best_medoids: np.ndarray | None = None
    best_cost = float("inf")
    best_seed = KMEDOIDS_SEEDS[0]
    for seed in KMEDOIDS_SEEDS:
        labels, medoids = md_benchmark.kmedoids_fit_precomputed(distance, k=k, seed=seed)
        cost = float(distance[:, medoids].min(axis=1).sum())
        if cost < best_cost:
            best_labels = labels.astype(int)
            best_medoids = medoids.astype(int)
            best_cost = cost
            best_seed = seed
    if best_labels is None or best_medoids is None:
        raise RuntimeError(f"K-Medoids failed for k={k}")
    return best_labels, best_medoids, best_cost, best_seed


def agglomerative_labels(distance: np.ndarray, k: int) -> np.ndarray:
    return AgglomerativeClustering(
        n_clusters=k,
        metric="precomputed",
        linkage="average",
    ).fit_predict(distance).astype(int)


def distance_to_affinity(distance: np.ndarray) -> np.ndarray:
    nonzero = distance[distance > 0]
    sigma = float(np.median(nonzero)) if len(nonzero) else 1.0
    sigma = max(sigma, 1e-6)
    affinity = np.exp(-(distance**2) / (2 * sigma**2))
    np.fill_diagonal(affinity, 1.0)
    return affinity


def spectral_labels(distance: np.ndarray, k: int, seed: int) -> np.ndarray:
    return SpectralClustering(
        n_clusters=k,
        affinity="precomputed",
        assign_labels="kmeans",
        n_init=SPECTRAL_N_INIT,
        random_state=seed,
    ).fit_predict(distance_to_affinity(distance)).astype(int)


def coassociation(labels_by_method: dict[str, np.ndarray]) -> np.ndarray:
    n = len(next(iter(labels_by_method.values())))
    matrix = np.zeros((n, n), dtype=float)
    for labels in labels_by_method.values():
        values = labels.astype(str)
        matrix += values[:, None] == values[None, :]
    matrix /= len(labels_by_method)
    np.fill_diagonal(matrix, 1.0)
    return matrix


def run_member_methods(distance: np.ndarray, k: int, spectral_seed: int) -> dict[str, np.ndarray]:
    return {
        "K-Medoids": kmedoids_best(distance, k)[0],
        "Agglomerative": agglomerative_labels(distance, k),
        "Spectral": spectral_labels(distance, k, spectral_seed),
    }


def consensus_labels_from_members(labels_by_method: dict[str, np.ndarray], k: int) -> tuple[np.ndarray, np.ndarray]:
    coassoc = coassociation(labels_by_method)
    consensus_distance = 1.0 - coassoc
    np.fill_diagonal(consensus_distance, 0.0)
    labels = AgglomerativeClustering(
        n_clusters=k,
        metric="precomputed",
        linkage="average",
    ).fit_predict(consensus_distance).astype(int)
    return labels, coassoc


def run_consensus(distance: np.ndarray, k: int, spectral_seed: int) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    labels_by_method = run_member_methods(distance, k, spectral_seed)
    labels, coassoc = consensus_labels_from_members(labels_by_method, k)
    return labels, coassoc, labels_by_method


def cluster_stats(labels: np.ndarray) -> dict[str, Any]:
    counts = pd.Series(labels.astype(int)).value_counts().sort_index()
    sizes = counts.to_numpy(dtype=float)
    probs = sizes / sizes.sum()
    balance = float(-np.sum(probs * np.log(probs)) / math.log(len(sizes))) if len(sizes) > 1 else 0.0
    return {
        "cluster_count": int(len(sizes)),
        "smallest_cluster": int(sizes.min()),
        "largest_cluster": int(sizes.max()),
        "largest_cluster_share": float(sizes.max() / len(labels)),
        "cluster_balance_entropy": balance,
        "cluster_sizes": "; ".join(f"{int(idx)}={int(size)}" for idx, size in counts.items()),
    }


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
) -> tuple[dict[str, float], np.ndarray, np.ndarray]:
    train_nearest = full_distance[np.ix_(train_idx, medoid_global_idx)].min(axis=1)
    test_nearest = full_distance[np.ix_(test_idx, medoid_global_idx)].min(axis=1)
    return (
        {
            "train_avg_nearest_medoid_distance": float(np.mean(train_nearest)),
            "train_median_nearest_medoid_distance": float(np.median(train_nearest)),
            "train_p90_nearest_medoid_distance": float(np.percentile(train_nearest, 90)),
            "test_coverage_at_tau_percent": float(np.mean(test_nearest <= tau) * 100.0),
        },
        train_nearest,
        test_nearest,
    )


def coverage_curve(test_nearest: np.ndarray, thresholds: dict[int, float], k: int) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "k": k,
                "tau_percentile": percentile,
                "tau": tau,
                "test_coverage_percent": float(np.mean(test_nearest <= tau) * 100.0),
            }
            for percentile, tau in thresholds.items()
        ]
    )


def best_jaccard_against_bootstrap_cluster(
    full_members: set[int],
    bootstrap_positions: np.ndarray,
    bootstrap_labels: np.ndarray,
) -> float:
    restricted_full = full_members.intersection(set(int(i) for i in bootstrap_positions))
    if not restricted_full:
        return float("nan")
    best = 0.0
    for label in np.unique(bootstrap_labels):
        boot_members = set(int(bootstrap_positions[pos]) for pos in np.where(bootstrap_labels == label)[0])
        union = restricted_full.union(boot_members)
        if union:
            best = max(best, len(restricted_full.intersection(boot_members)) / len(union))
    return float(best)


def bootstrap_stability(
    train_distance: np.ndarray,
    k: int,
    reference_labels: np.ndarray,
) -> tuple[dict[str, Any], pd.DataFrame]:
    rng = np.random.default_rng(RANDOM_SEED + 10_000 + k)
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
            spectral_seed=int(rng.integers(0, 1_000_000)),
        )
        ari_scores.append(float(adjusted_rand_score(reference_labels[sample_positions], boot_labels)))
        for cluster_id, full_members in full_members_by_cluster.items():
            score = best_jaccard_against_bootstrap_cluster(full_members, sample_positions, boot_labels)
            if not np.isnan(score):
                jaccard_by_cluster[cluster_id].append(score)
        if (run_id + 1) % 20 == 0 or run_id + 1 == BOOTSTRAP_RUNS:
            print(f"k={k}: bootstrap {run_id + 1}/{BOOTSTRAP_RUNS}", flush=True)

    jaccard_rows = []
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
        jaccard_rows.append(
            {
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
        pd.DataFrame(jaccard_rows),
    )


def select_k(metrics: pd.DataFrame) -> int:
    ranked = metrics.sort_values(
        [
            "stable_prototypes_jaccard_gt_0p75",
            "bootstrap_mean_ari",
            "test_coverage_at_tau_percent",
            "train_avg_nearest_medoid_distance",
        ],
        ascending=[False, False, False, True],
    )
    return int(ranked.iloc[0]["k"])


def binarize_features(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, float]]:
    binary_cols: dict[str, pd.Series] = {}
    cutoffs: dict[str, float] = {}
    for col in raw.columns:
        values = pd.to_numeric(raw[col], errors="coerce").fillna(0.0)
        if values.nunique(dropna=False) <= 1:
            continue
        cutoff = float(values.median())
        present = values > cutoff
        if present.mean() <= 0.0:
            continue
        binary_cols[col] = present.astype(int)
        cutoffs[col] = cutoff
    return pd.DataFrame(binary_cols, index=raw.index), cutoffs


def lift_profiles(
    space_name: str,
    raw: pd.DataFrame,
    doc_ids: list[str],
    train_idx: np.ndarray,
    labels: np.ndarray,
    medoids: dict[int, int],
) -> pd.DataFrame:
    binary, cutoffs = binarize_features(raw)
    rows: list[dict[str, Any]] = []
    corpus_frac = binary.mean(axis=0)
    for cluster_id in sorted(np.unique(labels).astype(int)):
        member_positions = np.where(labels == cluster_id)[0]
        member_global_idx = train_idx[member_positions]
        member_binary = binary.iloc[member_global_idx]
        cluster_frac = member_binary.mean(axis=0)
        lift = cluster_frac / corpus_frac.replace(0.0, np.nan)
        profile = (
            pd.DataFrame(
                {
                    "feature_name": binary.columns,
                    "cluster_fraction": cluster_frac.reindex(binary.columns).to_numpy(dtype=float),
                    "corpus_fraction": corpus_frac.reindex(binary.columns).to_numpy(dtype=float),
                    "lift": lift.reindex(binary.columns).to_numpy(dtype=float),
                }
            )
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
        )
        profile = profile[profile["cluster_fraction"] > 0.0].copy()
        profile = profile.sort_values(["lift", "cluster_fraction"], ascending=[False, False]).head(PROFILE_TOP_N)
        for rank, row in enumerate(profile.itertuples(index=False), start=1):
            rows.append(
                {
                    "feature_space": space_name,
                    "cluster_id": cluster_id,
                    "rank": rank,
                    "medoid_document_id": doc_ids[medoids[cluster_id]],
                    "feature_name": row.feature_name,
                    "cutoff_rule": f"value > corpus median ({cutoffs[row.feature_name]:.6g})",
                    "cluster_fraction": float(row.cluster_fraction),
                    "corpus_fraction": float(row.corpus_fraction),
                    "lift": float(row.lift),
                }
            )
    return pd.DataFrame(rows)
