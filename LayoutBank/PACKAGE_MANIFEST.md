# Package Manifest

## Code

| path | purpose |
|:---|:---|
| `scripts/mineru_feature_extraction/` | MinerU JSON consolidation and feature extraction entry points. |
| `scripts/pipeline/` | Public pipeline entry points. |
| `src/layoutbank/` | Reusable implementation modules. |

## Data

| path | purpose |
|:---|:---|
| `data/manifest/file_index.csv` | Original file manifest. |
| `data/processed/mineru_features/` | Processed MinerU block/document feature CSVs. |
| `data/processed/feature_schema/` | Feature inventory and saved 279-feature schema source. |
| `data/processed/ltsim_matrices/` | Saved layout-only and type-aware LTSim matrices. |
| `assets/infographics_ordered/` | Ordered source infographic assets. |

## Outputs

| path | purpose |
|:---|:---|
| `outputs/framework_bank/layoutbank_catalog.csv` | Main integration table. |
| `outputs/framework_bank/kmedoids_consensus_metrics.csv` | Consensus metrics for the selected finalizer. |
| `outputs/framework_bank/kmedoids_consensus_medoids.csv` | Framework medoids. |
| `outputs/framework_bank/kmedoids_consensus_jaccard.csv` | Prototype stability values. |
| `outputs/framework_bank/layoutbank_variant_assignments.csv` | Composition variant assignments. |
| `outputs/diagnostics/` | Feature-profile diagnostic CSVs. |

## Third-Party Code

| path | purpose |
|:---|:---|
| `third_party/official_ltsim/` | Local copy of the official LTSim implementation used to build the distance matrices. |

