# ClearVis UI — implementation plan

Owner: Margulan. Orchestrated by Claude (Fable) with Sonnet sub-agents. Commit after every stage.
Stages marked **[needs mentor]** are deliberately left out until input arrives.

| # | Stage | Deliverable | Status |
|---|-------|-------------|--------|
| 1 | Design tokens + shell | Inter font, teal palette in `globals.css`; `AppHeader` (logo, run title + DRAFT badge, save icon, avatar); 6-step horizontal `Stepper`; `WIZARD_STEPS` = request/data/chart/story/layout/preview | done |
| 2 | Mock data = walkthrough | `mock-api.ts` returns the Mobile County numbers: sources table (NLCD 2021 / USDA CDL / AL GAP), charts Treemap 92 / Voronoi 82 / Proportional Area 76, 5-role provenance binding, frameworks 1 (0.2189) / 0 (0.2838) / 3 (0.2861) / 2 (0.3182), variants figure-dominant (0.0589) / text-dominant, scaffold regions + 1 warning | done |
| 3 | Request screen | Prompt textarea + Detected fields (topic, location, request type, time scope, audience selects) + `Retrieve data` / `Save draft` | done |
| 4 | Data + Chart screen | Retrieved Data table with Verified badges; chart-type cards (Recommended badge, selected ring); "Why this fits" disclosure; `Confirm chart →` | done |
| 5 | Layout screen — right panel | "Select Framework": top-3 by Gower distance (rank 1 = REC, selected), silhouette thumbnails; "Select Variant" grid with Recalculating… state; `Continue to preview →` | done |
| 6 | Layout screen — left panel (Provenance) | 5-role cards per Figma: number, role, communicative job, block-type chips, content box, bound / not_available status. Built to the Figma as-is; content scope owned by Fabricio | done |
| 7 | Preview screen | Scaffold region grid (headline / KPI strip / chart 60% / context-map / action / source footer) + Preview Inspector (chart, framework, variant, data status, warnings) + `Approve preview` / `Regenerate binding` / Back | done |
| 8 | Polish + QA | `npm run build` + lint clean, keyboard/focus states, responsive down to 1024px, debug drawer kept behind a header toggle | done (Playwright walkthrough, 3 scenarios, 1024px; screenshots in docs/screenshots) |
| 9 | API contract | `docs/API.md` describes the real `POST /api/run` endpoint, env vars, and data availability | done |
| 10 | Backend wrapper | `backend/pipeline_runner.py` wraps `riskscribe_supplement` Steps 1–5 (offline, ~1 s) into one JSON with validated chart/framework/variant overrides | done |
| 11 | Real fetch | `POST /api/run` route spawns the runner; `pipeline-adapter.ts` maps stage JSON → UI types (tested against `fixtures/land-cover-run.json`); store uses it unless `NEXT_PUBLIC_USE_MOCK=1`; degraded runs surface audit warnings and block Layout | done |
| 12 | **[needs mentor]** Story-blocks replacement | Mentor said this section will be replaced — notify him when stage 6 is done | blocked |
