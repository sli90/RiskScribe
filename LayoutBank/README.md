# RiskScribe LayoutBank

This package contains the cleaned offline framework-bank construction pipeline for the RiskScribe infographic dataset.

The package is organized as a reproducible data pipeline. Public scripts are in `scripts/`; reusable implementation code is in `src/layoutbank/`; data and final outputs are separated from diagnostics.

## Structure

```text
RiskScribe_LayoutBank_AAAI/
  notebooks/
    MinerU.ipynb
  scripts/
    mineru_feature_extraction/
    pipeline/
  src/
    layoutbank/
  data/
    manifest/
    processed/
  outputs/
    framework_bank/
    diagnostics/
  assets/
    infographics_ordered/
  third_party/
    official_ltsim/
```

## Pipeline

```text
infographic PDFs/images
-> MinerU layout parsing
-> MinerU block/document feature CSVs
-> fixed-length feature matrices
-> type-aware and layout-only LTSim matrices
-> three-method consensus clustering
-> framework medoids
-> final LayoutBank catalog
```

## Main Outputs

Use this file to connect the framework bank to the main project:

```text
outputs/framework_bank/layoutbank_catalog.csv
```

The catalog maps each infographic to:

```text
document_id
asset_relative_path
train/test split
framework_id
framework medoid
framework stability
composition variant
nearest medoid distance
```

## Dataset Snapshot

| item                                |        value |
| :---------------------------------- | -----------: |
| manifest entries                    |          419 |
| usable infographics in current bank |          410 |
| training documents                  |          328 |
| test documents                      |           82 |
| full feature schema                 | 279 features |
| reduced feature schema              |  36 features |

Feature schema:

```text
279 = 214 layout + 65 composition
36 = 23 layout + 13 composition
```

## Run Instructions

See:

```text
RUN_PIPELINE.md
```
