# Reviewer Reproducibility Boundary

## Self-Contained Components

| Component | Location |
| --- | --- |
| Production source and stage boundaries | `src/clearvis/` |
| LayoutBank discovery implementation | `src/layoutbank/`, `preprocessing/`, `discovery/` |
| Pinned Python environment | `requirements.txt` |
| Frozen PostGIS records | `docker/init/10_flai_seed.sql` |
| Data checksum and expected counts | `docker/data_manifest.json` |
| Runtime LayoutBank profiles | `src/clearvis/resources/layoutbank/` |
| Offline discovery artifacts | `data/features/`, `data/ltsim/`, `data/layoutbank/` |
| Evaluation inputs | `data/cases/` |
| Per-case table evidence | `data/run_records/` |
| Prompt inventory | `prompts/` |
| Stage contracts | `docs/steps/` |

## Offline Review

The following commands consume no model credits:

```powershell
python -m unittest discover -s tests -v
python discovery/coverage.py
python discovery/level2_variants.py
python evaluation/make_tables.py
python evaluation/fidelity_check.py
```

The frozen release has 410 usable corpus documents: 328 train and 82 held out.
The selected Level-1 bank has four frameworks. Level-2 candidate counts are
`k in {2, 3}` and are selected independently inside each framework.

## Live Review

A full run needs Docker plus the provider keys listed in `.env.example`:

```powershell
python runtime/run_pipeline.py --input data/cases/example_land_cover.json
```

Reviewers should inspect the requirement, retrieval evidence, FactPacket,
framework and variant rankings, immutable registry, render manifest, both
independent reviews, deterministic scorecard, and final publication manifest.

## Raw-Asset Boundary

The 419 source infographic identities and split are in
`data/corpus_manifest.csv`, but the binaries are not redistributed because
their source licenses were not recorded. The 82 filename-matched comparison
therefore requires the separately authorized LayoutBank corpus. The offline
feature and clustering results do not require those binaries.

## Deterministic And Hosted Components

| Claim | Reproducibility |
| --- | --- |
| Docker snapshot and SQL retrieval | exact |
| Ten-field shape and subtype eligibility | exact for the same records |
| FactPacket and immutable hashes | exact |
| Framework/variant rankings | exact |
| Deterministic render gates | exact for the same SVG |
| LLM narrative and visual style | method-reproducible |
| Gemini/Claude review prose | method-reproducible |
| Current external services | time-dependent |
