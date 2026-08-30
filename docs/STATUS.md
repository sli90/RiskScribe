# ClearVis UI — status report

Date: 2026-08-29 · Branch: `main` · Owner: Margulan Baizhakyp

## 1. Summary

The ClearVis frontend has been rebuilt to match the Figma design as a 6-step wizard
(Request → Data → Chart → Story → Layout → Preview) and runs end-to-end on a mock pipeline whose
numbers reproduce the mentor's Mobile County land-cover walkthrough exactly. Every stage that could be
done without the mentor's input is finished, QA'd with a headless browser walkthrough, and committed.
The remaining work is connecting the UI to the real RiskScribe pipeline (`riskscribe_supplement`),
which we do not yet have access to, and the "story blocks" section the mentor said he will redefine.

Net change since the previous MVP: 6 commits, 47 files, +1,457 / −1,763 lines (the app got smaller).

## 2. Inputs we worked from

| Source | Where it lives now | What we took from it |
|---|---|---|
| Figma file `ClearVis` (key `1Gm8gEocou1WEigwpyCE5X`) | `docs/figma/*.png` (4 frames rendered via Figma REST API) | Layout, spacing, colors, fonts, step structure, copy |
| Mentor's `framework&selection_explaination.pdf` | `docs/framework-selection-explanation.pdf` | Steps 1–3 walkthrough; all mock numbers; how frameworks are ranked (Gower distance) |
| Mentor's old "Story Blocks" screenshot | `docs/figma/story-blocks-old.png` | Superseded design — kept only for reference |
| `INPUT_OUTPUT.pdf` (project root) | unchanged | Product rules: facts immutable, constrained choice, invalidation on change, status machine |
| Mentor's chat instructions | `CLAUDE.md` § "Mentor instructions" | Show top-3 frameworks (min distance = default), show key intermediate results, hide calculation steps, story blocks to be replaced |
| `LayoutBank/` (already in repo) | unchanged | Confirmed it contains the 410-doc catalog + feature CSVs the pipeline reads; it is *not* the runtime |

## 3. What was built, stage by stage

### Stage 1 — Design tokens + shell (`5993a65`)
- Font switched from Geist to **Inter** (`src/app/layout.tsx`).
- Tailwind 4 `@theme` tokens in `globals.css`: `brand #0d9488`, `brand-dark #0f766e`, `brand-50/100`,
  `success #059669`, `warn #d97706`, plus their tints. Page background `#f9fafb`, text `#111827`.
- `AppHeader`: "ClearVis" wordmark, divider, run title (e.g. *Mobile County Land Cover*) + DRAFT pill,
  Debug toggle, New run, save icon, "JD" avatar.
- `Stepper`: horizontal 6-step bar under the header; done steps teal with check, current step with
  `brand-50` block, upcoming gray; clickable only for reached steps.
- `WIZARD_STEPS` reduced from 9 to 6; old `steps/` directory, `summary-rail`, `step-shell` deleted.

### Stage 2 — Mock data = mentor's walkthrough (`5993a65`)
`src/lib/mock-api.ts` land-cover scenario returns:
- Entities: Land cover · Mobile County, Alabama · Planning brief · Static baseline · Public planning
- Sources: NLCD 2021 (USGS) 842,189 · USDA Cropland Data Layer 512,894 · AL Gap Analysis Project 241,582 — all verified
- Charts: Treemap **92** · Voronoi Treemap 82 · Proportional Area 76 (with the PDF's rule text as `reason`)
- Story roles: hook_situation / evidence / context (**not_available**) / action / source with the exact
  content, block types, and provenance classes from the PDF
- Target profile: visual_to_text 0.5, count_chart 1, count_text 2, has_map 0, has_kpi 1, has_footer 1
- Frameworks: **1 → 0.21894** (72 docs, provisional) · 0 → 0.28379 · 3 → 0.28605 · 2 → 0.31815, each with
  members, stability, medoid id, and the PDF's "decisive difference" text
- Variants: figure-dominant **0.0589** (23 docs) · text-dominant 0.1420
- Scaffold: 6 regions with size hints + 1 warning ("Source block missing temporal validation")
- Two other scenarios (rainfall comparison, rainfall warning) still work but reuse the same framework
  numbers — known limitation, see § 6.

### Stage 3 — Request screen (`eaface2`)
`src/components/screens/request-screen.tsx`: prompt textarea, example-prompt chips, "Detected fields"
card (topic, location, request type, time scope, audience). Primary button is *Detect fields* until
entities exist, then *Retrieve data*. *Save draft* persists to `localStorage` and is restored on load.
Editing the prompt after detection clears the detected fields (fixed in review pass).

### Stage 4 — Data + Chart screen (`eaface2`)
`data-chart-screen.tsx` serves both the Data and Chart steps. Retrieved Data table
(source / time coverage / records / status pill), "Retrieved facts above · Generated content below"
divider, chart-type cards with SVG thumbnails, *Recommended* pill on rank 1, teal selection ring,
"Why this fits" disclosure showing the rule text and score, *Confirm chart →*.

### Stage 5 — Layout screen, right panel (`eaface2`)
`story-layout-screen.tsx`: **Select Framework** shows only the **top 3 by Gower distance** (mentor's
rule), rank 1 pre-selected with a REC badge. Each card shows the key intermediate result
(`0.2189 · 72 docs · provisional`) and a silhouette thumbnail. "Why this framework" disclosure shows the
decisive per-feature difference and medoid id — **no z-scores or arithmetic**, per mentor.
**Select Variant** grid with REC badge and a "Recalculating…" indicator while a framework change
re-ranks variants. *Continue to preview →*.

### Stage 6 — Layout screen, left panel / Provenance (`eaface2`)
Same file. "Provenance — 5-role narrative binding": five numbered cards (hook_situation, evidence,
context, action, source) with communicative job, block-type chips, content box, and a bound /
not_available status pill; unbound roles get an amber accent. Built exactly to the mentor's updated
Figma. On the Story step it is shown alone; on the Layout step it sits beside the framework panel.

### Stage 7 — Preview screen (`eaface2`)
`preview-screen.tsx`: scaffold region grid (headline 80px, KPI strip 48px, chart 60% width, context/map
180px, action flexible, source footer 40px) with assigned content under each label; **Preview Inspector**
with chart / framework / variant / data status / unresolved warnings; *Approve preview*,
*Regenerate binding*, Back.

### Stage 8 — QA (`d89a5d2`)
- `frontend/scripts/screenshots.mjs`: Playwright script that types the prompt, walks all six steps,
  and screenshots each; a second pass switched frameworks, ran the rainfall scenario, and tested a
  1024px viewport. **Zero console errors** on every run.
- Screenshots of the current build: `docs/screenshots/1-request.png … 6-preview.png`.
- `npm run lint`, `npx tsc --noEmit`, `npm run build` all clean.

### Stage 9 — API contract draft (`94df2de`)
- `docs/API.md`: proposed endpoints (`POST /runs`, `/runs/{id}/story`, `/frameworks`, `/variants`,
  `/scaffold`) wrapping `intent_parse.py` / `story_spec.py` / `selection.py`, with override fields and
  the invalidation rules from `INPUT_OUTPUT.pdf`.
- `frontend/src/lib/api-types.ts`: TypeScript shapes for `step1_intent`, `step2_story_spec`,
  `step3_framework_match`, `step4_variant_match` inferred from the PDF. **Unverified** against real output.

### Review pass (`de936fc`)
- Removed dead code (`setStoryRoles`, unused `CardHeader/Title/Description`, export indirection).
- Fixed: stale detected fields after editing the prompt; every non-treemap chart id rendering the treemap icon.
- READMEs (root + frontend) updated to the 6-step flow and new folder layout.

### Process artifacts
- `CLAUDE.md` — all instructions from Margulan and the mentor, design tokens, product rules, backend
  location, working style, QA notes.
- `PLAN.md` — stage table with status.
- Memory note saved so future sessions know where the brief lives.

## 4. How to run / verify

```bash
cd frontend && npm install && npm run dev      # http://localhost:3000
# type: What is the land cover distribution in Mobile County, Alabama?
# Detect fields → Retrieve data → Continue → Confirm chart → Continue → Continue → Approve
```
Headless check: `npx -y playwright@1.54 install chromium && node scripts/screenshots.mjs ../docs/screenshots`
(dev server must be running).

## 5. To-do list

### A. Blocked on the mentor — ask him now
1. **Get the `riskscribe_supplement` repository** (the one containing `runtime/intent_parse.py`,
   `runtime/story_spec.py`, `runtime/selection.py`, and `examples/mobile_land_cover_reference/`).
   Without it nothing in section B can start.
2. **Confirm the real JSON field names** of `step1_intent.json`, `step2_story_spec.json`,
   `step3_framework_match.json`, `step4_variant_match.json` so `api-types.ts` can be corrected.
3. **Story-blocks replacement.** He said the "Story Blocks" section will be replaced and to tell him when
   we reach it — we have. Send him `docs/screenshots/4-story.png` and `5-layout.png` and ask what the
   left panel should contain instead (Fabricio Gutierrez Juarez is assigned to help here).
4. **Decide on Step-2 numeric scores** (the 6-feature target profile). Mentor said the user probably
   doesn't need them; currently they are only in the Debug drawer. Confirm that is acceptable.
5. **Ask for PostgreSQL / retrieval details** (`flai.tbllandcover`, `retrieval_override.json`) — needed to
   know whether the backend will run online, offline with the frozen example, or both.
6. **Which environment hosts the backend** (his machine, a server, Docker) — decides how the API is deployed.

### B. Backend integration (stage 10–11, once A.1 arrives)
7. Clone `riskscribe_supplement` next to this repo; reproduce the walkthrough
   (`python runtime/intent_parse.py … --no-llm`, `run_steps23.py`) and confirm the numbers match the mock.
8. Write a thin FastAPI (or Flask) wrapper around the three scripts per `docs/API.md`, keyed by `run_id`,
   storing each run's intermediate JSON on disk.
9. Add the override parameters (`selected_chart_subtype`, `selected_framework_id`, `selected_variant_id`)
   and validate each against the current run's ranked candidates (the PDF says the pipeline does not
   expose these yet — this is new backend code).
10. Implement invalidation: chart change → re-run story/frameworks/variants/scaffold; framework change →
    variants/scaffold; variant change → scaffold.
11. Replace `mock-api.ts` with `fetch` calls (`NEXT_PUBLIC_API_URL`), map the real JSON to the UI types
    (or adjust the UI types to the real JSON), keep the mock behind an env flag for offline demos.
12. Handle `degraded_needs_review` from the real pipeline: block Layout/Preview steps and surface the
    audit issues on the Data step (store logic exists; UI copy needs the real issue text).
13. End-to-end test with the frozen Mobile County example: UI numbers must equal the PDF's.
14. CORS, error states (backend down, timeout), loading states for the slower real steps.

### C. UI follow-ups (no blocker, lower priority)
15. Per-scenario framework rankings in the mock (rainfall scenarios currently reuse the land-cover
    numbers) — only worth doing if the backend is delayed and demos need variety.
16. Chart thumbnails for non-treemap subtypes (grouped bar, slope, KPI+map, …) currently share one
    generic bar icon.
17. Preview Inspector panel: Figma shows it flush to the page edge with no card border; ours is a
    bordered panel. Cosmetic.
18. "Save draft" only stores locally; decide whether drafts need a backend later.
19. Rendering/export after approval is out of scope (renderer is future work per `INPUT_OUTPUT.pdf`);
    the Approve button currently just flips state.
20. Mobile/tablet layout below 1024px is untested (design is desktop-only).

### D. Housekeeping
21. **Revoke the Figma personal access token** that was pasted in chat (Figma → Settings → Security).
22. Decide whether `docs/screenshots/` should be regenerated on every UI change (manual step now).
23. Optional: add `playwright` as a devDependency if the screenshot script becomes routine.
