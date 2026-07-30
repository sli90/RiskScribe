# Phase 4: Fact-Locked Infographic Rendering

Phase 4 consumes the Phase 3 Step 5 scaffold binding and renders an actual SVG
infographic. It starts from the selected LayoutBank regions, but it may repair
their geometry when the selected template cannot hold the complete content or
the requested visualization.

## Inputs

Phase 4 requires two immutable inputs:

1. `step5_scaffold_binding.json`: story order, content bindings, selected
   scaffold, normalized regions, sources, and provenance.
2. `step2_story_spec.json`: retrieved records, immutable FactPacket, verified
   NarrativePlan, and story roles used by all bindings.

When both files are in the same case directory, the renderer discovers Step 2
automatically from the Step 5 path. Step 5 alone does not contain chart rows;
rendering a factual chart from Step 5 alone would therefore be unsafe.

The renderer also reads the packaged LayoutBank canvas catalog. It resolves the
selected document and page to its native width, height, aspect ratio, and
orientation. A missing row or a binding that spans multiple pages fails closed;
the renderer never substitutes a generic page size.

## Data And Narrative Authority

Retrieval-locked facts:

- Numeric values and measurement units.
- Dates, locations, categories, statuses, thresholds, and source identifiers.
- Retrieved chart and spatial records.
- Fact IDs, claim tags, provenance classes, and the FactPacket hash.

Verified narrative:

- In Step 2, OpenAI may write the headline, KPI label, and up to two context
  blocks from the narratable FactPacket only. It does not receive raw records.
- Every block cites its supporting FactPacket IDs. Deterministic checks reject
  changed numbers, unsupported claims, procedural KPI wording, generic count
  labels, and context that only repeats request metadata.
- When no independent context evidence exists, the context list is empty; the
  model may not add filler.
- After verification, the NarrativePlan hash and its text are frozen in the
  Step 5 handoff. Phase 4 decoration cannot rewrite them.

The KPI is compiled from two independent authorities. Its value comes directly
from the locked hero fact, while its label comes from the verified narrative.
For a generic count, the storage unit `records` remains in the immutable audit
but is not printed beside the number. For example, the renderer can show `50`
with the verified label `Infrastructure assets mapped`, never a model-authored
or duplicated `50`.

Also frozen at the Phase 4 boundary:

- Approved checklist guidance and source text.
- Step 5 story order and content-to-role bindings.
- Verified NarrativePlan text and hash.

OpenAI-generated decoration:

- Color palette, including chart colors.
- Typography family and weights.
- Panel fill, border, and corner treatment.
- Background pattern and non-text decorative primitives.
- Topic-specific, text-free SVG substrate artwork.
- Three text-free semantic SVG icons: a page topic mark, KPI watermark, and
  action/planning watermark.
- Optional factual-neutral raster artwork for a large unbound LayoutBank
  `image` region.
- Bounded chart-presentation tokens for plot surface and accent, grid and axis
  emphasis, line weight and marker shape, marker scale and opacity, value-label
  emphasis, treemap spacing, bubble outline, and map-point treatment.
- Bounded composition choices for headline scale, KPI/context/action treatment,
  chart framing, and visual rhythm.
- With `--creative-layout`, one proposed box and surface/emphasis treatment for
  every mutable content binding.

Renderer-owned presentation:

- Text wrapping and font size within readable limits.
- Chart geometry deterministically derived from immutable rows.
- Descriptive chart titles, record/time scope, axis labels, legends, mark
  explanations, and accessible SVG descriptions derived from retrieved field
  names and records.
- Initial region fit under the selected layout policy.
- Accept/reject validation for optional LLM-proposed geometry, including bounds,
  minimum size, overlap, image-slot clearance, whitespace, and final text fit.
- Optional Google Maps Static basemap generation from locked spatial records;
  all marker coordinates and categories remain renderer-owned.

The renderer creates a canonical immutable registry and records its SHA-256
hash in both the SVG metadata and `render_manifest.json`. Input files are hashed
before and after rendering; any change fails the run.

## LLM Decoration Contract

Phase 4 requires an OpenAI decoration response for every production render. It
loads `OPENAI_API_KEY` from the nearest parent `.env`, including the root
the repository-root `.env`, and calls the Responses API with Structured Outputs.
The current default Phase 4 art-direction model is `gpt-5.4-mini`; evaluation
runs may explicitly select another supported model. The default decoration-only
prompt is `shape_aware_v6_fact_safe_data_semantics`. Opt-in creative layout uses
`shape_aware_v13_controlled_fact_safe_data_semantics`, with layout prompt
`layout_composition_v7_controlled_fact_safe_data_semantics`. The version is
written into every plan so resume mode cannot silently reuse an older contract.

There are no hand-authored style presets, style selector, palette overrides, or
offline decoration fallback. The model receives a design-only context:

- User request and high-level topic/request type.
- The allowlisted 10-field data-shape signature, elected chart category,
  special chart/map/KPI routes, record-density band, and assembly mode.
- A fact-safe semantic brief derived from the request and retrieval: target
  labels and retrieval kinds, time scope, field names with semantic roles and
  units, source provider role, and allowlisted categorical values as an
  alphabetized unordered vocabulary.
- Selected scaffold family and variant label.
- Block types, story roles, chart subtype names, and final region boxes.
- Native LayoutBank canvas size, orientation, and required background viewBox.

It does not receive retrieved rows, KPI values, numeric measurements, row
order, status values, rankings, dominant-category facts, content payloads,
source identifiers, or provenance. Categorical vocabulary is explicitly
unordered: the model may use the collection to choose motifs, but may not imply
that any item is larger, riskier, newer, or more important through count, size,
position, color, or opacity. The decoration schema contains only palette,
typography, composition treatments, bounded chart-presentation tokens, panels,
background treatment, decorative primitives, a thematic SVG substrate, and
three semantic SVG icons. It has no fields for text, data values, field
encodings, axis domains, mark coordinates, record selection, legend meaning,
or sources.

The contract stores the exact sanitized semantic brief and its SHA-256 hash.
This provides an auditable explanation of why, for example, a land-cover request
with forest, wetland, agriculture, and developed categories can produce canopy,
marsh, field, and built-form motifs without exposing the category percentages.

The `chart_style` object is generated by the selected LLM and validated as
presentation-only. It may change visual weight, shape, opacity, spacing, grids,
axes, and framing. Deterministic renderers apply those tokens to already locked
marks; the model cannot create, remove, reorder, or reposition data records.
Every visualization audit stores the exact applied tokens. The manifest checks
that chart styling was generated, validated, applied to every visual, and has no
data or encoding authority.

For the official `illustrated_background_only` profile, each LLM-selected
region treatment is compiled by
`content_fit_contextual_surfaces_v2`. Open regions use low-opacity
palette-tinted veils, accent-rule regions add a bounded rail, tinted regions
use an accent-mixed material field, and outlined regions receive a restrained
accent boundary. The renderer keeps stronger contrast protection under charts
and maps than under open display text. It no longer replaces all requested
treatments with uniform white cards. Typography remains an allowlisted mutable
choice; editorial serif and humanist sans options are available, while exact
copy and values remain immutable.

With `--creative-layout`, the same selected model first receives a focused
`LayoutComposition` schema containing only binding IDs, normalized boxes,
surface treatments, and hierarchy metadata. A deterministic validator rejects
missing bindings, locked-footer changes, page-boundary violations, undersized
regions, content/image collisions, excessive LayoutBank departure, or excessive
empty space. The model repairs rejected geometry; code never edits its proposal.
After composition passes, a second structured call generates the decoration
style. Exact typography and overlap checks run again before rendering.

`--controlled-layout` restricts that proposal to local adaptation of the fitted
LayoutBank scaffold. The proposal must use `template_relationship=controlled`.
Each normalized edge may move by at most `0.12`, each region center by at most
`0.06`, and each width or height by at most `0.18`. The validator derives every
meaningful left/right and top/bottom relationship from the fitted source boxes
and requires all of them to remain true. Consequently, an LLM may widen a chart,
shorten a title, or enlarge an action region, but it cannot move a KPI below its
headline, swap columns, or alter reading order. Accepted geometry is frozen
before vector-scene generation and exact content compilation.

The data-shape fields guide art direction rather than data encoding. For
example, temporal, part-to-whole, multi-series, spatial, hierarchical, and
single-value requests may use different visual rhythm, density, palette, and
metaphor families. The prompt explicitly avoids applying the same
teal/green/orange waterline-and-contour treatment to every public-risk topic.

Deterministic decoration checks verify schema compliance, contrast, chart-color
visibility, multi-family color diversity, unique chart colors, safe decoration
placement, and generated-art complexity. Every generated SVG passes a strict
text-free allowlist: scripts, text, images, links, CSS, external references,
filters, masks, and data URLs are rejected. A failed plan is returned to the
model for regeneration. If OpenAI cannot produce a valid plan, rendering stops;
code never substitutes or repairs the artwork with a preset.

The substrate and icons are non-quantitative visual metaphors. They may evoke
terrain, waterlines, canopy, rainfall, infrastructure, or another request topic,
but they cannot encode values, rankings, dates, category shares, thresholds, or
locations. The renderer places them behind or outside fact-bearing content.

## Integrated Editorial Vector Scene

`--integrated-editorial-scene` replaces the full-page raster design plate with a
text-model-authored SVG scene. It implies creative layout, controlled LayoutBank
adaptation, vector-scene generation, and the protected foreground-accent layer.
When the selected template also contains an eligible unbound `image` region, the
mode may add one fact-neutral image-model illustration inside that region; it
does not turn the illustration into a page background. Unrestricted
structural-reference reflow remains a separate exploratory mode and is not the
integrated production default.

The scene model receives request semantics, the ten-field data shape, the same
fact-safe retrieval semantic brief, native canvas, final binding roles,
normalized boxes, and mutable art direction. It does not receive retrieved rows,
numeric measurements, row order, statuses, rankings, content payloads, exact
content labels, chart marks, legends, or source identifiers. Its semantic-brief
hash must match the decoration contract. Each non-footer region carries one
deterministic surface requirement:

- Charts, maps, mini charts, secondary charts, and threshold scales are
  `required` because their compiler-owned marks need a stable plot ground.
- LLM composition treatments `tint` and `outline` are `required`.
- LLM treatments `pill_statement` and `paper_notes` are `required` for their
  corresponding KPI or action regions.
- Remaining headline, KPI, annotation, and action regions are `open`.

The model returns four to six text-free SVG layers. Exactly one
`content_surfaces` layer must cover at least `0.96` of each required region's
inset and no more than `0.18` of each open region's inset. CairoSVG rasterizes
that layer for the coverage audit. A second raster audit requires WCAG `4.5:1`
contrast over at least `0.84` of text regions and `0.72` of chart/map regions.
The complete scene is rejected and regenerated when either audit fails; code
does not alter model-authored contours.

Rendering uses three logical layers:

1. Mutable semantic background. This internally contains the full-canvas
   paper/material subplane plus model-authored illustration and selective
   surfaces, and may include one clipped LayoutBank image-slot illustration.
2. Exact ClearVis content: immutable text, values, chart/map marks, legends, and
   sources.
3. Mutable foreground illustration and accents.

The foreground layer passes through a renderer-owned inverse clip built from
actual text rectangles, complete chart/map/threshold regions, and the complete
generated image panel when one is active. Panel material and depth remain LLM
choices, while deterministic SVG code compiles their fact-free texture and
shadow effects.

In integrated mode, the foreground itself has two model-authored roles.
`foreground_illustration` supplies medium-scale filled, fact-neutral silhouettes;
`accent_details` supplies lighter secondary forms or linework. Validation requires
both roles, at least two color roles, at least six filled illustration shapes,
at least twelve total foreground shapes, `0.6%-18%` illustration canvas
occupancy, distributed page presence, and restrained illustration opacity. This
rejects line-only twigs and tiny repeated marks without prescribing a specific
topic motif. Both roles pass through the same renderer-owned content clip.
The motifs must be derived jointly from the literal request and sanitized data
semantics, so the decoration can change for precipitation, river stage, land
cover, flood history, or infrastructure even when those cases use similar
LayoutBank geometry.

```powershell
python -m clearvis.phase4_renderer path\to\step5_scaffold_binding.json `
  --output-dir outputs\editorial_scene `
  --integrated-editorial-scene
```

### Experimental compact prompt profile

`--compact-prompts` selects shorter layout, style, and vector-scene system
prompts without changing the design context, structured output schemas,
validators, renderer, or immutable-data policy. The full prompt profile remains
the default. Render contracts record `prompt_profile` and distinct prompt
versions so experiments cannot be mixed silently.

The compact profile is retained as an explicit option for controlled ablation.
It is not the production default; every render records the selected profile and
prompt versions in its manifest.

## Google Maps Static Contract

For a bound map region, Phase 4 reads `GOOGLE_API` from the nearest parent
`.env`. Google Maps Static supplies a marker-free basemap for a deterministic
center and zoom. ClearVis projects every valid retrieved latitude/longitude into
that viewport. Dense targets with at least 20 records use equal radial kernels:
overlap intensity shows local concentration, while color encodes `asset_type`
for critical infrastructure, `event_type` for flood history, or the first
supported category field for another spatial target. Sparse targets retain
direct proximity marks because individual locations remain legible.

Google supplies roads, place labels, geographic context, and attribution; it
does not receive individual records as provider markers and does not create or
alter overlay positions. The returned image is scaled into the complete map plot
area without cropping, so its Google logo and attribution remain visible.
ClearVis adds no decorative frame around the basemap. The API key and signed
request URL are not persisted. `map_provider_contract.json` stores the source
coordinate hash, fixed viewport, selected overlay mode, kernel or cluster
radius, source-membership hashes and counts, category groups, dimensions, image
hash, attribution status, and fallback reason. The weighted overlay record count
must equal the source-coordinate count.

If the key is unavailable, the provider fails, the map region is too small for
legible attribution, or the request exceeds the safe URL limit, rendering
continues with the deterministic latitude/longitude inset. Use
`--map-provider coordinate_inset` to select that offline path explicitly.

## Generated Layout Image Contract

After the structured decoration plan passes validation, Phase 4 checks the
packaged LayoutBank block catalog for the selected document and page. It may use
only the largest unbound region whose source type is exactly `image` and whose
area is at least 8% of the page. `footer_image` regions and every region already
bound to text, KPI, chart, or map content are excluded. This rule applies in
standard and integrated editorial-scene modes. A chart or map binding always
takes priority over mutable image generation.

For an eligible slot, Phase 4 calls the OpenAI Image API with `gpt-image-2` at
medium quality. The prompt receives only high-level topic, location, art
direction, palette, and the actual render-panel aspect ratio. It does not
receive retrieved records or Step 5 content payloads. Prompt version
`layoutbank_mutable_image_slot_v2` explicitly forbids text, numbers, labels,
logos, maps, charts, measurement devices, scales, tick marks, documentary event
claims, and large negative-space centers.

The original image region anchors a dedicated main visual panel. Under tolerant
layout, headline and KPI content remain in the top band while context/action
content is stacked in a companion column. The image panel participates in the
same overlap, empty-region, page-utilization, and typography gate as immutable
content. Its render box may be adjusted from the source box, but the source and
render coordinates are both retained in provenance. No text or data panel may
overlap it. The raster uses `xMidYMid slice` only inside that dedicated box; it
is not used as a page background. In layered vector mode, its full render box is
also added to the renderer-owned foreground exclusion mask, so model-authored
front decoration cannot cover the illustration.

`generated_image_contract.json` records the model, prompt version, prompt hash,
slot coordinates, request ID, usage, elapsed time, actual dimensions, byte
count, and image SHA-256. An API or catalog failure records
`failed_fallback` and attempts the existing compatible non-image layout without
a raster. It never inserts a placeholder or changes immutable content. If that
non-image layout is itself incompatible, rendering fails instead of leaving a
blank reserved panel.

## Layout Candidate Preflight

Phase 4 does not assume that every highly ranked LayoutBank document can hold
the bound content. Before the decoration call, the deterministic preflight
rebuilds Step 5 for each candidate in the elected framework and variant, then
tests the candidate's actual bound regions on its native canvas. A candidate is
rejected when any of these conditions is true:

- Step 5 cannot bind every required story block.
- Two fact-bearing regions overlap by more than 8% of the smaller region.
- No non-footer content occupies an interior horizontal band taller than 20%
  of the page.
- The largest empty rectangle occupies more than 28% of the non-footer content
  envelope, which catches templates that depend on an unbound illustration.
- Immutable text cannot fit at the minimum readable font size.

The preferred candidate is retained when it passes. Otherwise, automatic mode
selects the highest-ranked passing candidate from the same framework and
variant. Interactive mode can disable automatic fallback and return the passing
options to the user instead. The preflight is layout-agnostic: thresholds are
applied to geometry and bound content, never to a document ID. The renderer
repeats the final geometry and typography checks and fails before requesting an
OpenAI decoration if an unsafe Step 5 payload bypasses candidate selection.

### V3 semantic suitability gate

Whole-page geometry does not establish visual suitability. The V3 audit also
classifies bound regions by semantic role, measures their occupancy, and
calculates effective font size at the intended display width. `report` is the
default policy; `enforce` marks a completed draft as
`rendered_rejected_aesthetic` when an important font, major semantic region, or
title/action hierarchy fails. This gate does not alter immutable content.

Global content-aware selection is a separate Track B operation. It ranks only
training-split LayoutBank documents from content and layout signatures. The
filename-matched held-out scaffold remains unchanged as Track A. See
`PHASE4_V3_CONTENT_LAYOUT_FIT.md` for the equations and experiment contract.

## Layout Policies

`strict` preserves the normalized Step 5 boxes exactly.

`tolerant` is the production default. It keeps the selected LayoutBank
document's topology and first performs local content fitting. When the selected
template has populated left and right lanes, it then applies an elastic fill
inside those source-derived lanes. This applies to textual and visual stories,
so a template that originally depended on an omitted illustration does not
leave that lane unused. Top bands and the source footer remain anchored; every
binding stays in its original lane and retains its vertical order. Existing
title, chart, map, annotation, and action regions grow to consume the available
content envelope. No new image or content block is introduced, and the global
semantic layout is not used.

If detector rectangles make the two source lanes touch or overlap slightly,
tolerant mode may create the required horizontal gutter by moving their inner
edges. That repair is accepted only when the largest normalized edge movement
is within the requested layout tolerance. It never swaps lanes or changes the
page canvas; conflicts requiring a larger movement fail the compatibility gate.

For one lane with available height `H`, vertical gap `g`, content minimums
`m_i`, and role expansion weights `w_i`, the final height is:

```text
h_i = m_i + (H - sum(m_i) - (n - 1)g) * w_i / sum(w_i)
```

The lane's horizontal boundary is the union of the fitted source boxes in that
column. This preserves the selected LayoutBank column split while allowing the
bound regions to use previously unoccupied XY space.

`adaptive` explicitly requests semantic reflow. It is the only policy allowed
to replace the source topology with the generic semantic arrangement.

All three policies retain the selected page's native canvas. Layout policy may
adjust normalized content regions, but it cannot change the output width,
height, aspect ratio, or orientation. The final SVG root and PNG review copy use
the exact LayoutBank dimensions. A width-normalized internal coordinate group
keeps typography and chart drawing consistent without changing output size.

Every mode records `source_document_id`, `topology_preserved`,
`global_reflow_applied`, template-fidelity IoU, and each changed box in
`layout_audit`. Elastic runs additionally record lane assignments, the content
envelope, topology checks, and allocated-area expansion. The content attached
to a box does not change.

Integrated editorial rendering adds the controlled LLM adaptation after this
deterministic tolerant fit. It preserves the tolerant layout's lane and order
relationships while allowing bounded box resizing. The manifest records the
controlled topology audit, maximum permitted movement, every base/render box,
and `geometry_frozen_after_validation=true`.

## Current Visual Renderers

| Step 5 subtype/role | Renderer | Immutable record fields used |
| --- | --- | --- |
| Treemap | Binary-partition treemap with area/color explanation and complete legend | Category plus percentage or amount |
| Line Graph | One- or multi-series line chart with named axes and point/line explanation | Date/label plus numeric value |
| Bubble Chart | Bubble chart with named axes and explicit vertical-position, size, and color meanings | Date/category, stage, and discharge/size value |
| Map | Attributed Google basemap with immutable markers; deterministic coordinate inset fallback | Latitude, longitude, and asset/event/category type; event details remain available in the fallback SVG tooltips |
| Threshold scale | Current marker against official ordered thresholds | Observed value plus official threshold records |
| Annotation | Fact-locked callout panel | Step 5 text |

Each `visualization_audit` entry includes an `encoding_semantics` object that
states what the marks, position, area, size, color, and labels mean. The
`visual_encodings_explained` quality check passes only when every rendered
visual has a title and mark explanation. These descriptions are compiler-owned;
the decoration LLM cannot create or change them. No demonstration records are
substituted. Missing records for a required visual cause a fail-closed error.

## Run

Run the full pipeline from the supplement root:

```powershell
python runtime/run_pipeline.py --input data/cases/example_land_cover.json
```

Compile an existing Step-5 handoff directly:

```powershell
python runtime/render/compile_svg.py path\to\step5_scaffold_binding.json `
  --output-dir outputs\phase4_render
```

Spatial renders use Google Maps Static when `GOOGLE_API` is available. Select
the coordinate-inset provider in the input options for an offline render.

The official evaluation batches are:

```powershell
python evaluation/run_chart30.py --resume
python evaluation/run_layoutbank82.py --audit-only
```

These runners preserve per-case input hashes and record failures without
silently converting them into passes. Human aesthetic comparison remains
separate from deterministic fit, fidelity, and review metrics.

## Outputs

- `infographic.svg`: final vector infographic.
- `immutable_registry.json`: canonical fact/content snapshot consumed by the
  renderer.
- `llm_decoration_plan.json`: OpenAI response metadata, validated decoration
  plan, plan hash, and validation audit.
- `generated_vector_scene_plan.json`: validated text-free scene layers and
  their semantic purposes.
- `generated_vector_scene_contract.json`: model provenance, withheld-data
  declarations, surface/legibility audits, attempts, usage, and plan hash.
- `generated_vector_scene.svg`: exact mutable scene preview before immutable
  content is compiled.
- `generated_image_contract.json`: image-slot selection, prompt and model
  provenance, generation status, and image hash.
- `generated_layout_image.png`: optional source raster when an eligible image
  field was generated.
- `map_provider_contract.json`: map-provider status, immutable coordinate hash,
  marker/category counts, request hash, attribution checks, and fallback audit.
- `google_map_<binding>.png`: optional attributed provider image embedded in a
  map binding.
- `render_manifest.json`: hashes, decoration contract, layout adjustments,
  typography checks, chart fields, derived axis values, and quality checks.
- `aesthetic_suitability_audit.json`: semantic roles, delivery-scale fonts,
  regional density, unused capacity, hierarchy, and foreground diagnostics.
- `infographic.png`: raster review copy at the same native width and height as
  the selected LayoutBank page.

## Current Limits

- The GitHub-ready package contains normalized LayoutBank regions, not the
  original template raster artwork. Generated image-slot artwork is new mutable
  decoration; it does not reconstruct or copy the original template image.
- The static basemap does not provide pan, zoom, hover details, or selectable
  markers. Those interactions belong in the future frontend; exported SVG/PNG
  artifacts remain fixed and auditable.
- A coordinate does not automatically create a map. Phase 2 special routes are
  honored first, so a single gauge target assigned to a KPI is excluded from
  later map detection unless another spatial evidence target remains.
- The packaged native canvas catalog currently covers page 0 for all 410
  LayoutBank documents. A future multi-page renderer must package per-page
  dimensions before accepting bindings from later pages.
- Production rendering requires OpenAI access. Unit tests mock the network call
  while exercising the same structured contract, validation, and SVG compiler.
