# ClearVis API contract (draft)

Draft HTTP contract for wrapping `riskscribe_supplement/runtime/*.py`. Field names follow
`docs/framework-selection-explanation.pdf`; confirm against the real JSON outputs once the repo is available.

All endpoints: JSON in/out. A `run_id` ties the steps together and is required for overrides,
which must be validated against that run's ranked candidates (INPUT_OUTPUT.pdf).

| Method | Path | Wraps | Body | Returns |
|---|---|---|---|---|
| POST | `/runs` | `intent_parse.py` (Step 1) | `{ request: string }` | `{ run_id, entities, data_shape, chart_selection }` |
| POST | `/runs/{id}/story` | `story_spec.py` (Step 2) | `{ selected_chart_subtype? }` | `{ status, story_roles, audit, target_profile, retrieved_layers }` |
| POST | `/runs/{id}/frameworks` | `selection.py` (Step 3) | — | `{ framework_rankings[], selected_framework }` |
| POST | `/runs/{id}/variants` | `selection.py` (Step 4) | `{ selected_framework_id? }` | `{ variant_rankings[], selected_variant }` |
| POST | `/runs/{id}/scaffold` | Steps 4.5 + 5 | `{ selected_variant_id? }` | `{ regions[], warnings[], coverage_ok, status }` |
| GET | `/runs/{id}` | — | — | full run state (debug view) |

Invalidation: a new `selected_chart_subtype` clears story/frameworks/variants/scaffold; a new
framework clears variants/scaffold; a new variant clears scaffold.

Shapes mirrored in `frontend/src/lib/api-types.ts`.
