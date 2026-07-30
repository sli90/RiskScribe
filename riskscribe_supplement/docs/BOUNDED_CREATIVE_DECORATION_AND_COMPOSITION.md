# Bounded Creative Decoration and Composition

**Method ID:** ClearVis BCDC-v1  
**Status:** Frozen generation specification  
**Frozen on:** July 23, 2026  
**Pipeline position:** Immediately after deterministic framework, variant, visual-role, and LayoutBank scaffold selection

## Freeze Declaration

This document is the normative specification for the ClearVis infographic-generation core used in the paper and subsequent evaluations. It fixes:

- the ownership boundary between immutable information and mutable presentation;
- the information supplied to each model;
- the layout and style constraints;
- the background-generation policy;
- the deterministic layer-composition order;
- the validation, fallback, and provenance requirements.

The official profile is `illustrated_background_only`. Older integrated-editorial and generated foreground-vector experiments are not part of BCDC-v1. Multi-agent review is a downstream validation and revision stage and is not part of the generation method defined here.

Any future change to the prompt contracts, schemas, numerical bounds, layer order, or factual authority must receive a new method version and be reported as a separate experiment. Such changes must not be applied silently to BCDC-v1 results.

## 1. Input From Deterministic Selection

BCDC-v1 starts only after the deterministic two-phase selection has finished. Its two required inputs are:

1. **Verified data and narrative contract**
   - retrieved records and their sources;
   - resolved locations and time scope;
   - the immutable FactPacket;
   - the verified NarrativePlan;
   - the selected chart subtype and chart or map semantics.

2. **Bound LayoutBank scaffold**
   - selected LayoutBank document and native canvas;
   - story order and visual-role assignments;
   - binding IDs;
   - source regions and normalized bounding boxes;
   - the content block assigned to each region;
   - coverage status for required blocks.

Generation stops before calling a model when the scaffold is not renderer-ready, a required block is unbound, required visual records are unavailable, the FactPacket is invalid, or the NarrativePlan does not have a passing deterministic verification.

## 2. Information Ownership

| Component                                                                                             | Owner                        |        Status during BCDC-v1 |  Model authority |
| ----------------------------------------------------------------------------------------------------- | ---------------------------- | ---------------------------: | ---------------: |
| Retrieved records and numeric values                                                                  | Immutable information layer  |                       Locked |             None |
| Verified wording, values, units, labels, sources, and provenance                                      | Immutable information layer  |                       Locked |             None |
| Chart subtype, field-to-channel mapping, domains, coordinates, record count, legends, and map markers | Deterministic renderer       |                       Locked |             None |
| Selected LayoutBank document, native width, story order, binding set, and broad spatial topology      | Deterministic selection      |                       Locked |             None |
| Non-footer region edges                                                                               | Controlled composition layer |              Bounded mutable |    Proposal only |
| Palette, typography family, panel material, decorative rhythm, and chart presentation tokens          | Mutable style layer          |        Mutable within schema |    Proposal only |
| Full-page illustrated atmosphere                                                                      | Mutable background layer     |     Mutable and fact-neutral | Image generation |
| Optional focal illustration in an eligible unbound image region                                       | Mutable media layer          | Conditional and fact-neutral | Image generation |
| Exact reading surfaces and final placement                                                            | Deterministic renderer       |               Compiler-owned |             None |
| Final text, KPI, chart, map, legend, and source marks                                                 | Deterministic renderer       |               Compiler-owned |             None |

The models can propose appearance, but they cannot author or replace information.

## 3. Locking the Immutable Layer

### 3.1 Contract validation

Before decoration, the system validates all cross-stage references:

- the FactPacket validates against its immutable schema;
- the NarrativePlan has `status = pass`;
- the NarrativePlan hash matches its stored hash;
- the NarrativePlan references the same FactPacket supplied to the renderer;
- the bound scaffold references the same FactPacket and NarrativePlan;
- every required chart or map target has retrieved records;
- every required story block remains bound.

### 3.2 Immutable registry

The renderer builds an immutable registry `I` containing:

- story order;
- immutable fields from every content binding;
- retrieved data targets and records;
- source and provenance metadata;
- resolved locations;
- FactPacket;
- verified NarrativePlan.

The registry is serialized as sorted, compact UTF-8 JSON and hashed:

```text
h_I = SHA256(CanonicalJSON(I))
```

The hash is embedded in the final SVG metadata and recorded in the render manifest.

### 3.3 Input-file integrity

The verified data file and bound-scaffold file are hashed before and after rendering. For every immutable input `F_j`, generation requires:

```text
SHA256_pre(F_j) = SHA256_post(F_j)
```

A mismatch aborts the render. The pre-hash, post-hash, path, and equality result are written to the manifest.

### 3.4 Renderer-only factual compilation

The renderer, not either model, compiles:

- exact title and narrative strings;
- exact KPI values and units;
- checklist and guidance wording;
- chart and map marks from the retrieved rows;
- axis labels, legends, annotations, and sources.

The mutable model schemas have no fields for factual text, values, source replacement, chart subtype replacement, data encoding, mark coordinates, or map coordinates.

## 4. Fact-Safe Model Context

The text model receives a projection `P(I)`, not the immutable registry:

```text
C_mutable = P(I, R, S)
```

Here, `R` is the user requirement and `S` is non-factual scaffold and data-shape context.

### Supplied to the text model

- raw user requirement for subject and intent;
- topic, request type, audience, hazard terms, location type, and time bucket;
- target labels and retrieval kinds;
- field names, human-readable field labels, semantic roles, and units;
- unordered categorical vocabulary with values containing digits or URLs removed;
- record-density band, such as compact, moderate, or dense;
- the ten-field data-shape signature;
- elected chart category and selected chart subtype;
- story roles and block types;
- fitted and source boxes;
- minimum box dimensions;
- item count and character-count capacity metrics, without wording;
- canvas dimensions, aspect ratio, and orientation;
- recent style signatures only when batch-level visual diversity is being enforced.

### Withheld from the text model

- retrieved rows;
- numeric measurements and KPI values;
- exact bound content payloads;
- row order;
- current status values;
- rankings, dominance, or largest-category facts;
- chart mark coordinates and data domains;
- source text as factual copy.

The raw user requirement may contain user-provided place or time expressions. This is used as semantic context only. Retrieved measurements and verified bound content remain withheld, and the model is prohibited from rendering factual copy.

## 5. Bounded Text-Model Prompts

The structured text model is called twice. Separating composition from style prevents decorative choices from silently changing information or layout semantics.

### 5.1 Controlled composition prompt

**Frozen prompt version:** `layout_refinement_v9_compact_controlled_capacity_aware`

The composition prompt instructs the model to:

- return only the `LayoutComposition` structured schema;
- include every layout-mutable binding ID exactly once;
- omit locked regions, including the footer;
- begin from the selected LayoutBank boxes;
- preserve source lanes, pairwise left/right and above/below relationships, and reading order;
- move only nearby edges when this improves alignment, content capacity, or excessive gaps;
- retain all minimum dimensions and protected-image regions;
- create no new region and delete no existing region;
- make no content, data, chart, source, or canvas proposal;
- return a valid no-op when the original scaffold is already suitable.

The model's geometry is a proposal. Deterministic code either accepts the complete proposal after validation or rejects it. The model does not directly modify the scaffold.

### 5.2 Decoration-style prompt

**Frozen prompt version:** `shape_aware_v16_compact_controlled_contextual_typography_surfaces_batch_novelty`

The style prompt instructs the model to:

- return only the `DecorationStylePlan` structured schema;
- create topic- and data-shape-specific art direction;
- select palette, typography pair, material, silhouette, atmosphere, visual rhythm, and text-free motifs;
- style renderer-owned chart primitives only through bounded presentation tokens;
- avoid treating unordered categories as ranked;
- avoid inferring measurements, status, dominance, or comparisons;
- avoid adding text, values, claims, thresholds, charts, maps, or data marks;
- keep factual interiors quiet and decoration near page edges;
- avoid a repeated card-dashboard appearance;
- provide a multi-family palette and legible foreground/background contrast.

Mutable chart-style tokens may change plot surface, frame accent, grid density, axis emphasis, line weight, marker shape, marker size, opacity, label emphasis, treemap spacing, bubble outline, or map-point treatment. They cannot change the selected subtype, values, fields, field-to-channel assignments, coordinates, domains, record count, or legend meaning.

### 5.3 Structured-output validation

Both calls use strict structured outputs with extra fields forbidden. A style proposal must satisfy:

```text
contrast(c1, c2) = (L_max + 0.05) / (L_min + 0.05)
```

Required thresholds are:

- ink on paper, surface, and plot: at least `4.5:1`;
- muted text on surface and plot: at least `3.0:1`;
- at least two visibly separated accent hue families;
- at least three chart-color hue families;
- at least six chart colors with contrast of at least `1.5:1` against the selected plot surface.

Text-free SVG motifs use only an allowlist of basic vector primitives. Text, scripts, images, links, CSS, transforms, filters, masks, clipping paths, gradients, external references, and data URLs are rejected.

An invalid structured proposal is returned to the model with validation failures. There is no hand-authored visual preset that silently replaces the model output.

After the structured plan passes, the exact renderer performs a typography preflight. One narrow deterministic mutable-style repair is permitted: if a checklist or action block overflows because of a higher-overhead action treatment, that treatment may be changed to `open_checks`. This repair cannot change wording, values, bindings, or layout geometry; its before and after plan hashes are recorded. If text still cannot fit at the minimum readable size, rendering stops.

## 6. Controlled Layout Bounds

For a normalized source box and proposed box:

```text
b_i  = (x1_i,  y1_i,  x2_i,  y2_i)
b'_i = (x1'_i, y1'_i, x2'_i, y2'_i)
```

the hard controlled-layout constraints are:

```text
max(
  |x1'_i - x1_i|,
  |y1'_i - y1_i|,
  |x2'_i - x2_i|,
  |y2'_i - y2_i|
) <= 0.125

max(|cx'_i - cx_i|, |cy'_i - cy_i|) <= 0.05

max(|w'_i - w_i|, |h'_i - h_i|) <= 0.15
```

Additional constraints are:

- normalized page margin: `0.025`;
- maximum pairwise overlap fraction:

```text
overlap_fraction(i, j)
  = area(intersection(b'_i, b'_j))
    / min(area(b'_i), area(b'_j))

overlap_fraction(i, j) <= 0.02
```

- composition-prompt gutter target: `0.012`;
- hard topology gutter for a preserved source relationship:

```text
g'_ij >= min(0.008, max(0, g_ij))
```

- footer geometry is locked;
- all binding identities and story order are retained;
- source lane and pairwise topology checks must pass;
- exact typography, minimum-size, empty-region, vertical-void, and page-utilization checks must pass.

If repeated controlled proposals fail, the system may use the already preflighted LayoutBank geometry. It never repairs a failed proposal by changing content or inventing a new layout.

### Deterministic canvas shortening

The native LayoutBank width is preserved. A deterministic post-layout operation may remove only a large unused bottom tail:

```text
r = max(0, y_footer - y_content - 0.035)
```

Shortening is considered only when `r >= 0.12`, and total height reduction is capped at `0.35`. Non-footer absolute geometry and source order remain unchanged; the footer moves upward only to close the removed tail. The LLM does not choose the final canvas crop.

## 7. Mutable Background Prompt

**Frozen profile:** `illustrated_background_only`  
**Frozen prompt version:** `guided_mutable_illustrated_background_only_v3_contextual_surfaces`

The image model receives:

- an anonymous role-coded construction guide;
- raw request semantics and high-level topic/location context;
- non-factual data organization;
- the validated art direction and palette;
- the protected region arrangement;
- optional indication that a separate focal-image region is already occupied.

The guide contains no user wording, values, records, chart marks, or sources. Temporary colors identify only future roles such as headline, KPI, chart or map, actions, supporting explanation, focal image, and footer.

The image prompt requires the model to:

- produce one flat, full-bleed illustrated background;
- erase all temporary guide colors and outlines;
- preserve every reserved field's position, footprint, and reading order;
- keep reserved fields pale, low-detail, and free of focal objects;
- create a continuous, subject-specific illustrated environment in unreserved and edge space;
- create no panels, cards, plaques, capsules, frames, white placeholders, or UI;
- create no words, letters, numbers, pseudo-text, logos, watermarks, labels, checkboxes, charts, axes, legends, data marks, gauges, scales, maps, boundaries, quantities, thresholds, rankings, or factual claims;
- avoid inventing damage or depicting a verified current event.

The design plate therefore owns atmosphere and illustration, not information or panel geometry. Its contract explicitly records:

- `retrieved_records_received = false`;
- `content_payloads_received = false`;
- `immutable_values_received = false`;
- `chart_or_map_replacement_authority = false`;
- `immutable_content_change_authority = false`;
- `panel_boundary_authority = deterministic_layout_renderer`.

OCR must return a deterministic pass before the raster is accepted. If credible text or numerals are detected, the model is retried with a repair instruction. If the safety gate cannot pass, the generated raster is discarded and the renderer uses the already validated text-model SVG substrate.

## 8. Optional Focal Media

An optional generated focal image is permitted only when the selected LayoutBank document contains an eligible, unbound image region:

- it must be an image region rather than a footer image;
- it must occupy at least `0.08` of the page;
- it must not be bound to text, KPI, chart, or map content;
- it is clipped to that dedicated region;
- it cannot replace or cover a chart or map;
- its prompt prohibits text, numbers, maps, charts, gauges, and factual claims.

When the selected source layout requires this eligible image field, generation is required for that run. When no eligible field exists, no focal image is added.

## 9. Deterministic Layer Composition

BCDC-v1 uses two authority classes, mutable decoration and immutable information, implemented as four ordered rendering planes:

1. **Mutable background design plate:** full-canvas, text-free raster.
2. **Optional mutable focal media:** clipped to an eligible unbound image region.
3. **Renderer-owned reading surfaces:** exact, content-fit contextual surfaces compiled from validated mutable style tokens.
4. **Immutable foreground:** verified text, values, charts, maps, axes, labels, legends, guidance, and sources.

The final composition can be written without renderer-specific syntax as:

```text
D_final = OVER(
  B_background,
  M_optional,
  S_renderer,
  I_foreground
)
```

The arguments are painted from first to last, so each later layer appears above the earlier layers.

The SVG painter order is exactly `[background, optional media, reading surfaces, immutable foreground]`. Generated foreground-vector decoration is disabled in BCDC-v1. This prevents decorative artwork from appearing above or obscuring verified information.

The structured LLM plan selects one treatment per mutable content region:
`open`, `accent_rule`, `tint`, or `outline`. The deterministic compiler honors
that choice instead of replacing every region with the same white card.
`open` produces a low-opacity palette-tinted reading veil without a border;
`accent_rule` adds a bounded top or side rail; `tint` uses an accent-mixed
material field; and `outline` adds a restrained accent boundary. LLM-selected
paper, wash, soft, organic, pill, and depth tokens remain presentation-only.
Charts and maps receive stronger surface opacity than open headline or
supporting-copy regions because their exact marks require a stable plot ground.
Before compilation, the accent contribution is deterministically reduced when
needed to retain the validated foreground contrast thresholds.

This renderer contract is recorded as:

- `protection_method = anonymous_role_guide_plus_content_fit_contextual_surfaces_v2`;
- `renderer_fit_surface_mode = content_fit_contextual_surfaces_v2`;
- `panel_boundary_authority = deterministic_layout_renderer`.

These operations alter only fill, opacity, boundary, rail, silhouette,
material, depth, and typography presentation. They cannot modify a character,
number, unit, source, binding, chart subtype, encoding, mark coordinate, layout
order, or native canvas.

The SVG is the canonical draft. A PNG is a rasterized delivery derivative of that same SVG, not a separately generated infographic.

## 10. Acceptance and Fail-Closed Behavior

A BCDC-v1 draft is accepted only when:

- immutable input coverage and cross-hashes pass;
- required chart or map records are present;
- controlled geometry and topology pass;
- exact typography fits its assigned regions;
- visualization semantics remain unchanged;
- style schema, contrast, palette, and SVG-safety validation pass;
- design-plate OCR and renderer legibility guards pass;
- any required focal image occupies only its approved slot;
- all output hashes and contracts are written successfully.

The design plate is optional to correctness but required for the preferred aesthetic result. If it fails safety checks, the renderer falls back to validated text-free SVG atmosphere without changing immutable content. Missing or invalid factual data, by contrast, causes a hard failure rather than a decorative fallback.

## 11. Audit Artifacts

Every accepted core render records:

- immutable registry and its SHA-256;
- structured decoration plan and its SHA-256;
- controlled-layout proposal and validation audit;
- anonymous design-plate guide;
- generated design plate and generation contract;
- optional focal-image contract and image;
- map-provider contract when applicable;
- typography and visualization audits;
- input pre-hashes and post-hashes;
- final render manifest;
- canonical SVG.

Evaluation and review packages additionally rasterize that SVG to PNG. The PNG is therefore a delivery derivative rather than a second generated composition.

The final SVG metadata includes hashes for the immutable registry, decoration plan, design plate, optional focal image, generated vector-scene slot (empty in BCDC-v1), and map-provider contract.

## 12. Frozen Execution Profile

The paper baseline uses:

| Setting                       | Frozen value                   |
| ----------------------------- | ------------------------------ |
| Method                        | `ClearVis BCDC-v1`             |
| Design-plate profile          | `illustrated_background_only`  |
| Design-plate prompt           | `guided_mutable_illustrated_background_only_v3_contextual_surfaces` |
| Reading-surface compiler      | `content_fit_contextual_surfaces_v2` |
| Layout policy                 | `tolerant`                     |
| Base fit tolerance            | `0.12`                         |
| Creative layout               | enabled                        |
| Controlled layout             | enabled                        |
| Structural-reference reflow   | disabled                       |
| Compact canvas                | enabled                        |
| Prompt profile                | `compact`                      |
| Generated vector scene        | disabled                       |
| Layered foreground decoration | disabled                       |
| Integrated-editorial scene    | disabled                       |
| Aesthetic audit               | report                         |
| Text-model reference run      | `gpt-5.6-sol`                  |
| Image model                   | `gpt-image-2`                  |
| Design-plate attempts         | 3                              |
| Review display width          | 960 px                         |
| Multi-agent review            | not run during core generation |

The optional focal-image flag is determined by the selected scaffold: it is enabled only for an eligible unbound source image region that is not owned by a chart or map.

Changing a model for a clearly labeled model-comparison experiment is allowed only when every model receives the same frozen schema, context projection, bounds, prompt version, validation, and compositor. The reference paper run remains the configuration above.
