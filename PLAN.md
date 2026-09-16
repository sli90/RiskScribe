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

## Platform integration — FLAI_PLATFORM branch `riskscribe-platform` (2026-09-09)

Plan: `docs/superpowers/plans/2026-09-09-flai-riskscribe-platform.md`. FLAI_PLATFORM pulls this repo in as the git submodule `riskscribe/` (branch `AAAI-27`); the platform is gateway + AI Assist Map + one PostGIS + RiskScribe behind nginx (`/`, `/map/`, `/riskscribe`).

| # | Stage | Deliverable | Status |
|---|-------|-------------|--------|
| P1 | Trim FLAI stack | compose without Neo4j/Milvus/legacy infographics; `riskscribe` service on 3002; nginx `/riskscribe` (prefix match, no strip) | done |
| P2 | Two-module hub | gateway shows AI Assist Map + RiskScribe cards; Social/KG modules deleted | done |
| P3 | Map: KG endpoint + handoff | `POST /map/api/kg-context` wraps the map's FAISS ontology router; chat footer button "Build an infographic from this chat →" carries the transcript in the URL hash | done |
| P4 | RiskScribe under a basePath | `NEXT_PUBLIC_BASE_PATH`, `withBase()`, `/api/renders/*` route, root `Dockerfile` (python 3.12 + node 20, libcairo2) | done |
| P5 | Handoff receiver | `#handoff=` parsed on mount → request prefilled, "From AI Assist Map" side panel with transcript + county, header toggle | done |
| P6 | Knowledge-graph evidence | Data step panel under the PostGIS table: concept → ontology class → source document, GROUNDED/UNGROUNDED, hidden when `NEXT_PUBLIC_MAP_URL` unset | done |
| P7 | Full-stack verification | `docker compose up` on the FLAI branch: `/`, `/map/`, `/riskscribe` → 200; Jefferson rainfall run retrieves 12 rows from the shared `flai_map` DB (schema parity confirmed, no second DB needed); kg-context returns paths through nginx | done |
| P8 | **[needs mentor]** Requirement-style prompt from map context | Turn the map's detected county + data types into a requirement-style prompt instead of prefilling the raw chat question (the offline parser may reject conversational phrasing) | blocked |
| P9 | **[needs Fabricio]** Narrative year-scope verifier | `phase3_narrative_llm.py` rejects any narrative that does not literally contain every year named in the request (`explicit_year_scope_missing_year`). When the data covers less than the requested range (e.g. flood events "2020 to 2025" with events only from 2024), even the honest deterministic narrative fails and the whole run 400s. The wrapper now retries deterministically and then with the year scope cleared (visible as `narrative_fallback` in Debug); the verifier itself should only require years that fall inside the observed period. | blocked |

## Mentor batch 2 (2026-09-10)

| # | Item | Status |
|---|------|--------|
| M1 | Integrate Fabricio's `AAAI-27` commits (enriched story profiles, KPI semantics); rebuild, bump submodule | done |
| M2 | Final decoration step (`backend/decorate_infographic.py`, port of the mentor's script; `RISKSCRIBE_DECORATE=1`), Decorated/Original toggle, **Download PNG/SVG**; FLAI branch `riskscribe-platform-decoration` turns the flag on | done |
| M3 | Hub: RiskScribe card shows a real rendered infographic | done |
| M4 | Map renamed **FLAI-Geo: Geospatial Intelligence** (hub card, map header with CIROH icon, README) | done |
| M5 | Dataset coverage sweep (6 topics × 6 counties via the live stack): land cover, rainfall, SVI, infrastructure bind; flood events failed only on the narrative year-scope verifier (fixed by the runner fallback below); river gauges degrade offline because `flood_inundation_noaa` is a live NOAA source | done |
| M6 | Mentor demo prompts: map chat example + RiskScribe first sample with a pre-rendered, decorated asset | done |
| M7 | Water-themed page background (`.cv-water`), fills the empty area under the Request hero | done |
| M8 | Map: precipitation range bug (seed loader skipped inch-only rows), forecast cache warm at startup (0.5 s → 0.01 s), gzip + simplified floodplain file, chat parses the floodplain file only for floodplain questions, scrollable layer sidebar | done |
| M9 | Runner: LLM narrative that fails verification falls back to the deterministic narrative, then to a cleared year scope (recorded as `narrative_fallback`); explicit year ranges fetch exactly that span so KPI/trend text matches the chart window | done |
| M10 | **[needs Fabricio]** KPI/trend window: before M9 the trend sentence used every retrieved row ("2020 to 2025") while the chart showed the requested 2022–2025; the wrapper now aligns retrieval to the request, but the KPI code should compute on the observation window it reports | blocked |
| M11 | **[needs Fabricio]** Verifier vs. deterministic template: infrastructure requests for some counties (Mobile, Tuscaloosa, Baldwin) fail `context[2].public_copy_uses_pipeline_language:requested,retrieved` — the package's own deterministic context sentence uses "requested/retrieved", which the new public-copy rule bans, so every fallback fails and the run 400s. Fix belongs in the template wording or the rule's allow-list | blocked |
| M12 | Follow-ups 2026-09-11: hub RiskScribe image 404 (nginx `/riskscribe` prefix swallowed `/riskscribe-sample.png` → regex location), CIROH logo cropped to a clean circle and enlarged, forecast layer never added when the cached fetch beat the style load (now added unconditionally + selected category re-applied), forecast colour ramp readable at low totals | done |
| M13 | Research page: 3 published papers with links (authors filtered to the core team) + AAAI 2027 submission; map chat keeps 2 example questions; RiskScribe suggests only the two mentor prompts (pre-rendered + decorated); Preview shows the decorated result only (toggle removed) | done |
| M14 | **[needs Fabricio]** Phase 4 draws a line chart for the SVI request although chart selection picked "Vertical Bar" (categorical x-axis: SVI indicators) — see `demo-renders/svi-dallas-2022/infographic.svg`; the renderer's chart-type dispatch should honour the selected subtype | blocked |
| M15 | Map: River Gauge Status — NOAA cache warmed at startup, refreshed every 30 min, persisted (volume) so restarts/rebuilds serve instantly; endpoint answers 202 while warming instead of hanging 60 s; client no longer gated on style-loaded. County modal after a chat answer now shows monthly precipitation as a chart (year bands, average line, wettest/driest markers, yearly-total chips) for the years named in the question | done |
| M16 | **[needs owner decision]** Fabricio created a RiskScribe branch `riskscribe-platform-decoration` (AAAI-27 + "live rendering and missing-data safeguards" + "SVI chart rendering and cached result", 24 files) and pointed the FLAI decoration branch's submodule at it (HTTPS URL). CLAUDE.md says all RiskScribe work goes on `AAAI-27`; either merge his branch into `AAAI-27` and re-point the submodule, or adopt his branch as the platform's RiskScribe branch | blocked |
