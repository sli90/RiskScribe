# Blueprint → full illustrated page → surface reflow

The default `pipeline.py` implements the architecture demonstrated in `outputs/template_fit_no_style_01`. It generates a whole artwork-only page, measures the actual painted reading surfaces, and reflows complete native information onto them. The production platform and earlier outputs are unchanged.

## Run

From the workspace root, use an environment with Pillow, CairoSVG, NumPy, SciPy/HiGHS, defusedxml, OpenAI, Pydantic and python-dotenv. Local Chromium/Node and Tesseract provide SVG export and artwork OCR. The existing `.venv-local-sdxl` environment supports this workflow; no diffusion model is loaded.

```powershell
Clearvis_pipeline/.venv-local-sdxl/Scripts/python.exe Clearvis_pipeline/experiments/generalized_template_fit/pipeline.py `
  --source PATH/infographic.svg --registry PATH/immutable_registry.json --output PATH/new_run
```

The default performs CPU preflight only. Inspect `blueprint/layout_blueprint.png`, then repeat the same command with `--allow-paid`. The unchanged request and blueprint are verified before resuming. Existing artwork can instead be tested with `--artwork PATH/artwork.png`, without model calls. `gemini_approach/pipeline.py` is an alias for this same default workflow.

Pass `--scaffold PATH/step5_scaffold_binding.json` when the raw selected LayoutBank regions are available. Otherwise geometry follows the supplied native SVG's occupied regions, explicitly recorded as a different authority. A saved source-derived blueprint is not claimed to equal the raw LayoutBank boxes.

## Stages

1. **Canonical source and capacity.** Extract the complete renderer-owned informative layer, canonical registry, explicit informative images and original chart encoding. Measure real fonts and redraw supported charts from canonical records. Pack a feasible structural blueprint before paid work. Arbitrary component IDs and variable block counts are supported without case-name coordinates.
2. **Written art direction.** `gpt-5.4-2026-03-05` returns strict JSON containing a topic-grounded scene, exact source quotations, palette and relative reading arrangement. Contrast synchronization darkens only the proposed accent as needed; new briefs target 6:1 to leave room for paint texture, while final native validation retains its 4.5:1 floor. Completed earlier specifications keep their recorded target. The blueprint is an approximate structural budget, never content for the image model to copy.
3. **Whole-page artwork.** The unmodified official image-generation CLI explicitly requests `gpt-image-2`, one blueprint reference and one opaque artwork-only page. The prompt asks for coherent watercolor/gouache on warm paper, a rich KPI material and generous calm reading/chart surfaces. It forbids lettering, numbers, pseudo-graphs, stickers, whitening halos and white cover-up boxes. Aspect-aware model dimensions are uniformly fitted back to the native canvas; the painting is not locally repaired or washed.
4. **Observed surfaces and reflow.** Luminance, texture and structural-boundary analysis find inscribed quiet rectangles around blueprint anchors. Real measured wrapping, font sizes, chart geometry and global packing fit the complete content inside those observed surfaces. Before requesting another image, bounded CPU recovery screens the remaining detected surfaces and searches integer positions within the same observed rectangles. A compact 2px interparagraph-spacing option preserves font sizes and spacing within paragraphs. Actual painted colors determine the palette, with ink verified locally per surface and again on the rendered glyphs. Dark content uses multiply; light KPI type uses normal alpha.
5. **Bounded resilience and export.** A failed nominal fit may trigger one new whole-page generation with stronger quiet-surface emphasis. If the second nominal fit fails, one final fit may reduce minimum fonts and line height by at most 10%. There is no compounded reduction, chart substitution, removed wording or fabricated record. Independent wording/record/geometry/contrast checks and a fresh Chromium SVG render gate final PNG/SVG publication.

The retry budget is at most two semantic image jobs per case. The official CLI retains its stock SDK transport-retry behavior, recorded separately from application image jobs. Completed calls are hash-locked and reused; failed/uncertain model calls are not silently repeated. Native ink may move toward the light or dark contrast endpoint when the actual glyph probe rejects its initial sampled tint; fixed chart labels, quantitative pigments and informative media stay unchanged by that text-only adjustment.

## Validation and scope

Text must meet WCAG 4.5:1 at 99% of sampled high-alpha native glyph pixels. Quantitative marks must meet 3:1 at 99% of selected mark pixels. Every component stays inside its observed surface and structural envelope; source reading relationships and non-collision constraints remain active. Native wording, chart labels, canonical record bindings and source hashes are independently checked. Chromium additionally rasterizes complete isolated text nodes to transparent alpha masks for actual glyph boundary checks; DOM font-box overhangs remain diagnostic evidence. The published PNG is rendered from the exact exported SVG, including CSS blend modes. Chart scoring favors the area of the native plot within the observed surface over negligible anchor-motion savings.

Supported canonical redraws are horizontal bar, line, bubble and treemap charts with their archived encoding contracts. The image model accepts native aspect ratios from 1:3 to 3:1. Unsupported encodings, malformed source contracts, unavailable fonts, genuinely infeasible capacity and failed painted-surface validation remain explicit failures. This is not a guarantee that arbitrary SVGs or every LayoutBank template can hold arbitrary locked content. The SVG retains editable text; reproducing its fit requires the recorded Windows fonts. Technical passes require separate human editorial review.

The active four-case evaluation is `Clearvis_pipeline/outputs/blueprint_standard_20261124/index.html`: Dallas County SVI, Mobile County land cover, river-gauge history and camping safety. Camping is a requirement-derived concept draft with its disclaimer retained. Rainfall and `081` are archived cases, not part of this comparison.

Three cases exported validated native drafts at their original font floors: land cover (8 records), river history (6 observations) and camping. Dallas remains a declared failure after its two painted candidates lacked adequate statistic material. The gallery preserves that failure and the visual limitations of the successful drafts. Completed paintings were reused while generic CPU bugs were corrected; these are not four fresh runs of the final code from empty output folders.

## Modules

- `source_adapter.py`, `canonical_charts.py`: locked content, provenance and exact canonical chart reconstruction.
- `art_direction.py`, `image_backend.py`: strict dynamic brief and explicit-model whole-page generation with receipts.
- `surface_detection.py`, `reflow.py`, `standard_policy.json`: image observations, measured fitting, contrast and shared search budgets.
- `standard_pipeline.py`, `native_browser.py/.cjs`: orchestration, bounded resilience and exact SVG export.
- `standard_report.py`, `standard_gallery_qa.cjs`: truthful image-first reporting and desktop/mobile checks.

```powershell
python -m unittest discover -s Clearvis_pipeline/experiments/generalized_template_fit -p "test_*.py" -q
python Clearvis_pipeline/experiments/generalized_template_fit/standard_report.py --help
```

The previous local-cleanup/refinement workflow remains reproducible through `pipeline.py --legacy-refinements ...` and its original `run.py`, `workflow.py`, `refine.py`, `policy.json` and archived results. It is not used by the new default.

