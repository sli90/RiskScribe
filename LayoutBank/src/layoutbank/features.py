#!/usr/bin/env python
"""Fixed-length feature construction for the offline framework bank."""

from __future__ import annotations

import math
import os
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, KMeans, SpectralClustering
from sklearn.decomposition import PCA
from sklearn.metrics import (
    adjusted_rand_score,
    calinski_harabasz_score,
    davies_bouldin_score,
    normalized_mutual_info_score,
    pairwise_distances,
    silhouette_score,
)
from sklearn.preprocessing import StandardScaler

from . import clustering_methods as md_benchmark
from . import feature_builders as full_probe
from .feature_schema import (
    CURATED_COMPOSITION_FEATURES,
    CURATED_LAYOUT_FEATURES,
)
from .cluster_tendency import hopkins_statistics

warnings.filterwarnings("ignore", message="KMeans is known to have a memory leak on Windows with MKL.*")
warnings.simplefilter("ignore", pd.errors.PerformanceWarning)


DOC_CSV = Path("mineru_layout_document_features_410.csv")
BLOCK_CSV = Path("mineru_layout_block_positions_410.csv")
FULL_SCHEMA_CSV = (
    Path("feature_type_matrix_results")
    / "layout_composition_feature_probe"
    / "selected_groups_combined_features.csv"
)
FULL_INVENTORY_CSV = (
    Path("feature_type_matrix_results")
    / "layout_composition_feature_probe"
    / "feature_inventory_categorized.csv"
)
OUT_DIR = Path("feature_type_matrix_results") / "full_410_level1_level2_feature_clustering"

LEVEL1_K_VALUES = [5, 6]
LEVEL2_K_VALUES = [2, 3]
GAP_K_VALUES = list(range(1, 11))
SEEDS = [13, 29, 47, 71, 101]
SPECTRAL_SIGMA_SCALE = 1.0
HOPKINS_RUNS = 100
GAP_REFERENCES = 25
KMEANS_N_INIT_REAL = 20
KMEANS_N_INIT_REF = 5


@dataclass(frozen=True)
class FeatureSpace:
    name: str
    source_schema: str
    feature_family: str
    columns: list[str]
    raw: pd.DataFrame
    scaled: np.ndarray
    distance: np.ndarray


def safe_slug(value: str) -> str:
    value = value.lower().replace("+", "plus")
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_")


def encode(labels: np.ndarray) -> np.ndarray:
    return pd.factorize(pd.Series(labels).astype(str), sort=True)[0]


def safe_silhouette_distance(distance: np.ndarray, labels: np.ndarray) -> float:
    encoded = encode(labels)
    if len(set(encoded)) < 2 or len(set(encoded)) >= len(encoded):
        return float("nan")
    return float(silhouette_score(distance, encoded, metric="precomputed"))


def safe_vector_metrics(x: np.ndarray, labels: np.ndarray) -> dict[str, float]:
    encoded = encode(labels)
    if len(set(encoded)) < 2 or len(set(encoded)) >= len(encoded):
        return {
            "feature_silhouette": float("nan"),
            "davies_bouldin": float("nan"),
            "calinski_harabasz": float("nan"),
        }
    return {
        "feature_silhouette": float(silhouette_score(x, encoded)),
        "davies_bouldin": float(davies_bouldin_score(x, encoded)),
        "calinski_harabasz": float(calinski_harabasz_score(x, encoded)),
    }


def cluster_stats(labels: np.ndarray) -> dict[str, Any]:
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
    if len(label_runs) < 2:
        return 1.0
    scores = []
    for i in range(len(label_runs)):
        for j in range(i + 1, len(label_runs)):
            scores.append(adjusted_rand_score(label_runs[i].astype(str), label_runs[j].astype(str)))
    return float(np.mean(scores)) if scores else 1.0


def mean_pairwise_nmi(label_runs: list[np.ndarray]) -> float:
    if len(label_runs) < 2:
        return 1.0
    scores = []
    for i in range(len(label_runs)):
        for j in range(i + 1, len(label_runs)):
            scores.append(normalized_mutual_info_score(label_runs[i].astype(str), label_runs[j].astype(str)))
    return float(np.mean(scores)) if scores else 1.0


def kmedoids_best(distance: np.ndarray, k: int) -> tuple[np.ndarray, float, float, float]:
    best_labels: np.ndarray | None = None
    best_cost = float("inf")
    runs: list[np.ndarray] = []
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


def agglomerative_labels(distance: np.ndarray, k: int) -> np.ndarray:
    return AgglomerativeClustering(n_clusters=k, metric="precomputed", linkage="average").fit_predict(distance).astype(str)


def spectral_best(distance: np.ndarray, k: int) -> tuple[np.ndarray, float, float]:
    affinity = distance_to_similarity(distance)
    runs = []
    best_labels: np.ndarray | None = None
    best_silhouette = -float("inf")
    for seed in SEEDS:
        labels = SpectralClustering(
            n_clusters=k,
            affinity="precomputed",
            assign_labels="kmeans",
            n_init=50,
            random_state=seed,
        ).fit_predict(affinity).astype(str)
        runs.append(labels)
        score = safe_silhouette_distance(distance, labels)
        if score > best_silhouette:
            best_silhouette = score
            best_labels = labels
    if best_labels is None:
        raise RuntimeError("Spectral clustering failed")
    return best_labels, mean_pairwise_ari(runs), mean_pairwise_nmi(runs)


def coassociation(labels_by_member: dict[str, np.ndarray], weights: dict[str, float] | None = None) -> np.ndarray:
    n = len(next(iter(labels_by_member.values())))
    numerator = np.zeros((n, n), dtype=float)
    denominator = 0.0
    for name, labels in labels_by_member.items():
        weight = 1.0 if weights is None else float(weights.get(name, 0.0))
        if weight <= 0:
            continue
        values = labels.astype(str)
        numerator += weight * (values[:, None] == values[None, :])
        denominator += weight
    matrix = numerator / max(denominator, 1e-12)
    np.fill_diagonal(matrix, 1.0)
    return matrix


def pac_score(coassoc: np.ndarray, lower: float = 0.1, upper: float = 0.9) -> float:
    upper_triangle = coassoc[np.triu_indices_from(coassoc, k=1)]
    ambiguous = (upper_triangle > lower) & (upper_triangle < upper)
    return float(ambiguous.mean())


def coassociation_separation(coassoc: np.ndarray, labels: np.ndarray) -> dict[str, float]:
    labels = labels.astype(str)
    same = labels[:, None] == labels[None, :]
    tri = np.triu_indices_from(coassoc, k=1)
    same_vals = coassoc[tri][same[tri]]
    other_vals = coassoc[tri][~same[tri]]
    within = float(np.mean(same_vals)) if len(same_vals) else float("nan")
    between = float(np.mean(other_vals)) if len(other_vals) else float("nan")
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


def previous_full_schema() -> tuple[list[str], dict[str, str]]:
    schema = pd.read_csv(FULL_SCHEMA_CSV, nrows=1)
    feature_cols = [col for col in schema.columns if col not in {"user_selected_cluster", "document_id"}]
    inventory = pd.read_csv(FULL_INVENTORY_CSV)
    used = inventory[inventory["used_in_combined_silhouette"].astype(str).str.lower().eq("true")].copy()
    category_by_col = dict(zip(used["feature_name"].astype(str), used["feature_category"].astype(str)))
    missing_category = [col for col in feature_cols if col not in category_by_col]
    if missing_category:
        raise ValueError(f"Missing categories for saved full-schema columns: {missing_category[:10]}")
    return feature_cols, category_by_col


def build_all_410_features(doc_df: pd.DataFrame, block_df: pd.DataFrame) -> pd.DataFrame:
    block_types = full_probe.infer_block_types(doc_df, block_df)
    composition = full_probe.build_composition_features(doc_df, block_types)
    layout = full_probe.build_layout_features(block_df, doc_df["document_id"].astype(str).tolist(), block_types)
    combined = doc_df[["document_id"]].merge(composition, on="document_id", how="left", sort=False)
    combined = combined.merge(layout, on="document_id", how="left", sort=False)
    return combined.replace([np.inf, -np.inf], np.nan).fillna(0.0)


def make_feature_space(name: str, source_schema: str, feature_family: str, source: pd.DataFrame, columns: list[str]) -> FeatureSpace:
    missing = [col for col in columns if col not in source.columns]
    if missing:
        raise ValueError(f"{name} missing columns: {missing[:20]}")
    raw = source[columns].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan).fillna(0.0)
    nonconstant = [col for col in raw.columns if raw[col].nunique(dropna=False) > 1]
    raw = raw[nonconstant].copy()
    scaled = StandardScaler().fit_transform(raw.to_numpy(dtype=float))
    distance = pairwise_distances(scaled, metric="euclidean")
    return FeatureSpace(
        name=name,
        source_schema=source_schema,
        feature_family=feature_family,
        columns=nonconstant,
        raw=raw,
        scaled=scaled,
        distance=distance,
    )


def build_feature_spaces(doc_df: pd.DataFrame, block_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, FeatureSpace], pd.DataFrame]:
    full_cols, category_by_col = previous_full_schema()
    combined = build_all_410_features(doc_df, block_df)
    missing = [col for col in full_cols if col not in combined.columns]
    if missing:
        raise ValueError(f"Saved 279-feature schema cannot be rebuilt for 410 docs. Missing: {missing[:20]}")

    full_layout_cols = [
        col for col in full_cols if category_by_col[col] == "Spatial structure / layout features"
    ]
    full_composition_cols = [
        col for col in full_cols if category_by_col[col] == "Composition features"
    ]
    reduced_cols = [*CURATED_LAYOUT_FEATURES, *CURATED_COMPOSITION_FEATURES]

    spaces = {
        "full_279_all": make_feature_space("full_279_all", "full_279", "all", combined, full_cols),
        "full_279_layout": make_feature_space("full_279_layout", "full_279", "layout", combined, full_layout_cols),
        "full_279_composition": make_feature_space(
            "full_279_composition", "full_279", "composition", combined, full_composition_cols
        ),
        "reduced_36_all": make_feature_space("reduced_36_all", "reduced_36", "all", combined, reduced_cols),
        "reduced_36_layout": make_feature_space(
            "reduced_36_layout", "reduced_36", "layout", combined, CURATED_LAYOUT_FEATURES
        ),
        "reduced_36_composition": make_feature_space(
            "reduced_36_composition", "reduced_36", "composition", combined, CURATED_COMPOSITION_FEATURES
        ),
    }

    feature_rows = []
    for space in spaces.values():
        for column in space.columns:
            if space.source_schema == "full_279":
                category = category_by_col[column]
            elif column in CURATED_LAYOUT_FEATURES:
                category = "Spatial structure / layout features"
            elif column in CURATED_COMPOSITION_FEATURES:
                category = "Composition features"
            else:
                category = "Other"
            feature_rows.append(
                {
                    "feature_space": space.name,
                    "source_schema": space.source_schema,
                    "feature_family": space.feature_family,
                    "feature_name": column,
                    "feature_category": category,
                }
            )
    feature_inventory = pd.DataFrame(feature_rows)
    metadata = doc_df[["document_id"]].copy()
    return metadata, spaces, feature_inventory


def run_clustering(space: FeatureSpace, method: str, k: int) -> tuple[np.ndarray, dict[str, Any]]:
    if method == "k_medoids":
        labels, cost, stability_ari, stability_nmi = kmedoids_best(space.distance, k)
        extra = {"optimization_cost": cost, "stability_ari": stability_ari, "stability_nmi": stability_nmi}
    elif method == "agglomerative":
        labels = agglomerative_labels(space.distance, k)
        extra = {"optimization_cost": float("nan"), "stability_ari": 1.0, "stability_nmi": 1.0}
    elif method == "spectral":
        labels, stability_ari, stability_nmi = spectral_best(space.distance, k)
        extra = {"optimization_cost": float("nan"), "stability_ari": stability_ari, "stability_nmi": stability_nmi}
    else:
        raise ValueError(f"Unknown method: {method}")

    return labels.astype(str), {
        "method_silhouette": safe_silhouette_distance(space.distance, labels),
        **safe_vector_metrics(space.scaled, labels),
        **cluster_stats(labels),
        **extra,
    }


def run_level1(spaces: dict[str, FeatureSpace]) -> tuple[pd.DataFrame, dict[str, np.ndarray], pd.DataFrame]:
    level1_space_names = ["full_279_all", "reduced_36_all", "full_279_layout", "reduced_36_layout"]
    methods = ["k_medoids", "agglomerative", "spectral"]
    rows: list[dict[str, Any]] = []
    labels_by_id: dict[str, np.ndarray] = {}

    for k in LEVEL1_K_VALUES:
        for space_name in level1_space_names:
            space = spaces[space_name]
            for method in methods:
                print(f"Level 1: {method} {space_name} k={k}", flush=True)
                labels, metrics = run_clustering(space, method, k)
                candidate_id = f"level1__{method}__{space_name}__k{k}"
                labels_by_id[candidate_id] = labels
                rows.append(
                    {
                        "candidate_id": candidate_id,
                        "level": "level1",
                        "method": method,
                        "feature_space": space.name,
                        "source_schema": space.source_schema,
                        "feature_family": space.feature_family,
                        "k": k,
                        "n": space.scaled.shape[0],
                        "feature_count": len(space.columns),
                        **metrics,
                    }
                )

    metrics_df = pd.DataFrame(rows)
    assignment_df = labels_to_frame(labels_by_id)
    return metrics_df, labels_by_id, assignment_df


def labels_to_frame(labels_by_id: dict[str, np.ndarray]) -> pd.DataFrame:
    return pd.DataFrame({candidate_id: labels for candidate_id, labels in labels_by_id.items()})


def quality_weights(metrics: pd.DataFrame) -> dict[str, float]:
    weighted = metrics.copy()
    silhouette = weighted["method_silhouette"].fillna(-1.0).clip(-1.0, 1.0)
    weighted["silhouette_01"] = (silhouette + 1.0) / 2.0
    weighted["balance_01"] = weighted["cluster_balance_entropy"].fillna(0.0).clip(0.0, 1.0)
    weighted["compact_size_01"] = (1.0 - weighted["largest_cluster_share"].fillna(1.0)).clip(0.0, 1.0)
    weighted["min_cluster_01"] = (weighted["smallest_cluster"].fillna(0.0) / 10.0).clip(0.0, 1.0)
    weighted["stability_01"] = weighted["stability_ari"].fillna(0.0).clip(0.0, 1.0)
    if "consensus_eligible" in weighted.columns:
        weighted["eligible_for_consensus"] = weighted["consensus_eligible"].astype(bool)
    else:
        weighted["eligible_for_consensus"] = consensus_eligible_mask(weighted)
    weighted["quality_score"] = (
        0.30 * weighted["silhouette_01"]
        + 0.30 * weighted["balance_01"]
        + 0.15 * weighted["compact_size_01"]
        + 0.10 * weighted["min_cluster_01"]
        + 0.15 * weighted["stability_01"]
    )
    weighted.loc[~weighted["eligible_for_consensus"], "quality_score"] = 0.0
    quality_sum = float(weighted["quality_score"].sum())
    if quality_sum <= 0:
        return {row.candidate_id: 1.0 / len(weighted) for row in weighted.itertuples(index=False)}
    weighted["partition_weight"] = weighted["quality_score"] / quality_sum
    return dict(zip(weighted["candidate_id"], weighted["partition_weight"]))


def consensus_eligible_mask(metrics: pd.DataFrame) -> pd.Series:
    return (
        (metrics["smallest_cluster"].fillna(0) >= 5)
        & (metrics["largest_cluster_share"].fillna(1.0) <= 0.85)
        & (metrics["cluster_balance_entropy"].fillna(0.0) >= 0.50)
    )


def evaluate_consensus(
    coassoc: np.ndarray,
    labels: np.ndarray,
    spaces: dict[str, FeatureSpace],
    labels_by_id: dict[str, np.ndarray],
    weights: dict[str, float],
) -> dict[str, Any]:
    distance = 1.0 - coassoc
    weighted_ari = []
    weighted_nmi = []
    for candidate_id, input_labels in labels_by_id.items():
        weight = float(weights.get(candidate_id, 0.0))
        weighted_ari.append(weight * adjusted_rand_score(labels.astype(str), input_labels.astype(str)))
        weighted_nmi.append(weight * normalized_mutual_info_score(labels.astype(str), input_labels.astype(str)))
    return {
        "consensus_silhouette": safe_silhouette_distance(distance, labels),
        "pac_0p1_0p9": pac_score(coassoc),
        "weighted_ari_to_inputs": float(np.sum(weighted_ari)),
        "weighted_nmi_to_inputs": float(np.sum(weighted_nmi)),
        **coassociation_separation(coassoc, labels),
        **safe_vector_metrics(spaces["full_279_all"].scaled, labels),
        **cluster_stats(labels),
    }


def run_consensus(
    level1_metrics: pd.DataFrame,
    labels_by_id: dict[str, np.ndarray],
    spaces: dict[str, FeatureSpace],
) -> tuple[pd.DataFrame, dict[int, np.ndarray], np.ndarray, dict[str, float], int]:
    weights = quality_weights(level1_metrics)
    coassoc = coassociation(labels_by_id, weights)
    distance = 1.0 - coassoc
    rows: list[dict[str, Any]] = []
    labels_by_k: dict[int, np.ndarray] = {}
    for k in LEVEL1_K_VALUES:
        labels, cost, stability_ari, stability_nmi = kmedoids_best(distance, k)
        labels_by_k[k] = labels
        metrics = evaluate_consensus(coassoc, labels, spaces, labels_by_id, weights)
        min_cluster_score = min(1.0, float(metrics["smallest_cluster"]) / 10.0)
        selection_score = (
            0.30 * ((metrics["consensus_silhouette"] + 1.0) / 2.0)
            + 0.25 * metrics["cluster_balance_entropy"]
            + 0.20 * metrics["weighted_ari_to_inputs"]
            + 0.15 * metrics["coassociation_contrast"]
            + 0.10 * min_cluster_score
        )
        rows.append(
            {
                "k": k,
                "consensus_clustering_method": "k_medoids_on_coassociation_distance",
                "consensus_optimization_cost": cost,
                "consensus_stability_ari": stability_ari,
                "consensus_stability_nmi": stability_nmi,
                "selection_score": selection_score,
                **metrics,
            }
        )
    consensus_df = pd.DataFrame(rows)
    selected_k = int(consensus_df.sort_values("selection_score", ascending=False).iloc[0]["k"])
    return consensus_df, labels_by_k, coassoc, weights, selected_k


def run_level2(
    spaces: dict[str, FeatureSpace],
    metadata: pd.DataFrame,
    final_labels: np.ndarray,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    space_names = ["full_279_all", "reduced_36_all", "full_279_composition", "reduced_36_composition"]
    methods = ["k_medoids", "agglomerative", "spectral"]
    rows: list[dict[str, Any]] = []
    assignment_columns: dict[str, np.ndarray] = {}
    final_series = pd.Series(final_labels.astype(str), name="level1_consensus_cluster")

    for group_label in sorted(final_series.unique(), key=str):
        group_mask = final_series.eq(group_label).to_numpy()
        group_indices = np.where(group_mask)[0]
        if len(group_indices) < 6:
            continue
        for k in LEVEL2_K_VALUES:
            if k >= len(group_indices):
                continue
            for space_name in space_names:
                parent_space = spaces[space_name]
                sub_raw = parent_space.raw.iloc[group_indices].reset_index(drop=True)
                sub_space = make_feature_space(
                    f"{space_name}__parent_{group_label}",
                    parent_space.source_schema,
                    parent_space.feature_family,
                    sub_raw,
                    list(sub_raw.columns),
                )
                for method in methods:
                    print(f"Level 2: parent={group_label} {method} {space_name} k={k}", flush=True)
                    labels, metrics = run_clustering(sub_space, method, k)
                    candidate_id = f"level2__parent{group_label}__{method}__{space_name}__k{k}"
                    full_labels = np.full(len(metadata), "", dtype=object)
                    full_labels[group_indices] = labels
                    assignment_columns[candidate_id] = full_labels
                    rows.append(
                        {
                            "candidate_id": candidate_id,
                            "level": "level2",
                            "parent_consensus_cluster": group_label,
                            "method": method,
                            "feature_space": space_name,
                            "source_schema": parent_space.source_schema,
                            "feature_family": parent_space.feature_family,
                            "k": k,
                            "n": len(group_indices),
                            "feature_count": len(sub_space.columns),
                            **metrics,
                        }
                    )

    metrics_df = pd.DataFrame(rows)
    assignments = pd.DataFrame(assignment_columns)
    return metrics_df, assignments


def pca_95(x: np.ndarray) -> np.ndarray:
    max_components = min(x.shape[0] - 1, x.shape[1])
    pca = PCA(n_components=max_components, random_state=13)
    transformed = pca.fit_transform(x)
    cumulative = np.cumsum(pca.explained_variance_ratio_)
    keep = int(np.searchsorted(cumulative, 0.95) + 1)
    keep = max(2, min(keep, transformed.shape[1]))
    return transformed[:, :keep]


def within_cluster_dispersion(x: np.ndarray, labels: np.ndarray, centers: np.ndarray) -> float:
    total = 0.0
    for cluster_id in np.unique(labels):
        members = x[labels == cluster_id]
        center = centers[int(cluster_id)]
        total += float(np.sum(np.linalg.norm(members - center, axis=1) ** 2))
    return max(total, 1e-12)


def gap_statistic_fast(x: np.ndarray) -> pd.DataFrame:
    x = np.asarray(x, dtype=float)
    rng = np.random.default_rng(13)
    mins = x.min(axis=0)
    maxs = x.max(axis=0)
    rows: list[dict[str, Any]] = []
    for k in GAP_K_VALUES:
        model = KMeans(n_clusters=k, random_state=13, n_init=KMEANS_N_INIT_REAL).fit(x)
        wk = within_cluster_dispersion(x, model.labels_, model.cluster_centers_)
        ref_logs = []
        for _ in range(GAP_REFERENCES):
            ref = rng.uniform(mins, maxs, size=x.shape)
            ref_model = KMeans(
                n_clusters=k,
                random_state=int(rng.integers(0, 1_000_000)),
                n_init=KMEANS_N_INIT_REF,
            ).fit(ref)
            ref_wk = within_cluster_dispersion(ref, ref_model.labels_, ref_model.cluster_centers_)
            ref_logs.append(math.log(ref_wk))
        ref_logs_arr = np.array(ref_logs, dtype=float)
        rows.append(
            {
                "k": k,
                "within_cluster_dispersion": wk,
                "log_within_cluster_dispersion": math.log(wk),
                "mean_log_reference_dispersion": float(ref_logs_arr.mean()),
                "gap": float(ref_logs_arr.mean() - math.log(wk)),
                "gap_std_error": float(ref_logs_arr.std(ddof=1) * math.sqrt(1 + 1 / GAP_REFERENCES)),
            }
        )
    result = pd.DataFrame(rows)
    one_se = []
    for idx, row in result.iterrows():
        if idx == len(result) - 1:
            one_se.append(False)
            continue
        next_row = result.iloc[idx + 1]
        one_se.append(float(row["gap"]) >= float(next_row["gap"]) - float(next_row["gap_std_error"]))
    result["one_se_rule_candidate"] = one_se
    return result


def run_hopkins_gap(spaces: dict[str, FeatureSpace]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    rows: list[dict[str, Any]] = []
    gap_frames = []
    for space_name in [
        "full_279_all",
        "reduced_36_all",
        "full_279_layout",
        "reduced_36_layout",
        "full_279_composition",
        "reduced_36_composition",
    ]:
        space = spaces[space_name]
        for representation, x in [
            ("standardized_feature_matrix", space.scaled),
            ("pca_95pct", pca_95(space.scaled)),
        ]:
            print(f"Hopkins/Gap: {space_name} {representation}", flush=True)
            rows.append(
                {
                    "feature_space": space_name,
                    "source_schema": space.source_schema,
                    "feature_family": space.feature_family,
                    "representation": representation,
                    "n": x.shape[0],
                    "dimensions": x.shape[1],
                    **hopkins_statistics(x, runs=HOPKINS_RUNS),
                }
            )
            gap = gap_statistic_fast(x)
            gap.insert(0, "representation", representation)
            gap.insert(0, "feature_space", space_name)
            gap.insert(0, "source_schema", space.source_schema)
            gap.insert(0, "feature_family", space.feature_family)
            gap_frames.append(gap)
    hopkins = pd.DataFrame(rows)
    gap = pd.concat(gap_frames, ignore_index=True)
    gap_summary = summarize_gap(gap)
    return hopkins, gap, gap_summary


def summarize_gap(gap: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for keys, group in gap.groupby(["feature_space", "source_schema", "feature_family", "representation"], sort=False):
        feature_space, source_schema, feature_family, representation = keys
        max_row = group.loc[group["gap"].idxmax()]
        candidates = group[group["one_se_rule_candidate"]]
        rows.append(
            {
                "feature_space": feature_space,
                "source_schema": source_schema,
                "feature_family": feature_family,
                "representation": representation,
                "max_gap_k": int(max_row["k"]),
                "max_gap": float(max_row["gap"]),
                "one_se_rule_k": int(candidates.iloc[0]["k"]) if not candidates.empty else "",
            }
        )
    return pd.DataFrame(rows)


def choose_best_level2(level2: pd.DataFrame) -> pd.DataFrame:
    if level2.empty:
        return level2.copy()
    ranked = level2.copy()
    ranked["selection_score"] = (
        0.55 * ((ranked["method_silhouette"].clip(-1.0, 1.0) + 1.0) / 2.0)
        + 0.30 * ranked["cluster_balance_entropy"].fillna(0.0)
        + 0.15 * ranked["stability_ari"].fillna(0.0).clip(0.0, 1.0)
    )
    return (
        ranked.sort_values(["parent_consensus_cluster", "selection_score"], ascending=[True, False])
        .groupby("parent_consensus_cluster", as_index=False)
        .head(1)
        .reset_index(drop=True)
    )


def fmt(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)
