# Multi-Agent Review

## Purpose

This document describes the current ClearVis multi-agent review system in a
form that can support the corresponding paper subsection. It separates the
essential review workflow from optional repair experiments.

The system works like this:

1. deterministic safety checks;
2. one independent semantic review;
3. one independent visual review;
4. a deterministic five-gate decision;
5. at most two bounded visual repair rounds, each followed by the same checks.

The agents do not debate, vote, or modify one another's reports. The
coordinator combines independent evidence using fixed rules.

## Best-Model Agentic Configuration

The following highest-capability API configuration is fixed for subsequent
agentic-review experiments:

| Agentic role              | Provider  | API model                | Configuration and purpose                                                                                                                   |
| ------------------------- | --------- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------- |
| Semantic reviewer         | Google    | `gemini-3.1-pro-preview` | Use thinking level `high` to inspect requirement coverage, evidence support, chart semantics, and unsupported claims.                       |
| Visual reviewer           | Anthropic | `claude-fable-5`         | Use image input to inspect the rendered draft for artifacts, readability, balance, and color harmony.                                       |
| Bounded fixer             | OpenAI    | `gpt-5.6-sol`            | Apply only coordinator-authorized changes to the mutable presentation layer.                                                                |
| Optional local-image tool | OpenAI    | `gpt-image-2`            | Generate a localized illustration only when the coordinator explicitly authorizes an image operation; this model is a tool, not a reviewer. |

## 1. Objective And Scope

The review system is applied after ClearVis has selected the data, chart,
story, and LayoutBank scaffold and rendered a Phase 4 draft. Its purpose is to
answer three questions:

- Did the draft preserve the immutable information and chart semantics?
- Does the draft accurately represent the user's requested scope?
- Is the rendered infographic visually readable and compositionally usable?

The reviewer is not allowed to correct factual content in place. Semantic
problems are returned to the upstream retrieval, narrative, chart-selection,
or binding step. Only mutable presentation problems can enter the optional
repair loop.

## 2. Design Principles

**Independent evidence.** Gemini reviews semantic correctness without seeing
the image. Claude reviews visual quality without seeing Gemini's report.

**Deterministic authority.** Neither LLM decides final acceptance. A
deterministic coordinator applies the thresholds and routes each failure.

**Immutable facts.** Text, numbers, dates, locations, category and series
labels, legends, sources, chart subtype, field encodings, and data-derived
marks remain locked.

**Bounded repair.** A visual repair may modify only allowlisted mutable
presentation. Every candidate is re-rendered and checked against the immutable
registry and the accepted source draft.

**Low call budget.** Review-only mode uses one Gemini call, one Claude call,
and no OpenAI repair call. Review-and-revise stops as soon as the gates pass
and permits no more than two OpenAI mutable repairs and two corresponding
Claude re-reviews. Gemini's semantic result is reused because immutable
content cannot change during these repairs.

**Concise visual contract.** Claude returns no more than six prioritized
findings. Duplicate observations requiring the same operation in the same
region are combined. This keeps the essential review evidence complete while
reducing response truncation and unnecessary repair instructions.

## 3. Inputs

The review system consumes the following artifacts:

- the normalized user requirement, entities, location, and time scope;
- the retrieved-data profile and fact packet;
- the verified narrative and immutable content bindings;
- the selected chart subtype and encoding audit;
- the selected LayoutBank scaffold and role bindings;
- the rendered SVG and PNG;
- the immutable registry and render manifest;
- the mutable decoration plan and locked background plate.

The semantic reviewer receives the requirement and structured evidence but no
image. The visual reviewer receives the complete rendered draft, deterministic
check results, and a separately labeled background-only image. It does not
receive the semantic review.

## 4. Roles

### Deterministic checker

The checker verifies ownership and measurable rendering properties. It is not
an LLM agent. It establishes the hard evidence used by the coordinator.

### Semantic reviewer

The best-model configuration uses `gemini-3.1-pro-preview` with thinking level
`high`. It checks:

- requested locations, series, comparisons, and time ranges;
- consistency between retrieved records and visible claims;
- chart labels, encodings, and explanatory context;
- source adequacy;
- unsupported thresholds, severity claims, or current-condition claims.

It returns `pass` or `issues_found` plus structured findings. Every semantic
finding is routed upstream.

### Visual reviewer

The best-model configuration uses `claude-fable-5` with vision. It evaluates:

- visible artifacts and overlap;
- text and chart readability;
- layout balance and whitespace;
- color harmony and thematic integration;
- whether font pairing, weight hierarchy, text colors, and reading surfaces
  look editorial or remain engineering-like;
- whether one safe, fact-neutral focal illustration would materially improve
  storytelling in genuinely unreserved space while the canvas should remain.

It returns a verdict, structured findings, normalized issue boxes, typed
repair targets, and a short summary. It does not assign the acceptance
decision or fabricate a model-confidence score.

### Deterministic coordinator

The coordinator combines deterministic checks and the two independent reviews,
applies the five acceptance gates, and chooses one route:

- accept;
- return upstream;
- request a bounded mutable repair;
- request human review;
- reject an unsafe repair candidate.

### Optional OpenAI fixer

The fixer is not a reviewer. It receives only allowlisted mutable repair
instructions. The best-model configuration uses the existing OpenAI Phase 4
renderer with `gpt-5.6-sol` and uses `gpt-image-2` only when a local image
operation has been separately authorized.

## 5. Essential Workflow

```text
                         Phase 4 draft
                    (SVG, PNG, contracts)
                              |
             +----------------+----------------+
             |                |                |
             v                v                v
      deterministic       Gemini           Claude
         checker          semantic          visual
                           review            review
             |                |                |
             +----------------+----------------+
                              |
                              v
                   deterministic coordinator
                              |
              +---------------+---------------+
              |               |               |
              v               v               v
            accept      return upstream   mutable failure
                                              |
                                              v
                                  optional bounded repair
                                              |
                                              v
                                 rerender and repeat checks
                                              |
                                     accept or discard
```

The current evaluation configuration permits two bounded repair rounds. This
is a maximum rather than a fixed loop count: approval at round 0 or round 1
stops further provider calls.

## 6. Metrics And Thresholds

The coordinator reduces the evidence to five zero-tolerance issue-count
gates. Each metric passes when its issue count is `0`.

| Gate | Counted evidence | Failure route |
| --- | --- | --- |
| Immutable and render safety | Failed deterministic ownership, clipping, overlap, aspect-ratio, or immutable-content gates | Reject candidate |
| Semantic accuracy | Gemini findings at `minor` severity or above | Return upstream |
| Visual readability | Claude legibility, contrast, overlap, chart-readability, or map-readability findings at `major` severity or above | Bounded visual repair or human review |
| Layout efficiency | Claude layout, whitespace, or hierarchy findings at `major` severity or above, plus deterministic high content-stretch risk | Bounded layout repair or Phase 4 shortening |
| Aesthetic integration | Claude background, theme, color, focal-media, generated-media, or text-aesthetic findings at `major` severity or above | Bounded styling repair or human review |

One explicit policy exception is used for this evaluation: a `minor`
`text_aesthetics` finding also counts when it is safely actionable as a
typography, palette, or reading-surface patch. A second narrow exception
promotes an agent-proposed minor `background_focal_patch` only after its box
passes the deterministic area, dimension, protected-gutter, and zero-overlap
checks. Other minor visual findings remain advisory unless the separate
all-minor experiment switch is enabled.

The acceptance rule is:

```text

FINAL_PASS =
    immutable_integrity
    AND readability_safety
    AND layout_preservation
    AND aesthetic_quality
    AND semantic_accuracy
```

If the first four gates pass but semantic accuracy fails, the draft may be
reported as `pass_with_upstream_source_issues`. This means the presentation is
valid but the draft is not publication-ready until the upstream semantic issue
is corrected.

### Deterministic evidence

The implemented checker currently measures:

- exact visible fact-string and immutable-registry preservation;
- exact chart semantic fields, record counts, mark counts, encodings, and
  derived values, with a maximum geometry deviation of `0.001 px` where an
  exact geometry comparison is required;
- rendered text contrast: `4.5:1` for body text and `3.0:1` for large text and
  muted chart chrome;
- reading-surface coverage;
- text collision and canvas clipping;
- treemap label containment;
- foreground intrusion into protected content;
- SVG file size as a nonblocking warning.

The eight low-level checks are implementation evidence. The paper can report
the five gates above as the main decision interface.

## 7. Structured Agent Outputs

The semantic review contains:

```text
verdict
summary
findings[]:
    category
    severity
    evidence
    recommendation
```

The visual review contains:

```text
verdict
summary
findings[]:
    finding_id
    severity
    category
    evidence
    bbox
    layer_target
    recommended_action
    layer_or_region_id
    instruction
```

The reviewer verdict is evidence only. The deterministic scorecard remains
the acceptance authority.

## 8. Repair And Lock Policy

The core system can run in review-only mode and stop after producing the
report. In review-and-revise mode, the route depends on the failure:

- immutable-integrity failure: reject the candidate;
- semantic failure: return to the upstream pipeline;
- visual or layout failure: permit an allowlisted mutable repair;
- unsupported change: report for human review.

The following properties remain locked during repair:

- immutable registry and visible factual content;
- chart subtype, semantic fields, encodings, and data-derived marks;
- selected LayoutBank document, region order, and topology;
- source input files;
- the saved raster background in the bounded foreground experiment.

The following properties may change within their contracts:

- typography, display/body color roles, and wrapping without changing words;
- reading surfaces and contrast treatments;
- presentation-only chart colors and typography;
- region size and slight alignment adjustments within the geometry bounds;
- fact-neutral decoration.

After every repair, the system repeats the checker and visual review. A
candidate that violates a hard lock is discarded, and the previous valid round
is retained.

Typed repairs are executed independently. Local focal-image instructions are
removed from the decoration-model brief and handled by the bounded image tool.
Typography, palette, reading-surface, chart-style, or bounded-layout repairs
reuse the exact current design-plate bytes unless the visual reviewer
explicitly routes `background_plate_revision`. Therefore a focal patch accepted
in one round remains present during a later text-only repair.

Local empty-space illustration is a bounded repair tool. Claude must first
identify a storytelling opportunity, and deterministic geometry must then
authorize the complete local box. The tool is not invoked for intentional
negative space, a canvas that should instead be compacted, or a region that
touches protected text, chart, map, source, or immutable content.

For the text-aesthetic extension, Claude must make separate findings for
separate authorities. GPT can receive:

- `typography_token_patch` for font pairing, weights, hierarchy, and
  agent-selected display/body palette roles;
- `palette_token_patch` for text and reading-surface color relationships;
- `reading_surface_patch` for material, silhouette, framing, or replacing
  unnecessary opaque white boxes with a readable open, tinted, paper, or wash
  treatment.

The instructions are style goals, not a fixed house style. The model chooses
what fits the case while the renderer and immutable registry enforce the hard
boundaries.

## 9. Outputs

Each review run produces:

- a human-readable validation report;
- a machine-readable five-gate scorecard;
- the independent semantic and visual reviews;
- deterministic check evidence;
- a typed repair prompt when repair is authorized;
- per-round immutable-lock evidence;
- the selected render and before/after comparison.

These outputs preserve the complete review history rather than overwriting the
source Phase 4 draft.

## 10. Implementation Status

**Implemented and operational**

- deterministic handoff and immutable-content checks;
- independent Gemini semantic review with schema validation;
- independent Claude visual review with schema validation;
- five-gate deterministic coordination;
- review-only execution;
- bounded mutable repair routing;
- post-repair immutable and rendering revalidation;
- rejection of invalid later candidates while retaining the last valid round;
- non-destructive handling of an infeasible bounded rerender through
  `repair_failures` and `revision_skip.json`;
- exact background and focal-media carry-forward for non-background repairs;
- independent execution of mixed focal-image and text/palette repairs;
- human-readable and JSON reports;
- call budgeting and review caching;
- optional local empty-space image authorization.
- safe promotion of agent-proposed minor focal-image opportunities after
  deterministic authorization;
- explicit text-aesthetic review and safe promotion of actionable minor
  typography, text-role color, palette, and reading-surface findings.

**Best-model configuration status**

The model configuration for subsequent agentic experiments is now fixed in
this document: Gemini 3.1 Pro Preview for semantic review, Claude Fable 5 for
visual review, and GPT-5.6 Sol for bounded revision. The implementation
defaults now use this configuration. Historical artifacts still identify the
models that produced them and must not be relabeled. Rerunning the evaluation
with the new defaults remains pending.
