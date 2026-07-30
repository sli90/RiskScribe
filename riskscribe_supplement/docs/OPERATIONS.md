# Operations

## Normal Workflow

```powershell
python -m pip install -r requirements.txt
python -m pip install -e .
docker compose up -d
python runtime/run_pipeline.py --input data/cases/example_land_cover.json
```

## Offline LayoutBank Artifacts

```powershell
python preprocessing/build_ltsim_matrix.py
python discovery/consensus_clustering.py
python discovery/stability.py
python discovery/coverage.py
python discovery/level2_variants.py
```

The original corpus images are not redistributed. Feature, LTSim, assignment,
medoid, stability, and variant artifacts are bundled, so the paper tables can
be regenerated without the raw images.

## Evaluation

```powershell
python evaluation/make_tables.py
python evaluation/fidelity_check.py
python evaluation/layout_validity.py
python evaluation/story_completeness.py
python evaluation/element_coverage.py
```

API-consuming batches:

```powershell
python evaluation/run_chart30.py --resume
python evaluation/run_layoutbank82.py --audit-only
```

The 82-case filename-matched run requires separately authorized original
LayoutBank assets for visual comparison. The bundled requirements and asset
manifest remain usable without those binaries.

## Release Checks

```powershell
python prompts/export_prompts.py
python -m unittest discover -s tests -v
```

Do not commit `.env`, `outputs/`, raw corpus assets, virtual environments,
caches, or locally generated galleries.
