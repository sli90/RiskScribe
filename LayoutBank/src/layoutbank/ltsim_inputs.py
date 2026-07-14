#!/usr/bin/env python
"""Input loading and prototype helpers for LTSim-based layout clustering."""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from sklearn.metrics import adjusted_rand_score

from . import clustering_methods as md_benchmark


DOC_CSV = Path("mineru_layout_document_features_410.csv")
BLOCK_CSV = Path("mineru_layout_block_positions_410.csv")
FEATURE_INVENTORY_CSV = (
    Path("feature_type_matrix_results")
    / "full_410_level1_level2_feature_clustering"
    / "feature_space_inventory.csv"
)
CACHED_LTSIM_DIR = Path("feature_type_matrix_results") / "full_410_ltsim_level_one"
CACHED_DISTANCE_CSV = CACHED_LTSIM_DIR / "layout_only_ltsim_distance_matrix.csv"
OUT_DIR = Path("feature_type_matrix_results") / "ltsim_layout_only_kmedoids_prototypes_6_23"
LTSIM_ROOT = Path("official_ltsim")

K_VALUES = [4, 5, 6]
BASE_SEEDS = [0, 13, 29, 47, 71, 101]
BOOTSTRAP_RUNS = 100
BOOTSTRAP_FRAC = 0.80
BOOTSTRAP_SEED = 0
JACCARD_STABLE_THRESHOLD = 0.75
JACCARD_MODERATE_THRESHOLD = 0.60
TAU_PAIRWISE_PERCENTILE = 25
COVERAGE_CURVE_PERCENTILES = [1, 2, 5, 10, 15, 20, 25]


def load_inputs() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    doc_df = pd.read_csv(DOC_CSV)
    block_df = pd.read_csv(BLOCK_CSV)
    doc_df = doc_df[doc_df["document_id"].notna() & doc_df["major_block_count"].notna()].copy()
    block_df = block_df[block_df["document_id"].notna()].copy()
    doc_df["document_id"] = doc_df["document_id"].astype(str)
    block_df["document_id"] = block_df["document_id"].astype(str)
    block_df = block_df[block_df["document_id"].isin(set(doc_df["document_id"]))].copy()
    doc_ids = doc_df["document_id"].astype(str).tolist()
    return doc_df.reset_index(drop=True), block_df.reset_index(drop=True), doc_ids


def compute_layout_only_ltsim(block_df: pd.DataFrame, doc_ids: list[str]) -> np.ndarray:
    compute_lt_sim = md_benchmark.load_official_ltsim(LTSIM_ROOT)
    annotated = md_benchmark.annotate_blocks(block_df)
    annotated["layout_only_category"] = "layout_block"
    layouts, _ = md_benchmark.make_official_layouts(annotated, doc_ids, "layout_only_category")
    n_docs = len(doc_ids)
    similarity = np.eye(n_docs, dtype=float)
    total_pairs = n_docs * (n_docs - 1) // 2
    completed = 0
    for i in range(n_docs):
        for j in range(i + 1, n_docs):
            score = float(
                compute_lt_sim(
                    layouts[doc_ids[i]],
                    layouts[doc_ids[j]],
                    positional_weight=1.0,
                    g_iou=True,
                )
            )
            score = max(0.0, min(1.0, score))
            similarity[i, j] = score
            similarity[j, i] = score
            completed += 1
            if completed % 5000 == 0 or completed == total_pairs:
                print(f"Computed {completed}/{total_pairs} layout-only LTSim pairs", flush=True)
    distance = 1.0 - similarity
    np.fill_diagonal(distance, 0.0)
    return distance


def load_or_compute_distance(block_df: pd.DataFrame, doc_ids: list[str]) -> tuple[np.ndarray, str]:
    if CACHED_DISTANCE_CSV.exists():
        cached = pd.read_csv(CACHED_DISTANCE_CSV, index_col=0)
        missing = [doc_id for doc_id in doc_ids if doc_id not in cached.index or doc_id not in cached.columns]
        if not missing:
            distance = cached.loc[doc_ids, doc_ids].to_numpy(dtype=float)
            np.fill_diagonal(distance, 0.0)
            return distance, str(CACHED_DISTANCE_CSV)
    distance = compute_layout_only_ltsim(block_df, doc_ids)
    return distance, "computed_in_this_run"


def kmedoids_best(distance: np.ndarray, k: int, seeds: list[int]) -> tuple[np.ndarray, np.ndarray, float, int]:
    best_labels: np.ndarray | None = None
    best_medoids: np.ndarray | None = None
    best_cost = float("inf")
    best_seed = seeds[0]
    for seed in seeds:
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


def label_stats(labels: np.ndarray) -> dict[str, Any]:
    values = pd.Series(labels.astype(int))
    counts = values.value_counts().sort_index()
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


def nearest_medoid_summary(distance: np.ndarray, medoids: np.ndarray, tau: float) -> tuple[dict[str, float], np.ndarray]:
    nearest = distance[:, medoids].min(axis=1)
    summary = {
        "avg_nearest_medoid_distance": float(np.mean(nearest)),
        "median_nearest_medoid_distance": float(np.median(nearest)),
        "p75_nearest_medoid_distance": float(np.percentile(nearest, 75)),
        "p90_nearest_medoid_distance": float(np.percentile(nearest, 90)),
        "max_nearest_medoid_distance": float(np.max(nearest)),
        "coverage_at_tau": float(np.mean(nearest <= tau)),
    }
    return summary, nearest


def coverage_curve(nearest: np.ndarray, thresholds: dict[int, float], k: int) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "k": k,
                "pairwise_distance_percentile": percentile,
                "tau": threshold,
                "coverage": float(np.mean(nearest <= threshold)),
            }
            for percentile, threshold in thresholds.items()
        ]
    )


def best_jaccard_against_bootstrap_cluster(
    full_members: set[int],
    bootstrap_indices: np.ndarray,
    bootstrap_labels: np.ndarray,
) -> float:
    restricted_full = full_members.intersection(set(int(i) for i in bootstrap_indices))
    if not restricted_full:
        return float("nan")
    best = 0.0
    for label in np.unique(bootstrap_labels):
        boot_members = set(int(bootstrap_indices[pos]) for pos in np.where(bootstrap_labels == label)[0])
        union = restricted_full.union(boot_members)
        if not union:
            continue
        score = len(restricted_full.intersection(boot_members)) / len(union)
        best = max(best, score)
    return float(best)


def bootstrap_stability(
    distance: np.ndarray,
    k: int,
    base_labels: np.ndarray,
    runs: int = BOOTSTRAP_RUNS,
    frac: float = BOOTSTRAP_FRAC,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[dict[str, Any], pd.DataFrame]:
    rng = np.random.default_rng(seed)
    n = distance.shape[0]
    sample_size = int(round(frac * n))
    ari_scores: list[float] = []
    jaccard_by_cluster: dict[int, list[float]] = {int(label): [] for label in np.unique(base_labels)}
    full_members_by_cluster = {
        int(label): set(int(idx) for idx in np.where(base_labels == label)[0])
        for label in np.unique(base_labels)
    }

    for run_id in range(runs):
        idx = np.sort(rng.choice(n, size=sample_size, replace=False))
        sub_distance = distance[np.ix_(idx, idx)]
        sub_labels, _, _, _ = kmedoids_best(sub_distance, k, [int(rng.integers(0, 1_000_000))])
        ari_scores.append(float(adjusted_rand_score(base_labels[idx], sub_labels)))
        for cluster_id, full_members in full_members_by_cluster.items():
            score = best_jaccard_against_bootstrap_cluster(full_members, idx, sub_labels)
            if not np.isnan(score):
                jaccard_by_cluster[cluster_id].append(score)
        if (run_id + 1) % 25 == 0 or run_id + 1 == runs:
            print(f"k={k}: bootstrap {run_id + 1}/{runs}", flush=True)

    rows = []
    stable_count = 0
    moderate_count = 0
    for cluster_id, scores in jaccard_by_cluster.items():
        arr = np.asarray(scores, dtype=float)
        mean = float(np.mean(arr)) if len(arr) else float("nan")
        if mean >= JACCARD_STABLE_THRESHOLD:
            stable_count += 1
        if mean >= JACCARD_MODERATE_THRESHOLD:
            moderate_count += 1
        rows.append(
            {
                "k": k,
                "cluster_id": cluster_id,
                "mean_jaccard": mean,
                "std_jaccard": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
                "bootstrap_runs_with_cluster_overlap": int(len(arr)),
                "stable_jaccard_gt_0p75": bool(mean >= JACCARD_STABLE_THRESHOLD),
                "moderate_jaccard_gt_0p60": bool(mean >= JACCARD_MODERATE_THRESHOLD),
            }
        )

    ari_arr = np.asarray(ari_scores, dtype=float)
    summary = {
        "bootstrap_runs": runs,
        "bootstrap_fraction": frac,
        "bootstrap_mean_ari": float(np.mean(ari_arr)),
        "bootstrap_std_ari": float(np.std(ari_arr, ddof=1)) if len(ari_arr) > 1 else 0.0,
        "stable_prototypes_jaccard_gt_0p75": stable_count,
        "moderate_prototypes_jaccard_gt_0p60": moderate_count,
    }
    return summary, pd.DataFrame(rows)


def medoid_rows(
    distance: np.ndarray,
    doc_ids: list[str],
    labels: np.ndarray,
    medoids: np.ndarray,
    jaccard_df: pd.DataFrame,
    k: int,
) -> list[dict[str, Any]]:
    rows = []
    jaccard_by_cluster = jaccard_df.set_index("cluster_id").to_dict(orient="index")
    for cluster_id in sorted(np.unique(labels).astype(int)):
        members = np.where(labels == cluster_id)[0]
        medoid_index = int(medoids[cluster_id])
        cluster_distances = distance[members, medoid_index]
        jaccard = jaccard_by_cluster.get(cluster_id, {})
        rows.append(
            {
                "k": k,
                "cluster_id": cluster_id,
                "medoid_index": medoid_index,
                "medoid_document_id": doc_ids[medoid_index],
                "cluster_size": int(len(members)),
                "avg_distance_to_cluster_medoid": float(np.mean(cluster_distances)),
                "median_distance_to_cluster_medoid": float(np.median(cluster_distances)),
                "p90_distance_to_cluster_medoid": float(np.percentile(cluster_distances, 90)),
                "mean_jaccard": jaccard.get("mean_jaccard", float("nan")),
                "stable_jaccard_gt_0p75": jaccard.get("stable_jaccard_gt_0p75", False),
            }
        )
    return rows


def write_feature_schema_files() -> pd.DataFrame:
    inventory = pd.read_csv(FEATURE_INVENTORY_CSV)
    schema_map = {
        "full_279_layout": "full_279_layout_214",
        "reduced_36_layout": "reduced_36_layout_23",
    }
    rows = []
    for feature_space, output_name in schema_map.items():
        subset = inventory[inventory["feature_space"].eq(feature_space)].copy()
        subset.to_csv(OUT_DIR / f"{output_name}_features.csv", index=False)
        rows.append(
            {
                "requested_schema": output_name,
                "source_feature_space": feature_space,
                "feature_count": int(len(subset)),
                "role_in_this_run": (
                    "Layout feature schema referenced for Level 1. The clustering representation is "
                    "the layout-only LTSim distance matrix built from the raw block layouts underlying these features."
                ),
            }
        )
    summary = pd.DataFrame(rows)
    summary.to_csv(OUT_DIR / "requested_layout_feature_schemas.csv", index=False)
    return summary
