# ClearVis Input/Output And UI Handoff

Audience: Margo and the future frontend/backend team.

The user should interact with one guided workflow. Internal phase names do not
need to appear in the interface.

## Information From The User

The only mandatory first input is a plain-language request, for example:

```text
Compare recent rainfall for Mobile and Baldwin Counties, Alabama.
```

The system extracts the following fields, and the user should be able to review
or correct them before generation:

| Field                 | Example                            | UI control         |
| --------------------- | ---------------------------------- | ------------------ |
| Topic or hazard       | rainfall, flooding, land cover     | Select/search      |
| Location              | Mobile County, Alabama             | Location search    |
| Request type          | warning, comparison, status, brief | Select             |
| Time scope            | current, last year, historical     | Date/range control |
| Audience or purpose   | public warning, planning brief     | Select or text     |
| Preferred data layers | rainfall and flood history         | Multi-select       |

Chart type and output format are optional preferences. They can constrain the
result only when they are compatible with the retrieved data and selected
layout.

## Step Inputs And Outputs

| Pipeline step    | Input                                                     | Main output                                                                                        | Future UI function                                                                 |
| ---------------- | --------------------------------------------------------- | -------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| Phase 2 intake   | Raw requirement                                           | Action words, retrieval targets, 10-field data-shape signature, compatible chart category/subtypes | Let the user confirm one compatible chart subtype, with rank 1 selected by default |
| Phase 3 Step 1   | Raw requirement                                           | Validated topic, location, request type, and county ID when a gazetteer is used                     | Confirm or correct detected fields                                                 |
| Phase 3 Step 2   | Validated entities and retrieved data                     | Hashed FactPacket, verified NarrativePlan, story roles, completeness audit, target layout profile   | Review facts, wording, unavailable comparisons, guidance, and evidence blocks      |
| Phase 3 Step 3   | Target profile and LayoutBank profiles                    | Ranked Level 1 frameworks                                                                          | Let the user confirm the recommended framework or choose a compatible alternative  |
| Phase 3 Step 4   | User-confirmed framework and composition profile          | Ranked variants inside that framework                                                              | Let the user confirm the recommended variant or choose another compatible variant  |
| Phase 3 Step 4.5 | Selected variant, required visual roles, existing regions | Chart/map/KPI region assignments and coverage gate                                                 | Overlay assigned regions on the layout preview                                     |
| Phase 3 Step 5   | Story spec, scaffold, and region assignments              | Bound scaffold with content sources and unresolved warnings                                        | Show final editable scaffold before rendering/export                               |
| Phase 4          | Step 5 binding plus immutable Step 2 facts and narrative  | OpenAI decoration/artwork contracts, native-layout-size SVG/PNG, immutable registry, render audit    | Provide one Generate action and final preview; do not expose style or size variables |

## User Choice Among Compatible Options

ClearVis should recommend the best-fitting option automatically, but the user
must be able to choose another option from the compatible ranked candidates.
The interface must not show every chart or layout in the catalog as selectable.

| Choice           | Current candidate output               | Allowed user selection                                                                                      |
| ---------------- | -------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Chart subtype    | `chart_selection.recommended_subtypes` | One subtype from this compatible list; do not use `all_subtypes_in_elected_category` as the selectable list |
| Layout framework | `framework_rankings`                   | One ranked framework produced by Step 3                                                                     |
| Layout variant   | `variant_rankings`                     | One ranked variant produced by Step 4 inside the user-confirmed framework                                   |

Rank 1 remains the default when the user accepts the recommendation or skips
manual selection. A user choice is a constrained override, not permission to
bypass data-shape, completeness, framework, or visual-role coverage gates.

Changing a choice invalidates the dependent downstream results:

```text
Change chart subtype -> refresh chart specification/preview
Change framework     -> rerun Steps 4, 4.5, and 5
Change variant       -> rerun Steps 4.5 and 5
```

The future backend request should accept explicit optional fields such as:

```json
{
  "selected_chart_subtype": "Treemap",
  "selected_framework_id": "1",
  "selected_variant_id": "1"
}
```

Each selected identifier must be validated against the ranked candidates from
the current run before it is accepted.

Current behavior: the pipeline already returns the ranked lists
and automatically places rank 1 in `selected_framework` and `selected_variant`.
It does not yet expose explicit user-override parameters. Those parameters and
the validation described above must be added when the backend API is built.

## What Each Step Needs

### Phase 2 Intake

Input: user request plus optional LLM/live-retrieval flags.

Output: approved action words, retrieval plan, retrieval status, complete
10-field classification, chart route, and provenance. The chart decision is
based on the available data shape, not only the wording of the request.
`recommended_subtypes` is the selectable chart list; the first subtype is the
default recommendation.

### Phase 3 Step 1

Input: raw request.

Output: a validated record containing `topic`, `location`, and `request_type`.
LLM-proposed values are accepted only after deterministic vocabulary and
configured location checks. A later authoritative retrieval may add the county
GEOID and centroid when the optional Postgres gazetteer is skipped.

### Phase 3 Step 2

Input: Step 1 record and retrieved factual data. A current river-gauge request
requires a timestamped authoritative observation. If local county geometry is
not needed, Census TIGERweb can resolve the county for the NOAA/NWS NWPS query.

Output: a hashed FactPacket, a verified fact-cited NarrativePlan, fixed story
roles (`hook_situation`, `evidence`, `context`, `action`, and `source`), a
completeness audit, and the target profile used for layout matching. The LLM may
phrase the headline, KPI label, and context from narratable FactPacket entries;
it never receives the raw rows. It cannot introduce uncited facts, alter
numbers, infer thresholds/trends, or use current-language for stale data. A
context block must add evidence beyond the request metadata, otherwise it is
omitted. Missing required factual evidence produces `degraded_needs_review`.

The KPI value and its narrative label are separate UI fields. The number and
measurement unit come directly from the locked hero fact. The label comes from
the verified NarrativePlan. The frontend may preview that wording, but any user
edit must return to Step 2 for verification before downstream steps rerun.

River guidance is evidence-sensitive. An official active flood category may
select protective guidance. A reading without an official threshold/category
selects neutral interpretation guidance, omits threshold content, and does not
infer severity.

### Phase 3 Step 3: Framework Selection

Input: the Step 2 target profile and the Level 1 LayoutBank framework profiles.

Process: compare three continuous features (`visual_to_text`, `count_chart`,
and `count_text`) and three presence features (`has_map`, `has_kpi`, and
`has_footer`). The framework distance is the equal-weight mean of the six
feature distances:

```text
D_3(T, P_c) = (1 / 6) * sum_f d_f(T, P_c)
c* = arg min_c D_3(T, P_c)
```

Output: Level 1 frameworks ranked from the smallest to the largest distance.
The smallest-distance framework is recommended, and the user may confirm it or
choose another compatible ranked framework.

### Phase 3 Step 4: Variant Selection

Input: the target composition profile and the Level 2 variants belonging to
the framework confirmed in Step 3.

Process: compare two continuous features (`visual_to_text` and `count_chart`)
and one presence feature (`has_visual_block`). The variant distance is the
equal-weight mean of the three feature distances:

```text
D_4(T_comp, P_v) = (1 / 3) * sum_f d_f(T_comp, P_v)
v* = arg min_(v in c*) D_4(T_comp, P_v)
```

Output: variants inside the confirmed framework ranked from the smallest to
the largest distance. The smallest-distance variant is recommended, and the
user may confirm it or choose another compatible ranked variant. These
distances measure structural fit; they are not model-confidence scores.

### Phase 3 Steps 4.5 And 5

Input: story roles, selected scaffold, and existing LayoutBank block regions.

Output: semantic visual-region assignments followed by content-to-region
bindings. These steps do not rerun OCR. Phase 4 consumes the locked binding and
renders the final infographic.

## Phase 4: LLM Decoration And Rendering

Input: Step 5 scaffold binding and the matching Step 2 retrieval, immutable
FactPacket, and verified/frozen NarrativePlan. The user does not supply a style
preset, palette, or decoration variables.

Output: a structured OpenAI decoration plan, optional generated artwork for a
large unused LayoutBank image field, final SVG, immutable registry, and render
manifest. OpenAI controls only mutable decoration. Deterministic code protects
facts and verified narrative, inserts KPI values independently from their
labels, renders chart/map/threshold marks, derives a
dedicated image panel from the source region, validates zero content overlap,
and compiles the SVG. The image model receives topic, location, and art-direction
context but no retrieved rows or content payloads.

## Phase 5: Background-Media-Aware Multi-Agent Review

Input: the completed Phase 4 SVG/PNG, its render and immutable-registry
contracts, and the matching Phase 3 Step 2/Step 5 handoff. No new user input is
required.

Processing: deterministic software first verifies the official background-only
layer contract, immutable hashes, fit, overlap, media ownership, and native
aspect ratio. Gemini independently reviews semantics without seeing the image.
Claude independently reviews the native-aspect image without seeing Gemini's
report. A deterministic coordinator routes the findings. The default
`review-only` mode does not call OpenAI.

Output: deterministic checks, independent semantic and visual reports, a
finding overlay, an auditable routing decision, and a selected artifact.
Semantic findings are displayed as upstream corrections; Phase 5 cannot rewrite
them. Visual findings may request only typed mutable operations. When the
content does not justify the full page height, the output can request
`canvas_compaction_required`; this routes to controlled Phase 4 compaction and
does not crop the current artifact or add filler. When the canvas should remain
but a large unreserved area needs a visual anchor, the visual reviewer can
choose `background_focal_patch` instead of the separate global
`background_plate_revision` action. Deterministic geometry checks must prove
that the local box does not overlap any content-fit text, chart, map, legend,
source, or focal-media region. The image model proposes artwork for that box,
then deterministic compositing preserves every design-plate pixel outside it.
The original decoration plan and any existing focal-media image are reused.
A revised infographic is generated only when the backend explicitly authorizes
`review-and-revise`. Semantic findings remain visible and block final approval,
but they do not block an independent fact-locked mutable draft. Such a
candidate is labeled `revised_upstream_required` until upstream correction is
complete.

## Recommended User Workflow

```text
1. Enter request
2. Confirm topic, location, request type, and time
3. Review retrieved layers and data availability
4. Confirm the recommended chart or choose a compatible subtype
5. Review fact-locked story blocks; route corrections back through Step 2
6. Confirm the recommended framework or choose a compatible framework
7. Confirm the recommended variant or choose a compatible variant
8. Review the updated bound scaffold
9. Generate the OpenAI decoration, render, preview, and export
10. Run independent review; show the revised preview or route semantic findings upstream
```

## UI States

| Status                   | Meaning                                           | Interface behavior                                         |
| ------------------------ | ------------------------------------------------- | ---------------------------------------------------------- |
| `validated`              | Request entities passed validation                | Continue                                                   |
| `story_spec_ready`       | Required evidence and story roles are ready       | Continue                                                   |
| `degraded_needs_review`  | Required data or source is missing                | Show issue and block layout matching                       |
| `framework_matched`      | Ranked frameworks and default selection are ready | Ask the user to confirm or select a compatible alternative |
| `variant_matched`        | Ranked variants and default selection are ready   | Ask the user to confirm or select a compatible alternative |
| `visual_roles_assigned`  | Required chart/map/KPI regions are covered        | Continue                                                   |
| `scaffold_bound`         | Story content is attached to scaffold regions     | Ready for Phase 4 rendering                                |
| `rendered`               | LLM decoration and deterministic SVG compilation passed | Show the final preview and export actions              |
| `approved`               | Independent review found no required correction | Mark the preview ready for approval/export |
| `mutable_revision_recommended` | A major visual finding has an allowlisted presentation repair | Show the finding and require explicit revision authorization |
| `phase4_compaction_required` | The visible canvas is too large for the content | Route to controlled Phase 4 compact-canvas rendering |
| `needs_human`            | A material finding has no safe automatic operation | Block automatic revision and show the evidence |
| `revised_approved`       | A mutable revision passed final visual and lock review | Show before/after previews and revised export |
| `upstream_required`      | Semantic findings cannot be repaired through styling | Show findings and route the user to the responsible earlier step |
| `revised_upstream_required` | Visual revision passed but semantic corrections remain | Show the revised preview with an upstream warning; block final approval |
| `revision_incomplete`    | A major visual issue remains after revision | Keep final approval disabled and show the remaining visual finding |
| `rejected_immutable_change` | A revision changed a locked contract | Reject the revision and retain the original Phase 4 artifact |
| `invalid_phase4_handoff` | A hard layer, hash, fit, or ownership gate failed | Do not call reviewers; return the failed deterministic gates |
| `skipped_degraded_input` | An upstream requirement failed                    | Keep later steps disabled                                  |

## Example

```text
Request: What is the land cover distribution in Mobile County, Alabama?
Entities: topic=land_cover, location=Mobile County, request_type=brief
Data: land_cover_distribution records
Chart choices: compatible treemap-style subtypes -> user confirms one
Story: headline + KPI + chart + action/context + source
Layout choices: ranked frameworks -> user choice -> ranked variants -> user choice
Binding: selected variant -> assigned chart/KPI regions
Result: story blocks bound to a scaffold -> OpenAI decoration -> fact-locked SVG
        -> independent review -> approved/revised output or upstream findings
```

For a current single-gauge request, the story may instead be headline + KPI +
timestamp + an official threshold relation when one is retrieved +
interpretation guidance + source. If no official threshold is retrieved, that
element is omitted. Gauge coordinates used to find the station do not force a
map after the target has been short-circuited to a KPI.

The frontend should display human-readable fields and previews. Raw JSON should
remain available only as a developer/debug view.

## Paper Method Appendix: Layout Matching

This section records the exact target-profile and distance calculations used
by the Phase 3 method. Steps 3 and 4 are deterministic profile
matching stages. Their output values are distances, where a smaller value means
a closer structural fit; they are not LLM confidence scores.

### Visual-To-Text Proxy

Step 2 converts the fact-locked story specification into count and presence
features that can be compared with LayoutBank. For a target story, the method
counts the following roles:

| Target feature             | Included story block types                                    |
| -------------------------- | ------------------------------------------------------------- |
| Visual blocks (`N_visual`) | `chart`, `map`, `secondary_chart`, `mini_chart`, `annotation` |
| Text blocks (`N_text`)     | `headline`, `action_text`, `checklist`                        |
| KPI count                  | `kpi`                                                         |
| Footer count               | `footer`                                                      |

KPI and footer blocks are measured separately and are therefore not included
in the numerator or denominator of the visual-to-text ratio. The target ratio
is:

```text
r_visual:text = N_visual / N_text,                 when N_text > 0
r_visual:text = N_visual,                          when N_text = 0
```

The zero-text fallback avoids division by zero while preserving whether visual
content is requested. On the LayoutBank side, the corresponding counts are:

```text
N_visual = count_image + count_chart + count_table

N_text   = count_text
         + count_paragraph_title
         + count_doc_title
         + count_figure_title
         + count_aside_text
         + count_vision_footnote
```

The ratio is standardized using statistics computed from the full packaged
LayoutBank corpus:

```text
z_f(x) = (x_f - mean_f) / std_f
```

If `std_f = 0`, `z_f(x)` is set to `0`. For the current
410-document package, the visual-to-text mean is `0.401013`, its standard
deviation is `0.355132`, and its observed standardized range is `5.631704`.

### Step 3: Framework Distance

Step 3 compares the target profile `T` with every Level 1 framework profile
`P_c`. It uses three continuous features and three presence features:

```text
Continuous: visual_to_text, count_chart, count_text
Presence:   has_map, has_kpi, has_footer
```

For a continuous feature `f`, the normalized Gower component is:

```text
d_f(T, P_c) = min(1, |z_f(T) - z_f(P_c)| / R_f)
```

Here, `R_f` is the observed standardized range of feature `f` in LayoutBank.
If `R_f = 0`, the component distance is set to zero. For a presence feature,
the target is binary and the framework profile is the proportion of framework
members containing that element:

```text
d_f(T, P_c) = |T_f - P_c,f|
```

All six components receive equal weight:

```text
D_3(T, P_c) = (1 / 6) * sum_f d_f(T, P_c)
c* = arg min_c D_3(T, P_c)
```

Therefore, Step 3 selects the framework with the lowest mean mixed-feature
distance. There are no manually assigned preference weights in this score.

### Step 4: Variant Distance

Step 4 searches only the Level 2 variants belonging to the selected framework
`c*`. Offline variant discovery may use area composition, but runtime matching
uses count/presence features available on both the story and LayoutBank sides:

```text
Continuous: visual_to_text, count_chart
Presence:   has_visual_block
```

`has_visual_block` equals `1` when either `visual_to_text > 0` or
`count_chart > 0`; otherwise it equals `0`. Step 4 uses the same continuous and
presence Gower components defined above, followed by an equal-weight mean:

```text
D_4(T_comp, P_v) = (1 / 3) * sum_f d_f(T_comp, P_v)
v* = arg min_(v in c*) D_4(T_comp, P_v)
```

The result is the closest variant inside the confirmed framework, not a new
global framework search.

### Reproduced Current Example

For requirement `req_001`, "What is the land cover distribution in Mobile
County, Alabama?", Step 2 creates five blocks: headline, KPI, chart, checklist,
and footer. The visual-to-text calculation is:

```text
N_visual = 1 chart
N_text   = 1 headline + 1 checklist = 2
r_visual:text = 1 / 2 = 0.5
z_visual:text = (0.5 - 0.401013) / 0.355132 = 0.278732
```

The Phase 3 document's rainfall example uses three visual blocks and two text
blocks, producing `3 / 2 = 1.5`. That number is correct for the illustrative
rainfall example, but it is not the result of the current saved land-cover
experiment.

For the saved land-cover experiment, Step 3 selects framework `1` with these
six component distances:

```text
(0.164513 + 0.108025 + 0.027244 + 0 + 0.986111 + 0.027778) / 6
= 0.218945
```

Within framework `1`, Step 4 selects variant `1` (`figure-dominant`) with:

```text
(0.070290 + 0.106280 + 0) / 3 = 0.058857
```

These values reproduce the saved experiment results. The relatively large Step 3
`has_kpi` component (`0.986111`) means that the target requests a KPI while
only a small proportion of documents in framework `1` contain a KPI. The
framework still ranks first because selection minimizes the mean distance over
all six structural features.
