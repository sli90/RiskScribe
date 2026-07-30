# Evaluation

The evaluation scripts consume immutable run records rather than hard-coded
paper numbers.

- `make_tables.py` regenerates the compact end-to-end and five-metric tables.
- `fidelity_check.py` verifies registry hashes and, when supplied, SVG metadata.
- `layout_validity.py` aggregates clipping, overlap, fit, and canvas gates.
- `story_completeness.py` evaluates required warning-story elements.
- `element_coverage.py` evaluates required block and content-atom binding.
- `referenced_judge.py` normalizes blinded A/B/tie judgments.
- `sign_test.py` computes the exact two-sided binomial sign test with ties
  excluded.
- `run_chart30.py` and `run_layoutbank82.py` are the official end-to-end
  evaluation runners.

The compact `data/run_records/chart30/` package omits bulk images and SVG files.
Registry-level fidelity is still reproducible; pass `--require-svg` only when
the full output directories have been supplied.
