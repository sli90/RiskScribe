# RiskScribe Reproducibility Supplement

This package contains the frozen RiskScribe pipeline, LayoutBank discovery
code, evaluation entry points, prompts, configurations, and compact run records
used for the paper. It is organized from raw user requirement to a fact-locked,
reviewed infographic.

For the shortest copy-paste instructions, start with
[`REVIEWER_QUICK_START.md`](REVIEWER_QUICK_START.md).

The worked
[`Mobile County land-cover reference`](examples/mobile_land_cover_reference/)
bundles one user requirement, its frozen retrieved records, structured output
data, exact PNG/SVG, mutable background, and immutable-render provenance.

## What Is Included

- production runtime and separated stage implementations under `src/`;
- LayoutBank feature, LTSim, clustering, stability, coverage, and Level-2 code;
- the frozen PostGIS retrieval snapshot and Docker setup;
- 30 chart-diverse and 82 layout-identity evaluation inputs;
- compact case records behind the reported evaluation tables;
- official evaluation scripts and small release-regression tests;
- exact static prompts plus an index of dynamic prompt builders.

Raw source infographics, API credentials, generated galleries, one-off pilot
scripts, caches, virtual environments, and obsolete experimental reviewers are
not included. See `RELEASE_MANIFEST.md`.

## Requirements

- Python 3.12
- Docker Desktop with Compose
- API keys for OpenAI, Gemini, and Claude for a full reviewed run
- optional restricted Google Maps Static API key for map cases

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
Copy-Item .env.example .env
docker compose up -d
```

Fill the API-key fields in `.env`. The bundled PostGIS seed is loaded on the
first Docker start. Its expected tables, row counts, and checksum are in
`docker/data_manifest.json`.

## One Requirement to Final Result

Create a JSON input:

```json
{
  "schema_version": "1.0",
  "request_id": "mobile_land_cover",
  "requirement": "Show the land-cover distribution in Mobile County, Alabama.",
  "options": {
    "retrieve_data": true,
    "review_mode": "review-and-revise",
    "max_review_rounds": 2,
    "tonal_mode": "auto"
  },
  "models": {}
}
```

Run the complete pipeline:

```powershell
python runtime/run_pipeline.py --input data/cases/example_land_cover.json
```

The output directory contains the stage records, immutable registry, SVG, PNG,
render manifest, multi-agent review report, and selected final result. Optional
UI selections include `chart_subtype_choice`, `layout_document_choice`,
`tonal_mode`, and model overrides. Retrieved facts and statistical values
remain renderer-owned and immutable after the story handoff.

## Paper Artifacts

Each command writes a new result under `outputs/`; frozen paper artifacts remain
unchanged under `data/`.

```powershell
# Typed block detection (raw authorized assets required)
python preprocessing/run_detection.py data/raw/infographics --dry-run

# MinerU detections -> document/block feature tables
python preprocessing/extract_features.py --input data/raw/mineru_layout_only_combined.json

# Type-aware and layout-only LTSim matrices
python preprocessing/build_ltsim_matrix.py

# Level-1 consensus K sweep (includes the configured bootstrap runs)
python discovery/consensus_clustering.py

# Selected K=4 stability report
python discovery/stability.py

# Held-out nearest-medoid coverage
python discovery/coverage.py

# Level-2 composition variants
python discovery/level2_variants.py

# Final framework/variant catalog
python discovery/build_layoutbank_catalog.py

# Table 1 and Table 2 from compact records
python evaluation/make_tables.py
```

The consensus and stability commands are CPU intensive. Their frozen outputs
are included so table regeneration does not require rerunning clustering.

## Evaluation

```powershell
python evaluation/fidelity_check.py
python evaluation/layout_validity.py
python evaluation/story_completeness.py
python evaluation/element_coverage.py

# Full API evaluation batches
python evaluation/run_chart30.py --resume
python evaluation/run_layoutbank82.py --audit-only

# Blinded reference study and exact sign test
python evaluation/referenced_judge.py path/to/judgments.csv
python evaluation/sign_test.py --summary-json outputs/evaluation/referenced_judge/referenced_judge_summary.json
```

The compact records omit SVG/PNG payloads. `fidelity_check.py` therefore
verifies registry and review-lock hashes by default; add `--require-svg` when
full render artifacts are present.

## Run the Example Without Docker

Run the complete RiskScribe pipeline with the bundled Mobile County retrieval
snapshot:

```powershell
python runtime/run_pipeline.py `
  --input examples/mobile_land_cover_reference/input.json `
  --output-dir outputs/mobile_land_cover_offline
```

The input disables live retrieval and gazetteer lookup, so Docker is not used.
The remaining selection, narrative, rendering, and two-round review stages run
normally and require the configured model API keys.

## Verification

```powershell
python prompts/export_prompts.py
python -m unittest discover -s tests -v
python -m compileall -q src preprocessing discovery runtime evaluation prompts
```

`SCRIPT_INDEX.md` maps each public command to its inputs and outputs.
`docs/steps/` describes the ten production stages in execution order.
