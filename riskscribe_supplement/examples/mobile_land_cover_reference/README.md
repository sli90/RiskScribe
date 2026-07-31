# Mobile County Land-Cover Reference Example

This package documents the exact RiskScribe draft shown below.

![Forest Leads Mobile County](infographic.png)

## Input

[`input.json`](input.json) contains:

- the user requirement;
- baseline-ready `factual_content` containing the displayed percentages;
- the resolved location and all eight raw retrieval records;
- the PostgreSQL source and query role;
- the immutable-data constraints.

The factual records were retrieved from `flai.tbllandcover` and then frozen for
this reference example. The largest category is Forest at 32.63 percent.
The file follows the same `requirement` plus `factual_content` contract used by
the standalone baseline commands; `retrieval_snapshot` retains the complete
records for provenance.

## Structured Output

[`output_data.json`](output_data.json) records the content and selections that
appear in the final figure:

- headline: `Forest Leads Mobile County`;
- KPI: `Largest land cover`, `32.63 %`;
- chart: Treemap using `category` and `percent_area`;
- context labels and recommended actions;
- selected LayoutBank document and canvas size;
- mutable-background and deterministic-foreground provenance.

## Exact Output

- [`infographic.png`](infographic.png) is the exact 1200 x 675 reference image.
- [`infographic.svg`](infographic.svg) is the exact self-contained SVG used to
  render it.
- [`layers/mutable_background.png`](layers/mutable_background.png) is the
  generated, fact-free background plate.
- [`layers/layout_guide.png`](layers/layout_guide.png) is the anonymous
  structure guide supplied to the image model.

The exact textual content, chart records, chart geometry, and source are owned
by the deterministic renderer. The image model generated only the mutable
background and received no retrieved records or immutable values.

## Provenance

The `provenance/` directory contains:

- `immutable_registry.json`: locked facts and rendered content bindings;
- `render_manifest.json`: layout, typography, visualization, and integrity
  audits;
- `background_generation_contract.json`: background prompt, protected regions,
  model, and safety checks;
- `decoration_plan.json`: the validated presentation-only styling plan.

## Reproduction Scope

The bundled PNG and SVG reproduce this result exactly because they are frozen
artifacts. A new run from the same requirement and records should preserve the
facts, chart semantics, and controlled layout, but the generated background is
nondeterministic. Pixel-identical regeneration requires reusing
`layers/mutable_background.png`; a new image-model call can produce a visually
similar but not pixel-identical plate.

This is a frozen pre-review RiskScribe output, not the direct image-generation
baseline. Replay and verify the exact paired result from the supplement root:

```powershell
python runtime/replay_reference.py `
  examples/mobile_land_cover_reference/input.json `
  --output-dir outputs/references/mobile_land_cover_reference
```

This replay validates every bundled artifact hash and copies the exact PNG and
SVG. It performs no image generation and does not rerun the full pipeline.
