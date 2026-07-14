#!/usr/bin/env python
"""Build fixed-length feature matrices from MinerU layout CSVs."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd


SRC_DIR = Path(__file__).resolve().parents[2] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from layoutbank import features as feature_pipeline  # noqa: E402

PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build Phase 1 feature matrices.")
    parser.add_argument(
        "--document-csv",
        default=str(PACKAGE_ROOT / "data" / "processed" / "mineru_features" / "mineru_layout_document_features_410.csv"),
    )
    parser.add_argument(
        "--block-csv",
        default=str(PACKAGE_ROOT / "data" / "processed" / "mineru_features" / "mineru_layout_block_positions_410.csv"),
    )
    parser.add_argument(
        "--schema-csv",
        default=str(PACKAGE_ROOT / "data" / "processed" / "feature_schema" / "selected_groups_combined_features.csv"),
    )
    parser.add_argument(
        "--inventory-csv",
        default=str(PACKAGE_ROOT / "data" / "processed" / "feature_schema" / "feature_inventory_categorized.csv"),
    )
    parser.add_argument(
        "--output-dir",
        default=str(PACKAGE_ROOT / "outputs" / "feature_matrices"),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    feature_pipeline.DOC_CSV = Path(args.document_csv)
    feature_pipeline.BLOCK_CSV = Path(args.block_csv)
    feature_pipeline.FULL_SCHEMA_CSV = Path(args.schema_csv)
    feature_pipeline.FULL_INVENTORY_CSV = Path(args.inventory_csv)

    doc_df, block_df = feature_pipeline.load_inputs()
    metadata, spaces, feature_inventory = feature_pipeline.build_feature_spaces(doc_df, block_df)

    metadata.to_csv(output_dir / "document_metadata.csv", index=False)
    feature_inventory.to_csv(output_dir / "feature_inventory.csv", index=False)

    rows = []
    for space in spaces.values():
        matrix = pd.concat(
            [metadata.reset_index(drop=True), space.raw.reset_index(drop=True)],
            axis=1,
        )
        matrix.to_csv(output_dir / f"{space.name}.csv", index=False)
        rows.append(
            {
                "feature_space": space.name,
                "source_schema": space.source_schema,
                "feature_family": space.feature_family,
                "document_count": int(space.raw.shape[0]),
                "feature_count": int(space.raw.shape[1]),
            }
        )

    pd.DataFrame(rows).to_csv(output_dir / "feature_space_metadata.csv", index=False)
    print(f"Wrote feature matrices to {output_dir}")


if __name__ == "__main__":
    main()
