#!/usr/bin/env python
"""Build the final framework/variant catalog from frozen discovery outputs."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Join Level-1 medoids and Level-2 variants into LayoutBank."
    )
    parser.add_argument(
        "--variant-assignments",
        type=Path,
        default=ROOT
        / "data"
        / "layoutbank"
        / "layoutbank_variant_assignments.csv",
    )
    parser.add_argument(
        "--medoids-csv",
        type=Path,
        default=ROOT
        / "data"
        / "layoutbank"
        / "kmedoids_consensus_medoids.csv",
    )
    parser.add_argument(
        "--corpus-manifest",
        type=Path,
        default=ROOT / "data" / "corpus_manifest.csv",
    )
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--finalizer", default="k_medoids")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT
        / "outputs"
        / "discovery"
        / "layoutbank"
        / "layoutbank_catalog.csv",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    assignments = pd.read_csv(args.variant_assignments)
    medoids = pd.read_csv(args.medoids_csv)
    manifest = pd.read_csv(args.corpus_manifest)
    manifest = manifest[
        manifest["document_id"].notna()
        & manifest["document_id"].astype(str).str.strip().ne("")
        & manifest["usable"].astype(str).str.lower().eq("true")
    ].copy()
    medoids = medoids[
        medoids["consensus_finalizer"].astype(str).eq(args.finalizer)
        & medoids["k"].eq(args.k)
    ].rename(
        columns={
            "cluster_id": "framework_id",
            "medoid_document_id": "framework_medoid_document_id",
            "stability_tag": "framework_stability",
            "mean_jaccard": "framework_jaccard",
        }
    )
    medoid_columns = [
        "framework_id",
        "framework_medoid_document_id",
        "framework_stability",
        "framework_jaccard",
    ]
    source_columns = ["document_id", "name", "redistributed"]
    catalog = assignments.merge(
        medoids[medoid_columns],
        on="framework_id",
        how="left",
        validate="many_to_one",
    ).merge(
        manifest[source_columns],
        on="document_id",
        how="left",
        validate="one_to_one",
    )
    catalog["asset_relative_path"] = ""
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
    args.output.parent.mkdir(parents=True, exist_ok=True)
    catalog.to_csv(args.output, index=False)
    print(f"Wrote {len(catalog)} rows to {args.output.resolve()}")


if __name__ == "__main__":
    main()
