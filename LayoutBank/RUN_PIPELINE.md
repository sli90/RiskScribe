# Run Pipeline

Run commands from the repository root.

## 1. MinerU Parsing

Open the Colab notebook:

```text
RiskScribe_LayoutBank_AAAI/notebooks/MinerU.ipynb
```

The notebook installs MinerU, processes uploaded infographic PDFs/images, and exports MinerU layout output.

Expected local output after download/extraction:

```text
mineru_outputs/
```

or:

```text
mineru_layout_only_outputs/
```

## 2. Consolidate MinerU JSON

For nested MinerU `ocr/*_model.json` output:

```powershell
python RiskScribe_LayoutBank_AAAI\scripts\mineru_feature_extraction\combine_mineru_outputs.py --input-dir mineru_outputs --output mineru_outputs_combined.json --missing-report mineru_outputs_missing_model_json.csv
```

For layout-only MinerU JSON output:

```powershell
python RiskScribe_LayoutBank_AAAI\scripts\mineru_feature_extraction\combine_mineru_layout_json.py --input-dir mineru_layout_only_outputs --output mineru_layout_only_combined.json
```

## 3. Extract MinerU Features

```powershell
python RiskScribe_LayoutBank_AAAI\scripts\mineru_feature_extraction\compute_mineru_layout_features.py --input mineru_outputs_combined.json --output-json mineru_layout_features.json --document-csv RiskScribe_LayoutBank_AAAI\data\processed\mineru_features\mineru_layout_document_features_410.csv --block-csv RiskScribe_LayoutBank_AAAI\data\processed\mineru_features\mineru_layout_block_positions_410.csv
```

## 4. Build Feature Matrices

```powershell
python RiskScribe_LayoutBank_AAAI\scripts\pipeline\01_build_feature_matrices.py
```

Default output:

```text
RiskScribe_LayoutBank_AAAI/outputs/feature_matrices/
```

## 5. Build LTSim Matrices

```powershell
python RiskScribe_LayoutBank_AAAI\scripts\pipeline\02_build_ltsim_matrices.py
```

Default output:

```text
RiskScribe_LayoutBank_AAAI/outputs/ltsim_matrices/
```

The package also includes current saved matrices under:

```text
RiskScribe_LayoutBank_AAAI/data/processed/ltsim_matrices/
```

## 6. Run Consensus Clustering

```powershell
python RiskScribe_LayoutBank_AAAI\scripts\pipeline\03_run_consensus_clustering.py --finalizer k_medoids --k-values 4 5 6 7
```

Default output:

```text
RiskScribe_LayoutBank_AAAI/outputs/consensus_clustering/
```

## 7. Build Final Catalog

```powershell
python RiskScribe_LayoutBank_AAAI\scripts\pipeline\04_build_layoutbank_catalog.py --output RiskScribe_LayoutBank_AAAI\outputs\framework_bank\layoutbank_catalog_rebuilt.csv
```

The rebuilt catalog should match:

```text
RiskScribe_LayoutBank_AAAI/outputs/framework_bank/layoutbank_catalog.csv
```
