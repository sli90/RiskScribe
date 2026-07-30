# Source Package Map

## Production Entry Points

- `job_runner.py`: validates one JSON job and runs preflight.
- `pipeline/orchestrator.py`: canonical end-to-end production workflow.
- `pipeline/stages/`: one implementation boundary per documented stage.
- `final_runner.py`: command-line compatibility wrapper for the orchestrator.

## Domain Algorithms

- `step1_pipeline.py` and `data_retriever.py`: request reduction, routing,
  retrieval, ten-field classification, and chart eligibility.
- `phase3_step*.py`: entity, story, framework, variant, role, and scaffold
  algorithms.
- `phase4_*.py`: bounded decoration, charts, maps, layout, image generation,
  immutable contracts, and SVG compilation.
- `phase5_*.py`: deterministic checks, independent reviews, routing, and
  bounded mutable revision.
- `result_publisher.py`: stable final artifact contract.

## Resources

- `resources/data_catalog.json`: supported retrieval targets.
- `resources/layoutbank/`: LayoutBank profiles and geometry metadata used at
  runtime.

## Evaluation-Only Code

- `layoutbank82_runner.py`: filename-matched 82-case evaluation.
- `chart30_*.py`: diversified chart evaluation.
- `experimental_multiagent/`: retained research experiments; the production
  pipeline does not import this package.

Evaluation runners must not be used as implicit defaults for ordinary user
jobs.
