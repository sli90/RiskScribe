#!/usr/bin/env python
"""Build the final LayoutBank catalog from saved Phase 1 outputs."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build layoutbank_catalog.csv.")
    parser.add_argument(
        "--variant-assignments",
        default=str(PACKAGE_ROOT / "outputs" / "framework_bank" / "layoutbank_variant_assignments.csv"),
    )
    parser.add_argument(
        "--medoids-csv",
        default=str(PACKAGE_ROOT / "outputs" / "framework_bank" / "kmedoids_consensus_medoids.csv"),
    )
    parser.add_argument("--manifest-csv", default=str(PACKAGE_ROOT / "data" / "manifest" / "file_index.csv"))
    parser.add_argument("--asset-dir", default=str(PACKAGE_ROOT / "assets" / "infographics_ordered"))
    parser.add_argument("--asset-root", default=str(PACKAGE_ROOT))
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--finalizer", default="k_medoids")
    parser.add_argument("--output", default=str(PACKAGE_ROOT / "outputs" / "framework_bank" / "layoutbank_catalog_rebuilt.csv"))
    return parser.parse_args()


def manifest_id(document_id: str) -> int | None:
    match = re.match(r"^(\d+)_", str(document_id))
    if not match:
        return None
    return int(match.group(1))


def asset_map(asset_dir: Path, package_root: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    if not asset_dir.exists():
        return mapping
    for path in sorted(asset_dir.iterdir()):
        if path.is_file():
            mapping[path.stem] = path.relative_to(package_root).as_posix()
    return mapping


def main() -> None:
    args = parse_args()
    asset_root = Path(args.asset_root)
    output = Path(args.output)

    assignments = pd.read_csv(args.variant_assignments)
    medoids = pd.read_csv(args.medoids_csv)
    manifest = pd.read_csv(args.manifest_csv)

    medoids = medoids[
        (medoids["consensus_finalizer"] == args.finalizer) & (medoids["k"] == args.k)
    ].copy()
    medoids = medoids.rename(
        columns={
            "cluster_id": "framework_id",
            "medoid_document_id": "framework_medoid_document_id",
            "stability_tag": "framework_stability",
            "mean_jaccard": "framework_jaccard",
        }
    )[
        [
            "framework_id",
            "framework_medoid_document_id",
            "framework_stability",
            "framework_jaccard",
        ]
    ]

    manifest_lookup = manifest.set_index("id")["name"].to_dict()
    assets = asset_map(Path(args.asset_dir), asset_root)

    catalog = assignments.merge(medoids, on="framework_id", how="left")
    catalog["manifest_id"] = catalog["document_id"].map(manifest_id)
    catalog["name"] = catalog["manifest_id"].map(manifest_lookup)
    catalog["asset_relative_path"] = catalog["document_id"].map(assets)

    columns = [
        "document_id",
        "name",
        "asset_relative_path",
        "split",
        "framework_id",
        "framework_medoid_document_id",
        "framework_stability",
        "framework_jaccard",
        "variant_id_within_framework",
        "variant_label",
        "framework_variant",
        "selected_variant_k",
        "framework_assignment_source",
        "nearest_level1_medoid",
        "nearest_level1_medoid_distance",
    ]
    catalog = catalog[columns].sort_values("document_id")
    output.parent.mkdir(parents=True, exist_ok=True)
    catalog.to_csv(output, index=False)
    print(f"Wrote {output}")
    print(f"Rows: {len(catalog)}")
    print(f"Missing assets: {catalog['asset_relative_path'].isna().sum()}")


if __name__ == "__main__":
    main()
