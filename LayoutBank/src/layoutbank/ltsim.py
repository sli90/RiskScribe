#!/usr/bin/env python
"""LTSim matrix construction for MinerU layout blocks."""

from __future__ import annotations

import math
import os
import warnings
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, SpectralClustering
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score, silhouette_score

from . import clustering_methods as md_benchmark

warnings.filterwarnings("ignore", message="Graph is not fully connected.*")


DOC_CSV = Path("mineru_layout_document_features_410.csv")
BLOCK_CSV = Path("mineru_layout_block_positions_410.csv")
OUT_DIR = Path("feature_type_matrix_results") / "full_410_ltsim_level_one"
LTSIM_ROOT = Path("official_ltsim")

K_VALUES = [5, 6]
SEEDS = [13, 29, 47, 71, 101]
TYPE_AWARE_POSITIONAL_WEIGHT = 0.05
LAYOUT_ONLY_POSITIONAL_WEIGHT = 1.0
SPECTRAL_SIGMA_SCALE = 1.0
AGGLOMERATIVE_LINKAGE = "average"


def encode(labels: np.ndarray) -> np.ndarray:
    return pd.factorize(pd.Series(labels).astype(str), sort=True)[0]


def safe_silhouette(distance: np.ndarray, labels: np.ndarray) -> float:
    encoded = encode(labels)
    if len(set(encoded)) < 2 or len(set(encoded)) >= len(encoded):
        return float("nan")
    return float(silhouette_score(distance, encoded, metric="precomputed"))


def label_stats(labels: np.ndarray) -> dict[str, Any]:
    labels = np.asarray(labels).astype(str)
    counts = pd.Series(labels).value_counts()
    sizes = counts.to_numpy(dtype=float)
    probs = sizes / sizes.sum()
    balance = float(-np.sum(probs * np.log(probs)) / math.log(len(sizes))) if len(sizes) > 1 else 0.0
    return {
        "cluster_count": int(len(sizes)),
        "smallest_cluster": int(sizes.min()) if len(sizes) else 0,
        "largest_cluster": int(sizes.max()) if len(sizes) else 0,
        "largest_cluster_share": float(sizes.max() / len(labels)) if len(sizes) else float("nan"),
        "cluster_balance_entropy": balance,
        "cluster_size_range": f"{int(sizes.min())}-{int(sizes.max())}" if len(sizes) else "",
    }


def distance_to_similarity(distance: np.ndarray, sigma_scale: float = SPECTRAL_SIGMA_SCALE) -> np.ndarray:
    nonzero = distance[distance > 0]
    sigma = float(np.median(nonzero)) if len(nonzero) else 1.0
    sigma = max(sigma * sigma_scale, 1e-6)
    sim = np.exp(-(distance**2) / (2 * sigma**2))
    np.fill_diagonal(sim, 1.0)
    return sim


def mean_pairwise_ari(label_runs: list[np.ndarray]) -> float:
    scores: list[float] = []
    for i in range(len(label_runs)):
        for j in range(i + 1, len(label_runs)):
            scores.append(adjusted_rand_score(label_runs[i].astype(str), label_runs[j].astype(str)))
    return float(np.mean(scores)) if scores else 1.0


def mean_pairwise_nmi(label_runs: list[np.ndarray]) -> float:
    scores: list[float] = []
    for i in range(len(label_runs)):
        for j in range(i + 1, len(label_runs)):
            scores.append(normalized_mutual_info_score(label_runs[i].astype(str), label_runs[j].astype(str)))
    return float(np.mean(scores)) if scores else 1.0


def kmedoids_best(distance: np.ndarray, k: int) -> tuple[np.ndarray, float, float, float]:
    best_labels: np.ndarray | None = None
    best_cost = float("inf")
    runs = []
    for seed in SEEDS:
        labels, medoids = md_benchmark.kmedoids_fit_precomputed(distance, k=k, seed=seed)
        labels = labels.astype(str)
        runs.append(labels)
        cost = float(distance[:, medoids].min(axis=1).sum())
        if cost < best_cost:
            best_cost = cost
            best_labels = labels
    if best_labels is None:
        raise RuntimeError("K-Medoids failed")
    return best_labels, best_cost, mean_pairwise_ari(runs), mean_pairwise_nmi(runs)


def spectral_best(distance: np.ndarray, k: int) -> tuple[np.ndarray, float, float]:
    affinity = distance_to_similarity(distance)
    best_labels: np.ndarray | None = None
    best_sil = -float("inf")
    runs = []
    for seed in SEEDS:
        labels = SpectralClustering(
            n_clusters=k,
            affinity="precomputed",
            assign_labels="kmeans",
            n_init=50,
            random_state=seed,
        ).fit_predict(affinity).astype(str)
        runs.append(labels)
        sil = safe_silhouette(distance, labels)
        if sil > best_sil:
            best_sil = sil
            best_labels = labels
    if best_labels is None:
        raise RuntimeError("Spectral clustering failed")
    return best_labels, mean_pairwise_ari(runs), mean_pairwise_nmi(runs)


def coassociation(labels_by_method: dict[str, np.ndarray]) -> np.ndarray:
    n = len(next(iter(labels_by_method.values())))
    out = np.zeros((n, n), dtype=float)
    for labels in labels_by_method.values():
        values = labels.astype(str)
        out += values[:, None] == values[None, :]
    out /= len(labels_by_method)
    np.fill_diagonal(out, 1.0)
    return out


def pac_score(coassoc: np.ndarray, lower: float = 0.1, upper: float = 0.9) -> float:
    values = coassoc[np.triu_indices_from(coassoc, k=1)]
    return float(((values > lower) & (values < upper)).mean())


def coassociation_contrast(coassoc: np.ndarray, labels: np.ndarray) -> dict[str, float]:
    labels = labels.astype(str)
    same = labels[:, None] == labels[None, :]
    tri = np.triu_indices_from(coassoc, k=1)
    same_values = coassoc[tri][same[tri]]
    other_values = coassoc[tri][~same[tri]]
    within = float(np.mean(same_values)) if len(same_values) else float("nan")
    between = float(np.mean(other_values)) if len(other_values) else float("nan")
    return {
        "mean_coassociation_within_final": within,
        "mean_coassociation_between_final": between,
        "coassociation_contrast": within - between,
    }


def load_inputs() -> tuple[pd.DataFrame, pd.DataFrame]:
    doc_df = pd.read_csv(DOC_CSV)
    block_df = pd.read_csv(BLOCK_CSV)
    doc_df = doc_df[doc_df["document_id"].notna() & doc_df["major_block_count"].notna()].copy()
    block_df = block_df[block_df["document_id"].notna()].copy()
    doc_df["document_id"] = doc_df["document_id"].astype(str)
    block_df["document_id"] = block_df["document_id"].astype(str)
    block_df = block_df[block_df["document_id"].isin(set(doc_df["document_id"]))].copy()
    return doc_df.reset_index(drop=True), block_df.reset_index(drop=True)


def compute_ltsim_distance_with_progress(
    block_df: pd.DataFrame,
    doc_ids: list[str],
    category_column: str,
    positional_weight: float,
    output_prefix: str,
) -> tuple[np.ndarray, np.ndarray, dict[str, int]]:
    distance_path = OUT_DIR / f"{output_prefix}_distance_matrix.csv"
    similarity_path = OUT_DIR / f"{output_prefix}_similarity_matrix.csv"
    category_path = OUT_DIR / f"{output_prefix}_category_map.csv"
    if distance_path.exists() and similarity_path.exists() and category_path.exists():
        distance_df = pd.read_csv(distance_path, index_col=0)
        similarity_df = pd.read_csv(similarity_path, index_col=0)
        distance = distance_df.loc[doc_ids, doc_ids].to_numpy(dtype=float)
        similarity = similarity_df.loc[doc_ids, doc_ids].to_numpy(dtype=float)
        category_map_df = pd.read_csv(category_path)
        category_map = dict(zip(category_map_df["category"].astype(str), category_map_df["category_id"].astype(int)))
        return distance, similarity, category_map

    compute_lt_sim = md_benchmark.load_official_ltsim(LTSIM_ROOT)
    layouts, category_map = md_benchmark.make_official_layouts(block_df, doc_ids, category_column)
    n = len(doc_ids)
    similarity = np.eye(n, dtype=float)
    total_pairs = n * (n - 1) // 2
    completed = 0
    for i in range(n):
        for j in range(i + 1, n):
            score = float(
                compute_lt_sim(
                    layouts[doc_ids[i]],
                    layouts[doc_ids[j]],
                    positional_weight=positional_weight,
                    g_iou=True,
                )
            )
            score = max(0.0, min(1.0, score))
            similarity[i, j] = score
            similarity[j, i] = score
            completed += 1
            if completed % 5000 == 0 or completed == total_pairs:
                print(f"{output_prefix}: computed {completed}/{total_pairs} LTSim pairs", flush=True)
    distance = 1.0 - similarity
    np.fill_diagonal(distance, 0.0)
    pd.DataFrame(distance, index=doc_ids, columns=doc_ids).to_csv(distance_path)
    pd.DataFrame(similarity, index=doc_ids, columns=doc_ids).to_csv(similarity_path)
    pd.DataFrame(
        [{"category": category, "category_id": category_id} for category, category_id in category_map.items()]
    ).to_csv(category_path, index=False)
    return distance, similarity, category_map


def build_ltsim_spaces(doc_df: pd.DataFrame, block_df: pd.DataFrame) -> tuple[dict[str, dict[str, Any]], pd.DataFrame]:
    doc_ids = doc_df["document_id"].astype(str).tolist()
    annotated = md_benchmark.annotate_blocks(block_df)
    annotated["layout_only_category"] = "layout_block"

    spaces: dict[str, dict[str, Any]] = {}
    metadata_rows = []
    for name, category_column, positional_weight, description in [
        (
            "type_aware_ltsim",
            "type",
            TYPE_AWARE_POSITIONAL_WEIGHT,
            "Official LTSim using original MinerU block type labels.",
        ),
        (
            "layout_only_ltsim",
            "layout_only_category",
            LAYOUT_ONLY_POSITIONAL_WEIGHT,
            "Official LTSim with all blocks assigned one label, so only layout geometry drives similarity.",
        ),
    ]:
        print(f"Computing/loading {name}...", flush=True)
        distance, similarity, category_map = compute_ltsim_distance_with_progress(
            annotated,
            doc_ids,
            category_column,
            positional_weight,
            name,
        )
        spaces[name] = {
            "distance": distance,
            "similarity": similarity,
            "category_column": category_column,
            "category_count": len(category_map),
            "positional_weight": positional_weight,
            "description": description,
        }
        metadata_rows.append(
            {
                "ltsim_space": name,
                "n": len(doc_ids),
                "category_column": category_column,
                "category_count": len(category_map),
                "positional_weight": positional_weight,
                "description": description,
            }
        )
    return spaces, pd.DataFrame(metadata_rows)


def run_methods(spaces: dict[str, dict[str, Any]]) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, np.ndarray]]:
    rows: list[dict[str, Any]] = []
    assignments: dict[str, np.ndarray] = {}
    for space_name, info in spaces.items():
        distance = info["distance"]
        for k in K_VALUES:
            print(f"Running K-Medoids on {space_name} k={k}", flush=True)
            km_labels, km_cost, km_ari, km_nmi = kmedoids_best(distance, k)
            cid = f"k_medoids__{space_name}__k{k}"
            assignments[cid] = km_labels
            rows.append(
                {
                    "candidate_id": cid,
                    "method": "K-Medoids",
                    "ltsim_space": space_name,
                    "k": k,
                    "n": len(km_labels),
                    "method_silhouette": safe_silhouette(distance, km_labels),
                    "optimization_cost": km_cost,
                    "stability_ari": km_ari,
                    "stability_nmi": km_nmi,
                    **label_stats(km_labels),
                }
            )

            print(f"Running Agglomerative on {space_name} k={k}", flush=True)
            agg_labels = AgglomerativeClustering(
                n_clusters=k,
                metric="precomputed",
                linkage=AGGLOMERATIVE_LINKAGE,
            ).fit_predict(distance).astype(str)
            cid = f"agglomerative__{space_name}__k{k}"
            assignments[cid] = agg_labels
            rows.append(
                {
                    "candidate_id": cid,
                    "method": "Agglomerative",
                    "ltsim_space": space_name,
                    "k": k,
                    "n": len(agg_labels),
                    "method_silhouette": safe_silhouette(distance, agg_labels),
                    "optimization_cost": np.nan,
                    "stability_ari": 1.0,
                    "stability_nmi": 1.0,
                    **label_stats(agg_labels),
                }
            )

            print(f"Running Spectral on {space_name} k={k}", flush=True)
            spectral_labels, spectral_ari, spectral_nmi = spectral_best(distance, k)
            cid = f"spectral__{space_name}__k{k}"
            assignments[cid] = spectral_labels
            rows.append(
                {
                    "candidate_id": cid,
                    "method": "Spectral",
                    "ltsim_space": space_name,
                    "k": k,
                    "n": len(spectral_labels),
                    "method_silhouette": safe_silhouette(distance, spectral_labels),
                    "optimization_cost": np.nan,
                    "stability_ari": spectral_ari,
                    "stability_nmi": spectral_nmi,
                    **label_stats(spectral_labels),
                }
            )
    return pd.DataFrame(rows), pd.DataFrame(assignments), assignments


def run_three_method_consensus(
    spaces: dict[str, dict[str, Any]],
    assignments: dict[str, np.ndarray],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows: list[dict[str, Any]] = []
    assignment_cols: dict[str, np.ndarray] = {}
    for space_name in spaces:
        for k in K_VALUES:
            member_keys = {
                method: candidate_id
                for method, candidate_id in {
                    "K-Medoids": f"k_medoids__{space_name}__k{k}",
                    "Agglomerative": f"agglomerative__{space_name}__k{k}",
                    "Spectral": f"spectral__{space_name}__k{k}",
                }.items()
            }
            labels_by_method = {method: assignments[candidate_id] for method, candidate_id in member_keys.items()}
            coassoc = coassociation(labels_by_method)
            consensus_distance = 1.0 - coassoc
            consensus_labels, cost, stability_ari, stability_nmi = kmedoids_best(consensus_distance, k)
            col = f"three_method_consensus__{space_name}__k{k}"
            assignment_cols[col] = consensus_labels
            rows.append(
                {
                    "consensus_id": col,
                    "ltsim_space": space_name,
                    "k": k,
                    "n": len(consensus_labels),
                    "member_methods": "K-Medoids + Agglomerative + Spectral",
                    "consensus_silhouette": safe_silhouette(consensus_distance, consensus_labels),
                    "pac_0p1_0p9": pac_score(coassoc),
                    "mean_ari_to_members": float(
                        np.mean(
                            [
                                adjusted_rand_score(consensus_labels, member_labels)
                                for member_labels in labels_by_method.values()
                            ]
                        )
                    ),
                    "mean_nmi_to_members": float(
                        np.mean(
                            [
                                normalized_mutual_info_score(consensus_labels, member_labels)
                                for member_labels in labels_by_method.values()
                            ]
                        )
                    ),
                    "consensus_optimization_cost": cost,
                    "consensus_stability_ari": stability_ari,
                    "consensus_stability_nmi": stability_nmi,
                    **coassociation_contrast(coassoc, consensus_labels),
                    **label_stats(consensus_labels),
                }
            )
            pd.DataFrame(coassoc).to_csv(OUT_DIR / f"{col}_coassociation_matrix.csv", index=False)
    return pd.DataFrame(rows), pd.DataFrame(assignment_cols)
