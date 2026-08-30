# ClearVis Frontend

Guided web UI for the **RiskScribe / ClearVis** fact-locked infographic workflow.

The UI follows the Figma design (`../docs/figma/`) as a 6-step wizard:

1. Request  
2. Data  
3. Chart  
4. Story (5-role provenance binding)  
5. Layout (top-3 frameworks by fit distance + variants)  
6. Preview (scaffold + inspector)  

## Stack

- Next.js 16 (App Router) + TypeScript  
- Tailwind CSS 4  
- Zustand (wizard state)  
- Lucide icons  
- Mock ClearVis pipeline (`src/lib/mock-api.ts`)

## Run locally

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

## Scripts

| Command        | Description              |
| -------------- | ------------------------ |
| `npm run dev`  | Dev server               |
| `npm run build`| Production build         |
| `npm run start`| Serve production build   |
| `npm run lint` | ESLint                   |
| `node scripts/screenshots.mjs <dir>` | Headless walkthrough screenshots (needs Playwright) |

## Project layout

```text
src/
  app/                 # Next.js routes
  components/
    layout/            # Header, stepper, step heading, debug drawer
    screens/           # request, data-chart, story-layout, preview
    ui/                # Buttons, cards, inputs
  lib/
    types.ts           # Pipeline + UI types
    mock-api.ts        # Mock ClearVis pipeline (numbers match docs/framework-selection-explanation.pdf)
    api-types.ts       # Draft wire types for the future HTTP API (docs/API.md)
    utils.ts
  store/
    wizard-store.ts    # Wizard state machine
```

## Design principles in the UI

- **Facts immutable** — evidence/source fields are fact-locked  
- **Constrained choice** — only ranked compatible charts/frameworks/variants  
- **Invalidation** — chart/framework/variant changes refresh dependent steps  
- **Degradation** — missing evidence blocks layout matching  
- **Debug JSON** — available via the Debug button, not the default UX  

## Backend

`POST /api/run` (`src/app/api/run/route.ts`) spawns `../backend/pipeline_runner.py`, which runs the
frozen pipeline in `../riskscribe_supplement` (Python 3.12 venv required — see the root `CLAUDE.md`).
`src/lib/pipeline-adapter.ts` maps the raw stage JSON to the UI types; `src/lib/mock-api.ts` remains
as a fallback (`NEXT_PUBLIC_USE_MOCK=1`). Contract and env vars: `../docs/API.md`.

```bash
cp .env.example .env.local   # then: npm run dev
npm run test                 # adapter test against src/lib/fixtures/land-cover-run.json
```
