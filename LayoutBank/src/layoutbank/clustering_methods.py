#!/usr/bin/env python
"""Shared clustering and LTSim conversion helpers."""

from __future__ import annotations

import argparse
import ast
import hashlib
import itertools
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment
from sklearn.cluster import AgglomerativeClustering, KMeans, SpectralClustering
from sklearn.metrics import adjusted_rand_score, silhouette_score
from sklearn.preprocessing import StandardScaler


FAMILIES = {
    "text": ["text", "aside_text", "paragraph_title", "doc_title", "vision_footnote"],
    "visual": ["image", "header_image", "footer_image"],
    "data": ["chart", "table"],
    "chrome": ["header", "footer"],
}

CELL_ORDER_2X3 = [
    "top_left",
    "top_right",
    "middle_left",
    "middle_right",
    "bottom_left",
    "bottom_right",
]

SEEDS = [13, 29, 47, 71, 101]


@dataclass(frozen=True)
class DistanceSpace:
    name: str
    method_family: str
    distance: np.ndarray
    similarity: np.ndarray | None = None


@dataclass(frozen=True)
class VectorSpace:
    name: str
    method_family: str
    features: pd.DataFrame


def parse_int_list(value: str) -> list[int]:
    return [int(part.strip()) for part in value.split(",") if part.strip()]


def load_official_ltsim(repo_path: Path):
    src = repo_path / "src"
    if not src.exists():
        raise FileNotFoundError(f"Official LTSim source directory not found: {src}")
    sys.path.insert(0, str(src.resolve()))
    from layout_eval.measures.ltsim import compute_lt_sim_for_layout_pair

    return compute_lt_sim_for_layout_pair


def import_optional_modules() -> dict[str, Any]:
    modules: dict[str, Any] = {}
    try:
        import hdbscan as hdbscan_lib  # type: ignore

        modules["hdbscan"] = hdbscan_lib
    except Exception:
        modules["hdbscan"] = None
    return modules


def infer_block_types(doc_df: pd.DataFrame, block_df: pd.DataFrame) -> list[str]:
    block_types = set(block_df["type"].dropna().astype(str).unique())
    for column in doc_df.columns:
        if column.startswith("count_"):
            block_types.add(column.removeprefix("count_"))
        elif column.startswith("area_fraction_union_"):
            block_types.add(column.removeprefix("area_fraction_union_"))
    return sorted(block_types)


def ensure_columns(df: pd.DataFrame, columns: list[str], default: float = 0.0) -> None:
    for column in columns:
        if column not in df.columns:
            df[column] = default


def add_family_features(doc_df: pd.DataFrame, block_types: list[str]) -> pd.DataFrame:
    df = doc_df.copy()
    ensure_columns(df, [f"count_{block_type}" for block_type in block_types])
    ensure_columns(df, [f"area_fraction_union_{block_type}" for block_type in block_types])
    for family, types in FAMILIES.items():
        count_cols = [f"count_{block_type}" for block_type in types]
        area_cols = [f"area_fraction_union_{block_type}" for block_type in types]
        ensure_columns(df, count_cols + area_cols)
        df[f"family_{family}_count"] = df[count_cols].sum(axis=1)
        df[f"family_{family}_area"] = df[area_cols].sum(axis=1)

    family_area_cols = [f"family_{family}_area" for family in FAMILIES]
    df["dominant_family_by_area"] = (
        df[family_area_cols]
        .idxmax(axis=1)
        .str.replace("family_", "", regex=False)
        .str.replace("_area", "", regex=False)
    )
    df["target_taxonomy_proxy"] = df.apply(assign_target_taxonomy_proxy, axis=1)
    return df


def assign_target_taxonomy_proxy(row: pd.Series) -> str:
    text_area = float(row.get("family_text_area", 0.0))
    visual_area = float(row.get("family_visual_area", 0.0))
    data_area = float(row.get("family_data_area", 0.0))
    data_count = float(row.get("family_data_count", 0.0))
    major_count = float(row.get("major_block_count", 0.0))
    image_count = float(row.get("count_image", 0.0))
    chart_count = float(row.get("count_chart", 0.0))
    table_count = float(row.get("count_table", 0.0))
    paragraph_title_count = float(row.get("count_paragraph_title", 0.0))
    text_count = float(row.get("family_text_count", 0.0))

    if data_count >= 2 or chart_count >= 2 or table_count >= 2 or data_area >= 0.25:
        return "comparison_dashboard"
    if visual_area >= 0.35 and visual_area >= text_area:
        return "spatial_contextualizer"
    if (
        major_count <= 6
        and text_area >= 0.15
        and visual_area <= 0.18
        and data_area <= 0.10
        and text_count >= 1
    ):
        return "status_alert"
    if (
        major_count <= 8
        and paragraph_title_count >= 2
        and visual_area <= 0.20
        and data_area <= 0.10
    ):
        return "status_alert"
    if image_count >= 2 and text_area >= 0.15 and visual_area >= 0.08:
        return "narrative_infographic"
    return "narrative_infographic"


def block_family(block_type: str) -> str:
    for family, types in FAMILIES.items():
        if block_type in types:
            return family
    return "other"


def block_role(block_type: str) -> str:
    if block_type in {"doc_title", "paragraph_title", "header"}:
        return "headline"
    if block_type in {"text", "aside_text"}:
        return "body"
    if block_type in {"vision_footnote", "footer"}:
        return "source"
    if block_type in {"image", "header_image", "footer_image"}:
        return "image"
    if block_type == "chart":
        return "chart"
    if block_type == "table":
        return "table"
    return block_type


def token_semantic_family(token_name: str) -> str:
    role_families = {
        "headline": "text",
        "body": "text",
        "source": "text",
        "image": "visual",
        "chart": "data",
        "table": "data",
    }
    return role_families.get(token_name, block_family(token_name))


def vertical_zone(cy_norm: float) -> str:
    if cy_norm < 0.25:
        return "top"
    if cy_norm < 0.75:
        return "middle"
    return "bottom"


def horizontal_zone(cx_norm: float) -> str:
    if cx_norm < 1 / 3:
        return "left"
    if cx_norm < 2 / 3:
        return "center"
    return "right"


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


def annotate_blocks(block_df: pd.DataFrame) -> pd.DataFrame:
    df = block_df.copy()
    df["vertical_zone"] = df["cy_norm"].map(vertical_zone)
    df["horizontal_zone"] = df["cx_norm"].map(horizontal_zone)
    df["family"] = df["type"].astype(str).map(block_family)
    df["role"] = df["type"].astype(str).map(block_role)
    df["width_norm"] = (df["x2_norm"] - df["x1_norm"]).clip(lower=0.0)
    df["height_norm"] = (df["y2_norm"] - df["y1_norm"]).clip(lower=0.0)
    df["token_type_zone"] = df["type"].astype(str) + "_" + df["vertical_zone"]
    df["token_type_cell"] = df["type"].astype(str) + "_" + df["primary_cell"].astype(str)
    df["token_role_zone"] = df["role"].astype(str) + "_" + df["vertical_zone"]
    df["token_role_zone_side"] = (
        df["role"].astype(str) + "_" + df["vertical_zone"] + "_" + df["horizontal_zone"]
    )
    return df


def make_official_layouts(
    block_df: pd.DataFrame, doc_ids: list[str], category_column: str
) -> tuple[dict[str, dict], dict[str, int]]:
    categories = sorted(block_df[category_column].astype(str).unique())
    category_map = {category: index for index, category in enumerate(categories)}
    layouts: dict[str, dict] = {}
    for doc_id in doc_ids:
        subset = block_df[block_df["document_id"] == doc_id].sort_values(
            ["page_index", "block_index"]
        )
        bboxes = []
        labels = []
        for row in subset.itertuples(index=False):
            bboxes.append([float(row.cx_norm), float(row.cy_norm), float(row.width_norm), float(row.height_norm)])
            labels.append(category_map[str(getattr(row, category_column))])
        layouts[doc_id] = {"bbox": bboxes, "category": labels}
    return layouts, category_map


def official_ltsim_space(
    name: str,
    block_df: pd.DataFrame,
    doc_ids: list[str],
    category_column: str,
    compute_lt_sim_for_layout_pair: Any,
    positional_weight: float,
) -> tuple[DistanceSpace, dict[str, int]]:
    layouts, category_map = make_official_layouts(block_df, doc_ids, category_column)
    n_docs = len(doc_ids)
    similarity = np.eye(n_docs, dtype=float)
    for i in range(n_docs):
        for j in range(i + 1, n_docs):
            score = float(
                compute_lt_sim_for_layout_pair(
                    layouts[doc_ids[i]],
                    layouts[doc_ids[j]],
                    positional_weight=positional_weight,
                    g_iou=True,
                )
            )
            similarity[i, j] = score
            similarity[j, i] = score
    distance = 1.0 - similarity
    np.fill_diagonal(distance, 0.0)
    return DistanceSpace(name=name, method_family="Official LTSim", distance=distance, similarity=similarity), category_map


def cxcywh_to_ltrb(row: pd.Series) -> np.ndarray:
    return np.array([row["x1_norm"], row["y1_norm"], row["x2_norm"], row["y2_norm"]], dtype=float)


def box_iou(left: np.ndarray, right: np.ndarray) -> float:
    x1 = max(left[0], right[0])
    y1 = max(left[1], right[1])
    x2 = min(left[2], right[2])
    y2 = min(left[3], right[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    left_area = max(0.0, left[2] - left[0]) * max(0.0, left[3] - left[1])
    right_area = max(0.0, right[2] - right[0]) * max(0.0, right[3] - right[1])
    union = left_area + right_area - inter
    return inter / union if union else 0.0


def layout_rag_block_similarity(left: pd.Series, right: pd.Series, mode: str) -> float:
    left_box = cxcywh_to_ltrb(left)
    right_box = cxcywh_to_ltrb(right)
    iou = box_iou(left_box, right_box)
    center_dist = math.sqrt(
        (float(left["cx_norm"]) - float(right["cx_norm"])) ** 2
        + (float(left["cy_norm"]) - float(right["cy_norm"])) ** 2
    ) / math.sqrt(2.0)
    center_sim = 1.0 - min(center_dist, 1.0)
    area_diff = abs(float(left["area_fraction"]) - float(right["area_fraction"]))
    area_sim = 1.0 - min(area_diff, 1.0)
    same_type = 1.0 if str(left["type"]) == str(right["type"]) else 0.0
    same_family = 1.0 if str(left["family"]) == str(right["family"]) else 0.0
    same_zone = 1.0 if str(left["vertical_zone"]) == str(right["vertical_zone"]) else 0.0
    same_cell = 1.0 if str(left["primary_cell"]) == str(right["primary_cell"]) else 0.0

    if mode == "geometry":
        return 0.45 * iou + 0.35 * center_sim + 0.20 * area_sim
    if mode == "type_geometry":
        return 0.35 * same_type + 0.15 * same_family + 0.25 * iou + 0.15 * center_sim + 0.10 * area_sim
    if mode == "type_zone_geometry":
        return (
            0.30 * same_type
            + 0.10 * same_family
            + 0.15 * max(same_zone, same_cell)
            + 0.25 * iou
            + 0.12 * center_sim
            + 0.08 * area_sim
        )
    raise ValueError(mode)


def hungarian_layout_distance(left_df: pd.DataFrame, right_df: pd.DataFrame, mode: str) -> float:
    n_left = len(left_df)
    n_right = len(right_df)
    if n_left == 0 and n_right == 0:
        return 0.0
    if n_left == 0 or n_right == 0:
        return 1.0
    sim = np.zeros((n_left, n_right), dtype=float)
    for i, (_, left) in enumerate(left_df.iterrows()):
        for j, (_, right) in enumerate(right_df.iterrows()):
            sim[i, j] = layout_rag_block_similarity(left, right, mode)
    rows, cols = linear_sum_assignment(-sim)
    matched = float(sim[rows, cols].sum())
    normalized = matched / max(n_left, n_right)
    return 1.0 - normalized


def pairwise_hungarian_space(
    name: str, block_df: pd.DataFrame, doc_ids: list[str], mode: str
) -> DistanceSpace:
    blocks_by_doc = {
        doc_id: block_df[block_df["document_id"] == doc_id].reset_index(drop=True)
        for doc_id in doc_ids
    }
    n_docs = len(doc_ids)
    distance = np.zeros((n_docs, n_docs), dtype=float)
    for i in range(n_docs):
        for j in range(i + 1, n_docs):
            value = hungarian_layout_distance(blocks_by_doc[doc_ids[i]], blocks_by_doc[doc_ids[j]], mode)
            distance[i, j] = value
            distance[j, i] = value
    return DistanceSpace(name=name, method_family="LayoutRAG-style Hungarian", distance=distance)


def build_slot_signatures(block_df: pd.DataFrame, doc_ids: list[str]) -> pd.DataFrame:
    rows = []
    for doc_id in doc_ids:
        subset = block_df[block_df["document_id"] == doc_id].sort_values(
            ["cy_norm", "cx_norm", "page_index", "block_index"]
        )
        rows.append(
            {
                "document_id": doc_id,
                "signature_type_zone": json.dumps(subset["token_type_zone"].tolist()),
                "signature_role_zone": json.dumps(subset["token_role_zone"].tolist()),
                "signature_role_zone_side": json.dumps(subset["token_role_zone_side"].tolist()),
            }
        )
    return pd.DataFrame(rows)


def token_parts(token: str) -> tuple[str, str, str]:
    parts = token.split("_")
    if len(parts) >= 3 and parts[-1] in {"left", "center", "right"}:
        return "_".join(parts[:-2]), parts[-2], parts[-1]
    if len(parts) >= 2:
        return "_".join(parts[:-1]), parts[-1], ""
    return token, "", ""


def substitution_cost(left: str, right: str) -> float:
    if left == right:
        return 0.0
    left_role, left_zone, left_side = token_parts(left)
    right_role, right_zone, right_side = token_parts(right)
    cost = 1.0
    if left_role == right_role:
        cost -= 0.45
    else:
        left_family = token_semantic_family(left_role)
        right_family = token_semantic_family(right_role)
        if left_family != "other" and left_family == right_family:
            cost -= 0.20
    if left_zone and left_zone == right_zone:
        cost -= 0.25
    if left_side and left_side == right_side:
        cost -= 0.10
    return max(0.15, cost)


def weighted_edit_distance(left_tokens: list[str], right_tokens: list[str]) -> float:
    n = len(left_tokens)
    m = len(right_tokens)
    if n == 0 and m == 0:
        return 0.0
    dp = np.zeros((n + 1, m + 1), dtype=float)
    insert_delete_cost = 0.8
    for i in range(1, n + 1):
        dp[i, 0] = i * insert_delete_cost
    for j in range(1, m + 1):
        dp[0, j] = j * insert_delete_cost
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dp[i, j] = min(
                dp[i - 1, j] + insert_delete_cost,
                dp[i, j - 1] + insert_delete_cost,
                dp[i - 1, j - 1] + substitution_cost(left_tokens[i - 1], right_tokens[j - 1]),
            )
    return float(dp[n, m] / max(n, m))


def slot_signature_space(
    name: str, signatures: pd.DataFrame, doc_ids: list[str], column: str
) -> DistanceSpace:
    tokens_by_doc = {
        row.document_id: json.loads(getattr(row, column))
        for row in signatures.itertuples(index=False)
    }
    n_docs = len(doc_ids)
    distance = np.zeros((n_docs, n_docs), dtype=float)
    for i in range(n_docs):
        for j in range(i + 1, n_docs):
            value = weighted_edit_distance(tokens_by_doc[doc_ids[i]], tokens_by_doc[doc_ids[j]])
            distance[i, j] = value
            distance[j, i] = value
    return DistanceSpace(name=name, method_family="Slot-signature edit distance", distance=distance)


def nonconstant_numeric_frame(df: pd.DataFrame) -> pd.DataFrame:
    numeric = df.select_dtypes(include=[np.number]).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return numeric[[column for column in numeric.columns if numeric[column].nunique() > 1]].astype(float)


def build_block_matrix(block_df: pd.DataFrame) -> np.ndarray:
    numeric = block_df[
        [
            "score",
            "x1_norm",
            "y1_norm",
            "x2_norm",
            "y2_norm",
            "cx_norm",
            "cy_norm",
            "area_fraction",
            "width_norm",
            "height_norm",
        ]
    ].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    onehots = [
        pd.get_dummies(block_df["type"].astype(str), prefix="type", dtype=float),
        pd.get_dummies(block_df["role"].astype(str), prefix="role", dtype=float),
        pd.get_dummies(block_df["primary_cell"].astype(str), prefix="cell", dtype=float),
        pd.get_dummies(block_df["vertical_zone"].astype(str), prefix="zone", dtype=float),
    ]
    coverage = pd.DataFrame(
        block_df["coverage_vector_2x3"].map(parse_coverage_vector).tolist(),
        columns=[f"coverage_{cell}" for cell in CELL_ORDER_2X3],
    )
    raw = pd.concat([numeric.reset_index(drop=True), coverage] + onehots, axis=1)
    return StandardScaler().fit_transform(nonconstant_numeric_frame(raw))


def colchunk_role_histogram_spaces(
    block_df: pd.DataFrame, doc_df: pd.DataFrame, role_counts: list[int]
) -> tuple[list[VectorSpace], pd.DataFrame]:
    block_matrix = build_block_matrix(block_df)
    doc_ids = doc_df["document_id"].astype(str).tolist()
    spaces: list[VectorSpace] = []
    profile_rows = []
    major_counts = doc_df.set_index("document_id")["major_block_count"].replace(0, np.nan)
    for n_roles in role_counts:
        role_labels = AgglomerativeClustering(n_clusters=n_roles, linkage="ward").fit_predict(block_matrix)
        role_df = block_df[["document_id", "type", "role", "primary_cell", "area_fraction", "cx_norm", "cy_norm"]].copy()
        role_df["role_cluster"] = role_labels
        hist = pd.DataFrame(index=doc_ids)
        for role_id in range(n_roles):
            subset = role_df[role_df["role_cluster"] == role_id]
            counts = subset.groupby("document_id").size()
            areas = subset.groupby("document_id")["area_fraction"].sum()
            hist[f"role_count_{role_id}"] = [float(counts.get(doc_id, 0.0)) for doc_id in doc_ids]
            hist[f"role_area_{role_id}"] = [float(areas.get(doc_id, 0.0)) for doc_id in doc_ids]
            hist[f"role_count_norm_{role_id}"] = [
                float(counts.get(doc_id, 0.0)) / float(major_counts.loc[doc_id]) for doc_id in doc_ids
            ]
            profile_rows.append(
                {
                    "role_count": n_roles,
                    "role_cluster": role_id,
                    "block_count": len(subset),
                    "top_type": mode_or_blank(subset["type"]),
                    "top_role": mode_or_blank(subset["role"]),
                    "top_primary_cell": mode_or_blank(subset["primary_cell"]),
                    "mean_area_fraction": subset["area_fraction"].mean(),
                    "mean_cx_norm": subset["cx_norm"].mean(),
                    "mean_cy_norm": subset["cy_norm"].mean(),
                }
            )
        spaces.append(
            VectorSpace(
                name=f"colchunk_hac_rolehist_{n_roles}",
                method_family="ColChunk-style HAC role histogram",
                features=hist.reset_index(drop=True),
            )
        )
    return spaces, pd.DataFrame(profile_rows)


def graph_feature_space(block_df: pd.DataFrame, doc_df: pd.DataFrame) -> VectorSpace:
    doc_ids = doc_df["document_id"].astype(str).tolist()
    rows = []
    for doc_id in doc_ids:
        subset = block_df[block_df["document_id"] == doc_id].reset_index(drop=True)
        row: dict[str, float] = {"node_count": float(len(subset))}
        for family in sorted(set(FAMILIES) | {"other"}):
            row[f"nodes_family_{family}"] = float((subset["family"] == family).sum())
        for role in sorted(subset["role"].unique()):
            row[f"nodes_role_{role}"] = float((subset["role"] == role).sum())
        above = below = left_of = right_of = same_row = same_col = overlaps = aligned_x = aligned_y = 0
        text_visual_edges = data_data_edges = 0
        for i, j in itertools.combinations(range(len(subset)), 2):
            a = subset.iloc[i]
            b = subset.iloc[j]
            if a["cy_norm"] < b["cy_norm"]:
                above += 1
            else:
                below += 1
            if a["cx_norm"] < b["cx_norm"]:
                left_of += 1
            else:
                right_of += 1
            if abs(float(a["cy_norm"]) - float(b["cy_norm"])) < 0.08:
                same_row += 1
            if abs(float(a["cx_norm"]) - float(b["cx_norm"])) < 0.08:
                same_col += 1
            if abs(float(a["x1_norm"]) - float(b["x1_norm"])) < 0.03 or abs(float(a["x2_norm"]) - float(b["x2_norm"])) < 0.03:
                aligned_x += 1
            if abs(float(a["y1_norm"]) - float(b["y1_norm"])) < 0.03 or abs(float(a["y2_norm"]) - float(b["y2_norm"])) < 0.03:
                aligned_y += 1
            if box_iou(cxcywh_to_ltrb(a), cxcywh_to_ltrb(b)) > 0:
                overlaps += 1
            families = {str(a["family"]), str(b["family"])}
            if families == {"text", "visual"}:
                text_visual_edges += 1
            if families == {"data"}:
                data_data_edges += 1
        pair_count = max(1, len(subset) * (len(subset) - 1) / 2)
        for key, value in {
            "above_edges": above,
            "below_edges": below,
            "left_edges": left_of,
            "right_edges": right_of,
            "same_row_edges": same_row,
            "same_col_edges": same_col,
            "overlap_edges": overlaps,
            "aligned_x_edges": aligned_x,
            "aligned_y_edges": aligned_y,
            "text_visual_edges": text_visual_edges,
            "data_data_edges": data_data_edges,
        }.items():
            row[key] = float(value)
            row[f"{key}_norm"] = float(value) / pair_count
        rows.append(row)
    return VectorSpace(
        name="layoutgkn_lite_graph_features",
        method_family="LayoutGKN-lite graph features",
        features=pd.DataFrame(rows).fillna(0.0),
    )


def design_feature_space(block_df: pd.DataFrame, doc_df: pd.DataFrame) -> VectorSpace:
    doc_ids = doc_df["document_id"].astype(str).tolist()
    rows = []
    for doc_id in doc_ids:
        subset = block_df[block_df["document_id"] == doc_id].reset_index(drop=True)
        areas = subset["area_fraction"].to_numpy(dtype=float)
        row: dict[str, float] = {
            "block_count": float(len(subset)),
            "mean_area": float(np.mean(areas)) if len(areas) else 0.0,
            "max_area": float(np.max(areas)) if len(areas) else 0.0,
            "area_entropy": entropy_from_values(areas),
            "top_area": float(subset[subset["vertical_zone"] == "top"]["area_fraction"].sum()),
            "middle_area": float(subset[subset["vertical_zone"] == "middle"]["area_fraction"].sum()),
            "bottom_area": float(subset[subset["vertical_zone"] == "bottom"]["area_fraction"].sum()),
            "left_area": float(subset[subset["horizontal_zone"] == "left"]["area_fraction"].sum()),
            "center_area": float(subset[subset["horizontal_zone"] == "center"]["area_fraction"].sum()),
            "right_area": float(subset[subset["horizontal_zone"] == "right"]["area_fraction"].sum()),
        }
        row["vertical_balance"] = 1.0 - abs(row["top_area"] - row["bottom_area"])
        row["horizontal_balance"] = 1.0 - abs(row["left_area"] - row["right_area"])
        row["center_dominance"] = row["center_area"]
        align_pairs = overlap_pairs = total_pairs = 0
        nearest_distances = []
        for i, j in itertools.combinations(range(len(subset)), 2):
            a = subset.iloc[i]
            b = subset.iloc[j]
            total_pairs += 1
            if (
                abs(float(a["x1_norm"]) - float(b["x1_norm"])) < 0.03
                or abs(float(a["x2_norm"]) - float(b["x2_norm"])) < 0.03
                or abs(float(a["cx_norm"]) - float(b["cx_norm"])) < 0.03
                or abs(float(a["y1_norm"]) - float(b["y1_norm"])) < 0.03
                or abs(float(a["y2_norm"]) - float(b["y2_norm"])) < 0.03
                or abs(float(a["cy_norm"]) - float(b["cy_norm"])) < 0.03
            ):
                align_pairs += 1
            if box_iou(cxcywh_to_ltrb(a), cxcywh_to_ltrb(b)) > 0:
                overlap_pairs += 1
            nearest_distances.append(
                math.sqrt((float(a["cx_norm"]) - float(b["cx_norm"])) ** 2 + (float(a["cy_norm"]) - float(b["cy_norm"])) ** 2)
            )
        total_pairs = max(1, total_pairs)
        row["alignment_score"] = align_pairs / total_pairs
        row["overlap_score"] = overlap_pairs / total_pairs
        row["mean_pair_center_distance"] = float(np.mean(nearest_distances)) if nearest_distances else 0.0
        rows.append(row)
    return VectorSpace(
        name="design_principle_geometry_features",
        method_family="PRISM/LayoutRectifier-style design features",
        features=pd.DataFrame(rows).fillna(0.0),
    )


def entropy_from_values(values: np.ndarray) -> float:
    values = values[values > 0]
    if len(values) <= 1:
        return 0.0
    probs = values / values.sum()
    return float(-np.sum(probs * np.log(probs)) / math.log(len(probs)))


def mode_or_blank(series: pd.Series) -> str:
    if series.empty:
        return ""
    mode = series.astype(str).mode()
    return "" if mode.empty else str(mode.iloc[0])


def distance_to_similarity(distance: np.ndarray) -> np.ndarray:
    nonzero = distance[distance > 0]
    sigma = float(np.median(nonzero)) if len(nonzero) else 1.0
    sigma = max(sigma, 1e-6)
    sim = np.exp(-(distance**2) / (2 * sigma**2))
    np.fill_diagonal(sim, 1.0)
    return sim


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
    return np.argmin(distance[:, medoids], axis=1), medoids


def kmedoids_precomputed(distance: np.ndarray, k: int, seed: int, max_iter: int = 100) -> np.ndarray:
    labels, _ = kmedoids_fit_precomputed(distance, k=k, seed=seed, max_iter=max_iter)
    return labels


def chartgalaxy_template_spaces(
    base_space: DistanceSpace, template_counts: list[int]
) -> list[VectorSpace]:
    """Represent layouts by similarity to discovered LTSim medoid templates."""
    spaces: list[VectorSpace] = []
    similarity = (
        base_space.similarity
        if base_space.similarity is not None
        else distance_to_similarity(base_space.distance)
    )
    for template_count in template_counts:
        labels, medoids = kmedoids_fit_precomputed(
            base_space.distance, k=template_count, seed=SEEDS[0]
        )
        template_distances = base_space.distance[:, medoids]
        template_similarities = similarity[:, medoids]
        sorted_distances = np.sort(template_distances, axis=1)
        nearest_distance = sorted_distances[:, 0]
        second_nearest_distance = (
            sorted_distances[:, 1] if template_count > 1 else sorted_distances[:, 0]
        )
        distance_margin = second_nearest_distance - nearest_distance
        sim_denominator = np.maximum(template_similarities.sum(axis=1, keepdims=True), 1e-9)
        sim_probs = template_similarities / sim_denominator
        entropy_denominator = math.log(template_count) if template_count > 1 else 1.0
        template_entropy = -np.sum(sim_probs * np.log(np.maximum(sim_probs, 1e-9)), axis=1)
        template_entropy = template_entropy / entropy_denominator
        features = pd.DataFrame(
            {
                **{
                    f"template_{idx}_distance": template_distances[:, idx]
                    for idx in range(template_count)
                },
                **{
                    f"template_{idx}_similarity": template_similarities[:, idx]
                    for idx in range(template_count)
                },
                "nearest_template_distance": nearest_distance,
                "template_distance_margin": distance_margin,
                "template_entropy": template_entropy,
            }
        )
        nearest_template = pd.get_dummies(
            pd.Series(labels).astype(str), prefix="nearest_template", dtype=float
        )
        features = pd.concat([features, nearest_template], axis=1)
        spaces.append(
            VectorSpace(
                name=f"chartgalaxy_ltsim_template_features_{template_count}",
                method_family="ChartGalaxy-style LTSim template discovery",
                features=features,
            )
        )
    return spaces


def noise_mask(labels: np.ndarray) -> np.ndarray:
    return pd.Series(labels).astype(str).to_numpy() == "-1"


def encode_labels(labels: np.ndarray) -> np.ndarray:
    return pd.factorize(pd.Series(labels).astype(str), sort=True)[0]


def safe_silhouette_distance(distance: np.ndarray, labels: np.ndarray) -> float:
    labels = np.asarray(labels)
    valid = ~noise_mask(labels)
    if not valid.any():
        return np.nan
    encoded = encode_labels(labels[valid])
    if len(set(encoded)) < 2 or len(encoded) <= len(set(encoded)):
        return np.nan
    try:
        return float(silhouette_score(distance[np.ix_(valid, valid)], encoded, metric="precomputed"))
    except Exception:
        return np.nan


def safe_silhouette_vector(features: np.ndarray, labels: np.ndarray) -> float:
    labels = np.asarray(labels)
    valid = ~noise_mask(labels)
    if not valid.any():
        return np.nan
    encoded = encode_labels(labels[valid])
    if len(set(encoded)) < 2 or len(encoded) <= len(set(encoded)):
        return np.nan
    try:
        return float(silhouette_score(features[valid], encoded))
    except Exception:
        return np.nan


def cluster_purity(labels: np.ndarray, reference: pd.Series) -> float:
    labels = np.asarray(labels)
    valid = ~noise_mask(labels)
    if not valid.any():
        return np.nan
    df = pd.DataFrame({"cluster": labels[valid].astype(str), "reference": reference[valid].astype(str)})
    total = len(df)
    majority_sum = 0
    for _, cluster_df in df.groupby("cluster"):
        majority_sum += cluster_df["reference"].value_counts().max()
    return float(majority_sum / total) if total else np.nan


def label_distribution(labels: np.ndarray) -> dict[str, Any]:
    labels = np.asarray(labels)
    noise = noise_mask(labels)
    valid = pd.Series(labels[~noise]).astype(str)
    counts = valid.value_counts()
    cluster_count = int(len(counts))
    if cluster_count:
        sizes = counts.to_numpy(dtype=float)
        probs = sizes / sizes.sum()
        entropy = -float(np.sum(probs * np.log(probs))) / math.log(cluster_count) if cluster_count > 1 else 0.0
        smallest = int(sizes.min())
        largest = int(sizes.max())
        largest_share = float(largest / len(labels))
    else:
        entropy = np.nan
        smallest = 0
        largest = 0
        largest_share = np.nan
    return {
        "cluster_count": cluster_count,
        "noise_count": int(noise.sum()),
        "noise_fraction": float(noise.mean()),
        "smallest_cluster": smallest,
        "largest_cluster": largest,
        "largest_cluster_share": largest_share,
        "cluster_balance_entropy": entropy,
    }


def stability_ari(label_runs: list[np.ndarray]) -> float:
    if len(label_runs) < 2:
        return 1.0
    return float(
        np.mean(
            [
                adjusted_rand_score(left.astype(str), right.astype(str))
                for left, right in itertools.combinations(label_runs, 2)
            ]
        )
    )


def candidate_id(method: str, space: str, params: dict[str, Any]) -> str:
    raw = f"{method}_{space}_{json.dumps(params, sort_keys=True)}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    slug = re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_").lower()
    return f"{slug[:100]}_{digest}"


def record_result(
    records: list[dict[str, Any]],
    labels_by_candidate: dict[str, np.ndarray],
    doc_df: pd.DataFrame,
    method: str,
    method_family: str,
    space_name: str,
    params: dict[str, Any],
    labels: np.ndarray,
    label_runs: list[np.ndarray],
    silhouette: float,
) -> None:
    cid = candidate_id(method, space_name, params)
    distribution = label_distribution(labels)
    records.append(
        {
            "candidate_id": cid,
            "method": method,
            "method_family": method_family,
            "space": space_name,
            "params": json.dumps(params, sort_keys=True),
            **distribution,
            "silhouette": silhouette,
            "dominant_type_purity": cluster_purity(labels, doc_df["dominant_type_by_area"]),
            "dominant_family_purity": cluster_purity(labels, doc_df["dominant_family_by_area"]),
            "target_taxonomy_purity": cluster_purity(labels, doc_df["target_taxonomy_proxy"]),
            "stability_ari": stability_ari(label_runs),
        }
    )
    labels_by_candidate[cid] = np.asarray(labels)


def run_distance_clustering(
    doc_df: pd.DataFrame,
    spaces: list[DistanceSpace],
    k_values: list[int],
    hdbscan_lib: Any,
    quick: bool,
) -> tuple[list[dict[str, Any]], dict[str, np.ndarray]]:
    records: list[dict[str, Any]] = []
    labels_by_candidate: dict[str, np.ndarray] = {}
    seeds = SEEDS[:3] if quick else SEEDS
    for space in spaces:
        similarity = space.similarity if space.similarity is not None else distance_to_similarity(space.distance)
        for k in k_values:
            labels = AgglomerativeClustering(n_clusters=k, metric="precomputed", linkage="average").fit_predict(space.distance)
            record_result(
                records,
                labels_by_candidate,
                doc_df,
                "Agglomerative precomputed",
                space.method_family,
                space.name,
                {"k": k, "linkage": "average"},
                labels,
                [labels],
                safe_silhouette_distance(space.distance, labels),
            )

            spectral_runs = [
                SpectralClustering(
                    n_clusters=k,
                    affinity="precomputed",
                    assign_labels="kmeans",
                    random_state=seed,
                    n_init=20,
                ).fit_predict(similarity)
                for seed in seeds
            ]
            record_result(
                records,
                labels_by_candidate,
                doc_df,
                "Spectral precomputed",
                space.method_family,
                space.name,
                {"k": k, "affinity": "precomputed"},
                spectral_runs[0],
                spectral_runs,
                safe_silhouette_distance(space.distance, spectral_runs[0]),
            )

            kmedoids_runs = [kmedoids_precomputed(space.distance, k=k, seed=seed) for seed in seeds]
            record_result(
                records,
                labels_by_candidate,
                doc_df,
                "K-Medoids precomputed",
                space.method_family,
                space.name,
                {"k": k, "implementation": "local_pam"},
                kmedoids_runs[0],
                kmedoids_runs,
                safe_silhouette_distance(space.distance, kmedoids_runs[0]),
            )

        if hdbscan_lib is not None:
            min_cluster_sizes = [5, 8, 12] if not quick else [5]
            min_samples_values = [None, 3, 5] if not quick else [None]
            for min_cluster_size, min_samples in itertools.product(min_cluster_sizes, min_samples_values):
                labels = hdbscan_lib.HDBSCAN(
                    min_cluster_size=min_cluster_size,
                    min_samples=min_samples,
                    metric="precomputed",
                ).fit_predict(space.distance)
                record_result(
                    records,
                    labels_by_candidate,
                    doc_df,
                    "HDBSCAN precomputed",
                    space.method_family,
                    space.name,
                    {"min_cluster_size": min_cluster_size, "min_samples": min_samples},
                    labels,
                    [labels],
                    safe_silhouette_distance(space.distance, labels),
                )
    return records, labels_by_candidate


def run_vector_clustering(
    doc_df: pd.DataFrame,
    spaces: list[VectorSpace],
    k_values: list[int],
    hdbscan_lib: Any,
    quick: bool,
) -> tuple[list[dict[str, Any]], dict[str, np.ndarray]]:
    records: list[dict[str, Any]] = []
    labels_by_candidate: dict[str, np.ndarray] = {}
    seeds = SEEDS[:3] if quick else SEEDS
    for space in spaces:
        raw = nonconstant_numeric_frame(space.features)
        X = StandardScaler().fit_transform(raw)
        for k in k_values:
            kmeans_runs = [
                KMeans(n_clusters=k, n_init=30, random_state=seed).fit_predict(X)
                for seed in seeds
            ]
            record_result(
                records,
                labels_by_candidate,
                doc_df,
                "K-Means vector",
                space.method_family,
                space.name,
                {"k": k},
                kmeans_runs[0],
                kmeans_runs,
                safe_silhouette_vector(X, kmeans_runs[0]),
            )

            labels = AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(X)
            record_result(
                records,
                labels_by_candidate,
                doc_df,
                "Agglomerative vector",
                space.method_family,
                space.name,
                {"k": k, "linkage": "ward"},
                labels,
                [labels],
                safe_silhouette_vector(X, labels),
            )

            n_neighbors = min(10, len(doc_df) - 1)
            spectral_runs = [
                SpectralClustering(
                    n_clusters=k,
                    affinity="nearest_neighbors",
                    n_neighbors=n_neighbors,
                    assign_labels="kmeans",
                    random_state=seed,
                    n_init=20,
                ).fit_predict(X)
                for seed in seeds
            ]
            record_result(
                records,
                labels_by_candidate,
                doc_df,
                "Spectral vector",
                space.method_family,
                space.name,
                {"k": k, "affinity": "nearest_neighbors", "n_neighbors": n_neighbors},
                spectral_runs[0],
                spectral_runs,
                safe_silhouette_vector(X, spectral_runs[0]),
            )

        if hdbscan_lib is not None:
            for min_cluster_size in ([5, 8, 12] if not quick else [5]):
                labels = hdbscan_lib.HDBSCAN(min_cluster_size=min_cluster_size, min_samples=None).fit_predict(X)
                record_result(
                    records,
                    labels_by_candidate,
                    doc_df,
                    "HDBSCAN vector",
                    space.method_family,
                    space.name,
                    {"min_cluster_size": min_cluster_size, "min_samples": None},
                    labels,
                    [labels],
                    safe_silhouette_vector(X, labels),
                )
    return records, labels_by_candidate


def infer_profile_name(row: pd.Series) -> str:
    text_area = float(row.get("family_text_area_mean", 0.0))
    visual_area = float(row.get("family_visual_area_mean", 0.0))
    data_area = float(row.get("family_data_area_mean", 0.0))
    data_count = float(row.get("family_data_count_mean", 0.0))
    major_count = float(row.get("major_block_count_mean", 0.0))
    if str(row["cluster_label"]) == "-1":
        return "outlier_noise"
    if data_count >= 2 or data_area >= 0.25:
        return "comparison_dashboard"
    if visual_area >= 0.35 and visual_area >= max(text_area, data_area):
        return "spatial_contextualizer"
    if major_count <= 8 and text_area >= 0.15 and visual_area <= 0.18 and data_area <= 0.10:
        return "status_alert"
    return "narrative_infographic"


def build_profiles(
    doc_df: pd.DataFrame,
    labels_by_candidate: dict[str, np.ndarray],
    selected_results: pd.DataFrame,
) -> pd.DataFrame:
    profile_columns = [
        "major_block_count",
        "family_text_area",
        "family_visual_area",
        "family_data_area",
        "family_chrome_area",
        "family_text_count",
        "family_visual_count",
        "family_data_count",
        "family_chrome_count",
    ]
    rows = []
    for result in selected_results.itertuples(index=False):
        labels = labels_by_candidate[result.candidate_id]
        tmp = doc_df[
            ["document_id", "dominant_type_by_area", "dominant_family_by_area", "target_taxonomy_proxy"]
            + profile_columns
        ].copy()
        tmp["cluster_label"] = labels.astype(str)
        for cluster_label, cluster_df in tmp.groupby("cluster_label", sort=True):
            row: dict[str, Any] = {
                "candidate_id": result.candidate_id,
                "method": result.method,
                "method_family": result.method_family,
                "space": result.space,
                "params": result.params,
                "cluster_label": cluster_label,
                "size": len(cluster_df),
                "dominant_type_mode": mode_or_blank(cluster_df["dominant_type_by_area"]),
                "dominant_family_mode": mode_or_blank(cluster_df["dominant_family_by_area"]),
                "target_taxonomy_mode": mode_or_blank(cluster_df["target_taxonomy_proxy"]),
                "example_documents": ", ".join(cluster_df["document_id"].astype(str).head(8)),
            }
            for column in profile_columns:
                row[f"{column}_mean"] = float(cluster_df[column].mean())
            rows.append(row)
    profiles = pd.DataFrame(rows)
    if not profiles.empty:
        profiles["inferred_cluster_name"] = profiles.apply(infer_profile_name, axis=1)
    return profiles
