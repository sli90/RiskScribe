# Stage 09: Multi-Agent Review And Bounded Revision

Paper reference: Phase 5.

## Purpose

Review the completed draft with simple independent checks and repair only
allowlisted presentation failures.

## Input

- Phase 4 SVG/PNG;
- immutable registry and render manifest;
- Stage 03 facts and Stage 07 binding;
- review mode and maximum rounds.

## Processing

1. Deterministic checks validate hashes, layer ownership, fit, overlap, and
   native aspect ratio.
2. Gemini reviews semantic consistency without seeing the image.
3. Claude reviews the native-aspect image without seeing Gemini's report. Its
   visual pass explicitly checks typography, hierarchy, text color, and
   reading-surface treatment for an engineering-diagram appearance. The
   structured response is capped at six prioritized findings so the review
   remains concise and schema-stable.
4. A deterministic coordinator merges findings.
5. In `review-and-revise` mode, OpenAI may apply typed mutable repairs.
   Safely actionable minor `text_aesthetics` findings are promoted so that
   visible but nonblocking presentation problems are not silently deferred.
   A minor `background_focal_patch` proposed by Claude is also promoted only
   when its complete box passes the deterministic size, gutter, and
   zero-overlap authorization.
6. The draft is rechecked, stopping on approval or after two rounds.

If an authorized bounded rerender is infeasible, Phase 5 records the failed
repair stage and reason in `repair_failures` and `revision_skip.json`, preserves
the current valid artifact, and returns `revision_incomplete`. It does not
discard the case or weaken immutable-content checks.

Repair operations are independent. A local focal-image request is sent only
to the image tool, while typography, palette, surface, chart-style, or bounded
layout instructions are sent to the decoration model. Unless Claude explicitly
authorizes `background_plate_revision`, every later round reuses the exact
current background bytes. This also carries an accepted local focal patch
forward through subsequent text or layout repairs.

## Output

- `phase5/validation_report.json`
- independent reviewer reports;
- routing decision and finding overlay;
- `phase5/review_manifest.json`
- `phase5/selected/` when a valid artifact is selected.

## Gate

Semantic errors route upstream and cannot be hidden by styling. Any immutable
change rejects the revision. Minor findings do not trigger generic filler.
The default minor-finding exceptions are safely routed `text_aesthetics`
repairs and agent-proposed focal illustrations that pass deterministic
authorization.

## Mutability

Allowlisted operations can adjust presentation, compact the canvas, revise
background media, or add a bounded focal image in proven empty space. For
text aesthetics, GPT may change font pairing and weight hierarchy,
agent-selected display/body color roles, presentation colors, and
reading-surface material or framing. Role colors are contrast-validated and
do not encode facts. GPT cannot
rewrite, shorten, remove, or reorder copy, or modify facts or chart data.
