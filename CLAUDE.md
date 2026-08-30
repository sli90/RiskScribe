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

## Backend
- The pipeline lives in the `riskscribe_supplement` repo (not in this repo): `runtime/intent_parse.py`, `runtime/story_spec.py`, `runtime/selection.py`; outputs `step1_intent.json`, `step2_story_spec.json`, `step3_framework_match.json`, `step4_variant_match.json`.
- `frontend/src/lib/mock-api.ts` is the current stand-in; replace with `fetch` calls once an HTTP API exists. Until then, mock data should mirror the walkthrough numbers above.
- `LayoutBank/` here is the offline bank-construction pipeline only (no server).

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
- `frontend/scripts/screenshots.mjs` drives the whole wizard headlessly with Playwright and screenshots each step (see header comment for how to run). Re-run it after UI changes; compare against `docs/figma/*.png`. Latest run is in `docs/screenshots/`.
- Known mock limitation: framework/variant rankings are identical across the three scenarios (only the land-cover numbers are real). The backend will replace them.
