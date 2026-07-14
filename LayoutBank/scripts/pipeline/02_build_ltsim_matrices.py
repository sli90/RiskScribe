#!/usr/bin/env python
"""Build layout-only and type-aware LTSim matrices."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


SRC_DIR = Path(__file__).resolve().parents[2] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from layoutbank import ltsim as ltsim_pipeline  # noqa: E402

PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build Phase 1 LTSim matrices.")
    parser.add_argument(
        "--document-csv",
        default=str(PACKAGE_ROOT / "data" / "processed" / "mineru_features" / "mineru_layout_document_features_410.csv"),
    )
    parser.add_argument(
        "--block-csv",
        default=str(PACKAGE_ROOT / "data" / "processed" / "mineru_features" / "mineru_layout_block_positions_410.csv"),
    )
    parser.add_argument(
        "--output-dir",
        default=str(PACKAGE_ROOT / "outputs" / "ltsim_matrices"),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    ltsim_pipeline.DOC_CSV = Path(args.document_csv)
    ltsim_pipeline.BLOCK_CSV = Path(args.block_csv)
    ltsim_pipeline.OUT_DIR = output_dir
    ltsim_pipeline.LTSIM_ROOT = PACKAGE_ROOT / "third_party" / "official_ltsim"

    doc_df, block_df = ltsim_pipeline.load_inputs()
    _, metadata = ltsim_pipeline.build_ltsim_spaces(doc_df, block_df)
    metadata.to_csv(output_dir / "ltsim_space_metadata.csv", index=False)
    print(f"Wrote LTSim matrices to {output_dir}")


if __name__ == "__main__":
    main()
