#!/usr/bin/env python
"""Build the frozen 279- and 36-feature LayoutBank matrices."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from layoutbank import features as feature_pipeline  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Rebuild full/reduced layout and composition feature matrices "
            "from the MinerU document and block tables."
        )
    )
    parser.add_argument(
        "--document-csv",
        type=Path,
        default=ROOT
        / "data"
        / "features"
        / "mineru_layout_document_features_410.csv",
    )
    parser.add_argument(
        "--block-csv",
        type=Path,
        default=ROOT
        / "data"
        / "features"
        / "mineru_layout_block_positions_410.csv",
    )
    parser.add_argument(
        "--schema-csv",
        type=Path,
        default=ROOT
        / "data"
        / "features"
        / "selected_groups_combined_features.csv",
    )
    parser.add_argument(
        "--inventory-csv",
        type=Path,
        default=ROOT
        / "data"
        / "features"
        / "feature_inventory_categorized.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs" / "preprocessing" / "feature_matrices",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    feature_pipeline.DOC_CSV = args.document_csv.resolve()
    feature_pipeline.BLOCK_CSV = args.block_csv.resolve()
    feature_pipeline.FULL_SCHEMA_CSV = args.schema_csv.resolve()
    feature_pipeline.FULL_INVENTORY_CSV = args.inventory_csv.resolve()

    document_frame, block_frame = feature_pipeline.load_inputs()
    metadata, spaces, feature_inventory = feature_pipeline.build_feature_spaces(
        document_frame,
        block_frame,
    )
    metadata.to_csv(output_dir / "document_metadata.csv", index=False)
    feature_inventory.to_csv(output_dir / "feature_inventory.csv", index=False)

    rows = []
    for space in spaces.values():
        matrix = pd.concat(
            [
                metadata.reset_index(drop=True),
                space.raw.reset_index(drop=True),
            ],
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
    pd.DataFrame(rows).to_csv(
        output_dir / "feature_space_metadata.csv",
        index=False,
    )
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
