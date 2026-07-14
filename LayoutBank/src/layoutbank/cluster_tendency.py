#!/usr/bin/env python
"""Check cluster tendency of selected layouts with layout-only LTSim."""

from __future__ import annotations

import math
import os
import warnings
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_samples, silhouette_score
from sklearn.neighbors import NearestNeighbors

from . import clustering_methods as md_benchmark

warnings.filterwarnings("ignore", message="KMeans is known to have a memory leak on Windows with MKL.*")


BLOCK_CSV = Path("mineru_layout_block_positions_major.csv")
SELECTED_CSV = (
    Path("feature_type_matrix_results")
    / "user_selected_clusters_silhouette"
    / "user_selected_documents_with_source_labels.csv"
)
OUT_DIR = Path("feature_type_matrix_results") / "ltsim_layout_cluster_tendency_probe"

SEED = 13
HOPKINS_RUNS = 250
GAP_REFERENCES = 100
K_VALUES = list(range(1, 11))


def annotate_layout_only_blocks(block_df: pd.DataFrame) -> pd.DataFrame:
    df = block_df.copy()
    df["document_id"] = df["document_id"].astype(str)
    for column in ["x1_norm", "y1_norm", "x2_norm", "y2_norm", "cx_norm", "cy_norm"]:
        df[column] = pd.to_numeric(df[column], errors="coerce").fillna(0.0)
    df["width_norm"] = (df["x2_norm"] - df["x1_norm"]).clip(lower=0.0)
    df["height_norm"] = (df["y2_norm"] - df["y1_norm"]).clip(lower=0.0)
    df["layout_only_category"] = "layout_block"
    return df


def compute_layout_only_ltsim(
    block_df: pd.DataFrame, doc_ids: list[str], positional_weight: float = 1.0
) -> tuple[np.ndarray, np.ndarray]:
    compute_lt_sim = md_benchmark.load_official_ltsim(Path("official_ltsim"))
    space, _ = md_benchmark.official_ltsim_space(
        name="layout_only_ltsim_constant_category",
        block_df=block_df,
        doc_ids=doc_ids,
        category_column="layout_only_category",
        compute_lt_sim_for_layout_pair=compute_lt_sim,
        positional_weight=positional_weight,
    )
    return space.distance, space.similarity if space.similarity is not None else 1.0 - space.distance


def classical_mds(distance: np.ndarray) -> tuple[np.ndarray, pd.DataFrame]:
    n = distance.shape[0]
    squared = distance**2
    center = np.eye(n) - np.ones((n, n)) / n
    gram = -0.5 * center @ squared @ center
    eigenvalues, eigenvectors = np.linalg.eigh(gram)
    order = np.argsort(eigenvalues)[::-1]
    eigenvalues = eigenvalues[order]
    eigenvectors = eigenvectors[:, order]
    positive = eigenvalues > 1e-12
    positive_values = eigenvalues[positive]
    coords = eigenvectors[:, positive] * np.sqrt(positive_values)
    eig = pd.DataFrame(
        {
            "component": np.arange(1, len(eigenvalues) + 1),
            "eigenvalue": eigenvalues,
            "positive": positive,
        }
    )
    if len(positive_values):
        eig.loc[eig["positive"], "positive_variance_share"] = positive_values / positive_values.sum()
        eig.loc[eig["positive"], "positive_cumulative_variance_share"] = (
            positive_values / positive_values.sum()
        ).cumsum()
    else:
        eig["positive_variance_share"] = np.nan
        eig["positive_cumulative_variance_share"] = np.nan
    return coords, eig


def select_mds_dimensions(coords: np.ndarray, eig: pd.DataFrame, threshold: float = 0.95) -> np.ndarray:
    positive = eig[eig["positive"]].copy()
    if positive.empty:
        return coords[:, :1]
    keep = int((positive["positive_cumulative_variance_share"] < threshold).sum() + 1)
    keep = max(2, min(keep, coords.shape[1]))
    return coords[:, :keep]


def kmedoids_fit_precomputed(
    distance: np.ndarray, k: int, seed: int, max_iter: int = 100
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    n = distance.shape[0]
    medoids = rng.choice(n, size=k, replace=False)
    labels = np.zeros(n, dtype=int)
    for _ in range(max_iter):
        labels = np.argmin(distance[:, medoids], axis=1)
        new_medoids = medoids.copy()
        for cluster_id in range(k):
            members = np.where(labels == cluster_id)[0]
            if len(members) == 0:
                new_medoids[cluster_id] = rng.integers(0, n)
                continue
            intra = distance[np.ix_(members, members)].sum(axis=1)
            new_medoids[cluster_id] = members[int(np.argmin(intra))]
        if np.array_equal(new_medoids, medoids):
            break
        medoids = new_medoids
    labels = np.argmin(distance[:, medoids], axis=1)
    return labels, medoids


def make_representations(distance: np.ndarray, doc_ids: list[str]) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    coords, eig = classical_mds(distance)
    mds_95 = select_mds_dimensions(coords, eig, threshold=0.95)
    template_k = min(6, max(2, int(round(math.sqrt(len(doc_ids))))))
    _, medoids = kmedoids_fit_precomputed(distance, k=template_k, seed=SEED)
    representations = {
        "ltsim_mds_95pct": mds_95,
        "ltsim_mds_2d": coords[:, : min(2, coords.shape[1])],
        "ltsim_distance_to_all_selected": distance.copy(),
        f"ltsim_distance_to_{template_k}_medoid_templates": distance[:, medoids],
    }
    metadata = {
        "eigenvalues": eig,
        "mds_positive_dimension_count": int((eig["positive"]).sum()),
        "mds_95_dimension_count": int(mds_95.shape[1]),
        "template_k": template_k,
        "medoid_indices": medoids,
        "medoid_document_ids": [doc_ids[int(index)] for index in medoids],
    }
    return representations, metadata


def hopkins_once(x: np.ndarray, m: int, rng: np.random.Generator) -> float:
    n = x.shape[0]
    sample_indices = rng.choice(n, size=m, replace=False)
    mins = x.min(axis=0)
    maxs = x.max(axis=0)
    random_points = rng.uniform(mins, maxs, size=(m, x.shape[1]))

    real_nn = NearestNeighbors(n_neighbors=2).fit(x)
    real_distances, _ = real_nn.kneighbors(x[sample_indices])
    w = float(real_distances[:, 1].sum())

    random_nn = NearestNeighbors(n_neighbors=1).fit(x)
    random_distances, _ = random_nn.kneighbors(random_points)
    u = float(random_distances[:, 0].sum())
    return u / max(u + w, 1e-12)


def hopkins_statistics(x: np.ndarray, runs: int = HOPKINS_RUNS) -> dict[str, Any]:
    x = np.asarray(x, dtype=float)
    m = max(2, min(x.shape[0] - 1, x.shape[0] // 2))
    rng = np.random.default_rng(SEED)
    values = np.array([hopkins_once(x, m, rng) for _ in range(runs)], dtype=float)
    return {
        "m": m,
        "runs": runs,
        "hopkins_mean": float(values.mean()),
        "hopkins_std": float(values.std(ddof=1)),
        "hopkins_q05": float(np.quantile(values, 0.05)),
        "hopkins_q50": float(np.quantile(values, 0.50)),
        "hopkins_q95": float(np.quantile(values, 0.95)),
    }


def within_cluster_dispersion(x: np.ndarray, labels: np.ndarray, centers: np.ndarray) -> float:
    total = 0.0
    for cluster_id in np.unique(labels):
        members = x[labels == cluster_id]
        center = centers[int(cluster_id)]
        distances = np.linalg.norm(members - center, axis=1)
        total += float(np.sum(distances**2))
    return max(total, 1e-12)


def gap_statistic(x: np.ndarray, k_values: list[int], references: int = GAP_REFERENCES) -> pd.DataFrame:
    x = np.asarray(x, dtype=float)
    rng = np.random.default_rng(SEED)
    mins = x.min(axis=0)
    maxs = x.max(axis=0)
    rows: list[dict[str, Any]] = []
    for k in k_values:
        if k >= len(x):
            continue
        model = KMeans(n_clusters=k, random_state=SEED, n_init=50).fit(x)
        wk = within_cluster_dispersion(x, model.labels_, model.cluster_centers_)
        ref_logs = []
        for _ in range(references):
            ref = rng.uniform(mins, maxs, size=x.shape)
            ref_model = KMeans(n_clusters=k, random_state=int(rng.integers(0, 1_000_000)), n_init=20).fit(ref)
            ref_wk = within_cluster_dispersion(ref, ref_model.labels_, ref_model.cluster_centers_)
            ref_logs.append(math.log(ref_wk))
        ref_logs_arr = np.array(ref_logs, dtype=float)
        gap = float(ref_logs_arr.mean() - math.log(wk))
        sdk = float(ref_logs_arr.std(ddof=1) * math.sqrt(1 + 1 / references))
        rows.append(
            {
                "k": k,
                "within_cluster_dispersion": wk,
                "log_within_cluster_dispersion": math.log(wk),
                "mean_log_reference_dispersion": float(ref_logs_arr.mean()),
                "gap": gap,
                "gap_std_error": sdk,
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


def user_label_silhouette(distance: np.ndarray, selected: pd.DataFrame) -> pd.DataFrame:
    labels = selected["user_selected_cluster"].astype(str).to_numpy()
    encoded = pd.factorize(pd.Series(labels), sort=True)[0]
    samples = silhouette_samples(distance, encoded, metric="precomputed")
    rows: list[dict[str, Any]] = []
    for label in sorted(pd.Series(labels).unique(), key=str):
        mask = labels == label
        rows.append(
            {
                "scope": "layout_only_ltsim_user_selected_labels",
                "cluster": label,
                "n": int(mask.sum()),
                "avg_sample_silhouette": float(samples[mask].mean()),
                "min_sample_silhouette": float(samples[mask].min()),
                "max_sample_silhouette": float(samples[mask].max()),
            }
        )
    rows.append(
        {
            "scope": "layout_only_ltsim_user_selected_labels",
            "cluster": "all_selected",
            "n": int(len(labels)),
            "avg_sample_silhouette": float(silhouette_score(distance, encoded, metric="precomputed")),
            "min_sample_silhouette": float(samples.min()),
            "max_sample_silhouette": float(samples.max()),
        }
    )
    return pd.DataFrame(rows)


def interpretation_for_hopkins(value: float) -> str:
    if value >= 0.75:
        return "strong cluster tendency"
    if value >= 0.60:
        return "moderate cluster tendency"
    if value > 0.45:
        return "near random or weak cluster tendency"
    return "regular/anti-clustered tendency"
