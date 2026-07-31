# Release Manifest

## Included

- Production RiskScribe code and its stage-separated orchestrator.
- Background-media-aware Phase 4 rendering.
- The active two-reviewer, deterministic-coordinator Phase 5 workflow.
- The immutable registry, hash checks, bounded revisions, and two-round limit.
- LayoutBank MinerU feature extraction, LTSim, consensus discovery, stability,
  held-out coverage, and composition variants.
- Frozen configurations, data schemas, cluster assignments, medoids, variants,
  case inputs, and compact run records.
- Official 30-chart and 82-layout evaluation runners.
- Metric aggregation, blinded comparison, and exact sign-test scripts.
- Small automated tests that verify the release structure and frozen artifacts.
- A reviewer quick-start covering exact replay, no-API checks, and the full run.
- A complete Mobile County land-cover input/output reference with frozen
  provenance and exact render artifacts.
- Official LTSim source with its original license and notices.

## Excluded

- Other working project directories.
- One-off smoke, retry, gallery, model-comparison, and pilot scripts.
- Deprecated `experimental_multiagent` code.
- Generated galleries and bulk SVG/PNG output directories.
- Virtual environments, caches, logs, and temporary files.
- `.env` files and all API keys.
- Raw source infographic assets. Their identities and split are retained in
  `data/corpus_manifest.csv`; redistribution rights were not established.

## Test Policy

Tests are split into two categories:

1. Official evaluation scripts are included because they regenerate paper
   measurements.
2. Minimal release-regression tests are included because they catch missing
   files, altered constants, broken manifests, and leaked experimental code.

Ad hoc experiment scripts are deliberately omitted. This keeps the public
package reproducible without presenting exploratory code as part of the method.
