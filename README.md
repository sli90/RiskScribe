# RiskScribe

RiskScribe is a research project on **automated, fact-locked infographic generation** for hazard communication and planning briefs. **ClearVis** is the guided product workflow on top of that pipeline.

> Type a plain-language request → confirm place, topic, and data → choose a compatible chart and layout → review a bound scaffold ready for future rendering.

## Quick start (frontend)

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

Use one of the example prompts in the UI (land cover, rainfall comparison, or public warning) to walk through the full wizard. The MVP uses a **mock pipeline** so you can exercise the UX without a live backend.

## Repository contents

| Path | Description |
| ---- | ----------- |
| [`frontend/`](frontend/) | ClearVis web UI (Next.js) — guided wizard MVP |
| [`LayoutBank/`](LayoutBank/) | Offline framework-bank construction pipeline |
| [`INPUT_OUTPUT.pdf`](INPUT_OUTPUT.pdf) | ClearVis input/output and UI handoff |
| [`riskscribe_workflow.png`](riskscribe_workflow.png) | System architecture diagram |

## What ClearVis does

ClearVis walks a user through a constrained workflow:

1. Enter a plain-language request  
2. Confirm topic, location, request type, and time  
3. Review retrieved layers and data availability  
4. Confirm a recommended chart (or another **compatible** subtype only)  
5. Review fact-locked story blocks  
6. Confirm a ranked layout framework from the LayoutBank  
7. Confirm a ranked variant inside that framework  
8. Review the bound scaffold (region assignments + warnings)  
9. Generate the first SVG/PNG draft using immutable content and bounded mutable decoration  
10. Run independent semantic and visual reviews against predefined metrics and thresholds  
11. Apply bounded corrections to mutable presentation elements, for up to two review rounds  
12. Review the final status, unresolved findings, and immutable-content verification  
13. Export the approved SVG/PNG and its provenance and review reports  

### Product principles

- **Facts are immutable** — values, units, place, and time stay locked to evidence  
- **Decoration is generative** — style/icons only within the selected framework  
- **Choice is constrained** — only ranked compatible charts, frameworks, and variants  
- **Missing evidence degrades the run** — status `degraded_needs_review` blocks layout matching  

See [`frontend/README.md`](frontend/README.md) for stack details, project layout, and backend handoff notes.

## LayoutBank

Offline pipeline that mines real government-style infographics into a reusable layout framework bank used at runtime for deterministic framework/variant ranking.

See [`LayoutBank/README.md`](LayoutBank/README.md) and [`LayoutBank/RUN_PIPELINE.md`](LayoutBank/RUN_PIPELINE.md).

## Docs

- UI handoff: [`INPUT_OUTPUT.pdf`](INPUT_OUTPUT.pdf)  
- Architecture: [`riskscribe_workflow.png`](riskscribe_workflow.png)  

## License

MIT (see project license details where present).
