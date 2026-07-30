#!/usr/bin/env python
"""Discover composition variants inside each selected Level-1 framework."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from layoutbank import features as feature_pipeline  # noqa: E402


VARIANT_LABELS = {
    "visual": "figure-dominant",
    "text": "text-dominant",
    "balanced": "balanced",
    "chrome": "footer/chrome-heavy",
    "mixed": "mixed-composition",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Cluster the 13 composition features within each frozen Level-1 "
            "framework and choose k from {2, 3} by silhouette."
        )
    )
    parser.add_argument(
        "--document-csv",
        type=Path,
        default=ROOT / "data" / "features" / "mineru_layout_document_features_410.csv",
    )
    parser.add_argument(
        "--block-csv",
        type=Path,
        default=ROOT / "data" / "features" / "mineru_layout_block_positions_410.csv",
    )
    parser.add_argument(
        "--full-schema-csv",
        type=Path,
        default=ROOT / "data" / "features" / "selected_groups_combined_features.csv",
    )
    parser.add_argument(
        "--feature-inventory-csv",
        type=Path,
        default=ROOT / "data" / "features" / "feature_inventory_categorized.csv",
    )
    parser.add_argument(
        "--framework-catalog",
        type=Path,
        default=ROOT / "data" / "layoutbank" / "layoutbank_catalog.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs" / "discovery" / "level2",
    )
    parser.add_argument("--candidate-k", nargs="+", type=int, default=[2, 3])
    parser.add_argument("--random-seed", type=int, default=24)
    parser.add_argument("--n-init", type=int, default=50)
    return parser


def choose_variant_label(profile: pd.Series) -> str:
    visual = max(
        float(profile.get("family_visual_count_share", 0.0)),
        float(profile.get("family_visual_area_union_share", 0.0)),
        float(profile.get("image_figure_dominant_area_flag", 0.0)),
    )
    text = max(
        float(profile.get("family_text_count_share", 0.0)),
        float(profile.get("family_text_area_union_share", 0.0)),
        float(profile.get("text_dominant_area_flag", 0.0)),
    )
    chrome = max(
        float(profile.get("family_chrome_count_share", 0.0)),
        float(profile.get("family_chrome_area_union_share", 0.0)),
    )
    if chrome > max(visual, text) and chrome > 0.35:
        return VARIANT_LABELS["chrome"]
    if abs(visual - text) <= 0.15:
        return VARIANT_LABELS["balanced"]
    if visual > text:
        return VARIANT_LABELS["visual"]
    if text > visual:
        return VARIANT_LABELS["text"]
    return VARIANT_LABELS["mixed"]


def cluster_variants(
    matrix: pd.DataFrame,
    feature_columns: list[str],
    candidate_k: list[int],
    random_seed: int,
    n_init: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    scores: list[dict[str, Any]] = []
    assignment_parts: list[pd.DataFrame] = []
    for framework_id, group in matrix.groupby("framework_id", sort=True):
        group = group.reset_index(drop=True)
        scaled = StandardScaler().fit_transform(
            group[feature_columns].to_numpy(dtype=float)
        )
        best: dict[str, Any] | None = None
        for k in candidate_k:
            if len(group) <= k:
                continue
            labels = KMeans(
                n_clusters=k,
                n_init=n_init,
                random_state=random_seed + int(framework_id) * 10 + k,
            ).fit_predict(scaled)
            silhouette = (
                float(silhouette_score(scaled, labels))
                if len(set(labels)) > 1
                else float("nan")
            )
            sizes = pd.Series(labels).value_counts().sort_index()
            row = {
                "framework_id": int(framework_id),
                "candidate_variant_k": int(k),
                "n": int(len(group)),
                "silhouette": silhouette,
                "cluster_sizes": "; ".join(
                    f"{int(label)}={int(size)}"
                    for label, size in sizes.items()
                ),
            }
            scores.append(row)
            if best is None or silhouette > float(best["silhouette"]):
                best = {**row, "labels": labels}
        if best is None:
            raise ValueError(
                f"Framework {framework_id} is too small for candidate k values."
            )
        part = group[
            [
                "document_id",
                "split",
                "framework_id",
                "framework_assignment_source",
                "nearest_level1_medoid",
                "nearest_level1_medoid_distance",
            ]
        ].copy()
        part["variant_id_within_framework"] = np.asarray(
            best["labels"],
            dtype=int,
        )
        part["selected_variant_k"] = int(best["candidate_variant_k"])
        assignment_parts.append(part)
    return pd.DataFrame(scores), pd.concat(assignment_parts, ignore_index=True)


def profile_variants(
    assignments: pd.DataFrame,
    matrix: pd.DataFrame,
    feature_columns: list[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    labeled = assignments.merge(
        matrix[["document_id", *feature_columns]],
        on="document_id",
        how="left",
        validate="one_to_one",
    )
    rows: list[dict[str, Any]] = []
    names: list[dict[str, Any]] = []
    for (framework_id, variant_id), group in labeled.groupby(
        ["framework_id", "variant_id_within_framework"],
        sort=True,
    ):
        framework = labeled[labeled["framework_id"].eq(framework_id)]
        profile_mean = group[feature_columns].mean(numeric_only=True)
        variant_label = choose_variant_label(profile_mean)
        if len(group) < 10:
            variant_label = f"small {variant_label} outlier"
        names.append(
            {
                "framework_id": int(framework_id),
                "variant_id_within_framework": int(variant_id),
                "variant_label": variant_label,
                "framework_variant": (
                    f"Framework {int(framework_id)} - {variant_label}"
                ),
                "n": int(len(group)),
            }
        )
        for feature_name in feature_columns:
            corpus_values = pd.to_numeric(
                labeled[feature_name],
                errors="coerce",
            ).fillna(0.0)
            cutoff = float(corpus_values.median())
            corpus_present = corpus_values.gt(cutoff)
            framework_present = pd.to_numeric(
                framework[feature_name],
                errors="coerce",
            ).fillna(0.0).gt(cutoff)
            variant_present = pd.to_numeric(
                group[feature_name],
                errors="coerce",
            ).fillna(0.0).gt(cutoff)
            corpus_fraction = float(corpus_present.mean())
            framework_fraction = float(framework_present.mean())
            variant_fraction = float(variant_present.mean())
            rows.append(
                {
                    "framework_id": int(framework_id),
                    "variant_id_within_framework": int(variant_id),
                    "variant_label": variant_label,
                    "feature_name": feature_name,
                    "cutoff_rule": f"value > corpus median ({cutoff:.6g})",
                    "variant_percent": variant_fraction * 100.0,
                    "framework_percent": framework_fraction * 100.0,
                    "corpus_percent": corpus_fraction * 100.0,
                    "lift_vs_corpus": (
                        variant_fraction / corpus_fraction
                        if corpus_fraction > 0
                        else float("nan")
                    ),
                    "lift_vs_framework": (
                        variant_fraction / framework_fraction
                        if framework_fraction > 0
                        else float("nan")
                    ),
                    "variant_mean": float(group[feature_name].mean()),
                    "framework_mean": float(framework[feature_name].mean()),
                    "corpus_mean": float(labeled[feature_name].mean()),
                }
            )
    profiles = pd.DataFrame(rows).sort_values(
        [
            "framework_id",
            "variant_id_within_framework",
            "lift_vs_framework",
            "lift_vs_corpus",
            "variant_percent",
        ],
        ascending=[True, True, False, False, False],
    )
    profiles["rank_in_variant"] = profiles.groupby(
        ["framework_id", "variant_id_within_framework"]
    ).cumcount() + 1
    return profiles, pd.DataFrame(names)


def main() -> None:
    args = build_parser().parse_args()
    feature_pipeline.DOC_CSV = args.document_csv
    feature_pipeline.BLOCK_CSV = args.block_csv
    feature_pipeline.FULL_SCHEMA_CSV = args.full_schema_csv
    feature_pipeline.FULL_INVENTORY_CSV = args.feature_inventory_csv
    document_frame, block_frame = feature_pipeline.load_inputs()
    metadata, spaces, _ = feature_pipeline.build_feature_spaces(
        document_frame,
        block_frame,
    )
    composition = spaces["reduced_36_composition"]
    feature_columns = list(composition.columns)
    matrix = pd.concat(
        [
            metadata.reset_index(drop=True),
            composition.raw.reset_index(drop=True),
        ],
        axis=1,
    )
    framework_columns = [
        "document_id",
        "split",
        "framework_id",
        "framework_assignment_source",
        "nearest_level1_medoid",
        "nearest_level1_medoid_distance",
    ]
    framework_catalog = pd.read_csv(args.framework_catalog)[framework_columns]
    matrix = matrix.merge(
        framework_catalog,
        on="document_id",
        how="inner",
        validate="one_to_one",
    )
    scores, assignments = cluster_variants(
        matrix,
        feature_columns,
        list(args.candidate_k),
        args.random_seed,
        args.n_init,
    )
    profiles, names = profile_variants(assignments, matrix, feature_columns)
    assignments = assignments.merge(
        names,
        on=["framework_id", "variant_id_within_framework"],
        how="left",
        validate="many_to_one",
    )
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    scores.to_csv(output_dir / "level2_framework_variant_scores.csv", index=False)
    assignments.to_csv(output_dir / "level2_assignments.csv", index=False)
    profiles.to_csv(output_dir / "level2_variant_profiles.csv", index=False)
    names.to_csv(output_dir / "level2_variant_names.csv", index=False)
    print(
        scores.sort_values(
            ["framework_id", "silhouette"],
            ascending=[True, False],
        )
        .groupby("framework_id")
        .head(1)
        .to_string(index=False)
    )


if __name__ == "__main__":
    main()
