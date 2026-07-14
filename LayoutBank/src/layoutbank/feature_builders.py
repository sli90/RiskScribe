#!/usr/bin/env python
"""Probe user-selected clusters with combined layout and composition features.

This script is intentionally scoped to a new output folder so it does not touch
previous clustering outputs.
"""

from __future__ import annotations

import ast
import math
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import pairwise_distances, silhouette_samples, silhouette_score
from sklearn.preprocessing import StandardScaler

warnings.simplefilter("ignore", pd.errors.PerformanceWarning)


DOC_CSV = Path("mineru_layout_document_features_major.csv")
BLOCK_CSV = Path("mineru_layout_block_positions_major.csv")
SELECTED_CSV = (
    Path("feature_type_matrix_results")
    / "user_selected_clusters_silhouette"
    / "user_selected_documents_with_source_labels.csv"
)
PREVIOUS_METRICS_CSV = (
    Path("feature_type_matrix_results")
    / "user_selected_clusters_silhouette"
    / "user_selected_silhouette_metrics.csv"
)
OUT_DIR = Path("feature_type_matrix_results") / "layout_composition_feature_probe"

CELL_ORDER_2X3 = [
    "top_left",
    "top_right",
    "middle_left",
    "middle_right",
    "bottom_left",
    "bottom_right",
]

FAMILIES = {
    "text": ["aside_text", "doc_title", "paragraph_title", "text", "vision_footnote"],
    "visual": ["image", "header_image", "footer_image"],
    "data": ["chart", "table"],
    "chrome": ["header", "footer"],
}

PREVIOUS_FALLBACK = {
    "all_selected": 0.2317,
    "0": 0.2844,
    "1": 0.1709,
}


def parse_coverage_vector(value: Any) -> list[float]:
    if isinstance(value, list):
        vector = value
    else:
        try:
            vector = ast.literal_eval(str(value))
        except Exception:
            vector = []
    vector = [float(item) for item in vector[: len(CELL_ORDER_2X3)]]
    if len(vector) < len(CELL_ORDER_2X3):
        vector.extend([0.0] * (len(CELL_ORDER_2X3) - len(vector)))
    return vector


def vertical_zone(cy_norm: float) -> str:
    if cy_norm < 1 / 3:
        return "top"
    if cy_norm < 2 / 3:
        return "middle"
    return "bottom"


def horizontal_zone(cx_norm: float) -> str:
    return "left" if cx_norm < 0.5 else "right"


def entropy(values: np.ndarray) -> float:
    values = values.astype(float)
    values = values[values > 0]
    if len(values) <= 1:
        return 0.0
    probs = values / values.sum()
    return float(-np.sum(probs * np.log(probs)) / math.log(len(probs)))


def safe_ratio(numerator: float, denominator: float) -> float:
    if abs(denominator) < 1e-9:
        return 0.0
    return float(numerator / denominator)


def box_iou(left: pd.Series, right: pd.Series) -> float:
    x1 = max(float(left["x1_norm"]), float(right["x1_norm"]))
    y1 = max(float(left["y1_norm"]), float(right["y1_norm"]))
    x2 = min(float(left["x2_norm"]), float(right["x2_norm"]))
    y2 = min(float(left["y2_norm"]), float(right["y2_norm"]))
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    left_area = max(0.0, float(left["x2_norm"]) - float(left["x1_norm"])) * max(
        0.0, float(left["y2_norm"]) - float(left["y1_norm"])
    )
    right_area = max(0.0, float(right["x2_norm"]) - float(right["x1_norm"])) * max(
        0.0, float(right["y2_norm"]) - float(right["y1_norm"])
    )
    union = left_area + right_area - inter
    return safe_ratio(inter, union)


def infer_block_types(doc_df: pd.DataFrame, block_df: pd.DataFrame) -> list[str]:
    block_types = set(block_df["type"].dropna().astype(str).unique())
    for column in doc_df.columns:
        if column.startswith("count_"):
            block_types.add(column.removeprefix("count_"))
        elif column.startswith("area_fraction_union_"):
            block_types.add(column.removeprefix("area_fraction_union_"))
        elif column.startswith("area_fraction_sum_"):
            block_types.add(column.removeprefix("area_fraction_sum_"))
    return sorted(block_types)


def ensure_numeric_column(df: pd.DataFrame, column: str, default: float = 0.0) -> None:
    if column not in df.columns:
        df[column] = default
    df[column] = pd.to_numeric(df[column], errors="coerce").fillna(default)


def source_feature_category(level: str, column: str) -> tuple[str, str, bool]:
    if column == "document_id":
        return "Other", "Identifier used for joins; not counted as a feature.", False
    if level == "block":
        if column == "score":
            return "Other", "MinerU extraction confidence; excluded from layout/composition silhouette.", True
        if column == "type":
            return "Composition features", "Block semantic/composition type label.", True
        if column in {
            "page_index",
            "block_index",
            "x1_norm",
            "y1_norm",
            "x2_norm",
            "y2_norm",
            "cx_norm",
            "cy_norm",
            "area_fraction",
            "primary_cell",
            "coverage_cells",
            "coverage_vector_2x3",
        }:
            return "Spatial structure / layout features", "Block position, size, order, or 2x3 grid coverage.", True
    if level == "document":
        if column in {"page_count", "page_aspect_ratio_first"}:
            return "Spatial structure / layout features", "Document/page geometry feature.", True
        if (
            column == "major_block_count"
            or column.startswith("count_")
            or column.startswith("area_fraction_sum_")
            or column.startswith("area_fraction_union_")
            or column.startswith("dominant_type_by_")
        ):
            return "Composition features", "Document-level block type count, area share, or dominant type.", True
    return "Other", "Feature does not clearly fit layout or composition.", True


def derived_feature_category(feature_name: str) -> tuple[str, str]:
    layout_prefixes = (
        "geom_",
        "primary_",
        "coverage_",
        "block_order_",
        "page_index_",
        "block_index_",
        "horizontal_",
        "vertical_",
        "left_",
        "right_",
        "top_",
        "middle_",
        "bottom_",
        "pairwise_",
        "alignment_",
        "overlap_",
        "mean_pair_",
        "unique_primary_cell_",
        "first_block_",
        "last_block_",
    )
    composition_prefixes = (
        "block_count_from_blocks",
        "unique_type_count",
        "count_norm_",
        "family_",
        "dominant_type_",
        "dominant_family_",
        "type_count_",
        "type_area_",
        "text_",
        "visual_",
        "data_",
        "image_",
        "chart_",
        "table_",
        "composition_",
    )
    source_doc_composition_prefixes = (
        "count_",
        "area_fraction_sum_",
        "area_fraction_union_",
        "major_block_count",
    )
    source_doc_layout = {"page_count", "page_aspect_ratio_first"}
    if feature_name in source_doc_layout or feature_name.startswith(layout_prefixes):
        return "Spatial structure / layout features", "Used in combined matrix."
    if feature_name.startswith(composition_prefixes) or feature_name.startswith(source_doc_composition_prefixes):
        return "Composition features", "Used in combined matrix."
    return "Other", "Generated feature not clearly layout or composition."


def build_source_inventory(doc_df: pd.DataFrame, block_df: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for level, source_file, frame in [
        ("block", str(BLOCK_CSV), block_df),
        ("document", str(DOC_CSV), doc_df),
    ]:
        for column in frame.columns:
            category, note, counted = source_feature_category(level, column)
            rows.append(
                {
                    "feature_name": column,
                    "source_level": level,
                    "source_kind": "mineru_source_column",
                    "source_file": source_file,
                    "feature_category": category,
                    "data_type": str(frame[column].dtype),
                    "counted_in_mineru_source_feature_total": counted,
                    "used_in_combined_silhouette": False,
                    "notes": note,
                }
            )
    return pd.DataFrame(rows)


def add_one_hot_features(
    frame: pd.DataFrame, series: pd.Series, prefix: str, categories: list[str]
) -> None:
    values = series.astype(str).fillna("")
    for category in categories:
        frame[f"{prefix}_{category}"] = (values == category).astype(float).to_numpy()


def build_composition_features(doc_df: pd.DataFrame, block_types: list[str]) -> pd.DataFrame:
    df = doc_df.copy()
    for column in ["page_count", "major_block_count", "page_aspect_ratio_first"]:
        ensure_numeric_column(df, column)
    for block_type in block_types:
        ensure_numeric_column(df, f"count_{block_type}")
        ensure_numeric_column(df, f"area_fraction_sum_{block_type}")
        ensure_numeric_column(df, f"area_fraction_union_{block_type}")

    features = pd.DataFrame({"document_id": df["document_id"].astype(str)})
    direct_numeric_columns = [
        "page_count",
        "major_block_count",
        "page_aspect_ratio_first",
        *[f"count_{block_type}" for block_type in block_types],
        *[f"area_fraction_sum_{block_type}" for block_type in block_types],
        *[f"area_fraction_union_{block_type}" for block_type in block_types],
    ]
    for column in direct_numeric_columns:
        features[column] = pd.to_numeric(df[column], errors="coerce").fillna(0.0)

    major = df["major_block_count"].replace(0, np.nan)
    for block_type in block_types:
        features[f"count_norm_{block_type}"] = (
            df[f"count_{block_type}"] / major
        ).fillna(0.0)

    type_categories = block_types
    add_one_hot_features(
        features,
        df.get("dominant_type_by_area", pd.Series("", index=df.index)),
        "dominant_type_by_area",
        type_categories,
    )
    add_one_hot_features(
        features,
        df.get("dominant_type_by_count", pd.Series("", index=df.index)),
        "dominant_type_by_count",
        type_categories,
    )

    family_names = list(FAMILIES) + ["other"]
    known_family_types = {item for values in FAMILIES.values() for item in values}
    family_area_union: dict[str, pd.Series] = {}
    family_area_sum: dict[str, pd.Series] = {}
    family_count: dict[str, pd.Series] = {}

    for family in family_names:
        if family == "other":
            types = [block_type for block_type in block_types if block_type not in known_family_types]
        else:
            types = [block_type for block_type in FAMILIES[family] if block_type in block_types]
        family_count[family] = sum((df[f"count_{block_type}"] for block_type in types), start=pd.Series(0.0, index=df.index))
        family_area_sum[family] = sum(
            (df[f"area_fraction_sum_{block_type}"] for block_type in types),
            start=pd.Series(0.0, index=df.index),
        )
        family_area_union[family] = sum(
            (df[f"area_fraction_union_{block_type}"] for block_type in types),
            start=pd.Series(0.0, index=df.index),
        )
        features[f"family_{family}_count"] = family_count[family]
        features[f"family_{family}_area_sum"] = family_area_sum[family]
        features[f"family_{family}_area_union"] = family_area_union[family]

    union_total = sum(family_area_union.values(), start=pd.Series(0.0, index=df.index))
    sum_total = sum(family_area_sum.values(), start=pd.Series(0.0, index=df.index))
    count_total = sum(family_count.values(), start=pd.Series(0.0, index=df.index))
    features["family_area_union_total"] = union_total
    features["family_area_sum_total"] = sum_total
    features["family_count_total"] = count_total

    for family in family_names:
        features[f"family_{family}_area_union_share"] = [
            safe_ratio(num, den) for num, den in zip(family_area_union[family], union_total)
        ]
        features[f"family_{family}_count_share"] = [
            safe_ratio(num, den) for num, den in zip(family_count[family], count_total)
        ]

    features["visual_to_text_area_ratio"] = [
        safe_ratio(num, den)
        for num, den in zip(family_area_union["visual"], family_area_union["text"])
    ]
    features["data_to_text_area_ratio"] = [
        safe_ratio(num, den)
        for num, den in zip(family_area_union["data"], family_area_union["text"])
    ]
    features["text_dominant_area_flag"] = (
        family_area_union["text"]
        >= pd.concat([family_area_union["visual"], family_area_union["data"], family_area_union["chrome"]], axis=1).max(axis=1)
    ).astype(float)
    features["image_figure_dominant_area_flag"] = (
        family_area_union["visual"]
        >= pd.concat([family_area_union["text"], family_area_union["data"], family_area_union["chrome"]], axis=1).max(axis=1)
    ).astype(float)
    features["chart_table_data_heavy_flag"] = (
        (family_area_union["data"] >= 0.20) | (family_count["data"] >= 2)
    ).astype(float)

    family_area_frame = pd.DataFrame({family: family_area_union[family] for family in family_names})
    dominant_family = family_area_frame.idxmax(axis=1)
    add_one_hot_features(features, dominant_family, "dominant_family_by_area", family_names)

    count_matrix = df[[f"count_{block_type}" for block_type in block_types]].to_numpy(dtype=float)
    area_matrix = df[[f"area_fraction_union_{block_type}" for block_type in block_types]].to_numpy(dtype=float)
    features["type_count_entropy"] = [entropy(row) for row in count_matrix]
    features["type_area_entropy"] = [entropy(row) for row in area_matrix]
    return features


def annotate_blocks(block_df: pd.DataFrame) -> pd.DataFrame:
    df = block_df.copy()
    for column in [
        "page_index",
        "block_index",
        "x1_norm",
        "y1_norm",
        "x2_norm",
        "y2_norm",
        "cx_norm",
        "cy_norm",
        "area_fraction",
    ]:
        ensure_numeric_column(df, column)
    df["type"] = df["type"].astype(str)
    df["primary_cell"] = df["primary_cell"].astype(str)
    df["width_norm"] = (df["x2_norm"] - df["x1_norm"]).clip(lower=0.0)
    df["height_norm"] = (df["y2_norm"] - df["y1_norm"]).clip(lower=0.0)
    df["vertical_zone"] = df["cy_norm"].map(vertical_zone)
    df["horizontal_zone"] = df["cx_norm"].map(horizontal_zone)
    df["coverage_vector_list"] = df["coverage_vector_2x3"].map(parse_coverage_vector)
    return df


def add_sequence_one_hot(row: dict[str, float], prefix: str, value: str, categories: list[str]) -> None:
    for category in categories:
        row[f"{prefix}_{category}"] = 1.0 if value == category else 0.0


def build_layout_features(block_df: pd.DataFrame, doc_ids: list[str], block_types: list[str]) -> pd.DataFrame:
    block_df = annotate_blocks(block_df)
    rows: list[dict[str, Any]] = []
    geometry_columns = [
        "x1_norm",
        "y1_norm",
        "x2_norm",
        "y2_norm",
        "cx_norm",
        "cy_norm",
        "width_norm",
        "height_norm",
        "area_fraction",
    ]

    for doc_id in doc_ids:
        subset = block_df[block_df["document_id"].astype(str) == str(doc_id)].copy()
        subset = subset.sort_values(["page_index", "block_index"], kind="mergesort").reset_index(drop=True)
        row: dict[str, Any] = {"document_id": str(doc_id)}
        row["block_count_from_blocks"] = float(len(subset))

        for column in ["page_index", "block_index"]:
            values = subset[column].to_numpy(dtype=float)
            if len(values):
                row[f"{column}_min"] = float(np.min(values))
                row[f"{column}_max"] = float(np.max(values))
                row[f"{column}_mean"] = float(np.mean(values))
                row[f"{column}_std"] = float(np.std(values))
                row[f"{column}_range"] = float(np.max(values) - np.min(values))
            else:
                for stat in ["min", "max", "mean", "std", "range"]:
                    row[f"{column}_{stat}"] = 0.0

        for column in geometry_columns:
            values = subset[column].to_numpy(dtype=float)
            if len(values):
                row[f"geom_{column}_mean"] = float(np.mean(values))
                row[f"geom_{column}_std"] = float(np.std(values))
                row[f"geom_{column}_min"] = float(np.min(values))
                row[f"geom_{column}_max"] = float(np.max(values))
                row[f"geom_{column}_range"] = float(np.max(values) - np.min(values))
            else:
                for stat in ["mean", "std", "min", "max", "range"]:
                    row[f"geom_{column}_{stat}"] = 0.0

        total_area = max(float(subset["area_fraction"].sum()), 1e-9)
        left_area = float(subset[subset["horizontal_zone"] == "left"]["area_fraction"].sum())
        right_area = float(subset[subset["horizontal_zone"] == "right"]["area_fraction"].sum())
        row["left_area_share"] = left_area / total_area
        row["right_area_share"] = right_area / total_area
        row["horizontal_area_balance"] = 1.0 - abs(left_area - right_area) / total_area
        for zone in ["top", "middle", "bottom"]:
            row[f"vertical_{zone}_area_share"] = (
                float(subset[subset["vertical_zone"] == zone]["area_fraction"].sum()) / total_area
            )

        for cell in CELL_ORDER_2X3:
            primary = subset[subset["primary_cell"] == cell]
            row[f"primary_count_cell_{cell}"] = float(len(primary))
            row[f"primary_area_cell_{cell}"] = float(primary["area_fraction"].sum())
            row[f"coverage_count_cell_{cell}"] = 0.0
            row[f"coverage_area_cell_{cell}"] = 0.0

        for block_type in block_types:
            for cell in CELL_ORDER_2X3:
                row[f"primary_count_{block_type}_{cell}"] = 0.0
                row[f"primary_area_{block_type}_{cell}"] = 0.0
                row[f"coverage_count_{block_type}_{cell}"] = 0.0
                row[f"coverage_area_{block_type}_{cell}"] = 0.0

        for item in subset.itertuples(index=False):
            block_type = str(item.type)
            primary_cell = str(item.primary_cell)
            area_fraction = float(item.area_fraction)
            if block_type in block_types and primary_cell in CELL_ORDER_2X3:
                row[f"primary_count_{block_type}_{primary_cell}"] += 1.0
                row[f"primary_area_{block_type}_{primary_cell}"] += area_fraction
            coverage_vector = list(item.coverage_vector_list)
            covered = max(sum(1 for flag in coverage_vector if flag > 0), 1)
            for cell, covered_flag in zip(CELL_ORDER_2X3, coverage_vector):
                if covered_flag <= 0:
                    continue
                row[f"coverage_count_cell_{cell}"] += 1.0 / covered
                row[f"coverage_area_cell_{cell}"] += area_fraction / covered
                if block_type in block_types:
                    row[f"coverage_count_{block_type}_{cell}"] += 1.0 / covered
                    row[f"coverage_area_{block_type}_{cell}"] += area_fraction / covered

        row["unique_primary_cell_count"] = float(subset["primary_cell"].nunique()) if len(subset) else 0.0
        row["unique_type_count"] = float(subset["type"].nunique()) if len(subset) else 0.0
        row["primary_cell_entropy"] = entropy(subset["primary_cell"].value_counts().to_numpy(dtype=float))

        if len(subset):
            first = subset.iloc[0]
            last = subset.iloc[-1]
            add_sequence_one_hot(row, "first_block_type", str(first["type"]), block_types)
            add_sequence_one_hot(row, "last_block_type", str(last["type"]), block_types)
            add_sequence_one_hot(row, "first_block_primary_cell", str(first["primary_cell"]), CELL_ORDER_2X3)
            add_sequence_one_hot(row, "last_block_primary_cell", str(last["primary_cell"]), CELL_ORDER_2X3)
            row["first_block_area_fraction"] = float(first["area_fraction"])
            row["last_block_area_fraction"] = float(last["area_fraction"])
        else:
            add_sequence_one_hot(row, "first_block_type", "", block_types)
            add_sequence_one_hot(row, "last_block_type", "", block_types)
            add_sequence_one_hot(row, "first_block_primary_cell", "", CELL_ORDER_2X3)
            add_sequence_one_hot(row, "last_block_primary_cell", "", CELL_ORDER_2X3)
            row["first_block_area_fraction"] = 0.0
            row["last_block_area_fraction"] = 0.0

        type_changes = cell_changes = 0
        center_steps: list[float] = []
        if len(subset) > 1:
            for left_idx in range(len(subset) - 1):
                left = subset.iloc[left_idx]
                right = subset.iloc[left_idx + 1]
                type_changes += int(str(left["type"]) != str(right["type"]))
                cell_changes += int(str(left["primary_cell"]) != str(right["primary_cell"]))
                center_steps.append(
                    math.sqrt(
                        (float(left["cx_norm"]) - float(right["cx_norm"])) ** 2
                        + (float(left["cy_norm"]) - float(right["cy_norm"])) ** 2
                    )
                )
        denom = max(len(subset) - 1, 1)
        row["block_order_type_transition_count"] = float(type_changes)
        row["block_order_type_transition_rate"] = float(type_changes) / denom
        row["block_order_cell_transition_count"] = float(cell_changes)
        row["block_order_cell_transition_rate"] = float(cell_changes) / denom
        row["block_order_mean_center_step_distance"] = float(np.mean(center_steps)) if center_steps else 0.0
        row["block_order_max_center_step_distance"] = float(np.max(center_steps)) if center_steps else 0.0

        align_pairs = overlap_pairs = 0
        pair_distances: list[float] = []
        for i in range(len(subset)):
            for j in range(i + 1, len(subset)):
                left = subset.iloc[i]
                right = subset.iloc[j]
                if (
                    abs(float(left["x1_norm"]) - float(right["x1_norm"])) < 0.03
                    or abs(float(left["x2_norm"]) - float(right["x2_norm"])) < 0.03
                    or abs(float(left["cx_norm"]) - float(right["cx_norm"])) < 0.03
                    or abs(float(left["y1_norm"]) - float(right["y1_norm"])) < 0.03
                    or abs(float(left["y2_norm"]) - float(right["y2_norm"])) < 0.03
                    or abs(float(left["cy_norm"]) - float(right["cy_norm"])) < 0.03
                ):
                    align_pairs += 1
                if box_iou(left, right) > 0:
                    overlap_pairs += 1
                pair_distances.append(
                    math.sqrt(
                        (float(left["cx_norm"]) - float(right["cx_norm"])) ** 2
                        + (float(left["cy_norm"]) - float(right["cy_norm"])) ** 2
                    )
                )
        pair_count = max(len(pair_distances), 1)
        row["alignment_pair_share"] = float(align_pairs) / pair_count
        row["overlap_pair_share"] = float(overlap_pairs) / pair_count
        row["mean_pair_center_distance"] = float(np.mean(pair_distances)) if pair_distances else 0.0
        rows.append(row)

    return pd.DataFrame(rows).fillna(0.0)


def clean_feature_frame(combined: pd.DataFrame) -> tuple[pd.DataFrame, list[str], list[str]]:
    metadata = ["user_selected_cluster", "document_id"]
    numeric = combined.drop(columns=metadata, errors="ignore").replace([np.inf, -np.inf], np.nan).fillna(0.0)
    numeric = numeric.apply(pd.to_numeric, errors="coerce").fillna(0.0)
    nonconstant = [column for column in numeric.columns if numeric[column].nunique(dropna=False) > 1]
    dropped = [column for column in numeric.columns if column not in nonconstant]
    return pd.concat([combined[metadata].reset_index(drop=True), numeric[nonconstant].reset_index(drop=True)], axis=1), nonconstant, dropped


def silhouette_table(selected_features: pd.DataFrame, feature_columns: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    labels = selected_features["user_selected_cluster"].astype(str).to_numpy()
    encoded = pd.factorize(pd.Series(labels), sort=True)[0]
    raw = selected_features[feature_columns].to_numpy(dtype=float)
    scaled = StandardScaler().fit_transform(raw)
    samples = silhouette_samples(scaled, encoded, metric="euclidean")
    overall = float(silhouette_score(scaled, encoded, metric="euclidean"))
    distance = pairwise_distances(scaled, metric="euclidean")

    sample_rows: list[dict[str, Any]] = []
    for idx, row in selected_features.reset_index(drop=True).iterrows():
        same_mask = labels == labels[idx]
        other_mask = labels != labels[idx]
        same_distances = distance[idx, same_mask]
        same_distances = same_distances[same_distances > 0]
        sample_rows.append(
            {
                "row_type": "sample",
                "scope": "combined_layout_composition_features",
                "user_selected_cluster": row["user_selected_cluster"],
                "document_id": row["document_id"],
                "n": np.nan,
                "sample_silhouette": float(samples[idx]),
                "avg_sample_silhouette": np.nan,
                "min_sample_silhouette": np.nan,
                "max_sample_silhouette": np.nan,
                "mean_same_cluster_distance": float(np.mean(same_distances)) if len(same_distances) else 0.0,
                "mean_other_cluster_distance": float(np.mean(distance[idx, other_mask])),
            }
        )

    summary_rows: list[dict[str, Any]] = []
    for label in sorted(pd.Series(labels).unique(), key=str):
        mask = labels == label
        summary_rows.append(
            {
                "row_type": "cluster_summary",
                "scope": "combined_layout_composition_features",
                "user_selected_cluster": label,
                "document_id": "",
                "n": int(mask.sum()),
                "sample_silhouette": np.nan,
                "avg_sample_silhouette": float(samples[mask].mean()),
                "min_sample_silhouette": float(samples[mask].min()),
                "max_sample_silhouette": float(samples[mask].max()),
                "mean_same_cluster_distance": np.nan,
                "mean_other_cluster_distance": np.nan,
            }
        )
    summary_rows.append(
        {
            "row_type": "overall_summary",
            "scope": "combined_layout_composition_features",
            "user_selected_cluster": "all_selected",
            "document_id": "",
            "n": int(len(labels)),
            "sample_silhouette": np.nan,
            "avg_sample_silhouette": overall,
            "min_sample_silhouette": float(samples.min()),
            "max_sample_silhouette": float(samples.max()),
            "mean_same_cluster_distance": np.nan,
            "mean_other_cluster_distance": np.nan,
        }
    )
    result = pd.DataFrame(sample_rows + summary_rows)
    return result, pd.DataFrame(summary_rows)


def previous_ltsim_metrics() -> dict[str, float]:
    metrics = dict(PREVIOUS_FALLBACK)
    if not PREVIOUS_METRICS_CSV.exists():
        return metrics
    previous = pd.read_csv(PREVIOUS_METRICS_CSV)
    previous = previous[previous["scope"].astype(str).eq("user_selected_visual_groups")]
    for row in previous.itertuples(index=False):
        metrics[str(row.cluster)] = float(row.avg_sample_silhouette)
    return metrics


def markdown_list(items: list[str], max_inline: int = 12) -> str:
    if len(items) <= max_inline:
        return ", ".join(f"`{item}`" for item in items)
    lines = []
    for item in items:
        lines.append(f"- `{item}`")
    return "\n".join(lines)
