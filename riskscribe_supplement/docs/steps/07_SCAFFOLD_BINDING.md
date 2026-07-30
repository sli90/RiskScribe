# Stage 07: Scaffold Selection And Binding

Paper reference: Phase 3 Step 5.

## Purpose

Choose a preflight-passing LayoutBank document and bind locked content to its
regions.

## Input

- story specification;
- selected variant;
- visual-role assignments;
- optional compatible layout choice.

## Processing

The stage applies technical and aesthetic preflight gates, validates any
explicit layout choice, and binds headline, KPI, narrative, chart/map, source,
and optional media content to the scaffold.

The default production mode starts with the Phase 3 selected variant. Global
content-compatible and atom-compatible ranking remain explicit alternatives.

## Output

- `phase4_layout_preflight.json` or `layout_compatibility/`
- `step5_scaffold_binding.json`

## Gate

An explicit layout is accepted only when it is among the preflight-passing
candidates. A failed binding prevents Phase 4.

## Mutability

Layout identity and content ownership become locked. Later stages may apply
bounded size adjustments but cannot reorder semantic roles.
