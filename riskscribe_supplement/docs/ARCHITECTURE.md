# ClearVis Pipeline Architecture

## Design Goals

The production pipeline is organized around explicit, persisted contracts:

1. Every stage has one documented responsibility.
2. A downstream stage reads only approved upstream artifacts.
3. Immutable facts are locked before creative rendering.
4. LLM decisions are constrained by deterministic validation.
5. A failed or degraded stage remains visible instead of being hidden by a
   later fallback.
6. Paper evaluation runners remain separate from ordinary user execution.

## Runtime Layers

| Layer | Main responsibility |
| --- | --- |
| Job layer | Validate JSON input, run environment preflight, and record provenance |
| Stage layer | Execute the ten ordered production stages |
| Domain layer | Retrieval, classification, matching, rendering, and review algorithms |
| Resource layer | Data catalog, LayoutBank metadata, and Docker seed |
| Result layer | Publish the selected PNG/SVG plus immutable and review contracts |

The canonical stage modules are in `clearvis/pipeline/stages/`. The domain
algorithms remain in focused `clearvis/*.py` modules so the restructuring does
not change the frozen method.

## Control Flow

`clearvis.job_runner` is the file-based entry point. It:

1. normalizes the input JSON;
2. records the exact options and model identifiers;
3. runs runtime and Docker preflight;
4. calls `clearvis.pipeline.orchestrator.run_modular_pipeline`;
5. records completion, failure, and the FactPacket hash.

The orchestrator calls one stage module at a time. Each stage writes its
artifact before the next stage starts. `pipeline_steps.json` is updated before
and after every call, so a failed run identifies the exact boundary and error.

## Data Ownership

The pipeline uses three ownership classes:

| Ownership | Examples | Who may change it |
| --- | --- | --- |
| Immutable | Retrieved values, units, dates, labels, source IDs, FactPacket hashes, chart data, layout identity | Deterministic upstream stages only |
| Verified narrative | Headline and context wording cited to FactPacket entries | Narrative LLM proposal plus deterministic verifier |
| Mutable presentation | Palette, typography, contextual reading surfaces, textures, decorative artwork, bounded spacing | Phase 4 LLMs and allowlisted Phase 5 repair operations |

Phase 4 compiles all three classes. Phase 5 rejects a revision when the
immutable registry or its hashes change.

## Production And Evaluation

The production path accepts one user requirement and recommends compatible
chart and layout options. Evaluation runners may pin a specific source
template or use a systematic case bank. These evaluation controls are not
silently applied to ordinary user jobs.

## Stable Contracts

The final caller-facing directory is `result/`. Intermediate artifacts are
retained for debugging, reproducibility, and paper analysis. Paths inside
manifests are repository-relative so local machine paths are not leaked.

See [steps/README.md](steps/README.md) for every stage contract.
