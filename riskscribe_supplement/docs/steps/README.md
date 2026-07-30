# Production Stage Contracts

The table below is the canonical order used by `clearvis.pipeline.orchestrator`.
Each stage also has a focused document in this directory.

| ID | Paper reference | Stage | Main artifact |
| --- | --- | --- | --- |
| 00 | Runtime boundary | [Job input and preflight](00_JOB_INPUT_AND_PREFLIGHT.md) | `job_input.json`, `runtime_preflight.json` |
| 01 | Phase 3 Step 1 | [Requirement entity validation](01_REQUIREMENT_ENTITIES.md) | `step1_entities.json` |
| 02 | Phase 2 | [Retrieval and chart eligibility](02_RETRIEVAL_AND_CHARTS.md) | `phase2_intake_retrieval.json` |
| 03 | Phase 3 Step 2 | [Fact lock and story specification](03_FACT_LOCK_AND_STORY.md) | `step2_story_spec.json` |
| 04 | Phase 3 Step 3 | [Framework matching](04_FRAMEWORK_MATCH.md) | `step3_framework_match.json` |
| 05 | Phase 3 Step 4 | [Variant matching](05_VARIANT_MATCH.md) | `step4_variant_match.json` |
| 06 | Phase 3 Step 4.5 | [Visual-role assignment](06_VISUAL_ROLES.md) | `step45_visual_roles.json` |
| 07 | Phase 3 Step 5 | [Scaffold selection and binding](07_SCAFFOLD_BINDING.md) | `step5_scaffold_binding.json` |
| 08 | Phase 4 | [Bounded creative rendering](08_RENDERING.md) | `phase4/infographic.svg`, `phase4/infographic.png` |
| 09 | Phase 5 | [Multi-agent review](09_MULTI_AGENT_REVIEW.md) | `phase5/review_manifest.json` |
| 10 | Publication | [Stable result publication](10_PUBLICATION.md) | `result/result_manifest.json` |

`pipeline_steps.json` records the execution status, result status, duration,
inputs, outputs, and error details for all stages.
