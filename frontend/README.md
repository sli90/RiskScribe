# ClearVis Frontend

Guided web UI for the **RiskScribe / ClearVis** fact-locked infographic workflow.

This MVP implements the recommended user journey from `INPUT_OUTPUT.pdf`:

1. Enter request  
2. Confirm topic, location, request type, and time  
3. Review retrieved layers and data availability  
4. Confirm recommended chart or choose a compatible subtype  
5. Review/edit story blocks  
6. Confirm framework  
7. Confirm variant  
8. Review bound scaffold  
9. Export scaffold JSON (renderer is future work)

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

## Project layout

```text
src/
  app/                 # Next.js routes
  components/
    layout/            # Header, stepper, summary rail, debug drawer
    steps/             # Wizard step screens
    ui/                # Buttons, cards, inputs
  lib/
    types.ts           # Pipeline + UI types
    mock-api.ts        # Mock ClearVis pipeline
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

## Backend handoff

When a real API exists, replace `mock-api.ts` with fetches that accept:

```json
{
  "request": "...",
  "selected_chart_subtype": "Treemap",
  "selected_framework_id": "1",
  "selected_variant_id": "1"
}
```

Selections must be validated against the current run’s ranked candidates.
