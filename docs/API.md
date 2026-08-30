# ClearVis API

One endpoint. The Next.js app (`frontend/`) spawns `backend/pipeline_runner.py`, which runs the
frozen RiskScribe pipeline in `riskscribe_supplement/` (Steps 1–5, offline, ~1 s) and returns the
raw stage JSON. `frontend/src/lib/pipeline-adapter.ts` maps it to the UI's `PipelineResult`.

## `POST /api/run`

Request body:

```json
{
  "request": "What is the land cover distribution in Mobile County, Alabama?",
  "selected_chart_subtype": "Treemap",
  "selected_framework_id": "1",
  "selected_variant_id": "1-1"
}
```

The three `selected_*` fields are optional. Each is validated against the ranked candidates of
the run itself (`chart_selection.recommended_subtypes`, `framework_rankings`,
`variant_rankings`); anything else returns **400** with the runner's message. Rank 1 is the default.
`selected_variant_id` uses the UI form `<framework_id>-<variant_id_within_framework>`.

Response: `{ request, overrides, status, step1, phase2, step2, step3?, step4?, step45?, step5? }`
— the pipeline's own artifacts (`step1_entities`, `phase2_intake_retrieval`, `step2_story_spec`,
`step3_framework_match`, `step4_variant_match`, `step45_visual_roles`, `step5_scaffold_binding`).
`step3+` are absent when `status` is `degraded_needs_review`.

Every call is a full re-run (deterministic, 1 s), which gives the invalidation rules from
`INPUT_OUTPUT.pdf` for free: changing the chart re-derives story/frameworks/variants/scaffold,
changing the framework re-derives variants/scaffold, changing the variant re-derives the scaffold.

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `PIPELINE_PYTHON` | `../riskscribe_supplement/.venv/bin/python` | Interpreter with the supplement installed (Python 3.12) |
| `NEXT_PUBLIC_USE_MOCK` | `0` | `1` = use `mock-api.ts` instead of the endpoint (demo without Python) |

## Data availability

Only the Mobile County land-cover request has an offline retrieval snapshot
(`riskscribe_supplement/examples/mobile_land_cover_reference/retrieval_override.json`). Other
requests need the PostGIS service (`docker compose up` in the supplement, then run the runner with
`--retrieve`); without it they return `degraded_needs_review`, which the UI shows on the Data step
and uses to block Layout/Preview.

## Runner CLI

```bash
riskscribe_supplement/.venv/bin/python backend/pipeline_runner.py "<request>" \
  [--chart "Voronoi Treemap"] [--framework 0] [--variant 0] [--retrieve]
```
