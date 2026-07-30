# Stage 06: Visual-Role Assignment

Paper reference: Phase 3 Step 4.5.

## Purpose

Map required semantic roles to regions already present in the selected layout.

## Input

- verified story roles from Stage 03;
- selected layout variant from Stage 05;
- LayoutBank block geometry and role metadata.

## Processing

The stage determines whether the infographic needs a chart, map, KPI, title,
body text, source, focal media, or supporting visual and assigns each required
role to a compatible region.

## Output

`step45_visual_roles.json`

## Gate

Required visual roles must be covered. A missing compatible region blocks
scaffold binding or routes to a documented degraded state.

## Mutability

This stage assigns roles but does not alter facts, wording, or source geometry.
