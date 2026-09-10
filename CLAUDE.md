# RiskScribe / ClearVis — working instructions

Collected from the project owner (Margulan) and the mentor. Follow these when building the UI or backend integration.

## Goal
Build the ClearVis UI in `frontend/` to match the Figma design, then connect it to the RiskScribe backend pipeline.

## Design source of truth
- Figma: https://www.figma.com/design/1Gm8gEocou1WEigwpyCE5X/ClearVis?node-id=0-1
- File key `1Gm8gEocou1WEigwpyCE5X`, one page, 4 frames (1440px wide): `request` (1:2), `data-and-chart` (1:105), `story-and-layout` (56:212), `preview` (1:443).
- Rendered PNGs of each frame are in `docs/figma/`. Re-render via the Figma REST API (`FIGMA_TOKEN` env var, never commit it) if the design changes.
- Tokens: font Inter; primary teal `#0d9488` (hover `#0f766e`), success `#059669`, warning `#d97706` / bg `#fef3c7`, teal tints `#f0fdfa` `#ccfbf1` `#ecfdf5`; grays `#111827 #4b5563 #6b7280 #9ca3af #d1d5db #e5e7eb #f3f4f6 #f9fafb`; radii 6 / 8 / 12px; step-badge pill radius 999.
- Wizard is 6 horizontal steps: **Request → Data → Chart → Story → Layout → Preview** (the older 9-step left-rail wizard in the code is superseded).

## Mentor instructions (framework selection)
- Reference doc: `framework&selection_explaination.pdf` — end-to-end walkthrough of the Mobile County land-cover example (Steps 1–3: intent parse → story spec/target profile → Gower-distance framework match).
- **Do not display the underlying calculation steps.** Show **key intermediate results** alongside the final recommendations.
- Final recommendation = framework with the **minimum Gower distance** as default, plus the **next two closest frameworks as alternatives** (3 options shown, not the whole catalog).
- On the Story/Layout screen: the right panel **"Select Framework"** shows the final results from the pipeline output (`step3_framework_match.json`); the left panel shows the intermediate results (5-role story binding / provenance, per the updated Figma). Fabricio Gutierrez Juarez will help with the left-panel intermediate-results display.
- Numeric scores from Step 2 process (b) (the 6-feature target profile: visual_to_text, count_chart, count_text, has_map, has_kpi, has_footer) are **optional** — mentor's view: the user doesn't need them. Keep them in the debug view at most.
- The original "Story Blocks" list (see `image.png`, editable headline/evidence/context/action/source rows) **will be replaced** — tell the mentor when you reach that part; don't over-invest in it.
- The UI results must match the walkthrough example: request "What is the land cover distribution in Mobile County, Alabama?" → Treemap (92) / Voronoi Treemap (82) / Proportional Area (76) → Framework 1 (0.2189) default, Framework 0 (0.2838) and Framework 3 (0.2861) as alternatives → variant "figure-dominant" (0.0589).

## Product rules (from INPUT_OUTPUT.pdf)
- Facts are immutable; decoration is generative; choice is constrained to ranked compatible candidates only.
- Changing chart → refresh chart preview; changing framework → rerun variant/roles/binding; changing variant → rerun roles/binding.
- `degraded_needs_review` blocks layout matching. Raw JSON stays in a developer/debug view only.
- Backend request must accept optional `selected_chart_subtype`, `selected_framework_id`, `selected_variant_id`, each validated against the current run's ranked candidates.

## Branch
- **All work goes on the `AAAI-27` branch** (owner's instruction, 2026-08-30). Never commit to `main`.

## Backend
- The frozen pipeline is `riskscribe_supplement/` on `AAAI-27` (mentor's reproducibility package). **Do not modify it**; wrap it.
- Setup: `cd riskscribe_supplement && /opt/homebrew/bin/python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pip install -e .` (Python 3.12 required; `.venv` is git-ignored).
- Steps 1–5 run offline with no API keys or Docker via the programmatic API: `build_phase3_step1 → prepare_phase2_retrieval → build_phase3_step2(use_llm_narrative=False) → build_phase3_step3 → build_phase3_step4 → build_phase3_step45 → select_compatible_layout` (~1 s total). Only the Mobile County land-cover request has an offline retrieval snapshot (`examples/mobile_land_cover_reference/retrieval_override.json`); other requests need the PostGIS service and otherwise come back `degraded_needs_review`. For live retrieval: `cd riskscribe_supplement && cp -n .env.example .env && docker compose up -d` (seeded PostGIS on port 55432); the API route always passes `--retrieve`, and Mobile County keeps using the frozen snapshot regardless.
- `backend/pipeline_runner.py` wraps that chain into one JSON document and applies the constrained overrides (`--chart`, `--framework`, `--variant`, validated against the run's rankings). The Next.js route `frontend/src/app/api/run/route.ts` spawns it.
- Real JSON field names: `phase2.chart_selection.recommended_subtypes[{subtype,score,rank,reason}]`, `step2.story_spec.roles[{role,communicative_job,blocks[{block_type,content|items|chart_subtype,provenance_class,status}],status,optional}]`, `step3.framework_rankings[{framework_id,distance,member_count,framework_stability,framework_medoid_document_id,per_feature[]}]`, `step4.variant_rankings[{variant_id_within_framework,variant_label,distance,member_count}]`, `step5.content_bindings[{story_role,block_type,status,content_summary,region{bbox_norm}}]`, `step5.coverage_audit`.
- `LayoutBank/` at the repo root is the older offline bank-construction pipeline only (no server); the supplement has its own copy of the bank under `data/layoutbank/`.
- Platform mode: FLAI_PLATFORM (branch `riskscribe-platform`) mounts this repo as the submodule `riskscribe/` and serves it at `/riskscribe`. Build-time env: `NEXT_PUBLIC_BASE_PATH` (prefix for assets/fetches via `withBase()`), `NEXT_PUBLIC_MAP_URL` (AI Assist Map origin; enables the Knowledge-graph evidence panel and the map handoff back-link). Plan and decisions: `docs/superpowers/plans/2026-09-09-flai-riskscribe-platform.md`.

## Working style
- Keep the existing Next.js 16 / Tailwind 4 / Zustand stack; re-skin and consolidate steps rather than rewrite.
- Small diffs, no new dependencies unless needed, no speculative abstractions.
- Never write secrets (Figma token, DB creds) into the repo.

## Process (owner's instructions, 2026-08-29)
- Follow `PLAN.md`; update the Status column as stages finish. Commit after every stage with a short message.
- Ponytail mode: shortest working diff, no new deps, no speculative abstractions.
- Orchestration: Fable plans/reviews; delegate implementation to cheaper models (Sonnet) via sub-agents.
- Work autonomously; skip anything that needs the mentor's input and note it in `PLAN.md` instead.
- Long unattended runs: keep the laptop awake with `caffeinate -dimsu`.
- Reference docs live in `docs/` (`framework-selection-explanation.pdf`, `figma/*.png`, `figma/story-blocks-old.png` = superseded Story Blocks design).

## QA
- `frontend/scripts/screenshots.mjs` drives the whole wizard headlessly with Playwright **against the real pipeline** (dev server running, mock off) and screenshots each step plus a framework override and the degraded rainfall path. Re-run it after UI or adapter changes; compare against `docs/figma/*.png`. Latest run is in `docs/screenshots/`.
- `frontend/scripts/platform-e2e.mjs` runs 44 HTTP + Playwright checks against the live Docker platform (`PLATFORM_URL`, default `http://localhost`): routing, basePath assets, map `/api/kg-context`, pipeline + overrides, a real render, hub/map/RiskScribe UI, handoff edge cases, 1024px layout, header nav + Restart, lit History/Infographics indicators. Run from `frontend/` with `node scripts/platform-e2e.mjs` (`E2E_ONLY=<name substring>` for a subset); last report in `docs/superpowers/plans/e2e-report-2026-09-09.md`.
- `npm run test` in `frontend/` checks the adapter against the frozen land-cover run fixture; update the fixture with `backend/pipeline_runner.py` output if the supplement changes.
- Mock mode (`NEXT_PUBLIC_USE_MOCK=1`) still exists for demos without Python; its rainfall scenarios are invented, unlike the real pipeline which returns `degraded_needs_review` for them offline.
